#!/usr/bin/env python3
"""Waechter: Schleifenbremse eines Agentenlaufs (backend/laufschleife.py).

Vorfall ECHT 2026-12-25: "sende das Ergebnis per email an <Adresse ohne @>" –
dreimal dieselbe Adresssuche, Abbruch, und statt einer Auskunft zur Mail kam noch
einmal die Ticketliste der VORIGEN Frage. Geprueft wird:
  1. das Modul (Zaehlung, Hinweis nur bei gleichem Ergebnis, Abschlussanweisung);
  2. die Werkzeugtexte des E-Mail-Skills: eine vertippte Adresse ist kein Name;
  3./4. echte Laeufe von run_task und run_task_headless mit Attrappe: Hinweis nach
     dem zweiten Aufruf, Abbruch vor dem dritten, die Abschlussanweisung traegt den
     AKTUELLEN Auftrag und nicht die "urspruengliche Frage".

``backend.config`` nur als Attrappe, Ablagen im Sandkasten.
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen (z. B. ohne fastapi).
"""

import asyncio
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

_ok = 0
_fail = 0


def pruefe(bedingung, text, detail=""):
    global _ok, _fail
    if bedingung:
        _ok += 1
        print(f"  ✓ {text}")
    else:
        _fail += 1
        print(f"  ✗ {text}" + (f" – {detail}" if detail else ""))


def ende(code=None):
    print(f"\n{_ok} ok, {_fail} Fehler")
    sys.exit(code if code is not None else (1 if _fail else 0))


# ═════════════════════════════════════════════════════════════════════════════
from backend import laufschleife as LS  # noqa: E402

TREFFER = "1 Treffer zu 'Erika Beispiel':\n- Beispiel Erika <erika@beispiel.de>"

print("\n=== 1. Modul ===")
b = LS.Schleifenbremse()
S = [("suche", {"name": "x", "limit": 5})]
pruefe([bool(b.schritt(S)) for _ in range(3)] == [False, False, True],
       "Abbruch beim dritten gleichen Schritt in Folge, nicht frueher")
b = LS.Schleifenbremse()
_f = [bool(b.schritt(s)) for s in (S, S, [("suche", {"name": "y"})], S, S)]
pruefe(not any(_f), "ein anderer Schritt dazwischen setzt die Zaehlung zurueck", str(_f))
b = LS.Schleifenbremse()
_f = [bool(b.schritt(s)) for s in (S, [("suche", {"limit": 5, "name": "x"})], S)]
pruefe(_f[2], "die Reihenfolge der Angaben spielt keine Rolle")
b = LS.Schleifenbremse()
_h = [b.wiederholt("suche", {"name": "x"}, r) for r in ("A", "A", "B", "B")]
pruefe(_h == [False, True, False, True],
       "Hinweis nur bei gleichem Aufruf UND gleichem Ergebnis", str(_h))
from backend import werkzeug_rahmen as WR  # noqa: E402
_r = WR.rahmen("suche\nBenutzer: x", "Inhalt", "ABCD1234", True)
_nach = _r.split("[ENDE", 1)[-1] if "[ENDE" in _r else ""
pruefe("Aufruf (sucheBenutzer:x mit" in _nach and "Wiederhole ihn nicht" in _nach,
       "der Hinweis nennt Werkzeug (bereinigt) und Folge, hinter dem Rahmen", _nach[-300:])
pruefe("Wiederhole ihn nicht" not in WR.rahmen("suche", "Inhalt", "ABCD1234"),
       "ohne Wiederholung kein Hinweis im Rahmen")
pruefe(not b.wiederholt("suche", {"name": "z"}, "B"), "andere Angaben: kein Hinweis")
b.wiederholt("suche", {"name": "x"}, "GEHEIMER-INHALT")
pruefe("GEHEIMER-INHALT" not in repr(vars(b)), "Ergebnisse werden nur als Abdruck gemerkt")
pruefe(bool(LS.signatur("x", object())), "nicht darstellbare Angaben werfen nicht")

