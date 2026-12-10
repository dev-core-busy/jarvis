#!/usr/bin/env python3
"""Waechter: Liste "Verbindungen ohne Freigabe" leeren (Ausgangsfilter, 2026-12-06).

Zusagen:
  1. ``backend/ausgang_geleert.py``: ohne Datei / kaputt / Zeitpunkt in der
     Zukunft = "nie geleert" (zeigt zu viel, nie zu wenig); ``leeren`` schreibt
     atomar, 0600, mit Admin und Zeitpunkt.
  2. ``GET /api/broker/ausgang/status`` (aus main.py geschnitten und AUSGEFUEHRT,
     Broker als Attrappe mit der Antwortform von broker/ausgang.py::status):
     gibt den Zeitpunkt als ``seit`` an den Broker, liefert ``geleert`` mit;
     bestaetigt ein alter Broker ``seit`` nicht, fallen wenigstens die Eintraege
     weg, deren letzte Zeile vor dem Leeren lag. Ohne Leeren: kein ``seit``.
  3. ``POST /api/broker/ausgang/leeren``: merkt den Zeitpunkt fuer den
     ANGEMELDETEN Admin (nicht aus dem Rumpf) und protokolliert die Aktion.

  [0] Positivkontrolle: beide Endpunkte sind in main.py zu finden und laufen
      im Pruefstand. Sonst Exit 2.

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
Gegenprobe: JARVIS_AUSGANG_GELEERT_MAIN / _MODUL zeigen auf Kopien.
"""
import ast
import asyncio
import importlib.util
import json
import os
import shutil
import stat
import sys
import tempfile
import time
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MAIN = Path(os.environ.get("JARVIS_AUSGANG_GELEERT_MAIN") or REPO / "backend" / "main.py")
MODUL = Path(os.environ.get("JARVIS_AUSGANG_GELEERT_MODUL") or REPO / "backend" / "ausgang_geleert.py")
OK = FAIL = 0


def check(name, bed, detail=""):
    global OK, FAIL
    if bed:
        OK += 1
        print(f"  OK   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}" + (f"  → {detail}" if detail != "" else ""))


def abbruch(grund):
    print(f"ABBRUCH: {grund}")
    sys.exit(2)


SK = Path(tempfile.mkdtemp(prefix="jarvis-geleert-"))
DATEI = SK / "data" / "ausgang_geleert.json"
os.environ["JARVIS_AUSGANG_GELEERT"] = str(DATEI)

# Echtes backend-Paket fuer "from backend import …", das Modul aus MODUL
sys.path.insert(0, str(REPO))
try:
    import backend  # noqa: E402
except ImportError as e:
    abbruch(f"Paket backend nicht ladbar: {e}")
spec = importlib.util.spec_from_file_location("backend.ausgang_geleert", MODUL)
ag = importlib.util.module_from_spec(spec)
sys.modules["backend.ausgang_geleert"] = ag
spec.loader.exec_module(ag)
backend.ausgang_geleert = ag
if not str(ag.DATEI).startswith(str(SK)):
    abbruch(f"Ablage zeigt aus dem Sandkasten: {ag.DATEI}")

print("[1] Modul")
check("ohne Datei: nie geleert", ag.lesen() is None)
jetzt = time.time()
e = ag.leeren("admin.test", jetzt)
check("leeren: Zeitpunkt und Admin zurueck", e == {"ts": jetzt, "wer": "admin.test"}, e)
check("… gelesen wie geschrieben", ag.lesen() == {"ts": jetzt, "wer": "admin.test"}, ag.lesen())
check("… Datei 0600, kein Rest daneben",
      stat.S_IMODE(DATEI.stat().st_mode) == 0o600 and sorted(p.name for p in DATEI.parent.iterdir()) == [DATEI.name],
      (oct(DATEI.stat().st_mode), list(DATEI.parent.iterdir())))
DATEI.write_text(json.dumps({"ts": time.time() + 3600, "wer": "x"}))
check("Zeitpunkt in der Zukunft: gilt als nie geleert", ag.lesen() is None)


def lesen_sicher():
    """lesen() – ein Wurf ist ein Befund, kein Absturz des Waechters."""
    try:
        return ag.lesen()
    except Exception as e:  # noqa: BLE001
        return f"WIRFT {e!r}"


for kaputt in ("{", "[]", '{"wer": "x"}', '{"ts": "abc"}', '{"ts": -1}'):
    DATEI.write_text(kaputt)
    check(f"kaputt {kaputt!r}: nie geleert, wirft nicht", lesen_sicher() is None, lesen_sicher())
ag.leeren("a" * 500)
check("Name gekappt", len((ag.lesen() or {}).get("wer", "")) == 120)
DATEI.unlink()

