"""Betroffenheit HIER in der Paketliste – echter Chrome auf DEV (2026-12-02).

Gemessen wird, was jsdom nicht kann: die Zeile „Hier: …" erscheint unter dem
Befund mit ECHTEN Daten des Servers, sichtbar, ohne Ueberlauf, in beiden
Themen, mit lesbarem Kontrast gegen die Flaeche der Detailzeile.

Lagen (Positivkontrolle VOR den Pruefungen aus data/cve/ergebnis.json – stimmt
die Lage nicht, ist die Probe nicht deutbar, Exit 2):
  - ein Befund "extern" ueber eine geladene Bibliothek (Zusatzsatz)
  - ein Befund "lokal" ueber ein eigenes Programm (kein Zusatzsatz)
Nur lesend: es wird nichts geprueft, behoben oder quittiert.

⚠ Admin-Rechte gibt es seit BSI M3 nur in einer Sitzung, die sie am Zahnrad
mit 2FA geholt hat – ein selbst ausgestelltes Token bekommt auf die
Paketliste ein 403 (gemessen 2026-12-02, auch mit admin_erhoeht/mit_2fa).
Die Probe beantwortet deshalb im Browser GENAU die zwei Admin-Abrufe der
Paketliste selbst (CDP Fetch) – mit den Rueckgaben DERSELBEN Funktionen, die
die Endpunkte rufen (``system_packages.bericht``, ``cve_pruefung.zustand``).
Gemessen wird damit die Darstellung, nicht die Rechtepruefung.

    bash /opt/jarvis/deploy/als_dienst.sh venv/bin/python tests/live_betroffenheit_ui_dev.py
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

import websocket

sys.path.insert(0, "/opt/jarvis")
sys.argv = ["x"]
from backend.main import generate_token  # noqa: E402

TOK = generate_token("jarvis")
from backend import cve_pruefung, system_packages  # noqa: E402
ANTWORT = {"/api/system/packages": json.dumps(system_packages.bericht()),
           "/api/system/cve": json.dumps(cve_pruefung.zustand())}
ok = fail = 0
ABLAGE = tempfile.mkdtemp(prefix="betroffenheit_ui_", dir=os.path.expanduser("~"))


def check(name, cond, detail=""):
    global ok, fail
    if cond:
        ok += 1
        print("  OK   %s" % name)
    else:
        fail += 1
        print("  FAIL %s%s" % (name, (" – %s" % detail) if detail else ""))


# ── Positivkontrolle: Lagen im gespeicherten Ergebnis ────────────────────────
erg = json.load(open("/opt/jarvis/data/cve/ergebnis.json"))
befunde = [b for b in erg.get("befunde") or [] if isinstance(b.get("hier"), dict)]


def finde(stufe, ueber):
    for b in befunde:
        if b["hier"]["stufe"] == stufe and b["hier"].get("ueber") == ueber and b.get("cve", "").startswith("CVE-"):
            return b
    return None


BIB = finde("extern", "bibliothek")
PROG = finde("lokal", "programm")
if not BIB or not PROG:
    print("ABBRUCH: Lagen fehlen im Ergebnis (extern/bibliothek: %s, lokal/programm: %s) – erst pruefen lassen"
          % (bool(BIB), bool(PROG)))
    sys.exit(2)
print("Lagen: %s (%s), %s (%s)" % (BIB["cve"], BIB["quelle"], PROG["cve"], PROG["quelle"]))

PORT, prof = 9347, os.path.join(ABLAGE, "chrome")
p = subprocess.Popen(["google-chrome", "--headless=new", f"--remote-debugging-port={PORT}",
                      f"--user-data-dir={prof}", "--ignore-certificate-errors", "--no-sandbox",
                      "--remote-allow-origins=*", "--window-size=1400,900", "--no-first-run",
                      "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(6)
tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json"))
ws = websocket.create_connection([t for t in tabs if t["type"] == "page"][0]["webSocketDebuggerUrl"])
n = [0]


def _abgefangen(d):
    """Fetch.requestPaused: die zwei Admin-Abrufe aus ANTWORT beantworten."""
    import base64
    from urllib.parse import urlparse
    par = d["params"]
    pfad = urlparse(par["request"]["url"]).path
    if pfad in ANTWORT:
        ws.send(json.dumps({"id": 0, "method": "Fetch.fulfillRequest", "params": {
            "requestId": par["requestId"], "responseCode": 200,
            "responseHeaders": [{"name": "Content-Type", "value": "application/json"}],
            "body": base64.b64encode(ANTWORT[pfad].encode()).decode()}}))
    else:
        ws.send(json.dumps({"id": 0, "method": "Fetch.continueRequest",
                            "params": {"requestId": par["requestId"]}}))


def cmd(m, params=None):
    n[0] += 1
    ws.send(json.dumps({"id": n[0], "method": m, "params": params or {}}))
    while True:
        d = json.loads(ws.recv())
        if d.get("method") == "Fetch.requestPaused":
            _abgefangen(d)
            continue
        if d.get("id") == n[0]:
            return d.get("result", {})


def js(code):
    r = cmd("Runtime.evaluate", {"expression": code, "returnByValue": True, "awaitPromise": True})
    return (r.get("result") or {}).get("value")


def schuss(datei, el_sel):
    import base64
    rect = js("(function(){var e=document.querySelector(%s); if(!e) return null; e.scrollIntoView({block:'center'});"
              "var r=e.closest('.jv-pkg-cve-liste').getBoundingClientRect();"
              "return {x:r.left, y:r.top+window.scrollY, width:r.width, height:Math.min(r.height, 400)};})()"
              % json.dumps(el_sel))
    if not rect:
        return
    r = cmd("Page.captureScreenshot", {"format": "png", "clip": dict(rect, scale=1)})
    if not r.get("data"):
        print("  (kein Bild fuer %s)" % datei)
        return
    open(os.path.join(ABLAGE, datei), "wb").write(base64.b64decode(r["data"]))


def suche(text):
    js("var s=document.getElementById('jv-pkg-suche'); s.value=%s; s.dispatchEvent(new Event('input'));"
       % json.dumps(text))
    for _ in range(40):
        time.sleep(0.5)
        if js("!!document.querySelector('.jv-pkg-cve-hier')"):
            break


# Kontrast: Schriftfarbe gegen die deckende Flaeche darunter (berechnete Farben).
KONTRAST = """(function(el){
  function rgb(s){var m=s.match(/[\\d.]+/g)||[]; if(/^color\\(srgb/.test(s)) return m.slice(0,3).map(function(x){return x*255;});
    return m.slice(0,3).map(Number);}
  function alpha(s){var m=s.match(/[\\d.]+/g)||[]; return /rgba|color\\(/.test(s)&&m.length>3?Number(m[3]):1;}
  function lum(c){c=c.map(function(v){v/=255;return v<=0.03928?v/12.92:Math.pow((v+0.055)/1.055,2.4);});
    return 0.2126*c[0]+0.7152*c[1]+0.0722*c[2];}
  var f=rgb(getComputedStyle(el).color), b=null, e=el;
  while(e){var bg=getComputedStyle(e).backgroundColor; if(bg && alpha(bg)>0.95){b=rgb(bg);break;} e=e.parentElement;}
  if(!b) return null; var a=lum(f), c=lum(b); return (Math.max(a,c)+0.05)/(Math.min(a,c)+0.05);
})(document.querySelector('.jv-pkg-cve-hier'))"""

cmd("Fetch.enable", {"patterns": [{"urlPattern": "*/api/system/packages*"},
                                  {"urlPattern": "*/api/system/cve"}]})
try:
    for thema in ("dark", "light"):
        print("\nThema '%s'" % thema)
        cmd("Page.navigate", {"url": "https://127.0.0.1/portal"})
        time.sleep(1)
        js("localStorage.setItem('jarvis_token', %s); localStorage.setItem('jarvis_theme', %s);"
           % (json.dumps(TOK), json.dumps(thema)))
        cmd("Page.navigate", {"url": "https://127.0.0.1/portal"})
        time.sleep(5)
        js("document.getElementById('jv-pkg-btn').click()")
        time.sleep(5)
        for _ in range(30):
            if js("document.querySelectorAll('.jv-pkg-tab tbody tr').length > 50"):
                break
            time.sleep(1)
        else:
            print("ABBRUCH: Paket-Kasten nicht geladen – Probe nicht deutbar:",
                  js("JSON.stringify({url:location.href, knopf:!!document.getElementById('jv-pkg-btn'),"
                     "box:!!document.querySelector('.jv-pkg-box'), zeilen:document.querySelectorAll('.jv-pkg-tab tbody tr').length,"
                     "text:(document.querySelector('.jv-pkg-box')||document.body).textContent.slice(0,300)})"))
            sys.exit(2)
        for b, bib in ((BIB, True), (PROG, False)):
            suche(b["cve"])
            z = js("(function(){var e=document.querySelector('.jv-pkg-cve-hier'); if(!e) return null;"
                   "return {t:e.textContent, k:e.className, h:e.offsetHeight, sw:e.scrollWidth, cw:e.clientWidth,"
                   "titel:e.title};})()")
            check("[%s] %s: Zeile sichtbar" % (thema, b["cve"]), bool(z) and z["h"] > 0, z)
            if not z:
                continue
            check("[%s] %s: Satz beginnt mit 'Hier:' und nennt das Programm" % (thema, b["cve"]),
                  z["t"].startswith("Hier:") and b["hier"]["programme"][0] in z["t"], z["t"][:160])
            check("[%s] %s: Bibliothekssatz genau dann, wenn ueber Bibliothek" % (thema, b["cve"]),
                  ("mitgeladene Datei" in z["t"]) == bib, z["t"][-160:])
            check("[%s] %s: kein Ueberlauf" % (thema, b["cve"]), z["sw"] <= z["cw"] + 1, (z["sw"], z["cw"]))
            k = js(KONTRAST)
            check("[%s] %s: Kontrast >= 4,5:1" % (thema, b["cve"]), k is not None and k >= 4.5, k)
            schuss("%s_%s.png" % (thema, b["cve"]), ".jv-pkg-cve-hier")
finally:
    try:
        ws.close()
    except Exception:  # noqa: BLE001
        pass
    p.kill()
    try:
        p.wait(timeout=10)
    except Exception:  # noqa: BLE001
        pass
    # Nur das Chrome-Profil weg – die Bilder bleiben zur Durchsicht liegen.
    import shutil
    shutil.rmtree(prof, ignore_errors=True)

print("\nBilder: %s" % ABLAGE)
print("%d OK, %d FAIL" % (ok, fail))
sys.exit(1 if fail else 0)
