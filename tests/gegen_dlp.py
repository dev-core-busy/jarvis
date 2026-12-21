#!/usr/bin/env python3
"""Gegenprobe: beisst tests/test_dlp.py (Data Loss Protection)?

DER ARBEITSBAUM WIRD NIE ANGEFASST. Jede Probe laeuft in einer frischen KOPIE
(backend/, skills/telegram/, tests/test_dlp.py) in einem Wegwerf-Verzeichnis;
der Waechter leitet seine Wurzel aus dem eigenen Pfad ab und prueft die Kopie.

Je Probe GENAU EINE Ersetzung (Anker genau einmal, sonst "???"). Erwartet wird
Exit 1 mit Bilanzzeile – ein Absturz zaehlt nicht als Biss.

Exit 0 = alle Proben beissen, 1 = mindestens eine nicht, 2 = konnte nicht laufen
Teillauf: Teile von Probennamen als Argumente (``gegen_dlp.py HTML Weiterleiten``).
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
    ("hinterlegte Server-Werte werden nicht gesucht", "backend/dlp.py",
     "    n_server = _suche(text, erk.m_server, erk.server, roh, erk.l_server)\n", "    n_server = 0\n"),
    ("hinterlegte eigene Werte werden nicht gesucht", "backend/dlp.py",
     "    _suche(text, erk.m_eigen, erk.eigen, roh, erk.l_eigen)\n", ""),
    ("Platzhalter gelten als Kennwort", "backend/dlp.py",
     "        if _PLATZHALTER.match(wert.strip()):\n            continue\n", ""),
    ("settings.json wird nicht gelesen", "backend/dlp.py",
     "    server = frozenset({w for e, _b, w in paare if not e} | settings)\n",
     "    server = frozenset({w for e, _b, w in paare if not e})\n"),
    ("config-Aufruf, den es nicht gibt (load_settings)", "backend/dlp.py",
     "        daten = _cfg._lies_settings_datei(_cfg.config.SETTINGS_FILE)\n",
     "        daten = _cfg.load_settings()\n"),
    ("Baum laesst Listen aus", "backend/dlp.py",
     "    if isinstance(obj, (list, tuple)):\n        neu_l, n = [], 0\n", "    if False:\n        neu_l, n = [], 0\n"),
    ("Protokoll traegt den Wert", "backend/dlp.py",
     "        melden(kanal, len(bereiche), sorted({x[2] for x in bereiche}))\n",
     "        melden(kanal, len(bereiche), [text[a:e] for a, e, _ in bereiche])\n"),
    ("HTTP-Ausnahmen zu weit (alles frei)", "backend/dlp.py",
     '    return pfad.startswith("/api/") and not AUSNAHMEN_HTTP.match(pfad)\n', "    return False\n"),
    ("HTTP-Ausnahmen fehlen (Anmeldung kaputt)", "backend/dlp.py",
     '    return pfad.startswith("/api/") and not AUSNAHMEN_HTTP.match(pfad)\n',
     '    return pfad.startswith("/api/")\n'),
    ("Abruf-Token in Adressen geschwaerzt", "backend/dlp.py",
     "        if _URL_TOKEN.search(text[max(0, t.start - 12):t.start]):\n            continue\n", ""),
    ("Mailkonto meldet Kennwort nicht an", "backend/mail_accounts.py",
     "        _dlp_bekannt(klar, eigentuemer)  # DLP", "        pass  # DLP"),
    ("WebSocket: auch Browser ausgenommen", "backend/main.py",
     "        if not _ausgenommen(data):\n", "        if False:\n"),
    ("WebSocket: Desktop-Client nicht ausgenommen", "backend/main.py",
     "        if not _ausgenommen(data):\n", "        if True:\n"),
    ("Chat-WebSocket haengt nichts ein", "backend/main.py",
     "    await ws.accept()\n    _dlp_ws_einhaengen(ws)\n    session_id = str(id(ws))\n",
     "    await ws.accept()\n    session_id = str(id(ws))\n"),
    ("Benutzer-Chat haengt nichts ein", "backend/main.py",
     '    _dlp_ws_einhaengen(ws, lambda: _uc_konto["name"])\n', ''),
    ("HTTP-Schwaerzung nicht registriert", "backend/main.py",
     '@app.middleware("http")\nasync def _dlp_antworten(', "async def _dlp_antworten("),
    ("Karte zeigt Klartext (nur exec_args)", "backend/agent.py",
     "    for satz in (exec_args, args):\n", "    for satz in (exec_args,):\n"),
    ("Werkzeugergebnis ungeschwaerzt", "backend/agent.py",
     '                        result, _dlp_erg = _dlp_e.schwaerzen(\n                            result, "werkzeugergebnis:" + str(name), daten=True)\n',
     "                        _dlp_erg = 0\n"),
    ("Ergebnis-Schwaerzung ohne Hinweis ans Modell", "backend/agent.py",
     "                            result = result if _dlp_daten else _DLP_HINWEIS_ERGEBNIS % _dlp_erg + result\n",
     "                            pass\n"),
    ("Hinweis ans Modell ohne Entwarnung", "backend/agent.py",
     '"\\"[Kennwort entfernt]\\" ersetzt. Das ist der vorgesehene Normalfall, kein "',
     '"\\"[Kennwort entfernt]\\" ersetzt. Das ist ein "'),
    ("Formerkennung wird nicht ausgewertet", "backend/dlp.py",
     "    for a, e in _form_treffer(text):\n", "    for a, e in []:\n"),
    ("Form ohne Sonderzeichen-Pflicht", "backend/dlp.py",
     "            and any(c.isdigit() for c in w) and any(c in _FORM_SONDER for c in w)):\n",
     "            and any(c.isdigit() for c in w)):\n"),
    ("Form: Rand wird nicht abgeschnitten", "backend/dlp.py",
     "        while a < e and text[a] in _FORM_RAND:\n", "        while False:\n"),
    ("Form: Ticket#123 gilt als Kennwort", "backend/dlp.py",
     " or _FORM_VERWEIS.match(w) or", " or"),
    ("Form: CSV-Zeile gilt als Kennwort", "backend/dlp.py",
     '_FORM_FREMD = frozenset("/\\\\{}<>()[]\'\\"`|;")', '_FORM_FREMD = frozenset("/\\\\{}<>()[]\'\\"`|")'),
    ("Form: Bindestrich-Wort gilt als Kennwort", "backend/dlp.py",
     '    if "-" in w and any(_FORM_SILBE.match(t) for t in w.split("-")):\n        return False\n', ""),
    ("Form: Code/Tabellenbezug gilt als Kennwort", "backend/dlp.py",
     "    if _FORM_ANDERES.search(w) or", "    if"),
    ("Jira ungeschwaerzt", "backend/jira_client.py",
     '            json, _n = dlp.baum(json, "jira")\n', "            pass\n"),
    ("Confluence ungeschwaerzt", "backend/confluence_client.py",
     '            json, _n = dlp.baum(json, "confluence")\n', "            pass\n"),
    ("Mail-Anhaenge ungeschwaerzt", "backend/mail_client.py",
     "                    if m:\n                        inhalt, n = t.encode", "                    if False:\n                        inhalt, n = t.encode"),
    ("Mail antworten ungeschwaerzt", "backend/mail_client.py",
     "        text, html, _a = _dlp_mail(text, html, None)\n", ""),
    ("Weiterleiten trotz Kennwort", "backend/mail_client.py",
     '        if dlp.enthaelt("\\n".join(stoff)):\n', "        if False:\n"),
    # Befund Q14: das Original muss GANZ geprueft sein
    ("Weiterleiten ungepruefter Nachricht", "backend/mail_client.py",
     '        if original is None or not getattr(original, "vollstaendig", False):\n', "        if original is None:\n"),
    ("versteckter Text nicht geprueft", "backend/mail_client.py",
     'for f in ("betreff", "text", "verborgen")]', 'for f in ("betreff", "text", "html")]'),
    ("zurueckgehalten gilt als vollstaendig", "backend/mail_client.py",
     "    n.vollstaendig = not (e.zurueckgehalten or e.gekuerzt or", "    n.vollstaendig = not (e.gekuerzt or"),
    ("gekuerzt gilt als vollstaendig", "backend/mail_client.py",
     "    n.vollstaendig = not (e.zurueckgehalten or e.gekuerzt or", "    n.vollstaendig = not (e.zurueckgehalten or"),
    ("abgeschnittenes Verborgenes gilt als vollstaendig", "backend/mail_client.py",
     " or e.verborgen_abgeschnitten)", ")"),
    ("Sammelstelle merkt Abschneiden nicht", "backend/mail_sichtbar.py",
     "        elif n:\n            self.verborgen_abgeschnitten = True\n", ""),
    # 2026-12-18: HTML-Teil einer ausgehenden Mail
    ("Text wird vor dem Umsetzen nach HTML nicht geschwaerzt", "backend/mail_body.py",
     '    roh = _dlp.text(roh, "mail")\n', ""),
    ("Guertel am HTML fehlt", "backend/mail_client.py",
     "        html = _dlp_html(html, text)\n", ""),
    ("Guertel prueft das HTML nicht", "backend/mail_client.py",
     "    if not isinstance(html, str) or not html.strip() or not dlp.html_enthaelt(html):\n",
     "    if True:\n"),
    ("Guertel verweigert nie", "backend/mail_client.py",
     "    if neu and not dlp.html_enthaelt(neu):\n", "    if True:\n"),
    ("HTML-Fassung ohne zusammengefuegte Auszeichnung", "backend/dlp.py",
     "    return getrennt, verbunden\n", "    return getrennt, getrennt\n"),
    ("HTML-Fassung klebt Absaetze aneinander", "backend/dlp.py",
     '    return "" if (m.group(2) or "").lower() in _HTML_ZEICHEN_TAGS else "\\n"\n', '    return ""\n'),
    ("HTML-Fassung ohne Kommentare/Attribute", "backend/dlp.py",
     '    getrennt = _html_mod.unescape(s.replace("<", "\\n").replace(">", "\\n"))\n',
     '    getrennt = _html_mod.unescape(_HTML_TAG.sub("\\n", s))\n'),
    ("HTML-Entitaeten nicht aufgeloest", "backend/dlp.py",
     '    getrennt = _html_mod.unescape(s.replace("<", "\\n").replace(">", "\\n"))\n'
     '    verbunden = _html_mod.unescape(_HTML_TAG.sub(_html_tag_ersatz, s))\n',
     '    getrennt = s.replace("<", "\\n").replace(">", "\\n")\n'
     '    verbunden = _HTML_TAG.sub(_html_tag_ersatz, s)\n'),
    ("CSS-Farbangabe gilt als Kennwortform", "backend/dlp.py",
     '    r"|^[a-z-]{2,40}:#[0-9A-Fa-f]{3,8}(?:!important)?$")\n', '    )\n'),
    ("Wert frisst wieder Auszeichnung", "backend/anonym_regeln.py",
     r"""_WERT_UNQUOTIERT = (r"(?=(?:[^\s\"',;<&]|<(?![A-Za-z/!?])|&(?![#A-Za-z0-9]{1,32};)){3})"
                    r"(?:[^\s\"',;<&]++|<(?![A-Za-z/!?])|&(?![#A-Za-z0-9]{1,32};))++")""",
     r"""_WERT_UNQUOTIERT = (r"[^\s\"',;]{3,}")"""),
    ("'&' ohne Entitaet beendet den Wert", "backend/anonym_regeln.py",
     r"""_WERT_UNQUOTIERT = (r"(?=(?:[^\s\"',;<&]|<(?![A-Za-z/!?])|&(?![#A-Za-z0-9]{1,32};)){3})"
                    r"(?:[^\s\"',;<&]++|<(?![A-Za-z/!?])|&(?![#A-Za-z0-9]{1,32};))++")""",
     r"""_WERT_UNQUOTIERT = (r"(?=(?:[^\s\"',;<&]|<(?![A-Za-z/!?])){3})"
                    r"(?:[^\s\"',;<&]++|<(?![A-Za-z/!?]))++")"""),
    # 2026-12-18: Weiterleiten prueft den rohen Rumpf und Text-Anhaenge
    ("Weiterleiten: roher Rumpf nicht geprueft", "backend/mail_client.py",
     '    stoff += list(dlp.html_fassungen(getattr(original, "roh_html", "") or ""))\n', ""),
    ("Weiterleiten: Anhaenge nicht geprueft", "backend/mail_client.py",
     '    if getattr(original, "anhaenge", None):\n', "    if False:\n"),
    ("Weiterleiten: unlesbarer Anhang gilt als leer", "backend/mail_client.py",
     '            if inhalt is None:\n                raise ValueError("Anhang %s nicht lesbar" % name)\n',
     "            if inhalt is None:\n                continue\n"),
    ("Weiterleiten: ohne Ladeweg gelten Anhaenge als geprueft", "backend/mail_client.py",
     '        if not callable(laden):\n            raise ValueError("Anhaenge nicht ladbar")\n',
     "        if not callable(laden):\n            return stoff\n"),
    ("Weiterleiten: roh nur bei IMAP geprueft (Zweig vertauscht)", "backend/mail_client.py",
     '        if self.aktiver_kanal != "imap":\n', '        if self.aktiver_kanal == "imap":\n'),
    ("Weiterleiten: Pruefstoff unvollstaendig bei EWS (Zweig nie)", "backend/mail_client.py",
     '        if self.aktiver_kanal != "imap":\n', "        if False:\n"),
    ("Nachricht gilt ohne Pruefung als vollstaendig", "backend/mail_client.py",
     "    vollstaendig: bool = field(default=False, repr=False)", "    vollstaendig: bool = field(default=True, repr=False)"),
    ("WhatsApp-Werkzeug ungeschwaerzt", "backend/tools/whatsapp.py",
     '        message = dlp.text(message, "whatsapp")\n', ""),
    ("Telegram ungeschwaerzt", "skills/telegram/main.py",
     '        text = dlp.text(text, "telegram")\n', ""),
    # Befund Q10: hinterlegte Werte nur fuer ihren Eigentuemer
    ("Q10: Werte gelten wieder fuer alle Betrachter", "backend/dlp.py",
     "        eigen = frozenset({w for e, _b, w in paare if e and betrachter and e == betrachter}) - server\n",
     "        eigen = frozenset({w for e, _b, w in paare if e}) - server\n"),
    ("Q10: Eigentuemer wird verworfen (alles global)", "backend/dlp.py",
     "    k = (e, norm_bereich(bereich), w)\n", '    k = ("", norm_bereich(bereich), w)\n'),
    ("Q10: Eigentuemer nicht normiert", "backend/dlp.py",
     "    e = norm_benutzer(eigentuemer)\n    if len(w) < MIN_LAENGE",
     "    e = str(eigentuemer or '')\n    if len(w) < MIN_LAENGE"),
    ("Q10: ohne Betrachter nur globale (nicht fail-closed)", "backend/dlp.py",
     "    return ALLE\n\n\ndef _betrachter(b):", '    return ""\n\n\ndef _betrachter(b):'),
    ("Q10: Wortgrenze ignoriert", "backend/dlp.py",
     "                if _an_wortgrenze(text, i, i + len(w)):\n", "                if True:\n"),
    ("Q10: Unterstrich zaehlt nicht als Grenze -> Wortzeichen zu weit", "backend/dlp.py",
     "    return c.isalnum()\n", "    return not c.isspace()\n"),
    ("Q10: vergessen tut nichts", "backend/dlp.py",
     "        weg = [k for k in _bekannt if k[0] == e and (b is None or k[1] == b)]\n", "        weg = []\n"),
    ("Q10: vergessen_alle trifft auch Server-Geheimnisse", "backend/dlp.py",
     "        weg = [k for k in _bekannt if k[0] and (b is None or k[1] == b)]\n",
     "        weg = [k for k in _bekannt if (b is None or k[1] == b)]\n"),
    ("Q10: HTTP ohne Betrachter", "backend/main.py",
     "                neu = _dlp_http.antwort(roh, pfad, betrachter=wer)\n",
     "                neu = _dlp_http.antwort(roh, pfad)\n"),
    ("Q10: WebSocket schwaerzt fuer den sendenden Lauf", "backend/main.py",
     '        wer = betrachter() or ""\n        if _dlp.umfang(data)',
     '        wer = None\n        if _dlp.umfang(data)'),
    ("Q10: Mailkonto ohne Eigentuemer", "backend/mail_accounts.py",
     '        passwort = entschluesseln(k.get("pw_enc", ""), un)\n', '        passwort = entschluesseln(k.get("pw_enc", ""))\n'),
    ("Q10: SAP-Kachel ohne Eigentuemer", "backend/sap_accounts.py",
     '            unveraendert = entschluesseln(k[feld + "_enc"], un) == wert',
     '            unveraendert = entschluesseln(k[feld + "_enc"]) == wert'),
    ("Q10: Jira loeschen meldet nicht ab", "backend/jira_accounts.py",
     "    _speichern(alle)\n    _dlp_vergessen(norm_user(user))  # DLP: alte Werte abmelden (Befund Q10)\n    return True\n",
     "    _speichern(alle)\n    return True\n"),
    ("Q10: Vemas reicht Eigentuemer nicht an dlp", "backend/vemas_accounts.py",
     "        dlp.bekannt(klar, eigentuemer, bereich=_DLP_BEREICH)\n", "        dlp.bekannt(klar, bereich=_DLP_BEREICH)\n"),
    # ── Befund 5 (Review 2026-12-20): Abmelden je Bereich ──
    ("B5: vergessen ignoriert den Bereich", "backend/dlp.py",
     "        weg = [k for k in _bekannt if k[0] == e and (b is None or k[1] == b)]\n",
     "        weg = [k for k in _bekannt if k[0] == e]\n"),
    ("B5: vergessen_alle ignoriert den Bereich", "backend/dlp.py",
     "        weg = [k for k in _bekannt if k[0] and (b is None or k[1] == b)]\n",
     "        weg = [k for k in _bekannt if k[0]]\n"),
    ("B5: Bereich nicht im Schluessel (ein Wert, eine Zeile)", "backend/dlp.py",
     "    k = (e, norm_bereich(bereich), w)\n", '    k = (e, "", w)\n'),
    ("B5: Jira meldet ohne Bereich ab", "backend/jira_accounts.py",
     "            dlp.vergessen(eigentuemer, bereich=_DLP_BEREICH)\n", "            dlp.vergessen(eigentuemer)\n"),
    ("B5: SAP alle_entfernen ohne Bereich", "backend/sap_accounts.py",
     "            dlp.vergessen_alle_eigentuemer(bereich=_DLP_BEREICH)\n", "            dlp.vergessen_alle_eigentuemer()\n"),
    ("B5: Mail meldet ohne Bereich an", "backend/mail_accounts.py",
     "        dlp.bekannt(klar, eigentuemer, bereich=_DLP_BEREICH)\n", "        dlp.bekannt(klar, eigentuemer)\n"),
    ("B5: Confluence nennt einen fremden Bereich", "backend/confluence_accounts.py",
     '_DLP_BEREICH = "confluence"\n', '_DLP_BEREICH = "jira"\n'),
    # ── Befund Q13 (2026-12-14) ──
    ("Q13: keine Auszeichnung zwischen Stichwort und Trenner", "backend/anonym_regeln.py",
     r'''r"[\"'*_`~]{0,4}(?:[ \t]{1,3}\([^()\n]{1,24}\))?[\"'*_`~]{0,4}"''', r'''r"[\"']?"'''),
    ("Q13: kein Klammerzusatz", "backend/anonym_regeln.py",
     r"{0,4}(?:[ \t]{1,3}\([^()\n]{1,24}\))?[", r"{0,4}["),
    ("Q13: Tabellenstrich kein Trenner", "backend/anonym_regeln.py",
     r"(?P<t>[:=|]|", r"(?P<t>[:=]|"),
    ("Q13: englisch 'is' kein Trenner", "backend/anonym_regeln.py",
     r"|\bis\b|\blautet\b", r"|\blautet\b"),
    ("Q13: Aussage hinter 'ist' gilt als Wert", "backend/anonym_regeln.py",
     "        return any(not (c.isalpha() and c.islower()) for c in w)\n", "        return True\n"),
    ("Q13: Pipe gilt als Tabellenzelle", "backend/anonym_regeln.py",
     '        if i < 0 or text[i] != "|":\n            return False\n', ""),
    ("Q13: Spaltenueberschrift gilt als Wert", "backend/anonym_regeln.py",
     "        if nl >= 0 and _TABELLEN_TRENNZEILE.match(text, nl + 1):\n            return False\n", ""),
    ("Q13: mysql -p wird nicht gesucht", "backend/anonym_regeln.py",
     '    _Schalter("mysql", _SCHALTER_MYSQL_OPT, 200),\n', ""),
    ("Q13: jedes data: gilt als Daten", "backend/dlp.py",
     "        return bool(m) and _nur(_DATEN_RUMPF, s, m.end())\n", "        return True\n"),
    ("Q13: jedes IMAGE_BASE64: gilt als Daten", "backend/dlp.py",
     "        return bool(m) and m.end() < len(s) and _nur(_DATEN_RUMPF, s, m.end())\n", "        return True\n"),
    ("Q13: nur die ersten 4096 Zeichen geprueft", "backend/dlp.py",
     "    return ab < len(s) and _nur(_BASE64, s, ab) and _zeilen_wie_daten(s, ab)\n",
     "    return ab < len(s) and _nur(_BASE64, s[:_DATEN_PRUEFLAENGE], ab) and _zeilen_wie_daten(s, ab)\n"),
    ("Q13: jenseits der Tiefe ungeprueft", "backend/dlp.py",
     "            return MARKE, 1\n", "            return obj, 0\n"),
    ("Q13: dict-Schluessel ungeprueft", "backend/dlp.py",
     "            if isinstance(k, str):\n                k, m = _baum_text(k, z)\n",
     "            if False:\n                k, m = _baum_text(k, z)\n"),
    ("Q13: grosse Antwort ungeprueft durchgereicht", "backend/main.py",
     "    teile, menge, quelle = [], 0, response.body_iterator.__aiter__()\n    zu_gross = False\n",
     '    if int(response.headers.get("content-length") or 0) > _dlp_http.ANTWORT_MAX:\n        return response\n'
     "    teile, menge, quelle = [], 0, response.body_iterator.__aiter__()\n    zu_gross = False\n"),
    ("Q13: grosse Antwort nicht geschwaerzt", "backend/main.py",
     "                neu = await asyncio.to_thread(_dlp_http.antwort, roh, pfad, wer)\n",
     "                neu = None\n"),
    ("Q13: Ausnahme nur am gemeldeten Client-Typ", "backend/main.py",
     '        return (isinstance(data, dict) and data.get("type") == "desktop_command"\n',
     "        return (True\n"),
    ("Q13: desktop_command auch an Browser ausgenommen", "backend/main.py",
     '\n                and _ws_client_types.get(id(ws), "browser") in ("windows_desktop", "android"))\n',
     ")\n"),
    ("Q13: send_text am Desktop-Client ausgenommen", "backend/main.py",
     '            data = await _geschwaerzt(data)\n            return await roh_text(data)\n',
     '            if _ws_client_types.get(id(ws), "browser") not in ("windows_desktop", "android"):\n'
     '                data = await _geschwaerzt(data)\n            return await roh_text(data)\n'),
    ("Q13: Bildmarke mit freiem Text (Anonymisierer)", "backend/anonymisierer.py",
     r"IMAGE_BASE64:[\w./\\-]{0,255}\|", r"IMAGE_BASE64:[^|\n]{0,1024}\|"),
    ("Q13f: Unterstrich wieder Wortzeichen (vorn)", "backend/anonym_regeln.py",
     r'r"(?i)(?<![^\W_])(?:passwor[dt]', r'r"(?i)\b(?:passwor[dt]'),
    ("Q13f: Unterstrich wieder Wortzeichen (hinten)", "backend/anonym_regeln.py",
     r'r"private[_-]?key|pin|pgpassword|sshpass|smbpass)(?![^\W_])"', r'r"private[_-]?key|pin|pgpassword|sshpass|smbpass)\b"'),
    ("Q13f: Umgebungsvariablen ohne Trenner fehlen", "backend/anonym_regeln.py",
     r'r"private[_-]?key|pin|pgpassword|sshpass|smbpass)(?![^\W_])"', r'r"private[_-]?key|pin)(?![^\W_])"'),
    ("Q13f: Zahl in Bezeichner gilt als Geheimnis", "backend/anonym_regeln.py",
     '''            and m.group("w").strip("\\"'").isdigit()):\n        return False\n''', "            and False):\n        return False\n"),
    ("Q13f: Kopfzeilen-Spalte gilt als Wert der Folgezeile", "backend/anonym_regeln.py",
     '        if "\\n" in text[m.end("t"):m.start("w")]:\n            return False\n', ""),
    ("Q13f: Tabellenspalten werden nicht gelesen", "backend/anonym_regeln.py",
     "        for a, e in tabellen_werte(text):\n", "        for a, e in []:\n"),
    ("Q13f: Tabelle liest nur die erste Datenzeile", "backend/anonym_regeln.py",
     "            pos = d_e + 1\n", "            break\n"),
    ("Q13f: Tabelle liest jede Spalte", "backend/anonym_regeln.py",
     "            if _KOPF_STICHWORT.fullmatch(kopf):\n", "            if True:\n"),
    ("Q13f: Tabelle laeuft in den Fliesstext", "backend/anonym_regeln.py",
     '            if "|" not in text[pos:d_e]:\n                break\n', ""),
    ("Q13f: Token-Spalte erklaert Woerter -> geschwaerzt", "backend/anonym_regeln.py",
     "                if kopf.lower().startswith(\"token\"):\n", "                if False:\n"),
    ("Q13f: weitere Schalter nicht ausgewertet", "backend/anonym_regeln.py",
     "    for s in _SCHALTER:\n        e_liste", "    for s in _SCHALTER[:1]:\n        e_liste"),
    ("Q13f: ldapsearch -W gilt als Kennwort", "backend/anonym_regeln.py",
     '_SCHALTER_LDAP_OPT = re.compile(r"-(?<!', '_SCHALTER_LDAP_OPT = re.compile(r"(?i)-(?<!'),
    ("Q13f: ldapmodify -a gilt als Kennwort", "backend/anonym_regeln.py",
     '_SCHALTER_LDAP_OPT = re.compile(r"-(?<!\\S-)w', '_SCHALTER_LDAP_OPT = re.compile(r"-(?<!\\S-)[wa]'),
    # ── Befund 8 (2026-12-20): Event-Loop ──
    ("B8: Werte je Zeichenkette neu bestimmt", "backend/dlp.py",
     '        bereiche, n_server = _treffer(s, z["b"], z["erk"])\n',
     '        bereiche, n_server = _treffer(s, z["b"], _erkenner(z["b"]))\n'),
    ("B8: Muster nie gebaut (Suche je Wert)", "backend/dlp.py",
     "    if sum(len(w) for w in werte) <= MUSTER_MAX_ZEICHEN:\n", "    if False:\n"),
    ("B8: kuerzerer Wert gewinnt am selben Anfang", "backend/dlp.py",
     '        teile.append(r"(?![^\\W_])" if letztes.isalnum() else "")\n',
     '        teile.insert(0, r"(?![^\\W_])" if letztes.isalnum() else "")\n'),
    ("B8: Muster ohne Grenze hinten", "backend/dlp.py",
     '        teile.append(r"(?![^\\W_])" if letztes.isalnum() else "")\n', '        teile.append("")\n'),
    ("B8: Muster ohne Grenze vorn", "backend/dlp.py",
     '                alt.append(r"(?<![^\\W_])" + _baum_regex(_baum_bauen(vorn), ""))\n',
     '                alt.append(_baum_regex(_baum_bauen(vorn), ""))\n'),
    ("B8: ueberlappende Fundstellen fehlen", "backend/dlp.py",
     "        n += 1\n        pos = a + 1\n", "        n += 1\n        pos = e\n"),
    ("B8: Cache ohne Betrachter", "backend/dlp.py",
     '    schluessel = ("\\0ALLE" if betrachter is ALLE else betrachter, stand, settings)\n',
     "    schluessel = (stand, settings)\n"),
    ("B8: Anmeldung erneuert den Erkenner nicht", "backend/dlp.py",
     "        if k not in _bekannt:\n            _stand += 1\n", ""),
    ("B8: Abmelden erneuert den Erkenner nicht", "backend/dlp.py",
     "            _bekannt.pop(k, None)\n        _stand += 1\n    return len(weg)\n\n\ndef vergessen_alle",
     "            _bekannt.pop(k, None)\n    return len(weg)\n\n\ndef vergessen_alle"),
    ("B8: Schwelle wieder 8 MB", "backend/dlp.py",
     "ANTWORT_MAX = 64 * 1024\n", "ANTWORT_MAX = 8 * 1024 * 1024\n"),
    ("B8: Form-Vorfilter kennt nicht alle Sonderzeichen", "backend/dlp.py",
     '_FORM_SONDER_RE = re.compile("[" + re.escape("".join(sorted(_FORM_SONDER))) + "]")\n',
     '_FORM_SONDER_RE = re.compile("[#]")\n'),
    ("B8: Mindestlaenge zu gross (dlp)", "backend/dlp.py",
     '_MIN_TEXT = min(MIN_LAENGE, FORM_MIN, getattr(_regeln, "GEHEIMNIS_MIN_LAENGE", 0))\n',
     "_MIN_TEXT = 12\n"),
    # Mindestlaenge der Regeln zu GROSS ist im dlp wirkungslos (MIN_LAENGE deckelt) –
    # die Probe dazu steht in gegen_anonym_regeln_laufzeit.py
    # ── Befund 9: Zahl als Kennwort hinter einem Bezeichner ──
    ("B9: Ziffern-Ausnahme fuer jedes Stichwort", "backend/anonym_regeln.py",
     "text[m.start():m.start() + len(_ZAHL_ALS_MENGE)].lower() == _ZAHL_ALS_MENGE\n            and ", ""),
    # ── Befund 13: Server-Geheimnis im Echo ──
    ("B13: kein Vermerk", "backend/dlp.py",
     "    if not n_server or b is ALLE:\n        return\n", "    if True:\n        return\n"),
    ("B13: auch ALLE wird gemeldet", "backend/dlp.py",
     "    if not n_server or b is ALLE:\n", "    if not n_server:\n"),
    ("B13: ungedrosselt", "backend/dlp.py",
     '        if z["gemeldet"] is None or jetzt - z["gemeldet"] >= ORAKEL_FENSTER_S:\n', "        if True:\n"),
    ("B13: Haeufung nie", "backend/dlp.py",
     '        if z["ausgaben"] >= ORAKEL_HAEUFUNG and not z["eskaliert"]:\n', "        if False:\n"),
    ("B13: Haeufung sperrt (escalate=True)", "backend/dlp.py",
     "escalate=False, marke=", "escalate=True, marke="),
    ("B13: Admin wird als Verstoss gefuehrt", "backend/dlp.py",
     "    if eskalieren and admin is not True:\n", "    if eskalieren:\n"),
    ("B13: Admin-Merkmal immer False", "backend/dlp.py",
     "    admin = _ist_admin(wer) if wer else False\n", "    admin = False\n"),
    ("B13: Zaehler der unterdrueckten geht im neuen Fenster verloren", "backend/dlp.py",
     "            z.update(start=jetzt, ausgaben=0, treffer=0, eskaliert=False)\n",
     "            z.update(start=jetzt, ausgaben=0, treffer=0, eskaliert=False, unterdrueckt=0)\n"),
    ("B13: Baum zaehlt Server-Treffer nicht", "backend/dlp.py",
     '    z["server"] += n_server\n', ""),
    ("B13: HTTP-Antwort meldet nicht", "backend/dlp.py",
     '    _orakel_pruefen(b, "http:" + _pfad_kurz(pfad), z["server"])\n', ""),
    ("B13: Ausgangspruefung (enthaelt) meldet nicht", "backend/dlp.py",
     "    _orakel_pruefen(b, \"pruefung\", n_server)\n    return bool(bereiche)\n", "    return bool(bereiche)\n"),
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
    global PROBEN
    # Teillauf: venv/bin/python tests/gegen_dlp.py <Teil eines Probennamens> …
    if sys.argv[1:]:
        PROBEN = [p for p in PROBEN if any(a.lower() in p[0].lower() for a in sys.argv[1:])]
        if not PROBEN:
            print("ABBRUCH: keine Probe mit diesem Namen")
            return 2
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
