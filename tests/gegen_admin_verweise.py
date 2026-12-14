#!/usr/bin/env python3
"""Gegenprobe zu ``test_admin_verweise.py``: beisst der Waechter?

Legt eine KOPIE des Backends an, setzt dort den Stand VOR dem Fix (Befund Q3)
fuer ``_auth_state_lesen``/``_auth_state_schreiben`` bzw. ``Sperre._oeffnen``
ein und laesst den Waechter gegen die Kopie laufen. Jede Probe muss rot werden.
Der Arbeitsbaum wird nie angefasst.

    python3 tests/gegen_admin_verweise.py    Exit 0 = alle Proben beissen
"""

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
TEST = ROOT / "tests" / "test_admin_verweise.py"

ALT_SCHREIBEN = '''def _auth_state_lesen(datei) -> dict:
    with open(datei, encoding="utf-8") as f:
        return json.load(f)


def _auth_state_schreiben(datei, daten: dict) -> None:
    st = os.stat(datei)
    tmp = str(datei) + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, json.dumps(daten, ensure_ascii=False, indent=2).encode("utf-8"))
    finally:
        os.close(fd)
    os.chown(tmp, st.st_uid, st.st_gid)
    os.chmod(tmp, st.st_mode & 0o7777)
    os.replace(tmp, datei)


'''

ALT_SPERRE = '''    def _oeffnen(self):
        datei = self._datei_fn()
        pfad = sperrdatei(datei)
        fd = os.open(pfad, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            if os.geteuid() == 0:
                try:
                    st = os.stat(datei)
                    fs = os.fstat(fd)
                    if (fs.st_uid, fs.st_gid) != (st.st_uid, st.st_gid):
                        os.fchown(fd, st.st_uid, st.st_gid)
                except FileNotFoundError:
                    pass
            fcntl.flock(fd, fcntl.LOCK_EX)
        except Exception:
            os.close(fd)
            raise
        return fd

'''

# Zusaetzlich: nur das Fehlen von O_NOFOLLOW an der Sperrdatei (feinere Probe).
def _ohne_nofollow(s):
    return s.replace("flags = os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK",
                     "flags = os.O_RDWR | os.O_CLOEXEC | os.O_NONBLOCK", 1)


def _ersetzen(s, anfang, ende, neu):
    a = s.find(anfang)
    b = s.find(ende, a + 1)
    if a < 0 or b < 0:
        return None
    return s[:a] + neu + s[b:]


PROBEN = [
    ("admin: Lesen/Schreiben vor dem Fix", "backend/broker/admin.py",
     lambda s: _ersetzen(s, "def _auth_state_lesen(", "def _konto_finden(", ALT_SCHREIBEN)),
    ("admin: Schreiben ohne Ordner-Deskriptor (Pfad)", "backend/broker/admin.py",
     lambda s: s.replace("ofd = pfad_sicher.ordner_oeffnen(p.parent)",
                         "ofd = os.open(str(p.parent), os.O_PATH | os.O_DIRECTORY)", 1)),
    ("Sperre: Oeffnen vor dem Fix", "backend/auth_state_sperre.py",
     lambda s: _ersetzen(s, "    def _oeffnen(self):", "    def __enter__(self):", ALT_SPERRE)),
    ("Sperre: ohne O_NOFOLLOW", "backend/auth_state_sperre.py", _ohne_nofollow),
    ("Sperre: uebergibt auch Vorhandenes", "backend/auth_state_sperre.py",
     lambda s: s.replace("if root and neu:", "if root:", 1)),
]


def lauf(wurzel):
    r = subprocess.run([sys.executable, str(TEST)], capture_output=True, text=True,
                       env={**os.environ, "JARVIS_PRUEF_WURZEL": str(wurzel), "PYTHONDONTWRITEBYTECODE": "1"}, timeout=120)
    return r.returncode, len(re.findall(r"^\s+FAIL ", r.stdout, re.M))


basis_rc, _ = lauf(ROOT)
if basis_rc != 0:
    print(f"ABBRUCH: Basislauf nicht gruen (Exit {basis_rc})", file=sys.stderr)
    sys.exit(2)
print("Basislauf gruen")

gebissen = 0
for name, rel, fn in PROBEN:
    tmp = Path(tempfile.mkdtemp(prefix="gegen_admin_verweise_"))
    try:
        shutil.copytree(ROOT / "backend", tmp / "backend",
                        ignore=shutil.ignore_patterns("__pycache__"))
        ziel = tmp / rel
        alt = ziel.read_text(encoding="utf-8")
        neu = fn(alt)
        if not neu or neu == alt:
            print(f"  ?? {name}: Eingriff greift nicht (Probe veraltet)")
            continue
        ziel.write_text(neu, encoding="utf-8")
        rc, fails = lauf(tmp)
        biss = rc == 1 and fails > 0
        gebissen += biss
        print(f"  {'BISS' if biss else 'KEIN BISS'}  {name}  (Exit {rc}, {fails} FAIL)")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

print(f"\n{gebissen}/{len(PROBEN)} Proben beissen")
sys.exit(0 if gebissen == len(PROBEN) else 1)
