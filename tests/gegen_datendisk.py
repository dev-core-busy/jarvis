#!/usr/bin/env python3
"""Gegenprobe zu test_datendisk.py und test_platten_schutz_ui.js: beissen sie?

Verfaelscht werden KOPIEN (JARVIS_DD_*, JARVIS_PLV_PRUEFLING), nie Repo-Dateien.
Exit 0 = jede Verfaelschung erkannt, 1 = mindestens eine nicht, 2 = konnte nicht laufen.
"""
# Schreibschutz: kein Zurueckschreiben ueber fremde Aenderungen (Pflicht fuer
# jeden Harness). Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import concurrent.futures
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PY, UI = [sys.executable, str(REPO / "tests/test_datendisk.py")], ["node", str(REPO / "tests/test_platten_schutz_ui.js")]
D = {"modul": ("backend/broker/datendisk.py", "JARVIS_DD_MODUL", PY), "meta": ("backend/broker/meta.py", "JARVIS_DD_META", PY),
     "ueb": ("backend/ueberwachung.py", "JARVIS_DD_UEB", PY), "ui": ("frontend/js/platten_schutz.js", "JARVIS_PLV_PRUEFLING", UI)}
PROBEN = [
    ("modul", "jede Passphrase gilt", "    return bool(pp and _angebot[\"hash\"]", "    return bool(pp or _angebot[\"hash\"]"),
    ("modul", "Angebot laeuft nicht ab", 'and time.monotonic() < _angebot["bis"]\n', "\n"),
    ("modul", "Angebot gilt mehrfach", '    _angebot.update(hash="", bis=0.0)\n', ""),
    ("modul", "TPM 1.2 genuegt", '    elif "2" not in versionen or not', "    elif not"),
    ("modul", "TPM ohne Geraet genuegt", ' or not list(DEV.glob("tpmrm[0-9]*"))', ""),
    ("modul", "gescheiterte Generalprobe vergessen", "    elif TPM_AUS.exists():", "    elif False:"),
    ("modul", "Zwischenschichten unbekannt", "z[\"pfad\"].startswith(KARTE)", "z[\"pfad\"] == KARTE"),
    ("modul", "LVM als Partition genommen", 'if len(unten) == 2 and unten[0].get("typ") == "part" and unten[0].get("partuuid") and unten[1].get("typ") in ("disk", "loop"):', 'if len(unten) >= 2:'),
    ("modul", "ohne TPM von selbst oeffnen", '"luks,noauto"', '"luks,nofail"'),
    ("modul", "mit TPM Nachfrage an der Konsole", "headless=true,", ""),
    ("modul", "fremde crypttab-Zeilen weg", "neu = [z for z in alt if z != MARKE and z.split()[:1] != [NAME]]", "neu = []"),
    ("modul", "Startvorbehalt egal", '            gruende.append("startvorbehalt")\n', "            pass\n"),
    ("modul", "Geraetename in fstab erlaubt", 're.match(r"(UUID|LABEL)=", fstab[-1])', "True"),
    ("modul", "Verkleinerbarkeit ungeprueft", " or (a[\"partition\"] and not _verkleinerbar(a[\"partition\"]))", ""),
    ("modul", "Zustimmung zum Weg egal", '    if modus != v["modus"]:', "    if False:"),
    ("modul", "ohne Generalprobe", "    generalprobe(tpm)\n\n", "\n"),
    ("modul", "Platte noch belegt, trotzdem weiter", "            _ausgehaengt(part)\n            r = cs._befehl", "            r = cs._befehl"),
    ("modul", "Dateisystemfehler egal", "            if r.returncode > 1:", "            if False:"),
    ("modul", "crypttab erst nach dem Kopf", '            crypttab_setzen(a["partuuid"])\n            cs._befehl(["systemctl", "daemon-reload"])\n            kopf_schreiben(part, NAME, pp)\n',
     '            kopf_schreiben(part, NAME, pp)\n            crypttab_setzen(a["partuuid"])\n            cs._befehl(["systemctl", "daemon-reload"])\n'),
    ("modul", "keine Ruecknahme", "                _zuruecknehmen(part, dienste, e)\n", ""),
    ("modul", "Ruecknahme auch nach dem Kopf", "            if kopfdaten(part) is None:\n                lauf.zeile(\"Zur", "            if True:\n                lauf.zeile(\"Zur"),
    ("modul", "Ruecknahme ohne Vergroessern", '        if not quelle():\n            cs._befehl(["resize2fs", part], still=True, timeout=3600)\n', ""),
    ("modul", "Ruecknahme laesst crypttab stehen", '        crypttab_setzen()\n        BEFEHL.unlink(missing_ok=True)\n        cs._befehl(["systemctl", "daemon-reload"], still=True)\n', ""),
    ("modul", "TPM nie gebunden", "    if tpm:\n        try:\n            tpm_automatik(part, pp)", "    if False:\n        try:\n            tpm_automatik(part, pp)"),
    ("modul", "TPM-Fehlschlag verschwiegen", '            lauf.d["warnung"] = "tpm"\n', ""),
    ("modul", "verschwundenes TPM gilt weiter", ' and erg["tpm"]["da"] and', " and"),
    ("modul", "Quelle ungeprueft", "        if ist.split(\"[\")[0] != soll:", "        if not ist:"),
    ("modul", "offene Platte ohne Namen", 'return ["--active-name", name] if _offen(name) else []', "return []"),
    ("modul", "kein Riegel beim Entschluesseln", "            riegel_setzen(True)\n", ""),
    ("modul", "Riegel bleibt", "        riegel_setzen(False)\n", ""),
    ("modul", "TPM oeffnet mitten im Entschluesseln", "            riegel_setzen(True)\n            crypttab_setzen(str(gemerkt().get(\"partuuid\") or aufbau()[\"partuuid\"]))\n", "            riegel_setzen(True)\n"),
    ("modul", "Kopf weg ohne Dateisystem", '    if typ != "ext4":\n        raise', '    if typ != "ext4":\n        KOPF_AUS.unlink()\n        raise'),
    ("modul", "kein Hochfahren nach dem Fehlschlag", "                hochfahren(KARTE if _offen() else part, dienste)\n", ""),
    ("modul", "fertig entschluesselt verlangt Passphrase", "        if not fertig and not (pp", "        if not (pp"),
    ("modul", "nach Neustart nur Laufendes starten", "    if not quelle():\n        # Nach einem Neustart", "    if False:\n        # Nach einem Neustart"),
    ("modul", "nicht Laufendes anhalten", '["systemctl", "stop", *laufend]', '["systemctl", "stop", *dienste]'),
    ("modul", "Passphrase als Argument", '    k = ["--key-file", "-"] if pp is not None else []', '    k = ["--key-file", "-", "--x=" + str(pp)] if pp is not None else []'),
    ("modul", "Auftragsdatei bleibt liegen", "    AUFTRAG.unlink()\n", ""),
    ("modul", "Auftragsdatei fuer alle", '"wer": wer[:64], "pp": pp}), 0o600)', '"wer": wer[:64], "pp": pp}), 0o644)'),
    ("modul", "Schluesseldatei fuer das TPM bleibt", "    finally:\n        f.unlink()\n", "    finally:\n        pass\n"),
    ("modul", "falsche Passphrase entsperrt", "        if pp and passphrase_stimmt(part, pp, kopf):", "        if True:"),
    ("modul", "Eingriffe nicht vermerkt", '            ha.vermerken(vorher, ha.aufnehmen(pfade), grund, wer or "root")', "            pass"),
    ("modul", "Zwischenschichten uebersehen", '(NAME + "-hotzone", NAME + "-overlay")', '(NAME + "-hotzone",)'),
    ("modul", "erzwungener Neustart jederzeit", '    if not haengt() or (lauf_lesen() or {}).get("laeuft"):\n        raise Fehler("Nicht', '    if False:\n        raise Fehler("Nicht'),
    ("modul", "SIGTERM an alle", ', "-p", "KillMode=mixed"', ""),
    ("modul", "SIGTERM erreicht cryptsetup nicht", '        _kind["p"].terminate()', "        pass"),
    ("modul", "SIGTERM reisst die Ausgabe ab", '        z = roh.decode("utf-8", "replace").strip()\n', '        z = roh.decode("utf-8", "replace").strip()\n        if _kind["halt"]:\n            break\n'),
    ("modul", "fortsetzen trotz angehaltenem Abschnitt", '        if haengt() and not', '        if False and not'),
    ("modul", "fremde Karte zaehlt", 'z.split(":")[0].startswith((NAME + "-hotzone", NAME + "-overlay"))', '"-hotzone" in z or "-overlay" in z'),
    ("modul", "Speichernot darf ihn treffen", ', "-p", "OOMScoreAdjust=-900"', ""),
    ("ui", "Fortsetzen trotz noetigem Neustart", "offen && !d.neustart && !this._zweck", "offen && !this._zweck"),
    ("meta", "an ohne Code", '            if aktion != "fortsetzen":\n                fehler = _nachweis', '            if aktion == "aus":\n                fehler = _nachweis'),
    ("meta", "aus ohne Code", '            if aktion != "fortsetzen":\n                fehler = _nachweis', '            if aktion == "an":\n                fehler = _nachweis'),
    ("meta", "Passphrase im Audit", 'info=f"modus={str(args.get(\'modus\', \'\'))[:16]}" if aktion == "an" else ""', 'info=str(args.get("passphrase"))'),
    ("ueb", "gesperrte Platte nicht gemeldet", "    return eingerichtet and not (karten / PLATTE_NAME).exists()", "    return False"),
    ("ueb", "entsperrte Platte gemeldet", "    return eingerichtet and not (karten / PLATTE_NAME).exists()", "    return eingerichtet"),
    ("ueb", "anderer Name", 'PLATTE_NAME = "jarvis-datendisk"', 'PLATTE_NAME = "jarvis-daten"'),
    ("ui", "Warnung ohne TPM fehlt", "zeige('plv-warnung', !!warnung)", "zeige('plv-warnung', false)"),
    ("ui", "Warnung nur im eingeschalteten Zustand", "d && d.platte && !(d.an && d.modus === 'tpm')", "d && d.an && d.modus !== 'tpm'"),
    ("ui", "weiter ohne Haekchen", "this._pruefung.modus !== 'tpm' && !$('plv-verstanden').checked", "false"),
    ("ui", "Haekchen auch mit TPM", "zeige('plv-verstanden-zeile', ohne)", "zeige('plv-verstanden-zeile', true)"),
    ("ui", "Passphrase bleibt sichtbar", "            setze('plv-wert', '');      // ab hier kennt nur noch der Tresor sie\n", ""),
    ("ui", "ohne Vorpruefung", "if (!p || !p.ok || !p.moeglich) {", "if (!p || !p.ok) {"),
    ("ui", "Weg zum Entsperren nicht genannt", "modus: self._pruefung ? self._pruefung.modus : ''", "modus: ''"),
    ("ui", "Ausschalten ohne Code", "if (zweck !== 'fortsetzen') {", "if (zweck === 'an') {"),
    ("ui", "Vertipper schliesst den Dialog", "if (!d || !d.ok) return self._abgelehnt(d);\n                self._beobachtet", "if (!d || !d.ok) { self._dialogZu(); return self._abgelehnt(d); }\n                self._beobachtet"),
    ("ui", "nicht abfragbar = aus", "if (!d) return T('plv.st_fehler'", "if (!d) return T('plv.st_aus'"),
    ("ui", "Stillstand beendet die Beobachtung", "if (!d && this._beobachtet) return this._wieder();", ""),
    ("ui", "Fortsetzen fehlt", "zeige('plv-fortsetzen', offen && !d.neustart && !this._zweck)", "zeige('plv-fortsetzen', false)"),
    ("ui", "Schalter frei bei angefangener Umstellung", "cb.disabled = !d || !d.platte || unterwegs || offen;", "cb.disabled = !d || !d.platte || unterwegs;"),
    ("ui", "TPM-Fehlschlag als Erfolg", "if (lauf.warnung === 'tpm') {", "if (false) {"),
]


