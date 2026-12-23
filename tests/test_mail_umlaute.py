#!/usr/bin/env python3
"""Meldungen des E-Mail-Bereichs tragen echte Umlaute (Review 2026-12-23).

Die ASCII-Schreibweise gilt fuer Kommentare und Docstrings, nicht fuer Texte, die ein
Benutzer liest. Gemessen am Syntaxbaum: jeder Text in einem ``raise`` und jeder
``hinweis=`` der Module unten. Anweisungen an das Modell und Journalzeilen gehoeren
nicht dazu – sie stehen in anderen Ausdruecken.

Exit 0 = bestanden, 1 = Befund, 2 = konnte nicht laufen.
"""
import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODULE = sorted((ROOT / "backend").glob("mail_*.py")) + [ROOT / "backend/adressbuch.py",
                                                        ROOT / "skills/email/main.py"]
# Wortstaemme in Umschrift; "ue"/"ae"/"oe" allein waere falsch (neue, aktuell, Israel).
UMSCHRIFT = re.compile(
    r"[Ff]uer\b|[Uu]eber|[Pp]ruef|[Ww]aehl|loesch|aender|[Kk]oenn|moegl|gueltig|"
    r"laesst|laeuft|naechst|rueck|gehoer|oeffn|haeng|groess|fueg|hoechst|[Dd]omaen|chluessel|woerter|"
    r"mpfaeng|faell|\bwaer|kuerzt|flaeche|staendig|spraech|druecklich|staetig|schuetz")


def texte(quelle: str) -> list:
    """(Zeile, Text) jedes Meldungstexts: alles unter ``raise`` und unter ``hinweis=``."""
    erg = []
    for n in ast.walk(ast.parse(quelle)):
        wurzel = n if isinstance(n, ast.Raise) else (
            n.value if isinstance(n, ast.keyword) and n.arg == "hinweis" else None)
        if wurzel is not None:
            erg += [(k.lineno, k.value) for k in ast.walk(wurzel)
                    if isinstance(k, ast.Constant) and isinstance(k.value, str) and " " in k.value.strip()]
    return erg


def befunde(quelle: str) -> list:
    return [(z, t) for z, t in texte(quelle) if UMSCHRIFT.search(t)]


def main() -> int:
    ok = fail = 0

    def check(name, bed, info=""):
        nonlocal ok, fail
        ok, fail = (ok + 1, fail) if bed else (ok, fail + 1)
        print(("  OK   " if bed else "  FAIL ") + name + ("" if bed else f"  -> {info}"))

    probe = ('"""prueft fuer alle"""\ndef f(x):\n    # ungueltig\n    print("wird geprueft, laeuft weiter")\n'
             '    g(hinweis="Der gewaehlte Stil fehlt.")\n    raise ValueError("Bitte %s pruefen." % x)\n')
    if len(befunde(probe)) != 2 or befunde('raise V("Neue Texte sind aktuell, für alle geprüft.")'):
        print("ABBRUCH: die Sonde erkennt ihre eigenen Beispiele nicht")
        return 2
    gesamt = 0
    for p in MODULE:
        q = p.read_text(encoding="utf-8")
        gesamt += len(texte(q))
        b = befunde(q)
        check(f"{p.relative_to(ROOT)}: Meldungen mit echten Umlauten", not b, b[:4])
    if gesamt < 50:
        print(f"ABBRUCH: nur {gesamt} Meldungstexte gefunden – die Sonde liest am Ziel vorbei")
        return 2
    print(f"\nErgebnis: {ok} OK, {fail} FAIL ({gesamt} Texte)")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
