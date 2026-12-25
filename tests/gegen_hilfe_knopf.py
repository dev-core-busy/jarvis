#!/usr/bin/env python3
"""Gegenproben zu test_hilfe_knopf_ui.js: beisst jede Zusage einzeln?

Arbeitet nur auf Kopien in einem Wegwerfordner, nie im Arbeitsbaum. Biss = Exit 1
mit Bilanz und mindestens einem FAIL; ein Absturz zaehlt nicht.

    python3 tests/gegen_hilfe_knopf.py
"""
import concurrent.futures
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# Schreibschutz (2026-11-18): Regeln und Vorfall in tests/lib/schreibschutz.py.
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

ROOT = Path(__file__).resolve().parent.parent
BR = "frontend/js/branding.js"
KNOPF = re.compile(r'\n *<a class="jv-hilfe-btn.*?</a>', re.S)


def ersetze(alt, neu):
    def f(t):
        assert t.count(alt) == 1, "Sabotage trifft %dx" % t.count(alt)
        return t.replace(alt, neu)
    return f


def ohne_knopf(t):
    neu, n = KNOPF.subn("", t)
    assert n == 1, "Sabotage trifft %dx" % n
    return neu


def hinter_maximieren(t):
    m = KNOPF.search(t)
    assert m, "Sabotage trifft nicht"
    rest = t[:m.start()] + t[m.end():]
    i = rest.index("</button>", rest.index('id="jv-max"')) + len("</button>")
    return rest[:i] + m.group(0) + rest[i:]


def hinter_sprachausgabe(t):
    m = KNOPF.search(t)
    assert m, "Sabotage trifft nicht"
    rest = t[:m.start()] + t[m.end():]
    i = rest.index("</button>", rest.index('id="btn-tts-chat"')) + len("</button>")
    return rest[:i] + m.group(0) + rest[i:]


PROBEN = [("Knopf fehlt: /%s" % s, "frontend/%s.html" % s, ohne_knopf)
          for s in ("chat", "userchat", "support", "sap", "vemas", "email", "excel", "tracks", "sql",
                    "muster", "jira_addon", "confluence_addon", "ai_mouse", "feedback", "wissen",
                    "supportagent", "api", "wissensgraph")] + [
    ("neue Kachel ohne Hilfe-Knopf", "frontend/portal.html",
     lambda t: t.replace('<a class="pt-card" href="/chat">',
                         '<a class="pt-card" href="/neu"></a><a class="pt-card" href="/chat">', 1)),
    ("Chat: Knopf nicht hinter der Sprachwahl", "frontend/chat.html", hinter_sprachausgabe),
    ("falsches Kapitel", "frontend/sql.html", ersetze('data-handbuch="10. ', 'data-handbuch="9. ')),
    ("steht rechts vom Maximieren-Knopf", "frontend/wissen.html", hinter_maximieren),
    ("startet sichtbar", "frontend/muster.html", ersetze('"jv-hilfe-btn hidden"', '"jv-hilfe-btn"')),
    ("nicht uebersetzbar", "frontend/tracks.html", ersetze('data-i18n="common.help" ', "")),
    ("Rueckgriff auf die Seite moeglich", "frontend/support.html",
     lambda t: KNOPF.sub(lambda m: m.group(0).replace("noopener noreferrer", "opener"), t)),
    ("Sprungmarke fehlt", BR, ersetze("if (abschnitt) u.hash = ", "if (false) u.hash = ")),
    ("bleibt ohne Handbuch stehen", BR,
     ersetze("a.classList.toggle('hidden', !ziel);", "a.classList.remove('hidden');")),
    ("haengt am eingeschalteten Branding", BR,
     ersetze("(b && b.manual_url) || ''", "(b && b.active && b.manual_url) || ''")),
]


def lauf(probe):
    name, datei, sabotage = probe
    with tempfile.TemporaryDirectory(prefix="gegen-hilfe-") as tmp:
        z = Path(tmp)
        (z / "frontend/js").mkdir(parents=True)
        for q in (ROOT / "frontend").glob("*.html"):
            shutil.copy2(q, z / "frontend" / q.name)
        shutil.copy2(ROOT / BR, z / BR)
        shutil.copy2(ROOT / "frontend/js/sitzung.js", z / "frontend/js/sitzung.js")
        shutil.copytree(ROOT / "tests/lib", z / "tests/lib")
        shutil.copy2(ROOT / "tests/test_hilfe_knopf_ui.js", z / "tests")
        if datei:
            p = z / datei
            alt = p.read_text(encoding="utf-8")
            try:
                neu = sabotage(alt)
            except AssertionError as e:
                return name, False, str(e)
            if neu == alt:
                return name, False, "Sabotage aendert nichts"
            p.write_text(neu, encoding="utf-8")
        umg = dict(os.environ)
        umg.setdefault("JSDOM_PATH", str(ROOT / "node_modules/jsdom"))
        r = subprocess.run(["node", str(z / "tests/test_hilfe_knopf_ui.js")],
                           capture_output=True, text=True, timeout=120, env=umg)
    m = re.search(r"Ergebnis: (\d+) OK, (\d+) FAIL", r.stdout)
    if not m:
        return name, False, "keine Bilanz, Exit %d: %s" % (r.returncode, (r.stdout + r.stderr)[-200:])
    return name, (r.returncode == 1 and int(m[2]) > 0) if datei else r.returncode == 0, m[0]


def main():
    name, gruen, info = lauf(("Basislauf", None, None))
    if not gruen:
        print("ABBRUCH: Basislauf nicht gruen – %s" % info)
        return 2
    print("Basislauf gruen – %s" % info)
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        erg = list(pool.map(lauf, PROBEN))
    for name, biss, info in erg:
        print("  %s %s – %s" % ("✓" if biss else "✗", name, info))
    n = sum(1 for e in erg if e[1])
    print("Ergebnis: %d/%d Proben beissen" % (n, len(erg)))
    return 0 if n == len(erg) else 1


if __name__ == "__main__":
    sys.exit(main())
