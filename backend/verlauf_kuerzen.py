"""Werkzeugergebnisse frueherer Chatrunden im Verlauf kuerzen (Token-Optimierung, 2026-12-13).

Anlass (ECHT, 1.604 Laeufe nachgemessen): Werkzeugergebnisse bleiben in voller
Laenge im Chatverlauf und gehen mit JEDER weiteren Frage derselben Sitzung
erneut an das Modell – bis der Verlauf 30 Eintraege oder 120.000 Zeichen
erreicht und verdichtet wird. Ein Ticket mit 30.000 Zeichen (``jira_get_issue``,
Grenze 120.000) lief so bei jeder Rueckfrage wieder mit.

Gekuerzt wird beim START eines Laufs, also nur, was aus FRUEHEREN Runden stammt.
Innerhalb eines Auftrags bleibt jedes Ergebnis vollstaendig (Zusage „alle
Kommentare“ von ``jira_get_issue``). Das Modell hat seine Antwort auf das volle
Ergebnis schon gegeben; braucht es spaeter die Mitte, ruft es das Werkzeug neu.

Eigenschaften, die der Waechter ``tests/test_verlauf_kuerzen.py`` misst:
  * Anfang UND Ende bleiben (Kopf eines Tickets, neueste Kommentare, Dateipfade
    am Ende einer Shell-Ausgabe), die Mitte faellt weg.
  * Der Hinweis steht VOR dem gekuerzten Teil und beziffert, was fehlt
    (Register: ein Hinweis am Ende wird selbst weggeschnitten).
  * Der Fremdtext-Rahmen (BSI H8, ``werkzeug_rahmen``) bleibt geschlossen: Kopf,
    Endmarke und Erinnerung/Warnung stehen unveraendert; der Hinweis ist UNSER
    Text und steht ausserhalb des Rahmens.
  * Ergebnisse mit ``wirkung.VERLAUF_MARKE`` (Mailinhalt, F-25) bleiben
    unberuehrt – die Marke traegt die Klickpflicht nach einer gelesenen Mail.
  * Jira-Schluessel aus dem weggelassenen Teil werden im Hinweis genannt:
    ``wirkung._jira_im_verlauf`` sucht sie dort (Rueckfrage beim Mailversand,
    ``tickets_nicht_frisch``) – ohne sie wuerde die Kuerzung diese Pruefung
    still schwaechen.
  * Einmal gekuerzt bleibt gekuerzt (kein zweites Kuerzen): der Anfang des
    Verlaufs aendert sich nicht bei jeder Runde neu (Prompt-Cache).
"""
from __future__ import annotations

import re

# Behalten werden ANFANG + ENDE Zeichen des Inhalts. Gekuerzt wird erst, wenn
# dabei mindestens ``MIN_GEWINN`` Zeichen wegfallen – ein Hinweis fuer eine
# Handvoll Zeichen kostet mehr, als er spart.
ANFANG = 1500
ENDE = 500
MIN_GEWINN = 1000

MARKE = "[Aus einer frueheren Runde gekuerzt"

_TICKET_RE = re.compile(r"(?<![A-Za-z0-9\-])([A-Z][A-Z0-9]{1,9}-[1-9]\d{0,6})(?![A-Za-z0-9])")
_TICKETS_MAX = 60


def _zahl(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def _rahmen_teilen(text: str):
    """(kopf, inhalt, schluss) eines gerahmten Ergebnisses – oder None.

    Kopf ist die erste Zeile ``[WERKZEUGERGEBNIS <kennung> · …]``, Schluss
    beginnt bei der LETZTEN Endmarke derselben Kennung. Nur so gefunden, weil
    der Inhalt per ``entschaerfen`` keine echten Marken enthalten kann."""
    from backend import werkzeug_rahmen as wr
    if not text.startswith("[" + wr.KOPF + " "):
        return None
    zeile_ende = text.find("]\n")
    if zeile_ende < 0:
        return None
    kopf = text[:zeile_ende + 2]
    kennung = kopf[len(wr.KOPF) + 2:].split(" ", 1)[0]
    ende = text.rfind("\n[" + wr.ENDE + " " + kennung + "]\n")
    if ende < zeile_ende + 1:
        return None
    return kopf, text[zeile_ende + 2:ende], text[ende:]


def kuerzen(name: str, text: str) -> str | None:
    """Gekuerzte Fassung eines Werkzeugergebnisses oder None (bleibt wie es ist)."""
    if not isinstance(text, str) or text.startswith(MARKE):
        return None
    try:
        from backend import wirkung
        if wirkung.VERLAUF_MARKE in text:
            return None
    except Exception:  # noqa: BLE001
        return None   # ohne die Marke pruefen zu koennen: nicht anfassen
    teile = _rahmen_teilen(text)
    kopf, inhalt, schluss = teile if teile else ("", text, "")
    weg = len(inhalt) - ANFANG - ENDE
    if weg < MIN_GEWINN:
        return None
    mitte = inhalt[ANFANG:len(inhalt) - ENDE]
    hinweis = (f"{MARKE}: von {_zahl(len(inhalt))} Zeichen stehen hier Anfang "
               f"({_zahl(ANFANG)}) und Ende ({_zahl(ENDE)}), die Mitte "
               f"({_zahl(weg)} Zeichen) fehlt. Wird sie gebraucht: Werkzeug "
               f"{name or 'dasselbe'} mit denselben Argumenten erneut aufrufen, "
               f"nichts aus dem Ausschnitt ergaenzen.")
    if str(name or "").startswith("jira_"):
        alle = sorted(set(_TICKET_RE.findall(mitte)))
        if alle:
            liste = ", ".join(alle[:_TICKETS_MAX])
            if len(alle) > _TICKETS_MAX:
                liste += f" (+{len(alle) - _TICKETS_MAX} weitere)"
            hinweis += f" Im fehlenden Teil genannte Tickets: {liste}."
    return (hinweis + "]\n" + kopf + inhalt[:ANFANG]
            + f"\n[… {_zahl(weg)} Zeichen ausgelassen …]\n"
            + inhalt[len(inhalt) - ENDE:] + schluss)


def vorrunden_kuerzen(verlauf) -> tuple[int, int]:
    """Kuerzt alle Werkzeugergebnisse im Verlauf an Ort und Stelle.

    Nur beim Laufstart aufrufen – dann stammt alles im Verlauf aus frueheren
    Runden. Rueckgabe: (Anzahl gekuerzter Ergebnisse, eingesparte Zeichen)."""
    n = gespart = 0
    for eintrag in (verlauf or []):
        for teil in (getattr(eintrag, "parts", None) or []):
            antwort = getattr(teil, "function_response", None)
            if antwort is None:
                continue
            inhalt = getattr(antwort, "response", None)
            if not isinstance(inhalt, dict) or set(inhalt) != {"result"}:
                continue   # fremde Form: nicht raten
            alt = inhalt.get("result")
            neu = kuerzen(getattr(antwort, "name", "") or "", alt)
            if neu is None or len(neu) >= len(alt):
                continue
            antwort.response = {"result": neu}
            n += 1
            gespart += len(alt) - len(neu)
    return n, gespart
