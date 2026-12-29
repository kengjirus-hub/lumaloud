/* Lumaloud — หน้าจอของ Desktop app (vanilla JS ไม่ต้อง build) */
"use strict";

// ====================================================================== utils
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// หน้าจอคุยกับโปรแกรมผ่าน pywebview bridge เท่านั้น (ไม่มี HTTP / ไม่มีโหมด browser)
const ready = new Promise((res) => {
  if (window.pywebview && window.pywebview.api) res();
  else window.addEventListener("pywebviewready", () => res(), { once: true });
});
async function call(method, args = {}) {
  await ready;
  const r = await window.pywebview.api.call(method, args);
  if (!r || !r.ok) throw new Error((r && r.error) || "เกิดข้อผิดพลาด");
  return r.data;
}

function toast(msg, kind = "ok", ms = 3200) {
  const t = document.createElement("div");
  t.className = `toast ${kind}`;
  t.innerHTML = `<i class="ph-bold ${kind === "err" ? "ph-warning-circle" : "ph-check-circle"}"></i><span>${esc(msg)}</span>`;
  $("#toasts").appendChild(t);
  setTimeout(() => t.remove(), ms);
}
const fail = (e) => toast(e.message || String(e), "err", 5000);

function modal(html, onMount) {
  return new Promise((resolve) => {
    const m = $("#modal"), c = $("#modalCard");
    c.innerHTML = html;
    m.hidden = false;
    const close = (v) => { m.hidden = true; c.innerHTML = ""; document.removeEventListener("keydown", key); resolve(v); };
    const key = (e) => { if (e.key === "Escape") close(null); };
    document.addEventListener("keydown", key);
    m.onclick = (e) => { if (e.target === m) close(null); };
    $$("[data-close]", c).forEach((b) => (b.onclick = () => close(null)));
    onMount && onMount(c, close);
  });
}
function confirmBox(title, text, okText = "ตกลง", danger = false) {
  return modal(`<h3>${esc(title)}</h3><p>${text}</p><div class="row"><button class="btn ghost" data-close>ยกเลิก</button>
    <button class="btn ${danger ? "danger" : "primary"}" id="mOk">${esc(okText)}</button></div>`,
    (c, close) => { $("#mOk", c).onclick = () => close(true); $("#mOk", c).focus(); });
}
function promptBox(title, label, value = "", multiline = false) {
  return modal(`<h3>${esc(title)}</h3><label>${esc(label)}</label>
    ${multiline ? `<textarea id="mIn" rows="5">${esc(value)}</textarea>` : `<input id="mIn" value="${esc(value)}">`}
    <div class="row"><button class="btn ghost" data-close>ยกเลิก</button><button class="btn primary" id="mOk">ตกลง</button></div>`,
    (c, close) => {
      const i = $("#mIn", c); i.focus(); i.select && i.select();
      $("#mOk", c).onclick = () => close(i.value);
      if (!multiline) i.onkeydown = (e) => { if (e.key === "Enter") close(i.value); };
    });
}

const fmtBytes = (b) => {
  if (b == null) return "-";
  const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0; let v = b;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(v >= 100 || i === 0 ? 0 : 1)} ${u[i]}`;
};
const fmtDur = (s) => {
  if (s == null || isNaN(s)) return "-";
  s = Math.max(0, Math.round(s));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(x).padStart(2, "0")}` : `${m}:${String(x).padStart(2, "0")}`;
};
const fmtWhen = (t) => {
  if (!t) return "-";
  const d = new Date(t * 1000), now = Date.now(), diff = (now - d.getTime()) / 1000;
  if (diff < 60) return "เมื่อสักครู่";
  if (diff < 3600) return `${Math.floor(diff / 60)} นาทีที่แล้ว`;
  if (diff < 86400 && d.getDate() === new Date().getDate()) return `วันนี้ ${d.toLocaleTimeString("th-TH", { hour: "2-digit", minute: "2-digit" })}`;
  return d.toLocaleString("th-TH", { day: "numeric", month: "short", year: "2-digit", hour: "2-digit", minute: "2-digit" });
};
function tc(sec, fps) {
  if (sec == null) return "-";
  sec = Math.max(0, sec);
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = Math.floor(sec % 60);
  const p = (n, w = 2) => String(n).padStart(w, "0");
  if (fps && S.app.timecode_mode !== "ms") {
    let f = Math.round((sec - Math.floor(sec)) * fps);
    if (f >= Math.round(fps)) f = Math.round(fps) - 1;
    return `${p(h)}:${p(m)}:${p(s)}:${p(f)}`;
  }
  return `${p(h)}:${p(m)}:${p(s)}.${p(Math.round((sec - Math.floor(sec)) * 1000), 3)}`;
}
const num = (v, d = 1, unit = "") => (v == null || isNaN(v) ? "-" : `${Number(v).toFixed(d)}${unit}`);

const CAT = { video: "ภาพ", audio: "เสียง", file: "ไฟล์" };
const COMPAT = { ok: "รองรับ", no: "ไม่รองรับ", na: "ไม่มีข้อมูล" };
const compatText = (names) => (names == null ? "" : names.length ? names.join(", ") : "ยังไม่รองรับระบบใด");

// ====================================================================== state
const S = {
  settings: null, app: {}, info: {}, jobs: [], v: -1, view: "home", report: null,
  histFilter: { q: "", kind: "" }, histSel: new Set(), sgroup: "p:general",
};

function applyLook() {
  const a = S.app;
  let theme = a.theme || "dark";
  if (theme === "auto") theme = matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  document.documentElement.dataset.theme = theme;
  document.documentElement.dataset.accent = a.accent || "lime";
  document.documentElement.style.setProperty("--fs", (Number(a.font_scale) || 100) / 100);
  document.body.classList.toggle("compact", !!a.compact_list);
}
matchMedia("(prefers-color-scheme: light)").addEventListener("change", applyLook);

function setSettings(s) {
  S.settings = s;
  S.app = s.app;
  applyLook();
  const q = $("#profileQuick");
  q.innerHTML = s.profiles.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("");
  q.value = s.active;
}

