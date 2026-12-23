"""Programmcode gehoert root (Haertung D3) – die Haelfte des ROOT-BROKERS.

WARUM: ohne den Schutz gehoert /opt/jarvis dem Dienstbenutzer. Wer den Dienst
uebernimmt, schreibt sich dauerhaft in das Programm; ein Neustart hilft nicht. Mit dem
Schutz gehoeren Code, ``.git`` und Python-Umgebung root, der Dienst schreibt nur noch in
``backend.code_schutz.AUSNAHMEN``. Updates und Pakete spielt dieses Modul ein.

⚠ DIE UMSTELLUNG UEBERNIMMT NICHTS, WAS DER DIENST GESCHRIEBEN HABEN KOENNTE UND WAS
  ROOT SPAETER AUSFUEHRT. Ein blosses ``chown root`` waere ein Weg zu root: eine
  ``.pth``-Datei in der venv laeuft bei jedem ``venv/bin/python``, eine Zeile in
  ``.git/config`` (core.fsmonitor, Hooks) bei jedem ``git``. Deshalb:
    * ``.git`` kommt frisch aus dem Repository (Deploy Key des Brokers), die Spitze muss
      mit einem zugelassenen Schluessel signiert sein, der laufende Stand ihr Vorfahre;
    * versionierte Dateien werden auf genau diesen Stand gesetzt, alles Unversionierte in
      Baum (Positivliste ``BLEIBT``) wandert nach ``ABLAGE/aussortiert`` (wird benannt);
      ``node_modules`` wird neu gebaut statt uebernommen;
    * Bytecode wird verworfen und von root neu erzeugt;
    * die venv wird NEU gebaut – aus requirements.lock, den Skill-Locks und den
      ``dependencies`` eingeschalteter Skills, nie aus dem Inhalt der alten.

⚠ PAKETBAU OHNE ROOT: ``pip wheel`` fuehrt bei Quellpaketen fremden Code aus. Das laeuft
  als ``_apt`` in einer Einheit ohne Zugriff auf /opt/jarvis/data und /etc/jarvis – das
  Konto hat Debian fuer genau diesen Zweck (Laden ohne Rechte), und der Ausgangsfilter
  (D1) laesst es schon hinaus. root installiert danach nur die fertigen Pakete, ohne Netz.
  Was installiert wird, liest root selbst aus root-eigenen Dateien; der Dienst nennt nur
  die Art des Auftrags.

⚠ GRENZEN, EHRLICH: der Schutz macht einen Einbruch nicht ungeschehen (data/ bleibt
  beschreibbar, und wer vorher root war, ist es noch). ``vendor/`` (dotnet, Tika) und
  Bilder werden uebernommen – root fuehrt sie nie aus. Auf einem Entwicklungsserver
  (``QUELLE=lokal``) bleibt der Arbeitsstand stehen; dort belegt der Schutz nur, dass der
  DIENST ihn nicht mehr aendert.

SCHEITERT DIE UMSTELLUNG oder antwortet der Dienst danach nicht, wird sie zurueckgenommen
(alte venv, altes ``.git``, alter Eigentuemer). Ausschalten gibt den Baum dem Dienst zurueck.

Laeuft mit dem System-Python aus der root-eigenen Broker-Kopie (Befund K1). Lange Vorgaenge
in der eigenen Einheit ``jarvis-code.service``; der Stand steht in ``/run``.
"""

from __future__ import annotations

import errno
import fcntl
import gzip
import hashlib
import json
import os
import pwd
import re
import secrets
import shutil
import ssl
import stat
import subprocess
import sys
import tarfile
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

from backend import code_schutz as cs
from backend.broker import CODE_ROOT, PROJECT_ROOT, paketlager

KONF = Path(os.environ.get("JARVIS_BROKER_KONF", "/etc/jarvis/broker.conf"))
KNOWN = Path(os.environ.get("JARVIS_BROKER_KNOWN_HOSTS", "/etc/jarvis/github_known_hosts"))
SIGNERS = Path(os.environ.get("JARVIS_BROKER_SIGNERS", "/etc/jarvis/allowed_signers"))
ABLAGE = Path(os.environ.get("JARVIS_CODE_ABLAGE", "/var/lib/jarvis-code"))
LAGER = ABLAGE / "raeder"
LAUF = Path(os.environ.get("JARVIS_CODE_LAUF", "/run/jarvis-code-schutz.json"))
SPERRE = Path(os.environ.get("JARVIS_CODE_SPERRE", "/run/jarvis-code-schutz.sperre"))
EINHEIT = "jarvis-code.service"
DIENST = "jarvis.service"
BRUECKE = "whatsapp-bridge.service"
BAUKONTO = "_apt"
TORCH_INDEX = "https://download.pytorch.org/whl/cpu"
GESUND_URL = os.environ.get("JARVIS_CODE_GESUND", "https://127.0.0.1/api/health")
GESUND_S = 300
# Alte venv (2,5 GB) + neue + Baustand
MIN_FREI = 8 * 1024 ** 3

# Unversioniert und trotzdem Teil des Programms – eine POSITIVLISTE (Mythos P15, 2026-12-07).
# Alles andere Unversionierte im Baum (ausser ``.git``, ``venv`` und den Ausnahmen des Dienstes)
# wird beim Einschalten aussortiert. Bis dahin galt das nur fuer einige Code-Ordner: ein
# eingeschleustes ``uvicorn/`` in der Wurzel (``python -m uvicorn`` laedt es aus dem
# Arbeitsordner), eine Seite unter ``frontend/`` oder ``node_modules`` wurden root-eigen
# uebernommen. ``vendor/`` (dotnet, Tika) und die Clippy-Figur stehen aus Lizenzgruenden nicht
# im Repo; root fuehrt sie nie aus (Grenze im Modulkopf).
BLEIBT = ("vendor/",)
# Figuren des Assistenten (Befund Q14, Rest von P15): bis 2026-12-15 blieb alles unter
# ``frontend/vendor/clippy/`` ungeprueft und wurde root-eigen – der BROWSER fuehrt ``agent.js``
# aus, ein eingeschleustes Skript dort ueberlebte damit den Schutz. Bleiben darf nur eine Datei
# ``agents/<Name>/<FIGUR_DATEIEN>`` mit bekannter sha256: die Clippy-Figur fest, weitere Figuren
# ueber ``FIGUREN_SHA256=<sha256>,…`` in broker.conf (nur Abdruecke, kein Name im Repo).
FIGUREN = "frontend/vendor/clippy/"
FIGUR_DATEIEN = ("agent.js", "map.png", "sounds-mp3.js", "sounds-ogg.js")
FIGUREN_FEST = frozenset({
    "d583546a74d9c1d29d7b014e1537169ed9a3e6bd386f9b6220eda88d3a974dad",  # Clippy/agent.js
    "880b63ac4d3fa84c78eceb02674c9eaedae032b2d85887539a7f6d107e5801e9",  # Clippy/map.png
    "a5f8a2e510cd71efe3ddb22a6fdce1951de849b1d82fc906adc2d59b46d3a36a",  # Clippy/sounds-mp3.js
    "e05350731f58fe58bc350b32dc1a2cde0d014ec43f45f3db2a33f326706ac3cb",  # Clippy/sounds-ogg.js
})
# Werden beim Einschalten frisch geholt bzw. neu gebaut, nie geprueft uebernommen
NEU_GEBAUT = (".git", "venv")

# Schritte je Auftrag mit ihrem Anteil an der Dauer in Prozent (gemessen DEV 2026-12-03:
# 384 s, davon 283 Laden/Bauen). Auftraege ohne Eintrag zeigen keinen Balken.
ABLAUF = {
    "an": (("holen", 2), ("laden", 73), ("einspielen", 17), ("umstellen", 3), ("start", 3), ("festhalten", 2)),
    "kern": (("laden", 80), ("einspielen", 20)),
    "skill": (("laden", 80), ("einspielen", 20)),
}
# Wird aus Quellen uebersetzt und braucht so lange wie rund 100 andere Pakete zusammen
SCHWER = {"numpy": 100, "dlib": 100}

_SKILL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_SHA = re.compile(r"^[0-9a-f]{40}$")


class Fehler(Exception):
    """Vorgang abgebrochen; der Text geht an den Administrator."""


# ── Grundlagen ───────────────────────────────────────────────────────────────

def konf() -> dict:
    """Schluessel aus der root-eigenen broker.conf – gelesen wie in broker_installieren.sh."""
    muster = {"QUELLE": r"github|lokal", "SSH_443": r"[01]", "BRANCH": r"[A-Za-z0-9._/-]+",
              "REPO": r"https://[A-Za-z0-9./_-]+|git@github\.com:[A-Za-z0-9._-]+/[A-Za-z0-9._-]+\.git",
              "SCHLUESSEL": r"/[A-Za-z0-9._/-]+", "CODE_SCHUTZ": r"an|aus",
              # Update mit Rueckweg (backend/broker/rueckweg.py): Sicherung vor jedem Update, wie viele bleiben
              "RUECKWEG": r"an|aus", "RUECKWEG_ANZAHL": r"[1-9]",
              # Mindesthaltedauer fester Staende in Tagen (0 = nur die Anzahl zaehlt)
              "RUECKWEG_HALTEN": r"[0-9]{1,2}",
              # Weitere erlaubte Figuren-Dateien (FIGUREN), je sha256, durch Komma getrennt
              "FIGUREN_SHA256": r"[0-9a-f]{64}(,[0-9a-f]{64})*"}
    erg = {"QUELLE": "github", "SSH_443": "0", "BRANCH": "master", "SCHLUESSEL": "", "CODE_SCHUTZ": "aus",
           "REPO": "https://github.com/dev-core-busy/jarvis.git", "RUECKWEG": "an", "RUECKWEG_ANZAHL": "3",
           "RUECKWEG_HALTEN": "7", "FIGUREN_SHA256": ""}
    if not root_privat(KONF, 0o022):
        return erg
    for zeile in KONF.read_bytes().decode(encoding="utf-8", errors="replace").split("\n"):  # nur an \n (Befund R1)
        s, _, w = zeile.partition("=")
        if s in muster and re.fullmatch(muster[s], w.strip('"')):
            erg[s] = w.strip('"')
    return erg


def root_privat(pfad: Path, maske: int) -> bool:
    """Kein Verweis, root-eigen (im Waechter: der Pruefer selbst), keine Bits aus ``maske``."""
    try:
        st = os.lstat(pfad)
    except OSError:
        return False
    return not stat.S_ISLNK(st.st_mode) and st.st_uid == os.geteuid() and not st.st_mode & maske


def dienstkonto() -> pwd.struct_passwd:
    r = _befehl(["systemctl", "show", "-p", "User", "--value", DIENST], still=True)
    name = (r.stdout or "").strip() or "jarvis"
    if name == "root":
        raise Fehler("Der Dienst läuft als root – dafür gibt es keinen Code-Schutz")
    try:
        return pwd.getpwnam(name)
    except KeyError:
        raise Fehler(f"Dienstkonto {name} gibt es nicht") from None


def git_umgebung(k: dict | None = None) -> dict:
    """Umgebung fuer git als root: Deploy Key und Host-Anker des Brokers, keine fremde
    Konfiguration. ``GIT_*_NAME``: ``git stash`` (update_manager) braucht einen Verfasser."""
    k = k or konf()
    umg = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "HOME": "/root", "LANG": "C.UTF-8",
           "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
           "GIT_AUTHOR_NAME": "jarvis", "GIT_AUTHOR_EMAIL": "jarvis@localhost",
           "GIT_COMMITTER_NAME": "jarvis", "GIT_COMMITTER_EMAIL": "jarvis@localhost"}
    if k["REPO"].startswith("git@"):
        umg["GIT_SSH_COMMAND"] = ssh_befehl(k)
    return umg


