#!/usr/bin/env python3
"""Register der Uebergaenge, die der Root-Broker an seinen eigenen Dateien
unter /etc/jarvis selbst vorgenommen hat – fuer den AIDE-Abgleich.

WARUM (ECHT 25.11.2026)
-----------------------
``/etc/jarvis/broker.conf``, ``broker-policy.json`` und
``broker-freigabe.state`` schreibt der Broker im Betrieb selbst: der
Mailversand und der Fernzugang ihre Schluessel, die Policy jeden neu
auftauchenden Op-Eintrag und jede Admin-Entscheidung, die Freigabe den
verbrauchten Code-Schritt. AIDE meldete jede dieser Aenderungen als "geaendert,
gehoert keinem Paket" – drei Dauerlaeufer in jeder Meldung, und eine echte
Manipulation dieser Dateien sah genauso aus.

WAS VERMERKT WIRD: nicht "dieser Stand ist gut", sondern ein UEBERGANG
(Pruefsumme vorher -> nachher), aufgenommen genau dort, wo der Broker schreibt.
Der Abgleich erklaert eine gemeldete Aenderung nur, wenn sich aus diesen
Uebergaengen ein lueckenloser Weg vom alten Stand (aide.db) zum neuen bauen
laesst. Ein fremder Eingriff dazwischen ist eine Luecke in der Kette: auch wenn
der Broker die Datei danach noch einmal schreibt (lesen, aendern, schreiben),
beginnt sein Uebergang bei dem fremden Stand, und der Weg reisst ab. Ein
"zuletzt geschrieben"-Merkzettel (wie mail_meldung) wuerde den fremden Eingriff
mit der naechsten Broker-Schreibung uebernehmen.

GRENZE: wer root ist, kann auch dieses Register schreiben – es schuetzt gegen
Eingriffe ausserhalb des Brokers (Hand, Skript, anderes Programm), nicht gegen
einen Angreifer mit root. Dasselbe gilt fuer die AIDE-Datenbank selbst.

Nur Standardbibliothek; wirft nie in den Aufrufer (ein Fehler hier darf keine
Broker-Op scheitern lassen – dann bleibt die Aenderung eben "nicht erklaert").
"""

from __future__ import annotations

import base64
import binascii
import fcntl
import hashlib
import json
import os
import stat
import sys
import time
from contextlib import contextmanager
from pathlib import Path

# Testwurzel wie aide_abgleich.py (dieselbe Variable: Abgleich und Register
# sehen im Waechter denselben Sandkasten)
W = os.environ.get("JARVIS_AIDE_WURZEL", "")

