#!/usr/bin/env python3
"""Let's-Encrypt-Zertifikat als root in ``<projekt>/certs`` ablegen – ohne Symlinks zu folgen.

Code-Review 2026-10-18: Op ``certbot_obtain`` und ihr Renewal-Hook schrieben
als root mit ``cp -L``/``chmod``/``chown`` (bzw. ``copy2``/``os.chown``) in
``certs/`` – ein Verzeichnis, das dem DIENSTBENUTZER gehoert. Legt der dort
einen Symlink ``server.key -> /etc/shadow`` an, ueberschrieb root bei jeder
Erneuerung das Ziel und gab es dem Dienstbenutzer. Dieselbe Klasse wie der
K1-/Symlink-Befund vom 2026-10-07.

Jetzt ueber Verzeichnis-Deskriptoren:
  1. ``certs`` wird relativ zu seinem Elternverzeichnis mit ``O_NOFOLLOW``
     geoeffnet (ein Symlink an seiner Stelle scheitert),
  2. jede Datei entsteht NEU (``O_EXCL|O_NOFOLLOW``) unter einem Zufallsnamen,
     bekommt ``fchmod``/``fchown`` am Deskriptor,
  3. ``os.replace`` mit ``dir_fd`` ersetzt den VERZEICHNISEINTRAG – ein
     vorhandener Symlink wird ersetzt, sein Ziel nie beschrieben.

Eigenstaendig (nur Standardbibliothek): der Renewal-Hook ruft die Datei mit
dem System-Python aus der root-eigenen Broker-Kopie auf.

VERWAHRUNG DES TLS-SCHLUESSELS DURCH ROOT (Haertungsliste, Checkliste 110,
2026-12-10): ohne Reverse Proxy beantwortet der Dienst TLS selbst und muss den
Schluessel im Speicher haben (F3). Er soll ihn aber nicht als eigene Datei in
``certs/`` halten. Deshalb:

  * root verwahrt den Schluessel NEBEN dem Hauptschluessel (``ablage()``:
    ``/etc/jarvis/tls.key``, auf ECHT ueber den Verweis auf der Datendisk),
    0600 root; systemd reicht ihn dem Dienst per ``LoadCredential`` (Drop-in
    aus ``haertung_installieren.sh``) – wie den Hauptschluessel seit BSI M5.
  * Ein NEUER Schluessel entsteht weiter in ``certs/`` (selbstsigniert beim
    ersten Start, Upload ueber die Oberflaeche). Beim naechsten Broker-Start
    uebernimmt root ihn – NUR wenn er zum Zertifikat in ``certs/`` passt
    (``verwahren``) – und entfernt ihn dort erst, nachdem der Drop-in steht
    (``aufraeumen``). Zwischen beiden Schritten laeuft ein startender Dienst
    noch mit der Datei aus ``certs/``.
  * ``waehlen`` entscheidet beim Dienststart, welche Datei uvicorn bekommt:
    die verwahrte – ausser in ``certs/`` liegt ein Schluessel, der zum
    Zertifikat passt, und der verwahrte nicht (neues Zertifikat vor der
    naechsten Uebernahme).
  * Let's Encrypt schreibt bei bestehender Verwahrung direkt dorthin.

    zert_kopie.py <domain> <certs-verzeichnis> <dienstbenutzer>
    zert_kopie.py --ablage
    zert_kopie.py --verwahren <certs-verzeichnis>
    zert_kopie.py --aufraeumen <certs-verzeichnis>
    zert_kopie.py --waehlen <certs-verzeichnis> <credential-datei>
"""
from __future__ import annotations

import os
import pwd
import re
import secrets
import stat
import subprocess
import sys

LE_LIVE = "/etc/letsencrypt/live"
DATEIEN = (("fullchain.pem", "server.crt", 0o644), ("privkey.pem", "server.key", 0o600))
SCHLUESSEL = "server.key"
ZERTIFIKAT = "server.crt"
# Name der verwahrten Datei und des Credentials (Drop-in 45-tls.conf)
ABLAGE_NAME = "tls.key"
CREDENTIAL = "tls-schluessel"
GEHEIMNIS_VORGABE = "/etc/jarvis/geheimnis.key"
MAX_GROESSE = 64 * 1024