def ssh_befehl(k: dict) -> str:
    """Wie in broker_installieren.sh (quelle_holen): fester Schluessel, fester Host-Anker."""
    if not k["SCHLUESSEL"] or not root_privat(Path(k["SCHLUESSEL"]), 0o077):
        raise Fehler("Der Deploy Key des Brokers fehlt oder ist nicht root-eigen (deploy_key_einrichten.sh)")
    if not root_privat(KNOWN, 0o022):
        raise Fehler("Der Host-Anker für GitHub fehlt oder ist fremd beschreibbar")
    teile = ["ssh", "-F", "/dev/null", "-i", k["SCHLUESSEL"], "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
             "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={KNOWN}",
             "-o", "GlobalKnownHostsFile=/dev/null", "-o", "HostKeyAlias=github.com",
             "-o", "HostKeyAlgorithms=ssh-ed25519", "-o", "ConnectTimeout=20"]
    if k["SSH_443"] == "1":
        teile += ["-o", "HostName=ssh.github.com", "-o", "Port=443"]
    return " ".join(teile)


def _befehl(argv: list, *, still: bool = False, timeout: int = 120, umg: dict | None = None,
            cwd=None, eingabe: bytes | None = None) -> subprocess.CompletedProcess:
    r = subprocess.run([str(a) for a in argv], capture_output=True, timeout=timeout, env=umg, cwd=cwd,
                       input=eingabe)
    r.stdout = r.stdout.decode("utf-8", "replace")
    r.stderr = r.stderr.decode("utf-8", "replace")
    if r.returncode != 0 and not still:
        grund = (r.stderr or r.stdout).strip().splitlines()
        raise Fehler(f"{argv[0]} {argv[1] if len(argv) > 1 else ''}: {' / '.join(grund[-3:])[:400]}")
    return r


# Befund Mythos 5.2, P3 (2026-12-07): ein ``.git`` kann vor dem Eigentuemerwechsel dem
# Dienst gehoert haben. Hooks und fsmonitor fuehren dann als root fremden Code aus –
# root-git laeuft deshalb grundsaetzlich ohne beides.
GIT_SICHER = ("-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false")

# Befund Q14 (Rest von P3): Filter-Treiber (``filter.<name>.clean/smudge/process``)
# fuehren beim Auschecken, ``git archive`` und ``git add`` Befehle aus. git selbst weist
# einen Baum ab, dessen ORDNER einem anderen Konto gehoert ("dubious ownership") –
# gehoert aber nur ``.git/config`` (oder eine eingebundene Datei) dem Dienst, lief der
# Filter als root (DEV 15.12.2026 nachgestellt). Vor jedem root-git wird deshalb jeder
# konfigurierte Treiber abgeschaltet; das Lesen der Konfiguration fuehrt nichts aus.
_TREIBER = r"^filter\..+\.(clean|smudge|process)$"
_GIT_BASIS = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "HOME": "/root", "LANG": "C.UTF-8",
              "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}


def treiber_aus(wurzel) -> list[str]:
    """``-c``-Schalter, die jeden Filter-Treiber der Konfiguration von ``wurzel`` abschalten
    (leerer Befehl = kein Filter; ``required`` laesst git dann abbrechen statt laufen).

    Fail-closed: laesst sich die Konfiguration nicht lesen (git nicht startbar, Zeitgrenze),
    WIRFT sie. Ein leeres Ergebnis hiesse "kein Treiber" – und eine Konfiguration, die beim
    Lesen haengt (``include.path`` auf eine FIFO des Dienstes), liefe sonst im folgenden
    root-git mit Treibern. Ein Fehlercode (kein Repository, "dubious ownership") bleibt leer:
    dann scheitert der folgende Aufruf an derselben Stelle selbst."""
    try:
        r = subprocess.run(["git", *GIT_SICHER, "-C", str(wurzel), "config", "--null", "--name-only",
                            "--get-regexp", _TREIBER], capture_output=True, timeout=30, env=dict(_GIT_BASIS))
    except (OSError, subprocess.SubprocessError) as e:
        raise Fehler(f"Die git-Konfiguration unter {wurzel} ist nicht lesbar ({type(e).__name__}) "
                     "– Filter-Treiber lassen sich nicht abschalten") from None
    treiber = sorted({n.rsplit(".", 1)[0] for n in r.stdout.decode("utf-8", "replace").split("\0")
                      if n.startswith("filter.") and n.count(".") >= 2})
    aus = []
    for name in treiber:
        for schluessel in ("clean", "smudge", "process"):
            aus += ["-c", f"{name}.{schluessel}="]
    return aus


def _git(*args, wurzel: Path | None = None, still: bool = False, timeout: int = 120,
         umg: dict | None = None) -> subprocess.CompletedProcess:
    w = wurzel or PROJECT_ROOT
    return _befehl(["git", *GIT_SICHER, *treiber_aus(w), "-C", w, *args], still=still, timeout=timeout,
                   umg=umg or git_umgebung())


@contextmanager
def sperre():
    """Umstellung, Paketlauf und Update schliessen sich aus – auch ueber Prozesse hinweg."""
    fd = os.open(SPERRE, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Fehler("Es läuft bereits ein Vorgang am Programmcode") from None
        yield
    finally:
        os.close(fd)


def _umlegen(von: Path, nach: Path) -> None:
    """Umbenennen; ueber Dateisystemgrenzen kopieren (Eigentuemer und Verweise bleiben)."""
    nach.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.rename(von, nach)
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
        _befehl(["cp", "-a", "--", von, nach], timeout=1800)
        _weg(von)


def _weg(pfad: Path) -> None:
    if pfad.is_symlink() or pfad.is_file():
        pfad.unlink()
    elif pfad.exists():
        shutil.rmtree(pfad)


# ── Stand des laufenden Vorgangs ─────────────────────────────────────────────

class Lauf:
    """Schreibt ``LAUF`` nach jedem Schritt – die Oberflaeche und der Dienst lesen ihn."""

    def __init__(self, kennung: str, art: str, wer: str = ""):
        self.d = {"kennung": kennung, "art": art, "wer": wer, "laeuft": True, "schritt": "", "start": time.time(),
                  "ende": None, "erfolg": None, "fehler": "", "geaendert": [], "aussortiert": [], "protokoll": [],
                  "prozent": 0 if art in ABLAUF else None, "schritt_nr": 0, "schritte": len(ABLAUF.get(art, ())),
                  "paket": None}
        self._schreiben()

    def _schreiben(self) -> None:
        tmp = LAUF.with_name(LAUF.name + ".tmp")
        tmp.write_text(json.dumps(self.d, ensure_ascii=False), encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, LAUF)

    def schritt(self, name: str, text: str) -> None:
        self.d["schritt"] = name
        self._anteil(0.0)
        self.zeile(text)

    def _anteil(self, bruch: float, paket: dict | None = None) -> None:
        """Anteil am Ganzen. Der Balken laeuft nie zurueck; bei einer Ruecknahme gibt es keinen."""
        ablauf = ABLAUF.get(self.d["art"], ())
        nr = next((i for i, (n, _) in enumerate(ablauf) if n == self.d["schritt"]), None)
        self.d["paket"] = paket
        if nr is None:
            self.d.update(prozent=None, schritt_nr=0)
            return
        ist = sum(g for _, g in ablauf[:nr]) + ablauf[nr][1] * min(max(bruch, 0.0), 1.0)
        self.d.update(prozent=max(self.d["prozent"] or 0, int(ist)), schritt_nr=nr + 1)

    def paketstand(self, bruch: float, paket: dict) -> None:
        """Stand im Schritt "laden" – nur fuer die Anzeige, nicht ins Journal."""
        self._anteil(bruch, paket)
        self._schreiben()

    def zeile(self, text: str) -> None:
        self.d["protokoll"] = (self.d["protokoll"] + [text[:400]])[-400:]
        print(f"[Code-Schutz] {text}", flush=True)
        self._schreiben()

    def ende(self, erfolg: bool, fehler: str = "") -> None:
        self.d.update(laeuft=False, erfolg=erfolg, fehler=fehler[:600], ende=time.time(), schritt="", paket=None)
        self._schreiben()


def lauf_lesen() -> dict | None:
    try:
        d = json.loads(LAUF.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if d.get("laeuft") and _befehl(["systemctl", "is-active", EINHEIT], still=True).stdout.strip() \
            not in ("active", "activating", "deactivating"):
        # Die Einheit ist weg, ohne ihr Ende zu vermerken (abgeschossen, Neustart)
        d.update(laeuft=False, erfolg=False, fehler=d.get("fehler") or "Der Vorgang wurde unterbrochen")
    # Dauer vom Server: die Uhr des Browsers kann anders gehen
    d["dauer_s"] = max(0, int((d.get("ende") or time.time()) - d["start"])) if d.get("start") else 0
    return d


class Paketzaehler:
    """Liest aus der Ausgabe von ``pip wheel``, wie weit der Bau ist.

    Die Zeilen kommen aus dem Bau ohne Rechte, sind also nur eine Anzeige: ausgewertet
    werden Paketnamen in fester Form, gesteuert wird damit nichts."""

    NAME = r"([A-Za-z0-9][A-Za-z0-9._-]{0,80})"

    def __init__(self, lauf: Lauf, plan: dict):
        self.lauf, self.norm = lauf, _abh()._norm
        specs = [*plan["kern"], *plan["skill"], *plan["rest"]]
        namen = {self.norm(m[1]) for m in (re.match(self.NAME, str(x)) for x in specs) if m}
        self.geplant = len(namen)
        # dlib steht in keiner Liste, es kommt ueber face-recognition – deshalb auch "gewohnt"
        self.erwartet = namen | set(plan.get("gewohnt") or {})
        self.gesehen: set[str] = set()
        self.fertig: set[str] = set()
        self.name, self.bau = "", False

    def zeile(self, z: str) -> None:
        z = z.strip()
        if m := re.match(rf"Collecting {self.NAME}", z):
            self.name, self.bau = m[1], False
            self.gesehen.add(self.norm(m[1]))
        elif m := re.match(rf"Building wheel for {self.NAME} \(.*\): (started|finished)", z):
            self.name, self.bau = m[1], m[2] == "started"
            if not self.bau:
                self.fertig.add(self.norm(m[1]))
        elif m := re.match(r"Preparing metadata \(.*\): (started|finished)", z):
            # numpy uebersetzt sich schon hier, nicht erst bei "Building wheel"
            self.bau = m[1] == "started"
        else:
            return
        von = max(self.geplant, len(self.gesehen))
        schwer = {n: g for n, g in SCHWER.items() if n in self.erwartet or n in self.gesehen}
        ist = len(self.gesehen) + sum(g for n, g in schwer.items() if n in self.fertig)
        self.lauf.paketstand(ist / max(1, von + sum(schwer.values())),
                             {"name": self.name, "bau": self.bau, "nr": len(self.gesehen), "von": von})


# ── Eigentuemer ──────────────────────────────────────────────────────────────

def _baum(fd_wurzel: int, rel: str, geraet: int):
    """(rel, dirfd, Name, stat) je Eintrag – von oben nach unten, ohne Verweisen zu folgen.

    Das Verzeichnis wird geliefert, BEVOR es betreten wird: der Aufrufer macht es root-eigen,
    und ab dann kann der Dienst darin nichts mehr vertauschen."""
    for name in sorted(os.listdir(fd_wurzel)):
        try:
            st = os.stat(name, dir_fd=fd_wurzel, follow_symlinks=False)
        except OSError:
            continue
        pfad = f"{rel}/{name}" if rel else name
        unter = yield pfad, fd_wurzel, name, st
        if unter is False or not stat.S_ISDIR(st.st_mode) or st.st_dev != geraet:
            continue
        try:
            fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd_wurzel)
        except OSError:
            continue
        try:
            yield from _baum(fd, pfad, geraet)
        finally:
            os.close(fd)


def _besitz(fd: int, name: str, st, uid: int, gid: int, maske: int) -> bool:
    """Eigentuemer setzen und unerwuenschte Rechtebits nehmen. Rueckgabe: ob etwas zu tun war."""
    ziel = stat.S_IMODE(st.st_mode) & ~maske
    link = stat.S_ISLNK(st.st_mode)
    passt = (st.st_uid, st.st_gid) == (uid, gid)
    if passt and (link or ziel == stat.S_IMODE(st.st_mode)):
        return False
    if not passt:
        os.chown(name, uid, gid, dir_fd=fd, follow_symlinks=False)
    if not link:
        os.chmod(name, ziel, dir_fd=fd)   # nach chown: das loescht s-Bits
    return True


def _ordner_root(fd: int, rel: str) -> None:
    """Ein Ordner, in dem root etwas fuer den Dienst anlegt, gehoert root und ist fuer
    niemanden sonst beschreibbar – sonst tauscht der Dienst darin Namen aus."""
    st = os.fstat(fd)
    if st.st_uid != os.geteuid() or st.st_mode & 0o022:
        raise Fehler(f"{rel or 'Programmordner'} gehört nicht root – Ausnahmen werden dort nicht angelegt")


def ausnahmen_anlegen(uid: int, gid: int) -> None:
    """Was dem Dienst gehoert, muss es vor dem Sperren geben: in einem root-eigenen Ordner
    kann er es nicht mehr anlegen.

    Befund Mythos 5.2, P2 (2026-12-07): die erste Fassung ging ueber PFADE. War ein
    Elternordner ein Verweis (``services/whatsapp-bridge`` -> ein Ordner, dessen Inhalt
    root ausfuehrt), legte root dort eine Datei an und gab sie dem Dienst;
    ``follow_symlinks=False`` schuetzte nur den letzten Pfadteil. Jetzt: erst NACHDEM
    Wurzel und Code-Ordner root gehoeren (``eigner_setzen`` ruft es nach dem Durchgang),
    jeder Pfadteil ueber einen Verzeichnis-Deskriptor mit ``O_NOFOLLOW``, Dateien mit
    ``O_EXCL``, Eigentuemer am Deskriptor. Ein Verweis im Pfad bricht ab."""
    frei = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    for a in cs.AUSNAHMEN:
        if a.endswith(".wwebjs_auth/"):
            continue
        teile = a.rstrip("/").split("/")
        fd = os.open(PROJECT_ROOT, os.O_RDONLY | os.O_DIRECTORY)
        try:
            _ordner_root(fd, "")
            rel = ""
            for teil in teile[:-1]:
                rel = f"{rel}/{teil}" if rel else teil
                try:
                    neu = os.open(teil, frei, dir_fd=fd)
                except FileNotFoundError:
                    if a != "vendor/ai-mouse/":
                        break
                    os.mkdir(teil, 0o755, dir_fd=fd)
                    neu = os.open(teil, frei, dir_fd=fd)
                except OSError as e:
                    if e.errno in (errno.ELOOP, errno.ENOTDIR):
                        raise Fehler(f"{rel} ist ein Verweis oder keine Ordner – Umstellung abgebrochen") from None
                    raise
                os.close(fd)
                fd = neu
                _ordner_root(fd, rel)
            else:
                name = teile[-1]
                try:
                    os.stat(name, dir_fd=fd, follow_symlinks=False)
                    continue        # vorhanden (auch als Verweis): der Durchgang hat es schon
                except FileNotFoundError:
                    pass
                if a.endswith("/"):
                    os.mkdir(name, 0o755, dir_fd=fd)
                    ziel = os.open(name, frei, dir_fd=fd)
                else:
                    modus = 0o600 if a == ".env" else 0o644
                    ziel = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, modus, dir_fd=fd)
                    if a.endswith(".json"):
                        os.write(ziel, b"{}\n")
                try:
                    os.fchmod(ziel, 0o755 if a.endswith("/") else modus)
                    os.fchown(ziel, uid, gid)
                finally:
                    os.close(ziel)
        finally:
            os.close(fd)


