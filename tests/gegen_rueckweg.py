#!/usr/bin/env python3
"""Gegenprobe zu test_rueckweg.py: beisst der Waechter?

Verfaelscht wird eine KOPIE von backend/ samt Waechter in einem Wegwerf-Ordner – der
Arbeitsbaum bleibt unberuehrt. Je Probe genau eine Zusage aus dem Kopf des Waechters.
Exit 0 = jede Verfaelschung erkannt, 1 = mindestens eine nicht, 2 = konnte nicht laufen.
"""
# Schreibschutz: kein Zurueckschreiben ueber fremde Aenderungen (Pflicht fuer
# jeden Harness). Regeln und Vorfall in tests/lib/schreibschutz.py.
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
RW, UM, META = "backend/broker/rueckweg.py", "backend/update_manager.py", "backend/broker/meta.py"
CS, ED = "backend/broker/code_schutz.py", "backend/eigene_dateien.py"
PROBEN = [
    (RW, "ohne harte Verweise (jeder Stand kostet data/ ganz)", "        elif _gleich(st, _lstat(name, v)):", "        elif False:"),
    (RW, "Zeiten nur auf die Sekunde", "a.st_mtime_ns == b.st_mtime_ns", "a.st_mtime_ns // 10**9 == b.st_mtime_ns // 10**9"),
    # Zwei Stellen in einem Zug: der Name der neuen Datei UND das Oeffnen ohne O_EXCL
    (RW, "Datei an Ort und Stelle beschrieben (vorige Staende aendern sich mit)",
     ['        tmp = f".rueckweg-{secrets.token_hex(6)}.neu"', "os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW"],
     ["        tmp = name", "os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW"]),
    (RW, "Verweise werden verfolgt", "os.stat(name, dir_fd=fd, follow_symlinks=False)", "os.stat(name, dir_fd=fd, follow_symlinks=True)"),
    (RW, "Verweis im Ziel bleibt stehen",
     "            if zst is not None and not stat.S_ISDIR(zst.st_mode):\n                _weg_in(z, name, zst)\n                zst = None\n            if zst is None:",
     "            if zst is None:"),
    (RW, "Geloeschtes bleibt im Stand", "            if zst is not None:\n                _weg_in(z, name, zst)", "            pass"),
    (RW, "sensible Ablagen werden mitgesichert",
     '"documents/" + n for n in _sensible_ablagen()], live=not gestoppt)', '"documents/" + n for n in []], live=not gestoppt)'),
    (RW, "Ablage darf fuer andere lesbar sein", " or st.st_mode & 0o077:", ":"),
    (RW, "kein Platz-Check", "    _platz_pruefen(a, vorbild is not None)\n", ""),
    (RW, "behalten wirkungslos", "        if n not in behalten:\n", "        if True:\n"),
    (RW, "abgeschaltet sichert trotzdem", '    if k["RUECKWEG"] != "an":\n        return {"ok": True, "aus": True}', '    if False:\n        pass'),
    (RW, "Abschluss beliebig oft", ' or d.get("dienst_gestoppt") or ', " or "),
    (RW, "Abschluss auch fuer alte Staende", " or time.time() - int(d.get(\"zeit\", 0)) > OFFEN_S:", ":"),
    (RW, "Neustart startet nach Fehler nicht wieder",
     '        _sag(f"[Rückweg] Abgleich bei gestopptem Dienst gescheitert: {e}")\n    finally:\n        _dienst("start", cs.DIENST)\n',
     '        return 1\n    _dienst("start", cs.DIENST)\n'),
    (RW, "Neustart ohne Stopp", '    _dienst("stop", cs.DIENST)\n    try:\n        abschliessen(name)', '    try:\n        abschliessen(name)'),
    (RW, "Neustart-Op prueft den Namen nicht",
     '    if not _NAME.match(name or ""):\n        return {"ok": False, "error": "Unbekannter Sicherungsstand"}', ""),
    (RW, "Zurueck ohne Signaturpruefung", "            if not cs.signatur_pruefen(PROJECT_ROOT, ziel):", "            if False:"),
    (RW, "Zurueck mit Daten sichert den jetzigen Stand nicht",
     '                sicherung = sichern(jetzt, wer, art="vor-rueckweg", gestoppt=True, behalten={name})["name"]\n', ""),
    (RW, "Zurueck: Zielstand faellt der Aufbewahrung zum Opfer",
     'gestoppt=True, behalten={name})["name"]', 'gestoppt=True)["name"]'),
    (RW, "Zurueck setzt data/ nicht", '                _spiegeln(a / name / "data", PROJECT_ROOT / "data")\n', ""),
    (RW, "Zurueck ohne Broker-Neustart", '            _dienst("restart", BROKER, still=True)\n', ""),
    (RW, "Zurueck stoppt den Dienst nicht", '        _dienst("stop", *([cs.BRUECKE] if bruecke else []), cs.DIENST)\n', ""),
    (RW, "Zurueck ohne Namen nimmt irgendeinen Stand",
     '            name = kandidaten[-1]["name"]', '            name = kandidaten[0]["name"]'),
    (RW, "alte Fassung fehlt", '        _code_ablegen(vorher, neu / "code")\n', ""),
    (RW, "Neustart-Einheit mit -I (findet backend nicht, ECHT 12.12.2026)",
     'sys.executable, "-E", "-s", "-m", "backend.broker.rueckweg"', 'sys.executable, "-I", "-m", "backend.broker.rueckweg"'),
    (RW, "keine AIDE-Ausnahme", "        geaendert = _atomar(AIDE_AUSNAHME, aide, 0o644) or geaendert\n", "        pass\n"),
    (UM, "gescheiterte Sicherung wird uebergangen",
     '        if not r.get("ok"):\n            grund = str(r.get("error")', '        if False:\n            grund = str(r.get("error")'),
    (UM, "Name der Sicherung fehlt im Ergebnis", '        erg["rueckweg"] = rueckweg\n', "        pass\n"),
    (UM, "Neustart ignoriert die Sicherung", "        if rueckweg:\n            res = broker_client.call_sync(", "        if False:\n            res = broker_client.call_sync("),
    (UM, "alter Broker: kein Neustart", "            if res.get(\"ok\"):\n                return\n            print(", "            if True:\n                return\n            print("),
    (UM, "Dienst ohne Code-Schutz sichert nicht", "            vor_pull = _rueckweg_ueber_broker\n", "            pass\n"),
    (CS, "Broker-Update ohne Sicherung", "                vor_pull=lambda vorher: rueckweg.sichern(vorher, wer=wer))", "                vor_pull=None)"),
    (META, "Ops fuer jeden Aufrufer", "        from backend.broker import rueckweg\n        ok, grund = vom_dienst(peer)\n        if not ok:\n            policy.audit(by or \"system\", op, op, \"abgewiesen\"",
     "        from backend.broker import rueckweg\n        ok, grund = True, \"\"\n        if not ok:\n            policy.audit(by or \"system\", op, op, \"abgewiesen\""),
    (ED, "Befehl nicht im AIDE-Register", '"/usr/local/sbin/jarvis-rueckweg", ', ""),
    # Befund Q14: der Dienst darf echte Update-Staende nicht verdraengen
    (RW, "Q14: vorlaeufige zaehlen wie feste",
     '    vorlaeufig = [d["name"] for d in alle if d.get("vorlaeufig")]\n    fest = [d["name"] for d in alle if not d.get("vorlaeufig")]',
     '    vorlaeufig = []\n    fest = [d["name"] for d in alle]'),
    (RW, "Q14: alle vorlaeufigen bleiben liegen", "    for n in vorlaeufig[:-1] + fest[", "    for n in [] + fest["),
    (RW, "Q14: Stand des Dienstes nicht als vorlaeufig vermerkt", '**({"vorlaeufig": True} if vom_dienst else {})})', "})"),
    (RW, "Q14: Bestaetigung ohne Update", "    if not _SHA.match(jetzt) or jetzt == vorher \\\n", "    if False \\\n"),
    (RW, "Q14: Bestaetigung auch rueckwaerts",
     '            or _git("merge-base", "--is-ancestor", vorher, jetzt, still=True).returncode != 0:',
     '            or False:'),
    (RW, "Q14: Bestaetigung ohne Signaturpruefung", "    cs.signatur_pruefen(PROJECT_ROOT, jetzt)     # falsche Signatur wirft\n", ""),
    (RW, "Q14: Bestaetigung verdraengt nichts",
     '    weg = aufraeumen(a, int(cs.konf()["RUECKWEG_ANZAHL"]), behalten={name})\n    _sag(f"[Rückweg] {name} als Stand',
     '    weg = []\n    _sag(f"[Rückweg] {name} als Stand'),
    (RW, "Q14: Neustart bestaetigt nicht", "        with cs.sperre():\n            bestaetigen(name)\n", "        pass\n"),
    (RW, "Q14: Neustart bestaetigt ohne Sperre", "        with cs.sperre():\n            bestaetigen(name)\n", "        if True:\n            bestaetigen(name)\n"),
    (RW, "Q14: Rueckweg ohne Namen nimmt den vorlaeufigen",
     'kandidaten = [d for d in liste if d.get("art") == "update" and not d.get("vorlaeufig")]',
     'kandidaten = [d for d in liste if d.get("art") == "update"]'),
    (META, "Q14: Op sichert endgueltig", "rueckweg.sichern(wer=_angabe(by), vom_dienst=True)", "rueckweg.sichern(wer=_angabe(by))"),
    (META, "Q14: Op sichert ohne Sperre", "                with rueckweg.cs.sperre():\n                    erg = rueckweg.sichern(",
     "                if True:\n                    erg = rueckweg.sichern("),
]


