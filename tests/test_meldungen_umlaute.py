#!/usr/bin/env python3
"""Meldungen an den Benutzer tragen echte Umlaute (Review 2026-12-23).

Die ASCII-Schreibweise gilt fuer Kommentare und Docstrings, nicht fuer Texte, die ein
Benutzer liest. Gemessen am Syntaxbaum aller Module in backend/ und skills/: jeder Text in
einem ``raise``, jedes ``hinweis=``/``detail=`` und jedes Meldungsfeld (``error``, ``meldung``
…) eines Woerterbuchs; dazu Beschriftungen und Beschreibungen in ``skill.json``. Anweisungen
an das Modell, Werkzeugbeschreibungen und Journalzeilen stehen in anderen Ausdruecken.

Exit 0 = bestanden, 1 = Befund, 2 = konnte nicht laufen.
"""
import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Datei -> Grund. Nur, wo der Text eine KENNUNG ist, die niemand zu sehen bekommt.
AUSNAHMEN = {
    "backend/sicherheits_log.py": "Gruende sind Kennungen, sicherheitsprotokoll.js uebersetzt sie",
}
FELDER = {"error", "detail", "meldung", "fehler", "hinweis", "message", "warnung"}
JSON_FELDER = {"label", "description", "details", "notes", "desc", "placeholder"}
# Wortstaemme in Umschrift; "ue"/"ae"/"oe" allein waere falsch (neue, aktuell, Israel).
# Kennungen (aussenwirkung, schluessel, data/.x_loeschen) stehen klein in Anfuehrung oder
# an _ / = | – die Grenzen davor und dahinter nehmen sie aus.
UMSCHRIFT = re.compile(
    r"(?<![\w'\"/=|.{\\-])(?:"
    r"[Ff]uer|[Dd]afuer|[Uu]eber\w*|[Pp]ruef\w*|\w*waehl\w*|\w*[Ll]oesch\w*|\w*aender\w*|[Kk]oenn\w*|"
    r"\w*moeglich\w*|\w*gueltig\w*|\w*laesst|\w*laeuft|\w*naechst\w*|[Zz]urueck\w*|\w*gehoer\w*|\w*oeffn\w*|"
    r"\w*haeng\w*|\w*groess\w*|\w*fueg\w*|[Hh]oechst\w*|\w*[Dd]omaen\w*|\w*[Ss]chluessel\w*|\w*woerter\w*|"
    r"\w*mpfaeng\w*|\w*kuerzt\w*|\w*flaeche\w*|\w*staendig\w*|\w*spraech\w*|\w*druecklich\w*|\w*staetig\w*|"
    r"\w*schuetz\w*|\w*fuehr\w*|enthaelt|\w*traeg\w*|muess\w*|\w*zulaessig\w*|\w*benoetigt\w*"
    r")(?![\w'\"/=|}\\]|\.\w)")


def texte(quelle: str) -> list:
    """(Zeile, Text) jedes Meldungstexts einer Python-Quelle."""
    erg = {}
    baum = ast.parse(quelle)
    # ein Einzelwort ist nur als Stueck eines zusammengesetzten Texts eine Meldung, sonst ein Code
    stueck = {id(v) for n in ast.walk(baum) if isinstance(n, ast.JoinedStr) and len(n.values) > 1 for v in n.values}

    def sammeln(wurzel):
        offen = [wurzel]
        while offen:
            k = offen.pop()
            if isinstance(k, ast.Constant) and isinstance(k.value, str):
                if " " in k.value.strip() or id(k) in stueck:
                    erg[id(k)] = (k.lineno, k.value)
            elif not isinstance(k, ast.Compare):
                offen += ast.iter_child_nodes(k)

    for n in ast.walk(baum):
        if isinstance(n, ast.Raise) and n.exc is not None:
            sammeln(n.exc)
        elif isinstance(n, ast.keyword) and n.arg in ("hinweis", "detail"):
            sammeln(n.value)
        elif isinstance(n, ast.Dict):
            for k, v in zip(n.keys, n.values):
                if isinstance(k, ast.Constant) and k.value in FELDER and not isinstance(v, ast.Call):
                    sammeln(v)
    return list(erg.values())


def json_texte(knoten, feld="") -> list:
    if isinstance(knoten, dict):
        return [t for k, v in knoten.items() for t in json_texte(v, k)]
    if isinstance(knoten, list):
        return [t for v in knoten for t in json_texte(v, feld)]
    return [(feld, knoten)] if isinstance(knoten, str) and feld in JSON_FELDER else []


def befunde(paare: list) -> list:
    # Befehle (jarvis-rueckweg zurueck) und Feldnamen (block_woerter) sind keine Umschrift
    return [(ort, m.group(0), t[:70]) for ort, t in paare
            for m in [UMSCHRIFT.search(re.sub(r"jarvis-\w+(?: \w+)?|\w+_\w+", "", t))] if m]


def main() -> int:
    ok = fail = 0

    def check(name, bed, info=""):
        nonlocal ok, fail
        ok, fail = (ok + 1, fail) if bed else (ok, fail + 1)
        if not bed or info == "":
            print(("  OK   " if bed else "  FAIL ") + name + ("" if bed else f"  -> {info}"))

    probe = ('"""prueft fuer alle"""\ndef f(x):\n    # ungueltig\n    print("wird geprueft, laeuft weiter")\n'
             '    g(hinweis="Der gewaehlte Stil fehlt.")\n    a = {"error": f"{x} ungueltig", "stand": "wird geprueft"}\n'
             '    raise ValueError("Bitte %s pruefen." % x)\n')
    sauber = ('def f():\n    a = {"error": "zuruecksetzen"}\n'
              '    raise V("Neue Texte: \'schluessel\' fehlt, aktion: pruefen|aus, /pruefen antwortet nicht, aktuell für alle geprüft.")\n')
    if len(befunde(texte(probe))) != 3 or befunde(texte(sauber)):
        print("ABBRUCH: die Sonde erkennt ihre eigenen Beispiele nicht", befunde(texte(probe)), befunde(texte(sauber)))
        return 2

    gesamt = 0
    module = sorted(p for d in ("backend", "skills") for p in (ROOT / d).rglob("*.py") if "node_modules" not in p.parts)
    for p in module:
        rel = p.relative_to(ROOT).as_posix()
        paare = texte(p.read_text(encoding="utf-8"))
        if rel in AUSNAHMEN:
            check(f"{rel}: Ausnahme noch noetig ({AUSNAHMEN[rel]})", befunde(paare), "kein Befund mehr – Ausnahme streichen")
            continue
        gesamt += len(paare)
        b = befunde(paare)
        check(f"{rel}: Meldungen mit echten Umlauten", not b, b[:4] or "sauber")
    dateien = sorted((ROOT / "skills").glob("*/skill.json"))
    anzahl_json = 0
    for p in dateien:
        paare = json_texte(json.loads(p.read_text(encoding="utf-8")))
        anzahl_json += len(paare)
        b = befunde(paare)
        check(f"{p.relative_to(ROOT).as_posix()}: Beschriftungen mit echten Umlauten", not b, b[:4] or "sauber")
    if gesamt < 500 or anzahl_json < 50:
        print(f"ABBRUCH: nur {gesamt} Meldungen und {anzahl_json} Beschriftungen gefunden – die Sonde liest am Ziel vorbei")
        return 2
    print(f"\nErgebnis: {ok} OK, {fail} FAIL ({gesamt} Meldungen, {anzahl_json} Beschriftungen)")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
