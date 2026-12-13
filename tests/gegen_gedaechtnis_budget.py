#!/usr/bin/env python3
"""Gegenprobe zu tests/test_gedaechtnis_budget.py: beisst der Waechter?

Jede Probe dreht EINE Zusage der Gedaechtnis-Auswahl zurueck, laesst den
Waechter laufen und erwartet mindestens einen FAIL. Vorher gruener Basislauf,
danach Byte-Gleichheit per md5. Ohne Bytecode (Register: eine .pyc aus
derselben Sekunde laedt sonst die Sabotage nach).

NIE in einem Sammellauf mitlaufen lassen – sie patcht Produktdateien.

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
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WAECHTER = ROOT / "tests" / "test_gedaechtnis_budget.py"
MEM = "backend/tools/memory.py"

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
]

DATEIEN = [MEM, "tests/test_gedaechtnis_budget.py"]


def md5(pfad: str) -> str:
    return hashlib.md5((ROOT / pfad).read_bytes()).hexdigest()


def lauf() -> tuple[int, int]:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    py = ROOT / "venv" / "bin" / "python"
    r = subprocess.run([str(py if py.exists() else sys.executable), str(WAECHTER)],
                       capture_output=True, text=True, timeout=300, cwd=str(ROOT), env=env)
    m = re.search(r"(\d+) OK, (\d+) FAIL", r.stdout)
    if r.returncode == 2 or not m:
        return -1, r.returncode
    return int(m.group(2)), r.returncode


def main() -> int:
    if {p[1] for p in PROBEN} - set(DATEIEN):
        print("ABBRUCH: Probe fasst eine nicht gesicherte Datei an")
        return 2
    sicherung = {d: (ROOT / d).read_bytes() for d in DATEIEN}
    vorher = {d: md5(d) for d in DATEIEN}

    fails, rc = lauf()
    if fails != 0:
        print("ABBRUCH: Basislauf nicht gruen (FAIL=%s, rc=%s)" % (fails, rc))
        return 2
    print("Basislauf gruen.\n")

    beissen = 0
    try:
        for name, datei, alt, neu in PROBEN:
            pfad = ROOT / datei
            text = pfad.read_text(encoding="utf-8")
            if text.count(alt) != 1:
                print("  ???  %s – Anker %dx gefunden" % (name, text.count(alt)))
                continue
            pfad.write_text(text.replace(alt, neu), encoding="utf-8")
            try:
                fails, rc = lauf()
            finally:
                pfad.write_bytes(sicherung[datei])
            if fails > 0:
                beissen += 1
                print("  BISS %-56s %d FAIL" % (name, fails))
            elif fails < 0:
                print("  ABBR %-56s Waechter konnte nicht laufen (rc=%s)" % (name, rc))
            else:
                print("  ZAHN %-56s 0 FAIL – beisst NICHT" % name)
    finally:
        for d, inhalt in sicherung.items():
            (ROOT / d).write_bytes(inhalt)

    nachher = {d: md5(d) for d in DATEIEN}
    if nachher != vorher:
        print("\nABBRUCH: Dateien nach der Probe nicht byte-gleich: %s"
              % [d for d in DATEIEN if nachher[d] != vorher[d]])
        return 2
    print("\n%d/%d Proben beissen (Dateien byte-gleich wiederhergestellt)"
          % (beissen, len(PROBEN)))
    return 0 if beissen == len(PROBEN) else 1


if __name__ == "__main__":
    sys.exit(main())
