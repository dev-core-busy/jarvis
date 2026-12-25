"""Anonymisierer: Geheimnisse und personenbezogene Daten vor dem Sprachmodell verbergen.

AUFTRAG DES BETREIBERS (2026-12-03)
===================================
Zwischen Jarvis und JEDES Sprachmodell geschaltet: Kennwoerter, Tokens,
Patientennamen, Kontaktangaben, IBAN, Kennnummern werden durch Platzhalter
(``«PERSON_1»``) ersetzt, bevor eine Anfrage das Haus verlaesst – und in der
Antwort wieder eingesetzt. Festlegungen:

* **Umkehrbar** (Pseudonymisierung mit Vault je Lauf). Das Modell sieht
  ``«PERSON_1»``, der Benutzer in der Antwort wieder den Namen, ein Werkzeug
  bekommt den echten Wert.
* **Geheimnisse nur EINWEG**: ``«GEHEIMNIS_1»`` geht nie zurueck – weder in die
  Antwort noch an ein Werkzeug. Ein Kennwort aus einem Dokument soll das Modell
  nicht weiterreichen koennen.
* **Externe Modelle immer** (``extern_immer``, Vorgabe an, 2026-12-22): vor
  einem Modell ausserhalb des eigenen Netzes wird maskiert, auch wenn der
  Chat-Schalter aus ist; abschalten darf es nur der Administrator.
* **Geltung** einstellbar: alle Modelle (Vorgabe) oder nur externe
  (Einstufung ``llm_standort``).
* **Chat-Schalter** je Auftrag; schreibt der Administrator die Anonymisierung
  vor (``pflicht``), gilt sie fuer ALLE, auch fuer Administratoren und in
  sensiblen Chats – der Schalter ist dann aktiv und gesperrt. Vorgabe des
  Schalters im sensiblen Chat: aus.
* **Forensik**: die Zuordnung Platzhalter → Original wird verschluesselt
  abgelegt (``anonym_forensik``), Administratoren decken sie mit Freigabe-Code
  auf. Frist = Loeschfrist des Protokolls. Im sensiblen Lauf: NICHT abgelegt.
* **Jira/Confluence**: vor dem Schreiben eine Rueckfrage, wenn die Daten
  Erkanntes enthalten (``pruefen``/``einweg``, Aufrufer in ``wirkung.py`` und
  ``main.py``).

WO ES GREIFT
============
``llm.LLMProvider.__init_subclass__`` umhuellt jedes ``generate_response`` und
``generate_image`` mit ``umhuellen``. Damit laeuft JEDER Modellaufruf hindurch
– Chat, Unter-Agenten, Lernen, Zusammenfassungen, Werkzeugergebnisse. Ein Weg zu
einem Modell, der nicht ueber eine Provider-Klasse in ``llm.py`` geht, ist eine
Luecke (dieselbe Regel wie beim Riegel ``llm_standort``).

Der Lauf (``lauf``/``mit_lauf``) ist eine ContextVar mit VERAENDERLICHEM Wert:
Unter-Agenten und Hintergrundaufgaben erben ihn und teilen denselben Vault –
``«PERSON_1»`` meint im ganzen Lauf dieselbe Person. Ohne offenen Lauf (Cron,
Telegram …) gilt die Vorgabe bzw. Pflicht je Aufruf mit eigenem Vault.

WIE ERKANNT WIRD
================
1. Regeln (``anonym_regeln``): Geheimnisse, Kontakt, Finanz, Kennnummern mit
   Pruefziffern, Namen nach Anrede.
2. Presidio (Hilfsprozess ``anonym_helfer.py``, derselbe wie bei der AI-Maus)
   fuer Personennamen.
3. Zuschaltbar: GLiNER (Hilfsprozess) und das INTERNE Sprachmodell als
   Nachpruefer (nur intern, sonst ginge der Klartext genau dorthin, wovor
   geschuetzt werden soll).
Was einmal im Vault steht, wird in JEDEM weiteren Text ersetzt, auch wo die
Erkennung es dort nicht faende („Herr Schulz" oben, „Schulz" unten).

EHRLICHKEIT: faellt eine Stufe aus (Paket fehlt, Modell nicht erreichbar),
laeuft der Rest weiter und der Bericht an die Oberflaeche NENNT die Luecke.
Scheitert das Maskieren selbst, geht der Aufruf NICHT unmaskiert hinaus
(``AnonymFehler``) – der Benutzer hat ausdruecklich Anonymisierung verlangt.
"""
from __future__ import annotations

import asyncio
import collections
import contextlib
import contextvars
import functools
import hashlib
import inspect
import json
import re
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path

from backend import anonym_regeln as regeln
from backend import gliner_modell

SKILL = "anonymisierer"
_SKILL_JSON = Path(__file__).resolve().parent.parent / "skills" / SKILL / "skill.json"

VORGABEN = {
    "pflicht": False,
    "vorgabe_chat": False,
    "vorgabe_sensibel": False,
    "geltung": "alle",            # alle | extern
    # Vor KI-Modellen AUSSERHALB des eigenen Netzes wird immer anonymisiert,
    # gleich wie Chat-Schalter, Vorgaben und Pflicht stehen (Betreiber
    # 2026-12-22). Abschalten darf das nur der Administrator.
    "extern_immer": True,
    "kategorien": "geheimnis,person,kontakt,finanz",
    "ausnahmen": "",
    "gliner": False,
    "gliner_modell": "urchade/gliner_multi_pii-v1",
    "llm_nachpruefung": False,
    "jira_rueckfrage": True,
    "confluence_rueckfrage": True,
    "email_rueckfrage": True,
    "forensik": True,
}

# Hoechstzahl gemerkter Erkennungsergebnisse je Lauf (Texthash -> Treffer).
# Der Verlauf wird bei JEDEM Modellaufruf erneut maskiert; ohne Cache liefe die
# Namenserkennung fuer jeden alten Eintrag wieder.
CACHE_MAX = 4000
# Erkennungsergebnisse UEBER Laeufe hinweg (Texthash + Einstellungsabdruck ->
# Treffer). WARUM (ECHT 2026-12-10, gemessen): der Tresor-Cache lebt nur einen
# Lauf, jede neue Chat-Nachricht schickte also den GANZEN Verlauf erneut durch
# Presidio und GLiNER – 87 GLiNER-Auftraege in 40 min, je Fenster rund 2 s auf
# einem Kern. Gemerkt werden nur Positionen und Arten, nie der Text; im
# sensiblen Lauf weder gelesen noch geschrieben; ein Ergebnis mit Luecke
# (Stufe ausgefallen) wird nie gemerkt, sonst bliebe die Luecke still stehen.
ERKANNT_MAX = 20000
_ERKANNT: collections.OrderedDict = collections.OrderedDict()
# Texte darunter tragen keine Angabe, die sich zu verbergen lohnt.
MIN_LAENGE = 3
# Zeitdeckel je Erkennungsstufe (Sekunden).
HELFER_FRIST_S = 60.0
GLINER_FRIST_S = 300.0
LLM_FRIST_S = 60.0
# Interner Nachpruefer: so viel Text je Aufruf.
LLM_MAX_ZEICHEN = 6000

