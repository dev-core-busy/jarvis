#!/usr/bin/env python3
"""Gegenproben zu test_mail_postfach.py und test_addin_postfach_ui.js (2026-12-03).

Jede Probe nimmt GENAU EINE Zusage weg und misst, ob der Waechter mit Exit 1 UND
mindestens einer FAIL-Zeile antwortet. Exit 2 oder ein Absturz zaehlen NICHT als
Biss.

Sabotiert werden KOPIEN in einem Wegwerf-Verzeichnis; die Waechter lesen sie ueber
Umgebungsvariablen (MP_MODUL/MP_MAIN/MP_CLIENT bzw. EWS_JS/POSTFACH_JS/VERFASSEN_JS/
ADDIN_JS/MIKRO_JS). Der Arbeitsbaum wird nie beschrieben. Ohne gruenen Basislauf ist keine
Probe deutbar (Exit 2).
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
PY = ["python3", str(ROOT / "tests/test_mail_postfach.py")]
JS = ["node", str(ROOT / "tests/test_addin_postfach_ui.js")]

DATEIEN = {   # Umgebungsvariable -> Repo-Pfad
    "MP_MODUL": "backend/mail_postfach.py", "MP_MAIN": "backend/main.py",
    "MP_CLIENT": "backend/mail_client.py",
    "EWS_JS": "frontend/addin/ews.js", "POSTFACH_JS": "frontend/addin/postfach.js",
    "VERFASSEN_JS": "frontend/addin/verfassen.js", "ADDIN_JS": "frontend/addin/addin.js",
    "MIKRO_JS": "frontend/addin/mikro.js",
}

# (Name, Waechter, Umgebungsvariable der Datei, alt, neu)
PROBEN = [
    ("filter_norm: Text \"true\" gilt als bool", PY, "MP_MODUL",
     "        if roh.get(feld) is True:\n", "        if roh.get(feld):\n"),
    ("filter_norm: fremde Ordnerart erlaubt", PY, "MP_MODUL",
     "    if ordner not in ORDNER_ARTEN:\n        raise", "    if False:\n        raise"),
    ("filter_norm: Zeitbereich ungeprueft", PY, "MP_MODUL",
     "    if not (631152000 <= z <= time.time() + 366 * 86400):", "    if False:"),
    ("Nachverfolgung: erste statt letzte Nachricht", PY, "MP_MODUL",
     "        letzte = liste[-1]\n", "        letzte = liste[0]\n"),
    ("Nachverfolgung: eigene Adresse mit Gross/Klein", PY, "MP_MODUL",
     "    ich_set = {str(a).strip().lower() for a", "    ich_set = {str(a).strip() for a"),
    ("Nachverfolgung: kein Betreff-Rueckfall", PY, "MP_MODUL",
     '    return kopf.get("gespraech") or ("betreff:"', '    return kopf.get("gespraech") or kopf.get("id") or ("betreff:"'),
    ("Modellaufruf mit Werkzeugen", PY, "MP_MODUL",
     '            tools=[], reasoning_effort="low"), FRIST_S)', '            tools=None, reasoning_effort="low"), FRIST_S)'),
    ("Fremdtext nicht entschaerft", PY, "MP_MODUL",
     '            _fremdtext_entschaerfen(text) or "(kein Textinhalt)",', '            text or "(kein Textinhalt)",'),
    ("keine zweite Stufe bei vielen Nachrichten", PY, "MP_MODUL",
     "    if len(nachrichten) > JE_AUFRUF:\n", "    if False:\n"),
    ("Deckel schneidet still", PY, "MP_MODUL",
     "    weggelassen = max(0, len(nachrichten) - AUSWAHL_MAX)\n", "    weggelassen = 0\n"),
    ("Zitat nicht entschaerft", PY, "MP_MODUL",
     '% (nonce, _fremdtext_entschaerfen(e["zitat"]),', '% (nonce, e["zitat"],'),
    ("Auto-Stil: Kopfzeile bleibt stehen", PY, "MP_MODUL",
     "        if gefunden:\n            text = rest\n", "        if False:\n            text = rest\n"),
    ("Betreff: „Betreff:“ bleibt stehen", PY, "MP_MODUL",
     "        zeile = re.sub(", "        zeile = zeile or re.sub("),
    ("Endpunkt Verlauf: Inhalte ohne Schalter", PY, "MP_MAIN",
     '            if not _postfach_client_erlaubt():\n                return JSONResponse({"ok": False, "error": _POSTFACH_B_AUS}, status_code=403)\n            liste = await mail_postfach.client_nachrichten(user, b.get("nachrichten"))\n            liste.sort',
     '            liste = await mail_postfach.client_nachrichten(user, b.get("nachrichten"))\n            liste.sort'),
    ("Endpunkt Entwurf ohne E-Mail-Freigabe", PY, "MP_MAIN",
     "async def email_entwurf(request: Request, user: str = Depends(require_email_access)):",
     "async def email_entwurf(request: Request, user: str = Depends(get_current_user)):"),
    ("Verlauf liest ohne Sichtbarkeitspruefung", PY, "MP_CLIENT",
     '                n = self._voll(m, "")\n                n.gespraech = str(gespraech)',
     '                n = self._kopf(m, "")\n                n.gespraech = str(gespraech)'),
    # ── Oberflaeche
    ("EWS: schreibender Vorgang in der Liste", JS, "EWS_JS",
     "var VORGAENGE = ['FindFolder', 'GetFolder', 'FindItem', 'GetItem'];",
     "var VORGAENGE = ['FindFolder', 'GetFolder', 'FindItem', 'GetItem', 'SendItem'];"),
    ("EWS: Schranke laesst jeden Vorgang durch", JS, "EWS_JS",
     "            if (VORGAENGE.indexOf(vorgang) < 0) {", "            if (false) {"),
    ("EWS: Rumpf passt nicht zum Vorgang – egal", JS, "EWS_JS",
     "            if (rumpf.indexOf('<m:' + vorgang + ' ') !== 0 && rumpf.indexOf('<m:' + vorgang + '>') !== 0) {",
     "            if (false) {"),
    ("EWS: Anfuehrungszeichen nicht maskiert", JS, "EWS_JS",
     "        return String(s == null ? '' : s).replace(/[&<>\"']/g,",
     "        return String(s == null ? '' : s).replace(/[&<>]/g,"),
    ("EWS: Papierkorb bleibt in der Suche", JS, "EWS_JS",
     "                    if (kopf.eltern && o.aus.indexOf(kopf.eltern) >= 0) continue;\n", ""),
    ("postfach.js ruft EWS selbst", JS, "POSTFACH_JS",
     "    function oeffnen(id) {",
     "    function _x() { try { Office.context.mailbox.makeEwsRequestAsync('', function () {}); } catch (e) { } }\n    function oeffnen(id) {"),
    ("zurueckgehaltene Nachrichten werden nicht genannt", JS, "POSTFACH_JS",
     "        if (e.zurueckgehalten) {", "        if (false) {"),
    ("Hinweis nennt die Zahl nicht", JS, "POSTFACH_JS",
     "                .replace('{n}', String(e.zurueckgehalten))) + '</p>');",
     "                .replace('{n}', '')) + '</p>');"),
    ("Weg B schickt Kennungen statt Inhalt", JS, "POSTFACH_JS",
     "                    Object.assign({ nachrichten: n }, rumpf));",
     "                    Object.assign({ ids: ids }, rumpf));"),
    ("kein Rueckfall auf den Server", JS, "POSTFACH_JS",
     "                if (wege().server) return server();\n", ""),
    ("Weg B wird nie gewaehlt", JS, "POSTFACH_JS",
     "        if (w.client && window.JarvisEws && window.JarvisEws.verfuegbar()) return 'client';",
     "        if (false) return 'client';"),
    ("Verfassen: Text unmaskiert als HTML", JS, "VERFASSEN_JS",
     "            return '<p>' + esc(abs).replace(/\\n/g, '<br>') + '</p>';",
     "            return '<p>' + abs.replace(/\\n/g, '<br>') + '</p>';"),
    ("Verfassen-Modus nicht erkannt", JS, "VERFASSEN_JS",
     "        return !!(item && item.subject && typeof item.subject === 'object' &&",
     "        return !!(false && item.subject && typeof item.subject === 'object' &&"),
    ("Nur-Text-Mail bekommt HTML", JS, "VERFASSEN_JS",
     "            var istHtml = String(art || '').toLowerCase() === 'html';", "            var istHtml = true;"),
    ("Markierung nicht verlangt", JS, "VERFASSEN_JS",
     "            if (mitAuswahl && !r[3]) {", "            if (false) {"),
    ("Verlauf-Block nicht im Nachrichten-Reiter", JS, "ADDIN_JS",
     "            if (vl) teile.push(klappBlock('verlauf', T('addin.vl_head', 'Gesprächsverlauf'), vl));\n", ""),
    # Befund 11 (2026-12-20): Hinweis zu "Antwort vorschlagen" ueberlebt das Neuzeichnen
    ("Hinweis: Spiegel wird nicht ins Feld gesetzt", JS, "ADDIN_JS",
     "id=\"ad-reply-hint\" data-tabfill value=\"' + esc(_replyHinweis) +\n                '\" placeholder",
     "id=\"ad-reply-hint\" data-tabfill value=\"' +\n                '\" placeholder"),
    ("Hinweis: Eingabe wird nicht gespiegelt", JS, "ADDIN_JS",
     "                _replyHinweis = this.value;\n", ""),
    ("Hinweis: Spiegel unmaskiert ins Feld", JS, "ADDIN_JS",
     "value=\"' + esc(_replyHinweis) +", "value=\"' + _replyHinweis +"),
    ("Hinweis: nach dem Vorschlag nicht geleert", JS, "ADDIN_JS",
     "                _replyHinweis = '';\n                zeichneNachricht();\n", "                zeichneNachricht();\n"),
    # 2026-12-20: Diktat ohne Feld geht nicht verloren, Reiterwechsel bricht ab
    ("Mikro: Feld weg → Text wortlos verworfen (alter Stand)", JS, "MIKRO_JS",
     "        var sp = _spiegel[feldId];\n        if (sp) {", "        var sp = null;\n        if (sp) {"),
    ("Mikro: ohne Spiegel kein Kasten", JS, "MIKRO_JS",
     "        restZeigen(text);\n    }", "    }"),
    ("Mikro: Kasten verschwindet nach 3 s", JS, "MIKRO_JS",
     "        try { window.scrollTo(0, 0); }",
     "        setTimeout(function () { if (box.parentNode) box.parentNode.removeChild(box); }, 3000);\n        try { window.scrollTo(0, 0); }"),
    ("Mikro: Kasten-Text als Markup", JS, "MIKRO_JS",
     "        wert.value = wert.value ? wert.value + '\\n' + text : text;",
     "        wert.value = wert.value ? wert.value + '\\n' + text : text; box.querySelector('p').innerHTML += text;"),
    ("Mikro: Spiegel ohne Hinweis in der Statuszeile", JS, "MIKRO_JS",
     "        if (wo === 'spiegel' && st) {\n            A.melde(", "        if (wo === 'spiegel' && st) {\n            if (0) A.melde("),
    ("Mikro: abbrechenAlle ruft abbrechen nicht", JS, "MIKRO_JS",
     "                try { if (l && typeof l.abbrechen === 'function') l.abbrechen(); }",
     "                try { if (false) l.abbrechen(); }"),
    ("Mikro: Abbruch auch beim Erkennen", JS, "MIKRO_JS",
     "                if (_zustand[id] !== 'aufnahme') return;\n", ""),
    ("Mikro: Abbruch laesst „Ich höre zu“ stehen", JS, "MIKRO_JS",
     "                if (A && sid && $(sid)) A.melde(sid, '', '');\n", ""),
    ("Reiterwechsel bricht Aufnahme nicht ab", JS, "ADDIN_JS",
     "        if (window.JarvisAddinMikro && window.JarvisAddinMikro.abbrechenAlle) window.JarvisAddinMikro.abbrechenAlle();\n", ""),
    ("Hinweis: kein Spiegel an mikro.js", JS, "ADDIN_JS",
     "'Hinweis sprechen',\n            { lesen: function () { return _replyHinweis; }, schreiben: function (v) { _replyHinweis = v; } });",
     "'Hinweis sprechen');"),
    ("Frage: kein Spiegel an mikro.js", JS, "POSTFACH_JS",
     "'Frage sprechen',\n            { lesen: function () { return _form.frage; }, schreiben: function (v) { _form.frage = v; } });",
     "'Frage sprechen');"),
    ("Stichworte: kein Spiegel an mikro.js", JS, "VERFASSEN_JS",
     "'Stichworte sprechen',\n            { lesen: function () { return _f.stichworte; }, schreiben: function (v) { _f.stichworte = v; } });",
     "'Stichworte sprechen');"),
]


def bilanz(text: str):
    m = re.search(r"ERGEBNIS: (\d+) OK, (\d+) FAIL", text) or \
        re.search(r"[✓✗] (\d+) bestanden, (\d+) fehlgeschlagen", text)
    return (int(m.group(1)), int(m.group(2))) if m else None


def lauf(waechter, env) -> tuple[int, str]:
    r = subprocess.run(waechter, capture_output=True, text=True, cwd=str(ROOT), timeout=300,
                       env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **env))
    return r.returncode, r.stdout + r.stderr


def main() -> int:
    ablage = Path(tempfile.mkdtemp(prefix="gegen_mail_postfach_"))
    try:
        kopien = {}
        for var, rel in DATEIEN.items():
            ziel = ablage / Path(rel).name
            shutil.copyfile(ROOT / rel, ziel)
            kopien[var] = ziel
        env = {var: str(p) for var, p in kopien.items()}
        for name, w in (("Backend", PY), ("Oberflaeche", JS)):
            rc, aus = lauf(w, env)
            b = bilanz(aus)
            if rc != 0 or not b or b[1] != 0:
                print("ABBRUCH: Basislauf %s auf den Kopien nicht gruen (rc=%s, %s)\n%s" % (name, rc, b, aus[-800:]))
                return 2
            print("Basislauf %s gruen (%d OK)." % (name, b[0]))
        print()
        beissen = 0
        for name, waechter, var, alt, neu in PROBEN:
            datei = kopien[var]
            original = datei.read_text(encoding="utf-8")
            if original.count(alt) != 1:
                print("  ???  %-50s Anker %dx gefunden" % (name, original.count(alt)))
                continue
            datei.write_text(original.replace(alt, neu), encoding="utf-8")
            try:
                rc, aus = lauf(waechter, env)
            finally:
                datei.write_text(original, encoding="utf-8")
            b = bilanz(aus)
            if rc == 1 and b and b[1] > 0:
                beissen += 1
                faelle = [z.strip()[5:70] for z in aus.splitlines() if z.strip().startswith("FAIL")]
                print("  BISS %-50s %d FAIL  %s" % (name, b[1], faelle[:2]))
            elif rc == 0:
                print("  ZAHN %-50s 0 FAIL – beisst NICHT" % name)
            else:
                print("  ABBR %-50s rc=%s ohne gueltige Bilanz – kein Biss\n%s" % (name, rc, aus[-300:]))
        print("\n%d/%d Proben beissen (sabotiert wurden nur Kopien in %s)" % (beissen, len(PROBEN), ablage))
        return 0 if beissen == len(PROBEN) else 1
    finally:
        shutil.rmtree(ablage, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
