#!/usr/bin/env python3
"""Gegenprobe zu test_ausgang_geleert.py: beisst der Waechter?

Jede Verfaelschung trifft eine KOPIE von backend/main.py bzw.
backend/ausgang_geleert.py; der Waechter laeuft gegen die Kopie
(JARVIS_AUSGANG_GELEERT_MAIN / _MODUL) und muss mit Exit 1 rot werden. Die
Repo-Dateien werden nie angefasst. Vorher muss der Basislauf gruen sein.
Exit 0 = jede Verfaelschung erkannt, 1 = mindestens eine nicht, 2 = konnte nicht laufen.
"""
# Schreibschutz: kein Zurueckschreiben ueber fremde Aenderungen (Pflicht fuer
# jeden Harness). Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MAIN = REPO / "backend" / "main.py"
MODUL = REPO / "backend" / "ausgang_geleert.py"
WAECHTER = REPO / "tests" / "test_ausgang_geleert.py"
VARIABLE = {MAIN: "JARVIS_AUSGANG_GELEERT_MAIN", MODUL: "JARVIS_AUSGANG_GELEERT_MODUL"}

# (Datei, Name, alt, neu)
VERFAELSCHUNGEN = [
    (MODUL, "Zukunft gilt", "    if not (0 < ts <= time.time() + 60):\n        return None\n", ""),
    (MODUL, "kaputte Datei wirft", "    except (OSError, ValueError, KeyError, TypeError):\n        return None\n",
     "    except OSError:\n        return None\n"),
    (MODUL, "Datei fuer alle lesbar", "os.O_TRUNC, 0o600)", "os.O_TRUNC, 0o644)"),
    (MODUL, "Name ungekappt", 'e = {"ts": float(time.time() if jetzt is None else jetzt), "wer": str(wer or "")[:120]}',
     'e = {"ts": float(time.time() if jetzt is None else jetzt), "wer": str(wer or "")}'),
    (MODUL, "Zwischendatei bleibt liegen", "    os.replace(tmp, DATEI)\n", "    import shutil; shutil.copyfile(tmp, DATEI)\n"),
    (MAIN, "seit nicht an den Broker", '    if geleert:\n        args["seit"] = geleert["ts"]\n', ''),
    (MAIN, "seit immer mitgeschickt", '    if geleert:\n        args["seit"] = geleert["ts"]\n', '    args["seit"] = (geleert or {}).get("ts")\n'),
    (MAIN, "kein Rueckfall fuer alten Broker",
     '    if geleert and res.get("seit") != geleert["ts"] and isinstance(res.get("treffer"), list):', '    if False:'),
    (MAIN, "Vermerk fehlt in der Antwort", '    res["geleert"] = geleert\n    return JSONResponse(res)', '    return JSONResponse(res)'),
    (MAIN, "Leeren merkt den Namen aus dem Rumpf",
     "        e = await asyncio.to_thread(ausgang_geleert.leeren, user)",
     "        e = await asyncio.to_thread(ausgang_geleert.leeren, 'unbekannt')"),
    (MAIN, "Leeren nicht protokolliert", '    _aktivitaet(user, "ausgangsfilter", "liste_geleert")\n', ''),
    (MAIN, "Schreibfehler wirft", "    except OSError as fehler:\n        return JSONResponse({\"ok\": False, \"error\": str(fehler)[:200]}, status_code=500)\n",
     "    except ValueError as fehler:\n        return JSONResponse({\"ok\": False, \"error\": str(fehler)[:200]}, status_code=500)\n"),
    (MAIN, "Leeren laesst die Warnung am Zahnrad stehen",
     '        res = await broker_client.call("broker.ausgang", {"aktion": "warnung_zuruecksetzen", "by": user,',
     '        res = await broker_client.call("broker.ausgang", {"aktion": "pruefen", "by": user,'),
    (MAIN, "Zahnrad nach dem Leeren nicht neu gemessen",
     '    if res.get("ok"):\n        # Die Badge sofort neu messen statt bis zum Ablauf des gemerkten Stands\n        _admin_badge_stand["ts"] = 0.0\n    warnung =',
     '    warnung ='),
    (MAIN, "Zahnrad auch bei gescheitertem Zuruecksetzen neu gemessen",
     '    if res.get("ok"):\n        # Die Badge sofort neu messen statt bis zum Ablauf des gemerkten Stands\n        _admin_badge_stand["ts"] = 0.0\n    warnung =',
     '    if True:\n        _admin_badge_stand["ts"] = 0.0\n    warnung ='),
    (MAIN, "Broker-Fehler beim Zuruecksetzen wirft",
     '    except Exception as fehler:  # noqa: BLE001 – die Liste ist geleert, nur die Warnung nicht\n',
     '    except ValueError as fehler:\n'),
    (MAIN, "Leeren ohne Admin-Schranke",
     'async def broker_ausgang_leeren(request: Request, user: str = Depends(require_local_auth)):',
     'async def broker_ausgang_leeren(request: Request, user: str = Depends(require_auth)):'),
]


def lauf(env_extra):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **env_extra)
    p = subprocess.run([sys.executable, str(WAECHTER)], capture_output=True, text=True, timeout=300, env=env)
    return p.returncode, p.stdout


def main():
    for f in (MAIN, MODUL, WAECHTER):
        if not f.is_file():
            print(f"ABBRUCH: {f} fehlt")
            return 2
    rc, aus = lauf({})
    if rc != 0:
        print(f"ABBRUCH: Basislauf nicht gruen (rc={rc})\n{aus[-800:]}")
        return 2
    print("Basislauf gruen.")
    nicht = 0
    with tempfile.TemporaryDirectory() as d:
        for datei, name, alt, neu in VERFAELSCHUNGEN:
            text = datei.read_text(encoding="utf-8")
            if text.count(alt) != 1:
                print(f"  ABBRUCH: Stelle fuer '{name}' nicht eindeutig ({text.count(alt)}x)")
                return 2
            kopie = Path(d) / datei.name
            kopie.write_text(text.replace(alt, neu), encoding="utf-8")
            rc, aus = lauf({VARIABLE[datei]: str(kopie)})
            # Ein Absturz ohne FAIL-Zeile hat nicht gebissen (Register)
            if rc == 1 and aus.count("  FAIL ") > 0:
                print(f"  ✓ {name}: erkannt ({aus.count('  FAIL ')} FAIL)")
            else:
                nicht += 1
                print(f"  ✗ {name}: NICHT erkannt (rc={rc})")
    print(f"\n{len(VERFAELSCHUNGEN) - nicht}/{len(VERFAELSCHUNGEN)} erkannt")
    return 1 if nicht else 0


if __name__ == "__main__":
    sys.exit(main())
