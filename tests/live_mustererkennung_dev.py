"""Live auf DEV: Mustererkennung ueber den ECHTEN HTTPS-Weg, mit ECHTEM Modell.

Aufruf auf dem Server als root (Hauptschluessel BSI M5 + 2FA-Code fuer die
Admin-Erhoehung aus dem Broker):

    python3 tests/live_mit_brokercode.py tests/live_mustererkennung_dev.py

Gemessen: Seitenrahmen, Kachel-Recht (/api/me), Freigabe (leer = 403), Besitz
(ein zweites freigegebenes Konto sieht die Analyse NICHT – 404, auch beim
Ablegen und Loeschen), Upload ueber den echten multipart-Weg (ZIP mit
Jira-CSV, Einzeldatei git log), zwei Laeufe mit e5-Einbettungen und echtem
Modell (eine Modellantwort ist erst nach Wiederholung eine Messung), Befunde
(die eingepflanzte Ticketwelle nach dem Commit), Beleg im Volltext,
Chat-Werkzeuge im eigenen Prozess.

⚠ DIE PROBE STELLT DEN VORGEFUNDENEN ZUSTAND WIEDER HER (Register): Freigabe-
Felder und Skill-Schalter werden vorher gelesen und im ``finally``
zurueckgestellt; die Probe-Analysen werden geloescht; am Ende wird jeder Punkt
NACHGEMESSEN. Das zweite Konto hat KEINE Rolle (der Testbenutzer auf DEV ist
AD-Administrator und saehe jede Analyse – Register).
"""
import csv
import io
import json
import os
import random
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from datetime import date, timedelta

sys.path.insert(0, "/opt/jarvis")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "deploy"))
import ziele  # noqa: E402

BASIS = "https://127.0.0.1"
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE
_ok = _fail = 0


def check(cond, label, detail=""):
    global _ok, _fail
    if cond:
        _ok += 1
        print("  OK   %s" % label)
    else:
        _fail += 1
        print("  FAIL %s%s" % (label, (" – %s" % str(detail)[:400]) if detail else ""))


def ruf(pfad, token, methode="GET", rumpf=None, roh=False, timeout=240):
    daten = json.dumps(rumpf).encode() if rumpf is not None else None
    r = urllib.request.Request(BASIS + pfad, data=daten, method=methode)
    if token:
        r.add_header("Authorization", "Bearer " + token)
    if daten:
        r.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(r, context=CTX, timeout=timeout) as a:
            text = a.read().decode()
            return a.status, (text if roh else json.loads(text or "{}"))
    except urllib.error.HTTPError as e:
        text = e.read().decode()
        if roh:
            return e.code, text
        try:
            return e.code, json.loads(text or "{}")
        except ValueError:
            return e.code, {}


def ablegen(token, aid, qid, dateien):
    grenze = "----probe" + uuid.uuid4().hex
    k = io.BytesIO()
    for name, inhalt in dateien:
        k.write((f"--{grenze}\r\nContent-Disposition: form-data; name=\"files\"; filename=\"{name}\"\r\n"
                 f"Content-Type: application/octet-stream\r\n\r\n").encode())
        k.write(inhalt)
        k.write(b"\r\n")
    k.write(f"--{grenze}--\r\n".encode())
    r = urllib.request.Request(BASIS + f"/api/muster/analysen/{aid}/quellen/{qid}/dateien", data=k.getvalue(),
                               method="POST")
    r.add_header("Authorization", "Bearer " + token)
    r.add_header("Content-Type", "multipart/form-data; boundary=" + grenze)
    try:
        with urllib.request.urlopen(r, context=CTX, timeout=300) as a:
            return a.status, json.loads(a.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode() or "{}")
        except ValueError:
            return e.code, {}