// ====================================================================== router
const VIEWS = ["home", "folders", "history", "settings", "report"];
function route() {
  const h = location.hash.replace(/^#/, "") || "home";
  const [view, arg] = h.split("/");
  S.view = VIEWS.includes(view) ? view : "home";
  VIEWS.forEach((v) => ($(`#view-${v}`).hidden = v !== S.view));
  $$(".nav a").forEach((a) => a.classList.toggle("on", a.dataset.view === S.view || (S.view === "report" && a.dataset.view === "history")));
  if (S.view !== "report") stopPlayer();
  if (S.view === "folders") loadFolders();
  if (S.view === "history") loadHistory();
  if (S.view === "settings") { if (arg) S.sgroup = decodeURIComponent(arg); renderSettings(); }
  if (S.view === "report" && arg) openReport(arg);
  $(".main").scrollTop = 0;
}
window.addEventListener("hashchange", route);
const go = (h) => { if (location.hash === `#${h}`) route(); else location.hash = h; };

// ====================================================================== add files / folders
async function addPaths(paths) {
  if (!paths || !paths.length) return;
  try {
    const r = await call("add", { paths, profile: $("#profileQuick").value });
    let msg = `เพิ่มเข้าคิว ${r.added} ไฟล์`;
    if (r.skipped) msg += ` · ข้าม ${r.skipped} (อยู่ในคิวแล้ว)`;
    if (r.rejected && r.rejected.length) msg += ` · ไม่รองรับ ${r.rejected.length}`;
    toast(msg);
    poll(true);
    if (S.view !== "home") go("home");
  } catch (e) { fail(e); }
}
window.qcDropPaths = (paths, n) => {
  $("#drop").classList.remove("over");
  if (!paths.length) { if (n) toast("อ่าน path ของไฟล์ที่วางไม่ได้ — ใช้ปุ่ม “เลือกไฟล์” แทน", "err"); return; }
  addPaths(paths);
};

async function pickFiles() {
  try { addPaths(await call("pick_files")); } catch (e) { fail(e); }
}
async function addFolder() {
  try {
    const r = await call("folder_add");
    if (!r.folder) return;
    toast(`เปิด Auto check: ${r.folder.path}`);
    renderFolders(r.folders);
    poll(true);
  } catch (e) { fail(e); }
}
window.qcMenu = (what) => {
  if (what === "files") pickFiles();
  else if (what === "folder") addFolder();
  else go(what);
};

// drag & drop: แสดงผลตอนลากเข้า — path จริงมาจาก pywebview (qcDropPaths)
let dragDepth = 0;
window.addEventListener("dragenter", (e) => { e.preventDefault(); dragDepth++; if (S.view !== "home") go("home"); $("#drop").classList.add("over"); });
window.addEventListener("dragleave", () => { dragDepth = Math.max(0, dragDepth - 1); if (!dragDepth) $("#drop").classList.remove("over"); });
window.addEventListener("dragover", (e) => e.preventDefault());
window.addEventListener("drop", (e) => {
  e.preventDefault(); dragDepth = 0;
  setTimeout(() => $("#drop").classList.remove("over"), 50);
});

// ====================================================================== queue
const jobEls = new Map();
function jobIcon(j) {
  if (j.status === "running") return `<div class="ico running"><i class="ph-bold ph-circle-notch"></i></div>`;
  if (j.status === "queued") return `<div class="ico"><i class="ph-bold ph-hourglass-medium"></i></div>`;
  if (j.status === "cancelled") return `<div class="ico"><i class="ph-bold ph-prohibit"></i></div>`;
  if (j.status === "error") return `<div class="ico error"><i class="ph-bold ph-warning-circle"></i></div>`;
  return `<div class="ico done"><i class="ph-bold ph-chart-bar"></i></div>`;
}
function jobHtml(j) {
  const done = j.status === "done" || j.status === "error";
  const pct = Math.round((j.progress || 0) * 100);
  const src = j.source === "folder" ? `<span class="pill src"><i class="ph ph-folder-simple-star"></i>Auto</span>` : "";
  let right = "";
  if (j.status === "running" || j.status === "queued")
    right = `<button class="btn sm ghost" data-act="cancel" title="ยกเลิก"><i class="ph-bold ph-x"></i></button>`;
  else {
    right = (j.report_id ? `<button class="btn sm" data-act="open"><i class="ph-bold ph-eye"></i>ดูผล</button>` : "") +
      `<button class="btn icon ghost" data-act="retry" title="วิเคราะห์อีกครั้ง"><i class="ph-bold ph-arrow-clockwise"></i></button>
       <button class="btn icon ghost" data-act="reveal" title="เปิดโฟลเดอร์"><i class="ph-bold ph-folder-open"></i></button>
       <button class="btn icon ghost" data-act="remove" title="เอาออกจากรายการ"><i class="ph-bold ph-trash"></i></button>`;
  }
  let status = "";
  if (j.status === "running") status = `<span>${esc(j.stage || "")} · ${pct}%${j.eta != null ? ` · เหลือ ~${fmtDur(j.eta)}` : ""}</span>`;
  else if (j.status === "queued") status = `<span>${esc(j.stage || "รอคิว")}</span>`;
  else if (j.status === "cancelled") status = `<span>ยกเลิกแล้ว</span>`;
  else if (j.status === "error") status = `<span class="pill error">วิเคราะห์ไม่สำเร็จ</span>`;
  else if (j.status === "done") {
    status = `<span class="pill">${j.events ? `พบ ${j.events} จุด` : "ไม่พบจุดที่ต้องดู"}</span>`;
    if (j.compat) status += `<span class="pill compat" title="รองรับการนำไปใช้กับ"><i class="ph ph-plugs-connected"></i>${esc(compatText(j.compat))}</span>`;
  }
  return `${jobIcon(j)}
    <div style="min-width:0">
      <div class="name" title="${esc(j.path)}">${esc(j.name)}</div>
      <div class="meta">${status}${src}<span>${fmtBytes(j.size)}</span>${j.profile_name ? `<span>${esc(j.profile_name)}</span>` : ""}
        <span class="path">${esc(j.path)}</span></div>
      ${j.status === "running" ? `<div class="prog"><div style="width:${pct}%"></div></div>` : ""}
      ${j.status === "error" && j.error ? `<div class="err">${esc(j.error)}</div>` : ""}
    </div>
    <div class="acts">${right}</div>`;
}
function renderJobs() {
  const box = $("#jobs");
  const ids = new Set(S.jobs.map((j) => j.id));
  for (const [id, el] of jobEls) if (!ids.has(id)) { el.remove(); jobEls.delete(id); }
  let prev = null;
  for (const j of S.jobs) {
    let el = jobEls.get(j.id);
    const key = JSON.stringify([j.status, j.stage, Math.round((j.progress || 0) * 100), j.events, j.compat, j.eta, j.error, j.profile_name]);
    if (!el) { el = document.createElement("div"); el.className = "job"; el.dataset.id = j.id; jobEls.set(j.id, el); }
    if (el.dataset.key !== key) { el.innerHTML = jobHtml(j); el.dataset.key = key; el.classList.toggle("clickable", !!j.report_id); }
    const want = prev ? prev.nextSibling : box.firstChild;
    if (want !== el) box.insertBefore(el, want);
    prev = el;
  }
  $("#jobsEmpty").hidden = S.jobs.length > 0;
}
$("#jobs").addEventListener("click", async (e) => {
  const card = e.target.closest(".job");
  if (!card) return;
  const j = S.jobs.find((x) => x.id === card.dataset.id);
  if (!j) return;
  const b = e.target.closest("[data-act]");
  const act = b ? b.dataset.act : (j.report_id ? "open" : null);
  try {
    if (act === "open") go(`report/${j.report_id}`);
    else if (act === "cancel") await call("job_cancel", { id: j.id });
    else if (act === "retry") { await call("job_retry", { id: j.id }); toast("เพิ่มเข้าคิวอีกครั้ง"); }
    else if (act === "remove") await call("job_remove", { id: j.id });
    else if (act === "reveal") revealPath(j.path);
    poll(true);
  } catch (err) { fail(err); }
});
async function revealPath(p) {
  try { if (!await call("reveal", { path: p })) toast("ไม่พบไฟล์ที่เดิม", "err"); } catch (e) { fail(e); }
}

let polling = null, pollBusy = false, lastBusy = 0;
async function poll(force = false) {
  if (pollBusy && !force) return;
  pollBusy = true;
  try {
    const d = await call("poll", { v: force ? -1 : S.v });
    S.v = d.v;
    if (d.jobs) { S.jobs = d.jobs; renderJobs(); }
    $("#stTotal").textContent = d.stats.total; $("#stEvents").textContent = d.stats.events; $("#stError").textContent = d.stats.error;
    const nq = $("#navQueue");
    nq.hidden = !d.busy; nq.textContent = d.busy;
    const running = S.jobs.filter((j) => j.status === "running").length;
    $("#queueInfo").textContent = d.busy ? `${running} กำลังวิเคราะห์ · ${d.busy - running} รอคิว · พร้อมกันสูงสุด ${d.workers} ไฟล์${d.paused ? " · หยุดคิวอยู่" : ""}`
      : (S.jobs.length ? `${S.jobs.length} รายการ` : "");
    const pb = $("#btnPause");
    pb.querySelector("span").textContent = d.paused ? "ทำต่อ" : "หยุดคิว";
    pb.querySelector("i").className = `ph-bold ${d.paused ? "ph-play" : "ph-pause"}`;
    pb.dataset.paused = d.paused ? "1" : "";
    if (lastBusy && !d.busy && S.view === "history") loadHistory();
    lastBusy = d.busy;
  } catch (_) { /* แอปกำลังปิด */ }
  pollBusy = false;
}
function startPolling() {
  clearTimeout(polling);
  const tick = async () => { await poll(); polling = setTimeout(tick, lastBusy ? 700 : 2000); };
  tick();
}

// ====================================================================== folders
async function loadFolders() {
  try { renderFolders(await call("folders")); } catch (e) { fail(e); }
}
function renderFolders(fs) {
  const profiles = S.settings.profiles;
  $("#foldersEmpty").hidden = fs.length > 0;
  const nf = $("#navFolders");
  const on = fs.filter((f) => f.enabled).length;
  nf.hidden = !on; nf.textContent = on;
  $("#folders").innerHTML = fs.map((f) => {
    const name = f.path.split(/[\\/]/).filter(Boolean).pop() || f.path;
    const state = !f.enabled ? `<span class="dot"></span> ปิด Auto check` : f.error ? `<span class="dot bad"></span> ${esc(f.error)}`
      : f.online ? `<span class="dot on"></span> กำลังเฝ้า` : `<span class="dot"></span> รอสแกน`;
    return `<div class="folder ${f.enabled ? "" : "off"}" data-id="${f.id}">
      <div class="folder-top"><div class="fi"><i class="ph-bold ph-folder-simple-star"></i></div>
        <div style="min-width:0;flex:1"><div class="fn">${esc(name)}</div><div class="fp">${esc(f.path)}</div></div>
        <label class="switch-row" title="เปิด / ปิด Auto check"><input type="checkbox" data-act="toggle" ${f.enabled ? "checked" : ""}><span class="switch"></span></label>
      </div>
      <div class="folder-stats"><span class="pill">${state}</span>
        ${f.files != null ? `<span class="pill">${f.files} ไฟล์</span>` : ""}
        ${f.waiting ? `<span class="pill warn">รอ copy เสร็จ ${f.waiting}</span>` : ""}
        ${f.last_scan ? `<span class="pill">สแกน ${fmtWhen(f.last_scan)}</span>` : ""}</div>
      <div class="folder-row">
        <select data-act="profile" title="Profile ที่ใช้วิเคราะห์ไฟล์ในโฟลเดอร์นี้">
          <option value="">ใช้ Profile หลัก (${esc((profiles.find((p) => p.id === S.settings.active) || {}).name || "")})</option>
          ${profiles.map((p) => `<option value="${esc(p.id)}" ${p.id === f.profile ? "selected" : ""}>${esc(p.name)}</option>`).join("")}
        </select>
        <div style="display:flex;gap:6px">
          <button class="btn sm ghost" data-act="scan"><i class="ph-bold ph-arrow-clockwise"></i>สแกนเลย</button>
          <button class="btn icon ghost" data-act="reveal" title="เปิดโฟลเดอร์"><i class="ph-bold ph-folder-open"></i></button>
          <button class="btn icon ghost danger" data-act="remove" title="เอาออก"><i class="ph-bold ph-trash"></i></button>
        </div>
      </div></div>`;
  }).join("");
}
$("#folders").addEventListener("change", async (e) => {
  const card = e.target.closest(".folder"); if (!card) return;
  const act = e.target.dataset.act;
  try {
    if (act === "toggle") renderFolders(await call("folder_update", { id: card.dataset.id, data: { enabled: e.target.checked } }));
    if (act === "profile") { renderFolders(await call("folder_update", { id: card.dataset.id, data: { profile: e.target.value } })); toast("บันทึกแล้ว"); }
  } catch (err) { fail(err); }
});
$("#folders").addEventListener("click", async (e) => {
  const b = e.target.closest("button[data-act]"); if (!b) return;
  const card = b.closest(".folder"), id = card.dataset.id;
  try {
    if (b.dataset.act === "scan") { const r = await call("folder_scan", { id }); renderFolders(r.folders); toast(r.added ? `พบไฟล์ใหม่ ${r.added} ไฟล์` : "ไม่มีไฟล์ใหม่"); poll(true); }
    if (b.dataset.act === "reveal") revealPath($(".fp", card).textContent);
    if (b.dataset.act === "remove" && await confirmBox("เอาโฟลเดอร์ออก?", "หยุด Auto check โฟลเดอร์นี้ (ไฟล์และประวัติการวิเคราะห์ยังอยู่)", "เอาออก", true))
      renderFolders(await call("folder_remove", { id }));
  } catch (err) { fail(err); }
});
setInterval(() => { if (S.view === "folders") loadFolders(); }, 5000);

// ====================================================================== history
let histTimer = null;
async function loadHistory() {
  try {
    const d = await call("reports", { q: S.histFilter.q, kind: S.histFilter.kind, limit: 500 });
    $("#historyInfo").textContent = `วิเคราะห์แล้ว ${d.stats.total} ไฟล์ · มีจุดที่พบ ${d.stats.events} · ไม่พบ ${d.stats.clean}` +
      (d.stats.error ? ` · ไม่สำเร็จ ${d.stats.error}` : "") + (d.total > d.reports.length ? ` · แสดง ${d.reports.length} จาก ${d.total}` : "");
    $("#historyEmpty").hidden = d.reports.length > 0;
    $("#historyTable").parentElement.hidden = !d.reports.length;
    $("#historyTable tbody").innerHTML = d.reports.map((r) => `<tr data-id="${r.id}">
      <td class="ck"><input type="checkbox" ${S.histSel.has(r.id) ? "checked" : ""}></td>
      <td><div class="fname" title="${esc(r.path)}">${esc(r.name)}</div><div class="fpath">${esc(r.path)}</div></td>
      <td class="mono">${fmtDur(r.duration)}</td>
      <td>${r.error ? `<span class="pill error">ไม่สำเร็จ</span> <span class="muted">${esc(r.error).slice(0, 60)}</span>`
        : (r.top || []).map((t) => esc(t)).join(", ") || '<span class="muted">ไม่พบ</span>'}</td>
      <td>${r.error || r.compat == null ? '<span class="muted">-</span>' : esc(compatText(r.compat))}</td>
      <td class="muted">${esc(r.profile_name || "")}</td>
      <td class="muted">${fmtWhen(r.checked_at)}</td></tr>`).join("");
    updateHistSel();
  } catch (e) { fail(e); }
}
function updateHistSel() {
  $("#btnHistDelete").hidden = !S.histSel.size;
  $("#btnHistDelete").innerHTML = `<i class="ph-bold ph-trash"></i>ลบที่เลือก (${S.histSel.size})`;
}
$("#hq").addEventListener("input", (e) => { S.histFilter.q = e.target.value; clearTimeout(histTimer); histTimer = setTimeout(loadHistory, 250); });
$("#hkind").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  $$("#hkind button").forEach((x) => x.classList.toggle("on", x === b));
  S.histFilter.kind = b.dataset.v; loadHistory();
});
$("#historyTable tbody").addEventListener("click", (e) => {
  const tr = e.target.closest("tr"); if (!tr) return;
  if (e.target.type === "checkbox") { e.target.checked ? S.histSel.add(tr.dataset.id) : S.histSel.delete(tr.dataset.id); updateHistSel(); return; }
  go(`report/${tr.dataset.id}`);
});
$("#hAll").addEventListener("change", (e) => {
  $$("#historyTable tbody tr").forEach((tr) => { e.target.checked ? S.histSel.add(tr.dataset.id) : S.histSel.delete(tr.dataset.id); $("input", tr).checked = e.target.checked; });
  updateHistSel();
});
$("#btnHistDelete").onclick = async () => {
  if (!await confirmBox("ลบประวัติ?", `ลบผลวิเคราะห์ ${S.histSel.size} รายการ (ไม่ลบไฟล์ต้นฉบับ)`, "ลบ", true)) return;
  try { await call("reports_delete", { ids: [...S.histSel] }); S.histSel.clear(); $("#hAll").checked = false; loadHistory(); poll(true); } catch (e) { fail(e); }
};

