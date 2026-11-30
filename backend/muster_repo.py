"""Mustererkennung: Commit-Historie eines OEFFENTLICHEN Repositories selbst holen.

Ersetzt den Handweg ``git log > datei`` fuer Repositories auf Servern, die ein
Administrator freigegeben hat (Einstellung ``muster_repo_hosts``, leer = aus).

Geholt wird NUR die Historie, keine Dateiinhalte:
``git clone --bare --filter=blob:none --single-branch --no-tags`` und danach
``git log --name-status --no-renames``. ``--name-status`` vergleicht nur Baeume;
``--stat`` und die Umbenennungserkennung braeuchten die Inhalte und loesten in
einem Teil-Klon je Commit ein Nachladen aus (zusaetzlich gesperrt ueber
``GIT_NO_LAZY_FETCH``). Das Ergebnis geht durch dieselbe Zerlegung wie ein
abgelegtes git log (``muster_einlesen.gitlog_zerlegen``).

⚠ SCHRANKEN (jede einzeln, keine ersetzt die andere):
* nur ``https://``, ohne Anmeldedaten in der Adresse, ohne Abfrage/Anker;
* Host steht EXAKT in der Freigabeliste (kein Suffix-Vergleich – sonst gaelte
  ``github.com.beispiel.de``);
* jede aufgeloeste Adresse ist weder Loopback, Link-Local, unspezifiziert noch
  Multicast (Metadaten-Dienste, der Server selbst);
* git nur mit Protokoll https, ohne Weiterleitungen (sonst fuehrte eine
  Umleitung auf einen fremden Host), ohne System-/Benutzerkonfiguration, ohne
  Kennwortabfrage (privates Repository = Fehler statt haengender Prozess),
  ohne Submodule;
* Zeit- und Groessendeckel; der Prozessbaum stirbt als Gruppe.

Die Internet-Freigabe des Benutzers prueft der Aufrufer (``main.py``) –
``braucht_internet`` sagt ihm, ob ein Ziel oeffentlich ist.
"""
from __future__ import annotations

import ipaddress
import os
import secrets
import shutil
import signal
import socket
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

ZEIT_KLON = 300          # Sekunden fuer den Klon
ZEIT_LOG = 120           # Sekunden fuer git log
MAX_KLON_BYTES = 2 * 1024 ** 3
MAX_LOG_BYTES = 200 * 1024 * 1024
MAX_COMMITS = 20000      # = muster_ablage.MAX_DOKUMENTE_JE_QUELLE
MAX_ADRESSE = 500


class RepoFehler(Exception):
    """Abruf abgewiesen oder gescheitert – der Text geht an den Benutzer."""


def hosts_lesen(roh) -> list[str]:
    """Freigabeliste normieren: ein Host je Eintrag (Komma, Leerraum oder
    Zeilenumbruch), klein geschrieben, ohne Schema/Pfad – doppelte entfallen."""
    aus = []
    for teil in str(roh or "").replace(",", " ").split():
        h = teil.strip().lower()
        if "://" in h:
            h = h.split("://", 1)[1]
        h = h.split("/", 1)[0].strip(".")
        if h and h not in aus and all(c.isalnum() or c in ".-:[]" for c in h):
            aus.append(h)
    return aus


