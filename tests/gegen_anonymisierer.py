#!/usr/bin/env python3
"""Gegenprobe: beissen tests/test_anonymisierer.py und tests/test_anonymisierer_ui.js?

DER ARBEITSBAUM WIRD NIE ANGEFASST. Jede Probe laeuft in einer frischen KOPIE
der beteiligten Baeume (backend/, frontend/, skills/anonymisierer/, tests/lib/
und die beiden Waechter) in einem Wegwerf-Verzeichnis; die Waechter leiten ihre
Wurzel aus dem eigenen Pfad ab und pruefen damit die Kopie. So kann ein
abgebrochener Lauf keine Sabotage im Arbeitsbaum hinterlassen, und ein Deploy
waehrend des Laufs erwischt keine Probe (Register 2026-11-30).

Je Probe GENAU EINE Ersetzung an EINER Stelle (Anker muss genau einmal stehen,
sonst "???" und Exit 1). Erwartet wird Exit 1 (Befund) – ein Absturz zaehlt
nicht als Biss (Exit 2 oder fehlende Bilanz ist "ZAHN?").

Parallel (``GEGEN_ANON_PARALLEL``, Vorgabe 4), Teillauf
``GEGEN_ANON_NUR=teil1,teil2`` (Namensteile). Quelltexte kommen aus der Kopie vom
Start – waehrend des Laufs darf im Arbeitsbaum weitergearbeitet werden.

Exit 0 = alle Proben beissen, 1 = mindestens eine nicht, 2 = konnte nicht laufen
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
from concurrent.futures import ThreadPoolExecutor  # noqa: E402
from pathlib import Path  # noqa: E402

HIER = Path(__file__).resolve().parent
ROOT = HIER.parent
PY = str(ROOT / "venv" / "bin" / "python") if (ROOT / "venv" / "bin" / "python").exists() else sys.executable
NODE = shutil.which("node")
JSDOM = ROOT / "node_modules" / "jsdom"

# (Name, Datei relativ zur Wurzel, alt, neu, Waechter "py"|"js")
PROBEN = [
    ("Hauptwort gilt als Name", "backend/anonym_helfer.py",
     'span[0].pos_ == "NOUN"', 'span[0].pos_ == "?"', "py"),
    ("Mehrwort-Treffer faellt mit weg", "backend/anonym_helfer.py",
     'len(span) == 1 and span[0]', 'span[0]', "py"),
    ("Nachname, der auch Hauptwort ist, faellt weg", "backend/anonym_helfer.py",
     "not _ist_nachname(span[0].text)", "True", "py"),
    ("Regel Vorname + Nachname fehlt", "backend/anonym_regeln.py",
     '        for m in alle_treffer(_VOR_NACHNAME, text):\n            dazu(m, "PERSON")\n', "", "py"),
    ("Krankenhaus gilt als Nachname", "backend/anonym_regeln.py",
     'r"[ \\t\\xa0]{1,3}(?!" + _KEIN_NACHNAME + r")"', 'r"[ \\t\\xa0]{1,3}"', "py"),
    ("GLiNER: torch nicht auf die OpenMP-Grenze gesetzt", "backend/anonym_helfer.py",
     "        _torch_threads_begrenzen()\n", "", "py"),
    ("GLiNER: Grenze gelesen, aber nie angewandt", "backend/anonym_helfer.py",
     "    if torch.get_num_threads() > grenze:\n", "    if False:\n", "py"),
    ("IBAN-Pruefziffer immer gueltig", "backend/anonym_regeln.py",
     "    return int(zahl) % 97 == 1\n", "    return True\n", "py"),
    ("Geheimnis verliert gegen laengeren Treffer", "backend/anonym_regeln.py",
     "key=lambda t: (t.kategorie != \"geheimnis\", -(t.ende - t.start),",
     "key=lambda t: (False, -(t.ende - t.start),", "py"),
    ("Geheimnis geht in der Antwort zurueck", "backend/anonymisierer.py",
     "            if eintrag is None or eintrag[1] == GEHEIM:\n",
     "            if eintrag is None:\n", "py"),
    ("Werkzeugargumente werden mitgezaehlt", "backend/anonymisierer.py",
     "            if not werkzeug:\n                self.zurueck[name]",
     "            if True:\n                self.zurueck[name]", "py"),
    ("bekannte Werte nicht in anderen Texten ersetzt", "backend/anonymisierer.py",
     "        alle = regeln.bereinigen(list(treffer) + self._bekannte(text))\n",
     "        alle = regeln.bereinigen(list(treffer))\n", "py"),
    ("System-Prompt nicht maskiert", "backend/anonymisierer.py",
     "                    ba.arguments[\"system_prompt\"] = (await system_prompt_maskieren(sp, cfg, tresor)\n",
     "                    ba.arguments[\"system_prompt\"] = (sp\n", "py"),
    ("Werkzeugergebnisse nicht maskiert", "backend/anonymisierer.py",
     "    if fr is not None and getattr(fr, \"response\", None):\n",
     "    if False:\n", "py"),
    ("Pflicht schlaegt den Schalter nicht", "backend/anonymisierer.py",
     "    if cfg[\"pflicht\"]:\n        return {\"aktiv\": True, \"an\": True, \"gesperrt\": True}\n",
     "    if cfg[\"pflicht\"] and gewuenscht is None:\n        return {\"aktiv\": True, \"an\": True, \"gesperrt\": True}\n", "py"),
    ("Schalter aus wird ignoriert", "backend/anonymisierer.py",
     '    gewollt = lf.an if lf is not None else',
     '    gewollt = True if lf is not None else', "py"),
    ("Maskieren scheitert -> unmaskiert weiter (fail-open)", "backend/anonymisierer.py",
     "            raise AnonymFehler(\"Anonymisierung fehlgeschlagen",
     "            return await original(self, *args, **kwargs)\n            raise AnonymFehler(\"Anonymisierung fehlgeschlagen", "py"),
    ("Ausfall der Namenserkennung verschwiegen", "backend/anonymisierer.py",
     "            tresor.luecken.add(\"namen\")\n", "            pass\n", "py"),
    ("Geltung 'extern' ignoriert", "backend/anonymisierer.py",
     '    if gewollt and cfg["geltung"] == "extern" and not extern:\n',
     '    if False:\n', "py"),
    ("Ausfall: extern laeuft trotzdem weiter", "backend/anonymisierer.py",
     "                    raise AnonymFehler(NAMEN_FEHLEN) from e\n", "                    pass\n", "py"),
    ("Ausfall: Huelle nennt das Ziel nicht", "backend/anonymisierer.py",
     'dict(cfg, ziel_extern=functools.partial(ziel_extern, provider),\n',
     'dict(cfg,\n', "py"),
    ("Ausfall: unbekannter Standort gilt als intern", "backend/anonymisierer.py",
     "        return not llm_standort.ziel_intern(kennung, adresse)[0]\n    except Exception:  # noqa: BLE001\n        return True\n",
     "        return not llm_standort.ziel_intern(kennung, adresse)[0]\n    except Exception:  # noqa: BLE001\n        return False\n", "py"),
    ("Ausfall: Laufspeicher gilt extern als geprueft", "backend/anonymisierer.py",
     "        if h in tresor.cache and not (nachholen and h in tresor.ohne_namen):\n",
     "        if h in tresor.cache:\n", "py"),
    ("Ausfall: ungepruefte Texte nicht vermerkt", "backend/anonymisierer.py",
     "                tresor.ohne_namen.update(_schluessel(t) for t in neu)\n", "", "py"),
    ("Ausfall: Vermerk wird nie geloescht", "backend/anonymisierer.py",
     "                tresor.ohne_namen.difference_update(_schluessel(t) for t in neu)\n", "", "py"),
    ("Ausfall: fehlende Ergebnisse unbemerkt", "backend/anonymisierer.py",
     "                if len(treffer) != len(neu): ", "                if False: ", "py"),
    ("Ausfall: allgemeiner Satz statt Grund", "backend/anonymisierer.py",
     "        except AnonymFehler:\n            raise ", "        except ZeroDivisionError:\n            raise ", "py"),
    ("Agent deutet den Satz um", "backend/agent.py",
     "in (\"ExternGesperrt\", \"AnonymFehler\")", "in (\"ExternGesperrt\",)", "py"),
    ("Forensik im sensiblen Lauf abgelegt", "backend/anonym_forensik.py",
     "    if _sensibel() or not zuordnung:\n", "    if not zuordnung:\n", "py"),
    ("Forensik im Klartext", "backend/anonym_forensik.py",
     "        \"daten\": _fernet().encrypt(json.dumps(zuordnung, ensure_ascii=False).encode()).decode(),\n",
     "        \"daten\": json.dumps(zuordnung, ensure_ascii=False),\n", "py"),
    ("Jira-Karte ohne Datenschutz-Hinweis", "backend/wirkung.py",
     "        **({\"datenschutz\": {\"arten\": datenschutz or {},\n", "        **({\"x\": {\"arten\": datenschutz or {},\n", "py"),
    ("Klick 'ausgeblendet' wirkungslos", "backend/wirkung.py",
     "    eintrag.ausblenden = ausblenden is True\n", "", "py"),
    ("ohne Oberflaeche nicht ausgeblendet", "backend/wirkung.py",
     '            if datenschutz or modus == "immer":\n',
     '            if False:\n', "py"),
    # Ticket nicht frisch aus Jira gelesen (ECHT 2026-12-11)
    ("Ticket: Karte ohne Hinweis", "backend/wirkung.py",
     '        **({"tickets_ungelesen": tickets} if tickets else {}),\n', "", "py"),
    ("Ticket: jira_get_issue zaehlt nicht als gelesen", "backend/wirkung.py",
     '    if name == "jira_get_issue":\n', '    if name == "jira_get_issue_x":\n', "py"),
    ("Ticket: Gross-/Kleinschreibung des Schluessels", "backend/wirkung.py",
     'cur["gelesen"] |= _ticket_schluessel(str(a.get("key") or "").upper())',
     'cur["gelesen"] |= _ticket_schluessel(str(a.get("key") or ""))', "py"),
    ("Ticket: jedes Werkzeug zaehlt als Jira", "backend/wirkung.py",
     '    if not isinstance(cur, dict) or not str(name).startswith("jira_"):\n',
     '    if not isinstance(cur, dict):\n', "py"),
    ("Ticket: jeder Schluessel gilt als bekannt", "backend/wirkung.py",
     "    return sorted((genannt & bekannt) - set(cur.get(\"gelesen\") or ()))",
     "    return sorted(genannt - set(cur.get(\"gelesen\") or ()))", "py"),
    ("Ticket: Verlauf ignoriert", "backend/wirkung.py",
     "    bekannt = _jira_im_verlauf(verlauf) | set(cur.get(\"genannt\") or ())",
     "    bekannt = set(cur.get(\"genannt\") or ())", "py"),
    ("Ticket: Anhangnamen ignoriert", "backend/wirkung.py",
     '        teile += [str(x).replace("\\\\", "/").rsplit("/", 1)[-1] for x in anh]\n', "        pass\n", "py"),
    ("Ticket: Unterstrich bricht den Treffer", "backend/wirkung.py",
     '[1-9]\\d{0,6})(?![A-Za-z0-9])")', '[1-9]\\d{0,6})(?![A-Za-z0-9_])")', "py"),
    ("Ticket: auch fuer Jira-Kommentare", "backend/wirkung.py",
     '    if ANONYM_ZIELE.get(name) != "email":\n        return []\n    a = args or {}\n    teile',
     '    if not ANONYM_ZIELE.get(name):\n        return []\n    a = args or {}\n    teile', "py"),
    ("Ticket: Agent gibt den Verlauf nicht mit", "backend/agent.py",
     '                        verlauf=(_benutzer_eingabe_cv.get() or {}).get("verlauf"))',
     '                        )', "py"),
    ("Ticket: Agent merkt Jira-Aufrufe nicht", "backend/agent.py",
     "                    _wirkung.jira_merken(name, exec_args, result)\n", "", "py"),
    ("Ticket: Prompt-Regel fehlt", "backend/agent.py",
     '"\\n\\nTICKETINHALTE NUR FRISCH: ', '"\\n\\nTICKETS: ', "py"),
    ("Ticket: Karte zeigt den Hinweis nicht", "frontend/js/bestaetigung.js",
     "        if (_tick.length) {\n", "        if (false) {\n", "js"),
    # Geburtsdatum neben einem Namen (ECHT 2026-12-11)
    ("Datum: nie angewandt", "backend/anonymisierer.py",
     "        if self.datum_neben_namen and alle:\n", "        if False:\n", "py"),
    ("Datum: Kategorie Kontakt ignoriert", "backend/anonymisierer.py",
     '    tresor.datum_neben_namen = "kontakt" in kats\n', "    tresor.datum_neben_namen = True\n", "py"),
    ("Datum: Vault-Namen nehmen ihr Datum nicht mit", "backend/anonymisierer.py",
     "            daten = regeln.geburtsdatum_neben_namen(text, alle, ",
     "            daten = regeln.geburtsdatum_neben_namen(text, list(treffer), ", "py"),
    ("Datum: Altersgrenze fehlt", "backend/anonym_regeln.py",
     "        if j is None or not (jahr - ALTER_MAX <= j <= jahr - ALTER_MIN):\n",
     "        if j is None:\n", "py"),
    ("Datum: Woerter zwischen Name und Datum erlaubt", "backend/anonym_regeln.py",
     "_LUECKE_NACH.fullmatch(text[enden[i - 1]:a])", "_LUECKE_NACH.match(text[enden[i - 1]:a])", "py"),
    ("Datum: Abstand ungedeckelt", "backend/anonym_regeln.py",
     "        if i and a - enden[i - 1] <= NEBEN_MAX and ", "        if i and ", "py"),
    ("Datum: nur nach dem Namen", "backend/anonym_regeln.py",
     "        if k < len(starts) and starts[k] - e <= NEBEN_MAX",
     "        if False and k < len(starts) and starts[k] - e <= NEBEN_MAX", "py"),
    ("Datum: ungueltige Daten zaehlen", "backend/anonym_regeln.py",
     "    if not (1 <= t <= 31 and 1 <= mo <= 12):\n        return None\n", "", "py"),
    ("Datum: Teil einer laengeren Zahl", "backend/anonym_regeln.py",
     '(?P<it>\\d{2}))(?![\\d.\\-]?\\d)")', '(?P<it>\\d{2}))")', "py"),
    # E-Mail-Rueckfrage (ECHT 2026-12-11: Name + Datum ohne Rueckfrage an eine Gmail-Adresse)
    ("E-Mail: keine Rueckfrage (alt)", "backend/wirkung.py",
     '                "email_senden": "email", "email_antworten": "email",\n',
     '                "x_senden": "email", "x_antworten": "email",\n', "py"),
    ("E-Mail: Feldauswahl ignoriert (Adresse zaehlt mit)", "backend/wirkung.py",
     "    if felder is None:\n        return dict(args)\n", "    if True:\n        return dict(args)\n", "py"),
    ("E-Mail: Feldauswahl Tippfehler", "backend/wirkung.py",
     '    "email_senden": ("betreff", "text"),\n', '    "email_senden": ("betreff", "txt"),\n', "py"),
    ("E-Mail: Anonymisieren ueber alle Argumente", "backend/wirkung.py",
     '    teil = _anonym_teil(name, exec_args)\n    if not teil:\n        return {}\n',
     '    teil = dict(exec_args)\n    if not teil:\n        return {}\n', "py"),
    ("E-Mail: Rueckfrage per Vorgabe aus", "backend/anonymisierer.py",
     '    "email_rueckfrage": True,\n', '    "email_rueckfrage": False,\n', "py"),
    ("E-Mail: Schalter aus wirkungslos", "backend/anonymisierer.py",
     '    return bool(einstellungen().get(f"{ziel}_rueckfrage"))\n',
     '    return ziel == "email" or bool(einstellungen().get(f"{ziel}_rueckfrage"))\n', "py"),
    ("E-Mail: Weiterleitung nicht gemeldet", "backend/wirkung.py",
     '    return ["weitergeleitet"] if name == "email_weiterleiten" else []\n',
     '    return []\n', "py"),
    ("Karte: alter Knopftext", "frontend/js/i18n.js",
     "        'anon.ausgeblendet_ausfuehren': 'Anonymisiert ausführen',\n",
     "        'anon.ausgeblendet_ausfuehren': 'Ausgeblendet ausführen',\n", "js"),
    ("Admin: E-Mail-Schalter nicht verdrahtet", "frontend/js/anonymisierer_admin.js",
     "'anadm-email': 'email_rueckfrage',", "", "js"),
    ("Hauptlauf ohne Anonymisierer-Lauf", "backend/main.py",
     "        _hintergrund(_sensibel.uebergeben(_anon.mit_lauf(\n            _run_main_agent_and_notify(), _anon_wunsch(msg),",
     "        _hintergrund(_sensibel.uebergeben(_anon_x(\n            _run_main_agent_and_notify(), _anon_wunsch(msg),", "py"),
    ("Aufdecken ohne Freigabe-Code", "backend/main.py",
     "    res = await broker_client.call(\"broker.anonym_aufdecken\",",
     "    res = {\"ok\": True} or await broker_client.call(\"broker.x\",", "py"),
    ("Confluence ohne Rueckfrage", "backend/main.py",
     "    if (_anon.ziel_rueckfrage(\"confluence\") and _anon_wahl not in", "    if (False and _anon_wahl not in", "py"),
    ("Huellen vertauscht (Riegel innen)", "backend/llm.py",
     "            if _f is not None and not getattr(_f, \"__anonymisierer__\", False):\n                from backend import anonymisierer\n                _f = anonymisierer.umhuellen(_f)\n            if _f is not None and not getattr(_f, \"__sensibel_riegel__\", False):\n                _f = _riegel_umhuellen(_f)\n",
     "            if _f is not None and not getattr(_f, \"__sensibel_riegel__\", False):\n                _f = _riegel_umhuellen(_f)\n            if _f is not None and not getattr(_f, \"__anonymisierer__\", False):\n                from backend import anonymisierer\n                _f = anonymisierer.umhuellen(_f)\n", "py"),
    ("Broker-Op ohne Code-Pruefung", "backend/broker/meta.py",
     "        audit_key = f\"{op}:{eintrag}\"\n        fehler = _nachweis(args, by, op, audit_key, peer)\n",
     "        audit_key = f\"{op}:{eintrag}\"\n        fehler = None\n", "py"),
    ("Chat: Pflicht nicht beachtet", "frontend/js/anonym_chat.js",
     "        if (_zustand.pflicht) return true;\n", "", "js"),
    ("Chat: Werte als Markup", "frontend/js/anonym_chat.js",
     "                sp.textContent = t.wert;\n", "                sp.innerHTML = t.wert;\n", "js"),
    ("Karte: ausblenden nicht gesendet", "frontend/js/bestaetigung.js",
     "                if (erlaubt === true && ausblenden === true) paket.ausblenden = true;\n", "", "js"),
    ("Admin: Forensik-Schalter nicht gespeichert", "frontend/js/anonymisierer_admin.js",
     "'anadm-email': 'email_rueckfrage',\n        'anadm-forensik': 'forensik'\n",
     "'anadm-email': 'email_rueckfrage'\n", "js"),
    ("Admin: Schalter speichert nicht sofort", "frontend/js/anonymisierer_admin.js",
     "                if (el) el.addEventListener('change', function () { self.schalterSpeichern(el); });\n", "", "js"),
    ("Admin: Datenarten speichern nicht sofort", "frontend/js/anonymisierer_admin.js",
     "                cb.addEventListener('change', function () { self.schalterSpeichern(cb); });\n", "", "js"),
    ("Admin: Fehlschlag springt nicht zurueck", "frontend/js/anonymisierer_admin.js",
     "                el.checked = !wert;\n", "", "js"),
    ("Admin: Code nicht bereinigt", "frontend/js/anonymisierer_admin.js",
     "            code = String(code).replace(/\\D/g, '');\n", "", "js"),
    # P4 (2026-12-07): lineare Erkennungsmuster, Suche aus der Ereignisschleife
    ("Strasse: Wortzahl ungedeckelt", "backend/anonym_regeln.py",
     'r"(?:[\\s\\-]" + _STR_WORT + r"){0,4}"', 'r"(?:[\\s\\-]" + _STR_WORT + r")*"', "py"),
    ("E-Mail: Beginn an jedem Wortanfang", "backend/anonym_regeln.py",
     '_EMAIL = re.compile(r"(?<![\\w.%+\\-])[\\w.%+\\-]+@', '_EMAIL = re.compile(r"\\b[\\w.%+\\-]+@', "py"),
    ("E-Mail: nur ASCII vor dem @", "backend/anonym_regeln.py",
     '_EMAIL = re.compile(r"(?<![\\w.%+\\-])[\\w.%+\\-]+@', '_EMAIL = re.compile(r"(?<![\\w.%+\\-])[A-Za-z0-9._%+\\-]+@', "py"),
    ("Adresse mit Kennwort: Schema ungedeckelt", "backend/anonym_regeln.py",
     "[a-z][a-z0-9+.\\-]{0,31}://", "[a-z][a-z0-9+.\\-]*://", "py"),
    ("bereinigen vergleicht mit allen", "backend/anonym_regeln.py",
     "        i = bisect.bisect_right(anfaenge, t.start)\n",
     "        if any(t.start < b.ende and b.start < t.ende for b in belegt):\n            continue\n"
     "        i = bisect.bisect_right(anfaenge, t.start)\n", "py"),
    ("bereinigen prueft den rechten Nachbarn nicht", "backend/anonym_regeln.py",
     "        if i < len(belegt) and belegt[i].start < t.ende:\n", "        if False:\n", "py"),
    ("Regelsuche auf der Ereignisschleife", "backend/anonymisierer.py",
     "    funde = await asyncio.to_thread(lambda: {t: [] if nur_zusatz else regeln.finden(t, kats) for t in neu})\n",
     "    funde = {t: [] if nur_zusatz else regeln.finden(t, kats) for t in neu}\n", "py"),
    # P7 (2026-12-07): Bildvorsatz, Schluessel, Anhaenge bei Pflicht
    ("Bildmarke nur am Vorsatz", "backend/anonymisierer.py",
     "    return len(s) < MIN_LAENGE or ist_bildmarke(s)\n",
     '    return len(s) < MIN_LAENGE or s.startswith(("IMAGE_BASE64:", "data:image"))\n', "py"),
    ("Bildmarke ohne Kopfpruefung", "backend/anonymisierer.py",
     "    return kopf.startswith(_BILD_KOEPFE)\n", "    return True\n", "py"),
    ("Bildmarke mit Leerraum", "backend/anonymisierer.py",
     'r"(?P<b64>[A-Za-z0-9+/]{16,}={0,2})"', 'r"(?P<b64>[A-Za-z0-9+/][A-Za-z0-9+/=\\s\\S]{15,})"', "py"),
    ("Schluessel bleiben Klartext", "backend/anonymisierer.py",
     "{(_baum(k, fn) if isinstance(k, str) else k): _baum(v, fn)", "{k: _baum(v, fn)", "py"),
    ("Pflicht laesst Anhaenge durch", "backend/anonymisierer.py",
     "                if cfg.get(\"streng\"):\n                    inhalt = anhaenge_zurueckhalten(inhalt, tresor)\n", "", "py"),
    ("Anhang: jeder Typ gilt als Bild", "backend/anonymisierer.py",
     '    return mime.startswith("image/")\n', "    return True\n", "py"),
    ("Anhang: Luecke nicht gemeldet", "backend/anonymisierer.py",
     '                tresor.luecken.add("anhang")\n', "", "py"),
    # P12 (Mythos, 2026-12-07): Geheimnisse nie im Original in der Forensik.
    ("P12: Geheimnis im Original abgelegt", "backend/anonym_forensik.py",
     "    zuordnung = _ohne_geheimnisse(zuordnung)\n", "", "py"),
    ("P12: Aufdecken gibt Altbestand-Geheimnis heraus", "backend/anonym_forensik.py",
     "            return _ohne_geheimnisse(roh if isinstance(roh, dict) else {})\n",
     "            return roh\n", "py"),
    ("P12: Geheimnis-Art falsch benannt", "backend/anonym_forensik.py",
     'GEHEIM = "GEHEIMNIS"\n', 'GEHEIM = "GEHEIM"\n', "py"),
    # Erkennung ueber Laeufe gemerkt / GLiNER-Fenster (ECHT 2026-12-10).
    ("Speicher: nie gelesen", "backend/anonymisierer.py",
     "        gemerkt = _ERKANNT.get((abdruck, h)) if merken else None\n",
     "        gemerkt = None\n", "py"),
    ("Speicher: Ergebnis mit Luecke gemerkt", "backend/anonymisierer.py",
     "        if merken and not luecke:\n", "        if merken:\n", "py"),
    ("Speicher: auch im sensiblen Lauf", "backend/anonymisierer.py",
     "    merken = not _sensibel_aktiv()\n", "    merken = True\n", "py"),
    ("Speicher: Ausnahmen fehlen im Abdruck", "backend/anonymisierer.py",
     '             "ausnahmen": sorted(cfg.get("ausnahmen") or []),\n', "", "py"),
    ("Speicher: keine Obergrenze", "backend/anonymisierer.py",
     "            while len(_ERKANNT) > ERKANNT_MAX:\n", "            while False:\n", "py"),
    ("Speicher: Treffer frischt nicht auf", "backend/anonymisierer.py",
     "            _ERKANNT.move_to_end((abdruck, h))\n            stapel[h] = gemerkt\n",
     "            stapel[h] = gemerkt\n", "py"),
    ("Speicher: Werte veraenderlich", "backend/anonymisierer.py",
     "                stapel[h] = tuple(stapel[h])\n", "", "py"),
    # Bildet den alten Fehler GENAU nach: nur beim Leeren gehen die schon bekannten
    # Texte des Stapels verloren (eine Probe auf update() traefe auch den Speicherweg).
    ("Laufspeicher leert sich mitten im Stapel (alt)", "backend/anonymisierer.py",
     "        tresor.cache.clear()\n    tresor.cache.update(stapel)\n",
     "        tresor.cache.clear()\n        stapel = {_schluessel(t): stapel[_schluessel(t)] for t in neu}\n"
     "    tresor.cache.update(stapel)\n", "py"),
    ("Ersetzen ohne Ergebnis laesst Klartext durch", "backend/anonymisierer.py",
     "        return tresor.maskieren(s, tresor.cache[_schluessel(s)])\n",
     "        return tresor.maskieren(s, tresor.cache.get(_schluessel(s), []))\n", "py"),
    ("GLiNER: Buendel in falscher Reihenfolge", "backend/anonym_helfer.py",
     "zip(kurz, antwort, strict=True)", "zip(kurz[::-1], antwort, strict=True)", "py"),
    ("GLiNER: auch lange Stuecke im Buendel", "backend/anonym_helfer.py",
     "if len(s) <= GLINER_BUENDEL_ZEICHEN]", "]", "py"),
    ("GLiNER: gar kein Buendel", "backend/anonym_helfer.py", "    if len(kurz) > 1:\n", "    if False:\n", "py"),
    ("GLiNER: wieder 20.000-Zeichen-Stuecke", "backend/anonym_helfer.py",
     "               for versatz, stueck in gliner_fenster(text, groesse)]\n",
     "               for versatz, stueck in _stuecke(text)]\n", "py"),
    ("GLiNER: Modellgrenze ignoriert", "backend/anonym_helfer.py",
     "    groesse = _gliner_fenstergroesse()\n", "    groesse = GLINER_FENSTER\n", "py"),
    ("GLiNER: doppelte Funde aus der Ueberlappung", "backend/anonym_helfer.py",
     "                if schl in gesehen:      # derselbe Fund aus zwei Fenstern\n",
     "                if False:\n", "py"),
    ("GLiNER: Fenster ohne Ueberlappung", "backend/anonym_helfer.py",
     "        i = ende - ueberlapp\n", "        i = ende\n", "py"),
    # Fester Prompt-Anfang nur per Regeln (ECHT 2026-12-10).
    ("Fest: Namenserkennung laeuft trotzdem", "backend/anonymisierer.py",
     "    mit_namen = \"person\" in kats and cfg.get(\"namen_erkennung\", True) is not False\n",
     "    mit_namen = \"person\" in kats\n", "py"),
    ("Fest: Anfang nicht auf Gleichheit geprueft", "backend/anonymisierer.py",
     "    if not fest or not sp.startswith(fest):\n", "    if not fest:\n", "py"),
    ("Fest: vor dem Rest maskiert (Vault leer)", "backend/anonymisierer.py",
     "    rest = await maskieren_baum(rest, cfg, tresor) if rest else \"\"\n"
     "    kopf = await maskieren_baum(fest, dict(cfg, namen_erkennung=False), tresor)\n",
     "    kopf = await maskieren_baum(fest, dict(cfg, namen_erkennung=False), tresor)\n"
     "    rest = await maskieren_baum(rest, cfg, tresor) if rest else \"\"\n", "py"),
    ("Fest: Speicher trennt 'nur Regeln' nicht", "backend/anonymisierer.py",
     ',\n             "namen": cfg.get("namen_erkennung", True) is not False,', ",", "py"),
    ("Fest: Huelle umgeht die Trennung", "backend/anonymisierer.py",
     "(await system_prompt_maskieren(sp, cfg, tresor)", "(await maskieren_baum(sp, cfg, tresor)", "py"),
    ("Fest: Agent meldet den Anfang im Chat-Weg nicht", "backend/agent.py",
     "        _anon_vertraut(system_prompt)\n        memory_context = load_selective_memory(task_text, username=username, sitzung=_gd_sitzung)\n",
     "        memory_context = load_selective_memory(task_text, username=username, sitzung=_gd_sitzung)\n", "py"),
]

KOPIEREN = ["backend", "frontend", "skills/anonymisierer", "skills/email/main.py", "tests/lib",
            "tests/test_anonymisierer.py", "tests/test_anonymisierer_ui.js"]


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
    if art == "py":
        cmd = [PY, str(wurzel / "tests" / "test_anonymisierer.py")]
    else:
        cmd = [NODE, str(wurzel / "tests" / "test_anonymisierer_ui.js")]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600, env=env, cwd=str(wurzel))
    bilanz = "Ergebnis:" in r.stdout
    fails = r.stdout.count("\n  FAIL ")
    return r.returncode, bilanz, fails


def main() -> int:
    if NODE is None or not JSDOM.exists():
        print("ABBRUCH: node oder jsdom fehlt")
        return 2
    datei_fehlt = sorted({p[1] for p in PROBEN if not (ROOT / p[1]).is_file()})
    if datei_fehlt:
        print(f"ABBRUCH: Dateien der Proben fehlen: {datei_fehlt}")
        return 2
    with tempfile.TemporaryDirectory(prefix="gegen_anonymisierer_") as tmp:
        basis = Path(tmp) / "basis"
        kopie_anlegen(basis)
        for art in ("py", "js"):
            rc, bil, fails = lauf(basis, art)
            if rc != 0 or not bil:
                print(f"ABBRUCH: Basislauf ({art}) nicht gruen (Exit {rc}, {fails} FAIL)")
                return 2
        print("Basislauf gruen (py + js).\n")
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