// ====================================================================== report
let player = null;
function stopPlayer() { if (player) { player.pause(); player = null; } }

async function openReport(id) {
  const box = $("#view-report");
  box.innerHTML = `<div class="empty"><i class="ph ph-circle-notch"></i><p>กำลังโหลด…</p></div>`;
  try { S.report = await call("report", { id }); } catch (e) { box.innerHTML = `<div class="empty"><p>${esc(e.message)}</p></div>`; return; }
  renderReport();
}

function renderReport() {
  const r = S.report, box = $("#view-report");
  const info = r.info || {}, v = info.video, aud = info.audio || [];
  const fps = v && v.fps;
  const kind = r.error ? "error" : v ? "video" : "audio";
  const heroIcon = { error: "ph-warning-circle", video: "ph-film-strip", audio: "ph-waveform" }[kind];
  const facts = [];
  if (info.duration) facts.push(`<span class="pill"><i class="ph ph-timer"></i>${tc(info.duration, fps)}</span>`);
  if (v) facts.push(`<span class="pill">${esc(v.codec)} · ${v.width}×${v.height} · ${v.fps ?? "?"} fps · ${esc(v.scan)}</span>`);
  if (aud.length) facts.push(`<span class="pill">${aud.length} audio · ${info.audio_channels_total} ch · ${esc([...new Set(aud.map((a) => `${a.codec} ${a.sample_rate / 1000}k`))].join(", "))}</span>`);
  if (r.size) facts.push(`<span class="pill">${fmtBytes(r.size)}</span>`);
  if (r.profile_name) facts.push(`<span class="pill"><i class="ph ph-sliders-horizontal"></i>${esc(r.profile_name)}</span>`);
  if (r.elapsed) facts.push(`<span class="pill"><i class="ph ph-lightning"></i>วิเคราะห์ ${fmtDur(r.elapsed)}</span>`);
  const window_ = r.window && (r.window.head || r.window.tail) ? `<span class="pill">ไม่นับต้น ${r.window.head}s / ท้าย ${r.window.tail}s</span>` : "";

  box.innerHTML = `
    <button class="back" onclick="history.length > 1 ? history.back() : go('history')"><i class="ph-bold ph-arrow-left"></i>กลับ</button>
    <div class="hero ${kind}">
      <div class="hero-ico"><i class="ph-bold ${heroIcon}"></i></div>
      <div style="min-width:0">
        <h2>${esc(r.name)}</h2>
        <div class="fpath">${esc(r.path)} ${r.source_ok ? "" : '<span class="pill error">ไม่พบไฟล์ต้นฉบับที่เดิม</span>'}</div>
        <div class="facts">${facts.join("")}${window_}<span class="pill"><i class="ph ph-clock"></i>${fmtWhen(r.checked_at)}</span></div>
      </div>
      <div class="hero-acts">
        <button class="btn primary sm" data-x="html"><i class="ph-bold ph-file-html"></i>Export รายงาน</button>
        <div style="display:flex;gap:6px">
          <button class="btn sm ghost" data-x="csv" title="จุดที่พบ (Excel)"><i class="ph-bold ph-file-csv"></i>CSV</button>
          <button class="btn sm ghost" data-x="json" title="ข้อมูลเต็ม"><i class="ph-bold ph-file-code"></i>JSON</button>
        </div>
        <button class="btn sm ghost" id="btnRecheck"><i class="ph-bold ph-arrow-clockwise"></i>วิเคราะห์อีกครั้ง</button>
        <button class="btn sm ghost" id="btnRevealSrc"><i class="ph-bold ph-folder-open"></i>เปิดโฟลเดอร์</button>
      </div>
    </div>
    ${r.error ? `<div class="card"><h3><i class="ph-bold ph-warning-circle"></i>วิเคราะห์ไม่สำเร็จ</h3><p>${esc(r.error)}</p></div>` : ""}
    <div class="grid2">
      <div class="card" id="cardPreview">
        <h3><i class="ph-bold ph-play-circle"></i>Preview<span class="grow"></span>
          <select id="chSel" hidden title="เลือกฟังทีละ channel"></select></h3>
        <div class="player-row ${(r.audio && r.audio.programs || []).length ? "" : "no-meter"}">
          <div class="player" id="player"></div>
          ${(r.audio && r.audio.programs || []).length ? `<div class="lmeter" id="lmeter" title="Loudness meter: ค่าที่วัดจากไฟล์ต้นฉบับ ตามตำแหน่งที่กำลังเล่น">
            <div class="lm-head"><span>Loudness</span><select id="lmProg" ${r.audio.programs.length > 1 ? "" : "hidden"}>${r.audio.programs.map((p) => `<option value="${p.id}">${esc(p.label)}</option>`).join("")}</select></div>
            <canvas id="lmCanvas"></canvas>
            <div class="lm-read"><div><span>M</span><b id="lmM">-</b></div><div><span>S</span><b id="lmS">-</b></div>
              <div><span>I</span><b id="lmI">-</b></div><div><span>TP สูงสุด</span><b id="lmTP">-</b></div></div>
            <div class="lm-note" id="lmNote"></div>
          </div>` : ""}
        </div>
        <div class="player-bar"><span class="tc" id="ptc">${tc(0, fps)}</span>
          <button class="btn sm ghost" id="prevF" title="จุดก่อนหน้า (J)"><i class="ph-bold ph-skip-back"></i></button>
          <button class="btn sm ghost" id="nextF" title="จุดถัดไป (K)"><i class="ph-bold ph-skip-forward"></i></button>
          <span class="muted" id="pnote"></span></div>
        <div class="timeline" id="tl" title="คลิกเพื่อกระโดดไปเวลานั้น"></div>
      </div>
      <div class="card"><h3><i class="ph-bold ph-list-bullets"></i>สรุปจุดที่พบ</h3><div id="summary"></div></div>
    </div>
    ${(r.audio && r.audio.programs || []).length ? `<div class="card"><h3><i class="ph-bold ph-speaker-high"></i>Loudness</h3><div id="audio"></div></div>` : ""}
    ${r.video ? `<div class="card"><h3><i class="ph-bold ph-monitor"></i>สัญญาณภาพ</h3><div id="video"></div></div>` : ""}
    <div class="card"><h3><i class="ph-bold ph-map-pin-line"></i>จุดที่พบ <span class="muted" id="fcount"></span><span class="grow"></span>
      <div class="chips" id="fcat"><button data-c="" class="on">ทั้งหมด</button><button data-c="video">ภาพ</button><button data-c="audio">เสียง</button><button data-c="file">ไฟล์</button></div></h3>
      <div id="findings"></div></div>
    <div class="card"><h3><i class="ph-bold ph-info"></i>ข้อมูลไฟล์</h3><div id="finfo"></div></div>
    ${(r.compat || []).length ? `<div class="card"><h3><i class="ph-bold ph-plugs-connected"></i>รองรับการนำไปใช้กับ</h3><div id="compat"></div></div>` : ""}`;

  $$("[data-x]", box).forEach((b) => (b.onclick = () => exportReport(b.dataset.x)));
  $("#btnRecheck").onclick = async () => { try { await call("report_recheck", { id: r.id, profile: $("#profileQuick").value }); toast("เพิ่มเข้าคิวแล้ว"); poll(true); } catch (e) { fail(e); } };
  $("#btnRevealSrc").onclick = () => revealPath(r.path);
  renderSummary(); renderAudio(); renderVideo(); renderFindings(""); renderInfo(); renderCompat();
  setupPlayer(); renderTimeline(); setupMeter(r);
  $("#fcat").onclick = (e) => { const b = e.target.closest("button"); if (!b) return; $$("#fcat button").forEach((x) => x.classList.toggle("on", x === b)); renderFindings(b.dataset.c); };
}

