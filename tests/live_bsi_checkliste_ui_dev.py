#!/usr/bin/env python3
"""Optische Abnahme: Container "BSI Konformität" (Sicherheit), hell UND dunkel.

Gemessen wird die AUSGELIEFERTE Seite /settings von DEV (Ziel aus .env ueber
deploy/ziele.py, JARVIS_DEV_URL), lokal in Chrome headless. Angemeldet wird
nicht: Token und `fetch` stehen VOR dem ersten Skript der Seite
(`Page.addScriptToEvaluateOnNewDocument`); die Status-Endpunkte antworten mit
gemischten Zustaenden, damit aktiv/teilweise/aus/nicht abrufbar
alle im Bild stehen. Am Server wird nichts geschaltet.

Geprueft:
  - die Liste laedt beim Oeffnen des Reiters von selbst (Container offen),
    eine Zeile je Punkt der Liste, keine laeuft noch nach der Wartezeit
  - keine Zeile ragt ueber den Container hinaus, Name und Link ueberlappen nicht
  - kein JS-Fehler auf der Seite
  - "Öffnen" bei GRUB wechselt in den Reiter KI & System und klappt den
    Unter-Container auf; "Öffnen" bei SSH bleibt im Reiter und klappt auf

Aufruf:  python3 tests/live_bsi_checkliste_ui_dev.py
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
try:
    BASIS = subprocess.run([sys.executable, str(ROOT / "deploy" / "ziele.py"), "JARVIS_DEV_URL"],
                           capture_output=True, text=True, check=True).stdout.strip()
except Exception:                                                  # noqa: BLE001
    print("ABBRUCH: JARVIS_DEV_URL fehlt in .env")
    sys.exit(2)
ZIEL = BASIS.rstrip("/") + "/settings"
BILDER = Path.home() / ".jarvis-abnahme"
BILDER.mkdir(mode=0o700, exist_ok=True)

_ok = _fail = 0


def check(text, bed, info=""):
    global _ok, _fail
    if bed:
        _ok += 1
        print(f"  OK   {text}")
    else:
        _fail += 1
        print(f"  FAIL {text}" + (f"  [{info}]" if info else ""))


ANTWORTEN = {
    "/api/broker/ssh/status": {"ok": True, "sshd": {"passwordauthentication": "no",
                                                    "kbdinteractiveauthentication": "no"}, "netze": ""},
    "/api/broker/rdp/status": {"ok": True, "erlaubt": False},
    "/api/security/egress": {"ok": True, "configured": True, "nft_active": True},
    "/api/broker/ausgang/status": {"ok": True, "skript": True, "geladen": True, "policy": "accept"},
    "/api/broker/status": {"ok": True, "mode": "broker", "separated": True, "pending": 0},
    "/api/security/unattended": {"ok": True, "enabled": True},
    "/api/security/updates": {"ok": True, "pakete": [],
                              "aide": {"eingerichtet": True, "zustand": {"zustand": "offen", "offen_anzahl": 3}}},
    "/api/broker/grub/status": {"ok": True, "eingerichtet": True},
    # bewusst ohne Antwort: Code-Schutz "nicht abrufbar"
    "/api/security/sandbox": {"ok": True, "active": True, "h10": {"auch_admins": False}},
    "/api/security/incidents": {"ok": True, "enabled": True, "heuristic": True, "llm": True, "blocked": []},
    "/api/broker/mailversand/status": {"ok": True, "installiert": True, "versand_an": True},
}

VORLAUF = r"""
window.__fehler = '';
window.addEventListener('error', function (e) {
  // Browser-Hinweis beim Reiterwechsel, kein Skriptfehler (kein Stack, keine Datei)
  if (/^ResizeObserver loop/.test(e.message || '')) return;
  window.__fehler += e.message + ' | ';
});
window.addEventListener('unhandledrejection', function (e) {
  window.__fehler += 'ZURUECKWEISUNG: ' + ((e.reason && e.reason.message) || e.reason) + ' | ';
});
try {
  localStorage.setItem('jarvis_token', 'probe');
  localStorage.setItem('jarvis_theme', '__THEMA__');
  localStorage.setItem('jarvis_settings_letzter_reiter', 'security');
  localStorage.removeItem('jarvis_sect_collapse_sec-sect-bsi-hdr');
  localStorage.setItem('jarvis_sect_collapse_prof-sub-grub-hdr', '1');
  localStorage.setItem('jarvis_sect_collapse_sec-sect-ssh-hdr', '1');
} catch (e) {}
(function () {
  var A = __ANTWORTEN__;
  function antwort(d, st) {
    return Promise.resolve({ ok: st === 200, status: st,
      headers: { get: function () { return null; } },
      json: function () { return Promise.resolve(d); },
      text: function () { return Promise.resolve(JSON.stringify(d)); } });
  }
  window.fetch = function (u) {
    var url = String(u).split('?')[0];
    if (url === '/api/me') return antwort({ username: 'jarvis', is_admin: true, permissions: {} }, 200);
    if (url === '/api/skills') return antwort({ skills: [] }, 200);
    if (url === '/api/broker/code/status') return antwort({ ok: false, error: 'Broker nicht erreichbar' }, 502);
    if (url === '/api/broker/platte/status') return antwort({ ok: true, platte: true, an: true, umstellung: '', modus: 'passphrase' }, 200);
    if (A[url]) return antwort(A[url], 200);
    return antwort({ ok: true }, 200);
  };
})();
"""

PROFIL = tempfile.mkdtemp(prefix="chrome-bsi-", dir=str(Path.home()))
os.chmod(PROFIL, 0o700)
s = socket.socket()
s.bind(("127.0.0.1", 0))
PORT = s.getsockname()[1]
s.close()
chrome = subprocess.Popen(
    ["/usr/bin/google-chrome", "--headless=new", "--no-sandbox", "--disable-gpu",
     f"--remote-debugging-port={PORT}", "--remote-allow-origins=*",
     f"--user-data-dir={PROFIL}", "--window-size=1400,1000",
     "--ignore-certificate-errors", "about:blank"],
    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def ende(code):
    chrome.kill()
    shutil.rmtree(PROFIL, ignore_errors=True)
    sys.exit(code)


def ziel_ws():
    for _ in range(60):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/list", timeout=2) as a:
                for t in json.loads(a.read()):
                    if t.get("type") == "page" and t.get("webSocketDebuggerUrl"):
                        return t["webSocketDebuggerUrl"]
        except Exception:                                          # noqa: BLE001
            pass
        time.sleep(0.5)
    return None


ws = ziel_ws()
if not ws:
    print("ABBRUCH: kein CDP-Ziel")
    ende(2)
try:
    from websockets.sync.client import connect
except Exception:                                                  # noqa: BLE001
    print("ABBRUCH: python-websockets fehlt.")
    ende(2)

_id = [0]


def cdp(sock, m, **p):
    _id[0] += 1
    sock.send(json.dumps({"id": _id[0], "method": m, "params": p}))
    while True:
        d = json.loads(sock.recv(timeout=40))
        if d.get("id") == _id[0]:
            if "error" in d:
                raise RuntimeError(f"{m}: {d['error']}")
            return d.get("result", {})


def js(sock, a):
    r = cdp(sock, "Runtime.evaluate", expression=a, returnByValue=True, awaitPromise=True)
    return (r.get("result") or {}).get("value")


def bild_container(sock, name):
    """Screenshot des Containers: clip in SEITENkoordinaten (scrollY dazu)."""
    r = js(sock, """(function(){var h=document.getElementById('sec-sect-bsi-hdr');
      if(!h)return null; var k=h.parentNode; k.scrollIntoView({block:'start'});
      var b=k.getBoundingClientRect();
      return {x:b.left+scrollX,y:b.top+scrollY,w:b.width,h:Math.min(b.height,2400)};})()""")
    if not r:
        return
    o = cdp(sock, "Page.captureScreenshot", format="png",
            clip={"x": r["x"], "y": r["y"], "width": r["w"], "height": r["h"], "scale": 1},
            captureBeyondViewport=True)
    p = BILDER / name
    p.write_bytes(base64.b64decode(o["data"]))
    print(f"       Screenshot: {p}")


print("=" * 74)
print("Optische Abnahme: BSI Konformitaet")
print("Ziel:", ZIEL)
print("=" * 74)

with connect(ws, open_timeout=20, max_size=80_000_000) as sock:
    cdp(sock, "Page.enable")
    cdp(sock, "Runtime.enable")
    kennung = None
    for thema in ("dunkel", "hell"):
        print(f"\n── {thema} " + "─" * 55)
        if kennung:
            cdp(sock, "Page.removeScriptToEvaluateOnNewDocument", identifier=kennung)
        kennung = cdp(sock, "Page.addScriptToEvaluateOnNewDocument",
                      source=VORLAUF.replace("__THEMA__", "dark" if thema == "dunkel" else "light")
                                    .replace("__ANTWORTEN__", json.dumps(ANTWORTEN))).get("identifier")
        cdp(sock, "Emulation.setDeviceMetricsOverride", width=1400, height=1000,
            deviceScaleFactor=1, mobile=False)
        cdp(sock, "Page.navigate", url=ZIEL)
        time.sleep(4.0)
        # Positivkontrolle: die Seite ist geladen und das Modul da
        if not js(sock, "!!(window.BsiCheckliste && document.getElementById('bsi-liste'))"):
            print("ABBRUCH: Seite/Modul nicht geladen (Positivkontrolle)")
            ende(2)
        js(sock, """(function(){
          var m=document.getElementById('settings-modal'); if(m)m.classList.add('open');
          var l=document.getElementById('login-screen'); if(l)l.classList.remove('active');
          var b=document.querySelector('[data-settings-tab="security"]'); if(b)b.click(); return 1;})()""")
        time.sleep(1.5)
        z = js(sock, """(function(){var r=[].slice.call(document.querySelectorAll('.bsi-zeile'));
          return {n:r.length, punkte:window.BsiCheckliste.PUNKTE.length, laeuft:r.filter(function(x){return x.getAttribute('data-bsi-z')==='laeuft';}).length,
                  zust:r.map(function(x){return x.getAttribute('data-bsi-id')+'='+x.getAttribute('data-bsi-z');})};})()""")
        check("eine Zeile je Punkt der Liste", z and z["n"] == z["punkte"] >= 10, z)
        check("keine Zeile laeuft noch (Liste hat beim Oeffnen selbst geladen)", z and z["laeuft"] == 0, z)
        check("Code-Schutz bei 502 = nicht abrufbar", z and "code=unbekannt" in z["zust"], z)
        lage = js(sock, """(function(){var body=document.getElementById('sec-sect-bsi-body').getBoundingClientRect();
          var raus=[],ueber=[];
          [].slice.call(document.querySelectorAll('.bsi-zeile')).forEach(function(x){
            var r=x.getBoundingClientRect(); if(r.right>body.right+1||r.left<body.left-1) raus.push(x.getAttribute('data-bsi-id'));
            var t=x.querySelector('.bsi-text').getBoundingClientRect(), l=x.querySelector('.bsi-link').getBoundingClientRect();
            if(t.right>l.left+1) ueber.push(x.getAttribute('data-bsi-id'));
            if(x.scrollWidth>x.clientWidth+1) raus.push(x.getAttribute('data-bsi-id')+'(scroll)');});
          return {raus:raus,ueber:ueber};})()""")
        check("keine Zeile ragt aus dem Container", lage and not lage["raus"], lage)
        check("Name und Link ueberlappen nicht", lage and not lage["ueber"], lage)
        bild_container(sock, f"bsi_checkliste_{thema}.png")

        if thema == "dunkel":
            js(sock, "document.querySelector('[data-bsi-id=\"grub\"] [data-bsi-ziel]').click()")
            time.sleep(1.0)
            g = js(sock, """(function(){var t=document.getElementById('settings-tab-profiles');
              var b=document.getElementById('prof-sub-grub-body');
              return {tab:t&&t.style.display!=='none', auf:b&&b.style.display!=='none',
                      sicher:document.getElementById('settings-tab-security').style.display};})()""")
            check("„Öffnen“ GRUB: Reiter KI & System sichtbar", g and g["tab"], g)
            check("„Öffnen“ GRUB: Unter-Container aufgeklappt", g and g["auf"], g)
            js(sock, "document.querySelector('[data-settings-tab=\"security\"]').click()")
            time.sleep(0.5)
            js(sock, "document.querySelector('[data-bsi-id=\"ssh_netze\"] [data-bsi-ziel]').click()")
            time.sleep(1.0)
            h = js(sock, "(function(){var b=document.getElementById('sec-sect-ssh-body');return b&&b.style.display!=='none';})()")
            check("„Öffnen“ SSH: Fernzugang aufgeklappt", bool(h))
        fehler = js(sock, "window.__fehler")
        check("keine JS-Fehler", not fehler, fehler)

print(f"\n{_ok} OK, {_fail} FAIL")
ende(1 if _fail else 0)
