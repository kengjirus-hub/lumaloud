/* ============================================================================
   UPLOAD — เลือกไฟล์จากเครื่อง / ลากมาวาง -> อัปโหลดเข้า Input ของเซิร์ฟเวอร์
   - ตรวจก่อนส่ง (/api/files/upload/check): นามสกุล ขนาด พื้นที่ดิสก์ ชื่อซ้ำ
   - อัปโหลดทีละไฟล์ (XHR เพื่อดูความคืบหน้า) ยกเลิก / ลองใหม่ได้ · ปิดหน้าต่างเลือกไฟล์ระหว่างอัปโหลดได้
   - เสร็จแล้ว: ติ๊กเลือกไฟล์ให้ในรายการ หรือส่งตรวจทันที (ถ้าเปิด "ตรวจทันทีเมื่ออัปโหลดเสร็จ")
   ============================================================================ */
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => window.QC.esc(s);
  const toast = (m, k) => window.app && app.showToast(esc(m), k);   // showToast ใช้ innerHTML -> escape ชื่อไฟล์
  const EXTS = [".mxf", ".mp4", ".mov", ".mkv", ".avi", ".ts"];
  let limits = { max_bytes: 50 * 1024 ** 3, extensions: EXTS };
  const items = [];          // {id, file, name, size, status, loaded, mode, xhr, error, speed, result}
  let seq = 0, active = null;
  const ACTIVE = ["checking", "queued", "uploading"];

  const fmtBytes = (b) => {
    if (b >= 1024 ** 3) return `${(b / 1024 ** 3).toFixed(2)} GB`;
    if (b >= 1024 ** 2) return `${(b / 1024 ** 2).toFixed(1)} MB`;
    return `${Math.max(1, Math.round(b / 1024))} KB`;
  };
  const fmtEta = (s) => (!isFinite(s) || s <= 0 ? "" : s >= 3600 ? `${Math.floor(s / 3600)} ชม. ${Math.round((s % 3600) / 60)} นาที`
    : s >= 60 ? `${Math.floor(s / 60)} นาที ${Math.round(s % 60)} วินาที` : `${Math.ceil(s)} วินาที`);
  const extOf = (n) => (n.lastIndexOf(".") > 0 ? n.slice(n.lastIndexOf(".")).toLowerCase() : "");
  const busyCount = () => items.filter((x) => ACTIVE.includes(x.status)).length;

  // ---------------------------------------------------------------- add files
  async function add(fileList) {
    if (!(window.QC && QC.can("qc.run"))) return;
    const files = [...fileList];
    if (!files.length) return;
    openPicker();
    const fresh = [];
    for (const f of files) {
      const it = { id: ++seq, file: f, name: f.name.normalize("NFC"), size: f.size, status: "checking", loaded: 0, mode: "error" };
      items.push(it);
      if (items.some((x) => x !== it && x.name === it.name && ACTIVE.includes(x.status))) fail(it, "ไฟล์นี้อยู่ในรายการอัปโหลดแล้ว");
      else if (!(limits.extensions || EXTS).includes(extOf(it.name))) fail(it, `รองรับเฉพาะไฟล์ ${EXTS.map((e) => e.slice(1).toUpperCase()).join(", ")}`);
      else if (!f.size) fail(it, "ไฟล์ว่าง");
      else if (f.size > limits.max_bytes) fail(it, `ไฟล์ใหญ่เกินกำหนด (สูงสุด ${fmtBytes(limits.max_bytes)})`);
      else fresh.push(it);
    }
    render();
    if (!fresh.length) return;
    let chk;
    try {
      const r = await fetch("/api/files/upload/check", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ files: fresh.map((x) => ({ name: x.name, size: x.size })) }) });
      chk = await r.json();
      if (!r.ok) throw new Error(chk.error || `HTTP ${r.status}`);
    } catch (e) { fresh.forEach((x) => fail(x, e.message || "เชื่อมต่อเซิร์ฟเวอร์ไม่ได้")); render(); return; }
    limits.max_bytes = chk.max_bytes;
    if (!chk.fits) {
      fresh.forEach((x) => fail(x, `พื้นที่ดิสก์ของเซิร์ฟเวอร์ไม่พอ (ว่าง ${fmtBytes(chk.free_bytes)} · ต้องใช้ ${fmtBytes(chk.total_bytes)})`));
      render(); return;
    }
    const dup = [];
    fresh.forEach((x, i) => {
      const c = chk.files[i] || {};
      if (!c.ok) return fail(x, c.error || "อัปโหลดไม่ได้");
      x.name = c.name;
      if (c.busy) return fail(x, "ไฟล์ชื่อนี้กำลังตรวจหรือรอคิวอยู่ — รอให้เสร็จก่อน");
      if (c.exists) dup.push(x); else x.status = "queued";
    });
    if (dup.length) {
      const how = await askConflict(dup);
      dup.forEach((x) => { if (how === "skip") { x.status = "cancelled"; x.error = "ข้าม (ชื่อซ้ำ)"; } else { x.mode = how; x.status = "queued"; } });
    }
    render();
    pump();
  }

  function fail(it, msg) { it.status = "error"; it.error = msg; }

  function askConflict(list) {
    return new Promise((resolve) => {
      const m = $("conflictModal");
      $("conflictList").innerHTML = list.slice(0, 8).map((x) => `<li><span class="fname">${esc(x.name)}</span> <span class="muted">${fmtBytes(x.size)}</span></li>`).join("")
        + (list.length > 8 ? `<li class="muted">+ อีก ${list.length - 8} รายการ</li>` : "");
      const done = (v) => { m.classList.add("hidden"); document.removeEventListener("keydown", onKey, true); resolve(v); };
      const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); done("skip"); } };
      $("conflictSkip").onclick = () => done("skip");
      $("conflictRename").onclick = () => done("rename");
      $("conflictReplace").onclick = () => done("replace");
      document.addEventListener("keydown", onKey, true);
      m.classList.remove("hidden");
      $("conflictRename").focus();
    });
  }

  // ---------------------------------------------------------------- upload (ทีละไฟล์)
  function pump() {
    if (active) return;
    const it = items.find((x) => x.status === "queued");
    if (!it) { render(); return; }
    active = it;
    it.status = "uploading"; it.loaded = 0; it.error = null; it.speed = 0;
    const xhr = new XMLHttpRequest();
    it.xhr = xhr;
    let lastT = performance.now(), lastB = 0;
    xhr.open("POST", `/api/files/upload?name=${encodeURIComponent(it.name)}&on_conflict=${it.mode}`);
    xhr.setRequestHeader("X-Requested-With", "QCSuite");          // CSRF (fetch wrapper ไม่ครอบคลุม XHR)
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.upload.onprogress = (e) => {
      it.loaded = e.loaded;
      const t = performance.now();
      if (t - lastT > 400) {
        const inst = ((e.loaded - lastB) * 1000) / (t - lastT);
        it.speed = it.speed ? it.speed * 0.7 + inst * 0.3 : inst;
        lastT = t; lastB = e.loaded;
      }
      paintRow(it); paintBadge();
    };
    const finish = () => { it.xhr = null; active = null; render(); pump(); };
    xhr.onload = () => {
      let d = {};
      try { d = JSON.parse(xhr.responseText); } catch { /* not json */ }
      if (xhr.status === 401) { location.replace("/login.html"); return; }
      if (xhr.status === 201) {
        it.status = "done"; it.loaded = it.size; it.result = d.file;
        onUploaded(it);
      } else fail(it, d.error || `อัปโหลดไม่สำเร็จ (HTTP ${xhr.status})`);
      finish();
    };
    xhr.onerror = () => { fail(it, "การเชื่อมต่อขาด — กดลองใหม่ได้"); finish(); };
    xhr.onabort = () => { it.status = "cancelled"; it.error = "ยกเลิกแล้ว"; finish(); };
    xhr.send(it.file);
    render();
  }

  async function onUploaded(it) {
    const name = it.result.filename;
    toast(it.result.renamed_from ? `อัปโหลด ${name} แล้ว (ตั้งชื่อใหม่จาก ${it.result.renamed_from})`
      : it.result.replaced ? `อัปโหลด ${name} แล้ว (แทนที่ไฟล์เดิม)` : `อัปโหลด ${name} แล้ว`, "success");
    const a = window.app;
    if (!a) return;
    if (QC.node && QC.node.qc_enabled === false) {
      // Web App: ไม่ตรวจเอง — ไฟล์อยู่ใน Input (Online Folder) แล้ว Desktop App จะตรวจอัตโนมัติ
      toast(`${name}: Desktop App จะตรวจให้อัตโนมัติ (เช็คทุก 1 นาที)`, "info");
    } else if ($("chkUploadAutoStart").checked) {
      try {
        const settings = QC.can("settings.edit") ? a.getFormSettings() : undefined;
        const r = await fetch("/api/qc/start", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ filenames: [name], settings, scope: a.scopeForStart() }) });
        const d = await r.json();
        if (!r.ok) throw new Error(d.error || `HTTP ${r.status}`);
        it.queuedJob = true;
        toast(`เข้าคิว ${d.jobs.length} ไฟล์`, "success");
        a.pollJobs();
      } catch (e) { toast(`${name}: ${e.message}`, "error"); }
    } else {
      a.selected.add(name);       // ติ๊กให้เลย -> กด "เริ่มตรวจ" ได้ทันที
    }
    await a.fetchFiles();
    render();
  }

  // ---------------------------------------------------------------- render
  const STATUS = {
    checking: ["ph-spinner ph-spin", "กำลังตรวจสอบ"], queued: ["ph-hourglass", "รออัปโหลด"], uploading: ["ph-cloud-arrow-up", "กำลังอัปโหลด"],
    done: ["ph-check-circle", "อัปโหลดแล้ว"], error: ["ph-warning-circle", "ผิดพลาด"], cancelled: ["ph-minus-circle", "ยกเลิก"],
  };

  function rowHtml(it) {
    const [ico, label] = STATUS[it.status];
    const pct = it.size ? Math.min(100, Math.round((it.loaded / it.size) * 100)) : 0;
    const act = ACTIVE.includes(it.status)
      ? `<button class="btn btn-ghost btn-tiny up-cancel" type="button" aria-label="ยกเลิกการอัปโหลด" data-tip="ยกเลิก"><i class="ph-bold ph-x"></i></button>`
      : it.status === "error" || it.status === "cancelled"
        ? (it.file && it.error !== "ข้าม (ชื่อซ้ำ)" ? `<button class="btn btn-ghost btn-tiny up-retry" type="button" aria-label="ลองใหม่" data-tip="ลองใหม่"><i class="ph-bold ph-arrow-clockwise"></i></button>` : "")
          + `<button class="btn btn-ghost btn-tiny up-remove" type="button" aria-label="นำออกจากรายการ" data-tip="นำออกจากรายการ"><i class="ph-bold ph-trash"></i></button>`
        : "";
    const name = it.result ? it.result.filename : it.name;
    return `<div class="up-row ${it.status}" data-id="${it.id}">
      <i class="ph-bold ${ico} up-ico" aria-hidden="true"></i>
      <div class="up-main">
        <div class="up-line"><span class="fname" title="${esc(name)}">${esc(name)}</span><span class="up-size">${fmtBytes(it.size)}</span></div>
        <div class="up-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}" aria-label="${esc(name)}"><i style="width:${it.status === "done" ? 100 : pct}%"></i></div>
        <div class="up-meta"><span class="up-st">${label}</span>${it.status === "uploading" ? `<span class="up-pct">${pct}%</span><span class="up-speed"></span>` : ""}
          ${it.error ? `<span class="up-err">${esc(it.error)}</span>` : ""}
          ${it.status === "done" ? `<span class="muted">${it.queuedJob ? "ส่งเข้าคิวตรวจแล้ว" : "เลือกไว้ในรายการด้านล่างแล้ว"}</span>` : ""}</div>
      </div>${act}</div>`;
  }

  function paintRow(it) {
    const row = document.querySelector(`#uploadList .up-row[data-id="${it.id}"]`);
    if (!row) return;
    const pct = it.size ? Math.min(100, Math.round((it.loaded / it.size) * 100)) : 0;
    row.querySelector(".up-bar i").style.width = `${pct}%`;
    row.querySelector(".up-bar").setAttribute("aria-valuenow", pct);
    const p = row.querySelector(".up-pct"), s = row.querySelector(".up-speed");
    if (p) p.textContent = `${pct}%`;
    if (s && it.speed) {
      const eta = fmtEta((it.size - it.loaded) / it.speed);
      s.textContent = `${fmtBytes(it.speed)}/s${eta ? ` · เหลือ ${eta}` : ""}`;
    }
  }

  function paintBadge() {
    const b = $("uploadBadge");
    const act = items.filter((x) => ACTIVE.includes(x.status));
    b.classList.toggle("hidden", !act.length);
    if (!act.length) return;
    const tot = act.reduce((s, x) => s + x.size, 0), done = act.reduce((s, x) => s + x.loaded, 0);
    const pct = tot ? Math.round((done / tot) * 100) : 0;
    $("uploadBadgeText").textContent = `อัปโหลด ${act.length} ไฟล์ · ${pct}%`;
    $("uploadBadgeBar").style.width = `${pct}%`;
  }

  function render() {
    const list = $("uploadList");
    list.classList.toggle("hidden", !items.length);
    list.innerHTML = items.map(rowHtml).join("");
    list.querySelectorAll(".up-row").forEach((row) => {
      const it = items.find((x) => x.id === +row.dataset.id);
      row.querySelector(".up-cancel")?.addEventListener("click", () => cancel(it));
      row.querySelector(".up-retry")?.addEventListener("click", () => retry(it));
      row.querySelector(".up-remove")?.addEventListener("click", () => { items.splice(items.indexOf(it), 1); render(); });
      paintRow(it);
    });
    $("btnUploadClear").classList.toggle("hidden", !items.some((x) => !ACTIVE.includes(x.status)));
    paintBadge();
  }

  function cancel(it) {
    if (it.status === "uploading" && it.xhr) it.xhr.abort();
    else { it.status = "cancelled"; it.error = "ยกเลิกแล้ว"; render(); }
  }

  async function retry(it) {
    items.splice(items.indexOf(it), 1);
    render();
    await add([it.file]);
  }

  // ---------------------------------------------------------------- picker / drag & drop
  function openPicker() {
    if (window.app && $("pickerModal").classList.contains("hidden")) app.openPicker();
  }

  const hasFiles = (e) => !!e.dataTransfer && [...(e.dataTransfer.types || [])].includes("Files");
  const canDropHere = () => QC.can("qc.run") &&
    ($("tab-monitoring").classList.contains("active") || !$("pickerModal").classList.contains("hidden"));

  /** ไฟล์จาก drop — ข้ามโฟลเดอร์ (อัปโหลดได้เฉพาะไฟล์) */
  function droppedFiles(dt) {
    const out = [];
    let dirs = 0;
    const its = [...(dt.items || [])];
    if (its.length && its[0].webkitGetAsEntry) {
      its.forEach((i) => {
        const en = i.kind === "file" ? i.webkitGetAsEntry() : null;
        if (en && en.isDirectory) { dirs++; return; }
        const f = i.getAsFile();
        if (f) out.push(f);
      });
    } else out.push(...dt.files);
    if (dirs) toast(`ข้าม ${dirs} โฟลเดอร์ — อัปโหลดได้เฉพาะไฟล์`, "info");
    return out;
  }

  function initDnD() {
    const ov = $("dropOverlay"), zone = $("uploadZone");
    let depth = 0;
    const show = (on) => { ov.classList.toggle("hidden", !on); zone.classList.toggle("drag", on); };
    document.addEventListener("dragenter", (e) => {
      if (!hasFiles(e) || !canDropHere()) return;
      e.preventDefault(); depth++; show(true);
    });
    document.addEventListener("dragover", (e) => {
      if (!hasFiles(e)) return;
      e.preventDefault();                       // กันเบราว์เซอร์เปิดไฟล์แทนหน้าเว็บ
      e.dataTransfer.dropEffect = canDropHere() ? "copy" : "none";
    });
    document.addEventListener("dragleave", (e) => {
      if (!hasFiles(e) || !canDropHere()) return;
      depth = Math.max(0, depth - 1);
      if (!depth) show(false);
    });
    document.addEventListener("drop", (e) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      depth = 0; show(false);
      if (canDropHere()) add(droppedFiles(e.dataTransfer));
    });
  }

  function init() {
    if (!QC.can("qc.run")) return;
    const input = $("uploadInput"), zone = $("uploadZone");
    zone.addEventListener("click", () => input.click());
    zone.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } });
    input.addEventListener("change", () => { add(input.files); input.value = ""; });
    $("btnUploadClear").addEventListener("click", () => {
      for (let i = items.length - 1; i >= 0; i--) if (!ACTIVE.includes(items[i].status)) items.splice(i, 1);
      render();
    });
    $("uploadBadge").addEventListener("click", openPicker);
    document.addEventListener("qc:upload-limits", (e) => {
      limits = { ...limits, ...e.detail };
      $("uploadHint").textContent = `อัปโหลดเข้าโฟลเดอร์ Input ของเซิร์ฟเวอร์ · ${(limits.extensions || EXTS).map((x) => x.slice(1).toUpperCase()).join(", ")} · สูงสุด ${fmtBytes(limits.max_bytes)} ต่อไฟล์`;
    });
    window.addEventListener("beforeunload", (e) => { if (busyCount()) { e.preventDefault(); e.returnValue = ""; } });
    initDnD();
  }

  window.addEventListener("DOMContentLoaded", async () => { await window.QC.ready; init(); });
  window.QCUpload = { add, items };
})();
