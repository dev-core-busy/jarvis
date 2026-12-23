#!/usr/bin/env python3
"""Gegenprobe zu test_debian_version.py und test_debian_version_ui.js: beissen sie?

Verfaelscht werden KOPIEN (JARVIS_*_PRUEFLING), nie Repo-Dateien.
Teillauf: GEGEN_DV_NUR=<Teil des Probennamens>.
Exit 0 = jede Verfaelschung erkannt, 1 = mindestens eine nicht, 2 = konnte nicht laufen.
"""
# Schreibschutz: kein Zurueckschreiben ueber fremde Aenderungen (Pflicht fuer
# jeden Harness). Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PY, UI = [sys.executable, str(REPO / "tests/test_debian_version.py")], ["node", str(REPO / "tests/test_debian_version_ui.js")]
D = {"dv": (REPO / "backend/broker/debian_version.py", "JARVIS_DEBIANVERSION_PRUEFLING", PY),
     "meta": (REPO / "backend/broker/meta.py", "JARVIS_META_PRUEFLING", PY),
     "main": (REPO / "backend/main.py", "JARVIS_MAIN_PRUEFLING", PY),
     "ui": (REPO / "frontend/js/debian_version.js", "JARVIS_DVUI_PRUEFLING", UI)}
PROBEN = [
    ("dv", "naechste Version ist die laufende", "int(nr) == haupt + 1", "int(nr) >= haupt + 1"),
    ("dv", "Codename ungeprueft", 're.fullmatch(r"[a-z]{2,30}", z.get("series") or "")', 'z.get("series")'),
    ("dv", "Suite nur am Anfang verglichen", 're.escape(alt) + r"([-/].*)?"', 're.escape(alt) + r"(.*)?"'),
    ("dv", "abgeschaltete Quellen zaehlen", 'if (_wert(felder, "enabled") or ["yes"])[0].lower() in ("no", "false", "0"):', "if False:"),
    ("dv", "Quelltext-Abschnitte zaehlen", 'if "deb" not in (_wert(felder, "types") or ["deb"]):', "if False:"),
    ("dv", "Fortsetzungszeilen uebersehen", '" ".join([zeilen[0].split(":", 1)[1]] + zeilen[1:]).split()', 'zeilen[0].split(":", 1)[1].split()'),
    ("dv", "Optionen der Quellzeile fallen weg", '"deb %s%s %s%s" % (m.group(1) or "",', '"deb %s%s %s%s" % ("",'),
    ("dv", "Sonderzeichen im Dateinamen nicht umgesetzt", """'\\\\|{}[]<>"^~_=!@#$%^&*'""", "''"),
    ("dv", "Zugangsdaten in der Antwort", 'return re.sub(r"//[^/@]*@", "//", uri)[:200]', "return uri[:200]"),
    ("dv", "Paketlisten werden mitgeladen", '    aus = []\n    for a in sorted(arten):', '    aus = []\n    for a in ():'),
    ("dv", "zusaetzliche Listenarten bleiben an", 'arten |= set(re.findall(r"^Acquire::IndexTargets::deb::([A-Za-z0-9-]+)", r.stdout or "", re.M))', "pass"),
    ("dv", "Wegwerf-Ordner bleibt liegen", "    finally:\n        shutil.rmtree(tmp, ignore_errors=True)", "    finally:\n        pass"),
    ("dv", "arbeitet ausserhalb des Wegwerf-Ordners", "Dir::Cache={tmp / 'cache'}", "Dir::Cache={tmp.parent / 'cache'}"),
    ("dv", "fehlende Quelle gilt als da", '"ok": bool(datei), **kopf', '"ok": True, **kopf'),
    ("dv", "Netzfehler wird als 'bietet nicht an' gemeldet", '"unklar" if probe["netzfehler"] else "offen", werte,', '"offen", werte,'),
    ("dv", "keine Quelle gefunden gilt als ok", '    if not q:\n        return _punkt("quellen", "unklar", werte)\n', ""),
    ("dv", "Suite testing wird uebersehen", 'if any(q.get("suite_kopf") == "testing" for q in kopf):', "if False:"),
    ("dv", "Version nur als Anfang verglichen", '(q.get("version") or "").split(".")[0] == str(naechste["haupt"])', '(q.get("version") or "").startswith(str(naechste["haupt"]))'),
    ("dv", "fremde Quelle bestimmt das Erscheinen", '\n            and q.get("origin") == "Debian"]', "]"),
    ("dv", "geplantes Datum genuegt", "if tag and tag <= (heute or date.today()):", "if tag:"),
    ("dv", "Netz weg heisst 'noch nicht erschienen'", '"unklar" if probe["netzfehler"] and not kopf and not tag else "offen"', '"offen"'),
    ("dv", "veraltete Paketliste gilt als aktuell", "if fehler or alter > INDEX_MAX_TAGE:", "if fehler:"),
    ("dv", "gescheiterter Trockenlauf gilt als 'keine Updates'", "if fehler or alter > INDEX_MAX_TAGE:", "if alter > INDEX_MAX_TAGE:"),
    ("dv", "zurueckgehaltene Updates zaehlen nicht", 'len(plan["pakete"]) + len(plan["zurueckgehalten"])', 'len(plan["pakete"])'),
    ("dv", "halbe Installation uebersehen", 'bool((audit.stdout or "").strip()) or audit.returncode != 0', "audit.returncode != 0"),
    ("dv", "Paketverwaltung: Abfragefehler uebersehen", "if halt.returncode != 0 or audit.returncode in (124, 127):", "if False:"),
    ("dv", "Platz: Reserve vergessen", "math.ceil(kb / 1048576 / 2) + RESERVE_GB", "math.ceil(kb / 1048576 / 2)"),
    ("dv", "Platz: Messfehler gilt als genug", "if r.returncode != 0 or not kb:", "if False:"),
    ("dv", "alte Kernel als fremde Programme", "if m and not _ALTE_KERNEL.match(m.group(1)):", "if m:"),
    ("dv", "fremde Programme gelten als geklaert", '"hinweis" if namen else "ok"', '"ok"'),
    ("dv", "Python-Pakete immer passend", '"ok" if ist == ziel else "offen"', '"ok"'),
    ("dv", "unbekanntes Python gilt als passend", '    if not ziel or not ist:\n        return _punkt("python", "unklar", {"ist": ist, "ziel": ziel})\n', ""),
    ("dv", "Prozessormerkmal als Teilstring", "if f not in m.group(1).split()]", "if f not in m.group(1)]"),
    ("dv", "Snapshot gilt als erledigt", '_punkt("snapshot", "hinweis", {"platten"', '_punkt("snapshot", "ok", {"platten"'),
    ("dv", "CD-Laufwerk als Festplatte", r'r"^(sd|vd|xvd|nvme)"', r'r"^(sd|vd|xvd|nvme|sr)"'),
    ("dv", "nicht messbar gilt als bereit", 'p["stand"] in ("ok", "hinweis")', 'p["stand"] in ("ok", "hinweis", "unklar")'),
    ("dv", "Hinweise halten fuer immer auf", 'p["stand"] in ("ok", "hinweis")', 'p["stand"] == "ok"'),
    ("dv", "Knopf frei, obwohl nichts gebaut ist", "bool(UPGRADE_GEBAUT and bereit)", "bool(bereit)"),
    ("dv", "Knopf frei, obwohl Punkte offen sind", "bool(UPGRADE_GEBAUT and bereit)", "bool(UPGRADE_GEBAUT)"),
    ("dv", "Jarvis gilt ungeprueft als erprobt", '"ok" if n["haupt"] in ERPROBT else "offen"', '"ok"'),
    ("dv", "ausstehender Neustart uebersehen", '"offen" if pq._p(NEUSTART).exists() else "ok"', '"ok"'),
    ("dv", "ein Punkt wirft alle um", '        return _punkt(name, "unklar")\n', "        raise\n"),
    ("dv", "geworfener Punkt gilt als ok", '        return _punkt(name, "unklar")\n', '        return _punkt(name, "ok")\n'),
    ("dv", "zwei Laeufe gleichzeitig", '    if not _sperre.acquire(blocking=False):\n', "    if False:\n"),
    ("dv", "kein Mindestabstand", 'if _letzte and time.time() - _letzte["zeit"] < MIN_ABSTAND_S:', "if False:"),
    ("dv", "schreibender Befehl", '["apt-mark", "showhold"]', '["apt-mark", "unhold", "x"]'),
    ("meta", "Pruefung ohne Audit", 'erg = debian_version.pruefen()\n        policy.audit(', 'erg = debian_version.pruefen()\n        (lambda *a, **k: None)('),
    ("meta", "Angaben des Aufrufers erreichen das Modul", "erg = debian_version.pruefen()", "erg = debian_version.pruefen(args)"),
    ("main", "Pruefen reicht den Rumpf durch", '"broker.debian_pruefen", {}, user=user', '"broker.debian_pruefen", {"r": 1}, user=user'),
    ("main", "Pruefen ohne Admin-Schranke", "async def broker_debian_pruefen(request: Request, user: str = Depends(require_local_auth)):",
     "async def broker_debian_pruefen(request: Request, user: str = Depends(require_auth)):"),
    ("main", "Status ohne Admin-Schranke", "async def broker_debian_status(request: Request, user: str = Depends(require_local_auth)):",
     "async def broker_debian_status(request: Request, user: str = Depends(require_auth)):"),
    ("main", "alter Broker sieht wie ein Ergebnis aus", 'if not res.get("ok") and not res.get("code"):', "if False:"),
    ("ui", "Seite gibt den Knopf selbst frei", "up.disabled = !(d && d.upgrade && d.upgrade.frei);", "up.disabled = !(d && d.upgrade && (d.upgrade.frei || d.upgrade.bereit));"),
    ("ui", "eingestellter Name bleibt aus", "marke = window.jarvisMarke() || marke;", "marke = marke;"),
    ("ui", "Sperrgrund fehlt", "ges.textContent = !n || !up || !up.disabled ? ''", "ges.textContent = true ? ''"),
    ("ui", "falscher Sperrgrund", "d.upgrade && d.upgrade.gebaut ? 'dv.gesperrt_punkte'", "false ? 'dv.gesperrt_punkte'"),
    ("ui", "nicht messbar sieht erfuellt aus", "unklar: 'jv-punkt-aus'", "unklar: 'jv-punkt-ok'"),
    ("ui", "Kopf zaehlt Hinweise als erfuellt", "return p.stand === 'ok'; }).length", "return p.stand !== 'offen'; }).length"),
    ("ui", "Zustand nur als Farbe", "' (' + (T('dv.w_' + p.stand) || p.stand) + '): '", "': '"),
    ("ui", "Namen als Markup", "u.textContent = '– ' + e;", "u.innerHTML = '– ' + e;"),
    ("ui", "Liste fehlt", "(p.liste || []).forEach(", "[].forEach("),
    ("ui", "angekuendigtes Datum fehlt", "key += '_datum';", ""),
    ("ui", "kein drehender Kreis", "k.className = 'jv-pkg-spin';", "k.className = '';"),
    ("ui", "Knopf bleibt nach einem Fehler gesperrt", "if (knopf) knopf.disabled = !(self._stand && self._stand.naechste); });", "});"),
    ("ui", "Fehler sieht wie Erfolg aus", "(art === 'fehler' ? 'fehler' : 'ok')", "'ok'"),
    ("ui", "Kennung wird nicht uebersetzt", "(d && d.code && T('dv.m_' + d.code)) || ", ""),
    ("ui", "jedes Oeffnen verdrahtet erneut", "this._gebunden = true;", ""),
    ("ui", "Sprachwechsel ohne Wirkung", "if (Dv._gezeigt) Dv.zeigen(Dv._stand);", ""),
]