def lauf(befehl, umg):
    return subprocess.run(befehl, capture_output=True, text=True, timeout=300, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **umg))


def bilanz(r):
    m = re.search(r"Ergebnis: (\d+) OK, (\d+) FAIL", r.stdout)
    return (int(m[1]), int(m[2])) if m else None


def probe(p, ablage):
    datei, name, alt, neu = p
    rel, var, befehl = D[datei]
    text = (REPO / rel).read_text(encoding="utf-8")
    if text.count(alt) != 1:
        return f"ANKER {text.count(alt)}x: {datei}: {name}"
    ziel = Path(tempfile.mkdtemp(dir=ablage)) / Path(rel).name
    ziel.write_text(text.replace(alt, neu), encoding="utf-8")
    r = lauf(befehl, {var: str(ziel)})
    b = bilanz(r)
    if b is None:
        return f"OHNE BILANZ (Exit {r.returncode}): {datei}: {name}: {(r.stdout + r.stderr).strip()[-200:]}"
    return "" if b[1] else f"BEISST NICHT: {datei}: {name}"


with tempfile.TemporaryDirectory(prefix="gegen-dd-") as ablage:
    for befehl in (PY, UI):
        r = lauf(befehl, {})
        if r.returncode or not bilanz(r):
            print("ABBRUCH: kein gruener Basislauf:", befehl[-1], (r.stdout + r.stderr)[-600:])
            sys.exit(2)
    with concurrent.futures.ThreadPoolExecutor(max(2, (os.cpu_count() or 2) // 2)) as pool:
        ergebnisse = list(pool.map(lambda p: probe(p, ablage), PROBEN))
stumm = [e for e in ergebnisse if e]
for e in stumm:
    print("  " + e)
print(f"\n{len(PROBEN) - len(stumm)} von {len(PROBEN)} Verfaelschungen erkannt")
sys.exit(1 if stumm else 0)
