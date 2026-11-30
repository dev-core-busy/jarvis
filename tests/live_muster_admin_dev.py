"""Live auf DEV: Einstellungen -> Mustererkennung (Verwaltungsroute) ueber den
ECHTEN HTTPS-Weg.

Aufruf auf dem Server als root (Hauptschluessel BSI M5 + 2FA-Code fuer die
Admin-Erhoehung aus dem Broker):

    python3 tests/live_mit_brokercode.py tests/live_muster_admin_dev.py

Gemessen, ohne etwas zu veraendern: ohne Anmeldung 401; ein Konto OHNE Rolle
bekommt 403 von der ADMIN-Schranke (Text geprueft – ein 403 der Freigabe waere
die falsche Tuer); der erhoehte Administrator bekommt die Liste samt
Freigabe/Grenzen, jede Zeile nur mit Metadaten; Loeschen einer unbekannten
Kennung antwortet 404 und legt nichts an. Echte Analysen werden NICHT geloescht.
"""
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.request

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


def ruf(pfad, token, methode="GET", rumpf=None):
    daten = json.dumps(rumpf).encode() if rumpf is not None else None
    r = urllib.request.Request(BASIS + pfad, data=daten, method=methode)
    if token:
        r.add_header("Authorization", "Bearer " + token)
    if daten:
        r.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(r, context=CTX, timeout=60) as a:
            return a.status, json.loads(a.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode() or "{}")
        except ValueError:
            return e.code, {}


from backend import main as M  # noqa: E402

ADMIN = os.environ.get("MUSTER_TESTUSER") or ziele.wert("JARVIS_DEV_TESTUSER")
NIEMAND = "probe.niemand"
TA = M.generate_token(ADMIN)
time.sleep(1.1)   # zwei Tokens derselben Sekunde waeren identisch (Register)
TN = M.generate_token(NIEMAND)
check(TA != TN, "Positivkontrolle: zwei verschiedene Sitzungen")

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

PFAD = "/api/admin/muster/analysen"
s, _ = ruf(PFAD, None)
check(s == 401, "ohne Anmeldung 401", s)
s, r = ruf(PFAD, TN)
check(s == 403 and "Administrator" in json.dumps(r, ensure_ascii=False),
      "Konto ohne Rolle: 403 von der Admin-Schranke", (s, r))
s, r = ruf(PFAD, TA)
check(s == 200 and r.get("ok") is True, "Positivkontrolle: Administrator bekommt die Liste", (s, str(r)[:200]))
liste = r.get("analysen") if isinstance(r.get("analysen"), list) else None
check(liste is not None, "Antwort traegt eine Liste 'analysen'", r.keys())
check(isinstance(r.get("skill_aktiv"), bool), "Antwort traegt skill_aktiv")
erlaubt = {"id", "name", "besitzer", "angelegt", "geaendert", "quellen", "dokumente", "groesse", "lauf"}
fremd = [sorted(set(e) - erlaubt) for e in (liste or []) if set(e) - erlaubt]
check(not fremd, "jede Zeile nur mit Metadaten (keine Quellen/Befunde)", fremd[:3])
check(all(isinstance(e.get("quellen"), int) and isinstance(e.get("groesse"), int) for e in (liste or [])),
      "Quellen und Platz als Zahl")
print("  (gemessen an %d vorhandenen Analysen)" % len(liste or []))

s, r = ruf(PFAD + "/000000000000", TA, "DELETE")
check(s == 404, "Loeschen einer unbekannten Analyse: 404", (s, r))
s2, r2 = ruf(PFAD, TA)
check(s2 == 200 and len(r2.get("analysen") or []) == len(liste or []),
      "Bestand danach unveraendert (gleiche Anzahl)", (s2, len(r2.get("analysen") or [])))

print("\nErgebnis: %d OK, %d FAIL" % (_ok, _fail))
sys.exit(1 if _fail else 0)
