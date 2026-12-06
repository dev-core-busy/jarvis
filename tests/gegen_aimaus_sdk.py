#!/usr/bin/env python3
"""Gegenprobe zu tests/test_aimaus_sdk.py: beisst der Waechter?

Jede Probe verfaelscht eine KOPIE (JARVIS_AS_*), nie die Repo-Datei.
Exit 0 = jede Verfaelschung erkannt, 1 = mindestens eine nicht, 2 = konnte nicht laufen.
"""
# Schreibschutz (Pflicht fuer jeden Harness): Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
WAECHTER = [sys.executable, str(REPO / "tests/test_aimaus_sdk.py")]
D = {"sdk": ("backend/broker/aimaus_sdk.py", "JARVIS_AS_SDK"), "start": ("start_jarvis_root.sh", "JARVIS_AS_START"),
     "um": ("backend/update_manager.py", "JARVIS_AS_UM"), "aide": ("backend/aide_abgleich.py", "JARVIS_AS_AIDE")}
PROBEN = [
    ("sdk", "Pruefsumme egal", "if _sha512(archiv) != summe:", "if False:"),
    ("sdk", "Wechsel-Programm im PATH nicht zu finden", '"/usr/sbin/runuser"', '"runuser"'),
    ("sdk", "laeuft als root", '["/usr/sbin/runuser", "-u", konto.pw_name, "--"] if os.geteuid() == 0 else []', "[]"),
    ("sdk", "neues SDK ungeprobt", "if r.returncode != 0 or r.stdout.strip() != version:", "if False:"),
    ("sdk", "Fassung der Probe egal", "if r.returncode != 0 or r.stdout.strip() != version:", "if r.returncode != 0:"),
    ("sdk", "auch ohne Code-Schutz", 'if cs.konf()["CODE_SCHUTZ"] != "an":', "if False:"),
    ("sdk", "vendor/ des Dienstes genuegt", "if not cs.vertrauenswuerdig(VENDOR):", "if False:"),
    ("sdk", "ein vorhandenes SDK genuegt immer", '(ZIEL / "sdk" / version).is_dir()', '(ZIEL / "sdk").is_dir()'),
    ("sdk", "laedt jedes Mal", '    if (ZIEL / "sdk" / version).is_dir():\n        return 0\n', ""),
    ("sdk", "Archiv mit seinen Rechten ausgepackt", 't.extractall(neu, filter="data")', 't.extractall(neu, filter="fully_trusted")'),
    ("sdk", "altes nicht zurueckgelegt", "                os.rename(alt, ZIEL)\n", "                pass\n"),
    ("sdk", "Arbeitsordner bleibt liegen", "    finally:\n        cs._weg(bau)\n", "    finally:\n        pass\n"),
    ("sdk", "Reste frueherer Laeufe bleiben", "        cs._weg(rest)\n", "        pass\n"),
    ("sdk", "kein Beleg fuer AIDE", "n = cs.stand_festhalten(neu, BELEG)", "n = 0"),
    ("sdk", "tauscht waehrend eines Updates", "    sperre = _wartend_sperren()\n", "    import contextlib\n    sperre = contextlib.nullcontext()\n"),
    ("sdk", "Version ungeprueft", r're.fullmatch(r"\d+\.\d+\.\d+", t[1]) and ', ""),
    ("sdk", "Summe ungeprueft", ' and re.fullmatch(r"[0-9a-f]{128}", t[2]):', ":"),
    ("sdk", "Platz egal", "if shutil.disk_usage(VENDOR).free < MIN_FREI:", "if False:"),
    ("sdk", "Schalter wirkungslos", 'if os.environ.get("JARVIS_AIMOUSE_SDK_AUTO", "1") == "0":', "if False:"),
    ("start", "Bau vor dem SDK", '            [ "$SDK_RC" = "0" ] || [ "$SDK_RC" = "3" ] && break\n', "            break\n"),
    ("start", "wiederholt auch ohne Zustaendigkeit", '[ "$SDK_RC" = "0" ] || [ "$SDK_RC" = "3" ] && break', '[ "$SDK_RC" = "0" ] && break'),
    ("start", "SDK-Schritt fehlt", "python3 -m backend.broker.aimaus_sdk)", "true)"),
    ("um", "neue Liste ohne Broker-Neustart", '                 "deploy/ai_mouse_pruefsummen.txt",\n', ""),
    ("aide", "Pruefsumme egal", "if ist and beleg.get(innen) == ist else None", "if ist else None"),
    ("aide", "Entferntes immer erklaert", 'if beleg is not None and c[was + "_neu"] and innen not in beleg else None', "if beleg is not None else None"),
    ("aide", "Entferntes ohne Zeitbezug", 'c[was + "_neu"] and innen not in beleg', "innen not in beleg"),
    ("aide", "Namensvetter gilt mit", 'if rel == o or rel.startswith(o + "/")', "if rel.startswith(o)"),
    ("aide", "SDK nicht belegt", '           "vendor/dotnet": ("sdk", "Bauwerkzeug der AI-Maus")}', "           }"),
]


def lauf(**extra):
    p = subprocess.run(WAECHTER, capture_output=True, text=True, timeout=300, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **extra))
    return p.returncode, p.stdout


rc, aus = lauf()
if rc != 0:
    print("ABBRUCH: Basislauf nicht gruen:", rc, aus[-400:])
    sys.exit(2)
gut = 0
for art, titel, alt, neu in PROBEN:
    rel, var = D[art]
    quelle = (REPO / rel).read_text(encoding="utf-8")
    if quelle.count(alt) != 1:
        print("  ANKER   [%s] %s (%dx)" % (art, titel, quelle.count(alt)))
        continue
    with tempfile.TemporaryDirectory() as t:
        kopie = Path(t) / Path(rel).name
        kopie.write_text(quelle.replace(alt, neu), encoding="utf-8")
        os.chmod(t, 0o755)
        rc, aus = lauf(**{var: str(kopie)})
    fehl = re.findall(r"^\s+FAIL (.*)$", aus, re.M)
    biss = rc == 1 and bool(fehl)
    gut += biss
    print("  %s [%s] %s  -> %s" % ("beisst " if biss else "STUMM  ", art, titel, (fehl or aus.strip().splitlines()[-1:] or ["?"])[0][:100]), flush=True)
print("\nErgebnis: %d/%d Verfaelschungen erkannt" % (gut, len(PROBEN)))
sys.exit(0 if gut == len(PROBEN) else 1)
