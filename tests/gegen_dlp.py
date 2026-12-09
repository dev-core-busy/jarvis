#!/usr/bin/env python3
"""Gegenprobe: beisst tests/test_dlp.py (Data Loss Protection)?

DER ARBEITSBAUM WIRD NIE ANGEFASST. Jede Probe laeuft in einer frischen KOPIE
(backend/, skills/telegram/, tests/test_dlp.py) in einem Wegwerf-Verzeichnis;
der Waechter leitet seine Wurzel aus dem eigenen Pfad ab und prueft die Kopie.

Je Probe GENAU EINE Ersetzung (Anker genau einmal, sonst "???"). Erwartet wird
Exit 1 mit Bilanzzeile – ein Absturz zaehlt nicht als Biss.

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
from pathlib import Path  # noqa: E402

HIER = Path(__file__).resolve().parent
ROOT = HIER.parent
PY = str(ROOT / "venv" / "bin" / "python") if (ROOT / "venv" / "bin" / "python").exists() else sys.executable

# (Name, Datei, alt, neu)
PROBEN = [
    ("Muster werden nicht ausgewertet", "backend/dlp.py",
     '    for t in _regeln.finden(text, ("geheimnis",)):\n', '    for t in []:\n'),
    ("hinterlegte Werte werden nicht gesucht", "backend/dlp.py",
     "    for w in _alle_bekannten():\n", "    for w in []:\n"),
    ("Platzhalter gelten als Kennwort", "backend/dlp.py",
     "        if _PLATZHALTER.match(wert.strip()):\n            continue\n", ""),
    ("settings.json wird nicht gelesen", "backend/dlp.py",
     "    werte |= _settings_werte()\n", ""),
    ("config-Aufruf, den es nicht gibt (load_settings)", "backend/dlp.py",
     "        daten = _cfg._lies_settings_datei(_cfg.config.SETTINGS_FILE)\n",
     "        daten = _cfg.load_settings()\n"),
    ("Baum laesst Listen aus", "backend/dlp.py",
     "    elif isinstance(obj, (list, tuple)):\n", "    elif False:\n"),
    ("Protokoll traegt den Wert", "backend/dlp.py",
     "        melden(kanal, len(bereiche), sorted({b[2] for b in bereiche}))\n",
     "        melden(kanal, len(bereiche), [text[a:e] for a, e, _ in bereiche])\n"),
    ("HTTP-Ausnahmen zu weit (alles frei)", "backend/dlp.py",
     '    return pfad.startswith("/api/") and not AUSNAHMEN_HTTP.match(pfad)\n', "    return False\n"),
    ("HTTP-Ausnahmen fehlen (Anmeldung kaputt)", "backend/dlp.py",
     '    return pfad.startswith("/api/") and not AUSNAHMEN_HTTP.match(pfad)\n',
     '    return pfad.startswith("/api/")\n'),
    ("Abruf-Token in Adressen geschwaerzt", "backend/dlp.py",
     "        if _URL_TOKEN.search(text[max(0, t.start - 12):t.start]):\n            continue\n", ""),
    ("Mailkonto meldet Kennwort nicht an", "backend/mail_accounts.py",
     "        _dlp_bekannt(klar)  # DLP", "        pass  # DLP"),
    ("WebSocket: auch Browser ausgenommen", "backend/main.py",
     '        return _ws_client_types.get(id(ws), "browser") not in ("windows_desktop", "android")\n',
     "        return False\n"),
    ("WebSocket: Desktop-Client nicht ausgenommen", "backend/main.py",
     '        return _ws_client_types.get(id(ws), "browser") not in ("windows_desktop", "android")\n',
     "        return True\n"),
    ("Chat-WebSocket haengt nichts ein", "backend/main.py",
     "    await ws.accept()\n    _dlp_ws_einhaengen(ws)\n    session_id = str(id(ws))\n",
     "    await ws.accept()\n    session_id = str(id(ws))\n"),
    ("Benutzer-Chat haengt nichts ein", "backend/main.py",
     '    """WebSocket-Endpoint für den User-zu-User-Chat."""\n    await ws.accept()\n    _dlp_ws_einhaengen(ws)\n',
     '    """WebSocket-Endpoint für den User-zu-User-Chat."""\n    await ws.accept()\n'),
    ("HTTP-Schwaerzung nicht registriert", "backend/main.py",
     '@app.middleware("http")\nasync def _dlp_antworten(', "async def _dlp_antworten("),
    ("Karte zeigt Klartext (nur exec_args)", "backend/agent.py",
     "    for satz in (exec_args, args):\n", "    for satz in (exec_args,):\n"),
    ("Werkzeugergebnis ungeschwaerzt", "backend/agent.py",
     '                            result = _dlp_e.text(result, "werkzeugergebnis:" + str(name))\n',
     "                            pass\n"),
    ("Jira ungeschwaerzt", "backend/jira_client.py",
     '            json, _n = dlp.baum(json, "jira")\n', "            pass\n"),
    ("Confluence ungeschwaerzt", "backend/confluence_client.py",
     '            json, _n = dlp.baum(json, "confluence")\n', "            pass\n"),
    ("Mail-Anhaenge ungeschwaerzt", "backend/mail_client.py",
     "                    if m:\n                        inhalt, n = t.encode", "                    if False:\n                        inhalt, n = t.encode"),
    ("Mail antworten ungeschwaerzt", "backend/mail_client.py",
     "        text, html, _a = _dlp_mail(text, html, None)\n", ""),
    ("Weiterleiten trotz Kennwort", "backend/mail_client.py",
     "        if dlp.enthaelt(inhalt):\n", "        if False:\n"),
    ("WhatsApp-Werkzeug ungeschwaerzt", "backend/tools/whatsapp.py",
     '        message = dlp.text(message, "whatsapp")\n', ""),
    ("Telegram ungeschwaerzt", "skills/telegram/main.py",
     '        text = dlp.text(text, "telegram")\n', ""),
]

KOPIEREN = ["backend", "skills/telegram", "tests/test_dlp.py"]


def kopie_anlegen(ziel: Path) -> None:
    for rel in KOPIEREN:
        q, z = ROOT / rel, ziel / rel
        z.parent.mkdir(parents=True, exist_ok=True)
        if q.is_dir():
            shutil.copytree(q, z, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            shutil.copy2(q, z)


def lauf(wurzel: Path) -> tuple:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    env.pop("JARVIS_DLP_WURZEL", None)
    r = subprocess.run([PY, str(wurzel / "tests" / "test_dlp.py")], capture_output=True, text=True,
                       timeout=600, env=env, cwd=str(wurzel))
    return r.returncode, "ERGEBNIS:" in r.stdout, r.stdout.count("✗")


def main() -> int:
    fehlt = sorted({p[1] for p in PROBEN if not (ROOT / p[1]).is_file()})
    if fehlt:
        print("ABBRUCH: Dateien der Proben fehlen: %s" % fehlt)
        return 2
    with tempfile.TemporaryDirectory(prefix="gegen_dlp_") as tmp:
        basis = Path(tmp) / "basis"
        kopie_anlegen(basis)
        rc, bilanz, fails = lauf(basis)
        if rc != 0 or not bilanz:
            print("ABBRUCH: Basislauf nicht gruen (rc=%s, Bilanz=%s, FAIL=%d)" % (rc, bilanz, fails))
            return 2
        print("Basislauf gruen")
        gebissen = 0
        for i, (name, datei, alt, neu) in enumerate(PROBEN, 1):
            w = Path(tmp) / ("p%02d" % i)
            kopie_anlegen(w)
            ziel = w / datei
            text = ziel.read_text(encoding="utf-8")
            if text.count(alt) != 1:
                print("  ??? %-45s Anker %dx" % (name, text.count(alt)))
                continue
            ziel.write_text(text.replace(alt, neu), encoding="utf-8")
            rc, bilanz, fails = lauf(w)
            ok = rc == 1 and bilanz and fails > 0
            gebissen += ok
            print("  %s %-45s rc=%s FAIL=%d%s" % ("BISS " if ok else "ZAHN?", name, rc, fails,
                                                 "" if bilanz else " (ohne Bilanz)"))
            shutil.rmtree(w, ignore_errors=True)
        print("ERGEBNIS: %d/%d Proben beissen" % (gebissen, len(PROBEN)))
        return 0 if gebissen == len(PROBEN) else 1


if __name__ == "__main__":
    sys.exit(main())
