#!/usr/bin/env python3
"""Gegenproben zu den Denktiefe-Waechtern (test_denktiefe_chat.py,
test_denktiefe_chat_ui.js).

Jede Probe nimmt GENAU EINE Zusage weg und misst, ob der zustaendige Waechter
mit Exit 1 UND einer FAIL-Zeile antwortet. Exit 2 oder ein Absturz zaehlen
NICHT als Biss (Register).

Sabotiert wird eine KOPIE (backend/, frontend/js/, frontend/chat.html,
tests/lib und die beiden Waechter in einem Wegwerf-Verzeichnis, node_modules
als Verweis) – der Arbeitsbaum wird nie beschrieben. Ohne gruenen Basislauf
beider Waechter auf der Kopie ist keine Probe deutbar (Exit 2).

    python3 tests/gegen_denktiefe_chat.py
"""
from __future__ import annotations

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = "tests/test_denktiefe_chat.py"
JS = "tests/test_denktiefe_chat_ui.js"

# (Name, Waechter, Datei, alt, neu)
PROBEN = [
    # ── Ablage / Endpunkte (Python)
    ("Sitzung: 'Auto' loescht den Schluessel statt ihn zu setzen", PY, "backend/chat_sessions.py",
     '        meta["denktiefe"] = w\n',
     '        if w:\n            meta["denktiefe"] = w\n        else:\n            meta.pop("denktiefe", None)\n'),
    ("Pruefung nimmt jeden Wert an", PY, "backend/chat_sessions.py",
     "    return w if w in DENKTIEFE_STUFEN else None\n",
     "    return w\n"),
    ("Stufen weichen von llm.REASONING_LEVELS ab", PY, "backend/chat_sessions.py",
     'DENKTIEFE_STUFEN = ("off", "low", "medium", "high", "max")\n',
     'DENKTIEFE_STUFEN = ("off", "low", "medium", "high")\n'),
    ("Vorgabe: Benutzer aus dem Rumpf", PY, "backend/main.py",
     '        gespeichert = cs.save_denktiefe(user, wert)\n',
     '        gespeichert = cs.save_denktiefe(body.get("user") or user, wert)\n'),
    ("Vorgabe: Ungueltiges wird zu Auto statt 400", PY, "backend/main.py",
     '        return JSONResponse({"ok": False, "error": "Unbekannte Denktiefe."}, status_code=400)\n'
     '    try:\n        gespeichert = cs.save_denktiefe(user, wert)\n',
     '        wert = ""\n'
     '    try:\n        gespeichert = cs.save_denktiefe(user, wert)\n'),
    # ── Befund 7 (Review 2026-12-20): Schreibfehler nicht als Erfolg melden
    ("B7: Ablage verschluckt den Schreibfehler wieder", PY, "backend/chat_sessions.py",
     '            p.write_text(json.dumps({"wert": w}), encoding="utf-8")\n',
     '            try:\n                p.write_text(json.dumps({"wert": w}), encoding="utf-8")\n'
     '            except OSError:\n                pass\n'),
    ("B7: Auto verschluckt den Loeschfehler", PY, "backend/chat_sessions.py",
     '            p.unlink(missing_ok=True)\n',
     '            try:\n                p.unlink(missing_ok=True)\n            except OSError:\n                pass\n'),
    # Anker mit der Journalzeile davor: denselben Rueckgabesatz hat seit dem
    # Restpunkt auch der Sitzungs-Endpunkt (eigene Probe darunter).
    ("B7: Endpunkt meldet trotz Fehler ok", PY, "backend/main.py",
     '        print(f"[Denktiefe] Vorgabe fuer {user!r} nicht gespeichert: {e}", flush=True)\n'
     '        return JSONResponse({"ok": False, "error": "Die Denktiefe konnte nicht gespeichert werden."},\n'
     '                            status_code=500)\n',
     '        print(f"[Denktiefe] Vorgabe fuer {user!r} nicht gespeichert: {e}", flush=True)\n'
     '        gespeichert = wert\n'),
    ("Restpunkt: Sitzungs-Endpunkt laesst den Schreibfehler durch", PY, "backend/main.py",
     '    try:\n        saved = cs.save_session_denktiefe(user, sid, wert)\n    except OSError as e:\n',
     '    saved = cs.save_session_denktiefe(user, sid, wert)\n    if False:\n'),
    # Zwei Schranken fuer dieselbe Frage (Grund an der Zeile in main.py) – die
    # Probe nimmt BEIDE, sonst haelt die jeweils andere und die Probe bleibt stumm.
    ("Sitzung: Zugehoerigkeit nicht geprueft (beide Schranken)", PY, "backend/main.py",
     ('    keine Ruecknahme auf die Vorgabe des Benutzers.\n    """\n    from backend import chat_sessions as cs\n'
      '    if not cs._valid(user, sid):\n        return JSONResponse({"ok": False, "error": "Nicht gefunden"}, status_code=404)\n',
      '    if saved is None:\n        return JSONResponse({"ok": False, "error": "Nicht gefunden"}, status_code=404)\n'
      '    return JSONResponse({"ok": True, "wert": saved})\n'),
     ('    keine Ruecknahme auf die Vorgabe des Benutzers.\n    """\n    from backend import chat_sessions as cs\n',
      '    return JSONResponse({"ok": True, "wert": saved})\n')),
    ("Einzelabruf: denktiefe_set heisst 'nicht leer'", PY, "backend/main.py",
     '                         "denktiefe_set": "denktiefe" in meta,\n',
     '                         "denktiefe_set": bool(meta.get("denktiefe")),\n'),
    ("WebSocket fuellt fehlendes Feld aus der Vorgabe auf", PY, "backend/main.py",
     '        reasoning_effort = _norm_effort(msg.get("reasoning_effort"))\n',
     '        reasoning_effort = _norm_effort(msg.get("reasoning_effort")) or _norm_effort('
     '__import__("backend.chat_sessions", fromlist=["x"]).get_denktiefe(_ws_user))\n'),
    # ── Oberflaeche (JS)
    ("Auto schickt trotzdem ein Feld", JS, "frontend/js/denktiefe_chat.js",
     "        if (w) msg.reasoning_effort = w;\n",
     "        msg.reasoning_effort = w;\n"),
    ("Wahl je Chat wird ignoriert", JS, "frontend/js/denktiefe_chat.js",
     "        return _chat.has(sid) ? _chat.get(sid) : _vorgabe;\n",
     "        return _vorgabe;\n"),
    ("gespeichertes 'Auto' gilt als unverstellt", JS, "frontend/js/denktiefe_chat.js",
     "            } else if (sdata && sdata.denktiefe_set && gueltig(sdata.denktiefe || '')) {\n",
     "            } else if (sdata && sdata.denktiefe && gueltig(sdata.denktiefe)) {\n"),
    ("sensibler Chat schickt seine Wahl an den Server", JS, "frontend/js/denktiefe_chat.js",
     "        if (_sens(sid) || !_umg) { zeigen(); return; }\n",
     "        if (!_umg) { zeigen(); return; }\n"),
    ("Wahl geht an die Vorgabe statt an die Sitzung", JS, "frontend/js/denktiefe_chat.js",
     "            return fetch('/api/chat/sessions/' + encodeURIComponent(sid) + '/denktiefe', {\n",
     "            return fetch('/api/chat/denktiefe', {\n"),
    ("Wahl vor der ersten Sitzung geht verloren", JS, "frontend/js/denktiefe_chat.js",
     "        if (_ohneSid !== null && !_chat.has(sid)) {\n",
     "        if (false) {\n"),
    ("chat.js: Auftrag ohne Denktiefe", JS, "frontend/js/chat.js",
     "        if (window.JarvisDenktiefe) window.JarvisDenktiefe.auftrag(msg);\n",
     ""),
    ("chat.js: Sitzungswechsel setzt den Pulldown nicht", JS, "frontend/js/chat.js",
     "        if (window.JarvisDenktiefe) window.JarvisDenktiefe.sitzung(sid, _sdata);\n",
     ""),
    # ── Wettlauf beim Chatwechsel (Befund 10, 2026-12-20)
    ("chat.js: kein Abbruch nach dem Sitzungsabruf", JS, "frontend/js/chat.js",
     "            if (sid) _sdata = await _csGet(sid);\n            if (gen !== _restoreGen || sid !== _activeSid) return;\n",
     "            if (sid) _sdata = await _csGet(sid);\n"),
    ("chat.js: kein Abbruch nach der Wissens-Vorauswahl", JS, "frontend/js/chat.js",
     "                const _kbDef = await _kbDefAlsAuswahl();\n                if (gen !== _restoreGen || sid !== _activeSid) return;\n",
     "                const _kbDef = await _kbDefAlsAuswahl();\n"),
    ("chat.js: kein Abbruch nach der SQL-Vorauswahl", JS, "frontend/js/chat.js",
     "                const _sqlDef = await _sqlDefLaden();\n                if (gen !== _restoreGen || sid !== _activeSid) return;\n",
     "                const _sqlDef = await _sqlDefLaden();\n"),
    ("chat.js: Generation wird nicht hochgezaehlt", JS, "frontend/js/chat.js",
     "        const gen = ++_restoreGen;\n",
     "        const gen = _restoreGen;\n"),
    ("chat.js: Denktiefe an die DANN aktive Sitzung", JS, "frontend/js/chat.js",
     "window.JarvisDenktiefe.sitzung(sid, _sdata);",
     "window.JarvisDenktiefe.sitzung(_activeSid, _sdata);"),
    ("chat.js: _switchSession setzt nach Weiterwechsel fort", JS, "frontend/js/chat.js",
     "        if (sid !== _activeSid) return;\n        _updateContextIndicator();\n",
     "        _updateContextIndicator();\n"),
    ("chat.js: Einstellungen setzen die Vorgabe nicht", JS, "frontend/js/chat.js",
     "                        if (window.JarvisDenktiefe) window.JarvisDenktiefe.vorgabeSetzen(d.wert || '');\n",
     ""),
    ("chat.html: Modul NACH chat.js eingebunden", JS, "frontend/chat.html",
     '<script src="/static/js/denktiefe_chat.js?v=2"></script>\n<script src="/static/js/chat.js?v=',
     '<script src="/static/js/chat.js?v=999"></script>\n<script src="/static/js/denktiefe_chat.js?v=2"></script>\n<script src="/static/js/x.js?v='),
    # ── Ungespeicherte Wahl (Vorfall ECHT 2026-12-13: PUT ins 404, der naechste
    #    Wechsel setzte still auf die Vorgabe zurueck)
    ("Serverstand ueberschreibt eine unbestaetigte Wahl", JS, "frontend/js/denktiefe_chat.js",
     "            if (_offen.has(sid)) {\n",
     "            if (false) {\n"),
    ("Rueckwechsel speichert nicht nach", JS, "frontend/js/denktiefe_chat.js",
     "                else if (sdata) _speichern(sid);\n",
     ""),
    ("Fehlschlag ohne Meldung an die Oberflaeche", JS, "frontend/js/denktiefe_chat.js",
     "                    if (_umg && typeof _umg.hinweis === 'function') {\n",
     "                    if (false) {\n"),
    ("Zeile zeigt 'nicht gespeichert' nie", JS, "frontend/js/denktiefe_chat.js",
     "        if (hw) hw.hidden = !offen;\n",
     ""),
    ("PUTs eines Chats laufen gleichzeitig", JS, "frontend/js/denktiefe_chat.js",
     "        var vorher = _kette.get(sid) || Promise.resolve();\n",
     "        var vorher = Promise.resolve();\n"),
    ("alte Antwort hakt eine neuere Wahl ab", JS, "frontend/js/denktiefe_chat.js",
     "                if (_offen.get(sid) === w) _offen.delete(sid);\n",
     "                _offen.delete(sid);\n"),
    ("chat.js: kein Meldeweg an das Modul", JS, "frontend/js/chat.js",
     "hinweis: (text) => showToast(text) });",
     "melden: (text) => showToast(text) });"),
    ("chat.html: Hinweis-Element fehlt", JS, "frontend/chat.html",
     '                <span class="dt-wahl-hinweis" id="dt-wahl-hinweis" data-i18n="dt.ungespeichert_kurz" hidden>nicht gespeichert</span>\n',
     ""),
    ("i18n: EN-Text fehlt", JS, "frontend/js/i18n.js",
     "        'dt.high': 'High',\n",
     ""),
]