function renderSummary() {
  const r = S.report, el = $("#summary");
  if (!el) return;
  const sm = r.summary || [];
  if (!sm.length) {
    el.innerHTML = r.error ? `<p class="muted">-</p>` : `<div class="none-big"><i class="ph-bold ph-check-circle"></i>ไม่พบจุดที่ต้องดูในหัวข้อที่เปิดไว้</div>
      <p class="muted">วิเคราะห์แล้ว: ภาพ ${r.video ? "✓" : "–"} · เสียง ${(r.audio && r.audio.programs || []).length ? "✓" : "–"}</p>`;
    return;
  }
  el.innerHTML = `<div class="sumchips">${sm.map((s) => `<span class="sumchip" data-c="${s.check}">
      <span class="cat ${s.category}" style="font-size:.66rem;padding:1px 7px;border-radius:99px">${CAT[s.category]}</span>${esc(s.title)}
      <b>${s.count}${(r.counts || {})[s.check] > s.count ? "+" : ""}</b>${s.total ? `<span class="muted">${s.total >= 60 ? fmtDur(s.total) : num(s.total, 1) + "s"}</span>` : ""}</span>`).join("")}</div>
    <p class="muted" style="margin:14px 0 0;font-size:.82rem">คลิกหัวข้อเพื่อกรองรายการด้านล่าง</p>`;
  $$(".sumchip", el).forEach((c) => (c.onclick = () => {
    const on = !c.classList.contains("on");
    $$(".sumchip", el).forEach((x) => x.classList.remove("on"));
    c.classList.toggle("on", on);
    renderFindings("", on ? c.dataset.c : "");
    $("#findings").scrollIntoView({ behavior: "smooth", block: "start" });
  }));
}

function renderAudio() {
  const r = S.report, el = $("#audio");
  if (!el) return;
  const progs = r.audio.programs;
  el.innerHTML = progs.map((p) => {
    return `<div class="prog-head"><b>${esc(p.label)}</b>${p.silent ? '<span class="pill">ไม่มีเสียง</span>' : ""}
        ${p.phase_avg != null ? `<span class="pill">Phase เฉลี่ย ${num(p.phase_avg, 2)}</span>` : ""}
        ${p.sample_peak != null ? `<span class="pill">Sample peak ${num(p.sample_peak, 1)} dBFS</span>` : ""}</div>
      <div class="meters">
        <div class="meter"><span>Integrated</span><b>${num(p.integrated, 1)}</b><small>LUFS</small></div>
        <div class="meter"><span>Short-term สูงสุด</span><b>${num(p.short_term_max, 1)}</b><small>LUFS · ช่วง 3 วินาที</small></div>
        <div class="meter"><span>Momentary สูงสุด</span><b>${num(p.momentary_max, 1)}</b><small>LUFS · ช่วง 0.4 วินาที</small></div>
        <div class="meter"><span>True Peak</span><b>${num(p.true_peak, 1)}</b><small>dBTP</small></div>
        <div class="meter"><span>LRA</span><b>${num(p.lra, 1)}</b><small>LU</small></div>
      </div>
      <canvas class="chart" data-prog="${p.id}"></canvas>
      <div class="legend"><span><i style="background:var(--accent)"></i>Short-term</span><span><i style="background:var(--muted)"></i>Momentary</span>
        <span><i style="background:var(--audio)"></i>True Peak (dBTP)</span>${p.integrated != null ? `<span><i style="background:var(--text)"></i>Integrated ${num(p.integrated, 1)} LUFS</span>` : ""}</div>
      <div class="chans">${(p.channels_detail || []).map((c) => `<span class="pill">${esc(c.label)} · peak ${num(c.peak, 1)} · RMS ${num(c.rms, 1)} dBFS${Math.abs(c.dc_pct || 0) >= 0.1 ? ` · DC ${num(c.dc_pct, 2)}%` : ""}</span>`).join("")}</div>`;
  }).join("");
  $$("canvas[data-prog]", el).forEach((cv) => drawLoudness(cv, progs.find((p) => String(p.id) === cv.dataset.prog)));
}

function setupCanvas(cv) {
  const dpr = window.devicePixelRatio || 1, w = cv.clientWidth, h = cv.clientHeight;
  cv.width = w * dpr; cv.height = h * dpr;
  const g = cv.getContext("2d"); g.scale(dpr, dpr);
  return { g, w, h };
}
const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();

function drawLoudness(cv, p) {
  const tl = p && p.timeline;
  if (!tl || !tl.t || !tl.t.length) { cv.hidden = true; return; }
  const { g, w, h } = setupCanvas(cv);
  const dur = (S.report.info || {}).duration || tl.t[tl.t.length - 1] || 1;
  const L = 34, R = 6, T = 8, B = 18, lo = -60, hi = 0;
  const x = (t) => L + (t / dur) * (w - L - R), y = (v) => T + (1 - (Math.max(lo, Math.min(hi, v)) - lo) / (hi - lo)) * (h - T - B);
  g.font = `10px ${css("--mono")}`; g.fillStyle = css("--dim"); g.strokeStyle = css("--chart-grid"); g.lineWidth = 1;
  for (let v = lo; v <= hi; v += 10) { g.beginPath(); g.moveTo(L, y(v)); g.lineTo(w - R, y(v)); g.stroke(); g.fillText(String(v), 4, y(v) + 3); }
  const line = (vals, color, width, dash) => {
    g.beginPath(); g.strokeStyle = color; g.lineWidth = width; g.setLineDash(dash || []);
    vals.forEach((v, i) => { const X = x(tl.t[i]), Y = y(v); i ? g.lineTo(X, Y) : g.moveTo(X, Y); });
    g.stroke(); g.setLineDash([]);
  };
  line(tl.m, css("--muted") + "88", 1);
  line(tl.s, css("--accent"), 2);
  if (tl.tp) line(tl.tp, css("--audio") + "aa", 1);
  // ค่า Integrated ที่วัดได้ของแทร็กเสียงนี้ (เส้นอ้างอิง)
  if (p.integrated != null) { g.strokeStyle = css("--text") + "99"; g.setLineDash([4, 4]); g.beginPath(); g.moveTo(L, y(p.integrated)); g.lineTo(w - R, y(p.integrated)); g.stroke(); g.setLineDash([]); }
  g.fillStyle = css("--dim");
  const vfps = ((S.report.info || {}).video || {}).fps;
  for (let i = 0; i <= 4; i++) { const t = (dur * i) / 4; g.fillText(tc(t, vfps), Math.min(w - 80, x(t)), h - 4); }
  cv.onclick = (e) => { const rc = cv.getBoundingClientRect(); seek(((e.clientX - rc.left - L) / (w - L - R)) * dur); };
}

function renderVideo() {
  const r = S.report, el = $("#video");
  if (!el) return;
  const s = r.video.summary || {}, v = r.info.video || {};
  const fd = s.field_detect;
  const items = [
    ["จอดำรวม", fmtDur(s.black_total) + (s.black_total ? ` (${num(s.black_total, 2)} s)` : "")],
    ["ภาพค้างรวม", s.freeze_total ? `${num(s.freeze_total, 2)} s` : "0"],
    ["เฟรมกระตุก", s.stutter_events ?? 0],
    ["เฟรมหาย", s.dropped_frames ?? 0],
    ["เฟรมทั้งหมด", s.frames],
    ["Frame rate จริง", s.fps_measured ? `${s.fps_measured} fps` : "-"],
    ["Luma min / max", `${s.luma_min ?? "-"} / ${s.luma_max ?? "-"} (${s.bit_depth}-bit)`],
    ["ความสว่างเฉลี่ย", s.luma_avg_pct != null ? `${s.luma_avg_pct}%` : "-"],
    ["พิกเซลนอกช่วง 16–235 สูงสุด", s.brng_max_pct != null ? `${s.brng_max_pct}%` : "-"],
    ["Temporal outlier สูงสุด", s.tout_max_pct != null ? `${s.tout_max_pct}%` : "-"],
    ["Flash ถี่", s.flash_events ?? 0],
    ["Field order", `${v.scan || "-"}${fd ? ` · ตรวจจากภาพ ${fd.detected === "unknown" ? "ไม่ชัดเจน" : fd.detected}` : ""}`],
  ];
  if (s.cadence) items.push(["เฟรมซ้ำเป็นจังหวะ", `1 ใน ${s.cadence.period} เฟรม (${s.cadence.dup_rate_pct}%)`]);
  el.innerHTML = `<div class="stats">${items.map(([k, val]) => `<div class="stat"><span>${k}</span><b>${esc(val)}</b></div>`).join("")}</div>
    <canvas class="chart" id="vchart"></canvas>
    <div class="legend"><span><i style="background:var(--video)"></i>ความสว่างเฉลี่ย (%)</span><span><i style="background:var(--accent)"></i>การเคลื่อนไหว</span><span><i style="background:var(--file)"></i>พิกเซลนอกช่วง 16–235 (%)</span></div>`;
  drawVideo($("#vchart"), r.video.timeline);
}

