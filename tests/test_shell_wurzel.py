#!/usr/bin/env python3
"""Pentest "Hardening" F-13 / F-16 / F-19: was ein Shell-Lauf vom Server sieht.

DIE BEFUNDE (2026-11-17):
  F-13  Shell sieht das Dateisystem des Servers  – bis dahin ``--dev-bind / /``,
        die harte Grenze waren allein die OS-Rechte. Auf DEV gemessen las der
        Sandbox-Benutzer 72.722 Dateien unter /opt/jarvis, dazu /var/log,
        /etc/jarvis und /run.
  F-19  Alles, was die Shell lesen kann, laesst sich als Datei herunterladen –
        ``cp <serverdatei> /tmp/`` plus Liefer-Marker.
  F-16  Versionsverlauf (.git) trotz Pfadfilter lesbar – .git lag mit 0755 da.

DIE ZUSAGEN, die dieser Waechter festschreibt:
  1. Die Wissensorte der Shell sind DIESELBEN, die das filesystem-Werkzeug
     lesen darf (``sandbox.READ_ROOTS`` ohne /tmp und data/documents) – zwei
     Listen fuer dieselbe Frage laufen sonst auseinander.
  2. ``.git`` steht in ``PRIVATE_DIRS`` und ``harden_data_dirs`` setzt es
     WIRKLICH auf 0750 (gegen einen echten Baum im Sandkasten ausgefuehrt).
  3. Der echte bwrap-Lauf (mit installiertem bwrap) sieht weder den Projektbaum
     noch /etc/jarvis, WOHL ABER einen eingebundenen Wissensort.

Laeuft ohne ``backend.config`` (Register: der echte Import schreibt die
Live-settings.json). Exit 2 = konnte nicht messen.

Lauf:  python3 tests/test_shell_wurzel.py
"""

import ast
import os
import shutil
import subprocess
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_ok = _fail = 0


def pruefe(bed, text, detail=""):
    global _ok, _fail
    if bed:
        _ok += 1
        print(f"  ok   {text}")
    else:
        _fail += 1
        print(f"  FAIL {text}" + (f" – {detail}" if detail else ""))


def abbruch(grund):
    print(f"ABBRUCH (Exit 2): {grund}")
    sys.exit(2)


try:
    from backend import lauf_tmp as LT      # noqa: E402
    from backend import sandbox as SB       # noqa: E402
except Exception as e:  # noqa: BLE001
    abbruch(f"Module nicht ladbar: {e}")
if "backend.config" in sys.modules:
    abbruch("backend.config wurde geladen – der Test wuerde die Live-Konfiguration anfassen")

# ─── 1. Wissensorte: die Shell sieht KEINEN (seit 2026-12-01) ────────────────
# Bis 2026-12-01 galt hier "Wissensorte der Shell = Leseorte des
# filesystem-Werkzeugs". Seit Wissensgruppen eine Leseschranke sind, bindet die
# Shell keinen Wissensort mehr ein (alle Domain-Benutzer teilen EINEN
# Sandbox-Benutzer, eine Bindung haette jede Schranke per ``cat`` umgangen);
# das Werkzeug liest weiter – je Datei mit Leserecht (tests/test_wissen_leserechte.py).
print("1. Wissensorte: Shell keine, Werkzeug mit Leserecht je Datei")
_soll = {str(r) for r in SB.READ_ROOTS} - {str(Path("/tmp").resolve()),
                                          str(SB.DOCS_ROOT)}
pruefe(len(_soll) >= 2, "Positivkontrolle: READ_ROOTS nennt Wissensorte", str(_soll))
pruefe(tuple(LT.WISSEN_ORTE) == (), "die Shell bindet keinen Wissensort ein",
       str(LT.WISSEN_ORTE))
pruefe({str(r) for r in SB.WISSEN_ROOTS} == _soll,
       "jeder Leseort des Werkzeugs (ohne /tmp, data/documents) prueft das Leserecht",
       f"ohne Leserecht: {sorted(_soll - {str(r) for r in SB.WISSEN_ROOTS})}")

