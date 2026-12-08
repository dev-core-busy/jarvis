#!/usr/bin/env python3
"""Waechter: Systemauslastung hinter der CPU-Anzeige (`backend/system_load.py`,
`/api/system/load`, `frontend/js/sysload.js`).

  1. der Bericht MISST WIRKLICH: ein eigens gestarteter Rechenprozess muss in
     der Liste stehen, mit spuerbarer CPU-Last – eine Liste, in der alles 0 %
     hat (Einzelaufruf von `cpu_percent` ohne Messfenster), sieht aus wie
     Entwarnung und ist eine falsche Sonde
  2. hoechstens 20 Prozesse, absteigend nach CPU
  3. alle vier Bereiche (CPU, Speicher, Netz, Platte) sind im Bericht
  4. Endpunkt: nur Administratoren (`require_local_auth`), Messung NICHT im
     Event-Loop (`asyncio.to_thread`) – am Syntaxbaum, nicht am Text
  5. Oberflaeche: /portal bindet das Modul ein, Admin-Frage ueber /api/me,
     jeder benutzte i18n-Schluessel existiert auf DE UND EN

Exit 0 = gruen, 1 = rot, 2 = konnte nicht laufen.
"""
import ast
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

ok = fail = 0


def abschnitt(t):
    print("\n\033[1m%s\033[0m" % t)


def check(name, cond, detail=""):
    global ok, fail
    if bool(cond):
        ok += 1
        print("  \033[32m✓\033[0m %s" % name)
    else:
        fail += 1
        print("  \033[31m✗\033[0m %s%s" % (name, (" – " + str(detail)) if detail else ""))


def abbruch(grund):
    print("\033[33mKONNTE NICHT LAUFEN: %s\033[0m" % grund)
    sys.exit(2)


# ── Positivkontrolle ─────────────────────────────────────────────────────
try:
    import psutil  # noqa: F401
    from backend import system_load
except Exception as e:  # pragma: no cover
    abbruch(f"backend.system_load nicht importierbar: {e}")

MAIN = ROOT / "backend" / "main.py"
JS = ROOT / "frontend" / "js" / "sysload.js"
I18N = ROOT / "frontend" / "js" / "i18n.js"
PORTAL = ROOT / "frontend" / "portal.html"
for p in (MAIN, JS, I18N, PORTAL):
    if not p.exists():
        abbruch(f"{p} fehlt")

# ── 1-3. Der Bericht misst ───────────────────────────────────────────────
abschnitt("1. Der Bericht misst wirklich (Rechenprozess muss oben stehen)")
last = subprocess.Popen([sys.executable, "-c", "while True: pass"])
try:
    time.sleep(0.3)
    b = system_load.bericht()
finally:
    last.kill()
    last.wait()

procs = b.get("prozesse") or []
if not procs:
    abbruch("Bericht ohne Prozesse – Messung nicht deutbar")
eigen = [p for p in procs if p.get("pid") == last.pid]
check("Rechenprozess steht in der Liste", bool(eigen),
      f"PID {last.pid} fehlt; oben: {[(p['pid'], p['cpu']) for p in procs[:5]]}")
check("Rechenprozess hat spuerbare CPU-Last (> 30 %)",
      bool(eigen) and eigen[0].get("cpu", 0) > 30,
      eigen[0].get("cpu") if eigen else "–")
check("nicht alles 0 %", any((p.get("cpu") or 0) > 0 for p in procs))

abschnitt("2. Hoechstens 20, absteigend nach CPU")
check(f"hoechstens 20 Prozesse ({len(procs)})", 0 < len(procs) <= 20)
werte = [p.get("cpu", 0) for p in procs]
check("absteigend sortiert", werte == sorted(werte, reverse=True), werte)
check("Gesamtzahl >= gelistete", (b.get("prozesse_gesamt") or 0) >= len(procs))
felder = {"pid", "name", "user", "cpu", "rss", "cmd"}
check("jede Zeile traegt pid/name/user/cpu/rss/cmd",
      all(felder <= set(p) for p in procs))

abschnitt("3. CPU, Speicher, Netz, Platte")
cpu = b.get("cpu") or {}
check("CPU gesamt + je Kern", "prozent" in cpu and
      len(cpu.get("je_kern") or []) == cpu.get("kerne"))
check("Speicher mit Gesamt/Belegt/Prozent",
      {"gesamt", "belegt", "prozent"} <= set(b.get("speicher") or {}))
check("Netz mit Raten", {"rx_rate", "tx_rate"} <= set(b.get("netz") or {}))
pl = b.get("platte") or {}
check("Platte mit I/O und mindestens einer Partition",
      "io" in pl and len(pl.get("partitionen") or []) >= 1)

