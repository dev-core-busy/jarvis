#!/usr/bin/env python3
"""Gegenprobe zu tests/test_verlauf_kuerzen.py: beisst der Waechter?

Jede Probe dreht EINE Zusage der Verlaufskuerzung zurueck – in einer KOPIE von backend/
und des Waechters (eigenes Wegwerf-Verzeichnis je Probe; der Waechter rechnet
seine Wurzel aus dem eigenen Pfad und laeuft damit gegen die Kopie). Der
Arbeitsbaum wird nie beschrieben; vorher gruener Basislauf in der Kopie,
danach md5-Vergleich des Arbeitsbaums. Ohne Bytecode. Ein Abbruch ohne
Bilanz zaehlt NICHT als Biss.

Exit 0 = alle Proben beissen, 1 = mindestens eine nicht, 2 = konnte nicht laufen.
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
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_PY = ROOT / "venv" / "bin" / "python"
PY = str(_PY if _PY.exists() else sys.executable)
NAME = "verlauf_kuerzen"
WAECHTER = "tests/test_verlauf_kuerzen.py"


def md5(pfad: Path) -> str:
    return hashlib.md5(pfad.read_bytes()).hexdigest()


VK = "backend/verlauf_kuerzen.py"
ANKER_AUFRUF = "            _vorrunden_kuerzen(chat_history, getattr(self, \"tools_map\", None))\n"
AG = "backend/agent.py"

PROBEN = [
    ("Aufruf im Agenten fehlt", AG,
     ANKER_AUFRUF, ""),
    ("Agent kuerzt einen leeren Verlauf statt chat_history", AG,
     ANKER_AUFRUF, "            _vorrunden_kuerzen([])\n"),
    ("Fehler im Kuerzen bricht den Lauf ab", AG,
     "    except Exception as e:  # noqa: BLE001\n        _log(f\"Verlauf: Kuerzen frueherer Runden",
     "    except ZeroDivisionError as e:  # noqa: BLE001\n        _log(f\"Verlauf: Kuerzen frueherer Runden"),
    ("Ende wird nicht behalten", VK,
     "            + inhalt[len(inhalt) - ENDE:] + schluss)\n", "            + schluss)\n"),
    ("Hinweis am Ende statt vorn", VK,
     "    return (hinweis + \"]\\n\" + kopf + inhalt[:ANFANG]\n",
     "    return (kopf + inhalt[:ANFANG] + hinweis + \"]\\n\"\n"),
    ("Rahmen wird nicht erkannt (Schluss im Inhalt gekappt)", VK,
     "    teile = _rahmen_teilen(text)\n", "    teile = None\n"),
    ("Mailinhalt wird mitgekuerzt", VK,
     "        if wirkung.VERLAUF_MARKE in text:\n", "        if False:\n"),
    ("Jira-Schluessel der Mitte fehlen im Hinweis", VK,
     "            hinweis += f\" Im fehlenden Teil genannte Tickets: {liste}.\"\n", "            pass\n"),
    ("Schluesselliste bei jedem Werkzeug", VK,
     "    if str(name or \"\").startswith(\"jira_\"):\n", "    if True:\n"),
    ("schon Gekuerztes wird erneut gekuerzt", VK,
     "    if not isinstance(text, str) or text.startswith(MARKE):\n",
     "    if not isinstance(text, str):\n"),
    ("Mindestgewinn ignoriert", VK,
     "    if weg < MIN_GEWINN:\n", "    if weg < 0:\n"),
    ("fremde Antwortform wird ueberschrieben", VK,
     "            if not isinstance(inhalt, dict) or set(inhalt) != {\"result\"}:\n",
     "            if not isinstance(inhalt, dict):\n"),
    ("Mitte bleibt drin (nur Hinweis davor)", VK,
     "            + f\"\\n[… {_zahl(weg)} Zeichen ausgelassen …]\\n\"\n",
     "            + mitte + f\"\\n[… {_zahl(weg)} Zeichen ausgelassen …]\\n\"\n"),
    # ── Aufruf-Hinweis nur bei lesenden Werkzeugen (Review-Optimierung 2026-12-20) ──
    ("Agent reicht keine Werkzeuge durch", AG, ANKER_AUFRUF, "            _vorrunden_kuerzen(chat_history)\n"),
    ("Huelle reicht die Werkzeuge nicht weiter", AG,
     "        n, gespart = verlauf_kuerzen.vorrunden_kuerzen(verlauf, werkzeuge=werkzeuge)\n",
     "        n, gespart = verlauf_kuerzen.vorrunden_kuerzen(verlauf)\n"),
    ("Einladung zum erneuten Aufruf immer", VK, "    if nachlesen:\n", "    if True:\n"),
    ("Einstufung (wirkung.einstufen) ignoriert", VK,
     "        if wirkung.einstufen(name, a, tool=tool) is not None:\n            return False\n", ""),
    ("Delegation (liefert_agenten_auftrag) ignoriert", VK,
     '    if tool is None or getattr(tool, "liefert_agenten_auftrag", False):\n', "    if tool is None:\n"),
    ("ohne Werkzeugobjekt fail-open", VK,
     '    if tool is None or getattr(tool, "liefert_agenten_auftrag", False):\n',
     '    if getattr(tool, "liefert_agenten_auftrag", False):\n'),
    ("Lese-Liste ignoriert (alles ohne Klasse gilt als lesend)", VK,
     "        return bool(wirkung.nach_mail_frei(name, a))\n", "        return True\n"),
    ("Argumente nicht aus dem Aufruf", VK,
     "            args = warteschlange.pop(0) if warteschlange else {}\n", "            args = {}\n"),
    ("Argumente in falscher Reihenfolge zugeordnet", VK,
     "            args = warteschlange.pop(0) if warteschlange else {}\n",
     "            args = warteschlange.pop() if warteschlange else {}\n"),
    ("_ergebnis_kappen laedt immer zum Nachfragen ein", AG,
     "            _nachlesen = _vk.nachlesbar(tool_name, None, self.tools_map.get(tool_name))\n",
     "            _nachlesen = True\n"),
    ("_ergebnis_kappen: Vermerk wieder am Ende", AG,
     '        return (kopf + "[… gekuerzt: %d von %d Zeichen gezeigt – %s.]\\n\\n"\n'
     '                % (grenze, len(text), rest) + text[:grenze])\n',
     '        return (kopf + text[:grenze] + "\\n\\n[… gekuerzt: %d von %d Zeichen gezeigt – %s.]"\n'
     '                % (grenze, len(text), rest))\n'),
]

KOPIEREN = ["backend", WAECHTER]
# Dateien, die eine Probe anfassen darf (liegen in der Kopie).
KOPIEREN_DATEIEN = sorted({p[1] for p in PROBEN} | {WAECHTER})


def kopie_anlegen(ziel: Path) -> None:
    for rel in KOPIEREN:
        q, z = ROOT / rel, ziel / rel
        z.parent.mkdir(parents=True, exist_ok=True)
        if q.is_dir():
            shutil.copytree(q, z, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            shutil.copy2(q, z)


def lauf(wurzel: Path) -> tuple[int, int]:
    """(FAIL-Zahl, rc) des Waechters in der Kopie; FAIL -1 = ohne Bilanz/Abbruch."""
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([PY, str(wurzel / WAECHTER)], capture_output=True, text=True,
                       timeout=600, cwd=str(wurzel), env=env)
    m = re.search(r"(\d+) OK, (\d+) FAIL", r.stdout)
    if r.returncode == 2 or not m:
        return -1, r.returncode
    return int(m.group(2)), r.returncode


def main() -> int:
    global PROBEN
    # Teillauf: <harness> <Teil eines Probennamens> …
    if sys.argv[1:]:
        PROBEN = [p for p in PROBEN if any(a.lower() in p[0].lower() for a in sys.argv[1:])]
        if not PROBEN:
            print("ABBRUCH: keine Probe mit diesem Namen")
            return 2
    if {p[1] for p in PROBEN} - set(KOPIEREN_DATEIEN):
        print("ABBRUCH: Probe fasst eine Datei ausserhalb der Kopie an")
        return 2
    vorher = {d: md5(ROOT / d) for d in KOPIEREN_DATEIEN}
    with tempfile.TemporaryDirectory(prefix="gegen_%s_" % NAME) as tmp:
        basis = Path(tmp) / "basis"
        kopie_anlegen(basis)
        fails, rc = lauf(basis)
        if fails != 0:
            print("ABBRUCH: Basislauf nicht gruen (FAIL=%s, rc=%s)" % (fails, rc))
            return 2
        print("Basislauf gruen.\n")
        beissen = 0
        for i, (name, datei, alt, neu) in enumerate(PROBEN, 1):
            w = Path(tmp) / ("p%02d" % i)
            kopie_anlegen(w)
            ziel = w / datei
            text = ziel.read_text(encoding="utf-8")
            if text.count(alt) != 1:
                print("  ???  %-60s Anker %dx gefunden" % (name, text.count(alt)))
                shutil.rmtree(w, ignore_errors=True)
                continue
            ziel.write_text(text.replace(alt, neu), encoding="utf-8")
            fails, rc = lauf(w)
            if fails > 0:
                beissen += 1
                print("  BISS %-60s %d FAIL" % (name, fails))
            elif fails < 0:
                print("  ABBR %-60s Waechter ohne Bilanz (rc=%s) – zaehlt NICHT als Biss" % (name, rc))
            else:
                print("  ZAHN %-60s 0 FAIL – beisst NICHT" % name)
            shutil.rmtree(w, ignore_errors=True)
    nachher = {d: md5(ROOT / d) for d in KOPIEREN_DATEIEN}
    if nachher != vorher:
        print("\nABBRUCH: Arbeitsbaum hat sich waehrend des Laufs geaendert: %s"
              % [d for d in KOPIEREN_DATEIEN if nachher[d] != vorher[d]])
        return 2
    print("\n%d/%d Proben beissen (nur Kopien sabotiert, Arbeitsbaum unberuehrt)"
          % (beissen, len(PROBEN)))
    return 0 if beissen == len(PROBEN) else 1


if __name__ == "__main__":
    sys.exit(main())