def eigner_setzen(nur_code: bool = False) -> int:
    """Code gehoert root, die Ausnahmen dem Dienst. Rueckgabe: Zahl der Korrekturen.

    Idempotent; laeuft bei der Umstellung, nach jedem Update und bei jedem Broker-Start."""
    konto = dienstkonto()
    uid, gid, root, n = konto.pw_uid, konto.pw_gid, os.geteuid(), 0
    wurzel = os.open(PROJECT_ROOT, os.O_RDONLY | os.O_DIRECTORY)
    try:
        st = os.fstat(wurzel)
        if st.st_uid != root or st.st_mode & 0o022:
            os.fchown(wurzel, root, os.getegid())
            os.fchmod(wurzel, stat.S_IMODE(st.st_mode) & ~0o022)
            n += 1
        gang = _baum(wurzel, "", st.st_dev)
        antwort = None
        while True:
            try:
                rel, fd, name, st = gang.send(antwort)
            except StopIteration:
                break
            antwort = None
            if cs.ist_ausnahme(rel):
                if nur_code:
                    antwort = False
                elif st.st_uid != uid:
                    os.chown(name, uid, gid, dir_fd=fd, follow_symlinks=False)
                    n += 1
            elif rel == ".git":
                # Lesbar fuer den Dienst (Versionsanzeige), nicht fuer die Sandbox-Benutzer
                n += _besitz(fd, name, st, root, gid, 0o7027)
            else:
                n += _besitz(fd, name, st, root, os.getegid(), 0o7022 if stat.S_ISREG(st.st_mode) else 0o022)
    finally:
        os.close(wurzel)
    # ERST jetzt: die Ordner darueber gehoeren root (P2)
    ausnahmen_anlegen(uid, gid)
    return n


def wurzel_sperren() -> None:
    """Die Wurzel sofort root geben: danach kann der Dienst ``.git`` und ``venv`` nicht
    mehr umbenennen oder ersetzen (P3)."""
    fd = os.open(PROJECT_ROOT, os.O_RDONLY | os.O_DIRECTORY)
    try:
        st = os.fstat(fd)
        os.fchown(fd, os.geteuid(), os.getegid())
        os.fchmod(fd, stat.S_IMODE(st.st_mode) & ~0o022)   # nach fchown: das loescht s-Bits
    finally:
        os.close(fd)


def dienstprozesse_beenden() -> None:
    """Desktop-Sitzung und Reste des Dienstkontos und der Sandbox-Konten beenden.

    Das Dienstkonto ist zugleich das Desktop-Konto: ``systemctl stop`` haelt nur den Dienst
    an (P3). Auch ``datendisk`` braucht es (Dateien offen halten)."""
    konto = dienstkonto()
    _befehl(["loginctl", "terminate-user", konto.pw_name], still=True, timeout=60)
    uids = [konto.pw_uid] + [p.pw_uid for p in pwd.getpwall() if p.pw_name.startswith("jarvis_sandbox")]
    liste = ",".join(map(str, uids))
    for _ in range(20):
        if _befehl(["pgrep", "-U", liste], still=True).returncode != 0:
            return
        time.sleep(0.5)
    _befehl(["pkill", "-KILL", "-U", liste], still=True)
    time.sleep(1)


def _kennung(pfad: Path) -> tuple[int, int]:
    """(Geraet, Inode) eines Ordners – ohne Verweisen zu folgen."""
    st = os.lstat(pfad)
    if not stat.S_ISDIR(st.st_mode):
        raise Fehler(f"{pfad.name} ist kein Ordner")
    return st.st_dev, st.st_ino


def dem_dienst_geben() -> None:
    """Rueckweg: der ganze Baum gehoert wieder dem Dienst (wie vor der Umstellung)."""
    konto = dienstkonto()
    _befehl(["chown", "-hR", f"{konto.pw_uid}:{konto.pw_gid}", PROJECT_ROOT], timeout=600)


def abweichung() -> str:
    """Erster Pfad im Code, den der Dienst aendern koennte – "" = der Schutz wirkt."""
    root = os.geteuid()
    wurzel = os.open(PROJECT_ROOT, os.O_RDONLY | os.O_DIRECTORY)
    try:
        st = os.fstat(wurzel)
        if st.st_uid != root or st.st_mode & 0o022:
            return str(PROJECT_ROOT)
        gang, antwort = _baum(wurzel, "", st.st_dev), None
        while True:
            try:
                rel, _, _, st = gang.send(antwort)
            except StopIteration:
                return ""
            antwort = None
            if cs.ist_ausnahme(rel):
                antwort = False
            elif st.st_uid != root or (not stat.S_ISLNK(st.st_mode) and st.st_mode & 0o022):
                return rel
    finally:
        os.close(wurzel)


def vertrauenswuerdig(pfad: Path) -> bool:
    """Datei UND alle Ordner darueber gehoeren root und sind fuer niemanden sonst
    beschreibbar – erst dann liest root daraus, was installiert wird."""
    p = Path(os.path.abspath(pfad))
    while True:
        if not root_privat(p, 0o022) and not (p == PROJECT_ROOT.parent and _systemordner(p)):
            return False
        if p == PROJECT_ROOT.parent or p == p.parent:
            return True
        p = p.parent


def _systemordner(p: Path) -> bool:
    st = os.lstat(p)
    return st.st_uid == 0 and not st.st_mode & 0o022


# ── git ──────────────────────────────────────────────────────────────────────

def installierter_stand() -> str:
    """Commit unter PROJECT_ROOT – als TEXT gelesen, ohne git in einem fremden Baum (K1)."""
    g = PROJECT_ROOT / ".git"

    def _text(p: Path) -> str:
        try:
            fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
        except OSError:
            return ""
        with os.fdopen(fd, "rb") as f:
            return f.read(4 << 20).decode("ascii", "replace") if stat.S_ISREG(os.fstat(fd).st_mode) else ""

    kopf = _text(g / "HEAD").strip()
    if _SHA.match(kopf):
        return kopf
    m = re.match(r"^ref: (refs/heads/[A-Za-z0-9._/-]{1,200})$", kopf)
    if not m or ".." in m[1]:
        raise Fehler("Der installierte Stand ist nicht lesbar (.git/HEAD)")
    wert = _text(g / m[1]).strip()
    if not _SHA.match(wert):
        wert = next((z.split(" ")[0] for z in _text(g / "packed-refs").splitlines()
                     if z.endswith(" " + m[1]) and _SHA.match(z.split(" ")[0])), "")
    if not wert:
        raise Fehler("Der installierte Stand ist nicht lesbar (Verweis fehlt)")
    return wert


def signatur_pruefen(wurzel: Path, rev: str) -> bool:
    """True = geprueft, False = kein Anker eingerichtet (Bestand). Falsche Signatur wirft."""
    if not SIGNERS.exists():
        return False
    if not root_privat(SIGNERS, 0o022):
        raise Fehler("Der Signatur-Anker ist nicht root-eigen oder fremd beschreibbar")
    # Welches Programm prueft, bestimmt die Art der Signatur im COMMIT, nicht gpg.format:
    # ein PGP-signierter Commit ginge an gpg mit dem Schluesselbund von root (HOME=/root),
    # ein X.509-signierter an gpgsm bzw. an das Programm aus der Repo-Konfiguration – beides
    # am Anker vorbei. Nur SSH-Signaturen zaehlen; die anderen Pruefer scheitern immer.
    r = _git("-c", f"gpg.ssh.allowedSignersFile={SIGNERS}", "-c", "gpg.ssh.program=/usr/bin/ssh-keygen",
             "-c", "gpg.program=/bin/false", "-c", "gpg.x509.program=/bin/false",
             "verify-commit", rev, wurzel=wurzel, still=True)
    if r.returncode != 0:
        raise Fehler("Der Stand auf GitHub ist nicht mit einem zugelassenen Schlüssel signiert")
    return True


