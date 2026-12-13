#!/usr/bin/env python3
"""Abnahme im ECHTEN Chrome auf DEV: bleibt die Denktiefe je Chat beim Wechsel?

Gemeldet 2026-12-13: "die Denktiefe wird nicht pro Chat gespeichert, sie setzt
sich nach jedem Konversationswechsel auf den Vorgabewert zurueck."

Die Einheiten- und Endpunkt-Waechter (test_denktiefe_chat*.py/.js,
live_denktiefe_chat_dev.py) messen Modul und Server getrennt. Diese Probe misst
die KETTE auf der ausgelieferten Seite: echte Auswahl im Pulldown -> PUT an den
Server -> Wechsel in einen anderen Chat -> Rueckwechsel -> steht die Wahl noch?
Und nach einem Neuladen der Seite (dann kommt sie nur noch vom Server).

Gewaehlt wird per Mausklick auf Feld und Option (echtes `change` des
Browsers, kein synthetisches Ereignis). Gewechselt wird per Klick auf den
Eintrag in der Seitenleiste – derselbe Weg wie beim Benutzer.

AUFRAEUMEN: die Probe legt zwei eigene Chats an und loescht sie am Ende; die
Denktiefe-Vorgabe des Kontos liest sie vorher und schreibt sie genau so zurueck.

Aufruf auf DEV (stellt Tokens aus, braucht den Hauptschluessel):
    bash /opt/jarvis/deploy/als_dienst.sh venv/bin/python tests/live_denktiefe_chat_ui_dev.py
"""
import json
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/opt/jarvis")
sys.argv = ["x"]
from backend.main import generate_token  # noqa: E402

BASIS = "https://127.0.0.1"
TOK = generate_token("jarvis")
_ctx = ssl.create_default_context()
_ctx.check_hostname = False
_ctx.verify_mode = ssl.CERT_NONE
ok = fail = 0


def check(name, cond, detail=""):
    global ok, fail
    if not isinstance(name, str):
        print("ABBRUCH: check() falsch herum")
        sys.exit(2)
    if cond:
        ok += 1
        print("  OK   %s" % name)
    else:
        fail += 1
        print("  FAIL %s%s" % (name, (" – %s" % detail) if detail else ""))


