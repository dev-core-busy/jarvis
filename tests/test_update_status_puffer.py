#!/usr/bin/env python3
"""Waechter: gepufferter Update-Status fuer die Versions-Pille.

Gemeldet 2026-12-07: „die Update-Pille wird nicht mehr zuverlaessig gruen oder
rot“. Ursache: der Browser nahm einen 15 min alten Merker als Antwort und
fragte offene Seiten nur alle 30 min nach – nach Update, DEV-Reset oder Push
blieb die Pille auf dem alten Stand. Jetzt fragt die Seite immer, und
``update_manager.status_gepuffert`` haelt den git-Server fern.

Gemessen mit echtem git an einem Wegwerf-Origin:
  1. Positivkontrolle: aktueller Server, ein Abruf.
  2. Zweiter Aufruf in der Frist: kein Abruf, gleiches Ergebnis.
  3. Neuer Commit im Origin: gepuffert noch alt (gewollt), frisch sofort neu,
     danach liefert auch der Puffer den neuen Stand.
  4. HEAD aendert sich (Update/Reset): Puffer sofort verworfen.
  5. Frist abgelaufen: neuer Abruf.
  6. Fehlschlag wird nicht gepuffert.
  7. Rueckgabe ist eine Kopie (der Endpunkt ergaenzt jarvis_version).
  8. Gleichzeitige Aufrufe: EIN Abruf.
  9. Endpunkt: Seitenaufbau gepuffert, ``frisch`` am Puffer vorbei.

Exit 0 = gruen, 1 = FAIL, 2 = konnte nicht laufen.
"""
from __future__ import annotations

import ast
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GIT = shutil.which("git") or "/usr/bin/git"
OK = FAIL = 0


def check(name, bed, detail=""):
    global OK, FAIL
    if bed:
        OK += 1
        print("  OK   " + name)
    else:
        FAIL += 1
        print("  FAIL " + name + ((" – " + detail) if detail else ""))


def abbruch(grund):
    print("ABBRUCH: " + grund)
    sys.exit(2)


TMP = Path(tempfile.mkdtemp(prefix="waechter-update-puffer-"))
GENV = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null",
            GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@beispiel.de", GIT_COMMITTER_NAME="t",
            GIT_COMMITTER_EMAIL="t@beispiel.de", LC_ALL="C")


def sh(*a, cwd=None):
    return subprocess.run(list(a), cwd=cwd, env=GENV, capture_output=True, text=True)


sys.path.insert(0, str(ROOT))
_cfg = types.ModuleType("backend.config")
_cfg.config = types.SimpleNamespace()
sys.modules.setdefault("backend.config", _cfg)
os.environ.update({k: v for k, v in GENV.items() if k.startswith("GIT_") or k == "LC_ALL"})
from backend import update_manager as um  # noqa: E402

if not hasattr(um, "status_gepuffert"):
    abbruch("update_manager.status_gepuffert fehlt")

# Abrufe zaehlen: jeder Aufruf von check_update ist ein git fetch.
_echt = um.check_update
ABRUFE = [0]


def _zaehlend():
    ABRUFE[0] += 1
    return _echt()


um.check_update = _zaehlend