# ─── 2. Aufbau der Wurzel ───────────────────────────────────────────────────
print("2. Aufbau der Wurzel")
_w = LT.minimal_wurzel()
_s = " ".join(_w)
pruefe("--ro-bind /usr /usr" in _s, "/usr schreibgeschuetzt")
pruefe("--dev /dev" in _s, "frische Geraeteknoten (2>/dev/null)")
pruefe("/" not in [_w[i + 1] for i, t in enumerate(_w[:-1]) if t in ("--bind", "--ro-bind", "--dev-bind")],
       "die Wurzel / wird NICHT eingebunden")
pruefe(str(LT.PROJECT_ROOT) not in [_w[i + 1] for i, t in enumerate(_w[:-1])
                                    if t in ("--bind", "--ro-bind", "--dev-bind")],
       "der Projektbaum wird NICHT eingebunden")
# Feste Erwartung statt Schleife ueber LT.ETC_VERBORGEN: sonst waere eine
# geleerte Liste trivial erfuellt (die Pruefung liefe gar nicht).
for v in ("/etc/jarvis", "/etc/ssh"):
    if os.path.isdir(v):
        pruefe(f"--tmpfs {v}" in _s, f"{v} im Lauf verdeckt")

# ─── 3. .git wird auf 0750 gezogen (F-16) ───────────────────────────────────
print("3. harden_data_dirs zieht .git auf 0750")
pruefe(".git" in SB.PRIVATE_DIRS, ".git steht in PRIVATE_DIRS")
with tempfile.TemporaryDirectory() as tmp:
    baum = Path(tmp)
    (baum / ".git" / "objects").mkdir(parents=True)
    (baum / ".git").chmod(0o755)
    alt = SB.PROJECT_ROOT
    try:
        SB.PROJECT_ROOT = baum
        if Path(SB.PROJECT_ROOT) != baum:
            abbruch("Sandkasten greift nicht (PROJECT_ROOT nicht umgebogen)")
        SB.harden_data_dirs()
    finally:
        SB.PROJECT_ROOT = alt
    pruefe(((baum / ".git").stat().st_mode & 0o777) == 0o750,
           ".git danach 0750", oct((baum / ".git").stat().st_mode & 0o777))

# ─── 3b. F-18: interne Ablage der Wissensverwaltung ─────────────────────────
print("3b. F-18: Entwuerfe, Gruppenkonfiguration, Suchindex")
_kn = SB.PROJECT_ROOT / "data" / "knowledge"
_fall = {
    "Entwurf": _kn / "pending" / "0123abcd.json",
    "Entwurfs-Ordner": _kn / "pending",
    "Gruppenkonfiguration": _kn / ".groups.json",
    "Gruppen-Sicherung": _kn / ".groups.json.bak",
}
_frei = _kn / "extract_1234abcd_Handbuch.md"
# Seit 2026-12-01 haengt eine gewoehnliche Wissensdatei am Leserecht je
# Wissensgruppe; fuer die Positivkontrolle gilt sie als lesbar – gemeint ist
# "die F-18-Sperre trifft nicht JEDE Datei in data/knowledge".
_lesbar_alt = SB.wissen_datei_lesbar
SB.wissen_datei_lesbar = lambda rp, b: True
_erl, _ = SB.authorize_fs("read", str(_frei), username="alice")
pruefe(_erl, "Positivkontrolle: gewoehnliche (freigegebene) Wissensdatei bleibt lesbar")
for name, pfad in _fall.items():
    erl, grund = SB.authorize_fs("read", str(pfad), username="alice")
    pruefe(not erl and "Wissensverwaltung" in grund,
           f"Dateiwerkzeug: {name} gesperrt, mit Begruendung", f"{erl} {grund!r}")
    pruefe(not SB.fs_target_sensitive(str(pfad)),
           f"{name}: WEICHE Sperre (kein Angriffsindiz, keine Kontosperre)")