def lauf(befehl, **extra):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **extra)
    p = subprocess.run(befehl, capture_output=True, text=True, timeout=300, env=env)
    return p.returncode, p.stdout


def probe(auftrag):
    ordner, i, (art, name, alt, neu) = auftrag
    datei, var, befehl = D[art]
    kopie = ordner / str(i) / datei.name
    kopie.parent.mkdir()
    kopie.write_text(datei.read_text(encoding="utf-8").replace(alt, neu), encoding="utf-8")
    rc, aus = lauf(befehl, **{var: str(kopie)})
    # Ein Absturz ohne Bilanz ist kein Biss
    return name, rc == 1 and "Ergebnis:" in aus and "  FAIL " in aus, rc, aus.count("  FAIL ")


def main():
    for art, name, alt, neu in PROBEN:
        n = D[art][0].read_text(encoding="utf-8").count(alt)
        if n != 1 or alt == neu:
            print(f"ABBRUCH: Stelle fuer '{name}' nicht eindeutig ({n}x)")
            return 2
    for b in (PY, UI):
        rc, aus = lauf(b)
        if rc != 0:
            print(f"ABBRUCH: Basislauf nicht gruen: {b[-1]} (rc={rc})\n{aus[-600:]}")
            return 2
    print("Beide Basislaeufe gruen.")
    nur = os.environ.get("GEGEN_DV_NUR", "")
    proben = [p for p in PROBEN if nur in p[1]]
    nicht = 0
    with tempfile.TemporaryDirectory() as d, ThreadPoolExecutor(4) as pool:
        for name, gut, rc, fails in pool.map(probe, [(Path(d), i, p) for i, p in enumerate(proben)]):
            nicht += not gut
            print(f"  {'✓' if gut else '✗'} {name}: {'erkannt' if gut else 'NICHT erkannt'} (rc={rc}, {fails} FAIL)")
    print(f"\n{len(proben) - nicht}/{len(proben)} erkannt" + (f" (Teillauf '{nur}')" if nur else ""))
    return 1 if nicht else 0


if __name__ == "__main__":
    sys.exit(main())
