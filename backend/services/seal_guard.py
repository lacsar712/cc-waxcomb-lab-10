# -*- coding: utf-8 -*-
"""LB-易武-01 · 封签回改链统一守卫（label_svc 解绑通道 / hive_gate 同窗锁 /
fill_svc 灌装旁灯 三个口共用，杜绝“假绿只改一处”）。

业务铁律（本链只拦一件事）：
- 已激光封存（status='已封存'）的标签键，禁止经任何通道回改/再写为草稿；
- 拒绝时：拒因写回标签条（refuse_reason + note 留痕），标签仍已封存，
  label_seal 不增草稿行、封存键不双写；
- 已封存键写入「蜂群切流账册」hive_route_ledger 并拒回刷；
- 回改意图进「蜜仓解封审计账册」honey_unseal_audit 双轨分流：
  archive_snapshot（旁层只读归档快照）+ unbind_draft（现行走解绑草稿轨，
  只留账，不物化 label_seal 草稿条）；
- 同窗锁 seal_window_lock 以 lock_key 主键原子去重，跨线程/会话/进程生效；
- 灌装指针 fill_no 与封存键 label_no 全程分栏，对账时显式连接，不得对混。
"""
from __future__ import annotations

import json
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from db import audit, connect, now_iso
import db as _db

SEALED = "已封存"
DRAFT = "草稿"
VOID = "作废"

REASON_CODE_REVERT = "SEALED_NO_REVERT_DRAFT"
REASON_CODE_SHADOW = "SEALED_KEY_SHADOW_DRAFT_BLOCKED"

LOCK_PREFIX = "label-revert:"


