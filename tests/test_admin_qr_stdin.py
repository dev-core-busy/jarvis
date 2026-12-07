#!/usr/bin/env python3
"""Waechter: jarvis-broker-admin gibt den Schluessel nie als Programmargument weiter (2026-12-07).

Befund: ``totp-einrichten`` und ``totp-zeigen`` riefen ``qrencode -t ANSIUTF8 <uri>`` –
die otpauth-URI traegt den Schluessel im Klartext (``secret=…``). auditd protokolliert
Programmaufrufe samt Argumenten (Haertung), und ``/proc/<pid>/cmdline`` ist fuer jeden
lokalen Prozess lesbar: der Freigabe-Schluessel stand nach jedem Aufruf im
Audit-Protokoll.

Gemessen am ECHTEN Modul ueber beide Befehle, mit einer qrencode-Attrappe vorn im
PATH, die ihre Argumente und ihre Standardeingabe in eine Datei schreibt:
  0. Positivkontrolle: die Attrappe wurde je Befehl wirklich aufgerufen, und der
     Schluessel ist bekannt (sonst ist "kommt nicht vor" trivial wahr) – Exit 2;
  1. kein Argument enthaelt den Schluessel (auch nicht gekuerzt/kleingeschrieben);
  2. die URI mit dem Schluessel kommt ueber STDIN an (der QR-Code zeigt weiter
     dasselbe).

Pruefling umlenkbar fuer die Gegenprobe: JARVIS_PRUEFLING_ADMIN (Kopie von
backend/broker/admin.py; importiert wird sie im Paket ``backend.broker``).

    python3 tests/test_admin_qr_stdin.py
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRUEFLING = Path(os.environ.get("JARVIS_PRUEFLING_ADMIN", ROOT / "backend" / "broker" / "admin.py"))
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


if not PRUEFLING.is_file():
    abbruch("Pruefling fehlt: %s" % PRUEFLING)

TMP = Path(tempfile.mkdtemp(prefix="admin_qr_stdin_"))
try:
    bin_ = TMP / "bin"
    bin_.mkdir()
    spur = TMP / "spur"
    attrappe = bin_ / "qrencode"
    # Attrappe: je Aufruf eine Zeile {"argv": [...], "stdin": "..."}
    attrappe.write_text(
        "#!%s\nimport json, sys\n"
        "with open(%r, 'a') as f:\n"
        "    f.write(json.dumps({'argv': sys.argv[1:], 'stdin': sys.stdin.read()}) + '\\n')\n"
        % (sys.executable, str(spur)))
    attrappe.chmod(0o755)

    etc = TMP / "etc"
    etc.mkdir()
    daten = TMP / "opt" / "data"
    daten.mkdir(parents=True)
    os.environ.update(
        PATH=str(bin_) + os.pathsep + os.environ.get("PATH", ""),
        JARVIS_BROKER_FREIGABE_KEY=str(etc / "broker-freigabe.key"),
        JARVIS_BROKER_FREIGABE_STATE=str(etc / "broker-freigabe.state"),
        JARVIS_BROKER_AUDIT=str(TMP / "audit.jsonl"),
        JARVIS_AIDE_WURZEL=str(TMP / "aide"),
        JARVIS_DIR=str(TMP / "opt"),
    )
    if shutil.which("qrencode") != str(attrappe):
        abbruch("Attrappe steht nicht vorn im PATH: %s" % shutil.which("qrencode"))

    sys.path.insert(0, str(ROOT))
    from backend.broker import freigabe  # noqa: E402  (liest die Umgebung beim Import)
    if Path(str(freigabe.SCHLUESSEL)) != etc / "broker-freigabe.key":
        abbruch("freigabe.SCHLUESSEL nicht umgelenkt: %s" % freigabe.SCHLUESSEL)
    spec = importlib.util.spec_from_file_location("backend.broker.admin_pruefling", PRUEFLING)
    admin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(admin)

    class _Os:
        """os mit geteuid() == 0 – nur fuer den Pruefling, nicht fuer freigabe.py
        (dort verlangt _vertrauenswuerdig dann den EIGENEN Benutzer als Eigentuemer)."""
        def __getattr__(self, name):
            return getattr(os, name)

        @staticmethod
        def geteuid():
            return 0
    admin.os = _Os()

    def lauf(argv):
        aus = io.StringIO()
        with redirect_stdout(aus), redirect_stderr(aus):
            rc = admin._main(argv)
        return rc, aus.getvalue()

    def aufrufe():
        if not spur.exists():
            return []
        return [json.loads(z) for z in spur.read_text().splitlines() if z.strip()]

    def pruefe(name, schluessel):
        a = aufrufe()
        check("%s: Positivkontrolle – qrencode genau einmal aufgerufen" % name, len(a) == 1, len(a))
        if len(a) != 1 or len(schluessel) < 16:
            abbruch("%s: kein auswertbarer Aufruf (Aufrufe %d, Schluessel %r)" % (name, len(a), schluessel[:4]))
        argv = " ".join(a[0]["argv"])
        check("%s: kein Argument enthaelt den Schluessel" % name,
              schluessel.upper() not in argv.upper() and schluessel[:12].upper() not in argv.upper()
              and "otpauth" not in argv, a[0]["argv"])
        check("%s: die URI mit dem Schluessel kommt ueber STDIN" % name,
              a[0]["stdin"].startswith("otpauth://totp/") and ("secret=" + schluessel) in a[0]["stdin"],
              a[0]["stdin"][:40])
        spur.unlink()

    print("\n1 – totp-einrichten")
    rc, aus = lauf(["totp-einrichten"])
    check("rc 0", rc == 0, (rc, aus[-200:]))
    b32 = freigabe.SCHLUESSEL.read_text().strip() if freigabe.SCHLUESSEL.exists() else ""
    pruefe("totp-einrichten", b32)

    print("\n2 – totp-zeigen")
    (daten / "auth_state.json").write_text(json.dumps(
        {"users": {"probe": {"totp_enabled": True, "totp_secret": freigabe.MARKE_IM_BROKER}}}))
    rc, aus = lauf(["totp-zeigen", "probe"])
    check("rc 0", rc == 0, (rc, aus[-300:]))
    pruefe("totp-zeigen", b32)
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print("\n%d OK, %d FAIL" % (ok, fail))
sys.exit(1 if fail else 0)