function drawVideo(cv, tl) {
  if (!tl || !tl.t || !tl.t.length) { cv.hidden = true; return; }
  const { g, w, h } = setupCanvas(cv);
  const dur = S.report.info.duration || tl.t[tl.t.length - 1] || 1;
  const L = 34, R = 6, T = 8, B = 18;
  const x = (t) => L + (t / dur) * (w - L - R), y = (v) => T + (1 - Math.max(0, Math.min(100, v)) / 100) * (h - T - B);
  g.font = `10px ${css("--mono")}`; g.strokeStyle = css("--chart-grid"); g.fillStyle = css("--dim");
  for (let v = 0; v <= 100; v += 25) { g.beginPath(); g.moveTo(L, y(v)); g.lineTo(w - R, y(v)); g.stroke(); g.fillText(String(v), 6, y(v) + 3); }
  // พื้นที่ความสว่าง
  g.beginPath(); g.moveTo(x(tl.t[0]), y(0));
  tl.luma.forEach((v, i) => g.lineTo(x(tl.t[i]), y(v)));
  g.lineTo(x(tl.t[tl.t.length - 1]), y(0)); g.closePath();
  g.fillStyle = css("--video") + "44"; g.fill();
  g.beginPath(); g.strokeStyle = css("--video"); g.lineWidth = 1.5;
  tl.luma.forEach((v, i) => (i ? g.lineTo(x(tl.t[i]), y(v)) : g.moveTo(x(tl.t[i]), y(v)))); g.stroke();
  const mmax = Math.max(10, ...tl.motion);
  g.beginPath(); g.strokeStyle = css("--accent"); g.lineWidth = 1;
  tl.motion.forEach((v, i) => { const Y = y((v / mmax) * 100); i ? g.lineTo(x(tl.t[i]), Y) : g.moveTo(x(tl.t[i]), Y); }); g.stroke();
  g.fillStyle = css("--file");
  tl.brng.forEach((v, i) => { if (v > 0.05) { const Y = y(Math.min(100, v * 10)); g.fillRect(x(tl.t[i]), Y, 2, y(0) - Y); } });
  g.fillStyle = css("--dim");
  const vfps = ((S.report.info || {}).video || {}).fps;
  for (let i = 0; i <= 4; i++) { const t = (dur * i) / 4; g.fillText(tc(t, vfps), Math.min(w - 80, x(t)), h - 4); }
  cv.onclick = (e) => { const rc = cv.getBoundingClientRect(); seek(((e.clientX - rc.left - L) / (w - L - R)) * dur); };
}

let fFilter = { cat: "", check: "" };
function renderFindings(cat, check) {
  const r = S.report, el = $("#findings");
  if (cat !== undefined) fFilter.cat = cat;
  fFilter.check = check || "";
  const fps = r.info && r.info.video && r.info.video.fps;
  const hasVideo = !!(r.info && r.info.video) && r.source_ok;
  let list = r.findings || [];
  if (fFilter.cat) list = list.filter((f) => f.category === fFilter.cat);
  if (fFilter.check) list = list.filter((f) => f.check === fFilter.check);
  const total = Object.values(r.counts || {}).reduce((a, b) => a + b, 0);
  $("#fcount").textContent = `${list.length}${total > (r.findings || []).length ? ` (ทั้งหมด ${total})` : ""}`;
  if (!list.length) { el.innerHTML = `<div class="empty" style="padding:24px"><i class="ph ph-list-dashes"></i><p>ไม่มีรายการ</p></div>`; return; }
  el.innerHTML = `<div class="table-wrap" style="border:0"><table class="table ftable"><thead><tr>${hasVideo ? "<th>ภาพ</th>" : ""}<th>หัวข้อ</th><th>เริ่ม</th><th>ยาว</th><th>ตำแหน่ง</th><th>รายละเอียด</th><th></th></tr></thead><tbody>
    ${list.map((f, i) => {
      const timed = f.start != null;
      const thumb = hasVideo && timed ? `<img class="thumb" data-t="${(f.start + 0.04).toFixed(3)}" alt="">` : "";
      return `<tr data-i="${(r.findings || []).indexOf(f)}">
        ${hasVideo ? `<td>${thumb}</td>` : ""}
        <td><b>${esc(f.title)}</b><br><span class="cat ${f.category}">${CAT[f.category]}</span></td>
        <td class="mono">${timed ? tc(f.start, fps) : "ทั้งไฟล์"}</td>
        <td class="mono">${timed && f.end != null ? `${(f.end - f.start).toFixed(2)}s` : "-"}</td>
        <td>${esc(f.where || "")}</td>
        <td class="detail">${esc(f.detail)}</td>
        <td class="acts">${timed ? `<button class="btn icon ghost" data-a="play" title="ดูช่วงนี้"><i class="ph-bold ph-play"></i></button>
          <button class="btn icon ghost" data-a="clip" title="Export คลิป"><i class="ph-bold ph-scissors"></i></button>` : ""}</td></tr>`;
    }).join("")}</tbody></table></div>`;
  loadThumbs(el, r.id);
  el.querySelector("tbody").onclick = async (e) => {
    const tr = e.target.closest("tr"); if (!tr) return;
    const f = r.findings[Number(tr.dataset.i)];
    const b = e.target.closest("[data-a]");
    if (b && b.dataset.a === "clip") return exportClip(f);
    if (f.start != null) { seek(f.start); $("#cardPreview").scrollIntoView({ behavior: "smooth", block: "center" }); }
    $$("tr", el).forEach((x) => x.classList.toggle("active", x === tr));
  };
}

// ภาพนิ่งของแต่ละจุด: สร้างเมื่อเลื่อนมาเห็น (ไฟล์ jpg ในเครื่อง -> file://)
let thumbObs = null;
function loadThumbs(el, rid) {
  if (thumbObs) thumbObs.disconnect();
  thumbObs = new IntersectionObserver((ents) => {
    for (const en of ents) {
      if (!en.isIntersecting) continue;
      const img = en.target; thumbObs.unobserve(img);
      call("thumb", { id: rid, t: Number(img.dataset.t) }).then((u) => { if (u) img.src = u; }).catch(() => {});
    }
  }, { rootMargin: "200px" });
  $$("img.thumb[data-t]", el).forEach((i) => thumbObs.observe(i));
}

// ---- รองรับการนำไปใช้กับระบบไหน (เทียบค่าที่วัดได้กับค่ามาตรฐานของแต่ละระบบ)
function renderCompat() {
  const el = $("#compat"); if (!el) return;
  const list = S.report.compat || [];
  el.innerHTML = `<div class="compat-list">${list.map((c) => `<div class="compat-item ${c.status}">
      <div class="ci-head"><span class="ci-st"><i class="ph-bold ${c.status === "ok" ? "ph-check-circle" : c.status === "no" ? "ph-x-circle" : "ph-minus-circle"}"></i>${COMPAT[c.status] || c.status}</span>
        <b>${esc(c.name)}</b><span class="muted">${esc(c.use)}</span></div>
      ${c.rows.length ? `<dl class="ci-rows">${c.rows.map((x) => `<dt>${esc(x.label)}</dt><dd class="${x.ok ? "" : "off"}">${esc(x.got)} <small>มาตรฐาน ${esc(x.need)}</small></dd>`).join("")}</dl>`
        : `<p class="muted">${esc(c.note)}</p>`}</div>`).join("")}</div>
    <p class="muted" style="margin:12px 0 0;font-size:.8rem">เทียบค่าที่วัดได้กับค่ามาตรฐานของแต่ละระบบ เพื่อดูว่านำไฟล์ไปใช้กับระบบไหนได้บ้าง</p>`;
}

function renderInfo() {
  const r = S.report, el = $("#finfo"), i = r.info || {}, v = i.video;
  const rows = [["Container", `${i.container || "-"} (${i.container_long || ""})`], ["ความยาว", `${tc(i.duration, v && v.fps)} (${num(i.duration, 3)} s)`],
    ["ขนาด", fmtBytes(r.size)], ["Bit rate", i.bit_rate ? `${(i.bit_rate / 1e6).toFixed(1)} Mb/s` : "-"], ["Timecode เริ่ม", i.timecode || "-"]];
  if (v) rows.push(["Video", `${v.codec} ${v.profile || ""} · ${v.width}×${v.height} · DAR ${v.dar || "-"} · ${v.fps} fps`],
    ["Scan / Field order", `${v.scan} (${v.field_order || "-"})`], ["Pixel format", `${v.pix_fmt} · ${v.chroma} · ${v.bit_depth}-bit`],
    ["Color", [v.color_range, v.color_space, v.color_primaries, v.color_transfer].filter(Boolean).join(" · ") || "-"]);
  (i.audio || []).forEach((a) => rows.push([`Audio A${a.order + 1}`, `${a.codec} · ${a.sample_rate} Hz · ${a.channels} ch${a.layout ? ` (${a.layout})` : ""}${a.bit_depth ? ` · ${a.bit_depth}-bit` : ""}${a.language ? ` · ${a.language}` : ""}${a.duration ? ` · ${num(a.duration, 2)} s` : ""}`]));
  rows.push(["แทร็กเสียงที่วัด", ((r.audio || {}).programs || []).map((p) => p.label).join(" · ") || "-"]);
  el.innerHTML = `<dl class="kv">${rows.map(([k, val]) => `<dt>${esc(k)}</dt><dd>${esc(val)}</dd>`).join("")}</dl>`;
}

