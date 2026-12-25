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
        t.gemerkt = {w for w, art in werte if art == "PERSON"}
    return t


# ── Gegenpruefung ───────────────────────────────────────────────────────────
#
# WARUM (ECHT 2026-12-25, zweimal am selben Tag gemeldet): die Mail enthielt keinen Namen, die
# Frage kam trotzdem. GLiNER hatte in einem Ticket "Glucose" und eine Liste von
# Standorten samt Kuerzeln fuer Personen gehalten (beides stand woertlich in der Mail), Presidio
# in der Mail selbst "Stornierte Fall-ID". Die erste Abhilfe prueste nur gemerkte EINZELNE
# Woerter. Jetzt muss jeder Fund bestehen: er wird in sechs neutrale Saetze gesetzt und muss
# dort oft genug als Person gelten. Gemessen (GLiNER, 157 Namen / 141 Fehlgriffe): mehrteilige
# Namen erreichen zu 97 % mindestens drei Treffer, einzelne Nachnamen alle mindestens zwei und
# 78 % vier. Ein gemerktes einzelnes Wort braucht vier (sein Satz ist nicht mehr da), eines aus
# dem ausgehenden Text zwei. Die Wortart taugt nicht als Massstab ("Unruh" und "Glucose" sind
# fuer sie dasselbe). In den Saetzen urteilt NUR GLiNER: Presidio liest "Stornierte Fall-ID"
# auch dort als Person, und ohne die Zusatzstufe bleiben zu viele Namen ohne Treffer.
PRUEFSAETZE = ("{} bittet um Rückruf.", "Laut {} ist das Gerät defekt.", "Bitte {} informieren",
               "Mit {} abgesprochen, Termin folgt.", "Rückruf {} 14 Uhr", "Ansprechpartner: {}")
PRUEF_TREFFER = 4
PRUEF_TREFFER_MEHRTEILIG = 3
PRUEF_TREFFER_IM_TEXT = 2
# Mehr Funde prueft ein Ausgang nicht (je Fund sechs Saetze); der Rest gilt als Name.
PRUEF_WOERTER = 12
# Laengere Funde passen nicht in einen Pruefsatz und bleiben stehen.
PRUEF_LAENGE = 80
_VORNAMEN = frozenset(v.casefold() for v in anonymisierer.regeln._VORNAMEN)
_ANREDE_DAVOR = re.compile(r"(?<!\w)(?:herrn?|frau|familie|hr\.|fr\.|dr\.|prof\.|mr\.?|mrs\.?|ms\.?)\s{1,3}$",
                           re.IGNORECASE)


def _sicher_name(wert: str) -> bool:
    """Bekannter Vorname oder Anrede im Fund: keine Gegenpruefung, bleibt ein Name."""
    worte = [w.casefold() for w in _WORT.findall(wert)]
    return any(w in _VORNAMEN for w in worte) or (len(worte) > 1 and any(w in _ANREDEN or w in ("hr", "fr")
                                                                         for w in worte))


def _kandidaten(t: "AusgangsTresor", funde: dict) -> dict:
    """Fund -> noetige Treffer, fuer alles, was am Ausgang eine Frage ausloesen koennte."""
    direkt: set = set()
    belegt: set = set()
    worte: set = set()
    for text, treffer in funde.items():
        worte.update(re.findall(r"\w+", text))
        for f in treffer:
            if f.art != "PERSON":
                continue
            wert = text[f.start:f.ende]
            direkt.add(wert)
            if _ANREDE_DAVOR.search(text[max(0, f.start - 12):f.start]):
                belegt.add(wert)
    raus: dict = {}
    for wert in t.gemerkt | direkt:
        # Vorgemerkt, aber nicht aus dem Lauf: Spaltenkopf "Name", Autorenfeld – belegt.
        if (wert in belegt or _sicher_name(wert) or len(wert) > PRUEF_LAENGE
                or (wert not in t.gemerkt and (wert, "PERSON") in t._vorgemerkt)):
            continue
        teile = re.findall(r"\w+", wert)
        if wert not in direkt and not worte.intersection(teile):
            continue
        raus[wert] = (PRUEF_TREFFER_MEHRTEILIG if len(teile) > 1
                      else PRUEF_TREFFER_IM_TEXT if wert in direkt else PRUEF_TREFFER)
    return raus


