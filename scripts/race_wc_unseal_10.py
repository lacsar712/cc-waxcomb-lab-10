#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""race_wc_unseal_10 · LB-易武-01 双会话同窗解绑草稿竞态脚本（已登记）。

场景：
  标签 LB-易武-01 早已激光封存（沿 蜂群册→采蜜班次→巢脾抽检→摇蜜落桶→
  水分折射→掺假筛查→灌装批→标签封存 逐页齐备）。两名联读席各持一个登录
  会话，在同一刻对同一封存样调用“回改草稿/解绑草稿”口。

过关口径（与 tests/test_wc_f10_bk_c.py 一致）：
  1. 两端不得都成功（修复前的争用失败测：两端解绑都成功、草稿行叠双份）；
  2. LB-易武-01 在 label_seal 中仍唯一且 status=已封存（正式封存零增）；
  3. 灌装指针 FL-易武-01 下草稿行零增；
  4. 蜂群切流账册 / 蜜仓解封审计双轨逐次留痕；
  5. hive_gate 齐套灯与 fill_svc 灌装旁灯均为红（不得假绿）；
  6. 蜜仓侧跨表账实对账通过（指针无 mismatch、无重复封存）。

用法：
  python scripts/race_wc_unseal_10.py                 # 自动起临时服务跑竞态
  python scripts/race_wc_unseal_10.py --base http://127.0.0.1:13609
环境：
  WAXCOMB_RACE_BASE   等价 --base（指向已在运行的服务则不再自启）
  WAXCOMB_RACE_PORT   自启服务端口（默认 13610）
  WAXCOMB_RACE_DATA   自启服务的数据目录（默认临时目录）
  WAXCOMB_RACE_REPORT 报告输出路径（默认 <repo>/reports/race_wc_unseal_10.json）
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import urllib.parse
import http.cookiejar
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"

LABEL_NO = "LB-易武-01"
FILL_NO = "FL-易武-01"
SHIFT_NO = "SH-易武-01"
Q_SHIFT = urllib.parse.quote(SHIFT_NO, safe="")
USERNAME = os.environ.get("WAXCOMB_RACE_USER", "dispatcher")
PASSWORD = os.environ.get("WAXCOMB_RACE_PASS", "waxcomb")


# ---------------------------------------------------------------------------
# 极简 JSON HTTP 客户端（仅用标准库；每会话独立 CookieJar）
# ---------------------------------------------------------------------------

class Session:
    def __init__(self) -> None:
        self.jar = http.cookiejar.CookieJar()
        # 本地实验台直连，显式绕过环境代理，避免回环请求被代理拖慢/改写。
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar),
            urllib.request.ProxyHandler({}),
        )

    def request(self, method: str, url: str, body: dict | None = None, timeout: float = 30.0):
        data = None
        headers = {"Accept": "application/json"}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                status = resp.status
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", errors="replace")
            status = e.code
        try:
            parsed = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            parsed = {"_raw": raw}
        return status, parsed

    def login(self, base: str) -> bool:
        status, body = self.request("POST", base + "/api/login",
                                    {"username": USERNAME, "password": PASSWORD})
        return status == 200 and bool(body.get("ok"))


def wait_for_server(base: str, timeout: float = 40.0) -> bool:
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with direct.open(base + "/login", timeout=3) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.5)
    return False


def start_server(port: int, data_dir: Path) -> subprocess.Popen:
    env = dict(os.environ)
    env.update({
        "WAXCOMB_DATA": str(data_dir),
        "WAXCOMB_PORT": str(port),
        "WAXCOMB_FRONTEND": str(FRONTEND),
        "PYTHONPATH": str(BACKEND) + (os.pathsep + env.get("PYTHONPATH", "")),
    })
    log = open(data_dir / "race_server.log", "wb")
    proc = subprocess.Popen(
        [sys.executable, str(BACKEND / "main.py")],
        cwd=str(BACKEND), env=env, stdout=log, stderr=subprocess.STDOUT,
    )
    if not wait_for_server(f"http://127.0.0.1:{port}"):
        out = (data_dir / "race_server.log").read_text(errors="replace") if (data_dir / "race_server.log").exists() else ""
        proc.terminate()
        raise RuntimeError(f"竞态服务启动失败，日志尾部:\n{out[-2000:]}")
    return proc


