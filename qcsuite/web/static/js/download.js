/* หน้าดาวน์โหลด QC Suite Standalone (สาธารณะ — ไม่ต้อง login) */
(async () => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const mb = (n) => `${(n / 1048576).toFixed(1)} MB`;
  const day = (t) => new Date(t * 1000).toLocaleDateString("th-TH", { dateStyle: "medium" });
  const icon = (os) => (os === "macOS" ? "ph-apple-logo" : "ph-windows-logo");

  // ระบบของผู้เข้าชม (Chromium บอก architecture ได้ · Safari / Firefox บน Mac = ไม่รู้ จึงแนะนำ Apple Silicon และแสดง Intel ด้วย)
  const ua = navigator.userAgent;
  const os = /Windows/i.test(ua) ? "Windows" : /Mac OS X|Macintosh/i.test(ua) ? "macOS" : null;
  let arch = null;
  try {
    const h = await navigator.userAgentData?.getHighEntropyValues(["architecture"]);
    if (h?.architecture) arch = h.architecture === "arm" ? "arm64" : "x64";
  } catch { /* ignore */ }

  let d;
  try {
    const r = await fetch("/api/public/downloads");
    d = await r.json();
  } catch (e) {
    $("dlHero").innerHTML = `<div class="empty-list-state"><i class="ph ph-warning"></i><span>โหลดรายการไม่ได้: ${esc(e.message)}</span></div>`;
    return;
  }
  if (d.share_path) $("dlShare").innerHTML = `<i class="ph-bold ph-folder-simple-share"></i> หรือเปิดจาก Share: <code>${esc(d.share_path)}</code>
    <button class="btn btn-ghost btn-tiny" id="btnCopyShare"><i class="ph-bold ph-copy"></i></button>`;
  $("btnCopyShare")?.addEventListener("click", () => navigator.clipboard?.writeText(d.share_path));

  const latest = Object.values(d.latest || {});
  const mine = os ? latest.filter((e) => e.os === os).sort((a, b) => ((b.arch === (arch || "arm64")) - (a.arch === (arch || "arm64")))) : [];
  const btn = (e, primary) => `<a class="btn ${primary ? "btn-primary" : "btn-ghost"} dl-btn" href="${esc(e.url)}" download>
      <i class="ph-bold ${icon(e.os)}"></i><span><b>${esc(e.os_label)} · ${esc(e.arch_label)}</b><small>v${esc(e.version)} · ${mb(e.size)}</small></span></a>`;
  if (!latest.length) {
    $("dlHero").innerHTML = `<div class="empty-list-state"><i class="ph ph-package"></i><span>${d.available ? "ยังไม่มีตัวติดตั้งในโฟลเดอร์ดาวน์โหลด" : "ยังไม่ได้ตั้งโฟลเดอร์ดาวน์โหลด หรือ Server เข้าถึง Share ไม่ได้"} — ติดต่อผู้ดูแลระบบ</span></div>`;
  } else {
    const others = latest.filter((e) => !mine.includes(e));
    $("dlHero").innerHTML = `
      <div class="dl-hero-text"><h2>${mine.length ? `ดาวน์โหลดสำหรับ ${esc(os)}` : "เลือกระบบของคุณ"}</h2>
        <p class="dim">${os === "macOS" && !arch ? "Mac ที่ใช้ชิป M1 ขึ้นไปเลือก Apple Silicon · Mac รุ่นเก่า (ก่อนปลายปี 2020) เลือก Intel — ดูได้ที่ เมนู Apple → About This Mac" : "เวอร์ชันล่าสุด"}</p></div>
      <div class="dl-btns">${mine.map((e, i) => btn(e, i === 0)).join("")}${(mine.length ? [] : others).map((e) => btn(e, false)).join("")}</div>
      ${mine.length && others.length ? `<p class="dim small">ระบบอื่น: ${others.map((e) => `<a href="${esc(e.url)}" download>${esc(e.os_label)} ${esc(e.arch_label)}</a>`).join(" · ")}</p>` : ""}`;
  }
  // ทุกเวอร์ชัน (Snapshot/<เวอร์ชัน>/) ใหม่ก่อน — หัวแถวของแต่ละเวอร์ชันบอกวันที่และสิ่งที่เปลี่ยน
  const vkey = (v) => v.split(".").map(Number);
  const cmpV = (a, b) => { const x = vkey(a), y = vkey(b); for (let i = 0; i < Math.max(x.length, y.length); i++) { const k = (y[i] || 0) - (x[i] || 0); if (k) return k; } return 0; };
  const versions = [...new Set(d.items.map((e) => e.version))].sort(cmpV);
  const row = (e) => `<tr>
      <td><i class="ph-bold ${icon(e.os)}"></i> ${esc(e.os_label)} · ${esc(e.arch_label)}</td><td class="mono">${esc(e.version)}</td>
      <td class="mono">${mb(e.size)}</td><td>${day(e.modified)}</td>
      <td class="mono dl-sha" title="${esc(e.sha256)}">${esc(e.sha256.slice(0, 16))}… <button class="btn btn-ghost btn-tiny" data-sha="${esc(e.sha256)}" aria-label="คัดลอก SHA-256"><i class="ph-bold ph-copy"></i></button></td>
      <td><a class="btn btn-ghost btn-tiny" href="${esc(e.url)}" download><i class="ph-bold ph-download-simple"></i> ดาวน์โหลด</a></td></tr>`;
  $("dlCount").textContent = versions.length ? `${versions.length} เวอร์ชัน` : "";
  $("dlAll").innerHTML = versions.length ? versions.map((v, i) => {
    const its = d.items.filter((e) => e.version === v);
    const notes = its.find((e) => e.notes)?.notes;
    const when = Math.max(...its.map((e) => e.modified));
    return `<tr class="dl-ver"><td colspan="6"><b class="mono">v${esc(v)}</b>${i === 0 ? ' <span class="dl-latest">ล่าสุด</span>' : ""}
        <span class="dim small">· ${day(when)}</span>${notes ? `<div class="dl-notes">${esc(notes)}</div>` : ""}</td></tr>` + its.map(row).join("");
  }).join("") : '<tr><td colspan="6" class="text-center empty-table-text">ยังไม่มีไฟล์</td></tr>';
  $("dlAll").addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-sha]");
    if (b) { navigator.clipboard?.writeText(b.dataset.sha); b.innerHTML = '<i class="ph-bold ph-check"></i>'; }
  });
})();