def bilanz(text: str):
    m = re.search(r"Ergebnis: (\d+) OK, (\d+) FAIL", text)
    return (int(m.group(1)), int(m.group(2))) if m else None


def lauf(kopie: Path, waechter: str) -> tuple[int, str]:
    if waechter.endswith(".py"):
        befehl = [sys.executable, str(kopie / waechter)]
    else:
        befehl = ["node", str(kopie / waechter)]
    umg = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run(befehl, capture_output=True, text=True, cwd=str(kopie), timeout=300, env=umg)
    return r.returncode, r.stdout + r.stderr


def kopie_anlegen(ziel: Path) -> None:
    ign = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(ROOT / "backend", ziel / "backend", ignore=ign)
    (ziel / "frontend").mkdir()
    shutil.copytree(ROOT / "frontend" / "js", ziel / "frontend" / "js", ignore=ign)
    shutil.copyfile(ROOT / "frontend" / "chat.html", ziel / "frontend" / "chat.html")
    (ziel / "tests").mkdir()
    shutil.copytree(ROOT / "tests" / "lib", ziel / "tests" / "lib", ignore=ign)
    for w in (PY, JS):
        shutil.copyfile(ROOT / w, ziel / w)
    (ziel / "node_modules").symlink_to(ROOT / "node_modules")


