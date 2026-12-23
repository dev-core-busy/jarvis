"""Dauerhafte Ablage fertiger Python-Pakete (Haertungsliste 113) – Teil des ROOT-BROKERS.

WARUM: bis 2026-12-23 entstanden die Pakete bei jedem Lauf neu und wurden danach
weggeworfen. Ein Neubau der Umgebung brauchte damit jedes Mal PyPI, auch fuer Fassungen,
die schon einmal geprueft und eingespielt waren. Jetzt bleiben sie liegen; ins Netz geht
nur noch, was die Ablage nicht hat.

⚠ EIN PAKET AUS DER ABLAGE GILT NUR, WENN ALLES PASST: der Eintrag der Lock-Datei (Name,
  Fassung, Pruefsummen) ist derselbe wie beim Einlagern ODER die Pruefsumme der Datei steht
  selbst im Eintrag; dazu die Python-Fassung, und die Datei hat noch die Pruefsumme von
  damals. Alles andere wird geladen wie bisher. Die zweite Bedingung allein genuegt nicht:
  aus Quellen gebaute Pakete (numpy) haben eine Pruefsumme, die keine Lock-Datei kennt.

Eingelagert wird erst nach dem Einspielen und Pruefen. Die Ablage gehoert root und liegt
unter dem Ordner des Code-Schutzes (0700); der Dienst erreicht sie nicht.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import sys
from pathlib import Path

INDEX = "index.json"
_KOPF = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?==([0-9][0-9A-Za-z.+!-]*)")
_ADRESSE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])? @ https://[^\s#]*/([^\s/#]+\.whl)(?=[\s#]|$)")
_DATEI = re.compile(r"^([A-Za-z0-9._]+)-([A-Za-z0-9._+!]+)(?:-\d[^-]*)?-[^-]+-[^-]+-[^-]+\.whl$")


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _python() -> str:
    return "%d.%d" % sys.version_info[:2]


def _kennung(block: str) -> tuple[str, str]:
    """Name und Fassung eines Lock-Eintrags: ``name==1.2`` oder ``name @ https://…whl``
    (Sprachmodell; dort steht die Fassung nur im Dateinamen)."""
    if m := _KOPF.match(block):
        return _norm(m[1]), m[2]
    m = _ADRESSE.match(block)
    d = _DATEI.match(m[2]) if m else None
    return (_norm(m[1]), d[2]) if d and _norm(d[1]) == _norm(m[1]) else ("", "")


def _eintrag(block: str) -> str:
    return hashlib.sha256(" ".join(block.split()).encode()).hexdigest()


def _abschreiben(von: Path, nach: Path | None = None) -> str:
    """Pruefsumme einer gewoehnlichen Datei; mit ``nach`` wird dabei kopiert – geprueft ist
    dann genau das, was drueben liegt."""
    h = hashlib.sha256()
    fd = os.open(von, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as q:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(f"keine gewoehnliche Datei: {von.name}")
        z = open(nach, "wb") if nach else None
        try:
            while block := q.read(1 << 20):
                h.update(block)
                if z:
                    z.write(block)
        finally:
            if z:
                z.close()
    if nach:
        os.chmod(nach, 0o644)
    return h.hexdigest()


def lesen(lager: Path) -> dict[str, dict]:
    """``name==fassung`` -> Eintrag. Leer, wenn die Ablage fehlt oder nicht root gehoert."""
    try:
        st = os.lstat(lager)
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o022:
            return {}
        d = json.loads((lager / INDEX).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: e for k, e in d.items() if isinstance(e, dict) and _DATEI.match(str(e.get("datei")))
            and re.fullmatch(r"[0-9a-f]{64}", str(e.get("sha256")))} if isinstance(d, dict) else {}


def _schreiben(lager: Path, d: dict) -> None:
    tmp = lager / (INDEX + ".tmp")
    tmp.write_text(json.dumps(d, indent=1, sort_keys=True), encoding="utf-8")
    os.chmod(tmp, 0o644)
    os.replace(tmp, lager / INDEX)


def holen(lager: Path, bloecke: list[str], ziel: Path) -> list[str]:
    """Kopiert passende Pakete nach ``ziel``; Rueckgabe: die Eintraege, die noch fehlen."""
    index, offen = lesen(lager), []
    for block in bloecke:
        name, fassung = _kennung(block)
        e = index.get(f"{name}=={fassung}")
        if not e or e.get("python") != _python() or not (
                e.get("eintrag") == _eintrag(block) or f"--hash=sha256:{e['sha256']}" in block.split()):
            offen.append(block)
            continue
        nach = ziel / e["datei"]
        try:
            gut = _abschreiben(lager / e["datei"], nach) == e["sha256"]
        except OSError:
            gut = False
        if not gut:
            nach.unlink(missing_ok=True)
            offen.append(block)
    return offen


def einlagern(lager: Path, raeder: Path, bloecke: list[str], behalten: dict[str, set[str]]) -> int:
    """Eingespielte Pakete aufheben und Ueberholtes loeschen. ``behalten``: Name -> Fassungen,
    die ausser den neuen bleiben (die installierten). Rueckgabe: Pakete in der Ablage."""
    lager.mkdir(mode=0o755, exist_ok=True)
    index = lesen(lager)
    aus_lock = {_kennung(b): b for b in bloecke}
    neu = set()
    for f in sorted(os.listdir(raeder)):
        m = _DATEI.match(f)
        if not m:
            continue
        name, fassung = _norm(m[1]), m[2]
        block = aus_lock.get((name, fassung)) or aus_lock.get((name, fassung.replace("_", "+")))
        if block:
            fassung = _kennung(block)[1]
        schluessel = f"{name}=={fassung}"
        neu.add(schluessel)
        tmp = lager / f".{f}.tmp"
        summe = _abschreiben(raeder / f, tmp)
        alt = index.get(schluessel) or {}
        os.replace(tmp, lager / f)
        index[schluessel] = {"datei": f, "sha256": summe, "python": _python(),
                             "eintrag": _eintrag(block) if block else
                             (alt.get("eintrag", "") if alt.get("sha256") == summe else "")}
    index = {k: e for k, e in index.items()
             if k in neu or k.partition("==")[2] in behalten.get(k.partition("==")[0], set())}
    _schreiben(lager, index)
    bleibt = {e["datei"] for e in index.values()} | {INDEX}
    for f in os.listdir(lager):
        if f not in bleibt:
            (lager / f).unlink(missing_ok=True)
    return len(index)