class SealedRevertBlocked(ValueError):
    """已封存标签回改草稿被本链硬拦（HTTP 层映射 409）。"""

    def __init__(
        self,
        message: str,
        *,
        reason_code: str = REASON_CODE_REVERT,
        label_no: str | None = None,
        fill_no: str | None = None,
        ref: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.reason_code = reason_code
        self.label_no = label_no
        self.fill_no = fill_no
        self.ref = ref or {}


def canonical_revert_reason(label_no: str | None) -> str:
    return (
        f"已封存标签 {label_no or ''} 已激光封签，本链只拦已封签回改草稿："
        "拒绝回刷草稿态，拒因已留标签条并分流蜂群切流账册与蜜仓解封审计。"
    )


def revert_lock_key(label_no: str) -> str:
    return f"{LOCK_PREFIX}{label_no}"


# ---------------------------------------------------------------------------
# 封存集合读取（正式封存集合是所有灯的权威）
# ---------------------------------------------------------------------------

def find_sealed_by_label_no(conn: sqlite3.Connection, label_no: str) -> dict[str, Any] | None:
    r = conn.execute(
        "SELECT * FROM label_seal WHERE label_no=? AND status=? ORDER BY id DESC LIMIT 1",
        (label_no, SEALED),
    ).fetchone()
    return dict(r) if r else None


def find_sealed_by_fill(conn: sqlite3.Connection, fill_no: str) -> dict[str, Any] | None:
    r = conn.execute(
        "SELECT * FROM label_seal WHERE fill_no=? AND status=? ORDER BY id DESC LIMIT 1",
        (fill_no, SEALED),
    ).fetchone()
    return dict(r) if r else None


def find_blocking_sealed(label_no: str | None = None, fill_no: str | None = None) -> dict[str, Any] | None:
    """返回与给定封存键/灌装指针相撞的已封存条（没有则 None）。"""
    with connect() as conn:
        if label_no:
            row = find_sealed_by_label_no(conn, str(label_no))
            if row:
                return row
        if fill_no:
            row = find_sealed_by_fill(conn, str(fill_no))
            if row:
                return row
    return None


def list_sealed_rows(limit: int = 500) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM label_seal WHERE status=? ORDER BY id DESC LIMIT ?",
            (SEALED, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def sealed_rows_for_fill(fill_no: str) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM label_seal WHERE fill_no=? AND status=? ORDER BY id",
            (fill_no, SEALED),
        ).fetchall()
    return [dict(r) for r in rows]


def draft_shadows_for_fill(fill_no: str) -> list[dict[str, Any]]:
    """同一灌装指针下的草稿条（含封后对裂/偷回影子）。"""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM label_seal WHERE fill_no=? AND status=? ORDER BY id",
            (fill_no, DRAFT),
        ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# 同窗锁（DB 原子主键锁；跨线程/会话/进程）
# ---------------------------------------------------------------------------

def acquire_window_lock(
    lock_key: str,
    actor: str = "联读席",
    session_id: str | None = None,
    ttl_seconds: int = 120,
) -> str | None:
    """抢占同窗锁，成功返回 holder 令牌；已被持有时返回 None。"""
    token = secrets.token_hex(12)
    now_dt = datetime.now(timezone.utc)
    expires = (now_dt + timedelta(seconds=ttl_seconds)).astimezone().isoformat(timespec="seconds")
    with connect() as conn:
        conn.execute("DELETE FROM seal_window_lock WHERE expires_at < ?", (now_iso(),))
        try:
            conn.execute(
                "INSERT INTO seal_window_lock(lock_key, holder, actor, session_id,"
                " created_at, expires_at) VALUES (?,?,?,?,?,?)",
                (lock_key, token, actor, session_id, now_iso(), expires),
            )
            conn.commit()
        except sqlite3.IntegrityError:
            return None
    return token


def release_window_lock(lock_key: str, token: str | None = None) -> bool:
    with connect() as conn:
        if token:
            cur = conn.execute(
                "DELETE FROM seal_window_lock WHERE lock_key=? AND holder=?",
                (lock_key, token),
            )
        else:
            cur = conn.execute("DELETE FROM seal_window_lock WHERE lock_key=?", (lock_key,))
        conn.commit()
        return int(cur.rowcount or 0) > 0


# ---------------------------------------------------------------------------
# 只读归档快照（旁层装订）
# ---------------------------------------------------------------------------

def build_archive_snapshot(label: dict[str, Any]) -> dict[str, Any]:
    """把封存标签条与其全链灌装指针装订成只读快照（JSON 可序列化）。"""
    fill_no = label.get("fill_no")
    snapshot: dict[str, Any] = {"archived_at": now_iso(), "label": dict(label), "chain_pointers": {}}
    with connect() as conn:
        fill = None
        shift = None
        hive = None
        if fill_no:
            fill = conn.execute(
                "SELECT * FROM fill_batch WHERE fill_no=? ORDER BY id DESC LIMIT 1", (fill_no,)
            ).fetchone()
        if fill:
            fill = dict(fill)
            snapshot["fill"] = fill
            snapshot["chain_pointers"]["fill_no"] = fill.get("fill_no")
            shift_no = fill.get("shift_no")
            shift_row = conn.execute(
                "SELECT * FROM harvest_shift WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)
            ).fetchone()
            if shift_row:
                shift = dict(shift_row)
                snapshot["shift"] = shift
                snapshot["chain_pointers"]["shift_no"] = shift.get("shift_no")
                hive_row = conn.execute(
                    "SELECT * FROM hive_registry WHERE hive_no=? ORDER BY id DESC LIMIT 1",
                    (shift.get("hive_no"),),
                ).fetchone()
                if hive_row:
                    hive = dict(hive_row)
                    snapshot["hive"] = hive
                    snapshot["chain_pointers"]["hive_no"] = hive.get("hive_no")
            for table, key_col in (
                ("comb_sample", "sample_no"),
                ("extract_batch", "extract_no"),
                ("moisture_refract", "refract_no"),
                ("adulteration_screen", "screen_no"),
            ):
                if shift:
                    row = conn.execute(
                        f"SELECT * FROM {table} WHERE shift_no=? ORDER BY id DESC LIMIT 1",
                        (shift["shift_no"],),
                    ).fetchone()
                    if row:
                        snapshot[table] = dict(row)
                        snapshot["chain_pointers"][table] = dict(row).get(key_col)
    return snapshot


# ---------------------------------------------------------------------------
# 拦截记账：拒因留条 + 蜂群切流账册 + 蜜仓解封审计双轨 + 归档快照
# ---------------------------------------------------------------------------

def _write_conn() -> sqlite3.Connection:
    # 动态读取 db.DB_PATH：测试会在同进程内按文件切换隔离账库路径。
    conn = sqlite3.connect(str(_db.DB_PATH), timeout=15.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    return conn


def _bookkeep_blocked(
    sealed: dict[str, Any],
    *,
    actor: str,
    channel: str,
    action: str,
    reason: str,
    session_id: str | None = None,
    detail: dict[str, Any] | None = None,
    operator_note: str | None = None,
) -> dict[str, Any]:
    """在单个 IMMEDIATE 写事务内完成全部留痕，保证同窗并发下不双写标签条。

    reason 是系统裁定的拒因（canonical，必须含“已封存/草稿”口径，落
    refuse_reason 与各账册 reason 列）；operator_note 是联读席提交时自带的
    操作说明，只进 note 留痕与 detail，不得顶替系统拒因。
    """
    label_id = int(sealed["id"])
    label_no = str(sealed["label_no"])
    fill_no = sealed.get("fill_no")
    ts = now_iso()
    lock_key = revert_lock_key(label_no)
    token = acquire_window_lock(lock_key, actor=actor, session_id=session_id)
    window_token = token or f"busy-{secrets.token_hex(6)}"

    snapshot = build_archive_snapshot(sealed)
    snapshot_json = json.dumps(snapshot, ensure_ascii=False)
    shift_no = (snapshot.get("shift") or {}).get("shift_no")
    hive_no = (snapshot.get("hive") or {}).get("hive_no")
    detail_payload = {"channel": channel, "session_id": session_id,
                      "operator_reason": operator_note, **(detail or {})}
    detail_json = json.dumps(detail_payload, ensure_ascii=False)

    conn = _write_conn()
    ids: dict[str, int] = {}
    try:
        conn.execute("BEGIN IMMEDIATE")
        fresh = conn.execute("SELECT * FROM label_seal WHERE id=?", (label_id,)).fetchone()
        if fresh is None:
            conn.execute("ROLLBACK")
            raise ValueError(f"标签记录不存在: id={label_id}")
        fresh = dict(fresh)
        if str(fresh.get("status")) != SEALED:
            # 竞态下条已不是封存态：本守卫不再拦截，交回调用方状态机。
            conn.execute("ROLLBACK")
            return {"blocked": False, "label": fresh}

        marker = f" ［回改拒因 {ts}·{actor}］{reason}"
        if operator_note:
            marker += f"（联读说明：{operator_note}）"
        conn.execute(
            "UPDATE label_seal SET refuse_reason=?, note=COALESCE(note,'')||?, updated_at=? WHERE id=?",
            (reason, marker, ts, label_id),
        )

        cur = conn.execute(
            "INSERT INTO hive_route_ledger(route_key, fill_no, shift_no, hive_no, event,"
            " window_token, result, reason, detail, actor, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (label_no, fill_no, shift_no, hive_no, "SEALED_KEY_ROUTED", window_token,
             "refused_reflush", reason, detail_json, actor, ts),
        )
        ids["route_id"] = int(cur.lastrowid)

        cur = conn.execute(
            "INSERT INTO label_archive_snapshot(label_no, fill_no, snapshot_json, bound_at, actor)"
            " VALUES (?,?,?,?,?)",
            (label_no, fill_no, snapshot_json, ts, actor),
        )
        ids["archive_id"] = int(cur.lastrowid)

        audit_no_arc = "AU-" + secrets.token_hex(6).upper()
        cur = conn.execute(
            "INSERT INTO honey_unseal_audit(audit_no, track, label_no, fill_no, shift_no, hive_no,"
            " action, outcome, reason, snapshot_json, window_token, actor, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (audit_no_arc, "archive_snapshot", label_no, fill_no, shift_no, hive_no,
             "BIND_READONLY_ARCHIVE_SNAPSHOT", "archived", reason, snapshot_json,
             window_token, actor, ts),
        )
        ids["audit_archive_id"] = int(cur.lastrowid)

        audit_no_live = "AU-" + secrets.token_hex(6).upper()
        cur = conn.execute(
            "INSERT INTO honey_unseal_audit(audit_no, track, label_no, fill_no, shift_no, hive_no,"
            " action, outcome, reason, snapshot_json, window_token, actor, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (audit_no_live, "unbind_draft", label_no, fill_no, shift_no, hive_no,
             action, "refused", reason, None, window_token, actor, ts),
        )
        ids["audit_unbind_id"] = int(cur.lastrowid)
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()
        if token:
            release_window_lock(lock_key, token)

    audit("label_seal", label_id, "revert_draft_refused", reason, actor)
    return {
        "blocked": True,
        "reason": reason,
        "operator_reason": operator_note,
        "label_no": label_no,
        "fill_no": fill_no,
        "window_token": window_token,
        **ids,
    }


