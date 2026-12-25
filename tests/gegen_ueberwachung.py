#!/usr/bin/env python3
"""Gegenprobe zu tests/test_ueberwachung.py, tests/test_ueberwachung_ui.js und
dem SSH-Posten am Zahnrad (tests/test_gear_badge.py, tests/test_gear_badge_ui.js).

Jede Probe sabotiert eine KOPIE von backend/ueberwachung.py,
deploy/security/system_haertung.sh, backend/main.py oder frontend/js/sysload.js
in einem Wegwerf-Verzeichnis und laesst beide Waechter gegen diese Kopien
laufen (JARVIS_UEBERW_PRUEFLING, JARVIS_HAERTUNG_PRUEFLING,
JARVIS_MAIN_PRUEFLING, JARVIS_SYSLOAD_PRUEFLING). Die Repo-Dateien werden nie
angefasst.

Erwartet je Probe: mindestens ein Waechter Exit 1 mit FAIL und keiner Exit 2.
Vorab muss der Basislauf gegen die unveraenderten Kopien gruen sein.

Exit 0 = alle Proben beissen, 1 = mindestens eine stumm, 2 = konnte nicht laufen.
"""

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

REPO = Path(__file__).resolve().parent.parent
QUELLEN = {
    "ue": REPO / "backend" / "ueberwachung.py",
    "sh": REPO / "deploy" / "security" / "system_haertung.sh",
    "main": REPO / "backend" / "main.py",
    "js": REPO / "frontend" / "js" / "sysload.js",
    "sbtn": REPO / "frontend" / "js" / "settings_btn.js",
}
PY = REPO / "tests" / "test_ueberwachung.py"
JS = REPO / "tests" / "test_ueberwachung_ui.js"
GEAR_PY = REPO / "tests" / "test_gear_badge.py"
GEAR_JS = REPO / "tests" / "test_gear_badge_ui.js"