def lauf(wurzel: Path):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run([sys.executable, str(wurzel / "tests/test_rueckweg.py")], capture_output=True,
                       text=True, timeout=600, env=env)
    return p.returncode, p.stdout, p.stderr


def kopie(ziel: Path) -> None:
    shutil.copytree(REPO / "backend", ziel / "backend", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (ziel / "tests").mkdir()
    shutil.copyfile(REPO / "tests/test_rueckweg.py", ziel / "tests/test_rueckweg.py")


def main():
    with tempfile.TemporaryDirectory(prefix="gegen-rueckweg-") as d:
        basis = Path(d) / "basis"
        kopie(basis)
        rc, aus, _ = lauf(basis)
        if rc != 0:
            print(f"ABBRUCH: Basislauf nicht gruen (rc={rc})\n{aus[-800:]}")
            return 2
        print("Basislauf gruen.")
        nicht = 0
        for i, (datei, name, alt, neu) in enumerate(PROBEN):
            w = Path(d) / f"p{i}"
            kopie(w)
            text = (w / datei).read_text(encoding="utf-8")
            for a, n in zip(*((alt, neu) if isinstance(alt, list) else ([alt], [neu]))):
                if text.count(a) != 1:
                    print(f"ABBRUCH: Stelle fuer '{name}' nicht eindeutig ({text.count(a)}x)")
                    return 2
                text = text.replace(a, n)
            (w / datei).write_text(text, encoding="utf-8")
            rc, aus, fehler = lauf(w)
            # Biss = Bilanz UND eine inhaltliche FAIL-Zeile. Ein Absturz (ABGEBROCHEN) zaehlt nicht.
            fails = aus.count("  FAIL ")
            gut = rc == 1 and "ERGEBNIS:" in aus and fails > 0
            nicht += not gut
            print(f"  {'✓' if gut else '✗'} {name}: {'erkannt' if gut else 'NICHT erkannt'} "
                  f"(rc={rc}, {fails} FAIL{', abgebrochen' if 'ABGEBROCHEN' in aus else ''})"
                  + ("" if gut else "\n" + aus[-300:] + "\n" + fehler[-600:]))
            shutil.rmtree(w, ignore_errors=True)
    print(f"\n{len(PROBEN) - nicht}/{len(PROBEN)} erkannt")
    return 1 if nicht else 0


if __name__ == "__main__":
    sys.exit(main())
