"""Anonymisierung am AUSGANG: E-Mail und erzeugte Dateien (Export).

AUFTRAG DES BETREIBERS (2026-12-22)
===================================
Was Jarvis einliest (Dateien, Uploads, Jira, Confluence), darf nicht im Klartext
per E-Mail oder als erzeugte Datei hinausgehen. Der Anonymisierer davor
(``anonymisierer.py``) schuetzt nur den Weg zum Sprachmodell: Antworten und
Werkzeugargumente werden demaskiert, die Klarnamen stehen also wieder darin.

WANN (``modus``)
================
* ``immer``: "Anonymisierung vorschreiben" ist an – niemand kann waehlen – ODER
  der Lauf hat keine Oberflaeche (Zeitplan, Mail-Regel): dort ist niemand da,
  den man fragen koennte.
* ``frage``: nicht vorgeschrieben, Chat-Schalter an – Karte mit Wahl,
  aber nur, wenn im Gespraech etwas verborgen wurde (``etwas_verborgen``,
  Betreiber 2026-12-23: gilt fuer JEDE Rueckfrage – Dateien, E-Mail, Jira,
  Chat als PDF, Destillat nach Confluence).
* ``aus``: nicht vorgeschrieben, Chat-Schalter aus – Klartext, ohne Rueckfrage.
Short Tracks haben weder Karte noch Schalter: dort entscheidet die Vorgabe des
Administrators fuer den Chat (an = immer, aus = Klartext).

WAS (``behalten_regel``)
========================
Nur EINGELESENE Angaben. Welcher Satz woher stammt, laesst sich am fertigen Text
nicht messen (das Modell formuliert um, ein Skript schreibt Dateien, ohne dass
das Modell den Inhalt je sah). Deshalb umgekehrt: jede erkannte Angabe wird
ersetzt, AUSSER sie ist nachweislich nicht eingelesen – vom Benutzer selbst
getippt, Name eines Empfaengers, Anrede, Grussformel, der Benutzer selbst. Wurde
im ganzen Gespraech nichts eingelesen, wird nichts ersetzt. Im Zweifel ersetzt.
Geheimnisse (Kennwoerter, Tokens) werden immer ersetzt.
"""
from __future__ import annotations

import contextlib
import contextvars
import re

from backend import anonymisierer

AUS, FRAGE, IMMER = "aus", "frage", "immer"

_WORT = re.compile(r"[^\W\d_]{2,}")
_ANREDEN = {"herr", "herrn", "frau", "dr", "prof", "mr", "mrs", "ms", "monsieur", "madame",
            "dhr", "mevrouw", "meneer", "med", "dipl", "ing"}
_ANREDE_ZEILE = re.compile(
    r"^\s*(?:sehr\s+geehrte[rs]?|geehrte[rs]?|liebe[rs]?|hallo|hi|hey|moin|servus|gr(?:ü|ue)(?:ß|ss)\s+gott|"
    r"guten\s+(?:tag|morgen|abend)|dear|hello|good\s+(?:morning|afternoon|evening)|bonjour|bonsoir|"
    r"ch(?:er|ère|ers|ères)|madame|monsieur|geachte|beste|dag|goedemorgen|goedemiddag)\b", re.IGNORECASE)
_GRUSS_ZEILE = re.compile(
    r"^\s*(?:mit\s+(?:freundlichen|besten|herzlichen|lieben)\s+gr(?:ü|ue)(?:ß|ss)en|"
    r"(?:viele|beste|herzliche|liebe|sch(?:ö|oe)ne|freundliche)\s+gr(?:ü|ue)(?:ß|ss)e|mfg|vg|lg|"
    r"(?:kind|best|warm)\s+regards|regards|sincerely|yours\s+(?:sincerely|faithfully)|"
    r"cordialement|bien\s+cordialement|bien\s+à\s+vous|salutations|"
    r"met\s+vriendelijke\s+groet(?:en)?|vriendelijke\s+groet(?:en)?|groeten)\b[\s,.!]*$",
    re.IGNORECASE | re.MULTILINE)
