#!/usr/bin/env python3
"""Gegenprobe zu test_dns_namen.py: beisst der Waechter?

Jede Verfaelschung trifft eine KOPIE von backend/dns_namen.py
(JARVIS_DNS_NAMEN_PRUEFLING); die Repo-Datei wird nie angefasst.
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
ORIGINAL = REPO / "backend" / "dns_namen.py"
WAECHTER = REPO / "tests" / "test_dns_namen.py"

VERFAELSCHUNGEN = {
    "Schlusspunkt bleibt": ('.rstrip(".")', ""),
    "kein Eintrag gilt als Fehler": ('            return ""\n', "            return None\n"),
    "Fehler gilt als kein Eintrag": ("            return None\n", '            return ""\n'),
    "Fehlschlag wird gemerkt": ("            if erg[ip] is not None:\n", "            if True:\n"),
    "nichts wird gemerkt": ("                _gemerkt[ip] = (jetzt, erg[ip])\n", "                pass\n"),
    "Gemerktes laeuft nie ab": ("if c and jetzt - c[0] < _GUELTIG_S:", "if c:"),
    "Adresse ungeprueft": ("            ipaddress.ip_address(a)\n        except ValueError:\n            continue\n",
                           "            ipaddress.ip_address(a)\n        except ValueError:\n            pass\n"),
    "kein Deckel": ("        if len(aus) >= MAX_ADRESSEN:\n            break\n", ""),
    "Zeichenkette gilt als Liste": ("adressen if isinstance(adressen, list) else []", "adressen or []"),
    "keine Gesamtzeit": ("timeout=_GESAMT_S", "timeout=None"),
    "Auftraege laufen weiter": ("            a.cancel()      # bei fertigen Auftraegen ohne Wirkung\n", "            pass\n"),
    # Mythos P20: Vorwaertsbestaetigung
    "PTR ungeprueft": ("    gut = [z for z, u in zip(ziele, urteile) if u is True]", "    gut = ziele"),
    "immer A statt AAAA": ('"A" if gesucht.version == 4 else "AAAA"', '"A"'),
    "Vorwaertsfehler gilt als kein Name": ('    return None if None in urteile else ""', '    return ""'),
    "Schreibweise der Adresse verglichen": ("            if ipaddress.ip_address(str(getattr(r, \"address\", \"\"))) == gesucht:",
                                           "            if str(getattr(r, \"address\", \"\")) == ip:"),
    "jede Vorwaertsantwort bestaetigt": ("                return True\n        except ValueError:", "                pass\n            return True\n        except ValueError:"),
    "ohne DNS-Konfiguration Wurf": ("    except Exception:  # noqa: BLE001 – ohne DNS-Server", "    except ImportError:  # ohne DNS-Server"),
}


def lauf(pruefling):
    p = subprocess.run([sys.executable, str(WAECHTER)], capture_output=True, text=True, timeout=120,
                       env=dict(os.environ, JARVIS_DNS_NAMEN_PRUEFLING=str(pruefling)))
    return p.returncode, p.stdout


def main():
    rc, aus = lauf(ORIGINAL)
    if rc != 0:
        print(f"ABBRUCH: Basislauf nicht gruen (rc={rc})\n{aus[-800:]}")
        return 2
    print("Basislauf gruen.")
    text = ORIGINAL.read_text(encoding="utf-8")
    nicht = 0
    with tempfile.TemporaryDirectory() as d:
        for name, (alt, neu) in VERFAELSCHUNGEN.items():
            if text.count(alt) != 1:
                print(f"  ABBRUCH: Stelle fuer '{name}' nicht eindeutig ({text.count(alt)}x)")
                return 2
            kopie = Path(d) / "dns_namen.py"
            kopie.write_text(text.replace(alt, neu), encoding="utf-8")
            rc, aus = lauf(kopie)
            erkannt = rc == 1
            nicht += not erkannt
            print(f"  {'✓' if erkannt else '✗'} {name}: " + (f"erkannt ({aus.count('  FAIL ')} FAIL)" if erkannt else f"NICHT erkannt (rc={rc})"))
    print(f"\n{len(VERFAELSCHUNGEN) - nicht}/{len(VERFAELSCHUNGEN)} erkannt")
    return 1 if nicht else 0


if __name__ == "__main__":
    sys.exit(main())
