#!/usr/bin/env python3
"""Gegenproben zu test_mail_markenzeile.py (Mythos 5.2 P13, 2026-12-07).

Jede Probe nimmt GENAU EINE Zusage weg und misst, ob der Waechter mit Exit 1 UND
mindestens einer FAIL-Zeile antwortet. Exit 2 oder ein Absturz zaehlen NICHT als
Biss.

Sabotiert werden KOPIEN in einem Wegwerf-Verzeichnis; der Waechter liest sie ueber
MM_RUNNER/MM_POSTFACH. Der Arbeitsbaum wird nie beschrieben. Ohne gruenen Basislauf
ist keine Probe deutbar (Exit 2).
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
WAECHTER = ["python3", str(ROOT / "tests/test_mail_markenzeile.py")]
DATEIEN = {"MM_RUNNER": "backend/mail_runner.py", "MM_POSTFACH": "backend/mail_postfach.py"}

# (Name, Umgebungsvariable der Datei, alt, neu)
PROBEN = [
    ("Markenzeile wieder ueber Zeilenumbrueche (\\s*)", "MM_RUNNER",
     '_MARKENZEILE = re.compile(r"^[^\\S\\n]*(', '_MARKENZEILE = re.compile(r"^\\s*('),
    ("Markenzeile nur nach Leerzeichen, nicht nach Tab/NBSP", "MM_RUNNER",
     '_MARKENZEILE = re.compile(r"^[^\\S\\n]*(', '_MARKENZEILE = re.compile(r"^[ ]*('),
    ("Zeilenumbrueche nicht vereinheitlicht", "MM_RUNNER",
     '    text = _LEERZEILEN.sub("\\n\\n\\n", _ZEILENBRUCH.sub("\\n", text))',
     '    text = _LEERZEILEN.sub("\\n\\n\\n", text)'),
    ("nur \\r\\n vereinheitlicht, \\r allein nicht", "MM_RUNNER",
     '_ZEILENBRUCH = re.compile(r"\\r\\n|[\\r\\v\\f\\x1c\\x1d\\x1e\\x85\\u2028\\u2029]")',
     '_ZEILENBRUCH = re.compile(r"\\r\\n")'),
    ("Leerzeilen nicht zusammengezogen", "MM_RUNNER",
     '    text = _LEERZEILEN.sub("\\n\\n\\n", _ZEILENBRUCH.sub("\\n", text))',
     '    text = _ZEILENBRUCH.sub("\\n", text)'),
    ("Leerzeilen zu stark zusammengezogen (Absatz weg)", "MM_RUNNER",
     '_LEERZEILEN = re.compile(r"\\n(?:[^\\S\\n]*\\n){3,}")',
     '_LEERZEILEN = re.compile(r"\\n(?:[^\\S\\n]*\\n){1,}")'),
    ("Stilzeile wieder mit \\s*\\]?\\s* (quadratisch)", "MM_RUNNER",
     'r"^\\[?\\s*%s(?:\\s*\\])?\\s*STIL', 'r"^\\[?\\s*%s\\s*\\]?\\s*STIL'),
    ("Betreff-Praefix wieder mit (\\[n\\])?\\s* (quadratisch)", "MM_POSTFACH",
     '\\s*(?:\\[\\d+\\]\\s*)?:\\s*)+", re.I)', '\\s*(\\[\\d+\\])?\\s*:\\s*)+", re.I)'),
    ("Entwurf: Auftragsbau auf der Schleife", "MM_POSTFACH",
     "    auftrag = await asyncio.to_thread(entwurf_auftrag, e, nonce, postfach, stil, katalog, auto)",
     "    auftrag = entwurf_auftrag(e, nonce, postfach, stil, katalog, auto)"),
    ("Auswerten: Gesamtauftrag auf der Schleife", "MM_POSTFACH",
     "    auftrag = await asyncio.to_thread(auswertung_auftrag, nachrichten, art, nonce, postfach,\n"
     "                                      auftrag_text, lang, zwischen)",
     "    auftrag = auswertung_auftrag(nachrichten, art, nonce, postfach,\n"
     "                                 auftrag_text, lang, zwischen)"),
    ("Auswerten: Zwischenstufe auf der Schleife", "MM_POSTFACH",
     "await asyncio.to_thread(_nachrichten_block, block, nonce, ab + 1)",
     "_nachrichten_block(block, nonce, ab + 1)"),
]


def bilanz(text: str):
    m = re.search(r"ERGEBNIS: (\d+) OK, (\d+) FAIL", text)
    return (int(m.group(1)), int(m.group(2))) if m else None


def lauf(env) -> tuple[int, str]:
    r = subprocess.run(WAECHTER, capture_output=True, text=True, cwd=str(ROOT), timeout=600,
                       env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **env))
    return r.returncode, r.stdout + r.stderr


def main() -> int:
    ablage = Path(tempfile.mkdtemp(prefix="gegen_mail_markenzeile_"))
    try:
        kopien = {}
        for var, rel in DATEIEN.items():
            ziel = ablage / Path(rel).name
            shutil.copyfile(ROOT / rel, ziel)
            kopien[var] = ziel
        env = {var: str(p) for var, p in kopien.items()}
        rc, aus = lauf(env)
        b = bilanz(aus)
        if rc != 0 or not b or b[1] != 0:
            print("ABBRUCH: Basislauf auf den Kopien nicht gruen (rc=%s, %s)\n%s" % (rc, b, aus[-800:]))
            return 2
        print("Basislauf gruen (%d OK).\n" % b[0])
        beissen = 0
        for name, var, alt, neu in PROBEN:
            datei = kopien[var]
            original = datei.read_text(encoding="utf-8")
            if original.count(alt) != 1:
                print("  ???  %-55s Anker %dx gefunden" % (name, original.count(alt)))
                continue
            datei.write_text(original.replace(alt, neu), encoding="utf-8")
            try:
                rc, aus = lauf(env)
            finally:
                datei.write_text(original, encoding="utf-8")
            b = bilanz(aus)
            if rc == 1 and b and b[1] > 0:
                beissen += 1
                faelle = [z.strip()[5:80] for z in aus.splitlines() if z.strip().startswith("FAIL")]
                print("  BISS %-55s %d FAIL  %s" % (name, b[1], faelle[:2]))
            elif rc == 0:
                print("  ZAHN %-55s 0 FAIL – beisst NICHT" % name)
            else:
                print("  ABBR %-55s rc=%s ohne gueltige Bilanz – kein Biss\n%s" % (name, rc, aus[-300:]))
        print("\n%d/%d Proben beissen (sabotiert wurden nur Kopien in %s)" % (beissen, len(PROBEN), ablage))
        return 0 if beissen == len(PROBEN) else 1
    finally:
        shutil.rmtree(ablage, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
