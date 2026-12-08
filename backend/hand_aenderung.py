#!/usr/bin/env python3
"""Eingriffe von Hand (root) ausfuehren UND vermerken – fuer den AIDE-Abgleich.

WARUM (DEV 03.12.2026)
----------------------
Von acht Eintraegen einer naechtlichen AIDE-Mail stammten vier aus Eingriffen,
die jemand als root von Hand gemacht hatte (``/etc/default/grub`` per sed,
``ausgang.conf`` per Skript, eine Sicherung unter /root). Auf ECHT dasselbe mit
einem abgeschalteten Dienst. Nirgends stand, WER das WARUM getan hat – der
Abgleich konnte es nicht zuordnen, und am naechsten Tag musste jemand suchen.

AUFRUF (als root; PFAD = Datei, Link oder Verzeichnis, das sich aendern wird)::

    python3 -I /usr/local/lib/jarvis-broker/backend/hand_aenderung.py \\
        "Grund" PFAD [PFAD ...] -- BEFEHL [ARGUMENT ...]

Vor und nach dem Befehl wird der Zustand der Pfade festgehalten (Pruefsumme,
Rechte, Eigentuemer, Linkziel) und jeder UEBERGANG vermerkt, wie in
``eigene_dateien``: ein fremder Eingriff dazwischen reisst die Kette ab und
bleibt ein Befund. Der Exit-Code ist der des Befehls.

WIRKUNG IM ABGLEICH: der Eintrag bleibt OFFEN (Durchsicht, keine automatische
Uebernahme) und traegt Zeit, Urheber und Grund. Auf einem Entwicklungsserver
loest er keine Mail aus; in Produktion geht die Mail hinaus, mit dem Grund
darin. Dateien aus ``IMMER_MELDEN`` (Konten, sudo, SSH, AIDE, Broker) werden
ueberall gemailt: wer etwas vermerkt, soll damit keinen Zugang und nicht die
Pruefung selbst still veraendern koennen.

GRENZE: wie bei ``eigene_dateien`` – root kann auch dieses Register schreiben.
Aendert waehrend des Befehls ein anderer Prozess denselben Pfad, gilt das als
Teil des Eingriffs; deshalb nur die Pfade nennen, um die es geht.

Nur Standardbibliothek, laeuft mit dem System-Python aus der Broker-Kopie.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

# Testwurzel wie aide_abgleich.py und eigene_dateien.py
W = os.environ.get("JARVIS_AIDE_WURZEL", "")

ZUSTAND_DIR = "/var/lib/jarvis-aide"
REGISTER = ZUSTAND_DIR + "/hand.json"
SPERRE = ZUSTAND_DIR + "/.hand.sperre"
MAX_JE_PFAD = 100
MAX_ALTER_S = 120 * 86400
MAX_DATEIEN = 5000

# Auch mit Vermerk immer per Mail: Zugang zum Server und die Pruefung selbst
IMMER_MELDEN = re.compile(
    r"^/etc/(?:passwd|shadow|group|gshadow|subuid|subgid)-?$"
    r"|^/etc/(?:sudoers(?:\.d)?|ssh|pam\.d|security|aide|audit|cron[^/]*|ld\.so[^/]*)(?:/|$)"
    r"|^/(?:root|home/[^/]+)/\.ssh(?:/|$)"
    r"|^/etc/jarvis/(?:broker|allowed_signers|geheimnis)"
    r"|^/etc/default/aide$|^/etc/(?:aliases|postfix(?:/|$))"
    # Einheiten der Pruefungen und Schutzdienste, auch ihr Startverweis
    r"|^/etc/systemd/.*/(?:dailyaidecheck|auditd|apparmor|nftables|sshd?"
    r"|jarvis-(?:broker|ueberwachung|ausgang|egress|firewall)|ausgangsfilter)[.@]"
    r"|^/usr/local/lib/jarvis-broker(?:/|$)|^/var/lib/(?:aide|jarvis-)")


def _p(pfad: str) -> Path:
    return Path(W + pfad) if W else Path(pfad)


def zustand(pfad: str) -> list | None:
    """[Art, Inhalt, Rechte, uid, gid] – None, wenn es den Pfad nicht gibt."""
    p = _p(pfad)
    try:
        st = os.lstat(p)
        if stat.S_ISLNK(st.st_mode):
            art, inhalt = "l", os.readlink(p)
        elif stat.S_ISREG(st.st_mode):
            h = hashlib.sha256()
            with open(p, "rb") as f:
                for block in iter(lambda: f.read(1 << 20), b""):
                    h.update(block)
            art, inhalt = "f", h.hexdigest()
        elif stat.S_ISDIR(st.st_mode):
            art, inhalt = "d", ""
        else:
            art, inhalt = "?", ""
    except OSError:
        return None
    return [art, inhalt, stat.S_IMODE(st.st_mode), st.st_uid, st.st_gid]


def aufnehmen(pfade: list[str]) -> dict:
    """Zustand der Pfade, Verzeichnisse samt Inhalt (Links wird nicht gefolgt)."""
    aus: dict = {}
    for pfad in pfade:
        aus[pfad] = zustand(pfad)
        if aus[pfad] and aus[pfad][0] == "d":
            for ordner, unter, dateien in os.walk(_p(pfad)):
                for name in unter + dateien:
                    voll = os.path.join(ordner, name)
                    s = voll[len(W):] if W else voll
                    aus[s] = zustand(s)
                    if len(aus) > MAX_DATEIEN:
                        raise ValueError("mehr als %d Dateien – bitte genauere Pfade nennen" % MAX_DATEIEN)
    return aus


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


def _einzeilig(text, n: int) -> str:
    return re.sub(r"\s+", " ", "".join(c if c.isprintable() else " " for c in str(text or ""))).strip()[:n]


def vermerken(vorher: dict, nachher: dict, grund: str, wer: str) -> list[str]:
    """Jeden geaenderten Pfad aufnehmen; Rueckgabe: die Pfade."""
    geaendert = sorted(p for p in set(vorher) | set(nachher) if vorher.get(p) != nachher.get(p))
    if not geaendert:
        return []
    jetzt = time.time()
    with _sperre():
        d = lesen()
        for p in geaendert:
            liste = [u for u in d.get(p, []) if isinstance(u, dict) and jetzt - float(u.get("zeit") or 0) <= MAX_ALTER_S]
            liste.append({"vorher": vorher.get(p), "nachher": nachher.get(p), "zeit": jetzt,
                          "grund": _einzeilig(grund, 160), "wer": _einzeilig(wer, 120)})
            d[p] = liste[-MAX_JE_PFAD:]
        ziel = _p(REGISTER)
        tmp = ziel.with_name(ziel.name + ".tmp.%d" % os.getpid())
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1, sort_keys=True)
        os.replace(tmp, ziel)
    return geaendert


def vermerk(pfad: str, art: str, alt: str | None, neu: str | None, rechte: bool,
            seit: float, andere: list) -> dict | None:
    """Der Vermerk, der die gemeldete Aenderung traegt – oder None.

    ``alt``/``neu``: Pruefsummen laut AIDE-Bericht (nur bei geaendertem Inhalt),
    ``rechte``: der Bericht meldet Rechte, Eigentuemer oder Linkziel,
    ``seit``: Zeitpunkt des Vergleichsstands, ``andere``: Uebergaenge
    ``(vorher, nachher)`` des Brokers an derselben Datei (eigene_dateien)."""
    eigene = [u for u in lesen().get(pfad, []) if isinstance(u, dict) and float(u.get("zeit") or 0) > seit]
    if not eigene:
        return None
    letzter, ist = eigene[-1], zustand(pfad)
    if art == "entfernt":
        return letzter if ist is None and letzter.get("nachher") is None else None
    if ist is None:
        return None
    if art == "neu" or rechte or not (alt and neu):
        # Kein Vergleich ueber den Bericht moeglich: der Pfad muss noch GENAU
        # so dastehen, wie der letzte Eingriff ihn hinterlassen hat, und die
        # Eingriffe muessen aneinander anschliessen.
        if letzter.get("nachher") != ist or (art == "neu" and eigene[0].get("vorher") is not None):
            return None
        if any(a.get("nachher") != b.get("vorher") for a, b in zip(eigene, eigene[1:])):
            return None
        if not (alt and neu):
            return letzter
    def inhalt(z):
        return z[1] if isinstance(z, list) and len(z) == 5 and z[0] == "f" else None
    kanten: dict = {}
    for a, b in [(inhalt(u.get("vorher")), inhalt(u.get("nachher"))) for u in eigene] + list(andere):
        kanten.setdefault(a, set()).add(b)
    gesehen, offen = {alt}, [alt]
    while offen:
        for weiter in kanten.get(offen.pop(), ()):
            if weiter == neu:
                return letzter
            if weiter is not None and weiter not in gesehen:
                gesehen.add(weiter)
                offen.append(weiter)
    return None


def _wer() -> str:
    konto = os.environ.get("SUDO_USER") or "root"
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import herkunft  # type: ignore
        return (konto + " " + herkunft.kurz(herkunft.prozess())).strip()
    except Exception:  # noqa: BLE001 - ohne Herkunft lieber das Konto als kein Vermerk
        return konto


def main(argv: list[str]) -> int:
    a = argv[1:]
    if "--" not in a or a.index("--") < 2 or a[-1] == "--":
        print('Aufruf: hand_aenderung.py "Grund" PFAD [PFAD ...] -- BEFEHL [ARGUMENT ...]', file=sys.stderr)
        return 2
    i = a.index("--")
    grund, pfade, befehl = _einzeilig(a[0], 160), [os.path.normpath(p) for p in a[1:i]], a[i + 1:]
    if len(grund) < 8 or any(not p.startswith("/") or p == "/" for p in pfade):
        print("Grund (mindestens 8 Zeichen) und absolute Pfade angeben", file=sys.stderr)
        return 2
    if not W and os.geteuid() != 0:
        print("Nur als root", file=sys.stderr)
        return 2
    try:
        vorher = aufnehmen(pfade)
    except ValueError as ex:
        print(ex, file=sys.stderr)
        return 2
    try:
        rc = subprocess.run(befehl, check=False).returncode
    except OSError as ex:
        print("Befehl nicht ausfuehrbar: %s" % ex, file=sys.stderr)
        return 127
    # Auch nach einem gescheiterten Befehl: was er geaendert hat, gehoert vermerkt
    wer = _wer()
    try:
        geaendert = vermerken(vorher, aufnehmen(pfade), grund, wer)
    except (OSError, ValueError) as ex:
        print("NICHT VERMERKT: %s" % ex, file=sys.stderr)
        return rc or 3
    zeile = "Eingriff von Hand vermerkt: %s – %s (%s)" % (grund, ", ".join(geaendert[:10]) or "nichts geaendert", wer)
    print(zeile, file=sys.stderr)
    if not W and geaendert:
        subprocess.run(["logger", "-t", "jarvis-aide", "-p", "daemon.notice", "--", zeile], check=False, timeout=10)
    return rc if rc >= 0 else 128 - rc


if __name__ == "__main__":
    sys.exit(main(sys.argv))
