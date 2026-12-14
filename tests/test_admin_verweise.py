#!/usr/bin/env python3
"""Waechter Befund Mythos 5.2 Q3 (2026-12-14): die Root-Konsole
``jarvis-broker-admin totp-aus|totp-uebernehmen|totp-zeigen`` folgt in ``data/``
keinem Verweis mehr.

Vorher: ``admin._auth_state_schreiben`` oeffnete ``auth_state.json.tmp`` mit
O_CREAT|O_TRUNC am Pfad und rief ``os.chown`` am Pfad – ein Verweis dort liess
root ein beliebiges Ziel mit JSON ueberschreiben und dem Dienstkonto
uebergeben. ``auth_state_sperre.Sperre`` oeffnete ``auth_state.json.lock`` ohne
O_NOFOLLOW und uebergab per ``fchown`` auch eine VORHANDENE Datei (trifft auch
``totp-zeigen``).

Gemessen wird die WIRKUNG mit den echten Funktionen in einem Sandkasten. Ohne
root: ``os.geteuid`` wird fuer den root-Zweig der Sperre auf 0 gestellt, und
``os.fchown`` zeichnet nur auf (ein echter Eigentuemerwechsel braeuchte root –
gemessen wird, OB und WORAN uebergeben wird).

    python3 tests/test_admin_verweise.py     Exit 0 gruen, 1 rot, 2 nicht gelaufen
Gegenprobe: tests/gegen_admin_verweise.py
"""
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import threading
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(os.environ.get("JARVIS_PRUEF_WURZEL") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(ROOT))

ok = 0
fehler = []


def pruefe(text, bedingung):
    global ok
    if bedingung:
        ok += 1
        print(f"  OK   {text}")
    else:
        fehler.append(text)
        print(f"  FAIL {text}")


def abbruch(text):
    print(f"ABBRUCH: {text}", file=sys.stderr)
    sys.exit(2)


try:
    from backend.broker import admin as ADMIN
    from backend import auth_state_sperre as SP
except Exception as e:  # noqa: BLE001
    abbruch(f"Module nicht ladbar: {e!r}")

if not hasattr(os, "O_PATH") or SP.fcntl is None:
    abbruch("kein Linux (O_PATH/fcntl fehlen)")

TMP = Path(tempfile.mkdtemp(prefix="admin_verweise_"))
DATA = TMP / "data"
DRAUSSEN = TMP / "draussen"
ZIEL_INHALT = "geheim: nicht anfassen\n"


def neu_aufbauen():
    shutil.rmtree(DATA, ignore_errors=True)
    shutil.rmtree(DRAUSSEN, ignore_errors=True)
    DATA.mkdir()
    DRAUSSEN.mkdir()
    datei = DATA / "auth_state.json"
    datei.write_text(json.dumps({"users": {"a": {"totp_enabled": True}}}))
    os.chmod(datei, 0o640)
    ziel = DRAUSSEN / "ziel"
    ziel.write_text(ZIEL_INHALT)
    os.chmod(ziel, 0o600)
    return datei, ziel


def unberuehrt(ziel):
    try:
        return ziel.read_text() == ZIEL_INHALT and stat.S_IMODE(os.stat(ziel).st_mode) == 0o600
    except OSError:
        return False


# Aufzeichnung statt echtem fchown (ohne root ginge nur der eigene Eigentuemer).
uebergaben = []
_echt_fchown = os.fchown


def _fchown_aufzeichnen(fd, uid, gid):
    try:
        uebergaben.append(os.readlink(f"/proc/self/fd/{fd}"))
    except OSError:
        uebergaben.append(f"fd{fd}")
    _echt_fchown(fd, uid, gid)


def mit_sperre_als_root(datei):
    """Sperre im root-Zweig nehmen; liefert (Meldungstext, Ausnahme)."""
    _echt_uid = os.geteuid
    os.geteuid = lambda: 0
    puffer = io.StringIO()
    try:
        with redirect_stdout(puffer):
            with SP.Sperre(lambda: datei):
                pass
        return puffer.getvalue(), None
    except Exception as e:  # noqa: BLE001
        return puffer.getvalue(), e
    finally:
        os.geteuid = _echt_uid


