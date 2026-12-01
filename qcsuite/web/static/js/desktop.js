/* หน้า "การเชื่อมต่อ Desktop" — ตั้ง Web App URL + Node Token (ครั้งแรก / Administrator) และดูสถานะ sync */
(() => {
  const $ = (s) => document.querySelector(s);
  const H = { "Content-Type": "application/json", "X-Requested-With": "QCSuite" };
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const form = $("#dForm");
  let state = null;

  function msg(text, kind = "info") {
    const m = $("#dMsg");
    m.textContent = text;
    m.className = `auth-msg ${kind}`;
    m.classList.toggle("hidden", !text);
  }

  const ago = (t) => {
    if (!t) return "—";
    const s = Math.max(0, Math.round(Date.now() / 1000 - t));
    return s < 60 ? `${s} วินาทีที่แล้ว` : s < 3600 ? `${Math.round(s / 60)} นาทีที่แล้ว` : new Date(t * 1000).toLocaleString();
  };

  function render(d) {
    state = d;
    form.web_url.value = d.web_url || form.web_url.value;
    $("#tokHint").textContent = d.token_set ? "(เว้นว่าง = ใช้ token เดิม)" : "(ค่าเดียวกับ QC_NODE_TOKEN บน Web App)";
    form.token.required = !d.token_set;
    const locked = d.env_locked && (d.env_locked.web_url || d.env_locked.token);
    form.querySelectorAll("input, button").forEach((el) => (el.disabled = !d.can_edit || locked));
    const st = d.sync || {};
    $("#dStatus").innerHTML = [
      `เครื่องนี้: <b>${esc(d.node)}</b>`,
      `ข้อมูลในเครื่อง: <code>${esc(d.root)}</code>`,
      d.configured ? `Sync ล่าสุด: ${st.last_ok ? `✅ ${ago(st.last_ok)}` : "ยังไม่สำเร็จ"}${st.last_error ? ` · ⚠ ${esc(st.last_error)}` : ""}` : "ยังไม่ได้เชื่อมต่อ — ตั้งค่าด้านบนก่อน แล้วจึง login ด้วยบัญชีของ Web App",
      locked ? "🔒 การเชื่อมต่อกำหนดด้วย environment variable (QC_WEB_URL / QC_NODE_TOKEN)" : "",
      !d.can_edit && !locked ? "แก้การเชื่อมต่อได้เฉพาะ Administrator" : "",
    ].filter(Boolean).join("<br>");
    $("#btnSync").classList.toggle("hidden", !d.configured);
    $("#btnBack").innerHTML = d.configured ? '<i class="ph-bold ph-arrow-left"></i> ไปหน้าเข้าสู่ระบบ / ระบบหลัก' : '<i class="ph-bold ph-arrow-left"></i> กลับ';
  }

  async function load() {
    const r = await fetch("/api/desktop/connection");
    if (r.status === 401) { location.replace("/login.html?info=" + encodeURIComponent("เข้าสู่ระบบก่อนดูการเชื่อมต่อ Desktop")); return; }
    if (r.status === 404) { msg("เครื่องนี้ไม่ได้ทำงานเป็น Desktop App", "error"); return; }
    render(await r.json());
  }

  async function submit(testOnly) {
    const body = { web_url: form.web_url.value.trim(), token: form.token.value.trim(), test_only: testOnly };
    msg(testOnly ? "กำลังทดสอบ..." : "กำลังบันทึกและ sync...", "info");
    const r = await fetch("/api/desktop/connection", { method: "POST", headers: H, body: JSON.stringify(body) });
    const d = await r.json();
    if (!r.ok) { msg(d.error || `ไม่สำเร็จ (HTTP ${r.status})`, "error"); return; }
    const warn = d.test && d.test.insecure ? " · ⚠ ใช้ http:// — token และรหัสผ่านไม่ถูกเข้ารหัสระหว่างทาง ควรใช้ https://" : "";
    if (testOnly) { msg(`เชื่อมต่อได้ — Web App มีผู้ใช้ ${d.test.users} บัญชี${warn}`, warn ? "info" : "success"); return; }
    form.token.value = "";
    render(d);
    msg((d.warning || "บันทึกแล้ว — login ด้วยอีเมล/รหัสผ่านของ Web App ได้เลย") + warn, d.warning ? "error" : "success");
  }

  form.addEventListener("submit", (e) => { e.preventDefault(); submit(false); });
  $("#btnTest").addEventListener("click", () => submit(true));
  $("#btnSync").addEventListener("click", async () => {
    msg("กำลัง sync...", "info");
    const r = await fetch("/api/desktop/sync", { method: "POST", headers: H, body: "{}" });
    const d = await r.json();
    if (r.status === 401) { location.replace("/login.html"); return; }
    render(d);
    msg(r.ok ? `Sync สำเร็จ${d.applied && Object.keys(d.applied).length ? ` — ค่ากลางเปลี่ยน ${Object.keys(d.applied).length} รายการ` : ""}` : d.error, r.ok ? "success" : "error");
  });
  load();

  // ตั้งค่าของเครื่องนี้ (มีเฉพาะในหน้าต่าง Desktop App — window.pywebview.api)
  async function initLocal() {
    const api = window.pywebview && window.pywebview.api;
    if (!api || !api.app_info) return;
    const info = await api.app_info();
    $("#dLocal").classList.remove("hidden");
    $("#chkAutostart").checked = !!info.autostart;
    $("#dVersion").textContent = `QC Suite ${info.version} · ${info.platform}${info.frozen ? "" : " (รันจาก source)"}${info.tray ? " · ไอคอนที่ถาดระบบ" : ""}`;
    $("#chkAutostart").addEventListener("change", async (e) => {
      const want = e.target.checked;
      const now = await api.set_autostart(want);
      e.target.checked = !!now;
      msg(now === want ? (now ? "จะเปิด QC Suite อัตโนมัติเมื่อเข้าเครื่อง" : "ปิดการเปิดอัตโนมัติแล้ว") : "ตั้งค่าไม่สำเร็จ — ดู log ของ Desktop", now === want ? "success" : "error");
    });
  }
  if (window.pywebview && window.pywebview.api) initLocal();
  else window.addEventListener("pywebviewready", initLocal, { once: true });
})();