GEHEIM = "GEHEIMNIS"
ARTEN = tuple(regeln.KATEGORIE.keys())
_PLATZHALTER_RE = re.compile(r"«?\b(" + "|".join(sorted(ARTEN, key=len, reverse=True))
                             + r")_(\d+)\b»?")

SYSTEM_HINWEIS = (
    "\n\n[Datenschutz] Einige Angaben in diesem Gespräch sind durch Platzhalter "
    "wie «PERSON_1», «EMAIL_2» oder «IBAN_1» ersetzt. Übernimm Platzhalter "
    "unverändert samt «», wenn du dich auf die Angabe beziehst – auch in "
    "Werkzeugaufrufen. Errate oder erfinde keine echten Werte dafür; sie werden "
    "nach deiner Antwort automatisch eingesetzt. «GEHEIMNIS_n» bleibt immer "
    "verborgen und kann nicht verwendet werden."
)


class AnonymFehler(RuntimeError):
    """Maskieren gescheitert – der Aufruf geht NICHT unmaskiert hinaus."""


NAMEN_FEHLEN = (
    "Die Namenserkennung des Anonymisierers ist gerade nicht verfügbar. Damit keine "
    "Klarnamen an ein externes KI-Modell gehen, wurde die Anfrage nicht gesendet. "
    "Bitte gleich noch einmal versuchen oder ein internes KI-Modell wählen."
)


# ── Einstellungen ──────────────────────────────────────────────────────────

def _wahr(w) -> bool:
    if isinstance(w, bool):
        return w
    return str(w).strip().lower() in ("1", "true", "ja", "an", "on", "yes")


def _manifest_aktiv() -> bool:
    try:
        return bool(json.loads(_SKILL_JSON.read_text(encoding="utf-8")).get("enabled", True))
    except (OSError, ValueError):
        return False


def _zustand() -> dict:
    try:
        from backend.config import config
        return (config.get_skill_states() or {}).get(SKILL, {}) or {}
    except Exception:  # noqa: BLE001
        return {}


def skill_aktiv() -> bool:
    """Wie ``main._skill_active``: gespeicherter Schalter, sonst das Manifest."""
    st = _zustand()
    if "enabled" in st:
        return bool(st["enabled"])
    return _manifest_aktiv()


def einstellungen() -> dict:
    roh = dict(_zustand().get("config") or {})
    cfg = dict(VORGABEN)
    for k, v in roh.items():
        if k in cfg:
            cfg[k] = v
    for k in ("pflicht", "vorgabe_chat", "vorgabe_sensibel", "gliner", "llm_nachpruefung",
              "jira_rueckfrage", "confluence_rueckfrage", "email_rueckfrage", "forensik",
              "extern_immer"):
        cfg[k] = _wahr(cfg[k])
    cfg["geltung"] = "extern" if str(cfg["geltung"]).strip().lower() == "extern" else "alle"
    kats = [k.strip() for k in str(cfg["kategorien"] or "").split(",")]
    cfg["kategorien"] = [k for k in regeln.KATEGORIEN if k in kats]
    cfg["ausnahmen"] = {z.strip().casefold() for z in re.split(r"[\n,;]", str(cfg["ausnahmen"] or ""))
                        if len(z.strip()) >= 2}
    return cfg


def entscheiden(gewuenscht=None, sensibel: bool = False) -> dict:
    """Wirksamer Zustand fuer einen Auftrag.

    ``gewuenscht``: Stellung des Chat-Schalters (``True``/``False``) oder
    ``None`` (kein Schalter – Vorgabe gilt). Die Pflicht schlaegt jeden Wunsch,
    auch den eines Administrators (Festlegung 2026-12-03)."""
    if not skill_aktiv():
        return {"aktiv": False, "an": False, "gesperrt": False}
    cfg = einstellungen()
    if cfg["pflicht"]:
        return {"aktiv": True, "an": True, "gesperrt": True}
    vorgabe = cfg["vorgabe_sensibel"] if sensibel else cfg["vorgabe_chat"]
    an = gewuenscht if isinstance(gewuenscht, bool) else vorgabe
    return {"aktiv": True, "an": bool(an), "gesperrt": False}


def ziel_rueckfrage(ziel: str) -> bool:
    """Rueckfrage vor dem Schreiben nach ``jira``/``confluence`` bzw. vor dem
    Versand per ``email``?"""
    if not skill_aktiv():
        return False
    return bool(einstellungen().get(f"{ziel}_rueckfrage"))


# ── Vault ──────────────────────────────────────────────────────────────────

