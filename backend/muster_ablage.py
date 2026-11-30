"""Mustererkennung: Ablage der Analysen, Quellen und Dokumente.

Die EINE Stelle, die unter ``data/muster_analysen/`` schreibt oder loescht. Die
Endpunkte in ``main.py`` pruefen Freigabe und Rumpf, die Besitzpruefung einer
Analyse steht HIER (``darf``) – damit Seite und Chat-Werkzeuge dieselbe Regel
benutzen.

Ablage (JSON wie der Rest des Projekts)::

    data/muster_analysen/<analyse>/
      meta.json                 – Name, Besitzer, Quellen, Einstellungen, Lauf
      quellen/<quelle>.json     – Dokumente einer Quelle (aus ZIP/Datei)
      ergebnis.json             – Befunde, Begriffe, Cluster, Graph, Deutung

⚠ EIGENER GRAPH JE ANALYSE (Entscheidung des Betreibers 2026-11-29): ZIP-Inhalte
landen NICHT in der Wissenssuche, und der Wissensgraph (``data/graph``) wird
nicht beruehrt. Eine Wissensgruppe als Quelle wird beim LAUF aus dem Index
gelesen (Chunks), nicht kopiert – geloeschtes Wissen verschwindet also mit dem
naechsten Lauf auch aus der Analyse.

⚠ KEIN DATEIBAUM: hochgeladene Archive werden als STROM gelesen, abgelegt
werden nur die erkannten Dokumente (Titel, Text, Datum, Herkunft). Es gibt
damit keinen Pfad aus dem Browser, der auf der Platte landet – Zip-Slip,
Verknuepfungen und versteckte Teile koennen nichts anrichten.

Rechte: Ordner 0750, Dateien 0640 (``sandbox.PRIVATE_DIRS`` + ``_APP_DENY_REL``):
die Inhalte stammen aus Tickets, Quelltext und Wissensgruppen und gehoeren nur
dem Backend.
"""
from __future__ import annotations

import os
import re
import secrets
import shutil
import threading
import time
from pathlib import Path

from backend import atomar

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BASIS = PROJECT_ROOT / "data" / "muster_analysen"
DIR_MODUS = 0o750
DATEI_MODUS = 0o640

MAX_ANALYSEN_JE_BENUTZER = 50
MAX_QUELLEN = 8
MAX_NAME = 80
# Obergrenzen je Quelle: ein Jira-Export mit 20.000 Tickets passt, ein
# versehentlich abgelegtes Datenbank-Abbild nicht.
MAX_DOKUMENTE_JE_QUELLE = 20000
MAX_TEXT_JE_QUELLE = 60 * 1024 * 1024
MAX_TEXT_JE_DOKUMENT = 20000

# Einstellungen je Analyse – Vorgaben und Grenzen an EINER Stelle.
EINSTELLUNGEN = {
    # Vergleichsfenster fuer "vorher/nachher" in Tagen
    "fenster_tage": (14, 1, 180),
    # Mindestzahl Dokumente nach dem Ereignis, damit eine Haeufung zaehlt
    "min_treffer": (3, 2, 1000),
    # Mindestgroesse eines Themen-Clusters
    "min_cluster": (3, 2, 1000),
}

_KENNUNG = re.compile(r"^[a-f0-9]{12}$")
_sperre = threading.RLock()


class AblageFehler(ValueError):
    """Fehler mit einer Meldung, die der Benutzer lesen soll."""


# ─── Pfade ──────────────────────────────────────────────────────────────────

def _basis() -> Path:
    """Als Funktion, damit ein Test ``BASIS`` umlenken kann."""
    return BASIS


def kennung_ok(k) -> bool:
    return isinstance(k, str) and bool(_KENNUNG.match(k))


def _ordner(aid: str) -> Path:
    if not kennung_ok(aid):
        raise AblageFehler("Unbekannte Analyse.")
    return _basis() / aid


