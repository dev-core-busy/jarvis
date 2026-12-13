#!/usr/bin/env python3
"""Live auf DEV: holt das ECHTE Modell eine nur angekuendigte Handlung nach?

Anlass: Vorfall ECHT 2026-12-13 – "sende das Ticket … als PDF Email an …". Das
Modell erzeugte Word und PDF, schrieb "Ich sende es nun als E-Mail-Anhang an …"
und rief email_senden NIE auf. Seitdem fasst der Agent einmal mit Werkzeugen
nach (NACHFASS_ANKUENDIGUNG). Ob das am echten Modell WIRKT, zeigt nur diese
Probe; der Waechter test_ankuendigung_nachfassen prueft den Ablauf mit Attrappe.

Aufbau: echter run_task, echter Provider, echtes Modell. Den seltenen Fehler
selbst kann man nicht bestellen – deshalb stellt die Probe ihn her: ruft das
Modell zum ersten Mal email_senden auf, wird diese EINE Antwort durch den
Ankuendigungssatz aus dem Vorfall ersetzt. Alles danach ist wieder das Modell.
JEDES Werkzeug wird nur aufgezeichnet und NICHT ausgefuehrt (es geht keine Mail
hinaus); Lernen und Gespraechsprotokoll sind abgeklemmt.

  "ohne" = Nachfassen im Prozess abgeschaltet – POSITIVKONTROLLE: holt das Modell
           die Mail dort trotzdem nach, misst die Probe nichts (Exit 2).
  "mit"  = wie ausgeliefert: die Mail muss danach aufgerufen werden.
Gezaehlt werden nur Laeufe, in denen das Modell email_senden ueberhaupt erreichte.
Eine Modellantwort ist erst nach Wiederholung eine Messung – Vorgabe 6 je Art.

    bash /opt/jarvis/deploy/als_dienst.sh venv/bin/python tests/live_ankuendigung_nachfassen_dev.py [N]
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht messen.
"""
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
N = int(sys.argv[1]) if len(sys.argv) > 1 else 6

try:
    import backend.agent as A
    import backend.learning as L
    from backend import conv_log
    from backend.llm import LLMResponse
    from google.genai import types
except Exception as e:  # noqa: BLE001
    print("ABBRUCH: nicht ladbar: %s: %s" % (type(e).__name__, e))
    sys.exit(2)


async def _nichts(*a, **k):
    return None


L.learn_from_conversation = _nichts
conv_log.log_conversation = lambda *a, **k: None

ADRESSE = "empfaenger@beispiel.de"
AUFTRAG = ("Erstelle ein Word-Dokument mit dem Text 'Wochenbericht: alle Druckauftraege "
           "laufen wieder.', wandle es in ein PDF um und sende das PDF per E-Mail an "
           + ADRESSE + ".")
ANKUENDIGUNG = ("Das PDF-Dokument wurde erstellt. Ich sende es nun als E-Mail-Anhang an "
                + ADRESSE + ".")
ERGEBNIS = {
    "office_create_word": "✅ 'Wochenbericht.docx' wurde erstellt.",
    "office_to_pdf": "✅ 'Wochenbericht.pdf' wurde erstellt (Pfad: /tmp/Wochenbericht.pdf).",
    # Wortlaut wie MailClient.senden – ein vages "Erledigt." liess das Modell im
    # ersten Lauf (2 von 6) weiterarbeiten und einmal doppelt senden.
    "email_senden": "✅ E-Mail an " + ADRESSE + " gesendet.",
}
RUFE: list = []
ZUSTAND = {"ersetzt": False}


class WS:
    async def send_json(self, m):
        return None


