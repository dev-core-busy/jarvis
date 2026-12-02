#!/usr/bin/env python3
"""Gegenprobe zu tests/test_werkzeugbilder.py: beisst der Waechter?

Jede Probe dreht EINEN Teil des Bildwegs zurueck (Python-Ersetzung ganzer
Zeilen), laesst den Waechter laufen und erwartet mindestens einen FAIL. Vorher
gruener Basislauf, danach Byte-Gleichheit aller Dateien per md5. Laeuft ohne
Bytecode (PYTHONDONTWRITEBYTECODE=1) und mit dem venv-Python, weil der
Waechter backend.llm importiert.

Exit 0 = alle Proben beissen, 1 = mindestens eine nicht, 2 = konnte nicht laufen.

    venv/bin/python tests/gegen_werkzeugbilder.py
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
WAECHTER = ROOT / "tests" / "test_werkzeugbilder.py"
LL = "backend/llm.py"
PY = str(ROOT / "venv" / "bin" / "python") if (ROOT / "venv" / "bin" / "python").exists() \
    else sys.executable

PROBEN = [
    ("Bild faellt wieder still weg", LL,
     "                if image_blocks:\n                    messages.append({\"_werkzeugbilder\": image_blocks})\n", ""),
    ("Bild vor den Werkzeugantworten", LL,
     "                    messages.append({\"_werkzeugbilder\": image_blocks})\n",
     "                    messages.insert(-1, {\"_werkzeugbilder\": image_blocks})\n"),
    ("keine Grenze", LL, "    rest = WERKZEUGBILDER_MAX if senden else 0\n", "    rest = 999 if senden else 0\n"),
    ("die aeltesten statt der neuesten", LL,
     "    for i in range(len(messages) - 1, -1, -1):\n", "    for i in range(len(messages)):\n"),
    ("in einem Zug die ersten statt der letzten", LL,
     "bilder[-rest:] if rest > 0 else []", "bilder[:rest] if rest > 0 else []"),
    ("Bild nicht als Fremdtext ausgewiesen", LL,
     "                {\"type\": \"text\", \"text\": WERKZEUGBILD_SCHLUSS}]}\n", "                ]}\n"),
    ("Hinweis vor statt hinter dem Bild", LL,
     "                {\"type\": \"text\", \"text\": WERKZEUGBILD_KOPF}, *nimm,\n"
     "                {\"type\": \"text\", \"text\": WERKZEUGBILD_SCHLUSS}]}\n",
     "                {\"type\": \"text\", \"text\": WERKZEUGBILD_KOPF},\n"
     "                {\"type\": \"text\", \"text\": WERKZEUGBILD_SCHLUSS}, *nimm]}\n"),
    ("kein zweiter Anlauf ohne Bild", LL,
     "            if _mit_werkzeugbild and resp.status_code in", "            if False and resp.status_code in"),
    ("zweiter Anlauf nur bei 400 (llama.cpp: 500)", LL, "(400, 404, 413, 415, 422, 500, 501)", "(400,)"),
    ("zweiter Anlauf bei jedem Status", LL,
     "resp.status_code in (400, 404, 413, 415, 422, 500, 501)", "resp.status_code"),
    ("zweiter Anlauf auch ohne Werkzeugbild", LL,
     "            if _mit_werkzeugbild and resp.status_code in",
     "            if werkzeugbilder and resp.status_code in"),
    ("ohne Bild wird verschwiegen, dass es fehlt", LL,
     "WERKZEUGBILD_AELTER if senden else WERKZEUGBILD_FEHLT", "WERKZEUGBILD_AELTER"),
    ("Prompt-Werkzeugmodus ohne Hinweis", LL,
     "                tool_result_msgs.append({\"role\": \"user\", \"content\": WERKZEUGBILD_FEHLT})\n",
     "                pass\n"),
]

DATEIEN = [LL, "tests/test_werkzeugbilder.py"]


def md5(pfad: str) -> str:
    return hashlib.md5((ROOT / pfad).read_bytes()).hexdigest()


def lauf() -> tuple[int, int]:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([PY, str(WAECHTER)], capture_output=True, text=True,
                       timeout=600, cwd=str(ROOT), env=env)
    m = re.search(r"Ergebnis: (\d+) OK, (\d+) FAIL", r.stdout)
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
                print("  BISS %-52s %d FAIL" % (name, fails))
            elif fails < 0:
                print("  ABBR %-52s Waechter konnte nicht laufen (rc=%s)" % (name, rc))
            else:
                print("  ZAHN %-52s 0 FAIL – beisst NICHT" % name)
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