def klon_holen(lauf: Lauf, k: dict, stand: str) -> Path:
    """Frischer, vollstaendiger Klon – signierte Spitze, der laufende Stand ist ihr Vorfahre."""
    ziel = ABLAGE / "klon"
    _weg(ziel)
    umg = git_umgebung(k)
    _befehl(["git", "clone", "-q", "--no-checkout", "--branch", k["BRANCH"], k["REPO"], ziel], umg=umg, timeout=1200)
    if not signatur_pruefen(ziel, f"origin/{k['BRANCH']}"):
        lauf.zeile("Hinweis: kein Signatur-Anker eingerichtet – die Herkunft ist nicht geprüft")
    if _git("merge-base", "--is-ancestor", stand, f"origin/{k['BRANCH']}", wurzel=ziel, still=True).returncode != 0:
        raise Fehler(f"Der installierte Stand {stand[:8]} gehört nicht zum Stand auf GitHub")
    _git("update-ref", f"refs/heads/{k['BRANCH']}", stand, wurzel=ziel)
    _git("symbolic-ref", "HEAD", f"refs/heads/{k['BRANCH']}", wurzel=ziel)
    if k["REPO"].startswith("git@"):
        _git("config", "core.sshCommand", ssh_befehl(k), wurzel=ziel)
    return ziel


def versionierte(wurzel: Path, rev: str = "HEAD") -> set[str]:
    return {z for z in _git("ls-tree", "-r", "-z", "--name-only", rev, wurzel=wurzel).stdout.split("\0") if z}


def baum_abweichend(rev: str, ordner: Path, fremde: bool = False) -> list[str]:
    """Dateien in ``ordner``, die nicht dem Commit entsprechen – am INHALT gemessen (Pruefsumme
    des git-Blobs), nicht am Zeitstempel wie ``git status``. ``fremde``: auch Dateien nennen,
    die der Commit nicht kennt (wie ``diff -rq``)."""
    anders, soll = [], set()
    for z in _git("ls-tree", "-r", "-z", rev).stdout.split("\0"):
        if not z:
            continue
        kopf, rel = z.split("\t", 1)
        modus, art, oid = kopf.split()
        if art != "blob":
            continue
        soll.add(rel)
        p = ordner / rel
        h = hashlib.sha1(usedforsecurity=False) if len(oid) == 40 else hashlib.sha256()
        try:
            if modus == "120000":
                inhalt = os.fsencode(os.readlink(p))
                h.update(b"blob %d\0" % len(inhalt) + inhalt)
            else:
                fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                with os.fdopen(fd, "rb") as q:
                    st = os.fstat(fd)
                    if not stat.S_ISREG(st.st_mode):
                        raise OSError
                    h.update(b"blob %d\0" % st.st_size)
                    while block := q.read(1 << 20):
                        h.update(block)
        except OSError:
            anders.append(rel)
            continue
        if h.hexdigest() != oid:
            anders.append(rel)
    if len(soll) < 1:
        raise Fehler("Der Commit enthält keine Dateien")
    if fremde:
        for d, unter, dateien in os.walk(ordner):
            for f in dateien + [u for u in unter if os.path.islink(os.path.join(d, u))]:
                rel = os.path.relpath(os.path.join(d, f), ordner)
                if rel not in soll:
                    anders.append(rel)
    return sorted(anders)


def fassung_bauen(rev: str, bau: Path) -> str:
    """Neue Fassung NEBEN der laufenden aufbauen und mit dem Commit vergleichen (Haertungs-
    liste 116). Rueckgabe: der volle Commit. Wirft, wenn sie nicht vollstaendig ist – dann ist
    an der laufenden noch nichts angefasst."""
    rev = _git("rev-parse", "--verify", f"{rev}^{{commit}}").stdout.strip()
    ordner, roh = bau / "fassung", bau / "fassung.tar"
    _weg(ordner)
    ordner.mkdir(mode=0o700)
    _git("archive", "--format=tar", "-o", roh, rev, timeout=600)
    with tarfile.open(roh) as t:
        t.extractall(ordner, filter="data")
    roh.unlink()
    anders = baum_abweichend(rev, ordner, fremde=True)
    if anders:
        raise Fehler(f"{len(anders)} Datei(en) weichen vom Commit {rev[:8]} ab: " + ", ".join(anders[:5]))
    return rev


def _bleibt(rel: str) -> bool:
    return any(rel == b[:-1] or rel.startswith(b) for b in BLEIBT)


def _ueber_erlaubtem(rel: str) -> bool:
    """Liegt unter diesem Ordner etwas aus der Positivliste, eine Ausnahme oder der Figuren-Ordner?
    Dann wird er durchlaufen statt als Ganzes aussortiert (``frontend/vendor`` ueber den Figuren)."""
    return (rel + "/").startswith(FIGUREN) or any(a.startswith(rel + "/") for a in (*BLEIBT, *cs.AUSNAHMEN, FIGUREN))


def figuren_erlaubt(k: dict | None = None) -> frozenset[str]:
    return FIGUREN_FEST | {s for s in (k if k is not None else konf()).get("FIGUREN_SHA256", "").split(",") if s}


def _figur_ok(rel: str, erlaubt: frozenset[str]) -> bool:
    """Bekannte Figuren-Datei? Form ``agents/<Name>/<Datei>``, echte Datei (kein Verweis),
    sha256 bekannt. Gelesen ohne Verweise; zu dem Zeitpunkt gehoert der Baum schon root."""
    if not rel.startswith(FIGUREN):
        return False
    teile = rel[len(FIGUREN):].split("/")
    if len(teile) != 3 or teile[0] != "agents" or teile[2] not in FIGUR_DATEIEN \
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", teile[1]):
        return False
    try:
        fd = os.open(PROJECT_ROOT / rel, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return False
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return False
        h = hashlib.sha256()
        while block := os.read(fd, 1 << 20):
            h.update(block)
    except OSError:
        return False
    finally:
        os.close(fd)
    return h.hexdigest() in erlaubt


def fremde_dateien(verf: set[str], figuren: frozenset[str] | None = None) -> list[str]:
    """Alles Unversionierte im ganzen Baum – ausser ``.git``, ``venv``, den Ausnahmen des
    Dienstes, der Positivliste ``BLEIBT`` und bekannten Figuren-Dateien (``_figur_ok``).

    Ein Ordner ohne versionierte Datei steht als EIN Eintrag da (``node_modules``, eine
    fremde venv, ein Paketordner) und wird nicht durchlaufen; Verweise werden nie verfolgt.
    ``__pycache__`` verwirft ``bytecode_erneuern``."""
    mit_code: set[str] = set()
    for p in verf:
        p = os.path.dirname(p)
        while p and p not in mit_code:
            mit_code.add(p)
            p = os.path.dirname(p)
    erlaubt = figuren if figuren is not None else figuren_erlaubt()
    erg = []
    for d, unter, dateien in os.walk(PROJECT_ROOT):
        rel_d = os.path.relpath(d, PROJECT_ROOT)
        vor = "" if rel_d == "." else rel_d + "/"
        weiter = []
        for u in sorted(unter):
            rel = vor + u
            if u == "__pycache__" or (not vor and u in NEU_GEBAUT) or cs.ist_ausnahme(rel) or _bleibt(rel):
                continue
            # Ein Verweis auf einen Ordner steht in ``unter``; versioniert ist er eine Datei
            if os.path.islink(os.path.join(d, u)) or (rel not in mit_code and not _ueber_erlaubtem(rel)):
                if rel not in verf:
                    erg.append(rel)
                continue
            weiter.append(u)
        unter[:] = weiter
        for f in sorted(dateien):
            rel = vor + f
            if rel not in verf and not cs.ist_ausnahme(rel) and not _bleibt(rel) and not _figur_ok(rel, erlaubt):
                erg.append(rel)
    return erg


def node_skills(aussortiert: list[str]) -> list[str]:
    """Skills, deren ``node_modules`` aussortiert wurde – sie werden neu gebaut, nicht uebernommen."""
    weg = {r for r in aussortiert if r.endswith("/node_modules")}
    erg = []
    for m in sorted((PROJECT_ROOT / "skills").glob("*/skill.json")):
        try:
            befehle = json.loads(m.read_text(encoding="utf-8")).get("install_commands") or []
        except (OSError, ValueError, AttributeError):
            continue
        if any(isinstance(c, dict) and c.get("creates") in weg for c in befehle):
            erg.append(m.parent.name)
    return erg


def aussortieren(liste: list[str]) -> Path | None:
    if not liste:
        return None
    # Eigener Ordner je Lauf – zwei Laeufe in derselben Sekunde treffen sonst denselben
    ziel = ABLAGE / "aussortiert" / (time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3))
    # Ordner ohne versionierte Datei stehen als Ganzes in der Liste: es bleibt kein leerer zurueck
    for rel in liste:
        _umlegen(PROJECT_ROOT / rel, ziel / rel)
    return ziel


def bytecode_erneuern(verwerfen: bool = False) -> None:
    """Der Dienst kann ``__pycache__`` nicht mehr schreiben; root uebersetzt (fuehrt nicht aus).

    Verworfen wird im GANZEN Baum (ausser venv, .git und den Ausnahmen): Bytecode, den Python
    fuer aktuell haelt, laeuft statt der Quelle – auch unter ``tests/`` oder ``deploy/``."""
    ordner = [PROJECT_ROOT / o for o in ("backend", "skills") if (PROJECT_ROOT / o).is_dir()]
    if verwerfen:
        for d, unter, _ in os.walk(PROJECT_ROOT):
            rel_d = os.path.relpath(d, PROJECT_ROOT)
            vor = "" if rel_d == "." else rel_d + "/"
            if "__pycache__" in unter:
                _weg(Path(d) / "__pycache__")
            unter[:] = [u for u in unter if u != "__pycache__" and not (not vor and u in NEU_GEBAUT)
                        and not cs.ist_ausnahme(vor + u) and not os.path.islink(os.path.join(d, u))]
    _befehl([sys.executable, "-I", "-m", "compileall", "-q", "-j", "0", *ordner], still=True, timeout=600)


# ── Pakete ───────────────────────────────────────────────────────────────────

def _abh():
    """Regeln der Lock-Dateien – eine Quelle mit dem Dienst (braucht ``packaging``)."""
    try:
        from backend import abhaengigkeiten
    except ImportError as e:
        raise Fehler(f"Dem System fehlt ein Python-Paket: {e.name} (apt install python3-packaging)") from None
    return abhaengigkeiten


def installiert(venv: Path) -> dict[str, str]:
    """Name -> Version aus den METADATA der venv. Nur gelesen: root startet dafuer kein
    Python aus der venv."""
    norm, erg = _abh()._norm, {}
    for md in venv.glob("lib/python3*/site-packages/*.dist-info/METADATA"):
        name = version = ""
        with open(md, encoding="utf-8", errors="replace") as f:
            for z in f:
                if not z.strip():
                    break
                if z.startswith("Name:"):
                    name = z[5:].strip()
                elif z.startswith("Version:"):
                    version = z[8:].strip()
        if name and version:
            erg[norm(name)] = version
    return erg


