#!/usr/bin/env python3
"""Gegenprobe: beisst tests/test_quellen.py (Quellenangaben und Belegpruefung)?

DER ARBEITSBAUM WIRD NIE ANGEFASST: jede Probe laeuft in einer eigenen KOPIE von
backend/, skills/ und dem Waechter. Je Probe GENAU EINE Ersetzung (Anker genau
einmal, sonst "???"). Erwartet wird Exit 1 mit Bilanzzeile – ein Absturz zaehlt
nicht als Biss. Teillauf: GEGEN_QUELLEN_NUR=teil1,teil2

Exit 0 = alle Proben beissen, 1 = mindestens eine nicht, 2 = konnte nicht laufen
"""

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
from concurrent.futures import ThreadPoolExecutor  # noqa: E402
from pathlib import Path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PY = str(ROOT / "venv/bin/python") if (ROOT / "venv/bin/python").exists() else sys.executable
Q, AG, KN, CS = "backend/quellen.py", "backend/agent.py", "backend/tools/knowledge.py", "backend/chat_sessions.py"

# (Name, Datei, alt, neu)
PROBEN = [
    ("erfundene Nummer bleibt stehen", Q, "for n in nrn if n in reg.quellen))\n        return ersatz", "for n in nrn))\n        return ersatz"),
    ("Marken auch in Code", Q, 'teile.append(_ersetzen(m.group(0), lambda _nrn: ""))', "teile.append(m.group(0))"),
    ("nachgebaute Standzeile bleibt", Q, 'roh = _STAND_RE.sub("", text or "")', 'roh = text or ""'),
    ("eigene Liste des Modells bleibt", Q, "        roh = eigene_liste_entfernen(roh)\n", ""),
    ("Link ohne Pruefung der Adresse", Q, """if not re.match(r"https?://|/(?![/\\\\])", u) or""", "if"),
    ("Liste ohne Meta-Marke", Q, '"\\n\\n".join(bloecke) + _META', '"\\n\\n".join(bloecke)'),
    ("unzitierte Quellen werden verschwiegen", Q, "else sorted(reg.neue(), key=lambda q: q.nr))", "else [])"),
    ("offene Aussagen werden verschwiegen", Q, "    if offen:\n        bloecke", "    if False:\n        bloecke"),
    ("ungeprueft wird verschwiegen", Q, "    if ungeprueft:\n", "    if False:\n"),
    ("keine woertliche Pruefung", Q, "        if fehlt:\n            out.append((s,", "        if False:\n            out.append((s,"),
    ("Kennungen nicht geprueft", Q, '    fakten += [("text", m) for m in _KENNUNG_RE.findall(s)]\n', ""),
    ("Urteil NEIN zaehlt nicht", Q, '.strip().upper().startswith("N")', '.strip().upper().startswith("X")'),
    ("unlesbares Urteil gilt als bestanden", Q, "    if len(gesehen) * 2 < anzahl:\n", "    if False:\n"),
    ("Pruefer sieht die ganze Antwort", Q, 'auftrag += "\\nAUSSAGEN:\\n" + liste', 'auftrag += "\\n" + " ".join(saetze) + "\\nAUSSAGEN:\\n" + liste'),
    ("Reste nach der Berichtigung verschwiegen", Q, "    erg.offen = [s for s in aussagen(neu) if s in offen and", "    erg.offen = [s for s in aussagen(neu) if False and"),
    ("Berichtigung darf Diagramme verlieren", Q, "if not neu or any(g not in neu for g in _GESCHUETZT_RE.findall(antwort)):", "if not neu:"),
    ("Antwort ohne Quellenbezug wird geloescht", Q, "        erg.ohne_quellen = True\n        return erg\n", "        erg.ohne_quellen = True\n"),
    ("keine Zweitpruefung gegen alle Quellen", Q, "    if nochmal:\n", "    if False:\n"),
    ("nur die ersten 40 Aussagen", Q, "range(0, len(ss), AUSSAGEN_JE_AUFRUF)", "range(0, 1)"),
    ("Auszug ist der Anfang des Textes", Q, '    teile, akt = [], ""\n', '    return text[:grenze]\n    teile, akt = [], ""\n'),
    ("keine DLP", Q, "t = _geschwaerzt((text or \"\")[:TEXT_MAX])", 't = (text or "")[:TEXT_MAX]'),
    ("Satz endet nicht an der Marke", Q, "0-9)\\]#]{3}[.!?])", "0-9)\\]]{3}[.!?])"),
    ("Liefermarke ohne Ende quadratisch", Q, r'_LIEFERMARKE = r"\[\[JARVIS_[^\[\]]*(?:\[(?!\[)[^\[\]]*)*\]\]"',
     r'_LIEFERMARKE = r"\[\[JARVIS_[^\]]*\]\]"'),
    ("eigene Adresse ohne Ende quadratisch", Q, r"\(/api/[^)]{0,2000}\)", r"\(/api/[^)]*\)"),
    ("Liefermarken gelten als Aussage", Q, '/api/[^)]{0,2000}\\)|" + _LIEFERMARKE)', '/api/[^)]{0,2000}\\)")'),
    ("Rahmenkennung belegt Zahlen", Q, '_RAHMENKENNUNG_RE.sub(r"\\1", "\\n".join(t for t in texte if t))',
     '"\\n".join(t for t in texte if t)'),
    ("Mailmuster quadratisch", Q, "(?<![\\w.+\\-])[\\w.+\\-]{1,64}@", "[\\w.+\\-]+@"),
    ("Werkzeug nicht eingeordnet", Q, '    "sap_sql_query": ("SAP", False),\n', ""),
    ("Tabellenkopf gilt als Aussage", Q, "            continue        # Tabellenkopf behauptet nichts\n", "            pass\n"),
    ("Fundstelle ohne Fenster", Q, "            if len(satz) <= laenge:\n", "            if True:\n"),
    ("eigene Quellenzeile bleibt", Q, "        kurz = rest.strip()\n", "        pass\n"),
    ("erfundene Steuermarke bleibt", Q, 'if m.group(0) in antwort else ""', 'if True else ""'),
    ("Shell-Ergebnis gilt nicht als Beleg", AG, 'art in ("Web", "Datei")):', 'art in ("Datei",)):'),
    ("Marke in der Ueberschrift geht verloren", Q, "                if n in out:\n                    out[n].append(satz)\n    return out\n", "                if n in out:\n                    out[n].append(satz)\n    return {n: s for n, s in out.items() if s}\n"),
    ("Fachfrage ohne Suche geht durch", AG, 'if _frei == "suchen" and self', 'if False and self'),
    ("Suche wird auch nach Werkzeugen nachgeholt", AG, "not function_calls and steps == 0 and not attachments", "not function_calls and not attachments"),
    ("Trennung im Anfuehrungszeichen", Q, 'and teil.count("„") <= sum(teil.count(x) for x in "“”\\"")', ""),
    ("unlesbare Pruefung ohne Nachfrage", Q, "    except ValueError:\n        # Unlesbar", "    except KeyError:\n        # Unlesbar"),
    ("Luecken gelten als quellenlos", Q, "    echte = [s for s in befunde if not _LUECKE_RE.match(s)]\n", "    echte = list(befunde)\n"),
    ("Hinweis ohne Suche fehlt", AG, "                    _anhang = _quellen.hinweis_ohne_suche(lang)\n", "                    pass\n"),
    ("Schreibauftrag gilt als Fachfrage", Q, " or _KEINE_FACHFRAGE_RE.search(f):", ":"),
    ("Quellenzeile gilt als Behauptung", Q, "if not _QUELLENZEILE_RE.match(s)]", "]"),
    ("Pruefer ohne Einleitung", Q, 'if vor.get(s) else ""', 'if False else ""'),
    ("Marken werden nicht ergaenzt", Q, "    if reg.anzeigen and zuordnung:\n", "    if False:\n"),
    ("Marken trotz Schalter aus", Q, "    if reg.anzeigen and zuordnung:\n", "    if zuordnung:\n"),
    ("Zuordnung ohne Wortabgleich", Q, 'if n in gezeigt and fundstelle(gezeigt[n].texte, vor.get(s, "") + " " + ohne_marken(s)):', "if n in gezeigt:"),
    ("Luecke gilt als unbelegt", Q, "or not _LUECKE_RE.match(s))]", "or True)]"),
    ("eigener Code verschwiegen", Q, "            if z not in bekannt:\n", "            if False:\n"),
    ("Aufraeumen auch in Code", AG, "for i in range(0, len(teile), 2):\n        t = re.sub(r\"(?<!", "for i in range(len(teile)):\n        t = re.sub(r\"(?<!"),
    ("Suche ohne Nachbartext", KN, "for j in (i - 1, i, i + 1)", "for j in (i,)"),
    ("Ueberlappung doppelt", KN, "        if wa[-n:] == wb[:n]:\n", "        if False:\n"),
    ("Suchergebnis wieder bei 5000 abgeschnitten", KN, "    ergebnis_max = FUNDSTELLEN_MAX + 8000\n", "    ergebnis_max = 5000\n"),
    ("Ausgelassenes nicht genannt", KN, "            ausgelassen.append(datei)\n", ""),
    ("Anhang wird nicht gesendet", AG, "self._send_status(ws, _display + _anhang, highlight=True", "self._send_status(ws, _display, highlight=True"),
    ("ungepruefte Fassung im Verlauf", AG, "                    if _fuer_verlauf:\n", "                    if False:\n"),
    ("keine Anweisung im Chat-Prompt", AG, '''session_id or "")
        system_prompt += _quellen.anweisung(_quellen.aktuell().anzeigen)
''', '''session_id or "")
'''),
    ("Register bleibt offen", AG, "            _lauf_stack.callback(_quellen.schliessen, _q_token)\n        # Delegations-Deckel gilt", "            pass\n        # Delegations-Deckel gilt"),
    ("fruehere Quellen unbekannt", AG, "                _quellen.aktuell().uebernehmen(", "                (lambda _x: None)("),
    ("Lauf ohne Oberflaeche ungeprueft", AG, "                collected_texts[-1] = await self._headless_absichern(", "                await self._headless_absichern("),
    ("Schalter wirkungslos", AG, "_cs.get_quellen_immer(benutzer) if benutzer else True", "True"),
    ("Vorgabe aus", CS, "    except Exception:  # noqa: BLE001 – fehlt oder unlesbar = Vorgabe\n        return True", "    except Exception:  # noqa: BLE001 – fehlt oder unlesbar = Vorgabe\n        return False"),
]


