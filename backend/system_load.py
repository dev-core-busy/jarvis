"""Systemauslastung als Momentaufnahme – fuer das Popup hinter der CPU-Anzeige.

Liefert in EINEM Abruf, was ein Administrator beim Klick auf die CPU-Anzeige
wissen will: CPU (gesamt + je Kern), Speicher, Netzwerk, Festplatte und die
Prozesse, die gerade am meisten CPU ziehen.

⚠ WARUM EIN MESSFENSTER statt eines Einzelwerts: `Process.cpu_percent()` und
alle Raten (Netz-Bytes/s, Platten-Bytes/s) sind DIFFERENZEN zwischen zwei
Zeitpunkten. Ein Einzelaufruf liefert fuer jeden Prozess 0.0 – eine Liste, in
der alles 0 % hat, sieht wie Entwarnung aus und ist eine falsche Sonde. Deshalb
wird am Anfang und am Ende des Fensters gemessen und die Differenz ausgegeben.

⚠ `bericht()` BLOCKIERT fuer die Dauer des Fensters (`time.sleep`) – der
Endpunkt ruft es per `asyncio.to_thread` auf, nie direkt im Event-Loop.

Prozent je Prozess wie bei `top`: 100 % = ein voll ausgelasteter Kern. Ein
Prozess auf vier Kernen kann also 400 % zeigen. Zusaetzlich wird der Anteil an
der GANZEN Maschine mitgeliefert (`cpu_anteil`), damit die Zahl zur CPU-Anzeige
in der Titelleiste passt.

Es entsteht keine Datei und nichts wird zwischengespeichert: der Bericht ist
eine Aussage ueber den Moment der Frage.
"""

from __future__ import annotations

import os
import socket
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import psutil

# Messfenster in Sekunden. Kuerzer macht die Prozentwerte grob (Tick-Aufloesung
# des Kernels ist 10 ms), laenger laesst den Klick traege wirken.
FENSTER_S = 0.5

# Anzahl der gemeldeten Prozesse (Vorgabe: die 20 staerksten).
ANZAHL = 20

# Kommandozeile gekuerzt: ein Java-Aufruf mit Classpath fuellt sonst den Schirm.
CMD_MAX = 300

# Pseudo-Dateisysteme gehoeren nicht in die Plattenliste.
_FS_AUS = {"tmpfs", "devtmpfs", "squashfs", "overlay", "proc", "sysfs",
           "cgroup", "cgroup2", "devpts", "mqueue", "debugfs", "tracefs",
           "securityfs", "pstore", "bpf", "autofs", "configfs", "fusectl",
           "hugetlbfs", "ramfs", "efivarfs", "binfmt_misc", "nsfs"}

# Wurzel des sysfs – im Waechter auf einen nachgebauten Baum umgelenkt.
SYS = Path("/sys")

# Blockgeraete, die keine Laufwerke sind: Schleifen-/RAM-Geraete, CD/DVD,
# Diskette, Netzwerk-Blockgeraete. dm-*/md* (LVM, LUKS, RAID) fallen ueber
# ihre `slaves` bzw. das fehlende `device` heraus, nicht ueber den Namen.
_KEIN_LAUFWERK = ("loop", "ram", "zram", "sr", "fd", "nbd")


def _prozesse_vorher() -> Dict[int, psutil.Process]:
    """Startpunkt je Prozess setzen (erster `cpu_percent`-Aufruf gibt 0.0)."""
    procs: Dict[int, psutil.Process] = {}
    for p in psutil.process_iter():
        try:
            p.cpu_percent(None)
            procs[p.pid] = p
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    return procs


def _prozess_zeile(p: psutil.Process, kerne: int) -> Dict[str, Any] | None:
    try:
        with p.oneshot():
            cpu = p.cpu_percent(None)
            try:
                user = p.username()
            except (psutil.AccessDenied, KeyError):
                user = ""
            try:
                cmd = " ".join(p.cmdline())
            except (psutil.AccessDenied, psutil.ZombieProcess):
                cmd = ""
            try:
                mem = p.memory_info().rss
            except psutil.AccessDenied:
                mem = 0
            try:
                threads = p.num_threads()
            except psutil.AccessDenied:
                threads = 0
            return {
                "pid": p.pid,
                "name": p.name(),
                "user": user,
                "cpu": round(cpu, 1),
                "cpu_anteil": round(cpu / max(1, kerne), 1),
                "rss": mem,
                "mem_prozent": round(p.memory_percent(), 1) if mem else 0.0,
                "threads": threads,
                "status": p.status(),
                "cmd": cmd[:CMD_MAX],
            }
    except (psutil.NoSuchProcess, psutil.ZombieProcess):
        # Waehrend des Fensters beendet – gehoert nicht in die Liste.
        return None
    except psutil.AccessDenied:
        return None


