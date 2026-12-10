#!/usr/bin/env python3
"""Gegenprobe zu tests/test_zugriffs_log.py.

Jede Probe sabotiert eine KOPIE von backend/ (Wegwerf-Verzeichnis, zusammen mit
einer Kopie des Waechters) und laesst den Waechter dort laufen – der Waechter
rechnet REPO aus seinem eigenen Ort. Die Repo-Dateien werden nie angefasst.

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
WAECHTER = REPO / "tests" / "test_zugriffs_log.py"
ZL = "backend/zugriffs_log.py"
MA = "backend/main.py"
LR = "backend/log_retention.py"

# (Name, Datei relativ zum Repo, alt, neu, erwartete Trefferzahl von 'alt')
PROBEN = [
    ("ohne Anmeldung geschrieben", ZL, '            if halter.get("benutzer"):\n', "            if True:\n", 1),
    ("/static/ nicht ausgenommen", ZL, 'AUSGENOMMEN = ("/static/", ', "AUSGENOMMEN = (", 1),
    ("zweiter Vermerk ueberschreibt", ZL, '    if not isinstance(h, dict) or h.get("benutzer"):\n',
     "    if not isinstance(h, dict):\n", 1),
    ("Ausnahme ohne Status 500", ZL, '            antwort["status"] = antwort["status"] or 500\n', "", 1),
    ("Geheimnis nicht geschwaerzt", ZL, '        if _geheim(k, namen):\n', "        if False:\n", 1),
    ("Pfad nicht geschwaerzt", ZL, '                            _pfad_geschwaerzt(pfad, pp, roh_params)),',
     '                            pfad),', 1),
    # Mythos P20: Merkmal am Halter, Routenmuster statt Pfad, Pfad gekappt
    ("scope vermerkt die Anfrage nicht", "backend/sensibel.py",
     '    token = _cv.set(_neu())\n    _anfrage_vermerken()\n', '    token = _cv.set(_neu())\n', 1),
    ("anfrage vermerkt die Anfrage nicht", "backend/sensibel.py",
     '    token = _cv.set(d)\n    _anfrage_vermerken()\n', '    token = _cv.set(d)\n', 1),
    ("Halter-Merkmal nicht gelesen", ZL, 'nur_namen = _sensibel() or bool(halter.get("sensibel"))',
     'nur_namen = _sensibel()', 1),
    ("sensibel mit konkretem Pfad", ZL, 'muster if (nur_namen and muster) else', 'False or', 1),
    ("Pfad nicht gekappt", ZL, 'return pfad if len(pfad) <= PFAD_MAX else', 'return pfad if True else', 1),
    ("Werte nicht gekappt", ZL, '    return s if len(s) <= WERT_MAX else s[:WERT_MAX] + "…"', "    return s", 1),
    ("Wiederholung nicht gezaehlt", ZL, '            if alt is not None and beginn - alt["beginn"] < WIEDERHOLUNG_S:',
     "            if False:", 1),
    ("Zaehler fehlt in der Folgezeile", ZL, '                e["wiederholt"] = alt["n"]', "                pass", 1),
    ("Aenderungen zusammengefasst", ZL, '    if methode in LESEND and 200 <= e["status"] < 400:',
     '    if 200 <= e["status"] < 400:', 1),
    ("Fehlschlaege zusammengefasst", ZL, '    if methode in LESEND and 200 <= e["status"] < 400:',
     "    if methode in LESEND:", 1),
    ("lesend nach syslog", ZL, '    if e.get("methode") not in LESEND:\n        try:\n            lg = _syslog_logger()',
     "    if True:\n        try:\n            lg = _syslog_logger()", 1),
    ("Doppel aus Sicherheitsprotokoll bleibt", ZL,
     '                if any(abs(t - x["ts"]) <= 120 for t in ts_liste):', "                if False:", 1),
    ("Wiederholungen nicht in Sitzungsanzahl", ZL,
     ' + int(roh.get("wiederholt") or 0) + n_offen', " + n_offen", 1),
    ("Abmeldung nicht erkannt", ZL, '            if roh.get("route") == "/api/logout"',
     '            if roh.get("route") == "/api/abmelden"', 1),
    ("nur Aenderungen wirkungslos", ZL, '        if nur_aenderungen and not x.get("aenderung"):',
     "        if False:", 1),
    ("Sitzungsfilter wirkungslos", ZL,
     '        if sitzung and not str(x.get("sitzung", "")).lower().startswith(sitzung):', "        if False:", 1),
    ("Benutzer ohne Normierung", ZL,
     "    return f in g or (bool(norm(gespeichert)) and norm(filter_wert) in norm(gespeichert))",
     "    return f in g", 1),
    ("Aufbewahrung loescht Zeilen ohne Zeit", ZL,
     "                if isinstance(ts, (int, float)) and ts < cutoff_ts:",
     "                if not isinstance(ts, (int, float)) or ts < cutoff_ts:", 1),
    ("Aufbewahrung ohne 0600", ZL, "                os.chmod(tmp, 0o600)", "                pass", 1),
    ("Abmeldung traegt nicht nach", ZL, '        nachtragen(e["sitzung"])\n', "        pass\n", 1),
    ("Nachtrag fuer alle Sitzungen", ZL, '                   if v["n"] and (sitzung is None or k[0] == sitzung)]',
     '                   if v["n"]]', 1),
    ("offene Zaehler nicht gelesen", ZL, "    noch_offen = offen()", "    noch_offen = {}", 1),
    ("Nachtrag zaehlt als Aufruf", ZL, '(0 if roh.get("nachtrag") else 1)', "1", 1),
    ("Stopp-Hook ohne Nachtrag", MA, "        zugriffs_log.nachtragen()\n", "        pass\n", 1),
    ("verify_token vermerkt nicht", MA,
     "                _zl.vermerken(_norm_login(username), int(ts), _sitzung.schluessel(sig))",
     "                pass", 1),
    ("Middleware ausserhalb der Pfad-Schicht", MA,
     "app.add_middleware(_zugriffs_log.ZugriffsMiddleware)\n\napp.add_middleware(_AnfragePfadMiddleware)",
     "app.add_middleware(_AnfragePfadMiddleware)\n\napp.add_middleware(_zugriffs_log.ZugriffsMiddleware)", 1),
    ("Admin-Kennzeichen nicht uebergeben", MA, "        _zl.uebernehmen(admin=", "        dict(admin=", 1),
    ("Endpunkt ohne Admin-Schranke", MA,
     'limit: int = 500, _u: str = Depends(require_local_auth)):\n    """Benutzerverlauf',
     'limit: int = 500, _u: str = Depends(require_auth)):\n    """Benutzerverlauf', 1),
    ("Aufbewahrung nicht eingetragen", LR, '                     ("zugriff", _prune_zugriff),\n', "", 1),
    # Vorschlaege fuer die Dienst-Netze (seit 2026-12-10)
    ('Loopback als Vorschlag', ZL, '    if a.version != 4 or a.is_loopback or a.is_unspecified:\n',
     '    if a.version != 4:\n', 1),
    ('IPv6 als Vorschlag', ZL, '    if a.version != 4 or a.is_loopback or a.is_unspecified:\n',
     '    if a.is_loopback or a.is_unspecified:\n', 1),
    ('Einzeladressen statt Netze', ZL, '        netz = str(ipaddress.ip_network(f"{ip}/{_WEB_ANM_PRAEFIX}", strict=False))\n',
     '        netz = ip + "/32"\n', 1),
    ('Adressen je Netz nicht gezaehlt', ZL, '        g["adressen"].add(ip)\n', '', 1),
    ('Konten nur bis fuenf gezaehlt', ZL, '"konten_zahl": len(g["konten"])', '"konten_zahl": len(sorted(g["konten"])[:5])', 1),
    ('IPv4-gemappt bleibt gemappt', ZL, '    if getattr(a, "ipv4_mapped", None):\n        a = a.ipv4_mapped\n',
     '', 1),
    ('Anfragen statt Sitzungen gezaehlt', ZL, '        g["sitzungen"].add(str(e.get("sitzung") or benutzer))\n',
     '        g["sitzungen"].add(len(g["sitzungen"]))\n', 1),
    ('Anfragen ohne Anmeldung als Vorschlag', ZL, '        if not benutzer or not ip:\n',
     '        if not ip:\n', 1),
    ('Zwischenspeicher ohne Frist', ZL, '        if c and jetzt - c[0] < _WEB_ANM_FRIST_S:\n',
     '        if c:\n', 1),
    ('Zwischenspeicher gibt sein Original heraus', ZL, '            return [dict(x) for x in c[1]]\n',
     '            return c[1]\n', 1),
    ('nach Zeit statt nach Konten sortiert', ZL, '    liste.sort(key=lambda x: (x["konten_zahl"], x["zuletzt"]), reverse=True)\n',
     '    liste.sort(key=lambda x: x["zuletzt"], reverse=True)\n', 1),
    ('bei Gleichstand aelteste zuerst', ZL, '    liste.sort(key=lambda x: (x["konten_zahl"], x["zuletzt"]), reverse=True)\n',
     '    liste.sort(key=lambda x: (-x["konten_zahl"], x["zuletzt"]))\n', 1),
    ('Status liest im Event-Loop', MA, '        res["web_anmeldungen"] = await asyncio.to_thread(zugriffs_log.web_anmeldungen)\n',
     '        res["web_anmeldungen"] = zugriffs_log.web_anmeldungen()\n', 1),
]


def lauf(wurzel: Path) -> tuple[int, int, str]:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run([sys.executable, str(wurzel / "tests" / "test_zugriffs_log.py")],
                       env=env, capture_output=True, text=True, timeout=180, cwd=str(wurzel))
    return p.returncode, len(re.findall(r"^\s*FAIL ", p.stdout, re.M)), p.stdout + p.stderr


def main() -> int:
    if not WAECHTER.is_file():
        print("ABBRUCH: Waechter fehlt")
        return 2
    tmp = Path(tempfile.mkdtemp(prefix="gegen_zugriffs_log_"))
    try:
        (tmp / "tests").mkdir()
        shutil.copy2(WAECHTER, tmp / "tests" / WAECHTER.name)
        shutil.copytree(REPO / "backend", tmp / "backend",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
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
