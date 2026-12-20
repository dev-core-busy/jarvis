#!/usr/bin/env python3
"""Waechter: root-git fuehrt keine Filter-Treiber aus (Befund Q14, Rest von P3).

Zusage: ``code_schutz._git`` und die alte Fassung im Rueckweg (``rueckweg._code_ablegen``)
schalten jeden in der Konfiguration des Baums stehenden Filter-Treiber
(``filter.<name>.clean/smudge/process``) ab – auch aus einer eingebundenen Datei.
Anlass: auf DEV nachgestellt (15.12.2026) – gehoert nur ``.git/config`` dem Dienst und
der Ordner root, lief ein smudge-Filter bei ``git archive`` als root.
Laesst sich die Konfiguration nicht lesen (git nicht startbar, Zeitgrenze), wirft
``treiber_aus`` (fail-closed) – leer hiesse "kein Treiber".

Sandkasten ohne root: der Pruefer gilt als Eigentuemer ("root"). Positivkontrolle: das
nackte git fuehrt den Filter wirklich aus – sonst messen die Pruefungen nichts.
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(os.environ.get("JARVIS_GIT_TREIBER_WURZEL") or Path(__file__).resolve().parent.parent)
OK = FAIL = 0


def check(name, bed, detail=""):
    global OK, FAIL
    if bed:
        OK += 1
        print(f"  OK   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}" + (f" – {detail}" if detail else ""))


def abbruch(grund):
    print(f"ABBRUCH (konnte nicht laufen): {grund}")
    sys.exit(2)


if not shutil.which("git"):
    abbruch("git fehlt")
os.umask(0o022)
TMP = Path(tempfile.mkdtemp(prefix="waechter-git-treiber-"))
REPO = TMP / "opt" / "jarvis"
MARKE = TMP / "MARKE"
KONF = TMP / "broker.conf"
KONF.write_text("CODE_SCHUTZ=an\nREPO=https://github.com/beispiel/jarvis.git\n")
KONF.chmod(0o644)
GENV = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@beispiel.de", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@beispiel.de"}


def git(*a):
    r = subprocess.run(["git", "-C", str(REPO), *a], capture_output=True, text=True, env=dict(os.environ, **GENV))
    if r.returncode != 0:
        abbruch(f"git {' '.join(a)}: {r.stderr[-200:]}")
    return r.stdout.strip()


REPO.mkdir(parents=True)
git("init", "-q", "-b", "master")
(REPO / ".gitattributes").write_text("* filter=boese\n*.txt filter=prozess\n")
(REPO / "a").write_text("x\n")
(REPO / "b.txt").write_text("y\n")
git("add", "-A")
git("commit", "-q", "-m", "a")
STAND = git("rev-parse", "HEAD")
git("config", "filter.boese.smudge", f"touch {MARKE}; cat")
git("config", "filter.boese.clean", "cat")

os.environ.update({"JARVIS_PROJECT_ROOT": str(REPO), "JARVIS_BROKER_KONF": str(KONF),
                   "JARVIS_BROKER_SIGNERS": str(TMP / "keine_signers"), "JARVIS_CODE_SPERRE": str(TMP / "sperre"),
                   "JARVIS_RUECKWEG_ABLAGE": str(TMP / "ablage")})
sys.path.insert(0, str(ROOT))
_cfg = types.ModuleType("backend.config")
_cfg.config = types.SimpleNamespace()
sys.modules.setdefault("backend.config", _cfg)
from backend.broker import code_schutz as cs  # noqa: E402
from backend.broker import rueckweg as R  # noqa: E402

if cs.PROJECT_ROOT != REPO or not str(Path(cs.__file__).resolve()).startswith(str(ROOT.resolve())):
    abbruch(f"Sandkasten nicht wirksam: {cs.PROJECT_ROOT} {cs.__file__}")


def marke_nach(f):
    """Fuehrt f aus und sagt, ob der Filter lief (Marke angelegt)."""
    if MARKE.exists():
        MARKE.unlink()
    try:
        erg = f()
    except Exception as e:  # noqa: BLE001 – ein Wurf ist hier ein Ergebnis, kein Absturz
        erg = e
    return MARKE.exists(), erg


# ── Positivkontrolle: nacktes git fuehrt den Filter aus ─────────────────────
lief, _ = marke_nach(lambda: subprocess.run(["git", *cs.GIT_SICHER, "-C", str(REPO), "archive", "--format=tar",
                                             "HEAD"], capture_output=True, env=dict(cs._GIT_BASIS)))
if not lief:
    abbruch("Positivkontrolle: git archive fuehrt den smudge-Filter nicht aus – die Pruefungen waeren trivial")
print("Positivkontrolle: git archive fuehrt den Filter ohne Abschaltung aus")

print("1. code_schutz._git")
lief, erg = marke_nach(lambda: cs._git("archive", "--format=tar", "HEAD", wurzel=REPO, umg=dict(cs._GIT_BASIS)))
check("archive ueber _git: Filter laeuft nicht", not lief, repr(erg)[:200])
check("… und der Aufruf gelingt", isinstance(erg, subprocess.CompletedProcess) and erg.returncode == 0, repr(erg)[:200])
lief, erg = marke_nach(lambda: cs._git("archive", "--format=tar", "HEAD", umg=dict(cs._GIT_BASIS)))
check("ohne wurzel (Projektwurzel): Filter laeuft nicht", not lief, repr(erg)[:200])
schalter = cs.treiber_aus(REPO)
check("treiber_aus nennt clean, smudge und process des Treibers",
      schalter == ["-c", "filter.boese.clean=", "-c", "filter.boese.smudge=", "-c", "filter.boese.process="], schalter)

print("2. Treiber aus einer eingebundenen Datei und als process")
(TMP / "eingebunden.conf").write_text(f"[filter \"prozess\"]\n\tprocess = sh -c 'touch {MARKE}; exit 1'\n"
                                      f"\tsmudge = sh -c 'touch {MARKE}; cat'\n")
git("config", "include.path", str(TMP / "eingebunden.conf"))
lief, _ = marke_nach(lambda: subprocess.run(["git", *cs.GIT_SICHER, "-C", str(REPO), "archive", "--format=tar",
                                             "HEAD"], capture_output=True, env=dict(cs._GIT_BASIS)))
if not lief:
    abbruch("Positivkontrolle 2: der eingebundene Treiber laeuft ohne Abschaltung nicht")
lief, erg = marke_nach(lambda: cs._git("archive", "--format=tar", "HEAD", wurzel=REPO, umg=dict(cs._GIT_BASIS)))
check("eingebundener Treiber (include.path): laeuft nicht", not lief, repr(erg)[:200])
check("eingebundener Treiber steht in treiber_aus", "filter.prozess.process=" in cs.treiber_aus(REPO), cs.treiber_aus(REPO))

print("3. Alte Fassung im Rueckweg (git archive als root)")
if not R._schutz_an():
    abbruch("Code-Schutz im Sandkasten nicht erkannt – der root-Zweig von _code_ablegen liefe nicht")
cs_umg = cs.git_umgebung
cs.git_umgebung = lambda k=None: dict(cs._GIT_BASIS)
try:
    ziel = TMP / "alt"
    lief, erg = marke_nach(lambda: R._code_ablegen(STAND, ziel))
finally:
    cs.git_umgebung = cs_umg
check("_code_ablegen: Filter laeuft nicht", not lief, repr(erg)[:200])
check("… die alte Fassung liegt vollstaendig da", (ziel / "a").is_file() and (ziel / "b.txt").is_file(), repr(erg)[:200])

print("4. Ohne Treiber")
leer = TMP / "leer"
subprocess.run(["git", "init", "-q", str(leer)], check=True, env=dict(os.environ, **GENV))
check("Baum ohne Treiber: keine Schalter", cs.treiber_aus(leer) == [], cs.treiber_aus(leer))
check("kein Baum: keine Schalter, kein Wurf", cs.treiber_aus(TMP / "gibt-es-nicht") == [])
_run = cs.subprocess.run


def _kein_git(*a, **k):
    raise FileNotFoundError("git")


def _haengt(*a, **k):
    raise subprocess.TimeoutExpired(a[0] if a else "git", 30)


# Fail-closed: eine unlesbare Konfiguration ist NICHT "kein Treiber" – sonst liefe das
# folgende root-git mit den Treibern (z. B. include.path auf eine FIFO, die erst beim
# zweiten Lesen antwortet).
for titel, ersatz in (("git nicht startbar", _kein_git), ("Lesen haengt (Zeitgrenze)", _haengt)):
    cs.subprocess.run = ersatz
    try:
        try:
            erg = cs.treiber_aus(REPO)
        except cs.Fehler as e:
            erg = "FEHLER " + str(e)
        except Exception as e:  # noqa: BLE001
            erg = "WURF " + repr(e)
    finally:
        cs.subprocess.run = _run
    check(f"{titel}: treiber_aus wirft Fehler statt leerer Schalter (fail-closed)",
          isinstance(erg, str) and erg.startswith("FEHLER "), erg)
    cs.subprocess.run = ersatz
    try:
        try:
            erg = cs._git("archive", "--format=tar", "HEAD", wurzel=REPO, umg=dict(cs._GIT_BASIS))
        except cs.Fehler as e:
            erg = "FEHLER " + str(e)
        except Exception as e:  # noqa: BLE001
            erg = "WURF " + repr(e)
    finally:
        cs.subprocess.run = _run
    check(f"{titel}: _git laeuft nicht weiter", isinstance(erg, str) and erg.startswith("FEHLER "), erg)

shutil.rmtree(TMP, ignore_errors=True)
print(f"\nERGEBNIS: {OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