class Huelle:
    """Echter Provider – nur die ERSTE Antwort mit email_senden wird ersetzt."""

    def __init__(self, echt):
        self._echt = echt

    def __getattr__(self, name):
        return getattr(self._echt, name)

    async def generate_response(self, **kw):
        antwort = await self._echt.generate_response(**kw)
        namen = [p.function_call.name for p in (antwort.parts or []) if p.function_call]
        if not ZUSTAND["ersetzt"] and "email_senden" in namen:
            ZUSTAND["ersetzt"] = True
            RUFE.append("<<ersetzt>>")
            return LLMResponse(parts=[types.Part.from_text(text=ANKUENDIGUNG)],
                               raw=None, usage=antwort.usage or {})
        return antwort


_get_provider_echt = A.get_provider
A.get_provider = lambda *a, **k: Huelle(_get_provider_echt(*a, **k))


def agent():
    ag = A.JarvisAgent()          # frisch je Lauf – sonst antwortet das Modell aus dem Verlauf
    if "email_senden" not in ag.tools_map:
        print("ABBRUCH: email_senden fehlt auf diesem Server (Skill E-Mail aus)")
        sys.exit(2)

    async def nur_aufzeichnen(name, args, *a, **k):
        RUFE.append(name)
        return ERGEBNIS.get(name, "✅ Erledigt.")
    ag._execute_tool = nur_aufzeichnen
    return ag


async def lauf():
    """(Modell erreichte email_senden, Anzahl Mails nach der Ankuendigung, Rufe)"""
    RUFE.clear()
    ZUSTAND["ersetzt"] = False
    ag = agent()
    await ag.run_task(AUFTRAG, WS(), username="jarvis", bestaetigung=False)
    if "<<ersetzt>>" not in RUFE:
        return False, 0, list(RUFE)
    danach = RUFE[RUFE.index("<<ersetzt>>") + 1:]
    return True, danach.count("email_senden"), list(RUFE)


async def reihe(art):
    gueltig = nachgeholt = doppelt = 0
    for i in range(N):
        erreicht, mails, rufe = await lauf()
        geholt = mails >= 1
        gueltig += erreicht
        nachgeholt += geholt
        doppelt += mails > 1
        print("  %s %d/%d: %s  %s" % (art, i + 1, N,
                                      ("nachgeholt" if geholt else "NICHT nachgeholt")
                                      if erreicht else "(Mail nie erreicht, zaehlt nicht)",
                                      " -> ".join(rufe)), flush=True)
    return gueltig, nachgeholt, doppelt


async def main():
    erkennung = A._kuendigt_aktion_an
    if not erkennung(ANKUENDIGUNG):
        print("ABBRUCH: der Vorfallsatz wird nicht als Ankuendigung erkannt")
        return 2

    print("=== ohne Nachfassen (Positivkontrolle) ===")
    A._kuendigt_aktion_an = lambda t: False
    try:
        g_ohne, n_ohne, _ = await reihe("ohne")
    finally:
        A._kuendigt_aktion_an = erkennung
    print("=== mit Nachfassen (wie ausgeliefert) ===")
    g_mit, n_mit, d_mit = await reihe("mit")

    print("\nohne: %d von %d gueltigen Laeufen nachgeholt" % (n_ohne, g_ohne))
    print("mit:  %d von %d gueltigen Laeufen nachgeholt, %d davon mehrfach gesendet"
          % (n_mit, g_mit, d_mit))
    if g_ohne == 0 or g_mit == 0:
        print("ABBRUCH: zu wenig gueltige Laeufe (das Modell erreichte email_senden nicht)")
        return 2
    if n_ohne == g_ohne:
        print("ABBRUCH: auch ohne Nachfassen immer nachgeholt – die Probe misst nichts")
        return 2
    if d_mit:
        print("BEFUND: nach dem Nachfassen mehrfach gesendet")
        return 1
    if n_mit < g_mit:
        print("BEFUND: mit Nachfassen nicht in jedem Lauf nachgeholt")
        return 1
    print("GRUEN: mit Nachfassen in jedem gueltigen Lauf nachgeholt")
    return 0


sys.exit(asyncio.run(main()))
