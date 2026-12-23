#!/usr/bin/env python3
"""Gegenprobe: beisst tests/test_office_folien.py?

DER ARBEITSBAUM WIRD NIE ANGEFASST: jede Probe laeuft in einer frischen Kopie
(skills/office, backend, Waechter). Je Probe GENAU EINE Ersetzung (Anker genau
einmal, sonst "???"). Erwartet wird Exit 1 MIT Bilanzzeile – ein Absturz zaehlt
nicht als Biss.

Exit 0 = alle Proben beissen, 1 = mindestens eine nicht, 2 = konnte nicht laufen
"""

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
from concurrent.futures import ThreadPoolExecutor  # noqa: E402
from pathlib import Path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PY = str(ROOT / "venv" / "bin" / "python") if (ROOT / "venv" / "bin" / "python").exists() else sys.executable
F, M, V = "skills/office/folien.py", "skills/office/main.py", "skills/office/vorlage.py"
WAECHTER = "tests/test_office_folien.py"

# (Name, Datei, alt, neu)
PROBEN = [
    ("fehlender Titel wird nicht genannt", M, 'if not titel and art != "leer":', "if False:"),
    ("jede Folie gilt als titellos", M, 'if not titel and art != "leer":', 'if art != "leer":'),
    ("Text wird nicht umbrochen", F, "    seiten = _fuellen(gruppen, stil, f)\n    if len",
     "    seiten = [list(liste)]\n    if len"),
    ("kein Ausgleich der Seiten", F, "    for prozent in range(40, 100, 5):", "    for prozent in ():"),
    ("Unterpunkte loesen sich vom Hauptpunkt", F, "if raus and e[1] > raus[-1][0][1]:", "if False:"),
    ("Riesenabsatz wird nicht zerlegt", F, "    raus, puffer = [], \"\"\n    for satz",
     "    return [eintrag]\n    raus, puffer = [], \"\"\n    for satz"),
    ("Zerlegen verliert den Rest", F, "    if puffer:\n        raus.append((puffer, ebene))\n", ""),
    ("Zerlegen an Woertern statt Saetzen", F, "teile = [satz] if passt(satz) else satz.split()", "teile = satz.split()"),
    ("Zweispalter bricht nicht um", F, "    if len(umbrechen(links, stil, box)) <= 1 and", "    if True or"),
    ("Titel zaehlen nicht mit", M, 'if titel and teile > 1 else titel', 'if False else titel'),
    ("Text laeuft unter das Diagramm", M,
     "felder[0].left, felder[0].top, felder[0].width, felder[0].height = x, y, halb, hoehe", "pass"),
    ("Text neben Grafik mit voller Breite gemessen", M,
     "erste = (halb if grafik else probe[0].width, probe[0].height)", "erste = (probe[0].width, probe[0].height)"),
    ("Nachkommastellen gerundet", M, '"#,##0.0#" if bruch else "#,##0"', '"#,##0"'),
    ("content neben bullets faellt weg", F, "    gehen(text or None, 0)\n", "    gehen(None if bullets else text, 0)\n"),
    ("bullets als Text faellt weg", F, "    gehen(bullets, 0)\n",
     "    gehen(bullets if not isinstance(bullets, str) else None, 0)\n"),
    ("Minus vor Zahl wird abgeschnitten", F, r"[-*–]\s+(?=\D)", r"[-*–]\s+"),
    ("unbekannte Felder still", M, "            unbekannt.append(str(name))\n", "            pass\n"),
    ("unbekanntes Layout still", M, "    if wunsch and art not in _LAYOUT_ALIAS:\n        hinweise.append(",
     "    if wunsch and art not in _LAYOUT_ALIAS:\n        str("),
    ("leere Folie still", M, "elif not grafik and not liste and art == \"inhalt\":", "elif False:"),
    ("Kapiteltrenner gilt als leer", M, "    if art in (\"titel\", \"abschnitt\"):\n", "    if art in (\"titel\",):\n"),
    ("kaputtes Diagramm still", M, "            hinweise.append(f\"{name}: das Diagramm FEHLT", "            str(f\"{name}: das Diagramm FEHLT"),
    ("Schaubild als Liste geht verloren", M, '        spec = {"schritte": roh}\n', '        spec = {}\n'),
    ("unbekannte Parameter still", M, "        fremd = [k for k in kwargs if not k.startswith(\"_\")]\n", "        fremd = []\n"),
    ("Fettmarken bleiben als Sternchen", F, "    if not _FETT_MARKE.search(text):", "    if True:"),
    ("Tabelle wird nicht gezeichnet", M, "            _f.tabelle_einfuegen(slide, kopf, zeilen, plan, i, x, oben)\n", ""),
    ("Markdown-Trennzeile wird Datenzeile", F, ' and not _TRENNZEILE.match(z)]', ']'),
    ("lose Tabellenfelder gehen verloren", M, '    if any(sl.get(k) for k in ("zeilen", "rows")) and', "    if False and"),
    ("Tabellenkopf mit fester Farbe", F,
     "farbe.theme_color = MSO_THEME_COLOR.ACCENT_1 if r == 0 else MSO_THEME_COLOR.BACKGROUND_1",
     "farbe.rgb = __import__('pptx.dml.color', fromlist=['x']).RGBColor(184, 15, 46)\n"
     "            farbe.theme_color = MSO_THEME_COLOR.BACKGROUND_1"),
    ("Zahlen nicht rechtsbuendig", F, "                if zahlen[i]:\n", "                if False:\n"),
    ("unlesbare Tabelle still", M, "            hinweise.append(f\"{name}: die Tabelle war", "            str(f\"{name}: die Tabelle war"),
    ("Tabelle laeuft aus der Folie", F, "if i > start and voll + h > (folge if seiten else erste):", "if False:"),
    ("Tabelle verliert je Folie eine Zeile", F, "    teil = [kopf] + zeilen[a:b]\n    hoehen = [plan[\"kopf_h\"]] + plan[\"hoehen\"][a:b]\n",
     "    b = max(a + 1, b - 1)\n    teil = [kopf] + zeilen[a:b]\n    hoehen = [plan[\"kopf_h\"]] + plan[\"hoehen\"][a:b]\n"),
    ("Tabellenschrift zu klein", F, "    stufen = [16, 14, 12] +", "    stufen = [8] +"),
    ("Text und Tabelle uebereinander", M, "                oben = y + text_h\n", ""),
    ("weggelassene Zeilen still", M, '        if plan["weggelassen"]:\n', "        if False:\n"),
    ("Bild verzerrt", F, 'bb, bh = int(bild["b"] * f), int(bild["h"] * f)', "bb, bh = int(b), int(h - zeile)"),
    ("Bild ohne Alternativtext", F, '.set("descr", ', '.get("descr", '),
    ("Beschriftung fehlt", F, '    if bild["text"]:\n        feld', "    if False:\n        feld"),
    ("Bild neben Text ueber die volle Breite", M,
     "flaeche = (x + breite - halb, y, halb, hoehe) if hat_text else", "flaeche = (x, y, breite, hoehe) if hat_text else"),
    ("WebP unveraendert eingebettet", F, 'bild.format not in ("PNG", "JPEG", "GIF")', 'bild.format not in ("PNG", "JPEG", "GIF", "WEBP")'),
    ("Drehung aus den Metadaten ignoriert", F, "bild = ImageOps.exif_transpose(bild)", "pass"),
    ("Internet-Adresse nicht benannt", F, '    if re.match(r"(?i)(?:https?|ftp|file|data):", pfad):', "    if False:"),
    ("fehlendes Bild still", M, '            hinweise.append(f"{name}: das Bild FEHLT', '            str(f"{name}: das Bild FEHLT'),
    ("Bildpfad OHNE Freigabe", M, '_f.bild_lesen(f["bild"], _resolve_existing)', '_f.bild_lesen(f["bild"], Path)'),
    ("nur 'rechts' landet links", M, '[f.get("links"), f.get("rechts")] if', '[f[k] for k in ("links", "rechts") if k in f] if'),
    ("Vergleich neben Grafik still", M, "    if grafik and seiten:\n", "    if False:\n"),
    ("einzelner Punkt in der Spaltenueberschrift", M,
     '        art, layout = "inhalt", _layout(prs, "inhalt")\n        probe = _text_platzhalter(layout)\n', ""),
    ("Zweispalter mit eigener Groesse (neue Vorlage)", V, "    spaltengroessen(prs)\n    _fusszeile(prs)\n", "    _fusszeile(prs)\n"),
    ("Zweispalter mit eigener Groesse (Bestand)", M, "                _vorlage.spaltengroessen(prs)\n", "                pass\n"),
    ("fremde Vorlage wird umgestellt", M, "            if _vorlage.eigene_vorlage(prs):\n", "            if True:\n"),
    ("fremde Vorlage gilt als eigene", V, '    return any(s.name == "Akzentstrich"', '    return True or any(s.name == "Akzentstrich"'),
    ("langer Titel nicht eingepasst", F, "    if passt(1.0):\n", "    if True:\n"),
    ("Titelbox waechst ueber den Rand", F, "max(0, y - (neu - alt) // 2)", "y + 900000"),
    ("zu langer Titel still", M, '            hinweise.append(f"{name}: der Titel ist zu lang', '            str(f"{name}: der Titel ist zu lang'),
    ("Kastenschrift fest auf 12", F, "    for gross in (20, 18, 16, 14, 12, 11):", "    for gross in (12,):"),
    ("Kastenschrift ohne Breitenpruefung", F, "        if all(laengstes_wort(t, gross, True) <= b * RESERVE\n               and", "        if all(True and"),
    ("Grafik auf Fremdvorlage am festen Ort", M, "    if flaeche:                          # Inhaltsflaeche der TATSAECHLICHEN Vorlage\n        links, oben, breite, hoehe = flaeche\n    try:",
     "    try:"),
    ("Klammern werden nicht gerichtet", F, "    raus, stapel, fehler = [], [], 0\n", "    return ''\n    raus, stapel, fehler = [], [], 0\n"),
    ("zu fruehe Klammer bleibt", F, "stapel[-1] != offen or zu_frueh:", "stapel[-1] != offen:"),
    ("fehlendes ] am Ende bleibt", F, '    if stapel == ["["] and not in_text:', "    if False:"),
    ("offene Folie wird nicht geschlossen", F, """if z == "]" and stapel[-2:] == ["[", "{"]:""", "if False:"),
    ("abgerissene Folie wird ergaenzt", F, '    if stapel == ["["] and not in_text:\n        raus.append("]")\n        stapel.pop()\n',
     '    if stapel:\n        raus.append(\'"\' if in_text else "")\n        in_text = False\n'
     '        raus += ["}" if k == "{" else "]" for k in reversed(stapel)]\n        stapel = []\n'),
    ("Klammern im Text gezaehlt", F, "        if in_text:\n            raus.append(z)\n", "        if False:\n            raus.append(z)\n"),
    ("verpackte Werte gehen verloren", M, "len(werte) == 1 or all(len(w) == 1 for w in werte)):", "False):"),
    ("Titel aus der Grafik fehlt", M, "    if not titel:                       #", "    if False:                       #"),
    ("Rauten bleiben stehen", F, "        s = _RAUTE.sub(\"\", _PUNKT_ZEICHEN.sub(\"\", s))\n", "        s = _PUNKT_ZEICHEN.sub(\"\", s)\n"),
    ("doppelter Text im Vergleich", M, "if liste and not {e[0] for e in liste} <= {e[0] for e in tl + tr}:", "if liste:"),
    ("anderer Text im Vergleich faellt weg", M, "if liste and not {e[0] for e in liste} <= {e[0] for e in tl + tr}:", "if False:"),
    ("Beschreibung nennt die Tabelle nicht", M, "\"EINE TABELLE: je Folie { 'tabelle':", "\"EINE TABELLE: je Folie { 'tab':"),
    ("Prompt schickt Folien-Diagramme zu matplotlib", "backend/agent.py", "IN EINER PRAESENTATION stattdessen das Feld 'chart'", "stattdessen"),
]


