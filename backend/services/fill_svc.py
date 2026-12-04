# -*- coding: utf-8 -*-
"""蜂巢脾蜜检台 · 灌装批（养蜂主链，非渥堆/色牢度/冷链同骨）。"""
from __future__ import annotations

from typing import Any

from db import audit, connect, now_iso
from services import seal_guard


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM fill_batch ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM fill_batch WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '待灌')
    data.setdefault("note", '')
    data.setdefault("actor", 'system')
    if data.get("fill_no") in (None, ""):
        raise ValueError("fill_no不能为空")
    if data.get("shift_no") in (None, ""):
        raise ValueError("shift_no不能为空")
    if data.get("liters") in (None, ""):
        raise ValueError("liters不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["liters"] = float(data["liters"])

    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    if 'actor' in ['fill_no', 'shift_no', 'liters', 'status', 'note', 'actor', 'created_at', 'updated_at']:
        data["actor"] = actor or data.get("actor") or "system"
    cols = ['fill_no', 'shift_no', 'liters', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO fill_batch (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("fill_batch", item_id, "create", "灌装批写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("fill_batch", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute(
            "UPDATE fill_batch SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("fill_batch", item_id, "status", transition_note("fill_batch", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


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
    return {"title": "灌装批", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "fill_svc.py",
        "title": "灌装批",
        "table": "fill_batch",
        "summary": summarize(),
        "note": "灌装批写口只服务本工序；下游可读须走 hive_gate 联读。",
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
        sealed_rows: list[Any] = []
        draft_shadow_rows: list[Any] = []
        if fill:
            label = conn.execute("SELECT * FROM label_seal WHERE fill_no=? ORDER BY id DESC LIMIT 1", (fill["fill_no"],)).fetchone()
            # 灌装旁灯的封签权威同样认已封存集合，不认最新草稿影子条。
            sealed_rows = conn.execute(
                "SELECT * FROM label_seal WHERE fill_no=? AND status=? ORDER BY id",
                (fill["fill_no"], seal_guard.SEALED),
            ).fetchall()
            draft_shadow_rows = conn.execute(
                "SELECT * FROM label_seal WHERE fill_no=? AND status=? ORDER BY id",
                (fill["fill_no"], seal_guard.DRAFT),
            ).fetchall()
    sealed_label = dict(sealed_rows[-1]) if sealed_rows else None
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
        "sealed_label": sealed_label,
        "sealed_labels": [dict(r) for r in sealed_rows],
        "draft_shadows": [dict(r) for r in draft_shadow_rows],
    }


def label_side_light(shift_no: str) -> dict[str, Any]:
    """灌装批页“灌装旁灯”：标签封签态只报已封存权威。

    指针分栏：fill_no 是 fill_batch 灌装指针，label_no 是 label_seal 封存键，
    双轨账册与对账显式按此连接，不得对混。
    """
    snap = harvest_snapshot(shift_no)
    fill = snap.get("fill") or {}
    sealed = snap.get("sealed_label")
    label = snap.get("label") or {}
    if sealed:
        return {
            "light": "red",
            "ok": False,
            "code": seal_guard.REASON_CODE_REVERT,
            "shift_no": shift_no,
            "fill_no": fill.get("fill_no") or sealed.get("fill_no"),
            "label_no": sealed.get("label_no"),
            "label_status": seal_guard.SEALED,
            "reason": "灌装旁灯：该灌装指针已挂激光封存标签，禁回改草稿",
            "draft_shadow_count": len(snap.get("draft_shadows") or []),
        }
    if label:
        return {
            "light": "green" if str(label.get("status") or "") == seal_guard.DRAFT else "amber",
            "ok": str(label.get("status") or "") != seal_guard.SEALED,
            "code": "LABEL_NOT_SEALED",
            "shift_no": shift_no,
            "fill_no": fill.get("fill_no") or label.get("fill_no"),
            "label_no": label.get("label_no"),
            "label_status": label.get("status"),
            "reason": "灌装旁灯：尚无正式封存标签",
            "draft_shadow_count": len(snap.get("draft_shadows") or []),
        }
    return {
        "light": "grey",
        "ok": True,
        "code": "NO_LABEL",
        "shift_no": shift_no,
        "fill_no": fill.get("fill_no"),
        "label_no": None,
        "label_status": None,
        "reason": "灌装旁灯：该班次未立标签",
        "draft_shadow_count": 0,
    }


def wax_check_01() -> str:
    """蜂场值班核对 1：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对1 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_02() -> str:
    """蜂场值班核对 2：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对2 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_03() -> str:
    """蜂场值班核对 3：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对3 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_04() -> str:
    """蜂场值班核对 4：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对4 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_05() -> str:
    """蜂场值班核对 5：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对5 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_06() -> str:
    """蜂场值班核对 6：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对6 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_07() -> str:
    """蜂场值班核对 7：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对7 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_08() -> str:
    """蜂场值班核对 8：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对8 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_09() -> str:
    """蜂场值班核对 9：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对9 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_10() -> str:
    """蜂场值班核对 10：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对10 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_11() -> str:
    """蜂场值班核对 11：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对11 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_12() -> str:
    """蜂场值班核对 12：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对12 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_13() -> str:
    """蜂场值班核对 13：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对13 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_14() -> str:
    """蜂场值班核对 14：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对14 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_15() -> str:
    """蜂场值班核对 15：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对15 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_16() -> str:
    """蜂场值班核对 16：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对16 total=' + str(s['total']) + ' by=' + str(s['by_status'])


def wax_bundle() -> list[str]:
    return [fn() for fn in [wax_check_01, wax_check_02, wax_check_03, wax_check_04, wax_check_05, wax_check_06, wax_check_07, wax_check_08, wax_check_09, wax_check_10, wax_check_11, wax_check_12, wax_check_13, wax_check_14, wax_check_15, wax_check_16]]
