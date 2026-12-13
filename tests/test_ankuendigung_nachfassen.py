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

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen (z. B. ohne fastapi).
"""

import asyncio
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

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
    from backend.llm import kuendigt_aktion_an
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

pruefe("NACHFASS_ANKUENDIGUNG" in dir(A), "Nachfass-Hinweis ist ein Modulwert von agent")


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

shutil.rmtree(_SAND, ignore_errors=True)
ende()
