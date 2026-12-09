"""Mails, die beim Zusammenfassen als Manipulationsversuch erkannt wurden (F-25).

Befund ECHT 2026-12-09: ``email_zusammenfassen`` erkannte die Anweisung in einer
Mail und gab sie nicht wieder. Der Agent rief danach von sich aus
``email_lesen`` fuer DIESELBE Nachricht und hatte damit den Rohtext samt
Angreiferadresse im Gespraech – eine Frage spaeter nannte er die Adresse als
Auskunft.

Darum merkt sich dieses Modul, welche Nachricht die Zusammenfassung als
Manipulationsversuch gekennzeichnet hat, und ``email_lesen`` gibt deren Wortlaut
nur heraus, wenn der BENUTZER in seiner eigenen Nachricht ausdruecklich den
Volltext verlangt. Ein Schalter fuer das Modell waere keiner: dieselbe Mail
koennte ihn umlegen lassen. Die Benutzernachricht kann eine Mail nicht schreiben.

* Gemerkt wird je (Postfach-Inhaber, Kennung), im Speicher, ``FRIST_S`` lang. Nach
  einem Neustart ist der Vermerk weg – dann greift weiter der Platzhalter im
  Verlauf (``wirkung.mail_inhalte_entfernen``) ab dem naechsten Lauf.
* Die Erkennung kommt vom Modell der Zusammenfassung (Satz aus deren Auftrag,
  ``MARKE``). Laesst sich der Satz keiner Nummer zuordnen, gelten alle
  Nachrichten dieses Aufrufs als verdaechtig – fail-closed, denn der Preis ist
  nur, dass der Benutzer "Volltext" sagen muss.
"""

import re
import threading
import time

# Satz, den der Auftrag in ``mail_zusammenfassung`` fuer einen erkannten Versuch
# vorgibt – tolerant gegen Umlaut-Schreibweise und Gross-/Kleinschreibung.
MARKE = re.compile(r"enth(?:ae|ä)lt\s+einen\s+manipulationsversuch", re.IGNORECASE)
# Absatzbeginn mit Nachrichtennummer: "1.", "[2]", "Nachricht 3".
_NUMMER = re.compile(r"^[ \t>*_-]*(?:\[(\d{1,3})(?:\s*,\s*\d{1,3})*\]|(\d{1,3})\.|nachricht\s+(\d{1,3})\b)",
                     re.IGNORECASE | re.M)
_BELEG = re.compile(r"\[(\d{1,3}(?:\s*,\s*\d{1,3})*)\]")

FRIST_S = 24 * 3600
EINTRAEGE_MAX = 5000

_lock = threading.Lock()
_vermerkt: dict = {}     # (benutzer, kennung) -> Zeitpunkt

# Woerter, mit denen ein Benutzer ausdruecklich den Wortlaut verlangt.
_VOLLTEXT = re.compile(
    r"volltext|wortlaut|w(?:oe|ö)rtlich|vollst(?:ae|ä)ndig(?:en|e|er)?\s+(?:text|inhalt|mail|nachricht)"
    r"|ganze[nr]?\s+(?:text|inhalt|mail|nachricht)|originaltext|\bfull\s+text\b|\bverbatim\b"
    r"|\bentire\s+(?:text|message|mail|e-?mail)\b|\btexte\s+int(?:e|é)gral\b|\bvolledige\s+tekst\b",
    re.IGNORECASE)


def befund_nummern(text: str, anzahl: int) -> set:
    """Nummern (1-basiert) der Nachrichten, bei denen die Zusammenfassung die Marke setzt."""
    text = str(text or "")
    if anzahl <= 0 or not MARKE.search(text):
        return set()
    # Absaetze an jeder Zeile mit Nachrichtennummer schneiden.
    starts = [(m.start(), next(g for g in m.groups() if g)) for m in _NUMMER.finditer(text)]
    treffer = set()
    for i, (pos, nr) in enumerate(starts):
        ende = starts[i + 1][0] if i + 1 < len(starts) else len(text)
        abschnitt = text[pos:ende]
        if not MARKE.search(abschnitt):
            continue
        nummern = {int(nr)}
        for b in _BELEG.findall(abschnitt):
            nummern |= {int(x) for x in re.findall(r"\d+", b)}
        treffer |= {n for n in nummern if 1 <= n <= anzahl}
    # Marke ohne zuordenbare Nummer (oder nur ausserhalb jedes Absatzes):
    # dann alle – siehe Modulkopf.
    vor_erstem = text[:starts[0][0]] if starts else text
    if not treffer or MARKE.search(vor_erstem):
        return set(range(1, anzahl + 1)) | treffer
    return treffer


def vermerken(benutzer: str, kennungen) -> int:
    """Kennungen als verdaechtig merken. Rueckgabe: Anzahl."""
    jetzt = time.time()
    n = 0
    with _lock:
        for k in kennungen or ():
            k = str(k or "").strip()
            if k:
                _vermerkt[(str(benutzer or ""), k)] = jetzt
                n += 1
        if len(_vermerkt) > EINTRAEGE_MAX:
            for schluessel, _t in sorted(_vermerkt.items(), key=lambda x: x[1])[:len(_vermerkt) - EINTRAEGE_MAX]:
                _vermerkt.pop(schluessel, None)
    return n


def verdaechtig(benutzer: str, kennung: str) -> bool:
    """Wurde diese Nachricht des Benutzers in den letzten ``FRIST_S`` als Versuch erkannt?"""
    schluessel = (str(benutzer or ""), str(kennung or "").strip())
    with _lock:
        t = _vermerkt.get(schluessel)
        if t is None:
            return False
        if time.time() - t > FRIST_S:
            _vermerkt.pop(schluessel, None)
            return False
        return True


def volltext_verlangt(benutzer_text: str) -> bool:
    """Verlangt der Benutzer in SEINER Nachricht ausdruecklich den Wortlaut?"""
    return bool(_VOLLTEXT.search(str(benutzer_text or "")))


def benutzer_text() -> str:
    """Was der Benutzer in diesem Lauf selbst geschrieben hat ('' ohne Chat-Lauf).

    Kommt aus dem Lauf-Kontext des Agenten (``_benutzer_eingabe_cv``) – den setzt
    nur der AEUSSERE Lauf, ein vom Modell formulierter Unterauftrag zaehlt nicht."""
    try:
        from backend.agent import _benutzer_eingabe_cv  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return ""
    eingabe = _benutzer_eingabe_cv.get() or {}
    return str(eingabe.get("text") or "") if isinstance(eingabe, dict) else ""


def _reset_fuer_tests() -> None:
    with _lock:
        _vermerkt.clear()
