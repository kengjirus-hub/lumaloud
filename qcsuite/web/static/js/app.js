/**
 * BROADCAST MEDIA QC SUITE - CLIENT APPLICATION
 * Real-time SSE listener, LUFS loudness graph, preset controller, reports explorer
 */

/* ============================================================================
   LoudnessGraph — กราฟความดัง (LUFS) ทุก Track บน <canvas> (ไม่ใช้ library ภายนอก)
   - โหมด live: รับค่า Short-term/Momentary ระหว่างตรวจ
   - โหมด result: วาดจาก loudness_timeline ของรายงาน + แถบเป้า ±tolerance + จุดจอดำ/True Peak
   ============================================================================ */
class LoudnessGraph {
  static PALETTE = ["#22d3ee", "#a78bfa", "#34d399", "#fbbf24", "#f472b6", "#60a5fa", "#fb923c", "#a3e635"];
  static color(i) { return LoudnessGraph.PALETTE[i % LoudnessGraph.PALETTE.length]; }

  constructor(canvas, tooltip) {
    this.c = canvas;
    this.ctx = canvas.getContext("2d");
    this.tip = tooltip;
    this.series = "s";
    this.hidden = new Set();
    this.yMin = -60; this.yMax = 0;
    this.clear();
    this._raf = null;
    new ResizeObserver(() => this.draw()).observe(canvas.parentElement);
    canvas.addEventListener("mousemove", (e) => this.hover(e));
    canvas.addEventListener("mouseleave", () => { this.hoverX = null; this.tip.classList.add("hidden"); this.draw(); });
    canvas.addEventListener("click", (e) => {
      const t = this.xToT(e.offsetX);
      if (t !== null && window.app) window.app.seekShotTo(t);
    });
  }

  clear() {
    this.tracks = {};      // ti -> {t:[], m:[], s:[]}
    this.labels = {};      // ti -> "A1 Ch3" (ตำแหน่งจริงในไฟล์)
    this.duration = 0;
    this.std = null;
    this.marks = [];       // {start,end,kind}
    this.live = false;
    this.draw();
  }

  startLive(duration, settings) {
    this.clear();
    this.live = true;
    this.duration = duration || 0;
    this.std = settings ? {
      target_lufs: settings.loudness_target_lufs, tolerance_lu: settings.loudness_tolerance_lu,
      short_term_high_lufs: settings.short_term_high_lufs,
    } : null;
  }

  pushLive(lufs, duration) {
    if (duration) this.duration = duration;
    for (const [ti, v] of Object.entries(lufs)) {
      const tr = this.tracks[ti] || (this.tracks[ti] = { t: [], m: [], s: [] });
      if (v.w) this.labels[ti] = v.w;
      const last = tr.t[tr.t.length - 1];
      if (last !== undefined && v.t <= last) continue;
      tr.t.push(v.t); tr.m.push(v.m); tr.s.push(v.s);
    }
    this.schedule();
  }

  setResult(tl, std, blacks, tracks, duration) {
    this.live = false;
    this.tracks = {};
    tl.tracks.forEach((tr) => { this.tracks[tr.track_index] = { t: tr.t, m: tr.m, s: tr.s }; });
    this.labels = window.app ? app.labelMap(tracks || []) : {};
    this.std = std;
    this.duration = duration || Math.max(0, ...tl.tracks.map((x) => x.t[x.t.length - 1] || 0));
    this.marks = (blacks || []).map((b) => ({ start: b.start, end: b.end, kind: "BLACK" }));
    (tracks || []).forEach((t) => (t.volume_alerts || []).forEach((a) => {
      if (a.type === "TRUE_PEAK") this.marks.push({ start: a.start, end: a.end, kind: "TP", track: t.track_index });
    }));
    this.hidden.clear();
    this.draw();
  }

  setSeries(s) { this.series = s; this.draw(); }
  toggleTrack(ti) { this.hidden.has(ti) ? this.hidden.delete(ti) : this.hidden.add(ti); this.draw(); }
  schedule() { if (!this._raf) this._raf = requestAnimationFrame(() => { this._raf = null; this.draw(); }); }

  geom() {
    const r = this.c.parentElement.getBoundingClientRect();
    return { w: Math.max(200, r.width), h: Math.max(160, r.height), l: 44, rgt: 22, t: 10, b: 24 };
  }
  tToX(t, g) { return g.l + (this.duration > 0 ? t / this.duration : 0) * (g.w - g.l - g.rgt); }
  yToPx(v, g) { const c = Math.max(this.yMin, Math.min(this.yMax, v)); return g.t + (1 - (c - this.yMin) / (this.yMax - this.yMin)) * (g.h - g.t - g.b); }
  xToT(x) {
    const g = this.geom();
    if (!this.duration || x < g.l || x > g.w - g.rgt) return null;
    return ((x - g.l) / (g.w - g.l - g.rgt)) * this.duration;
  }

  draw() {
    const g = this.geom(), dpr = window.devicePixelRatio || 1, ctx = this.ctx;
    if (this.c.width !== Math.round(g.w * dpr) || this.c.height !== Math.round(g.h * dpr)) {
      this.c.width = Math.round(g.w * dpr); this.c.height = Math.round(g.h * dpr);
      this.c.style.width = g.w + "px"; this.c.style.height = g.h + "px";
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, g.w, g.h);
    const hasData = Object.keys(this.tracks).length > 0;
    ctx.font = "10px 'JetBrains Mono', monospace";

    // target band
    if (this.std && this.std.target_lufs !== undefined) {
      const y1 = this.yToPx(this.std.target_lufs + this.std.tolerance_lu, g), y2 = this.yToPx(this.std.target_lufs - this.std.tolerance_lu, g);
      ctx.fillStyle = "rgba(16,185,129,.22)";
      ctx.fillRect(g.l, y1, g.w - g.l - g.rgt, Math.max(3, y2 - y1));
      ctx.strokeStyle = "rgba(16,185,129,.7)"; ctx.setLineDash([4, 4]);
      ctx.beginPath(); const yt = this.yToPx(this.std.target_lufs, g); ctx.moveTo(g.l, yt); ctx.lineTo(g.w - g.rgt, yt); ctx.stroke();
      if (this.std.short_term_high_lufs !== undefined) {
        ctx.strokeStyle = "rgba(244,63,94,.6)";
        const yh = this.yToPx(this.std.short_term_high_lufs, g);
        ctx.beginPath(); ctx.moveTo(g.l, yh); ctx.lineTo(g.w - g.rgt, yh); ctx.stroke();
      }
      ctx.setLineDash([]);
    }

    // grid + y labels
    const css = getComputedStyle(document.documentElement);
    const ink = (css.getPropertyValue("--ink-rgb") || "255,255,255").trim();
    ctx.fillStyle = (css.getPropertyValue("--text-dim") || "#64748b").trim(); ctx.strokeStyle = `rgba(${ink},.12)`; ctx.textAlign = "right"; ctx.textBaseline = "middle";
    for (let v = this.yMin; v <= this.yMax; v += 10) {
      const y = this.yToPx(v, g);
      ctx.beginPath(); ctx.moveTo(g.l, y); ctx.lineTo(g.w - g.rgt, y); ctx.stroke();
      ctx.fillText(String(v), g.l - 6, y);
    }
    ctx.save(); ctx.translate(10, g.t + (g.h - g.t - g.b) / 2); ctx.rotate(-Math.PI / 2); ctx.textAlign = "center"; ctx.fillText("LUFS", 0, 0); ctx.restore();

    // x labels (last one right-aligned so it never clips)
    if (this.duration > 0) {
      ctx.textBaseline = "top";
      const steps = Math.max(2, Math.floor((g.w - g.l) / 90));
      for (let i = 0; i <= steps; i++) {
        const t = (this.duration * i) / steps;
        ctx.textAlign = i === 0 ? "left" : (i === steps ? "right" : "center");
        ctx.fillText(LoudnessGraph.tc(t), this.tToX(t, g), g.h - g.b + 6);
      }
    }

    // incident marks
    this.marks.forEach((m) => {
      const x1 = this.tToX(m.start, g), x2 = Math.max(x1 + 2, this.tToX(m.end, g));
      ctx.fillStyle = m.kind === "BLACK" ? "rgba(244,63,94,.18)" : "rgba(251,191,36,.25)";
      ctx.fillRect(x1, g.t, x2 - x1, g.h - g.t - g.b);
      if (m.kind === "TP") { ctx.fillStyle = "#fbbf24"; ctx.fillRect(x1, g.t, Math.max(2, x2 - x1), 4); }
    });

    if (!hasData) return;
    // series — near-identical tracks (mean |Δ| < 0.6 LU) are drawn dashed on top so neither hides the other
    const entries = Object.entries(this.tracks).filter(([ti]) => !this.hidden.has(+ti));
    const near = (a, b) => {
      const A = a[this.series], B = b[this.series], n = Math.min(A.length, B.length);
      if (!n) return false;
      let s = 0, c = 0;
      for (let i = 0; i < n; i += Math.max(1, Math.floor(n / 300))) { if (A[i] >= this.yMin && B[i] >= this.yMin) { s += Math.abs(A[i] - B[i]); c++; } }
      return c > 0 && s / c < 0.6;
    };
    entries.forEach(([ti, tr], k) => {
      const ys = tr[this.series];
      const dup = entries.slice(0, k).some(([, prev]) => near(prev, tr));
      ctx.strokeStyle = LoudnessGraph.color(+ti); ctx.lineWidth = dup ? 1.6 : 2.2;
      ctx.setLineDash(dup ? [7, 6] : []);
      ctx.lineDashOffset = dup ? 3 * k : 0;
      ctx.beginPath();
      let pen = false;
      for (let i = 0; i < tr.t.length; i++) {
        const v = ys[i];
        if (v < this.yMin) { pen = false; continue; }   // silence = gap, not a flat line at the floor
        const x = this.tToX(tr.t[i], g), y = this.yToPx(v, g);
        pen ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
        pen = true;
      }
      ctx.stroke();
    });
    ctx.setLineDash([]);

    // playhead / hover
    if (this.live) {
      const tmax = Math.max(0, ...Object.values(this.tracks).map((x) => x.t[x.t.length - 1] || 0));
      ctx.strokeStyle = `rgba(${(getComputedStyle(document.documentElement).getPropertyValue("--ink-rgb") || "255,255,255").trim()},.5)`; const x = this.tToX(tmax, g);
      ctx.beginPath(); ctx.moveTo(x, g.t); ctx.lineTo(x, g.h - g.b); ctx.stroke();
    }
    if (this.hoverX !== null && this.hoverX !== undefined) {
      ctx.strokeStyle = `rgba(${(getComputedStyle(document.documentElement).getPropertyValue("--ink-rgb") || "255,255,255").trim()},.35)`;
      ctx.beginPath(); ctx.moveTo(this.hoverX, g.t); ctx.lineTo(this.hoverX, g.h - g.b); ctx.stroke();
    }
  }

  hover(e) {
    const t = this.xToT(e.offsetX);
    if (t === null || !Object.keys(this.tracks).length) { this.tip.classList.add("hidden"); return; }
    this.hoverX = e.offsetX;
    const rows = [];
    for (const [ti, tr] of Object.entries(this.tracks)) {
      if (this.hidden.has(+ti) || !tr.t.length) continue;
      let lo = 0, hi = tr.t.length - 1;
      while (lo < hi) { const mid = (lo + hi) >> 1; tr.t[mid] < t ? (lo = mid + 1) : (hi = mid); }
      const v = tr[this.series][lo];
      rows.push(`<span style="color:${LoudnessGraph.color(+ti)}">${this.labels[ti] || `Ch${+ti + 1}`}</span> ${v <= -69.9 ? "เงียบ" : v.toFixed(1)}`);
    }
    const inMark = this.marks.find((m) => t >= m.start && t <= m.end);
    this.tip.innerHTML = `<b>${LoudnessGraph.tc(t)}</b>${inMark ? ` · <span class="tip-bad">${inMark.kind === "BLACK" ? "จอดำ" : "True Peak"}</span>` : ""}<br>${rows.join(" · ")}<br><span class="tip-hint">คลิกเพื่อดูคลิป</span>`;
    this.tip.classList.remove("hidden");
    const g = this.geom();
    this.tip.style.left = `${Math.min(g.w - 190, Math.max(0, e.offsetX + 12))}px`;
    this.tip.style.top = `${Math.max(0, e.offsetY - 10)}px`;
    this.draw();
  }

  static tc(s) {
    s = Math.max(0, s);
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = Math.floor(s % 60);
    return (h ? `${h}:` : "") + `${String(m).padStart(2, "0")}:${String(x).padStart(2, "0")}`;
  }
}

class BroadcastQCApp {
  constructor() {
    this.currentStatus = "idle";
    this.activeFilename = "";
    this.presets = {};
    this.currentSettings = {};
    this.eventSource = null;
    this.audioPeakHolds = {}; // { trackIdx: maxDbfs }
    this.autoScroll = true;

    this.jobs = [];
    this.jobsById = {};
    this.files = [];
    this.selected = new Set();
    this.viewJobId = null;
    this.lastJobStatus = {};
    this.shownResultFor = null;
    this.currentTaskFile = null;   // ไฟล์ของผลที่แสดงอยู่ (ใช้กับ Update / Force)
    this.initElements();
    this.initEvents();
    this.logSeq = 0;
    this.loadInitialData();
  }

  initElements() {
    // Nav
    this.navTabs = document.querySelectorAll(".nav-tab");
    this.tabPanes = document.querySelectorAll(".tab-pane");
    this.progressBadge = document.getElementById("progressBadge");
    this.globalEngineStatus = document.getElementById("globalEngineStatus");
    this.activeFileName = document.getElementById("activeFileName");
    // ชื่อไฟล์บนสุดของการ์ดรายละเอียด = ไฟล์ที่กำลังดู (ทุกที่ที่เปลี่ยน activeFileName)
    new MutationObserver(() => this.setDetailTitle(this.activeFileName.textContent))
      .observe(this.activeFileName, { childList: true, characterData: true, subtree: true });

    // Toolbar & File Picker (Manual mode modal)
    this.btnRefreshFiles = document.getElementById("btnRefreshFiles");
    this.btnStartQC = document.getElementById("btnStartQC");
    this.pickerModal = document.getElementById("pickerModal");

    // Monitoring feed + detail
    this.feed = [];                // items from /api/monitor/feed (history + jobs)
    this.selectedKey = null;       // feed item shown in the detail panel
    this.expanded = new Set();     // feed items with issues expanded
    this.feedFilter = document.getElementById("feedFilter");
    this.feedStatus = document.getElementById("feedStatus");
    this.detailEmpty = document.getElementById("detailEmpty");
    this.detailBody = document.getElementById("detailBody");

    // Verdict & Tech HUD
    this.qcVerdictBadge = document.getElementById("qcVerdictBadge");
    this.verdictHeadline = document.getElementById("verdictHeadline");
    this.verdictDetail = document.getElementById("verdictDetail");
    this.checksBox = document.getElementById("checksBox");
    this.detailTitle = document.getElementById("detailTitle");
    this.detailFacts = document.getElementById("detailFacts");
    this.issuesBox = document.getElementById("issuesBox");
    this.issuesList = document.getElementById("issuesList");
    this.issuesCount = document.getElementById("issuesCount");

    // Live Monitoring
    this.dispLumaThresh = document.getElementById("dispLumaThresh");
    this.dispBlackRatio = document.getElementById("dispBlackRatio");
    this.dispInstantY = document.getElementById("dispInstantY");
    this.blackCountBadge = document.getElementById("blackCountBadge");
    this.blackPeriodsList = document.getElementById("blackPeriodsList");

    this.audioIncidentsTbody = document.getElementById("audioIncidentsTbody");
    this.audioIncidentCountBadge = document.getElementById("audioIncidentCountBadge");

    // Queue tab
    this.jobList = document.getElementById("jobList");
    this.queueSummaryTag = document.getElementById("queueSummaryTag");
    this.queueSubtitle = document.getElementById("queueSubtitle");
    this.selWorkers = document.getElementById("selWorkers");
    this.btnClearJobs = document.getElementById("btnClearJobs");
    this.btnCancelQueue = document.getElementById("btnCancelQueue");

    // File picker
    this.fileList = document.getElementById("fileList");
    this.fileFilter = document.getElementById("fileFilter");
    this.chkSelectAll = document.getElementById("chkSelectAll");
    this.fileSummary = document.getElementById("fileSummary");
    this.btnStartLabel = document.getElementById("btnStartLabel");

    // Terminals & Logs
    this.fullTerminal = document.getElementById("fullTerminal");
    this.chkAutoScroll = document.getElementById("chkAutoScroll");
    this.btnClearFullLog = document.getElementById("btnClearFullLog");
    this.btnCopyLogs = document.getElementById("btnCopyLogs");
    this.reportsArchiveList = document.getElementById("reportsArchiveList");
    this.btnRefreshReports = document.getElementById("btnRefreshReports");

    // Settings
    this.presetCardsGrid = document.getElementById("presetCardsGrid");
    this.settingsForm = document.getElementById("settingsForm");
    this.btnResetSettings = document.getElementById("btnResetSettings");
    this.btnSaveSettings = document.getElementById("btnSaveSettings");

    this.inputs = {};      // key -> <input> (built from /api/settings schema)
    this.valLabels = {};
    this.prefInputs = {};  // ค่าส่วนตัว (built from /api/me/prefs schema)
    this.prefLabels = {};
    this.prefResets = new Set();
    this.prefs = { schema: { groups: [], params: [] }, values: {}, defaults: {}, overrides: {} };
    this.toastMs = 3500;
    this.schema = { groups: [], params: [] };

    // Loudness graph / decision / shots
    this.loudGraph = new LoudnessGraph(document.getElementById("loudCanvas"), document.getElementById("loudTooltip"));
    document.addEventListener("qc:theme", () => { try { this.loudGraph.draw(); } catch (e) { /* not drawn yet */ } });
    this.loudEmpty = document.getElementById("loudEmpty");
    this.trackChips = document.getElementById("trackChips");
    this.loudCaption = document.getElementById("loudCaption");
    this.dispMinBlack = document.getElementById("dispMinBlack");
    this.currentReport = null;     // report_file of the result on screen
    this.currentResult = null;
    // Error Shot | ทั้งไฟล์ (Preview ทั้งไฟล์ = Error Shot เป็นจุดกระโดด) · เลือกฟังทีละ channel
    let mode = "clips";
    try { mode = localStorage.getItem("qc.shotMode") === "full" ? "full" : "clips"; } catch (e) { /* ignore */ }
    this.shot = { mode, report: null, idx: -1, listen: null, opts: [], optsNote: "", def: "", token: 0, pv: null };
    // ตรวจอะไรบ้าง (หน้าต่างเลือกไฟล์) — ค่าของงานที่จะเริ่มเท่านั้น ไม่จำข้ามการเปิดหน้าใหม่
    this.scopeChecks = [
      { key: "loudness", label: "Loudness / True Peak" }, { key: "silence", label: "เสียงเงียบ / Track ว่าง" },
      { key: "phase", label: "Phase / Polarity" }, { key: "layout", label: "จำนวน Track / Channel" }];
    this.scope = this.fullScope();
  }

  initEvents() {
    // Tab switching
    this.navTabs.forEach((tab) => {
      tab.addEventListener("click", () => {
        const targetTab = tab.dataset.tab;
        this.switchTab(targetTab);
      });
    });

    // File selection (multi)
    this.fileFilter.addEventListener("input", () => this.renderFileList());
    this.chkSelectAll.addEventListener("change", () => {
      const vis = this.visibleFiles();
      vis.forEach((f) => {
        if (!this.chkSelectAll.checked) this.selected.delete(this.fileKey(f));
        else if (!f.claimed_by) this.selected.add(this.fileKey(f));
      });
      this.renderFileList();
    });
    this.btnCancelQueue.addEventListener("click", () => this.handleCancelQC());
    this.selWorkers.addEventListener("change", () => this.setWorkers(this.selWorkers.value));
    this.btnClearJobs.addEventListener("click", async () => {
      await fetch("/api/qc/jobs/clear", { method: "POST" });
      this.viewJobId = null;
      this.pollJobs();
    });

    this.btnRefreshFiles.addEventListener("click", () => {
      this.fetchFiles();
      this.showToast("รีเฟรชรายชื่อไฟล์เรียบร้อย", "info");
    });

    // Manual mode: file picker modal
    document.getElementById("btnOpenPicker").addEventListener("click", () => this.openPicker());
    document.getElementById("btnClosePicker").addEventListener("click", () => this.closePicker());
    this.pickerModal.addEventListener("click", (e) => { if (e.target === this.pickerModal) this.closePicker(); });
    document.addEventListener("keydown", (e) => {
      if (e.key !== "Escape" || this.pickerModal.classList.contains("hidden")) return;
      if (document.querySelector("#confirmModal:not(.hidden), #conflictModal:not(.hidden)")) return;   // ปิดหน้าต่างบนสุดก่อน
      this.closePicker();
    });

    // Feed filter
    this.feedFilter.addEventListener("input", () => this.renderJobs());
    this.feedStatus.addEventListener("change", () => this.renderJobs());
    // วันเวลา + เฉพาะของฉัน -> ดึงจาก server ใหม่ (รายงานเก่าเกิน 150 รายการก็ค้นเจอ) + กรองงานสดฝั่ง client
    this.feedFrom = document.getElementById("feedFrom");
    this.feedTo = document.getElementById("feedTo");
    this.feedMine = document.getElementById("feedMine");
    const onRange = () => { this.syncQuickRange(); this.fetchFeed(); };
    const onManual = () => { delete this.feedFrom.dataset.range; onRange(); };   // แก้เอง = ไม่ใช่ช่วงด่วนแล้ว
    this.feedFrom.addEventListener("change", onManual);
    this.feedTo.addEventListener("change", onManual);
    this.feedMine.addEventListener("change", () => { localStorage.setItem("qc_feed_mine", this.feedMine.checked ? "1" : "0"); this.fetchFeed(); });
    this.feedMine.checked = localStorage.getItem("qc_feed_mine") === "1";
    document.getElementById("feedDateClear").addEventListener("click", () => { this.feedFrom.value = ""; this.feedTo.value = ""; onManual(); });
    document.querySelectorAll(".feed-quick [data-range]").forEach((b) => b.addEventListener("click", () => {
      const now = new Date(), from = new Date(now);
      if (b.classList.contains("active")) { this.feedFrom.value = ""; this.feedTo.value = ""; onManual(); return; }
      ({ today: () => from.setHours(0, 0, 0, 0), "24h": () => from.setTime(now - 864e5),
         "7d": () => from.setTime(now - 7 * 864e5), "30d": () => from.setTime(now - 30 * 864e5) })[b.dataset.range]();
      this.feedFrom.value = this.toLocalInput(from);
      this.feedTo.value = "";
      this.feedFrom.dataset.range = b.dataset.range;
      onRange();
    }));

    // Start QC
    this.btnStartQC.addEventListener("click", () => this.handleStartQC());

    // Loudness graph series toggle
    document.querySelectorAll(".seg-toggle .seg[data-series]").forEach((b) => b.addEventListener("click", () => {
      document.querySelectorAll(".seg-toggle .seg[data-series]").forEach((x) => x.classList.toggle("active", x === b));
      this.loudGraph.setSeries(b.dataset.series);
    }));

    // error shots
    document.getElementById("btnRecutShots").addEventListener("click", () => this.recutShots());
    this.initShotPlayer();
    this.initScope();

    document.getElementById("btnSavePrefs").addEventListener("click", () => this.savePrefs());
    document.getElementById("btnResetPrefs").addEventListener("click", () => this.resetAllPrefs());
    document.getElementById("btnBrowserCache").addEventListener("click", () => window.clearBrowserCache());
    document.querySelectorAll("[data-browse]").forEach((b) => b.addEventListener("click", async () => {
      const el = document.getElementById(b.dataset.browse);
      const picked = await window.FolderPicker.open(el.value, b.closest("label")?.querySelector("span")?.textContent || "เลือกโฟลเดอร์");
      if (picked !== null) el.value = picked;
    }));
    this.btnResetSettings.addEventListener("click", () => this.resetSettingsToDefault());
    this.btnSaveSettings.addEventListener("click", () => this.saveSettingsToServer());
    this.initSettingsNav();
    document.querySelector('.nav-tab[data-tab="settings"]')?.addEventListener("click", () => this.refreshSettingsNav());

    // Logs actions
    if (this.btnClearFullLog) {
      this.btnClearFullLog.addEventListener("click", () => {
        this.fullTerminal.innerHTML = "";
      });
    }
    if (this.btnCopyLogs) {
      this.btnCopyLogs.addEventListener("click", () => this.copyLogsToClipboard());
    }
    if (this.chkAutoScroll) {
      this.chkAutoScroll.addEventListener("change", () => {
        this.autoScroll = this.chkAutoScroll.checked;
      });
    }
    if (this.btnRefreshReports) {
      this.btnRefreshReports.addEventListener("click", () => this.fetchReports());
    }
    this.initDispoEvents();
  }

  // ---------------- Output: ปลายทาง passed / failed + ประวัติ ----------------
  async fetchDisposition() {
    try {
      const res = await fetch("/api/disposition");
      if (!res.ok) return;
      const d = await res.json();
      this.renderDispoHistory(d.history || []);
      const set = (id, v) => { const el = document.getElementById(id); if (el && document.activeElement !== el) el.value = v; };
      set("inputPassedDir", d.passed_dir);
      set("inputFailedDir", d.failed_dir);
      set("inputTransferMode", d.transfer_mode);
      const chk = document.getElementById("chkAutoSort");
      if (chk && document.activeElement !== chk) chk.checked = !!d.auto_sort;
    } catch (e) { console.error("disposition", e); }
  }