def skills_an(quelle: Path) -> list[str]:
    """Eingeschaltete Skills – der Zustand kommt vom Dienst, die Auswahl nur aus ``quelle``."""
    try:
        d = json.loads((PROJECT_ROOT / "data" / "settings.json").read_text(encoding="utf-8"))
        zustand = d.get("skills") if isinstance(d.get("skills"), dict) else {}
    except (OSError, ValueError):
        zustand = {}
    erg = []
    for mf in sorted((quelle / "skills").glob("*/skill.json")):
        name = mf.parent.name
        try:
            vorgabe = json.loads(mf.read_text(encoding="utf-8")).get("enabled", True)
        except (OSError, ValueError):
            continue
        z = zustand.get(name)
        if (z if isinstance(z, dict) else {}).get("enabled", vorgabe) is True:
            erg.append(name)
    return erg


def skills_mit_paketen(quelle: Path, alt: dict[str, str]) -> list[str]:
    """Ausgeschaltete Skills, deren Pakete trotzdem installiert sind.

    ⚠ WARUM (Probebau DEV 2026-12-02): ``faster-whisper`` steht im Manifest des
    WhatsApp-Skills, gebraucht wird es auch von der Transkription im Chat – auf ECHT ist
    der Skill aus und die Transkription laeuft taeglich. Nach eingeschalteten Skills allein
    waere sie mit der Umstellung still ausgefallen. Der alte Bestand waehlt hier nur aus,
    was der signierte Stand selbst nennt; ein eingeschleustes Paket kommt so nicht mit."""
    erg = []
    for mf in sorted((quelle / "skills").glob("*/skill.json")):
        deps = skill_manifest(quelle, mf.parent.name).get("dependencies") or []
        if any(_abh()._spec_name(str(s)) in alt for s in deps):
            erg.append(mf.parent.name)
    return erg


