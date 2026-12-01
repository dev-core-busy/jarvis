#!/usr/bin/env python3
"""Gegenproben zu tests/test_broker_module.py (Broker-Neustart beim Update).

Jede Probe dreht GENAU EINE Zusage zurueck und misst, ob der Waechter das
meldet. Eine Probe, die nicht beisst, ist ein Testmangel – kein Beweis.

Regeln aus dem Register als CODE: jede angefasste Datei steht in der
Sicherung (sonst Exit 2), eine Laufmarke nimmt den Rueckstand eines
abgeschossenen Laufs beim naechsten Start zurueck, ein gruener Basislauf ist
Bedingung. NICHT unter ``timeout`` starten – SIGTERM ohne finally liesse eine
Sabotage im Arbeitsbaum liegen.
"""
from __future__ import annotations

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)


import atexit
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ABL = Path.home() / ".gegen-broker-module"
MARKE = ABL / "LAUF"
# Ablage nach geordnetem Ende abraeumen (tests/lib/gegen_ablage.py) - VOR jedem
# atexit.register dieses Skripts, damit es als Letztes laeuft (atexit: LIFO).
import gegen_ablage  # noqa: E402
gegen_ablage.abraeumen_bei_ende(ABL, marke=MARKE)

UPDM = "backend/update_manager.py"
DATEIEN = [UPDM]

PY = str(ROOT / "venv" / "bin" / "python") if (ROOT / "venv" / "bin" / "python").exists() else sys.executable
W = [PY, str(ROOT / "tests" / "test_broker_module.py")]
UMG = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}


def sichern() -> None:
    ABL.mkdir(parents=True, exist_ok=True)
    for rel in DATEIEN:
        shutil.copy2(ROOT / rel, ABL / rel.replace("/", "__"))
    MARKE.write_text("laeuft\n", encoding="utf-8")


def zurueck() -> None:
    for rel in DATEIEN:
        q = ABL / rel.replace("/", "__")
        if q.is_file():
            shutil.copy2(q, ROOT / rel)


def aufraeumen() -> None:
    zurueck()
    if MARKE.exists():
        MARKE.unlink()


if MARKE.exists():
    print("⚠ Rueckstand eines frueheren Laufs gefunden – wird zurueckgenommen.")
    zurueck()
    MARKE.unlink()


def lauf(cmd) -> tuple[int, str]:
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=300, env=UMG)
    return p.returncode, p.stdout + p.stderr


def bewerte(cmd) -> tuple[bool, str]:
    rc, aus = lauf(cmd)
    bilanz = [z for z in aus.splitlines() if "Ergebnis:" in z]
    if not bilanz:
        # Ein Abbruch ohne Bilanz ist KEIN Biss – er waere von "nicht gelaufen"
        # nicht zu unterscheiden (Register).
        return False, f"ABGEBROCHEN ohne Bilanz (rc={rc})"
    fails = sum(1 for z in aus.splitlines() if "✗" in z)
    return (rc == 1 and fails > 0), f"{bilanz[-1].strip()}"


PROBEN = [
    ("Funktions-Importe der Broker-Dateien ignoriert", UPDM,
     "        stufe1 |= _importe(d, nur_modulebene=False)", "        stufe1 |= _importe(d, nur_modulebene=True)"),
    ("Stufe 2 (Funktions-Importe eine Ebene tief) entfaellt", UPDM,
     "    for d in stufe1:\n        menge |= _importe(d, nur_modulebene=False)\n", ""),
    ("Stufe 3 folgt auch Funktions-Importen (Explosion bis main.py)", UPDM,
     "        for q in _importe(d, nur_modulebene=True):", "        for q in _importe(d, nur_modulebene=False):"),
    ("Stufe 3 entfaellt (kein transitiver Abschluss)", UPDM,
     "    offen = list(menge)\n    while offen:", "    offen = []\n    while offen:"),
    ("try/else/finally auf Modulebene nicht durchsucht", UPDM,
     '                for feld in ("body", "orelse", "finalbody"):', '                for feld in ():'),
    ("Broker-Verzeichnis per Teilstring (broker_client faellt heraus)", UPDM,
     "                if ziel and ziel.name != \"__init__.py\" and ziel.parent != broker_dir:",
     "                if ziel and ziel.name != \"__init__.py\" and \"backend/broker\" not in str(ziel):"),
    ("Unterpaket wird auf __init__ aufgeloest", UPDM,
     "                ziel = _pfad(voll) or (_pfad(paket) if paket else None)",
     "                ziel = (_pfad(paket) if paket else None) or _pfad(voll)"),
    ("Aufrufer ignoriert die Ableitung", UPDM,
     "        return _BROKER_PFADE + tuple(sorted(_broker_module()))", "        return _BROKER_PFADE"),
    ("Ableitungsfehler fail-open (nur feste Liste)", UPDM,
     "              flush=True)\n        return None", "              flush=True)\n        return _BROKER_PFADE"),
    ("Aufrufer nicht fail-closed bei fehlender Ableitung", UPDM,
     "    if ausloeser is None:\n        return True", "    if ausloeser is None:\n        return False"),
]

# ── Regel: jede angefasste Datei ist gesichert ──────────────────────────────
fehlt = {rel for _, rel, *_ in PROBEN} - set(DATEIEN)
if fehlt:
    print(f"\033[31mABBRUCH:\033[0m nicht gesicherte Dateien in den Proben: {sorted(fehlt)}")
    sys.exit(2)

sichern()
atexit.register(aufraeumen)
signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))

print("\033[1mBasislauf\033[0m")
rc, aus = lauf(W)
bil = [z for z in aus.splitlines() if "Ergebnis:" in z]
print(f"  test_broker_module: {bil[-1].strip() if bil else 'KEINE BILANZ'}")
if rc != 0 or not bil:
    print("\033[31mABBRUCH:\033[0m Basis nicht gruen – Gegenproben waeren nicht deutbar")
    sys.exit(2)

print(f"\n\033[1m{len(PROBEN)} Gegenproben\033[0m")
beissen, stumm = 0, []
for name, rel, alt, neu in PROBEN:
    p = ROOT / rel
    s = p.read_text(encoding="utf-8")
    if s.count(alt) != 1:
        print(f"  \033[33m⚠\033[0m {name}: SABOTAGE TRIFFT NICHT ({s.count(alt)}x) – Probe unbrauchbar")
        stumm.append(name + " (trifft nicht)")
        continue
    p.write_text(s.replace(alt, neu, 1), encoding="utf-8")
    try:
        gemeldet, info = bewerte(W)
    finally:
        zurueck()
    if gemeldet:
        beissen += 1
        print(f"  \033[32m✓\033[0m {name} → {info}")
    else:
        stumm.append(name)
        print(f"  \033[31m✗\033[0m {name} → BEISST NICHT ({info})")

abweichend = [rel for rel in DATEIEN
              if (ROOT / rel).read_bytes() != (ABL / rel.replace("/", "__")).read_bytes()]
print(f"\n\033[1mErgebnis: {beissen}/{len(PROBEN)} Proben beissen\033[0m")
print(f"Arbeitsbaum wiederhergestellt: {'ja' if not abweichend else 'NEIN – ' + str(abweichend)}")
if stumm:
    print("Stumm: " + "; ".join(stumm))
sys.exit(1 if (stumm or abweichend) else 0)