print("[0] Pruefstand der Endpunkte")
quelle = MAIN.read_text(encoding="utf-8")
baum = ast.parse(quelle)
funk = {n.name: n for n in baum.body if isinstance(n, ast.AsyncFunctionDef)
        and n.name in ("broker_ausgang_status", "broker_ausgang_leeren")}
if len(funk) != 2:
    abbruch(f"Endpunkte fehlen in main.py: {sorted(funk)}")
pfade = {}
for name, n in funk.items():
    for d in n.decorator_list:
        if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.args and isinstance(d.args[0], ast.Constant):
            pfade[name] = (d.func.attr, d.args[0].value)
check("Routen: GET …/status, POST …/leeren",
      pfade == {"broker_ausgang_status": ("get", "/api/broker/ausgang/status"),
                "broker_ausgang_leeren": ("post", "/api/broker/ausgang/leeren")}, pfade)
check("… beide nur fuer Admins (require_local_auth)",
      all("require_local_auth" in ast.dump(n.args) for n in funk.values()))


class Antwort:
    def __init__(self, inhalt, status_code=200):
        self.inhalt, self.status_code = inhalt, status_code


class Broker:
    def __init__(self):
        self.aufrufe, self.antwort = [], None

    async def call(self, op, args, user=None, timeout=None):
        self.aufrufe.append((op, dict(args), user))
        return json.loads(json.dumps(self.antwort(args)))


broker = Broker()
sys.modules["backend.broker_client"] = types.SimpleNamespace(call=broker.call)
backend.broker_client = sys.modules["backend.broker_client"]
akt = []
ns = {"JSONResponse": Antwort, "asyncio": asyncio, "Request": object, "Depends": lambda f: None,
      "require_local_auth": None, "app": None, "_admin_badge_stand": {"ts": 123.0},
      "_aktivitaet": lambda user, bereich, aktion, objekt="", **k: akt.append((user, bereich, aktion))}
# Ohne Dekoratoren (app ist hier keine FastAPI) – der Rumpf bleibt unveraendert
for n in funk.values():
    n.decorator_list = []
    exec(compile(ast.Module(body=[n], type_ignores=[]), str(MAIN), "exec"), ns)


class Anfrage:
    def __init__(self, q=None):
        self.query_params = q or {}


def status():
    return asyncio.run(ns["broker_ausgang_status"](Anfrage(), user="admin.test"))


def broker_neu(seit_bestaetigt=True):
    def antwort(args):
        seit = float(args.get("seit") or 0)
        tr = [{"ziel": "203.0.113.5", "anzahl": 3, "zuletzt": jetzt - 100},
              {"ziel": "203.0.113.9", "anzahl": 1, "zuletzt": jetzt - 10}]
        if seit_bestaetigt:
            tr = [t for t in tr if t["zuletzt"] > seit]
        erg = {"ok": True, "type": "x", "treffer": tr, "protokoll_lesbar": True}
        if seit_bestaetigt:
            erg["seit"] = seit
        return erg
    return antwort


broker.antwort = broker_neu()
try:
    r = status()
except Exception as e:  # noqa: BLE001
    abbruch(f"Status-Endpunkt laeuft im Pruefstand nicht: {e!r}")
check("Pruefstand: Status antwortet, Broker gefragt", r.status_code == 200 and len(broker.aufrufe) == 1, r.inhalt)

print("[2] Status")
check("nie geleert: kein seit an den Broker, geleert = None",
      "seit" not in broker.aufrufe[-1][1] and r.inhalt.get("geleert") is None and len(r.inhalt["treffer"]) == 2,
      (broker.aufrufe[-1], r.inhalt))
check("Feld type des Brokers entfernt", "type" not in r.inhalt)
ag.leeren("admin.test", jetzt - 50)
r = status()
check("geleert: Zeitpunkt geht als seit an den Broker", broker.aufrufe[-1][1].get("seit") == jetzt - 50, broker.aufrufe[-1])
check("geleert: Antwort nennt Zeitpunkt und Admin", r.inhalt.get("geleert") == {"ts": jetzt - 50, "wer": "admin.test"}, r.inhalt.get("geleert"))
check("geleert: Liste wie vom Broker (nur Juengeres)", [t["ziel"] for t in r.inhalt["treffer"]] == ["203.0.113.9"], r.inhalt["treffer"])
broker.antwort = broker_neu(seit_bestaetigt=False)
r = status()
check("alter Broker ohne seit: Aelteres faellt hier weg",
      [t["ziel"] for t in r.inhalt["treffer"]] == ["203.0.113.9"], r.inhalt["treffer"])
