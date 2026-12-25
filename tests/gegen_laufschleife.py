#!/usr/bin/env python3
"""Gegenprobe zu test_laufschleife (Vorfall ECHT 2026-12-25).

Arbeitet NUR auf Kopien in einem Wegwerf-Ordner, nie im Arbeitsbaum. Je Probe wird
eine Zusage zurueckgedreht; verlangt sind FAILs MIT Bilanzzeile.
Exit 0 = alle beissen, 1 = mindestens eine zahnlos, 2 = Basis nicht gruen.
Im venv ausfuehren (der Waechter faehrt echte run_task-Laeufe).
"""
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os, re, shutil, subprocess, sys, tempfile  # noqa: E401,E402
from concurrent.futures import ThreadPoolExecutor  # noqa: E402
from pathlib import Path  # noqa: E402

W = Path(__file__).resolve().parent.parent
LS, AG, EM = "backend/laufschleife.py", "backend/agent.py", "skills/email/main.py"
CHAT = "chat_history),\n                                _laufkennung"
HL = "tool_name, _quell_vorspann + result_str, _laufkennung"
WR = "backend/werkzeug_rahmen.py"
PROBEN = [
    ("Abbruch erst beim vierten Mal", LS, "GRENZE = 3", "GRENZE = 4"),
    ("Zaehlung wird nie zurueckgesetzt", LS, "if sig == self._letzter else 1", "if True else 1"),
    ("Reihenfolge der Angaben zaehlt", LS, "sort_keys=True", "sort_keys=False"),
    ("Hinweis auch bei neuem Ergebnis", LS, "gleich = self._ergebnisse.get(sig) == neu",
     "gleich = sig in self._ergebnisse"),
    ("nie ein Hinweis", LS, 'return gleich', 'return False'),
    ("Ergebnis im Klartext gemerkt", LS, "neu = signatur(name, args), _abdruck(ergebnis)",
     "neu = signatur(name, args), str(ergebnis)"),
    ("Hinweis traegt den rohen Namen", WR, "_WIEDERHOLT.format(name=name)",
     "_WIEDERHOLT.format(name=werkzeug)"),
    ("Hinweis steht immer da", WR, "if wiederholt else \"\"", "if True else \"\""),
    ("Kuerzung hinten statt vorn", LS, "a[-AUFTRAG_MAX:]", "a[:AUFTRAG_MAX]"),
    ("Auftrag fehlt im Abschluss", LS, "% (a, _ausgefuehrt(statistik)))",
     '% ("-", _ausgefuehrt(statistik)))'),
    ("ausgefuehrte Werkzeuge fehlen", LS, "% (a, _ausgefuehrt(statistik)))", '% (a, "-"))'),
    ("Schleifengrund steht immer da", LS, "    if schleife:\n", "    if True:\n"),
    ("Chat: kein Abbruch", AG, "                    _loop_break = True\n                    break\n",
     "                    _loop_break = True\n"),
    ("Chat: Hinweis fehlt", AG, CHAT + ", _wdh)", CHAT + ")"),
    ("Chat: Abschluss ohne Schleifengrund", AG, "schleife=_loop_break", "schleife=False"),
    ("Chat: keine feste Auskunft", AG, "_fest = _loop_break and not",
     "_fest = False and not"),
    ("abgebrochene Antwort gilt als Auskunft", LS, "return HINWEIS_UNVOLLSTAENDIG[:60] not in text",
     "return True"),
    ("Chat: kein Vermerk", AG, "elif _loop_break and not _fest:", "elif False:"),
    ("Chat: Vermerk auch bei fester Auskunft", AG, "elif _loop_break and not _fest:", "elif _loop_break:"),
    ("Vermerk zerstoert maschinenlesbare Antwort", LS, 'if re.match(r"\\s*[\\[{<]", text) or', "if False and"),
    ("headless: kein Vermerk", AG, "if _hl_vermerk and collected_texts:", "if False:"),
    ("headless: Vermerk auch ohne Schleife", AG, "        _hl_vermerk = False\n        #", "        _hl_vermerk = True\n        #"),
    ("headless: keine feste Auskunft", AG, "if _hl_schleife and not _laufschleife.ist_auskunft(",
     "if False and not _laufschleife.ist_auskunft("),
    ("headless: kein Abbruch", AG, "                    _hl_schleife = True\n                    break\n",
     "                    _hl_schleife = True\n"),
    ("headless: Hinweis fehlt", AG, HL + ", _wdh)", HL + ")"),
    ("headless: kein Abschluss nach dem Abbruch", AG,
     "(steps >= self._max_steps() or _hl_schleife)", "(steps >= self._max_steps())"),
    ("headless: Abschluss ohne Schleifengrund", AG, "schleife=_hl_schleife", "schleife=False"),
    ("E-Mail: vertippte Adresse gilt wieder als Name", EM, "ist das KEIN Name: nicht ", "suche sie: "),
    ("E-Mail: Ausweichen erlaubt", EM, "auf keine andere ", "auf eine andere "),
    ("E-Mail: Maske kennt den Fall nicht", EM, " oder die genannte Adresse unvollstaendig?", "?"),
]


def lauf(nr_probe):
    """Kopie anlegen, ggf. sabotieren, Waechter fahren -> (rc, fails, anker)."""
    nr, probe = nr_probe
    with tempfile.TemporaryDirectory(prefix="gegen_laufschleife_") as t:
        k = Path(t) / "baum"
        k.mkdir()
        for d in ("backend", "skills", "tests", "vorgaben"):
            if (W / d).is_dir():
                shutil.copytree(W / d, k / d, symlinks=True,
                                ignore=shutil.ignore_patterns("__pycache__", "fixtures", "node_modules"))
        for v in ("data", "frontend"):
            (k / v).mkdir()
        shutil.copytree(W / "frontend/js", k / "frontend/js")
        if probe:
            _, datei, a, n = probe
            txt = (k / datei).read_text(encoding="utf-8")
            if txt.count(a) != 1:
                return None, None, txt.count(a)
            (k / datei).write_text(txt.replace(a, n, 1), encoding="utf-8")
        r = subprocess.run([sys.executable, "tests/test_laufschleife.py"], cwd=k, text=True,
                           capture_output=True, timeout=600,
                           env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        m = re.search(r"(\d+) ok, (\d+) Fehler", r.stdout)
        if not probe and r.returncode:
            print(r.stdout[-1500:], r.stderr[-1500:])
        return r.returncode, (int(m.group(2)) if m else None), 1


rc, f, _ = lauf((0, None))
if rc != 0 or f != 0:
    print(f"ABBRUCH: Basis nicht gruen (rc={rc}, fail={f})")
    sys.exit(2)
print("Basis gruen.")
gut = 0
with ThreadPoolExecutor(8) as pool:
    for (name, *_), (rc, f, anker) in zip(PROBEN, pool.map(lauf, enumerate(PROBEN, 1))):
        if anker != 1:
            print(f"  VERFEHLT {name}: Anker {anker}x")
            continue
        biss = rc == 1 and (f or 0) > 0
        gut += biss
        print(f"  {'OK     ' if biss else 'ZAHNLOS'} {name}: rc={rc} FAIL={f}", flush=True)
print(f"{gut} von {len(PROBEN)} beissen.")
sys.exit(0 if gut == len(PROBEN) else 1)
