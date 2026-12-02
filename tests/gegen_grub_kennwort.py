#!/usr/bin/env python3
"""Gegenprobe zu test_grub_kennwort.py: beisst der Waechter?

Jede Verfaelschung trifft eine KOPIE von deploy/security/grub_kennwort.sh
(JARVIS_GRUB_PRUEFLING); der Waechter muss mit Exit 1 rot werden. Die Repo-Datei
wird nie angefasst. Vorher muss der Basislauf gruen sein.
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
ORIGINAL = REPO / "deploy" / "security" / "grub_kennwort.sh"
WAECHTER = REPO / "tests" / "test_grub_kennwort.py"

# Name: Liste von (alt, neu) – mehrere, wo zwei Schranken dieselbe Frage beantworten
VERFAELSCHUNGEN = {
    "Start nicht freigegeben": [('  menuentry_id_option="--unrestricted --id"\n', '  menuentry_id_option="--id"\n')],
    "Freigabe nicht exportiert": [('fi\nexport menuentry_id_option\nGRUB\n', 'fi\nGRUB\n')],
    "erzeugte Datei prueft 10_linux nicht": [
        ('if [ -z "\\$zeilen" ] || printf \'%s\\\\n\' "\\$zeilen" | grep -qvF \'menuentry_id_option\'; then', 'if false; then')],
    "--pruefen sieht eine geaenderte 10_linux nicht": [
        ('    if ! _vorlage_ok; then\n', '    if false; then\n')],
    "fertige grub.cfg ungeprueft uebernommen": [('    elif ! grund="$(cfg_pruefen "$neu")"; then :\n', '')],
    "Quelldatei bleibt nach Fehlschlag": [
        ('if [[ -n "$alt" ]]; then _datei_schreiben "${alt}x"; else rm -f "$DATEI"; fi', ':')],
    "altes Kennwort nach Fehlschlag verloren": [('then _datei_schreiben "${alt}x"; else', 'then rm -f "$DATEI"; else')],
    "Zwischendatei bleibt liegen": [('    rm -f "$neu" "$neu.new"\n    if [[ -n "$alt" ]]', '    if [[ -n "$alt" ]]')],
    "zu kurze Kennwoerter erlaubt": [('(( ${#eins} >= MIN_LAENGE ))', '(( ${#eins} >= 0 ))')],
    "Wiederholung ungeprueft": [('[[ "$eins" == "$zwei" ]]', 'true')],
    "y und z erlaubt": [('^[a-xA-X0-9.,]+$', '^[a-zA-Z0-9.,]+$')],
    "jedes Zeichen erlaubt": [('( LC_ALL=C; [[ "$eins" =~ ^[a-xA-X0-9.,]+$ ]] )', 'true')],
    "wenige Iterationen": [('ITERATIONEN=100000', 'ITERATIONEN=1000')],
    "Quelldatei fuer alle lesbar": [('    chmod 0700 "$tmp"\n', '    chmod 0755 "$tmp"\n')],
    "grub.cfg-Rechte ungeprueft": [('if [[ "$rechte" != *00 ]]', 'if false')],
    "Kennwort als Argument": [('    wert="$(printf', '    grub-mkpasswd-pbkdf2 "$KENNWORT" </dev/null >/dev/null 2>&1 || true\n    wert="$(printf')],
    "Entfernen trotz Fehlschlag": [('    _datei_schreiben "$merk"\n', '')],
}


def lauf(pruefling):
    env = dict(os.environ, JARVIS_GRUB_PRUEFLING=str(pruefling))
    p = subprocess.run([sys.executable, str(WAECHTER)], capture_output=True, text=True, timeout=300, env=env)
    return p.returncode, p.stdout


def main():
    if not ORIGINAL.is_file() or not WAECHTER.is_file():
        print("ABBRUCH: Original oder Waechter fehlt")
        return 2
    rc, aus = lauf(ORIGINAL)
    if rc != 0:
        print(f"ABBRUCH: Basislauf nicht gruen (rc={rc})\n{aus[-800:]}")
        return 2
    print("Basislauf gruen.")
    text = ORIGINAL.read_text()
    nicht = 0
    with tempfile.TemporaryDirectory() as d:
        for name, tausch in VERFAELSCHUNGEN.items():
            neu_text = text
            for alt, neu in tausch:
                if neu_text.count(alt) != 1:
                    print(f"  ABBRUCH: Stelle fuer '{name}' nicht eindeutig ({neu_text.count(alt)}x)")
                    return 2
                neu_text = neu_text.replace(alt, neu)
            kopie = Path(d) / "grub_kennwort.sh"
            kopie.write_text(neu_text)
            rc, aus = lauf(kopie)
            if rc == 1 and "ERGEBNIS" in aus:
                print(f"  ✓ {name}: erkannt ({aus.count('  FAIL ')} FAIL)")
            else:
                nicht += 1
                print(f"  ✗ {name}: NICHT erkannt (rc={rc})")
    print(f"\n{len(VERFAELSCHUNGEN) - nicht}/{len(VERFAELSCHUNGEN)} erkannt")
    return 1 if nicht else 0


if __name__ == "__main__":
    sys.exit(main())
