#!/usr/bin/env python3
"""Gegenprobe zu tests/test_zugang_rumpf_vorab.py: beisst der Waechter?

Jede Probe dreht EINEN Teil der Vorabpruefung (Befund N3) zurueck (Python-Ersetzung ganzer Zeilen),
laesst den Waechter laufen und erwartet mindestens einen FAIL. Vorher gruener
Basislauf, danach Byte-Gleichheit aller Dateien per md5, ohne Bytecode, mit
Laufmarke (abgeschossener Lauf wird beim naechsten Start zurueckgenommen).

Exit 0 = alle Proben beissen, 1 = mindestens eine nicht, 2 = konnte nicht laufen.
"""
from __future__ import annotations

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)


import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MARKE = ROOT / "tests" / ".gegen_zugang_rumpf_vorab.laufmarke"

ZR = "backend/zugang_regel.py"
MA = "backend/main.py"
T = "tests/test_zugang_rumpf_vorab.py"
RG = "backend/rumpf_grenze.py"

PROBEN = [
    ("Vorabpruefung wird nie aufgerufen", ZR,
     '                if wurzeln:\n', '                if False:\n'),
    ("Fehler der Vorabpruefung wird uebergangen", ZR,
     '                        await _abweisen(send, e, schliessen=True)\n                        return\n',
     '                        pass\n'),
    ("alle require_* statt nur der Wurzeln", ZR,
     '        if not any(u in anmelde_funktionen for u in unter):\n            out.append(c)\n',
     '        out.append(c)\n'),
    ("Rumpf-Erkennung blind", ZR,
     '    return getattr(route, "body_field", None) is not None\n', '    return False\n'),
    ("Vorabpruefung auch ohne Rumpf-Parameter", ZR,
     '    return getattr(route, "body_field", None) is not None\n', '    return True\n'),
    ("Abweisung ohne connection: close", ZR,
     '        kopf.append((b"connection", b"close"))\n', '        pass\n'),
    ("vorab in main.py nicht verdrahtet", MA,
     'vorab=_zugang_vorab, rumpf_grenze=_rumpf_grenze)\n', 'rumpf_grenze=_rumpf_grenze)\n'),
    ("Wurzel laeuft ohne Kontextkopie", MA,
     '        await asyncio.create_task(w(request), context=ctx)\n',
     '        _vorab_lauf.set(True)\n        await w(request)\n'),
    ("_vorab_lauf wird nicht gesetzt", MA,
     '        ctx.run(_vorab_lauf.set, True)\n', ''),
    ("nur die erste Wurzel wird geprueft", MA,
     '    for w in wurzeln:\n        ctx = _contextvars.copy_context()\n',
     '    for w in wurzeln[:1]:\n        ctx = _contextvars.copy_context()\n'),
    ("Anwesenheit zaehlt in der Vorabpruefung doppelt", MA,
     '    if _vorab_lauf.get():\n        return      # Vorabpruefung der ZugangsMiddleware (N3) – die Route zaehlt selbst\n', ''),
    ("Wurzel mit zusaetzlichem Parameter", MA,
     'async def require_auth_or_agent(request: Request) -> str:\n',
     'async def require_auth_or_agent(request: Request, extra: str = "") -> str:\n'),
    # ── Teil 2: Rumpf-Grenzen ──
    ("angekuendigte Laenge ueber der Grenze nicht abgewiesen", RG,
     '    if grenze is not None and laenge is not None and laenge > grenze:\n'
     '        await _antwort(send, 413, _text_zu_gross(grenze))\n        return\n', ''),
    ("Zaehlung ohne Ankuendigung greift nicht", RG,
     '                if grenze is not None and z["n"] > grenze:\n',
     '                if False:\n'),
    ("Antwort der Anwendung wird nicht verworfen", RG,
     '            if z["verstoss"]:\n                return                  # Antwort',
     '            if False:\n                return                  # Antwort'),
    ("Platz fuer die Ankuendigung nicht geprueft", RG,
     '        if laenge is not None and not buch.reicht(schluessel, laenge):\n',
     '        if False:\n'),
    ("fremde laufende Uploads nicht mitgerechnet", RG,
     '        return frei - self.reserve - self._fremd_offen(schluessel) >= max(0, noch)\n',
     '        return frei - self.reserve >= max(0, noch)\n'),
    ("Platz waehrend des Empfangs nie nachgesehen", RG,
     '                    if not buch.reicht(schluessel, rest):\n',
     '                    if False:\n'),
    ("Ankuendigung bleibt nach dem Upload im Buch", RG,
     '        buch.abmelden(schluessel)\n', '        pass\n'),
    ("Middleware ruft deckeln nicht", ZR,
     '                    if self._rumpf_grenze is not None:\n',
     '                    if False:\n'),
    ("rumpf_grenze in main.py nicht verdrahtet", MA,
     'vorab=_zugang_vorab, rumpf_grenze=_rumpf_grenze)\n', 'vorab=_zugang_vorab)\n'),
    ("Upload-Route fehlt in der Tabelle", MA,
     '    "wissen_upload": None,\n', ''),
    ("Tabelle nimmt die falsche Konstante", MA,
     '_konst("issues", "MAX_ATTACHMENT_SIZE")', '_konst("issues", "MAX_BODY_LEN")'),
    ("Extraktions-Grenze und Tabelle laufen auseinander", MA,
     '_EXTRAKT_MAX_BYTES = 50 * 1024 * 1024\n', '_EXTRAKT_MAX_BYTES = 5 * 1024 * 1024\n'),
    # P19 (Befund Mythos 5.2, 2026-12-07): angekuendigt ist nicht gesendet
    ("P19: Ankuendigung belegt voll", RG,
     'max(0, min(a - e, e + VORSCHUSS))', 'max(0, a - e)'),
    ("P19: Gesendetes zaehlt nicht zur Belegung", RG,
     'max(0, min(a - e, e + VORSCHUSS))', 'max(0, min(a - e, VORSCHUSS))'),
    ("P19: mit Ankuendigung nie nachgeprueft", RG,
     '                if z["seit"] >= PLATZ_PRUEF_ABSTAND:\n',
     '                if (laenge is None or z["n"] > laenge) and z["seit"] >= PLATZ_PRUEF_ABSTAND:\n'),
    ("P19: Rest der Ankuendigung nicht geprueft", RG,
     '                    rest = 0 if laenge is None or z["n"] > laenge else laenge - z["n"]\n',
     '                    rest = 0\n'),
    ("Fehler beim Ausrechnen der Grenze nicht abgefangen", MA,
     '    try:\n        return int(f())\n    except Exception as e:  # noqa: BLE001\n',
     '    return int(f())\n    try:\n        pass\n    except Exception as e:  # noqa: BLE001\n'),
]