PFADE = ("/etc/jarvis/broker.conf", "/etc/jarvis/broker-policy.json", "/etc/jarvis/broker-freigabe.state",
         # Ausgangsfilter (D1): Konfiguration aus der Oberflaeche, Satz aus ausgang.sh
         "/etc/jarvis/ausgang.conf", "/etc/jarvis/ausgang.nft",
         # GRUB-Kennwort (D6). grub.cfg bleibt sonst bewusst zur Durchsicht (Startweg);
         # erklaert ist nur der eine Uebergang, den der Broker selbst erzeugt hat
         "/etc/grub.d/01_jarvis_kennwort", "/boot/grub/grub.cfg",
         # Paketquelle / zentraler Spiegel (backend/broker/paketquelle.py)
         "/etc/apt/sources.list", "/etc/apt/apt.conf.d/60jarvis-spiegel",
         "/etc/apt/apt.conf.d/53jarvis-spiegel-unattended",
         # ... und ihre lynis-Ausnahme fuer die deb822-Quelle (PKGS-7388, seit 2026-12-11)
         "/etc/lynis/custom.prf",
         # Paketfilter (firewall.sh ueber die Ops broker.ssh_netze / broker.dienst_netze):
         # gespeicherter Satz (nft bzw. iptables) und die Rueckfall-Dateien eines
         # laufenden Tests (seit 2026-12-10 – vorher meldete AIDE ein Bestaetigen)
         "/etc/jarvis/firewall.nft", "/etc/jarvis/firewall-v4.rules", "/etc/jarvis/firewall-v6.rules",
         "/etc/jarvis/ssh-netze.rueckfall", "/etc/jarvis/dienst-netze.rueckfall",
         # TLS-Schluessel in Verwahrung von root (backend/broker/zert_kopie.py): neben dem
         # Hauptschluessel, auf ECHT ueber dessen Verweis auf der Datendisk
         "/etc/jarvis/tls.key", "/srv/jarvis/schluessel/tls.key",
         # ... und der Drop-in, der ihn per LoadCredential reicht (haertung_installieren.sh
         # schreibt ihn und vermerkt den Uebergang ueber die Kommandozeile unten)
         "/etc/systemd/system/jarvis.service.d/45-tls.conf",
         # ... und das Entfernen des Schluessels aus certs/, nachdem root ihn verwahrt
         "/opt/jarvis/certs/server.key",
         # Update mit Rueckweg (backend/broker/rueckweg.py, Broker-Start): Befehl und
         # AIDE-Ausnahme fuer die Ablage der Sicherungsstaende
         "/usr/local/sbin/jarvis-rueckweg", "/etc/aide/aide.conf.d/96_jarvis_rueckweg",
         # Signierschluessel der zentral verteilten Jira-Erweiterung (backend/broker/erweiterung.py)
         "/etc/jarvis/erweiterung-signatur.pem")
# Verzeichnisse, deren DATEIEN (eine Ebene, keine Unterordner) wie PFADE gelten: die
# Paketquelle schaltet Quellen ab, deren Namen sie nicht kennt (mirror.list,
# veeam.list …), und legt Sicherungen unter frei gewaehlten Namen an.
VERZEICHNISSE = ("/etc/apt/sources.list.d", "/etc/apt/jarvis-spiegel",
                 "/var/lib/jarvis-paketquelle", "/var/lib/jarvis-paketquelle/vorher",
                 # Stand und signiertes Paket der Jira-Erweiterung
                 "/var/lib/jarvis-erweiterung")
# Im (AIDE-ausgenommenen, root-eigenen 0700) Zustandsverzeichnis des Abgleichs
ZUSTAND_DIR = "/var/lib/jarvis-aide"
REGISTER = ZUSTAND_DIR + "/eigene.json"
SPERRE = ZUSTAND_DIR + "/.eigene.sperre"
# Je Datei so viele Uebergaenge und so lange: die taegliche Pruefung braucht
# nur die seit dem letzten uebernommenen Stand; ein liegengebliebener offener
# Abgleich soll aber auch nach Wochen noch erklaerbar sein.
MAX_JE_DATEI = 400
MAX_ALTER_S = 120 * 86400


def _p(pfad: str) -> Path:
    return Path(W + pfad) if W else Path(pfad)


def _norm(pfad) -> str | None:
    """Absoluter Systempfad (ohne Testwurzel), wenn er zum Register gehoert."""
    s = str(pfad)
    if W and s.startswith(W):
        s = s[len(W):]
    if s in PFADE:
        return s
    kopf, _, name = s.rpartition("/")
    return s if kopf in VERZEICHNISSE and name not in ("", ".", "..") else None


def gehoert(pfad) -> bool:
    """Fuehrt das Register diesen Pfad (fester Pfad oder Datei in VERZEICHNISSE)?"""
    return _norm(pfad) is not None


def _verzeichnis_dateien() -> list[str]:
    """Systempfade aller Dateien, die jetzt in VERZEICHNISSE liegen."""
    namen = []
    for v in VERZEICHNISSE:
        try:
            for e in os.scandir(_p(v)):
                if e.is_file(follow_symlinks=False):
                    namen.append(v + "/" + e.name)
        except OSError:
            pass
    return namen


def _darf() -> bool:
    return bool(W) or os.geteuid() == 0


