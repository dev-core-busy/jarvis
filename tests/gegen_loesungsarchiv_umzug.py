#!/usr/bin/env python3
"""Gegenproben zu tests/test_loesungsarchiv_umzug.py (deploy/loesungsarchiv_umziehen.py).

Jede Probe nimmt GENAU EINE Zusage des Umzugswerkzeugs weg und misst, ob der
Waechter mit Exit 1 UND mindestens einem FAIL antwortet. Exit 2 oder ein Absturz
ohne Bilanz zaehlen NICHT als Biss (Register).

Sabotiert wird eine KOPIE: Werkzeug, ``backend/loesungsarchiv.py`` und Waechter
liegen in einem Wegwerf-Verzeichnis, der echte Arbeitsbaum wird nie beschrieben –
nach einem kill -9 bleibt dort nichts zurueck. Ohne gruenen Basislauf auf der
Kopie ist keine Probe deutbar (Exit 2).
"""
from __future__ import annotations

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WZ = "deploy/loesungsarchiv_umziehen.py"
DATEIEN = ["backend/__init__.py", "backend/loesungsarchiv.py", WZ, "tests/test_loesungsarchiv_umzug.py"]

# (Name, alt, neu) – Ersetzungen in der KOPIE des Werkzeugs
PROBEN = [
    ("Trockenlauf schreibt",
     "        if not anwenden:\n            return bericht\n", ""),
    ("Zaehler je Teil nicht neu gezaehlt",
     "            if not ganz:\n                neu[\"zaehler\"] = len(tt)\n", ""),
    ("Zaehler des Rests in der Quelle nicht neu gezaehlt",
     "            alt[\"zaehler\"] = len(rest)\n", ""),
    ("veroeffentlichte Datei bei allen Teilen",
     "            if ziel != traeger:\n                neu[\"rag_datei\"] = \"\"\n", ""),
    ("vollstaendig aufgeteilter Eintrag ohne Traeger der Datei",
     "        traeger = None if rest else max(teile, key=lambda k: len(teile[k]))\n",
     "        traeger = None\n"),
    ("Ziel mit Bestand wird ueberschrieben",
     "                if s[\"verarbeitet\"] or s[\"eintraege\"] or (entw.is_dir() and any(entw.iterdir())):\n",
     "                if False:\n"),
    ("Bereich ausserhalb der Quelle angenommen",
     "        if fehlt:\n            raise UmzugFehler(f\"Bereich", "        if False:\n            raise UmzugFehler(f\"Bereich"),
    ("Ziel mit fremdem Bereich angenommen",
     "            if fremd:\n", "            if False:\n"),
    ("belegte Sperre (Lauf aktiv) ignoriert",
     "            if fd is None:\n                raise la.LaufAktiv(", "            if False:\n                raise la.LaufAktiv("),
    ("Sperren werden nicht freigegeben",
     "        for _, fd in sperren:\n            la._sperre_frei(fd)\n", "        pass\n"),
    ("keine Sicherung vorher",
     "                    s = _sichern(la._ort(), name, stempel)\n", "                    s = \"\"\n"),
    ("Vektoren nicht kopiert",
     "                    _kopieren(q_ort / la.VEKTOR_DATEI, la._ort() / la.VEKTOR_DATEI)\n",
     "                    pass\n"),
    ("Entwuerfe ganz umgezogener Eintraege bleiben in der Quelle",
     "                    la._entwurf_pfad(eid).unlink()\n", "                    pass\n"),
    ("Entwuerfe im Ziel fehlen",
     "                for eid, e in plan[\"ziele\"][z][\"eintraege\"].items():\n                    la._entwurf_schreiben(eid, e)\n",
     "                pass\n"),
    ("Quelle behaelt die umgezogenen Bereiche",
     "            q_st[\"bereiche\"] = [b for b in q_st.get(\"bereiche\") or [] if b not in zuordnung]\n", ""),
    ("Start und Schwelle nicht uebernommen",
     "                for feld in (\"start\", \"schwelle\"):\n", "                for feld in ():\n"),
    ("Einschalten auch ohne Wissensgruppe",
     "                if st.get(\"bereiche\") and st.get(\"start\") and st.get(\"gruppen\"):\n",
     "                if True:\n"),
    ("Erhaltung: verlorene verarbeitete Tickets unbemerkt",
     "        fehler.append(\"verarbeitete Tickets nicht erhalten\")\n", "        pass\n"),
    ("Erhaltung: Ticketverweise unbemerkt",
     "        fehler.append(\"Ticketverweise nicht erhalten\")\n", "        pass\n"),
    ("Erhaltung zaehlt ueber die Werte statt die Schluessel",
     "Counter(list(vorher.get(\"verarbeitet\", {})))", "Counter(vorher.get(\"verarbeitet\", {}))"),
    ("verarbeitet zieht nicht nach Bereich um",
     "        (ziele[ziel] if ziel else quelle)[\"verarbeitet\"][key] = copy.deepcopy(v)\n",
     "        quelle[\"verarbeitet\"][key] = copy.deepcopy(v)\n"),
]


def bilanz(text: str):
    m = re.search(r"Ergebnis: (\d+)/(\d+)", text)
    return (int(m.group(1)), int(m.group(2))) if m else None


def lauf(kopie: Path) -> tuple[int, str]:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, str(kopie / "tests" / "test_loesungsarchiv_umzug.py")],
                       cwd=kopie, env=env, capture_output=True, text=True, timeout=300)
    return r.returncode, r.stdout + r.stderr


def kopie_anlegen(ziel: Path) -> None:
    for d in DATEIEN:
        (ziel / d).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / d, ziel / d)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="gegen-larch-umzug-") as tmp:
        kopie = Path(tmp)
        kopie_anlegen(kopie)
        rc, aus = lauf(kopie)
        b = bilanz(aus)
        if rc != 0 or not b or b[0] != b[1]:
            print(f"Basislauf auf der Kopie nicht gruen (Exit {rc}, {b}) – keine Probe deutbar.")
            print(aus[-1500:])
            return 2
        print(f"Basislauf gruen: {b[0]} Pruefungen\n")
        original = (kopie / WZ).read_text(encoding="utf-8")
        stumm = []
        for name, alt, neu in PROBEN:
            if original.count(alt) != 1:
                print(f"  ✗ Anker nicht eindeutig ({original.count(alt)}x): {name}")
                return 2
            (kopie / WZ).write_text(original.replace(alt, neu), encoding="utf-8")
            rc, aus = lauf(kopie)
            b = bilanz(aus)
            fail = (b[1] - b[0]) if b else -1
            biss = rc == 1 and fail > 0
            print(f"  {'✓' if biss else '✗'} {name}: Exit {rc}, {fail} FAIL")
            if not biss:
                stumm.append(name)
        (kopie / WZ).write_text(original, encoding="utf-8")
    print(f"\nGegenprobe: {len(PROBEN) - len(stumm)}/{len(PROBEN)} beissen"
          + (f" – stumm: {stumm}" if stumm else ""))
    return 0 if not stumm else 1


if __name__ == "__main__":
    sys.exit(main())
