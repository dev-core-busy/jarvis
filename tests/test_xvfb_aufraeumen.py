#!/usr/bin/env python3
"""Waechter: der VNC-Watcher raeumt NUR das eigene Fallback-Display :10 ab.

Anlass (Testsystem aus der ISO, 2026-12-08): ``pkill -x Xvfb`` im VNC-Watcher
von start_jarvis_root.sh traf auch den X-Server von lightdm – auf der ISO ist
das ebenfalls ein Xvfb (:0, Xvfb-Wrapper fuer lightdm). Die Desktop-Sitzung von
jarvis starb 6 s nach dem Autologin, ein Prozess ueberlebte SIGTERM, systemd
toetete nach 90 s und session-1.scope blieb "failed" (Zahnrad-Warnung
"Dienste mit Fehler: session-1.scope").

Gemessen wird die WIRKUNG: jede Zeile der Startskripte, die Xvfb per
pkill/killall beendet, laeuft als pgrep gegen zwei echte Attrappen-Prozesse
(Prozessname "Xvfb", Kommandozeile wie lightdm bzw. wie das Fallback-Display).
Fremde Prozesse werden nie beruehrt: pgrep statt pkill, und gezaehlt wird nur
der Schnitt mit den Attrappen-PIDs.

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
SKRIPTE = ["start_jarvis.sh", "start_jarvis_root.sh"]

# Kommandozeilen wie auf dem Server gemessen (ps auf dem ISO-Testsystem)
LIGHTDM_X = "/usr/bin/Xvfb :0 -screen 0 1280x800x24 -nolisten tcp -auth /var/run/lightdm/root/:0"
FALLBACK_X = "Xvfb :10 -screen 0 1280x800x24"

# perl setzt die Kommandozeile ($0) und den Prozessnamen (prctl PR_SET_NAME,
# x86_64-Syscall 157) – so sieht die Attrappe fuer pkill -x UND pkill -f aus
# wie ein echter Xvfb.
_ATTRAPPE = 'my $n="Xvfb"; $0=$ARGV[0]; syscall(157, 15, $n) == 0 or die "prctl"; sleep 120'

fehler = 0


def ok(bed: bool, text: str) -> None:
    global fehler
    print(("  OK   " if bed else "  FAIL ") + text)
    if not bed:
        fehler += 1


def abbruch(text: str) -> None:
    print("  KANN NICHT LAUFEN: " + text)
    sys.exit(2)


def kill_zeilen(text: str) -> list:
    """Befehlszeilen (ohne Kommentar), die Xvfb per pkill/killall beenden."""
    zeilen = []
    for z in text.splitlines():
        code = z.split("#", 1)[0].strip() if not z.lstrip().startswith("#") else ""
        if re.search(r"\b(pkill|killall)\b", code) and "Xvfb" in code:
            zeilen.append(code)
    return zeilen


def attrappe(cmdline: str) -> subprocess.Popen:
    return subprocess.Popen(["perl", "-e", _ATTRAPPE, cmdline],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def getroffen(befehl: str, pids: set) -> set:
    """Fuehrt die Zeile als pgrep aus und liefert die getroffenen Attrappen-PIDs."""
    probe = re.sub(r"\bpkill\b", "pgrep", befehl, count=1)
    probe = re.sub(r"\bkillall\b", "pgrep -x", probe, count=1)
    probe = re.sub(r"\s2>\s*/dev/null", "", probe)
    r = subprocess.run(["bash", "-c", probe], capture_output=True, text=True, timeout=10)
    return {int(p) for p in r.stdout.split() if p.isdigit()} & pids


def main() -> None:
    print("== Waechter: Xvfb-Aufraeumen trifft nur das Fallback-Display :10 ==")
    if not shutil.which("perl") or not shutil.which("pgrep"):
        abbruch("perl oder pgrep fehlt")

    befunde = {}
    for name in SKRIPTE:
        pfad = WURZEL / name
        if not pfad.is_file():
            abbruch(f"{name} fehlt")
        befunde[name] = kill_zeilen(pfad.read_text(encoding="utf-8"))

    # [0] Positivkontrolle: jedes Skript raeumt Xvfb ab (sonst misst der Rest nichts),
    #     und die Attrappen sehen fuer pgrep wirklich wie Xvfb aus.
    for name, zeilen in befunde.items():
        if not zeilen:
            abbruch(f"{name}: keine pkill/killall-Zeile fuer Xvfb gefunden – Watcher umgebaut?")
    a_lightdm, a_fallback = attrappe(LIGHTDM_X), attrappe(FALLBACK_X)
    try:
        time.sleep(0.4)
        pids = {a_lightdm.pid, a_fallback.pid}
        for a, soll in ((a_lightdm, LIGHTDM_X), (a_fallback, FALLBACK_X)):
            try:
                comm = Path(f"/proc/{a.pid}/comm").read_text().strip()
                cmd = Path(f"/proc/{a.pid}/cmdline").read_bytes().replace(b"\0", b" ").decode().strip()
            except OSError:
                abbruch("Attrappe laeuft nicht (perl/prctl auf dieser Architektur?)")
            if comm != "Xvfb" or cmd != soll:
                abbruch(f"Attrappe falsch: comm={comm!r} cmdline={cmd!r}")
        alt = getroffen("pkill -x Xvfb", pids)
        if alt != pids:
            abbruch("Positivkontrolle: 'pkill -x Xvfb' trifft die Attrappen nicht – Sonde misst nichts")
        print("  OK   [0] Positivkontrolle (Attrappen = Xvfb, alter Befehl traefe beide)")

        # [1] Jede Aufraeum-Zeile trifft das Fallback-Display :10 …
        # [2] … und NIE den X-Server von lightdm (:0).
        for name, zeilen in befunde.items():
            for z in zeilen:
                treffer = getroffen(z, pids)
                ok(a_fallback.pid in treffer, f"[1] {name}: '{z}' raeumt Xvfb :10 ab")
                ok(a_lightdm.pid not in treffer, f"[2] {name}: '{z}' laesst lightdms Xvfb :0 stehen")
    finally:
        for a in (a_lightdm, a_fallback):
            a.kill()
            a.wait()

    print(f"== {'GRUEN' if not fehler else f'{fehler} FAIL'} ==")
    sys.exit(1 if fehler else 0)


if __name__ == "__main__":
    os.chdir(WURZEL)
    main()
