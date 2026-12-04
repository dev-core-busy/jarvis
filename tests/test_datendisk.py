#!/usr/bin/env python3
"""Waechter: Verschluesselung der Datenplatte (Haertung D4) – backend/broker/datendisk.py.

Die Befehle sind Attrappen, der ZUSTAND dahinter nicht: ``Welt`` fuehrt Platte, entsperrte Karte,
Einhaengungen und Dienste nach, und gemessen wird, wie sie danach dastehen. Was cryptsetup und
systemd wirklich tun, misst tests/live_datendisk.py an einer Wegwerfplatte.

  1. Passphrase: Form, Schreibweisen, gilt nur die gezeigte und nur einmal.
  2. TPM-Lage: keins, zu alt, ohne Geraet, unbrauchbar, sicherer Start.
  3. Aufbau der Platte: Partition, Karte, Karte mitten in der Umstellung, LVM.
  4. /etc/crypttab: ohne TPM nie von selbst, mit TPM ohne Nachfrage; Fremdes bleibt.
  5. Vorpruefung: jeder Grund; ohne Startvorbehalt geht es nicht.
  6. Einschalten: Generalprobe vor dem Stillstand, Ruecknahme bis zum LUKS-Kopf, danach nicht mehr.
  7. Eingehaengt wird nur von der richtigen Quelle.
  8. Ausschalten: Riegel zuerst, der Kopf faellt zuletzt.
  9. Nach einem Neustart mit gesperrter Platte: gestartet wird, was VORHER lief.
 10. Die Passphrase steht in keiner Befehlszeile, keinem Audit und keiner bleibenden Datei.
 11. Broker: an und aus nur mit Freigabe-Code.
 12. Ueberwachung meldet die gesperrte Platte, und zwar zuerst.

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import importlib.util
import json
import os
import pwd
import shutil
import subprocess
import sys
import tempfile
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PRUEF = {n: Path(os.environ.get(f"JARVIS_DD_{n}", str(REPO / p))) for n, p in {
    "MODUL": "backend/broker/datendisk.py", "META": "backend/broker/meta.py", "UEB": "backend/ueberwachung.py"}.items()}
T = Path(tempfile.mkdtemp(prefix="dd-", dir=os.environ.get("TMPDIR") or None))
os.environ.update(JARVIS_DD_WURZEL=str(T), JARVIS_AIDE_WURZEL=str(T), JARVIS_CODE_SPERRE=str(T / "sperre"),
                  JARVIS_BROKER_AUDIT=str(T / "audit.jsonl"), PYTHONDONTWRITEBYTECODE="1")
sys.dont_write_bytecode = True
sys.path.insert(0, str(REPO))

OK = FAIL = 0


def pruefe(text, bed, zusatz=""):
    global OK, FAIL
    if bed:
        OK += 1
        print("  OK   " + text)
    else:
        FAIL += 1
        print("  FAIL " + text + (f"  -> {zusatz}" if zusatz != "" else ""))


def laden(name, pfad):
    spec = importlib.util.spec_from_file_location(name, pfad)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


import backend.broker  # noqa: E402
d = laden("backend.broker.datendisk", PRUEF["MODUL"])
backend.broker.datendisk = d
if not str(d.CRYPTTAB).startswith(str(T)) or not str(d.ABLAGE).startswith(str(T)) or not str(d.LAUF).startswith(str(T)):
    print("ABBRUCH: ein Pfad zeigt aus dem Sandkasten heraus")
    sys.exit(2)

PART, PU, FS = "/dev/vdb1", "9a6fc6b8-b9ca-4292-9e29-e383d83d50a0", "81eea1a8-0f60-4a59-82de-e75347cf3dfb"
ZIELE = {"/srv/jarvis": f"UUID={FS}", "/opt/jarvis/data": "/srv/jarvis/data", "/home/jarvis": "/srv/jarvis/home"}
EINH = {z: z[1:].replace("/", "-") + ".mount" for z in ZIELE}


class Welt:
    """Ein Server aus Zustand. ``inhalt`` der Partition: ext4 | luks-halb | luks | halb (Entschluesselung)."""

    def __init__(self, inhalt="ext4", offen=False, eingehaengt=True, tpm=False):
        for p in ("etc/systemd/system", "usr/local/sbin", "dev/mapper", "sys/class/tpm", "run", "var/lib"):
            shutil.rmtree(T / p, ignore_errors=True)
            (T / p).mkdir(parents=True, exist_ok=True)
        (T / "etc/crypttab").unlink(missing_ok=True)
        self.inhalt, self.klein, self.tpm_token, self.kopf_aus = inhalt, False, False, ""
        self.log, self.stdin, self.pp = [], [], None
        self.dienste = {u: "active" for u in ("jarvis.service", "jarvis-broker.service", "lightdm.service", "jarvis-ueberwachung.timer")}
        self.requires = {u: EINH["/srv/jarvis"] for u in d.PFLICHT}
        self.scheitert, self.falsche_quelle, self.fstab_quelle, self.mindest = {}, False, f"UUID={FS}", 1000
        self.dm = f"jarvis-root\n{d.NAME}\n"
        self.swaps, self.frei, self.kopf_dann_fehler = 1, True, False
        self.mounts = {}
        if offen:
            (T / "dev/mapper" / d.NAME).touch()
        if eingehaengt:
            self.mounts = {z: self.quelle_jetzt() for z in ZIELE}
        if tpm:
            (T / "sys/class/tpm/tpm0").mkdir()
            (T / "sys/class/tpm/tpm0/tpm_version_major").write_text("2\n")
            (T / "dev/tpmrm0").touch()
        else:
            (T / "dev/tpmrm0").unlink(missing_ok=True)

    def offen(self, name=d.NAME):
        return (T / "dev/mapper" / name).exists()

    def quelle_jetzt(self):
        return d.KARTE if self.offen() else PART if self.inhalt == "ext4" else ""

    def kopf_json(self, geraet):
        if geraet == str(d.KOPF_AUS):
            return {"config": {"requirements": {"mandatory": ["online-reencrypt-v3"]} if self.kopf_aus == "halb" else {}}} if self.kopf_aus else None
        if not self.inhalt.startswith("luks"):
            return None
        k = {"config": {}, "tokens": {"0": {"type": "systemd-tpm2"}} if self.tpm_token else {}}
        if self.inhalt == "luks-halb":
            k["config"]["requirements"] = {"mandatory": ["online-reencrypt-v2"]}
        return k

    def befehl(self, argv, *, still=False, timeout=0, umg=None, cwd=None, eingabe=None):
        a = [str(x) for x in argv]
        self.log.append(a)
        if eingabe:
            self.stdin.append(eingabe.decode())
        rc, aus = self.tun(a, (eingabe or b"").decode())
        for muster, code in self.scheitert.items():
            if muster in " ".join(a):
                rc = code
        if rc and not still:
            raise d.Fehler(f"{a[0]} {a[1] if len(a) > 1 else ''}: Attrappe sagt nein")
        return subprocess.CompletedProcess(a, rc, aus, "")

    def tun(self, a, ein):  # noqa: C901 – eine Tabelle der Befehle
        z = " ".join(a)
        if any(m in z for m in self.scheitert):
            return 1, ""
        if a[0] == "findmnt":
            if "--fstab" in a:
                if "-M" in a:
                    return 0, self.fstab_quelle + "\n"
                return 0, "/ UUID=x\n" + "".join(f"{t} {q}\n" for t, q in ZIELE.items())
            q = self.mounts.get(a[-1])
            if not q:
                return 1, ""
            return 0, (f"ext4 {FS}\n" if "FSTYPE,UUID" in a else q + "\n")
        if a[0] == "lsblk":
            if self.kette:
                return 0, self.kette
            return 0, (f"{d.KARTE} crypt \n" if a[-1] == d.KARTE else "") + f"{PART} part {PU}\n/dev/vdb disk \n"
        if a[0] == "systemd-escape":
            return 0, EINH.get(a[-1], "x.mount") + "\n"
        if a[0] == "cat":
            return 0, "Kopf\n" * self.swaps
        if a[0] == "resize2fs":
            if "-P" in a:
                return 0, f"Estimated minimum size of the filesystem: {self.mindest}\n"
            self.klein = len(a) == 3
            return 0, ""
        if a[0] == "blkid":
            return 0, ("4096\n" if "BLOCK_SIZE" in a else "ext4\n" if self.inhalt == "ext4" else "\n")
        if a[0] == "blockdev":
            return 0, str(8 * 1024 ** 3) + "\n"
        if a[0] == "systemctl":
            return self.systemctl(a)
        if a[0] == "cryptsetup":
            return self.cryptsetup([x for x in a[1:] if x != "-q"], ein)
        if a[:2] == ["dmsetup", "info"]:
            return 0, self.dm
        if a[0] == "dmsetup":
            (T / "dev/mapper" / a[-1]).unlink(missing_ok=True)
            return 0, ""
        if a[0] == "systemd-cryptenroll":
            self.tpm_token = True
            return 0, ""
        if a[0] == "dpkg-query":
            return 0, "install ok installed\n"
        if a[0] == "pgrep":
            return 1, ""
        return 0, ""

    def systemctl(self, a):
        if a[1] == "show":
            eig, u = a[3], a[-1]
            if eig == "Requires":
                return 0, self.requires.get(u, "") + "\n"
            if eig == "RequiredBy":
                return 0, ("jarvis.service jarvis-broker.service opt-x.mount\n" if u == EINH["/srv/jarvis"]
                           else "lightdm.service\n" if u == EINH["/home/jarvis"] else "\n")
            return 0, self.dienste.get(u, "inactive") + "\n"
        if a[1] in ("start", "stop"):
            for u in a[2:]:
                if u.endswith(".mount"):
                    ziel = next(z for z, e in EINH.items() if e == u)
                    if a[1] == "stop":
                        self.mounts.pop(ziel, None)
                    elif self.quelle_jetzt() and not list((T / "etc/systemd/system").glob("srv-jarvis.mount.d/*")):
                        self.mounts[ziel] = "/dev/sda9" if self.falsche_quelle else self.quelle_jetzt() + ("[/x]" if ziel != "/srv/jarvis" else "")
                    else:
                        return 1, ""
                else:
                    if a[1] == "stop" and self.dienste.get(u) != "active":
                        return 5, ""
                    self.dienste[u] = "active" if a[1] == "start" else "inactive"
        return 0, ""

    def cryptsetup(self, a, ein):
        if a[0] == "luksDump":
            k = self.kopf_json(a[-1])
            return (0, json.dumps(k)) if k else (1, "")
        if a[0] == "reencrypt":
            assert "--init-only" in a
            name = a[a.index("--key-file") - 1]
            self.ereignis = {"crypttab": d._crypttab_zeile(), "mounts": dict(self.mounts), "klein": self.klein}
            if name == d.NAME:
                self.inhalt, self.pp = "luks-halb", ein
            (T / "dev/mapper" / name).touch()
            return (1 if self.kopf_dann_fehler else 0), ""
        if a[0] == "open":
            if "--test-passphrase" in a:
                schluessel = self.inhalt.startswith("luks") or ("--header" in a and self.kopf_aus == "halb")
                return (0 if schluessel and ("--token-only" in a or ein == self.pp) else 2), ""
            (T / "dev/mapper" / a[a.index("--key-file") - 1 if "--key-file" in a else -1]).touch()
        if a[0] == "close":
            (T / "dev/mapper" / a[-1]).unlink(missing_ok=True)
        if a[0] == "luksHeaderBackup":
            Path(a[a.index("--header-backup-file") + 1]).write_text("kopf")
        return 0, ""

    def popen(self, argv, **_):
        welt, a = self, [str(x) for x in argv]
        welt.log.append(a)

        class P:
            class stdin:  # noqa: N801
                @staticmethod
                def write(b):
                    welt.stdin.append(b.decode())

                @staticmethod
                def close():
                    pass

            def __init__(s):
                welt.riegel = bool(list((T / "etc/systemd/system").glob("srv-jarvis.mount.d/*")))
                s.stdout = [b'{"device_bytes":"50","device_size":"100","eta_ms":"90000"}\n']
                s.rc = 1 if any(m in " ".join(a) for m in welt.scheitert) else 0
                # Wie das echte: eine offene Platte nur mit ihrem Namen
                s.rc = s.rc or int(welt.offen() and "--active-name" not in a)
                if "--decrypt" in a:
                    d.KOPF_AUS.parent.mkdir(parents=True, exist_ok=True)
                    d.KOPF_AUS.write_text("kopf")
                    welt.kopf_aus = "halb" if s.rc else "fertig"
                    welt.inhalt = "halb" if s.rc else "ext4"
                elif not s.rc:
                    welt.inhalt = "luks"
                if s.rc:
                    s.stdout.append(b"Attrappe: abgebrochen\n")

            def wait(s):
                return s.rc
        return P()


def stelle(**kw):
    w = Welt(**kw)
    w.kette = ""
    d.cs._befehl = w.befehl
    d.subprocess = types.SimpleNamespace(Popen=w.popen, PIPE=-1, STDOUT=-2, SubprocessError=subprocess.SubprocessError,
                                         CompletedProcess=subprocess.CompletedProcess)
    d.shutil = types.SimpleNamespace(which=lambda n: "/usr/sbin/" + n, disk_usage=lambda p: types.SimpleNamespace(free=w.platz, total=8 * 1024 ** 3))
    w.platz = 10 ** 10
    d.cs.dienstkonto = lambda: pwd.getpwuid(os.getuid())
    d._frei = lambda g: w.frei
    d.time = types.SimpleNamespace(sleep=lambda s: None, time=__import__("time").time, monotonic=__import__("time").monotonic)
    return w


PARTITION_ECHT = d.partition
GENERALPROBE_ECHT = d.generalprobe


def fahren(fn, art, *a):
    """Wie auftrag_ausfuehren: (Lauf, Fehlertext)."""
    lauf = d.Lauf("k1", art, "pruefer")
    lauf.zeile = lambda t: None
    try:
        fn(lauf, *a)
        lauf.ende(True)
        return lauf, ""
    except Exception as e:  # noqa: BLE001
        lauf.ende(False, str(e))
        return lauf, str(e) or type(e).__name__


def lies(p):
    """Inhalt oder '' – eine fehlende Datei soll ein FAIL werden, kein Absturz."""
    try:
        return Path(p).read_text(encoding="utf-8")
    except OSError:
        return ""


def wo(w, muster):
    return next((i for i, a in enumerate(w.log) if muster in " ".join(a)), -1)


try:
    print("1. Passphrase")
    w = stelle()
    pp = d.passphrase_neu()
    pruefe("Form und Laenge, nur Zeichen ohne Verwechslung", len(pp) == 29 and pp.count("-") == 5 and all(z in d.ZEICHEN + "-" for z in pp), pp)
    pruefe("ohne Striche und mit Leerzeichen dieselbe", d.passphrase_normal(" " + pp.replace("-", " ") + "\n") == pp)
    pruefe("zu kurz oder fremde Zeichen: keine", d.passphrase_normal(pp[:-1]) == "" and d.passphrase_normal("0" + pp[1:]) == "" and d.passphrase_normal(None) == "")
    v = d.vorbereiten()
    pruefe("andere als die gezeigte wird abgewiesen, ohne etwas zu starten", not d.starten("an", pp, "passphrase")["ok"] and wo(w, "systemd-run") < 0)
    erg = d.starten("an", v["passphrase"].replace("-", ""), "passphrase", "wer")
    startzeile = w.log[wo(w, "systemd-run")]
    pruefe("die gezeigte startet den Vorgang in eigener Einheit, geschuetzt vor Speichernot", erg["ok"] and "OOMScoreAdjust=-900" in w.log[wo(w, "systemd-run")], erg)
    pruefe("… und gilt danach nicht noch einmal", not d._angebot_passt(v["passphrase"]))
    v = d.vorbereiten()
    d._angebot["bis"] = 0
    pruefe("abgelaufen: abgewiesen", not d.starten("an", v["passphrase"], "passphrase")["ok"])
    v = d.vorbereiten()
    pruefe("ohne gewaehlten Weg zum Entsperren: abgewiesen", not d.starten("an", v["passphrase"], "")["ok"])

    print("2. TPM")
    w = stelle()
    pruefe("keins", d.tpm_lage() == {"da": False, "grund": "keins", "sicherer_start": False}, d.tpm_lage())
    w = stelle(tpm=True)
    pruefe("2.0 mit Geraet", d.tpm_lage()["da"])
    (T / "dev/tpmrm0").unlink()
    pruefe("2.0 ohne Geraet: nicht benutzbar", d.tpm_lage()["grund"] == "version")
    (T / "dev/tpmrm0").touch()
    (T / "sys/class/tpm/tpm0/tpm_version_major").write_text("1\n")
    pruefe("1.2 genuegt nicht", d.tpm_lage()["grund"] == "version")
    w = stelle(tpm=True)
    d._ordner(d.RUN)
    d.TPM_AUS.write_text("x")
    pruefe("in der Generalprobe gescheitert: gilt als nicht da, der Weg ist Passphrase", d.tpm_lage()["grund"] == "unbrauchbar" and d.vorpruefung()["modus"] == "passphrase")
    (T / "sys/firmware/efi/efivars").mkdir(parents=True, exist_ok=True)
    sb = T / "sys/firmware/efi/efivars/SecureBoot-8be4"
    sb.write_bytes(b"\x06\0\0\0\x01")
    an = d.tpm_lage()["sicherer_start"]
    sb.write_bytes(b"\x06\0\0\0\x00")
    pruefe("sicherer Start: an und aus unterschieden", an is True and d.tpm_lage()["sicherer_start"] is False)
    shutil.rmtree(T / "sys/firmware")

    print("3. Aufbau")
    w = stelle()
    a = d.aufbau()
    pruefe("Partition erkannt", (a["partition"], a["partuuid"], a["fstyp"], a["fsuuid"], a["karte"]) == (PART, PU, "ext4", FS, False), a)
    w = stelle(inhalt="luks", offen=True)
    pruefe("entsperrte Karte: die Partition darunter", d.aufbau()["partition"] == PART and d.aufbau()["karte"])
    k = d.KARTE
    w.kette = f"{k} crypt \n{k}-overlay crypt \n{k}-hotzone-backward crypt \n{PART} part {PU}\n/dev/vdb disk \n{PART} part {PU}\n/dev/vdb disk \n"
    pruefe("mitten in der Umstellung (Zwischenschichten) ebenso", d.aufbau()["partition"] == PART, d.aufbau())
    w = stelle()
    w.kette = f"/dev/mapper/vg-daten lvm \n{PART} part {PU}\n/dev/vdb disk \n"
    pruefe("LVM dazwischen: kein passender Aufbau", d.aufbau()["partition"] == "")

    print("4. crypttab")
    w = stelle()
    d.CRYPTTAB.write_text("# fremd\nandere UUID=1 none luks\n")
    d.crypttab_setzen(PU)
    z = d._crypttab_zeile()
    pruefe("ohne TPM: noauto, ueber PARTUUID", z.split() == [d.NAME, f"PARTUUID={PU}", "none", "luks,noauto"], z)
    d.crypttab_setzen(PU, tpm=True)
    z = d._crypttab_zeile()
    pruefe("mit TPM: selbst, ohne Nachfrage, blockiert den Start nicht", "tpm2-device=auto" in z and "headless=true" in z and "nofail" in z and "noauto" not in z, z)
    t = lies(d.CRYPTTAB)
    pruefe("eine Zeile von uns, Fremdes bleibt", t.count(d.NAME) == 1 and t.count(d.MARKE) == 1 and t.startswith("# fremd\nandere UUID=1 none luks\n"), t)
    d.crypttab_setzen()
    pruefe("entfernt: nur Fremdes uebrig", lies(d.CRYPTTAB) == "# fremd\nandere UUID=1 none luks\n")
    d.CRYPTTAB.unlink(missing_ok=True)
    d.crypttab_setzen(PU)
    d.crypttab_setzen()
    pruefe("war nichts Fremdes drin, ist die Datei wieder weg", not d.CRYPTTAB.exists())

    print("5. Vorpruefung")
    w = stelle()
    pruefe("guter Server: moeglich, ohne TPM mit Passphrase", d.vorpruefung()["moeglich"] and d.vorpruefung()["modus"] == "passphrase" and not d.vorpruefung()["hinweise"], d.vorpruefung())
    for grund, tun in {"keine_platte": lambda w: w.mounts.clear(), "fstab": lambda w: setattr(w, "fstab_quelle", "/dev/sdb1"),
                       "startvorbehalt": lambda w: w.requires.pop("jarvis-broker.service"), "voll": lambda w: setattr(w, "platz", 1000),
                       "aufbau": lambda w: setattr(w, "kette", "/dev/md0 raid1 \n/dev/vdb disk \n")}.items():
        w = stelle()
        tun(w)
        pruefe(f"Grund {grund}", d.vorpruefung()["gruende"] == [grund] and not d.vorpruefung()["moeglich"], d.vorpruefung()["gruende"])
    w = stelle()
    w.mindest = 8 * 1024 ** 3 // 4096
    pruefe("nicht verkleinerbar: zaehlt als voll", d.vorpruefung()["gruende"] == ["voll"], d.vorpruefung()["gruende"])
    w = stelle(inhalt="luks", offen=True)
    pruefe("schon verschluesselt", d.vorpruefung()["gruende"] == ["schon_an"])
    w = stelle(tpm=True)
    w.swaps = 2
    pruefe("Hinweise: Auslagerung, sicherer Start aus", d.vorpruefung()["hinweise"] == ["auslagerung", "sicherer_start"] and d.vorpruefung()["modus"] == "tpm")

    print("6. Einschalten")
    d.partition = lambda: PART
    proben = []
    d.generalprobe = lambda tpm: proben.append((tpm, dict(welt.dienste), dict(welt.mounts)))
    welt = w = stelle()
    vorher = dict(w.dienste)
    lauf, f = fahren(d.einschalten, "an", pp, "passphrase")
    pruefe("laeuft durch", f == "", f)
    pruefe("verschluesselt, von der Karte eingehaengt, alle Dienste laufen", w.inhalt == "luks" and w.mounts.get("/srv/jarvis") == d.KARTE and len(w.mounts) == 3 and w.dienste == vorher, (w.inhalt, w.mounts, w.dienste))
    pruefe("Generalprobe, waehrend noch alles laeuft", len(proben) == 1 and proben[0][1] == vorher and len(proben[0][2]) == 3)
    pruefe("LUKS-Kopf erst ausgehaengt, verkleinert und mit Eintrag in der crypttab", w.ereignis["mounts"] == {} and w.ereignis["klein"] and "noauto" in w.ereignis["crypttab"], w.ereignis)
    pruefe("ohne TPM: nichts gebunden, noauto, Befehl liegt bereit", not w.tpm_token and "noauto" in d._crypttab_zeile() and os.access(d.BEFEHL, os.X_OK))
    pruefe("Kopie des Kopfs auf der Systemplatte, nur fuer root", d.KOPF.exists() and d.ABLAGE.stat().st_mode & 0o077 == 0)
    pruefe("Stand: an, Passphrase von Hand", (lambda s: s["an"] and s["modus"] == "passphrase" and not s["umstellung"])(d.status()), d.status())
    hand = json.loads(lies(T / "var/lib/jarvis-aide/hand.json") or "{}")
    pruefe("Eingriffe fuer die Integritaetspruefung vermerkt", {"/etc/crypttab", "/usr/local/sbin/jarvis-datendisk"} <= set(hand), list(hand))

    welt = w = stelle(tpm=True)
    lauf, f = fahren(d.einschalten, "an", pp, "tpm")
    pruefe("mit TPM: gebunden und beim Start von selbst", f == "" and w.tpm_token and "tpm2-device=auto" in d._crypttab_zeile() and d.status()["modus"] == "tpm", f)
    pruefe("gebunden erst NACH dem Verschluesseln", wo(w, "cryptenroll") > wo(w, "--resume-only"))
    (T / "dev/tpmrm0").unlink()
    pruefe("verschwindet das TPM spaeter, gilt wieder: von Hand", d.status()["modus"] == "passphrase")

    welt = w = stelle(tpm=True)
    w.scheitert = {"systemd-cryptenroll": 1}
    lauf, f = fahren(d.einschalten, "an", pp, "tpm")
    pruefe("TPM laesst sich nicht binden: verschluesselt, mit Warnung, noauto", f == "" and w.inhalt == "luks" and lauf.d["warnung"] == "tpm" and "noauto" in d._crypttab_zeile(), (f, lauf.d))

    proben.clear()
    welt = w = stelle()
    _, f = fahren(d.einschalten, "an", pp, "tpm")
    pruefe("zugestimmt wurde TPM, es ist aber keins da: nichts angefasst", "TPM" in f and w.inhalt == "ext4" and w.dienste == vorher and not proben, f)

    def probe_scheitert(tpm):
        raise d.Fehler("Probe kaputt")
    d.generalprobe, gp = probe_scheitert, d.generalprobe
    welt = w = stelle()
    _, f = fahren(d.einschalten, "an", pp, "passphrase")
    pruefe("Generalprobe scheitert: die echte Platte und die Dienste bleiben unberuehrt", f == "Probe kaputt" and w.inhalt == "ext4" and wo(w, "systemctl stop") < 0 and wo(w, "resize2fs /dev") < 0, f)
    d.generalprobe = gp

    for was, muster in (("Dateisystempruefung", "e2fsck"), ("Verkleinern", "resize2fs /dev/vdb1 "), ("LUKS-Kopf", "--init-only")):
        welt = w = stelle()
        w.scheitert = {muster: 8}
        _, f = fahren(d.einschalten, "an", pp, "passphrase")
        pruefe(f"{was} scheitert: alles wie vorher, Grund bleibt stehen", f != "" and "Zurücknehmen" not in f and w.inhalt == "ext4" and w.mounts.get("/srv/jarvis") == PART and len(w.mounts) == 3
               and w.dienste == vorher and not d.CRYPTTAB.exists() and not d.BEFEHL.exists() and not w.klein, (f, w.mounts, w.dienste, w.klein))
    welt = w = stelle()
    w.kopf_dann_fehler = True
    _, f = fahren(d.einschalten, "an", pp, "passphrase")
    pruefe("ist der LUKS-Kopf schon geschrieben, wird NICHT zurueckgenommen: der Weg zum Entsperren bleibt", f != "" and w.klein and d._crypttab_zeile() and d.BEFEHL.exists() and d.MERK.exists(), (f, w.klein))
    welt = w = stelle()
    w.frei = False
    _, f = fahren(d.einschalten, "an", pp, "passphrase")
    pruefe("jemand haelt die Platte noch: kein LUKS-Kopf, zurueck", "noch benutzt" in f and w.inhalt == "ext4" and wo(w, "--init-only") < 0 and w.dienste == vorher, f)
    welt = w = stelle()
    w.scheitert = {"--resume-only": 1}
    _, f = fahren(d.einschalten, "an", pp, "passphrase")
    pruefe("Abbruch beim Verschluesseln: Dienste laufen, Eintrag bleibt, Stand nennt es", "abgebrochen" in f and w.inhalt == "luks-halb" and w.dienste == vorher and d._crypttab_zeile() and d.status()["umstellung"] == "an", (f, d.status()))
    w.scheitert = {}
    w.dm += f"{d.NAME}-overlay\n"
    r = d.starten("fortsetzen", pp)
    pruefe("cryptsetup abgeschossen: Neustart noetig, nichts wird gestartet", d.status()["neustart"] and not r["ok"] and "jarvis-datendisk neustart" in r["meldung"] and wo(w, "systemd-run") < 0, r)
    (T / "proc").mkdir(exist_ok=True)
    d.print = lambda *a, **k: None
    try:
        d.neustart_erzwingen()
    except d.Fehler:
        pass
    # Pfadanfang, kein Teilstring: der Name des Wegwerf-Ordners ist zufaellig und enthaelt auch einmal
    # "srv" (2026-12-04 in der CI rot, so nachgestellt)
    pruefe("erzwungener Neustart: erst die Systemplatte sichern, nie die Datenplatte", lies(T / "proc/sysrq-trigger") == "b" and wo(w, "sync -f /") >= 0 and not [a for a in w.log if a[0] == "sync" and (len(a) < 3 or a[2].startswith("/srv"))])
    (T / "proc/sysrq-trigger").unlink(missing_ok=True)
    w.dm = "jarvis-root\nandere-hotzone-forward\n"
    try:
        d.neustart_erzwingen()
    except d.Fehler:
        pass
    pruefe("… sonst nie", not (T / "proc/sysrq-trigger").exists())
    pruefe("Fremdes zaehlt nicht", not d.status()["neustart"])
    pruefe("Fortsetzen mit falscher Passphrase startet nichts", not d.starten("fortsetzen", d.passphrase_neu())["ok"] and wo(w, "systemd-run") < 0)
    _, f = fahren(d.fortsetzen, "an", pp)
    pruefe("Fortsetzen bringt es zu Ende", f == "" and w.inhalt == "luks" and d.status()["umstellung"] == "", f)

    welt = w = stelle()
    echtes = w.popen

    def sigterm_mittendrin(argv, **k):
        p = echtes(argv, **k)
        p.terminate = lambda: gestoppt.append(1)

        def ausgabe():
            d._halt()
            yield from [b'{"device_bytes":"60","device_size":"100","eta_ms":"1"}\n']
            p.rc, w.inhalt, gelesen[:] = 1, "luks-halb", [1]
        p.stdout = ausgabe()
        return p
    gestoppt, gelesen = [], []
    d.subprocess.Popen = sigterm_mittendrin
    _, f = fahren(d.einschalten, "an", pp, "passphrase")
    pruefe("SIGTERM: cryptsetup wird geordnet beendet und seine Ausgabe bis zum Ende gelesen", gestoppt == [1] and gelesen == [1] and "Angehalten" in f and w.dienste == vorher, (f, gestoppt, gelesen))
    d._kind.update(p=None, halt=False)
    pruefe("nur das Programm selbst bekommt das Signal", "KillMode=mixed" in startzeile)

    print("7. Quelle")
    welt = w = stelle(inhalt="luks", offen=True, eingehaengt=False)
    w.dienste = {}
    w.falsche_quelle = True
    try:
        d.hochfahren(d.KARTE, ["jarvis.service"])
        f = ""
    except d.Fehler as e:
        f = str(e)
    pruefe("eingehaengt, aber von woanders: kein Dienst startet", "/srv/jarvis kommt von" in f and w.dienste == {}, (f, w.dienste))

    print("8. Ausschalten")
    welt = w = stelle(inhalt="luks", offen=True)
    w.pp = pp
    d.crypttab_setzen(PU, tpm=True)
    d.befehl_anlegen()
    pruefe("falsche Passphrase startet nichts", not d.starten("aus", d.passphrase_neu())["ok"] and wo(w, "systemd-run") < 0)
    lauf, f = fahren(d.ausschalten, "aus", pp)
    pruefe("laeuft durch: ext4, direkt eingehaengt, Dienste laufen", f == "" and w.inhalt == "ext4" and w.mounts.get("/srv/jarvis") == PART and w.dienste == vorher and not w.offen(), (f, w.mounts))
    pruefe("waehrend des Entschluesselns war das Einhaengen verboten", w.riegel)
    pruefe("nichts bleibt zurueck", not d.CRYPTTAB.exists() and not d.BEFEHL.exists() and not d.KOPF_AUS.exists() and not d.KOPF.exists() and not d.MERK.exists()
           and not (T / "etc/systemd/system/srv-jarvis.mount.d").exists())

    welt = w = stelle(inhalt="luks", offen=True)
    w.pp = pp
    d.merken(partuuid=PU, dienste=list(vorher))
    w.scheitert = {"--decrypt": 1}
    _, f = fahren(d.ausschalten, "aus", pp)
    pruefe("Abbruch: der Kopf bleibt, das Einhaengen verboten, crypttab noauto", "abgebrochen" in f and d.KOPF_AUS.exists() and list((T / "etc/systemd/system").glob("srv-jarvis.mount.d/*")) and "noauto" in d._crypttab_zeile(), f)
    pruefe("Stand: Umstellung aus, nicht mehr als verschluesselt", d.status()["umstellung"] == "aus" and not d.status()["an"])


    welt = w = stelle(inhalt="luks", offen=True)
    w.pp, w.frei = pp, False
    d.befehl_anlegen()
    _, f = fahren(d.ausschalten, "aus", pp)
    pruefe("laesst sich am Ende nicht aushaengen: die Dienste laufen wieder, der Kopf bleibt", "noch benutzt" in f and w.dienste == vorher and len(w.mounts) == 3 and d.KOPF_AUS.exists(), (f, w.dienste, w.mounts))
    pruefe("… ein Neustart haengte die Platte ganz normal ein", not d.CRYPTTAB.exists() and not list((T / "etc/systemd/system").glob("srv-jarvis.mount.d/*")))
    w.frei = True
    r = d.starten("fortsetzen", pp)
    pruefe("… und Fortsetzen geht, obwohl kein Schluessel mehr passt", r["ok"] and r["art"] == "aus", r)
    _, f = fahren(d.fortsetzen, "aus", pp)
    pruefe("… bis zum Ende", f == "" and not d.KOPF_AUS.exists() and w.mounts["/srv/jarvis"] == PART and w.dienste == vorher, f)

    print("9. Nach dem Neustart")
    welt = w = stelle(inhalt="halb", offen=True, eingehaengt=False)
    w.pp, w.kopf_aus = pp, "halb"
    d._ordner(d.ABLAGE)
    d.KOPF_AUS.write_text("kopf")
    d.riegel_setzen(True)
    d.crypttab_setzen(PU)
    d.merken(partuuid=PU, dienste=list(vorher))
    w.scheitert, w.dienste, w.mounts = {}, {"jarvis-ueberwachung.timer": "active"}, {}
    (T / "dev/mapper" / d.NAME).unlink()
    _, f = fahren(d.fortsetzen, "aus", pp)
    pruefe("Ausschalten zu Ende: es laeuft, was VORHER lief", f == "" and w.dienste == vorher and w.inhalt == "ext4" and not d.KOPF_AUS.exists(), (f, w.dienste))
    pruefe("… und der Riegel ist weg", not list((T / "etc/systemd/system").glob("srv-jarvis.mount.d/*")))

    welt = w = stelle(inhalt="luks", offen=True)
    w.pp = pp
    popen = w.popen

    def ohne_dateisystem(argv, **k):
        p = popen(argv, **k)
        w.inhalt = "halb"
        return p
    d.subprocess.Popen = ohne_dateisystem
    _, f = fahren(d.ausschalten, "aus", pp)
    pruefe("liegt danach kein Dateisystem da, wird der Kopf NICHT geloescht", "kein Dateisystem" in f and d.KOPF_AUS.exists(), f)

    welt = w = stelle(inhalt="luks", offen=False, eingehaengt=False)
    w.pp, w.dienste = pp, {}
    d.CRYPTTAB.write_text(f"{d.NAME} PARTUUID={PU} none luks,noauto\n")
    d.merken(partuuid=PU, dienste=list(vorher))
    eingaben = ["falsch", pp.replace("-", "")]
    d.getpass = types.SimpleNamespace(getpass=lambda t: eingaben.pop(0))
    d.print = lambda *a, **k: None
    pruefe("Stand: gesperrt", d.status()["gesperrt"] and not d.status()["platte"])
    w.inhalt = "luks-halb"
    pruefe("… und eine offene Umstellung auch dann sichtbar", d.status()["umstellung"] == "an")
    w.inhalt = "luks"
    rc = d.entsperren()
    pruefe("entsperren: zweiter Versuch richtig, eingehaengt, Dienste wie vorher", rc == 0 and w.mounts.get("/srv/jarvis") == d.KARTE and w.dienste == vorher, (rc, w.mounts, w.dienste))
    welt = w = stelle(inhalt="luks", offen=False, eingehaengt=False)
    w.pp, w.dienste = pp, {}
    eingaben = [d.passphrase_neu() for _ in range(3)]
    try:
        d.entsperren()
        f = ""
    except d.Fehler as e:
        f = str(e)
    pruefe("dreimal falsch: zu, nichts gestartet", "falsch" in f and not w.offen() and w.dienste == {}, f)

    print("10. Wo die Passphrase steht")
    d.generalprobe = GENERALPROBE_ECHT
    welt = w = stelle(tpm=True)
    d.generalprobe = lambda tpm: None
    v = d.vorbereiten()
    d.starten("an", v["passphrase"], "tpm", "wer")
    auf = d.AUFTRAG
    pruefe("zum Vorgang ueber eine Datei nur fuer root in /run", auf.exists() and auf.stat().st_mode & 0o077 == 0 and auf.parent.stat().st_mode & 0o077 == 0 and str(auf).startswith(str(T / "run")))
    d.auftrag_ausfuehren()
    alles = [x for a in w.log for x in a]
    pruefe("in keiner Befehlszeile", w.inhalt == "luks" and not [x for x in alles if v["passphrase"] in x or v["passphrase"].replace("-", "") in x])
    rest = [p for p in T.rglob("*") if p.is_file() and v["passphrase"].encode() in p.read_bytes()]
    pruefe("danach in keiner Datei", not rest, rest)
    pruefe("cryptsetup bekam sie ueber stdin", v["passphrase"] in w.stdin)

    print("11. Broker")
    meta = laden("backend.broker.meta", PRUEF["META"])
    audit = []
    meta.policy = types.SimpleNamespace(audit=lambda *a, **k: audit.append((a, k)), PolicyUnlesbar=RuntimeError, MELDUNG_UNLESBAR="%s")
    meta.freigabe = types.SimpleNamespace(pruefen=lambda c, **k: (c == "123456", "" if c == "123456" else "falsch"), MELDUNG={"falsch": "Code falsch"})
    rufe = []
    d.starten = lambda *a, **k: rufe.append((a, k)) or {"ok": True, "kennung": "k"}
    for akt in ("an", "aus"):
        r = meta.behandeln("broker.platte", {"aktion": akt, "passphrase": pp, "modus": "tpm", "nachweis": "000000", "by": "x"})
        pruefe(f"{akt} ohne gueltigen Code: abgewiesen, nichts gerufen", not r["ok"] and r.get("grund") == "falsch" and not rufe, r)
        r = meta.behandeln("broker.platte", {"aktion": akt, "passphrase": pp, "modus": "tpm", "nachweis": "123456", "by": "x"})
        pruefe(f"{akt} mit Code: gerufen", r["ok"] and rufe and rufe.pop()[0][0] == akt, r)
    v = meta.behandeln("broker.platte", {"aktion": "vorbereiten", "by": "x"})
    pruefe("Passphrase erzeugen und pruefen ohne Code", v["ok"] and v["passphrase"] and meta.behandeln("broker.platte", {"aktion": "pruefen"})["ok"])
    pruefe("unbekannte Aktion abgewiesen", not meta.behandeln("broker.platte", {"aktion": "--auftrag"})["ok"])
    pruefe("Audit nennt die Aktionen, nie eine Passphrase", len(audit) >= 5 and pp not in repr(audit) and v["passphrase"] not in repr(audit))

    print("12. Ueberwachung")
    ue = laden("pruefling_ueberwachung", PRUEF["UEB"])
    ct, karten = T / "ct", T / "karten"
    karten.mkdir()
    pruefe("gleicher Name wie im Broker", ue.PLATTE_NAME == d.NAME)
    ohne = ue._platte_gesperrt(ct, karten)
    ct.write_text("# x\nandere a b c\n")
    fremd = ue._platte_gesperrt(ct, karten)
    ct.write_text(f"{d.NAME} PARTUUID={PU} none luks,noauto\n")
    zu = ue._platte_gesperrt(ct, karten)
    (karten / d.NAME).touch()
    pruefe("gemeldet nur, wenn eingerichtet und nicht entsperrt", (ohne, fremd, zu, ue._platte_gesperrt(ct, karten)) == (False, False, True, False), (ohne, fremd, zu))
    ein = {"dienste": {"jarvis.service": {"enabled": "enabled", "active": "inactive"}}, "zert_ablauf": 9e9, "platte_gesperrt": True}
    zust, meld = ue.auswerten(ein, {}, dict(ue.VORGABE), 1e9)
    arten = [b["art"] for b in zust["befunde"]]
    pruefe("Alarm mit dem Befehl, als erste Meldung (Betreff der Mail)", "platte_gesperrt" in arten and "jarvis-datendisk entsperren" in meld[0][1] and meld[0][0] == "alarm", meld[:1])
    ein["platte_gesperrt"] = False
    pruefe("offen: kein Befund", "platte_gesperrt" not in [b["art"] for b in ue.auswerten(ein, {}, dict(ue.VORGABE), 1e9)[0]["befunde"]])
finally:
    shutil.rmtree(T, ignore_errors=True)

print(f"\nErgebnis: {OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
