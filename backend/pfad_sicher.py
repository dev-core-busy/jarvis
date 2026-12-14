"""Dateien oeffnen, OHNE an irgendeiner Stelle einem Verweis zu folgen.

Warum es das gibt (Messung DEV 2026-12-02): die Werkzeuge im Dienstprozess
(``filesystem``, ``xlsx_*``, ``create_chart`` ...) oeffnen Dateien in Ordnern, in
die die Shell des Benutzers schreibt. Ein ``ln -s /opt/jarvis/data/... /tmp/x``
dort genuegte, um mit den Rechten des Dienstes zu lesen und zu schreiben: die
Freigabe pruefte ``/tmp/x``, geoeffnet wurde das Ziel des Verweises.

Die Zusage hat zwei Haelften, und jede braucht die andere:

1. Der Dispatch loest den Pfad auf, prueft den AUFGELOESTEN Pfad
   (``sandbox.authorize_fs``) und gibt genau diese Zeichenkette weiter.
2. Geoeffnet wird Teil fuer Teil mit ``O_NOFOLLOW``. In einem aufgeloesten Pfad
   gibt es keinen Verweis – steht trotzdem einer da, wurde er NACH der Pruefung
   hineingetauscht, und das Oeffnen scheitert.

Bibliotheken, die einen PFAD brauchen (openpyxl, pdfplumber, LibreOffice),
bekommen ihn ueber ``griff()``: ein harter Verweis auf genau die geoeffnete Datei
in einem Ordner, den nur der Dienst betreten kann.

Nur Standardbibliothek.
"""

import contextvars
import errno
import os
import shutil
import stat
import tempfile
from pathlib import Path

GRIFF_PRAEFIX = "jarvis-griff-"


class VerweisImPfad(PermissionError):
    """Ein Teil des Pfades ist ein Verweis (oder keine gewoehnliche Datei)."""


def _verweis(grund: str) -> VerweisImPfad:
    # Immer mit errno und Text: die Werkzeuge zeigen ``e.strerror`` an.
    return VerweisImPfad(errno.ELOOP, grund)


