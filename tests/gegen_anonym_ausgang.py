#!/usr/bin/env python3
"""Gegenprobe: beissen test_anonym_ausgang.py, test_anonym_wissen.py,
test_anonymisierer_ui.js und test_chat_pdf_ui.js bei den Zusagen vom 2026-12-22
(E-Mail, Export, externe Modelle, abgeleitete Wissensdaten)?

DER ARBEITSBAUM WIRD NIE ANGEFASST – jede Probe laeuft in einer frischen Kopie
(Aufbau wie gegen_anonymisierer.py). Ein Absturz ohne Bilanz zaehlt nicht als Biss.
Parallel ``GEGEN_ANON_PARALLEL`` (4), Teillauf ``GEGEN_ANON_NUR=teil1,teil2``.

Exit 0 = alle Proben beissen, 1 = mindestens eine nicht, 2 = konnte nicht laufen
"""

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
from concurrent.futures import ThreadPoolExecutor  # noqa: E402
from pathlib import Path  # noqa: E402

HIER = Path(__file__).resolve().parent
ROOT = HIER.parent
PY = str(ROOT / "venv" / "bin" / "python") if (ROOT / "venv" / "bin" / "python").exists() else sys.executable
NODE = shutil.which("node")
JSDOM = ROOT / "node_modules" / "jsdom"

