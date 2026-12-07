#!/usr/bin/env python3
"""Gegenproben zu tests/test_tts_warteschlange.py (P11, eigener TTS-Pool).

Jede Probe nimmt GENAU EINE Zusage aus backend/sprachausgabe.py bzw. den
TTS-Routen in backend/main.py zurueck – in KOPIEN unter einem Wegwerf-Ordner,
der Arbeitsbaum bleibt unberuehrt (parallele Arbeit im selben Baum).

Lauf:  python3 tests/gegen_tts_warteschlange.py      Exit 0 = alle beissen
       Exit 1 = mindestens eine Probe stumm, Exit 2 = konnte nicht laufen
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
WAECHTER = ROOT / "tests" / "test_tts_warteschlange.py"
MODUL = "backend/sprachausgabe.py"
MAIN = "backend/main.py"

# (Name, Datei, [(alt, neu), …]) – Ersetzungen in der KOPIE
PROBEN = [
    ("Synthese wieder im gemeinsamen Pool (to_thread)", MODUL, [
        ("        return await asyncio.get_running_loop().run_in_executor(_pool, lambda: fn(*args))\n",
         "        return await asyncio.to_thread(fn, *args)\n")]),
    ("eigener Pool ohne Grenze (Pool UND _gleichzeitig)", MODUL, [
        ('_pool = ThreadPoolExecutor(max_workers=GLEICHZEITIG, thread_name_prefix="jarvis-tts")\n',
         '_pool = ThreadPoolExecutor(max_workers=64, thread_name_prefix="jarvis-tts")\n'),
        ("_gleichzeitig = threading.BoundedSemaphore(GLEICHZEITIG)\n",
         "_gleichzeitig = threading.BoundedSemaphore(64)\n")]),
    ("Warteschlange ungedeckelt", MODUL, [
        ("    if _offen_gesamt >= GLEICHZEITIG + WARTEND_MAX:\n",
         "    if False:\n")]),
    ("keine Grenze je Benutzer", MODUL, [
        ("    if _offen_je.get(schluessel, 0) >= JE_BENUTZER:\n",
         "    if False:\n")]),
    ("Benutzername nicht vereinheitlicht", MODUL, [
        ('    schluessel = str(benutzer or "").strip().lower()\n',
         '    schluessel = str(benutzer or "")\n')]),
    ("Gesamtzaehler wird nicht frei", MODUL, [
        ("    finally:\n        _offen_gesamt -= 1\n",
         "    finally:\n        pass\n")]),
    ("Benutzerzaehler wird nicht frei", MODUL, [
        ("        if rest > 0:\n            _offen_je[schluessel] = rest\n        else:\n"
         "            _offen_je.pop(schluessel, None)\n",
         "        pass\n")]),
    ("Zaehler nur bei Erfolg frei (kein finally)", MODUL, [
        ("    try:\n        return await asyncio.get_running_loop().run_in_executor(_pool, lambda: fn(*args))\n"
         "    finally:\n",
         "    erg = await asyncio.get_running_loop().run_in_executor(_pool, lambda: fn(*args))\n"
         "    if True:\n"),
        ("            _offen_je.pop(schluessel, None)\n\n\ndef datei_erzeugen(",
         "            _offen_je.pop(schluessel, None)\n    return erg\n\n\ndef datei_erzeugen(")]),
    ("Route wieder ueber asyncio.to_thread", MAIN, [
        ('        audio, typ = await sprachausgabe.ausfuehren(\n'
         '            sprachausgabe.synthese, text, voice, request.cookies.get("jarvis_lang"),\n'
         '            benutzer=str(user))\n',
         '        audio, typ = await asyncio.to_thread(\n'
         '            sprachausgabe.synthese, text, voice, request.cookies.get("jarvis_lang"))\n')]),
    ("Ausgelastet ohne 429", MAIN, [
        ('                            status_code=429, headers={"Retry-After": "5"})\n',
         '                            status_code=503, headers={"Retry-After": "5"})\n')]),
    ("Begruessung wieder auf der Ereignisschleife", MAIN, [
        ("            audio_path = await sprachausgabe.ausfuehren(\n"
         "                engine.generate_greet_audio, name, action_value, benutzer=str(user))\n",
         "            audio_path = engine.generate_greet_audio(name, action_value)\n")]),
]


def lauf(modul: Path, main: Path) -> tuple[int, str]:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, str(WAECHTER), str(modul), str(main)],
                       capture_output=True, text=True, timeout=600, env=env)
    return r.returncode, r.stdout + r.stderr


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="gegen-tts-warteschlange-") as tmp:
        kopie = {MODUL: Path(tmp) / "sprachausgabe.py", MAIN: Path(tmp) / "main.py"}
        original = {k: (ROOT / k).read_text(encoding="utf-8") for k in kopie}

        def zuruecksetzen():
            for k, p in kopie.items():
                p.write_text(original[k], encoding="utf-8")

        zuruecksetzen()
        rc, aus = lauf(kopie[MODUL], kopie[MAIN])
        if rc != 0:
            print(aus[-2000:])
            print(f"ABBRUCH (konnte nicht laufen): Basislauf auf den Kopien nicht gruen (Exit {rc})")
            return 2
        print("Basislauf gruen\n")

        bissen = stumm = 0
        for name, datei, ersetzungen in PROBEN:
            zuruecksetzen()
            text = original[datei]
            for alt, neu in ersetzungen:
                if text.count(alt) != 1:
                    print(f"ABBRUCH (konnte nicht laufen): Anker fuer „{name}“ {text.count(alt)}x gefunden")
                    return 2
                text = text.replace(alt, neu)
            kopie[datei].write_text(text, encoding="utf-8")
            rc, aus = lauf(kopie[MODUL], kopie[MAIN])
            fails = [z.strip() for z in aus.splitlines() if z.strip().startswith("FAIL ")]
            if rc == 1 and fails:
                bissen += 1
                print(f"  BEISST  {name}  ({len(fails)} FAIL, z. B. {fails[0][:100]})")
            else:
                stumm += 1
                letzte = aus.strip().splitlines()[-1][:160] if aus.strip() else ""
                print(f"  STUMM   {name}  (Exit {rc}, {len(fails)} FAIL) {letzte}")
        zuruecksetzen()
        print(f"\n{bissen}/{len(PROBEN)} Proben beissen")
        return 0 if stumm == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
