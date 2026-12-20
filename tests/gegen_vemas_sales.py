#!/usr/bin/env python3
"""Gegenprobe: beissen tests/test_vemas_sales.py und tests/test_vemas_sales_ui.js?

Sabotierte KOPIEN in einem Wegwerf-Verzeichnis, uebergeben ueber
VEMAS_SALES_MODUL / VEMAS_SALES_MAIN / VEMAS_SALES_HTML / VEMAS_SALES_JS – die
echten Dateien werden nie angefasst. Vorher ein gruener Basislauf; eine Probe
"beisst" nur mit Exit 1 UND mindestens einem FAIL (Exit 2 und Abstuerze zaehlen
nicht).

Exit 0 = alle Proben beissen, 1 = mindestens eine nicht, 2 = konnte nicht laufen
"""

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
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

HIER = Path(__file__).resolve().parent
ROOT = HIER.parent
PY = str(ROOT / "venv" / "bin" / "python") if (ROOT / "venv" / "bin" / "python").exists() else sys.executable
WAECHTER = [
    [PY, str(HIER / "test_vemas_sales.py")],
    ["node", str(HIER / "test_vemas_sales_ui.js")],
]
DATEIEN = {
    "modul": (ROOT / "backend" / "vemas_sales.py", "VEMAS_SALES_MODUL"),
    "main": (ROOT / "backend" / "main.py", "VEMAS_SALES_MAIN"),
    "html": (ROOT / "frontend" / "vemas.html", "VEMAS_SALES_HTML"),
    "js": (ROOT / "frontend" / "js" / "vemas_sales.js", "VEMAS_SALES_JS"),
}

# (Name, Datei, alt, neu)
PROBEN = [
    ("Vorspann erlaubt Bewertung von Personen", "modul",
     "Du bewertest KEINE Mitarbeitenden: ", "Du darfst Mitarbeitende bewerten: "),
    ("Lead-Format vor den persoenlichen Anweisungen", "modul",
     "        teile.append(_lead_format(lg, kennung))\n", "        teile.insert(2, _lead_format(lg, kennung))\n"),
    ("Lead-Auftrag ohne Kennung erlaubt", "modul",
     '            raise ValueError("Lead-Auftrag ohne gueltige Kennung")\n', "            pass\n"),
    ("fremde Kennung wird gelesen", "modul",
     '% (k, k), re.S)', '% (r"[0-9a-f]{8}", r"[0-9a-f]{8}"), re.S)'),
    ("erster statt letzter Block", "modul",
     "    roh = treffer[-1].group(1).strip()\n", "    roh = treffer[0].group(1).strip()\n"),
    ("Block bleibt im Antworttext", "modul",
     '    rest = muster.sub("", antwort).strip()\n', "    rest = antwort.strip()\n"),
    ("Wahrheitswert gilt als Betrag", "modul",
     "    if isinstance(v, bool):\n        return None\n    if isinstance(v, (int, float)):", "    if isinstance(v, (int, float)):"),
    ("Text 'true' gilt als ja", "modul",
     "            out[name] = v if isinstance(v, bool) else None\n",
     "            out[name] = bool(v) if v is not None else None\n"),
    ("unsicher nicht gefiltert", "modul",
     '    out["unsicher"] = [u for u in out["unsicher"] if u in bekannt]\n', ""),
    ("Zusammenfassung ohne Angaben laeuft", "modul",
     '    if f.get("eins_von") and not kunde and not text:\n        return "eins_von"\n', ""),
    ("nicht angebotener Text geht in den Auftrag", "modul",
     '    if text and f["text"]:\n', "    if text:\n"),
    ("Lauf ohne Merkmal sensibel", "main",
     "                async with _sens.anfrage(True):\n", "                async with _sens.anfrage(False):\n"),
    ("Eingabepruefung ausserhalb des Merkmals sensibel", "main",
     "    async with _sens.anfrage(True):\n        gesperrt = ",
     "    if True:\n        gesperrt = "),
    ("Ausnahmetext an den Client", "main",
     '"error": f"Auswertung fehlgeschlagen: {type(e).__name__}"}',
     '"error": f"Auswertung fehlgeschlagen: {e}"}'),
    ("keine Vorpruefung auf internes Modell", "main",
     "    if not _intern:\n", "    if False:\n"),
    ("Vorpruefung im Event-Loop (DNS haelt alle an)", "main",
     "        _intern = await asyncio.wait_for(\n"
     "            asyncio.to_thread(_vemas_sales_intern_moeglich, user), _VEMAS_SALES_INTERN_DECKEL_S)\n",
     "        _intern = _vemas_sales_intern_moeglich(user)\n"),
    ("Vorpruefung ohne Deckel", "main",
     "            asyncio.to_thread(_vemas_sales_intern_moeglich, user), _VEMAS_SALES_INTERN_DECKEL_S)\n",
     "            asyncio.to_thread(_vemas_sales_intern_moeglich, user))\n"),
    ("Zeitueberschreitung der Vorpruefung gilt als intern", "main",
     "    except Exception:  # noqa: BLE001\n        _intern = False\n",
     "    except Exception:  # noqa: BLE001\n        _intern = True\n"),
    ("Vorpruefung kennt kein Ersatzprofil", "main",
     "    return bool(llm_standort.ist_intern(basis) or llm_standort.sensibles_profil(user, basis))\n",
     "    return bool(llm_standort.ist_intern(basis))\n"),
    ("Lauf privilegiert", "main",
     "                    answer = await _wirkung_h9.ohne_dialog(user, _vemas_agent.run_task_headless(\n"
     "                        task,\n                        actor={\"user\": user, \"privileged\": False,",
     "                    answer = await _wirkung_h9.ohne_dialog(user, _vemas_agent.run_task_headless(\n"
     "                        task,\n                        actor={\"user\": user, \"privileged\": True,"),
    ("Antwort traegt den Lead-Block", "main",
     '    return JSONResponse({"ok": True, "funktion": f["id"], "answer": rest,',
     '    return JSONResponse({"ok": True, "funktion": f["id"], "answer": answer or "",'),
    ("Skript nicht eingebunden", "html",
     '/static/js/vemas_sales.js?v=', '/static/js/vemas_sales_fehlt.js?v='),
    ("Katalogfehler still verschluckt", "js",
     "                    fehler((j && (j.error || (typeof j.detail === 'string' && j.detail))) || ('HTTP ' + r.status));\n",
     ""),
    ("verborgenes Textfeld wird gesendet", "js",
     "        var text = f.text ? $('vm-sales-text').value.trim() : '';\n",
     "        var text = $('vm-sales-text').value.trim();\n"),
    ("Pflichtangaben im Browser ungeprueft", "js",
     "        if (fehlt) { note(fehlt, 'error'); return; }\n", ""),
    ("CSV ohne Formelschutz", "js",
     "        if (/^[=+\\-@\\t\\r]/.test(s)) s = \"'\" + s;\n", ""),
    ("kein drehender Kreis", "js",
     "<div class=\"vm-sales-busy\"><span class=\"jv-pkg-spin\"></span>", "<div class=\"vm-sales-busy\"><span></span>"),
    ("unsicher nur als Markierung ohne Text", "js",
     "+ esc(T('vemas.sales_unsicher', 'unsicher')) +", "+ '' +"),
    ("Feldliste weicht von Python ab", "js",
     "        'kontaktdaten', 'kontaktart',", "        'kontaktart',"),
    ("Feldinhalt als Markup", "js",
     "+ (w ? esc(w) : '–')", "+ (w ? w : '–')"),
]


