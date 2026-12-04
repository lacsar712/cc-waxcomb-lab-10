# -*- coding: utf-8 -*-
"""wc_f10_bk_a · 失败测甲：LB-易武-01 已激光封存后，回改草稿必须被拦。

过关口径（甲）：
- 已封存仍写出草稿标签且列表上涨 —— 必须红（本测试在修复前即红灯）；
- 回改被拒后：草稿行不增、拒因留在标签条（refuse_reason/note）、标签仍已封存；
- 经通用状态口与新建影子草稿口两条通道都不得写出草稿标签。

运行：pytest tests/test_wc_f10_bk_a.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

DATA_DIR = Path(tempfile.mkdtemp(prefix="wc_f10_bk_a_"))
os.environ["WAXCOMB_DATA"] = str(DATA_DIR)

import db  # noqa: E402

# 让本文件无论被 pytest 以何种顺序收集，都落在自己的隔离账库上。
db.DATA = DATA_DIR
db.DB_PATH = DATA_DIR / "waxcomb.sqlite3"

import pytest  # noqa: E402
from db import connect  # noqa: E402
from seed import seed_data  # noqa: E402
from services import label_svc  # noqa: E402

try:  # 修复前 seal_guard 尚不存在时，退化为 ValueError 口径，仍须“不抛成功”。
    from services.seal_guard import SealedRevertBlocked
except ImportError:  # pragma: no cover - 红灯阶段
    SealedRevertBlocked = ValueError  # type: ignore[misc,assignment]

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


def _yiwu_row() -> dict:
    with connect() as conn:
        r = conn.execute(
            "SELECT * FROM label_seal WHERE label_no=?", (YIWU_LABEL,)
        ).fetchone()
    assert r is not None, "夹具 LB-易武-01 必须由 seed 挂为已激光封存"
    return dict(r)


def _count_label_no(label_no: str) -> int:
    with connect() as conn:
        return conn.execute(
            "SELECT COUNT(*) c FROM label_seal WHERE label_no=?", (label_no,)
        ).fetchone()["c"]


def _count_draft_for_fill(fill_no: str) -> int:
    with connect() as conn:
        return conn.execute(
            "SELECT COUNT(*) c FROM label_seal WHERE fill_no=? AND status='草稿'",
            (fill_no,),
        ).fetchone()["c"]


def test_a0_fixture_lb_yiwu_01_is_sealed():
    row = _yiwu_row()
    assert row["status"] == "已封存"
    assert row["fill_no"] == YIWU_FILL


def test_a1_status_port_sealed_to_draft_is_refused_and_reason_stays_on_row():
    row = _yiwu_row()
    label_id = int(row["id"])
    total_before = len(label_svc.list_items())
    yiwu_before = _count_label_no(YIWU_LABEL)

    # 联读席在标签封存页点“回改草稿”，走通用状态口。
    with pytest.raises(SealedRevertBlocked):
        label_svc.update_status(label_id, "草稿", "联读席-甲")

    after = label_svc.get_item(label_id)
    assert after is not None
    # 仍已封存：封存旗不得被对裂成草稿条。
    assert after["status"] == "已封存"
    # 草稿行不增、列表不涨、封存键仍只有一条。
    assert len(label_svc.list_items()) == total_before
    assert _count_label_no(YIWU_LABEL) == yiwu_before == 1
    assert _count_draft_for_fill(YIWU_FILL) == 0
    # 拒因留标签条：专用拒因列必须有可读理由。
    reason = str(after.get("refuse_reason") or "")
    assert reason, "拒因必须写入标签条 refuse_reason"
    assert "已封存" in reason and "草稿" in reason
    # 列表读拒因：list_items 的同一行携带拒因。
    listed = [r for r in label_svc.list_items() if int(r["id"]) == label_id]
    assert len(listed) == 1
    assert str(listed[0].get("refuse_reason") or "") == reason


def test_a2_shadow_draft_create_on_sealed_fill_is_blocked_and_list_not_grow():
    total_before = len(label_svc.list_items())
    with connect() as conn:
        labels_before = conn.execute("SELECT COUNT(*) c FROM label_seal").fetchone()["c"]

    # 另一条“已封存偷回影子”：用新标签号往同一灌装指针下写草稿条。
    with pytest.raises(ValueError):
        label_svc.create_item(
            {
                "label_no": "LB-易武-01-影甲",
                "fill_no": YIWU_FILL,
                "batch_code": "YW-2026-SHADOW-A",
                "status": "草稿",
                "note": "偷回影子",
            },
            "联读席-甲",
        )

    assert len(label_svc.list_items()) == total_before
    with connect() as conn:
        labels_after = conn.execute("SELECT COUNT(*) c FROM label_seal").fetchone()["c"]
    assert labels_after == labels_before, "失败测甲：已封存后写出草稿标签且列上涨"
    assert _count_draft_for_fill(YIWU_FILL) == 0
    assert _count_label_no(YIWU_LABEL) == 1
    # 被拦的影子键绝不能落进正式封存集合。
    sealed = label_svc.list_sealed() if hasattr(label_svc, "list_sealed") else []
    assert all(r["status"] == "已封存" for r in sealed)
    assert not any(r["label_no"] == "LB-易武-01-影甲" for r in sealed)


def test_a3_revert_port_keeps_canonical_refusal_even_with_operator_note():
    """联读席自带操作说明时，系统拒因仍须是 canonical 口径并留标签条；
    操作说明只进 note/账册 detail，不得顶替拒因（防前端把任意输入当拒因）。"""
    row = _yiwu_row()
    label_id = int(row["id"])
    operator_note = "联读席自称：我要把它改回草稿"

    with pytest.raises(SealedRevertBlocked) as excinfo:
        label_svc.revert_to_draft(
            label_id, "联读席-甲", session_id="sess-a3", reason=operator_note
        )
    err = str(excinfo.value)
    assert "已封存" in err and "草稿" in err, f"409 异常文案必须是系统拒因: {err!r}"
    assert operator_note not in err, "异常文案不得被联读席自由文本顶替"

    after = label_svc.get_item(label_id)
    assert after["status"] == "已封存"
    refuse = str(after.get("refuse_reason") or "")
    assert "已封存" in refuse and "草稿" in refuse
    assert operator_note not in refuse, "refuse_reason 列必须留系统拒因而非操作说明"
    assert operator_note in str(after.get("note") or ""), "操作说明须进 note 留痕"

    track = label_svc.list_unbind_track()
    mine = [a for a in track if a.get("label_no") == YIWU_LABEL and a.get("actor") == "联读席-甲"]
    assert mine, "回改口拦截须进 unbind_draft 审计轨"
    assert all("已封存" in str(a.get("reason") or "") for a in mine)
