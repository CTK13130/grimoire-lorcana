#!/usr/bin/env python3
"""Contrôle qualité automatique de l'appli Grimoire Lorcana (www/index.html).

Lancé par GitHub (.github/workflows/app-qa.yml) à chaque modification de l'appli.
Une version n'est proposée aux téléphones (mise à jour instantanée) que si TOUS les contrôles passent.

Utilisation locale :
    pip install playwright && playwright install chromium
    python tests/app/run_checks.py --data /chemin/vers/branche-data --out /tmp/qa

--data : dossier contenant cards.json / prices.json / scan.json / scan2.bin / scan2.json / meta.json (branche « data »). Facultatif.
"""
import argparse, json, os, re, shutil, subprocess, sys, tempfile, time, traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "www" / "index.html"
HERE = Path(__file__).resolve().parent

ap = argparse.ArgumentParser()
ap.add_argument("--data", default="")
ap.add_argument("--out", default=str(Path(tempfile.gettempdir()) / "grimoire-qa"))
ap.add_argument("--only", default="", help="noms de contrôles séparés par des virgules")
ap.add_argument("--app", default="", help="autre fichier index.html à contrôler (essais)")
args = ap.parse_args()
OUT = Path(args.out); OUT.mkdir(parents=True, exist_ok=True)
if args.app: APP = Path(args.app).resolve()
DATA = Path(args.data) if args.data else None

RESULTS = []          # (nom, ok, détails)
def check(name):
    def deco(fn):
        fn.check_name = name
        CHECKS.append(fn)
        return fn
    return deco
CHECKS = []

# ------------------------------------------------------------------ préparation
SRC = APP.read_text(encoding="utf-8")
# copie de test : même appli + quelques points d'accès internes pour les contrôles
HOOK = ("window.__qa=()=>({render:()=>render(),BY,CARDS,ST,importColl,mergeCards,scanAdd,openScan,"
        "openCard,closeSheet,getSCN:()=>SCN,LOCAL,srcs,otaCheck,idb,scanDB2,scanEng,scanTick,SE});\nfunction render(){")