_a = LS.abschluss_anweisung("Sende es an x.ybeispiel.de", [
    {"tool": "suche", "success": True}, {"tool": "suche", "success": False}], schleife=True)
pruefe("Sende es an x.ybeispiel.de" in _a, "Abschluss: der aktuelle Auftrag steht woertlich darin")
pruefe("urspr" not in _a.lower(), 'Abschluss: keine "urspruengliche Frage"')
pruefe("suche (2-mal, davon 1 mit Fehler)" in _a, "Abschluss: ausgefuehrte Werkzeuge mit Zahl", _a)
pruefe("angehalten" in _a and "angehalten" not in LS.abschluss_anweisung("x"),
       "Abschluss: der Schleifengrund steht nur bei einer Schleife")
pruefe("Werkzeuge: keine" in LS.abschluss_anweisung("x"), "Abschluss: ohne Werkzeuge steht 'keine'")
_l = LS.abschluss_anweisung("ANFANG" + "a" * 9000 + "ENDE")
pruefe("ENDE" in _l and "ANFANG" not in _l and len(_l) < 9000,
       "langer Auftrag: gekuerzt wird vorn (Anhangstext), das Getippte bleibt")

print("\n=== 2. E-Mail-Skill: vertippte Adresse ===")
import ast  # noqa: E402
_q = ast.parse((ROOT / "skills/email/main.py").read_text(encoding="utf-8"))
_k = {}
for _n in _q.body:
    if isinstance(_n, ast.Assign) and isinstance(_n.targets[0], ast.Name):
        try:
            _k[_n.targets[0].id] = ast.literal_eval(_n.value)
        except ValueError:
            pass
if "_AN_BASIS" not in _k or "_AN_MASKE" not in _k:
    print("ABBRUCH: Empfaengertexte des E-Mail-Skills nicht gefunden")
    ende(2)
pruefe("unvollstaendige ADRESSE" in _k["_AN_BASIS"] and "KEIN Name" in _k["_AN_BASIS"],
       "jedes Empfaengerfeld: eine unvollstaendige Adresse ist kein Name")
pruefe("auf keine andere Adresse" in " ".join(_k["_AN_BASIS"].split()),
       "… und es wird auf keine andere Adresse ausgewichen")
pruefe("Adresse unvollstaendig" in _k["_AN_MASKE"], "email_senden: dann bleibt das Feld leer (Maske)")

print("\n=== 3. Chat-Weg: echte run_task-Laeufe mit Attrappe ===")
try:
    # Attrappe fuer backend.config VOR jedem Backend-Import (der echte Import
    # schriebe die Live-settings.json); dispatch_pruefstand stellt sie.
    from lib import dispatch_pruefstand as _P
    # Die Attrappe liefert fuer GROSS geschriebene Werte "" – die Schrittgrenze
    # braucht eine Zahl (Wert wie die Vorgabe in config.py).
    _P.CFG.MAX_AGENT_STEPS = 40
    import backend.llm  # noqa: F401
except Exception as e:  # noqa: BLE001
    print(f"ABBRUCH: backend.llm nicht ladbar ({type(e).__name__}: {e})")
    ende(2)
try:
    import fastapi  # noqa: F401
    from backend import agent as A
    from backend.llm import LLMResponse
    from google.genai import types
except Exception as e:  # noqa: BLE001
    print(f"ABBRUCH: Laeufe brauchen fastapi/google-genai ({type(e).__name__}: {e}) "
          "– im venv ausfuehren")
    ende(2)

if type(sys.modules["backend.config"].config).__name__ != "CfgAttrappe":
    print("ABBRUCH: backend.config ist nicht die Attrappe – der echte Import schriebe "
          "die Live-settings.json")
    ende(2)

class WSAttrappe:
    def __init__(self):
        self.nachrichten = []

    async def send_json(self, msg):
        self.nachrichten.append(msg)

    def antworten(self):
        return [m["message"] for m in self.nachrichten
                if m.get("type") == "status" and m.get("highlight")
                and not m.get("intermediate")]

    def alle_texte(self):
        return [m.get("message", "") for m in self.nachrichten]


