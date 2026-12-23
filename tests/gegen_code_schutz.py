#!/usr/bin/env python3
"""Gegenprobe zu test_code_schutz.py und test_code_schutz_ui.js: beissen sie?

Verfaelscht werden KOPIEN (JARVIS_CS_*, JARVIS_CSUI_PRUEFLING), nie Repo-Dateien.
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
PY, UI = [sys.executable, str(REPO / "tests/test_code_schutz.py")], ["node", str(REPO / "tests/test_code_schutz_ui.js")]
D = {"broker": ("backend/broker/code_schutz.py", "JARVIS_CS_BROKER", PY), "dienst": ("backend/code_schutz.py", "JARVIS_CS_DIENST", PY),
     "meta": ("backend/broker/meta.py", "JARVIS_CS_META", PY), "um": ("backend/update_manager.py", "JARVIS_CS_UM", PY),
     "aide": ("backend/aide_abgleich.py", "JARVIS_CS_AIDE", PY), "start": ("start_jarvis_root.sh", "JARVIS_CS_START", PY),
     "lager": ("backend/broker/paketlager.py", "JARVIS_CS_LAGER", PY),
     "ui": ("frontend/js/code_schutz.js", "JARVIS_CSUI_PRUEFLING", UI)}
PROBEN = [
    ("dienst", "Code als Ausnahme", '    "data/",  ', '    "backend/", "data/",  '),
    ("dienst", "Ausnahme trifft Namensvetter", 'rel == a[:-1] or rel.startswith(a)', 'rel.startswith(a[:-1])'),
    ("dienst", "gesperrt nie", "    return st.st_uid == 0 and not os.access((wurzel or WURZEL) / \"backend\", os.W_OK)", "    return False"),
    ("dienst", "gesperrt auch fuer root", "    if os.geteuid() == 0:\n        return False\n    try:\n        st = os.stat((wurzel", "    if os.geteuid() == 0:\n        return True\n    try:\n        st = os.stat((wurzel"),
    ("dienst", "Version nicht lesbar", 'return ["-c", "safe.directory=%s" % (wurzel or WURZEL)]', "return []"),
    ("broker", "folgt Verweisen beim Eigentuemer", "os.chown(name, uid, gid, dir_fd=fd, follow_symlinks=False)\n    if not link:", "os.chown(name, uid, gid, dir_fd=fd)\n    if not link:"),
    ("broker", "s-Bits bleiben", "0o7022 if stat.S_ISREG(st.st_mode) else 0o022)", "0o022)"),
    ("broker", "Schreibrecht der Gruppe bleibt", "ziel = stat.S_IMODE(st.st_mode) & ~maske", "ziel = stat.S_IMODE(st.st_mode)"),
    ("broker", "venv bleibt beim Dienst", '            if cs.ist_ausnahme(rel):\n                if nur_code:', '            if cs.ist_ausnahme(rel) or rel.startswith("venv"):\n                if nur_code:'),
    ("broker", "Wurzel bleibt beim Dienst", "            os.fchown(wurzel, root, os.getegid())\n", ""),
    ("broker", "Ausnahmen werden nicht angelegt", "    # ERST jetzt: die Ordner darueber gehoeren root (P2)\n    ausnahmen_anlegen(uid, gid)\n", ""),
    # P2/P3 (Mythos 5.2, 2026-12-07)
    ("broker", "Ausnahmen vor dem Eigentuemerwechsel", "    uid, gid, root, n = konto.pw_uid, konto.pw_gid, os.geteuid(), 0\n",
     "    uid, gid, root, n = konto.pw_uid, konto.pw_gid, os.geteuid(), 0\n    ausnahmen_anlegen(uid, gid)\n"),
    ("broker", "Elternordner folgt Verweisen", "                    neu = os.open(teil, frei, dir_fd=fd)\n                except FileNotFoundError:",
     "                    neu = os.open(teil, os.O_RDONLY | os.O_DIRECTORY, dir_fd=fd)\n                except FileNotFoundError:"),
    ("broker", "Ausnahme in Ordner des Dienstes", "    st = os.fstat(fd)\n    if st.st_uid != os.geteuid() or st.st_mode & 0o022:\n        raise Fehler(f\"{rel or",
     "    return\n    st = os.fstat(fd)\n    if st.st_uid != os.geteuid() or st.st_mode & 0o022:\n        raise Fehler(f\"{rel or"),
    ("broker", "Wurzel nicht vorab gesperrt", "            wurzel_sperren()\n            dienstprozesse_beenden()\n", "            dienstprozesse_beenden()\n"),
    ("broker", "Dienstprozesse laufen weiter", "            wurzel_sperren()\n            dienstprozesse_beenden()\n", "            wurzel_sperren()\n"),
    ("broker", "Tausch von .git nicht gemessen", '            if _kennung(PROJECT_ROOT / ".git") != git_soll or', '            if False and _kennung(PROJECT_ROOT / ".git") != git_soll or'),
    ("broker", "Soll erst nach dem Verschieben gemessen", "            if git_soll[0] != os.lstat(PROJECT_ROOT).st_dev:\n", "            if True:\n"),
    ("broker", "root-git mit Hooks und fsmonitor", 'GIT_SICHER = ("-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false")', "GIT_SICHER = ()"),
    ("broker", ".git fuer alle lesbar", "root, gid, 0o7027)", "root, gid, 0o022)"),
    ("broker", "abweichung sieht nur Eigentuemer", "elif st.st_uid != root or (not stat.S_ISLNK(st.st_mode) and st.st_mode & 0o022):", "elif st.st_uid != root:"),
    ("broker", "Signatur nicht geprueft", '    if r.returncode != 0:\n        raise Fehler("Der Stand auf GitHub', '    if False:\n        raise Fehler("Der Stand auf GitHub'),
    ("broker", "PGP-Signatur mit dem Schluesselbund von root geprueft",
     '"-c", "gpg.program=/bin/false", "-c", "gpg.x509.program=/bin/false",', '"-c", "gpg.x509.program=/bin/false",'),
    ("broker", "X.509-Signatur mit dem Programm der Repo-Konfiguration geprueft",
     '"-c", "gpg.program=/bin/false", "-c", "gpg.x509.program=/bin/false",', '"-c", "gpg.program=/bin/false",'),
    ("broker", "fremder Stand angenommen", 'f"origin/{k[\'BRANCH\']}", wurzel=ziel, still=True).returncode != 0:\n', 'f"origin/{k[\'BRANCH\']}", wurzel=ziel, still=True).returncode == 99:\n'),
    ("broker", "Verweis auf Ordner uebersehen", "            if os.path.islink(os.path.join(d, u)) or (rel not in mit_code", "            if (rel not in mit_code"),
    # P15 (Mythos 5.2, 2026-12-07): Positivliste statt Code-Ordner, node_modules neu gebaut
    ("broker", "Wurzel nur fuer .git/venv uebergangen -> alle Wurzelordner", "if u == \"__pycache__\" or (not vor and u in NEU_GEBAUT)", "if u == \"__pycache__\" or (not vor)"),
    ("broker", "codefreier Ordner wird Datei fuer Datei gelistet", " or (rel not in mit_code and not _ueber_erlaubtem(rel)):", ":"),
    ("broker", "node_modules bleibt (alte Ausnahme)", 'BLEIBT = ("vendor/",)', 'BLEIBT = ("vendor/", "services/whatsapp-bridge/node_modules/")'),
    ("broker", "Ordner ueber der Positivliste wird aussortiert",
     '    return (rel + "/").startswith(FIGUREN) or any(a.startswith(rel + "/") for a in (*BLEIBT, *cs.AUSNAHMEN, FIGUREN))', "    return False"),
    # Befund Q14, Rest von P15: Figuren nur mit bekanntem Abdruck
    ("broker", "Figuren-Ordner wieder ungeprueft (alte Positivliste)", 'BLEIBT = ("vendor/",)', 'BLEIBT = ("vendor/", "frontend/vendor/clippy/")'),
    ("broker", "jede Figuren-Datei gilt als bekannt", "    return h.hexdigest() in erlaubt\n", "    return True\n"),
    ("broker", "Verweis im Figuren-Ordner wird verfolgt", "os.open(PROJECT_ROOT / rel, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)",
     "os.open(PROJECT_ROOT / rel, os.O_RDONLY | os.O_NONBLOCK)"),
    ("broker", "beliebiger Dateiname einer Figur", " or teile[2] not in FIGUR_DATEIEN ", " "),
    ("broker", "Abdruecke aus broker.conf ignoriert", '    return FIGUREN_FEST | {s for s in (k if k is not None else konf()).get("FIGUREN_SHA256", "").split(",") if s}',
     "    return FIGUREN_FEST"),
    ("broker", "Unterordner der Figuren nicht durchlaufen", '    return (rel + "/").startswith(FIGUREN) or any(', "    return any("),
    ("broker", "node_modules nicht neu gebaut", "    for skill in node_skills(aussortiert):\n", "    for skill in []:\n"),
    ("broker", "Bytecode nur in backend verworfen", "        for d, unter, _ in os.walk(PROJECT_ROOT):\n            rel_d", '        for d, unter, _ in os.walk(PROJECT_ROOT / "backend"):\n            rel_d'),
    ("broker", "Ablage je Sekunde statt je Lauf", ' + "-" + secrets.token_hex(3))', ")"),
    ("broker", "Aussortiertes wird nicht bewegt", "            ablage_aus = aussortieren(aussortiert)\n", "            ablage_aus = None\n"),
    ("broker", "alter Bytecode bleibt", "bytecode_erneuern(verwerfen=True)", "bytecode_erneuern()"),
    ("broker", "alte venv wird uebernommen", '            _umlegen(venv_neu, PROJECT_ROOT / "venv")\n', '            _umlegen(vorher / "venv", PROJECT_ROOT / "venv")\n'),
    ("broker", "altes .git wird uebernommen", '            _umlegen(klon / ".git", PROJECT_ROOT / ".git")\n', '            _umlegen(vorher / "git", PROJECT_ROOT / ".git")\n'),
    ("broker", "Code wird nicht zurueckgesetzt", '                _git("reset", "-q", "--hard", stand, timeout=300)\n', ""),
    ("broker", "Abweichungen ungesichert", "                _abweichungen_sichern(lauf)\n", ""),
    ("broker", "Gesundheit egal", "            if not _gesund(lauf):", "            _gesund(lauf)\n            if False:"),
    ("broker", "Ruecknahme ohne Eigentuemer", '    _konf_setzen("aus")\n    dem_dienst_geben()\n    schreibpfade_erneuern()\n',
     '    _konf_setzen("aus")\n    schreibpfade_erneuern()\n'),
    ("broker", "Ruecknahme laesst Schalter an", '    _konf_setzen("aus")\n    dem_dienst_geben()\n    schreibpfade_erneuern()\n',
     '    dem_dienst_geben()\n    schreibpfade_erneuern()\n'),
    ("broker", "Ruecknahme ohne Aussortiertes", "        if ablage_aus and (ablage_aus / rel).exists():", "        if False:"),
    ("broker", "Skill-Auswahl aus settings.json", '    for mf in sorted((quelle / "skills").glob("*/skill.json")):\n        name = mf.parent.name\n', '    erg += [s for s in zustand if "/" in s]\n    for mf in sorted((quelle / "skills").glob("*/skill.json")):\n        name = mf.parent.name\n'),
    ("broker", "Pakete ausgeschalteter Skills fehlen", 'if any(_abh()._spec_name(str(s)) in alt for s in deps):', "if False:"),
    ("broker", "neue Fassungen beim Umbau", 'for n, v in (bisher or {}).items() if n not in plan["fest"]', 'for n, v in {}.items() if n not in plan["fest"]'),
    ("broker", "Versionsangabe ungeprueft", ' and re.fullmatch(r"[0-9][0-9A-Za-z.+!-]{0,40}", v)}', "}"),
    ("broker", "Gewohnheit schlaegt die Lock", 'if n not in plan["fest"] and n != "pip"', 'if n != "pip"'),
    ("broker", "Neubau fordert pip ohne Pruefsumme nach", "        raeder = raeder_bauen(lauf, plan, bau)\n        venv_neu =",
     '        plan["rest"].append("pip")\n        raeder = raeder_bauen(lauf, plan, bau)\n        venv_neu ='),
    ("broker", "Ablage fordert pip ohne Pruefsumme nach", "        aufheben(lauf, plan, raeder_bauen(lauf, plan, bau), inst)",
     '        plan["rest"].append("pip")\n        aufheben(lauf, plan, raeder_bauen(lauf, plan, bau), inst)'),
    ("broker", "Ablage wirft weg, was nur die Lock nennt", "        for n, v in map(paketlager._kennung, [*neubau[\"kern\"], *neubau[\"skill\"]]):",
     "        for n, v in ():"),
    ("broker", "Manifest doppelt zur Lock", "if name not in geführt and name not in plan[\"fest\"] and name not in dabei:", "if name not in dabei:"),
    ("broker", "Wheel-Verweis wird gefolgt", 'fd = os.open(von / f, os.O_RDONLY | os.O_NOFOLLOW)', 'fd = os.open(von / f, os.O_RDONLY)'),
    ("broker", "beliebige Datei aus dem Bau", '            raise Fehler(f"Unerwartete Datei aus dem Paketbau: {f[:80]}")\n        name, version', '            continue\n        name, version'),
    ("broker", "hoehere statt fester Version", 'if name in gewaehlt and soll and version.replace("_", "+") != soll:\n            continue', "if False:\n            continue"),
    ("broker", "Node-Verweis nach draussen", 'if os.path.isabs(ziel) or fuehrt.startswith(".."):', "if os.path.isabs(ziel):"),
    ("broker", "Node-Datei mit s-Bit", "os.chmod(z, 0o755 if st.st_mode & 0o100 else 0o644)", "os.chmod(z, stat.S_IMODE(st.st_mode))"),
    ("broker", "Skill-Name ungeprueft", '    if not _SKILL.match(skill):\n        raise Fehler("Unbekannter Skill")\n', ""),
    ("broker", "Update auch ohne Schutz", '    if konf()["CODE_SCHUTZ"] != "an":\n        raise Fehler("Der Code-Schutz ist aus – der Dienst aktualisiert selbst")\n', ""),
    ("broker", "git als root in fremdem .git", '    if not vertrauenswuerdig(PROJECT_ROOT / ".git" / "config"):', "    if False:"),
    ("broker", "Skill des Dienstes wird installiert", '        if not vertrauenswuerdig(PROJECT_ROOT / "skills" / skill / "skill.json"):', "        if False:"),
    ("broker", "Ausschalten laesst den Baum bei root", '    lauf.schritt("umstellen", "Der Programmcode wird dem Dienst zurückgegeben …")\n    dem_dienst_geben()\n',
     '    lauf.schritt("umstellen", "Der Programmcode wird dem Dienst zurückgegeben …")\n'),
    ("broker", "Ausschalten laesst den root-Schluessel stehen", '_git("config", "--unset-all", schluessel, still=True)', "pass"),
    ("broker", "Ausschalten laesst die root-Adresse stehen", '_git("config", schluessel, wert, still=True)', "pass"),
    ("broker", "Ablauf ohne einen Schritt", '("umstellen", 3), ("start", 3), ("festhalten", 2)', '("umstellen", 6), ("festhalten", 2)'),
    ("broker", "Anteile ergeben nicht 100", '("laden", 73)', '("laden", 60)'),
    ("broker", "Balken laeuft zurueck", 'prozent=max(self.d["prozent"] or 0, int(ist))', "prozent=int(ist)"),
    ("broker", "indirektes grosses Paket ohne Gewicht", 'self.erwartet = namen | set(plan.get("gewohnt") or {})', "self.erwartet = namen"),
    ("broker", "Balken bei der Ruecknahme", "            self.d.update(prozent=None, schritt_nr=0)\n", ""),
    ("broker", "Paketzaehler nicht gespeichert", "        self._anteil(bruch, paket)\n        self._schreiben()", "        self._anteil(bruch, paket)"),
    ("broker", "grosse Pakete ohne Gewicht", 'SCHWER = {"numpy": 100, "dlib": 100}', "SCHWER = {}"),
    ("broker", "Bau von numpy unbemerkt", '            self.bau = m[1] == "started"\n', "            pass\n"),
    ("broker", "Paket doppelt gezaehlt", "            self.gesehen.add(self.norm(m[1]))\n", "            self.gesehen.add(self.norm(m[1]) + z)\n"),
    ("broker", "Gesamtzahl bleibt stehen", "von = max(self.geplant, len(self.gesehen))", "von = self.geplant"),
    ("broker", "Dauer fehlt", '    d["dauer_s"] = max(', '    d["dauer"] = max('),
    ("um", "Dienst holt selbst", '        if code_schutz.gesperrt(PROJECT_ROOT):\n            r = _ueber_broker("broker.code_holen", 60)', '        if False:\n            r = _ueber_broker("broker.code_holen", 60)'),
    ("um", "Dienst wendet selbst an", '        if code_schutz.gesperrt(PROJECT_ROOT):\n            # Erste Sicherung', '        if False:\n            # Erste Sicherung'),
    ("um", "Update ohne Signatur", '"-c", "merge.verifySignatures=true"', '"-c", "merge.verifySignatures=false"'),
    ("um", "Ausloeser reist nicht mit", '{"sprache": sp, "by": wer, "ip": k.get("ip", "")}, user=wer', '{"sprache": sp}, user="system"'),
    ("meta", "Abruf ohne Journalzeile", '        print("[Broker] op=%s (Update-Abruf', '        (lambda *a, **k: None)("[Broker] op=%s (Update-Abruf'),
    ("meta", "Angaben ungefiltert im Journal", "    return herkunft._wert(wert)", "    return str(wert or '')"),
    ("meta", "Fehlschlag gilt als ok", '"ok" if erg.get("ok") else "fehler", peer), flush', '"ok", peer), flush'),
    ("meta", "Update ohne Adresse im Audit", 'info=f"ip={ip}" if ip else "", peer=peer)', 'peer=peer)'),
    ("meta", "Ein/Aus ohne Code", '        fehler = _nachweis(args, by, op, audit_key, peer)\n        if fehler:\n            return fehler\n        erg = code_schutz.starten(aktion, wer=by)', '        erg = code_schutz.starten(aktion, wer=by)'),
    ("meta", "Schutz ueber den Paketauftrag", 'if art not in ("kern", "skill", "node"):', 'if art not in ("kern", "skill", "node", "an", "aus"):'),
    ("start", "chown trotz Schutz", 'if [ "$CODE_SCHUTZ_RC" = "3" ] && [ "$SVC_USER" != "root" ]', 'if [ "$SVC_USER" != "root" ]'),
    ("start", "nie chown", 'if [ "$CODE_SCHUTZ_RC" = "3" ] && [ "$SVC_USER" != "root" ]', 'if [ "$CODE_SCHUTZ_RC" = "9" ] && [ "$SVC_USER" != "root" ]'),
    ("aide", "Inhalt egal", 'merkmale <= {"u", "g", "p", "c", "m", "n", "b", "i", "A"}:', 'merkmale:'),
    ("aide", "Zeitpunkt egal", '    if art == "geaendert" and c["neu"] and merkmale', '    if art == "geaendert" and merkmale'),
    ("aide", "Eigentuemer egal", "    if not (_root_konto(eig[0]) if soll_root else _dienst_benutzer(eig[0])):\n        return None\n", ""),
    ("aide", "s-Bit egal", "if eig is None or (not stat.S_ISLNK(eig[2]) and eig[2] & 0o7022):", "if eig is None:"),
    ("aide", "Pruefsumme egal", 'if ist and beleg.get(innen) == ist else None', 'if ist else None'),
    ("aide", "Umgelegt: signierter Inhalt nie", 'if soll and soll == _git_blob(_p(pfad)) else None\n    return None', 'if False else None\n    return None'),
    ("aide", "Umgelegt: Inhalt egal", 'if soll and soll == _git_blob(_p(pfad)) else None\n    return None', 'if soll else None\n    return None'),
    ("aide", "Umgelegt: Rechte egal", "_eigentuemer_umgelegt(pfad, k) and \\\n            _rechte_ueblich(pfad, eig, (0o644, 0o755)):", "_eigentuemer_umgelegt(pfad, k):"),
    ("aide", "Umgelegt: Zeitpunkt egal", 'if not c.get("wert") or not c.get("neu") or eig is None', 'if not c.get("wert") or eig is None'),
    ("aide", "Umgelegt: Gruppe egal", "return _root_konto(eig[0]) and _root_gruppe(eig[1])", "return _root_konto(eig[0])"),
    ("aide", "Umgelegt: Arbeitsstand ohne Rechtepruefung", 'merkmale = (merkmale - {"u", "g"}) | {"p"}', 'merkmale = merkmale - {"u", "g"}'),
    ("aide", "Umgelegt: nie Arbeitsstand", 'merkmale = (merkmale - {"u", "g"}) | {"p"}', "pass"),
    ("aide", "Ablage: ueberall dem Dienst", 'pfad.startswith(CODE_ABLAGE + "/vorher/") and ', ""),
    ("aide", "Ablage: vorher/ offen", '_root_ordner_0700(CODE_ABLAGE + "/vorher") and ', ""),
    # Haertungsliste 113: dauerhafte Paketablage
    ("lager", "veraenderte Datei gilt", 'gut = _abschreiben(lager / e["datei"], nach) == e["sha256"]', '_abschreiben(lager / e["datei"], nach); gut = True'),
    ("lager", "Eintrag mit Adresse nicht erkannt", "    m = _ADRESSE.match(block)\n", "    m = None\n"),
    ("lager", "Verweis wird verfolgt", "os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK", "os.O_RDONLY | os.O_NONBLOCK"),
    ("lager", "Lock-Eintrag egal", 'e.get("eintrag") == _eintrag(block) or', "True or"),
    ("lager", "Python-Fassung egal", 'e.get("python") != _python() or not', "not"),
    ("lager", "fremd beschreibbare Ablage gilt", " or st.st_mode & 0o022:", ":"),
    ("lager", "Ueberholtes bleibt", "             if k in neu or k.partition", "             if True or k.partition"),
    ("lager", "bisherige Fassung faellt weg", 'behalten.get(k.partition("==")[0], set())', "()"),
    ("broker", "Ablage wird nie benutzt", "paketlager.holen(LAGER, plan[n], bereit)", "list(plan[n])"),
    ("broker", "nichts wird aufgehoben", "        n = paketlager.einlagern(", "        n = (lambda *a: 0)("),
    ("broker", "ohne Lock gleich ins Netz", '{ruf} --no-index -c /mnt/ein/gewohnt.txt || ', ""),
    ("broker", "Bau ersetzt Pakete der Ablage", "        if name in vergeben:\n            continue\n", ""),
    # Haertungsliste 116: neue Fassung daneben
    ("broker", "Aufbau nicht verglichen", "    anders = baum_abweichend(rev, ordner, fremde=True)\n", "    anders = []\n"),
    ("broker", "nach dem Einspielen nicht verglichen", "if fehler := _einspielung_pruefen(bau, stand):", 'if fehler := "":'),
    ("broker", "vorige Fassung kommt nicht zurueck", '_git("reset", "-q", "--keep", stand["vorher"], still=True)', '_git("status", still=True)'),
    ("broker", "oertliche Aenderung haelt auf", ' if p not in stand["alt"]]', "]"),
    ("broker", "Inhalt nicht verglichen", "        if h.hexdigest() != oid:\n", "        if False:\n"),
    ("broker", "Fremdes im Aufbau uebersehen", "    if fremde:\n", "    if False:\n"),
    ("um", "Grund der Abweisung vertauscht", '            if r.get("fassung"):\n', "            if False:\n"),
    ("aide", "Ablage: jeder Eigentuemer", "_dienst_benutzer(eig[0]) and (stat.S_ISLNK", "(stat.S_ISLNK"),
    ("aide", "Ablage: s-Bit egal", "(stat.S_ISLNK(eig[2]) or not eig[2] & 0o7002)", "True"),
    ("aide", "Ablage beliebig", "    if not _root_ordner_0700(CODE_ABLAGE):\n        return erg\n", ""),
    ("ui", "keine Vorpruefung", "return self._post({ aktion: 'pruefen' })", "return Promise.resolve({ ok: true, moeglich: true })"),
    ("ui", "Unmoegliches wird gestartet", "if (!d.moeglich) return fehler({ meldung: (d.gruende || []).join('; ') });", ""),
    ("ui", "keine Rueckfrage", "if (!window.confirm(frage)) { zurueck(); return; }", ""),
    ("ui", "Code fehlt im Aufruf", "nachweis: code }", "nachweis: '' }"),
    ("ui", "Schalter bleibt stehen", "function zurueck() { self.zeigen(self._stand); }", "function zurueck() { }"),
    ("ui", "Ausfall beendet die Beobachtung", "if (!d && this._beobachtet) return this._wieder();", ""),
    ("ui", "hoert nach dem Start auf zu fragen (DEV 2026-12-03)", "var wartet = !!this._beobachtet && !laeuft && lauf.kennung !== this._beobachtet;", "var wartet = false;"),
    ("ui", "fragt ewig nach einem verlorenen Vorgang", "if (wartet && ++this._ohneMeldung > OHNE_MELDUNG_MAX) {", "if (false) {"),
    ("ui", "Schalter frei, bis der Vorgang sich meldet", "laeuft || wartet;", "laeuft;"),
    ("ui", "fragt abgemeldet weiter", "if (self._beobachtet && (r.status", "if (false && (r.status"),
    ("ui", "Balken steht", "b.firstChild.style.width = Math.max(2, Math.min(100, lauf.prozent)) + '%';", "b.firstChild.style.width = '2%';"),
    ("ui", "Balken auch ohne Anteil", "b.style.display = hat ? '' : 'none';", ""),
    ("ui", "Kreis beginnt bei jeder Abfrage neu", "if (!el.querySelector('.vis-progress-bar')) {", "if (true) {"),
    ("ui", "keine Laufzeit", "fuelle('.csz-dauer', this.dauerText(lauf));", "fuelle('.csz-dauer', '');"),
    ("ui", "kein Paketstand", "fuelle('.csz-stand', this.standText(lauf));", "fuelle('.csz-stand', '');"),
    ("ui", "Paketname als Markup", "z.textContent = inhalt;", "z.innerHTML = inhalt;"),
    ("ui", "alter Vorgang wird gemeldet", "if (this._beobachtet && this._beobachtet === lauf.kennung) {", "if (lauf.kennung) {"),
    ("ui", "Fehler ohne Grund", "(lauf.fehler ? ': ' + lauf.fehler : '')", "''"),
    ("ui", "Beiseitegelegtes verschwiegen", "            if (weg.length) {", "            if (false) {"),
    ("ui", "kein drehender Kreis", "k.className = 'jv-pkg-spin';", "k.className = '';"),
    ("ui", "nicht abfragbar gilt als ungeschuetzt", "if (!d) return T('csz.st_fehler', 'Der Zustand ließ sich nicht abfragen.');", "if (!d) d = {};"),
    ("ui", "Schalter waehrend des Vorgangs frei", "cb.disabled = !d || laeuft || wartet;", "cb.disabled = !d || wartet;"),
]


def lauf(befehl, **extra):
    p = subprocess.run(befehl, capture_output=True, text=True, timeout=400, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **extra))
    return p.returncode, p.stdout


def probe(nr):
    art, titel, alt, neu = PROBEN[nr]
    rel, var, befehl = D[art]
    quelle = (REPO / rel).read_text(encoding="utf-8")
    if quelle.count(alt) != 1:
        return nr, "ANKER", f"{quelle.count(alt)}x gefunden"
    with tempfile.TemporaryDirectory() as t:
        kopie = Path(t) / Path(rel).name
        kopie.write_text(quelle.replace(alt, neu), encoding="utf-8")
        rc, aus = lauf(befehl, **{var: str(kopie)})
    fehl = re.findall(r"^\s+FAIL (.*)$", aus, re.M)
    # Nur ein FAIL zaehlt; ein Absturz ohne Bilanz ist keine Messung
    return nr, "beisst" if rc == 1 and fehl and re.search(r"(ERGEBNIS|Ergebnis): ", aus) else "STUMM", (fehl or aus.strip().splitlines()[-1:] or ["?"])[0][:110]


for b in (PY, UI):
    rc, aus = lauf(b)
    if rc != 0:
        print("ABBRUCH: Basislauf nicht gruen:", b[-1], rc, aus[-400:])
        sys.exit(2)
# Teillauf: GEGEN_CS_NUR=lager oder ein Teil des Probennamens (mit Komma getrennt)
NUR = [x for x in os.environ.get("GEGEN_CS_NUR", "").split(",") if x]
if NUR:
    PROBEN = [p for p in PROBEN if any(x == p[0] or x in p[1] for x in NUR)]
gut = 0
with concurrent.futures.ThreadPoolExecutor(max_workers=max(2, (os.cpu_count() or 4) // 2)) as pool:
    for nr, erg, text in pool.map(probe, range(len(PROBEN))):
        gut += erg == "beisst"
        print(f"  {erg:7} [{PROBEN[nr][0]}] {PROBEN[nr][1]}  -> {text}", flush=True)
print(f"\nErgebnis: {gut}/{len(PROBEN)} Verfaelschungen erkannt")
sys.exit(0 if PROBEN and gut == len(PROBEN) else 1)
