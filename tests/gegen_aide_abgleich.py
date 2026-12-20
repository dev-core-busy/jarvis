#!/usr/bin/env python3
"""Gegenprobe zu tests/test_aide_abgleich.py: beisst der Waechter?

Jede Probe sabotiert eine KOPIE von backend/aide_abgleich.py in einem
Wegwerf-Verzeichnis; der Waechter laedt sie ueber JARVIS_AIDE_ABGLEICH_MODUL.
Proben mit fuenftem Feld sabotieren eine Kopie eines ANDEREN Moduls
(eigene_dateien, Policy, Freigabe, Daemon); der Waechter laedt sie ueber
JARVIS_AIDE_ERSATZ an Stelle des Originals.
Die Repo-Datei wird nie angefasst – ein abgebrochener Lauf hinterlaesst keinen
Rueckstand im Arbeitsbaum.

Erwartet je Probe: Waechter Exit 1 (Befund). Exit 0 = Probe beisst NICHT,
Exit 2 = Waechter konnte nicht laufen (zaehlt ebenfalls nicht als Biss).
Vorab muss der Basislauf gegen die unveraenderte Kopie gruen sein.

Exit 0 = alle Proben beissen, 1 = mindestens eine stumm, 2 = konnte nicht laufen.
"""

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MODUL = REPO / "backend" / "aide_abgleich.py"
# Zielmodule der Proben mit fuenftem Feld: Kurzname -> (Modulname, Datei)
ZIELE = {
    "ed": ("backend.eigene_dateien", REPO / "backend" / "eigene_dateien.py"),
    "policy": ("backend.broker.policy", REPO / "backend" / "broker" / "policy.py"),
    "freigabe": ("backend.broker.freigabe", REPO / "backend" / "broker" / "freigabe.py"),
    "daemon": ("backend.broker.daemon", REPO / "backend" / "broker" / "daemon.py"),
    "ki": ("backend.aide_ki", REPO / "backend" / "aide_ki.py"),
    "hand": ("backend.hand_aenderung", REPO / "backend" / "hand_aenderung.py"),
    "meta": ("backend.broker.meta", REPO / "backend" / "broker" / "meta.py"),
}
WAECHTER = REPO / "tests" / "test_aide_abgleich.py"