def teil(text):
    return types.Part.from_text(text=text)


def aufruf(name, **args):
    return types.Part.from_function_call(name=name, args=args)


def _texte(contents):
    out = []
    for c in contents or []:
        for p in (getattr(c, "parts", None) or []):
            if getattr(p, "text", None):
                out.append(p.text)
            fr = getattr(p, "function_response", None)
            if fr is not None:
                out.append(str((fr.response or {}).get("result", "")))
    return out


class Stub:
    """Liefert vorgegebene Antworten der Reihe nach (echte generate_response-Form)."""

    def __init__(self, folge):
        self.folge = list(folge)
        self.aufrufe = []

    async def generate_response(self, model=None, system_prompt=None, contents=None,
                                tools=None, **kw):
        self.aufrufe.append({"tools": bool(tools), "texte": _texte(contents)})
        parts = self.folge.pop(0) if self.folge else [teil("Standardantwort")]
        return LLMResponse(parts=parts, raw=None, usage={})


class Suche:
    """Steht fuer email_adresse_suchen: liefert ``antworten`` der Reihe nach."""
    name = "testsuche"
    supports_streaming = False

    def __init__(self):
        self.laeufe, self.antworten = 0, []

    async def execute(self, **kw):
        self.laeufe += 1
        return self.antworten.pop(0) if self.antworten else TREFFER


# Verlauf in ein Wegwerf-Verzeichnis (run_task und _run_headless schreiben
# nach data/logs/conv) – nachgewiesen, sonst Exit 2.
from backend import conv_log as _CL  # noqa: E402
_SAND = Path(tempfile.mkdtemp(prefix="laufschleife_conv_"))
_ECHT_CONV = _CL._CONV_DIR
_CL._CONV_DIR = _SAND / "conv"
_CL._INDEX = _CL._CONV_DIR / "index.jsonl"
_CL._OLD_FILE = _SAND / "conv_log.json"
if _CL._CONV_DIR.resolve() == _ECHT_CONV.resolve() or \
        _SAND not in _CL._CONV_DIR.resolve().parents:
    print("ABBRUCH: conv_log zeigt nicht in das Wegwerf-Verzeichnis.")
    ende(2)
# Weitere Ablagen eines Laufs (Token-Statistik, Fehlerlog, Audit) ebenfalls in
# den Sandkasten – wie test_log_kontext.
try:
    from backend import telemetry as _TEL, token_verbrauch as _TV, audit_log as _AL
    _TV._DIR = _SAND / "token"
    _TEL._ERRORS_FILE = _SAND / "telemetry_errors.json"
    _TEL._STATS_FILE = _SAND / "telemetry_stats.json"
    _TEL.tracer = _TEL.JarvisTracer()
    _AL.AUDIT_FILE = _SAND / "audit.jsonl"
except Exception as e:  # noqa: BLE001
    print(f"ABBRUCH: Ablagen nicht umlenkbar ({type(e).__name__}: {e})")
    ende(2)
for _pf in (_TV._DIR, _TEL._ERRORS_FILE, _AL.AUDIT_FILE):
    if _SAND not in Path(_pf).resolve().parents:
        print(f"ABBRUCH: Ablage zeigt nicht in den Sandkasten: {_pf}")
        ende(2)

_halter = {"s": None}
A.get_provider = lambda *a, **kw: _halter["s"]
A.JarvisAgent.LLM_PROVIDER = property(lambda self: "openai_compatible")
_agent = A.JarvisAgent()
_werkzeug = Suche()
AUFTRAG = "sende das Ergebnis per email an erika.beispielbeispiel.de"
VORIGE = "Liste 5 Tickets auf"
SUCHE = lambda: [aufruf("testsuche", person="Erika Beispiel")]  # noqa: E731