SB.wissen_datei_lesbar = _lesbar_alt
_ordner = {str(SB.PROJECT_ROOT / r) for r in SB.WISSEN_INTERN_REL
           if not r.endswith(".json")}
pruefe(_ordner == set(LT.WISSEN_VERDECKT),
       "jeder gesperrte Ordner ist in der Shell verdeckt (Gleichstand)",
       f"Werkzeug {sorted(_ordner)} / Shell {sorted(LT.WISSEN_VERDECKT)}")
for rel in ("data/knowledge/pending", "data/vector_store"):
    pruefe(rel in SB.PRIVATE_DIRS, f"{rel} steht in PRIVATE_DIRS")
pruefe("data/knowledge/.groups.json" in SB.PRIVATE_FILES,
       "data/knowledge/.groups.json steht in PRIVATE_FILES")
with tempfile.TemporaryDirectory() as tmp:
    baum = Path(tmp)
    for d in ("data/knowledge/pending", "data/vector_store"):
        (baum / d).mkdir(parents=True)
        (baum / d).chmod(0o755)
    for f in ("data/knowledge/.groups.json", "data/knowledge/.groups.json.bak",
              "data/knowledge/extract_x.md"):
        (baum / f).write_text("{}", encoding="utf-8")
        (baum / f).chmod(0o644)
    alt = SB.PROJECT_ROOT
    try:
        SB.PROJECT_ROOT = baum
        SB.harden_data_dirs()
    finally:
        SB.PROJECT_ROOT = alt
    _m = lambda r: (baum / r).stat().st_mode & 0o777
    pruefe(_m("data/knowledge/pending") == 0o750, "Entwurfs-Ordner danach 0750",
           oct(_m("data/knowledge/pending")))
    pruefe(_m("data/vector_store") == 0o750, "Suchindex-Ordner danach 0750",
           oct(_m("data/vector_store")))
    pruefe(_m("data/knowledge/.groups.json") == 0o640, ".groups.json danach 0640",
           oct(_m("data/knowledge/.groups.json")))
    pruefe(_m("data/knowledge/.groups.json.bak") == 0o640, ".groups.json.bak danach 0640",
           oct(_m("data/knowledge/.groups.json.bak")))
    pruefe(_m("data/knowledge/extract_x.md") == 0o644,
           "gewoehnliche Wissensdatei bleibt unberuehrt (0644)")

# ─── 3c. F-02 / F-15: Anweisungsdateien und Schwachstellenpruefung ──────────
print("3c. F-02/F-15: Anweisungen (auch Sicherungen) und CVE-Ergebnis auf 0750")
with tempfile.TemporaryDirectory() as tmp:
    baum = Path(tmp)
    _dirs = ("data/instructions", "data/instructions_default",
             "data/instructions-safe-20260804-191216", "data/cve")
    for d in _dirs:
        (baum / d).mkdir(parents=True)
        (baum / d).chmod(0o755)
        (baum / d / "x.md").write_text("x", encoding="utf-8")
        (baum / d / "x.md").chmod(0o644)
    # Gegenstuecke, die das Muster NICHT anfassen darf: eine gleichnamige DATEI
    # und ein Verweis auf ein fremdes Verzeichnis.
    (baum / "data" / "instructions_notiz.txt").write_text("x", encoding="utf-8")
    (baum / "data" / "instructions_notiz.txt").chmod(0o644)
    fremd = baum / "fremd"
    fremd.mkdir()
    fremd.chmod(0o755)
    (baum / "data" / "instructions-verweis").symlink_to(fremd)
    alt = SB.PROJECT_ROOT
    try:
        SB.PROJECT_ROOT = baum
        SB.harden_data_dirs()
    finally:
        SB.PROJECT_ROOT = alt
    for d in _dirs:
        m = (baum / d).stat().st_mode & 0o777
        pruefe(m == 0o750, f"{d} danach 0750", oct(m))
    pruefe(((baum / "data" / "instructions_notiz.txt").stat().st_mode & 0o777) == 0o644,
           "gleichnamige DATEI bleibt unberuehrt")
    pruefe((fremd.stat().st_mode & 0o777) == 0o755,
           "Verweis-Ziel bleibt unberuehrt (keine Rechte ueber einen Symlink)")
