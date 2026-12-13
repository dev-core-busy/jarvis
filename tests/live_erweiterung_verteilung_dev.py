#!/usr/bin/env python3
"""Durchstich auf DEV: Jira-Erweiterung zentral verteilen (Chrome und Edge).

Im echten Chrome geklickt, mit echtem Dienst und echtem Root-Broker:
  - Vorher aus: beide Adressen 404 (sonst Exit 2 – ein eingeschalteter Server wird
    nicht angefasst);
  - Schalter ein, Adresse eintragen, Speichern mit Einmal-Code: Status mit Version,
    Eintrag fuer die Gruppenrichtlinie sichtbar;
  - updates.xml und jira.crx ohne Anmeldung; Kennung und Pruefsumme aus dem PAKET
    nachgerechnet, Kennung in den zugelassenen Rueckkehr-Adressen des IdP;
  - Schalter "Gruppenrichtlinie ist aktiv": die Anleitung /jira-addon sagt "schon
    installiert", nach dem Ausschalten der Verteilung wieder der Handweg;
  - bauen darf nur der Dienst: aus dieser Probe abgewiesen;
  - Schalter aus: beide Adressen wieder 404.
Der Signaturschluessel bleibt danach liegen (er wird nie geloescht, die Kennung haengt an ihm).

Aufruf (root, auf DEV); HALTEN = Sekunden, die es eingeschaltet bleibt (fuer eine
Messung von einem Arbeitsplatz aus):
    python3 tests/live_mit_brokercode.py tests/live_erweiterung_verteilung_dev.py <benutzer> <https-adresse> [HALTEN]
Exit 0 = gehalten, 1 = Befund, 2 = konnte nicht laufen. Bilder ins HOME: addonv-<thema>.png.
"""
import asyncio
import base64
import hashlib
import io
import json
import os
import re
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile

sys.path.insert(0, "/opt/jarvis")
sys.path.insert(0, "/opt/jarvis/tests/lib")
_KTX = ssl._create_unverified_context()
HOME = os.path.expanduser("~")
_ok = _fail = 0
UPDATE, PAKET = "/erweiterung/jira/updates.xml", "/erweiterung/jira/jira.crx"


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
        with urllib.request.urlopen(req, context=_KTX, timeout=120) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def frei(pfad):
    """Abruf OHNE Anmeldung, wie ihn der Browser macht: (Status, Typ, Inhalt)."""
    try:
        with urllib.request.urlopen("https://127.0.0.1" + pfad, context=_KTX, timeout=60) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read()
    except urllib.error.HTTPError as e:
        return e.code, "", b""


