#!/usr/bin/env python3
"""Gegenprobe zu tests/test_mail_meldung.py.

Jede Probe sabotiert eine KOPIE von backend/ (in einem Wegwerf-Verzeichnis,
zusammen mit einer Kopie des Waechters) und laesst den Waechter dort laufen –
der Waechter rechnet REPO aus seinem eigenen Ort. Die Repo-Dateien werden nie
angefasst.

Erwartet je Probe: Exit 1 mit mindestens einem FAIL, nie Exit 2.
Vorab muss der Basislauf gegen die unveraenderte Kopie gruen sein.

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
WAECHTER = REPO / "tests" / "test_mail_meldung.py"
MM = "backend/mail_meldung.py"

# (Name, Datei relativ zum Repo, alt, neu, erwartete Trefferzahl von 'alt')
PROBEN = [
    # Schalter "E-Mail-Versand einschalten" (2026-11-29)
    ("Versand aus: Meldungen gehen trotzdem", MM,
     '    if quelle != "test" and not k.get("aktiv", True):', '    if False:', 1),
    ("Versand aus: auch die Testnachricht gesperrt", MM,
     '    if quelle != "test" and not k.get("aktiv", True):', '    if not k.get("aktiv", True):', 1),
    ("Versand aus: Systemmeldungen (root) laufen weiter", MM,
     '    an = k.get("aktiv", True) and "system" in k["quellen"]', '    an = "system" in k["quellen"]', 1),
    ("ohne MAIL_AKTIV gilt aus", MM,
     'aktiv = (roh.get("MAIL_AKTIV", "1") or "1").strip() != "0"',
     'aktiv = (roh.get("MAIL_AKTIV", "0") or "0").strip() != "0"', 1),
    ("Schalten wendet die Konfiguration nicht an", MM,
     '    if installiert():\n        erg = anwenden()\n        if not erg.get("ok"):\n            return erg\n    erg = antwort(True, m)',
     '    erg = antwort(True, m)', 1),
    ("Broker schaltet bei jedem wahren Wert ein", "backend/broker/meta.py",
     'mail_meldung.aktiv_setzen(args.get("an") is True)', 'mail_meldung.aktiv_setzen(bool(args.get("an")))', 1),
    ("Empfaengerpruefung offen", MM, 'if not _ADRESSE.match(t):', 'if False:', 1),
    ("Relay ohne Zeichenpruefung", MM, 'if not m or not _HOST.match(m.group(1)):', 'if not m:', 1),
    ("unbekannte Quelle erlaubt", MM, '        if w not in QUELLEN:\n            return [], Meldung("quelle_unbekannt"',
     '        if False:\n            return [], Meldung("quelle_unbekannt"', 1),
    ("Code wieder verlangt (Speichern)", "backend/broker/meta.py",
     '            fehler = f1 or f2 or f3 or f4 or f5 or f6 or f7 or f8\n',
     '            fehler = f1 or f2 or f3 or f4 or f5 or f6 or f7 or f8 or (_nachweis(args, by, op, audit_key, peer) or {}).get("error")\n', 1),
    ("Code wieder verlangt (Einrichten)", "backend/broker/meta.py",
     '        if aktion == "einrichten":\n            erg = mail_meldung.einrichten()',
     '        if aktion == "einrichten":\n            if _nachweis(args, by, op, audit_key, peer):\n                return {"ok": False}\n            erg = mail_meldung.einrichten()', 1),
    ("Absender wird nicht gespeichert", "backend/broker/meta.py",
     '"MAIL_ABSENDER": absender,', '', 1),
    ("Absender ungeprueft", MM, '    if t and not _ABSENDER.match(t):\n        return "", Meldung("absender_ungueltig"',
     '    if False:\n        return "", Meldung("absender_ungueltig"', 1),
    ("Absender wieder mit Punktpflicht", MM, '    if t and not _ABSENDER.match(t):', '    if t and not _ADRESSE.match(t):', 1),
    ("Name/Betreff mit Steuerzeichen", MM, '    if not t.isprintable():', '    if False:', 1),
    ("Umschlag-Absender fest", MM, '    r = _lauf([SENDMAIL, "-oi", "-f", _absender_adresse(k, fqdn), "--"]',
     '    r = _lauf([SENDMAIL, "-oi", "-f", "jarvis@" + fqdn, "--"]', 1),
    ("Betreff-Anfang fest", MM, '    praefix = (k.get("betreff") or VORGABE_BETREFF).replace("{server}", kurz)',
     '    praefix = VORGABE_BETREFF.replace("{server}", kurz)', 1),
    ("{server} nicht ersetzt", MM, '    name = (k.get("absender_name") or VORGABE_NAME).replace("{server}", kurz)',
     '    name = (k.get("absender_name") or VORGABE_NAME)', 1),
    ("Audit ohne Werte", "backend/broker/meta.py",
     '                     info=str(erg.get("gespeichert", ""))[:300], peer=peer)', '                     peer=peer)', 1),
    ("Postfix lauscht nach aussen", MM, '"inet_interfaces = loopback-only",', '"inet_interfaces = all",', 1),
    ("jeder darf abgeben", MM, '"authorized_submit_users = root",', '"authorized_submit_users = static:anyone",', 1),
    ("SMTP-Eingang bleibt an", MM, 'r2 = _lauf(["postconf", "-M#", "smtp/inet"], timeout=20)',
     'r2 = Erg_ok = type("E", (), {"returncode": 0, "stderr": ""})()', 1),
    ("Relay wird ignoriert", MM, '"relayhost = %s" % relay,', '"relayhost = ",', 1),
    ("root immer an die Empfaenger", MM,
     # seit 2026-11-29 steht die Bedingung in `an` (Schalter E-Mail-Versand)
     'an = k.get("aktiv", True) and "system" in k["quellen"] and k["empfaenger"]',
     'an = k.get("aktiv", True) and k["empfaenger"]', 1),
    ("fremde root-Zeile bleibt wirksam", MM, '            z = _AUSKOMMENTIERT + z\n', "            pass\n", 1),
    ("Quelle aus wird trotzdem gesendet", MM,
     '    if quelle != "test" and quelle not in k["quellen"]:', '    if False:', 1),
    ("keine Drosselung", MM, '    if d["anzahl"] >= GRENZE_JE_STUNDE.get(quelle, 10):', '    if False:', 1),
    ("Zurueckgehaltenes verschwiegen", MM, "    if unterdrueckt:\n        kopf +=", "    if False:\n        kopf +=", 1),
    ("Sicherheitsmail mit Inhalt", MM, '("Anzahl", "anzahl"), ("Betroffene Konten", "konten")]',
     '("Anzahl", "anzahl"), ("Betroffene Konten", "konten"), ("Text", "snippet")]', 1),
    ("Feldwerte mehrzeilig", MM, '    return re.sub(r"[\\r\\n\\t]+", " ", str(s or "")).strip()[:n]',
     '    return str(s or "")[:n]', 1),
    ("AIDE erklaert jede gemerkte Datei", MM,
     '        return _sha(_p(pfad).read_bytes()) == soll', "        return True", 1),
    ("Ueberwachung meldet nicht", "backend/ueberwachung.py", "    mail_melden(meldungen, zustand, vorher)\n", "", 1),
    ("AIDE-Abgleich meldet nicht", "backend/aide_abgleich.py", "    mail_melden(z)\n    # Ein interner Fehler", "    # Ein interner Fehler", 1),
    ("Dienst reicht beliebige Felder weiter", "backend/sicherheit_mail.py",
     "    for f in FELDER:\n        w = felder.get(f)", "    for f in felder:\n        w = felder.get(f)", 1),
    ("Sperre nicht gemeldet", "backend/security_guard.py",
     '        _mail("konto_gesperrt_angriff", benutzer=user, kanal=channel,', '        print("konto_gesperrt_angriff", user, channel,', 1),
    ("Update startet Broker nicht fuer Mailmodul", "backend/update_manager.py",
     '"backend/mail_meldung.py", ', "", 1),
    ("6j aus /opt/jarvis statt Broker-Kopie", "start_jarvis_root.sh",
     'MAIL_PROG="$CODE_DIR/backend/mail_meldung.py"', 'MAIL_PROG="/opt/jarvis/backend/mail_meldung.py"', 1),
    ("6j installiert nie", "start_jarvis_root.sh",
     "MAIL_AKTION=--anwenden; else MAIL_AKTION=--einrichten", "MAIL_AKTION=--anwenden; else MAIL_AKTION=--anwenden", 1),
    ("Mails immer deutsch", MM, '    for s in _RUECKFALL.get(sprache, ("de",)):', '    for s in ("de",):', 1),
    ("Sprache nie gelesen", MM, '    sprache = roh.get("MAIL_SPRACHE", "de")', '    sprache = "de"', 1),
    ("Ueberwachung nimmt Journaltext", "backend/ueberwachung.py",
     '            zeilen.append((stufe, "%s: %s" % (etikett, mm.befund_text(b, sp, marke))))',
     '            zeilen.append((stufe, roh))', 1),
    ("Kopf der Mail fest deutsch", MM, '"%s: %s" % (text("mvm.kopf_art", "Art", sp), quelle_name(quelle, sp)), ""]',
     '"Art: %s" % quelle_name(quelle, sp), ""]', 1),
    ("Speichern verwirft die Sprache", "backend/broker/meta.py", '"MAIL_SPRACHE": sprache,\n', '', 1),
    ("i18n nicht in der Broker-Kopie", "deploy/security/broker_installieren.sh",
     "        backend deploy start_jarvis_root.sh jarvis.service $I18N_DATEIEN 2>/dev/null \\",
     "        backend deploy start_jarvis_root.sh jarvis.service 2>/dev/null \\", 1),
    ("Update startet Broker nicht fuer i18n", "backend/update_manager.py",
     '"frontend/js/i18n.js", "frontend/js/i18n_fr.js", "frontend/js/i18n_nl.js"', '', 1),
    ("0c ohne Schleifensperre", "start_jarvis_root.sh", "        export JARVIS_BROKER_NACHINSTALL=1\n", "", 1),
    ("Installer ohne Vermerk", "deploy/security/broker_installieren.sh",
     'json.dump({"quelle": quelle, "commit": commit, "hash": h, "installer": installer,',
     'json.dump({"quelle": quelle, "commit": commit, "hash": h,', 1),
    ("Rueckmeldung als fester Satz", MM,
     '        return antwort(True, Meldung("kein_empfaenger", "Kein Empfänger eingetragen"), gesendet=False)',
     '        return {"ok": True, "gesendet": False, "meldung": "Kein Empfänger eingetragen"}', 1),
    ("Absenderfehler ohne Kennung", MM,
     '        return "", Meldung("absender_ungueltig", "Keine gültige Absenderadresse: %s" % t[:80], wert=t[:80])',
     '        return "", "Keine gültige Absenderadresse: %s" % t[:80]', 1),
    ("Kanal wieder deutsch", "backend/main.py", 'kanal="anmeldung", konten=lage["konten"])',
     'kanal="Anmeldung", anzahl="%s Konten" % lage["konten"])', 1),
    ("Kanal nicht uebersetzt", MM, '            w = text("mvm.kanal_" + w, w, sp)', '            pass', 1),
    ("Auto-Sperre mit Befehlstext", "backend/security_guard.py",
     '_mail("konto_gesperrt_verstoss", benutzer=user, kanal=channel, muster=kind, ip=ip)',
     '_mail("konto_gesperrt_verstoss", benutzer=user, kanal=channel, muster=kind, ip=ip, detail=detail)', 1),
    # Serverueberwachung darf Mails abgeben (DEV 2026-11-26: maildrop read-only)
    ("Ueberwachungs-Drop-in nicht geschrieben", MM,
     '    g_ueberw = _atomar(_p(UEBERW_DROPIN), UEBERW_DROPIN_TEXT, 0o644)\n', '    g_ueberw = False\n', 1),
    ("Drop-in ohne daemon-reload", MM, '    if g_drop or g_ueberw:\n', '    if g_drop:\n', 1),
    ("Drosselzustand nicht freigegeben", MM,
     '"ReadWritePaths=-%s -%s\\n" % (MAILDROP, ZUSTAND_DIR))', '"ReadWritePaths=-%s\\n" % MAILDROP)', 1),
    ("Drop-in an der falschen Unit", MM, 'jarvis-ueberwachung.service.d/81-jarvis-mail.conf',
     'jarvis-ueberwachung.timer.d/81-jarvis-mail.conf', 1),
    # Herkunft der Sicherheitsmeldung (Befund DEV 2026-11-27: Testlauf mailte echt)
    ("Sicherheitsmeldung von jedem Prozess", "backend/broker/meta.py",
     '    if op == "broker.mail_melden":\n        ok, grund = vom_dienst(peer)\n',
     '    if op == "broker.mail_melden":\n        ok, grund = True, ""\n', 1),
    ("Einheit per Suffix statt exakt", "backend/broker/meta.py",
     '        if p.rstrip("/") == DIENST_CGROUP:', '        if p.endswith("jarvis.service"):', 1),
    # Befund Mythos 5.2, N8: gleichnamige Benutzer-Einheit des Dienstbenutzers
    ("nur letzter Pfadteil statt voller Pfad", "backend/broker/meta.py",
     '        if p.rstrip("/") == DIENST_CGROUP:',
     '        if p.rstrip("/").rsplit("/", 1)[-1] == "jarvis.service":', 1),
    ("unlesbare cgroup gilt als Dienst", "backend/broker/meta.py",
     '        return False, "cgroup von pid %d nicht lesbar', '        return True, "cgroup von pid %d nicht lesbar', 1),
    ("Aufrufer ohne PID durchgelassen", "backend/broker/meta.py",
     '            return False, "Aufrufer ohne PID"', '            return True, ""', 1),
    ("root-Ausweichweg blind angenommen", "backend/broker/meta.py",
     "        pid = os.getpid()\n", '        return True, ""\n', 1),
    ("Abweisung ohne Audit", "backend/broker/meta.py",
     '            policy.audit(by, op, str(args.get("art", ""))[:40], "abgewiesen",\n'
     '                         detail="nicht vom Dienst: " + grund, peer=peer)\n', "", 1),    # Letzte Mail an die bisherigen Empfaenger (Betreiberentscheid 2026-12-22)
    ("Ausschalten ohne Mitteilung", "backend/broker/meta.py",
     'abschied = mail_meldung.aenderung_melden({"aktiv": args.get("an") is True}, by, peer)',
     'abschied = {"weiter": True}', 1),
    ("Speichern ohne Mitteilung", "backend/broker/meta.py",
     'abschied = mail_meldung.aenderung_melden({"empfaenger": empf, "relay": relay, "quellen": quellen},\n'
     '                                                     by, peer)', 'abschied = {"weiter": True}', 1),
    ("Mitteilung erst NACH dem Ausschalten", "backend/broker/meta.py",
     '            abschied = mail_meldung.aenderung_melden({"aktiv": args.get("an") is True}, by, peer)\n'
     '            if not abschied.get("weiter"):\n'
     '                return _abschied_abgewiesen(mail_meldung, abschied, by, op, audit_key, peer)\n'
     '            erg = mail_meldung.aktiv_setzen(args.get("an") is True)',
     '            erg = mail_meldung.aktiv_setzen(args.get("an") is True)\n'
     '            abschied = mail_meldung.aenderung_melden({"aktiv": args.get("an") is True}, by, peer)', 1),
    ("Mitteilung an die NEUEN Empfaenger", MM,
     '    r = _lauf([SENDMAIL, "-oi", "-f", absender, "--"] + alt["empfaenger"],',
     '    r = _lauf([SENDMAIL, "-oi", "-f", absender, "--"] + (neu["empfaenger"] or alt["empfaenger"]),', 1),
    ("Drossel laesst Aenderung durch", MM,
     '        return {"weiter": False, "noetig": True, "ok": False, "code": "aenderung_gedrosselt",',
     '        return {"weiter": True, "noetig": True, "ok": False, "code": "aenderung_gedrosselt",', 1),
    ("Drossel mit Vorgabegrenze", MM, '                    "aenderung": GRENZE_AENDERUNG}', '                    }', 1),
    ("gescheiterte Mitteilung blockiert", MM,
     '        return {"weiter": True, "noetig": True, "ok": False, "code": "abschied_fehler",\n'
     '                "fehler": eintrag["fehler"]',
     '        return {"weiter": False, "noetig": True, "ok": False, "code": "abschied_fehler",\n'
     '                "fehler": eintrag["fehler"]', 1),
    ("Relay-Wechsel ohne Warten", MM, '    if any(f == "relay" for f, _, _ in liste):', '    if False:', 1),
    ("aeltere Nachricht zaehlt als haengend", MM,
     'and float(d.get("arrival_time") or 0) >= int(seit)):', 'and float(d.get("arrival_time") or 0) >= 0):', 1),
    ("Abwahl einer Art nicht erkannt", MM, '    if weg:\n', '    if False:\n', 1),
    ("Ausschalten nicht erkannt", MM,
     '    if alt.get("aktiv", True) and not neu.get("aktiv", True):', '    if False:', 1),
    ("Relay-Wechsel nicht erkannt", MM,
     '    if (alt.get("relay") or "") != (neu.get("relay") or ""):', '    if False:', 1),
    ("Empfaenger nach Reihenfolge verglichen", MM,
     '    if sorted(a_e) != sorted(n_e):', '    if (alt.get("empfaenger") or []) != (neu.get("empfaenger") or []):', 1),
    ("Mitteilung trotz Versand aus", MM,
     '    if not liste or not alt.get("aktiv", True) or not alt["empfaenger"]',
     '    if not liste or not alt["empfaenger"]', 1),
    ("Aufrufer nicht genannt", MM, 'aufrufer=_einzeilig(aufrufer, 200) or "?")]', 'aufrufer="?")]', 1),
    ("Ergebnis nicht in der Antwort", "backend/broker/meta.py",
     '            erg["abschied"] = {"ok": bool(abschied.get("ok"))', '            _weg = {"ok": bool(abschied.get("ok"))', 1),
    ("Endpunkt verwirft das Ergebnis", "backend/main.py",
     '"abschied": res.get("abschied") if', '"abschied_": res.get("abschied") if', 1),
]


def lauf(wurzel: Path) -> tuple[int, int, str]:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run([sys.executable, str(wurzel / "tests" / "test_mail_meldung.py")],
                       env=env, capture_output=True, text=True, timeout=180, cwd=str(wurzel))
    return p.returncode, len(re.findall(r"^\s*FAIL ", p.stdout, re.M)), p.stdout + p.stderr


def main() -> int:
    if not WAECHTER.is_file():
        print("ABBRUCH: Waechter fehlt")
        return 2
    tmp = Path(tempfile.mkdtemp(prefix="gegen_mail_"))
    try:
        (tmp / "tests").mkdir()
        shutil.copy2(WAECHTER, tmp / "tests" / WAECHTER.name)
        shutil.copytree(REPO / "backend", tmp / "backend",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        shutil.copy2(REPO / "start_jarvis_root.sh", tmp / "start_jarvis_root.sh")
        (tmp / "deploy" / "security").mkdir(parents=True)
        shutil.copy2(REPO / "deploy/security/broker_installieren.sh", tmp / "deploy/security/broker_installieren.sh")
        # Der Waechter liest die Unit der Serverueberwachung (ProtectSystem, seit 2026-11-26)
        shutil.copy2(REPO / "deploy/security/system_haertung.sh", tmp / "deploy/security/system_haertung.sh")
        (tmp / "frontend" / "js").mkdir(parents=True)
        for f in ("i18n.js", "i18n_fr.js", "i18n_nl.js"):
            shutil.copy2(REPO / "frontend/js" / f, tmp / "frontend/js" / f)
        original = {}
        for _, datei, alt, _, soll in PROBEN:
            text = original.setdefault(datei, (REPO / datei).read_text(encoding="utf-8"))
            n = text.count(alt)
            if n != soll:
                print("ABBRUCH: Anker in %s %dx gefunden (erwartet %d): %r" % (datei, n, soll, alt[:70]))
                return 2
        rc, fails, aus = lauf(tmp)
        if rc != 0 or fails:
            print("ABBRUCH: Basislauf nicht gruen (Exit %d, %d FAIL)\n%s" % (rc, fails, aus[-1500:]))
            return 2
        print("Basislauf gruen")
        stumm = 0
        for name, datei, alt, neu, _ in PROBEN:
            ziel = tmp / datei
            ziel.write_text(original[datei].replace(alt, neu), encoding="utf-8")
            try:
                rc, fails, aus = lauf(tmp)
            finally:
                ziel.write_text(original[datei], encoding="utf-8")
            if rc == 1 and fails:
                print("  BEISST  %-42s %d FAIL" % (name, fails))
            else:
                stumm += 1
                print("  STUMM   %-42s Exit %d, %d FAIL" % (name, rc, fails))
                print("          " + "\n          ".join(aus.strip().splitlines()[-4:]))
        print("\nERGEBNIS: %d/%d Proben beissen" % (len(PROBEN) - stumm, len(PROBEN)))
        return 1 if stumm else 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
