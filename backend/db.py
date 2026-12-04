# -*- coding: utf-8 -*-
from __future__ import annotations
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DATA = Path(os.environ.get("WAXCOMB_DATA") or "/data")
DB_PATH = DATA / "waxcomb.sqlite3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  password TEXT NOT NULL,
  role TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS hive_registry(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  hive_no TEXT NOT NULL, yard TEXT NOT NULL, frames REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS harvest_shift(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  shift_no TEXT NOT NULL, hive_no TEXT NOT NULL, target_baum REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS comb_sample(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  sample_no TEXT NOT NULL, shift_no TEXT NOT NULL, cells_pct REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS extract_batch(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  extract_no TEXT NOT NULL, shift_no TEXT NOT NULL, kg REAL NOT NULL, gap_hours REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS moisture_refract(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  refract_no TEXT NOT NULL, shift_no TEXT NOT NULL, brix REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS adulteration_screen(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  screen_no TEXT NOT NULL, shift_no TEXT NOT NULL, flag TEXT NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS fill_batch(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  fill_no TEXT NOT NULL, shift_no TEXT NOT NULL, liters REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS label_seal(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  label_no TEXT NOT NULL, fill_no TEXT NOT NULL, batch_code TEXT NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT,
  refuse_reason TEXT
);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  table_name TEXT, row_id INTEGER, action TEXT, detail TEXT, actor TEXT, created_at TEXT
);
-- LB-易武-01 封签回改链 · 蜂群切流账册：已封存键切流、拒回刷逐笔留账。
CREATE TABLE IF NOT EXISTS hive_route_ledger(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  route_key TEXT NOT NULL,
  fill_no TEXT,
  shift_no TEXT,
  hive_no TEXT,
  event TEXT NOT NULL,
  window_token TEXT,
  result TEXT NOT NULL,
  reason TEXT,
  detail TEXT,
  actor TEXT,
  created_at TEXT
);
-- 同窗锁：跨线程/跨会话/跨进程的原子锁（lock_key 主键去重）。
CREATE TABLE IF NOT EXISTS seal_window_lock(
  lock_key TEXT PRIMARY KEY,
  holder TEXT NOT NULL,
  actor TEXT,
  session_id TEXT,
  created_at TEXT,
  expires_at TEXT
);
-- LB-易武-01 封签回改链 · 蜜仓解封审计账册：双轨分流
--   track='archive_snapshot' 旁层只读归档快照轨；
--   track='unbind_draft'     现行走解绑草稿意图轨（不落 label_seal 草稿条）。
CREATE TABLE IF NOT EXISTS honey_unseal_audit(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  audit_no TEXT NOT NULL,
  track TEXT NOT NULL,
  label_no TEXT NOT NULL,
  fill_no TEXT,
  shift_no TEXT,
  hive_no TEXT,
  action TEXT NOT NULL,
  outcome TEXT NOT NULL,
  reason TEXT,
  snapshot_json TEXT,
  window_token TEXT,
  actor TEXT,
  created_at TEXT
);
-- 旁层装订的只读归档快照（append-only）：封存条 + 全链灌装指针快照。
CREATE TABLE IF NOT EXISTS label_archive_snapshot(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  label_no TEXT NOT NULL,
  fill_no TEXT,
  snapshot_json TEXT NOT NULL,
  bound_at TEXT,
  actor TEXT
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    DATA.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def ensure_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        # 旧库平滑迁移：label_seal 增加“拒因留标签条”列（新库建表已含）。
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(label_seal)").fetchall()}
        if "refuse_reason" not in cols:
            conn.execute("ALTER TABLE label_seal ADD COLUMN refuse_reason TEXT")
        conn.commit()


def audit(table: str, row_id: int, action: str, detail: str, actor: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_log(table_name, row_id, action, detail, actor, created_at) VALUES (?,?,?,?,?,?)",
            (table, row_id, action, detail, actor, now_iso()),
        )
        conn.commit()
