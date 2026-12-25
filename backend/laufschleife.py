"""Schleifenbremse eines Agentenlaufs (nur Standardbibliothek).

Anlass ECHT 2026-12-25: "sende das Ergebnis per email an <Adresse ohne @>". Das
Modell suchte dreimal hintereinander denselben Namen im Adressbuch und bekam
dreimal dieselbe Antwort. Die alte Bremse brach beim dritten Mal ab und verlangte
dann die Antwort auf die "urspruengliche Frage" – in einem Gespraech mit mehreren
Auftraegen ist das die ERSTE: der Benutzer bekam noch einmal die Ticketliste von
vorher und erfuhr nicht, dass keine Mail hinausging und woran es lag.

Deshalb drei Dinge, fuer Chat und Laeufe ohne Oberflaeche gemeinsam:
  1. Schon beim ZWEITEN gleichen Aufruf mit gleichem Ergebnis ein Hinweis an das
     Modell (`Schleifenbremse.wiederholt`, Wortlaut in werkzeug_rahmen).
  2. Abbruch beim dritten gleichen Schritt in Folge (`Schleifenbremse.schritt`).
  3. Die Abschlussanweisung nennt den AKTUELLEN Auftrag woertlich und die in
     diesem Lauf wirklich ausgefuehrten Werkzeuge (`abschluss_anweisung`).

Gemerkt werden nur Abdruecke, nie Ergebnisse – ein sensibler Lauf hinterlaesst
hier nichts.
"""
from __future__ import annotations

import hashlib
import json
import re

# So oft in Folge derselbe Schritt, dann ist Schluss (der letzte laeuft nicht mehr).
GRENZE = 3
# Laenger wird der Auftrag in der Abschlussanweisung nicht zitiert. Gekuerzt wird
# VORN: Anhangstexte stellt main.py dem Getippten voran.
AUFTRAG_MAX = 1500

# Anhang an den System-Prompt des letzten Aufrufs. Kein interner Name darin: mit
# "MAX_STEPS ERREICHT" erklaerte das Modell dem Benutzer, die Mail scheitere an der
# "Schrittgrenze (MAX_STEPS)" (gemessen auf DEV 2026-12-25).
ABSCHLUSS_SYSTEM = ("\n\n## LETZTER SCHRITT – Antworte JETZT als reiner Text, ohne Tools.")


def signatur(name: str, args) -> str:
    """Werkzeug + Angaben als vergleichbare Zeichenkette (Reihenfolge egal)."""
    try:
        return "%s(%s)" % (name, json.dumps(dict(args) if args else {},
                                            ensure_ascii=False, sort_keys=True))
    except Exception:  # noqa: BLE001 – nicht darstellbare Angaben
        return "%s(%r)" % (name, args)


def _abdruck(ergebnis) -> str:
    return hashlib.sha256(str(ergebnis).encode("utf-8", "replace")).hexdigest()


class Schleifenbremse:
    """Zustand EINES Laufs."""

    def __init__(self):
        self._letzter = None
        self._in_folge = 0
        self._ergebnisse: dict[str, str] = {}

    def schritt(self, aufrufe) -> str:
        """Vor dem Ausfuehren: ``aufrufe`` = [(name, args), …] dieses Schritts.
        Liefert die Signatur, wenn der Schritt zum ``GRENZE``-ten Mal in Folge
        kommt (dann abbrechen), sonst ''."""
        sig = "|".join(signatur(n, a) for n, a in aufrufe)
        self._in_folge = self._in_folge + 1 if sig == self._letzter else 1
        self._letzter = sig
        return sig if self._in_folge >= GRENZE else ""

    def wiederholt(self, name: str, args, ergebnis) -> bool:
        """Nach dem Ausfuehren: True, wenn derselbe Aufruf in diesem Lauf schon
        einmal GENAU dieses Ergebnis hatte (Hinweistext: werkzeug_rahmen). Ein anderes Ergebnis (Abfrage eines
        Fortschritts) ist keine Wiederholung."""
        sig, neu = signatur(name, args), _abdruck(ergebnis)
        gleich = self._ergebnisse.get(sig) == neu
        self._ergebnisse[sig] = neu
        return gleich


def _ausgefuehrt(statistik) -> str:
    zahl: dict[str, int] = {}
    fehler: dict[str, int] = {}
    for s in statistik or []:
        n = str(s.get("tool") or "?")
        zahl[n] = zahl.get(n, 0) + 1
        if not s.get("success", True):
            fehler[n] = fehler.get(n, 0) + 1
    return ", ".join(
        "%s (%d-mal%s)" % (n, z, ", davon %d mit Fehler" % fehler[n] if n in fehler else "")
        for n, z in zahl.items()) or "keine"


