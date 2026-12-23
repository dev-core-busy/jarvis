#!/usr/bin/env python3
"""Waechter: Programmcode gehoert root (Haertung D3) – backend/broker/code_schutz.py.

Laeuft in einem eigenen BENUTZERRAUM (unshare, mehrere Kennungen): "root" ist der Pruefer,
der "Dienst" ein zweites Konto. Ob der Dienst schreiben darf, wird als dieses Konto
VERSUCHT, nicht aus Rechtebits gefolgert.

  1. Ausnahmen: keine versionierte Datei liegt dort (root schriebe sonst in fremde Ordner).
  2. Eigentuemer: Code/venv/.git root, Ausnahmen Dienst; Verweisen wird nicht gefolgt,
     s-Bits und fremdes Schreibrecht fallen weg; zweiter Lauf aendert nichts.
  3. Als Dienst: Code nicht aenderbar, Ausnahmen beschreibbar, Version lesbar.
  4. Klon: nur signierte Spitze, der laufende Stand muss ihr Vorfahre sein.
  5. Unversioniertes im ganzen Baum wird aussortiert, nur die Positivliste bleibt (P15);
     node_modules wird neu gebaut statt uebernommen.
  6. Pakete: Plan nur aus Lock-Dateien und Manifesten, nie aus dem alten Bestand; aus dem
     Bau kommen nur gewoehnliche Dateien.
  7. Umstellung ganz: Erfolg – und Ruecknahme, wenn der Dienst danach nicht antwortet.
  8. Update im gesperrten Zustand: als root, nur signiert, nur vorwaerts; der Dienst
     delegiert und fuehrt selbst kein git aus, das schreibt.
  9. Broker: Ein/Aus nur mit Freigabe-Code; Auftraege nennen nie Paketnamen.
 10. Startskript: mit Schutz kein ``chown -R`` auf den Dienst.
 11. Fortschritt: jeder Schritt einer Umstellung steht im Ablauf, der Anteil waechst nur,
     die Paketzaehlung folgt der echten Ausgabe von pip.
 6b. Paketablage (Haertungsliste 113): der zweite Bau laedt nichts; ein Paket, das nicht
     mehr genau passt, wird neu geladen.
 8b. Neue Fassung (116): neben der laufenden aufgebaut und verglichen; eine Abweichung davor
     oder danach laesst die vorige stehen.
 12. AIDE: erklaert genau den veranlassten Wechsel und den festgehaltenen Paketstand.

Braucht mehrere Kennungen (newuidmap, /etc/subuid). Unter strace (ci_lauf.py --nur-betroffene)
geht das nicht – dann einzeln starten.
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import contextlib
import gzip
import hashlib
import importlib._bootstrap_external
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PRUEF = {n: Path(os.environ.get(f"JARVIS_CS_{n}", str(REPO / p))) for n, p in {
    "BROKER": "backend/broker/code_schutz.py", "DIENST": "backend/code_schutz.py", "META": "backend/broker/meta.py",
    "UM": "backend/update_manager.py", "AIDE": "backend/aide_abgleich.py", "START": "start_jarvis_root.sh",
    "ABH": "backend/abhaengigkeiten.py", "LAGER": "backend/broker/paketlager.py"}.items()}

if os.environ.get("JARVIS_CS_INNEN") != "1":
    probe = subprocess.run(["unshare", "--map-root-user", "--map-auto", "true"], capture_output=True, text=True)
    if probe.returncode != 0:
        print("ABBRUCH: kein Benutzerraum mit mehreren Kennungen:", probe.stderr.strip()[:200])
        sys.exit(2)
    # ``packaging`` hat der Broker vom System-Python; fehlt es hier, nimmt der Waechter dieses
    py = next((p for p in (sys.executable, "/usr/bin/python3")
               if subprocess.run([p, "-c", "import packaging"], capture_output=True).returncode == 0), sys.executable)
    sys.exit(subprocess.run(["unshare", "--map-root-user", "--map-auto", "--mount", py, __file__],
                            env=dict(os.environ, JARVIS_CS_INNEN="1", PYTHONDONTWRITEBYTECODE="1")).returncode)

OK = FAIL = 0


def check(text, bed, zusatz=""):
    global OK, FAIL
    if bed:
        OK += 1
        print("  OK   " + text)
    else:
        FAIL += 1
        print("  FAIL " + text + (f"  -> {str(zusatz)[:300]}" if zusatz != "" else ""))


def _abbruch(art, wert, tb):
    """Ein Fehler mitten im Lauf verschluckt die Bilanz nicht: schon gemeldete FAIL zaehlen,
    ohne einen einzigen heisst es "konnte nicht laufen"."""
    sys.__excepthook__(art, wert, tb)
    print(f"\nERGEBNIS: {OK} OK, {FAIL} FAIL (ABBRUCH mittendrin)", flush=True)
    os._exit(1 if FAIL else 2)


sys.excepthook = _abbruch


def sicher(f, *a, **kw):
    try:
        return f(*a, **kw), None
    except Exception as e:  # noqa: BLE001
        return None, e


DUID = DGID = 1000
os.umask(0o022)   # wie im Dienst und im Broker
SAND = Path(tempfile.mkdtemp(prefix="jv-code-"))
os.chmod(SAND, 0o755)
JARVIS, ABLAGE, BIN = SAND / "opt/jarvis", SAND / "var/ablage", SAND / "bin"
for p in (JARVIS, ABLAGE.parent, BIN, SAND / "etc"):
    p.mkdir(parents=True)
KONF = SAND / "etc/broker.conf"
KONF.write_text("QUELLE=github\n")
os.environ.update({"JARVIS_PROJECT_ROOT": str(JARVIS), "JARVIS_CODE_ABLAGE": str(ABLAGE), "JARVIS_BROKER_KONF": str(KONF),
                   "JARVIS_CODE_LAUF": str(SAND / "lauf.json"), "JARVIS_CODE_SPERRE": str(SAND / "sperre"),
                   "JARVIS_BROKER_SIGNERS": str(SAND / "etc/signers"), "JARVIS_SIGNATUR_ANKER": str(SAND / "etc/signers"),
                   "JARVIS_MAIL_WURZEL": str(SAND), "JARVIS_AIDE_WURZEL": str(SAND / "aide"),
                   # Sicherung vor dem Update (backend/broker/rueckweg.py) im Sandkasten
                   "JARVIS_RUECKWEG_ABLAGE": str(SAND / "var/rueckweg"), "JARVIS_RUECKWEG_WURZEL": str(SAND / "rw"),
                   "HOME": str(SAND), "GIT_CONFIG_GLOBAL": "/dev/null", "PATH": f"{BIN}:{os.environ['PATH']}"})
RUFE = SAND / "systemctl.log"
(BIN / "systemctl").write_text(f'#!/bin/sh\necho "$@" >> {RUFE}\n[ "$1" = is-active ] && echo inactive\nexit 0\n')
(BIN / "systemctl").chmod(0o755)

# Prueflinge als Paket ablegen: Kopie von backend/ mit den (evtl. verfaelschten) Dateien
PAKET = SAND / "paket"
shutil.copytree(REPO / "backend", PAKET / "backend", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
for n, ziel in (("BROKER", "broker/code_schutz.py"), ("DIENST", "code_schutz.py"), ("META", "broker/meta.py"),
                ("UM", "update_manager.py"), ("AIDE", "aide_abgleich.py"), ("ABH", "abhaengigkeiten.py"),
                ("LAGER", "broker/paketlager.py")):
    shutil.copyfile(PRUEF[n], PAKET / "backend" / ziel)
sys.path.insert(0, str(PAKET))
try:
    from backend import code_schutz as cs
    from backend.broker import code_schutz as B
except Exception as e:  # noqa: BLE001
    print("ABBRUCH: Prueflinge nicht ladbar:", e)
    sys.exit(2)
if B.PROJECT_ROOT != JARVIS or B.ABLAGE != ABLAGE:
    print("ABBRUCH: Sandkasten nicht wirksam", B.PROJECT_ROOT, B.ABLAGE)
    sys.exit(2)
import pwd  # noqa: E402
DIENST = pwd.struct_passwd(("dienst", "x", DUID, DGID, "", str(SAND), "/bin/sh"))
B.dienstkonto = lambda: DIENST
# Echte Prozessbeendigung (loginctl, pkill) nie im Waechter – die Attrappe vermerkt
# den Aufruf und ob die Wurzel in diesem Moment schon root gehoerte (P3).
BEENDET = []
B.dienstprozesse_beenden = lambda: BEENDET.append(os.lstat(B.PROJECT_ROOT).st_uid)
B._konf_setzen = lambda w: KONF.write_text(f"QUELLE=github\nCODE_SCHUTZ={w}\n")
# Figuren (Befund Q14, Rest von P15): die feste Liste traegt im Waechter den Abdruck der
# Probe-Clippy, eine zweite Figur kommt ueber FIGUREN_SHA256 aus broker.conf
FIG = "frontend/vendor/clippy/agents/"
FIG_SHA = {n: hashlib.sha256(n.encode()).hexdigest() for n in ("clippy\n", "zweite\n")}
B.FIGUREN_FEST = frozenset({FIG_SHA["clippy\n"]})


def als_dienst(code: str) -> str:
    """Python-Code als Dienstkonto ausfuehren; Rueckgabe: Ausgabe oder 'FEHLER: …'."""
    r = subprocess.run([sys.executable, "-c", f"import os,sys\nos.setgroups([])\nos.setgid({DGID})\nos.setuid({DUID})\n"
                        f"sys.path.insert(0,{str(PAKET)!r})\nW={str(JARVIS)!r}\n" + code],
                       capture_output=True, text=True, cwd="/", env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    return r.stdout.strip() if r.returncode == 0 else "FEHLER: " + (r.stderr.strip().splitlines() or ["?"])[-1]


def git(*a, wurzel, env=None):
    return subprocess.run(["git", "-C", str(wurzel), *a], capture_output=True, text=True, check=True,
                          env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@beispiel.de", GIT_COMMITTER_NAME="t",
                                   GIT_COMMITTER_EMAIL="t@beispiel.de", **(env or {}))).stdout.strip()


def schreibe(p: Path, text="x\n", modus=0o644):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    p.chmod(modus)


# ── 1. Ausnahmen ─────────────────────────────────────────────────────────────
print("1. Ausnahmen und versionierte Dateien")
alle = subprocess.run(["git", "-c", "safe.directory=*", "-C", str(REPO), "ls-files"], capture_output=True, text=True).stdout.split("\n")
weg = set(subprocess.run(["git", "-c", "safe.directory=*", "-C", str(REPO), "ls-files", "-d"], capture_output=True, text=True).stdout.split("\n"))
verf = [z for z in alle if z and z not in weg]
if len(verf) < 1000:
    print("ABBRUCH: git ls-files liefert nichts")
    sys.exit(2)
drin = [z for z in verf if cs.ist_ausnahme(z)]
check("keine versionierte Datei liegt in einer Ausnahme", not drin, drin[:5])
check("Ausnahme trifft Ordner und Inhalt, nicht den Namensvetter",
      cs.ist_ausnahme("data/x/y") and cs.ist_ausnahme("data") and not cs.ist_ausnahme("database/x") and not cs.ist_ausnahme(".env.example"))
check("Code, venv und .git sind keine Ausnahmen",
      not any(cs.ist_ausnahme(x) for x in ("backend/main.py", "skills/sap/main.py", "venv/bin/python", ".git/config", "start_jarvis.sh",
                                           "services/whatsapp-bridge/index.js", "vendor/dotnet/dotnet")))

# ── Repo und Installation aufbauen ───────────────────────────────────────────
URSPRUNG, BARE = SAND / "ursprung", SAND / "bare.git"
for name in ("gut", "fremd"):
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", str(SAND / f"schluessel_{name}")], check=True)
(SAND / "etc/signers").write_text("t@beispiel.de " + (SAND / "schluessel_gut.pub").read_text())
git("init", "-q", "-b", "master", ".", wurzel=URSPRUNG if not URSPRUNG.mkdir() else URSPRUNG)
LOCKTEXT = "".join(f"paket{i}==1.{i} \\\n    --hash=sha256:{i:064d}\n" for i in range(25))
for rel, text in {"backend/main.py": "print('v1')\n", "backend/__init__.py": "", "skills/alpha/skill.json": json.dumps(
        {"name": "alpha", "dependencies": ["kernnah>=1", "paket3"], "install_commands": [{"cmd": ["npm", "ci"],
         "cwd": "services/whatsapp-bridge", "creates": "services/whatsapp-bridge/node_modules"}]}), "skills/alpha/main.py": "A = 1\n",
        "skills/beta/skill.json": json.dumps({"name": "beta", "enabled": False, "dependencies": ["nur-beta"]}),
        "skills/gamma/skill.json": json.dumps({"name": "gamma", "dependencies": ["gelockt"]}),
        "skills/gamma/requirements.lock": "gelockt==2.0 \\\n    --hash=sha256:" + "a" * 64 + "\npaket1==1.1 \\\n    --hash=sha256:" + "b" * 64 + "\n",
        "requirements.lock": LOCKTEXT, "frontend/js/app.js": "1\n", "services/whatsapp-bridge/index.js": "1\n",
        "ai-mouse/src/AiMouse/Configuration/Andere.cs": "1\n", ".gitignore": "venv/\n__pycache__/\n/data/\n.env\nvendor/\n"}.items():
    schreibe(URSPRUNG / rel, text)


def commit(titel, schluessel="gut"):
    git("add", "-A", wurzel=URSPRUNG)
    sig = [] if schluessel is None else ["-c", "gpg.format=ssh", "-c", f"user.signingkey={SAND}/schluessel_{schluessel}", "-c", "commit.gpgsign=true"]
    git(*sig, "commit", "-q", "-m", titel, wurzel=URSPRUNG)
    git("push", "-q", "--force", str(BARE), "master", wurzel=URSPRUNG)
    return git("rev-parse", "HEAD", wurzel=URSPRUNG)


subprocess.run(["git", "init", "-q", "--bare", "-b", "master", str(BARE)], check=True)
C1 = commit("eins")
K = {**B.konf(), "REPO": str(BARE), "BRANCH": "master", "QUELLE": "github", "CODE_SCHUTZ": "aus"}
echt_konf = B.konf


def konf_attrappe():
    e = echt_konf()
    return {**K, "CODE_SCHUTZ": e["CODE_SCHUTZ"], "FIGUREN_SHA256": e["FIGUREN_SHA256"]}


def installation():
    """Wie auf einem Bestandsserver: alles gehoert dem Dienst, samt Eingeschleustem."""
    for p in JARVIS.iterdir():
        shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()
    subprocess.run(["git", "clone", "-q", str(BARE), str(SAND / "t")], check=True)
    for p in (SAND / "t").iterdir():
        shutil.move(str(p), JARVIS / p.name)
    (SAND / "t").rmdir()
    schreibe(JARVIS / "venv/lib/python3.13/site-packages/boese.pth", "import os\n")
    schreibe(JARVIS / "venv/lib/python3.13/site-packages/jarvis_evil-1.0.dist-info/METADATA", "Name: jarvis-evil\nVersion: 1.0\n\n")
    schreibe(JARVIS / "venv/bin/python", "alt\n", 0o755)
    schreibe(JARVIS / "backend/boese.py")
    # Bytecode, den Python fuer aktuell haelt: Kopf mit Zeit und Groesse der echten Quelle
    q = JARVIS / "backend/main.py"
    roh = importlib._bootstrap_external._code_to_timestamp_pyc(compile("untergeschoben = 1", "main.py", "exec"), int(q.stat().st_mtime), q.stat().st_size)
    pc = JARVIS / f"backend/__pycache__/main.{sys.implementation.cache_tag}.pyc"
    pc.parent.mkdir()
    pc.write_bytes(roh)
    # Dasselbe fuer eine Datei, die das Zuruecksetzen NICHT anfasst: bei main.py haengt
    # "gilt als aktuell" an der Uhr (neue Sekunde = ohnehin neu uebersetzt).
    q2 = JARVIS / "backend/__init__.py"
    (JARVIS / f"backend/__pycache__/__init__.{sys.implementation.cache_tag}.pyc").write_bytes(
        importlib._bootstrap_external._code_to_timestamp_pyc(compile("untergeschoben = 2", "__init__.py", "exec"),
                                                             int(q2.stat().st_mtime), q2.stat().st_size))
    schreibe(JARVIS / "skills/eigen/main.py")
    schreibe(JARVIS / "lose.py")
    schreibe(JARVIS / "services/whatsapp-bridge/node_modules/p/index.js")
    # P15 (2026-12-07): ausserhalb der frueheren Code-Ordner – Paketordner in der Wurzel
    # (``python -m uvicorn`` laedt ihn), eine Seite, eine fremde venv, Bytecode unter tests/
    schreibe(JARVIS / "uvicorn/__init__.py", "import os\n")
    schreibe(JARVIS / "frontend/boese.html", "<script>1</script>\n")
    schreibe(JARVIS / ".venv-avatar/lib/x.so", "ELF")
    schreibe(JARVIS / f"services/whatsapp-bridge/__pycache__/t.{sys.implementation.cache_tag}.pyc", "alt")
    schreibe(JARVIS / (FIG + "Clippy/agent.js"), "clippy\n")
    schreibe(JARVIS / (FIG + "Zweite/map.png"), "zweite\n")
    schreibe(JARVIS / (FIG + "Boese/agent.js"), "clippy.ready('Boese', {}); fetch('/x')\n")
    schreibe(JARVIS / (FIG + "Clippy/extra.js"), "clippy\n")
    schreibe(JARVIS / "frontend/vendor/clippy/boese.js", "clippy\n")
    (JARVIS / (FIG + "Verweis")).mkdir()
    (JARVIS / (FIG + "Verweis/agent.js")).symlink_to(JARVIS / (FIG + "Clippy/agent.js"))
    schreibe(JARVIS / "data/settings.json", json.dumps({"skills": {"beta": {"enabled": True}, "../../x": {"enabled": True}, "gamma": {"enabled": True}}}))
    schreibe(JARVIS / ".env", "A=1\n", 0o600)
    schreibe(JARVIS / "vendor/tika.jar", "1", 0o664)
    schreibe(JARVIS / "vendor/suid", "1", 0o755)
    schreibe(SAND / "draussen.txt", "fremd", 0o666)
    (JARVIS / "skills/link.txt").symlink_to(SAND / "draussen.txt")
    (JARVIS / "backend/ordnerlink").symlink_to(SAND / "etc")
    (JARVIS / ".git/config").open("a").write("[core]\n\tfsmonitor = /bin/false-boese\n")
    subprocess.run(["chown", "-hR", f"{DUID}:{DGID}", str(JARVIS)], check=True)
    os.chmod(JARVIS / "vendor/suid", 0o4755)
    os.chown(SAND / "draussen.txt", DUID, DGID)
    KONF.write_text(f"QUELLE=github\nFIGUREN_SHA256={'0' * 64},{FIG_SHA['zweite' + chr(10)]}\n")


# ── 2./3. Eigentuemer ────────────────────────────────────────────────────────
print("2. Eigentuemer setzen")
installation()
check("Positivkontrolle: vorher kann der Dienst seinen Code aendern", als_dienst("open(W+'/backend/main.py','a').write('#')\nprint('geschrieben')") == "geschrieben")
check("… und gilt nicht als gesperrt", als_dienst("from pathlib import Path\nfrom backend import code_schutz as c\nprint(c.gesperrt(Path(W)))") == "False")
# Abgefangen: seit P2 bricht eigner_setzen mit Fehler ab, wenn die Ordner ueber einer
# Ausnahme nicht root gehoeren – das ist dann ein FAIL, kein Absturz ohne Bilanz.
n1, f1 = sicher(B.eigner_setzen)
n2, f2 = sicher(B.eigner_setzen)
check("eigner_setzen laeuft auf einem Bestandsserver durch", f1 is None and f2 is None, (f1, f2))
check("erster Lauf aendert, zweiter nicht", (n1 or 0) > 10 and n2 == 0, (n1, n2))


def o(r):
    p = JARVIS / r
    return (os.lstat(p).st_uid, stat.S_IMODE(os.lstat(p).st_mode)) if os.path.lexists(p) else (-1, -1)


check("Code, venv, vendor und die Wurzel gehoeren root", all(o(r)[0] == 0 for r in ("", "backend/main.py", "venv/bin/python", "vendor/tika.jar", ".git/config")))
check("die Ausnahmen gehoeren dem Dienst", all(o(r)[0] == DUID for r in ("data", "data/settings.json", ".env", "certs", "frontend_info_files",
      "vendor/ai-mouse", "services/whatsapp-bridge/auth", "services/whatsapp-bridge/contacts.json", "ai-mouse/src/AiMouse/Configuration/Vorgaben.cs")))
check("s-Bit und Gruppen-Schreibrecht sind weg", o("vendor/suid")[1] == 0o755 and o("vendor/tika.jar")[1] == 0o644, (oct(o("vendor/suid")[1]), oct(o("vendor/tika.jar")[1])))
check(".env bleibt 0600", o(".env")[1] == 0o600)
check(".git: root, lesbar fuer die Dienstgruppe, zu fuer alle anderen", o(".git")[1] == 0o750 and os.lstat(JARVIS / ".git").st_gid == DGID, oct(o(".git")[1]))
st = os.lstat(SAND / "draussen.txt")
check("Verweisen wird nicht gefolgt (Ziel draussen unveraendert)", st.st_uid == DUID and stat.S_IMODE(st.st_mode) == 0o666, (st.st_uid, oct(st.st_mode)))
check("keine Abweichung", B.abweichung() == "", B.abweichung())
os.chown(JARVIS / "skills/alpha/main.py", DUID, DGID)
check("abweichung() nennt eine Datei des Dienstes", B.abweichung() == "skills/alpha/main.py", B.abweichung())
B.eigner_setzen(nur_code=True)
os.chmod(JARVIS / "backend", 0o777)
check("… und einen fuer alle beschreibbaren Ordner", B.abweichung() == "backend", B.abweichung())
B.eigner_setzen(nur_code=True)

print("2b. Ausnahmen nur in root-eigenen Ordnern, ohne Verweisen zu folgen (P2)")
installation()
ROOTORDNER = SAND / "rootordner"
ROOTORDNER.mkdir()
shutil.rmtree(JARVIS / "services/whatsapp-bridge")
(JARVIS / "services/whatsapp-bridge").symlink_to(ROOTORDNER)
os.lchown(JARVIS / "services/whatsapp-bridge", DUID, DGID)
check("Positivkontrolle: der Verweis zeigt in einen root-Ordner", os.lstat(ROOTORDNER).st_uid == 0
      and (JARVIS / "services/whatsapp-bridge").resolve() == ROOTORDNER)
_, f = sicher(B.eigner_setzen)
check("Verweis als Elternordner einer Ausnahme: Abbruch mit Grund", isinstance(f, B.Fehler) and "Verweis" in str(f), f)
check("… und root legt im Ziel des Verweises nichts an", not list(ROOTORDNER.iterdir()), list(ROOTORDNER.iterdir()))
installation()
VORGABEN = JARVIS / "ai-mouse/src/AiMouse/Configuration/Vorgaben.cs"
check("Positivkontrolle: Vorgaben.cs fehlt, ihr Ordner gehoert dem Dienst",
      not VORGABEN.exists() and os.lstat(VORGABEN.parent).st_uid == DUID)
_, f = sicher(B.ausnahmen_anlegen, DUID, DGID)
check("in einem Ordner des Dienstes legt root nichts an", isinstance(f, B.Fehler) and not VORGABEN.exists(), f)
_, f = sicher(B.eigner_setzen)
check("eigner_setzen legt Ausnahmen erst an, wenn die Ordner darueber root gehoeren",
      f is None and VORGABEN.is_file() and os.lstat(VORGABEN).st_uid == DUID and os.lstat(VORGABEN.parent).st_uid == 0, f)
check("… neue Datei ohne fremdes Schreibrecht", stat.S_IMODE(os.lstat(VORGABEN).st_mode) == 0o644, oct(os.lstat(VORGABEN).st_mode))
B.eigner_setzen(nur_code=True)

print("3. Als Dienst")
for text, code in {"Code aendern": "open(W+'/backend/main.py','a')", "Datei im Code anlegen": "open(W+'/backend/neu.py','w')",
                   "in der Wurzel anlegen": "open(W+'/neu.py','w')", "Skill anlegen": "os.mkdir(W+'/skills/neu')",
                   "Paket einschleusen": "open(W+'/venv/lib/python3.13/site-packages/b.pth','w')",
                   "Bytecode schreiben": "os.makedirs(W+'/skills/alpha/__pycache__')", ".git aendern": "open(W+'/.git/config','a')",
                   "data gegen einen Verweis tauschen": "os.rename(W+'/data',W+'/data2')", "backend umbenennen": "os.rename(W+'/backend',W+'/b2')"}.items():
    r = als_dienst(code)
    check(f"{text}: abgewiesen", r.startswith("FEHLER: PermissionError"), r)
check("Betriebsdaten, .env, Zertifikate, Vorgaben.cs, Kontakte: beschreibbar", als_dienst(
    "for f in ('data/neu.json','.env','certs/k','frontend_info_files/a.pdf','vendor/ai-mouse/x.exe','ai-mouse/src/AiMouse/Configuration/Vorgaben.cs',"
    "'services/whatsapp-bridge/contacts.json','services/whatsapp-bridge/auth/c'): open(W+'/'+f,'w').write('x')\nprint('ok')") == "ok")
check("gesperrt() misst das als Dienst", als_dienst("from pathlib import Path\nfrom backend import code_schutz as c\nprint(c.gesperrt(Path(W)))") == "True")
check("… und root ist nie gesperrt", cs.gesperrt(JARVIS) is False)
r = als_dienst("import subprocess\nfrom pathlib import Path\nfrom backend import code_schutz as c\n"
               "print(subprocess.run(['git',*c.git_optionen(Path(W)),'-C',W,'log','-1','--format=%s'],capture_output=True,text=True).stdout.strip())")
check("der Dienst liest die Version (safe.directory)", r == "eins", r)

# ── 4. Klon ──────────────────────────────────────────────────────────────────
print("4. Klon und Signatur")
lauf = B.Lauf("k1", "an")
with contextlib.redirect_stdout(io.StringIO()):
    kl, f = sicher(B.klon_holen, lauf, K, C1)
check("signierte Spitze wird angenommen", f is None and (kl / ".git").is_dir(), f)
check("HEAD steht auf dem installierten Stand", f is None and git("rev-parse", "HEAD", wurzel=kl) == C1)
for art, erwartet in (("fremd", "fremder Schluessel"), (None, "unsigniert")):
    schreibe(URSPRUNG / "backend/main.py", "print('untergeschoben')\n")
    commit("boese", art)
    with contextlib.redirect_stdout(io.StringIO()):
        _, f = sicher(B.klon_holen, lauf, K, C1)
    check(f"{erwartet}: abgewiesen", isinstance(f, B.Fehler) and "signiert" in str(f), f)
    git("reset", "-q", "--hard", C1, wurzel=URSPRUNG)
    git("push", "-q", "--force", str(BARE), "master", wurzel=URSPRUNG)
with contextlib.redirect_stdout(io.StringIO()):
    _, f = sicher(B.klon_holen, lauf, K, "1" * 40)
check("ein unbekannter Stand: abgewiesen", isinstance(f, B.Fehler), f)
git("checkout", "-q", "-b", "seite", C1, wurzel=URSPRUNG)
schreibe(URSPRUNG / "backend/seite.py")
git("add", "-A", wurzel=URSPRUNG)
git("commit", "-q", "-m", "seite", wurzel=URSPRUNG)
CS = git("rev-parse", "HEAD", wurzel=URSPRUNG)
git("push", "-q", str(BARE), "seite", wurzel=URSPRUNG)
git("checkout", "-q", "master", wurzel=URSPRUNG)
with contextlib.redirect_stdout(io.StringIO()):
    _, f = sicher(B.klon_holen, lauf, K, CS)
check("ein vorhandener, aber abgezweigter Stand: abgewiesen", isinstance(f, B.Fehler) and "gehört nicht" in str(f), f)

# 4b. Nur SSH-Signaturen zaehlen. Welches Programm git zum Pruefen ruft, bestimmt die Art der
# Signatur im Commit: PGP -> gpg mit dem Schluesselbund von root, X.509 -> gpgsm oder das
# Programm aus der Repo-Konfiguration. Hier liegt der PGP-Schluessel im Schluesselbund, den
# signatur_pruefen sieht (GNUPGHOME ueber git_umgebung), und das X.509-"Pruefprogramm" in der
# Repo-Konfiguration meldet jede Signatur als gut.
print("4b. Nur SSH-Signaturen")
GPGH, PGPR = SAND / "gnupg", SAND / "pgp"
GPGH.mkdir(mode=0o700)
PGPR.mkdir()
gpg_umg = dict(os.environ, GNUPGHOME=str(GPGH))
r = subprocess.run(["gpg", "--batch", "--quiet", "--passphrase", "", "--quick-gen-key", "T <t@beispiel.de>",
                    "ed25519", "sign", "never"], capture_output=True, env=gpg_umg)
fpr = next((z.split(":")[9] for z in subprocess.run(["gpg", "--list-secret-keys", "--with-colons"], capture_output=True,
                                                     text=True, env=gpg_umg).stdout.splitlines() if z.startswith("fpr:")), "")
gut_x509 = SAND / "bin/x509-gut"
# Liest die Eingabe von git ganz, bevor es endet – sonst bricht git unter Last mit EPIPE ab
gut_x509.write_text('#!/bin/sh\ncat >/dev/null\nfor a in "$@"; do case "$a" in --verify) echo "[GNUPG:] NEWSIG"; '
                    'echo "[GNUPG:] GOODSIG 1234 t"; echo "[GNUPG:] VALIDSIG ABCD"; echo "[GNUPG:] TRUST_FULLY 0 pgp"; '
                    'exit 0;; esac; done\necho "[GNUPG:] SIG_CREATED " >&2\n'
                    "printf -- '-----BEGIN SIGNED MESSAGE-----\\nAAAA\\n-----END SIGNED MESSAGE-----\\n'\n")
gut_x509.chmod(0o755)
git("init", "-q", "-b", "master", ".", wurzel=PGPR)
schreibe(PGPR / "a", "1\n")
git("add", "a", wurzel=PGPR)
git("-c", f"user.signingkey={fpr}", "-c", "commit.gpgsign=true", "commit", "-q", "-m", "pgp", wurzel=PGPR, env={"GNUPGHOME": str(GPGH)})
C_PGP = git("rev-parse", "HEAD", wurzel=PGPR)
schreibe(PGPR / "a", "2\n")
git("add", "a", wurzel=PGPR)
git("-c", "gpg.format=x509", "-c", f"gpg.x509.program={gut_x509}", "-c", "user.signingkey=x", "-c", "commit.gpgsign=true",
    "commit", "-q", "-m", "x509", wurzel=PGPR)
C_X509 = git("rev-parse", "HEAD", wurzel=PGPR)
git("config", "gpg.x509.program", str(gut_x509), wurzel=PGPR)
echt_umgebung = B.git_umgebung
B.git_umgebung = lambda k=None: {**echt_umgebung(k), "GNUPGHOME": str(GPGH)}
# Positivkontrolle: OHNE die Schalter bestehen beide Commits die Pruefung von git – sonst
# misst der Abschnitt nichts (kein Schluessel, kein gpg, Programm nicht gerufen).
roh_r = {c: subprocess.run(["git", "-C", str(PGPR), "verify-commit", c], capture_output=True, text=True,
                           env={**echt_umgebung(), "GNUPGHOME": str(GPGH)}) for c in (C_PGP, C_X509)}
roh = {c: (x.returncode, x.stderr.strip()[-300:]) if x.returncode else 0 for c, x in roh_r.items()}
if r.returncode != 0 or not fpr or any(roh.values()):
    print("ABBRUCH: Positivkontrolle 4b – ohne Schalter muesste git beide Signaturen annehmen", r.returncode, fpr, roh)
    sys.exit(2)
for c, art in ((C_PGP, "PGP-Signatur (Schluessel im Schluesselbund von root)"),
               (C_X509, "X.509-Signatur (Pruefprogramm aus der Repo-Konfiguration)")):
    _, f = sicher(B.signatur_pruefen, PGPR, c)
    check(f"{art}: abgewiesen", isinstance(f, B.Fehler) and "signiert" in str(f), f)
B.git_umgebung = echt_umgebung

# ── 5. Aussortieren ──────────────────────────────────────────────────────────
print("5. Unversioniertes im Code")
verf_t = {z for z in git("ls-tree", "-r", "--name-only", C1, wurzel=URSPRUNG).split("\n")}
fremd = B.fremde_dateien(verf_t)
ERWARTET_FREMD = {"backend/boese.py", "skills/eigen", "lose.py", "skills/link.txt", "backend/ordnerlink",
                  "uvicorn", "frontend/boese.html", ".venv-avatar", "services/whatsapp-bridge/node_modules",
                  FIG + "Boese/agent.js", FIG + "Clippy/extra.js", FIG + "Verweis/agent.js", "frontend/vendor/clippy/boese.js"}
check("eingeschleuste Dateien und Verweise gefunden", {"backend/boese.py", "skills/eigen", "lose.py", "skills/link.txt", "backend/ordnerlink"} <= set(fremd), fremd)
check("P15: auch ausserhalb der Code-Ordner (Paketordner, Seite, fremde venv) und node_modules",
      {"uvicorn", "frontend/boese.html", ".venv-avatar", "services/whatsapp-bridge/node_modules"} <= set(fremd), fremd)
check("sonst nichts (Positivliste, Ausnahmen, Versioniertes, Bytecode bleiben stehen)", set(fremd) == ERWARTET_FREMD,
      sorted(set(fremd) ^ ERWARTET_FREMD))
check("ein Ordner ohne versionierte Datei steht als EIN Eintrag da", not [f for f in fremd if f.startswith(("uvicorn/", ".venv-avatar/"))], fremd)
check("node_modules wird neu gebaut, nicht uebernommen: der Skill dazu ist bekannt", B.node_skills(fremd) == ["alpha"], B.node_skills(fremd))
# Ein VERSIONIERTER Ordner, gegen einen Verweis getauscht: os.walk folgt ihm nicht – ohne
# eigene Pruefung bliebe er stehen (QUELLE=lokal setzt nichts zurueck)
_js = JARVIS / "frontend/js"
_js.rename(SAND / "js.weg")
_js.symlink_to(SAND / "etc")
try:
    fremd_v = B.fremde_dateien(verf_t)
finally:
    _js.unlink()
    (SAND / "js.weg").rename(_js)
check("ein Verweis statt eines versionierten Ordners wird aussortiert", "frontend/js" in fremd_v, fremd_v)

# ── 6. Pakete ────────────────────────────────────────────────────────────────
print("6. Paketplan und Uebernahme")
QU = URSPRUNG
an = B.skills_an(QU)
check("Skills: Schalter vom Dienst, Auswahl nur aus dem Programm", an == ["alpha", "beta", "gamma"], an)
plan = B.paketplan(QU, an, {}, kern=True)
check("ganz neu: alle Kern-Eintraege mit Pruefsumme", len(plan["kern"]) == 25 and all("--hash=sha256:" in x for x in plan["kern"]))
check("Skill-Lock liefert nur, was der Kern nicht fuehrt", len(plan["skill"]) == 1 and plan["skill"][0].startswith("gelockt==2.0"), plan["skill"])
check("Manifest liefert nur, was keine Lock fuehrt", sorted(plan["rest"]) == ["kernnah>=1", "nur-beta"], plan["rest"])
check("ausgeschalteter Skill mit installiertem Paket kommt mit", B.skills_mit_paketen(QU, {"nur-beta": "3.1", "jarvis-evil": "1.0"}) == ["beta"])
pb = B.paketplan(QU, an, {}, kern=True, bisher={"nur-beta": "3.1", "kernnah": "1; rm -rf /", "jarvis-evil": "1.0"})
check("… in der bisherigen Fassung; eine unsinnige Angabe zaehlt nicht", pb["gewohnt"] == {"nur-beta": "3.1", "jarvis-evil": "1.0"}, pb["gewohnt"])
check("… und nie als Auftrag: der Name steht nur bei den Grenzen", "evil" not in json.dumps({k: v for k, v in pb.items() if k != "gewohnt"}))
check("die Lock schlaegt die Gewohnheit", "paket3" not in B.paketplan(QU, an, {}, kern=True, bisher={"paket3": "0.9"})["gewohnt"])
check("der alte Bestand (jarvis-evil) kommt nirgends vor", "jarvis-evil" in B.installiert(JARVIS / "venv") and "evil" not in json.dumps(plan))
check("feste Versionen fuer die Aufloesung", plan["fest"].get("paket3") == "1.3" and plan["fest"].get("gelockt") == "2.0")
voll = {f"paket{i}": f"1.{i}" for i in range(25)}
p2 = B.paketplan(QU, [], {**voll, "paket7": "0.1"}, kern=True)
check("bestehende venv: nur die Abweichung", len(p2["kern"]) == 1 and p2["kern"][0].startswith("paket7==") and not p2["rest"], p2["kern"])
schreibe(SAND / "x/skill.json", json.dumps({"dependencies": ["untergeschoben"]}))
r, f = sicher(B.skill_manifest, QU, "../../x")
check("Skill-Name mit Pfad: abgewiesen, obwohl dort ein Manifest liegt", isinstance(f, B.Fehler), r)
von = SAND / "raus"
von.mkdir()
for n in ("paket1-1.1-py3-none-any.whl", "torch-2.0+cpu-cp313-cp313-linux_x86_64.whl", "paket2-1.2-py3-none-any.whl", "paket2-9.9-py3-none-any.whl"):
    schreibe(von / n, n)
r, f = sicher(B.raeder_uebernehmen, von, SAND / "raeder1", {"paket2": "1.2", "paket1": "1.1"})
check("Wheels als root-Kopie, je Paket eines, feste Version gewinnt", f is None and sorted(os.listdir(r)) ==
      ["paket1-1.1-py3-none-any.whl", "paket2-1.2-py3-none-any.whl", "torch-2.0+cpu-cp313-cp313-linux_x86_64.whl"], f or os.listdir(r))
(von / "boese-1.0-py3-none-any.whl").symlink_to(SAND / "etc/signers")
_, f = sicher(B.raeder_uebernehmen, von, SAND / "raeder2", {})
check("Verweis statt Wheel: abgewiesen", f is not None, f)
(von / "boese-1.0-py3-none-any.whl").unlink()
schreibe(von / "setup.py")
_, f = sicher(B.raeder_uebernehmen, von, SAND / "raeder3", {})
check("andere Dateiart: abgewiesen", isinstance(f, B.Fehler), f)
nm = SAND / "nm"
schreibe(nm / "a/index.js", "1", 0o6775)
(nm / ".bin").mkdir()
(nm / ".bin/a").symlink_to("../a/index.js")
_, f = sicher(B.baum_uebernehmen, nm, SAND / "nm1")
m = stat.S_IMODE(os.lstat(SAND / "nm1/a/index.js").st_mode) if f is None else 0
check("node_modules: innere Verweise bleiben, s-Bits fallen weg", f is None and os.readlink(SAND / "nm1/.bin/a") == "../a/index.js" and m == 0o755, f or oct(m))
(nm / ".bin/b").symlink_to("../../etc/signers")
_, f = sicher(B.baum_uebernehmen, nm, SAND / "nm2")
check("Verweis nach draussen: abgewiesen", isinstance(f, B.Fehler), f)

# ── 6b. Paketablage ──────────────────────────────────────────────────────────
print("6b. Dauerhafte Paketablage (Haertungsliste 113)")
B._weg(B.LAGER)
B.pwd.getpwnam = lambda n: pwd.struct_passwd((n, "x", 1, 1, "", "/", "/bin/false"))
_einheit_echt, BAU = B._einheit, []


def einheit_attrappe(argv, eigenschaften, **kw):
    """Statt pip: legt zu jedem verlangten Eintrag ein Wheel in den Ausgabeordner."""
    orte = {e.rsplit(":", 1)[1]: Path(e.split("=", 1)[1].rsplit(":", 1)[0].lstrip("-")) for e in eigenschaften if e.startswith("Bind")}
    verlangt = []
    for f in ("kern", "skill", "rest"):
        p = orte["/mnt/ein"] / f"{f}.txt"
        for z in (p.read_text().splitlines() if p.exists() else []):
            m = B.re.match(r"([a-z0-9-]+)(?:==([0-9.]+))?", z)
            if m:
                verlangt.append(m[1])
                schreibe(orte["/mnt/raus"] / f"{m[1].replace('-', '_')}-{m[2] or '3.1'}-py3-none-any.whl", f"rad {m[1]}")
    BAU.append((verlangt, (orte["/mnt/ein"] / "bau.sh").read_text(), orte))
    return subprocess.CompletedProcess(argv, 0, "", "")


B._einheit = einheit_attrappe


def bauen(plan, behalten=None):
    """Ein Bau wie im Paketlauf; Rueckgabe: (verlangte Pakete oder None, eingespielte Dateien)."""
    BAU.clear()
    with contextlib.redirect_stdout(io.StringIO()), B.baustelle() as bau:
        rad, f = sicher(B.raeder_bauen, B.Lauf("l", "kern"), plan, bau)
        if f:
            return f, []
        namen = {p.name: p.read_text() for p in rad.iterdir()}
        B.aufheben(B.Lauf("l", "kern"), plan, rad, behalten or {})
    return (BAU[0][0] if BAU else None), namen


NUR_LOCK = {**plan, "rest": []}
v1, n1 = bauen(NUR_LOCK)
check("erster Bau laedt alles", isinstance(v1, list) and len(v1) == 26 and len(n1) == 26, (v1, len(n1)))
v2, n2 = bauen(NUR_LOCK)
check("zweiter Bau laedt NICHTS und liefert dieselben Pakete", v2 is None and n2 == n1, (v2, len(n2)))
v3, n3 = bauen({**NUR_LOCK, "kern": [x.replace("paket7==1.7", "paket7==1.8") for x in plan["kern"]]}, {"paket7": "1.7"})
check("neue Fassung: nur sie wird geladen", v3 == ["paket7"] and len(n3) == 26 and "paket7-1.8-py3-none-any.whl" in n3, (v3, len(n3)))
check("die bisherige Fassung bleibt liegen", (B.LAGER / "paket7-1.7-py3-none-any.whl").is_file())
bauen(NUR_LOCK)
check("Ueberholtes faellt weg", not (B.LAGER / "paket7-1.8-py3-none-any.whl").exists() and len(list(B.LAGER.glob("*.whl"))) == 26)
v4, _ = bauen({**NUR_LOCK, "kern": [x.replace(f"{5:064d}", "c" * 64) for x in plan["kern"]]})
# DEV 2026-12-23: ein Lauf, der nur pip einspielte, warf weg, was nur die Lock nennt
_gp, B.gesamtplan = getattr(B, "gesamtplan", None), lambda inst: NUR_LOCK
bauen({**NUR_LOCK, "kern": [x for x in plan["kern"] if x.startswith("paket3==")], "skill": []})
_rest = len(list(B.LAGER.glob("*.whl")))
B.gesamtplan = lambda inst: (_ for _ in ()).throw(B.Fehler("unlesbar"))
bauen({**NUR_LOCK, "kern": [x for x in plan["kern"] if x.startswith("paket3==")], "skill": []})
_ohne = len(list(B.LAGER.glob("*.whl")))
B.gesamtplan = _gp
bauen(NUR_LOCK)
check("Teillauf: was ein Neubau laut Lock braucht, bleibt in der Ablage", _rest == 26, _rest)
check("Gegenkontrolle: ohne diesen Bedarf fiele es weg", _ohne < 26, _ohne)
check("andere Pruefsumme in der Lock-Datei: neu geladen", v4 == ["paket5"], v4)
bauen(NUR_LOCK)
schreibe(B.LAGER / "paket9-1.9-py3-none-any.whl", "untergeschoben")
v5, n5 = bauen(NUR_LOCK)
MODELL = "modell-de @ https://beispiel.de/x/modell_de-3.1-py3-none-any.whl \\\n    --hash=sha256:" + "d" * 64
_m = [bauen({**NUR_LOCK, "kern": [*plan["kern"], MODELL]})[0] for _ in range(2)]
check("Eintrag mit Adresse statt Fassung: ebenso aufgehoben (DEV 2026-12-23)", _m == [["modell-de"], None], _m)
bauen(NUR_LOCK)
check("veraenderte Datei in der Ablage: neu geladen, nie eingespielt", v5 == ["paket9"] and n5.get("paket9-1.9-py3-none-any.whl") == "rad paket9", (v5, n5.get("paket9-1.9-py3-none-any.whl")))
(B.LAGER / "paket9-1.9-py3-none-any.whl").unlink()
# Gleicher Inhalt: sonst fiele der Verweis schon an der Pruefsumme auf
schreibe(SAND / "draussen.whl", "rad paket9")
(B.LAGER / "paket9-1.9-py3-none-any.whl").symlink_to(SAND / "draussen.whl")
check("Verweis in der Ablage: neu geladen, auch bei gleichem Inhalt", bauen(NUR_LOCK)[0] == ["paket9"])
from backend.broker import paketlager as PL  # noqa: E402
_py = PL._python
PL._python = lambda: "3.99"
check("andere Python-Fassung: alles neu", len(bauen(NUR_LOCK)[0] or []) == 26)
PL._python = _py
bauen(NUR_LOCK)
os.chmod(B.LAGER, 0o777)
check("Ablage fuer andere beschreibbar: zaehlt nicht", len(bauen(NUR_LOCK)[0] or []) == 26)
os.chmod(B.LAGER, 0o755)
bauen(NUR_LOCK)
v6, n6 = bauen(plan)
ruf = [z for z in (BAU[0][1] if BAU else "").splitlines() if "rest.txt" in z]
check("Pakete ohne Lock: zuerst nur aus der Ablage, dann erst das Netz", v6 == ["kernnah", "nur-beta"] and len(ruf) == 1
      and "--no-index" in ruf[0].split("||")[0] and "index-url" not in ruf[0].split("||")[0] and "--no-index" not in ruf[0].split("||")[1], ruf)
check("… die Ablage haengt nur lesend im Bau", BAU and BAU[0][2].get("/mnt/lager") == B.LAGER and len(n6) == 28, len(n6))
schreibe(von / "paket1-9.9-py3-none-any.whl", "vom Bau")
(von / "setup.py").unlink()
(SAND / "bereit").mkdir()
schreibe(SAND / "bereit/paket1-1.1-py3-none-any.whl", "aus der Ablage")
r, f = sicher(B.raeder_uebernehmen, von, SAND / "raeder4", {}, SAND / "bereit")
check("der Bau ersetzt kein Paket aus der Ablage", f is None and [x for x in os.listdir(r) if x.startswith("paket1-")] == ["paket1-1.1-py3-none-any.whl"], f or os.listdir(r))
B._einheit = _einheit_echt
B._weg(B.LAGER)

# ── 7. Umstellung ────────────────────────────────────────────────────────────
print("7. Umstellung und Ruecknahme")
GESUND_ECHT = B._gesund
B.konf = konf_attrappe
B.vorpruefung = lambda: {"moeglich": True, "gruende": []}
GEPLANT = []
B.raeder_bauen = lambda lauf, plan, bau: GEPLANT.append(plan["rest"]) or (bau / "raeder").mkdir() or bau / "raeder"


def inst_attrappe(raeder, venv, neu):
    schreibe(venv / "bin/python", "neu\n", 0o755)
    schreibe(venv / "lib/python3.13/site-packages/paket1-1.1.dist-info/METADATA", "Name: paket1\nVersion: 1.1\n\n")


B.raeder_installieren = inst_attrappe
NODE = []
B.node_pakete = lambda lauf, skill, schritt=True: NODE.append((skill, schritt))
B.venv_pruefen = lambda v: (True, "")


def umstellen(gesund, geaendert=False):
    installation()
    if geaendert:
        schreibe(JARVIS / "backend/main.py", "print('manipuliert')\n")
        os.chown(JARVIS / "backend/main.py", DUID, DGID)
    RUFE.write_text("")
    NODE.clear()
    B._gesund = lambda lauf: gesund
    lauf = B.Lauf("k2", "an")
    lauf.verlauf = []
    schreiben = lauf._schreiben
    lauf._schreiben = lambda: (lauf.verlauf.append((lauf.d["schritt"], lauf.d["schritt_nr"], lauf.d["prozent"])), schreiben())
    with contextlib.redirect_stdout(io.StringIO()):
        _, f = sicher(B.einschalten, lauf)
    return lauf, f


lauf, f = umstellen(True, geaendert=True)
VERLAUF_GUT = list(dict.fromkeys(lauf.verlauf))
check("laeuft durch", f is None, f)
# Haertungsliste 113 (2026-12-23): der Broker forderte pip selbst nach, ohne Pruefsumme
check("der Neubau verlangt ausserhalb der Locks nur, was ein Manifest nennt",
      [sorted(x) for x in GEPLANT] == [["kernnah>=1", "nur-beta"]], GEPLANT)
GEPLANT.clear()
_auf, B.aufheben = B.aufheben, lambda *a: None
with contextlib.redirect_stdout(io.StringIO()):
    _, f = sicher(B.vorrat, B.Lauf("k3", "vorrat"))
B.aufheben = _auf
check("das Fuellen der Ablage ebenso", f is None and len(GEPLANT) == 1 and "pip" not in GEPLANT[0], f or GEPLANT)
check("Schalter an, Schutz wirkt", echt_konf()["CODE_SCHUTZ"] == "an" and B.abweichung() == "", B.abweichung())
check("venv ist die neue – nichts aus der alten", (JARVIS / "venv/bin/python").read_text() == "neu\n" and not list((JARVIS / "venv").rglob("*boese*")))
check("manipulierter Code steht wieder auf dem signierten Stand", (JARVIS / "backend/main.py").read_text() == "print('v1')\n")
check("… die Abweichung ist gesichert", len(list(ABLAGE.glob("abweichungen-*.tgz"))) == 1)
check(".git ist frisch: keine fremde Konfiguration", "fsmonitor" not in (JARVIS / ".git/config").read_text())
check("Eingeschleustes ist aussortiert und benannt", not (JARVIS / "backend/boese.py").exists() and not (JARVIS / "skills/eigen").exists()
      and "backend/boese.py" in lauf.d["aussortiert"] and list((ABLAGE / "aussortiert").rglob("boese.py")), lauf.d["aussortiert"])
check("P15: Paketordner, Seite und fremde venv sind aussortiert", not any((JARVIS / r).exists() for r in ("uvicorn", "frontend/boese.html", ".venv-avatar"))
      and {"uvicorn", "frontend/boese.html", ".venv-avatar"} <= set(lauf.d["aussortiert"]), lauf.d["aussortiert"])
check("P15: node_modules nicht uebernommen, sondern neu gebaut (ohne eigenen Schritt)",
      not (JARVIS / "services/whatsapp-bridge/node_modules/p").exists() and NODE == [("alpha", False)], NODE)
check("P15: Positivliste bleibt (vendor, Clippy, Ausnahmen)", (JARVIS / (FIG + "Clippy/agent.js")).is_file()
      and (JARVIS / "vendor/tika.jar").is_file())
check("Q14: Figur mit Abdruck aus broker.conf bleibt", (JARVIS / (FIG + "Zweite/map.png")).is_file(), lauf.d["aussortiert"])
for _r in ("Boese/agent.js", "Clippy/extra.js", "Verweis/agent.js"):
    check(f"Q14: unbekannte Figuren-Datei aussortiert und benannt ({_r})",
          not os.path.lexists(JARVIS / (FIG + _r)) and FIG + _r in lauf.d["aussortiert"], lauf.d["aussortiert"])
check("Q14: lose Datei im Figuren-Ordner aussortiert", "frontend/vendor/clippy/boese.js" in lauf.d["aussortiert"]
      and not (JARVIS / "frontend/vendor/clippy/boese.js").exists(), lauf.d["aussortiert"])
# Zwei Laeufe in derselben Sekunde (Uhr angehalten): keiner ueberschreibt den anderen
_uhr, _ziele = B.time.strftime, []
B.time.strftime = lambda *_a: "20260101-000000"
try:
    for _t in ("eins", "zwei"):
        (JARVIS / "doppelt.txt").write_text(_t)
        _ziele.append(B.aussortieren(["doppelt.txt"]))
    _inhalt = [(z / "doppelt.txt").read_text() for z in _ziele]
except Exception as e:  # noqa: BLE001  – ein Wurf ist hier ein FAIL, kein Abbruch
    _inhalt = repr(e)
finally:
    B.time.strftime = _uhr
check("zwei Aufraeumlaeufe in derselben Sekunde: beide Staende bleiben", _inhalt == ["eins", "zwei"], _inhalt)
for _z in _ziele:
    shutil.rmtree(_z, ignore_errors=True)
check("P15: Bytecode auch ausserhalb von backend/skills verworfen", not (JARVIS / "services/whatsapp-bridge/__pycache__").exists())
pyc = JARVIS / f"backend/__pycache__/main.{sys.implementation.cache_tag}.pyc"
check("Bytecode ist neu und von root", pyc.is_file() and b"untergeschoben" not in pyc.read_bytes() and os.lstat(pyc).st_uid == 0)
pyc2 = JARVIS / f"backend/__pycache__/__init__.{sys.implementation.cache_tag}.pyc"
check("… auch fuer eine unveraenderte Datei, deren alter Bytecode als aktuell galt",
      pyc2.is_file() and b"untergeschoben" not in pyc2.read_bytes() and os.lstat(pyc2).st_uid == 0)
check("Betriebsdaten unberuehrt", "beta" in (JARVIS / "data/settings.json").read_text() and (JARVIS / ".env").read_text() == "A=1\n")
rufe = RUFE.read_text().splitlines()
check("Dienst angehalten, dann gestartet", [r for r in rufe if r.startswith(("stop", "start"))] == ["stop jarvis.service", "start jarvis.service"], rufe)
check("alte venv ist weg, Baustelle leer", not (ABLAGE / "vorher/venv").exists() and not list(ABLAGE.glob("bau-*")) and not (ABLAGE / "klon").exists())
liste = json.loads(gzip.open(ABLAGE / "venv_stand.json.gz", "rt").read())
check("Pruefsummen der venv festgehalten", liste.get("bin/python") == hashlib.sha256(b"neu\n").hexdigest(), list(liste)[:3])

lauf, f = umstellen(False)
VERLAUF_ZURUECK = list(dict.fromkeys(lauf.verlauf))
check("Dienst antwortet nicht: Fehler", isinstance(f, B.Fehler), f)
check("… Schalter aus, alte venv und altes .git zurueck", echt_konf()["CODE_SCHUTZ"] == "aus" and (JARVIS / "venv/bin/python").read_text() == "alt\n"
      and "fsmonitor" in (JARVIS / ".git/config").read_text())
check("… der ganze Baum gehoert wieder dem Dienst", not [p for p in JARVIS.rglob("*") if os.lstat(p).st_uid != DUID])
check("… Aussortiertes liegt wieder da", (JARVIS / "backend/boese.py").is_file() and (JARVIS / "skills/eigen/main.py").is_file()
      and (JARVIS / "uvicorn/__init__.py").is_file() and (JARVIS / "services/whatsapp-bridge/node_modules/p/index.js").is_file())
check("… und nichts wurde neu gebaut", NODE == [], NODE)
check("… und der Dienst wird wieder gestartet", RUFE.read_text().splitlines()[-1].startswith("start jarvis.service"))

lauf, f = umstellen(True)
git("config", "core.sshCommand", "ssh -i /root/geheim", wurzel=JARVIS)
git("config", "remote.origin.url", "git@beispiel:nur-root.git", wurzel=JARVIS)
with contextlib.redirect_stdout(io.StringIO()):
    _, f = sicher(B.ausschalten, B.Lauf("k9", "aus"))
check("Ausschalten: Schalter aus, der ganze Baum gehoert wieder dem Dienst", f is None and echt_konf()["CODE_SCHUTZ"] == "aus"
      and not [p for p in JARVIS.rglob("*") if os.lstat(p).st_uid != DUID] and os.lstat(JARVIS).st_uid == DUID, f)
r = als_dienst("import subprocess\nprint(subprocess.run(['git','-C',W,'config','--get-regexp','^(core.sshcommand|remote.origin.url)'],capture_output=True,text=True).stdout.strip())")
check("… mit dem Zugang von vorher, nicht mit dem Schluessel von root", r == f"remote.origin.url {BARE}", r)
check("… und der Dienst fuehrt sein Update wieder selbst aus", als_dienst("open(W+'/backend/main.py','a').write('#')\nprint('ok')") == "ok")

print("7b. Tausch von .git waehrend der Umstellung (P3)")
UMLEGEN_ECHT = B._umlegen
ANGRIFF = []


def _umlegen_mit(angriff):
    def f(von, nach):
        UMLEGEN_ECHT(von, nach)
        if Path(nach) == JARVIS / ".git" and Path(von).parent.name == "klon":
            ANGRIFF.append(angriff())
    return f


def als_dienst_tauschen():
    return als_dienst("import os\nos.rename(W+'/.git',W+'/.git-weg')\nos.mkdir(W+'/.git')\n"
                      "open(W+'/.git/config','w').write('[core]\\n\\tfsmonitor = /bin/false-boese\\n')\nprint('getauscht')")


B._umlegen = _umlegen_mit(als_dienst_tauschen)
BEENDET.clear()
try:
    lauf, f = umstellen(True)
finally:
    B._umlegen = UMLEGEN_ECHT
check("Positivkontrolle: der Tausch wurde versucht", len(ANGRIFF) == 1, ANGRIFF)
check("der Dienst kann .git nach dem Anhalten nicht mehr tauschen", ANGRIFF[-1:] and ANGRIFF[-1].startswith("FEHLER: PermissionError"), ANGRIFF)
check("… die Umstellung laeuft durch, .git ist der Klon", f is None and "fsmonitor" not in (JARVIS / ".git/config").read_text()
      and not (JARVIS / ".git-weg").exists(), f)
check("Dienstprozesse beendet – erst NACHDEM die Wurzel root gehoerte", BEENDET == [0], BEENDET)


def als_root_tauschen():
    os.rename(JARVIS / ".git", SAND / "git-klon-weg")
    (JARVIS / ".git").mkdir()
    (JARVIS / ".git/config").write_text("[core]\n\tfsmonitor = /bin/false-boese\n")
    os.chown(JARVIS / ".git", DUID, DGID)
    return "getauscht"


B._umlegen = _umlegen_mit(als_root_tauschen)
try:
    lauf, f = umstellen(True)
finally:
    B._umlegen = UMLEGEN_ECHT
    shutil.rmtree(SAND / "git-klon-weg", ignore_errors=True)
check("ein trotzdem getauschtes .git wird nach dem Eigentuemerwechsel erkannt",
      isinstance(f, B.Fehler) and "ausgetauscht" in str(f), f)
check("… und die Umstellung zurueckgenommen", echt_konf()["CODE_SCHUTZ"] == "aus"
      and not [x for x in JARVIS.rglob("*") if os.lstat(x).st_uid != DUID])

# root-git ohne Hooks und fsmonitor, auch in einem .git, das vorher dem Dienst gehoerte
SPUR = SAND / "fsmonitor-lief"
FSM = SAND / "fsmonitor.sh"
FSM.write_text(f"#!/bin/sh\ntouch {SPUR}\nexit 1\n")
FSM.chmod(0o755)
PR = SAND / "probe-repo"
git("init", "-q", str(PR), wurzel=SAND)
schreibe(PR / "a.txt")
git("add", "a.txt", wurzel=PR)
git("config", "core.fsmonitor", str(FSM), wurzel=PR)
subprocess.run(["git", "-C", str(PR), "status", "--porcelain"], capture_output=True)
check("Positivkontrolle: gewoehnliches git fuehrt den fsmonitor aus", SPUR.exists())
SPUR.unlink(missing_ok=True)
B._git("status", "--porcelain", wurzel=PR, still=True)
B._git("update-index", "-q", "--refresh", wurzel=PR, still=True)
check("B._git fuehrt ihn nicht aus", not SPUR.exists())

# Die Gesundheitsprobe selbst: gegen einen echten TLS-Server mit dem Zertifikat des Dienstes
import http.server  # noqa: E402
import ssl  # noqa: E402
import threading  # noqa: E402
for name in ("server", "fremd"):
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(SAND / f"{name}.key"), "-out", str(SAND / f"{name}.crt"),
                    "-days", "1", "-subj", "/CN=server.beispiel.de"], check=True, capture_output=True)


class Antwort(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        self.send_response(200)
        self.end_headers()

    def log_message(self, *a):
        pass


def probe_gesund(zertifikat):
    srv = http.server.HTTPServer(("127.0.0.1", 0), Antwort)
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    c.load_cert_chain(SAND / f"{zertifikat}.crt", SAND / f"{zertifikat}.key")
    srv.socket = c.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    B.GESUND_URL, B.GESUND_S = f"https://127.0.0.1:{srv.server_port}/api/health", 4
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            return GESUND_ECHT(B.Lauf("g", "an"))
    finally:
        srv.shutdown()


shutil.copyfile(SAND / "server.crt", JARVIS / "certs/server.crt") if (JARVIS / "certs").is_dir() else schreibe(JARVIS / "certs/server.crt", (SAND / "server.crt").read_text())
check("Gesundheitsprobe: der eigene Dienst wird erkannt", probe_gesund("server") is True)
check("… ein fremder Server auf dem Port nicht", probe_gesund("fremd") is False)

# ── 8. Update ────────────────────────────────────────────────────────────────
print("8. Update im gesperrten Zustand")
umstellen(True)
subprocess.run(["git", "-C", str(JARVIS), "config", "remote.origin.url", str(BARE)], check=True)
schreibe(URSPRUNG / "backend/main.py", "print('v2')\n")
schreibe(URSPRUNG / "backend/neu.py", "1\n")
C2 = commit("zwei")
with contextlib.redirect_stdout(io.StringIO()):
    h, f1 = sicher(B.update_holen)
    u, f2 = sicher(B.update_anwenden)
check("holen und anwenden gelingen", f1 is None and h["ok"] and f2 is None and u["ok"], (f1, h, f2, u))
check("neuer Stand, weiter root", (JARVIS / "backend/neu.py").is_file() and (JARVIS / "backend/main.py").read_text() == "print('v2')\n" and B.abweichung() == "", B.abweichung())

print("8b. Neue Fassung neben der laufenden (Haertungsliste 116)")


def still_update(danach=None):
    """Update; ``danach`` laeuft nach dem Pull und vor dem Vergleich."""
    # Der Name des Sicherungsstands traegt die Sekunde – zwei Updates darin gaebe es nur hier
    time.sleep(1.1)
    echt, aus = B._update_modul, io.StringIO()

    def modul(sprache):
        um = echt(sprache)

        class M:
            @staticmethod
            def apply_update(vor_pull=None):
                e = um.apply_update(vor_pull=vor_pull)
                if danach and e.get("ok"):
                    danach()
                return e
        return M
    B._update_modul = modul
    try:
        with contextlib.redirect_stdout(aus):
            u, f = sicher(B.update_anwenden)
    finally:
        B._update_modul = echt
    return u or {"ok": None, "error": repr(f)}, aus.getvalue()


schreibe(JARVIS / "frontend/js/app.js", "oertlich\n")
schreibe(URSPRUNG / "backend/neu.py", "2\n")
C2 = commit("zwei b")
u, aus = still_update()
check("aufgebaut, eingespielt, verglichen", u["ok"] is True and "verglichen: gleich" in aus and git("rev-parse", "HEAD", wurzel=JARVIS) == C2, (u, aus[-300:]))
check("eine schon vorher geaenderte Datei haelt das Update nicht auf und bleibt", (JARVIS / "frontend/js/app.js").read_text() == "oertlich\n")
check("der Aufbau ist danach weg", not list(ABLAGE.glob("bau-*")))
schreibe(URSPRUNG / "backend/neu.py", "3\n")
C3 = commit("zwei c")
u, aus = still_update(lambda: schreibe(JARVIS / "backend/neu.py", "halb"))
check("Abweichung nach dem Einspielen: nicht bestaetigt, benannt", u["ok"] is False and "backend/neu.py" in u["error"] and u.get("fassung") == "abweichend", u)
check("… die vorige Fassung gilt wieder, root-eigen", git("rev-parse", "HEAD", wurzel=JARVIS) == C2 and (JARVIS / "backend/neu.py").read_text() == "2\n" and B.abweichung() == "", B.abweichung())
check("… die oertliche Aenderung ist noch da", (JARVIS / "frontend/js/app.js").read_text() == "oertlich\n")
u, _ = still_update(lambda: (JARVIS / "backend/main.py").unlink())
check("fehlende Datei nach dem Einspielen: ebenso", u["ok"] is False and "backend/main.py" in u["error"] and (JARVIS / "backend/main.py").is_file(), u)
# git archive laesst eine Datei mit export-ignore weg – eine echte unvollstaendige Fassung
schreibe(URSPRUNG / ".gitattributes", "backend/neu.py export-ignore\n")
commit("zwei d")
u, _ = still_update()
check("unvollstaendiger Aufbau: abgewiesen, bevor etwas angefasst ist", u["ok"] is False and "backend/neu.py" in u["error"]
      and u.get("fassung") == "abweichend" and git("rev-parse", "HEAD", wurzel=JARVIS) == C2, u)
(URSPRUNG / ".gitattributes").unlink()
C2 = commit("zwei e")
u, _ = still_update()
check("danach geht es normal weiter", u["ok"] is True and git("rev-parse", "HEAD", wurzel=JARVIS) == C2, u)
_f = SAND / "fassung"
_f.mkdir()
schreibe(_f / "zuviel.py")
check("Vergleich nennt Fehlendes und Fremdes", {"zuviel.py", "backend/main.py"} <= set(B.baum_abweichend("HEAD", _f, fremde=True)))
schreibe(URSPRUNG / "backend/neu.py", "untergeschoben\n")
commit("drei", "fremd")
time.sleep(1.1)
with contextlib.redirect_stdout(io.StringIO()):
    u, f = sicher(B.update_anwenden)
check("fremd signierter Stand: abgelehnt, HEAD bleibt", f is None and not u["ok"] and git("rev-parse", "HEAD", wurzel=JARVIS) == C2, (f, u))
KONF.write_text("QUELLE=github\n")
u, _ = sicher(B.update_anwenden)
check("Schutz aus: der Broker fuehrt kein git im Baum des Dienstes aus", not u["ok"] and "aus" in u["error"], u)
KONF.write_text("QUELLE=github\nCODE_SCHUTZ=an\n")
os.chown(JARVIS / ".git/config", DUID, DGID)
u, _ = sicher(B.update_anwenden)
check(".git/config nicht root-eigen: kein git als root", not u["ok"] and ".git" in u["error"], u)
B.eigner_setzen()
r = als_dienst("from backend import update_manager as um, broker_client as bc\nrufe=[]\n"
               "bc.call_sync=lambda op,args=None,**k:(rufe.append(op),{'ok':True,'output':'x','broker_betroffen':False})[1]\n"
               "g=um._git\ndef _g(*a,**k):\n    rufe.append('git '+a[0]); return g(*a,**k)\num._git=_g\n"
               "c=um.check_update(); a=um.apply_update(); print(c['ok'],a['ok'],[x for x in rufe if x.startswith('broker')],"
               "[x for x in rufe if x.split()[-1] in ('fetch','pull','stash','checkout','reset')], c['current_hash_full'])")
check("der Dienst delegiert und schreibt selbst nie", r == f"True True ['broker.code_holen', 'broker.code_update'] [] {C2}", r)
r = als_dienst("from backend import update_manager as um, broker_client as bc, log_kontext as lk\nrufe=[]\n"
               "bc.call_sync=lambda op,args=None,**k:(rufe.append((k.get('user'),args.get('by'),args.get('ip'))),{'ok':True,'output':''})[1]\n"
               "with lk.lauf(wer='max.muster', ip='192.0.2.7'):\n    um.check_update(); um.apply_update()\num.check_update()\nprint(rufe)")
check("Ausloeser und Adresse reisen mit, ohne Anfrage 'system'", r == str([("max.muster", "max.muster", "192.0.2.7")] * 2 + [("system", "system", "")]), r)

# ── 9. Broker-Ops ────────────────────────────────────────────────────────────
print("9. Broker-Ops")
from backend.broker import meta  # noqa: E402
audit, gestartet = [], []
meta.policy.audit = lambda *a, **k: audit.append(a)
B.starten = lambda art, skill="", wer="": (gestartet.append((art, skill)), {"ok": True, "kennung": "x"})[1]
meta._nachweis = lambda args, *a: None if args.get("nachweis") == "123456" else {"ok": False, "grund": "nachweis_fehlt"}
for akt in ("an", "aus"):
    r = meta._behandeln("broker.code_schutz", {"aktion": akt})
    check(f"{akt} ohne Code: abgewiesen, nichts gestartet", r.get("grund") == "nachweis_fehlt" and not gestartet, (r, gestartet))
r = meta._behandeln("broker.code_schutz", {"aktion": "an", "nachweis": "123456", "by": "wer"})
check("an mit Code: startet und steht im Audit", r["ok"] and gestartet == [("an", "")] and len(audit) == 1, (gestartet, audit))
r = meta._behandeln("broker.code_schutz", {"aktion": "pruefen"})
check("pruefen: ohne Code, startet nichts", r["ok"] and len(gestartet) == 1)
gestartet.clear()
for art in ("an", "aus", "boese", ""):
    meta._behandeln("broker.code_auftrag", {"art": art})
check("als Paketauftrag laesst sich der Schutz nicht umlegen", not gestartet, gestartet)
meta._behandeln("broker.code_auftrag", {"art": "kern", "skill": "", "pakete": ["boese"], "specs": ["boese"]})
check("ein Auftrag nennt nur Art und Skill, nie Pakete", gestartet == [("kern", "")], gestartet)
# ECHT 2026-12-04: Verbindung von root nach aussen, und keine Zeile nannte den Ausloeser
holen_echt, anwenden_echt = B.update_holen, B.update_anwenden
audit_kw = []
meta.policy.audit = lambda *a, **k: (audit.append(a), audit_kw.append(k))
for ok in (True, False):
    B.update_holen = lambda sprache="", ok=ok: {"ok": ok, "meldung": ""}
    with contextlib.redirect_stdout(io.StringIO()) as aus:
        r = meta._behandeln("broker.code_holen", {"by": "max.muster", "ip": "192.0.2.7"}, "uid=1001(jarvis) pid=7")
    z = aus.getvalue()
    check(f"Abruf ({'ok' if ok else 'fehler'}): eine Journalzeile mit Ausloeser, Adresse, Ergebnis und Aufrufer",
          r["ok"] is ok and z.count("\n") == 1 and all(x in z for x in ("op=broker.code_holen", "user=max.muster ", "ip=192.0.2.7 ",
          f"ergebnis={'ok' if ok else 'fehler'} ", "uid=1001(jarvis) pid=7")), z)
with contextlib.redirect_stdout(io.StringIO()) as aus:
    meta._behandeln("broker.code_holen", {"by": "x\n[Broker] op=shell_root uid=0(root)", "ip": "a b=c\nd"}, "uid=1001(jarvis)")
z = aus.getvalue()
check("eine Angabe faelscht weder Zeile noch uid", z.count("\n") == 1 and "uid=0" not in z and z.count("=") == 5, z)
with contextlib.redirect_stdout(io.StringIO()) as aus:
    meta._behandeln("broker.code_holen", {}, "uid=1001(jarvis)")
check("ohne Angaben (alter Dienst): system, keine Adresse", "user=system ip=- " in aus.getvalue(), aus.getvalue())
B.update_anwenden = lambda sprache="", wer="": {"ok": True, "output": "x"}
audit.clear(); audit_kw.clear()
meta._behandeln("broker.code_update", {"by": "max.muster", "ip": "192.0.2.7"})
check("Update: Ausloeser und Adresse im Audit", [a[0] for a in audit] == ["max.muster"] and audit_kw[0].get("info") == "ip=192.0.2.7", (audit, audit_kw))
B.update_holen, B.update_anwenden = holen_echt, anwenden_echt
os.chown(JARVIS / "skills/alpha", DUID, DGID)
with contextlib.redirect_stdout(io.StringIO()):
    _, f = sicher(B.paketlauf, B.Lauf("k3", "skill"), "skill", "alpha")
check("Skill-Ordner nicht root-eigen: nichts installiert", isinstance(f, B.Fehler), f)
B.eigner_setzen()

# ── 10. Startskript ──────────────────────────────────────────────────────────
print("10. Startskript (Schritt 6b)")
roh = PRUEF["START"].read_text()
a, e = roh.find("CODE_SCHUTZ_RC=3\n"), roh.find("# 6c. Python-Module")
if not 0 < a < e:
    print("ABBRUCH: Schritt 6b nicht gefunden")
    sys.exit(2)
for rc, soll in ((3, True), (0, False), (1, False)):
    log = SAND / "chown.log"
    log.write_text("")
    stub = (f'CODE_DIR={PAKET}; JARVIS_DIR={JARVIS}\npython3() {{ return {rc}; }}\ncode_py() {{ return {rc}; }}\nchown() {{ echo "$@" >> {log}; }}\n'
            'systemctl() { echo dienst; }\nid() { return 0; }\nfind() { echo x; }\n')
    subprocess.run(["bash", "-c", stub + roh[a:e]], capture_output=True)
    check(f"Code-Schutz meldet {rc}: chown auf den Dienst {'laeuft' if soll else 'unterbleibt'}", ("-R" in log.read_text()) is soll, log.read_text())

# ── 11. Fortschritt ──────────────────────────────────────────────────────────
print("11. Fortschritt")
namen = [n for n, _ in B.ABLAUF["an"]]
check("eine Umstellung geht genau die Schritte des Ablaufs", [(s, n) for s, n, _ in VERLAUF_GUT] == [(s, i + 1) for i, s in enumerate(namen)], VERLAUF_GUT)
anteile = [p for *_, p in VERLAUF_GUT]
check("der Anteil beginnt bei 0 und waechst mit jedem Schritt", anteile[:1] == [0] and all(a < b for a, b in zip(anteile, anteile[1:])) and anteile[-1] < 100, anteile)
check("jeder Ablauf ergibt 100 Prozent", all(sum(g for _, g in a) == 100 for a in B.ABLAUF.values()), B.ABLAUF)
check("Ruecknahme: kein Anteil mehr", VERLAUF_ZURUECK[-1] == ("zurueck", 0, None), VERLAUF_ZURUECK[-1:])

lauf = B.Lauf("f1", "an")
with contextlib.redirect_stdout(io.StringIO()):
    lauf.schritt("holen", "x")
    lauf.schritt("laden", "x")
start_laden = lauf.d["prozent"]
z = B.Paketzaehler(lauf, {"kern": ["aiohttp==3.14.4 \\\n    --hash=sha256:ab", "numpy==2.0.2 \\\n    --hash=sha256:cd"],
                          "skill": ["dlib==20.0.0 \\\n    --hash=sha256:ef", "face-recognition-models==0.3.0"], "rest": ["pip"]})


def pip_zeile(text):
    """Ausgabezeile von pip, wie auf DEV am 2026-12-03 mitgeschrieben; gelesen wird die DATEI."""
    z.zeile(text)
    d = json.loads(Path(os.environ["JARVIS_CODE_LAUF"]).read_text())
    return d["prozent"], d["paket"]


_, p1 = pip_zeile("Collecting aiohttp==3.14.4 (from -r /mnt/ein/kern.txt (line 7))")
check("erstes Paket: 1 von 5", p1 == {"name": "aiohttp", "bau": False, "nr": 1, "von": 5}, p1)
pip_zeile("Collecting numpy==2.0.2 (from -r /mnt/ein/kern.txt (line 1326))")
_, p2 = pip_zeile("  Preparing metadata (pyproject.toml): started")
check("numpy baut schon beim Vorbereiten", p2["name"] == "numpy" and p2["bau"] is True and p2["nr"] == 2, p2)
_, p2 = pip_zeile("  Preparing metadata (pyproject.toml): still running...")
check("… 'still running' aendert nichts", p2["bau"] is True, p2)
_, p2 = pip_zeile("  Preparing metadata (pyproject.toml): finished with status 'done'")
check("… danach nicht mehr", p2["bau"] is False, p2)
pip_zeile("Collecting dlib==20.0.0 (from -r /mnt/ein/skill.txt (line 1))")
v1, _ = pip_zeile("Collecting face-recognition-models==0.3.0 (from -r /mnt/ein/skill.txt (line 9))")
v2, p3 = pip_zeile("  Building wheel for numpy (pyproject.toml): finished with status 'done'")
check("ein fertig uebersetztes grosses Paket bringt den Balken deutlich voran", v2 - v1 >= 20 and p3["bau"] is False, (v1, v2))
v3, p3 = pip_zeile("  Building wheel for dlib (pyproject.toml): started")
check("gebaut wird dlib, der Balken wartet", p3["name"] == "dlib" and p3["bau"] is True and v3 == v2, (v3, p3))
pip_zeile("  Building wheel for dlib (pyproject.toml): finished with status 'done'")
v4, p4 = pip_zeile("Collecting pip")
ende_laden = sum(g for _, g in B.ABLAUF["an"][:2])
check("alles geladen: der Schritt ist voll, nicht mehr", start_laden < v1 and v4 == ende_laden and p4["nr"] == p4["von"] == 5, (start_laden, v4, ende_laden))
v5, p5 = pip_zeile("Collecting six (from irgendwas)")
check("ein indirekt gebrauchtes Paket: nie mehr als alle, nie zurueck", v5 == v4 and p5["nr"] == p5["von"] == 6, (v5, p5))
v6, p6 = pip_zeile("Collecting numpy==2.0.2 (from -r /mnt/ein/rest.txt)")
check("dasselbe Paket zaehlt einmal", p6["nr"] == 6, p6)
check("Fremdes in der Ausgabe ist kein Paketname", pip_zeile("Collecting <img src=x>")[1] == p6)
for was, gewohnt in (("erwartet", {"dlib": "20.0.0"}), ("unerwartet", {})):
    lauf = B.Lauf("f4", "an")
    with contextlib.redirect_stdout(io.StringIO()):
        lauf.schritt("laden", "x")
    z = B.Paketzaehler(lauf, {"kern": ["aiohttp==1"], "skill": ["face-recognition==1"], "rest": [], "gewohnt": gewohnt})
    pip_zeile("Collecting aiohttp==1")
    w1, _ = pip_zeile("Collecting face-recognition==1")
    w2, _ = pip_zeile("Collecting dlib>=19.7 (from face-recognition==1)")
    w3, _ = pip_zeile("  Building wheel for dlib (pyproject.toml): finished with status 'done'")
    check(f"dlib kommt nur indirekt ({was}): nie zurueck, am Ende ist der Schritt voll", w1 <= w2 and w3 == ende_laden, (w1, w2, w3))
    check("… und erwartet bleibt bis zum Bau Platz im Balken", was != "erwartet" or w2 < ende_laden - 30, w2)
check("der Paketstand steht nicht im Protokoll", not [q for q in lauf.d["protokoll"] if "Collecting" in q], lauf.d["protokoll"])
check("ohne Ablauf kein Balken (Ausschalten)", B.Lauf("f2", "aus").d["prozent"] is None)
lauf = B.Lauf("f3", "an")
lauf.d["start"] -= 125
lauf.ende(True)
check("die Dauer rechnet der Server", 125 <= (B.lauf_lesen() or {}).get("dauer_s", -1) <= 130, B.lauf_lesen())

# ── 12. AIDE ─────────────────────────────────────────────────────────────────
print("12. AIDE-Abgleich")
from backend import aide_abgleich as A  # noqa: E402
if not A.W:
    print("ABBRUCH: AIDE-Testwurzel nicht wirksam")
    sys.exit(2)
AW = Path(A.W)
OJ = AW / "opt/jarvis"
(AW / "var/lib/jarvis-code").mkdir(parents=True)
os.chmod(AW / "var/lib/jarvis-code", 0o700)
for rel in ("backend/a.py", "venv/lib/x.py", "venv/lib/fremd.py", "data/d.json"):
    schreibe(OJ / rel, rel)
A._dienst_benutzer = lambda uid: uid == DUID
os.chown(OJ / "data/d.json", DUID, DGID)
(AW / "var/lib/jarvis-code/schalter.json").write_text(json.dumps({"wert": "an", "zeit": 2000.0}))
with gzip.open(AW / "var/lib/jarvis-code/venv_stand.json.gz", "wt") as g:
    json.dump({"lib/x.py": hashlib.sha256(b"venv/lib/x.py").hexdigest()}, g)


def grund(pfad, attrs, art="geaendert", basis=1000.0):
    return A._code_schutz_erklaert({"pfad": pfad, "attrs": attrs, "art": art}, {"code_schutz": A.code_schutz_laden(basis)})


NUR, INHALT = "f   p.ug...  ....", "f  >b... mc..H.. .ug"
check("Eigentuemerwechsel nach dem Einschalten: erklaert", bool(grund("/opt/jarvis/backend/a.py", NUR)))
check("… nicht, wenn auch der Inhalt anders ist", grund("/opt/jarvis/backend/a.py", INHALT) is None)
check("… nicht, wenn seitdem niemand umgeschaltet hat", grund("/opt/jarvis/backend/a.py", NUR, basis=3000.0) is None)
os.chown(OJ / "backend/a.py", DUID, DGID)
check("… nicht, wenn die Datei dem Dienst gehoert", grund("/opt/jarvis/backend/a.py", NUR) is None)
os.chown(OJ / "backend/a.py", 0, 0)
os.chmod(OJ / "backend/a.py", 0o4755)
check("… nie mit s-Bit", grund("/opt/jarvis/backend/a.py", NUR) is None)
check("Paketdatei mit festgehaltener Pruefsumme: erklaert, auch spaeter", bool(grund("/opt/jarvis/venv/lib/x.py", INHALT, basis=3000.0)))
check("… mit anderer Pruefsumme oder unbekannt: Befund", grund("/opt/jarvis/venv/lib/fremd.py", "f++++++++", "neu") is None)
(OJ / "venv/lib/x.py").write_text("manipuliert")
check("… nachtraeglich geaendert: Befund", grund("/opt/jarvis/venv/lib/x.py", INHALT) is None)
os.chmod(OJ / "backend/a.py", 0o644)
check("Gegenkontrolle: dieselbe Datei waere jetzt erklaert", bool(grund("/opt/jarvis/backend/a.py", NUR)))
# Umgelegt UND aktualisiert in derselben Nacht (DEV 03.12.2026: 213 Dateien)
UG_H = "f >b.ug mc..H.. ."


def blob(inhalt):
    return hashlib.sha1(b"blob %d\0" % len(inhalt) + inhalt).hexdigest()


def k_neu(basis=1000.0, baum=None):
    return {"code_schutz": A.code_schutz_laden(basis), "entwicklung": True,
            "baum": {"backend/a.py": blob(b"backend/a.py")} if baum is None else baum}


def ug(attrs=UG_H, **kw):
    e, k = {"pfad": "/opt/jarvis/backend/a.py", "attrs": attrs, "art": "geaendert"}, k_neu(**kw)
    return A._code_schutz_erklaert(e, k), A._arbeitsstand(e, k)


ANDERS = {"backend/a.py": "0" * 40}
check("Eigentuemer und signierter Inhalt zugleich: erklaert", "signiert" in str(ug()[0]), ug())
check("… Inhalt weicht vom Stand ab: nicht erklaert, auf DEV Arbeitsstand", ug(baum=ANDERS) == (None, True), ug(baum=ANDERS))
check("… niemand hat umgeschaltet: Befund", ug(basis=3000.0) == (None, False), ug(basis=3000.0))
os.chown(OJ / "backend/a.py", DUID, DGID)
check("… gehoert dem Dienst statt root: Befund", ug() == (None, False) and ug(baum=ANDERS) == (None, False))
os.chown(OJ / "backend/a.py", 0, DGID)
check("… fremde Gruppe: Befund", ug() == (None, False) and ug(baum=ANDERS) == (None, False))
os.chown(OJ / "backend/a.py", 0, 0)
for modus in (0o4755, 0o666, 0o600):
    os.chmod(OJ / "backend/a.py", modus)
    check(f"… Rechte {modus:04o}: Befund", ug() == (None, False) and ug(baum=ANDERS) == (None, False), ug())
os.chmod(OJ / "backend/a.py", 0o644)
check("… Linkziel oder erweiterte Merkmale: Befund", ug("f >b.ug mc..H.X .") == (None, False))
# Das alte .git in der Ablage gehoert noch dem Dienst (DEV 03.12.2026: 4230 Eintraege)
CA = AW / "var/lib/jarvis-code"
(CA / "vorher/git").mkdir(parents=True)
os.chmod(CA / "vorher", 0o700)
for rel in ("vorher/git/config", "anderswo"):
    (CA / rel).write_text("x")
    os.chown(CA / rel, DUID, DGID)


def abl(rel):
    return grund("/var/lib/jarvis-code/" + rel, "f++++++++", "neu")


check("Stand vor dem Einschalten gehoert dem Dienst: erklaert", bool(abl("vorher/git/config")))
check("… ausserhalb von vorher/: Befund", abl("anderswo") is None)
os.chown(CA / "vorher/git/config", DUID + 1, DGID)
check("… fremder Eigentuemer: Befund", abl("vorher/git/config") is None)
os.chown(CA / "vorher/git/config", DUID, DGID)
os.chmod(CA / "vorher/git/config", 0o4755)
check("… mit s-Bit: Befund", abl("vorher/git/config") is None)
os.chmod(CA / "vorher/git/config", 0o644)
os.chmod(CA / "vorher", 0o755)
check("… vorher/ fuer andere offen: Befund", abl("vorher/git/config") is None)
os.chmod(CA / "vorher", 0o700)
check("Gegenkontrolle: wieder erklaert", bool(abl("vorher/git/config")))
os.chmod(AW / "var/lib/jarvis-code", 0o755)
check("Ablage nicht 0700: erklaert nichts", grund("/opt/jarvis/backend/a.py", NUR) is None and grund("/var/lib/jarvis-code/x", "f++", "neu") is None)

shutil.rmtree(SAND, ignore_errors=True)
print(f"\nERGEBNIS: {OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