// ---- timeline (แถบรวมทุกจุดที่พบ · สีตามหมวด)
function renderTimeline() {
  const r = S.report, el = $("#tl");
  const dur = (r.info || {}).duration;
  if (!el) return;
  if (!dur) { el.hidden = true; return; }
  const lanes = { video: "v", audio: "a", file: "f" };
  el.innerHTML = `<span class="lbl" style="top:6px">ภาพ</span><span class="lbl" style="top:22px">เสียง</span><span class="lbl" style="top:38px">ไฟล์</span>
    ${Object.values(lanes).map((l) => `<div class="lane ${l}"></div>`).join("")}<div class="head-line" id="tlHead"></div>`;
  for (const f of r.findings || []) {
    if (f.start == null) continue;
    const m = document.createElement("div");
    m.className = `mk ${f.category}`;
    m.style.left = `${(f.start / dur) * 100}%`;
    m.style.width = `${Math.max(0.15, (((f.end ?? f.start) - f.start) / dur) * 100)}%`;
    m.title = `${f.title} · ${tc(f.start)}`;
    $(`.lane.${lanes[f.category]}`, el).appendChild(m);
  }
  el.onclick = (e) => { const rc = el.getBoundingClientRect(); seek(((e.clientX - rc.left) / rc.width) * dur); };
}

// ---- player
let pendingSeek = null;
async function setupPlayer() {
  const r = S.report, box = $("#player");
  if (!box) return;
  const fps = r.info && r.info.video && r.info.video.fps;
  if (!r.source_ok) { box.innerHTML = `<div class="ph-msg"><i class="ph ph-file-x" style="font-size:2rem"></i>ไม่พบไฟล์ต้นฉบับที่เดิม จึงเปิด Preview ไม่ได้</div>`; return; }
  const show = (st) => {
    if (st.state === "done") {
      box.innerHTML = `<video id="vid" controls preload="metadata" src="${st.url}"></video>`;
      player = $("#vid");
      player.ontimeupdate = () => {
        $("#ptc").textContent = tc(player.currentTime, fps);
        const hd = $("#tlHead"); if (hd && r.info.duration) hd.style.left = `${(player.currentTime / r.info.duration) * 100}%`;
      };
      player.onloadedmetadata = () => { if (pendingSeek != null) { player.currentTime = pendingSeek; pendingSeek = null; } };
      loadChannels();
      return true;
    }
    if (st.state === "running" || st.state === "queued") {
      box.innerHTML = `<div class="ph-msg"><i class="ph ph-circle-notch" style="font-size:2rem"></i>กำลังเตรียม Preview… ${Math.round((st.progress || 0) * 100)}%</div>`;
      return false;
    }
    box.innerHTML = `<div class="ph-msg"><i class="ph ph-film-slate" style="font-size:2.2rem"></i>
      ${st.error ? `<span>${esc(st.error)}</span>` : "<span>สร้าง Preview เพื่อดูภาพ / ฟังเสียง และกระโดดไปยังจุดที่พบ</span>"}
      <button class="btn primary sm" id="mkPrev"><i class="ph-bold ph-play"></i>สร้าง Preview</button></div>`;
    $("#mkPrev").onclick = async () => { show(await call("preview", { id: r.id, start: true })); waitPreview(); };
    return true;
  };
  const waitPreview = async () => {
    while (S.report === r && S.view === "report") {
      await sleep(800);
      const st = await call("preview", { id: r.id }).catch(() => null);
      if (!st || show(st)) return;
    }
  };
  const st = await call("preview", { id: r.id }).catch(() => ({ state: "error", error: "โหลดสถานะไม่ได้" }));
  if (!show(st)) waitPreview();
  const timed = (r.findings || []).filter((f) => f.start != null).map((f) => f.start).sort((a, b) => a - b);
  $("#nextF").onclick = () => { const now = player ? player.currentTime : -1; const t = timed.find((x) => x > now + 0.05); if (t != null) seek(t); };
  $("#prevF").onclick = () => { const now = player ? player.currentTime : 0; const t = [...timed].reverse().find((x) => x < now - 0.3); if (t != null) seek(t); };
  $("#pnote").textContent = timed.length ? `${timed.length} จุด` : "";
}
async function loadChannels() {
  const r = S.report, sel = $("#chSel");
  try {
    const chans = await call("channels", { id: r.id });
    if (chans.length < 2) return;
    sel.innerHTML = `<option value="0">เสียง: Ch1 ซ้าย / Ch2 ขวา</option>` + chans.map((c) => `<option value="${c.ch}">ฟังเฉพาะ ${esc(c.label)}</option>`).join("");
    sel.hidden = false;
    sel.onchange = async () => {
      const t = player ? player.currentTime : 0, playing = player && !player.paused;
      let url;
      if (sel.value === "0") url = (await call("preview", { id: r.id })).url;
      else { toast("กำลังเตรียมเสียง channel นี้…"); try { url = await call("preview_channel", { id: r.id, ch: Number(sel.value) }); } catch (e) { return fail(e); } }
      pendingSeek = t; player.src = url; if (playing) player.play();
    };
  } catch (_) { /* ไม่เป็นไร */ }
}
function seek(t) {
  t = Math.max(0, t);
  meterT = t;
  if (player) { if (player.readyState >= 1) player.currentTime = t; else pendingSeek = t; player.play().catch(() => {}); }
  else { pendingSeek = t; const b = $("#mkPrev"); if (b) b.click(); else toast(`เวลา ${tc(t)}`); }
}

// ---- Loudness meter ระหว่างเล่น Preview
// ค่ามาจากการวัดไฟล์ต้นฉบับทุก 100 ms (ebur128 + astats) ตามเวลาที่กำลังเล่น — ไม่ได้วัดจากเสียงของ Preview
// แถบ channel = Sample peak (dBFS) · แถบ M / S = Momentary / Short-term (LUFS) · ตัวเลข I = Integrated สะสมถึงตอนนี้
let meterT = 0, meterRaf = 0;
const LM_LO = -60;
function meterFromTimeline(p) {
  // รายงานรุ่นเก่า (ไม่มีไฟล์ meter): ใช้ข้อมูลกราฟที่ละเอียดน้อยกว่า
  const tl = p.timeline || {};
  if (!tl.t || !tl.t.length) return null;
  const step = tl.step || 0.1, n = Math.ceil((tl.t[tl.t.length - 1] + step) / step);
  const fill = (vals) => { const a = new Array(n).fill(-700); tl.t.forEach((t, i) => { const k = Math.floor(t / step + 1e-6); if (k < n) a[k] = Math.round(vals[i] * 10); }); return a; };
  return { step, n, m: fill(tl.m), s: fill(tl.s), tp: fill(tl.tp || tl.m.map(() => -70)), i: new Array(n).fill(p.integrated == null ? -700 : Math.round(p.integrated * 10)),
    peak: [], coarse: true };
}
async function setupMeter(r) {
  cancelAnimationFrame(meterRaf); meterT = 0;
  const box = $("#lmeter"); if (!box) return;
  let data = null;
  try { data = await call("meter", { id: r.id }); } catch (_) { /* ใช้กราฟแทน */ }
  if (S.report !== r) return;
  const progs = r.audio.programs, sel = $("#lmProg"), cv = $("#lmCanvas");
  const tracks = {};
  for (const p of progs) {
    const m = (data && data[String(p.id)]) || meterFromTimeline(p);
    if (!m) continue;
    let mx = -700; m.tpMax = m.tp.map((v) => (mx = Math.max(mx, v)));     // True Peak สูงสุดถึงตอนนี้
    m.labels = (p.channel_labels || []).map((l) => l.replace(/^A\d+ /, ""));
    tracks[p.id] = m;
  }
  const disp = {}, hold = {};
  let last = performance.now(), dims = "";
  const fmt = (v) => (v == null || v <= -699 ? "-∞" : (v / 10).toFixed(1));
  const frame = (now) => {
    if (S.report !== r || S.view !== "report" || !document.body.contains(cv)) return;
    meterRaf = requestAnimationFrame(frame);
    const dt = Math.min(0.2, (now - last) / 1000); last = now;
    const m = tracks[sel.value];
    if (!m) { $("#lmNote").textContent = "ไม่มีข้อมูลเสียง"; return; }
    const t = player ? player.currentTime : meterT;
    const k = Math.max(0, Math.min(m.n - 1, Math.floor(t / m.step + 1e-6)));
    const playing = player && !player.paused;
    // แถบที่จะวาด: channel peak + M + S
    const bars = [...m.peak.map((a, c) => ({ key: `c${c}`, label: m.labels[c] || `Ch${c + 1}`, v: a[k] / 10, kind: "ch" })),
      { key: "M", label: "M", v: m.m[k] / 10, kind: "lu" }, { key: "S", label: "S", v: m.s[k] / 10, kind: "lu" }];
    for (const b of bars) {
      // ปล่อยแถบลงช้าๆ (20 dB/s) และค้างค่าสูงสุดไว้ 1.5 วินาที แบบมิเตอร์ทั่วไป — หยุดเล่น = แสดงค่า ณ ตำแหน่งนั้นตรงๆ
      const d = disp[b.key] ?? LM_LO;
      disp[b.key] = playing ? Math.max(b.v, d - 20 * dt) : b.v;
      const h = hold[b.key];
      if (!h || b.v >= h.v || !playing || now - h.at > 1500) hold[b.key] = { v: b.v, at: now };
    }
    $("#lmM").textContent = fmt(m.m[k]); $("#lmS").textContent = fmt(m.s[k]);
    $("#lmI").textContent = fmt(m.i[k]); $("#lmTP").textContent = fmt(m.tpMax[k]);
    $("#lmNote").textContent = m.coarse ? "ผลวิเคราะห์รุ่นเก่า: ค่าละเอียดน้อย · วิเคราะห์อีกครั้งเพื่อดูแบบละเอียด" : "";
    // วาด
    const w = cv.clientWidth, hgt = cv.clientHeight, dpr = window.devicePixelRatio || 1;
    if (dims !== `${w}x${hgt}x${dpr}`) { cv.width = w * dpr; cv.height = hgt * dpr; dims = `${w}x${hgt}x${dpr}`; }
    const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, hgt);
    const T = 4, B = 16, Lp = 24, H = hgt - T - B;
    const y = (v) => T + (1 - (Math.max(LM_LO, Math.min(0, v)) - LM_LO) / -LM_LO) * H;
    g.font = `9px ${css("--mono")}`; g.fillStyle = css("--dim"); g.strokeStyle = css("--chart-grid"); g.lineWidth = 1;
    for (const v of [0, -6, -12, -18, -24, -30, -40, -50, -60]) { g.fillText(String(v), 0, y(v) + 3); g.beginPath(); g.moveTo(Lp - 3, y(v)); g.lineTo(w, y(v)); g.stroke(); }
    const nCh = m.peak.length, gap = 3, groupGap = nCh ? 8 : 0;
    const bw = Math.max(4, Math.min(18, (w - Lp - groupGap - gap * (bars.length - 1)) / bars.length));
    let x = Lp;
    const grad = g.createLinearGradient(0, y(0), 0, y(LM_LO));
    grad.addColorStop(0, css("--fail")); grad.addColorStop(0.05, css("--warn")); grad.addColorStop(0.15, css("--accent")); grad.addColorStop(1, css("--accent"));
    bars.forEach((b, i) => {
      if (i === nCh && nCh) x += groupGap;
      g.fillStyle = css("--card2"); g.fillRect(x, T, bw, H);
      const v = disp[b.key];
      g.fillStyle = b.kind === "ch" ? grad : css("--audio");
      if (v > LM_LO) g.fillRect(x, y(v), bw, y(LM_LO) - y(v));
      const h = hold[b.key];
      if (h && h.v > LM_LO) { g.fillStyle = css("--text"); g.fillRect(x, y(h.v) - 1, bw, 2); }
      g.fillStyle = css("--muted"); g.textAlign = "center";
      g.fillText(b.label.length > 4 ? b.label.slice(0, 4) : b.label, x + bw / 2, hgt - 4); g.textAlign = "left";
      x += bw + gap;
    });
  };
  if (Object.keys(tracks).length) meterRaf = requestAnimationFrame(frame);
  else $("#lmNote").textContent = "ไม่มีข้อมูลเสียง";
}

