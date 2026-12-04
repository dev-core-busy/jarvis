#!/usr/bin/env python3
"""Gegenprobe zu tests/test_update_selbsttest.py: beisst der Waechter?

Jede Probe sabotiert eine KOPIE des noetigen Teilbaums; der Waechter laedt sie ueber
JARVIS_SELBSTTEST_BAUM. Der Arbeitsbaum wird nie angefasst.
Exit 0 = alle Proben beissen, 1 = mindestens eine stumm, 2 = konnte nicht laufen.
"""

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

REPO = Path(__file__).resolve().parent.parent
WAECHTER = REPO / "tests" / "test_update_selbsttest.py"

UM, ST = "backend/update_manager.py", "backend/update_selbsttest.py"
# (Name, Datei, alt, neu)
PROBEN = [
    ("Selbsttest wird nicht gerufen", UM, "    maengel = _selbsttest(branch)\n", "    maengel = []\n"),
    ("Maengel halten das Update nicht auf", UM, "    if maengel:\n", "    if False:\n"),
    ("Test erst nach dem Sichern (Stash bleibt)", UM, "    maengel = _selbsttest(branch)\n",
     '    _git("stash", "push", "-m", "x")\n    maengel = _selbsttest(branch)\n'),
    ("unsignierter Stand wird gelesen", UM, 'if rc != 0 or signatur_status("FETCH_HEAD") == "fehlt":', "if rc != 0:"),
    ("Fehler im Test sperrt das Update", UM, '        print(f"[Update] Selbsttest konnte nicht laufen: {e}", flush=True)\n        return []',
     "        return [str(e)]"),
    ("Liste ungekuerzt", UM, "maengel[:update_selbsttest.MAX_MELDUNGEN]", "maengel"),
    ("Syntax nicht geprueft", ST, "fehler.append(f\"{pfad}, Zeile {getattr(e, 'lineno', None) or '?'}: {getattr(e, 'msg', None) or e}\")", "pass"),
    ("nur geparst, nicht uebersetzt", ST, '                compile(baum, pfad, "exec", dont_inherit=True)\n', ""),
    ("fehlendes Modul nicht gemeldet", ST, 'fehler.append(f"{pfad}, Zeile {zeile}: das Modul {modul} fehlt")', "pass"),
    ("fehlender Name nicht gemeldet", ST, "return gebunden[modul] is None or name in gebunden[modul]", "return True"),
    ("Importe in Funktionen uebergangen", ST, "        stapel.extend(ast.iter_child_nodes(k))\n\n\ndef _zugriffe",
     "        stapel.extend(ast.iter_child_nodes(k) if isinstance(k, ast.Module) else ())\n\n\ndef _zugriffe"),
    ("Zugriffe modul.name uebergangen", ST, "for zeile, modul, name in _zugriffe(", "for zeile, modul, name in () and _zugriffe("),
    ("except Exception gilt als freiwillig", ST, '("ImportError", "ModuleNotFoundError")', '("ImportError", "ModuleNotFoundError", "Exception")'),
    ("except ImportError zaehlt als Mangel", ST, "if isinstance(k, ast.Try) and _freiwillig(k):", "if False:"),
    ("alte Maengel sperren das Update", ST, "if _kern(m) not in bekannt]", "]"),
    ("Zeilennummer macht alten Mangel neu", ST, 'return re.sub(r", Zeile \\S+:", ":", meldung)', "return meldung"),
    ("Parameter gleichen Namens zaehlt", ST, "            anders.add(k.arg)\n", "            pass\n"),
    ("Zuweisung gleichen Namens zaehlt", ST, "            anders.add(k.id)\n", "            pass\n"),
    ("fremdes Modul gleichen Namens zaehlt", ST, "if a not in fremd}", "}"),
    ("hasattr wird nicht beachtet", ST, "and k.attr not in frei and", "and"),
    ("relative Importe uebergangen", ST, "            if k.level:\n", "            if k.level:\n                continue\n            if False:\n"),
    ("JSON nicht geprueft", ST, 'fehler.append(f"{pfad}: kein gültiges JSON ({e})")', "pass"),
    ("jede JSON-Datei zaehlt", ST, 'if pfad.startswith("backend/") or pfad.endswith("/skill.json"):', "if True:"),
    ("Fehlalarm bei globals()", ST, 'elif k.id in ("globals", "vars", "locals", "exec", "setattr"):', "elif False:"),
    ("Fehlalarm bei __getattr__", ST, 'if k.name == "__getattr__":', "if False:"),
    ("Fehlalarm bei Sternimport", ST, 'if a.name == "*":', "if False:"),
    ("Fehlalarm bei global in Funktionen", ST, "namen.update(n for g in ast.walk(k) if isinstance(g, ast.Global) for n in g.names)", "pass"),
]


def waechter(baum):
    env = dict(os.environ, JARVIS_SELBSTTEST_BAUM=str(baum), PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run([sys.executable, str(WAECHTER)], env=env, capture_output=True, text=True, timeout=300)
    return p.returncode, sum(1 for z in p.stdout.splitlines() if z.startswith("  FAIL"))


def main():
    tmp = Path(tempfile.mkdtemp(prefix="gegen_selbsttest_"))
    stumm = 0
    try:
        baum = tmp / "baum"
        for p in [REPO / "start_jarvis_root.sh", *(REPO / "backend").rglob("*.py"), *(REPO / "deploy").rglob("*.sh")]:
            z = baum / p.relative_to(REPO)
            z.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, z)
        if waechter(baum)[0] != 0:
            print("ABBRUCH: kein gruener Basislauf")
            return 2
        for name, rel, alt, neu in PROBEN:
            datei = baum / rel
            original = datei.read_text(encoding="utf-8")
            if original.count(alt) != 1:
                print("ABBRUCH: Anker nicht genau einmal da: %s (%d)" % (name, original.count(alt)))
                return 2
            datei.write_text(original.replace(alt, neu), encoding="utf-8")
            rc, f = waechter(baum)
            datei.write_text(original, encoding="utf-8")
            biss = rc == 1 and f > 0
            stumm += not biss
            print("  %s %s (Exit %d, %d FAIL)" % ("beisst" if biss else "STUMM ", name, rc, f))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("ERGEBNIS: %d/%d beissen" % (len(PROBEN) - stumm, len(PROBEN)))
    return 1 if stumm else 0


if __name__ == "__main__":
    sys.exit(main())