def abschluss_anweisung(auftrag: str, statistik=None, schleife: bool = False) -> str:
    """Anweisung fuer den letzten Modellaufruf OHNE Werkzeuge (Schleife,
    Schrittgrenze oder leere Antwort)."""
    a = str(auftrag or "").strip()
    if len(a) > AUFTRAG_MAX:
        a = "[…] " + a[-AUFTRAG_MAX:]
    text = (
        "[Hinweis des Systems, keine Benutzernachricht] Der AKTUELLE Auftrag des "
        "Benutzers lautet:\n<<<\n%s\n>>>\n"
        "Antworte jetzt vollstaendig und direkt auf DIESEN Auftrag, aus den bisherigen "
        "Tool-Ergebnissen. Fruehere Fragen dieses Gespraechs sind schon beantwortet – "
        "gib deren Antworten nicht noch einmal aus. Was die Ergebnisse nicht hergeben, "
        "benennst du als offen, statt es zu ergaenzen.\n"
        "In diesem Auftrag ausgefuehrte Werkzeuge: %s. Eine Handlung, die hier nicht "
        "steht (z. B. senden, anlegen, aendern), ist NICHT geschehen – behaupte sie "
        "nicht und kuendige sie nicht an.\n" % (a, _ausgefuehrt(statistik)))
    if schleife:
        text += (
            "Der Auftrag wurde angehalten, weil sich derselbe Werkzeugaufruf ohne neues "
            "Ergebnis wiederholt hat. Sage dem Benutzer in wenigen Saetzen, was erledigt "
            "ist, was NICHT erledigt ist und woran es liegt, und nenne genau die Angabe, "
            "die du von ihm brauchst. Pruefe dafuer seine Angaben im Auftrag: ist etwas "
            "vertippt oder unvollstaendig (z. B. eine E-Mail-Adresse ohne @), dann nenne "
            "es woertlich.\n")
    return text + ("Rufe KEINE Tools mehr auf. Antworte nur als reiner Text, in der "
                   "Sprache des Benutzers.")


def ist_auskunft(text: str) -> bool:
    """False, wenn der letzte Modellaufruf leer blieb oder selbst abbrach
    (``llm.HINWEIS_UNVOLLSTAENDIG``) – dann gilt ``feste_auskunft``."""
    if not str(text or "").strip():
        return False
    try:
        from backend.llm import HINWEIS_UNVOLLSTAENDIG
    except Exception:  # noqa: BLE001
        return True
    return HINWEIS_UNVOLLSTAENDIG[:60] not in text


def feste_auskunft(statistik=None, lang: str = "de") -> str:
    """Auskunft OHNE Modell nach einer Schleife. Ein weiterer Versuch nur mit dem
    Auftragstext (der "Reset") waere hier falsch: er kennt die Werkzeugergebnisse
    nicht und koennte den Auftrag als erledigt darstellen.
    Beginnt nicht mit einem Emoji – solche Zeilen raeumt der Chat am Ende weg."""
    getan = _ausgefuehrt(statistik)
    if str(lang or "de").lower().startswith("de"):
        return ("Ich habe diesen Auftrag angehalten, weil sich derselbe Schritt ohne neues "
                "Ergebnis wiederholt hat. **Er ist nicht abgeschlossen.**\n\n"
                "Ausgeführte Schritte: %s. Alles andere, etwa ein Versand oder eine Änderung, "
                "ist nicht geschehen.\n\nBitte prüfe deine Angaben (zum Beispiel eine "
                "E-Mail-Adresse ohne @) und schicke den Auftrag noch einmal." % getan)
    return ("I stopped this task because the same step kept repeating without a new result. "
            "**It is not complete.**\n\nSteps carried out: %s. Nothing else, such as sending "
            "or changing anything, has happened.\n\nPlease check your details (for example "
            "an email address without @) and send the task again."
            % getan.replace("-mal", "x").replace("davon", "of which").replace("mit Fehler", "failed")
            .replace("keine", "none"))


def mit_vermerk(text: str, lang: str = "de") -> str:
    """Stellt der Abschlussantwort voran, DASS der Lauf angehalten wurde.

    Der Vermerk kommt vom Code: am echten Modell wiederholte 1 von 8 Abschluessen
    trotz Anweisung nur die Antwort auf die vorige Frage (DEV 2026-12-25) – genau der
    gemeldete Vorfall. Maschinenlesbare Ausgaben (JSON, Marken, HTML) bleiben, wie
    sie sind: ihr Aufrufer zerlegt sie. Beginnt nicht mit einem Emoji, sonst raeumt
    der Chat die Zeile am Ende weg."""
    if re.match(r"\s*[\[{<]", text) or re.search(r"<<<|===|\[\[", text):
        return text
    if str(lang or "de").lower().startswith("de"):
        v = ("**Auftrag angehalten:** Derselbe Schritt hat sich ohne neues Ergebnis wiederholt. "
             "Der Auftrag ist möglicherweise nicht vollständig erledigt.")
    else:
        v = ("**Task stopped:** The same step kept repeating without a new result. "
             "The task may not be fully completed.")
    return v + "\n\n" + text