os.fchown = _fchown_aufzeichnen
try:
    # ── [0] Positivkontrolle ────────────────────────────────────────────────
    print("[0] Positivkontrolle: der gewoehnliche Weg funktioniert")
    datei, ziel = neu_aufbauen()
    try:
        daten = ADMIN._auth_state_lesen(datei)
        daten["users"]["a"]["totp_enabled"] = False
        ADMIN._auth_state_schreiben(datei, daten)
        gelesen = json.loads(datei.read_text())
    except Exception as e:  # noqa: BLE001
        abbruch(f"gewoehnliches Lesen/Schreiben scheitert: {e!r}")
    if gelesen["users"]["a"]["totp_enabled"] is not False:
        abbruch("Schreiben hat keine Wirkung – Messaufbau misst nichts")
    pruefe("Inhalt geschrieben", True)
    pruefe("Rechte der Datei erhalten (0640)", stat.S_IMODE(os.stat(datei).st_mode) == 0o640)
    pruefe("keine Hilfsdatei zurueckgeblieben",
           sorted(p.name for p in DATA.iterdir()) == ["auth_state.json"])
    uebergaben.clear()
    text, fehl = mit_sperre_als_root(datei)
    if fehl is not None or "nicht nutzbar" in text:
        abbruch(f"Sperre im root-Zweig geht schon ohne Verweis nicht: {fehl!r} {text!r}")
    pruefe("Sperre (root): neu angelegte Sperrdatei wird dem Eigentuemer uebergeben",
           len(uebergaben) == 1 and uebergaben[0].endswith("auth_state.json.lock"))
    uebergaben.clear()
    mit_sperre_als_root(datei)
    pruefe("Sperre (root): VORHANDENE Sperrdatei wird nicht noch einmal uebergeben",
           uebergaben == [])

    # ── [1] Verweis an der alten Hilfsdatei .tmp ─────────────────────────────
    print("[1] Verweis auth_state.json.tmp -> fremde Datei")
    datei, ziel = neu_aufbauen()
    os.symlink(ziel, DATA / "auth_state.json.tmp")
    uebergaben.clear()
    try:
        ADMIN._auth_state_schreiben(datei, {"users": {}})
    except Exception:  # noqa: BLE001
        pass
    pruefe("Ziel des Verweises unveraendert (Inhalt und Rechte)", unberuehrt(ziel))
    pruefe("kein Eigentuemerwechsel am Ziel", not any(u == str(ziel) for u in uebergaben))
    pruefe("auth_state.json trotzdem geschrieben",
           json.loads(datei.read_text()) == {"users": {}})

    # ── [2] auth_state.json selbst ist ein Verweis ───────────────────────────
    print("[2] auth_state.json ist ein Verweis")
    datei, ziel = neu_aufbauen()
    datei.unlink()
    ziel.write_text(json.dumps({"users": {}}))
    ZIEL_JSON = ziel.read_text()
    os.symlink(ziel, datei)
    try:
        ADMIN._auth_state_lesen(datei)
        gelesen_ok = True
    except Exception:  # noqa: BLE001
        gelesen_ok = False
    pruefe("Lesen ueber den Verweis abgelehnt", not gelesen_ok)
    uebergaben.clear()
    try:
        ADMIN._auth_state_schreiben(datei, {"users": {"x": {}}})
        geschrieben = True
    except Exception:  # noqa: BLE001
        geschrieben = False
    pruefe("Schreiben ueber den Verweis abgelehnt", not geschrieben)
    pruefe("Ziel unveraendert", ziel.read_text() == ZIEL_JSON)
    pruefe("Verweis nicht ersetzt", datei.is_symlink())

    # ── [3] ein Ordner im Pfad ist ein Verweis ───────────────────────────────
    print("[3] data/ ist ein Verweis auf einen fremden Ordner")
    datei, ziel = neu_aufbauen()
    fremd = TMP / "fremd"
    shutil.rmtree(fremd, ignore_errors=True)
    shutil.move(str(DATA), str(fremd))
    os.symlink(fremd, DATA)
    try:
        ADMIN._auth_state_schreiben(datei, {"users": {}})
        geschrieben = True
    except Exception:  # noqa: BLE001
        geschrieben = False
    pruefe("Schreiben durch einen Ordner-Verweis abgelehnt", not geschrieben)
    uebergaben.clear()
    text, _ = mit_sperre_als_root(datei)
    pruefe("Sperre (root) legt durch einen Ordner-Verweis nichts an",
           not (fremd / "auth_state.json.lock").exists())
    pruefe("... und uebergibt nichts", uebergaben == [])
    os.unlink(DATA)
    shutil.rmtree(fremd, ignore_errors=True)

    # ── [4] Sperrdatei ist ein Verweis ───────────────────────────────────────
    print("[4] auth_state.json.lock -> fremde Datei (trifft auch totp-zeigen)")
    datei, ziel = neu_aufbauen()
    os.symlink(ziel, DATA / "auth_state.json.lock")
    uebergaben.clear()
    text, fehl = mit_sperre_als_root(datei)
    pruefe("Ziel der Sperrdatei wird NICHT uebergeben", not any(u == str(ziel) for u in uebergaben))
    pruefe("Ziel unveraendert", unberuehrt(ziel))
    pruefe("Verweis faellt laut auf die Thread-Sperre zurueck (kein Absturz)",
           fehl is None and "nicht nutzbar" in text)

    # ── [5] Sperrdatei ist eine benannte Pipe ────────────────────────────────
    print("[5] auth_state.json.lock ist eine benannte Pipe")
    datei, ziel = neu_aufbauen()
    os.mkfifo(DATA / "auth_state.json.lock")
    ergebnis = []
    t = threading.Thread(target=lambda: ergebnis.append(mit_sperre_als_root(datei)), daemon=True)
    t.start()
    t.join(5)
    pruefe("kein Haengen an einer Pipe", not t.is_alive())
    pruefe("Pipe wird nicht als Sperre genommen",
           bool(ergebnis) and "nicht nutzbar" in ergebnis[0][0])
finally:
    os.fchown = _echt_fchown
    shutil.rmtree(TMP, ignore_errors=True)

print(f"\n{ok} ok, {len(fehler)} Fehler")
for z in fehler:
    print(f"  FAIL: {z}")
sys.exit(1 if fehler else 0)
