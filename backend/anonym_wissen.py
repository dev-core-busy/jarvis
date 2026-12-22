"""Abgeleitete Wissensdaten ohne personenbezogene Angaben speichern.

Betreiberentscheid 2026-12-22 ("Nur abgeleitete Daten"): was Jarvis selbst aus
Quellen ERZEUGT – Extraktor-Entwuerfe, Destillate, Lernnotizen, Wissensgraph samt
Wiki-Seiten und Widerspruechen –, wird vor dem Speichern anonymisiert. Die
Originaldateien und ihr Suchindex bleiben Klartext, geschuetzt durch Leserechte.
Das Loesungsarchiv hat seinen eigenen, aelteren Weg (``ticket_maskieren``).

Ersetzt wird EINWEG durch neutrale Begriffe ("N. N."), nicht durch Platzhalter:
gelesen wird das spaeter ohne den Lauf, aus dem es stammt. Der Schalter im Chat und
"Anonymisierung vorschreiben" gelten hier nicht; ist der Skill Anonymisierer
ausgeschaltet, bleibt alles wie zuvor.

FAIL-CLOSED: ohne Namenserkennung ``AnonymFehler`` – der Aufrufer speichert nichts
und versucht es spaeter erneut.
"""
from __future__ import annotations

import secrets

from backend import anonymisierer

FEHLT = ("Die Anonymisierung ist gerade nicht möglich – es wurde nichts gespeichert. "
         "Bitte später erneut versuchen.")


def aktiv() -> bool:
    return anonymisierer.skill_aktiv()


def _nach_anrede(text: str) -> set:
    """Namen nach Anrede oder Titel – die zaehlen auch als einzelnes Wort."""
    return {(t.start, t.ende) for t in anonymisierer.regeln.finden(text, ("person",))
            if t.art == "PERSON"}


async def schuetzen(obj):
    """``obj`` (Text, Liste, dict) mit neutralen Begriffen statt Angaben."""
    if not aktiv():
        return obj
    from backend import anonym_ausgang
    from backend import loesungsarchiv_filter as filter_
    from backend.loesungsarchiv import _plausibler_name
    cfg = dict(anonymisierer.einstellungen(), kategorien=list(anonymisierer.regeln.KATEGORIEN),
               llm_nachpruefung=False, ziel_extern=lambda: True)
    texte: list = []
    anonymisierer._baum(obj, lambda x: texte.append(x) or x)
    texte = [t for t in dict.fromkeys(texte) if t]
    if not texte:
        return obj
    try:
        cache = await anonymisierer.erkennen(texte, cfg, anonymisierer.Tresor())
    except anonymisierer.AnonymFehler as e:
        raise anonymisierer.AnonymFehler(FEHLT) from e
    vault = anonym_ausgang.AusgangsTresor()
    funde: dict = {}
    for t in texte:
        gut = []
        nach_anrede = _nach_anrede(t)
        for h in cache[anonymisierer._schluessel(t)]:
            wert = t[h.start:h.ende]
            # Wie im Loesungsarchiv: der Text stammt von einem Modell, deutsche
            # Hauptwoerter sind gross – ein einzelnes Wort ist kein Name.
            if h.art == "PERSON" and not _plausibler_name(wert) and (h.start, h.ende) not in nach_anrede:
                continue
            if h.art == "EMAIL" and filter_._FUNKTION.match(wert):
                continue              # support@… ist Wissen, keine Person
            gut.append(h)
            vault.vormerken(wert, h.art)
        funde[t] = gut

    def ersetzen(x: str) -> str:
        if x not in funde:
            return x
        return filter_.bereiche_ersetzen(
            x, [(h.start, h.ende, h.art) for h in vault.stellen(x, funde[x])])[0]
    return anonymisierer._baum(obj, ersetzen)


async def bereit() -> None:
    """Vor einem Modellaufruf: wirft ``AnonymFehler``, wenn das Ergebnis danach
    nicht anonymisiert werden koennte. Der Text ist jedes Mal ein anderer – die
    Erkennung merkt sich Ergebnisse, ein fester waere nach dem ersten Mal immer gut."""
    await schuetzen(f"Bereitschaft {secrets.token_hex(6)}")


async def entwurf(doc: dict) -> dict:
    """Entwurf der Wissenspruefung: Titel, Zusammenfassung, Fakten, Fragen.
    Quelle und Kennungen bleiben."""
    if not aktiv():
        return doc
    felder = {k: doc[k] for k in ("title", "summary", "facts") if doc.get(k)}
    felder["qa"] = [{"q": p.get("q", ""), "a": p.get("a", "")} for p in doc.get("qa_pairs") or []]
    neu = await schuetzen(felder)
    qa = [{**p, **n} for p, n in zip(doc.get("qa_pairs") or [], neu.pop("qa"))]
    return {**doc, **neu, "qa_pairs": qa}


async def graph(entitaeten: list, relationen: list) -> tuple:
    """Wissensgraph: Personen fallen heraus (samt ihren Beziehungen), ebenso
    Begriffe, deren Name eine Angabe traegt; Beschreibungen werden ersetzt."""
    if not aktiv():
        return entitaeten, relationen
    neu = await schuetzen([{"name": e["name"], "beschreibung": e.get("beschreibung") or ""}
                           for e in entitaeten])
    bleibt = [{**e, "beschreibung": n["beschreibung"]} for e, n in zip(entitaeten, neu)
              if e.get("typ") != "person" and n["name"] == e["name"]]
    namen = {e["name"] for e in bleibt}
    rels = [r for r in relationen if r["von"] in namen and r["nach"] in namen]
    arten = await schuetzen([r["art"] for r in rels])
    return bleibt, [{**r, "art": a} for r, a in zip(rels, arten)]


async def befunde(liste: list) -> list:
    """Widersprueche: die gezeigten Aussagen, nicht Kennungen und Quellen."""
    felder = ("aussage_a", "aussage_b", "frage", "erklaerung")
    neu = await schuetzen([{f: b.get(f) or "" for f in felder} for b in liste])
    return [{**b, **n} for b, n in zip(liste, neu)]
