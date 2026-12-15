#!/usr/bin/env python3
"""Waechter: tauscht der Root-Broker das .NET-SDK der AI-Maus, und nur das gepruefte?

WARUM (2026-12-04): mit Code-Schutz gehoert vendor/ root. Der Dienst kann ein altes
SDK dort nicht ersetzen, also taete es niemand – und die AI-Maus behielte eine
.NET-Laufzeit ohne Sicherheitskorrekturen. backend/broker/aimaus_sdk.py uebernimmt das.

Faehrt das ECHTE Modul in einem eigenen Benutzerraum: "root" ist der Pruefer, der
"Dienst" ein zweites Konto, und ob etwas als root lief, steht in der Kennung, die die
Attrappen protokollieren. Geladen wird ueber file://.

  1. Altes SDK wird ersetzt, alles gehoert root, nichts Fremdes bleibt liegen, der Beleg
     fuer den AIDE-Abgleich nennt genau die Dateien; geladen und geprobt als Dienst.
  2. Ein zweiter Lauf laedt nichts.
  3. Falsche Summe, kein Netz, ein SDK das nicht laeuft, fehlende sdk-Zeile: das alte bleibt.
  4. Ohne Code-Schutz und mit vendor/ beim Dienst: root fasst nichts an.
  5. Scheitert der Tausch, steht das alte wieder da.
  6. Laeuft ein Vorgang am Programmcode, wird gewartet statt getauscht.
  7. Startskript: das SDK kommt vor dem Bau, Wiederholung nur bei Fehler; ein Update
     der Pruefsummenliste startet den Broker neu.
  8. AIDE: genau das Eingespielte ist erklaert.

Braucht mehrere Kennungen (newuidmap). Unter strace geht das nicht – dann einzeln starten.
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
Gegenprobe: tests/gegen_aimaus_sdk.py
"""
import contextlib
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PRUEF = {n: Path(os.environ.get(f"JARVIS_AS_{n}", str(REPO / p))) for n, p in {
    "SDK": "backend/broker/aimaus_sdk.py", "START": "start_jarvis_root.sh", "UM": "backend/update_manager.py",
    "AIDE": "backend/aide_abgleich.py"}.items()}

if os.environ.get("JARVIS_AS_INNEN") != "1":
    probe = subprocess.run(["unshare", "--map-root-user", "--map-auto", "true"], capture_output=True, text=True)
    if probe.returncode != 0:
        print("ABBRUCH: kein Benutzerraum mit mehreren Kennungen:", probe.stderr.strip()[:200])
        sys.exit(2)
    sys.exit(subprocess.run(["unshare", "--map-root-user", "--map-auto", "--mount", "/usr/bin/python3", __file__],
                            env=dict(os.environ, JARVIS_AS_INNEN="1", PYTHONDONTWRITEBYTECODE="1")).returncode)

OK = FAIL = 0


def check(text, bed, zusatz=""):
    global OK, FAIL
    if bed:
        OK += 1
        print("  OK   " + text)
    else:
        FAIL += 1
        print("  FAIL " + text + (f"  -> {str(zusatz)[:400]}" if zusatz != "" else ""))


def _abbruch(art, wert, tb):
    sys.__excepthook__(art, wert, tb)
    print(f"\nERGEBNIS: {OK} OK, {FAIL} FAIL (ABBRUCH mittendrin)", flush=True)
    os._exit(1 if FAIL else 2)


sys.excepthook = _abbruch
DUID = DGID = 1000
os.umask(0o022)
SAND = Path(tempfile.mkdtemp(prefix="jv-aimaussdk-"))
os.chmod(SAND, 0o755)
JARVIS, ABLAGE, BIN, KONF = SAND / "opt/jarvis", SAND / "var/ablage", SAND / "bin", SAND / "etc/broker.conf"
VENDOR, ZIEL = JARVIS / "vendor", JARVIS / "vendor/dotnet"
for p in (JARVIS, ABLAGE.parent, BIN, KONF.parent, SAND / "quelle", SAND / "dienst"):
    p.mkdir(parents=True)
