#!/usr/bin/env python3
"""Waechter: angekuendigte, aber nicht ausgefuehrte Handlung -> EINMAL nachfassen.

VORFALL (ECHT 2026-12-13): "sende das Ticket … als PDF Email an …". Das Modell
rief jira_get_issue, office_create_word und office_to_pdf auf und schloss mit
"Ich sende es nun als E-Mail-Anhang an …" – ohne Werkzeugaufruf. Der Lauf endete
mit ergebnis=ok, die Mail ging nie hinaus. Der vorhandene Nachschlag
(_empty_finish) half nicht: er greift nicht, sobald ein Download ausgeliefert
wurde, und laeuft OHNE Werkzeuge.

Geprueft wird:
  1. ``llm.kuendigt_aktion_an`` an Saetzen, die es erkennen bzw. in Ruhe lassen
     muss – mit dem Vorfallsatz als Positivkontrolle.
  2. Echte ``run_task``-Laeufe mit Attrappen-Provider: Nachfassen MIT Werkzeugen,
     genau einmal, nicht bei fertigen Antworten oder Rueckfragen, und auch dann,
     wenn vorher schon ein Werkzeug lief.
  3. Echte ``run_task_headless``-Laeufe: dasselbe, und die Ankuendigung steht
     nicht in der Ausgabe des Laufs.

Befund zu 8a825652 (2026-12-18), seitdem zusaetzlich:
  1b. Schlussfloskeln ("Lass mich wissen, ob …", "Let me know whether …",
      "Ich melde mich gleich wieder." …) sind KEINE Ankuendigung; die echten
      Faelle bleiben erkannt. ``ohne_ankuendigung`` schneidet nur den Schluss ab.
  2b. Der Hinweis behauptet nicht, die Handlung sei unterblieben, und steht nach
      dem Lauf nicht mehr im gespeicherten Verlauf (und in keinem spaeteren
      Schritt).
  3b. Headless: endet das Nachfassen OHNE Werkzeugaufruf, bleibt die
      urspruengliche Antwort in der Ausgabe (vorher blieb nur der Nachfass-Satz,
      z. B. ohne die VEMAS-Forecast-Tabelle); mit Werkzeugaufruf bleibt der
      Inhalt vor der Ankuendigung stehen.

``backend.config`` nur als Attrappe (tests/lib/dispatch_pruefstand), Ablagen
des Laufs im Sandkasten – beides per Positivkontrolle belegt.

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
print("\n=== 1. Erkennung (llm.kuendigt_aktion_an) ===")
try:
    # Attrappe fuer backend.config VOR jedem Backend-Import (der echte Import
    # schriebe die Live-settings.json); dispatch_pruefstand stellt sie.
    from lib import dispatch_pruefstand as _P
    # Die Attrappe liefert fuer GROSS geschriebene Werte "" – die Schrittgrenze
    # braucht eine Zahl (Wert wie die Vorgabe in config.py).
    _P.CFG.MAX_AGENT_STEPS = 40
    from backend.llm import kuendigt_aktion_an, ohne_ankuendigung
except Exception as e:  # noqa: BLE001
    print(f"ABBRUCH: backend.llm nicht ladbar ({type(e).__name__}: {e})")
    ende(2)

VORFALL = ("Das Jira-Ticket PRJA-6 wurde als PDF-Dokument erstellt. Ich sende es nun "
           "als E-Mail-Anhang an empfaenger@beispiel.de.")
if not kuendigt_aktion_an(VORFALL):
    # Positivkontrolle: ohne sie waeren alle Pruefungen auf "False" trivial wahr.
    print("  ✗ Positivkontrolle: der Vorfallsatz wird nicht erkannt")
    _fail += 1
    ende(1)
pruefe(True, "Positivkontrolle: der Satz aus dem Vorfall wird erkannt")

ANKUENDIGUNGEN = [
    "Jetzt erstelle ich die Tabelle.",
    "Ich werde die Mail verschicken.",
    "Als Nächstes lege ich das Ticket an.",
    "Ich prüfe jetzt, ob die Datei existiert.",
    "Die PDF liegt vor. Ich schicke sie dir gleich per Mail. Einen Moment bitte.",
    "**Ich verschicke die E-Mail jetzt.**",
    "Lass mich das kurz nachsehen.",
    "I'll send it now.",
    "Let me check the ticket.",
]
for satz in ANKUENDIGUNGEN:
    pruefe(kuendigt_aktion_an(satz), f"erkannt: {satz!r}")

KEINE = [
    "Ich habe die Mail gesendet.",
    "Die E-Mail wurde gesendet.",
    "Soll ich die Mail jetzt senden?",
    "Ich sende sie, sobald du die Adresse nennst.",
    "Ich kann sie dir auch schicken.",
    "Ich habe nun alles erledigt.",
    "Ich bin jetzt fertig.",
    "Ich werde das nicht tun.",
    "Ich warte nun auf deine Bestätigung.",
    "Ich hoffe, das hilft dir jetzt weiter.",
    "Hier ist die Zusammenfassung: 3 Treffer.",
    # Ankuendigung mitten im Text, danach kommt das Ergebnis -> erledigt.
    # Mit einem HANDLUNGSverb ("pruefe"): "sehe" stuende schon auf der
    # Ausschlussliste, dann maesse der Fall die Satzauswahl gar nicht.
    "Ich prüfe jetzt das Ticket.\n\nStatus: Offen\nTyp: Idee\nPrioritaet: mittel\n"
    "Das Ticket ist seit November offen.",
    "",
]
for satz in KEINE:
    pruefe(not kuendigt_aktion_an(satz), f"in Ruhe gelassen: {satz!r}")

print("\n=== 1b. Schlussfloskeln vs. echte Ankuendigungen (Befund zu 8a825652) ===")
# MUSS False: Saetze, die nach Handlung klingen, aber auf den Benutzer warten
# oder Bereitschaft versprechen. Jeder davon loeste vorher ein Nachfassen aus.
FLOSKELN = [
    "Lass mich wissen, ob du weitere Details brauchst.",
    "Lass es mich bitte wissen, wenn du noch etwas brauchst.",
    "Lasst mich wissen, ob ihr mehr Zahlen braucht.",
    "Let me know whether you need more.",
    "Let me know if you need anything else.",
    "Ich stehe jetzt für Rückfragen bereit.",
    "Ich stehe dir gleich danach gerne zur Verfügung.",
    "Ich werde die Entwicklung im Blick behalten.",
    "Ich werde das im Auge behalten.",
    "Ich melde mich gleich wieder.",
    "Ich werde mich dann bei dir melden.",
    "Gib mir einfach Bescheid.",
    "Sag mir bitte Bescheid.",
    "Ich halte dich jetzt auf dem Laufenden.",
    "Ich werde dir gerne weiterhelfen.",
    "I'll be happy to help with anything else.",
    "I'll keep you posted.",
    # Wie im Befund: Inhalt + Floskel am Schluss (VEMAS-Forecast).
    "| Monat | Umsatz |\n|---|---|\n| Jan | 10 |\n\nLass mich wissen, ob du weitere "
    "Details brauchst.",
]
for satz in FLOSKELN:
    pruefe(not kuendigt_aktion_an(satz), f"Floskel in Ruhe gelassen: {satz!r}")

# MUSS True: echte Ankuendigungen – auch solche, die einem Floskelwort nahe
# kommen ("ob" ohne Benutzerbezug, "zur Verfuegung stellen", "let me" + Verb).
ECHT = [
    "Ich sende es nun an empfaenger@beispiel.de.",
    "Jetzt erstelle ich die Tabelle.",
    "Ich werde die Mail verschicken.",
    "Let me check that.",
    "Let me check whether the file exists.",
    "Ich prüfe jetzt, ob die Datei existiert.",
    # "ob du" ist keine Bedingung, wenn das Verb davor eine Handlung ist.
    "Ich prüfe jetzt, ob du Zugriff auf das Projekt hast.",
    "Let me check whether you have access.",
    "Ich stelle dir die Datei jetzt zur Verfügung.",
    "Ich lege das Ticket gleich an.",
]
for satz in ECHT:
    pruefe(kuendigt_aktion_an(satz), f"echte Ankuendigung erkannt: {satz!r}")

TABELLE = "| Monat | Umsatz |\n|---|---|\n| Jan | 10 |"
pruefe(ohne_ankuendigung(TABELLE + "\n\nIch sende ihn jetzt an a@beispiel.de.") == TABELLE,
       "ohne_ankuendigung: der Inhalt vor der Ankuendigung bleibt, nur sie faellt weg")
pruefe(ohne_ankuendigung("Ich sende den Bericht nun an die Adresse.") == "",
       "ohne_ankuendigung: reine Ankuendigung -> leer")
pruefe(ohne_ankuendigung(TABELLE + "\n\nFertig.") == TABELLE + "\n\nFertig.",
       "ohne_ankuendigung: ohne Ankuendigung unveraendert")

# ═════════════════════════════════════════════════════════════════════════════
print("\n=== 2. Chat-Weg: echte run_task-Laeufe mit Attrappe ===")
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
pruefe("NACHFASS_ANKUENDIGUNG" in dir(A), "Nachfass-Hinweis ist ein Modulwert von agent")
# Der Hinweis darf nicht behaupten, die Handlung sei unterblieben (vorher liefen
# evtl. schon Werkzeuge – Doppelausfuehrung), und muss die Pruefung verlangen.
_h = A.NACHFASS_ANKUENDIGUNG.lower()
pruefe("nicht ausgefuehrt wurde" not in _h and "es gab keinen werkzeugaufruf" not in _h,
       "Hinweis behauptet nicht, die Handlung sei in diesem Lauf unterblieben")
pruefe("bereits ausgefuehrt" in _h and "nicht erneut" in _h,
       "Hinweis verlangt die Pruefung, ob die Handlung schon lief (dann nicht erneut)")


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


class SendeWerkzeug:
    """Steht fuer email_senden: zaehlt, wie oft es wirklich ausgefuehrt wurde."""
    name = "testsenden"
    supports_streaming = False

    def __init__(self):
        self.laeufe = 0

    async def execute(self, **kw):
        self.laeufe += 1
        return "gesendet"


# Verlauf in ein Wegwerf-Verzeichnis (run_task und _run_headless schreiben
# nach data/logs/conv) – nachgewiesen, sonst Exit 2.
from backend import conv_log as _CL  # noqa: E402
_SAND = Path(tempfile.mkdtemp(prefix="ankuendigung_conv_"))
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

# Provider ueber get_provider patchen (run_task setzt ihn je Lauf neu) und
# den Anbieter festlegen – wie test_empty_answer, aus denselben Gruenden.
_halter = {"s": None}
A.get_provider = lambda *a, **kw: _halter["s"]
A.JarvisAgent.LLM_PROVIDER = property(lambda self: "openai_compatible")
_agent = A.JarvisAgent()
_werkzeug = SendeWerkzeug()


def lauf(folge):
    stub = Stub(folge)
    _halter["s"] = stub
    _agent.provider = stub
    _agent._user_histories.clear()
    _agent.tools_map["testsenden"] = _werkzeug
    _werkzeug.laeufe = 0
    ws = WSAttrappe()
    try:
        outcome = asyncio.run(_agent.run_task("Sende den Bericht an die Adresse.", ws,
                                              username="jarvis"))
    finally:
        _agent.tools_map.pop("testsenden", None)
    return outcome, ws, stub


def agent(stub):
    """Nur die Schritte des Agenten (mit Werkzeugangebot). Nach einem Werkzeuglauf
    fragt das Hintergrund-Lernen dieselbe Attrappe OHNE Werkzeuge – das ist kein
    Nachfassen und wuerde jede Zaehlung um eins verschieben."""
    return [a for a in stub.aufrufe if a["tools"]]


def hat_nachfass(stub_aufruf):
    return any(A.NACHFASS_ANKUENDIGUNG in t for t in stub_aufruf["texte"])


try:
    outcome, ws, stub = lauf([[teil("Hier ist die Antwort.")]])
except Exception as e:  # noqa: BLE001
    print(f"ABBRUCH: run_task mit Attrappe nicht lauffaehig ({type(e).__name__}: {e})")
    ende(2)
if not stub.aufrufe:
    print("ABBRUCH: die Attrappe wurde nicht befragt (echtes Modell?)")
    ende(2)
pruefe(len(stub.aufrufe) == 1 and outcome == "ok",
       "Normalfall: ein Aufruf, kein Nachfassen", f"{len(stub.aufrufe)} Aufrufe, {outcome}")

# a) Der Vorfall: Ankuendigung ohne Werkzeug -> Nachfassen -> Werkzeug -> Ergebnis
outcome, ws, stub = lauf([
    [teil(VORFALL)],
    [aufruf("testsenden", an="empfaenger@beispiel.de")],
    [teil("Die E-Mail mit dem PDF wurde gesendet.")],
])
pruefe(len(agent(stub)) == 3, "Vorfall: es wird nachgefasst (3 Agentenschritte)",
       f"{len(agent(stub))} Schritte")
pruefe(len(stub.aufrufe) >= 2 and stub.aufrufe[1]["tools"] is True,
       "das Nachfassen bietet WERKZEUGE an (sonst liesse sich nichts nachholen)")
pruefe(len(stub.aufrufe) >= 2 and hat_nachfass(stub.aufrufe[1]),
       "der Nachfass-Hinweis steht in der Anfrage")
pruefe(_werkzeug.laeufe == 1, "die angekuendigte Handlung laeuft danach GENAU einmal",
       f"{_werkzeug.laeufe}x")
pruefe(any("wurde gesendet" in t for t in ws.antworten()),
       "die echte Abschlussantwort kommt beim Benutzer an")
pruefe(not any(VORFALL in t for t in ws.antworten()),
       "die Ankuendigung zaehlt nicht als Endergebnis (intermediate)")
pruefe(outcome == "ok", f"Lauf gilt als erfolgreich ({outcome})")


def verlauf_texte():
    return [t for h in _agent._user_histories.values() for t in _texte(h)]


# Positivkontrolle: der Verlauf ist ueberhaupt gespeichert (sonst waere "kein
# Hinweis darin" trivial wahr).
_vt = verlauf_texte()
if not any("wurde gesendet" in t for t in _vt):
    print("ABBRUCH: gespeicherter Chat-Verlauf nicht gefunden – Pruefung waere trivial")
    ende(2)
pruefe(not any(A.NACHFASS_ANKUENDIGUNG in t for t in _vt),
       "der Nachfass-Hinweis steht nach dem Lauf NICHT im gespeicherten Verlauf",
       str([t[:60] for t in _vt]))
pruefe(any(A.NACHFASS_ERLEDIGT in t for t in _vt),
       "an seiner Stelle steht der neutrale Platzhalter (Rollen wechseln weiter ab)")
pruefe(len(agent(stub)) >= 3 and not hat_nachfass(agent(stub)[2]),
       "der Schritt NACH dem Nachfassen sieht den Hinweis nicht mehr")

# a2) Inhalt + Ankuendigung, Nachfassen ohne Werkzeug: der Inhalt kam beim
# Benutzer an (Chat zeigt ihn sofort), die Nachfass-Antwort gilt als Ergebnis.
outcome, ws, stub = lauf([
    [teil("Umsatz Januar: 10 TEUR.\n\nIch sende den Bericht jetzt an die Adresse.")],
    [teil("Der Versand ist nicht noetig, der Bericht steht oben.")],
])
pruefe(any("Umsatz Januar: 10 TEUR." in t for t in ws.alle_texte()),
       "Chat: der Inhalt der Ankuendigungs-Antwort erreicht den Benutzer")
pruefe(any("Versand ist nicht noetig" in t for t in ws.antworten()),
       "Chat: die Nachfass-Antwort ohne Werkzeug gilt als Ergebnis")
pruefe(not any(A.NACHFASS_ANKUENDIGUNG in t for t in verlauf_texte()),
       "Chat ohne Werkzeug im Nachfassen: Hinweis nicht im gespeicherten Verlauf")

# a3) Floskel am Schluss: KEIN Nachfassen (Befund zu 8a825652)
outcome, ws, stub = lauf([[teil("Hier der Forecast: 10 TEUR.\n\nLass mich wissen, ob "
                                "du weitere Details brauchst.")]])
# Gezaehlt nur Schritte MIT Werkzeugen: ein anderer Rueckfall
# (ist_nur_selbstgespraech -> Nachschlag ohne Werkzeuge) ist nicht Gegenstand.
pruefe(len(agent(stub)) == 1 and not any(hat_nachfass(a) for a in stub.aufrufe),
       "Chat: Schlussfloskel loest kein Nachfassen aus", f"{len(agent(stub))} Schritte")

# b) Nur EINMAL: kuendigt das Modell wieder an, ist Schluss (keine Endlosschleife)
outcome, ws, stub = lauf([
    [teil("Ich sende es nun an die Adresse.")],
    [teil("Ich sende es jetzt sofort.")],
    [teil("darf nie abgefragt werden")],
])
pruefe(len(stub.aufrufe) == 2, "zweite Ankuendigung: kein weiteres Nachfassen",
       f"{len(stub.aufrufe)} Aufrufe")
pruefe(sum(1 for a in stub.aufrufe if hat_nachfass(a)) == 1,
       "der Hinweis wird hoechstens einmal je Lauf gesendet")
pruefe(any("Ich sende es jetzt sofort." in t for t in ws.antworten()),
       "nach dem Nachfassen gilt der Text als Antwort (der Benutzer sieht etwas)")

# c) Fertige Antwort und Rueckfrage: kein Nachfassen
for text in ("Ich habe die E-Mail gesendet.", "Soll ich die E-Mail jetzt senden?"):
    outcome, ws, stub = lauf([[teil(text)]])
    pruefe(len(stub.aufrufe) == 1 and not hat_nachfass(stub.aufrufe[0]),
           f"kein Nachfassen bei {text!r}", f"{len(stub.aufrufe)} Aufrufe")

# d) Wie auf ECHT: vorher lief schon ein Werkzeug, dann die Ankuendigung
outcome, ws, stub = lauf([
    [aufruf("testsenden", an="vorab")],
    [teil("Die Datei ist erstellt. Ich verschicke sie jetzt.")],
    [aufruf("testsenden", an="empfaenger@beispiel.de")],
    [teil("Versendet.")],
])
pruefe(len(agent(stub)) == 4 and hat_nachfass(agent(stub)[2]),
       "auch nach vorherigen Werkzeugschritten wird nachgefasst",
       f"{len(agent(stub))} Schritte")
pruefe(_werkzeug.laeufe == 2, "beide Werkzeugaufrufe liefen", f"{_werkzeug.laeufe}x")

# ═════════════════════════════════════════════════════════════════════════════
print("\n=== 3. Weg ohne Oberflaeche: run_task_headless ===")


def hl_lauf(folge):
    stub = Stub(folge)
    _halter["s"] = stub
    _agent.provider = stub
    _agent.tools_map["testsenden"] = _werkzeug
    _werkzeug.laeufe = 0
    try:
        return asyncio.run(_agent.run_task_headless("Sende den Bericht.")), stub
    finally:
        _agent.tools_map.pop("testsenden", None)


ausgabe, stub = hl_lauf([
    [teil("Ich sende den Bericht nun an die Adresse.")],
    [aufruf("testsenden", an="empfaenger@beispiel.de")],
    [teil("Bericht versendet.")],
])
pruefe(len(agent(stub)) == 3 and hat_nachfass(agent(stub)[1]),
       "headless: Nachfassen mit Werkzeugen", f"{len(agent(stub))} Schritte")
pruefe(_werkzeug.laeufe == 1, "headless: die Handlung laeuft einmal", f"{_werkzeug.laeufe}x")
pruefe("Bericht versendet." in str(ausgabe), "headless: das Ergebnis steht in der Ausgabe",
       str(ausgabe)[:200])
pruefe("Ich sende den Bericht nun" not in str(ausgabe),
       "headless: die Ankuendigung steht NICHT in der Ausgabe", str(ausgabe)[:200])

ausgabe, stub = hl_lauf([
    [teil("Ich sende den Bericht nun.")],
    [teil("Ich sende ihn jetzt.")],
    [teil("darf nie abgefragt werden")],
])
pruefe(len(stub.aufrufe) == 2, "headless: hoechstens einmal nachgefasst",
       f"{len(stub.aufrufe)} Aufrufe")

ausgabe, stub = hl_lauf([[teil("Der Bericht wurde versendet.")]])
pruefe(len(stub.aufrufe) == 1, "headless: fertige Antwort ohne Nachfassen",
       f"{len(stub.aufrufe)} Aufrufe")

# 3b) Befund zu 8a825652: Nachfassen OHNE Werkzeugaufruf -> die urspruengliche
# Antwort (hier die Forecast-Tabelle) bleibt in der Ausgabe.
FORECAST = "| Monat | Forecast |\n|---|---|\n| Jan | 10 TEUR |\n| Feb | 12 TEUR |"
ausgabe, stub = hl_lauf([
    [teil(FORECAST + "\n\nIch sende den Forecast jetzt an die Adresse.")],
    [teil("Ein Versand war nicht beauftragt; der Forecast steht oben.")],
])
pruefe(len(agent(stub)) == 2 and hat_nachfass(agent(stub)[1]),
       "headless 3b: es wurde nachgefasst (Positivkontrolle)", f"{len(agent(stub))} Schritte")
pruefe(FORECAST in str(ausgabe),
       "headless: Nachfassen ohne Werkzeug -> die Tabelle bleibt in der Ausgabe",
       str(ausgabe)[:200])
pruefe("Ein Versand war nicht beauftragt" in str(ausgabe),
       "headless: die Auskunft des Nachfassens steht zusaetzlich darin", str(ausgabe)[:200])

# Nachfassen MIT Werkzeugaufruf: Inhalt bleibt, nur die Ankuendigung faellt weg.
ausgabe, stub = hl_lauf([
    [teil(FORECAST + "\n\nIch sende den Forecast jetzt an die Adresse.")],
    [aufruf("testsenden", an="empfaenger@beispiel.de")],
    [teil("Forecast versendet.")],
])
pruefe(_werkzeug.laeufe == 1, "headless 3b: das Werkzeug lief (Positivkontrolle)",
       f"{_werkzeug.laeufe}x")
pruefe(FORECAST in str(ausgabe) and "Forecast versendet." in str(ausgabe),
       "headless: Nachfassen mit Werkzeug -> Tabelle UND Ergebnis in der Ausgabe",
       str(ausgabe)[:200])
pruefe("Ich sende den Forecast jetzt" not in str(ausgabe),
       "headless: die Ankuendigung selbst steht nicht in der Ausgabe", str(ausgabe)[:200])
pruefe(len(agent(stub)) >= 3 and not hat_nachfass(agent(stub)[2]),
       "headless: der Schritt nach dem Nachfassen sieht den Hinweis nicht mehr")

# Floskel am Schluss: kein Nachfassen, Ausgabe vollstaendig
ausgabe, stub = hl_lauf([[teil(FORECAST + "\n\nLass mich wissen, ob du weitere "
                                         "Details brauchst.")]])
pruefe(len(stub.aufrufe) == 1, "headless: Schlussfloskel loest kein Nachfassen aus",
       f"{len(stub.aufrufe)} Aufrufe")
pruefe(FORECAST in str(ausgabe), "headless: Ausgabe mit Floskel vollstaendig")

# 4) Dateien eines Laufs ohne Chat gehen durch die Anonymisierung am Ausgang
# (Review 2026-12-22) – am echten Lauf gemessen, die Pruefung selbst als Attrappe
# (ihre Wirkung misst test_anonym_ausgang.py).
print("\n=== 4. Headless: Dateien durch die Anonymisierung ===")
from backend import anonym_export as _EX  # noqa: E402
_CAP = "c" * 32 + "__Liste.xlsx"
_gesehen = []


async def _ausliefern(pfad, name, beginn=None):
    _gesehen.append((pfad.name, name, beginn is not None, _wirkung_offen()))
    return _EX.Hinweis(False, "⚠️ Liste.xlsx wurde nicht bereitgestellt.")


def _wirkung_offen():
    return isinstance(A._benutzer_eingabe_cv.get(), dict)


class _Datei(SendeWerkzeug):
    async def execute(self, **kw):
        self.laeufe += 1
        return f"✅ [Liste.xlsx herunterladen](/api/documents/{_CAP})"


_ausl_echt, _werkzeug_echt = _EX.ausliefern, _werkzeug
_EX.ausliefern, _werkzeug = _ausliefern, _Datei()
try:
    folge = [[aufruf("testsenden", an="x")], [teil(f"Hier: [Liste.xlsx](/api/documents/{_CAP})")]]
    ausgabe, _s = hl_lauf(folge)
    pruefe(_gesehen == [(_CAP, "Liste.xlsx", True, True)],
           "geprueft: einmal, mit Beginn, solange der Lauf offen ist", str(_gesehen))
    pruefe("/api/documents/" not in ausgabe and "nicht bereitgestellt" in ausgabe,
           "zurueckgehaltene Datei: kein Link in der Antwort", ausgabe[:200])
    _gesehen.clear()
    hl_lauf([[aufruf("testsenden", an="x")], [teil("Fertig.")]])
    pruefe([g[0] for g in _gesehen] == [_CAP], "auch eine Datei, die nur das Werkzeug nannte", str(_gesehen))
    _gesehen.clear()
    _agent._liefert_aufrufer = True
    hl_lauf([[aufruf("testsenden", an="x")], [teil("Fertig.")]])
    pruefe(not _gesehen, "Short Tracks (liefern selbst aus): nicht doppelt", str(_gesehen))
finally:
    _agent.__dict__.pop("_liefert_aufrufer", None)
    _EX.ausliefern, _werkzeug = _ausl_echt, _werkzeug_echt

shutil.rmtree(_SAND, ignore_errors=True)
ende()
