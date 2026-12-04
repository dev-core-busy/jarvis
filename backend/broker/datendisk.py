"""Verschluesselung der Datenplatte (Haertung D4) – Schalter unter KI & System.

WAS: die eigene Datenplatte (``/srv/jarvis``: Daten, Zertifikate, Home, Schluessel) wird mit
LUKS2 verschluesselt – an Ort und Stelle, ohne zweite Platte und ohne Kopie. Schuetzt, wenn
jemand die Platte, einen Export der VM oder ein Backup in die Hand bekommt. Schuetzt NICHT
gegen jemanden, der auf dem laufenden Server root ist.

ENTSPERREN, zwei Wege – es gibt keinen dritten:
  * ``tpm``         Der Schluessel liegt im TPM 2.0 (gebunden an PCR 7), der Server startet
                    wie gewohnt. Die Passphrase ist nur der Notweg.
  * ``passphrase``  Ohne TPM. Nach JEDEM Neustart bleibt die Platte zu, Jarvis steht, bis ein
                    Administrator ``jarvis-datendisk entsperren`` ausfuehrt. Der Server selbst
                    und SSH laufen. Die Oberflaeche warnt davor und verlangt ein Ja.
  Eine Schluesseldatei auf der Systemplatte gibt es bewusst nicht: beide Platten liegen im
  selben Datenspeicher, der Schluessel laege neben dem Schloss.

ABLAUF (gemessen 2026-12-03 in einer Wegwerf-VM, auch mit Stromausfall mittendrin; die Bausteine
misst tests/live_datendisk.py):
  an   Generalprobe an einer Wegwerfplatte im Arbeitsspeicher (auch das TPM) → Dienste
       anhalten, Dateisystem um 32 MB verkleinern, LUKS-Kopf schreiben, Dienste starten
       (unter einer Minute) → der Inhalt wird im laufenden Betrieb verschluesselt → TPM binden.
  aus  Der Inhalt wird im laufenden Betrieb entschluesselt → kurzer Stillstand zum Umhaengen.
  Ein Absturz mittendrin verliert nichts: LUKS2 vermerkt den Fortschritt, ``fortsetzen`` bzw.
  ``entsperren`` macht weiter. Ausnahme: wird cryptsetup ABGESCHOSSEN, waehrend die Platte
  eingehaengt ist, bleiben seine Zwischenschichten im Kernel stehen, im schlimmsten Fall mit
  angehaltenem Abschnitt, auf dem jeder Zugriff haengt. Das loest nur ein ERZWUNGENER Neustart
  (``haengt``, ``neustart_erzwingen``; ein normaler bleibt stehen, auch mit --force --force, gemessen); von Hand geloest koennte das Dateisystem in den halb geschriebenen Abschnitt
  schreiben. Deshalb geht ein SIGTERM (Herunterfahren) nur an dieses Programm, das cryptsetup
  geordnet beendet und seine Ausgabe bis zum Ende liest: riss sie ab, starb es genauso mittendrin.

⚠ BEIM AUSSCHALTEN LIEGT DER LUKS-KOPF NICHT AUF DER DATENPLATTE, sondern in ``KOPF_AUS`` auf
  der Systemplatte – ohne diese Datei waeren die Daten verloren. Bis alles entschluesselt ist,
  verbietet ein Drop-in das Einhaengen: kurz vor Schluss sieht die halb entschluesselte Platte schon wie
  ein gewoehnliches Dateisystem aus, und der Start haengte sie sonst ein.

⚠ GERAETENAMEN WECHSELN BEIM START (sda/sdb auf ECHT). Alles laeuft ueber PARTUUID; eingehaengt
  wird ueber die Kennung des Dateisystems, die beim Verschluesseln dieselbe bleibt – ``/etc/fstab``
  bleibt deshalb unveraendert.

Die Passphrase erzeugt der Broker und nennt sie einmal; gespeichert wird sie nie. Zum Vorgang
gelangt sie ueber eine Datei in ``/run`` (Arbeitsspeicher, nur root), die er beim Start loescht.

Laeuft mit dem System-Python aus der root-eigenen Broker-Kopie (Befund K1), lange Vorgaenge in
der eigenen Einheit ``jarvis-datendisk.service``. Nur Standardbibliothek.
"""

from __future__ import annotations

import getpass
import hashlib
import hmac
import json
import os
import pwd
import re
import secrets
import shutil
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from backend.broker import CODE_ROOT, PROJECT_ROOT
from backend.broker import code_schutz as cs
from backend.broker.code_schutz import Fehler
from backend.broker.grub import ZEICHEN

# Testwurzel (Waechter): Vorsatz fuer Konfigurationsdateien und Ablage
W = os.environ.get("JARVIS_DD_WURZEL", "")
PFAD = "/srv/jarvis"
NAME = "jarvis-datendisk"            # nicht "jarvis-daten": so hiesse ein LVM-Band der Gruppe "jarvis"
KARTE = f"/dev/mapper/{NAME}"
ABLAGE = Path(W + "/var/lib/jarvis-datendisk")
KOPF = ABLAGE / "kopf.img"           # Sicherung des LUKS-Kopfs
KOPF_AUS = ABLAGE / "kopf-aus.img"   # ⚠ beim Ausschalten der EINZIGE Kopf
MERK = ABLAGE / "zustand.json"
RUN = Path(W + "/run/jarvis-datendisk")
LAUF = RUN / "lauf.json"
AUFTRAG = RUN / "auftrag.json"
TPM_AUS = RUN / "tpm-unbrauchbar"    # Generalprobe gescheitert; gilt bis zum Neustart
CRYPTTAB = Path(W + "/etc/crypttab")
EINHEITEN_DIR = Path(W + "/etc/systemd/system")
BEFEHL = Path(W + "/usr/local/sbin/jarvis-datendisk")
SYS = Path(W + "/sys")
DEV = Path(W + "/dev")
MARKE = "# Haertung D4 - Datenplatte, geschrieben von backend/broker/datendisk.py"
EINHEIT = "jarvis-datendisk.service"

# Diese Dienste duerfen ohne Datenplatte nicht starten: der Broker legte sonst einen NEUEN
# Hauptschluessel an, und alle gespeicherten Kennwoerter waeren unlesbar.
PFLICHT = ("jarvis.service", "jarvis-broker.service")
# Haengen nicht an der Einhaengung, arbeiten aber mit den Daten
FESTE = ("jarvis-ueberwachung.timer", "jarvis-node-aktualisieren.timer", "whatsapp-bridge.service")

RESERVE = 32 * 1024 ** 2             # cryptsetup braucht zweimal die Kopfgroesse (16 MB)
MIN_FREI = 256 * 1024 ** 2
PROBE_MB = 96
# Die Passphrase ist zufaellig und lang; 256 MB genuegen und gehen auch auf kleinen Servern
PBKDF = ["--pbkdf", "argon2id", "--pbkdf-memory", "262144", "--iter-time", "1000"]
PAKETE = ["cryptsetup-bin", "systemd-cryptsetup"]
PAKETE_TPM = ["libtss2-esys-3.0.2-0t64", "libtss2-mu-4.0.1-0t64", "libtss2-rc0t64", "libtss2-tcti-device0t64"]