def _anlegen(p: Path) -> None:
    p.mkdir(mode=DIR_MODUS, parents=True, exist_ok=True)
    try:
        os.chmod(p, DIR_MODUS)
    except PermissionError:
        pass


def _meta_pfad(aid: str) -> Path:
    return _ordner(aid) / "meta.json"


def _quelle_pfad(aid: str, qid: str) -> Path:
    if not kennung_ok(qid):
        raise AblageFehler("Unbekannte Quelle.")
    return _ordner(aid) / "quellen" / f"{qid}.json"


def _quelldatei_entfernen(aid: str, qid: str) -> None:
    """Dokumente einer Quelle samt der Sicherung von ``atomar`` (``.bak``)
    entfernen – sonst bleibt der vorige Stand nach "Dateien entfernen" bzw.
    "Quelle loeschen" auf der Platte liegen (Befund Mythos 5.2, N9)."""
    p = _quelle_pfad(aid, qid)
    for q in (p, atomar._sicherung(p)):
        q.unlink(missing_ok=True)


def _ergebnis_pfad(aid: str) -> Path:
    return _ordner(aid) / "ergebnis.json"


def _schreiben(p: Path, daten) -> None:
    _anlegen(_basis())
    _anlegen(p.parent)
    atomar.schreiben(p, daten, modus=DATEI_MODUS, indent=None)


def _name(roh, feld: str = "Name") -> str:
    if not isinstance(roh, str) or not roh.strip():
        raise AblageFehler(f"{feld} fehlt.")
    s = " ".join(roh.split())
    if len(s) > MAX_NAME:
        raise AblageFehler(f"{feld} ist länger als {MAX_NAME} Zeichen.")
    return s


def _norm_benutzer(u: str) -> str:
    return (u or "").strip().lower()


# ─── Analysen ───────────────────────────────────────────────────────────────

def _meta_lesen(aid: str) -> dict | None:
    p = _meta_pfad(aid)
    try:
        d = atomar.lesen(p, None, pruefen=lambda x: isinstance(x, dict))
    except atomar.Unlesbar:
        return None
    return d if isinstance(d, dict) else None


def darf(meta: dict | None, benutzer: str, admin: bool) -> bool:
    """Besitzer oder Administrator. Fail-closed bei fehlendem Besitzer."""
    if not meta:
        return False
    if admin:
        return True
    b = _norm_benutzer(meta.get("besitzer", ""))
    return bool(b) and b == _norm_benutzer(benutzer)


def holen(aid: str, benutzer: str, admin: bool) -> dict:
    """Meta einer Analyse – ``AblageFehler`` bei fehlender ODER fremder Analyse.

    Beide Faelle melden dasselbe: eine fremde Analyse soll sich nicht durch
    eine andere Meldung verraten.
    """
    with _sperre:
        m = _meta_lesen(aid) if kennung_ok(aid) else None
    if not darf(m, benutzer, admin):
        raise AblageFehler("Unbekannte Analyse.")
    return m


def liste(benutzer: str, admin: bool) -> list[dict]:
    """Eigene Analysen (Admins: alle), neueste zuerst – ohne Dokumente."""
    aus = []
    b = _basis()
    if not b.is_dir():
        return aus
    for p in b.iterdir():
        if not kennung_ok(p.name) or not p.is_dir() or p.is_symlink():
            continue
        m = _meta_lesen(p.name)
        if darf(m, benutzer, admin):
            aus.append(m)
    aus.sort(key=lambda m: m.get("geaendert", 0), reverse=True)
    return aus


