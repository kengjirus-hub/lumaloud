/* QC Suite Standalone — หน้าเว็บในหน้าต่างแอป (เรียกเฉพาะ server ภายในเครื่อง 127.0.0.1) */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const H = { "X-Requested-With": "QCSuite" };
  const api = async (path, opt = {}) => {
    const r = await fetch(path, { ...opt, headers: { ...H, ...(opt.body ? { "Content-Type": "application/json" } : {}) },
      body: opt.body ? JSON.stringify(opt.body) : undefined });
    const d = await r.json().catch(() => ({}));
    if (r.status === 401 && d.code === "auth_required" && !path.endsWith("/signin")) { await refresh(); throw Object.assign(new Error(d.error), { auth: true }); }
    if (!r.ok) throw Object.assign(new Error(d.error || `HTTP ${r.status}`), { data: d });
    return d;
  };
  const toast = (msg, kind = "info") => {
    const t = $("saToast");
    t.textContent = msg; t.className = `sa-toast ${kind}`;
    clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.add("hidden"), 4000);
  };
  const tc = (s) => {
    if (s === null || s === undefined || isNaN(s)) return "--:--:--.--";
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = (s % 60).toFixed(2).padStart(5, "0");
    return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${sec}`;
  };
  const when = (t) => (t ? new Date(t * 1000).toLocaleString("th-TH", { dateStyle: "short", timeStyle: "short" }) : "—");
  const FULL_TEXT = "ภาพ · เสียง ทุก Track · Metadata";     // scope.describe(DEFAULT)
  const STATUS = {
    conform: { cls: "ok", icon: "ph-check-circle", text: "ตรงมาตรฐาน" },
    nonconform: { cls: "bad", icon: "ph-warning-octagon", text: "ไม่ตรงมาตรฐาน" },
    error: { cls: "bad", icon: "ph-x-circle", text: "ตรวจไม่สำเร็จ" },
  };

  let S = null;            // /api/state
  let selected = null;     // {job} | {report} — จำไว้ใน localStorage: เปิดโปรแกรมใหม่แล้วกลับมาที่ไฟล์เดิม
  let pollTimer = null;
  let restored = false;
  const selKey = () => `sa.sel.${(typeof curWs === "function" && curWs()?.id) || "default"}`;      // จำแยกตาม Workspace
  const select = (sel) => { selected = sel; try { localStorage.setItem(selKey(), JSON.stringify(sel)); } catch { /* ignore */ } };

  // ------------------------------------------------------------------ state
  // ฟีเจอร์หลักใช้ได้เสมอ · Sign in = sub-access เฉพาะบริการที่ต้องติดต่อ Server (ensureSignin)
  async function refresh() {
    S = await api("/api/state");
    $("hdVersion").textContent = `v${S.app.version} · ${S.app.platform.os} ${S.app.platform.arch}`;
    $("hdUser").textContent = S.signed_in ? (S.user?.name || S.user?.email || "—") : "ใช้งานในเครื่อง";
    $("hdExpire").textContent = S.signed_in ? `Sign in ถึง ${when(S.expires_at)}` : "ไม่ได้ Sign in · ตรวจไฟล์ได้ปกติ";
    $("btnSigninOpen").classList.toggle("hidden", S.signed_in);
    $("btnSignout").classList.toggle("hidden", !S.signed_in);
    $("updSigninNote").classList.toggle("hidden", S.signed_in);
    $("updAppCur").textContent = S.app.version;
    $("updFmtCur").textContent = S.format ? `${S.format.format_version} (${S.format.origin === "update" ? "อัปเดตแล้ว" : S.format.origin === "bundle" ? "มากับตัวแอป" : S.format.origin})` : "—";
    paintUpdate(S.update);
    if (S.format_error) toast(S.format_error, "bad");
    startPoll();
  }
  const httpWarn = () => { $("siHttpWarn").hidden = !/^http:\/\/(?!127\.0\.0\.1|localhost)/i.test($("siServer").value.trim()); };

  // ------------------------------------------------------------------ sign in (เปิดเมื่อต้องใช้) / out
  let pending = null;            // {resolve, reject} ของบริการที่รอ Sign in
  function openSignin(reason) {
    $("siReason").textContent = reason ? `ต้อง Sign in เพื่อ${reason} (ติดต่อ Server หลัก)` : "สำหรับบริการที่ต้องติดต่อ Server หลัก";
    $("siServer").value = S.server_url || "";
    $("siServerLabel").textContent = S.server_url || "ยังไม่ได้ตั้ง";
    $("siServerBox").open = !S.server_url;
    if (S.last_email && !$("siEmail").value) $("siEmail").value = S.last_email;
    $("siError").classList.add("hidden");
    httpWarn();
    $("viewSignin").classList.remove("hidden");
    ($("siEmail").value ? $("siPassword") : $("siEmail")).focus();
  }
  function closeSignin(ok) {
    $("viewSignin").classList.add("hidden");
    $("siPassword").value = "";
    const p = pending; pending = null;
    if (p) (ok ? p.resolve : p.reject)(new Error("cancelled"));
  }
  /** บริการที่ต้องติดต่อ Server: Sign in อยู่แล้ว = ทำต่อทันที · ไม่งั้นเปิดหน้าต่าง Sign in แล้วทำต่อเมื่อสำเร็จ */
  async function ensureSignin(reason) {
    if (S.signed_in) return true;
    try { await new Promise((resolve, reject) => { pending = { resolve, reject }; openSignin(reason); }); return true; }
    catch { return false; }
  }
  $("btnSigninOpen").addEventListener("click", () => openSignin());
  $("btnUpdSignin").addEventListener("click", () => openSignin("ใช้บริการอัปเดต"));
  $("btnSigninClose").addEventListener("click", () => closeSignin(false));
  $("viewSignin").addEventListener("click", (e) => { if (e.target === $("viewSignin")) closeSignin(false); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("viewSignin").classList.contains("hidden")) closeSignin(false); });
  $("siServer").addEventListener("input", () => { $("siServerLabel").textContent = $("siServer").value.trim() || "ยังไม่ได้ตั้ง"; httpWarn(); });
  $("signinForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const b = $("btnSignin"); b.disabled = true; $("siError").classList.add("hidden");
    try {
      await api("/api/signin", { method: "POST", body: { server_url: $("siServer").value.trim(), email: $("siEmail").value.trim(), password: $("siPassword").value } });
      await refresh();
      closeSignin(true);
      toast("Sign in แล้ว", "ok");
    } catch (err) {
      $("siError").textContent = err.message; $("siError").classList.remove("hidden");
    } finally { b.disabled = false; }
  });
  $("btnSignout").addEventListener("click", async () => {
    await api("/api/signout", { method: "POST" });     // งานตรวจที่ค้างทำต่อ — ไม่ขึ้นกับ Sign in
    await refresh();
    toast("Sign out แล้ว — ยังตรวจไฟล์ได้ตามปกติ", "ok");
  });

  // ------------------------------------------------------------------ tabs
  const showTab = (t) => {
    document.querySelectorAll(".sa-tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === t));
    document.querySelectorAll(".sa-pane").forEach((p) => p.classList.toggle("active", p.dataset.pane === t));
    if (t === "history") loadHistory();
    if (t === "format") loadFormat();
  };
  document.querySelectorAll(".sa-tabs button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
  document.querySelectorAll("[data-goto]").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.goto)));

  // ------------------------------------------------------------------ Workspace (ชุดงาน + โฟลเดอร์ที่ปักหมุด)
  let WS = null;                     // {current, workspaces:[...]}
  const curWs = () => WS?.workspaces.find((w) => w.current);
  const baseName = (p) => p.replace(/[\\/]+$/, "").split(/[\\/]/).pop() || p;
  async function loadWorkspaces() {
    try { WS = await api("/api/workspaces"); } catch (e) { toast(e.message, "bad"); return; }
    paintWorkspaces();
  }
  function paintWorkspaces() {
    const w = curWs(); if (!w) return;
    $("wsSelect").innerHTML = WS.workspaces.map((x) => `<option value="${x.id}" ${x.current ? "selected" : ""}>${esc(x.name)}${x.busy ? ` · กำลังตรวจ ${x.busy}` : ""}</option>`).join("");
    $("jobsWsName").textContent = `· ${w.name}`; $("histWsName").textContent = w.name;
    $("wsName").value = document.activeElement === $("wsName") ? $("wsName").value : w.name;
    if (document.activeElement !== $("wsExport")) $("wsExport").value = w.export_dir || "";
    $("wsExportNow").textContent = `Export ไปที่: ${w.export_dir_effective}`;
    $("btnWsDelete").classList.toggle("hidden", w.id === "default");
    $("btnWsExportBrowse").classList.toggle("hidden", !bridge());
    const fs = w.folders || [];
    $("wsFolders").innerHTML = fs.length ? fs.map((f, i) => `<div class="sa-ws-folder ${f.ok === false ? "off" : ""}">
        <i class="ph-bold ${f.ok === false ? "ph-plugs" : "ph-folder-simple"}"></i>
        <div class="sa-ws-fmain"><b title="${esc(f.path)}">${esc(baseName(f.path))}</b>
          <span class="dim small">${f.ok === false ? "เข้าถึงไม่ได้ (Map Drive ยังไม่ได้เชื่อม?)" : f.videos === undefined ? "…" : `${f.videos}${f.truncated ? "+" : ""} ไฟล์วิดีโอ · ${f.new ? `<b class="sa-new">ใหม่ ${f.new}</b>` : "ตรวจครบแล้ว"}`}</span></div>
        <div class="sa-ws-fbtn">
          ${f.ok !== false && f.new ? `<button class="btn btn-primary btn-tiny" data-wscheck="${i}" data-new="1" title="ตรวจเฉพาะไฟล์ที่ยังไม่เคยตรวจ หรือแก้ไขหลังตรวจ">ตรวจใหม่ (${f.new})</button>` : ""}
          ${f.ok !== false && f.videos ? `<button class="btn btn-ghost btn-tiny" data-wscheck="${i}" data-new="0" title="ตรวจทุกไฟล์ในโฟลเดอร์อีกครั้ง">ทั้งหมด</button>` : ""}
          ${bridge() && f.ok !== false ? `<button class="btn btn-ghost btn-tiny" data-wsreveal="${i}" title="เปิดโฟลเดอร์"><i class="ph-bold ph-arrow-square-out"></i></button>` : ""}
          <button class="btn btn-ghost btn-tiny" data-wsunpin="${i}" title="เลิกปักหมุด (ไฟล์ไม่ถูกลบ)"><i class="ph-bold ph-x"></i></button></div></div>`).join("")
      : '<p class="dim small sa-ws-empty">ปักหมุดโฟลเดอร์ที่ใช้บ่อย (เช่น Map Drive ของงานนี้) แล้วกดตรวจได้ในคลิกเดียว</p>';
    const totalNew = fs.reduce((n, f) => n + (f.new || 0), 0);
    $("btnWsCheckAll").classList.toggle("hidden", fs.length < 2 || !totalNew);
    $("btnWsCheckAll").querySelector("span").textContent = `ตรวจไฟล์ใหม่ทุกโฟลเดอร์ (${totalNew})`;
  }
  const wsPatch = async (body) => { WS = await api(`/api/workspaces/${curWs().id}`, { method: "PATCH", body }); paintWorkspaces(); };
  async function switchWorkspace(id) {
    try { WS = await api(`/api/workspaces/${id}/select`, { method: "POST" }); } catch (e) { toast(e.message, "bad"); return; }
    paintWorkspaces();
    selected = null; restored = false; lastJobsSig = "";
    $("resultBody").classList.add("hidden"); $("resultEmpty").classList.remove("hidden");
    await pollJobs();
    if ($("histBody").offsetParent) loadHistory();
  }
  $("wsSelect").addEventListener("change", (e) => switchWorkspace(e.target.value));
  $("btnWsNew").addEventListener("click", () => { $("wsNewForm").classList.toggle("hidden"); $("wsNewName").focus(); });
  $("btnWsNewCancel").addEventListener("click", () => $("wsNewForm").classList.add("hidden"));
  $("wsNewForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      WS = await api("/api/workspaces", { method: "POST", body: { name: $("wsNewName").value } });
      $("wsNewName").value = ""; $("wsNewForm").classList.add("hidden");
      toast(`สร้าง Workspace “${curWs().name}” แล้ว`, "ok");
      await switchWorkspace(curWs().id);
    } catch (err) { toast(err.message, "bad"); }
  });
  $("btnWsEdit").addEventListener("click", () => { const h = $("wsEdit").classList.toggle("hidden"); $("btnWsEdit").setAttribute("aria-expanded", String(!h)); });
  $("btnWsRename").addEventListener("click", async () => { try { await wsPatch({ name: $("wsName").value }); toast("เปลี่ยนชื่อแล้ว", "ok"); } catch (e) { toast(e.message, "bad"); } });
  $("btnWsExportSave").addEventListener("click", async () => { try { await wsPatch({ export_dir: $("wsExport").value.trim() }); toast("บันทึกโฟลเดอร์ Export แล้ว", "ok"); } catch (e) { toast(e.message, "bad"); } });
  $("btnWsExportBrowse").addEventListener("click", async () => { const d = await bridge()?.pick_folder($("wsExport").value || curWs().export_dir_effective); if (d) $("wsExport").value = d; });
  $("btnWsDelete").addEventListener("click", async () => {
    const w = curWs();
    if (!confirm(`ลบ Workspace “${w.name}”?\nผลตรวจ ${w.reports} ไฟล์จะย้ายไปอยู่ที่ “ทั่วไป” · ไฟล์วิดีโอ และคลิปที่ Export ไม่ถูกลบ`)) return;
    try { const r = await api(`/api/workspaces/${w.id}`, { method: "DELETE" }); WS = r; toast(`ลบแล้ว · ย้ายผลตรวจ ${r.moved} ไฟล์ไปที่ ทั่วไป`, "ok"); await switchWorkspace(curWs().id); }
    catch (e) { toast(e.message, "bad"); }
  });
  async function pinFolders(paths) {
    const cur = (curWs().folders || []).map((f) => f.path);
    const add = paths.filter((p) => p && !cur.includes(p));
    if (!add.length) { toast("ปักหมุดไว้แล้ว", "info"); return; }
    try { await wsPatch({ folders: [...cur, ...add] }); toast(`ปักหมุด ${add.map(baseName).join(", ")} แล้ว`, "ok"); }
    catch (e) { toast(e.message, "bad"); }
  }
  $("btnWsPin").addEventListener("click", async () => {
    if (!bridge()) { $("wsPinForm").classList.toggle("hidden"); $("wsPinInput").focus(); return; }
    const d = await bridge().pick_folder(""); if (d) pinFolders([d]);
  });
  $("wsPinForm").addEventListener("submit", (e) => { e.preventDefault(); pinFolders([$("wsPinInput").value.trim()]); $("wsPinInput").value = ""; $("wsPinForm").classList.add("hidden"); });
  async function wsCheck(body, btn) {
    if (btn) { btn.disabled = true; btn.innerHTML = '<i class="ph-bold ph-spinner ph-spin"></i>'; }
    try {
      const r = await api(`/api/workspaces/${curWs().id}/check`, { method: "POST", body });
      if (r.jobs.length) {
        toast(`เพิ่ม ${r.jobs.length} ไฟล์เข้าคิว${r.offline?.length ? ` · เข้าถึงไม่ได้ ${r.offline.length} โฟลเดอร์` : ""}`, "ok");
        const first = (!Q || Q.queue_order === "size_asc") ? [...r.jobs].sort((a, b) => (a.size || 0) - (b.size || 0))[0] : r.jobs[0];
        select({ job: first.id });
      } else toast(r.message, "info");
      showTab("check"); pollJobs();
    } catch (e) { toast(e.message, "bad"); }
    loadWorkspaces();
  }
  $("wsFolders").addEventListener("click", (e) => {
    const w = curWs(); const fs = w.folders || [];
    const c = e.target.closest("[data-wscheck]");
    if (c) { wsCheck({ folder: fs[+c.dataset.wscheck].path, only_new: c.dataset.new === "1" }, c); return; }
    const rv = e.target.closest("[data-wsreveal]");
    if (rv) { bridge()?.reveal(fs[+rv.dataset.wsreveal].path); return; }
    const u = e.target.closest("[data-wsunpin]");
    if (u) wsPatch({ folders: fs.filter((_, i) => i !== +u.dataset.wsunpin).map((f) => f.path) }).catch((err) => toast(err.message, "bad"));
  });
  $("btnWsCheckAll").addEventListener("click", (e) => wsCheck({ only_new: true }, e.currentTarget));

  // ------------------------------------------------------------------ ตรวจอะไรบ้าง (scope) — บันทึกอัตโนมัติ
  let SC = null, scChecks = [];
  const fmtTracks = (t) => (t === "all" ? "" : t.join(","));
  async function loadScope() {
    const d = await api("/api/scope");
    scChecks = d.audio_checks;
    $("scChecks").innerHTML = scChecks.map((c) => `<button type="button" class="chip-btn" data-check="${c.key}" aria-pressed="false">${esc(c.label)}</button>`).join("");
    $("scTrackChips").innerHTML = [1, 2, 3, 4, 5, 6, 7, 8].map((n) => `<button type="button" class="chip-btn" data-track="${n}" aria-pressed="false">A${n}</button>`).join("");
    paintScope(d);
  }
  function paintScope(d) {
    SC = d.scope;
    $("scVideo").checked = SC.video; $("scAudio").checked = SC.audio; $("scMeta").checked = SC.metadata;
    $("scAudioBox").classList.toggle("off", !SC.audio);
    const pick = SC.audio_tracks !== "all";
    document.querySelectorAll("[data-tracks]").forEach((b) => { const on = (b.dataset.tracks === "pick") === pick; b.classList.toggle("active", on); b.setAttribute("aria-checked", on); });
    $("scTrackPick").classList.toggle("hidden", !pick);
    if (document.activeElement !== $("scTrackInput")) $("scTrackInput").value = fmtTracks(SC.audio_tracks);
    document.querySelectorAll("[data-track]").forEach((b) => { const on = pick && SC.audio_tracks.includes(+b.dataset.track); b.classList.toggle("active", on); b.setAttribute("aria-pressed", on); });
    document.querySelectorAll("[data-check]").forEach((b) => { const on = SC.audio_checks.includes(b.dataset.check); b.classList.toggle("active", on); b.setAttribute("aria-pressed", on); });
    $("scopeText").textContent = d.text;
    const full = SC.video && SC.audio && SC.metadata && SC.audio_tracks === "all" && SC.audio_checks.length === scChecks.length;
    $("scopePartial").classList.toggle("hidden", full);
    $("btnScopeAll").classList.toggle("hidden", full);
  }
  async function saveScope(patch) {
    const prev = SC;
    try { paintScope(await api("/api/scope", { method: "POST", body: { ...SC, ...patch } })); }
    catch (e) { toast(e.message, "warn"); paintScope({ scope: prev, text: $("scopeText").textContent }); }
  }
  $("scVideo").addEventListener("change", (e) => saveScope({ video: e.target.checked }));
  $("scAudio").addEventListener("change", (e) => saveScope({ audio: e.target.checked }));
  $("scMeta").addEventListener("change", (e) => saveScope({ metadata: e.target.checked }));
  document.querySelectorAll("[data-tracks]").forEach((b) => b.addEventListener("click", () =>
    saveScope({ audio_tracks: b.dataset.tracks === "all" ? "all" : (SC.audio_tracks === "all" ? [1, 2] : SC.audio_tracks) })));
  $("scTrackChips").addEventListener("click", (e) => {
    const b = e.target.closest("[data-track]"); if (!b) return;
    const n = +b.dataset.track, cur = SC.audio_tracks === "all" ? [] : SC.audio_tracks;
    const next = cur.includes(n) ? cur.filter((x) => x !== n) : [...cur, n].sort((a, c) => a - c);
    saveScope({ audio_tracks: next.length ? next : cur });   // ต้องเหลืออย่างน้อย 1 track
  });
  $("scTrackInput").addEventListener("change", (e) => saveScope({ audio_tracks: e.target.value.trim() || "all" }));
  $("scChecks").addEventListener("click", (e) => {
    const b = e.target.closest("[data-check]"); if (!b) return;
    const k = b.dataset.check;
    saveScope({ audio_checks: SC.audio_checks.includes(k) ? SC.audio_checks.filter((x) => x !== k) : [...SC.audio_checks, k] });
  });
  const foldScope = (fold) => {
    $("scopeCard").classList.toggle("folded", fold);
    $("btnScopeFold").setAttribute("aria-expanded", String(!fold));
    $("btnScopeFold").innerHTML = `<i class="ph-bold ${fold ? "ph-caret-down" : "ph-caret-up"}"></i>`;
    try { localStorage.setItem("sa.scopeFold", fold ? "1" : "0"); } catch { /* ignore */ }
  };
  $("btnScopeFold").addEventListener("click", () => foldScope(!$("scopeCard").classList.contains("folded")));
  try { foldScope(localStorage.getItem("sa.scopeFold") === "1"); } catch { /* ignore */ }
  $("btnScopeAll").addEventListener("click", () => saveScope({ video: true, audio: true, metadata: true, audio_tracks: "all", audio_checks: scChecks.map((c) => c.key) }));

  // ------------------------------------------------------------------ ตรวจไฟล์
  const bridge = () => window.pywebview && window.pywebview.api;
  async function check(paths) {
    if (!paths.length) return;
    try {
      const r = await api("/api/check", { method: "POST", body: { paths } });
      if (r.rejected?.length) toast(`ข้าม ${r.rejected.length} ไฟล์ที่ไม่ใช่วิดีโอ / ไม่พบไฟล์`, "warn");
      else if (r.jobs.length > 1) toast(`เพิ่ม ${r.jobs.length} ไฟล์เข้าคิว`, "ok");
      // เลือกไฟล์ที่จะถูกตรวจก่อน (ไฟล์เล็กสุดเมื่อเรียงตามขนาด)
      const first = (!Q || Q.queue_order === "size_asc") ? [...r.jobs].sort((a, b) => (a.size || 0) - (b.size || 0))[0] : r.jobs[0];
      if (first) select({ job: first.id });
      pollJobs();
    } catch (e) { toast(e.message, "bad"); }
  }
  $("btnPick").addEventListener("click", async () => {
    if (!bridge()) { $("pathForm").classList.remove("hidden"); $("pathInput").focus(); return; }
    check(await bridge().pick_files());
  });
  // ---- ลากไฟล์ / โฟลเดอร์มาวาง: หน้าต่างแอป (pywebview) ส่ง path เต็มมาที่ qcDropPaths · browser ทั่วไปไม่ให้ path
  let dragDepth = 0;
  const hasFiles = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
  document.addEventListener("dragenter", (e) => { if (!hasFiles(e)) return; e.preventDefault(); dragDepth++; $("dropZone").classList.remove("hidden"); });
  document.addEventListener("dragover", (e) => { if (!hasFiles(e)) return; e.preventDefault(); e.dataTransfer.dropEffect = "copy"; });
  document.addEventListener("dragleave", (e) => { if (!hasFiles(e)) return; if (--dragDepth <= 0) { dragDepth = 0; $("dropZone").classList.add("hidden"); } });
  document.addEventListener("drop", (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault(); dragDepth = 0; $("dropZone").classList.add("hidden");
    if (!bridge()) toast("ลากไฟล์มาวางใช้ได้ในหน้าต่างแอป — ใน browser ให้วาง path ของไฟล์ในช่องด้านบน", "warn");
  });
  window.qcDropPaths = (paths, count) => {
    $("dropZone").classList.add("hidden"); dragDepth = 0;
    showTab("check");
    if (!paths.length) { toast(count ? "อ่าน path ของไฟล์ที่วางไม่ได้ — ลองกด “เลือกไฟล์”" : "ไม่มีไฟล์", "warn"); return; }
    check(paths);
  };
  $("pathForm").addEventListener("submit", (e) => { e.preventDefault(); check($("pathInput").value.split("\n").map((s) => s.trim()).filter(Boolean)); $("pathInput").value = ""; });
  $("btnClear").addEventListener("click", async () => { await api("/api/jobs/clear", { method: "POST" }); pollJobs(); });

  const startPoll = () => { if (!pollTimer) { pollJobs(); pollTimer = setInterval(pollJobs, 1000); } };
  let lastJobsSig = "";
  async function pollJobs() {
    let d;
    try { d = await api("/api/jobs"); } catch { return; }
    S.busy = d.jobs.filter((j) => j.status === "queued" || j.status === "running").length;
    if (!restored) {           // ครั้งแรกหลังเปิดโปรแกรม: กลับไปที่ไฟล์ที่ดูค้างไว้ (ไม่มี = ไฟล์ล่าสุด)
      restored = true;
      let sel = null;
      try { sel = JSON.parse(localStorage.getItem(selKey()) || localStorage.getItem("sa.sel") || "null"); } catch { /* ignore */ }
      if (sel?.job && d.jobs.some((j) => j.id === sel.job)) selected = sel;
      else if (sel?.report) { openReport(sel.report, true); selected = sel; }
      else if (d.jobs[0]) selected = { job: d.jobs[0].id };
    }
    const sig = JSON.stringify(d.jobs.map((j) => [j.id, j.status, j.progress?.progress, j.result_status]));
    if (sig !== lastJobsSig) {
      const finished = (x) => (x.match(/"(completed|error|cancelled)"/g) || []).length;
      const rescan = lastJobsSig && finished(sig) !== finished(lastJobsSig);
      lastJobsSig = sig; otherBusy = d.other_busy || 0; renderJobs(d.jobs);
      if (rescan) loadWorkspaces();                 // จำนวน "ไฟล์ใหม่" ของโฟลเดอร์ที่ปักหมุดเปลี่ยน
    }
    if (selected?.job) {
      const j = d.jobs.find((x) => x.id === selected.job);
      if (j && j.report && selected.shown !== j.report) { selected.shown = j.report; openReport(j.report, true); }
      else if (j && !j.report) renderRunning(j);
    }
  }
  const fmtSize = (n) => (n >= 1073741824 ? `${(n / 1073741824).toFixed(2)} GB` : n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);
  let queuePos = new Map(), Q = null, otherBusy = 0;
  /** ลำดับคิวที่จะตรวจจริง (ตรงกับ checker._next_locked) */
  function computeQueue(jobs) {
    const q = jobs.filter((j) => j.status === "queued").reverse();          // list() = ใหม่ก่อน -> กลับเป็นลำดับที่เพิ่ม
    if (!Q || Q.queue_order === "size_asc") q.sort((a, b) => (a.size || 0) - (b.size || 0));
    queuePos = new Map(q.map((j, i) => [j.id, i + 1]));
    const run = jobs.filter((j) => j.status === "running").length;
    const w = Q ? (Q.queue_workers || Q.queue_workers_auto) : 1;
    $("queueNote").textContent = (run || q.length ? `กำลังตรวจ ${run} · รอคิว ${q.length} · พร้อมกัน ${w} ไฟล์ · ${!Q || Q.queue_order === "size_asc" ? "ไฟล์เล็กก่อน" : "ตามลำดับที่เพิ่ม"}` : "")
      + (otherBusy ? `${run || q.length ? " · " : ""}Workspace อื่นรอ / กำลังตรวจ ${otherBusy} ไฟล์ (ใช้คิวเดียวกัน)` : "");
  }
  function renderJobs(jobs) {
    computeQueue(jobs);
    const el = $("jobList");
    if (!jobs.length) { el.innerHTML = '<div class="empty-list-state"><i class="ph ph-film-slate"></i><span>กด “เลือกไฟล์” เพื่อเริ่มตรวจ</span></div>'; return; }
    el.innerHTML = jobs.map((j) => {
      const st = STATUS[j.result_status] || (j.status === "cancelled" ? { cls: "dim", icon: "ph-prohibit", text: "ยกเลิก" }
        : { cls: "run", icon: j.status === "running" ? "ph-spinner ph-spin" : "ph-hourglass", text: j.status === "running" ? `${Math.round(j.progress?.progress || 0)}%` : "รอคิว" });
      const active = j.status === "queued" || j.status === "running";
      const qn = queuePos.get(j.id);
      return `<button type="button" class="sa-job ${selected?.job === j.id ? "active" : ""}" data-id="${j.id}" title="${esc(j.path)}">
        <span class="sa-job-st ${st.cls}"><i class="ph-bold ${st.icon}"></i></span>
        <span class="sa-job-main"><b>${esc(j.filename)}</b>${j.scope_text && j.scope_text !== FULL_TEXT ? `<span class="dim small sa-job-scope"><i class="ph-bold ph-list-checks"></i> ${esc(j.scope_text)}</span>` : ""}
          <span class="dim small">${j.status === "queued" && qn ? `คิวที่ ${qn}` : active ? esc(j.progress?.stage || "") : st.text + (j.fail_count ? ` · ${j.fail_count} รายการ` : "")}${j.size ? ` · ${fmtSize(j.size)}` : ""}</span>
          ${j.status === "running" ? `<span class="sa-progress"><span style="width:${j.progress?.progress || 0}%"></span></span>` : ""}</span>
        ${active ? `<span class="btn btn-ghost btn-tiny" data-cancel="${j.id}" role="button" title="ยกเลิก"><i class="ph-bold ph-x"></i></span>` : ""}
      </button>`;
    }).join("");
  }
  $("jobList").addEventListener("click", async (e) => {
    const c = e.target.closest("[data-cancel]");
    if (c) { e.stopPropagation(); await api(`/api/jobs/${c.dataset.cancel}/cancel`, { method: "POST" }); pollJobs(); return; }
    const b = e.target.closest(".sa-job");
    if (!b) return;
    select({ job: b.dataset.id });
    document.querySelectorAll(".sa-job").forEach((x) => x.classList.toggle("active", x === b));
    const j = await api(`/api/jobs/${b.dataset.id}`);
    if (j.report) { selected.shown = j.report; openReport(j.report, true); } else renderRunning(j);
  });

  function renderRunning(j) {
    $("resultEmpty").classList.add("hidden");
    const body = $("resultBody"); body.classList.remove("hidden");
    const p = j.progress || {};
    body.innerHTML = `<div class="sa-verdict ${j.status === "cancelled" ? "dim" : "run"}"><i class="ph-bold ${j.status === "running" ? "ph-spinner ph-spin" : j.status === "cancelled" ? "ph-prohibit" : "ph-hourglass"}"></i>
      <div><h2>${esc(j.filename)}</h2><p>${j.status === "running" ? `กำลังตรวจ · ${esc(p.stage || "")} · ${Math.round(p.progress || 0)}%` : j.status === "cancelled" ? esc(j.interrupted ? p.stage : "ยกเลิกแล้ว") : "รอคิว"}</p></div></div>
      ${j.status === "running" ? `<div class="sa-progress big"><span style="width:${p.progress || 0}%"></span></div>` : ""}
      <p class="dim small mono">${esc(j.path)}</p>
      ${j.status === "cancelled" ? `<button class="btn btn-primary btn-tiny" data-retry="${j.id}"><i class="ph-bold ph-arrow-clockwise"></i> ตรวจอีกครั้ง</button>` : ""}`;
  }

  async function openReport(name, fromJob = false) {
    let r;
    try { r = await api(`/api/reports/${encodeURIComponent(name)}`); } catch (e) { toast(e.message, "bad"); return; }
    if (!fromJob) { select({ report: name }); showTab("check"); document.querySelectorAll(".sa-job").forEach((x) => x.classList.remove("active")); }
    curReport = r.report;
    fileIssues = new Map((r.tracks || []).filter((t) => t.is_silent_track || t.loudness_ok === false)
      .map((t) => [t.label, t.is_silent_track ? "ไม่มีเสียง" : `Loudness ${t.integrated_lufs} LUFS นอกเป้า`]));
    const sa = r.standalone || {}, st = STATUS[sa.status] || STATUS.error;
    const fails = (sa.alerts || []).filter((a) => a.level === "fail"), warns = (sa.alerts || []).filter((a) => a.level === "warn");
    const tech = r.technical_metadata || {}, vid = (typeof tech.video === "object" && tech.video) || {}, aud = (typeof tech.audio === "object" && tech.audio) || {};
    const td = tech.technology_definition || {};
    const facts = [
      tech.duration_timecode && ["ph-timer", tech.duration_timecode],
      vid.resolution && ["ph-monitor", vid.resolution], td.broadcast_format && ["ph-film-slate", td.broadcast_format],
      (td.frame_rate_fps || vid.frame_rate_fps) && ["ph-film-strip", `${td.frame_rate_fps || vid.frame_rate_fps} fps`],
      aud.channels && ["ph-speaker-high", `เสียง ${aud.channels} ch`],
    ].filter(Boolean);
    const alertList = (items, cls) => items.map((a) => `<li class="${cls}"><i class="ph-bold ${cls === "fail" ? "ph-warning-octagon" : "ph-info"}"></i>${esc(a.text)}</li>`).join("");
    const ev = sa.events || [];
    $("resultEmpty").classList.add("hidden");
    const body = $("resultBody"); body.classList.remove("hidden");
    body.innerHTML = `
      <div class="sa-verdict ${st.cls}"><i class="ph-bold ${st.icon}"></i>
        <div><h2 title="${esc(sa.path)}">${esc(sa.filename)}</h2>
          <p><b>${st.text}${sa.partial && sa.status === "conform" ? " (เฉพาะที่ตรวจ)" : ""}</b>${fails.length ? ` · ${fails.length} รายการ` : ""}${warns.length ? ` · ข้อสังเกต ${warns.length}` : ""}</p></div></div>
      <div class="dh-facts">${facts.map(([i, t]) => `<span><i class="ph-bold ${i}"></i>${esc(t)}</span>`).join("")}</div>
      ${sa.partial ? `<p class="sa-msg info small"><i class="ph-bold ph-list-checks"></i>ตรวจบางส่วน: ${esc(sa.scope_text)} — ผลนี้นับเฉพาะหัวข้อที่ตรวจ</p>` : ""}
      ${sa.adjusted?.length ? `<p class="sa-msg warn small"><i class="ph-bold ph-sliders-horizontal"></i>ตรวจด้วยความละเอียดที่ปรับจากมาตรฐาน: ${esc(sa.adjusted.join(", "))}</p>` : ""}
      ${fails.length ? `<h4 class="sa-sub">ไม่ตรงมาตรฐาน</h4><ul class="sa-alerts">${alertList(fails, "fail")}</ul>` : ""}
      ${warns.length ? `<h4 class="sa-sub">ข้อสังเกต (ไม่ทำให้ไม่ตรงมาตรฐาน)</h4><ul class="sa-alerts">${alertList(warns, "warn")}</ul>` : ""}
      ${!fails.length && !warns.length && sa.status === "conform" ? `<p class="dim">${sa.partial ? "ทุกหัวข้อที่ตรวจอยู่ในเกณฑ์" : "ภาพ เสียง และข้อมูลไฟล์อยู่ในเกณฑ์ทั้งหมด"}</p>` : ""}
      ${previewHtml()}
      ${ev.length ? `<h4 class="sa-sub">ช่วงเวลาที่พบ (${ev.length}) <span class="dim small">· คลิกแถวเพื่อดูใน Preview</span></h4><div class="table-responsive sa-events"><table class="broadcast-table">
        <thead><tr><th>หัวข้อ</th><th>ที่</th><th>เริ่ม</th><th>จบ</th><th>นาน</th></tr></thead><tbody>
        ${ev.map((e) => `<tr class="${e.level} sa-click" data-at="${e.start}" title="ดูช่วงนี้ใน Preview"><td>${esc(e.label)}</td><td>${esc(e.where)}</td><td class="mono">${tc(e.start)}</td><td class="mono">${tc(e.end)}</td><td class="mono">${(+e.duration || 0).toFixed(2)} s</td></tr>`).join("")}
        </tbody></table></div>` : ""}
      ${r.tracks?.length ? `<h4 class="sa-sub">Loudness</h4><div class="table-responsive"><table class="broadcast-table"><thead><tr><th>Track</th><th>Integrated</th><th>True Peak</th><th>LRA</th></tr></thead><tbody>
        ${r.tracks.map((t) => `<tr class="${t.is_silent_track ? "warn" : t.loudness_ok === false ? "fail" : ""}"><td>${esc(t.label)}</td><td class="mono">${t.is_silent_track ? "เงียบ" : `${t.integrated_lufs} LUFS`}</td><td class="mono">${t.true_peak_dbtp ?? "—"} dBTP</td><td class="mono">${t.lra_lu ?? "—"} LU</td></tr>`).join("")}
        </tbody></table></div>` : ""}
      <div class="sa-foot dim small"><span>ตรวจเมื่อ ${when(sa.finished_at)} · QC Format ${esc(sa.format_version || "—")}</span>
        ${bridge() ? `<button class="btn btn-ghost btn-tiny" data-reveal="${esc(r.path)}"><i class="ph-bold ph-folder-open"></i> เปิดไฟล์ผลตรวจ</button>` : `<span class="mono">${esc(r.path)}</span>`}</div>`;
    openPreview(r);
  }
  // ---- Preview ทั้งไฟล์ + Error Shot (jump ไปช่วงที่พบปัญหา · เลือกแล้ว Export เอง)
  const KIND = { BLACK: "จอดำ", TRUE_PEAK: "True Peak เกิน", TOO_LOUD: "เสียงดังเกิน", TOO_LOW: "เสียงเบาเกิน", SILENCE: "เสียงเงียบ", PHASE: "เฟสกลับ" };
  const whereOf = (i) => i.where || (i.track ? `Ch${i.track}` : "ภาพ");
  let curReport = null, pv = null;          // pv = {report, segs, dur, url, pending, sel:Set, timer}
  // เลือกฟังทีละ channel: null = เสียงตั้งต้น · ตัวเลข = channel รวมของไฟล์ (1 = A1 / A1 Ch1)
  let listenCh = null, audioOpts = [], audioDefault = "", audioToken = 0;
  let fileIssues = new Map();     // label -> ปัญหาระดับไฟล์ของ channel นั้น (เงียบทั้งเส้น / Loudness นอกเป้า)

  function previewHtml() {
    return `<div class="sa-shots-card" id="pvCard">
      <div class="card-header-between wrap"><h4 class="sa-sub"><i class="ph-bold ph-film-strip"></i> Preview ทั้งไฟล์</h4>
        <span class="dim small" id="pvState"></span></div>
      <div class="shots-layout">
        <div class="shot-player">
          <div class="pv-wrap"><video id="pvVideo" controls playsinline preload="metadata"></video>
            <div class="pv-overlay" id="pvOverlay"><i class="ph ph-spinner ph-spin"></i><span>กำลังเตรียม Preview…</span><div class="sa-progress"><span></span></div></div></div>
          <div class="pv-timeline" id="pvTimeline" title="คลิกเพื่อไปที่เวลานั้น"><div class="pv-head" id="pvHead"></div></div>
          <div class="sa-listen"><span class="dim small"><i class="ph-bold ph-headphones"></i> เสียงที่ฟัง</span>
            <div class="sa-chips" id="shotAudio"><span class="dim small">กำลังอ่าน Audio Track…</span></div></div>
          <div class="shot-player-meta" id="pvMeta">กด Error Shot ทางขวาเพื่อกระโดดไปดูช่วงที่พบปัญหา</div>
        </div>
        <div class="pv-side">
          <div class="pv-side-head"><label class="toggle-wrap small"><input type="checkbox" id="pvAll"><span><b>Error Shots</b> <span class="badge-tag" id="pvCount">0</span></span></label>
            <span class="sa-recut"><label class="inline-field" title="วินาทีก่อนจุดที่พบปัญหา">ก่อน <input type="number" class="form-control compact num" id="rcPre" min="0" max="60" step="0.5"> s</label>
            <label class="inline-field" title="วินาทีหลังจุดที่พบปัญหา">หลัง <input type="number" class="form-control compact num" id="rcPost" min="0" max="60" step="0.5"> s</label></span></div>
          <div class="shot-list" id="pvList"><div class="empty-list-state"><i class="ph ph-spinner ph-spin"></i></div></div>
          <div class="pv-side-foot">
            <button type="button" class="btn btn-primary btn-tiny" id="btnExport" disabled><i class="ph-bold ph-export"></i> Export ที่เลือก</button>
            <button type="button" class="btn btn-ghost btn-tiny hidden" id="btnExportOpen" title="เปิดโฟลเดอร์ Export"><i class="ph-bold ph-folder-open"></i></button>
            <span class="dim small mono pv-folder" id="pvFolder"></span>
          </div>
        </div>
      </div></div>`;
  }

  async function openPreview(r) {
    if (pv?.timer) clearInterval(pv.timer);
    pv = { report: r.report, segs: [], dur: +r.duration || 0, url: null, pending: null, sel: new Set(), timer: null, folder: "" };
    const v = $("pvVideo");
    v.addEventListener("timeupdate", paintHead);
    v.addEventListener("loadedmetadata", () => { if (!pv.dur) pv.dur = v.duration; paintTimeline(); if (pv.pending !== null) { v.currentTime = pv.pending; pv.pending = null; v.play().catch(() => {}); } });
    loadSegments();
    loadAudioOptions(r.report);
    const st = await api(`/api/reports/${encodeURIComponent(r.report)}/preview`, { method: "POST" }).catch((e) => ({ state: "error", error: e.message }));
    paintPreview(st);
    if (st.state === "queued" || st.state === "running") {
      const rep = r.report;
      pv.timer = setInterval(async () => {
        if (!pv || pv.report !== rep || !$("pvVideo")) { clearInterval(pv?.timer); return; }
        const s2 = await api(`/api/reports/${encodeURIComponent(rep)}/preview`).catch(() => null);
        if (s2) paintPreview(s2);
        if (s2 && s2.state !== "queued" && s2.state !== "running") clearInterval(pv.timer);
      }, 800);
    }
  }
  function paintPreview(st) {
    const ov = $("pvOverlay"); if (!ov) return;
    if (st.state === "done") {
      ov.classList.add("hidden");
      $("pvState").textContent = "";
      if (pv.url !== st.url) { pv.url = st.url; if (listenCh) setListen(listenCh); else $("pvVideo").src = st.url; }
      return;
    }
    ov.classList.remove("hidden");
    const pct = Math.round((st.progress || 0) * 100);
    ov.querySelector("span").textContent = st.state === "error" || (st.state === "none" && st.error) ? st.error
      : st.state === "queued" ? "รอคิวสร้าง Preview…" : `กำลังสร้าง Preview ทั้งไฟล์ ${pct}% (ครั้งแรกครั้งเดียว)`;
    ov.querySelector("i").className = st.state === "error" || st.error ? "ph ph-warning" : "ph ph-spinner ph-spin";
    ov.querySelector(".sa-progress > span").style.width = `${pct}%`;
    $("pvState").textContent = st.state === "running" ? `${pct}%` : "";
  }

  async function loadSegments(keepSel = true) {
    if (!pv) return;
    const q = $("rcPre").value === "" ? "" : `?pre=${+$("rcPre").value}&post=${+$("rcPost").value}`;
    const d = await api(`/api/reports/${encodeURIComponent(pv.report)}/segments${q}`).catch((e) => ({ segments: [], error: e.message }));
    if (!$("pvList")) return;
    pv.segs = d.segments || [];
    pv.dur = pv.dur || +d.duration || 0;
    pv.folder = d.folder || "";
    if (d.pre !== undefined && document.activeElement !== $("rcPre")) $("rcPre").value = d.pre;
    if (d.post !== undefined && document.activeElement !== $("rcPost")) $("rcPost").value = d.post;
    if (!keepSel) pv.sel.clear();
    pv.sel = new Set([...pv.sel].filter((i) => pv.segs.some((x) => x.index === i)));
    $("pvCount").textContent = pv.segs.length;
    $("pvList").innerHTML = pv.segs.length ? pv.segs.map((x) => `<div class="shot-item pv-seg" data-seg="${x.index}" role="button" tabindex="0">
        <input type="checkbox" class="pv-pick" data-pick="${x.index}" ${pv.sel.has(x.index) ? "checked" : ""} aria-label="เลือก Error Shot #${x.index} เพื่อ Export">
        <span class="shot-no">#${x.index}</span>
        <span class="shot-body">
          <span class="shot-tags">${x.labels.map((l, k) => `<span class="kind k-${x.kinds[k]}">${esc(l)}</span>`).join("")}${x.exported ? '<span class="kind k-exp" title="Export แล้ว">Export แล้ว</span>' : ""}</span>
          <span class="shot-tc mono">${tc(x.incidents[0]?.start)} · ${(+x.duration).toFixed(1)}s</span>
          <span class="shot-where dim small">${esc([...new Set(x.incidents.map(whereOf))].join(", "))}</span>
        </span></div>`).join("")
      : `<div class="empty-list-state"><i class="ph ph-check-circle"></i><span>${esc(d.error || "ไม่พบช่วงที่มีปัญหา")}</span></div>`;
    $("btnExportOpen").classList.toggle("hidden", !bridge() || !pv.segs.some((x) => x.exported));
    $("pvFolder").textContent = pv.folder; $("pvFolder").title = pv.folder;
    paintSel(); paintTimeline(); paintHead();
  }
  function paintSel() {
    const n = pv.sel.size;
    $("btnExport").disabled = !n;
    $("btnExport").innerHTML = `<i class="ph-bold ph-export"></i> Export ที่เลือก${n ? ` (${n})` : ""}`;
    $("pvAll").checked = n > 0 && n === pv.segs.length;
    $("pvAll").indeterminate = n > 0 && n < pv.segs.length;
  }
  /** แถบเวลาของทั้งไฟล์: แถบสีของแต่ละปัญหา (คลิก = ไปที่เวลานั้น) */
  function paintTimeline() {
    const tl = $("pvTimeline"); if (!tl || !pv.dur) return;
    tl.querySelectorAll(".pv-mark").forEach((m) => m.remove());
    for (const x of pv.segs) for (const n of x.incidents) {
      const m = document.createElement("span");
      m.className = `pv-mark k-${n.kind}`;
      m.style.left = `${(n.start / pv.dur) * 100}%`;
      m.style.width = `max(3px, ${((n.end - n.start) / pv.dur) * 100}%)`;
      m.title = `#${x.index} ${KIND[n.kind] || n.kind} · ${whereOf(n)} · ${tc(n.start)} → ${tc(n.end)}`;
      m.dataset.seg = x.index;
      tl.appendChild(m);
    }
  }
  function paintHead() {
    const v = $("pvVideo"); if (!v || !pv?.dur) return;
    $("pvHead").style.left = `${(v.currentTime / pv.dur) * 100}%`;
    const cur = pv.segs.find((x) => v.currentTime >= x.clip_start && v.currentTime <= x.clip_end);
    document.querySelectorAll(".pv-seg").forEach((b) => b.classList.toggle("active", !!cur && +b.dataset.seg === cur.index));
    const key = cur ? cur.index : 0;
    if (pv.metaKey === key) return;
    pv.metaKey = key;
    $("pvMeta").innerHTML = cur ? `<b>#${cur.index}</b> ${esc(cur.labels.join(" + "))} · <span class="mono">${tc(cur.clip_start)} → ${tc(cur.clip_end)}</span><br>`
      + cur.incidents.map((n) => `<span class="kind k-${n.kind}">${esc(KIND[n.kind] || n.kind)}</span> ${esc(whereOf(n))} <span class="mono">${tc(n.start)} → ${tc(n.end)}</span>`).join("<br>")
      : "กด Error Shot ทางขวา หรือคลิกแถบสีใต้ภาพ เพื่อกระโดดไปช่วงที่พบปัญหา";
    paintAudio();
  }
  /** ไปที่เวลา t (วินาทีในไฟล์) — Preview ยังไม่พร้อม = จำไว้ แล้วไปเมื่อพร้อม */
  function seekTo(t, play = true) {
    const v = $("pvVideo"); if (!v) return;
    t = Math.max(0, t);
    $("pvCard").scrollIntoView({ behavior: "smooth", block: "nearest" });
    if (!v.getAttribute("src") || v.readyState < 1) { pv.pending = t; toast("Preview ยังไม่พร้อม — จะไปที่ช่วงนี้เมื่อสร้างเสร็จ", "info"); return; }
    v.currentTime = t;
    if (play) v.play().catch(() => {});
  }
  const seekSeg = (i) => { const x = pv.segs.find((y) => y.index === i); if (x) seekTo(x.clip_start); };

  async function loadAudioOptions(report) {
    let d;
    try { d = await api(`/api/reports/${encodeURIComponent(report)}/audio-options`); } catch { d = { options: [] }; }
    if (report !== curReport || !$("shotAudio")) return;
    audioOpts = d.options || []; audioDefault = d.default_label || "";
    if (listenCh && !audioOpts.some((o) => o.ch === listenCh)) listenCh = null;
    paintAudio(d.note);
  }
  function paintAudio(note) {
    const el = $("shotAudio"); if (!el || !pv) return;
    const v = $("pvVideo");
    const cur = pv.segs.find((x) => v && v.currentTime >= x.clip_start && v.currentTime <= x.clip_end);
    const bad = new Set((cur?.incidents || []).map((n) => n.where).filter(Boolean));
    const tip = (o) => bad.has(o.label) ? "พบปัญหาที่ channel นี้ในช่วงนี้ — " : fileIssues.has(o.label) ? `${fileIssues.get(o.label)} (ทั้งไฟล์) — ` : "";
    el.innerHTML = `<button type="button" class="chip-btn ${listenCh === null ? "active" : ""}" data-listen="" title="เสียงตั้งต้นของ Preview">ตั้งต้น${audioDefault ? ` · ${esc(audioDefault)}` : ""}</button>`
      + audioOpts.map((o) => `<button type="button" class="chip-btn ${listenCh === o.ch ? "active" : ""} ${bad.has(o.label) ? "err" : fileIssues.has(o.label) ? "warn" : ""}" data-listen="${o.ch}"
          title="${esc(tip(o))}ฟังเฉพาะ ${esc(o.label)} (ทั้งสองข้าง)">${esc(o.label)}</button>`).join("")
      + (note ? `<span class="dim small">${esc(note)}</span>` : "");
  }
  /** สลับเสียงที่ฟัง โดยคงตำแหน่งเวลา / สถานะเล่นอยู่ไว้ (ครั้งแรกของแต่ละ channel อ่านเสียงทั้งไฟล์ อาจใช้เวลาสักครู่) */
  async function setListen(ch) {
    const v = $("pvVideo");
    if (!v || !pv?.url) { listenCh = ch; paintAudio(); return; }
    listenCh = ch;
    paintAudio();
    const t = v.currentTime, playing = !v.paused, token = ++audioToken;
    let url = pv.url;
    if (ch) {
      const b = document.querySelector(`[data-listen="${ch}"]`);
      if (b) b.innerHTML = `<i class="ph-bold ph-spinner ph-spin"></i> ${b.textContent}`;
      try { url = (await api(`/api/reports/${encodeURIComponent(curReport)}/preview/audio`, { method: "POST", body: { ch } })).url; }
      catch (e) {
        if (token === audioToken) { toast(e.message, "bad"); listenCh = null; paintAudio(); if (!v.getAttribute("src")) v.src = pv.url; }
        return;
      }
      if (token !== audioToken) return;
      paintAudio();
    }
    if (v.getAttribute("src") === url) return;
    v.src = url;
    v.addEventListener("loadedmetadata", () => { v.currentTime = t; if (playing) v.play().catch(() => {}); }, { once: true });
  }

  let segTimer = null;
  $("resultBody").addEventListener("input", (e) => {
    if (e.target.id !== "rcPre" && e.target.id !== "rcPost") return;
    clearTimeout(segTimer);
    segTimer = setTimeout(() => {
      loadSegments();
      api("/api/local-settings", { method: "POST", body: { error_shot_pre_roll: +$("rcPre").value, error_shot_post_roll: +$("rcPost").value } }).catch(() => {});
    }, 350);
  });
  $("resultBody").addEventListener("change", (e) => {
    const pk = e.target.closest("[data-pick]");
    if (pk) { pk.checked ? pv.sel.add(+pk.dataset.pick) : pv.sel.delete(+pk.dataset.pick); paintSel(); return; }
    if (e.target.id === "pvAll") { pv.sel = new Set(e.target.checked ? pv.segs.map((x) => x.index) : []); loadSegments(); }
  });
  $("resultBody").addEventListener("keydown", (e) => {
    const sg = e.target.closest(".pv-seg");
    if (sg && (e.key === "Enter" || e.key === " ") && !e.target.closest("[data-pick]")) { e.preventDefault(); seekSeg(+sg.dataset.seg); }
  });
  $("resultBody").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-reveal]");
    if (b && bridge()) { bridge().reveal(b.dataset.reveal); return; }
    if (e.target.closest("[data-pick]")) return;
    const ls = e.target.closest("[data-listen]");
    if (ls) { const ch = ls.dataset.listen ? +ls.dataset.listen : null; if (ch !== listenCh) setListen(ch); return; }
    const sg = e.target.closest("[data-seg]");
    if (sg) { seekSeg(+sg.dataset.seg); return; }
    const tl = e.target.closest("#pvTimeline");
    if (tl && pv?.dur) { const r = tl.getBoundingClientRect(); seekTo(((e.clientX - r.left) / r.width) * pv.dur, false); return; }
    const ev = e.target.closest("[data-at]");
    if (ev) { seekTo(+ev.dataset.at - 1); return; }
    if (e.target.closest("[data-retry]")) {
      try { const r = await api(`/api/jobs/${e.target.closest("[data-retry]").dataset.retry}/retry`, { method: "POST" }); select({ job: r.job.id }); pollJobs(); }
      catch (err) { toast(err.message, "bad"); }
      return;
    }
    if (e.target.closest("#btnExportOpen")) { if (bridge() && pv.folder) bridge().reveal(pv.folder); return; }
    if (e.target.closest("#btnExport") && pv?.sel.size) {
      const btn = $("btnExport"), n = pv.sel.size;
      btn.disabled = true; btn.innerHTML = `<i class="ph-bold ph-spinner ph-spin"></i> กำลัง Export ${n} คลิป…`;
      try {
        const r = await api(`/api/reports/${encodeURIComponent(pv.report)}/export`, { method: "POST",
          body: { indexes: [...pv.sel], pre: +$("rcPre").value, post: +$("rcPost").value } });
        toast(`Export ${r.exported.length} คลิปแล้ว${r.failed.length ? ` · ไม่สำเร็จ ${r.failed.length}` : ""} → ${r.folder}`, r.failed.length ? "warn" : "ok");
        pv.sel.clear();
      } catch (err) { toast(err.message, "bad"); }
      loadSegments();
    }
  });

  // ------------------------------------------------------------------ ประวัติ
  async function loadHistory() {
    const d = await api("/api/reports");
    $("histFolder").textContent = d.folder;
    $("histBody").innerHTML = d.reports.length ? d.reports.map((r) => {
      const st = STATUS[r.status] || STATUS.error;
      return `<tr><td class="mono">${when(r.checked_at)}</td><td title="${esc(r.path)}">${esc(r.filename)}</td>
        <td><span class="sa-pill ${st.cls}"><i class="ph-bold ${st.icon}"></i>${st.text}</span></td><td>${r.alerts}</td>
        <td><button class="btn btn-ghost btn-tiny" data-open="${esc(r.report)}">ดูผล</button></td></tr>`;
    }).join("") : '<tr><td colspan="5" class="text-center empty-table-text">ยังไม่มีผลตรวจ</td></tr>';
  }
  $("histBody").addEventListener("click", (e) => { const b = e.target.closest("[data-open]"); if (b) openReport(b.dataset.open); });
  $("btnHistRefresh").addEventListener("click", loadHistory);

  // ------------------------------------------------------------------ ตั้งค่า: ความละเอียดการตรวจ / QC Format
  const LEVEL = { fail: "ไม่ตรงมาตรฐาน", warn: "ข้อสังเกต", ignore: "ไม่ตรวจ" };
  const fmtVal = (v, unit) => (v === null ? "Auto" : typeof v === "boolean" ? (v ? "เปิด" : "ปิด") : `${v}${unit ? " " + unit : ""}`);
  async function loadLocal() {
    const d = await api("/api/local-settings");
    Q = d;
    $("qWorkers").innerHTML = `<option value="0">Auto (${d.queue_workers_auto} ไฟล์)</option>` + [1, 2, 3, 4].map((n) => `<option value="${n}">${n} ไฟล์</option>`).join("");
    $("qWorkers").value = d.queue_workers; $("qOrder").value = d.queue_order;
    $("lsPre").value = d.error_shot_pre_roll; $("lsPost").value = d.error_shot_post_roll;
    $("lsHeight").value = d.error_shot_height;
    $("lsDir").value = d.error_shots_dir; $("lsDirDefault").textContent = d.error_shots_dir_default;
    $("btnLsBrowse").classList.toggle("hidden", !bridge());
    $("btnLsOpen").classList.toggle("hidden", !bridge());
  }
  $("btnLocalSave").addEventListener("click", async () => {
    try {
      await api("/api/local-settings", { method: "POST", body: {
        error_shot_pre_roll: +$("lsPre").value, error_shot_post_roll: +$("lsPost").value,
        error_shot_height: +$("lsHeight").value, error_shots_dir: $("lsDir").value.trim() } });
      toast("บันทึกแล้ว — มีผลกับไฟล์ที่เริ่มตรวจหลังจากนี้", "ok"); loadLocal();
    } catch (e) { toast(e.message, "bad"); }
  });
  $("btnQueueSave").addEventListener("click", async () => {
    try { await api("/api/local-settings", { method: "POST", body: { queue_workers: +$("qWorkers").value, queue_order: $("qOrder").value } });
      toast("บันทึกแล้ว — มีผลทันที", "ok"); await loadLocal(); lastJobsSig = ""; pollJobs(); }
    catch (e) { toast(e.message, "bad"); }
  });
  $("btnLsBrowse").addEventListener("click", async () => { const d = await bridge()?.pick_folder($("lsDir").value); if (d) $("lsDir").value = d; });
  $("btnLsOpen").addEventListener("click", () => bridge()?.reveal($("lsDir").value));
  $("btnLsDirReset").addEventListener("click", () => { $("lsDir").value = $("lsDirDefault").textContent; });

  async function loadFormat() {
    loadLocal().catch((e) => toast(e.message, "bad"));
    let f;
    try { f = await api("/api/format"); } catch (e) { toast(e.message, "bad"); return; }
    $("fmtCaption").textContent = `เวอร์ชัน ${f.format_version} · จาก ${f.source || "—"} · สร้างเมื่อ ${when(f.generated_at)} — แก้ไขในเครื่องไม่ได้ เปลี่ยนได้ด้วยการอัปเดตเท่านั้น`;
    $("fmtSettings").innerHTML = f.settings.map((s) => `<tr><td>${esc(s.label)}</td><td class="mono">${esc(fmtVal(s.value, s.unit))}</td></tr>`).join("");
    $("fmtRules").innerHTML = f.rules.map((r) => `<tr><td>${esc(r.label)}</td><td><span class="sa-pill ${r.level === "fail" ? "bad" : r.level === "warn" ? "warn" : "dim"}">${LEVEL[r.level]}</span></td></tr>`).join("");
    const mr = f.metadata_rules || {};
    $("fmtMeta").innerHTML = !mr.enabled ? '<tr><td colspan="4" class="dim">ปิดอยู่</td></tr>' : (mr.rules || []).length
      ? mr.rules.map((r) => `<tr><td>${esc(r.name)}</td><td class="mono">${esc(r.field)}</td><td class="mono">${esc(r.op)} ${esc(JSON.stringify(r.value ?? ""))}</td><td>${esc(r.level)}</td></tr>`).join("")
      : '<tr><td colspan="4" class="dim">ไม่มี Rule</td></tr>';
    $("adjGrid").innerHTML = f.adjustable.map((a) => `<div class="set-item ${a.adjusted ? "overridden" : ""}">
      <div class="row"><label for="adj_${a.key}">${esc(a.label)}</label><span class="val">${a.adjusted ? "ปรับแล้ว" : "มาตรฐาน"}</span></div>
      <div class="range-field"><input type="number" class="form-control compact" id="adj_${a.key}" data-key="${a.key}" min="${a.min}" max="${a.max}" step="${a.step}" value="${a.value}"><span class="dim">${esc(a.unit)}</span></div>
      <div class="pref-foot"><span class="dim">มาตรฐาน: <b class="mono">${a.standard} ${esc(a.unit)}</b> · ตั้งได้ ${a.min}–${a.max}</span></div>
      <p class="dim small">${esc(a.help)}</p></div>`).join("");
  }
  $("btnAdjSave").addEventListener("click", async () => {
    const values = {};
    document.querySelectorAll("#adjGrid input[data-key]").forEach((i) => { values[i.dataset.key] = parseFloat(i.value); });
    await api("/api/adjustments", { method: "POST", body: { values } });
    toast("บันทึกแล้ว — มีผลกับไฟล์ที่เริ่มตรวจหลังจากนี้", "ok"); loadFormat();
  });
  $("btnAdjReset").addEventListener("click", async () => { await api("/api/adjustments", { method: "POST", body: { values: {} } }); toast("กลับไปใช้ค่ามาตรฐานแล้ว", "ok"); loadFormat(); });

  // ------------------------------------------------------------------ อัปเดต
  function paintUpdate(u) {
    const any = u && (u.format_update || u.app_update);
    $("updDot").classList.toggle("hidden", !any);
    $("updBanner").classList.toggle("hidden", !any);
    if (!u) return;
    $("updBannerText").textContent = [u.format_update && "มีเกณฑ์ (QC Format) ใหม่จาก Server", u.app_update && `มีแอปเวอร์ชันใหม่ ${u.app_latest.version}`].filter(Boolean).join(" · ");
    $("updFmtState").textContent = u.format_update ? `มีเวอร์ชันใหม่: ${u.format_version}` : "เป็นเวอร์ชันล่าสุดแล้ว";
    $("btnUpdFormat").classList.toggle("hidden", !u.format_update);
    $("updAppState").textContent = u.app_update ? `มีเวอร์ชันใหม่: ${u.app_latest.version} (${(u.app_latest.size / 1048576).toFixed(1)} MB)`
      : u.app_latest ? "เป็นเวอร์ชันล่าสุดแล้ว" : "Server ยังไม่มีตัวติดตั้งสำหรับเครื่องนี้";
    $("btnUpdApp").classList.toggle("hidden", !u.app_update);
    paintDownload(S.download);
  }
  function paintDownload(d) {
    const p = $("updAppProg");
    if (!d) { p.classList.add("hidden"); return; }
    p.classList.remove("hidden");
    p.firstElementChild.style.width = `${d.total ? Math.round((d.done / d.total) * 100) : 0}%`;
    if (d.status === "done") $("updAppState").textContent = `ดาวน์โหลดแล้ว: ${d.path} — ทำตามขั้นตอนของตัวติดตั้ง แล้วเปิดแอปใหม่`;
    if (d.status === "error") $("updAppState").textContent = `ไม่สำเร็จ: ${d.error}`;
    $("btnUpdApp").disabled = d.status === "running";
  }
  $("btnUpdCheck").addEventListener("click", async () => {
    $("updError").classList.add("hidden");
    if (!(await ensureSignin("ตรวจหาอัปเดต"))) return;
    const b = $("btnUpdCheck"); b.disabled = true;
    try { const r = await api("/api/update/check", { method: "POST" }); S.update = r.update; paintUpdate(r.update); toast("ตรวจหาอัปเดตแล้ว", "ok"); }
    catch (e) { $("updError").textContent = e.auth ? `${e.message} — กด “ตรวจหาอัปเดต” อีกครั้งเพื่อ Sign in` : e.message; $("updError").classList.remove("hidden"); }
    finally { b.disabled = false; }
  });
  $("btnUpdFormat").addEventListener("click", async () => {
    if (S.busy && !confirm("ไฟล์ที่กำลังตรวจจะใช้เกณฑ์เดิมจนจบ — อัปเดตเกณฑ์เลยไหม?")) return;
    if (!(await ensureSignin("อัปเดตเกณฑ์"))) return;
    try { const r = await api("/api/update/format", { method: "POST" }); toast(`อัปเดตเกณฑ์เป็น ${r.format.format_version} แล้ว`, "ok"); await refresh(); loadFormat(); }
    catch (e) { toast(e.message, "bad"); }
  });
  $("btnUpdApp").addEventListener("click", async () => {
    if (!(await ensureSignin("ดาวน์โหลดแอปเวอร์ชันใหม่"))) return;
    try {
      await api("/api/update/app", { method: "POST" });
      const t = setInterval(async () => { const s = await api("/api/state"); S.download = s.download; paintDownload(s.download); if (s.download?.status !== "running") clearInterval(t); }, 700);
    } catch (e) { toast(e.message, "bad"); }
  });

  // ปิดหน้าต่างระหว่างตรวจ (เรียกจาก app.py)
  window.qcCloseRequest = (busy) => {
    if (confirm(`กำลังตรวจอยู่ ${busy} ไฟล์ — ปิดโปรแกรมจะยกเลิกงานที่ค้าง`)) bridge()?.quit();
  };

  refresh().then(async () => { await loadWorkspaces(); loadScope(); loadLocal().catch(() => {}); startPoll(); loadFormat(); }).catch((e) => toast(e.message, "bad"));
})();
