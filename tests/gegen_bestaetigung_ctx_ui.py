#!/usr/bin/env python3
"""Gegenprobe zu tests/test_bestaetigung_ctx_ui.js: beisst der Waechter?

Jede Probe legt eine sabotierte KOPIE vor (CHAT_JS/BEST_JS); der Arbeitsbaum
bleibt unberuehrt. Exit 0 = alle beissen, 1 = eine nicht, 2 = konnte nicht laufen.
"""
# Schreibschutz (2026-11-18): Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATEI = {"CHAT_JS": ROOT / "frontend/js/chat.js", "BEST_JS": ROOT / "frontend/js/bestaetigung.js"}
C, B = "CHAT_JS", "BEST_JS"
PROBEN = [
    ("Karte ohne eigenes Menue", C,
     "window.JarvisChatLib?.setupBubbleContextMenu?.(karte, ev => _karteCtxItems(karte, ev));", ""),
    ("eigenes Menue auch im Eingabefeld", C,
     "if (ziel && ziel.closest && ziel.closest('input, textarea')) return [];", ""),
    ("ohne Eintraege fuer den Verlauf", C,
     "return items.concat(_hintergrundCtxItems());", "return items;"),
    ("Einzelloeschen zaehlt die Karte mit", C, "'.msg-row.bot' + OHNE_KARTEN;", "'.msg-row.bot';"),
    ("Mehrfachloeschen zaehlt die Karte mit", C, "'.msg-row.bot' + OHNE_KARTEN)", "'.msg-row.bot')"),
    ("Karte ist auswaehlbar", C, "rowSelector: '.msg-row' + OHNE_KARTEN,", "rowSelector: '.msg-row',"),
    ("Eingabefeld ohne aktuellen Wert", B, "(feld ? feld.value : fest", "(fest"),
    ("Knoepfe im kopierten Text", B, ".jv-best-args dt, .jv-best-status'",
     ".jv-best-args dt, .jv-best-knoepfe, .jv-best-status'"),
]


def lauf(umgebung=None):
    r = subprocess.run(["node", str(ROOT / "tests/test_bestaetigung_ctx_ui.js")], capture_output=True,
                       text=True, timeout=60, env={**os.environ, **(umgebung or {})})
    m = re.search(r"Ergebnis: \d+ OK, (\d+) FAIL", r.stdout)
    return r.returncode, int(m.group(1)) if m else -1


def main() -> int:
    if lauf() != (0, 0):
        print("ABBRUCH: Basislauf nicht gruen")
        return 2
    with tempfile.TemporaryDirectory(prefix="gegen_best_ctx_") as tmp:
        def probe(x):
            nr, (name, var, alt, neu) = x
            text = DATEI[var].read_text(encoding="utf-8")
            if text.count(alt) != 1:
                return False, f"  ???  {name} – Anker {text.count(alt)}x"
            kopie = Path(tmp) / f"{nr}.js"
            kopie.write_text(text.replace(alt, neu), encoding="utf-8")
            rc, fails = lauf({var: str(kopie)})
            return rc == 1 and fails > 0, f"  {'BISS' if rc == 1 and fails > 0 else 'ZAHN'} {name} (Exit {rc}, {fails} FAIL)"
        with ThreadPoolExecutor(4) as pool:
            erg = list(pool.map(probe, enumerate(PROBEN)))
    for _, zeile in erg:
        print(zeile)
    beissen = sum(b for b, _ in erg)
    print(f"\n{beissen}/{len(PROBEN)} Proben beissen")
    return 0 if beissen == len(PROBEN) else 1


if __name__ == "__main__":
    sys.exit(main())
