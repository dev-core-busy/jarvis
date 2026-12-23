#!/usr/bin/env python3
"""Gegenproben zur Auslieferung von Ergebnisdateien – beissen die Waechter einzeln?

Gegenstand sind die drei Aenderungen vom 2026-10-06 (Vorfall auf ECHT:
PDF -> JPEG, "weder vorschau noch download link"):
  a) Seiten-Geschwister (`foo.jpg` -> `foo-1.jpg`) werden ausgeliefert, und ein
     blosser Name ohne Datei wird GEMELDET statt still uebergangen,
  b) die Meldung traegt `persist` und ueberlebt damit das Laufende im Frontend,
  c) der Prompt verlangt, den Dateinamen vor dem Nennen GESEHEN zu haben.

Gefahren werden ZWEI Waechter: tests/test_doc_delivery.py (Backend) und
tests/test_chat_status_sichtbar.js (Frontend). Jede Probe dreht GENAU EINE
Zusage zurueck und erwartet FAIL. Eine Probe, die nicht beisst, ist ein
Testmangel – oder die Zusage existiert gar nicht; das ist die erste Frage,
nicht die letzte (Register).

    python3 tests/gegen_doc_delivery.py

⚠ NICHT in einem Sammellauf mitfahren lassen: diese Datei PATCHT den
Arbeitsbaum. Wird sie mitten in einer Probe abgeschossen, nimmt der naechste
Start den Rueckstand ueber die Laufmarke selbst zurueck.

Harness-Regeln, jede aus einem bezahlten Vorfall:
  * VOR jeder Probe auf Platte sichern, danach byte-genau (md5) zuruecklegen.
  * LAUFMARKE gegen Rueckstaende nach `kill -9` (ein `kill` fuehrt kein atexit
    aus).
  * Die Sicherungsliste wird als REGEL geprueft, nicht gepflegt -> Exit 2.
  * Gemessen wird an der BILANZZEILE, nicht am Exit-Code allein.
  * Jede Ersetzung hat eine Trefferkontrolle, sonst "beisst" sie scheinbar
    nicht, weil sie gar nicht griff.
"""

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import hashlib
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

WAECHTER = {
    "py": ROOT / "tests" / "test_doc_delivery.py",
    "js": ROOT / "tests" / "test_chat_status_sichtbar.js",
}

DATEIEN = [
    "backend/agent.py",
    "frontend/js/chat.js",
    "frontend/css/chat.css",
    "tests/test_doc_delivery.py",
    "tests/test_chat_status_sichtbar.js",
    "backend/lauf_tmp.py",
    "skills/confluence/main.py",
    "backend/documents.py",
]

SICHER = Path.home() / ".gegen-docdelivery"
MARKE = SICHER / ".laeuft"
# Ablage nach geordnetem Ende abraeumen (tests/lib/gegen_ablage.py) - VOR jedem
# atexit.register dieses Skripts, damit es als Letztes laeuft (atexit: LIFO).
import gegen_ablage  # noqa: E402
gegen_ablage.abraeumen_bei_ende(SICHER, marke=MARKE)


