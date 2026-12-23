#!/usr/bin/env python3
"""Waechter: Update mit Rueckweg (backend/broker/rueckweg.py).

Zusagen (Haertungsliste, Abschnitt Betrieb: "Vor dem Tausch: … gesichert, alte Fassung
als Ordner aufgehoben. Der Rueckweg ist benannt."):
  [1] Sicherung: data/ vollstaendig, alte Fassung als Ordner (genau der Commit), stand.json;
      Ablage 0700; sensible Ablagen fehlen.
  [2] Zweiter Stand teilt Unveraendertes per hartem Verweis, Geaendertes nicht – und ein
      Abgleich aendert den vorigen Stand nie mit.
  [3] Aufbewahrung: nur RUECKWEG_ANZAHL Staende, ``behalten`` schuetzt, Reste fallen.
  [5b] Befund Q14: vom Dienst angeforderte Staende sind vorlaeufig und verdraengen nichts,
       bis ein echtes Update sie bestaetigt; die Op sichert unter der Sperre.
  [5c] Mindesthaltedauer: feste Staende juenger als RUECKWEG_HALTEN Tage fallen nie;
       mehr als eine Bestaetigung binnen 24 Stunden geht als Mail (Quelle sicherheit).
  [5d] Abgleich mit GitHub (A2): bestaetigt nur die Spitze von BRANCH auf GitHub, jeder Stand
       hoechstens einmal; root fragt mit REPO aus broker.conf, ohne den Baum des Dienstes;
       nicht erreichbar = vorlaeufig; QUELLE=lokal ohne Abgleich.
  [5e] K1: ohne Code-Schutz (Schalter aus oder .git/config fremd beschreibbar) prueft
       ``bestaetigen`` die Signatur nur in der root-eigenen Broker-Quelle – nie root-git im
       Baum des Dienstes; fehlt der Commit dort oder ist sie fremd beschreibbar: vorlaeufig.
  [4] Abgeschaltet / zu wenig Platz / fremde Ablage: keine Sicherung, kein Rest.
  [5] Abschluss bei gestopptem Dienst: genau einmal, nur frisch; Neustart startet immer wieder.
  [6] Zurueck: Programm auf den Commit, Dienst gestoppt/Broker+Dienst gestartet; mit Daten:
      jetziger Stand zuerst gesichert, data/ = Sicherung; fremd signiert/fehlend: nichts geaendert.
  [7] update_manager: scheitert die Sicherung, wird nicht eingespielt; sonst steht ihr Name im
      Ergebnis und der Neustart schliesst sie ab.
  [8] Einrichtung: Befehl und AIDE-Ausnahme.

Laeuft ohne root in einem Sandkasten (alle Pfade per Umgebung umgelenkt).
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OK = FAIL = 0


def check(name, bed, detail=""):
    global OK, FAIL
    if bed:
        OK += 1
        print("  OK   " + name)
    else:
        FAIL += 1
        print("  FAIL " + name + ((" – " + str(detail)[:300]) if detail else ""))


def abbruch(grund):
    print("ABBRUCH: " + grund)
    if FAIL:   # „konnte nicht laufen" verschwiege, dass vorher schon etwas durchfiel
        print(f"\nERGEBNIS: {OK} OK, {FAIL} FAIL (abgebrochen)")
        sys.exit(1)
    sys.exit(2)


for prog in ("git", "ssh-keygen", "du"):
    if not shutil.which(prog):
        abbruch(f"{prog} fehlt")

os.umask(0o022)   # wie im Broker – sonst gilt .git als fremd beschreibbar
TMP = Path(tempfile.mkdtemp(prefix="waechter-rueckweg-"))
JARVIS = TMP / "opt" / "jarvis"
ABLAGE = TMP / "ablage"
WURZEL = TMP / "wurzel"
KONF = TMP / "broker.conf"
JARVIS.mkdir(parents=True)
(TMP / "opt").chmod(0o755)
for p in ("usr/local/sbin", "etc/aide/aide.conf.d"):
    (WURZEL / p).mkdir(parents=True)
KONF.write_text("CODE_SCHUTZ=an\nRUECKWEG_ANZAHL=3\nRUECKWEG_HALTEN=0\n")
KONF.chmod(0o644)
GENV = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@beispiel.de", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@beispiel.de"}
os.environ.update(GENV)
os.environ.update({"JARVIS_PROJECT_ROOT": str(JARVIS), "JARVIS_BROKER_KONF": str(KONF),
                   "JARVIS_RUECKWEG_ABLAGE": str(ABLAGE), "JARVIS_RUECKWEG_WURZEL": str(WURZEL),
                   "JARVIS_RUECKWEG_LAUF": str(TMP / "lauf.json"), "JARVIS_CODE_SPERRE": str(TMP / "sperre"),
                   # Aufbau der neuen Fassung neben der laufenden (code_schutz.baustelle)
                   "JARVIS_CODE_ABLAGE": str(TMP / "code-ablage"),
                   "JARVIS_BROKER_SIGNERS": str(TMP / "keine_signers"), "JARVIS_BROKER_SOCKET": str(TMP / "sock")})


def git(*a, cwd=JARVIS):
    r = subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, env=dict(os.environ, **GENV))
    return r.stdout.strip() if r.returncode == 0 else ("FEHLER " + r.stderr.strip())


subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "gut", "-f", str(TMP / "gut")], check=True)


def commit(msg, signiert=True):
    git("add", "-A")
    extra = ["-c", "gpg.format=ssh", "-c", f"user.signingkey={TMP / 'gut'}.pub"] if signiert else []
    r = subprocess.run(["git", *extra, "commit", "-q", "--allow-empty", *(["-S"] if signiert else []), "-m", msg],
                       cwd=JARVIS, capture_output=True, text=True)
    if r.returncode != 0:
        abbruch(f"commit {msg}: {r.stderr[-300:]}")
    return git("rev-parse", "HEAD")


git("init", "-q", "-b", "master")
(JARVIS / ".gitignore").write_text("data/\n")
(JARVIS / "backend").mkdir()
(JARVIS / "backend" / "main.py").write_text("print('alt')\n")
A = commit("alt")
(JARVIS / "backend" / "main.py").write_text("print('neu')\n")
(JARVIS / "backend" / "neu.py").write_text("1\n")
B = commit("neu")
git("checkout", "-q", A)
git("checkout", "-q", "-B", "master", A)

DATA = JARVIS / "data"
(DATA / "documents").mkdir(parents=True)
(DATA / "logs").mkdir()
(DATA / "settings.json").write_text('{"a": 1}\n')
(DATA / "logs" / "gross.jsonl").write_text("x" * 50000)
(DATA / "documents" / "offen.pdf").write_text("offen")
(DATA / "documents" / "geheim.pdf").write_text("sensibel")
DRAUSSEN = TMP / "draussen"
DRAUSSEN.mkdir()
(DRAUSSEN / "geheim").write_text("nur root")
os.symlink(DRAUSSEN / "geheim", DATA / "verweis")             # vom Dienst angelegt: nie verfolgen
(DATA / "documents" / ".owners.json").write_text(json.dumps(
    {"offen.pdf": {"user": "u"}, "geheim.pdf": {"user": "u", "sensibel": True}, "../boese": {"sensibel": True}}))

sys.path.insert(0, str(ROOT))
_cfg = types.ModuleType("backend.config")
_cfg.config = types.SimpleNamespace()
sys.modules.setdefault("backend.config", _cfg)
from backend.broker import code_schutz as cs  # noqa: E402
from backend.broker import rueckweg as R  # noqa: E402

# ── Positivkontrolle: Sandkasten wirkt, git laeuft als "root" (Pruefer selbst) ─────
if R.PROJECT_ROOT != JARVIS or R.ablage() != ABLAGE or cs.KONF != KONF:
    abbruch(f"Sandkasten nicht wirksam: {R.PROJECT_ROOT} {R.ablage()} {cs.KONF}")
if not R._schutz_an():
    abbruch("Code-Schutz im Sandkasten nicht erkannt (.git nicht 'root'-eigen?)")
if R.kopf() != A:
    abbruch("Ausgangsstand nicht A")
DIENST = []
R._dienst = lambda aktion, *e, still=False: (DIENST.append((aktion, *e)),
                                             subprocess.CompletedProcess([], 0, "inactive", ""))[1]
R._gesund = lambda: True
# Abgleich mit GitHub (A2): in allen Abschnitten ausser 5d ist der neue Stand die Spitze
# (das Update holt sie). 5d misst den Abgleich selbst und die echte Abfrage.
ECHT_SPITZE = R.github_spitze
R.github_spitze = lambda k: R.kopf()
# Reserve (1 GB) haengt sonst am freien Platz DIESES Rechners (/tmp als tmpfs: 941 MB frei,
# Abbruch). Die Platzpruefung selbst misst Abschnitt 4 mit free=10.
R.RESERVE = 1024 * 1024
cs.eigner_setzen = lambda nur_code=False: 0
cs.bytecode_erneuern = lambda verwerfen=False: None


def still(f, *a, **k):
    """Ruft ohne Ausgabe. Ein unerwarteter Wurf (kein Fehler des Moduls) wird zum Ergebnis
    ``ok: False`` – die folgende Pruefung meldet ihn als FAIL statt den Lauf abzubrechen."""
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            return f(*a, **k)
        except R.Fehler:
            raise
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "wurf": f"{type(e).__name__}: {e}"}


def lies(p):
    """Inhalt oder None – ein fehlender Stand ist ein FAIL, kein Absturz."""
    try:
        return Path(p).read_text()
    except OSError:
        return None


def _abgebrochen(art, wert, tb):
    """Absturz NACH der Positivkontrolle: mit Bilanz enden. Die Gegenprobe zaehlt diese
    Zeile bewusst NICHT als Biss (Register: ein Absturz hat nicht gebissen)."""
    import traceback
    traceback.print_exception(art, wert, tb)
    print(f"  ABGEBROCHEN {art.__name__}: {wert}")
    print(f"\nERGEBNIS: {OK} OK, {FAIL} FAIL (abgebrochen)")
    shutil.rmtree(TMP, ignore_errors=True)
    sys.stdout.flush()   # os._exit leert keine Puffer – sonst fehlt die Bilanz
    os._exit(1)


sys.excepthook = _abgebrochen


def ino(p):
    return os.lstat(p).st_ino


# ── 1. Sicherung ─────────────────────────────────────────────────────────────
print("1. Sicherung vor dem Update")
e1 = still(R.sichern, A, wer="max.muster")
S1 = ABLAGE / e1.get("name", "-")
st1 = R._stand_lesen(S1) or {}
check("Stand angelegt, Name traegt den Commit", e1.get("ok") and S1.is_dir() and e1["name"].endswith(A[:8]), e1)
check("Ablage nur fuer den Eigentuemer (0700)", (os.stat(ABLAGE).st_mode & 0o777) == 0o700, oct(os.stat(ABLAGE).st_mode))
check("stand.json: Commit, Art, Ausloeser, laufend gesichert",
      st1.get("vorher") == A and st1.get("art") == "update" and st1.get("wer") == "max.muster"
      and st1.get("dienst_gestoppt") is False, st1)
check("data/ vollstaendig", lies(S1 / "data/settings.json") == '{"a": 1}\n'
      and (S1 / "data/logs/gross.jsonl").stat().st_size == 50000 and (S1 / "data/documents/offen.pdf").is_file())
check("sensible Ablage nicht gesichert, Register schon", not (S1 / "data/documents/geheim.pdf").exists()
      and (S1 / "data/documents/.owners.json").is_file())
check("alte Fassung als Ordner = genau der Commit",
      lies(S1 / "code/backend/main.py") == "print('alt')\n" and not (S1 / "code/backend/neu.py").exists()
      and not (S1 / "code/data").exists())
check("Verweis als Verweis gesichert, nicht verfolgt", (S1 / "data/verweis").is_symlink()
      and os.readlink(S1 / "data/verweis") == str(DRAUSSEN / "geheim"))
check("Zeit auf die Nanosekunde, Rechte uebernommen",
      os.stat(S1 / "data/settings.json").st_mtime_ns == os.stat(DATA / "settings.json").st_mtime_ns
      and os.stat(S1 / "data/settings.json").st_mode == os.stat(DATA / "settings.json").st_mode)
check("kein Rest eines halben Laufs", not [n for n in os.listdir(ABLAGE) if n.startswith(".")], os.listdir(ABLAGE))

# ── 2. Harte Verweise, vorige Staende unberuehrt ─────────────────────────────
print("2. Zweiter Stand teilt Unveraendertes")
# Gleiche Groesse, gleiche SEKUNDE wie der gesicherte Stand – nur die Nanosekunden unterscheiden
alt_ns = os.stat(DATA / "settings.json").st_mtime_ns
(DATA / "settings.json").write_text('{"a": 2}\n')
os.utime(DATA / "settings.json", ns=(alt_ns + 1000, alt_ns + 1000))
if os.stat(DATA / "settings.json").st_mtime_ns // 10**9 != alt_ns // 10**9 or alt_ns % 10**9 > 10**9 - 2000:
    abbruch("Messaufbau: dieselbe Sekunde liess sich nicht herstellen")
time.sleep(1.1)
e2 = still(R.sichern, A)
S2 = ABLAGE / e2.get("name", "-")
check("unveraenderte Datei ist ein harter Verweis auf den vorigen Stand",
      S2.is_dir() and ino(S2 / "data/logs/gross.jsonl") == ino(S1 / "data/logs/gross.jsonl"))
check("geaenderte Datei nicht", ino(S2 / "data/settings.json") != ino(S1 / "data/settings.json")
      and (S2 / "data/settings.json").read_text() == '{"a": 2}\n')
(DATA / "logs" / "gross.jsonl").write_text("y" * 50000)   # gleiche Groesse, anderer Inhalt
os.utime(DATA / "logs" / "gross.jsonl", (time.time() + 5, time.time() + 5))
d = R._stand_lesen(S2)
d["zeit"] = int(time.time())
R._stand_schreiben(S2, d)
(DATA / "documents" / "offen.pdf").unlink()
check("Abschluss gelingt", still(R.abschliessen, e2["name"]) is True)
check("in der Quelle Geloeschtes faellt aus dem Stand, nicht aus dem vorigen",
      not (S2 / "data/documents/offen.pdf").exists() and (S1 / "data/documents/offen.pdf").is_file())
(DATA / "documents" / "offen.pdf").write_text("offen")
check("Abschluss holt die Aenderung in seinen Stand", (S2 / "data/logs/gross.jsonl").read_text()[:1] == "y")
check("… und laesst den vorigen Stand unberuehrt (kein --inplace ueber den Verweis)",
      (S1 / "data/logs/gross.jsonl").read_text()[:1] == "x")
check("Stand gilt jetzt als bei gestopptem Dienst gesichert", (R._stand_lesen(S2) or {}).get("dienst_gestoppt") is True)

# ── 3. Aufbewahrung ──────────────────────────────────────────────────────────
print("3. Aufbewahrung")
KONF.write_text("CODE_SCHUTZ=an\nRUECKWEG_ANZAHL=2\nRUECKWEG_HALTEN=0\n")
(ABLAGE / ".20990101-000000-abcdef01.neu").mkdir()
time.sleep(1.1)
e3 = still(R.sichern, A)
namen = [x["name"] for x in R.staende()]
check("nur die letzten zwei bleiben, der aelteste faellt", namen == [e2["name"], e3["name"]], namen)
check("Rest eines abgebrochenen Laufs faellt", not (ABLAGE / ".20990101-000000-abcdef01.neu").exists())
time.sleep(1.1)
e4 = still(R.sichern, A, behalten={e2["name"]})
namen = [x["name"] for x in R.staende()]
# ANZAHL=2 heisst sonst: e2 faellt. Mit behalten bleibt er, und die zwei juengsten dazu.
check("behalten schuetzt einen alten Stand", namen == [e2["name"], e3["name"], e4["name"]], namen)
KONF.write_text("CODE_SCHUTZ=an\nRUECKWEG_ANZAHL=3\nRUECKWEG_HALTEN=0\n")

# ── 4. Keine Sicherung ───────────────────────────────────────────────────────
print("4. Abgeschaltet, kein Platz, fremde Ablage")
vorher = sorted(os.listdir(ABLAGE))
time.sleep(1.1)   # eigene Sekunde: sonst scheitert ein falsches sichern an "gibt es schon"
KONF.write_text("CODE_SCHUTZ=an\nRUECKWEG=aus\n")
try:
    aus = still(R.sichern, A)
except R.Fehler as e:
    aus = {"ok": False, "error": str(e)}
check("RUECKWEG=aus: nichts gesichert, ok", aus == {"ok": True, "aus": True}
      and sorted(os.listdir(ABLAGE)) == vorher, aus)
KONF.write_text("CODE_SCHUTZ=an\nRUECKWEG_ANZAHL=3\nRUECKWEG_HALTEN=0\n")
echt_usage = shutil.disk_usage
R.shutil.disk_usage = lambda p: types.SimpleNamespace(free=10)
try:
    still(R.sichern, A)
    check("zu wenig Platz: Abbruch", False)
except R.Fehler as e:
    check("zu wenig Platz: Abbruch mit Grund", "Platz" in str(e), e)
finally:
    R.shutil.disk_usage = echt_usage
check("… und kein Rest", sorted(os.listdir(ABLAGE)) == vorher, os.listdir(ABLAGE))
ABLAGE.chmod(0o755)
time.sleep(1.1)
try:
    still(R.sichern, A)
    check("Ablage fuer andere lesbar: Abbruch", False)
except R.Fehler as e:
    check("Ablage fuer andere lesbar: Abbruch mit diesem Grund, nichts angelegt",
          "0700" in str(e) and sorted(os.listdir(ABLAGE)) == vorher, e)
ABLAGE.chmod(0o700)
try:
    still(R.sichern, "kein-commit")
    check("ungueltiger Stand: Abbruch", False)
except R.Fehler:
    check("ungueltiger Stand: Abbruch", True)

# ── 5. Abschluss und Neustart ────────────────────────────────────────────────
print("5. Abschluss bei gestopptem Dienst")
check("zweiter Abschluss: nichts zu tun", still(R.abschliessen, e2["name"]) is False)
check("ungueltiger Name: nichts", still(R.abschliessen, "../x") is False)
d = R._stand_lesen(ABLAGE / e4["name"])
d["zeit"] = int(time.time()) - R.OFFEN_S - 10
R._stand_schreiben(ABLAGE / e4["name"], d)
check("zu alter Stand: nichts (ein spaeterer Neustart gehoert nicht zum Update)", still(R.abschliessen, e4["name"]) is False)
DIENST.clear()
echt_absch = R.abschliessen
R.abschliessen = lambda n: (_ for _ in ()).throw(R.Fehler("kaputt"))
still(R.neustart, e4["name"])
R.abschliessen = echt_absch
check("Neustart: stoppen, dann wieder starten – auch wenn der Abschluss scheitert",
      DIENST == [("stop", cs.DIENST), ("start", cs.DIENST)], DIENST)
DIENST.clear()
GESTOPPT = []
R.abschliessen = lambda n: GESTOPPT.append(DIENST[-1:]) or True
still(R.neustart, "x")
R.abschliessen = echt_absch
check("Abschluss laeuft bei gestopptem Dienst", GESTOPPT == [[("stop", cs.DIENST)]], GESTOPPT)
# Nie das echte systemd-run: ohne Namenspruefung startete sonst eine Einheit auf DIESEM
# Rechner (und ob das als Benutzer gelingt, haengt an der Umgebung – die Probe biss zufaellig)
BEFEHLE = []
echt_befehl = R.cs._befehl
R.cs._befehl = lambda argv, **k: (BEFEHLE.append(list(argv)), subprocess.CompletedProcess(argv, 0, "", ""))[1]
try:
    fremd = R.neustart_starten("../../etc")
    check("Neustart-Op lehnt fremde Namen ab, startet nichts", fremd.get("ok") is False and BEFEHLE == [], (fremd, BEFEHLE))
    BEFEHLE.clear()
    gut = R.neustart_starten(e4["name"])
    check("… gueltiger Name: genau eine Einheit, mit diesem Namen", gut.get("ok") is True and len(BEFEHLE) == 1
          and BEFEHLE[0][:1] == ["systemd-run"] and BEFEHLE[0][-2:] == ["--neustart", e4["name"]], BEFEHLE)
    # Findet der Befehl sein Modul? Die Form allein war gruen, waehrend die Einheit auf ECHT
    # sofort mit "No module named 'backend'" endete (11./12.12.2026, "-I" nahm das
    # Arbeitsverzeichnis aus sys.path). Gemessen wird der Interpreter mit GENAU den Schaltern
    # der Befehlszeile, im WorkingDirectory der Einheit, ohne geerbte Umgebung.
    argv = BEFEHLE[0] if BEFEHLE else []
    wd, rest = "", []
    for i, x in enumerate(argv):
        if x == "-p" and i + 1 < len(argv) and argv[i + 1].startswith("WorkingDirectory="):
            wd = argv[i + 1].split("=", 1)[-1]
        if x == "--" and not rest:
            rest = argv[i + 1:]
    schalter, modul = [], ""
    for i, x in enumerate(rest[1:]):
        if x == "-m":
            modul = rest[i + 2] if i + 2 < len(rest) else ""
            break
        schalter.append(x)
    if not (wd and rest and modul):
        print("ABBRUCH: Befehlszeile der Neustart-Einheit nicht lesbar:", argv)
        sys.exit(2)
    r = subprocess.run([rest[0], *schalter, "-c",
                        f"import importlib.util,sys; sys.exit(0 if importlib.util.find_spec({modul!r}) else 3)"],
                       cwd=wd, env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True)
    check(f"… der Befehl findet {modul} in seinem Arbeitsverzeichnis (Schalter {schalter})",
          r.returncode == 0, (r.returncode, r.stderr[-300:]))
finally:
    R.cs._befehl = echt_befehl

# ── 5b. Vorlaeufige Staende (Befund Q14) ────────────────────────────────────
print("5b. Vom Dienst angeforderte Staende (Befund Q14)")
for s_ in R.staende():
    cs._weg(ABLAGE / s_["name"])
KONF.write_text("CODE_SCHUTZ=an\nRUECKWEG_ANZAHL=3\nRUECKWEG_HALTEN=0\n")
for _ in range(3):
    time.sleep(1.1)
    still(R.sichern, A)
FEST = [x["name"] for x in R.staende()]
if len(FEST) != 3 or R.kopf() != A:
    abbruch(f"Messaufbau 5b: drei feste Staende auf A erwartet: {FEST} {R.kopf()[:8]}")
VORL = []
for _ in range(4):                       # mehr Aufrufe, als RUECKWEG_ANZAHL Staende erlaubt
    time.sleep(1.1)
    VORL.append(still(R.sichern, A, vom_dienst=True).get("name"))
namen = [x["name"] for x in R.staende()]
check("Q14: vier Sicherungen des Dienstes verdraengen keinen festen Stand", all(n in namen for n in FEST), namen)
check("Q14: von den vorlaeufigen bleibt nur der juengste", [n for n in namen if n not in FEST] == VORL[-1:], (namen, VORL))
check("Q14: der Stand ist als vorlaeufig vermerkt", (R._stand_lesen(ABLAGE / str(VORL[-1])) or {}).get("vorlaeufig") is True)
check("Q14: ohne Update (Code unveraendert) keine Bestaetigung", still(R.bestaetigen, VORL[-1]) is False
      and (R._stand_lesen(ABLAGE / str(VORL[-1])) or {}).get("vorlaeufig") is True and [x["name"] for x in R.staende()] == namen)
git("checkout", "-q", "-B", "master", B)                  # das Update A -> B
check("Q14: nach dem Update bestaetigt", still(R.bestaetigen, VORL[-1]) is True)
d = R._stand_lesen(ABLAGE / str(VORL[-1])) or {}
namen = [x["name"] for x in R.staende()]
check("Q14: bestaetigt = fest, mit Zielstand", "vorlaeufig" not in d and d.get("nach") == B and d.get("bestaetigt"), d)
check("Q14: ERST die Bestaetigung verdraengt den aeltesten festen Stand", namen == FEST[1:] + VORL[-1:], namen)
check("Q14: ein fester Stand wird nicht noch einmal bestaetigt", still(R.bestaetigen, VORL[-1]) is False)
# Rueckwaerts ist kein Update: Stand auf B, Code zurueck auf A (B ist kein Vorfahre von A)
time.sleep(1.1)
vb = still(R.sichern, B, vom_dienst=True).get("name")
git("checkout", "-q", "-B", "master", A)
check("Q14: Code auf einem Vorgaenger (kein Nachfahre): keine Bestaetigung", still(R.bestaetigen, vb) is False)
# Mit Signatur-Anker: unsignierter Nachfahre bestaetigt nicht
time.sleep(1.1)
va = still(R.sichern, A, vom_dienst=True).get("name")
git("checkout", "-q", "-B", "master", B)
(JARVIS / "backend/main.py").write_text("print('q14 unsigniert')\n")
QU = commit("q14 unsigniert", signiert=False)
anker = TMP / "signers_q14"
anker.write_text('rel namespaces="git" %s\n' % " ".join((TMP / "gut.pub").read_text().split()[:2]))
anker.chmod(0o644)
cs.SIGNERS = anker
try:
    erg = still(R.bestaetigen, va)
except R.Fehler as e:
    erg = str(e)
check("Q14: mit Anker bestaetigt ein unsignierter Stand nicht", erg is not True
      and (R._stand_lesen(ABLAGE / str(va)) or {}).get("vorlaeufig") is True, erg)
# B hat oben schon bestaetigt (A2: hoechstens einmal) – ein neuer signierter Stand
git("checkout", "-q", "-B", "master", B)
(JARVIS / "backend/main.py").write_text("print('q14 signiert')\n")
commit("q14 signiert")
check("Q14: Positivkontrolle: signierter Nachfahre mit Anker bestaetigt", still(R.bestaetigen, va) is True)
cs.SIGNERS = TMP / "keine_signers"
git("checkout", "-q", "-B", "master", A)
# Neustart nach dem Update bestaetigt (unter der Sperre)
time.sleep(1.1)
vn = still(R.sichern, A, vom_dienst=True).get("name")
git("checkout", "-q", "-B", "master", B)
(JARVIS / "backend/main.py").write_text("print('q14 neustart')\n")
commit("q14 neustart")
R_absch = R.abschliessen
R.abschliessen = lambda n: True
SPERRE_BEIM_BEST = []
R_best = R.bestaetigen


def _best_mit_blick(n):
    import fcntl
    fd = os.open(os.environ["JARVIS_CODE_SPERRE"], os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        SPERRE_BEIM_BEST.append("frei")
    except OSError:
        SPERRE_BEIM_BEST.append("gehalten")
    finally:
        os.close(fd)
    return R_best(n)


R.bestaetigen = _best_mit_blick
still(R.neustart, vn)
R.bestaetigen, R.abschliessen = R_best, R_absch
check("Q14: der Neustart nach dem Update bestaetigt den Stand", "vorlaeufig" not in (R._stand_lesen(ABLAGE / str(vn)) or {"vorlaeufig": 1}))
check("Q14: … und haelt dabei die Sperre", SPERRE_BEIM_BEST == ["gehalten"], SPERRE_BEIM_BEST)
git("checkout", "-q", "-B", "master", A)
# Die Op des Dienstes: vorlaeufig und unter der Sperre
for k_, v_ in (("JARVIS_BROKER_POLICY", TMP / "policy.json"), ("JARVIS_BROKER_AUDIT", TMP / "audit.jsonl"),
               ("JARVIS_BROKER_FREIGABE_KEY", TMP / "freigabe.key"), ("JARVIS_BROKER_FREIGABE_STATE", TMP / "freigabe.state")):
    os.environ[k_] = str(v_)
from backend.broker import meta, policy  # noqa: E402
if not str(policy.AUDIT_FILE).startswith(str(TMP)):
    abbruch(f"Audit der Meta-Op zeigt aus dem Sandkasten: {policy.AUDIT_FILE}")
AUFRUFE = []
R_sichern = R.sichern


def _sichern_mit_blick(*a, **k):
    import fcntl
    fd = os.open(os.environ["JARVIS_CODE_SPERRE"], os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        AUFRUFE.append((k.get("vom_dienst"), "frei"))
    except OSError:
        AUFRUFE.append((k.get("vom_dienst"), "gehalten"))
    finally:
        os.close(fd)
    return {"ok": True, "name": "x"}


R.sichern = _sichern_mit_blick
meta_vd = meta.vom_dienst
meta.vom_dienst = lambda peer: (True, "")
try:
    erg = meta.behandeln("broker.rueckweg_sichern", {"by": "system"}, peer="pid=1")
finally:
    R.sichern, meta.vom_dienst = R_sichern, meta_vd
check("Q14: Op des Dienstes sichert vorlaeufig und unter der Sperre", erg.get("ok") is True and AUFRUFE == [(True, "gehalten")],
      (erg, AUFRUFE))
for s_ in R.staende():
    cs._weg(ABLAGE / s_["name"])

# ── 5c. Mindesthaltedauer und Mail bei gehaeuften Bestaetigungen ─────────────
print("5c. Mindesthaltedauer, Mail bei mehreren Bestaetigungen binnen 24 Stunden")
for s_ in R.staende():
    cs._weg(ABLAGE / s_["name"])
git("checkout", "-q", "-B", "master", A)
KONF.write_text("CODE_SCHUTZ=an\nRUECKWEG_ANZAHL=2\n")
check("Haltedauer: ohne Eintrag gilt die Vorgabe 7 Tage", cs.konf().get("RUECKWEG_HALTEN") == "7"
      and R.halten_s() == 7 * 86400, cs.konf())
KONF.write_text("CODE_SCHUTZ=an\nRUECKWEG_ANZAHL=2\nRUECKWEG_HALTEN=7\n")
H = []
for _ in range(3):
    time.sleep(1.1)
    H.append(still(R.sichern, A)["name"])
namen = [x["name"] for x in R.staende()]
check("Haltedauer: drei junge feste Staende bleiben trotz ANZAHL=2", namen == H, namen)
d = R._stand_lesen(ABLAGE / H[0])
d["zeit"] = int(time.time()) - 8 * 86400
R._stand_schreiben(ABLAGE / H[0], d)
d = R._stand_lesen(ABLAGE / H[1])
d["zeit"], d["bestaetigt"] = int(time.time()) - 8 * 86400, int(time.time()) - 3600
R._stand_schreiben(ABLAGE / H[1], d)
time.sleep(1.1)
H.append(still(R.sichern, A)["name"])
namen = [x["name"] for x in R.staende()]
check("Haltedauer: ein Stand ueber der Frist faellt (Positivkontrolle der Aufbewahrung)", H[0] not in namen, namen)
check("Haltedauer: angelegt vor 8 Tagen, aber vor einer Stunde bestaetigt: bleibt", H[1] in namen, namen)
check("Haltedauer: die jungen bleiben", all(n in namen for n in H[2:]), namen)
# Der Angriff aus Befund Q14 ohne Code-Schutz: der Dienst legt Nachfahren an und laesst
# vier Mal bestaetigen. Der echte Stand vor dem Update (ECHT_STAND) muss bleiben.
for s_ in R.staende():
    cs._weg(ABLAGE / s_["name"])
time.sleep(1.1)
ECHT_STAND = still(R.sichern, A)["name"]
d = R._stand_lesen(ABLAGE / ECHT_STAND)
d["bestaetigt"] = int(time.time()) - 2 * 86400      # vor zwei Tagen: zaehlt nicht zu den 24 Stunden
R._stand_schreiben(ABLAGE / ECHT_STAND, d)
MAILS = []
R_mail = R._mail
R._mail = lambda anzahl, zeilen, tage: MAILS.append((anzahl, zeilen, tage))
try:
    best = []
    for i in range(4):
        time.sleep(1.1)
        v = still(R.sichern, R.kopf(), vom_dienst=True)["name"]
        (JARVIS / "backend/main.py").write_text(f"print('nachfahre {i}')\n")
        commit(f"nachfahre {i}")
        best.append(still(R.bestaetigen, v))
        if i == 0:
            check("Mail: eine Bestaetigung allein meldet nichts", MAILS == [], MAILS)
finally:
    R._mail = R_mail
namen = [x["name"] for x in R.staende()]
check("Messaufbau: alle vier Bestaetigungen gingen durch", best == [True] * 4, best)
check("Q14-Rest: vier erzwungene Bestaetigungen verdraengen den echten Stand nicht", ECHT_STAND in namen, namen)
check("Mail: ab der zweiten Bestaetigung binnen 24 Stunden je eine Mail", [m[0] for m in MAILS] == [2, 3, 4], MAILS)
check("Mail: nennt Staende und Haltedauer", MAILS and MAILS[-1][2] == 7 and "->" in MAILS[-1][1], MAILS[-1:])
# Der echte Versandweg: Quelle "sicherheit", Texte aus mvm.*
import backend as _pkg  # noqa: E402
GESENDET = []
_fake = types.SimpleNamespace(konf=lambda: {"sprache": "de"},
                              text=lambda key, vorgabe, sp, **w: key + "|" + vorgabe.format(**w),
                              senden=lambda q, b, t: GESENDET.append((q, b, t)))
_alt_mod, _alt_attr = sys.modules.get("backend.mail_meldung"), getattr(_pkg, "mail_meldung", None)
_alt_uid = R.os.geteuid
sys.modules["backend.mail_meldung"] = _fake
_pkg.mail_meldung = _fake
R.os.geteuid = lambda: 0
try:
    R._mail(2, "  x: a -> b", 7)
finally:
    R.os.geteuid = _alt_uid
    if _alt_mod is not None:
        sys.modules["backend.mail_meldung"] = _alt_mod
    else:
        sys.modules.pop("backend.mail_meldung", None)
    if _alt_attr is not None:
        _pkg.mail_meldung = _alt_attr
    else:
        delattr(_pkg, "mail_meldung")
check("Mail: geht ueber die Quelle sicherheit mit den Texten mvm.rueckweg_haeufung_*",
      len(GESENDET) == 1 and GESENDET[0][0] == "sicherheit"
      and GESENDET[0][1].startswith("mvm.rueckweg_haeufung_betreff|")
      and GESENDET[0][2].startswith("mvm.rueckweg_haeufung_text|") and "  x: a -> b" in GESENDET[0][2], GESENDET)
echt_usage = shutil.disk_usage
R.shutil.disk_usage = lambda p: types.SimpleNamespace(free=10)
try:
    still(R.sichern, R.kopf())
    check("zu wenig Platz: Grund nennt die Haltedauer", False)
except R.Fehler as e:
    check("zu wenig Platz: Grund nennt die Haltedauer", "RUECKWEG_HALTEN" in str(e), e)
finally:
    R.shutil.disk_usage = echt_usage
for s_ in R.staende():
    cs._weg(ABLAGE / s_["name"])
git("checkout", "-q", "-B", "master", A)
KONF.write_text("CODE_SCHUTZ=an\nRUECKWEG_ANZAHL=3\nRUECKWEG_HALTEN=0\n")

# ── 5d. Abgleich mit GitHub (Befund Q14, A2) ─────────────────────────────────
print("5d. Abgleich mit GitHub vor der Bestaetigung")
SPITZE, GEFRAGT = [B], []


def _spitze(k):
    GEFRAGT.append(dict(k))
    if isinstance(SPITZE[0], Exception):
        raise SPITZE[0]
    return SPITZE[0]


def vorl(n):
    return (R._stand_lesen(ABLAGE / str(n)) or {}).get("vorlaeufig") is True


R.github_spitze = _spitze
try:
    time.sleep(1.1)
    g1 = still(R.sichern, A, vom_dienst=True).get("name")
    git("checkout", "-q", "-B", "master", B)
    check("A2: Positivkontrolle: Update auf die Spitze von GitHub bestaetigt", still(R.bestaetigen, g1) is True
          and len(GEFRAGT) == 1 and GEFRAGT[-1:] == [cs.konf()], GEFRAGT)
    time.sleep(1.1)
    g2 = still(R.sichern, B, vom_dienst=True).get("name")
    (JARVIS / "backend/main.py").write_text("print('eigener nachfahre')\n")
    EIGEN = commit("eigener nachfahre")
    check("A2: eigener Nachfahre des Dienstes (nicht auf GitHub): keine Bestaetigung",
          still(R.bestaetigen, g2) is False and vorl(g2), R._stand_lesen(ABLAGE / str(g2)))
    git("checkout", "-q", "-B", "master", A)
    time.sleep(1.1)
    g3 = still(R.sichern, A, vom_dienst=True).get("name")
    git("checkout", "-q", "-B", "master", B)
    vorher_n = len(GEFRAGT)
    check("A2: ein Stand bestaetigt hoechstens einmal (B hat schon bestaetigt)",
          still(R.bestaetigen, g3) is False and vorl(g3), R._stand_lesen(ABLAGE / str(g3)))
    check("A2: … ohne GitHub zu fragen", len(GEFRAGT) == vorher_n, GEFRAGT[vorher_n:])
    git("checkout", "-q", "-B", "master", EIGEN)
    SPITZE[:] = [R.Fehler("GitHub nicht erreichbar")]
    check("A2: GitHub nicht erreichbar: bleibt vorlaeufig", still(R.bestaetigen, g3) is False and vorl(g3))
    SPITZE[:] = [EIGEN]
    check("A2: Positivkontrolle: derselbe Stand bestaetigt, sobald er die Spitze ist",
          still(R.bestaetigen, g3) is True and not vorl(g3))
    # Entwicklungsserver: keine Bezugsquelle, kein Abgleich
    KONF.write_text("QUELLE=lokal\nCODE_SCHUTZ=an\nRUECKWEG_ANZAHL=3\nRUECKWEG_HALTEN=0\n")
    time.sleep(1.1)
    g4 = still(R.sichern, EIGEN, vom_dienst=True).get("name")
    (JARVIS / "backend/main.py").write_text("print('lokal')\n")
    commit("lokal")
    SPITZE[:] = [B]
    vorher_n = len(GEFRAGT)
    check("A2: QUELLE=lokal: bestaetigt ohne Abgleich", still(R.bestaetigen, g4) is True and len(GEFRAGT) == vorher_n,
          GEFRAGT[vorher_n:])
finally:
    R.github_spitze = lambda k: R.kopf()

# Die echte Abfrage: root fragt selbst, mit REPO aus broker.conf, ohne den Baum des Dienstes
KONF.write_text("CODE_SCHUTZ=an\nREPO=https://github.com/beispiel/jarvis.git\nBRANCH=haupt\n")
BEF, ANTWORT = [], [(0, f"{B}\trefs/heads/haupt\n")]
_bef_alt = R.cs._befehl


def _bef(argv, **kw):
    BEF.append(([str(a) for a in argv], kw))
    return subprocess.CompletedProcess(argv, ANTWORT[0][0], ANTWORT[0][1], "")


def spitze_oder_fehler():
    try:
        return ECHT_SPITZE(cs.konf())
    except R.Fehler as e:
        return "FEHLER " + str(e)


R.cs._befehl = _bef
try:
    erg = spitze_oder_fehler()
    argv, kw = BEF[-1] if BEF else ([], {})
    check("A2: Spitze per git ls-remote, Adresse und Zweig aus broker.conf", erg == B and argv[:1] == ["git"]
          and "ls-remote" in argv and argv[-2:] == ["https://github.com/beispiel/jarvis.git", "refs/heads/haupt"],
          (erg, argv))
    check("A2: … ohne Repository des Dienstes (kein -C, kein runuser, Verzeichnis /)",
          "-C" not in argv and "runuser" not in argv and kw.get("cwd") == "/", (argv, kw.get("cwd")))
    check("A2: … mit der Umgebung des Brokers (keine fremde git-Konfiguration)",
          (kw.get("umg") or {}).get("GIT_CONFIG_GLOBAL") == "/dev/null"
          and (kw.get("umg") or {}).get("GIT_CONFIG_NOSYSTEM") == "1", kw.get("umg"))
    for titel, antwort in (("Fehlercode", (128, "")), ("zwei Zeilen", (0, f"{B}\trefs/heads/haupt\n{A}\trefs/heads/haupt\n")),
                           ("anderer Zweig", (0, f"{B}\trefs/heads/master\n")), ("leer", (0, "")),
                           ("kein Commit", (0, "zzz\trefs/heads/haupt\n"))):
        ANTWORT[:] = [antwort]
        erg = spitze_oder_fehler()
        check(f"A2: unlesbare Antwort ({titel}) wirft", str(erg).startswith("FEHLER "), erg)
    # ssh-Adresse ohne Deploy Key: Grund statt Absturz, der Stand bleibt vorlaeufig
    KONF.write_text("CODE_SCHUTZ=an\nREPO=git@github.com:beispiel/jarvis.git\n")
    BEF.clear()
    R.github_spitze = ECHT_SPITZE
    try:
        grund = R._herkunft_grund(A, ABLAGE)     # A hat nie bestaetigt
    except Exception as e:  # noqa: BLE001
        grund = "WURF " + repr(e)
    finally:
        R.github_spitze = lambda k: R.kopf()
    check("A2: ssh ohne Deploy Key: Grund, kein Wurf, keine Abfrage", "Deploy Key" in str(grund) and not BEF, (grund, BEF))
finally:
    R.cs._befehl = _bef_alt
for s_ in R.staende():
    cs._weg(ABLAGE / s_["name"])
git("checkout", "-q", "-B", "master", A)
KONF.write_text("CODE_SCHUTZ=an\nRUECKWEG_ANZAHL=3\nRUECKWEG_HALTEN=0\n")

# ── 5e. Ohne Code-Schutz: kein root-git im Baum des Dienstes (K1) ────────────
print("5e. Ohne Code-Schutz: Signatur nur in der root-eigenen Broker-Quelle (K1)")
# Ohne Code-Schutz gehoert der Baum dem Dienstkonto. Gemessen wird am AUFRUF: jeder Befehl
# ueber cs._befehl und jede Konfigurationslesung ueber cs.treiber_aus wird mitgeschrieben;
# ein git ohne runuser, das im Baum des Dienstes arbeitet, ist root-git dort. runuser laeuft
# im Sandkasten als Pruefer (Attrappe mit der echten Signatur von cs._befehl).
import pwd  # noqa: E402

QUELLE_5E = WURZEL / "var/lib/jarvis-broker/quelle"
if R.QUELLE != QUELLE_5E:
    abbruch(f"Broker-Quelle zeigt aus dem Sandkasten: {R.QUELLE}")
ICH = pwd.getpwuid(os.getuid()).pw_name
BEF5E, TREIB5E = [], []
_bef_5e, _treib_5e = cs._befehl, cs.treiber_aus


def _befehl_5e(argv, *, still=False, timeout=120, umg=None, cwd=None, eingabe=None):
    argv = [str(a) for a in argv]
    BEF5E.append(argv)
    if argv[:1] == ["systemctl"]:              # dienstkonto(): User= des Dienstes
        return subprocess.CompletedProcess(argv, 0, ICH + "\n", "")
    if argv[:2] == ["runuser", "-u"] and len(argv) > 4 and argv[3] == "--":
        argv = argv[4:]                         # als "Dienstkonto" = Pruefer
    return _bef_5e(argv, still=still, timeout=timeout, umg=umg, cwd=cwd, eingabe=eingabe)


def _treiber_5e(wurzel):
    TREIB5E.append(str(wurzel))
    return _treib_5e(wurzel)


def im_dienstbaum(a):
    return a == str(JARVIS) or a.startswith(str(JARVIS) + "/")


def root_git_dienstbaum():
    """root-git (ohne runuser) mit einem Pfad im Baum des Dienstes, dazu Konfigurationslesungen dort."""
    return ([a for a in BEF5E if a[:1] == ["git"] and any(im_dienstbaum(x) for x in a)]
            + [w for w in TREIB5E if im_dienstbaum(w)])


def gerufen_in(wurzel, befehl):
    return [a for a in BEF5E if a[:1] == ["git"] and str(wurzel) in a and befehl in a]


def best_5e(name):
    """bestaetigen mit Ausgabe: (Ergebnis, Journal). Fehler -> "FEHLER …", Wurf -> "WURF …"."""
    BEF5E.clear()
    TREIB5E.clear()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            erg = R.bestaetigen(name)
        except R.Fehler as e:
            erg = "FEHLER " + str(e)
        except Exception as e:  # noqa: BLE001
            erg = "WURF " + repr(e)
    return erg, buf.getvalue()


def sichern_5e(stand):
    """Vorlaeufigen Stand anlegen – mit Code-Schutz (alte Fassung per root-git im Sandkasten)."""
    KONF.write_text("CODE_SCHUTZ=an\nRUECKWEG_ANZAHL=3\nRUECKWEG_HALTEN=0\n")
    time.sleep(1.1)
    return still(R.sichern, stand, vom_dienst=True).get("name")


def quelle_holen():
    r = subprocess.run(["git", "-C", str(QUELLE_5E), "fetch", "-q", str(JARVIS), "master"],
                       capture_output=True, text=True, env=dict(os.environ, **GENV))
    if r.returncode != 0:
        abbruch(f"Messaufbau 5e: Quelle nicht nachgezogen: {r.stderr[-200:]}")


AUS = "CODE_SCHUTZ=aus\nRUECKWEG_ANZAHL=3\nRUECKWEG_HALTEN=0\n"
for s_ in R.staende():
    cs._weg(ABLAGE / s_["name"])
git("checkout", "-q", "-B", "master", A)
e1_ = sichern_5e(A)
(JARVIS / "backend/main.py").write_text("print('5e signiert')\n")
C5 = commit("5e signiert")
QUELLE_5E.parent.mkdir(parents=True, exist_ok=True)
r_ = subprocess.run(["git", "clone", "-q", str(JARVIS), str(QUELLE_5E)], capture_output=True, text=True,
                    env=dict(os.environ, **GENV))
if r_.returncode != 0 or not e1_:
    abbruch(f"Messaufbau 5e: Quelle/Stand fehlt: {r_.stderr[-200:]} {e1_}")
cs.SIGNERS = anker
cs._befehl, cs.treiber_aus = _befehl_5e, _treiber_5e
try:
    KONF.write_text(AUS)
    if R._schutz_an():
        abbruch("Messaufbau 5e: Code-Schutz gilt trotz CODE_SCHUTZ=aus als an")
    erg, jour = best_5e(e1_)
    # Positivkontrolle: die Messung sieht Aufrufe (Dienstkonto-git laeuft ueber runuser) und
    # die Pruefung in der Quelle – sonst waere "kein root-git im Dienstbaum" trivial wahr
    if not any(a[:2] == ["runuser", "-u"] for a in BEF5E):
        abbruch(f"Positivkontrolle 5e: kein git ueber das Dienstkonto mitgeschrieben – die Messung sieht nichts: {BEF5E}")
    check("K1: ohne Code-Schutz bestaetigt ein signierter Stand aus der Broker-Quelle", erg is True, (erg, jour[-300:]))
    check("K1: … Signatur in der Broker-Quelle geprueft (verify-commit dort)",
          bool(gerufen_in(QUELLE_5E, "verify-commit")), BEF5E)
    check("K1: … kein root-git im Baum des Dienstes", root_git_dienstbaum() == [], root_git_dienstbaum())

    # Commit nicht in der Quelle: fail-closed mit Grund, nie im Dienstbaum nachsehen
    e2_ = sichern_5e(C5)
    (JARVIS / "backend/main.py").write_text("print('5e nicht in der quelle')\n")
    D5 = commit("5e nicht in der quelle")
    KONF.write_text(AUS)
    erg, jour = best_5e(e2_)
    check("K1: Stand nicht in der Broker-Quelle: bleibt vorlaeufig", erg is False and vorl(e2_), (erg, jour[-300:]))
    check("K1: … mit Grund im Journal", "liegt nicht in der signierten Broker-Quelle" in jour, jour[-300:])
    check("K1: … kein root-git im Baum des Dienstes", root_git_dienstbaum() == [], root_git_dienstbaum())

    # In der Quelle, aber unsigniert: wirft, bleibt vorlaeufig
    e3_ = sichern_5e(D5)
    (JARVIS / "backend/main.py").write_text("print('5e unsigniert')\n")
    E5 = commit("5e unsigniert", signiert=False)
    quelle_holen()
    KONF.write_text(AUS)
    erg, jour = best_5e(e3_)
    check("K1: unsignierter Stand in der Quelle: keine Bestaetigung", erg is not True and vorl(e3_), (erg, jour[-300:]))
    check("K1: … geprueft in der Quelle, kein root-git im Dienstbaum",
          bool(gerufen_in(QUELLE_5E, "verify-commit")) and root_git_dienstbaum() == [], (BEF5E, root_git_dienstbaum()))

    # Quelle fremd beschreibbar: kein Vertrauen, kein git dort
    e4_ = sichern_5e(E5)
    (JARVIS / "backend/main.py").write_text("print('5e fremde quelle')\n")
    commit("5e fremde quelle")
    quelle_holen()
    (QUELLE_5E / ".git" / "config").chmod(0o666)
    KONF.write_text(AUS)
    erg, jour = best_5e(e4_)
    check("K1: fremd beschreibbare Broker-Quelle: bleibt vorlaeufig, kein git dort",
          erg is False and vorl(e4_) and not [a for a in BEF5E if a[:1] == ["git"] and str(QUELLE_5E) in a],
          (erg, jour[-300:], BEF5E))
    (QUELLE_5E / ".git" / "config").chmod(0o644)
    erg, jour = best_5e(e4_)
    check("K1: Positivkontrolle: dieselbe Quelle root-eigen -> bestaetigt", erg is True, (erg, jour[-300:]))

    # Code-Schutz an, aber .git/config des Baums fremd beschreibbar: gilt als aus
    e5_ = sichern_5e(R.kopf())
    (JARVIS / "backend/main.py").write_text("print('5e config fremd')\n")
    commit("5e config fremd")
    quelle_holen()
    (JARVIS / ".git" / "config").chmod(0o664)
    try:
        KONF.write_text("CODE_SCHUTZ=an\nRUECKWEG_ANZAHL=3\nRUECKWEG_HALTEN=0\n")
        if R._schutz_an():
            abbruch("Messaufbau 5e: fremd beschreibbare .git/config gilt als root-eigen")
        erg, jour = best_5e(e5_)
        check("K1: CODE_SCHUTZ=an, .git/config fremd beschreibbar: bestaetigt ueber die Quelle",
              erg is True and bool(gerufen_in(QUELLE_5E, "verify-commit")), (erg, jour[-300:]))
        check("K1: … kein root-git im Baum des Dienstes", root_git_dienstbaum() == [], root_git_dienstbaum())
    finally:
        (JARVIS / ".git" / "config").chmod(0o644)

    # Ohne Signatur-Anker (Bestand): wie bisher ohne Pruefung, und auch dann kein root-git
    cs.SIGNERS = TMP / "keine_signers"
    e6_ = sichern_5e(R.kopf())
    (JARVIS / "backend/main.py").write_text("print('5e ohne anker')\n")
    commit("5e ohne anker", signiert=False)
    KONF.write_text(AUS)
    erg, jour = best_5e(e6_)
    check("K1: ohne Anker bestaetigt wie bisher, kein root-git im Dienstbaum",
          erg is True and root_git_dienstbaum() == [], (erg, jour[-300:], root_git_dienstbaum()))
finally:
    cs._befehl, cs.treiber_aus = _bef_5e, _treib_5e
    cs.SIGNERS = TMP / "keine_signers"
    KONF.write_text("CODE_SCHUTZ=an\nRUECKWEG_ANZAHL=3\nRUECKWEG_HALTEN=0\n")
for s_ in R.staende():
    cs._weg(ABLAGE / s_["name"])
git("checkout", "-q", "-B", "master", A)

# ── 6. Zurueck ───────────────────────────────────────────────────────────────
print("6. Zurueck auf den vorigen Stand")
for s in R.staende():
    cs._weg(ABLAGE / s["name"])
(DATA / "settings.json").write_text('{"vor": "update"}\n')
eu_alt = still(R.sichern, A)              # zwei Update-Staende: "ohne Namen" muss den JUENGSTEN nehmen
time.sleep(1.1)
eu = still(R.sichern, A)
time.sleep(1.1)
ev = still(R.sichern, A, vom_dienst=True)  # Q14: ein juengerer VORLAEUFIGER darf nicht gewaehlt werden
if not (eu_alt.get("ok") and eu.get("ok") and ev.get("ok") and eu_alt["name"] < eu["name"] < ev["name"]):
    abbruch(f"Messaufbau: zwei Update-Staende nicht hergestellt {eu_alt} {eu} {ev}")
git("merge", "-q", "--ff-only", B)                       # das "Update"
(DATA / "settings.json").write_text('{"nach": "update"}\n')   # neuer Stand schreibt um
check("Ausgang: Update eingespielt", R.kopf() == B)
DIENST.clear()
erg = still(R.zurueck, "", False, "max.muster")
check("ohne Namen: juengster FESTE Update-Stand (nicht der vorlaeufige), Programm auf den Commit", erg.get("ok") and erg["name"] == eu["name"]
      and R.kopf() == A and (JARVIS / "backend/main.py").read_text() == "print('alt')\n"
      and not (JARVIS / "backend/neu.py").exists(), erg)
check("ohne --mit-daten bleibt data/", (DATA / "settings.json").read_text() == '{"nach": "update"}\n')
check("Dienst gestoppt, Broker neu, Dienst gestartet – in dieser Folge",
      [x for x in DIENST if x[0] != "is-active"] == [("stop", cs.DIENST), ("restart", R.BROKER), ("start", cs.DIENST)],
      DIENST)
check("Rueckweg im Stand vermerkt", (R._stand_lesen(ABLAGE / eu["name"]) or {}).get("zurueck", [{}])[-1].get("von") == B)
git("merge", "-q", "--ff-only", B)
KONF.write_text("CODE_SCHUTZ=an\nRUECKWEG_ANZAHL=1\nRUECKWEG_HALTEN=0\n")
# Der Dienst ersetzt vor dem Zuruecksetzen einen Ordner durch einen Verweis nach draussen
shutil.rmtree(DATA / "logs")
os.symlink(DRAUSSEN, DATA / "logs")
erg = still(R.zurueck, eu["name"], True, "max.muster")
vor_rw = [x for x in R.staende() if x.get("art") == "vor-rueckweg"]
check("mit Daten: data/ = Sicherung", erg.get("ok") and (DATA / "settings.json").read_text() == '{"vor": "update"}\n'
      and R.kopf() == A, erg)
check("… der jetzige Stand wurde vorher gesichert (bei gestopptem Dienst)",
      len(vor_rw) == 1 and (ABLAGE / vor_rw[0]["name"] / "data/settings.json").read_text() == '{"nach": "update"}\n'
      and vor_rw[0].get("dienst_gestoppt") is True and erg.get("sicherung") == vor_rw[0]["name"], vor_rw)
check("untergeschobener Verweis: data/logs wieder ein Ordner, draussen unberuehrt",
      (DATA / "logs").is_dir() and not (DATA / "logs").is_symlink() and (DATA / "logs/gross.jsonl").is_file()
      and sorted(os.listdir(DRAUSSEN)) == ["geheim"] and (DRAUSSEN / "geheim").read_text() == "nur root")
check("… und der Zielstand ueberlebt die Aufbewahrung (ANZAHL=1)", (ABLAGE / eu["name"]).is_dir())
# Sensible Ablagen stehen in keiner Sicherung; data/ = Sicherung heisst also: weg (sie
# fielen ohnehin nach Frist). Kein Weg holt sie aus einer Sicherung zurueck.
check("sensible Ablage kommt mit dem Zuruecksetzen nicht wieder", not (DATA / "documents/geheim.pdf").exists())
KONF.write_text("CODE_SCHUTZ=an\nRUECKWEG_ANZAHL=3\nRUECKWEG_HALTEN=0\n")
# Fremd signiert: Anker eingerichtet, der Zielcommit traegt keine gueltige Signatur
git("merge", "-q", "--ff-only", B)
(JARVIS / "backend/main.py").write_text("print('unsigniert')\n")
U = commit("unsigniert", signiert=False)
(JARVIS / "backend/main.py").write_text("print('danach')\n")
commit("danach")
time.sleep(1.1)
eu2 = still(R.sichern, U)
anker = TMP / "signers"
anker.write_text('rel namespaces="git" %s\n' % " ".join((TMP / "gut.pub").read_text().split()[:2]))
anker.chmod(0o644)
cs.SIGNERS = anker
DIENST.clear()
kopf = R.kopf()
try:
    still(R.zurueck, eu2["name"])
    check("unsignierter Zielstand: Abbruch", False)
except R.Fehler as e:
    check("unsignierter Zielstand: Abbruch", "signiert" in str(e), e)
check("… nichts geaendert, Dienst nicht angefasst", R.kopf() == kopf and not [x for x in DIENST if x[0] != "is-active"], DIENST)
# Positivkontrolle derselben Pruefung: signierter Zielstand geht durch
time.sleep(1.1)
eu3 = still(R.sichern, B)
check("signierter Zielstand mit Anker: geht", still(R.zurueck, eu3["name"]).get("ok") and R.kopf() == B)
cs.SIGNERS = TMP / "keine_signers"
d = R._stand_lesen(ABLAGE / eu3["name"])
d["vorher"] = "f" * 40
R._stand_schreiben(ABLAGE / eu3["name"], d)
try:
    still(R.zurueck, eu3["name"])
    check("fehlender Commit: Abbruch", False)
except R.Fehler as e:
    check("fehlender Commit: Abbruch", "fehlt" in str(e), e)
try:
    still(R.zurueck, "20000101-000000-00000000")
    check("unbekannter Stand: Abbruch", False)
except R.Fehler:
    check("unbekannter Stand: Abbruch", True)

# ── 7. update_manager ────────────────────────────────────────────────────────
print("7. update_manager")
from backend import update_manager as um  # noqa: E402

origin = TMP / "origin.git"
subprocess.run(["git", "init", "-q", "--bare", "-b", "master", str(origin)], check=True)
git("push", "-q", str(origin), "HEAD:master")
server = TMP / "server"
subprocess.run(["git", "clone", "-q", str(origin), str(server)], check=True, env=dict(os.environ, **GENV))
git("commit", "-q", "--allow-empty", "-m", "update")
git("push", "-q", str(origin), "HEAD:master")
um.PROJECT_ROOT = server
um.SIGNATUR_ANKER = TMP / "keine_signers"
um._selbsttest = lambda branch: []
vor = git("rev-parse", "HEAD", cwd=server)
r = still(um._apply_update_gesperrt, lambda v: (_ for _ in ()).throw(RuntimeError("Platte voll")))
check("Sicherung wirft: nicht eingespielt, Grund in der Meldung",
      r.get("ok") is False and r.get("rueckweg") == "fehlt" and "Platte voll" in r.get("error", "")
      and git("rev-parse", "HEAD", cwd=server) == vor, r)
r = still(um._apply_update_gesperrt, lambda v: {"ok": False, "error": "kein rsync"})
check("Sicherung meldet Fehler: nicht eingespielt", r.get("ok") is False and "kein rsync" in r.get("error", "")
      and git("rev-parse", "HEAD", cwd=server) == vor, r)
GESEHEN = []
r = still(um._apply_update_gesperrt, lambda v: GESEHEN.append(v) or {"ok": True, "name": "20261211-000000-abcdef01"})
check("Sicherung gelingt: eingespielt, Name im Ergebnis, sie sah den Stand VOR dem Pull",
      r.get("ok") and r.get("rueckweg") == "20261211-000000-abcdef01" and GESEHEN == [vor]
      and git("rev-parse", "HEAD", cwd=server) != vor, (r, GESEHEN))
um.os.geteuid = lambda: 1000
AUFGERUFEN = []
um._rueckweg_ueber_broker = lambda v: AUFGERUFEN.append(v) or {"ok": False, "error": "Broker weg"}
um.code_schutz.gesperrt = lambda w=None: False
r = still(um.apply_update)
check("Dienst ohne Code-Schutz: Sicherung ueber den Broker, ohne sie kein Update",
      AUFGERUFEN and r.get("ok") is False and "Broker weg" in r.get("error", ""), r)
# Neustart: mit Sicherung die Neustart-Op, ohne sie der gewoehnliche
from backend import broker_client as bc  # noqa: E402
RUFE = []
bc.call_sync = lambda op, args=None, **k: RUFE.append((op, (args or {}).get("name"))) or {"ok": True}
bc.systemctl_sync = lambda *a, **k: RUFE.append(("systemctl",) + a[:2]) or {"ok": True}
# Eigenes time fuer update_manager: das Warten des Tests selbst muss echt bleiben
um.time = types.SimpleNamespace(sleep=lambda s: None, monotonic=time.monotonic, time=time.time)
um.restart_service_delayed(0, rueckweg="20261211-000000-abcdef01")
time.sleep(0.5)
check("Neustart nach Update mit Sicherung: Neustart-Op mit ihrem Namen",
      RUFE == [("broker.rueckweg_neustart", "20261211-000000-abcdef01")], RUFE)
RUFE.clear()
bc.call_sync = lambda op, args=None, **k: RUFE.append((op,)) or {"ok": False, "error": "unbekannte Op"}
um.restart_service_delayed(0, rueckweg="20261211-000000-abcdef01")
time.sleep(0.5)
check("… alter Broker: gewoehnlicher Neustart", RUFE[-1:] == [("systemctl", "restart", "jarvis.service")], RUFE)

# Broker-Seite: das Update im gesperrten Zustand haengt die Sicherung vor den Pull
VOR = []


class _Um:
    @staticmethod
    def apply_update(vor_pull=None):
        VOR.append(vor_pull("a" * 40) if vor_pull else "OHNE")
        return {"ok": False, "error": "x"}


echt_modul, echt_bereit, echt_sichern = cs._update_modul, cs._bereit, R.sichern
cs._update_modul, cs._bereit = (lambda sprache: _Um), (lambda: None)
R.sichern = lambda vorher, wer="": {"ok": True, "name": "S", "vorher": vorher, "wer": wer}
still(cs.update_anwenden, "de", wer="max.muster")
cs._update_modul, cs._bereit, R.sichern = echt_modul, echt_bereit, echt_sichern
check("… der Aufbau daneben liegt im Sandkasten und ist danach weg",
      cs.ABLAGE == TMP / "code-ablage" and cs.ABLAGE.is_dir() and not list(cs.ABLAGE.iterdir()))
check("Broker: update_anwenden sichert vor dem Pull, mit Stand und Ausloeser",
      VOR == [{"ok": True, "name": "S", "vorher": "a" * 40, "wer": "max.muster"}], VOR)
from backend.broker import meta  # noqa: E402
meta.policy.audit = lambda *a, **k: None
GERUFEN = []
R.neustart_starten = lambda name: GERUFEN.append(name) or {"ok": True}
r = meta._behandeln("broker.rueckweg_neustart", {"name": "x"}, peer="uid=0 pid=%d" % os.getpid())
check("Ops nehmen nur den Dienst an (Aufrufer ausserhalb von jarvis.service)",
      r.get("ok") is False and not GERUFEN, r)
meta.vom_dienst = lambda peer: (True, "")
r = meta._behandeln("broker.rueckweg_neustart", {"name": "x"}, peer="uid=0 pid=1")
check("… vom Dienst: Neustart-Op startet", r.get("ok") is True and GERUFEN == ["x"], (r, GERUFEN))

# ── 8. Einrichtung ───────────────────────────────────────────────────────────
print("8. Befehl und AIDE-Ausnahme")
check("einrichten schreibt beim ersten Mal", R.einrichten() is True)
check("… und danach nicht wieder", R.einrichten() is False)
bef = (WURZEL / "usr/local/sbin/jarvis-rueckweg")
check("Befehl ausfuehrbar, startet das Modul aus der Broker-Kopie",
      os.access(bef, os.X_OK) and "-m backend.broker.rueckweg" in bef.read_text()
      and f"cd {R.CODE_ROOT}" in bef.read_text())
aide = lies(WURZEL / "etc/aide/aide.conf.d/96_jarvis_rueckweg") or ""
check("AIDE nimmt beide moeglichen Ablagen aus", "!/srv/jarvis/rueckweg\n" in aide and "!/var/lib/jarvis-rueckweg\n" in aide, aide)
from backend import eigene_dateien  # noqa: E402
check("beide Dateien stehen im Register eigener Dateien",
      {"/usr/local/sbin/jarvis-rueckweg", "/etc/aide/aide.conf.d/96_jarvis_rueckweg"} <= set(eigene_dateien.PFADE))

shutil.rmtree(TMP, ignore_errors=True)
print(f"\nERGEBNIS: {OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