def anlegen(name, benutzer: str) -> dict:
    n = _name(name)
    if not _norm_benutzer(benutzer):
        raise AblageFehler("Kein angemeldeter Benutzer.")
    with _sperre:
        eigene = [m for m in liste(benutzer, False)]
        if len(eigene) >= MAX_ANALYSEN_JE_BENUTZER:
            raise AblageFehler(f"Höchstens {MAX_ANALYSEN_JE_BENUTZER} Analysen je Benutzer – "
                               "bitte erst eine alte löschen.")
        aid = secrets.token_hex(6)
        jetzt = time.time()
        meta = {"id": aid, "name": n, "besitzer": _norm_benutzer(benutzer),
                "angelegt": jetzt, "geaendert": jetzt, "quellen": [],
                "einstellungen": {k: v[0] for k, v in EINSTELLUNGEN.items()},
                "lauf": {}}
        _anlegen(_basis())
        _anlegen(_ordner(aid))
        _schreiben(_meta_pfad(aid), meta)
    return meta


def _meta_aendern(aid: str, benutzer: str, admin: bool, fn) -> dict:
    """Lesen, pruefen, aendern, schreiben – unter EINER Sperre."""
    with _sperre:
        m = holen(aid, benutzer, admin)
        fn(m)
        m["geaendert"] = time.time()
        _schreiben(_meta_pfad(aid), m)
        return m


def einstellungen_pruefen(roh) -> dict:
    if not isinstance(roh, dict):
        raise AblageFehler("Einstellungen müssen ein Objekt sein.")
    fremd = sorted(set(roh) - set(EINSTELLUNGEN))
    if fremd:
        raise AblageFehler(f"Unbekannte Einstellung: {', '.join(fremd)}")
    aus = {}
    for k, v in roh.items():
        _, lo, hi = EINSTELLUNGEN[k]
        if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
            raise AblageFehler(f"{k}: ganze Zahl zwischen {lo} und {hi} erwartet.")
        aus[k] = v
    return aus


def einstellungen(meta: dict) -> dict:
    """Wirksame Einstellungen (Vorgaben + gespeicherte, gueltige Werte)."""
    st = {k: v[0] for k, v in EINSTELLUNGEN.items()}
    roh = meta.get("einstellungen") if isinstance(meta.get("einstellungen"), dict) else {}
    for k, (_, lo, hi) in EINSTELLUNGEN.items():
        v = roh.get(k)
        if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi:
            st[k] = v
    return st


def aendern(aid: str, benutzer: str, admin: bool, name=None, einst=None) -> dict:
    neu_name = _name(name) if name is not None else None
    neu_einst = einstellungen_pruefen(einst) if einst is not None else None

    def fn(m):
        if neu_name is not None:
            m["name"] = neu_name
        if neu_einst:
            m["einstellungen"] = {**einstellungen(m), **neu_einst}
    return _meta_aendern(aid, benutzer, admin, fn)


def loeschen(aid: str, benutzer: str, admin: bool) -> None:
    with _sperre:
        m = holen(aid, benutzer, admin)
        if (m.get("lauf") or {}).get("laeuft"):
            raise AblageFehler("Die Analyse läuft gerade – bitte erst abbrechen.")
        o = _ordner(aid)
        if o.is_symlink():
            raise AblageFehler("Unbekannte Analyse.")
        shutil.rmtree(o)


def _ordner_groesse(o: Path) -> int:
    """Belegter Platz einer Analyse in Bytes (Symlinks zaehlen nicht)."""
    n = 0
    for p in o.rglob("*"):
        try:
            if p.is_file() and not p.is_symlink():
                n += p.stat().st_size
        except OSError:
            continue
    return n


def uebersicht() -> list[dict]:
    """Alle Analysen aller Benutzer fuer die Verwaltung – NUR Metadaten.

    Bewusst ohne Quellnamen, Dateinamen und Befunde: die Verwaltung soll
    Platz und Besitz sehen, nicht den Inhalt fremder Analysen.
    """
    aus = []
    for m in liste("", True):
        quellen = m.get("quellen") or []
        lauf = m.get("lauf") or {}
        aus.append({
            "id": m.get("id"),
            "name": m.get("name", ""),
            "besitzer": m.get("besitzer", ""),
            "angelegt": m.get("angelegt"),
            "geaendert": m.get("geaendert"),
            "quellen": len(quellen),
            "dokumente": sum(int(q.get("dokumente") or 0) for q in quellen),
            "groesse": _ordner_groesse(_ordner(m["id"])),
            "lauf": {"laeuft": bool(lauf.get("laeuft")), "ende": lauf.get("ende"),
                     "phase": lauf.get("phase", ""), "fehler": bool(lauf.get("fehler"))},
        })
    return aus