DATEIEN = [ZR, MA, T, RG]

WAECHTER = [
    (["python3", T], r"Bilanz: (\d+) OK, (\d+) FAIL"),
]


def md5(pfad: str) -> str:
    return hashlib.md5((ROOT / pfad).read_bytes()).hexdigest()


def lauf():
    """Alle Waechter; Summe der FAILs. -1 = einer konnte nicht laufen."""
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    summe = 0
    for cmd, muster in WAECHTER:
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=600,
                               cwd=str(ROOT), env=env)
        except subprocess.TimeoutExpired:
            return -1, "timeout " + cmd[-1]
        m = re.search(muster, r.stdout)
        if r.returncode == 2 or not m:
            return -1, f"{cmd[-1]} rc={r.returncode} {r.stdout.strip()[-160:]}"
        summe += int(m.group(2))
    return summe, 0


def zuruecknehmen():
    """Rueckstand eines abgeschossenen Laufs zuruecknehmen (Laufmarke)."""
    if not MARKE.exists():
        return
    try:
        alt = json.loads(MARKE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        print("ABBRUCH: Laufmarke unlesbar – Arbeitsbaum von Hand pruefen")
        sys.exit(2)
    for d, hexinhalt in alt.items():
        (ROOT / d).write_bytes(bytes.fromhex(hexinhalt))
    MARKE.unlink()
    print("Rueckstand eines abgebrochenen Laufs zurueckgenommen.")


def main() -> int:
    zuruecknehmen()
    if {p[1] for p in PROBEN} - set(DATEIEN):
        print("ABBRUCH: Probe fasst eine nicht gesicherte Datei an")
        return 2
    sicherung = {d: (ROOT / d).read_bytes() for d in DATEIEN}
    vorher = {d: md5(d) for d in DATEIEN}

    fails, rc = lauf()
    if fails != 0:
        print("ABBRUCH: Basislauf nicht gruen (FAIL=%s, %s)" % (fails, rc))
        return 2
    print("Basislauf gruen.\n")

    MARKE.write_text(json.dumps({d: b.hex() for d, b in sicherung.items()}), encoding="utf-8")
    beissen = 0
    try:
        for name, datei, alt, neu in PROBEN:
            pfad = ROOT / datei
            text = pfad.read_text(encoding="utf-8")
            if text.count(alt) != 1:
                print("  ???  %s – Anker %dx gefunden" % (name, text.count(alt)))
                continue
            pfad.write_text(text.replace(alt, neu, 1), encoding="utf-8")
            try:
                fails, rc = lauf()
            finally:
                pfad.write_bytes(sicherung[datei])
            if fails > 0:
                beissen += 1
                print("  BISS %-62s %d FAIL" % (name, fails))
            elif fails < 0:
                print("  ABBR %-62s Waechter konnte nicht laufen (%s)" % (name, rc))
            else:
                print("  ZAHN %-62s 0 FAIL – beisst NICHT" % name)
    finally:
        for d, inhalt in sicherung.items():
            (ROOT / d).write_bytes(inhalt)
        if MARKE.exists():
            MARKE.unlink()

    nachher = {d: md5(d) for d in DATEIEN}
    if nachher != vorher:
        print("\nABBRUCH: Dateien nach der Probe nicht byte-gleich: %s"
              % [d for d in DATEIEN if nachher[d] != vorher[d]])
        return 2
    print("\n%d/%d Proben beissen (Dateien byte-gleich wiederhergestellt)"
          % (beissen, len(PROBEN)))
    return 0 if beissen == len(PROBEN) else 1


if __name__ == "__main__":
    sys.exit(main())