# ---------------------------------------------------------------------------
# 幂等补齐 LB-易武-01 全链（外部旧库目标时使用；全新 seed 库已自带）
# ---------------------------------------------------------------------------

CHAIN = [
    ("/api/hives", {"hive_no": "HV-易武-01", "yard": "易武茶山", "frames": 30,
                   "status": "正式", "note": "race 补齐"}),
    ("/api/harvests", {"shift_no": SHIFT_NO, "hive_no": "HV-易武-01",
                       "target_baum": 42.5, "status": "已收工", "note": "race 补齐"}),
    ("/api/combs", {"sample_no": "CB-易武-01", "shift_no": SHIFT_NO,
                    "cells_pct": 88.0, "status": "已抽", "note": "race 补齐"}),
    ("/api/extracts", {"extract_no": "EX-易武-01", "shift_no": SHIFT_NO,
                       "kg": 96.0, "gap_hours": 96.0, "status": "已落桶", "note": "race 补齐"}),
    ("/api/moistures", {"refract_no": "MR-易武-01", "shift_no": SHIFT_NO,
                       "brix": 18.6, "status": "已测", "note": "race 补齐"}),
    ("/api/adulterations", {"screen_no": "AD-易武-01", "shift_no": SHIFT_NO,
                            "flag": "无异常", "status": "已清", "note": "race 补齐"}),
    ("/api/fills", {"fill_no": FILL_NO, "shift_no": SHIFT_NO,
                    "liters": 430.0, "status": "已完成", "note": "race 补齐"}),
]


def ensure_chain(sess: Session, base: str) -> int:
    for path, payload in CHAIN:
        status, body = sess.request("GET", base + path)
        rows = body.get("items") if isinstance(body, dict) else None
        field = {
            "/api/hives": "hive_no",
            "/api/harvests": "shift_no",
            "/api/combs": "sample_no",
            "/api/extracts": "extract_no",
            "/api/moistures": "refract_no",
            "/api/adulterations": "screen_no",
            "/api/fills": "fill_no",
        }[path]
        key = payload.get(field)
        exists = any(r.get(field) == key for r in (rows or []))
        if not exists:
            st, _b = sess.request("POST", base + path, payload)
            if st not in (200, 201):
                raise RuntimeError(f"补齐主链失败 {path}: HTTP {st} {_b}")
    # 标签 LB-易武-01：取封存集合中的 id；没有则建封存条。
    status, body = sess.request("GET", base + "/api/labels/sealed")
    sealed = body.get("items") or []
    for r in sealed:
        if r.get("label_no") == LABEL_NO:
            return int(r["id"])
    status, body = sess.request("GET", base + "/api/labels")
    all_labels = body.get("items") or []
    existing = next((r for r in all_labels if r.get("label_no") == LABEL_NO), None)
    if existing is not None:
        if existing.get("status") != "已封存":
            st, b = sess.request("POST", f"{base}/api/labels/{existing['id']}/status",
                                 {"status": "已封存"})
            if st != 200:
                raise RuntimeError(f"封存 LB-易武-01 失败: {st} {b}")
        return int(existing["id"])
    st, b = sess.request("POST", base + "/api/labels", {
        "label_no": LABEL_NO, "fill_no": FILL_NO, "batch_code": "YW-2026-YIWU-01",
        "status": "已封存", "note": "race 夹具激光封存",
    })
    if st != 200:
        raise RuntimeError(f"创建封存标签 LB-易武-01 失败: {st} {b}")
    return int(b["item"]["id"])


# ---------------------------------------------------------------------------
# 竞态主体
# ---------------------------------------------------------------------------

