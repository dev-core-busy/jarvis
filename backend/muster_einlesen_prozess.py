"""Mustererkennung: Einlesen in einem EIGENEN Prozess mit Zeit- und Speichergrenze.

Befund Mythos 5.2, N2 (2026-11-30): die Zerlegung in ``muster_einlesen`` haelt
den GIL – ``asyncio.to_thread`` schuetzt die Ereignisschleife deshalb NICHT
(gemessen: 78 KB HTML = 3,1 s Stillstand fuer alle Benutzer, 40 MB JSON als
40-KB-ZIP = 1,15 GB Speicher). Hier laeuft sie deshalb in einem Kindprozess:

* hoechstens ``GLEICHZEITIG`` (2) Laeufe – ein dritter wird abgewiesen
  (``Belegt``), statt sich anzustellen und Upload-Puffer festzuhalten;
* Wanduhr ``ZEIT_S`` (danach ``killpg`` – auch tesseract & Co. aus der
  PDF-Extraktion), CPU-Zeit ``RLIMIT_CPU`` und Adressraum ``RLIMIT_AS``
  ``SPEICHER_BYTES``, gesetzt vom Kind SELBST vor dem ersten Lesen (kein
  ``preexec_fn`` – im Dienst laufen Threads, dort ist das nicht sicher);
* ``nice`` 10: auch ein Lauf innerhalb der Grenzen nimmt dem Dienst keine Kerne.

Uebergabe ueber Dateien im Arbeitsordner (0700): Eingabe hinein, Ergebnis als
JSON heraus. Ueber stdout ginge es nicht verlaesslich – der Import der
Extraktion (``backend.config``) schreibt selbst dorthin.

Aufruf des Kindes: ``python -m backend.muster_einlesen_prozess <art> <name>
<eingabe> <arbeitsordner> <ergebnis> <speicher_bytes> <zeit_s>`` mit ``art`` =
``ablage`` | ``gitlog``. Die Grenzen reisen als Argument mit – so gilt im Kind,
was der Elternprozess gerade eingestellt hat (auch im Waechter).
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import sys
from pathlib import Path

GLEICHZEITIG = 2
ZEIT_S = 300
SPEICHER_BYTES = 2 * 1024 ** 3
EXIT_SPEICHER = 3

_WURZEL = Path(__file__).resolve().parents[1]
_sem: asyncio.Semaphore | None = None


class Belegt(RuntimeError):
    """Es laufen schon ``GLEICHZEITIG`` Einlese-Prozesse."""


def _semaphore() -> asyncio.Semaphore:
    global _sem
    if _sem is None:
        _sem = asyncio.Semaphore(GLEICHZEITIG)
    return _sem


class platz:
    """``async with platz():`` – belegt einen der Plaetze oder wirft ``Belegt``.

    Fuer einen GANZEN Upload genommen (mehrere Dateien nacheinander), damit
    zwischen zwei Dateien kein dritter Auftrag dazwischenkommt."""

    async def __aenter__(self):
        s = _semaphore()
        if s.locked():
            raise Belegt("Gerade werden schon zwei Uploads eingelesen – bitte gleich noch einmal versuchen.")
        await s.acquire()
        return self

    async def __aexit__(self, *_):
        _semaphore().release()
        return False


def _deckeln(doks: list[dict], abgelehnt: list[dict], name: str) -> list[dict]:
    """Mehr, als eine Quelle aufnehmen kann, reist nicht durch die Uebergabe."""
    from backend import muster_ablage as A
    aus, groesse = [], 0
    for d in doks:
        n = len(d.get("text") or "")
        if len(aus) >= A.MAX_DOKUMENTE_JE_QUELLE or groesse + n > A.MAX_TEXT_JE_QUELLE:
            break
        aus.append(d)
        groesse += n
    if len(aus) < len(doks):
        abgelehnt.append({"name": name, "grund": f"{len(doks) - len(aus)} weitere Dokumente übersteigen, "
                                                  "was eine Quelle aufnehmen kann – nicht übernommen."})
    return aus


# ─── Kind ───────────────────────────────────────────────────────────────────

def _grenzen_setzen(speicher: int, zeit: int) -> None:
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (speicher, speicher))
    # CPU-Deckel NEBEN der Wanduhr des Elternprozesses: stirbt der Dienst (Neustart),
    # gibt es niemanden mehr, der ``killpg`` ruft – das Kind endet dann trotzdem.
    resource.setrlimit(resource.RLIMIT_CPU, (zeit, zeit + 5))
    try:
        os.nice(10)
    except OSError:
        pass


def _kind(argv: list[str]) -> int:
    art, name, eingabe, arbeit, ergebnis, speicher, zeit = argv
    _grenzen_setzen(int(speicher), int(zeit))
    try:
        from backend import muster_einlesen as E
        if art == "gitlog":
            text = Path(eingabe).read_text(encoding="utf-8", errors="replace")
            doks, abgelehnt = E.gitlog_zerlegen(text, name) or [], []
        elif art == "ablage":
            with open(eingabe, "rb") as f:
                doks, abgelehnt = E.ablage_lesen(name, f, Path(arbeit))
        else:
            print(f"unbekannte Art {art!r}", file=sys.stderr)
            return 2
        doks = _deckeln(doks, abgelehnt, name)
        with open(ergebnis, "w", encoding="utf-8") as f:
            json.dump({"dokumente": doks, "abgelehnt": abgelehnt}, f, ensure_ascii=False)
    except MemoryError:
        return EXIT_SPEICHER
    return 0


# ─── Eltern ─────────────────────────────────────────────────────────────────

def _kopieren(quelle, ziel: Path) -> None:
    ziel.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        quelle.seek(0)
    except (AttributeError, OSError):
        pass
    fd = os.open(ziel, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        shutil.copyfileobj(quelle, f, 1024 * 1024)


async def _laufen(art: str, name: str, eingabe: Path, arbeit: Path) -> tuple[list[dict], list[dict]]:
    ergebnis = arbeit / "ergebnis.json"
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "backend.muster_einlesen_prozess",
        art, name, str(eingabe), str(arbeit / "zerlegen"), str(ergebnis),
        str(SPEICHER_BYTES), str(ZEIT_S),
        cwd=str(_WURZEL), stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        start_new_session=True)
    try:
        _, fehler = await asyncio.wait_for(proc.communicate(), timeout=ZEIT_S)
    except asyncio.TimeoutError:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await proc.wait()
        print(f"[MUSTER] Einlesen {name} nach {ZEIT_S} s abgebrochen", flush=True)
        return [], [{"name": name, "grund": f"Einlesen nach {ZEIT_S} Sekunden abgebrochen – "
                                            "die Datei ist zu aufwendig zu zerlegen."}]
    except asyncio.CancelledError:
        # Anfrage abgebrochen: der Prozess darf nicht als Waise weiterrechnen.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        raise
    rc = proc.returncode
    if rc == EXIT_SPEICHER or rc == -signal.SIGKILL or rc == -signal.SIGXCPU:
        print(f"[MUSTER] Einlesen {name} an Grenze gescheitert (rc={rc})", flush=True)
        return [], [{"name": name, "grund": "Einlesen abgebrochen – die Datei braucht mehr Speicher "
                                            "oder Rechenzeit, als erlaubt ist."}]
    if rc != 0 or not ergebnis.exists():
        rest = (fehler or b"").decode("utf-8", "replace").strip().splitlines()[-3:]
        print(f"[MUSTER] Einlesen {name} fehlgeschlagen (rc={rc}): {' | '.join(rest)}", flush=True)
        return [], [{"name": name, "grund": "Einlesen fehlgeschlagen."}]

    def _lesen():
        with open(ergebnis, encoding="utf-8") as f:
            return json.load(f)
    erg = await asyncio.to_thread(_lesen)
    return list(erg.get("dokumente") or []), list(erg.get("abgelehnt") or [])


async def ablage_lesen(name: str, quelle, arbeit: Path) -> tuple[list[dict], list[dict]]:
    """Wie ``muster_einlesen.ablage_lesen`` – aber im begrenzten Kindprozess.

    ``arbeit`` darf noch nicht existieren und wird danach immer entfernt."""
    try:
        eingabe = arbeit / "eingang"
        await asyncio.to_thread(_kopieren, quelle, eingabe)
        return await _laufen("ablage", name, eingabe, arbeit)
    finally:
        await asyncio.to_thread(shutil.rmtree, arbeit, True)


async def gitlog_zerlegen(text: str, name: str, arbeit: Path) -> list[dict]:
    """Wie ``muster_einlesen.gitlog_zerlegen`` – im begrenzten Kindprozess.

    Abgelehntes (Zeit/Speicher) kommt als ``muster_einlesen.EinlesenFehler``."""
    from backend import muster_einlesen as E

    def _schreiben():
        arbeit.mkdir(mode=0o700, parents=True, exist_ok=False)
        fd = os.open(arbeit / "eingang.log", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
    try:
        await asyncio.to_thread(_schreiben)
        doks, abgelehnt = await _laufen("gitlog", name, arbeit / "eingang.log", arbeit)
    finally:
        await asyncio.to_thread(shutil.rmtree, arbeit, True)
    if not doks and abgelehnt:
        raise E.EinlesenFehler(abgelehnt[0]["grund"])
    return doks


if __name__ == "__main__":
    sys.exit(_kind(sys.argv[1:]))
