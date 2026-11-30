"""Live auf DEV: Grenzen beim Einlesen der Mustererkennung (Befund Mythos 5.2, N2).

Aufruf auf dem Server als root (Hauptschluessel BSI M5 + 2FA-Code fuer die
Admin-Erhoehung aus dem Broker):

    python3 tests/live_mit_brokercode.py tests/live_muster_einlesen_grenzen_dev.py

Gemessen im ECHTEN Dienst (systemd-Haertung, echte Konfiguration):
* der Kindprozess laeuft dort ueberhaupt (Positivkontrolle: CSV und ein PDF ueber
  die Extraktion der Wissenssuche – pdfplumber unter dem Adressraum-Deckel);
* waehrend ein grosser Upload zerlegt wird, antwortet ``/api/health`` weiter
  (vorher stand die Ereignisschleife fuer alle still);
* eine feindliche HTML-Datei (``<a`` x 300.000, vorher quadratisch) ist schnell;
* 40 MB JSON als kleines ZIP werden BENANNT abgelehnt;
* nach dem Lauf bleibt kein Einlese-Prozess und kein Arbeitsordner zurueck.

⚠ DIE PROBE STELLT DEN VORGEFUNDENEN ZUSTAND WIEDER HER (Register): Freigabe und
Skill-Schalter werden vorher gelesen und im ``finally`` zurueckgestellt, die
Probe-Analyse wird geloescht, am Ende wird jeder Punkt nachgemessen. Hochgeladen
wird als Testbenutzer selbst: die Probe misst keine Rechte, und ein rollenloses
Konto braeuchte eine Aenderung der Login-Freigabe (eine Sicherheitseinstellung,
nur fuer eine Messung – Register). Er wird der Freigabe der Mustererkennung nur
fuer die Dauer der Probe HINZUGEFUEGT (die vorhandenen Eintraege bleiben).
"""
import io
import json
import os
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from pathlib import Path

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


def ruf(pfad, token, methode="GET", rumpf=None, timeout=240):
    daten = json.dumps(rumpf).encode() if rumpf is not None else None
    r = urllib.request.Request(BASIS + pfad, data=daten, method=methode)
    if token:
        r.add_header("Authorization", "Bearer " + token)
    if daten:
        r.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(r, context=CTX, timeout=timeout) as a:
            return a.status, json.loads(a.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode() or "{}")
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
        with urllib.request.urlopen(r, context=CTX, timeout=400) as a:
            return a.status, json.loads(a.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode() or "{}")
        except ValueError:
            return e.code, {}


def skill_an(ta):
    code, d = ruf("/api/skills", ta)
    liste = d if isinstance(d, list) else (d.get("skills") if isinstance(d, dict) else None) or []
    for s in liste:
        if isinstance(s, dict) and s.get("dir_name") == "mustererkennung":
            return bool(s.get("enabled"))
    return None


def einlese_prozesse():
    """PIDs laufender Kindprozesse – ueber /proc, nicht pgrep -f (trifft sich selbst)."""
    aus = []
    for p in Path("/proc").iterdir():
        if not p.name.isdigit() or int(p.name) == os.getpid():
            continue
        try:
            cmd = (p / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if b"backend.muster_einlesen_prozess" in cmd:
            aus.append(int(p.name))
    return aus


def mini_pdf(text: str) -> bytes:
    """Ein gueltiges Ein-Seiten-PDF mit Textebene (Querverweise ausgerechnet)."""
    strom = f"BT /F1 18 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(strom) + strom + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    aus = io.BytesIO()
    aus.write(b"%PDF-1.4\n")
    lagen = []
    for i, o in enumerate(objs, 1):
        lagen.append(aus.tell())
        aus.write(b"%d 0 obj\n" % i + o + b"\nendobj\n")
    xref = aus.tell()
    aus.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1))
    for lage in lagen:
        aus.write(b"%010d 00000 n \n" % lage)
    aus.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref))
    return aus.getvalue()


from backend import main as M  # noqa: E402

ADMIN = os.environ.get("MUSTER_TESTUSER") or ziele.wert("JARVIS_DEV_TESTUSER")
TA = M.generate_token(ADMIN)
TU = TA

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
    print("ABBRUCH (Exit 2): Skill mustererkennung in /api/skills nicht gefunden")
    sys.exit(2)
VOR_PROZESSE = einlese_prozesse()
aid = None

