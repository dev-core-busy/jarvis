#!/usr/bin/env python3
"""Live auf DEV: Herkunft an Protokolleintraegen ueber die ECHTEN Startwege.

Befund 2026-11-27: tor.probe (Skript aus einer SSH-Sitzung) stand ohne Adresse
im Audit. Gemessen wird hier mit echtem /proc und echtem logind, ob ein Prozess
unter dem Dienstbenutzer seine Gegenstelle in den Eintrag schreibt – fuer die
drei Wege, auf denen auf dem Server Skripte laufen:

  runuser -u jarvis   (Umgebung bleibt, Sitzung bleibt)
  sudo -u jarvis      (Umgebung weg, Sitzung bleibt)
  systemd-run         (deploy/als_dienst.sh: beides weg, eigene Einheit)

Geschrieben wird NUR in eine Wegwerf-Datei (audit_log.AUDIT_FILE umgelenkt) –
die echten Protokolle bekommen keine Probezeilen.

Aufruf als root auf DEV, aus einer SSH-Sitzung:
    cd /opt/jarvis && PYTHONDONTWRITEBYTECODE=1 python3 tests/live_herkunft_dev.py
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

OK = FAIL = 0
JARVIS = Path("/opt/jarvis")


def pruefe(bed, text):
    global OK, FAIL
    if bed:
        OK += 1
        print("  OK   " + text)
    else:
        FAIL += 1
        print("  FAIL " + text)


if os.geteuid() != 0:
    print("ABBRUCH: als root starten")
    sys.exit(2)
ssh = os.environ.get("SSH_CONNECTION", "").split()
if not ssh:
    print("ABBRUCH: Positivkontrolle – diese Probe muss aus einer SSH-Sitzung laufen")
    sys.exit(2)
ERWARTET = ssh[0]

TMP = Path(tempfile.mkdtemp(prefix="live_herkunft_"))
os.chmod(TMP, 0o777)
SKRIPT = TMP / "probe.py"
SKRIPT.write_text(
    "import json, sys\n"
    "sys.path.insert(0, '/opt/jarvis')\n"
    "from pathlib import Path\n"
    "from backend import audit_log, herkunft\n"
    "audit_log.AUDIT_FILE = Path(sys.argv[1])\n"
    "audit_log.log_tool('live.herkunft', 'shell_execute', {'command': 'probe'}, 1, 1)\n",
    encoding="utf-8")
SKRIPT.chmod(0o644)

WEGE = [
    ("runuser", ["runuser", "-u", "jarvis", "--"], "logind"),
    ("sudo", ["sudo", "-u", "jarvis"], "logind"),
    ("systemd-run", ["systemd-run", "--quiet", "--pipe", "--wait", "--collect",
                     "-p", "User=jarvis", "-p", "WorkingDirectory=/opt/jarvis"], "logind+systemd-run"),
]
py = str(JARVIS / "venv" / "bin" / "python")
for name, vorsatz, beleg in WEGE:
    ziel = TMP / ("audit_%s.jsonl" % name)
    ziel.touch()
    ziel.chmod(0o666)
    r = subprocess.run(vorsatz + ["env", "PYTHONDONTWRITEBYTECODE=1", py, str(SKRIPT), str(ziel)],
                       capture_output=True, text=True, timeout=120, cwd=str(JARVIS))
    zeilen = ziel.read_text().splitlines()
    e = json.loads(zeilen[-1]) if zeilen else {}
    h = e.get("herkunft") or {}
    print("[%s] rc=%d herkunft=%s" % (name, r.returncode, json.dumps(h, ensure_ascii=False)[:300]))
    if r.returncode != 0:
        print("    " + (r.stderr or "").strip()[-300:])
    pruefe(e.get("ip") == ERWARTET, "%s: Gegenstelle %s im Eintrag (ist %r)" % (name, ERWARTET, e.get("ip")))
    pruefe(h.get("beleg") == beleg, "%s: Beleg %s (ist %r)" % (name, beleg, h.get("beleg")))

for p in TMP.iterdir():
    p.unlink()
TMP.rmdir()
print("\nERGEBNIS: %d OK, %d FAIL" % (OK, FAIL))
sys.exit(1 if FAIL else 0)