def bestand():
    """Jira-CSV + git log: Tickets zum Rechnungsbetrag nach dem Commit am Tag 80."""
    rnd = random.Random(7)
    start = date(2026, 1, 1)
    log = []
    for i in range(60):
        d = start + timedelta(days=i * 2)
        pfad = rnd.choice(["src/auth/LoginController.java", "src/report/PdfExport.java", "docs/readme.md"])
        msg = f"Kleinere Anpassung {i}"
        if i == 40:
            pfad, msg = "src/billing/InvoiceService.java", "Rundung im Rechnungsbetrag umgestellt"
        log.append(f"commit {i:040x}\nAuthor: X <x@beispiel.de>\nDate:   "
                   f"{d.strftime('%a %b')} {d.day} 10:00:00 {d.year} +0100\n\n    {msg}\n\n {pfad} | 3 ++-\n")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Issue key", "Summary", "Created", "Description", "Component/s"])
    k, tag40 = 0, start + timedelta(days=80)
    for t in range(150):
        d = start + timedelta(days=t)
        for _ in range(rnd.randint(0, 2)):
            k += 1
            w.writerow([f"PRJA-{k}", rnd.choice(["Login klappt nicht", "Export dauert sehr lange",
                                                 "Passwort vergessen"]),
                        d.strftime("%d/%b/%y 9:00 AM"), "Kunde meldet ein Problem mit der Anwendung", "Allgemein"])
        if tag40 <= d < tag40 + timedelta(days=14):
            for _ in range(3):
                k += 1
                w.writerow([f"PRJA-{k}", "Rechnungsbetrag falsch gerundet", d.strftime("%d/%b/%y 9:00 AM"),
                            "Der Kunde meldet: die Rechnung hat einen falschen Cent-Betrag", "Billing"])
    return "\n".join(log).encode(), buf.getvalue().encode()


def skill_an(ta):
    code, d = ruf("/api/skills", ta)
    liste = d if isinstance(d, list) else (d.get("skills") if isinstance(d, dict) else None) or []
    for s in liste:
        if isinstance(s, dict) and s.get("dir_name") == "mustererkennung":
            return bool(s.get("enabled"))
    return None


def lauf_abwarten(token, aid, sekunden=900):
    ende = time.time() + sekunden
    m = {}
    while time.time() < ende:
        time.sleep(3)
        _c, d = ruf(f"/api/muster/analysen/{aid}", token)
        m = d.get("analyse") or {}
        if not (m.get("lauf") or {}).get("laeuft"):
            return m
    return m


from backend import main as M  # noqa: E402

# Drei Rollen: der Testbenutzer als ADMINISTRATOR (am Zahnrad erhoeht, er hat
# 2FA), der BESITZER und ein FREMDKONTO – beide ohne jede Rolle, sonst maesse die
# Besitzpruefung den Admin-Fall (Register: Testbenutzer auf DEV ist AD-Admin).
ADMIN = os.environ.get("MUSTER_TESTUSER") or ziele.wert("JARVIS_DEV_TESTUSER")
BESITZER = "probe.besitzer"
FREMD = "probe.fremdkonto"
TA = M.generate_token(ADMIN)
time.sleep(1.1)   # zwei Tokens derselben Sekunde waeren identisch (Register)
TU = M.generate_token(BESITZER)
time.sleep(1.1)
TF = M.generate_token(FREMD)
check(len({TA, TU, TF}) == 3, "Positivkontrolle: drei verschiedene Sitzungen")

# Admin-Rechte gibt es nur ueber das Zahnrad mit eigenem 2FA-Code (BSI M3) – der
# echte Weg. Die Codes liefert tests/live_mit_brokercode.py (Geheimnis im Broker).
sys.path.insert(0, "/opt/jarvis/tests/lib")
from zweifaktor_code import code_quelle  # noqa: E402
_auth = M._get_user_auth_state(ADMIN)
if not _auth.get("totp_enabled"):
    print("ABBRUCH (Exit 2): Konto %s hat keine 2FA – ohne Code gibt es keine Admin-Sitzung" % ADMIN)
    sys.exit(2)
_s, _r = ruf("/api/admin/erhoehen", TA, "POST", {"code": code_quelle(_auth.get("totp_secret"))()})
if _s != 200 or not _r.get("erhoeht"):
    print("ABBRUCH (Exit 2): Erhoehung am Zahnrad gelang nicht -> %s %s" % (_s, str(_r)[:200]))
    sys.exit(2)

code, ad = ruf("/api/auth/ad_status", TA)
if code != 200:
    print(f"ABBRUCH (Exit 2): /api/auth/ad_status {code}")
    sys.exit(2)