  renderDispoHistory(history) {
    const el = document.getElementById("dispoHistory");
    if (!el) return;
    if (!history.length) {
      el.innerHTML = '<div class="empty-list-state"><i class="ph ph-folder-dashed"></i><span>ยังไม่มีประวัติ</span></div>';
      return;
    }
    const label = {
      auto_passed: ["Success", "ok"], auto_failed: ["Failed", "bad"], update: ["Update → ตรวจใหม่", "run"],
      force_passed: ["Force → Passed", "warn"], force_approved: ["Approve (เดิม)", "warn"], rejected: ["Error (เดิม)", "bad"],
    };
    el.innerHTML = history.map((h) => {
      const [t, c] = label[h.action] || [h.action, ""];
      return `<div class="history-row"><span class="verdict-chip ${c}">${t}</span>
        <span class="history-name" title="${this.escapeHtml(h.destination)}">${this.escapeHtml(h.filename)}</span>
        ${h.by ? `<span class="history-time">${this.escapeHtml(h.by)}</span>` : ""}
        <span class="history-time mono">${h.time}</span></div>`;
    }).join("");
  }

  basename(p) { return String(p || "").split(/[\\/]/).pop(); }

  async saveDispoConfig() {
    const body = {
      passed_dir: document.getElementById("inputPassedDir").value,
      failed_dir: document.getElementById("inputFailedDir").value,
      transfer_mode: document.getElementById("inputTransferMode").value,
      auto_sort: document.getElementById("chkAutoSort").checked,
    };
    const r = await fetch("/api/disposition/config", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    const rej = Object.entries(j.rejected || {});
    if (r.ok && !rej.length) this.showToast("บันทึกปลายทางการเก็บไฟล์แล้ว", "success");
    else this.showToast(j.error || `บันทึกไม่สำเร็จ: ${rej.map(([k, v]) => `${k} (${v})`).join(", ")}`, "error");
    this.fetchDisposition();
    this.fetchSettings();
  }

  initDispoEvents() {
    const on = (id, fn) => { const el = document.getElementById(id); if (el) el.addEventListener("click", fn); };
    on("btnSaveDispo", () => this.saveDispoConfig());
    on("btnUpdate", () => this.taskAction("update", this.currentTaskFile));
    on("btnForce", () => this.taskAction("force", this.currentTaskFile));
  }

  // ---------------- Failed task: Update (ตรวจใหม่) / Force (Admin) ----------------
  async taskAction(action, filename) {
    if (!filename) return;
    if (action === "force") {
      const ok = await this.confirmDialog(`ส่ง ${filename} เข้าโฟลเดอร์ passed โดยไม่ตรวจใหม่?\nการ Force จะถูกบันทึกใน Audit Log พร้อมชื่อคุณ`,
        { title: "Force → Passed", yes: "Force", danger: true });
      if (!ok) return;
    }
    try {
      const r = await fetch(`/api/task/${action}`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ filename }) });
      const d = await r.json();
      if (!r.ok) { this.showToast(d.error || "ดำเนินการไม่สำเร็จ", "error"); return; }
      if (action === "update" && d.status === "handed_off") {
        this.showToast(`Update: ${filename} — ${d.message}`, "success");
      } else if (action === "update") {
        this.showToast(`Update: ${filename} เข้าคิวตรวจใหม่แล้ว`, "success");
        this.viewJobId = d.job.id;
        this.selectedKey = d.job.id;
        await this.pollJobs();
      } else {
        this.showToast(`Force: ${filename} → passed`, "success");
      }
      this.fetchFeed();
      this.fetchDisposition();
      this.refreshDecision();
    } catch (e) { this.showToast("เชื่อมต่อเซิร์ฟเวอร์ไม่ได้", "error"); }
  }

  confirmDialog(message, { title = "ยืนยันการทำงาน", yes = "ตกลง", danger = false } = {}) {
    return new Promise((resolve) => {
      const m = document.getElementById("confirmModal");
      document.getElementById("confirmTitle").textContent = title;
      document.getElementById("confirmMsg").textContent = message;
      const y = document.getElementById("confirmYes"), n = document.getElementById("confirmNo");
      y.innerHTML = `<i class="ph-bold ph-check"></i> ${yes}`;
      y.classList.toggle("btn-danger", danger); y.classList.toggle("btn-primary", !danger);
      const done = (v) => { m.classList.add("hidden"); y.onclick = n.onclick = null; document.removeEventListener("keydown", onKey); resolve(v); };
      const onKey = (e) => { if (e.key === "Escape") done(false); };
      document.addEventListener("keydown", onKey);
      y.onclick = () => done(true); n.onclick = () => done(false);
      m.classList.remove("hidden"); y.focus();
    });
  }

  switchTab(targetTab) {
    if (targetTab === "analytics" && window.AnalyticsUI) window.AnalyticsUI.load();
    this.navTabs.forEach((t) => t.classList.toggle("active", t.dataset.tab === targetTab));
    this.tabPanes.forEach((p) => p.classList.toggle("active", p.id === `tab-${targetTab}`));
  }

  async loadInitialData() {
    await this.fetchPrefs(true);
    await this.fetchFeed();
    // Web App: งานที่ Desktop กำลังตรวจไม่ผ่าน SSE ของเครื่องนี้ -> ดึง feed ใหม่ทุก 10 วินาที (ความคืบหน้า + ผลที่เสร็จ)
    if (window.QC && QC.node && QC.node.qc_enabled === false && !this._remoteFeedTimer) {
      this._remoteFeedTimer = setInterval(() => { if (!document.hidden) this.fetchFeed(); }, 10000);
    }
    await this.fetchSettings();
    await this.fetchDisposition();
    await this.pollJobs();
    if (window.QC && QC.can("qc.run")) this.fetchFiles();
    this.fetchReports();
    if (window.QC && QC.can("logs.view")) await this.loadLogHistory();
    this.connectSSE();
  }

  // ---------------- Monitoring feed ----------------
  toLocalInput(d) {
    const p = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
  }

  /** ช่วงที่กรอง (epoch วินาที) — "ถึง" แบบไม่ระบุวินาที = รวมทั้งนาทีนั้น */
  feedRange() {
    const t = (el, end) => { if (!el || !el.value) return null; const v = new Date(el.value).getTime(); return isNaN(v) ? null : v / 1000 + (end ? 59.999 : 0); };
    return { since: t(this.feedFrom, false), until: t(this.feedTo, true), mine: !!(this.feedMine && this.feedMine.checked) };
  }

  /** ปุ่มช่วงด่วนที่ตรงกับค่าปัจจุบันเป็น active + ปุ่มล้าง */
  syncQuickRange() {
    document.querySelectorAll(".feed-quick [data-range]").forEach((b) => b.classList.toggle("active", b.dataset.range === this.feedFrom.dataset.range));
    document.getElementById("feedDateClear").classList.toggle("hidden", !this.feedFrom.value && !this.feedTo.value);
  }

  async fetchFeed() {
    const { since, until, mine } = this.feedRange();
    const q = new URLSearchParams({ limit: "150" });
    if (since !== null) q.set("since", since);
    if (until !== null) q.set("until", until);
    if (mine) q.set("mine", "1");
    const seq = (this._feedSeq = (this._feedSeq || 0) + 1);
    try {
      const r = await fetch(`/api/monitor/feed?${q}`);
      if (!r.ok || seq !== this._feedSeq) return;      // ผลของคำขอเก่า (เปลี่ยนตัวกรองเร็วๆ) ทิ้งไป
      this.feed = ((await r.json()).items || []).map((it) => ({ ...it, srv_superseded: !!it.superseded }));
      this._feedHtml = null;
      this.renderJobs();
    } catch (e) { console.error("feed", e); }
  }

  /** feed จาก server + สถานะสดจาก SSE (งานที่มี id ตรงกันใช้ค่าสด) */
  feedItems() {
    const byKey = new Map(this.feed.map((it) => [it.key, it]));
    this.jobs.forEach((j) => {
      const old = byKey.get(j.id) || {};
      byKey.set(j.id, { ...old, ...j, key: j.id, job_id: j.id, time: j.finished_at || j.started_at || j.queued_at });
    });
    const active = (s) => s === "running" || s === "queued";
    const list = [...byKey.values()].sort((a, b) => (active(b.status) - active(a.status)) || ((b.time || 0) - (a.time || 0)));
    const seen = new Set();   // รายการแรกของแต่ละไฟล์ = ปัจจุบัน, ที่เหลือ = รอบเก่า (ตรวจใหม่แล้ว)
    // server คิด superseded จากทุกรายการก่อนกรองวันที่/ผู้ใช้ -> ใช้ค่านั้นด้วย (ไม่งั้นรอบเก่านอกช่วงจะดูเป็นรอบปัจจุบัน)
    list.forEach((it) => {
      it.superseded = seen.has(it.filename) || (!!it.srv_superseded && !active(it.status));
      seen.add(it.filename);
    });
    return list;
  }

  /** ตัวกรองวันเวลา + เฉพาะของฉัน (ใช้กับงานสดจาก SSE ด้วย — feed จาก server กรองมาแล้ว) */
  inFeedRange(it) {
    const { since, until, mine } = this.feedRange();
    const t = it.time || 0;
    if (since !== null && t < since) return false;
    if (until !== null && t > until) return false;
    if (mine && (!window.QC || !QC.user || (it.submitted_by || {}).id !== QC.user.id)) return false;
    return true;
  }

  itemCategory(it) {
    if (it.status === "running" || it.status === "queued") return "active";
    if (it.superseded || it.dispo === "superseded") return "old";
    if (it.dispo === "passed") return "ok";            // รวมงานที่ถูก Force
    if (it.dispo === "requeued") return "active";
    if (it.status === "error" || it.verdict === "FAILED" || it.verdict === "ERROR") return "bad";
    if (it.verdict === "PASSED" || it.verdict === "WARNING") return "ok";
    return "other";
  }

  openPicker() {
    if (!(window.QC && QC.can("qc.run"))) return;
    this.fetchFiles();
    this.loadScopeOptions();
    this.pickerModal.classList.remove("hidden");
    setTimeout(() => this.fileFilter.focus(), 50);
  }

  closePicker() { this.pickerModal.classList.add("hidden"); }

  /** การ์ดภาพ/เสียง/Error Shots — ซ่อนเมื่อผลจบที่ Metadata (ไม่ได้ตรวจภาพ/เสียง) */
  toggleSignalCards(on) {
    this.detailBody.querySelectorAll(".monitoring-grid, #shotsCard, .full-table-card")
      .forEach((el) => el.classList.toggle("hidden", !on));
  }

  showDetail(on) {
    this.detailBody.classList.toggle("hidden", !on);
    this.detailEmpty.classList.toggle("hidden", on);
  }

  async selectItem(key) {
    const it = this.feedItems().find((x) => x.key === key);
    if (!it) return;
    this.selectedKey = key;
    this.renderJobs();
    if (it.status === "running" || it.status === "queued") {
      this.viewJobId = it.job_id;
      this.activeFilename = it.filename;
      this.activeFileName.textContent = it.filename;
      this._liveJob = null;
      this.renderLive(it);
    } else if (it.report_file) {
      this.viewJobId = it.job_id || null;
      await this.viewReport(it.report_file, { quiet: true });
    } else {
      this.viewJobId = it.job_id || null;
      this.showErrorDetail(it);
    }
  }

  showErrorDetail(it) {
    this.resetVerdictToStandby(it.filename);
    this.showDetail(true);
    this.qcVerdictBadge.className = "verdict-badge failed";
    this.qcVerdictBadge.querySelector(".verdict-text").textContent = it.status === "cancelled" ? "CANCELLED" : "ERROR";
    this.qcVerdictBadge.querySelector(".verdict-icon").innerHTML = '<i class="ph-bold ph-x-circle"></i>';
    this.verdictHeadline.textContent = (it.status === "cancelled" ? "งานถูกยกเลิก" : "ตรวจไม่สำเร็จ") + (it.error ? ` — ${it.error}` : "");
    this.renderMetaCheck(it.metadata_check, null);
  }

  /** Metadata Pre-check card — mc = report.metadata_check (เต็ม) หรือ job.metadata_check (สรุป) */
  renderMetaCheck(mc, full) {
    const card = document.getElementById("metaCheckCard");
    const chip = document.getElementById("metaCheckChip");
    const body = document.getElementById("metaCheckBody");
    if (!mc || mc.enabled === false) { card.classList.add("hidden"); return; }
    card.classList.remove("hidden");
    const ok = mc.passed;
    chip.className = `verdict-chip ${ok ? (mc.warnings ? "warn" : "ok") : "bad"}`;
    chip.textContent = ok ? (mc.warnings ? `ผ่าน · เตือน ${mc.warnings}` : "ผ่าน") : `ไม่ผ่าน ${mc.errors}`;
    const rows = full && full.violations
      ? full.violations.map((v) => `<li class="mc-row ${v.level}"><span class="verdict-chip ${v.level === "error" ? "bad" : "warn"}">${v.level === "error" ? "ERROR" : "WARN"}</span>
          <span class="mc-text"><b>${this.escapeHtml(v.rule)}</b> <span class="mono dim">${this.escapeHtml(v.field)}</span><br>
          ได้ <span class="mono">${this.escapeHtml(v.actual === null || v.actual === undefined ? "ไม่มีค่า" : String(v.actual))}</span> · ต้อง <span class="mono">${this.escapeHtml(v.expected)}</span>
          ${v.message ? `<br><span class="dim">${this.escapeHtml(v.message)}</span>` : ""}</span></li>`).join("")
      : (mc.messages || []).map((m) => `<li class="mc-row"><span class="mc-text">${this.escapeHtml(m)}</span></li>`).join("");
    body.innerHTML = `<p class="card-caption">${mc.rules_count} rules · error ${mc.errors} · warning ${mc.warnings}
      · เมื่อผ่าน: ${mc.on_pass === "pass" ? "ส่งเข้า passed ทันที" : "ตรวจภาพ/เสียงต่อ"}</p>
      ${rows ? `<ul class="mc-list">${rows}</ul>` : `<p class="mc-ok"><i class="ph-bold ph-check-circle"></i> metadata ตรงตามทุก Rule${mc.rules_count ? "" : " (ยังไม่มี Rule — เพิ่มได้ที่ Settings)"}</p>`}`;
  }

  async loadLogHistory() {
    try {
      const r = await fetch("/api/logs");
      const d = await r.json();
      const logs = d.logs || [];
      logs.slice(-500).forEach((l) => this.appendLog(l));
      this.logSeq = logs.length ? logs[logs.length - 1].seq : 0;
    } catch (e) { this.logSeq = 0; }
  }

  async fetchFiles() {
    try {
      const res = await fetch("/api/files");
      const data = await res.json();
      this.files = data.files || [];
      if (data.upload) document.dispatchEvent(new CustomEvent("qc:upload-limits", { detail: data.upload }));
      this.sources = data.sources || [];
      const names = new Set(this.files.map((f) => this.fileKey(f)));
      [...this.selected].forEach((n) => { if (!names.has(n)) this.selected.delete(n); });
      this.renderFileList();
    } catch (e) {
      console.error("Error fetching files:", e);
      this.fileList.innerHTML = '<div class="empty-list-state"><i class="ph ph-warning"></i><span>โหลดรายการไฟล์ไม่สำเร็จ</span></div>';
    }
  }

  /** key ของไฟล์: Offline = ชื่อไฟล์ · Online = "<ID>/<ชื่อไฟล์>" (ส่งให้ /api/qc/start ตรงๆ) */
  fileKey(f) {
    return f.ref || f.filename;
  }

  visibleFiles() {
    const q = (this.fileFilter.value || "").trim().toLowerCase();
    return this.files.filter((f) => !q || this.fileKey(f).toLowerCase().includes(q));
  }

  busyNames() {
    return new Set(this.jobs.filter((j) => j.status === "queued" || j.status === "running").map((j) => j.ref || j.filename));
  }

  jobStateFor(name) {
    const j = this.jobs.filter((x) => (x.ref || x.filename) === name && (x.status === "queued" || x.status === "running")).pop();
    return j ? j.status : null;
  }

  sourceBadge(f) {
    if (!f.source || f.source_kind !== "online") return '<span class="src-chip offline" title="Offline Folder (ในเครื่อง)">OFF</span>';
    return `<span class="src-chip online" title="Online Folder · ${this.escapeHtml(f.source)}">${this.escapeHtml(f.source)}</span>`;
  }

  renderFileList() {
    const vis = this.visibleFiles();
    const busy = this.busyNames();
    if (!this.files.length) {
      this.fileList.innerHTML = '<div class="empty-list-state"><i class="ph ph-folder-dashed"></i><span>ไม่พบไฟล์วิดีโอใน input/</span></div>';
    } else if (!vis.length) {
      this.fileList.innerHTML = '<div class="empty-list-state"><i class="ph ph-magnifying-glass"></i><span>ไม่พบไฟล์ที่ตรงกับคำค้น</span></div>';
    } else {
      const multi = (this.sources || []).some((s) => s.kind === "online");
      this.fileList.innerHTML = vis.map((f) => {
        const k = this.fileKey(f), isBusy = busy.has(k), other = !!f.claimed_by;
        return `
        <div class="file-row ${this.activeFilename === f.filename ? "active" : ""}" data-name="${this.escapeHtml(k)}" role="option">
          <input type="checkbox" ${this.selected.has(k) ? "checked" : ""} ${isBusy || other ? "disabled" : ""} aria-label="เลือก ${this.escapeHtml(k)}">
          ${multi ? this.sourceBadge(f) : ""}
          <span class="fname" title="${this.escapeHtml(k)}">${this.escapeHtml(f.filename)}</span>
          ${isBusy ? (this.jobStateFor(k) === "running" ? '<span class="verdict-chip run">กำลังตรวจ</span>' : '<span class="verdict-chip idle">รอคิว</span>')
            : other ? `<span class="verdict-chip idle" title="เครื่องอื่นจองไฟล์นี้ไว้">ตรวจโดย ${this.escapeHtml(f.claimed_by)}</span>` : ""}
          <span class="fsize">${this.fmtSize(f.size_mb)}</span>
        </div>`;
      }).join("");
      this.fileList.querySelectorAll(".file-row").forEach((row) => {
        const name = row.dataset.name;
        const cb = row.querySelector("input");
        cb.addEventListener("click", (e) => e.stopPropagation());
        cb.addEventListener("change", () => {
          cb.checked ? this.selected.add(name) : this.selected.delete(name);
          this.updateSelectionUI();
        });
        row.addEventListener("click", () => {
          // click on the row = toggle selection (picker modal)
          if (cb.disabled) return;
          cb.checked = !cb.checked;
          cb.dispatchEvent(new Event("change"));
        });
      });
    }
    this.updateSelectionUI();
  }

  updateSelectionUI() {
    const vis = this.visibleFiles();
    const n = this.selected.size;
    const selVisible = vis.filter((f) => this.selected.has(this.fileKey(f))).length;
    this.chkSelectAll.checked = vis.length > 0 && selVisible === vis.length;
    this.chkSelectAll.indeterminate = selVisible > 0 && selVisible < vis.length;
    this.btnStartQC.disabled = n === 0;
    this.btnStartLabel.textContent = (n === 0 ? "เลือกไฟล์ก่อน" : (n === 1 ? "เริ่มตรวจ 1 ไฟล์" : `เริ่มตรวจ ${n} ไฟล์`))
      + (n && this.scopeForStart() ? " (บางส่วน)" : "");
    this.fileSummary.textContent = `เลือกแล้ว ${n}/${this.files.length} ไฟล์${n ? "" : " • คลิกเพื่อเลือกไฟล์ที่จะตรวจ"}`;
  }

  fmtSize(mb) {
    mb = +mb;
    return mb >= 1024 ? `${(mb / 1024).toFixed(2)} GB` : `${mb.toFixed(mb < 10 ? 2 : 1)} MB`;
  }

  renderTechMetadata(data) {
    this.renderFacts(data);
  }

  async fetchSettings() {
    try {
      const res = await fetch("/api/settings");
      if (!res.ok) return;
      const data = await res.json();
      this.presets = data.presets || {};
      this.schema = data.schema || { groups: [], params: [] };
      this.currentSettings = data.current || {};
      this.lockedKeys = new Set(data.locked || []);
      this.managedKeys = new Set(data.managed || []);      // Desktop: ค่ากลางจาก Web App (อ่านอย่างเดียว)
      this.isAdminView = !!data.is_admin_view;
      this.renderPresetsCards();
      this.renderSettingsForm();
      this.applySettingsToForm(this.currentSettings);
    } catch (e) {
      console.error("Error loading settings:", e);
    }
  }

  renderPresetsCards() {
    this.presetCardsGrid.innerHTML = "";
    const canEdit = window.QC && QC.can("settings.edit");
    for (const [key, p] of Object.entries(this.presets).sort((a, b) => (a[1].order ?? 99) - (b[1].order ?? 99))) {
      const card = document.createElement("div");
      card.className = "preset-card";
      card.dataset.preset = key;
      card.innerHTML = `
        <div class="preset-card-header">
          <h4>${this.escapeHtml(p.name)}</h4>
          <i class="ph-bold ph-arrow-circle-right"></i>
        </div>
        <p>${this.escapeHtml(p.description)}</p>
        ${(p.highlights || []).length ? `<div class="hl">${p.highlights.map((h) => `<span>${this.escapeHtml(h)}</span>`).join("")}</div>` : ""}
        ${p.reference ? `<div class="ref">อ้างอิง: ${this.escapeHtml(p.reference)}</div>` : ""}`;
      card.addEventListener("click", () => {
        if (!canEdit) { this.showToast("คุณไม่มีสิทธิ์ปรับเกณฑ์ QC", "error"); return; }
        document.querySelectorAll(".preset-card").forEach((c) => c.classList.remove("active"));
        card.classList.add("active");
        this.applySettingsToForm(p.settings);
        this.showToast(`นำเกณฑ์ "${p.name}" มาใช้แล้ว — กด “บันทึกค่ากลาง” เพื่อใช้งานจริง`, "info");
      });
      this.presetCardsGrid.appendChild(card);
    }
    this.markActivePreset();
  }

  /** ไฮไลต์ preset ที่ค่าปัจจุบันตรงทุกตัว */
  markActivePreset() {
    const cur = this.currentSettings || {};
    for (const card of this.presetCardsGrid.querySelectorAll(".preset-card")) {
      const p = this.presets[card.dataset.preset];
      const same = p && Object.entries(p.settings).every(([k, v]) => !(k in cur) || cur[k] === v);
      card.classList.toggle("active", !!same);
    }
  }

  /** สร้างฟอร์มจาก schema (parameters.py) — ไม่มี input hardcode ใน HTML */
  renderSettingsForm() {
    // แต่ละแท็บย่อยมีฟอร์มของตัวเอง ([data-set-form]) — กลุ่มถูกวางตาม group.section จาก parameters.py
    const forms = {};
    document.querySelectorAll("[data-set-form]").forEach((f) => { f.innerHTML = ""; forms[f.dataset.setForm] = f; });
    this.inputs = {};
    this.valLabels = {};
    const canEdit = window.QC && QC.can("settings.edit");
    const byGroup = {};
    for (const p of this.schema.params) (byGroup[p.group] = byGroup[p.group] || []).push(p);
    for (const g of this.schema.groups) {
      const params = byGroup[g.key] || [];
      if (!params.length || g.key === "rules") continue;   // กฎ Pass/Fail อยู่ในการ์ด "กฎตัดสิน Pass / Fail" (Tier 2)
      const form = forms[g.section] || forms.system;
      const sec = document.createElement("section");
      sec.className = "set-group";
      sec.dataset.group = g.key;
      const allAdv = params.every((p) => p.level === "advanced");
      sec.innerHTML = `<header><h4><i class="ph-bold ${g.icon}"></i> ${this.escapeHtml(g.label)}</h4>
        ${allAdv ? '<span class="adv-tag">Administrator</span>' : ""}</header>
        <div class="set-grid"></div>`;
      const grid = sec.querySelector(".set-grid");
      for (const p of params) grid.appendChild(this.buildParamControl(p, canEdit && (p.level !== "personal" || this.isAdminView)));
      form.appendChild(sec);
    }
    for (const f of Object.values(forms)) f.closest(".set-frame")?.classList.toggle("empty", !f.children.length);
    if (typeof RulesUI !== "undefined") RulesUI.renderFocus();
    document.getElementById("settingsLockNote").classList.toggle("hidden", !!canEdit);
    document.getElementById("settingsAdvNote").classList.toggle("hidden", !this.isAdminView);
    this.btnSaveSettings.disabled = !canEdit;
    this.btnResetSettings.disabled = !canEdit;
    this.refreshSettingsNav();
  }

  /** แท็บย่อยของหน้า Settings — ซ่อนแท็บที่ไม่มีการ์ดให้ผู้ใช้นี้เห็น · จำแท็บล่าสุดไว้ใน localStorage */
  initSettingsNav() {
    this.setNav = document.getElementById("setNav");
    if (!this.setNav) return;
    this.setNav.addEventListener("click", (e) => {
      const b = e.target.closest("button[data-sec]");
      if (b) this.showSettingsSection(b.dataset.sec, true);
    });
    this.setNav.addEventListener("keydown", (e) => {   // ← → เลื่อนแท็บ
      if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
      const tabs = [...this.setNav.querySelectorAll("button[data-sec]:not(.hidden)")];
      const i = tabs.indexOf(document.activeElement);
      if (i < 0) return;
      const n = tabs[(i + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
      n.focus();
      this.showSettingsSection(n.dataset.sec, true);
    });
    this.refreshSettingsNav();
  }

  refreshSettingsNav() {
    if (!this.setNav) return;
    const shown = (el) => !el.classList.contains("hidden") && !el.classList.contains("empty");
    let first = null;
    this.setNav.querySelectorAll("button[data-sec]").forEach((b) => {
      const pane = document.querySelector(`.set-pane[data-sec="${b.dataset.sec}"]`);
      const ok = !!pane && [...pane.children].some(shown);
      b.classList.toggle("hidden", !ok);
      if (ok && !first) first = b.dataset.sec;
    });
    // มีแท็บเดียว (เช่นผู้ใช้ที่ไม่มีสิทธิ์ settings.view) -> ไม่ต้องแสดงแถบแท็บ
    this.setNav.closest(".set-toolbar")?.classList.toggle("single", this.setNav.querySelectorAll("button[data-sec]:not(.hidden)").length < 2);
    let want = this.setSection;
    try { want = want || localStorage.getItem("qc.settingsSection"); } catch (e) { /* ignore */ }
    const avail = (s) => s && this.setNav.querySelector(`button[data-sec="${s}"]:not(.hidden)`);
    this.showSettingsSection(avail(want) ? want : (first || "personal"));
  }

  showSettingsSection(sec, remember = false) {
    this.setSection = sec;
    if (remember) try { localStorage.setItem("qc.settingsSection", sec); } catch (e) { /* ignore */ }
    this.setNav.querySelectorAll("button[data-sec]").forEach((b) => {
      const on = b.dataset.sec === sec;
      b.classList.toggle("active", on);
      b.setAttribute("aria-selected", on ? "true" : "false");
      b.tabIndex = on ? 0 : -1;
    });
    document.querySelectorAll(".set-pane").forEach((p) => p.classList.toggle("active", p.dataset.sec === sec));
    // ปุ่มบันทึกค่ากลาง / หมายเหตุสิทธิ์ แสดงเฉพาะหมวดที่เป็นค่ากลาง
    document.getElementById("setGlobalActions")?.classList.toggle("off", sec === "personal");
    document.getElementById("setNotes")?.classList.toggle("off", sec === "personal");
  }

  mainCtx() { return { inputs: this.inputs, labels: this.valLabels, prefix: "set_", params: this.schema.params, main: true }; }
  prefCtx() { return { inputs: this.prefInputs, labels: this.prefLabels, prefix: "pref_", params: this.prefs.schema.params, main: false }; }

  buildParamControl(p, canEdit, ctx = this.mainCtx()) {
    const id = `${ctx.prefix}${p.key}`;
    const locked = ctx.main && this.lockedKeys && this.lockedKeys.has(p.key);
    const wrap = document.createElement("div");
    wrap.className = `set-item ${p.level === "advanced" ? "adv" : ""} ${p.level === "personal" && ctx.main ? "personal-default" : ""}`;
    const tip = [p.help, p.min !== null && p.min !== undefined && p.type !== "bool" && p.type !== "choice" ? `ช่วงที่ตั้งได้ ${p.min} – ${p.max}${p.unit ? " " + p.unit : ""}` : "",
      `ค่าเริ่มต้น: ${p.default === null ? "Auto" : p.default}`, `คีย์: ${p.key}`].filter(Boolean).join("\n");
    wrap.innerHTML = `<div class="row"><label for="${id}">${this.escapeHtml(p.label)} <span class="tip-ico" tabindex="0" role="img" aria-label="${this.escapeHtml(tip)}" data-tip="${this.escapeHtml(tip)}"><i class="ph-bold ph-info"></i></span>${p.level === "personal" && ctx.main
      ? ' <span class="scope-tag personal" title="ผู้ใช้แต่ละคนปรับทับได้ที่ ค่าส่วนตัวของฉัน">ค่าเริ่มต้นของค่าส่วนตัว</span>' : ""}</label><span class="val" id="${ctx.prefix}val_${p.key}"></span></div>`;
    let el;
    if (p.type === "bool") {
      const l = document.createElement("label");
      l.className = "toggle-wrap";
      l.innerHTML = `<input type="checkbox" id="${id}"><span>เปิดใช้งาน</span>`;
      wrap.appendChild(l);
      el = l.querySelector("input");
      el.addEventListener("change", () => this.updateInputLabel(p.key, el.checked, ctx));
    } else if (p.type === "choice") {
      el = document.createElement("select");
      el.className = "form-control";
      const names = { ui_loud_series: { s: "Short-term (3 s)", m: "Momentary (400 ms)" },
        ui_feed_filter: { all: "ทั้งหมด", active: "กำลังทำ / รอคิว", bad: "Failed (ยังไม่แก้)", ok: "Success", old: "รอบเก่า" },
        transfer_mode: { move: "ย้าย (move)", copy: "คัดลอก (copy)" },
        ui_theme: { dark: "มืด (Default)", neon: "Sci-Fi นีออน", amber: "Terminal อำพัน", light: "สว่าง" },
        ui_lang: { th: "ไทย", en: "English" },
        auth_registration: { open: "open — สมัครแล้วใช้ได้ทันที", approval: "approval — รออนุมัติ", closed: "closed — Admin สร้างให้เท่านั้น" } }[p.key] || {};
      el.innerHTML = p.choices.map((c) => `<option value="${c}">${this.escapeHtml(names[c] || c)}</option>`).join("");
      el.dataset.names = JSON.stringify(names);
      wrap.appendChild(el);
      el.addEventListener("change", () => this.updateInputLabel(p.key, el.value, ctx));
    } else if (p.type === "int_or_auto") {
      el = document.createElement("select");
      el.className = "form-control";
      const opts = ['<option value="auto">Auto Detect</option>'];
      for (let i = p.min || 1; i <= (p.max || 16); i++) opts.push(`<option value="${i}">${i} ${p.unit || ""}</option>`);
      el.innerHTML = opts.join("");
      wrap.appendChild(el);
      el.addEventListener("change", () => this.updateInputLabel(p.key, el.value, ctx));
    } else if (p.type === "text") {   // หลายบรรทัด (Mapping Path ของ Online Folder)
      el = document.createElement("textarea");
      el.className = "form-control mono-area";
      el.rows = 4;
      el.spellcheck = false;
      el.placeholder = "QC_NAS | /Volumes/QC_NAS | \\\\nas01\\QC_NAS | /mnt/qc_nas";
      wrap.appendChild(el);
      el.addEventListener("input", () => this.updateInputLabel(p.key, el.value, ctx));
    } else if (p.type === "str" || p.type === "path") {
      el = document.createElement("input");
      el.type = "text";
      el.className = "form-control";
      el.spellcheck = false;
      if (p.type === "path") {   // Browse: เลือกโฟลเดอร์บน Server (Administrator)
        const row = document.createElement("div");
        row.className = "path-field";
        const b = document.createElement("button");
        b.type = "button";
        b.className = "btn btn-ghost btn-tiny";
        b.innerHTML = '<i class="ph-bold ph-folder-open"></i> Browse';
        b.addEventListener("click", async () => {
          const picked = await window.FolderPicker.open(el.value, p.label);
          if (picked !== null) { el.value = picked; this.updateInputLabel(p.key, el.value, ctx); }
        });
        row.append(el, b);
        wrap.appendChild(row);
        el._browse = b;
      } else wrap.appendChild(el);
      el.addEventListener("input", () => this.updateInputLabel(p.key, el.value, ctx));
    } else {
      el = document.createElement("input");
      el.type = "range";
      el.min = p.min; el.max = p.max; el.step = p.step || 1;
      const num = document.createElement("input");   // พิมพ์ค่าตรงๆ ได้ (sync กับ slider)
      num.type = "number"; num.min = p.min; num.max = p.max; num.step = p.step || 1;
      num.className = "form-control compact num-box";
      num.setAttribute("aria-label", `${p.label} (ตัวเลข)`);
      const row = document.createElement("div");
      row.className = "range-field";
      row.append(el, num);
      wrap.appendChild(row);
      el._num = num;
      el.addEventListener("input", () => { num.value = el.value; this.updateInputLabel(p.key, el.value, ctx); });
      num.addEventListener("change", () => {
        let v = parseFloat(num.value);
        if (isNaN(v)) v = parseFloat(el.value);
        v = Math.min(p.max, Math.max(p.min, v));
        el.value = v; num.value = el.value;
        this.updateInputLabel(p.key, el.value, ctx);
      });
    }
    el.id = id;
    el.dataset.key = p.key;
    el.dataset.type = p.type;
    const managed = ctx.main && this.managedKeys && this.managedKeys.has(p.key);
    if (!canEdit || locked || managed) { el.disabled = true; if (el._num) el._num.disabled = true; if (el._browse) el._browse.disabled = true; }
    if (locked || managed) {
      const l = document.createElement("div");
      l.className = "lock";
      l.innerHTML = locked ? '<i class="ph-bold ph-lock"></i> ล็อกด้วย environment variable'
        : '<i class="ph-bold ph-cloud"></i> ค่ากลางจาก Web App (แก้ที่ Web)';
      wrap.appendChild(l);
    }
    ctx.inputs[p.key] = el;
    ctx.labels[p.key] = wrap.querySelector(`#${ctx.prefix}val_${p.key}`);
    return wrap;
  }

  applySettingsToForm(s) {
    for (const [k, v] of Object.entries(s)) {
      const el = this.inputs[k];
      if (el) {
        if (el.type === "checkbox") el.checked = !!v;
        else el.value = v === null ? "auto" : v;
        if (el._num) el._num.value = el.value;
      }
      this.updateInputLabel(k, el && el.type === "checkbox" ? el.checked : v);
    }
  }

  updateInputLabel(key, val, ctx = this.mainCtx()) {
    // live indicators on Monitoring tab
    if (ctx.main && key === "luma_black_threshold") this.dispLumaThresh.textContent = `${parseFloat(val).toFixed(1)} Y`;
    if (ctx.main && key === "min_black_pixel_ratio") this.dispBlackRatio.textContent = `${Math.round(parseFloat(val) * 100)} %`;
    if (ctx.main && key === "min_black_duration") this.dispMinBlack.textContent = this.fmtBlackDur(val);
    const lbl = ctx.labels[key];
    if (!lbl) return;
    const p = ctx.params.find((x) => x.key === key) || {};
    const f = (n, d) => {
      const step = p.step || 1;
      const dec = d !== undefined ? d : (step >= 1 ? 0 : (String(step).split(".")[1] || "").length);
      return parseFloat(n).toFixed(dec);
    };
    let txt;
    if (p.type === "bool") txt = val ? "เปิด" : "ปิด";
    else if (p.type === "int_or_auto") txt = val === "auto" || val === null ? "Auto" : `${val} ${p.unit || ""}`;
    else if (p.type === "str" || p.type === "text" || p.type === "path" || p.type === "choice") txt = "";
    else if (key === "min_black_duration") txt = this.fmtBlackDur(val);
    else if (key === "loudness_tolerance_lu") txt = `±${f(val)} LU`;
    else if (key === "momentary_max_lufs" && parseFloat(val) === 0) txt = "ปิด";
    else txt = `${f(val)} ${p.unit || ""}`.trim();
    lbl.textContent = txt;
  }

  fmtBlackDur(v) {
    const s = parseFloat(v);
    if (!s) return "ทุกเฟรม";
    const frames = Math.round(s * 25);
    return `${s.toFixed(2)} s (${frames} เฟรม)`;
  }

  readInput(el) {
    const t = el.dataset.type;
    if (t === "int_or_auto") return el.value === "auto" ? null : parseInt(el.value);
    if (t === "bool") return el.checked;
    if (t === "str" || t === "text" || t === "path" || t === "choice") return el.value;
    if (t === "int") return parseInt(el.value);
    return parseFloat(el.value);
  }

  getFormSettings() {
    const s = {};
    for (const [k, el] of Object.entries(this.inputs)) {
      if (!el || el.disabled) continue;
      s[k] = this.readInput(el);
    }
    return s;
  }

  // =========================================================
  // ค่าส่วนตัว (มีผลเฉพาะบัญชีผู้ใช้คนนี้) — /api/me/prefs
  // =========================================================
  async fetchPrefs(applyView = false) {
    try {
      const r = await fetch("/api/me/prefs");
      if (!r.ok) return;
      this.prefs = await r.json();
      this.prefResets.clear();
      this.renderPrefsForm();
      this.applyPrefs(applyView);
    } catch (e) { console.error("prefs", e); }
  }

  renderPrefsForm() {
    const form = document.getElementById("prefsForm");
    form.innerHTML = "";
    this.prefInputs = {};
    this.prefLabels = {};
    const ctx = this.prefCtx();
    const { schema, values, defaults, overrides } = this.prefs;
    const byGroup = {};
    for (const p of schema.params) (byGroup[p.group] = byGroup[p.group] || []).push(p);
    for (const g of schema.groups) {
      const params = byGroup[g.key] || [];
      if (!params.length) continue;
      const sec = document.createElement("section");
      sec.className = "set-group";
      sec.innerHTML = `<header><h4><i class="ph-bold ${g.icon}"></i> ${this.escapeHtml(g.label)}</h4></header><div class="set-grid"></div>`;
      const grid = sec.querySelector(".set-grid");
      for (const p of params) {
        const item = this.buildParamControl(p, true, ctx);
        const own = Object.prototype.hasOwnProperty.call(overrides, p.key) && !this.prefResets.has(p.key);
        item.classList.toggle("overridden", own);
        const foot = document.createElement("div");
        foot.className = "pref-foot";
        foot.innerHTML = `<span class="dim">ค่ากลาง: <b class="mono">${this.escapeHtml(this.fmtPref(p, defaults[p.key]))}</b></span>
          ${own ? `<span class="scope-tag personal">ปรับแล้ว</span><button type="button" class="btn btn-ghost btn-tiny" data-reset="${p.key}">ใช้ค่ากลาง</button>` : ""}`;
        item.appendChild(foot);
        grid.appendChild(item);
      }
      form.appendChild(sec);
    }
    for (const [k, v] of Object.entries(values)) {
      const el = this.prefInputs[k];
      if (!el) continue;
      const shown = this.prefResets.has(k) ? defaults[k] : v;
      if (el.type === "checkbox") el.checked = !!shown; else el.value = shown;
      if (el._num) el._num.value = el.value;
      this.updateInputLabel(k, el.type === "checkbox" ? el.checked : shown, ctx);
    }
    form.querySelectorAll("[data-reset]").forEach((b) => b.addEventListener("click", () => {
      this.prefResets.add(b.dataset.reset);
      this.renderPrefsForm();
      this.showToast("จะกลับไปใช้ค่ากลาง — กด “บันทึกค่าส่วนตัว” เพื่อยืนยัน", "info");
    }));
  }

  fmtPref(p, v) {
    if (p.type === "bool") return v ? "เปิด" : "ปิด";
    if (p.type === "choice") {
      const el = this.prefInputs[p.key];
      const names = el && el.dataset.names ? JSON.parse(el.dataset.names) : {};
      return names[v] || String(v);
    }
    return `${v}${p.unit ? " " + p.unit : ""}`;
  }

  /** ใช้ค่าส่วนตัวกับหน้าจอ — applyView=true ตอนโหลดครั้งแรก/หลังบันทึก (ตัวกรอง/กราฟเริ่มต้น) */
  applyPrefs(applyView) {
    const v = this.prefs.values || {};
    if (window.QCi18n) QCi18n.fromPrefs(this.prefs.overrides || {});   // ค่าที่บัญชีตั้งไว้ชนะ / ไม่ได้ตั้ง = ใช้ค่าในเครื่อง
    if (v.error_shot_pre_roll !== undefined) document.getElementById("shotPre").value = v.error_shot_pre_roll;
    if (v.error_shot_post_roll !== undefined) document.getElementById("shotPost").value = v.error_shot_post_roll;
    if (v.ui_toast_seconds) this.toastMs = v.ui_toast_seconds * 1000;
    if (v.ui_log_autoscroll !== undefined) { this.autoScroll = !!v.ui_log_autoscroll; if (this.chkAutoScroll) this.chkAutoScroll.checked = this.autoScroll; }
    if (!applyView) return;
    if (v.ui_feed_filter && this.feedStatus) { this.feedStatus.value = v.ui_feed_filter; this._feedHtml = null; this.renderJobs(); }
    if (v.ui_loud_series) {
      document.querySelectorAll(".seg-toggle .seg[data-series]").forEach((x) => x.classList.toggle("active", x.dataset.series === v.ui_loud_series));
      this.loudGraph.setSeries(v.ui_loud_series);
    }
  }

  async postPrefs(body, okMsg) {
    try {
      const r = await fetch("/api/me/prefs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const d = await r.json();
      if (!r.ok && r.status !== 207) { this.showToast(d.error || Object.values(d.rejected || {}).join(", ") || "บันทึกไม่สำเร็จ", "error"); return; }
      this.prefs = d;
      this.prefResets.clear();
      this.renderPrefsForm();
      this.applyPrefs(true);
      const rej = Object.entries(d.rejected || {});
      this.showToast(rej.length ? `บันทึกบางค่าไม่ได้: ${rej.map(([k, m]) => `${k} (${m})`).join(", ")}` : okMsg, rej.length ? "error" : "success");
    } catch (e) { this.showToast("เชื่อมต่อเซิร์ฟเวอร์ไม่ได้", "error"); }
  }

  savePrefs() {
    const body = {};
    for (const [k, el] of Object.entries(this.prefInputs)) {
      if (this.prefResets.has(k)) { body[k] = null; continue; }
      const val = this.readInput(el);
      if (val !== this.prefs.values[k]) body[k] = val;
    }
    if (!Object.keys(body).length) { this.showToast("ไม่มีค่าที่เปลี่ยน", "info"); return; }
    this.postPrefs(body, "บันทึกค่าส่วนตัวแล้ว — มีผลเฉพาะบัญชีคุณ");
  }

  async resetAllPrefs() {
    const keys = Object.keys(this.prefs.overrides || {});
    if (!keys.length) { this.showToast("ใช้ค่ากลางอยู่แล้วทุกค่า", "info"); return; }
    if (!(await this.confirmDialog(`ล้างค่าส่วนตัว ${keys.length} ค่า แล้วกลับไปใช้ค่ากลาง?`, { title: "ใช้ค่ากลางทั้งหมด" }))) return;
    this.postPrefs(Object.fromEntries(keys.map((k) => [k, null])), "กลับไปใช้ค่ากลางทั้งหมดแล้ว");
  }

  async saveSettingsToServer() {
    const settings = this.getFormSettings();
    try {
      const res = await fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(settings),
      });
      const data = await res.json();
      if (data.settings) {
        this.currentSettings = data.settings;
        this.applySettingsToForm(this.currentSettings);
        this.markActivePreset();
        if (typeof RulesUI !== "undefined") RulesUI.renderFocus();
      }
      const rej = Object.entries(data.rejected || {});
      if (res.ok && !rej.length) this.showToast("บันทึกค่ากลางแล้ว", "success");
      else if (rej.length) this.showToast(`บันทึกบางค่าไม่ได้: ${rej.map(([k, v]) => `${k} (${v})`).join(", ")}`, "error");
      else this.showToast(data.error || "บันทึกไม่สำเร็จ", "error");
      if (Object.keys(data.applied || {}).some((k) => (this.prefs.defaults || {})[k] !== undefined)) this.fetchPrefs();
      if (Object.keys(data.applied || {}).some((k) => k.endsWith("_dir") || k === "transfer_mode" || k === "auto_sort")) {
        this.fetchFiles(); this.fetchDisposition();
      }
    } catch (e) {
      this.showToast("บันทึกไม่สำเร็จ: " + e.message, "error");
    }
  }

  resetSettingsToDefault() {
    const def = {};
    for (const p of this.schema.params) if (p.scope === "qc") def[p.key] = p.default;
    this.applySettingsToForm(def);
    this.showToast("คืนค่าเริ่มต้นแล้ว (เกณฑ์ QC) — กดบันทึกเพื่อใช้งาน", "info");
  }

  // =========================================================
  // REAL-TIME SERVER-SENT EVENTS (SSE)
  // =========================================================
  connectSSE() {
    if (this.eventSource) {
      this.eventSource.close();
    }

    this.eventSource = new EventSource(`/api/qc/events?since=${this.logSeq || 0}`);

    this.eventSource.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);
        this.handleEngineUpdate(data);
      } catch (e) {
        console.error("SSE parse error:", e);
      }
    };

    this.eventSource.onerror = () => {
      // Reconnect handled automatically by browser
    };
  }

  handleEngineUpdate(data) {
    const { jobs, status, new_logs, max_workers } = data;
    if (new_logs && new_logs.length) new_logs.forEach((log) => this.appendLog(log));
    if (Array.isArray(jobs)) this.applyJobs(jobs, max_workers);
    this.updateGlobalStatus(status || "idle");
  }

  applyJobs(jobs, maxWorkers) {
    const prev = this.lastJobStatus;
    this.jobs = jobs;
    this.jobsById = Object.fromEntries(jobs.map((j) => [j.id, j]));
    const finishedNow = [];
    jobs.forEach((j) => {
      const was = prev[j.id];
      if (was && was !== j.status && ["completed", "error", "cancelled"].includes(j.status)) finishedNow.push(j);
      prev[j.id] = j.status;
    });
    this.renderJobs();
    if (maxWorkers) this.renderWorkerSelect(maxWorkers);

    // detail panel follows the selected job (or the first running one when nothing is selected)
    const follow = this.viewJobId ? this.jobsById[this.viewJobId]
      : (this.selectedKey ? null : jobs.find((j) => j.status === "running"));
    if (follow && follow.status === "running") {
      if (!this.selectedKey) { this.selectedKey = follow.id; this.viewJobId = follow.id; this.renderJobs(); }
      this.activeFilename = follow.filename;
      this.activeFileName.textContent = follow.filename;
      this.renderLive(follow);
    }

    finishedNow.forEach((j) => {
      if (j.status === "completed") {
        this.showToast(`${j.filename}: ${j.verdict}${j.disposition === "passed" ? " → เก็บใน passed" : ""}`, j.verdict === "FAILED" ? "error" : "success");
      } else if (j.status === "error") {
        this.showToast(`${j.filename}: ประมวลผลไม่สำเร็จ`, "error");
      } else {
        this.showToast(`${j.filename}: ยกเลิกแล้ว`, "info");
      }
    });
    if (finishedNow.length) {
      this.fetchReports();
      this.fetchFeed();
      setTimeout(() => { this.fetchDisposition(); if (QC.can("qc.run")) this.fetchFiles(); }, 500);
      const done = finishedNow.filter((j) => j.status === "completed").pop();
      if (done && (!this.viewJobId || this.viewJobId === done.id)) { this.selectedKey = done.id; this.viewJobId = done.id; this.showJobResult(done); }
    }
    const busyKey = jobs.filter((x) => x.status === "queued" || x.status === "running").map((x) => x.filename + ":" + x.status).join("|");
    if (finishedNow.length === 0 && this._fileListBusyKey !== busyKey) {
      this._fileListBusyKey = busyKey;
      this.renderFileList();
    }
    // งานใหม่ที่ Loop (Auto) ส่งเข้ามาและยังไม่อยู่ใน feed -> ดึง feed ใหม่ให้มี dispo/ข้อมูลครบ
    if (jobs.some((j) => !this.feed.some((f) => f.key === j.id) && j.status !== "queued" && j.status !== "running")) {
      if (!this._feedRefetch) this._feedRefetch = setTimeout(() => { this._feedRefetch = null; this.fetchFeed(); }, 800);
    }
  }

  async pollJobs() {
    try {
      const r = await fetch("/api/qc/jobs");
      const d = await r.json();
      this.applyJobs(d.jobs || [], d.max_workers);
    } catch (e) { /* ignore */ }
  }

  renderWorkerSelect(current) {
    if (this._workerOptsFor === undefined) {
      this.selWorkers.innerHTML = [1, 2, 3, 4, 6, 8].map((n) => `<option value="${n}">${n} ไฟล์</option>`).join("");
      this._workerOptsFor = true;
    }
    if (document.activeElement !== this.selWorkers) this.selWorkers.value = String(current);
  }

  async setWorkers(n) {
    const r = await fetch("/api/qc/workers", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ max_workers: parseInt(n) }) });
    const d = await r.json();
    if (r.ok) this.showToast(`ตรวจพร้อมกันสูงสุด ${d.max_workers} ไฟล์`, "info");
  }

  renderJobs() {
    const all = this.feedItems().filter((it) => this.inFeedRange(it));
    const running = all.filter((j) => j.status === "running").length;
    const queued = all.filter((j) => j.status === "queued").length;
    const failed = all.filter((j) => this.itemCategory(j) === "bad").length;
    this.queueSummaryTag.textContent = `${all.length}`;
    const badge = document.getElementById("pendingBadge");
    if (badge) { badge.textContent = failed; badge.style.display = failed ? "" : "none"; }
    this.queueSubtitle.textContent = all.length
      ? `กำลังตรวจ ${running} • รอคิว ${queued} • Failed รอแก้ ${failed}`
      : "ยังไม่มีงาน — โหมด Manual: กด \"เลือกไฟล์ตรวจ\" · โหมด Auto: วางไฟล์ในโฟลเดอร์ Input";
    const q = (this.feedFilter.value || "").trim().toLowerCase();
    const cat = this.feedStatus.value;
    const items = all.filter((it) => (!q || String(it.filename).toLowerCase().includes(q)) && (cat === "all" || this.itemCategory(it) === cat));
    if (!items.length) {
      this._feedHtml = null;
      const rg = this.feedRange();
      const filtered = all.length || rg.since !== null || rg.until !== null || rg.mine;
      this.jobList.innerHTML = `<div class="empty-list-state"><i class="ph ph-tray"></i><span>${filtered ? "ไม่พบรายการที่ตรงกับตัวกรอง" : "ยังไม่มีรายการตรวจ"}</span></div>`;
      return;
    }
    // Force แล้ว = ไฟล์ถูกส่งเข้า passed โดยไม่ตรวจใหม่ -> การ์ดเปลี่ยนสี (รอบปัจจุบันเท่านั้น)
    const isForced = (j) => !j.superseded && (j.dispo || j.disposition) === "passed" && !!j.forced_by;
    const chip = (j) => {
      if (j.status === "queued") return '<span class="verdict-chip idle">รอคิว</span>';
      if (j.status === "running") return `<span class="verdict-chip run">${j.stage === "Metadata Check" ? "Metadata" : "กำลังตรวจ"}</span>`;
      if (j.status === "cancelled") return '<span class="verdict-chip idle">ยกเลิก</span>';
      if (isForced(j)) return `<span class="verdict-chip ok forced" title="Force → passed · ผลตรวจเดิม: ${this.escapeHtml(j.verdict || "-")}"><i class="ph-bold ph-lightning"></i> SUCCESS</span>`;
      const v = j.status === "error" ? "ERROR" : (j.verdict || "ERROR");
      return `<span class="verdict-chip ${v === "PASSED" ? "ok" : v === "WARNING" ? "warn" : "bad"}">${v}</span>`;
    };
    const dispoTxt = (j) => {
      if (j.superseded) return '<span class="dispo dim"><i class="ph-bold ph-clock-counter-clockwise"></i> รอบเก่า — ตรวจใหม่แล้ว</span>';
      const d = j.dispo || j.disposition;
      if (d === "partial" || (j.scope_text && !d)) return `<span class="dispo partial" title="ตรวจเฉพาะ: ${this.escapeHtml(j.scope_text || "")} — ไฟล์อยู่ที่ Input (ไม่แยกไป passed / failed)"><i class="ph-bold ph-list-checks"></i> ตรวจบางส่วน</span>`;
      if (d === "passed" && j.forced_by) return `<span class="dispo warn"><i class="ph-bold ph-lightning"></i> Force → passed (${this.escapeHtml(j.forced_by)})</span>`;
      return { passed: '<span class="dispo ok"><i class="ph-bold ph-check"></i> Success</span>',
               failed: '<span class="dispo bad"><i class="ph-bold ph-x-square"></i> Failed</span>',
               requeued: '<span class="dispo"><i class="ph-bold ph-arrows-clockwise"></i> รอตรวจใหม่</span>' }[d] || "";
    };
    const when = (t) => t ? new Date(t * 1000).toLocaleString((window.QCi18n ? QCi18n.locale() : "th-TH"), { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
    const mcTag = (j) => {
      const mc = j.metadata_check;
      if (!mc || mc.enabled === false) return "";
      return mc.passed
        ? `<span class="mc-tag ${mc.warnings ? "warn" : "ok"}" title="Metadata Check">META ${mc.warnings ? "⚠ " + mc.warnings : "✓"}</span>`
        : `<span class="mc-tag bad" title="Metadata Check ไม่ผ่าน">META ✗ ${mc.errors}</span>`;
    };
    const html = items.map((j) => {
      const active = j.status === "running" || j.status === "queued";
      const issues = j.issues || [];
      // รายละเอียด Error ซ่อนไว้ก่อน — กดปุ่ม "รายละเอียด" เพื่อเปิด/ปิด (จำสถานะต่อการ์ด)
      const open = this.expanded.has(j.key);
      const lvls = j.issue_levels || [];
      const nFail = issues.filter((_, n) => lvls[n] !== "warn").length, nWarn = issues.length - nFail;
      const hasDetail = !active && (issues.length > 0 || !!j.error);
      const shown = open && !active ? issues : [];
      const failedNow = !active && !j.superseded && this.itemCategory(j) === "bad";
      const full = !j.scope_text;          // ตรวจบางส่วน: ไม่มี Update / Force
      const canUp = full && failedNow && QC.can("qc.run"), canForce = full && failedNow && QC.can("qc.force");
      return `
      <div class="feed-item job-card ${j.superseded ? "superseded" : ""} ${isForced(j) ? "forced v-PASSED" : (j.verdict ? "v-" + j.verdict : "")} ${j.status} ${j.progress === 0 ? "p0" : ""} ${this.selectedKey === j.key ? "selected" : ""}"
           data-key="${this.escapeHtml(j.key)}" role="option" tabindex="0" aria-selected="${this.selectedKey === j.key}">
        <div class="job-head"><span class="job-name" title="${this.escapeHtml(j.filename)}"><i class="ph-bold ph-file-video"></i> ${this.escapeHtml(j.filename)}</span>${chip(j)}</div>
        ${active ? `<div class="job-bar"><span style="width:${j.progress}%"></span></div>` : ""}
        <div class="job-meta">
          ${active ? `<span>${j.progress}%</span>` : `<span>${when(j.time)}</span>`}
          ${j.status === "running" ? `<span>เหลือ ~${j.eta_sec > 0 ? this.formatSeconds(j.eta_sec) : "--:--"}</span><span>TC ${this.toTimecode(j.current_time || 0)}</span>` : ""}
          ${j.status === "queued" ? "<span>รอเครื่องว่าง</span>" : ""}
          ${j.qc_mode === "metadata_only" ? '<span class="mc-tag">Metadata only</span>' : ""}
          ${mcTag(j)}
          ${dispoTxt(j)}
          ${j.submitted_by && j.submitted_by.name ? `<span class="dim" title="ผู้สั่งตรวจ"><i class="ph ph-user"></i> ${this.escapeHtml(j.submitted_by.name)}</span>` : ""}
        </div>
        ${shown.length && !active ? `<ul class="job-issues">${shown.map((i, n) => {
          const lv = (j.issue_levels || [])[n];
          return `<li class="${lv ? "lv-" + lv : ""}"${lv === "warn" ? ' title="Warning — ไม่ทำให้ไฟล์ไม่ผ่าน"' : lv === "fail" ? ' title="Fail (Focus Value) — ทำให้ไฟล์ไม่ผ่าน"' : ""}>${this.escapeHtml(i)}</li>`;
        }).join("")}</ul>` : ""}
        ${open && j.error && !active ? `<div class="job-issues bad-text">${this.escapeHtml(j.error)}</div>` : ""}
        ${hasDetail || (active && !j.remote) || j.remote || canUp || canForce ? `<div class="job-actions">
          ${canUp ? `<button class="btn btn-tiny btn-approve" data-act="update" title="แก้ไฟล์แล้ว — ตรวจใหม่ทันที"><i class="ph-bold ph-arrows-clockwise"></i> Update</button>` : ""}
          ${canForce ? `<button class="btn btn-tiny btn-eject" data-act="force" title="ส่งเข้า passed โดยไม่ตรวจใหม่"><i class="ph-bold ph-lightning"></i> Force</button>` : ""}
          ${hasDetail ? `<button class="btn btn-tiny btn-ghost detail-toggle" data-act="more" aria-expanded="${open}" title="${open ? "ซ่อนรายละเอียด Error" : "ดูรายละเอียด Error"}">
            <i class="ph-bold ${open ? "ph-caret-up" : "ph-caret-down"}"></i> ${open ? "ซ่อนรายละเอียด" : "รายละเอียด"}
            ${nFail ? `<span class="cnt bad">✗ ${nFail}</span>` : ""}${nWarn ? `<span class="cnt warn">⚠ ${nWarn}</span>` : ""}${!issues.length && j.error ? '<span class="cnt bad">✗ 1</span>' : ""}</button>` : ""}
          ${active && !j.remote ? `<button class="btn btn-tiny btn-danger" data-act="cancel" ${QC.can("qc.run") ? "" : "disabled"}><i class="ph-bold ph-x"></i> ยกเลิก</button>` : ""}
          ${j.remote ? `<span class="dim" title="Desktop App ที่กำลังตรวจไฟล์นี้"><i class="ph-bold ph-desktop-tower"></i> ${this.escapeHtml(j.remote_node || "")}</span>` : ""}
        </div>` : ""}
      </div>`;
    }).join("");
    if (html === this._feedHtml) return;     // SSE ส่งบ่อย — ไม่วาดใหม่ถ้าไม่มีอะไรเปลี่ยน (คลิกไม่หลุด)
    this._feedHtml = html;
    const hadFocus = document.activeElement && document.activeElement.closest && document.activeElement.closest(".feed-item")?.dataset.key;
    this.jobList.innerHTML = html;
    if (hadFocus) this.jobList.querySelector(`.feed-item[data-key="${CSS.escape(hadFocus)}"]`)?.focus();
    this.jobList.querySelectorAll(".feed-item").forEach((card) => {
      const key = card.dataset.key;
      card.addEventListener("click", () => this.selectItem(key));
      card.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); this.selectItem(key); } });
    });
    this.jobList.querySelectorAll("[data-act]").forEach((btn) => btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const key = btn.closest(".feed-item").dataset.key;
      const it = this.feedItems().find((x) => x.key === key);
      if (btn.dataset.act === "cancel") this.cancelJob(key);
      else if (btn.dataset.act === "update" || btn.dataset.act === "force") { if (it) this.taskAction(btn.dataset.act, it.filename); }
      else if (btn.dataset.act === "more") { this.expanded.has(key) ? this.expanded.delete(key) : this.expanded.add(key); this.renderJobs(); }
    }));
  }

  async showJobResult(job) {
    this.activeFilename = job.filename;
    this.activeFileName.textContent = job.filename;
    try {
      const r = await fetch(`/api/qc/result?id=${encodeURIComponent(job.id)}`);
      if (r.ok) this.displayQCResult(await r.json());
    } catch (e) { console.error(e); }
  }

  fetchFileInfoSafe(name) {
    // after sorting, the file may have moved out of input/ - metadata is then in the report
    fetch(`/api/file-info?file=${encodeURIComponent(name)}`).then((r) => (r.ok ? r.json() : null)).then((d) => { if (d && !d.error) this.renderTechMetadata(d); }).catch(() => {});
  }

  async ensureLiveMeta(job) {
    if (this._metaFor === job.id) return;
    this._metaFor = job.id;
    try {
      const r = await fetch(`/api/file-info?file=${encodeURIComponent(job.filename)}`);
      if (r.ok) { const d = await r.json(); if (!d.error) this.renderTechMetadata(d); }
    } catch (e) { /* ignore */ }
  }

  renderLive(job) {
    this.showDetail(true);
    this.toggleSignalCards(true);
    this.ensureLiveMeta(job);
    this.renderMetaCheck(job.metadata_check, null);
    if (window.Standards) window.Standards.renderLive(job, this.currentSettings, this.presets);
    if (this._liveJob !== job.id) {
      this._liveJob = job.id;
      this.currentReport = null;
      this.renderDecisionBar(null);
      this.renderShots(null);
      this.loudGraph.startLive(job.duration || 0, this.currentSettings);
      this.trackChips.innerHTML = "";
    }
    this.qcVerdictBadge.className = "verdict-badge running";
    const t = this.qcVerdictBadge.querySelector(".verdict-text");
    const i = this.qcVerdictBadge.querySelector(".verdict-icon");
    if (t) t.textContent = `${job.progress}%`;
    if (i) i.innerHTML = '<i class="ph-bold ph-spinner ph-spin"></i>';
    this.verdictHeadline.textContent = job.status === "queued" ? "รอคิว..."
      : job.stage === "Metadata Check" ? "กำลังตรวจ Metadata..."
      : job.stage === "Cutting Error Shots" ? "กำลังตัด Error Shots..." : "กำลังวิเคราะห์สัญญาณภาพและเสียง...";
    if (job.status === "running") this.verdictHeadline.textContent += ` · TC ${this.toTimecode(job.current_time || 0)} / ${this.toTimecode(job.duration || 0)} · เหลือ ~${job.eta_sec > 0 ? this.formatSeconds(job.eta_sec) : "--:--"}`;
    this.setDetailTitle(job.filename);
    this.renderIssues(null);
    this.checksBox.classList.add("hidden");
    if (job.latest_y_avg) this.dispInstantY.textContent = `${job.latest_y_avg.toFixed(1)} Y`;
    const lufs = job.audio_lufs || {};
    if (Object.keys(lufs).length) {
      this.loudEmpty.classList.add("hidden");
      this.loudGraph.pushLive(lufs, job.duration || 0);
      this.renderTrackChipsLive(lufs);
    }
  }

  renderTrackChipsLive(lufs) {
    const html = Object.entries(lufs).map(([ti, v]) => {
      const c = LoudnessGraph.color(+ti);
      return `<div class="track-chip" style="--c:${c}"><span class="dot"></span><b>${this.escapeHtml(v.w || `Ch${+ti + 1}`)}</b>
        <span class="mono">S ${this.fmtLufs(v.s)}</span><span class="mono dim">I ${this.fmtLufs(v.i)}</span></div>`;
    }).join("");
    this.trackChips.innerHTML = html;
  }

  fmtLufs(v) {
    return v === null || v === undefined || v <= -69.9 ? "—" : (+v).toFixed(1);
  }

  updateGlobalStatus(status) {
    const dot = this.globalEngineStatus.querySelector(".status-dot");
    const label = this.globalEngineStatus.querySelector(".status-label");
    const running = this.jobs.filter((j) => j.status === "running").length;
    const queued = this.jobs.filter((j) => j.status === "queued").length;
    const cls = running || queued ? "running" : (status === "error" ? "error" : (status === "completed" ? "completed" : "idle"));
    dot.className = `status-dot ${cls}`;
    label.textContent = running || queued ? `ENGINE: ตรวจ ${running}${queued ? ` • รอ ${queued}` : ""}` : `ENGINE ${String(status).toUpperCase()}`;
    this.btnCancelQueue.classList.toggle("hidden", !(running || queued) || !QC.can("qc.run"));
  }

  // =========================================================
  // TASK BAR  (สถานะไฟล์ + Update / Force สำหรับงาน Failed)
  // =========================================================
  async refreshDecision() {
    const name = this.currentResult?.metadata?.filename;
    if (!this.currentReport || !name) return this.renderDecisionBar(null);
    try {
      const r = await fetch(`/api/task?file=${encodeURIComponent(name)}`);
      this.renderDecisionBar(r.ok ? await r.json() : null);
    } catch (e) { this.renderDecisionBar(null); }
  }

  renderDecisionBar(st) {
    const bar = document.getElementById("decisionBar");
    const up = document.getElementById("btnUpdate"), fo = document.getElementById("btnForce");
    if (!st || !this.currentResult) { bar.classList.add("hidden"); this.currentTaskFile = null; return; }
    bar.classList.remove("hidden");
    this.currentTaskFile = st.filename;
    const verdict = (this.currentResult.summary_status || {}).verdict || "?";
    const scope = this.currentResult.scope;
    if (scope) {        // ตรวจบางส่วน: ไม่แยกไฟล์ ไม่มี Update / Force
      bar.dataset.verdict = verdict;
      bar.dataset.state = "partial";
      document.getElementById("decisionFile").textContent = st.filename || "—";
      document.getElementById("decisionState").textContent =
        `ผลรอบนี้: ${verdict} · ตรวจบางส่วน (${scope.text || this.scopeText(scope)}) — ไฟล์อยู่ที่ Input ไม่แยกไป passed / failed${st.active_job ? " · ⏳ กำลังตรวจใหม่..." : ""}`;
      up.classList.add("hidden"); fo.classList.add("hidden");
      return;
    }
    const viewingOld = st.report_file && this.currentReport && st.report_file !== this.currentReport;
    bar.dataset.verdict = verdict;
    bar.dataset.state = st.state;
    document.getElementById("decisionFile").textContent = st.filename || "—";
    const where = st.active_job ? "⏳ กำลังตรวจใหม่..." : ({
      passed: st.action === "force_passed" ? `Force → passed${st.by ? ` โดย ${st.by}` : ""}` : "Success → โฟลเดอร์ passed",
      failed: "Failed → โฟลเดอร์ failed · แก้ไฟล์แล้วกด Update เพื่อตรวจใหม่",
      requeued: "กลับเข้า Input เพื่อตรวจใหม่",
      unsorted: "ยังไม่ถูกแยกไฟล์ (Auto-sort ปิดอยู่)",
    }[st.state] || st.state);
    document.getElementById("decisionState").textContent =
      `ผลรอบนี้: ${verdict} · ${where}${st.exists === false ? " · ⚠ ไม่พบไฟล์แล้ว" : ""}${viewingOld ? " · (กำลังดูรอบเก่า)" : ""}`;
    up.classList.toggle("hidden", !st.can_update);
    fo.classList.toggle("hidden", !st.can_force);
    up.disabled = fo.disabled = !!st.active_job;
    if (st.is_failed && !st.can_update && !st.can_force) document.getElementById("decisionState").textContent += " · 🔒 ดูได้อย่างเดียว";
  }

  // =========================================================
  // SYNC ERROR SHOTS
  // =========================================================
  // Error Shot | ทั้งไฟล์ — คลิปที่ตัดอัตโนมัติยังเหมือนเดิม · "ทั้งไฟล์" = Preview 360p ของทั้งไฟล์ (สร้างเมื่อเลือกดู)
  // แล้วใช้ Error Shot เป็นจุดกระโดด · เลือกฟังทีละ channel ได้ทั้งสองแบบ (Web App ไม่ประมวลผลวิดีโอ = ไม่มีสองอย่างนี้)
  previewAllowed() { return document.body.dataset.nodeRole !== "web"; }
  shotKindLabel(k) {
    return { BLACK: "จอดำ", TRUE_PEAK: "True Peak เกิน", TOO_LOUD: "เสียงดังเกิน", TOO_LOW: "เสียงเบาเกิน", SILENCE: "เสียงเงียบ", PHASE: "เฟสกลับ" }[k] || k;
  }
  shotWhere(n) { return n.where || (n.track ? `Ch${n.track}` : "ภาพ"); }
  shotList() { return (this.currentResult?.error_shots?.shots) || []; }

  initShotPlayer() {
    const video = document.getElementById("shotVideo");
    document.querySelectorAll("#shotMode .seg").forEach((b) => b.addEventListener("click", () => this.setShotMode(b.dataset.mode)));
    video.addEventListener("timeupdate", () => { if (this.shot.mode === "full") this.paintShotHead(); });
    video.addEventListener("loadedmetadata", () => {
      const pv = this.shot.pv;
      if (this.shot.mode !== "full" || !pv) return;
      if (!pv.dur) { pv.dur = video.duration; this.paintShotTimeline(); }
    });
    document.getElementById("shotTimeline").addEventListener("click", (e) => {
      const pv = this.shot.pv; if (!pv || !pv.dur) return;
      const m = e.target.closest(".pv-mark");
      if (m) { this.seekFull(+m.dataset.t); return; }
      const r = e.currentTarget.getBoundingClientRect();
      this.seekFull(((e.clientX - r.left) / r.width) * pv.dur, false);
    });
    document.getElementById("shotAudio").addEventListener("click", (e) => {
      const b = e.target.closest("[data-listen]"); if (!b) return;
      this.setListen(b.dataset.listen ? +b.dataset.listen : null);
    });
    this.paintShotMode();
  }

  paintShotMode() {
    const full = this.shot.mode === "full";
    const ok = this.previewAllowed();
    document.getElementById("shotMode").classList.toggle("hidden", !ok);
    document.querySelectorAll("#shotMode .seg").forEach((b) => {
      const on = b.dataset.mode === this.shot.mode;
      b.classList.toggle("active", on); b.setAttribute("aria-checked", String(on));
    });
    document.getElementById("shotTimeline").classList.toggle("hidden", !full);
    document.querySelectorAll("#shotList .shot-item").forEach((b) => b.classList.toggle("in-full", full));
  }

  setShotMode(mode) {
    if (mode === this.shot.mode) return;
    this.shot.mode = mode;
    try { localStorage.setItem("qc.shotMode", mode); } catch (e) { /* ignore */ }
    this.paintShotMode();
    const video = document.getElementById("shotVideo");
    video.pause();
    if (mode === "full") { this.openFull(); return; }
    this.stopFullPoll();
    document.getElementById("shotOverlay").classList.add("hidden");
    const shots = this.shotList();
    const i = this.shot.idx >= 0 && shots[this.shot.idx]?.file ? this.shot.idx : shots.findIndex((s) => s.file);
    if (i >= 0) this.playClip(i);
    else this.showNoClip();
  }

  showNoClip() {
    const video = document.getElementById("shotVideo");
    video.removeAttribute("src"); video.load();
    document.getElementById("shotEmpty").classList.remove("hidden");
    document.getElementById("shotMeta").textContent = "เลือกคลิปจากรายการ";
  }

  renderShots(info) {
    const list = document.getElementById("shotList");
    const shots = (info && info.shots) || [];
    const full = this.shot.mode === "full" && this.previewAllowed();
    document.getElementById("shotsCountTag").textContent = `${shots.filter((s) => s.file).length} คลิป`;
    document.getElementById("btnRecutShots").disabled = !this.currentReport || !(window.QC && QC.can("shots.recut"));
    if (info && info.pre_roll !== undefined) {
      document.getElementById("shotPre").value = info.pre_roll;
      document.getElementById("shotPost").value = info.post_roll;
    }
    // ผลตรวจอื่น -> ล้างสถานะเสียงที่ฟัง / Preview
    if (this.shot.report !== this.currentReport) {
      this.stopFullPoll();
      Object.assign(this.shot, { report: this.currentReport, idx: -1, listen: null, opts: [], optsNote: "", def: "", pv: null });
      this.shot.token++;
      this.loadShotAudio();
    }
    this.paintShotMode();
    if (!shots.length) {
      list.innerHTML = `<div class="empty-list-state"><i class="ph ph-film-slate"></i><span>${
        info && info.error ? this.escapeHtml(info.error)
          : (this.currentResult && (this.currentResult.summary_status || {}).metadata_only) ? "ไม่มี Error Shot — ปัญหาอยู่ที่ Metadata (ไม่ได้ตรวจภาพ/เสียง)"
          : (this.currentResult && (this.currentResult.summary_status || {}).verdict === "PASSED"
          ? "ไฟล์ผ่าน QC — ไม่มีจุดผิดปกติ" : "ยังไม่มี Error Shot — กด \"ตัดใหม่\" เพื่อสร้าง")}</span></div>`;
    } else {
      list.innerHTML = shots.map((s, i) => `
      <button class="shot-item ${s.file ? "" : "broken"} ${full ? "in-full" : ""}" data-i="${i}">
        <span class="shot-no">#${s.index}</span>
        <span class="shot-body">
          <span class="shot-tags">${s.labels.map((l, k) => `<span class="kind k-${s.kinds[k]}">${l}</span>`).join("")}</span>
          <span class="shot-tc mono">${this.toTimecode(s.incidents[0].start)} · ${s.duration.toFixed(1)}s</span>
          <span class="shot-where">${this.escapeHtml([...new Set(s.incidents.map((n) => this.shotWhere(n)))].join(", "))}</span>
        </span>
        ${s.file ? `<a class="shot-dl" href="/error-shots/${encodeURI(s.file)}?download=1" title="ดาวน์โหลด" onclick="event.stopPropagation()"><i class="ph-bold ph-download-simple"></i></a>` : `<span class="kind k-err" title="${this.escapeHtml(s.error || "")}">ผิดพลาด</span>`}
      </button>`).join("");
      list.querySelectorAll(".shot-item").forEach((b) => b.addEventListener("click", () => {
        const i = +b.dataset.i, s = shots[i];
        if (this.shot.mode === "full" && this.previewAllowed()) this.seekFull(s.clip_start);
        else if (s.file) this.playClip(i);
      }));
    }
    if (full) { this.openFull(); this.paintShotTimeline(); return; }
    document.getElementById("shotOverlay").classList.add("hidden");
    const i = shots.findIndex((s) => s.file);
    if (i >= 0) this.playClip(i); else this.showNoClip();
  }

  /** เล่นคลิป Error Shot ที่ i (ถ้าเลือกฟัง channel ไว้ ใช้คลิปที่เสียงเป็น channel นั้น) */
  async playClip(i, at = null, autoplay = at !== null) {
    const shots = this.shotList();
    const s = shots[i]; if (!s || !s.file) return;
    const video = document.getElementById("shotVideo"), meta = document.getElementById("shotMeta");
    this.shot.idx = i;
    document.getElementById("shotEmpty").classList.add("hidden");
    document.querySelectorAll("#shotList .shot-item").forEach((b) => b.classList.toggle("active", +b.dataset.i === i));
    const first = s.incidents[0];
    meta.innerHTML = `<b>#${s.index}</b> ${s.labels.join(" + ")} · ต้นฉบับ ${this.toTimecode(s.clip_start)} → ${this.toTimecode(s.clip_end)}
      · ปัญหาเริ่มที่ <b>${first.offset_in_clip.toFixed(2)}s</b> ในคลิป${first.where ? ` (${this.escapeHtml(first.where)})` : first.track ? ` (Ch${first.track})` : ""}`;
    this.paintShotAudio();
    const token = ++this.shot.token;
    let url = `/error-shots/${encodeURI(s.file)}?v=${this.shotsVer || (this.shotsVer = Date.now())}`;
    if (this.shot.listen) {
      try { url = await this.listenUrl("/api/error-shots/audio", { report: this.currentReport, index: s.index, ch: this.shot.listen }); }
      catch (e) { if (token === this.shot.token) { this.showToast(e.message, "error"); this.shot.listen = null; this.paintShotAudio(); } }
      if (token !== this.shot.token) return;
    }
    const start = at !== null ? at : Math.max(0, first.offset_in_clip - 0.5);
    this.loadShotVideo(url, start, autoplay);
  }

  /** เปลี่ยน src ของ player แล้วไปที่เวลา t (กันผลของคำขอเก่าทับคำขอใหม่) */
  loadShotVideo(url, t, play) {
    const video = document.getElementById("shotVideo");
    const go = () => { video.currentTime = Math.max(0, t); if (play) video.play().catch(() => {}); };
    if (video.getAttribute("src") === url) { if (video.readyState >= 1) go(); else video.addEventListener("loadedmetadata", go, { once: true }); return; }
    video.onloadedmetadata = null;
    video.src = url;
    video.addEventListener("loadedmetadata", go, { once: true });
  }

  async listenUrl(path, body) {
    const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || "เตรียมเสียงไม่สำเร็จ");
    return d.url;
  }

  // ---- ทั้งไฟล์
  stopFullPoll() { if (this.shot.pv?.timer) { clearInterval(this.shot.pv.timer); this.shot.pv.timer = null; } }

  async openFull() {
    const rep = this.currentReport;
    document.getElementById("shotEmpty").classList.add("hidden");
    document.querySelectorAll("#shotList .shot-item").forEach((b) => b.classList.remove("active"));
    if (!rep) { document.getElementById("shotOverlay").classList.add("hidden"); this.showNoClip(); return; }
    const dur = +(this.currentResult?.metadata?.duration) || 0;
    if (!this.shot.pv || this.shot.pv.report !== rep) this.shot.pv = { report: rep, url: null, dur, pending: null, timer: null, metaKey: null };
    const pv = this.shot.pv;
    pv.metaKey = null;
    this.paintShotTimeline(); this.paintShotHead();
    if (pv.url) { this.paintFullState({ state: "done", url: pv.url }); return; }
    const video = document.getElementById("shotVideo");      // ยังไม่มี Preview: ไม่ค้างคลิปเดิมไว้ใต้ overlay
    video.pause(); video.removeAttribute("src"); video.load();
    this.paintFullState({ state: "preparing" });
    const ask = async (method) => {
      const r = await fetch(method === "POST" ? "/api/preview" : `/api/preview?report=${encodeURIComponent(rep)}`,
        method === "POST" ? { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify({ report: rep }) } : {});
      const d = await r.json().catch(() => ({}));
      return r.ok ? d : { state: "error", error: d.error || `HTTP ${r.status}` };
    };
    let st;
    try { st = await ask("POST"); } catch (e) { st = { state: "error", error: "เชื่อมต่อเซิร์ฟเวอร์ไม่ได้" }; }
    if (this.shot.pv !== pv || this.shot.mode !== "full") return;
    this.paintFullState(st);
    if (st.state === "queued" || st.state === "running") {
      this.stopFullPoll();
      pv.timer = setInterval(async () => {
        if (this.shot.pv !== pv || this.shot.mode !== "full") { clearInterval(pv.timer); return; }
        let s2 = null;
        try { s2 = await ask("GET"); } catch (e) { /* ลองใหม่รอบหน้า */ }
        if (!s2 || this.shot.pv !== pv) return;
        this.paintFullState(s2);
        if (s2.state !== "queued" && s2.state !== "running") { clearInterval(pv.timer); pv.timer = null; }
      }, 1000);
    }
  }

  paintFullState(st) {
    const ov = document.getElementById("shotOverlay"), pv = this.shot.pv;
    if (st.state === "done" && pv) {
      ov.classList.add("hidden");
      if (pv.url !== st.url) pv.url = st.url;
      if (this.shot.listen) this.setListen(this.shot.listen, true);
      else {
        const video = document.getElementById("shotVideo");
        if (video.getAttribute("src") !== pv.url) {
          const t = pv.pending; pv.pending = null;
          this.loadShotVideo(pv.url, t || 0, t !== null);
        }
      }
      return;
    }
    ov.classList.remove("hidden");
    const pct = Math.round((st.progress || 0) * 100), bad = st.state === "error" || !!st.error;
    ov.querySelector("span").textContent = bad ? st.error
      : st.state === "preparing" ? "กำลังเตรียม Preview…" : st.state === "queued" ? "รอคิวสร้าง Preview…"
      : `กำลังสร้าง Preview ทั้งไฟล์ ${pct}% (ครั้งแรกครั้งเดียว)`;
    ov.querySelector("i").className = bad ? "ph ph-warning" : "ph ph-spinner ph-spin";
    ov.querySelector(".sa-progress").classList.toggle("hidden", bad);
    ov.querySelector(".sa-progress > span").style.width = `${pct}%`;
    if (!bad) document.getElementById("shotMeta").textContent = "กด Error Shot ทางขวา หรือคลิกแถบสีใต้ภาพ เพื่อกระโดดไปช่วงที่พบปัญหา";
  }

  /** แถบเวลาทั้งไฟล์: แถบสีของแต่ละปัญหา (คลิก = ไปที่เวลานั้น) */
  paintShotTimeline() {
    const tl = document.getElementById("shotTimeline"), pv = this.shot.pv;
    tl.querySelectorAll(".pv-mark").forEach((m) => m.remove());
    if (!pv || !pv.dur) return;
    for (const s of this.shotList()) for (const n of s.incidents) {
      const m = document.createElement("span");
      m.className = `pv-mark k-${n.kind}`;
      m.style.left = `${(n.start / pv.dur) * 100}%`;
      m.style.width = `max(3px, ${((n.end - n.start) / pv.dur) * 100}%)`;
      m.title = `#${s.index} ${this.shotKindLabel(n.kind)} · ${this.shotWhere(n)} · ${this.toTimecode(n.start)} → ${this.toTimecode(n.end)}`;
      m.dataset.t = Math.max(0, n.start - 0.5);
      tl.appendChild(m);
    }
  }

  /** ช่วงที่ตำแหน่งเล่นอยู่ (ทั้งไฟล์) -> ไฮไลต์รายการ + รายละเอียด + channel ที่มีปัญหา */
  paintShotHead() {
    const pv = this.shot.pv, video = document.getElementById("shotVideo");
    if (!pv || !pv.dur) return;
    document.getElementById("shotHead").style.left = `${(video.currentTime / pv.dur) * 100}%`;
    const shots = this.shotList();
    const i = shots.findIndex((s) => video.currentTime >= s.clip_start && video.currentTime <= s.clip_end);
    if (pv.metaKey === i) return;
    pv.metaKey = i;
    document.querySelectorAll("#shotList .shot-item").forEach((b) => b.classList.toggle("active", +b.dataset.i === i));
    const s = shots[i];
    if (pv.url) document.getElementById("shotMeta").innerHTML = s
      ? `<b>#${s.index}</b> ${this.escapeHtml(s.labels.join(" + "))} · <span class="mono">${this.toTimecode(s.clip_start)} → ${this.toTimecode(s.clip_end)}</span><br>`
        + s.incidents.map((n) => `<span class="kind k-${n.kind}">${this.escapeHtml(this.shotKindLabel(n.kind))}</span> ${this.escapeHtml(this.shotWhere(n))} <span class="mono">${this.toTimecode(n.start)} → ${this.toTimecode(n.end)}</span>`).join("<br>")
      : "กด Error Shot ทางขวา หรือคลิกแถบสีใต้ภาพ เพื่อกระโดดไปช่วงที่พบปัญหา";
    this.paintShotAudio();
  }

  /** ไปที่เวลา t (วินาทีของไฟล์) ใน Preview ทั้งไฟล์ — ยังไม่พร้อม = จำไว้แล้วไปเมื่อพร้อม */
  seekFull(t, play = true) {
    const pv = this.shot.pv, video = document.getElementById("shotVideo");
    t = Math.max(0, t);
    if (!pv || !pv.url || !video.getAttribute("src") || video.readyState < 1) {
      if (pv) pv.pending = t;
      this.showToast("Preview ยังไม่พร้อม — จะไปที่ช่วงนี้เมื่อสร้างเสร็จ", "info");
      return;
    }
    video.currentTime = t;
    if (play) video.play().catch(() => {});
  }

  // ---- เสียงที่ฟัง
  async loadShotAudio() {
    const rep = this.currentReport, el = document.getElementById("shotListen");
    if (!rep || !this.previewAllowed()) { el.classList.add("hidden"); return; }
    let d;
    try {
      const r = await fetch(`/api/audio-options?report=${encodeURIComponent(rep)}`);
      d = r.ok ? await r.json() : { options: [] };
    } catch (e) { d = { options: [] }; }
    if (rep !== this.currentReport) return;
    Object.assign(this.shot, { opts: d.options || [], def: d.default_label || "", optsNote: d.note || "" });
    this.paintShotAudio();
  }

  paintShotAudio() {
    const box = document.getElementById("shotListen"), el = document.getElementById("shotAudio");
    const { opts, listen, def, optsNote } = this.shot;
    box.classList.toggle("hidden", !this.previewAllowed() || !this.currentReport || (!opts.length && !optsNote));
    // channel ที่พบปัญหาในช่วงที่ดูอยู่
    const shots = this.shotList();
    const cur = this.shot.mode === "full" ? shots[this.shot.pv?.metaKey ?? -1] : shots[this.shot.idx];
    const bad = new Set((cur?.incidents || []).map((n) => n.where).filter(Boolean));
    el.innerHTML = `<button type="button" class="chip-btn ${listen === null ? "active" : ""}" data-listen="" title="เสียงตั้งต้นของคลิป / Preview">ตั้งต้น${def ? ` · ${this.escapeHtml(def)}` : ""}</button>`
      + opts.map((o) => `<button type="button" class="chip-btn ${listen === o.ch ? "active" : ""} ${bad.has(o.label) ? "err" : ""}" data-listen="${o.ch}"
          title="${bad.has(o.label) ? "พบปัญหาที่ channel นี้ในช่วงนี้ — " : ""}ฟังเฉพาะ ${this.escapeHtml(o.label)} (ทั้งสองข้าง)">${this.escapeHtml(o.label)}</button>`).join("")
      + (optsNote ? `<span class="dim small">${this.escapeHtml(optsNote)}</span>` : "");
  }

  /** สลับเสียงที่ฟัง โดยคงตำแหน่งเวลา / การเล่นไว้ (ครั้งแรกของแต่ละ channel อาจใช้เวลาสักครู่) */
  async setListen(ch, keep = false) {
    if (ch === this.shot.listen && !keep) return;
    this.shot.listen = ch;
    this.paintShotAudio();
    const video = document.getElementById("shotVideo");
    if (this.shot.mode !== "full") {
      if (this.shot.idx >= 0) {
        const t = video.getAttribute("src") ? video.currentTime : null;
        await this.playClip(this.shot.idx, t, !video.paused);
      }
      return;
    }
    const pv = this.shot.pv; if (!pv || !pv.url) return;
    const pending = pv.pending; pv.pending = null;
    const t = pending !== null ? pending : video.currentTime, playing = pending !== null || !video.paused;
    const token = ++this.shot.token;
    let url = pv.url;
    if (ch) {
      const b = document.querySelector(`#shotAudio [data-listen="${ch}"]`);
      if (b) b.innerHTML = `<i class="ph-bold ph-spinner ph-spin"></i> ${b.textContent}`;
      try { url = await this.listenUrl("/api/preview/audio", { report: pv.report, ch }); }
      catch (e) {
        if (token !== this.shot.token) return;
        this.showToast(e.message, "error"); this.shot.listen = null; url = pv.url;
      }
      if (token !== this.shot.token) return;
      this.paintShotAudio();
    }
    this.loadShotVideo(url, t, playing);
  }

  async recutShots() {
    if (!this.currentReport) return;
    const btn = document.getElementById("btnRecutShots");
    const pre = parseFloat(document.getElementById("shotPre").value) || 0;
    const post = parseFloat(document.getElementById("shotPost").value) || 0;
    btn.disabled = true;
    btn.innerHTML = '<i class="ph-bold ph-spinner ph-spin"></i> กำลังตัด...';
    try {
      const r = await fetch("/api/error-shots/recut", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ report: this.currentReport, pre, post }) });
      const d = await r.json();
      if (!r.ok) { this.showToast(d.error || "ตัดคลิปไม่สำเร็จ", "error"); return; }
      if (this.currentResult) this.currentResult.error_shots = d;
      this.shotsVer = Date.now();
      this.renderShots(d);
      const total = d.planned_total || d.shots.length;
      this.showToast(`ตัด Error Shots ${d.shots.filter((s) => s.file).length} คลิป${total > d.shots.length ? ` (จาก ${total} ช่วง — เลือกช่วงสำคัญก่อน)` : ""} · ก่อน ${pre}s / หลัง ${post}s`, "success");
    } catch (e) { this.showToast("เชื่อมต่อเซิร์ฟเวอร์ไม่ได้", "error"); }
    finally { btn.disabled = false; btn.innerHTML = '<i class="ph-bold ph-scissors"></i> ตัดใหม่'; }
  }

  /** กระโดดไปเวลา t ของไฟล์ (จากตารางปัญหา / จอดำ / timecode) — ทั้งไฟล์ = ไปที่ Preview · Error Shot = คลิปที่ครอบเวลานั้น */
  seekShotTo(t) {
    if (this.shot.mode === "full" && this.previewAllowed()) {
      this.seekFull(t - 0.5);
      document.getElementById("shotsCard").scrollIntoView({ behavior: "smooth", block: "center" });
      return;
    }
    const shots = this.shotList();
    const i = shots.findIndex((s) => s.file && t >= s.clip_start - 0.01 && t <= s.clip_end + 0.01);
    if (i < 0) { this.showToast("ไม่มี Error Shot ที่ครอบช่วงเวลานี้", "info"); return; }
    this.playClip(i, Math.max(0, t - shots[i].clip_start - 0.5));
    document.getElementById("shotsCard").scrollIntoView({ behavior: "smooth", block: "center" });
  }

  // =========================================================
  // ตรวจอะไรบ้าง (scope) — หน้าต่างเลือกไฟล์ · ส่งไปกับ /api/qc/start
  // =========================================================
  fullScope() {
    return { video: true, audio: true, audio_tracks: "all", audio_checks: this.scopeChecks.map((c) => c.key), metadata: true };
  }
  scopeIsFull(sc = this.scope) {
    return sc.video && sc.audio && sc.metadata && sc.audio_tracks === "all" && sc.audio_checks.length === this.scopeChecks.length;
  }
  scopeForStart() { return this.scopeIsFull() ? undefined : this.scope; }
  /** ข้อความสั้น — ตรงกับ scope.describe() ฝั่ง Server */
  scopeText(sc = this.scope) {
    if (this.scopeIsFull(sc)) return "ตรวจทั้งหมด";
    const parts = [];
    if (sc.video) parts.push("ภาพ");
    if (sc.audio) {
      const t = sc.audio_tracks === "all" ? "ทุก Track" : sc.audio_tracks.map((n) => `A${n}`).join(", ");
      const c = sc.audio_checks.length === this.scopeChecks.length ? ""
        : ` (${this.scopeChecks.filter((x) => sc.audio_checks.includes(x.key)).map((x) => x.label).join(", ")})`;
      parts.push(`เสียง ${t}${c}`);
    }
    if (sc.metadata) parts.push("Metadata");
    return parts.join(" · ");
  }
  /** "1,2" "1-4, 7" "A1 A3" -> [1,2,…] · ผิดรูปแบบ = throw */
  parseTracks(txt) {
    txt = String(txt || "").trim();
    if (!txt || txt === "all") return "all";
    const out = new Set();
    for (let it of txt.split(/[,\s]+/)) {
      it = it.trim().toUpperCase().replace(/^A/, "");
      if (!it) continue;
      const m = it.match(/^(\d+)(?:-A?(\d+))?$/);
      if (!m) throw new Error(`Audio Track “${it}” ไม่ถูกต้อง — ใส่เป็นเลข เช่น 1,2 หรือ 1-4`);
      const a = +m[1], b = +(m[2] || m[1]);
      if (b < a) throw new Error(`ช่วง Audio Track “${it}” ต้องเรียงจากน้อยไปมาก เช่น ${b}-${a}`);
      if (a < 1 || b > 64) throw new Error("Audio Track ต้องอยู่ในช่วง 1–64");
      for (let n = a; n <= b; n++) out.add(n);
    }
    if (!out.size) throw new Error("เลือก Audio Track อย่างน้อย 1 track หรือเลือก “ทุก Track”");
    return [...out].sort((x, y) => x - y);
  }

  initScope() {
    const $ = (id) => document.getElementById(id);
    $("scTrackChips").innerHTML = [1, 2, 3, 4, 5, 6, 7, 8].map((n) =>
      `<button type="button" class="chip-btn" data-track="${n}" aria-pressed="false">A${n}</button>`).join("");
    this.paintScopeChecks();
    $("scVideo").addEventListener("change", (e) => this.setScope({ video: e.target.checked }));
    $("scAudio").addEventListener("change", (e) => this.setScope({ audio: e.target.checked }));
    $("scMeta").addEventListener("change", (e) => this.setScope({ metadata: e.target.checked }));
    document.querySelectorAll("#scopePanel [data-tracks]").forEach((b) => b.addEventListener("click", () =>
      this.setScope({ audio_tracks: b.dataset.tracks === "all" ? "all" : (this.scope.audio_tracks === "all" ? [1, 2] : this.scope.audio_tracks) })));
    $("scTrackChips").addEventListener("click", (e) => {
      const b = e.target.closest("[data-track]"); if (!b) return;
      const n = +b.dataset.track, cur = this.scope.audio_tracks === "all" ? [] : this.scope.audio_tracks;
      const next = cur.includes(n) ? cur.filter((x) => x !== n) : [...cur, n].sort((a, c) => a - c);
      this.setScope({ audio_tracks: next.length ? next : cur });       // ต้องเหลืออย่างน้อย 1 track
    });
    $("scTrackInput").addEventListener("change", (e) => {
      try { this.setScope({ audio_tracks: this.parseTracks(e.target.value) }); }
      catch (err) { this.showToast(err.message, "error"); this.paintScope(); }
    });
    $("scChecks").addEventListener("click", (e) => {
      const b = e.target.closest("[data-check]"); if (!b) return;
      const k = b.dataset.check, cur = this.scope.audio_checks;
      this.setScope({ audio_checks: cur.includes(k) ? cur.filter((x) => x !== k) : [...cur, k] });
    });
    $("btnScopeAll").addEventListener("click", (e) => { e.preventDefault(); e.stopPropagation(); this.setScope(this.fullScope()); });
    this.paintScope();
  }

  paintScopeChecks() {
    document.getElementById("scChecks").innerHTML = this.scopeChecks.map((c) =>
      `<button type="button" class="chip-btn" data-check="${c.key}" aria-pressed="false">${this.escapeHtml(c.label)}</button>`).join("");
  }

  async loadScopeOptions() {
    if (this._scopeLoaded) return;
    try {
      const r = await fetch("/api/qc/scope-options");
      if (!r.ok) return;
      const d = await r.json();
      this._scopeLoaded = true;
      const keys = this.scopeChecks.map((c) => c.key).join();
      this.scopeChecks = d.audio_checks;
      if (keys !== this.scopeChecks.map((c) => c.key).join()) { this.scope = this.fullScope(); this.paintScopeChecks(); }
      this.paintScope();
    } catch (e) { /* ใช้ค่าในตัว */ }
  }

  setScope(patch) {
    const next = { ...this.scope, ...patch };
    next.audio_checks = this.scopeChecks.map((c) => c.key).filter((k) => next.audio_checks.includes(k));
    let err = null;
    if (next.audio && !next.audio_checks.length) err = "ตรวจเสียงต้องเลือกหัวข้ออย่างน้อย 1 หัวข้อ (หรือปิดการตรวจเสียง)";
    else if (!next.video && !next.audio && !next.metadata) err = "เลือกอย่างน้อย 1 อย่างที่จะตรวจ (ภาพ / เสียง / Metadata)";
    if (err) this.showToast(err, "error");
    else this.scope = next;
    this.paintScope();
    this.updateSelectionUI();
  }

  paintScope() {
    const $ = (id) => document.getElementById(id), sc = this.scope;
    $("scVideo").checked = sc.video; $("scAudio").checked = sc.audio; $("scMeta").checked = sc.metadata;
    $("scAudioBox").classList.toggle("off", !sc.audio);
    const pick = sc.audio_tracks !== "all";
    document.querySelectorAll("#scopePanel [data-tracks]").forEach((b) => {
      const on = (b.dataset.tracks === "pick") === pick; b.classList.toggle("active", on); b.setAttribute("aria-checked", String(on));
    });
    $("scTrackPick").classList.toggle("hidden", !pick);
    if (document.activeElement !== $("scTrackInput")) $("scTrackInput").value = pick ? sc.audio_tracks.join(",") : "";
    document.querySelectorAll("#scTrackChips [data-track]").forEach((b) => {
      const on = pick && sc.audio_tracks.includes(+b.dataset.track); b.classList.toggle("active", on); b.setAttribute("aria-pressed", String(on));
    });
    document.querySelectorAll("#scChecks [data-check]").forEach((b) => {
      const on = sc.audio_checks.includes(b.dataset.check); b.classList.toggle("active", on); b.setAttribute("aria-pressed", String(on));
    });
    const full = this.scopeIsFull();
    $("scopeText").textContent = this.scopeText();
    $("scopeText").title = this.scopeText();
    $("scopePartial").classList.toggle("hidden", full);
    $("btnScopeAll").classList.toggle("hidden", full);
    $("scopePanel").classList.toggle("partial", !full);
  }

  appendLog(log) {
    if (!this.fullTerminal) return;
    const line = document.createElement("div");
    const lvl = (log.level || "INFO").toLowerCase();
    line.className = `log-line ${lvl}`;
    const tag = log.filename ? ` <span class="log-file">[${this.escapeHtml(log.filename)}]</span>` : "";
    line.innerHTML = `<span class="log-ts">[${log.timestamp}]</span>${tag} ${this.escapeHtml(log.message)}`;
    this.fullTerminal.appendChild(line);
    while (this.fullTerminal.children.length > 1500) this.fullTerminal.removeChild(this.fullTerminal.firstChild);
    if (this.autoScroll) this.fullTerminal.scrollTop = this.fullTerminal.scrollHeight;
  }

  async checkFileReport(filename) {
    if (!filename) return;
    try {
      const res = await fetch(`/api/file-report?file=${encodeURIComponent(filename)}`);
      const data = await res.json();
      if (data.found && data.report) {
        this.displayQCResult(data.report);
      } else {
        this.resetVerdictToStandby(filename);
      }
    } catch (e) {
      console.error("Error checking file report:", e);
      this.resetVerdictToStandby(filename);
    }
  }

  resetVerdictToStandby(filename) {
    this.qcVerdictBadge.className = "verdict-badge";
    const badgeText = this.qcVerdictBadge.querySelector(".verdict-text");
    const badgeIcon = this.qcVerdictBadge.querySelector(".verdict-icon");
    if (badgeText) badgeText.textContent = "STANDBY";
    if (badgeIcon) badgeIcon.innerHTML = '<i class="ph-bold ph-shield-check"></i>';

    this.verdictHeadline.textContent = "ยังไม่มีผลตรวจ — เลือกไฟล์นี้แล้วกด \"เริ่มตรวจ\"";
    this.verdictDetail.innerHTML = "";
    this.setDetailTitle(filename);
    this.renderFacts(null);
    this.renderIssues(null);
    this.checksBox.classList.add("hidden");

    this.currentReport = null;
    this.currentResult = null;
    this.renderDecisionBar(null);
    this.renderShots(null);
    this.renderMetaCheck(null);
    this.toggleSignalCards(true);
    this.loudGraph.clear();
    this.loudEmpty.classList.remove("hidden");
    this.trackChips.innerHTML = "";

    this.blackCountBadge.textContent = "จอดำ: 0 ช่วง";
    this.blackPeriodsList.innerHTML = `
      <div class="empty-list-state">
        <i class="ph ph-check-circle"></i>
        <span>ยังไม่ได้เริ่มรันการวิเคราะห์สำหรับไฟล์นี้</span>
      </div>
    `;

    this.audioIncidentsTbody.innerHTML = `
      <tr>
        <td colspan="7" class="text-center empty-table-text">ยังไม่มีข้อมูลสัญญาณเสียง (กดเริ่มรัน QC เพื่อตรวจสอบ)</td>
      </tr>
    `;
    this.audioIncidentCountBadge.textContent = "0 รายการ";
  }

  async loadFinalResults() {
    try {
      const res = await fetch("/api/qc/result");
      if (!res.ok) return;
      const result = await res.json();
      this.displayQCResult(result);
    } catch (e) {
      console.error("Error loading final QC result:", e);
    }
  }

  /** ตำแหน่งจริงของแต่ละ channel: Audio Track (= audio stream ของไฟล์ A1, A2 …) + Channel ในแทร็กนั้น (ตรวจย้อนด้วย ffprobe ได้)
      track_index ในรายงาน = ลำดับ channel รวมของ engine */
  streamMap(tracks) {
    const order = [...new Set((tracks || []).map((t) => t.stream_index ?? 0))].sort((a, b) => a - b);
    const size = {};
    (tracks || []).forEach((t) => { const k = t.stream_index ?? 0; size[k] = (size[k] || 0) + 1; });
    const m = {};
    (tracks || []).forEach((t) => {
      const k = t.stream_index ?? 0;
      m[t.track_index] = { sn: order.indexOf(k) + 1, ch: (t.channel_index ?? 0) + 1, n: size[k], idx: k };
    });
    m.streams = order.length;
    m.layout = order.map((k) => size[k]).join("+");
    return m;
  }

  trackWhere(t, map) {
    if (t.label) return t.label;
    const s = map[t.track_index];
    return !s ? `Ch${t.track_index + 1}` : s.n > 1 ? `A${s.sn} Ch${s.ch}` : `A${s.sn}`;
  }

  /** track_index -> "A1 Ch3" */
  labelMap(tracks) {
    const m = this.streamMap(tracks), out = {};
    (tracks || []).forEach((t) => { out[t.track_index] = this.trackWhere(t, m); });
    return out;
  }

  /** "1 Audio Track (8 ch)" */
  layoutText(tracks) {
    const m = this.streamMap(tracks);
    return m.streams ? `${m.streams} Audio Track (${m.layout} ch)` : "ไม่มี Audio Track";
  }

  /** กลุ่มความเงียบต่อ stream (รายงานใหม่มี summary.silence_groups · รายงานเก่าคำนวณจาก stream/channel) */
  silenceGroups(summary, tracks) {
    if (Array.isArray(summary.silence_groups)) return summary.silence_groups;
    const map = this.streamMap(tracks), by = {};
    (tracks || []).forEach((t) => { const s = map[t.track_index]; (by[s.sn] = by[s.sn] || { sn: s.sn, n: s.n, sil: [] }); if (t.is_silent_track) by[s.sn].sil.push(t); });
    return Object.values(by).filter((g) => g.sil.length).map((g) => ({
      stream_no: g.sn, channels: g.n, whole: g.sil.length === g.n,
      tracks: g.sil.map((t) => t.track_index + 1), silent_channels: g.sil.map((t) => (t.channel_index ?? 0) + 1),
      digital: g.sil.every((t) => (t.max_peak_dbfs ?? -120) <= -119.9), max_peak_dbfs: Math.max(...g.sil.map((t) => t.max_peak_dbfs ?? -120)),
    }));
  }

  fmtSpan(nums, p = "") {
    const a = [...nums].sort((x, y) => x - y), out = [];
    for (let i = 0; i < a.length;) {
      let j = i;
      while (j + 1 < a.length && a[j + 1] === a[j] + 1) j++;
      out.push(j - i >= 2 ? `${p}${a[i]}–${p}${a[j]}` : a.slice(i, j + 1).map((n) => p + n).join(", "));
      i = j + 1;
    }
    return out.join(", ");
  }

  fmtCorr(v) {
    if (v === null || v === undefined) return "—";
    return `${v >= 0 ? "+" : ""}${(+v).toFixed(2)}`;
  }

  // =========================================================
  // หัวการ์ดรายละเอียด: ชื่อไฟล์ (บนสุด) · ข้อมูลไฟล์ย่อ · "สิ่งที่พบ" ภาษาคน
  // =========================================================
  setDetailTitle(name) {
    if (!this.detailTitle) return;
    this.detailTitle.textContent = name || "—";
    this.detailTitle.title = name || "";
  }

  /** ข้อมูลไฟล์ใต้ชื่อ (ความยาว · ความละเอียด · Definition · Scan · Format · fps · เสียง · ขนาด) — data = ผล ffprobe (technical_metadata)
   *  รายการที่ติด viewer-hide = ข้อมูลเชิงเทคนิค ซ่อนสำหรับกลุ่ม viewer */
  renderFacts(data) {
    if (!this.detailFacts) return;
    if (!data) { this.detailFacts.innerHTML = ""; return; }
    const tech = data.technology_definition || {};
    const vid = (typeof data.video === "object" && data.video) ? data.video : {};
    const aud = (typeof data.audio === "object" && data.audio) ? data.audio : {};
    const fps = tech.frame_rate_fps || vid.frame_rate_fps;
    const res = vid.resolution || (vid.width ? `${vid.width}×${vid.height}` : "");
    const def = tech.definition || vid.definition;
    const scan = tech.scan_type || vid.scan_type;
    const fmt = tech.broadcast_format || vid.format_name || vid.codec;
    const size = (data.file_info || {}).size_mb;
    const noAudio = aud.channels === 0 || (typeof data.audio === "string" && data.audio.includes("No Audio"));
    const audio = aud.channels > 0 ? `เสียง ${aud.channels} ch${aud.codec ? ` (${aud.codec})` : ""}` : noAudio ? "ไม่มีเสียง" : "";
    // [icon, text, tooltip, viewer-hide]
    const facts = [
      data.duration_timecode ? ["ph-timer", `ยาว ${data.duration_timecode}`, "ความยาวไฟล์ ชั่วโมง:นาที:วินาที.เศษวินาที"] : null,
      res ? ["ph-monitor", res, "ความละเอียดภาพ กว้าง × สูง (pixel)"] : null,
      def ? ["ph-sparkle", def, "ระดับความคมชัดจากความสูงภาพ: SD < 720 · HD ≥ 720 · UHD ≥ 2000", true] : null,
      scan ? [scan === "Interlaced" ? "ph-rows" : "ph-square", scan, "Interlaced = ภาพสลับเส้นคู่/คี่ (เช่น 1080i) · Progressive = ทั้งเฟรมพร้อมกัน", true] : null,
      fmt ? ["ph-film-slate", fmt, "รูปแบบ Broadcast เช่น 1080i50 (ความสูง + i/p + อัตราเฟรม/ฟิลด์) และ codec วิดีโอ", true] : null,
      fps ? ["ph-film-strip", `${fps} fps`, "จำนวนเฟรมต่อวินาที — Interlaced 25 fps = 50 fields/s"] : null,
      audio ? ["ph-speaker-high", audio, "จำนวน Channel รวมทุก Audio Track — Engine วัด Loudness / True Peak ทีละ channel"] : null,
      size ? ["ph-hard-drive", this.fmtSize(size), "ขนาดไฟล์บนดิสก์"] : null,
    ].filter(Boolean);
    this.detailFacts.innerHTML = facts.map(([i, t, tip, vh]) =>
      `<span${vh ? ' class="viewer-hide"' : ""} data-tip="${this.escapeHtml(tip)}"><i class="ph-bold ${i}"></i>${this.escapeHtml(t)}</span>`).join("");
  }

  /** รายการ "สิ่งที่พบ" จากรายงาน — [{lvl: fail|warn, icon, title, desc, times:[sec]}] เรียง fail ก่อน */
  buildIssues(r) {
    const s = r.summary_status || {}, std = r.loudness_standard || {}, tracks = r.audio_tracks_stats || [];
    const out = [], tmap = this.streamMap(tracks);
    const add = (key, icon, title, desc, times = []) => {
      const lvl = key === "error" ? "fail" : this.ruleLevel(s, key);
      if (lvl !== "ignore") out.push({ lvl, icon, title, desc, times });
    };
    const where = (t) => this.trackWhere(t, tmap);
    const secs = (list) => list.reduce((a, x) => a + (x.duration || 0), 0);
    if (s.error) add("error", "ph-x-circle", "ตรวจไม่สำเร็จ", s.error);
    const mc = r.metadata_check;
    if (mc && mc.enabled !== false) {
      const errs = (mc.violations || []).filter((v) => v.level === "error"), warns = (mc.violations || []).filter((v) => v.level !== "error");
      if (errs.length) add("metadata", "ph-file-x", `ข้อมูลไฟล์ไม่ตรงสเปก ${errs.length} ข้อ`, errs.map((v) => v.message).join(" · "));
      if (warns.length) add("metadata_warning", "ph-file-text", `ข้อมูลไฟล์ควรตรวจสอบ ${warns.length} ข้อ`, warns.map((v) => v.message).join(" · "));
    }
    const blacks = r.black_periods || [];
    if (s.has_black_frames && blacks.length) {
      add("black", "ph-monitor", `จอดำ ${blacks.length} ช่วง`, `รวม ${secs(blacks).toFixed(1)} วินาที`, blacks.map((b) => b.start));
    }
    const alerts = (type) => tracks.flatMap((t) => (t.volume_alerts || []).filter((a) => a.type === type).map((a) => ({ ...a, where: where(t) })));
    const tp = alerts("TRUE_PEAK");
    if (s.has_true_peak_over) {
      const mx = Math.max(...tracks.map((t) => t.true_peak_dbtp ?? -120));
      add("true_peak", "ph-trend-up", "เสียงพีคเกินเกณฑ์ (True Peak)",
        `สูงสุด ${mx.toFixed(1)} dBTP · เกณฑ์ไม่เกิน ${std.true_peak_max_dbtp ?? -1} dBTP${tp.length ? ` · ${tp.length} จุด` : ""}`, tp.map((a) => a.start));
    }
    if (s.has_loudness_out_of_spec) {
      const bad = tracks.filter((t) => !t.is_silent_track && t.loudness_ok === false);
      add("loudness", "ph-speaker-high", "ความดังรวมไม่ตรงเป้า",
        `${bad.map((t) => `${where(t)} ${t.integrated_lufs} LUFS`).join(" · ")} · เป้า ${std.target_lufs}±${std.tolerance_lu} LUFS`);
    }
    if (s.mono_sum_would_clip) add("mono_clip", "ph-wave-square", "รวมเป็นโมโนแล้วเสียงแตก", `Mono Sum ${(+s.mono_sum_peak_dbfs).toFixed(1)} dBFS`);
    const loud = alerts("TOO_LOUD");
    if (s.has_high_volume_alert) add("too_loud", "ph-speaker-simple-high", `ช่วงเสียงดังเกิน ${loud.length} ช่วง`,
      `เกิน ${std.short_term_high_lufs ?? ""} LUFS (Short-term) รวม ${secs(loud).toFixed(1)} วินาที`, loud.map((a) => a.start));
    const low = alerts("TOO_LOW");
    if (s.has_low_volume_alert) add("too_low", "ph-speaker-simple-low", `ช่วงเสียงเบาเกิน ${low.length} ช่วง`,
      `ต่ำกว่า ${std.short_term_low_lufs ?? ""} LUFS (Short-term) รวม ${secs(low).toFixed(1)} วินาที`, low.map((a) => a.start));
    const sg = this.silenceGroups(s, tracks);
    const whole = sg.filter((g) => g.whole), part = sg.filter((g) => !g.whole);
    if (whole.length) add("silent_track", "ph-speaker-slash", "ไม่มีเสียงทั้ง Audio Track", `Track ${this.fmtSpan(whole.map((g) => g.stream_no), "A")} เงียบตลอดรายการ`);
    if (part.length) add("silent_channel", "ph-speaker-none", "บาง Channel ไม่มีเสียง", part.map((g) => `A${g.stream_no} Ch ${this.fmtSpan(g.silent_channels)}`).join(", "));
    if (s.has_silence) {
      const sil = tracks.flatMap((t) => t.is_silent_track ? [] : (t.silence_periods || []));
      add("silence", "ph-speaker-x", `ช่วงเสียงเงียบ ${sil.length} ช่วง`, `รวม ${secs(sil).toFixed(1)} วินาที`, sil.map((x) => x.start));
    }
    const pairs = (r.phase_check || {}).pairs || [];
    if (s.has_phase_inverted) add("phase_inverted", "ph-arrows-down-up", "เสียงกลับเฟส (Polarity)",
      pairs.filter((p) => p.polarity_inverted).map((p) => `${p.label} corr ${this.fmtCorr(p.correlation)}`).join(" · "));
    const oop = pairs.flatMap((p) => p.out_of_phase_periods || []);
    if (s.has_out_of_phase) add("phase_out", "ph-wave-sine", `ช่วงเสียงเฟสกลับ ${oop.length} ช่วง`, (s.out_of_phase_pairs || []).join(", "), oop.map((x) => x.start));
    if (s.has_audio_track_mismatch) add("track_mismatch", "ph-hash", "จำนวน Track / Channel เสียงไม่ตรง",
      (r.audio_track_alert || {}).message || this.layoutText(tracks));
    // เวลาเดียวกันจากหลาย channel (เช่น เงียบทั้ง Ch1/Ch2) = จุดเดียว
    out.forEach((i) => { i.times = [...new Set(i.times.map((t) => Math.round(t * 2) / 2))].sort((a, b) => a - b); });
    return out.sort((a, b) => (a.lvl !== "fail") - (b.lvl !== "fail"));
  }

  renderIssues(result) {
    if (!this.issuesBox) return;
    if (!result) { this.issuesBox.classList.add("hidden"); this.issuesList.innerHTML = ""; return; }
    const items = this.buildIssues(result);
    this.issuesBox.classList.remove("hidden");
    this.issuesCount.textContent = items.length;
    this.issuesCount.className = `badge-tag ${items.some((i) => i.lvl === "fail") ? "danger" : items.length ? "warn" : "ok"}`;
    if (!items.length) {
      this.issuesList.innerHTML = '<li class="issue ok"><i class="ph-bold ph-check-circle"></i><div><b>ไม่พบปัญหา</b><span>ภาพ เสียง และข้อมูลไฟล์อยู่ในเกณฑ์ทั้งหมด</span></div></li>';
      return;
    }
    const MAX = 8;
    this.issuesList.innerHTML = items.map((i) => {
      const tc = i.times.slice(0, MAX).map((t) => `<button type="button" class="tc-chip" data-t="${t}" title="ดูคลิปช่วงนี้"><i class="ph-bold ph-play"></i>${this.toTimecode(t).slice(0, 8)}</button>`).join("");
      const more = i.times.length > MAX ? `<span class="tc-more">+${i.times.length - MAX}</span>` : "";
      return `<li class="issue ${i.lvl}">
        <i class="ph-bold ${i.icon}"></i>
        <div><b>${this.escapeHtml(i.title)}${i.lvl === "warn" ? ' <em class="lv">เตือน</em>' : ""}</b>
          <span>${this.escapeHtml(i.desc || "")}</span>
          ${tc ? `<div class="tc-row">${tc}${more}</div>` : ""}</div></li>`;
    }).join("");
    this.issuesList.querySelectorAll(".tc-chip").forEach((b) => b.addEventListener("click", () => this.seekShotTo(+b.dataset.t)));
  }

  /** ระดับของหัวข้อตามกฎ Pass/Fail ที่บันทึกในรายงาน (fail | warn | ignore) — รายงานเก่าใช้ค่าเริ่มต้น */
  ruleLevel(summary, key) {
    const s = summary || {};
    if (Array.isArray(s.rule_failed)) {
      if (s.rule_failed.includes(key)) return "fail";
      if ((s.rule_warned || []).includes(key)) return "warn";
      if ((s.rule_ignored || []).includes(key)) return "ignore";
    }
    if (key === "metadata_warning") return (s.rules || {}).metadata === "ignore" ? "ignore" : "warn";
    const p = ((this.schema || {}).params || []).find((x) => x.key === `rule_${key}`);
    return (s.rules || {})[key] || (p && p.default) || "fail";
  }

  displayQCResult(result) {
    if (result.technical_metadata && !result.technical_metadata.error) this.renderTechMetadata(result.technical_metadata);
    const summary = result.summary_status || {};
    const verdict = summary.verdict || "PASSED";
    const isLufs = Array.isArray(result.audio_tracks_stats) && result.audio_tracks_stats.some((t) => "integrated_lufs" in t);
    const std = result.loudness_standard || {};
    this.currentResult = result;
    this.currentReport = result.report_file || null;
    this._liveJob = null;
    this.showDetail(true);
    this.renderMetaCheck(result.metadata_check, result.metadata_check);
    if (window.Standards) window.Standards.render(result, this.presets);
    const metaOnly = !!summary.metadata_only;
    this.toggleSignalCards(!metaOnly);
    if (result.metadata?.filename) {
      this.activeFilename = result.metadata.filename;
      this.activeFileName.textContent = result.metadata.filename;
    }

    // Verdict Badge
    this.qcVerdictBadge.className = `verdict-badge ${verdict.toLowerCase()}`;
    const badgeText = this.qcVerdictBadge.querySelector(".verdict-text");
    const badgeIcon = this.qcVerdictBadge.querySelector(".verdict-icon");
    if (badgeText) badgeText.textContent = verdict;
    if (badgeIcon) {
      badgeIcon.innerHTML = verdict === "PASSED" ? '<i class="ph-bold ph-seal-check"></i>' : (verdict === "WARNING" ? '<i class="ph-bold ph-warning"></i>' : '<i class="ph-bold ph-x-circle"></i>');
    }
    this.verdictHeadline.textContent = metaOnly
      ? ({ PASSED: "Metadata ผ่าน — ส่งเข้า passed (ไม่ได้ตรวจภาพ/เสียง)", WARNING: "Metadata ผ่าน (มีข้อเตือน) — ไม่ได้ตรวจภาพ/เสียง" }[verdict]
        || "Metadata ไม่ผ่าน — หยุดก่อนตรวจภาพ/เสียง")
      : ({ PASSED: "ผ่านเกณฑ์มาตรฐานออกอากาศ (PASSED)", WARNING: "ผ่าน — มีคำเตือน (WARNING)" }[verdict]
        || "ไม่ผ่านเกณฑ์มาตรฐาน (FAILED)");
    if (result.scope) {
      if (metaOnly) this.verdictHeadline.textContent = `Metadata ${verdict === "FAILED" ? "ไม่ผ่าน" : "ผ่าน"}`;
      this.verdictHeadline.textContent += ` · ตรวจบางส่วน: ${result.scope.text || this.scopeText(result.scope)}`;
    }

    // Black Periods List (click -> jump to error shot)
    const blacks = result.black_periods || [];
    const minBlack = summary.min_black_duration;
    this.blackCountBadge.textContent = `จอดำ: ${blacks.length} ช่วง`;
    if (!blacks.length) {
      this.blackPeriodsList.innerHTML = `
        <div class="empty-list-state">
          <i class="ph-bold ph-check-circle" style="color: var(--accent-emerald);"></i>
          <span>ไม่พบจอดำ${minBlack ? ` ที่ยาว ≥ ${this.fmtBlackDur(minBlack)}` : ""}</span>
        </div>`;
    } else {
      this.blackPeriodsList.innerHTML = blacks.map((b) => `
        <button class="incident-item clickable" data-t="${b.start}" title="ดูคลิป Error Shot">
          <div>
            <span class="timecode">${this.toTimecode(b.start)} ➔ ${this.toTimecode(b.end)}</span>
            <span class="dur">(${b.duration.toFixed(2)}s)</span>
          </div>
          <span class="badge-tag danger">${this.escapeHtml(b.type)}</span>
          <i class="ph-bold ph-play-circle play-ico"></i>
        </button>`).join("");
      this.blackPeriodsList.querySelectorAll("[data-t]").forEach((b) => b.addEventListener("click", () => this.seekShotTo(+b.dataset.t)));
    }

    // Criteria pills
    const U = (t) => (window.QCUnits ? QCUnits.wrap(t) : t);     // หน่วย (LUFS / dBTP …) มี tooltip อธิบาย
    const pill = (ok, okTxt, badTxt, warn = false) =>
      `<span class="criteria-pill ${ok ? "success" : (warn ? "warn" : "error")}"><i class="ph-bold ${ok ? "ph-check-circle" : (warn ? "ph-warning" : "ph-x-circle")}"></i> ${U(ok ? okTxt : badTxt)}</span>`;
    // สีของ pill ตามกฎ Pass/Fail ที่ใช้ตอนตรวจ: fail = แดง, warn = เหลือง, ignore = เทา (ไม่นำมาตัดสิน)
    const rp = (key, hit, okTxt, badTxt) => {
      if (!hit) return okTxt ? pill(true, okTxt, "") : "";
      const lv = this.ruleLevel(summary, key);
      if (lv === "ignore") return `<span class="criteria-pill ignored" title="Ignore — ไม่นำมาตัดสิน"><i class="ph-bold ph-minus-circle"></i> ${U(badTxt)} (ไม่นำมาตัดสิน)</span>`;
      return pill(false, okTxt, badTxt, lv === "warn");
    };
    const tracks = result.audio_tracks_stats || [];
    let c = '<div class="verdict-criteria-list">';
    const mc = result.metadata_check;
    if (mc && mc.enabled !== false) {
      c += rp("metadata", !mc.passed, `Metadata ผ่าน (${mc.rules_count} rules)`, `Metadata ไม่ผ่าน ${mc.errors} ข้อ`);
      if (mc.warnings) c += rp("metadata_warning", true, "", `Metadata เตือน ${mc.warnings} ข้อ`);
    }
    if (!metaOnly) {
      c += rp("black", summary.has_black_frames, "ภาพปกติ (0 จอดำ)", `พบจอดำ ${blacks.length} ช่วง`);
      if (isLufs) {
        const pi = summary.program_integrated_lufs;
        c += rp("loudness", summary.has_loudness_out_of_spec,
          `Loudness ${pi ?? "—"} LUFS (เป้า ${std.target_lufs}±${std.tolerance_lu})`,
          `Loudness นอกเป้า ${std.target_lufs}±${std.tolerance_lu} LUFS`);
        const tpMax = Math.max(...tracks.map((t) => t.true_peak_dbtp ?? -120));
        c += rp("true_peak", summary.has_true_peak_over, `True Peak ${tpMax > -120 ? tpMax.toFixed(1) : "—"} dBTP`, `True Peak เกิน ${tpMax.toFixed(1)} dBTP`);
        if ("mono_sum_peak_dbfs" in summary) {
          const mp = (+summary.mono_sum_peak_dbfs).toFixed(1);
          c += rp("mono_clip", summary.mono_sum_would_clip, `Mono Sum ${mp} dBFS`, `Mono Sum Clipping ${mp} dBFS`);
        }
        const ph = result.phase_check;
        if (ph && ph.enabled && (ph.pairs || []).length) {
          // คู่ที่ไม่มีสัญญาณ (channel ว่าง) ไม่ถูกตัดสิน -> สรุปเป็นจำนวน ไม่ต้องแสดงทีละคู่
          const live = ph.pairs.filter((p) => p.status !== "no_signal"), quiet = ph.pairs.length - live.length;
          const corrTxt = [live.map((p) => `${p.label} ${this.fmtCorr(p.correlation)}`).join(" · "),
            quiet ? `${quiet} คู่ไม่มีสัญญาณ` : ""].filter(Boolean).join(" · ");
          c += rp("phase_inverted", summary.has_phase_inverted, `Polarity ปกติ (${corrTxt})`,
            `Polarity กลับเฟส ${(summary.phase_inverted_pairs || []).join(", ")}`);
          c += rp("phase_out", summary.has_out_of_phase, "", `ช่วงเฟสกลับ ${(summary.out_of_phase_pairs || []).join(", ")}`);
        }
        const sg = this.silenceGroups(summary, tracks);
        const whole = sg.filter((g) => g.whole), part = sg.filter((g) => !g.whole);
        c += rp("silent_track", whole.length, "", `ไม่มีเสียงทั้ง Audio Track ${this.fmtSpan(whole.map((g) => g.stream_no), "A")}`);
        c += rp("silent_channel", part.length, "", `Channel ว่าง ${part.map((g) => `A${g.stream_no} Ch ${this.fmtSpan(g.silent_channels)}`).join(", ")}`);
        c += rp("silence", summary.has_silence, "", "มีช่วงเสียงเงียบ");
      } else {
        const clip = tracks.some((t) => t.is_peaking);
        c += pill(!clip, "Peak < 0 dBFS (รายงานเก่า)", "เสียง Clip ≥ 0 dBFS");
      }
      const al = result.audio_track_alert || {};
      const want = [al.expected_tracks != null ? `${al.expected_tracks} track` : "", al.expected_channels != null ? `${al.expected_channels} ch` : ""].filter(Boolean).join(" · ");
      c += rp("track_mismatch", summary.has_audio_track_mismatch, `Audio: ${this.layoutText(tracks)}`,
        `จำนวนเสียงไม่ตรง: ${this.layoutText(tracks)}${want ? ` (ต้องมี ${want})` : al.expected != null ? ` (ต้องมี ${al.expected})` : ""}`);
      c += rp("too_loud", summary.has_high_volume_alert, "", "มีช่วงดังเกิน");
      c += rp("too_low", summary.has_low_volume_alert, "", "มีช่วงเบาเกิน");
    }
    c += "</div>";
    this.verdictDetail.innerHTML = c;
    this.checksBox.classList.remove("hidden");
    this.renderIssues(result);
    if (!(result.technical_metadata && !result.technical_metadata.error)) this.renderFacts(null);

    // Loudness graph
    const tl = result.loudness_timeline;
    if (metaOnly) {
      this.loudGraph.clear();
      this.loudEmpty.classList.remove("hidden");
      this.loudEmpty.querySelector("p").textContent = "จบที่ขั้น Metadata Check — ไม่ได้ตรวจภาพ/เสียง";
    } else if (isLufs && tl && tl.tracks && tl.tracks.length) {
      this.loudEmpty.classList.add("hidden");
      this.loudGraph.setResult(tl, std, blacks, tracks, result.metadata?.duration || 0);
      const cap = `EBU R128 · เป้า ${std.target_lufs} LUFS ±${std.tolerance_lu} LU · TP ≤ ${std.true_peak_max_dbtp} dBTP`;
      this.loudCaption.innerHTML = window.QCUnits ? QCUnits.wrap(this.escapeHtml(cap)) : this.escapeHtml(cap);
    } else {
      this.loudGraph.clear();
      this.loudEmpty.classList.remove("hidden");
      this.loudEmpty.querySelector("p").textContent = isLufs ? "ไม่มี Audio Track" : "รายงานนี้เป็นรูปแบบเก่า (dBFS) — ตรวจไฟล์ใหม่อีกครั้งเพื่อดูกราฟ LUFS";
    }
    const tmap = this.streamMap(tracks);
    this.trackChips.innerHTML = tracks.map((t) => {
      const col = LoudnessGraph.color(t.track_index);
      const sm = tmap[t.track_index];
      const where = `<b title="Audio Track ${sm.sn} (ffprobe stream #${sm.idx}) · Channel ${sm.ch} จาก ${sm.n}">${this.escapeHtml(this.trackWhere(t, tmap))}</b>`;
      if (!isLufs) return `<div class="track-chip" style="--c:${col}"><span class="dot"></span>${where}<span class="mono">${t.max_peak_dbfs} dBFS</span></div>`;
      if (t.is_silent_track) return `<div class="track-chip bad" style="--c:${col}"><span class="dot"></span>${where}<span>ไม่มีเสียง · peak ${(t.max_peak_dbfs ?? -120) <= -119.9 ? "digital 0" : `${t.max_peak_dbfs} dBFS`}</span></div>`;
      return `<div class="track-chip ${t.loudness_ok && !t.true_peak_over ? "" : "bad"}" style="--c:${col}" data-track="${t.track_index}" title="คลิกเพื่อซ่อน/แสดงเส้นกราฟ">
        <span class="dot"></span>${where}
        <span class="mono">I ${t.integrated_lufs}</span>
        <span class="mono dim">TP ${t.true_peak_dbtp ?? "—"}</span>
        <span class="mono dim">LRA ${t.lra_lu}</span></div>`;
    }).join("");
    this.trackChips.querySelectorAll("[data-track]").forEach((el) => el.addEventListener("click", () => {
      el.classList.toggle("off");
      this.loudGraph.toggleTrack(+el.dataset.track);
    }));

    // Audio Incidents Table
    const label = {
      TOO_LOUD: ["🔊 ดังเกิน (Short-term)", "var(--accent-rose)"],
      TOO_LOW: ["🔉 เบาเกิน (Short-term)", "var(--accent-amber)"],
      TRUE_PEAK: ["📈 True Peak เกิน", "var(--accent-rose)"],
    };
    const rows = [];
    tracks.forEach((t) => {
      const trk = `<span class="mono" title="ffprobe stream #${tmap[t.track_index].idx}">${this.escapeHtml(this.trackWhere(t, tmap))}</span>`;
      if (t.is_silent_track) {
        const whole = tmap[t.track_index].n === tracks.filter((x) => (x.stream_index ?? 0) === (t.stream_index ?? 0) && x.is_silent_track).length;
        const pk = (t.max_peak_dbfs ?? -120) <= -119.9 ? "digital silence" : `peak ${t.max_peak_dbfs} dBFS`;
        rows.push({ t: 0, html: `<td>${trk}</td><td><span style="color:var(--accent-rose);font-weight:700">🔇 ${whole ? "Audio Track ไม่มีเสียง (ทั้งรายการ)" : "Channel ว่าง (ทั้งรายการ)"}</span></td><td colspan="3">—</td><td class="mono">${window.QCUnits ? QCUnits.wrap(pk) : pk}</td><td></td>` });
        return;
      }
      (t.volume_alerts || []).forEach((va) => {
        const [txt, col] = label[va.type] || [va.type, "var(--text-main)"];
        const lvl = va.level !== undefined ? `${va.level} ${va.unit}` : `${va.peak_dbfs} dBFS`;
        rows.push({ t: va.start, html: `<td>${trk}</td><td><span style="color:${col};font-weight:700">${txt}</span></td>
          <td>${this.toTimecode(va.start)}</td><td>${this.toTimecode(va.end)}</td><td>${va.duration.toFixed(2)}s</td><td class="mono">${window.QCUnits ? QCUnits.wrap(lvl) : lvl}</td>` });
      });
      (t.silence_periods || []).forEach((sp) => {
        rows.push({ t: sp.start, html: `<td>${trk}</td><td><span style="color:var(--accent-sky);font-weight:600">🔕 เงียบ</span></td>
          <td>${this.toTimecode(sp.start)}</td><td>${this.toTimecode(sp.end)}</td><td>${sp.duration.toFixed(2)}s</td>
          <td class="mono">&lt; ${std.silence_threshold_lufs ?? -60} ${isLufs ? "LUFS" : "dBFS"}</td>` });
      });
    });
    ((result.phase_check || {}).pairs || []).forEach((p) => {
      if (p.polarity_inverted) {
        rows.push({ t: 0, html: `<td>${this.escapeHtml(p.label)}</td><td><span style="color:var(--accent-rose);font-weight:700">🔄 Polarity กลับเฟส ทั้งรายการ</span></td>
          <td colspan="3">—</td><td class="mono">corr ${this.fmtCorr(p.correlation)}</td><td></td>` });
      }
      (p.out_of_phase_periods || []).forEach((r) => {
        rows.push({ t: r.start, html: `<td>${this.escapeHtml(p.label)}</td><td><span style="color:var(--accent-amber);font-weight:700">🔄 เฟสกลับ (Out of Phase)</span></td>
          <td>${this.toTimecode(r.start)}</td><td>${this.toTimecode(r.end)}</td><td>${r.duration.toFixed(2)}s</td><td class="mono">corr ${this.fmtCorr(r.min_correlation)}</td>` });
      });
    });
    rows.sort((a, b) => a.t - b.t);
    this.audioIncidentCountBadge.textContent = `${rows.length} รายการ`;
    this.audioIncidentsTbody.innerHTML = rows.length
      ? rows.map((r) => `<tr>${r.html}${r.html.endsWith("<td></td>") ? "" : `<td><button class="btn btn-tiny btn-ghost" data-t="${r.t}" title="ดูคลิป"><i class="ph-bold ph-play"></i></button></td>`}</tr>`).join("")
      : `<tr><td colspan="7" class="text-center empty-table-text" style="color: var(--accent-emerald);">✅ เสียงทุก Track อยู่ในเกณฑ์</td></tr>`;
    this.audioIncidentsTbody.querySelectorAll("button[data-t]").forEach((b) => b.addEventListener("click", () => this.seekShotTo(+b.dataset.t)));

    // Error shots + decision
    this.renderShots(result.error_shots || null);
    this.refreshDecision();
    if (!result.error_shots && this.currentReport && verdict !== "PASSED" && !metaOnly) {
      document.getElementById("shotList").innerHTML =
        '<div class="empty-list-state"><i class="ph ph-scissors"></i><span>รายงานนี้ตรวจก่อนมีฟีเจอร์ Error Shot — กด <b>"ตัดใหม่"</b> เพื่อสร้างคลิปจากไฟล์ต้นฉบับ</span></div>';
    }
  }

  async fetchReports() {
    try {
      const res = await fetch("/api/reports");
      const data = await res.json();
      this.renderReportsList(data.reports || []);
    } catch (e) {
      console.error("Error fetching reports:", e);
    }
  }

  renderReportsList(reports) {
    this.reportsArchiveList.innerHTML = "";
    if (reports.length === 0) {
      this.reportsArchiveList.innerHTML = `
        <div class="empty-list-state">
          <i class="ph ph-folder-dashed"></i>
          <span>ยังไม่มีรายงานที่ถูกบันทึกใน output/</span>
        </div>
      `;
      return;
    }

    reports.forEach((rep) => {
      const card = document.createElement("div");
      card.className = "report-item-card";
      const verdict = rep.summary?.verdict || "PASSED";
      const verdictColor = verdict === "PASSED" ? "var(--accent-emerald)" : (verdict === "WARNING" ? "var(--accent-amber)" : "var(--accent-rose)");

      card.innerHTML = `
        <div class="report-item-main">
          <h5>${rep.filename}</h5>
          <div class="report-item-meta">
            <span><i class="ph ph-calendar"></i> ${rep.created}</span>
            <span><i class="ph ph-file-text"></i> ${rep.size_kb} KB</span>
            <span style="color: ${verdictColor}; font-weight: 700;">● ${verdict}</span>
          </div>
        </div>
        <div class="report-actions">
          <button class="btn btn-tiny btn-ghost" title="เปิดดูข้อมูล JSON" onclick="app.viewReport('${rep.filename}')">
            <i class="ph-bold ph-eye"></i> ดูผล
          </button>
          <a class="btn btn-tiny btn-ghost" title="ดาวน์โหลด JSON" href="/api/reports/${encodeURIComponent(rep.filename)}?download=true">
            <i class="ph-bold ph-download-simple"></i> JSON
          </a>
        </div>
      `;
      this.reportsArchiveList.appendChild(card);
    });
  }

  async viewReport(filename, opts = {}) {
    try {
      const res = await fetch(`/api/reports/${encodeURIComponent(filename)}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const report = await res.json();
      report.report_file = report.report_file || filename;
      if (!opts.quiet) {   // เปิดจากที่อื่น (Logs / pending) -> เลือกรายการที่ตรงกันใน feed ด้วย
        const it = this.feedItems().find((x) => x.report_file === report.report_file);
        this.selectedKey = it ? it.key : null;
        this.viewJobId = it ? it.job_id : null;
        this.renderJobs();
      }
      this.displayQCResult(report);
      this.switchTab("monitoring");
      if (!opts.quiet) this.showToast(`โหลดรายงาน ${filename} สำเร็จ`, "success");
      if (opts.autoShots) {
        document.getElementById("shotsCard").scrollIntoView({ behavior: "smooth", block: "start" });
        await this.ensureShots();
      }
    } catch (e) {
      this.showToast("ไม่สามารถเปิดรายงาน: " + e.message, "error");
    }
  }

  /** รายงานเก่า (ก่อนมีฟีเจอร์) ไม่มี error_shots → ตัดให้อัตโนมัติจากไฟล์ต้นฉบับ */
  async ensureShots() {
    const r = this.currentResult;
    if (!r || !this.currentReport) return;
    const verdict = (r.summary_status || {}).verdict;
    const has = r.error_shots && (r.error_shots.shots || []).some((s) => s.file);
    if (has || verdict === "PASSED" || (r.summary_status || {}).metadata_only) return;
    await this.recutShots();
  }

  // =========================================================
  // ACTIONS
  // =========================================================
  async handleStartQC() {
    const filenames = [...this.selected];
    if (!filenames.length) {
      this.showToast("กรุณาเลือกไฟล์ที่ต้องการตรวจอย่างน้อย 1 ไฟล์", "error");
      return;
    }
    const settings = window.QC && QC.can("settings.edit") ? this.getFormSettings() : undefined;
    this.audioPeakHolds = {};
    this.btnStartQC.disabled = true;
    try {
      const res = await fetch("/api/qc/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ filenames, settings, scope: this.scopeForStart() }),
      });
      const data = await res.json();
      if (!res.ok) {
        this.showToast(data.error || "เริ่มการทำงานไม่สำเร็จ", "error");
        return;
      }
      (data.errors || []).forEach((e) => this.showToast(`${e.filename}: ${e.error}`, "error"));
      this.showToast(`เข้าคิว ${data.jobs.length} ไฟล์${data.jobs[0].scope_text ? ` · ตรวจบางส่วน: ${data.jobs[0].scope_text}` : ""}`, "success");
      this.selected.clear();
      this.viewJobId = data.jobs[0].id;
      this.selectedKey = data.jobs[0].id;
      await this.pollJobs();
      this.renderFileList();
      this.closePicker();
    } catch (e) {
      this.showToast("เกิดข้อผิดพลาดในการเชื่อมต่อเซิร์ฟเวอร์", "error");
    } finally {
      this.updateSelectionUI();
    }
  }

  async cancelJob(id) {
    try {
      await fetch("/api/qc/cancel", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id }) });
    } catch (e) { this.showToast("ยกเลิกไม่สำเร็จ", "error"); }
  }

  async handleCancelQC() {
    if (!(await this.confirmDialog("หยุดงานตรวจทั้งหมด (ทั้งที่กำลังตรวจและรอคิว)?", { title: "หยุดทั้งหมด", yes: "หยุด", danger: true }))) return;
    try {
      await fetch("/api/qc/cancel", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      this.showToast("ส่งคำสั่งยกเลิกทั้งหมดแล้ว", "info");
    } catch (e) {
      this.showToast("ยกเลิกไม่สำเร็จ", "error");
    }
  }

  copyLogsToClipboard() {
    const text = this.fullTerminal.innerText;
    navigator.clipboard.writeText(text).then(() => {
      this.showToast("คัดลอก Log ทั้งหมดลงคลิปบอร์ดแล้ว", "success");
    }).catch(() => {
      this.showToast("ไม่สามารถคัดลอกคลิปบอร์ดได้", "error");
    });
  }

  // =========================================================
  // UTILITIES
  // =========================================================
  toTimecode(seconds) {
    if (isNaN(seconds) || seconds < 0) return "00:00:00.000";
    const hrs = Math.floor(seconds / 3600);
    const mins = Math.floor((seconds % 3600) / 60);
    const secs = Math.floor(seconds % 60);
    const msecs = Math.floor((seconds % 1) * 1000);
    return `${String(hrs).padStart(2, '0')}:${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}.${String(msecs).padStart(3, '0')}`;
  }

  formatSeconds(secs) {
    if (isNaN(secs) || secs < 0) return "00:00";
    const m = Math.floor(secs / 60);
    const s = Math.floor(secs % 60);
    return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  }

  escapeHtml(str) {
    const div = document.createElement("div");
    div.textContent = str;
    return div.innerHTML;
  }

  showToast(msg, type = "info") {
    const container = document.getElementById("toastContainer");
    if (!container) return;

    const toast = document.createElement("div");
    toast.className = `toast ${type}`;
    const icon = type === "success" ? "ph-check-circle" : (type === "error" ? "ph-x-circle" : "ph-info");
    toast.innerHTML = `<i class="ph-bold ${icon}"></i> <span>${msg}</span>`;

    container.appendChild(toast);
    setTimeout(() => {
      toast.style.opacity = "0";
      toast.style.transform = "translateX(100%)";
      toast.style.transition = "all 0.3s ease";
      setTimeout(() => toast.remove(), 300);
    }, this.toastMs || 3500);
  }
}

// Instantiate global app
window.addEventListener("DOMContentLoaded", async () => {
  await window.QC.ready;               // session.js: ผู้ใช้ + สิทธิ์ ต้องพร้อมก่อน
  window.app = new BroadcastQCApp();
});

/* ============================================================================
   MONITORING MODE  (Manual / Auto = Loop Monitor เฝ้าโฟลเดอร์ Input)
   ============================================================================ */
const ModeUI = (() => {
  const $ = (id) => document.getElementById(id);
  let busy = false, state = null;

  function render(d) {
    state = d;
    const auto = d.mode === "auto", paused = !!d.loop.is_paused;
    [["modeManual", !auto], ["modeAuto", auto]].forEach(([id, on]) => {
      const b = $(id);
      b.classList.toggle("active", on);
      b.setAttribute("aria-checked", String(on));
    });
    const webOnly = d.qc_enabled === false;    // Web App: Desktop App เป็นผู้ตรวจ
    $("modeCaption").textContent = webOnly
      ? "Web App — อัปโหลดไฟล์เข้า Input แล้ว Desktop App จะตรวจให้อัตโนมัติ (เช็คทุก 1 นาที) · ผลตรวจแสดงที่นี่"
      : auto
      ? (paused ? "Auto (พักอยู่) — ไฟล์ใหม่จะรอจนกด \"ทำต่อ\"" : `Auto — ไฟล์ใหม่ใน Input ที่ตรง ${d.loop.file_pattern || "*.mxf"} จะถูกตรวจอัตโนมัติ`)
      : "Manual — กด \"เลือกไฟล์ตรวจ\" เพื่อเลือกไฟล์จาก Input เอง";
    // ผลสแกนรอบล่าสุด: บอกว่าทำไมยังไม่มีงาน (ไม่ตรงรูปแบบ / รอคัดลอกเสร็จ / ตรวจไปแล้ว)
    const sc = d.loop.scan || {}, hint = $("loopScanHint");
    let msg = "", warn = false;
    if (auto && sc.time) {
      const un = sc.unmatched || [], wt = sc.waiting || [];
      if (sc.error) { msg = `⚠ ${sc.error}`; warn = true; }
      else if (sc.queued || d.loop.current_file) msg = "";
      else if (wt.length) msg = `⏳ รอไฟล์คัดลอกเสร็จ: ${wt.slice(0, 2).join(", ")}${wt.length > 2 ? ` +${wt.length - 2}` : ""}`;
      else if (!sc.found && un.length) {
        msg = `⚠ พบ ${un.length} ไฟล์ใน Input แต่ไม่ตรงรูปแบบ ${d.loop.file_pattern} (เช่น ${un.slice(0, 2).join(", ")}) — ปรับได้ที่ Settings → ระบบ → Loop Monitor → รูปแบบไฟล์`;
        warn = true;
      } else if (!sc.found) msg = "Input ว่าง — วางไฟล์ในโฟลเดอร์ Input แล้วระบบจะเริ่มตรวจเอง";
      else if (sc.done === sc.found) msg = `ไฟล์ใน Input ทั้ง ${sc.done} ไฟล์ตรวจไปแล้ว — วางไฟล์ใหม่ หรือแก้ไฟล์เดิมเพื่อให้ตรวจซ้ำ`;
      if (msg && un.length && sc.found) msg += ` · ข้าม ${un.length} ไฟล์ที่ไม่ตรงรูปแบบ`;
    }
    // Online Folder (NAS): สถานะแต่ละ Mapping — สแกนทุก 60 วินาที
    const onl = (d.loop.sources || []).filter((s) => s.kind === "online");
    if (auto && onl.length) {
      const parts = onl.map((s) => s.error ? `⚠ ${s.error}`
        : `${s.source} ✓ ${s.found} ไฟล์${s.claimed ? ` (เครื่องอื่นกำลังตรวจ ${s.claimed})` : ""}`);
      msg = [msg, `Online (เช็คทุก ${onl[0].interval} วินาที): ${parts.join(" · ")}`].filter(Boolean).join(" — ");
      if (onl.some((s) => s.error)) warn = true;
    }
    hint.textContent = msg;
    hint.classList.toggle("hidden", !msg);
    hint.classList.toggle("warn", warn);
    $("loopRunning").textContent = webOnly ? "DESKTOP QC" : auto ? (paused ? "PAUSED" : "AUTO ON") : "MANUAL";
    $("loopDot").className = `status-dot ${auto ? (paused ? "idle" : "running") : "idle"}`;
    $("loopProcessedCount").textContent = d.loop.processed_count || 0;
    $("loopPassedCount").textContent = d.loop.passed || 0;
    $("loopFailedCount").textContent = d.loop.failed || 0;
    $("loopQueueSize").textContent = d.loop.queue_size || 0;
    const cur = $("loopCurrentFile");
    cur.innerHTML = d.loop.current_file ? `<i class="ph-bold ph-film-strip"></i> ${QC.esc(d.loop.current_file)}` : "";
    cur.classList.toggle("hidden", !d.loop.current_file);
    $("loopStats").classList.toggle("is-auto", auto);
    $("btnOpenPicker").classList.toggle("hidden", auto || webOnly || !QC.can("qc.run"));
    $("btnLoopPause").classList.toggle("hidden", !auto || paused || !QC.can("loop.control"));
    $("btnLoopResume").classList.toggle("hidden", !auto || !paused || !QC.can("loop.control"));
    if (!d.can_switch) document.querySelectorAll(".mode-opt").forEach((b) => {
      b.disabled = true;
      b.title = webOnly ? "Web App ไม่ตรวจ QC เอง — Desktop App เป็นผู้ตรวจ" : "ต้องมีสิทธิ์ควบคุม Loop (loop.control)";
    });
  }

  async function refresh() {
    if (!QC.can("loop.view")) {   // ไม่มีสิทธิ์ดู Loop -> Manual อย่างเดียว
      $("btnOpenPicker").classList.toggle("hidden", !QC.can("qc.run"));
      return;
    }
    try {
      const r = await fetch("/api/monitor/mode");
      if (r.ok) render(await r.json());
    } catch (e) { /* offline: keep last state */ }
  }

  async function setMode(mode) {
    if (busy || !state || state.mode === mode) return;
    if (mode === "auto") {
      const ok = await app.confirmDialog("เปิดโหมด Auto?\nระบบจะเฝ้าโฟลเดอร์ Input และตรวจไฟล์ใหม่ทุกไฟล์อัตโนมัติ (Metadata → QC) — จำโหมดไว้แม้รีสตาร์ทเซิร์ฟเวอร์",
        { title: "สลับเป็น Auto", yes: "เปิด Auto" });
      if (!ok) return;
    }
    busy = true;
    try {
      const r = await fetch("/api/monitor/mode", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ mode }) });
      const d = await r.json();
      if (!r.ok) { app.showToast(d.error || "สลับโหมดไม่สำเร็จ", "error"); return; }
      render(d);
      app.showToast(mode === "auto" ? "โหมด Auto: เริ่มเฝ้าโฟลเดอร์ Input แล้ว" : "โหมด Manual: หยุดเฝ้าโฟลเดอร์แล้ว", "success");
    } catch (e) { app.showToast("เชื่อมต่อเซิร์ฟเวอร์ไม่ได้", "error"); }
    finally { busy = false; }
  }

  async function loopAct(action) {
    try {
      const d = await (await fetch(`/api/loop/${action}`, { method: "POST" })).json();
      app.showToast(d.message || action, d.success === false ? "info" : "success");
    } catch (e) { app.showToast("ดำเนินการไม่สำเร็จ", "error"); }
    refresh();
  }

  function init() {
    $("modeManual").addEventListener("click", () => setMode("manual"));
    $("modeAuto").addEventListener("click", () => setMode("auto"));
    $("btnLoopPause").addEventListener("click", () => loopAct("pause"));
    $("btnLoopResume").addEventListener("click", () => loopAct("resume"));
    refresh();
    setInterval(refresh, 3000);
  }
  return { init, refresh };
})();

/* ============================================================================
   METADATA PRE-CHECK RULES  (Settings tab)
   ============================================================================ */
const RulesUI = (() => {
  const $ = (id) => document.getElementById(id);
  const OPS = { eq: "=", ne: "≠", in: "อยู่ใน (list)", not_in: "ไม่อยู่ใน (list)", gt: ">", gte: "≥", lt: "<", lte: "≤",
                between: "ระหว่าง [min,max]", approx: "ประมาณ [ค่า,±]", regex: "regex", exists: "ต้องมีค่า", not_exists: "ต้องไม่มีค่า" };
  // Field ที่ ffprobe อ่านได้ (qcsuite/engine/metadata.py) — dropdown จริง + "กำหนดเอง" สำหรับ path อื่น
  const FIELD_GROUPS = [
    ["Video", ["video.resolution", "video.width", "video.height", "video.codec", "video.profile", "video.fps",
               "video.field_order", "video.scan_type", "video.pixel_format", "video.definition"]],
    ["Broadcast", ["technology_definition.broadcast_format", "technology_definition.definition",
                   "technology_definition.scan_type", "technology_definition.frame_rate_fps"]],
    ["Audio", ["audio.codec", "audio.sample_rate", "audio.channels", "audio.stream_count", "audio.layout"]],
    ["File", ["duration_sec", "duration_timecode", "format", "file_info.extension", "file_info.size_mb", "file_info.name"]],
  ];
  const FIELDS = FIELD_GROUPS.flatMap(([, f]) => f);
  const CUSTOM = "__custom__";
  /* คู่มือของแต่ละ Field: d = ความหมาย/รูปแบบค่า · c = ค่าที่พบบ่อย (กดเพื่อใส่) · def = เงื่อนไขเริ่มต้นเมื่อเลือก Field นี้
     ค่าอ้างอิงจาก qcsuite/engine/metadata.py (ffprobe) */
  const FIELD_INFO = {
    "video.resolution": { d: "กว้าง x สูง (pixel) เช่น 1920x1080", c: ["1920x1080", "1440x1080", "1280x720", "3840x2160", "720x576"], def: ["in", ["1920x1080"]] },
    "video.width": { d: "ความกว้าง (pixel) — ตัวเลข", c: [1920, 1440, 1280, 3840, 720], def: ["gte", 1920] },
    "video.height": { d: "ความสูง (pixel) — ตัวเลข", c: [1080, 720, 2160, 576], def: ["eq", 1080] },
    "video.codec": { d: "ชื่อ codec ตาม ffprobe (ตัวเล็ก)", c: ["h264", "hevc", "mpeg2video", "prores", "dnxhd", "jpeg2000"], def: ["in", ["h264", "mpeg2video"]] },
    "video.profile": { d: "profile ของ codec — ข้อความตาม ffprobe (เช่น XAVC = High 10 Intra / High 4:2:2 Intra)", c: ["High", "High 10 Intra", "High 4:2:2 Intra", "Main", "4:2:2"], def: ["in", ["High 10 Intra", "High 4:2:2 Intra"]] },
    "video.fps": { d: "เฟรมต่อวินาที (ไฟล์ interlaced 1080i50 = 25) — ใช้ ประมาณ [ค่า,±] กันทศนิยมคลาด", c: [25, 29.97, 50, 23.976, 30], def: ["approx", [25, 0.01]] },
    "video.field_order": { d: "tt / bb = interlaced (top / bottom field first) · progressive = ไม่ interlace", c: ["tt", "bb", "progressive"], def: ["in", ["tt"]] },
    "video.scan_type": { d: "Interlaced หรือ Progressive (คำนวณจาก field_order)", c: ["Interlaced", "Progressive"], def: ["eq", "Interlaced"] },
    "video.pixel_format": { d: "รูปแบบ pixel — 422 = chroma 4:2:2 · 10le = 10 bit", c: ["yuv422p10le", "yuv420p10le", "yuv422p", "yuv420p"], def: ["in", ["yuv422p10le", "yuv420p10le"]] },
    "video.definition": { d: "จัดกลุ่มจากความละเอียด", c: ["High Definition", "Standard Definition", "Ultra HD (4K)"], def: ["eq", "High Definition"] },
    "technology_definition.broadcast_format": { d: "รูปแบบ \"1080i50 (h264)\" — มีชื่อ codec ต่อท้าย จึงควรใช้ regex เช่น ^1080i50", c: ["^1080i50", "^1080p25", "^720p50", "^2160p50"], def: ["regex", "^1080i50"] },
    "technology_definition.definition": { d: "เหมือน video.definition", c: ["High Definition", "Standard Definition", "Ultra HD (4K)"], def: ["eq", "High Definition"] },
    "technology_definition.scan_type": { d: "เหมือน video.scan_type", c: ["Interlaced", "Progressive"], def: ["eq", "Interlaced"] },
    "technology_definition.frame_rate_fps": { d: "เหมือน video.fps (ปัดทศนิยม 3 ตำแหน่ง)", c: [25, 29.97, 50], def: ["approx", [25, 0.01]] },
    "audio.codec": { d: "codec ของ Audio Track แรก — PCM 24 bit = pcm_s24le", c: ["pcm_s24le", "pcm_s16le", "aac"], def: ["in", ["pcm_s24le"]] },
    "audio.sample_rate": { d: "Hz ของ Audio Track แรก — ตัวเลข", c: [48000, 44100], def: ["eq", 48000] },
    "audio.channels": { d: "จำนวน Channel รวมทุก Audio Track — เช่น 1 track × 8 ch = 8", c: [2, 4, 8, 16], def: ["gte", 4] },
    "audio.stream_count": { d: "จำนวน Audio Track (stream) ของไฟล์ — MXF 1 track 8 ch = 1, MXF mono 8 track = 8", c: [1, 2, 4, 8], def: ["gte", 1] },
    "audio.layout": { d: "จำนวน channel ของแต่ละ Audio Track ต่อด้วย + เช่น 1+1+1+1 = mono 4 track · 8 = 1 track 8 ch", c: ["1+1+1+1", "1+1+1+1+1+1+1+1", "2+2", "8"], def: ["in", ["1+1+1+1"]] },
    "duration_sec": { d: "ความยาว (วินาที) — ตัวเลข", c: [30, 60, 600, 3600], def: ["gt", 0] },
    "duration_timecode": { d: "ความยาวแบบ HH:MM:SS.xx — ใช้ regex ถ้าต้องการ", c: ["^00:"], def: ["regex", "^00:"] },
    "format": { d: "container ตาม ffprobe — mov/mp4 = \"mov,mp4,m4a,3gp,3g2,mj2\" จึงควรใช้ regex", c: ["mxf", "mov", "mpegts"], def: ["regex", "mxf"] },
    "file_info.extension": { d: "นามสกุลไฟล์ มีจุดนำหน้า เช่น .mxf", c: [".mxf", ".mov", ".mp4"], def: ["in", [".mxf"]] },
    "file_info.size_mb": { d: "ขนาดไฟล์ (MB) — ตัวเลข", c: [1, 100, 1000], def: ["gt", 1] },
    "file_info.name": { d: "ชื่อไฟล์ — ใช้ regex ตรวจรูปแบบการตั้งชื่อ", c: ["^[A-Z0-9_]+\\.mxf$"], def: ["regex", "^[A-Z0-9_]+\\.mxf$"] },
  };
  let sample = null, sampleName = "";          // metadata ของไฟล์ทดสอบ -> แสดง "ค่าในไฟล์นี้"
  const getPath = (o, path) => String(path || "").split(".").reduce((x, k) => (x && typeof x === "object" ? x[k] : undefined), o);
  const fmtVal = (v) => (v === undefined ? "ไม่มี field นี้" : v === null || v === "" ? "(ว่าง)" : typeof v === "object" ? JSON.stringify(v) : String(v));
  function valueHelp(r, i, dis) {
    const info = FIELD_INFO[r.field];
    const parts = [];
    if (info) parts.push(`<div class="vh-desc">${QC.esc(info.d)}</div>`);
    if (sample) {
      const v = getPath(sample, r.field);
      parts.push(`<div class="vh-sample">ไฟล์ <span class="mono" data-no-i18n>${QC.esc(sampleName)}</span>: ${v === undefined || v === null || v === "" || typeof v === "object"
        ? `<b>${QC.esc(fmtVal(v))}</b>` : `<button type="button" class="chip-btn mono" data-use="${i}" data-v="${QC.esc(String(v))}" ${dis} title="ใช้ค่านี้">${QC.esc(String(v))}</button>`}</div>`);
    }
    if (info && info.c && !["exists", "not_exists"].includes(r.op)) {
      parts.push(`<div class="vh-chips">${info.c.map((c) => `<button type="button" class="chip-btn mono" data-use="${i}" data-v="${QC.esc(String(c))}" ${dis}>${QC.esc(String(c))}</button>`).join("")}</div>`);
    }
    return parts.length ? `<div class="value-help">${parts.join("")}</div>` : "";
  }
  /** กดค่าแนะนำ: list -> เพิ่มเข้า list · between -> [v, v] · approx -> [v, ±เดิม] · อื่นๆ -> แทนที่ */
  function useValue(r, raw) {
    const v = raw !== "" && !isNaN(+raw) && !/^0\d/.test(raw) ? +raw : raw;
    if (["in", "not_in"].includes(r.op)) {
      const list = Array.isArray(r.value) ? r.value : [];
      r.value = list.some((x) => String(x) === String(v)) ? list : [...list, v];
    } else if (r.op === "between") r.value = [v, v];
    else if (r.op === "approx") r.value = [v, Array.isArray(r.value) && r.value.length === 2 ? r.value[1] : 0.01];
    else if (!["exists", "not_exists"].includes(r.op)) r.value = v;
  }
  function fieldCell(r, dis) {
    const known = FIELDS.includes(r.field);
    const custom = !known || r._custom;
    const opts = FIELD_GROUPS.map(([g, fs]) => `<optgroup label="${g}">${fs.map((f) => `<option value="${f}" ${!custom && r.field === f ? "selected" : ""}>${f}</option>`).join("")}</optgroup>`).join("");
    return `<div class="field-pick">
      <select class="form-control compact mono" data-k="field_sel" ${dis} aria-label="Field">${opts}
        <option value="${CUSTOM}" ${custom ? "selected" : ""}>✎ กำหนดเอง…</option></select>
      ${custom ? `<input class="form-control compact mono" data-k="field" value="${QC.esc(r.field || "")}" placeholder="เช่น video.color_space" ${dis} aria-label="Field (กำหนดเอง)">` : ""}
    </div>`;
  }
  // ระดับแบบเดียวกันทั้ง 2 Tier: ui = fail | warn | ignore  (Metadata Rule เก็บเป็น error | warning | ignore)
  const LV = [["fail", "Fail — ไม่ผ่าน"], ["warn", "Warning — เตือน แต่ผ่าน"], ["ignore", "Ignore — ไม่ตัดสิน"]];
  const META2UI = { error: "fail", warning: "warn", ignore: "ignore" }, UI2META = { fail: "error", warn: "warning", ignore: "ignore" };
  const levelSelect = (val, attrs) => `<select class="form-control compact rule-select lv-${val}" ${attrs}>${LV.map(([v, t]) => `<option value="${v}" ${v === val ? "selected" : ""}>${t}</option>`).join("")}</select>`;
  const paint = (el) => { el.classList.remove("lv-fail", "lv-warn", "lv-ignore"); el.classList.add(`lv-${el.value}`); };

  let rules = [], meta = { enabled: true, on_pass: "full_qc" }, savedMeta = "[]";
  let focus = {}, savedFocus = "{}";
  const canMeta = () => QC.can("settings.advanced");     // Metadata Rule = Administrator
  const canFocus = () => QC.can("settings.edit");        // ระดับ (rule_*) = ค่ากลาง
  const focusParams = () => ((window.app && app.schema) || { params: [] }).params.filter((p) => p.group === "rules");

  // value <-> text: list ops ใช้ "a, b" / ตัวอื่นเป็นค่าเดี่ยว
  const toText = (r) => Array.isArray(r.value) ? r.value.join(", ") : (r.value ?? "");
  const fromText = (op, s) => {
    s = String(s || "").trim();
    const conv = (x) => (x !== "" && !isNaN(+x) ? +x : x);
    if (["in", "not_in", "between", "approx"].includes(op)) return s ? s.split(",").map((x) => conv(x.trim())).filter((x) => x !== "") : [];
    if (["exists", "not_exists"].includes(op)) return null;
    return conv(s);
  };

  const clean = (r) => { const { _custom, ...rest } = r; return rest; };
  const metaState = () => JSON.stringify({ e: $("rulesEnabled").checked, o: $("rulesOnPass").value, r: rules.map(clean) });
  const dirtyMeta = () => canMeta() && metaState() !== savedMeta;
  const dirtyFocus = () => canFocus() && JSON.stringify(focus) !== savedFocus;
  function markDirty() { $("judgeDirty").classList.toggle("hidden", !(dirtyMeta() || dirtyFocus())); }

  /* ---------------- Tier 1: Metadata Rules */
  function render() {
    const ro = !canMeta();
    $("rulesCountTag").textContent = rules.filter((r) => r.level !== "ignore").length;
    const tb = $("rulesTbody");
    if (!rules.length) {
      tb.innerHTML = `<tr><td colspan="7" class="text-center empty-table-text">ยังไม่มี Rule — ${ro ? "ติดต่อ Administrator เพื่อเพิ่ม" : "กด \"เพิ่ม Rule\" หรือแก้ไฟล์ config/metadata_rules.yaml"}</td></tr>`;
      markDirty();
      return;
    }
    const dis = ro ? "disabled" : "";
    tb.innerHTML = rules.map((r, i) => `<tr data-i="${i}" class="${r.level === "ignore" ? "row-ignored" : ""}">
      <td><input class="form-control compact" data-k="name" value="${QC.esc(r.name)}" ${dis} aria-label="ชื่อ Rule"></td>
      <td>${fieldCell(r, dis)}</td>
      <td><select class="form-control compact" data-k="op" ${dis} aria-label="เงื่อนไข">${Object.entries(OPS).map(([k, v]) => `<option value="${k}" ${r.op === k ? "selected" : ""}>${v}</option>`).join("")}</select></td>
      <td class="value-cell"><input class="form-control compact mono" data-k="value" value="${QC.esc(toText(r))}" ${dis || (["exists", "not_exists"].includes(r.op) ? "disabled" : "")} aria-label="ค่า"
        placeholder="${["in", "not_in"].includes(r.op) ? "a, b, c" : r.op === "between" ? "min, max" : r.op === "approx" ? "ค่า, ±" : ["exists", "not_exists"].includes(r.op) ? "ไม่ต้องใส่ค่า" : ""}">${valueHelp(r, i, dis)}</td>
      <td>${levelSelect(META2UI[r.level] || "fail", `data-k="level" ${dis} aria-label="ระดับ"`)}</td>
      <td><input class="form-control compact" data-k="message" value="${QC.esc(r.message || "")}" ${dis} aria-label="ข้อความ"></td>
      <td>${ro ? "" : `<button class="btn btn-ghost btn-tiny" data-del="${i}" title="ลบ Rule" aria-label="ลบ Rule"><i class="ph-bold ph-trash"></i></button>`}</td>
    </tr>`).join("");
    tb.querySelectorAll("[data-k]").forEach((el) => el.addEventListener("change", () => {
      const r = rules[+el.closest("tr").dataset.i], k = el.dataset.k;
      if (k === "field_sel") {
        const row = +el.closest("tr").dataset.i;
        if (el.value === CUSTOM) { r._custom = true; render(); tb.querySelector(`tr[data-i="${row}"] [data-k="field"]`)?.focus(); return; }
        r.field = el.value; r._custom = false;
        const def = (FIELD_INFO[r.field] || {}).def;   // Field ใหม่ = ค่าเดิมไม่มีความหมาย -> ใช้เงื่อนไขแนะนำ
        if (def) { r.op = def[0]; r.value = Array.isArray(def[1]) ? [...def[1]] : def[1]; }
        render(); return;
      }
      if (k === "value") r.value = fromText(r.op, el.value);
      else if (k === "level") { r.level = UI2META[el.value]; render(); return; }
      else { r[k] = el.value; if (k === "op") { r.value = fromText(r.op, toText(r)); render(); return; } }
      markDirty();
    }));
    tb.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", () => { rules.splice(+b.dataset.del, 1); render(); }));
    tb.querySelectorAll("[data-use]").forEach((b) => b.addEventListener("click", () => { useValue(rules[+b.dataset.use], b.dataset.v); render(); }));
    markDirty();
  }

  /** metadata ของไฟล์ที่เลือกในช่อง "ทดสอบ" -> แสดงค่าจริงใต้แต่ละ Rule */
  async function loadSample() {
    const file = $("rulesTestFile").value;
    if (!file) { sample = null; sampleName = ""; render(); return; }
    try {
      const r = await fetch(`/api/file-info?file=${encodeURIComponent(file)}`);
      const d = r.ok ? await r.json() : null;
      sample = d && !d.error ? d : null;
      sampleName = sample ? file : "";
    } catch (e) { sample = null; }
    render();
  }

  function apply(d) {
    rules = (d.rules || []).map((r) => ({ ...r }));
    $("rulesEnabled").checked = !!d.enabled;
    $("rulesOnPass").value = d.on_pass || "full_qc";
    $("rulesFile").textContent = `config/${d.file || "metadata_rules.yaml"}`;
    const err = $("rulesError");
    err.classList.toggle("hidden", !d.error);
    err.innerHTML = d.error ? `<i class="ph-bold ph-warning"></i> <span>${QC.esc(d.error)} — ทุกไฟล์จะไม่ผ่าน Metadata จนกว่าจะแก้</span>` : "";
    savedMeta = metaState();
    render();
  }

  async function load() {
    try {
      const r = await fetch("/api/metadata-rules");
      if (r.ok) apply(await r.json());
    } catch (e) { /* ignore */ }
  }

  /* ---------------- Tier 2: Focus Value (rule_*) — เกณฑ์ตัวเลขมาจากค่ากลางปัจจุบัน */
  function criteria(key, s) {
    const n = (v, d = 1) => (v === null || v === undefined ? "—" : (+v).toFixed(d));
    const phaseOff = s.phase_check_enabled === false ? " (ปิดการตรวจ Phase)" : "";
    return ({
      black: `Y ≤ ${s.luma_black_threshold} · ≥ ${Math.round((s.min_black_pixel_ratio || 0) * 100)}% pixel · ≥ ${s.min_black_duration} s`,
      loudness: `${n(s.loudness_target_lufs)} ±${n(s.loudness_tolerance_lu)} LUFS`,
      true_peak: `> ${n(s.true_peak_max_dbtp)} dBTP`,
      mono_clip: "Mono sum peak ≥ 0 dBFS",
      silent_track: "ทุก channel ใน Audio Track < -70 LUFS ตลอดรายการ",
      silent_channel: "บาง channel ใน Audio Track < -70 LUFS ตลอดรายการ",
      track_mismatch: [s.expected_audio_tracks ? `Audio Track ≠ ${s.expected_audio_tracks}` : "", s.expected_audio_channels ? `Channel ≠ ${s.expected_audio_channels}` : ""].filter(Boolean).join(" · ") || "Auto (ไม่บังคับ)",
      too_loud: `S > ${n(s.short_term_high_lufs)}${+s.momentary_max_lufs ? ` · M > ${n(s.momentary_max_lufs)}` : ""} LUFS`,
      too_low: `S < ${n(s.short_term_low_lufs)} LUFS · ≥ ${s.loudness_alert_min_duration ?? 1} s`,
      silence: `< ${n(s.silence_threshold_lufs, 0)} LUFS · ≥ ${s.min_silence_duration} s`,
      phase_inverted: `corr ≤ ${n(s.phase_invert_threshold, 2)}${phaseOff}`,
      phase_out: `corr < ${n(s.phase_out_threshold, 2)} · ≥ ${s.phase_min_duration} s${phaseOff}`,
    })[key] || "—";
  }

  /** force = ทิ้งการแก้ไขที่ยังไม่บันทึก (หลังบันทึกสำเร็จ) — ปกติถ้ากำลังแก้อยู่จะไม่ทับ */
  function renderFocus(force = false) {
    const params = focusParams().filter((p) => p.key !== "rule_metadata");   // rule_metadata = นโยบายของ Tier 1
    const cur = (window.app && app.currentSettings) || {};
    const server = {};
    for (const p of focusParams()) server[p.key] = cur[p.key] ?? p.default;
    if (force || !dirtyFocus()) focus = { ...server };
    savedFocus = JSON.stringify(server);
    const pol = $("judgeMetaPolicy");
    pol.value = focus.rule_metadata || "fail"; paint(pol);
    pol.disabled = !canFocus();
    const dis = canFocus() ? "" : "disabled";
    $("focusTbody").innerHTML = params.length ? params.map((p) => {
      const key = p.key.replace(/^rule_/, ""), v = focus[p.key];
      return `<tr class="${v === "ignore" ? "row-ignored" : ""}" data-key="${p.key}">
        <td><b>${QC.esc(p.label)}</b><div class="card-caption">${QC.esc(String(p.help || "").split(" — ")[0])}</div></td>
        <td class="mono">${QC.esc(criteria(key, cur))}</td>
        <td>${levelSelect(v, `data-focus="${p.key}" ${dis} aria-label="ระดับ ${QC.esc(p.label)}"`)}</td></tr>`;
    }).join("") : '<tr><td colspan="3" class="text-center empty-table-text">กำลังโหลด...</td></tr>';
    $("focusTbody").querySelectorAll("[data-focus]").forEach((el) => el.addEventListener("change", () => {
      focus[el.dataset.focus] = el.value; paint(el);
      el.closest("tr").classList.toggle("row-ignored", el.value === "ignore");
      markDirty();
    }));
    const ro = $("judgeRoNote");
    const msg = !canFocus() ? "คุณดูกฎได้อย่างเดียว — ต้องมีสิทธิ์ “ปรับเกณฑ์ QC พื้นฐาน”"
      : !canMeta() ? "Metadata Rule (Tier 1) แก้ได้เฉพาะ Administrator — ระดับของ Tier 2 และนโยบาย Tier 1 ปรับได้" : "";
    ro.textContent = msg; ro.classList.toggle("hidden", !msg);
    $("btnSaveJudge").disabled = !canFocus() && !canMeta();
    markDirty();
  }

  /* ---------------- บันทึกทั้งการ์ด (ส่งเฉพาะส่วนที่เปลี่ยนและมีสิทธิ์) */
  async function save() {
    const tasks = [], done = [];
    if (dirtyFocus()) {
      tasks.push(fetch("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(focus) })
        .then(async (r) => {
          const d = await r.json();
          const rej = Object.entries(d.rejected || {});
          if (!r.ok || rej.length) throw new Error(rej.map(([k, v]) => `${k} (${v})`).join(", ") || d.error || "บันทึกระดับไม่สำเร็จ");
          if (d.settings) { app.currentSettings = d.settings; app.markActivePreset(); }
          done.push("ระดับ Focus Value");
        }));
    }
    if (dirtyMeta()) {
      const body = { enabled: $("rulesEnabled").checked, on_pass: $("rulesOnPass").value, rules: rules.map(clean) };
      tasks.push(fetch("/api/metadata-rules", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
        .then(async (r) => {
          const d = await r.json();
          if (!r.ok) throw new Error(d.error || "บันทึก Metadata Rule ไม่สำเร็จ");
          apply(d);
          done.push(`Metadata ${d.rules.length} Rules`);
        }));
    }
    if (!tasks.length) { app.showToast("ไม่มีอะไรเปลี่ยน", "info"); return; }
    const res = await Promise.allSettled(tasks);
    const errs = res.filter((x) => x.status === "rejected").map((x) => x.reason.message);
    renderFocus(!errs.length);
    if (done.length) app.showToast(`บันทึก ${done.join(" + ")} แล้ว — มีผลกับไฟล์ถัดไป`, "success");
    if (errs.length) app.showToast(errs.join(" · "), "error");
  }

  function resetFocus() {
    for (const p of focusParams()) focus[p.key] = p.default;
    const pol = $("judgeMetaPolicy"); pol.value = focus.rule_metadata; paint(pol);
    $("focusTbody").querySelectorAll("[data-focus]").forEach((el) => {
      el.value = focus[el.dataset.focus]; paint(el);
      el.closest("tr").classList.toggle("row-ignored", el.value === "ignore");
    });
    markDirty();
    app.showToast("คืนระดับเป็นค่าเริ่มต้นแล้ว — กด “บันทึกกฎ” เพื่อใช้งาน", "info");
  }

  async function loadFiles() {
    try {
      const r = await fetch("/api/files");
      const files = r.ok ? (await r.json()).files || [] : [];
      const prev = $("rulesTestFile").value;
      $("rulesTestFile").innerHTML = files.length
        ? files.map((f) => `<option value="${QC.esc(f.ref || f.filename)}">${QC.esc(f.ref || f.filename)}</option>`).join("")
        : '<option value="">— ไม่มีไฟล์ใน Input —</option>';
      if (files.some((f) => (f.ref || f.filename) === prev)) $("rulesTestFile").value = prev;
      loadSample();
    } catch (e) { /* ignore */ }
  }

  async function test() {
    const file = $("rulesTestFile").value;
    if (!file) return;
    const out = $("rulesTestResult");
    out.innerHTML = '<p class="card-caption"><i class="ph-bold ph-spinner ph-spin"></i> กำลังอ่าน metadata...</p>';
    const r = await fetch("/api/metadata-rules/test", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ file }) });
    const d = await r.json();
    if (!r.ok) { out.innerHTML = `<p class="bad-text">${QC.esc(d.error || "ทดสอบไม่สำเร็จ")}</p>`; return; }
    const lvName = (l) => (l === "error" ? "Fail" : "Warning");
    out.innerHTML = `<p><span class="verdict-chip ${d.passed ? (d.warnings ? "warn" : "ok") : "bad"}">${d.passed ? "ผ่าน" : "ไม่ผ่าน"}</span>
      <span class="card-caption">${QC.esc(file)} · ${d.rules_count} rules (ใช้ Rule ที่บันทึกแล้ว) · fail ${d.errors} · warning ${d.warnings}${dirtyMeta() ? " · ⚠ มีการแก้ไขที่ยังไม่บันทึก" : ""}</span></p>
      ${d.violations.length ? `<ul class="mc-list">${d.violations.map((v) => `<li class="mc-row ${v.level}"><span class="verdict-chip ${v.level === "error" ? "bad" : "warn"}">${lvName(v.level)}</span>
        <span class="mc-text"><b>${QC.esc(v.rule)}</b> — ได้ <span class="mono">${QC.esc(v.actual ?? "ไม่มีค่า")}</span> · ต้อง <span class="mono">${QC.esc(v.expected)}</span></span></li>`).join("")}</ul>` : ""}`;
  }

  function init() {
    if (!QC.can("settings.view")) return;
    const metaRO = !canMeta();
    $("rulesEnabled").disabled = metaRO;
    $("rulesOnPass").disabled = metaRO;
    $("rulesEnabled").addEventListener("change", markDirty);
    $("rulesOnPass").addEventListener("change", markDirty);
    $("judgeMetaPolicy").addEventListener("change", (e) => { focus.rule_metadata = e.target.value; paint(e.target); markDirty(); });
    $("btnAddRule").addEventListener("click", () => { rules.push({ name: "", field: "video.resolution", op: "eq", value: "1920x1080", level: "error", message: "" }); render(); });
    $("btnSaveJudge").addEventListener("click", save);
    $("btnResetJudge").addEventListener("click", resetFocus);
    $("btnTestRules").addEventListener("click", test);
    $("rulesTestFile").addEventListener("change", loadSample);
    document.querySelector('.nav-tab[data-tab="settings"]').addEventListener("click", () => {
      if (!dirtyMeta()) load();
      if (QC.can("qc.view")) loadFiles();
    });
    load();
    renderFocus();
    if (QC.can("qc.view")) loadFiles();
  }
  return { init, load, renderFocus };
})();

document.addEventListener("DOMContentLoaded", async () => {
  await window.QC.ready;
  // app ถูกสร้างใน DOMContentLoaded อีกตัว — รอให้พร้อมก่อน
  const wait = () => (window.app ? Promise.resolve() : new Promise((r) => setTimeout(() => r(wait()), 30)));
  await wait();
  ModeUI.init();
  RulesUI.init();
});
