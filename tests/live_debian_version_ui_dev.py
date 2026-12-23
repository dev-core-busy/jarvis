#!/usr/bin/env python3
"""Optische Abnahme (DEV, echtes Chrome): Gruppe "Debian-Version".

KI & System -> "Paket-Updates und Integritaet" -> "Debian-Version" (seit 2026-12-23).
jsdom rechnet kein Layout (tests/test_debian_version_ui.js misst das Verhalten) – ob die
Punkte lesbar untereinander stehen und nichts herausragt, sieht nur ein Browser.

Gemessen je Thema (dunkel/hell), mit dem ECHTEN Klickweg:
  - Positivkontrolle: Container und Gruppe lassen sich aufklappen, der Status steht da
    (sonst Exit 2);
  - "Jetzt pruefen" liefert Punkte, jeder mit Text und sichtbarem Farbpunkt;
  - nichts ragt rechts aus der Gruppe, kein Platzhalter und kein roher Schluessel im Text;
  - der Upgrade-Knopf ist gesperrt, der Grund steht darunter.
Aendert am Server nichts. Bilder ins HOME: debian-version-<thema>.png.

    python3 tests/live_mit_brokercode.py tests/live_debian_version_ui_dev.py <benutzer>
                                                               (root, auf DEV)
Exit 0 = gehalten, 1 = Befund, 2 = konnte nicht laufen.
"""
import base64
import json
import os
import ssl
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, "/opt/jarvis")
sys.path.insert(0, "/opt/jarvis/tests/lib")
_KTX = ssl._create_unverified_context()
HOME = os.path.expanduser("~")
_ok = _fail = 0


def check(text, bed, info=""):
    global _ok, _fail
    if bed:
        _ok += 1
        print("  OK   " + text)
    else:
        _fail += 1
        print("  FAIL " + text + (f"  [{info}]" if info else ""))


