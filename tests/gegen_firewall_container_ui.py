#!/usr/bin/env python3
"""Gegenprobe zu tests/test_firewall_container_ui.js: beisst der Waechter?

Jede Probe sabotiert eine KOPIE von settings.html, app.js, security_incidents.js
oder i18n.js; der Waechter laedt sie ueber JARVIS_*_PRUEFLING. Die Repo-Dateien
bleiben unberuehrt (es wird nur gelesen).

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
WAECHTER = REPO / "tests" / "test_firewall_container_ui.js"
DATEIEN = {
    "html": ("JARVIS_SETTINGS_PRUEFLING", REPO / "frontend" / "settings.html"),
    "app": ("JARVIS_APP_PRUEFLING", REPO / "frontend" / "js" / "app.js"),
    "secinc": ("JARVIS_SECINC_PRUEFLING", REPO / "frontend" / "js" / "security_incidents.js"),
    "i18n": ("JARVIS_I18N_PRUEFLING", REPO / "frontend" / "js" / "i18n.js"),
}

# (Name, Datei, alt, neu, erwartete Trefferzahl des Ankers)
PROBEN = [
    ("Container ohne eigenen Kopf", "html",
     'id="prof-sect-fw-hdr"', 'id="prof-sect-fw-hdr-alt"', 1),
    ("Titel ohne i18n-Schluessel", "html",
     '<h3 data-i18n="profile.section_firewall">Firewall</h3>', "<h3>Firewall</h3>", 1),
    ("Container startet aufgeklappt", "html",
     '<div id="prof-sect-fw-body" class="kb-collapse-body" style="display:none;">',
     '<div id="prof-sect-fw-body" class="kb-collapse-body">', 1),
    ("RDP-Schalter zurueck in den System-Einstellungen", "html",
     '<div id="prof-sect-tuning-body" class="kb-collapse-body" style="display:none;">',
     '<div id="prof-sect-tuning-body" class="kb-collapse-body" style="display:none;"><div id="rdp-schalter"></div>', 1),
    ("Internet-Sperre doppelt im Sicherheits-Reiter", "html",
     "(prof-sect-fw). IDs sec-egress-* unveraendert. -->",
     "(prof-sect-fw). IDs sec-egress-* unveraendert. -->"
     '<details class="sec-sub" data-sub="egress"><button id="sec-egress-setup"></button></details>', 1),
    # Seit 2026-12-11 traegt der Kopf des Unter-Containers die Ueberschrift
    ("Gruppe Internet-Sperre ohne Ueberschrift", "html",
     '<h4 data-i18n="fw.egress_titel">', '<h4>', 1),
    ("Unter-Container RDP startet offen", "html",
     '<div id="prof-sub-rdp-body" class="kb-collapse-body" style="display:none;">',
     '<div id="prof-sub-rdp-body" class="kb-collapse-body">', 1),
    ("Ausgangsfilter lose im Container", "html",
     '<div id="prof-sub-af-body" class="kb-collapse-body" style="display:none;">',
     '<div id="prof-sub-af-body" class="kb-collapse-body" style="display:none;"></div><div>', 1),
    ("Unter-Container Ausgangsfilter klappt nicht", "app",
     "                { hdr: 'prof-sub-af-hdr', body: 'prof-sub-af-body', tog: 'prof-sub-af-tog' },\n", "", 1),
    ("SSH-Netze in den Firewall-Container verschoben", "html",
     '<div id="prof-sect-fw-body" class="kb-collapse-body" style="display:none;">',
     '<div id="prof-sect-fw-body" class="kb-collapse-body" style="display:none;"><div id="sec-ssh-n-test-kopie"></div>', 1),
    ("Container klappt nicht ueber _initProfilesCollapse", "app",
     "                { hdr: 'prof-sect-fw-hdr', body: 'prof-sect-fw-body', tog: 'prof-sect-fw-tog' },\n", "", 1),
    ("Klick auf den Reiter laedt die Sperre nicht", "app",
     "                    if (window.SecurityIncidents && window.SecurityIncidents.onShowFirewall) "
     "window.SecurityIncidents.onShowFirewall();\n", "", 1),
    ("Voreingestelltes Oeffnen laedt die Sperre nicht", "app",
     "(security_incidents.js)\n"
     "            if (window.SecurityIncidents && window.SecurityIncidents.onShowFirewall) "
     "window.SecurityIncidents.onShowFirewall();\n", "(security_incidents.js)\n", 1),
    ("onShowFirewall laedt nichts", "secinc",
     "this._fwGezeigt = true; this.loadEgress(false); },", "this._fwGezeigt = true; },", 1),
    ("onShowFirewall verdrahtet die Knoepfe nicht", "secinc",
     "onShowFirewall: function () { this._bind();", "onShowFirewall: function () {", 1),
    ("Sprachwechsel laedt die Sperre nicht neu", "secinc",
     "                if (Mgr._fwGezeigt) Mgr.loadEgress(false);\n", "", 1),
    ("Sicherheits-Reiter fragt die Sperre weiter ab", "secinc",
     "            // Die Internet-Egress-Sperre laedt seit 2026-11-28 onShowFirewall\n",
     "            Mgr.loadEgress(false);\n", 1),
    ("Hinweis verweist wieder auf die Tabelle oben", "i18n",
     "Ergänzt die Internet-Freigabe (Sicherheit → Berechtigungen zuweisen, Spalte „Internet“) um eine",
     "Ergänzt die Internet-Freigabe in der Tabelle oben um eine", 1),
    ("Funktionsbeschreibung nennt den alten Ort", "i18n",
     "Bedienung unter <i>KI &amp; System → Firewall</i>.",
     "Bedienung unter <i>Sicherheit → Berechtigungen → Internet-Sperre (Firewall)</i>.", 1),
    ("Titel fehlt im EN-Block", "i18n",
     "        'profile.section_firewall': 'Firewall',\n        'fw.egress_titel':          'Internet block",
     "        'fw.egress_titel':          'Internet block", 1),
]


def waechter(kopien):
    env = dict(os.environ)
    for art, pfad in kopien.items():
        env[DATEIEN[art][0]] = str(pfad)
    p = subprocess.run(["timeout", "120", "node", str(WAECHTER)], env=env, capture_output=True, text=True)
    return p.returncode, sum(1 for z in p.stdout.splitlines() if z.startswith("  ✗"))


def main():
    original = {art: pfad.read_text(encoding="utf-8") for art, (_, pfad) in DATEIEN.items()}
    tmp = Path(tempfile.mkdtemp(prefix="gegen_firewall_container_ui_"))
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
                print("  PROBE KAPUTT  %-52s Anker %d statt %d Treffer" % (name, text.count(alt), n))
                stumm += 1
                continue
            kopie = tmp / ("probe_" + art)
            kopie.write_text(text.replace(alt, neu), encoding="utf-8")
            rc, f = waechter(dict(basis, **{art: kopie}))
            if rc == 1 and f > 0:
                print("  beisst        %-52s %d FAIL" % (name, f))
            else:
                print("  STUMM         %-52s Exit %d, %d FAIL" % (name, rc, f))
                stumm += 1
        print("ERGEBNIS: %d von %d Proben beissen" % (len(PROBEN) - stumm, len(PROBEN)))
        return 0 if stumm == 0 else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
