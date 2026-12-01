/* ============================================================================
   i18n.js — ภาษา (ไทย / English) + ธีม  ·  โหลดใน <head> ก่อน CSS ทุกหน้า

   แปลภาษา: แปลข้อความบนหน้าจอจาก QC_I18N_EN (js/i18n-en.js) ทั้งที่อยู่ใน HTML และที่ JS / Server
   สร้างภายหลัง (MutationObserver) — โค้ดหน้าจออื่นไม่ต้องแก้ ข้อความที่ไม่อยู่ในพจนานุกรมจะแสดงภาษาไทยตามเดิม
     - ข้อความทั้งก้อนตรง QC_I18N_EN_EXACT  -> ใช้คำแปลนั้น
     - ตรง regex ใน QC_I18N_EN_RULES       -> แทนตามกฎ
     - ไม่ตรง -> แทนทีละวลีใน QC_I18N_EN (วลียาวก่อน) แล้วเติมช่องว่างระหว่างคำ
     - ชื่อไฟล์ (*.mxf, *.json …) และ element ที่มี data-no-i18n / translate="no" ไม่ถูกแปล
   ธีม: <html data-theme="dark|neon|amber|light"> — สีทั้งหมดมาจากตัวแปรใน css/themes.css

   เก็บค่าในเครื่อง (localStorage) และในบัญชี (ค่าส่วนตัว ui_lang / ui_theme) — ค่าในบัญชีชนะเมื่อ login
   ============================================================================ */