# So viele nicht leere Zeilen hinter der Grussformel gelten als Unterschrift –
# mehr nicht, sonst stuende hinter "Viele Gruesse" ein Weg um die Regel herum.
GRUSS_ZEILEN = 6
# Laengste Anrede, in der ein Name stehen bleibt ("Hallo Herr Dr. Muster,").
ANREDE_MAX = 90


# Gesetzt von Short Tracks: ein Mensch hat den Lauf gestartet, es gibt dort aber
# weder Chat-Schalter noch Karte.
_ohne_wahl: contextvars.ContextVar = contextvars.ContextVar("jarvis_anonym_ohne_wahl", default=False)


@contextlib.contextmanager
def ohne_wahl():
    marke = _ohne_wahl.set(True)
    try:
        yield
    finally:
        _ohne_wahl.reset(marke)


def modus() -> str:
    """``aus`` | ``frage`` | ``immer`` fuer den laufenden Auftrag."""
    if not anonymisierer.skill_aktiv():
        return AUS
    if anonymisierer.einstellungen()["pflicht"]:
        return IMMER
    from backend import wirkung
    if wirkung.kanal_cv.get() is None:
        if _ohne_wahl.get():
            return IMMER if anonymisierer.entscheiden(None)["an"] else AUS
        return IMMER
    lf = anonymisierer.aktueller()
    an = lf.an if lf is not None else anonymisierer.entscheiden(None)["an"]
    return FRAGE if an else AUS


def nichts_eingelesen() -> bool:
    from backend import agent
    return not agent.eingelesen_im_gespraech()


def etwas_verborgen(empfaenger: str = "") -> bool:
    """Wurde in diesem Gespraech vor dem Modell etwas anonymisiert, das der
    Benutzer nicht selbst getippt hat? Der Verlauf geht bei jedem Auftrag erneut
    durch die Maskierung, der Vault des Laufs deckt also auch Frueheres ab.

    WARUM (ECHT 2026-12-23): die Frage nach einer Praesentation kam, obwohl
    nichts anonymisiert war – die Pruefung der fertigen Datei hielt Feldnamen der
    Vorlage und eine Ueberschrift fuer Personen. Ohne Lauf oder mit
    ausgefallener Erkennung ist "nichts" keine Messung: dann ja."""
    lf = anonymisierer.aktueller()
    if lf is None or lf.tresor.luecken:
        return True
    behalten = behalten_regel(empfaenger)
    return any(art == anonymisierer.GEHEIM or not behalten(wert, 0, len(wert), art)
               for wert, art in list(lf.tresor.zuordnung.values()))


def _worte(text: str) -> set:
    return {w.casefold() for w in _WORT.findall(text or "")}


def _kern(text: str) -> str:
    return re.sub(r"[\s\-/().]+", "", text or "").casefold()


def behalten_regel(empfaenger: str = ""):
    """``f(text, start, ende, art) -> bool`` fuer ``Tresor.behalten``."""
    from backend import agent
    if not agent.eingelesen_im_gespraech():
        return lambda *_a: True
    getippt = agent.selbst_getippt()
    lf = anonymisierer.aktueller()
    ich = lf.benutzer if lf is not None else ""
    # Nur ganze Namen: "Anna" im Auftrag macht "Anna Schulz" aus dem Ticket
    # nicht bekannt. Je Quelle getrennt, damit sich ein Name nicht aus zwei
    # Quellen zusammensetzt.
    quellen = [w for w in (_worte(getippt), _worte(empfaenger), _worte(ich)) if w]
    kern_getippt = _kern(getippt) + "\n" + _kern(empfaenger)

    def behalten(text: str, start: int, ende: int, art: str) -> bool:
        wert = text[start:ende]
        if art == "PERSON":
            teile = _worte(wert) - _ANREDEN
            if teile and any(teile <= q for q in quellen):
                return True
            return in_anrede(text, start, ende) or in_unterschrift(text, start)
        k = _kern(wert)
        if len(k) >= 5 and k in kern_getippt:
            return True
        return in_unterschrift(text, start)
    return behalten