def api(tok, methode, pfad, rumpf=None):
    daten = json.dumps(rumpf).encode() if rumpf is not None else None
    req = urllib.request.Request("https://127.0.0.1" + pfad, data=daten, method=methode,
                                 headers={"Authorization": "Bearer " + tok,
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, context=_KTX, timeout=60) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def main(benutzer: str) -> int:
    try:
        # websockets steht in requirements.lock; websocket-client fehlt auf DEV seit dem Code-Schutz
        from websockets.sync.client import connect
        from backend import main as M
        from zweifaktor_code import code_quelle
    except Exception as e:  # noqa: BLE001
        print(f"ABBRUCH: {e}")
        return 2
    auth = M._get_user_auth_state(benutzer)
    if not auth.get("totp_enabled"):
        print(f"ABBRUCH: Konto {benutzer} hat keine 2FA – ohne Code keine Admin-Sitzung")
        return 2
    neuer_code = code_quelle(auth.get("totp_secret"))
    tok = M.generate_token(benutzer)
    st, r = api(tok, "POST", "/api/admin/erhoehen", {"code": neuer_code()})
    if st != 200 or not r.get("erhoeht"):
        print(f"ABBRUCH: Erhoehung gelang nicht -> {st} {str(r)[:200]}")
        return 2
    port, prof = 9374, os.path.join(HOME, ".chrome-debian-version")
    subprocess.run(["rm", "-rf", prof], check=False)
    log = open(os.path.join(HOME, "chrome-debian-version.log"), "w")
    p = subprocess.Popen(["google-chrome", "--headless=new", f"--remote-debugging-port={port}",
                          f"--user-data-dir={prof}", "--ignore-certificate-errors", "--no-sandbox",
                          "--remote-allow-origins=*", "--window-size=1400,1000", "--no-first-run",
                          "about:blank"], stdout=log, stderr=log)
    time.sleep(6)
    tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json"))
    ws = connect([t for t in tabs if t["type"] == "page"][0]["webSocketDebuggerUrl"], max_size=None)
    n = [0]

    def cmd(m, params=None):
        n[0] += 1
        ws.send(json.dumps({"id": n[0], "method": m, "params": params or {}}))
        while True:
            d = json.loads(ws.recv())
            if d.get("id") == n[0]:
                return d.get("result", {})

    def js(code):
        r = cmd("Runtime.evaluate", {"expression": code, "returnByValue": True, "awaitPromise": True})
        return (r.get("result") or {}).get("value")

    def bild(name, sel):
        r = js("(function(){var e=document.querySelector(%s);if(!e)return null;e.scrollIntoView({block:'center'});"
               "var b=e.getBoundingClientRect();return {x:b.left+scrollX,y:b.top+scrollY,w:b.width,h:b.height};})()"
               % json.dumps(sel))
        if not r:
            return
        time.sleep(0.4)
        d = cmd("Page.captureScreenshot", {"format": "png", "clip": {
            "x": max(0, r["x"] - 10), "y": max(0, r["y"] - 10), "width": r["w"] + 20,
            "height": r["h"] + 20, "scale": 1}}).get("data", "")
        with open(os.path.join(HOME, name), "wb") as fh:
            fh.write(base64.b64decode(d))

    cmd("Runtime.enable")
    cmd("Page.enable")
    try:
        for thema in ("dark", "light"):
            print(f"\n── Thema {thema}")
            # Anmeldung wie live_agent_keys_ui_dev.py: Token ablegen, /portal
            # stellt es auf das HttpOnly-Cookie um (BSI H4)
            cmd("Page.navigate", {"url": "https://127.0.0.1/api/health"})
            time.sleep(2)
            js("localStorage.clear(); localStorage.setItem('jarvis_token', %s);"
               "localStorage.setItem('jarvis_user', %s); localStorage.setItem('jarvis_theme', %s);"
               "localStorage.setItem('jarvis_lang','de'); true"
               % (json.dumps(tok), json.dumps(benutzer), json.dumps(thema)))
            cmd("Page.navigate", {"url": "https://127.0.0.1/portal"})
            for _ in range(30):
                if js("(localStorage.getItem('jarvis_token')||'').indexOf('JCS1.')===0"):
                    break
                time.sleep(1)
            else:
                print("ABBRUCH: Sitzung wurde nicht auf das Cookie umgestellt")
                return 2
            # Die Cookie-Sitzung ist eine neue Sitzung: eigene Erhoehung (Zahnrad)
            erh = js("fetch('/api/admin/erhoehen',{method:'POST',headers:{'Content-Type':'application/json',"
                     "'Authorization':'Bearer '+(window.JarvisSitzung?JarvisSitzung.token():localStorage.getItem('jarvis_token'))},"
                     "body:JSON.stringify({code:%s})}).then(r=>r.status)" % json.dumps(neuer_code()))
            cmd("Page.navigate", {"url": "https://127.0.0.1/settings"})
            time.sleep(6)
            for teil in ("prof-sect-pakete", "prof-sub-dv"):
                js("(function(){var b=document.getElementById('%s-body');"
                   "if(b&&b.style.display==='none')document.getElementById('%s-hdr').click();})()" % (teil, teil))
                time.sleep(1)
            time.sleep(2)
            da = js("(function(){var s=document.getElementById('dv-status');return s&&s.offsetParent!==null?s.textContent:'';})()")
            if "Debian" not in (da or ""):
                print(f"ABBRUCH: Gruppe nicht sichtbar oder ohne Status (erhoeht: {erh}): {da!r}")
                return 2
            check("Status nennt laufende und naechste Version", da.count("Debian ") >= 2, da)
            js("document.getElementById('dv-pruefen').click()")
            for _ in range(60):
                time.sleep(1)
                if js("!document.querySelector('#dv-result .jv-pkg-spin')"):
                    break
            m = js("""(function(){
              var g=document.getElementById('debian-version'), gr=g.getBoundingClientRect();
              var z=[...document.querySelectorAll('#dv-punkte > [data-punkt]')].map(function(e){
                var r=e.getBoundingClientRect(), p=e.querySelector('.jv-punkt'), pr=p.getBoundingClientRect();
                return {id:e.dataset.punkt, h:r.height, text:e.textContent, punkt:pr.width>4&&pr.height>4,
                        farbe:getComputedStyle(p).backgroundColor, unten:r.bottom, oben:r.top};});
              var raus=[...g.querySelectorAll('*')].filter(function(e){var r=e.getBoundingClientRect();
                return r.width>0&&r.right>gr.right+1;}).map(function(e){return e.id||e.className;});
              var up=document.getElementById('dv-upgrade'), ge=document.getElementById('dv-gesperrt');
              return {z:z, raus:raus, text:g.textContent, gesperrt:up.disabled, upText:up.textContent,
                      grund:ge.offsetParent!==null&&ge.getBoundingClientRect().height>0?ge.textContent:'',
                      ergebnis:document.getElementById('dv-result').textContent};})()""") or {}
            z = m.get("z") or []
            check("Pruefen liefert die Punkte", len(z) >= 10, m.get("ergebnis"))
            check("jeder Punkt mit Text und sichtbarer Farbe", z and all(p["punkt"] and p["h"] > 8 and len(p["text"]) > 25
                  and p["farbe"] not in ("rgba(0, 0, 0, 0)", "") for p in z), [p["id"] for p in z if not p["punkt"]])
            check("Punkte stehen untereinander", all(b["oben"] >= a["unten"] - 1 for a, b in zip(z, z[1:])))
            check("nichts ragt heraus", not m.get("raus"), m.get("raus"))
            check("kein Platzhalter, kein roher Schluessel", "{" not in m.get("text", "{") and "dv." not in m.get("text", "dv."))
            check("Upgrade gesperrt, Ziel und Grund sichtbar", m.get("gesperrt") is True and "14" in m.get("upText", "") and len(m.get("grund", "")) > 20,
                  (m.get("upText"), m.get("grund")))
            bild(f"debian-version-{thema}.png", "#debian-version")
    finally:
        try:
            ws.close()
        finally:
            p.terminate()
    print(f"\nErgebnis: {_ok} OK, {_fail} FAIL")
    return 1 if _fail else 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