def adresse_pruefen(adresse, hosts: list[str]) -> tuple[str, str]:
    """Adresse gegen die Regeln pruefen -> ``(adresse, host)`` oder RepoFehler."""
    a = str(adresse or "").strip()
    if not a:
        raise RepoFehler("Bitte die Adresse des Repositories angeben.")
    if len(a) > MAX_ADRESSE or any(ord(c) < 33 for c in a):
        raise RepoFehler("Die Adresse ist ungültig.")
    if not hosts:
        raise RepoFehler("Der Abruf von Repositories ist nicht eingerichtet – "
                         "ein Administrator gibt die Server unter Einstellungen → Mustererkennung frei.")
    try:
        teile = urlsplit(a)
        port = teile.port
    except ValueError:
        raise RepoFehler("Die Adresse ist ungültig.") from None
    if teile.scheme.lower() != "https":
        raise RepoFehler("Nur Adressen mit https:// werden abgerufen.")
    if teile.username or teile.password or "@" in teile.netloc:
        raise RepoFehler("Die Adresse darf keine Anmeldedaten enthalten – abgerufen werden nur öffentliche Repositories.")
    if teile.query or teile.fragment:
        raise RepoFehler("Die Adresse darf keine Parameter (? oder #) enthalten.")
    host = (teile.hostname or "").lower().strip(".")
    if not host:
        raise RepoFehler("Die Adresse ist ungültig.")
    mit_port = f"{host}:{port}" if port else host
    # Ein Eintrag OHNE Port gibt nur 443 frei; jeder andere Port muss als
    # ``host:port`` ausdruecklich freigegeben sein. Sonst taste ein Benutzer mit
    # Freigabe ueber die Fehlermeldungen die Ports eines freigegebenen Servers
    # ab (Befund Mythos 5.2, N7).
    if mit_port not in hosts and not (host in hosts and port in (None, 443)):
        if host in hosts:
            raise RepoFehler(f"Der Port {port} auf „{host}“ ist nicht freigegeben – ohne Angabe "
                             f"gilt nur 443. Andere Ports trägt ein Administrator als „{host}:{port}“ ein.")
        raise RepoFehler(f"Der Server „{host}“ ist nicht freigegeben. Freigegeben: {', '.join(hosts)}.")
    pfad = teile.path.strip("/")
    if not pfad or ".." in pfad.split("/"):
        raise RepoFehler("Die Adresse nennt kein Repository (z. B. https://github.com/firma/projekt).")
    return f"https://{mit_port}/{pfad}", host


def _adressen(host: str) -> list[ipaddress._BaseAddress]:
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError, OSError):
        raise RepoFehler(f"Der Server „{host}“ ist nicht erreichbar (Name nicht auflösbar).") from None
    aus = []
    for info in infos:
        try:
            aus.append(ipaddress.ip_address(info[4][0].split("%", 1)[0]))
        except ValueError:
            continue
    if not aus:
        raise RepoFehler(f"Der Server „{host}“ ist nicht erreichbar (Name nicht auflösbar).")
    return aus


def ziel_pruefen(host: str) -> bool:
    """Aufgeloeste Adressen pruefen; Rueckgabe: braucht das Ziel Internet?

    Gesperrt sind Ziele, die auf den Server selbst oder Metadaten-Dienste
    zeigen koennen – auch wenn der Host freigegeben ist (Tippfehler,
    umgebogenes DNS).
    """
    adr = _adressen(host)
    for ip in adr:
        if ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast or ip.is_reserved:
            raise RepoFehler(f"Der Server „{host}“ zeigt auf eine gesperrte Adresse.")
    return any(ip.is_global for ip in adr)


def _umgebung(home: str) -> dict:
    """Minimale Umgebung fuer git: keine fremde Konfiguration, keine Abfragen."""
    return {
        "PATH": "/usr/bin:/bin",
        "HOME": home,
        "LANG": "C", "LC_ALL": "C",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ASKPASS": "/bin/false",
        "SSH_ASKPASS": "/bin/false",
        "GIT_NO_LAZY_FETCH": "1",
        "GIT_PROTOCOL_FROM_USER": "0",
    }


# Schalter VOR dem Unterbefehl – gelten fuer Klon und Log.
GIT_SCHALTER = [
    "-c", "protocol.allow=never",
    "-c", "protocol.https.allow=always",
    "-c", "http.followRedirects=false",
    "-c", "credential.helper=",
    "-c", "core.askPass=/bin/false",
    "-c", "submodule.recurse=false",
    "-c", "core.hooksPath=/dev/null",
    "-c", "http.lowSpeedLimit=1000",
    "-c", "http.lowSpeedTime=60",
]


def klon_befehl(adresse: str, ziel: str) -> list[str]:
    return ["git", *GIT_SCHALTER, "clone", "--bare", "--quiet", "--filter=blob:none",
            "--single-branch", "--no-tags", "--", adresse, ziel]


def log_befehl(ziel: str) -> list[str]:
    return ["git", *GIT_SCHALTER, "--git-dir", ziel, "log", "--name-status", "--no-renames",
            "--no-color", "--date=iso", f"--max-count={MAX_COMMITS}", "HEAD"]


def _groesse(pfad: Path) -> int:
    n = 0
    for p in pfad.rglob("*"):
        try:
            if p.is_file() and not p.is_symlink():
                n += p.stat().st_size
        except OSError:
            continue
    return n


