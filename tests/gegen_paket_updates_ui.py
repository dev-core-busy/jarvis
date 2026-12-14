#!/usr/bin/env python3
"""Gegenprobe zu tests/test_paket_updates_ui.js: beisst der Waechter?

Jede Probe sabotiert eine KOPIE von frontend/js/security_incidents.js; der
Waechter laedt sie ueber JARVIS_SECINC_PRUEFLING. Die Repo-Datei bleibt
unberuehrt.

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
MODUL = REPO / "frontend" / "js" / "security_incidents.js"
WAECHTER = REPO / "tests" / "test_paket_updates_ui.js"

PROBEN = [
    ("Neustart-Knopf auch fuer gesperrte Dienste", "                        if (x.neustartbar) {", "                        if (true) {", 1),
    ("Knopf ohne Kennung", "ue.setAttribute('data-kennung', z.kennung || '');", "ue.setAttribute('data-kennung', '');", 1),
    ("Pfad als HTML", "h += '<tr><td class=\"sec-aide-pfad\"><code>' + esc(e.pfad) + '</code>",
     "h += '<tr><td class=\"sec-aide-pfad\"><code>' + e.pfad + '</code>", 1),
    ("KI-Text als HTML", "(e.ki ? esc(e.ki) :", "(e.ki ? e.ki :", 1),
    ("Tabelle ohne KI-Spalte", "                + '<th>' + esc(T('security.aide_sp_ki', 'Einschätzung der KI')) + '</th>'\n", "", 1),
    ("Knopf traegt den Abdruck der ersten Zeile", "data-aide-eintrag=\"' + esc(e.id) + '\"",
     "data-aide-eintrag=\"' + esc(z.offen[0].id) + '\"", 1),
    ("Knopf auch ohne Abdruck", "(e.id ? '<button", "(true ? '<button", 1),
    ("Einzelknopf nicht verdrahtet", "if (b && !b.disabled) Mgr.aideEintragUebernehmen(", "if (false) Mgr.aideEintragUebernehmen(", 1),
    ("Einzeluebernahme ohne Rueckfrage", "            if (!window.confirm(frage)) return;\n            // Freigabe-Code: der Broker prueft ihn (Befund Q6)",
     "            // Freigabe-Code: der Broker prueft ihn (Befund Q6)", 1),
    ("Einzeluebernahme ohne Kennung", "{ kennung: z.kennung || '', eintrag: eintrag, nachweis: code }",
     "{ eintrag: eintrag, nachweis: code }", 1),
    # Befund Q6 (2026-12-14): Uebernahmen nur mit Freigabe-Code
    ("Q6: Einzeluebernahme ohne Code", "eintrag: eintrag, nachweis: code }", "eintrag: eintrag }", 1),
    ("Q6: Uebernahme ohne Code", "{ kennung: kennung, nachweis: code }", "{ kennung: kennung }", 1),
    ("Q6: Abbruch des Codes sendet trotzdem", "            var code = Mgr._freigabeCode();\n            if (code === null) return;\n"
     "            Mgr._postJson('/api/security/aide/uebernehmen'",
     "            var code = Mgr._freigabeCode();\n            Mgr._postJson('/api/security/aide/uebernehmen'", 1),
    # Schalter "Integritaetspruefung aktiv" (2026-12-14)
    ("Schalter: Ausschalten ohne Code", "            if (!an) {\n                var code = Mgr._freigabeCode();",
     "            if (false) {\n                var code = Mgr._freigabeCode();", 1),
    ("Schalter: Code beim Einschalten", "            if (!an) {\n                var code = Mgr._freigabeCode();",
     "            if (true) {\n                var code = Mgr._freigabeCode();", 1),
    ("Schalter: Abbruch stellt nicht zurueck", "function zurueck() { if (schalter) schalter.checked = !an; }",
     "function zurueck() {}", 1),
    ("Schalter: nicht verdrahtet", "Mgr.aideSchalten(aideAn.checked); });", "void 0; });", 1),
    ("Schalter: Zustand nicht gezeigt", "                schalter.checked = aktiv;\n", "", 1),
    ("Schalter: ausgeschaltet wie eingeschaltet", "            if (!aktiv) {\n                var pk = $('sec-aide-pruefen');",
     "            if (false) {\n                var pk = $('sec-aide-pruefen');", 1),
    ("Einzeln uebernommene nicht gezeigt",
     "\n                + block(T('security.aide_einzeln_erledigt', 'Einzeln übernommen ({n})').replace('{n}', einzeln.length), einzeln);",
     ";", 1),
    ("Einspielen immer aktiv", "if (ein) ein.disabled = !pakete.length;", "if (ein) ein.disabled = false;", 1),
    ("Uebernehmen-Knopf immer sichtbar", "            if (ue) ue.style.display = 'none';\n", "", 1),
    ("Updates beim Oeffnen nicht geladen", " this.loadCve(); this.loadUpdates(); },", " this.loadCve(); },", 1),
    ("Ladefehler laesst Einspielen aktiv", "                if (ein) ein.disabled = true;\n", "", 1),
    # Drehender Kreis bei laufenden Vorgaengen (gemeldet 2026-11-25)
    ("AIDE laeuft mit Statuspunkt statt Kreis", "h += _kreisel() + esc(T('security.aide_laeuft'",
     "h += _P('warn') + esc(T('security.aide_laeuft'", 1),
    ("Laufmeldung im Knopf ohne Kreis", "if (!o.symbol) btn.innerHTML = _kreisel() + esc(o.busy);",
     "if (!o.symbol) btn.textContent = o.busy;", 1),
    ("Laufmeldung im Ergebniskasten ohne Kreis", "out.innerHTML = _kreisel() + esc(o.busy);", "out.textContent = o.busy;", 1),
    ("Trockenlauf ohne Kreis", "if (box) box.innerHTML = _kreisel() + esc(T('security.unatt_dryrun_wait',",
     "if (box) box.innerHTML = esc(T('security.unatt_dryrun_wait',", 1),
    ("Kreis ohne die gemeinsame Gestalt", """return '<span class="jv-pkg-spin" aria-hidden="true"></span>';""",
     """return '<span class="jv-spin" aria-hidden="true"></span>';""", 1),
]
SETTINGS = REPO / "frontend" / "settings.html"
# Proben an der Lage im Markup (Container seit 2026-11-24)
PROBEN_HTML = [
    ("Container ohne eigenen Kopf (wieder in den System-Einstellungen)",
     'id="prof-sect-pakete-hdr"', 'id="prof-sect-pakete-hdr-alt"', 1),
    ("Titel ohne i18n-Schluessel", '<h3 data-i18n="profile.section_pakete">', "<h3>", 1),
    # Seit 2026-12-11 traegt der Unter-Container die Ueberschrift
    ("AIDE-Gruppe ohne eigene Ueberschrift", '<h4 data-i18n="security.section_aide">', '<h4>', 1),
    ("Unter-Container startet offen", '<div id="prof-sub-upd-body" class="kb-collapse-body" style="display:none;">',
     '<div id="prof-sub-upd-body" class="kb-collapse-body">', 1),
    ("Gruppe lose im Container", '<div class="kb-unterabschnitt">\n                                    <div class="kb-section-header kb-collapse-header is-collapsed" id="prof-sub-aide-hdr">',
     '<div class="tuning-group"></div><div class="kb-unterabschnitt">\n                                    <div class="kb-section-header kb-collapse-header is-collapsed" id="prof-sub-aide-hdr">', 1),
]


def waechter(modul, settings=None):
    env = dict(os.environ, JARVIS_SECINC_PRUEFLING=str(modul))
    if settings:
        env["JARVIS_SETTINGS_PRUEFLING"] = str(settings)
    p = subprocess.run(["timeout", "90", "node", str(WAECHTER)], env=env, capture_output=True, text=True)
    return p.returncode, sum(1 for z in p.stdout.splitlines() if z.startswith("  ✗"))


def main():
    original = MODUL.read_text(encoding="utf-8")
    tmp = Path(tempfile.mkdtemp(prefix="gegen_paket_updates_ui_"))
    try:
        basis = tmp / "basis.js"
        basis.write_text(original, encoding="utf-8")
        rc, f = waechter(basis)
        if rc != 0:
            print("ABBRUCH: Basislauf nicht gruen (Exit %d, %d FAIL) – keine Probe deutbar" % (rc, f))
            return 2
        print("Basislauf gruen")
        stumm = 0
        for name, alt, neu, n in PROBEN:
            if original.count(alt) != n:
                print("  PROBE KAPUTT  %-42s Anker %d statt %d Treffer" % (name, original.count(alt), n))
                stumm += 1
                continue
            kopie = tmp / "probe.js"
            kopie.write_text(original.replace(alt, neu), encoding="utf-8")
            rc, f = waechter(kopie)
            if rc == 1 and f > 0:
                print("  beisst        %-42s %d FAIL" % (name, f))
            else:
                print("  STUMM         %-42s Exit %d, %d FAIL" % (name, rc, f))
                stumm += 1
        html = SETTINGS.read_text(encoding="utf-8")
        for name, alt, neu, n in PROBEN_HTML:
            if html.count(alt) != n:
                print("  PROBE KAPUTT  %-42s Anker %d statt %d Treffer" % (name, html.count(alt), n))
                stumm += 1
                continue
            kopie = tmp / "settings.html"
            kopie.write_text(html.replace(alt, neu), encoding="utf-8")
            rc, f = waechter(basis, kopie)
            if rc == 1 and f > 0:
                print("  beisst        %-42s %d FAIL" % (name, f))
            else:
                print("  STUMM         %-42s Exit %d, %d FAIL" % (name, rc, f))
                stumm += 1
        alle = len(PROBEN) + len(PROBEN_HTML)
        print("ERGEBNIS: %d von %d Proben beissen" % (alle - stumm, alle))
        return 0 if stumm == 0 else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
