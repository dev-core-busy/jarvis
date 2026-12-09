#!/usr/bin/env python3
"""Absichtliche Proben (root) ausfuehren UND vermerken – fuer die Serverueberwachung.

WARUM (ECHT 09.12.2026)
-----------------------
Eine Messung des Ausgangsfilters lief als root aus einer SSH-Sitzung:
``runuser -u nobody`` gegen drei interne Ziele, die scheitern MUSSTEN. Die
Ueberwachung zeigte danach „Verbindungen ohne Freigabe verworfen, UID 65534“
– ohne Hinweis, dass das gewollt war. Der Betreiber fragte „war das ein
Angriff?“, und die Antwort fand sich erst im sudo-Journal. Dieselbe Luecke wie
bei ``hand_aenderung.py``: der Verursacher fehlte, nicht die Meldung.

AUFRUF (als root; BENUTZER = die Konten, unter denen die Probe abgewiesen
werden SOLL, mit Komma getrennt)::

    python3 -I /usr/local/lib/jarvis-broker/backend/probe_vermerk.py \\
        "Grund" BENUTZER[,BENUTZER] -- BEFEHL [ARGUMENT ...]

Vor dem Befehl wird ein Eintrag (Beginn, UIDs, Grund, Urheber) geschrieben,
danach sein Ende. Der Exit-Code ist der des Befehls.

WIRKUNG IN DER UEBERWACHUNG: Verwuerfe (``nft-aus-drop``, ``nft-out-drop``)
dieser UIDs zwischen Beginn und Ende (+ ``NACHLAUF_S``) werden nicht als
Warnung, sondern als Hinweis „vermerkte Probe“ mit Grund und Urheber gefuehrt.
Sie bleiben 24 h sichtbar und stehen unveraendert im Journal.

GRENZEN (bewusst):
* Der Dienstbenutzer und root lassen sich nicht vermerken – ein abgewiesener
  Dienst ist ein Ausfall, den keine Probe wegerklaeren darf.
* Eine Probe ohne Ende (abgebrochen) gilt hoechstens ``MAX_DAUER_S``.
* Wie bei ``hand_aenderung``: root kann das Register schreiben. Die
  Ueberwachung liest es nur, wenn es root-eigen und fremd unbeschreibbar ist.

Nur Standardbibliothek, laeuft mit dem System-Python aus der Broker-Kopie.
"""

from __future__ import annotations

import fcntl
import json
import os
import pwd
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

# Testwurzel wie hand_aenderung.py
W = os.environ.get("JARVIS_AIDE_WURZEL", "")

# Neben hand.json: AIDE nimmt den Ordner aus, die Ueberwachung darf ihn lesen
REGISTER = "/var/lib/jarvis-aide/proben.json"
SPERRE = "/var/lib/jarvis-aide/.proben.sperre"
MAX_DAUER_S = 15 * 60       # laenger zaehlt keine Probe, auch ohne Ende
NACHLAUF_S = 10             # SYN-Wiederholungen nach dem Ende des Befehls
MAX_ALTER_S = 2 * 86400     # aeltere Eintraege fallen beim Schreiben weg
MAX_EINTRAEGE = 200
DIENSTBENUTZER = "jarvis"


def _p(pfad: str) -> Path:
    return Path(W + pfad) if W else Path(pfad)


def _einzeilig(text, n: int) -> str:
    return re.sub(r"\s+", " ", "".join(c if c.isprintable() else " " for c in str(text or ""))).strip()[:n]