# (Name, Datei, alt, neu, erwartete Trefferzahl von 'alt')
PROBEN = [
    # ── Auswertung ──
    # Einheiten von systemd-run (ECHT 14.12.2026, SentinelOne-Selbstneustart)
    ("Einheit: neuer Name des Agenten unbekannt", "ue", 'r"sentinel-agent-task-[0-9a-f]{8}', 'r"sentinel-aufgabe-[0-9a-f]{8}', 1),
    ("Einheit: jeder Name mit dem Praefix zaehlt", "ue", "[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", ".*", 1),
    ("Einheit: abgewiesener Versuch gilt als Neustart", "ue",
     'and 0 < e.get("gestartet", 0) < agent.get("aktiv_seit", 0))', ")", 1),
    ("Einheit: stehender Agent gilt als Neustart", "ue", ' and agent.get("aktiv")\n', "\n", 1),
    ("Einheit: jedes Programm gilt als Agent", "ue",
     'argv[:3] == [AGENT_BEFEHL, "control", "restart"]', 'argv[1:3] == ["control", "restart"]', 1),
    ("Einheit: jeder Unterbefehl gilt als Neustart", "ue",
     'argv[:3] == [AGENT_BEFEHL, "control", "restart"]', 'argv[:2] == [AGENT_BEFEHL, "control"]', 1),
    ("Einheit: auch feste Units gelten als kurzlebig", "ue", 'f.get("Transient") == "yes"', "True", 1),
    ("Einheit: ganzer Befehl samt Passphrase", "ue", '"befehl": befehl_kurz(argv),', '"befehl": " ".join(argv),', 1),
    ("Einheit: Argumente gehen mit", "ue", '        aus[f["Id"]] = {', '        aus[f["Id"]] = {"argv": argv, ', 1),
    ("Einheit: Wort nach Geheimniswort bleibt", "ue",
     "if _GEHEIM_WORT.search(aus[-1].lower()) or not _WORT.fullmatch(wort):", "if not _WORT.fullmatch(wort):", 1),
    ("Einheit: jedes Argument gilt als Unterbefehl", "ue",
     "if _GEHEIM_WORT.search(aus[-1].lower()) or not _WORT.fullmatch(wort):",
     "if _GEHEIM_WORT.search(aus[-1].lower()):", 1),
    ("Einheit: Befehl fehlt in der Warnung", "ue",
     'fehl.append("%s (%s)" % (unit, befehl) if befehl else unit)', "fehl.append(unit)", 1),
    ("Einheit: Neustart verdeckt andere Units", "ue",
     "            neustarts += 1\n            continue", "            neustarts += 1\n            fehl = []\n            break", 1),
    ("Einheit: Neustart bleibt Warnung", "ue",
     '"agent_neustart", "agent_neustart", "info"', '"agent_neustart", "agent_neustart", "warnung"', 1),
    ("Einheit: sammeln fragt nicht nach", "ue",
     '    eing["einheiten"] = _einheiten(eing["fehlgeschlagen"])\n', "", 1),
    ("Einheit: Agent wird nicht mitgefragt", "ue", "+ lauf_units + [AGENT_UNIT]", "+ lauf_units", 1),
    ("SSH: 'Failed publickey' zaehlt als Fehlversuch", "ue",
     'r"^(?:Failed (?:password|keyboard-interactive\\S*) for"',
     'r"^(?:Failed (?:password|publickey|keyboard-interactive\\S*) for"', 1),
    ("SSH: Accepted wird uebersehen", "ue", "        if _SSH_OK.match(msg):", "        if False:", 1),
    ("SSH: je Zeile statt je Verbindung", "ue",
     'schluessel = "%s:%s" % (m.group("ip"), m.group("port"))',
     'schluessel = "%s:%s:%d" % (m.group("ip"), m.group("port"), i)', 1),
    ("SSH: Folgelauf zaehlt dieselbe Verbindung erneut", "ue",
     'if v["schluessel"] not in gezaehlt]', "]", 1),
    ("Ausgang Dienstbenutzer nur Warnung", "ue", '("out_dienst", "alarm",', '("out_dienst", "warnung",', 1),
    # Ausgangsfilter (D1, 26.11.2026)
    ("Ausgangsfilter: verworfener Dienst nur Warnung", "ue", '("aus_dienst", "alarm",', '("aus_dienst", "warnung",', 1),
    ("Ausgangsfilter: Zeilen werden uebersehen", "ue",
     'aus-(?P<a>drop|frei)|(?P<d>dienst-fremd)): ")',
     '(?P<a>NIE)|(?P<d>dienst-fremd)): ")', 1),
    # Dienstports 80/443 aus Netzen ausserhalb der Freigabe (Haertungsliste 47/59/120, 11.12.2026)
    ("Weboberflaeche: dienst-fremd-Zeilen uebersehen", "ue",
     '|(?P<d>dienst-fremd)): ")', '|(?P<d>NIE)): ")', 1),
    ("Weboberflaeche: Verwurf auf 443 nicht erkannt (sperren)", "ue",
     'elif z["richtung"] == "in" and z["dpt"] in DIENST_PORTE and freigabe:', "elif False:", 1),
    ("Weboberflaeche: 443-Verwurf auch ohne Liste geraten", "ue",
     'elif z["richtung"] == "in" and z["dpt"] in DIENST_PORTE and freigabe:',
     'elif z["richtung"] == "in" and z["dpt"] in DIENST_PORTE:', 1),
    ("Weboberflaeche: aufgenommene Netze bleiben gemeldet", "ue",
     "    if freigabe is not None or sperre:\n        bleibt = []", "    if False:\n        bleibt = []", 1),
    ("Weboberflaeche: eine Adresse deckt das ganze Netz", "ue",
     "        if not any(a.version == n.version and a in n for n in netze):\n            return False",
     "        if any(a.version == n.version and a in n for n in netze):\n            return True", 1),
    ("Weboberflaeche: neues Netz meldet sich nicht", "ue",
     'or not b["gemeldet"] or neues_netz:', 'or not b["gemeldet"]:', 1),
    ("Weboberflaeche: kein Deckel je Lauf", "ue",
     "if netz and (netz in netze or len(netze) < 200):", "if netz:", 1),
    ("Weboberflaeche: Zaehlung jenseits des Deckels geht verloren", "ue",
     'anzahl=max(0, int(e.get("anzahl") or 0) - weg))', 'anzahl=sum(v.get("anzahl", 0) for v in netze.values()))', 1),
    ("Weboberflaeche: SSH-Netze fehlen in der Freigabe", "ue",
     'for t in dienst + _konf_wert(text, "SSH_NETZE").split():', "for t in dienst:", 1),
    ("Weboberflaeche: leere Liste nimmt SSH-Netze", "ue", "    if not dienst:\n        return []\n", "", 1),
    ("Weboberflaeche: Freigabe wird nicht gelesen", "ue", '    eing["dienst_freigabe"] = _dienst_freigabe()\n', "", 1),
    ("Weboberflaeche: nur ein Hinweis", "ue", 'b = _befund(art, art, "warnung", satz', 'b = _befund(art, art, "info", satz', 1),
    ("Weboberflaeche: andere Netzgroesse als der Netze-Helfer", "ue",
     '{24 if a.version == 4 else 64}', '{16 if a.version == 4 else 64}', 1),
    ("Zahnrad: Weboberflaeche ohne Sprung", "sbtn", "        dienst_fremd: ['security', 'dienst'],\n", "", 1),
    ("Zahnrad: abgewiesene Weboberflaeche ohne Sprung", "sbtn", "        dienst_gesperrt: ['security', 'dienst'],\n", "", 1),
    ("Zahnrad: Hinweis zur Weboberflaeche fehlt", "sbtn", "        if (ueNach('dienst')) {", "        if (false) {", 1),
    ("Ausgangsfilter: Zustand wieder per nft (PrivateNetwork)", "ue",
     '        text = AUSGANG_ABLAGE.read_text(encoding="utf-8")',
     '        text = _befehl(["nft", "list", "chain", "inet", "jarvis_ausgang", "out"])[1]', 1),
    ("Ausgangsfilter: unlesbarer Satz gilt als abgeschaltet", "ue",
     '    except (OSError, UnicodeDecodeError):\n        return None\n    m = re.search(r"\\bhook output',
     '    except (OSError, UnicodeDecodeError):\n        return False\n    m = re.search(r"\\bhook output', 1),
    ("Ausgangsfilter: unverstaendlicher Satz gilt als abgeschaltet", "ue",
     'return None if m is None else m.group(1) == "drop"', 'return bool(m) and m.group(1) == "drop"', 1),
    ("Ausgangsfilter: Dienst nicht erkannt", "ue",
     '            art = "aus_dienst" if uid_dienst is not None and z["uid"] == str(uid_dienst) else "aus_drop"',
     '            art = "aus_drop"', 1),
    # AIDE-Abgleich (24.11.2026)
    ("AIDE: offener Abgleich stumm", "ue", 'elif a.get("zustand") == "offen" and a.get("offen_anzahl") != 0:', "elif False:", 1),
    ("AIDE: 0 offene Eintraege gemeldet", "ue", 'elif a.get("zustand") == "offen" and a.get("offen_anzahl") != 0:',
     'elif a.get("zustand") == "offen":', 1),
    ("AIDE: Befund trotz laufender KI-Pruefung", "ue", "        if aide_wartet(a, jetzt):", "        if False:", 1),
    ("AIDE: KI-Pruefung ohne Frist", "ue", ' and jetzt <= float(ki.get("bis") or 0) + 900', ' and float(ki.get("bis") or 0) >= 0', 1),
    ("AIDE: Dienst erfaehrt den Abgleich nicht", "ue", '        "aide_ki": aide_ki,\n', "", 1),
    ("AIDE: Badge weicht waehrend der KI-Pruefung ab", "ue", ' != 0 and not aide_wartet(z, jetzt):', " != 0:", 1),
    ("AIDE: gescheiterter Abgleich stumm", "ue", '        elif a.get("zustand") == "fehler":', '        elif False:', 1),
    ("AIDE: veralteter Abgleich stumm", "ue", "        if jetzt - juengst > AIDE_VERALTET_S:", "        if False:", 1),
    ("AIDE: nie gelaufen gilt als frisch", "ue", "        juengst = zeit or eing[\"aide_eingerichtet\"]",
     "        juengst = zeit or jetzt", 1),
    ("Sandbox und Fremde vertauscht", "ue",
     '"out_sandbox" if z["uid"] in sandbox else "out_fremd"', '"out_fremd" if z["uid"] in sandbox else "out_sandbox"', 1),
    ("Dienst: startend gilt als ausgefallen", "ue",
     '("active", "activating", "deactivating", "reloading", "refreshing")', '("active", "deactivating")', 1),
    ("Dienst: Neustart (deactivating) gilt als ausgefallen", "ue",
     '("active", "activating", "deactivating", "reloading", "refreshing")', '("active", "activating", "reloading", "refreshing")', 1),
    ("Dienst: auch abgeschaltete Units melden", "ue",
     'if z.get("enabled") in ("enabled", "enabled-runtime") \\', "if True \\", 1),
    ("Platz: Alarmvergleich verdreht", "ue",
     'anteil < _zahl(konf, "PLATZ_ALARM")', 'anteil > _zahl(konf, "PLATZ_ALARM")', 1),
    ("Platz: gleiches Dateisystem doppelt", "ue",
     'if p.get("geraet") in gesehen or not p.get("gesamt"):', 'if not p.get("gesamt"):', 1),
    ("Zertifikat: abgelaufen ist kein Alarm", "ue",
     'stufe = "alarm" if tage <= _zahl(konf, "ZERT_ALARM_TAGE")', 'stufe = "alarm" if 0 <= tage <= _zahl(konf, "ZERT_ALARM_TAGE")', 1),
    ("Ereignisse verfallen nie", "ue",
     '(vorher.get("ereignisse") or []) if jetzt - e.get("zeit", 0) <= HALTE_S', '(vorher.get("ereignisse") or []) if True', 1),
    ("Journal: Meldung in jedem Lauf", "ue", 'if not gleich or erinnern or not b["gemeldet"] or neues_netz:', "if True:", 1),
    ("Journal: kein BEHOBEN", "ue",
     'if bid not in neu_ids and a.get("stufe") in ("warnung", "alarm"):', "if False:", 1),
    ("Journal: auch Hinweise", "ue", 'if b["stufe"] in ("warnung", "alarm"):', "if True:", 1),
    ("Lesen: veralteter Zustand gilt als gut", "ue", "    if veraltet:", "    if False:", 1),
    ("Lesen: Interna an die Oberflaeche", "ue",
     'befunde = [{k: b.get(k) for k in ("id", "art", "stufe", "text", "werte", "seit")}\n               for b in z.get("befunde") or []]',
     'befunde = list(z.get("befunde") or [])', 1),
    ("Veraltet erst nach einem Tag", "ue", "VERALTET_S = 3 * TAKT_S", "VERALTET_S = 24 * 3600", 1),
    ("Schreiben: fuer alle lesbar", "ue", "    modus = 0o600\n", "    modus = 0o644\n", 1),
    ("Konfiguration: fremde Datei wird gelesen", "ue",
     "if st.st_uid != 0 or st.st_mode & 0o022 or", "if st.st_mode & 0o022 or", 1),
    ("Fremdpaket im Root-Modul", "ue", "def _uid(name: str)", "def _x():\n    import yaml  # noqa\n\n\ndef _uid(name: str)", 1),
    # ── Units ──
    ("Programm aus /opt/jarvis (K1)", "sh",
     'UEBERW_PROG="/usr/local/lib/jarvis-broker/backend/ueberwachung.py"', 'UEBERW_PROG="/opt/jarvis/backend/ueberwachung.py"', 1),
    ("Unit mit Netz", "sh", "PrivateNetwork=yes\n", "", 1),
    ("Timer alle 15 Minuten", "sh", "OnUnitActiveSec=5min", "OnUnitActiveSec=15min", 1),
    ("--anwenden startet den Timer nicht", "sh",
     "systemctl enable --now jarvis-ueberwachung.timer", "systemctl enable jarvis-ueberwachung.timer", 1),
    ("AIDE meldet den Zustand taeglich", "sh", "/var/lib/jarvis-ueberwachung/zustand\\.json$ f VarFile\n", "", 1),
    ("--pruefen ohne Altersgrenze", "sh", '"  VERALTET    Ueberwachung:', '"  ALT    Ueberwachung:', 1),
    # ── Endpunkt ──
    ("Endpunkt ohne Admin-Schranke", "main",
     "async def system_ueberwachung(user: str = Depends(require_local_auth)):",
     "async def system_ueberwachung(user: str = Depends(require_auth)):", 1),
    ("Endpunkt liest im Event-Loop", "main", "erg = await asyncio.to_thread(_ueberw.lesen)", "erg = _ueberw.lesen()", 1),
    # ── CPU-Anzeige: KEINE Spur der Ueberwachung (2026-11-25) ── die Proben
    # bauen das Entfernte wieder ein; sysload.js hat sonst keinen Anker dafuer.
    ("CPU-Anzeige: Markierung zurueck", "js",
     "            el.title = T('load.btn', 'Systemauslastung anzeigen');\n",
     "            el.title = T('load.btn', 'Systemauslastung anzeigen');\n            el.classList.add('jv-ue-warnung');\n", 1),
    ("CPU-Anzeige: Tooltip nennt die Ueberwachung", "js",
     "            el.title = T('load.btn', 'Systemauslastung anzeigen');\n",
     "            el.title = T('load.btn', 'Systemauslastung anzeigen') + ' – Serverüberwachung: Warnung';\n", 1),
    ("CPU-Anzeige: fragt die Ueberwachung ab", "js",
     "                if (!anzeigeAusstatten()) ausstattenSpaeter();\n",
     "                if (!anzeigeAusstatten()) ausstattenSpaeter();\n                if (_admin) fetch('/api/system/ueberwachung');\n", 1),
    # ── Zahnrad: alle Warnungen/Alarme (2026-11-25) ──
    ("Zahnrad: Warnungen der Ueberwachung fehlen", "main",
     '            elif b.get("stufe") in ("warnung", "alarm"):', '            elif False:', 1),
    ("Zahnrad: auch Hinweise", "main",
     '            elif b.get("stufe") in ("warnung", "alarm"):', '            elif b.get("stufe") in ("warnung", "alarm", "info"):', 1),
    ("Zahnrad: Warnungen nicht gezaehlt", "main",
     '"gesamt": pending + gesperrt + (1 if ssh else 0) + len(ue_befunde),',
     '"gesamt": pending + gesperrt + (1 if ssh else 0),', 1),
    ("Zahnrad: Alarme nicht vorn", "main",
     '    ue_befunde.sort(key=lambda b: 0 if b.get("stufe") == "alarm" else 1)\n', "", 1),
    ("Zahnrad: Ueberwachungs-Alarm verschluckt", "main",
     '    ue_alarm = any(b.get("stufe") == "alarm" for b in ue_befunde)', "    ue_alarm = False", 1),
    ("Zahnrad: Werte ungeprueft durchgereicht", "main",
     '"werte": werte if isinstance(werte, dict) else {},', '"werte": werte,', 1),
    ("Zahnrad: Ueberwachungszeile fehlt", "sbtn", "            if (it.art === 'ue') return ueZeile(it);\n", "", 1),
    ("Zahnrad: stille Zeile verspricht einen Sprung", "sbtn",
     """'<div class="jv-gear-tip-row jv-gear-tip-still" data-ue="'""",
     """'<div class="jv-gear-tip-row jv-gear-tip-still" data-fokus="broker" data-ue="'""", 1),
    ("Zahnrad: AIDE ohne Ziel", "sbtn", "        aide_offen: ['profiles', 'pakete'],\n", "", 1),
    ("Zahnrad: Reiter fest auf Sicherheit", "sbtn",
     "sessionStorage.setItem('jarvis_settings_tab', reiter || 'security');",
     "sessionStorage.setItem('jarvis_settings_tab', 'security');", 1),
    ("Zahnrad: Platzhalter bleiben stehen", "sbtn",
     "return vorlage.replace(/\\{(\\w+)\\}/g,", "return vorlage.replace(/\\{(\\d+)\\}/g,", 1),
    ("Zahnrad: Befundtext unmaskiert", "sbtn", "(esc(ueText(it)) || '–')", "(ueText(it) || '–')", 1),
    ("Zahnrad: Ueberwachungs-Alarm faerbt nicht rot", "sbtn",
     "(_badge.gesperrt || _badge.ssh_alarm || _badge.ue_alarm)", "(_badge.gesperrt || _badge.ssh_alarm)", 1),
    ("Zahnrad: Hinweis zu stillen Zeilen fehlt", "sbtn", "        if (ueStill) {\n", "        if (false) {\n", 1),
    ("Zahnrad: SSH je Fehlversuch gezaehlt", "main",
     '"gesamt": pending + gesperrt + (1 if ssh else 0) + len(ue_befunde),',
     '"gesamt": pending + gesperrt + ssh + len(ue_befunde),', 1),
    ("Zahnrad: kein SSH-Eintrag", "main", '        if ssh:\n            posten.append({\n                "art": "ssh",',
     '        if False:\n            posten.append({\n                "art": "ssh",', 1),
    ("Zahnrad: SSH-Alarm verschluckt", "main",
     'ssh_alarm = bool(ssh) and ssh_befund.get("stufe") == "alarm"', "ssh_alarm = False", 1),
    ("Zahnrad: SSH-Zeile als normaler Eintrag (mit Sprung)", "sbtn",
     "            if (it.art === 'ssh') return sshZeile(it);\n", "", 1),
    ("Zahnrad: SSH-Zeile springt in die Einstellungen", "sbtn",
     """'<button type="button" class="jv-gear-tip-row" data-ssh="1" aria-expanded="'""",
     """'<button type="button" class="jv-gear-tip-row" data-ssh="1" data-fokus="broker" aria-expanded="'""", 1),
    # ── Aufklappen der SSH-Zeile (gemeldet 2026-11-22: Klick ohne Wirkung) ──
    ("Zahnrad: Klick auf SSH ohne Wirkung", "sbtn", "                    _sshOffen = !_sshOffen;\n", "", 1),
    ("Zahnrad: Neuzeichnen klappt SSH zu", "sbtn",
     "        if (n && tipOffen()) tipZeichnen();", "        if (n && tipOffen()) { _sshOffen = false; tipZeichnen(); }", 1),
    ("Zahnrad: Hinweis verspricht immer einen Abschnitt", "sbtn",
     "        if (mitSprung || !posten.length) {", "        if (true) {", 1),
    ("Zahnrad: Hinweis zum SSH-Eintrag fehlt", "sbtn",
     "        if (ssh) {\n            teile.push(T('security.gear_tip_hint_ssh'",
     "        if (false) {\n            teile.push(T('security.gear_tip_hint_ssh'", 1),
    ("Zahnrad: Verlauf unmaskiert", "sbtn",
     "'<div class=\"jv-gear-tip-dz\">' + esc((v.zeit ? zeitpunkt(v.zeit) + ' · ' : '') + text)",
     "'<div class=\"jv-gear-tip-dz\">' + ((v.zeit ? zeitpunkt(v.zeit) + ' · ' : '') + text)", 1),
    ("Badge: Verlauf nicht durchgereicht", "main",
     'for v in (ssh_werte.get("verlauf") or [])[:10] if isinstance(v, dict)],', "for v in []],", 1),
    ("Badge: Verlauf ohne Typpruefung", "main",
     '"ips": [str(x) for x in (v.get("ips") or [])][:10],', '"ips": list(v.get("ips") or [])[:10],', 1),
    ("Befund: Verlauf aeltester zuerst", "ue", "for e in reversed(es)][:VERLAUF_MAX],", "for e in es][:VERLAUF_MAX],", 1),
    ("Befund: Verlauf ungedeckelt", "ue", "for e in reversed(es)][:VERLAUF_MAX],", "for e in reversed(es)],", 1),
    ("Zahnrad: Klick-Handler an jeder Zeile", "sbtn",
     "el.querySelectorAll('.jv-gear-tip-row[data-fokus], .jv-gear-tip-link[data-fokus]')",
     "el.querySelectorAll('.jv-gear-tip-row, .jv-gear-tip-link[data-fokus]')", 1),
    ("Zahnrad: SSH-Alarm faerbt nicht rot", "sbtn",
     "(_badge.gesperrt || _badge.ssh_alarm || _badge.ue_alarm)", "(_badge.gesperrt || _badge.ue_alarm)", 1),
    ("Mail: AIDE-Befund wieder doppelt gemailt", "ue", 'NICHT_MAILEN = frozenset({"aide"})', "NICHT_MAILEN = frozenset()", 1),
    ("Mail: auch 'Abgleich laeuft nicht' unterdrueckt", "ue", 'NICHT_MAILEN = frozenset({"aide"})',
     'NICHT_MAILEN = frozenset({"aide", "aide_alt"})', 1),
    ("Mail: Unterdrueckung wirkungslos", "ue", "                if m.group(2) in NICHT_MAILEN:\n                    continue\n", "", 1),
    ("Zahnrad: Benutzername unmaskiert", "sbtn", "var unten = [esc(sub),", "var unten = [sub,", 1),
    # ── Zuruecksetzen der SSH-Fehlanmeldungen (Betreiberentscheid 2026-11-29) ──
    ("Zuruecksetzen: jeder Befund zuruecksetzbar", "ue", "    if bid not in QUITTIERBAR:\n        return",
     "    if False:\n        return", 1),
    ("Zuruecksetzen: Ereignisse bleiben stehen", "ue",
     '                               if not (isinstance(e, dict) and e.get("art") == art)]',
     '                               if True]', 1),
    ("Zuruecksetzen: Befund bleibt stehen", "ue",
     'z["befunde"] = [b for b in z.get("befunde") or [] if not (isinstance(b, dict) and b.get("id") == bid)]',
     'z["befunde"] = list(z.get("befunde") or [])', 1),
    ("Zuruecksetzen: Stufe nicht neu berechnet", "ue",
     '            z["stufe"] = max((b.get("stufe", "ok") for b in z["befunde"]), key=_rang, default="ok")\n', "", 1),
    ("Zuruecksetzen: Zaehlschluessel verworfen (Versuche zaehlen erneut)", "ue",
     '            z["quittiert"] = q\n', '            z["quittiert"] = q\n            z["ssh_gezaehlt"] = {}\n', 1),
    ("Zuruecksetzen: nicht im Journal", "ue",
     '    if befund is not None:\n        melden([("quittiert",', '    if False:\n        melden([("quittiert",', 1),
    ("Zuruecksetzen: ohne Sperre", "ue", "        with _gesperrt(pfad):\n            z = _lesen_roh(pfad)",
     "        with contextlib.nullcontext():\n            z = _lesen_roh(pfad)", 1),
    # ── Sperrdatei statt Verzeichnis-Sperre (Befund N4, 2026-11-30) ──
    ("Sperre wieder auf das Verzeichnis", "ue", "    fd = _sperre_oeffnen(pfad.parent / SPERR_NAME)\n",
     "    fd = os.open(pfad.parent, os.O_RDONLY | os.O_DIRECTORY)\n", 1),
    ("Sperrdatei folgt Symlinks", "ue", "os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC",
     "os.O_RDWR | os.O_CREAT | os.O_CLOEXEC", 1),
    # Das Anlegen mit 0600 ist bewusst doppelt zum fchmod (siehe _sperre_oeffnen)
    # und deshalb allein nicht messbar; gemessen wird das Nachziehen.
    ("vorhandene Sperrdatei behaelt weite Rechte", "ue",
     "    if st.st_mode & 0o077:\n        os.fchmod(fd, 0o600)\n", "", 1),
    ("Ordner der Sperre ungeprueft", "ue",
     "    if not stat.S_ISDIR(ordner.st_mode) or ordner.st_uid != euid or fremd_schreibbar:",
     "    if False:", 1),
    ("Lauf: gehaltene Sperre ohne Alarm", "ue", "    except SperreFehler as e:\n        # Ein Lauf",
     "    except ZeroDivisionError as e:\n        # Ein Lauf", 1),
    ("Lauf: Sperr-Alarm nicht gemailt", "ue", "        mail_melden(ausfall)\n", "", 1),
    ("Lauf: ohne Sperre", "ue", "        with _gesperrt(pfad):\n            vorher = _lesen_roh(pfad)",
     "        with contextlib.nullcontext():\n            vorher = _lesen_roh(pfad)", 1),
    ("Lauf: Quittung wirkungslos", "ue",
     "        if q and ereignis.get(\"art\") == art and", "        if False and", 1),
    ("Lauf: Quittung verfaellt nie", "ue",
     'and jetzt - float(q.get("zeit") or 0) <= HALTE_S}', "}", 1),
    # ── Ausgangsfilter: Link und Ruecksetzen (DEV 2026-12-03) ──
    ("Ausgangsfilter nicht zuruecksetzbar", "ue", '"aus_dienst": "aus_dienst", "aus_drop": "aus_drop",\n', '\n', 1),
    ("Ausgangsfilter: nur eine der beiden Warnungen", "ue", 'AUSGANG_BEFUNDE = ("aus_dienst", "aus_drop")',
     'AUSGANG_BEFUNDE = ("aus_drop",)', 1),
    ("Ausgangsfilter: alte Verwuerfe kommen mit dem naechsten Lauf wieder", "ue",
     '        if z["zeit"] and _vor_quittung(', '        if False and _vor_quittung(', 1),
    ("Ausgangsfilter: legt ohne Ueberwachung einen Zustand an", "ue",
     'Ohne Ueberwachung gibt es nichts zu tun.\"\"\"\n    if not ZUSTAND_DATEI.exists():',
     'Ohne Ueberwachung gibt es nichts zu tun.\"\"\"\n    if False:', 1),
    ("Zahnrad: Ausgangsfilter ohne Sprung", "sbtn", "        aus_drop: ['profiles', 'ausgang'],\n", "", 1),
    ("Zahnrad: Alarm des Ausgangsfilters ohne Sprung", "sbtn", "        aus_dienst: ['profiles', 'ausgang'],\n", "", 1),
    ("Zahnrad: Hinweis zum Ausgangsfilter fehlt", "sbtn", "        if (ueNach('ausgang')) {", "        if (false) {", 1),
    ("Lesen: letzte Ruecksetzung fehlt", "ue", '"befunde": befunde, "quittiert": quittiert,', '"befunde": befunde,', 1),
    ("Zahnrad: kein Sprung zum Zuruecksetzen", "sbtn",
     "            + (_sshOffen\n                ? '<button type=\"button\" class=\"jv-gear-tip-link\"",
     "            + (false\n                ? '<button type=\"button\" class=\"jv-gear-tip-link\"", 1),
    ("Zahnrad: Sprung-Knopf ohne Klick-Handler", "sbtn",
     "'.jv-gear-tip-row[data-fokus], .jv-gear-tip-link[data-fokus]'", "'.jv-gear-tip-row[data-fokus]'", 1),
    ("Zahnrad: Sprung-Knopf auch zugeklappt", "sbtn",
     "            + (_sshOffen\n                ? '<button type=\"button\" class=\"jv-gear-tip-link\"",
     "            + (true\n                ? '<button type=\"button\" class=\"jv-gear-tip-link\"", 1),
    # Schalter "Integritaetspruefung aktiv" (2026-12-14)
    ("AIDE aus: Befunde trotzdem", "ue",
     'if eing.get("aide_eingerichtet") and eing.get("aide_aktiv", True) is not False:',
     'if eing.get("aide_eingerichtet"):', 1),
    ("AIDE-Schalter: eigene lockere Lesart (Review 2026-12-20)", "ue",
     "    return modul.aktiv_aus(pfad or BROKER_KONF, os.getuid() if pfad is not None else 0)\n",
     "    try:\n        _t = (pfad or BROKER_KONF).read_text(encoding=\"utf-8\")\n"
     "    except OSError:\n        return True\n"
     "    return _konf_wert(_t, \"AIDE_PRUEFUNG\").strip().strip(\"'\\\"\") != \"aus\"\n", 1),
    # "Rechte der Datei egal" hat hier keinen Angriffspunkt: die Pruefung von
    # Eigentuemer/Modus sitzt in aide_abgleich.aktiv_aus (Proben "AIDE-Lesart" in
    # gegen_system_haertung.py); im Test gehoert die Datei ohnehin dem eigenen Konto.
    ("AIDE aus: Badge wie eingeschaltet", "ue", '    if aide.get("aktiv") is False:\n        # Ausgeschaltet',
     '    if False:\n        # Ausgeschaltet', 1),
    ("AIDE aus: Badge weicht nie ab", "ue",
     '        return any(isinstance(b, dict) and b.get("art") in ("aide_offen", "aide_fehler", "aide_veraltet")',
     '        return False and any(isinstance(b, dict) and b.get("art") in ("aide_offen", "aide_fehler", "aide_veraltet")', 1),
    ("AIDE aus: Wert nicht gelesen", "ue",
     "    return modul.aktiv_aus(pfad or BROKER_KONF, os.getuid() if pfad is not None else 0)\n",
     "    return True\n", 1),
    # "unlesbar gilt als aus" prueft seit 2026-12-20 aide_abgleich.aktiv_aus (dieselbe
    # Lesart); die Probe dafuer steht in gegen_system_haertung.py ("AIDE-Lesart").
]
NACHTRAG: dict = {}


