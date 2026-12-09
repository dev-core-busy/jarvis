#!/usr/bin/env python3
"""Waechter fuer backend/probe_vermerk.py (vermerkte Proben fuer die Ueberwachung).

Laeuft im Sandkasten (JARVIS_AIDE_WURZEL), fuehrt das echte Kommandozeilen-
werkzeug aus und prueft: Eintrag VOR dem Befehl, Ende danach, Exit-Code des
Befehls, keine Probe fuer root/Dienstbenutzer, Fenster von ``zutreffend``.

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOD = Path(os.environ.get("JARVIS_PROBE_PRUEFLING", ROOT / "backend" / "probe_vermerk.py"))
OK = FAIL = 0


def pruefe(bed, text):
    global OK, FAIL
    if bed:
        OK += 1
        print("  \033[32m✓\033[0m " + text)
    else:
        FAIL += 1
        print("  \033[31m✗\033[0m " + text)


if not MOD.is_file():
    print("ABBRUCH: %s fehlt" % MOD)
    sys.exit(2)

with tempfile.TemporaryDirectory() as wurzel:
    env = dict(os.environ, JARVIS_AIDE_WURZEL=wurzel, PYTHONDONTWRITEBYTECODE="1")
    reg = Path(wurzel + "/var/lib/jarvis-aide/proben.json")

    def lauf(*argv):
        return subprocess.run([sys.executable, "-I", str(MOD), *argv], env=env,
                              capture_output=True, text=True, timeout=30)

    print("[1] Vermerk um den Befehl")
    # Der Befehl liest das Register WAEHREND er laeuft: der Eintrag muss schon da sein, ohne Ende
    seher = "import json,sys; d=json.load(open(sys.argv[1])); print(json.dumps(d[-1])); sys.exit(7)"
    r = lauf("Messung Ausgangsfilter", "nobody", "--", sys.executable, "-c", seher, str(reg))
    if r.returncode not in (7,) and not reg.exists():
        print("ABBRUCH: Werkzeug lief nicht: rc=%s %s" % (r.returncode, r.stderr[-300:]))
        sys.exit(2)
    pruefe(r.returncode == 7, "Exit-Code ist der des Befehls (%s)" % r.returncode)
    try:
        waehrend = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        waehrend = {}
    pruefe(waehrend.get("ende") is None and waehrend.get("grund") == "Messung Ausgangsfilter"
           and waehrend.get("uids") == [65534],
           "Eintrag steht VOR dem Befehl, noch ohne Ende (%s)" % waehrend)
    try:
        danach = json.loads(reg.read_text())[-1]
    except (OSError, ValueError, IndexError):
        danach = {}
    pruefe(isinstance(danach.get("ende"), (int, float)) and danach["ende"] >= danach.get("beginn", 0),
           "Ende nach dem Befehl vermerkt")
    pruefe(bool(danach.get("wer")), "Urheber vermerkt (%r)" % danach.get("wer"))

    print("[2] Schranken")
    for konto in ("root", "0", "jarvis"):
        try:
            import pwd
            pwd.getpwnam(konto) if not konto.isdigit() else None
        except KeyError:
            continue
        r = lauf("Messung Ausgangsfilter", "nobody," + konto, "--", "true")
        pruefe(r.returncode == 2, "%s laesst sich nicht als Probe vermerken (rc=%s)" % (konto, r.returncode))
    r = lauf("kurz", "nobody", "--", "true")
    pruefe(r.returncode == 2, "Grund unter 8 Zeichen abgewiesen")
    r = lauf("Messung Ausgangsfilter", "nobody", "true")
    pruefe(r.returncode == 2, "ohne -- abgewiesen")

    print("[3] Zeitfenster")
    sys.path.insert(0, str(MOD.parent))
    import importlib.util
    spec = importlib.util.spec_from_file_location("pv", MOD)
    pv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pv)
    e = [{"beginn": 1000.0, "ende": 1010.0, "uids": [65534], "grund": "g", "wer": "w"}]
    pruefe(pv.zutreffend(e, "65534", 1005) is not None, "im Fenster: zutreffend")
    pruefe(pv.zutreffend(e, "65534", 1010 + pv.NACHLAUF_S - 1) is not None, "im Nachlauf: zutreffend")
    pruefe(pv.zutreffend(e, "65534", 1010 + pv.NACHLAUF_S + 1) is None, "nach dem Nachlauf: nicht")
    pruefe(pv.zutreffend(e, "65534", 990) is None, "vor dem Beginn: nicht")
    pruefe(pv.zutreffend(e, "1000", 1005) is None, "andere UID: nicht")
    lang = [{"beginn": 1000.0, "ende": 1000.0 + 10 * pv.MAX_DAUER_S, "uids": [65534]}]
    pruefe(pv.zutreffend(lang, "65534", 1000 + pv.MAX_DAUER_S + pv.NACHLAUF_S + 5) is None,
           "auch ein eingetragenes Ende gilt hoechstens MAX_DAUER_S")

print("ERGEBNIS: %d OK, %d FAIL" % (OK, FAIL))
sys.exit(1 if FAIL else 0)
