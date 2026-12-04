/* 蜂巢脾蜜检 · 灌装批（含 fill_svc 灌装旁灯：已封存键不得假绿） */
(function () {
  const api = "/api/fills";
  const title = "灌装批";

  function esc(v) {
    return String(v == null ? "" : v).replace(/[&<>"']/g, (ch) => (
      { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]
    ));
  }

  async function refresh() {
    const rows = await WX.get(api);
    WX.renderTable(document.getElementById("data-table"), rows.items || [], ["id", "fill_no", "shift_no", "liters", "status", "note"]);
    const sum = await WX.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }

  async function loadSideLight() {
    const shift = (document.getElementById("side-shift").value || "").trim();
    const box = document.getElementById("side-light-box");
    const raw = document.getElementById("side-light-raw");
    if (!shift) { WX.flash("请输入采蜜班次号", true); return; }
    box.className = "side-light light-grey";
    box.innerHTML = '<span class="light-dot grey"></span><span class="muted">旁灯读取中…</span>';
    try {
      const light = await WX.get("/api/fills/side-light?shift_no=" + encodeURIComponent(shift));
      raw.textContent = JSON.stringify(light, null, 2);
      const tone = light.light === "red" ? "red" : (light.light === "green" ? "green" : "grey");
      const toneText = { red: "红 · 已封存禁回改草稿", green: "绿 · 仅草稿/未封存标签", amber: "琥珀 · 非封存态", grey: "灰 · 该班次未立标签" }[light.light] || light.light;
      const pointerLine = light.label_no
        ? `封存键 <strong class="mono">${esc(light.label_no)}</strong>（${esc(light.label_status || "")}）`
        : "封存键：—";
      const fillLine = light.fill_no
        ? `灌装指针 <strong class="mono">${esc(light.fill_no)}</strong>`
        : "灌装指针：—";
      box.className = "side-light light-" + tone;
      box.innerHTML =
        `<span class="light-dot ${tone}"></span>` +
        `<div style="flex:1;min-width:220px">
           <div style="font-weight:700;font-size:1.02rem">${esc(toneText)}</div>
           <div class="muted" style="margin:4px 0">${esc(light.reason || "")}</div>
           <div>${pointerLine}　|　${fillLine}　|　影子草稿 ${Number(light.draft_shadow_count || 0)} 条</div>
         </div>`;
    } catch (e) {
      box.className = "side-light light-red";
      box.innerHTML = `<span class="light-dot red"></span><span style="color:var(--danger)">旁灯读取失败：${esc(e.message || String(e))}</span>`;
    }
  }

  function bind() {
    WX.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => WX.flash(e, true));
    document.getElementById("btn-side-light").onclick = () =>
      loadSideLight().catch((e) => WX.flash(e, true));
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
        await loadSideLight();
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