GRUPPEN, GRUPPE = 6, 4               # xxxx-xxxx-xxxx-xxxx-xxxx-xxxx, rund 137 Bit
ANGEBOT_S = 1800
_angebot = {"hash": "", "bis": 0.0}

# Schritte je Auftrag mit ihrem Anteil am Balken in Prozent
ABLAUF = {
    "an": (("pakete", 2), ("probe", 3), ("anhalten", 3), ("verschluesseln", 90), ("abschluss", 2)),
    "aus": (("pruefen", 1), ("entschluesseln", 95), ("umstellen", 4)),
}


# ── Passphrase ───────────────────────────────────────────────────────────────

def passphrase_neu() -> str:
    return "-".join("".join(secrets.choice(ZEICHEN) for _ in range(GRUPPE)) for _ in range(GRUPPEN))


def passphrase_normal(text) -> str:
    """Schreibweise vereinheitlichen (Leerzeichen, fehlende Striche). Leer = keine Passphrase."""
    roh = "".join(z for z in str(text or "") if not z.isspace() and z != "-")
    if len(roh) != GRUPPEN * GRUPPE or any(z not in ZEICHEN for z in roh):
        return ""
    return "-".join(roh[i:i + GRUPPE] for i in range(0, len(roh), GRUPPE))


def vorbereiten() -> dict:
    """Passphrase erzeugen und EINMAL nennen. Aendert nichts an der Platte."""
    pp = passphrase_neu()
    _angebot.update(hash=hashlib.sha256(pp.encode()).hexdigest(), bis=time.monotonic() + ANGEBOT_S)
    return {"ok": True, "passphrase": pp, "gueltig_s": ANGEBOT_S}


def _angebot_passt(pp: str) -> bool:
    return bool(pp and _angebot["hash"] and time.monotonic() < _angebot["bis"]
                and hmac.compare_digest(_angebot["hash"], hashlib.sha256(pp.encode()).hexdigest()))


# ── Lage ─────────────────────────────────────────────────────────────────────

