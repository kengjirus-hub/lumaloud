"""
ธีม + ภาษา (TH / EN) + หน้า Analytics
  - ไฟล์ static ถูกโหลดทุกหน้า, ชื่อธีมตรงกันทุกที่ (parameters / i18n.js / themes.css)
  - พจนานุกรม: key เป็นภาษาไทย, คำแปลไม่มีภาษาไทยหลงเหลือ
  - engine แปลภาษา (รันจริงด้วย node): ประโยคผสม, ตัวเลข, ชื่อไฟล์ไทยไม่ถูกแปล, หลายบรรทัด
  - ค่าส่วนตัว ui_theme / ui_lang ทุก role

รัน:  .venv/bin/python -m pytest tests/test_theme_i18n.py -q
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from test_system_roles import H, ROLES, Env  # noqa: F401

from qcsuite.settings.parameters import PARAM_MAP  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "qcsuite" / "web" / "static"
TH = re.compile(r"[\u0E00-\u0E7F]")
NODE = shutil.which("node")


@pytest.fixture()
def env(tmp_path):
    e = Env(tmp_path)
    yield e
    e.close()


# ======================================================================= assets
@pytest.mark.parametrize("role", ROLES)
def test_pages_load_theme_and_i18n(env, role):
    c = env.c[role]
    html = c.get("/").get_data(as_text=True)
    for asset in ("js/i18n-en.js", "js/i18n.js", "css/themes.css", "css/analytics.css"):
        assert asset in html, asset
        assert c.get("/" + asset).status_code == 200, asset
    for el in ("btnLang", "btnTheme", "themePopover", "anGauge", "anRange", "anArcs", "anKpis", "anByHour", "anByDay"):
        assert f'id="{el}"' in html, el
    assert html.index("js/i18n.js") < html.index("css/style.css")      # ใช้ธีม/ภาษาก่อนวาดหน้า


def test_login_page_has_controls(env):
    html = env.c["anon"].get("/login.html").get_data(as_text=True)
    assert "js/i18n.js" in html and "css/themes.css" in html and 'id="btnLang"' in html and 'id="btnTheme"' in html


def test_theme_names_consistent():
    themes = PARAM_MAP["ui_theme"].choices
    js = (STATIC / "js" / "i18n.js").read_text(encoding="utf-8")
    assert json.loads(re.search(r"const THEMES = (\[[^\]]*\])", js).group(1)) == themes
    css = (STATIC / "css" / "themes.css").read_text(encoding="utf-8")
    html = (ROOT / "qcsuite" / "web" / "templates" / "index.html").read_text(encoding="utf-8")
    for t in themes:
        assert f'[data-theme="{t}"]' in css, t
        assert f'data-theme-opt="{t}"' in html, t
    assert PARAM_MAP["ui_lang"].choices == ["th", "en"]


def test_no_hardcoded_accent_rgb_left():
    for f in ("style.css", "auth.css", "analytics.css"):
        css = (STATIC / "css" / f).read_text(encoding="utf-8")
        assert not re.search(r"rgba\(\s*6\s*,\s*182\s*,\s*212", css), f
        assert not re.search(r"rgba\(\s*139\s*,\s*92\s*,\s*246", css), f


# ======================================================================= dictionary
def load_dict():
    src = (STATIC / "js" / "i18n-en.js").read_text(encoding="utf-8")
    out = subprocess.run([NODE, "-e", "global.window={};eval(require('fs').readFileSync(0,'utf8'));"
                          "console.log(JSON.stringify({p:window.QC_I18N_EN,e:window.QC_I18N_EN_EXACT,r:window.QC_I18N_EN_RULES}))"],
                         input=src, capture_output=True, text=True, check=True).stdout
    return json.loads(out)


@pytest.mark.skipif(not NODE, reason="node not installed")
def test_dictionary_well_formed():
    d = load_dict()
    assert len(d["p"]) > 900
    for k, v in d["p"] + list(d["e"].items()):
        assert TH.search(k), k
        assert v.strip() and not TH.search(v), (k, v)
    for re_, out in d["r"]:
        re.compile(re_.replace("(?<", "(?P<"))
        assert not TH.search(out), out


HARNESS = r"""
const store = {qc_lang: "en"};
global.localStorage = {getItem: (k) => store[k] ?? null, setItem: (k, v) => { store[k] = v; }};
const el = () => ({dataset: {}, classList: {add() {}, remove() {}}, appendChild() {}, setAttribute() {}});
global.document = {documentElement: el(), head: el(), createElement: el, addEventListener() {}, querySelectorAll: () => []};
global.MutationObserver = class { observe() {} };
global.window = global;
const fs = require("fs");
eval(fs.readFileSync(process.argv[1], "utf8"));
eval(fs.readFileSync(process.argv[2], "utf8"));
const cases = JSON.parse(fs.readFileSync(0, "utf8"));
console.log(JSON.stringify(cases.map((s) => window.QCi18n.t(s))));
"""


def translate(cases):
    out = subprocess.run([NODE, "-e", HARNESS, str(STATIC / "js" / "i18n-en.js"), str(STATIC / "js" / "i18n.js")],
                         input=json.dumps(cases), capture_output=True, text=True, check=True).stdout
    return json.loads(out)


@pytest.mark.skipif(not NODE, reason="node not installed")
def test_translation_engine():
    cases = {
        "กำลังตรวจ 0 • รอคิว 0 • Failed รอแก้ 3": "Checking 0 • Queued 0 • Failed, awaiting fix 3",
        "บัญชีถูกล็อกชั่วคราว ลองใหม่ใน 3 นาที": "Account temporarily locked, try again in 3 min",
        "ช่วงที่ตั้งได้ 1 – 8 ไฟล์\nค่าเริ่มต้น: 2\nคีย์: max_workers": "Allowed range 1 – 8 file(s)\nDefault: 2\nKey: max_workers",
        "เลือก เสียงดังเบา_ไทย.mxf": "Select เสียงดังเบา_ไทย.mxf",            # ชื่อไฟล์ไทยไม่ถูกแปล
        "PASSED": "PASSED",
        "": "",
    }
    got = translate(list(cases))
    for (src, want), g in zip(cases.items(), got):
        assert g == want, (src, g)


@pytest.mark.skipif(not NODE, reason="node not installed")
def test_static_ui_fully_translated():
    """ข้อความไทยทุกก้อนใน index.html / login.html แปลแล้วต้องไม่มีภาษาไทยเหลือ"""
    segs = set()
    for f in (ROOT / "qcsuite/web/templates/index.html", STATIC / "login.html"):
        src = f.read_text(encoding="utf-8")
        segs |= {m.strip() for m in re.findall(r">([^<>]+)<", src)}
        segs |= {m.strip() for m in re.findall(r'(?:title|placeholder|aria-label|data-tip)="([^"]+)"', src)}
    segs = sorted(s for s in segs if TH.search(s))
    left = [(s, g) for s, g in zip(segs, translate(segs)) if TH.search(g)]
    assert not left, left[:10]


# ======================================================================= prefs (ทุก role)
@pytest.mark.parametrize("role", ROLES)
def test_theme_lang_prefs_by_role(env, role):
    c = env.c[role]
    r = c.post("/api/me/prefs", json={"ui_theme": "neon", "ui_lang": "en"}, headers=H)
    assert r.status_code == 200 and r.json["overrides"] == {"ui_theme": "neon", "ui_lang": "en"}
    assert c.post("/api/me/prefs", json={"ui_theme": "pink"}, headers=H).status_code == 400
    assert c.post("/api/me/prefs", json={"ui_lang": "jp"}, headers=H).status_code == 400
    other = "viewer" if role != "viewer" else "operator"
    assert env.c[other].get("/api/me/prefs").json["values"]["ui_theme"] == "dark"
    assert c.post("/api/me/prefs", json={"ui_theme": None, "ui_lang": None}, headers=H).json["overrides"] == {}
