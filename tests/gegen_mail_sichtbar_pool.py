#!/usr/bin/env python3
"""Gegenproben zu tests/test_mail_sichtbar_pool.py (Q11, Sichtbarkeitspruefung im eigenen Pool).

Jede Probe nimmt GENAU EINE Zusage aus backend/mail_sichtbar.py bzw. den
Aufrufstellen in main.py, mail_runner.py, mail_postfach.py zurueck – in KOPIEN unter einem Wegwerf-Ordner,
der Arbeitsbaum bleibt unberuehrt (parallele Arbeit im selben Baum).

Lauf:  python3 tests/gegen_mail_sichtbar_pool.py      Exit 0 = alle beissen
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
WAECHTER = ROOT / "tests" / "test_mail_sichtbar_pool.py"
MODUL = "backend/mail_sichtbar.py"
MAIN = "backend/main.py"
RUNNER = "backend/mail_runner.py"
POSTFACH = "backend/mail_postfach.py"
DATEIEN = [MODUL, MAIN, RUNNER, POSTFACH]

# (Name, Datei, [(alt, neu), …]) – Ersetzungen in der KOPIE
PROBEN = [
    ("belegte Plaetze: Gesamtgrenze weg", MODUL, [
        ("            if self.belegt >= GLEICHZEITIG:\n",
         "            if False:\n")]),
    ("Budget wird nicht gelesen", MODUL, [
        ("    ende = _frist.get()\n    if ende is not None:\n        frist = min(",
         "    ende = None\n    if ende is not None:\n        frist = min(")]),
    ("Kindprozess-Frist ignoriert das Budget", MODUL, [
        ("            stderr=None, timeout=frist, check=False)\n",
         "            stderr=None, timeout=ZEIT_S, check=False)\n")]),
    ("aufgebrauchtes Budget startet trotzdem Kindprozess", MODUL, [
        ("        if frist <= 0.1:\n            return _zurueck(\"Zeitbudget der Anfrage aufgebraucht\")\n",
         "        frist = max(frist, 0.01)\n")]),
    ("inneres Budget verlaengert das aeussere", MODUL, [
        ("        ende = min(ende, alt)\n", "        pass\n")]),
    ("Budget bleibt nach dem Block gesetzt", MODUL, [
        ("        _frist.reset(marke)\n", "        pass\n")]),
    ("ausfuehren wieder im gemeinsamen Pool", MODUL, [
        ("        return await asyncio.get_running_loop().run_in_executor(\n            _pool_holen(), kontext.run, lauf)\n",
         "        return await asyncio.to_thread(kontext.run, lauf)\n")]),
    ("eigener Pool ohne Grenze", MODUL, [
        ("            _pool = ThreadPoolExecutor(max_workers=POOL_GROESSE,\n",
         "            _pool = ThreadPoolExecutor(max_workers=64,\n")]),
    ("Warteschlange ungedeckelt", MODUL, [
        ("    if _offen_gesamt >= POOL_GROESSE + WARTEND_MAX:\n", "    if False:\n")]),
    ("keine Grenze je Benutzer", MODUL, [
        ("    if _offen_je.get(schluessel, 0) >= JE_BENUTZER:\n", "    if False:\n")]),
    ("Benutzername nicht vereinheitlicht", MODUL, [
        ('    schluessel = str(benutzer or "").strip().lower()\n    if _offen_je',
         '    schluessel = str(benutzer or "")\n    if _offen_je')]),
    ("Gesamtzaehler wird nicht frei", MODUL, [
        ("    finally:\n        _offen_gesamt -= 1\n", "    finally:\n        pass\n")]),
    ("Benutzerzaehler wird nicht frei", MODUL, [
        ("        if rest > 0:\n            _offen_je[schluessel] = rest\n        else:\n"
         "            _offen_je.pop(schluessel, None)\n\n\ndef _zurueck(",
         "        pass\n\n\ndef _zurueck(")]),
    ("Auftrag ohne Budget", MODUL, [
        ("        with budget(sekunden), fuer(schluessel or \"?\"):\n            return fn(*args)\n",
         "        with fuer(schluessel or \"?\"):\n            return fn(*args)\n")]),
    ("Endpunkt Verlauf wieder ueber to_thread", MAIN, [
        ('            liste = await mail_postfach.client_nachrichten(user, b.get("nachrichten"))\n            liste.sort',
         '            liste = await asyncio.to_thread(mail_postfach.nachrichten_aus_client, b.get("nachrichten"))\n            liste.sort')]),
    ("Endpunkt Auswerten wieder ueber to_thread", MAIN, [
        ('            liste = await mail_postfach.client_nachrichten(user, b.get("nachrichten"))\n            postfach =',
         '            liste = await asyncio.to_thread(mail_postfach.nachrichten_aus_client, b.get("nachrichten"))\n            postfach =')]),
    ("Antwortvorschlag wieder ueber to_thread", RUNNER, [
        ("        n = await addin_pruefen(_nachricht_aus_addin, nachricht, user)\n",
         "        n = await asyncio.to_thread(_nachricht_aus_addin, nachricht)\n")]),
    ("Vorlage wieder ueber to_thread", RUNNER, [
        ("    n = await addin_pruefen(_nachricht_aus_addin, nachricht, user)\n    postfach_adresse",
         "    n = await asyncio.to_thread(_nachricht_aus_addin, nachricht)\n    postfach_adresse")]),
    ("Ausgelastet nicht zu MailFehler", RUNNER, [
        ('        raise PruefungAusgelastet(getattr(e, "grund", "voll")) from e\n', "        raise\n")]),
    ("PruefungAusgelastet ist kein MailFehler mehr", RUNNER, [
        ("class PruefungAusgelastet(MailFehler):\n", "class PruefungAusgelastet(Exception):\n")]),
    ("client_nachrichten am Pool vorbei", POSTFACH, [
        ("    return await addin_pruefen(nachrichten_aus_client, liste, user)\n",
         "    return await asyncio.to_thread(nachrichten_aus_client, liste)\n")]),
    ("Server-Verlauf ohne Budget", POSTFACH, [
        ("    with c, mail_sichtbar.budget(), mail_sichtbar.fuer(user):\n        liste = await", "    with c, mail_sichtbar.fuer(user):\n        liste = await")]),
    ("Server-Nachrichten ohne Budget", POSTFACH, [
        ("    with c, mail_sichtbar.budget(), mail_sichtbar.fuer(user):\n        for i in", "    with c, mail_sichtbar.fuer(user):\n        for i in")]),
]


def lauf(kopie: dict) -> tuple[int, str]:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, str(WAECHTER)] + [str(kopie[d]) for d in DATEIEN],
                       capture_output=True, text=True, timeout=600, env=env)
    return r.returncode, r.stdout + r.stderr


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="gegen-mail-sichtbar-pool-") as tmp:
        if {p[1] for p in PROBEN} - set(DATEIEN):
            print("ABBRUCH (konnte nicht laufen): Probe auf einer Datei ausserhalb von DATEIEN")
            return 2
        kopie = {d: Path(tmp) / Path(d).name for d in DATEIEN}
        original = {k: (ROOT / k).read_text(encoding="utf-8") for k in kopie}

        def zuruecksetzen():
            for k, p in kopie.items():
                p.write_text(original[k], encoding="utf-8")

        zuruecksetzen()
        rc, aus = lauf(kopie)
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
            rc, aus = lauf(kopie)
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
