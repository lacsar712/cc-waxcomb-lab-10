# -*- coding: utf-8 -*-
"""wc_f10_bk_c · 争用失败测：同一封存样 LB-易武-01 两端并发解绑草稿。

修复前的争用失败测：两个联读会话同刻回改，两端都成功，草稿行叠双份、
封存旗与草稿条对裂。修复后口径：
- 同窗锁原语互斥（同一 lock_key 第二持有者拿不到令牌）；
- 两个并发解绑口都被拒（不得有任何一端把封存改成草稿/写出草稿条）；
- label_seal 中 LB-易武-01 仍唯一且已封存，FL-易武-01 下草稿零增；
- 账册双轨留痕，蜜仓跨表对账对 LB-易武-01 给出“正式封存零增”。

HTTP 双会话端到端竞态由 scripts/race_wc_unseal_10.py 登记执行；
本文件在服务层用双线程 + 栅栏复现同一争用。

运行：pytest tests/test_wc_f10_bk_c.py
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

DATA_DIR = Path(tempfile.mkdtemp(prefix="wc_f10_bk_c_"))
os.environ["WAXCOMB_DATA"] = str(DATA_DIR)

import db  # noqa: E402

db.DATA = DATA_DIR
db.DB_PATH = DATA_DIR / "waxcomb.sqlite3"

import pytest  # noqa: E402
from db import connect  # noqa: E402
from seed import seed_data  # noqa: E402
from services import hive_gate, label_svc  # noqa: E402
from services.seal_guard import SealedRevertBlocked  # noqa: E402

YIWU_LABEL = "LB-易武-01"
YIWU_FILL = "FL-易武-01"
YIWU_SHIFT = "SH-易武-01"


@pytest.fixture(autouse=True)
def _isolated_db():
    db.DATA = DATA_DIR
    db.DB_PATH = DATA_DIR / "waxcomb.sqlite3"
    db.ensure_db()
    seed_data()
    yield


def _yiwu_id() -> int:
    with connect() as conn:
        r = conn.execute(
            "SELECT id FROM label_seal WHERE label_no=?", (YIWU_LABEL,)
        ).fetchone()
    assert r is not None
    return int(r["id"])


def test_c0_same_window_lock_is_mutually_exclusive():
    key = hive_gate.revert_lock_key(YIWU_LABEL)
    token_a = hive_gate.acquire_window_lock(key, actor="端A", session_id="sess-A")
    assert token_a, "首个同窗持锁必须成功"
    token_b = hive_gate.acquire_window_lock(key, actor="端B", session_id="sess-B")
    assert token_b is None, "同窗第二端不得再获锁（争用双写的锁闸）"
    assert hive_gate.release_window_lock(key, token_a) is True
    token_c = hive_gate.acquire_window_lock(key, actor="端C", session_id="sess-C")
    assert token_c, "释放后同键应可再获锁"
    assert hive_gate.release_window_lock(key, token_c) is True


def test_c1_two_sessions_concurrent_unbind_both_blocked_no_double_write():
    label_id = _yiwu_id()
    total_labels_before = len(label_svc.list_items())
    barrier = threading.Barrier(2)
    outcomes: list[dict] = []
    out_lock = threading.Lock()

    def _unbind(side: int) -> None:
        barrier.wait(timeout=10)  # 两端同刻打向同一封存样
        try:
            label_svc.revert_to_draft(
                label_id,
                actor=f"联读席-争用端{side}",
                session_id=f"race-wc-unseal-10-sess-{side}",
            )
        except SealedRevertBlocked as e:
            with out_lock:
                outcomes.append({"side": side, "blocked": True,
                                  "code": e.reason_code, "label_no": e.label_no})
        except Exception as e:  # 任何其它异常都算争用事故
            with out_lock:
                outcomes.append({"side": side, "blocked": False, "error": repr(e)})
        else:
            with out_lock:
                outcomes.append({"side": side, "blocked": False, "success": True})

    with ThreadPoolExecutor(max_workers=2) as pool:
        futs = [pool.submit(_unbind, 1), pool.submit(_unbind, 2)]
        for f in futs:
            f.result(timeout=30)

    assert len(outcomes) == 2
    assert all(o.get("blocked") for o in outcomes), (
        "争用失败测：同一封存样两端并发解绑都成功 —— 必须两端皆拒，实际：%r" % outcomes
    )
    assert {o["side"] for o in outcomes} == {1, 2}

    # 收束后：封存条仍唯一、仍已封存；草稿行零增、列表不涨。
    row = label_svc.get_item(label_id)
    assert row["status"] == "已封存"
    with connect() as conn:
        yiwu_n = conn.execute(
            "SELECT COUNT(*) c FROM label_seal WHERE label_no=?", (YIWU_LABEL,)
        ).fetchone()["c"]
        draft_n = conn.execute(
            "SELECT COUNT(*) c FROM label_seal WHERE fill_no=? AND status='草稿'",
            (YIWU_FILL,),
        ).fetchone()["c"]
        total_n = conn.execute("SELECT COUNT(*) c FROM label_seal").fetchone()["c"]
        route_n = conn.execute(
            "SELECT COUNT(*) c FROM hive_route_ledger WHERE route_key=?", (YIWU_LABEL,)
        ).fetchone()["c"]
        audit_unbind_n = conn.execute(
            "SELECT COUNT(*) c FROM honey_unseal_audit WHERE label_no=? AND track='unbind_draft'",
            (YIWU_LABEL,),
        ).fetchone()["c"]
        archive_n = conn.execute(
            "SELECT COUNT(*) c FROM label_archive_snapshot WHERE label_no=?",
            (YIWU_LABEL,),
        ).fetchone()["c"]
    assert yiwu_n == 1, "同窗回改不得双写封存键"
    assert draft_n == 0, "解绑草稿轨不得在 label_seal 叠出草稿行"
    assert total_n == total_labels_before
    assert route_n >= 2, "已封存键须逐次写入蜂群切流账册"
    assert audit_unbind_n >= 2, "双会话解绑意图须进蜜仓解封审计双轨"
    assert archive_n >= 2, "每次拦截都应装订只读归档快照"


def test_c2_cross_table_reconcile_holds_formal_sealed_zero_add():
    # 先制造一次并发争用，再对账。
    label_id = _yiwu_id()
    barrier = threading.Barrier(2)

    def _one(side: int) -> None:
        barrier.wait(timeout=10)
        with pytest.raises(SealedRevertBlocked):
            label_svc.revert_to_draft(
                label_id, actor=f"对账端{side}", session_id=f"recon-sess-{side}"
            )

    threads = [threading.Thread(target=_one, args=(i,)) for i in (1, 2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
        assert not t.is_alive()

    kr = seal_guard_key_reconcile(YIWU_LABEL)
    assert kr["label_no"] == YIWU_LABEL
    assert kr["sealed_rows"] == 1
    assert kr["draft_rows_for_fill"] == 0
    assert kr["formal_sealed_zero_add"] is True

    report = hive_gate.reconcile()
    assert "sealed_total" in report and "split_drafts" in report
    # 指针账实：所有封存条的 fill_no 都能在灌装批中对上（不与灌装指针混）。
    assert report["pointer_mismatches"] == []


def seal_guard_key_reconcile(label_no: str) -> dict:
    from services import seal_guard

    return seal_guard.key_reconcile(label_no)
