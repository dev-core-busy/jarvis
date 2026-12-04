#!/usr/bin/env python3
"""Live-Probe: Bausteine der Plattenverschluesselung (Haertung D4) mit ECHTEM cryptsetup.

Arbeitet an einer Wegwerfdatei mit eigener Schleife und eigenem Namen – nie an der Datenplatte,
nie an crypttab, fstab oder Diensten. Benutzt die Funktionen aus backend/broker/datendisk.py.

  1. die Generalprobe des Schalters (mit TPM, wenn der Server eines hat),
  2. Verschluesseln an der offenen Platte beendet (SIGTERM, wie beim Herunterfahren), geschlossen,
     wieder geoeffnet, fortgesetzt,
  3. Entschluesseln an der geschlossenen Platte abgeschossen (SIGKILL) – der Kopf liegt in einer Datei,
  4. nach jedem Schritt derselbe Inhalt; eine falsche Passphrase oeffnet nie.

⚠ Nie SIGKILL an der OFFENEN Platte: der bearbeitete Abschnitt bleibt im Kernel angehalten, die
  Probe hinge fuer immer und mit ihr die Schleife (gemessen 2026-12-03, siehe datendisk.haengt).
  Den Stromausfall an der offenen Platte misst nur ein Neustart.

Aufruf als root auf einem Testserver (braucht cryptsetup-bin, 2 GB unter /var/tmp):
    python3 tests/live_datendisk.py
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
if os.geteuid() != 0 or not shutil.which("cryptsetup"):
    print("ABBRUCH: braucht root und cryptsetup-bin")
    sys.exit(2)
from backend.broker import datendisk as d  # noqa: E402

NAME, MB = "jarvis-live-probe", 1500
OK = FAIL = 0


def pruefe(text, bed, zusatz=""):
    global OK, FAIL
    OK, FAIL = OK + bool(bed), FAIL + (not bed)
    print(("  OK   " if bed else "  FAIL ") + text + (f"  -> {zusatz}" if not bed and zusatz != "" else ""), flush=True)


def abdruck(geraet):
    h, rest = hashlib.sha256(), MB * 1024 ** 2 - d.RESERVE
    with open(geraet, "rb") as f:
        while rest > 0 and (b := f.read(min(1 << 20, rest))):
            h.update(b)
            rest -= len(b)
    return h.hexdigest()


def abbrechen(signal, fn, *a):
    """Den Vorgang nach der ersten Meldung beenden. Rueckgabe: ob er wirklich mittendrin war."""
    stand = []

    def melde(bruch, _rest):
        if not stand:
            stand.append(bruch)
            subprocess.run(["pkill", signal, "-P", str(os.getpid()), "-x", "cryptsetup"], check=False)
    try:
        fn(*a, melde)
    except d.Fehler:
        return bool(stand) and 0 < stand[0] < 1
    return False


def oeffnen(schleife, pp, kopf=None):
    h = ["--header", kopf] if kopf else []
    return d._cs("open", *h, schleife, NAME, pp=pp, still=True).returncode


ablage = Path(tempfile.mkdtemp(prefix="live-dd-", dir="/var/tmp"))
bild, kopf, schleife, pp = ablage / "platte.img", ablage / "kopf.img", "", d.passphrase_neu()
karte = f"/dev/mapper/{NAME}"
try:
    print("1. Generalprobe" + (" mit TPM" if d.tpm_lage()["da"] else " (kein TPM: " + d.tpm_lage()["grund"] + ")"))
    try:
        d.generalprobe(d.tpm_lage()["da"])
        pruefe("laeuft durch und raeumt auf", not d._offen(d.NAME + "-probe") and not list(d.RUN.glob("probe*")) and not list(d.RUN.glob("schluessel-*")))
    except d.Fehler as e:
        pruefe("laeuft durch", False, e)

    print("2. Verschluesseln mit Abbruch")
    with open(bild, "wb") as f:
        for _ in range((MB * 1024 ** 2 - d.RESERVE) >> 20):
            f.write(os.urandom(1 << 20))
        f.truncate(MB * 1024 ** 2)
    soll = abdruck(bild)
    schleife = d.cs._befehl(["losetup", "-f", "--show", bild]).stdout.strip()
    d.kopf_schreiben(schleife, NAME, pp)
    if not abbrechen("-TERM", d.inhalt_verschluesseln, schleife, NAME, pp):
        print("ABBRUCH: der Vorgang war nicht mittendrin abzubrechen (zu schnell?)")
        sys.exit(2)
    pruefe("der Kopf vermerkt die offene Umstellung", d.umstellung_offen(d.kopfdaten(schleife)))
    pruefe("geordnet beendet: keine Zwischenschicht bleibt stehen", NAME + "-" not in subprocess.run(["dmsetup", "info", "-c", "--noheadings", "-o", "name"], capture_output=True, text=True).stdout)
    pruefe("Inhalt gleich, waehrend alles offen ist", abdruck(karte) == soll)
    if not abbrechen("-TERM", d.inhalt_verschluesseln, schleife, NAME, pp):
        print("ABBRUCH: der zweite Teil war nicht mittendrin abzubrechen")
        sys.exit(2)
    pruefe("an der offenen Platte fortgesetzt und wieder beendet: Inhalt gleich", abdruck(karte) == soll)
    d.karte_schliessen(NAME)
    pruefe("falsche Passphrase oeffnet nicht", oeffnen(schleife, d.passphrase_neu()) != 0 and not d.passphrase_stimmt(schleife, d.passphrase_neu()))
    pruefe("wieder geoeffnet: Inhalt gleich", oeffnen(schleife, pp) == 0 and abdruck(karte) == soll)
    d.inhalt_verschluesseln(schleife, NAME, pp, lambda *_: None)
    pruefe("fortgesetzt bis zum Ende: Inhalt gleich, nichts mehr offen", abdruck(karte) == soll and not d.umstellung_offen(d.kopfdaten(schleife)))
    d.karte_schliessen(NAME)
    pruefe("auf dem Geraet steht der Klartext nicht mehr", abdruck(schleife) != soll and oeffnen(schleife, pp) == 0)

    print("3. Entschluesseln mit Abbruch")
    d.karte_schliessen(NAME)
    if not abbrechen("-KILL", d.inhalt_entschluesseln, schleife, NAME, kopf, pp):
        print("ABBRUCH: der Vorgang war nicht mittendrin abzubrechen (zu schnell?)")
        sys.exit(2)
    pruefe("der Kopf liegt in der Datei und vermerkt die Umstellung", kopf.exists() and d.umstellung_offen(d.kopfdaten(str(kopf))))
    pruefe("mit dem Kopf aus der Datei geoeffnet: Inhalt gleich", oeffnen(schleife, pp, kopf) == 0 and abdruck(karte) == soll)
    d.karte_schliessen(NAME)
    d.inhalt_entschluesseln(schleife, NAME, kopf, pp, lambda *_: None)
    pruefe("geschlossen fortgesetzt bis zum Ende: der Klartext ist zurueck", abdruck(schleife) == soll and not d.umstellung_offen(d.kopfdaten(str(kopf))))
finally:
    if d._offen(NAME):
        d.karte_schliessen(NAME)
    if schleife:
        subprocess.run(["losetup", "-d", schleife], check=False)
    shutil.rmtree(ablage, ignore_errors=True)

print(f"\nErgebnis: {OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
