#!/usr/bin/env python3
"""Live-Probe: Dienstports 80/443 nur aus benannten Netzen (seit 2026-12-10).

Echter Weg: HTTP-Endpunkt -> Root-Broker (broker.dienst_netze) -> firewall.sh.
Laeuft AUF DEV als root ueber das Code-Relais (Freigabe-Codes aus dem Broker):

    python3 tests/live_mit_brokercode.py tests/live_dienst_netze_dev.py start <konto>
    #   ... Regeln als root messen (iptables -S JARVIS-IN / nft list table inet jarvis_fw)
    python3 tests/live_mit_brokercode.py tests/live_dienst_netze_dev.py ende <konto>

<konto> ist ein Administrator mit 2FA (Vorgabe JARVIS_DEV_TESTUSER aus .env): seine
Sitzung wird mit einem Code aus dem Relais erhoeht – Admin-Rechte gibt es nur so.

``start``: Abweisungen (ohne Code 403, ohne Test 409) und ein Test im Modus
"mitschreiben" mit dem Dokumentationsnetz 192.0.2.0/24 – jeder kommt weiter herein,
fremde Quellen werden nur protokolliert; ohne Bestaetigung faellt er nach 5 Minuten
von selbst zurueck. ``ende``: Test verwerfen, vorgefundener Stand muss zurueck sein.
Der Vorzustand wird in ``start`` gemessen und nur auf einem Server OHNE eigene
Dienst-Netze gefahren – eine eingerichtete Freigabe fasst die Probe nicht an.

Exit 0 = gruen, 1 = FAIL, 2 = konnte nicht laufen.
"""
import json
import os
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests" / "lib"))

BASIS = "https://127.0.0.1"
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE
NETZ = "192.0.2.0/24"
URL = "/api/broker/dienst/netze"
OK = FAIL = 0


def check(name, bedingung, detail=""):
    global OK, FAIL
    if bedingung:
        OK += 1
        print(f"  OK   {name}", flush=True)
    else:
        FAIL += 1
        print(f"  FAIL {name}" + (f" – {detail}" if detail else ""), flush=True)


def abbruch(grund):
    print(f"ABBRUCH: {grund}", flush=True)
    sys.exit(2)


