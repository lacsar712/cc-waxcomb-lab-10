# -*- coding: utf-8 -*-
"""蜂巢脾蜜检台 · 标签封存（养蜂主链，非渥堆/色牢度/冷链同骨）。"""
from __future__ import annotations

from typing import Any

from db import audit, connect, now_iso
from services import seal_guard


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM label_seal ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM label_seal WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '草稿')
    data.setdefault("note", '')
    data.setdefault("actor", 'system')
    if data.get("label_no") in (None, ""):
        raise ValueError("label_no不能为空")
    if data.get("fill_no") in (None, ""):
        raise ValueError("fill_no不能为空")
    if data.get("batch_code") in (None, ""):
        raise ValueError("batch_code不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")

    # LB-易武-01 链铁律：已封存键（同 label_no 或同 fill_no 已有正式封存条）
    # 禁止再写任何标签条——尤其禁止借“新建草稿”偷回影子、叠双份草稿行。
    blocked_sealed = seal_guard.find_blocking_sealed(
        label_no=data.get("label_no"), fill_no=data.get("fill_no")
    )
    if blocked_sealed is not None:
        info = seal_guard.record_shadow_create_attempt(dict(data), blocked_sealed, actor=actor)
        raise seal_guard.SealedRevertBlocked(
            seal_guard.canonical_revert_reason(str(blocked_sealed.get("label_no") or "")),
            reason_code=seal_guard.REASON_CODE_SHADOW,
            label_no=str(blocked_sealed.get("label_no") or ""),
            fill_no=str(blocked_sealed.get("fill_no") or ""),
            ref=info,
        )

    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    if 'actor' in ['label_no', 'fill_no', 'batch_code', 'status', 'note', 'actor', 'created_at', 'updated_at']:
        data["actor"] = actor or data.get("actor") or "system"
    cols = ['label_no', 'fill_no', 'batch_code', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO label_seal (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("label_seal", item_id, "create", "标签封存写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("label_seal", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    # 本链唯一硬拦：已封存 → 草稿（回改草稿/解绑回刷）。
    # 先把拒因留到标签条并双轨入账，再抛领域异常（HTTP 映射 409）。
    if str(old.get("status")) == seal_guard.SEALED and str(status) == seal_guard.DRAFT:
        info = seal_guard.record_revert_attempt(
            old, actor=actor, channel="label_status"
        )
        raise seal_guard.SealedRevertBlocked(
            seal_guard.canonical_revert_reason(str(old.get("label_no") or "")),
            reason_code=seal_guard.REASON_CODE_REVERT,
            label_no=str(old.get("label_no") or ""),
            fill_no=str(old.get("fill_no") or ""),
            ref=info,
        )
    with connect() as conn:
        conn.execute(
            "UPDATE label_seal SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("label_seal", item_id, "status", transition_note("label_seal", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def revert_to_draft(
    item_id: int,
    actor: str,
    session_id: str | None = None,
    reason: str | None = None,
) -> dict[str, Any]:
    """联读席“回改草稿 / 解绑草稿”专用解绑口（hive_gate 同窗锁 + 双轨账册）。

    已封存条：拦截、拒因留条、账册分流并抛 SealedRevertBlocked（不会改状态）。
    非封存条：委托普通状态通道转到草稿。
    """
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    if str(old.get("status")) != seal_guard.SEALED:
        return update_status(item_id, seal_guard.DRAFT, actor)
    canonical = seal_guard.canonical_revert_reason(str(old.get("label_no") or ""))
    # reason 仅为联读席操作说明：记账时进 note/detail，系统拒因与异常文案一律用 canonical。
    info = seal_guard.record_revert_attempt(
        old, actor=actor, session_id=session_id, channel="revert-draft", reason=reason
    )
    raise seal_guard.SealedRevertBlocked(
        canonical,
        reason_code=seal_guard.REASON_CODE_REVERT,
        label_no=str(old.get("label_no") or ""),
        fill_no=str(old.get("fill_no") or ""),
        ref=info,
    )


def list_sealed(limit: int = 500) -> list[dict[str, Any]]:
    """标签封存页的正式已封存集合（草稿解绑轨一律剔出）。"""
    return seal_guard.list_sealed_rows(limit)


def list_unbind_track(limit: int = 500) -> list[dict[str, Any]]:
    """蜜仓解封审计中的现行走解绑草稿轨记录。"""
    return seal_guard.list_unseal_audit(track="unbind_draft", limit=limit)


def list_archive(limit: int = 200) -> list[dict[str, Any]]:
    """旁层只读归档快照清单。"""
    return seal_guard.list_archive_snapshots(limit)


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
    return {"title": "标签封存", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "label_svc.py",
        "title": "标签封存",
        "table": "label_seal",
        "summary": summarize(),
        "note": "标签封存写口只服务本工序；下游可读须走 hive_gate 联读。",
    }


def harvest_snapshot(shift_no: str) -> dict[str, Any]:
    with connect() as conn:
        shift = conn.execute("SELECT * FROM harvest_shift WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)).fetchone()
        hive = None
        if shift:
            hive = conn.execute("SELECT * FROM hive_registry WHERE hive_no=? ORDER BY id DESC LIMIT 1", (shift["hive_no"],)).fetchone()
        comb = conn.execute("SELECT * FROM comb_sample WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)).fetchone()
        extract = conn.execute("SELECT * FROM extract_batch WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)).fetchone()
        moisture = conn.execute("SELECT * FROM moisture_refract WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)).fetchone()
        adul = conn.execute("SELECT * FROM adulteration_screen WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)).fetchone()
        fill = conn.execute("SELECT * FROM fill_batch WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)).fetchone()
        label = None
        if fill:
            label = conn.execute("SELECT * FROM label_seal WHERE fill_no=? ORDER BY id DESC LIMIT 1", (fill["fill_no"],)).fetchone()
    return {
        "shift_no": shift_no,
        "hive": dict(hive) if hive else None,
        "shift": dict(shift) if shift else None,
        "comb": dict(comb) if comb else None,
        "extract": dict(extract) if extract else None,
        "moisture": dict(moisture) if moisture else None,
        "adulteration": dict(adul) if adul else None,
        "fill": dict(fill) if fill else None,
        "label": dict(label) if label else None,
    }


def wax_check_01() -> str:
    """蜂场值班核对 1：标签封存与邻工序对照。"""
    s = summarize()
    return '标签封存核对1 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_02() -> str:
    """蜂场值班核对 2：标签封存与邻工序对照。"""
    s = summarize()
    return '标签封存核对2 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_03() -> str:
    """蜂场值班核对 3：标签封存与邻工序对照。"""
    s = summarize()
    return '标签封存核对3 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_04() -> str:
    """蜂场值班核对 4：标签封存与邻工序对照。"""
    s = summarize()
    return '标签封存核对4 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_05() -> str:
    """蜂场值班核对 5：标签封存与邻工序对照。"""
    s = summarize()
    return '标签封存核对5 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_06() -> str:
    """蜂场值班核对 6：标签封存与邻工序对照。"""
    s = summarize()
    return '标签封存核对6 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_07() -> str:
    """蜂场值班核对 7：标签封存与邻工序对照。"""
    s = summarize()
    return '标签封存核对7 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_08() -> str:
    """蜂场值班核对 8：标签封存与邻工序对照。"""
    s = summarize()
    return '标签封存核对8 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_09() -> str:
    """蜂场值班核对 9：标签封存与邻工序对照。"""
    s = summarize()
    return '标签封存核对9 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_10() -> str:
    """蜂场值班核对 10：标签封存与邻工序对照。"""
    s = summarize()
    return '标签封存核对10 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_11() -> str:
    """蜂场值班核对 11：标签封存与邻工序对照。"""
    s = summarize()
    return '标签封存核对11 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_12() -> str:
    """蜂场值班核对 12：标签封存与邻工序对照。"""
    s = summarize()
    return '标签封存核对12 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_13() -> str:
    """蜂场值班核对 13：标签封存与邻工序对照。"""
    s = summarize()
    return '标签封存核对13 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_14() -> str:
    """蜂场值班核对 14：标签封存与邻工序对照。"""
    s = summarize()
    return '标签封存核对14 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_15() -> str:
    """蜂场值班核对 15：标签封存与邻工序对照。"""
    s = summarize()
    return '标签封存核对15 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_16() -> str:
    """蜂场值班核对 16：标签封存与邻工序对照。"""
    s = summarize()
    return '标签封存核对16 total=' + str(s['total']) + ' by=' + str(s['by_status'])


def wax_bundle() -> list[str]:
    return [fn() for fn in [wax_check_01, wax_check_02, wax_check_03, wax_check_04, wax_check_05, wax_check_06, wax_check_07, wax_check_08, wax_check_09, wax_check_10, wax_check_11, wax_check_12, wax_check_13, wax_check_14, wax_check_15, wax_check_16]]