@dataclass
class Tresor:
    """Zuordnung je Lauf. ``werte``: Original -> Platzhalter; ``zuordnung``:
    Platzhaltername (``PERSON_1``) -> (Original, Art)."""
    werte: dict = field(default_factory=dict)
    zuordnung: dict = field(default_factory=dict)
    zaehler: dict = field(default_factory=dict)
    cache: dict = field(default_factory=dict)
    namensteile: set = field(default_factory=set)
    zurueck: dict = field(default_factory=dict)
    luecken: set = field(default_factory=set)
    # Hashes der Texte im ``cache``, die OHNE Namenserkennung geprueft sind (sie
    # fiel bei einem internen Ziel aus). Fuer ein externes Ziel zaehlen sie als
    # ungeprueft – sonst ginge der Klarname beim naechsten Aufruf doch hinaus.
    ohne_namen: set = field(default_factory=set)
    # Kategorie "kontakt" eingeschaltet: Datum neben einem Namen wird beim
    # Maskieren als Geburtsdatum erkannt (gesetzt von ``erkennen``).
    datum_neben_namen: bool = False
    # Ausgang (``anonym_ausgang``): ``f(text, start, ende, art) -> bool`` – True
    # laesst die Angabe stehen (vom Benutzer selbst getippt, Anrede, Gruss).
    # Geheimnisse fragt niemand: sie werden immer ersetzt.
    behalten: object = None

    def platzhalter(self, original: str, art: str) -> str:
        vorhanden = self.werte.get(original)
        if vorhanden:
            return vorhanden
        n = self.zaehler.get(art, 0) + 1
        self.zaehler[art] = n
        name = f"{art}_{n}"
        ph = f"«{name}»"
        self.werte[original] = ph
        self.zuordnung[name] = (original, art)
        if art == "PERSON":
            for teil in re.split(r"[\s\-]+", original):
                if len(teil) >= 3 and teil[:1].isupper() and not ist_kuerzel(teil):
                    self.namensteile.add(teil)
        return ph

    def _bekannte(self, text: str) -> list:
        """Treffer fuer alles, was schon im Vault steht (und Namensteile)."""
        raus = []
        kandidaten = [(orig, art) for orig, art in self.zuordnung.values()]
        kandidaten += [(t, "PERSON") for t in self.namensteile if t not in self.werte]
        for wert, art in kandidaten:
            if len(wert) < MIN_LAENGE or wert not in text:
                continue
            for m in re.finditer(r"(?<!\w)" + re.escape(wert) + r"(?!\w)", text):
                raus.append(regeln.Treffer(m.start(), m.end(), art))
        return raus

    def stellen(self, text: str, treffer) -> list:
        """Was in ``text`` zu ersetzen ist: bereinigte Treffer samt Vault."""
        alle = regeln.bereinigen(list(treffer) + self._bekannte(text))
        if self.datum_neben_namen and alle:
            # HIER und nicht in ``erkennen``: auch ein Name, den nur der Vault
            # kennt (``_bekannte``), nimmt sein Geburtsdatum mit.
            daten = regeln.geburtsdatum_neben_namen(text, alle, time.localtime().tm_year)
            if daten:
                alle = regeln.bereinigen(alle + daten)
        if self.behalten is not None:
            alle = [t for t in alle if t.art == GEHEIM
                    or not self.behalten(text, t.start, t.ende, t.art)]
        return alle

    def maskieren(self, text: str, treffer) -> str:
        alle = self.stellen(text, treffer)
        if not alle:
            return text
        teile, pos = [], 0
        for t in alle:
            teile.append(text[pos:t.start])
            teile.append(self.platzhalter(text[t.start:t.ende], t.art))
            pos = t.ende
        teile.append(text[pos:])
        return "".join(teile)

    def demaskieren(self, text: str, werkzeug: bool = False) -> str:
        """Platzhalter -> Original; Geheimnisse bleiben verborgen. Nur bei
        Text fuer den Benutzer (``werkzeug=False``) wird mitgezaehlt, was
        wieder eingesetzt wurde – das markiert die Oberflaeche."""
        if not text or "_" not in text or not self.zuordnung:
            return text

        def ersetzen(m: re.Match) -> str:
            name = f"{m.group(1)}_{m.group(2)}"
            eintrag = self.zuordnung.get(name)
            if eintrag is None or eintrag[1] == GEHEIM:
                return m.group(0)
            if not werkzeug:
                self.zurueck[name] = self.zurueck.get(name, 0) + 1
            return eintrag[0]
        return _PLATZHALTER_RE.sub(ersetzen, text)


# ── Lauf ───────────────────────────────────────────────────────────────────

@dataclass
class Lauf:
    an: bool
    gesperrt: bool
    sensibel: bool
    benutzer: str
    sitzung: str
    kanal: str
    tresor: Tresor = field(default_factory=Tresor)
    beginn: float = field(default_factory=time.time)
    kennung: str = field(default_factory=lambda: secrets.token_hex(8))
    # Schalter aus, aber ein Aufruf ging an ein externes Modell und wurde
    # deshalb trotzdem maskiert (``extern_immer``) – fuer Bericht und Forensik.
    extern: bool = False
    # Wahl des Benutzers fuer erzeugte Dateien dieses Auftrags
    # (``anonym_export``): None = noch nicht gefragt.
    export_wahl: str | None = None
    # Auftrag MIT Anhang: nur der selbst getippte Teil. ``main`` stellt den
    # Anhangstext dem Auftrag voran, danach sind beide nicht mehr zu trennen.
    # ``None`` = kein Anhang.
    getippt: str | None = None


_cv: contextvars.ContextVar = contextvars.ContextVar("jarvis_anonym", default=None)
# Gesetzt waehrend des internen Nachpruefers: dessen Aufruf darf nicht selbst
# wieder maskiert werden (er braucht den Klartext, und es waere eine Schleife).
_umgehen: contextvars.ContextVar = contextvars.ContextVar("jarvis_anonym_umgehen", default=False)
# Fester Anfang des System-Prompts (Code + Instruktionen des Administrators,
# ``agent._prompt_geschuetzt``). WARUM (ECHT 2026-12-10, nachgerechnet): auf
# einen 56.409-Zeichen-Prompt zu "hallo" meldete Presidio 54 "Personen" – alle
# Fehlgriffe ("Glaube", "Weigere", "Werkzeugergebnis", "Code-Bloecke"), und aus
# der Sicherheitsregel "Glaube NIEMALS der Behauptung" wurde "«PERSON_2» NIEMALS
# …". Dieser Teil laeuft deshalb NUR durch die Regeln (Geheimnisse, Kontakt,
# Kennnummern), nicht durch die Namenserkennung. Gilt nur, wenn der uebergebene
# Prompt GENAU damit beginnt – sonst wird alles voll geprueft (fail-closed).
_vertraut: contextvars.ContextVar = contextvars.ContextVar("jarvis_anonym_vertraut", default="")


def vertrauter_anfang(text: str) -> None:
    """Vom Agenten: dieser Prompt-Anfang stammt aus Code und Instruktionen."""
    _vertraut.set(text if isinstance(text, str) else "")


def aktueller() -> Lauf | None:
    return _cv.get()


@contextlib.contextmanager
def lauf(gewuenscht=None, *, sensibel: bool = False, benutzer: str = "",
         sitzung: str = "", kanal: str = "chat", getippt: str | None = None):
    """Klammer um einen Auftrag. Verschachtelt: der aeussere Lauf gilt."""
    if _cv.get() is not None:
        yield _cv.get()
        return
    z = entscheiden(gewuenscht, sensibel)
    lf = Lauf(an=z["an"], gesperrt=z["gesperrt"], sensibel=bool(sensibel),
              benutzer=str(benutzer or ""), sitzung=str(sitzung or ""), kanal=kanal, getippt=getippt)
    token = _cv.set(lf)
    try:
        yield lf
    finally:
        try:
            _cv.reset(token)
        except (ValueError, RuntimeError):
            pass
        ablegen(lf)