def _ordner_fd(teile, anlegen: bool = False) -> int:
    """O_PATH-Deskriptor auf ``/teil/teil/...`` ohne Verweise. Aufrufer schliesst."""
    fd = os.open("/", os.O_PATH | os.O_DIRECTORY)
    try:
        for teil in teile:
            if teil in ("", ".", ".."):
                raise _verweis(f"unzulaessiger Pfadteil: {teil!r}")
            if anlegen:
                try:
                    os.mkdir(teil, 0o777, dir_fd=fd)
                except FileExistsError:
                    pass
            # O_PATH + O_NOFOLLOW oeffnet einen Verweis SELBST; erst
            # O_DIRECTORY macht daraus den Fehler, der hier gebraucht wird.
            try:
                neu = os.open(teil, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            except NotADirectoryError as e:
                raise _verweis(f"kein gewoehnlicher Ordner: {teil!r}") from e
            os.close(fd)
            fd = neu
        return fd
    except BaseException:
        os.close(fd)
        raise


def ordner_oeffnen(pfad) -> int:
    """O_PATH-Deskriptor auf den Ordner ``pfad`` – kein Teil darf ein Verweis sein.

    Fuer root, der in einem Ordner des Dienstes schreibt (Befund Mythos 5.2 Q3):
    Anlegen, Umbenennen und Rechte laufen danach nur noch relativ zu diesem
    Deskriptor (``dir_fd``). Aufrufer schliesst."""
    return _ordner_fd(_absolut(pfad).parts[1:])


def _absolut(pfad) -> Path:
    p = Path(pfad)
    if not p.is_absolute():
        raise ValueError(f"kein absoluter Pfad: {pfad}")
    return p


def oeffnen(pfad, flags: int = os.O_RDONLY, modus: int = 0o666,
            ordner_anlegen: bool = False) -> int:
    """Deskriptor auf eine GEWOEHNLICHE Datei, ohne einem Verweis zu folgen."""
    p = _absolut(pfad)
    ofd = _ordner_fd(p.parts[1:-1], ordner_anlegen)
    try:
        try:
            # O_NONBLOCK: eine benannte Pipe liesse den Dienst sonst warten.
            fd = os.open(p.name, flags | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                         modus, dir_fd=ofd)
        except OSError as e:
            try:
                verweis = stat.S_ISLNK(os.stat(p.name, dir_fd=ofd, follow_symlinks=False).st_mode)
            except OSError:
                verweis = False
            if verweis:
                raise _verweis("Verweis statt Datei") from e
            raise
    finally:
        os.close(ofd)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise _verweis("keine gewoehnliche Datei")
    return fd


def lesen(pfad) -> bytes:
    with os.fdopen(oeffnen(pfad), "rb") as f:
        return f.read()


def schreiben(pfad, daten: bytes, anhaengen: bool = False) -> None:
    """Schreibt bzw. haengt an; fehlende Ordner entstehen wie bei ``mkdir -p``."""
    # Gekuerzt wird erst NACH der Pruefung in oeffnen() – mit O_TRUNC waere die
    # Datei schon leer, bevor feststeht, dass sie die richtige ist.
    fd = oeffnen(pfad, os.O_WRONLY | os.O_CREAT | (os.O_APPEND if anhaengen else 0),
                 ordner_anlegen=True)
    with os.fdopen(fd, "wb") as f:
        if not anhaengen:
            os.ftruncate(f.fileno(), 0)
        f.write(daten)


def kopieren(quelle, ziel, zeiten: bool = False) -> None:
    """Kopiert ``quelle`` nach ``ziel`` – keine der beiden Seiten folgt einem Verweis."""
    with os.fdopen(oeffnen(quelle), "rb") as q:
        zfd = oeffnen(ziel, os.O_WRONLY | os.O_CREAT, ordner_anlegen=True)
        with os.fdopen(zfd, "wb") as z:
            os.ftruncate(z.fileno(), 0)
            shutil.copyfileobj(q, z, 1024 * 1024)
            if zeiten:
                st = os.fstat(q.fileno())
                z.flush()
                os.utime(z.fileno(), ns=(st.st_atime_ns, st.st_mtime_ns))


def entfernen(pfad) -> None:
    p = _absolut(pfad)
    ofd = _ordner_fd(p.parts[1:-1])
    try:
        os.unlink(p.name, dir_fd=ofd)
    finally:
        os.close(ofd)


def ordner_anlegen(pfad) -> None:
    os.close(_ordner_fd(_absolut(pfad).parts[1:], anlegen=True))


def auflisten(pfad) -> list:
    """``[(name, ist_ordner, groesse|None)]`` – ein Verweis zaehlt als er selbst."""
    ofd = _ordner_fd(_absolut(pfad).parts[1:])
    try:
        fd = os.open(".", os.O_RDONLY | os.O_DIRECTORY, dir_fd=ofd)
    finally:
        os.close(ofd)
    aus = []
    try:
        with os.scandir(fd) as eintraege:
            for e in eintraege:
                try:
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                aus.append((e.name, stat.S_ISDIR(st.st_mode),
                            st.st_size if stat.S_ISREG(st.st_mode) else None))
    finally:
        os.close(fd)
    return sorted(aus)


# ── Griffe: ein Pfad fuer Bibliotheken, der sich nicht austauschen laesst ────
# Die Liste gehoert zu EINEM Werkzeugaufruf: ``sandbox.set_tool_user`` legt sie
# an, ``reset_tool_user`` raeumt ab. Es ist ein Listenobjekt, damit auch ein
# Griff aus ``asyncio.to_thread`` (kopierter Kontext) wieder verschwindet.
_griffe: contextvars.ContextVar = contextvars.ContextVar("jarvis_griffe", default=None)


def griffe_beginnen():
    return _griffe.set([])


def griffe_beenden(token) -> None:
    for ordner in list(_griffe.get() or ()):
        shutil.rmtree(ordner, ignore_errors=True)
    try:
        _griffe.reset(token)
    except ValueError:          # anderer Kontext: abgeraeumt ist trotzdem
        pass


def griff(pfad, wurzel="/tmp") -> Path:
    """Fester Pfad auf genau die Datei, die unter ``pfad`` JETZT geoeffnet wird.

    Ein harter Verweis (kostenlos auch bei 100 MB); geht das nicht (Altbestand
    0644, anderes Dateisystem), eine Kopie. Name und Endung bleiben.
    """
    liste = _griffe.get()
    if liste is None:
        raise RuntimeError("griff() ausserhalb eines Werkzeugaufrufs")
    p = _absolut(pfad)
    fd = oeffnen(p)
    try:
        ordner = tempfile.mkdtemp(prefix=GRIFF_PRAEFIX, dir=str(wurzel))   # 0700
        liste.append(ordner)
        ziel = Path(ordner) / p.name
        try:
            # follow_symlinks ist hier noetig: /proc/self/fd/N IST ein Verweis,
            # und zwar auf die bereits geoeffnete Datei.
            os.link(f"/proc/self/fd/{fd}", ziel, follow_symlinks=True)
        except OSError:
            with os.fdopen(os.dup(fd), "rb") as q, open(ziel, "wb") as z:
                shutil.copyfileobj(q, z, 1024 * 1024)
            st = os.fstat(fd)
            os.utime(ziel, ns=(st.st_atime_ns, st.st_mtime_ns))
        return ziel
    finally:
        os.close(fd)
