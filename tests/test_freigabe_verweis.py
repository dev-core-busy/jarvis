#!/usr/bin/env python3
"""Waechter: der Freigabe-Schluessel bleibt auf der Datenplatte (2026-12-06).

Befund: Auf ECHT (Haertung D4) ist ``/etc/jarvis/broker-freigabe.key`` ein Verweis
auf ``/srv/jarvis/schluessel/broker-freigabe.key``. ``freigabe._schreibe_privat_roh``
ersetzte beim Neueinrichten des Freigabe-Codes per ``os.replace`` den PFAD selbst –
der Verweis wurde still zu einer Datei auf der Systemplatte.

Zusagen, gemessen am ECHTEN Modul ueber die oeffentlichen Wege ``einrichten`` und
``uebernehmen`` (Schluesselpfad in einem Wegwerf-Verzeichnis):
  1. ohne Verweis: Datei wie bisher (0600) – Positivkontrolle des Aufbaus;
  2. mit Verweis: der Verweis BLEIBT, der Schluessel steht am Ziel, 0600, gueltig;
  3. ein zweites Einrichten laesst den Verweis ebenfalls stehen (der gemeldete Fall);
  4. ``uebernehmen`` ebenso;
  5. Verweis auf ein noch nicht vorhandenes Ziel: angelegt am Ziel;
  6. fehlt der Ordner des Ziels (Datenplatte nicht eingehaengt): Fehler, und es
     entsteht KEIN Ordner und keine Datei auf der "Systemplatte";
  7. umbenannt wird INNERHALB des Zielordners: /etc/jarvis und /srv/jarvis liegen
     auf verschiedenen Platten, ein os.replace dazwischen scheitert mit EXDEV. Im
     Test liegt alles auf einem Dateisystem – gemessen wird deshalb der Aufruf.

Pruefling umlenkbar fuer die Gegenprobe: JARVIS_PRUEFLING_FREIGABE.

    python3 tests/test_freigabe_verweis.py
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import base64
import importlib.util
import os
import secrets
import shutil
import stat
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRUEFLING = Path(os.environ.get("JARVIS_PRUEFLING_FREIGABE", ROOT / "backend" / "broker" / "freigabe.py"))
ok = fail = 0


def check(name, cond, detail=""):
    global ok, fail
    if cond:
        ok += 1
        print("  OK   %s" % name)
    else:
        fail += 1
        print("  FAIL %s%s" % (name, (" – %s" % (detail,)) if detail else ""))


def abbruch(grund):
    print("ABBRUCH: " + grund)
    sys.exit(2)


def laden(schluessel: Path, zustand: Path):
    """Frisches Modul je Fall – SCHLUESSEL/ZUSTAND werden beim Import gelesen."""
    os.environ["JARVIS_BROKER_FREIGABE_KEY"] = str(schluessel)
    os.environ["JARVIS_BROKER_FREIGABE_STATE"] = str(zustand)
    spec = importlib.util.spec_from_file_location("freigabe_pruefling", PRUEFLING)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    for name in ("einrichten", "uebernehmen", "eingerichtet"):
        if not callable(getattr(m, name, None)):
            abbruch("freigabe.%s fehlt" % name)
    return m


def modus(p: Path) -> int:
    return stat.S_IMODE(os.stat(p).st_mode)


if not PRUEFLING.is_file():
    abbruch("Pruefling fehlt: %s" % PRUEFLING)
TMP = Path(tempfile.mkdtemp(prefix="freigabe_verweis_"))
try:
    etc = TMP / "etc"           # steht fuer /etc/jarvis (Systemplatte)
    daten = TMP / "schluessel"  # steht fuer /srv/jarvis/schluessel (Datenplatte)
    etc.mkdir()
    daten.mkdir()
    zustand = etc / "broker-freigabe.state"

    print("\n1 – ohne Verweis (Positivkontrolle)")
    datei = etc / "plain.key"
    m = laden(datei, zustand)
    m.einrichten()
    check("Datei angelegt, 0600, gueltig",
          datei.is_file() and not datei.is_symlink() and modus(datei) == 0o600 and m.eingerichtet(),
          (datei.exists(), oct(modus(datei)) if datei.exists() else None))

    print("\n2 – mit Verweis")
    ziel = daten / "broker-freigabe.key"
    ziel.write_text("ALT\n")
    os.chmod(ziel, 0o600)
    link = etc / "broker-freigabe.key"
    link.symlink_to(ziel)
    m = laden(link, zustand)
    umbenannt = []
    echt_replace = os.replace

    def mitschreiben(a, b, *args, **kw):
        umbenannt.append((Path(a), Path(b)))
        return echt_replace(a, b, *args, **kw)

    os.replace = mitschreiben
    try:
        m.einrichten()
    finally:
        os.replace = echt_replace
    inhalt = ziel.read_text().strip()
    check("Verweis bleibt ein Verweis", link.is_symlink(), "Pfad ist jetzt eine Datei" if link.exists() else "fehlt")
    check("… und zeigt weiter auf die Datenplatte",
          link.is_symlink() and Path(os.path.realpath(link)) == ziel.resolve(), os.path.realpath(link))
    check("Schluessel steht am Ziel (neu, nicht ALT)", inhalt not in ("", "ALT"), inhalt[:8])
    check("Ziel 0600", modus(ziel) == 0o600, oct(modus(ziel)))
    check("eingerichtet() liest ihn ueber den Verweis", m.eingerichtet())
    schluessel_umb = [(a, b) for a, b in umbenannt if b.name == ziel.name]
    check("Positivkontrolle: das Umbenennen des Schluessels wurde beobachtet", bool(schluessel_umb), umbenannt)
    check("umbenannt innerhalb des Zielordners (kein EXDEV zwischen zwei Platten)",
          bool(schluessel_umb) and all(a.parent.resolve() == ziel.parent.resolve() == b.parent.resolve()
                                       for a, b in schluessel_umb), schluessel_umb)
    check("keine Hilfsdatei liegen geblieben",
          not list(etc.glob("*.tmp")) and not list(daten.glob("*.tmp")),
          [p.name for p in list(etc.glob("*.tmp")) + list(daten.glob("*.tmp"))])

    print("\n3 – erneutes Einrichten (der gemeldete Fall)")
    vorher = ziel.read_text()
    m.einrichten()
    check("Verweis bleibt nach dem zweiten Einrichten", link.is_symlink())
    check("… und der neue Schluessel steht am Ziel", ziel.read_text() != vorher)

    print("\n4 – uebernehmen()")
    b32 = base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")
    try:
        m.uebernehmen(b32)
        fehler = None
    except Exception as e:  # noqa: BLE001
        fehler = e
    check("uebernehmen laeuft durch", fehler is None, fehler)
    check("Verweis bleibt, Schluessel am Ziel",
          link.is_symlink() and b32 in ziel.read_text().replace("=", ""), ziel.read_text()[:12])

    print("\n5 – Verweis auf ein noch nicht vorhandenes Ziel")
    ziel2 = daten / "neu.key"
    link2 = etc / "neu.key"
    link2.symlink_to(ziel2)
    m = laden(link2, zustand)
    m.einrichten()
    check("Ziel angelegt, Verweis bleibt, 0600",
          ziel2.is_file() and link2.is_symlink() and modus(ziel2) == 0o600 and m.eingerichtet(),
          (ziel2.exists(), link2.is_symlink()))

    print("\n6 – Ordner des Ziels fehlt (Datenplatte nicht eingehaengt)")
    weg = TMP / "nicht-eingehaengt" / "schluessel"
    link3 = etc / "weg.key"
    link3.symlink_to(weg / "broker-freigabe.key")
    m = laden(link3, zustand)
    try:
        m.einrichten()
        geworfen = False
    except OSError:
        geworfen = True
    check("Fehler statt stillem Ausweichen", geworfen)
    check("kein Ordner auf der 'Systemplatte' angelegt", not (TMP / "nicht-eingehaengt").exists())
    check("Verweis bleibt unangetastet", link3.is_symlink())
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print("\n%d OK, %d FAIL" % (ok, fail))
sys.exit(1 if fail else 0)