def _lesen(pfad: str) -> bytes:
    with open(pfad, "rb") as f:
        return f.read()


def _verzeichnis_oeffnen(pfad: str) -> int:
    """``pfad`` oeffnen, letzte Komponente OHNE Symlink-Folgen."""
    eltern, name = os.path.split(os.path.abspath(pfad))
    efd = os.open(eltern, os.O_RDONLY | os.O_DIRECTORY)
    try:
        return os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=efd)
    finally:
        os.close(efd)


def ablage() -> str:
    """Pfad der verwahrten Datei: im Ordner des (aufgeloesten) Hauptschluessels.

    Auf ECHT ist ``/etc/jarvis/geheimnis.key`` ein Verweis auf die Datendisk –
    der TLS-Schluessel landet damit dort, wo auch die uebrigen Schluessel liegen
    (Haertung D4). ``JARVIS_TLS_SCHLUESSEL`` ersetzt den Pfad (Testlauf)."""
    eigen = os.environ.get("JARVIS_TLS_SCHLUESSEL", "")
    if eigen:
        return eigen
    haupt = os.environ.get("JARVIS_GEHEIMNIS_DATEI") or GEHEIMNIS_VORGABE
    return os.path.join(os.path.dirname(os.path.realpath(haupt)), ABLAGE_NAME)


def verwahrt(pfad: str | None = None) -> bool:
    """Liegt ein verwahrter Schluessel vor (nicht leer)?"""
    try:
        return os.path.getsize(pfad or ablage()) > 0
    except OSError:
        return False