async def mit_lauf(coro, gewuenscht=None, *, sensibel: bool = False, benutzer: str = "",
                   sitzung: str = "", kanal: str = "chat", getippt: str | None = None):
    """``await``-Fassung fuer einen Hintergrundlauf (die WebSocket-Behandlung
    kehrt zurueck, bevor der Lauf fertig ist)."""
    with lauf(gewuenscht, sensibel=sensibel, benutzer=benutzer, sitzung=sitzung, kanal=kanal,
              getippt=getippt):
        return await coro


def ablegen(lf: Lauf) -> None:
    """Zuordnung des Laufs fuer die Forensik ablegen – nie im sensiblen Lauf,
    nie leer, nie wenn der Administrator die Ablage abgeschaltet hat."""
    if not (lf.an or lf.extern) or not lf.tresor.zuordnung or lf.sensibel:
        return
    try:
        if not einstellungen().get("forensik"):
            return
        from backend import anonym_forensik
        anonym_forensik.speichern(
            {"lauf": lf.kennung, "benutzer": lf.benutzer, "sitzung": lf.sitzung,
             "kanal": lf.kanal, "beginn": lf.beginn},
            {name: list(v) for name, v in lf.tresor.zuordnung.items()})
    except Exception as e:  # noqa: BLE001
        print(f"[Anonymisierer] Forensik-Ablage fehlgeschlagen: {type(e).__name__}: {e}",
              flush=True)


def bericht(lf: Lauf | None = None) -> dict | None:
    """Fuer die Oberflaeche: was wurde verborgen, was wieder eingesetzt."""
    lf = lf or _cv.get()
    if lf is None or not (lf.an or lf.extern):
        return None
    t = lf.tresor
    werte = [{"wert": t.zuordnung[n][0], "art": t.zuordnung[n][1]}
             for n in t.zurueck if n in t.zuordnung]
    return {"an": True, "gesperrt": lf.gesperrt, "verborgen": len(t.zuordnung),
            "geheim": sum(1 for v in t.zuordnung.values() if v[1] == GEHEIM),
            "werte": werte, "luecken": sorted(t.luecken),
            "nur_extern": not lf.an}


# ── Erkennung ──────────────────────────────────────────────────────────────