def _getroffen(satz: str, wort: str, treffer) -> bool:
    """Deckt ein Fund den groessten Teil des eingesetzten Wortes?"""
    a = satz.index(wort)
    e = a + len(wort)
    return any(min(e, f.ende) - max(a, f.start) >= 0.6 * len(wort) for f in treffer)


async def fehlgriffe_vergessen(t: "AusgangsTresor", funde: dict) -> None:
    """Personen-Funde, die die Gegenpruefung nicht bestehen, zaehlen an diesem Ausgang
    nicht. ``funde``: ausgehender Text -> Treffer der Erkennung.

    Nur wo der Benutzer gefragt wird – ist die Anonymisierung vorgeschrieben, wird
    im Zweifel weiter ersetzt. Jede Luecke der Erkennung laesst alles stehen."""
    if not t.mit_wahl():
        return
    cfg = anonymisierer.einstellungen()
    if not cfg.get("gliner"):
        return
    noetig = _kandidaten(t, funde)
    offen = sorted(noetig)[:PRUEF_WOERTER]
    if not offen:
        return
    probe = anonymisierer.Tresor()
    form = {w: " ".join(re.sub(r"[|*_]+", " ", w).split()) for w in offen}
    saetze = {w: [s.format(form[w]) for s in PRUEFSAETZE] for w in offen if form[w]}
    try:
        cache = await anonymisierer.erkennen(
            [s for liste in saetze.values() for s in liste],
            dict(cfg, kategorien=["person"], llm_nachpruefung=False, nur_zusatzstufe=True), probe)
    except Exception as e:  # noqa: BLE001 – ohne Messung bleibt jeder Fund ein Name
        print(f"[Anonymisierer] Gegenpruefung ausgefallen: {type(e).__name__}", flush=True)
        return
    if probe.luecken:
        return
    t.vergessen({w for w, liste in saetze.items()
                 if sum(_getroffen(s, form[w], cache[anonymisierer._schluessel(s)]) for s in liste) < noetig[w]})


class AusgangsTresor(anonymisierer.Tresor):
    """Vault mit Wortverzeichnis: ``Tresor._bekannte`` probiert jeden bekannten
    Wert an jedem Text – bei einer Tabelle mit tausenden Namen und Zellen waere
    das quadratisch. ``benutzt`` zaehlt nur, was wirklich ersetzt wurde."""

    def __init__(self, behalten=None, wahl: bool | None = None):
        super().__init__(behalten=behalten)
        self._verzeichnis: dict = {}
        self._vorgemerkt: set = set()
        self.gemerkt: set = set()       # Personen aus dem Lauf (``lauf_tresor``)
        self.verworfen: set = set()     # Funde, die die Gegenpruefung nicht bestanden
        self.wahl = wahl                # Frage an den Benutzer? ``None`` = laut ``modus``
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

    def mit_wahl(self) -> bool:
        return modus() == FRAGE if self.wahl is None else self.wahl

    def vergessen(self, werte: set) -> None:
        """``werte`` gelten nicht mehr als Person. Das Verzeichnis entsteht neu: ein
        Namensteil bleibt, solange ihn ein anderer Name traegt ("Frau Kurz")."""
        self.verworfen |= werte
        self.gemerkt -= werte
        rest = [(w, art) for w, art in self._vorgemerkt if art != "PERSON" or w not in werte]
        self._vorgemerkt, self._verzeichnis = set(), {}
        for w, art in rest:
            self.vormerken(w, art)

    def stellen(self, text: str, treffer) -> list:
        return super().stellen(text, [f for f in treffer if f.art != "PERSON"
                                      or text[f.start:f.ende] not in self.verworfen])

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
    return await ersetzen(lauf_tresor(empfaenger), obj, streng=True)


async def ersetzen(t: "AusgangsTresor", obj, streng: bool = False) -> tuple:
    """Wie ``text_schuetzen`` mit eigenem Vault (Jira: ohne ``behalten``)."""
    if t.mit_wahl():
        await fehlgriffe_vergessen(t, await anonymisierer.funde(obj, t, streng))
    neu = await anonymisierer.einweg(obj, tresor=t, streng=streng)
    return neu, t.arten()
