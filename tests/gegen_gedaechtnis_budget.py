#!/usr/bin/env python3
"""Gegenprobe zu tests/test_gedaechtnis_budget.py: beisst der Waechter?

Jede Probe dreht EINE Zusage der Gedaechtnis-Auswahl zurueck – in einer KOPIE von backend/
und des Waechters (eigenes Wegwerf-Verzeichnis je Probe; der Waechter rechnet
seine Wurzel aus dem eigenen Pfad und laeuft damit gegen die Kopie). Der
Arbeitsbaum wird nie beschrieben; vorher gruener Basislauf in der Kopie,
danach md5-Vergleich des Arbeitsbaums. Ohne Bytecode. Ein Abbruch ohne
Bilanz zaehlt NICHT als Biss.

Exit 0 = alle Proben beissen, 1 = mindestens eine nicht, 2 = konnte nicht laufen.
"""
from __future__ import annotations

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)


import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_PY = ROOT / "venv" / "bin" / "python"
PY = str(_PY if _PY.exists() else sys.executable)
NAME = "gedaechtnis_budget"
WAECHTER = "tests/test_gedaechtnis_budget.py"


def md5(pfad: Path) -> str:
    return hashlib.md5(pfad.read_bytes()).hexdigest()


MEM = "backend/tools/memory.py"
AG = "backend/agent.py"

PROBEN = [
    ("Budget wird nie angewandt (immer Vollladen)", MEM,
     "    if len(voll) <= GEDAECHTNIS_BUDGET:\n        return voll\n",
     "    return voll\n"),
    ("Auswahl auch unter dem Budget", MEM,
     "    if len(voll) <= GEDAECHTNIS_BUDGET:\n        return voll\n", ""),
    ("unpassende Eintraege werden mitgeladen", MEM,
     "        if punkte > 0 and len(z) + 1 <= rest:\n",
     "        if len(z) + 1 <= rest:\n"),
    ("Schluessel zaehlt nicht doppelt", MEM,
     "        punkte = 2 * len(aufgabe & k_st) + len(aufgabe & v_st)\n",
     "        punkte = len(aufgabe & k_st) + len(aufgabe & v_st)\n"),
    ("Praeferenzen nur bei Passung", MEM,
     '        if key.lower().startswith("praeferenz_"):\n',
     '        if key.lower().startswith("praeferenz-nie_"):\n'),
    ("Praeferenzen ungedeckelt", MEM,
     "    p_rest = min(PRAEFERENZ_BUDGET, budget)\n",
     "    p_rest = budget\n"),
    ("Praeferenzen aelteste zuerst", MEM,
     "    for _st, key, val in sorted(praef, reverse=True):\n",
     "    for _st, key, val in sorted(praef):\n"),
    ("Grenze nur fuer Eintraege, nicht fuer den ganzen Block", MEM,
     "    while len(text) > budget and (gewaehlt or zeilen_praef):\n",
     "    while False:\n"),
    ("zu langer Eintrag wird gekuerzt statt uebersprungen", MEM,
     "        if punkte > 0 and len(z) + 1 <= rest:\n",
     # Platz fuer Ueberschriften lassen – sonst nimmt die Gesamtgrenze den
     # gekuerzten Eintrag wieder heraus und die Probe misst die falsche Schranke.
     "        z = z[:max(rest - 600, 0)]\n        if punkte > 0 and z and len(z) + 1 <= rest:\n"),
    ("Stamm wieder 6 Zeichen (Beugung faellt)", MEM,
     "            out.add(w[:5])\n",
     "            out.add(w[:6])\n"),
    ("bei Gleichstand nicht der neuere zuerst", MEM,
     "    kandidaten.sort(key=lambda x: x[1], reverse=True)\n", ""),
    ("Gleichstand nach Einfuegereihenfolge", MEM,
     "    kandidaten.sort(key=lambda x: x[2])\n", ""),
    ("beim Kuerzen auf die Grenze nicht mitgezaehlt", MEM,
     "            zeilen_praef.pop()\n            art = \"praeferenz\"\n"
     "        ausgelassen[art] = ausgelassen.get(art, 0) + 1\n        text = _block()\n",
     "            zeilen_praef.pop()\n            art = \"praeferenz\"\n        text = _block()\n"),
    ("Hinweiszeile fehlt", MEM,
     "        if ausgelassen:\n            arten = ", "        if False:\n            arten = "),
    # ── Auswahl je Chat-Sitzung (Review-Optimierung 2026-12-20) ──
    ("Sitzung wird nie genutzt (Auswahl je Nachricht)", MEM,
     "    if sitzung and not _sensibel():\n", "    if False:\n"),
    ("sensibler Lauf wird trotzdem gemerkt", MEM,
     "    if sitzung and not _sensibel():\n", "    if sitzung:\n"),
    ("gemerkte Eintraege stehen nicht zuerst", MEM,
     "    for key in (vorher or []):\n", "    for key in ():\n"),
    ("Benutzer fehlt im Sitzungsschluessel", MEM,
     '    schluessel = (norm_user(username or "") or "jarvis", str(sitzung))\n',
     '    schluessel = ("", str(sitzung))\n'),
    ("Neuaufbau in jeder Runde mit Ueberlauf", MEM,
     "        if verdraengt and runden >= SITZUNG_NEUAUFBAU_AB:\n", "        if verdraengt:\n"),
    ("nie neu aufgebaut", MEM,
     "        if verdraengt and runden >= SITZUNG_NEUAUFBAU_AB:\n", "        if False:\n"),
    ("Neuaufbau ohne Gewinnpruefung", MEM,
     "            if not set(neu[1]) <= set(keys):\n", "            if True:\n"),
    ("neu Passendes zaehlt nicht als verdraengt", MEM,
     "            if punkte > 0 and len(z) + 1 <= budget:\n                verdraengt += 1\n", ""),
    ("Sitzungsspeicher ungedeckelt", MEM,
     "        while len(_sitzungen) > SITZUNGEN_MAX:\n", "        while False:\n"),
    ("benutzte Sitzung rueckt nicht nach hinten", MEM,
     "        stand = _sitzungen.pop(schluessel, None)\n", "        stand = _sitzungen.get(schluessel)\n"),
    ("Agent: Unter-Agent bekommt die Sitzung", AG,
     '        _gd_sitzung = "" if self.is_sub_agent else (session_id or "")\n',
     '        _gd_sitzung = session_id or ""\n'),
    ("Agent laedt ohne Sitzung", AG,
     "load_selective_memory(task_text, username=username, sitzung=_gd_sitzung)\n",
     "load_selective_memory(task_text, username=username)\n"),
]

