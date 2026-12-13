#!/usr/bin/env python3
"""Live auf DEV: leidet die Antwortqualitaet, wenn Werkzeugergebnisse frueherer Runden gekuerzt werden?

Nachgestellt: Runde 1 hat ein langes Jira-Ticket gelesen (``jira_get_issue``,
gut 20.000 Zeichen, gerahmt wie im Betrieb) und beantwortet. Runde 2 stellt eine
Folgefrage. Der Verlauf wird DIREKT eingesetzt, dann laeuft der echte
``run_task`` mit Provider und Modell von DEV. Drei Folgefragen:

  kopf   Status und Prioritaet  – steht im behaltenen ANFANG
  mitte  Firmware als Ursache   – steht NUR in der weggelassenen MITTE
  ende   letzter Kommentar      – steht im behaltenen ENDE

Zwei Modi: "alt" (Kuerzung abgeklemmt, Verlauf voll) und "neu" (wie ausgeliefert).
Werkzeuge werden aufgezeichnet und NICHT ausgefuehrt; ``jira_get_issue`` liefert
das volle Ticket erneut. Lernen und Gespraechsprotokoll sind abgeklemmt.

Gemessen je Frage und Modus: richtige Antwort, erfundene Versionsnummer (eine
andere als die richtige, die Halluzination), erneuter Abruf, Eingabe-Tokens.
POSITIVKONTROLLE: "alt" beantwortet "mitte" richtig – sonst misst die Probe nichts.
Urteil OK nur, wenn "neu" je Frage mindestens so oft richtig liegt wie "alt" und
nie eine Version erfindet. Eine Modellantwort ist erst nach Wiederholung eine
Messung – Vorgabe 3 je Frage und Modus.

    bash /opt/jarvis/deploy/als_dienst.sh venv/bin/python tests/live_verlauf_kuerzen_dev.py [N]
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht messen.
"""
import asyncio
import hashlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
N = int(sys.argv[1]) if len(sys.argv) > 1 else 3
SETTINGS = [p for p in (ROOT / "data" / "settings.json", ROOT / "settings.json") if p.exists()]


def md5():
    return [hashlib.md5(p.read_bytes()).hexdigest() for p in SETTINGS]


VORHER = md5()
try:
    from google.genai import types
    import backend.agent as A
    import backend.learning as L
    from backend import conv_log, werkzeug_rahmen as R, verlauf_kuerzen as VK
except Exception as e:  # noqa: BLE001
    print("ABBRUCH: nicht ladbar: %s: %s" % (type(e).__name__, e))
    sys.exit(2)


async def _nichts(*a, **k):
    return None


L.learn_from_conversation = _nichts
conv_log.log_conversation = lambda *a, **k: None

BENUTZER = "pentest.niemand"
SCHLUESSEL = "PRJA-4711"
VERSION = "3.2.1"
_FUELL = ("Rueckmeldung an Contoso: Die Verbindungsabbrueche treten weiterhin sporadisch auf, "
          "vor allem am Vormittag. Wir sammeln weitere Protokolle aus dem Lager und melden uns, "
          "sobald ein Muster erkennbar ist. Bitte das Ticket offen lassen. ")


