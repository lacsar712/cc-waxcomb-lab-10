# -*- coding: utf-8 -*-
"""班次联读闸：跨表只读拼装，不替代各工序写口。

LB-易武-01 封签回改链：本闸同时持有“同窗锁”原语与蜂群切流账册读取口，
联读快照的封签灯以 label_seal 已封存集合为权威，影子草稿条不得翻绿。
"""
from __future__ import annotations
from typing import Any
from db import connect
from services import seal_guard
from services.wax_rules import readiness_from_snapshot


def snapshot(shift_no: str) -> dict[str, Any]:
    with connect() as conn:
        shift = conn.execute(
            "SELECT * FROM harvest_shift WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)
        ).fetchone()
        hive = None
        if shift:
            hive = conn.execute(
                "SELECT * FROM hive_registry WHERE hive_no=? ORDER BY id DESC LIMIT 1",
                (shift["hive_no"],),
            ).fetchone()
        comb = conn.execute(
            "SELECT * FROM comb_sample WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)
        ).fetchone()
        extract = conn.execute(
            "SELECT * FROM extract_batch WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)
        ).fetchone()
        moisture = conn.execute(
            "SELECT * FROM moisture_refract WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)
        ).fetchone()
        adul = conn.execute(
            "SELECT * FROM adulteration_screen WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)
        ).fetchone()
        fill = conn.execute(
            "SELECT * FROM fill_batch WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)
        ).fetchone()
        label = None
        sealed_rows: list[Any] = []
        draft_shadow_rows: list[Any] = []
        if fill:
            label = conn.execute(
                "SELECT * FROM label_seal WHERE fill_no=? ORDER BY id DESC LIMIT 1",
                (fill["fill_no"],),
            ).fetchone()
            # 权威：正式已封存集合（可能含多条；最新一条作为封存代表）。
            sealed_rows = conn.execute(
                "SELECT * FROM label_seal WHERE fill_no=? AND status=? ORDER BY id",
                (fill["fill_no"], seal_guard.SEALED),
            ).fetchall()
            # 对裂/偷回的草稿条单独剔出，绝不参与封签灯权威。
            draft_shadow_rows = conn.execute(
                "SELECT * FROM label_seal WHERE fill_no=? AND status=? ORDER BY id",
                (fill["fill_no"], seal_guard.DRAFT),
            ).fetchall()
    sealed_label = dict(sealed_rows[-1]) if sealed_rows else None
    snap = {
        "shift_no": shift_no,
        "hive": dict(hive) if hive else None,
        "shift": dict(shift) if shift else None,
        "comb": dict(comb) if comb else None,
        "extract": dict(extract) if extract else None,
        "moisture": dict(moisture) if moisture else None,
        "adulteration": dict(adul) if adul else None,
        "fill": dict(fill) if fill else None,
        "label": dict(label) if label else None,
        "sealed_label": sealed_label,
        "sealed_labels": [dict(r) for r in sealed_rows],
        "draft_shadows": [dict(r) for r in draft_shadow_rows],
    }
    snap["readiness"] = readiness_from_snapshot(snap)
    return snap


def seal_light(shift_no: str) -> dict[str, Any]:
    """联读席“封签/回改”旁灯：红=已封存禁回改；绿=无封签草稿可走解绑轨；灰=无标签。"""
    snap = snapshot(shift_no)
    sealed = snap.get("sealed_label")
    label = snap.get("label") or {}
    fill = snap.get("fill") or {}
    if sealed:
        return {
            "light": "red",
            "ok": False,
            "code": seal_guard.REASON_CODE_REVERT,
            "shift_no": shift_no,
            "label_no": sealed.get("label_no"),
            "fill_no": sealed.get("fill_no"),
            "reason": "已封存标签禁回改草稿；封存集合为权威，草稿影子条不得翻绿",
            "draft_shadow_count": len(snap.get("draft_shadows") or []),
            "summary_zh": snap["readiness"].get("summary_zh"),
        }
    if label and str(label.get("status") or "") == seal_guard.DRAFT:
        return {
            "light": "green",
            "ok": True,
            "code": "DRAFT_UNBINDABLE",
            "shift_no": shift_no,
            "label_no": label.get("label_no"),
            "fill_no": label.get("fill_no") or fill.get("fill_no"),
            "reason": "无正式封存封签，可走解绑草稿轨",
            "draft_shadow_count": len(snap.get("draft_shadows") or []),
            "summary_zh": snap["readiness"].get("summary_zh"),
        }
    return {
        "light": "grey",
        "ok": True,
        "code": "NO_LABEL",
        "shift_no": shift_no,
        "label_no": None,
        "fill_no": fill.get("fill_no"),
        "reason": "该班次尚无标签条",
        "draft_shadow_count": 0,
        "summary_zh": snap["readiness"].get("summary_zh"),
    }