def skill_manifest(quelle: Path, skill: str) -> dict:
    if not _SKILL.match(skill):
        raise Fehler("Unbekannter Skill")
    try:
        d = json.loads((quelle / "skills" / skill / "skill.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Fehler(f"Skill {skill} nicht gefunden") from None
    return d if isinstance(d, dict) else {}


def paketplan(quelle: Path, skills: list[str], inst: dict[str, str], kern: bool,
              bisher: dict[str, str] | None = None) -> dict:
    """Was fehlt gegenueber ``inst``? ``{kern, skill, rest, fest}``

    ``kern``/``skill``: Lock-Eintraege mit Pruefsummen. ``rest``: ``dependencies`` aus dem
    Manifest, die keine Lock fuehrt. ``fest``: Versionen, an denen ``rest`` nicht ruetteln darf.
    ``bisher``: was vorher installiert war, behaelt seine Fassung, auch indirekt Gebrauchtes
    (``gewohnt``) – ein Umbau der Umgebung ist kein Anlass fuer neue Versionen. Es sind nur
    Grenzen: ein Name, den nichts braucht, kommt dadurch nicht mit."""
    abh = _abh()
    text = (quelle / "requirements.lock").read_text(encoding="utf-8")
    soll, bloecke = abh.lock_versionen(text), abh.lock_bloecke(text)
    if len(soll) < 20:
        raise Fehler(f"requirements.lock unvollständig ({len(soll)} Einträge)")
    plan = {"kern": [bloecke[n] for n, _, _ in abh.lock_abweichungen(inst, soll)] if kern else [],
            "skill": [], "rest": [], "fest": dict(inst), "gewohnt": {}}
    plan["fest"].update(soll if kern else {})
    dabei: set[str] = set()
    for s in skills:
        lock = quelle / "skills" / s / "requirements.lock"
        geführt: set[str] = set()
        if lock.is_file():
            lt = lock.read_text(encoding="utf-8")
            geführt = set(abh.lock_bloecke(lt))
            for block in abh.lock_offen(lock, {**inst, **(soll if kern else {})}, kern=set(soll)):
                name = abh._norm(re.match(r"[A-Za-z0-9._-]+", block)[0])
                if name not in dabei:
                    dabei.add(name)
                    plan["skill"].append(block)
                    plan["fest"][name] = abh.lock_versionen(lt).get(name, "")
        for spec in skill_manifest(quelle, s).get("dependencies") or []:
            name = abh._spec_name(str(spec))
            if name not in geführt and name not in plan["fest"] and name not in dabei:
                dabei.add(name)
                plan["rest"].append(str(spec))
    plan["gewohnt"] = {n: v for n, v in (bisher or {}).items() if n not in plan["fest"] and n != "pip"
                       and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,80}", n) and re.fullmatch(r"[0-9][0-9A-Za-z.+!-]{0,40}", v)}
    return plan


def _einheit(argv: list, eigenschaften: list[str], *, konto: str = "", lauf: Lauf | None = None,
             timeout: int = 3600, zaehler: Paketzaehler | None = None) -> subprocess.CompletedProcess:
    """Befehl in einer eigenen, eingesperrten Einheit; die Ausgabe geht in das Protokoll."""
    grund = ["ProtectSystem=strict", "ProtectHome=yes", "PrivateTmp=yes", "NoNewPrivileges=yes", "UMask=0022",
             "ProtectKernelModules=yes", "ProtectKernelTunables=yes", "ProtectControlGroups=yes",
             "RestrictSUIDSGID=yes", "Nice=10", "CPUWeight=20", "InaccessiblePaths=-/etc/jarvis", "InaccessiblePaths=-/root",
             f"RuntimeMaxSec={timeout}", "TemporaryFileSystem=/mnt"]
    if konto:
        grund += [f"User={konto}", "PrivateDevices=yes", "CapabilityBoundingSet="]
    cmd = ["systemd-run", "--wait", "--pipe", "--collect", "--quiet", "--service-type=exec"]
    for e in grund + eigenschaften:
        cmd += ["-p", e]
    p = subprocess.Popen([*cmd, "--", *[str(a) for a in argv]], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, errors="replace")
    zeilen: list[str] = []
    for z in p.stdout:
        z = z.rstrip()
        zeilen.append(z)
        if zaehler:
            zaehler.zeile(z)
        if lauf and re.match(r"(Building wheel|Successfully|ERROR|added \d+ packages|npm error)", z):
            lauf.zeile(z)
    rc = p.wait()
    return subprocess.CompletedProcess(argv, rc, "\n".join(zeilen[-200:]), "")


def _unter_verbergen() -> list[str]:
    """Daten und Geheimnisse des Dienstes gehen den Paketbau nichts an."""
    return [f"InaccessiblePaths=-{PROJECT_ROOT / a}" for a in ("data", "certs", ".env")]


def raeder_bauen(lauf: Lauf, plan: dict, bau: Path) -> Path:
    """Pakete laden und bauen – als ``BAUKONTO``, ohne Rechte. Rueckgabe: root-eigener Ordner
    mit den fertigen Wheels. Was die Ablage (``paketlager``) in genau dieser Fassung hat,
    wird nicht noch einmal geladen."""
    bereit = bau / "bereit"
    bereit.mkdir(mode=0o755)
    offen = {n: paketlager.holen(LAGER, plan[n], bereit) for n in ("kern", "skill")}
    if da := len(os.listdir(bereit)):
        lauf.zeile(f"{da} Pakete liegen schon geprüft auf dem Server, {len(offen['kern']) + len(offen['skill'])} werden geladen")
    if not (offen["kern"] or offen["skill"] or plan["rest"]):
        return raeder_uebernehmen(None, bau / "raeder", plan["fest"], bereit)
    plan = {**plan, **offen}
    konto = pwd.getpwnam(BAUKONTO)
    ein, arbeit, raus = bau / "ein", bau / "arbeit", bau / "raus"
    for p in (ein, arbeit, raus):
        p.mkdir(mode=0o755)
    for p in (arbeit, raus):
        os.chown(p, konto.pw_uid, konto.pw_gid)
    zeilen = ["set -e", "cd /mnt/arbeit", "export HOME=/mnt/arbeit TMPDIR=/mnt/arbeit/tmp PIP_CONFIG_FILE=/dev/null",
              "export PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_INPUT=1 PIP_PROGRESS_BAR=off PIP_NO_CACHE_DIR=1",
              "mkdir tmp", "python3 -m venv w"]
    for name in ("kern", "skill"):
        if plan[name]:
            (ein / f"{name}.txt").write_text("\n".join(plan[name]) + "\n", encoding="utf-8")
            zeilen.append("w/bin/pip wheel --no-deps --require-hashes -Ccompile-args=-j2 "
                          f"--extra-index-url {TORCH_INDEX} -r /mnt/ein/{name}.txt -w /mnt/raus")
    if plan["rest"]:
        (ein / "rest.txt").write_text("\n".join(plan["rest"]) + "\n", encoding="utf-8")
        for datei, grenzen in (("fest", plan["fest"]), ("gewohnt", plan["gewohnt"])):
            (ein / f"{datei}.txt").write_text("".join(f"{n}=={v}\n" for n, v in sorted(grenzen.items()) if v),
                                              encoding="utf-8")
        ruf = ("w/bin/pip wheel --find-links /mnt/raus --find-links /mnt/bereit --find-links /mnt/lager "
               "-c /mnt/ein/fest.txt -r /mnt/ein/rest.txt -w /mnt/raus")
        netz = f"{ruf} --extra-index-url {TORCH_INDEX}"
        # Erst nur aus der Ablage, dann mit den bisherigen Fassungen aus dem Netz; vertragen
        # die sich nicht, nur mit den Locks
        zeilen.append(f"{ruf} --no-index -c /mnt/ein/gewohnt.txt || {netz} -c /mnt/ein/gewohnt.txt || {netz}")
    (ein / "bau.sh").write_text("\n".join(zeilen) + "\n", encoding="utf-8")
    r = _einheit(["/bin/bash", "/mnt/ein/bau.sh"],
                 [f"BindReadOnlyPaths={ein}:/mnt/ein", f"BindPaths={arbeit}:/mnt/arbeit",
                  f"BindPaths={raus}:/mnt/raus", f"BindReadOnlyPaths={bereit}:/mnt/bereit",
                  f"BindReadOnlyPaths=-{LAGER}:/mnt/lager", *_unter_verbergen()], konto=BAUKONTO, lauf=lauf,
                 zaehler=Paketzaehler(lauf, plan))
    if r.returncode != 0:
        raise Fehler("Pakete laden/bauen: " + " / ".join(r.stdout.splitlines()[-4:])[-400:])
    return raeder_uebernehmen(raus, bau / "raeder", plan["fest"], bereit)


def raeder_uebernehmen(von: Path | None, nach: Path, fest: dict[str, str], bereit: Path | None = None) -> Path:
    """Nur gewoehnliche ``.whl``-Dateien, als Kopie von root. Je Paket genau eines: was der
    Bau zusaetzlich in anderer Fassung mitbringt, faellt gegen die feste Version weg.
    ``bereit``: geprueft aus der Ablage – sie gehen vor, der Bau ersetzt sie nicht."""
    norm = _abh()._norm
    nach.mkdir(mode=0o755)
    gewaehlt: dict[str, str] = {}
    fertig = sorted(os.listdir(bereit)) if bereit else []
    vergeben = {norm(f.split("-", 1)[0]) for f in fertig}
    for f in fertig:
        os.rename(bereit / f, nach / f)
    for f in sorted(os.listdir(von)) if von else []:
        m = re.fullmatch(r"([A-Za-z0-9._]+)-([A-Za-z0-9._+!]+)(?:-\d[^-]*)?-[^-]+-[^-]+-[^-]+\.whl", f)
        if not m:
            raise Fehler(f"Unerwartete Datei aus dem Paketbau: {f[:80]}")
        name, version = norm(m[1]), m[2]
        if name in vergeben:
            continue
        soll = fest.get(name)
        if name in gewaehlt and soll and version.replace("_", "+") != soll:
            continue
        gewaehlt[name] = f
    for f in gewaehlt.values():
        fd = os.open(von / f, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as q, open(nach / f, "wb") as z:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise Fehler(f"Unerwartete Datei aus dem Paketbau: {f[:80]}")
            shutil.copyfileobj(q, z, 1 << 20)
        os.chmod(nach / f, 0o644)
    return nach


def raeder_installieren(raeder: Path | None, venv: Path, neu: bool) -> None:
    """Fertige Pakete in ``venv`` einspielen – root, aber ohne Netz und nur mit Schreibrecht
    auf die venv. Sie haengt dabei an ihrem endgueltigen Ort: pip schreibt den Pfad in jedes
    Startskript."""
    ziel = PROJECT_ROOT / "venv"
    befehl = "set -e; "
    if neu:
        befehl += f"python3 -m venv {ziel}; "
    if raeder is not None:
        befehl += (f"{ziel}/bin/python -I -m pip install --no-index --no-deps --no-input --root-user-action=ignore "
                   "--disable-pip-version-check -q /mnt/raeder/*.whl")
    binden = [f"BindPaths={venv}:{ziel}"] if venv != ziel else [f"ReadWritePaths={ziel}"]
    if raeder is not None:
        binden.append(f"BindReadOnlyPaths={raeder}:/mnt/raeder")
    r = _einheit(["/bin/bash", "-c", befehl],
                 [*binden, "PrivateNetwork=yes", *_unter_verbergen(),
                  "CapabilityBoundingSet=CAP_CHOWN CAP_DAC_OVERRIDE CAP_FOWNER"], timeout=1800)
    if r.returncode != 0:
        raise Fehler("Pakete einspielen: " + " / ".join(r.stdout.splitlines()[-4:])[-400:])


def venv_pruefen(venv: Path) -> tuple[bool, str]:
    """``pip check`` und Import der Kernpakete – ausgefuehrt als DIENST, nicht als root."""
    abh, ziel, konto = _abh(), PROJECT_ROOT / "venv", dienstkonto().pw_name
    binden = [f"BindReadOnlyPaths={venv}:{ziel}"] if venv != ziel else []
    imp = "import sys\nfor n in sys.argv[1:]:\n    print('import', n, flush=True); __import__(n)\n"
    for argv, was in (([ziel / "bin/python", "-c", imp, *abh.IMPORT_TEST], "Import-Test"),
                      ([ziel / "bin/python", "-m", "pip", "check"], "pip check")):
        r = _einheit(argv, [*binden, "PrivateNetwork=yes", "Environment=PYTHONDONTWRITEBYTECODE=1",
                            f"WorkingDirectory=/"], konto=konto, timeout=600)
        if r.returncode != 0:
            return False, f"{was}: " + " / ".join(r.stdout.splitlines()[-3:])[-300:]
    return True, ""


def stand_festhalten(ordner: Path | None = None, beleg: str = "venv_stand.json.gz") -> int:
    """Pruefsumme jeder Datei der venv (oder von ``ordner``: aimaus_sdk.py) – der
    AIDE-Abgleich erklaert damit genau das, was der Broker eingespielt hat."""
    venv, erg = ordner or PROJECT_ROOT / "venv", {}
    for d, unter, dateien in os.walk(venv):
        unter[:] = [u for u in unter if u != "__pycache__"]
        for f in dateien + [u for u in unter if os.path.islink(os.path.join(d, u))]:
            p = os.path.join(d, f)
            rel = os.path.relpath(p, venv)
            if os.path.islink(p):
                erg[rel] = "-> " + os.readlink(p)
                continue
            h = hashlib.sha256()
            with open(p, "rb") as q:
                while block := q.read(1 << 20):
                    h.update(block)
            erg[rel] = h.hexdigest()
    ABLAGE.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = ABLAGE / (beleg + ".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as z:
        json.dump(erg, z)
    os.chmod(tmp, 0o600)
    os.replace(tmp, ABLAGE / beleg)
    return len(erg)


def gesamtplan(inst: dict[str, str]) -> dict:
    """Paketplan fuer einen vollstaendigen Neubau des laufenden Stands."""
    skills = sorted(set(skills_an(PROJECT_ROOT)) | set(skills_mit_paketen(PROJECT_ROOT, inst)))
    return paketplan(PROJECT_ROOT, skills, {}, kern=True, bisher=inst)


def aufheben(lauf: Lauf, plan: dict, raeder: Path, vorher: dict[str, str]) -> None:
    """Eingespielte Pakete dauerhaft ablegen. Scheitert das, ist der Lauf trotzdem gut – der
    naechste laedt dann eben wieder.

    ⚠ Es bleibt auch, was ein NEUBAU laut Lock braeuchte (DEV 2026-12-23): Pakete eines
    ausgeschalteten Skills hebt niemand an, installiert ist dort eine andere Fassung – ein
    Lauf, der nur ``pip`` einspielte, warf deshalb sieben davon aus der Ablage."""
    behalten: dict[str, set[str]] = {}
    try:
        neubau = gesamtplan(installiert(PROJECT_ROOT / "venv"))
        for n, v in map(paketlager._kennung, [*neubau["kern"], *neubau["skill"]]):
            behalten.setdefault(n, set()).add(v)
    except (Fehler, OSError, ValueError) as e:
        lauf.zeile(f"Hinweis: der Bedarf eines Neubaus ließ sich nicht bestimmen ({e})")
    for stand in (vorher, installiert(PROJECT_ROOT / "venv")):
        for n, v in stand.items():
            behalten.setdefault(n, set()).add(v)
    try:
        n = paketlager.einlagern(LAGER, raeder, [*plan["kern"], *plan["skill"]], behalten)
        lauf.zeile(f"{n} Pakete liegen für den nächsten Lauf auf dem Server")
    except (OSError, ValueError) as e:
        lauf.zeile(f"Hinweis: die Pakete ließen sich nicht aufheben ({e})")


def vorrat(lauf: Lauf) -> None:
    """Alle Pakete des laufenden Stands in die Ablage holen, ohne etwas einzuspielen (nur
    Konsole). Danach laesst sich die Umgebung ohne PyPI neu bauen."""
    inst = installiert(PROJECT_ROOT / "venv")
    plan = gesamtplan(inst)
    with baustelle() as bau:
        lauf.schritt("laden", "Pakete für die Ablage werden geladen und gebaut …")
        aufheben(lauf, plan, raeder_bauen(lauf, plan, bau), inst)


def paketlauf(lauf: Lauf, art: str, skill: str) -> None:
    """Auftrag des Dienstes im gesperrten Zustand: ``kern``, ``skill`` oder ``node``; von der
    Konsole auch ``vorrat``."""
    if konf()["CODE_SCHUTZ"] != "an":
        raise Fehler("Der Code-Schutz ist aus – der Dienst installiert selbst")
    for teil in ("requirements.lock", "skills", "venv"):
        if not vertrauenswuerdig(PROJECT_ROOT / teil):
            raise Fehler(f"{teil} gehört nicht root – es wird nichts installiert")
    if art == "node":
        return node_pakete(lauf, skill)
    if art == "vorrat":
        return vorrat(lauf)
    if art not in ("kern", "skill"):
        raise Fehler("Unbekannter Auftrag")
    if art == "skill":
        skill_manifest(PROJECT_ROOT, skill)
        if not vertrauenswuerdig(PROJECT_ROOT / "skills" / skill / "skill.json"):
            raise Fehler("Dieser Skill gehört nicht zum Programm")
    venv = PROJECT_ROOT / "venv"
    vorher = installiert(venv)
    plan = paketplan(PROJECT_ROOT, [skill] if art == "skill" else [], vorher, kern=art == "kern")
    if not (plan["kern"] or plan["skill"] or plan["rest"]):
        lauf.zeile("Nichts zu installieren")
        return None
    with baustelle() as bau:
        lauf.schritt("laden", "Pakete werden geladen und gebaut …")
        raeder = raeder_bauen(lauf, plan, bau)
        lauf.schritt("einspielen", "Pakete werden eingespielt …")
        # Verweise statt Kopie: pip loescht und schreibt neu, es aendert keine Datei am Ort
        alt = bau / "venv.vorher"
        _befehl(["cp", "-al", "--", venv, alt], timeout=600)
        gesund_vorher, _ = venv_pruefen(venv)
        try:
            raeder_installieren(raeder, venv, neu=False)
            ok, grund = venv_pruefen(venv)
            # Nur eine VERSCHLECHTERUNG zaehlt (pip check meldet manchmal schon vorher etwas)
            if not ok and gesund_vorher:
                raise Fehler(grund)
        except Exception:
            lauf.schritt("zurueck", "Der vorige Paketstand wird wiederhergestellt …")
            _umlegen(venv, bau / "venv.verworfen")
            _umlegen(alt, venv)
            raise
        aufheben(lauf, plan, raeder, vorher)
    nachher = installiert(venv)
    lauf.d["geaendert"] = sorted(f"{n} {vorher.get(n, '-')} -> {v}" for n, v in nachher.items() if vorher.get(n) != v)
    stand_festhalten()
    return None


def node_pakete(lauf: Lauf, skill: str, schritt: bool = True) -> None:
    """``npm``-Installation eines Skills (``install_commands``) – gebaut ohne Rechte, der
    fertige ``node_modules``-Ordner wird root-eigen uebernommen. ``schritt=False``: als Zeile
    im laufenden Vorgang (Einschalten), ohne eigenen Schritt."""
    for c in skill_manifest(PROJECT_ROOT, skill).get("install_commands") or []:
        argv, ort = c.get("cmd") or [], str(c.get("cwd") or "")
        if argv[:1] != ["npm"] or not re.fullmatch(r"(services|skills)/[A-Za-z0-9_-]+", ort) \
                or c.get("creates") != f"{ort}/node_modules":
            raise Fehler("Diesen Installationsbefehl führt der Root-Broker nicht aus")
        ziel = PROJECT_ROOT / ort
        if not vertrauenswuerdig(ziel / "package-lock.json"):
            raise Fehler(f"{ort}/package-lock.json fehlt oder gehört nicht root")
        konto = pwd.getpwnam(BAUKONTO)
        with baustelle() as bau:
            arbeit = bau / "arbeit"
            (arbeit / "node").mkdir(parents=True, mode=0o755)
            for f in ("package.json", "package-lock.json"):
                shutil.copyfile(ziel / f, arbeit / "node" / f)
            for p in [arbeit, *arbeit.rglob("*")]:
                os.chown(p, konto.pw_uid, konto.pw_gid)
            (lauf.schritt if schritt else lambda _n, t: lauf.zeile(t))("laden", f"Node-Pakete für {ort} werden geladen …")
            r = _einheit(["/bin/bash", "-c", "cd /mnt/arbeit/node && HOME=/mnt/arbeit npm ci --omit=dev --no-fund --no-audit"],
                         [f"BindPaths={arbeit}:/mnt/arbeit", *_unter_verbergen()], konto=BAUKONTO, lauf=lauf)
            if r.returncode != 0:
                raise Fehler("npm: " + " / ".join(r.stdout.splitlines()[-4:])[-400:])
            fertig = bau / "node_modules"
            baum_uebernehmen(arbeit / "node" / "node_modules", fertig)
            if (ziel / "node_modules").exists():
                _umlegen(ziel / "node_modules", bau / "node_modules.alt")
            _umlegen(fertig, ziel / "node_modules")
        lauf.d["geaendert"].append(f"{ort}/node_modules")


def baum_uebernehmen(von: Path, nach: Path) -> None:
    """Fremd gebauten Ordner als root-eigene Kopie uebernehmen: nur Dateien, Ordner und
    Verweise, die innerhalb bleiben; keine s-Bits, kein fremdes Schreibrecht."""
    nach.mkdir(mode=0o755)
    for d, unter, dateien in os.walk(von):
        rel = os.path.relpath(d, von)
        for name in sorted(unter + dateien):
            q, z = Path(d) / name, nach / rel / name
            st = os.lstat(q)
            if stat.S_ISLNK(st.st_mode):
                ziel = os.readlink(q)
                fuehrt = os.path.normpath(os.path.join(rel, ziel))
                if os.path.isabs(ziel) or fuehrt.startswith(".."):
                    raise Fehler(f"Verweis führt nach draußen: {rel}/{name}")
                os.symlink(ziel, z)
            elif stat.S_ISDIR(st.st_mode):
                z.mkdir(mode=0o755)
            elif stat.S_ISREG(st.st_mode):
                shutil.copyfile(q, z, follow_symlinks=False)
                os.chmod(z, 0o755 if st.st_mode & 0o100 else 0o644)
            else:
                raise Fehler(f"Unerwartete Dateiart: {rel}/{name}")


@contextmanager
def baustelle():
    """Arbeitsordner unter ABLAGE (gleiches Dateisystem wie der Code, ueberlebt kein Ende)."""
    ABLAGE.mkdir(mode=0o700, parents=True, exist_ok=True)
    for rest in ABLAGE.glob("bau-*"):
        _weg(rest)
    bau = ABLAGE / f"bau-{secrets.token_hex(4)}"
    bau.mkdir(mode=0o755)
    try:
        yield bau
    finally:
        _weg(bau)


# ── Ein- und Ausschalten ─────────────────────────────────────────────────────

def _konf_setzen(wert: str) -> None:
    """Schalter in broker.conf und der Zeitpunkt – der AIDE-Abgleich erklaert damit den
    Wechsel des Eigentuemers genau dann, wenn er hier veranlasst wurde."""
    from backend import eigene_dateien, mail_meldung
    ABLAGE.mkdir(mode=0o700, parents=True, exist_ok=True)
    (ABLAGE / "schalter.json").write_text(json.dumps({"wert": wert, "zeit": time.time()}), encoding="utf-8")
    with eigene_dateien.schreibt(str(KONF)):
        mail_meldung._konf_schreiben({"CODE_SCHUTZ": wert})


def _gesund(lauf: Lauf) -> bool:
    # Genau das Zertifikat, das der Dienst ausliefert, ist der Anker. Der Name passt nicht
    # (Loopback statt Servername), die Gegenstelle schon.
    ctx = ssl.create_default_context(cafile=str(PROJECT_ROOT / "certs" / "server.crt"))
    ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    ctx.check_hostname = False
    ende = time.monotonic() + GESUND_S
    while time.monotonic() < ende:
        try:
            with urllib.request.urlopen(GESUND_URL, timeout=5, context=ctx) as r:
                if r.status == 200:
                    return True
        except Exception:  # noqa: BLE001 – der Dienst startet noch
            pass
        time.sleep(3)
    lauf.zeile("Der Dienst antwortet nach dem Start nicht")
    return False


def vorpruefung() -> dict:
    """Was beim Einschalten geschaehe – ohne etwas zu aendern."""
    k, hinweise, gruende = konf(), [], []
    for prog in ("git", "systemd-run", "cp"):
        if not shutil.which(prog):
            gruende.append(f"{prog} fehlt")
    try:
        konto = dienstkonto()
        stand = installierter_stand()
        if k["REPO"].startswith("git@"):
            ssh_befehl(k)
        pwd.getpwnam(BAUKONTO)
        _abh()
    except KeyError:
        gruende.append(f"Systemkonto {BAUKONTO} fehlt")
        konto, stand = None, ""
    except Fehler as e:
        gruende.append(str(e))
        konto, stand = None, ""
    if not (PROJECT_ROOT / "requirements.lock").is_file():
        gruende.append("requirements.lock fehlt")
    if shutil.disk_usage(ABLAGE if ABLAGE.exists() else ABLAGE.parent).free < MIN_FREI:
        gruende.append("Zu wenig freier Platz (8 GB nötig)")
    if k["QUELLE"] == "lokal":
        hinweise.append("Entwicklungsserver: der nicht eingecheckte Arbeitsstand bleibt stehen")
    return {"moeglich": not gruende, "gruende": gruende, "hinweise": hinweise, "stand": stand[:8],
            "konto": konto.pw_name if konto else ""}


def einschalten(lauf: Lauf) -> None:
    v = vorpruefung()
    if not v["moeglich"]:
        raise Fehler("; ".join(v["gruende"]))
    k, lokal = konf(), konf()["QUELLE"] == "lokal"
    if k["CODE_SCHUTZ"] == "an" and not abweichung():
        lauf.zeile("Der Programmcode ist schon geschützt")
        return
    stand = installierter_stand()
    with baustelle() as bau:
        lauf.schritt("holen", f"Programmstand {stand[:8]} wird frisch geholt und geprüft …")
        klon = klon_holen(lauf, k, stand)
        verf = versionierte(klon)
        drin = sorted(p for p in verf if cs.ist_ausnahme(p))
        if drin and not lokal:
            raise Fehler("Dieser Stand ist zu alt: versionierte Dateien liegen bei den Betriebsdaten – erst aktualisieren")
        quelle = bau / "quelle"
        quelle.mkdir()
        roh = bau / "quelle.tar"
        _git("archive", "-o", roh, stand, "requirements.lock", "skills", wurzel=klon)
        with tarfile.open(roh) as t:
            t.extractall(quelle, filter="data")

        lauf.schritt("laden", "Die Python-Umgebung wird neu gebaut. Das dauert einige Minuten, der Dienst läuft weiter …")
        alt = installiert(PROJECT_ROOT / "venv")
        skills = sorted(set(skills_an(quelle)) | set(skills_mit_paketen(quelle, alt)))
        plan = paketplan(quelle, skills, {}, kern=True, bisher=alt)
        raeder = raeder_bauen(lauf, plan, bau)
        venv_neu = bau / "venv.neu"
        venv_neu.mkdir(mode=0o755)
        lauf.schritt("einspielen", f"{len(os.listdir(raeder))} Pakete werden eingespielt …")
        raeder_installieren(raeder, venv_neu, neu=True)
        ok, grund = venv_pruefen(venv_neu)
        if not ok and grund.startswith("Import-Test"):
            raise Fehler(grund)
        if not ok:
            lauf.zeile("Hinweis – " + grund)
        entfallen = sorted(set(alt) - set(installiert(venv_neu)) - {"pip", "setuptools", "wheel"})
        if entfallen:
            lauf.zeile("Nicht mehr dabei (weder das Programm noch ein Skill nennt sie): " + ", ".join(entfallen))

        lauf.schritt("umstellen", "Der Dienst wird angehalten und umgestellt …")
        bruecke = _befehl(["systemctl", "is-active", BRUECKE], still=True).stdout.strip() == "active"
        _befehl(["systemctl", "stop", *([BRUECKE] if bruecke else []), DIENST], timeout=180)
        vorher = ABLAGE / "vorher"
        _weg(vorher)
        vorher.mkdir(mode=0o700)
        aussortiert: list[str] = []
        ablage_aus: Path | None = None
        try:
            # P3 (2026-12-07): zwischen dem Tausch von ``.git`` und dem Eigentuemerwechsel
            # konnte ein Prozess des Dienstkontos (Desktop, Sandbox) ``.git`` gegen ein
            # eigenes tauschen – root machte es root-eigen und fuehrte git darin aus. Erst
            # die Wurzel sperren und die Prozesse beenden, DANN tauschen, danach messen.
            wurzel_sperren()
            dienstprozesse_beenden()
            # Soll = der Klon bzw. die neue venv, gemessen VOR dem Verschieben (die Baustelle
            # liegt auf dem Dateisystem des Codes, ``rename`` behaelt die Inode).
            git_soll, venv_soll = _kennung(klon / ".git"), _kennung(venv_neu)
            _umlegen(PROJECT_ROOT / ".git", vorher / "git")
            _umlegen(klon / ".git", PROJECT_ROOT / ".git")
            _umlegen(PROJECT_ROOT / "venv", vorher / "venv")
            _umlegen(venv_neu, PROJECT_ROOT / "venv")
            if git_soll[0] != os.lstat(PROJECT_ROOT).st_dev:
                # Ueber Dateisystemgrenzen kopiert: neue Inode, gemessen nach der Kopie
                git_soll, venv_soll = _kennung(PROJECT_ROOT / ".git"), _kennung(PROJECT_ROOT / "venv")
            eigner_setzen()
            if _kennung(PROJECT_ROOT / ".git") != git_soll or _kennung(PROJECT_ROOT / "venv") != venv_soll:
                raise Fehler(".git oder venv wurde während der Umstellung ausgetauscht")
            # AB HIER kann der Dienstbenutzer im Code nichts mehr vertauschen
            if lokal:
                _git("read-tree", "HEAD")
                _git("update-index", "-q", "--refresh", still=True)
                verf |= {z for z in _git("ls-files", "-z", "--others", "--exclude-standard").stdout.split("\0") if z}
            else:
                _abweichungen_sichern(lauf)
                _git("reset", "-q", "--hard", stand, timeout=300)
            aussortiert = fremde_dateien(verf)
            ablage_aus = aussortieren(aussortiert)
            bytecode_erneuern(verwerfen=True)
            eigner_setzen(nur_code=True)
            _konf_setzen("an")
            schreibpfade_erneuern()
            lauf.schritt("start", "Der Dienst startet …")
            _befehl(["systemctl", "start", DIENST, *([BRUECKE] if bruecke else [])], timeout=180)
            if not _gesund(lauf):
                raise Fehler("Der Dienst startete mit der neuen Umgebung nicht")
            rest = abweichung()
            if rest:
                raise Fehler(f"Der Dienst könnte {rest} noch ändern")
        except Exception as e:
            lauf.schritt("zurueck", f"Zurück zum vorigen Zustand: {e}")
            _zuruecknehmen(vorher, aussortiert, ablage_aus, bruecke)
            raise
        aufheben(lauf, plan, raeder, {})
        if aussortiert:
            lauf.d["aussortiert"] = aussortiert[:200]
            lauf.zeile(f"{len(aussortiert)} Datei(en) gehörten nicht zum Programm und liegen jetzt in {ablage_aus}")
        _weg(vorher / "venv")
    _weg(ABLAGE / "klon")
    # node_modules wurde nicht uebernommen (P15): neu bauen. Ein Fehlschlag nimmt die
    # Umstellung nicht zurueck – der Skill nennt den Weg (Pakete neu einspielen).
    gebaut = False
    for skill in node_skills(aussortiert):
        try:
            node_pakete(lauf, skill, schritt=False)
            gebaut = True
        except Fehler as e:
            lauf.zeile(f"Node-Pakete für {skill} bitte über die Skill-Verwaltung neu einspielen: {e}")
    if gebaut and bruecke:
        _befehl(["systemctl", "restart", BRUECKE], still=True, timeout=180)
    lauf.schritt("festhalten", "Prüfsummen für die nächtliche Integritätsprüfung …")
    stand_festhalten()
    lauf.zeile("Der Programmcode gehört jetzt root")


def schreibpfade_erneuern() -> None:
    """Haertungsliste 347: die Schreibpfade des Dienstes (ReadWritePaths) folgen dem Code-Schutz.

    Mit Schutz nur die ``AUSNAHMEN``, ohne den ganzen Baum. Den Drop-in schreibt EINE Stelle,
    ``deploy/security/haertung_installieren.sh`` (auch bei jedem Broker-Start) – sie MISST, ob der
    Baum root gehoert. Deshalb hier VOR jedem Dienststart nach einem Eigentuemerwechsel: sonst liefe
    der Dienst nach dem Ausschalten bis zum naechsten Broker-Start in einem Namensraum, in dem er
    seinen eigenen Baum nicht schreiben kann (Updates scheiterten). Ein Fehlschlag haelt den Vorgang
    nicht auf: der Drop-in bleibt dann, wie er war, und der naechste Broker-Start zieht ihn nach."""
    skript = CODE_ROOT / "deploy" / "security" / "haertung_installieren.sh"
    if skript.is_file():
        _befehl(["bash", skript, PROJECT_ROOT], still=True, timeout=180)


def _abweichungen_sichern(lauf: Lauf) -> None:
    """Geaenderte versionierte Dateien vor dem Zuruecksetzen sichern und benennen."""
    _git("read-tree", "HEAD")
    namen = [z for z in _git("diff-files", "-z", "--name-only", "--diff-filter=d").stdout.split("\0") if z]
    if not namen:
        return
    # Neue Dateizeiten machen jede Datei "verdaechtig" – erst der Inhalt entscheidet
    _git("update-index", "-q", "--refresh", still=True)
    namen = [z for z in _git("diff-files", "-z", "--name-only", "--diff-filter=d").stdout.split("\0") if z]
    if not namen:
        return
    ziel = ABLAGE / ("abweichungen-" + time.strftime("%Y%m%d-%H%M%S") + ".tgz")
    with tarfile.open(ziel, "w:gz") as t:
        for n in namen:
            t.add(PROJECT_ROOT / n, arcname=n, recursive=False)
    os.chmod(ziel, 0o600)
    lauf.zeile(f"{len(namen)} geänderte Programmdatei(en) zurückgesetzt, Sicherung: {ziel} – " + ", ".join(namen[:10]))


def _zuruecknehmen(vorher: Path, aussortiert: list[str], ablage_aus: Path | None, bruecke: bool) -> None:
    for rel in aussortiert:
        if ablage_aus and (ablage_aus / rel).exists():
            _umlegen(ablage_aus / rel, PROJECT_ROOT / rel)
    for teil, name in (("git", ".git"), ("venv", "venv")):
        if (vorher / teil).exists():
            _weg(PROJECT_ROOT / name)
            _umlegen(vorher / teil, PROJECT_ROOT / name)
    _konf_setzen("aus")
    dem_dienst_geben()
    schreibpfade_erneuern()
    _befehl(["systemctl", "start", DIENST, *([BRUECKE] if bruecke else [])], still=True, timeout=180)


def ausschalten(lauf: Lauf) -> None:
    """Der Baum gehoert wieder dem Dienst; er holt Updates und Pakete selbst."""
    _konf_setzen("aus")
    # Der Dienst kann den Deploy Key von root nicht lesen: Zugang von vor der Umstellung
    alt = ABLAGE / "vorher" / "git" / "config"
    for schluessel, vorgabe in (("remote.origin.url", konf()["REPO"]), ("core.sshCommand", "")):
        r = _befehl(["git", "config", "-f", alt, "--get", schluessel], still=True, umg=git_umgebung())
        wert = r.stdout.strip() if r.returncode == 0 else vorgabe
        if wert:
            _git("config", schluessel, wert, still=True)
        else:
            _git("config", "--unset-all", schluessel, still=True)
    lauf.schritt("umstellen", "Der Programmcode wird dem Dienst zurückgegeben …")
    dem_dienst_geben()
    # Der laufende Dienst behaelt den engen Namensraum bis zu seinem Neustart (347)
    schreibpfade_erneuern()
    _befehl(["systemctl", "try-restart", DIENST], still=True, timeout=180)
    lauf.zeile("Der Code-Schutz ist aus")


def halten() -> int:
    """Beim Broker-Start: Eigentuemer geradeziehen. Exit 3 = der Schutz ist aus."""
    if konf()["CODE_SCHUTZ"] != "an":
        return 3
    try:
        with sperre():
            n = eigner_setzen()
            bytecode_erneuern()
    except Fehler as e:
        print(f"[Code-Schutz] {e}", flush=True)
        return 1
    print(f"[Code-Schutz] Programmcode gehört root ({n} Korrekturen)", flush=True)
    return 0


# ── Update (git) ─────────────────────────────────────────────────────────────

def _update_modul(sprache: str):
    """``backend.update_manager`` mit der Umgebung des Brokers: dieselben Regeln fuer
    Signatur, Vorspulen, Sicherung und Konflikte wie ohne Schutz – nur als root."""
    from backend import update_manager as um
    umg = git_umgebung()
    if sprache and sprache != "de":
        umg["LANGUAGE"] = "en"
    um.ROOT_UMGEBUNG = umg
    return um


def _bereit() -> None:
    if konf()["CODE_SCHUTZ"] != "an":
        raise Fehler("Der Code-Schutz ist aus – der Dienst aktualisiert selbst")
    if not vertrauenswuerdig(PROJECT_ROOT / ".git" / "config"):
        raise Fehler(".git gehört nicht root – git wird dort nicht als root ausgeführt")


def update_holen(sprache: str = "") -> dict:
    """``git fetch`` fuer die Anzeige verfuegbarer Updates."""
    try:
        _bereit()
        with sperre():
            rc, _, err = _update_modul(sprache).fetch_lokal()
    except Fehler as e:
        return {"ok": False, "meldung": str(e)}
    return {"ok": rc == 0, "meldung": err[-600:]}


def _neben_aufbauen(vorher: str, bau: Path, stand: dict) -> None:
    """Vor dem Pull: geholten Stand daneben aufbauen und merken, was am Programm schon vorher
    abwich (Entwicklungsserver, Handeingriff) – das ist kein Fehler dieses Updates."""
    if _git("rev-parse", "-q", "--verify", "FETCH_HEAD^{commit}", still=True).returncode != 0:
        return   # nichts geholt – der Pull meldet den Grund
    try:
        signatur_pruefen(PROJECT_ROOT, "FETCH_HEAD")
    except Fehler:
        return   # der Pull lehnt ihn mit der passenden Meldung ab
    neu = fassung_bauen("FETCH_HEAD", bau)
    stand.update(vorher=vorher, neu=neu, alt=set(baum_abweichend(vorher, PROJECT_ROOT)))


def _einspielung_pruefen(bau: Path, stand: dict) -> str:
    """Nach dem Pull, VOR dem Neustart: liegt im Programmordner genau die geprüfte Fassung?
    Leer = ja. Sonst gilt wieder die vorige, der Dienst laeuft unveraendert weiter."""
    if not stand:
        return ""
    kopf = _git("rev-parse", "HEAD").stdout.strip()
    try:
        if kopf not in (stand["neu"], stand["vorher"]):
            fassung_bauen(kopf, bau)   # zwischen Aufbau und Pull kam ein weiterer Commit dazu
        neu = [p for p in baum_abweichend(kopf, PROJECT_ROOT) if p not in stand["alt"]]
    except (Fehler, OSError) as e:
        neu, grund = [], str(e)
    else:
        grund = f"{len(neu)} Datei(en) weichen vom Commit {kopf[:8]} ab: " + ", ".join(neu[:5])
        if not neu:
            print(f"[Update] Fassung {kopf[:8]} daneben aufgebaut und nach dem Einspielen verglichen: gleich", flush=True)
            return ""
    for rel in neu:
        _weg(PROJECT_ROOT / rel)
    if neu:
        _git("checkout", "HEAD", "--", *neu, still=True)
    r = _git("reset", "-q", "--keep", stand["vorher"], still=True)
    eigner_setzen(nur_code=True)
    from backend import update_manager as um
    print(f"[Update] Einspielen verworfen: {grund}", flush=True)
    return um.FASSUNG_HINWEIS + "\n\n" + grund + (
        "" if r.returncode == 0 else "\n\n⚠ Zurück zur vorigen Fassung nur von Hand: jarvis-rueckweg zurueck")


def update_anwenden(sprache: str = "", wer: str = "") -> dict:
    """Update einspielen. Antwort wie ``update_manager.apply_update``."""
    try:
        _bereit()
        with sperre():
            # Vor dem Pull: vorigen Stand und data/ sichern (Rueckweg) – scheitert das, wird nicht eingespielt
            from backend.broker import rueckweg
            with baustelle() as bau:
                stand: dict = {}

                def vor_pull(vorher: str) -> dict:
                    r = rueckweg.sichern(vorher, wer=wer)
                    if r.get("ok"):
                        try:
                            _neben_aufbauen(vorher, bau, stand)
                        except Exception as e:  # noqa: BLE001 – der Grund gehoert in die Oberflaeche
                            return {"ok": False, "fassung": "abweichend", "error": str(e)}
                    return r

                erg = _update_modul(sprache).apply_update(vor_pull=vor_pull)
                if erg.get("ok"):
                    eigner_setzen(nur_code=True)
                    if fehler := _einspielung_pruefen(bau, stand):
                        erg = {"ok": False, "fassung": "abweichend", "output": erg.get("output", ""), "error": fehler}
                    bytecode_erneuern()
            return erg
    except Fehler as e:
        return {"ok": False, "error": str(e), "output": ""}


# ── Vom Broker gerufen ───────────────────────────────────────────────────────

def status() -> dict:
    k = konf()
    erg = {"ok": True, "an": k["CODE_SCHUTZ"] == "an", "wirksam": False, "abweichung": "", "lauf": lauf_lesen(),
           "entwicklung": k["QUELLE"] == "lokal"}
    laeuft = (erg["lauf"] or {}).get("laeuft")
    if erg["an"] and not laeuft:
        erg["abweichung"] = abweichung()
        erg["wirksam"] = not erg["abweichung"]
    return erg


def starten(art: str, skill: str = "", wer: str = "") -> dict:
    """Vorgang in eigener Einheit starten: er ueberlebt einen Neustart des Brokers, und
    ``systemctl stop jarvis`` darin trifft nicht den Broker, der auf die Antwort wartet."""
    if art not in ("an", "aus", "kern", "skill", "node"):
        return {"ok": False, "meldung": "Unbekannter Auftrag"}
    if art in ("skill", "node") and not _SKILL.match(skill):
        return {"ok": False, "meldung": "Unbekannter Skill"}
    kennung = secrets.token_hex(8)
    r = _befehl(["systemd-run", "--quiet", "--collect", f"--unit={EINHEIT}", "--description=Jarvis: Programmcode und Pakete",
                 "-p", f"WorkingDirectory={CODE_ROOT}", "-p", "UMask=0022", "-p", "TimeoutStopSec=600",
                 f"--setenv=JARVIS_PROJECT_ROOT={PROJECT_ROOT}", "--",
                 sys.executable, "-m", "backend.broker.code_schutz", "--auftrag", art, kennung, skill or "-", wer[:64] or "-"],
                still=True)
    if r.returncode != 0:
        return {"ok": False, "meldung": "Es läuft bereits ein Vorgang am Programmcode" if "already" in r.stderr
                or "existiert" in r.stderr else "Start fehlgeschlagen: " + r.stderr.strip()[-200:]}
    return {"ok": True, "kennung": kennung, "meldung": "gestartet"}


def main(argv: list[str]) -> int:
    if argv[:1] == ["--halten"]:
        return halten()
    if argv[:1] != ["--auftrag"] or len(argv) != 5:
        print("code_schutz --halten | --auftrag <an|aus|kern|skill|node|vorrat> <kennung> <skill|-> <wer|->", file=sys.stderr)
        return 2
    _, art, kennung, skill, wer = argv
    lauf = Lauf(kennung, art, "" if wer == "-" else wer)
    try:
        with sperre():
            if art == "an":
                einschalten(lauf)
            elif art == "aus":
                ausschalten(lauf)
            else:
                paketlauf(lauf, art, "" if skill == "-" else skill)
    except Exception as e:  # noqa: BLE001 – der Grund gehoert in die Oberflaeche
        lauf.ende(False, str(e) if isinstance(e, Fehler) else f"{type(e).__name__}: {e}")
        print(f"[Code-Schutz] FEHLER: {lauf.d['fehler']}", flush=True)
        return 1
    lauf.ende(True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