pruefe("data/cve" in SB.PRIVATE_DIRS, "data/cve steht in PRIVATE_DIRS")

# ─── 3d. Kamera-Skill: Gesichtsbilder und Gesichtsmerkmale ──────────────────
# Anlass (DEV 2026-12-03): data/vision stand in keiner Liste, der Ordner lag mit
# 0755 da. Zwei Zusagen: der Start zieht Bestand nach, und der Skill legt den
# Ordner selbst geschlossen an – er entsteht erst bei der ersten Benutzung.
print("3d. data/vision: Bestand beim Start, neuer Ordner durch den Skill")
pruefe("data/vision" in SB.PRIVATE_DIRS, "data/vision steht in PRIVATE_DIRS")
_engine = ast.parse((ROOT / "skills" / "vision" / "vision_engine.py")
                    .read_text(encoding="utf-8"))
_klasse = next((k for k in _engine.body
                if isinstance(k, ast.ClassDef) and k.name == "VisionEngine"), None)
if _klasse is None:
    abbruch("Klasse VisionEngine nicht gefunden")
_meth = {k.name: k for k in _klasse.body if isinstance(k, ast.FunctionDef)}
if "__init__" not in _meth:
    abbruch("VisionEngine.__init__ nicht gefunden")
pruefe(any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
           and n.func.attr == "_ordner_anlegen" for n in ast.walk(_meth["__init__"])),
       "die Engine legt ihre Ablage beim Start ueber _ordner_anlegen an")
with tempfile.TemporaryDirectory() as tmp:
    baum = Path(tmp)
    (baum / "data" / "vision").mkdir(parents=True)
    (baum / "data" / "vision").chmod(0o755)
    alt = SB.PROJECT_ROOT
    try:
        SB.PROJECT_ROOT = baum
        SB.harden_data_dirs()
    finally:
        SB.PROJECT_ROOT = alt
    m = (baum / "data" / "vision").stat().st_mode & 0o777
    pruefe(m == 0o750, "data/vision danach 0750", oct(m))
    if "_ordner_anlegen" not in _meth:
        pruefe(False, "neue Kamera-Ablage entsteht mit 0750", "Methode fehlt")
    else:
        _ns = {"log": types.SimpleNamespace(warning=lambda *a, **k: None)}
        exec(compile(ast.Module([_meth["_ordner_anlegen"]], []), "engine", "exec"), _ns)
        for name, vorhanden in (("neue", False), ("offen vorhandene", True)):
            ziel = baum / name.replace(" ", "_")
            if vorhanden:
                ziel.mkdir()
                ziel.chmod(0o755)
            _alt_umask = os.umask(0o022)      # wie der Dienst
            try:
                _ns["_ordner_anlegen"](types.SimpleNamespace(
                    data_dir=ziel, faces_dir=ziel / "faces"))
            finally:
                os.umask(_alt_umask)
            m = ziel.stat().st_mode & 0o777
            pruefe(m == 0o750 and (ziel / "faces").is_dir(),
                   f"{name} Kamera-Ablage steht auf 0750", oct(m))

# ─── 3e. data/ selbst gehoert dem Dienst allein (Haertungsliste, Punkt 97) ──
print("3e. data/ auf 0700, und die Shell braucht keinen Weg dorthin")
with tempfile.TemporaryDirectory() as tmp:
    baum = Path(tmp)
    (baum / "data" / "neuer_ordner").mkdir(parents=True)
    (baum / "data").chmod(0o755)
    alt = SB.PROJECT_ROOT
    try:
        SB.PROJECT_ROOT = baum
        SB.harden_data_dirs()
    finally:
        SB.PROJECT_ROOT = alt
    m = (baum / "data").stat().st_mode & 0o777
    pruefe(m == 0o700, "data danach 0700", oct(m))
