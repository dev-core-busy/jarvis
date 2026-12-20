#!/usr/bin/env python3
"""Gegenprobe zu test_paketquelle.py und test_paketquelle_ui.js: beissen sie?

Verfaelscht werden KOPIEN (JARVIS_*_PRUEFLING), nie Repo-Dateien.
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
PY, UI = [sys.executable, str(REPO / "tests/test_paketquelle.py")], ["node", str(REPO / "tests/test_paketquelle_ui.js")]
D = {"pq": (REPO / "backend/broker/paketquelle.py", "JARVIS_PAKETQUELLE_PRUEFLING", PY),
     "meta": (REPO / "backend/broker/meta.py", "JARVIS_META_PRUEFLING", PY),
     "main": (REPO / "backend/main.py", "JARVIS_MAIN_PRUEFLING", PY),
     "ed": (REPO / "backend/eigene_dateien.py", "JARVIS_EIGENE_PRUEFLING", PY),
     "apt": (REPO / "backend/apt_upgrades.py", "JARVIS_APTUP_PRUEFLING", PY),
     "daemon": (REPO / "backend/broker/daemon.py", "JARVIS_DAEMON_PRUEFLING", PY),
     "freigabe": (REPO / "backend/broker/freigabe.py", "JARVIS_FREIGABE_PRUEFLING", PY),
     "ui": (REPO / "frontend/js/paketquelle.js", "JARVIS_PQUI_PRUEFLING", UI)}
PROBEN = [
    ("pq", "Probe gescheitert, trotzdem eingerichtet",
     '    if not pr["ok"]:\n        _zustand_schreiben(z)\n        return antwort(False, _probe_meldung(pr), probe=pr, geaendert=False)',
     '    if False:\n        pass'),
    ("pq", "Fremdquellen bleiben aktiv", "if pfad != NODE_QUELLE and aktive_eintraege(pfad, _lesen(pfad)):", "if False:"),
    ("pq", "zweites Speichern ueberschreibt das Original", "    if pfad not in vorher:\n", "    if True:\n"),
    ("pq", "aus ueberschreibt Handarbeit", 'if _sha(jetzt.encode("utf-8") if jetzt is not None else None) != e.get("sha"):', "if False:"),
    ("pq", "'..' in der Adresse", 'or any(t in (".", "..") for t in m.group("pfad").split("/")):', "or False:"),
    ("pq", "Quellzeile ohne Zeichenpruefung",
     'if ".." in pfad.split("/") or not _PFAD.match(pfad) or not _WORT.match(suite) \\\n            or not all(_WORT.match(c) for c in komp) or len(komp) > 10:',
     "if False:"),
    ("pq", "Client-Schluessel lesbar fuer alle", '(PRIVAT, w["privat"], 0o640, "_apt")', '(PRIVAT, w["privat"], 0o644, "_apt")'),
    ("pq", "Muster laesst alle Updates zu", "codename=${distro_codename}-security,site=%s", "codename=${distro_codename},site=%s"),
    ("pq", "Schluessel passt nicht zum Zertifikat", 'if werte["zert"] and not _passt(werte["zert"], werte["privat"]):', "if False:"),
    ("pq", "leeres Feld loescht den hinterlegten Wert", 'text = _lesen(pfad) or ""     # leer = hinterlegten Wert behalten', 'text = ""'),
    ("pq", "Status nennt den privaten Schluessel", '"privat": {"da": _p(PRIVAT).is_file()},', '"privat": {"da": _p(PRIVAT).is_file(), "x": _lesen(PRIVAT)},'),
    ("pq", "Node bleibt ohne Pfad auf der alten Quelle", 'if not w["node"] and aktive_eintraege(NODE_QUELLE, _lesen(NODE_QUELLE)):', "if False:"),
    ("pq", "Probe raeumt nicht auf", "    finally:\n        shutil.rmtree(tmp, ignore_errors=True)\n\n\ndef _sicherheit", "    finally:\n        pass\n\n\ndef _sicherheit"),
    ("pq", "broker.conf unter der Wurzel", "    pfad = Path(BROKER_CONF)    # eigener Pfad", "    pfad = _p(BROKER_CONF)    # eigener Pfad"),
    ("pq", "Probe ohne mTLS", 'befehl += _apt_opts(host, dateien.get("ca.crt", ""), dateien.get("client.crt", ""),', 'befehl += _apt_opts(host, "", "", "") or [] or _apt_opts(host, "", "",'),
    ("pq", "Rohsatz ohne eingesetzte Werte", '            satz = satz.replace("{" + k + "}", str(v))\n', "            pass\n"),
    ("pq", "Schluesselgrenze zu klein fuer Debians Archivschluessel", "MAX_PGP = 256 * 1024", "MAX_PGP = 64 * 1024"),
    ("pq", "lynis: Block wird nie gesetzt", "    if an:\n        neu += [LYNIS_MARKE, LYNIS_ZEILE]", "    if False:\n        neu += [LYNIS_MARKE, LYNIS_ZEILE]"),
    ("pq", "lynis: Ausschalten laesst den Block stehen", '    _konf_schreiben({"PAKET_SPIEGEL": "aus"})\n    lynis_abgleichen()\n',
     '    _konf_schreiben({"PAKET_SPIEGEL": "aus"})\n'),
    ("pq", "lynis: Speichern setzt den Block nicht",
     '"PAKET_SPIEGEL_NODE": w["node"]})\n    lynis_abgleichen()\n', '"PAKET_SPIEGEL_NODE": w["node"]})\n'),
    ("pq", "lynis: Hand-Zeile ohne Marke wird mit entfernt",
     "        if zeilen[i] == LYNIS_MARKE and i + 1 < len(zeilen) and zeilen[i + 1] == LYNIS_ZEILE:\n            i += 2\n",
     "        if zeilen[i] in (LYNIS_MARKE, LYNIS_ZEILE):\n            i += 1\n"),
    ("pq", "lynis: Ausnahme auch ohne Sicherheitsmuster", '    return bool(konf()["an"]) and _p(UU_CONF).is_file()', '    return bool(konf()["an"])'),
    ("pq", "lynis: legt /etc/lynis an", "    if not _p(LYNIS_PRF).parent.is_dir():\n        return False\n", ""),
    ("pq", "lynis: leere fremde Datei wird geloescht",
     "        return alt if (alt is not None and not alt.strip()) else None", "        return None"),
    ("ed", "custom.prf nicht im AIDE-Register", '         "/etc/lynis/custom.prf",\n', ""),
    ("daemon", "Broker-Start gleicht nicht ab", "        if paketquelle.lynis_abgleichen():\n", "        if False:\n"),
    ("daemon", "Broker-Start vermerkt nicht fuer AIDE", "            eigene_dateien.stand_vermerken(vorher)\n    except Exception as e:  # noqa: BLE001\n        print(f\"[Broker] lynis",
     "            pass\n    except Exception as e:  # noqa: BLE001\n        print(f\"[Broker] lynis"),
    ("meta", "speichern ohne Freigabe-Code", '        if not nur_hinterlegt and not mit_schein:\n            fehler = _nachweis(args, by, op, audit_key, peer)',
     '        if False:\n            fehler = _nachweis(args, by, op, audit_key, peer)'),
    # Befund Q14: pruefen mit Eingaben nur mit Code, ohne Code nur das Hinterlegte, nur https
    ("meta", "Q14: pruefen nie mit Code", 'nur_hinterlegt = aktion == "pruefen" and not paketquelle.hat_eingaben(args)',
     'nur_hinterlegt = aktion == "pruefen"'),
    ("meta", "Q14: Probe ohne Code nimmt die Eingaben", "            erg = paketquelle.pruefen_hinterlegt()", "            erg = paketquelle.pruefen(args)"),
    ("pq", "Q14: Eingaben werden nicht erkannt", "    return (any(args.get(f) for f in EINGABE_FELDER)", "    return False and (any(args.get(f) for f in EINGABE_FELDER)"),
    ("pq", "Q14: privat fehlt in der Feldliste", 'EINGABE_FELDER = ("url", "quellen", "node", "schluessel", "ca", "zert", "privat")',
     'EINGABE_FELDER = ("url", "quellen", "node", "schluessel", "ca", "zert")'),
    ("pq", "Q14: Entfernen zaehlt nicht als Eingabe", '            or any(args.get(f + "_entfernen") is True for f in ("ca", "zert", "privat")))', "            or False)"),
    ("pq", "Q14: http wieder erlaubt", '_URL = re.compile(r"^https://(?P<host>', '_URL = re.compile(r"^https?://(?P<host>'),
    ("pq", "Q14: ohne Hinterlegtes wird trotzdem geprobt", '    if not k["url"]:\n        return antwort(False, Meldung("nichts_hinterlegt",',
     '    if False:\n        return antwort(False, Meldung("nichts_hinterlegt",'),
    ("meta", "Schluessel im Audit", 'detail=(url + " " + str(erg.get("meldung", ""))).strip()[:200]', "detail=str(args)[:3000]"),
    ("main", "Antwort darf zwischengespeichert werden",
     'user=user, timeout=240 if aktion == "pruefen" else 600)\n    if not res.get("ok") and res.get("grund"):\n        return JSONResponse({"ok": False, "grund": res.get("grund"),\n                             "error": res.get("error", "")}, status_code=403,\n                            headers={"Cache-Control": "no-store"})\n    res.pop("type", None)\n    if not res.get("meldung"):\n        res["meldung"] = res.get("error", "")\n    return JSONResponse(res, status_code=200 if res.get("ok") else 409,\n                        headers={"Cache-Control": "no-store"})',
     'user=user, timeout=240 if aktion == "pruefen" else 600)\n    if not res.get("ok") and res.get("grund"):\n        return JSONResponse({"ok": False, "grund": res.get("grund"),\n                             "error": res.get("error", "")}, status_code=403,\n                            headers={"Cache-Control": "no-store"})\n    res.pop("type", None)\n    if not res.get("meldung"):\n        res["meldung"] = res.get("error", "")\n    return JSONResponse(res, status_code=200 if res.get("ok") else 409)'),
    ("main", "Benutzer aus dem Rumpf", 'args = {"aktion": aktion, "by": user, "nachweis": _t("nachweis", 12).strip(),',
     'args = {"aktion": aktion, "by": body.get("by") or user, "nachweis": _t("nachweis", 12).strip(),'),
    ("main", "nicht nur fuer Admins", "async def broker_paketquelle(request: Request, user: str = Depends(require_local_auth)):",
     "async def broker_paketquelle(request: Request, user: str = Depends(require_auth)):"),
    ("main", "Felder unbegrenzt", '"url": _t("url", 300)', '"url": _t("url", 10**9)'),
    ("main", "Nicht-Text geht durch", "        return w[:n] if isinstance(w, str) else \"\"", "        return w[:n] if isinstance(w, str) else str(w or \"\")"),
    ("ed", "Ablage des Spiegels nicht im AIDE-Register", '"/etc/apt/jarvis-spiegel",', ""),
    ("apt", "jedes site= gilt als Sicherheit", 'return "Debian-Security" in origin or bool(_SPIEGEL_MUSTER.fullmatch(origin))',
     'return "Debian-Security" in origin or "site=" in origin'),
    ("apt", "Spiegelmuster nicht anerkannt", 'return "Debian-Security" in origin or bool(_SPIEGEL_MUSTER.fullmatch(origin))', 'return "Debian-Security" in origin'),
    ("ui", "keine Rueckfrage", "if (aktion !== 'pruefen' && !ohneFrage && !window.confirm(frage)) { zurueck(); return Promise.resolve(); }", ""),
    ("ui", "Schluessel bleibt nach Erfolg im Feld", "FELDER.forEach(function (id) { var el = $(id); if (el) el.value = ''; });", ""),
    ("ui", "Code fehlt im Aufruf", "body.nachweis = code;", "body.nachweis = '';"),
    ("ui", "Pruefen verlangt immer Code", "var mitCode = aktion !== 'pruefen' || this._neueAngaben(body);", "var mitCode = true;"),
    ("ui", "Q14: geaenderte Angaben ohne Code", "var mitCode = aktion !== 'pruefen' || this._neueAngaben(body);", "var mitCode = aktion !== 'pruefen';"),
    ("ui", "Q14: Pruefen fragt nach Bestaetigung", "if (aktion !== 'pruefen' && !ohneFrage && !window.confirm(frage))",
     "if (!ohneFrage && !window.confirm(frage))"),
    ("ui", "Q14: Pruefen des Hinterlegten schickt die Felder", "if (aktion === 'pruefen' && !mitCode) body = { aktion: 'pruefen' };", ""),
    ("ui", "Q14: Schluesselfeld nicht verglichen", "|| !!(b.schluessel || b.ca || b.zert || b.privat);", "|| !!(b.schluessel || b.ca || b.zert);"),
    ("ui", "kein drehender Kreis", "k.className = 'jv-pkg-spin';", "k.className = '';"),
    ("ui", "Ausschalten schickt das Formular mit", "if (aktion === 'aus') return b;", ""),
    # Review 2026-12-18: der Pruefschein merkt nur einen SHA-256, nie den Rumpf mit Schluessel
    ("ui", "Abdruck wieder Klartext", "            var k = window.crypto && window.crypto.subtle, Kod = window.TextEncoder;\n",
     "            return Promise.resolve(JSON.stringify(c));\n"),
    ("ui", "ohne WebCrypto Klartext als Rueckfall", "if (!k || !Kod) return Promise.resolve('');",
     "if (!k || !Kod) return Promise.resolve(JSON.stringify(c));"),
    ("ui", "Schein trotz leerem Abdruck gemerkt", "                              if (abd) {\n", "                              if (true) {\n"),
    ("ui", "Werte nicht eingesetzt", "if (t) return einsetzen(t, d.werte);", "if (t) return t;"),
    ("ui", "Fehler leert die Felder", "                      self._ergebnis('fehler', T('pq.fehler', 'Fehlgeschlagen') + (text ? ': ' + text : ''));",
     "                      FELDER.forEach(function (id) { $(id).value = ''; });\n                      self._ergebnis('fehler', T('pq.fehler', 'Fehlgeschlagen') + (text ? ': ' + text : ''));"),
    ("ui", "nicht abfragbar gilt als aus", "if (!d) return T('pq.st_fehler', 'Der Zustand ließ sich nicht abfragen.');", "if (!d) d = { an: false };"),
    ("ui", "Schalter ein schickt sofort", "                this._formOffen = true;\n", "                this._formOffen = true; this.senden('speichern');\n"),
    # Pruef-Bestaetigung: nach Pruefung MIT Code einmal ohne zweiten Code speichern (Rest aus Q14)
    ("pq", "Schein: Fehlversuch verbraucht ihn nicht", "        eintrag = _scheine.pop(schein, None)", "        eintrag = _scheine.get(schein)"),
    ("pq", "Schein: Frist ignoriert", "    if time.monotonic() < ablauf and secrets.compare_digest(", "    if secrets.compare_digest("),
    ("pq", "Schein: Abdruck ohne Benutzer", 'roh = json.dumps({"wer": str(wer), "aufrufer"', 'roh = json.dumps({"wer": "", "aufrufer"'),
    ("pq", "Schein: Abdruck ohne Eingaben", '    teile = {f: args.get(f) or "" for f in EINGABE_FELDER}', "    teile = {}"),
    ("pq", "Schein: Speicher unbegrenzt", "        while len(_scheine) >= _PRUEFSCHEIN_MAX:", "        while False:"),
    ("meta", "Schein: ersetzt den Code auch ohne Einloesen", "        if not nur_hinterlegt and not mit_schein:",
     '        if not nur_hinterlegt and not (mit_schein or args.get("pruefschein")):'),
    ("meta", "Schein: gilt auch fuer Pruefen", '                   if aktion == "speichern" else 0)', '                   if aktion in ("speichern", "pruefen") else 0)'),
    ("meta", "Schein: auch ohne Code ausgestellt", "            erg = paketquelle.pruefen_hinterlegt()",
     '            erg = paketquelle.pruefen_hinterlegt()\n            erg["pruefschein"] = paketquelle.pruefschein_ausstellen(args, by, 1, bindung)'),
    ("meta", "Schein: Pruefung stellt keinen aus", '                erg["pruefschein"] = schein', "                pass"),
    # Review 2026-12-20: gebunden an Code-Vorgang und Aufrufer laut Kernel, Name nur Angabe
    ("pq", "Schein: Abdruck ohne Aufrufer", '"aufrufer": str(aufrufer), "eingaben"', '"aufrufer": "", "eingaben"'),
    ("pq", "Schein: ohne Vorgang ausgestellt",
     '    if not isinstance(vorgang, int) or isinstance(vorgang, bool) or vorgang <= 0:\n        return ""\n', ""),
    ("meta", "Schein: Bindung ohne Dienst-Merkmal", '    return ("uid=%s;dienst=%s" % (uid, "ja" if dienst else "nein"),',
     '    return ("uid=%s" % uid,'),
    ("meta", "Schein: Bindung ohne uid", '    return ("uid=%s;dienst=%s" % (uid, "ja" if dienst else "nein"),',
     '    return ("dienst=%s" % ("ja" if dienst else "nein"),'),
    ("meta", "Schein: Vorgang der Pruefung nicht gemerkt", "            vorgang = freigabe.vorgang()\n        if nur_hinterlegt:",
     "        if nur_hinterlegt:"),
    ("meta", "Schein: Audit ohne Vorgang", 'info=_angabe_info(by, vorgang) if not nur_hinterlegt else ""', 'info=""'),
    ("meta", "Name nicht als Angabe gekennzeichnet", '"wer=%s(angegeben) vorgang=%d"', '"wer=%s vorgang=%d"'),
    ("freigabe", "Vorgang nie gesetzt", "                _VORGANG.schritt = s\n", ""),
    ("freigabe", "Vorgang bleibt nach Abweisung stehen", "    _VORGANG.schritt = 0\n    if zweck not in ZWECKE:", "    if zweck not in ZWECKE:"),
    ("meta", "Schein: Audit ohne Vermerk", '            url += " (geprueft mit Freigabe-Code)"', '            url += ""'),
    ("main", "Schein: nicht durchgereicht", '"pruefschein": _t("pruefschein", 64).strip(), ', ""),
    ("ui", "Schein: nicht gemerkt", "self._schein = { wert: String(d.pruefschein), abdruck: abd };", ""),
    ("ui", "Schein: ohne Abgleich der Angaben", "this._schein && this._schein.abdruck === abd", "this._schein"),
    ("ui", "Schein: mehrfach vorgelegt", "if (aktion !== 'pruefen') this._schein = null;", ""),
    ("ui", "Schein: ersetzt die Rueckfrage", "!ohneFrage && !window.confirm(frage)", "!ohneFrage && !schein && !window.confirm(frage)"),
    ("ui", "Schein: Abweisung ohne Nachfrage mit Code", "if (schein && d && !d.ok && d.grund) return 'nochmal';", ""),
    ("ui", "Schein: Nachfrage stellt die Rueckfrage erneut", "if (weiter === 'nochmal') return self.senden(aktion, true);",
     "if (weiter === 'nochmal') return self.senden(aktion, false);"),
    ("ui", "Schein: Hinweis fehlt", "text += ' ' + T('pq.schein_hinweis', 'Speichern innerhalb von 10 Minuten braucht keinen zweiten Code.');", ""),
]


def lauf(befehl, **extra):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **extra)
    p = subprocess.run(befehl, capture_output=True, text=True, timeout=400, env=env)
    return p.returncode, p.stdout


def main():
    if not {p[0] for p in PROBEN} <= set(D):
        print("ABBRUCH: Probe ohne Prueflings-Zuordnung")
        return 2
    for b in (PY, UI):
        rc, aus = lauf(b)
        if rc != 0:
            print(f"ABBRUCH: Basislauf nicht gruen: {b[-1]} (rc={rc})\n{aus[-600:]}")
            return 2
    print("Beide Basislaeufe gruen.")
    nicht = 0
    # Teillauf: GEGEN_PQ_NUR=<Teil des Probennamens> (Basislauf laeuft trotzdem voll)
    nur = os.environ.get("GEGEN_PQ_NUR", "")
    proben = [p for p in PROBEN if nur in p[1]]
    with tempfile.TemporaryDirectory() as d:
        for art, name, alt, neu in proben:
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
    print(f"\n{len(proben) - nicht}/{len(proben)} erkannt" + (f" (Teillauf '{nur}')" if nur else ""))
    return 1 if nicht else 0


if __name__ == "__main__":
    sys.exit(main())
