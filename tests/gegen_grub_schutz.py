#!/usr/bin/env python3
"""Gegenprobe zu test_grub_broker.py und test_grub_schutz_ui.js: beissen sie?

Verfaelscht werden KOPIEN (JARVIS_GRUBPY_/META_/MAIN_/GRUBUI_PRUEFLING), nie Repo-Dateien.
Exit 0 = jede Verfaelschung erkannt, 1 = mindestens eine nicht, 2 = konnte nicht laufen.
"""
# Schreibschutz: kein Zurueckschreiben ueber fremde Aenderungen (Pflicht fuer
# jeden Harness). Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PY, UI = [sys.executable, str(REPO / "tests/test_grub_broker.py")], ["node", str(REPO / "tests/test_grub_schutz_ui.js")]
D = {"grub": (REPO / "backend/broker/grub.py", "JARVIS_GRUBPY_PRUEFLING", PY), "meta": (REPO / "backend/broker/meta.py", "JARVIS_META_PRUEFLING", PY),
     "main": (REPO / "backend/main.py", "JARVIS_MAIN_PRUEFLING", PY), "ui": (REPO / "frontend/js/grub_schutz.js", "JARVIS_GRUBUI_PRUEFLING", UI)}
CODE = '''        fehler = _nachweis(args, by, op, audit_key, peer)
        if fehler:
            return fehler
        erg = grub.setzen()'''
PROBEN = [
    ("grub", "festes Kennwort", '"".join(secrets.choice(ZEICHEN) for _ in range(LAENGE))', '"a" * LAENGE'),
    ("grub", "Tastatur-Zeichen y/z erlaubt", 'ZEICHEN = "abcdefghijkmnpqrstuvwx', 'ZEICHEN = "abcdefghijkmnpqrstuvwxyz'),
    ("grub", "Kennwort als Argument", '["bash", str(SKRIPT), aktion], input=eingabe', '["bash", "-c", "echo \\"$2\\" >> \\"$JARVIS_GRUB_D/../aufrufe.log\\"; exec bash \\"$0\\" \\"$1\\"", str(SKRIPT), aktion, eingabe], input=eingabe'),
    ("grub", "Kennwort auch bei Fehlschlag", '"rc": r.returncode, "meldung": _fehlertext(r)}\n    return {"ok": True, "rc": 0, "meldung": "GRUB-Kennwort gesetzt"',
     '"rc": r.returncode, "meldung": _fehlertext(r), "kennwort": kennwort}\n    return {"ok": True, "rc": 0, "meldung": "GRUB-Kennwort gesetzt"'),
    ("grub", "unwirksam gilt als geschuetzt", 'erg["geschuetzt"] = r.returncode == 0', 'erg["geschuetzt"] = erg["eingerichtet"]'),
    ("meta", "ohne Freigabe-Code", CODE, "        erg = grub.setzen()"),
    ("meta", "Entfernen ohne Code", CODE, CODE.replace("_nachweis(args, by, op, audit_key, peer)", '_nachweis(args, by, op, audit_key, peer) if aktion == "setzen" else None')),
    ("meta", "Kennwort im Audit", "        erg = grub.setzen() if aktion == \"setzen\" else grub.entfernen()\n        policy.audit(by, op, audit_key, \"executed\" if erg.get(\"ok\") else \"fehler\",\n                     rc=erg.get(\"rc\"), detail=str(erg.get(\"meldung\", \"\"))",
     "        erg = grub.setzen() if aktion == \"setzen\" else grub.entfernen()\n        policy.audit(by, op, audit_key, \"executed\" if erg.get(\"ok\") else \"fehler\",\n                     rc=erg.get(\"rc\"), detail=str(erg)"),
    ("main", "Antwort darf zwischengespeichert werden", 'status_code=200 if antwort["ok"] else 409,\n                        headers={"Cache-Control": "no-store"})', 'status_code=200 if antwort["ok"] else 409)'),
    ("main", "Kennwort auch beim Entfernen", 'if antwort["ok"] and aktion == "setzen":', 'if antwort["ok"]:'),
    ("main", "nicht nur fuer Admins", "async def broker_grub(request: Request, user: str = Depends(require_local_auth)):", "async def broker_grub(request: Request, user: str = Depends(require_auth)):"),
    ("ui", "keine Rueckfrage", "if (!window.confirm(frage)) { zurueck(); return Promise.resolve(); }", ""),
    ("ui", "Schalter bleibt nach Abbruch stehen", "function zurueck() { self.zeigen(self._stand); }", "function zurueck() { }"),
    ("ui", "Kennwort bleibt nach Ausblenden im Dokument", "            if (w) w.textContent = '';\n", ""),
    ("ui", "Kennwort bleibt beim Ausschalten stehen", "            self._kennwortWeg();\n            self._ergebnis('laeuft'", "            self._ergebnis('laeuft'"),
    ("ui", "Kennwort im Browserspeicher", "            $('gs-kw-wert').textContent = d.kennwort || '';\n", "            $('gs-kw-wert').textContent = d.kennwort || ''; localStorage.setItem('gs', d.kennwort);\n"),
    ("ui", "Statusabruf verwirft das Kennwort", "            this._stand = d;\n            var cb = $('gs-an');", "            this._stand = d; this._kennwortWeg();\n            var cb = $('gs-an');"),
    ("ui", "nicht abfragbar gilt als ungeschuetzt", "            if (!d) return T('gs.st_fehler', 'Der Zustand ließ sich nicht abfragen.');", "            if (!d) d = { verfuegbar: true };"),
    ("ui", "Code fehlt im Aufruf", "nachweis: code })", "nachweis: '' })"),
    ("ui", "kein drehender Kreis", "k.className = 'jv-pkg-spin';", "k.className = '';"),
    ("ui", "Markieren ohne Zwischenablage fehlt", ".then(fertig, markieren)", ".then(fertig, fertig)"),
]


def lauf(befehl, **extra):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **extra)
    p = subprocess.run(befehl, capture_output=True, text=True, timeout=200, env=env)
    return p.returncode, p.stdout


def main():
    for b in (PY, UI):
        rc, aus = lauf(b)
        if rc != 0:
            print(f"ABBRUCH: Basislauf nicht gruen: {b[-1]} (rc={rc})\n{aus[-600:]}")
            return 2
    print("Beide Basislaeufe gruen.")
    nicht = 0
    with tempfile.TemporaryDirectory() as d:
        for art, name, alt, neu in PROBEN:
            datei, var, befehl = D[art]
            text = datei.read_text()
            if text.count(alt) != 1:
                print(f"  ABBRUCH: Stelle fuer '{name}' nicht eindeutig ({text.count(alt)}x)")
                return 2
            kopie = Path(d) / datei.name
            kopie.write_text(text.replace(alt, neu))
            rc, aus = lauf(befehl, **{var: str(kopie)})
            gut = rc == 1 and "rgebnis" in aus.lower()
            nicht += not gut
            print(f"  {'✓' if gut else '✗'} {name}: {'erkannt' if gut else 'NICHT erkannt'} (rc={rc}, {aus.count('  FAIL ')} FAIL)")
    print(f"\n{len(PROBEN) - nicht}/{len(PROBEN)} erkannt")
    return 1 if nicht else 0


if __name__ == "__main__":
    sys.exit(main())