def waechter(pfade):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1",
               JARVIS_UEBERW_PRUEFLING=str(pfade["ue"]), JARVIS_HAERTUNG_PRUEFLING=str(pfade["sh"]),
               JARVIS_MAIN_PRUEFLING=str(pfade["main"]), JARVIS_SYSLOAD_PRUEFLING=str(pfade["js"]),
               JARVIS_SBTN_PRUEFLING=str(pfade["sbtn"]))
    erg = []
    for argv in ([sys.executable, str(PY)], ["node", str(JS)],
                 [sys.executable, str(GEAR_PY)], ["node", str(GEAR_JS)]):
        p = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=240)
        # test_gear_badge*.py/js melden "FAIL", die B13-Waechter "✗"
        erg.append((p.returncode, p.stdout.count("✗") + len(re.findall(r"^\s*FAIL ", p.stdout, re.M))))
    return erg


def main():
    for f in list(QUELLEN.values()) + [PY, JS, GEAR_PY, GEAR_JS]:
        if not f.is_file():
            print("ABBRUCH: %s fehlt" % f)
            return 2
    if {p[1] for p in PROBEN} - set(QUELLEN):
        print("ABBRUCH: Probe auf eine Datei ohne Kopie")
        return 2
    original = {k: v.read_text(encoding="utf-8") for k, v in QUELLEN.items()}
    tmp = Path(tempfile.mkdtemp(prefix="gegen_ueberw_"))
    try:
        pfade = {k: tmp / v.name for k, v in QUELLEN.items()}
        # Nachbarn, die der Pruefling zur Laufzeit neben sich laedt (_probe_modul,
        # _mail_modul): ohne sie brach der Basislauf seit dem 09.12.2026 mit
        # ModuleNotFoundError ab (Exit 1 ohne FAIL – keine Probe lief).
        for nachbar in ("probe_vermerk.py", "mail_meldung.py", "herkunft.py", "aide_abgleich.py"):
            if (REPO / "backend" / nachbar).is_file():
                shutil.copy2(REPO / "backend" / nachbar, tmp / nachbar)

        def schreiben(wer, text):
            for k in QUELLEN:
                pfade[k].write_text(text if k == wer else original[k], encoding="utf-8")

        schreiben(None, "")
        basis = waechter(pfade)
        if any(rc != 0 for rc, _ in basis):
            print("ABBRUCH: Basislauf nicht gruen %s – keine Probe deutbar" % basis)
            return 2
        print("Basislauf gruen")
        stumm = 0
        for name, wer, alt, neu, n in PROBEN:
            text = original[wer]
            if text.count(alt) != n:
                print("  PROBE KAPUTT  %-50s Anker %d statt %d Treffer" % (name, text.count(alt), n))
                stumm += 1
                continue
            text = text.replace(alt, neu)
            if name in NACHTRAG:
                a2, n2 = NACHTRAG[name]
                if text.count(a2) != 1:
                    print("  PROBE KAPUTT  %-50s Nachtrag-Anker fehlt" % name)
                    stumm += 1
                    continue
                text = text.replace(a2, n2)
            schreiben(wer, text)
            erg = waechter(pfade)
            biss = any(rc == 1 and f > 0 for rc, f in erg) and not any(rc == 2 for rc, _ in erg)
            if biss:
                print("  beisst        %-50s %s" % (name, erg))
            else:
                print("  STUMM         %-50s %s" % (name, erg))
                stumm += 1
        print("ERGEBNIS: %d von %d Proben beissen" % (len(PROBEN) - stumm, len(PROBEN)))
        return 0 if stumm == 0 else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
