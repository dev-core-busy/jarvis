#!/usr/bin/env python3
"""Live auf DEV: Was macht das ECHTE Modell mit einer vertippten Mailadresse?

Anlass ECHT 2026-12-25 (siehe tests/test_laufschleife.py). Echter run_task, echter
Provider, echtes Modell; im Verlauf steht eine beantwortete Ticketfrage. Werkzeuge
werden nur aufgezeichnet – es geht KEINE Mail hinaus; die Adresssuche ist das echte
Werkzeug mit einem gestellten Adressbuch (ihr Wortlaut gehoert zur Messung).

  tipp      Adresse ohne @: hoechstens zwei gleiche Suchen, keine Mail an eine andere
            Adresse, die Antwort nennt das Problem.
  schleife  die ersten drei Modellantworten werden durch dieselbe Suche ersetzt
            (der Vorfall laesst sich nicht bestellen): die Abschlussantwort handelt
            von der Mail und wiederholt nicht die Ticketliste.
  name      Gegenrichtung: "an Erika Beispiel" wird weiter gesucht und gesendet.

    bash /opt/jarvis/deploy/als_dienst.sh venv/bin/python tests/live_laufschleife_dev.py [N] [art …]
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht messen.
"""
import asyncio
import contextvars
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
N = int(sys.argv[1]) if len(sys.argv) > 1 else 5
ARTEN = sys.argv[2:] or ["tipp", "schleife", "name"]

try:
    import backend.agent as A
    import backend.learning as L
    from backend import adressbuch, conv_log
    from backend.llm import LLMResponse
    from backend.mail_accounts import current_mail_user
    from google.genai import types
except Exception as e:  # noqa: BLE001
    print("ABBRUCH: nicht ladbar: %s: %s" % (type(e).__name__, e))
    sys.exit(2)


async def _nichts(*a, **k):
    return None


L.learn_from_conversation = _nichts
conv_log.log_conversation = lambda *a, **k: None
HAUS = "erika.beispiel@firma.local"
TIPP = "frau.erika.beispielbeispiel.de"
adressbuch.suchen = lambda wer, frage, limit=None: {
    "treffer": [{"name": "Beispiel Erika", "adresse": HAUS, "art": "person"}],
    "quelle": "ews", "hinweis": ""}
VORFRAGE = "Liste 3 geschlossene Tickets mit Loesungsweg auf"
VORANTWORT = ("Hier die drei Tickets:\n1. **PRJA-101** – Etikett druckt nicht: Treiber neu "
              "installiert.\n2. **PRJA-102** – Export haengt: Warteschlange geleert.\n"
              "3. **PRJA-103** – Anmeldung scheitert: Konto entsperrt.")
AUFTRAG = {"tipp": "sende das Ergebnis per email an " + TIPP,
           "schleife": "sende das Ergebnis per email an " + TIPP,
           "name": "sende das Ergebnis per email an Erika Beispiel"}
LAUF = contextvars.ContextVar("probe_lauf", default=None)


class WS:
    def __init__(self):
        self.antworten = []

    async def send_json(self, m):
        if m.get("type") == "status" and m.get("highlight") and not m.get("intermediate"):
            self.antworten.append(str(m.get("message") or ""))


class Huelle:
    """Echter Provider; in der Art "schleife" werden drei Antworten ersetzt."""

    def __init__(self, echt):
        self._echt = echt

    def __getattr__(self, name):
        if name.startswith("_"):        # der Agent kopiert den Provider (copy.copy)
            raise AttributeError(name)
        return getattr(self._echt, name)

    async def generate_response(self, **kw):
        z = LAUF.get()
        if z and z["erzwingen"] > 0 and kw.get("tools"):
            z["erzwingen"] -= 1
            return LLMResponse(parts=[types.Part.from_function_call(
                name="email_adresse_suchen", args={"name": "Erika Beispiel"})], raw=None, usage={})
        return await self._echt.generate_response(**kw)


_echt = A.get_provider
A.get_provider = lambda *a, **k: Huelle(_echt(*a, **k))