try:
    if not VOR_SKILL:
        ruf("/api/skills/mustererkennung/enable", TA, "POST", {})
    _liste = [x.strip() for x in VOR_FREIGABE["muster_allowed_users"].split(",") if x.strip()]
    if ADMIN.lower() not in {x.lower() for x in _liste}:
        _liste.append(ADMIN)
    ruf("/api/settings", TA, "POST", {"muster_allowed_users": ",".join(_liste),
                                      "muster_allowed_group": VOR_FREIGABE["muster_allowed_group"]})
    code, d = ruf("/api/muster/analysen", TU, "POST", {"name": "Probe Grenzen N2"})
    aid = (d.get("analyse") or {}).get("id")
    code, dq = ruf(f"/api/muster/analysen/{aid}/quellen", TU, "POST", {"name": "Dateien"})
    qid = (dq.get("quelle") or {}).get("id")
    if not (aid and qid):
        print("ABBRUCH (Exit 2): Analyse/Quelle nicht angelegt", d, dq)
        sys.exit(2)

    print("1. Positivkontrolle: Kindprozess im Dienst")
    code, up = ablegen(TU, aid, qid, [("klein.csv", b"Key,Summary,Created\nPRJA-1,Login,2024-01-02\n"),
                                      ("handbuch.pdf", mini_pdf("Rechnungsbetrag Rundung Handbuch"))])
    neu = {x["name"]: x.get("neu", 0) for x in up.get("dateien") or []}
    check(code == 200 and neu.get("klein.csv") == 1, "CSV eingelesen", (code, up.get("abgelehnt"), neu))
    check(neu.get("handbuch.pdf") == 1, "PDF ueber die Extraktion eingelesen (pdfplumber unter dem Deckel)",
          (up.get("abgelehnt"), neu))

    print("2. Ereignisschleife waehrend eines grossen Uploads")
    gross = ("Key,Summary,Created\n" + "".join(f"PRJA-{i},Login Druck Netz,2024-01-02\n"
                                               for i in range(300000))).encode()
    pings, laeuft = [], [True]

    def pinger():
        while laeuft[0]:
            t0 = time.monotonic()
            try:
                with urllib.request.urlopen(BASIS + "/api/health", context=CTX, timeout=60) as a:
                    a.read()
            except Exception:  # noqa: BLE001
                pass
            pings.append(time.monotonic() - t0)
            time.sleep(0.1)
    th = threading.Thread(target=pinger, daemon=True)
    th.start()
    t0 = time.monotonic()
    code, up = ablegen(TU, aid, qid, [("gross.csv", gross)])
    dauer = time.monotonic() - t0
    laeuft[0] = False
    th.join(10)
    check(code == 200 and (up.get("dateien") or [{}])[0].get("neu", 0) > 1000, "grosser Upload eingelesen",
          (code, up.get("abgelehnt")))
    check(dauer > 1.0 and len(pings) >= 5, "Positivkontrolle: Upload dauert messbar, Pings liefen mit",
          (round(dauer, 2), len(pings)))
    check(max(pings or [99]) < 1.0, "/api/health antwortet waehrenddessen (< 1 s)",
          f"langsamster Ping {max(pings or [99]):.2f}s bei {dauer:.2f}s Upload")

    print("3. Feindliche Dateien")
    t0 = time.monotonic()
    code, up = ablegen(TU, aid, qid, [("feind.html", b"<a" * 300000)])
    check(code == 200 and time.monotonic() - t0 < 30, "600 KB '<a'-HTML ist schnell (vorher quadratisch)",
          (code, round(time.monotonic() - t0, 2)))
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("gross.json", "[" + ",".join(['{"a":1}'] * 5_000_000) + "]")
    code, up = ablegen(TU, aid, qid, [("bombe.zip", z.getvalue())])
    gr = " ".join(a.get("grund", "") for a in up.get("abgelehnt") or [])
    check(code == 200 and "zu groß" in gr, f"40 MB JSON in {len(z.getvalue()) // 1024} KB ZIP benannt abgelehnt",
          (code, up.get("abgelehnt")))

    print("4. Nichts bleibt zurueck")
    time.sleep(1)
    check(set(einlese_prozesse()) <= set(VOR_PROZESSE), "kein Einlese-Prozess laeuft nach", einlese_prozesse())
    ordner = Path("/opt/jarvis/data/muster_analysen") / aid
    check(not list(ordner.glob(".einlesen-*")), "kein Arbeitsordner bleibt liegen", list(ordner.glob(".einlesen-*")))
finally:
    print("5. Wiederherstellen")
    try:
        if aid:
            ruf(f"/api/muster/analysen/{aid}", TU, "DELETE")
        ruf("/api/settings", TA, "POST", VOR_FREIGABE)
        if not VOR_SKILL:
            ruf("/api/skills/mustererkennung/disable", TA, "POST", {})
    finally:
        code, ad2 = ruf("/api/auth/ad_status", TA)
        check(ad2.get("muster_users", "") == VOR_FREIGABE["muster_allowed_users"]
              and ad2.get("muster_group", "") == VOR_FREIGABE["muster_allowed_group"], "Freigabe wie vorgefunden")
        check(skill_an(TA) == VOR_SKILL, "Skill-Schalter wie vorgefunden (laut Dienst)", (skill_an(TA), VOR_SKILL))
        check(not aid or not (Path("/opt/jarvis/data/muster_analysen") / aid).exists(), "Probe-Analyse entfernt")
        ruf("/api/admin/erhoehung/beenden", TA, "POST")

print(f"\nBilanz: {_ok} OK, {_fail} FAIL")
sys.exit(1 if _fail else 0)
