#!/usr/bin/env python3
"""Gegenproben zu tests/test_konsole_sperre.py (Konsole nach dem Hochfahren sperren).

Jede Probe nimmt GENAU EINE Zusage weg und misst, ob der Waechter mit Exit 1
UND einer FAIL-Zeile antwortet. Exit 2 oder ein Absturz zaehlen NICHT als Biss.

Sabotiert wird eine KOPIE (Wegwerf-Verzeichnis, Waechter liest sie ueber
KONSOLE_SPERRE_WURZEL) – der echte Arbeitsbaum wird nie beschrieben. Ohne
gruenen Basislauf auf der Kopie ist keine Probe deutbar (Exit 2).
"""
from __future__ import annotations

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WAECHTER = ROOT / "tests" / "test_konsole_sperre.py"
DATEIEN = ["backend/desktop_control.py", "start_jarvis_root.sh",
           "backend/tools/desktop.py", "backend/tools/screenshot.py",
           "backend/main.py", "backend/broker/ops.py", "frontend/js/portal_seite.js"]

# (Name, Datei, alt, neu)
PROBEN = [
    ("Erfolg ohne Bestaetigung (Abfrage ignoriert)", "backend/desktop_control.py",
     '                        if "is active" in q.stdout:\n',
     '                        if True:\n'),
    ("Rueckgabewert des Sperrbefehls ignoriert", "backend/desktop_control.py",
     "                    if r.returncode == 0:\n",
     "                    if True:\n"),
    ("gesperrt als root statt als Sitzungsbenutzer", "backend/desktop_control.py",
     '                als = [_bin("runuser"), "-u", user, "--"]\n',
     '                als = []\n'),
    ("Greeter-Sitzung wird gesperrt", "backend/desktop_control.py",
     '        if "greeter" in parts[4:]:\n            continue\n',
     ''),
    ("Merker auch bei Misserfolg", "backend/desktop_control.py",
     "        if lock_desktop_screen():\n            Path(KONSOLE_GESPERRT_MERKER)",
     "        lock_desktop_screen()\n        if True:\n            Path(KONSOLE_GESPERRT_MERKER)"),
    ("Startskript fragt den Merker nicht", "start_jarvis_root.sh",
     ' && [ ! -e /run/jarvis-konsole-gesperrt ] \\\n',
     ' \\\n'),
    ("Startskript ignoriert den Abschalter", "start_jarvis_root.sh",
     'if [ "${JARVIS_KONSOLE_SPERREN:-1}" != "0" ] && ',
     'if '),
    ("Startskript wartet im Vordergrund", "start_jarvis_root.sh",
     "konsole-sperren) &\n",
     "konsole-sperren)\n"),
    ("Desktop-Werkzeug entsperrt nicht", "backend/tools/desktop.py",
     "        await desktop_bereit()\n        try:\n",
     "        try:\n"),
    ("Screenshot entsperrt nicht", "backend/tools/screenshot.py",
     "        from backend.tools.desktop import desktop_bereit\n        await desktop_bereit()\n        self.SCREENSHOT_DIR",
     "        self.SCREENSHOT_DIR"),
    ("Screenshot entsperrt nur in einem Zweig", "backend/tools/screenshot.py",
     "        await desktop_bereit()\n        self.SCREENSHOT_DIR", "        if region:\n            await desktop_bereit()\n        self.SCREENSHOT_DIR"),
    ("Screenshot legt den Ordner vor dem Entsperren an", "backend/tools/screenshot.py",
     "        # Pruefen VOR jeder Wirkung (Entsperren, Ordner anlegen).\n",
     "        self.SCREENSHOT_DIR.mkdir(exist_ok=True)\n"),
    ("Takt fehlt (jeder Klick ein Broker-Aufruf)", "backend/tools/desktop.py",
     "    if jetzt - _zuletzt_entsperrt < _ENTSPERR_TAKT_S:\n        return\n",
     ""),
    ("falsches Ziel beim Entsperren", "backend/tools/desktop.py",
     '{"target_user": "jarvis"}', '{"target_user": "root"}'),
    # ── E: nach dem Desktop-Zugriff wieder sperren ──
    ("× blendet nur aus (der gemeldete Fehler)", "frontend/js/portal_seite.js",
     "        if (_vnc) { try { _vnc.disconnect(); } catch (e) {} _vnc = null; }\n", ""),
    ("× trennt, behaelt aber den alten Viewer", "frontend/js/portal_seite.js",
     "_vnc.disconnect(); } catch (e) {} _vnc = null; }", "_vnc.disconnect(); } catch (e) {} }"),
    ("Abzaehlen ohne finally (Abbruch laesst Zaehler stehen)", "backend/main.py",
     "    finally:\n        _vnc_getrennt()\n", "    except Exception:\n        _vnc_getrennt()\n"),
    ("keine Frist (Neuladen sperrt sofort)", "backend/main.py",
     "    await asyncio.sleep(_VNC_SPERRE_NACH_S)\n    if _vnc_offen == 0:\n",
     "    await asyncio.sleep(_VNC_SPERRE_NACH_S)\n    if True:\n"),
    ("Zaehler kann negativ werden", "backend/main.py",
     "    _vnc_offen = max(0, _vnc_offen - 1)\n", "    _vnc_offen = _vnc_offen - 1\n"),
    ("Agent-Takt nach Sperre nicht zurueckgesetzt", "backend/main.py",
     "        _desktop_werkzeug._zuletzt_entsperrt = -1e9\n", "        pass\n"),
    ("Broker-Op meldet Erfolg ohne Bestaetigung", "backend/broker/ops.py",
     '    return {"ok": ok, "rc": 0 if ok else 1, "stdout": "Bildschirm gesperrt"',
     '    return {"ok": True, "rc": 0 if ok else 1, "stdout": "Bildschirm gesperrt"'),
    ("Broker-Op nicht registriert", "backend/broker/ops.py",
     '    "lock_screen": (\n        _op_lock_screen,', '    "lock_screen_x": (\n        _op_lock_screen,'),
    ("Entsperr-Bremse ueberdauert die Sperre", "backend/desktop_control.py",
     "                            _zuletzt_entsperrt = -1e9\n", ""),
]