def main(benutzer: str, adresse: str, halten: int) -> int:
    try:
        from websockets.sync.client import connect   # bringt der Dienst mit
        from backend import addon_verteilung, broker_client, main as M
        from zweifaktor_code import MARKE_IM_BROKER, code_quelle
    except Exception as e:  # noqa: BLE001
        print(f"ABBRUCH: {e}")
        return 2
    auth = M._get_user_auth_state(benutzer)
    if not auth.get("totp_enabled"):
        print("ABBRUCH: das Konto hat keine 2FA – ohne Code keine Admin-Sitzung")
        return 2
    neuer_code = code_quelle(auth.get("totp_secret"))
    # Der Freigabe-Code gehoert dem BROKER, nicht dem Konto
    broker_code = code_quelle(MARKE_IM_BROKER)
    tok = M.generate_token(benutzer)
    st, r = api(tok, "POST", "/api/admin/erhoehen", {"code": neuer_code()})
    if st != 200 or not r.get("erhoeht"):
        print(f"ABBRUCH: Erhoehung gelang nicht -> {st} {str(r)[:200]}")
        return 2
    st, vor = api(tok, "GET", "/api/broker/erweiterung/status")
    if st != 200 or vor.get("an"):
        print(f"ABBRUCH: Status {st}, an={vor.get('an')} – nur ein ausgeschalteter Stand wird gemessen")
        return 2
    check("vorher aus: beide Adressen 404", frei(UPDATE)[0] == 404 and frei(PAKET)[0] == 404)

    st, cfg = api(tok, "GET", "/api/skills/jira/config")
    cfg = cfg.get("config", cfg) if st == 200 else {}
    aktiv_vor = cfg.get(addon_verteilung.FELD_AKTIV) or ""
    port, prof = 9391, os.path.join(HOME, ".chrome-addonv")
    subprocess.run(["rm", "-rf", prof], check=False)
    log = open(os.path.join(HOME, "chrome-addonv.log"), "w")
    p = subprocess.Popen(["google-chrome", "--headless=new", f"--remote-debugging-port={port}",
                          f"--user-data-dir={prof}", "--ignore-certificate-errors", "--no-sandbox",
                          "--remote-allow-origins=*", "--window-size=1400,1000", "--no-first-run",
                          "about:blank"], stdout=log, stderr=log)
    time.sleep(6)
    tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json"))
    ws = connect([t for t in tabs if t["type"] == "page"][0]["webSocketDebuggerUrl"],
                 max_size=None, compression=None)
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
        # Die Karte ist hoeher als ein uebliches Fenster und liegt in einem eigenen Rollbereich
        cmd("Emulation.setDeviceMetricsOverride", {"width": 1300, "height": 2400, "deviceScaleFactor": 1, "mobile": False})
        time.sleep(0.4)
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

    def warte(code, s=60):
        for _ in range(s * 2):
            w = js(code)
            if w:
                return w
            time.sleep(0.5)
        return None

    def oeffnen(thema):
        cmd("Page.navigate", {"url": "https://127.0.0.1/api/health"})
        time.sleep(2)
        js("localStorage.clear(); localStorage.setItem('jarvis_token', %s); localStorage.setItem('jarvis_user', %s);"
           "localStorage.setItem('jarvis_theme', %s); localStorage.setItem('jarvis_lang','de'); true"
           % (json.dumps(tok), json.dumps(benutzer), json.dumps(thema)))
        cmd("Page.navigate", {"url": "https://127.0.0.1/portal"})
        if not warte("(localStorage.getItem('jarvis_token')||'').indexOf('JCS1.')===0", 30):
            return False
        js("fetch('/api/admin/erhoehen',{method:'POST',headers:{'Content-Type':'application/json',"
           "'Authorization':'Bearer '+JarvisSitzung.token()},body:JSON.stringify({code:%s})}).then(r=>r.status)"
           % json.dumps(neuer_code()))
        cmd("Page.navigate", {"url": "https://127.0.0.1/settings"})
        time.sleep(6)
        if not warte("(function(){var r=document.getElementById('settings-tab-btn-jira');"
                     "if(!r||r.offsetParent===null)return false;r.click();return true;})()", 30):
            return False
        time.sleep(2)
        js("(function(){"
           "var b=document.getElementById('ji-sect-share-body');"
           "if(b&&b.style.display==='none')document.getElementById('ji-sect-share-hdr').click();})()")
        return warte("(function(){var c=document.getElementById('addonv-an');"
                     "return !!c&&!c.disabled&&document.getElementById('addonv-status').offsetParent!==null;})()", 30)

    def anleitung(thema):
        """/jira-addon oeffnen: [Kasten "schon installiert" sichtbar, Handweg offen, Ueberschrift]."""
        js("localStorage.setItem('jarvis_theme', %s)" % json.dumps(thema))
        cmd("Page.navigate", {"url": "https://127.0.0.1/jira-addon"})
        time.sleep(5)
        js("document.getElementById('ja-sect-plugin').open=true")
        return js("[document.getElementById('ja-zentral').offsetParent!==null,"
                  "document.getElementById('ja-hand').open,document.getElementById('ja-use-h').textContent]")

    cmd("Runtime.enable")
    cmd("Page.enable")
    try:
        if not oeffnen("dark"):
            print("ABBRUCH: die Karte ist nicht sichtbar geworden: "
                  + str(js("location.pathname+' '+!!window.AddonVerteilung+' '+!!document.getElementById('addonv')")))
            return 2
        check("Karte sichtbar, steht auf aus", not js("document.getElementById('addonv-an').checked"))
        check("aus: Schritte fuer die AD-Administration sichtbar, mit Hinweis",
              js("document.getElementById('addonv-schritte').offsetParent!==null&&"
                 "document.getElementById('addonv-wert-hinweis').textContent.length>20"))
        bild("addonv-aus.png", "#addonv")
        js("document.getElementById('addonv-an').click()")
        check("Schalter ein zeigt das Formular, noch nichts eingeschaltet",
              js("document.getElementById('addonv-form').offsetParent!==null") and frei(UPDATE)[0] == 404)
        js("window.prompt=function(){return %s;};document.getElementById('addonv-basis').value=%s;"
           "document.getElementById('addonv-speichern').click();" % (json.dumps(broker_code()), json.dumps(adresse)))
        wert = warte("document.getElementById('addonv-gpo-block').offsetParent!==null&&"
                     "!document.getElementById('addonv-speichern').disabled&&document.getElementById('addonv-wert').value", 180)
        print("  ·    Meldung: " + str(js("document.getElementById('addonv-result').textContent")))
        print("  ·    Status:  " + str(js("document.getElementById('addonv-status').textContent")))
        check("Eintrag fuer die Gruppenrichtlinie", bool(re.fullmatch(
            r"[a-p]{32};" + re.escape(adresse.rstrip("/") + UPDATE), wert or "")), str(wert))
        kennung = (wert or "").split(";")[0]
        bild("addonv-dark.png", "#addonv")

        s1, t1, xml = frei(UPDATE)
        s2, t2, crx = frei(PAKET)
        check("beide Adressen ohne Anmeldung, richtiger Typ",
              s1 == 200 and s2 == 200 and "xml" in t1 and t2 == "application/x-chrome-extension", f"{s1} {t1} {s2} {t2}")
        check("Auskunft nennt Kennung und Pruefsumme genau dieses Pakets",
              bool(kennung) and kennung.encode() in xml and hashlib.sha256(crx).hexdigest().encode() in xml)
        ab = crx.find(b"PK\x03\x04")
        man = json.loads(zipfile.ZipFile(io.BytesIO(crx[ab:])).read("manifest.json")) if ab > 0 else {}
        print(f"  ·    Paket: Version {man.get('version')}, {len(crx)} Byte, Rechte {man.get('host_permissions')}")
        check("Manifest: eigene Update-Adresse, kein fester Schluessel",
              man.get("update_url") == adresse.rstrip("/") + UPDATE and "key" not in man, str(man.get("update_url")))
        check("Anmeldung ueber das Firmenkonto laesst diese Kennung zu", kennung in addon_verteilung.kennungen())
        b = asyncio.run(broker_client.call("broker.erweiterung_bauen",
                                           {"marke": "Probe", "akzent": "", "symbole": {}}, user=benutzer, timeout=60))
        check("bauen aus einem fremden Prozess abgewiesen", not b.get("ok"), str(b)[:150])
        check("… und das Paket ist unveraendert", frei(PAKET)[2] == crx)
        if halten:
            print(f"@@AN@@ {halten} s", flush=True)
            time.sleep(halten)
        if oeffnen("light"):
            check("heller Stand: neu geladen weiter an", js("document.getElementById('addonv-an').checked"))
            js("document.getElementById('addonv-gpo').click()")
            gpo = warte("(function(){var c=document.getElementById('addonv-gpo');"
                        "return c.checked&&!c.disabled&&document.getElementById('addonv-gpo-result').textContent;})()", 30)
            check("Schalter 'Gruppenrichtlinie ist aktiv' gespeichert", bool(gpo) and "Gespeichert" in gpo,
                  str(js("document.getElementById('addonv-gpo-result').textContent")))
            bild("addonv-light.png", "#addonv")
            lage = anleitung("light")
            check("Anleitung: schon installiert, Handweg zugeklappt", lage == [True, False, "2. Benutzen"], str(lage))
        if not oeffnen("dark"):
            print("ABBRUCH: die Karte liess sich nicht wieder oeffnen")
            return 2
        js("window.confirm=function(){return true;};document.getElementById('addonv-an').click()")
        warte("!document.getElementById('addonv-an').checked&&!document.getElementById('addonv-an').disabled", 60)
        time.sleep(1)
        check("ausgeschaltet: beide Adressen 404", frei(UPDATE)[0] == 404 and frei(PAKET)[0] == 404)
        st, nach = api(tok, "GET", "/api/broker/erweiterung/status")
        lage = anleitung("dark")
        check("Anleitung nach dem Ausschalten: Handweg", lage == [False, True, "4. Benutzen"], str(lage))
        check("Kennung bleibt erhalten", nach.get("kennung") == kennung and not nach.get("an"), str(nach)[:200])
    finally:
        try:
            ws.close()
        finally:
            p.terminate()
        print("  ·    Merker zurueckgestellt:", api(tok, "POST", "/api/skills/jira/config",
                                                     {addon_verteilung.FELD_AKTIV: aktiv_vor}))
        if api(tok, "GET", "/api/broker/erweiterung/status")[1].get("an"):
            print("  ! noch an – wird ausgeschaltet", api(tok, "POST", "/api/broker/erweiterung", {"aktion": "aus"})[0])
    print(f"\nErgebnis: {_ok} OK, {_fail} FAIL")
    return 1 if _fail else 0


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 0))