def md5(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest()


def sichern():
    SICHER.mkdir(parents=True, exist_ok=True)
    for rel in DATEIEN:
        # Relativer PFAD als Schluessel, nicht der Basisname: es gibt mehrere
        # gleichnamige Dateien im Projekt.
        (SICHER / rel.replace("/", "__")).write_bytes((ROOT / rel).read_bytes())
    MARKE.write_text("1")


def zurueck(pruefen=True):
    for rel in DATEIEN:
        q = SICHER / rel.replace("/", "__")
        if not q.is_file():
            continue
        (ROOT / rel).write_bytes(q.read_bytes())
        if pruefen and md5(ROOT / rel) != md5(q):
            print(f"  ⚠ {rel} NICHT byte-gleich wiederhergestellt")
    MARKE.unlink(missing_ok=True)


def lauf(welcher: str):
    """Waechter fahren; (fails, bilanz_vorhanden, rc).

    Die beiden Waechter schreiben verschiedene Bilanzzeilen – beide Formen
    werden gelesen, damit ein Formatwechsel nicht als "stumm" durchgeht.
    """
    datei = WAECHTER[welcher]
    befehl = [sys.executable, str(datei)] if welcher == "py" else ["node", str(datei)]
    # Ohne Bytecode: `backend/lauf_tmp.py` wird importiert, und eine .pyc aus
    # einer Probe kann bei gleicher Groesse und Sekunde spaeter wieder geladen
    # werden (Register, 2026-09-29).
    import os as _os
    r = subprocess.run(befehl, capture_output=True, text=True, timeout=300,
                       cwd=str(ROOT), env={**_os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    m = (re.search(r"(\d+)\s*ok,\s*(\d+)\s*Fehler", r.stdout)
         or re.search(r"Ergebnis:\s*(\d+)\s*OK,\s*(\d+)\s*FAIL", r.stdout))
    if not m:
        return None, False, r.returncode
    return int(m.group(2)), True, r.returncode


def patch(rel, alt, neu):
    """Ersetzt GENAU EINMAL, mit Trefferkontrolle."""
    p = ROOT / rel
    s = p.read_text(encoding="utf-8")
    if s.count(alt) < 1:
        raise AssertionError(f"SABOTAGE TRIFFT NICHT in {rel}: {alt[:80]!r}")
    p.write_text(s.replace(alt, neu, 1), encoding="utf-8")


# ── Rueckstand eines abgeschossenen Laufs zuerst zuruecknehmen ───────────────
if MARKE.exists():
    print("⚠ Rueckstand eines abgebrochenen Laufs gefunden – nehme ihn zurueck")
    zurueck()

PROBEN = []       # (label, welcher_waechter, rel, alt, neu)


def probe(label, welcher, rel, alt, neu):
    PROBEN.append((label, welcher, rel, alt, neu))


# ═════════════════════════════════════════════════════════════════════════════
# A – Seiten-Geschwister (der gemeldete Fall)
probe("Geschwister-Suche abgeschaltet (Zustand vor dem Fix)", "py",
      "backend/agent.py",
      "                _geschwister = _seiten_geschwister(raw)",
      "                _geschwister = []")

probe("Zahlen-Pruefung weg: jeder Zusatz gilt als Seite", "py",
      "backend/agent.py",
      "                    if not t or not t.group(1).isdigit():",
      "                    if not t:")

# Entfallen 2026-12-02: "Suchraum auf das gemeinsame /tmp aufgezogen". Mit eigenem
# Arbeitsverzeichnis liefert schon `fremder_tmp_bereich` nichts mehr von dort aus
# (eigene Probe unten) – die Sabotage des Suchraums allein bleibt wirkungslos.

probe("mtime-Schranke der Namenstreffer uebersprungen", "py",
      "backend/agent.py",
      "            if not _aus_diesem_lauf(found):\n"
      "                _log(f\"Namens-Treffer verworfen (nicht aus diesem Lauf): {found}\")\n"
      "                delivered.add(key)\n"
      "                return\n",
      "")

# Der GUERTEL unter dem Suchraum: solange `_search_dirs` das
# Projektverzeichnis nicht enthaelt, kann die Ortsschranke nichts fangen –
# eine Probe, die nur sie entfernt, ist zu Recht stumm. Messbar wird sie,
# wenn man den Suchraum ausweitet UND den Guertel wegnimmt: dann geht eine
# Zustandsdatei aus dem Projektverzeichnis als "Ergebnis" heraus.
probe("Suchraum auf proj ausgeweitet (Guertel haelt)", "py",
      "backend/agent.py",
      "        _search_dirs = [docs_dir] + _arb_roots",
      "        _search_dirs = [docs_dir, proj] + _arb_roots")

probe("Suchraum auf proj AUSGEWEITET und Ortsschranke weg", "py",
      "backend/agent.py",
      "        _search_dirs = [docs_dir] + _arb_roots",
      "        _search_dirs = [docs_dir, proj] + _arb_roots\n"
      "        _unter_arbeit_echt = _unter_arbeit\n"
      "        _unter_arbeit = lambda _p: True")

probe("Secret-Schranke der Namenstreffer uebersprungen", "py",
      "backend/agent.py",
      "            if _ist_geheim(found):\n"
      "                _log(f\"Namens-Treffer abgelehnt (Secret): {found.name}\")\n"
      "                return\n",
      "")

probe("Seiten-Deckel entfernt", "py",
      "backend/agent.py",
      "                    for _g in _geschwister[:_SEITEN_DECKEL]:",
      "                    for _g in _geschwister:")

probe("abgeschnittene Seiten werden NICHT genannt (stiller Verlust)", "py",
      "backend/agent.py",
      "                    if len(_geschwister) > _SEITEN_DECKEL:\n"
      "                        _zuviele.append((raw, len(_geschwister)))",
      "                    pass")

probe("Geschwister NUMERISCH sortiert -> Reihenfolge verdreht", "py",
      "backend/agent.py",
      "            treffer.sort()",
      "            treffer.sort(reverse=True)")

# B – blosser Name ohne Datei: Meldung statt Stille
probe("Meldung fuer blosse Namen entfernt (nacktes continue wie vorher)", "py",
      "backend/agent.py",
      "                elif melden and _nichts_geliefert() and not _ist_anhangname(raw):",
      "                elif False:")

probe("Anhang-Schranke raus (Eingabename wuerde gemeldet)", "py",
      "backend/agent.py",
      "            return False\n\n        async def _liefere_namenstreffer",
      "            return False\n\n        _ist_anhangname = lambda _n: False\n\n"
      "        async def _liefere_namenstreffer")

probe("Meldeauftrag ignoriert – BEIDE Schranken weg (warnt verfrueht)", "py",
      "backend/agent.py",
      "            if not melden or _bereits:\n                return\n",
      "            if _bereits:\n                return\n")

probe("Meldung auch neben fertigem Chip (Fehler vom 2026-09-04 zurueck)", "py",
      "backend/agent.py",
      "                elif melden and _nichts_geliefert() and not _ist_anhangname(raw):",
      "                elif melden and not _ist_anhangname(raw):")

# C – persist: die Meldung ueberlebt das Laufende
probe("persist an der Liefer-Warnung entfernt", "py",
      "backend/agent.py",
      '                "erneut erzeugen lassen.",\n                highlight=True, persist=True)',
      '                "erneut erzeugen lassen.",\n                highlight=True)')

probe("persist-Feld wird nicht gesendet (Backend-Haelfte)", "py",
      "backend/agent.py",
      '            if persist:\n                msg["persist"] = True\n',
      "")

probe("chat.js: persist-Block entfernt (Zustand vor dem Fix)", "js",
      "frontend/js/chat.js",
      "        if (msg.persist) {\n"
      "            if (_detached) return;   // fremde Sitzung: hier nichts zeichnen\n"
      "            _clearActivity();        // Spinner weg, die Meldung bleibt stehen\n"
      "            addStatusLine(text, true);\n"
      "            return;\n"
      "        }\n",
      "")

probe("chat.js: persist-Block HINTER die Praefix-Regel (nie erreicht)", "js",
      "frontend/js/chat.js",
      "        if (msg.persist) {\n"
      "            if (_detached) return;   // fremde Sitzung: hier nichts zeichnen\n"
      "            _clearActivity();        // Spinner weg, die Meldung bleibt stehen\n"
      "            addStatusLine(text, true);\n"
      "            return;\n"
      "        }\n\n"
      "        if (msg.highlight && !isStatus) {",
      "        if (msg.highlight && !isStatus) {")

probe("chat.js: Warn-Aufmachung weggelassen (leise graue Zeile)", "js",
      "frontend/js/chat.js",
      "            addStatusLine(text, true);",
      "            addStatusLine(text);")

probe("chat.js: _clearActivity() im persist-Zweig vergessen (Spinner bleibt)", "js",
      "frontend/js/chat.js",
      "            _clearActivity();        // Spinner weg, die Meldung bleibt stehen\n",
      "")

# Die Schriftfarbe ist THEMENABHAENGIG – jede Haelfte einzeln geprobt.
probe("chat.css: im HELLEN Thema nacktes var(--danger) (3,76:1)", "js",
      "frontend/css/chat.css",
      "body.light .msg-status-warn {\n"
      "    color: color-mix(in srgb, var(--danger) 78%, #000);\n}",
      "body.light .msg-status-warn {\n    color: var(--danger);\n}")

probe("chat.css: EINE Farbe fuer beide Themen (dunkel 3,08:1)", "js",
      "frontend/css/chat.css",
      "    color: var(--danger);\n    background: var(--bg-secondary);",
      "    color: color-mix(in srgb, var(--danger) 78%, #000);\n"
      "    background: var(--bg-secondary);")

probe("chat.css: Themenregel ganz entfernt (hell faellt zurueck)", "js",
      "frontend/css/chat.css",
      "\nbody.light .msg-status-warn {\n"
      "    color: color-mix(in srgb, var(--danger) 78%, #000);\n}\n",
      "\n")

probe("chat.css: Warn-Zeile wieder 12 px und zentriert", "js",
      "frontend/css/chat.css",
      "    font-size: 14px;\n    text-align: left;\n"
      "    color: var(--danger);",
      "    font-size: 12px;\n    text-align: center;\n"
      "    color: var(--danger);")

probe("chat.css: Flaeche durchscheinend (liegt ueber dem Verlauf)", "js",
      "frontend/css/chat.css",
      "    background: var(--bg-secondary);\n    border-left: 3px solid var(--danger);",
      "    border-left: 3px solid var(--danger);")

# ─── Warnschriften der Bestaetigungskarte (Code-Review 2026-10-24) ──────────
# Beide Texte MUESSEN auffaellig sein: der eine sagt, dass der Empfaenger
# fehlt, der andere, dass die Adresse ungeprueft ist. Die erste Fassung hing
# ihre Themen-Korrektur an `body.dark` – eine Klasse, die dieses Projekt
# nirgends setzt. Im Regelfall (dunkel, ohne Klasse) galt damit die Abdunklung.
probe("chat.css: Pflichthinweis im dunklen Thema abgedunkelt (3,08:1)", "js",
      "frontend/css/chat.css",
      "    color: var(--danger);\n}\nbody.light .jv-best-pflicht",
      "    color: color-mix(in srgb, var(--danger) 78%, #000);\n}"
      "\nbody.light .jv-best-pflicht")

probe("chat.css: Pflichthinweis ohne Themenregel (hell 3,76:1)", "js",
      "frontend/css/chat.css",
      "\nbody.light .jv-best-pflicht { color: color-mix(in srgb, var(--danger) 78%, #000); }\n",
      "\n")

# ⚠ Diese Probe misst die FLAECHE: die Herkunfts-Warnung liegt auf
# `--surface-variant`, wo das nackte --danger nur 4,22:1 haelt – auf der
# Kartenflaeche waeren es 4,71:1 und damit in Ordnung. Eine Pruefung, die alle
# Warnschriften gegen `--bg-secondary` rechnet, bleibt hier stumm.
probe("chat.css: Herkunfts-Warnung dunkel ohne Aufhellung (4,22:1)", "js",
      "frontend/css/chat.css",
      "    color: color-mix(in srgb, var(--danger) 85%, #fff);",
      "    color: var(--danger);")

probe("chat.css: Herkunfts-Warnung ohne Themenregel (hell faellt auf die "
      "Aufhellung zurueck)", "js",
      "frontend/css/chat.css",
      "\nbody.light .jv-best-herkunft.is-uebernommen {\n"
      "    color: color-mix(in srgb, var(--danger) 78%, #000);\n}\n",
      "\n")

# D – der Prompt (c)
probe("Prompt-Regel 'Namen erst nennen, wenn gesehen' entfernt", "py",
      "backend/agent.py",
      "    - NENNE einen Dateinamen erst, wenn du ihn GESEHEN hast.",
      "    - (Hinweis entfernt.) Frueher hier: ")

# E – Drift-Schranken an den Waechtern selbst
probe("Prompt nennt den Ausweg -singlefile nicht mehr", "py",
      "backend/agent.py",
      "Soll genau eine Bilddatei ohne Seitenzusatz entstehen: `pdftoppm -singlefile`.",
      "")

probe("Fehler-Praefixliste im Waechter leer (Regel trivial wahr)", "py",
      "tests/test_doc_delivery.py",
      '        _FEHLER_PRAEFIXE = ("⚠️", "❌")',
      '        _FEHLER_PRAEFIXE = ()')


# F – Download-EINGABE (Vorfall 2026-11-09, ECHT: Handbuch nach dem Download
# verschoben, `pdftotext` ins Leere). Jede Schranke einzeln.
probe("Eingabe-Schranke in Zweig (b) entfernt (Zustand vor dem Fix)", "py",
      "backend/agent.py",
      "            if _ist_eingabe(rp):\n                continue\n",
      "")

probe("Eingabe in (b) als geliefert vermerkt (sperrt den Liefer-Marker)", "py",
      "backend/agent.py",
      "            if _ist_eingabe(rp):\n                continue\n",
      "            if _ist_eingabe(rp):\n                delivered.add(key)\n"
      "                continue\n")

probe("Eingabe-Schranke in Zweig (c) entfernt (Name in der Endantwort)", "py",
      "backend/agent.py",
      "            if _ist_eingabe(found):\n                return\n",
      "")

probe("Liefer-Marker verschiebt auch eine Eingabe", "py",
      "backend/agent.py",
      "_ingest(rp, docs_dir / fname, behalten=_ist_eingabe(rp))",
      "_ingest(rp, docs_dir / fname)")

probe("_ingest ignoriert `behalten`", "py",
      "backend/agent.py",
      "            if behalten:\n                return\n            try:\n                _Path(src).unlink()",
      "            try:\n                _Path(src).unlink()")

probe("Register merkt nur den Pfad, nicht die Fassung", "py",
      "backend/lauf_tmp.py",
      "        return _eingaben.get(k[0]) == k[1]",
      "        return k[0] in _eingaben")

probe("Confluence-Werkzeug meldet die Datei nicht an", "py",
      "skills/confluence/main.py",
      "                    _lt.eingabe_merken(path)\n",
      "                    pass\n")

# G – Anhang-EINGABE (Vorfall 2026-11-23, ECHT: 7z-Anhang nach dem ersten
# Werkzeugschritt verschoben, der Benutzer sollte ihn "erneut anhaengen";
# dazu der eigene Upload als zweiter Chip). Jede Schranke einzeln.
probe("Praedikat kennt die Anhang-Kopie nicht (Zustand vor dem Fix)", "py",
      "backend/agent.py",
      "                if _lauf_tmp.ist_eingabe(pfad) or _lauf_tmp.ist_anhang_kopie(pfad):\n",
      "                if _lauf_tmp.ist_eingabe(pfad):\n")
probe("Praedikat kennt den Roh-Upload nicht (zweiter Chip)", "py",
      "backend/agent.py",
      "                    return _documents.ist_upload(pfad.name, pfad.stat().st_mtime)\n",
      "                    return False\n")
probe("Praedikat fragt den Upload ohne Fassung (Ergebnis gleichen Namens bliebe liegen)", "py",
      "backend/agent.py",
      "return _documents.ist_upload(pfad.name, pfad.stat().st_mtime)",
      "return _documents.ist_upload(pfad.name)")
probe("Ortspruefung ohne ANH_ROOT-Zweig", "py",
      "backend/lauf_tmp.py",
      "    if anh in p.parents:\n        return True\n",
      "")
probe("Ortspruefung ohne Isolation: Muster auch in Unterverzeichnissen", "py",
      "backend/lauf_tmp.py",
      "    return p.parent == tmp and bool(_ANHANG_NAME_RE.match(p.name))",
      "    return bool(_ANHANG_NAME_RE.match(p.name))")
probe("Ortspruefung loest Symlinks nicht auf", "py",
      "backend/lauf_tmp.py",
      "        p = Path(os.path.realpath(str(pfad)))\n        anh = ",
      "        p = Path(str(pfad))\n        anh = ")
probe("Upload-Frage ignoriert die Fassung (mtime)", "py",
      "backend/documents.py",
      "        return float(mtime) <= float(entry.get(\"ts\") or 0) + 2",
      "        return True")

# F-19 (Pentest "Hardening"): fremde Dateien in data/documents – je Zweig EINE
# Probe, weil jeder Zweig die Schranke selbst ruft.
probe("F-19: Eigentuemer-Schranke im Liefer-Marker entfernt", "py",
      "backend/agent.py",
      "            if _fremde_ablage(rp):\n"
      "                _verfehlt_merken(raw, disp_name, \"Datei gehört einem anderen Benutzer\")\n",
      "            if False:\n"
      "                _verfehlt_merken(raw, disp_name, \"Datei gehört einem anderen Benutzer\")\n")
probe("F-19: Eigentuemer-Schranke im Pfad-Zweig (b) entfernt", "py",
      "backend/agent.py",
      "            if _fremde_ablage(rp):\n"
      "                _log(f\"Pfad-Treffer abgelehnt (fremde Datei): {rp.name}\")\n",
      "            if False:\n"
      "                _log(f\"Pfad-Treffer abgelehnt (fremde Datei): {rp.name}\")\n")
probe("F-19: Eigentuemer-Schranke im Namens-Zweig (c) entfernt", "py",
      "backend/agent.py",
      "            if _fremde_ablage(found):\n",
      "            if False:\n")
probe("F-19: Schranke prueft gar nicht (immer unprivilegiert gedacht -> nie)", "py",
      "backend/agent.py",
      "        _fremd_pruefen = _lauf_tmp.aktueller_lauf() is not None\n",
      "        _fremd_pruefen = False\n")

probe("Auslieferung aus dem echten /tmp trotz eigenem Arbeitsverzeichnis", "py",
      "backend/agent.py",
      "                return _lauf_tmp.fremder_tmp_bereich(pfad, _owner)\n",
      "                return False\n")


# ═════════════════════════════════════════════════════════════════════════════
# Ueberschriebene Dateien (2026-12-23): der Benutzer bekommt die letzte Fassung
A = "backend/agent.py"
probe("neue Fassung gilt als erledigt (Stand vor dem Fix)", "py", A,
      "                if stand in delivered or not any(k[:2] == (\"stand\", key) for k in delivered):\n",
      "                if True:\n")
probe("jede Zwischenfassung geht sofort hinaus", "py", A,
      "                    if aus_werkzeug and (\"nachbessern\", key) not in delivered:",
      "                    if False:")
probe("inhaltsgleiche Datei gilt als neue Fassung", "py", A,
      "                    if gleich:\n                        return True\n", "")
probe("verglichen wird mit irgendeiner frueheren Fassung", "py", A,
      "                delivered.discard(alt)\n                delivered.add((\"neufassung\", key))",
      "                delivered.add((\"neufassung\", key))")
probe("Eingaben des Aufrufers werden ausgeliefert", "py", A,
      " or not any(k[:2] == (\"stand\", key) for k in delivered):", ":")
probe("neue Fassung ist nicht gekennzeichnet", "py", A,
      "\" (neue Fassung)\" if", "\"\" if")
probe("Namenszweig merkt sich die Fassung nicht", "py", A,
      "                _fassung_merken(found, docs_dir / fname)\n", "")
probe("Nachlieferung verliert den Anzeigenamen", "py", A, "{pfad}|{namen[pfad]}", "{pfad}")
probe("Lauf liefert am Ende nicht nach", "py", A,
      "            await self._fassungen_nachliefern(ws, _delivered_docs, username, _task_start_time)\n", "")

# ── REGEL statt gepflegter Liste ────────────────────────────────────────────
_fremd = {rel for _, _, rel, _, _ in PROBEN} - set(DATEIEN)
if _fremd:
    print(f"ABBRUCH: Proben fassen Dateien an, die nicht gesichert werden: {_fremd}")
    sys.exit(2)

# ── Basislauf BEIDER Waechter MUSS gruen sein ───────────────────────────────
print("Basislauf …")
sichern()
for _w in WAECHTER:
    _f, _b, _rc = lauf(_w)
    if not _b:
        print(f"ABBRUCH: Basislauf {_w} ohne Bilanzzeile (rc={_rc})")
        zurueck()
        sys.exit(2)
    if _f != 0:
        print(f"ABBRUCH: Basislauf {_w} ist NICHT gruen ({_f} FAIL) – "
              "ohne gruene Basis ist keine Gegenprobe deutbar")
        zurueck()
        sys.exit(2)
    print(f"  {_w}: gruen (0 FAIL)")
print()

beissen = stumm = 0
for label, welcher, rel, alt, neu in PROBEN:
    try:
        patch(rel, alt, neu)
    except AssertionError as e:
        print(f"  ⚠ PROBEN-MANGEL  {label}\n      {e}")
        stumm += 1
        zurueck(pruefen=False)
        sichern()
        continue
    fails, bilanz, rc = lauf(welcher)
    zurueck()
    sichern()
    if rc == 2:
        # "Konnte nicht laufen" ist bei einer Schranken-Probe der GEWOLLTE
        # Ausgang und muss von "stumm" unterscheidbar sein.
        print(f"  beisst (Exit 2)    [{welcher}] {label}")
        beissen += 1
    elif not bilanz:
        print(f"  ⚠ OHNE BILANZ     [{welcher}] {label} (abgebrochen statt FAIL, rc={rc})")
        stumm += 1
    elif fails:
        print(f"  beisst ({fails} FAIL)   [{welcher}] {label}")
        beissen += 1
    else:
        print(f"  ⚠ STUMM           [{welcher}] {label}")
        stumm += 1

zurueck()
print(f"\nErgebnis: {beissen} von {len(PROBEN)} Proben beissen, {stumm} stumm")
for rel in DATEIEN:
    q = SICHER / rel.replace("/", "__")
    if q.is_file() and md5(ROOT / rel) != md5(q):
        print(f"  ⚠ RUECKSTAND in {rel}")
sys.exit(1 if stumm else 0)