def lauf(folge, headless=False, antworten=(), vorher=False):
    stub = Stub(folge)
    _halter["s"] = stub
    _agent.provider = stub
    _agent.tools_map["testsuche"] = _werkzeug
    ws = WSAttrappe()
    try:
        if headless:
            _werkzeug.laeufe, _werkzeug.antworten = 0, list(antworten)
            return asyncio.run(_agent.run_task_headless(AUFTRAG)), ws, stub

        async def beide():
            _agent._user_histories.clear()
            if vorher:
                await _agent.run_task(VORIGE, ws, username="jarvis")
                stub.aufrufe.clear()
                ws.nachrichten.clear()
            _werkzeug.laeufe, _werkzeug.antworten = 0, list(antworten)
            return await _agent.run_task(AUFTRAG, ws, username="jarvis")
        return asyncio.run(beide()), ws, stub
    finally:
        _agent.tools_map.pop("testsuche", None)


def schritte(stub):
    return [a for a in stub.aufrufe if a["tools"]]


def hinweise(a):
    return sum("Genau dieser Aufruf (testsuche" in t for t in a["texte"])


def abschluss(stub):
    return [a for a in stub.aufrufe if not a["tools"] and a["texte"]
            and "AKTUELLE Auftrag" in a["texte"][-1]]


OFFEN = "Die E-Mail wurde nicht gesendet: in der Adresse fehlt das @."
ergebnis, ws, stub = lauf([[teil("Ticketliste ALT")], SUCHE(), SUCHE(), SUCHE(), [teil(OFFEN)]],
                          vorher=True)
if len(schritte(stub)) < 3 or not any("ALT" in t for t in stub.aufrufe[0]["texte"]):
    print("ABBRUCH: Lage des Vorfalls nicht hergestellt (Vorfrage im Verlauf, Suchen): "
          f"{len(schritte(stub))} Schritte")
    ende(2)
_s = schritte(stub)
pruefe(_werkzeug.laeufe == 2, "Chat: der dritte gleiche Aufruf laeuft nicht mehr", f"{_werkzeug.laeufe}x")
pruefe(hinweise(_s[1]) == 0 and hinweise(_s[2]) == 1,
       "Chat: nach dem ZWEITEN gleichen Ergebnis steht der Hinweis in der Anfrage",
       f"{hinweise(_s[1])}/{hinweise(_s[2])}")
_erg = [t for t in _s[2]["texte"] if "Genau dieser Aufruf" in t]
pruefe(bool(_erg) and _erg[0].rfind("ENDE WERKZEUGERGEBNIS") < _erg[0].find("Genau dieser Aufruf"),
       "Chat: der Hinweis steht HINTER dem Rahmen, nicht im Fremdtext")
_ab = abschluss(stub)
pruefe(len(_ab) == 1, "Chat: genau eine Abschlussanfrage ohne Werkzeuge", f"{len(_ab)}")
_t = _ab[0]["texte"][-1] if _ab else ""
pruefe(AUFTRAG in _t and VORIGE not in _t, "Chat: sie nennt den AKTUELLEN Auftrag, nicht den vorigen")
pruefe("testsuche (2-mal)" in _t and "angehalten" in _t,
       "Chat: … samt ausgefuehrten Werkzeugen und Schleifengrund", _t[:300])
pruefe(any(OFFEN in t for t in ws.antworten()), "Chat: die Auskunft kommt beim Benutzer an")
pruefe(sum("Auftrag angehalten" in t for t in ws.antworten()) == 1,
       "Chat: der Vermerk 'Auftrag angehalten' steht genau einmal dabei")
# Der Vorfall selbst: das Modell wiederholt trotz Anweisung die alte Antwort (live 1 von 8).
ergebnis, ws, stub = lauf([[teil("Ticketliste ALT")], SUCHE(), SUCHE(), SUCHE(),
                           [teil("Ticketliste ALT")]], vorher=True)
_z = [t for t in ws.antworten() if "Ticketliste ALT" in t]
pruefe(len(_z) == 1 and _z[0].startswith("**Auftrag angehalten"),
       "Chat: auch dann erfaehrt der Benutzer VOR der Antwort, dass angehalten wurde", str(_z)[:200])