# (Name, alt, neu, erwartete Trefferzahl von 'alt')
PROBEN = [
    # Journal, Rechte am Arbeitsstand, Eingriffe von Hand (DEV/ECHT 03.12.2026)
    ("Journal: nie erklaert", 'if art in ("neu", "entfernt") and _JOURNAL_ABBRUCH.match(pfad):', "if False:", 1),
    ("Journal: Inhalt egal", '            return f.read(8) == b"LPKSHHRH"\n', "            return True\n", 1),
    ("Journal: ausfuehrbar egal", "not _root_konto(e[0]) or not _ohne_ausfuehrung(pfad):\n        return False\n    try:\n"
     "        with open(_p(pfad), \"rb\") as f:\n            return f.read(8)",
     "not _root_konto(e[0]):\n        return False\n    try:\n        with open(_p(pfad), \"rb\") as f:\n            return f.read(8)", 1),
    ("Journal: jeder Name", 'r"@[0-9a-f]{16}-[0-9a-f]{16}\\.journal~$")', 'r".*|.*journal~$")', 1),
    ("Arbeitsstand: Rechte egal", 'if merkmale & {"p", "A"} and art == "geaendert" and \\', "if False and \\", 1),
    ("Arbeitsstand: Rechte immer Mail", 'merkmale & {"u", "g", "l", "X", "E"}):\n        return False',
     'merkmale & {"p", "u", "g", "l", "X", "E"}):\n        return False', 1),
    ("Arbeitsstand: Eigentuemer egal", 'merkmale & {"u", "g", "l", "X", "E"}):\n        return False',
     'merkmale & {"l", "X", "E"}):\n        return False', 1),
    ("Hand: Vermerk ohne Wirkung", "            hv = _hand_vermerk(e, k)\n", "            hv = None\n", 1),
    ("Hand: Zugang und Pruefung still", 'return [g for g in z.get("vermerkt") or [] if g.get("heikel")]', "return []", 1),
    ("Hand: jeder Eingriff gemeldet", 'return [g for g in z.get("vermerkt") or [] if g.get("heikel")]', 'return z.get("vermerkt") or []', 1),
    ("Hand: eine Zeile je Sitzung", 'wer = re.sub(r"\\b(?:einheit|sitzung)=\\S+\\s*", "", v["wer"]).strip()', 'wer = v["wer"] + str(len(liste))', 1),
    ("Hand: zweite Meldung", 'return bool(heikel - set(_gemeldet_lesen().get("offen") or [])), None', "return bool(heikel), None", 1),
    # Laufzeit des Servers (ECHT 04.12.2026)
    ("Umzug: Pruefsumme egal", 'return attrs[12:13] == "." and attrs[2:3] == "="', "return True", 1),
    ("Umzug: nie erklaert", 'return attrs[12:13] == "." and attrs[2:3] == "="', "return False", 1),
    ("Warteschlange: Rechte egal", "            not eig[2] & 0o7077 and typ ==", "            typ ==", 1),
    ("Warteschlange: jeder Name", "(?:/[0-9A-F]{9,14})?$", "(?:/.*)?$", 1),
    ("PID-Datei: ohne master.cf", 'm.group("name") in _postfix_dienste() and _ohne', "_ohne", 1),
    ("Verlauf: auch .bashrc", "(?:bash_history|python_history", "(?:bash_history|bashrc|python_history", 1),
    ("Audit-Regeln: ohne Nachrechnen", "if soll and soll == _klein_lesen(_p(pfad)) else None", "if soll else None", 1),
    ("Audit-Regeln: Reihenfolge", '[(0, int(t), "") if t.isdigit()', '[(2, int(t), "") if t.isdigit()', 1),
    ("Audit-Protokoll: auch ohne Drehung", 'if gedreht >= float(k.get("basis_zeit") or 0) > 0 else None', "if True else None", 1),
    ("Einheit: Text egal", "return text if text and text in _einheiten_vorlagen(k) else None", "return text if text else None", 1),
    # Umbenannte Einheit jarvis-ausgang-namen -> ausgangsfilter (2026-12-08)
    ("Einheit: nur jarvis-", "(?P<name>(?:jarvis-[a-z0-9-]+|ausgangsfilter)\\.", "(?P<name>jarvis-[a-z0-9-]+\\.", 1),
    ("Umbenannt: jeder Name", 'nach = _UMBENANNT.get(m.group("name"))', 'nach = "ausgangsfilter.service"', 1),
    ("Umbenannt: alte noch da egal", "if not nach or os.path.lexists(_p(pfad)):", "if not nach:", 1),
    ("Umbenannt: Nachfolger egal", '        if not text:\n            return None\n        if not m.group("ziel"):\n            return "Einheit umbenannt',
     '        if not m.group("ziel"):\n            return "Einheit umbenannt', 1),
    ("Umbenannt: WantedBy egal", '% nach if typ == "l" and \\\n            re.search(r"(?m)^WantedBy=%s$" % re.escape(m.group("ziel")), text) else None',
     '% nach if typ == "l" else None', 1),
    ("Umbenannt: Art egal", 'return "Einheit umbenannt in %s (signiertes Skript)" % nach if typ == "f" else None',
     'return "Einheit umbenannt in %s (signiertes Skript)" % nach', 1),
    ("Einheit: Skript unsigniert", ' or _git_blob(_p(KOPIE + "/" + rel)) != blob', "", 1),
    ("Einheit: Verweisziel egal", 'if typ == "l" and ziel == datei and', 'if typ == "l" and', 1),
    ("Code-Schutz: Ablage mit Inhalt", ' and _klein_lesen(_p(pfad), 64) == "{}\\n"', "", 1),
    # KI-Pruefung
    ("KI: Mail wartet nicht", 'return False, None   # erst die KI-Pruefung, dann (vielleicht) die Mail', "pass", 1),
    ("KI: Schranke egal", "bool(o[\"ki\"]) and _ki().darf_freigeben(o)", "bool(o[\"ki\"])", 1),
    ("KI: Begruendung egal", 'return o["ki_harmlos"] and bool(o["ki"]) and', 'return o["ki_harmlos"] and', 1),
    ("KI: Wahrheitswert egal", '{"harmlos": u.get("harmlos") is True, "zeit"', '{"harmlos": bool(u.get("harmlos")), "zeit"', 1),
    ("KI: Kennung egal", 'z.get("kennung") != kennung or (z.get("ki") or {}).get("stand") != "wartet":\n            return {"ok": False, "fehler": "Kein wartender',
     '(z.get("ki") or {}).get("stand") != "wartet":\n            return {"ok": False, "fehler": "Kein wartender', 1),
    ("KI: auch nach der Frist", 'kennung or (z.get("ki") or {}).get("stand") != "wartet":', "kennung:", 1),
    ("KI: Urteile vergessen", "            _ki_urteile_schreiben(bekannt)\n", "", 1),
    ("KI: Urteile ueberleben die Uebernahme", '"uebernommen", wer, _jetzt()\n    _ki_urteile_schreiben({})\n', '"uebernommen", wer, _jetzt()\n', 1),
    ("KI: uebernimmt mit offenem Rest", 'if not z["offen_anzahl"] and not z.get("grund"):', 'if not z.get("grund"):', 1),
    ("KI: uebernimmt nie", 'if not z["offen_anzahl"] and not z.get("grund"):', "if False:", 1),
    ("KI: Frist egal", ' or float(ki.get("bis") or 0) > _jetzt() + 5:', ":", 1),
    ("KI: nachfassen ohne Mail", "Mail ohne Einschaetzung\")\n    mail_melden(z)\n", "Mail ohne Einschaetzung\")\n", 1),
    ("KI: wartet ohne Zeitgeber", 'and not _frist_stellen(z["kennung"]):', "and False:", 1),
    ("KI: Massenaenderung gefragt", "if len(fragen) > ki.MAX_EINTRAEGE or", "if False or", 1),
    ("KI: Belege bleiben liegen", '    z.pop("belege", None)\n    for o in', "    for o in", 1),
    ("Mail: ein Pfad je Zeile", 'o.get("ki") or ""), []).append', 'o.get("ki") or o.get("pfad")), []).append', 1),
    ("Schranke: /etc frei", "|boot|etc|efi", "|boot|efi", 1, "ki"),
    ("Schranke: Programme frei", 'r"^/(?:usr|bin|', 'r"^/(?:bin|', 1, "ki"),
    ("Schranke: Jarvis frei", "|run|opt/jarvis|", "|run|", 1, "ki"),
    ("Schranke: Heimatverzeichnis frei", 'r"|^/(?:root|home/[^/]+)/(?:bin', 'r"|^/(?:nie)/(?:bin', 1, "ki"),
    ("Schranke: Cron frei", "(?:cron|at|anacron|incron)", "(?:nie)", 1, "ki"),
    ("Schranke: ausfuehrbar frei", "not st.st_mode & 0o7113", "not st.st_mode & 0o0002", 1, "ki"),
    ("Schranke: Verweis frei", "        st = os.lstat(_p(pfad))\n    except OSError:\n        return False\n    if stat.S_ISDIR",
     "        return True\n    except OSError:\n        return False\n    if stat.S_ISDIR", 1, "ki"),
    ("Schranke: Rechtewechsel frei", 'if art == "geaendert" and _RECHTE & set(attrs[1:]):', "if False:", 1, "ki"),
    ("Schranke: Protokoll weg frei", 'return not pfad.startswith("/var/log/") and attrs', "return attrs", 1, "ki"),
    ("Schranke: entfernt, aber noch da", " and not os.path.lexists(_p(pfad))", "", 1, "ki"),
    ("Schranke: '..' erlaubt", ' or ".." in pfad.split("/")', "", 1, "ki"),
    ("Schalter AIDE_KI egal", 'return not wert or wert[-1] != "aus"', "return True", 1, "ki"),
    ("Belege: Geheimnisse offen", 'return _GEHEIM.sub(r"\\1***", text)[:n]', "return text[:n]", 1, "ki"),
    ("Belege: jederzeit", "if any(abs(t - z) <= FENSTER_S for z in zeiten))", "if True)", 1, "ki"),
    ("Dienst: eine Antwort genuegt", '"harmlos": a[0] and b[0]', '"harmlos": a[0] or b[0]', 1, "ki"),
    ("Dienst: nicht genannt = harmlos", "eins.get(n, (False, \"\")), zwei.get(n, (False, \"\"))", "eins.get(n, (True, \"x\")), zwei.get(n, (True, \"x\"))", 1, "ki"),
    ("Dienst: doppelt beurteilt, milder", 'if u["nr"] in aus and not aus[u["nr"]][0]:', "if False:", 1, "ki"),
    ("Hand: s-Bit still", " or (\n            eig is not None and stat.S_ISREG(eig[2]) and bool(eig[2] & 0o6002))", "", 1),
    ("Hand: Inhalt ohne Pruefsummen", 'if art == "geaendert" and "H" in merkmale and not (alt and neu):', "if False:", 1),
    ("Hand: ohne Broker-Uebergaenge", "(ed.lesen().get(pfad, []) if pfad in ed.PFADE else [])", "[]", 1),
    ("Hand: Ausgangsfilter still", '|ausgangsfilter)[.@]"', ')[.@]"', 1, "hand"),
    ("Hand: Ausgangsfilter ohne Trenner", '|ausgangsfilter)[.@]"', '|ausgangsfilter)"', 1, "hand"),
    ("Hand: Kette egal", "            if weiter == neu:\n", "            if True:\n", 1, "hand"),
    ("Hand: Anfang egal", "    gesehen, offen = {alt}, [alt]\n", "    gesehen, offen = set(kanten), list(kanten)\n", 1, "hand"),
    ("Hand: Zustand danach egal", 'if letzter.get("nachher") != ist or (', "if (", 1, "hand"),
    ("Hand: alter Vermerk gilt ewig", ' and float(u.get("zeit") or 0) > seit]', "]", 1, "hand"),
    ("Hand: gescheiterter Befehl unvermerkt", "    # Auch nach einem gescheiterten Befehl: was er geaendert hat, gehoert vermerkt\n",
     "    if rc:\n        return rc\n", 1, "hand"),
    ("Hand: Pfad / erlaubt", ' or p == "/" for p in pfade', " for p in pfade", 1, "hand"),
    ("Hand: Verzeichnis ohne Inhalt", 'if aus[pfad] and aus[pfad][0] == "d":', "if False:", 1, "hand"),
    ("Hand: Liste heikler Dateien leer", 'r"^/etc/(?:passwd|shadow|group|gshadow|subuid|subgid)-?$"\n    r"|^/etc/(?:sudoers',
     'r"^/etc/(?:passwd|shadow|group|gshadow|subuid|subgid)-?$"\n    r"|^/nie/(?:sudoers', 1, "hand"),
    # Arbeitsstand eines Entwicklungsservers (DEV 02.12.2026)
    ("Arbeitsstand: auch in Produktion", '    return quelle == "lokal"\n', "    return True\n", 1),
    ("Arbeitsstand: erste QUELLE-Zeile gilt", "                quelle = m.group(1)\n",
     "                quelle = quelle or m.group(1)\n", 1),
    ("Arbeitsstand: broker.conf egal wem", "    if not _root_privat(pfad, 0o022):\n        return False\n    quelle",
     "    if not pfad.exists():\n        return False\n    quelle", 1),
    ("Arbeitsstand: nie erkannt", "            if _arbeitsstand(e, k):", "            if False:", 1),
    ("Arbeitsstand: gilt als erklaert", "            offen.append(o)\n",
     '            if not o.get("arbeitsstand"):\n                offen.append(o)\n', 1),
    ("Arbeitsstand: trotzdem Mail", 'if not jetzt and "abdruecke" in z:', "if False:", 1),
    ("Arbeitsstand: im Abdruck", ' for o in offen if not o.get("arbeitsstand")})', " for o in offen})", 1),
    ("Arbeitsstand: in der Mailliste", '[o for o in (z.get("offen") or []) if not o.get("arbeitsstand")]',
     '(z.get("offen") or [])', 1),
    ("Arbeitsstand: im Betreff gezaehlt", ' - int(z.get("arbeitsstand") or 0)\n', "\n", 1),
    ("Arbeitsstand: vor echten Befunden", 'len(rang) + 1 if o.get("arbeitsstand") else', '-1 if o.get("arbeitsstand") else', 1),
    ("Arbeitsstand: s-Bit egal", "eig[2] & 0o7002 or", "eig[2] & 0o0002 or", 1),
    ("Arbeitsstand: data/ zaehlt mit", 'return oben != "data/" and any(', "return any(", 1),
    ("Arbeitsstand: jeder Ordner", 'any(r.startswith(oben) for r in k["baum"])', "True", 1),
    ("Arbeitsstand: Kopie ungeprueft", "        return _kopie_wie_installiert(k)\n", "        return True\n", 1),
    ("Arbeitsstand: signierte Quelle", '    if not pfad.startswith("/opt/jarvis/"):\n        return False\n    rel = pfad[len("/opt/jarvis/"):]',
     "    rel = _code_rel(pfad)\n    if rel is None:\n        return False", 1),
    # Von Paketskripten erzeugt: ucf und AppArmor (ECHT 01.12.2026)
    ("ucf: Pruefsumme egal", '("Konfiguration von %s (ucf-Stand)" % paket) if _md5_datei(_p(pfad)) == soll else None',
     '("Konfiguration von %s (ucf-Stand)" % paket) if True else None', 1),
    ("ucf: Register egal", "and teile[1] in pakete:\n                aus[teile[1]] = (teile[0], pakete[teile[1]])",
     ":\n                aus[teile[1]] = (teile[0], pakete.get(teile[1], \"lo-common\"))", 1),
    ("ucf: Schreibrecht egal", "or not _root_konto(e_[0]) or not _ohne_ausfuehrung(pfad):",
     "or not _root_konto(e_[0]):", 1),
    ("ucf: nicht geladen", '"ucf": ucf_laden(),', '"ucf": {},', 1),
    ("ucf: nicht eingehaengt", "ucf = _ucf_erklaert(pfad, k)", "ucf = None", 1),
    ("AppArmor: nicht eingehaengt", "aa = _apparmor_erklaert(art, pfad, k)", "aa = None", 1),
    ("AppArmor: Zusatzdatei mit Inhalt", "if art != \"neu\" or st.st_size != 0 or", "if art != \"neu\" or", 1),
    ("AppArmor: Zusatzdatei Modus egal", " or stat.S_IMODE(st.st_mode) != 0o644:", ":", 1),
    ("AppArmor: Zusatzdatei auch geaendert", "if art != \"neu\" or st.st_size", "if st.st_size", 1),
    ("AppArmor: Paket-Update egal", "    return paket if paket and _paket_geaendert(k, paket) else None",
     "    return paket", 1),
    ("AppArmor: Profilinhalt egal", "return paket if soll and _md5_datei(_p(profil)) == soll else None", "return paket", 1),
    ("AppArmor: Cache-Rechte egal", "elif st.st_mode & 0o7177 or st.st_mtime < st_p.st_mtime:",
     "elif st.st_mtime < st_p.st_mtime:", 1),
    ("AppArmor: Cache-Alter egal", "elif st.st_mode & 0o7177 or st.st_mtime < st_p.st_mtime:",
     "elif st.st_mode & 0o7177:", 1),
    ("AppArmor: Cache-Ordner beliebig", r'"^/var/cache/apparmor/[0-9a-f]{8}\.[0-9]+/"', r'"^/var/cache/apparmor/[^/]+/"', 1),
    # Neuer Kernel: alle Profile neu uebersetzt (DEV 08.12.2026)
    ("Kernel: Cache nicht eingehaengt", "        return _aa_uebersetzt(pfad, name, k)\n", "        return None\n", 1),
    ("Kernel: Ordner nicht eingehaengt", "    aa_o = _aa_ordner_erklaert(art, typ, pfad, k)\n", "    aa_o = None\n", 1),
    ("Kernel: Cache in beliebigem Ordner", "    if os.path.dirname(pfad) != _aa_cache_ordner(k):\n        return None\n", "", 1),
    ("Kernel: Paketstand egal", "    paket = _aa_profil_paketstand(name, k)\n    if not paket:\n        return None\n    try:\n        ist",
     "    paket = \"x\"\n    try:\n        ist", 1),
    ("Kernel: Inhalt nicht verglichen", "    if a == ist:\n", "    if True:\n", 1),
    ("Kernel: Reproduzierbarkeit nicht geprueft", "    if not b or b == a:\n", "    if not b:\n", 1),
    ("Kernel: Groesse egal", "    if abs(len(ist) - len(a)) * 100 > len(a):\n        return None\n", "", 1),
    ("Kernel: Ordnername ungeprueft", 'k["aa_cache_ordner"] = t if _AA_ORDNER.match(t) else None', 'k["aa_cache_ordner"] = t or None', 1),
    ("Kernel: Rueckgabecode egal", "    return r.stdout if r.returncode == 0 else None", "    return r.stdout", 1),
    ("Kernel: Ordner-Rechte egal", 'if typ == "d" and pfad == ordner and _root_ordner_0700(pfad):', 'if typ == "d" and pfad == ordner:', 1),
    ("Kernel: .features-Rechte egal", " and stat.S_ISREG(e_[2]) and not e_[2] & 0o7133:", " and stat.S_ISREG(e_[2]):", 1),
    ("Kernel: .features auch geaendert", 'if art == "neu" and pfad.startswith("/var/cache/apparmor/") else None',
     'if pfad.startswith("/var/cache/apparmor/") else None', 1),
    ("Kernel: .features in beliebigem Ordner", 'pfad == ordner + "/.features"', 'pfad.endswith("/.features")', 1),
    ("AppArmor: entfernt ohne Update", "if not paket or not _paket_geaendert(k, paket) or profil in",
     "if not paket or profil in", 1),
    ("AppArmor: entfernt, Profil noch in dpkg", ' or profil in k["dpkg"]["liste"]:\n        return None\n    try:',
     ':\n        return None\n    try:', 1),
    ("AppArmor: entfernt, Profil noch auf der Platte", "        os.lstat(_p(profil))\n        return None\n    except OSError:\n        return paket",
     "        raise OSError\n    except OSError:\n        return paket", 1),
    # Basis bei apt-Lauf zwischen Pruefung und Uebernahme (ECHT 01.12.2026)
    ("Basis: Admin-Uebernahme mit heutigem Paketstand",
     "basis_schreiben(basis_zur_pruefung(dpkg_laden(), start, basis_lesen()), start,", "basis_schreiben(dpkg_laden(), start,", 1),
    ("Basis: alte Dateien des spaeter aktualisierten Pakets fallen weg",
     "        if paket in spaeter:\n            pfade.setdefault(pfad, paket)", "        if paket in spaeter:\n            pass", 1),
    ("Basis: jeder apt-Lauf gilt als spaeter", "        if ende >= start:\n            spaeter |= pakete",
     "        if True:\n            spaeter |= pakete", 1),
    # Veeam schreibt die root-crontab beim Dienststart neu (ECHT 12.12.2026)
    ("Veeam: Einheit ungeprueft", 'r.get("_SYSTEMD_UNIT") != VEEAM_EINHEIT \\\n', "False \\\n", 1),
    ("Veeam: Kennung ungeprueft", 'or r.get("SYSLOG_IDENTIFIER") != "crontab" or', "or", 1),
    ("Veeam: Programm ungeprueft", 'or r.get("_COMM") != "crontab" \\\n', "\\\n", 1),
    ("Veeam: Meldung ungeprueft", 'or r.get("MESSAGE") not in _VEEAM_CRONTAB_ZEILEN:', "or False:", 1),
    ("Veeam: UID ungeprueft", "            if not _root_konto(int(r.get(\"_UID\"))):\n                continue\n            ts = int(",
     "            if False:\n                continue\n            ts = int(", 1),
    ("Veeam: Zeile vor dem Pruefstand zaehlt", "        if ts >= basis_zeit:\n            aus.append(ts)",
     "        if True:\n            aus.append(ts)", 1),
    ("Veeam: Belege fehlen im Kontext", '"veeam_crontab": veeam_crontab_laden(basis_zeit),', '"veeam_crontab": [],', 1),
    ("Veeam: Erklaerung nicht eingehaengt", "veeam = _veeam_crontab_erklaert(pfad, k)", "veeam = None", 1),
    ("Veeam: jeder Pfad", "    if pfad != ROOT_CRONTAB:\n        return None\n", "", 1),
    ("Veeam: Verweis wird verfolgt", "        st = os.lstat(_p(pfad))\n    except OSError:\n        return None\n"
     "    if not _st.S_ISREG(st.st_mode) or not _root_konto(st.st_uid)",
     "        st = os.stat(_p(pfad))\n    except OSError:\n        return None\n"
     "    if not _st.S_ISREG(st.st_mode) or not _root_konto(st.st_uid)", 1),
    ("Veeam: Eigentuemer egal", "or not _root_konto(st.st_uid) or not _crontab_gruppe(st.st_gid)",
     "or not _crontab_gruppe(st.st_gid)", 1),
    ("Veeam: Gruppe egal", "or not _crontab_gruppe(st.st_gid) \\\n", "\\\n", 1),
    ("Veeam: Rechte egal", "            or _st.S_IMODE(st.st_mode) != 0o600 or", "            or", 1),
    ("Veeam: Groesse egal", "or st.st_size > _CRONTAB_MAX:", ":", 1),
    ("Veeam: ohne Beleg erklaert", "    if not beleg:\n        return None\n", "    beleg = beleg or [0]\n", 1),
    ("Veeam: Zeitfenster egal", "if abs(st.st_mtime - ts) <= _VEEAM_SPIEL_S and", "if", 1),
    ("Veeam: Beleg aus der Zukunft zaehlt", "<= _VEEAM_SPIEL_S and ts <= _jetzt() + 60]", "<= _VEEAM_SPIEL_S]", 1),
    ("Veeam: Auftraege egal", "    if any(z.strip() and not z.lstrip().startswith(\"#\") for z in text.splitlines()):\n        return None\n",
     "", 1),
    ("Veeam: eingerueckter Auftrag uebersehen", 'if any(z.strip() and not z.lstrip().startswith("#")',
     'if any(z.strip() and not z.startswith((" ", "#"))', 1),
    # Info-Dokumente im Portal (ECHT 01.12.2026)
    ("Info: Einheit des Journaleintrags ungeprueft", 'r.get("_SYSTEMD_UNIT") != DIENST_EINHEIT', "False", 1),
    ("Info: Kennung des Journaleintrags ungeprueft", 'or r.get("SYSLOG_IDENTIFIER") != "jarvis-security":', "or False:", 1),
    ("Info: UID des Journaleintrags ungeprueft", 'if not _dienst_benutzer(int(r.get("_UID"))):', "if False:", 1),
    ("Info: Ereignisart ungeprueft", 'if e.get("art") != "admin_aenderung" or', "if False or", 1),
    ("Info: Ergebnis ungeprueft", 'or str(e.get("ergebnis")) != "200"', "or False", 1),
    ("Info: Methode ungeprueft", 'or d.get("methode") != "POST"', "or False", 1),
    ("Info: Endpunkt ungeprueft", 'or d.get("pfad") != "/api/info_files"', "or False", 1),
    ("Info: Vorgang ungeprueft", "or not vorgang.startswith(_INFO_VORGANG)", "or False", 1),
    ("Info: Ereignis vor dem Pruefstand zaehlt", "or ts < basis_zeit:", ":", 1),
    ("Info: Belege fehlen im Kontext", '"info_uploads": infodokumente_laden(basis_zeit),', '"info_uploads": {},', 1),
    ("Info: Erklaerung nicht eingehaengt", "info = _info_erklaert(pfad, k)", "info = None", 1),
    ("Info: Zeitfenster egal", "if ts - _INFO_VORLAUF_S <= st.st_mtime <= ts + 2 and", "if True and", 1),
    ("Info: Aenderung nach dem Ereignis zaehlt", "<= st.st_mtime <= ts + 2 and", "<= st.st_mtime and", 1),
    ("Info: Beleg aus der Zukunft zaehlt", "and ts <= _jetzt() + 60:", ":", 1),
    ("Info: Rechte egal", "or not _dienst_benutzer(st.st_uid) or st.st_mode & 0o7133:",
     "or not _dienst_benutzer(st.st_uid):", 1),
    ("Info: Eigentuemer egal", "or not _dienst_benutzer(st.st_uid) or", "or", 1),
    ("Info: Verweis wird verfolgt", "st = os.lstat(_p(pfad))\n    except OSError:\n        return None\n    if not _st.S_ISREG(st.st_mode) or not _dienst",
     "st = os.stat(_p(pfad))\n    except OSError:\n        return None\n    if not _st.S_ISREG(st.st_mode) or not _dienst", 1),
    ("Info: versteckte Datei erklaert", 'if not name or "/" in name or name.startswith("."):', 'if not name or "/" in name:', 1),
    ("Info: Unterordner erklaert", 'if not name or "/" in name or name.startswith("."):', 'if not name or name.startswith("."):', 1),
    # Liste zurueckgehaltener Pakete von unattended-upgrades (DEV 01.12.2026)
    ("UU: Pfad egal", "if pfad != UU_KEPT:\n        return None\n    if art == \"entfernt\"", "if False:\n        return None\n    if art == \"entfernt\"", 1),
    ("UU: Verweis wird verfolgt", "st = os.lstat(_p(pfad))\n    except OSError:\n        return None\n    if not stat.S_ISREG(st.st_mode) or not _root_konto(st.st_uid)",
     "st = os.stat(_p(pfad))\n    except OSError:\n        return None\n    if not stat.S_ISREG(st.st_mode) or not _root_konto(st.st_uid)", 1),
    ("UU: Eigentuemer egal", "or not _root_konto(st.st_uid) or not _root_gruppe(st.st_gid) \\\n", "or not _root_gruppe(st.st_gid) \\\n", 1),
    ("UU: Gruppe egal", "or not _root_gruppe(st.st_gid) \\\n            or st.st_mode & 0o7133", "\\\n            or st.st_mode & 0o7133", 1),
    ("UU: Rechte egal", "or st.st_mode & 0o7133 or not 0 < st.st_size", "or not 0 < st.st_size", 1),
    ("UU: Groesse egal", "or not 0 < st.st_size <= _UU_KEPT_MAX:", "or False:", 1),
    ("UU: Reihenfolge/Dopplung egal", "if sorted(set(namen)) != namen:", "if False:", 1),
    ("UU: Namensform egal", "if not m or m.group(\"name\") not in installiert:", "if m and m.group(\"name\") not in installiert:", 1),
    ("UU: installiert egal", "if not m or m.group(\"name\") not in installiert:", "if not m:", 1),
    ("UU: Zeilenende erlaubt", "m = _UU_PAKETNAME.fullmatch(n)", "m = _UU_PAKETNAME.match(n)", 1),
    ("UU: nicht eingehaengt", "uu = _uu_kept_back(art, pfad, k)", "uu = None", 1),
    # Feste Kopie des DEV-Resets (DEV 01.12.2026)
    ('DR: Pfad egal', 'if pfad != DEV_RESET_KOPIE:\n        return None\n    # Ohne signierten', 'if False:\n        return None\n    # Ohne signierten', 1),
    ('DR: Modus im Stand egal', 'if not soll or DEV_RESET_QUELLE not in _AUSFUEHRBAR:', 'if not soll:', 1),
    ('DR: Rechte egal', 'or (e[2] & 0o7777) != 0o755 \\\n', 'or False \\\n', 1),
    ('DR: Eigentuemer egal', 'or not _root_konto(e[0]) or not _root_gruppe(e[1]):', 'or not _root_gruppe(e[1]):', 1),
    ('DR: Gruppe egal', 'or not _root_konto(e[0]) or not _root_gruppe(e[1]):', 'or not _root_konto(e[0]):', 1),
    ('DR: Inhalt egal', 'if _git_blob(_p(pfad)) != soll:', 'if False:', 1),
    ('DR: nicht eingehaengt', 'dr = _dev_reset_kopie(pfad, k)', 'dr = None', 1),
    ("Sperrdatei der Ueberwachung mit Inhalt erklaert", "and (st.st_mode & 0o7777) == 0o600 and st.st_size == 0)",
     "and (st.st_mode & 0o7777) == 0o600)", 1),
    ("Sperrdatei der Ueberwachung mit beliebigen Rechten erklaert",
     "and _root_gruppe(st.st_gid) and (st.st_mode & 0o7777) == 0o600 and", "and _root_gruppe(st.st_gid) and", 1),
    ("Sperrdatei der Ueberwachung auch als geaendert erklaert",
     'if typ == "f" and art == "neu" and _ueberw_sperre(pfad):', 'if typ == "f" and _ueberw_sperre(pfad):', 1),
    ("Pruefsumme der Paketdatei egal",
     'return ("Paket %s" % paket) if _md5_datei(_p(pfad)) == soll else None', 'return "Paket %s" % paket', 1),
    ("geaenderte Rechte erklaert", 'if merkmale & {"p", "u", "g", "l", "A", "X", "E"}:', "if False:", 1),
    ("Verzeichnis mit Rechteaenderung erklaert", 'merkmale <= {"m", "c", "n", "b", "i"}',
     'merkmale <= {"m", "c", "n", "b", "i", "p"}', 1),
    ("Jarvis-Code ohne Inhaltsvergleich", "baum.get(rel) and baum.get(rel) == _git_blob(_p(pfad))", "baum.get(rel) or True", 1),
    ("Signatur der Quelle ungeprueft", 'if not _signiert(signers, "HEAD"):', "if False:", 1),
    ("fremd beschreibbare Quelle zugelassen", "if not _root_privat(teil, 0o022):", "if False:", 1),
    ("Paketverwaltung ohne dpkg-Lauf", 'if k.get("dpkg_seit_basis") and _PAKETVERWALTUNG.match(pfad):',
     "if _PAKETVERWALTUNG.match(pfad):", 2),
    ("entfernt ohne Versionswechsel erklaert", "if paket and _paket_geaendert(k, paket):", "if paket:", 1),
    ("Uebernahme trotz offener Eintraege", "    if offen or waehrend:\n", "    if waehrend:\n", 1),
    ("dpkg waehrend der Pruefung egal", "    if offen or waehrend:\n", "    if offen:\n", 1),
    ("Uebernahme ohne Pruefsumme des Stands", "if _sha256_datei(neu) != sha_soll:", "if False:", 1),
    ("Admin-Uebernahme ohne Kennung", 'if z.get("kennung") != kennung:', "if False:", 1),
    ("neuer Stand zeitlich ungeprueft",
     'if b["start"] is None or not (b["start"] - 5 <= mneu <= (b["ende"] or jetzt) + 120):', "if False:", 1),
    ("Zusammenfassung ungeprueft",
     'erg["vollstaendig"] = erg["ende"] is not None and (passt or (erg["ohne_aenderung"] and not erg["eintraege"]))',
     'erg["vollstaendig"] = erg["ende"] is not None', 1),
    ("Detailangaben als Eintraege", 'if zeile.startswith(("Detailed information", "The attributes of the")):',
     "if False:", 1),
    ("alter Stand nicht aufgehoben", "shutil.copyfile(alt, _p(DB_VORHER))", "pass", 1),
    ("Sicherung wieder unter /var/lib/aide", 'DB_VORHER = ZUSTAND_DIR + "/aide.db.vorher"', 'DB_VORHER = "/var/lib/aide/aide.db.vorher"', 1),
    ("Backslash im Namen entfernt", 'return re.sub(r"[^\\w.@\\\\-]"', 'return re.sub(r"[^\\w.@-]"', 1),
    ("grub-Kopie ohne Inhaltsvergleich",
     'if quelle and quelle in dp["md5"] and _md5_datei(_p(pfad)) == dp["md5"][quelle][0]:',
     'if quelle and quelle in dp["md5"]:', 1),
    ("Conffile ohne Inhaltsvergleich",
     'return ("Konfiguration von %s (Paketstand)" % paket) if _md5_datei(_p(pfad)) == soll else None',
     'return "Konfiguration von %s (Paketstand)" % paket', 1),
    ("Nachlauf verschweigt Fehler", 'return 1 if z["zustand"] == "fehler" else 0', "return 0", 1),
    ("ausloesender Lauf sperrt die Uebernahme", 'l[1] >= b["start"] and l[0] <= jetzt', 'l[1] >= b["start"] - 1 and l[0] <= jetzt', 1),
    ("gleiche Sekunde gilt nicht als Ueberschneidung", 'l[1] >= b["start"] and l[0] <= jetzt', 'l[1] > b["start"] and l[0] <= jetzt', 1),
    ("ctime-Regel zu weit", 'if merkmale == {"c"} and not groesse:', 'if "c" in merkmale and not groesse:', 1),
    # ── Postfix (2026-11-25) ──
    ("NSS-Kopie ohne Inhaltsvergleich", "if quelle.endswith(ende) and soll == ist and \\", "if quelle.endswith(ende) and \\", 1),
    ("NSS-Kopie aus beliebigem Verzeichnis", 're.match(r"^/(?:usr/)?lib/[^/]+/[^/]+$", quelle)', 're.match(r"^/", quelle)', 1),
    ("etc-Kopie ohne Inhaltsvergleich", "if ist is not None and ist == _sha256_datei(_p(quelle)) else None",
     "if ist is not None else None", 1),
    ("etc-Kopie mit beliebigem Namen", '_POSTFIX_ETC = re.compile(r"^/var/spool/postfix/etc/(?P<datei>localtime',
     '_POSTFIX_ETC = re.compile(r"^/var/spool/postfix/etc/(?P<datei>[^/]+|localtime', 1),
    ("Laufzeit ohne Versionswechsel", '            or not _paket_geaendert(k, "postfix"):', "            or False:", 1),
    ("Laufzeit ohne dpkg-Lauf", 'if art != "neu" or not k.get("dpkg_seit_basis") or "postfix" not in',
     'if art != "neu" or "postfix" not in', 1),
    ("Laufzeit: Dateiart egal", 'return "Laufzeit von Postfix (installiert/aktualisiert)" if typ == soll_typ else None',
     'return "Laufzeit von Postfix (installiert/aktualisiert)"', 1),
    ("Laufzeit: beliebige Datei in pid/", '(?:master\\.pid|(?:inet|unix)\\..+)$"), "f")', '.+$"), "f")', 1),
    ("Laufzeit: auch geaenderte Eintraege", 'if art != "neu" or not k.get("dpkg_seit_basis")',
     'if art not in ("neu", "geaendert") or not k.get("dpkg_seit_basis")', 1),
    ("Startverweis ohne dpkg-Lauf", '    if not m or not k.get("dpkg_seit_basis"):\n        return None\n    skript',
     '    if not m:\n        return None\n    skript', 1),
    ("Startverweis: Ziel egal", 'if ziel == "../init.d/" + m.group("name") else None', "if True else None", 1),
    ("Startverweis ohne Paket", '        if typ != "l" or not paket:', '        if typ != "l":', 1),
    ("Startverweis: Dateiart egal", '        if typ != "l" or not paket:', "        if not paket:", 1),
    ("Startverweis entfernt ohne Update", 'if alt and _paket_geaendert(k, alt) else None', "if alt else None", 1),
    # ── Installierter Stand / Quelle nachziehen (2026-11-25) ──
    ("Stand ohne 40-Hex-Pruefung", "    if _SHA.match(head):\n        return head", "    if head:\n        return head", 1),
    ("Ref-Datei folgt Links", "fd = os.open(pfad, os.O_RDONLY | os.O_NOFOLLOW)", "fd = os.open(pfad, os.O_RDONLY)", 1),
    (".git als Link erlaubt", "        if os.path.islink(g) or not g.is_dir():", "        if not g.is_dir():", 1),
    ("'..' im Ref erlaubt", '    if not m or ".." in m.group(1):', "    if not m:", 1),
    ("Nachziehen auch bei gleichem Stand", "    if ist == soll:\n", "    if False:\n", 1),
    ("Installer mit falschem Commit", '"--nur-quelle", soll]', '"--nur-quelle", "0" * 40]', 1),
    ("Installer ohne Rechtepruefung", "    if not _root_privat(inst, 0o022):\n        return {\"ok\": False, \"grund\": \"Installer fehlt",
     "    if False:\n        return {\"ok\": False, \"grund\": \"Installer fehlt", 1),
    ("Grund fehlt bei offener Code-Datei", 'zusatz = "" if qn.get("ok", True) else', 'zusatz = "" if True else', 1),
    ("Abgleich zieht nicht nach", "    qn = quelle_nachziehen()\n", "    qn = {\"ok\": True}\n", 1),
    ("Syslog-Socket nicht als Laufzeit", '    (re.compile(r"^/var/spool/postfix/dev/log$"), "s"),\n', "", 1),
    ("Neu-angelegt-Regel fuer jede Dateiart", 'if typ == "s" and merkmale <= {"m", "c", "i", "b", "n"}:',
     'if merkmale <= {"m", "c", "i", "b", "n"}:', 1),
    ("Neu-angelegt-Regel fuer jeden Socket", "            if _SOCKET_NEU_ANGELEGT.match(pfad):",
     "            if True:", 1),
    # ── Dauerlaeufer von ECHT (2026-11-25) ──
    ("Zeit-Regel ignoriert die Groesse", '<= {"m", "c", "i", "n"} and not groesse and', '<= {"m", "c", "i", "n"} and', 1),
    ("Zeit-Regel trotz Pruefsumme", 'merkmale <= {"m", "c", "i", "n"} and not groesse', 'merkmale <= {"m", "c", "i", "n", "H"} and not groesse', 1),
    ("Zeit-Regel fuer jede Dateiart", 'if typ == "f" and merkmale <= {"m", "c", "i", "n"}', 'if merkmale <= {"m", "c", "i", "n"}', 1),
    ("Code-Rechte ohne Inhaltsvergleich", "if not baum or not baum.get(rel) or baum.get(rel) != _git_blob(_p(pfad)):",
     "if not baum:", 1),
    ("Code-Rechte: Modus egal", "    if (modus & 0o7777) not in erlaubt:\n        return None", "    if False:\n        return None", 1),
    ("Code-Rechte: Gruppenmitglieder egal", "if pwd.getpwuid(uid).pw_gid != gid or grp.getgrgid(gid).gr_mem:",
     "if pwd.getpwuid(uid).pw_gid != gid:", 1),
    ("Code-Rechte: x-Bit egal", "erlaubt = (0o755, 0o775) if rel in _AUSFUEHRBAR else (0o644, 0o664)",
     "erlaubt = (0o644, 0o664, 0o755, 0o775)", 1),
    ("Code-Rechte: Eigentuemerwechsel erlaubt", '{"p", "A", "H", "m", "c", "i", "b", "n"}:',
     '{"p", "A", "H", "m", "c", "i", "b", "n", "u"}:', 1),
    ("Code-Rechte auch fuer die Broker-Kopie", 'if not (pfad.startswith("/opt/jarvis/") or in_quelle) or merkmale', "if merkmale", 1),
    ("eigene Dateien ohne Kette", 'return "vom Broker geschrieben (vermerkt)" if ed.erklaert(pfad, alt, neu) else None',
     'return "vom Broker geschrieben (vermerkt)"', 1),
    ("Datenbank-Pruefsumme an letzter Datei", '            in_details = zeile.startswith("Detailed information")',
     "            in_details = in_details or zeile.startswith(\"Detailed information\")", 1),
    ("SHA256-Fortsetzungszeile ignoriert", "            if in_sha and mf:", "            if False and mf:", 1),
    ("apt-Historie ohne Upgrade", 'r"^(?:Install|Upgrade|Remove', 'r"^(?:Install|Remove', 1),
    ("ohne Basis jedes Paket geaendert", '    return paket in (k.get("pakete_seit") or ())', "    return True", 1),
    ("Konten: UID/Shell egal", "if not (0 < uid < 1000) or f[-1] not in _OHNE_ANMELDUNG:", "if False:", 1),
    ("Konten: bestehende Eintraege egal", "        if jetzt.get(name) != f:\n            return None", "        pass", 1),
    ("Konten: Kennwort neuer Konten egal", 'if art == "shadow" and (name not in neue_konten or not f[0][1]):',
     'if art == "shadow" and name not in neue_konten:', 1),
    ("Konten: Gruppenmitglieder egal", "if not (0 < gid < 1000) or not mitglieder <= neue_konten:", "if not (0 < gid < 1000):", 1),
    ("Konten: Gruppenkennwort egal", "if not f[0][1] or not mitglieder <= neue_konten:", "if not mitglieder <= neue_konten:", 1),
    ("Konten ohne dpkg-Lauf", 'if art is None or not k.get("dpkg_seit_basis") or', "if art is None or", 1),
    ("Konten: spaeterer Stand in die Basis", "basis_lesen()), start, _konten_kandidat_lesen())",
     "basis_lesen()), start, konten_lesen())", 1),
    ("Konten: Kennwort im Klartext", 'f[1] = [hashlib.sha256(pw.encode("utf-8", "replace")).hexdigest()[:16],', "f[1] = [pw,", 1),
    ("Rotation: x-Bit egal", 'if art == "neu" and _LOG_SERIE.match(pfad) and _ohne_ausfuehrung(pfad):',
     'if art == "neu" and _LOG_SERIE.match(pfad):', 1),
    ("Rotation: beliebiger Name", '_LOG_SERIE = re.compile(r"^/var/log/(?:', '_LOG_SERIE = re.compile(r"^/var/log/.*|^/var/log/(?:', 1),
    ("Protokoll-Liste beliebig", '    r"^/var/log/(?:boot', '    r"^/var/log/.*|^/var/log/(?:boot', 1),
    ("AIDE-Arbeitsordner: Eigentuemer egal",
     'return "Arbeitsordner der AIDE-Pruefung" if e_ is not None and _aide_benutzer(e_[0]) else None',
     'return "Arbeitsordner der AIDE-Pruefung"', 1),
    ("wireplumber: ganzes Home", r'_WIREPLUMBER = re.compile(r"^/home/[^/]+/\.local/state/wireplumber/[^/]+$")',
     '_WIREPLUMBER = re.compile(r"^/home/.*$")', 1),
    ("dynamicmaps: Inhalt egal", "return None if zeilen or not _ohne_ausfuehrung(pfad) else",
     "return None if not _ohne_ausfuehrung(pfad) else", 1),
    ("dynamicmaps ohne postfix-Installation",
     'if art == "neu" and pfad == DYNAMICMAPS and k.get("dpkg_seit_basis") and _paket_geaendert(k, "postfix"):',
     'if art == "neu" and pfad == DYNAMICMAPS and k.get("dpkg_seit_basis"):', 1),
    ("entfernt: Verzeichnis mehrerer Pakete", 'if ep and dp.get("liste_n", {}).get(eltern) == 1 and _paket_geaendert(k, ep)',
     "if ep and _paket_geaendert(k, ep)", 1),
    ("entfernt: Paket unveraendert", 'if ep and dp.get("liste_n", {}).get(eltern) == 1 and _paket_geaendert(k, ep)',
     'if ep and dp.get("liste_n", {}).get(eltern) == 1', 1),
    # ── Mail von DEV (2026-11-26) ──
    ("Quelle: Modus egal", "(modus & 0o7777) != (0o755 if rel in _AUSFUEHRBAR else 0o644)", "False", 1),
    ("Quelle: Eigentuemer egal", "if not (_root_konto(uid) and _root_gruppe(gid)) or \\", "if False or \\", 1),
    ("Quelle: umask-002-Toleranz", "    if in_quelle:\n", "    if False:\n", 1),
    ("Sicherung: Rechte egal", "return name if _root_ablage(pfad) else None", "return name", 1),
    ("Sicherung: Eigentuemer egal", "_root_konto(e[0]) and (e[2] & 0o7133) == 0", "(e[2] & 0o7133) == 0", 1),
    ("dpkg-Sicherung: beliebiger Name", 'r"^/var/backups/(?:dpkg', 'r"^/var/backups/.*|^/var/backups/(?:dpkg', 1),
    ("dev-Sicherung: beliebiger Name", '_DEV_SICHERUNG = re.compile(r"^/root/(?:dev-abweichungen-',
     '_DEV_SICHERUNG = re.compile(r"^/root/.*|^/root/(?:dev-abweichungen-', 1),
    ("Protokoll-Liste: wtmp/cups fehlen", '    r"|wtmp\\.db|cups/access_log(?:\\.\\d+)?)$")', '    r")$")', 1),
    ("Mail trotz nichts Neuem", 'return bool(jetzt - vorher), {"offen"', 'return True, {"offen"', 1),
    ("Fehler-Mail jede Nacht", 'return _gemeldet_lesen().get("fehler") != grund, {"fehler": grund}',
     'return True, {"fehler": grund}', 1),
    ("Abdruck ohne neue Pruefsumme", '((sha or {}).get(e.get("pfad")) or ["", ""])[-1]]', '""]', 1),
    ("Uebernahme setzt Meldestand nicht zurueck", "            _gemeldet_schreiben(None)   # neuer Vergleichsstand",
     "            pass   # neuer Vergleichsstand", 1),
    ("Abdruecke nur fuer den ersten Eintrag", '{o["id"] for o in offen if',
     '{o["id"] for o in offen[:1] if', 1),
    # ── apt-Planer-Protokoll (2026-11-26) ──
    ("eipp: Modus egal", "if (e[2] & 0o7777) not in _EIPP_MODI:", "if False:", 1),
    ("eipp: auch 666/664 erlaubt", "_EIPP_MODI = (0o640, 0o644)", "_EIPP_MODI = (0o640, 0o644, 0o664, 0o666)", 1),
    ("eipp: Eigentuemer egal", "not (_root_konto(e[0]) and _root_gruppe(e[1])):", "False:", 1),
    ("eipp: Gruppe egal", "not (_root_konto(e[0]) and _root_gruppe(e[1])):", "not _root_konto(e[0]):", 1),
    ("eipp: Merkmale egal", 'or not merkmale <= {"p", "A", "m", "c", "i"}:', ":", 1),
    ("eipp: ACL egal", '        return None   # erweiterte ACL vorhanden\n    except OSError:\n        pass\n'
     '    return "apt-Planer', '        pass\n    except OSError:\n        pass\n    return "apt-Planer', 1),
    ("eipp: jede Datei", "if pfad != EIPP or", "if", 1),
    ("eipp: Regel fehlt", "        eipp = _eipp_rechte(pfad, merkmale) if typ", "        eipp = None if typ", 1),
    # ── 27.11.2026: Postfix-Sockets, Installationsvermerk 'lokal', Ordner des Mailversands ──
    ("Postfix-Socket ohne master.cf", 'if m_s and m_s.group("name") in _postfix_dienste():', "if m_s:", 1),
    ("master.cf: Kommentar/Fortsetzung als Dienst", 'if not zeile or zeile[0] in "# \\t":', "if not zeile:", 1),
    ("STAND lokal ohne Nachrechnen", 'stand.get("quelle") == "lokal" and h and h == _kopie_hash(wurzel)',
     'stand.get("quelle") == "lokal"', 1),
    ("STAND: jede Quelle", 'stand.get("quelle") == "lokal" and h and h == _kopie_hash(wurzel)',
     'h and h == _kopie_hash(wurzel)', 1),
    ("Kopie-Hash nicht in Byte-Reihenfolge", "zeilen.sort(key=lambda t: t[0])", "zeilen.sort(key=lambda t: t[0].lower())", 1),
    ("Mail-Ordner: fremde Datei egal", 'return bool(namen) and all(_mail_erklaert(pfad + "/" + n) for n in namen)',
     "return bool(namen)", 1),
    ("Mail-Ordner: leer erklaert", 'return bool(namen) and all(_mail_erklaert(', "return all(_mail_erklaert(", 1),
    ("Mail-Ordner: Rechte egal", "            or (e[2] & 0o7777) != 0o755:", "            or False:", 1),
    # ── AI-Maus: Neubau nur mit signiertem Anlass (ECHT 28.11.2026) ──
    ("AI-Maus-EXE ohne Anlass erklaert", 'if pfad != AIMOUSE_EXE or not k.get("aimouse_quelle_signiert"):',
     "if pfad != AIMOUSE_EXE:", 1),
    ("AI-Maus-Anlass auch unsigniert", '        if grund and grund.startswith("Jarvis-Stand"):\n            return True',
     "        if True:\n            return True", 1),
    ("AI-Maus-Anlass auch aus obj/bin", r"(?!(?:.*/)?(?:obj|bin)/)", "", 1),
    ("AI-Maus-EXE: Rechte egal", "st.st_mode & 0o7022 or ", "", 1),
    ("AI-Maus-EXE: PE-Kopf egal", ' or kopf != b"MZ"', "", 1),
    ("AI-Maus-EXE: Link zugelassen", "        st = os.lstat(p)\n        with open(p", "        st = os.stat(p)\n        with open(p", 1),
    ("AI-Maus-Anlass im Abgleich immer", 'k["aimouse_quelle_signiert"] = _aimouse_quelle_signiert(b["eintraege"], k)',
     'k["aimouse_quelle_signiert"] = True', 1),
    ("AI-Maus-Regel nicht angeschlossen", "        exe = _aimouse_exe(pfad, k)\n        if exe:\n            return exe",
     "        pass", 1),
    # ── Broker-Kopie gegen ihren eigenen signierten Commit (ECHT 28.11.2026) ──
    ("Kopie gegen die Spitze verglichen", 'if pfad.startswith(KOPIE + "/") and kb.get("baum") is not None:', "if False:", 1),
    ("Kopie-Baum auch fuer /opt/jarvis", 'if pfad.startswith(KOPIE + "/") and kb.get("baum") is not None:',
     'if kb.get("baum") is not None:', 1),
    ("Kopie-Commit ohne Signaturpruefung", "    if not _signiert(_p(SIGNERS), commit):\n", "    if False:\n", 1),
    ("Kopie-Commit ohne Formpruefung", "    if not _SHA.match(commit):\n        return {", "    if False:\n        return {", 1),
    ("STAND nur gegen die Spitze", 'if str(stand.get("commit", ""))[:12] == info:',
     'if str(stand.get("commit", ""))[:12] == k.get("baum_info"):', 1),
    # ── andere Module ──
    ("Register: Kette ab beliebigem Stand", "    gesehen, offen = {alt}, [alt]", "    gesehen, offen = set(kanten), list(kanten)", 1, "ed"),
    ("Q14: Verweise verfolgt", "os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC", "os.O_PATH | os.O_CLOEXEC", 1, "ed"),
    ("Q14: jede Dateiart gelesen", "if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_GROESSE:",
     "if st.st_size > MAX_GROESSE and stat.S_ISREG(st.st_mode):", 1, "ed"),
    # beide Deckel in einem Zug (der zweite faengt eine Datei, die nach fstat waechst)
    ("Q14: Groesse ungedeckelt", "> MAX_GROESSE:", "> (1 << 62):", 2, "ed"),
    ("Q14: ungeeignet vermerkt", " or not _darf() or UNGEEIGNET in (vorher, nachher):", " or not _darf():", 1, "ed"),
    ("Register: Uebergang nicht vermerkt", "        vermerken(pfad, vorher, sha(pfad))", "        pass", 1, "ed"),
    ("Register: jede Datei",
     '    if s in PFADE:\n        return s\n    kopf, _, name = s.rpartition("/")\n'
     '    return s if kopf in VERZEICHNISSE and name not in ("", ".", "..") else None', "    return s", 1, "ed"),
    ("Register: jede Datei in beliebigem Ordner", "    return s if kopf in VERZEICHNISSE and name not in",
     "    return s if name not in", 1, "ed"),
    ("Policy ohne Vermerk", "    with eigene_dateien.schreibt(pfad):\n        _atomar_schreiben_roh(pfad, data)",
     "    _atomar_schreiben_roh(pfad, data)", 1, "policy"),
    ("Freigabe ohne Vermerk", "    with eigene_dateien.schreibt(p):\n        _schreibe_privat_roh(p, inhalt)",
     "    _schreibe_privat_roh(p, inhalt)", 1, "freigabe"),
    ("Meta-Vermerk auch fuer Shell-Ops", 'if eigene_dateien is None or not op.startswith("broker."):',
     "if eigene_dateien is None:", 1, "daemon"),
    # Anker mit "finally:" – seit dem Rueckweg (8545ce93) steht dieselbe Zeile noch zweimal beim Broker-Start
    ("Meta-Ops ohne Vermerk", "    finally:\n        eigene_dateien.stand_vermerken(vorher)\n",
     "    finally:\n        pass\n", 1, "daemon"),
    # Einzeluebernahme (2026-12-08)
    ("Einzeln: Dateizustand nicht gemessen", ' \\\n        and ang.get("zustand") == _ha().zustand(o.get("pfad", ""))', "", 1),
    ("Einzeln: abgleichen kennt das Register nicht", '            ang = angenommen.get(o["id"])', "            ang = None", 1),
    ("Einzeln: Register ueberlebt die Uebernahme",
     '    # Der neue Vergleichsstand enthaelt die einzeln uebernommenen Eintraege selbst\n    _angenommen_schreiben({})\n', "", 1),
    ("Einzeln: waehrend die KI wartet",
     '        if (z.get("ki") or {}).get("stand") == "wartet":\n            return {"ok": False, "fehler": "Die KI-Pruefung',
     '        if False:\n            return {"ok": False, "fehler": "Die KI-Pruefung', 1),
    ("Einzeln: letzter ohne Standuebernahme", 'fehler = _stand_uebernehmen(z, wer) if ganz else ""', 'fehler = ""', 1),
    ("Einzeln: zaehlt weiter fuer die Mail", 'z["abdruecke"] = [a for a in z.get("abdruecke") or [] if a != eintrag]', "pass", 1),
    ("Einzeln: Eintrag bleibt offen", '        z["offen"] = [x for x in z["offen"] if x is not o]\n', "", 1),
    ("Einzeln: ohne Pruefung des Abgleichs",
     "        abgelehnt = _offen_pruefen(z, kennung)\n        if abgelehnt:\n            return abgelehnt\n        # Die KI-Pruefung",
     "        # Die KI-Pruefung", 1),
    # Befund Q14: Groessen-Zweig des AppArmor-Cache nur bei belegtem Kernelwechsel
    ("Q14: Kernelwechsel nicht verlangt",
     '    if os.path.dirname(pfad) not in k.get("neu_im_bericht", ()):\n        return None     # kein Kernelwechsel',
     '    if False:\n        return None     # kein Kernelwechsel', 1),
    ("Q14: neu_im_bericht nimmt alle Pfade", '    return frozenset(e.get("pfad", "") for e in eintraege if e.get("art") == "neu")',
     '    return frozenset(e.get("pfad", "") for e in eintraege)', 1),
    ("Q14: Abgleich setzt neu_im_bericht nicht", '    k["neu_im_bericht"] = _neu_im_bericht(b["eintraege"])\n', "", 1),
    # Befund Q6 (2026-12-14): Bericht gegen Datei, Freigabe-Code, Mail
    ("Q6: Bericht egal", "        abweichung = _berichtet_passt(o, gemessen)\n", '        abweichung = ""\n', 1),
    ("Q6: Inhalt egal", '    if sha and (gemessen[0] != "f" or gemessen[1] != sha):', "    if False:", 1),
    ("Q6: Dateiart egal", '    if typ and _ART_AIDE.get(typ, "?") != gemessen[0]:', "    if False:", 1),
    ("Q6: entfernt egal", 'return "" if gemessen is None else "die Datei ist wieder vorhanden"', 'return ""', 1),
    ("Q6: verschwunden egal", '    if gemessen is None:\n        return "die Datei gibt es nicht mehr"',
     "    if gemessen is None:\n        return \"\"", 1),
    ("Q6: Pruefsumme nicht gemerkt", 'o["sha_neu"] = _ed().aus_aide(', 'o["sha_neu"] = "" and _ed().aus_aide(', 1),
    ("Q6: keine heiklen Pfade", '"heikel": _heikle_pfade([o])}', '"heikel": []}', 1),
    ("Q6: Mail im Testmodus", "    if not pfade or W:\n        return None", "    if not pfade:\n        return None", 1),
    ("Q6: Mail ohne Pfade", "    if not pfade or W:\n        return None", "    if W:\n        return None", 1),
    ("Q6 meta: ohne Code", 'audit_key = f"{op}:{kennung}" + (f":{eintrag}" if einzeln else "")\n'
     "        fehler = _nachweis(args, by, op, audit_key, peer)\n",
     'audit_key = f"{op}:{kennung}" + (f":{eintrag}" if einzeln else "")\n        fehler = None\n', 1, "meta"),
    ("Q6 meta: keine Mail", "        if heikel:\n            aide_abgleich.uebernahme_melden(",
     "        if False:\n            aide_abgleich.uebernahme_melden(", 1, "meta"),
    ("Q6 meta: Audit ohne Pfad", '(" heikel=" + ",".join(heikel) if heikel else "")', '("")', 1, "meta"),
    # Review 2026-12-20: Name nur Angabe, Aufrufer laut Kernel daneben
    ("WER: Register ohne Kennzeichnung", '"wer": wer, "wer_quelle": WER_QUELLE, "aufrufer": aufrufer,\n                        "zeit"',
     '"wer": wer,\n                        "zeit"', 1),
    ("WER: Journal ohne Kennzeichnung", '    return "%s (Name angegeben%s)" % (wer, ", Aufrufer " + aufrufer if aufrufer else "")',
     "    return wer", 1),
    ("WER: Aufrufer ungefiltert", '    return re.sub(r"[^\\w.:=() /-]", "", str(aufrufer or ""))[:120]', '    return str(aufrufer or "")', 1),
    ("WER: Stand ohne Aufrufer", '        z["uebernommen_wer_quelle"], z["uebernommen_aufrufer"] = WER_QUELLE, aufrufer\n        if (z.get("ki")',
     '        if (z.get("ki")', 1),
    ("WER: Schalter ohne Aufrufer", '"wer_quelle": WER_QUELLE, "aufrufer": aufrufer,\n                                    "zeit"',
     '\n                                    "zeit"', 1),
    ("WER meta: Aufrufer nicht durchgereicht", "        aufrufer = _aufrufer(peer)[1]\n        erg = (aide_abgleich",
     '        aufrufer = ""\n        erg = (aide_abgleich', 1, "meta"),
    ("WER meta: Schalten ohne Aufrufer", "aide_abgleich.schalten(an, wer, aufrufer=aufrufer)",
     "aide_abgleich.schalten(an, wer)", 1, "meta"),
    # Restpunkt 2026-12-20: auch die MAILS nennen den Namen als Angabe + Aufrufer
    ("WER: Uebernahme-Mail ohne Angabe", '        zeilen += ["", _mail_angabe(t, aufrufer)]\n', "", 1),
    ("WER: Ausschalt-Mail ohne Angabe", 'wer=name) + "\\n\\n" + _mail_angabe(t, aufrufer) + "\\n")',
     'wer=name) + "\\n")', 1),
    ("WER: Mail-Aufrufer ungefiltert",
     '    auf = re.sub(r"[^\\w.=;: -]", "", re.sub(r"[\\x00-\\x1f\\x7f]", " ", str(aufrufer or ""))).strip()[:80] or "?"',
     '    auf = str(aufrufer or "")', 1),
    ("WER meta: Uebernahme-Mail ohne Aufrufer", "or not einzeln,\n                                            aufrufer=aufrufer)",
     "or not einzeln)", 1, "meta"),
    ("WER meta: Ausschalt-Mail ohne Aufrufer", "ausschalten_melden(wer, aufrufer=aufrufer)", "ausschalten_melden(wer)", 1, "meta"),
    ("WER meta: Audit ohne Angabe", '        info=_angabe_info(wer, vorgang), peer=peer)', '        peer=peer)', 1, "meta"),
    # Schalter "Integritaetspruefung aktiv" (2026-12-14)
    ("SCH: aus wird nicht gelesen", "    return _AIDE_AUS.fullmatch(letzte) is None\n", "    return True\n", 1),
    ("SCH: fremd beschreibbar zaehlt", " or st.st_uid != eigner or st.st_mode & 0o022:\n            return True\n",
     " or st.st_uid != eigner:\n            return True\n", 1),
    ("SCH: erste statt letzte Zeile", "        if _AIDE_SCHLUESSEL.match(zeile):\n            letzte = zeile\n",
     "        if _AIDE_SCHLUESSEL.match(zeile) and letzte is None:\n            letzte = zeile\n", 1),
    ("SCH: Zeitgeber bleibt", 'rc, out = _systemctl("enable" if an else "disable", "--now", ZEITGEBER)',
     'rc, out = 0, ""', 1),
    ("SCH: Startverweis nicht vermerkt", "    ha.vermerken(vorher, ha.aufnehmen([ZEITGEBER_LINK]),",
     "    (lambda *a_: None)(vorher, ha.aufnehmen([ZEITGEBER_LINK]),", 1),
    ("SCH: Nachlauf trotz aus", "    if not aktiv():\n        # Ausgeschaltet (der Zeitgeber steht",
     "    if False:\n        # Ausgeschaltet (der Zeitgeber steht", 1),
    ("SCH: Nachfassen trotz aus", "    if not aktiv():\n        return 0\n    with _sperre():",
     "    if False:\n        return 0\n    with _sperre():", 1),
    ("SCH: Start trotz aus", '    if not aktiv():\n        return {"ok": False, "aus": True,',
     '    if False:\n        return {"ok": False, "aus": True,', 1),
    ("SCH: Status ohne aktiv", '        "aktiv": aktiv(), "aus_von"', '        "aktiv": True, "aus_von"', 1),
    ("SCH: Mail im Testmodus", "    if W:\n        return None\n    try:\n        mm = _mm()",
     "    try:\n        mm = _mm()", 1),
    ("SCH: Name ungefiltert", "                    wer=name) + ", "                    wer=str(wer)) + ", 1),
    ("SCH meta: aus ohne Code", "        if not an:\n            fehler = _nachweis(args, by, op, audit_key, peer)",
     "        if False:\n            fehler = _nachweis(args, by, op, audit_key, peer)", 1, "meta"),
    ("SCH meta: an kein bool", '        if not isinstance(an, bool):\n            return {"ok": False, "error": "an: true|false"}\n'
     '        audit_key = f"{op}:{\'an\' if an else \'aus\'}"',
     '        audit_key = f"{op}:{\'an\' if an else \'aus\'}"', 1, "meta"),
    ("SCH meta: keine Mail", "            aide_abgleich.ausschalten_melden(wer, aufrufer=aufrufer)\n", "            pass\n", 1, "meta"),
    ("SCH meta: kein Audit", '        policy.audit(by, op, audit_key, "executed" if erg.get("ok") else "fehler",\n'
     '                     detail=str(erg.get("fehler") or erg.get("hinweis") or "")[:200],\n'
     '                     info=_angabe_info(wer, vorgang), peer=peer)\n'
     '        return {"ok": True, "result": erg}\n    # ── Anonymisierer',
     '        return {"ok": True, "result": erg}\n    # ── Anonymisierer', 1, "meta"),
]