# ─── Quellen ────────────────────────────────────────────────────────────────

def _quelle_finden(m: dict, qid: str) -> dict:
    for q in m.get("quellen") or []:
        if q.get("id") == qid:
            return q
    raise AblageFehler("Unbekannte Quelle.")


def quelle_anlegen(aid: str, benutzer: str, admin: bool, name) -> dict:
    n = _name(name, "Name der Quelle")
    neu = {"id": secrets.token_hex(6), "name": n, "inhalte": [], "dokumente": 0,
           "gruppen": [], "angelegt": time.time()}

    def fn(m):
        if len(m.get("quellen") or []) >= MAX_QUELLEN:
            raise AblageFehler(f"Höchstens {MAX_QUELLEN} Quellen je Analyse.")
        m.setdefault("quellen", []).append(neu)
    _meta_aendern(aid, benutzer, admin, fn)
    return neu


def quelle_umbenennen(aid: str, benutzer: str, admin: bool, qid: str, name) -> dict:
    n = _name(name, "Name der Quelle")
    return _meta_aendern(aid, benutzer, admin, lambda m: _quelle_finden(m, qid).__setitem__("name", n))


def quelle_loeschen(aid: str, benutzer: str, admin: bool, qid: str) -> dict:
    def fn(m):
        _quelle_finden(m, qid)
        if (m.get("lauf") or {}).get("laeuft"):
            raise AblageFehler("Die Analyse läuft gerade – bitte erst abbrechen.")
        m["quellen"] = [q for q in m["quellen"] if q.get("id") != qid]
    with _sperre:
        m = _meta_aendern(aid, benutzer, admin, fn)
        _quelldatei_entfernen(aid, qid)
    return m


def gruppe_setzen(aid: str, benutzer: str, admin: bool, qid: str, gruppen: list[str]) -> dict:
    """Wissensgruppen einer Quelle ERSETZEN (leer = keine)."""
    def fn(m):
        _quelle_finden(m, qid)["gruppen"] = list(dict.fromkeys(gruppen))
    return _meta_aendern(aid, benutzer, admin, fn)


def dokumente_lesen(aid: str, qid: str) -> list[dict]:
    """Abgelegte Dokumente einer Quelle (ohne Rechtepruefung – der Aufrufer
    hat ``holen`` schon gerufen)."""
    try:
        d = atomar.lesen(_quelle_pfad(aid, qid), {"dokumente": []},
                         pruefen=lambda x: isinstance(x, dict))
    except atomar.Unlesbar:
        return []
    doks = d.get("dokumente") if isinstance(d, dict) else None
    return doks if isinstance(doks, list) else []


