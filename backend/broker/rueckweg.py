"""Update mit Rueckweg (Haertungsliste, Abschnitt Betrieb) – laeuft als root im Broker.

WARUM: ein Update wurde an Ort und Stelle eingespielt (``git pull``), ohne dass vorher
etwas gesichert wurde. Der Weg zurueck haette geheissen: von Hand auf den vorigen Commit
zuruecksetzen – beschrieben war er nirgends, und Daten, die der neue Stand beim ersten
Start umschreibt, waeren dabei nicht zurueckgekommen. Die naechtliche Sicherung der
ganzen Maschine (D9) ersetzt das nicht: sie ist bis zu einem Tag alt und nimmt alles
zurueck, nicht nur das Update.

WAS GESCHIEHT
  1. Vor dem Pull (``sichern``): ein Sicherungsstand in der root-eigenen ABLAGE –
     ``data/`` (Abgleich, unveraenderte Dateien als harte Verweise auf den vorigen
     Stand, kostet also nur die Aenderungen), die alte Fassung des Programms als
     Ordner ``code/`` (``git archive`` des laufenden Commits) und ``stand.json``.
     Gelingt die Sicherung nicht, wird NICHT eingespielt.
  2. Beim Neustart nach dem Update (``neustart``): Dienst stoppen, ``data/`` ein
     zweites Mal abgleichen – jetzt bei gestopptem Dienst, also mit Datenbanken samt
     Nebendateien in einem ruhenden Zustand –, Dienst mit dem neuen Stand starten.
     Erst der neue Stand kann Daten umschreiben; der Abgleich liegt davor.
  2b. Fordert der DIENST die Sicherung an (Op ``broker.rueckweg_sichern``, Update ohne
     Code-Schutz), ist der Stand VORLAEUFIG (Befund Q14): er zaehlt nicht gegen
     ``RUECKWEG_ANZAHL`` und verdraengt nichts – sonst raeumten drei Aufrufe des Dienstes
     jeden echten Stand vor einem Update ab. Bestaetigt wird er im Neustart nach dem
     Update (``bestaetigen``), wenn der Code wirklich auf einen Nachfahren des gesicherten
     Stands gewechselt ist; erst dann faellt der aelteste Stand. Von den vorlaeufigen
     bleibt nur der juengste.
  2c. Mindesthaltedauer (``RUECKWEG_HALTEN`` Tage, Vorgabe 7): ein fester Stand, der
     juenger ist, faellt nie – auch nicht, wenn es mehr als ``RUECKWEG_ANZAHL`` gibt.
     Ohne Code-Schutz koennte ein uebernommener Dienst eigene Nachfahren-Commits anlegen
     und so Bestaetigungen erzwingen; er muesste damit jetzt Tage warten, statt mit ein
     paar Neustarts den Stand vor einem echten Update zu verdraengen. Die Obergrenze
     setzt der Platz (``_platz_pruefen``: ohne Platz wird nicht eingespielt).
     Mehr als eine Bestaetigung binnen 24 Stunden geht als Mail hinaus (Quelle
     "sicherheit").
  2d. Abgleich mit GitHub (Befund Q14, A2): bestaetigt wird nur, wenn der neue Stand
     genau die Spitze von ``BRANCH`` auf GitHub ist und noch keinen Stand bestaetigt hat.
     root fragt die Spitze selbst ab (``git ls-remote``), mit ``REPO`` aus der root-eigenen
     broker.conf und ohne den Baum des Dienstes anzufassen. Eigene Nachfahren-Commits des
     Dienstes liegen nicht auf GitHub, und mit echten Commits kommt er auf hoechstens eine
     Bestaetigung je Push. Nicht erreichbar = bleibt vorlaeufig. Entwicklungsserver
     (``QUELLE=lokal``) haben keine Bezugsquelle: dort entfaellt der Abgleich.
  3. Zurueck (``zurueck``, Befehl ``jarvis-rueckweg``): Dienst stoppen, Programm auf
     den gesicherten Commit setzen (signiert geprueft), auf Wunsch ``data/`` auf den
     gesicherten Stand – vorher wird der jetzige Stand selbst gesichert –, Broker und
     Dienst neu starten, Antwort des Dienstes abwarten.

GRENZEN, EHRLICH
  * Pakete (venv) gehoeren nicht zum Update ueber die Versions-Pille und werden nicht
    zurueckgesetzt; der Paketlauf hat seinen eigenen Rueckweg (``code_schutz``).
  * Sensible Ablagen (Schalter "sensible Daten", Markierung im Register von
    ``data/documents``) werden nicht mitgesichert. Was ein sensibler Lauf in den
    Minuten vor dem Update an anderer Stelle unter ``data/`` liegen hat, kann im
    Sicherungsstand landen; er ist nur fuer root lesbar und faellt nach
    ``RUECKWEG_ANZAHL`` Updates weg.
  * Ein Rueckweg auf einen Stand, der dieses Modul noch nicht kannte, nimmt auch den
    Befehl ``jarvis-rueckweg`` mit zurueck (der Broker-Start legt ihn dann nicht mehr an).

Nur Standardbibliothek; laeuft aus der root-eigenen Broker-Kopie (Befund K1).
"""

from __future__ import annotations

import io
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tarfile
import time
from pathlib import Path

from backend.broker import CODE_ROOT, PROJECT_ROOT
from backend.broker import code_schutz as cs

