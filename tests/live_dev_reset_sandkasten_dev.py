#!/usr/bin/env python3
"""Sandkasten-Probe fuer deploy/dev_reset.sh: Sicherung bei GELOESCHTEN Dateien.

VORFALL (2026-11-02, c+p ce4e6cc7): auf DEV waren zwei verfolgte Wachter per
scp-Deploy geloescht. `jarvis-dev-reset --uebernehmen` brach mit "Sicherung
fehlgeschlagen" ab - die Sicherungsliste kam aus der ANZEIGEFORM von
`git status --porcelain`, tar fand die geloeschten Pfade nicht. Fail-closed
richtig, aber jeder Reset nach einem ausgerollten Loeschen blieb haengen.
Dieselbe Anzeigeform brach an Umbenennungen ("R alt -> neu") und an Pfaden,
die git in Anfuehrungszeichen setzt (Umlaut, Leerzeichen am Rand ...).

Gemessen wird in einem WEGWERF-Repo (eigener bare-origin, Eigentuemer der
Dienstbenutzer) - nie gegen /opt/jarvis:
  1. --pruefen meldet die Abweichungen und aendert nichts (Exit 3)
  2. --uebernehmen sichert alles VORHANDENE (geaendert, umbenannt, Umlaut,
     Leerzeichen, unverfolgt), nennt die geloeschte Datei, setzt zurueck
     (Exit 0) - die geloeschte Datei ist danach wieder da
  3. die Sicherung enthaelt die geaenderten Inhalte (nicht die alten)
  6. Sicherungen (seit 2026-11-30): eigene Ablage statt lose in /root; steht
     jede gesicherte Datei byte-gleich im neuen HEAD (Regelfall scp -> commit),
     wird die Sicherung entfernt; weicht eine ab oder ist sie unverfolgt, bleibt
     sie und die Datei wird genannt
  7. Frist 30 Tage: aeltere Sicherungen entfallen (nur mit dem Namensmuster des
     Skripts), --pruefen loescht nichts, jeder Lauf nennt den Bestand
  5. Neustart (seit 2026-11-25): Broker VOR dem Dienst, danach die Meldung, ob
     die signierte Quelle (AIDE-Abgleich) auf dem neuen HEAD steht – bei einer
     alten Quelle eine WARNUNG; ohne Broker (--broker "") kein Broker-Neustart.
     systemctl ist dafuer ein Ersatz im PATH, der jeden Aufruf mitschreibt.
  5b. Neustart als LETZTER Schritt (seit 2026-12-11): mit --wiederherstellen
     (mit und ohne --uebernehmen) sehen Broker und Dienst beim Neustart den
     zurueckgelegten Arbeitsstand – der Ersatz schreibt den Dateiinhalt im
     Augenblick des Neustarts mit.

Aufruf AUF DEV als root (das Skript verlangt root und eine root-eigene Kopie):
    python3 /opt/jarvis/tests/live_dev_reset_sandkasten_dev.py [--skript <pfad>]
Vorgabe fuer --skript: deploy/dev_reset.sh neben diesem Test. Gegenprobe: mit
der Fassung VOR der Behebung muss Schritt 2 scheitern.
Zustand: Sandkasten (samt Ablage der Sicherungen, JARVIS_DEV_RESET_ABLAGE) und
Skript-Kopie werden am Ende entfernt; in /root entsteht ausser der Skript-Kopie
nichts (geprueft).
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht messen.
"""
import os
import pwd
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

HIER = Path(__file__).resolve().parent
SKRIPT = HIER.parent / "deploy" / "dev_reset.sh"
if "--skript" in sys.argv:
    i = sys.argv.index("--skript")
    if i + 1 >= len(sys.argv):
        print("ABBRUCH: --skript ohne Pfad")
        sys.exit(2)
    SKRIPT = Path(sys.argv[i + 1])
NUTZER = "jarvis"

_ok = _fail = 0


def check(text, bed, info=""):
    global _ok, _fail
    if bed:
        _ok += 1
        print(f"  OK   {text}")
    else:
        _fail += 1
        print(f"  FAIL {text}" + (f"  [{info}]" if info else ""))