VOR_FREIGABE = {"muster_allowed_users": ad.get("muster_users", ""), "muster_allowed_group": ad.get("muster_group", "")}
VOR_SKILL = skill_an(TA)
if VOR_SKILL is None:
    print("ABBRUCH (Exit 2): Skill mustererkennung in /api/skills nicht gefunden (Dienst neu gestartet?)")
    sys.exit(2)
for _name, _tok in (("Besitzer", TU), ("Fremdkonto", TF)):
    code, _me = ruf("/api/me", _tok)
    check(code == 200 and not _me.get("is_admin"), f"{_name} hat KEINE Admin-Rolle", (code, _me.get("is_admin")))
code, _me = ruf("/api/me", TA)
check(code == 200 and _me.get("is_admin"), "Positivkontrolle: Administrator erhoeht", (code, _me.get("is_admin")))
angelegt = []

try:
    print("1. Freigabe und Seite")
    if not VOR_SKILL:
        ruf("/api/skills/mustererkennung/enable", TA, "POST", {})
    check(skill_an(TA) is True, "Skill eingeschaltet (laut Dienst)")
    ruf("/api/settings", TA, "POST", {"muster_allowed_users": "", "muster_allowed_group": ""})
    code, _ = ruf("/api/muster/analysen", TU)
    check(code == 403, "Leer = niemand: /api/muster/analysen 403", code)
    code, txt = ruf("/muster", None, roh=True)
    check(code == 200 and 'id="mu-app"' in txt and "/static/js/muster.js?v=" in txt, "Seitenrahmen /muster ohne Anmeldung 200", code)
    code, _ = ruf("/api/muster/analysen", None)
    check(code == 401, "Daten ohne Anmeldung 401", code)
    ruf("/api/settings", TA, "POST", {"muster_allowed_users": f"{ADMIN},{BESITZER},{FREMD}", "muster_allowed_group": ""})
    code, me = ruf("/api/me", TU)
    check(code == 200 and (me.get("permissions") or {}).get("muster") is True, "Mit Freigabe: Kachel-Recht", me.get("permissions"))

    print("2. Analyse, Quellen, Ablegen")
    code, d = ruf("/api/muster/analysen", TU, "POST", {"name": "Probe Release 4.2"})
    aid = (d.get("analyse") or {}).get("id")
    check(code == 200 and aid, "Analyse angelegt", (code, d))
    angelegt.append(aid)
    code, d1 = ruf(f"/api/muster/analysen/{aid}/quellen", TU, "POST", {"name": "Tickets"})
    code2, d2 = ruf(f"/api/muster/analysen/{aid}/quellen", TU, "POST", {"name": "Code"})
    q1, q2 = (d1.get("quelle") or {}).get("id"), (d2.get("quelle") or {}).get("id")
    check(q1 and q2, "zwei Quellen angelegt", (d1, d2))
    git, jira = bestand()
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("export/jira.csv", jira)
        zf.writestr("../../ausbruch.txt", "x")
        zf.writestr("programm.exe", b"MZ")
    code, up1 = ablegen(TU, aid, q1, [("tickets.zip", z.getvalue())])
    neu1 = sum(x.get("neu", 0) for x in up1.get("dateien") or [])
    check(code == 200 and neu1 > 100, "ZIP mit Jira-Export: Tickets aufgenommen", (code, neu1))
    check(any("programm.exe" in a["name"] for a in up1.get("abgelehnt") or []), "unbekanntes Format benannt abgelehnt",
          up1.get("abgelehnt"))
    code, up2 = ablegen(TU, aid, q2, [("git.log", git)])
    check(code == 200 and sum(x.get("neu", 0) for x in up2.get("dateien") or []) == 60, "git log: 60 Commits", up2)
    code, up3 = ablegen(TU, aid, q1, [("tickets.zip", z.getvalue())])
    ers = sum(x.get("ersetzt", 0) for x in up3.get("dateien") or [])
    check(code == 200 and ers == neu1 and sum(x.get("neu", 0) for x in up3.get("dateien") or []) == 0,
          "zweites Ablegen desselben Exports ersetzt statt zu verdoppeln", (ers, neu1))

    print("3. Besitz")
    code, _ = ruf(f"/api/muster/analysen/{aid}", TF)
    check(code == 404, "Fremdkonto: Analyse 404", code)
    code, lf = ruf("/api/muster/analysen", TF)
    check(code == 200 and aid not in [m["id"] for m in lf.get("analysen") or []], "Fremdkonto: nicht in der Liste")
    code, _ = ablegen(TF, aid, q1, [("x.csv", b"a,b\n")])
    check(code == 404, "Fremdkonto: Ablegen 404", code)
    code, _ = ruf(f"/api/muster/analysen/{aid}/lauf", TF, "POST", {})
    check(code == 404, "Fremdkonto: Lauf starten 404", code)
    code, _ = ruf(f"/api/muster/analysen/{aid}", TF, "DELETE")
    check(code == 404, "Fremdkonto: Loeschen 404", code)
    code, _ = ruf(f"/api/muster/analysen/{aid}", TA)
    check(code == 200, "Administrator sieht die Analyse", code)
    code, _ = ruf("/api/muster/analysen/..%2Fx", TU)
    check(code in (404, 400), "Kennung mit Pfadtrick abgewiesen", code)

    print("4. Zwei Laeufe (echtes Modell, e5)")
    hyp_zahlen = []
    erg = {}
    for runde in (1, 2):
        t0 = time.time()
        code, d = ruf(f"/api/muster/analysen/{aid}/lauf", TU, "POST", {"sprache": "de"})
        check(code == 200, f"Lauf {runde} gestartet", (code, d))
        code, dd = ruf(f"/api/muster/analysen/{aid}/lauf", TU, "POST", {})
        check(code == 400, f"Lauf {runde}: zweiter Start abgewiesen", code)
        m = lauf_abwarten(TU, aid)
        dauer = time.time() - t0
        check((m.get("lauf") or {}).get("phase") == "fertig", f"Lauf {runde} fertig ({dauer:.0f} s)", m.get("lauf"))
        code, e = ruf(f"/api/muster/analysen/{aid}/ergebnis", TU)
        erg = e.get("ergebnis") or {}
        hyp_zahlen.append(len((erg.get("deutung") or {}).get("hypothesen") or []))
    bef = erg.get("befunde") or {}
    zeit = [f for f in bef.get("zeit") or [] if f["ereignis"]["datum"] == "2026-03-22"]
    check(len(zeit) == 1 and zeit[0]["wirkung"]["nachher"] == 42 and zeit[0]["wirkung"]["q"] == q1,
          "Zeit-Befund: 42 Tickets nach dem Commit", [(f["begriff"], f["ereignis"]["datum"]) for f in bef.get("zeit") or []])
    wellen = [w for w in bef.get("welle") or [] if any("Rundung" in a["titel"] for a in w["ausloeser"])]
    check(len(wellen) >= 1, "Welle im Ticket-Cluster mit dem Commit als Ausloeser",
          [(w["cluster"], [a["titel"] for a in w["ausloeser"]]) for w in bef.get("welle") or []])
    verf = {s["name"]: s.get("cluster_verfahren") for s in erg.get("statistik") or []}
    check(verf.get("Tickets") == "e5", "Cluster ueber e5-Einbettungen (nicht der Rueckfall)", verf)
    print(f"  INFO Hypothesen je Lauf: {hyp_zahlen}; Modell: {(erg.get('deutung') or {}).get('modell')}; "
          f"Hinweise: {erg.get('hinweise')}")
    for h in (erg.get("deutung") or {}).get("hypothesen") or []:
        print(f"  INFO   H ({h['sicherheit']}) {h['titel']} [{', '.join(h['befunde'])}]")
    cl_namen = [c.get("name") for c in bef.get("cluster") or []]
    print(f"  INFO Cluster: {[(c.get('name'), c['groesse']) for c in bef.get('cluster') or []]}")
    check(all(n > 0 for n in hyp_zahlen), "Beide Laeufe liefern Hypothesen", hyp_zahlen)
    check("index" not in erg, "Ergebnis fuer die Seite ohne Begriffsindex")

    print("5. Beleg und Chat-Werkzeuge")
    beleg = zeit[0]["wirkung"]["belege"][0] if zeit else {}
    code, dok = ruf(f"/api/muster/analysen/{aid}/dokument?q={beleg.get('q')}&d={beleg.get('d')}", TU)
    check(code == 200 and "Rechnungsbetrag" in ((dok.get("dokument") or {}).get("titel") or ""), "Beleg im Volltext", code)
    code, _ = ruf(f"/api/muster/analysen/{aid}/dokument?q={q1}&d=../meta", TU)
    check(code == 404, "Beleg mit Pfadtrick 404", code)
    # Werkzeuge im EIGENEN Prozess: frische Konfiguration (Freigabe + Skill) vom Dienst geschrieben.
    skript = (
        "import asyncio, importlib.util, sys; sys.path.insert(0, '/opt/jarvis')\n"
        "from backend.agent import _actor_cv\n"
        "spec = importlib.util.spec_from_file_location('mu', '/opt/jarvis/skills/mustererkennung/main.py')\n"
        "mu = importlib.util.module_from_spec(spec); spec.loader.exec_module(mu)\n"
        f"_actor_cv.set(({BESITZER!r}, None))\n"
        "t = {x.name: x for x in mu.get_tools()}\n"
        f"print('ANALYSEN', asyncio.run(t['muster_analysen'].execute())[:300].replace(chr(10), ' '))\n"
        f"print('FRAGE', asyncio.run(t['muster_frage'].execute(frage='Was ist mit dem Rechnungsbetrag?', analyse={aid!r}))[:600].replace(chr(10), ' '))\n"
        f"_actor_cv.set(({FREMD!r}, None))\n"
        f"print('FREMD', asyncio.run(t['muster_befunde'].execute(analyse={aid!r}))[:200].replace(chr(10), ' '))\n"
    )
    p = subprocess.run([sys.executable, "-c", skript], capture_output=True, text=True, timeout=300, cwd="/opt/jarvis")
    aus = p.stdout
    zeilen = {z.split(" ", 1)[0]: z for z in aus.splitlines() if z.split(" ", 1)[0] in ("ANALYSEN", "FRAGE", "FREMD")}
    check("Probe Release 4.2" in zeilen.get("ANALYSEN", ""), "Werkzeug muster_analysen nennt die Analyse",
          (zeilen.get("ANALYSEN"), p.stderr[-300:]))
    check("rechnungsbetrag" in zeilen.get("FRAGE", "") and "Rechnungsbetrag falsch gerundet" in zeilen.get("FRAGE", ""),
          "Werkzeug muster_frage findet Belege ueber den Graphen", zeilen.get("FRAGE"))
    check("Probe Release 4.2" not in zeilen.get("FREMD", "") and zeilen.get("FREMD"),
          "Werkzeug fuer das Fremdkonto: keine fremde Analyse", zeilen.get("FREMD"))
