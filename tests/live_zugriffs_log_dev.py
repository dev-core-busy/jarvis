#!/usr/bin/env python3
"""Live auf DEV: Zugriffsprotokoll und Benutzerverlauf ueber die ECHTEN Endpunkte.

Durchstich: ein Konto ruft lesend und aendernd auf (eigene Sitzung, Kennung
``probezugriff…`` im Adressparameter, dazu ein ``token=``-Parameter, der nie in
der Ablage stehen darf), meldet sich ab; danach liest ein Administrator
``GET /api/logs/benutzerverlauf`` des laufenden Dienstes (Schranke). Gemessen wird ueber
den Dienst und dessen Ablage, nicht ueber ein zweites Objekt im Probeprozess.

Die Probe aendert keinen Bestand. Die PROTOKOLLZEILEN bleiben stehen – sie
sind der Beleg (Kennung ``probezugriff…``). Die Abmeldung betrifft nur das
eigens ausgestellte Token.

Aufruf auf DEV (Tokens brauchen den Hauptschluessel):
  bash /opt/jarvis/deploy/als_dienst.sh venv/bin/python \\
      tests/live_zugriffs_log_dev.py <admin-konto>
"""
import json
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, "/opt/jarvis")
BASIS = "https://127.0.0.1"
_KTX = ssl._create_unverified_context()
_ok = _fail = 0


def check(text, bedingung, info=""):
    global _ok, _fail
    if bedingung:
        _ok += 1
        print("  OK   %s" % text)
    else:
        _fail += 1
        print("  FAIL %s%s" % (text, ("  [%s]" % (info,)) if info else ""))


from backend import main as M  # noqa: E402

if len(sys.argv) < 2:
    print("ABBRUCH – Aufruf: … live_zugriffs_log_dev.py <admin-konto>")
    sys.exit(2)
ADMIN = M._display_name(sys.argv[1])
KENNUNG = "probezugriff" + uuid.uuid4().hex[:8]
GEHEIM = "GEHEIMPROBE" + uuid.uuid4().hex[:8]
# Eine am Zahnrad ERHOEHTE Admin-Sitzung laesst sich von aussen nicht herstellen
# (der Dienst laedt den Sitzungsspeicher einmal je Prozess, siehe
# live_wissen_leserechte_dev.py). Gemessen wird deshalb: die Schranke greift,
# und der Verlauf wird mit DERSELBEN Funktion wie im Endpunkt
# (zugriffs_log.verlauf) auf den ECHTEN Ablagen des laufenden Dienstes gerechnet.
TOK_PROBE = M.generate_token(ADMIN)


def ruf(pfad, token, methode="GET", rumpf=None):
    daten = json.dumps(rumpf).encode() if rumpf is not None else None
    req = urllib.request.Request(BASIS + pfad, data=daten, method=methode, headers={
        "Authorization": "Bearer " + token, "Content-Type": "application/json",
        "User-Agent": "live-zugriffs-probe/1"})
    try:
        with urllib.request.urlopen(req, context=_KTX, timeout=60) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


print("[1] Aufrufe der Probe-Sitzung")
st, _ = ruf("/api/me?q=%s&token=%s" % (KENNUNG, GEHEIM), TOK_PROBE)
if st != 200:
    print("ABBRUCH – Positivkontrolle /api/me: %s" % st)
    sys.exit(2)
for _ in range(3):
    ruf("/api/me?q=%s&token=%s" % (KENNUNG, GEHEIM), TOK_PROBE)
st_akt, _ = ruf("/api/activity", TOK_PROBE, "POST", {"page": "wissen", "kennung": KENNUNG})