# (Name, Datei relativ zur Wurzel, alt, neu, Waechter)
PROBEN = [
    ("Kuerzel gelten als Person", "backend/anonymisierer.py",
     "    if roh and all(ist_kuerzel(w) for w in roh.split()):\n        return True\n", "", "aus"),
    ("ein Kuerzel genuegt fuer den ganzen Fund", "backend/anonymisierer.py",
     "roh and all(ist_kuerzel(w)", "roh and any(ist_kuerzel(w)", "aus"),
    ("jede Ziffer macht ein Kuerzel", "backend/anonymisierer.py",
     'return re.search(r"[^\\W\\d_]{4}|[a-zäöüß]{3}", w) is None', "return True", "aus"),
    ("Grossbuchstaben mit Selbstlaut als Kuerzel", "backend/anonymisierer.py",
     'and not set(w) & set("AEIOUYÄÖÜÀÁÂÈÉÊÍÎÓÔÚÛ"))', ")", "aus"),
    ("Ticketadresse gilt als Person", "backend/anonymisierer.py", " or _TICKETADRESSE_RE.fullmatch(roh)", "", "aus"),
    ("Kuerzel als Namensteil im Lauf", "backend/anonymisierer.py", " and not ist_kuerzel(teil):", ":", "aus"),
    ("Kuerzel als Namensteil am Ausgang", "backend/anonym_ausgang.py",
     "\n                            and not anonymisierer.ist_kuerzel(teil)):", "):", "aus"),
    ("Rollenwoerter gelten als Person", "backend/anonymisierer.py",
     "    if worte and all(w in _ROLLENWORTE for w in worte):\n        return True\n", "", "aus"),
    ("ein Rollenwort genuegt fuer den ganzen Fund", "backend/anonymisierer.py",
     "worte and all(w in _ROLLENWORTE", "worte and any(w in _ROLLENWORTE", "aus"),
    ("Text ohne Gegenpruefung", "backend/anonym_ausgang.py",
     "        await fehlgriffe_vergessen(t, await anonymisierer.funde(obj, t, streng))\n", "        pass\n", "aus"),
    ("Datei ohne Gegenpruefung", "backend/anonym_export.py",
     "        await anonym_ausgang.fehlgriffe_vergessen(self.tresor, {t: self.funde[t] for t in texte})\n", "", "aus"),
    ("Datei: verworfener Fund wird vorgemerkt", "backend/anonym_export.py",
     '                if f.art == "PERSON" and t[f.start:f.ende] in self.tresor.verworfen:\n                    continue\n',
     "", "aus"),
    ("Chat-PDF ohne Gegenpruefung", "backend/anonym_export.py",
     '            s.tresor.wahl = not z["gesperrt"]      # hier gibt es keinen Chat-Kanal\n', "", "aus"),
    ("Chat-PDF: Gegenpruefung auch bei Pflicht", "backend/anonym_export.py",
     's.tresor.wahl = not z["gesperrt"]', "s.tresor.wahl = True", "aus"),
    ("Jira ohne Gegenpruefung", "backend/wirkung.py",
     "_neu, arten = await anonym_ausgang.ersetzen(anonym_ausgang.AusgangsTresor(), teil)",
     "arten = await anonymisierer.pruefen(teil)", "aus"),
    ("Jira ersetzt den Fehlgriff doch", "backend/wirkung.py",
     "neu, _arten = await anonym_ausgang.ersetzen(anonym_ausgang.AusgangsTresor(), teil,",
     "neu, _arten = await anonym_ausgang.ersetzen(anonym_ausgang.AusgangsTresor(wahl=False), teil,", "aus"),
    ("Gegenpruefung auch bei Pflicht", "backend/anonym_ausgang.py",
     "return modus() == FRAGE if self.wahl is None else self.wahl", "return True", "aus"),
    ("Gegenpruefung ohne Zusatzstufe", "backend/anonym_ausgang.py",
     '    if not cfg.get("gliner"):\n        return\n', "", "aus"),
    ("Gegenpruefung trotz Luecke", "backend/anonym_ausgang.py", "    if probe.luecken:\n        return\n", "", "aus"),
    ("Presidio zaehlt in den Pruefsaetzen", "backend/anonym_ausgang.py", ", nur_zusatzstufe=True)", ")", "aus"),
    ("Speicher trennt die Pruefsaetze nicht", "backend/anonymisierer.py",
     ',\n             "nur_zusatz": bool(cfg.get("nur_zusatzstufe"))}', "}", "aus"),
    ("Schwelle gemerktes Wort hoeher", "backend/anonym_ausgang.py", "PRUEF_TREFFER = 4", "PRUEF_TREFFER = 5", "aus"),
    ("Schwelle gemerktes Wort niedriger", "backend/anonym_ausgang.py", "PRUEF_TREFFER = 4", "PRUEF_TREFFER = 3", "aus"),
    ("Schwelle mehrteilig hoeher", "backend/anonym_ausgang.py", "PRUEF_TREFFER_MEHRTEILIG = 3", "PRUEF_TREFFER_MEHRTEILIG = 4", "aus"),
    ("Schwelle mehrteilig niedriger", "backend/anonym_ausgang.py", "PRUEF_TREFFER_MEHRTEILIG = 3", "PRUEF_TREFFER_MEHRTEILIG = 2", "aus"),
    ("Schwelle im Text hoeher", "backend/anonym_ausgang.py", "PRUEF_TREFFER_IM_TEXT = 2", "PRUEF_TREFFER_IM_TEXT = 3", "aus"),
    ("Schwelle im Text niedriger", "backend/anonym_ausgang.py", "PRUEF_TREFFER_IM_TEXT = 2", "PRUEF_TREFFER_IM_TEXT = 1", "aus"),
    ("Funde in der Mail selbst ungeprueft", "backend/anonym_ausgang.py", "in t.gemerkt | direkt:", "in t.gemerkt:", "aus"),
    ("Gemerktes ungeprueft", "backend/anonym_ausgang.py", "in t.gemerkt | direkt:", "in direkt:", "aus"),
    ("Anrede davor zaehlt nicht", "backend/anonym_ausgang.py", "                belegt.add(wert)\n", "                pass\n", "aus"),
    ("bekannter Vorname zaehlt nicht", "backend/anonym_ausgang.py", "any(w in _VORNAMEN for w in worte) or ", "", "aus"),
    ("Anrede im Fund zaehlt nicht", "backend/anonym_ausgang.py", 'len(worte) > 1 and any(w in _ANREDEN or w in ("hr", "fr")',
     'False and any(w in _ANREDEN or w in ("hr", "fr")', "aus"),
    ("Spaltenkopf zaehlt nicht", "backend/anonym_ausgang.py",
     '\n                or (wert not in t.gemerkt and (wert, "PERSON") in t._vorgemerkt)):', "):", "aus"),
    ("ohne Obergrenze", "backend/anonym_ausgang.py", "sorted(noetig)[:PRUEF_WOERTER]", "sorted(noetig)", "aus"),
    ("Verworfenes bleibt vermerkt", "backend/anonym_ausgang.py", 'if art != "PERSON" or w not in werte]\n        self', "]\n        self", "aus"),
    ("verworfener Fund wird doch ersetzt", "backend/anonym_ausgang.py", "text[f.start:f.ende] not in self.verworfen", "True", "aus"),
    ("Frage auch ohne Anonymisiertes", "backend/anonym_export.py",
     "    if m == anonym_ausgang.FRAGE and not anonym_ausgang.etwas_verborgen():\n        return Hinweis(True)\n", "", "aus"),
    ("vorgeschrieben: ohne Verborgenes ungeprueft hinaus", "backend/anonym_export.py",
     "    if m == anonym_ausgang.FRAGE and not anonym", "    if not anonym", "aus"),
    ("E-Mail: Wahl auch ohne Anonymisiertes", "backend/wirkung.py",
     '    if modus == "frage" and not anonym_ausgang.etwas_verborgen(an):\n        return "aus", None\n', "", "aus"),
    ("E-Mail: Empfaenger zaehlt als Anonymisiertes", "backend/wirkung.py", "etwas_verborgen(an)", "etwas_verborgen()", "aus"),
    ("Jira: Wahl auch ohne Anonymisiertes", "backend/wirkung.py",
     "if kanal_cv.get() is not None and not anonym_ausgang.etwas_verborgen():", "if False:", "aus"),
    ("Jira ohne Oberflaeche: Klartext", "backend/wirkung.py",
     "if kanal_cv.get() is not None and not anonym_ausgang", "if not anonym_ausgang", "aus"),
    ("Entwurf: Frage auch ohne Anonymisiertes", "skills/email/main.py",
     'if modus == "frage" and not anonym_ausgang.etwas_verborgen(an):', "if False:", "aus"),
    ("Destillat: Fehlgriff im Prompt zaehlt", "backend/main.py", "                wert in text for wert, _art in", "                True for wert, _art in", "aus"),
    ("Destillat: Luecke gilt als nichts", "backend/main.py", "bool(_lf.tresor.luecken) or any(", "any(", "aus"),
    ("Confluence: Frage auch ohne Anonymisiertes", "backend/main.py",
     '\n            and body.get("verborgen") is not False):', "):", "aus"),
    ("Confluence: unbekannt gilt als nichts", "backend/main.py",
     'and body.get("verborgen") is not False):', 'and body.get("verborgen")):', "aus"),
    ("Chat-PDF: Meldung ignoriert", "backend/anonym_export.py",
     ' or (verborgen is False and not z["gesperrt"])', "", "aus"),
    ("Chat-PDF: Meldung hebt die Pflicht auf", "backend/anonym_export.py",
     '(verborgen is False and not z["gesperrt"])', "verborgen is False", "aus"),
    ("Chat-PDF: Meldung geht nicht hinaus", "frontend/js/anonym_rueckfrage.js",
     "verborgen: u.verborgen === false ? false : null", "verborgen: null", "ui"),
    ("Chat: Bericht setzt den Merker nicht", "frontend/js/chat.js",
     "_lastAnon = Number(msg.verborgen || 0) > 0 ||", "_lastAnon = false &&", "ui"),
    ("Chat: abgebrochener Lauf gilt als nichts", "frontend/js/chat.js",
     "if (fertig) entry.anon", "entry.anon", "ui"),
    ("Chat: eine saubere Antwort genuegt", "frontend/js/chat.js",
     "antworten.every(m => m.anon === false)", "antworten.some(m => m.anon === false)", "ui"),
    ("ausgefallene Erkennung gilt als nichts verborgen", "backend/anonym_ausgang.py",
     "lf is None or lf.tresor.luecken:", "lf is None:", "aus"),
    ("selbst Getipptes loest die Frage aus", "backend/anonym_ausgang.py",
     "or not behalten(wert, 0, len(wert), art)", "or True", "aus"),
    ("verborgenes Geheimnis zaehlt nicht", "backend/anonym_ausgang.py",
     "any(art == anonymisierer.GEHEIM or not behalten", "any(not behalten", "aus"),
    ("Formnamen gelten als Personen", "backend/anonym_export.py",
     ' and not (a == "name" and _formname(el.get(a)))', "", "aus"),
    ("Formnamen gar nicht geprueft", "backend/anonym_export.py",
     '(a == "name" and _formname(el.get(a)))', '(a == "name")', "aus"),
    ("Bibliotheksautor gilt als Person", "backend/anonym_export.py",
     '                  "steve canny",', '                 ', "aus"),
    ("Bearbeiter gar nicht geprueft", "backend/anonym_export.py",
     " and el.text.strip().casefold() in _KEINE_AUTOREN)]", ")]", "aus"),
    ("Wissensexport: KI-Fakten ungeschuetzt", "backend/main.py",
     "                    ex = await _aw.entwurf(ex)\n", "", "wis"),
    ("Anhang im Auftrag zaehlt nicht als eingelesen", "backend/agent.py",
     "    if _getippt_neben_anhang() is not None:\n        return True\n", "", "aus"),
    ("Anhangstext gilt als getippt", "backend/agent.py",
     'if neben is None else neben]', 'if True else neben]', "aus"),
    ("Vorspann 'Datei x liegt unter' unbekannt", "backend/agent.py",
     'r"^\\[(?:Angehängte Datei|', 'r"^\\[(?:Angehängte Datei:|', "aus"),
    ("Hauptlauf ohne das Getippte", "backend/main.py",
     'kanal="chat", getippt=_anon_getippt)), "Hauptlauf")', 'kanal="chat")), "Hauptlauf")', "aus"),
    ("Karte: unveraendert nicht mitgeschickt", "backend/wirkung.py",
     '                            "unveraendert": unveraendert}}\n', '                            "unveraendert": []}}\n', "aus"),
    ('extern_immer ab Werk aus', 'backend/anonymisierer.py',
     '    "extern_immer": True,\n',
     '    "extern_immer": False,\n', 'aus'),
    ('externes Modell haengt am Chat-Schalter', 'backend/anonymisierer.py',
     'erzwungen = cfg["extern_immer"] and extern\n',
     'erzwungen = False\n', 'aus'),
    ('Pflicht gilt am Ausgang nicht', 'backend/anonym_ausgang.py',
     '["pflicht"]:\n        return IMMER\n',
     '["pflicht"]:\n        return FRAGE\n', 'aus'),
    ('Lauf ohne Benutzer: Klartext', 'backend/anonym_ausgang.py',
     'else AUS\n        return IMMER\n',
     'else AUS\n        return AUS\n', 'aus'),
    ('Schalter aus fragt trotzdem', 'backend/anonym_ausgang.py',
     '    return FRAGE if an else AUS\n',
     '    return FRAGE\n', 'aus'),
    ('ohne Einlesung wird ersetzt', 'backend/anonym_ausgang.py',
     '        return lambda *_a: True\n',
     '        pass\n', 'aus'),
    ('Vorname im Auftrag gibt den ganzen Namen frei', 'backend/anonym_ausgang.py',
     'teile and any(teile <= q for q',
     'teile and any(teile & q for q', 'aus'),
    ('Unterschrift wird ersetzt', 'backend/anonym_ausgang.py',
     '    return len(zeilen) <= GRUSS_ZEILEN\n',
     '    return False\n', 'aus'),
    ('Anrede wird ersetzt', 'backend/anonym_ausgang.py',
     '    return not re.search(r"[!:;.?]|,.*,", zwischen)\n',
     '    return False\n', 'aus'),
    ('Vorwissen des Laufs fehlt am Ausgang', 'backend/anonym_ausgang.py',
     '            t.vormerken(wert, art)\n',
     '            pass\n', 'aus'),
    ('Unpruefbares geht als sauber durch', 'backend/anonym_export.py',
     '        return Ergebnis("unpruefbar", daten, grund="Prüfung fehlgeschlagen")\n',
     '        return Ergebnis("sauber", daten)\n', 'aus'),
    ('zurueckgehaltene Datei bleibt liegen', 'backend/anonym_export.py',
     '    if not aelter:\n        await asyncio.to_thread(_loeschen, pfad)\n    if wahl == "ausblenden":\n',
     '    if wahl == "ausblenden":\n', 'aus'),
    ('Geliefertes wird wieder angefasst', 'backend/anonym_export.py',
     '    if await asyncio.to_thread(documents.ausgegeben, pfad.name):\n        return Hinweis(True)\n',
     '', 'aus'),
    ('Geliefertes: spaetere Aenderung unbemerkt', 'backend/documents.py',
     'eintrag.get("ausgegeben") == stand\n\n\ndef register_upload',
     'bool(eintrag.get("ausgegeben"))\n\n\ndef register_upload', 'aus'),
    ('Aeltere Datei an Ort und Stelle', 'backend/anonym_export.py',
     '    return seit is None or pfad.stat().st_ctime + 0.05 < seit\n',
     '    return False\n', 'aus'),
    ('unpruefbarer Anhang geht hinaus', 'backend/anonym_export.py',
     '        if erg.status == "unpruefbar":\n            raise',
     '        if False:\n            raise', 'aus'),
    ('Name ueber mehrere Textstuecke', 'backend/anonym_export.py',
     '            if von < e and bis > a:\n',
     '            if von <= a and bis >= e:\n', 'aus'),
    ('RTF als Rohtext', 'backend/anonym_export.py',
     '    if endung == "rtf" or daten[:5] == b"{\\\\rtf":\n        return await _rtf(daten, s)\n', '', 'aus'),
    ('RTF: Autor nicht beachtet', 'backend/anonym_export.py',
     '        if autor:\n            s.autor(t)\n    await', '    await', 'aus'),
    ('RTF: Bild gilt als sauber', 'backend/anonym_export.py',
     '            if wort in _RTF_BILD:\n', '            if False:\n', 'aus'),
    ('Mail-Datei als Rohtext', 'backend/anonym_export.py',
     '    if endung in MAILDATEIEN:\n        return await _maildatei(daten, s, tiefe)\n', '', 'aus'),
    ('Mail-Datei: Leerzeile davor macht den Kopf zum Text', 'backend/anonym_export.py',
     'daten.lstrip(b"\\xef\\xbb\\xbf \\t\\r\\n")', 'daten', 'aus'),
    ('Mail-Kopf in Textdatei uebersehen', 'backend/anonym_export.py',
     '    if _KOPFZEILE_RE.match(daten) and _MAILKOPF_RE.search(daten[:65536]):\n', '    if False:\n', 'aus'),
    ('verdeckte Schreibweise geht durch', 'backend/anonym_export.py',
     '                if klar.count(klar[a:e]) > text.count(klar[a:e]):\n', '                if False:\n', 'aus'),
    ('HTML: nur doppelte Anfuehrungszeichen', 'backend/anonym_export.py',
     "            wert = next((w for w in m.groups()[2:] if w is not None), \"\")\n",
     "            wert = m.group(3) or ''\n", 'aus'),
    ('Skript: Escapes nicht aufgeloest', 'backend/anonym_export.py',
     '            klar = _js_lesen(m.group(g))\n', '            klar = m.group(g)\n', 'aus'),
    ('Skript: Kommentare uebergangen', 'backend/anonym_export.py',
     '                return fn(m.group(0))              # Kommentar, Muster\n', '                return m.group(0)\n', 'aus'),
    ('Skript: Anfuehrungszeichen im Muster verschiebt', 'backend/anonym_export.py',
     "    r'(?:(?<=[(,=:", "    r'(?:(?<=[\\x00])(?<=[(,=:", 'aus'),
    ('Skriptende: ganze Seite je Skript neu gelesen', 'backend/anonym_export.py',
     '            zu = _ROH_ENDE[r.group(1).lower()].search(text, pos)\n',
     '            text.lower()\n            zu = _ROH_ENDE[r.group(1).lower()].search(text, pos)\n', 'aus'),
    ('Excel: Blattname bleibt', 'backend/anonym_export.py',
     '    blaetter = _blattnamen([el.get("name") for el in blatt_el], s)\n', '    blaetter = {}\n', 'aus'),
    ('Excel: Bezuege zeigen ins Leere', 'backend/anonym_export.py',
     '_formel(el.text, blaetter, s.ersetzen)', '_formel(el.text, {}, s.ersetzen)', 'aus'),
    ('Excel: Text in Formeln bleibt', 'backend/anonym_export.py',
     '_formel(el.text, blaetter, s.ersetzen)', '_formel(el.text, blaetter, str)', 'aus'),
    ('Excel: Kopfzeile bleibt', 'backend/anonym_export.py',
     '            elif ort in _KOPFFUSS and el.text:\n', '            elif False:\n', 'aus'),
    ('Excel: Vorgabenamen umbenannt', 'backend/anonym_export.py',
     '                and not _BLATT_VORGABE.fullmatch(el.get("name"))]\n', '                ]\n', 'aus'),
    ('Kommentar-Autor bleibt', 'backend/anonym_export.py',
     '            if ort == "author" and el.text:\n', '            if False:\n', 'aus'),
    ('Aenderungsverfolgung: Autor bleibt', 'backend/anonym_export.py',
     '_AUTOR_ATTR = {"author", ', '_AUTOR_ATTR = {', 'aus'),
    ('Ersteller in Anmeldeform bleibt', 'backend/anonym_export.py',
     '_ANMELDEFORM.fullmatch(el.text.strip())', 'False', 'aus'),
    ('Muster laeuft quadratisch', 'backend/anonym_export.py',
     '|/\\*.*?(?:\\*/|\\Z)|', '|/\\*.*?\\*/|', 'aus'),
    ('ohne Chat: Dateien ungeprueft', 'backend/agent.py',
     'h = await _anon_export.ausliefern(docs_dir / cap, name, beginn)',
     'h = _anon_export.Hinweis(True)', 'aus'),
    ('ohne Chat: Beginn nicht mitgegeben (Original bleibt)', 'backend/agent.py',
     'ausliefern(docs_dir / cap, name, beginn)', 'ausliefern(docs_dir / cap, name)', 'aus'),
    ('ohne Chat: Link auf Zurueckgehaltenes bleibt', 'backend/agent.py',
     '                texte = [muster.sub("", t) for t in texte]\n', '                pass\n', 'aus'),
    ('ohne Chat: fremde Datei angefasst', 'backend/agent.py',
     '                    and not _documents.may_access(cap, self.actor_name())):\n                continue\n',
     '                    and False):\n                continue\n', 'aus'),
    ('Feldwerte gelten wieder als Person', 'backend/anonymisierer.py',
     '        if _ist_feldangabe(text, a, e):\n', '        if False:\n', 'aus'),
    ('Ticketnummer gilt wieder als Person', 'backend/anonymisierer.py',
     '    if _TICKETNUMMER_RE.fullmatch(roh) or _TICKETADRESSE_RE.fullmatch(roh):\n', '    if False:\n', 'aus'),
    ('Ticketnummer am Anfang verwirft den Namen dahinter', 'backend/anonymisierer.py',
     '_TICKETNUMMER_RE.fullmatch(roh)', '_TICKETNUMMER_RE.match(roh)', 'aus'),
    ('Link immer verworfen, auch als Nachname', 'backend/anonymisierer.py',
     '(wort == "link" and _BESCHRIFTUNG_RE.match(text, ende) is not None)', '(wort == "link")', 'aus'),
    ('Teilwort genuegt (Anna Middle verworfen)', 'backend/anonymisierer.py',
     '    return wort in _FELDWERTE or', '    return any(w in _FELDWERTE for w in wort.split()) or', 'aus'),
    ('Nachname als Hauptwort verworfen', 'backend/anonym_helfer.py',
     '            and not _ist_nachname(span[0].text))', '            and True)', 'aus'),
    ('Genitiv verworfen', 'backend/anonym_helfer.py',
     'or (w.endswith("s") and', 'or (False and', 'aus'),
    ('Chat-PDF: Schalter aus uebergangen', 'backend/anonym_export.py',
     'if not z["aktiv"] or not z["an"] or (verborgen',
     'if not z["aktiv"] or (verborgen', 'aus'),
    ('Chat-PDF: Getipptes nicht beachtet', 'backend/anonym_export.py',
     'set({"text": getippt, "verlauf": None})',
     'set({"text": "", "verlauf": None})', 'aus'),
    ('Chat-PDF: Pflicht nicht gemeldet', 'backend/anonym_export.py',
     '"modus": anonym_ausgang.IMMER if z["gesperrt"] else',
     '"modus": anonym_ausgang.FRAGE if z["gesperrt"] else', 'aus'),
    ('Merker _anonym vom Modell zaehlt', 'backend/wirkung.py',
     '    exec_args.pop("_anonym", None)      # setzt nur dieser Code, nie das Modell\n',
     '    pass\n', 'aus'),
    ('Wissen: Skill aus nicht beachtet', 'backend/anonym_wissen.py',
     '    if not aktiv():\n        return obj\n',
     '', 'wis'),
    ('Wissen: ohne Namenserkennung weiter', 'backend/anonym_wissen.py',
     'llm_nachpruefung=False, ziel_extern=lambda: True)',
     'llm_nachpruefung=False)', 'wis'),
    ('Wissen: einzelnes Hauptwort gilt als Name', 'backend/anonym_wissen.py',
     'if h.art == "PERSON" and not _plausibler_name(wert)',
     'if False and not _plausibler_name(wert)', 'wis'),
    ('Wissen: Funktionsadresse entfernt', 'backend/anonym_wissen.py',
     'if h.art == "EMAIL" and filter_',
     'if False and filter_', 'wis'),
    ('Wissen: Nachname allein bleibt', 'backend/anonym_wissen.py',
     '            vault.vormerken(wert, h.art)\n',
     '            pass\n', 'wis'),
    ('Wissen: Bereitschaft mit festem Text', 'backend/anonym_wissen.py',
     'secrets.token_hex(6)',
     '"x"', 'wis'),
    ('Wissen: Personen bleiben im Graphen', 'backend/anonym_wissen.py',
     'if e.get("typ") != "person" and n["name"]',
     'if n["name"]', 'wis'),
    ('Extraktor speichert Klartext', 'backend/web_extractor.py',
     '    pending = await anonym_wissen.entwurf(pending)\n',
     '    pass\n', 'wis'),
    ('Lernnotiz im Klartext', 'backend/learning.py',
     '        facts_text = await anonym_wissen.schuetzen(facts_text)\n',
     '        pass\n', 'wis'),
    ('Verdichtung ungeschuetzt', 'backend/knowledge_compactor.py',
     '            bestand = await anonym_wissen.schuetzen(bestand)\n',
     '            pass\n', 'wis'),
    ('Wiki-Seite ungeschuetzt', 'backend/wissensgraph_wiki.py',
     '    md = await anonym_wissen.schuetzen(md)\n',
     '', 'wis'),
    ('Karte: Klartext-Wahl trotz Pflicht', 'frontend/js/bestaetigung.js',
     'Object.keys(_ds).length && !_vorgeschrieben && !_nurUngeprueft',
     'Object.keys(_ds).length && !_nurUngeprueft', 'ui'),
    ('Karte: anonymisiert trotz unpruefbar', 'frontend/js/bestaetigung.js',
     '!_nurUngeprueft && !_ds.UNGEPRUEFT)',
     '!_nurUngeprueft)', 'ui'),
    ('PDF: ohne Auskunft trotzdem', 'frontend/js/anonym_rueckfrage.js',
     'if (!d || (status !== 200 && !d.modus)) return nein;',
     'if (!d || (status !== 200 && !d.modus)) return { ok: true, titel: u.titel };', 'ui'),
    ('PDF: Pflicht unmoeglich, trotzdem', 'frontend/js/anonym_rueckfrage.js',
     "if (d.modus === 'immer' && status !== 200) return nein;",
     "if (d.modus === 'immer' && status !== 200) return { ok: true };", 'ui'),
    ('PDF: mailto bleibt', 'frontend/js/anonym_rueckfrage.js',
     'wurzel.querySelectorAll(\'a[href^="mailto:" i],a[href^="tel:" i]\')',
     "wurzel.querySelectorAll('nichts')", 'ui'),
    ('PDF: Spaltenkopf fehlt', 'frontend/js/anonym_rueckfrage.js',
     "kopf = k.textContent || '';",
     "kopf = '';", 'ui'),
    ('PDF: abgelehnt, trotzdem Druck', 'frontend/js/chatlib.js',
     '            if (!ps || !ps.ok) {\n',
     '            if (!ps) {\n', 'pdf'),
    ('PDF: Export in chat.js ohne Pruefung', 'frontend/js/chat.js',
     "            rows: [row],\n            titel: (s && s.title) || (window.t ? window.t('chat.untitled') : 'Chat'),\n            userName: _currentUser || (window.t ? window.t('chatpdf.you') : 'Du'),\n            botName: window.jarvisMarke ? window.jarvisMarke() : 'Jarvis',\n            schuetzen: _pdfSchuetzen,\n",
     "            rows: [row],\n            titel: (s && s.title) || (window.t ? window.t('chat.untitled') : 'Chat'),\n            userName: _currentUser || (window.t ? window.t('chatpdf.you') : 'Du'),\n            botName: window.jarvisMarke ? window.jarvisMarke() : 'Jarvis',\n", 'pdf'),
]