def _platten() -> List[Dict[str, Any]]:
    """Ein Eintrag je DATEISYSTEM, nicht je Einhaengepunkt – samt den
    Laufwerken darunter (`laufwerke`), damit die Anzeige nach Platten ordnen kann.

    Der Dienst laeuft mit systemd-Haertung (ReadWritePaths/ProtectSystem):
    /home, /home/jarvis, /media, /mnt, /opt/jarvis, /root, /var/tmp ... sind
    dort Bind-Mounts DESSELBEN Dateisystems wie /. Nach Pfad dedupliziert
    stand dieselbe Platte achtmal im Popup. Massgeblich ist deshalb `st_dev`;
    je Geraet gewinnt der kuerzeste Pfad (also / vor /home).
    """
    je_geraet: Dict[int, Dict[str, Any]] = {}
    gesehen = set()
    for part in psutil.disk_partitions(all=False):
        if part.fstype in _FS_AUS or part.mountpoint in gesehen:
            continue
        # Netzlaufwerke (cifs/nfs) auslassen: ein totes Ziel blockiert
        # `statvfs` beliebig lange – dieselbe Klasse wie `Path.is_mount()`.
        if part.fstype in ("cifs", "smb3", "nfs", "nfs4", "fuse.sshfs"):
            continue
        gesehen.add(part.mountpoint)
        try:
            geraet = os.stat(part.mountpoint).st_dev
        except (PermissionError, OSError):
            continue
        bisher = je_geraet.get(geraet)
        if bisher is not None and len(bisher["mount"]) <= len(part.mountpoint):
            continue
        try:
            u = psutil.disk_usage(part.mountpoint)
        except (PermissionError, OSError):
            continue
        je_geraet[geraet] = {"mount": part.mountpoint, "fstype": part.fstype,
                             "geraet": Path(part.device).name,
                             "laufwerke": _laufwerke_von(geraet, part.device),
                             "gesamt": u.total, "belegt": u.used, "frei": u.free,
                             "prozent": u.percent}
    return sorted(je_geraet.values(), key=lambda p: p["mount"])


def _lies(pfad: Path) -> str:
    try:
        return pfad.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _sys_knoten(st_dev: int, device: str) -> Optional[Path]:
    """Der sysfs-Knoten des Blockgeraets, auf dem ein Dateisystem liegt.

    Zuerst ueber die Geraetenummer (`/sys/dev/block/MAJ:MIN`) – das traegt auch
    dann, wenn der Dienst `/dev` nicht sieht (PrivateDevices). btrfs meldet eine
    ANONYME Geraetenummer (Major 0), dort hilft nur der Name aus der
    Einhaengetabelle; `/dev/mapper/x` ist ein Verweis auf `/dev/dm-N`.
    """
    try:
        p = SYS / "dev" / "block" / f"{os.major(st_dev)}:{os.minor(st_dev)}"
        if p.exists():
            return p.resolve()
    except (OSError, ValueError, OverflowError):
        pass
    if device.startswith("/dev/"):
        try:
            q = SYS / "class" / "block" / Path(device).resolve().name
            if q.exists():
                return q.resolve()
        except OSError:
            pass
    return None


def _wurzeln(knoten: Path, tiefe: int = 0) -> List[str]:
    """Die Laufwerke unter einem Blockgeraet, in sysfs-Reihenfolge.

    Partition -> das Laufwerk darueber (Elternordner im sysfs). LVM, LUKS und
    RAID (dm-*, md*) -> ueber `slaves` bis hinunter zu den Laufwerken; ein
    Datentraeger ueber zwei Platten nennt beide. Die Tiefe ist gedeckelt, ein
    verdrehter Baum darf die Messung nicht festhalten.
    """
    if tiefe > 8:
        return []
    if (knoten / "partition").exists():
        return [knoten.parent.name]
    unter_ordner = knoten / "slaves"
    try:
        unter = sorted(unter_ordner.iterdir()) if unter_ordner.is_dir() else []
    except OSError:
        unter = []
    if not unter:
        return [knoten.name]
    aus: List[str] = []
    for u in unter:
        for w in _wurzeln(u.resolve(), tiefe + 1):
            if w not in aus:
                aus.append(w)
    return aus


def _laufwerke_von(st_dev: int, device: str) -> List[str]:
    """Namen der Laufwerke (sda, nvme0n1 …), auf denen ein Dateisystem liegt.

    Leer heisst UNBEKANNT (kein Blockgeraet gefunden) – nie geraten.
    """
    knoten = _sys_knoten(st_dev, device)
    return _wurzeln(knoten) if knoten is not None else []


