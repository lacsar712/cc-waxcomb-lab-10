/* 蜂巢脾蜜检 · 标签封存（LB-易武-01 封签回改链） */
(function () {
  const api = "/api/labels";
  const title = "标签封存";
  let sealedRows = [];

  function esc(v) {
    return String(v == null ? "" : v).replace(/[&<>"']/g, (ch) => (
      { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]
    ));
  }

  function canWrite() {
    return !WX.user || WX.user.role === "dispatcher";
  }

  function renderSealedTable(rows) {
    const el = document.getElementById("data-table");
    if (!el) return;
    sealedRows = rows || [];
    if (!sealedRows.length) {
      el.innerHTML = '<p class="muted">已封存集合暂无标签。</p>';
      return;
    }
    const head = ["ID", "标签号", "灌装指针", "批次码", "封存态", "拒因留条", "封存/更新时间", "联读席动作"];
    const body = sealedRows.map((r) => {
      const reason = r.refuse_reason || "";
      const reasonCell = reason
        ? `<span class="chip warn" title="${esc(r.note || reason)}">${esc(reason.length > 42 ? reason.slice(0, 42) + "…" : reason)}</span>`
        : '<span class="muted">—</span>';
      const btn = canWrite()
        ? `<button type="button" class="btn-revert" data-id="${r.id}" data-label="${esc(r.label_no)}" data-fill="${esc(r.fill_no)}">回改草稿</button>`
        : `<button type="button" class="btn-revert" disabled title="只读席位不可回改">回改草稿</button>`;
      return `<tr>
        <td>${esc(r.id)}</td>
        <td><strong>${esc(r.label_no)}</strong></td>
        <td class="mono">${esc(r.fill_no)}</td>
        <td>${esc(r.batch_code)}</td>
        <td><span class="chip ok">${esc(r.status)}</span></td>
        <td class="refuse-cell">${reasonCell}</td>
        <td class="muted">${esc(r.updated_at || r.created_at || "")}</td>
        <td>${btn}</td>
      </tr>`;
    }).join("");
    el.innerHTML = `<table class="sealed-table"><thead><tr>${head.map((h) => `<th>${h}</th>`).join("")}</tr></thead><tbody>${body}</tbody></table>`;
  }

  async function refreshSealed() {
    const data = await WX.get(api + "/sealed");
    renderSealedTable(data.items || []);
    const sum = await WX.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }

  async function loadUnbindTrack() {
    const box = document.getElementById("unbind-track");
    try {
      const data = await WX.get(api + "/unbind-track");
      const rows = data.items || [];
      if (!rows.length) { box.innerHTML = '<span class="chip ok">暂无解绑回改记录</span>'; return; }
      box.innerHTML = `<table class="ledger-table"><thead><tr>
          <th>审计号</th><th>轨道</th><th>封存键</th><th>灌装指针</th><th>动作</th><th>结论</th><th>原因</th><th>席位</th><th>时间</th>
        </tr></thead><tbody>` + rows.map((a) => {
        const trackChip = a.track === "archive_snapshot"
          ? '<span class="chip ok">归档快照</span>'
          : '<span class="chip warn">解绑草稿轨</span>';
        const outcomeChip = a.outcome === "refused"
          ? '<span class="chip warn">已拒</span>'
          : `<span class="chip ok">${esc(a.outcome)}</span>`;
        return `<tr>
          <td class="mono">${esc(a.audit_no)}</td>
          <td>${trackChip}</td>
          <td><strong>${esc(a.label_no)}</strong></td>
          <td class="mono">${esc(a.fill_no || "")}</td>
          <td>${esc(a.action)}</td>
          <td>${outcomeChip}</td>
          <td class="refuse-cell">${esc(a.reason || "")}</td>
          <td>${esc(a.actor || "")}</td>
          <td class="muted">${esc(a.created_at || "")}</td>
        </tr>`;
      }).join("") + "</tbody></table>";
    } catch (e) {
      box.textContent = e.message || String(e);
    }
  }

  async function loadReconcile() {
    const box = document.getElementById("reconcile-box");
    box.textContent = "对账中…";
    try {
      const r = await WX.get("/api/gate/reconcile");
      const headline = r.ok
        ? `账实相符：正式封存 ${r.sealed_total} 条，灌装指针无错配，无重复封存。`
        : "发现账实不符，见下方 pointer_mismatches / duplicate_sealed。";
      box.textContent = headline + "\n" + JSON.stringify(r, null, 2);
      box.classList.toggle("recon-bad", !r.ok);
    } catch (e) {
      box.textContent = "对账失败：" + (e.message || e);
    }
  }

  async function onRevertClick(btn) {
    const id = btn.dataset.id;
    const labelNo = btn.dataset.label;
    if (!window.confirm(`联读席回改草稿：对已封存标签「${labelNo}」发起回改草稿？\n本链只拦已封签回改，系统将拒绝并把拒因留在标签条、双轨入账。`)) {
      return;
    }
    btn.disabled = true;
    const oldText = btn.textContent;
    btn.textContent = "回改中…";
    try {
      await WX.post(`${api}/${id}/revert-draft`, {
        session_id: "labels-page-" + Date.now(),
        reason: "标签封存页联读席点击回改草稿",
      });
      // 已封存键按契约不会走到成功；若后端放行非封存条则刷新。
      WX.flash(title + "已按普通状态通道处理", false);
      await refreshSealed();
    } catch (ex) {
      WX.flash(ex.message || String(ex), true);
      await refreshSealed().catch(() => {});
      await loadUnbindTrack().catch(() => {});
    } finally {
      btn.textContent = oldText;
      btn.disabled = !canWrite();
    }
  }

  function bind() {
    WX.wireChrome();
    document.getElementById("btn-refresh").onclick = () =>
      refreshSealed().then(loadUnbindTrack).catch((e) => WX.flash(e, true));
    document.getElementById("btn-refresh-track").onclick = () =>
      loadUnbindTrack().catch((e) => WX.flash(e, true));
    document.getElementById("btn-reconcile").onclick = () =>
      loadReconcile().catch((e) => WX.flash(e, true));

    // 事件委托：封存表内动态渲染的“回改草稿”按钮（同窗连点由 disabled + 后端锁双保险）。
    document.getElementById("data-table").addEventListener("click", (e) => {
      const btn = e.target.closest ? e.target.closest(".btn-revert") : null;
      if (!btn || btn.disabled) return;
      onRevertClick(btn).catch((err) => WX.flash(err, true));
    });

    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        await WX.post(api, body);
        WX.flash(title + "已写入", false);
        e.target.reset();
        e.target.querySelector('[name="status"]').value = "草稿";
        await refreshSealed();
        await loadUnbindTrack();
      } catch (ex) {
        WX.flash(ex, true);
        await refreshSealed().catch(() => {});
        await loadUnbindTrack().catch(() => {});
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
        await refreshSealed();
        await loadUnbindTrack();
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