assert SRC.count("function render(){") == 1, "fonction render() introuvable ou en double"
TEST_HTML = APP.parent / "_qa_test.html"
TEST_HTML.write_text(SRC.replace("function render(){", HOOK, 1), encoding="utf-8")
# petit serveur local (comme l'appli Android, qui sert ses fichiers en https://localhost)
import http.server, socketserver, threading, functools
class _Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
_srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), functools.partial(_Q, directory=str(APP.parent)))
_srv.daemon_threads = True
threading.Thread(target=_srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{_srv.server_address[1]}/{TEST_HTML.name}"

PNG = HERE / "fixtures" / "card.png"

def route_factory(fail_patterns=(), flaky=None, images=True):
    """Réseau simulé : données de la branche data, images factices, reste coupé."""
    flaky = flaky or {}
    seen = {}
    def rt(r):
        u = r.request.url
        if "raw.githubusercontent.com" in u and "/data/" in u:
            f = u.split("/data/", 1)[1].split("?")[0]
            p = DATA / f if DATA else None
            if p and p.exists():
                return r.fulfill(path=str(p), content_type="application/json")
            return r.fulfill(status=404, body="")
        if r.request.resource_type == "image":
            base = u.split("?")[0]
            seen[base] = seen.get(base, 0) + 1
            if any(re.search(p, u) for p in fail_patterns):
                return r.fulfill(status=404, body="")
            if base in flaky and seen[base] <= flaky[base]:
                return r.fulfill(status=503, body="")
            if images:
                return r.fulfill(path=str(PNG), content_type="image/png")
            return r.fulfill(status=404, body="")
        return r.abort()
    rt.seen = seen
    return rt

IGNORED_CONSOLE = re.compile(r"net::ERR|Failed to load resource|favicon|ERR_FAILED|status of 40[34]|status of 503", re.I)

class Page:
    """Petit emballage autour d'une page Playwright qui collecte erreurs JS et console."""
    def __init__(self, browser, w=412, h=915, dark=True, camera=False, route=None, storage=None):
        opts = dict(viewport={"width": w, "height": h}, color_scheme="dark" if dark else "light",
                    device_scale_factor=1, has_touch=True)
        if camera: opts["permissions"] = ["camera"]
        self.ctx = browser.new_context(**opts) if storage is None else browser.new_persistent_context(storage, **opts)
        self.pg = self.ctx.new_page() if storage is None else (self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page())
        self.errors = []
        self.pg.on("pageerror", lambda e: self.errors.append("JS : " + str(e)[:200]))
        self.pg.on("console", lambda m: (m.type == "error" and not IGNORED_CONSOLE.search(m.text)) and self.errors.append("console : " + m.text[:200]))
        self.route = route or route_factory()
        self.pg.route(re.compile(r"^https?://(?!127\.0\.0\.1).*"), self.route)
    def go(self, h="home", wait=3500):
        self.pg.goto(URL + "#" + h); self.pg.wait_for_timeout(wait); return self
    def ev(self, js, arg=None):
        return self.pg.evaluate(js, arg) if arg is not None else self.pg.evaluate(js)
    def close(self):
        try: self.ctx.close()
        except Exception: pass

def errlog(p):
    try: return json.loads(p.ev("localStorage.getItem('grim:errlog')||'[]'"))
    except Exception: return []

# ------------------------------------------------------------------ 1. code
@check("Code : syntaxe de tous les scripts")
def c_syntax(b):
    bad = []
    scripts = re.findall(r'<script(?![^>]*type="application/json")[^>]*>(.*?)</script>', SRC, re.S)
    if len(scripts) < 2: bad.append(f"seulement {len(scripts)} script(s) trouvé(s)")
    with tempfile.TemporaryDirectory() as d:
        for i, code in enumerate(scripts):
            f = Path(d) / f"s{i}.js"; f.write_text(code, encoding="utf-8")
            r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
            if r.returncode: bad.append(f"script {i} : {r.stderr.strip()[:300]}")
    return bad

@check("Code : blocs de données et repères indispensables")
def c_markers(b):
    bad = []
    for k in ['id="frdb"', 'id="imgdb"', "otaBoot", "__otaStart", "__BUILD_TIME__", "function persistLocal", "__bootOk", "function setMain"]:
        if k not in SRC: bad.append(f"repère manquant : {k}")
    for bid in ["frdb", "imgdb"]:
        m = re.search(rf'<script type="application/json" id="{bid}">(.*?)</script>', SRC, re.S)
        if not m: continue
        try:
            d = json.loads(m.group(1))
            if bid == "frdb" and len(d) < 2000: bad.append(f"base de cartes intégrée trop petite : {len(d)}")
        except Exception as e:
            bad.append(f"bloc {bid} illisible : {e}")
    ids = re.findall(r'\sid="([A-Za-z][\w-]*)"', re.sub(r"<script.*?</script>", "", SRC, flags=re.S))
    dup = sorted({i for i in ids if ids.count(i) > 1})
    if dup: bad.append("identifiants HTML en double : " + ", ".join(dup))
    if len(SRC) > 6_000_000: bad.append(f"fichier trop lourd : {len(SRC)//1024} Ko")
    return bad

# ------------------------------------------------------------------ 2. tous les écrans
VIEWS = ["home", "coll", "search", "decks", "mkt", "cfg", "lore"]
SIZES = [(360, 740), (412, 915)]

def layout_issues(p, label):
    bad = []
    ow = p.ev("Math.max(document.documentElement.scrollWidth,document.body.scrollWidth)-innerWidth")
    if ow > 2: bad.append(f"{label} : la page déborde à droite de {ow}px (défilement horizontal)")
    wide = p.ev("""()=>{const W=innerWidth,o=[];for(const e of document.querySelectorAll('#main *')){const r=e.getBoundingClientRect();if(!(r.width>0&&r.right>W+2)||getComputedStyle(e).position==='fixed')continue;
      let a=e.parentElement,ok=false;while(a&&a!==document.body&&a.id!=='main'){const s=getComputedStyle(a);if(/(auto|scroll)/.test(s.overflowX)){ok=true;break}if(/(hidden|clip)/.test(s.overflowX)){ok=a.getBoundingClientRect().right<=W+2;break}a=a.parentElement}
      if(!ok){o.push((typeof e.className==='string'&&e.className?'.'+e.className.split(' ')[0]:e.tagName.toLowerCase())+' +'+Math.round(r.right-W)+'px');if(o.length>5)break}}return o}""")
    if wide: bad.append(f"{label} : éléments qui sortent de l'écran : " + "; ".join(map(str, wide[:5])))
    tiny = p.ev("""()=>[...document.querySelectorAll('#main button,#main [data-a],nav button,nav a')].filter(e=>{const r=e.getBoundingClientRect();return r.width>0&&r.height>0&&(r.width<24||r.height<24)&&getComputedStyle(e).visibility!=='hidden'}).slice(0,5).map(e=>(e.getAttribute('aria-label')||e.textContent||e.dataset.a||'').trim().slice(0,20)+' '+Math.round(e.getBoundingClientRect().width)+'x'+Math.round(e.getBoundingClientRect().height))""")
    if tiny: bad.append(f"{label} : boutons trop petits pour le doigt (<24px) : " + "; ".join(tiny))
    nav = p.ev("""()=>{const n=document.querySelector('#nav');if(!n||getComputedStyle(n).display==='none')return null;const b=[...n.querySelectorAll('button')].filter(x=>x.offsetWidth);
      const r=b.map(x=>x.getBoundingClientRect()),W=innerWidth,o=[];
      const w=r.map(x=>x.width);if(Math.max(...w)-Math.min(...w)>1)o.push('onglets de largeurs différentes ('+w.map(Math.round).join('/')+')');
      const c=r.map(x=>x.left+x.width/2),st=c.slice(1).map((x,i)=>x-c[i]);if(st.length&&Math.max(...st)-Math.min(...st)>1)o.push('onglets pas espacés également');
      if(r.length&&(Math.abs(r[0].left-(W-r[r.length-1].right))>2))o.push('barre décentrée (marges '+Math.round(r[0].left)+' / '+Math.round(W-r[r.length-1].right)+' px)');
      if(r.length&&r[r.length-1].right<W*0.85)o.push('vide à droite de la barre');
      b.forEach(x=>{if(x.scrollWidth>x.clientWidth+1)o.push('libellé coupé : '+x.textContent.trim())});
      const lab=b.map(x=>{const g=document.createRange();const t=[...x.childNodes].find(n=>n.nodeType===3&&n.textContent.trim());if(!t)return null;g.selectNodeContents(t);return g.getBoundingClientRect()}).filter(Boolean);
      for(let i=1;i<lab.length;i++)if(lab[i].left-lab[i-1].right<4)o.push('libellés trop proches : '+b[i-1].textContent.trim()+' / '+b[i].textContent.trim());
      return o}""")
    if nav: bad.append(f"{label} : barre du bas : " + "; ".join(nav))
    empty = p.ev("(document.querySelector('#main')||{}).children ? document.querySelector('#main').children.length : 0")
    if not empty: bad.append(f"{label} : écran vide")
    return bad

@check("Écrans : démarrage et affichage de chaque onglet (2 tailles × clair/sombre)")
def c_views(b):
    bad = []
    for (w, h) in SIZES:
        for dark in (True, False):
            p = Page(b, w, h, dark).go("home")
            for v in VIEWS:
                p.pg.goto(URL + "#" + v); p.pg.wait_for_timeout(1300)
                label = f"{v} {w}px {'sombre' if dark else 'clair'}"
                bad += layout_issues(p, label)
                if w == 412: p.pg.screenshot(path=str(OUT / f"ecran-{v}-{'sombre' if dark else 'clair'}.png"))
            # un chapitre ouvert
            p.pg.goto(URL + "#coll"); p.pg.wait_for_timeout(1200)
            try:
                p.pg.locator('[data-a=chap][data-s="1"]').first.click(timeout=4000); p.pg.wait_for_timeout(1200)
                bad += layout_issues(p, f"chapitre 1 {w}px")
                if w == 412 and dark: p.pg.screenshot(path=str(OUT / "ecran-chapitre1.png"))
            except Exception as e:
                bad.append(f"chapitre 1 inaccessible : {str(e)[:120]}")
            # fenêtres : titre centré, bouton principal pleine largeur
            p.pg.goto(URL + "#decks"); p.pg.wait_for_timeout(1200)
            if p.ev("!!document.querySelector('[data-a=importdeck]')"):
                p.ev("document.querySelector('[data-a=importdeck]').click()"); p.pg.wait_for_timeout(900)
                m = p.ev("""(()=>{const h=document.querySelector('#sheet .shd h2'),b=document.querySelector('#sheet>.btn.pri'),s=document.querySelector('#sheet');if(!h)return null;const r=h.getBoundingClientRect(),q=s.getBoundingClientRect();
                  const o=[];if(Math.abs(r.left+r.width/2-(q.left+q.width/2))>3)o.push('titre de fenêtre décentré');if(b){const t=b.getBoundingClientRect(),cs=getComputedStyle(s);if(t.width<q.width-parseFloat(cs.paddingLeft)-parseFloat(cs.paddingRight)-2)o.push('bouton principal de fenêtre pas en pleine largeur')}return o})()""")
                if m: bad.append(f"fenêtre « Importer une liste » {w}px : " + "; ".join(m))
                p.ev("window.__qa&&document.querySelector('#ov').click()")
            bad += [f"{w}px {'sombre' if dark else 'clair'} : {e}" for e in p.errors]
            bad += [f"journal : {x.get('m')}" for x in errlog(p)]
            p.close()
    return bad

@check("Performance : premier affichage (téléphone moyen simulé)")
def c_perf(b):
    p = Page(b)
    cdp = p.ctx.new_cdp_session(p.pg); cdp.send("Emulation.setCPUThrottlingRate", {"rate": 4})
    p.pg.add_init_script("window.__fr=0;new MutationObserver((m,o)=>{const x=document.querySelector('#main');if(x&&x.children.length){window.__fr=performance.now();o.disconnect()}}).observe(document,{subtree:true,childList:true})")
    p.go("home", 6000)
    fr = p.ev("window.__fr")
    p.close()
    print(f"    premier affichage : {fr:.0f} ms (processeur ralenti ×4)")
    return [] if fr and fr < 3000 else [f"premier affichage trop lent ou absent : {fr:.0f} ms"]

@check("Démarrage : page de chargement affichée puis retirée (téléphone moyen simulé)")
def c_splash(b):
    import time as _t
    bad = []
    p = Page(b)
    cdp = p.ctx.new_cdp_session(p.pg); cdp.send("Emulation.setCPUThrottlingRate", {"rate": 4})
    p.pg.add_init_script("window.__splTest=1")
    t0 = _t.time(); p.pg.goto(URL + "#home", wait_until="commit"); p.pg.wait_for_timeout(150)
    if not p.ev("!!document.getElementById('splash')"): bad.append("page de chargement absente au démarrage")
    try:
        p.pg.wait_for_function("!document.getElementById('splash')", timeout=11000)
        dt = _t.time() - t0
        print(f"    page de chargement retirée après {dt:.1f} s (processeur ralenti ×4)")
        if dt > 7.5: bad.append(f"la page de chargement n'est partie qu'au délai de secours ({dt:.1f} s)")
    except Exception:
        bad.append("la page de chargement ne disparaît pas")
    if not p.ev("document.querySelectorAll('#main *').length>20"): bad.append("l'appli n'est pas affichée après le chargement")
    bad += p.errors; p.close()
    return bad

@check("Compteur : réinitialiser et Menu s'effacent, toucher leur emplacement (pas les scores) les fait revenir")
def c_loreui(b):
    bad = []
    p = Page(b).go("lore", 1500)
    ui = lambda: p.ev("!!document.querySelector('.lore.ui')")
    sc = lambda: p.ev("[...document.querySelectorAll('.lzn')].map(x=>x.textContent).join(',')")
    if not ui(): bad.append("boutons absents à l'ouverture du compteur")
    p.pg.locator(".lzu").nth(1).click(); p.pg.wait_for_timeout(4200)
    if ui(): bad.append("les boutons ne s'effacent pas")
    p.pg.locator(".lzu").nth(1).click(); p.pg.wait_for_timeout(250)
    if ui(): bad.append("toucher les scores fait réapparaître les boutons")
    avant = sc(); p.pg.locator(".ltop .lbtn").click(); p.pg.wait_for_timeout(250)
    if not ui(): bad.append("un toucher ne fait pas réapparaître les boutons")
    if sc() != avant: bad.append("toucher le bouton caché a remis les scores à zéro")
    p.pg.locator(".ltop .lbtn").click(); p.pg.wait_for_timeout(300)
    if sc() == avant: bad.append("le bouton visible ne remet plus les scores à zéro")
    bad += p.errors; p.close()
    return bad

# ------------------------------------------------------------------ 3. mise à jour ciblée
NORM = """()=>{const c=document.querySelector('#main').cloneNode(true);c.querySelectorAll('*').forEach(e=>{e.classList.remove('ld','ok','run');if(e.tagName==='IMG')e.classList.remove('on');if(e.getAttribute('class')==='')e.removeAttribute('class');e.style.animationDelay='';if(e.getAttribute('style')==='')e.removeAttribute('style');e.removeAttribute('loading');e.removeAttribute('decoding')});
 const vals=[...document.querySelectorAll('#main input,#main textarea,#main select')].map(x=>x.type==='checkbox'?x.checked:x.value).join('|');return c.innerHTML+'@@'+vals}"""

@check("Code : la mise à jour ciblée donne exactement le même écran qu'une reconstruction complète")
def c_morph(b):
    bad = []
    p = Page(b).go("coll")
    def cmp(label):
        p.pg.wait_for_timeout(300)
        a = p.ev(NORM); p.ev("window.__qa().render()")
        p.ev("document.querySelector('#main').dataset.view='x'"); p.ev("window.__qa().render()")
        c = p.ev(NORM)
        if a != c:
            i = next((i for i in range(min(len(a), len(c))) if a[i] != c[i]), min(len(a), len(c)))
            bad.append(f"{label} : différence près de « …{a[max(0,i-80):i+60]}… »")
    cmp("collection")
    p.pg.locator('[data-a=chap][data-s="1"]').first.click(); cmp("chapitre 1")
    p.pg.locator("#main [data-a=card]").nth(2).click(); p.pg.wait_for_timeout(250)
    p.pg.locator('#sheet [data-a=q][data-d="1"]').first.click(); p.pg.keyboard.press("Escape"); cmp("après +1 sur une carte")
    for i in range(10):
        loc = p.pg.locator("#main button[data-a]:not([data-a=card])")
        if i >= loc.count(): break
        a = loc.nth(i).get_attribute("data-a")
        if a in ("go", "chapback", "scan", "csvpaste", "backup", "restore", "otago", "otareset", "delall", "errclear"): continue
        try:
            loc.nth(i).click(timeout=2000); cmp(f"bouton {a}")
            if p.pg.locator("#sheet.on").count(): p.pg.keyboard.press("Escape")
        except Exception: pass
    for v in ["search", "decks", "home", "cfg", "lore", "mkt"]:
        p.pg.goto(URL + "#" + v); p.pg.wait_for_timeout(1200); cmp(v)
        if v == "search":
            inp = p.pg.locator("#main input").first
            if inp.count(): inp.fill("ariel"); p.pg.wait_for_timeout(500); cmp("recherche « ariel »")
    bad += p.errors; p.close()
    return bad

# ------------------------------------------------------------------ 4. fiche carte
@check("Fiche carte : ouverture, +/−, carte suivante, page de fond figée")
def c_sheet(b):
    bad = []
    p = Page(b).go("coll")
    p.pg.locator('[data-a=chap][data-s="1"]').first.click(); p.pg.wait_for_timeout(1000)
    p.pg.mouse.wheel(0, 900); p.pg.wait_for_timeout(400)
    y0 = p.ev("scrollY")
    p.pg.locator("#main [data-a=card]").nth(12).click(); p.pg.wait_for_timeout(400)
    if not p.pg.locator("#sheet.on").count(): bad.append("la fiche ne s'ouvre pas")
    if p.ev("document.body.style.position") != "fixed": bad.append("la page de fond n'est pas figée")
    p.ev("window.__m=document.querySelector('#main').firstElementChild;window.__b=document.querySelector('#sheet .big')")
    q0 = p.pg.locator("#sheet .stp b").first.inner_text()
    p.pg.locator('#sheet [data-a=q][data-d="1"]').first.click(); p.pg.wait_for_timeout(200)
    q1 = p.pg.locator("#sheet .stp b").first.inner_text()
    if int(q1) != int(q0) + 1: bad.append(f"le + ne fonctionne pas ({q0} → {q1})")
    if not p.ev("window.__b===document.querySelector('#sheet .big')"): bad.append("l'image de la fiche est reconstruite après un + (scintillement)")
    p.pg.keyboard.press("ArrowRight"); p.pg.wait_for_timeout(300)
    if not p.ev("window.__m===document.querySelector('#main').firstElementChild"): bad.append("la page de fond est redessinée pendant que la fiche est ouverte")
    p.pg.keyboard.press("Escape"); p.pg.wait_for_timeout(400)
    if abs(p.ev("scrollY") - y0) > 2: bad.append(f"position de la page perdue à la fermeture ({y0} → {p.ev('scrollY')})")
    p.pg.locator("#main [data-a=card]").nth(12).click(); p.pg.wait_for_timeout(300)
    p.pg.locator('#sheet [data-a=q][data-d="-1"]').first.click(); p.pg.keyboard.press("Escape")
    bad += p.errors; p.close()
    return bad

# ------------------------------------------------------------------ 5. données
@check("Données : enregistrement, redémarrage, mémoire de secours pleine")
def c_storage(b):
    bad = []
    ud = tempfile.mkdtemp()
    def ctx():
        c = b.browser_type.launch_persistent_context(ud, viewport={"width": 412, "height": 915})
        c.route(re.compile(r"^https?://(?!127\.0\.0\.1).*"), route_factory())
        return c
    c = ctx(); pg = c.pages[0] if c.pages else c.new_page(); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(URL + "#coll"); pg.wait_for_timeout(1500)
    pg.evaluate("localStorage.setItem('grim:coll',JSON.stringify({'1-1':[2,1]}))")  # ancien format
    pg.reload(); pg.wait_for_timeout(3000)
    v = pg.evaluate("new Promise(r=>{const q=indexedDB.open('grimoire');q.onsuccess=()=>{const g=q.result.transaction('kv').objectStore('kv').get('st:coll');g.onsuccess=()=>r(g.result&&g.result.v)}})")
    if not v or v.get("1-1") != [2, 1]: bad.append(f"données de l'ancien format non reprises : {v}")
    pg.add_init_script("if(sessionStorage.getItem('q'))Storage.prototype.setItem=function(k){if(String(k).startsWith('grim:'))throw new DOMException('full','QuotaExceededError')}")
    pg.evaluate("sessionStorage.setItem('q','1')"); pg.reload(); pg.wait_for_timeout(2500)
    # mémoire de secours pleine : un + doit quand même être enregistré (mémoire interne)
    pg.locator('[data-a=chap][data-s="1"]').first.click(); pg.wait_for_timeout(800)
    pg.locator("#main [data-a=card]").nth(3).click(); pg.wait_for_timeout(300)
    cid = pg.evaluate("document.querySelector('#sheet .big[data-cid]').dataset.cid")
    pg.locator('#sheet [data-a=q][data-d="1"]').first.click(); pg.wait_for_timeout(500)
    toast = pg.locator("#toast").inner_text()
    if "Impossible" in toast: bad.append("alerte d'échec affichée alors que la mémoire interne fonctionne")
    pg.evaluate("sessionStorage.removeItem('q')"); c.close()
    c = ctx(); pg = c.pages[0] if c.pages else c.new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(URL + "#coll"); pg.wait_for_timeout(3000)
    q = pg.evaluate(f"(window.__qa().ST.coll['{cid}']||[0,0])[0]")
    if q < 1: bad.append("quantité perdue après redémarrage avec mémoire de secours pleine")
    c.close(); shutil.rmtree(ud, ignore_errors=True)
    return bad + errs

@check("Mises à jour : retour automatique à la version précédente si une version ne démarre pas")
def c_rollback(b):
    bad = []
    ud = tempfile.mkdtemp()
    good = TEST_HTML.read_text(encoding="utf-8")
    broken = good.replace("window.__otaStart=function(){\n", "window.__otaStart=function(){\nthrow new Error('panne volontaire');\n", 1)
    if broken == good: return ["impossible de fabriquer la version cassée de test"]
    c = b.browser_type.launch_persistent_context(ud, viewport={"width": 412, "height": 915})
    c.route(re.compile(r"^https?://(?!127\.0\.0\.1).*"), route_factory())
    pg = c.pages[0] if c.pages else c.new_page()
    pg.goto(URL + "#cfg"); pg.wait_for_timeout(2500)
    pg.evaluate("""([b,g])=>new Promise(r=>{const q=indexedDB.open('grimoire',1);q.onsuccess=()=>{const t=q.result.transaction('kv','readwrite');t.objectStore('kv').put({html:b,date:2000,sha:'bad'},'ota');t.objectStore('kv').put({html:g,date:1000,sha:'good'},'otaPrev');t.oncomplete=()=>{localStorage.setItem('grim:otaDate','2000');r()}}})""", [broken, good])
    for _ in range(4):
        pg.reload(); pg.wait_for_timeout(3500)
    if pg.evaluate("window.__otaDate") != 1000: bad.append(f"pas de retour à la version précédente (version active : {pg.evaluate('window.__otaDate')})")
    if pg.evaluate("localStorage.getItem('grim:otaBad')") != "2000": bad.append("la version cassée n'est pas marquée comme défaillante")
    log = pg.evaluate("localStorage.getItem('grim:errlog')") or ""
    if "panne volontaire" not in log: bad.append("la panne n'apparaît pas dans le journal")
    if not pg.evaluate("document.querySelector('#main')&&document.querySelector('#main').children.length"): bad.append("l'appli ne s'affiche pas après le retour en arrière")
    c.close(); shutil.rmtree(ud, ignore_errors=True)
    return bad

@check("Mises à jour : seules les versions validées (branche ota) s'installent — dès la page de chargement, sans rien demander")
def c_otagate(b):
    bad = []
    asked = []
    base = route_factory()
    st = {"sha": "validee123", "date": "2099-01-01T00:00:00Z"}
    hooked = TEST_HTML.read_text(encoding="utf-8")
    def rt(r):
        u = r.request.url
        if "/ota/ota.json" in u or ("api.github.com" in u and "/contents/ota.json" in u and "ref=ota" in u):
            asked.append("ota.json")
            return r.fulfill(status=200, content_type="application/json", body=json.dumps(st))
        if "api.github.com" in u:
            asked.append("api"); return r.fulfill(status=500, body="")
        m = re.search(r"/(validee\d+)/www/index.html", u)
        if m:
            asked.append("html:" + m.group(1)); return r.fulfill(status=200, content_type="text/html", body=hooked)
        return base(r)
    p = Page(b, route=rt)
    # 1) au démarrage : la version validée est installée pendant la page de chargement
    p.pg.goto(URL + "#cfg")
    try: p.pg.wait_for_function("window.__otaDate===4070908800000", timeout=15000)
    except Exception: bad.append("la version validée n'est pas installée pendant la page de chargement")
    p.pg.wait_for_timeout(2500)
    if "ota.json" not in asked: bad.append("la branche ota n'est pas consultée")
    if "api" in asked: bad.append("l'appli contourne la validation (liste des modifications consultée)")
    # 2) trouvée pendant l'utilisation : téléchargée sans bandeau, installée en quittant l'appli
    st.update(sha="validee456", date="2100-01-01T00:00:00Z")
    p.ev("(()=>{const q=window.__qa();q.ST.cfg.otaLast=0;return q.otaCheck(false)})()"); p.pg.wait_for_timeout(2500)
    rec = p.ev("window.__qa().idb.get('ota').then(o=>o&&o.sha)")
    if rec != "validee456": bad.append(f"la version validée n'est pas téléchargée pendant l'utilisation (enregistré : {rec})")
    if p.ev("!!document.getElementById('otab')"): bad.append("un bandeau demande encore de valider la mise à jour")
    p.ev("Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});setTimeout(()=>document.dispatchEvent(new Event('visibilitychange')),50)")
    try: p.pg.wait_for_function("window.__otaDate===4102444800000", timeout=10000)
    except Exception: bad.append("la nouvelle version ne s'installe pas toute seule quand on quitte l'appli")
    p.pg.wait_for_timeout(2000)
    # 3) bouton « Version » des réglages : installation immédiate
    st.update(sha="validee789", date="2101-01-01T00:00:00Z")
    p.ev("setTimeout(()=>window.__qa().otaCheck(true),20)")
    try: p.pg.wait_for_function("window.__otaDate===4133980800000", timeout=12000)
    except Exception: bad.append("la vérification manuelle n'installe pas tout de suite")
    p.pg.wait_for_timeout(1500)
    bad += p.errors; p.close()
    return bad

@check("Import CSV : promos (8/P1, 10/C2, 24B/P2), variantes (4a) et cartes normales")
def c_import(b):
    bad = []
    p = Page(b).go("coll", 6000 if DATA else 3500)
    csv = (HERE / "fixtures" / "collection_sample.csv").read_text(encoding="utf-8")
    r = p.ev("""(t)=>{const d=window.__qa();d.importColl(t,true);const D=window.__qa();const ks=Object.keys(D.ST.coll);
      return {ks,slash:ks.filter(k=>k.includes('/')),missing:ks.filter(k=>!D.BY[k]),stubs:D.CARDS.filter(c=>c.stub).map(c=>c.id)}}""", csv)
    expect = {"1-1", "1-154", "3-4a", "3-4b"}
    if DATA: expect |= {"P1-8", "C2-10", "C1-10"}
    miss = expect - set(r["ks"])
    if miss: bad.append("lignes non reconnues : " + ", ".join(sorted(miss)))
    if r["slash"]: bad.append("identifiants mal lus (format N/GROUPE) : " + ", ".join(r["slash"]))
    if DATA and r["stubs"]: bad.append("cartes provisoires créées : " + ", ".join(r["stubs"][:10]))
    # réparation d'une collection importée avec l'ancien format
    if DATA:
        r2 = p.ev("""()=>{const d=window.__qa();d.ST.coll={'1-8/P1':[0,1],'P1-8':[0,1]};d.mergeCards([{id:'1-8/P1',set:'1',num:'8/P1',name:'Mickey Mouse',ver:'Détective',stub:true,img:''}]);d.render();const D=window.__qa();return {coll:D.ST.coll,stubs:D.CARDS.filter(c=>String(c.id).includes('/')).length}}""")
        if r2["coll"].get("P1-8") != [0, 2] or r2["stubs"]: bad.append(f"réparation de l'ancien import incorrecte : {r2}")
    bad += p.errors; p.close()
    return bad

@check("Images : repli des promos, chiots 4a–4e, nouvelles tentatives sur réseau instable")
def c_images(b):
    bad = []
    rt = route_factory(fail_patterns=[r"/p1/"], flaky={"https://lorcana.codlab.eu/images/tfc/fr/163.webp": 2})
    p = Page(b, route=rt).go("coll", 6000 if DATA else 3500)
    s = p.ev("()=>{const d=window.__qa();return [d.srcs(d.BY['3-4a']),d.BY['P1-9']?d.srcs(d.BY['P1-9']):null]}")
    if not s[0] or "4a.webp" not in s[0][0]: bad.append(f"chiot 3-4a : pas d'essai de l'image « 4a » ({s[0]})")
    if s[1] is not None and len(s[1]) < 2: bad.append("promo P1-9 : aucune image de repli")
    p.pg.locator('[data-a=chap][data-s="1"]').first.click(); p.pg.wait_for_timeout(800)
    p.ev("""(()=>{const t=document.querySelector('#main .tile[data-id="1-163"]');t&&t.scrollIntoView()})()"""); p.pg.wait_for_timeout(9000)
    ok = p.ev("""(()=>{const t=document.querySelector('#main .tile[data-id="1-163"]');return t?t.classList.contains('ld'):null})()""")
    if ok is False: bad.append("une image qui échoue 2 fois puis marche n'est pas récupérée")
    if DATA:
        p.ev("""(()=>{const t=document.querySelector('#main .tile[data-id="P1-9"]');t&&t.scrollIntoView()})()"""); p.pg.wait_for_timeout(2500)
        st = p.ev("""(()=>{const t=document.querySelector('#main .tile[data-id="P1-9"]');const i=t&&t.querySelector('img');return t?[t.classList.contains('ld'),i&&i.src]:null})()""")
        if st and not st[0]: bad.append(f"promo P1-9 sans image malgré le repli : {st}")
    bad += p.errors; p.close()
    return bad

@check("Scan : le nouveau moteur (Worker) reconnaît des cartes reconstituées, décalées dans l'image")
def c_scan2(b):
    if not DATA or not (DATA / "scan2.bin").exists():
        print("    (ignoré : empreintes v2 indisponibles)"); return []
    p = Page(b).go("coll", 4000)
    r = p.ev("""(async()=>{const q=window.__qa(),d=await q.scanDB2();if(!d)return {err:'empreintes v2 non chargées'};
      if(!await q.scanEng(d))return {err:'moteur non démarré'};
      const dv=new DataView(d.buf),n=dv.getUint32(4,true),jl=dv.getUint32(8,true),j=JSON.parse(new TextDecoder().decode(new Uint8Array(d.buf,12,jl))),tb=new Uint8Array(d.buf,12+jl+n*16,n*384),out=[];
      // image de test : l'illustration d'une carte (sa vignette agrandie) posée dans une carte décalée et plus petite que le repère
      for(const k0 of [5,Math.floor(n/3),Math.floor(n/2),n-7]){let k=k0;while(j.lay[k]||!q.BY[j.ids[k]])k++;
        const g=new Uint8Array(180*252).fill(30),cw=104,ch=cw*502/360,x0=(180-cw)/2+9,y0=(252-ch)/2-11;
        for(let y=0;y<252;y++)for(let x=0;x<180;x++){const u=(x-x0)/cw,v=(y-y0)/ch;if(u>=.06&&u<.94&&v>=.06&&v<.5)g[y*180+x]=tb[k*384+Math.min(15,Math.floor((v-.06)/.44*16))*24+Math.min(23,Math.floor((u-.06)/.88*24))]}
        let r=null;for(let i=0;i<4&&!(r&&r.ok);i++)r=await q.scanTick(g.slice());
        out.push({want:j.ids[k],got:r&&r.id,ok:!!(r&&r.ok&&(r.id===j.ids[k]||(r.tw||[]).includes(j.ids[k]))),z:r&&+r.z.toFixed(2)})}
      const vide=await q.scanTick(new Uint8Array(180*252).fill(90));
      return {worker:!!q.SE.w,out,vide:!!(vide&&vide.ok)}})()""")
    bad = []
    if r.get("err"): bad.append(r["err"])
    else:
        if not r["worker"]: bad.append("le moteur ne tourne pas dans un Worker")
        for o in r["out"]:
            if not o["ok"]: bad.append(f"carte {o['want']} non reconnue (obtenu {o['got']}, score {o['z']})")
        if r["vide"]: bad.append("une image vide est prise pour une carte")
    bad += p.errors; p.close()
    return bad

@check("Scan : boutons alignés, bulle, validation oui/non")
def c_scan(b):
    if not DATA:
        print("    (ignoré sans --data : empreintes de scan indisponibles)"); return []
    bad = []
    p = Page(b, camera=True).go("coll", 6000)
    p.ev("window.__qa().openScan()"); p.pg.wait_for_timeout(2500)
    if not p.pg.locator("#scan").count(): return ["le scan ne s'ouvre pas"] + p.errors
    p.ev("document.querySelector('#scan .storch').hidden=false")
    boxes = [p.ev(f"(()=>{{const r=document.querySelector('#scan {s}').getBoundingClientRect();return [r.width,r.height,r.left+r.width/2,r.top+r.height/2]}})()") for s in (".storch", ".sclose", ".sbub")]
    if len({round(x[0]) for x in boxes}) != 1 or len({round(x[1]) for x in boxes}) != 1: bad.append(f"boutons du scan de tailles différentes : {boxes}")
    if len({round(x[3]) for x in boxes}) != 1: bad.append("boutons du scan pas alignés")
    if abs((boxes[0][2] + boxes[2][2]) / 2 - boxes[1][2]) > 1: bad.append("bouton quitter pas centré entre la lampe et la bulle")
    frame = p.ev("(()=>{const r=document.querySelector('#scan .sgd i').getBoundingClientRect();return r.bottom})()")
    H = p.ev("document.querySelector('#scan').getBoundingClientRect().height")
    if abs(boxes[1][3] - (frame + H) / 2) > 3: bad.append("bouton quitter pas à mi-hauteur entre le cadre et le bas de l'écran")
    p.pg.screenshot(path=str(OUT / "ecran-scan.png"))
    p.ev("()=>{const d=window.__qa();d.getSCN().pend='1-1';d.openCard('1-1')}"); p.pg.wait_for_timeout(400)
    if not p.pg.locator("#sheet .scok").count(): bad.append("pas de question « C'est la bonne carte ? »")
    p.pg.locator("#sheet [data-a=scanyes]").click(); p.pg.wait_for_timeout(300)
    if p.ev("window.__qa().getSCN().hist") != ["1-1"]: bad.append("« oui » n'ajoute pas la carte à la bulle")
    p.ev("()=>{const d=window.__qa();d.getSCN().pend='1-7';d.openCard('1-7')}"); p.pg.wait_for_timeout(300)
    p.pg.locator("#sheet [data-a=scanno]").click(); p.pg.wait_for_timeout(300)
    if p.ev("window.__qa().getSCN().hist") != ["1-1"]: bad.append("« non » ajoute quand même la carte")
    p.pg.locator("#scan .sclose").click(); p.pg.wait_for_timeout(300)
    if p.pg.locator("#scan").count(): bad.append("le bouton quitter ne ferme pas le scan")
    bad += p.errors; p.close()
    return bad

# ------------------------------------------------------------------ exécution
def main():
    from playwright.sync_api import sync_playwright
    t0 = time.time()
    only = {s.strip().lower() for s in args.only.split(",") if s.strip()}
    with sync_playwright() as pw:
        b = pw.chromium.launch(args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
        for fn in CHECKS:
            if only and not any(o in fn.check_name.lower() for o in only): continue
            print(f"▶ {fn.check_name}", flush=True)
            try:
                bad = fn(b) or []
            except Exception as e:
                bad = ["le contrôle a planté : " + "".join(traceback.format_exception_only(type(e), e)).strip()[:400]]
            RESULTS.append((fn.check_name, not bad, bad))
            print("   " + ("✅ OK" if not bad else "❌ " + f"{len(bad)} problème(s)"), flush=True)
            for x in bad[:12]: print("     - " + x)
        b.close()
    try: TEST_HTML.unlink()
    except Exception: pass
    ok = all(r[1] for r in RESULTS)
    rep = {"ok": ok, "duree_s": round(time.time() - t0), "controles": [{"nom": n, "ok": o, "problemes": p} for n, o, p in RESULTS]}
    (OUT / "rapport.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    md = ["# Contrôle qualité Grimoire Lorcana", "", f"**{'✅ Tout est bon' if ok else '❌ Problèmes détectés'}** · {len(RESULTS)} contrôles · {rep['duree_s']} s", ""]
    for n, o, p in RESULTS:
        md.append(f"- {'✅' if o else '❌'} {n}")
        md += [f"  - {x}" for x in p[:12]]
    (OUT / "rapport.md").write_text("\n".join(md), encoding="utf-8")
    print("\n" + "\n".join(md))
    sys.exit(0 if ok else 1)

if __name__ == "__main__":
    try:
        main()
    finally:
        if TEST_HTML.exists():
            try: TEST_HTML.unlink()
            except Exception: pass
