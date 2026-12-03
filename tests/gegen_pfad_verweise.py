#!/usr/bin/env python3
"""Gegenproben zu test_pfad_verweise.py: je Probe faellt GENAU EINE Zusage weg.

Sabotiert wird eine KOPIE (backend, skills/office, der Waechter) in einem
Wegwerf-Verzeichnis, der Arbeitsbaum bleibt unberuehrt. Exit 2 oder ein Absturz
zaehlen nicht als Biss; ohne gruenen Basislauf auf der Kopie Exit 2.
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
PS, LT, SB = "backend/pfad_sicher.py", "backend/lauf_tmp.py", "backend/sandbox.py"
AG, FS, OFF = "backend/agent.py", "backend/tools/filesystem.py", "skills/office/main.py"

PROBEN = [
    ("Datei: Verweisen wird gefolgt", PS,
     "flags | os.O_NOFOLLOW | os.O_NONBLOCK", "flags | os.O_NONBLOCK"),
    ("Ordner: Verweisen wird gefolgt", PS,
     "os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)", "os.O_PATH | os.O_DIRECTORY, dir_fd=fd)"),
    ("Pipe gilt als Datei", PS,
     "    if not stat.S_ISREG(os.fstat(fd).st_mode):\n", "    if False:\n"),
    ("Schreiben kuerzt den alten Inhalt nicht", PS,
     "        if not anhaengen:\n            os.ftruncate(f.fileno(), 0)\n", ""),
    ("Griff ist der Pfad selbst", PS,
     "    p = _absolut(pfad)\n    fd = oeffnen(p)\n    try:\n        ordner",
     "    p = _absolut(pfad)\n    fd = oeffnen(p)\n    if True:\n        os.close(fd)\n        return p\n    try:\n        ordner"),
    ("Griffe bleiben liegen", PS,
     "        shutil.rmtree(ordner, ignore_errors=True)\n", "        pass\n"),
    ("Dispatch loest den Pfad nicht auf", AG,
     "            return str(_sbx._resolve(str(wert))) if wert else wert\n", "            return wert\n"),
    ("pfad_parameter werden nicht festgelegt", AG,
     '            if "/" in wert or "\\\\" in wert:\n                exec_args[feld] = fest(wert)\n',
     '            pass\n'),
    ("Freigabe prueft wieder den Pfad des Modells", AG,
     'str(exec_args.get("path", "")),\n                                                  username',
     'str(args.get("path", "")),\n                                                  username'),
    ("Festlegen erst nach den Freigaben (entfaellt)", AG,
     "                self._pfade_festlegen(name, tool, exec_args)\n", ""),
    ("Auslieferung kopiert den ungeprueften Pfad", AG,
     "                _ingest(rp, docs_dir / fname)\n", "                _ingest(p, docs_dir / fname)\n"),
    ("Werkzeug loest nach der Freigabe erneut auf", FS,
     "        p = Path(os.path.abspath(p)) if _sbx.tool_user() else p.resolve()\n", "        p = p.resolve()\n"),
    ("Schreibweise statt Pfad verglichen", LT,
     '    s = "/" + os.path.normpath(s).lstrip("/")\n', ""),
    ("echtes /tmp ist wieder frei", LT,
     "        return _lauf_cv.get() is not None and not ausfuehrung_unwirksam()\n    except Exception:  # noqa: BLE001\n        return True  ",
     "        return False\n    except Exception:  # noqa: BLE001\n        return True  "),
    ("ohne eigenes /tmp ist alles zu", LT,
     "        return _lauf_cv.get() is not None and not ausfuehrung_unwirksam()\n    except",
     "        return True\n    except"),
    ("Freigabe fragt die Positivliste nicht", SB,
     "                and _lt.fremder_tmp_bereich(rp, benutzer)):", "                and False):"),
    ("Office oeffnet den Namen statt des festen Pfads", OFF,
     "        return _sbx.fester_pfad(rp) if _sbx.tool_user() else p\n", "        return p\n"),
    ("Confluence schreibt ueber den Namen", "backend/confluence_client.py",
     'pfad_sicher.schreiben(os.path.join(os.path.realpath(dest_dir), safe), b"".join(chunks))',
     'open(target, "wb").write(b"".join(chunks))'),
]


def lauf(kopie: Path) -> tuple[int, str]:
    r = subprocess.run([sys.executable, str(kopie / "tests" / "test_pfad_verweise.py")],
                       capture_output=True, text=True, cwd=str(kopie), timeout=120,
                       env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    return r.returncode, r.stdout + r.stderr


def bilanz(text: str):
    m = re.search(r"Bilanz: (\d+) OK, (\d+) FAIL", text)
    return (int(m.group(1)), int(m.group(2))) if m else None


def main() -> int:
    kopie = Path(tempfile.mkdtemp(prefix="gegen_pfad_verweise_"))
    try:
        aus = shutil.ignore_patterns("__pycache__")
        shutil.copytree(ROOT / "backend", kopie / "backend", ignore=aus)
        shutil.copytree(ROOT / "skills" / "office", kopie / "skills" / "office", ignore=aus)
        for init in ("skills/__init__.py",):
            if (ROOT / init).is_file():
                shutil.copyfile(ROOT / init, kopie / init)
        (kopie / "tests").mkdir()
        shutil.copyfile(ROOT / "tests" / "test_pfad_verweise.py", kopie / "tests" / "test_pfad_verweise.py")
        rc, text = lauf(kopie)
        b = bilanz(text)
        if rc != 0 or not b or b[1]:
            print(f"ABBRUCH: Basislauf auf der Kopie nicht gruen (rc={rc}, {b})\n{text[-800:]}")
            return 2
        print(f"Basislauf gruen ({b[0]} OK).\n")
        beissen = 0
        for name, rel, alt, neu in PROBEN:
            datei = kopie / rel
            original = datei.read_text(encoding="utf-8")
            if original.count(alt) != 1:
                print(f"  ???  {name}: Anker {original.count(alt)}x gefunden")
                continue
            datei.write_text(original.replace(alt, neu), encoding="utf-8")
            try:
                rc, text = lauf(kopie)
            finally:
                datei.write_text(original, encoding="utf-8")
            b = bilanz(text)
            if rc == 1 and b and b[1] > 0:
                beissen += 1
                erste = next(z.strip() for z in text.splitlines() if z.strip().startswith("FAIL"))
                print(f"  BISS {name}: {b[1]} FAIL ({erste[5:75]})")
            elif rc == 0:
                print(f"  ZAHN {name}: beisst NICHT")
            else:
                print(f"  ABBR {name}: rc={rc} ohne gueltige Bilanz\n{text[-300:]}")
        print(f"\n{beissen}/{len(PROBEN)} Proben beissen")
        return 0 if beissen == len(PROBEN) else 1
    finally:
        shutil.rmtree(kopie, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
