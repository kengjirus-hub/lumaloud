/* ============================================================================
   extras.js — Tooltip / คำอธิบายค่า · Folder picker (Browse) · ล้าง Cache ·
               Standard & ค่าที่ใช้ตรวจ (Monitor) · Analytics
   โหลดหลัง session.js / app.js — ทุกส่วนอ่านข้อมูลจาก API เดิม (ไม่ต้องแก้หลังบ้านเพิ่ม)
   ============================================================================ */
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const toast = (m, k) => (window.app ? app.showToast(m, k) : console.log(m));
  const fmtBytes = (b) => {
    if (b === null || b === undefined || isNaN(b)) return "—";
    const u = ["B", "KB", "MB", "GB", "TB"];
    let i = 0, v = +b;
    while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
    return `${v.toFixed(v >= 100 || i === 0 ? 0 : v >= 10 ? 1 : 2)} ${u[i]}`;
  };
  const fmtNum = (n) => (n === null || n === undefined ? "—" : Number(n).toLocaleString("en-US"));
  const fmtSec = (s) => {
    if (s === null || s === undefined) return "—";
    if (s < 60) return `${(+s).toFixed(s < 10 ? 2 : 1)} s`;
    const m = Math.floor(s / 60), r = Math.round(s % 60);
    return m < 60 ? `${m} นาที ${r} s` : `${Math.floor(m / 60)} ชม. ${m % 60} นาที`;
  };
  window.QCfmt = { fmtBytes, fmtNum, fmtSec };

  /* ------------------------------------------------------------------ tooltips
     data-tip="..." บน element ใดก็ได้ + glossary สำหรับค่าที่ระบบสร้างเอง (ไม่ต้องใส่ข้อความคงที่บนหน้า) */
  const GLOSSARY = [
    [".signal-mini-card", (el) => ({
      dispLumaThresh: "พิกเซลที่ความสว่าง Y (0–255) ต่ำกว่าค่านี้ = พิกเซลดำ",
      dispBlackRatio: "สัดส่วนพิกเซลดำในเฟรมที่ถือว่าทั้งเฟรมเป็นจอดำ",
      dispMinBlack: "จอดำต้องต่อเนื่องอย่างน้อยเท่านี้จึงนับเป็นปัญหา (1 เฟรม @25 fps = 0.04 s)",
      dispInstantY: "ค่าความสว่างเฉลี่ยของเฟรมล่าสุดขณะกำลังตรวจ",
    })[el.querySelector(".val")?.id]],
    [".track-chip", () => "A1 Ch3 = Audio Track 1 ช่อง 3 · I = Integrated ความดังเฉลี่ยทั้งรายการ (LUFS) · S = Short-term 3 s (LUFS) · TP = True Peak ยอดคลื่น (dBTP) · LRA = ช่วงความดัง-เบา (LU) — คลิกเพื่อซ่อน/แสดงเส้นกราฟ"],
    ['.seg[data-series="s"]', () => "Short-term: ความดังเฉลี่ยในหน้าต่าง 3 วินาที (EBU R128)"],
    ['.seg[data-series="m"]', () => "Momentary: ความดังเฉลี่ยในหน้าต่าง 400 มิลลิวินาที — ไวต่อเสียงกระชาก"],
    [".mc-tag", (el) => /only/i.test(el.textContent) ? "จบที่ขั้น Metadata — ไม่ได้ตรวจภาพ/เสียง (Metadata ไม่ผ่าน หรือตั้ง on_pass = pass)"
      : "ผล Metadata Pre-check: ✓ ผ่านทุก Rule · ⚠ มีข้อเตือน · ✗ ไม่ผ่าน (จำนวน Rule ที่ไม่ผ่าน)"],
    [".dispo", (el) => el.classList.contains("dim") ? "ผลรอบเก่า — ไฟล์นี้ถูกตรวจใหม่แล้ว"
      : el.classList.contains("warn") ? "Administrator ส่งเข้า passed โดยไม่ตรวจใหม่"
      : el.classList.contains("ok") ? "ไฟล์อยู่ในโฟลเดอร์ passed"
      : el.classList.contains("bad") ? "ไฟล์ถูกแยกไปโฟลเดอร์ failed — แก้แล้วกด Update เพื่อตรวจใหม่" : null],
    [".verdict-chip", (el) => ({ PASSED: "ผ่านทุกเกณฑ์", WARNING: "ผ่าน แต่มีข้อเตือน (ยังแยกเข้า passed)", FAILED: "ไม่ผ่านอย่างน้อย 1 เกณฑ์ — แยกไป failed",
      ERROR: "ตรวจไม่สำเร็จ (ไฟล์เสีย / อ่านไม่ได้)" })[el.textContent.trim()]],
    [".kind", (el) => ({ BLACK: "จอดำ", TRUE_PEAK: "True Peak เกิน", TOO_LOUD: "ดังเกิน (Short-term / Momentary)", TOO_LOW: "เบาเกิน (Short-term)", SILENCE: "ช่วงเสียงเงียบ", PHASE: "เฟสกลับ (Out of Phase)" })[el.className.split("k-")[1]]],
    [".graph-legend span", (el) => ({ 0: "ช่วง Integrated ที่ยอมรับ = เป้า ± Tolerance", 1: "เป้า Integrated", 2: "เส้นเกณฑ์ Short-term สูงสุด",
      3: "ช่วงที่พบจอดำ", 4: "ช่วงที่ True Peak เกินเกณฑ์" })[[...el.parentElement.children].indexOf(el)]],
  ];
  const tipEl = document.createElement("div");
  tipEl.className = "qc-tip hidden";
  tipEl.setAttribute("role", "tooltip");
  document.addEventListener("DOMContentLoaded", () => document.body.appendChild(tipEl));
  const tipFor = (t) => {
    for (let el = t; el && el !== document.body; el = el.parentElement) {
      if (el.dataset && el.dataset.tip) return [el, el.dataset.tip];
      for (const [sel, fn] of GLOSSARY) if (el.matches && el.matches(sel)) { const s = fn(el); if (s) return [el, s]; }
    }
    return [null, null];
  };
  let tipTarget = null;
  const showTip = (e) => {
    const [el, txt] = tipFor(e.target);
    if (!el) { if (tipTarget && !tipTarget.contains(e.target)) hideTip(); return; }
    if (el === tipTarget) return;
    tipTarget = el;
    tipEl.textContent = window.QCi18n ? QCi18n.t(txt) : txt;
    tipEl.classList.remove("hidden");
    place(el);
  };
  const place = (el) => {
    const r = el.getBoundingClientRect(), w = Math.min(340, window.innerWidth - 16);
    if (r.bottom < 0 || r.top > window.innerHeight) { hideTip(); return; }
    tipEl.style.maxWidth = `${w}px`;
    const tr = tipEl.getBoundingClientRect();
    let top = r.top - tr.height - 8;
    if (top < 8) top = r.bottom + 8;
    tipEl.style.top = `${top}px`;
    tipEl.style.left = `${Math.max(8, Math.min(window.innerWidth - tr.width - 8, r.left + r.width / 2 - tr.width / 2))}px`;
  };
  const hideTip = () => { tipTarget = null; tipEl.classList.add("hidden"); };
  document.addEventListener("mouseover", showTip);
  document.addEventListener("focusin", showTip);
  document.addEventListener("focusout", hideTip);
  // ซ่อนเฉพาะเมื่อส่วนที่มี tooltip ถูกเลื่อน (Log / รายการที่เลื่อนเองไม่ทำให้ tooltip หาย)
  document.addEventListener("scroll", () => { if (tipTarget) place(tipTarget); }, true);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") hideTip(); });

  /** คำอธิบายคงที่ใต้หัวการ์ด -> ไอคอน ⓘ (ยกเว้นหมายเหตุ/คำเตือน หรือข้อความที่อัปเดตสด) */
  function captionsToTips(root = document) {
    root.querySelectorAll(".tab-pane .card-caption:not([id]):not([data-keep])").forEach((c) => {
      if (c.querySelector("[id]") || c.closest(".lock-note, .modal-box, .decision-bar") || !c.textContent.trim()) return;
      const head = c.parentElement.querySelector("h3, h4");
      if (!head) return;
      const ico = document.createElement("span");
      ico.className = "tip-ico";
      ico.tabIndex = 0;
      ico.setAttribute("role", "img");
      const src = (window.QCi18n ? QCi18n.source(c) : c.textContent).trim();   // ภาษาไทยต้นฉบับ (i18n แปลให้ตอนแสดง)
      ico.setAttribute("aria-label", src);
      ico.dataset.tip = src;
      ico.innerHTML = '<i class="ph-bold ph-info"></i>';
      head.appendChild(ico);
      c.remove();
    });
  }

  /* ------------------------------------------------------------------ folder picker */
  const FolderPicker = (() => {
    let resolve = null, cur = null;
    async function go(path) {
      const hidden = $("folderHidden").checked ? "&hidden=1" : "";
      const r = await fetch(`/api/fs/browse?path=${encodeURIComponent(path || ".")}${hidden}`);
      const d = await r.json();
      if (!r.ok) { toast(d.error || "เปิดโฟลเดอร์ไม่ได้", "error"); return; }
      cur = d;
      $("folderPath").value = d.path;
      $("folderUp").disabled = !d.parent;
      $("folderMkdir").disabled = !d.writable;
      $("folderRoots").innerHTML = d.roots.map((x) => `<button class="btn btn-ghost btn-tiny" data-p="${esc(x.path)}"><i class="ph-bold ph-hard-drives"></i> ${esc(x.label)}</button>`).join("");
      $("folderList").innerHTML = d.dirs.length
        ? d.dirs.map((x) => `<button class="folder-item" role="option" data-p="${esc(x.path)}"><i class="ph-bold ph-folder"></i> ${esc(x.name)}</button>`).join("")
          + (d.truncated ? '<div class="empty-list-state"><span>แสดง 500 โฟลเดอร์แรก</span></div>' : "")
        : '<div class="empty-list-state"><i class="ph ph-folder-dashed"></i><span>ไม่มีโฟลเดอร์ย่อย</span></div>';
      $("folderChoose").innerHTML = `<i class="ph-bold ph-check"></i> เลือก: ${esc(d.rel)}`;
      document.querySelectorAll("#folderRoots [data-p], #folderList [data-p]").forEach((b) => b.addEventListener("click", () => go(b.dataset.p)));
    }
    function done(v) { $("folderModal").classList.add("hidden"); const r = resolve; resolve = null; if (r) r(v); }
    function init() {
      $("folderUp").addEventListener("click", () => cur && cur.parent && go(cur.parent));
      $("folderGo").addEventListener("click", () => go($("folderPath").value));
      $("folderPath").addEventListener("keydown", (e) => { if (e.key === "Enter") go($("folderPath").value); });
      $("folderHidden").addEventListener("change", () => cur && go(cur.path));
      $("folderCancel").addEventListener("click", () => done(null));
      $("folderChoose").addEventListener("click", () => done(cur ? cur.rel : null));
      $("folderModal").addEventListener("keydown", (e) => { if (e.key === "Escape") done(null); });
      $("folderMkdir").addEventListener("click", async () => {
        const name = $("folderNewName").value.trim();
        if (!name || !cur) return;
        const r = await fetch("/api/fs/mkdir", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: cur.path, name }) });
        const d = await r.json();
        if (!r.ok) { toast(d.error || "สร้างโฟลเดอร์ไม่ได้", "error"); return; }
        $("folderNewName").value = "";
        go(d.path);
      });
    }
    function open(initial, title) {
      if (!(window.QC && QC.can("settings.advanced"))) { toast("เลือกโฟลเดอร์ได้เฉพาะ Administrator", "error"); return Promise.resolve(null); }
      const api = window.pywebview && window.pywebview.api;
      if (api && api.pick_folder) {      // Desktop App: หน้าต่างเลือกโฟลเดอร์ของ OS (เห็น drive / network share ที่ mount)
        return api.pick_folder(initial || "", title || "").then((p) => p || null).catch(() => null);
      }
      $("folderTitle").textContent = title ? `เลือกโฟลเดอร์ — ${title}` : "เลือกโฟลเดอร์";
      $("folderModal").classList.remove("hidden");
      go(initial || ".");
      setTimeout(() => $("folderChoose").focus(), 50);
      return new Promise((r) => { resolve = r; });
    }
    return { init, open };
  })();
  window.FolderPicker = FolderPicker;

  /* ------------------------------------------------------------------ cache */
  window.clearBrowserCache = async () => {
    const ok = await app.confirmDialog("ล้าง cache ของหน้าเว็บบนเครื่องนี้ แล้วโหลดหน้าใหม่?\nค่าส่วนตัวและการ login ไม่หาย", { title: "ล้าง cache หน้าเว็บ" });
    if (!ok) return;
    try { localStorage.clear(); sessionStorage.clear(); } catch (e) { /* ignore */ }
    try { if (window.caches) for (const k of await caches.keys()) await caches.delete(k); } catch (e) { /* ignore */ }
    try { if (navigator.serviceWorker) for (const r of await navigator.serviceWorker.getRegistrations()) await r.unregister(); } catch (e) { /* ignore */ }
    location.replace(`/?_=${Date.now()}`);
  };

  const CacheUI = (() => {
    let cats = [];
    function render() {
      $("cacheTbody").innerHTML = cats.map((c) => `<tr>
        <td><input type="checkbox" class="cache-chk" value="${c.key}" ${c.count ? "" : "disabled"} aria-label="${esc(c.label)}"></td>
        <td><span data-tip="${esc(c.description)}">${esc(c.label)}</span>${c.danger ? ' <span class="adv-tag" data-tip="ลบแล้วกู้คืนไม่ได้">ระวัง</span>' : ""}${c.memory ? ' <span class="scope-tag personal" data-tip="อยู่ในหน่วยความจำ ไม่ใช่ไฟล์บนดิสก์">RAM</span>' : ""}</td>
        <td class="mono">${fmtNum(c.count)}</td><td class="mono" data-tip="${fmtNum(c.bytes)} bytes">${c.memory ? "—" : fmtBytes(c.bytes)}</td></tr>`).join("");
    }
    async function scan() {
      const r = await fetch("/api/maintenance/cache");
      if (!r.ok) return;
      cats = (await r.json()).categories;
      render();
    }
    async function clear() {
      const keys = [...document.querySelectorAll(".cache-chk:checked")].map((c) => c.value);
      if (!keys.length) { toast("เลือกหมวดที่จะล้างก่อน", "info"); return; }
      const sel = cats.filter((c) => keys.includes(c.key));
      const danger = sel.some((c) => c.danger);
      const ok = await app.confirmDialog(`ล้าง ${sel.map((c) => `${c.label} (${fmtNum(c.count)})`).join(", ")}?${danger ? "\n\n⚠ บางหมวดลบแล้วกู้คืนไม่ได้" : ""}`,
        { title: "ล้างไฟล์ Cache", yes: "ล้าง", danger });
      if (!ok) return;
      const r = await fetch("/api/maintenance/cache/clear", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ categories: keys }) });
      const d = await r.json();
      if (!r.ok) { toast(d.error || "ล้างไม่สำเร็จ", "error"); return; }
      cats = d.scan;
      render();
      toast(`ล้างแล้ว — คืนพื้นที่ ${fmtBytes(d.freed_bytes)}`, "success");
      if (keys.includes("finished_jobs") && window.app) { app.pollJobs(); app.fetchFeed(); }
      if (keys.includes("logs") && app.fullTerminal) app.fullTerminal.innerHTML = "";
    }
    function init() {
      if (!QC.can("settings.advanced")) return;
      $("btnCacheScan").addEventListener("click", scan);
      $("btnCacheClear").addEventListener("click", clear);
      document.querySelector('.nav-tab[data-tab="settings"]').addEventListener("click", scan);
      scan();
    }
    return { init, scan };
  })();

  /* ------------------------------------------------------------------ หน่วยเสียง: คำอธิบาย + tooltip อัตโนมัติ */
  const Units = (() => {
    const DESC = {
      LUFS: "LUFS = ความดังที่หูรับรู้ (ถ่วงน้ำหนักแบบ K ตาม EBU R128 / ITU-R BS.1770) — ใช้กับ Integrated / Short-term / Momentary / เสียงเงียบ · เป้าออกอากาศ -23 LUFS",
      LKFS: "LKFS = ชื่อเรียกของ LUFS ในมาตรฐานอเมริกา (ATSC A/85) — ค่าเท่ากัน",
      LU: "LU = ระยะห่างของความดัง (1 LU = 1 dB) ไม่ใช่ระดับ — ใช้กับ Tolerance (±) และ LRA",
      dBTP: "dBTP = ยอดคลื่นจริงหลัง oversample 4× (จับยอดระหว่าง sample ได้) — เกณฑ์ออกอากาศ ≤ -1 dBTP · อ่านได้ ≥ dBFS เสมอ",
      dBFS: "dBFS = ค่า sample ดิบเทียบเพดานดิจิทัล (0 = เต็มสเกล) — ใช้กับ Mono Sum / peak / ยืนยัน digital silence (-120 = ทุก sample เป็น 0) · ตรวจซ้ำด้วย ffmpeg astats ได้",
      corr: "corr = Phase Correlation -1 … +1 (ไม่มีหน่วย) — +1 เฟสตรง (mono) · 0 stereo กว้าง · -1 กลับเฟส (รวม mono แล้วเสียงหาย)",
    };
    const RE = /(^|[^\w-])(LUFS|LKFS|LU|dBTP|dBFS|corr)(?![\w])/g;
    const TAG = /(<\/?[a-zA-Z][^>]*>)/;      // "< 0 dBFS" ไม่ใช่ tag
    /** ใส่ tooltip ให้หน่วยในข้อความ/HTML (แตะเฉพาะส่วนที่เป็นข้อความ ไม่แตะ tag / attribute) */
    function wrap(html) {
      return String(html ?? "").split(TAG).map((seg, i) => i % 2 ? seg            // ส่วนคี่ = tag จริง (<span …>, </b>)
        : seg.replace(RE, (m, pre, u) => `${pre}<span class="unit" data-tip="${esc(DESC[u])}">${u}</span>`)).join("");
    }
    return { DESC, wrap };
  })();
  window.QCUnits = Units;

  /* ------------------------------------------------------------------ Standard & ค่าที่ใช้ตรวจ (Monitor, อ่านอย่างเดียว) */
  const Standards = (() => {
    const DESC = {
      I: "Integrated (Long-term): ความดังเฉลี่ยทั้งรายการตาม ITU-R BS.1770 แบบ gated — ค่าหลักที่ใช้ตัดสินผ่าน/ไม่ผ่าน",
      S: "Short-term: ความดังเฉลี่ยในหน้าต่าง 3 วินาที (เลื่อนทุก 100 ms) — ใช้จับช่วงดัง/เบาเกิน",
      SL: "Short-term ต่ำสุด: ช่วงที่เบากว่าเกณฑ์ (แต่ยังไม่เงียบ) ต่อเนื่องเกินระยะเวลาขั้นต่ำ = เบาเกิน",
      M: "Momentary: ความดังเฉลี่ยในหน้าต่าง 400 ms — ไวต่อเสียงกระชาก",
      TP: "True Peak: ระดับยอดคลื่นจริงหลัง oversample 4× (dBTP) — เกินแล้วอาจ clip ตอนแปลงสัญญาณ",
      LRA: "Loudness Range: ความต่างระหว่างช่วงเบาและดังของรายการ (LU) — แสดงเป็นข้อมูล ไม่ใช้ตัดสิน",
      SIL: "เสียงเงียบ: Momentary ต่ำกว่าเกณฑ์ต่อเนื่องเกินระยะเวลาขั้นต่ำ",
      BLK: "จอดำ: เฟรมที่พิกเซลดำเกินสัดส่วนที่กำหนด ต่อเนื่องเกินระยะเวลาขั้นต่ำ",
      TRK: "Audio Track = audio stream ของไฟล์ · Channel = ช่องภายใน track (รวมทุก track) — เทียบกับจำนวนที่ต้องมี (Auto = ไม่บังคับ)",
      PH: "Phase Correlation ของคู่ L/R: +1 = เฟสตรง (mono), 0 = stereo กว้าง, -1 = กลับเฟส — ทั้งรายการต่ำกว่าเกณฑ์ = Polarity Inverted, ต่อหน้าต่างต่ำกว่าเกณฑ์ต่อเนื่อง = ช่วงเฟสกลับ",
      MONO: "Mono Sum: รวมทุก channel เป็น mono (บวกตรงๆ) แล้วดู peak (dBFS) — ≥ 0 dBFS = จะ clip เมื่อปลายทาง downmix เป็น mono",
    };
    const st = (ok, txt) => ok === null ? `<span class="verdict-chip idle">${txt || "ข้อมูล"}</span>`
      : `<span class="verdict-chip ${ok === "warn" ? "warn" : ok ? "ok" : "bad"}">${txt || (ok === "warn" ? "เตือน" : ok ? "ผ่าน" : "ไม่ผ่าน")}</span>`;
    const lu = (v) => (v === null || v === undefined || v <= -69.9 ? "—" : (+v).toFixed(1));
    const f1 = (v) => (v === null || v === undefined || v === "" ? "—" : (+v).toFixed(1));
    const presetName = (s, presets) => {
      for (const p of Object.values(presets || {})) {
        const ks = Object.keys(p.settings || {});
        if (ks.length && ks.every((k) => !(k in s) || s[k] === p.settings[k])) return p.name;
      }
      const params = ((window.app && app.schema) || {}).params || [];
      if (params.length && params.filter((p) => p.scope === "qc" && p.level !== "personal" && p.group !== "rules").every((p) => !(p.key in s) || s[p.key] === p.default))
        return "ค่าเริ่มต้นระบบ";
      return "Custom";
    };
    function row(k, name, win, measured, limit, status) {
      return { k, h: `<tr><td><span data-tip="${esc(DESC[k])}">${name}</span></td><td class="dim">${win}</td><td class="mono">${Units.wrap(measured)}</td><td class="mono">${Units.wrap(limit)}</td><td>${status}</td></tr>` };
    }
    // จัดกลุ่มตามชนิดการวัด — ค่าในกลุ่มเดียวกันใช้สเกลเดียวกัน เทียบกันได้ · ข้ามกลุ่มเทียบกันตรงๆ ไม่ได้
    const GROUPS = [
      ["ความดัง", "LUFS / LU", "ฟังแล้วดังแค่ไหน — ค่าตัดสินหลักคือ Integrated", ["I", "S", "SL", "M", "LRA", "SIL"]],
      ["ยอดคลื่น", "dBTP / dBFS", "สัญญาณชนเพดานหรือยัง — คนละเรื่องกับความดัง", ["TP", "MONO"]],
      ["เฟส", "corr", "ช่องซ้าย/ขวาสัมพันธ์กันแค่ไหน", ["PH"]],
      ["ภาพ / โครงสร้างไฟล์", "", "", ["BLK", "TRK"]],
    ];
    function grouped(list) {
      const by = Object.fromEntries(list.map((r) => [r.k, r.h]));
      return GROUPS.map(([name, units, hint, keys]) => {
        const body = keys.filter((k) => by[k]).map((k) => by[k]).join("");
        return body ? `<tr class="std-grp"><td colspan="5"><b>${name}</b>${units ? ` <span class="std-grp-u">${Units.wrap(units)}</span>` : ""}${hint ? ` <span class="dim">— ${hint}</span>` : ""}</td></tr>${body}` : "";
      }).join("");
    }
    function rows(s, data) {
      const sm = data.summary || {}, tr = data.tracks || [], live = data.live, skip = data.metaOnly;
      const lbl = window.app && app.labelMap && !live ? app.labelMap(tr) : {};
      const name = (t) => t.w || lbl[t.track_index] || `Ch${t.track_index + 1}`;
      const per = (f) => tr.length ? tr.map((t) => `${name(t)} ${lu(f(t))}`).join(" · ") : "—";
      const maxOf = (f) => { const v = tr.map(f).filter((x) => x !== null && x !== undefined && x > -69.9); return v.length ? Math.max(...v) : null; };
      const alerts = (type, meter) => tr.reduce((n, t) => n + (t.volume_alerts || []).filter((a) => a.type === type && (!meter || (a.meter || "S") === meter)).length, 0);
      const no = skip ? st(null, "ไม่ได้ตรวจ") : live ? st(null, "กำลังวัด") : null;
      const dur = s.loudness_alert_min_duration;
      // สถานะตามกฎ Pass/Fail ที่ใช้ตอนตรวจ (fail = ไม่ผ่าน, warn = เตือน, ignore = ไม่นำมาตัดสิน)
      const rs = (key, hit, txt) => {
        if (!hit) return st(true, txt);
        const lv = window.app && app.ruleLevel ? app.ruleLevel(sm, key) : "fail";
        return lv === "ignore" ? st(null, "ไม่นำมาตัดสิน") : st(lv === "warn" ? "warn" : false, txt);
      };
      const out = [];
      out.push(row("I", "Integrated (Long-term)", "ทั้งรายการ", skip ? "—" : per((t) => t.integrated_lufs ?? t.i),
        `${f1(s.loudness_target_lufs)} ±${f1(s.loudness_tolerance_lu)} LUFS`, no || rs("loudness", sm.has_loudness_out_of_spec)));
      out.push(row("S", "Short-term สูงสุด", "3 s", skip ? "—" : live ? per((t) => t.s) : `${lu(maxOf((t) => t.max_short_term_lufs))} LUFS`,
        `≤ ${f1(s.short_term_high_lufs)} LUFS · ≥ ${dur} s`, no || rs("too_loud", alerts("TOO_LOUD", "S"), alerts("TOO_LOUD", "S") ? `ดังเกิน ${alerts("TOO_LOUD", "S")} ช่วง` : "")));
      out.push(row("SL", "Short-term ต่ำสุด", "3 s", skip || live ? "—" : `${alerts("TOO_LOW")} ช่วง`,
        `≥ ${f1(s.short_term_low_lufs)} LUFS · ≥ ${dur} s`, no || rs("too_low", alerts("TOO_LOW"), alerts("TOO_LOW") ? `เบาเกิน ${alerts("TOO_LOW")} ช่วง` : "")));
      out.push(row("M", "Momentary สูงสุด", "400 ms", skip || live ? "—" : `${lu(maxOf((t) => t.max_momentary_lufs))} LUFS`,
        +s.momentary_max_lufs === 0 ? "ปิดการตรวจ" : `≤ ${f1(s.momentary_max_lufs)} LUFS`,
        no || (+s.momentary_max_lufs === 0 ? st(null, "ไม่ตรวจ") : rs("too_loud", alerts("TOO_LOUD", "M")))));
      out.push(row("TP", "True Peak", "4× oversample", skip || live ? "—" : `${lu(maxOf((t) => t.true_peak_dbtp))} dBTP`,
        `≤ ${f1(s.true_peak_max_dbtp)} dBTP`, no || rs("true_peak", sm.has_true_peak_over)));
      out.push(row("LRA", "Loudness Range", "ทั้งรายการ", skip || live ? "—" : per((t) => t.lra_lu).replace(/(-?\d+\.\d)/g, "$1 LU"), "—", st(null)));
      out.push(row("MONO", "Mono Sum Peak", "รวมทุก Track", skip || live || sm.mono_sum_peak_dbfs === undefined ? "—" : `${f1(sm.mono_sum_peak_dbfs)} dBFS`,
        "< 0 dBFS", no || rs("mono_clip", sm.mono_sum_would_clip)));
      const ph = data.phase || {}, phPairs = ph.pairs || [];
      const fc = (v) => (v === null || v === undefined ? "—" : `${v >= 0 ? "+" : ""}${(+v).toFixed(2)}`);
      out.push(row("PH", "Phase / Polarity", `${f1(s.phase_window_sec ?? 0.4)} s`,
        skip || live ? "—" : (phPairs.length ? [phPairs.filter((p) => p.status !== "no_signal").map((p) => `${p.label} ${fc(p.correlation)}`).join(" · "),
          phPairs.some((p) => p.status === "no_signal") ? `${phPairs.filter((p) => p.status === "no_signal").length} คู่ไม่มีสัญญาณ` : ""].filter(Boolean).join(" · ") : "—"),
        s.phase_check_enabled === false ? "ปิดการตรวจ" : `corr > ${f1(s.phase_invert_threshold ?? -0.5)} · ช่วง < ${f1(s.phase_out_threshold ?? -0.3)} ≥ ${s.phase_min_duration ?? 1} s`,
        no || (s.phase_check_enabled === false || !phPairs.length ? st(null, "ไม่ตรวจ")
          : sm.has_phase_inverted ? rs("phase_inverted", true, "กลับเฟส") : rs("phase_out", sm.has_out_of_phase, sm.has_out_of_phase ? "มีช่วงเฟสกลับ" : ""))));
      const sil = tr.reduce((n, t) => n + (t.silence_periods || []).length, 0);
      const sg = window.app && app.silenceGroups && !live && !skip ? app.silenceGroups(sm, tr) : [];
      const sgTxt = sg.map((g) => g.whole ? `A${g.stream_no} ทั้ง track` : `A${g.stream_no} Ch ${app.fmtSpan(g.silent_channels)} ว่าง`).join(" · ");
      out.push(row("SIL", "เสียงเงียบ", "Momentary", skip || live ? "—" : `${sil} ช่วง${sgTxt ? ` · ${sgTxt}` : ""}`,
        `< ${f1(s.silence_threshold_lufs)} LUFS · ≥ ${s.min_silence_duration} s`,
        no || (sg.some((g) => g.whole) ? rs("silent_track", true, "Audio Track ไม่มีเสียง")
          : sg.length ? rs("silent_channel", true, "Channel ว่าง") : rs("silence", sm.has_silence))));
      out.push(row("BLK", "จอดำ", "ต่อเฟรม", skip || live ? "—" : `${(data.blacks || []).length} ช่วง`,
        `Y ≤ ${s.luma_black_threshold} · ≥ ${Math.round(s.min_black_pixel_ratio * 100)}% pixel · ≥ ${s.min_black_duration} s`, no || rs("black", sm.has_black_frames)));
      const want = [s.expected_audio_tracks ? `${s.expected_audio_tracks} track` : "", s.expected_audio_channels ? `${s.expected_audio_channels} ch` : ""].filter(Boolean).join(" · ");
      out.push(row("TRK", "Audio Track / Channel", "ทั้งไฟล์", skip ? "—" : live ? `${tr.length} ch` : (window.app ? app.layoutText(tr) : `${tr.length} ch`),
        want ? `= ${want}` : "Auto (ไม่บังคับ)", no || rs("track_mismatch", sm.has_audio_track_mismatch)));
      return grouped(out);
    }
    function render(result, presets) {
      const card = $("stdCard");
      const s = Object.keys(result.settings_used || {}).length ? result.settings_used : (window.app ? app.currentSettings : {});
      if (!s || s.loudness_target_lufs === undefined) { card.classList.add("hidden"); return; }
      card.classList.remove("hidden");
      $("stdPreset").textContent = `Standard: ${presetName(s, presets)}${result.settings_used ? "" : " (ค่าปัจจุบัน)"}`;
      $("stdTbody").innerHTML = rows(s, { summary: result.summary_status, tracks: (result.audio_tracks_stats || []).filter((t) => "integrated_lufs" in t || t.is_silent_track),
        blacks: result.black_periods, phase: result.phase_check, metaOnly: !!(result.summary_status || {}).metadata_only });
    }
    function renderLive(job, settings, presets) {
      const card = $("stdCard");
      if (!settings || settings.loudness_target_lufs === undefined) { card.classList.add("hidden"); return; }
      card.classList.remove("hidden");
      $("stdPreset").textContent = `Standard: ${presetName(settings, presets)} (เกณฑ์ปัจจุบัน)`;
      const tracks = Object.entries(job.audio_lufs || {}).map(([i, v]) => ({ track_index: +i, i: v.i, s: v.s, w: v.w }));
      $("stdTbody").innerHTML = rows(settings, { tracks, live: true });
    }
    return { render, renderLive };
  })();
  window.Standards = Standards;

  /* ------------------------------------------------------------------ Analytics (Sci-Fi HUD) */
  const AnalyticsUI = (() => {
    let timer = null, clock = null, busy = false, last = null;
    const NS = "http://www.w3.org/2000/svg";
    const P = (x, y) => `${x.toFixed(2)},${y.toFixed(2)}`;
    const polar = (cx, cy, r, a) => [cx + r * Math.cos(a), cy + r * Math.sin(a)];
    const nice = (v, min = 1) => { v = Math.max(min, v || 0); const e = 10 ** Math.floor(Math.log10(v)); for (const m of [1, 2, 2.5, 5, 10]) if (m * e >= v) return m * e; return 10 * e; };
    const sector = (cx, cy, r0, r1, a0, a1) => {
      const [x0, y0] = polar(cx, cy, r1, a0), [x1, y1] = polar(cx, cy, r1, a1), [x2, y2] = polar(cx, cy, r0, a1), [x3, y3] = polar(cx, cy, r0, a0);
      const lg = a1 - a0 > Math.PI ? 1 : 0;
      return `M${P(x0, y0)}A${r1},${r1} 0 ${lg} 1 ${P(x1, y1)}L${P(x2, y2)}A${r0},${r0} 0 ${lg} 0 ${P(x3, y3)}Z`;
    };

    function gauge(t) {
      const cx = 150, cy = 150, r = 112, C = 2 * Math.PI * r;
      const runs = t.runs || 0, fo = runs ? t.success_runs / runs : 0, fb = runs ? t.failed_runs / runs : 0;
      let ticks = "";
      for (let i = 0; i < 60; i++) {
        const a = (i / 60) * 2 * Math.PI - Math.PI / 2, major = i % 5 === 0;
        const [x0, y0] = polar(cx, cy, major ? 128 : 132, a), [x1, y1] = polar(cx, cy, 138, a);
        ticks += `<line class="g-tick${major ? " major" : ""}" x1="${x0}" y1="${y0}" x2="${x1}" y2="${y1}" stroke-width="${major ? 2 : 1}"/>`;
      }
      const rate = t.success_rate === null ? "—" : t.success_rate.toFixed(t.success_rate % 1 ? 1 : 0);
      return `<svg viewBox="0 0 300 300" aria-hidden="true">
        <circle class="g-orbit" cx="150" cy="150" r="146" stroke-width="1"/>
        <circle class="g-orbit rev" cx="150" cy="150" r="94" stroke-width="2"/>
        ${ticks}
        <circle class="g-track" cx="150" cy="150" r="${r}" stroke-width="16"/>
        <circle class="g-ok" cx="150" cy="150" r="${r}" stroke-width="16" stroke-dasharray="${C * fo} ${C}" transform="rotate(-90 150 150)"/>
        <circle class="g-bad" cx="150" cy="150" r="${r}" stroke-width="16" stroke-dasharray="${C * fb} ${C}" stroke-dashoffset="${-C * fo}" transform="rotate(-90 150 150)"/>
        <text class="g-val" x="150" y="152" text-anchor="middle">${rate}<tspan class="g-unit" dx="4">${rate === "—" ? "" : "%"}</tspan></text>
        <text class="g-cap" x="150" y="182" text-anchor="middle">SUCCESS RATE</text>
        <text class="g-cap" x="150" y="200" text-anchor="middle">${fmtNum(runs)} RUNS</text>
      </svg>`;
    }

    function radial(hours, peak) {
      const cx = 180, cy = 180, r0 = 64, span = 96, gap = 0.012;
      const max = Math.max(1, ...hours.map((h) => h.ok + h.bad));
      let seg = "", lbl = "";
      hours.forEach((h, i) => {
        const a0 = (i / 24) * 2 * Math.PI - Math.PI / 2 + gap, a1 = ((i + 1) / 24) * 2 * Math.PI - Math.PI / 2 - gap;
        const lo = (h.ok / max) * span, lb = (h.bad / max) * span;
        const tip = `${String(h.hour).padStart(2, "0")}:00–${String(h.hour).padStart(2, "0")}:59 · Success ${h.ok} · Failed ${h.bad}`;
        seg += `<g class="r-seg${h.hour === peak && max > 0 && (h.ok + h.bad) ? " peak" : ""}" data-tip="${esc(tip)}">
          <path class="r-ring" d="${sector(cx, cy, r0, r0 + span, a0, a1)}" fill="rgba(var(--ink-rgb),.035)"/>
          ${lo ? `<path class="r-ok" d="${sector(cx, cy, r0, r0 + lo, a0, a1)}"/>` : ""}
          ${lb ? `<path class="r-bad" d="${sector(cx, cy, r0 + lo, r0 + lo + lb, a0, a1)}"/>` : ""}</g>`;
        if (i % 3 === 0) {
          const [x, y] = polar(cx, cy, r0 + span + 16, (i / 24) * 2 * Math.PI - Math.PI / 2);
          lbl += `<text class="r-lbl" x="${x}" y="${y + 4}" text-anchor="middle">${String(i).padStart(2, "0")}</text>`;
        }
      });
      return `<svg viewBox="0 0 360 360" aria-label="Traffic 24h">
        <circle class="r-ring" cx="${cx}" cy="${cy}" r="${r0 - 6}" stroke-width="1"/>
        <circle class="r-ring" cx="${cx}" cy="${cy}" r="${r0 + span + 4}" stroke-width="1" stroke-dasharray="2 6"/>
        ${seg}${lbl}
        <text class="r-center" x="${cx}" y="${cy + 6}" text-anchor="middle">${peak === null ? "--" : String(peak).padStart(2, "0") + ":00"}</text>
        <text class="r-sub" x="${cx}" y="${cy + 26}" text-anchor="middle">PEAK HOUR</text>
      </svg><div class="an-legend"><span><b class="ok"></b>Success</span><span><b class="bad"></b>Failed / Error</span><span>MAX ${fmtNum(max)} / HR</span></div>`;
    }

    function timeline(days) {
      const W = 1000, H = 330, L = 40, B = 26, T = 12, R = 8, iw = W - L - R, ih = H - T - B;
      const stepY = Math.max(1, Math.ceil(nice(Math.max(1, ...days.map((d) => d.ok + d.bad)) / 4)));   // ขั้นละจำนวนเต็ม
      const max = stepY * 4;
      const n = days.length, bw = iw / n, step = Math.ceil(n / 10);
      let g = "", bars = "", ax = "", pts = [];
      for (let k = 0; k <= 4; k++) {
        const y = T + ih - (ih * k) / 4;
        g += `<line class="t-grid" x1="${L}" y1="${y}" x2="${W - R}" y2="${y}"/><text class="t-axis" x="${L - 8}" y="${y + 4}" text-anchor="end">${fmtNum(stepY * k)}</text>`;
      }
      days.forEach((d, i) => {
        const x = L + i * bw, w = Math.max(1.5, bw * 0.64), ok = (d.ok / max) * ih, bad = (d.bad / max) * ih;
        bars += `<g class="t-col" data-tip="${esc(`${d.date} · Success ${d.ok} · Failed ${d.bad}`)}">
          <rect x="${x}" y="${T}" width="${bw}" height="${ih}" fill="transparent"/>
          <rect class="t-ok" x="${x + (bw - w) / 2}" y="${T + ih - ok}" width="${w}" height="${ok}"/>
          <rect class="t-bad" x="${x + (bw - w) / 2}" y="${T + ih - ok - bad}" width="${w}" height="${bad}"/></g>`;
        pts.push([x + bw / 2, T + ih - ((d.ok + d.bad) / max) * ih]);
        if (i % step === 0) ax += `<text class="t-axis" x="${x + bw / 2}" y="${H - 6}" text-anchor="middle">${d.date.slice(5)}</text>`;
      });
      const line = pts.map(([x, y]) => P(x, y)).join(" ");
      const area = pts.length ? `M${P(pts[0][0], T + ih)} L${line.replace(/ /g, " L")} L${P(pts[pts.length - 1][0], T + ih)}Z` : "";
      return `<svg viewBox="0 0 ${W} ${H}" aria-label="Traffic timeline">
        <defs><linearGradient id="tFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="var(--hud-a)" stop-opacity=".25"/><stop offset="1" stop-color="var(--hud-a)" stop-opacity="0"/></linearGradient></defs>
        ${g}<path class="t-area" d="${area}"/>${bars}<polyline class="t-line" points="${line}"/>${ax}
      </svg><div class="an-legend"><span><b class="ok"></b>Success</span><span><b class="bad"></b>Failed / Error</span><span><b class="line"></b>Total</span></div>`;
    }

    function arc(label, value, max, unit, color, tip, shown) {
      const r = 80, cx = 100, cy = 100, L = Math.PI * r, f = value ? Math.min(1, value / max) : 0;
      return `<div class="an-arc" data-tip="${esc(tip)}"><svg viewBox="0 0 200 118" aria-hidden="true">
        <path class="a-track" d="M20,100 A80,80 0 0 1 180,100" stroke-width="12"/>
        <path class="a-val" d="M20,100 A80,80 0 0 1 180,100" stroke-width="12" stroke="${color}" style="color:${color}" stroke-dasharray="${L * f} ${L}"/>
        <text class="a-num" x="${cx}" y="${cy - 8}" text-anchor="middle">${shown}</text>
        <text class="a-unit" x="${cx}" y="${cy + 12}" text-anchor="middle">${unit}</text>
        <text class="a-unit" x="20" y="116" text-anchor="middle">0</text><text class="a-unit" x="180" y="116" text-anchor="middle">${max}</text>
      </svg><div class="a-cap">${esc(label)}</div></div>`;
    }

    function bars(list, cls) {
      const max = Math.max(0, ...list.map((x) => x.count));
      if (!list.length) return '<div class="an-empty"><i class="ph ph-check-circle"></i><span>ยังไม่มีข้อมูล</span></div>';
      const w = (n) => (max ? (n / max) * 100 : 0);
      return list.map((x) => {
        const split = cls === "issues" && x.fail !== undefined;   // แยก Fail (แดง) / Warning (เหลือง) ตามกฎ Pass/Fail
        const tip = split ? `${x.label}: ${fmtNum(x.count)} ครั้ง (Fail ${fmtNum(x.fail)} · Warning ${fmtNum(x.warn)})` : `${x.label}: ${fmtNum(x.count)} ครั้ง`;
        const track = split
          ? `<span class="seg-fail" style="width:${w(x.fail)}%"></span><span class="seg-warn" style="left:${w(x.fail)}%;width:${w(x.warn)}%"></span>`
          : `<span style="width:${w(x.count)}%"></span>`;
        return `<div class="an-bar" data-tip="${esc(tip)}">
        <span class="an-bar-label"${cls === "users" ? " data-no-i18n" : ""}>${esc(x.label)}</span>
        <span class="an-bar-track">${track}</span>
        <span class="an-bar-val">${fmtNum(x.count)}</span></div>`;
      }).join("");
    }

    function kpi(i, label, value, tip, cls = "", share = null) {
      return `<div class="hud an-kpi ${cls}" style="--i:${i}" data-tip="${esc(tip)}"><span class="an-kpi-code">K-${String(i).padStart(2, "0")}</span>
        <span class="an-kpi-label">${esc(label)}</span><span class="an-kpi-val">${value}</span>
        ${share !== null ? `<span class="an-kpi-bar"><span style="width:${Math.max(0, Math.min(100, share))}%"></span></span>` : ""}</div>`;
    }

    function render(d) {
      last = d;
      const t = d.totals, p = d.performance, tr = d.traffic, files = Math.max(1, t.files);
      $("anSubtitle").textContent = `${d.days}D WINDOW · SYNC ${new Date(d.generated_at * 1000).toLocaleTimeString(window.QCi18n ? QCi18n.locale() : "th-TH")}`;
      $("anLive").classList.toggle("busy", d.live.running + d.live.queued > 0);
      $("anGauge").innerHTML = gauge(t);
      $("anCoreLegend").innerHTML = [["Success", t.success_runs, "var(--hud-ok)"], ["Failed", t.failed_runs, "var(--hud-bad)"],
        ["Files OK", t.files_success, "var(--hud-ok)"], ["Files fail", t.files_failed, "var(--hud-bad)"]]
        .map(([l, v, c]) => `<div style="--c:${c}"><span>${l}</span><b>${fmtNum(v)}</b></div>`).join("");
      let k = 0;
      $("anKpis").innerHTML = [
        kpi(++k, "ตรวจทั้งหมด", fmtNum(t.runs), "จำนวนครั้งที่ตรวจ (รวมการตรวจซ้ำ / Update)"),
        kpi(++k, "ไฟล์", fmtNum(t.files), "จำนวนไฟล์ไม่ซ้ำชื่อ (นับผลล่าสุดของแต่ละไฟล์)"),
        kpi(++k, "Success", fmtNum(t.files_success), "ไฟล์ที่ผลล่าสุดผ่าน (PASSED / WARNING) หรือถูก Force เข้า passed", "ok", (t.files_success / files) * 100),
        kpi(++k, "Failed", fmtNum(t.files_failed), "ไฟล์ที่ผลล่าสุดยังไม่ผ่าน และยังไม่ถูก Force — ค้างอยู่ใน failed", "bad", (t.files_failed / files) * 100),
        kpi(++k, "อัตราผ่าน", t.success_rate === null ? "—" : `${t.success_rate}%`, "สัดส่วนการตรวจที่ผ่าน ต่อการตรวจทั้งหมดในช่วงเวลา", "", t.success_rate),
        kpi(++k, "ผ่านรอบแรก", fmtNum(t.first_pass_files), "ไฟล์ที่ผลล่าสุดผ่านโดยไม่ต้อง Force", "ok", (t.first_pass_files / files) * 100),
        kpi(++k, "WARNING", fmtNum(t.warning), "ผ่าน แต่มีข้อเตือน (ยังแยกเข้า passed)", t.warning ? "warn" : ""),
        kpi(++k, "ERROR", fmtNum(t.error), "ตรวจไม่สำเร็จ — ไฟล์เสียหรืออ่านไม่ได้", t.error ? "bad" : ""),
        kpi(++k, "Metadata only", fmtNum(t.metadata_only), "จบที่ขั้น Metadata (ไม่ผ่าน Rule หรือ on_pass = pass) — ไม่ได้ตรวจภาพ/เสียง"),
        kpi(++k, "Auto", fmtNum(t.auto_runs), "ตรวจจากโหมด Auto (Loop เฝ้าโฟลเดอร์)"),
        kpi(++k, "Update", fmtNum(t.updates), "จำนวนครั้งที่กด Update เพื่อตรวจใหม่"),
        kpi(++k, "Force", fmtNum(t.forced), "จำนวนครั้งที่ Administrator Force เข้า passed", t.forced ? "warn" : ""),
        kpi(++k, "กำลังตรวจ / รอคิว", `${d.live.running}/${d.live.queued}`, `ตอนนี้ · ตรวจพร้อมกันได้สูงสุด ${d.live.max_workers} ไฟล์`, d.live.running ? "warn" : ""),
        kpi(++k, "ช่วงพีค", tr.peak_hour === null ? "—" : `${String(tr.peak_hour).padStart(2, "0")}:00`, "ชั่วโมงที่มีงานเข้ามากที่สุด"),
        kpi(++k, "เฉลี่ยต่อวัน", fmtNum(tr.per_day_avg), "จำนวนการตรวจเฉลี่ยต่อวัน"),
      ].join("");
      $("anByHour").innerHTML = radial(tr.by_hour, tr.peak_hour);
      $("anByDay").innerHTML = timeline(tr.by_day);
      const mbps = p.bytes_per_sec ? p.bytes_per_sec / 1048576 : 0;
      $("anArcs").innerHTML = p.samples ? [
        arc("Throughput", mbps, nice(mbps * 1.4), "MB/s", "var(--hud-a)", `${fmtNum(p.bytes_per_sec)} bytes/s · ${fmtNum(p.bytes_per_min)} bytes/min`, mbps >= 100 ? mbps.toFixed(0) : mbps.toFixed(1)),
        arc("Realtime ×", p.avg_realtime_factor || 0, nice((p.avg_realtime_factor || 0) * 1.4, 10), "× REALTIME", "var(--hud-ok)",
          "ความยาววิดีโอ ÷ เวลาตรวจ — 4× = ไฟล์ 1 ชม. ตรวจเสร็จใน 15 นาที", p.avg_realtime_factor ? p.avg_realtime_factor.toFixed(1) : "—"),
        arc("Avg / file", p.avg_elapsed_sec || 0, nice((p.p95_elapsed_sec || p.avg_elapsed_sec || 1) * 1.2), "SECONDS", "var(--hud-b)",
          "เวลาประมวลผลเฉลี่ย (ไม่รวมเวลารอคิว)", p.avg_elapsed_sec >= 100 ? p.avg_elapsed_sec.toFixed(0) : (p.avg_elapsed_sec || 0).toFixed(2)),
      ].join("") : "";
      const pc = (label, v, tip) => `<div class="an-pc" data-tip="${esc(tip)}"><span>${esc(label)}</span><i></i><b>${v}</b></div>`;
      $("anPerf").innerHTML = p.samples ? [
        pc("เวลาเฉลี่ยต่อไฟล์", fmtSec(p.avg_elapsed_sec), "เวลาประมวลผลเฉลี่ย (ไม่รวมเวลารอคิว)"),
        pc("Median / P95", `${fmtSec(p.median_elapsed_sec)} / ${fmtSec(p.p95_elapsed_sec)}`, "ครึ่งหนึ่งของงานเสร็จภายใน Median · 95% เสร็จภายใน P95"),
        pc("Throughput (bytes/s)", `${fmtBytes(p.bytes_per_sec)}/s`, `${fmtNum(p.bytes_per_sec)} bytes ต่อวินาที — ขนาดไฟล์รวม ÷ เวลาประมวลผลรวม`),
        pc("Throughput (bytes/min)", `${fmtBytes(p.bytes_per_min)}/min`, `${fmtNum(p.bytes_per_min)} bytes ต่อนาที`),
        pc("Full QC (bytes/s)", p.full_qc_bytes_per_sec ? `${fmtBytes(p.full_qc_bytes_per_sec)}/s` : "—", "เฉพาะงานที่ตรวจภาพ/เสียงครบ (ไม่รวม Metadata only)"),
        pc("เร็วกว่าเวลาจริง", p.avg_realtime_factor ? `${p.avg_realtime_factor}×` : "—", "ความยาววิดีโอ ÷ เวลาตรวจ — 4× = ไฟล์ 1 ชม. ตรวจเสร็จใน 15 นาที"),
        pc("รอคิวเฉลี่ย", fmtSec(p.avg_queue_wait_sec), "เวลาตั้งแต่เข้าคิวจนเริ่มตรวจ"),
        pc("Metadata only เฉลี่ย", fmtSec(p.avg_metadata_only_sec), "เวลาของงานที่จบที่ขั้น Metadata"),
        pc("ข้อมูลที่ตรวจรวม", fmtBytes(p.total_bytes), `${fmtNum(p.total_bytes)} bytes`),
        pc("ความยาววิดีโอรวม", fmtSec(p.total_media_sec), "ผลรวมความยาวไฟล์ที่ตรวจ"),
        pc("ขนาดไฟล์เฉลี่ย", fmtBytes(p.avg_file_bytes), `${fmtNum(p.avg_file_bytes)} bytes`),
        pc("จำนวนตัวอย่าง", fmtNum(p.samples), "รายงานที่มีสถิติเวลา (ตรวจด้วยเวอร์ชันนี้ขึ้นไป)"),
      ].join("") : `<div class="an-empty"><i class="ph ph-gauge"></i><span>ยังไม่มีสถิติความเร็ว — รายงานเก่าไม่มีข้อมูลเวลา จะเริ่มนับเมื่อมีการตรวจครั้งถัดไป · ข้อมูลที่ตรวจรวม ${fmtBytes(p.total_bytes)} · วิดีโอรวม ${fmtSec(p.total_media_sec)}</span></div>`;
      $("anIssues").className = "an-bars issues";
      $("anIssues").innerHTML = bars(d.issues, "issues");
      $("anSubmitters").innerHTML = bars(d.submitters.map((x) => ({ label: x.name, count: x.count })), "users");
      $("anRecent").innerHTML = d.recent_failures.length ? d.recent_failures.map((r) => `
        <button class="an-ev" data-rep="${esc(r.report)}">
          <span class="ts">${new Date(r.time * 1000).toLocaleString(window.QCi18n ? QCi18n.locale() : "th-TH", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" })}</span>
          <span class="tag ${r.forced ? "forced" : r.superseded ? "old" : ""}" title="${r.forced ? "ถูก Force เข้า passed แล้ว" : r.superseded ? "ตรวจใหม่แล้ว (รอบเก่า)" : ""}">${r.forced ? "⚡ FORCED" : esc(r.verdict)}</span>
          <span class="fn"><span data-no-i18n>${esc(r.filename)}</span><small>${esc(r.issues.join(" · "))}</small></span>
          <i class="ph-bold ph-arrow-up-right go"></i></button>`).join("")
        : '<div class="empty-list-state"><i class="ph ph-check-circle"></i><span>ไม่มีไฟล์ไม่ผ่านในช่วงนี้</span></div>';
      document.querySelectorAll(".an-ev").forEach((b) => b.addEventListener("click", () => app.viewReport(b.dataset.rep)));
    }

    async function load() {
      if (busy) return;
      busy = true;
      $("btnAnRefresh").classList.add("spin");
      try {
        const r = await fetch(`/api/analytics?days=${$("anDays").value}`);
        if (r.ok) render(await r.json());
      } catch (e) { /* offline */ } finally { busy = false; $("btnAnRefresh").classList.remove("spin"); }
    }

    function tick() {
      const c = $("anClock");
      if (c) c.textContent = new Date().toLocaleTimeString(window.QCi18n ? QCi18n.locale() : "th-TH", { hour12: false });
    }

    function init() {
      if (!QC.can("qc.view")) return;
      $("anRange").querySelectorAll("[data-days]").forEach((b) => b.addEventListener("click", () => {
        $("anRange").querySelectorAll("[data-days]").forEach((x) => { x.classList.toggle("active", x === b); x.setAttribute("aria-checked", String(x === b)); });
        $("anDays").value = b.dataset.days;
        load();
      }));
      $("btnAnRefresh").addEventListener("click", load);
      document.addEventListener("qc:lang", () => { if (last) render(last); });
      timer = setInterval(() => { if ($("tab-analytics").classList.contains("active")) load(); }, 30000);
      clock = setInterval(() => { if ($("tab-analytics").classList.contains("active")) tick(); }, 1000);
      tick();
    }
    return { init, load };
  })();
  window.AnalyticsUI = AnalyticsUI;

  document.addEventListener("DOMContentLoaded", async () => {
    await window.QC.ready;
    const wait = () => (window.app ? Promise.resolve() : new Promise((r) => setTimeout(() => r(wait()), 30)));
    await wait();
    captionsToTips();
    FolderPicker.init();
    CacheUI.init();
    AnalyticsUI.init();
  });
})();
