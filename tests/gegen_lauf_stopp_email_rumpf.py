#!/usr/bin/env python3
"""Gegenprobe: beisst tests/test_lauf_stopp_email_rumpf.py?

Sabotierte KOPIEN von main.py, lauf_sperre.py und mail_runner.py (``VSER_*``),
nie der Arbeitsbaum.
Gruener Basislauf zuerst; eine Probe beisst nur mit Exit 1 UND einem FAIL
(Exit 2 und Abstuerze zaehlen nicht). Laeuft mit vier Proben gleichzeitig.

Exit 0 = alle beissen, 1 = mindestens eine nicht, 2 = konnte nicht laufen
"""
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HIER = Path(__file__).resolve().parent
DATEIEN = {"MAIN": "main.py", "SPERRE": "lauf_sperre.py", "MAIL": "mail_runner.py"}
QUELLEN = {k: (HIER.parent / "backend" / v).read_text(encoding="utf-8") for k, v in DATEIEN.items()}

# (Name, alt, neu[, Datei]) – ersetzt wird das ERSTE Vorkommen, Vorgabe MAIN
PROBEN = [
    ("Stopp wieder fuer alle", "any(x.aktiv for x in eigene)", "True", "SPERRE"),
    ("Stopp nach Benutzername (trifft headless nie)", "            agent.stop()\n",
     "            agent.stop(user)\n", "SPERRE"),
    ("Stopp ohne Blick auf den Benutzer", "if wer and x.wer == wer", "", "SPERRE"),
    ("leerer Name gilt als Benutzer", "if wer and x.wer == wer", "if x.wer == wer", "SPERRE"),
    ("wartender Lauf wird nicht vorgemerkt", "            x.stopp = True\n", "            pass\n", "SPERRE"),
    ("wartender Lauf gilt als laufend", "wer, False, False", "wer, False, True", "SPERRE"),
    ("Konto nicht normiert", "Lauf(norm_login(user))", 'Lauf(user + "@x")', "SPERRE"),
    ("Lauf wird nie abgemeldet", "            self.laeufe.remove(lauf)\n", "            pass\n", "SPERRE"),
    ("SAP-Endpunkt stoppt direkt", "_sap_laeufe.stoppen(user, _sap_agent)", "_sap_agent.stop()"),
    ("VEMAS-Endpunkt stoppt direkt", "_vemas_laeufe.stoppen(user, _vemas_agent)", "_vemas_agent.stop()"),
    ("E-Mail stoppt direkt", "_laeufe.stoppen(user, _agent)", "_agent.stop()", "MAIL"),
    ("SAP-Lauf nicht angemeldet", "async with _sap_laeufe.lauf(user) as _lauf:", "async with _sap_agent_lock:"),
    ("VEMAS-Lauf nicht angemeldet", "async with _vemas_laeufe.lauf(user) as _lauf:",
     "async with _vemas_agent_lock:"),
    ("Mail-Lauf nicht angemeldet", 'async with _laeufe.lauf(actor["user"]) as lauf:',
     "async with _agent_lock:", "MAIL"),
    ("Endpunkt prueft den Stopp nicht", "        if _lauf.stopp:", "        if False:"),
    ("Mail prueft den Stopp nicht vor dem Start", "        _abgebrochen(lauf)\n        if _agent is None",
     "        if _agent is None", "MAIL"),
    ("Neuversuch trotz Stopp", "                _abgebrochen(lauf)\n", "", "MAIL"),
    ("_abgebrochen ohne Wirkung", "    if lauf.stopp:\n", "    if False:\n", "MAIL"),
    ("Durchgang laeuft nach dem Stopp weiter", "            if durchgang.stopp:\n", "            if False:\n", "MAIL"),
    ("naechste Regel beginnt trotz Stopp", '        if regel.get("owner") in gestoppt:\n', "        if False:\n", "MAIL"),
    ("Stopp sperrt auch fremde Regeln", '        if regel.get("owner") in gestoppt:\n', "        if gestoppt:\n", "MAIL"),
    ("Durchgang ohne Besitzer angemeldet", "_laeufe.durchgang(owner)", '_laeufe.durchgang("")', "MAIL"),
    ("Durchgang wird nie abgemeldet", "            self.laeufe.remove(klammer)\n", "            pass\n", "SPERRE"),
    ("eigene Sperre statt der des Agenten", "_LaufSperre(_sap_agent_lock)", "_LaufSperre(asyncio.Lock())"),
    ("Mail-Rumpf ohne Grenze", "_json_objekt(request, EMAIL_INHALT_RUMPF_MAX)", "_json_objekt(request)"),
    ("Zertifikat-Rumpf ohne Grenze", "_json_rumpf(request, EMAIL_FORM_RUMPF_MAX)", "_json_rumpf(request)"),
    ("Mail-Rumpf roh gelesen", "await _json_objekt(request, EMAIL_FORM_RUMPF_MAX)", "await request.json()"),
    ("413 wird verschluckt",
     "_json_objekt(request, EMAIL_FORM_RUMPF_MAX)\n    except _RumpfZuGross:\n        raise\n",
     "_json_objekt(request, EMAIL_FORM_RUMPF_MAX)\n"),
    ("413 im Helfer _json_rumpf verschluckt",
     "            body = await request.json()\n    except _RumpfZuGross:\n        raise\n", "            body = await request.json()\n"),
    ("nur die Ankuendigung zaehlt", "        if n > grenze:\n", "        if False:\n"),
    ("Ankuendigung wird nicht geprueft", "    if angekuendigt > grenze:\n", "    if False:\n"),
    ("Grenze zu klein fuer das Add-in",
     "EMAIL_INHALT_RUMPF_MAX = 16 * 1024 * 1024", "EMAIL_INHALT_RUMPF_MAX = 1024 * 1024"),
]


def laufen(text, datei="MAIN"):
    with tempfile.TemporaryDirectory() as d:
        umg = dict(os.environ)
        for k, q in QUELLEN.items():
            p = Path(d) / DATEIEN[k]
            p.write_text(text if k == datei else q, encoding="utf-8")
            umg["VSER_" + k] = str(p)
        r = subprocess.run([sys.executable, str(HIER / "test_lauf_stopp_email_rumpf.py")],
                           env=umg, capture_output=True, text=True, timeout=120)
    return r.returncode, [z.strip() for z in r.stdout.splitlines() if z.strip().startswith("FAIL")], r.stdout + r.stderr


def probe(p):
    name, alt, neu, datei = (*p, "MAIN")[:4]
    if alt not in QUELLEN[datei]:
        return name, None, "Textstelle nicht gefunden"
    rc, fails, aus = laufen(QUELLEN[datei].replace(alt, neu, 1), datei)
    return name, rc == 1 and bool(fails), fails[0][:90] if fails else f"Exit {rc}: {aus.strip()[-150:]}"


rc, _, aus = laufen(QUELLEN["MAIN"])
if rc != 0:
    print(f"ABBRUCH: Basislauf nicht gruen (Exit {rc})\n{aus[-600:]}")
    sys.exit(2)
print("Basislauf gruen")
with ThreadPoolExecutor(4) as ex:
    erg = list(ex.map(probe, PROBEN))
for name, biss, text in erg:
    print(f"  {'beisst' if biss else 'BEISST NICHT'}: {name} – {text}")
n = sum(1 for e in erg if e[1])
print(f"\n{n}/{len(erg)} Proben beissen")
sys.exit(2 if any(e[1] is None for e in erg) else 0 if n == len(erg) else 1)