WAECHTER = {"aus": "test_anonym_ausgang.py", "wis": "test_anonym_wissen.py",
            "ui": "test_anonymisierer_ui.js", "pdf": "test_chat_pdf_ui.js"}
KOPIEREN = ["backend", "frontend", "skills/anonymisierer", "skills/email", "tests/lib"] + [
    f"tests/{w}" for w in WAECHTER.values()]


def kopie_anlegen(ziel: Path) -> None:
    for rel in KOPIEREN:
        q = ROOT / rel
        z = ziel / rel
        z.parent.mkdir(parents=True, exist_ok=True)
        if q.is_dir():
            shutil.copytree(q, z, ignore=shutil.ignore_patterns("__pycache__", "vendor", "*.pyc"))
        else:
            shutil.copy2(q, z)


def lauf(wurzel: Path, art: str) -> tuple:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", JSDOM_PATH=str(JSDOM))
    w = wurzel / "tests" / WAECHTER[art]
    cmd = [NODE if w.suffix == ".js" else PY, str(w)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600, env=env, cwd=str(wurzel))
    # Bilanzzeile "<n> OK, <m> FAIL" schreiben alle vier.
    treffer = re.findall(r"\d+ OK, (\d+) FAIL", r.stdout)
    bilanz = bool(treffer)
    fails = int(treffer[-1]) if treffer else 0
    if wurzel.name == "basis" and r.returncode:     # sonst ist ein roter Basislauf nicht zu deuten
        print("\n".join(z for z in r.stdout.splitlines() if "FAIL" in z)[:2000] or r.stderr[-1500:])
    return r.returncode, bilanz, fails