def in_anrede(text: str, start: int, ende: int) -> bool:
    """Steht die Stelle in der Anrede, vor dem ersten Satzzeichen?"""
    anfang = text.rfind("\n", 0, start) + 1
    if start - anfang > ANREDE_MAX:
        return False
    kopf = text[anfang:ende]
    m = _ANREDE_ZEILE.match(kopf)
    if not m:
        return False
    zwischen = re.sub(r"\b(?:dr|prof|med|dipl|ing|hr|fr|mr|mrs|ms)\.", "", kopf[m.end():],
                      flags=re.IGNORECASE)
    return not re.search(r"[!:;.?]|,.*,", zwischen)


def in_unterschrift(text: str, start: int) -> bool:
    letzte = None
    for m in _GRUSS_ZEILE.finditer(text, 0, start):
        letzte = m
    if letzte is None:
        return False
    zeilen = [z for z in text[letzte.end():start].splitlines() if z.strip()]
    return len(zeilen) <= GRUSS_ZEILEN


def lauf_tresor(empfaenger: str = "") -> "anonymisierer.Tresor":
    """Vault fuer einen Ausgang. Kennt schon, was in diesem Lauf vor dem Modell
    verborgen wurde: ein Name, den die Erkennung in einer Tabellenzelle allein
    nicht faende, ist aus dem Ticket davor bekannt."""
    t = AusgangsTresor(behalten=behalten_regel(empfaenger))
    lf = anonymisierer.aktueller()
    if lf is not None:
        werte = list(lf.tresor.zuordnung.values())
        for wert, art in werte:
            t.vormerken(wert, art)
        # Einzelne Woerter, die in keinem mehrteiligen Namen vorkommen ("Frau Husch").
        namen = [_NAMENSTEILE.split(w) for w, art in werte if art == "PERSON"]
        mehrteilig = {x for teile in namen if len(teile) > 1 for x in teile}
        t.einzeln = {x[0] for x in namen if len(x) == 1} - mehrteilig
    return t


# ── Gegenpruefung einzelner Woerter ─────────────────────────────────────────
#
# WARUM (ECHT 2026-12-25): die Mail enthielt keinen Namen, die Frage kam trotzdem. GLiNER
# hatte in einem Ticket "Glucose" fuer eine Person gehalten; seitdem galt das Wort im
# ganzen Gespraech als Name und stand woertlich in der Mail. Die Wortart taugt nicht als
# Massstab ("Unruh" und "Glucose" sind fuer sie dasselbe). Gemessen auf DEV: in diesen sechs
# Saetzen erreichen 117 von 136 Nachnamen mindestens vier Treffer, darunter liegen nur
# Alltagswoerter ("Ofen", "Montag"); "Glucose" kommt auf drei.
# NUR mit GLiNER: ohne die Zusatzstufe bleiben 24 von 136 Namen ganz ohne Treffer.
_NAMENSTEILE = re.compile(r"[\s\-]+")
PRUEFSAETZE = ("{} bittet um Rückruf.", "Laut {} ist das Gerät defekt.", "Bitte {} informieren",
               "Mit {} abgesprochen, Termin folgt.", "Rückruf {} 14 Uhr", "Ansprechpartner: {}")
PRUEF_TREFFER = 4
# Mehr Woerter prueft ein Ausgang nicht (je Wort sechs Saetze); der Rest gilt als Name.
PRUEF_WOERTER = 12


