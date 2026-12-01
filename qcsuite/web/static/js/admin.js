/* ============================================================================
   Admin panel — Users (list + Edit User) / Groups (Edit Group + Permission matrix)
                 / Broadcast alerts / Audit
   ============================================================================ */
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => window.QC.esc(s);
  const J = { "Content-Type": "application/json" };
  const toast = (m, k) => window.QC.toast(esc(m), k);   // showToast ใช้ innerHTML -> escape ชื่อ/อีเมลที่ผู้ใช้กรอก
  const tr = (s) => (window.QCi18n ? QCi18n.t(s) : s);
  const state = { users: [], groups: [], perms: [], authCfg: null };
  const filters = { q: "", status: "", group: "" };
  const STATUS = { active: "ใช้งาน", pending: "รออนุมัติ", disabled: "ระงับ" };

  async function api(method, url, body) {
    const r = await fetch(url, { method, headers: J, body: body ? JSON.stringify(body) : undefined });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || `HTTP ${r.status}`);
    return j;
  }

  // ---------------------------------------------------------------- loading
  async function loadAll() {
    const [u, g, c] = await Promise.all([
      api("GET", "/api/admin/users"), api("GET", "/api/admin/groups"), api("GET", "/auth/config"),
    ]);
    state.users = u.users; state.groups = g.groups; state.perms = g.permissions; state.authCfg = c;
    renderUsers(); renderGroupChecks(); renderPolicy(); renderGroups(); renderMatrix(); renderTargets();
  }

  // ---------------------------------------------------------------- helpers
  const fmtTime = (t) => (t ? new Date(t * 1000).toLocaleString((window.QCi18n ? QCi18n.locale() : "th-TH"), { dateStyle: "short", timeStyle: "short" }) : "—");
  const initials = (n) => String(n || "?").trim().split(/\s+/).slice(0, 2).map((w) => [...w][0] || "").join("").toUpperCase() || "?";
  const isLocked = (u) => !!(u.locked_until && u.locked_until * 1000 > Date.now());
  const activeAdmins = () => state.users.filter((u) => u.is_admin && u.status === "active");
  const groupPerms = (g) => (g.locked ? state.perms.map((p) => p.code) : g.permissions);
  const permInfo = (code) => state.perms.find((p) => p.code === code) || { code, label: code, category: "อื่น ๆ" };
  const groupChip = (g) => `<span class="chip ${g.name === "admin" ? "admin" : ""}">${esc(g.label)}</span>`;
  const tipAttr = (s) => (s ? ` data-tip="${esc(s)}"` : "");

  /** modal เปิด/ปิด + Esc / คลิกพื้นหลัง + คืน focus — beforeClose() คืน false = ยังไม่ปิด */
  function modal(id, beforeClose) {
    const el = $(id);
    let back = null;
    const close = async (force = false) => {
      if (!force && beforeClose && !(await beforeClose())) return;
      el.classList.add("hidden");
      if (back && back.focus) back.focus();
    };
    el.addEventListener("mousedown", (e) => { if (e.target === el) close(); });
    document.addEventListener("keydown", (e) => {
      if (e.key !== "Escape" || el.classList.contains("hidden") || !$("confirmModal").classList.contains("hidden")) return;
      close();
    });
    return {
      open() { back = document.activeElement; el.classList.remove("hidden"); el.querySelector(".edit-body").scrollTop = 0; },
      close,
    };
  }

  // ---------------------------------------------------------------- users list
  function groupBoxes(selected, name, disabledNames = []) {
    return state.groups.map((g) => `<label${tipAttr(g.description)}><input type="checkbox" name="${name}" value="${esc(g.name)}"
      ${selected.includes(g.name) ? "checked" : ""} ${disabledNames.includes(g.name) ? "disabled" : ""}><span>${esc(g.label)}</span></label>`).join("");
  }

  function userMatches(u) {
    const q = filters.q.trim().toLowerCase();
    if (q && !`${u.name} ${u.email}`.toLowerCase().includes(q)) return false;
    if (filters.status === "locked") { if (!isLocked(u)) return false; }
    else if (filters.status && u.status !== filters.status) return false;
    if (filters.group && !u.group_names.includes(filters.group)) return false;
    return true;
  }

  function renderUsers() {
    const me = window.QC.user;
    const pending = state.users.filter((u) => u.status === "pending").length;
    const b = $("usersPendingBadge");
    b.textContent = pending; b.style.display = pending ? "" : "none";
    const fg = $("userFilterGroup");
    if (!state.groups.some((g) => g.name === filters.group)) filters.group = "";
    fg.innerHTML = `<option value="">ทุกกลุ่ม</option>` +
      state.groups.map((g) => `<option value="${esc(g.name)}" data-no-i18n>${esc(g.label)}</option>`).join("");
    fg.value = filters.group;

    const list = state.users.filter(userMatches);
    $("userCountTag").textContent = list.length === state.users.length ? state.users.length : `${list.length}/${state.users.length}`;
    $("userEmpty").classList.toggle("hidden", list.length > 0);
    $("userTbody").innerHTML = list.map((u) => {
      const self = u.id === me.id;
      const lockAdmin = u.is_admin && !me.is_admin;
      return `<tr class="${u.status} clickable" data-id="${u.id}">
        <td><div class="u-cell"><div class="u-ava" aria-hidden="true" data-no-i18n>${esc(initials(u.name))}</div><div style="min-width:0">
          <div class="u-line"><span class="u-name">${esc(u.name)}</span>${self ? '<span class="chip">คุณ</span>' : ""}
            ${u.google ? '<i class="ph ph-google-logo" data-tip="ผูกกับ Google"></i>' : ""}</div>
          <div class="u-mail" data-no-i18n>${esc(u.email)}</div></div></div></td>
        <td><div class="chips">${u.groups.map(groupChip).join("")}</div></td>
        <td><div class="chips"><span class="status-pill-sm ${u.status}">${STATUS[u.status]}</span>
          ${isLocked(u) ? `<span class="chip lock" data-tip="ใส่รหัสผ่านผิดหลายครั้ง — ล็อกถึง ${esc(fmtTime(u.locked_until))}"><i class="ph-bold ph-lock"></i> ถูกล็อก</span>` : ""}</div></td>
        <td class="muted" style="font-size:12px">${fmtTime(u.last_login_at)}</td>
        <td style="white-space:nowrap;text-align:right">
          ${u.status === "pending" && !lockAdmin ? `<button class="btn btn-primary btn-tiny u-approve"><i class="ph-bold ph-check"></i> อนุมัติ</button>` : ""}
          <button class="btn btn-ghost btn-tiny u-edit" data-tip="${lockAdmin ? "ดูข้อมูล (บัญชี Administrator)" : "แก้ไขผู้ใช้"}" aria-label="แก้ไขผู้ใช้">
            <i class="ph-bold ${lockAdmin ? "ph-eye" : "ph-pencil-simple"}"></i></button>
          <button class="btn btn-ghost btn-tiny u-del" data-tip="ลบ" aria-label="ลบ" ${self || lockAdmin ? "disabled" : ""}><i class="ph-bold ph-trash"></i></button>
        </td></tr>`;
    }).join("");

    $("userTbody").querySelectorAll("tr").forEach((row) => {
      const id = +row.dataset.id;
      const u = state.users.find((x) => x.id === id);
      row.addEventListener("click", (e) => { if (!e.target.closest("button")) UserEdit.open(id); });
      row.querySelector(".u-edit").addEventListener("click", () => UserEdit.open(id));
      row.querySelector(".u-approve")?.addEventListener("click", async () => {
        try { await api("PATCH", `/api/admin/users/${id}`, { status: "active" }); toast(`อนุมัติ ${u.email} แล้ว`, "success"); }
        catch (e) { toast(e.message, "error"); }
        loadAll();
      });
      row.querySelector(".u-del").addEventListener("click", () => deleteUser(u));
    });
  }

  async function deleteUser(u) {
    if (!(await app.confirmDialog(`ลบผู้ใช้ ${u.email}?\nการกระทำนี้ย้อนกลับไม่ได้`, { title: "ลบผู้ใช้", danger: true }))) return false;
    try { await api("DELETE", `/api/admin/users/${u.id}`); toast("ลบผู้ใช้แล้ว", "success"); }
    catch (e) { toast(e.message, "error"); return false; }
    loadAll();
    return true;
  }

  function renderGroupChecks() {
    $("newUserGroups").innerHTML = groupBoxes([state.authCfg ? state.authCfg.default_group || "viewer" : ""], "newgroups",
      window.QC.user.is_admin ? [] : ["admin"]);
  }

  function renderPolicy() {
    const c = state.authCfg;
    const reg = { open: "เปิด — สมัครแล้วใช้ได้ทันทีในกลุ่ม Viewer", approval: "ต้องรออนุมัติ — ผู้สมัครอยู่สถานะ “รออนุมัติ” และ Admin ได้รับแจ้งเตือน",
      closed: "ปิด — Admin สร้างบัญชีให้เท่านั้น" }[c.registration];
    $("policyList").innerHTML = [
      `การสมัครเอง: <b>${reg}</b>`,
      "ผู้ใช้คนแรกของระบบได้สิทธิ์ Administrator อัตโนมัติ",
      `รหัสผ่าน ≥ ${c.password_min_length} ตัว ต้องมีทั้งตัวอักษรและตัวเลข · ผิด 5 ครั้งล็อก 15 นาที`,
      c.allowed_email_domains.length ? `อนุญาตเฉพาะอีเมล @${c.allowed_email_domains.join(", @")}` : "อนุญาตอีเมลทุกโดเมน",
      "ผู้ใช้ต้องอยู่อย่างน้อย 1 กลุ่ม — สิทธิ์ = รวมจากทุกกลุ่ม",
      "ต้องมี Administrator ที่ใช้งานได้อย่างน้อย 1 คนเสมอ · ระงับ/ลบ/ลดสิทธิ์ตัวเองไม่ได้",
      "เฉพาะ Administrator เท่านั้นที่มอบ/ถอดกลุ่ม Administrator ได้",
      `Google Sign-In: ${c.google_enabled ? "เปิดใช้งาน (อีเมลที่ยืนยันแล้วเท่านั้น)" : "ยังไม่ได้ตั้งค่า"}`,
      "ตั้งค่านโยบายได้ที่ ตั้งค่า → การเข้าใช้งาน / สมัครสมาชิก (ค่าขั้นสูง)",
    ].map((t) => `<li>${t}</li>`).join("");
  }

  async function createUser() {
    const f = $("formNewUser");
    if (!f.reportValidity()) return;
    const d = Object.fromEntries(new FormData(f));
    const groups = [...f.querySelectorAll('input[name="newgroups"]:checked')].map((i) => i.value);
    try {
      await api("POST", "/api/admin/users", { name: d.name, email: d.email, password: d.password, groups });
      toast(`สร้างผู้ใช้ ${d.email} แล้ว`, "success");
      f.reset();
    } catch (e) { toast(e.message, "error"); }
    loadAll();
  }

  // ---------------------------------------------------------------- password helpers
  function pwChecks(pw) {
    const n = state.authCfg ? state.authCfg.password_min_length : 8;
    return [[pw.length >= n, `≥ ${n} ตัว`], [/[A-Za-z]/.test(pw), "มีตัวอักษร"], [/\d/.test(pw), "มีตัวเลข"]];
  }
  function genPassword() {
    const n = Math.max(14, state.authCfg ? state.authCfg.password_min_length : 8);
    const L = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ", D = "23456789", A = L + D + "!@#$%*-_";
    const rnd = (max) => { const a = new Uint32Array(1); crypto.getRandomValues(a); return a[0] % max; };
    for (;;) {
      const pw = Array.from({ length: n }, () => A[rnd(A.length)]).join("");
      if (/[A-Za-z]/.test(pw) && /\d/.test(pw)) return pw;
    }
  }
  async function copyText(s) {
    try { await navigator.clipboard.writeText(s); return true; }
    catch {
      const t = document.createElement("textarea");
      t.value = s; document.body.appendChild(t); t.select();
      const ok = document.execCommand("copy"); t.remove(); return ok;
    }
  }

  // ---------------------------------------------------------------- Edit User modal
  const UserEdit = (() => {
    let cur = null;   // { u, ro, self, groups:Set }
    const m = modal("userModal", async () => !isDirty() ||
      app.confirmDialog("ยกเลิกการแก้ไขที่ยังไม่บันทึก?", { title: "ยังไม่ได้บันทึก", yes: "ทิ้งการแก้ไข", danger: true }));

    function payload() {
      if (!cur) return {};
      const u = cur.u, p = {};
      const name = $("umName").value.trim(), email = $("umEmail").value.trim().toLowerCase();
      if (name !== u.name) p.name = name;
      if (email !== u.email) p.email = email;
      if ($("umStatus").value !== u.status) p.status = $("umStatus").value;
      const g = [...cur.groups];
      if (g.sort().join() !== [...u.group_names].sort().join()) p.groups = state.groups.map((x) => x.name).filter((n) => cur.groups.has(n));
      if ($("umPw").value) p.password = $("umPw").value;
      return p;
    }
    const isDirty = () => !!cur && !cur.ro && Object.keys(payload()).length > 0;

    function groupLockReason(g) {
      const me = window.QC.user, u = cur.u;
      if (cur.ro) return "บัญชี Administrator แก้ไขได้โดย Administrator เท่านั้น";
      if (g.name !== "admin") return null;
      if (!me.is_admin) return "เฉพาะ Administrator เท่านั้นที่มอบ/ถอดกลุ่ม Administrator ได้";
      if (u.is_admin && cur.self) return "ถอดสิทธิ์ Administrator ของตัวเองไม่ได้";
      if (u.is_admin && u.status === "active" && activeAdmins().length <= 1) return "ต้องมี Administrator ที่ใช้งานได้อย่างน้อย 1 คน";
      return null;
    }

    function renderGroups() {
      $("umGroups").innerHTML = state.groups.map((g) => {
        const on = cur.groups.has(g.name), why = groupLockReason(g);
        return `<label class="gcard ${on ? "on" : ""} ${why ? "off" : ""}"${tipAttr(why || g.description)}>
          <input type="checkbox" value="${esc(g.name)}" ${on ? "checked" : ""} ${why ? "disabled" : ""}>
          <div style="min-width:0"><div class="gl">${esc(g.label)} ${g.name === "admin" ? '<i class="ph-bold ph-crown" style="color:var(--accent-amber)"></i>' : ""}</div>
            <div class="gd">${esc(g.description || "—")}</div>
            <div class="gn"><span data-no-i18n>${esc(g.name)}</span> · สิทธิ์ ${groupPerms(g).length}</div></div></label>`;
      }).join("");
      $("umGroupCount").textContent = cur.groups.size;
      $("umGroups").querySelectorAll("input").forEach((i) => i.addEventListener("change", () => {
        if (!i.checked && cur.groups.size === 1) {
          i.checked = true;
          toast("ผู้ใช้ต้องอยู่อย่างน้อย 1 กลุ่ม", "info");
          return;
        }
        if (i.checked) cur.groups.add(i.value); else cur.groups.delete(i.value);
        renderGroups(); renderPerms();
      }));
    }

    function renderPerms() {
      const now = new Set(state.groups.filter((g) => cur.groups.has(g.name)).flatMap(groupPerms));
      const before = new Set(cur.u.permissions);
      const all = [...new Set([...now, ...before])];
      const cats = [...new Set(state.perms.map((p) => p.category))];
      const byCat = (c) => all.filter((code) => permInfo(code).category === c);
      $("umPermCount").textContent = now.size;
      $("umPerms").innerHTML = cats.filter((c) => byCat(c).length).map((c) => `<div class="pc"><b>${esc(c)}</b>
        ${byCat(c).map((code) => {
          const p = permInfo(code), cls = now.has(code) ? (before.has(code) ? "" : "add") : "del";
          const tip = `${p.code}${p.description ? " · " + p.description : ""}${cls === "add" ? " (จะได้รับเพิ่ม)" : cls === "del" ? " (จะถูกถอด)" : ""}`;
          return `<span class="perm-pill ${cls}"${tipAttr(tip)}>${esc(p.label)}</span>`;
        }).join("")}</div>`).join("") || '<span class="muted">ไม่มีสิทธิ์</span>';
    }

    function renderPwHint() {
      const pw = $("umPw").value;
      $("umPwHint").innerHTML = pw ? pwChecks(pw).map(([ok, t]) => `<span class="${ok ? "ok" : "bad"}"><i class="ph-bold ${ok ? "ph-check" : "ph-x"}"></i> ${t}</span>`).join("")
        : `<span>รหัสผ่าน ≥ ${state.authCfg.password_min_length} ตัว ต้องมีทั้งตัวอักษรและตัวเลข</span>`;
    }

    function renderInfo(u) {
      const rows = [
        ["ID", `<span class="mono" data-no-i18n>#${u.id}</span>`],
        ["สร้างเมื่อ", fmtTime(u.created_at)],
        ["เข้าใช้ล่าสุด", fmtTime(u.last_login_at)],
        ["วิธีเข้าสู่ระบบ", [u.has_password ? "รหัสผ่าน" : "", u.google ? "Google" : ""].filter(Boolean).join(" + ") || "—"],
        ["ใส่รหัสผิดติดกัน", `${u.failed_logins || 0} ครั้ง`],
      ];
      $("umInfo").innerHTML = rows.map(([k, v]) => `<div><span class="k">${k}</span><span>${v}</span></div>`).join("");
    }

    function renderActivity(list) {
      const fmtDetail = (d) => {
        if (!d) return "";
        try {
          const o = JSON.parse(d);
          return typeof o === "object" && o ? Object.entries(o).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.map((x) => (typeof x === "object" ? x.email || JSON.stringify(x) : x)).join(", ") : typeof v === "object" ? JSON.stringify(v) : v}`).join(" · ") : String(o);
        } catch { return d; }
      };
      $("umActivity").innerHTML = list.map((e) => `<div class="act"><span class="muted">${fmtTime(e.at)}</span>
        <div><span class="a" data-no-i18n>${esc(e.action)}</span>
          ${e.actor && e.actor !== cur.u.email ? `<span class="muted">โดย</span> <span data-no-i18n>${esc(e.actor)}</span>` : ""}
          ${e.target && e.target !== cur.u.email ? `<span class="muted">→</span> <span data-no-i18n>${esc(e.target)}</span>` : ""}
          <div class="d" data-no-i18n>${esc(fmtDetail(e.detail))}</div></div></div>`).join("")
        || '<div class="empty-list-state"><span>ยังไม่มีรายการ</span></div>';
    }

    function fill(u, activity) {
      const me = window.QC.user;
      cur = { u, ro: u.is_admin && !me.is_admin, self: u.id === me.id, groups: new Set(u.group_names) };
      $("umAvatar").textContent = initials(u.name);
      $("umSub").textContent = `${u.name} · ${u.email}`;
      $("umBadges").innerHTML = (cur.self ? '<span class="chip">คุณ</span>' : "") +
        (u.is_admin ? '<span class="chip admin">Administrator</span>' : "") +
        (u.google ? '<span class="chip ghost"><i class="ph ph-google-logo"></i> Google</span>' : "");
      $("umReadonly").classList.toggle("hidden", !cur.ro);
      $("umName").value = u.name; $("umEmail").value = u.email; $("umStatus").value = u.status;
      $("umName").disabled = $("umEmail").disabled = cur.ro;
      $("umStatus").disabled = cur.ro || cur.self;
      $("umStatus").closest(".field").dataset.tip = cur.self ? "ระงับบัญชีของตัวเองไม่ได้" : "";
      const locked = isLocked(u);
      $("umLock").classList.toggle("hidden", !locked);
      if (locked) $("umLockText").textContent = `บัญชีถูกล็อกชั่วคราวเพราะใส่รหัสผ่านผิดหลายครั้ง — ปลดล็อกอัตโนมัติ ${fmtTime(u.locked_until)}`;
      $("umUnlock").disabled = cur.ro;
      $("umPwSec").classList.toggle("hidden", cur.ro);
      $("umPw").value = ""; $("umPw").type = "password";
      $("umSave").classList.toggle("hidden", cur.ro);
      $("umDelete").disabled = cur.ro || cur.self;
      $("umDelete").dataset.tip = cur.self ? "ลบบัญชีของตัวเองไม่ได้" : "";
      renderGroups(); renderPerms(); renderPwHint(); renderInfo(u); renderActivity(activity);
    }

    async function open(id) {
      let d;
      try { d = await api("GET", `/api/admin/users/${id}`); } catch (e) { toast(e.message, "error"); return; }
      fill(d.user, d.activity);
      m.open();
      if (!cur.ro) setTimeout(() => $("umName").focus(), 30);
    }

    async function save() {
      if (!cur || cur.ro) return;
      const p = payload();
      if (!Object.keys(p).length) { toast("ไม่มีการเปลี่ยนแปลง", "info"); return; }
      if (p.name !== undefined && p.name.length < 2) { toast("ชื่อต้องยาวอย่างน้อย 2 ตัวอักษร", "error"); $("umName").focus(); return; }
      if (p.email !== undefined && !$("umEmail").checkValidity()) { toast("อีเมลไม่ถูกต้อง", "error"); $("umEmail").focus(); return; }
      if (p.password && pwChecks(p.password).some(([ok]) => !ok)) { toast("รหัสผ่านยังไม่ผ่านนโยบาย", "error"); $("umPw").focus(); return; }
      $("umSave").disabled = true;
      try {
        const r = await api("PATCH", `/api/admin/users/${cur.u.id}`, p);
        toast(`บันทึก ${r.user.email} แล้ว`, "success");
        cur = null;
        m.close(true);
        loadAll();
      } catch (e) { toast(e.message, "error"); }
      finally { $("umSave").disabled = false; }
    }

    async function unlock() {
      try {
        await api("PATCH", `/api/admin/users/${cur.u.id}`, { unlock: true });
        toast(`ปลดล็อก ${cur.u.email} แล้ว`, "success");
        const d = await api("GET", `/api/admin/users/${cur.u.id}`);
        const keep = { name: $("umName").value, email: $("umEmail").value, status: $("umStatus").value, groups: cur.groups, pw: $("umPw").value };
        fill(d.user, d.activity);
        $("umName").value = keep.name; $("umEmail").value = keep.email; $("umStatus").value = keep.status; $("umPw").value = keep.pw;
        cur.groups = keep.groups; renderGroups(); renderPerms(); renderPwHint();
        loadAll();
      } catch (e) { toast(e.message, "error"); }
    }

    function init() {
      $("umClose").addEventListener("click", () => m.close());
      $("umCancel").addEventListener("click", () => m.close());
      $("umSave").addEventListener("click", save);
      $("umUnlock").addEventListener("click", unlock);
      $("umDelete").addEventListener("click", async () => { if (cur && (await deleteUser(cur.u))) { cur = null; m.close(true); } });
      $("umPw").addEventListener("input", renderPwHint);
      $("umPwShow").addEventListener("click", () => { $("umPw").type = $("umPw").type === "password" ? "text" : "password"; });
      $("umPwGen").addEventListener("click", () => { $("umPw").value = genPassword(); $("umPw").type = "text"; renderPwHint(); });
      $("umPwCopy").addEventListener("click", async () => {
        if (!$("umPw").value) return toast("ยังไม่มีรหัสผ่านให้คัดลอก", "info");
        toast((await copyText($("umPw").value)) ? "คัดลอกรหัสผ่านแล้ว" : "คัดลอกไม่สำเร็จ", "info");
      });
      $("umName").addEventListener("keydown", (e) => { if (e.key === "Enter") save(); });
      $("umEmail").addEventListener("keydown", (e) => { if (e.key === "Enter") save(); });
    }
    return { open, init };
  })();

  // ---------------------------------------------------------------- groups list & matrix
  function renderGroups() {
    const canManage = window.QC.can("groups.manage");
    $("groupList").innerHTML = state.groups.map((g) => `
      <div class="pending-item compact" data-id="${g.id}">
        <div class="pending-info g-edit-hit">
          <div class="pending-name">${esc(g.label)} <span class="chip" data-no-i18n>${esc(g.name)}</span>
            ${g.is_system ? '<span class="chip admin">ระบบ</span>' : ""}</div>
          <div class="muted" style="font-size:12px">${esc(g.description || "—")} · สมาชิก ${g.member_count} · สิทธิ์ ${groupPerms(g).length}</div>
        </div>
        ${canManage ? `<button class="btn btn-ghost btn-tiny g-edit" data-tip="แก้ไขกลุ่ม" aria-label="แก้ไขกลุ่ม"><i class="ph-bold ph-pencil-simple"></i></button>` : ""}
        ${!g.is_system && canManage ? `<button class="btn btn-ghost btn-tiny g-del" aria-label="ลบกลุ่ม" ${g.member_count ? 'disabled data-tip="ยังมีสมาชิก"' : 'data-tip="ลบกลุ่ม"'}><i class="ph-bold ph-trash"></i></button>` : ""}
      </div>`).join("");
    $("groupList").querySelectorAll("[data-id]").forEach((row) => {
      const id = +row.dataset.id;
      if (!canManage) return;
      row.querySelector(".g-edit").addEventListener("click", () => GroupEdit.open(id));
      row.querySelector(".g-edit-hit").addEventListener("click", () => GroupEdit.open(id));
      row.querySelector(".g-del")?.addEventListener("click", () => deleteGroup(state.groups.find((x) => x.id === id)));
    });
    $("copyFromGroup").innerHTML = '<option value="">— ไม่มีสิทธิ์ (ไปติ๊กใน Matrix) —</option>' +
      state.groups.map((g) => `<option value="${esc(g.name)}">${esc(g.label)}</option>`).join("");
  }

  async function deleteGroup(g) {
    if (!(await app.confirmDialog(`ลบกลุ่ม ${g.label}?`, { title: "ลบกลุ่ม", danger: true }))) return false;
    try { await api("DELETE", `/api/admin/groups/${g.id}`); toast("ลบกลุ่มแล้ว", "success"); }
    catch (e) { toast(e.message, "error"); return false; }
    loadAll();
    return true;
  }

  function renderMatrix() {
    const canManage = window.QC.can("groups.manage");
    const cats = [...new Set(state.perms.map((p) => p.category))];
    let html = `<thead><tr><th>สิทธิ์</th>${state.groups.map((g) => `<th>${canManage
      ? `<button class="btn btn-ghost btn-tiny m-edit" data-g="${g.id}" data-tip="แก้ไขกลุ่ม">${esc(g.label)} <i class="ph-bold ph-pencil-simple"></i></button>`
      : esc(g.label)}</th>`).join("")}</tr></thead><tbody>`;
    for (const c of cats) {
      html += `<tr class="cat"><td colspan="${state.groups.length + 1}">${esc(c)}</td></tr>`;
      for (const p of state.perms.filter((x) => x.category === c)) {
        html += `<tr><td><div style="font-weight:600">${esc(p.label)}</div><div class="muted" style="font-size:11px">${esc(p.code)}${p.description ? " · " + esc(p.description) : ""}</div></td>` +
          state.groups.map((g) => `<td><input type="checkbox" data-g="${g.id}" data-p="${esc(p.code)}" aria-label="${esc(g.label)}: ${esc(p.label)}"
             ${groupPerms(g).includes(p.code) ? "checked" : ""} ${g.locked || !canManage ? "disabled" : ""}></td>`).join("") + "</tr>";
      }
    }
    $("permMatrix").innerHTML = html + "</tbody>";
    $("permMatrix").querySelectorAll(".m-edit").forEach((b) => b.addEventListener("click", () => GroupEdit.open(+b.dataset.g)));
    $("btnSaveMatrix").disabled = !canManage;
  }

  async function saveMatrix() {
    const changed = [];
    for (const g of state.groups.filter((x) => !x.locked)) {
      const perms = [...document.querySelectorAll(`#permMatrix input[data-g="${g.id}"]:checked`)].map((i) => i.dataset.p).sort();
      if (perms.join() !== [...g.permissions].sort().join()) changed.push([g, perms]);
    }
    if (!changed.length) return toast("ไม่มีการเปลี่ยนแปลง", "info");
    try {
      for (const [g, perms] of changed) await api("PATCH", `/api/admin/groups/${g.id}`, { permissions: perms });
      toast(`บันทึกสิทธิ์ ${changed.map(([g]) => g.label).join(", ")} แล้ว`, "success");
    } catch (e) { toast(e.message, "error"); }
    loadAll();
  }

  async function createGroup() {
    const f = $("formNewGroup");
    if (!f.reportValidity()) return;
    const d = Object.fromEntries(new FormData(f));
    const src = state.groups.find((g) => g.name === d.copy_from);
    try {
      const r = await api("POST", "/api/admin/groups", { name: d.name, label: d.label, description: d.description,
        permissions: src ? groupPerms(src) : [] });
      toast(`สร้างกลุ่ม ${d.label} แล้ว`, "success");
      f.reset();
      await loadAll();
      GroupEdit.open(r.group.id);   // ต่อด้วยการกำหนดสิทธิ์ + สมาชิกได้ทันที
    } catch (e) { toast(e.message, "error"); loadAll(); }
  }

  // ---------------------------------------------------------------- Edit Group modal
  const GroupEdit = (() => {
    let cur = null;   // { g, perms:Set, members:Set, orig:Set, membersRO }
    const m = modal("groupModal", async () => !isDirty() ||
      app.confirmDialog("ยกเลิกการแก้ไขที่ยังไม่บันทึก?", { title: "ยังไม่ได้บันทึก", yes: "ทิ้งการแก้ไข", danger: true }));

    const sameSet = (a, b) => a.size === b.size && [...a].every((x) => b.has(x));
    function changes() {
      if (!cur) return {};
      const g = cur.g, p = {};
      const label = $("gmLabel").value.trim(), desc = $("gmDesc").value.trim();
      if (label !== g.label) p.label = label;
      if (desc !== (g.description || "")) p.description = desc;
      if (!g.locked && !sameSet(cur.perms, new Set(g.permissions))) p.permissions = [...cur.perms].sort();
      return { group: p, members: sameSet(cur.members, cur.orig) ? null : [...cur.members] };
    }
    const isDirty = () => { const c = changes(); return !!cur && (Object.keys(c.group || {}).length > 0 || !!c.members); };

    function renderPerms() {
      const g = cur.g, ro = g.locked || !window.QC.can("groups.manage");
      const cats = [...new Set(state.perms.map((p) => p.category))];
      $("gmLocked").classList.toggle("hidden", !g.locked);
      $("gmPermCount").textContent = `${cur.perms.size}/${state.perms.length}`;
      $("gmPerms").innerHTML = cats.map((c) => {
        const ps = state.perms.filter((p) => p.category === c), n = ps.filter((p) => cur.perms.has(p.code)).length;
        return `<div class="perm-cat" data-cat="${esc(c)}"><header><b>${esc(c)} <span class="muted">${n}/${ps.length}</span></b>
          ${ro ? "" : `<button class="btn btn-ghost btn-tiny cat-toggle" type="button">${n === ps.length ? "ล้างทั้งหมวด" : "เลือกทั้งหมวด"}</button>`}</header>
          ${ps.map((p) => `<label class="${ro ? "disabled" : ""}"${tipAttr(p.description)}><input type="checkbox" value="${esc(p.code)}" ${cur.perms.has(p.code) ? "checked" : ""} ${ro ? "disabled" : ""}>
            <span><span>${esc(p.label)}</span><br><span class="c" data-no-i18n>${esc(p.code)}</span></span></label>`).join("")}</div>`;
      }).join("");
      $("gmPerms").querySelectorAll("input").forEach((i) => i.addEventListener("change", () => {
        if (i.checked) cur.perms.add(i.value); else cur.perms.delete(i.value);
        renderPerms();
      }));
      $("gmPerms").querySelectorAll(".cat-toggle").forEach((b) => b.addEventListener("click", () => {
        const codes = state.perms.filter((p) => p.category === b.closest(".perm-cat").dataset.cat).map((p) => p.code);
        const all = codes.every((c) => cur.perms.has(c));
        codes.forEach((c) => (all ? cur.perms.delete(c) : cur.perms.add(c)));
        renderPerms();
      }));
    }

    function removeReason(u) {
      const me = window.QC.user, g = cur.g;
      if (cur.membersRO) return "เฉพาะ Administrator เท่านั้นที่จัดการสมาชิกกลุ่ม Administrator ได้";
      if (u.is_admin && !me.is_admin) return "เฉพาะ Administrator เท่านั้นที่แก้บัญชี Administrator ได้";
      if (u.group_names.length === 1 && u.group_names[0] === g.name) return "ผู้ใช้ต้องอยู่อย่างน้อย 1 กลุ่ม — เพิ่มกลุ่มอื่นให้ก่อน";
      if (g.name === "admin" && u.id === me.id) return "ถอดสิทธิ์ Administrator ของตัวเองไม่ได้";
      if (g.name === "admin" && u.status === "active") {
        const left = state.users.filter((x) => x.status === "active" && cur.members.has(x.id)).length;
        if (left <= 1) return "ต้องมี Administrator ที่ใช้งานได้อย่างน้อย 1 คน";
      }
      return null;
    }

    function renderMembers() {
      const me = window.QC.user;
      const shown = state.users.filter((u) => cur.members.has(u.id) || cur.orig.has(u.id));
      $("gmMemberCount").textContent = cur.members.size;
      $("gmMembersLocked").classList.toggle("hidden", !cur.membersRO);
      $("gmMembers").innerHTML = shown.map((u) => {
        const st = cur.members.has(u.id) ? (cur.orig.has(u.id) ? "" : "add") : "del";
        const why = st === "" ? removeReason(u) : null;
        const btn = st === "del"
          ? `<button class="btn btn-ghost btn-tiny m-undo" type="button" data-tip="ยกเลิกการนำออก"><i class="ph-bold ph-arrow-counter-clockwise"></i></button>`
          : st === "add"
            ? `<button class="btn btn-ghost btn-tiny m-undo" type="button" data-tip="ยกเลิกการเพิ่ม"><i class="ph-bold ph-x"></i></button>`
            : `<button class="btn btn-ghost btn-tiny m-rm" type="button" aria-label="นำออกจากกลุ่ม" ${why ? "disabled" : ""} data-tip="${esc(why || "นำออกจากกลุ่ม")}"><i class="ph-bold ph-user-minus"></i></button>`;
        return `<div class="member-row ${st}" data-id="${u.id}"><div class="u-ava" aria-hidden="true" data-no-i18n>${esc(initials(u.name))}</div>
          <div class="grow"><div class="u-line"><span class="u-name">${esc(u.name)}</span>${u.id === me.id ? '<span class="chip">คุณ</span>' : ""}
            <span class="status-pill-sm ${u.status}">${STATUS[u.status]}</span>
            ${st === "add" ? '<span class="chip ghost">จะเพิ่ม</span>' : st === "del" ? '<span class="chip lock">จะนำออก</span>' : ""}</div>
            <div class="u-mail" data-no-i18n>${esc(u.email)}</div></div>${btn}</div>`;
      }).join("") || '<div class="empty-list-state"><span>ยังไม่มีสมาชิก</span></div>';
      $("gmMembers").querySelectorAll(".member-row").forEach((row) => {
        const id = +row.dataset.id;
        row.querySelector(".m-rm")?.addEventListener("click", () => { cur.members.delete(id); renderMembers(); });
        row.querySelector(".m-undo")?.addEventListener("click", () => {
          if (cur.members.has(id)) cur.members.delete(id); else cur.members.add(id);
          renderMembers();
        });
      });
      const cand = state.users.filter((u) => !cur.members.has(u.id) && !(u.is_admin && !me.is_admin));
      $("gmAddRow").classList.toggle("hidden", cur.membersRO);
      $("gmAddUser").innerHTML = `<option value="">${esc(tr(cand.length ? "— เลือกผู้ใช้ที่จะเพิ่ม —" : "— ผู้ใช้ทุกคนอยู่ในกลุ่มนี้แล้ว —"))}</option>` +
        cand.map((u) => `<option value="${u.id}" data-no-i18n>${esc(u.name)} · ${esc(u.email)}</option>`).join("");
      $("gmAddBtn").disabled = !cand.length;
    }

    function fill(g) {
      const me = window.QC.user;
      const members = new Set(state.users.filter((u) => u.group_names.includes(g.name)).map((u) => u.id));
      cur = { g, perms: new Set(groupPerms(g)), members, orig: new Set(members), membersRO: g.name === "admin" && !me.is_admin };
      $("gmCode").textContent = g.name;
      $("gmBadges").innerHTML = (g.is_system ? '<span class="chip admin">ระบบ</span>' : "") +
        (g.locked ? '<span class="chip ghost"><i class="ph-bold ph-lock"></i> ทุกสิทธิ์</span>' : "");
      $("gmLabel").value = g.label; $("gmDesc").value = g.description || "";
      const del = $("gmDelete");
      del.classList.toggle("hidden", g.is_system);
      del.disabled = g.member_count > 0;
      del.dataset.tip = g.member_count > 0 ? "ย้ายสมาชิกออกก่อน" : "";
      renderPerms(); renderMembers();
    }

    function open(id) {
      const g = state.groups.find((x) => x.id === id);
      if (!g) return;
      fill(g);
      m.open();
      setTimeout(() => $("gmLabel").focus(), 30);
    }

    async function save() {
      if (!cur) return;
      const c = changes();
      if (!Object.keys(c.group).length && !c.members) { toast("ไม่มีการเปลี่ยนแปลง", "info"); return; }
      if (c.group.label !== undefined && !c.group.label) { toast("ต้องมีชื่อที่แสดง", "error"); $("gmLabel").focus(); return; }
      const g = cur.g;
      $("gmSave").disabled = true;
      try {
        if (Object.keys(c.group).length) await api("PATCH", `/api/admin/groups/${g.id}`, c.group);
        if (c.members) {
          const r = await fetch(`/api/admin/groups/${g.id}/members`, { method: "PUT", headers: J, body: JSON.stringify({ user_ids: c.members }) });
          const j = await r.json().catch(() => ({}));
          if (!r.ok && r.status !== 207) throw new Error(j.error || `HTTP ${r.status}`);
          (j.errors || []).forEach((e) => toast(`${e.email}: ${e.error}`, "error"));
          if (r.status === 207) {   // บางคนไม่สำเร็จ -> คงหน้าต่างไว้พร้อมสถานะล่าสุด
            await loadAll();
            fill(state.groups.find((x) => x.id === g.id));
            return;
          }
        }
        toast(`บันทึกกลุ่ม ${$("gmLabel").value.trim()} แล้ว`, "success");
        cur = null;
        m.close(true);
        loadAll();
      } catch (e) { toast(e.message, "error"); }
      finally { $("gmSave").disabled = false; }
    }

    function init() {
      $("gmClose").addEventListener("click", () => m.close());
      $("gmCancel").addEventListener("click", () => m.close());
      $("gmSave").addEventListener("click", save);
      $("gmDelete").addEventListener("click", async () => { if (cur && (await deleteGroup(cur.g))) { cur = null; m.close(true); } });
      $("gmAddBtn").addEventListener("click", () => {
        const id = +$("gmAddUser").value;
        if (!id) return toast("เลือกผู้ใช้ก่อน", "info");
        cur.members.add(id); renderMembers();
      });
    }
    return { open, init };
  })();

  // ---------------------------------------------------------------- broadcast & audit
  function renderTargets() {
    $("bcTarget").innerHTML = '<option value="all">ผู้ใช้ทั้งหมด</option>' +
      state.groups.map((g) => `<option value="group:${esc(g.name)}">กลุ่ม: ${esc(g.label)}</option>`).join("");
  }

  async function broadcast() {
    const f = $("formBroadcast");
    if (!f.reportValidity()) return;
    const d = Object.fromEntries(new FormData(f));
    const target = d.target === "all" ? { type: "all" } : { type: "group", value: d.target.slice(6) };
    try {
      const r = await api("POST", "/api/admin/alerts", { title: d.title, message: d.message, level: d.level, target });
      toast(`ส่งข้อความถึง ${r.sent} คนแล้ว`, "success");
      f.reset();
    } catch (e) { toast(e.message, "error"); }
  }

  async function loadAudit() {
    try {
      const r = await api("GET", "/api/admin/audit?limit=200");
      $("auditList").innerHTML = r.entries.map((e) => `<div class="audit-row">
        <span class="muted">${fmtTime(e.at)}</span><span>${esc(e.actor)}</span>
        <span><span class="a">${esc(e.action)}</span> ${esc(e.target || "")} <span class="muted">${esc(e.detail || "")}</span></span></div>`).join("")
        || '<div class="empty-list-state"><span>ยังไม่มีรายการ</span></div>';
    } catch (e) { $("auditList").textContent = e.message; }
  }

  // ---------------------------------------------------------------- wiring
  function initSubtabs() {
    document.querySelectorAll("#adminSubtabs button").forEach((b) => {
      if (b.dataset.perm && !window.QC.can(b.dataset.perm)) b.classList.add("hidden");
      b.addEventListener("click", () => {
        document.querySelectorAll("#adminSubtabs button").forEach((x) => x.classList.toggle("active", x === b));
        document.querySelectorAll(".admin-sub").forEach((s) => s.classList.toggle("hidden", s.id !== `sub-${b.dataset.sub}`));
        if (b.dataset.sub === "audit") loadAudit();
      });
    });
  }

  function initFilters() {
    let t = null;
    $("userSearch").addEventListener("input", (e) => {
      clearTimeout(t);
      t = setTimeout(() => { filters.q = e.target.value; renderUsers(); }, 120);
    });
    $("userFilterStatus").addEventListener("change", (e) => { filters.status = e.target.value; renderUsers(); });
    $("userFilterGroup").addEventListener("change", (e) => { filters.group = e.target.value; renderUsers(); });
  }

  const modalOpen = () => !$("userModal").classList.contains("hidden") || !$("groupModal").classList.contains("hidden");

  document.addEventListener("DOMContentLoaded", async () => {
    await window.QC.ready;
    if (!window.QC.can("users.manage")) return;
    initSubtabs();
    initFilters();
    UserEdit.init();
    GroupEdit.init();
    $("btnCreateUser").addEventListener("click", createUser);
    $("btnCreateGroup").addEventListener("click", createGroup);
    $("btnSaveMatrix").addEventListener("click", saveMatrix);
    $("btnBroadcast").addEventListener("click", broadcast);
    $("btnAuditRefresh").addEventListener("click", loadAudit);
    document.querySelector('.nav-tab[data-tab="admin"]').addEventListener("click", loadAll);
    loadAll().catch((e) => toast(e.message, "error"));
    // รีเฟรชพื้นหลัง (badge รออนุมัติ) — ไม่รบกวนขณะเปิดหน้าต่างแก้ไขอยู่
    setInterval(() => { if (modalOpen() || document.getElementById("tab-admin").classList.contains("active")) return; loadAll().catch(() => {}); }, 30000);
  });
})();