def _oeffentlich(pem: bytes, art: str) -> bytes | None:
    """Oeffentlicher Schluessel (PEM) aus Schluessel bzw. Zertifikat – ueber
    stdin, nie ueber eine Datei. ``-passin pass:`` laesst einen verschluesselten
    Schluessel scheitern, statt nach einem Kennwort zu fragen."""
    if not pem:
        return None
    befehl = (["openssl", "pkey", "-pubout", "-passin", "pass:"] if art == "schluessel"
              else ["openssl", "x509", "-pubkey", "-noout"])
    try:
        r = subprocess.run(befehl, input=pem, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    aus = r.stdout.strip()
    return aus if r.returncode == 0 and aus.startswith(b"-----BEGIN PUBLIC KEY-----") else None


def passt(schluessel: bytes, zertifikat: bytes) -> bool:
    """Gehoert ``schluessel`` zum Zertifikat? Beide muessen lesbar sein."""
    a = _oeffentlich(schluessel, "schluessel")
    b = _oeffentlich(zertifikat, "zertifikat")
    return bool(a) and a == b


def _datei_lesen(dfd: int, name: str) -> bytes | None:
    """Regulaere Datei ``name`` in ``dfd`` lesen, OHNE einem Verweis zu folgen.
    None, wenn sie fehlt; wirft ValueError bei Verweis/Nicht-Datei/zu gross."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd)
    except FileNotFoundError:
        return None
    except OSError as e:
        raise ValueError(f"{name} laesst sich nicht sicher oeffnen ({e.strerror})") from e
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"{name} ist keine regulaere Datei")
        if st.st_size > MAX_GROESSE:
            raise ValueError(f"{name} ist zu gross")
        teile = []
        while True:
            b = os.read(fd, 65536)
            if not b:
                break
            teile.append(b)
        return b"".join(teile)
    finally:
        os.close(fd)


def _vermerkt(pfad: str):
    """Kontext des AIDE-Registers (backend/eigene_dateien.py) – wirkungslos,
    wenn das Modul fehlt. ``-I`` nimmt den Skriptordner nicht in sys.path."""
    try:
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        import eigene_dateien  # type: ignore
        return eigene_dateien.schreibt(pfad)
    except Exception:  # noqa: BLE001 – das Register darf nie die Ablage stoppen
        import contextlib
        return contextlib.nullcontext()
    finally:
        try:
            sys.path.pop(0)
        except IndexError:
            pass


def _ablegen(pfad: str, daten: bytes) -> None:
    """``daten`` als ``pfad`` ablegen: 0600, Eigentuemer der aufrufende Prozess.

    Den Ordner legt die Funktion NIE an – fehlt er (Datendisk nicht
    eingehaengt), ist das ein Fehler statt einer Datei auf der Systemdisk (wie
    ``freigabe._schreibe_privat_roh``). Als root muss der Ordner root gehoeren."""
    ordner, name = os.path.split(os.path.abspath(pfad))
    dfd = os.open(ordner, os.O_RDONLY | os.O_DIRECTORY)
    try:
        if os.geteuid() == 0 and os.fstat(dfd).st_uid != 0:
            raise ValueError(f"{ordner} gehoert nicht root")
        tmp = f".{name}.{secrets.token_hex(6)}.neu"
        with _vermerkt(pfad):
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dfd)
            try:
                os.write(fd, daten)
                os.fchmod(fd, 0o600)
                os.fsync(fd)
            finally:
                os.close(fd)
            try:
                os.replace(tmp, name, src_dir_fd=dfd, dst_dir_fd=dfd)
            except BaseException:
                try:
                    os.unlink(tmp, dir_fd=dfd)
                except OSError:
                    pass
                raise
            os.fsync(dfd)
    finally:
        os.close(dfd)


def _entfernen(dfd: int, certs_dir: str) -> None:
    """``certs/server.key`` loeschen – vermerkt im AIDE-Register: AIDE erfasst
    ``/opt/jarvis/certs`` voll (auf ECHT ist nur die Quelle auf der Datendisk
    ausgenommen), ein unvermerktes "entfernt" stuende in der Nachtmail."""
    with _vermerkt(os.path.join(os.path.abspath(certs_dir), SCHLUESSEL)):
        os.unlink(SCHLUESSEL, dir_fd=dfd)


def _ablage_lesen(pfad: str) -> bytes | None:
    try:
        with open(pfad, "rb") as f:
            return f.read(MAX_GROESSE + 1)
    except OSError:
        return None


def verwahren(certs_dir: str, ziel: str | None = None) -> str:
    """Schritt 1 beim Broker-Start: passenden Schluessel aus ``certs/`` an die
    Ablage kopieren. ``certs/server.key`` bleibt liegen (``aufraeumen``).

    Rueckgabe (eine Zeile fuer das Journal): ``uebernommen``, ``gleich``
    (schon verwahrt), ``verwahrt`` (nichts in certs/, Ablage vorhanden),
    ``keiner`` oder ``passt nicht``."""
    ziel = ziel or ablage()
    dfd = _verzeichnis_oeffnen(certs_dir)
    try:
        schluessel = _datei_lesen(dfd, SCHLUESSEL)
        if schluessel is None:
            return "verwahrt" if verwahrt(ziel) else "keiner"
        zert = _datei_lesen(dfd, ZERTIFIKAT)
    finally:
        os.close(dfd)
    if not zert or not passt(schluessel, zert):
        return "passt nicht"
    if _ablage_lesen(ziel) == schluessel:
        return "gleich"
    _ablegen(ziel, schluessel)
    if _ablage_lesen(ziel) != schluessel:
        raise OSError(f"{ziel} enthaelt nach dem Ablegen nicht den Schluessel")
    return "uebernommen"


def aufraeumen(certs_dir: str, ziel: str | None = None) -> str:
    """Schritt 3 (nach dem Drop-in): ``certs/server.key`` entfernen – NUR wenn er
    byte-gleich verwahrt ist. Rueckgabe ``entfernt``, ``keiner`` oder ``bleibt``."""
    ziel = ziel or ablage()
    dfd = _verzeichnis_oeffnen(certs_dir)
    try:
        schluessel = _datei_lesen(dfd, SCHLUESSEL)
        if schluessel is None:
            return "keiner"
        if not schluessel or _ablage_lesen(ziel) != schluessel:
            return "bleibt"
        _entfernen(dfd, certs_dir)
        os.fsync(dfd)
        return "entfernt"
    finally:
        os.close(dfd)


def waehlen(certs_dir: str, credential: str) -> tuple[str, str]:
    """Welche Schluesseldatei uvicorn bekommt: ``(pfad, hinweis)``.

    Vorgabe ist das Credential. Nur wenn ``certs/server.key`` zum Zertifikat
    passt und das Credential NICHT (neues Zertifikat vor der Uebernahme), gilt
    die Datei in certs/ – sonst startete der Dienst mit einem Schluessel, der zu
    seinem Zertifikat nicht passt."""
    eigen = os.path.join(certs_dir, SCHLUESSEL)
    cred = _ablage_lesen(credential) if credential else None
    if not cred:
        return eigen, ""
    try:
        dfd = _verzeichnis_oeffnen(certs_dir)
        try:
            schluessel = _datei_lesen(dfd, SCHLUESSEL)
            zert = _datei_lesen(dfd, ZERTIFIKAT) if schluessel else None
        finally:
            os.close(dfd)
    except (OSError, ValueError):
        return credential, ""
    if schluessel and zert and not passt(cred, zert) and passt(schluessel, zert):
        return eigen, ("Schluessel in certs/ passt zum Zertifikat, der verwahrte nicht – "
                       "bis zur Uebernahme beim naechsten Broker-Start gilt certs/")
    return credential, ""


def kopieren(domain: str, ziel_dir: str, uid: int, gid: int,
             quelle_dir: str | None = None) -> list[str]:
    """Kopiert fullchain/privkey nach ``ziel_dir`` (server.crt/server.key). Wirft bei Fehlern.

    Ist der Schluessel von root verwahrt, geht er an die Ablage statt nach
    ``certs/`` (ein dort liegender alter Schluessel wird entfernt)."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.\-]{0,252}", domain or ""):
        raise ValueError("ungueltige Domain")
    quelle_dir = quelle_dir or os.path.join(LE_LIVE, domain)
    inhalte = {ziel: (_lesen(os.path.join(quelle_dir, quelle)), modus)
               for quelle, ziel, modus in DATEIEN}
    geschrieben = []
    if verwahrt():
        _ablegen(ablage(), inhalte.pop(SCHLUESSEL)[0])
        geschrieben.append(ablage())
    dfd = _verzeichnis_oeffnen(ziel_dir)
    try:
        if SCHLUESSEL not in inhalte:
            try:
                _entfernen(dfd, ziel_dir)
            except FileNotFoundError:
                pass
        for ziel, (daten, modus) in inhalte.items():
            tmp = f".{ziel}.{secrets.token_hex(6)}.neu"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dfd)
            try:
                os.write(fd, daten)
                os.fsync(fd)
                os.fchown(fd, uid, gid)
                os.fchmod(fd, modus)   # nach fchown: ein chown loescht setuid-Bits
            finally:
                os.close(fd)
            try:
                os.replace(tmp, ziel, src_dir_fd=dfd, dst_dir_fd=dfd)
            except BaseException:
                try:
                    os.unlink(tmp, dir_fd=dfd)
                except OSError:
                    pass
                raise
            geschrieben.append(ziel)
    finally:
        os.close(dfd)
    return geschrieben