def _zeilen(argv: list) -> list[str]:
    try:
        r = cs._befehl(argv, still=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return []
    return r.stdout.splitlines() if r.returncode == 0 else []


def quelle() -> str:
    """Geraet hinter ``PFAD`` – '' wenn dort nichts EIGENES eingehaengt ist."""
    z = _zeilen(["findmnt", "-nro", "SOURCE", "-M", PFAD])
    return z[-1].strip() if z else ""


def aufbau() -> dict:
    """Was haengt unter ``PFAD``? ``partition`` ist leer, wenn der Aufbau nicht passt."""
    q = quelle()
    erg = {"quelle": q, "karte": q == KARTE, "partition": "", "partuuid": "", "fstyp": "", "fsuuid": ""}
    if not q:
        return erg
    kette = [dict(zip(("pfad", "typ", "partuuid"), z.split(" "))) for z in _zeilen(["lsblk", "-snrpo", "NAME,TYPE,PARTUUID", q])]
    # Unter der Karte liegen waehrend einer Umstellung noch Zwischenschichten von cryptsetup
    # (…-overlay, …-hotzone-…), und lsblk nennt die Partition dann mehrfach.
    unten = list({z["pfad"]: z for z in kette if not (erg["karte"] and z["pfad"].startswith(KARTE))}.values())
    # Genau: [Karte →] Partition → Platte. LVM oder RAID dazwischen kennt dieses Modul nicht.
    if len(unten) == 2 and unten[0].get("typ") == "part" and unten[0].get("partuuid") and unten[1].get("typ") in ("disk", "loop"):
        erg.update(partition=unten[0]["pfad"], partuuid=unten[0]["partuuid"])
    z = _zeilen(["findmnt", "-nro", "FSTYPE,UUID", "-M", PFAD])
    if z:
        erg["fstyp"], _, erg["fsuuid"] = z[-1].partition(" ")
    return erg


def merken(**werte) -> None:
    d = {**gemerkt(), **werte}
    _ordner(ABLAGE)
    _atomar(MERK, json.dumps(d, ensure_ascii=False, indent=1) + "\n", 0o600)


def gemerkt() -> dict:
    try:
        d = json.loads(MERK.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def partition() -> str:
    """Die Partition der Datenplatte – auch solange sie gesperrt ist."""
    p = aufbau()["partition"]
    if p:
        return p
    pu = str(gemerkt().get("partuuid") or "")
    weg = Path("/dev/disk/by-partuuid") / pu
    return os.path.realpath(weg) if re.fullmatch(r"[0-9a-fA-F-]{8,40}", pu) and weg.exists() else ""


def kopfdaten(geraet: str) -> dict | None:
    """LUKS2-Metadaten eines Geraets oder einer Kopfdatei. None = kein LUKS."""
    if not geraet or not shutil.which("cryptsetup"):
        return None
    try:
        return json.loads("\n".join(_zeilen(["cryptsetup", "luksDump", "--dump-json-metadata", geraet])) or "null")
    except ValueError:
        return None


def umstellung_offen(kopf: dict | None) -> bool:
    anf = (((kopf or {}).get("config") or {}).get("requirements") or {}).get("mandatory") or []
    return any(str(a).startswith("online-reencrypt") for a in anf)


def tpm_gebunden(kopf: dict | None) -> bool:
    return any((t or {}).get("type") == "systemd-tpm2" for t in ((kopf or {}).get("tokens") or {}).values())


def richtung(part: str, kopf: dict | None) -> str:
    """Welche Umstellung ist angefangen? '' = keine."""
    if KOPF_AUS.exists():
        return "aus"
    return "an" if part and umstellung_offen(kopf) else ""


def haengt() -> bool:
    """cryptsetup wurde im Betrieb abgeschossen: seine Zwischenschichten stehen noch (Kopf des Moduls).
    Waehrend eines laufenden Vorgangs ist das der Normalfall, danach gibt es sie nicht mehr."""
    return any(z.split(":")[0].startswith((NAME + "-hotzone", NAME + "-overlay"))
               for z in _zeilen(["dmsetup", "info", "-c", "--noheadings", "-o", "name"]))


def tpm_lage() -> dict:
    """Gibt es ein TPM 2.0, das dieser Server benutzen kann? Liest nur."""
    versionen = []
    for d in sorted((SYS / "class/tpm").glob("tpm[0-9]*")):
        try:
            versionen.append((d / "tpm_version_major").read_text().strip())
        except OSError:
            versionen.append("?")
    grund = ""
    if not versionen:
        grund = "keins"
    elif "2" not in versionen or not list(DEV.glob("tpmrm[0-9]*")):
        grund = "version"
    elif TPM_AUS.exists():
        grund = "unbrauchbar"
    sicher = False
    for f in (SYS / "firmware/efi/efivars").glob("SecureBoot-*"):
        try:
            sicher = f.read_bytes()[-1:] == b"\x01"
        except OSError:
            pass
    return {"da": not grund, "grund": grund, "sicherer_start": sicher}


def einhaengungen() -> list[str]:
    """Ziele aus /etc/fstab: erst die Platte, dann was von ihr per Bind eingehaengt wird."""
    ziele = [z.split(" ") for z in _zeilen(["findmnt", "--fstab", "-nro", "TARGET,SOURCE"])]
    return [PFAD] + [t[0] for t in ziele if len(t) == 2 and t[1].startswith(PFAD + "/") and t[0] != PFAD]


def einheit(ziel: str) -> str:
    z = _zeilen(["systemd-escape", "--path", "--suffix=mount", ziel])
    if not z:
        raise Fehler(f"Kein Einheitenname für {ziel}")
    return z[0].strip()


def _zeige(eigenschaft: str, dienst: str) -> list[str]:
    return " ".join(_zeilen(["systemctl", "show", "-p", eigenschaft, "--value", dienst])).split()


def _verkleinerbar(part: str) -> bool:
    """Passt das Dateisystem auf eine um ``RESERVE`` kleinere Partition? resize2fs schaetzt das bei
    sehr kleinen Platten weit ueber dem belegten Platz – das soll hier auffallen, nicht im Stillstand."""
    z = " ".join(_zeilen(["resize2fs", "-P", part])).split()
    g = _zeilen(["blockdev", "--getsize64", part])
    b = _zeilen(["blkid", "-p", "-s", "BLOCK_SIZE", "-o", "value", part])
    try:
        return int(z[-1]) * int(b[0]) <= int(g[0]) - RESERVE
    except (IndexError, ValueError):
        return False


def vorpruefung() -> dict:
    """Ginge das Einschalten? ``gruende`` und ``hinweise`` sind Kennungen, die Texte hat die Oberflaeche."""
    a, gruende, hinweise = aufbau(), [], []
    tpm = tpm_lage()
    if not a["quelle"]:
        gruende.append("keine_platte")
    elif a["karte"]:
        gruende.append("schon_an")
    else:
        if not a["partition"] or a["fstyp"] != "ext4" or not a["fsuuid"]:
            gruende.append("aufbau")
        fstab = _zeilen(["findmnt", "--fstab", "-nro", "SOURCE", "-M", PFAD])
        # Ein Geraetename (/dev/sdb1) zeigte danach auf die verschluesselte Partition
        if not fstab or not re.match(r"(UUID|LABEL)=", fstab[-1]):
            gruende.append("fstab")
        if any(einheit(PFAD) not in _zeige("Requires", d) for d in PFLICHT):
            gruende.append("startvorbehalt")
        if shutil.disk_usage(PFAD).free < MIN_FREI or (a["partition"] and not _verkleinerbar(a["partition"])):
            gruende.append("voll")
    if len(_zeilen(["cat", "/proc/swaps"])) > 1:
        hinweise.append("auslagerung")
    if tpm["da"] and not tpm["sicherer_start"]:
        hinweise.append("sicherer_start")
    return {"moeglich": not gruende, "gruende": gruende, "hinweise": hinweise,
            "modus": "tpm" if tpm["da"] else "passphrase", "tpm": tpm}


def status() -> dict:
    a = aufbau()
    part = partition()
    kopf = kopfdaten(part) if a["karte"] or _crypttab_zeile() or KOPF_AUS.exists() else None
    offen = richtung(part, kopf)
    lauf = lauf_lesen()
    erg = {"ok": True, "platte": bool(a["quelle"]), "gesperrt": not a["quelle"] and bool(_crypttab_zeile()), "an": a["karte"] and offen != "aus", "umstellung": offen,
           "neustart": bool(offen) and not (lauf or {}).get("laeuft") and haengt(),
           "modus": "", "tpm": tpm_lage(), "groesse": 0, "lauf": lauf, "seit": None,
           "befehl": "sudo jarvis-datendisk entsperren"}
    if erg["platte"]:
        erg["groesse"] = shutil.disk_usage(PFAD).total
    if erg["an"]:
        erg["seit"] = gemerkt().get("seit")
        # Ein TPM, das es nicht mehr gibt, entsperrt nichts – dann gilt die Warnung wie ohne
        erg["modus"] = "tpm" if tpm_gebunden(kopf) and erg["tpm"]["da"] and "tpm2-device" in _crypttab_zeile() else "passphrase"
    return erg


# ── Stand des laufenden Vorgangs ─────────────────────────────────────────────

class Lauf:
    """Schreibt ``LAUF`` nach jedem Schritt – Oberflaeche und Konsole lesen ihn."""

    def __init__(self, kennung: str, art: str, wer: str = ""):
        self.d = {"kennung": kennung, "art": art, "wer": wer, "laeuft": True, "schritt": "", "start": time.time(),
                  "ende": None, "erfolg": None, "fehler": "", "prozent": 0, "rest_s": None, "still": False, "warnung": ""}
        self._schreiben()

    def _schreiben(self) -> None:
        _ordner(RUN)
        _atomar(LAUF, json.dumps(self.d, ensure_ascii=False), 0o600)

    def schritt(self, name: str, text: str, bruch: float = 0.0) -> None:
        self.d.update(schritt=name, rest_s=None)
        self.anteil(bruch)
        self.zeile(text)

    def anteil(self, bruch: float, rest_s: int | None = None) -> None:
        ablauf = ABLAUF[self.d["art"]]
        nr = next((i for i, (n, _) in enumerate(ablauf) if n == self.d["schritt"]), None)
        if nr is not None:
            ist = sum(g for _, g in ablauf[:nr]) + ablauf[nr][1] * min(max(bruch, 0.0), 1.0)
            self.d.update(prozent=max(self.d["prozent"], int(ist)), rest_s=rest_s)
        self._schreiben()

    def zeile(self, text: str) -> None:
        print(f"[Datenplatte] {text}", flush=True)

    def ende(self, erfolg: bool, fehler: str = "") -> None:
        self.d.update(laeuft=False, erfolg=erfolg, fehler=fehler[:600], ende=time.time(), schritt="", still=False)
        if erfolg:
            self.d["prozent"] = 100
        self._schreiben()


def lauf_lesen() -> dict | None:
    try:
        d = json.loads(LAUF.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if d.get("laeuft") and (_zeilen(["systemctl", "show", "-p", "ActiveState", "--value", EINHEIT]) or [""])[0].strip() \
            not in ("active", "activating", "deactivating"):
        d.update(laeuft=False, erfolg=False, fehler=d.get("fehler") or "Der Vorgang wurde unterbrochen")
    d["dauer_s"] = max(0, int((d.get("ende") or time.time()) - d["start"])) if d.get("start") else 0
    return d


# ── Dateien ──────────────────────────────────────────────────────────────────

def _ordner(p: Path) -> None:
    p.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(p, 0o700)


def _atomar(p: Path, text: str, modus: int) -> None:
    """Schreiben, auf die Platte zwingen, umbenennen – ein Stromausfall laesst alt oder neu."""
    tmp = p.with_name(f".{p.name}.neu")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, modus)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        os.fchmod(f.fileno(), modus)
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)
    _ordner_sichern(p.parent)


def _ordner_sichern(p: Path) -> None:
    fd = os.open(p, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _crypttab_zeile() -> str:
    try:
        return next((z for z in CRYPTTAB.read_text(encoding="utf-8").splitlines() if z.split()[:1] == [NAME]), "")
    except OSError:
        return ""


def crypttab_setzen(partuuid: str = "", tpm: bool = False) -> None:
    """Unsere Zeile schreiben (``partuuid`` leer = entfernen); fremde Zeilen bleiben.

    ``noauto`` ohne TPM: der Start fragt dann nicht an einer Konsole, die niemand sieht.
    ``headless`` mit TPM: gibt das TPM den Schluessel nicht her, startet der Server trotzdem –
    entsperrt wird dann wie ohne TPM."""
    try:
        alt = CRYPTTAB.read_text(encoding="utf-8").splitlines()
    except OSError:
        alt = []
    neu = [z for z in alt if z != MARKE and z.split()[:1] != [NAME]]
    if partuuid:
        opt = "luks,tpm2-device=auto,headless=true,nofail,x-systemd.device-timeout=30s" if tpm else "luks,noauto"
        neu += [MARKE, f"{NAME} PARTUUID={partuuid} none {opt}"]
    if neu:
        _atomar(CRYPTTAB, "\n".join(neu) + "\n", 0o644)
    elif CRYPTTAB.exists():
        CRYPTTAB.unlink()


def _riegel() -> Path:
    return EINHEITEN_DIR / f"{einheit(PFAD)}.d" / "90-datendisk-entschluesseln.conf"


def riegel_setzen(an: bool) -> None:
    """Waehrend des Entschluesselns darf niemand die Platte einhaengen (Kopf des Moduls)."""
    r = _riegel()
    if an:
        r.parent.mkdir(exist_ok=True)
        r.parent.chmod(0o755)   # die Einheit laeuft mit UMask 0077
        _atomar(r, f"{MARKE}\n# Halb entschluesselt sieht die Platte kurz vor Schluss schon wie ein Dateisystem aus.\n"
                   f"[Unit]\nAssertPathExists=!{KOPF_AUS}\n", 0o644)
    elif r.exists():
        r.unlink()
        if not any(r.parent.iterdir()):
            r.parent.rmdir()


def befehl_anlegen() -> None:
    _atomar(BEFEHL, f"#!/bin/sh\n{MARKE}\n# Datenplatte nach einem Neustart entsperren: jarvis-datendisk entsperren\n"
                    f"cd {CODE_ROOT} || exit 1\nJARVIS_PROJECT_ROOT={PROJECT_ROOT} exec /usr/bin/python3 -m backend.broker.datendisk \"$@\"\n", 0o755)


@contextmanager
def vermerkt(grund: str, wer: str):
    """Eingriffe ins System fuer die naechtliche Integritaetspruefung begruenden."""
    from backend import hand_aenderung as ha
    pfade = [str(p)[len(W):] for p in (CRYPTTAB, EINHEITEN_DIR, BEFEHL)]
    vorher = ha.aufnehmen(pfade)
    try:
        yield
    finally:
        try:
            ha.vermerken(vorher, ha.aufnehmen(pfade), grund, wer or "root")
        except (OSError, ValueError) as e:
            print(f"[Datenplatte] Nicht vermerkt: {e}", flush=True)


# ── cryptsetup ───────────────────────────────────────────────────────────────

def _cs(*argv, pp: str | None = None, timeout: int = 180, still: bool = False) -> subprocess.CompletedProcess:
    """cryptsetup; die Passphrase geht ueber stdin, nie als Argument."""
    k = ["--key-file", "-"] if pp is not None else []
    return cs._befehl(["cryptsetup", "-q", *argv, *k], timeout=timeout, still=still,
                      eingabe=pp.encode() if pp is not None else None)


def passphrase_stimmt(geraet: str, pp: str, kopf: Path | None = None) -> bool:
    h = ["--header", kopf] if kopf else []
    return _cs("open", "--test-passphrase", *h, geraet, pp=pp, still=True).returncode == 0


_kind: dict = {"p": None, "halt": False}


def _halt(*_) -> None:
    """SIGTERM: cryptsetup schliesst seinen Abschnitt ab. In den kurzen Schritten davor und danach
    (Dienste angehalten!) wird nicht abgebrochen, sondern zu Ende gearbeitet."""
    _kind["halt"] = True
    if _kind["p"]:
        _kind["p"].terminate()


def _umschluesseln(argv: list, pp: str, melde) -> None:
    """``cryptsetup reencrypt`` bis zum Ende; ``melde(bruch, rest_s)`` etwa alle zwei Sekunden."""
    if _kind["halt"]:
        raise Fehler("Angehalten, der Server fährt herunter")
    p = subprocess.Popen(["cryptsetup", "reencrypt", "-q", *map(str, argv), "--key-file", "-",
                          "--progress-json", "--progress-frequency", "2"],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    _kind["p"] = p
    p.stdin.write(pp.encode())
    p.stdin.close()
    letzte = ""
    for roh in p.stdout:
        z = roh.decode("utf-8", "replace").strip()
        try:
            d = json.loads(z)
            melde(int(d["device_bytes"]) / max(1, int(d["device_size"])), int(d["eta_ms"]) // 1000)
        except (ValueError, KeyError, TypeError):
            # Warnungen (Speicher fuer die Schluesselableitung) sind nie der Grund
            letzte = z if z and not re.match(r"(Warnung|Warning|WARNING|WARNUNG)", z) else letzte
    rc, _kind["p"] = p.wait(), None
    if _kind["halt"]:
        raise Fehler("Angehalten. Nach einem Neustart und dem Entsperren geht es weiter.")
    if rc != 0:
        raise Fehler(f"cryptsetup: {letzte[:300] or 'Abbruch'}")


def kopf_schreiben(geraet: str, name: str, pp: str) -> None:
    """Macht aus einem (schon verkleinerten) Geraet ein LUKS2-Geraet und oeffnet es. Verschluesselt
    ist danach noch nichts – das tut ``inhalt_verschluesseln``."""
    _cs("reencrypt", "--encrypt", "--init-only", "--type", "luks2", "--reduce-device-size", f"{RESERVE // 1024 ** 2}M",
        "--cipher", "aes-xts-plain64", "--key-size", "512", *PBKDF, geraet, name, pp=pp)


def _aktiv(name: str) -> list:
    """Name der offenen Karte – allein findet cryptsetup sie nach einer Unterbrechung nicht wieder
    ("Geraet wird gerade benutzt")."""
    return ["--active-name", name] if _offen(name) else []


def inhalt_verschluesseln(geraet: str, name: str, pp: str, melde) -> None:
    _umschluesseln(["--resume-only", *_aktiv(name), geraet], pp, melde)


def inhalt_entschluesseln(geraet: str, name: str, kopf: Path, pp: str, melde) -> None:
    """``kopf`` gibt es noch nicht: cryptsetup legt ihn an. Gibt es ihn, geht es dort weiter."""
    weiter = ["--resume-only"] if kopf.exists() else []
    _umschluesseln(["--decrypt", *weiter, "--header", kopf, *_aktiv(name), geraet], pp, melde)


def tpm_binden(geraet: str, pp: str) -> None:
    """Zweiter Schluesselplatz im TPM. PCR 7 = Zustand des sicheren Starts: er aendert sich nicht
    bei Kernel-Updates, wohl aber, wenn jemand den sicheren Start abschaltet."""
    _ordner(RUN)
    f = RUN / f"schluessel-{secrets.token_hex(6)}"
    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as h:
            h.write(pp)
        cs._befehl(["systemd-cryptenroll", f"--unlock-key-file={f}", "--wipe-slot=tpm2", "--tpm2-device=auto",
                    "--tpm2-pcrs=7", geraet], timeout=180)
    finally:
        f.unlink()
    if _cs("open", "--test-passphrase", "--token-only", geraet, still=True).returncode != 0:
        raise Fehler("Das TPM gibt den Schlüssel nicht wieder heraus")


def _offen(name: str = NAME) -> bool:
    return (DEV / "mapper" / name).exists()


def karte_schliessen(name: str = NAME) -> None:
    """Nach dem Entschluesseln kennt cryptsetup die Karte nicht mehr, dann hilft nur dmsetup."""
    for argv in (["cryptsetup", "close", name], ["dmsetup", "remove", "--retry", name]):
        if not _offen(name):
            break
        cs._befehl(argv, still=True, timeout=60)
        cs._befehl(["udevadm", "settle", "--timeout=10"], still=True)
    if _offen(name):
        raise Fehler("Die entsperrte Platte lässt sich nicht schließen")


# ── Pakete und Generalprobe ──────────────────────────────────────────────────

def pakete(tpm: bool) -> None:
    fehlt = [p for p in PAKETE + (PAKETE_TPM if tpm else [])
             if "install ok installed" not in " ".join(_zeilen(["dpkg-query", "-W", "-f=${Status}", p]))]
    if not fehlt:
        return
    umg = dict(os.environ, DEBIAN_FRONTEND="noninteractive", NEEDRESTART_MODE="l", LC_ALL="C.UTF-8")
    apt = ["apt-get", "-o", "DPkg::Lock::Timeout=300", "install", "-y", "--no-install-recommends"]
    cs._befehl(["apt-get", "update", "-qq"], umg=umg, timeout=300, still=True)
    r = cs._befehl([*apt, "-s", *fehlt], umg=umg, timeout=120)
    weg = [z.split()[1] for z in r.stdout.splitlines() if z.startswith("Remv ")]
    if weg:
        raise Fehler("Die nötigen Pakete würden andere entfernen: " + ", ".join(weg[:10]))
    cs._befehl([*apt, *fehlt], umg=umg, timeout=900)


def generalprobe(tpm: bool) -> None:
    """Dieselben Aufrufe an einer Wegwerfplatte im Arbeitsspeicher: verschluesseln, TPM, zurueck.

    Scheitert hier etwas (fehlendes Kernelmodul, TPM ohne Funktion), ist die echte Platte noch
    unberuehrt. Scheitert nur das TPM, steht es danach als unbrauchbar da."""
    _ordner(RUN)
    bild, kopf, name = RUN / "probe.img", RUN / "probe-kopf.img", NAME + "-probe"
    pp, schleife = passphrase_neu(), ""
    nutz = PROBE_MB * 1024 ** 2 - RESERVE

    def abdruck(geraet: str) -> str:
        h, rest = hashlib.sha256(), nutz
        with open(geraet, "rb") as f:
            while rest > 0:
                b = f.read(min(1024 ** 2, rest))
                if not b:
                    break
                h.update(b)
                rest -= len(b)
        return h.hexdigest()

    def aufraeumen() -> None:
        if _offen(name):
            karte_schliessen(name)
        if schleife:
            cs._befehl(["losetup", "-d", schleife], still=True)
        for f in (bild, kopf):
            f.unlink(missing_ok=True)

    try:
        with open(bild, "wb") as f:
            os.fchmod(f.fileno(), 0o600)
            for _ in range(nutz // 1024 ** 2):
                f.write(os.urandom(1024 ** 2))
            f.truncate(PROBE_MB * 1024 ** 2)
        soll = abdruck(str(bild))
        schleife = cs._befehl(["losetup", "-f", "--show", bild]).stdout.strip()
        kopf_schreiben(schleife, name, pp)
        inhalt_verschluesseln(schleife, name, pp, lambda *_: None)
        if abdruck(f"/dev/mapper/{name}") != soll:
            raise Fehler("Die Generalprobe las andere Daten, als sie schrieb")
        if tpm:
            try:
                tpm_binden(schleife, pp)
                karte_schliessen(name)
                _cs("open", "--token-only", schleife, name)
                if abdruck(f"/dev/mapper/{name}") != soll:
                    raise Fehler("falsche Daten")
            except Fehler as e:
                _atomar(TPM_AUS, f"{e}\n", 0o600)
                raise Fehler(f"Das TPM ist da, funktioniert aber nicht ({e}). Ein neuer Versuch geht ohne TPM, "
                             "dann mit Passphrase nach jedem Neustart.") from e
        inhalt_entschluesseln(schleife, name, kopf, pp, lambda *_: None)
        karte_schliessen(name)
        if abdruck(schleife) != soll:
            raise Fehler("Die Generalprobe bekam die Daten nicht unverändert zurück")
    finally:
        aufraeumen()


# ── Stillstand ───────────────────────────────────────────────────────────────

def aktive_dienste(ziele: list[str]) -> list[str]:
    """Was haengt an den Einhaengungen und laeuft gerade?"""
    kandidaten = [d for z in ziele for d in _zeige("RequiredBy", einheit(z)) if d.endswith((".service", ".timer"))]
    return [d for d in dict.fromkeys([*kandidaten, *FESTE])
            if (_zeilen(["systemctl", "show", "-p", "ActiveState", "--value", d]) or [""])[0].strip() in ("active", "activating")]


def _dienstprozesse_beenden() -> None:
    """Desktop-Sitzung und Reste des Dienstkontos und der Sandbox-Konten halten sonst Dateien offen."""
    konto = cs.dienstkonto()
    cs._befehl(["loginctl", "terminate-user", konto.pw_name], still=True, timeout=60)
    uids = [konto.pw_uid] + [p.pw_uid for p in pwd.getpwall() if p.pw_name.startswith("jarvis_sandbox")]
    liste = ",".join(map(str, uids))
    for _ in range(20):
        if cs._befehl(["pgrep", "-U", liste], still=True).returncode != 0:
            return
        time.sleep(0.5)
    cs._befehl(["pkill", "-KILL", "-U", liste], still=True)
    time.sleep(1)


def _frei(geraet: str) -> bool:
    """Niemand haelt das Geraet mehr – auch kein Dienst in seinem eigenen Namensraum."""
    for _ in range(30):
        try:
            os.close(os.open(geraet, os.O_RDWR | os.O_EXCL))
            return True
        except OSError:
            time.sleep(0.5)
    return False


def einhaengen(soll: str) -> None:
    """Einhaengen und die QUELLE pruefen: "ist ein Einhaengepunkt" genuegt nicht (Vorfall 2026-12-03,
    Dienst lief 90 Sekunden auf leerem data/)."""
    cs._befehl(["udevadm", "settle", "--timeout=30"], still=True, timeout=40)
    for ziel in einhaengungen():
        cs._befehl(["systemctl", "start", einheit(ziel)], timeout=120)
        ist = (_zeilen(["findmnt", "-nro", "SOURCE", "-M", ziel]) or [""])[-1].strip()
        if ist.split("[")[0] != soll:
            raise Fehler(f"{ziel} kommt von {ist or 'nirgends'} statt von {soll}")


def hochfahren(soll: str, dienste: list[str]) -> None:
    einhaengen(soll)
    if shutil.which("augenrules"):
        # Audit-Regeln auf Pfade der Datenplatte gehen beim Aushaengen verloren
        cs._befehl(["augenrules", "--load"], still=True, timeout=60)
    cs._befehl(["systemctl", "reset-failed", *dienste], still=True)
    haupt = [d for d in dienste if d not in FESTE]
    if haupt:
        cs._befehl(["systemctl", "start", *haupt], timeout=300)
    for d in dienste:
        if d in FESTE:
            # Den Node-Timer legt der Broker bei seinem Start selbst neu an: hier darf er fehlen
            cs._befehl(["systemctl", "start", d], still=True, timeout=120)


@contextmanager
def stillstand(lauf: Lauf):
    """Dienste und Einhaengungen anhalten. ``hochfahren`` ruft der Aufrufer – er weiss, von welchem
    Geraet danach eingehaengt wird. Mit der Sperre des Code-Schutzes: kein Update dazwischen."""
    ziele = einhaengungen()
    laufend = dienste = aktive_dienste(ziele)
    if not quelle():
        # Nach einem Neustart mit gesperrter Platte laeuft fast nichts: es zaehlt, was VORHER lief
        dienste = list(dict.fromkeys([*(gemerkt().get("dienste") or PFLICHT), *laufend]))
    merken(dienste=dienste)
    with cs.sperre():
        lauf.d["still"] = True
        lauf._schreiben()
        if laufend:
            cs._befehl(["systemctl", "stop", *laufend], timeout=400)
        _dienstprozesse_beenden()
        for z in reversed(ziele):
            cs._befehl(["systemctl", "stop", einheit(z)], still=True, timeout=120)
        yield dienste
    lauf.d["still"] = False
    lauf._schreiben()


def _ausgehaengt(geraet: str) -> None:
    if quelle() or not _frei(geraet):
        raise Fehler("Die Datenplatte wird noch benutzt und ließ sich nicht aushängen")


# ── Ein und Aus ──────────────────────────────────────────────────────────────

def einschalten(lauf: Lauf, pp: str, modus: str) -> None:
    v = vorpruefung()
    if not v["moeglich"]:
        raise Fehler("Nicht möglich: " + ", ".join(v["gruende"]))
    if modus != v["modus"]:
        # Zugestimmt wurde einer bestimmten Folge (Entsperren von selbst oder von Hand)
        raise Fehler("Beim TPM hat sich etwas geändert. Bitte neu beginnen.")
    tpm = modus == "tpm"
    lauf.schritt("pakete", "Programme für die Verschlüsselung werden eingespielt …")
    pakete(tpm)
    lauf.schritt("probe", "Generalprobe an einer Wegwerfplatte …")
    generalprobe(tpm)

    a = aufbau()
    part = a["partition"]
    merken(partuuid=a["partuuid"], fsuuid=a["fsuuid"], modus=modus, seit=time.time(), wer=lauf.d["wer"])
    lauf.schritt("anhalten", "Die Dienste werden angehalten, die Platte wird umgestellt …")
    with vermerkt("Festplattenverschluesselung eingeschaltet", lauf.d["wer"]), stillstand(lauf) as dienste:
        try:
            _ausgehaengt(part)
            r = cs._befehl(["e2fsck", "-f", "-p", part], still=True, timeout=3600)
            if r.returncode > 1:
                raise Fehler(f"Das Dateisystem hat Fehler, die eine Durchsicht brauchen (e2fsck {r.returncode})")
            groesse = int(cs._befehl(["blockdev", "--getsize64", part]).stdout)
            cs._befehl(["resize2fs", part, f"{(groesse - RESERVE) // 4096 * 4}K"], timeout=3600)
            # Zuerst die Wege zum Entsperren, dann der Kopf: ein Absturz dazwischen schadet so nicht
            befehl_anlegen()
            crypttab_setzen(a["partuuid"])
            cs._befehl(["systemctl", "daemon-reload"])
            kopf_schreiben(part, NAME, pp)
        except Exception as e:
            lauf.zeile(f"Gescheitert: {e}")
            if kopfdaten(part) is None:
                lauf.zeile("Zurück: die Platte bleibt unverschlüsselt")
                _zuruecknehmen(part, dienste, e)
            raise
        try:
            hochfahren(KARTE, dienste)
        except Exception as e:
            raise Fehler(f"{e}. Die Daten sind da. Auf dem Server ausführen: {BEFEHL.name} entsperren") from e
    weiter_verschluesseln(lauf, pp, tpm)


def _zuruecknehmen(part: str, dienste: list[str], grund: Exception) -> None:
    """Vor dem LUKS-Kopf ist alles umkehrbar. Ein Folgefehler darf den Grund nicht verdecken."""
    try:
        if not quelle():
            cs._befehl(["resize2fs", part], still=True, timeout=3600)
        crypttab_setzen()
        BEFEHL.unlink(missing_ok=True)
        cs._befehl(["systemctl", "daemon-reload"], still=True)
        hochfahren(part, dienste)
        MERK.unlink(missing_ok=True)
    except Exception as e:  # noqa: BLE001
        raise Fehler(f"{grund} – und beim Zurücknehmen: {e}") from grund


def weiter_verschluesseln(lauf: Lauf, pp: str, tpm: bool) -> None:
    part = partition()
    if umstellung_offen(kopfdaten(part)):
        lauf.schritt("verschluesseln", "Der Inhalt wird verschlüsselt, der Dienst läuft weiter …")
        inhalt_verschluesseln(part, NAME, pp, lauf.anteil)
    lauf.schritt("abschluss", "Abschluss …")
    if tpm:
        try:
            tpm_automatik(part, pp)
        except Fehler as e:
            # Verschluesselt ist die Platte; es bleibt bei der Passphrase, und das wird gesagt
            lauf.d["warnung"] = "tpm"
            lauf.zeile(f"Das TPM ließ sich nicht binden: {e}")
    kopf_sichern(part)


def tpm_automatik(part: str, pp: str) -> None:
    tpm_binden(part, pp)
    with vermerkt("Datenplatte an das TPM gebunden", "root"):
        crypttab_setzen(str(gemerkt().get("partuuid") or aufbau()["partuuid"]), tpm=True)
    cs._befehl(["systemctl", "daemon-reload"], still=True)
    merken(modus="tpm")


def kopf_sichern(part: str) -> None:
    """Ein beschaedigter LUKS-Kopf macht die Platte unlesbar. Die Kopie liegt auf der Systemplatte
    und nuetzt ohne Passphrase niemandem."""
    neu = KOPF.with_name("kopf.neu")
    neu.unlink(missing_ok=True)
    _cs("luksHeaderBackup", part, "--header-backup-file", neu)
    os.replace(neu, KOPF)
    _ordner_sichern(ABLAGE)


def ausschalten(lauf: Lauf, pp: str) -> None:
    part = partition()
    if not part:
        raise Fehler("Die Datenplatte ist nicht zu finden")
    lauf.schritt("pruefen", "Wird geprüft …")
    if KOPF_AUS.exists() and not umstellung_offen(kopfdaten(str(KOPF_AUS))) and kopfdaten(part) is not None:
        KOPF_AUS.unlink()   # Abbruch, bevor cryptsetup etwas verschoben hat: von vorn
    fertig = KOPF_AUS.exists() and not umstellung_offen(kopfdaten(str(KOPF_AUS)))
    if not fertig:
        if not passphrase_stimmt(part, pp, KOPF_AUS if KOPF_AUS.exists() else None):
            raise Fehler("Die Passphrase stimmt nicht")
        if not KOPF_AUS.exists() and umstellung_offen(kopfdaten(part)):
            raise Fehler("Die Verschlüsselung ist noch nicht fertig. Erst fortsetzen, dann ausschalten.")
        _ordner(ABLAGE)
        with vermerkt("Festplattenverschluesselung wird ausgeschaltet", lauf.d["wer"]):
            riegel_setzen(True)
            crypttab_setzen(str(gemerkt().get("partuuid") or aufbau()["partuuid"]))
        cs._befehl(["systemctl", "daemon-reload"])
        lauf.schritt("entschluesseln", "Der Inhalt wird entschlüsselt, der Dienst läuft weiter …")
        inhalt_entschluesseln(part, NAME, KOPF_AUS, pp, lauf.anteil)

    # Der Kopf faellt erst, wenn auf der Partition nachweislich wieder das Dateisystem liegt
    typ = " ".join(_zeilen(["blkid", "-p", "-s", "TYPE", "-o", "value", part])).strip()
    if typ != "ext4":
        raise Fehler(f"Auf der Platte liegt kein Dateisystem ({typ or 'nichts erkannt'}). {KOPF_AUS} nicht löschen.")
    lauf.schritt("umstellen", "Die Dienste werden kurz angehalten …")
    with vermerkt("Festplattenverschluesselung ausgeschaltet", lauf.d["wer"]):
        # Ab hier startet der Server auch nach einem Absturz wieder wie ohne Verschluesselung
        crypttab_setzen()
        riegel_setzen(False)
        BEFEHL.unlink(missing_ok=True)
        cs._befehl(["systemctl", "daemon-reload"])
        with stillstand(lauf) as dienste:
            try:
                if quelle():
                    raise Fehler("Die Datenplatte wird noch benutzt und ließ sich nicht aushängen")
                karte_schliessen()
                _ausgehaengt(part)
                cs._befehl(["udevadm", "trigger", "--settle", part], still=True, timeout=60)
            except Exception:
                hochfahren(KARTE if _offen() else part, dienste)
                raise
            hochfahren(part, dienste)
    KOPF_AUS.unlink(missing_ok=True)
    KOPF.unlink(missing_ok=True)
    cs._befehl(["resize2fs", part], still=True, timeout=600)   # die 32 MB zurueck, im laufenden Betrieb
    MERK.unlink(missing_ok=True)


def fortsetzen(lauf: Lauf, pp: str) -> None:
    if lauf.d["art"] == "aus":
        return ausschalten(lauf, pp)
    part = partition()
    if not passphrase_stimmt(part, pp):
        raise Fehler("Die Passphrase stimmt nicht")
    weiter_verschluesseln(lauf, pp, gemerkt().get("modus") == "tpm" and tpm_lage()["da"])


# ── Vom Broker und von der Konsole gerufen ───────────────────────────────────

def starten(aktion: str, passphrase, modus: str = "", wer: str = "") -> dict:
    """Vorgang in eigener Einheit starten: er haelt den Broker an, der ihn gestartet hat."""
    pp = passphrase_normal(passphrase)
    art = aktion
    if aktion == "an":
        if modus not in ("tpm", "passphrase"):
            return {"ok": False, "meldung": "Unbekannter Weg zum Entsperren"}
        if not _angebot_passt(pp):
            return {"ok": False, "kennwort": True, "meldung": "Die Passphrase ist nicht die angezeigte"}
    elif aktion in ("aus", "fortsetzen"):
        part = partition()
        kopf = kopfdaten(part)
        offen = richtung(part, kopf)
        art = offen if aktion == "fortsetzen" else "aus"
        if haengt() and not (lauf_lesen() or {}).get("laeuft"):
            return {"ok": False, "meldung": "Der Vorgang wurde hart beendet. Auf dem Server ausführen: sudo jarvis-datendisk neustart, danach: sudo jarvis-datendisk entsperren"}
        if not art or (aktion == "aus" and kopf is None and not offen):
            return {"ok": False, "meldung": "Es gibt nichts fortzusetzen" if aktion == "fortsetzen" else "Die Datenplatte ist nicht verschlüsselt"}
        # Schon entschluesselt, nur das Umhaengen fehlt: dann gibt es keinen Schluessel mehr, der passen koennte
        fertig = offen == "aus" and kopf is None and not umstellung_offen(kopfdaten(str(KOPF_AUS)))
        if not fertig and not (pp and passphrase_stimmt(part, pp, KOPF_AUS if umstellung_offen(kopfdaten(str(KOPF_AUS))) else None)):
            return {"ok": False, "kennwort": True, "meldung": "Die Passphrase stimmt nicht"}
    else:
        return {"ok": False, "meldung": "Unbekannte Aktion"}
    if (lauf_lesen() or {}).get("laeuft"):
        return {"ok": False, "meldung": "Es läuft schon ein Vorgang an der Datenplatte"}
    kennung = secrets.token_hex(8)
    _ordner(RUN)
    _atomar(AUFTRAG, json.dumps({"kennung": kennung, "aktion": aktion, "art": art, "modus": modus, "wer": wer[:64], "pp": pp}), 0o600)
    r = cs._befehl(["systemd-run", "--quiet", "--collect", f"--unit={EINHEIT}", "--description=Jarvis: Datenplatte",
                    "-p", f"WorkingDirectory={CODE_ROOT}", "-p", "UMask=0077", "-p", "TimeoutStopSec=120", "-p", "KillMode=mixed", "-p", "OOMScoreAdjust=-900",
                    f"--setenv=JARVIS_PROJECT_ROOT={PROJECT_ROOT}", "--",
                    sys.executable, "-m", "backend.broker.datendisk", "--auftrag"], still=True)
    if r.returncode != 0:
        AUFTRAG.unlink(missing_ok=True)
        return {"ok": False, "meldung": "Start fehlgeschlagen: " + r.stderr.strip()[-200:]}
    _angebot.update(hash="", bis=0.0)
    return {"ok": True, "kennung": kennung, "art": art, "meldung": "gestartet"}


def auftrag_ausfuehren() -> int:
    d = json.loads(AUFTRAG.read_text(encoding="utf-8"))
    AUFTRAG.unlink()
    lauf = Lauf(d["kennung"], d["art"], d["wer"])
    signal.signal(signal.SIGTERM, _halt)
    try:
        if d["aktion"] == "an":
            einschalten(lauf, d["pp"], d["modus"])
        else:
            fortsetzen(lauf, d["pp"])
    except Exception as e:  # noqa: BLE001 – der Grund gehoert in die Oberflaeche
        lauf.ende(False, str(e) if isinstance(e, Fehler) else f"{type(e).__name__}: {e}")
        print(f"[Datenplatte] FEHLER: {lauf.d['fehler']}", flush=True)
        return 1
    lauf.ende(True)
    lauf.zeile("Fertig")
    return 0


def _fragen(part: str, kopf: Path | None) -> str:
    for _ in range(3):
        pp = passphrase_normal(getpass.getpass("Passphrase der Datenplatte (aus dem Tresor): "))
        if pp and passphrase_stimmt(part, pp, kopf):
            return pp
        print("Die Passphrase stimmt nicht.", file=sys.stderr)
    raise Fehler("Dreimal falsch, abgebrochen")


def _verfolgen(kennung: str) -> int:
    alt = None
    while True:
        l = lauf_lesen() or {}
        if l.get("kennung") == kennung:
            if l.get("prozent") != alt:
                alt = l.get("prozent")
                print(f"\r{alt:3d} %", end="", flush=True)
            if not l.get("laeuft"):
                print("\nFertig." if l.get("erfolg") else f"\nGescheitert: {l.get('fehler')}")
                return 0 if l.get("erfolg") else 1
        time.sleep(1)


def entsperren() -> int:
    """Nach einem Neustart: Platte oeffnen, einhaengen, Dienste starten, Angefangenes fortsetzen."""
    if quelle():
        print("Die Datenplatte ist schon entsperrt.")
        return 0
    part = partition()
    if not part:
        raise Fehler("Die Datenplatte ist nicht zu finden – ist sie angeschlossen?")
    if KOPF_AUS.exists():
        print("Das Ausschalten der Verschlüsselung wurde unterbrochen und wird jetzt beendet. Danach starten die Dienste.")
        offen = umstellung_offen(kopfdaten(str(KOPF_AUS)))
        # Ist schon alles entschluesselt, fehlt nur das Umhaengen: dafuer braucht es keine Passphrase
        pp = _fragen(part, KOPF_AUS if offen else None) if offen or kopfdaten(part) is not None else ""
        r = starten("aus", pp, wer="konsole")
        if not r["ok"]:
            raise Fehler(r["meldung"])
        return _verfolgen(r["kennung"])
    kopf = kopfdaten(part)
    if kopf is None:
        raise Fehler("Die Datenplatte ist nicht verschlüsselt oder ihr Kopf ist beschädigt "
                     f"(Sicherung: {KOPF}, einspielen mit cryptsetup luksHeaderRestore)")
    pp = _fragen(part, None)
    if not _offen():
        _cs("open", part, NAME, pp=pp)
    hochfahren(KARTE, list(gemerkt().get("dienste") or PFLICHT))
    print("Entsperrt, die Dienste starten.")
    if umstellung_offen(kopf):
        r = starten("fortsetzen", pp, wer="konsole")
        print("Die unterbrochene Verschlüsselung läuft im Hintergrund weiter." if r["ok"] else r["meldung"])
    elif "tpm2-device" in _crypttab_zeile():
        print("Das TPM hat den Schlüssel nicht herausgegeben. Neu binden: jarvis-datendisk tpm-binden")
    return 0


def neustart_erzwingen() -> int:
    """Der einzige Ausweg aus ``haengt``: jeder Weg ueber systemd gleicht vorher alle Platten ab und
    bliebe am angehaltenen Abschnitt stehen. Die Systemplatte wird gesichert (dort liegt der Kopf),
    die Datenplatte verhaelt sich wie nach einem Stromausfall."""
    if not haengt() or (lauf_lesen() or {}).get("laeuft"):
        raise Fehler("Nicht nötig: die Platte steht nicht still. Der Server lässt sich normal neu starten.")
    print("Der Server startet sofort neu. Danach: sudo jarvis-datendisk entsperren", flush=True)
    for ort in ("/", ABLAGE, "/var/log"):
        cs._befehl(["sync", "-f", ort], still=True, timeout=60)
    Path(W + "/proc/sysrq-trigger").write_text("b")
    return 0


def main(argv: list[str]) -> int:
    was = argv[0] if len(argv) == 1 else ""
    if was not in ("--auftrag", "entsperren", "tpm-binden", "status", "neustart"):
        print("jarvis-datendisk entsperren | status | tpm-binden | neustart\n\n"
              "  entsperren  nach einem Neustart die Passphrase eingeben, danach starten die Dienste\n"
              "  status      Zustand der Datenplatte\n"
              "  tpm-binden  das TPM (neu) mit der Platte verbinden, etwa nach einem Wechsel der Firmware\n"
              "  neustart    nur wenn die Platte nach einem harten Abbruch stillsteht: sofort neu starten", file=sys.stderr)
        return 2
    if os.geteuid() != 0:
        print("Nur als root (sudo).", file=sys.stderr)
        return 2
    try:
        if was == "--auftrag":
            return auftrag_ausfuehren()
        if was == "entsperren":
            return entsperren()
        if was == "neustart":
            return neustart_erzwingen()
        if was == "tpm-binden":
            if not tpm_lage()["da"]:
                raise Fehler("Kein benutzbares TPM 2.0 vorhanden")
            part = partition()
            if kopfdaten(part) is None or umstellung_offen(kopfdaten(part)) or KOPF_AUS.exists():
                raise Fehler("Die Datenplatte ist nicht (vollständig) verschlüsselt")
            pp = _fragen(part, None)
            pakete(True)
            tpm_automatik(part, pp)
            kopf_sichern(part)
            print("Gebunden. Beim nächsten Neustart entsperrt der Server die Platte selbst.")
            return 0
        print(json.dumps({k: v for k, v in status().items() if k != "ok"}, ensure_ascii=False, indent=1))
        return 0
    except (Fehler, KeyboardInterrupt, EOFError) as e:
        print(f"\n{e or 'Abgebrochen'}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