# Testwurzel fuer Systempfade (wie JARVIS_AIDE_WURZEL)
W = os.environ.get("JARVIS_RUECKWEG_WURZEL", "")
BEFEHL = Path(W + "/usr/local/sbin/jarvis-rueckweg")
AIDE_AUSNAHME = Path(W + "/etc/aide/aide.conf.d/96_jarvis_rueckweg")
DATENDISK = Path(W + "/srv/jarvis")
STANDARD_ABLAGE = Path(W + "/var/lib/jarvis-rueckweg")
LAUF = Path(os.environ.get("JARVIS_RUECKWEG_LAUF", "/run/jarvis-rueckweg.json"))
# Signierte Broker-Quelle (root-eigen, gefuehrt von deploy/security/broker_installieren.sh).
# Ohne Code-Schutz prueft root die Signatur des neuen Stands NUR dort (K1, ``_signatur_grund``).
QUELLE = Path(W + "/var/lib/jarvis-broker/quelle")
EINHEIT = "jarvis-rueckweg.service"
BROKER = "jarvis-broker.service"
SOCKET = os.environ.get("JARVIS_BROKER_SOCKET", "/run/jarvis-broker.sock")
MARKE = "# jarvis: Update mit Rueckweg (backend/broker/rueckweg.py)"
# Ein offener Stand (noch nicht bei gestopptem Dienst abgeglichen) gilt so lange als
# "dieses Update" – danach startet ein Neustart nur noch neu
OFFEN_S = 2 * 3600
RESERVE = 1024 ** 3

_NAME = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{8}(-vor-rueckweg)?$")
_SHA = re.compile(r"^[0-9a-f]{40}$")
_DOKUMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,250}$")
Fehler = cs.Fehler


def _sag(text: str) -> None:
    """Ausgabe an den Aufrufer (Befehl) bzw. ins Journal (Einheit). Ein abgerissenes
    SSH darf einen laufenden Rueckweg nicht abbrechen."""
    try:
        print(text, flush=True)
    except OSError:
        pass


# ── Ablage ───────────────────────────────────────────────────────────────────

def ablage() -> Path:
    """Gleiches Dateisystem wie ``data/`` – nur dort gehen harte Verweise. Auf ECHT liegt
    ``data/`` auf der Datendisk (Haertung D4), sonst unter /var/lib."""
    if os.environ.get("JARVIS_RUECKWEG_ABLAGE"):
        return Path(os.environ["JARVIS_RUECKWEG_ABLAGE"])
    try:
        if os.path.ismount(DATENDISK) and os.stat(DATENDISK).st_dev == os.stat(PROJECT_ROOT / "data").st_dev:
            return DATENDISK / "rueckweg"
    except OSError:
        pass
    return STANDARD_ABLAGE


def ablage_bereit() -> Path:
    """Ordner root-eigen, 0700, kein Verweis – sonst Abbruch statt Sicherung an fremdem Ort."""
    a = ablage()
    try:
        a.mkdir(mode=0o700, parents=False)
    except FileExistsError:
        pass
    st = os.lstat(a)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o077:
        raise Fehler(f"Die Ablage {a} ist kein root-eigener Ordner mit Rechten 0700")
    return a