finally:
    print("6. Wiederherstellen")
    try:
        for aid in angelegt:
            if aid:
                ruf(f"/api/muster/analysen/{aid}/lauf", TU, "DELETE")
                time.sleep(1)
                ruf(f"/api/muster/analysen/{aid}", TU, "DELETE")
        ruf("/api/settings", TA, "POST", VOR_FREIGABE)
        if not VOR_SKILL:
            ruf("/api/skills/mustererkennung/disable", TA, "POST", {})
    finally:
        code, ad2 = ruf("/api/auth/ad_status", TA)
        check(ad2.get("muster_users", "") == VOR_FREIGABE["muster_allowed_users"]
              and ad2.get("muster_group", "") == VOR_FREIGABE["muster_allowed_group"], "Freigabe wie vorgefunden")
        check(skill_an(TA) == VOR_SKILL, "Skill-Schalter wie vorgefunden (laut Dienst)", (skill_an(TA), VOR_SKILL))
        from pathlib import Path
        rest = [a for a in angelegt if a and (Path("/opt/jarvis/data/muster_analysen") / a).exists()]
        check(not rest, "Probe-Analysen entfernt", rest)
        ruf("/api/admin/erhoehung/beenden", TA, "POST")

print(f"\nBilanz: {_ok} OK, {_fail} FAIL")
sys.exit(1 if _fail else 0)