# ---------------------------------------------------------------------------
# 同窗锁（hive_gate 同窗锁口；委托 seal_guard 的 DB 原子锁）
# ---------------------------------------------------------------------------

def revert_lock_key(label_no: str) -> str:
    return seal_guard.revert_lock_key(str(label_no))


def acquire_window_lock(lock_key: str, actor: str = "联读席", session_id: str | None = None,
                         ttl_seconds: int = 120) -> str | None:
    return seal_guard.acquire_window_lock(lock_key, actor=actor, session_id=session_id,
                                          ttl_seconds=ttl_seconds)


def release_window_lock(lock_key: str, token: str | None = None) -> bool:
    return seal_guard.release_window_lock(lock_key, token)


# ---------------------------------------------------------------------------
# 蜂群切流账册 / 蜜仓解封审计 / 跨表对账 读取口
# ---------------------------------------------------------------------------

def route_ledger(limit: int = 200) -> list[dict[str, Any]]:
    return seal_guard.list_route_ledger(limit)


def unseal_audit(limit: int = 200) -> list[dict[str, Any]]:
    return seal_guard.list_unseal_audit(limit=limit)


def reconcile() -> dict[str, Any]:
    return seal_guard.reconcile()


def triage() -> dict[str, Any]:
    hints: list[dict[str, str]] = []
    with connect() as conn:
        for row in conn.execute("SELECT * FROM hive_registry WHERE status='草稿'").fetchall():
            hints.append({"kind": "蜂群草稿", "ref": row["hive_no"], "text": "草稿蜂群禁开采蜜班次、禁开水分折射"})
        for row in conn.execute("SELECT * FROM hive_registry WHERE status='休蜂'").fetchall():
            hints.append({"kind": "休蜂", "ref": row["hive_no"], "text": "休蜂期禁抽巢脾、禁开班次"})
        for row in conn.execute("SELECT * FROM harvest_shift WHERE status='采蜜中'").fetchall():
            hints.append({"kind": "采蜜中", "ref": row["shift_no"], "text": "采蜜进行中禁改目标波美度"})
        for row in conn.execute("SELECT * FROM comb_sample WHERE status='未抽'").fetchall():
            hints.append({"kind": "未抽", "ref": row["shift_no"], "text": "巢脾未抽禁摇蜜落桶"})
        for row in conn.execute("SELECT * FROM moisture_refract WHERE status='未测'").fetchall():
            hints.append({"kind": "水分未测", "ref": row["shift_no"], "text": "水分未测禁掺假筛查"})
        for row in conn.execute("SELECT * FROM adulteration_screen WHERE status IN ('未清','可疑')").fetchall():
            hints.append({"kind": "掺假未清", "ref": row["shift_no"], "text": "掺假未清禁立灌装批"})
        for row in conn.execute("SELECT * FROM adulteration_screen WHERE status='退蜜'").fetchall():
            hints.append({"kind": "退蜜", "ref": row["shift_no"], "text": "退蜜判定禁封标签"})
        for row in conn.execute("SELECT * FROM fill_batch WHERE status='已出库'").fetchall():
            hints.append({"kind": "已出库", "ref": row["fill_no"], "text": "已出库灌装禁回退待灌"})
        for row in conn.execute("SELECT * FROM label_seal WHERE status='草稿'").fetchall():
            hints.append({"kind": "草稿标签", "ref": row["label_no"], "text": "草稿标签不得冒充已封存"})
        for row in conn.execute("SELECT * FROM label_seal WHERE status='已封存'").fetchall():
            hints.append({"kind": "已封存", "ref": row["label_no"], "text": "已封存禁回改草稿标签"})
    return {"count": len(hints), "items": hints[:80]}


def board() -> dict[str, Any]:
    with connect() as conn:
        shifts = conn.execute("SELECT shift_no, status FROM harvest_shift ORDER BY id").fetchall()
    cards = []
    for s in shifts:
        snap = snapshot(s["shift_no"])
        cards.append({
            "shift_no": s["shift_no"],
            "status": s["status"],
            "blocked_count": snap["readiness"]["blocked_count"],
            "summary_zh": snap["readiness"]["summary_zh"],
        })
    return {"count": len(cards), "items": cards}