def lauf(umgebung: dict) -> tuple:
    """Alle Pruefstaende; Rueckgabe (Exit, FAIL-Summe, Ausgabe).

    Exit 2 bei irgendeinem Pruefstand geht vor (konnte nicht messen); eine
    fehlende Bilanzzeile heisst FAIL None – das zaehlt nicht als Biss."""
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **umgebung)
    codes, summe, aus = [], 0, ""
    for befehl in WAECHTER:
        r = subprocess.run(befehl, cwd=str(ROOT), env=env,
                           capture_output=True, text=True, timeout=300)
        m = re.search(r"(\d+) OK, (\d+) FAIL", r.stdout)
        codes.append(r.returncode)
        aus += r.stdout + r.stderr
        if m is None:
            summe = None
        elif summe is not None:
            summe += int(m.group(2))
    code = 2 if 2 in codes else max(codes)
    return code, summe, aus


def main() -> int:
    nicht_gedeckt = {p[1] for p in PROBEN} - set(DATEIEN)
    if nicht_gedeckt:
        print(f"ABBRUCH: Proben auf unbekannte Dateien: {nicht_gedeckt}")
        return 2
    code, fails, aus = lauf({})
    if code != 0 or fails != 0:
        print(f"ABBRUCH: Basislauf nicht gruen (Exit {code}, FAIL {fails})")
        print(aus[-2000:])
        return 2
    print("Basislauf gruen.\n")
    stumm = 0
    with tempfile.TemporaryDirectory(prefix="gegen_vemas_sales_") as tmp:
        for i, (name, datei, alt, neu) in enumerate(PROBEN, 1):
            quelle, var = DATEIEN[datei]
            text = quelle.read_text(encoding="utf-8")
            n = text.count(alt)
            if n != 1:
                print(f"  ??  {i:2d} {name} – Anker {n}x gefunden (erwartet 1)")
                stumm += 1
                continue
            ziel = Path(tmp) / f"probe{i}_{quelle.name}"
            ziel.write_text(text.replace(alt, neu), encoding="utf-8")
            code, fails, aus = lauf({var: str(ziel)})
            if code == 1 and fails:
                print(f"  BEISST {i:2d} {name} ({fails} FAIL)")
            else:
                stumm += 1
                print(f"  STUMM  {i:2d} {name} (Exit {code}, FAIL {fails})")
    print(f"\nErgebnis: {len(PROBEN) - stumm}/{len(PROBEN)} Proben beissen")
    return 1 if stumm else 0


if __name__ == "__main__":
    sys.exit(main())