def run_race(base: str, report_path: Path) -> int:
    checks: list[dict] = []

    def record(name: str, ok: bool, detail: Any) -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False)[:300]}")

    admin = Session()
    if not admin.login(base):
        print("FATAL: dispatcher 登录失败")
        return 2
    label_id = ensure_chain(admin, base)
    record("fixture_lb_yiwu_01_sealed", label_id > 0, {"label_id": label_id})

    # 两个联读会话各自登录，同刻发起解绑草稿。
    sessions = []
    for side in (1, 2):
        s = Session()
        if not s.login(base):
            record(f"session_{side}_login", False, {})
            return 2
        sessions.append(s)

    barrier = threading.Barrier(2)
    results: list[dict] = []
    rlock = threading.Lock()

    def fire(side: int, sess: Session) -> None:
        barrier.wait(timeout=15)
        t0 = time.time()
        st, body = sess.request(
            "POST", f"{base}/api/labels/{label_id}/revert-draft",
            {"session_id": f"race-wc-unseal-10-sess-{side}",
             "reason": "race_wc_unseal_10 双会话同窗回改草稿"},
        )
        dt = round((time.time() - t0) * 1000, 1)
        with rlock:
            results.append({"side": side, "http_status": st, "elapsed_ms": dt,
                            "error": body.get("error"), "reason_code": body.get("reason_code"),
                            "label_no": body.get("label_no"), "ref": body.get("ref")})

    with ThreadPoolExecutor(max_workers=2) as pool:
        futs = [pool.submit(fire, i + 1, s) for i, s in enumerate(sessions)]
        for f in futs:
            f.result(timeout=60)
    results.sort(key=lambda r: r["side"])
    print("竞态响应:", json.dumps(results, ensure_ascii=False))

    both_succeeded = all(r["http_status"] == 200 for r in results)
    any_success = any(r["http_status"] == 200 for r in results)
    record("race_both_unbind_blocked", not both_succeeded and not any_success,
           {"results": results})
    record("race_each_returned_refusal_contract",
           all(r["http_status"] in (400, 409) and r.get("reason_code") for r in results),
           {"results": results})

    # 标签条账实：唯一、仍封存、拒因留条。
    st, body = admin.request("GET", base + "/api/labels")
    labels = body.get("items") or []
    yiwu_rows = [r for r in labels if r.get("label_no") == LABEL_NO]
    record("label_key_unique_and_still_sealed",
           len(yiwu_rows) == 1 and yiwu_rows[0].get("status") == "已封存",
           {"rows": [{k: r.get(k) for k in ("id", "label_no", "status", "refuse_reason", "note")}
                     for r in yiwu_rows]})
    record("refusal_reason_stays_on_label_row",
           bool(yiwu_rows and yiwu_rows[0].get("refuse_reason")),
           {"refuse_reason": yiwu_rows[0].get("refuse_reason") if yiwu_rows else None})
    draft_for_fill = [r for r in labels if r.get("fill_no") == FILL_NO and r.get("status") == "草稿"]
    record("no_draft_row_under_sealed_fill", len(draft_for_fill) == 0,
           {"draft_rows": [r.get("label_no") for r in draft_for_fill]})

    st, sealed_body = admin.request("GET", base + "/api/labels/sealed")
    sealed_nos = [r.get("label_no") for r in (sealed_body.get("items") or [])]
    record("sealed_page_reads_sealed_set_only", LABEL_NO in sealed_nos and
           all(r.get("status") == "已封存" for r in (sealed_body.get("items") or [])),
           {"sealed_count": len(sealed_nos), "has_yiwu": LABEL_NO in sealed_nos})

    # 联读齐套灯 / 灌装旁灯不得假绿。
    st, snap = admin.request("GET", base + f"/api/gate/snapshot?shift_no={Q_SHIFT}")
    checks_map = {c.get("code"): c for c in (snap.get("readiness") or {}).get("checks", [])}
    rev = checks_map.get("revert_draft") or {}
    seal = checks_map.get("seal_label") or {}
    record("gate_readiness_revert_light_red", rev.get("ok") is False and seal.get("ok") is False,
           {"revert_draft": rev, "seal_label": seal,
            "sealed_label": (snap.get("sealed_label") or {}).get("label_no"),
            "shadow_count": len(snap.get("draft_shadows") or [])})

    st, side = admin.request("GET", base + f"/api/fills/side-light?shift_no={Q_SHIFT}")
    record("fill_svc_side_light_red", side.get("light") == "red" and side.get("ok") is False
           and side.get("label_no") == LABEL_NO and side.get("fill_no") == FILL_NO, side)

    # 双轨账册留痕。
    st, route_body = admin.request("GET", base + "/api/gate/route-ledger")
    route_rows = [r for r in (route_body.get("items") or []) if r.get("route_key") == LABEL_NO]
    record("hive_route_ledger_has_sealed_key", len(route_rows) >= 2,
           {"count": len(route_rows), "events": [r.get("event") for r in route_rows]})

    st, audit_body = admin.request("GET", base + "/api/gate/unseal-audit")
    audit_rows = [r for r in (audit_body.get("items") or []) if r.get("label_no") == LABEL_NO]
    tracks = {}
    for r in audit_rows:
        tracks[r.get("track")] = tracks.get(r.get("track"), 0) + 1
    record("honey_unseal_audit_dual_track",
           tracks.get("unbind_draft", 0) >= 2 and tracks.get("archive_snapshot", 0) >= 2,
           {"tracks": tracks, "total": len(audit_rows)})

    # 蜜仓侧跨表账实对账。
    st, recon = admin.request("GET", base + "/api/gate/reconcile")
    record("cross_table_reconcile_ok", recon.get("ok") is True and recon.get("pointer_mismatches") == [],
           {k: recon.get(k) for k in ("ok", "sealed_total", "draft_total", "split_drafts",
                                      "duplicate_sealed", "pointer_mismatches",
                                      "route_ledger_count", "unseal_audit_count", "archive_count")})

    passed = all(c["ok"] for c in checks)
    report = {
        "script": "race_wc_unseal_10",
        "label": "waxcomb-10",
        "base": base,
        "label_no": LABEL_NO,
        "fill_no": FILL_NO,
        "shift_no": SHIFT_NO,
        "session_count": 2,
        "race_results": results,
        "checks": checks,
        "passed": passed,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n报告已写入: {report_path}")
    print("结论:", "PASS · 同窗双解绑被拦，正式封存零增，三灯皆红，双轨账实一致"
          if passed else "FAIL · 存在未过口径，见报告 checks")
    return 0 if passed else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="race_wc_unseal_10 双会话解绑草稿竞态")
    parser.add_argument("--base", default=os.environ.get("WAXCOMB_RACE_BASE", ""))
    parser.add_argument("--port", type=int, default=int(os.environ.get("WAXCOMB_RACE_PORT") or "13610"))
    parser.add_argument("--report", default=os.environ.get(
        "WAXCOMB_RACE_REPORT", str(ROOT / "reports" / "race_wc_unseal_10.json")))
    args = parser.parse_args()

    report_path = Path(args.report)
    proc = None
    data_dir = None
    base = args.base.rstrip("/")
    try:
        if not base:
            data_dir = Path(os.environ.get("WAXCOMB_RACE_DATA") or
                            tempfile.mkdtemp(prefix="race_wc_unseal_10_"))
            data_dir.mkdir(parents=True, exist_ok=True)
            proc = start_server(args.port, data_dir)
            base = f"http://127.0.0.1:{args.port}"
            print(f"已自启竞态服务: {base}  数据目录: {data_dir}")
        elif not wait_for_server(base, timeout=10):
            print(f"FATAL: 目标服务不可达: {base}")
            return 2
        return run_race(base, report_path)
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    sys.exit(main())
