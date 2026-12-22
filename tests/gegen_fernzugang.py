#!/usr/bin/env python3
"""Gegenprobe zu tests/test_fernzugang.py und tests/test_fernzugang_ui.js: beissen sie?
(seit 2026-12-10 auch fuer die Dienst-Netze 80/443)

Jede Probe dreht EINEN Teil zurueck (Python-Ersetzung ganzer Zeilen), laesst den
zustaendigen Waechter laufen und erwartet mindestens einen FAIL. Vorher gruener
Basislauf BEIDER Waechter, danach Byte-Gleichheit aller Dateien per md5. Ohne
Bytecode.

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
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = ["python3", "tests/test_fernzugang.py"]
JS = [shutil.which("node") or "node", "tests/test_fernzugang_ui.js"]
FZ = "backend/broker/fernzugang.py"
META = "backend/broker/meta.py"
DAEMON = "backend/broker/daemon.py"
MAIN = "backend/main.py"
FW = "deploy/security/firewall.sh"
SSH = "deploy/security/ssh_haertung.sh"
UI = "frontend/js/fernzugang.js"

PROBEN = [
    # ── Broker-Modul ──
    ("verwerfen nimmt eine bestaetigte Haertung zurueck", FZ, PY,
     '        if not laeuft or _konf().get("SSH_HAERTUNG") == "an":\n',
     '        if not laeuft:\n'),
    ("bestaetigen ohne laufenden Test", FZ, PY,
     '        if not laeuft:\n            return {"ok": False, "meldung": "Kein laufender Test – die Frist ist abgelaufen "\n'
     '                                            "oder er wurde verworfen."}\n        r = _lauf(skript + ["--anwenden"])\n',
     '        r = _lauf(skript + ["--anwenden"])\n'),
    ("Netze ohne Zeichen-Vorpruefung", FZ, PY,
     '_NETZ_ZEICHEN = re.compile(r"^[0-9A-Fa-f.:/,\\s]*$")\n', '_NETZ_ZEICHEN = re.compile(r".*")\n'),
    ("root zaehlt immer als Zugang", FZ, PY,
     '        k["zaehlt"] = k["anzahl"] > 0 and (k["art"] != "root" or root_modus == "schluessel")\n',
     '        k["zaehlt"] = k["anzahl"] > 0\n'),
    ("Fingerabdruecke werden nicht gelesen", FZ, PY,
     '            m = re.match(r"(\\d+)\\s+(\\S+)\\s+(.*?)\\s*\\((\\w+)\\)\\s*$", rest)\n',
     '            m = None\n'),
    ("Frist wird nicht gemerkt", FZ, PY,
     '        if r.returncode == 0:\n            _frist_setzen("haertung", time.time() + FRIST_S)\n', ''),
    # ── Freigabe-Code ──
    ("jede Aktion ohne Code", META, PY,
     '        if not ohne_code:\n            fehler = _nachweis(args, by, op, audit_key, peer)\n',
     '        if False:\n            fehler = _nachweis(args, by, op, audit_key, peer)\n'),
    ("kein Audit der Ausfuehrung", META, PY,
     '        policy.audit(by, op, audit_key, "executed", rc=erg.get("rc"),\n',
     '        (lambda *a, **k: None)(by, op, audit_key, "executed", rc=erg.get("rc"),\n'),
    # ── Broker-Prozess / API ──
    ("Meta-Ops im Event-Loop", DAEMON, PY,
     # seit 2026-10-18 im eigenen Pool (_KURZ) statt asyncio.to_thread
     # seit 2026-11-25 ueber den Wrapper _meta_mit_vermerk (AIDE-Register) – Anker
     # 2026-12-10 nachgezogen, bis dahin lief die Probe ins Leere ("Anker 0x")
     '        antwort = await loop.run_in_executor(_KURZ, functools.partial(_meta_mit_vermerk, op, args, peer=peer))\n',
     '        antwort = meta.behandeln(op, args, peer=peer)\n'),
    ("Status-Endpunkt ohne Admin-Pflicht", MAIN, PY,
     'async def broker_ssh_status(request: Request, user: str = Depends(require_local_auth)):\n',
     'async def broker_ssh_status(request: Request, user: str = Depends(require_auth)):\n'),
    # ── Skripte ──
    ("zweiter Netze-Test ueberschreibt den Rueckfall-Wert", FW, PY,
     '        if [ ! -f "$RUECKFALL_DATEI" ]; then\n            mkdir -p "$(dirname "$RUECKFALL_DATEI")"\n',
     '        if true; then\n            mkdir -p "$(dirname "$RUECKFALL_DATEI")"\n'),
    ("Netze-Test ohne eingerichteten Filter", FW, PY,
     # seit 2026-12-10 mit Kopfzeile: der Dienst-Netze-Zweig traegt dieselbe Pruefung
     '    --ssh-netze-test)\n        _ist_root\n        _fw_eingerichtet || { echo "ABBRUCH: Paketfilter nicht eingerichtet',
     '    --ssh-netze-test)\n        _ist_root\n        true || { echo "ABBRUCH: Paketfilter nicht eingerichtet'),
    ("Netze-Test ohne Sitzungspruefung", FW, PY,
     '        if ! bash "$SELF" --zeigen >/dev/null; then\n            bash "$SELF" --rueckfall >/dev/null 2>&1\n',
     '        if false; then\n            bash "$SELF" --rueckfall >/dev/null 2>&1\n'),
    ("Rueckfall stellt den alten Wert nicht her", FW, PY,
     '            _konf_setzen SSH_NETZE "\\"$(head -1 "$RUECKFALL_DATEI")\\""\n', ''),
    ("Netze-Test persistiert sofort", FW, PY,
     '        bash "$SELF" --setzen || { bash "$SELF" --rueckfall; exit 1; }\n',
     '        bash "$SELF" --anwenden || { bash "$SELF" --rueckfall; exit 1; }\n'),
    ("SSH-Test trotz aktiver Haertung", SSH, PY,
     '        if [ "$(_konf SSH_HAERTUNG)" = "an" ]; then\n            echo "[SSH] ABBRUCH: Haertung ist bereits aktiv',
     '        if false; then\n            echo "[SSH] ABBRUCH: Haertung ist bereits aktiv'),
    ("Konten-Ausgabe ohne Fingerabdruecke", SSH, PY,
     '            ssh-keygen -lf "$f" 2>/dev/null | sed "s/^/FP $u /"\n', '            :\n'),
    # ── Oberflaeche ──
    ("Verwerfen fragt den Code ab", UI, JS,
     "            if (aktion !== 'verwerfen') {\n                var c = this._code();\n                if (c === null) return;\n"
     "                body.nachweis = c;\n            }\n            var knopf = { test: 'sec-ssh-h-test'",
     "            {\n                var c = this._code();\n                if (c === null) return;\n"
     "                body.nachweis = c;\n            }\n            var knopf = { test: 'sec-ssh-h-test'"),
    ("Rueckfrage vor dem Test wird ignoriert", UI, JS,
     "'Die Anmeldung per Kennwort wird jetzt abgeschaltet.\\n\\nMelde dich danach in einem NEUEN Terminal per SSH mit Schlüssel an. Erst wenn das klappt, hier „Bestätigen“ klicken. Ohne Bestätigung wird die Änderung nach 5 Minuten von selbst zurückgenommen.\\n\\nFortfahren?'))) return;",
     "'Die Anmeldung per Kennwort wird jetzt abgeschaltet.\\n\\nMelde dich danach in einem NEUEN Terminal per SSH mit Schlüssel an. Erst wenn das klappt, hier „Bestätigen“ klicken. Ohne Bestätigung wird die Änderung nach 5 Minuten von selbst zurückgenommen.\\n\\nFortfahren?'))) {}"),
    ("Anleitung klappt nicht von selbst auf", UI, JS,
     "            if (anl && !zm.nein && !zm.schluessel) anl.open = true;\n", ''),
    ("Code-Fehler per alert statt am Knopf", UI, JS,
     "                  self._ergebnis(ergebnisId, !!(d && d.ok), text);\n",
     "                  window.alert(text);\n"),
    ("root-Modus fest statt aus der Auswahl", UI, JS,
     "                body.root_modus = w ? w.value : 'nein';\n", "                body.root_modus = 'nein';\n"),
    ("Paketfilter fehlt: Knopf bleibt aktiv", UI, JS,
     "            if (nTest) nTest.disabled = !!(d && !d.firewall_eingerichtet);\n", ''),
    # ── Maus-Helfer "Erlaubte Netze" ──
    ("Vorschlaege nicht zusammengefasst", UI, JS,
     # seit 2026-12-10 mit Kopfzeile: der Dienst-Helfer traegt dieselbe Zeile
     '            function dazu(netz, label, hinweis) {\n                var n = netzNormieren(netz);\n                if (!n) return;\n                if (gesehen[n.text] !== undefined) { items[gesehen[n.text]].hinweise.push(hinweis); return; }\n',
     '            function dazu(netz, label, hinweis) {\n                var n = netzNormieren(netz);\n                if (!n) return;\n'),
    ("Abdeckung nur bei exakt gleichem Eintrag", UI, JS,
     "                var xn = netzNormieren(x);\n                return n && xn && n.praefix >= xn.praefix && enthaelt(x, ip);\n            });\n        },\n\n        _netzeZeigen: function",
     "                var xn = netzNormieren(x);\n                return false;\n            });\n        },\n\n        _netzeZeigen: function"),
    ("keine Warnung fuer ausgesperrte SSH-Herkunft", UI, JS,
     "                if (fehlen.length) {\n", "                if (false) {\n"),
    ("Aktualisieren verwirft die angefangene Liste", UI, JS,
     "            if (!this._netzeGeaendert) {\n", "            if (true) {\n"),
    ("Umfang-Auswahl wirkungslos", UI, JS,
     "            var fehler = $('sec-ssh-netz-fehler');\n            var roh = (feld && feld.value || '').trim();\n            var n = netzNormieren(roh, umfang);\n",
     "            var fehler = $('sec-ssh-netz-fehler');\n            var roh = (feld && feld.value || '').trim();\n            var n = netzNormieren(roh);\n"),
    ("Host-Bits nicht genullt", UI, JS,
     "        var netz = ip.n & maske;\n", "        var netz = ip.n;\n"),
    ("nach Erfolg bleibt die Liste 'geaendert'", UI, JS,
     "                                function () { self._netzeGeaendert = false; });\n",
     "                                function () {});\n"),
    ("Fehlversuche zaehlen als Anmeldung", FZ, PY,
     '_ANMELDUNG = re.compile(r"^(\\S+)\\s.*Accepted (\\S+) for (\\S+) from (\\S+) port \\d+")\n',
     '_ANMELDUNG = re.compile(r"^(\\S+)\\s.*(?:Accepted|Failed) (\\S+) for (\\S+) from (\\S+) port \\d+")\n'),
    ("Einzeladressen (/32) als lokales Netz", FZ, PY,
     "            if netz.is_loopback or netz.is_link_local or netz.prefixlen == netz.max_prefixlen:\n",
     "            if netz.is_loopback or netz.is_link_local:\n"),
    ("keine Obergrenze fuer Anmelde-Adressen", FZ, PY,
     '    anmeldungen = sorted(je_ip.values(), key=lambda e: e["zuletzt"], reverse=True)[:15]\n',
     '    anmeldungen = sorted(je_ip.values(), key=lambda e: e["zuletzt"], reverse=True)\n'),
    ("Status ohne Adresse der Web-Sitzung", MAIN, PY,
     '    res["deine_adresse"] = request.client.host if request.client else ""\n', ''),
    ("Restfrist wird nicht angezeigt", UI, JS,
     "            this._fristBis.haertung = th.laeuft && th.rest_s != null ? jetzt + th.rest_s * 1000 : 0;\n",
     "            this._fristBis.haertung = 0;\n"),
    # ── Schluessel hinterlegen/entfernen (2026-10-20) ──
    ("Schluessel: jeder Typ zulaessig", FZ, PY,
     '    if not m or m.group(1) not in _TYPEN:\n', '    if not m:\n'),
    ("Schluessel: RSA ohne Mindestlaenge", FZ, PY,
     '    if typ == "ssh-rsa" and bits < RSA_MIN_BITS:\n', '    if False:\n'),
    ("Schluessel: Steuerzeichen im Kommentar bleiben", FZ, PY,
     '    kommentar = "".join(c for c in kommentar if c.isprintable())[:200].strip()\n',
     '    kommentar = kommentar[:200].strip()\n'),
    ("Schluessel: beliebiges Konto", FZ, PY,
     '    ziel = next((k for k in konten if k["name"] == konto), None)\n',
     '    ziel = next((k for k in konten if k["name"] == konto),\n'
     '                {"name": konto, "art": "sudo", "anzahl": 0, "schluessel": []})\n'),
    ("Schluessel: authorized_keys folgt Symlinks", FZ, PY,
     '        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=sfd)\n',
     '        fd = os.open(name, os.O_RDONLY, dir_fd=sfd)\n'),
    ("Schluessel: .ssh folgt Symlinks", FZ, PY,
     '            return os.open(".ssh", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=hfd)\n',
     '            return os.open(".ssh", os.O_RDONLY | os.O_DIRECTORY, dir_fd=hfd)\n'),
    ("Schluessel: Datei mit 0644", FZ, PY,
     '    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=sfd)\n',
     '    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=sfd)\n'),
    ("Schluessel: .ssh mit 0755", FZ, PY,
     '        os.mkdir(".ssh", 0o700, dir_fd=hfd)\n', '        os.mkdir(".ssh", 0o755, dir_fd=hfd)\n'),
    ("Schluessel: Aussperr-Schutz aus", FZ, PY,
     '                    if not zugang:\n', '                    if False:\n'),
    ("Schluessel: Eingabezeile wird roh geschrieben", FZ, PY,
     "        zeile = f\"{k['typ']} {k['daten']}\" + (f\" {k['kommentar']}\" if k[\"kommentar\"] else \"\")\n",
     '        zeile = str(text).strip() + " x"\n'),
    ("Schluessel: ohne Freigabe-Code", META, PY,
     '        fehler = _nachweis(args, by, op, audit_key, peer)\n        if fehler:\n            return fehler\n'
     '        erg = fernzugang.schluessel(',
     '        erg = fernzugang.schluessel('),
    ("Schluessel: Endpunkt ohne Admin-Pflicht", MAIN, PY,
     'async def broker_ssh_schluessel(request: Request, user: str = Depends(require_local_auth)):\n',
     'async def broker_ssh_schluessel(request: Request, user: str = "admin"):\n'),
    ("Schluessel-UI: keine Rueckfrage vor dem Hinterlegen", UI, JS,
     "                if (!window.confirm(T('security.ssh_schl_confirm',\n",
     "                if (false && !window.confirm(T('security.ssh_schl_confirm',\n"),
    ("Schluessel-UI: privater Schluessel nicht erkannt", UI, JS,
     "        if (roh.indexOf('PRIVATE KEY') >= 0) return { fehler: 'privat' };\n", ""),
    ("Schluessel-UI: Fingerabdruck mit Fuellzeichen", UI, JS,
     "            return 'SHA256:' + btoa(s).replace(/=+$/, '');\n",
     "            return 'SHA256:' + btoa(s);\n"),
    ("Schluessel-UI: Entfernen ohne Code", UI, JS,
     "            var c = this._code();\n            if (c === null) return;\n            return this._senden('/api/broker/ssh/schluessel',\n",
     "            var c = '';\n            return this._senden('/api/broker/ssh/schluessel',\n"),
    # ── RDP erlauben (2026-11-17) ──
    ("RDP: laufendes xrdp oeffnet 3389 ohne Erlaubnis (Altverhalten)", FW, PY,
     "if _rdp_erlaubt && _xrdp_laeuft; then\n", "if _xrdp_laeuft; then\n"),
    ("RDP: Erlaubnis allein oeffnet 3389 (ohne laufenden Dienst)", FW, PY,
     "if _rdp_erlaubt && _xrdp_laeuft; then\n", "if _rdp_erlaubt; then\n"),
    ("RDP: Einschalten ohne Freigabe-Code", META, PY,
     '        if aktion == "an":\n            fehler = _nachweis(args, by, op, audit_key, peer)\n',
     '        if False:\n            fehler = _nachweis(args, by, op, audit_key, peer)\n'),
    ("RDP: Startfehler laesst RDP_ERLAUBT=ja stehen", FW, PY,
     "                    _konf_setzen RDP_ERLAUBT nein\n                    echo \"ABBRUCH: xrdp liess",
     "                    echo \"ABBRUCH: xrdp liess"),
    ("RDP: aus haelt den Dienst nicht an", FW, PY,
     "                    systemctl disable --now xrdp.service xrdp-sesman.service >/dev/null 2>&1 \\\n",
     "                    true \\\n"),
    ("RDP: Filter wird nach dem Schalten nicht neu gesetzt", FW, PY,
     "            bash \"$SELF\" --anwenden >/dev/null \\\n",
     "            true \\\n"),
    ("RDP: Erst-Einrichtung des Filters aus der Oberflaeche", FW, PY,
     "        if _fw_eingerichtet; then\n            bash \"$SELF\" --anwenden >/dev/null \\\n",
     "        if true; then\n            bash \"$SELF\" --anwenden >/dev/null \\\n"),
    ("RDP: ohne installiertes xrdp trotzdem erlaubt", FW, PY,
     "                    || { echo \"ABBRUCH: xrdp ist auf diesem Server nicht installiert.\" >&2; exit 9; }\n",
     "                    || true\n"),
    ("RDP: Regel-Erkennung ohne Wortgrenze (33890 = 3389)", FZ, PY,
     '_RDP_REGEL = re.compile(r"dport\\s+(?:\\{[^}]*\\b%d\\b[^}]*\\}|%d\\b)[^\\n]*accept" % (RDP_PORT, RDP_PORT))\n',
     '_RDP_REGEL = re.compile(r"dport\\s+(?:\\{[^}]*%d[^}]*\\}|%d)[^\\n]*accept" % (RDP_PORT, RDP_PORT))\n'),
    ("RDP: Filter nicht lesbar gilt als geschlossen", FZ, PY,
     '            "freigegeben": _rdp_freigegeben() if fw_ok else None,\n',
     '            "freigegeben": _rdp_freigegeben() if fw_ok else False,\n'),
    ("RDP-UI: Einschalten ohne Code-Abfrage", UI, JS,
     "            if (aktion === 'an') {\n                var c = Fz._code();\n",
     "            if (false) {\n                var c = Fz._code();\n"),
    ("RDP-UI: abgebrochene Rueckfrage laesst den Schalter stehen", UI, JS,
     "            if (!window.confirm(frage)) { self.zeigen(self._stand); return; }\n",
     "            if (!window.confirm(frage)) { return; }\n"),
    ("RDP-UI: Altstand (aus, aber erreichbar) wird als 'geschlossen' gemeldet", UI, JS,
     "            if (d.aktiv || d.freigegeben === true) {\n",
     "            if (false) {\n"),
    # Gemeint ist der Fall "Filter eingerichtet, Regelsatz unlesbar" (freigegeben
    # null). Die erste Fassung dieser Probe zielte auf den Fall OHNE Filter – der
    # endet einen Zweig frueher, die Probe blieb stumm (2026-11-17).
    ("RDP-UI: unlesbarer Regelsatz gilt als 'erreichbar'", UI, JS,
     "                if (d.freigegeben == null) return",
     "                if (false) return"),
    ("RDP: Status-Route ohne Admin-Pflicht", MAIN, PY,
     "async def broker_rdp_status(request: Request, user: str = Depends(require_local_auth)):\n",
     "async def broker_rdp_status(request: Request, user: str = Depends(require_auth)):\n"),
    # ── SSH-Fehlanmeldungen zuruecksetzen (2026-11-29) ──
    ("Zuruecksetzen: ohne Freigabe-Code", META, PY,
     "    if op == \"broker.ssh_fehl_zuruecksetzen\":\n        from backend import ueberwachung\n        audit_key = op\n"
     "        fehler = _nachweis(args, by, op, audit_key, peer)\n",
     "    if op == \"broker.ssh_fehl_zuruecksetzen\":\n        from backend import ueberwachung\n        audit_key = op\n"
     "        fehler = None\n"),
    ("Zuruecksetzen: kein Audit", META, PY,
     "        erg = ueberwachung.quittieren(\"ssh\", by)\n        policy.audit(",
     "        erg = ueberwachung.quittieren(\"ssh\", by)\n        (lambda *a, **k: None)("),
    ("Zuruecksetzen: Endpunkt ohne Admin-Pflicht", MAIN, PY,
     "async def broker_ssh_fehlversuche_zuruecksetzen(request: Request, user: str = Depends(require_local_auth)):\n",
     "async def broker_ssh_fehlversuche_zuruecksetzen(request: Request, user: str = Depends(require_auth)):\n"),
    ("Zuruecksetzen: Endpunkt reicht den Code nicht durch", MAIN, PY,
     "    args = {\"by\": user, \"nachweis\": str(body.get(\"nachweis\") or \"\").strip()[:12]}\n"
     "    from backend import broker_client\n    res = await broker_client.call(\"broker.ssh_fehl_zuruecksetzen\"",
     "    args = {\"by\": user}\n"
     "    from backend import broker_client\n    res = await broker_client.call(\"broker.ssh_fehl_zuruecksetzen\""),
    ("Zuruecksetzen-UI: ohne Rueckfrage", UI, JS,
     "                .replace('{n}', String(n)))) return;\n            var c = this._code();",
     "                .replace('{n}', String(n))) && false) return;\n            var c = this._code();"),
    ("Zuruecksetzen-UI: ohne Code", UI, JS,
     "            return this._senden('/api/broker/ssh/fehlversuche-zuruecksetzen', { nachweis: c },",
     "            return this._senden('/api/broker/ssh/fehlversuche-zuruecksetzen', {},"),
    ("Zuruecksetzen-UI: Knopf auch ohne Befund", UI, JS,
     "            if (knopf) knopf.style.display = befund ? '' : 'none';",
     "            if (knopf) knopf.style.display = '';"),
    ("Zuruecksetzen-UI: Benutzer unmaskiert", UI, JS,
     "                + esc(txt) + '</span></div>';", "                + txt + '</span></div>';"),
    ("Zuruecksetzen-UI: Fehler gilt als 'keine Fehlanmeldungen'", UI, JS,
     "            if (!d || !d.ok) {\n                txt = T('security.ssh_fehl_unbekannt'",
     "            if (false) {\n                txt = T('security.ssh_fehl_unbekannt'"),
    ("Zuruecksetzen-UI: Badge nicht nachgezogen", UI, JS,
     "bis zum naechsten Takt\n                    try { if (window.JarvisSettingsBtn && window.JarvisSettingsBtn.aktualisiere) window.JarvisSettingsBtn.aktualisiere();",
     "bis zum naechsten Takt\n                    try { void 0;"),
    ("Dienst-Warnung-UI: Badge nicht nachgezogen", UI, JS,
     "'sec-dienst-warn-weg', function () {\n                    try { if (window.JarvisSettingsBtn && window.JarvisSettingsBtn.aktualisiere) window.JarvisSettingsBtn.aktualisiere();",
     "'sec-dienst-warn-weg', function () {\n                    try { void 0;"),
    ("Zuruecksetzen-UI: Brokertext statt Uebersetzung", UI, JS,
     "text = (erfolgText && erfolgText(d)) || d.meldung", "text = d.meldung"),
    # ── Dienstports 80/443 (seit 2026-12-10) ──
    ('Dienst: 80/443 bleiben allgemein offen', FW, PY,
     '        [[ " ${DIENST_PORTE[*]} " == *" $_p "* ]] || _rest+=("$_p")\n',
     '        _rest+=("$_p")\n'),
    ('Dienst: SSH-Netze nicht freigegeben', FW, PY,
     '    for _n in "${DIENST_NETZE_V4[@]}" "${SSH_NETZE_V4[@]}"; do\n',
     '    for _n in "${DIENST_NETZE_V4[@]}"; do\n'),
    ('Dienst: mitschreiben ohne Protokollzeile', FW, PY,
     '            dienst_regeln+="${nl}        tcp dport { $dp } ct state new limit rate $FW_DIENST_RATE log prefix \\"$FW_LOG_PREFIX_DIENST\\""\n',
     ''),
    ('Dienst: sperren nimmt trotzdem alle an', FW, PY,
     '        if [ "$DIENST_MODUS" = "mitschreiben" ]; then\n            dienst_regeln+=',
     '        if true; then\n            dienst_regeln+='),
    ('Dienst: keine Pruefung der Web-Sitzung', FW, PY,
     '    local client="${JARVIS_EIGENE_ADRESSE:-}"\n    [ -n "$client" ] || return 0\n',
     '    local client="${JARVIS_EIGENE_ADRESSE:-}"\n    return 0\n'),
    ('Dienst: Loopback nicht ausgenommen', FW, PY,
     '    sys.exit(0)\nip = getattr(ip, "ipv4_mapped", None) or ip\n',
     '    pass\nip = getattr(ip, "ipv4_mapped", None) or ip\n'),
    ('Dienst: IPv4-gemappte Sitzung nicht erkannt', FW, PY,
     'ip = getattr(ip, "ipv4_mapped", None) or ip\nsys.exit(0 if any(',
     'sys.exit(0 if any('),
    ('Dienst-Sperre: IPv4-gemappte Sitzung nicht erkannt', FW, PY,
     'ip = getattr(ip, "ipv4_mapped", None) or ip\nsys.exit(0 if not ip.is_loopback',
     'sys.exit(0 if not ip.is_loopback'),
    ('Dienst: zweiter Test ueberschreibt den Rueckfall', FW, PY,
     '        if [ ! -f "$DIENST_RUECKFALL" ]; then\n',
     '        if true; then\n'),
    ('Dienst: Rueckfall ohne alte Wirkung', FW, PY,
     '            _konf_setzen DIENST_NETZE_MODUS "${ALT_MODUS:-mitschreiben}"\n',
     ''),
    ('Dienst: Test persistiert sofort', FW, PY,
     '        bash "$SELF" --setzen || { bash "$SELF" --dienst-rueckfall; exit 1; }\n',
     '        bash "$SELF" --anwenden || { bash "$SELF" --dienst-rueckfall; exit 1; }\n'),
    ('Dienst: Test teilt den SSH-Timer', FW, PY,
     '--unit=fw-dienst-rueckfall \\\n',
     '--unit=fw-ssh-rueckfall \\\n'),
    ('Dienst: eigene Adresse nicht ans Skript', FZ, PY,
     '    umg = {"JARVIS_EIGENE_ADRESSE": _eigene_adresse(eigene)}\n',
     '    umg = {}\n'),
    ('Dienst: Wirkung nicht geprueft', FZ, PY,
     '        if modus not in DIENST_MODI:\n',
     '        if False:\n'),
    ('Dienst: eigene Adresse ungeprueft durchgereicht', FZ, PY,
     '        return str(ipaddress.ip_address(str(text or "").strip()))\n',
     '        return str(text or "")\n'),
    ('Auswertung: Loopback zaehlt mit', FZ, PY,
     '    if a.is_loopback:\n        return None\n    return str(',
     '    return str('),
    ('Auswertung: nicht je Netz zusammengefasst', FZ, PY,
     '/{24 if a.version == 4 else 64}',
     '/{32 if a.version == 4 else 128}'),
    ('Auswertung: andere Praefixe zaehlen mit', FZ, PY,
     '        if DIENST_PRAEFIX not in zeile and not (IN_PRAEFIX in zeile and _DPT_DIENST.search(zeile)):\n            continue\n',
     ''),
    # Modus "sperren" (11.12.2026): abgewiesene 80/443 stehen ebenfalls in der Liste
    ('Auswertung: abgewiesene 443 fehlen (sperren)', FZ, PY,
     'if DIENST_PRAEFIX not in zeile and not (IN_PRAEFIX in zeile and _DPT_DIENST.search(zeile)):',
     'if DIENST_PRAEFIX not in zeile:'),
    ('Auswertung: jeder Verwurf zaehlt, nicht nur 80/443', FZ, PY,
     'if DIENST_PRAEFIX not in zeile and not (IN_PRAEFIX in zeile and _DPT_DIENST.search(zeile)):',
     'if DIENST_PRAEFIX not in zeile and IN_PRAEFIX not in zeile:'),
    ('Auswertung: Port 4430 gilt als 443', FZ, PY,
     '_DPT_DIENST = re.compile(r"\\bDPT=(?:80|443)\\b")', '_DPT_DIENST = re.compile(r"\\bDPT=(?:80|443)")'),
    ('Auswertung: Journal nur auf ein Praefix gefiltert', FZ, PY,
     '"--grep", "nft-(dienst-fremd|in-drop): "', '"--grep", DIENST_PRAEFIX.strip()'),
    ('meta: eigene Adresse nicht durchgereicht', META, PY,
     '                                          str(args.get("eigene", "")),\n',
     '                                          "",\n'),
    ('API: eigene Adresse aus dem Rumpf', MAIN, PY,
     '("netze", "modus"),\n                                    zusatz={"eigene": request.client.host if request.client else ""},\n',
     '("netze", "modus", "eigene"),\n'),
    ('UI: Seite schickt eine eigene Adresse', UI, JS,
     "                body.modus = (($('sec-dienst-modus') || {}).value) === 'sperren' ? 'sperren' : 'mitschreiben';\n",
     "                body.modus = (($('sec-dienst-modus') || {}).value) === 'sperren' ? 'sperren' : 'mitschreiben';\n                body.eigene = '192.0.2.1';\n"),
    ('UI: Zuruecknehmen fragt den Code ab', UI, JS,
     "            if (aktion !== 'verwerfen') {\n                var c = this._code();\n                if (c === null) return;\n                body.nachweis = c;\n            }\n            var knopf = { test: 'sec-dienst-test'",
     "            {\n                var c = this._code();\n                if (c === null) return;\n                body.nachweis = c;\n            }\n            var knopf = { test: 'sec-dienst-test'"),
    ('UI: SSH-Netze zaehlen nicht als freigegeben', UI, JS,
     "            var frei = this._dienstListe().concat(String((d && d.netze) || '').split(/\\s+/).filter(Boolean));\n",
     '            var frei = this._dienstListe();\n'),
    ('UI: Sperr-Warnungen auch beim Mitschreiben', UI, JS,
     "            if (modus === 'sperren' && this._dienstListe().length) {\n",
     '            if (this._dienstListe().length) {\n'),
    ('UI: Paketfilter fehlt, Dienst-Knopf aktiv', UI, JS,
     '            if (dTest) dTest.disabled = !!(d && !d.firewall_eingerichtet);\n',
     ''),
    ('UI: Rueckfrage vor dem Dienst-Test ignoriert', UI, JS,
     "replace('%s', body.sperren);\n                if (!window.confirm(frage)) return;\n",
     "replace('%s', body.sperren);\n                window.confirm(frage);\n"),
    # Pills wie bei SSH (seit 2026-12-10 nachmittags)
    ('UI: Dienst-Muelleimer entfernt nichts', UI, JS,
     '            this._dienstNetze = this._dienstNetze.filter(function (x) { return x !== text; });\n',
     '            this._dienstNetze = this._dienstNetze.filter(function (x) { return true; });\n'),
    ('UI: SSH-Netze fehlen als feste Pills', UI, JS,
     '                    }).concat(sshNetze.filter(',
     '                    }).concat([].filter('),
    ('UI: Dienst-Eingabe ignoriert den Umfang', UI, JS,
     "            var fehler = $('sec-dienst-netz-fehler');\n            var roh = (feld && feld.value || '').trim();\n            var n = netzNormieren(roh, umfang);\n",
     "            var fehler = $('sec-dienst-netz-fehler');\n            var roh = (feld && feld.value || '').trim();\n            var n = netzNormieren(roh);\n"),
    ('UI: Dienst-Eingabe ohne Doppelt-Pruefung', UI, JS,
     '            else if ((sperren ? this._dienstSperren : this._dienstNetze).indexOf(n.text) >= 0) meldung = T(',
     '            else if (false) meldung = T('),
    ('UI: fremde Zugriffe nicht anklickbar', UI, JS,
     "            ['sec-dienst-vorschlaege', 'sec-dienst-fremd'].forEach(function (id) {\n",
     "            ['sec-dienst-vorschlaege'].forEach(function (id) {\n"),
    ('UI: "noch nicht uebernommen" klebt am Flag', UI, JS,
     "            if (this._dienstNetze.join(' ') !== dGespeichert || (this._dienstNetze.length && modus !== mGespeichert)\n"
     "                || this._dienstSperren.join(' ') !== sGespeichert)\n",
     '            if (this._dienstGeaendert)\n'),
    ('UI: verstecktes Feld nicht gespiegelt', UI, JS,
     "            if (versteckt) versteckt.value = this._dienstNetze.join(' ');\n",
     "            if (versteckt) versteckt.value = '';\n"),
    # Vorschlaege anklickbar wie beim SSH-Helfer (ECHT 2026-12-10)
    ('UI: Vorschlaege gesperrt, sobald in den SSH-Netzen', UI, JS,
     '                    var drin = self._dienstAbgedeckt(it.netz, d, true);\n',
     '                    var drin = self._dienstAbgedeckt(it.netz, d);\n'),
    ('UI: fremde Zugriffe gesperrt, sobald in den SSH-Netzen', UI, JS,
     '                        var drin = !gesperrt && self._dienstAbgedeckt(f.netz, d, true);',
     '                        var drin = !gesperrt && self._dienstAbgedeckt(f.netz, d);'),
    ('UI: nurEigene wirkungslos', UI, JS,
     '            if (nurEigene) d = null;\n',
     ''),
    ('UI: Web-Anmeldungen fehlen als Vorschlag', UI, JS,
     '            webNetze.forEach(function (a) {\n',
     '            [].forEach(function (a) {\n'),
    # Netze statt Einzeladressen, SSH-Netze als Vorschlag, nur IPv4 (2026-12-10 abends)
    ('UI: SSH-Netze fehlen als Vorschlag', UI, JS,
     "            sshNetze.forEach(function (x) { dazu(x, T('security.dienst_vs_ssh', 'SSH-Netz'), true); });\n",
     ''),
    ('UI: SSH-Netz-Vorschlag traegt zusaetzlich "liegt in den SSH-Netzen"', UI, JS,
     '                    var inSsh = !drin && !it.ssh && self._dienstAbgedeckt(it.netz, d);\n',
     '                    var inSsh = !drin && self._dienstAbgedeckt(it.netz, d);\n'),
    ('UI: Konten ueber fuenf ohne "+N"', UI, JS,
     "                if (mehr > 0) konten += ' +' + mehr;\n",
     ''),
    ('UI: Warnung zu den Web-Anmeldungen fehlt', UI, JS,
     '                if (webFehlen.length) {\n',
     '                if (false) {\n'),
    ('UI: IPv6-Zugriffe unter den fremden', UI, JS,
     '            var fremd = ((d && d.dienst_fremd) || []).filter(function (f) { return netzNormieren(f.netz); });\n',
     '            var fremd = (d && d.dienst_fremd) || [];\n'),
    ('UI: IPv6-Eingabe wieder angenommen', UI, JS,
     '        if (!m) return null;\n',
     "        if (!m) return ip.indexOf(':') >= 0 ? { v: 4, n: BigInt(1) } : null;\n"),
    ('UI: Hinweis zur Lage in den SSH-Netzen fehlt', UI, JS,
     "                        + (inSsh ? ' · ' + esc(mitListe ? T('security.dienst_chip_ssh'",
     "                        + (false ? ' · ' + esc(mitListe ? T('security.dienst_chip_ssh'"),
    # Vorschlaege in den SSH-Netzen grau, solange eine eigene Liste besteht (2026-12-10 spaet)
    ('UI: Vorschlag in den SSH-Netzen trotz Liste anklickbar', UI, JS,
     '                    var grau = drin || (inSsh && mitListe);\n',
     '                    var grau = drin;\n'),
    ('UI: Vorschlag in den SSH-Netzen auch ohne Liste grau', UI, JS,
     '                    var grau = drin || (inSsh && mitListe);\n',
     '                    var grau = drin || inSsh;\n'),
    ('UI: Hinweise "über SSH freigegeben"/"liegt in den SSH-Netzen" vertauscht', UI, JS,
     "esc(mitListe ? T('security.dienst_chip_ssh'",
     "esc(!mitListe ? T('security.dienst_chip_ssh'"),
    ('UI: grauer Vorschlag behaelt das "+"', UI, JS,
     "<span class=\"sec-ssh-vs-netz\">' + (grau ? '' : '+ ')",
     "<span class=\"sec-ssh-vs-netz\">' + (drin ? '' : '+ ')"),
]

DATEIEN = sorted({p[1] for p in PROBEN} | {"tests/test_fernzugang.py", "tests/test_fernzugang_ui.js"})


def md5(pfad: str) -> str:
    return hashlib.md5((ROOT / pfad).read_bytes()).hexdigest()


def lauf(befehl: list[str]) -> tuple[int, int]:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run(befehl, capture_output=True, text=True, timeout=600, cwd=str(ROOT), env=env)
    m = re.search(r"Ergebnis: (\d+) OK, (\d+) FAIL", r.stdout)
    if r.returncode == 2 or not m:
        return -1, r.returncode
    return int(m.group(2)), r.returncode


def main() -> int:
    if {p[1] for p in PROBEN} - set(DATEIEN):
        print("ABBRUCH: Probe fasst eine nicht gesicherte Datei an")
        return 2
    sicherung = {d: (ROOT / d).read_bytes() for d in DATEIEN}
    vorher = {d: md5(d) for d in DATEIEN}
    for b in (PY, JS):
        fails, rc = lauf(b)
        if fails != 0:
            print("ABBRUCH: Basislauf %s nicht gruen (FAIL=%s, rc=%s)" % (b[-1], fails, rc))
            return 2
    print("Basislauf gruen (beide Waechter).\n")

    beissen = 0
    try:
        for name, datei, waechter, alt, neu in PROBEN:
            pfad = ROOT / datei
            text = pfad.read_text(encoding="utf-8")
            if text.count(alt) != 1:
                print("  ???  %s – Anker %dx gefunden" % (name, text.count(alt)))
                continue
            pfad.write_text(text.replace(alt, neu), encoding="utf-8")
            try:
                fails, rc = lauf(waechter)
            finally:
                pfad.write_bytes(sicherung[datei])
            if fails > 0:
                beissen += 1
                print("  BISS %-55s %d FAIL" % (name, fails))
            elif fails < 0:
                print("  ABBR %-55s Waechter konnte nicht laufen (rc=%s)" % (name, rc))
            else:
                print("  ZAHN %-55s 0 FAIL – beisst NICHT" % name)
    finally:
        for d, inhalt in sicherung.items():
            (ROOT / d).write_bytes(inhalt)

    nachher = {d: md5(d) for d in DATEIEN}
    if nachher != vorher:
        print("\nABBRUCH: Dateien nach der Probe nicht byte-gleich: %s"
              % [d for d in DATEIEN if nachher[d] != vorher[d]])
        return 2
    print("\n%d/%d Proben beissen (Dateien byte-gleich wiederhergestellt)" % (beissen, len(PROBEN)))
    return 0 if beissen == len(PROBEN) else 1


if __name__ == "__main__":
    sys.exit(main())
