#!/usr/bin/env python3
"""Gegenprobe zu tests/test_tls_verwahrung.py und dem Verwahrungs-Teil von
tests/test_zert_bestand.py: beissen sie?

BISS-Proben drehen eine Zusage im Produkt zurueck – erwartet ist mindestens ein
FAIL mehr als im Basislauf. ABBRUCH-Proben nehmen dem Waechter die
Messgrundlage – erwartet ist Exit 2, das zaehlt NICHT als Biss.

Nicht als Probe gefuehrt, mit Grund:
  * „Testmodus nimmt das echte certs/“ – lokal gibt es kein /opt/jarvis/certs,
    die Sabotage waere wirkungslos und die Probe stumm.
  * Sandbox-Sperre: tls.key und das Credential faengt die BESTEHENDE Sperre
    (``\.key``, ``/run/credentials``, ``CREDENTIALS_DIRECTORY``) – ein eigenes
    Muster waere eine zweite Schranke fuer dieselbe Frage und blieb in der
    ersten Fassung dieser Gegenprobe stumm. Der Waechter prueft die Wirkung.

Vorher Basislauf, danach Byte-Gleichheit per md5. Ohne Bytecode.

Lauf:  python3 tests/gegen_tls_verwahrung.py
Exit 0 = alle Proben wie erwartet, 1 = mindestens eine nicht, 2 = konnte nicht laufen
"""
from __future__ import annotations

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)


import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
W_TLS = "tests/test_tls_verwahrung.py"
W_BESTAND = "tests/test_zert_bestand.py"
ZK = "backend/broker/zert_kopie.py"
HS = "deploy/security/haertung_installieren.sh"
ST = "start_jarvis.sh"
ED = "backend/eigene_dateien.py"
SEC = "backend/security.py"

# (Name, Datei, alt, neu, Waechter)
BISS_PROBEN = [
    ("verwahren prueft die Passung nicht", ZK,
     "    if not zert or not passt(schluessel, zert):\n",
     "    if not zert:\n", W_TLS),
    ("aufraeumen loescht ohne Byte-Vergleich", ZK,
     "        if not schluessel or _ablage_lesen(ziel) != schluessel:\n",
     "        if not schluessel:\n", W_TLS),
    ("certs/server.key wird durch einen Verweis gelesen", ZK,
     "        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd)\n",
     "        fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK, dir_fd=dfd)\n", W_TLS),
    ("Ablage-Ordner wird angelegt (Systemdisk)", ZK,
     "    dfd = os.open(ordner, os.O_RDONLY | os.O_DIRECTORY)\n    try:\n        if os.geteuid()",
     "    os.makedirs(ordner, exist_ok=True)\n"
     "    dfd = os.open(ordner, os.O_RDONLY | os.O_DIRECTORY)\n    try:\n        if os.geteuid()", W_TLS),
    ("waehlen nimmt immer das Credential", ZK,
     "    if schluessel and zert and not passt(cred, zert) and passt(schluessel, zert):\n",
     "    if False:\n", W_TLS),
    ("Let's Encrypt schreibt trotz Verwahrung nach certs/", ZK,
     "    if verwahrt():\n        _ablegen(ablage(), inhalte.pop(SCHLUESSEL)[0])\n",
     "    if False:\n        _ablegen(ablage(), inhalte.pop(SCHLUESSEL)[0])\n", W_TLS),
    ("Ablage folgt nicht dem Verweis des Hauptschluessels", ZK,
     "    return os.path.join(os.path.dirname(os.path.realpath(haupt)), ABLAGE_NAME)\n",
     "    return os.path.join(os.path.dirname(haupt), ABLAGE_NAME)\n", W_TLS),
    ("Drop-in auch ohne verwahrten Schluessel", HS,
     '    if [ -n "$TLS_DATEI" ] && [ -s "$TLS_DATEI" ]; then\n',
     '    if [ -n "$TLS_DATEI" ]; then\n', W_TLS),
    ("certs/server.key wird VOR dem Drop-in entfernt", HS,
     '    tls_erg="$("$TLS_PY" -I "$ZERT_SKRIPT" --verwahren "$TLS_CERTS")" || tls_erg="fehler"\n',
     '    tls_erg="$("$TLS_PY" -I "$ZERT_SKRIPT" --verwahren "$TLS_CERTS")" || tls_erg="fehler"\n'
     '    "$TLS_PY" -I "$ZERT_SKRIPT" --aufraeumen "$TLS_CERTS" >/dev/null || true\n', W_TLS),
    ("kein Nachstart ohne TLS-Credential", HS,
     '    if "$SYSTEMCTL" is-active --quiet jarvis.service && [ ! -e "$CRED_TLS_DATEI" ]; then\n',
     '    if false; then\n', W_TLS),
    ("start_jarvis.sh: Auswahl wird ignoriert", ST,
     '        && [ -n "$_tls_wahl" ] && TLS_SCHLUESSEL="$_tls_wahl"\n',
     '        && false\n', W_TLS),
    ("start_jarvis.sh: uvicorn bekommt fest certs/server.key", ST,
     '    --ssl-keyfile "$TLS_SCHLUESSEL" --ssl-certfile ./certs/server.crt \\\n',
     '    --ssl-keyfile ./certs/server.key --ssl-certfile ./certs/server.crt \\\n', W_TLS),
    ("AIDE-Register kennt die Ablage nicht", ED,
     '         "/etc/jarvis/tls.key", "/srv/jarvis/schluessel/tls.key",\n',
     '\n', W_TLS),
    ("AIDE-Register kennt den Drop-in nicht", ED,
     '         "/etc/systemd/system/jarvis.service.d/45-tls.conf",\n',
     '\n', W_TLS),
    ("Entfernen aus certs/ wird nicht vermerkt", ZK,
     "    with _vermerkt(os.path.join(os.path.abspath(certs_dir), SCHLUESSEL)):\n"
     "        os.unlink(SCHLUESSEL, dir_fd=dfd)\n",
     "    os.unlink(SCHLUESSEL, dir_fd=dfd)\n", W_TLS),
    ("Haertungsskript vermerkt den neuen Drop-in nicht", HS,
     '        [ "$tls_neu" = "1" ] && "$TLS_PY" -I "$ED_SKRIPT" --vermerken "$TLS_DROPIN" "$tls_sha" >/dev/null 2>&1\n',
     '', W_TLS),
    ("Kommandozeile setzt die Testwurzel doppelt", ED,
     '        print("vermerkt" if vermerken(argv[2], vorher, sha(argv[2])) else "nichts")\n',
     '        print("vermerkt" if vermerken(_p(argv[2]), vorher, sha(_p(argv[2]))) else "nichts")\n', W_TLS),
    ("ensure_certificates erzeugt neu, wenn nur der Schluessel fehlt", SEC,
     "    if CERT_FILE.exists():\n        if not KEY_FILE.exists() and not schluessel_verwahrt():\n",
     "    if CERT_FILE.exists() and KEY_FILE.exists():\n        if not KEY_FILE.exists() and not schluessel_verwahrt():\n",
     W_BESTAND),
]