def record_revert_attempt(
    label: dict[str, Any],
    *,
    actor: str = "联读席",
    session_id: str | None = None,
    channel: str = "label_status",
    reason: str | None = None,
) -> dict[str, Any]:
    """已封存条走“回改草稿/解绑草稿”口时的统一拦截记账。

    入参 reason 是联读席提交的操作说明（可空）；系统拒因始终取
    canonical_revert_reason，保证标签条 refuse_reason / 账册 reason 口径稳定。
    """
    label_no = str(label.get("label_no") or "")
    refusal = canonical_revert_reason(label_no)
    operator_note = reason.strip() if isinstance(reason, str) and reason.strip() else None
    return _bookkeep_blocked(
        label,
        actor=actor,
        channel=channel,
        action="UNBIND_DRAFT_ATTEMPT",
        reason=refusal,
        session_id=session_id,
        detail={"target_status": DRAFT},
        operator_note=operator_note,
    )


def record_shadow_create_attempt(
    payload: dict[str, Any],
    sealed: dict[str, Any],
    *,
    actor: str = "联读席",
) -> dict[str, Any]:
    """绕过回改口、直接往已封存灌装指针下写草稿影子条的拦截记账。"""
    label_no = str(sealed.get("label_no") or "")
    reason = (
        f"已封存键 {label_no} 已激光封签，禁止再写草稿标签（影子条/叠双份）；"
        "草稿写入已拒绝，拒因留标签条并双轨入账。"
    )
    return _bookkeep_blocked(
        sealed,
        actor=actor,
        channel="label_create",
        action="SHADOW_DRAFT_CREATE_BLOCKED",
        reason=reason,
        detail={"attempted_payload": {k: payload.get(k) for k in (
            "label_no", "fill_no", "batch_code", "status")}},
    )