def lauf(probe):
    with tempfile.TemporaryDirectory(prefix="gegen_quellen_") as t:
        t = Path(t)
        shutil.copytree(MOMENT, t / "r", symlinks=True)
        if probe:
            p = t / "r" / probe[1]
            s = p.read_text(encoding="utf-8")
            if s.count(probe[2]) != 1:
                return "???", f"Anker {s.count(probe[2])}x"
            p.write_text(s.replace(probe[2], probe[3]), encoding="utf-8")
        r = subprocess.run([PY, str(t / "r/tests/test_quellen.py")], capture_output=True, text=True,
                           timeout=300, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", TMPDIR=str(t)))
        m = re.search(r"(\d+) ok, (\d+) Fehler", r.stdout)
        return r.returncode, (int(m.group(2)) if m else None)


MOMENT = Path(tempfile.mkdtemp(prefix="gegen_quellen_basis_"))
try:
    for d in ("backend", "skills", "tests/lib"):
        shutil.copytree(ROOT / d, MOMENT / d, ignore=shutil.ignore_patterns("__pycache__", "node_modules", "*.pyc"))
    shutil.copy(ROOT / "tests/test_quellen.py", MOMENT / "tests/test_quellen.py")
    basis = lauf(None)
    print("Basislauf:", basis, flush=True)
    if basis != (0, 0):
        print("ABBRUCH: Basis nicht gruen")
        sys.exit(2)
    nur = [x for x in os.environ.get("GEGEN_QUELLEN_NUR", "").split(",") if x]
    proben = [p for p in PROBEN if not nur or any(n in p[0] for n in nur)]
    gut = 0
    with ThreadPoolExecutor(4) as pool:
        for p, (code, fehler) in zip(proben, pool.map(lauf, proben)):
            biss = code == 1 and bool(fehler)
            gut += biss
            print(f"  {'OK  ' if biss else 'STUMM'} {p[0]}: Exit {code}, {fehler} FAIL", flush=True)
    print(f"\n{gut}/{len(proben)} beissen")
    sys.exit(0 if gut == len(proben) and proben else 1)
finally:
    shutil.rmtree(MOMENT, ignore_errors=True)