def main() -> int:
    if NODE is None or not JSDOM.exists():
        print("ABBRUCH: node oder jsdom fehlt")
        return 2
    datei_fehlt = sorted({p[1] for p in PROBEN if not (ROOT / p[1]).is_file()})
    if datei_fehlt:
        print(f"ABBRUCH: Dateien der Proben fehlen: {datei_fehlt}")
        return 2
    with tempfile.TemporaryDirectory(prefix="gegen_anonym_ausgang_") as tmp:
        basis = Path(tmp) / "basis"
        kopie_anlegen(basis)
        for art in WAECHTER:
            rc, bil, fails = lauf(basis, art)
            if rc != 0 or not bil:
                print(f"ABBRUCH: Basislauf ({art}) nicht gruen (Exit {rc}, {fails} FAIL)")
                return 2
        print("Basislauf gruen.\n")
        nur = [x.strip().lower() for x in os.environ.get("GEGEN_ANON_NUR", "").split(",") if x.strip()]
        proben = [p for p in PROBEN if not nur or any(x in p[0].lower() for x in nur)]

        def probe(nr: int, name: str, rel: str, alt: str, neu: str, art: str) -> tuple:
            text = (basis / rel).read_text(encoding="utf-8")
            if text.count(alt) != 1:
                return False, f"  ???  {name} – Anker {text.count(alt)}x gefunden"
            wurzel = Path(tmp) / f"probe{nr}"
            shutil.copytree(basis, wurzel)
            try:
                (wurzel / rel).write_text(text.replace(alt, neu), encoding="utf-8")
                rc, bil, fails = lauf(wurzel, art)
            finally:
                shutil.rmtree(wurzel, ignore_errors=True)
            biss = rc == 1 and bil and fails >= 1
            return biss, (f"  {'OK  ' if biss else 'ZAHN'} {name:<52} Exit {rc}, {fails} FAIL"
                          + ("" if bil else " (ohne Bilanz)"))

        treffer = 0
        parallel = max(1, int(os.environ.get("GEGEN_ANON_PARALLEL", "4") or 1))
        with ThreadPoolExecutor(parallel) as pool:
            for biss, zeile in pool.map(lambda x: probe(x[0], *x[1]), enumerate(proben)):
                treffer += biss
                print(zeile, flush=True)
    print(f"\n{treffer}/{len(proben)} Proben beissen")
    return 0 if proben and treffer == len(proben) else 1


if __name__ == "__main__":
    sys.exit(main())