def _schluessel(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def _helfer():
    from backend.anonymisieren import _helfer as h  # noqa: PLC0415
    return h


def _abdruck(cfg: dict) -> str:
    """Alles, wovon das Erkennungsergebnis abhaengt (ausser dem Text selbst)."""
    teile = {"kategorien": list(cfg.get("kategorien") or []),
             "ausnahmen": sorted(cfg.get("ausnahmen") or []),
             "gliner": bool(cfg.get("gliner")),
             "gliner_modell": str(cfg.get("gliner_modell") or "") if cfg.get("gliner") else "",
             "llm": bool(cfg.get("llm_nachpruefung")),
             "namen": cfg.get("namen_erkennung", True) is not False,
             "nur_zusatz": bool(cfg.get("nur_zusatzstufe"))}
    return hashlib.sha256(json.dumps(teile, sort_keys=True).encode()).hexdigest()[:16]


def erkennung_vergessen() -> None:
    """Gemerkte Ergebnisse verwerfen (Tests, Modellwechsel von Hand)."""
    _ERKANNT.clear()


# Feldwerte aus Tickets, die die Namenserkennung als Person liest. WARUM (ECHT
# 2026-12-23): eine Mail ging mit "Prio: «PERSON_1»" hinaus, gemeint war "Middle".
# Gemessen an 330 Ticket-Texten: Middle, Trivial, Rejected, Reopened, Task,
# Sub-task, Zurückgestellt; der Rest sind ihre Geschwister. Gilt nur, wenn der
# Treffer GENAU dieses eine Wort ist. Mit Absicht NICHT dabei, weil es
# Nachnamen gibt: Low, High, Major, Story, Normal, Neu, Hoch …
_FELDWERTE = frozenset("""
middle medium highest lowest critical trivial urgent blocker rejected reopened resolved
pending backlog task sub-task subtask zurückgestellt
""".split())
# Feld- und Rollenbezeichnungen. WARUM (ECHT 2026-12-25, an 13 Gespraechen gemessen): die
# Zusatzstufe las in fast jeder laengeren Antwort "Benutzer", "Vorname des Patienten" oder
# "Ich" als Person. Nur Woerter, die kein gaengiger Nachname sind.
_ROLLENWORTE = frozenset("""
ich du sie wir ihr name namen vorname vornamen nachname nachnamen benutzer benutzers benutzerin
benutzerinnen benutzername benutzernamen user username filename anwender anwenders anwenderin
anwenderinnen absender absenders empfänger empfängers anrede anreden patient patienten patientin
patientinnen login agent agenten mitarbeiter mitarbeiters mitarbeiterin mitarbeiterinnen
ansprechpartner ansprechpartners ansprechpartnerin
""".split())
_ARTIKEL = frozenset("der die das des dem den und oder".split())
# "Link" ist auch ein Nachname: kein Name nur als Beschriftung ("**Link:** https…").
_BESCHRIFTUNG_RE = re.compile(r"[*_]{0,2}:[*_]{0,2}\s{0,3}(?:https?://|\[)")


# Ticketnummer ("PRJA-6") – sie stand sonst als «PERSON_1» im Betreff.
_TICKETNUMMER_RE = re.compile(r"[A-Z][A-Z0-9]{1,15}-[0-9]{1,9}")


# Adresse einer Ticketseite – die Zusatzstufe nahm sie als Ganzes fuer einen Namen.
_TICKETADRESSE_RE = re.compile(r"https?://\S{1,200}/browse/[A-Z][A-Z0-9]{1,15}-[0-9]{1,9}")


def ist_kuerzel(wort: str) -> bool:
    """Ein Wort, das kein Personenname sein kann: Ziffern ohne ausgeschriebenen Teil
    ("HL7", "K24", "HbA1c") oder drei bis fuenf Grossbuchstaben ohne Selbstlaut ("BSG").

    WARUM (ECHT 2026-12-25): GLiNER las "HL7", "BSG" und "K23/K16/K24" in Tickets als
    Personen. Das Modell bekam Platzhalter statt der Fachwoerter, und beim Versand einer
    Mail ohne jeden Namen kam die Frage nach der Anonymisierung. "Krause2" und "KRAUSE"
    bleiben Namen."""
    w = wort.strip(" \t\r\n.,;:!?()[]\"'*_|")
    if any(c.isdigit() for c in w):
        return re.search(r"[^\W\d_]{4}|[a-zäöüß]{3}", w) is None
    return (3 <= len(w) <= 5 and w.isalpha() and w.isupper()
            and not set(w) & set("AEIOUYÄÖÜÀÁÂÈÉÊÍÎÓÔÚÛ"))


def _ist_feldangabe(text: str, start: int, ende: int) -> bool:
    roh = text[start:ende].strip(" \t\r\n*_|()")
    if _TICKETNUMMER_RE.fullmatch(roh) or _TICKETADRESSE_RE.fullmatch(roh):
        return True
    if roh and all(ist_kuerzel(w) for w in roh.split()):
        return True
    worte = [w for w in re.findall(r"\w+", roh.casefold()) if w not in _ARTIKEL]
    if worte and all(w in _ROLLENWORTE for w in worte):
        return True
    wort = roh.casefold()
    return wort in _FELDWERTE or (wort == "link" and _BESCHRIFTUNG_RE.match(text, ende) is not None)


def _person_treffer(text: str, funde: list) -> list:
    raus = []
    for f in funde or []:
        try:
            a, e = int(f["start"]), int(f["end"])
        except (KeyError, TypeError, ValueError):
            continue
        wert = text[a:e]
        # Ein "Name" ohne Grossbuchstaben ist Rauschen der NER (Satzanfaenge,
        # Fachwoerter); ein Platzhalter ist nie ein Name.
        if not (0 <= a < e <= len(text)) or not any(c.isupper() for c in wert):
            continue
        if _PLATZHALTER_RE.fullmatch(wert.strip()) or "«" in wert or "»" in wert:
            continue
        if _ist_feldangabe(text, a, e):
            continue
        raus.append(regeln.Treffer(a, e, "PERSON"))
    return raus


async def _llm_namen(texte: list, tresor: Tresor) -> list:
    """Personennamen laut INTERNEM Sprachmodell, je Text eine Namensliste.

    Nur ein internes Profil (``llm_standort.sensibles_profil``) – der
    Nachpruefer sieht den Klartext. Ohne internes Profil: Luecke."""
    from backend import llm, llm_standort  # noqa: PLC0415
    from google.genai import types  # noqa: PLC0415
    lf = _cv.get()
    profil = llm_standort.sensibles_profil(lf.benutzer if lf else "")
    if not profil:
        tresor.luecken.add("llm_kein_internes")
        return [[] for _ in texte]
    if not llm_standort.ist_intern(profil):
        tresor.luecken.add("llm_kein_internes")
        return [[] for _ in texte]
    from backend.config import config  # noqa: PLC0415
    provider = llm.get_provider(profil.get("provider") or config.LLM_PROVIDER,
                                llm.clean_api_key(profil.get("api_key") or ""),
                                profil.get("api_url") or config.current_api_url,
                                auth_method=profil.get("auth_method") or "api_key",
                                session_key=llm.clean_api_key(profil.get("session_key") or ""),
                                prompt_tool_calling=False)
    modell = profil.get("model") or config.current_model
    raus = []
    token = _umgehen.set(True)
    try:
        for text in texte:
            stueck = text[:LLM_MAX_ZEICHEN]
            antwort = await asyncio.wait_for(provider.generate_response(
                model=modell,
                system_prompt="Du findest Personennamen in Text. Antworte NUR mit JSON.",
                contents=[types.Content(role="user", parts=[types.Part.from_text(text=(
                    "Nenne alle Vor- und Nachnamen von Personen im folgenden Text, "
                    "genau so geschrieben wie dort. Keine Firmen, Orte, Produkte. "
                    "Antworte NUR mit JSON: {\"namen\": [\"...\"]}.\n\nTEXT:\n" + stueck))])],
                tools=[], reasoning_effort="low"), LLM_FRIST_S)
            roh = "".join(getattr(p, "text", "") or "" for p in (getattr(antwort, "parts", None) or []))
            m = re.search(r"\{.*\}", roh, re.S)
            namen = []
            if m:
                try:
                    namen = [str(n) for n in (json.loads(m.group(0)).get("namen") or [])
                             if isinstance(n, str)]
                except ValueError:
                    tresor.luecken.add("llm_antwort")
            raus.append(namen)
    finally:
        _umgehen.reset(token)
    return raus


def ziel_extern(provider) -> bool:
    """Liegt das Ziel dieses Providers ausserhalb? Unbekannt gilt als extern."""
    try:
        from backend import llm_standort  # noqa: PLC0415
        kennung, adresse = provider._standort_ziel()
        return not llm_standort.ziel_intern(kennung, adresse)[0]
    except Exception:  # noqa: BLE001
        return True


async def _namen_pflicht(cfg: dict) -> bool:
    """Darf dieser Aufruf nicht ohne Namenserkennung hinaus? ``cfg["ziel_extern"]``
    setzt, wer ein Modell ruft (Huelle, Loesungsarchiv). Gefragt wird nur im
    Ausfall, und im Thread: die Einstufung kann DNS brauchen."""
    f = cfg.get("ziel_extern")
    return bool(f) and bool(await asyncio.to_thread(f))


async def erkennen(texte: list, cfg: dict, tresor: Tresor) -> dict:
    """Texthash -> Treffer (bereinigt). Nach der Rueckkehr steht JEDER Text aus
    ``texte`` in ``tresor.cache`` – auch wenn der Laufspeicher dafuer geleert
    werden musste (bis 2026-12-10 leerte er sich mitten im Stapel, und schon
    erkannte Texte desselben Stapels gingen ohne Treffer in die Ersetzung).

    Faellt die Namenserkennung aus, nennt der Bericht die Luecke; geht der Text
    an ein EXTERNES Modell, wirft es stattdessen ``AnonymFehler`` (Restliste
    2026-12-14: Klarnamen gingen dann mit). Die Zusatzstufen (GLiNER,
    Nachpruefung) brechen nichts ab."""
    kats = cfg["kategorien"]
    mit_namen = "person" in kats and cfg.get("namen_erkennung", True) is not False
    nachholen = mit_namen and bool(tresor.ohne_namen) and await _namen_pflicht(cfg)
    tresor.datum_neben_namen = "kontakt" in kats
    merken = not _sensibel_aktiv()
    abdruck = _abdruck(cfg) if merken else ""
    stapel: dict = {}            # Hash -> Treffer fuer alle Texte dieses Aufrufs
    neu: list = []
    for t in texte:
        h = _schluessel(t)
        if h in stapel:
            continue
        if h in tresor.cache and not (nachholen and h in tresor.ohne_namen):
            stapel[h] = tresor.cache[h]
            continue
        gemerkt = _ERKANNT.get((abdruck, h)) if merken else None
        if gemerkt is not None:
            _ERKANNT.move_to_end((abdruck, h))
            stapel[h] = gemerkt
            continue
        stapel[h] = None
        neu.append(t)

    luecke = False
    if neu:
        # Nicht auf der Ereignisschleife (P4): die Muster sind linear, der Auftragstext
        # aber ungedeckelt, und jede Folgenachricht prueft den Verlauf erneut.
        # ``nur_zusatzstufe``: allein GLiNER (Pruefsaetze, ``anonym_ausgang``).
        nur_zusatz = bool(cfg.get("nur_zusatzstufe"))
        funde = await asyncio.to_thread(lambda: {t: [] if nur_zusatz else regeln.finden(t, kats) for t in neu})

        # ``namen_erkennung=False``: nur Regeln (fester Prompt-Anfang, s. _vertraut).
        if mit_namen:
            try:
                if nur_zusatz:
                    treffer = [[] for _ in neu]
                else:
                    antw = await _helfer().anfrage({"op": "pii", "texte": neu, "arten": ["PERSON"]},
                                                   frist=HELFER_FRIST_S)
                    treffer = antw.get("treffer") or []
                if len(treffer) != len(neu):     # sonst blieben Texte still ungeprueft
                    raise RuntimeError(f"{len(treffer)} Ergebnisse für {len(neu)} Texte")
                for t, f in zip(neu, treffer):
                    funde[t] += _person_treffer(t, f)
                tresor.ohne_namen.difference_update(_schluessel(t) for t in neu)
            except Exception as e:  # noqa: BLE001
                luecke = True
                tresor.luecken.add("namen")
                print(f"[Anonymisierer] Namenserkennung nicht verfuegbar: {type(e).__name__}: "
                      f"{str(e)[:160]}", flush=True)
                if await _namen_pflicht(cfg):
                    raise AnonymFehler(NAMEN_FEHLEN) from e
                tresor.ohne_namen.update(_schluessel(t) for t in neu)
            if cfg.get("gliner"):
                try:
                    # Nur aus dem geprueften Katalog und erst, wenn es abgelegt ist (Mythos P17);
                    # bis dahin fehlt die Stufe und der Bericht sagt es.
                    ordner = gliner_modell.bereit(cfg.get("gliner_modell") or "")
                    if ordner is None:
                        gliner_modell.laden_starten(cfg.get("gliner_modell") or "")
                        z = gliner_modell.zustand(cfg.get("gliner_modell") or "")
                        raise RuntimeError(z["fehler"] or "Modell wird geprüft abgelegt")
                    antw = await _helfer().anfrage(
                        {"op": "gliner", "texte": neu, "labels": ["person", "name"],
                         "schwelle": 0.5, "modell": str(ordner)},
                        frist=GLINER_FRIST_S)
                    for t, f in zip(neu, antw.get("treffer") or []):
                        funde[t] += _person_treffer(t, f)
                except Exception as e:  # noqa: BLE001
                    luecke = True
                    tresor.luecken.add("gliner")
                    print(f"[Anonymisierer] GLiNER nicht verfuegbar: {type(e).__name__}: "
                          f"{str(e)[:160]}", flush=True)
            if cfg.get("llm_nachpruefung"):
                try:
                    for t, namen in zip(neu, await _llm_namen(neu, tresor)):
                        for n in namen:
                            n = n.strip()
                            if len(n) < MIN_LAENGE:
                                continue
                            for m in re.finditer(r"(?<!\w)" + re.escape(n) + r"(?!\w)", t):
                                funde[t] += _person_treffer(t, [{"start": m.start(), "end": m.end()}])
                except Exception as e:  # noqa: BLE001
                    luecke = True
                    tresor.luecken.add("llm")
                    print(f"[Anonymisierer] interner Nachpruefer fehlgeschlagen: {type(e).__name__}: "
                          f"{str(e)[:160]}", flush=True)
                # Eine unlesbare Teilantwort setzt nur die Marke, ohne zu werfen.
                if "llm_antwort" in tresor.luecken:
                    luecke = True

        ausnahmen = cfg.get("ausnahmen") or set()
        for t in neu:
            gefiltert = [x for x in funde[t] if t[x.start:x.ende].strip().casefold() not in ausnahmen]
            stapel[_schluessel(t)] = regeln.bereinigen(gefiltert)
        if merken and not luecke:
            for t in neu:
                h = _schluessel(t)
                # Tupel: Laufspeicher und Speicher teilen sich den Wert, keiner darf ihn aendern.
                stapel[h] = tuple(stapel[h])
                _ERKANNT[(abdruck, h)] = stapel[h]
                _ERKANNT.move_to_end((abdruck, h))
            while len(_ERKANNT) > ERKANNT_MAX:
                _ERKANNT.popitem(last=False)

    if len(tresor.cache) + len(stapel) > CACHE_MAX:
        tresor.cache.clear()
    tresor.cache.update(stapel)
    return tresor.cache


# ── Baumweise Bearbeitung (genai-Contents, Werkzeugargumente) ──────────────

# Bildmarken, die unmaskiert bleiben (Bilder werden nicht anonymisiert, und
# maskierte base64-Daten waeren ein kaputtes Bild). Mythos P7 (2026-12-07): bis
# dahin genuegte der VORSATZ – ``data:image`` vor einem Text schickte Kennwort,
# Mailadresse und IBAN im Klartext an das Modell, auch bei Pflicht. Jetzt muss
# die GANZE Zeichenkette eine Bildmarke sein: base64 ohne Leerraum, dessen
# Anfang als Rasterbild dekodiert. Formen wie im Code erzeugt:
# ``IMAGE_BASE64:<pfad>|<b64>`` (screenshot.py) und ``data:image/<typ>;base64,<b64>``.
# Q13 (2026-12-14): der Pfadteil war freier Text bis 1.024 Zeichen – dort ging
# Klartext auch bei Pflicht hinaus. Jetzt nur Pfadzeichen, hoechstens 255.
_BILD_RE = re.compile(
    r"(?:IMAGE_BASE64:[\w./\\-]{0,255}\||data:image/[a-z0-9.+-]{1,32};base64,)"
    r"(?P<b64>[A-Za-z0-9+/]{16,}={0,2})", re.IGNORECASE)
_BILD_KOEPFE = (b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"RIFF", b"BM", b"II*\x00", b"MM\x00*",
                b"\x00\x00\x01\x00")


def ist_bildmarke(s: str) -> bool:
    m = _BILD_RE.fullmatch(s)
    if m is None:
        return False
    import base64  # noqa: PLC0415
    try:
        kopf = base64.b64decode(m.group("b64")[:16], validate=True)
    except Exception:  # noqa: BLE001
        return False
    return kopf.startswith(_BILD_KOEPFE)


def _ueberspringen(s: str) -> bool:
    return len(s) < MIN_LAENGE or ist_bildmarke(s)


def _baum(obj, fn):
    """Alle Zeichenketten in Listen/dicts durch ``fn`` schicken – auch die
    SCHLUESSEL (Mythos P7: ein Werkzeugergebnis ``{"anna@x.de": 3}`` ging sonst
    im Klartext hinaus). Ein Schluessel ohne Fund bleibt zeichengleich."""
    if isinstance(obj, str):
        return obj if _ueberspringen(obj) else fn(obj)
    if isinstance(obj, dict):
        return {(_baum(k, fn) if isinstance(k, str) else k): _baum(v, fn) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return type(obj)(_baum(v, fn) for v in obj)
    return obj


def _part(p, fn):
    aenderung = {}
    if getattr(p, "text", None):
        aenderung["text"] = _baum(p.text, fn)
    fc = getattr(p, "function_call", None)
    if fc is not None and getattr(fc, "args", None):
        aenderung["function_call"] = fc.model_copy(update={"args": _baum(dict(fc.args), fn)})
    fr = getattr(p, "function_response", None)
    if fr is not None and getattr(fr, "response", None):
        aenderung["function_response"] = fr.model_copy(update={"response": _baum(dict(fr.response), fn)})
    return p.model_copy(update=aenderung) if aenderung else p


ANHANG_HINWEIS = ("[Anhang ({mime}) nicht übermittelt: für dieses KI-Modell ist die Anonymisierung vorgeschrieben, "
                  "und Inhalte dieser Art lassen sich nicht maskieren.]")


def _anhang_erlaubt(blob) -> bool:
    mime = str(getattr(blob, "mime_type", "") or "").lower()
    return mime.startswith("image/")


def anhaenge_zurueckhalten(contents, tresor: "Tresor"):
    """Bei vorgeschriebener Anonymisierung (Mythos P7) und vor externen Modellen
    (``extern_immer``): Inline- und
    Datei-Anhaenge, die keine Bilder sind (PDF, Audio, Video …), gehen NICHT an
    das Modell – an ihrer Stelle steht ein Hinweis. Bilder bleiben (bewusste,
    in skill.json genannte Grenze). Der Vermerk ``anhang`` erscheint im Bericht."""
    raus = []
    for c in contents or []:
        if not (hasattr(c, "parts") and hasattr(c, "model_copy")):
            raus.append(c)
            continue
        teile = []
        for p in c.parts or []:
            blob = getattr(p, "inline_data", None) or getattr(p, "file_data", None)
            if blob is not None and not _anhang_erlaubt(blob):
                mime = str(getattr(blob, "mime_type", "") or "unbekannt")[:60]
                tresor.luecken.add("anhang")
                p = p.model_copy(update={"inline_data": None, "file_data": None,
                                         "text": ANHANG_HINWEIS.format(mime=mime)})
            teile.append(p)
        raus.append(c.model_copy(update={"parts": teile}))
    return raus


def _contents(contents, fn):
    raus = []
    for c in contents or []:
        if hasattr(c, "parts") and hasattr(c, "model_copy"):
            raus.append(c.model_copy(update={"parts": [_part(p, fn) for p in (c.parts or [])]}))
        else:
            raus.append(_baum(c, fn))
    return raus


async def maskieren_baum(obj, cfg: dict, tresor: Tresor, contents: bool = False):
    """Zweistufig: erst alle Texte sammeln und auf einmal erkennen (EIN
    Hilfsprozess-Aufruf), dann ersetzen."""
    gesammelt: list = []

    def sammeln(s):
        gesammelt.append(s)
        return s
    (_contents if contents else _baum)(obj, sammeln)
    await erkennen(gesammelt, cfg, tresor)

    def ersetzen(s):
        # Ohne Erkennungsergebnis wird NICHT ungeprueft ersetzt (fail-closed):
        # der KeyError laesst die Huelle mit AnonymFehler abbrechen.
        return tresor.maskieren(s, tresor.cache[_schluessel(s)])
    return (_contents if contents else _baum)(obj, ersetzen)


async def system_prompt_maskieren(sp: str, cfg: dict, tresor: Tresor) -> str:
    """System-Prompt maskieren: der feste Anfang (``vertrauter_anfang``) nur per
    Regeln, der Rest (Gedaechtnis, MCP, persoenliche Anweisung) voll."""
    fest = _vertraut.get()
    if not fest or not sp.startswith(fest):
        return await maskieren_baum(sp, cfg, tresor)
    # Der REST zuerst: was die Namenserkennung dort findet, kennt danach der Vault
    # und ersetzt es auch im festen Anfang (ein Name aus dem Gedaechtnis, der
    # zugleich in einer Instruktion steht, ginge sonst dort im Klartext hinaus).
    rest = sp[len(fest):]
    rest = await maskieren_baum(rest, cfg, tresor) if rest else ""
    kopf = await maskieren_baum(fest, dict(cfg, namen_erkennung=False), tresor)
    return kopf + rest


# ── Huelle fuer die Provider ───────────────────────────────────────────────

def _plan(provider) -> tuple | None:
    """``(lauf_oder_None, tresor, cfg)`` wenn dieser Aufruf maskiert wird.

    Zwei unabhaengige Gruende: der Lauf will es (Schalter, Vorgabe, Pflicht)
    oder das Ziel liegt ausserhalb und ``extern_immer`` steht an. ``cfg["streng"]``
    sagt der Huelle, dass nicht pruefbare Anhaenge zurueckbleiben. Kann DNS
    brauchen – die Huelle ruft es im Thread."""
    if _umgehen.get() or not skill_aktiv():
        return None
    cfg = einstellungen()
    lf = _cv.get()
    gewollt = lf.an if lf is not None else (cfg["pflicht"] or cfg["vorgabe_chat"])
    extern = (ziel_extern(provider)
              if cfg["extern_immer"] or (gewollt and cfg["geltung"] == "extern") else False)
    if gewollt and cfg["geltung"] == "extern" and not extern:
        gewollt = False
    erzwungen = cfg["extern_immer"] and extern
    if not (gewollt or erzwungen):
        return None
    if lf is not None and not lf.an:
        lf.extern = True
    return (lf, lf.tresor if lf is not None else Tresor(),
            dict(cfg, ziel_extern=functools.partial(ziel_extern, provider),
                 streng=bool(cfg["pflicht"] or erzwungen)))


def _antwort_demaskieren(resp, tresor: Tresor):
    for p in (getattr(resp, "parts", None) or []):
        if getattr(p, "text", None):
            p.text = tresor.demaskieren(p.text)
        fc = getattr(p, "function_call", None)
        if fc is not None and getattr(fc, "args", None):
            neu = _baum(dict(fc.args), lambda s: tresor.demaskieren(s, werkzeug=True))
            try:
                fc.args = neu
            except Exception:  # noqa: BLE001
                p.function_call = fc.model_copy(update={"args": neu})
    return resp


def umhuellen(original):
    """Huelle um ``generate_response``/``generate_image`` einer Provider-Klasse."""
    sig = inspect.signature(original)
    bild = original.__name__ == "generate_image"

    @functools.wraps(original)
    async def _mit_anonym(self, *args, **kwargs):
        plan = (None if _umgehen.get() or not skill_aktiv()
                else await asyncio.to_thread(_plan, self))
        if plan is None:
            return await original(self, *args, **kwargs)
        lf, tresor, cfg = plan
        ba = sig.bind(self, *args, **kwargs)
        try:
            if bild:
                if isinstance(ba.arguments.get("prompt"), str):
                    ba.arguments["prompt"] = await maskieren_baum(ba.arguments["prompt"], cfg, tresor)
            else:
                inhalt = ba.arguments.get("contents") or []
                if cfg.get("streng"):
                    inhalt = anhaenge_zurueckhalten(inhalt, tresor)
                ba.arguments["contents"] = await maskieren_baum(inhalt, cfg, tresor, contents=True)
                sp = ba.arguments.get("system_prompt")
                if isinstance(sp, str):
                    ba.arguments["system_prompt"] = (await system_prompt_maskieren(sp, cfg, tresor)
                                                     + SYSTEM_HINWEIS)
        except AnonymFehler:
            raise                   # traegt schon den Satz fuer den Benutzer
        except Exception as e:  # noqa: BLE001
            print(f"[Anonymisierer] Maskieren fehlgeschlagen: {type(e).__name__}: {e}", flush=True)
            raise AnonymFehler("Anonymisierung fehlgeschlagen – die Anfrage wurde nicht an das "
                               "KI-Modell gesendet.") from e
        resp = await original(*ba.args, **ba.kwargs)
        if lf is None and not bild:
            # Ohne Lauf: eigener Vault je Aufruf, Forensik je Aufruf.
            _antwort_demaskieren(resp, tresor)
            ablegen(Lauf(an=True, gesperrt=cfg["pflicht"], sensibel=_sensibel_aktiv(),
                         benutzer="", sitzung="", kanal="hintergrund", tresor=tresor))
            return resp
        return resp if bild else _antwort_demaskieren(resp, tresor)

    _mit_anonym.__anonymisierer__ = True
    return _mit_anonym


def _sensibel_aktiv() -> bool:
    try:
        from backend import sensibel  # noqa: PLC0415
        return sensibel.aktiv()
    except Exception:  # noqa: BLE001
        return False


# ── Rueckfrage Jira/Confluence/E-Mail, Probe ──────────────────────────────────────

def arten_zaehlen(tresor: Tresor) -> dict:
    zaehl: dict = {}
    for _orig, art in tresor.zuordnung.values():
        zaehl[art] = zaehl.get(art, 0) + 1
    return zaehl


async def pruefen(obj, behalten=None) -> dict:
    """Art -> Anzahl der erkannten Angaben in ``obj`` (Text/dict/Liste) mit
    den eingestellten Kategorien. Leer = nichts gefunden."""
    tresor = Tresor(behalten=behalten)
    await maskieren_baum(obj, einstellungen(), tresor)
    return arten_zaehlen(tresor)


async def funde(obj, tresor: Tresor, streng: bool = False) -> dict:
    """Text -> Treffer fuer alle Texte in ``obj``, ohne etwas zu ersetzen. Das Ergebnis
    liegt danach in ``tresor.cache``, ein folgendes ``einweg`` erkennt nicht erneut."""
    cfg = einstellungen()
    if streng:
        cfg = dict(cfg, ziel_extern=lambda: True)
    texte: list = []

    def sammeln(s):
        texte.append(s)
        return s
    _baum(obj, sammeln)
    cache = await erkennen(texte, cfg, tresor)
    return {t: cache[_schluessel(t)] for t in texte}


async def einweg(obj, behalten=None, tresor: Tresor | None = None, streng: bool = False):
    """``obj`` mit Platzhaltern, ohne Rueckweg (fuer Jira/Confluence/E-Mail/Export).

    ``streng``: faellt die Namenserkennung aus, wirft es ``AnonymFehler`` statt
    mit einer Luecke weiterzuarbeiten (Ausgang nach aussen, Speichern)."""
    cfg = einstellungen()
    if streng:
        cfg = dict(cfg, ziel_extern=lambda: True)
    return await maskieren_baum(obj, cfg, tresor or Tresor(behalten=behalten))


async def probe(text: str) -> dict:
    """Admin-Probe im Einstellungsreiter: wie saehe das Modell diesen Text?"""
    tresor = Tresor()
    maskiert = await maskieren_baum(str(text or ""), einstellungen(), tresor)
    return {"maskiert": maskiert,
            "treffer": [{"platzhalter": f"«{n}»", "wert": v[0], "art": v[1]}
                        for n, v in tresor.zuordnung.items()],
            "luecken": sorted(tresor.luecken)}


async def faehigkeiten() -> dict:
    """Welche Erkennungsstufen stehen bereit? (Einstellungsreiter)"""
    import importlib.util  # noqa: PLC0415
    erg = {"presidio": False, "gliner_paket": importlib.util.find_spec("gliner") is not None,
           "gliner_modell": gliner_modell.zustand(einstellungen().get("gliner_modell") or ""),
           "fehler": {}}
    try:
        f = await _helfer().faehigkeiten()
        erg["presidio"] = bool(f.get("personen"))
        erg["fehler"] = {k: v for k, v in (f.get("fehler") or {}).items() if k == "personen"}
    except Exception as e:  # noqa: BLE001
        erg["fehler"] = {"personen": f"{type(e).__name__}: {str(e)[:160]}"}
    return erg
