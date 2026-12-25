#!/usr/bin/env python3
"""Abnahme im ECHTEN Chrome auf DEV: Quellenliste und Schalter im Chat.

Echte Frage ueber die Oberflaeche -> Antwort traegt Marke und Liste, der Link
oeffnet die Datei (mit Anmeldung), kein Marken- oder Standrest; danach der
Schalter "Quellen immer angeben" im Zahnrad -> Server fuehrt ihn. Bilder nach
~/quellen_ui_*.png (0700-Home des Dienstbenutzers).

AUFRAEUMEN: eigener Chat wird geloescht, der Schalter steht danach wie vorgefunden.

Aufruf auf DEV: bash deploy/als_dienst.sh -E FRAGE="..." venv/bin/python tests/live_quellen_ui_dev.py
"""
import base64
import json
import os
import re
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



FRAGE = os.environ.get("FRAGE") or "Was steht in der Wissensdatenbank zur Datensicherung? Kurz in drei Saetzen."
st, vor = api("GET", "/api/chat/quellen")
if st != 200 or not isinstance(vor.get("an"), bool):
    print("ABBRUCH: Einstellung nicht lesbar (%s %s)" % (st, vor))
    sys.exit(2)
api("PUT", "/api/chat/quellen", {"an": True})
st, d = api("POST", "/api/chat/sessions", {"title": "Probe Quellen"})
if st != 200 or not (d.get("session") or {}).get("id"):
    print("ABBRUCH: Sitzung nicht angelegt (%s %s)" % (st, d))
    sys.exit(2)
SID_A = d["session"]["id"]
PROF = tempfile.mkdtemp(prefix="chrome-qu-", dir=os.environ.get("HOME") or None)
PORT = 9379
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
    api("DELETE", "/api/chat/sessions/" + SID_A)
    api("PUT", "/api/chat/quellen", {"an": vor["an"]})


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

    def klick(x, y):
        for typ in ("mouseMoved", "mousePressed", "mouseReleased"):
            cmd("Input.dispatchMouseEvent", {"type": typ, "x": x, "y": y,
                                             "button": "left", "clickCount": 1})

    def mitte(ausdruck):
        r = js("(function(){var e=%s; if(!e) return null; var b=e.getBoundingClientRect();"
               "return [b.left+b.width/2, b.top+b.height/2, b.width, b.height];})()" % ausdruck)
        return r if isinstance(r, list) and r[2] > 0 and r[3] > 0 else None

    def bild(name):
        with open(os.path.expanduser("~/quellen_ui_%s.png" % name), "wb") as f:
            f.write(base64.b64decode(cmd("Page.captureScreenshot", {"format": "png"})["data"]))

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
    if not warte("!!document.querySelector('#cs-list .cs-item[data-sid=%s]')" % json.dumps(SID_A), 25):
        print("ABBRUCH: Chat nicht geladen", js("location.pathname"))
        aufraeumen()
        sys.exit(2)
    js("document.querySelector('#cs-list .cs-item[data-sid=\"%s\"]').click()" % SID_A)
    time.sleep(2)

    print("\n=== 1. Schalter ===")
    js("document.getElementById('cs-settings').click()")
    check("Dialog offen, Schalter an und bedienbar", warte(
        "!document.getElementById('chat-settings-modal').classList.contains('hidden')"
        " && document.getElementById('chs-quellen').checked && !document.getElementById('chs-quellen').disabled"))
    time.sleep(0.6)
    js("document.getElementById('chs-quellen').scrollIntoView({block:'center'})")
    bild("dialog")
    m = mitte("document.querySelector('.chs-schalter .toggle-slider')")
    check("Schalter ist sichtbar", bool(m), str(m))
    klick(m[0], m[1]) if m else None
    check("Klick schaltet aus", js("document.getElementById('chs-quellen').checked") is False)
    js("document.getElementById('btn-chat-settings-save').click()")
    time.sleep(2)
    check("Server fuehrt 'aus'", api("GET", "/api/chat/quellen")[1].get("an") is False)
    api("PUT", "/api/chat/quellen", {"an": True})
    js("var c=document.querySelector('#chat-settings-modal:not(.hidden) .modal-close');if(c)c.click()")

    print("\n=== 2. Antwort mit Quellen ===")
    js("(function(){var e=document.getElementById('msg-input');e.focus();e.value=%s;"
       "e.dispatchEvent(new Event('input',{bubbles:true}));document.getElementById('btn-send').click();})()" % json.dumps(FRAGE))
    da = warte("Array.from(document.querySelectorAll('a[href*=\"file_raw\"]')).length>0", 200)
    time.sleep(3)
    js("var l=document.querySelectorAll('a[href*=\"file_raw\"]');if(l.length)l[l.length-1].scrollIntoView({block:'center'})")
    time.sleep(0.5)
    bild("antwort")
    text = js("document.body.innerText") or ""
    check("Quellenliste mit Link steht unter der Antwort", da, text[-600:])
    check("Beschriftung 'Quellen'", re.search(r"\n\u2063?(?:Quellen|Durchsuchte Quellen)", text) is not None)
    check("keine rohe Marke, kein Stand", "[#" not in text and "QUELLENSTAND" not in text)
    ruf = js("(async()=>{var a=document.querySelector('a[href*=\"file_raw\"]');"
             "if(!a)return null;var r=await fetch(a.href);return [r.status,a.target,a.textContent];})()")
    check("der Link liefert die Datei", isinstance(ruf, list) and ruf[0] == 200, str(ruf))
    check("keine JavaScript-Fehler", not js("window.__fehler"), str(js("window.__fehler")))
except Exception as e:  # noqa: BLE001
    fail += 1
    print("  FAIL Abbruch: %s: %s" % (type(e).__name__, e))
finally:
    aufraeumen()
print("\nErgebnis: %d OK, %d FAIL" % (ok, fail))
sys.exit(1 if fail else 0)