KOPIEREN = ["backend", WAECHTER]
# Dateien, die eine Probe anfassen darf (liegen in der Kopie).
KOPIEREN_DATEIEN = sorted({p[1] for p in PROBEN} | {WAECHTER})


def kopie_anlegen(ziel: Path) -> None:
    for rel in KOPIEREN:
        q, z = ROOT / rel, ziel / rel
        z.parent.mkdir(parents=True, exist_ok=True)
        if q.is_dir():
            shutil.copytree(q, z, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            shutil.copy2(q, z)


def lauf(wurzel: Path) -> tuple[int, int]:
    """(FAIL-Zahl, rc) des Waechters in der Kopie; FAIL -1 = ohne Bilanz/Abbruch."""
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([PY, str(wurzel / WAECHTER)], capture_output=True, text=True,
                       timeout=600, cwd=str(wurzel), env=env)
    m = re.search(r"(\d+) OK, (\d+) FAIL", r.stdout)
    if r.returncode == 2 or not m:
        return -1, r.returncode
    return int(m.group(2)), r.returncode


def main() -> int:
    global PROBEN
    # Teillauf: <harness> <Teil eines Probennamens> …
    if sys.argv[1:]:
        PROBEN = [p for p in PROBEN if any(a.lower() in p[0].lower() for a in sys.argv[1:])]
        if not PROBEN:
            print("ABBRUCH: keine Probe mit diesem Namen")
            return 2
    if {p[1] for p in PROBEN} - set(KOPIEREN_DATEIEN):
        print("ABBRUCH: Probe fasst eine Datei ausserhalb der Kopie an")
        return 2
    vorher = {d: md5(ROOT / d) for d in KOPIEREN_DATEIEN}
    with tempfile.TemporaryDirectory(prefix="gegen_%s_" % NAME) as tmp:
        basis = Path(tmp) / "basis"
        kopie_anlegen(basis)
        fails, rc = lauf(basis)
        if fails != 0:
            print("ABBRUCH: Basislauf nicht gruen (FAIL=%s, rc=%s)" % (fails, rc))
            return 2
        print("Basislauf gruen.\n")
        beissen = 0
        for i, (name, datei, alt, neu) in enumerate(PROBEN, 1):
            w = Path(tmp) / ("p%02d" % i)
            kopie_anlegen(w)
            ziel = w / datei
            text = ziel.read_text(encoding="utf-8")
            if text.count(alt) != 1:
                print("  ???  %-60s Anker %dx gefunden" % (name, text.count(alt)))
                shutil.rmtree(w, ignore_errors=True)
                continue
            ziel.write_text(text.replace(alt, neu), encoding="utf-8")
            fails, rc = lauf(w)
            if fails > 0:
                beissen += 1
                print("  BISS %-60s %d FAIL" % (name, fails))
            elif fails < 0:
                print("  ABBR %-60s Waechter ohne Bilanz (rc=%s) – zaehlt NICHT als Biss" % (name, rc))
            else:
                print("  ZAHN %-60s 0 FAIL – beisst NICHT" % name)
            shutil.rmtree(w, ignore_errors=True)
    nachher = {d: md5(ROOT / d) for d in KOPIEREN_DATEIEN}
    if nachher != vorher:
        print("\nABBRUCH: Arbeitsbaum hat sich waehrend des Laufs geaendert: %s"
              % [d for d in KOPIEREN_DATEIEN if nachher[d] != vorher[d]])
        return 2
    print("\n%d/%d Proben beissen (nur Kopien sabotiert, Arbeitsbaum unberuehrt)"
          % (beissen, len(PROBEN)))
    return 0 if beissen == len(PROBEN) else 1


if __name__ == "__main__":
    sys.exit(main())
