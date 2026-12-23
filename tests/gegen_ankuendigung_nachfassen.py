"""Gegenprobe zu test_ankuendigung_nachfassen (Vorfall ECHT 2026-12-13).

Dreht je EINE Zusage in einer Plattenkopie zurueck und erwartet FAILs MIT
Bilanzzeile; stellt danach byte-gleich wieder her (md5).
Exit 0 = alle beissen, 1 = mindestens eine zahnlos, 2 = Basis nicht gruen.
Im venv ausfuehren (der Waechter faehrt echte run_task-Laeufe).
"""

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import hashlib, os, re, subprocess, sys  # noqa: E401,E402
from pathlib import Path  # noqa: E402

W = Path(__file__).resolve().parent.parent
AG = W / "backend/agent.py"
LLM = W / "backend/llm.py"
DATEIEN = [AG, LLM]
TEST = "test_ankuendigung_nachfassen.py"
md5 = lambda p: hashlib.md5(p.read_bytes()).hexdigest()  # noqa: E731
vorher = {p: md5(p) for p in DATEIEN}
sich = {p: p.read_bytes() for p in DATEIEN}
env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")


def lauf():
    r = subprocess.run([sys.executable, str(W / "tests" / TEST)], capture_output=True,
                       text=True, env=env, timeout=600)
    m = re.search(r"(\d+) ok, (\d+) Fehler", r.stdout)
    return r.returncode, (int(m.group(2)) if m else None)


_KUENDIGT = "    return any(_satz_kuendigt_an(s) for s in _letzte_saetze(text))"
_SATZ_IF = ('    if satz.endswith("?") or _ANK_SPERRE.search(satz) or '
            '_ANK_FLOSKEL.search(satz):')