if os.geteuid() != 0:
    print("ABBRUCH: nur als root (das Skript verlangt es)")
    sys.exit(2)
try:
    pw = pwd.getpwnam(NUTZER)
except KeyError:
    print("ABBRUCH: Benutzer %s fehlt" % NUTZER)
    sys.exit(2)
if not SKRIPT.is_file():
    print("ABBRUCH: Skript fehlt: %s" % SKRIPT)
    sys.exit(2)

BASIS = Path(tempfile.mkdtemp(prefix="devreset-", dir="/tmp"))
KOPIE_DIR = Path(tempfile.mkdtemp(prefix="devreset-skript-", dir="/root"))
os.chmod(KOPIE_DIR, 0o755)
KOPIE = KOPIE_DIR / "dev_reset.sh"
shutil.copyfile(SKRIPT, KOPIE)
os.chmod(KOPIE, 0o755)
ARCHIVE = []
WEGWERF = []   # weitere Ablagen dieses Laufs (auch nach einem Abbruch entfernen)


def als_nutzer(*args, cwd=None):
    return subprocess.run(["runuser", "-u", NUTZER, "--"] + list(args), cwd=cwd,
                          capture_output=True, text=True)


def git(*args, cwd):
    r = als_nutzer("git", *args, cwd=str(cwd))
    if r.returncode != 0:
        raise RuntimeError("git %s: %s" % (" ".join(args), r.stderr.strip()))
    return r.stdout


ABLAGE = BASIS / "ablage"
ENV_ABLAGE = dict(os.environ, JARVIS_DEV_RESET_ABLAGE=str(ABLAGE))


def lauf(*args):
    r = subprocess.run([str(KOPIE), "--dir", str(BAUM), "--dienst", "kein-dienst.service",
                        "--kein-neustart"] + list(args), capture_output=True, text=True, env=ENV_ABLAGE)
    aus = r.stdout + r.stderr
    ARCHIVE.extend(re.findall(r"gesichert: (\S+\.tgz)", aus))
    return r.returncode, aus