def _texte(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _texte(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _texte(v)


async def fehlgriffe_vergessen(t: "AusgangsTresor", obj) -> None:
    """Einzelne Woerter, die nur ein frueherer Text als Person auswies, zaehlen am
    Ausgang erst, wenn sie die Gegenpruefung bestehen. Was die Erkennung im
    ausgehenden Text SELBST findet, bleibt davon unberuehrt.

    Nur wo der Benutzer gefragt wird – ist die Anonymisierung vorgeschrieben, wird
    im Zweifel weiter ersetzt. Jede Luecke der Erkennung laesst alles stehen."""
    if not t.einzeln or modus() != FRAGE:
        return
    cfg = anonymisierer.einstellungen()
    if not cfg.get("gliner"):
        return
    worte: set = set()
    for text in _texte(obj):
        worte.update(re.findall(r"\w+", text))
    offen = sorted(t.einzeln & worte)[:PRUEF_WOERTER]
    if not offen:
        return
    probe = anonymisierer.Tresor()
    saetze = {w: [s.format(w) for s in PRUEFSAETZE] for w in offen}
    try:
        cache = await anonymisierer.erkennen(
            [s for liste in saetze.values() for s in liste],
            dict(cfg, kategorien=["person"], llm_nachpruefung=False), probe)
    except Exception as e:  # noqa: BLE001 – ohne Messung bleibt jedes Wort ein Name
        print(f"[Anonymisierer] Gegenpruefung ausgefallen: {type(e).__name__}", flush=True)
        return
    if probe.luecken:
        return
    for wort, liste in saetze.items():
        treffer = sum(any(wort in s[f.start:f.ende] for f in cache[anonymisierer._schluessel(s)])
                      for s in liste)
        if treffer < PRUEF_TREFFER:
            t.vergessen(wort)


class AusgangsTresor(anonymisierer.Tresor):
    """Vault mit Wortverzeichnis: ``Tresor._bekannte`` probiert jeden bekannten
    Wert an jedem Text – bei einer Tabelle mit tausenden Namen und Zellen waere
    das quadratisch. ``benutzt`` zaehlt nur, was wirklich ersetzt wurde."""

    def __init__(self, behalten=None):
        super().__init__(behalten=behalten)
        self._verzeichnis: dict = {}
        self._vorgemerkt: set = set()
        self.einzeln: set = set()       # einzelne Woerter aus dem Lauf (``lauf_tresor``)
        self.benutzt: dict = {}

    def vormerken(self, wert: str, art: str) -> None:
        """Bekannter Wert – zaehlt erst, wenn er vorkommt."""
        if wert and (wert, art) not in self._vorgemerkt:
            self._vorgemerkt.add((wert, art))
            self._eintragen(wert, art)
            if art == "PERSON":
                for teil in re.split(r"[\s\-]+", wert):
                    if (len(teil) >= 3 and teil[:1].isupper()
                            and teil.rstrip(".").casefold() not in _ANREDEN
                            and not anonymisierer.ist_kuerzel(teil)):
                        self._eintragen(teil, art)

    def vergessen(self, wort: str) -> None:
        """Ein einzelnes Wort gilt nicht mehr als bekannte Person."""
        self._vorgemerkt.discard((wort, "PERSON"))
        self.einzeln.discard(wort)
        self._verzeichnis.get(wort, {}).pop(wort, None)

    def _eintragen(self, wert: str, art: str) -> None:
        m = re.search(r"\w+", wert)
        if len(wert) >= anonymisierer.MIN_LAENGE and m:
            self._verzeichnis.setdefault(m.group(0), {})[wert] = (m.start(), art)

    def platzhalter(self, original: str, art: str) -> str:
        ph = super().platzhalter(original, art)
        self.benutzt[original] = art
        self.vormerken(original, art)
        return ph

    def _bekannte(self, text: str) -> list:
        raus = []
        if not self._verzeichnis:
            return raus
        for m in re.finditer(r"\w+", text):
            for wert, (versatz, art) in self._verzeichnis.get(m.group(0), {}).items():
                a = m.start() - versatz
                e = a + len(wert)
                if a < 0 or not text.startswith(wert, a):
                    continue
                if (a and re.match(r"\w", text[a - 1])) or (e < len(text) and re.match(r"\w", text[e])):
                    continue
                raus.append(anonymisierer.regeln.Treffer(a, e, art))
        return raus

    def arten(self) -> dict:
        zaehl: dict = {}
        for art in self.benutzt.values():
            zaehl[art] = zaehl.get(art, 0) + 1
        return zaehl


async def text_schuetzen(obj, empfaenger: str = "") -> tuple:
    """``(maskierte Fassung, {art: anzahl})`` fuer Text/dict/Liste. Ohne
    Namenserkennung ``AnonymFehler`` – am Ausgang gibt es keine stille Luecke."""
    t = lauf_tresor(empfaenger)
    await fehlgriffe_vergessen(t, obj)
    neu = await anonymisierer.einweg(obj, tresor=t, streng=True)
    return neu, t.arten()