_daten = LT.PROJECT_ROOT / "data"
pruefe(not [w for w in LT.WISSEN_ORTE if Path(w).is_relative_to(_daten)],
       "kein Wissensort der Shell liegt unter data (0700 sperrte ihn aus)",
       str(LT.WISSEN_ORTE))

# ─── 4. Echter Lauf ─────────────────────────────────────────────────────────
print("4. Echter bwrap-Lauf")
if not os.path.exists(LT.BWRAP):
    print("  (uebersprungen: bwrap ist auf diesem Rechner nicht installiert)")
else:
    lauf_dir = Path(tempfile.mkdtemp(prefix="wurzel_", dir="/tmp"))
    wissen = Path(tempfile.mkdtemp(prefix="wissen_", dir=str(Path.home())))
    (wissen / "handbuch.txt").write_text("WISSENSINHALT", encoding="utf-8")
    os.chmod(wissen, 0o755)
    os.chmod(wissen / "handbuch.txt", 0o644)
    (wissen / "pending").mkdir()
    (wissen / "pending" / "entwurf.json").write_text("ENTWURFSINHALT", encoding="utf-8")
    os.chmod(wissen / "pending", 0o755)
    os.chmod(wissen / "pending" / "entwurf.json", 0o644)
    alt_orte, alt_verd = LT.WISSEN_ORTE, LT.WISSEN_VERDECKT
    try:
        LT.WISSEN_ORTE = (str(wissen),)
        LT.WISSEN_VERDECKT = (str(wissen / "pending"),)

        def lauf(cmd):
            b = LT.sandbox_befehl("", cmd, lauf_dir, (), _pruefen=True)
            r = subprocess.run(["/bin/bash", "-c", b], capture_output=True,
                               text=True, timeout=60)
            return (r.stdout or "") + (r.stderr or "")

        _quelle = Path(LT.__file__).resolve()
        pruefe(_quelle.is_file(), "Positivkontrolle: Quellcode existiert auf dem Host")
        aus = lauf("echo LAEUFT")
        if "LAEUFT" not in aus:
            abbruch(f"bwrap-Lauf startet hier nicht: {aus.strip()[:200]}")
        aus = lauf(f"test -e {_quelle} && echo SICHTBAR || echo WEG")
        pruefe("WEG" in aus, "Projektbaum im Lauf NICHT VORHANDEN", aus.strip())
        aus = lauf(f"test -e {LT.PROJECT_ROOT}/.git && echo SICHTBAR || echo WEG")
        pruefe("WEG" in aus, ".git im Lauf NICHT VORHANDEN (F-16)", aus.strip())
        if os.path.isdir("/etc/jarvis") and any(Path("/etc/jarvis").iterdir()):
            aus = lauf("ls -A /etc/jarvis | wc -l")
            pruefe(aus.strip().endswith("0"), "/etc/jarvis im Lauf leer", aus.strip())
        # Hausvorlage (ECHT 2026-12-23): der Pfad, den der Prompt nennt, muss im
        # Lauf eine lesbare Datei sein – ohne dass data/ sichtbar wird.
        alt_v, dienst = LT.VORLAGEN_PFAD, wissen / "data" / "vorlagen"
        dienst.mkdir(parents=True)
        (dienst / "standard.pptx").write_text("HAUSVORLAGE", encoding="utf-8")
        (dienst / "notiz.txt").write_text("INTERN", encoding="utf-8")
        os.utime(dienst / "standard.pptx", (1_700_000_000,) * 2)
        os.chmod(wissen / "data", 0o700)
        LT.WISSEN_ORTE, LT.WISSEN_VERDECKT = (), ()
        LT.VORLAGEN_PFAD = str(dienst)
        try:
            LT.vorlagen_bereitstellen(lauf_dir)
            aus = lauf(f"cat {dienst}/standard.pptx; ls -A {dienst} {wissen}/data")
            pruefe("HAUSVORLAGE" in aus, "Hausvorlage im Lauf unter ihrem gewohnten Pfad lesbar", aus.strip()[:160])
            pruefe("notiz.txt" not in aus, "…und nur Vorlagen, nichts sonst aus dem Ordner", aus.strip()[:160])
            kopie = lauf_dir / LT.VORLAGEN_ABLAGE / "standard.pptx"
            pruefe(kopie.is_file() and kopie.stat().st_mtime == 1_700_000_000,
                   "Kopie traegt die Zeit des Originals (gilt nie als Ergebnis des Laufs)")
            pruefe(kopie.is_file() and kopie.stat().st_mode & 0o004 and kopie.parent.stat().st_mode & 0o005 == 0o005,
                   "Kopie ist fuer den Sandbox-Benutzer lesbar")
            lauf(f"echo KAPUTT > {dienst}/standard.pptx")
            pruefe((dienst / "standard.pptx").read_text() == "HAUSVORLAGE", "der Lauf kann das Original nicht aendern")
            LT.vorlagen_bereitstellen(lauf_dir)
            pruefe("HAUSVORLAGE" in lauf(f"cat {dienst}/standard.pptx"), "eine im Lauf veraenderte Kopie wird erneuert")
            shutil.rmtree(lauf_dir / LT.VORLAGEN_ABLAGE, ignore_errors=True)
            fremd = wissen / "fremd"
            fremd.mkdir()
            (lauf_dir / LT.VORLAGEN_ABLAGE).symlink_to(fremd)
            LT.vorlagen_bereitstellen(lauf_dir)
            pruefe(not list(fremd.iterdir()), "einem Verweis der Shell folgt der Dienst nicht")
            (lauf_dir / LT.VORLAGEN_ABLAGE).unlink()
        finally:
            LT.VORLAGEN_PFAD = alt_v
            LT.WISSEN_ORTE, LT.WISSEN_VERDECKT = (str(wissen),), (str(wissen / "pending"),)
        aus = lauf(f"cat {wissen}/handbuch.txt")
        pruefe("WISSENSINHALT" in aus, "eingebundener Wissensort ist lesbar",
               aus.strip()[:120])
        aus = lauf(f"echo x > {wissen}/neu.txt 2>&1 || echo VERWEIGERT")
        pruefe("VERWEIGERT" in aus and not (wissen / "neu.txt").exists(),
               "Wissensort ist im Lauf NICHT beschreibbar", aus.strip()[:120])
        # F-18: Positivkontrolle ist die lesbare Datei eine Zeile hoeher; der
        # Entwurf liegt auf dem Host 0644 – nur das Verdecken haelt ihn fern.
        aus = lauf(f"cat {wissen}/pending/entwurf.json 2>&1; ls -A {wissen}/pending | wc -l")
        pruefe("ENTWURFSINHALT" not in aus and aus.strip().endswith("0"),
               "Entwurfs-Ordner ist im Lauf leer (F-18)", aus.strip()[:160])
    finally:
        LT.WISSEN_ORTE, LT.WISSEN_VERDECKT = alt_orte, alt_verd
        shutil.rmtree(lauf_dir, ignore_errors=True)
        shutil.rmtree(wissen, ignore_errors=True)

# Der Prompt nennt genau diesen Pfad, und das Shell-Werkzeug stellt ihn her.
_shell = ast.parse((ROOT / "backend" / "tools" / "shell.py").read_text(encoding="utf-8"))
_rufe = [k for k in ast.walk(_shell) if isinstance(k, ast.Call)
         and any(getattr(a, "attr", "") == "vorlagen_bereitstellen" for a in k.args)]
pruefe(len(_rufe) == 1, "das Shell-Werkzeug stellt die Vorlagen vor dem Lauf bereit")
_vl = (ROOT / "skills" / "office" / "vorlage.py").read_text(encoding="utf-8")
pruefe('/ "data" / "vorlagen"' in _vl and LT.VORLAGEN_PFAD == str(LT.PROJECT_ROOT / "data" / "vorlagen"),
       "Office-Werkzeug und Shell meinen denselben Vorlagenordner")

print(f"\n{_ok} OK, {_fail} FAIL")
sys.exit(1 if _fail else 0)
