/* 蜂巢脾蜜检 · 蜂群册（含蜂群切流账册：已封存键分流 / 拒回刷留痕） */
(function () {
  const api = "/api/hives";
  const title = "蜂群册";

  function esc(v) {
    return String(v == null ? "" : v).replace(/[&<>"']/g, (ch) => (
      { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]
    ));
  }

  async function refresh() {
    const rows = await WX.get(api);
    WX.renderTable(document.getElementById("data-table"), rows.items || [], ["id", "hive_no", "yard", "frames", "status", "note"]);
    const sum = await WX.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }

  async function loadRouteLedger() {
    const box = document.getElementById("route-ledger");
    if (!box) return;
    try {
      const data = await WX.get("/api/gate/route-ledger");
      const rows = data.items || [];
      if (!rows.length) {
        box.innerHTML = '<span class="chip ok">切流账册暂无记录（对 LB-易武-01 的回改拦截后会在此逐次入账）</span>';
        return;
      }
      box.innerHTML = `<table class="ledger-table"><thead><tr>
          <th>时间</th><th>封存键 label_no</th><th>灌装指针 fill_no</th><th>班次</th><th>蜂群</th>
          <th>事件</th><th>结果</th><th>拒因</th><th>席位</th><th>同窗锁窗</th>
        </tr></thead><tbody>` + rows.map((r) => {
        const resultChip = r.result === "refused_reflush"
          ? '<span class="chip warn">拒回刷</span>'
          : `<span class="chip ok">${esc(r.result || "")}</span>`;
        return `<tr>
          <td class="muted">${esc(r.created_at || "")}</td>
          <td><strong>${esc(r.route_key)}</strong></td>
          <td class="mono">${esc(r.fill_no || "")}</td>
          <td class="mono">${esc(r.shift_no || "")}</td>
          <td class="mono">${esc(r.hive_no || "")}</td>
          <td>${esc(r.event || "")}</td>
          <td>${resultChip}</td>
          <td class="refuse-cell">${esc(r.reason || "")}</td>
          <td>${esc(r.actor || "")}</td>
          <td class="mono">${esc((r.window_token || "").slice(0, 12))}</td>
        </tr>`;
      }).join("") + "</tbody></table>";
    } catch (e) {
      box.textContent = e.message || String(e);
    }
  }

  function bind() {
    WX.wireChrome();
    document.getElementById("btn-refresh").onclick = () =>
      refresh().then(loadRouteLedger).catch((e) => WX.flash(e, true));
    document.getElementById("btn-route-ledger").onclick = () =>
      loadRouteLedger().catch((e) => WX.flash(e, true));
    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        await WX.post(api, body);
        WX.flash(title + "已写入", false);
        e.target.reset();
        await refresh();
      } catch (ex) {
        WX.flash(ex, true);
      }
    };
    document.getElementById("btn-cross").onclick = async () => {
      try {
        const shift = document.getElementById("cross-shift").value.trim();
        const out = await WX.get("/api/gate/snapshot?shift_no=" + encodeURIComponent(shift));
        document.getElementById("cross-out").textContent = JSON.stringify(out, null, 2);
        const readyBox = document.getElementById("readiness-box");
        if (readyBox) WX.renderReadiness(readyBox, out.readiness);
      } catch (ex) {
        WX.flash(ex, true);
      }
    };
  }

  function start() {
    bind();
    setTimeout(async () => {
      try {
        await WX.boot(title);
        await refresh();
        await loadRouteLedger();
      } catch (e) {
        WX.flash(e, true);
      }
    }, 50);
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
