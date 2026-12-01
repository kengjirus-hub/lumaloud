/* Login / Register page */
(() => {
  const H = { "Content-Type": "application/json", "X-Requested-With": "QCSuite" };
  const $ = (s) => document.querySelector(s);
  const msg = $("#authMsg");
  const show = (text, kind = "error") => {
    msg.textContent = text;
    msg.className = `auth-msg ${kind}`;
  };
  const params = new URLSearchParams(location.search);
  if (params.get("error")) show(params.get("error"), "error");
  if (params.get("info")) show(params.get("info"), "info");

  const setPane = (name) => {
    document.querySelectorAll(".auth-tab").forEach((t) => t.classList.toggle("active", t.dataset.pane === name));
    $("#paneLogin").classList.toggle("hidden", name !== "login");
    $("#paneRegister").classList.toggle("hidden", name !== "register");
  };
  document.querySelectorAll(".auth-tab").forEach((t) => t.addEventListener("click", () => setPane(t.dataset.pane)));

  fetch("/auth/me").then((r) => { if (r.ok) location.replace("/"); }).catch(() => {});

  fetch("/auth/config").then((r) => r.json()).then((c) => {
    $("#pwRule").textContent = `(≥ ${c.password_min_length} ตัว มีทั้งตัวอักษรและตัวเลข)`;
    if (c.role !== "desktop") $("#lnkDownload").classList.remove("hidden");   // หน้าดาวน์โหลดอยู่ที่ Server หลัก
    if (!c.google_enabled) {
      $("#btnGoogle").classList.add("disabled");
      $("#btnGoogle").removeAttribute("href");
      $("#googleOff").classList.remove("hidden");
    }
    if (c.first_user) {
      $("#firstUserNote").classList.remove("hidden");
      setPane("register");
    } else if (c.registration === "closed") {
      $("#tabRegister").classList.add("hidden");
    }
    if (c.web_account && !c.desktop_configured) {   // Desktop ครั้งแรก: ต้องเชื่อมต่อ Web App ก่อน
      location.replace("/desktop.html");
      return;
    }
    if (c.web_account) {   // Desktop App: ใช้บัญชีเดียวกับ Web App
      $("#btnGoogle").classList.add("hidden");
      $("#googleOff").innerHTML = 'Desktop App — เข้าสู่ระบบด้วยอีเมล/รหัสผ่านเดียวกับ Web App · <a href="/desktop.html">การเชื่อมต่อ</a>';
      $("#googleOff").classList.remove("hidden");
    }
    const pol = { open: "สมัครแล้วใช้งานได้ทันที (สิทธิ์ผู้ชม)", approval: "สมัครแล้วต้องรอผู้ดูแลระบบอนุมัติก่อนใช้งาน",
      closed: "ปิดรับสมัคร" }[c.registration];
    $("#regPolicy").textContent = c.first_user ? "" :
      pol + (c.allowed_email_domains.length ? ` · อนุญาตเฉพาะ @${c.allowed_email_domains.join(", @")}` : "");
  });

  const busy = (form, on) => form.querySelectorAll("button, input").forEach((el) => (el.disabled = on));

  $("#paneLogin").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target, d = Object.fromEntries(new FormData(f));
    busy(f, true);
    try {
      const r = await fetch("/auth/login", { method: "POST", headers: H, body: JSON.stringify(d) });
      const j = await r.json();
      if (r.ok) return location.replace("/");
      show(j.error || "เข้าสู่ระบบไม่สำเร็จ");
    } catch { show("เชื่อมต่อเซิร์ฟเวอร์ไม่ได้"); }
    busy(f, false);
  });

  $("#paneRegister").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target, d = Object.fromEntries(new FormData(f));
    if (d.password !== d.password2) return show("รหัสผ่านทั้งสองช่องไม่ตรงกัน");
    busy(f, true);
    try {
      const r = await fetch("/auth/register", { method: "POST", headers: H,
        body: JSON.stringify({ name: d.name, email: d.email, password: d.password }) });
      const j = await r.json();
      if (r.status === 201) return location.replace("/");
      if (r.status === 202) { show(j.message, "success"); f.reset(); setPane("login"); }
      else show(j.error || "สมัครไม่สำเร็จ");
    } catch { show("เชื่อมต่อเซิร์ฟเวอร์ไม่ได้"); }
    busy(f, false);
  });
})();