def api(methode, pfad, rumpf=None):
    daten = json.dumps(rumpf).encode() if rumpf is not None else None
    anf = urllib.request.Request(BASIS + pfad, data=daten, method=methode, headers={
        "Authorization": "Bearer " + TOK, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(anf, context=_ctx, timeout=20) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except Exception:  # noqa: BLE001
            return e.code, {}


# ── Vorzustand + eigenes Material ────────────────────────────────────────────
st, vor = api("GET", "/api/chat/denktiefe")
if st != 200 or not vor.get("ok"):
    print("ABBRUCH: Vorgabe nicht lesbar (%s %s)" % (st, vor))
    sys.exit(2)
VORGABE_VORHER = vor.get("wert") or ""
# Die Probe braucht eine Vorgabe, die sich von der Wahl unterscheidet – sonst
# saehe ein Ruecksprung auf die Vorgabe wie Erfolg aus.
api("PUT", "/api/chat/denktiefe", {"wert": "low"})

eigene = []
for titel in ("Probe Denktiefe A", "Probe Denktiefe B"):
    st, d = api("POST", "/api/chat/sessions", {"title": titel})
    if st != 200 or not (d.get("session") or {}).get("id"):
        print("ABBRUCH: Sitzung nicht angelegt (%s %s)" % (st, d))
        sys.exit(2)
    eigene.append(d["session"]["id"])
SID_A, SID_B = eigene

PROF = tempfile.mkdtemp(prefix="chrome-dt-", dir=os.environ.get("HOME") or None)
PORT = 9371
p = subprocess.Popen(
    ["google-chrome", "--headless=new", f"--remote-debugging-port={PORT}",
     f"--user-data-dir={PROF}", "--ignore-certificate-errors", "--no-sandbox",
     "--disable-gpu", "--remote-allow-origins=*", "--window-size=1400,900",
     "--no-first-run", "about:blank"],
    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def aufraeumen():
    try:
        p.kill()
    except Exception:  # noqa: BLE001
        pass
    shutil.rmtree(PROF, ignore_errors=True)
    for sid in eigene:
        api("DELETE", "/api/chat/sessions/" + sid)
    api("PUT", "/api/chat/denktiefe", {"wert": VORGABE_VORHER})


try:
    time.sleep(6)
    try:
        tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json"))
    except Exception as e:  # noqa: BLE001
        print("ABBRUCH: kein CDP – %s" % e)
        print((p.stdout.read() if p.poll() is not None else "")[:800])
        aufraeumen()
        sys.exit(2)
    seiten = [t for t in tabs if t.get("type") == "page"]
    if not seiten:
        print("ABBRUCH: keine Seite im Browser")
        aufraeumen()
        sys.exit(2)
    try:
        from websockets.sync.client import connect
    except Exception:  # noqa: BLE001
        print("ABBRUCH: python-websockets fehlt im venv")
        aufraeumen()
        sys.exit(2)
    ws = connect(seiten[0]["webSocketDebuggerUrl"], max_size=80 * 1024 * 1024)
    n = [0]
    ereignisse = []

    def cmd(m, params=None):
        n[0] += 1
        ws.send(json.dumps({"id": n[0], "method": m, "params": params or {}}))
        while True:
            d = json.loads(ws.recv(timeout=30))
            if d.get("id") == n[0]:
                return d.get("result", {})
            ereignisse.append(d)

    def js(code):
        r = cmd("Runtime.evaluate", {"expression": code, "returnByValue": True,
                                     "awaitPromise": True})
        if "exceptionDetails" in r:
            return {"__wurf": str(r["exceptionDetails"].get("exception", {})
                                  .get("description", ""))[:300]}
        return (r.get("result") or {}).get("value")

    def warte(ausdruck, frist=15.0):
        ende = time.time() + frist
        while time.time() < ende:
            if js(ausdruck) is True:
                return True
            time.sleep(0.25)
        return False

    def puts():
        """PUT-Anfragen an .../denktiefe, die der Browser abgeschickt hat."""
        return [e["params"]["request"]["url"] for e in ereignisse
                if e.get("method") == "Network.requestWillBeSent"
                and e["params"]["request"].get("method") == "PUT"
                and "/denktiefe" in e["params"]["request"]["url"]]

    def wechseln(sid):
        js("document.querySelector('#cs-list .cs-item[data-sid=\"%s\"]').click()" % sid)
        return warte("(function(){var a=document.querySelector('#cs-list .cs-item.active');"
                     "return !!a && a.dataset.sid===%s;})()" % json.dumps(sid))

    def klick(x, y):
        for typ in ("mouseMoved", "mousePressed", "mouseReleased"):
            cmd("Input.dispatchMouseEvent", {"type": typ, "x": x, "y": y,
                                             "button": "left", "clickCount": 1})

    def mitte(ausdruck):
        r = js("(function(){var e=%s; if(!e) return null; var b=e.getBoundingClientRect();"
               "return [b.left+b.width/2, b.top+b.height/2, b.width, b.height];})()" % ausdruck)
        return r if isinstance(r, list) and r[2] > 0 and r[3] > 0 else None

    def waehlen(wert):
        """Echte Mauswahl wie beim Benutzer: Feld anklicken, Option anklicken.

        Per Tastatur oeffnet die gestaltete Auswahl (base-select) nur ihr Menue,
        der Wert bleibt – eine Tastaturprobe misst hier also nichts (gesehen
        im ersten Lauf).
        """
        feld = mitte("document.getElementById('dt-wahl')")
        if not feld:
            return False
        klick(feld[0], feld[1])
        time.sleep(0.6)
        opt = mitte("document.querySelector('#dt-wahl option[value=%s]')" % json.dumps(wert))
        if not opt:
            return False
        klick(opt[0], opt[1])
        time.sleep(0.4)
        return js("document.getElementById('dt-wahl').value") == wert

    cmd("Page.enable")
    cmd("Network.enable")
    cmd("Runtime.enable")
    cmd("Page.addScriptToEvaluateOnNewDocument", {"source": (
        "localStorage.setItem('jarvis_token', %s);"
        "localStorage.setItem('jarvis_chat_sid_jarvis', %s);"
        "window.__fehler=[];window.addEventListener('error',function(e){"
        "window.__fehler.push(String(e.message))});"
        "window.addEventListener('unhandledrejection',function(e){"
        "window.__fehler.push(String(e.reason))});") % (json.dumps(TOK), json.dumps(SID_A))})
    cmd("Page.navigate", {"url": BASIS + "/chat"})

    print("\n=== 0. Positivkontrolle: Seite, Pulldown, eigene Chats ===")
    geladen = warte("location.pathname==='/chat' && !!window.JarvisDenktiefe"
                    " && !!document.querySelector('#cs-list .cs-item[data-sid=%s]')"
                    % json.dumps(SID_B), 25)
    check("/chat geladen, Modul da, Probe-Chat B in der Seitenleiste", geladen,
          str(js("location.pathname")))
    if not geladen:
        aufraeumen()
        sys.exit(2)
    check("Chat A ist aktiv", wechseln(SID_A))
    time.sleep(1.5)
    check("Pulldown zeigt in A die Vorgabe (Niedrig)",
          js("document.getElementById('dt-wahl').value") == "low",
          str(js("document.getElementById('dt-wahl').value")))

    print("\n=== 1. In A 'Hoch' waehlen ===")
    check("Wahl per Mausklick gesetzt", waehlen("high"),
          str(js("document.getElementById('dt-wahl').value")))
    time.sleep(1.5)
    gesendet = puts()
    check("Browser hat PUT .../sessions/A/denktiefe geschickt",
          any(("/sessions/%s/denktiefe" % SID_A) in u for u in gesendet), str(gesendet))
    st, d = api("GET", "/api/chat/sessions/" + SID_A)
    check("Server fuehrt fuer A 'high' (denktiefe_set)",
          d.get("denktiefe") == "high" and d.get("denktiefe_set") is True,
          str({k: d.get(k) for k in ("denktiefe", "denktiefe_set")}))

    print("\n=== 2. Wechsel A -> B -> A ===")
    check("nach B gewechselt", wechseln(SID_B))
    time.sleep(1.5)
    check("B zeigt die Vorgabe (Niedrig)",
          js("document.getElementById('dt-wahl').value") == "low",
          str(js("document.getElementById('dt-wahl').value")))
    check("zurueck nach A", wechseln(SID_A))
    time.sleep(1.5)
    check("A zeigt wieder 'Hoch'",
          js("document.getElementById('dt-wahl').value") == "high",
          str(js("document.getElementById('dt-wahl').value")))

    print("\n=== 3. Neu laden, A aktiv: Wahl kommt vom Server ===")
    cmd("Page.reload", {"ignoreCache": True})
    time.sleep(2)
    warte("!!document.querySelector('#cs-list .cs-item.active')", 25)
    wechseln(SID_A)
    time.sleep(1.5)
    check("A zeigt nach Neuladen 'Hoch'",
          js("document.getElementById('dt-wahl').value") == "high",
          str(js("document.getElementById('dt-wahl').value")))

    print("\n=== 4. Der gemeldete Fall: Speichern scheitert, dann Wechsel ===")
    # Nachgestellt wie auf ECHT (PUT ins Leere): der Browser haelt das PUT an
    # und laesst es scheitern – der Server bekommt es nie.
    cmd("Fetch.enable", {"patterns": [{"urlPattern": "*/api/chat/sessions/*/denktiefe",
                                       "requestStage": "Request"}]})
    vorher_n = len(ereignisse)
    check("Wahl 'Maximal' in A gesetzt", waehlen("max"),
          str(js("document.getElementById('dt-wahl').value")))
    angehalten = []
    ende = time.time() + 10
    while time.time() < ende and not angehalten:
        js("1")   # Ereignisse abholen
        angehalten = [e for e in ereignisse[vorher_n:] if e.get("method") == "Fetch.requestPaused"]
        time.sleep(0.2)
    check("Positivkontrolle: das PUT wurde angehalten", len(angehalten) == 1, str(len(angehalten)))
    for e in angehalten:
        cmd("Fetch.failRequest", {"requestId": e["params"]["requestId"], "errorReason": "Failed"})
    cmd("Fetch.disable")
    time.sleep(1.5)
    st, d = api("GET", "/api/chat/sessions/" + SID_A)
    check("Positivkontrolle: Server fuehrt fuer A weiter 'high'", d.get("denktiefe") == "high", str(d.get("denktiefe")))
    check("Zeile sagt 'nicht gespeichert'",
          js("!document.getElementById('dt-wahl-hinweis').hidden"
             " && document.getElementById('dt-wahl-box').classList.contains('ist-ungespeichert')") is True)
    check("nach B gewechselt", wechseln(SID_B))
    time.sleep(1.5)
    check("B: Vorgabe, kein Hinweis",
          js("document.getElementById('dt-wahl').value==='low'"
             " && document.getElementById('dt-wahl-hinweis').hidden") is True)
    check("zurueck nach A", wechseln(SID_A))
    time.sleep(2)
    check("⚠ A zeigt 'Maximal' (nicht den alten Serverstand)",
          js("document.getElementById('dt-wahl').value") == "max",
          str(js("document.getElementById('dt-wahl').value")))
    st, d = api("GET", "/api/chat/sessions/" + SID_A)
    check("beim Rueckwechsel nachgespeichert: Server fuehrt 'max'", d.get("denktiefe") == "max",
          str(d.get("denktiefe")))
    check("Hinweis wieder weg",
          js("document.getElementById('dt-wahl-hinweis').hidden"
             " && !document.getElementById('dt-wahl-box').classList.contains('ist-ungespeichert')") is True)

    print("\n=== 5. Keine Fehler in der Seite ===")
    f = js("window.__fehler")
    check("keine JS-Fehler", f in ([], None), str(f))
    ws.close()
finally:
    aufraeumen()

print("\nErgebnis: %d OK, %d FAIL" % (ok, fail))
sys.exit(1 if fail else 0)
