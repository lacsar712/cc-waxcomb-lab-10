# -*- coding: utf-8 -*-
"""wc_f10_bk_b · 失败测乙：回改齐套灯不得把已封存涂成“可解绑草稿绿”。

假绿必须同时堵在三个读口，禁止只改一处：
- label_svc：解封/封存页只读“已封存集合”，草稿解绑轨剔出；
- hive_gate：联读快照 readiness 与同窗闸灯以封存集合为权威，影子草稿不得翻绿；
- fill_svc：灌装旁灯（harvest_snapshot / label_side_light）同样认封存态，
  且灌装指针 fill_no 与封存键 label_no 不得对混。

运行：pytest tests/test_wc_f10_bk_b.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

DATA_DIR = Path(tempfile.mkdtemp(prefix="wc_f10_bk_b_"))
os.environ["WAXCOMB_DATA"] = str(DATA_DIR)

import db  # noqa: E402

db.DATA = DATA_DIR
db.DB_PATH = DATA_DIR / "waxcomb.sqlite3"

import pytest  # noqa: E402
from db import connect, now_iso  # noqa: E402
from seed import seed_data  # noqa: E402
from services import fill_svc, hive_gate, label_svc  # noqa: E402
from services.policy import can_revert_draft, can_seal_label  # noqa: E402
from services import seal_guard  # noqa: E402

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


def _inject_shadow_draft(label_no: str, batch: str) -> int:
    """直接 SQL 插一条对裂草稿影子，模拟绕过写口的“封后回改草稿条”。"""
    ts = now_iso()
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO label_seal(label_no, fill_no, batch_code, status, note, actor,"
            " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            (label_no, YIWU_FILL, batch, "草稿", "对裂影子条", "影子联读", ts, ts),
        )
        conn.commit()
        return int(cur.lastrowid)


def test_b0_gate_readiness_revert_light_is_red_for_sealed_yiwu():
    snap = hive_gate.snapshot(YIWU_SHIFT)
    assert snap["shift_no"] == YIWU_SHIFT
    # 权威封存条必须是 LB-易武-01，而不是同灌装下的最新草稿。
    assert snap["sealed_label"] is not None
    assert snap["sealed_label"]["label_no"] == YIWU_LABEL
    codes = {c["code"]: c for c in snap["readiness"]["checks"]}
    assert "revert_draft" in codes, "齐套灯必须有“可否回改草稿”专灯"
    assert codes["revert_draft"]["ok"] is False
    assert "已封存" in codes["revert_draft"]["detail"]
    assert codes["seal_label"]["ok"] is False
    assert snap["readiness"]["blocked_count"] >= 2
    # 阻断态不得输出“主链可继续”的假绿总结。
    assert "主链可继续" not in snap["readiness"]["summary_zh"]


def test_b1_shadow_draft_row_must_not_paint_green_in_gate_or_fill_side_light():
    _inject_shadow_draft("LB-易武-01-影乙", "YW-2026-SHADOW-B")

    # hive_gate 联读：最新一条恰好是影子草稿，但封存集合权威仍在。
    snap = hive_gate.snapshot(YIWU_SHIFT)
    assert snap["label"]["label_no"] == "LB-易武-01-影乙"  # 最新条确实是影子
    assert snap["sealed_label"]["label_no"] == YIWU_LABEL
    codes = {c["code"]: c for c in snap["readiness"]["checks"]}
    assert codes["revert_draft"]["ok"] is False
    assert codes["seal_label"]["ok"] is False

    gate_light = hive_gate.seal_light(YIWU_SHIFT)
    assert gate_light["light"] == "red"
    assert gate_light["ok"] is False
    assert gate_light["label_no"] == YIWU_LABEL

    # fill_svc 灌装旁灯：同一结论，且灌装指针与封存键分栏不混。
    fsnap = fill_svc.harvest_snapshot(YIWU_SHIFT)
    assert fsnap["sealed_label"]["label_no"] == YIWU_LABEL
    side = fill_svc.label_side_light(YIWU_SHIFT)
    assert side["light"] == "red"
    assert side["ok"] is False
    assert side["label_no"] == YIWU_LABEL          # 封存键
    assert side["fill_no"] == YIWU_FILL           # 灌装指针（fill_batch 键）
    assert side["label_no"] != side["fill_no"]


def test_b2_label_svc_sealed_page_reads_only_sealed_set_and_unbind_track_separated():
    sealed = label_svc.list_sealed()
    assert sealed, "标签封存页必须能读已封存集合"
    assert all(r["status"] == "已封存" for r in sealed)
    yiwu = [r for r in sealed if r["label_no"] == YIWU_LABEL]
    assert len(yiwu) == 1 and yiwu[0]["fill_no"] == YIWU_FILL
    # 草稿/影子一律剔出正式封存集合页。
    assert not any(r["status"] == "草稿" for r in sealed)
    assert not any(str(r["label_no"]).endswith("影乙") for r in sealed)

    # 发起一次解绑回改（被拦），解绑草稿意图只进审计账册轨，不进 label_seal 草稿。
    row = label_svc.get_item(int(yiwu[0]["id"]))
    with pytest.raises(seal_guard.SealedRevertBlocked):
        label_svc.revert_to_draft(int(row["id"]), "联读席-乙", session_id="sess-b2")

    track = label_svc.list_unbind_track()
    unbind_rows = [a for a in track if a.get("track") == "unbind_draft"
                    and a.get("label_no") == YIWU_LABEL]
    assert unbind_rows, "现行走解绑草稿轨必须留账"
    assert all(a["outcome"] == "refused" for a in unbind_rows)

    archives = seal_guard.list_archive_snapshots()
    arc = [a for a in archives if a["label_no"] == YIWU_LABEL]
    assert arc, "旁层必须装订只读归档快照"
    snap_json = json.loads(arc[-1]["snapshot_json"])
    assert snap_json["label"]["label_no"] == YIWU_LABEL
    assert snap_json["fill"]["fill_no"] == YIWU_FILL
    assert snap_json["shift"]["shift_no"] == YIWU_SHIFT


def test_b3_policy_rules_never_allow_sealed_revert_green():
    ok, _msg = can_revert_draft("已封存", True)
    assert ok is False
    ok2, _msg2 = can_seal_label("已完成", "已清", "已封存")
    assert ok2 is False
    # 无封存封签的纯草稿才允许解绑轨。
    ok3, _msg3 = can_revert_draft("草稿", False)
    assert ok3 is True


def test_b4_reconcile_detects_split_and_three_ports_agree_after_split():
    _inject_shadow_draft("LB-易武-01-影丁", "YW-2026-SHADOW-D")
    report = seal_guard.reconcile()
    split_keys = {(w["label_no"], w["fill_no"]) for w in report.get("split_drafts", [])}
    assert ("LB-易武-01-影丁", YIWU_FILL) in split_keys

    # 三个口对同一对裂局面的结论必须一致：红/阻断。
    assert hive_gate.seal_light(YIWU_SHIFT)["light"] == "red"
    assert fill_svc.label_side_light(YIWU_SHIFT)["light"] == "red"
    sealed_nos = {r["label_no"] for r in label_svc.list_sealed()}
    assert YIWU_LABEL in sealed_nos
    assert "LB-易武-01-影丁" not in sealed_nos