broker.antwort = lambda a: {"ok": False, "error": "weg"}
r = status()
check("Broker nicht erreichbar: 502", r.status_code == 502, r.status_code)

print("[3] Leeren")
DATEI.unlink()
akt.clear()
broker.aufrufe.clear()
broker.antwort = lambda a: {"ok": True, "entfernt": 7, "meldung": "7 Paket(e) zurueckgesetzt"}
ns["_admin_badge_stand"]["ts"] = 123.0
vor = time.time()
r = asyncio.run(ns["broker_ausgang_leeren"](Anfrage(), user="admin.echt"))
g = ag.lesen() or {}
check("Antwort ok mit dem gemerkten Zeitpunkt", r.status_code == 200 and r.inhalt.get("ok") is True
      and r.inhalt.get("geleert") == g, r.inhalt)
check("gemerkt: angemeldeter Admin, Zeitpunkt jetzt", g.get("wer") == "admin.echt" and vor <= g.get("ts", 0) <= time.time() + 1, g)
check("protokolliert (Aktivitaet)", akt == [("admin.echt", "ausgangsfilter", "liste_geleert")], akt)
# Zahnrad (gemeldet 2026-12-10): die Warnung zaehlt dieselben Verwuerfe aus dem Journal
_w = [a for a in broker.aufrufe if a[0] == "broker.ausgang"]
check("⚠ Warnung am Zahnrad wird zurueckgesetzt (derselbe Broker-Weg wie der Knopf)",
      len(_w) == 1 and _w[0][1].get("aktion") == "warnung_zuruecksetzen", broker.aufrufe)
check("… im Namen des angemeldeten Admins",
      bool(_w) and _w[0][1].get("by") == "admin.echt" and _w[0][2] == "admin.echt", _w)
check("… ohne Freigabe-Code und ohne Regeltext",
      bool(_w) and not _w[0][1].get("nachweis") and not _w[0][1].get("text"), _w)
check("⚠ Zahnrad wird sofort neu gemessen (gemerkter Stand verworfen)",
      ns["_admin_badge_stand"]["ts"] == 0.0, ns["_admin_badge_stand"])
check("Antwort nennt das Zuruecksetzen", r.inhalt.get("warnung") == {"ok": True, "entfernt": 7}, r.inhalt)

# Broker scheitert: die Liste bleibt geleert, die Antwort sagt es, das Zahnrad bleibt
broker.antwort = lambda a: {"ok": False, "error": "weg"}
ns["_admin_badge_stand"]["ts"] = 123.0
r = asyncio.run(ns["broker_ausgang_leeren"](Anfrage(), user="admin.echt"))
check("Broker scheitert: Liste trotzdem geleert (ok), warnung.ok false",
      r.status_code == 200 and r.inhalt.get("ok") is True and r.inhalt.get("warnung", {}).get("ok") is False,
      r.inhalt)
check("Broker scheitert: gemerkter Zahnrad-Stand bleibt", ns["_admin_badge_stand"]["ts"] == 123.0,
      ns["_admin_badge_stand"])


async def _wirft(*a, **k):
    raise ConnectionError("Socket weg")
_call_vor = sys.modules["backend.broker_client"].call
sys.modules["backend.broker_client"].call = _wirft
try:
    try:
        r = asyncio.run(ns["broker_ausgang_leeren"](Anfrage(), user="admin.echt"))
        erg = (r.status_code, r.inhalt)
    except Exception as e:  # noqa: BLE001
        erg = ("wirft", repr(e))
finally:
    sys.modules["backend.broker_client"].call = _call_vor
check("Broker wirft: kein Wurf, Liste geleert, warnung.ok false",
      erg[0] == 200 and erg[1].get("ok") is True and erg[1].get("warnung", {}).get("ok") is False, erg)
broker.antwort = lambda a: {"ok": True, "entfernt": 0}
DATEI.parent.chmod(0o500)
try:
    if os.geteuid() == 0:
        print("  (als root: Schreibfehler nicht herstellbar, Pruefung entfaellt)")
    else:
        akt.clear()
        try:
            r = asyncio.run(ns["broker_ausgang_leeren"](Anfrage(), user="admin.echt"))
            erg = (r.status_code, r.inhalt)
        except Exception as e:  # noqa: BLE001
            erg = ("wirft", repr(e))
        check("Schreibfehler: Fehler gemeldet (kein Wurf), nichts protokolliert",
              erg[0] == 500 and erg[1].get("ok") is False and akt == [], (erg, akt))
finally:
    DATEI.parent.chmod(0o700)

shutil.rmtree(SK, ignore_errors=True)
print(f"\nERGEBNIS: {OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