async function exportReport(fmt) {
  try { const p = await call("report_export", { id: S.report.id, fmt }); if (p) toast(`บันทึกแล้ว: ${p}`); } catch (e) { fail(e); }
}
async function exportClip(f) {
  toast("กำลัง Export คลิป…");
  try { toast(`Export แล้ว: ${await call("clip", { id: S.report.id, start: f.start, end: f.end, label: f.check })}`); } catch (e) { fail(e); }
}
window.addEventListener("resize", () => { if (S.view === "report" && S.report) { renderAudio(); renderVideo(); } });

// ====================================================================== settings
const showAdv = () => $("#showAdvanced").checked;
$("#showAdvanced").checked = localStorage.getItem("qc.adv") === "1";
$("#showAdvanced").onchange = () => { localStorage.setItem("qc.adv", showAdv() ? "1" : ""); $("#spanel").classList.toggle("show-adv", showAdv()); };

function renderSettings() {
  const s = S.settings, sch = s.schema;
  const prof = s.profiles.find((p) => p.id === s.active);
  const changed = new Set(prof ? prof.changed : []);
  const groupChanged = (gid) => sch.profile.some((p) => p.group === gid && changed.has(p.key));
  if (S.sgroup.startsWith("p:") && !sch.profile_groups.some((g) => `p:${g.id}` === S.sgroup)) S.sgroup = "p:general";
  $("#snav").innerHTML = `<h4>การวิเคราะห์ (Profile)</h4>` +
    sch.profile_groups.map((g) => `<a data-g="p:${g.id}" class="${S.sgroup === `p:${g.id}` ? "on" : ""}"><i class="ph-bold ph-${g.icon}"></i>${esc(g.label)}${groupChanged(g.id) ? "<em title='ต่างจากค่าเริ่มต้น'></em>" : ""}</a>`).join("") +
    `<h4>โปรแกรม</h4>` +
    sch.app_groups.map((g) => `<a data-g="a:${g.id}" class="${S.sgroup === `a:${g.id}` ? "on" : ""}"><i class="ph-bold ph-${g.icon}"></i>${esc(g.label)}</a>`).join("") +
    `<a data-g="about" class="${S.sgroup === "about" ? "on" : ""}"><i class="ph-bold ph-info"></i>เกี่ยวกับ</a>`;
  $$("#snav a").forEach((a) => (a.onclick = () => { S.sgroup = a.dataset.g; renderSettings(); }));
  const panel = $("#spanel");
  panel.classList.toggle("show-adv", showAdv());
  const [kind, gid] = S.sgroup.split(":");
  if (S.sgroup === "about") return renderAbout(panel);
  if (kind === "p") {
    const g = sch.profile_groups.find((x) => x.id === gid);
    panel.innerHTML = profileBar(s) + groupCard(g, sch.profile.filter((p) => p.group === gid), s.values, "profile", changed);
  } else {
    const g = sch.app_groups.find((x) => x.id === gid);
    panel.innerHTML = groupCard(g, sch.app.filter((p) => p.group === gid), s.app, "app", new Set()) +
      `<div><button class="btn sm ghost" id="resetApp"><i class="ph-bold ph-arrow-counter-clockwise"></i>คืนค่าเริ่มต้นของโปรแกรมทั้งหมด</button></div>`;
    $("#resetApp").onclick = async () => {
      if (!await confirmBox("คืนค่าเริ่มต้น?", "ค่าของโปรแกรม (Auto check, การวิเคราะห์, Export, แจ้งเตือน, หน้าตา) กลับเป็นค่าเริ่มต้น · Profile ไม่เปลี่ยน", "คืนค่า", true)) return;
      try { setSettings(await call("settings_app_reset")); renderSettings(); toast("คืนค่าแล้ว"); } catch (e) { fail(e); }
    };
  }
  bindSettings(panel);
}
function profileBar(s) {
  const prof = s.profiles.find((p) => p.id === s.active) || {};
  return `<div class="profile-bar">
    <i class="ph-bold ph-sliders-horizontal" style="font-size:1.3rem;color:var(--accent)"></i>
    <select id="profSel">${s.profiles.map((p) => `<option value="${esc(p.id)}" ${p.id === s.active ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select>
    <span class="note">${prof.changed && prof.changed.length ? `ปรับจากค่าเริ่มต้นแล้ว ${prof.changed.length} ค่า` : "ค่าเริ่มต้น"}</span>
    <button class="btn sm" data-p="new"><i class="ph-bold ph-plus"></i>ใหม่</button>
    <button class="btn sm ghost" data-p="dup" title="ทำสำเนา"><i class="ph-bold ph-copy"></i></button>
    <button class="btn sm ghost" data-p="rename" title="เปลี่ยนชื่อ"><i class="ph-bold ph-pencil-simple"></i></button>
    <button class="btn sm ghost" data-p="reset" title="คืนค่าเริ่มต้น"><i class="ph-bold ph-arrow-counter-clockwise"></i></button>
    <button class="btn sm ghost" data-p="import" title="Import"><i class="ph-bold ph-download-simple"></i></button>
    <button class="btn sm ghost" data-p="export" title="Export"><i class="ph-bold ph-export"></i></button>
    <button class="btn sm ghost danger" data-p="delete" title="ลบ"><i class="ph-bold ph-trash"></i></button>
  </div>`;
}
function groupCard(g, params, values, scope, changed) {
  if (!g) return "";
  // สวิตช์หัวข้อตรวจจับ (check) เป็นหัวบล็อก + ค่าที่ตามมาจนถึงหัวข้อถัดไป
  let html = "", block = null;
  const close = () => { if (block) { html += `</div>`; block = null; } };
  for (const p of params) {
    if (p.kind === "check") { close(); block = p; html += `<div class="check-block ${values[p.key] ? "" : "off"}" data-check="${p.key}">`; }
    html += paramRow(p, values[p.key], scope, changed.has(p.key));
  }
  close();
  return `<section class="sgroup"><header><i class="ph-bold ph-${g.icon}"></i><div><h3>${esc(g.label)}</h3><p>${esc(g.desc)}</p></div></header>${html}</section>`;
}
function paramRow(p, v, scope, isChanged) {
  let ctl = "";
  if (p.kind === "bool" || p.kind === "check") ctl = `<label class="switch-row"><input type="checkbox" ${v ? "checked" : ""}><span class="switch"></span></label>`;
  else if (p.kind === "select") ctl = `<select>${p.options.map((o) => `<option value="${esc(o.value)}" ${String(v) === String(o.value) ? "selected" : ""}>${esc(o.label)}</option>`).join("")}</select>`;
  else if (p.kind === "number" || p.kind === "int") ctl = `<input type="number" value="${v}" ${p.min != null ? `min="${p.min}"` : ""} ${p.max != null ? `max="${p.max}"` : ""} step="${p.step || (p.kind === "int" ? 1 : "any")}"><span class="unit">${esc(p.unit)}</span>`;
  else if (p.kind === "path") ctl = `<input value="${esc(v)}" placeholder="${esc(p.key === "clip_dir" ? S.settings.default_clip_dir : "")}"><button class="btn sm ghost" data-pick title="เลือกโฟลเดอร์"><i class="ph-bold ph-folder-open"></i></button>`;
  else ctl = `<input value="${esc(v)}" spellcheck="false">${p.unit ? `<span class="unit">${esc(p.unit)}</span>` : ""}`;
  const help = p.help + (p.kind === "number" || p.kind === "int" ? `${p.help ? " · " : ""}ค่าเริ่มต้น ${p.default}${p.unit ? " " + p.unit : ""}` : "");
  return `<div class="prow ${p.kind === "check" ? "lvl" : ""} ${p.advanced ? "adv" : ""} ${isChanged ? "changed" : ""}" data-key="${p.key}" data-scope="${scope}" data-kind="${p.kind}">
    <div class="pl"><b>${esc(p.label)}</b>${help ? `<small>${esc(help)}</small>` : ""}</div>
    <div class="pc">${ctl}${scope === "profile" ? `<button class="reset" title="คืนค่าเริ่มต้น"><i class="ph-bold ph-arrow-counter-clockwise"></i></button>` : ""}</div></div>`;
}
let saveTimer = null;
const pending = { profile: {}, app: {} };
function queueSave(scope, key, value) {
  pending[scope][key] = value;
  clearTimeout(saveTimer);
  saveTimer = setTimeout(flushSave, 350);
}
async function flushSave() {
  for (const scope of ["profile", "app"]) {
    const values = pending[scope];
    if (!Object.keys(values).length) continue;
    pending[scope] = {};
    try {
      const d = await call(`settings_${scope}`, { values });
      const errs = Object.entries(d.errors || {});
      setSettings(d.settings);
      if (errs.length) toast(errs.map(([k, m]) => `${k}: ${m}`).join(" · "), "err"); else toast("บันทึกแล้ว");
      if (S.view === "settings") refreshRows();
    } catch (e) { fail(e); }
  }
}
function refreshRows() {
  // อัปเดตจุด "เปลี่ยนแล้ว" / ค่าที่ถูก clamp โดยไม่วาดใหม่ทั้งหน้า (ไม่เสีย focus)
  const s = S.settings, prof = s.profiles.find((p) => p.id === s.active), changed = new Set(prof ? prof.changed : []);
  $$("#spanel .prow").forEach((row) => {
    const key = row.dataset.key, scope = row.dataset.scope, v = scope === "profile" ? s.values[key] : s.app[key];
    if (scope === "profile") row.classList.toggle("changed", changed.has(key));
    const inp = $("input[type=number]", row);
    if (inp && document.activeElement !== inp) inp.value = v;
    if (row.dataset.kind === "check" || row.dataset.kind === "bool") {
      const cb = $("input[type=checkbox]", row);
      if (cb) cb.checked = !!v;
      if (row.dataset.kind === "check" && row.closest(".check-block")) row.closest(".check-block").classList.toggle("off", !v);
    }
  });
  const note = $(".profile-bar .note");
  if (note && prof) note.textContent = prof.changed.length ? `ปรับจากค่าเริ่มต้นแล้ว ${prof.changed.length} ค่า` : "ค่าเริ่มต้น";
}
function bindSettings(panel) {
  panel.onclick = async (e) => {
    const row = e.target.closest(".prow");
    if (e.target.closest(".reset") && row) { await resetField(row.dataset.key); return; }
    if (e.target.closest("[data-pick]") && row) {
      const p = await call("pick_folder", { initial: $("input", row).value }); if (p) { $("input", row).value = p; queueSave(row.dataset.scope, row.dataset.key, p); }
      return;
    }
    const pb = e.target.closest("[data-p]");
    if (pb) profileAction(pb.dataset.p);
  };
  panel.onchange = (e) => {
    const row = e.target.closest(".prow");
    if (row) {
      const kind = row.dataset.kind;
      const v = kind === "bool" || kind === "check" ? e.target.checked : e.target.value;
      if ((kind === "number" || kind === "int") && e.target.value === "") return;
      if (kind === "check" && row.closest(".check-block")) row.closest(".check-block").classList.toggle("off", !v);
      queueSave(row.dataset.scope, row.dataset.key, v);
      return;
    }
    if (e.target.id === "profSel") switchProfile(e.target.value);
  };
}
async function resetField(key) {
  // คืนค่าช่องเดียวเป็นค่าเริ่มต้น
  const p = S.settings.schema.profile.find((x) => x.key === key);
  queueSave("profile", key, p.default);
  setTimeout(() => renderSettings(), 450);
}
async function switchProfile(id) {
  try { setSettings(await call("profile_activate", { id })); renderSettings(); toast(`ใช้ Profile: ${S.settings.profiles.find((p) => p.id === id).name}`); } catch (e) { fail(e); }
}
async function profileAction(act) {
  const s = S.settings, prof = s.profiles.find((p) => p.id === s.active);
  try {
    if (act === "new") {
      const name = await promptBox("Profile ใหม่ (เริ่มจากค่าเริ่มต้น)", "ชื่อ", "");
      if (!name) return;
      setSettings(await call("profile_create", { name }));
    } else if (act === "dup") {
      const name = await promptBox("ทำสำเนา Profile", "ชื่อ Profile ใหม่", `${prof.name} (สำเนา)`);
      if (!name) return;
      setSettings(await call("profile_create", { name, copy_from: prof.id }));
    } else if (act === "rename") {
      const name = await promptBox("เปลี่ยนชื่อ Profile", "ชื่อ", prof.name);
      if (!name) return;
      setSettings(await call("profile_rename", { id: prof.id, name }));
    } else if (act === "reset") {
      if (!await confirmBox("คืนค่าเริ่มต้น?", `ทุกค่าใน “${esc(prof.name)}” กลับเป็นค่าเริ่มต้น`, "คืนค่า", true)) return;
      setSettings(await call("profile_reset", { id: prof.id }));
    } else if (act === "delete") {
      if (!await confirmBox("ลบ Profile?", `ลบ “${esc(prof.name)}” (โฟลเดอร์ที่ใช้ Profile นี้จะกลับไปใช้ Profile หลัก)`, "ลบ", true)) return;
      setSettings(await call("profile_delete", { id: prof.id }));
    } else if (act === "export") {
      const p = await call("profile_export", { id: prof.id });
      if (p) toast(`Export แล้ว: ${p}`);
    } else if (act === "import") {
      const st = await call("profile_import");
      if (!st) return;
      setSettings(st);
      toast("Import แล้ว");
    }
    renderSettings();
  } catch (e) { fail(e); }
}
function renderAbout(panel) {
  const i = S.info;
  panel.innerHTML = `<section class="sgroup"><header><i class="ph-bold ph-info"></i><div><h3>Lumaloud ${esc(i.version)}</h3><p>Desktop app วิเคราะห์ไฟล์ภาพและเสียง</p></div></header>
    <dl class="kv" style="padding:6px 0 14px"><dt>โฟลเดอร์ข้อมูล</dt><dd class="mono">${esc(i.data)}</dd><dt>ffmpeg</dt><dd class="mono">${esc(i.ffmpeg)}</dd>
    <dt>วิธีวัด</dt><dd>ITU-R BS.1770-4 / EBU R128 (Loudness, True Peak 4× oversampling) · EBU Tech 3341/3342 (Momentary / Short-term / LRA) · ITU-R BT.1702 (Flash)</dd>
    <dt>ระบบที่เทียบความเข้ากันได้</dt><dd>EBU R128 · EBU R128 s1 · ATSC A/85 · ARIB TR-B32 · Streaming -14 · Podcast -16 · Broadcast Safe</dd>
    <dt>ฟอนต์</dt><dd>Anuphan · Unbounded · JetBrains Mono (SIL Open Font License)</dd></dl>
    <div style="padding-bottom:12px"><button class="btn sm ghost" id="openData"><i class="ph-bold ph-folder-open"></i>เปิดโฟลเดอร์ข้อมูล</button></div></section>`;
  $("#openData").onclick = () => revealPath(i.data);
}

// ====================================================================== close / boot
window.qcCloseRequest = async (busy) => {
  const ok = await confirmBox("ปิดโปรแกรม?", `ยังวิเคราะห์อยู่ ${busy} ไฟล์ — ปิดตอนนี้ได้ ไฟล์ที่ค้างจะวิเคราะห์ต่อเมื่อเปิดโปรแกรมครั้งหน้า`, "ปิดโปรแกรม", true);
  if (ok) call("quit");
};

$("#btnPickFiles").onclick = pickFiles;
$("#btnAddFolder").onclick = addFolder;
$("#btnAddFolder2").onclick = addFolder;
$("#btnClear").onclick = async () => { await call("queue_clear"); poll(true); };
$("#btnCancelAll").onclick = async () => { if (await confirmBox("ยกเลิกทั้งหมด?", "หยุดทุกไฟล์ที่รอคิว / กำลังวิเคราะห์", "ยกเลิกทั้งหมด", true)) { await call("queue_cancel_all"); poll(true); } };
$("#btnPause").onclick = async () => { await call("queue_pause", { paused: !$("#btnPause").dataset.paused }); poll(true); };
$("#profileQuick").onchange = (e) => switchProfile(e.target.value);
document.addEventListener("keydown", (e) => {
  if (e.target.matches("input, textarea, select")) return;
  if ((e.metaKey || e.ctrlKey) && e.key === "o") { e.preventDefault(); pickFiles(); }
  if ((e.metaKey || e.ctrlKey) && e.key === ",") { e.preventDefault(); go("settings"); }
  if (S.view === "report" && player && e.key === " ") { e.preventDefault(); player.paused ? player.play() : player.pause(); }
  if (S.view === "report" && (e.key === "j" || e.key === "k")) $(e.key === "j" ? "#prevF" : "#nextF")?.click();
});

(async function boot() {
  try {
    const st = await call("state");
    S.info = st.app;
    $("#appVersion").textContent = `v${st.app.version}`;
    setSettings(st.settings);
  } catch (e) { fail(e); }
  route();
  startPolling();
  call("folders").then((fs) => { const on = fs.filter((f) => f.enabled).length; $("#navFolders").hidden = !on; $("#navFolders").textContent = on; }).catch(() => {});
})();