def kopie_anlegen(ziel: Path) -> None:
    ohne = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(ROOT / "skills" / "office", ziel / "skills" / "office", ignore=ohne)
    shutil.copytree(ROOT / "backend", ziel / "backend", ignore=ohne)
    if (ROOT / "skills" / "__init__.py").exists():
        shutil.copy2(ROOT / "skills" / "__init__.py", ziel / "skills" / "__init__.py")
    (ziel / "tests").mkdir()
    shutil.copy2(ROOT / WAECHTER, ziel / WAECHTER)


def lauf(wurzel: Path) -> tuple:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([PY, str(wurzel / WAECHTER)], capture_output=True, text=True, env=env, cwd=str(wurzel))
    return r.returncode, "Ergebnis:" in r.stdout, r.stdout.count("  ✗ "), (r.stdout + r.stderr)[-300:]


def main() -> int:
    nur = os.environ.get("GEGEN_FOLIEN_NUR", "")
    proben = [p for p in PROBEN if nur.lower() in p[0].lower()]
    with tempfile.TemporaryDirectory(prefix="gegen_folien_") as tmp:
        stand = Path(tmp) / "stand"                 # Momentaufnahme fuer alle Proben
        kopie_anlegen(stand)
        rc, bilanz, fails, ende = lauf(stand)
        if rc != 0 or not bilanz:
            print(f"ABBRUCH: Basislauf nicht gruen (rc={rc}, FAIL={fails})\n{ende}")
            return 2
        print("Basislauf gruen", flush=True)

        def probe(i, name, datei, alt, neu):
            w = Path(tmp) / f"p{i:02d}"
            shutil.copytree(stand, w)
            text = (w / datei).read_text(encoding="utf-8")
            if text.count(alt) != 1:
                return f"  ??? {name:52} Anker {text.count(alt)}x"
            (w / datei).write_text(text.replace(alt, neu), encoding="utf-8")
            rc, bilanz, fails, ende = lauf(w)
            shutil.rmtree(w, ignore_errors=True)
            ok = rc == 1 and bilanz and fails > 0
            return (f"  {'BISS ' if ok else 'ZAHN?'} {name:52} rc={rc} FAIL={fails}"
                    + ("" if bilanz else " (ohne Bilanz) " + ende.replace("\n", " | ")))

        with ThreadPoolExecutor(max_workers=max(1, int(os.environ.get("GEGEN_FOLIEN_PARALLEL", "4")))) as pool:
            zeilen = []
            for z in [pool.submit(probe, i, *p) for i, p in enumerate(proben)]:
                zeilen.append(z.result())
                print(zeilen[-1], flush=True)
        gebissen = sum(z.startswith("  BISS") for z in zeilen)
        print(f"ERGEBNIS: {gebissen}/{len(proben)} Proben beissen")
        return 0 if gebissen == len(proben) else 1


if __name__ == "__main__":
    sys.exit(main())
