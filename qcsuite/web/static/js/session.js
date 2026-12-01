/* ============================================================================
   Session layer — โหลดก่อน app.js
   - window.QC.ready : Promise ที่ resolve เมื่อรู้ผู้ใช้ + สิทธิ์
   - window.QC.can(perm)
   - fetch wrapper: ใส่ X-Requested-With (CSRF) ให้ทุก request + จัดการ 401/403
   - กระดิ่งแจ้งเตือน (poll ทุก 10 วินาที) + เมนูผู้ใช้ + ซ่อนส่วนที่ไม่มีสิทธิ์
   ============================================================================ */
(() => {
  const nativeFetch = window.fetch.bind(window);
  let redirecting = false;

  window.fetch = async (input, init = {}) => {
    const url = typeof input === "string" ? input : input.url;
    const sameOrigin = url.startsWith("/") || url.startsWith(location.origin);
    if (sameOrigin) {
      init = { ...init, credentials: "same-origin" };
      const h = new Headers(init.headers || {});
      h.set("X-Requested-With", "QCSuite");
      init.headers = h;
    }
    const res = await nativeFetch(input, init);
    if (sameOrigin && res.status === 401 && !url.startsWith("/auth/") && !redirecting) {
      redirecting = true;
      location.replace("/login.html?info=" + encodeURIComponent("เซสชันหมดอายุหรือบัญชีถูกระงับ — กรุณาเข้าสู่ระบบใหม่"));
    }
    return res;
  };

  const QC = {
    user: null,
    can(p) { return !!(QC.user && QC.user.permissions.includes(p)); },
    esc(s) { return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); },
    toast(msg, kind = "info") { if (window.app && app.showToast) app.showToast(msg, kind); else console.log(kind, msg); },
  };
  window.QC = QC;

  QC.ready = (async () => {
    const r = await nativeFetch("/auth/me", { credentials: "same-origin" });
    if (!r.ok) { location.replace("/login.html"); return new Promise(() => {}); }
    const me = await r.json();
    QC.user = me.user;
    QC.node = me.node || { role: "standalone", qc_enabled: true, managed_settings: false };
    document.readyState === "loading"
      ? await new Promise((ok) => document.addEventListener("DOMContentLoaded", ok, { once: true }))
      : null;
    applyPermissions();
    renderUser();
    initMenus();
    pollAlerts();
    setInterval(pollAlerts, 10000);
    setInterval(refreshMe, 30000);
    return QC.user;
  })();

  // -------------------------------------------------------------- permissions -> UI
  const GATES = [
    // [selector, permission, mode]  mode: hide | disable
    // Settings: ทุกคนเข้าได้ (ค่าส่วนตัว) — ค่ากลาง / preset ต้องมี settings.view
    ['.nav-tab[data-tab="analytics"]', "qc.view", "hide"],
    ["#cacheCard", "settings.advanced", "hide"],
    ["[data-browse]", "settings.advanced", "hide"],
    [".presets-card", "settings.view", "hide"],
    [".settings-form-card", "settings.view", "hide"],
    ['.nav-tab[data-tab="logging"]', "qc.view", "hide"],
    ['.nav-tab[data-tab="admin"]', "users.manage", "hide"],
    ["#btnStartQC", "qc.run", "disable"],
    ["#btnOpenPicker", "qc.run", "hide"],
    ["#uploadWrap", "qc.run", "hide"],
    ["#btnCancelQueue", "qc.run", "disable"],
    ["#btnClearJobs", "qc.run", "disable"],
    ["#selWorkers", "settings.advanced", "disable"],
    ["#modeGroup", "loop.view", "hide"],
    ["#loopStats", "loop.view", "hide"],
    [".mode-opt", "loop.control", "disable"],
    ["#btnLoopPause", "loop.control", "disable"],
    ["#btnLoopResume", "loop.control", "disable"],
    ["#rulesCard", "settings.view", "hide"],
    ["#btnAddRule", "settings.advanced", "hide"],
    ["#btnSaveRules", "settings.advanced", "hide"],
    ["#rulesEnabled", "settings.advanced", "disable"],
    ["#rulesOnPass", "settings.advanced", "disable"],
    ["#btnRecutShots", "shots.recut", "disable"],
    ["#btnSaveSettings", "settings.edit", "disable"],
    ["#btnResetSettings", "settings.edit", "disable"],
  ];

  function applyPermissions() {
    for (const [sel, perm, mode] of GATES) {
      document.querySelectorAll(sel).forEach((el) => {
        const ok = QC.can(perm);
        if (mode === "hide") el.classList.toggle("hidden", !ok);
        else {
          el.toggleAttribute("data-perm-locked", !ok);
          if (!ok) { el.disabled = true; el.title = "คุณไม่มีสิทธิ์ใช้งานส่วนนี้"; }
        }
      });
    }
    // Output: ปลายทางไฟล์ (path) = ค่าขั้นสูง → เฉพาะ admin
    const dest = document.getElementById("btnSaveDispo")?.closest(".glass-card");
    if (dest) dest.classList.toggle("hidden", !QC.can("settings.advanced"));
    document.body.classList.toggle("role-readonly", !QC.can("qc.run"));
    // กลุ่ม viewer (อยู่เฉพาะกลุ่ม viewer): ซ่อนส่วนเชิงเทคนิคในหน้า Monitoring (.viewer-hide) — ไม่ขึ้นกับสิทธิ์ที่กลุ่มได้รับ
    const gn = (QC.user.group_names || []);
    document.body.classList.toggle("role-viewer", gn.length > 0 && gn.every((g) => g === "viewer"));
    // บทบาทของเครื่อง: Web App = ไม่ตรวจ QC เอง · Desktop App = ค่ากลาง / Metadata Rules / บัญชี มาจาก Web
    const node = QC.node || {};
    document.body.dataset.nodeRole = node.role || "standalone";
    if (node.qc_enabled === false) {
      ["#btnStartQC", "#btnOpenPicker", "#chkUploadAutoStart", "#btnRecutShots"].forEach((sel) => document.querySelectorAll(sel).forEach((el) => {
        if (el.type === "checkbox") { el.checked = false; el.disabled = true; } else el.classList.add("hidden");
        el.title = "Web App ไม่ตรวจ QC เอง — Desktop App เป็นผู้ตรวจ";
      }));
    }
    if (node.managed_settings) {
      ["#btnAddRule", "#btnSaveRules", "#btnResetSettings"].forEach((sel) => document.querySelectorAll(sel).forEach((el) => el.classList.add("hidden")));
      ["#rulesEnabled", "#rulesOnPass"].forEach((sel) => document.querySelectorAll(sel).forEach((el) => {
        el.disabled = true; el.setAttribute("data-perm-locked", ""); el.title = "ค่ากลางจาก Web App";
      }));
    }
    // re-assert disabled state if app re-enables buttons later
    if (!QC._observer) {
      QC._observer = new MutationObserver(() => {
        document.querySelectorAll("[data-perm-locked]").forEach((el) => { if (!el.disabled) el.disabled = true; });
      });
      QC._observer.observe(document.body, { subtree: true, attributes: true, attributeFilter: ["disabled"] });
    }
  }

  // -------------------------------------------------------------- header user
  function initials(n) { return (n || "?").trim().split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase(); }

  function renderUser() {
    const u = QC.user;
    const av = document.getElementById("userAvatar");
    av.innerHTML = u.avatar_url ? `<img src="${QC.esc(u.avatar_url)}" alt="" referrerpolicy="no-referrer">` : QC.esc(initials(u.name));
    document.getElementById("userName").textContent = u.name;
    document.getElementById("userRole").textContent = u.groups.map((g) => g.label).join(", ");
    document.getElementById("menuName").textContent = u.name;
    document.getElementById("menuEmail").textContent = u.email;
    document.getElementById("menuGroups").innerHTML = u.groups
      .map((g) => `<span class="chip ${g.name === "admin" ? "admin" : ""}">${QC.esc(g.label)}</span>`).join("");
    document.getElementById("pwCurrentWrap").classList.toggle("hidden", !u.has_password);
    // Desktop App: บัญชีเป็นของ Web App -> เปลี่ยนรหัสผ่านที่ Web · เมนูการเชื่อมต่อ Desktop
    const desktop = !!(QC.node && QC.node.role === "desktop");
    document.getElementById("btnChangePw")?.classList.toggle("hidden", desktop);
    document.getElementById("lnkDownloadStandalone")?.classList.toggle("hidden", desktop);   // หน้าดาวน์โหลดอยู่ที่ Server หลัก
    if (desktop && !document.getElementById("btnDesktopConn")) {
      const a = document.createElement("a");
      a.className = "menu-item";
      a.id = "btnDesktopConn";
      a.href = "/desktop.html";
      a.innerHTML = '<i class="ph-bold ph-plugs-connected"></i> การเชื่อมต่อ Desktop';
      document.getElementById("btnChangePw")?.before(a);
    }
  }

  // -------------------------------------------------------------- Desktop shell (pywebview) bridge
  // ปิดหน้าต่างระหว่างที่มีงานตรวจ / Auto เปิดอยู่ -> ถามก่อน (ย่อหน้าต่าง = งานทำต่อ · ปิด = หยุดทุกงาน)
  window.qcDesktopCloseRequest = async (running, auto) => {
    const api = window.pywebview && window.pywebview.api;
    if (!api) return;
    const what = [running ? `กำลังตรวจ/รอคิว ${running} ไฟล์` : "", auto ? "โหมด Auto เปิดอยู่" : ""].filter(Boolean).join(" · ");
    const ok = window.app && app.confirmDialog
      ? await app.confirmDialog(`${what}\nปิดโปรแกรมแล้วงานที่ค้างจะหยุด — ถ้าต้องการให้ทำงานต่อ กด "ยกเลิก" แล้วย่อหน้าต่างไว้`,
        { title: "ปิด QC Suite?", yes: "ปิดโปรแกรม", danger: true })
      : confirm(`${what}\nปิดโปรแกรม?`);
    if (ok) api.quit(); else api.minimize();
  };

  async function refreshMe() {
    const r = await fetch("/auth/me");
    if (!r.ok) return;
    const u = (await r.json()).user;
    const changed = JSON.stringify(u.permissions) !== JSON.stringify(QC.user.permissions);
    QC.user = u;
    renderUser();
    if (changed) {
      QC.toast("สิทธิ์ของคุณเปลี่ยนแปลง — กำลังโหลดหน้าใหม่", "info");
      setTimeout(() => location.reload(), 1500);
    }
  }

  // -------------------------------------------------------------- menus
  function togglePop(id, force) {
    const el = document.getElementById(id);
    const show = force !== undefined ? force : el.classList.contains("hidden");
    document.querySelectorAll(".popover").forEach((p) => p.classList.add("hidden"));
    el.classList.toggle("hidden", !show);
    return show;
  }

  function initMenus() {
    document.getElementById("btnAlerts").addEventListener("click", (e) => {
      e.stopPropagation();
      if (togglePop("alertPopover")) renderAlerts();
    });
    document.getElementById("btnUser").addEventListener("click", (e) => { e.stopPropagation(); togglePop("userPopover"); });
    document.addEventListener("click", (e) => {
      if (!e.target.closest(".popover-wrap")) document.querySelectorAll(".popover").forEach((p) => p.classList.add("hidden"));
    });
    document.getElementById("btnLogout").addEventListener("click", async () => {
      await fetch("/auth/logout", { method: "POST" });
      location.replace("/login.html");
    });
    document.getElementById("btnReadAll").addEventListener("click", async (e) => {
      e.stopPropagation();
      await fetch("/api/alerts/read", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      QC.alerts.forEach((a) => (a.read_at = a.read_at || Date.now() / 1000));
      setCount(0);
      renderAlerts();
    });
    const pw = document.getElementById("pwModal");
    document.getElementById("btnChangePw").addEventListener("click", () => { togglePop("userPopover", false); pw.classList.remove("hidden"); });
    document.getElementById("pwCancel").addEventListener("click", () => pw.classList.add("hidden"));
    document.getElementById("pwSave").addEventListener("click", async () => {
      const d = Object.fromEntries(new FormData(document.getElementById("formPw")));
      const r = await fetch("/auth/password", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(d) });
      const j = await r.json();
      if (r.ok) { pw.classList.add("hidden"); document.getElementById("formPw").reset(); QC.toast("เปลี่ยนรหัสผ่านแล้ว", "success"); QC.user.has_password = true; renderUser(); }
      else QC.toast(j.error || "เปลี่ยนรหัสผ่านไม่สำเร็จ", "error");
    });
  }

  // -------------------------------------------------------------- alerts
  QC.alerts = [];
  let lastAlertId = 0, firstPoll = true;

  function setCount(n) {
    const c = document.getElementById("alertCount");
    c.textContent = n > 99 ? "99+" : n;
    c.classList.toggle("hidden", !n);
  }

  async function pollAlerts() {
    try {
      const r = await fetch(`/api/alerts?since=${lastAlertId}&limit=50`);
      if (!r.ok) return;
      const d = await r.json();
      setCount(d.unread);
      if (d.alerts.length) {
        lastAlertId = Math.max(lastAlertId, ...d.alerts.map((a) => a.id));
        QC.alerts = [...d.alerts, ...QC.alerts].slice(0, 100);
        if (!firstPoll) {
          for (const a of d.alerts.slice(0, 3).reverse()) {
            QC.toast(`🔔 ${a.title}${a.message ? " — " + a.message.slice(0, 120) : ""}`,
              { error: "error", warning: "info", success: "success" }[a.level] || "info");
          }
        }
        if (!document.getElementById("alertPopover").classList.contains("hidden")) renderAlerts();
      }
      firstPoll = false;
    } catch (e) { /* network hiccup */ }
  }

  function ago(ts) {
    const s = Date.now() / 1000 - ts;
    if (s < 60) return "เมื่อสักครู่";
    if (s < 3600) return `${Math.floor(s / 60)} นาทีที่แล้ว`;
    if (s < 86400) return `${Math.floor(s / 3600)} ชั่วโมงที่แล้ว`;
    return new Date(ts * 1000).toLocaleString((window.QCi18n ? QCi18n.locale() : "th-TH"));
  }

  function renderAlerts() {
    const box = document.getElementById("alertList");
    if (!QC.alerts.length) {
      box.innerHTML = '<div class="empty-list-state"><i class="ph ph-bell-slash"></i><span>ยังไม่มีการแจ้งเตือน</span></div>';
      return;
    }
    box.innerHTML = QC.alerts.map((a) => `
      <div class="alert-item ${a.read_at ? "" : "unread"}" data-id="${a.id}" data-link="${QC.esc(a.link || "")}">
        <span class="lv ${a.level}"></span>
        <div><div class="t">${QC.esc(a.title)}</div>${a.message ? `<div class="m">${QC.esc(a.message)}</div>` : ""}
        <div class="ts">${ago(a.created_at)}</div></div>
      </div>`).join("");
    box.querySelectorAll(".alert-item").forEach((el) => el.addEventListener("click", async () => {
      const id = +el.dataset.id;
      const a = QC.alerts.find((x) => x.id === id);
      if (a && !a.read_at) {
        a.read_at = Date.now() / 1000;
        el.classList.remove("unread");
        await fetch("/api/alerts/read", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ids: [id] }) });
        pollAlerts();
      }
      openLink(el.dataset.link);
    }));
  }

  function openLink(link) {
    if (!link || !window.app) return;
    togglePop("alertPopover", false);
    if (link.startsWith("#report=")) app.viewReport(decodeURIComponent(link.slice(8)), { autoShots: true });
    else if (link === "#users") app.switchTab("admin");
  }
})();