abschnitt("3b. Platte: ein Eintrag je Dateisystem, nicht je Bind-Mount")
# Der Dienst sieht unter systemd-Haertung /home, /var/tmp, /opt/jarvis ... als
# Bind-Mounts DESSELBEN Dateisystems wie / – im Popup stand dieselbe Platte
# achtmal. Attrappe mit der echten Form (sdiskpart / sdiskusage), /home steht
# absichtlich VOR /, damit "kuerzester Pfad gewinnt" gemessen wird und nicht
# die Reihenfolge.
import types
from collections import namedtuple

_Teil = namedtuple("sdiskpart", "device mountpoint fstype opts")
_Nutz = namedtuple("sdiskusage", "total used free percent")
_GERAET = {"/home": 1, "/": 1, "/var/tmp": 1, "/opt/jarvis": 1,
           "/boot": 2, "/daten": 3}
_teile = [_Teil("/dev/sda1" if g == 1 else f"/dev/sd{g}", mp, "ext4", "rw")
          for mp, g in _GERAET.items()]
_teile.append(_Teil("//srv/x", "/mnt/rag/share_0", "cifs", "rw"))
_echt_ps, _echt_os = system_load.psutil, system_load.os
system_load.psutil = types.SimpleNamespace(
    disk_partitions=lambda all=False: list(_teile),
    disk_usage=lambda mp: _Nutz(100, 24 * _GERAET[mp], 100 - 24 * _GERAET[mp],
                                24.0 * _GERAET[mp]))
system_load.os = types.SimpleNamespace(
    stat=lambda mp: types.SimpleNamespace(st_dev=_GERAET[mp]),
    major=os.major, minor=os.minor)
import tempfile
_leer_sys = Path(tempfile.mkdtemp(prefix="sysload_leer_"))
_echt_sys = system_load.SYS
system_load.SYS = _leer_sys
try:
    platten = system_load._platten()
finally:
    system_load.psutil, system_load.os = _echt_ps, _echt_os
    system_load.SYS = _echt_sys
    _leer_sys.rmdir()
mounts = [p.get("mount") for p in platten]
if not mounts:
    abbruch("Attrappe liefert gar keine Platte – Messung nicht deutbar")
check("je Geraet genau ein Eintrag (/, /boot, /daten)",
      sorted(mounts) == ["/", "/boot", "/daten"], mounts)
check("Bind-Mounts von / erscheinen nicht", not ({"/home", "/var/tmp",
      "/opt/jarvis"} & set(mounts)), mounts)
check("Netzlaufwerk bleibt draussen", "/mnt/rag/share_0" not in mounts, mounts)
check("ohne sysfs-Eintrag ist das Laufwerk UNBEKANNT (leer), nicht geraten",
      all(p.get("laufwerke") == [] for p in platten), [p.get("laufwerke") for p in platten])

abschnitt("3c. Laufwerke: Zuordnung durch Partition, LUKS+LVM und RAID")
# Ein nachgebauter sysfs-Baum mit der ECHTEN Form: /sys/block/X und
# /sys/dev/block/MAJ:MIN sind Verweise in /sys/devices, Partitionen liegen als
# Unterordner ihres Laufwerks mit einer Datei `partition`, dm-/md-Geraete
# fuehren ihre Unterlage unter `slaves`. Anlass: das Popup zeigte nur
# Einhaengepunkte, wie viele Platten ein System hat, war nicht abzulesen.
import shutil
_sys = Path(tempfile.mkdtemp(prefix="sysload_sys_"))
_pci = _sys / "devices" / "pci0000:00" / "block"
_virt = _sys / "devices" / "virtual" / "block"
for d in (_sys / "block", _sys / "dev" / "block", _sys / "class" / "block"):
    d.mkdir(parents=True)


def _verweis(von, ziel):
    von.symlink_to(os.path.relpath(ziel, von.parent))


def _platte(name, sektoren, modell, teile=(), basis=_pci, physisch=True):
    d = basis / name
    d.mkdir(parents=True)
    (d / "size").write_text(f"{sektoren}\n")
    if physisch:
        (d / "device").mkdir()
        (d / "device" / "model").write_text(modell + "   \n")
    _verweis(_sys / "block" / name, d)
    _verweis(_sys / "class" / "block" / name, d)
    for t in teile:
        (d / t).mkdir()
        (d / t / "partition").write_text("1\n")
        _verweis(_sys / "class" / "block" / t, d / t)
    return d


