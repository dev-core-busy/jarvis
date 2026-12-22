#!/usr/bin/env python3
"""Gegenprobe zu test_ausgang_ki_ui.js: beisst der Waechter?

Jede Verfaelschung trifft eine KOPIE von frontend/js/ausgangsfilter.js; der
Waechter laeuft gegen die Kopie (JARVIS_AUSGANGSFILTER_PRUEFLING) und muss mit
Exit 1 rot werden. Die Repo-Dateien werden nie angefasst.
Vorher muss der Basislauf gruen sein.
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
MODUL = REPO / "frontend" / "js" / "ausgangsfilter.js"
WAECHTER = REPO / "tests" / "test_ausgang_ki_ui.js"

# (Name, alt, neu)
VERFAELSCHUNGEN = [
    ("Bewertung als Markup", "'<div class=\"af-ki-text\">' + esc(d.bewertung)", "'<div class=\"af-ki-text\">' + d.bewertung"),
    ("kein Kreis waehrend der Analyse",
     "'<div class=\"kb-hint\" style=\"margin:0;\"><span class=\"jv-pkg-spin\"></span> '\n                + esc(T('af.ki.laeuft'",
     "'<div class=\"kb-hint\" style=\"margin:0;\">'\n                + esc(T('af.ki.laeuft'"),
    # Zwei Sicherungen gegen den Doppelklick (gesperrter Knopf + Merker) – die Probe
    # nimmt beide, die naechste nur den Knopf
    ("Doppelklick startet zweimal",
     "            if (!box || this._kiLaeuft) return Promise.resolve();\n            this._kiLaeuft = true;\n            if (knopf) knopf.disabled = true;\n",
     "            if (!box) return Promise.resolve();\n            this._kiLaeuft = true;\n"),
    ("Knopf bleibt waehrend der Analyse frei",
     "            this._kiLaeuft = true;\n            if (knopf) knopf.disabled = true;\n", "            this._kiLaeuft = true;\n"),
    ("Uebernehmen speichert selbst",
     "            this._ergebnis('ok', T('af.ki.uebernommen'",
     "            fetch('/api/broker/ausgang', { method: 'POST', body: '{}' });\n            this._ergebnis('ok', T('af.ki.uebernommen'"),
    ("Uebernehmen ohne Rueckfrage bei eigenen Eingaben", "if (bearbeitet && !window.confirm(", "if (false && !window.confirm("),
    ("Uebernehmen trotz ungueltigem Gesamttext", "if (d.neu_gueltig !== true || !d.neu_text) {", "if (!d.neu_text) {"),
    ("verworfene Vorschlaege nicht ausgegraut", "(v.gueltig ? '' : ' class=\"af-ruht\"')", "''"),
    ("Risiko ohne Stufe", "'<span class=\"af-ki-risiko af-ki-' + esc(v.risiko)", "'<span class=\"af-ki-risiko af-ki-'"),
    ("Befunde verschwinden bei Modellfehler", "var bef = d.befunde || [];", "var bef = d.ki_fehler ? [] : (d.befunde || []);"),
    ("unbekannte Zaehler als Laufzeit", "h += '<div class=\"kb-hint\" style=\"margin:0 0 6px;\">' + (d.zaehler_zur_konf",
     "h += '<div class=\"kb-hint\" style=\"margin:0 0 6px;\">' + (true"),
    ("unter einer Stunde wieder seit 0 Stunden", "? ((d.laufzeit_stunden || 0) < 1", "? (false"),
    ("Begruendung ohne Spaltenklasse", "<td class=\"af-ki-grund\">' + esc(v.grund)", "<td>' + esc(v.grund)"),
    ("Grund des Skripts fehlt", "(v.meldung ? ' – ' + v.meldung : '')", "''"),
    ("Kaestchen auch fuer verworfene Vorschlaege",
     "                    var wahl = v.gueltig\n", "                    var wahl = true\n"),
    ("Kaestchen nicht vorbelegt", "(self._kiWahl[v.nr] ? ' checked' : '')", "''"),
    ("Auswahl wird ignoriert", "filter(function (v) { return v.gueltig && self._kiWahl[v.nr]; })",
     "filter(function (v) { return v.gueltig; })"),
    ("Teilauswahl schickt den Text mit", "body: JSON.stringify({ nr: nr })",
     "body: JSON.stringify({ nr: nr, text: d.neu_text })"),
    ("Teilauswahl ohne Urteil des Servers uebernommen", "if (a.neu_gueltig !== true || !a.neu_text) {", "if (!a.neu_text) {"),
    ("Teilauswahl nimmt den Gesamttext", "return self._kiEinsetzen(a.neu_text);", "return self._kiEinsetzen(d.neu_text);"),
    ("Knopf bei leerer Auswahl frei", "if (k) k.disabled = !!this._kiUebernimmt || !this._kiGewaehlt().length;",
     "if (k) k.disabled = !!this._kiUebernimmt;"),
    ("Auswahl geht beim Neuzeichnen verloren",
     "            box.innerHTML = h;\n            box.style.display = '';\n            this._kiKnopfStand();\n",
     "            box.innerHTML = h;\n            box.style.display = '';\n            this._kiKnopfStand();\n"
     "            box.querySelectorAll('input.af-ki-wahl').forEach(function (c) { c.checked = true; });\n"),
    # Befund Q14: was etwas oeffnet, ist nicht vorab angehakt
    ("Vorauswahl auch fuer neue Freigaben", "if (v.gueltig && v.oeffnet === false) self._kiWahl", "if (v.gueltig) self._kiWahl"),
    ("Vorauswahl bei fehlender Angabe", "if (v.gueltig && v.oeffnet === false) self._kiWahl", "if (v.gueltig && v.oeffnet !== true) self._kiWahl"),
]


def lauf(env_extra):
    env = dict(os.environ, **env_extra)
    p = subprocess.run(["node", str(WAECHTER)], capture_output=True, text=True, timeout=300, env=env)
    return p.returncode, p.stdout


def main():
    for f in (MODUL, WAECHTER):
        if not f.is_file():
            print(f"ABBRUCH: {f} fehlt")
            return 2
    rc, aus = lauf({})
    if rc != 0:
        print(f"ABBRUCH: Basislauf nicht gruen (rc={rc})\n{aus[-800:]}")
        return 2
    print("Basislauf gruen.")
    nicht = 0
    text = MODUL.read_text()
    with tempfile.TemporaryDirectory() as d:
        for name, alt, neu in VERFAELSCHUNGEN:
            if text.count(alt) != 1:
                print(f"  ABBRUCH: Stelle fuer '{name}' nicht eindeutig ({text.count(alt)}x)")
                return 2
            kopie = Path(d) / MODUL.name
            kopie.write_text(text.replace(alt, neu))
            rc, aus = lauf({"JARVIS_AUSGANGSFILTER_PRUEFLING": str(kopie)})
            if rc == 1 and "  FAIL " in aus:   # Absturz endet auch mit 1, misst aber nichts
                print(f"  ✓ {name}: erkannt ({aus.count('  FAIL ')} FAIL)")
            else:
                nicht += 1
                print(f"  ✗ {name}: NICHT erkannt (rc={rc})" + (f"\n{aus[-400:]}" if rc not in (0, 1) else ""))
    print(f"\n{len(VERFAELSCHUNGEN) - nicht}/{len(VERFAELSCHUNGEN)} erkannt")
    return 1 if nicht else 0


if __name__ == "__main__":
    sys.exit(main())