def dokumente_anhaengen(aid: str, benutzer: str, admin: bool, qid: str,
                        neue: list[dict], inhalt: dict) -> dict:
    """Dokumente an eine Quelle haengen (ZIP/Datei abgelegt).

    Gleicher ``schluessel`` (Ticketnummer, Commit-Hash, Pfad im Archiv) ERSETZT
    den alten Eintrag – ein zweiter, aktuellerer Export soll die Tickets nicht
    doppelt zaehlen. Rueckgabe ``{"neu", "ersetzt", "gesamt", "gekappt"}``.
    """
    with _sperre:
        m = holen(aid, benutzer, admin)
        q = _quelle_finden(m, qid)
        if (m.get("lauf") or {}).get("laeuft"):
            raise AblageFehler("Die Analyse läuft gerade – bitte erst abbrechen.")
        alt = dokumente_lesen(aid, qid)
        nach_schluessel = {d.get("schluessel"): i for i, d in enumerate(alt) if d.get("schluessel")}
        neu_n = ersetzt = gekappt = 0
        groesse = sum(len(d.get("text") or "") for d in alt)
        for d in neue:
            s = d.get("schluessel")
            if s and s in nach_schluessel:
                alt[nach_schluessel[s]] = d
                ersetzt += 1
                continue
            if len(alt) >= MAX_DOKUMENTE_JE_QUELLE or groesse + len(d.get("text") or "") > MAX_TEXT_JE_QUELLE:
                gekappt += 1
                continue
            d["id"] = f"d{len(alt):05d}"
            # Kennungen bleiben stabil: auch nach dem Ersetzen behaelt ein Eintrag
            # seine Nummer (Belege in einem alten Ergebnis zeigen weiter richtig).
            if s:
                nach_schluessel[s] = len(alt)
            alt.append(d)
            groesse += len(d.get("text") or "")
            neu_n += 1
        for i, d in enumerate(alt):
            d.setdefault("id", f"d{i:05d}")
        _schreiben(_quelle_pfad(aid, qid), {"dokumente": alt})
        q["dokumente"] = len(alt)
        q.setdefault("inhalte", []).append({**inhalt, "zeit": time.time(),
                                            "neu": neu_n, "ersetzt": ersetzt})
        q["inhalte"] = q["inhalte"][-50:]
        m["geaendert"] = time.time()
        _schreiben(_meta_pfad(aid), m)
    return {"neu": neu_n, "ersetzt": ersetzt, "gesamt": len(alt), "gekappt": gekappt}


def dokumente_leeren(aid: str, benutzer: str, admin: bool, qid: str) -> dict:
    """Alle abgelegten Dokumente einer Quelle entfernen (Gruppen bleiben)."""
    def fn(m):
        q = _quelle_finden(m, qid)
        if (m.get("lauf") or {}).get("laeuft"):
            raise AblageFehler("Die Analyse läuft gerade – bitte erst abbrechen.")
        q["dokumente"] = 0
        q["inhalte"] = []
    with _sperre:
        m = _meta_aendern(aid, benutzer, admin, fn)
        _quelldatei_entfernen(aid, qid)
    return m


# ─── Lauf und Ergebnis ──────────────────────────────────────────────────────

def lauf_setzen(aid: str, **felder) -> dict:
    """Laufzustand fortschreiben (OHNE Besitzpruefung – nur der Lauf selbst)."""
    with _sperre:
        m = _meta_lesen(aid)
        if m is None:
            return {}
        lauf = dict(m.get("lauf") or {})
        lauf.update(felder)
        m["lauf"] = lauf
        _schreiben(_meta_pfad(aid), m)
        return lauf


def verwaiste_laeufe_beenden() -> int:
    """Beim Start: ein Lauf, der beim Beenden des Dienstes ``laeuft`` stand,
    ist tot – sonst bliebe die Analyse fuer immer gesperrt."""
    n = 0
    b = _basis()
    if not b.is_dir():
        return 0
    for p in b.iterdir():
        if not kennung_ok(p.name):
            continue
        m = _meta_lesen(p.name)
        if m and (m.get("lauf") or {}).get("laeuft"):
            lauf_setzen(p.name, laeuft=False, ende=time.time(),
                        fehler="Der Dienst wurde während des Laufs neu gestartet.")
            n += 1
    return n


def ergebnis_schreiben(aid: str, daten: dict) -> None:
    with _sperre:
        _schreiben(_ergebnis_pfad(aid), daten)


def ergebnis_lesen(aid: str) -> dict | None:
    try:
        d = atomar.lesen(_ergebnis_pfad(aid), None, pruefen=lambda x: isinstance(x, dict))
    except atomar.Unlesbar:
        return None
    return d if isinstance(d, dict) else None