def main() -> int:
    if not (ROOT / "node_modules" / "jsdom").is_dir():
        print("ABBRUCH: node_modules/jsdom fehlt im Repo – die Kopie haette kein jsdom")
        return 2
    fehlend = {p[2] for p in PROBEN} - {"backend/chat_sessions.py", "backend/main.py", "frontend/js/denktiefe_chat.js",
                                        "frontend/js/chat.js", "frontend/chat.html", "frontend/js/i18n.js"}
    if fehlend:
        print(f"ABBRUCH: Proben zielen auf nicht kopierte Dateien: {sorted(fehlend)}")
        return 2
    kopie = Path(tempfile.mkdtemp(prefix="gegen_denktiefe_"))
    try:
        kopie_anlegen(kopie)
        for w in (PY, JS):
            rc, aus = lauf(kopie, w)
            b = bilanz(aus)
            if rc != 0 or not b or b[1] != 0:
                print(f"ABBRUCH: Basislauf {w} auf der Kopie nicht gruen (rc={rc}, {b})\n{aus[-800:]}")
                return 2
            print(f"Basislauf {w}: gruen ({b[0]} OK)")
        print()
        beissen = 0
        for name, waechter, datei, alt, neu in PROBEN:
            ziel = kopie / datei
            original = ziel.read_text(encoding="utf-8")
            paare = list(zip(alt, neu)) if isinstance(alt, tuple) else [(alt, neu)]
            falsch = [a for a, _ in paare if original.count(a) != 1]
            if falsch:
                print("  ???  %-58s Anker %dx gefunden" % (name, original.count(falsch[0])))
                continue
            sabotiert = original
            for a, n in paare:
                sabotiert = sabotiert.replace(a, n)
            ziel.write_text(sabotiert, encoding="utf-8")
            try:
                rc, aus = lauf(kopie, waechter)
            finally:
                ziel.write_text(original, encoding="utf-8")
            b = bilanz(aus)
            if rc == 1 and b and b[1] > 0:
                beissen += 1
                faelle = [z.strip()[5:70] for z in aus.splitlines() if z.strip().startswith("FAIL")]
                print("  BISS %-58s %d FAIL  %s" % (name, b[1], faelle[:2]))
            elif rc == 0:
                print("  ZAHN %-58s 0 FAIL – beisst NICHT" % name)
            else:
                print("  ABBR %-58s rc=%s ohne gueltige Bilanz – kein Biss\n%s" % (name, rc, aus[-400:]))
        print("\n%d/%d Proben beissen (sabotiert wurde nur die Kopie in %s)" % (beissen, len(PROBEN), kopie))
        return 0 if beissen == len(PROBEN) else 1
    finally:
        shutil.rmtree(kopie, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
