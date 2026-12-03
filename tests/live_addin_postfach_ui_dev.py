#!/usr/bin/env python3
"""Optische Abnahme (Chrome, gegen DEV): Postfach-Assistent im schmalen Aufgabenfenster.

Seit 2026-12-03 hat das Fenster SECHS Reiter (Suche kam dazu). jsdom rechnet kein
Layout – ob ein Reitertext ueber seinen Knopf laeuft oder die Seite seitlich
rollt, sieht nur ein echter Browser.

Gemessen bei 320 px und 286 px, hell und dunkel:
  1. Positivkontrolle: Anwendung sichtbar, sechs Reiter.
  2. Kein Reitertext laeuft ueber seinen Knopf; der letzte Reiter ist erreichbar.
  3. Reiter Suche (mit Treffern) und Verfassen-Modus: die Seite rollt NICHT seitlich.
`fetch`, `localStorage` und eine Office-Attrappe stehen VOR dem ersten Skript;
office.js aus dem Microsoft-Netz wird blockiert (sonst ersetzt es die Attrappe).

Aufruf (lokal, Chrome + venv): venv/bin/python tests/live_addin_postfach_ui_dev.py
Bilder: ~/.jarvis-abnahme/addin-postfach-<modus>-<breite>-<thema>.png
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import base64
import json
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "deploy"))
import ziele  # noqa: E402

BASIS = ziele.wert("JARVIS_DEV_URL").rstrip("/")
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


VORLAUF = r"""
window.__fehler = [];
window.addEventListener('error', function (e) { window.__fehler.push((e.filename || '?') + ': ' + e.message); });
try { localStorage.setItem('jarvis_token', 'probe'); localStorage.setItem('jarvis_theme', '__THEMA__'); } catch (e) {}
(function () {
  function antwort(d) {
    return Promise.resolve({ ok: true, status: 200, headers: { get: function () { return null; } },
      json: function () { return Promise.resolve(d); }, text: function () { return Promise.resolve(JSON.stringify(d)); } });
  }
  var KONTO = { vorhanden: true, adresse: 'erika.musterfrau@beispiel.de', aktiv: true, kanal: 'ews', passwort_gesetzt: true,
    stile: [{ id: 's1', name: 'Förmlich', text: 'x', standard: true }, { id: 's2', name: 'Locker', text: 'y' }],
    signaturen: [], server_zugriff: true };
  window.fetch = function (u, o) {
    var url = String(u).split('?')[0];
    if (url === '/api/me' || url === '/api/verify-token') return antwort({ username: 'probe', permissions: { email: true } });
    if (url === '/api/email/status') return antwort({ ok: true, skill_aktiv: true, regeln: 0, bereiche: [],
      server: { ews: true, kanal: 'ews' }, grenzen: {}, konto: KONTO, postfach_wege: { server: true, client: false } });
    if (url === '/api/email/vorlagen') return antwort({ ok: true, eigene: [], global: [{ id: 'g1', name: 'Kurz (Team-Leitung)' }], standard: 'g1' });
    if (url === '/api/addin/version') return antwort({ ok: true, version: '1.3.0.0' });
    if (url === '/api/email/postfach/suche') {
      var t = [];
      for (var i = 0; i < 6; i++) t.push({ id: 'M' + i, von: 'sehr.langer.absendername.' + i + '@contoso-niederlassung.beispiel.de',
        von_name: i % 2 ? '' : 'Contoso Einkauf Niederlassung Süd', betreff: 'AW: WG: Angebot für die Erweiterung der Serverlandschaft Nr. ' + (4711 + i),
        datum: '2026-11-2' + i + 'T10:00:00Z', ungelesen: i < 2, anhang: i === 3 });
      return antwort({ ok: true, beschreibung: 'Text „Angebot“ · seit 2026-11-01 · alle Ordner', treffer: t });
    }
    return antwort({ ok: true, eintraege: [], regeln: [], bereiche: [], signaturen: [] });
  };
  var lese = { itemId: 'AAA', conversationId: 'CONV', subject: 'Angebot Serverlandschaft',
    from: { emailAddress: 'einkauf@contoso.beispiel.de', displayName: 'Contoso Einkauf' }, to: [], cc: [],
    body: { getAsync: function (a, cb) { cb({ status: 'succeeded', value: 'Inhalt' }); } },
    displayReplyForm: function () {}, displayReplyAllForm: function () {} };
  var verfassen = {
    subject: { getAsync: function (cb) { cb({ status: 'succeeded', value: '' }); }, setAsync: function () {} },
    to: { getAsync: function (cb) { cb({ status: 'succeeded', value: [] }); } },
    body: { getAsync: function (a, cb) { cb({ status: 'succeeded', value: '' }); },
            getTypeAsync: function (cb) { cb({ status: 'succeeded', value: 'html' }); },
            setSelectedDataAsync: function () {} },
    getSelectedDataAsync: function (a, cb) { cb({ status: 'succeeded', value: { data: '' } }); } };
  window.Office = { onReady: function (cb) { cb({}); }, CoercionType: { Text: 'text', Html: 'html' },
    context: { mailbox: { userProfile: { emailAddress: 'erika.musterfrau@beispiel.de' },
      displayMessageForm: function () {}, item: ('__MODUS__' === 'verfassen') ? verfassen : lese } } };
})();
"""

PROFIL = tempfile.mkdtemp(prefix="chrome-addin-pf-", dir=str(Path.home()))
s = socket.socket()
s.bind(("127.0.0.1", 0))
PORT = s.getsockname()[1]
s.close()
chrome = subprocess.Popen(
    ["/usr/bin/google-chrome", "--headless=new", "--no-sandbox", "--disable-gpu",
     f"--remote-debugging-port={PORT}", "--remote-allow-origins=*", f"--user-data-dir={PROFIL}",
     "--window-size=320,760", "--ignore-certificate-errors", "about:blank"],
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def ende(code):
    chrome.kill()
    time.sleep(1)
    shutil.rmtree(PROFIL, ignore_errors=True)
    print(f"\nErgebnis: {_ok} OK, {_fail} FAIL")
    sys.exit(code)


ws = None
for _ in range(60):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/list", timeout=2) as a:
            ws = next((t["webSocketDebuggerUrl"] for t in json.loads(a.read())
                       if t.get("type") == "page" and t.get("webSocketDebuggerUrl")), None)
        if ws:
            break
    except Exception:  # noqa: BLE001
        pass
    time.sleep(0.5)
if not ws:
    print("ABBRUCH: kein CDP-Ziel")
    ende(2)
try:
    from websockets.sync.client import connect
except Exception as e:  # noqa: BLE001
    print(f"ABBRUCH: Modul fehlt ({e})")
    ende(2)

_id = [0]


def cdp(sock, m, **p):
    _id[0] += 1
    sock.send(json.dumps({"id": _id[0], "method": m, "params": p}))
    while True:
        d = json.loads(sock.recv(timeout=30))
        if d.get("id") == _id[0]:
            return d.get("result", {})


def js(sock, a):
    r = cdp(sock, "Runtime.evaluate", expression=a, returnByValue=True, awaitPromise=True)
    return (r.get("result") or {}).get("value")


MESSUNG = r"""(function () {
  var tabs = Array.prototype.slice.call(document.querySelectorAll('.ad-tab'));
  var ueber = tabs.filter(function (t) { return t.scrollWidth > t.clientWidth + 1; }).map(function (t) { return t.textContent; });
  var leiste = document.querySelector('.ad-tabs');
  var letzter = tabs[tabs.length - 1];
  if (letzter) letzter.scrollIntoView({ inline: 'end', block: 'nearest' });
  var r = letzter ? letzter.getBoundingClientRect() : { left: -1, right: 99999 };
  return { app: !document.getElementById('ad-app').classList.contains('hidden'), tabs: tabs.length,
    ueber: ueber, letzterSichtbar: r.left >= 0 && r.right <= window.innerWidth + 1,
    seiteRollt: document.documentElement.scrollWidth > window.innerWidth + 1,
    breite: window.innerWidth, leisteRollt: leiste.scrollWidth > leiste.clientWidth + 1,
    fehler: window.__fehler, sucheDa: !!document.getElementById('ad-pf-run'),
    treffer: document.querySelectorAll('[data-pf-wahl]').length, vfDa: !!document.getElementById('ad-vf-run') };
})()"""

with connect(ws, max_size=None) as sock:
    cdp(sock, "Page.enable")
    cdp(sock, "Runtime.enable")
    cdp(sock, "Network.enable")
    cdp(sock, "Network.setBlockedURLs", urls=["*appsforoffice.microsoft.com*"])
    for modus in ("lesen", "verfassen"):
        for breite in (320, 286):
            for thema in ("dark", "light"):
                print(f"\n{modus} · {breite} px · {thema}")
                cdp(sock, "Emulation.setDeviceMetricsOverride", width=breite, height=760, deviceScaleFactor=1, mobile=False)
                skr = cdp(sock, "Page.addScriptToEvaluateOnNewDocument",
                          source=VORLAUF.replace("__THEMA__", thema).replace("__MODUS__", modus))
                cdp(sock, "Page.navigate", url=BASIS + "/addin/taskpane.html?mv=1.3.0.0")
                time.sleep(4.5)
                if modus == "lesen":
                    js(sock, "document.querySelector('.ad-tab[data-tab=\"suche\"]').click()")
                    time.sleep(0.5)
                    js(sock, "document.getElementById('ad-pf-text') && (document.getElementById('ad-pf-text').value='Angebot');"
                             "document.getElementById('ad-pf-run') && document.getElementById('ad-pf-run').click()")
                    time.sleep(1.2)
                m = js(sock, MESSUNG) or {}
                if not m.get("app") or m.get("tabs") != 6:
                    print("ABBRUCH: Anwendung nicht gezeichnet (Messaufbau): %s" % m)
                    print(js(sock, "document.body.innerText.slice(0,400)"))
                    ende(2)
                check("Positivkontrolle: Anwendung mit sechs Reitern", True)
                check("kein Reitertext laeuft ueber seinen Knopf", not m.get("ueber"), str(m.get("ueber")))
                check("letzter Reiter erreichbar (Leiste rollt: %s)" % m.get("leisteRollt"), m.get("letzterSichtbar"))
                if modus == "lesen":
                    check("Suche mit Treffern gezeichnet", m.get("sucheDa") and m.get("treffer") == 6, str(m.get("treffer")))
                else:
                    check("Verfassen-Modus gezeichnet", m.get("vfDa"))
                check("Seite rollt nicht seitlich", not m.get("seiteRollt"))
                check("keine Skriptfehler", not m.get("fehler"), str(m.get("fehler"))[:200])
                js(sock, "window.scrollTo(0,0); var l=document.querySelector('.ad-tabs'); l && (l.scrollLeft=0)")
                hoehe = int(js(sock, "Math.min(document.documentElement.scrollHeight, 2400)") or 760)
                cdp(sock, "Emulation.setDeviceMetricsOverride", width=breite, height=hoehe, deviceScaleFactor=1, mobile=False)
                time.sleep(0.4)
                b = cdp(sock, "Page.captureScreenshot", format="png")
                (BILDER / f"addin-postfach-{modus}-{breite}-{thema}.png").write_bytes(base64.b64decode(b.get("data", "")))
                cdp(sock, "Page.removeScriptToEvaluateOnNewDocument", identifier=skr.get("identifier"))
ende(1 if _fail else 0)
