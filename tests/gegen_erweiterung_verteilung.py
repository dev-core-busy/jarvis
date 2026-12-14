#!/usr/bin/env python3
"""Gegenprobe zu test_erweiterung_verteilung.py, test_addon_verteilung_ui.js und test_jira_addon_ui.js: beissen sie?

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
PY, UI = [sys.executable, str(REPO / "tests/test_erweiterung_verteilung.py")], ["node", str(REPO / "tests/test_addon_verteilung_ui.js")]
SEITE = ["node", str(REPO / "tests/test_jira_addon_ui.js")]
D = {"erw": (REPO / "backend/broker/erweiterung.py", "JARVIS_ERW_PRUEFLING", PY),
     "meta": (REPO / "backend/broker/meta.py", "JARVIS_META_PRUEFLING", PY),
     "av": (REPO / "backend/addon_verteilung.py", "JARVIS_AV_PRUEFLING", PY),
     "oidc": (REPO / "backend/oidc_anmeldung.py", "JARVIS_OIDC_PRUEFLING", PY),
     "main": (REPO / "backend/main.py", "JARVIS_MAIN_PRUEFLING", PY),
     "inst": (REPO / "deploy/security/broker_installieren.sh", "JARVIS_INST_PRUEFLING", PY),
     "um": (REPO / "backend/update_manager.py", "JARVIS_UM_PRUEFLING", PY),
     "ed": (REPO / "backend/eigene_dateien.py", "JARVIS_EIGENE_PRUEFLING", PY),
     "ui": (REPO / "frontend/js/addon_verteilung.js", "JARVIS_AVUI_PRUEFLING", UI),
     "seite": (REPO / "frontend/js/jira_addon.js", "JIRA_ADDON_JS", SEITE),
     "popup": (REPO / "browser-addon/popup.js", "JARVIS_POPUP_PRUEFLING", UI)}
PROBEN = [
    ("erw", "Signatur ohne das Archiv", "+ kopfdaten + archiv)", "+ kopfdaten)"),
    ("erw", "Kennung aus dem falschen Teil", "hashlib.sha256(der).digest()[:16])", "hashlib.sha256(der).digest()[16:])"),
    ("erw", "key bleibt im Manifest", '    m.pop("key", None)\n', ""),
    ("erw", "keine update_url", '    m["update_url"] = basis + PFAD_UPDATE\n', ""),
    ("erw", "Jira nicht in den Rechten", '(jira + "/*") if jira else ""', '""'),
    ("erw", "Marke ungeschuetzt im Fenster", 'html.escape(marke, quote=True)', "marke"),
    ("erw", "Farbe ungeprueft", 'str(akzent) if addon_marke.HEXFARBE.fullmatch(str(akzent or "")) else "",', "str(akzent),"),
    ("erw", "jeder Aufruf baut neu", 'if d.get("inhalt") == h.hexdigest() and _paket_heil(d):', "if False:"),
    ("erw", "beschaedigtes Paket gilt als aktuell", 'if d.get("inhalt") == h.hexdigest() and _paket_heil(d):', 'if d.get("inhalt") == h.hexdigest():'),
    ("erw", "Nummer steigt nicht", 'int(d.get("nummer") or 0) + 1', "1"),
    ("erw", "Q14: Bauten ungedrosselt", "if len(bauten) >= BAU_JE_TAG:", "if False:"),
    ("erw", "Q14: Bauten nicht gemerkt", '"bauten": [*bauten, jetzt][-BAU_JE_TAG:],', '"bauten": [],'),
    ("erw", "Q14: alte Bauten zaehlen mit", "and jetzt - BAU_FENSTER_S < t <= jetzt + 60)", "and t <= jetzt + 60)"),
    ("erw", "Q14: neuer Stamm beginnt nicht bei 1", "nummer = (1 if _stamm3(_stamm_von(d)) < stamm3 else", "nummer = (1 if False else"),
    ("erw", "Q14: jeder Stamm beginnt bei 1", "nummer = (1 if _stamm3(_stamm_von(d)) < stamm3 else", "nummer = (1 if True else"),
    ("erw", "Ausschalten verwirft den Stand", '                d["an"] = False\n', '                d = {"an": False}\n'),
    ("erw", "kaputter Stand gilt als leer", '        raise Fehler(Meldung("stand_kaputt",', '        return {}\n        raise Fehler(Meldung("stand_kaputt",'),
    ("erw", "Schluessel fuer alle lesbar", "_schreiben(SCHLUESSEL, pem, 0o600)", "_schreiben(SCHLUESSEL, pem, 0o644)"),
    ("erw", "fehlender Schluessel wird ersetzt", 'if d.get("kennung") and not _schluessel_da():', "if False:"),
    ("erw", "Verweis ins Leere wird ersetzt", "return os.path.lexists(_p(SCHLUESSEL))", "return _p(SCHLUESSEL).exists()"),
    ("erw", "fremder Schluessel beim Einrichten", 'if d.get("kennung") and d["kennung"] != kennung:', "if False:"),
    ("erw", "fremder Schluessel beim Bauen", 'if kennung_aus(der) != d["kennung"]:', "if False:"),
    ("erw", "http erlaubt", '_ADRESSE = re.compile(r"^https://', '_ADRESSE = re.compile(r"^https?://'),
    ("erw", "localhost erlaubt", 'if ok and (m.group("host") == "localhost"', 'if False and (m.group("host") == "localhost"'),
    ("erw", "Port ungeprueft", 'if ok and m.group("port") and not 1 <= int(m.group("port")) <= 65535:', "if False:"),
    ("erw", "Symbolname frei", "if name not in SYMBOLE or ", "if "),
    ("erw", "Symbol muss kein PNG sein", "or not roh.startswith(_PNG) ", ""),
    ("erw", "Symbol beliebig gross", " or len(roh) > MAX_SYMBOL", ""),
    ("erw", "bauen, obwohl aus", 'if d.get("an") is not True:\n                raise', 'if not d.get("basis"):\n                raise'),
    ("meta", "einrichten ohne Freigabe-Code", """        if aktion == "einrichten":
            fehler = _nachweis(args, by, op, audit_key, peer)
            if fehler:
                return fehler
            erg = erweiterung.einrichten""", """        if aktion == "einrichten":
            erg = erweiterung.einrichten"""),
    ("meta", "bauen von ueberall", """        from backend.broker import erweiterung
        ok, grund = vom_dienst(peer)
        if not ok:""", """        from backend.broker import erweiterung
        ok, grund = vom_dienst(peer)
        if False:"""),
    ("meta", "Adresse fehlt im Audit", "info=f\"basis={str(args.get('basis', ''))[:120]} jira={str(args.get('jira', ''))[:120]}\"", 'info=""'),
    ("av", "Eigentuemer egal", "st.st_uid != ROOT_UID or ", ""),
    ("av", "fremd schreibbar egal", " or st.st_mode & 0o022", ""),
    ("av", "Verweis wird verfolgt", "os.O_RDONLY | os.O_NOFOLLOW", "os.O_RDONLY"),
    ("av", "Auskunft trotz aus", 'if d.get("an") is not True or not d.get("version")', 'if not d.get("version")'),
    ("av", "Paket trotz aus", '    if d.get("an") is not True:\n        return b""\n', ""),
    ("av", "Paket ungeprueft", 'if roh and hashlib.sha256(roh).hexdigest() == d.get("sha256") else b""', "if roh else b\"\""),
    ("av", "keine Drossel", "    _letzter_bau = jetzt\n", "    _letzter_bau = 0.0\n"),
    ("av", "Typ des Pakets", '"application/x-chrome-extension"', '"application/octet-stream"'),
    ("av", "Kennung nur solange an", 'k = str(stand().get("kennung") or "")', 'k = str(stand().get("kennung") or "") if stand().get("an") else ""'),
    ("oidc", "eigene Kennung nicht zugelassen", "if t.group(1) in addon_verteilung.kennungen():", "if False:"),
    ("oidc", "jede Kennung zugelassen", "if t.group(1) in addon_verteilung.kennungen():", "if True:"),
    ("main", "nicht nur fuer Admins", "async def broker_erweiterung(request: Request, user: str = Depends(require_local_auth)):",
     "async def broker_erweiterung(request: Request, user: str = Depends(require_auth)):"),
    ("main", "Benutzer aus dem Rumpf", '        args = {"aktion": aktion, "by": user}\n', '        args = {"aktion": aktion, "by": body.get("by") or user}\n'),
    ("main", "Bau nach Ablehnung", '    if res.get("ok") and aktion != "aus":\n', '    if aktion != "aus":\n'),
    ("main", "Abruf nur angemeldet unter anderer Adresse", '@app.get("/erweiterung/jira/jira.crx")', '@app.get("/api/erweiterung/jira.crx")'),
    ("main", "kein Nachsehen nach dem Abruf", "danach = BackgroundTask(addon_verteilung.bauen) if addon_verteilung.nachsehen_faellig() else None", "danach = None"),
    ("inst", "Erweiterung nicht in der Kopie", ' && ERWEITERUNG="browser-addon"', ' && ERWEITERUNG=""'),
    ("inst", "Verweise in der Erweiterung ungeprueft", ' ${ERWEITERUNG:+"$SRC/$ERWEITERUNG"}', ""),
    ("um", "Update startet den Broker nicht", '                 "browser-addon/",\n', ""),
    ("ed", "Schluessel nicht im Register", '"/etc/jarvis/erweiterung-signatur.pem")', ")"),
    ("ed", "Ablage nicht im Register", '                 "/var/lib/jarvis-erweiterung")', "                 )"),
    ("ui", "Code fehlt im Aufruf", "body.nachweis = code;", "body.nachweis = '';"),
    ("ui", "Abbruch der Code-Abfrage schickt trotzdem", "if (code === null) return zurueck();", ""),
    ("ui", "Ausschalten ohne Rueckfrage", "if (aktion === 'aus' && !window.confirm(", "if (aktion === 'aus' && !String("),
    ("ui", "Schalter ein schickt sofort", "                this._formOffen = true;\n", "                this._formOffen = true; this.senden('einrichten');\n"),
    ("ui", "nicht abfragbar gilt als aus", "if (!d) return T('addonv.st_fehler', 'Der Zustand ließ sich nicht abfragen.');\n            if (!d.an)", "if (!d) d = { an: false };\n            if (!d.an)"),
    ("ui", "fehlendes Paket wird verschwiegen", "if (!d.paket) return", "if (false) return"),
    ("ui", "kein drehender Kreis", "k.className = 'jv-pkg-spin';", "k.className = '';"),
    ("ui", "Werte nicht eingesetzt", "return t ? einsetzen(t, d.werte)", "return t ? t"),
    ("ui", "Jira-Vorschlag ueberschreibt leere Wahl", "d.eingerichtet ? (d.jira || '') : (v.jira || '')", "d.jira || v.jira || ''"),
    ("av", "Anleitung ohne Meldung umgestellt", " and get_jira_config().get(FELD_AKTIV) == eintrag", ""),
    ("av", "Merker an keinen Eintrag gebunden", "get_jira_config().get(FELD_AKTIV) == eintrag", "bool(get_jira_config().get(FELD_AKTIV))"),
    ("av", "Anleitung umgestellt, obwohl aus", "bool(eintrag and update_xml())", "bool(eintrag)"),
    ("main", "Anleitung erfaehrt nichts", '"zentral_verteilt": await asyncio.to_thread(addon_verteilung.anleitung_zentral)', '"zentral_verteilt": False'),
    ("ui", "schickt ein Ja statt des Eintrags", "an ? (self._stand || {}).richtlinie || '' : ''", "an"),
    ("ui", "Erfolg ohne Bestaetigung des Servers", "if (cb.checked !== an) throw", "if (false) throw"),
    ("ui", "Fehlschlag gilt als gespeichert", "if (!r.ok || d.success === false) throw", "if (false) throw"),
    ("ui", "Meldung am falschen Ort", "var el = $(ziel || 'addonv-result');", "var el = $('addonv-result');"),
    ("ui", "Schritte nur, wenn an", "var eintrag = (d && d.richtlinie) || ''", "$('addonv-richtlinie').style.display = (d && d.an) ? '' : 'none'; var eintrag = (d && d.richtlinie) || ''"),
    ("ui", "Hinweis unsichtbar", "$('addonv-wert-hinweis').style.display = hinweis ? '' : 'none';", ""),
    ("ui", "kein Hinweis, dass die Verteilung aus ist", "return d.an ? '' : T('addonv.ad_aus'", "return d.an !== undefined ? '' : T('addonv.ad_aus'"),
    ("ui", "kein Hinweis, woher der Eintrag kommt", "if (!d.richtlinie) return T('addonv.ad_neu'", "if (!d.richtlinie) return ''; if (0) return T('addonv.ad_neu'"),
    ("ui", "Schalter 'ist aktiv' auch, wenn aus", "(d && d.an && eintrag) ? '' : 'none'", "eintrag ? '' : 'none'"),
    ("ui", "kopierte Anleitung ohne Eintrag", "if (wert) zeilen.push(", "if (0) zeilen.push("),
    ("ui", "Unterpunkte doppelt in der Kopie", "k.querySelectorAll('ul').forEach(function (u) { u.remove(); });", ""),
    ("seite", "jeder Wert gilt als Ja", "d.zentral_verteilt === true", "d.zentral_verteilt"),
    ("seite", "Handweg bleibt offen", "if (an !== _zentral) hand.open = !an;", ""),
    ("seite", "Sprachwechsel klappt zu", "if (an !== _zentral) hand.open = !an;", "hand.open = !an;"),
    ("seite", "Klappkopf fehlt", "$('ja-hand-kopf').hidden = !an;", ""),
    ("seite", "Zaehlung bleibt", "key = z[1] + (an ? '_z' : '')", "key = z[1]"),
    ("seite", "Schluessel nicht am Element", "h.setAttribute('data-i18n', key);", ""),
    ("seite", "ohne Antwort zurueck auf Handweg", "if (d) zentralBlock(d);", "zentralBlock(d);"),
    ("popup", "Hinweis auch bei zentraler Verteilung", "if (m.update_url) { p.hidden = true; return; }", ""),
]


def lauf(befehl, **extra):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **extra)
    p = subprocess.run(befehl, capture_output=True, text=True, timeout=400, env=env)
    return p.returncode, p.stdout


def main():
    if not {p[0] for p in PROBEN} <= set(D):
        print("ABBRUCH: Probe ohne Prueflings-Zuordnung")
        return 2
    for b in (PY, UI, SEITE):
        rc, aus = lauf(b)
        if rc != 0:
            print(f"ABBRUCH: Basislauf nicht gruen: {b[-1]} (rc={rc})\n{aus[-600:]}")
            return 2
    print("Alle Basislaeufe gruen.")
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
            gut = rc == 1 and " OK, " in (aus.strip().splitlines() or [""])[-1]
            nicht += not gut
            print(f"  {'✓' if gut else '✗'} {name}: {'erkannt' if gut else 'NICHT erkannt'} (rc={rc}, {aus.count('  FAIL ')} FAIL)")
    print(f"\n{len(PROBEN) - nicht}/{len(PROBEN)} erkannt")
    return 1 if nicht else 0


if __name__ == "__main__":
    sys.exit(main())