BAUM = BASIS / "baum"
# Sicherungen in /root VOR dem Lauf: am Ende darf ausser den eigenen (die
# entfernt werden) nichts dazugekommen sein. Die Fassung vor 2026-11-02 liess
# bei gescheitertem tar ein ANGEFANGENES Archiv liegen, das --wiederherstellen
# als "neueste Sicherung" genommen haette.
VORHER_ARCHIVE = set(Path("/root").glob("dev-abweichungen-*.tgz"))
VORHER_ROOT = {p.name for p in Path("/root").iterdir()}
rc = 2
try:
    # ── Aufbau: bare-origin + Klon, alles dem Dienstbenutzer ──────────────
    os.chown(BASIS, pw.pw_uid, pw.pw_gid)
    als_nutzer("git", "init", "-q", "--bare", "-b", "master", str(BASIS / "origin.git"))
    als_nutzer("git", "clone", "-q", str(BASIS / "origin.git"), str(BAUM))
    if not (BAUM / ".git").is_dir():
        print("ABBRUCH: Sandkasten-Klon nicht angelegt")
        sys.exit(2)
    git("config", "user.email", "probe@beispiel.de", cwd=BAUM)
    git("config", "user.name", "Probe", cwd=BAUM)
    inhalte = {"weg.txt": "wird geloescht\n", "geaendert.txt": "alt\n",
               "umbenannt.txt": "umbenennen\n", "mit leer.txt": "alt\n"}
    for n, s in inhalte.items():
        (BAUM / n).write_text(s, encoding="utf-8")
        os.chown(BAUM / n, pw.pw_uid, pw.pw_gid)
    git("add", "-A", cwd=BAUM)
    git("commit", "-q", "-m", "Anfang", cwd=BAUM)
    git("push", "-q", "origin", "master", cwd=BAUM)
    ANFANG = git("rev-parse", "--short", "HEAD", cwd=BAUM).strip()

    # ── Abweichungen: genau die Formen, an denen die Anzeigeform bricht ───
    (BAUM / "weg.txt").unlink()
    (BAUM / "geaendert.txt").write_text("NEU\n", encoding="utf-8")
    (BAUM / "mit leer.txt").write_text("NEU\n", encoding="utf-8")
    git("mv", "umbenannt.txt", "umbenannt2.txt", cwd=BAUM)
    (BAUM / "unverfolgt ä.txt").write_text("frisch\n", encoding="utf-8")
    os.chown(BAUM / "unverfolgt ä.txt", pw.pw_uid, pw.pw_gid)
    st = git("status", "--porcelain", cwd=BAUM)
    if not (re.search(r"^ D weg\.txt$", st, re.M) and "->" in st and '"' in st):
        print("ABBRUCH: Aufbau stellt die Faelle nicht her (geloescht/umbenannt/gequotet):\n" + st)
        sys.exit(2)
    print("Aufbau: geloescht, geaendert, umbenannt, Leerzeichen, Umlaut (gequotet), unverfolgt")

    # ── 1. --pruefen ──────────────────────────────────────────────────────
    print("\n1. --pruefen")
    code, aus = lauf("--pruefen")
    check("Exit 3 (Abweichungen, nichts geaendert)", code == 3, "Exit %s\n%s" % (code, aus[-600:]))
    check("keine Sicherung angelegt", not ARCHIVE, str(ARCHIVE))
    check("weg.txt ist weiterhin geloescht", not (BAUM / "weg.txt").exists())

    # ── 2. --uebernehmen ──────────────────────────────────────────────────
    print("\n2. --uebernehmen")
    code, aus = lauf("--uebernehmen")
    check("Exit 0 (gesichert und zurueckgesetzt)", code == 0, "Exit %s\n%s" % (code, aus[-800:]))
    check("eine Sicherung wurde angelegt", len(ARCHIVE) == 1, str(ARCHIVE))
    check("die geloeschte Datei wird BENANNT", "geloescht" in aus and "weg.txt" in aus)
    check("weg.txt ist nach dem Reset wieder da", (BAUM / "weg.txt").is_file())
    check("geaendert.txt steht wieder auf dem alten Inhalt",
          (BAUM / "geaendert.txt").read_text(encoding="utf-8") == "alt\n")
    check("unverfolgte Datei ueberlebt den Reset", (BAUM / "unverfolgt ä.txt").is_file())
    check("HEAD unveraendert auf dem Anfang",
          git("rev-parse", "--short", "HEAD", cwd=BAUM).strip() == ANFANG)

    # ── 3. Inhalt der Sicherung ───────────────────────────────────────────
    print("\n3. Sicherung")
    if len(ARCHIVE) == 1 and Path(ARCHIVE[0]).is_file():
        with tarfile.open(ARCHIVE[0]) as t:
            namen = set(t.getnames())

            def inhalt(n):
                try:
                    return t.extractfile(n).read().decode("utf-8")
                except Exception:  # noqa: BLE001
                    return None
            for n in ("geaendert.txt", "mit leer.txt"):
                check("%s mit NEUEM Inhalt gesichert" % n, inhalt(n) == "NEU\n", str(inhalt(n)))
            check("umbenannt2.txt (Ziel der Umbenennung) gesichert", "umbenannt2.txt" in namen)
            check("unverfolgt ä.txt (gequoteter Name) gesichert", "unverfolgt ä.txt" in namen)
            check("weg.txt NICHT im Archiv (nichts zu sichern)", "weg.txt" not in namen)
            check("kein Anzeige-Rest als Name (\"…\" oder ->)",
                  not [n for n in namen if '"' in n or "->" in n], str(sorted(namen)))
    else:
        check("Sicherung lesbar", False, str(ARCHIVE))

    # ── 5. Neustart: Broker vor Dienst, Quelle geprueft ───────────────────
    print("\n5. Neustart")
    import socket
    ERSATZ = BASIS / "bin"
    ERSATZ.mkdir()
    PROTO = BASIS / "systemctl.log"
    # PROBE_DATEI gesetzt: jeder Neustart schreibt mit, welchen Inhalt die Datei
    # IN DIESEM AUGENBLICK hat – so laesst sich die Reihenfolge Wiederherstellen
    # -> Neustart messen, nicht nur, dass neu gestartet wurde.
    INHALT = BASIS / "systemctl-inhalt.log"
    (ERSATZ / "systemctl").write_text(
        "#!/bin/bash\necho \"$*\" >> %s\n"
        "[ \"$1\" = restart ] && [ -n \"${PROBE_DATEI:-}\" ] && echo \"$2 $(cat \"$PROBE_DATEI\")\" >> %s\n"
        "case \"$1\" in is-active) [ \"$2\" = -q ] || echo active; exit 0 ;; esac\nexit 0\n" % (PROTO, INHALT))
    os.chmod(ERSATZ / "systemctl", 0o755)
    SOCK = BASIS / "broker.sock"
    so = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    so.bind(str(SOCK))
    # Quelle: root-eigener Klon desselben origin (wie /var/lib/jarvis-broker/quelle)
    QUELLE = Path(tempfile.mkdtemp(prefix="devreset-quelle-", dir="/tmp"))
    WEGWERF.append(QUELLE)
    # Der Ursprung gehoert dem Dienstbenutzer: als root verweigert git den Klon
    # ("dubious ownership", auch mit -c safe.directory – upload-pack erbt es
    # nicht). Also als Dienstbenutzer klonen und danach root uebergeben: die
    # echte Quelle ist root-eigen, und dev_reset.sh liest sie als root.
    os.chown(QUELLE, pw.pw_uid, pw.pw_gid)
    als_nutzer("git", "clone", "-q", str(BASIS / "origin.git"), str(QUELLE / "q"))
    subprocess.run(["chown", "-R", "root:root", str(QUELLE)], check=True)
    if not (QUELLE / "q" / ".git").is_dir():
        print("ABBRUCH: Sandkasten-Quelle nicht angelegt")
        sys.exit(2)

    def neustart_lauf(*extra, modus=("--uebernehmen",), probe=None):
        PROTO.write_text("")
        INHALT.write_text("")
        env = dict(ENV_ABLAGE, PATH="%s:%s" % (ERSATZ, os.environ.get("PATH", "")),
                   JARVIS_BROKER_CACHE=str(QUELLE / "q"), JARVIS_BROKER_SOCK=str(SOCK))
        if probe:
            env["PROBE_DATEI"] = str(probe)
        r = subprocess.run([str(KOPIE), "--dir", str(BAUM), "--dienst", "probe-dienst.service"]
                           + list(modus) + list(extra), capture_output=True, text=True, env=env)
        aus = r.stdout + r.stderr
        ARCHIVE.extend(re.findall(r"gesichert: (\S+\.tgz)", aus))
        return r.returncode, aus, [z for z in PROTO.read_text().splitlines() if z.startswith("restart")]

    code, aus, neu_st = neustart_lauf("--broker", "probe-broker.service")
    check("Exit 0 mit Neustart", code == 0, "Exit %s\n%s" % (code, aus[-600:]))
    check("Broker wird VOR dem Dienst neu gestartet",
          neu_st == ["restart probe-broker.service", "restart probe-dienst.service"], str(neu_st))
    check("Quelle auf HEAD: bestaetigt, keine Warnung",
          "Signierte Quelle (AIDE-Abgleich):" in aus and "= HEAD" in aus and "WARNUNG" not in aus, aus[-400:])
    # Quelle zurueckdrehen: ein Commit weiter im Baum, Quelle bleibt stehen
    (BAUM / "neu.txt").write_text("x\n", encoding="utf-8")
    os.chown(BAUM / "neu.txt", pw.pw_uid, pw.pw_gid)
    git("add", "neu.txt", cwd=BAUM)
    git("commit", "-q", "-m", "weiter", cwd=BAUM)
    git("push", "-q", "origin", "master", cwd=BAUM)
    code, aus, neu_st = neustart_lauf("--broker", "probe-broker.service")
    check("Quelle auf altem Stand: WARNUNG mit Hinweis aufs Journal",
          code == 0 and "WARNUNG: signierte Quelle steht auf" in aus and "journalctl" in aus, aus[-500:])
    code, aus, neu_st = neustart_lauf("--broker", "")
    check("--broker \"\": nur der Dienst wird neu gestartet", neu_st == ["restart probe-dienst.service"], str(neu_st))

    # 5b. Neustart NACH dem Wiederherstellen (Vorfall DEV 2026-12-11, c+p d374f26d):
    # Broker und Dienst muessen den ZURUECKGELEGTEN Stand sehen, nicht HEAD.
    print("\n5b. Neustart nach dem Wiederherstellen")
    ARBEIT = BAUM / "neu.txt"

    def arbeitsstand():
        ARBEIT.write_text("ARBEITSSTAND\n", encoding="utf-8")
        os.chown(ARBEIT, pw.pw_uid, pw.pw_gid)

    def gesehen():
        return [z for z in INHALT.read_text().splitlines() if z.strip()]

    soll = ["probe-broker.service ARBEITSSTAND", "probe-dienst.service ARBEITSSTAND"]
    arbeitsstand()
    code, aus, neu_st = neustart_lauf("--broker", "probe-broker.service",
                                      modus=("--uebernehmen", "--wiederherstellen"), probe=ARBEIT)
    check("5b Positivkontrolle: Reset lief und der Arbeitsstand ist zurueck",
          code == 0 and "HEAD nachher:" in aus and "BYTE-GLEICH" in aus
          and ARBEIT.read_text(encoding="utf-8") == "ARBEITSSTAND\n", "Exit %s\n%s" % (code, aus[-600:]))
    check("5b --uebernehmen --wiederherstellen: je EIN Neustart, Broker vor Dienst",
          neu_st == ["restart probe-broker.service", "restart probe-dienst.service"], str(neu_st))
    check("⚠ 5b beide Neustarts sehen den ZURUECKGELEGTEN Stand, nicht HEAD", gesehen() == soll, str(gesehen()))
    # --wiederherstellen allein: Baum auf HEAD, die neueste Sicherung zurueck
    als_nutzer("git", "checkout", "-q", "--", "neu.txt", cwd=BAUM)
    if ARBEIT.read_text(encoding="utf-8") == "ARBEITSSTAND\n":
        print("ABBRUCH: Baum fuer 5b nicht auf HEAD zurueckgesetzt")
        sys.exit(2)
    code, aus, neu_st = neustart_lauf("--broker", "probe-broker.service",
                                      modus=("--wiederherstellen",), probe=ARBEIT)
    check("5b --wiederherstellen allein: zurueckgeholt UND danach neu gestartet",
          code == 0 and "BYTE-GLEICH" in aus and gesehen() == soll, "Exit %s %s\n%s" % (code, gesehen(), aus[-500:]))
    als_nutzer("git", "checkout", "-q", "--", "neu.txt", cwd=BAUM)
    so.close()
    shutil.rmtree(QUELLE, ignore_errors=True)

    # ── 6. Sicherungen: entbehrlich oder bleibt ───────────────────────────
    print("\n6. Sicherungen")
    ZWEIT = BASIS / "zweit"
    als_nutzer("git", "clone", "-q", str(BASIS / "origin.git"), str(ZWEIT))
    git("config", "user.email", "probe@beispiel.de", cwd=ZWEIT)
    git("config", "user.name", "Probe", cwd=ZWEIT)

    def schreib(wurzel, name, inhalt):
        (wurzel / name).write_text(inhalt, encoding="utf-8")
        os.chown(wurzel / name, pw.pw_uid, pw.pw_gid)

    def committen(dateien, text):
        git("pull", "-q", "--ff-only", cwd=ZWEIT)
        for n, inh in dateien.items():
            schreib(ZWEIT, n, inh)
        git("add", "-A", cwd=ZWEIT)
        git("commit", "-q", "-m", text, cwd=ZWEIT)
        git("push", "-q", "origin", "master", cwd=ZWEIT)

    # 6a Regelfall: per "scp" auf DEV, danach genau so committet
    schreib(BAUM, "geaendert.txt", "SCP-STAND\n")
    schreib(BAUM, "mit leer.txt", "SCP-STAND\n")
    committen({"geaendert.txt": "SCP-STAND\n", "mit leer.txt": "SCP-STAND\n"}, "wie ausgerollt")
    vor = len(ARCHIVE)
    code, aus = lauf("--uebernehmen")
    neu_a = ARCHIVE[vor:]
    check("6a Positivkontrolle: Sicherung wurde angelegt", len(neu_a) == 1 and str(ABLAGE) in neu_a[0], str(neu_a))
    check("6a Sicherung liegt in der eigenen Ablage, nicht in /root",
          len(neu_a) == 1 and not neu_a[0].startswith("/root/"), str(neu_a))
    # Im Baum liegt noch "unverfolgt ä.txt" aus dem Aufbau: unverfolgt, ueberlebt
    # den Reset unveraendert – gedeckt (3 = 2 im Commit + 1 unverfolgt).
    check("6a gleicher Stand (+ unverfolgte, unveraenderte Datei): Sicherung als entbehrlich entfernt",
          code == 0 and "Sicherung entbehrlich: alle 3 Datei(en)" in aus and "unverfolgt im Baum (1)" in aus
          and neu_a and not Path(neu_a[0]).exists(), aus[-500:])
    st_ = os.stat(ABLAGE) if ABLAGE.exists() else None
    check("6a Ablage gehoert root, 0700", st_ is not None and st_.st_uid == 0 and (st_.st_mode & 0o777) == 0o700,
          oct(st_.st_mode) if st_ else "fehlt")

    # 6b eine Datei weicht ab: Sicherung bleibt, genau diese wird genannt
    schreib(BAUM, "geaendert.txt", "STAND-A\n")
    schreib(BAUM, "mit leer.txt", "NUR-AUF-DEV\n")
    committen({"geaendert.txt": "STAND-A\n", "mit leer.txt": "ANDERS-IM-COMMIT\n"}, "teilweise")
    vor = len(ARCHIVE)
    code, aus = lauf("--uebernehmen")
    neu_a = ARCHIVE[vor:]
    bleibt_teil = aus.split("Sicherung BLEIBT", 1)[1] if "Sicherung BLEIBT" in aus else ""
    check("6b abweichende Datei: Sicherung BLEIBT", code == 0 and len(neu_a) == 1 and Path(neu_a[0]).is_file()
          and "Sicherung BLEIBT" in aus, aus[-500:])
    check("6b genannt wird genau die abweichende Datei",
          "mit leer.txt" in bleibt_teil and "geaendert.txt" not in bleibt_teil, bleibt_teil[:300])

    # 6c unverfolgte Datei, die der neue Commit an DERSELBEN Stelle mit anderem
    # Inhalt fuehrt: der Reset ueberschreibt sie -> Sicherung bleibt
    schreib(BAUM, "geaendert.txt", "STAND-A2\n")
    schreib(BAUM, "nur-hier.txt", "AUF-DEV\n")
    committen({"geaendert.txt": "STAND-A2\n", "nur-hier.txt": "IM-COMMIT\n"}, "Pfad kommt mit anderem Inhalt")
    vor = len(ARCHIVE)
    code, aus = lauf("--uebernehmen")
    neu_a = ARCHIVE[vor:]
    check("6c Positivkontrolle: der Reset hat die unverfolgte Datei ueberschrieben",
          (BAUM / "nur-hier.txt").read_text(encoding="utf-8") == "IM-COMMIT\n")
    check("6c ueberschriebene unverfolgte Datei: Sicherung BLEIBT und nennt sie",
          len(neu_a) == 1 and Path(neu_a[0]).is_file() and "nur-hier.txt" in aus.split("Sicherung BLEIBT", 1)[-1],
          aus[-400:])

    # 6d verfolgte, auf DEV geaenderte Datei, die der neue Commit LOESCHT: der
    # Reset entfernt sie -> nur noch in der Sicherung -> Sicherung bleibt
    committen({"loesch-mich.txt": "ANFANG\n"}, "Datei anlegen")
    code, aus = lauf("--uebernehmen")          # Baum holt die neue Datei
    schreib(BAUM, "loesch-mich.txt", "AENDERUNG-AUF-DEV\n")
    git("pull", "-q", "--ff-only", cwd=ZWEIT)
    git("rm", "-q", "loesch-mich.txt", cwd=ZWEIT)
    git("commit", "-q", "-m", "Datei geloescht", cwd=ZWEIT)
    git("push", "-q", "origin", "master", cwd=ZWEIT)
    vor = len(ARCHIVE)
    code, aus = lauf("--uebernehmen")
    neu_a = ARCHIVE[vor:]
    check("6d Positivkontrolle: der Reset hat die Datei entfernt", not (BAUM / "loesch-mich.txt").exists())
    check("6d vom Commit geloeschte, auf DEV geaenderte Datei: Sicherung BLEIBT und nennt sie",
          len(neu_a) == 1 and Path(neu_a[0]).is_file() and "loesch-mich.txt" in aus.split("Sicherung BLEIBT", 1)[-1],
          aus[-400:])

    # ── 7. Frist ──────────────────────────────────────────────────────────
    print("\n7. Frist")
    import time as _t
    jetzt = _t.time()
    alt_a = ABLAGE / "abweichungen-20261001-000000-1.tgz"
    alt_v = ABLAGE / "vor-wiederherstellen-20261001-000000-2.tgz"
    jung = ABLAGE / "abweichungen-20261103-000000-3.tgz"
    fremd = ABLAGE / "fremd.tgz"
    for f_, tage in ((alt_a, 31), (alt_v, 31), (jung, 29), (fremd, 40)):
        f_.write_bytes(b"x")
        os.utime(f_, (jetzt - tage * 86400, jetzt - tage * 86400))
    code, aus = lauf("--pruefen")
    check("7 --pruefen loescht nichts (auch keine abgelaufene)", alt_a.exists() and alt_v.exists(), aus[-300:])
    check("7 --pruefen nennt den Bestand", "Sicherungen in %s:" % ABLAGE in aus, aus[-300:])
    code, aus = lauf()
    check("7 aelter als 30 Tage: entfernt und benannt",
          not alt_a.exists() and not alt_v.exists() and "Frist abgelaufen" in aus and alt_a.name in aus, aus[-500:])
    check("7 juenger als 30 Tage: bleibt", jung.exists())
    check("7 fremde Datei in der Ablage: bleibt", fremd.exists())
    check("7 Bestand mit aeltester Sicherung genannt",
          re.search(r"Sicherungen in \S+: \d+ \(aelteste vom \d{4}-\d{2}-\d{2}", aus) is not None, aus[-300:])

    print("\n4. Rueckstaende")
    neu = set(Path("/root").glob("dev-abweichungen-*.tgz")) - VORHER_ARCHIVE - {Path(a) for a in ARCHIVE}
    check("kein angefangenes oder fremdes Archiv in /root hinterlassen", not neu, str(sorted(neu)))
    neu_root = {p.name for p in Path("/root").iterdir()} - VORHER_ROOT - {KOPIE_DIR.name}
    check("in /root nichts angelegt (Ablage liegt im Sandkasten)", not neu_root, str(sorted(neu_root)))
    for n in neu:
        n.unlink()   # Rueckstand dieses Laufs - nicht stehen lassen

    rc = 0 if _fail == 0 else 1
except SystemExit as e:
    rc = e.code if isinstance(e.code, int) else 2
except Exception as e:  # noqa: BLE001
    print("ABBRUCH: %r" % e)
    rc = 2
finally:
    shutil.rmtree(BASIS, ignore_errors=True)
    shutil.rmtree(KOPIE_DIR, ignore_errors=True)
    for w_ in WEGWERF:
        shutil.rmtree(w_, ignore_errors=True)
    for a in ARCHIVE:
        try:
            os.unlink(a)
        except OSError:
            pass
print("\nErgebnis: %d OK, %d FAIL" % (_ok, _fail))
sys.exit(rc)