(() => {
  const THEMES = ["dark", "neon", "amber", "light"];
  const LANGS = ["th", "en"];
  const TH = /[\u0E00-\u0E7F]/;
  const ATTRS = ["title", "placeholder", "aria-label", "data-tip", "alt"];
  const SKIP = "script,style,textarea,code,pre,[data-no-i18n],[translate='no'],.job-name,.fname,.history-name," +
    "#fullTerminal,.u-name,#menuName,#menuEmail,#decisionFile,#activeFileName,.report-item-main h5,.queue-item span";
  const FILE_RE = /[^\s"'<>:()]+\.(?:mxf|mp4|mov|mkv|avi|ts|mxf\.xmp|xmp|json|log|yaml|yml|db)\b/gi;
  const store = {
    get: (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set: (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* private mode */ } },
  };
  const root = document.documentElement;
  let lang = LANGS.includes(store.get("qc_lang")) ? store.get("qc_lang") : "th";
  let theme = THEMES.includes(store.get("qc_theme")) ? store.get("qc_theme") : "dark";

  // ---- ใช้ธีม/ภาษาทันที (ก่อนวาดหน้า กันหน้าจอกระพริบ)
  root.dataset.theme = theme;
  root.lang = lang;
  if (lang === "en") {
    root.classList.add("i18n-pending");
    const st = document.createElement("style");
    st.textContent = "html.i18n-pending body{visibility:hidden}";
    document.head.appendChild(st);
    setTimeout(() => root.classList.remove("i18n-pending"), 2500);   // กันค้าง ถ้ามีอะไรผิดพลาด
  }

  // ---- พจนานุกรม
  let phraseRe = null, phraseMap = null, exact = null, rules = [];
  const escRe = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  function compile() {
    if (phraseRe) return;
    const pairs = (window.QC_I18N_EN || []).filter((p) => p && p[0] && TH.test(p[0]));
    pairs.sort((a, b) => b[0].length - a[0].length);
    phraseMap = new Map(pairs.map(([k, v]) => [k, v]));
    phraseRe = pairs.length ? new RegExp(pairs.map((p) => escRe(p[0])).join("|"), "g") : /(?!)/g;
    exact = new Map([...Object.entries(window.QC_I18N_EN_EXACT || {}), ...pairs.filter((p) => p[0].length > 0)]);
    rules = (window.QC_I18N_EN_RULES || []).map(([re, out]) => [new RegExp(re), out]);
  }
  const cache = new Map();
  const WORD = /[A-Za-z0-9)\]%°×]/;

  function replacePhrases(s) {
    return s.replace(phraseRe, (m, off, str) => {
      let out = phraseMap.get(m);
      const prev = str[off - 1] || "", next = str[off + m.length] || "";
      if (prev && (WORD.test(prev) || TH.test(prev))) out = " " + out;
      if (next && (TH.test(next) || /[A-Za-z0-9(\[]/.test(next))) out += " ";
      return out;
    });
  }

  /** แปลข้อความ 1 ก้อน (ภาษาปัจจุบัน) — ไม่ใช่ภาษาอังกฤษ / ไม่มีภาษาไทย = คืนค่าเดิม */
  function t(s) {
    if (lang !== "en" || typeof s !== "string" || !TH.test(s)) return s;
    if (cache.has(s)) return cache.get(s);
    if (/\n/.test(s.trim())) {   // หลายบรรทัด (tooltip) -> แปลทีละบรรทัด คงการขึ้นบรรทัดใหม่
      const out = s.split("\n").map((l) => t(l)).join("\n");
      cache.set(s, out);
      return out;
    }
    compile();
    const lead = s.match(/^\s*/)[0], tail = s.match(/\s*$/)[0];
    let core = s.trim().replace(/\s+/g, " ");
    let out = exact.get(core);
    if (out === undefined) {
      for (const [re, rep] of rules) if (re.test(core)) { core = core.replace(re, rep); break; }
      const keep = [];
      core = core.replace(FILE_RE, (m) => `\u0001${keep.push(m) - 1}\u0002`);
      out = replacePhrases(core).replace(/\u0001(\d+)\u0002/g, (_, i) => keep[+i]);
      out = out.replace(/ {2,}/g, " ").replace(/ ([,.:;!?)\]])/g, "$1").replace(/([(\[]) /g, "$1").trim();
    }
    out = lead + out + tail;
    if (cache.size > 5000) cache.clear();
    cache.set(s, out);
    return out;
  }

  // ---- DOM
  const origText = new WeakMap(), outText = new WeakMap();   // text node -> ภาษาไทยต้นฉบับ / ผลที่เราเขียน
  const origAttr = new WeakMap(), outAttr = new WeakMap();   // element -> {attr: value}
  const skipped = (el) => !!(el && el.closest && el.closest(SKIP));

  function doText(n) {
    const v = n.nodeValue;
    if (!v || outText.get(n) === v) return;
    if (!TH.test(v)) { origText.delete(n); return; }
    if (skipped(n.parentElement)) return;
    origText.set(n, v);
    const tr = t(v);
    if (tr !== v) { outText.set(n, tr); n.nodeValue = tr; }
  }
  function doAttr(el, a) {
    const v = el.getAttribute(a);
    if (v === null) return;
    const out = outAttr.get(el) || {};
    if (out[a] === v || !TH.test(v) || skipped(el)) return;
    const orig = origAttr.get(el) || {};
    orig[a] = v; origAttr.set(el, orig);
    const tr = t(v);
    if (tr !== v) { out[a] = tr; outAttr.set(el, out); el.setAttribute(a, tr); }
  }
  function walk(node) {
    if (lang !== "en" || !node) return;
    if (node.nodeType === 3) { doText(node); return; }
    if (node.nodeType !== 1 && node.nodeType !== 9 && node.nodeType !== 11) return;
    if (node.nodeType === 1) {
      if (skipped(node)) return;
      for (const a of ATTRS) if (node.hasAttribute(a)) doAttr(node, a);
    }
    const tw = document.createTreeWalker(node, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT, {
      acceptNode: (n) => (n.nodeType === 1 && n.matches(SKIP) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT),
    });
    let n = tw.nextNode();
    while (n) {
      if (n.nodeType === 3) doText(n);
      else for (const a of ATTRS) if (n.hasAttribute(a)) doAttr(n, a);
      n = tw.nextNode();
    }
  }
  function restore() {   // กลับเป็นภาษาไทยโดยไม่โหลดหน้าใหม่
    const tw = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
    let n = tw.currentNode;
    while (n) {
      if (n.nodeType === 3) {
        const o = origText.get(n);
        if (o !== undefined && outText.get(n) === n.nodeValue) n.nodeValue = o;
        outText.delete(n);
      } else {
        const o = origAttr.get(n), out = outAttr.get(n);
        if (o) for (const [a, v] of Object.entries(o)) if (out && out[a] === n.getAttribute(a)) n.setAttribute(a, v);
        outAttr.delete(n);
      }
      n = tw.nextNode();
    }
    if (titleTh) document.title = titleTh;
  }
  let titleTh = null;
  function translateTitle() {
    if (titleTh === null) titleTh = document.title;
    document.title = lang === "en" ? t(titleTh) : titleTh;
  }

  const mo = new MutationObserver((recs) => {
    if (lang !== "en") return;
    for (const r of recs) {
      if (r.type === "characterData") doText(r.target);
      else if (r.type === "attributes") doAttr(r.target, r.attributeName);
      else r.addedNodes.forEach(walk);
    }
  });
  function observe() {
    mo.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS });
  }

  /** ข้อความต้นฉบับ (ภาษาไทย) ของ element — ใช้เมื่อโค้ดต้องคัดลอกข้อความที่แปลไปแล้ว */
  function source(el) {
    let s = "";
    const tw = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let n = tw.nextNode(); n; n = tw.nextNode()) s += origText.get(n) ?? n.nodeValue;
    return s;
  }

  // ---- ควบคุม + บันทึก
  function saveToAccount(key, value) {
    if (!(window.QC && QC.user)) return;
    fetch("/api/me/prefs", { method: "POST", headers: { "Content-Type": "application/json", "X-Requested-With": "QCSuite" },
      body: JSON.stringify({ [key]: value }) })
      .then(() => { if (window.app && app.fetchPrefs) app.fetchPrefs(); })
      .catch(() => { /* offline: ค่าในเครื่องยังใช้ได้ */ });
  }
  function syncControls() {
    const lb = document.getElementById("langLabel");
    if (lb) lb.textContent = lang === "en" ? "EN" : "TH";
    document.querySelectorAll("[data-theme-opt]").forEach((b) => {
      const on = b.dataset.themeOpt === theme;
      b.classList.toggle("active", on);
      b.setAttribute("aria-checked", String(on));
    });
  }
  function setLang(l, { save = true } = {}) {
    if (!LANGS.includes(l) || l === lang) { syncControls(); return; }
    lang = l;
    root.lang = l;
    store.set("qc_lang", l);
    cache.clear();
    if (l === "en") { walk(document.body); translateTitle(); } else { restore(); }
    syncControls();
    document.dispatchEvent(new CustomEvent("qc:lang", { detail: l }));
    if (save) saveToAccount("ui_lang", l);
  }
  function setTheme(th, { save = true } = {}) {
    if (!THEMES.includes(th)) return;
    const changed = th !== theme;
    theme = th;
    root.dataset.theme = th;
    store.set("qc_theme", th);
    syncControls();
    if (changed) document.dispatchEvent(new CustomEvent("qc:theme", { detail: th }));
    if (save && changed) saveToAccount("ui_theme", th);
  }
  /** ค่าที่บันทึกในบัญชี (Settings → ค่าส่วนตัว) — ชนะค่าในเครื่อง */
  function fromPrefs(overrides) {
    if (overrides && overrides.ui_theme) setTheme(overrides.ui_theme, { save: false });
    if (overrides && overrides.ui_lang) setLang(overrides.ui_lang, { save: false });
  }

  function bindControls() {
    const bl = document.getElementById("btnLang");
    if (bl) bl.addEventListener("click", () => setLang(lang === "en" ? "th" : "en"));
    const bt = document.getElementById("btnTheme"), pop = document.getElementById("themePopover");
    if (bt && pop) {
      const close = () => { pop.classList.add("hidden"); bt.setAttribute("aria-expanded", "false"); };
      bt.addEventListener("click", (e) => {
        e.stopPropagation();
        const open = pop.classList.contains("hidden");
        document.querySelectorAll(".popover").forEach((p) => p !== pop && p.classList.add("hidden"));
        pop.classList.toggle("hidden", !open);
        bt.setAttribute("aria-expanded", String(open));
        if (open) (pop.querySelector(".theme-opt.active") || pop.querySelector(".theme-opt"))?.focus();
      });
      pop.addEventListener("click", (e) => e.stopPropagation());
      document.addEventListener("click", close);
      document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !pop.classList.contains("hidden")) { close(); bt.focus(); } });
      pop.querySelectorAll("[data-theme-opt]").forEach((b) => b.addEventListener("click", () => { setTheme(b.dataset.themeOpt); close(); }));
    }
    syncControls();
  }

  window.QCi18n = {
    t, setLang, setTheme, fromPrefs, source, walk,
    lang: () => lang, theme: () => theme, themes: THEMES,
    locale: () => (lang === "en" ? "en-GB" : "th-TH"),
  };

  document.addEventListener("DOMContentLoaded", () => {
    bindControls();
    if (lang === "en") { walk(document.body); translateTitle(); }
    observe();
    root.classList.remove("i18n-pending");
  });
})();
