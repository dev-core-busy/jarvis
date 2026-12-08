#!/usr/bin/env python3
"""Gegenprobe zu tests/test_herkunft.py.

Jede Probe sabotiert eine KOPIE von backend/ (Wegwerf-Verzeichnis, zusammen mit
einer Kopie des Waechters) und laesst den Waechter dort laufen – der Waechter
rechnet REPO aus seinem eigenen Ort. Die Repo-Dateien werden nie angefasst.

Erwartet je Probe: Exit 1 mit mindestens einem FAIL, nie Exit 2.
Vorab muss der Basislauf gegen die unveraenderte Kopie gruen sein.

Exit 0 = alle Proben beissen, 1 = mindestens eine stumm, 2 = konnte nicht laufen.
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

REPO = Path(__file__).resolve().parent.parent
WAECHTER = REPO / "tests" / "test_herkunft.py"
HK = "backend/herkunft.py"

# (Name, Datei relativ zum Repo, alt, neu, erwartete Trefferzahl von 'alt')
PROBEN = [
    ("Audit ohne Herkunft", "backend/audit_log.py", "        herkunft.ergaenzen(entry)\n", "        pass\n", 1),
    ("Aktivitaet ohne Adresse", "backend/aktivitaet.py", '            d["ip"] = h["ip"]\n', "            pass\n", 1),
    ("Aktivitaet ueberschreibt Adresse", "backend/aktivitaet.py", '        if not d.get("ip") and h["ip"]:',
     '        if h["ip"]:', 1),
    ("Token-Erfassung ohne Adresse", "backend/token_verbrauch.py", '        zeile["ip"] = h["ip"]\n', "        pass\n", 1),
    ("Verstoss ohne Herkunft", "backend/security_guard.py", "    _herkunft(entry)\n", "", 1),
    ("Vorfall ohne Herkunft", "backend/security_guard.py", "    _herkunft(incident)\n", "", 1),
    ("Guard-Helfer wirkungslos", "backend/security_guard.py", "        herkunft.ergaenzen(eintrag)\n", "        pass\n", 1),
    ("Sicherheitsprotokoll ohne Herkunft", "backend/sicherheits_log.py",
     "        herkunft.ergaenzen(eintrag)\n", "        pass\n", 1),
    ("logind-Gegenstelle ignoriert", HK, '        if lg.get("Remote") == "yes" and lg.get("RemoteHost"):',
     "        if False:", 1),
    ("systemd-run nicht verfolgt", HK, "    if m and tiefe == 0:", "    if False:", 1),
    ("systemd-run-PID ungeprueft", HK, '        if frueher and _lesen(aufrufer, "comm").strip() == "systemd-run":',
     "        if frueher:", 1),
    ("Umgebung als Beleg ausgegeben", HK, '        h["beleg"] = "umgebung"', '        h["beleg"] = "logind"', 1),
    ("Werte nicht neutralisiert", HK, '    return _ERLAUBT.sub("_", str(v if v is not None else "").strip())[:_MAX_WERT]',
     '    return str(v if v is not None else "").strip()[:_MAX_WERT]', 1),
    ("Zwischenspeicher ohne Startzeit", HK, "    schluessel = (pid, _startzeit(pid))", '    schluessel = (pid, "")', 1),
    ("Anfrage-Kontext ignoriert", HK, '    if k.get("ip"):\n', "    if False:\n", 1),
    ("uebergebene Adresse ueberschrieben", HK, "    if not ziel.get(ip_feld):", "    if True:", 1),
    ("Dienst nicht als Dienst erkannt", HK, "    if pfad == DIENST_CGROUP:",
     '    if pfad == "/system.slice/x.service":', 1),
    # Befund Mythos 5.2, N8: Benutzer-Einheit gleichen Namens
    ("Dienst am letzten Pfadteil erkannt", HK, "    if pfad == DIENST_CGROUP:",
     '    if h["einheit"] == "jarvis.service":', 1),
    # Befund Mythos 5.2, N8 (zweiter Teil): Sitzung/systemd-run am letzten Pfadteil
    ("Sitzung am letzten Pfadteil erkannt", HK, "    m = _SITZUNG.match(pfad)\n",
     '    m = re.match(r"^()session-([A-Za-z0-9]+)\\.scope$", h["einheit"])\n', 1),
    ("systemd-run am letzten Pfadteil erkannt", HK, "    m = _SYSTEMD_RUN.match(pfad)\n",
     '    m = re.match(r"^run-p(\\d+)-i\\d+\\.service$", h["einheit"])\n', 1),
    ("systemd-run-Startzeit ungeprueft", HK, '        if frueher and _lesen(aufrufer, "comm")',
     '        if _lesen(aufrufer, "comm")', 1),
    ("User-Manager nicht angezeigt", HK, '        h["manager"] = _wert(mg.group(1))\n', "        pass\n", 1),
    ("Zugriffsprotokoll ohne Herkunft", "backend/zugriffs_log.py", "        herkunft.ergaenzen(e)\n", "        pass\n", 1),
    ("Broker vor Zulassung mit loginctl", "backend/broker/daemon.py", "        if not voll:\n", "        if False:\n", 1),
    ("Broker ohne Gegenstelle", "backend/broker/daemon.py",
     "        t = herkunft.kurz(herkunft.prozess(pid))\n", '        t = ""\n', 1),
]


def lauf(wurzel: Path) -> tuple[int, int, str]:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    env.pop("SSH_CONNECTION", None)
    p = subprocess.run([sys.executable, str(wurzel / "tests" / "test_herkunft.py")],
                       env=env, capture_output=True, text=True, timeout=180, cwd=str(wurzel))
    return p.returncode, len(re.findall(r"^\s*FAIL ", p.stdout, re.M)), p.stdout + p.stderr


def main() -> int:
    if not WAECHTER.is_file():
        print("ABBRUCH: Waechter fehlt")
        return 2
    tmp = Path(tempfile.mkdtemp(prefix="gegen_herkunft_"))
    try:
        (tmp / "tests").mkdir()
        shutil.copy2(WAECHTER, tmp / "tests" / WAECHTER.name)
        shutil.copytree(REPO / "backend", tmp / "backend",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        original = {}
        for _, datei, alt, _, soll in PROBEN:
            text = original.setdefault(datei, (REPO / datei).read_text(encoding="utf-8"))
            n = text.count(alt)
            if n != soll:
                print("ABBRUCH: Anker in %s %dx gefunden (erwartet %d): %r" % (datei, n, soll, alt[:70]))
                return 2
        rc, fails, aus = lauf(tmp)
        if rc != 0 or fails:
            print("ABBRUCH: Basislauf nicht gruen (Exit %d, %d FAIL)\n%s" % (rc, fails, aus[-1500:]))
            return 2
        print("Basislauf gruen")
        stumm = 0
        for name, datei, alt, neu, _ in PROBEN:
            ziel = tmp / datei
            ziel.write_text(original[datei].replace(alt, neu), encoding="utf-8")
            try:
                rc, fails, aus = lauf(tmp)
            finally:
                ziel.write_text(original[datei], encoding="utf-8")
            if rc == 1 and fails:
                print("  BEISST  %-40s %d FAIL" % (name, fails))
            else:
                stumm += 1
                print("  STUMM   %-40s Exit %d, %d FAIL" % (name, rc, fails))
                print("          " + "\n          ".join(aus.strip().splitlines()[-4:]))
        print("\nERGEBNIS: %d/%d Proben beissen" % (len(PROBEN) - stumm, len(PROBEN)))
        return 1 if stumm else 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