def waechter(modul, ersatz=None):
    env = dict(os.environ, JARVIS_AIDE_ABGLEICH_MODUL=str(modul), PYTHONDONTWRITEBYTECODE="1",
               JARVIS_AIDE_ERSATZ=json.dumps(ersatz or {}))
    p = subprocess.run([sys.executable, str(WAECHTER)], env=env, capture_output=True, text=True, timeout=180)
    fails = sum(1 for z in p.stdout.splitlines() if z.startswith("  FAIL"))
    return p.returncode, fails


def main():
    if not MODUL.is_file() or not WAECHTER.is_file():
        print("ABBRUCH: Modul oder Waechter fehlt")
        return 2
    original = MODUL.read_text(encoding="utf-8")
    tmp = Path(tempfile.mkdtemp(prefix="gegen_aide_abgleich_"))
    try:
        basis = tmp / "basis.py"
        basis.write_text(original, encoding="utf-8")
        rc, f = waechter(basis)
        if rc != 0:
            print("ABBRUCH: Basislauf nicht gruen (Exit %d, %d FAIL) – keine Probe deutbar" % (rc, f))
            return 2
        print("Basislauf gruen")
        stumm = 0
        # GEGEN_AIDE_NUR=<Praefix>: nur Proben, deren Name so beginnt (Teillauf
        # beim Bauen; der volle Lauf dauert ueber zehn Minuten)
        nur = os.environ.get("GEGEN_AIDE_NUR", "")
        proben = [p_ for p_ in PROBEN if p_[0].startswith(nur)]
        for probe in proben:
            name, alt, neu, n = probe[:4]
            ziel = probe[4] if len(probe) > 4 else None
            quelltext = ZIELE[ziel][1].read_text(encoding="utf-8") if ziel else original
            treffer = quelltext.count(alt)
            if treffer != n:
                print("  PROBE KAPUTT  %-42s Anker %d statt %d Treffer" % (name, treffer, n))
                stumm += 1
                continue
            kopie = tmp / ("probe_%s.py" % (ziel or "abgleich"))
            kopie.write_text(quelltext.replace(alt, neu), encoding="utf-8")
            if ziel:
                rc, f = waechter(basis, {ZIELE[ziel][0]: str(kopie)})
            else:
                rc, f = waechter(kopie)
            if rc == 1 and f > 0:
                print("  beisst        %-42s %d FAIL" % (name, f))
            else:
                print("  STUMM         %-42s Exit %d, %d FAIL" % (name, rc, f))
                stumm += 1
        print("ERGEBNIS: %d von %d Proben beissen" % (len(proben) - stumm, len(proben)))
        return 0 if stumm == 0 else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
