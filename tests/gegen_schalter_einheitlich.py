#!/usr/bin/env python3
"""Gegenprobe zu tests/test_schalter_einheitlich.js: beisst der Waechter?

Jede Probe sabotiert eine KOPIE von settings.html oder security_incidents.js;
der Waechter laedt sie ueber JARVIS_*_PRUEFLING. Die Repo-Dateien bleiben
unberuehrt (es wird nur gelesen).

Exit 0 = alle Proben beissen, 1 = mindestens eine stumm, 2 = konnte nicht laufen.
"""

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
WAECHTER = REPO / "tests" / "test_schalter_einheitlich.js"
DATEIEN = {
    "html": ("JARVIS_SETTINGS_PRUEFLING", REPO / "frontend" / "settings.html"),
    "secinc": ("JARVIS_SECINC_PRUEFLING", REPO / "frontend" / "js" / "security_incidents.js"),
}

# (Name, Datei, alt, neu, erwartete Trefferzahl des Ankers)
PROBEN = [
    ("Internet-Sperre ohne Schalter", "html",
     '<input type="checkbox" id="sec-egress-an" disabled />', '', 1),
    ("Beschriftung des Ausgangsfilter-Schalters ohne i18n", "html",
     'data-i18n="af.schalter"', 'data-x="af.schalter"', 1),
    ("alter Aus-Knopf der Internet-Sperre zurueck", "html",
     '<button type="button" id="sec-egress-verify"',
     '<button type="button" id="sec-egress-teardown" class="sec-btn danger">Deaktivieren</button>'
     '<button type="button" id="sec-egress-verify"', 1),
    ("alter Einschalt-Knopf des Brokers zurueck (andere id)", "html",
     '<button type="button" id="sec-broker-refresh"',
     '<button type="button" id="sec-broker-ein" data-i18n="security.broker_setup">x</button>'
     '<button type="button" id="sec-broker-refresh"', 1),
    ("Sicherheitsupdates-Schalter ohne Schalterzeile", "html",
     'Reparieren nur im eingeschalteten Zustand. -->\n                                            <div class="jv-schalter-zeile">',
     'Reparieren nur im eingeschalteten Zustand. -->\n                                            <div style="display:flex;">', 1),
    ("Einstellungs-Kaestchen wieder als einfaches Kaestchen", "html",
     '<div class="jv-schalter-zeile"><label class="toggle-switch"><input type="checkbox" id="sap-verify-ssl" checked />'
     '<span class="toggle-slider"></span></label><span class="jv-schalter-text">SSL-Zertifikat prüfen</span></div>',
     '<label class="checkbox-group"><input type="checkbox" id="sap-verify-ssl" checked><span>SSL-Zertifikat prüfen</span></label>', 1),
    ("Inline-Groesse am Kaestchen kehrt zurueck", "html",
     'id="sec-guard-llm" />', 'id="sec-guard-llm" style="width:16px;height:16px;" />', 1),
    ("Schalter ohne Beschriftungstext", "html",
     'data-i18n="jlarch.aktiv">Diese Konfiguration einschalten</span>', 'data-i18n="jlarch.aktiv"></span>', 1),
    ("Ausnahme verweist auf ein Kaestchen, das es nicht mehr gibt", "html",
     'id="sup-cf-personal"', 'id="sup-cf-persoenlich-neu"', 1),
    ("zweiter Schalter im Broker-Container", "html",
     '<button type="button" id="sec-brkdoc-btn"',
     '<label class="toggle-switch"><input type="checkbox"><span class="toggle-slider"></span></label>'
     '<button type="button" id="sec-brkdoc-btn"', 1),
    ("Schalter startet bedienbar", "html",
     'id="sec-unatt-an" disabled />', 'id="sec-unatt-an" />', 1),
    ("abgelehnte Rueckfrage: Internet-Sperre springt nicht zurueck", "secinc",
     "if (!window.confirm(frage)) { Mgr._schalterZurueck('sec-egress-an'); return; }",
     "if (!window.confirm(frage)) { return; }", 1),
    ("Internet-Sperre laedt nach der Aktion nicht neu", "secinc",
     ".then(function () { Mgr._schalterFrei('sec-egress-an'); Mgr.loadEgress(false); });",
     ".then(function () { Mgr._schalterFrei('sec-egress-an'); });", 1),
    ("Sicherheitsupdates: Ausschalten ruft Einschalten", "secinc",
     "Mgr.setupUnattended(true) : Mgr.teardownUnattended())",
     "Mgr.setupUnattended(true) : Mgr.setupUnattended(true))", 1),
    ("Sicherheitsupdates: Schalter folgt dem Server nicht", "secinc",
     "Mgr._schalterZeigen('sec-unatt-an', !!d.enabled, true);",
     "Mgr._schalterZeigen('sec-unatt-an', false, true);", 1),
    ("Broker: nach Fehlschlag kein Neuladen", "secinc",
     "var finish = function () { Mgr._schalterFrei(btnId); Mgr.loadBroker(); };",
     "var finish = function () { Mgr._schalterFrei(btnId); };", 1),
    ("Broker-Schalter nicht verdrahtet", "secinc",
     "Mgr._schalterBinden('sec-broker-an', function (an) {",
     "Mgr._schalterBinden('sec-broker-x', function (an) {", 1),
    ("Schalter zeigt den Server-Stand nicht", "secinc",
     "            cb.checked = !!an;\n", "", 1),
    ("Schalter ohne Zustand bleibt bedienbar", "secinc",
     "cb.disabled = !bedienbar || cb.getAttribute('data-belegt') === '1';",
     "cb.disabled = cb.getAttribute('data-belegt') === '1';", 1),
]


def waechter(kopien):
    env = dict(os.environ)
    for art, pfad in kopien.items():
        env[DATEIEN[art][0]] = str(pfad)
    p = subprocess.run(["timeout", "120", "node", str(WAECHTER)], env=env, capture_output=True, text=True)
    return p.returncode, sum(1 for z in p.stdout.splitlines() if z.startswith("  FAIL"))


def main():
    original = {art: pfad.read_text(encoding="utf-8") for art, (_, pfad) in DATEIEN.items()}
    tmp = Path(tempfile.mkdtemp(prefix="gegen_schalter_einheitlich_"))
    try:
        basis = {}
        for art, text in original.items():
            basis[art] = tmp / ("basis_" + art)
            basis[art].write_text(text, encoding="utf-8")
        rc, f = waechter(basis)
        if rc != 0 or f != 0:
            print("ABBRUCH: Basislauf nicht gruen (Exit %d, %d FAIL) – keine Probe deutbar" % (rc, f))
            return 2
        print("Basislauf gruen")
        stumm = 0
        for name, art, alt, neu, n in PROBEN:
            text = original[art]
            if text.count(alt) != n:
                print("  PROBE KAPUTT  %-58s Anker %d statt %d Treffer" % (name, text.count(alt), n))
                stumm += 1
                continue
            kopie = tmp / ("probe_" + art)
            kopie.write_text(text.replace(alt, neu), encoding="utf-8")
            rc, f = waechter(dict(basis, **{art: kopie}))
            if rc == 1 and f > 0:
                print("  beisst        %-58s %d FAIL" % (name, f))
            else:
                print("  STUMM         %-58s Exit %d, %d FAIL" % (name, rc, f))
                stumm += 1
        print("ERGEBNIS: %d von %d Proben beissen" % (len(PROBEN) - stumm, len(PROBEN)))
        return 0 if stumm == 0 else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