@contextmanager
def _sperre():
    _p(SPERRE).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(_p(SPERRE), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def lesen(pfad: Path | None = None) -> list[dict]:
    """Eintraege des Registers – leer, wenn es fehlt, kaputt oder nicht
    root-eigen bzw. fremd beschreibbar ist (sonst erklaerte jeder Benutzer
    seine eigenen Verwuerfe weg)."""
    pfad = pfad or _p(REGISTER)
    try:
        st = os.lstat(pfad)
        if not W and (st.st_uid != 0 or st.st_mode & 0o022):
            return []
        if not os.path.isfile(pfad) or os.path.islink(pfad):
            return []
        d = json.loads(Path(pfad).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [e for e in d if isinstance(e, dict)] if isinstance(d, list) else []


def _schreiben(eintraege: list[dict]) -> None:
    ziel = _p(REGISTER)
    tmp = ziel.with_name(ziel.name + ".tmp.%d" % os.getpid())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(eintraege, f, ensure_ascii=False, indent=1)
    os.replace(tmp, ziel)


def beginnen(grund: str, uids: list[int], wer: str, jetzt: float | None = None) -> str:
    """Eintrag anlegen, Rueckgabe: seine Kennung."""
    jetzt = time.time() if jetzt is None else jetzt
    kennung = "%d-%d" % (int(jetzt * 1000), os.getpid())
    with _sperre():
        alt = [e for e in lesen() if jetzt - float(e.get("beginn") or 0) <= MAX_ALTER_S]
        alt.append({"id": kennung, "beginn": jetzt, "ende": None, "uids": sorted(set(uids)),
                    "grund": _einzeilig(grund, 160), "wer": _einzeilig(wer, 120)})
        _schreiben(alt[-MAX_EINTRAEGE:])
    return kennung


def beenden(kennung: str, jetzt: float | None = None) -> None:
    jetzt = time.time() if jetzt is None else jetzt
    with _sperre():
        d = lesen()
        for e in d:
            if e.get("id") == kennung:
                e["ende"] = jetzt
        _schreiben(d)


def zutreffend(eintraege: list[dict], uid: str, zeit: float) -> dict | None:
    """Der Probe-Eintrag, der einen Verwurf von ``uid`` zur ``zeit`` erklaert."""
    for e in reversed(eintraege):
        try:
            beginn = float(e.get("beginn") or 0)
            ende = float(e["ende"]) if e.get("ende") is not None else beginn + MAX_DAUER_S
            uids = {str(int(u)) for u in e.get("uids") or []}
        except (TypeError, ValueError):
            continue
        ende = min(ende, beginn + MAX_DAUER_S) + NACHLAUF_S
        if beginn and uid in uids and beginn - 1 <= zeit <= ende:
            return e
    return None


def _wer() -> str:
    konto = os.environ.get("SUDO_USER") or "root"
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import herkunft  # type: ignore
        return (konto + " " + herkunft.kurz(herkunft.prozess())).strip()
    except Exception:  # noqa: BLE001 - ohne Herkunft lieber das Konto als kein Vermerk
        return konto


def _uids(text: str) -> list[int]:
    """Benutzernamen oder Zahlen -> UIDs; root und Dienstbenutzer verboten."""
    aus = []
    for teil in [t.strip() for t in text.split(",") if t.strip()]:
        uid = int(teil) if teil.isdigit() else pwd.getpwnam(teil).pw_uid
        aus.append(uid)
    verboten = {0}
    try:
        verboten.add(pwd.getpwnam(DIENSTBENUTZER).pw_uid)
    except KeyError:
        pass
    if not aus or set(aus) & verboten:
        raise ValueError("root und der Dienstbenutzer lassen sich nicht als Probe vermerken")
    return aus


def main(argv: list[str]) -> int:
    a = argv[1:]
    if "--" not in a or a.index("--") != 2 or a[-1] == "--":
        print('Aufruf: probe_vermerk.py "Grund" BENUTZER[,BENUTZER] -- BEFEHL [ARGUMENT ...]', file=sys.stderr)
        return 2
    grund, befehl = _einzeilig(a[0], 160), a[3:]
    if len(grund) < 8:
        print("Grund (mindestens 8 Zeichen) angeben", file=sys.stderr)
        return 2
    try:
        uids = _uids(a[1])
    except (KeyError, ValueError) as ex:
        print("Benutzer: %s" % ex, file=sys.stderr)
        return 2
    if not W and os.geteuid() != 0:
        print("Nur als root", file=sys.stderr)
        return 2
    wer = _wer()
    try:
        kennung = beginnen(grund, uids, wer)
    except OSError as ex:
        print("NICHT VERMERKT, Probe nicht gestartet: %s" % ex, file=sys.stderr)
        return 3
    zeile = "Probe vermerkt: %s – UID %s (%s)" % (grund, ",".join(map(str, uids)), wer)
    print(zeile, file=sys.stderr)
    if not W:
        subprocess.run(["logger", "-t", "jarvis-probe", "-p", "daemon.notice", "--", zeile], check=False, timeout=10)
    try:
        rc = subprocess.run(befehl, check=False).returncode
    except OSError as ex:
        print("Befehl nicht ausfuehrbar: %s" % ex, file=sys.stderr)
        rc = 127
    finally:
        try:
            beenden(kennung)
        except OSError as ex:
            print("Ende nicht vermerkt (gilt hoechstens %d min): %s" % (MAX_DAUER_S // 60, ex), file=sys.stderr)
    return rc if rc >= 0 else 128 - rc


if __name__ == "__main__":
    sys.exit(main(sys.argv))