try:
    origin = TMP / "origin.git"
    sh(GIT, "init", "-q", "--bare", "-b", "master", str(origin))
    arbeit = TMP / "arbeit"
    sh(GIT, "clone", "-q", str(origin), str(arbeit))

    def commit(betreff):
        if sh(GIT, "commit", "-q", "--allow-empty", "-m", betreff, cwd=arbeit).returncode:
            abbruch("Commit gescheitert")
        if sh(GIT, "push", "-q", "origin", "HEAD:master", cwd=arbeit).returncode:
            abbruch("Push ins Test-Origin gescheitert")

    commit("eins")
    server = TMP / "server"
    sh(GIT, "clone", "-q", str(origin), str(server))
    um.PROJECT_ROOT = server
    um.SIGNATUR_ANKER = TMP / "kein_anker"
    if um.code_schutz.gesperrt(server):
        abbruch("Pruefstand gilt als code-geschuetzt – Abruf liefe ueber den Broker")

    # ─── 1. Positivkontrolle ────────────────────────────────────────────────
    r = um.status_gepuffert()
    if not (r.get("ok") and r.get("has_update") is False and ABRUFE[0] == 1):
        abbruch("Pruefstand stellt 'aktuell, ein Abruf' nicht her: %s / %d" % (str(r)[:200], ABRUFE[0]))
    check("Positivkontrolle: aktueller Server, genau ein Abruf", True)

    # ─── 2. In der Frist aus dem Puffer ─────────────────────────────────────
    r2 = um.status_gepuffert()
    check("zweiter Aufruf in der Frist: kein git fetch", ABRUFE[0] == 1, "Abrufe %d" % ABRUFE[0])
    check("... gleiches Ergebnis", r2.get("ok") and r2.get("has_update") is False, str(r2)[:200])

    # ─── 3. Neuer Commit im Origin ──────────────────────────────────────────
    commit("zwei")
    r3 = um.status_gepuffert()
    check("neuer Commit, gepuffert: noch kein Abruf (Frist laeuft)", ABRUFE[0] == 1, "Abrufe %d" % ABRUFE[0])
    r4 = um.status_gepuffert(0)
    check("frisch: holt am Puffer vorbei", ABRUFE[0] == 2, "Abrufe %d" % ABRUFE[0])
    check("frisch: meldet das Update sofort", r4.get("has_update") is True and r4.get("commits_behind") == 1,
          str(r4)[:200])
    r5 = um.status_gepuffert()
    check("danach liefert auch der Puffer den neuen Stand (ohne Abruf)",
          ABRUFE[0] == 2 and r5.get("has_update") is True, "Abrufe %d, %s" % (ABRUFE[0], str(r5)[:120]))

    # ─── 4. HEAD aendert sich (Update eingespielt / Reset) ──────────────────
    if sh(GIT, "merge", "-q", "--ff-only", "origin/master", cwd=server).returncode:
        abbruch("Vorspulen des Servers gescheitert")
    r6 = um.status_gepuffert()
    check("neuer HEAD: Puffer verworfen, neu geholt", ABRUFE[0] == 3, "Abrufe %d" % ABRUFE[0])
    check("neuer HEAD: Pille wird gruen (kein Update mehr)",
          r6.get("ok") is True and r6.get("has_update") is False, str(r6)[:200])

    # ─── 5. Frist abgelaufen ────────────────────────────────────────────────
    time.sleep(0.2)
    um.status_gepuffert(0.05)
    check("abgelaufene Frist: neuer Abruf", ABRUFE[0] == 4, "Abrufe %d" % ABRUFE[0])

    # ─── 6. Fehlschlag wird nicht gepuffert ─────────────────────────────────
    sh(GIT, "remote", "set-url", "origin", str(TMP / "gibt-es-nicht.git"), cwd=server)
    rf = um.status_gepuffert(0)
    check("Positivkontrolle Fehlschlag: Abruf scheitert", rf.get("ok") is False, str(rf)[:200])
    sh(GIT, "remote", "set-url", "origin", str(origin), cwd=server)
    vor = ABRUFE[0]
    rg = um.status_gepuffert()
    check("nach Fehlschlag: naechster Aufruf holt neu statt den Fehler zu wiederholen",
          ABRUFE[0] == vor + 1 and rg.get("ok") is True, "Abrufe %d->%d, %s" % (vor, ABRUFE[0], str(rg)[:120]))

    # ─── 7. Kopie ───────────────────────────────────────────────────────────
    rg["jarvis_version"] = "verfaelscht"
    rh = um.status_gepuffert()
    check("Rueckgabe des Abrufs ist eine Kopie (Ergaenzung des Endpunkts landet nicht im Puffer)",
          "jarvis_version" not in rh, str(rh)[:200])
    rh["jarvis_version"] = "verfaelscht"
    ri = um.status_gepuffert()
    check("Rueckgabe aus dem Puffer ist ebenfalls eine Kopie", "jarvis_version" not in ri, str(ri)[:200])

    # ─── 8. Gleichzeitige Aufrufe ───────────────────────────────────────────
    um._puffer.clear()
    vor = ABRUFE[0]
    start = threading.Barrier(6)
    ergebnisse = []

    def seite():
        start.wait()
        ergebnisse.append(um.status_gepuffert())

    fs = [threading.Thread(target=seite) for _ in range(6)]
    for t in fs:
        t.start()
    for t in fs:
        t.join(60)
    check("Positivkontrolle: alle sechs Seiten bekommen eine Antwort",
          len(ergebnisse) == 6 and all(e.get("ok") for e in ergebnisse), str(len(ergebnisse)))
    check("sechs gleichzeitige Seiten: EIN git fetch", ABRUFE[0] == vor + 1, "Abrufe %d" % (ABRUFE[0] - vor))

    # ─── 9. Endpunkt ────────────────────────────────────────────────────────
    baum = ast.parse((ROOT / "backend" / "main.py").read_text(encoding="utf-8"))
    fn = next((n for n in ast.walk(baum) if isinstance(n, ast.AsyncFunctionDef) and n.name == "update_status"), None)
    if fn is None:
        abbruch("update_status in main.py nicht gefunden")
    namen = {n.attr if isinstance(n, ast.Attribute) else getattr(n, "id", "")
             for n in ast.walk(fn) if isinstance(n, (ast.Name, ast.Attribute))}
    check("Endpunkt hat den Parameter 'frisch'", any(a.arg == "frisch" for a in fn.args.args))
    check("Endpunkt geht ueber den Puffer", "status_gepuffert" in namen, str(sorted(namen))[:200])
    check("Endpunkt ruft check_update nicht direkt", "check_update" not in namen)
    aufrufe = [c for c in ast.walk(fn) if isinstance(c, ast.Call)
               and any(isinstance(a, ast.Name) and a.id == "status_gepuffert" for a in c.args)]
    frisch_null = bool(aufrufe) and any(
        isinstance(a, ast.IfExp) and isinstance(a.body, ast.Constant) and a.body.value == 0
        and isinstance(a.test, ast.Name) and a.test.id == "frisch"
        for c in aufrufe for a in c.args)
    check("frisch -> Frist 0 (am Puffer vorbei)", frisch_null, ast.unparse(fn)[:300])
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print("\n%d OK, %d FAIL" % (OK, FAIL))
sys.exit(1 if FAIL else 0)