PROBEN = [
    ("Erkennung liefert immer False", LLM, _KUENDIGT, "    return False"),
    ("Sperrwoerter (sobald/nicht/…) wirkungslos", LLM, _SATZ_IF,
     '    if satz.endswith("?") or _ANK_FLOSKEL.search(satz):'),
    ("ganzer Text statt der letzten Saetze", LLM, _KUENDIGT,
     "    return any(_satz_kuendigt_an(s) for _p, s in _saetze_mit_pos(text))"),
    # ── Befund zu 8a825652 ──
    ("Floskeln (lass mich wissen/let me know/melde mich …) wirkungslos", LLM, _SATZ_IF,
     '    if satz.endswith("?") or _ANK_SPERRE.search(satz):'),
    ('"ob/whether" pauschal als Bedingung (verschluckt echte Ankuendigungen)', LLM,
     '    r"not|no|once|if|when)\\b", re.I)',
     '    r"not|no|once|if|when|ob|whether)\\b", re.I)'),
    ("ohne_ankuendigung wirft den Inhalt mit weg", LLM,
     "            return roh[:pos].rstrip()", '            return ""'),
    ("Hinweistext wieder: Handlung sei NICHT ausgefuehrt", AG,
     '    "[Hinweis des Systems, keine Benutzernachricht] Deine letzte Antwort endet mit "\n'
     '    "der Ankuendigung einer Handlung, ohne dass in diesem Schritt ein Werkzeug "\n'
     '    "aufgerufen wurde. Pruefe anhand der bisherigen Werkzeugergebnisse dieses Laufs, "\n'
     '    "ob die Handlung bereits ausgefuehrt wurde – wenn ja, fuehre sie NICHT erneut aus, "\n'
     '    "sondern antworte abschliessend. Wenn nicht und sie zum Auftrag des Benutzers "\n'
     '    "gehoert, fuehre sie JETZT mit dem passenden Werkzeug aus.',
     '    "[Hinweis des Systems, keine Benutzernachricht] Deine letzte Antwort kuendigt "\n'
     '    "eine Handlung an, die in diesem Lauf NICHT ausgefuehrt wurde – es gab keinen "\n'
     '    "Werkzeugaufruf dazu. Gehoert die Handlung zum Auftrag des Benutzers, fuehre sie "\n'
     '    "JETZT mit dem passenden Werkzeug aus.'),
    ("Neutralisieren wirkungslos (Hinweis bleibt im Verlauf)", AG,
     "        inhalt.parts = [types.Part.from_text(text=NACHFASS_ERLEDIGT)]",
     "        pass"),
    ("Chat: Hinweis bleibt im gespeicherten Verlauf", AG,
     "                            temperature=self.current_temperature,\n"
     "                        ))\n"
     "                    finally:\n"
     "                        _nachfass_neutralisieren(_nachfass_inhalt)",
     "                            temperature=self.current_temperature,\n"
     "                        ))\n"
     "                    finally:\n"
     "                        pass"),
    ("Headless: Hinweis bleibt fuer spaetere Schritte", AG,
     "                            )\n"
     "                        )\n"
     "                    finally:\n"
     "                        _nachfass_neutralisieren(_nachfass_inhalt)",
     "                            )\n"
     "                        )\n"
     "                    finally:\n"
     "                        pass"),
    ("Headless: Nachfassen ohne Werkzeug verwirft die Antwort (alter Stand)", AG,
     "                        collected_texts.extend(_vorgemerkt)\n",
     "                        pass\n"),
    ("Headless: mit Werkzeug faellt auch der Inhalt weg", AG,
     "                            _rest[-1] = _ohne_ankuendigung(_rest[-1])",
     '                            _rest[-1] = ""'),
    # ── Bestand ──
    ("Chat: kein Nachfassen", AG,
     "if (not function_calls and _ankuendigung_offen and not _nachgefasst",
     "if (False and not function_calls and _ankuendigung_offen and not _nachgefasst"),
    ("Chat: Nachfassen ohne Werkzeuge", AG,
     "                            contents=chat_history,\n"
     "                            tools=self._llm_tools,",
     "                            contents=chat_history,\n"
     "                            tools=[],"),
    ("Chat: Nachfassen ohne Obergrenze", AG,
     "                    _nachgefasst = True\n"
     '                    _log("Antwort kuendigt eine Handlung an, ohne sie auszufuehren – "\n'
     '                         "fasse einmal mit Werkzeugen nach.")\n'
     "                    _ensure_user_msg()",
     "                    _log(\"Antwort kuendigt eine Handlung an, ohne sie auszufuehren – \"\n"
     '                         "fasse einmal mit Werkzeugen nach.")\n'
     "                    _ensure_user_msg()"),
    ("Chat: Ankuendigung gilt als Endergebnis", AG,
     "intermediate=is_intermediate or _nur_absicht\n"
     "                                                    or _ankuendigung)",
     "intermediate=is_intermediate or _nur_absicht)"),
    ("Headless: kein Nachfassen", AG,
     "if (not function_calls and not _nachgefasst\n"
     "                        and _kuendigt_aktion_an(",
     "if (False and not function_calls and not _nachgefasst\n"
     "                        and _kuendigt_aktion_an("),
    ("Headless: Ankuendigung bleibt in der Ausgabe", AG,
     "                    del collected_texts[_n_texte_vorher:]\n",
     ""),
    ("Headless: Dateien nicht durch die Anonymisierung", AG,
     "collected_texts = await self._dateien_schuetzen(\n"
     "                        collected_texts, _datei_texte, _hl_start)", "pass"),
    ("Headless: nur die Antwort zaehlt, nicht das Werkzeug", AG,
     "_datei_texte.append(str(result_str))", "pass"),
    ("Headless: Short Tracks doppelt geprueft", AG,
     'getattr(self, "_liefert_aufrufer", False)', "False"),
]

# Regel statt Pflege: jede Datei, die eine Probe anfasst, steht in DATEIEN
# (sonst bliebe eine Sabotage nach dem Lauf stehen – Register).
if {p[1] for p in PROBEN} - set(DATEIEN):
    print("ABBRUCH: Probe auf eine Datei ausserhalb von DATEIEN")
    sys.exit(2)

rc_ende = 1
try:
    rc, f = lauf()
    if rc != 0 or f != 0:
        print(f"ABBRUCH: Basis {TEST} nicht gruen (rc={rc}, fail={f})")
        sys.exit(2)
    print("Basis gruen.")
    gut = 0
    for name, datei, a, n in PROBEN:
        txt = sich[datei].decode()
        if txt.count(a) != 1:
            print(f"  VERFEHLT {name}: Anker {txt.count(a)}x")
            continue
        datei.write_text(txt.replace(a, n, 1))
        try:
            rc, f = lauf()
        finally:
            datei.write_bytes(sich[datei])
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