def _ausfuehren(befehl: list[str], env: dict, zeit: int, max_aus: int,
                wache: Path | None = None) -> tuple[int, bytes, str]:
    """Prozess als eigene Gruppe starten; Deckel auf Zeit, Ausgabe und (optional)
    die Groesse eines Ordners. Rueckgabe ``(code, stdout, grund_abbruch)``."""
    p = subprocess.Popen(befehl, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, env=env, start_new_session=True)
    grund = {"text": ""}

    def toeten(text):
        if not grund["text"]:
            grund["text"] = text
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass

    ende = time.monotonic() + zeit
    fertig = threading.Event()

    def waechter():
        while not fertig.wait(1.0):
            if time.monotonic() > ende:
                toeten("zeit")
                return
            if wache is not None and wache.exists() and _groesse(wache) > MAX_KLON_BYTES:
                toeten("groesse")
                return

    t = threading.Thread(target=waechter, daemon=True)
    t.start()
    aus = bytearray()
    try:
        while True:
            stueck = p.stdout.read(65536)
            if not stueck:
                break
            aus.extend(stueck)
            if len(aus) > max_aus:
                toeten("ausgabe")
                break
        p.wait()
        fehler = p.stderr.read(4000) if p.stderr else b""
    finally:
        fertig.set()
        for s in (p.stdout, p.stderr):
            try:
                s and s.close()
            except OSError:
                pass
    if grund["text"]:
        return -1, bytes(aus), grund["text"]
    return p.returncode, bytes(aus), fehler.decode("utf-8", "replace")


def _klon_grund(code: int, grund: str, adresse: str) -> str:
    if grund == "zeit":
        return f"Abruf nach {ZEIT_KLON} Sekunden abgebrochen – das Repository ist zu groß oder der Server zu langsam."
    if grund == "groesse":
        return "Abruf abgebrochen – die Historie ist größer als 2 GB."
    g = grund.lower()
    if "could not read username" in g or "authentication" in g or "terminal prompts disabled" in g \
            or "not found" in g or " 404" in g or "403" in g:
        return "Repository nicht gefunden oder nicht öffentlich – abgerufen werden nur öffentliche Repositories."
    if "redirect" in g or " 301" in g or " 302" in g:
        return "Der Server leitet die Adresse um – bitte die endgültige Adresse des Repositories angeben."
    if "could not resolve host" in g or "failed to connect" in g or "timed out" in g:
        return "Der Server ist nicht erreichbar."
    if "ssl" in g or "certificate" in g:
        return "Keine gesicherte Verbindung zum Server möglich (Zertifikat)."
    return f"Abruf fehlgeschlagen (git {code})."


def historie_holen(adresse: str, arbeitsordner: Path) -> str:
    """Klont die Historie in ``arbeitsordner`` (wird immer entfernt) und
    liefert die Ausgabe von ``git log`` als Text."""
    arbeitsordner = Path(arbeitsordner)
    arbeitsordner.mkdir(mode=0o700, parents=True, exist_ok=False)
    try:
        home = arbeitsordner / "home"
        home.mkdir(mode=0o700)
        ziel = arbeitsordner / "repo.git"
        env = _umgebung(str(home))
        code, _, grund = _ausfuehren(klon_befehl(adresse, str(ziel)), env, ZEIT_KLON, 1024 * 1024, wache=ziel)
        if code != 0:
            raise RepoFehler(_klon_grund(code, grund, adresse))
        code, aus, grund = _ausfuehren(log_befehl(str(ziel)), env, ZEIT_LOG, MAX_LOG_BYTES)
        if code != 0:
            if grund == "ausgabe":
                raise RepoFehler("Die Historie ist zu umfangreich (mehr als 200 MB Text).")
            if "does not have any commits" in grund or "unknown revision" in grund:
                raise RepoFehler("Das Repository enthält noch keine Commits.")
            raise RepoFehler(f"Historie nicht lesbar (git {code}).")
        return aus.decode("utf-8", "replace")
    finally:
        shutil.rmtree(arbeitsordner, ignore_errors=True)


def name_aus_adresse(adresse: str) -> str:
    """Anzeigename ``host/firma/projekt`` (ohne .git)."""
    t = urlsplit(adresse)
    pfad = t.path.strip("/")
    if pfad.endswith(".git"):
        pfad = pfad[:-4]
    return f"{t.hostname}/{pfad}"[:200]


def arbeitsordner_neu(basis: Path) -> Path:
    """Eindeutiger, noch NICHT angelegter Ordnername unter ``basis`` –
    ``historie_holen`` legt ihn selbst an (0700) und entfernt ihn wieder."""
    return Path(basis) / f".repo-{secrets.token_hex(6)}"
