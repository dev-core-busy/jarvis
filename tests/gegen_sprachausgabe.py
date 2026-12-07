#!/usr/bin/env python3
"""Gegenproben zu tests/test_sprachausgabe.py (lokale Sprachausgabe, Piper).

Jede Probe nimmt GENAU EINE Zusage aus backend/sprachausgabe.py bzw. den
Endpunkten in backend/main.py weg und misst, ob der Waechter mit Exit 1 UND
einer FAIL-Zeile antwortet. Exit 2 oder ein Absturz zaehlen NICHT als Biss
(Register: eine Sabotage, die den Waechter abstuerzen laesst, hat nicht
gebissen).

Sabotiert wird eine KOPIE beider Dateien in einem Wegwerf-Verzeichnis; der
Waechter bekommt die Pfade als Argumente. Der Arbeitsbaum wird nie
beschrieben. Ohne gruenen Basislauf auf den Kopien ist keine Probe deutbar
(Exit 2).

Lauf:  python3 tests/gegen_sprachausgabe.py      Exit 0 = alle beissen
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
WAECHTER = ROOT / "tests" / "test_sprachausgabe.py"
MODUL = "backend/sprachausgabe.py"
MAIN = "backend/main.py"

# (Name, Datei, alt, neu) – Ersetzungen in der KOPIE
PROBEN = [
    ("Text in der Kommandozeile statt ueber stdin", MODUL,
     '        r = _lauf(befehl, sauber.encode("utf-8"), tmp, FRIST_SYNTHESE)\n',
     '        befehl.append(sauber)\n        r = _lauf(befehl, None, tmp, FRIST_SYNTHESE)\n'),
    ("Pruefsumme wird nicht geprueft", MODUL,
     "        if h.hexdigest() != sha256:\n",
     "        if False:\n"),
    ("kein Abbruch mitten im zu langen Strom", MODUL,
     "                    if n > groesse:\n",
     "                    if False:\n"),
    ("Teilstueck bleibt liegen", MODUL,
     "    finally:\n        try:\n            teil.unlink()\n",
     "    finally:\n        try:\n            pass\n"),
    ("piper wird im Dienst importiert", MODUL,
     "def paket_vorhanden() -> bool:\n",
     "def _nie_gerufen():\n    from piper import voice as _v  # noqa: F401\n\n\ndef paket_vorhanden() -> bool:\n"),
    ("Umgebung erbt den Dienst", MODUL,
     '    return {\n        "PATH": "/usr/local/bin:/usr/bin:/bin",\n',
     '    return {**os.environ,\n        "PATH": "/usr/local/bin:/usr/bin:/bin",\n'),
    ("python ohne -I", MODUL,
     'befehl = [sys.executable, "-I", "-W", "ignore", "-m", "piper",',
     'befehl = [sys.executable, "-W", "ignore", "-m", "piper",'),
    ("Altwert faellt nicht auf die Sprache des Wunschs", MODUL,
     "    for kandidat in (w[:2].lower(), (sprache or \"\")[:2].lower()):\n",
     "    for kandidat in ((sprache or \"\")[:2].lower(),):\n"),
    ("Revision \"main\" statt festem Commit", MODUL,
     'REVISION = "a6a610ca99eea18a5730d7db5b46ad129b80d5ac"\n',
     'REVISION = "main"\n'),
    ("Stimme mit NC-Lizenz im Katalog", MODUL,
     '"gender": "Female", "anzeige": "Siwis (Français)", "lizenz": "CC BY 4.0",',
     '"gender": "Female", "anzeige": "Siwis (Français)", "lizenz": "CC BY-NC 4.0",'),
    ("Kennung im Format der Windows-App verletzt", MODUL,
     '    "nl-NL-Pim": {\n',
     '    "nl_NL-Pim": {\n'),
    ("kein MP3 trotz ffmpeg", MODUL,
     "        if ffmpeg:\n",
     "        if False:\n"),
    ("fehlendes Modell stoesst kein Laden an", MODUL,
     '    laden_anstossen(kennung)\n    raise NichtBereit("laedt")\n',
     '    raise NichtBereit("laedt")\n'),
    ("Text nicht gedeckelt", MODUL,
     "    return sauber[:MAX_ZEICHEN]\n",
     "    return sauber\n"),
    ("Download-Adresse nicht aus dem Katalog", MODUL,
     "    basis = f\"{ARCHIV}/{REVISION}/{e['pfad']}/{e['datei']}\"\n",
     "    basis = f\"{ARCHIV}/main/{e['datei']}\"\n"),
    ("Synthese blockiert den Event-Loop (ohne eigenen Pool)", MAIN,
     '        audio, typ = await sprachausgabe.ausfuehren(\n            sprachausgabe.synthese, text, voice, request.cookies.get("jarvis_lang"),\n            benutzer=str(user))\n',
     '        audio, typ = sprachausgabe.synthese(text, voice, request.cookies.get("jarvis_lang"))\n'),
    ("Stimmenliste nicht aus dem Katalog", MAIN,
     '    return JSONResponse(sprachausgabe.katalog(request.query_params.get("locale", "")))\n',
     '    return JSONResponse([])\n'),
    ("Stimmenliste ohne locale nur deutsch (Vorgabe de-)", MAIN,
     '    return JSONResponse(sprachausgabe.katalog(request.query_params.get("locale", "")))\n',
     '    return JSONResponse(sprachausgabe.katalog(request.query_params.get("locale", "de-")))\n'),
    # ── Verwaltung der Stimmen (Einstellungen)
    ('Zustand zeigt ein ladendes Modell nicht als laedt', MODUL,
     '    if laeuft:\n        aus.update(zustand="laedt"',
     '    if False:\n        aus.update(zustand="laedt"'),
    ('Loeschen waehrend des Ladens nicht abgewiesen', MODUL,
     '    with _lade_sperre:\n        if kennung in _laeuft:\n            return False\n        _fehler.pop(kennung, None)\n',
     '    with _lade_sperre:\n        _fehler.pop(kennung, None)\n'),
    ('Loeschen laesst das Teilstueck liegen', MODUL,
     '    for p in (onnx, cfg, onnx.with_name(onnx.name + ".teil"), cfg.with_name(cfg.name + ".teil")):\n',
     '    for p in (onnx, cfg):\n'),
    ('Fortschritt wird nicht gezaehlt', MODUL,
     '                    if melde:\n                        melde(len(stueck))\n',
     ''),
    ('Fortschritt bleibt nach dem Laden stehen', MODUL,
     '            _laeuft.discard(kennung)\n            _fortschritt.pop(kennung, None)\n',
     '            _laeuft.discard(kennung)\n'),
    ('Laden-Endpunkt ohne Admin-Schranke', MAIN,
     'async def tts_stimme_laden(kennung: str, user: str = Depends(require_local_auth)):',
     'async def tts_stimme_laden(kennung: str, user: str = Depends(require_user)):'),
    ('Entfernen ohne Pruefung der Kennung', MAIN,
     '    if kennung not in sprachausgabe.STIMMEN:\n        return JSONResponse({"error": "Unbekannte Stimme"}, status_code=404)\n    if not sprachausgabe.modell_loeschen(kennung):',
     '    if not sprachausgabe.modell_loeschen(kennung):'),
    ('Laden ohne Eintrag im Sicherheitsprotokoll', MAIN,
     '        _sicherheits_log.ereignis("tts_stimme_laden", benutzer=user, stimme=kennung)\n',
     '        pass\n'),
    ('Verwaltung unter /api/tts (Bereich der Agent-Schluessel)', MAIN,
     '@app.get("/api/settings/tts/stimmen")\n',
     '@app.get("/api/tts/stimmen")\n'),
]


def lauf(modul: Path, main: Path) -> tuple[int, str]:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, str(WAECHTER), str(modul), str(main)],
                       capture_output=True, text=True, timeout=600, env=env)
    return r.returncode, r.stdout + r.stderr


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="gegen-sprachausgabe-") as tmp:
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
        for name, datei, alt, neu in PROBEN:
            zuruecksetzen()
            text = original[datei]
            if text.count(alt) != 1:
                print(f"ABBRUCH (konnte nicht laufen): Anker fuer „{name}“ {text.count(alt)}x gefunden")
                return 2
            kopie[datei].write_text(text.replace(alt, neu), encoding="utf-8")
            rc, aus = lauf(kopie[MODUL], kopie[MAIN])
            fails = [z.strip() for z in aus.splitlines() if "✗" in z]
            if rc == 1 and fails:
                bissen += 1
                print(f"  BEISST  {name}  ({len(fails)} FAIL, z. B. {fails[0][:90]})")
            else:
                stumm += 1
                print(f"  STUMM   {name}  (Exit {rc}, {len(fails)} FAIL)")
                print("          " + aus.strip().splitlines()[-1][:160] if aus.strip() else "")
        zuruecksetzen()
        print(f"\n{bissen}/{len(PROBEN)} Proben beissen")
        return 0 if stumm == 0 else 1


if __name__ == "__main__":
    shutil.which("python3")
    sys.exit(main())
