"""Gegenprobe zu test_rechte_matrix_ui, Abschnitte 11 und 12 (Tabelle auf der
Seite statt im Popup, 2026-10-21; Einzellisten entfallen, 2026-11-02).

Dreht je EINE Zusage des Umbaus in einer Plattenkopie zurueck und erwartet FAILs
MIT Bilanzzeile; stellt danach byte-gleich wieder her (md5).

Gemessen werden die drei Stellen, an denen der Umbau etwas KAPUTT machen kann –
im Popup gab es sie nicht, weil der Bestand "beim Oeffnen" gelesen wurde:
  1. Kein Signal nach dem AD-Abruf  -> die Tabelle bleibt leer, ohne Fehler.
  2. Signal nur im Erfolgsfall      -> nach einem Abbruch ewig "laedt…".
  3. Keine Beobachtung der Bereiche -> ein spaet eingeblendeter Bereich fehlt.
  4. Nachladen wirft offene Haken weg (stiller Datenverlust).
  5. Der eigene Speicherlauf baut NICHT durch (der gespeicherte Stand kommt nie).
  6. "Verwerfen" nimmt nichts zurueck.
  7. Das Popup ist zurueck (Markup ohne #rmx-host).
Seit 2026-11-02 (Container "alte Benutzerberechtigungen" entfallen, Bestand in
window.AdRechte, Skill-Spalten ueber die Meldung aus app.js):
  8. Skill-Bereiche erscheinen ohne Meldung (nicht mehr fail-closed).
  9. Speichern schickt Freigaben auch ohne geladenen Bestand (leere Listen).
 10. Eine Fehlerantwort von ad_status gilt als geladener, leerer Bestand.
 11. Uebernehmen schreibt nicht in den Bestand.
 12. AdRechte nimmt unbekannte Kennungen still hin.
 13. Die Internet-Sperre steht wieder im Sicherheits-Reiter (seit 2026-11-28
     unter KI & System -> Firewall; dass sie DORT steht, prueft
     gegen_firewall_container_ui.py).

Exit 0 = alle beissen, 1 = mindestens eine zahnlos, 2 = Basis nicht gruen.
"""

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import hashlib, os, re, subprocess, sys
from pathlib import Path

W = Path(__file__).resolve().parent.parent
HTML = W / "frontend/settings.html"
RMX = W / "frontend/js/rechte_matrix.js"
AD = W / "frontend/js/settings_ad.js"
TEST = "test_rechte_matrix_ui.js"
# ⚠ DIE TESTDATEI SELBST GEHOERT IN DIE SICHERUNGSLISTE, auch wenn keine Probe
# sie anfasst – zweimal darauf hereingefallen (Register).
DATEIEN = [HTML, RMX, AD, W / "tests" / TEST]
md5 = lambda p: hashlib.md5(p.read_bytes()).hexdigest()
vorher = {p: md5(p) for p in DATEIEN}
sich = {p: p.read_bytes() for p in DATEIEN}
env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")


def lauf():
    r = subprocess.run(["node", str(W / "tests" / TEST)],
                       capture_output=True, text=True, env=env, timeout=300)
    m = re.search(r"(\d+) OK, (\d+) FAIL", r.stdout)
    return r.returncode, (int(m.group(2)) if m else None)


