#!/usr/bin/env python3
"""AIDE-Abgleich: Bericht der taeglichen Pruefung einteilen, neuen Stand nur
uebernehmen, wenn jede Aenderung erklaert ist.

WARUM (gemessen auf ECHT am 24.11.2026)
---------------------------------------
Debian laesst die taegliche Pruefung (``dailyaidecheck.service``) bereits als
``aide --update`` laufen: jede Nacht entstehen ein Bericht
(``/var/log/aide/aide.log``) UND ein neuer Stand (``aide.db.new``). Uebernommen
wird er nie (``COPYNEWDB=no``), und den Bericht liest niemand – ohne MTA geht
keine Mail hinaus. Nach jedem Update meldet AIDE deshalb dieselben Aenderungen
Tag fuer Tag weiter, bis jemand von Hand ``aideinit`` ruft. Genau das waere als
Automatik gefaehrlich: ein blindes Uebernehmen nach jedem Update nimmt einen
Einbruch in den Vergleichsstand mit auf und verwischt ihn.

DIESES MODUL teilt jeden Eintrag des Berichts ein:
  * erklaert durch ein Debian-Paket – die Pruefsumme der Datei ist die, die
    dpkg fuer sie fuehrt (``/var/lib/dpkg/info/*.md5sums``, Conffiles aus
    ``/var/lib/dpkg/status``), oder der Pfad steht in der Dateiliste eines
    Pakets (Verzeichnisse, Links);
  * erklaert durch den Jarvis-Stand – die Datei ist byteweise der Stand der
    root-eigenen, signiert geprueften Broker-Quelle
    (``/var/lib/jarvis-broker/quelle``, ``git verify-commit HEAD`` gegen
    ``/etc/jarvis/allowed_signers``); die root-eigene Broker-Kopie unter
    /usr/local/lib/jarvis-broker gegen den Commit IHRES ``STAND`` (sie wird nur
    bei einem Broker-Start erneuert), sofern dieser Commit in der Quelle liegt
    und signiert ist;
  * erklaert durch die Paketverwaltung selbst (ld.so.cache, initramfs, ...),
    aber NUR, wenn dpkg seit dem letzten Stand ueberhaupt gelaufen ist;
  * erklaert, weil sich nichts Inhaltliches geaendert hat (nur die ctime;
    Verzeichnis nur mit Inhaltszeit/Linkzahl – seine Eintraege stehen einzeln);
  * erklaert als Kopie: grub-Module (byteweise die Paketdatei) und die
    Chroot-Kopien von Postfix (``/var/spool/postfix/lib/libnss_*`` byteweise
    die Paketdatei, ``/var/spool/postfix/etc/<datei>`` byteweise die Datei
    unter ``/etc``, die AIDE selbst ueberwacht);
  * erklaert als Laufzeit von Postfix: NEUE Sockets, PID-Dateien, Sperre und
    Verzeichnisse genau nach den Mustern von Debians ``31_aide_postfix`` (dort
    als VarFile/VarDir gefuehrt: Eigentuemer und Rechte werden weiter erfasst),
    nur wenn das Paket postfix seit dem Stand installiert oder aktualisiert
    wurde. Bewusst KEINE Ausnahme in der AIDE-Konfiguration – die schaltete die
    Rechtepruefung dieser Dateien ab (DEV 25.11.2026, ``aide --path-check``);
  * erklaert als Startverweis ``/etc/rcN.d/[SK]NN<name>`` -> ``../init.d/<name>``,
    wenn das Startskript zu einem Paket gehoert und dpkg seit dem Stand lief
    (``update-rc.d`` im Paketskript, DEV 24.11.2026 nach ``apt install postfix``);
  * erklaert, weil Inhalt, Rechte und Eigentuemer gleich blieben (nur mtime/
    ctime/Inode – in Debians Regeln wird ``m`` nur zusammen mit den Pruefsummen
    erfasst, ein fehlendes ``H`` heisst also: gleicher Inhalt);
  * Jarvis-Code mit gruppenbeschreibbaren Rechten (umask 002 eines Pulls per
    ``sudo -u``), wenn der Inhalt der signierte Stand ist und die Gruppe
    niemanden ausser dem Dienstbenutzer enthaelt;
  * Dateien, die der Broker selbst unter /etc/jarvis schreibt, ueber eine
    lueckenlose Kette vermerkter Uebergaenge (backend/eigene_dateien.py);
  * Konten (passwd/group/shadow/gshadow), wenn seit dem Stand dpkg lief und nur
    gesperrte Systemkonten HINZUGEKOMMEN sind – gegen den Kontenstand, der mit
    dem Vergleichsstand festgehalten wurde;
  * die vom Dienst neu gebaute AI-Maus-Anwendung (vendor/ai-mouse/AiMouse.exe),
    NUR wenn im selben Bericht AI-Maus-Quelltext auf den signierten Stand
    wechselte – ihre Zwischenstaende legt der Bau gar nicht mehr unter
    /opt/jarvis ab (deploy/ai_mouse_build.sh);
  * Code-Schutz (Haertung D3, backend/broker/code_schutz.py): der Wechsel des
    Eigentuemers Dienst <-> root, wenn der Schalter seit dem letzten Stand
    umgelegt wurde und der Inhalt gleich blieb; und jede Datei der venv und des
    .NET-SDK der AI-Maus (vendor/dotnet, backend/broker/aimaus_sdk.py), deren
    Pruefsumme der Broker nach seinem eigenen Einspielen festgehalten hat;
  * Protokollrotation, Arbeitsordner der AIDE-Pruefung, Desktop-Zustand
    (wireplumber), das leere dynamicmaps.cf aus Postfix' Paketskript;
  * Laufzeit des Servers ohne Debian-Regel: Warteschlange von Postfix, Verlauf
    der Shell, gedrehtes Audit-Protokoll; die aus rules.d zusammengesetzten
    Audit-Regeln (nachgerechnet) und Einheiten, deren Text woertlich in einem
    signierten Skript steht;
  * ein VERMERKTER Eingriff (``backend/hand_aenderung.py``): Urheber, Zeit und
    Grund stehen fest, der Zustand ist genau der hinterlassene. Niemand muss ihn
    durchsehen. Betrifft er Zugang oder Pruefung, geht EINE Zeile je Eingriff
    zur Kenntnis hinaus (nie still), ohne dass etwas zu tun waere;
  * nicht erklaert – alles andere.

Was uebrig bleibt, sieht sich vor jeder Mail die KI-Pruefung an
(``backend/aide_ki.py``). Freigeben darf sie nur Unkritisches
(``aide_ki.darf_freigeben``, gemessen von root); alles andere geht mit ihrer
Einschaetzung an den Administrator. Antwortet sie nicht, geht die Mail ohne sie
hinaus (``nachfassen``).

Auf einem ENTWICKLUNGSSERVER (``QUELLE=lokal`` in /etc/jarvis/broker.conf) ist
Jarvis-Code, der vom signierten Stand abweicht, der Normalfall: noch nicht
eingecheckter Arbeitsstand. Er bleibt "nicht erklaert" (Durchsicht, Zahnrad,
keine Uebernahme), loest aber KEINE Mail aus (``_arbeitsstand``).

Sind ALLE erklaert, wird ``aide.db.new`` zum neuen Stand. Sonst bleibt der alte
stehen, der Zustand heisst "offen", und ein Administrator sieht die Liste in der
Oberflaeche und kann sie nach Durchsicht uebernehmen (``uebernehmen``, mit
Kennung: es wird genau die Fassung uebernommen, die er gesehen hat). Die
Ueberwachung (B13) meldet einen offenen Abgleich als Warnung.

⚠ ALS ROOT WIRD IN /opt/jarvis KEIN git AUFGERUFEN. ``.git/config`` gehoert dem
  Dienstbenutzer (``core.fsmonitor`` waere ein Weg zu root), und schon ein
  lesendes ``git status`` schreibt ``.git/index`` als root – danach scheitert
  jedes Update des Dienstbenutzers. Am 24.11.2026 auf ECHT bei der Messung zu
  diesem Modul genau so passiert. Verglichen wird deshalb mit dem Baum der
  root-eigenen Broker-Quelle.

⚠ GRENZE: ohne Code-Schutz gehoert das venv unter /opt/jarvis/venv dem
  Dienstbenutzer, seine RECORD-Dateien auch. Eine Erklaerung daraus waere eine,
  die ein kompromittierter Dienstbenutzer selbst schreiben kann –
  venv-Aenderungen bleiben dann bewusst "nicht erklaert". Mit Code-Schutz gilt
  die root-eigene Pruefsummenliste des Brokers, nie die RECORD-Dateien.

Laeuft als root aus der root-eigenen Broker-Kopie mit dem System-Python, nur
Standardbibliothek (Befund K1):
  * ``--nach-pruefung``: als ``ExecStartPost=+`` von ``dailyaidecheck.service``
    (deploy/security/system_haertung.sh)
  * ``--zeigen``: Zustand als JSON
  * ``--nachfassen``: Frist der KI-Pruefung abgelaufen (Zeitgeber aus ``_frist_stellen``)
  * die Broker-Ops ``aide_status``, ``aide_pruefen``, ``aide_uebernehmen``,
    ``aide_ki_urteil``
"""

from __future__ import annotations

import fcntl
import gzip
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

# Testwurzel (nur Waechter): alle Dateizugriffe laufen dann unter ihr, und der
# erwartete Eigentuemer der Broker-Quelle ist der aufrufende Benutzer.
W = os.environ.get("JARVIS_AIDE_WURZEL", "")

BERICHT = "/var/log/aide/aide.log"
DB = "/var/lib/aide/aide.db"
DB_NEU = "/var/lib/aide/aide.db.new"
ZUSTAND_DIR = "/var/lib/jarvis-aide"
# Die Sicherung des alten Stands liegt im (AIDE-ausgenommenen) Zustandsverzeichnis:
# unter /var/lib/aide machte sie jede folgende Pruefung "offen" (DEV 24.11.2026,
# der einzige nicht erklaerte Eintrag nach einer Uebernahme).
DB_VORHER = ZUSTAND_DIR + "/aide.db.vorher"
ZUSTAND = ZUSTAND_DIR + "/abgleich.json"
BASIS = ZUSTAND_DIR + "/basis.json.gz"
SPERRE = ZUSTAND_DIR + "/.sperre"
# Quelle des Broker-Codes: "lokal" heisst Entwicklungsserver (broker_installieren.sh)
BROKER_KONF = "/etc/jarvis/broker.conf"
# Was zuletzt per Mail gemeldet wurde (Abdruecke bzw. Fehlergrund)
GEMELDET = ZUSTAND_DIR + "/gemeldet.json"
# Schalter "Integritaetspruefung aktiv": AIDE_PRUEFUNG=an|aus in broker.conf,
# wer/wann zuletzt geschaltet hat im (AIDE-ausgenommenen) Zustandsverzeichnis
SCHALTER = ZUSTAND_DIR + "/schalter.json"
ZEITGEBER = "dailyaidecheck.timer"
ZEITGEBER_LINK = "/etc/systemd/system/timers.target.wants/" + ZEITGEBER
KI_NAME = "KI-Prüfung"   # steht als "uebernommen von" in der Oberflaeche
# Urteile der KI-Pruefung je Abdruck, bis zur naechsten Uebernahme
KI_URTEILE = ZUSTAND_DIR + "/ki.json"
# Einzeln uebernommene Eintraege: Abdruck -> Zustand der Datei beim Uebernehmen
ANGENOMMEN = ZUSTAND_DIR + "/angenommen.json"
ANGENOMMEN_MAX = 5000
# Kontenstand zum geprueften Bericht; wird bei der Uebernahme Teil der Basis
KONTEN_KANDIDAT = ZUSTAND_DIR + "/konten.kandidat.json"
KONTEN_DATEIEN = ("/etc/passwd", "/etc/group", "/etc/shadow", "/etc/gshadow")
# Shells, mit denen ein neu angelegtes Konto als "kein Anmeldekonto" gilt
_OHNE_ANMELDUNG = ("/usr/sbin/nologin", "/sbin/nologin", "/bin/false", "/usr/bin/false")
DPKG_INFO = "/var/lib/dpkg/info"
DPKG_STATUS = "/var/lib/dpkg/status"
APT_HISTORY = ("/var/log/apt/history.log", "/var/log/apt/history.log.1.gz")
QUELLE = "/var/lib/jarvis-broker/quelle"
SIGNERS = "/etc/jarvis/allowed_signers"
# Installierter Stand: aus den DATEIEN in .git gelesen, nie per git (K1)
JARVIS_GIT = "/opt/jarvis/.git"
# Stellt die Quelle auf einen Commit (--nur-quelle), aus der root-eigenen Broker-Kopie
INSTALLER = "/usr/local/lib/jarvis-broker/deploy/security/broker_installieren.sh"
SSH_KEYGEN = "/usr/bin/ssh-keygen"
GIT = "/usr/bin/git"
PRUEF_UNIT = "dailyaidecheck.service"
# Andere AIDE-Laeufe, neben denen keine Pruefung startet (Speicher, siehe unten)
AIDE_UNITS = (PRUEF_UNIT, "aideinit-haertung.service")
# Code-Baeume, deren Dateien gegen den Baum der Broker-Quelle verglichen werden
CODE_BAEUME = ("/opt/jarvis/", "/usr/local/lib/jarvis-broker/", QUELLE + "/")
# So viele nicht erklaerte Eintraege stehen im Zustand (die Zahl immer ganz)
OFFEN_MAX = 500
# Eine AIDE-Pruefung brauchte auf ECHT bis 7,6 GB (24.11.2026, 16 GB RAM, ohne
# Swap seit D5). Darunter startet der Knopf keine Pruefung.
MIN_FREI_KB = 8 * 1024 * 1024

# Dateien, die die Paketverwaltung beim Einspielen selbst erzeugt (Trigger,
# Caches, initramfs). Erklaert nur, wenn dpkg seit dem letzten Stand lief.
_PAKETVERWALTUNG = re.compile(
    r"^(?:/etc/ld\.so\.cache$|/var/cache/ldconfig/|/usr/share/info/dir(?:\.old)?$"
    r"|/var/lib/dpkg/|/var/cache/debconf/|/var/lib/ucf/|/var/cache/man/"
    r"|/boot/initrd\.img-[^/]+$|/(?:usr/)?lib/modules/[^/]+/modules\.[^/]+$"
    r"|/var/lib/initramfs-tools/|/var/log/apt/|/var/lib/apt/|/var/cache/apt/"
    r"|/etc/alternatives/|/var/lib/dpkg/alternatives/|/etc/ssl/certs/"
    r"|/usr/share/mime/|/usr/share/glib-2\.0/schemas/gschemas\.compiled$"
    r"|/usr/share/icons/[^/]+/icon-theme\.cache$|/usr/lib/[^/]+/gdk-pixbuf-2\.0/[^/]+/loaders\.cache$"
    r"|/usr/lib/[^/]+/gio/modules/giomodule\.cache$|/var/lib/systemd/deb-systemd-"
    r"|/etc/systemd/system/[^/]+\.wants/|/var/lib/polkit-1/|/usr/share/applications/mimeinfo\.cache$"
    r"|/var/lib/dbus/|/etc/fonts/|/var/cache/fontconfig/)")
_PYC = re.compile(r"^(?P<dir>.*)/__pycache__/(?P<name>[^/]+?)\.cpython-\d+(?:\.opt-\d)?\.pyc$")
_ABSCHNITT = re.compile(r"^(Added|Removed|Changed) entries:\s*$")
_ARTEN = {"Added": "neu", "Removed": "entfernt", "Changed": "geaendert"}
_SUMME = re.compile(r"^\s+(Added|Removed|Changed) entries:\s+(\d+)\s*$")
_DETAIL_KOPF = re.compile(r"^(?:File|Directory|Link|Socket|FIFO|Block device|Character device|Door|Port): (/.*)$")
_DETAIL_MERKMAL = re.compile(r"^ ([A-Za-z0-9]+)\s*: (.*)$")
_DETAIL_WEITER = re.compile(r"^ {5,}(\S*)\s*\|\s*(\S*)\s*$")


def _p(pfad: str) -> Path:
    return Path(W + pfad) if W else Path(pfad)


def _jetzt() -> float:
    return time.time()


def _protokoll(text: str) -> None:
    """Eine Zeile ins Journal (Kennung jarvis-aide) – im Testmodus nur stdout."""
    print(text, flush=True)
    if W:
        return
    try:
        subprocess.run(["logger", "-t", "jarvis-aide", "-p", "daemon.notice", text],
                       timeout=10, check=False)
    except Exception:  # noqa: BLE001
        pass


# ── Bericht ──────────────────────────────────────────────────────────────────

def _zeitstempel(text: str) -> float | None:
    """``2026-11-24 02:45:59 +0100 (AIDE 0.19.1)`` -> Epoche."""
    m = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) ([+-]\d{4})", text.strip())
    if not m:
        return None
    try:
        return _epoche(m.group(1), m.group(2))
    except (ValueError, OverflowError):
        return None


def _epoche(lokal: str, versatz: str) -> float:
    """Ortszeit mit ausdruecklichem Versatz -> Epoche (unabhaengig von der TZ
    des Prozesses: ``time.mktime`` wuerde sie anwenden)."""
    import calendar
    t = calendar.timegm(time.strptime(lokal, "%Y-%m-%d %H:%M:%S"))
    vz = 1 if versatz[0] == "+" else -1
    return t - vz * (int(versatz[1:3]) * 3600 + int(versatz[3:5]) * 60)


def bericht_lesen(text: str) -> dict:
    """Eintraege eines AIDE-Berichts (``aide --update``/``--check``).

    ``vollstaendig`` nur mit End-Zeile UND wenn die Zahl der gelesenen
    Eintraege je Art der Zusammenfassung entspricht – ein abgeschnittener oder
    anders aufgebauter Bericht darf nie als "nichts gefunden" gelten.
    """
    erg = {"start": None, "ende": None, "eintraege": [], "summe": {}, "vollstaendig": False,
           "ohne_aenderung": False, "sha256": {}}
    abschnitt = None
    # Detailangaben: "File: /pfad", darunter " SHA256    : alt | neu" und
    # Fortsetzungszeilen (base64 ueber zwei Zeilen umbrochen, ECHT 25.11.2026)
    # EINE Bedingung fuer "wir sind in den Detailangaben": gesetzt von der
    # Kopfzeile "Detailed information", beendet von "The attributes of the"
    # (danach stehen die Pruefsummen von aide.db) und vom Ende.
    in_details, detail, sha_teile, in_sha = False, None, None, False
    for zeile in text.splitlines():
        md = _DETAIL_KOPF.match(zeile) if in_details else None
        if md:
            detail, in_sha = md.group(1), False
            continue
        if in_details and detail is not None:
            ma = _DETAIL_MERKMAL.match(zeile)
            if ma:
                in_sha = ma.group(1) == "SHA256"
                if in_sha:
                    sha_teile = erg["sha256"].setdefault(detail, ["", ""])
                    links, _, rechts = ma.group(2).partition("|")
                    sha_teile[0] += links.strip()
                    sha_teile[1] += rechts.strip()
                continue
            mf = _DETAIL_WEITER.match(zeile)
            if in_sha and mf:
                sha_teile[0] += mf.group(1).strip()
                sha_teile[1] += mf.group(2).strip()
                continue
            in_sha = False
        if zeile.startswith("Start timestamp:"):
            erg["start"] = _zeitstempel(zeile.split(":", 1)[1])
            continue
        if zeile.startswith("End timestamp:"):
            erg["ende"] = _zeitstempel(zeile.split(":", 1)[1])
            abschnitt, in_details = None, False
            continue
        m = _SUMME.match(zeile)
        if m:
            erg["summe"][_ARTEN[m.group(1)]] = int(m.group(2))
            continue
        m = _ABSCHNITT.match(zeile)
        if m:
            abschnitt = _ARTEN[m.group(1)]
            continue
        if zeile.startswith(("Detailed information", "The attributes of the")):
            # "File: /..." und " Linkname : /ziel" tragen ": /" und zaehlten
            # sonst als Eintrag; nach den Datenbank-Attributen gehoeren
            # SHA256-Zeilen zu aide.db, nicht zur letzten Datei.
            abschnitt = None
            in_details = zeile.startswith("Detailed information")
            continue
        if "AIDE found NO differences" in zeile:
            erg["ohne_aenderung"] = True
        if abschnitt and ": /" in zeile:
            attrs, pfad = zeile.split(": ", 1)
            erg["eintraege"].append({"art": abschnitt, "attrs": attrs.rstrip(), "pfad": pfad})
    gezaehlt = {a: 0 for a in _ARTEN.values()}
    for e in erg["eintraege"]:
        gezaehlt[e["art"]] += 1
    passt = all(gezaehlt[a] == erg["summe"].get(a, 0) for a in gezaehlt)
    erg["vollstaendig"] = erg["ende"] is not None and (passt or (erg["ohne_aenderung"] and not erg["eintraege"]))
    return erg


def _merkmale(attrs: str) -> tuple[str, set, bool]:
    """(Typ, geaenderte Merkmale, Groesse geaendert) aus ``f >b... mc..H.. .``."""
    typ = attrs[:1]
    rest = attrs[1:]
    return typ, {c for c in rest if c.isalpha()}, (">" in rest or "<" in rest)


def _inhalt_verglichen(attrs: str) -> bool:
    """Hat AIDE die Pruefsumme verglichen und gleich gefunden? Stelle 13 der
    Merkmale (``YlZbpugamcinHAXSE``): "." gleich, "H" anders, " " nicht geprueft."""
    return attrs[12:13] == "." and attrs[2:3] == "="


# ── Wissen ueber das System ──────────────────────────────────────────────────