# Befund Q14 (2026-12-14): ``stand()`` laeuft vor und nach JEDER broker.*-Op und liest
# dabei auch /opt/jarvis/certs/server.key – ein Ordner des Dienstes. Mit einer FIFO an
# der Stelle blieb ``open`` haengen (nach acht Aufrufen hingen alle Meta-Ops: 2FA,
# Freigaben), mit einem Verweis auf /dev/zero lief der Speicher voll. Deshalb: ohne
# Verweise, nur regulaere Dateien (das Geraet wird nie geoeffnet, erst O_PATH, dann
# ueber /proc/self/fd neu), Groesse gedeckelt.
MAX_GROESSE = 16 * 1024 * 1024
# Steht dort etwas, das keine regulaere Datei ist (Verweis, FIFO, Geraet, zu gross):
# ein Wert, den keine Pruefsumme von AIDE je trifft – erklaert wird damit nichts, und
# als "entfernt" gilt der Pfad auch nicht.
UNGEEIGNET = "ungeeignet"


def sha(pfad) -> str | None:
    """sha256 (hex) der Datei, None wenn sie nicht existiert/lesbar ist,
    ``UNGEEIGNET`` fuer alles ausser einer regulaeren Datei bis ``MAX_GROESSE``."""
    try:
        weg = os.open(pfad, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        st = os.fstat(weg)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_GROESSE:
            return UNGEEIGNET
        try:
            fd = os.open("/proc/self/fd/%d" % weg, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError:
            return None
        try:
            st2 = os.fstat(fd)
            if (st2.st_dev, st2.st_ino) != (st.st_dev, st.st_ino) or not stat.S_ISREG(st2.st_mode):
                return UNGEEIGNET
            h, gelesen = hashlib.sha256(), 0
            while True:
                stueck = os.read(fd, 1 << 20)
                if not stueck:
                    return h.hexdigest()
                gelesen += len(stueck)
                # bewusst zweimal gedeckelt: die Datei kann nach fstat noch wachsen
                if gelesen > MAX_GROESSE:
                    return UNGEEIGNET
                h.update(stueck)
        finally:
            os.close(fd)
    except OSError:
        return None
    finally:
        os.close(weg)


@contextmanager
def _sperre():
    _p(ZUSTAND_DIR).mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(_p(SPERRE), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def lesen() -> dict:
    try:
        d = json.loads(_p(REGISTER).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _schreiben(d: dict) -> None:
    ziel = _p(REGISTER)
    tmp = ziel.with_name(ziel.name + ".tmp.%d" % os.getpid())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, (json.dumps(d, indent=1, sort_keys=True) + "\n").encode("utf-8"))
    finally:
        os.close(fd)
    os.replace(tmp, ziel)


def vermerken(pfad, vorher: str | None, nachher: str | None) -> bool:
    """Einen Uebergang aufnehmen. True = aufgenommen. Wirft nie."""
    try:
        name = _norm(pfad)
        # Ein Uebergang von/zu UNGEEIGNET erklaerte sonst eine FIFO, die der Dienst
        # waehrend einer Op an die Stelle gelegt hat – nie vermerken
        if name is None or vorher == nachher or not _darf() or UNGEEIGNET in (vorher, nachher):
            return False
        jetzt = time.time()
        with _sperre():
            d = lesen()
            liste = [u for u in d.get(name, []) if isinstance(u, list) and len(u) == 3
                     and jetzt - float(u[2] or 0) <= MAX_ALTER_S]
            liste.append([vorher, nachher, jetzt])
            d[name] = liste[-MAX_JE_DATEI:]
            _schreiben(d)
        return True
    except Exception:  # noqa: BLE001 - nie die Broker-Op stoeren
        return False


@contextmanager
def schreibt(pfad):
    """Um genau eine Schreibstelle: Pruefsumme davor und danach, Uebergang
    vermerken. Fuer Pfade ausserhalb des Registers wirkungslos."""
    if _norm(pfad) is None:
        yield
        return
    vorher = sha(pfad)
    try:
        yield
    finally:
        vermerken(pfad, vorher, sha(pfad))


def stand() -> dict:
    """Pruefsummen aller Registerdateien (fuer eine Op, die mehrere Schreiber
    anstossen kann – auch Shell-Skripte wie firewall.sh)."""
    return {name: sha(_p(name)) for name in (*PFADE, *_verzeichnis_dateien())}


def stand_vermerken(vorher: dict) -> None:
    """Gegenstueck zu ``stand()`` nach der Op: jede geaenderte Datei vermerken."""
    try:
        vorher = dict(vorher or {})
        # NEU angelegte Dateien in VERZEICHNISSE stehen nicht in ``vorher``
        for name in _verzeichnis_dateien():
            vorher.setdefault(name, None)
        for name, alt in vorher.items():
            neu = sha(_p(name))
            if neu != alt:
                vermerken(_p(name), alt, neu)
    except Exception:  # noqa: BLE001
        pass


def aus_aide(wert: str | None) -> str | None:
    """AIDE druckt sha256 als base64 – in hex, oder None."""
    if not wert:
        return None
    try:
        roh = base64.b64decode(wert, validate=True)
    except (binascii.Error, ValueError):
        return None
    return roh.hex() if len(roh) == 32 else None


def erklaert(pfad: str, alt: str | None, neu: str | None) -> bool:
    """Fuehrt eine lueckenlose Kette vermerkter Uebergaenge von ``alt`` nach
    ``neu``? (``None`` = Datei existierte nicht.) Ohne Register: nie."""
    name = _norm(pfad)
    if name is None or alt == neu:
        return False
    kanten: dict = {}
    for u in lesen().get(name, []):
        if isinstance(u, list) and len(u) == 3:
            kanten.setdefault(u[0], set()).add(u[1])
    gesehen, offen = {alt}, [alt]
    while offen:
        knoten = offen.pop()
        for weiter in kanten.get(knoten, ()):
            if weiter == neu:
                return True
            if weiter not in gesehen:
                gesehen.add(weiter)
                offen.append(weiter)
    return False


def erklaert_entfernt(pfad: str) -> bool:
    """Gemeldet als ENTFERNT: endet der LETZTE vermerkte Uebergang mit "weg" und
    fehlt die Datei wirklich? (AIDE nennt fuer entfernte Dateien keine Pruefsumme,
    die Kette laesst sich also nur vom Ende her pruefen.)"""
    name = _norm(pfad)
    if name is None or sha(_p(name)) is not None:
        return False
    liste = [u for u in lesen().get(name, []) if isinstance(u, list) and len(u) == 3]
    return bool(liste) and liste[-1][1] is None


def main(argv: list[str]) -> int:
    """Kommandozeile fuer Shell-Schreiber (haertung_installieren.sh):

        eigene_dateien.py --sha PFAD              Pruefsumme oder "-"
        eigene_dateien.py --vermerken PFAD VORHER Uebergang VORHER ("-" = fehlte)
                                                  -> jetziger Stand vermerken

    Wirkt nur fuer Pfade des Registers und nur als root (bzw. mit Testwurzel);
    sonst still ohne Wirkung, Exit 0 – ein Shell-Skript soll daran nie scheitern."""
    # PFAD ist der Ort auf der Platte (mit Testwurzel schon davor) – ``_norm``
    # nimmt die Wurzel selbst ab; ein zweites ``_p`` fuehrte ins Leere.
    if len(argv) == 3 and argv[1] == "--sha":
        print(sha(argv[2]) or "-")
        return 0
    if len(argv) == 4 and argv[1] == "--vermerken":
        vorher = None if argv[3] in ("", "-") else argv[3]
        print("vermerkt" if vermerken(argv[2], vorher, sha(argv[2])) else "nichts")
        return 0
    print(main.__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