def _stand_lesen(ordner: Path) -> dict | None:
    try:
        d = json.loads((ordner / "stand.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or not _SHA.match(str(d.get("vorher", ""))) or d.get("name") != ordner.name:
        return None
    return d


def _stand_schreiben(ordner: Path, d: dict) -> None:
    tmp = ordner / ".stand.json.neu"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, ordner / "stand.json")


def staende(a: Path | None = None) -> list[dict]:
    """Fertige Sicherungsstaende, aelteste zuerst. Halbfertige (``.<name>.neu``) zaehlen nicht."""
    a = a or ablage()
    erg = []
    try:
        namen = sorted(os.listdir(a))
    except OSError:
        return []
    for n in namen:
        if _NAME.match(n) and (a / n).is_dir() and not (a / n).is_symlink():
            d = _stand_lesen(a / n)
            if d:
                erg.append(d)
    return erg


def _fest_seit(d: dict) -> int:
    """Seit wann ein Stand fest ist: angelegt bzw. bestaetigt, das Spaetere."""
    try:
        return max(int(d.get("zeit") or 0), int(d.get("bestaetigt") or 0))
    except (TypeError, ValueError):
        return 0


def halten_s(k: dict | None = None) -> int:
    """Mindesthaltedauer fester Staende in Sekunden (``RUECKWEG_HALTEN`` Tage)."""
    try:
        return int((k or cs.konf())["RUECKWEG_HALTEN"]) * 86400
    except (KeyError, ValueError):
        return 7 * 86400


def aufraeumen(a: Path, anzahl: int, behalten: set[str] = frozenset(), halten: int = 0) -> list[str]:
    """Nur die letzten ``anzahl`` festen Staende bleiben – und was gerade gebraucht wird.
    Vorlaeufige (vom Dienst angefordert, noch kein Update gefolgt) zaehlen nicht mit und
    verdraengen keinen festen; von ihnen bleibt nur der juengste (Befund Q14).
    ``halten`` (Sekunden): ein fester Stand, der juenger ist, bleibt in jedem Fall.
    Reste abgebrochener Laeufe (``.<name>.neu``) fallen immer."""
    weg = []
    for n in os.listdir(a):
        if n.startswith(".") and n.endswith(".neu") and _NAME.match(n[1:-4]):
            cs._weg(a / n)
    alle = staende(a)
    vorlaeufig = [d["name"] for d in alle if d.get("vorlaeufig")]
    fest = [d for d in alle if not d.get("vorlaeufig")]
    grenze = time.time() - halten
    alt = [d["name"] for d in fest[:max(0, len(fest) - anzahl)] if _fest_seit(d) < grenze]
    for n in vorlaeufig[:-1] + alt:
        if n not in behalten:
            cs._weg(a / n)
            weg.append(n)
    return weg


# ── Bausteine ────────────────────────────────────────────────────────────────

def _belegt(pfad: Path) -> int:
    r = cs._befehl(["du", "-sxB1", "--", pfad], still=True, timeout=600)
    try:
        return int(r.stdout.split()[0])
    except (IndexError, ValueError):
        return 0


def _platz_pruefen(a: Path, mit_vorgaenger: bool) -> None:
    """Ohne Vorgaenger kostet die Sicherung ``data/`` ganz, mit ihm nur die Aenderungen
    (geschaetzt ein Zehntel). Darunter wird nicht eingespielt – eine halbe Sicherung
    ist keine."""
    daten = _belegt(PROJECT_ROOT / "data")
    noetig = (daten // 10 if mit_vorgaenger else daten) + RESERVE
    frei = shutil.disk_usage(a).free
    if frei < noetig:
        raise Fehler(f"Zu wenig Platz für die Sicherung vor dem Update: frei {frei // 1024 ** 2} MB, "
                     f"nötig etwa {noetig // 1024 ** 2} MB ({a}). Sicherungsstände der letzten "
                     f"{halten_s() // 86400} Tage bleiben immer erhalten (RUECKWEG_HALTEN).")


def _sensible_ablagen() -> list[str]:
    """Namen sensibler Ablagen aus dem Register von ``data/documents`` – sie sollen nach
    Frist verschwinden und gehoeren in keine Sicherung. Das Register schreibt der Dienst:
    nur Namen ohne Pfadteile werden uebernommen."""
    p = PROJECT_ROOT / "data" / "documents" / ".owners.json"
    try:
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as f:
            roh = f.read(64 * 1024 ** 2)
        reg = json.loads(roh.decode("utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(reg, dict):
        return []
    return sorted(n for n, e in reg.items()
                  if isinstance(e, dict) and e.get("sensibel") and isinstance(n, str) and _DOKUMENT.match(n))


_ORDNER = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def _gleich(a: os.stat_result, b: os.stat_result | None) -> bool:
    """Gilt als unveraendert: gleiche Groesse, Zeit auf die NANOSEKUNDE, Rechte, Eigentuemer.
    Ganze Sekunden reichen nicht – eine Datei gleicher Groesse, in derselben Sekunde neu
    geschrieben, waere sonst als Verweis auf den ALTEN Inhalt gesichert worden (rsync tut
    das in der Vorgabe; im Waechter nachgestellt)."""
    return (b is not None and stat.S_ISREG(b.st_mode) and a.st_size == b.st_size and a.st_mtime_ns == b.st_mtime_ns
            and a.st_mode == b.st_mode and a.st_uid == b.st_uid and a.st_gid == b.st_gid)


def _lstat(name: str, fd: int | None) -> os.stat_result | None:
    if fd is None:
        return None
    try:
        return os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return None


def _xattr(von: int, nach: int) -> None:
    """Erweiterte Attribute samt POSIX-ACL (system.posix_acl_*) – was nicht geht, bleibt weg."""
    try:
        namen = os.listxattr(von)
    except OSError:
        return
    for n in namen:
        try:
            os.setxattr(nach, n, os.getxattr(von, n))
        except OSError:
            pass


def _merkmale(fd: int, st: os.stat_result, quelle: int | None = None) -> None:
    os.fchown(fd, st.st_uid, st.st_gid)
    os.fchmod(fd, stat.S_IMODE(st.st_mode))   # nach fchown: das loescht s-Bits
    if quelle is not None:
        _xattr(quelle, fd)
    os.utime(fd, ns=(st.st_atime_ns, st.st_mtime_ns))


def _weg_in(fd: int, name: str, st: os.stat_result) -> None:
    if stat.S_ISDIR(st.st_mode):
        shutil.rmtree(name, dir_fd=fd)
    else:
        os.unlink(name, dir_fd=fd)


def _kopieren(q: int, name: str, z: int, tmp: str, st: os.stat_result) -> bool:
    """Neue Datei ``tmp`` in ``z`` mit Inhalt und Merkmalen von ``name``. False = Quelle weg."""
    try:
        fq = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=q)
    except FileNotFoundError:
        return False
    try:
        fz = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=z)
        try:
            while True:
                stueck = os.read(fq, 1024 * 1024)
                if not stueck:
                    break
                os.write(fz, stueck)
            _merkmale(fz, st, fq)
        finally:
            os.close(fz)
    finally:
        os.close(fq)
    return True


def _ordner(q: int, z: int, v: int | None, rel: str, aus: set, geraet: int, live: bool) -> None:
    try:
        namen = os.listdir(q)
    except FileNotFoundError:
        if live:
            return
        raise
    bleibt = set()
    for name in namen:
        r = rel + name
        if r in aus:
            continue
        st = _lstat(name, q)
        if st is None:
            if live:
                continue
            raise Fehler(f"{r} verschwand während der Sicherung")
        zst = _lstat(name, z)
        if stat.S_ISDIR(st.st_mode):
            if st.st_dev != geraet:
                continue                      # anderes Dateisystem: nicht mitnehmen
            if zst is not None and not stat.S_ISDIR(zst.st_mode):
                _weg_in(z, name, zst)
                zst = None
            if zst is None:
                os.mkdir(name, 0o700, dir_fd=z)
            try:
                qn = os.open(name, _ORDNER, dir_fd=q)
            except OSError:
                if live:
                    continue
                raise
            zn = os.open(name, _ORDNER, dir_fd=z)
            vn = None
            if v is not None:
                try:
                    vn = os.open(name, _ORDNER, dir_fd=v)
                except OSError:
                    vn = None
            try:
                _ordner(qn, zn, vn, r + "/", aus, geraet, live)
                _merkmale(zn, os.fstat(qn), qn)
            finally:
                for fd in (qn, zn, vn):
                    if fd is not None:
                        os.close(fd)
            bleibt.add(name)
            continue
        if not (stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode)):
            continue                          # Sockets, FIFOs, Geraete: kein Inhalt zum Sichern
        if zst is not None and stat.S_ISDIR(zst.st_mode):
            _weg_in(z, name, zst)
            zst = None
        tmp = f".rueckweg-{secrets.token_hex(6)}.neu"
        if stat.S_ISLNK(st.st_mode):
            try:
                ziel = os.readlink(name, dir_fd=q)
            except FileNotFoundError:
                if live:
                    continue
                raise
            if zst is not None and stat.S_ISLNK(zst.st_mode) and os.readlink(name, dir_fd=z) == ziel \
                    and (zst.st_uid, zst.st_gid) == (st.st_uid, st.st_gid):
                bleibt.add(name)
                continue
            os.symlink(ziel, tmp, dir_fd=z)
            os.chown(tmp, st.st_uid, st.st_gid, dir_fd=z, follow_symlinks=False)
        elif _gleich(st, zst):
            bleibt.add(name)
            continue
        elif _gleich(st, _lstat(name, v)):
            # Unveraendert gegenueber dem vorigen Stand: harter Verweis statt zweiter Kopie
            os.link(name, tmp, src_dir_fd=v, dst_dir_fd=z, follow_symlinks=False)
        elif not _kopieren(q, name, z, tmp, st):
            if live:
                continue
            raise Fehler(f"{r} verschwand während der Sicherung")
        # Immer ueber eine NEUE Datei: eine vorhandene teilt ihren Inhalt evtl. mit einem
        # vorigen Stand (harter Verweis) und darf nie an Ort und Stelle geaendert werden
        os.replace(tmp, name, src_dir_fd=z, dst_dir_fd=z)
        bleibt.add(name)
    for name in os.listdir(z):
        if name not in bleibt:
            zst = _lstat(name, z)
            if zst is not None:
                _weg_in(z, name, zst)


def _spiegeln(quelle: Path, ziel: Path, *, vorbild: Path | None = None, ausnahmen: list[str] = (),
              live: bool = False) -> None:
    """``ziel`` wird ein Abbild von ``quelle``: Eigentuemer, Rechte, Zeiten, xattr/ACL, Verweise
    als Verweise; was in der Quelle fehlt, faellt weg. Ein Dateisystem (wie ``rsync -x``).

    ``vorbild``: unveraenderte Dateien werden harte Verweise darauf. ``live``: waehrend des
    Laufs verschwundene Dateien sind kein Fehler (Dienst laeuft).

    Nur Standardbibliothek: rsync ist auf einer Debian-Grundinstallation nicht da (ECHT
    11.12.2026 gemessen) – mit rsync haette jedes Update dort auf ein Paket gewartet. Jeder
    Zugriff geht ueber Ordner-Deskriptoren ohne Verweise: ``data/`` beschreibt der Dienst,
    ein Verweis darin wird als Verweis gesichert, nie verfolgt."""
    q = os.open(quelle, _ORDNER)
    try:
        if not ziel.exists():
            os.mkdir(ziel, 0o700)
        z = os.open(ziel, _ORDNER)
        v = None
        if vorbild is not None:
            try:
                v = os.open(vorbild, _ORDNER)
            except OSError:
                v = None
        try:
            _ordner(q, z, v, "", set(ausnahmen), os.fstat(q).st_dev, live)
            _merkmale(z, os.fstat(q), q)
        finally:
            for fd in (z, v):
                if fd is not None:
                    os.close(fd)
    finally:
        os.close(q)


def _schutz_an() -> bool:
    """Gehoert ``.git`` root? Dann darf root dort git ausfuehren (Code-Schutz, D3) –
    sonst laeuft git als Dienstkonto (K1: kein root-git in einem fremden Baum)."""
    return cs.konf()["CODE_SCHUTZ"] == "an" and cs.vertrauenswuerdig(PROJECT_ROOT / ".git" / "config")


def _git(*args, timeout: int = 300, still: bool = False) -> subprocess.CompletedProcess:
    if _schutz_an():
        return cs._git(*args, still=still, timeout=timeout)
    konto = cs.dienstkonto()
    return cs._befehl(["runuser", "-u", konto.pw_name, "--", "git", *cs.GIT_SICHER, "-C", PROJECT_ROOT, *args],
                      still=still, timeout=timeout,
                      umg={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "HOME": konto.pw_dir, "LANG": "C.UTF-8",
                           "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"})


def kopf() -> str:
    r = _git("rev-parse", "HEAD", still=True, timeout=30)
    wert = r.stdout.strip()
    if r.returncode != 0 or not _SHA.match(wert):
        raise Fehler("Der laufende Stand ist nicht lesbar (git rev-parse HEAD)")
    return wert


def _code_ablegen(rev: str, ziel: Path) -> None:
    """Die alte Fassung als Ordner: genau die versionierten Dateien des Commits. Das Archiv
    entpackt root mit dem Filter "data" (keine absoluten Pfade, kein Verlassen des
    Ordners, keine Geraete, keine setuid-Bits)."""
    # Einmal entscheiden: Befehl und Umgebung muessen zum selben Zweig gehoeren
    an = _schutz_an()
    r = subprocess.run(
        ["git", *cs.GIT_SICHER, *cs.treiber_aus(PROJECT_ROOT), "-C", str(PROJECT_ROOT), "archive", "--format=tar", rev]
        if an else
        ["runuser", "-u", cs.dienstkonto().pw_name, "--", "git", *cs.GIT_SICHER, "-C", str(PROJECT_ROOT),
         "archive", "--format=tar", rev],
        capture_output=True, timeout=600, env=cs.git_umgebung() if an else
        {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8", "GIT_CONFIG_NOSYSTEM": "1"})
    if r.returncode != 0:
        raise Fehler("Die alte Fassung ist nicht lesbar (git archive): "
                     + r.stderr.decode("utf-8", "replace").strip()[-300:])
    ziel.mkdir(mode=0o700)
    with tarfile.open(fileobj=io.BytesIO(r.stdout), mode="r:") as t:
        t.extractall(ziel, filter="data")


def _dienst(aktion: str, *einheiten: str, still: bool = False) -> subprocess.CompletedProcess:
    return cs._befehl(["systemctl", aktion, *einheiten], still=still, timeout=300)


def _lauf(**felder) -> None:
    """Zustand fuer die Oberflaeche/den Befehl in /run (fluechtig, root 0600)."""
    try:
        d = {"zeit": int(time.time()), **felder}
        fd = os.open(LAUF, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
    except OSError:
        pass


# ── Sichern ──────────────────────────────────────────────────────────────────

def sichern(vorher: str = "", wer: str = "", art: str = "update", gestoppt: bool = False,
            behalten: set[str] = frozenset(), vom_dienst: bool = False) -> dict:
    """Sicherungsstand anlegen. ``vorher``: der laufende Commit (leer = selbst lesen).
    ``vom_dienst``: angefordert ueber die Op – der Stand ist vorlaeufig (``bestaetigen``).
    Der Aufrufer haelt ``cs.sperre()``.

    Rueckgabe ``{"ok": True, "name": …}`` bzw. ``{"ok": True, "aus": True}`` (abgeschaltet);
    jeder Fehler WIRFT – der Aufrufer spielt dann nicht ein."""
    k = cs.konf()
    if k["RUECKWEG"] != "an":
        return {"ok": True, "aus": True}
    vorher = vorher or kopf()
    if not _SHA.match(vorher):
        raise Fehler("Ungültiger Stand für die Sicherung")
    a = ablage_bereit()
    liste = staende(a)
    vorbild = a / liste[-1]["name"] / "data" if liste else None
    _platz_pruefen(a, vorbild is not None)
    name = time.strftime("%Y%m%d-%H%M%S") + "-" + vorher[:8] + ("-vor-rueckweg" if art == "vor-rueckweg" else "")
    if (a / name).exists():
        raise Fehler(f"Den Sicherungsstand {name} gibt es schon")
    neu = a / f".{name}.neu"
    cs._weg(neu)
    neu.mkdir(mode=0o700)
    t0 = time.monotonic()
    try:
        _spiegeln(PROJECT_ROOT / "data", neu / "data", vorbild=vorbild, ausnahmen=[
            "documents/" + n for n in _sensible_ablagen()], live=not gestoppt)
        _code_ablegen(vorher, neu / "code")
        _stand_schreiben(neu, {"name": name, "vorher": vorher, "art": art, "wer": wer[:64],
                               "zeit": int(time.time()), "dienst_gestoppt": gestoppt,
                               "dauer_s": round(time.monotonic() - t0, 1),
                               **({"vorlaeufig": True} if vom_dienst else {})})
        os.rename(neu, a / name)
    except BaseException:
        cs._weg(neu)
        raise
    weg = aufraeumen(a, int(k["RUECKWEG_ANZAHL"]), behalten={name, *behalten}, halten=halten_s(k))
    _sag(f"[Rückweg] Sicherung {name} angelegt ({round(time.monotonic() - t0, 1)} s)"
         + (f", entfernt: {', '.join(weg)}" if weg else ""))
    return {"ok": True, "name": name}


def abschliessen(name: str) -> bool:
    """Zweiter Abgleich bei GESTOPPTEM Dienst. False = es gab nichts abzuschliessen."""
    if not _NAME.match(name or ""):
        return False
    ordner = ablage() / name
    d = _stand_lesen(ordner)
    if not d or d.get("dienst_gestoppt") or time.time() - int(d.get("zeit", 0)) > OFFEN_S:
        return False
    t0 = time.monotonic()
    _spiegeln(PROJECT_ROOT / "data", ordner / "data",
           ausnahmen=["documents/" + n for n in _sensible_ablagen()])
    d.update(dienst_gestoppt=True, abgeschlossen=int(time.time()), dauer_stopp_s=round(time.monotonic() - t0, 1))
    _stand_schreiben(ordner, d)
    _sag(f"[Rückweg] Sicherung {name} bei gestopptem Dienst abgeglichen ({d['dauer_stopp_s']} s)")
    return True


def bestaetigen(name: str) -> bool:
    """Vorlaeufigen Stand zum Update-Stand machen – nur, wenn das Update wirklich lief:
    der Code steht jetzt auf einem echten NACHFAHREN des gesicherten Commits (mit
    Signatur-Anker: signiert, ``_signatur_grund``). Erst dann verdraengt er aeltere
    Staende (Befund Q14). False = nichts bestaetigt. Der Aufrufer haelt ``cs.sperre()``."""
    if not _NAME.match(name or ""):
        return False
    a = ablage()
    d = _stand_lesen(a / name)
    if not d or not d.get("vorlaeufig"):
        return False
    jetzt = kopf()
    vorher = str(d.get("vorher", ""))
    if not _SHA.match(jetzt) or jetzt == vorher \
            or _git("merge-base", "--is-ancestor", vorher, jetzt, still=True).returncode != 0:
        _sag(f"[Rückweg] {name} bleibt vorläufig: kein Update von {vorher[:8]} auf {jetzt[:8]}")
        return False
    grund = _herkunft_grund(jetzt, a)
    if not grund:
        grund = _signatur_grund(jetzt)     # falsche Signatur wirft
    if grund:
        _sag(f"[Rückweg] {name} bleibt vorläufig: {grund}")
        return False
    d.pop("vorlaeufig", None)
    d.update(bestaetigt=int(time.time()), nach=jetzt)
    _stand_schreiben(a / name, d)
    k = cs.konf()
    weg = aufraeumen(a, int(k["RUECKWEG_ANZAHL"]), behalten={name}, halten=halten_s(k))
    _sag(f"[Rückweg] {name} als Stand vor dem Update {vorher[:8]} -> {jetzt[:8]} bestätigt"
         + (f", entfernt: {', '.join(weg)}" if weg else ""))
    tag = [x for x in staende(a) if int(x.get("bestaetigt") or 0) > time.time() - 86400]
    if len(tag) > 1:
        _haeufung_melden(tag, halten_s(k) // 86400)
    return True


def _signatur_grund(jetzt: str) -> str:
    """Signatur des neuen Stands pruefen. Leer = geprueft oder kein Anker eingerichtet,
    sonst der Grund, warum der Stand vorlaeufig bleibt. Falsche Signatur wirft.

    Mit Code-Schutz gehoert ``.git`` root – geprueft wird dort. OHNE gehoert der Baum dem
    Dienstkonto: root-git darin ist K1 (``.git/config`` mit Treibern/fsmonitor des Dienstes;
    git selbst verweigert ausserdem "dubious ownership", dann bestaetigte nie etwas). Dann
    prueft root nur in der root-eigenen, signierten Broker-Quelle. Liegt der Commit dort
    (noch) nicht, bleibt der Stand vorlaeufig – nachgeholt wird nichts, schon gar nicht aus
    dem Baum des Dienstes. ``jetzt`` ist nach dem Abgleich (Punkt 2d) die Spitze auf GitHub,
    die der Broker-Start in die Quelle holt."""
    if _schutz_an():
        cs.signatur_pruefen(PROJECT_ROOT, jetzt)
        return ""
    if not cs.SIGNERS.exists():
        return ""     # kein Anker (Bestand): wie cs.signatur_pruefen, nichts zu pruefen
    for p in (QUELLE, QUELLE / ".git", QUELLE / ".git" / "config"):
        if not cs.root_privat(p, 0o022):
            return (f"ohne Code-Schutz wird die Signatur nur in der signierten Broker-Quelle geprüft, "
                    f"und {p} fehlt oder ist nicht root-eigen")
    if cs._git("cat-file", "-e", f"{jetzt}^{{commit}}", wurzel=QUELLE, still=True, timeout=30,
               umg=dict(cs._GIT_BASIS)).returncode != 0:
        return (f"der Stand {jetzt[:8]} liegt nicht in der signierten Broker-Quelle – ohne Code-Schutz "
                f"wird die Signatur nur dort geprüft (nach einem Broker-Start liegt die Spitze dort)")
    cs.signatur_pruefen(QUELLE, jetzt)
    return ""


def github_spitze(k: dict) -> str:
    """Spitze von ``BRANCH`` auf GitHub. root fragt selbst: Adresse, Schluessel und
    Host-Anker aus der root-eigenen broker.conf (``cs.git_umgebung``), nie aus der
    ``.git/config`` des Dienstes; kein Repository, Arbeitsverzeichnis "/". Wirft."""
    ref = f"refs/heads/{k['BRANCH']}"
    r = cs._befehl(["git", *cs.GIT_SICHER, "ls-remote", "--refs", "--", k["REPO"], ref],
                   umg=cs.git_umgebung(k), cwd="/", timeout=60, still=True)
    zeilen = [z.split("\t") for z in r.stdout.splitlines() if z.strip()]
    if r.returncode != 0 or len(zeilen) != 1 or len(zeilen[0]) != 2 \
            or not _SHA.match(zeilen[0][0]) or zeilen[0][1] != ref:
        raise Fehler("Der Stand auf GitHub ist nicht lesbar (git ls-remote): "
                     + (r.stderr or r.stdout or "keine Antwort").strip()[-200:])
    return zeilen[0][0]


def _herkunft_grund(jetzt: str, a: Path) -> str:
    """Abgleich mit GitHub (Punkt 2d). Leer = in Ordnung, sonst der Grund, warum der Stand
    vorlaeufig bleibt."""
    k = cs.konf()
    if k["QUELLE"] == "lokal":
        _sag("[Rückweg] Entwicklungsserver (QUELLE=lokal): kein Abgleich mit GitHub")
        return ""
    frueher = next((x["name"] for x in staende(a) if x.get("nach") == jetzt), "")
    if frueher:
        return f"der Stand {jetzt[:8]} hat schon {frueher} bestätigt"
    try:
        spitze = github_spitze(k)
    except Fehler as e:
        return str(e)
    if spitze != jetzt:
        return f"{jetzt[:8]} ist nicht der Stand auf GitHub ({k['BRANCH']}: {spitze[:8]})"
    return ""


def _haeufung_melden(tag: list[dict], tage: int) -> None:
    """Mehr als eine Bestaetigung binnen 24 Stunden: Mail (Quelle "sicherheit"). Zwei
    echte Updates an einem Tag sind moeglich – ebenso ein Dienst, der aeltere Staende
    verdraengen will. Wirft nie."""
    zeilen = "\n".join(f"  {x['name']}: {str(x.get('vorher', ''))[:8]} -> {str(x.get('nach', ''))[:8]}"
                       for x in tag)
    _sag(f"[Rückweg] {len(tag)} Bestätigungen binnen 24 Stunden:\n{zeilen}")
    try:
        _mail(len(tag), zeilen, tage)
    except Exception as e:  # noqa: BLE001 – die Meldung darf den Neustart nicht stoeren
        _sag(f"[Rückweg] Mail nicht verschickt: {e}")


def _mail(anzahl: int, zeilen: str, tage: int) -> None:
    """Verschickt ueber backend/mail_meldung.py (root, Broker-Kopie)."""
    if os.geteuid() != 0:
        return
    from backend import mail_meldung as mm
    sp = mm.konf().get("sprache", "de")
    mm.senden("sicherheit",
              mm.text("mvm.rueckweg_haeufung_betreff", "Rückweg: mehrere Updates binnen 24 Stunden", sp),
              mm.text("mvm.rueckweg_haeufung_text",
                      "Binnen 24 Stunden wurden {anzahl} Updates eingespielt und ihre Sicherungsstände "
                      "bestätigt:\n\n{staende}\n\nWenn Sie diese Updates nicht eingespielt haben, kann der "
                      "Dienst versucht haben, ältere Sicherungen zu verdrängen. Sicherungsstände der letzten "
                      "{tage} Tage bleiben in jedem Fall erhalten (jarvis-rueckweg liste).",
                      sp, anzahl=anzahl, staende=zeilen, tage=tage) + "\n")


def neustart(name: str) -> int:
    """Neustart nach dem Update: stoppen, Sicherung abschliessen, starten, Stand
    bestaetigen. Der Dienst startet auch dann wieder, wenn der Abgleich scheitert –
    der Stand bleibt dann der vor dem Pull (laufend gesichert) und sagt das in
    ``dienst_gestoppt``."""
    _dienst("stop", cs.DIENST)
    try:
        abschliessen(name)
    except Exception as e:  # noqa: BLE001 – der Dienst muss wieder hoch
        _sag(f"[Rückweg] Abgleich bei gestopptem Dienst gescheitert: {e}")
    finally:
        _dienst("start", cs.DIENST)
    try:
        with cs.sperre():
            bestaetigen(name)
    except Exception as e:  # noqa: BLE001 – der Stand bleibt dann vorlaeufig
        _sag(f"[Rückweg] {name} bleibt vorläufig: {e}")
    return 0


def neustart_starten(name: str) -> dict:
    """Vom Dienst gerufen (Op ``broker.rueckweg_neustart``): in eigener Einheit, denn
    ``systemctl stop jarvis`` beendet den Aufrufer."""
    if not _NAME.match(name or ""):
        return {"ok": False, "error": "Unbekannter Sicherungsstand"}
    r = cs._befehl(["systemd-run", "--quiet", "--collect", f"--unit={EINHEIT}",
                    "--description=Jarvis: Neustart nach Update (Sicherung abschliessen)",
                    "-p", f"WorkingDirectory={CODE_ROOT}", "-p", "UMask=0077",
                    f"--setenv=JARVIS_PROJECT_ROOT={PROJECT_ROOT}", "--",
                    # -E -s statt -I: -I nimmt auch das Arbeitsverzeichnis aus sys.path,
                    # "-m backend…" findet dann nichts (ECHT 11./12.12.2026: Einheit
                    # scheiterte sofort, jarvis.service blieb nach jedem Update auf dem
                    # alten Stand). Umgebung und Benutzer-site bleiben trotzdem draussen,
                    # das Arbeitsverzeichnis ist die root-eigene Kopie (wie beim Broker).
                    sys.executable, "-E", "-s", "-m", "backend.broker.rueckweg", "--neustart", name], still=True)
    if r.returncode != 0:
        return {"ok": False, "error": "Start fehlgeschlagen: " + r.stderr.strip()[-200:]}
    return {"ok": True}


# ── Zurueck ──────────────────────────────────────────────────────────────────

def _gesund() -> bool:
    ctx = cs.ssl.create_default_context(cafile=str(PROJECT_ROOT / "certs" / "server.crt"))
    ctx.verify_flags |= cs.ssl.VERIFY_X509_PARTIAL_CHAIN
    ctx.check_hostname = False
    ende = time.monotonic() + cs.GESUND_S
    while time.monotonic() < ende:
        try:
            with cs.urllib.request.urlopen(cs.GESUND_URL, timeout=5, context=ctx) as r:
                if r.status == 200:
                    return True
        except Exception:  # noqa: BLE001 – der Dienst startet noch
            pass
        time.sleep(3)
    return False


def zurueck(name: str = "", mit_daten: bool = False, wer: str = "") -> dict:
    """Auf einen gesicherten Stand zurueck. ``name`` leer = der juengste Update-Stand."""
    with cs.sperre():
        a = ablage_bereit()
        liste = staende(a)
        if not name:
            # Vorlaeufige nur auf ausdruecklichen Namen: ihnen ist (noch) kein Update gefolgt
            kandidaten = [d for d in liste if d.get("art") == "update" and not d.get("vorlaeufig")]
            if not kandidaten:
                raise Fehler("Es gibt keinen Sicherungsstand aus einem Update")
            name = kandidaten[-1]["name"]
        d = next((x for x in liste if x["name"] == name), None)
        if not d:
            raise Fehler(f"Den Sicherungsstand {name} gibt es nicht (jarvis-rueckweg liste)")
        ziel = d["vorher"]
        if _git("cat-file", "-e", f"{ziel}^{{commit}}", still=True).returncode != 0:
            raise Fehler(f"Der Commit {ziel[:8]} fehlt im Repository")
        if _schutz_an():
            if not cs.signatur_pruefen(PROJECT_ROOT, ziel):
                _sag("[Rückweg] Hinweis: kein Signatur-Anker eingerichtet – die Herkunft ist nicht geprüft")
        jetzt = kopf()
        _sag(f"[Rückweg] {jetzt[:8]} -> {ziel[:8]} ({name}), Daten: {'ja' if mit_daten else 'nein'}")
        _lauf(laeuft=True, name=name, von=jetzt, nach=ziel, mit_daten=mit_daten, wer=wer)
        bruecke = _dienst("is-active", cs.BRUECKE, still=True).stdout.strip() == "active"
        _dienst("stop", *([cs.BRUECKE] if bruecke else []), cs.DIENST)
        sicherung = ""
        try:
            if mit_daten:
                # Der jetzige Stand zuerst – auch ein Rueckweg braucht einen Rueckweg
                sicherung = sichern(jetzt, wer, art="vor-rueckweg", gestoppt=True, behalten={name})["name"]
                _spiegeln(a / name / "data", PROJECT_ROOT / "data")
                _sag("[Rückweg] data/ auf den gesicherten Stand gesetzt")
            if jetzt != ziel:
                _git("reset", "-q", "--hard", ziel)
                if _schutz_an():
                    cs.eigner_setzen(nur_code=True)
                    cs.bytecode_erneuern(verwerfen=True)
                _sag(f"[Rückweg] Programm auf {ziel[:8]} gesetzt")
        finally:
            # Der Broker baut beim Start seine Kopie aus dem Baum neu – sonst liefe er mit
            # dem Stand weiter, von dem gerade zurueckgegangen wurde
            _dienst("restart", BROKER, still=True)
            for _ in range(60):
                if os.path.exists(SOCKET):
                    break
                time.sleep(1)
            _dienst("start", cs.DIENST, *([cs.BRUECKE] if bruecke else []), still=True)
        gesund = _gesund()
        d.setdefault("zurueck", []).append({"zeit": int(time.time()), "von": jetzt, "mit_daten": mit_daten,
                                            "wer": wer[:64], "sicherung": sicherung, "gesund": gesund})
        _stand_schreiben(a / name, d)
        _lauf(laeuft=False, name=name, von=jetzt, nach=ziel, mit_daten=mit_daten, gesund=gesund)
        _sag("[Rückweg] Der Dienst antwortet." if gesund else
             "[Rückweg] ⚠ Der Dienst antwortet nicht: journalctl -u jarvis.service")
        return {"ok": gesund, "name": name, "von": jetzt, "nach": ziel, "sicherung": sicherung}


# ── Einrichtung beim Broker-Start ────────────────────────────────────────────

def _atomar(p: Path, text: str, modus: int) -> bool:
    """Schreiben, wenn anders. True = geaendert."""
    try:
        if p.read_text(encoding="utf-8") == text and stat.S_IMODE(os.lstat(p).st_mode) == modus:
            return False
    except OSError:
        pass
    tmp = p.with_name(f".{p.name}.neu")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, modus)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        os.fchmod(f.fileno(), modus)
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)
    return True


def einrichten() -> bool:
    """Befehl ``jarvis-rueckweg`` und AIDE-Ausnahme fuer die Ablage. True = geaendert.

    Die Ablage aendert sich bei jedem Update (Kopien von ``data/`` – das AIDE schon
    ausnimmt – und alte Fassungen); der Rueckweg setzt ueber den signierten Commit
    zurueck, nicht ueber den Ordner ``code/``."""
    befehl = (f"#!/bin/sh\n{MARKE}\n# Update zuruecknehmen: jarvis-rueckweg liste | zurueck [STAND] [--mit-daten]\n"
              f"cd {CODE_ROOT} || exit 1\n"
              f"JARVIS_PROJECT_ROOT={PROJECT_ROOT} exec /usr/bin/python3 -m backend.broker.rueckweg \"$@\"\n")
    aide = (f"{MARKE}\n# Sicherungsstaende vor Updates: Kopien von data/ und alte Fassungen\n"
            f"!{str(DATENDISK)[len(W):]}/rueckweg\n!{str(STANDARD_ABLAGE)[len(W):]}\n")
    geaendert = _atomar(BEFEHL, befehl, 0o755)
    if AIDE_AUSNAHME.parent.is_dir():
        geaendert = _atomar(AIDE_AUSNAHME, aide, 0o644) or geaendert
    return geaendert


# ── Befehl ───────────────────────────────────────────────────────────────────

def _groesse(n: int) -> str:
    return f"{n / 1024 ** 3:.1f} GB" if n >= 1024 ** 3 else f"{n // 1024 ** 2} MB"


def _liste() -> int:
    a = ablage()
    liste = staende(a)
    _sag(f"Ablage: {a}")
    if not liste:
        _sag("Keine Sicherungsstände. Sie entstehen vor jedem Update.")
        return 0
    # du zaehlt harte Verweise nur beim ersten Auftreten: aelteste zuerst = Zuwachs je Stand
    belegt = cs._befehl(["du", "-sxB1", *[a / d["name"] for d in liste]], still=True, timeout=600).stdout
    groesse = {Path(z.split("\t", 1)[1]).name: int(z.split("\t", 1)[0]) for z in belegt.splitlines() if "\t" in z}
    for d in liste:
        zeit = time.strftime("%d.%m.%Y %H:%M", time.localtime(int(d.get("zeit", 0))))
        _sag(f"  {d['name']}  Stand {d['vorher'][:8]}  {zeit}  {d.get('art')}"
             f"{' (vorläufig, kein Update gefolgt)' if d.get('vorlaeufig') else ''}"
             f"  {'gestoppt' if d.get('dienst_gestoppt') else 'laufend gesichert'}"
             f"  +{_groesse(groesse.get(d['name'], 0))}  {d.get('wer') or ''}")
    return 0


def main(argv: list[str]) -> int:
    if argv[:1] == ["--neustart"] and len(argv) == 2:
        return neustart(argv[1])
    if os.geteuid() != 0 and not os.environ.get("JARVIS_RUECKWEG_ABLAGE"):
        _sag("Nur als root: sudo jarvis-rueckweg …")
        return 2
    wer = os.environ.get("SUDO_USER") or "root"
    try:
        if argv[:1] == ["liste"]:
            return _liste()
        if argv[:1] == ["sichern"]:
            with cs.sperre():
                sichern(wer=wer, art="hand")
            return 0
        if argv[:1] == ["zurueck"]:
            rest = argv[1:]
            mit_daten = "--mit-daten" in rest
            ja = "--ja" in rest
            namen = [x for x in rest if not x.startswith("--")]
            if len(namen) > 1 or any(x not in ("--mit-daten", "--ja") for x in rest if x.startswith("--")):
                raise Fehler("Aufruf: jarvis-rueckweg zurueck [STAND] [--mit-daten] [--ja]")
            if not ja:
                _sag("Der Dienst wird dafür gestoppt" + (" und data/ auf den gesicherten Stand gesetzt "
                     "(der jetzige wird vorher gesichert)" if mit_daten else "") + ".")
                if input("Fortfahren? Mit „ja“ bestätigen: ").strip().lower() != "ja":
                    _sag("Abgebrochen.")
                    return 1
            from backend.broker import policy
            erg = zurueck(namen[0] if namen else "", mit_daten, wer)
            policy.audit(wer, "rueckweg.zurueck", erg["name"], "executed" if erg["ok"] else "fehler",
                         detail=f"{erg['von'][:8]} -> {erg['nach'][:8]}, Daten: {'ja' if mit_daten else 'nein'}")
            return 0 if erg["ok"] else 1
    except Fehler as e:
        _sag(f"Fehler: {e}")
        return 1
    _sag("jarvis-rueckweg liste                               Sicherungsstände vor Updates\n"
         "jarvis-rueckweg zurueck [STAND] [--mit-daten]       Programm (und data/) zurück\n"
         "jarvis-rueckweg sichern                             Stand jetzt sichern (vor einem Eingriff)")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
