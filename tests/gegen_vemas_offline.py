#!/usr/bin/env python3
"""Gegenprobe: beisst tests/test_vemas_offline.py?

Sabotierte KOPIEN in einem Wegwerf-Verzeichnis, uebergeben ueber
VEMAS_OFFLINE_MODUL / _AGENT / _MAIN – die echten Dateien
werden nie angefasst. Vorher ein gruener Basislauf; eine Probe "beisst" nur mit
Exit 1 UND mindestens einem FAIL (Exit 2 und Abstuerze zaehlen nicht).

Exit 0 = alle Proben beissen, 1 = mindestens eine nicht, 2 = konnte nicht laufen
"""

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HIER = Path(__file__).resolve().parent
ROOT = HIER.parent
PY = str(ROOT / "venv" / "bin" / "python") if (ROOT / "venv" / "bin" / "python").exists() else sys.executable
WAECHTER = [PY, str(HIER / "test_vemas_offline.py")]
DATEIEN = {
    "modul": (ROOT / "backend" / "vemas_offline.py", "VEMAS_OFFLINE_MODUL"),
    "agent": (ROOT / "backend" / "agent.py", "VEMAS_OFFLINE_AGENT"),
    "main": (ROOT / "backend" / "main.py", "VEMAS_OFFLINE_MAIN"),
}

# (Name, Datei, alt, neu)
PROBEN = [
    # ── Modul ──
    ("Sperre auch ausserhalb der Kachel (Chat betroffen)", "modul",
     "    if aktiv() and name in NETZ_ZUSATZ:\n", "    if name in NETZ_ZUSATZ:\n"),
    ("Kachel sperrt nichts", "modul",
     "    if aktiv() and name in NETZ_ZUSATZ:\n", "    if False:\n"),
    ("Copilot nicht gesperrt", "modul", '    "copilot_recherche",\n', ""),
    ("Messenger nicht gesperrt", "modul",
     '    "whatsapp_send", "telegram_send",\n', '    "telegram_send",\n'),
    ("Desktop nicht gesperrt", "modul",
     '    "desktop_control", "vision_control",', '    "vision_control",'),
    ("Klammer wird nicht gesetzt", "modul", "    tok = _cv.set(True)\n", "    tok = _cv.set(False)\n"),
    ("Absage ohne Werkzeugnamen", "modul",
     "das Werkzeug '{name}' greift nach aussen.", "ein Werkzeug greift nach aussen.{name:.0}"),
    # ── agent.py ──
    ("Dispatch: Absage ohne Wirkung", "agent",
     "            return _vemas_grund\n", "            pass\n"),
    ("Dispatch: Absage entfernt", "agent",
     "        if _vemas_grund := _vemas_offline.werkzeug_grund(name):\n",
     "        if _vemas_grund := '':\n"),
    ("Dispatch: Markierung ueber vemas-Aufrufe (alte Auslegung)", "agent",
     "        if _vemas_grund := _vemas_offline.werkzeug_grund(name):\n",
     "        if name.startswith('vemas_') and _vemas_offline.markieren():\n            pass\n"
     "        if _vemas_grund := _vemas_offline.werkzeug_grund(name):\n"),
    ("Shell-Sandbox ignoriert das Lauf-Internet", "agent",
     "                _sbx_inet = bool(getattr(self, '_current_user_internet', True))\n",
     "                _sbx_inet = True\n"),
    # ── main.py ──
    ("/api/vemas/ask: Lauf ohne Klammer", "main",
     "            with _vemas_offline.scope():\n"
     "                answer = await _wirkung_h9.ohne_dialog(user, _vemas_agent.run_task_headless(\n",
     "            if True:\n"
     "                answer = await _wirkung_h9.ohne_dialog(user, _vemas_agent.run_task_headless(\n"),
    ("/api/vemas/ask: Lauf mit Internet", "main",
     '                           "internet": False,\n                           "vemas": True},',
     '                           "internet": _user_has_internet_access(user),\n'
     '                           "vemas": True},'),
    ("/api/vemas/sales: Lauf ohne Klammer", "main",
     "            with _vemas_offline.scope():\n                async with _sens.anfrage(True):\n",
     "            if True:\n                async with _sens.anfrage(True):\n"),
    ("/api/vemas/sales: Lauf mit Internet", "main",
     '                               "internet": False,\n                               "vemas": True},',
     '                               "internet": True,\n                               "vemas": True},'),
    ("Klammer auch um die Eingabepruefung (ausserhalb der Kachel-Laeufe benutzt)", "main",
     "    async with _sens.anfrage(True):\n        gesperrt = ",
     "    async with _sens.anfrage(True), _vemas_offline.scope():\n        gesperrt = "),
]


def lauf(umgebung: dict) -> tuple:
    """Waechterlauf; Rueckgabe (Exit, FAIL, Ausgabe). Fehlende Bilanz = FAIL None."""
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **umgebung)
    r = subprocess.run(WAECHTER, cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=600)
    m = re.search(r"(\d+) OK, (\d+) FAIL", r.stdout)
    return r.returncode, (int(m.group(2)) if m else None), r.stdout + r.stderr


def main() -> int:
    nicht_gedeckt = {p[1] for p in PROBEN} - set(DATEIEN)
    if nicht_gedeckt:
        print(f"ABBRUCH: Proben auf unbekannte Dateien: {nicht_gedeckt}")
        return 2
    code, fails, aus = lauf({})
    if code != 0 or fails != 0:
        print(f"ABBRUCH: Basislauf nicht gruen (Exit {code}, FAIL {fails})")
        print(aus[-2000:])
        return 2
    print("Basislauf gruen.\n")
    # Momentaufnahme: der Arbeitsbaum wird nur jetzt gelesen.
    texte = {k: q.read_text(encoding="utf-8") for k, (q, _v) in DATEIEN.items()}
    stumm = 0
    with tempfile.TemporaryDirectory(prefix="gegen_vemas_offline_") as tmp:
        for i, (name, datei, alt, neu) in enumerate(PROBEN, 1):
            quelle, var = DATEIEN[datei]
            text = texte[datei]
            n = text.count(alt)
            if n != 1:
                print(f"  ??     {i:2d} {name} – Anker {n}x gefunden (erwartet 1)")
                stumm += 1
                continue
            ziel = Path(tmp) / f"probe{i}" / quelle.name
            ziel.parent.mkdir()
            ziel.write_text(text.replace(alt, neu), encoding="utf-8")
            code, fails, aus = lauf({var: str(ziel)})
            if code == 1 and fails:
                print(f"  BEISST {i:2d} {name} ({fails} FAIL)")
            else:
                stumm += 1
                print(f"  STUMM  {i:2d} {name} (Exit {code}, FAIL {fails})")
                print("         " + "\n         ".join(aus.strip().splitlines()[-4:]))
    print(f"\nErgebnis: {len(PROBEN) - stumm}/{len(PROBEN)} Proben beissen")
    return 1 if stumm else 0


if __name__ == "__main__":
    sys.exit(main())
