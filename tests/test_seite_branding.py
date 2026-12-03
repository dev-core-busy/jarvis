#!/usr/bin/env python3
"""Jede Seite, die die Akzentfarbe benutzt, laedt auch das Branding (2026-12-03).

ANLASS: Die Bestaetigungsseite der IdP-Anmeldung (``/idp-bestaetigen``, AI-Maus
und Browser-Erweiterung) lud ``theme.css``, aber kein ``branding.js``. Ihr
Anmelden-Knopf (``var(--accent)``) trug deshalb das Standard-Lila statt der
Markenfarbe – gemeldet als "ungebrandetes Bestaetigungsfenster".

DIE REGEL: Eine HTML-Seite unter ``frontend/``, die ``theme.css`` laedt und
irgendwo ``var(--accent…)`` benutzt (eigenes <style> oder die geteilten Klassen),
bindet ``/static/js/branding.js`` per <script src> ein. Gemessen werden die
Tags ueber einen HTML-Parser, nicht das Vorkommen des Wortes (ein Kommentar
"ohne branding.js" darf nicht zaehlen).

AUSNAHMEN mit Grund:
  - ``addin/idp-fertig.html``: Durchreiche im Office-Dialog, zeigt nur kurz
    einen Kreis und benutzt keine Akzentfarbe (faellt damit ohnehin nicht unter
    die Regel; steht hier, damit eine spaetere Akzentfarbe dort auffaellt).
  - ``support-api.html``: API-Beschreibung mit eigenem Farbschema in eigenem
    <style>, laedt theme.css nicht.

    python3 tests/test_seite_branding.py   Exit 0 gruen, 1 Befund, 2 konnte nicht laufen
"""
import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRONT = ROOT / "frontend"

ok = fail = 0


def pruefe(b, text, detail=""):
    global ok, fail
    if b:
        ok += 1
        print("  ✓ " + text)
    else:
        fail += 1
        print("  ✗ " + text + (" – " + detail if detail else ""))


class Einbindungen(HTMLParser):
    """Sammelt <script src> und <link href> – Kommentare zaehlen nicht."""

    def __init__(self):
        super().__init__()
        self.skripte = []
        self.links = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "script" and a.get("src"):
            self.skripte.append(a["src"].split("?")[0])
        if tag == "link" and a.get("href"):
            self.links.append(a["href"].split("?")[0])


def einbindungen(text):
    p = Einbindungen()
    p.feed(text)
    return p


# Positivkontrolle der Messmethode: Kommentar zaehlt nicht, Tag zaehlt.
_k = einbindungen('<!-- <script src="/static/js/branding.js"></script> -->'
                  '<script src="/static/js/branding.js?v=1"></script>')
_n = einbindungen('<!-- <script src="/static/js/branding.js"></script> -->')
if _k.skripte != ["/static/js/branding.js"] or _n.skripte:
    print("ABBRUCH (konnte nicht laufen): Parser misst Einbindungen falsch")
    sys.exit(2)

seiten = sorted(p for p in FRONT.rglob("*.html")
                if "vendor" not in p.parts and "node_modules" not in p.parts)
if not any(p.name == "idp-bestaetigen.html" for p in seiten):
    print("ABBRUCH (konnte nicht laufen): idp-bestaetigen.html nicht gefunden")
    sys.exit(2)

geprueft = 0
print("\nSeiten mit Akzentfarbe laden branding.js:")
for p in seiten:
    text = p.read_text(encoding="utf-8")
    e = einbindungen(text)
    if "/static/css/theme.css" not in e.links:
        continue
    # Akzentfarbe im eigenen Markup ODER die Seite nutzt Klassen aus theme.css,
    # die sie tragen – Letzteres ist praktisch jede Seite mit Knoepfen. Gemessen
    # wird deshalb nur, ob theme.css geladen ist UND die Seite Akzent benutzt.
    if "var(--accent" not in text and "btn" not in text and "<button" not in text:
        continue
    geprueft += 1
    rel = p.relative_to(FRONT).as_posix()
    pruefe("/static/js/branding.js" in e.skripte, rel,
           "laedt theme.css, aber kein branding.js – Markenfarbe fehlt")

pruefe(geprueft >= 10, "genug Seiten erfasst (%d)" % geprueft)

print("\nErgebnis: %d OK, %d FAIL" % (ok, fail))
sys.exit(0 if fail == 0 else 1)
