#!/usr/bin/env python3
"""Gegenprobe zu test_rueckweg.py: beisst der Waechter?

Verfaelscht wird eine KOPIE von backend/ samt Waechter in einem Wegwerf-Ordner – der
Arbeitsbaum bleibt unberuehrt. Je Probe genau eine Zusage aus dem Kopf des Waechters.
Exit 0 = jede Verfaelschung erkannt, 1 = mindestens eine nicht, 2 = konnte nicht laufen.

Der Arbeitsbaum wird nur EINMAL am Anfang in eine Momentaufnahme kopiert; danach darf man dort
weiterarbeiten. Proben laufen parallel (GEGEN_RUECKWEG_PARALLEL, Vorgabe 4).
Teillauf: GEGEN_RUECKWEG_NUR=haltedauer,mail (Teile des Probennamens); --liste nennt die Namen.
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
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
RW, UM, META = "backend/broker/rueckweg.py", "backend/update_manager.py", "backend/broker/meta.py"
ZEITGRENZE, VORGABE_PARALLEL = 600, 4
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
     '    vorlaeufig = [d["name"] for d in alle if d.get("vorlaeufig")]\n    fest = [d for d in alle if not d.get("vorlaeufig")]',
     '    vorlaeufig = []\n    fest = list(alle)'),
    (RW, "Q14: alle vorlaeufigen bleiben liegen", "    for n in vorlaeufig[:-1] + alt:", "    for n in [] + alt:"),
    (RW, "Q14: Stand des Dienstes nicht als vorlaeufig vermerkt", '**({"vorlaeufig": True} if vom_dienst else {})})', "})"),
    (RW, "Q14: Bestaetigung ohne Update", "    if not _SHA.match(jetzt) or jetzt == vorher \\\n", "    if False \\\n"),
    (RW, "Q14: Bestaetigung auch rueckwaerts",
     '            or _git("merge-base", "--is-ancestor", vorher, jetzt, still=True).returncode != 0:',
     '            or False:'),
    (RW, "Q14: Bestaetigung ohne Signaturpruefung", "        grund = _signatur_grund(jetzt)     # falsche Signatur wirft\n", "        pass\n"),
    # K1: ohne Code-Schutz kein root-git im Baum des Dienstes (Signatur nur in der Broker-Quelle)
    (RW, "K1: Bestaetigung prueft im Baum des Dienstes (alter Stand)",
     "    if not grund:\n        grund = _signatur_grund(jetzt)     # falsche Signatur wirft\n",
     "    if not grund:\n        cs.signatur_pruefen(PROJECT_ROOT, jetzt)\n"),
    (RW, "K1: Unterscheidung Code-Schutz entfaellt",
     "    if _schutz_an():\n        cs.signatur_pruefen(PROJECT_ROOT, jetzt)\n        return \"\"\n",
     "    if True:\n        cs.signatur_pruefen(PROJECT_ROOT, jetzt)\n        return \"\"\n"),
    (RW, "K1: Broker-Quelle ohne Eigentuemerpruefung",
     "        if not cs.root_privat(p, 0o022):\n            return (f\"ohne Code-Schutz",
     "        if False:\n            return (f\"ohne Code-Schutz"),
    (RW, "K1: fehlender Commit in der Quelle nicht abgefangen",
     ").returncode != 0:\n        return (f\"der Stand {jetzt[:8]} liegt nicht",
     ").returncode != 0 and False:\n        return (f\"der Stand {jetzt[:8]} liegt nicht"),
    (RW, "Q14: Bestaetigung verdraengt nichts",
     '    weg = aufraeumen(a, int(k["RUECKWEG_ANZAHL"]), behalten={name}, halten=halten_s(k))\n    _sag(f"[Rückweg] {name} als Stand',
     '    weg = []\n    _sag(f"[Rückweg] {name} als Stand'),
    (RW, "Q14: Neustart bestaetigt nicht", "        with cs.sperre():\n            bestaetigen(name)\n", "        pass\n"),
    (RW, "Q14: Neustart bestaetigt ohne Sperre", "        with cs.sperre():\n            bestaetigen(name)\n", "        if True:\n            bestaetigen(name)\n"),
    (RW, "Q14: Rueckweg ohne Namen nimmt den vorlaeufigen",
     'kandidaten = [d for d in liste if d.get("art") == "update" and not d.get("vorlaeufig")]',
     'kandidaten = [d for d in liste if d.get("art") == "update"]'),
    (META, "Q14: Op sichert endgueltig", "rueckweg.sichern(wer=_angabe(by), vom_dienst=True)", "rueckweg.sichern(wer=_angabe(by))"),
    (META, "Q14: Op sichert ohne Sperre", "                with rueckweg.cs.sperre():\n                    erg = rueckweg.sichern(",
     "                if True:\n                    erg = rueckweg.sichern("),
    # Mindesthaltedauer und Mail bei gehaeuften Bestaetigungen (offener Rest aus Q14)
    (RW, "Haltedauer: Aufraeumen ignoriert die Frist",
     "fest[:max(0, len(fest) - anzahl)] if _fest_seit(d) < grenze]", "fest[:max(0, len(fest) - anzahl)]]"),
    (RW, "Haltedauer: Bestaetigung zaehlt nicht als fest seit",
     'max(int(d.get("zeit") or 0), int(d.get("bestaetigt") or 0))', 'int(d.get("zeit") or 0)'),
    (CS, "Haltedauer: Vorgabe 0 statt 7 Tage", '"RUECKWEG_HALTEN": "7",', '"RUECKWEG_HALTEN": "0",'),
    (RW, "Haltedauer: Sichern raeumt ohne Frist",
     "behalten={name, *behalten}, halten=halten_s(k))", "behalten={name, *behalten})"),
    (RW, "Haltedauer: Bestaetigen raeumt ohne Frist",
     'behalten={name}, halten=halten_s(k))\n    _sag(f"[Rückweg] {name} als Stand',
     'behalten={name})\n    _sag(f"[Rückweg] {name} als Stand'),
    (RW, "Mail: keine Meldung bei gehaeuften Bestaetigungen", "    if len(tag) > 1:\n", "    if False:\n"),
    (RW, "Mail: schon die erste Bestaetigung meldet", "    if len(tag) > 1:\n", "    if len(tag) > 0:\n"),
    (RW, "Mail: Fenster nicht auf 24 Stunden begrenzt",
     'int(x.get("bestaetigt") or 0) > time.time() - 86400]', 'int(x.get("bestaetigt") or 0) > 0]'),
    (RW, "Mail: falsche Quelle", '    mm.senden("sicherheit",', '    mm.senden("system",'),
    # Abgleich mit GitHub (Befund Q14, A2)
    (RW, "GitHub: Bestaetigung ohne Abgleich", "    grund = _herkunft_grund(jetzt, a)\n", "    grund = ''\n"),
    (RW, "GitHub: Spitze nicht verglichen", "    if spitze != jetzt:\n", "    if False:\n"),
    (RW, "GitHub: ein Stand bestaetigt beliebig oft",
     'frueher = next((x["name"] for x in staende(a) if x.get("nach") == jetzt), "")', 'frueher = ""'),
    (RW, "GitHub: nicht erreichbar zaehlt als bestanden", "    except Fehler as e:\n        return str(e)\n",
     "    except Fehler as e:\n        return ''\n"),
    (RW, "GitHub: Abgleich auch ohne Bezugsquelle uebersprungen", '    if k["QUELLE"] == "lokal":\n', "    if True:\n"),
    (RW, "GitHub: Adresse aus der git-Konfiguration des Dienstes",
     '"ls-remote", "--refs", "--", k["REPO"], ref]', '"ls-remote", "--refs", "--", "origin", ref]'),
    (RW, "GitHub: Abfrage im Baum des Dienstes",
     'umg=cs.git_umgebung(k), cwd="/", timeout=60', 'umg=cs.git_umgebung(k), cwd=PROJECT_ROOT, timeout=60'),
    (RW, "GitHub: Abfrage ohne Broker-Umgebung", 'umg=cs.git_umgebung(k), cwd="/"', 'umg=None, cwd="/"'),
    (RW, "GitHub: Antwort mit mehreren Zeilen genommen", "len(zeilen) != 1 or ", "not zeilen or "),
    (RW, "GitHub: Zweig der Antwort nicht geprueft", " or zeilen[0][1] != ref:", ":"),
    (RW, "Platzmeldung ohne Hinweis auf die Haltedauer", "Tage bleiben immer erhalten (RUECKWEG_HALTEN).", "Tage."),
]




def lauf(wurzel: Path):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    try:
        p = subprocess.run([sys.executable, str(wurzel / "tests/test_rueckweg.py")], capture_output=True,
                           text=True, timeout=ZEITGRENZE, env=env)
    except subprocess.TimeoutExpired:
        return None, "", f"Zeitgrenze {ZEITGRENZE} s ueberschritten"
    return p.returncode, p.stdout, p.stderr


def kopie(quelle: Path, ziel: Path) -> None:
    shutil.copytree(quelle / "backend", ziel / "backend", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (ziel / "tests").mkdir()
    shutil.copyfile(quelle / "tests/test_rueckweg.py", ziel / "tests/test_rueckweg.py")


def auswahl():
    """Teillauf: GEGEN_RUECKWEG_NUR=teil1,teil2 waehlt Proben, deren Name einen Teil enthaelt
    (Gross-/Kleinschreibung egal). Fehlt die Variable, laufen alle. Trifft ein Teil nichts, ist
    das ein Tippfehler und KEIN gruener Teillauf -> None (Exit 2)."""
    roh = os.environ.get("GEGEN_RUECKWEG_NUR", "").strip()
    if not roh:
        return list(range(len(PROBEN)))
    teile = [t.strip().lower() for t in roh.split(",") if t.strip()]
    leer = [t for t in teile if not any(t in p[1].lower() for p in PROBEN)]
    if leer:
        print(f"ABBRUCH: GEGEN_RUECKWEG_NUR trifft keine Probe: {', '.join(leer)} (Namen: --liste)")
        return None
    return [i for i, p in enumerate(PROBEN) if any(t in p[1].lower() for t in teile)]


def parallel():
    """Anzahl gleichzeitiger Laeufe: GEGEN_RUECKWEG_PARALLEL, Vorgabe 4, hoechstens CPU-Zahl.
    Jeder Lauf hat eigene Kopie und eigenes mkdtemp im Waechter – nichts wird geteilt."""
    roh = os.environ.get("GEGEN_RUECKWEG_PARALLEL", "").strip() or str(VORGABE_PARALLEL)
    if not roh.isdigit() or int(roh) < 1:
        print(f"ABBRUCH: GEGEN_RUECKWEG_PARALLEL={roh!r} ist keine Zahl >= 1")
        return None
    return min(int(roh), os.cpu_count() or 1)


def verfaelschen(quelle: Path, i: int) -> dict:
    """Wendet Probe i auf die Momentaufnahme an (nur im Speicher). Liefert {datei: text}
    oder wirft ValueError, wenn eine Stelle nicht genau einmal vorkommt."""
    datei, name, alt, neu = PROBEN[i]
    text = (quelle / datei).read_text(encoding="utf-8")
    for a, n in zip(*((alt, neu) if isinstance(alt, list) else ([alt], [neu]))):
        if text.count(a) != 1:
            raise ValueError(f"Stelle fuer '{name}' nicht eindeutig ({text.count(a)}x)")
        text = text.replace(a, n)
    return {datei: text}


def probe(quelle: Path, d: Path, i: int):
    w = d / f"p{i}"
    try:
        kopie(quelle, w)
        for datei, text in verfaelschen(quelle, i).items():
            (w / datei).write_text(text, encoding="utf-8")
        return lauf(w)
    finally:
        shutil.rmtree(w, ignore_errors=True)


def bewerten(rc, aus):
    # Biss = Bilanz UND eine inhaltliche FAIL-Zeile. Ein Absturz (ABGEBROCHEN) zaehlt nicht.
    fails = aus.count("  FAIL ")
    return rc == 1 and "ERGEBNIS:" in aus and fails > 0, fails


def main():
    if "--liste" in sys.argv[1:]:
        for _, name, _, _ in PROBEN:
            print(name)
        return 0
    nummern, n_par = auswahl(), parallel()
    if nummern is None or n_par is None:
        return 2
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="gegen-rueckweg-") as d:
        d = Path(d)
        # Der Arbeitsbaum wird genau EINMAL gelesen – danach darf man dort wieder arbeiten.
        quelle = d / "quelle"
        kopie(REPO, quelle)
        # Alle Stellen VOR dem langen Lauf pruefen: ein mehrdeutiger Anker bricht sofort ab,
        # nicht nach einer Stunde.
        for i in nummern:
            try:
                verfaelschen(quelle, i)
            except ValueError as e:
                print(f"ABBRUCH: {e}")
                return 2
        print(f"Momentaufnahme steht, Arbeitsbaum frei. {len(nummern)} von {len(PROBEN)} Proben, "
              f"{n_par} parallel.", flush=True)
        ergebnisse, basis_gut, wartend = {}, None, []
        with ThreadPoolExecutor(max_workers=n_par) as pool:
            # Basislauf laeuft im selben Pool mit; ist er rot, wird alles Ausstehende verworfen.
            auftraege = {pool.submit(lauf_basis, quelle, d): None}
            auftraege.update({pool.submit(probe, quelle, d, i): i for i in nummern})
            fertig = 0
            for f in as_completed(auftraege):
                i = auftraege[f]
                try:
                    rc, aus, fehler = f.result()
                except Exception as e:  # Kopieren gescheitert o. ae. – ist kein Biss
                    rc, aus, fehler = None, "", f"{type(e).__name__}: {e}"
                if i is None:
                    basis_gut = rc == 0
                    if not basis_gut:
                        for g in auftraege:
                            g.cancel()
                        print(f"ABBRUCH: Basislauf nicht gruen (rc={rc})\n{aus[-800:]}\n{fehler[-400:]}")
                        return 2
                    print("Basislauf gruen.", flush=True)
                    zeilen, wartend = wartend, []
                else:
                    gut, fails = bewerten(rc, aus)
                    ergebnisse[i] = gut
                    zeilen = [(i, gut, rc, fails, aus, fehler)]
                    # Ohne gruenen Basislauf ist kein Ergebnis deutbar: bis dahin zurueckhalten.
                    if basis_gut is None:
                        wartend += zeilen
                        continue
                for j, gut, rc, fails, aus, fehler in zeilen:
                    fertig += 1
                    print(f"  [{fertig}/{len(nummern)}] {'✓' if gut else '✗'} {PROBEN[j][1]}: "
                          f"{'erkannt' if gut else 'NICHT erkannt'} "
                          f"(rc={rc}, {fails} FAIL{', abgebrochen' if 'ABGEBROCHEN' in aus else ''})"
                          + ("" if gut else "\n" + aus[-300:] + "\n" + fehler[-600:]), flush=True)
    nicht = [PROBEN[i][1] for i in nummern if not ergebnisse.get(i)]
    dauer = int(time.monotonic() - start)
    teil = "" if len(nummern) == len(PROBEN) else f" (Teillauf, {len(PROBEN)} gesamt)"
    print(f"\n{len(nummern) - len(nicht)}/{len(nummern)} erkannt{teil}, {dauer // 60} min {dauer % 60} s")
    for name in nicht:
        print(f"  NICHT erkannt: {name}")
    return 1 if nicht else 0


def lauf_basis(quelle: Path, d: Path):
    w = d / "basis"
    try:
        kopie(quelle, w)
        return lauf(w)
    finally:
        shutil.rmtree(w, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