def _nummer(maj, mi, ziel):
    _verweis(_sys / "dev" / "block" / f"{maj}:{mi}", ziel)


def _slaves(d, *unter):
    (d / "slaves").mkdir()
    for u in unter:
        _verweis(d / "slaves" / u.name, u)


GIB100 = 100 * 1024 ** 3 // 512
try:
    sda = _platte("sda", GIB100, "Virtual disk", ("sda1",))
    sdb = _platte("sdb", GIB100, "Virtual disk", ("sdb1",))
    sdc = _platte("sdc", GIB100 // 2, "Daten", ("sdc1",))
    sdd = _platte("sdd", GIB100 // 2, "Daten", ("sdd1",))
    sde = _platte("sde", GIB100 // 4, "Leer")
    _platte("sr0", 2097152, "VMware Virtual IDE CDROM Drive")
    _platte("loop0", 1000, "", physisch=False)
    _platte("sdf", 0, "Kartenleser")
    # ZFS-Volume: virtuell, ohne `slaves` und ohne `device` – kein Laufwerk
    _platte("zd0", GIB100, "", basis=_virt, physisch=False)
    dm0 = _platte("dm-0", GIB100, "", basis=_virt, physisch=False)  # LUKS auf sdb1
    _slaves(dm0, sdb / "sdb1")
    dm1 = _platte("dm-1", GIB100, "", basis=_virt, physisch=False)  # LVM auf dm-0
    _slaves(dm1, dm0)
    md0 = _platte("md0", GIB100, "", basis=_virt, physisch=False)   # RAID1 sdc1+sdd1
    _slaves(md0, sdc / "sdc1", sdd / "sdd1")
    _nummer(8, 1, sda / "sda1")
    _nummer(253, 1, dm1)
    _nummer(9, 0, md0)

    system_load.SYS = _sys
    try:
        lw = system_load._laufwerke()
        von = system_load._laufwerke_von
        z_part = von(os.makedev(8, 1), "/dev/sda1")
        z_lvm = von(os.makedev(253, 1), "/dev/mapper/vg-var")
        z_raid = von(os.makedev(9, 0), "/dev/md0")
        # btrfs: anonyme Geraetenummer, nur der Name aus der Einhaengetabelle traegt
        z_btrfs = von(os.makedev(0, 45), "/dev/sda1")
        z_unbek = von(os.makedev(0, 46), "/dev/gibtsnicht9")
    finally:
        system_load.SYS = _echt_sys
finally:
    shutil.rmtree(_sys, ignore_errors=True)

namen = [l.get("name") for l in lw]
if not namen:
    abbruch("nachgebauter sysfs liefert gar kein Laufwerk – Messung nicht deutbar")
check("Laufwerke: sda, sdb, sdc, sdd, sde (auch die Platte OHNE Dateisystem)",
      namen == ["sda", "sdb", "sdc", "sdd", "sde"], namen)
check("CD-Laufwerk, Schleifengeraet, leerer Kartenleser und dm/md zaehlen nicht",
      not ({"sr0", "loop0", "sdf", "dm-0", "dm-1", "md0"} & set(namen)), namen)
check("virtuelles Blockgeraet ohne Unterlage (ZFS-Volume zd0) zaehlt nicht",
      "zd0" not in namen, namen)
check("Groesse in Bytes (512-Byte-Einheiten des sysfs)",
      bool(lw) and lw[0].get("groesse") == 100 * 1024 ** 3, lw[:1])
check("Modell ohne Fuellzeichen", bool(lw) and lw[0].get("modell") == "Virtual disk", lw[:1])
check("Partition -> ihr Laufwerk", z_part == ["sda"], z_part)
check("LVM auf LUKS auf Partition -> das Laufwerk darunter", z_lvm == ["sdb"], z_lvm)
check("RAID ueber zwei Platten -> beide", z_raid == ["sdc", "sdd"], z_raid)
check("btrfs (anonyme Geraetenummer) -> ueber den Geraetenamen", z_btrfs == ["sda"], z_btrfs)
check("nicht auffindbar -> leer, nicht geraten", z_unbek == [], z_unbek)

abschnitt("3d. Der echte Bericht nennt die Laufwerke")
lw_echt = pl.get("laufwerke")
check("Bericht traegt eine Laufwerksliste", isinstance(lw_echt, list) and len(lw_echt) >= 1, lw_echt)
check("jedes Laufwerk mit Name, Groesse und Raten",
      all({"name", "groesse", "lesen_rate", "schreiben_rate"} <= set(l) for l in (lw_echt or [])))
bekannt = {l.get("name") for l in (lw_echt or [])}
check("das Dateisystem von / liegt auf einem gemeldeten Laufwerk",
      any(p.get("mount") == "/" and set(p.get("laufwerke") or []) & bekannt
          for p in pl.get("partitionen") or []),
      [(p.get("mount"), p.get("laufwerke")) for p in pl.get("partitionen") or []])

# ── 4. Endpunkt am Syntaxbaum ────────────────────────────────────────────
abschnitt("4. Endpunkt: Admin + to_thread")
baum = ast.parse(MAIN.read_text(encoding="utf-8"))
ep = None
for n in ast.walk(baum):
    if isinstance(n, ast.AsyncFunctionDef):
        for d in n.decorator_list:
            if (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
                    and d.func.attr == "get" and d.args
                    and isinstance(d.args[0], ast.Constant)
                    and d.args[0].value == "/api/system/load"):
                ep = n
if ep is None:
    abbruch("Endpunkt /api/system/load nicht gefunden")


def _depends(fn):
    aus = set()
    for d in fn.args.defaults + fn.args.kw_defaults:
        if (isinstance(d, ast.Call) and isinstance(d.func, ast.Name)
                and d.func.id == "Depends" and d.args
                and isinstance(d.args[0], ast.Name)):
            aus.add(d.args[0].id)
    return aus


check("haengt an require_local_auth", "require_local_auth" in _depends(ep), _depends(ep))
to_thread = [c for c in ast.walk(ep) if isinstance(c, ast.Call)
             and isinstance(c.func, ast.Attribute) and c.func.attr == "to_thread"
             and c.args and isinstance(c.args[0], ast.Attribute)
             and c.args[0].attr == "bericht"]
direkt = [c for c in ast.walk(ep) if isinstance(c, ast.Call)
          and isinstance(c.func, ast.Attribute) and c.func.attr == "bericht"]
check("bericht laeuft ueber asyncio.to_thread", bool(to_thread))
check("bericht wird nicht direkt im Event-Loop aufgerufen", not direkt)

# ── 5. Oberflaeche ───────────────────────────────────────────────────────
abschnitt("5. Oberflaeche")
js = JS.read_text(encoding="utf-8")
portal = PORTAL.read_text(encoding="utf-8")
check("/portal bindet sysload.js ein", re.search(r'/static/js/sysload\.js\?v=\d+', portal))
# Der Klick hinter der CPU-Anzeige gilt auf JEDER Seite mit CPU-Anzeige, nicht
# nur auf /portal. Gemessen an den <script src>-Angaben, nicht am Teilstring –
# ein Kommentar, der "cpubar.js" erwaehnt, ist kein Einbinden.
SRC = re.compile(r'<script\b[^>]*\bsrc="/static/js/([a-z_]+)\.js(?:\?v=\d+)?"', re.I)
mit_cpu, ohne_load = [], []
for p in sorted((ROOT / "frontend").glob("*.html")):
    skripte = set(SRC.findall(p.read_text(encoding="utf-8")))
    if "cpubar" in skripte:
        mit_cpu.append(p.name)
        if "sysload" not in skripte:
            ohne_load.append(p.name)
if "portal.html" not in mit_cpu or len(mit_cpu) < 2:
    abbruch(f"Seiten mit CPU-Anzeige nicht erkannt ({mit_cpu})")
check(f"jede Seite mit CPU-Anzeige ({len(mit_cpu)}) bindet sysload.js ein",
      not ohne_load, ohne_load)
check("fragt /api/system/load ab", "'/api/system/load'" in js)
check("Admin-Frage ueber /api/me", "'/api/me'" in js and "is_admin" in js)

i18n = I18N.read_text(encoding="utf-8")
mitte = i18n.find("'wissen.cpu_load': 'CPU load'")
if mitte < 0:
    abbruch("EN-Block in i18n.js nicht gefunden")
de_teil, en_teil = i18n[:mitte], i18n[mitte:]
schluessel = sorted(set(re.findall(r"T\('(load\.[a-z_]+)'", js)))
if len(schluessel) < 10:
    abbruch(f"zu wenige load.*-Schluessel gefunden ({len(schluessel)})")
fehlt_de = [k for k in schluessel if f"'{k}':" not in de_teil]
fehlt_en = [k for k in schluessel if f"'{k}':" not in en_teil]
check(f"{len(schluessel)} Schluessel auf DE vorhanden", not fehlt_de, fehlt_de)
check(f"{len(schluessel)} Schluessel auf EN vorhanden", not fehlt_en, fehlt_en)

print(f"\n\033[1mErgebnis: {ok}/{ok + fail}\033[0m")
sys.exit(1 if fail else 0)