def main(argv: list[str]) -> int:
    art = argv[1] if len(argv) > 1 else ""
    if art == "--ablage" and len(argv) == 2:
        print(ablage())
        return 0
    if art in ("--verwahren", "--aufraeumen") and len(argv) == 3:
        try:
            erg = (verwahren if art == "--verwahren" else aufraeumen)(argv[2])
        except (OSError, ValueError) as e:
            print(f"TLS-Schluessel: {e}", file=sys.stderr)
            return 1
        print(erg)
        return 0
    if art == "--waehlen" and len(argv) == 4:
        pfad, hinweis = waehlen(argv[2], argv[3])
        if hinweis:
            print(hinweis, file=sys.stderr)
        print(pfad)
        return 0
    if len(argv) != 4 or art.startswith("--"):
        print("\n".join(z.strip() for z in __doc__.splitlines() if z.strip().startswith("zert_kopie.py")),
              file=sys.stderr)
        return 2
    domain, ziel_dir, benutzer = argv[1:]
    if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", benutzer):
        print("ungueltiger Dienstbenutzer", file=sys.stderr)
        return 2
    pw = pwd.getpwnam(benutzer)
    if pw.pw_uid == 0:
        print("Dienstbenutzer darf nicht root sein", file=sys.stderr)
        return 2
    try:
        dateien = kopieren(domain, ziel_dir, pw.pw_uid, pw.pw_gid)
    except (OSError, ValueError) as e:
        print(f"Zertifikat nicht abgelegt: {e}", file=sys.stderr)
        return 1
    print("abgelegt: " + ", ".join(dateien))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