ergebnis, ws, stub = lauf([SUCHE(), SUCHE(), [teil(OFFEN)]])
pruefe(len(schritte(stub)) == 3 and not abschluss(stub),
       "Chat: folgt das Modell dem Hinweis, gibt es keinen Abbruch")
pruefe(not any("angehalten" in t for t in ws.antworten()), "Chat: … und auch keinen Vermerk")
ergebnis, ws, stub = lauf([SUCHE(), SUCHE(), [teil("Fertig.")]], antworten=["laeuft 10 %", "laeuft 90 %"])
pruefe(_werkzeug.laeufe == 2 and all(hinweise(a) == 0 for a in stub.aufrufe),
       "Chat: aendert sich das Ergebnis, kommt kein Hinweis (Fortschritt abfragen)")

# Der letzte Modellaufruf bricht selbst ab oder bleibt leer (live gesehen, 1 von 8)
from backend.llm import HINWEIS_UNVOLLSTAENDIG  # noqa: E402
for _art, _letzte in (("bricht ab", [teil(HINWEIS_UNVOLLSTAENDIG)]), ("bleibt leer", [teil(" ")])):
    ergebnis, ws, stub = lauf([SUCHE(), SUCHE(), SUCHE(), _letzte])
    _alle = " ".join(ws.antworten())
    pruefe("nicht abgeschlossen" in _alle and "testsuche (2-mal)" in _alle
           and "max_tokens" not in _alle and "Auftrag angehalten:" not in _alle,
           f"Chat: letzter Aufruf {_art} -> feste Auskunft ohne Modell", _alle[:200])
pruefe(LS.feste_auskunft([], "en").startswith("I stopped") and "none" in LS.feste_auskunft([], "fr"),
       "feste Auskunft: andere Sprachen bekommen Englisch")
pruefe(LS.feste_auskunft()[0].isalpha(), "feste Auskunft beginnt nicht mit einem Emoji (bliebe nicht stehen)")

print("\n=== 4. Weg ohne Oberflaeche: run_task_headless ===")
ausgabe, ws, stub = lauf([SUCHE() for _ in range(3)] + [[teil(OFFEN)]], headless=True)
pruefe(_werkzeug.laeufe == 2, "headless: Abbruch vor dem dritten gleichen Aufruf", f"{_werkzeug.laeufe}x")
_s = schritte(stub)
pruefe(len(_s) == 3 and hinweise(_s[2]) == 1, "headless: Hinweis nach dem zweiten gleichen Ergebnis")
_ab = abschluss(stub)
pruefe(len(_ab) == 1 and AUFTRAG in _ab[0]["texte"][-1] and "angehalten" in _ab[0]["texte"][-1],
       "headless: die Abschlussanfrage nennt Auftrag und Schleifengrund", f"{len(_ab)}")
pruefe(OFFEN in str(ausgabe) and str(ausgabe).count("Auftrag angehalten") == 1,
       "headless: Auskunft und Vermerk stehen in der Ausgabe", str(ausgabe)[:200])
ausgabe, ws, stub = lauf([SUCHE() for _ in range(3)] + [[teil('{"ok": false}')]], headless=True)
pruefe('{"ok": false}' in str(ausgabe) and "angehalten" not in str(ausgabe),
       "headless: eine maschinenlesbare Antwort bleibt unveraendert", str(ausgabe)[:200])
ausgabe, ws, stub = lauf([SUCHE() for _ in range(3)] + [[teil(HINWEIS_UNVOLLSTAENDIG)]], headless=True)
pruefe("nicht abgeschlossen" in str(ausgabe) and "max_tokens" not in str(ausgabe)
       and "Auftrag angehalten:" not in str(ausgabe),
       "headless: bricht der letzte Aufruf ab, kommt die feste Auskunft", str(ausgabe)[:200])
ausgabe, ws, stub = lauf([SUCHE(), [teil(OFFEN)]], headless=True)
pruefe("angehalten" not in str(ausgabe), "headless: ohne Schleife kein Vermerk")

shutil.rmtree(_SAND, ignore_errors=True)
ende()