fehlt = {p[1] for p in PROBEN} - set(DATEIEN)
if fehlt:
    print(f"ABBRUCH: Proben auf Dateien ausserhalb der Kopie: {sorted(fehlt)}")
    sys.exit(2)


def lauf(wurzel: Path):
    env = {**os.environ, "KONSOLE_SPERRE_WURZEL": str(wurzel), "PYTHONDONTWRITEBYTECODE": "1"}
    r = subprocess.run([sys.executable, str(WAECHTER)], env=env, capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout + r.stderr


with tempfile.TemporaryDirectory(prefix="gegen_konsole_") as td:
    kopie = Path(td)

    def frisch():
        for d in DATEIEN:
            ziel = kopie / d
            ziel.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / d, ziel)

    # Der Waechter liest acorn ueber tests/lib des ECHTEN Baums (nur lesend).

    frisch()
    rc, aus = lauf(kopie)
    if rc != 0 or "Bilanz:" not in aus:
        print(aus[-2000:])
        print(f"ABBRUCH: Basislauf auf der Kopie nicht gruen (rc={rc})")
        sys.exit(2)
    print("Basislauf gruen.")

    biss = 0
    for name, datei, alt, neu in PROBEN:
        frisch()
        p = kopie / datei
        text = p.read_text(encoding="utf-8")
        if text.count(alt) != 1:
            print(f"  ANKER  {name}: {text.count(alt)}x gefunden")
            continue
        p.write_text(text.replace(alt, neu), encoding="utf-8")
        rc, aus = lauf(kopie)
        fails = aus.count("  FAIL ")
        if rc == 1 and fails:
            biss += 1
            print(f"  BEISST {name}  ({fails} FAIL)")
        else:
            print(f"  STUMM  {name}  (rc={rc}, {fails} FAIL)")

print(f"\nGegenprobe: {biss}/{len(PROBEN)} beissen")
sys.exit(0 if biss == len(PROBEN) else 1)
