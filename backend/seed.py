# -*- coding: utf-8 -*-
from __future__ import annotations
from db import connect, ensure_db, now_iso


def seed_data() -> None:
    ensure_db()
    with connect() as conn:
        if conn.execute("SELECT COUNT(*) AS c FROM hive_registry").fetchone()["c"]:
            return
        ts = now_iso()
        hives = [
            ("HV-梅林01", "梅林坝", 24, "正式", "主产群"),
            ("HV-梅林02", "梅林坝", 20, "草稿", "待建档"),
            ("HV-茶花03", "茶花谷", 22, "休蜂", "越冬"),
            ("HV-江岸04", "江岸台", 26, "正式", "高封盖"),
            ("HV-松岗05", "松岗岭", 18, "正式", "春摇"),
            ("HV-石径06", "石径坞", 21, "草稿", "样例阻断"),
        ]
        for no, yard, frames, st, note in hives:
            conn.execute(
                "INSERT INTO hive_registry(hive_no, yard, frames, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                (no, yard, frames, st, note, "seed", ts, ts),
            )
        shifts = [
            ("SH-梅林01", "HV-梅林01", 42.0, "已收工"),
            ("SH-江岸04", "HV-江岸04", 41.0, "采蜜中"),
            ("SH-松岗05", "HV-松岗05", 40.5, "待开"),
            ("SH-茶花03", "HV-茶花03", 39.0, "待开"),
        ]
        for sno, hno, tb, st in shifts:
            conn.execute(
                "INSERT INTO harvest_shift(shift_no, hive_no, target_baum, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                (sno, hno, tb, st, "seed", "seed", ts, ts),
            )
        conn.execute(
            "INSERT INTO comb_sample(sample_no, shift_no, cells_pct, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("CB-01", "SH-梅林01", 85.0, "已抽", "seed", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO comb_sample(sample_no, shift_no, cells_pct, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("CB-02", "SH-江岸04", 0.0, "未抽", "seed", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO extract_batch(extract_no, shift_no, kg, gap_hours, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            ("EX-01", "SH-梅林01", 128.0, 80.0, "已落桶", "seed", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO extract_batch(extract_no, shift_no, kg, gap_hours, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            ("EX-02", "SH-江岸04", 0.0, 24.0, "待摇", "间隔未满样例", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO moisture_refract(refract_no, shift_no, brix, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("MR-01", "SH-梅林01", 18.2, "已测", "seed", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO moisture_refract(refract_no, shift_no, brix, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("MR-02", "SH-江岸04", 0.0, "未测", "seed", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO adulteration_screen(screen_no, shift_no, flag, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("AD-01", "SH-梅林01", "无异常", "已清", "seed", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO adulteration_screen(screen_no, shift_no, flag, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("AD-02", "SH-江岸04", "待查", "未清", "seed", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO fill_batch(fill_no, shift_no, liters, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("FL-01", "SH-梅林01", 520.0, "已完成", "seed", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO label_seal(label_no, fill_no, batch_code, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("LB-01", "FL-01", "WX2026-01", "已封存", "seed", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO label_seal(label_no, fill_no, batch_code, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("LB-02", "FL-01", "WX-DRAFT", "草稿", "seed", "seed", ts, ts),
        )
        # LB-易武-01：任务主夹具，沿主链逐页齐备后由激光封存封签（本链只拦它回改草稿）。
        conn.execute(
            "INSERT INTO hive_registry(hive_no, yard, frames, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("HV-易武-01", "易武茶山", 30.0, "正式", "LB-易武-01 封签主群", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO harvest_shift(shift_no, hive_no, target_baum, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("SH-易武-01", "HV-易武-01", 42.5, "已收工", "易武班次", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO comb_sample(sample_no, shift_no, cells_pct, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("CB-易武-01", "SH-易武-01", 88.0, "已抽", "易武巢脾抽检合格", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO extract_batch(extract_no, shift_no, kg, gap_hours, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            ("EX-易武-01", "SH-易武-01", 96.0, 96.0, "已落桶", "易武摇蜜落桶", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO moisture_refract(refract_no, shift_no, brix, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("MR-易武-01", "SH-易武-01", 18.6, "已测", "易武水分折射达标", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO adulteration_screen(screen_no, shift_no, flag, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("AD-易武-01", "SH-易武-01", "无异常", "已清", "易武掺假筛查已清", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO fill_batch(fill_no, shift_no, liters, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("FL-易武-01", "SH-易武-01", 430.0, "已完成", "易武灌装批完成", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO label_seal(label_no, fill_no, batch_code, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("LB-易武-01", "FL-易武-01", "YW-2026-YIWU-01", "已封存", "激光封存 LB-易武-01", "seed", ts, ts),
        )
        conn.commit()


def seed_status_counts() -> dict[str, int]:
    ensure_db()
    with connect() as conn:
        return {
            "hive_registry": conn.execute("SELECT COUNT(*) c FROM hive_registry").fetchone()["c"],
            "harvest_shift": conn.execute("SELECT COUNT(*) c FROM harvest_shift").fetchone()["c"],
            "comb_sample": conn.execute("SELECT COUNT(*) c FROM comb_sample").fetchone()["c"],
            "extract_batch": conn.execute("SELECT COUNT(*) c FROM extract_batch").fetchone()["c"],
            "moisture_refract": conn.execute("SELECT COUNT(*) c FROM moisture_refract").fetchone()["c"],
            "adulteration_screen": conn.execute("SELECT COUNT(*) c FROM adulteration_screen").fetchone()["c"],
            "fill_batch": conn.execute("SELECT COUNT(*) c FROM fill_batch").fetchone()["c"],
            "label_seal": conn.execute("SELECT COUNT(*) c FROM label_seal").fetchone()["c"],
        }
