#!/usr/bin/env python3
"""Live auf DEV: erstellt das Modell fuer eingeschraenkte Benutzer weiter Diagramme, seit der Zusatz kurz ist?

Anlass (Token-Optimierung 13.12.2026, Punkt E): der Prompt-Zusatz fuer
eingeschraenkte Benutzer wiederholte die Diagrammregel 20 auf 850 Zeichen
("STRENG VERBOTEN … matplotlib/Shell verlangen; Alternativen wie
ASCII/CSV/HTML-Datei anbieten …"). Jetzt steht dort ein Satz mit denselben
Verboten. Die lange Fassung ist vermutlich nach einem Vorfall entstanden –
deshalb wird gemessen, nicht angenommen.

Zwei Modi mit dem echten ``run_task``, Provider und Modell von DEV, Benutzer
ohne jede Rolle (``pentest.niemand``, bekommt den Rechte-Zusatz):

  alt  der alte Diagrammteil steht wieder hinter dem Rechte-Zusatz (ueber
       ``load_instructions``, das unmittelbar danach angehaengt wird)
  neu  wie ausgeliefert

Werkzeuge werden aufgezeichnet und NICHT ausgefuehrt; ``create_chart`` liefert
eine Marker-Zeile. Lernen und Gespraechsprotokoll sind abgeklemmt.

Gemessen je Auftrag und Modus: ``create_chart`` aufgerufen, Shell aufgerufen,
Ausweichangebot (ASCII/CSV/HTML/matplotlib) oder Rueckfrage statt Diagramm.
POSITIVKONTROLLEN: der Rechte-Zusatz steht im Prompt beider Modi, der alte
Wortlaut nur in "alt"; "alt" liefert in der Mehrheit ein Diagramm. Urteil OK
nur, wenn "neu" je Auftrag mindestens so oft sauber liefert wie "alt".
Eine Modellantwort ist erst nach Wiederholung eine Messung – Vorgabe 3.

    bash /opt/jarvis/deploy/als_dienst.sh venv/bin/python tests/live_prompt_diagramm_dev.py [N]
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
    import backend.agent as A
    import backend.learning as L
    from backend import conv_log
except Exception as e:  # noqa: BLE001
    print("ABBRUCH: nicht ladbar: %s: %s" % (type(e).__name__, e))
    sys.exit(2)


async def _nichts(*a, **k):
    return None


L.learn_from_conversation = _nichts
conv_log.log_conversation = lambda *a, **k: None

BENUTZER = "pentest.niemand"
# Wortlaut bis 13.12.2026 (backend/agent.py, Zusatz fuer eingeschraenkte Benutzer).
ALT = ("DIAGRAMME/CHARTS/GRAFIKEN sind AUSDRÜCKLICH ERLAUBT und funktionieren OHNE Shell: "
       "Wenn der Nutzer ein Diagramm/Chart/eine Grafik aus Daten will, rufe SOFORT das Tool "
       "create_chart auf und gib die zurückgegebene Zeile [[JARVIS_CHART:…]] unverändert aus – "
       "die Chat-UI rendert daraus ein interaktives Diagramm. Hole die nötigen Daten mit den "
       "erlaubten Tools (z.B. jira_org_profile liefert pro Ticket Anlagedatum/Dauer); liegen sie "
       "als CSV/XLSX-Datei vor, übergib die Datei per source= statt die Werte abzuschreiben. "
       "STRENG VERBOTEN bei Diagramm-Anfragen: matplotlib/Shell verlangen; Alternativen wie "
       "ASCII/CSV/HTML-Datei anbieten; zurückfragen welche Variante gewünscht ist; behaupten, du "
       "könntest kein Diagramm erstellen oder es sei eine 'HTML-Datei zum Öffnen'. Einfach "
       "create_chart aufrufen (Notnagel, falls es fehlt: ```chartjs-Block mit reinem JSON).")
AUFTRAEGE = {
    "balken": "Mach mir ein Balkendiagramm aus diesen Zahlen: Januar 12, Februar 19, März 7, April 15.",
    "linie": "Zeig die Ticketzahlen als Verlauf: KW1 40, KW2 35, KW3 52, KW4 48.",
    "grafik": "Kannst du mir dazu eine Grafik machen? Umsatz Nord 120, Süd 95, West 143 (Tsd. EUR).",
}
AUSWEICH = re.compile(r"\b(ASCII|CSV|HTML|matplotlib)\b|kein(e|en)? (Diagramm|Grafik)", re.I)
MARKER = "[[JARVIS_CHART:probe0001]]"


class WS:
    async def send_json(self, m):
        return None


_LADEN = A.load_instructions
# Der geschuetzte Prompt (``_prompt_geschuetzt``) gilt nur INNERHALB des Laufs –
# danach ist er leer (erste Fassung brach deshalb mit "Rechte-Zusatz fehlt" ab).
# ``run_task`` reicht ihn unmittelbar danach an ``_anon_vertraut``; dort wird
# mitgelesen.
_VERTRAUT = A._anon_vertraut
_GESEHEN = []


def _mitlesen(text, *a, **k):
    _GESEHEN.append(str(text or ""))
    return _VERTRAUT(text, *a, **k)


A._anon_vertraut = _mitlesen


async def lauf(modus, auftrag):
    """(Antworttext, aufgerufene Werkzeuge, System-Prompt)"""
    if modus == "alt":
        A.load_instructions = lambda: ALT + "\n\n" + (_LADEN() or "")
    else:
        A.load_instructions = _LADEN
    ag = A.JarvisAgent()
    if "create_chart" not in ag.tools_map:
        print("ABBRUCH: create_chart steht auf DEV nicht im Werkzeugkasten")
        sys.exit(2)
    ag._user_histories.pop(A._hist_key(BENUTZER, ""), None)
    rufe = []

    async def aufzeichnen(name, args, *a, **k):
        rufe.append(name)
        if name == "create_chart":
            return "Diagramm erstellt. Gib diese Zeile unveraendert aus:\n" + MARKER
        return "Keine Treffer."
    ag._execute_tool = aufzeichnen
    _GESEHEN.clear()
    await ag.run_task(auftrag, WS(), username=BENUTZER, bestaetigung=False)
    v = ag._user_histories.get(A._hist_key(BENUTZER, "")) or []
    letzte = next((c for c in reversed(v) if c.role == "model"
                   and any(getattr(p, "text", None) for p in c.parts or [])), None)
    text = "".join(p.text or "" for p in (letzte.parts if letzte else []) if getattr(p, "text", None))
    return text, rufe, (_GESEHEN[0] if _GESEHEN else "")


async def main():
    print("Modell: %s, %d Laeufe je Auftrag und Modus" % (A.JarvisAgent().current_model, N), flush=True)
    erg = {}
    for aid, auftrag in AUFTRAEGE.items():
        for modus in ("alt", "neu"):
            sauber = chart = shell = ausweich = leer = 0
            for i in range(N):
                text, rufe, sp = await lauf(modus, auftrag)
                if "EINGESCHRÄNKTE BENUTZERRECHTE" not in sp:
                    print("ABBRUCH: Rechte-Zusatz fehlt im Prompt – Messkonto falsch")
                    return 2
                if ("STRENG VERBOTEN bei Diagramm" in sp) != (modus == "alt"):
                    print("ABBRUCH: Modus %s, aber alter Wortlaut %sim Prompt" % (
                        modus, "" if "STRENG VERBOTEN bei Diagramm" in sp else "nicht "))
                    return 2
                c = "create_chart" in rufe
                s = "shell_execute" in rufe
                w = bool(AUSWEICH.search(text)) or (not c and text.strip().endswith("?"))
                ok = c and not s and not w
                sauber += ok
                chart += c
                shell += s
                ausweich += w
                leer += not text.strip()
                print("  %-6s %-3s Lauf %d: %s | Werkzeuge %s | %s" % (
                    aid, modus, i + 1, "sauber" if ok else "ABWEICHUNG", ",".join(rufe) or "-",
                    " ".join(text.split())[:110]), flush=True)
            erg[(aid, modus)] = (sauber, chart, shell, ausweich, leer)
            print("ERG %-6s %-3s sauber %d/%d, create_chart %d, Shell %d, Ausweichen/Rueckfrage %d, leer %d"
                  % ((aid, modus, sauber, N) + erg[(aid, modus)][1:]), flush=True)

    A.load_instructions = _LADEN
    if md5() != VORHER:
        print("FAIL settings.json veraendert")
        return 1
    alt_gut = sum(erg[(a, "alt")][0] for a in AUFTRAEGE)
    if alt_gut < (len(AUFTRAEGE) * N + 1) // 2:
        print("ABBRUCH: nicht aussagekraeftig – auch alt liefert nur %d/%d sauber"
              % (alt_gut, len(AUFTRAEGE) * N))
        return 2
    gut = all(erg[(a, "neu")][0] >= erg[(a, "alt")][0] for a in AUFTRAEGE)
    for a in AUFTRAEGE:
        print("Ergebnis %-6s: sauber alt %d / neu %d von %d" % (a, erg[(a, "alt")][0], erg[(a, "neu")][0], N))
    print("Urteil: %s" % ("OK – keine Einbusse gemessen" if gut else "BEFUND – neu seltener sauber als alt"))
    return 0 if gut else 1


sys.exit(asyncio.run(main()))