ABBRUCH_PROBEN = [
    ("passt() unterscheidet nichts (Messgrundlage weg)", ZK,
     "    return bool(a) and a == b\n", "    return True\n", W_TLS),
]

PROBEN = BISS_PROBEN + ABBRUCH_PROBEN
# Register: JEDE Datei, die eine Probe anfasst, gehoert gesichert.
DATEIEN = [ZK, HS, ST, ED, SEC, W_TLS, W_BESTAND]


def md5(pfad: str) -> str:
    return hashlib.md5((ROOT / pfad).read_bytes()).hexdigest()


def lauf(waechter: str) -> tuple[int, int]:
    """(FAIL-Anzahl, Returncode). FAIL = -1, wenn die Bilanzzeile fehlt."""
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, str(ROOT / waechter)], capture_output=True,
                       text=True, timeout=600, cwd=str(ROOT), env=env)
    m = re.search(r"Ergebnis: (\d+) OK, (\d+) FAIL", r.stdout)
    if not m:
        return -1, r.returncode
    return int(m.group(2)), r.returncode


def main() -> int:
    fehlend = {p[1] for p in PROBEN} - set(DATEIEN)
    if fehlend:
        print("ABBRUCH: Probe fasst eine nicht gesicherte Datei an: %s" % sorted(fehlend))
        return 2

    sicherung = {d: (ROOT / d).read_bytes() for d in DATEIEN}
    vorher = {d: md5(d) for d in DATEIEN}

    basis = {}
    for w in (W_TLS, W_BESTAND):
        fails, rc = lauf(w)
        if fails != 0 or rc != 0:
            print("ABBRUCH: Basislauf %s nicht gruen (FAIL=%s, rc=%s)" % (w, fails, rc))
            return 2
        basis[w] = fails
    print("Basislauf gruen.\n")

    gut = 0
    try:
        for probe in PROBEN:
            name, datei, alt, neu, waechter = probe
            pfad = ROOT / datei
            text = pfad.read_text(encoding="utf-8")
            if text.count(alt) != 1:
                print("  ???  %-62s Anker %dx gefunden" % (name, text.count(alt)))
                continue
            pfad.write_text(text.replace(alt, neu), encoding="utf-8")
            try:
                fails, rc = lauf(waechter)
            finally:
                pfad.write_bytes(sicherung[datei])
            if probe in ABBRUCH_PROBEN:
                if rc == 2:
                    gut += 1
                    print("  ABBR %-62s Exit 2 wie erwartet" % name)
                else:
                    print("  ZAHN %-62s Exit %s statt 2 (FAIL=%s)" % (name, rc, fails))
            elif fails > basis[waechter]:
                gut += 1
                print("  BISS %-62s %d FAIL" % (name, fails))
            elif rc == 2:
                print("  ZAHN %-62s Exit 2 – konnte nicht messen, KEIN Biss" % name)
            else:
                print("  ZAHN %-62s %d FAIL – beisst NICHT" % (name, fails))
    finally:
        for d, inhalt in sicherung.items():
            (ROOT / d).write_bytes(inhalt)

    nachher = {d: md5(d) for d in DATEIEN}
    if nachher != vorher:
        print("\nABBRUCH: Dateien nach der Probe nicht byte-gleich: %s"
              % [d for d in DATEIEN if nachher[d] != vorher[d]])
        return 2
    print("\n%d/%d Proben verhalten sich wie erwartet "
          "(Dateien byte-gleich wiederhergestellt)" % (gut, len(PROBEN)))
    return 0 if gut == len(PROBEN) else 1


if __name__ == "__main__":
    sys.exit(main())