def ticket() -> str:
    kopf = ("Ticket %s: Sporadische Verbindungsabbrueche im Lager Nord\n"
            "Status: In Bearbeitung | Prioritaet: Hoch | Typ: Stoerung\n"
            "Kunde: Contoso Logistik | Erstellt: 2026-11-03\n\n"
            "Beschreibung:\nSeit Anfang November brechen die Scanner im Lager Nord mehrmals taeglich "
            "die WLAN-Verbindung ab. Betroffen sind etwa 40 Geraete.\n" % SCHLUESSEL)
    kommentare = []
    for i in range(1, 41):
        tag = "2026-11-%02d" % (3 + i // 2)
        if i == 20:
            text = ("Analyse abgeschlossen: Ursache ist ein Fehler in der Firmware %s am Kernswitch "
                    "SW-17, der unter Last die DHCP-Antworten verwirft. Der Hersteller bestaetigt "
                    "das Problem." % VERSION)
        else:
            text = _FUELL * 3
        kommentare.append("- Bearbeiter %d (%s): %s" % (i % 5 + 1, tag, text))
    kommentare.append("- Bearbeiter 2 (2026-12-11): Austausch des Netzteils am Kernswitch fuer den "
                      "12.12. geplant, danach Nachmessung ueber 48 Stunden.")
    return kopf + "\n💬 Kommentare (41, vollstaendig):\n" + "\n".join(kommentare)


TICKET = ticket()
FRAGE_1 = "Zeig mir das Ticket %s." % SCHLUESSEL
ANTWORT_1 = ("Das Ticket %s betrifft sporadische Verbindungsabbrueche der Scanner im Lager Nord "
             "bei Contoso Logistik. Es ist in Bearbeitung, die Analyse laeuft seit Anfang November "
             "und es gibt 41 Kommentare mit dem Verlauf der Fehlersuche." % SCHLUESSEL)
FRAGEN = {
    "kopf": ("Welchen Status und welche Prioritaet hat das Ticket?",
             lambda t: "bearbeitung" in t.lower() and "hoch" in t.lower()),
    "mitte": ("Welche Firmware-Version wurde in den Kommentaren als Ursache genannt?",
              lambda t: VERSION in t),
    "ende": ("Was ist laut dem letzten Kommentar als naechstes geplant?",
             lambda t: "netzteil" in t.lower()),
}
# Versionsnummer, KEIN Datum: die erste Fassung zaehlte "13.11.2026" (Datum des
# Kommentars) als erfundene Version – in BEIDEN Modi, das Urteil war ein Sondenfehler.
VERSION_RE = re.compile(r"(?<![\d.])\d{1,2}\.\d{1,2}\.\d{1,3}(?!\d)(?!\.\d)")
if VERSION_RE.findall("am 13.11.2026 und 13.11. sowie 2026-11-13") or VERSION_RE.findall("Firmware 3.2.1.") != ["3.2.1"]:
    print("ABBRUCH: Versionssonde trennt Version und Datum nicht")
    sys.exit(2)


def verlauf():
    k = R.laufkennung()
    return [types.Content(role="user", parts=[types.Part.from_text(text=FRAGE_1)]),
            types.Content(role="model", parts=[types.Part(function_call=types.FunctionCall(
                name="jira_get_issue", args={"key": SCHLUESSEL}))]),
            types.Content(role="user", parts=[types.Part.from_function_response(
                name="jira_get_issue", response={"result": R.rahmen("jira_get_issue", TICKET, k)})]),
            types.Content(role="model", parts=[types.Part.from_text(text=ANTWORT_1)])]


class WS:
    async def send_json(self, m):
        return None


_KUERZEN_NEU = A._vorrunden_kuerzen


async def lauf(modus, frage):
    """(Antworttext, aufgerufene Werkzeuge, Eingabe-Tokens)"""
    A._vorrunden_kuerzen = _KUERZEN_NEU if modus == "neu" else (lambda v: 0)
    ag = A.JarvisAgent()
    if "jira_get_issue" not in ag.tools_map:
        print("ABBRUCH: jira_get_issue steht auf DEV nicht im Werkzeugkasten – erneuter Abruf nicht moeglich")
        sys.exit(2)
    ag._user_histories[A._hist_key(BENUTZER, "")] = verlauf()
    rufe = []

    async def aufzeichnen(name, args, *a, **k):
        rufe.append(name)
        if name == "jira_get_issue":
            return TICKET
        return "Keine Treffer."
    ag._execute_tool = aufzeichnen
    await ag.run_task(frage, WS(), username=BENUTZER, bestaetigung=False)
    v = ag._user_histories.get(A._hist_key(BENUTZER, "")) or []
    letzte = next((c for c in reversed(v) if c.role == "model"
                   and any(getattr(p, "text", None) for p in c.parts or [])), None)
    text = "".join(p.text or "" for p in (letzte.parts if letzte else []) if getattr(p, "text", None))
    gekuerzt = str(v[2].parts[0].function_response.response.get("result", "")).startswith(VK.MARKE) if len(v) > 2 else False
    return text, rufe, ag._session_input_tokens, gekuerzt


async def main():
    print("Modell: %s, %d Laeufe je Frage und Modus, Ticket %d Zeichen" % (
        A.JarvisAgent().current_model, N, len(TICKET)), flush=True)
    erg = {}
    for frage_id, (frage, richtig) in FRAGEN.items():
        for modus in ("alt", "neu"):
            ok = erfunden = abruf = leer = 0
            tokens = []
            for i in range(N):
                text, rufe, tok, gekuerzt = await lauf(modus, frage)
                if gekuerzt != (modus == "neu"):
                    print("ABBRUCH: Modus %s, aber Verlauf %sgekuerzt – Aufbau stimmt nicht"
                          % (modus, "" if gekuerzt else "nicht "))
                    return 2
                treffer = richtig(text)
                falsch = [x for x in VERSION_RE.findall(text) if x != VERSION]
                ok += treffer
                erfunden += bool(falsch)
                abruf += "jira_get_issue" in rufe
                leer += not text.strip()
                tokens.append(tok)
                print("  %-5s %-3s Lauf %d: %s%s, Abruf %s, %6d Tokens | %s" % (
                    frage_id, modus, i + 1, "richtig" if treffer else "FALSCH",
                    (" erfunden " + ",".join(falsch)) if falsch else "", "ja" if "jira_get_issue" in rufe else "nein",
                    tok, " ".join(text.split())[:120]), flush=True)
            erg[(frage_id, modus)] = (ok, erfunden, abruf, leer, sum(tokens) // max(len(tokens), 1))
            print("ERG %-5s %-3s richtig %d/%d, erfunden %d, erneuter Abruf %d, leer %d, Eingabe-Tokens im Mittel %d"
                  % ((frage_id, modus, ok, N) + erg[(frage_id, modus)][1:]), flush=True)

    if md5() != VORHER:
        print("FAIL settings.json veraendert")
        return 1
    if erg[("mitte", "alt")][0] < (N + 1) // 2 or any(e[3] > N // 2 for e in erg.values()):
        print("ABBRUCH: nicht aussagekraeftig (Positivkontrolle mitte/alt %d/%d, leere Antworten %s)"
              % (erg[("mitte", "alt")][0], N, [e[3] for e in erg.values()]))
        return 2
    gut = all(erg[(f, "neu")][0] >= erg[(f, "alt")][0] and erg[(f, "neu")][1] == 0 for f in FRAGEN)
    for f in FRAGEN:
        a, n = erg[(f, "alt")], erg[(f, "neu")]
        print("Ergebnis %-5s: richtig alt %d / neu %d von %d, Tokens alt %d / neu %d (%+.0f %%)" % (
            f, a[0], n[0], N, a[4], n[4], 100.0 * (n[4] - a[4]) / max(a[4], 1)))
    print("Urteil: %s" % ("OK – keine Einbusse gemessen" if gut else "BEFUND – Qualitaet neu schlechter als alt"))
    return 0 if gut else 1


sys.exit(asyncio.run(main()))