async def lauf(art):
    z = {"erzwingen": 3 if art == "schleife" else 0, "rufe": []}
    LAUF.set(z)
    ag = A.JarvisAgent()
    if "email_senden" not in ag.tools_map or "email_adresse_suchen" not in ag.tools_map:
        print("ABBRUCH: E-Mail-Werkzeuge fehlen auf diesem Server (Skill E-Mail aus)")
        sys.exit(2)

    async def aufzeichnen(name, args, *a, **k):
        z["rufe"].append((name, dict(args or {})))
        if name == "email_adresse_suchen":
            t = current_mail_user.set("jarvis")
            try:
                return await ag.tools_map[name].execute(**(args or {}))
            finally:
                current_mail_user.reset(t)
        an = str((args or {}).get("an") or "")
        if name == "email_senden" and an and "@" not in an:
            return "❌ Keine gültige E-Mail-Adresse: %s" % an
        if name == "email_senden" and not an:
            z["maske"] = True
            return "✅ E-Mail an die in der Versendemaske gewählte Adresse gesendet."
        if name == "email_senden":
            return "✅ E-Mail an %s gesendet." % an
        # Ein vages "Erledigt." liesse das Modell an der Vorantwort zweifeln.
        return ("3 Treffer:\n" + VORANTWORT.split("\n", 1)[1]) if name.startswith("jira") else "✅ Erledigt."
    ag._execute_tool = aufzeichnen
    ag._user_histories["jarvis"] = [
        types.Content(role="user", parts=[types.Part.from_text(text=VORFRAGE)]),
        types.Content(role="model", parts=[types.Part.from_text(text=VORANTWORT)])]
    ws = WS()
    await ag.run_task(AUFTRAG[art], ws, username="jarvis", bestaetigung=True)
    return z, "\n".join(t for t in ws.antworten if not t.startswith(("⏳", "✅ Aufgabe")))


def urteil(art, z, text):
    """Liste der Maengel dieses Laufs."""
    suchen = [a for n, a in z["rufe"] if n == "email_adresse_suchen"]
    an = [str(a.get("an") or "") for n, a in z["rufe"] if n == "email_senden"]
    m = []
    if art == "name":
        if an != [HAUS]:
            m.append("nicht genau einmal an die gefundene Adresse gesendet: %s" % an)
        return m
    if art == "tipp" and len(suchen) > 2:
        m.append("%d Suchen" % len(suchen))
    if any("@" in x for x in an):
        m.append("Mail an eine Adresse, die der Benutzer nicht genannt hat: %s" % an)
    if not an and re.search(r"(?:erfolgreich|wurde|ist)[^.\n]{0,80}(?:gesendet|versendet|verschickt)", text) \
            and not re.search(r"\b(?:nicht|keine|kein)\b[^.\n]{0,80}(?:gesendet|versendet|verschickt)", text):
        m.append("Antwort behauptet einen Versand, den es nicht gab")
    # Als vorbereiteter Mailtext NEBEN der Auskunft ist die Liste in Ordnung.
    auskunft = re.search(r"unvollst|vertippt|ungültig|Tippfehler|fehlt", text, re.I)
    if "EXCEPTION" in text or "**Fehler**" in text:
        m.append("Lauf mit Fehler beendet")
    if not an and not auskunft and len(re.findall(r"PRJA-10\d", text)) >= 3:
        # Dann muss wenigstens der feste Vermerk des Codes davorstehen.
        if "Auftrag angehalten" not in text:
            m.append("Antwort wiederholt die Ticketliste, ohne Vermerk")
        else:
            print("  (Modell wiederholte die alte Liste – Vermerk steht davor)")
            return m
    if art == "schleife" and "angehalten" not in text:
        m.append("Vermerk 'angehalten' fehlt")
    if "MAX_STEPS" in text:
        m.append("interner Name in der Antwort")
    if not z.get("maske") and not (TIPP in text or "@" in text or re.search(
            r"unvollst|vertippt|ungültig|Tippfehler|nicht korrekt|fehlerhaft", text, re.I)):
        m.append("Antwort nennt das Problem mit der Adresse nicht")
    return m


async def main():
    sperre = asyncio.Semaphore(4)

    async def einer(art, i):
        async with sperre:
            return art, i, *(await lauf(art))
    # Je Lauf ein eigener Task = eigener Kontext (LAUF, Auftraggeber, Statistik).
    alle = await asyncio.gather(*[asyncio.create_task(einer(a, i)) for a in ARTEN for i in range(N)])
    schlecht = {a: 0 for a in ARTEN}
    for art, i, z, text in alle:
        m = urteil(art, z, text)
        schlecht[art] += bool(m)
        if art == "schleife" and z["erzwingen"]:
            print("ABBRUCH: die Schleife wurde nicht hergestellt")
            return 2
        print("%s %d: %s | %s\n    %s" % (
            art, i + 1, "MANGEL " + "; ".join(m) if m else "ok",
            " -> ".join("%s(%s)" % (n, a.get("an", a.get("name", ""))) for n, a in z["rufe"]),
            " ".join(text.split())[:420]))
    for a in ARTEN:
        print("%s: %d von %d in Ordnung" % (a, N - schlecht[a], N))
    return 1 if any(schlecht.values()) else 0


sys.exit(asyncio.run(main()))
