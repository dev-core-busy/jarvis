#!/usr/bin/env python3
"""Gegenproben zu test_wissensquellen_ui.js und test_sql_vorauswahl.py.

Jede Probe nimmt GENAU EINE Zusage des Umbaus "Wissensquellen" (2026-12-13)
weg und misst, ob der zustaendige Waechter mit Exit 1 UND einer FAIL-Zeile
antwortet. Exit 2 oder ein Absturz zaehlen NICHT als Biss (Register: eine
Sabotage, die den Waechter abstuerzen laesst, hat nicht gebissen).

Sabotiert wird eine KOPIE: Waechter, tests/lib, frontend und backend liegen in
einem Wegwerf-Verzeichnis (node_modules als Verweis), der echte Arbeitsbaum
wird nie beschrieben – ein parallel laufender Sammellauf oder Deploy sieht nie
eine Sabotage, und nach einem kill -9 bleibt im Repo nichts zurueck. Ohne
gruenen Basislauf auf der Kopie ist keine Probe deutbar (Exit 2).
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
UI = "tests/test_wissensquellen_ui.js"
BACK = "tests/test_sql_vorauswahl.py"
WAECHTER = (UI, BACK)

# (Name, Datei, alt, neu, Waechter)
PROBEN = [
    ("Aussenklick ohne composedPath (Alle/Keine schliessen das Fenster)",
     "frontend/js/wissensquellen.js",
     "            if (pfad.indexOf(wrap) >= 0 || wrap.contains(e.target)) return;\n",
     "            if (wrap.contains(e.target)) return;\n", UI),
    ("Aussenklick schliesst gar nicht mehr",
     "frontend/js/wissensquellen.js",
     "            if (pfad.indexOf(wrap) >= 0 || wrap.contains(e.target)) return;\n            closeP();\n",
     "            if (pfad.indexOf(wrap) >= 0 || wrap.contains(e.target)) return;\n", UI),
    ("Escape schliesst nicht",
     "frontend/js/wissensquellen.js",
     "            if (e.key === 'Escape' && !panel.hidden) { closeP(); btn.focus(); }\n",
     "", UI),
    ("Abzeichen ohne SQL-Teil",
     "frontend/js/wissensquellen.js",
     "                    teile.push(t('wq.sql_badge', '{n} SQL').replace('{n}', String(s.an)));\n",
     "", UI),
    # Review 2026-12-18: vor der Auskunft (und wenn sie haengt) bleibt der Abschnitt verborgen
    ("SQL-Bedienelement sichtbar, bevor die Auskunft da ist",
     "frontend/js/sqlschemafilter.js",
     "        wrap.hidden = true;      // erst nach der Auskunft sichtbar\n",
     "        wrap.hidden = false;\n", UI),
    ("SQL-Abschnitt immer sichtbar (auch ohne Freigabe)",
     "frontend/js/wissensquellen.js",
     "            sqlSect.hidden = !sqlSichtbar;\n",
     "            sqlSect.hidden = false;\n", UI),
    ("Teilauswahl ohne Kennzeichnung",
     "frontend/js/wissensquellen.js",
     "            btn.classList.toggle('wq-teilweise', teilweise);\n",
     "", UI),
    ("eingebettete Gruppenliste bleibt verborgen",
     "frontend/js/kbgroupfilter.js",
     "        panel.hidden = !eingebettet;\n",
     "        panel.hidden = true;\n", UI),
    ("eingebettet: Gruppen-Klick schliesst die eigene Liste",
     "frontend/js/kbgroupfilter.js",
     "        function closeP() { if (eingebettet) return; panel.hidden = true;",
     "        function closeP() { panel.hidden = true;", UI),
    ("Modellwahl wieder ab EINEM Profil (nurAbZwei wirkungslos)",
     "frontend/js/profile_switcher.js",
     "st.profiles.length >= (opts.nurAbZwei ? 2 : 1)",
     "st.profiles.length >= 1", UI),
    ("nurAbZwei gilt auch ohne Option (andere Seiten verlieren die Wahl)",
     "frontend/js/profile_switcher.js",
     "st.profiles.length >= (opts.nurAbZwei ? 2 : 1)",
     "st.profiles.length >= 2", UI),
    ("chat.js baut wieder zwei Knoepfe",
     "frontend/js/chat.js",
     "window.Wissensquellen.mount({ anchor: slot, direction: 'up', key: 'chat' })",
     "{ kb: window.KbGroupFilter.mount({ anchor: slot, direction: 'up', key: 'chat' }), sql: null }",
     UI),
    ("chat.js ohne nurAbZwei",
     "frontend/js/chat.js",
     "nurAbZwei: true",
     "nurAbZwei: false", UI),
    ("wissensquellen.js nicht eingebunden",
     "frontend/chat.html",
     '<script src="/static/js/wissensquellen.js',
     '<script data-weg="/static/js/wissensquellen.js', UI),
    # ── Backend
    ("Vorauswahl schreibt die leere Liste statt zu loeschen",
     "backend/chat_sessions.py",
     "            if sauber:\n                ud.mkdir(parents=True, exist_ok=True)\n                p.write_text(json.dumps({\"an\": sauber}",
     "            if True:\n                ud.mkdir(parents=True, exist_ok=True)\n                p.write_text(json.dumps({\"an\": sauber}", BACK),
    ("Vorauswahl ohne Saeuberung",
     "backend/chat_sessions.py",
     "    sauber = _kb_ids_saeubern(ids)\n    ud = _user_dir(user)\n    p = ud / \"sql_default.json\"\n",
     "    sauber = list(ids or [])\n    ud = _user_dir(user)\n    p = ud / \"sql_default.json\"\n", BACK),
    ("Endpunkt nimmt den Benutzer aus dem Rumpf",
     "backend/main.py",
     '    return JSONResponse({"ok": True, "an": cs.save_sql_default(user, an)})\n',
     '    return JSONResponse({"ok": True, "an": cs.save_sql_default((body or {}).get("user") or user, an)})\n',
     BACK),
    ("Endpunkt ohne Anmeldung",
     "backend/main.py",
     "async def chat_sql_default_save(request: Request, user: str = Depends(require_auth)):",
     "async def chat_sql_default_save(request: Request, user: str = \"gast\"):", BACK),
    ("sql_schemata_set faellt aus der Sitzungsantwort",
     "backend/main.py",
     '                         "sql_schemata_set": isinstance(meta.get("sql_schemata"), list),\n',
     "", BACK),
    ("sql_schemata_set gilt immer als gesetzt",
     "backend/main.py",
     '"sql_schemata_set": isinstance(meta.get("sql_schemata"), list),',
     '"sql_schemata_set": True,', BACK),
]


def bilanz(text: str):
    text = re.sub(r"\x1b\[[0-9;]*m", "", text)
    m = re.search(r"Ergebnis: (\d+) OK, (\d+) FAIL", text)
    return (int(m.group(1)), int(m.group(2))) if m else None


def lauf(kopie: Path, waechter: str) -> tuple[int, str]:
    befehl = ["node"] if waechter.endswith(".js") else [sys.executable, "-I"]
    umg = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run(befehl + [str(kopie / waechter)], capture_output=True, text=True,
                       cwd=str(kopie), timeout=600, env=umg)
    return r.returncode, r.stdout + r.stderr


def kopie_anlegen(ziel: Path) -> None:
    weg = shutil.ignore_patterns("__pycache__", "node_modules", "vendor")
    (ziel / "tests").mkdir(parents=True)
    shutil.copytree(ROOT / "tests" / "lib", ziel / "tests" / "lib", ignore=weg)
    for w in WAECHTER:
        shutil.copyfile(ROOT / w, ziel / w)
    shutil.copytree(ROOT / "frontend", ziel / "frontend", ignore=weg)
    shutil.copytree(ROOT / "backend", ziel / "backend", ignore=weg)
    (ziel / "node_modules").symlink_to(ROOT / "node_modules")


def main() -> int:
    if not (ROOT / "node_modules" / "jsdom").is_dir():
        print("ABBRUCH: node_modules/jsdom fehlt im Repo – die Kopie haette kein jsdom")
        return 2
    fremd = {p[1] for p in PROBEN} - {"frontend/js/wissensquellen.js", "frontend/js/kbgroupfilter.js",
                                       "frontend/js/sqlschemafilter.js",
                                       "frontend/js/profile_switcher.js", "frontend/js/chat.js",
                                       "frontend/chat.html", "backend/chat_sessions.py", "backend/main.py"}
    if fremd:
        print("ABBRUCH: Probe auf unbekannte Datei", fremd)
        return 2
    kopie = Path(tempfile.mkdtemp(prefix="gegen_wissensquellen_"))
    try:
        kopie_anlegen(kopie)
        for w in WAECHTER:
            rc, aus = lauf(kopie, w)
            b = bilanz(aus)
            if rc != 0 or not b or b[1] != 0:
                print("ABBRUCH: Basislauf %s auf der Kopie nicht gruen (rc=%s, %s)\n%s" % (w, rc, b, aus[-800:]))
                return 2
            print("Basislauf %s gruen (%d OK)." % (w, b[0]))
        print()

        beissen = 0
        for name, datei, alt, neu, waechter in PROBEN:
            pfad = kopie / datei
            original = pfad.read_text(encoding="utf-8")
            if original.count(alt) != 1:
                print("  ???  %-62s Anker %dx gefunden" % (name, original.count(alt)))
                continue
            pfad.write_text(original.replace(alt, neu), encoding="utf-8")
            try:
                rc, aus = lauf(kopie, waechter)
            finally:
                pfad.write_text(original, encoding="utf-8")
            b = bilanz(aus)
            if rc == 1 and b and b[1] > 0:
                beissen += 1
                faelle = [re.sub(r"\x1b\[[0-9;]*m", "", z).strip()[:70] for z in aus.splitlines()
                          if "FAIL" in z and "Ergebnis" not in z]
                print("  BISS %-62s %d FAIL  %s" % (name, b[1], faelle[:1]))
            elif rc == 0:
                print("  ZAHN %-62s 0 FAIL – beisst NICHT" % name)
            else:
                print("  ABBR %-62s rc=%s ohne gueltige Bilanz – kein Biss\n%s" % (name, rc, aus[-400:]))
        print("\n%d/%d Proben beissen (sabotiert wurde nur die Kopie)" % (beissen, len(PROBEN)))
        return 0 if beissen == len(PROBEN) else 1
    finally:
        shutil.rmtree(kopie, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
