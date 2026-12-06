#!/usr/bin/env python3
"""Gegenproben zu tests/test_tts_stimmen_ui.js ("Stimmen verwalten" in den Einstellungen).

Jede Probe nimmt GENAU EINE Zusage aus frontend/js/tts_stimmen.js weg und misst, ob
der Waechter mit Exit 1 UND einer FAIL-Zeile antwortet. Exit 2 oder ein Absturz
zaehlen NICHT als Biss.

Sabotiert wird eine KOPIE des Moduls in einem Wegwerf-Verzeichnis; der Waechter
bekommt sie ueber JARVIS_TTSST_PRUEFLING. Der Arbeitsbaum wird nie beschrieben.
Ohne gruenen Basislauf auf der Kopie ist keine Probe deutbar (Exit 2).

Lauf:  python3 tests/gegen_tts_stimmen_ui.py      Exit 0 = alle beissen
"""
from __future__ import annotations

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WAECHTER = ROOT / "tests" / "test_tts_stimmen_ui.js"
MODUL = ROOT / "frontend" / "js" / "tts_stimmen.js"

# (Name, alt, neu) – Ersetzungen in der KOPIE
PROBEN = [
    ("installiert ohne Muelleimer (× statt Loeschen-Symbol)",
     "var muell = (window.JarvisIcons && window.JarvisIcons.trash) ? window.JarvisIcons.trash() : '';",
     "var muell = '×';"),
    ("laedt ohne drehenden Kreis",
     "return '<span class=\"jv-pkg-spin\"></span>' +\n                    esc(T('ttsst.z_laedt'",
     "return '' +\n                    esc(T('ttsst.z_laedt'"),
    ("Prozent falsch gerechnet",
     "Math.min(100, Math.floor(100 * (s.geladen || 0) / s.gesamt))",
     "0"),
    ("Fehlergrund wird nicht gezeigt",
     "'</small><br><small class=\"jv-pkg-n\">' + esc(s.fehler || '') + '</small>';",
     "'</small>';"),
    ("Wecker auch bei zugeklappter Zeile",
     "if (laeuft && this.offen()) {",
     "if (laeuft) {"),
    ("Wecker auch ohne ladende Stimme",
     "if (laeuft && this.offen()) {",
     "if (this.offen()) {"),
    ("Loeschen ohne Rueckfrage",
     "if (!window.confirm(frage)) return Promise.resolve();",
     ""),
    ("Laden an die falsche Adresse",
     "fetch('/api/settings/tts/stimmen/' + encodeURIComponent(kennung) + '/laden',",
     "fetch('/api/settings/tts/stimmen/laden',"),
    ("nach dem Laden nicht neu gefragt",
     "{ method: 'POST', headers: authHeaders() })\n                .then(function () { return self.laden(); })",
     "{ method: 'POST', headers: authHeaders() })\n                .then(function () {})"),
    ("Aufklappen fragt nicht",
     "if (knopf) knopf.addEventListener('click', function () { if (self.offen()) self.laden(); });",
     ""),
    ("Abfragefehler wird verschwiegen",
     "            if (this._fehler) {\n",
     "            if (false) {\n"),
    ("Vorgabe der Sprache nicht markiert",
     "var vorgabe = s.vorgabe ? ",
     "var vorgabe = false ? "),
]


def lauf(pruefling: Path) -> tuple[int, str]:
    env = dict(os.environ, JARVIS_TTSST_PRUEFLING=str(pruefling))
    r = subprocess.run(["node", str(WAECHTER)], capture_output=True, text=True, timeout=300, env=env)
    return r.returncode, r.stdout + r.stderr


def main() -> int:
    original = MODUL.read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="gegen-tts-stimmen-") as tmp:
        kopie = Path(tmp) / "tts_stimmen.js"
        kopie.write_text(original, encoding="utf-8")
        rc, aus = lauf(kopie)
        if rc != 0:
            print(aus[-2000:])
            print(f"ABBRUCH (konnte nicht laufen): Basislauf auf der Kopie nicht gruen (Exit {rc})")
            return 2
        print("Basislauf gruen\n")
        bissen = stumm = 0
        for name, alt, neu in PROBEN:
            if original.count(alt) != 1:
                print(f"ABBRUCH (konnte nicht laufen): Anker fuer „{name}“ {original.count(alt)}x gefunden")
                return 2
            kopie.write_text(original.replace(alt, neu), encoding="utf-8")
            rc, aus = lauf(kopie)
            fails = [z.strip() for z in aus.splitlines() if z.strip().startswith("FAIL")]
            if rc == 1 and fails:
                bissen += 1
                print(f"  BEISST  {name}  ({len(fails)} FAIL, z. B. {fails[0][:90]})")
            else:
                stumm += 1
                letzte = aus.strip().splitlines()[-1][:160] if aus.strip() else ""
                print(f"  STUMM   {name}  (Exit {rc}, {len(fails)} FAIL)  {letzte}")
        print(f"\n{bissen}/{len(PROBEN)} Proben beissen")
        return 0 if stumm == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