def _laufwerke() -> List[Dict[str, Any]]:
    """Alle Laufwerke des Systems, auch die ohne eingehaengtes Dateisystem.

    Eine Platte ohne Dateisystem (frisch eingebaut, nur Auslagerung) gehoert in
    die Antwort auf "wie viele Platten hat das System" – deshalb aus
    `/sys/block` und nicht aus der Einhaengetabelle.
    """
    aus: List[Dict[str, Any]] = []
    try:
        eintraege = sorted((SYS / "block").iterdir())
    except OSError:
        return aus
    for d in eintraege:
        name = d.name
        if name.startswith(_KEIN_LAUFWERK):
            continue
        try:
            if (d / "slaves").is_dir() and any((d / "slaves").iterdir()):
                continue
        except OSError:
            continue
        if not (d / "device").exists():
            continue
        try:
            sektoren = int(_lies(d / "size") or 0)
        except ValueError:
            sektoren = 0
        if sektoren <= 0:
            continue
        # `size` zaehlt im sysfs immer in 512-Byte-Einheiten, unabhaengig von
        # der Sektorgroesse des Geraets.
        aus.append({"name": name, "modell": _lies(d / "device" / "model"),
                    "groesse": sektoren * 512})
    return aus


def bericht(anzahl: int = ANZAHL, fenster: float = FENSTER_S) -> Dict[str, Any]:
    """Momentaufnahme der Systemauslastung. BLOCKIERT `fenster` Sekunden."""
    kerne = psutil.cpu_count(logical=True) or 1

    # ── Startpunkt ──────────────────────────────────────────────────────
    procs = _prozesse_vorher()
    psutil.cpu_percent(None)
    psutil.cpu_percent(None, percpu=True)
    net0 = psutil.net_io_counters()
    try:
        disk0 = psutil.disk_io_counters()
    except Exception:
        disk0 = None
    try:
        je_lw0 = psutil.disk_io_counters(perdisk=True) or {}
    except Exception:
        je_lw0 = {}
    t0 = time.monotonic()

    time.sleep(fenster)

    # ── Endpunkt ────────────────────────────────────────────────────────
    je_kern = psutil.cpu_percent(None, percpu=True)
    gesamt = psutil.cpu_percent(None)
    net1 = psutil.net_io_counters()
    try:
        disk1 = psutil.disk_io_counters()
    except Exception:
        disk1 = None
    try:
        je_lw1 = psutil.disk_io_counters(perdisk=True) or {}
    except Exception:
        je_lw1 = {}
    dt = max(1e-3, time.monotonic() - t0)

    zeilen = []
    for p in procs.values():
        z = _prozess_zeile(p, kerne)
        if z is not None:
            zeilen.append(z)
    # Gleichstand nach Speicher, dann PID: sonst springt die Reihenfolge der
    # vielen 0-%-Prozesse bei jedem Abruf.
    zeilen.sort(key=lambda z: (-z["cpu"], -z["rss"], z["pid"]))

    mem = psutil.virtual_memory()
    swap = psutil.swap_memory()
    try:
        last = list(os.getloadavg())
    except OSError:
        last = []

    netz = {
        "rx_rate": max(0.0, (net1.bytes_recv - net0.bytes_recv) / dt),
        "tx_rate": max(0.0, (net1.bytes_sent - net0.bytes_sent) / dt),
        "rx_gesamt": net1.bytes_recv,
        "tx_gesamt": net1.bytes_sent,
    }
    if disk0 is not None and disk1 is not None:
        io = {
            "lesen_rate": max(0.0, (disk1.read_bytes - disk0.read_bytes) / dt),
            "schreiben_rate": max(0.0, (disk1.write_bytes - disk0.write_bytes) / dt),
        }
    else:
        io = {"lesen_rate": None, "schreiben_rate": None}

    laufwerke = _laufwerke()
    for lw in laufwerke:
        a, b = je_lw0.get(lw["name"]), je_lw1.get(lw["name"])
        if a is not None and b is not None:
            lw["lesen_rate"] = max(0.0, (b.read_bytes - a.read_bytes) / dt)
            lw["schreiben_rate"] = max(0.0, (b.write_bytes - a.write_bytes) / dt)
        else:
            lw["lesen_rate"] = lw["schreiben_rate"] = None

    return {
        "erzeugt_am": datetime.now().astimezone().isoformat(timespec="seconds"),
        "host": socket.gethostname(),
        "fenster_s": round(dt, 2),
        "cpu": {
            "prozent": gesamt,
            "je_kern": je_kern,
            "kerne": kerne,
            "last": [round(x, 2) for x in last],
        },
        "speicher": {
            "gesamt": mem.total, "belegt": mem.total - mem.available,
            "verfuegbar": mem.available, "prozent": mem.percent,
            "swap_gesamt": swap.total, "swap_belegt": swap.used,
            "swap_prozent": swap.percent,
        },
        "netz": netz,
        "platte": {"io": io, "partitionen": _platten(), "laufwerke": laufwerke},
        "prozesse_gesamt": len(zeilen),
        "prozesse": zeilen[:max(1, int(anzahl))],
    }