# ---------------------------------------------------------------------------
# 账册读取
# ---------------------------------------------------------------------------

def list_route_ledger(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM hive_route_ledger ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def list_unseal_audit(track: str | None = None, limit: int = 500) -> list[dict[str, Any]]:
    with connect() as conn:
        if track:
            rows = conn.execute(
                "SELECT * FROM honey_unseal_audit WHERE track=? ORDER BY id DESC LIMIT ?",
                (track, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM honey_unseal_audit ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
    return [dict(r) for r in rows]


def list_archive_snapshots(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, label_no, fill_no, snapshot_json, bound_at, actor "
            "FROM label_archive_snapshot ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# 蜜仓侧跨表账实对账
# ---------------------------------------------------------------------------

def reconcile() -> dict[str, Any]:
    with connect() as conn:
        sealed = [dict(r) for r in conn.execute(
            "SELECT * FROM label_seal WHERE status=? ORDER BY id", (SEALED,)).fetchall()]
        drafts = [dict(r) for r in conn.execute(
            "SELECT * FROM label_seal WHERE status=? ORDER BY id", (DRAFT,)).fetchall()]
        fill_nos = {r["fill_no"] for r in conn.execute("SELECT fill_no FROM fill_batch").fetchall()}
        route_count = conn.execute("SELECT COUNT(*) c FROM hive_route_ledger").fetchone()["c"]
        audit_count = conn.execute("SELECT COUNT(*) c FROM honey_unseal_audit").fetchone()["c"]
        archive_count = conn.execute("SELECT COUNT(*) c FROM label_archive_snapshot").fetchone()["c"]

    sealed_by_fill: dict[str, list[dict[str, Any]]] = {}
    for row in sealed:
        sealed_by_fill.setdefault(str(row["fill_no"]), []).append(row)

    split_drafts = [
        {"id": d["id"], "label_no": d["label_no"], "fill_no": d["fill_no"]}
        for d in drafts if str(d["fill_no"]) in sealed_by_fill
    ]
    duplicate_sealed = [
        {"fill_no": fill_no, "label_nos": [r["label_no"] for r in rows]}
        for fill_no, rows in sealed_by_fill.items() if len(rows) > 1
    ]
    pointer_mismatches = [
        {"label_no": r["label_no"], "fill_no": r["fill_no"]}
        for r in sealed if str(r["fill_no"]) not in fill_nos
    ]
    return {
        "ok": not pointer_mismatches and not duplicate_sealed,
        "generated_at": now_iso(),
        "sealed_total": len(sealed),
        "draft_total": len(drafts),
        "sealed_keys": [r["label_no"] for r in sealed],
        "split_drafts": split_drafts,
        "duplicate_sealed": duplicate_sealed,
        "pointer_mismatches": pointer_mismatches,
        "route_ledger_count": route_count,
        "unseal_audit_count": audit_count,
        "archive_count": archive_count,
        "note": "split_drafts 为历史对裂草稿条预警；pointer_mismatches/duplicate_sealed 才是账实不符。",
    }


def key_reconcile(label_no: str) -> dict[str, Any]:
    """单个封存键的账实核对：正式封存零增、同灌装草稿零增、双轨留痕齐全。"""
    with connect() as conn:
        sealed_rows = [dict(r) for r in conn.execute(
            "SELECT * FROM label_seal WHERE label_no=? AND status=?", (label_no, SEALED)).fetchall()]
        all_key_rows = conn.execute(
            "SELECT COUNT(*) c FROM label_seal WHERE label_no=?", (label_no,)
        ).fetchone()["c"]
        fill_no = sealed_rows[0]["fill_no"] if sealed_rows else None
        draft_for_fill = 0
        if fill_no:
            draft_for_fill = conn.execute(
                "SELECT COUNT(*) c FROM label_seal WHERE fill_no=? AND status=?",
                (fill_no, DRAFT),
            ).fetchone()["c"]
        route_events = conn.execute(
            "SELECT COUNT(*) c FROM hive_route_ledger WHERE route_key=?", (label_no,)
        ).fetchone()["c"]
        audit_tracks = {
            r["track"]: r["c"]
            for r in conn.execute(
                "SELECT track, COUNT(*) c FROM honey_unseal_audit WHERE label_no=? GROUP BY track",
                (label_no,),
            ).fetchall()
        }
        archive_snapshots = conn.execute(
            "SELECT COUNT(*) c FROM label_archive_snapshot WHERE label_no=?", (label_no,)
        ).fetchone()["c"]
    return {
        "label_no": label_no,
        "fill_no": fill_no,
        "sealed_rows": len(sealed_rows),
        "all_rows_with_key": all_key_rows,
        "draft_rows_for_fill": draft_for_fill,
        "formal_sealed_zero_add": (
            len(sealed_rows) == 1 and all_key_rows == 1 and draft_for_fill == 0
        ),
        "route_events": route_events,
        "audit_tracks": audit_tracks,
        "archive_snapshots": archive_snapshots,
    }