print("[2] Endpunkt nur mit erhoehter Admin-Sitzung")
st, roh = ruf("/api/logs/benutzerverlauf?zeitraum=1h&suche=" + KENNUNG, TOK_PROBE)
check("ohne Erhoehung am Zahnrad: 403 der Admin-Schranke", st == 403 and b"Zahnrad" in roh, st)
st_out, _ = ruf("/api/logout", TOK_PROBE, "POST", {})
check("Abmeldung angenommen", st_out in (200, 204), st_out)
# Die Middleware schreibt NACH dem Absenden der Antwort – ohne kurze Pause
# liest die Probe vor Nachtrag und Abmeldezeile (live gesehen).
time.sleep(1.0)

print("[3] Verlauf aus den Ablagen des laufenden Dienstes")
import os  # noqa: E402
os.chdir("/opt/jarvis")
from backend import zugriffs_log as ZL  # noqa: E402
if not ZL.DATEI.exists():
    print("ABBRUCH – %s fehlt (Dienst schreibt nicht?)" % ZL.DATEI)
    sys.exit(2)
d = ZL.verlauf(benutzer=sys.argv[1], von=time.time() - 3600, suche=KENNUNG)
ein = d.get("eintraege") or []
alle_me = [e for e in ein if e.get("pfad") == "/api/me"]
me = [e for e in alle_me if not (e.get("details") or {}).get("nachtrag")]
check("Positivkontrolle: Aufruf der Probe steht im Verlauf", bool(me), len(ein))
check("einmal geschrieben, drei Wiederholungen als ein Nachtrag",
      len(me) == 1 and len(alle_me) == 2, [(x.get("details") or {}).get("wiederholt") for x in alle_me])
e = me[0] if me else {}
det = e.get("details") or {}
check("Suchparameter mit Wert", (det.get("query") or {}).get("q") == KENNUNG, det.get("query"))
check("token-Parameter geschwaerzt", (det.get("query") or {}).get("token") == "***", det.get("query"))
check("Geheimnis steht nirgends im Verlauf", GEHEIM not in json.dumps(d, ensure_ascii=False))
check("Sitzung, Adresse, Programm, Beschreibung",
      len(e.get("sitzung") or "") == 12 and e.get("ip") and det.get("programm") == "live-zugriffs-probe/1"
      and e.get("aktion"), e)
sitz = e.get("sitzung") or "-"
d = ZL.verlauf(sitzung=sitz, von=time.time() - 3600)
g = next((x for x in d.get("sitzungen") or [] if x.get("sitzung") == sitz), {})
pfade = [x.get("pfad") for x in d.get("eintraege") or []]
check("Seitenwechsel, abgewiesener Verlaufsabruf und Abmeldung in der Sitzung",
      "/api/activity" in pfade and "/api/logout" in pfade and "/api/logs/benutzerverlauf" in pfade, pfade)
abgew = [x for x in d.get("eintraege") or [] if x.get("pfad") == "/api/logs/benutzerverlauf"]
check("der abgewiesene Abruf steht mit 403", bool(abgew) and abgew[0].get("status") == 403,
      abgew[:1])
# 4x /api/me (3 davon zusammengefasst, bei der Abmeldung nachgetragen),
# /api/activity, abgewiesener Verlaufsabruf, Abmeldung
check("Sitzung: Aufrufe samt nachgetragener Wiederholungen, abgemeldet",
      g.get("anzahl") == 7 and g.get("abgemeldet"), g)
nt = [x for x in d.get("eintraege") or [] if (x.get("details") or {}).get("nachtrag")]
check("Nachtrag der Wiederholungen bei der Abmeldung", len(nt) == 1
      and (nt[0].get("details") or {}).get("wiederholt") == 3, nt)

print("[4] Ablage")
text = ZL.DATEI.read_text(encoding="utf-8", errors="replace")
check("Geheimnis steht nicht in der Ablage", GEHEIM not in text and KENNUNG in text)
check("Ablage 0600", oct(ZL.DATEI.stat().st_mode & 0o777) == "0o600", oct(ZL.DATEI.stat().st_mode & 0o777))

print("\nErgebnis: %d OK, %d FAIL" % (_ok, _fail))
sys.exit(1 if _fail else 0)