os.chown(SAND / "dienst", DUID, DGID)
PROT = SAND / "dienst/protokoll"
os.environ.update({"JARVIS_PROJECT_ROOT": str(JARVIS), "JARVIS_CODE_ABLAGE": str(ABLAGE), "JARVIS_BROKER_KONF": str(KONF),
                   "JARVIS_CODE_SPERRE": str(SAND / "sperre"), "JARVIS_AIMOUSE_SDK_SPERRE": str(SAND / "sdk-sperre"),
                   "JARVIS_AIMOUSE_SDK_QUELLE": f"file://{SAND}/quelle", "JARVIS_AIDE_WURZEL": str(SAND / "aide")})
os.environ.pop("JARVIS_AIMOUSE_SDK_AUTO", None)

# Prueflinge als root-eigene Broker-Kopie
PAKET = SAND / "paket"
shutil.copytree(REPO / "backend", PAKET / "backend", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
shutil.copyfile(PRUEF["SDK"], PAKET / "backend/broker/aimaus_sdk.py")
shutil.copyfile(PRUEF["AIDE"], PAKET / "backend/aide_abgleich.py")
(PAKET / "deploy").mkdir()
sys.path.insert(0, str(PAKET))
from backend.broker import aimaus_sdk as S  # noqa: E402
from backend.broker import code_schutz as B  # noqa: E402
import pwd  # noqa: E402

if S.ZIEL != ZIEL or S.SUMMEN != PAKET / "deploy/ai_mouse_pruefsummen.txt":
    print("ABBRUCH: Sandkasten nicht wirksam", S.ZIEL, S.SUMMEN)
    sys.exit(2)
B.dienstkonto = lambda: pwd.struct_passwd(("dienst", "x", DUID, DGID, "", str(SAND / "dienst"), "/bin/sh"))

# runuser kennt das Konto des Sandkastens nicht: Attrappe mit demselben Aufruf, die WIRKLICH wechselt
_run, RUNUSER = subprocess.run, "/usr/sbin/runuser"
if not os.access(RUNUSER, os.X_OK):
    print("ABBRUCH: runuser fehlt")
    sys.exit(2)


def run(argv, **kw):
    argv = [str(a) for a in argv]
    # Das Programm muss es unter der UEBERGEBENEN Umgebung geben (DEV 2026-12-04:
    # "runuser" ohne /usr/sbin im PATH – die Attrappe hatte es verdeckt)
    if shutil.which(argv[0], path=(kw.get("env") or os.environ).get("PATH")) is None:
        raise FileNotFoundError(2, "No such file or directory: " + argv[0])
    if argv[:4] == [RUNUSER, "-u", "dienst", "--"]:
        argv = ["setpriv", f"--reuid={DUID}", f"--regid={DGID}", "--clear-groups", *argv[4:]]
        with open(PROT, "a") as f:
            f.write("dienst " + Path(argv[4]).name + "\n")
        os.chmod(PROT, 0o666)   # die Attrappe im SDK schreibt als Dienst hinein
    return _run(argv, **kw)


S.subprocess.run = run
PLATZ, S.MIN_FREI = S.MIN_FREI, 0   # der Sandkasten liegt meist auf einem kleinen tmpfs
DOTNET = "#!/bin/sh\necho \"lauf $(id -u)\" >> %s\n%s\n"


def archiv(version, ausgabe=None, extra=()):
    """SDK-Archiv mit dem Aufbau von Microsofts; liefert die SHA-512."""
    q = SAND / "quelle" / version / f"dotnet-sdk-{version}-linux-x64.tar.gz"
    q.parent.mkdir(exist_ok=True)
    with tarfile.open(q, "w:gz") as t:
        for name, inhalt, modus in (("./dotnet", DOTNET % (PROT, ausgabe or f"echo {version}"), 0o775),
                                    (f"./sdk/{version}/dotnet.dll", "dll " + version, 0o664),
                                    ("./shared/lies.txt", version, 0o666), *extra):
            i = tarfile.TarInfo(name)
            i.mode, i.size, i.uid, i.gid = modus, len(inhalt.encode()), DUID, DGID
            t.addfile(i, io.BytesIO(inhalt.encode()))
    return hashlib.sha512(q.read_bytes()).hexdigest()


def liste(version, summe):
    S.SUMMEN.write_text(f"# Kopf\nsdk {version} {summe}\nsdk 1.1.1 {'0' * 128}\npaket {'a' * 64} x.nupkg\n")


def aufbau(code_schutz="an"):
    KONF.write_text(f"QUELLE=github\nCODE_SCHUTZ={code_schutz}\n")
    for p in (VENDOR, ABLAGE):
        shutil.rmtree(p, ignore_errors=True)
    (ZIEL / "sdk/8.0.425").mkdir(parents=True)
    (ZIEL / "dotnet").write_text(DOTNET % (PROT, "echo 8.0.425"))
    (ZIEL / "dotnet").chmod(0o755)
    PROT.unlink(missing_ok=True)


def lauf():
    aus = io.StringIO()
    with contextlib.redirect_stdout(aus), contextlib.redirect_stderr(aus):
        rc = S.main()
    lauf.text = aus.getvalue()
    return rc


def alt_da():
    return (ZIEL / "sdk/8.0.425").is_dir() and "8.0.425" in (ZIEL / "dotnet").read_text()


def reste():
    return sorted(p.name for p in VENDOR.iterdir() if p.name != "dotnet")


def protokoll():
    return PROT.read_text().split("\n")[:-1] if PROT.exists() else []


print("1. Altes SDK wird ersetzt")
GUT = archiv("10.0.404")
liste("10.0.404", GUT)
aufbau()
rc = lauf()
if rc != 0 or not (ZIEL / "sdk/10.0.404/dotnet.dll").is_file():
    if "JARVIS_AS_SDK" not in os.environ:
        print("ABBRUCH: der gute Fall laeuft nicht durch:", rc, lauf.text)
        sys.exit(2)
    check("das neue SDK steht", False, (rc, lauf.text))
else:
    check("das neue SDK steht, das alte ist weg", not (ZIEL / "sdk/8.0.425").exists())
check("kein Arbeitsrest in vendor/", reste() == [], reste())
alle = [ZIEL, *ZIEL.rglob("*")]
check("alles gehoert root, niemand sonst darf schreiben",
      all(p.lstat().st_uid == 0 and p.lstat().st_gid == 0 and not p.lstat().st_mode & 0o022 for p in alle))
check("fuer den Dienst lesbar und ausfuehrbar", bool((ZIEL / "dotnet").stat().st_mode & 0o001)
      and all(p.stat().st_mode & 0o004 for p in alle))
check("geladen als Dienst", "dienst curl" in protokoll(), protokoll())
check("aus dem SDK lief nichts als root", f"lauf {DUID}" in protokoll() and "lauf 0" not in protokoll(), protokoll())
beleg = ABLAGE / "sdk_stand.json.gz"
soll = {str(p.relative_to(ZIEL)): hashlib.sha256(p.read_bytes()).hexdigest() for p in ZIEL.rglob("*") if p.is_file()}
check("der Beleg nennt genau die eingespielten Dateien", beleg.is_file() and json.loads(gzip.open(beleg, "rt").read()) == soll)
check("… und ist nur fuer root", beleg.is_file() and stat.S_IMODE(beleg.stat().st_mode) == 0o600)

print("2. Zweiter Lauf")
PROT.unlink(missing_ok=True)
check("laedt nichts", lauf() == 0 and protokoll() == [] and lauf.text == "", lauf.text)

print("3. Das alte bleibt")


def bleibt(titel, grund):
    rc_ = lauf()
    check(f"{titel}: Exit 1, das alte SDK steht, kein Rest", rc_ == 1 and alt_da() and reste() == [], (rc_, reste(), lauf.text))
    check("… der Grund steht da", grund in lauf.text, lauf.text)


aufbau()
liste("10.0.404", "a" * 128)
bleibt("falsche Pruefsumme", "Prüfsumme")
check("… aus dem Archiv lief nichts", not any(z.startswith("lauf") for z in protokoll()), protokoll())
aufbau()
liste("10.0.999", GUT)
bleibt("nicht abrufbar", "nicht abrufbar")
aufbau()
liste("10.0.405", archiv("10.0.405", "exit 126"))
bleibt("das neue laeuft nicht", "läuft hier nicht")
aufbau()
liste("10.0.406", archiv("10.0.406", "echo 10.0.1"))
bleibt("das neue ist eine andere Fassung", "läuft hier nicht")
aufbau()
liste("10.0.407", archiv("10.0.407", extra=(("../../ausbruch", "x", 0o644),)))
bleibt("Archiv schreibt aus dem Ordner hinaus", "WARNUNG")
check("… draussen liegt nichts", not (VENDOR / "ausbruch").exists() and not (JARVIS / "ausbruch").exists())
for kaputt in ("", "sdk 10.0.404\n", "sdk ../../x " + GUT + "\n", "sdk 10.0.404 " + "z" * 128 + "\n"):
    aufbau()
    S.SUMMEN.write_text(kaputt)
    check(f"Liste mit {kaputt[:14]!r}: nichts geladen", lauf() == 1 and alt_da() and protokoll() == [], lauf.text)
liste("10.0.404", GUT)
aufbau()
S.MIN_FREI = 10 ** 18
bleibt("zu wenig Platz", "Platz")
S.MIN_FREI = 0
check("… gefordert ist mehr als Archiv, neues und altes SDK zusammen", PLATZ >= 1.5 * 1024 ** 3 and protokoll() == [])

print("4. Nicht zustaendig")
aufbau("aus")
check("Code-Schutz aus: Exit 3, nichts geladen", lauf() == 3 and alt_da() and protokoll() == [], lauf.text)
aufbau()
os.chown(VENDOR, DUID, DGID)
check("vendor/ gehoert dem Dienst: root legt dort nichts ab", lauf() == 1 and alt_da() and protokoll() == [], lauf.text)
aufbau()
shutil.move(VENDOR, SAND / "echt")
VENDOR.symlink_to(SAND / "echt")
check("vendor/ ist ein Verweis: root folgt ihm nicht", lauf() == 1 and protokoll() == [], lauf.text)
VENDOR.unlink()
shutil.rmtree(SAND / "echt")
aufbau()
os.environ["JARVIS_AIMOUSE_SDK_AUTO"] = "0"
check("abgeschaltet: nichts geladen", lauf() == 0 and alt_da() and protokoll() == [])
del os.environ["JARVIS_AIMOUSE_SDK_AUTO"]

print("5. Tausch scheitert")
aufbau()
_rename = os.rename


def rename(von, nach, **kw):
    if Path(nach) == ZIEL and Path(von).name == "sdk":
        raise OSError(5, "Ein-/Ausgabefehler")
    return _rename(von, nach, **kw)


S.os.rename = rename
bleibt("Umbenennen scheitert", "Ein-/Ausgabefehler")
S.os.rename = _rename
(VENDOR / ".dotnet-neu-abgebrochen").mkdir()
check("Rest eines abgebrochenen Laufs verschwindet", lauf() == 0 and reste() == [], (reste(), lauf.text))

print("6. Vorgang am Programmcode laeuft")
aufbau()
S.WARTEN_S = 0
with B.sperre():
    bleibt("gesperrt", "Es läuft bereits ein Vorgang")
check("danach geht es", lauf() == 0 and not alt_da())

print("7. Startskript und Update")
start = PRUEF["START"].read_text(encoding="utf-8")
m = re.search(r'\n    \(\n(        for PAUSE in .*?)\n    \) &\n', start, re.S)
if not m:
    check("Abschnitt 6g gefunden", False)
else:
    def abschnitt(sdk_rcs, pruefen_rc):
        """Den Abschnitt mit Attrappen fahren; liefert die Reihenfolge der Schritte."""
        d = Path(tempfile.mkdtemp(dir=SAND))
        (d / "rcs").write_text("\n".join(map(str, sdk_rcs)) + "\n")
        kopf = f'''CODE_DIR={d}; JARVIS_DIR={d}; AIMOUSE_BUILD={d}/bau.sh
sleep() {{ [ "$1" = 0 ] || echo "pause $1" >> {d}/p; }}
python3() {{ echo "sdk $*" >> {d}/p; R=$(head -1 {d}/rcs); sed -i 1d {d}/rcs; return $R; }}
code_py() {{ python3 -m "$@"; }}
runuser() {{ case "$*" in *--pruefen) echo pruefen >> {d}/p; return {pruefen_rc};; esac; echo "bau $2" >> {d}/p; }}
'''
        _run(["bash", "-c", kopf + m[1]], capture_output=True, text=True, timeout=60)
        return (d / "p").read_text().splitlines()
    sdk = "sdk -m backend.broker.aimaus_sdk"
    check("erst das SDK, dann der Bau als Dienst", abschnitt([0], 1) == [sdk, "pruefen", "bau jarvis"], abschnitt([0], 1))
    check("SDK auch ohne anstehenden Bau", abschnitt([0], 0) == [sdk, "pruefen"])
    check("Code-Schutz aus: keine Wiederholung", abschnitt([3], 1) == [sdk, "pruefen", "bau jarvis"])
    check("Fehler: spaeter noch einmal, dann Bau", abschnitt([1, 0], 1) == [sdk, "pause 600", sdk, "pruefen", "bau jarvis"])
    check("… aber nicht endlos", len([z for z in abschnitt([1] * 9, 0) if z == sdk]) == 4)
um = re.search(r"^_BROKER_PFADE = \((.*?)^\s*\"deploy/ai_mouse_pruefsummen\.txt\"", PRUEF["UM"].read_text(encoding="utf-8"), re.S | re.M)
check("eine neue Pruefsummenliste startet den Broker neu", um is not None and "\n\n" not in um[1])

print("8. AIDE-Abgleich")
from backend import aide_abgleich as A  # noqa: E402
if not A.W:
    print("ABBRUCH: AIDE-Testwurzel nicht wirksam")
    sys.exit(2)
OJ, CA = Path(A.W) / "opt/jarvis", Path(A.W) / "var/lib/jarvis-code"
CA.mkdir(parents=True)
os.chmod(CA, 0o700)
for rel in ("vendor/dotnet/dotnet", "vendor/dotnet/fremd.dll", "vendor/dotnetx/y"):
    (OJ / rel).parent.mkdir(parents=True, exist_ok=True)
    (OJ / rel).write_text(rel)
(CA / "schalter.json").write_text(json.dumps({"wert": "an", "zeit": 500.0}))
with gzip.open(CA / "sdk_stand.json.gz", "wt") as g:
    json.dump({"dotnet": hashlib.sha256(b"vendor/dotnet/dotnet").hexdigest()}, g)
os.utime(CA / "sdk_stand.json.gz", (2000, 2000))


def grund(rel, art, attrs="f++++++++", basis=1000.0):
    return A._code_schutz_erklaert({"pfad": "/opt/jarvis/vendor/" + rel, "attrs": attrs, "art": art},
                                   {"code_schutz": A.code_schutz_laden(basis)})


check("eingespielte Datei: erklaert", "AI-Maus" in str(grund("dotnet/dotnet", "neu")), grund("dotnet/dotnet", "neu"))
check("… auch als Ordner", bool(grund("dotnet", "geaendert", "d =.... mc.. .. .")))
check("Datei ohne Beleg: Befund", grund("dotnet/fremd.dll", "neu") is None)
check("Datei des alten SDK entfernt: erklaert", bool(grund("dotnet/sdk/8.0.425/x.dll", "entfernt", "f-------")))
check("… nicht, wenn seit dem Stand nichts getauscht wurde", grund("dotnet/sdk/8.0.425/x.dll", "entfernt", "f-------", 3000.0) is None)
check("… nicht, wenn die Datei zum neuen gehoert", grund("dotnet/dotnet", "entfernt", "f-------") is None)
check("Namensvetter neben dem SDK: Befund", grund("dotnetx/y", "neu") is None and grund("dotnetx/z", "entfernt", "f------") is None)
(OJ / "vendor/dotnet/dotnet").write_text("manipuliert")
check("nachtraeglich geaendert: Befund", grund("dotnet/dotnet", "geaendert", "f >b... mc..H.. .") is None)

shutil.rmtree(SAND, ignore_errors=True)
print(f"\nERGEBNIS: {OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
