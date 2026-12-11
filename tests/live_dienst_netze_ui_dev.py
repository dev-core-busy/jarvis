#!/usr/bin/env python3
"""Abnahme im echten Chrome (DEV): "Erlaubte Netze fuer die Weboberflaeche" als Pills.

Gemeldet am 2026-12-10: "es fehlen die klickbaren pills wie bei 'erlaubte Netze
per SSH'" – die erste Fassung hatte ein freies Textfeld.

Gemessen je Thema (dunkel/hell), OHNE etwas zu speichern:
  - Positivkontrolle: Reiter Sicherheit, Abschnitt Fernzugang offen, Status
    geladen, beide Bloecke sichtbar (sonst Exit 2);
  - Vorschlaege stehen als Knoepfe da; eine Adresse ueber die Eingabezeile
    (ECHTER Klick auf "Hinzufuegen") wird zur Pill mit Muelleimer, die
    SSH-Netze erscheinen daneben als feste Pills ohne Muelleimer;
  - die Pills stehen in EINER umbrechenden Reihe und nichts ragt rechts aus dem
    Abschnitt (Layout, das jsdom nicht rechnet);
  - der Muelleimer entfernt die Pill wieder;
  - der Server-Stand der Dienst-Netze ist am Ende derselbe.
Bilder ins HOME: dienst-netze-<thema>.png.

Einstellungen braucht einen Administrator mit eigenem 2FA-Code (BSI M3):
    python3 tests/live_mit_brokercode.py tests/live_dienst_netze_ui_dev.py <benutzer>
                                                               (root, auf DEV)
Exit 0 = gehalten, 1 = Befund, 2 = konnte nicht laufen.
"""
import base64
import functools
import json
import os
import select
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
# ungepuffert, auch unter systemd-run --pipe (sonst ist ein Haenger nicht zu verorten)
print = functools.partial(print, flush=True)  # noqa: A001
PROBE = "192.0.2.10"           # Dokumentationsadresse, wird nie gespeichert
PROBE_NETZ = "192.0.2.0/24"    # Umfang "ihr Netz"
PILL = '#sec-dienst-netze-liste [data-dienst-weg="' + PROBE_NETZ + '"]'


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
        with urllib.request.urlopen(req, context=_KTX, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def dienst_stand(tok):
    st, d = api(tok, "GET", "/api/broker/ssh/status")
    return st, ({"netze": d.get("dienst_netze"), "modus": d.get("dienst_modus")} if st == 200 else d)


def main(benutzer: str) -> int:
    try:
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
    st, vorher = dienst_stand(tok)
    if st != 200:
        print(f"ABBRUCH: Status {st}: {str(vorher)[:200]}")
        return 2
    _, voll = api(tok, "GET", "/api/broker/ssh/status")
    ssh_netze = [x for x in str(voll.get("netze") or "").split() if x]

    # Chrome ueber --remote-debugging-pipe (fd 3 liest Befehle, fd 4 schreibt
    # Antworten, je Nachricht JSON + NUL): nur Standardbibliothek – im venv des
    # Dienstes gibt es kein websocket-Paket.
    prof = os.path.join(HOME, ".chrome-dienst-netze")
    subprocess.run(["rm", "-rf", prof], check=False)
    log = open(os.path.join(HOME, "chrome-dienst-netze.log"), "w")
    an_chrome_r, an_chrome_w = os.pipe()
    von_chrome_r, von_chrome_w = os.pipe()

    def _fds():
        os.dup2(an_chrome_r, 3)
        os.dup2(von_chrome_w, 4)

    p = subprocess.Popen(["google-chrome", "--headless=new", "--remote-debugging-pipe",
                          f"--user-data-dir={prof}", "--ignore-certificate-errors", "--no-sandbox",
                          "--window-size=1400,1000", "--no-first-run", "--disable-gpu",
                          "--disable-dev-shm-usage", "about:blank"],
                         stdout=log, stderr=log, pass_fds=(3, 4), preexec_fn=_fds)
    os.close(an_chrome_r)
    os.close(von_chrome_w)
    puffer = bytearray()
    n = [0]

    def _lesen(was):
        frist = time.time() + 60
        while b"\0" not in puffer:
            rest = frist - time.time()
            if rest <= 0 or not select.select([von_chrome_r], [], [], rest)[0]:
                raise RuntimeError(f"Chrome antwortet nicht auf {was}")
            teil = os.read(von_chrome_r, 65536)
            if not teil:
                raise RuntimeError("Chrome hat die Leitung geschlossen")
            puffer.extend(teil)
        i = puffer.index(b"\0")
        roh = bytes(puffer[:i])
        del puffer[:i + 1]
        return json.loads(roh)

    def cmd(m, params=None, sitzung=None):
        n[0] += 1
        nachricht = {"id": n[0], "method": m, "params": params or {}}
        if sitzung or ziel_sitzung[0]:
            nachricht["sessionId"] = sitzung or ziel_sitzung[0]
        os.write(an_chrome_w, json.dumps(nachricht).encode() + b"\0")
        while True:
            d = _lesen(m)
            if d.get("id") == n[0]:
                return d.get("result", {})

    # Ueber die Leitung spricht man den BROWSER an – die Seite erst nach Anbinden
    ziel_sitzung = [None]
    time.sleep(3)
    ziele = cmd("Target.getTargets").get("targetInfos", [])
    seite = [t for t in ziele if t.get("type") == "page"]
    if not seite:
        print("ABBRUCH: Chrome ohne Seite")
        p.terminate()
        return 2
    ziel_sitzung[0] = cmd("Target.attachToTarget", {"targetId": seite[0]["targetId"], "flatten": True}).get("sessionId")

    def js(code):
        r = cmd("Runtime.evaluate", {"expression": code, "returnByValue": True, "awaitPromise": True})
        return (r.get("result") or {}).get("value")

    def klick(sel):
        """ECHTER Mausklick (Input.dispatchMouseEvent) in die Mitte des Elements."""
        b = js("(function(){var e=document.querySelector(%s);if(!e)return null;e.scrollIntoView({block:'center'});"
               "var r=e.getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2};})()" % json.dumps(sel))
        if not b:
            return False
        time.sleep(0.3)
        for art in ("mousePressed", "mouseReleased"):
            cmd("Input.dispatchMouseEvent", {"type": art, "x": b["x"], "y": b["y"], "button": "left", "clickCount": 1})
        time.sleep(0.4)
        return True

    def bild(name, sel_von):
        """Sichtfenster, nachdem der Block oben steht. Ein clip-Ausschnitt der
        ganzen Einstellungsseite blieb ueber die Leitung unbeantwortet (DEV
        2026-12-10, dreimal 60 s); das Sichtfenster kommt sofort."""
        js("(function(){var a=document.querySelector(%s);if(a)a.scrollIntoView({block:'start'});})()"
           % json.dumps(sel_von))
        time.sleep(0.6)
        cmd("Page.bringToFront")
        d = cmd("Page.captureScreenshot", {"format": "png"}).get("data", "")
        with open(os.path.join(HOME, name), "wb") as fh:
            fh.write(base64.b64decode(d))
        return bool(d)

    cmd("Runtime.enable")
    cmd("Page.enable")
    try:
        for thema in ("dark", "light"):
            print(f"\n── Thema {thema}")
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
            js("fetch('/api/admin/erhoehen',{method:'POST',headers:{'Content-Type':'application/json',"
               "'Authorization':'Bearer '+(window.JarvisSitzung?JarvisSitzung.token():localStorage.getItem('jarvis_token'))},"
               "body:JSON.stringify({code:%s})}).then(r=>r.status)" % json.dumps(neuer_code()))
            cmd("Page.navigate", {"url": "https://127.0.0.1/settings"})
            time.sleep(6)
            js("(function(){var t=document.querySelector('[data-settings-tab=\"security\"]');if(t)t.click();})()")
            time.sleep(3)
            js("(function(){var b=document.getElementById('sec-sect-ssh-body');"
               "if(b&&getComputedStyle(b).display==='none')document.getElementById('sec-sect-ssh-hdr').click();})()")
            # Seit 2026-12-11 liegen beide Netz-Bloecke in eigenen Unter-Containern
            # (details.sec-sub, Vorgabe zu) – aufklappen wie ein Klick auf die Kopfzeile.
            js("(function(){['ssh-netze','dienst-netze'].forEach(function(k){"
               "var d=document.querySelector('details.sec-sub[data-sub=\"'+k+'\"]');if(d)d.open=true;});})()")
            time.sleep(4)
            m = js("""(function(){function s(id){var e=document.getElementById(id);return !!e&&e.offsetParent!==null;}
                 return {liste:s('sec-dienst-netze-liste'), eingabe:s('sec-dienst-netz-neu'), knopf:s('sec-dienst-netz-add'),
                         ssh:s('sec-ssh-netze-liste'), status:(document.getElementById('sec-ssh-status')||{}).textContent||''};})()""")
            if not m or not all(m.get(k) for k in ("liste", "eingabe", "knopf", "ssh")) or "Weboberfläche" not in m["status"]:
                print(f"ABBRUCH: Abschnitt nicht offen oder Status nicht geladen: {m}")
                return 2
            check("Positivkontrolle: Abschnitt Fernzugang offen, Status geladen", True)
            vs = js("document.querySelectorAll('#sec-dienst-vorschlaege [data-dienst-dazu]').length")
            check("Vorschlaege als anklickbare Knoepfe", (vs or 0) >= 1, f"{vs} Vorschlaege")
            # ECHT 2026-12-10: alle Vorschlaege lagen in den SSH-Netzen und waren grau.
            # Gesperrt ist nur, was in der EIGENEN Liste steht – vor dem Hinzufuegen also keiner.
            vz = js("""[...document.querySelectorAll('#sec-dienst-vorschlaege [data-dienst-dazu]')].map(function(b){
                 return {n:b.getAttribute('data-dienst-dazu'), aus:b.disabled, t:b.textContent};})""") or []
            if not vorher["netze"]:
                check("ohne eigene Liste ist KEIN Vorschlag gesperrt (auch nicht in den SSH-Netzen)",
                      bool(vz) and not any(v["aus"] for v in vz), str(vz))
            st = js("fetch('/api/broker/ssh/status',{headers:{'Authorization':'Bearer '+JarvisSitzung.token()}})"
                    ".then(r=>r.json()).then(d=>({web:d.web_anmeldungen,ssh:d.netze||''}))") or {}
            web = st.get("web")
            check("Status liefert web_anmeldungen (Liste)", isinstance(web, list), str(web)[:200])
            namen = {v["n"]: v for v in vz}
            check("kein IPv6 unter den Vorschlaegen", not any(":" in n for n in namen), str(list(namen)))
            check("…nur die eigene Adresse ist eine Einzeladresse (/32)",
                  sum(1 for n in namen if n.endswith("/32")) <= 1, str(list(namen)))
            for sn in str(st.get("ssh") or "").split():
                check(f"SSH-Netz {sn} als anklickbarer Vorschlag",
                      sn in namen and "SSH-Netz" in namen[sn]["t"], str(namen.get(sn)))
            if web:
                check("web_anmeldungen sind IPv4-Netze /24 mit Adressen- und Kontenzahl",
                      all(str(w.get("netz", "")).endswith("/24") and ":" not in str(w.get("netz"))
                          and isinstance(w.get("adressen"), int) and isinstance(w.get("konten_zahl"), int) for w in web),
                      str(web)[:300])
                fehlt = [w["netz"] for w in web if w.get("netz") not in namen
                         or "an der Weboberfläche angemeldet" not in namen[w["netz"]]["t"]]
                check("jedes Netz mit Web-Anmeldungen erscheint als Vorschlag", not fehlt, str(fehlt))
            else:
                print("  ..   keine Web-Anmeldungen ausser Loopback in 7 Tagen – Vorschlag nicht messbar")
            frei = next((v["n"] for v in vz if not v["aus"]), None)
            if frei:
                vsel = '#sec-dienst-vorschlaege [data-dienst-dazu="%s"]' % frei
                klick(vsel)
                vpill = '#sec-dienst-netze-liste [data-dienst-weg="%s"]' % frei
                check(f"echter Klick auf den Vorschlag {frei} legt eine Pill an, Vorschlag danach gesperrt",
                      js("!!document.querySelector(%s)&&document.querySelector(%s).disabled"
                         % (json.dumps(vpill), json.dumps(vsel))) is True)
                klick(vpill)
                check("…und ihr Muelleimer nimmt sie wieder weg", js("!document.querySelector(%s)" % json.dumps(vpill)) is True)
            if vorher["netze"]:
                print(f"  ..   Dienst-Netze schon gesetzt ({vorher['netze']}) – Leerzustand nicht messbar")
            else:
                check("ohne Liste: Hinweis \"Keine Einschränkung\", keine Pill",
                      js("(function(){var b=document.getElementById('sec-dienst-netze-liste');"
                         "return /Keine Einschränkung/.test(b.textContent)&&!b.querySelector('.sec-ssh-chip');})()"))
            # Eingabe + ECHTER Klick auf "Hinzufuegen"
            js("(function(){var e=document.getElementById('sec-dienst-netz-neu');e.value=%s;"
               "document.getElementById('sec-dienst-netz-praefix').value='klein';})()" % json.dumps(PROBE))
            klick("#sec-dienst-netz-add")
            pill = js("""(function(){var k=document.querySelector(%s);
                 return k?{muell:!!k.querySelector('.jv-ico-trash'),sichtbar:k.offsetParent!==null}:null;})()"""
                      % json.dumps(PILL))
            check(f"Eingabe {PROBE} (Umfang \"ihr Netz\") wird zur Pill {PROBE_NETZ} mit Muelleimer",
                  bool(pill) and pill["muell"] and pill["sichtbar"], str(pill))
            fest = js("""[...document.querySelectorAll('#sec-dienst-netze-liste .sec-ssh-chip-fest')].map(function(c){
                 return {t:c.querySelector('code').textContent, muell:!!c.querySelector('[data-dienst-weg]')};})""") or []
            erwartet = [x for x in ssh_netze if x != PROBE_NETZ]
            check("SSH-Netze als feste Pills OHNE Muelleimer daneben",
                  [f["t"] for f in fest] == erwartet and not any(f["muell"] for f in fest), f"{fest} / {erwartet}")
            lay = js("""(function(){var b=document.getElementById('sec-dienst-netze-liste'),
                 sek=document.getElementById('sec-sect-ssh-body'),cs=[...b.querySelectorAll('.sec-ssh-chip')];
                 var br=b.getBoundingClientRect(),sr=sek.getBoundingClientRect();
                 return {anzahl:cs.length, flex:getComputedStyle(b).display, wrap:getComputedStyle(b).flexWrap,
                   rausR:Math.max(0,...cs.map(function(c){return c.getBoundingClientRect().right-sr.right;})),
                   hoch:Math.max(...cs.map(function(c){return c.getBoundingClientRect().height;})),
                   liste:br.width, abschnitt:sr.width};})()""")
            check("Pills in einer umbrechenden Reihe, nichts ragt rechts aus dem Abschnitt",
                  bool(lay) and lay["flex"] == "flex" and lay["wrap"] == "wrap" and lay["rausR"] <= 0.5
                  and lay["hoch"] < 40, str(lay))
            check("Bildschirmfoto geschrieben", bild(f"dienst-netze-{thema}.png", "details.sec-sub[data-sub='dienst-netze']"))
            check("\"Noch nicht übernommen\" steht da", "Noch nicht übernommen" in (js(
                "document.getElementById('sec-dienst-warnung').textContent") or ""))
            klick(PILL)
            weg = js("!document.querySelector(%s)" % json.dumps(PILL))
            check("Muelleimer (echter Klick) entfernt die Pill wieder", weg is True)
            st, jetzt = dienst_stand(tok)
            check("nichts gespeichert: Dienst-Netze wie vorgefunden", st == 200 and jetzt == vorher, f"{st} {jetzt}")
    finally:
        try:
            os.close(an_chrome_w)
            os.close(von_chrome_r)
        finally:
            p.terminate()
    print(f"\nErgebnis: {_ok} OK, {_fail} FAIL")
    return 1 if _fail else 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
