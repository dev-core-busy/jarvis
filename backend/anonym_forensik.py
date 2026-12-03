"""Anonymisierer: verschluesselte Ablage der Zuordnung Platzhalter -> Original.

WOZU (Festlegung 2026-12-03): Administratoren sollen forensisch nachvollziehen
koennen, was hinter ``«PERSON_1»`` stand – etwa wenn eine Modellantwort oder ein
Protokoll mit Platzhaltern untersucht wird. Deshalb wird je Lauf die Zuordnung
abgelegt, VERSCHLUESSELT (Fernet, Modulschluessel ``data/.anonymkey`` mit dem
Hauptschluessel verpackt, wie ``.mailkey``). Offen stehen nur Metadaten: wann,
wer, Kanal, Anzahl je Art, Herkunft.

* Aufgedeckt wird nur ueber ``aufdecken`` – der Endpunkt verlangt Admin UND
  Freigabe-Code (Broker-Op ``broker.anonym_aufdecken``) und protokolliert jede
  Aufdeckung.
* Frist: Loeschfrist ``protokoll`` (wie das Audit-Protokoll), aufgeraeumt in
  ``log_retention.run_all``.
* Im SENSIBLEN Lauf wird nichts abgelegt (Senke, ``tests/test_sensibel.py``).
* Jede Zeile traegt die Herkunft (``herkunft.ergaenzen``, ``tests/test_herkunft.py``).
"""
from __future__ import annotations

import json
import os
import secrets
import threading
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DATEI = DATA_DIR / "anonym_forensik.jsonl"
SCHLUESSEL_DATEI = DATA_DIR / ".anonymkey"
SCHLUESSEL_MODUS = 0o600
DATEI_MODUS = 0o600

_lock = threading.Lock()


def _fernet():
    from cryptography.fernet import Fernet  # noqa: PLC0415
    from backend import geheimnis_tresor as _tresor  # noqa: PLC0415
    return Fernet(_tresor.modul_schluessel(SCHLUESSEL_DATEI, SCHLUESSEL_MODUS))


def _sensibel() -> bool:
    try:
        from backend import sensibel  # noqa: PLC0415
        return sensibel.aktiv()
    except Exception:  # noqa: BLE001
        return False


def speichern(meta: dict, zuordnung: dict) -> str:
    """Eine Zeile anhaengen; Rueckgabe: Kennung (``""`` = nichts abgelegt)."""
    if _sensibel() or not zuordnung:
        return ""
    arten: dict = {}
    for _name, (_orig, art) in zuordnung.items():
        arten[art] = arten.get(art, 0) + 1
    eintrag = {
        "id": secrets.token_hex(8),
        "ts": time.time(),
        "lauf": str(meta.get("lauf") or ""),
        "benutzer": str(meta.get("benutzer") or ""),
        "sitzung": str(meta.get("sitzung") or ""),
        "kanal": str(meta.get("kanal") or ""),
        "arten": arten,
        "daten": _fernet().encrypt(json.dumps(zuordnung, ensure_ascii=False).encode()).decode(),
    }
    from backend import herkunft  # noqa: PLC0415
    herkunft.ergaenzen(eintrag)
    zeile = json.dumps(eintrag, ensure_ascii=False) + "\n"
    with _lock:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        fd = os.open(DATEI, os.O_WRONLY | os.O_CREAT | os.O_APPEND, DATEI_MODUS)
        try:
            os.write(fd, zeile.encode("utf-8"))
        finally:
            os.close(fd)
    return eintrag["id"]


def _lesen() -> list:
    try:
        roh = DATEI.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    raus = []
    for z in roh.splitlines():
        try:
            e = json.loads(z)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get("id"):
            raus.append(e)
    return raus


def liste(n: int = 200, benutzer: str = "") -> list:
    """Neueste zuerst, OHNE die verschluesselte Zuordnung."""
    eintraege = [e for e in _lesen() if not benutzer or e.get("benutzer") == benutzer]
    eintraege.sort(key=lambda e: e.get("ts") or 0, reverse=True)
    return [{k: v for k, v in e.items() if k != "daten"} for e in eintraege[:max(1, n)]]


def aufdecken(kennung: str) -> dict | None:
    """Zuordnung ``{"PERSON_1": [original, art]}`` oder None (unbekannt)."""
    for e in _lesen():
        if e.get("id") == kennung:
            return json.loads(_fernet().decrypt(str(e.get("daten") or "").encode()).decode())
    return None


def prune_older_than(cut: float) -> int:
    """Zeilen vor ``cut`` entfernen (atomar ueber eine .tmp-Datei)."""
    with _lock:
        alle = _lesen()
        bleiben = [e for e in alle if (e.get("ts") or 0) >= cut]
        weg = len(alle) - len(bleiben)
        if not weg:
            return 0
        tmp = DATEI.with_suffix(".jsonl.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, DATEI_MODUS)
        try:
            os.write(fd, "".join(json.dumps(e, ensure_ascii=False) + "\n"
                                 for e in bleiben).encode("utf-8"))
        finally:
            os.close(fd)
        os.replace(tmp, DATEI)
        return weg
