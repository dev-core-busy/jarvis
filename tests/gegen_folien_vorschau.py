#!/usr/bin/env python3
"""Gegenprobe: beisst tests/test_folien_vorschau.py?

DER ARBEITSBAUM WIRD NIE ANGEFASST: jede Probe laeuft in einer frischen Kopie
(backend, Waechter). Je Probe GENAU EINE Ersetzung (Anker genau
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
V, A, R = "backend/folien_vorschau.py", "backend/agent.py", "backend/short_tracks_runner.py"
WAECHTER = "tests/test_folien_vorschau.py"

# (Name, Datei, alt, neu)
PROBEN = [
    ("Ueberlauf unten zaehlt nicht", V, "w[3] > h + LUFT or ", ""),
    ("Ueberlauf rechts zaehlt nicht", V, "w[2] > b + LUFT or ", ""),
    ("Fussbereich wird nicht geprueft", V, "(w[1] + w[3]) / 2 > h * UNTEN", "False"),
    ("Fusszeile gilt als Ueberlauf", V, " and _ausserhalb(w, kaesten)", ""),
    ("Fusszeilenfeld des Masters verdeckt Ueberlauf", V, "(quelle is folie or not s.is_placeholder) and ", ""),
    ("verschwundener Text wird nicht vermisst", V, " or _fehlen(folie, woerter)", ""),
    ("jedes fehlende Wort gilt als Ueberlauf", V, "soll - len(woerter) >= 4 and len(woerter) < soll * 0.9", "soll >= 4"),
    ("Text in freier Flaeche gilt als Fehler", V, "(w[1] + w[3]) / 2 > h * UNTEN and ", ""),
    ("Ueberdeckung wird nicht gemeldet", V, "_ueberdeckt(woerter) >= 3", "False"),
    ("enge Zeilen gelten als Ueberdeckung", V, "klein * 0.35", "klein * 0.05"),
    ("leere Folie wird nicht gemeldet", V, "elif _nur_titel(folie):", "elif False:"),
    ("Titel- und Kapitelfolien gelten als leer", V, "        return False                             # Titel-, Kapitel- oder Leerlayout", "        pass"),
    ("Grafik zaehlt nicht als Inhalt", V, "if not s.is_placeholder or not", "if s.has_text_frame and s.text_frame.text.strip() or not"),
    ("ausgeblendete Folien verschieben die Nummer", V, 'if s._element.get("show") not in ("0", "false")', "if True"),
    ("falsche Seitenzahl wird trotzdem gedeutet", V, "len(seiten) != len(folien)", "False"),
    ("Vorschau vor dem Chip", A, '            await self._send_status(ws, md, highlight=True)\n            if ext == "pptx" and not unveraendert and not getattr(ws, "ohne_vorschau", False):\n                await _folien_zeigen(name, docs_dir / url.rsplit("/", 1)[-1], quelle)',
     '            if ext == "pptx" and not unveraendert and not getattr(ws, "ohne_vorschau", False):\n                await _folien_zeigen(name, docs_dir / url.rsplit("/", 1)[-1], quelle)\n            await self._send_status(ws, md, highlight=True)'),
    ("jede Datei wird gerendert", A, 'if ext == "pptx" and not unveraendert and', "if"),
    ("Short Tracks bekommen das Bild", A, ' and not getattr(ws, "ohne_vorschau", False)', ""),
    ("Sammler meldet sich nicht ab", R, "    ohne_vorschau = True", "    ohne_vorschau = False"),
    ("Vorschau ohne Eigentuemer", A, "_documents.register(bild, _owner)", "pass"),
    ("Vorschau ueberlebt den sensiblen Lauf", A, "_sensibel.ergebnis_merken(bild)", "pass"),
    ("Bild wird nicht gezeigt", A, 'f"![Vorschau: {name}](', 'f"[Vorschau: {name}]('),
    ("Befund geht nie an das Modell", A, "            if befunde is None or", "            if True or"),
    ("Befund am Ende verschwindet wieder", A, 'f"⚠️ {k[1]}: {k[2]}", highlight=True, persist=True)', 'f"⚠️ {k[1]}: {k[2]}", highlight=True)'),
    ("korrigierte Fassung kommt nicht heraus", A, '                delivered.add(("nachbessern", quelle))', "                pass"),
    ("unveraenderte Datei kommt noch einmal", A, "            if key in delivered:\n                # Ohne Stand", "            if False:\n                # Ohne Stand"),
    ("nachgelieferte Fassung wird nicht gerendert", A, 'if k[0] == "spaeter"):', 'if k[0] == "nie"):'),
    ("Nachbessern ohne Ende", A, "versuche >= self._FOLIEN_NACHBESSERN", "False"),
    ("behobener Befund bleibt offen", A, "                delivered.discard(alt)\n            if not fehler:", "                pass\n            if not fehler:"),
    ("Lauf meldet offene Befunde nicht", A, "            await self._folien_offen_melden(ws, _delivered_docs)", "            pass"),
    ("Schleife haengt den Befund nicht an", A, "                    if _befunde:\n                        result_str +=", "                    if _befunde:\n                        _egal ="),
    ("Werkzeugschritt sammelt nicht", A, "                                             befunde=_befunde)", "                                             )"),
    ("Projekt ist sichtbar", V, 'a += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]', 'a += ["--ro-bind", "/home", "/home", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]'),
    ("ganzes /etc ist sichtbar", V, '"/lib64", "/etc/fonts"', '"/lib64", "/etc", "/etc/fonts"'),
    ("Netz bleibt", V, '"--unshare-all"', '"--unshare-all", "--share-net"'),
    ("Umgebung des Dienstes bleibt", V, '"--clearenv", ', ""),
    ("ohne bwrap wird trotzdem gerendert", V, "subprocess.Popen(aufruf(ordner),",
     'subprocess.Popen(aufruf(ordner) if os.path.exists(BWRAP) else ["/bin/sh", "-c", _BEFEHL.replace("/arbeit", ordner)],'),
    ("kein Zeitlimit", V, "timeout=FRIST_S)\n    except", "timeout=None)\n    except"),
    ("Arbeitsordner bleibt liegen", V, "            shutil.rmtree(ordner, ignore_errors=True)", "            pass"),
    ("krumme Masse gehen hinaus", A, "await asyncio.to_thread(_fv.richten,", "await asyncio.to_thread(str,"),
    ("Masse werden abgeschnitten statt erhalten", V, 'f\'="{round(float(m[1]))}"\'', "'=\"0\"'"),
    ("auch Text wird gerundet", V, "text = _MASS_TAG.sub(lambda t: _KOMMAZAHL.sub(", "text = re.sub('(?s).+', lambda t: _KOMMAZAHL.sub("),
    ("beschaedigte Datei wird nicht gemeldet", V, "                (s.left, s.top, s.width, s.height)", "                (s.name,)"),
    ("Vorlagendatei gilt als beschaedigt", V, "    except ValueError:\n        return []", "    except ValueError:\n        return [BESCHAEDIGT]"),
    ("fehlende Hausvorlage wird nicht gemeldet", V, "return [OHNE_VORLAGE] if z.read(design) == v.read(design) else []", "return []"),
    ("jedes Design gilt als Standarddesign", V, "if z.read(design) == v.read(design)", "if z.read(design)"),
    ("Schaden ohne Bild geht verloren", V, '        if not _rendern(ordner):\n            return "", fehler', '        if not _rendern(ordner):\n            return "", []'),
    ("Modell erfaehrt den Vorlagenpfad nicht", A, "if _fv.OHNE_VORLAGE in fehler else", "if False else"),
    ("hohe Folie waechst ungebremst", V, "-scale-to {KACHEL_B} ", "-scale-to-x {KACHEL_B} -scale-to-y -1 "),
]


def kopie_anlegen(ziel: Path) -> None:
    ohne = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(ROOT / "backend", ziel / "backend", ignore=ohne)
    (ziel / "tests").mkdir(exist_ok=True)
    shutil.copytree(ROOT / "tests" / "lib", ziel / "tests" / "lib", ignore=ohne)
    for name in (WAECHTER, "tests/test_doc_delivery.py"):
        shutil.copy2(ROOT / name, ziel / name)


def lauf(wurzel: Path) -> tuple:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([PY, str(wurzel / WAECHTER)], capture_output=True, text=True, env=env, cwd=str(wurzel))
    return r.returncode, "Ergebnis:" in r.stdout, r.stdout.count("  ✗ "), "\n".join(z for z in r.stdout.splitlines() if "✗" in z) + (r.stdout + r.stderr)[-300:]


def main() -> int:
    nur = os.environ.get("GEGEN_VORSCHAU_NUR", "")
    proben = [p for p in PROBEN if nur.lower() in p[0].lower()]
    with tempfile.TemporaryDirectory(prefix="gegen_vorschau_") as tmp:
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

        with ThreadPoolExecutor(max_workers=max(1, int(os.environ.get("GEGEN_VORSCHAU_PARALLEL", "8")))) as pool:
            zeilen = []
            for z in [pool.submit(probe, i, *p) for i, p in enumerate(proben)]:
                zeilen.append(z.result())
                print(zeilen[-1], flush=True)
        gebissen = sum(z.startswith("  BISS") for z in zeilen)
        print(f"ERGEBNIS: {gebissen}/{len(proben)} Proben beissen")
        return 0 if gebissen == len(proben) else 1


if __name__ == "__main__":
    sys.exit(main())