# (Name, [(Datei, Anker, Ersatz), …])
PROBEN = [
    ("kein Signal nach dem AD-Abruf", [
        (AD, "            document.dispatchEvent(new CustomEvent('jarvis-ad-geladen',\n"
             "                { detail: { ok: !!window._adGeladen } }));",
             "            void 0;"),
    ]),
    # ⚠ NUR IM ERFOLGSFALL GEMELDET: der haeufigste Fehler beim Nachruesten
    # eines Signals. Solange alles klappt, faellt nichts auf – nach einem
    # Abbruch steht die Anzeige ewig auf "laedt…" und behauptet einen Zustand,
    # den sie nicht kennt. Eine Zeile, syntaktisch sicher: eine Sabotage, die
    # die Datei zerlegt, laesst den Waechter abstuerzen und misst nichts.
    ("Signal nur im Erfolgsfall", [
        (AD, "            document.dispatchEvent(new CustomEvent('jarvis-ad-geladen',",
             "            if (window._adGeladen) document.dispatchEvent(new CustomEvent('jarvis-ad-geladen',"),
    ]),
    ("Bereiche werden nicht beobachtet", [
        (RMX, "        aufbauen();\n        sichtbarkeitBeobachten();",
              "        aufbauen();"),
    ]),
    ("Nachladen wirft offene Haken weg", [
        (RMX, "        if (aenderungen()) {\n"
              "            fussAktualisieren();\n"
              "            status(T('rmx.reloaded_pending'), true);\n"
              "            return;\n"
              "        }\n",
              ""),
    ]),
    ("der eigene Speicherlauf baut nicht durch", [
        (RMX, "        _eigenerSpeicherlauf = true;\n        var ok = await window._adSave();",
              "        var ok = await window._adSave();"),
    ]),
    ("Verwerfen nimmt nichts zurueck", [
        (RMX, "el('rmx-cancel').addEventListener('click', function () { aufbauen(); });",
              "el('rmx-cancel').addEventListener('click', function () { /* nichts */ });"),
    ]),
    ("das Popup ist zurueck (kein #rmx-host im Markup)", [
        (HTML, '<div class="rmx-inline" id="rmx-host"></div>',
               '<div class="rmx-inline"></div>'),
    ]),
    ("Skill-Bereiche ohne Meldung sichtbar", [
        (RMX, "return !b.skill || an[b.sub] === true;", "return true;"),
    ]),
    ("Freigaben auch ohne geladenen Bestand im Koerper", [
        (AD, "        if (window._adGeladen) {\n            FREIGABEN.forEach(",
             "        if (true) {\n            FREIGABEN.forEach("),
    ]),
    ("Fehlerantwort von ad_status gilt als geladen", [
        (AD, "            // Bestand – und das naechste Speichern loeschte jede Freigabe.\n"
             "            if (!r.ok) throw new Error('HTTP ' + r.status);\n",
             "            // Bestand – und das naechste Speichern loeschte jede Freigabe.\n"),
    ]),
    ("Uebernehmen schreibt nicht in den Bestand", [
        (RMX, "window.AdRechte.setzen(feldId(b, kind), liste.join(JOIN[kind]));", "void 0;"),
    ]),
    ("AdRechte nimmt unbekannte Kennungen still hin", [
        (AD, "lesen: function (feld) { _pruefe(feld); return", "lesen: function (feld) { return"),
    ]),
    ("Internet-Sperre wieder im Sicherheits-Reiter", [
        (HTML, "(prof-sect-fw). IDs sec-egress-* unveraendert. -->",
               "(prof-sect-fw). IDs sec-egress-* unveraendert. -->"
               '<details class="sec-sub" data-sub="egress"><summary><span>X</span></summary></details>'),
    ]),
]

rc_ende = 1
try:
    rc, f = lauf()
    if rc != 0 or f != 0:
        print(f"ABBRUCH: Basis {TEST} nicht gruen (rc={rc}, FAIL={f})")
        sys.exit(2)
    print("Basis gruen.")
    gut = 0
    for name, patches in PROBEN:
        neu, verfehlt = {}, []
        for datei, anker, ersatz in patches:
            txt = neu.get(datei, sich[datei].decode())
            if txt.count(anker) != 1:
                verfehlt.append(f"{datei.name}: {txt.count(anker)}x")
                continue
            neu[datei] = txt.replace(anker, ersatz, 1)
        if verfehlt:
            print(f"  VERFEHLT {name}: Anker {', '.join(verfehlt)}")
            continue
        for datei, txt in neu.items():
            datei.write_text(txt, encoding="utf-8")
        try:
            rc, f = lauf()
        finally:
            for datei in neu:
                datei.write_bytes(sich[datei])
        # ⚠ EIN ABSTURZ IST KEIN BISS: Exit 2 heisst "konnte nicht laufen" und
        # ist von einem Befund nicht zu unterscheiden.
        biss = rc == 1 and (f or 0) > 0
        gut += biss
        print(f"  {'OK     ' if biss else 'ZAHNLOS'} {name}: rc={rc} FAIL={f}")
    print(f"{gut} von {len(PROBEN)} beissen.")
    rc_ende = 0 if gut == len(PROBEN) else 1
finally:
    for p in DATEIEN:
        p.write_bytes(sich[p])
    print("byte-gleich:", all(md5(p) == vorher[p] for p in DATEIEN))
sys.exit(rc_ende)