def _md5_datei(pfad: Path) -> str | None:
    try:
        h = hashlib.md5(usedforsecurity=False)  # dpkg fuehrt md5, verglichen wird damit
        with open(pfad, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        return h.hexdigest()
    except OSError:
        return None


def _sha256_datei(pfad: Path) -> str | None:
    try:
        h = hashlib.sha256()
        with open(pfad, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        return h.hexdigest()
    except OSError:
        return None


def _git_blob(pfad: Path) -> str | None:
    try:
        daten = pfad.read_bytes()
    except OSError:
        return None
    return hashlib.sha1(b"blob %d\0" % len(daten) + daten, usedforsecurity=False).hexdigest()  # git-Blob-Kennung


def dpkg_laden() -> dict:
    """Pruefsummen, Dateilisten, Conffiles und Versionen aus der dpkg-Datenbank."""
    md5, liste, conff, versionen, liste_n = {}, {}, {}, {}, {}
    info = _p(DPKG_INFO)
    for f in sorted(info.glob("*.md5sums")):
        paket = f.name[:-len(".md5sums")].split(":")[0]
        try:
            for z in f.read_text(errors="replace").splitlines():
                teile = z.split("  ", 1)
                if len(teile) == 2:
                    md5["/" + teile[1]] = (teile[0], paket)
        except OSError:
            continue
    for f in sorted(info.glob("*.list")):
        paket = f.name[:-len(".list")].split(":")[0]
        try:
            for z in f.read_text(errors="replace").splitlines():
                if z.startswith("/"):
                    liste.setdefault(z, paket)
                    liste_n[z] = liste_n.get(z, 0) + 1
        except OSError:
            continue
    try:
        status = _p(DPKG_STATUS).read_text(errors="replace")
    except OSError:
        status = ""
    for block in status.split("\n\n"):
        name = ver = ""
        installiert = False
        in_conf = False
        for z in block.splitlines():
            if z.startswith("Package: "):
                name = z[9:].strip()
            elif z.startswith("Version: "):
                ver = z[9:].strip()
            elif z.startswith("Status: "):
                installiert = z.strip().endswith(" installed")
            elif z.startswith("Conffiles:"):
                in_conf = True
            elif in_conf and z.startswith(" /"):
                teile = z.split()
                if len(teile) >= 2 and "obsolete" not in teile[2:]:
                    conff[teile[0]] = (teile[1], name)
            elif not z.startswith(" "):
                in_conf = False
        if name and installiert:
            versionen[name] = ver
    return {"md5": md5, "liste": liste, "conff": conff, "versionen": versionen, "liste_n": liste_n}


def _root_privat(pfad: Path, maske: int) -> bool:
    """Gewoehnliche Datei/Verzeichnis (kein Link), Eigentuemer root (im
    Testmodus der Aufrufer), keine Rechtebits aus ``maske``."""
    try:
        st = os.lstat(pfad)
    except OSError:
        return False
    eigner = os.getuid() if W else 0
    import stat as _st
    return not _st.S_ISLNK(st.st_mode) and st.st_uid == eigner and (st.st_mode & maske) == 0


def _git(args: list[str], timeout: int = 60) -> subprocess.CompletedProcess:
    umg = {"PATH": "/usr/bin:/bin", "HOME": "/root" if not W else os.environ.get("HOME", "/tmp"),
           "GIT_CONFIG_NOSYSTEM": "1", "LANG": "C", "LC_ALL": "C", "GIT_TERMINAL_PROMPT": "0"}
    return subprocess.run([GIT if not W else "git", "-C", str(_p(QUELLE))] + args,
                          capture_output=True, timeout=timeout, env=umg)


def baum_laden() -> tuple[dict | None, str]:
    """{relativer Pfad: Blob} des signiert geprueften Stands der Broker-Quelle.

    ``None`` mit Grund, wenn die Quelle fehlt, nicht root-eigen ist oder ihre
    Spitze nicht mit einem zugelassenen Schluessel signiert ist – dann erklaert
    der Jarvis-Stand nichts (fail-closed)."""
    q = _p(QUELLE)
    _AUSFUEHRBAR.clear()
    if not (q / ".git").is_dir():
        return None, "keine Broker-Quelle"
    for teil in (q, q / ".git", q / ".git" / "config"):
        if not _root_privat(teil, 0o022):
            return None, "Broker-Quelle nicht root-eigen oder fremd beschreibbar: %s" % teil.name
    signers = _p(SIGNERS)
    if not _root_privat(signers, 0o022):
        return None, "kein Signatur-Anker"
    if not _signiert(signers, "HEAD"):
        return None, "Spitze der Broker-Quelle nicht signiert geprueft"
    gelesen = _baum_lesen("HEAD")
    if gelesen is None:
        return None, "Baum der Broker-Quelle nicht lesbar"
    baum, ausfuehrbar = gelesen
    _AUSFUEHRBAR.update(ausfuehrbar)
    kopf = _git(["rev-parse", "HEAD"])
    return baum, (kopf.stdout.decode().strip()[:12] if kopf.returncode == 0 else "")


def _signiert(signers: Path, rev: str) -> bool:
    """Ist der Commit ``rev`` der Broker-Quelle mit einem zugelassenen Schluessel signiert?"""
    r = _git(["-c", "gpg.ssh.allowedSignersFile=" + str(signers),
              "-c", "gpg.ssh.program=" + (SSH_KEYGEN if not W else "ssh-keygen"),
              "verify-commit", rev])
    return r.returncode == 0


def _baum_lesen(rev: str) -> tuple[dict, set] | None:
    """({relativer Pfad: Blob}, {ausfuehrbare Pfade}) des Commits ``rev`` – oder None."""
    r = _git(["ls-tree", "-r", "-z", rev])
    if r.returncode != 0:
        return None
    baum, ausfuehrbar = {}, set()
    for eintrag in r.stdout.split(b"\0"):
        if b"\t" not in eintrag:
            continue
        kopf, pfad = eintrag.split(b"\t", 1)
        teile = kopf.split()
        if len(teile) == 3 and teile[1] == b"blob":
            baum[pfad.decode("utf-8", "replace")] = teile[2].decode()
            if teile[0] == b"100755":
                ausfuehrbar.add(pfad.decode("utf-8", "replace"))
    return baum, ausfuehrbar


# Die root-eigene Broker-Kopie (ECHT 28.11.2026: 6 von 24 "nicht erklaert").
# Sie wird NUR bei einem Broker-Start neu installiert; ein Update, das keine
# Broker-Pfade beruehrt, laesst sie bewusst auf ihrem Commit stehen. Bis dahin
# wurde sie gegen den INSTALLIERTEN Commit von /opt/jarvis verglichen – jede
# Datei, die sich zwischen beiden Commits geaendert hatte, stand dann als
# "weicht ab" da, obwohl sie byteweise ihr eigener, signierter Stand war
# (gemessen: main.py, server_texte.json, claude_subagent – alle gleich 0bf8bbba).
# Verglichen wird sie deshalb mit dem Commit, den ihr STAND nennt – aber nur,
# wenn dieser Commit in der Quelle liegt und SIGNIERT ist. Sonst bleibt es
# beim Vergleich mit der Spitze (fail-closed: nichts zusaetzlich erklaert).
KOPIE = "/usr/local/lib/jarvis-broker"


def kopie_baum_laden(baum_info: str) -> dict:
    """Signierter Baum des Commits aus dem STAND der Broker-Kopie.

    {"baum", "ausfuehrbar", "info"} bei Erfolg, sonst {"grund"} – und {} wenn
    der STAND keinen eigenen Commit traegt oder es derselbe wie die Spitze ist
    (dann gilt ohnehin der Baum der Quelle)."""
    try:
        stand = json.loads(_p(KOPIE + "/STAND").read_text())
        commit = str(stand.get("commit") or "") if isinstance(stand, dict) else ""
    except (OSError, ValueError):
        return {}
    if not commit or commit[:12] == baum_info:
        return {}
    if not _SHA.match(commit):
        return {"grund": "STAND der Broker-Kopie nennt keinen gueltigen Commit"}
    if not _signiert(_p(SIGNERS), commit):
        return {"grund": "Commit der Broker-Kopie %s nicht signiert geprueft" % commit[:12]}
    gelesen = _baum_lesen(commit)
    if gelesen is None:
        return {"grund": "Baum des Commits der Broker-Kopie %s nicht lesbar" % commit[:12]}
    return {"baum": gelesen[0], "ausfuehrbar": gelesen[1], "info": commit[:12]}


def _baum_fuer(pfad: str, k: dict) -> tuple[dict | None, str]:
    """(Baum, Kennung), gegen den ``pfad`` verglichen wird: die Broker-Kopie gegen
    ihren eigenen signierten Commit, alles andere gegen die Spitze der Quelle."""
    kb = k.get("kopie") or {}
    if pfad.startswith(KOPIE + "/") and kb.get("baum") is not None:
        return kb["baum"], kb["info"]
    return k.get("baum"), k.get("baum_info", "")


_APT_PAKETE = re.compile(r"^(?:Install|Upgrade|Remove|Purge|Reinstall|Downgrade): (.*)$", re.M)
_APT_NAME = re.compile(r"([a-z0-9][a-z0-9+.\-]+)(?::[a-z0-9_\-]+)? \(")


def _dpkg_laeufe() -> list[tuple[float, float]]:
    """(Start, Ende) jedes Blocks in apt/history.log (auch der rotierten Datei)."""
    return [(s, e) for s, e, _ in _apt_bloecke()]


def _apt_bloecke() -> list[tuple[float, float, set]]:
    """(Start, Ende, angefasste Pakete) je Block in apt/history.log."""
    laeufe = []
    for pfad in APT_HISTORY:
        try:
            if pfad.endswith(".gz"):
                with gzip.open(_p(pfad), "rt", errors="replace") as f:
                    text = f.read()
            else:
                text = _p(pfad).read_text(errors="replace")
        except OSError:
            continue
        for block in re.split(r"\n\s*\n", text):
            s = re.search(r"^Start-Date: (.+)$", block, re.M)
            e = re.search(r"^End-Date: (.+)$", block, re.M)
            if not s:
                continue
            try:
                st = time.mktime(time.strptime(" ".join(s.group(1).split()), "%Y-%m-%d %H:%M:%S"))
                en = time.mktime(time.strptime(" ".join(e.group(1).split()), "%Y-%m-%d %H:%M:%S")) if e else st
            except ValueError:
                continue
            pakete = set()
            for zeile in _APT_PAKETE.findall(block):
                pakete.update(_APT_NAME.findall(zeile))
            laeufe.append((st, en, pakete))
    return laeufe


def basis_lesen() -> dict | None:
    try:
        with gzip.open(_p(BASIS), "rt", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def basis_schreiben(dp: dict, zeit: float, konten: dict | None = None) -> None:
    """Paketstand zum Zeitpunkt des uebernommenen Stands – damit laesst sich
    beim naechsten Mal ein ENTFERNTER Pfad einem aktualisierten Paket zuordnen
    (dpkg kennt entfernte Dateien danach nicht mehr)."""
    ziel = _p(BASIS)
    ziel.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = ziel.with_name(ziel.name + ".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        json.dump({"zeit": zeit, "versionen": dp["versionen"], "pfade": dp["liste"], "konten": konten}, f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, ziel)


# Version eines Pakets, das NACH dem Pruefbeginn angefasst wurde: sein Stand zur
# Pruefung ist unbekannt, sicher ist nur, dass er sich seitdem geaendert hat.
STAND_NACH_PRUEFUNG = "?nach-pruefung"


def basis_zur_pruefung(dp: dict, start: float, alt: dict | None) -> dict:
    """Paketstand, der zum Pruefbeginn ``start`` gehoert, aus dem HEUTIGEN.

    Die Basis steht mit dem Zeitpunkt der Pruefung neben dem uebernommenen
    Stand, gelesen wird dpkg aber erst bei der Uebernahme. Lief apt dazwischen,
    behauptete die Basis den neuen Paketstand schon fuer die Pruefung (ECHT
    01.12.2026: Pruefung 02:41, libreoffice 26.8 um 06:34, Uebernahme 07:08) –
    die mit dem Update entfernten Dateien standen im uebernommenen Stand, aber in
    keinem Paket der Basis, und das Paket galt als unveraendert: 140 entfernte
    Dateien "keinem aktualisierten Paket zuzuordnen".
    Jedes Paket aus einem apt-Lauf, der nach ``start`` endete, gilt deshalb als
    geaendert (Version ``STAND_NACH_PRUEFUNG``), und seine Dateien aus der
    bisherigen Basis bleiben zugeordnet – die alte Dateiliste kennt dpkg nicht mehr."""
    spaeter = set()
    for _s, ende, pakete in _apt_bloecke():
        if ende >= start:
            spaeter |= pakete
    if not spaeter:
        return dp
    versionen = dict(dp["versionen"])
    for paket in spaeter:
        versionen[paket] = STAND_NACH_PRUEFUNG
    pfade = dict(dp["liste"])
    for pfad, paket in ((alt or {}).get("pfade") or {}).items():
        if paket in spaeter:
            pfade.setdefault(pfad, paket)
    return dict(dp, versionen=versionen, liste=pfade)


# Ausfuehrbare Dateien des signierten Stands (Modus 100755), gefuellt von baum_laden
_AUSFUEHRBAR: set = set()

_SHA = re.compile(r"^[0-9a-f]{40}$")
_REF = re.compile(r"^ref: (refs/heads/[A-Za-z0-9._/-]{1,200})$")


def _klein_lesen(pfad: Path, grenze: int = 4 << 20) -> str | None:
    """Gewoehnliche Datei ohne Link am Ende, hoechstens ``grenze`` Bytes."""
    import stat as _st
    try:
        fd = os.open(pfad, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not _st.S_ISREG(st.st_mode) or st.st_size > grenze:
            return None
        return os.read(fd, grenze).decode("ascii", "replace")
    finally:
        os.close(fd)


def installierter_stand() -> str | None:
    """Commit, der unter /opt/jarvis installiert ist – oder None.

    ⚠ OHNE git: ``.git`` gehoert dem Dienstbenutzer, ein git-Aufruf als root
    darin waere ein Weg zu root (Befund K1, Kopf dieser Datei). Gelesen werden
    nur HEAD, die Ref-Datei bzw. packed-refs, und angenommen wird nur eine
    Kennung aus 40 Hex-Zeichen – ein umgebogener Verweis kann damit nichts
    preisgeben, hoechstens auf einen anderen Commit zeigen, und der muss dann
    selbst signiert sein, um etwas zu erklaeren."""
    g = _p(JARVIS_GIT)
    try:
        if os.path.islink(g) or not g.is_dir():
            return None
    except OSError:
        return None
    head = (_klein_lesen(g / "HEAD", 4096) or "").strip()
    if _SHA.match(head):
        return head
    m = _REF.match(head)
    if not m or ".." in m.group(1):
        return None
    ref = m.group(1)
    wert = (_klein_lesen(g / ref, 4096) or "").strip()
    if _SHA.match(wert):
        return wert
    for zeile in (_klein_lesen(g / "packed-refs") or "").splitlines():
        teile = zeile.strip().split(" ")
        if len(teile) == 2 and teile[1] == ref and _SHA.match(teile[0]):
            return teile[0]
    return None


def quelle_nachziehen() -> dict:
    """Stellt die signierte Quelle auf den INSTALLIERTEN Commit, bevor eingeteilt wird.

    WARUM (2026-11-25): bis dahin zog nur ein Broker-Start die Quelle nach. Ein
    Update ohne Broker-Pfad (Update-Pille, Auto-Update, Pull von Hand) liess sie
    auf dem alten Commit stehen, und jede Datei des neuen erschien in der Nacht
    als "nicht erklaert" (ECHT nach eaa8e036, DEV nach jedem c+p). Verglichen
    wird gegen den installierten Commit, nicht gegen die Spitze von master:
    ein Server, der hinterherhinkt, ist kein Befund.

    Der Installer prueft die Signatur selbst; scheitert er, bleibt es beim
    fail-closed-Verhalten von ``baum_laden`` (nichts erklaert, Grund genannt)."""
    soll = installierter_stand()
    if not soll:
        return {"ok": False, "grund": "installierter Stand nicht lesbar"}
    ist = ""
    if (_p(QUELLE) / ".git").is_dir():
        r = _git(["rev-parse", "HEAD"])
        ist = r.stdout.decode().strip() if r.returncode == 0 else ""
    if ist == soll:
        return {"ok": True, "stand": soll[:12], "nachgezogen": False}
    inst = _p(INSTALLER)
    if not _root_privat(inst, 0o022):
        return {"ok": False, "grund": "Installer fehlt oder ist nicht root-eigen", "stand": soll[:12]}
    umg = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C", "LC_ALL": "C"}
    if W:
        umg = dict(os.environ, LANG="C", LC_ALL="C")
    try:
        r = subprocess.run(["/bin/bash", str(inst), "--nur-quelle", soll], capture_output=True,
                           timeout=180, env=umg)
    except (OSError, subprocess.TimeoutExpired) as ex:
        return {"ok": False, "grund": "Installer: %s" % ex, "stand": soll[:12]}
    if r.returncode != 0:
        letzte = ((r.stderr or r.stdout).decode("utf-8", "replace").strip().splitlines() or ["?"])[-1]
        return {"ok": False, "grund": letzte[:200], "stand": soll[:12]}
    return {"ok": True, "stand": soll[:12], "nachgezogen": True, "von": ist[:12]}


# Stand von logrotate: je Protokoll der Zeitpunkt der letzten Rotation
LOGROTATE_STATUS = "/var/lib/logrotate/status"
_LOGROTATE_ZEILE = re.compile(r'^"(/var/log/[^"]+)"\s+(\d{4})-(\d{1,2})-(\d{1,2})-(\d{1,2}):(\d{1,2}):(\d{1,2})\s*$')


def logrotate_laden() -> dict:
    """{protokoll: rotiert_um (Epoche)} aus dem Status von logrotate – nur
    Protokolle unter /var/log. Die Datei gehoert root und wird nur von
    logrotate geschrieben; fehlt oder ist sie fremd beschreibbar: leer."""
    import stat as _st
    pfad = _p(LOGROTATE_STATUS)
    try:
        st = os.lstat(pfad)
        if not _st.S_ISREG(st.st_mode) or not _root_konto(st.st_uid) or st.st_mode & 0o022:
            return {}
        zeilen = pfad.read_text(errors="replace").splitlines()
    except OSError:
        return {}
    aus = {}
    for z in zeilen:
        m = _LOGROTATE_ZEILE.match(z)
        if m is None or "/../" in m.group(1) + "/":
            continue
        try:
            aus[m.group(1)] = time.mktime(tuple(int(x) for x in m.groups()[1:]) + (0, 0, -1))
        except (OverflowError, ValueError):
            continue
    return aus


# Info-Dokumente im Portal (backend/info_files.py): ein Administrator laedt sie
# hoch, der Dienst schreibt sie nach /opt/jarvis/frontend_info_files. Nicht im
# Git-Stand, also meldete jedes neue Handbuch einen Fund (ECHT 01.12.2026:
# Benutzerhandbuch.20261130.pdf, hochgeladen vom Betreiber im Portal).
# Erklaert wird ein Dokument nur mit einem Beleg im Journal: dem Ereignis des
# Sicherheitsprotokolls (Kennung jarvis-security), das der Dienst selbst nach
# dem erfolgreichen Hochladen schreibt. Das Journal kann der Dienstbenutzer
# nicht aendern; Einheit und UID setzt journald, nicht der Absender.
# GRENZE: wer Code IM Dienst ausfuehrt, kann ein solches Ereignis faelschen –
# eine Datei, die per scp/Shell in den Ordner kommt, bleibt ein Fund.
INFO_ORDNER = "/opt/jarvis/frontend_info_files"
JOURNALCTL = "/usr/bin/journalctl"
DIENST_EINHEIT = "jarvis.service"
_INFO_VORGANG = "portal/infodokument_hochgeladen: "
# Hochladen schreibt erst die Datei, dann das Ereignis: die Datei ist hoechstens
# so viel aelter als das Ereignis (Sekunden; Spielraum fuer eine volle Platte)
_INFO_VORLAUF_S = 120


def _dienst_benutzer(uid: int) -> bool:
    """Der Dienstbenutzer von jarvis.service – im Sandkasten (W) der Pruefer."""
    if W:
        return uid == os.getuid()
    try:
        import pwd
        return pwd.getpwuid(uid).pw_name == "jarvis"
    except (KeyError, ImportError):
        return False


def _journal_json(seit: float, *filter_: str) -> list:
    """Journal-Eintraege (json) seit ``seit`` mit den Feldfiltern. Fehler: leer
    (dann erklaert der Beleg nichts)."""
    try:
        r = subprocess.run([str(_p(JOURNALCTL)), "-o", "json", "--no-pager", "-q", "--since", "@%d" % int(seit),
                            *filter_], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return []
    if r.returncode != 0:
        return []
    aus = []
    for z in r.stdout.splitlines():
        try:
            aus.append(json.loads(z))
        except ValueError:
            continue
    return aus


def _sicherheits_journal(seit: float) -> list:
    """Journal-Eintraege der Kennung jarvis-security aus jarvis.service seit ``seit``."""
    return _journal_json(seit, "SYSLOG_IDENTIFIER=jarvis-security", "_SYSTEMD_UNIT=" + DIENST_EINHEIT)


def infodokumente_laden(basis_zeit: float | None) -> dict:
    """{name: [ts, ...]} aller im Portal hochgeladenen Info-Dokumente seit dem
    Pruefstand – nur Ereignisse, die jarvis.service als Dienstbenutzer
    geschrieben hat, mit Ergebnis 200 am Endpunkt zum Hochladen."""
    if basis_zeit is None:
        return {}
    aus: dict = {}
    for r in _sicherheits_journal(basis_zeit):
        if not isinstance(r, dict) or r.get("_SYSTEMD_UNIT") != DIENST_EINHEIT \
                or r.get("SYSLOG_IDENTIFIER") != "jarvis-security":
            continue
        try:
            if not _dienst_benutzer(int(r.get("_UID"))):
                continue
            e = json.loads(r.get("MESSAGE"))
        except (TypeError, ValueError):
            continue
        if not isinstance(e, dict):
            continue
        d = e.get("details")
        if e.get("art") != "admin_aenderung" or str(e.get("ergebnis")) != "200" or not isinstance(d, dict) \
                or d.get("methode") != "POST" or d.get("pfad") != "/api/info_files":
            continue
        vorgang, ts = d.get("vorgang"), e.get("ts")
        if not isinstance(vorgang, str) or not vorgang.startswith(_INFO_VORGANG) \
                or not isinstance(ts, (int, float)) or ts < basis_zeit:
            continue
        aus.setdefault(vorgang[len(_INFO_VORGANG):], []).append(float(ts))
    return aus


def _info_erklaert(pfad: str, k: dict) -> str | None:
    """Ein im Portal hochgeladenes Info-Dokument: unmittelbar im Ordner, kein
    versteckter Name, gewoehnliche Datei des Dienstbenutzers ohne x-/s-Bit,
    fuer niemanden sonst beschreibbar – und ein Ereignis zum selben Namen, das
    zur Aenderungszeit der Datei passt."""
    import stat as _st
    vorne = INFO_ORDNER + "/"
    if not pfad.startswith(vorne):
        return None
    name = pfad[len(vorne):]
    if not name or "/" in name or name.startswith("."):
        return None
    try:
        st = os.lstat(_p(pfad))
    except OSError:
        return None
    if not _st.S_ISREG(st.st_mode) or not _dienst_benutzer(st.st_uid) or st.st_mode & 0o7133:
        return None
    for ts in (k.get("info_uploads") or {}).get(name) or ():
        if ts - _INFO_VORLAUF_S <= st.st_mtime <= ts + 2 and ts <= _jetzt() + 60:
            return "Info-Dokument im Portal hochgeladen (%s)" % time.strftime("%d.%m. %H:%M", time.localtime(ts))
    return None


# Veeam Agent for Linux (Paket veeam, Dienst veeamservice.service) ruft bei JEDEM
# Dienststart als root `crontab -e` und schreibt die root-crontab neu – auch ohne
# Zeitplan, nur mit Debians Vorlage. Die Kopfzeile "(- installed on <Zeit>)" aendert
# dabei die Pruefsumme, und AIDE meldet die Datei nach jedem Neustart (ECHT 10.12.
# 19:00:59 und 12.12.2026 13:45:13, je ~30 s nach dem Start).
# Beleg ist das Journal: die crontab-Zeilen BEGIN/END EDIT tragen
# _SYSTEMD_UNIT=veeamservice.service (setzt journald aus der cgroup, nicht der
# Absender). Die REPLACE-Zeile hat oft KEINE Einheit – der Prozess ist schon weg,
# wenn journald nachsieht –, sie zaehlt deshalb nicht als Beleg.
# Erklaert ist die Datei NUR ohne einen einzigen Auftrag: eine crontab-Zeile
# laeuft als root, und weder Veeam noch sonst jemand darf hier einen Befehl
# unbemerkt hinterlegen. Eine Zeile wie SHELL=/MAILTO= zaehlt als Auftrag.
VEEAM_EINHEIT = "veeamservice.service"
ROOT_CRONTAB = "/var/spool/cron/crontabs/root"
_VEEAM_CRONTAB_ZEILEN = ("(root) BEGIN EDIT (root)", "(root) END EDIT (root)")
# crontab -e schreibt die Datei Millisekunden vor seiner Journalzeile
_VEEAM_SPIEL_S = 5
_CRONTAB_MAX = 64 * 1024


def veeam_crontab_laden(basis_zeit: float | None) -> list:
    """Zeitpunkte (Sekunden), zu denen veeamservice.service als root
    ``crontab -e`` fuer root lief – seit dem Pruefstand."""
    if basis_zeit is None:
        return []
    aus = []
    for r in _journal_json(basis_zeit, "SYSLOG_IDENTIFIER=crontab", "_SYSTEMD_UNIT=" + VEEAM_EINHEIT):
        if not isinstance(r, dict) or r.get("_SYSTEMD_UNIT") != VEEAM_EINHEIT \
                or r.get("SYSLOG_IDENTIFIER") != "crontab" or r.get("_COMM") != "crontab" \
                or r.get("MESSAGE") not in _VEEAM_CRONTAB_ZEILEN:
            continue
        try:
            if not _root_konto(int(r.get("_UID"))):
                continue
            ts = int(r.get("__REALTIME_TIMESTAMP")) / 1e6
        except (TypeError, ValueError):
            continue
        if ts >= basis_zeit:
            aus.append(ts)
    return aus


def _crontab_gruppe(gid: int) -> bool:
    """Gruppe crontab (Debian) – im Sandkasten (W) die des Pruefers."""
    if W:
        return gid == os.getgid()
    try:
        import grp
        return grp.getgrnam("crontab").gr_gid == gid
    except (KeyError, ImportError):
        return False


def _veeam_crontab_erklaert(pfad: str, k: dict) -> str | None:
    """Die root-crontab, von Veeam beim Dienststart neu geschrieben: Datei
    root:crontab 0600, Aenderungszeit passt zu einer belegten crontab-Zeile aus
    veeamservice.service, und kein einziger Auftrag darin."""
    import stat as _st
    if pfad != ROOT_CRONTAB:
        return None
    try:
        st = os.lstat(_p(pfad))
    except OSError:
        return None
    if not _st.S_ISREG(st.st_mode) or not _root_konto(st.st_uid) or not _crontab_gruppe(st.st_gid) \
            or _st.S_IMODE(st.st_mode) != 0o600 or st.st_size > _CRONTAB_MAX:
        return None
    beleg = [ts for ts in k.get("veeam_crontab") or () if abs(st.st_mtime - ts) <= _VEEAM_SPIEL_S and ts <= _jetzt() + 60]
    if not beleg:
        return None
    try:
        text = _p(pfad).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    if any(z.strip() and not z.lstrip().startswith("#") for z in text.splitlines()):
        return None
    return "Veeam-Dienststart: root-crontab neu geschrieben, ohne Auftrag (%s)" % \
        time.strftime("%d.%m. %H:%M", time.localtime(beleg[-1]))


def kontext_laden(basis_zeit: float | None) -> dict:
    dp = dpkg_laden()
    qn = quelle_nachziehen()
    if qn.get("nachgezogen") or not qn.get("ok"):
        _protokoll("AIDE-Abgleich: Quelle %s" % (
            "auf den installierten Stand %s nachgezogen (vorher %s)" % (qn.get("stand"), qn.get("von") or "-")
            if qn.get("ok") else "NICHT nachgezogen: %s" % qn.get("grund")))
    baum, baum_info = baum_laden()
    kopie = kopie_baum_laden(baum_info) if baum is not None else {}
    basis = basis_lesen()
    if basis_zeit is None and basis:
        basis_zeit = basis.get("zeit")
    bloecke = _apt_bloecke()
    laeufe = [(s, e) for s, e, _ in bloecke]
    seit = set()
    for _, e, pakete in bloecke:
        if basis_zeit is not None and e >= basis_zeit:
            seit |= pakete
    return {"dpkg": dp, "baum": baum, "baum_info": baum_info, "kopie": kopie, "basis": basis, "quelle_nachziehen": qn,
            "basis_zeit": basis_zeit, "laeufe": laeufe, "pakete_seit": seit, "logrotate": logrotate_laden(),
            "ucf": ucf_laden(),
            "info_uploads": infodokumente_laden(basis_zeit),
            "veeam_crontab": veeam_crontab_laden(basis_zeit),
            "entwicklung": entwicklungsserver(),
            "code_schutz": code_schutz_laden(basis_zeit),
            "dpkg_seit_basis": basis_zeit is not None and any(e >= basis_zeit for _, e in laeufe)}


# ── Einteilen ────────────────────────────────────────────────────────────────

def _code_rel(pfad: str) -> str | None:
    for wurzel in CODE_BAEUME:
        if pfad.startswith(wurzel):
            return pfad[len(wurzel):]
    return None


# grub-install kopiert Module, Sprachdateien und Schrift aus den Paketen nach
# /boot/grub (gemessen auf DEV 24.11.2026: 333 Eintraege nach einem grub-Update).
# Erklaert ist eine solche Datei nur, wenn sie BYTEWEISE die Paketdatei ist.
# grub.cfg und grubenv bleiben bewusst draussen: sie sind ein Startweg, den
# kein Paket vorgibt.
_GRUB_MODUL = re.compile(r"^/boot/grub/(?P<plattform>[a-z0-9_]+-[a-z0-9]+)/(?P<datei>[^/]+)$")
_GRUB_SPRACHE = re.compile(r"^/boot/grub/locale/(?P<sprache>[^/]+)\.mo$")


def _kopie_quelle(pfad: str) -> str | None:
    m = _GRUB_MODUL.match(pfad)
    if m:
        return "/usr/lib/grub/%s/%s" % (m.group("plattform"), m.group("datei"))
    m = _GRUB_SPRACHE.match(pfad)
    if m:
        return "/usr/share/locale/%s/LC_MESSAGES/grub.mo" % m.group("sprache")
    if pfad == "/boot/grub/fonts/unicode.pf2":
        return "/usr/share/grub/unicode.pf2"
    return None


# Chroot von Postfix (DEV 24.11.2026, gemessen nach ``apt install postfix``):
# /usr/lib/postfix/configure-instance.sh kopiert bei jedem Start die Dateien
# unten aus /etc und die NSS-Module aus /usr/lib/<multiarch>/ nach
# /var/spool/postfix. Die Liste ist die des Skripts – fail-closed: was nicht
# darauf steht, wird nicht erklaert.
_POSTFIX_ETC = re.compile(r"^/var/spool/postfix/etc/(?P<datei>localtime|services|resolv\.conf|hosts"
                          r"|host\.conf|nsswitch\.conf|nss_mdns\.config)$")
_POSTFIX_LIB = re.compile(r"^/var/spool/postfix/lib/(?P<datei>libnss_[A-Za-z0-9_]+\.so\.2)$")
# Laufzeit von Postfix: die Muster von Debians /etc/aide/aide.conf.d/31_aide_postfix
# (DEV 25.11.2026), dort mit VarFile/VarDir – erfasst werden Eigentuemer/Rechte,
# nicht Inhalt und Zeit. Erklaert wird damit nur das ERSTE Auftauchen nach einer
# Installation bzw. einem Update von postfix. Erwartete Dateiart je Muster.
_POSTFIX_LAUFZEIT = (
    (re.compile(r"^/var/lib/postfix/(?:master\.lock|prng_exch|smtpd?_scache\.db)$"), "f"),
    (re.compile(r"^/var/spool/postfix/pid/(?:master\.pid|(?:inet|unix)\..+)$"), "f"),
    (re.compile(r"^/var/spool/postfix/(?:private|public)/[a-z][a-z0-9-]*$"), "s"),
    # Syslog-Socket im Chroot: legt rsyslog ueber die Postfix-Einstellung an
    # (ECHT 25.11.2026: "neu, gehoert keinem Paket"); Debians Regeln kennen ihn nicht.
    (re.compile(r"^/var/spool/postfix/dev/log$"), "s"),
    (re.compile(r"^/var/spool/postfix/(?:active|corrupt|defer(?:red)?|hold|saved|bounce|flush|incoming"
                r"|maildrop|trace|private|public|pid|dev|etc|lib|usr|usr/lib|usr/lib/sasl2)$"), "d"),
    (re.compile(r"^/var/spool/postfix$"), "d"),
    (re.compile(r"^/var/lib/postfix$"), "d"),
)
# Startverweise (System V), angelegt von update-rc.d im Paketskript
# Laufzeit-Sockets, die bei jedem Start NEU angelegt werden (neue Inode, neue
# Zeiten) und fuer die Debian keine Regel ohne Inode fuehrt: nach einem Neustart
# von rsyslog stuende der Syslog-Socket sonst jede Nacht als "geaendert" da.
# Erklaert nur, wenn sich NICHTS ausser Zeit/Inode/Linkzahl geaendert hat –
# Rechte und Eigentuemer bleiben ein Befund (Regel davor in einteilen).
_SOCKET_NEU_ANGELEGT = re.compile(r"^/var/spool/postfix/dev/log$")
# AI-Maus (ECHT 28.11.2026: 18 von 24 offenen Eintraegen nach einem Update mit
# neuem AI-Maus-Quelltext). Die ausgelieferte Windows-Anwendung baut der Dienst
# selbst (deploy/ai_mouse_build.sh) – sie steht in keinem signierten Stand, und
# ihre Authenticode-Signatur belegt hier nichts: den Schluessel haelt der
# Dienstbenutzer. Belegbar ist nur der ANLASS des Neubaus: im SELBEN Bericht hat
# sich der AI-Maus-Quelltext geaendert, und zwar genau auf den signierten Stand
# (dieselben Endungen, nach denen der Bau entscheidet; obj/ und bin/ zaehlen
# nicht). Ohne einen solchen Anlass bleibt eine geaenderte Anwendung ein Befund.
# GRENZE: wer als Dienstbenutzer in derselben Nacht wie ein echtes Update die
# Anwendung austauscht, faellt so nicht auf – das ist der Preis dafuer, dass
# nicht jedes AI-Maus-Update eine Mail ausloest.
AIMOUSE_EXE = "/opt/jarvis/vendor/ai-mouse/AiMouse.exe"
_AIMOUSE_QUELLE = re.compile(r"^/opt/jarvis/ai-mouse/src/(?!(?:.*/)?(?:obj|bin)/).+\.(?:cs|csproj|manifest)$")
# Dasselbe fuer die Dienst-Sockets von Postfix (DEV 27.11.2026: nach einem
# Neustart von Postfix – der E-Mail-Versand startet es beim Einrichten neu –
# standen alle 24 unter private/ und public/ mit "mci" als "geaendert" in der
# Mail). Fail-closed: nur Namen, die master.cf als Dienst fuehrt.
_POSTFIX_DIENST_SOCKET = re.compile(r"^/var/spool/postfix/(?:private|public)/(?P<name>[a-z][a-z0-9-]*)$")
POSTFIX_MASTER = "/etc/postfix/master.cf"


def _postfix_dienste() -> set:
    """Dienstnamen aus master.cf (erste Spalte, Typ unix/fifo/unix-dgram/pass)."""
    try:
        text = _p(POSTFIX_MASTER).read_text(errors="replace")
    except OSError:
        return set()
    namen = set()
    for zeile in text.splitlines():
        if not zeile or zeile[0] in "# \t":
            continue
        teile = zeile.split()
        if len(teile) >= 2 and teile[1] in ("unix", "fifo", "unix-dgram", "pass"):
            namen.add(teile[0])
    return namen
_RC_LINK = re.compile(r"^/etc/rc[0-6S]\.d/[SK]\d\d(?P<name>[A-Za-z0-9][A-Za-z0-9._+-]*)$")


def _postfix_kopie(pfad: str, k: dict) -> str | None:
    """Grund, wenn ``pfad`` eine byteweise Kopie aus dem Postfix-Chroot ist."""
    m = _POSTFIX_LIB.match(pfad)
    if m:
        ist = _md5_datei(_p(pfad))
        if ist is None:
            return None
        ende = "/" + m.group("datei")
        for quelle, (soll, paket) in k["dpkg"]["md5"].items():
            # nur /usr/lib/<multiarch>/<datei> bzw. /lib/<multiarch>/<datei>
            if quelle.endswith(ende) and soll == ist and \
                    re.match(r"^/(?:usr/)?lib/[^/]+/[^/]+$", quelle):
                return "Paket %s (Postfix-Kopie von %s)" % (paket, quelle)
        return None
    m = _POSTFIX_ETC.match(pfad)
    if m:
        quelle = "/etc/" + m.group("datei")
        ist = _sha256_datei(_p(pfad))
        return ("Postfix-Kopie von %s" % quelle) if ist is not None and ist == _sha256_datei(_p(quelle)) else None
    return None


def _postfix_laufzeit(art: str, typ: str, pfad: str, k: dict) -> str | None:
    """Neue Laufzeitdatei von Postfix nach einer Installation/einem Update."""
    if art != "neu" or not k.get("dpkg_seit_basis") or "postfix" not in k["dpkg"]["versionen"] \
            or not _paket_geaendert(k, "postfix"):
        return None
    for muster, soll_typ in _POSTFIX_LAUFZEIT:
        if muster.match(pfad):
            return "Laufzeit von Postfix (installiert/aktualisiert)" if typ == soll_typ else None
    return None


def _rc_verweis(art: str, typ: str, pfad: str, k: dict) -> str | None:
    """Grund fuer einen Startverweis, den ein Paketskript angelegt bzw. mit
    einem Update entfernt hat. Nur nach einem dpkg-Lauf seit dem Stand."""
    m = _RC_LINK.match(pfad)
    if not m or not k.get("dpkg_seit_basis"):
        return None
    skript = "/etc/init.d/" + m.group("name")
    if art == "neu":
        paket = k["dpkg"]["liste"].get(skript)
        if typ != "l" or not paket:
            return None
        try:
            ziel = os.readlink(_p(pfad))
        except OSError:
            return None
        return ("Startverweis auf %s (Paket %s)" % (skript, paket)) if ziel == "../init.d/" + m.group("name") else None
    if art == "entfernt":
        alt = ((k.get("basis") or {}).get("pfade") or {}).get(skript)
        return ("Startverweis entfernt mit Update von %s" % alt) if alt and _paket_geaendert(k, alt) else None
    return None


def _paket_geaendert(k: dict, paket: str) -> bool:
    """Wurde ``paket`` seit dem Vergleichsstand installiert, aktualisiert oder
    entfernt? Mit Basis ueber die Versionen; OHNE Basis (Vergleichsstand aus
    aideinit, ECHT 25.11.2026) ueber apt/history.log seit dem Stand. Bis dahin
    galt ohne Basis JEDES Paket als geaendert (None != Version) – fail-open."""
    b = k.get("basis") or {}
    if isinstance(b.get("versionen"), dict):
        return b["versionen"].get(paket) != k["dpkg"]["versionen"].get(paket)
    return paket in (k.get("pakete_seit") or ())


# ── Konten ───────────────────────────────────────────────────────────────────

def _konten_zeilen(text: str, art: str) -> dict:
    """{Name: Felder} – Kennwortfelder nur als Pruefsumme plus "gesperrt"."""
    erg = {}
    for z in text.splitlines():
        if not z or z.startswith("#"):
            continue
        f = z.split(":")
        if art in ("shadow", "gshadow") and len(f) > 1:
            pw = f[1]
            f[1] = [hashlib.sha256(pw.encode("utf-8", "replace")).hexdigest()[:16],
                    pw.startswith(("!", "*"))]
        erg[f[0]] = f[1:]
    return erg


def _konten_art(pfad: str) -> str | None:
    basis = pfad[:-1] if pfad.endswith("-") else pfad
    return basis.rsplit("/", 1)[-1] if basis in KONTEN_DATEIEN else None


def konten_lesen() -> dict | None:
    """Kontenstand (Namen, IDs, Shells, Mitglieder; Kennwoerter nur als
    Pruefsumme). None, wenn eine Datei fehlt – dann erklaert er nichts."""
    erg = {}
    for pfad in KONTEN_DATEIEN:
        try:
            erg[pfad.rsplit("/", 1)[-1]] = _konten_zeilen(_p(pfad).read_text(errors="replace"),
                                                         pfad.rsplit("/", 1)[-1])
        except OSError:
            return None
    return erg


def _konten_erklaert(pfad: str, k: dict) -> str | None:
    """passwd/group/shadow/gshadow (auch die "-"-Sicherung): erklaert, wenn
    seit dem Stand dpkg lief, KEIN bestehender Eintrag sich geaendert hat oder
    verschwunden ist und nur gesperrte Systemkonten bzw. Systemgruppen ohne
    fremde Mitglieder hinzukamen (Paketskripte: postfix/postdrop, ECHT 24.11.)."""
    art = _konten_art(pfad)
    alt = ((k.get("basis") or {}).get("konten") or {})
    if art is None or not k.get("dpkg_seit_basis") or not all(a in alt for a in ("passwd", "group")) \
            or art not in alt:
        return None
    try:
        jetzt = _konten_zeilen(_p(pfad).read_text(errors="replace"), art)
        pw_jetzt = _konten_zeilen(_p("/etc/passwd").read_text(errors="replace"), "passwd")
    except OSError:
        return None
    neue_konten = set()
    for name, f in pw_jetzt.items():
        if name in alt["passwd"]:
            continue
        try:
            uid = int(f[1])
        except (ValueError, IndexError):
            return None
        if not (0 < uid < 1000) or f[-1] not in _OHNE_ANMELDUNG:
            return None
        neue_konten.add(name)
    for name, f in alt[art].items():
        if jetzt.get(name) != f:
            return None
    for name in set(jetzt) - set(alt[art]):
        f = jetzt[name]
        if art == "passwd" and name not in neue_konten:
            return None
        if art == "shadow" and (name not in neue_konten or not f[0][1]):
            return None
        if art == "group":
            try:
                gid = int(f[1])
            except (ValueError, IndexError):
                return None
            mitglieder = {m for m in (f[2] if len(f) > 2 else "").split(",") if m}
            if not (0 < gid < 1000) or not mitglieder <= neue_konten:
                return None
        if art == "gshadow":
            mitglieder = {m for x in f[1:3] for m in (x or "").split(",") if m} if len(f) >= 3 else set()
            if not f[0][1] or not mitglieder <= neue_konten:
                return None
    return "Konten: nur gesperrte Systemkonten aus Paketskripten hinzugekommen"


# ── Rotation, Arbeitsordner, eigene Dateien ──────────────────────────────────

# Protokolle, fuer die Debian keine Regel fuehrt und die deshalb unter "Full"
# fallen – sie werden bei jedem Start bzw. jeder Rotation neu geschrieben
# (gemessen ECHT 25.11.2026). Erklaert wird nur der INHALT: Rechte, Eigentuemer
# und Dateiart prueft die Regel davor in einteilen.
_LOG_ROTATION = re.compile(
    r"^/var/log/(?:boot\.log(?:\.\d+)?|Xorg\.\d+\.log(?:\.old)?|lynis\.log|lynis-report\.dat"
    r"|vmware-[A-Za-z0-9-]+(?:\.\d+)?\.log|jarvis-websockify\.log(?:\.\d+)?"
    r"|unattended-upgrades/unattended-upgrades(?:-dpkg|-shutdown)?\.log(?:\.\d+(?:\.gz)?)?"
    r"|aide/aide\.log\.\d+(?:\.gz)?"
    # DEV 26.11.2026: Anmeldedatenbank (wtmpdb, jede Anmeldung) und das
    # Zugriffsprotokoll von cups (rotiert woechentlich)
    r"|wtmp\.db|cups/access_log(?:\.\d+)?)$")
# Debians naechtliche Sicherung der Paketdatenbank (dpkg-db-backup.timer, 00:00):
# rotiert jede Nacht die Serie .0 -> .1.gz -> ... -> .6.gz und faellt am Ende
# weg. Gemessen DEV 26.11.2026 (dpkg.status/arch/diversions/statoverride);
# alternatives.tar und apt.extended_states gehoeren zur selben Rotation.
_DPKG_SICHERUNG = re.compile(
    r"^/var/backups/(?:dpkg\.(?:status|arch|diversions|statoverride)|alternatives\.tar|apt\.extended_states)"
    r"\.\d+(?:\.gz)?$")
# Sicherungen, die deploy/dev_reset.sh vor einem Zuruecksetzen anlegt (DEV).
# Seit 2026-11-30 im eigenen Ordner (entbehrliche entfernt das Skript selbst,
# Frist 30 Tage); der alte Ort lose in /root bleibt fuer das Entfernen erklaert.
DEV_ABLAGE = "/root/jarvis-dev-reset"
# Die feste, root-eigene Kopie von deploy/dev_reset.sh (DEV, CLAUDE.md: nach
# Durchsicht per ``install -o root -g root -m 0755``). DEV 01.12.2026: nach dem
# Erneuern am 30.11. stand sie als "geaendert, gehoert keinem Paket" in der Mail,
# obwohl sie byteweise der signierte Stand war. Erklaert NUR, wenn sie genau
# der Blob von deploy/dev_reset.sh an der SIGNIERTEN Spitze der Broker-Quelle
# ist, dort ausfuehrbar steht und als gewoehnliche Datei root:root 0755 liegt.
# Jeder andere Inhalt (auch ein aelterer signierter) bleibt ein Befund.
DEV_RESET_KOPIE = "/usr/local/sbin/jarvis-dev-reset"
DEV_RESET_QUELLE = "deploy/dev_reset.sh"
# Sperrdatei der Serverueberwachung (ueberwachung._gesperrt, Befund N4
# 2026-11-30): entsteht EINMAL beim ersten Lauf, bleibt leer und unveraendert.
UEBERW_SPERRE = "/var/lib/jarvis-ueberwachung/sperre"
# Liste der zurueckgehaltenen Pakete von unattended-upgrades (DEV 01.12.2026:
# "neu, gehoert keinem Paket", 30 LibreOffice-Pakete). ``update_kept_pkgs_file``
# schreibt sie nach jedem erfolgreichen Lauf als EINE Zeile "name name ..."
# (sortiert, ohne Zeilenende) und loescht sie, sobald nichts mehr
# zurueckgehalten wird. Erklaert nur genau diese Form: gewoehnliche Datei
# root:root ohne x-Bit und fremdes Schreibrecht, jeder Name ein INSTALLIERTES
# Paket (zurueckgehalten wird nur, was installiert ist). Alles andere – ein
# Zeilenumbruch, ein unbekannter Name, eine Shell-Zeile – bleibt ein Befund.
UU_KEPT = "/var/lib/unattended-upgrades/kept-back"
_UU_KEPT_MAX = 64 * 1024
_UU_PAKETNAME = re.compile(r"(?P<name>[a-z0-9][a-z0-9+.\-]+)(?::[a-z0-9_\-]+)?")
_DEV_SICHERUNG = re.compile(r"^/root/(?:dev-abweichungen-|jarvis-dev-reset/(?:abweichungen|vor-wiederherstellen)-)"
                            r"\d{8}-\d{6}-\d+\.tgz$")
# Rotierte Fassungen: tauchen bei jeder Rotation neu auf bzw. fallen am Ende weg
_LOG_SERIE = re.compile(r"^/var/log/(?:[A-Za-z0-9_.-]+/)?[A-Za-z0-9_.-]+?(?:\.log)?\.\d+(?:\.gz)?$")
# dailyaidecheck benennt einen liegengebliebenen Arbeitsordner um (Debians
# Regel nimmt nur den aktuellen Ordner aus)
_AIDE_ALTORDNER = re.compile(r"^/var/lib/aide/dailyaidecheck\.old\.[A-Za-z0-9]+"
                             r"(?:/dailyaidecheck(?:/(?:errorlog|arunlog|aerrlog|mailfile))?)?$")
# Journal nach hartem Ausschalten: journald legt die nicht sauber geschlossene
# Datei als ``…@<16 hex>-<16 hex>.journal~`` beiseite. Debians Regel
# (31_aide_systemd-journald) nimmt archivierte Journale ganz aus, kennt aber nur
# die Form ohne ``~`` – DEV 03.12.2026: drei davon nach zwei harten Neustarts.
_JOURNAL_ABBRUCH = re.compile(r"^/var/log/journal/[0-9a-f]{32}/(?:system|user-\d+)"
                              r"@[0-9a-f]{16}-[0-9a-f]{16}\.journal~$")
_WIREPLUMBER = re.compile(r"^/home/[^/]+/\.local/state/wireplumber/[^/]+$")
# Planer-Protokoll von apt: Debian fuehrt es als VarFile (Inhalt egal, Rechte
# geprueft). apt legt es bei JEDEM Lauf mit 0644 neu an, die umask schneidet
# ab: Lynis (umask 027, ``apt-get --dry-run upgrade`` in PKGS-7392) schreibt
# es nachts mit 640, unattended-upgrade (umask 022) morgens wieder mit 644 –
# gemessen DEV und ECHT 24.-26.11.2026, jede Nacht ein Rechtewechsel.
EIPP = "/var/log/apt/eipp.log.xz"
_EIPP_MODI = (0o640, 0o644)


def _eipp_rechte(pfad: str, merkmale: set) -> str | None:
    """Rechtewechsel 640 <-> 644 am apt-Planer-Protokoll – nur root:root,
    gewoehnliche Datei, ohne erweiterte ACL. Alles andere bleibt offen."""
    import stat as _st
    if pfad != EIPP or "p" not in merkmale or not merkmale <= {"p", "A", "m", "c", "i"}:
        return None
    e = _eigentuemer(pfad)
    if e is None or not _st.S_ISREG(e[2]) or not (_root_konto(e[0]) and _root_gruppe(e[1])):
        return None
    if (e[2] & 0o7777) not in _EIPP_MODI:
        return None
    try:
        os.getxattr(_p(pfad), "system.posix_acl_access", follow_symlinks=False)
        return None   # erweiterte ACL vorhanden
    except OSError:
        pass
    return "apt-Planer-Protokoll (Rechte nach umask des Aufrufers)"
DYNAMICMAPS = "/etc/postfix/dynamicmaps.cf"


def _eigentuemer(pfad: str) -> tuple[int, int, int] | None:
    try:
        st = os.lstat(_p(pfad))
    except OSError:
        return None
    return st.st_uid, st.st_gid, st.st_mode


def _ohne_ausfuehrung(pfad: str) -> bool:
    """Gewoehnliche Datei, kein x-/s-Bit, nicht fuer alle beschreibbar."""
    import stat as _st
    e = _eigentuemer(pfad)
    return e is not None and _st.S_ISREG(e[2]) and (e[2] & 0o7113) == 0


def _journal_abbruch(pfad: str) -> bool:
    """Echte Journaldatei von root (Kennung am Anfang), ohne x-/s-Bit."""
    e = _eigentuemer(pfad)
    if e is None or not _root_konto(e[0]) or not _ohne_ausfuehrung(pfad):
        return False
    try:
        with open(_p(pfad), "rb") as f:
            return f.read(8) == b"LPKSHHRH"
    except OSError:
        return False


def _root_konto(uid: int) -> bool:
    """root – im Sandkasten (W) der Pruefer selbst."""
    return uid == (os.getuid() if W else 0)


def _root_gruppe(gid: int) -> bool:
    return gid == (os.getgid() if W else 0)


def _logrotate_erklaert(pfad: str, k: dict) -> str | None:
    """Ein von logrotate gedrehtes Protokoll (aktuelle Datei oder eine
    nummerierte Fassung) – nur wenn logrotate es laut Status NACH dem letzten
    Pruefstand gedreht hat. Wochenrotation von sudo.log und Broker-Audit
    meldete sonst jeden Sonntag 9 Funde (ECHT 29.11.2026). Rechte/Eigentuemer
    hat einteilen vorher ausgeschlossen; hier zusaetzlich: root, kein x-Bit,
    fuer niemanden sonst beschreibbar."""
    basis = k.get("basis_zeit")
    if basis is None:
        return None
    for protokoll, um in (k.get("logrotate") or {}).items():
        if pfad != protokoll and not re.fullmatch(re.escape(protokoll) + r"\.\d+(?:\.gz)?", pfad):
            continue
        if um < basis or um > _jetzt() + 60 or not _root_ablage(pfad):
            return None
        return "Protokollrotation (logrotate %s)" % time.strftime("%d.%m. %H:%M", time.localtime(um))
    return None


def _root_ablage(pfad: str) -> bool:
    """Gewoehnliche Datei von root, ohne x-/s-Bit, fuer niemanden sonst
    beschreibbar – so legen dpkg-db-backup und dev_reset ihre Sicherungen an."""
    import stat as _st
    e = _eigentuemer(pfad)
    return e is not None and _st.S_ISREG(e[2]) and _root_konto(e[0]) and (e[2] & 0o7133) == 0


def _root_ordner_0700(pfad: str) -> bool:
    """Verzeichnis von root, nur fuer root zugaenglich (0700)."""
    import stat as _st
    e = _eigentuemer(pfad)
    return e is not None and _st.S_ISDIR(e[2]) and _root_konto(e[0]) and (e[2] & 0o7777) == 0o700


def _dev_reset_kopie(pfad: str, k: dict) -> str | None:
    """Die feste Kopie des DEV-Resets – nur als signierter Stand mit root:root 0755."""
    if pfad != DEV_RESET_KOPIE:
        return None
    # Ohne signierten Stand (baum None) gibt es keinen Soll-Blob: nicht erklaert
    soll = (k.get("baum") or {}).get(DEV_RESET_QUELLE)
    if not soll or DEV_RESET_QUELLE not in _AUSFUEHRBAR:
        return None
    e = _eigentuemer(pfad)
    if e is None or not stat.S_ISREG(e[2]) or (e[2] & 0o7777) != 0o755 \
            or not _root_konto(e[0]) or not _root_gruppe(e[1]):
        return None
    if _git_blob(_p(pfad)) != soll:
        return None
    return "Kopie von %s (signierter Stand %s)" % (DEV_RESET_QUELLE, k.get("baum_info", ""))


def _ueberw_sperre(pfad: str) -> bool:
    """Die Sperrdatei der Ueberwachung, so wie ``_sperre_oeffnen`` sie anlegt:
    gewoehnliche Datei, root:root, genau 0600, leer."""
    import stat as _st
    try:
        st = os.lstat(_p(pfad))
    except OSError:
        return False
    return (pfad == UEBERW_SPERRE and _st.S_ISREG(st.st_mode) and _root_konto(st.st_uid)
            and _root_gruppe(st.st_gid) and (st.st_mode & 0o7777) == 0o600 and st.st_size == 0)


def _uu_kept_back(art: str, pfad: str, k: dict) -> str | None:
    """Die Liste zurueckgehaltener Pakete von unattended-upgrades – nur in der
    Form, die ``update_kept_pkgs_file`` schreibt (siehe ``UU_KEPT``)."""
    if pfad != UU_KEPT:
        return None
    if art == "entfernt":
        return "unattended-upgrades: keine Pakete mehr zurueckgehalten (Liste entfernt)"
    try:
        st = os.lstat(_p(pfad))
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode) or not _root_konto(st.st_uid) or not _root_gruppe(st.st_gid) \
            or st.st_mode & 0o7133 or not 0 < st.st_size <= _UU_KEPT_MAX:
        return None
    try:
        text = _p(pfad).read_bytes().decode("ascii")
    except (OSError, UnicodeDecodeError):
        return None
    namen = text.split(" ")
    if sorted(set(namen)) != namen:
        return None
    installiert = (k.get("dpkg") or {}).get("versionen") or {}
    for n in namen:
        m = _UU_PAKETNAME.fullmatch(n)
        if not m or m.group("name") not in installiert:
            return None
    return "unattended-upgrades: Liste zurueckgehaltener Pakete (%d installiert)" % len(namen)


# ── Von Paketskripten erzeugte Dateien (ECHT 01.12.2026, LibreOffice 26.8) ────
# Das Update benannte die AppArmor-Profile um (mv_conffile) und legte mit
# Debians Werkzeugen drei Arten Dateien an, die in keiner Dateiliste von dpkg
# stehen: eine von ucf verwaltete Konfiguration, die leeren lokalen
# Zusatzdateien der Profile (dh_apparmor) und den uebersetzten Profil-Cache.
UCF_HASHFILE = "/var/lib/ucf/hashfile"
UCF_REGISTRY = "/var/lib/ucf/registry"
APPARMOR_DIR = "/etc/apparmor.d"
_AA_NAME = r"(?P<name>[A-Za-z0-9][A-Za-z0-9._+-]*)"
_AA_LOKAL = re.compile(r"^/etc/apparmor\.d/local/" + _AA_NAME + "$")
_AA_CACHE = re.compile(r"^/var/cache/apparmor/[0-9a-f]{8}\.[0-9]+/" + _AA_NAME + "$")


def ucf_laden() -> dict:
    """{Pfad: (md5, Paket)} fuer jede von ucf verwaltete Datei.

    ucf vermerkt in ``hashfile`` die Pruefsumme der Fassung, die es zuletzt aus
    dem Paket eingespielt hat, und in ``registry`` das Paket. Stimmt die Datei
    damit ueberein, ist sie der Paketstand – wie ein Conffile bei dpkg."""
    pakete, aus = {}, {}
    try:
        for z in _p(UCF_REGISTRY).read_text(errors="replace").splitlines():
            teile = z.split()
            if len(teile) == 2 and teile[1].startswith("/"):
                pakete[teile[1]] = teile[0]
        for z in _p(UCF_HASHFILE).read_text(errors="replace").splitlines():
            teile = z.split()
            if len(teile) == 2 and re.fullmatch(r"[0-9a-f]{32}", teile[0]) and teile[1] in pakete:
                aus[teile[1]] = (teile[0], pakete[teile[1]])
    except OSError:
        return {}
    return aus


def _ucf_erklaert(pfad: str, k: dict) -> str | None:
    """Datei auf dem Stand, den ucf aus ihrem Paket eingespielt hat (ECHT:
    ``/etc/libreoffice/registry/main.xcd`` per ``ucf --three-way``)."""
    eintrag = (k.get("ucf") or {}).get(pfad)
    if not eintrag:
        return None
    soll, paket = eintrag
    e_ = _eigentuemer(pfad)
    if paket not in k["dpkg"]["versionen"] or e_ is None or not _root_konto(e_[0]) or not _ohne_ausfuehrung(pfad):
        return None
    return ("Konfiguration von %s (ucf-Stand)" % paket) if _md5_datei(_p(pfad)) == soll else None


def _aa_profil_paketstand(name: str, k: dict) -> str | None:
    """Paket des AppArmor-Profils ``name``, wenn das Profil auf der Platte
    sein Paketstand ist (Pruefsumme laut dpkg)."""
    profil = APPARMOR_DIR + "/" + name
    paket = k["dpkg"]["liste"].get(profil)
    if not paket:
        return None
    soll = (k["dpkg"]["conff"].get(profil) or k["dpkg"]["md5"].get(profil) or (None,))[0]
    return paket if soll and _md5_datei(_p(profil)) == soll else None


def _aa_profil_paket(name: str, k: dict) -> str | None:
    """Wie ``_aa_profil_paketstand``, aber nur wenn das Paket seit dem Stand
    angefasst wurde."""
    paket = _aa_profil_paketstand(name, k)
    return paket if paket and _paket_geaendert(k, paket) else None


# ── Neuer Kernel: AppArmor uebersetzt alle Profile neu (DEV 08.12.2026) ──────
# Ein Kernel-Update (6.12.121) meldet einen anderen Satz AppArmor-Merkmale.
# apparmor_parser legt beim naechsten Start einen NEUEN Cache-Ordner an (Name =
# Abdruck der Merkmale) und uebersetzt JEDES Profil hinein – ohne dass sich ein
# Paket geaendert hat. DEV: 108 "nicht erklaert" in einer Nacht, ECHT dasselbe
# nach dem Neustart am 10.12., und so bei jedem Kernel-Update wieder.
# Erklaert ist eine solche Datei nur im Ordner, den apparmor_parser fuer den
# LAUFENDEN Kernel nennt, und nur wenn sie die Uebersetzung des Paket-Profils
# IST: frisch uebersetzt (-Q laedt nichts in den Kernel, -K liest und schreibt
# keinen Cache, -S schreibt nach stdout) und byteweise verglichen – auf DEV
# 105 von 107 gleich, 4 s fuer alle. Zwei Profile uebersetzt apparmor_parser
# nicht reproduzierbar (DEV: lightdm-guest-session, usr.bin.evince – zweimal
# uebersetzt, zwei Ergebnisse). Dort gilt die Datei nur, wenn sich zwei
# Uebersetzungen nachweislich selbst unterscheiden und ihre Groesse um
# hoechstens 1 % von der Uebersetzung abweicht (evince: 544 von 4,2 MB) – und
# NUR, wenn der Ordner des laufenden Kernels im selben Bericht NEU ist (Befund
# Q14: ohne diesen Beleg fuer einen Kernelwechsel erklaerte der Zweig jede
# geaenderte Cache-Datei mit passender Groesse, jederzeit).
# GRENZE: fuer diese Profile ist der Inhalt nicht belegt, nur plausibel.
APPARMOR_PARSER = "/usr/sbin/apparmor_parser"
_AA_ORDNER = re.compile(r"^/var/cache/apparmor/[0-9a-f]{8}\.[0-9]+$")


def _aa_parser(args: list[str], timeout: int = 60) -> bytes | None:
    """stdout von apparmor_parser oder ``None`` (Fehler, Abbruch, fehlt)."""
    try:
        r = subprocess.run([str(_p(APPARMOR_PARSER)), *args], capture_output=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def _aa_cache_ordner(k: dict) -> str | None:
    """Cache-Ordner des laufenden Kernels laut apparmor_parser (einmal je Abgleich)."""
    if "aa_cache_ordner" not in k:
        aus = _aa_parser(["--print-cache-dir"], 30)
        t = aus.decode("utf-8", "replace").strip() if aus else ""
        k["aa_cache_ordner"] = t if _AA_ORDNER.match(t) else None
    return k["aa_cache_ordner"]


def _aa_uebersetzt(pfad: str, name: str, k: dict) -> str | None:
    """Cache-Datei im Ordner des laufenden Kernels, die die Uebersetzung des
    Paket-Profils ist. Rechte und Alter prueft der Aufrufer."""
    if os.path.dirname(pfad) != _aa_cache_ordner(k):
        return None
    paket = _aa_profil_paketstand(name, k)
    if not paket:
        return None
    try:
        ist = _p(pfad).read_bytes()
    except OSError:
        return None
    profil = str(_p(APPARMOR_DIR + "/" + name))
    a = _aa_parser(["-QK", "-S", profil])
    if not a:
        return None
    if a == ist:
        return "AppArmor-Cache des Profils aus %s (neuer Kernel, Uebersetzung nachgerechnet)" % paket
    if os.path.dirname(pfad) not in k.get("neu_im_bericht", ()):
        return None     # kein Kernelwechsel belegt: nur die nachgerechnete Uebersetzung zaehlt
    b = _aa_parser(["-QK", "-S", profil])
    if not b or b == a:
        return None
    if abs(len(ist) - len(a)) * 100 > len(a):
        return None
    return "AppArmor-Cache des Profils aus %s (neuer Kernel, Uebersetzung nicht reproduzierbar, Groesse passt)" % paket


def _aa_ordner_erklaert(art: str, typ: str, pfad: str, k: dict) -> str | None:
    """Der neue Cache-Ordner selbst und seine Merkmalsliste ``.features`` –
    nur im Ordner des laufenden Kernels, root-eigen, nicht fremd beschreibbar.
    Den Inhalt von ``.features`` prueft apparmor_parser bei jedem Start gegen
    den Kernel."""
    ordner = _aa_cache_ordner(k) if art == "neu" and pfad.startswith("/var/cache/apparmor/") else None
    if not ordner:
        return None
    e_ = _eigentuemer(pfad)
    if e_ is None or not _root_konto(e_[0]) or not _root_gruppe(e_[1]):
        return None
    if typ == "d" and pfad == ordner and _root_ordner_0700(pfad):
        return "AppArmor-Cache-Ordner des laufenden Kernels"
    if typ == "f" and pfad == ordner + "/.features" and stat.S_ISREG(e_[2]) and not e_[2] & 0o7133:
        return "AppArmor-Merkmalsliste des laufenden Kernels"
    return None


def _aa_profil_weg(name: str, k: dict) -> str | None:
    """Paket eines Profils, das mit einem Update verschwunden ist: es stand in
    der Basis bei einem seither geaenderten Paket und ist heute weder in dpkg
    noch auf der Platte."""
    profil = APPARMOR_DIR + "/" + name
    paket = ((k.get("basis") or {}).get("pfade") or {}).get(profil)
    if not paket or not _paket_geaendert(k, paket) or profil in k["dpkg"]["liste"]:
        return None
    try:
        os.lstat(_p(profil))
        return None
    except OSError:
        return paket


def _apparmor_erklaert(art: str, pfad: str, k: dict) -> str | None:
    """Lokale Zusatzdatei und uebersetzter Cache eines Paket-Profils.

    Zusatzdatei: dh_apparmor legt sie LEER an (``install --mode 644 /dev/null``),
    jeder Inhalt waere eine eigene Regel und bleibt ein Befund. Cache:
    ``apparmor_parser -W`` schreibt ihn root-eigen, ohne Rechte fuer andere,
    mit der Aenderungszeit der Quelle – also nie aelter als das Profil.
    Entfernt: nur wenn das Profil selbst mit einem Update verschwand (die
    Umbenennung per mv_conffile nimmt die alte Zusatzdatei mit)."""
    m_l, m_c = _AA_LOKAL.match(pfad), _AA_CACHE.match(pfad)
    m = m_l or m_c
    if not m:
        return None
    name = m.group("name")
    art_text = "lokale Zusatzdatei" if m_l else "Cache"
    if art == "entfernt":
        paket = _aa_profil_weg(name, k)
        return ("AppArmor-%s des mit %s entfernten Profils" % (art_text, paket)) if paket else None
    paket = _aa_profil_paket(name, k)
    if not paket and not m_c:
        return None
    try:
        st, st_p = os.lstat(_p(pfad)), os.lstat(_p(APPARMOR_DIR + "/" + name))
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode) or not _root_konto(st.st_uid) or not _root_gruppe(st.st_gid):
        return None
    if m_l:
        if art != "neu" or st.st_size != 0 or stat.S_IMODE(st.st_mode) != 0o644:
            return None
    elif st.st_mode & 0o7177 or st.st_mtime < st_p.st_mtime:
        return None
    if not paket:
        # Kein Paket-Update: nur ein neuer Kernel erklaert den Cache
        return _aa_uebersetzt(pfad, name, k)
    return "AppArmor-%s des Profils aus %s" % (art_text, paket)


def _aide_benutzer(uid: int) -> bool:
    if W:
        return uid == os.getuid()
    try:
        import pwd
        return pwd.getpwuid(uid).pw_name == "_aide"
    except (KeyError, ImportError):
        return False


def _ed():
    try:
        from backend import eigene_dateien  # type: ignore
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import eigene_dateien  # type: ignore
    return eigene_dateien


def _eigene_erklaert(e: dict, k: dict) -> str | None:
    """Vom Broker selbst geschriebene Datei unter /etc/jarvis: lueckenlose
    Kette vermerkter Uebergaenge von der Pruefsumme in aide.db zur neuen."""
    try:
        ed = _ed()
    except Exception:  # noqa: BLE001
        return None
    pfad, art = e["pfad"], e["art"]
    if not ed.gehoert(pfad) or art not in ("neu", "geaendert", "entfernt"):
        return None
    if art == "entfernt":
        return "vom Broker entfernt (vermerkt)" if ed.erklaert_entfernt(pfad) else None
    if art == "neu":
        alt, neu = None, ed.sha(_p(pfad))
    else:
        teile = (k.get("sha256") or {}).get(pfad)
        if not teile:
            return None
        alt, neu = ed.aus_aide(teile[0]), ed.aus_aide(teile[1])
        if alt is None or neu is None:
            return None
    return "vom Broker geschrieben (vermerkt)" if ed.erklaert(pfad, alt, neu) else None


def _rechte_ueblich(pfad: str, e: tuple[int, int, int], erlaubt: tuple) -> bool | None:
    """Rechte aus ``erlaubt``, Schreibrecht der Gruppe nur, wenn sie niemanden
    sonst enthaelt, keine erweiterte ACL."""
    uid, gid, modus = e
    if (modus & 0o7777) not in erlaubt:
        return None
    if modus & 0o020:
        try:
            import grp
            import pwd
            if pwd.getpwuid(uid).pw_gid != gid or grp.getgrgid(gid).gr_mem:
                return None
        except (KeyError, ImportError):
            return None
    try:
        os.getxattr(_p(pfad), "system.posix_acl_access", follow_symlinks=False)
        return None   # erweiterte ACL vorhanden
    except OSError:
        pass
    return True


def _code_rechte(pfad: str, rel: str, merkmale: set, k: dict) -> str | None:
    """Jarvis-Code unter /opt/jarvis, dessen Rechte sich geaendert haben.

    WARUM (ECHT 25.11.2026): ein Pull per ``sudo -u jarvis git pull`` laeuft
    mit der umask aus pam_umask (eigene Gruppe -> 002), die Update-Pille im
    Dienst mit 022. Jede so geschriebene Datei stand danach mit 664/775 als
    "Rechte oder Eigentuemer geaendert" da (23 Eintraege). Erklaert ist das
    NUR, wenn: der Inhalt der signierte Stand ist, Eigentuemer/Gruppe gleich
    blieben, die Rechte 644/664 bzw. 755/775 nach dem Modus im signierten
    Stand sind (kein s-Bit, nichts fuer alle beschreibbar), die Gruppe die
    Primaergruppe des Eigentuemers ist und KEINE weiteren Mitglieder hat
    (Schreibrecht der Gruppe ist dann keines fuer jemand anderen) und keine
    erweiterte ACL besteht."""
    import stat as _st
    # Die signierte Broker-Quelle (root-eigen, umask 022): ihre Dateien stehen
    # nach dem Nachziehen mit GENAU dem Modus des signierten Stands da. DEV
    # 26.11.2026: die Quelle stammte vom 29.09. und trug alle Skripte mit 644;
    # das erste Nachziehen setzte die 18 Dateien mit 100755 im Stand auf 755,
    # und jede davon stand als "Rechte oder Eigentuemer geaendert" in der Mail.
    in_quelle = pfad.startswith(QUELLE + "/")
    # H (Inhalt) ist erlaubt – ihn deckt der Vergleich mit dem signierten Blob
    if not (pfad.startswith("/opt/jarvis/") or in_quelle) or merkmale - {"p", "A", "H", "m", "c", "i", "b", "n"}:
        return None
    baum = k.get("baum")
    if not baum or not baum.get(rel) or baum.get(rel) != _git_blob(_p(pfad)):
        return None
    e = _eigentuemer(pfad)
    if e is None or not _st.S_ISREG(e[2]):
        return None
    uid, gid, modus = e
    if in_quelle:
        # Nur root:root und nur der Modus des Stands – keine umask-002-Toleranz
        if not (_root_konto(uid) and _root_gruppe(gid)) or \
                (modus & 0o7777) != (0o755 if rel in _AUSFUEHRBAR else 0o644):
            return None
        try:
            os.getxattr(_p(pfad), "system.posix_acl_access", follow_symlinks=False)
            return None   # erweiterte ACL vorhanden
        except OSError:
            pass
        return "Jarvis-Stand (signierte Quelle; Rechte wie im Stand)"
    erlaubt = (0o755, 0o775) if rel in _AUSFUEHRBAR else (0o644, 0o664)
    if not _rechte_ueblich(pfad, e, erlaubt):
        return None
    return "Jarvis-Stand (signiert; Rechte nach umask %s)" % ("002" if modus & 0o020 else "022")


# ── Code-Schutz (Haertung D3) ────────────────────────────────────────────────

CODE_ABLAGE = "/var/lib/jarvis-code"
JARVIS_WURZEL = "/opt/jarvis"


def code_schutz_laden(basis_zeit: float | None) -> dict:
    """``{"wert": an|aus|"", "neu": seit dem Stand umgelegt, "venv": Pruefsummen, "venv_neu": …,
    "sdk": Pruefsummen des .NET-SDK, "sdk_neu": …}``

    Gelesen wird nur, was root gehoert und niemand sonst schreiben kann."""
    erg = {"wert": "", "neu": False, "venv": None, "venv_neu": False, "sdk": None, "sdk_neu": False}
    ablage = _p(CODE_ABLAGE)
    if not _root_ordner_0700(CODE_ABLAGE):
        return erg
    try:
        if _root_privat(ablage / "schalter.json", 0o022):
            s = json.loads((ablage / "schalter.json").read_text())
            erg["wert"] = s["wert"] if s.get("wert") in ("an", "aus") else ""
            erg["neu"] = basis_zeit is None or float(s.get("zeit") or 0) >= basis_zeit
        for was in ("venv", "sdk"):
            liste = ablage / (was + "_stand.json.gz")
            if _root_privat(liste, 0o022):
                with gzip.open(liste, "rt", encoding="utf-8") as f:
                    erg[was] = json.load(f)
                erg[was + "_neu"] = basis_zeit is None or liste.stat().st_mtime >= basis_zeit
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return erg


def _eigentuemer_umgelegt(pfad: str, k: dict) -> bool:
    """Gehoert die Datei genau dem, den der SEIT dem Vergleichsstand umgelegte
    Code-Schutz vorsieht? Sagt nichts ueber den Inhalt."""
    c, eig = k.get("code_schutz") or {}, _eigentuemer(pfad)
    if not c.get("wert") or not c.get("neu") or eig is None or not pfad.startswith(JARVIS_WURZEL + "/"):
        return False
    from backend import code_schutz as cs
    if c["wert"] == "an" and not cs.ist_ausnahme(pfad[len(JARVIS_WURZEL) + 1:]):
        return _root_konto(eig[0]) and _root_gruppe(eig[1])
    return _dienst_benutzer(eig[0])


# Was der Broker selbst einspielt und Datei fuer Datei belegt: Ordner -> (Beleg, Name)
_BELEGT = {"venv": ("venv", "Paketstand des Brokers"),
           "vendor/dotnet": ("sdk", "Bauwerkzeug der AI-Maus")}


def _code_schutz_erklaert(e: dict, k: dict) -> str | None:
    """Siehe Kopf dieser Datei. Nie erklaert: s-Bits, Schreibrecht fuer andere, ein
    Eigentuemer, den der Schalter nicht vorsieht, und ein Inhalt ohne Beleg."""
    try:
        from backend import code_schutz as cs
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from backend import code_schutz as cs
    c, pfad, art = k.get("code_schutz") or {}, e["pfad"], e["art"]
    typ, merkmale, _ = _merkmale(e["attrs"])
    if pfad == CODE_ABLAGE or pfad.startswith(CODE_ABLAGE + "/"):
        eig = _eigentuemer(pfad)
        if not _root_ordner_0700(CODE_ABLAGE):
            return None
        if eig is None or _root_konto(eig[0]):
            return "Ablage des Code-Schutzes"
        # Das alte .git liegt fuer die Ruecknahme in vorher/ und behaelt dort den
        # Dienst als Eigentuemer (DEV 03.12.2026: 4230 Eintraege). Erreichen kann
        # der Dienst es nicht, beide Ordner darueber sind root:0700.
        return "Ablage des Code-Schutzes (Stand vor dem Einschalten)" if \
            pfad.startswith(CODE_ABLAGE + "/vorher/") and _root_ordner_0700(CODE_ABLAGE + "/vorher") and \
            _dienst_benutzer(eig[0]) and (stat.S_ISLNK(eig[2]) or not eig[2] & 0o7002) else None
    if not pfad.startswith(JARVIS_WURZEL) or not c.get("wert"):
        return None
    rel = pfad[len(JARVIS_WURZEL) + 1:]
    ordner = next((o for o in _BELEGT if rel == o or rel.startswith(o + "/")), None)
    was, name = _BELEGT.get(ordner, ("", ""))
    beleg, innen = c.get(was) if was else None, rel[len(ordner) + 1:] if ordner else ""
    if art == "entfernt":
        return name + " (entfernt)" if beleg is not None and c[was + "_neu"] and innen not in beleg else None
    eig = _eigentuemer(pfad)
    if eig is None or (not stat.S_ISLNK(eig[2]) and eig[2] & 0o7022):
        return None
    ausnahme = cs.ist_ausnahme(rel)
    soll_root = c["wert"] == "an" and not ausnahme
    if not (_root_konto(eig[0]) if soll_root else _dienst_benutzer(eig[0])):
        return None
    if art == "neu" and ausnahme:
        # Vom Broker angelegt, damit der Dienst dort schreiben kann
        if typ == "d" and c["neu"] and rel + "/" in cs.AUSNAHMEN:
            return "Ordner des Dienstes (Code-Schutz)"
        # Leer angelegte Ablage (code_schutz.ausnahmen_anlegen schreibt "{}")
        if typ == "f" and c["neu"] and rel in cs.AUSNAHMEN and rel.endswith(".json") and \
                _ohne_ausfuehrung(pfad) and _klein_lesen(_p(pfad), 64) == "{}\n":
            return "Ablage des Dienstes (Code-Schutz)"
        return None
    if beleg is not None and soll_root:
        if typ == "d":
            return name + " (Ordner)"
        ist = "-> " + os.readlink(_p(pfad)) if stat.S_ISLNK(eig[2]) else _sha256_datei(_p(pfad))
        return name + " (Pruefsumme)" if ist and beleg.get(innen) == ist else None
    # Nur der Eigentuemer hat gewechselt (und hoechstens Schreibrecht verloren)
    if art == "geaendert" and c["neu"] and merkmale & {"u", "g", "p"} and \
            merkmale <= {"u", "g", "p", "c", "m", "n", "b", "i", "A"}:
        return "Eigentuemer gewechselt (Code-Schutz %s)" % c["wert"]
    # In derselben Nacht umgelegt UND aktualisiert (DEV 03.12.2026: 213 Dateien):
    # den Eigentuemer erklaert der Schalter, den Inhalt nur der signierte Stand.
    if art == "geaendert" and typ == "f" and merkmale & {"u", "g"} and \
            merkmale <= {"u", "g", "p", "c", "m", "n", "b", "i", "A", "H"} and _eigentuemer_umgelegt(pfad, k) and \
            _rechte_ueblich(pfad, eig, (0o644, 0o755)):
        soll = (k.get("baum") or {}).get(rel)
        return "Jarvis-Stand (signiert; Eigentuemer nach Code-Schutz)" if soll and soll == _git_blob(_p(pfad)) else None
    return None


def _mail_verzeichnis(pfad: str) -> bool:
    """NEUES Verzeichnis, das mail_meldung als Elternordner seiner Datei
    angelegt hat (``_atomar`` -> mkdir), z. B. der Drop-in-Ordner der
    Ueberwachung (DEV 27.11.2026: "[neu] …jarvis-ueberwachung.service.d –
    gehoert keinem Paket", die Datei darin war erklaert). Erklaert nur, wenn:
    root:root, 0755 ohne Sonderbits, und JEDER Eintrag darin eine Datei ist,
    die mail_meldung byteweise so geschrieben hat (mindestens einer)."""
    import stat as _st
    e = _eigentuemer(pfad)
    if e is None or not _st.S_ISDIR(e[2]) or not (_root_konto(e[0]) and _root_gruppe(e[1])) \
            or (e[2] & 0o7777) != 0o755:
        return False
    try:
        namen = sorted(os.listdir(_p(pfad)))
    except OSError:
        return False
    return bool(namen) and all(_mail_erklaert(pfad + "/" + n) for n in namen)


def _kopie_hash(wurzel: Path) -> str | None:
    """Hash der Broker-Kopie wie broker_installieren.sh (``find -type f`` ohne
    __pycache__, Byte-Reihenfolge, ``sha256sum`` je Datei, davon sha256, 16
    Zeichen). STAND selbst entsteht NACH dem Hash und zaehlt nicht mit."""
    zeilen = []
    try:
        for d, _, dateien in os.walk(wurzel):
            for f in dateien:
                voll = Path(d) / f
                rel = "./" + voll.relative_to(wurzel).as_posix()
                if "/__pycache__/" in rel or rel == "./STAND" or voll.is_symlink():
                    continue
                zeilen.append((rel.encode("utf-8", "surrogateescape"), voll))
        zeilen.sort(key=lambda t: t[0])
        text = b"".join(hashlib.sha256(v.read_bytes()).hexdigest().encode() + b"  " + rel + b"\n"
                        for rel, v in zeilen)
    except OSError:
        return None
    return hashlib.sha256(text).hexdigest()[:16]


def _mail_erklaert(pfad: str) -> bool:
    """Datei, die backend/mail_meldung.py geschrieben hat – byteweise genau
    der dort vermerkte Stand (Pruefsumme). Ohne das Modul: nie erklaert."""
    try:
        try:
            from backend import mail_meldung  # type: ignore
        except ImportError:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            import mail_meldung  # type: ignore
    except Exception:  # noqa: BLE001
        return False
    if W and not mail_meldung.W:
        return False
    return mail_meldung.erklaert(pfad)


# ── Laufzeit des Servers ohne Debian-Regel (ECHT 04.12.2026) ─────────────────

# Warteschlange: Debians Regel nennt die Unterordner und Mails, erfasst ihr
# Auftauchen aber als "neu" – jede nicht sofort zugestellte Mail war ein Eintrag.
_POSTFIX_SCHLANGE = re.compile(r"^/var/spool/postfix/(?:defer|deferred|hold)/[0-9A-F](?:/[0-9A-F]{9,14})?$")
_POSTFIX_PID = re.compile(r"^/var/spool/postfix/pid/(?:unix|inet)\.(?P<name>[A-Za-z0-9:._-]+)$")
# Verlauf interaktiver Programme: waechst mit jeder Anmeldung, wird nie ausgefuehrt
_VERLAUF = re.compile(r"^/(?:root|home/[^/]+)/\.(?:bash_history|python_history|lesshst|viminfo|wget-hsts"
                      r"|sudo_as_admin_successful)$")
AUDIT_REGELN = "/etc/audit/audit.rules"
AUDIT_ORDNER = "/etc/audit/rules.d"
_AUDIT_LOG = re.compile(r"^/var/log/audit/audit\.log(?:\.\d+)?$")


def _postfix_benutzer(uid: int) -> bool:
    if W:
        return uid == os.getuid()
    try:
        import pwd
        return pwd.getpwuid(uid).pw_name == "postfix"
    except (KeyError, ImportError):
        return False


def _audit_regeln_soll() -> str | None:
    """Was ``augenrules`` aus rules.d zusammensetzt (Kommentare und Leerzeilen weg,
    -D, -b, -f zuerst, -e zuletzt). Die Teile selbst stehen einzeln im Bericht."""
    ordner = _p(AUDIT_ORDNER)
    if not _root_privat(ordner, 0o022):
        return None
    kopf, regeln = {"D": "", "b": "", "f": "", "e": ""}, []
    try:
        # "ls -v": Versionsreihenfolge (2 vor 10)
        namen = sorted((n for n in os.listdir(ordner) if n.endswith(".rules")),
                       key=lambda n: [(0, int(t), "") if t.isdigit() else (1, 0, t) for t in re.split(r"(\d+)", n) if t])
        zeilen = [z for n in namen for z in (ordner / n).read_text(errors="replace").splitlines()]
    except OSError:
        return None
    for z in zeilen:
        z = z.rstrip("\r")
        if not z or re.match(r"\s*#", z):
            continue
        m = re.match(r"\s*-(?:([ebf])|(D)\s*$)", z)
        if m:
            kopf[m.group(1) or "D"] = z
        else:
            regeln.append(z)
    return "\n".join(["## This file is automatically generated from " + AUDIT_ORDNER,
                      kopf["D"], kopf["b"], kopf["f"], *regeln, kopf["e"]]) + "\n"


def _audit_erklaert(art: str, pfad: str, k: dict) -> str | None:
    if not _root_ablage(pfad):
        return None
    if pfad == AUDIT_REGELN and art == "geaendert":
        soll = _audit_regeln_soll()
        return "Audit-Regeln (aus rules.d zusammengesetzt)" if soll and soll == _klein_lesen(_p(pfad)) else None
    if pfad == AUDIT_REGELN + ".prev":
        return "Audit-Regeln (vorige Fassung, wird nicht geladen)"
    if _AUDIT_LOG.match(pfad):
        # Nur, wenn auditd seit dem Stand wirklich gedreht hat: eine ohne Drehung
        # gekuerzte Datei ist eine verwischte Spur
        try:
            gedreht = os.stat(_p("/var/log/audit/audit.log.1")).st_mtime
        except OSError:
            return None
        return "Audit-Protokoll gedreht (auditd)" if gedreht >= float(k.get("basis_zeit") or 0) > 0 else None
    return None


# Einheiten, die eines unserer Skripte schreibt (ausgang.sh, firewall.sh). Vorher
# war jedes Ein- und Ausschalten des Ausgangsfilters ein Eintrag.
_EINHEIT = re.compile(r"^/etc/systemd/system/(?:(?P<ziel>[A-Za-z0-9@._-]+)\.wants/)?"
                      r"(?P<name>(?:jarvis-[a-z0-9-]+|ausgangsfilter)\.(?:service|timer))$")
SKRIPT_ORDNER = "deploy/security/"
# Umbenannte Einheiten: alter Name -> neuer. Das Skript entfernt die alte, bevor es
# die neue schreibt (ausgang.sh _alten_namen_abloesen) – erklaert ist das Entfernen
# nur, wenn die neue genau eine signierte Vorlage ist.
_UMBENANNT = {"jarvis-ausgang-namen.service": "ausgangsfilter.service"}


def _einheiten_vorlagen(k: dict) -> set:
    """Texte aller Einheiten in den SIGNIERTEN Skripten der Broker-Kopie, einmal
    je Abgleich. Eingesetzt werden nur Variablen mit fester Vorgabe im selben
    Skript – ein anderer Pfad im ExecStart ist damit ein anderer Text."""
    if "einheiten" in k:
        return k["einheiten"]
    texte: set = set()
    baum = _baum_fuer(KOPIE + "/x", k)[0] if k.get("baum") is not None else None
    for rel, blob in (baum or {}).items():
        if not rel.startswith(SKRIPT_ORDNER) or not rel.endswith(".sh") or _git_blob(_p(KOPIE + "/" + rel)) != blob:
            continue
        text = _klein_lesen(_p(KOPIE + "/" + rel)) or ""
        werte = {m.group(1): m.group(2) if m.group(2) is not None else m.group(3) for m in re.finditer(
            r'(?m)^([A-Z][A-Z0-9_]*)="(?:\$\{[A-Z0-9_]+:-([^"$}]*)\}|([^"$]*))"\s*$', text)}
        for m in re.finditer(r"(?ms)<<'?([A-Z][A-Z0-9]*)'?$\n(\[Unit\]$.*?^)\1$", text):
            texte.add(re.sub(r"\$\{?([A-Z][A-Z0-9_]*)\}?", lambda v: werte.get(v.group(1), v.group(0)), m.group(2)))
    k["einheiten"] = texte
    return texte


def _einheit_vorlage(datei: str, k: dict) -> str | None:
    """Text der Einheit, wenn sie root gehoert und genau eine signierte Vorlage ist."""
    if not _root_ablage(datei):
        return None
    text = _klein_lesen(_p(datei), 1 << 16)
    return text if text and text in _einheiten_vorlagen(k) else None


def _einheit_erklaert(art: str, typ: str, pfad: str, k: dict) -> str | None:
    m = _EINHEIT.match(pfad)
    if not m:
        return None
    if art == "entfernt":
        nach = _UMBENANNT.get(m.group("name"))
        if not nach or os.path.lexists(_p(pfad)):
            return None
        text = _einheit_vorlage("/etc/systemd/system/" + nach, k)
        if not text:
            return None
        if not m.group("ziel"):
            return "Einheit umbenannt in %s (signiertes Skript)" % nach if typ == "f" else None
        return "Startverweis der umbenannten Einheit %s" % nach if typ == "l" and \
            re.search(r"(?m)^WantedBy=%s$" % re.escape(m.group("ziel")), text) else None
    datei = "/etc/systemd/system/" + m.group("name")
    text = _einheit_vorlage(datei, k)
    if not text:
        return None
    if not m.group("ziel"):
        return "Einheit aus signiertem Skript" if typ == "f" else None
    try:
        ziel = os.path.normpath(os.path.join(os.path.dirname(pfad), os.readlink(_p(pfad))))
    except OSError:
        return None
    return "Startverweis einer Einheit aus signiertem Skript" if typ == "l" and ziel == datei and \
        re.search(r"(?m)^WantedBy=%s$" % re.escape(m.group("ziel")), text) else None


def _serverlauf(art: str, typ: str, pfad: str, k: dict) -> str | None:
    """Laufzeit des Servers, fuer die Debian keine passende Regel fuehrt. Rechte-
    und Eigentuemerwechsel hat einteilen vorher ausgeschlossen."""
    if _POSTFIX_SCHLANGE.match(pfad):
        if art == "entfernt":
            return "Warteschlange von Postfix"
        eig = _eigentuemer(pfad)
        # Postfix kennzeichnet eine fertige Mail mit dem x-Bit des Besitzers
        return "Warteschlange von Postfix" if eig is not None and _postfix_benutzer(eig[0]) and \
            not eig[2] & 0o7077 and typ == ("d" if stat.S_ISDIR(eig[2]) else "f") and \
            (stat.S_ISDIR(eig[2]) or stat.S_ISREG(eig[2])) else None
    m = _POSTFIX_PID.match(pfad)
    if m and typ == "f" and art == "neu" and m.group("name") in _postfix_dienste() and _ohne_ausfuehrung(pfad):
        return "Laufzeit von Postfix (Dienst aus master.cf)"
    if typ == "f" and art != "entfernt" and _VERLAUF.match(pfad) and _ohne_ausfuehrung(pfad):
        return "Verlauf der Shell"
    if typ == "f" and art != "entfernt" and pfad.startswith((AUDIT_REGELN, "/var/log/audit/")):
        return _audit_erklaert(art, pfad, k)
    return _einheit_erklaert(art, typ, pfad, k)


def _neu_im_bericht(eintraege: list) -> frozenset:
    """Pfade, die der Bericht als NEU fuehrt (Beleg fuer einen Kernelwechsel beim
    AppArmor-Cache, ``_aa_uebersetzt``)."""
    return frozenset(e.get("pfad", "") for e in eintraege if e.get("art") == "neu")


def _aimouse_quelle_signiert(eintraege: list, k: dict) -> bool:
    """Steht im Bericht eine AI-Maus-Quelldatei, die der signierte Stand erklaert?"""
    for e in eintraege:
        if not _AIMOUSE_QUELLE.match(e.get("pfad", "")):
            continue
        grund = einteilen(e, k)
        if grund and grund.startswith("Jarvis-Stand"):
            return True
    return False


def _aimouse_exe(pfad: str, k: dict) -> str | None:
    """Die neu gebaute AI-Maus-Anwendung – nur mit signiertem Anlass im selben Bericht."""
    if pfad != AIMOUSE_EXE or not k.get("aimouse_quelle_signiert"):
        return None
    p = _p(pfad)
    try:
        st = os.lstat(p)
        with open(p, "rb") as f:
            kopf = f.read(2)
    except OSError:
        return None
    # Regulaere Datei, kein s-/t-Bit, fuer Gruppe und andere nicht beschreibbar,
    # und eine Windows-Anwendung (jede PE-Datei beginnt mit "MZ")
    if not stat.S_ISREG(st.st_mode) or st.st_mode & 0o7022 or kopf != b"MZ":
        return None
    return "AI-Maus neu gebaut (signierter Quelltext im selben Bericht)"


def einteilen(e: dict, k: dict) -> str | None:
    """Grund, warum der Eintrag erklaert ist – oder ``None`` (nicht erklaert)."""
    pfad, art = e["pfad"], e["art"]
    typ, merkmale, groesse = _merkmale(e["attrs"])
    dp = k["dpkg"]
    # Rechte, Eigentuemer, Gruppe, Linkziel, ACL/xattr: nie "erklaert" durch
    # eine passende Pruefsumme – ein gesetztes SUID-Bit aendert keinen Inhalt.
    if pfad.startswith((JARVIS_WURZEL, CODE_ABLAGE)):
        grund = _code_schutz_erklaert(e, k)
        if grund:
            return grund
    if art == "geaendert":
        if merkmale == {"c"} and not groesse:
            return "nur Inode-Zeit (ctime)"
        # Nur Zeiten/Inode einer Datei: m erfasst Debian ausschliesslich mit den
        # Pruefsummen (StaticFile = m+c+Checksums), ohne "H" ist der Inhalt also
        # gleich (SentinelOne-Koederdateien, neu installierte Kopien, ECHT 25.11.)
        # Umgezogen (ECHT 04.12.2026, Datendisk: 24 Zertifikate mit "ci", Zeit
        # gleich): ohne "m" zaehlt nur, dass AIDE die Pruefsumme verglichen hat.
        if typ == "f" and merkmale <= {"m", "c", "i", "n"} and not groesse and \
                ("m" in merkmale or _inhalt_verglichen(e["attrs"])):
            return "Inhalt und Rechte unveraendert (nur Zeit/Inode)"
        # Ein Verzeichnis aendert Zeit, Linkzahl, Groesse und Blockzahl mit
        # seinem INHALT, und wer es atomar tauscht (Broker-Installation),
        # auch die Inode – die Eintraege darin stehen einzeln im Bericht.
        if typ == "d" and merkmale <= {"m", "c", "n", "b", "i"}:
            return "Verzeichnisinhalt"
        if typ == "f" and merkmale & {"p"}:
            rel_c = _code_rel(pfad)
            if rel_c is not None:
                return _code_rechte(pfad, rel_c, merkmale, k)
        eipp = _eipp_rechte(pfad, merkmale) if typ == "f" else None
        if eipp:
            return eipp
        if merkmale & {"p", "u", "g", "l", "A", "X", "E"}:
            return None
        if typ == "s" and merkmale <= {"m", "c", "i", "b", "n"}:
            if _SOCKET_NEU_ANGELEGT.match(pfad):
                return "Laufzeit-Socket neu angelegt"
            m_s = _POSTFIX_DIENST_SOCKET.match(pfad)
            if m_s and m_s.group("name") in _postfix_dienste():
                return "Postfix-Socket neu angelegt (Dienst aus master.cf)"
    if typ == "f" and art in ("neu", "geaendert") and _mail_erklaert(pfad):
        return "Jarvis-Mailversand (eigene Konfiguration)"
    if typ == "f":
        eigen = _eigene_erklaert(e, k)
        if eigen:
            return eigen
        if art == "geaendert" and _konten_art(pfad):
            return _konten_erklaert(pfad, k)
        if art == "geaendert" and _LOG_ROTATION.match(pfad):
            return "Protokoll neu geschrieben/rotiert"
        if art == "geaendert":
            lr = _logrotate_erklaert(pfad, k)
            if lr:
                return lr
        if art == "neu" and _LOG_SERIE.match(pfad) and _ohne_ausfuehrung(pfad):
            return "Protokollrotation (neue Fassung)"
        if art in ("neu", "entfernt") and _JOURNAL_ABBRUCH.match(pfad):
            if art == "entfernt":
                return "Journal nach hartem Neustart (von journald aufgeraeumt)"
            return "Journal nach hartem Neustart" if _journal_abbruch(pfad) else None
        if art == "entfernt" and _LOG_SERIE.match(pfad):
            return "Protokollrotation (aelteste Fassung entfernt)"
        for muster, name in ((_DPKG_SICHERUNG, "Sicherung der Paketdatenbank (dpkg-db-backup)"),
                             (_DEV_SICHERUNG, "Sicherung von dev_reset")):
            if muster.match(pfad):
                if art == "entfernt":
                    return name + " (entfernt)"
                return name if _root_ablage(pfad) else None
        if art == "geaendert" and _WIREPLUMBER.match(pfad):
            return "Desktop-Zustand (wireplumber)"
        if art == "neu" and pfad == DYNAMICMAPS and k.get("dpkg_seit_basis") and _paket_geaendert(k, "postfix"):
            # Paketskript von postfix legt die Datei mit einer Kopfzeile an;
            # jede andere Zeile wuerde eine Bibliothek in Postfix laden.
            try:
                zeilen = [z for z in _p(pfad).read_text(errors="replace").splitlines()
                          if z.strip() and not z.lstrip().startswith("#")]
            except OSError:
                return None
            return None if zeilen or not _ohne_ausfuehrung(pfad) else "Postfix: leeres dynamicmaps.cf (Paketskript)"
    lz = _serverlauf(art, typ, pfad, k)
    if lz:
        return lz
    if typ == "f" and art == "neu" and _ueberw_sperre(pfad):
        return "Sperrdatei der Serverueberwachung"
    if typ == "f":
        uu = _uu_kept_back(art, pfad, k)
        if uu:
            return uu
        aa = _apparmor_erklaert(art, pfad, k)
        if aa:
            return aa
        if art in ("neu", "geaendert"):
            ucf = _ucf_erklaert(pfad, k)
            if ucf:
                return ucf
    aa_o = _aa_ordner_erklaert(art, typ, pfad, k)
    if aa_o:
        return aa_o
    if typ == "d" and art == "neu" and pfad == DEV_ABLAGE and _root_ordner_0700(pfad):
        return "Ablage der Sicherungen von dev_reset"
    if typ == "d" and art == "neu" and _mail_verzeichnis(pfad):
        return "Jarvis-Mailversand (Ordner der eigenen Konfiguration)"
    if art == "neu" and _AIDE_ALTORDNER.match(pfad):
        e_ = _eigentuemer(pfad)
        return "Arbeitsordner der AIDE-Pruefung" if e_ is not None and _aide_benutzer(e_[0]) else None
    if typ == "f" and art in ("neu", "geaendert"):
        exe = _aimouse_exe(pfad, k)
        if exe:
            return exe
        info = _info_erklaert(pfad, k)
        if info:
            return info
        veeam = _veeam_crontab_erklaert(pfad, k)
        if veeam:
            return veeam
        dr = _dev_reset_kopie(pfad, k)
        if dr:
            return dr
    rel = _code_rel(pfad)
    if rel is not None:
        # Ohne lesbare signierte Quelle erklaert der Jarvis-Stand nichts – auch
        # nicht ueber den Commit der Kopie (der liegt in derselben Quelle).
        if k.get("baum") is None:
            return None
        baum, info = _baum_fuer(pfad, k)
        if rel == "STAND" and pfad.startswith(KOPIE + "/"):
            try:
                stand = json.loads(_p(pfad).read_text())
            except (OSError, ValueError):
                return None
            if str(stand.get("commit", ""))[:12] == info:
                return "Jarvis-Stand (Installationsvermerk)"
            # Modus 'lokal' (DEV) traegt keinen Commit (DEV 27.11.2026: STAND
            # stand nach jeder Installation in der Mail). Erklaert, wenn der
            # Vermerk genau die installierte Kopie beschreibt – deren Dateien
            # werden einzeln gegen den signierten Stand geprueft.
            h = str(stand.get("hash", ""))
            wurzel = _p("/usr/local/lib/jarvis-broker")
            return "Jarvis-Stand (Installationsvermerk, Inhalt nachgerechnet)" if \
                stand.get("quelle") == "lokal" and h and h == _kopie_hash(wurzel) else None
        if art == "entfernt":
            enthalten = rel in baum or any(r.startswith(rel + "/") for r in baum)
            return None if enthalten else "Jarvis-Stand (im signierten Stand entfernt)"
        if typ == "d":
            return "Jarvis-Stand (Verzeichnis)" if any(r.startswith(rel + "/") for r in baum) else None
        if typ == "f":
            return "Jarvis-Stand (signiert)" if baum.get(rel) and baum.get(rel) == _git_blob(_p(pfad)) else None
        return None
    m = _PYC.match(pfad)
    rc = _rc_verweis(art, typ, pfad, k) or _postfix_laufzeit(art, typ, pfad, k)
    if rc:
        return rc
    if typ == "f" and art in ("neu", "geaendert"):
        kopie = _postfix_kopie(pfad, k)
        if kopie:
            return kopie
    if art in ("neu", "geaendert"):
        if typ == "f" and pfad in dp["md5"]:
            soll, paket = dp["md5"][pfad]
            return ("Paket %s" % paket) if _md5_datei(_p(pfad)) == soll else None
        if typ == "f" and pfad in dp["conff"]:
            soll, paket = dp["conff"][pfad]
            return ("Konfiguration von %s (Paketstand)" % paket) if _md5_datei(_p(pfad)) == soll else None
        if typ != "f" and pfad in dp["liste"]:
            return "Paket %s" % dp["liste"][pfad]
        if m and (m.group("dir") + "/" + m.group("name") + ".py") in dp["liste"]:
            return "Bytecode zu Paket %s" % dp["liste"][m.group("dir") + "/" + m.group("name") + ".py"]
        if typ == "f":
            quelle = _kopie_quelle(pfad)
            if quelle and quelle in dp["md5"] and _md5_datei(_p(pfad)) == dp["md5"][quelle][0]:
                return "Paket %s (Kopie von %s)" % (dp["md5"][quelle][1], quelle)
        if k.get("dpkg_seit_basis") and _PAKETVERWALTUNG.match(pfad):
            return "Paketverwaltung"
        return None
    # entfernt
    basis = k.get("basis") or {}
    paket = (basis.get("pfade") or {}).get(pfad)
    if paket and _paket_geaendert(k, paket):
        return "entfernt mit Update von %s" % paket
    # Ohne Dateiliste von damals (keine Basis): das Verzeichnis gehoert GENAU
    # einem Paket, und das wurde seither aktualisiert (ECHT 25.11.2026:
    # changelog.Debian.amd64.gz eines binNMU, die neue Fassung hat keinen).
    if not paket and typ == "f":
        eltern = pfad.rsplit("/", 1)[0]
        ep = dp["liste"].get(eltern)
        if ep and dp.get("liste_n", {}).get(eltern) == 1 and _paket_geaendert(k, ep) \
                and not (k.get("basis") or {}).get("pfade"):
            return "entfernt mit Update von %s (Verzeichnis des Pakets)" % ep
    if m:
        quelle = m.group("dir") + "/" + m.group("name") + ".py"
        qp = (basis.get("pfade") or {}).get(quelle) or dp["liste"].get(quelle)
        if qp and (_paket_geaendert(k, qp) or quelle not in dp["liste"]):
            return "Bytecode zu Paket %s" % qp
    if k.get("dpkg_seit_basis") and _PAKETVERWALTUNG.match(pfad):
        return "Paketverwaltung"
    return None


def warum_offen(e: dict, k: dict) -> str:
    """Kurzer Grund, warum ein Eintrag NICHT erklaert ist – fuer die Durchsicht.
    Der wichtigste Fall zuerst: eine Paketdatei, deren Inhalt nicht mehr der
    des Pakets ist."""
    pfad, art = e["pfad"], e["art"]
    typ, merkmale, _ = _merkmale(e["attrs"])
    dp = k["dpkg"]
    if art == "geaendert" and merkmale & {"p", "u", "g"}:
        return "Rechte oder Eigentuemer geaendert"
    if art == "geaendert" and "l" in merkmale:
        return "Linkziel geaendert"
    if art != "entfernt" and pfad in dp["md5"]:
        return "Inhalt weicht von Paket %s ab" % dp["md5"][pfad][1]
    if art != "entfernt" and pfad in dp["conff"]:
        return "Konfiguration von %s lokal geaendert" % dp["conff"][pfad][1]
    if pfad == AIMOUSE_EXE and art != "entfernt":
        return ("AI-Maus-Anwendung geaendert, ohne Aenderung am signierten AI-Maus-Quelltext im selben Bericht"
                if not k.get("aimouse_quelle_signiert") else "AI-Maus-Anwendung: Dateiart oder Rechte unerwartet")
    if _code_rel(pfad) is not None:
        qn = k.get("quelle_nachziehen") or {}
        zusatz = "" if qn.get("ok", True) else "; Quelle nicht auf den installierten Stand %s gebracht: %s" % (
            qn.get("stand", "?"), qn.get("grund", "?"))
        if k.get("baum") is None:
            return "Jarvis-Code nicht pruefbar (%s%s)" % (k.get("baum_info", ""), zusatz)
        if pfad.startswith(KOPIE + "/"):
            kb = k.get("kopie") or {}
            if kb.get("info"):
                return "weicht vom signierten Stand der Broker-Kopie ab (%s)" % kb["info"]
            if kb.get("grund"):
                zusatz += "; " + kb["grund"]
        return "weicht vom signierten Stand der Broker-Quelle ab (%s%s)" % (k.get("baum_info", ""), zusatz)
    if art == "entfernt":
        return "entfernt, keinem aktualisierten Paket zuzuordnen"
    return "gehoert keinem Paket" if art == "neu" else "geaendert, gehoert keinem Paket"


# ── Arbeitsstand auf dem Entwicklungsserver ──────────────────────────────────

def entwicklungsserver() -> bool:
    """Steht ``QUELLE=lokal`` in der root-eigenen broker.conf?

    Gelesen wie in broker_installieren.sh (letzte gueltige Zeile gilt, fremd
    beschreibbare Datei zaehlt nicht). Im Zweifel nein: dann wird gemailt."""
    pfad = _p(BROKER_KONF)
    if not _root_privat(pfad, 0o022):
        return False
    quelle = ""
    try:
        for zeile in pfad.read_bytes().decode(errors="replace").split("\n"):  # nur an \n (Befund R1)
            m = re.fullmatch(r'QUELLE="?(github|lokal)"?', zeile)
            if m:
                quelle = m.group(1)
    except OSError:
        return False
    return quelle == "lokal"


# Lesart des Schalters AIDE_PRUEFUNG – GENAU dieselbe wie aide_pruefung_aus() in
# deploy/security/system_haertung.sh (Review 2026-12-20: bis dahin wertete die
# Shell die letzte Zeile mit beliebigem Wert, Python nur die letzte "gueltige" –
# bei "aus" gefolgt von einem Tippfehler war die Pruefung hier aus und dort an).
# tests/test_system_haertung.py fuehrt BEIDE Seiten ueber eine Tabelle aus.
#   * Datei: gewoehnliche Datei, kein Verweis, Eigentuemer root (Testmodus: der
#     Aufrufer), nicht gruppen- oder fremdbeschreibbar – sonst an.
#   * Massgeblich ist die LETZTE Zeile, die den Schluessel setzt
#     (Zeilenanfang, Leerzeichen/Tab, AIDE_PRUEFUNG, Leerzeichen/Tab, "="),
#     ohne ein abschliessendes CR. Zeilen werden NUR an LF getrennt, Bytes
#     zaehlen einzeln (kein Zeichensatz).
#   * Aus nur, wenn genau diese Zeile aus bzw. "aus" traegt (Leerzeichen/Tab
#     drumherum erlaubt). Alles andere – Kommentar dahinter, 'aus', AUS,
#     Tippfehler, leerer Wert – heisst an: im Zweifel wird geprueft.
_AIDE_SCHLUESSEL = re.compile(r"[ \t]*AIDE_PRUEFUNG[ \t]*=")
_AIDE_AUS = re.compile(r'[ \t]*AIDE_PRUEFUNG[ \t]*=[ \t]*(?:aus|"aus")[ \t]*')


def aktiv() -> bool:
    """Ist die Integritaetspruefung eingeschaltet (Vorgabe: ja)?

    Aus nur mit ``AIDE_PRUEFUNG=aus`` in der root-eigenen broker.conf (Lesart
    oben, gleich mit system_haertung.sh). Fehlt die Datei, ist sie unlesbar,
    kein gewoehnliche Datei oder fremd beschreibbar, wird geprueft – ein
    Schalter, den der Dienst selbst umlegen koennte, waere keiner."""
    return aktiv_aus(_p(BROKER_KONF), os.getuid() if W else 0)


def aktiv_aus(pfad, eigner: int = 0) -> bool:
    """Die EINE Lesart des Schalters fuer eine bestimmte Datei – auch
    ``ueberwachung.aide_aktiv`` liest ueber sie (sonst urteilten Zahnrad und
    Abgleich bei derselben broker.conf verschieden). ``eigner`` = verlangter
    Eigentuemer (root; nur Tests geben das eigene Konto an)."""
    try:
        fd = os.open(str(pfad), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return True
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != eigner or st.st_mode & 0o022:
            return True
        teile = []
        while True:
            stueck = os.read(fd, 65536)
            if not stueck:
                break
            teile.append(stueck)
    except OSError:
        return True
    finally:
        os.close(fd)
    letzte = None
    for zeile in b"".join(teile).decode("latin-1").split("\n"):
        if _AIDE_SCHLUESSEL.match(zeile):
            letzte = zeile
    if letzte is None:
        return True
    if letzte.endswith("\r"):
        letzte = letzte[:-1]
    return _AIDE_AUS.fullmatch(letzte) is None


def schalter_lesen() -> dict:
    try:
        d = json.loads(_p(SCHALTER).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def schalten(an: bool, wer: str, aufrufer: str = "") -> dict:
    """Pruefung ein- oder ausschalten: broker.conf (ueber das Register der
    eigenen Dateien), Zeitgeber, Vermerk des Startverweises (sonst waere er
    nach dem Wiedereinschalten selbst ein Befund). Den Freigabe-Code prueft der
    Aufrufer (meta.py)."""
    wer = re.sub(r"\s+", " ", "".join(c if c.isprintable() else " " for c in str(wer or "?"))).strip()[:120]
    aufrufer = _aufrufer(aufrufer)
    if bool(an) == aktiv():
        return {"ok": True, "aktiv": bool(an), "unveraendert": True}
    ha, ed = _ha(), _ed()
    vorher = ha.aufnehmen([ZEITGEBER_LINK])
    try:
        with ed.schreibt(BROKER_KONF):
            _mm()._konf_schreiben({"AIDE_PRUEFUNG": "an" if an else "aus"})
    except Exception as ex:  # noqa: BLE001
        return {"ok": False, "fehler": "Schalter nicht gespeichert: %s" % ex}
    rc, out = _systemctl("enable" if an else "disable", "--now", ZEITGEBER)
    ha.vermerken(vorher, ha.aufnehmen([ZEITGEBER_LINK]),
                 "Integritaetspruefung %s (Oberflaeche)" % ("eingeschaltet" if an else "ausgeschaltet"), wer)
    try:
        ziel = _p(SCHALTER)
        ziel.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        ziel.write_text(json.dumps({"aktiv": bool(an), "wer": wer, "wer_quelle": WER_QUELLE, "aufrufer": aufrufer,
                                    "zeit": _jetzt()}), encoding="utf-8")
    except OSError:
        pass
    _protokoll("AIDE-Pruefung %s von %s%s" % ("eingeschaltet" if an else "ausgeschaltet", _wer_angabe(wer, aufrufer),
                                               "" if rc == 0 else " (Zeitgeber: %s)" % out[-200:]))
    erg = {"ok": True, "aktiv": aktiv()}
    if rc != 0:
        erg["hinweis"] = "Zeitgeber nicht umgestellt: %s" % out[-200:]
    return erg


def ausschalten_melden(wer: str, sprache: str | None = None, aufrufer: str = "") -> str | None:
    """Eine Mail "Integritaetspruefung ausgeschaltet" (Quelle aide). Ohne Wirkung
    im Testmodus; wirft nie. Rueckgabe: Fehlergrund oder None."""
    if W:
        return None
    try:
        mm = _mm()

        def t(key, vorgabe, **w):
            return mm.text(key, vorgabe, sprache, **w)
        name = re.sub(r"\s+", " ", "".join(c if c.isprintable() else " " for c in str(wer or "?"))).strip()[:120]
        mm.senden("aide", t("mvm.aide_aus_betreff", "AIDE: Integritätsprüfung ausgeschaltet"),
                  t("mvm.aide_aus_text", "{wer} hat die Integritätsprüfung (AIDE) ausgeschaltet. Der Server wird "
                    "nicht mehr auf veränderte Dateien geprüft. Melden Sie sich, wenn Sie das nicht kennen.",
                    wer=name) + "\n\n" + _mail_angabe(t, aufrufer) + "\n")
        return None
    except Exception as ex:  # noqa: BLE001
        return str(ex)


def _kopie_wie_installiert(k: dict) -> bool:
    """Ist die Broker-Kopie noch genau das, was der Installer aus /opt/jarvis
    geholt hat (Hash im root-eigenen STAND)? Einmal je Abgleich gerechnet."""
    if "kopie_wie_installiert" not in k:
        wurzel, ok = _p(KOPIE), False
        try:
            stand = json.loads((wurzel / "STAND").read_text())
            h = str(stand.get("hash") or "") if isinstance(stand, dict) and stand.get("quelle") == "lokal" else ""
            ok = bool(h) and h == _kopie_hash(wurzel)
        except (OSError, ValueError):
            pass
        k["kopie_wie_installiert"] = ok
    return k["kopie_wie_installiert"]


def _arbeitsstand(e: dict, k: dict) -> bool:
    """Nicht erklaerter Eintrag, der auf einem Entwicklungsserver nur noch nicht
    eingecheckter Jarvis-Code ist – bleibt offen, loest aber keine Mail aus.

    WARUM (DEV 02.12.2026, "wieder eine voellig ueberfluessige Mail"): ein
    ``c+p`` um 21:38 legte fuenf Dateien eines parallelen Arbeitsstands zurueck,
    eingecheckt wurden sie um 05:58 – dazwischen lag die naechtliche Pruefung.
    Auf einem Entwicklungsserver liegt fast jede Nacht solcher Stand.

    Inhalt und uebliche Code-Rechte (644/755, dazu 664/775 mit eigener Gruppe):
    ein ``scp`` setzt 664 auf 644, und genau diese eine Datei hielt am 03.12.2026
    die Mail fuer 143 andere offen. Andere Rechte, ein anderer Eigentuemer,
    s-Bits, ACLs, Links und alles ausserhalb des Codes bleiben ein Befund mit
    Mail, ebenso die signierte Quelle selbst und eine Broker-Kopie, die nicht
    mehr die installierte ist."""
    if not k.get("entwicklung") or k.get("baum") is None:
        return False
    pfad, art = e["pfad"], e["art"]
    typ, merkmale, _ = _merkmale(e["attrs"])
    if typ not in ("f", "d"):
        return False
    # Eigentuemer vom Code-Schutz umgelegt: bleibt Arbeitsstand, mit Rechtepruefung
    if merkmale & {"u", "g"} and art == "geaendert" and _eigentuemer_umgelegt(pfad, k):
        merkmale = (merkmale - {"u", "g"}) | {"p"}
    if art == "geaendert" and (typ != "f" or merkmale & {"u", "g", "l", "X", "E"}):
        return False
    if art != "entfernt":
        eig = _eigentuemer(pfad)
        if eig is None or eig[2] & 0o7002 or \
                not (stat.S_ISREG(eig[2]) if typ == "f" else stat.S_ISDIR(eig[2])):
            return False
        if merkmale & {"p", "A"} and art == "geaendert" and \
                not _rechte_ueblich(pfad, eig, (0o644, 0o664, 0o755, 0o775)):
            return False
    if pfad.startswith(KOPIE + "/"):
        return _kopie_wie_installiert(k)
    if not pfad.startswith("/opt/jarvis/"):
        return False
    rel = pfad[len("/opt/jarvis/"):]
    if rel in k["baum"]:
        return True
    # Neue Datei nur in einem Code-Ordner des Stands (data/ haelt Betriebsdaten,
    # venv/, vendor/ und .git kennt der Stand nicht)
    oben = rel.split("/", 1)[0] + "/"
    return oben != "data/" and any(r.startswith(oben) for r in k["baum"])


# ── Eingriffe von Hand mit Vermerk (backend/hand_aenderung.py) ───────────────

def _ha():
    try:
        from backend import hand_aenderung  # type: ignore
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import hand_aenderung  # type: ignore
    return hand_aenderung


def _hand_vermerk(e: dict, k: dict) -> dict | None:
    """``{zeit, wer, grund, heikel}`` des Eingriffs, der den Eintrag traegt.

    WARUM ERKLAERT (ECHT 04.12.2026, Betreiber: er sei nicht dazu da, fremde
    Arbeiten nachzusehen): 63 von 105 offenen Eintraegen waren vermerkte
    Eingriffe mit Auftrag, Urheber und Zeit. Sie hielten die Uebernahme auf und
    standen in einer Liste zum Durchsehen, obwohl die Antwort danebenstand."""
    try:
        ha, ed = _ha(), _ed()
        pfad, art = e["pfad"], e["art"]
        _typ, merkmale, _g = _merkmale(e["attrs"])
        teile = (k.get("sha256") or {}).get(pfad) or ["", ""]
        alt, neu = ed.aus_aide(teile[0]), ed.aus_aide(teile[1])
        # Inhalt geaendert, aber die Pruefsummen fehlen im Bericht: nicht belegbar
        if art == "geaendert" and "H" in merkmale and not (alt and neu):
            return None
        andere = [(u[0], u[1]) for u in (ed.lesen().get(pfad, []) if pfad in ed.PFADE else [])
                  if isinstance(u, list) and len(u) == 3]
        v = ha.vermerk(pfad, art, alt, neu, bool(merkmale & {"p", "u", "g", "l", "A", "X", "E"}),
                       float(k.get("basis_zeit") or 0), andere)
        if not v:
            return None
        eig = _eigentuemer(pfad)
        heikel = bool(ha.IMMER_MELDEN.search(pfad)) or (
            eig is not None and stat.S_ISREG(eig[2]) and bool(eig[2] & 0o6002))
        return {"zeit": float(v["zeit"]), "wer": str(v.get("wer", "?")), "grund": str(v.get("grund", "?")),
                "heikel": heikel}
    except Exception:  # noqa: BLE001 - im Zweifel ohne Vermerk, dann wird gemailt
        return None


VERMERKT_PFADE = 20


def _vermerkt_sammeln(liste: list, v: dict, pfad: str) -> None:
    """Ein Eintrag je Eingriff (Grund und Urheber), nicht je Datei. Ein Auftrag
    ueber mehrere SSH-Sitzungen bleibt EINER – die Einheit zaehlt nicht mit."""
    wer = re.sub(r"\b(?:einheit|sitzung)=\S+\s*", "", v["wer"]).strip()
    g = next((g for g in liste if (g["grund"], g["wer"]) == (v["grund"], wer)), None)
    if g is None:
        g = {"grund": v["grund"], "wer": wer, "zeit": v["zeit"], "heikel": False, "n": 0, "pfade": [], "heikle_pfade": []}
        liste.append(g)
    g["zeit"], g["heikel"], g["n"] = max(g["zeit"], v["zeit"]), g["heikel"] or v["heikel"], g["n"] + 1
    ziel = g["heikle_pfade" if v["heikel"] else "pfade"]
    if len(ziel) < VERMERKT_PFADE:
        ziel.append(pfad)


# ── Zustand, Sperre, Uebernahme ──────────────────────────────────────────────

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


def zustand_lesen() -> dict:
    try:
        return json.loads(_p(ZUSTAND).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _zustand_schreiben(z: dict) -> None:
    ziel = _p(ZUSTAND)
    ziel.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = ziel.with_name(ziel.name + ".tmp")
    tmp.write_text(json.dumps(z, ensure_ascii=False, indent=1), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, ziel)


def _konten_kandidat_schreiben(konten: dict | None) -> None:
    """Kontenstand zum Zeitpunkt der Pruefung – wird erst mit der Uebernahme
    Teil der Basis (sonst stuende darin ein Stand, den aide.db nicht kennt)."""
    ziel = _p(KONTEN_KANDIDAT)
    ziel.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = ziel.with_name(ziel.name + ".tmp")
    tmp.write_text(json.dumps(konten), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, ziel)


def _konten_kandidat_lesen() -> dict | None:
    try:
        d = json.loads(_p(KONTEN_KANDIDAT).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def _db_uebernehmen(sha_soll: str) -> str:
    """aide.db.new -> aide.db, wenn es GENAU die geprueft Fassung ist.
    Leerer Text = ok, sonst der Grund. Der alte Stand bleibt als aide.db.vorher."""
    neu, alt = _p(DB_NEU), _p(DB)
    if _sha256_datei(neu) != sha_soll:
        return "aide.db.new hat sich seit der Pruefung geaendert"
    try:
        vorlage = os.stat(alt) if alt.exists() else os.stat(neu)
        if alt.exists():
            _p(ZUSTAND_DIR).mkdir(mode=0o700, parents=True, exist_ok=True)
            shutil.copyfile(alt, _p(DB_VORHER))
            os.chmod(_p(DB_VORHER), 0o600)
        tmp = alt.with_name(alt.name + ".jarvis-tmp")
        shutil.copyfile(neu, tmp)
        os.chmod(tmp, 0o600)
        if not W:
            os.chown(tmp, vorlage.st_uid, vorlage.st_gid)
            if _p(DB_VORHER).exists():
                os.chown(_p(DB_VORHER), vorlage.st_uid, vorlage.st_gid)
        os.replace(tmp, alt)
    except OSError as ex:
        return "Uebernahme gescheitert: %s" % ex
    if _sha256_datei(alt) != sha_soll:
        return "aide.db nach der Uebernahme nicht die gepruefte Fassung"
    return ""


def abgleichen() -> dict:
    """Den letzten Bericht einteilen und bei sauberem Ergebnis uebernehmen."""
    jetzt = _jetzt()
    z = {"zeit": jetzt, "zustand": "fehler", "grund": "", "bericht": {}, "erklaert": {},
         "offen": [], "offen_anzahl": 0, "kennung": "", "db_neu_sha": ""}
    try:
        text = _p(BERICHT).read_text(errors="replace")
    except OSError as ex:
        z["grund"] = "Bericht nicht lesbar: %s" % ex
        return z
    b = bericht_lesen(text)
    z["bericht"] = {"start": b["start"], "ende": b["ende"], "summe": b["summe"]}
    if not b["vollstaendig"]:
        z["grund"] = "Bericht unvollstaendig oder unbekannt aufgebaut – nichts uebernommen"
        return z
    neu = _p(DB_NEU)
    try:
        mneu = os.stat(neu).st_mtime
    except OSError:
        z["grund"] = "aide.db.new fehlt"
        return z
    # Der neue Stand muss aus DIESEM Lauf stammen (zwischen Start und Ende).
    if b["start"] is None or not (b["start"] - 5 <= mneu <= (b["ende"] or jetzt) + 120):
        z["grund"] = "aide.db.new passt zeitlich nicht zum Bericht"
        return z
    z["db_neu_sha"] = _sha256_datei(neu) or ""
    z["kennung"] = hashlib.sha256((z["db_neu_sha"] + text).encode("utf-8", "replace")).hexdigest()[:16]
    basis_zeit = None
    try:
        basis_zeit = os.stat(_p(DB)).st_mtime
    except OSError:
        pass
    k = kontext_laden((basis_lesen() or {}).get("zeit") or basis_zeit)
    k["basis_zeit"] = (basis_lesen() or {}).get("zeit") or basis_zeit
    k["sha256"] = b.get("sha256") or {}
    konten = konten_lesen()
    _konten_kandidat_schreiben(konten)
    z["quelle"] = k["baum_info"] if k["baum"] is not None else ("nicht verwendet: " + k["baum_info"])
    z["quelle_nachziehen"] = k.get("quelle_nachziehen") or {}
    # Gegen welchen Commit die Broker-Kopie verglichen wurde (fehlt: wie die Quelle)
    kb = k.get("kopie") or {}
    if kb:
        z["kopie"] = kb.get("info") or ("nicht verwendet: " + str(kb.get("grund", "")))
    k["neu_im_bericht"] = _neu_im_bericht(b["eintraege"])
    k["aimouse_quelle_signiert"] = _aimouse_quelle_signiert(b["eintraege"], k)
    offen, z["vermerkt"], z["ki_frei"], urteile = [], [], [], _ki_urteile_lesen()
    z["angenommen"], angenommen = [], _angenommen_lesen()
    for e in b["eintraege"]:
        grund = einteilen(e, k)
        if grund is None:
            hv = _hand_vermerk(e, k)
            if hv:
                _vermerkt_sammeln(z["vermerkt"], hv, e["pfad"])
                z["erklaert"]["vermerkter Eingriff"] = z["erklaert"].get("vermerkter Eingriff", 0) + 1
                continue
            o = dict(e, warum=warum_offen(e, k), id=_abdruck(e, k["sha256"]))
            # Berichtete neue Pruefsumme (hex, "" = nicht berichtet): die
            # Einzeluebernahme vergleicht sie mit der Datei (Befund Q6)
            o["sha_neu"] = _ed().aus_aide(((k["sha256"] or {}).get(e["pfad"]) or ["", ""])[-1]) or ""
            ang = angenommen.get(o["id"])
            if ang:
                if _angenommen_gilt(o, ang):
                    z["angenommen"].append(_angenommen_anzeige(o, ang))
                    z["erklaert"]["einzeln übernommen"] = z["erklaert"].get("einzeln übernommen", 0) + 1
                    continue
                o["warum"] = "nach der Einzelübernahme erneut verändert – " + o["warum"]
            if _arbeitsstand(e, k):
                o["arbeitsstand"] = True
                o["warum"] = "Arbeitsstand, noch nicht eingecheckt (Entwicklungsserver) – " + o["warum"]
            elif _ki_anwenden(o, urteile.get(o["id"])):
                z["ki_frei"].append(o)
                continue
            offen.append(o)
        else:
            schluessel = grund.split(" ", 1)[0] if grund.startswith(("Paket ", "Bytecode", "Konfiguration")) else grund
            z["erklaert"][schluessel] = z["erklaert"].get(schluessel, 0) + 1
    z["offen_anzahl"] = len(offen)
    # Davon nur Arbeitsstand eines Entwicklungsservers: angezeigt, nicht gemailt
    z["arbeitsstand"] = sum(1 for o in offen if o.get("arbeitsstand"))
    # Abdruck JEDES zu meldenden Eintrags (auch jenseits von OFFEN_MAX): daran
    # erkennt mail_melden, ob seit der letzten Mail etwas NEUES dazukam.
    # Die neue Pruefsumme gehoert dazu – eine erneut geaenderte Datei ist neu.
    z["abdruecke"] = sorted({o["id"] for o in offen if not o.get("arbeitsstand")})
    # Die schwersten zuerst: wird die Liste gekuerzt, fallen nie sie heraus.
    rang = ("Rechte", "Linkziel", "Inhalt weicht", "Konfiguration")
    offen.sort(key=lambda o: len(rang) + 1 if o.get("arbeitsstand") else
               next((i for i, r in enumerate(rang) if o["warum"].startswith(r)), len(rang)))
    z["offen"] = offen[:OFFEN_MAX]
    # Lief dpkg WAEHREND der Pruefung, passen Bericht und Paketstand nicht
    # sicher zueinander – dann nie automatisch uebernehmen.
    # history.log hat Sekunden: ein Lauf, der in DERSELBEN Sekunde endet, in der
    # die Pruefung beginnt, zaehlt mit (fail-closed); der Lauf, der die Pruefung
    # ausgeloest hat, endet davor (DEV 24.11.2026: apt 09:31:17, AIDE 09:31:18 –
    # mit "Start - 1" fing die Bedingung genau ihn).
    waehrend = [l for l in k["laeufe"] if l[1] >= b["start"] and l[0] <= jetzt]
    if waehrend:
        z["grund"] = "Paketverwaltung lief waehrend oder nach der Pruefung"
    if not b["eintraege"]:
        z["zustand"] = "unveraendert"
        return z
    if offen or waehrend:
        z["zustand"] = "offen"
        _ki_vorbereiten(z, k)
        return z
    fehler = _db_uebernehmen(z["db_neu_sha"])
    if fehler:
        z["zustand"], z["grund"] = "fehler", fehler
        return z
    basis_schreiben(basis_zur_pruefung(k["dpkg"], b["start"], k.get("basis")), b["start"], konten)
    z["zustand"], z["uebernommen_von"], z["uebernommen_zeit"] = "uebernommen", "automatisch", _jetzt()
    _ki_urteile_schreiben({})
    _angenommen_schreiben({})
    return z


# ── KI-Pruefung der offenen Eintraege (backend/aide_ki.py) ───────────────────

def _ki():
    try:
        from backend import aide_ki  # type: ignore
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import aide_ki  # type: ignore
    return aide_ki


def _ki_urteile_lesen() -> dict:
    try:
        d = json.loads(_p(KI_URTEILE).read_text(encoding="utf-8"))
        return {a: u for a, u in d.items() if isinstance(u, dict)} if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _ki_urteile_schreiben(d: dict) -> None:
    ziel = _p(KI_URTEILE)
    if not d:
        ziel.unlink(missing_ok=True)
        return
    tmp = ziel.with_name(ziel.name + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, ziel)


def _ki_anwenden(o: dict, urteil: dict | None) -> bool:
    """Urteil an den Eintrag schreiben. ``True``: erledigt – nur, was die Schranke
    ``darf_freigeben`` JETZT zulaesst (bei jedem Abgleich neu gemessen)."""
    if not urteil:
        return False
    o["ki"], o["ki_harmlos"] = str(urteil.get("grund") or ""), urteil.get("harmlos") is True
    try:
        return o["ki_harmlos"] and bool(o["ki"]) and _ki().darf_freigeben(o)
    except Exception:  # noqa: BLE001 - im Zweifel bleibt der Eintrag offen
        return False


def _ki_vorbereiten(z: dict, k: dict) -> None:
    """Offene Eintraege ohne Urteil samt Belegen fuer den Dienst bereitstellen."""
    fragen = [o for o in z["offen"] if not o.get("arbeitsstand") and "ki" not in o]
    if not fragen:
        return
    try:
        ki = _ki()
        if not ki.eingeschaltet():
            return
        # Der Arbeitsstand steht hinten in der (gekuerzten) Liste und wird nie gefragt
        gezeigt = sum(1 for o in z["offen"] if not o.get("arbeitsstand"))
        if len(fragen) > ki.MAX_EINTRAEGE or gezeigt < z["offen_anzahl"] - z["arbeitsstand"]:
            z["ki"] = {"stand": "zu_viele"}
            return
        for o in fragen:
            o["merkmale"] = ki.merkmale(o)
        z["belege"] = ki.belege(fragen, float(k.get("basis_zeit") or 0), _apt_bloecke(), z["vermerkt"])
        z["ki"] = {"stand": "wartet", "bis": _jetzt() + ki.FRIST_S, "n": len(fragen)}
    except Exception as ex:  # noqa: BLE001 - dann geht die Mail ohne Einschaetzung hinaus
        z.pop("belege", None)
        z["ki"] = {"stand": "fehler", "grund": str(ex)[:200]}


def _frist_stellen(kennung: str) -> bool:
    """Zeitgeber, der die Mail ohne Urteil verschickt, wenn keines kommt."""
    if W:
        return True
    try:
        r = subprocess.run(["systemd-run", "--quiet", "--collect", "--unit=jarvis-aide-frist-" + kennung,
                            "--on-active=%d" % _ki().FRIST_S, "--", "/usr/bin/python3", "-I",
                            str(Path(__file__).resolve()), "--nachfassen"],
                           capture_output=True, text=True, timeout=30)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _ki_beenden(z: dict, stand: dict) -> None:
    z["ki"] = stand
    z.pop("belege", None)
    for o in z.get("offen") or []:
        o.pop("merkmale", None)


def ki_urteil(kennung: str, urteile, modell: str = "", fehler: str = "") -> dict:
    """Urteile des Dienstes zum WARTENDEN Abgleich mit dieser Kennung.

    Der Dienst ist nicht vertrauenswuerdig: er kann hoechstens erledigen, was
    ``aide_ki.darf_freigeben`` zulaesst, und nur Eintraege, die offen sind."""
    with _sperre():
        z = zustand_lesen()
        if z.get("zustand") != "offen" or z.get("kennung") != kennung or (z.get("ki") or {}).get("stand") != "wartet":
            return {"ok": False, "fehler": "Kein wartender Abgleich mit dieser Kennung"}
        if fehler or not isinstance(urteile, list) or not urteile:
            grund = re.sub(r"\s+", " ", str(fehler or "keine Urteile"))[:200]
            _ki_beenden(z, {"stand": "fehler", "grund": grund})
            _protokoll("AIDE-Abgleich: KI-Pruefung ohne Ergebnis (%s)" % grund)
        else:
            wer = re.sub(r"[^\w.:/@ -]", "", str(modell or ""))[:80]
            neu = {}
            for u in urteile[:1000]:
                if isinstance(u, dict) and isinstance(u.get("id"), str) and isinstance(u.get("grund"), str):
                    neu[u["id"]] = {"harmlos": u.get("harmlos") is True, "zeit": _jetzt(), "modell": wer,
                                    "grund": "".join(c if c.isprintable() else " " for c in u["grund"]).strip()[:300]}
            bekannt, rest = _ki_urteile_lesen(), []
            for o in z.get("offen") or []:
                u = None if o.get("arbeitsstand") or "ki" in o else neu.get(o.get("id"))
                if u:
                    bekannt[o["id"]] = u
                if _ki_anwenden(o, u):
                    z.setdefault("ki_frei", []).append(o)
                    _protokoll("AIDE-Abgleich: KI-Pruefung (%s) erledigt [%s] %s – %s"
                               % (wer or "?", o.get("art"), o.get("pfad"), o["ki"]))
                else:
                    rest.append(o)
            z["offen_anzahl"] = int(z.get("offen_anzahl") or 0) - (len(z.get("offen") or []) - len(rest))
            z["offen"] = rest
            z["abdruecke"] = sorted({o["id"] for o in rest if not o.get("arbeitsstand")})
            _ki_beenden(z, {"stand": "fertig", "modell": wer, "zeit": _jetzt(), "frei": len(z.get("ki_frei") or [])})
            for o in z.get("ki_frei") or []:
                o.pop("merkmale", None)
            _ki_urteile_schreiben(bekannt)
            if not z["offen_anzahl"] and not z.get("grund"):
                f = _stand_uebernehmen(z, KI_NAME)
                if f:
                    z["zustand"], z["grund"] = "fehler", f
        _zustand_schreiben(z)
    _protokoll("AIDE-Abgleich: nach der KI-Pruefung %s, %d nicht erklaert" % (z["zustand"], z.get("offen_anzahl", 0)))
    mail_melden(z)
    return {"ok": True, "zustand": z["zustand"], "offen": z.get("offen_anzahl", 0)}


def nachfassen() -> int:
    """Frist um: kam kein Urteil, geht die Mail ohne Einschaetzung hinaus."""
    if not aktiv():
        return 0
    with _sperre():
        z = zustand_lesen()
        ki = z.get("ki") or {}
        if z.get("zustand") != "offen" or ki.get("stand") != "wartet" or float(ki.get("bis") or 0) > _jetzt() + 5:
            return 0
        _ki_beenden(z, {"stand": "fehler", "grund": "keine Antwort innerhalb der Frist"})
        _zustand_schreiben(z)
    _protokoll("AIDE-Abgleich: KI-Pruefung hat nicht geantwortet – Mail ohne Einschaetzung")
    mail_melden(z)
    return 0


def _stand_uebernehmen(z: dict, wer: str) -> str:
    """Den offenen Stand ``z`` uebernehmen (unter der Sperre). Leer = ok."""
    fehler = _db_uebernehmen(z.get("db_neu_sha", ""))
    if fehler:
        return fehler
    start = (z.get("bericht") or {}).get("start") or _jetzt()
    basis_schreiben(basis_zur_pruefung(dpkg_laden(), start, basis_lesen()), start, _konten_kandidat_lesen())
    z["zustand"], z["uebernommen_von"], z["uebernommen_zeit"] = "uebernommen", wer, _jetzt()
    _ki_urteile_schreiben({})
    # Der neue Vergleichsstand enthaelt die einzeln uebernommenen Eintraege selbst
    _angenommen_schreiben({})
    return ""


def nach_pruefung() -> int:
    """Einstieg fuer ``ExecStartPost=+`` von dailyaidecheck.service."""
    if not aktiv():
        # Ausgeschaltet (der Zeitgeber steht, ein Handstart laeuft trotzdem durch):
        # kein Abgleich, keine Mail – der alte Zustand bleibt stehen.
        _protokoll("AIDE-Abgleich uebersprungen: Integritaetspruefung ist ausgeschaltet")
        return 0
    with _sperre():
        z = abgleichen()
        # Ohne Zeitgeber wird nicht gewartet: sonst ginge die Mail nie hinaus
        if (z.get("ki") or {}).get("stand") == "wartet" and not _frist_stellen(z["kennung"]):
            _ki_beenden(z, {"stand": "fehler", "grund": "Frist nicht gestellt"})
        _zustand_schreiben(z)
    summe = z.get("bericht", {}).get("summe", {})
    _protokoll("AIDE-Abgleich: %s – %d neu, %d entfernt, %d geaendert, davon %d nicht erklaert%s"
               % (z["zustand"], summe.get("neu", 0), summe.get("entfernt", 0), summe.get("geaendert", 0),
                  z.get("offen_anzahl", 0), (" (" + z["grund"] + ")") if z.get("grund") else ""))
    mail_melden(z)
    # Ein interner Fehler soll an der Unit sichtbar werden (B13: Unit failed)
    return 1 if z["zustand"] == "fehler" else 0


MAIL_EINTRAEGE = 15     # Zeilen; Gleichartiges steht in einer
MAIL_PFADE = 3          # Pfade je zusammengefasster Zeile


def _mail_zeilen(offen: list, t) -> tuple[list[str], int]:
    """(Zeilen, nicht gezeigte Eintraege). Eintraege mit derselben Art und
    derselben Erklaerung stehen in EINER Zeile – 40 Pfade untereinander liest
    niemand (ECHT 04.12.2026)."""
    gruppen: dict = {}
    for o in offen:
        gruppen.setdefault((o.get("art", ""), o.get("warum", ""), o.get("ki") or ""), []).append(o.get("pfad", "?"))
    zeilen, gezeigt = [], 0
    for (art, warum, ki), pfade in list(gruppen.items())[:MAIL_EINTRAEGE]:
        etikett = t("mvm.aide_art_" + str(art), str(art or "?"))
        mehr = " " + t("mvm.aide_mehr", "(+{n} weitere)", n=len(pfade) - MAIL_PFADE) if len(pfade) > MAIL_PFADE else ""
        zeilen.append("  [%s] %s%s – %s" % (etikett, ", ".join(pfade[:MAIL_PFADE]), mehr, warum))
        if ki:
            zeilen.append("      " + t("mvm.aide_ki_zeile", "KI: {text}", text=ki))
        gezeigt += len(pfade)
    return zeilen, len(offen) - gezeigt


def _heikle(z: dict) -> list:
    return [g for g in z.get("vermerkt") or [] if g.get("heikel")]


def _vermerkt_zeilen(z: dict, t) -> list[str]:
    """Eine Zeile je vermerktem Eingriff an Zugang oder Pruefung."""
    return ["  %s – %s (%s): %s" % (
        time.strftime("%d.%m.%Y %H:%M", time.localtime(float(g.get("zeit") or 0))), g.get("grund", "?"),
        g.get("wer", "?"), ", ".join((g.get("heikle_pfade") or [])[:MAIL_PFADE])
        + (" …" if len(g.get("heikle_pfade") or []) > MAIL_PFADE else "")) for g in _heikle(z)[:MAIL_EINTRAEGE]]


def _mm():
    try:
        from backend import mail_meldung  # type: ignore
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import mail_meldung  # type: ignore
    return mail_meldung


def mail_text(z: dict, sprache: str | None = None) -> tuple[str, str] | None:
    """(Betreff, Text) fuer "offen" und "fehler" in der Sprache der Oberflaeche
    (mail_meldung.text) – sonst None (nichts zu melden). Die Begruendung je
    Eintrag ("warum") bleibt wie in der Anzeige."""
    mm = _mm()
    k = mm.konf()
    sp = sprache or k.get("sprache", "de")
    t = lambda key, d, **w: mm.text(key, d, sp, **w)  # noqa: E731
    summe = z.get("bericht", {}).get("summe", {})
    if z.get("zustand") == "fehler":
        return (t("mvm.aide_fehler_betreff", "AIDE-Abgleich fehlgeschlagen"),
                "\n".join([t("mvm.aide_fehler_text", "Der Abgleich der täglichen Integritätsprüfung ist "
                              "gescheitert: {grund}", grund=z.get("grund") or "?"), "",
                            t("mvm.aide_fehler_stand", "Der bisherige Vergleichsstand bleibt bestehen.")]))
    heikel = _vermerkt_zeilen(z, t)
    if heikel and (z.get("zustand") == "uebernommen" or not z.get("abdruecke", [1])):
        # Nur zur Kenntnis: Zugang oder Pruefung aendern sich nie still
        return (t("mvm.aide_vermerkt_betreff", "AIDE: vermerkter Eingriff an Zugang oder Prüfung – nichts zu tun"),
                "\n".join([t("mvm.aide_vermerkt_text", "Diese Eingriffe sind mit Urheber und Grund vermerkt und "
                             "bereits abgeglichen. Melden Sie sich nur, wenn Sie einen davon nicht kennen."), ""] + heikel))
    if z.get("zustand") != "offen":
        return None
    # Arbeitsstand eines Entwicklungsservers steht in der Durchsicht, nicht in der Mail
    n = int(z.get("offen_anzahl") or 0) - int(z.get("arbeitsstand") or 0)
    zeilen = [t("mvm.aide_einleitung", "Die Integritätsprüfung hat Änderungen gefunden, die weder ein Paket "
                "noch der signierte Stand von {marke} erklärt. Der Vergleichsstand wurde NICHT übernommen.",
                marke=k.get("marke", "Jarvis")), "",
              t("mvm.aide_summe", "Gesamt: {neu} neu, {entfernt} entfernt, {geaendert} geändert – davon {n} "
                "nicht erklärt.", neu=summe.get("neu", 0), entfernt=summe.get("entfernt", 0),
                geaendert=summe.get("geaendert", 0), n=n)]
    if z.get("grund"):
        zeilen.append(t("mvm.aide_hinweis", "Hinweis: {grund}", grund=z["grund"]))
    ki = z.get("ki") or {}
    if ki.get("stand") == "fertig":
        zeilen.append(t("mvm.aide_ki_fertig", "Die KI-Prüfung hat {frei} weitere Änderung(en) erledigt. Die folgenden darf "
                        "oder kann sie nicht selbst freigeben.", frei=len(z.get("ki_frei") or [])))
    elif ki.get("stand") == "zu_viele":
        zeilen.append(t("mvm.aide_ki_zu_viele", "So viele unerklärte Änderungen auf einmal gibt die KI-Prüfung nicht frei."))
    elif ki.get("stand") == "fehler":
        zeilen.append(t("mvm.aide_ki_fehler", "Ohne Einschätzung der KI-Prüfung: {grund}", grund=ki.get("grund") or "?"))
    zeilen.append("")
    eintraege, rest = _mail_zeilen([o for o in (z.get("offen") or []) if not o.get("arbeitsstand")], t)
    zeilen += eintraege
    rest += n - sum(1 for o in (z.get("offen") or []) if not o.get("arbeitsstand"))
    if rest > 0:
        zeilen.append("  " + t("mvm.aide_weitere", "… und {n} weitere (vollständige Liste in der Oberfläche)", n=rest))
    if heikel:
        zeilen += ["", t("mvm.aide_vermerkt_kopf", "Nur zur Kenntnis, vermerkte Eingriffe an Zugang oder Prüfung:")] + heikel
    zeilen += ["", t("mvm.aide_weg", "Durchsicht und Übernahme: Einstellungen → KI & System → "
                     "Paket-Updates und Integrität → Integritätsprüfung (AIDE).")]
    return (t("mvm.aide_betreff", "AIDE: {n} nicht erklärte Änderung(en)", n=n), "\n".join(zeilen))


def _abdruck(e: dict, sha: dict) -> str:
    teile = [e.get("pfad", ""), e.get("art", ""), e.get("attrs", ""), ((sha or {}).get(e.get("pfad")) or ["", ""])[-1]]
    return hashlib.sha256("\0".join(teile).encode("utf-8", "replace")).hexdigest()[:16]


def _gemeldet_lesen() -> dict:
    try:
        d = json.loads(_p(GEMELDET).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _gemeldet_schreiben(d: dict | None) -> None:
    ziel = _p(GEMELDET)
    if d is None:
        try:
            ziel.unlink()
        except OSError:
            pass
        return
    ziel.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = ziel.with_name(ziel.name + ".tmp")
    tmp.write_text(json.dumps(d), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, ziel)


def meldung_noetig(z: dict) -> tuple[bool, dict | None]:
    """(melden?, Stand, der nach erfolgreichem Versand als gemeldet gilt).

    WARUM (DEV 26.11.2026, "solche unnoetigen Mails"): solange niemand
    uebernimmt, vergleicht AIDE jede Nacht gegen denselben alten Stand und
    findet dieselben Eintraege wieder – bis dahin kam damit JEDE Nacht
    dieselbe Mail. Gemeldet wird jetzt nur, was seit der letzten Mail NEU
    dazukam (Abdruck je Eintrag samt neuer Pruefsumme); ein gleichbleibender
    Fehler ebenso nur einmal. Die Durchsicht in der Oberflaeche zeigt
    weiterhin ALLE offenen Eintraege."""
    zustand = z.get("zustand")
    # Ein vermerkter Eingriff an Zugang oder Pruefung: eine Meldung je Eingriff,
    # auch wenn der Stand schon uebernommen ist
    heikel = {"hand:" + hashlib.sha256(("%s\0%s\0%s" % (g.get("grund"), g.get("wer"), g.get("zeit"))).encode(
        "utf-8", "replace")).hexdigest()[:16] for g in _heikle(z)}
    if zustand == "uebernommen" and z.get("uebernommen_von") in ("automatisch", KI_NAME):
        return bool(heikel - set(_gemeldet_lesen().get("offen") or [])), None
    if zustand == "offen":
        if (z.get("ki") or {}).get("stand") == "wartet":
            return False, None   # erst die KI-Pruefung, dann (vielleicht) die Mail
        jetzt = set(z.get("abdruecke") or []) | heikel
        if not jetzt and "abdruecke" in z:
            # Nichts Unerklaertes: nur Arbeitsstand eines Entwicklungsservers, oder die
            # Paketverwaltung lief waehrend der Pruefung (loest die naechste Nacht)
            return False, None
        if not jetzt:   # Altzustand ohne Abdruecke
            jetzt = {"grund:" + str(z.get("grund") or "")}
        vorher = set(_gemeldet_lesen().get("offen") or [])
        return bool(jetzt - vorher), {"offen": sorted(jetzt)}
    if zustand == "fehler":
        grund = str(z.get("grund") or "")
        return _gemeldet_lesen().get("fehler") != grund, {"fehler": grund}
    return False, None


def mail_melden(z: dict) -> dict | None:
    """Meldung per E-Mail (Quelle "aide"); im Testmodus (W) nie. Wirft nie."""
    try:
        noetig, stand = meldung_noetig(z)
        if z.get("zustand") in ("uebernommen", "unveraendert"):
            _gemeldet_schreiben(None)   # neuer Vergleichsstand: alles Spaetere ist neu
        if not noetig:
            if (z.get("ki") or {}).get("stand") == "wartet":
                _protokoll("AIDE-Abgleich: %d Eintrag/Eintraege warten auf die KI-Pruefung – noch keine Mail"
                           % (z["ki"].get("n") or 0))
            elif z.get("zustand") in ("offen", "fehler"):
                _protokoll("AIDE-Abgleich: nur Arbeitsstand des Entwicklungsservers (%d) – keine Mail" % z["arbeitsstand"]
                           if z.get("arbeitsstand") and not z.get("abdruecke")
                           else "AIDE-Abgleich: nichts Neues seit der letzten Mail – keine Mail")
            return None
        if W:
            return None
        inhalt = mail_text(z)
        if not inhalt:
            return None
        r = _mm().senden("aide", inhalt[0], inhalt[1])
        # Nur ein zugestellter (oder bewusst nicht gewollter) Versand zaehlt als
        # gemeldet – nach einem Fehlschlag versucht es die naechste Nacht erneut.
        if stand is not None and isinstance(r, dict) and (r.get("gesendet") or (r.get("ok") and not r.get("gedrosselt"))):
            _gemeldet_schreiben(stand)
        return r
    except Exception as e:  # noqa: BLE001
        print("Mail nicht verschickt: %s" % e, flush=True)
        return None


def _wer(wer) -> str:
    """Anzeigename wie im Sicherheitsprotokoll, ohne Fremdzeichen."""
    return re.sub(r"[^\w.@\\-]", "", str(wer or ""))[:80] or "unbekannt"


# Wer uebernimmt/schaltet: den NAMEN nennt der Aufrufer selbst (Review 2026-12-20).
# Der Broker kann ihn nicht pruefen – der Freigabe-Code gilt je Server, nicht je
# Konto (freigabe.py), und der einzige Aufrufer ist der Dienst, der jeden Namen
# nennen koennte. Register, Schalter und Journal kennzeichnen ihn deshalb als
# "angegeben" und fuehren daneben den Aufrufer laut KERNEL (uid aus SO_PEERCRED,
# Dienst-cgroup ja/nein, von meta.py gemessen) – das ist der belegte Teil.
WER_QUELLE = "angegeben"


def _aufrufer(aufrufer) -> str:
    """Aufrufer laut Kernel fuer Register und Journal, ohne Fremdzeichen."""
    return re.sub(r"[^\w.:=() /-]", "", str(aufrufer or ""))[:120]


def _wer_angabe(wer: str, aufrufer: str) -> str:
    """Journaltext: Name als Angabe gekennzeichnet, Aufrufer laut Kernel daneben."""
    return "%s (Name angegeben%s)" % (wer, ", Aufrufer " + aufrufer if aufrufer else "")


def _mail_angabe(t, aufrufer: str) -> str:
    """Mailzeile: der genannte Name ist eine Angabe, belegt sind Code und Aufrufer
    (Restpunkt Review 2026-12-20 – Journal und Register sagten es, die Mail nicht).
    ``t`` ist die Textfunktion der Mail; der Aufrufer kommt vom Broker (Kernel)."""
    auf = re.sub(r"[^\w.=;: -]", "", re.sub(r"[\x00-\x1f\x7f]", " ", str(aufrufer or ""))).strip()[:80] or "?"
    return t("mvm.aide_wer_angabe", "Den Namen hat die Anfrage angegeben, der Server kann ihn nicht prüfen. "
             "Belegt sind der eingegebene Freigabe-Code und der Aufrufer: {aufrufer}.", aufrufer=auf)


def _offen_pruefen(z: dict, kennung: str) -> dict | None:
    """Abweisung, wenn ``z`` nicht der offene Abgleich mit der gesehenen Kennung ist."""
    if z.get("zustand") != "offen":
        return {"ok": False, "fehler": "Kein offener Abgleich", "zustand": z}
    if z.get("kennung") != kennung:
        return {"ok": False, "fehler": "Inzwischen liegt ein neuerer Bericht vor – bitte neu laden",
                "zustand": z}
    return None


def uebernehmen(kennung: str, wer: str, aufrufer: str = "") -> dict:
    """Ein Administrator uebernimmt einen OFFENEN Abgleich nach Durchsicht.

    Nur mit der Kennung, die er gesehen hat: ist inzwischen ein neuer Bericht
    da, gilt sie nicht mehr."""
    if not isinstance(kennung, str) or not re.fullmatch(r"[0-9a-f]{16}", kennung):
        return {"ok": False, "fehler": "Ungueltige Kennung"}
    # Anzeigename wie im Sicherheitsprotokoll, auch in der Domaenenform
    # "domaene\\name" (der Backslash fiel bis 24.11.2026 dem Filter zum Opfer)
    wer, aufrufer = _wer(wer), _aufrufer(aufrufer)
    with _sperre():
        z = zustand_lesen()
        abgelehnt = _offen_pruefen(z, kennung)
        if abgelehnt:
            return abgelehnt
        fehler = _stand_uebernehmen(z, wer)
        if fehler:
            return {"ok": False, "fehler": fehler, "zustand": z}
        z["uebernommen_wer_quelle"], z["uebernommen_aufrufer"] = WER_QUELLE, aufrufer
        if (z.get("ki") or {}).get("stand") == "wartet":
            _ki_beenden(z, {})
        _zustand_schreiben(z)
        _gemeldet_schreiben(None)
    _protokoll("AIDE-Abgleich: %d nicht erklaerte Aenderung(en) von %s uebernommen (Kennung %s)"
               % (z.get("offen_anzahl", 0), _wer_angabe(wer, aufrufer), kennung))
    return {"ok": True, "zustand": z, "heikel": _heikle_pfade(z.get("offen") or [])}


def _heikle_pfade(eintraege: list) -> list[str]:
    """Pfade an Zugang oder Pruefung (``hand_aenderung.IMMER_MELDEN``) – ihre
    Uebernahme geht zusaetzlich per Mail hinaus (Befund Q6)."""
    muster = _ha().IMMER_MELDEN
    return sorted({str(o.get("pfad") or "") for o in eintraege
                   if isinstance(o, dict) and muster.search(str(o.get("pfad") or ""))})


# AIDE-Dateiart (erstes Zeichen der Merkmale) -> Art aus hand_aenderung.zustand
_ART_AIDE = {"f": "f", "d": "d", "l": "l"}


def _berichtet_passt(o: dict, gemessen: list | None) -> str:
    """Leer, wenn die Datei heute so ist, wie AIDE sie berichtet hat – sonst der
    Grund (Befund Q6). Ohne den Vergleich naehme eine Einzeluebernahme den
    HEUTIGEN Zustand in das Register auf: wer die Datei nach der Pruefung noch
    einmal aendert, bekaeme diese zweite Aenderung mit uebernommen, ohne dass
    sie je in einem Bericht stand."""
    art = o.get("art")
    if art == "entfernt":
        return "" if gemessen is None else "die Datei ist wieder vorhanden"
    if gemessen is None:
        return "die Datei gibt es nicht mehr"
    typ = str(o.get("attrs") or "")[:1]
    if typ and _ART_AIDE.get(typ, "?") != gemessen[0]:
        return "die Dateiart hat sich geändert"
    # Fehlt das Feld, stammt der Zustand aus einer Fassung ohne Vergleich (bis
    # zur naechsten Pruefung) – leer heisst: AIDE hat keine Pruefsumme berichtet.
    sha = o.get("sha_neu")
    if sha and (gemessen[0] != "f" or gemessen[1] != sha):
        return "der Inhalt weicht vom Bericht ab"
    return ""


def uebernahme_melden(wer: str, pfade: list, ganz: bool, sprache: str | None = None,
                      aufrufer: str = "") -> dict | None:
    """Mail, wenn eine Uebernahme Pfade an Zugang oder Pruefung erklaert
    (Befund Q6): eine still uebernommene Aenderung an sudo, SSH oder AIDE
    selbst nimmt sonst ihre Spur aus der Integritaetspruefung. Im Testmodus (W)
    nie. Wirft nie."""
    if not pfade or W:
        return None
    try:
        mm = _mm()
        sp = sprache or mm.konf().get("sprache", "de")
        t = lambda key, d, **w: mm.text(key, d, sp, **w)  # noqa: E731
        zeilen = [t("mvm.aide_ue_heikel_text", "{wer} hat in der Integritätsprüfung Änderungen an Zugang oder "
                    "Prüfung als erklärt übernommen. Melden Sie sich, wenn Sie das nicht kennen.", wer=_wer(wer)), ""]
        zeilen += ["  " + p for p in pfade[:MAIL_EINTRAEGE]]
        if len(pfade) > MAIL_EINTRAEGE:
            zeilen.append("  " + t("mvm.aide_weitere", "… und {n} weitere (vollständige Liste in der Oberfläche)",
                                   n=len(pfade) - MAIL_EINTRAEGE))
        if ganz:
            zeilen += ["", t("mvm.aide_ue_heikel_stand", "Damit wurde der ganze Vergleichsstand übernommen.")]
        zeilen += ["", _mail_angabe(t, aufrufer)]
        return mm.senden("aide", t("mvm.aide_ue_heikel_betreff", "AIDE: Änderung an Zugang oder Prüfung übernommen"),
                         "\n".join(zeilen))
    except Exception as e:  # noqa: BLE001
        print("Mail nicht verschickt: %s" % e, flush=True)
        return None


# ── Einzeluebernahme (seit 2026-12-08) ───────────────────────────────────────
# WARUM: "Nach Durchsicht uebernehmen" gilt fuer ALLE offenen Eintraege – wer
# vier von fuenf zuordnen kann, konnte bisher nur alles oder nichts. AIDE kennt
# keinen Teil-Vergleichsstand (aide.db wird als Ganzes getauscht). Deshalb merkt
# sich eine Einzeluebernahme den Eintrag samt dem GEMESSENEN Zustand der Datei
# (Art, Inhalt, Rechte, Eigentuemer). Die naechsten Abgleiche gegen denselben
# alten Stand erklaeren ihn damit – aber nur, solange die Datei genau so bleibt:
# der Abdruck allein traegt bei Rechte-/Eigentuemerwechseln keine Werte, ein
# spaeteres 4755 haette sonst das uebernommene 664 geerbt. Ist nichts mehr
# offen, wird der ganze Stand uebernommen und das Register geleert.

def _angenommen_lesen() -> dict:
    try:
        d = json.loads(_p(ANGENOMMEN).read_text(encoding="utf-8"))
        return {a: u for a, u in d.items() if isinstance(u, dict)} if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _angenommen_schreiben(d: dict) -> None:
    ziel = _p(ANGENOMMEN)
    if not d:
        ziel.unlink(missing_ok=True)
        return
    ziel.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = ziel.with_name(ziel.name + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, ziel)


def _angenommen_gilt(o: dict, ang: dict) -> bool:
    """Traegt die Einzeluebernahme ``ang`` den Eintrag ``o`` noch?"""
    return ang.get("pfad") == o.get("pfad") and ang.get("art") == o.get("art") \
        and ang.get("zustand") == _ha().zustand(o.get("pfad", ""))


def _angenommen_anzeige(o: dict, ang: dict) -> dict:
    return {"pfad": o.get("pfad", ""), "art": o.get("art", ""), "warum": o.get("warum", ""),
            "wer": str(ang.get("wer") or "?"), "zeit": ang.get("zeit")}


def eintrag_uebernehmen(kennung: str, eintrag: str, wer: str, aufrufer: str = "") -> dict:
    """Einen EINZELNEN offenen Eintrag nach Durchsicht uebernehmen.

    ``kennung`` ist die des Abgleichs, ``eintrag`` der Abdruck (``id``) der
    Zeile, die der Administrator gesehen hat. War es der letzte offene, wird
    der ganze Stand uebernommen."""
    if not isinstance(kennung, str) or not re.fullmatch(r"[0-9a-f]{16}", kennung):
        return {"ok": False, "fehler": "Ungueltige Kennung"}
    if not isinstance(eintrag, str) or not re.fullmatch(r"[0-9a-f]{16}", eintrag):
        return {"ok": False, "fehler": "Ungueltiger Eintrag"}
    wer, aufrufer = _wer(wer), _aufrufer(aufrufer)
    with _sperre():
        z = zustand_lesen()
        abgelehnt = _offen_pruefen(z, kennung)
        if abgelehnt:
            return abgelehnt
        # Die KI-Pruefung schreibt ihre Urteile in dieselbe Liste
        if (z.get("ki") or {}).get("stand") == "wartet":
            return {"ok": False, "fehler": "Die KI-Pruefung sieht die Liste noch durch – bitte spaeter", "zustand": z}
        o = next((x for x in z.get("offen") or [] if isinstance(x, dict) and x.get("id") == eintrag), None)
        if o is None:
            return {"ok": False, "fehler": "Eintrag nicht (mehr) offen – bitte neu laden", "zustand": z}
        gemessen = _ha().zustand(o.get("pfad", ""))
        abweichung = _berichtet_passt(o, gemessen)
        if abweichung:
            _protokoll("AIDE-Abgleich: Einzeluebernahme von %s abgewiesen – %s (Kennung %s)"
                       % (o.get("pfad", "?"), abweichung, kennung))
            return {"ok": False, "fehler": "Seit der Prüfung verändert (%s) – bitte die Prüfung erneut starten"
                    % abweichung, "zustand": z}
        jetzt = _jetzt()
        reg = _angenommen_lesen()
        reg[eintrag] = {"pfad": o.get("pfad", ""), "art": o.get("art", ""),
                        "zustand": gemessen, "wer": wer, "wer_quelle": WER_QUELLE, "aufrufer": aufrufer,
                        "zeit": jetzt, "kennung": kennung}
        if len(reg) > ANGENOMMEN_MAX:
            return {"ok": False, "fehler": "Zu viele Einzeluebernahmen – bitte den ganzen Stand uebernehmen",
                    "zustand": z}
        _angenommen_schreiben(reg)
        z["offen"] = [x for x in z["offen"] if x is not o]
        z["offen_anzahl"] = max(0, int(z.get("offen_anzahl") or 0) - 1)
        if o.get("arbeitsstand"):
            z["arbeitsstand"] = max(0, int(z.get("arbeitsstand") or 0) - 1)
        z["abdruecke"] = [a for a in z.get("abdruecke") or [] if a != eintrag]
        z.setdefault("angenommen", []).append(_angenommen_anzeige(o, reg[eintrag]))
        erk = z.setdefault("erklaert", {})
        erk["einzeln übernommen"] = erk.get("einzeln übernommen", 0) + 1
        ganz = z["offen_anzahl"] == 0
        fehler = _stand_uebernehmen(z, wer) if ganz else ""
        if ganz and not fehler:
            z["uebernommen_wer_quelle"], z["uebernommen_aufrufer"] = WER_QUELLE, aufrufer
        _zustand_schreiben(z)
        if ganz and not fehler:
            _gemeldet_schreiben(None)
    _protokoll("AIDE-Abgleich: Eintrag %s (%s, %s) von %s einzeln uebernommen (Kennung %s)%s"
               % (o.get("pfad", "?"), o.get("art", "?"), o.get("warum", ""), _wer_angabe(wer, aufrufer), kennung,
                  " – letzter offener, Stand uebernommen" if ganz and not fehler else ""))
    if fehler:
        return {"ok": False, "fehler": fehler, "zustand": z}
    return {"ok": True, "zustand": z, "stand_uebernommen": ganz, "heikel": _heikle_pfade([o])}


def _systemctl(*args: str, timeout: int = 30) -> tuple[int, str]:
    try:
        r = subprocess.run(["systemctl", *args], capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "").strip()
    except Exception as ex:  # noqa: BLE001
        return 1, str(ex)


def _laeuft() -> str:
    for unit in AIDE_UNITS:
        rc, out = _systemctl("is-active", unit)
        if out.splitlines()[:1] in (["active"], ["activating"]):
            return unit
    return ""


def _frei_kb() -> int:
    try:
        for z in Path("/proc/meminfo").read_text().splitlines():
            if z.startswith("MemAvailable:"):
                return int(z.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return 0


def pruefung_starten() -> dict:
    """Die taegliche Pruefung jetzt anstossen (nach einem Update). Der
    Abgleich laeuft danach als ihr Nachlauf."""
    if not aktiv():
        return {"ok": False, "aus": True, "fehler": "Die Integritätsprüfung ist ausgeschaltet"}
    laeuft = _laeuft()
    if laeuft:
        return {"ok": True, "laeuft": True, "hinweis": "%s laeuft bereits" % laeuft}
    frei = _frei_kb()
    if frei < MIN_FREI_KB:
        return {"ok": False, "fehler": "Zu wenig freier Arbeitsspeicher fuer eine AIDE-Pruefung "
                                       "(%.1f GB frei, gebraucht bis 8 GB)" % (frei / 1048576)}
    # StartLimitBurst=1 in 2 h (Debian-Unit): ohne reset-failed scheitert ein
    # zweiter Start am selben Morgen mit "start request repeated too quickly".
    _systemctl("reset-failed", PRUEF_UNIT)
    rc, out = _systemctl("start", "--no-block", PRUEF_UNIT)
    if rc != 0:
        return {"ok": False, "fehler": "Pruefung nicht startbar: %s" % out[-300:]}
    return {"ok": True, "laeuft": True}


def _naechste_pruefung() -> float | None:
    """Naechster Lauf des Timers als Epoche. Die JSON-Form von list-timers
    liefert Mikrosekunden; ``show -p NextElapseUSecRealtime`` bleibt auch mit
    ``--timestamp=unix`` Text (auf DEV gemessen, systemd 257)."""
    rc, out = _systemctl("list-timers", "dailyaidecheck.timer", "--all", "--output=json")
    try:
        for t in json.loads(out or "[]"):
            if t.get("unit") == "dailyaidecheck.timer" and isinstance(t.get("next"), (int, float)) and t["next"] > 0:
                return t["next"] / 1e6
    except (ValueError, TypeError, AttributeError):
        pass
    return None


def status() -> dict:
    z = zustand_lesen()
    rc, letzte = _systemctl("show", "--timestamp=unix", "-p", "ExecMainExitTimestamp", "--value", PRUEF_UNIT)
    letzte_t = float(letzte[1:]) if re.fullmatch(r"@\d+(?:\.\d+)?", letzte or "") else None
    return {"zustand": z, "laeuft": _laeuft(), "eingerichtet": _p(
        "/etc/systemd/system/dailyaidecheck.service.d/80-jarvis-abgleich.conf").is_file(),
        "letzte_pruefung": letzte_t, "naechste_pruefung": _naechste_pruefung(), "db": _p(DB).exists(),
        "aktiv": aktiv(), "aus_von": (schalter_lesen().get("wer") or "") if not aktiv() else ""}


def main(argv: list[str]) -> int:
    if argv[1:2] == ["--nach-pruefung"]:
        return nach_pruefung()
    if argv[1:2] == ["--nachfassen"]:
        return nachfassen()
    if argv[1:2] == ["--zeigen"]:
        print(json.dumps(status(), ensure_ascii=False, indent=1))
        return 0
    print("Aufruf: aide_abgleich.py --nach-pruefung | --nachfassen | --zeigen", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