def ruf(pfad, token=None, body=None):
    r = urllib.request.Request(BASIS + pfad, method="POST" if body is not None else "GET",
                               data=json.dumps(body).encode() if body is not None else None)
    if token:
        r.add_header("Authorization", "Bearer " + token)
    if body is not None:
        r.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(r, context=CTX, timeout=180) as a:
            return a.status, json.loads(a.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except Exception:  # noqa: BLE001
            return e.code, {}


modus = (sys.argv[1:] or [""])[0]
if modus not in ("start", "ende"):
    abbruch("Aufruf: live_dienst_netze_dev.py start|ende [konto]")

from backend import main as M  # noqa: E402
import zweifaktor_code  # noqa: E402

ADMIN = (sys.argv[2:] or [""])[0] or os.environ.get("JARVIS_DEV_TESTUSER", "")
if not ADMIN:
    abbruch("Konto fehlt (Argument oder JARVIS_DEV_TESTUSER)")
auth = M._get_user_auth_state(ADMIN)
if not auth.get("totp_enabled"):
    abbruch(f"Konto {ADMIN} hat keine 2FA – ohne Code keine Admin-Sitzung")
TA = M.generate_token(ADMIN)
c, r = ruf("/api/admin/erhoehen", TA, {"code": zweifaktor_code.code_quelle(auth.get("totp_secret"))()})
if c != 200 or not r.get("erhoeht"):
    abbruch(f"Erhoehung gelang nicht -> {c} {str(r)[:200]}")
c, me = ruf("/api/me", TA)
if c != 200 or not me.get("is_admin"):
    abbruch(f"{ADMIN} ist hier kein Admin (/api/me {c})")
c, st = ruf("/api/broker/ssh/status", TA)
if c != 200 or not st.get("ok") or "dienst_netze" not in st:
    abbruch(f"Status ohne Dienst-Netze (Broker/Backend noch alt?): {c} {str(st)[:200]}")
td = (st.get("test") or {}).get("dienst") or {}

if modus == "start":
    print("── Vorzustand")
    if st.get("dienst_netze"):
        abbruch(f"hier sind schon Dienst-Netze eingerichtet ({st['dienst_netze']}) – die Probe fasst sie nicht an")
    if td.get("laeuft"):
        abbruch("es laeuft schon ein Test der Dienst-Netze")
    check("Status: Felder vorhanden, aus allen Netzen, Wirkung mitschreiben",
          st.get("dienst_netze") == "" and st.get("dienst_modus") == "mitschreiben"
          and isinstance(st.get("dienst_fremd"), list) and "dienst" in (st.get("test") or {}),
          {k: st.get(k) for k in ("dienst_netze", "dienst_modus")})
    check("Paketfilter eingerichtet", st.get("firewall_eingerichtet") is True)

    print("── Abweisungen")
    c, r = ruf(URL, TA, {"aktion": "test", "netze": NETZ, "modus": "mitschreiben"})
    check("ohne Code: 403 mit Grund", c == 403 and r.get("grund") == "nachweis_fehlt", (c, r))
    c, r = ruf(URL, TA, {"aktion": "verwerfen"})
    check("verwerfen ohne Test: 409", c == 409, (c, r))
    c, r = ruf(URL, TA, {"aktion": "test", "netze": NETZ, "modus": "mitschreiben", "eigene": "203.0.113.1",
                         "nachweis": "000000"})
    check("falscher Code: 403", c == 403 and r.get("grund") in ("nachweis_falsch", "nachweis_verbraucht"), (c, r))

    print("── Test 'mitschreiben'")
    code = zweifaktor_code.code_quelle(zweifaktor_code.MARKE_IM_BROKER)()
    c, r = ruf(URL, TA, {"aktion": "test", "netze": NETZ, "modus": "mitschreiben", "nachweis": code})
    check("mit Code: 200", c == 200 and r.get("ok") is True, (c, r))
    c, st2 = ruf("/api/broker/ssh/status", TA)
    td2 = (st2.get("test") or {}).get("dienst") or {}
    check("Status: Netz gesetzt, Wirkung mitschreiben, Test laeuft mit Restfrist",
          st2.get("dienst_netze") == NETZ and st2.get("dienst_modus") == "mitschreiben"
          and td2.get("laeuft") is True and (td2.get("rest_s") or 0) > 200,
          {k: st2.get(k) for k in ("dienst_netze", "dienst_modus")} | {"test": td2})
    check("Weboberflaeche weiter erreichbar (diese Abfrage lief durch)", c == 200)
    print("\n  ..   Jetzt als root messen; danach: … live_dienst_netze_dev.py ende", flush=True)
else:
    print("── Zuruecknehmen")
    if not td.get("laeuft"):
        abbruch("kein laufender Test – erst 'start'")
    c, r = ruf(URL, TA, {"aktion": "verwerfen"})
    check("verwerfen ohne Code: 200", c == 200 and r.get("ok") is True, (c, r))
    c, st2 = ruf("/api/broker/ssh/status", TA)
    td2 = (st2.get("test") or {}).get("dienst") or {}
    check("vorgefundener Stand zurueck: aus allen Netzen, kein Test",
          st2.get("dienst_netze") == "" and st2.get("dienst_modus") == "mitschreiben" and not td2.get("laeuft"),
          {k: st2.get(k) for k in ("dienst_netze", "dienst_modus")} | {"test": td2})

print(f"\nErgebnis: {OK} OK, {FAIL} FAIL", flush=True)
sys.exit(1 if FAIL else 0)
