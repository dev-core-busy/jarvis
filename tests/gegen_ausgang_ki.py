#!/usr/bin/env python3
"""Gegenprobe zu test_ausgang_ki.py: beisst der Waechter?

Jede Verfaelschung trifft eine KOPIE von backend/ausgang_ki.py,
backend/broker/ausgang.py oder deploy/security/ausgang.sh; der Waechter laeuft
gegen die Kopie (JARVIS_AUSGANG_KI_PRUEFLING / JARVIS_AUSGANG_BROKER_PRUEFLING /
JARVIS_AUSGANG_PRUEFLING) und muss mit Exit 1 rot werden. Die Repo-Dateien
werden nie angefasst. Vorher muss der Basislauf gruen sein.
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
KI = REPO / "backend" / "ausgang_ki.py"
BROKER = REPO / "backend" / "broker" / "ausgang.py"
SKRIPT = REPO / "deploy" / "security" / "ausgang.sh"
WAECHTER = REPO / "tests" / "test_ausgang_ki.py"
VARIABLE = {KI: "JARVIS_AUSGANG_KI_PRUEFLING", BROKER: "JARVIS_AUSGANG_BROKER_PRUEFLING",
            SKRIPT: "JARVIS_AUSGANG_PRUEFLING"}

# (Datei, Name, alt, neu)
VERFAELSCHUNGEN = [
    (SKRIPT, "Freigaben ohne Zaehler",
     'if [[ "$wort" == "erlaube" ]]; then urteil="counter accept"', 'if [[ "$wort" == "erlaube" ]]; then urteil="accept"'),
    (SKRIPT, "Kommentar ohne Zeile", '        notiz="$benutzer z$nr"\n', '        notiz="$benutzer"\n'),
    (BROKER, "Zaehler ohne Zeilenmarke mitgezaehlt",
     '        if not m:\n            continue\n        z = next(', '        if not m:\n            m = re.search(r"(\\d)", "z0")\n        z = next('),
    (BROKER, "letzte Regel einer Zeile ueberschreibt statt zu summieren",
     'e["verbindungen"] += int(z.get("packets") or 0)', 'e["verbindungen"] = int(z.get("packets") or 0)'),
    (BROKER, "Zuordnung auch bei geaenderter Konfiguration",
     "        passt = ABLAGE.stat().st_mtime >= KONF.stat().st_mtime\n", "        passt = True\n"),
    (KI, "eine 0 gilt sofort als Beleg (ohne Mindestdauer)",
     "    if n == 0 and laufzeit_stunden(st, jetzt) < MIN_STUNDEN_UNGENUTZT:\n        return None\n", ""),
    (KI, "genutzte Zeile verengen nur mittel",
     "        if genutzt:\n            stufe = 2\n",
     "        if genutzt:\n            stufe = 2 if (aktion == \"entfernen\" or not _enger_gleiches(neu, alt)) else 1\n"),
    (KI, "Selbstersetzung bleibt als verworfener Vorschlag",
     "            continue    # keine Aenderung", "            pass    # keine Aenderung"),
    (KI, "Notizen gehen nicht ans Modell", '                    z["notiz"] = notiz[f.get("zeile")]\n',
     '                    pass\n'),
    (KI, "Leerzeile trennt Notizblock nicht", "            block = []\n            continue\n        if roh.startswith", "            continue\n        if roh.startswith"),
    (KI, "Begruendung ungekuerzt", '        grund = _kurz(v.get("grund"), MAX_GRUND)', '        grund = str(v.get("grund") or "")'),
    (KI, "Denken bleibt an", "        provider.denken_aus = True\n", "        pass\n"),
    (KI, "Grund der unbrauchbaren Antwort fehlt",
     '        erg["ki_detail"] = _llm.scrub_secrets(str(ex))[:200]\n', ''),
    (KI, "unbekannte Nutzung gilt als 0",
     '    if not st.get("zaehler_zur_konf"):\n        return None\n    e = (st.get("nutzung") or {}).get(str(zeile))\n'
     '    return int(e.get("verbindungen") or 0) if isinstance(e, dict) else None\n',
     '    e = (st.get("nutzung") or {}).get(str(zeile))\n    return int(e.get("verbindungen") or 0) if isinstance(e, dict) else 0\n'),
    (KI, "Risiko des Modells gilt allein",
     'e["risiko"] = max(rechnung, vom_modell, key=RISIKEN.index)', 'e["risiko"] = vom_modell'),
    (KI, "Rechnung ueberstimmt das hoehere Risiko des Modells",
     'e["risiko"] = max(rechnung, vom_modell, key=RISIKEN.index)', 'e["risiko"] = rechnung'),
    (KI, "Blockade zur Freigabe gilt als Verengung",
     '    if neu is None or neu["wort"] != alt["wort"]:\n        return False\n', '    if neu is None:\n        return False\n'),
    (KI, "neue Freigabe ohne Risikoaufschlag",
     '    if neu is not None and neu["wort"] == "erlaube" and _weiter(', '    if False and _weiter('),
    (KI, "zwei Vorschlaege fuer eine Zeile",
     '            if zeile in belegt:\n                e["fehler"] = "zeile_doppelt"\n                continue\n', ''),
    (KI, "vorhandene Zeile noch einmal",
     '            if neu["text"] in vorhanden:\n                e["fehler"] = "schon_vorhanden"\n                continue\n', ''),
    (KI, "verworfene Vorschlaege landen im Text",
     '        if not v.get("gueltig"):\n            continue\n        if v["aktion"] == "entfernen":',
     '        if v["aktion"] == "entfernen":'),
    (KI, "neue Freigaben ans Dateiende (hinter die Blockaden)",
     '        if i == letzte_freigabe and ende:', '        if i == len(zeilen) and ende:'),
    (KI, "ein kaputtes Objekt verwirft die Antwort",
     '        except ValueError:\n            continue\n        if isinstance(v, dict) and v.get("aktion") in AKTIONEN:',
     '        except ValueError:\n            break\n        if isinstance(v, dict) and v.get("aktion") in AKTIONEN:'),
    (KI, "Nachgedachtes zaehlt mit", '    roh = re.sub(r"(?s)<think>.*?</think>", "", roh or "")\n', '    roh = roh or ""\n'),
    (KI, "Modell ausserhalb des sensiblen Laufs", "        with sensibel.scope():\n", "        with sensibel.scope(False):\n"),
    (KI, "neue Zeilen nicht einzeln geprueft",
     '        if v["gueltig"] and v["neu"]:\n            ok, meldung = await _pruefen(', '        if False:\n            ok, meldung = await _pruefen('),
    (KI, "Ganzes nicht geprueft",
     '        ok, meldung = await _pruefen(neu_text, user)\n', '        ok, meldung = True, ""\n'),
    (KI, "Marke im Auftrag passt nicht zum Datenblock",
     'system_prompt=_AUFTRAG.format(kennung=kennung,', 'system_prompt=_AUFTRAG.format(kennung="feste",'),
    (KI, "Fehlertext mit Geheimnis",
     'erg["ki_detail"] = _llm.scrub_secrets("%s: %s" % (type(ex).__name__, ex))[:200]',
     'erg["ki_detail"] = ("%s: %s" % (type(ex).__name__, ex))[:200]'),
    (KI, "ohne internes Modell gehen die Befunde verloren",
     '        erg["ki_fehler"] = "kein_internes_modell"\n        return erg\n',
     '        return {"ok": True, "ki_fehler": "kein_internes_modell"}\n'),
    (KI, "Teilauswahl nimmt verworfene Vorschlaege",
     '    teil = [v for v in vorschlaege if v.get("gueltig") and v.get("nr") in gewaehlt]',
     '    teil = [v for v in vorschlaege if v.get("nr") in gewaehlt]'),
    (KI, "Teilauswahl nimmt Text und Kommazahlen",
     '    gewaehlt = {n for n in (nummern if isinstance(nummern, list) else []) if type(n) is int}',
     '    gewaehlt = {int(n) for n in (nummern if isinstance(nummern, list) else [])}'),
    (KI, "Teilauswahl ungeprueft",
     '    ok, meldung = await _pruefen(text_neu, user)\n', '    ok, meldung = True, ""\n'),
    (KI, "Teilauswahl aus der Analyse eines anderen Benutzers",
     '    eintrag = _LETZTE.get(user)\n', '    eintrag = next(iter(_LETZTE.values()), None)\n'),
    (KI, "Teilauswahl ohne Frist",
     '    if not eintrag or time.time() - eintrag[0] > AUSWAHL_FRIST:', '    if not eintrag:'),
    (KI, "Teilauswahl nimmt alle gueltigen",
     '    text_neu = text_bauen(basis, teil)\n', '    text_neu = text_bauen(basis, vorschlaege)\n'),
    (KI, "Analyse speichert selbst",
     '{"aktion": "pruefen", "by": user, "text": text}', '{"aktion": "speichern", "by": user, "text": text}'),
    # Befund Q14: /0 wie "*", Vorauswahl nur ohne Oeffnen
    (KI, "Netz kuerzer als /8 nicht wie *", "    return n is not None and n.prefixlen < ALLES_UNTER\n",
     "    return False\n"),
    (KI, "Grenze zu weit (/8 wie *)", "ALLES_UNTER = 8\n", "ALLES_UNTER = 9\n"),
    # Befund Review N2: Python liest Adressen in derselben Grammatik wie das Skript
    (KI, "Python ohne strenge Grammatik (ipaddress liest /00 als /0)",
     "    if not _ADRESSE.fullmatch(str(ziel)):\n        return None\n", ""),
    (KI, "Python nimmt Praefix mit fuehrender Null", "(?:/(?:0|[1-9][0-9]?))?", "(?:/[0-9]{{1,2}})?"),
    (KI, "ungueltige Adresse nicht fail-closed wie *", 'if ziel == "*" or _adresse_ungueltig(ziel):', 'if ziel == "*":'),
    (SKRIPT, "Skript nimmt Oktett mit fuehrender Null", "OKTETT='(0|[1-9][0-9]{0,2})'", "OKTETT='([0-9]{1,3})'"),
    (SKRIPT, "Skript nimmt Praefix mit fuehrender Null", "(/(0|[1-9][0-9]?))?", "(/([0-9]{1,2}))?"),
    (KI, "breite() ohne /0", "        if _wie_alle(z):\n            ziel = 3", '        if z == "*":\n            ziel = 3'),
    (KI, "Befund ziel_alle nur fuer *", "            if any(_wie_alle(z) for z in ziele):\n",
     '            if "*" in ziele:\n'),
    (KI, "/0 auch als breites Netz gemeldet", "netz.prefixlen < 24 and not _wie_alle(z):", 'netz.prefixlen < 24 and z != "*":'),
    (KI, "oeffnet immer falsch", '        e["oeffnet"] = bool(neu is not None', '        e["oeffnet"] = False and bool(neu is not None'),
    (KI, "oeffnet auch fuer Blockaden", 'and neu["wort"] == "erlaube"\n                            and _weiter(', 'and _weiter('),
]


def lauf(env_extra):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **env_extra)
    p = subprocess.run([sys.executable, str(WAECHTER)], capture_output=True, text=True, timeout=600, env=env)
    return p.returncode, p.stdout


def main():
    for f in (KI, BROKER, SKRIPT, WAECHTER):
        if not f.is_file():
            print(f"ABBRUCH: {f} fehlt")
            return 2
    rc, aus = lauf({})
    if rc != 0:
        print(f"ABBRUCH: Basislauf nicht gruen (rc={rc})\n{aus[-800:]}")
        return 2
    print("Basislauf gruen.")
    nicht = 0
    with tempfile.TemporaryDirectory() as d:
        for datei, name, alt, neu in VERFAELSCHUNGEN:
            text = datei.read_text()
            if text.count(alt) != 1:
                print(f"  ABBRUCH: Stelle fuer '{name}' nicht eindeutig ({text.count(alt)}x)")
                return 2
            # Name der Kopie wie das Original: der Waechter laedt sie ueber den Pfad
            kopie = Path(d) / datei.name
            kopie.write_text(text.replace(alt, neu))
            rc, aus = lauf({VARIABLE[datei]: str(kopie)})
            if rc == 1 and "  FAIL " in aus:   # Absturz endet auch mit 1, misst aber nichts
                print(f"  ✓ {name}: erkannt ({aus.count('  FAIL ')} FAIL)")
            else:
                nicht += 1
                print(f"  ✗ {name}: NICHT erkannt (rc={rc})" + (f"\n{aus[-400:]}" if rc not in (0, 1) else ""))
    print(f"\n{len(VERFAELSCHUNGEN) - nicht}/{len(VERFAELSCHUNGEN)} erkannt")
    return 1 if nicht else 0


if __name__ == "__main__":
    sys.exit(main())
