#!/usr/bin/env python3
"""Gegenprobe zu tests/test_nft_entwurf.py: beisst der Waechter?

Jede Probe sabotiert eine KOPIE des noetigen Teilbaums; der Waechter laedt sie ueber
JARVIS_NFT_BAUM. Der Arbeitsbaum wird nie angefasst.
Exit 0 = alle Proben beissen, 1 = mindestens eine stumm, 2 = konnte nicht laufen.
"""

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

REPO = Path(__file__).resolve().parent.parent
WAECHTER = REPO / "tests" / "test_nft_entwurf.py"

EG, SG, FW, ST = "backend/egress_guard.py", "backend/sandbox_grenzen.py", \
    "deploy/security/firewall.sh", "start_jarvis_root.sh"
VNC = 'if _vnc_sperre_regeln "$VNC_UIDS" | nft -c -f - && _vnc_sperre_regeln "$VNC_UIDS" | nft -f -; then'
# (Name, Datei, alt, neu)
PROBEN = [
    ("Egress: Entwurf nicht geprueft", EG, 'r = _run([NFT, "-c", "-f", str(entwurf)])', 'r = _run(["/bin/true"])'),
    ("Egress: Ablehnung uebergangen", EG, "        if r.returncode != 0:\n            raise ValueError", "        if False:\n            raise ValueError"),
    ("Egress: schreibt sofort an den Platz der alten", EG, 'entwurf = ziel.with_name(ziel.name + ".neu")', "entwurf = ziel"),
    ("Egress: Entwurf bleibt liegen", EG, "entwurf.unlink(missing_ok=True)", "pass"),
    ("Egress: laeuft nach der Ablehnung weiter", EG, '        return {"ok": False, "error": str(e)[:300], "steps": steps, "status": status()}\n', ""),
    ("Firewall: Entwurf nicht geprueft", FW, "    _nft_regeln_text | nft -c -f - || return 1\n", ""),
    ("Firewall: Ablehnung uebergangen", FW, "nft -c -f - || return 1", "nft -c -f - || true"),
    ("Firewall: --anwenden uebergeht den Fehlschlag", FW,
     'echo "FEHLER: nft lehnt die Regeln ab – der bisherige Filter bleibt." >&2\n            exit 1', ":"),
    ("Firewall: --test uebergeht den Fehlschlag", FW,
     'echo "FEHLER: nft lehnt die Regeln ab – nichts geaendert." >&2\n            exit 1', ":"),
    ("Firewall: --test laesst den Timer stehen", FW,
     '            systemctl stop fw-rollback.timer >/dev/null 2>&1\n            echo "FEHLER', '            echo "FEHLER'),
    ("Desktop-Sperre: Entwurf nicht geprueft", ST, VNC, 'if _vnc_sperre_regeln "$VNC_UIDS" | nft -f -; then'),
    ("Desktop-Sperre: Ablehnung uebergangen", ST, VNC, VNC.replace(" && ", "; ")),
    ("Sandbox-Sperren: Entwurf nicht geprueft", SG, 'for art in (["-c", "-f", "-"], ["-f", "-"]):', 'for art in (["-f", "-"],):'),
    ("Sandbox-Sperren: Ablehnung uebergangen", SG, "        if r.returncode != 0:\n            break\n", ""),
    ("neue Ladestelle ohne Pruefung", "deploy/abgleich_probe.sh", "", "nft -f /etc/neu.nft\n"),
]


def waechter(baum):
    env = dict(os.environ, JARVIS_NFT_BAUM=str(baum), PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run([sys.executable, str(WAECHTER)], env=env, capture_output=True, text=True, timeout=300)
    return p.returncode, sum(1 for z in p.stdout.splitlines() if z.startswith("  FAIL"))


def main():
    tmp = Path(tempfile.mkdtemp(prefix="gegen_nft_"))
    stumm = 0
    try:
        baum = tmp / "baum"
        for p in [REPO / "start_jarvis_root.sh", *(REPO / "backend").rglob("*.py"), *(REPO / "deploy").rglob("*.sh")]:
            z = baum / p.relative_to(REPO)
            z.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, z)
        (baum / "deploy" / "abgleich_probe.sh").write_text("")
        if waechter(baum)[0] != 0:
            print("ABBRUCH: kein gruener Basislauf")
            return 2
        for name, rel, alt, neu in PROBEN:
            datei = baum / rel
            original = datei.read_text(encoding="utf-8")
            if original and original.count(alt) != 1:
                print("ABBRUCH: Anker nicht genau einmal da: %s (%d)" % (name, original.count(alt)))
                return 2
            datei.write_text(original.replace(alt, neu) if original else neu, encoding="utf-8")
            rc, f = waechter(baum)
            datei.write_text(original, encoding="utf-8")
            biss = rc == 1 and f > 0
            stumm += not biss
            print("  %s %s (Exit %d, %d FAIL)" % ("beisst" if biss else "STUMM ", name, rc, f))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("ERGEBNIS: %d/%d beissen" % (len(PROBEN) - stumm, len(PROBEN)))
    return 1 if stumm else 0


if __name__ == "__main__":
    sys.exit(main())
