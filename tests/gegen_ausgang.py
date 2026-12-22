#!/usr/bin/env python3
"""Gegenprobe zu test_ausgang.py: beisst der Waechter?

Jede Verfaelschung wird auf eine KOPIE von deploy/security/ausgang.sh
angewendet; der Waechter laeuft gegen die Kopie (JARVIS_AUSGANG_PRUEFLING) und
muss mit Exit 1 rot werden. Die Repo-Datei wird nie angefasst.
Vorher muss der Basislauf gruen sein – sonst ist keine Gegenprobe deutbar.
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
ORIGINAL = REPO / "deploy" / "security" / "ausgang.sh"
WAECHTER = REPO / "tests" / "test_ausgang.py"

VERFAELSCHUNGEN = {
    "Log-Regel vor den Freigaben": (
        '    for r in ${REGELN[@]+"${REGELN[@]}"}; do echo "        $r"; done\n'
        '    for r in ${BLOCKADEN[@]+"${BLOCKADEN[@]}"}; do echo "        $r"; done\n'
        '    echo "        ct state new tcp flags & syn == 0 counter $policy"\n'
        '    echo "        ip daddr 224.0.0.0/4 meta l4proto igmp counter $policy"\n'
        '    echo "        limit rate $LOG_RATE log prefix \\"$praefix\\" flags skuid"\n',
        '    echo "        limit rate $LOG_RATE log prefix \\"$praefix\\" flags skuid"\n'
        '    for r in ${REGELN[@]+"${REGELN[@]}"}; do echo "        $r"; done\n'
        '    for r in ${BLOCKADEN[@]+"${BLOCKADEN[@]}"}; do echo "        $r"; done\n'
        '    echo "        ct state new tcp flags & syn == 0 counter $policy"\n'
        '    echo "        ip daddr 224.0.0.0/4 meta l4proto igmp counter $policy"\n'),
    "Log-Regel vor den Blockaden": (
        '    for r in ${BLOCKADEN[@]+"${BLOCKADEN[@]}"}; do echo "        $r"; done\n'
        '    echo "        ct state new tcp flags & syn == 0 counter $policy"\n'
        '    echo "        ip daddr 224.0.0.0/4 meta l4proto igmp counter $policy"\n'
        '    echo "        limit rate $LOG_RATE log prefix \\"$praefix\\" flags skuid"\n',
        '    echo "        limit rate $LOG_RATE log prefix \\"$praefix\\" flags skuid"\n'
        '    for r in ${BLOCKADEN[@]+"${BLOCKADEN[@]}"}; do echo "        $r"; done\n'
        '    echo "        ct state new tcp flags & syn == 0 counter $policy"\n'
        '    echo "        ip daddr 224.0.0.0/4 meta l4proto igmp counter $policy"\n'),
    "Sperre ohne drop": ('policy="drop"; praefix="$PRAEFIX_DROP"', 'policy="accept"; praefix="$PRAEFIX_DROP"'),
    "Vorgabe sperre statt protokoll": ('MODUS="protokoll"\nREGELN=()', 'MODUS="sperre"\nREGELN=()'),
    "alle mit * erlaubt": ('[[ "$benutzer" != "alle" || "$ziele" != "*" ]] ||', 'true ||'),
    # Befund Q14: ein Netz kuerzer als /8 wirkt wie "*"
    "alle mit 0.0.0.0/0 erlaubt": ('if [[ "$benutzer" == "alle" ]] && (( ZIEL_KUERZESTES < 8 )); then', 'if false; then'),
    "Grenze nur /0 statt kuerzer als /8": ('(( ZIEL_KUERZESTES < 8 ))', '(( ZIEL_KUERZESTES < 1 ))'),
    "Grenze zu weit (/8 abgewiesen)": ('(( ZIEL_KUERZESTES < 8 ))', '(( ZIEL_KUERZESTES < 9 ))'),
    "Netzpruefung auch fuer einzelne Konten": ('if [[ "$benutzer" == "alle" ]] && (( ZIEL_KUERZESTES', 'if (( ZIEL_KUERZESTES'),
    # Befund Review N2: Schreibweise der Adresse/des Praefixes
    "alte Pruefung zurueck (Grenze als Text, Praefix mit fuehrender Null, oktal)": [
        ("(/(0|[1-9][0-9]?))?", "(/([0-9]{1,2}))?"),
        ("praefix=$(( 10#${BASH_REMATCH[6]} ))", "praefix=$(( BASH_REMATCH[6] ))"),
        ('if [[ "$benutzer" == "alle" ]] && (( ZIEL_KUERZESTES < 8 )); then',
         'if [[ "$benutzer" == "alle" && ",$ziele," =~ /[0-7], ]]; then')],
    "Praefix mit fuehrender Null angenommen": ("(/(0|[1-9][0-9]?))?", "(/([0-9]{1,2}))?"),
    "Oktett mit fuehrender Null angenommen": ("OKTETT='(0|[1-9][0-9]{0,2})'", "OKTETT='([0-9]{1,3})'"),
    "Oktett oktal gerechnet (ohne 10#)": [
        ("OKTETT='(0|[1-9][0-9]{0,2})'", "OKTETT='([0-9]{1,3})'"),
        ("(( 10#${BASH_REMATCH[o]} <= 255 ))", "(( BASH_REMATCH[o] <= 255 ))")],
    "kuerzestes Netz nicht gemerkt": ("(( praefix >= ZIEL_KUERZESTES )) || ZIEL_KUERZESTES=$praefix", ":"),
    "nur das letzte Ziel der Zeile zaehlt": ("(( praefix >= ZIEL_KUERZESTES )) || ZIEL_KUERZESTES=$praefix",
                                             "ZIEL_KUERZESTES=$praefix"),
    "uid-Bindung fehlt": ('echo "meta skuid $uid "', 'echo ""'),
    "Portpruefung fehlt": ('    [[ "$p" == "-" ]] && return 0\n', '    return 0\n'),
    "Zielpruefung fehlt": ('|| fehler "Ziel ungueltig (Adresse, Netz oder Name): $teil"', '|| true'),
    # DNS-Namen und Muster
    "Name mit beliebigen Zeichen": ('|| fehler "Ziel ungueltig (Adresse, Netz oder Name): $n"', '|| true'),
    "Name ohne Punkt erlaubt": ('[[ "$n" == *.* && ', '[[ '),
    "Muster ueber eine ganze Endung": ("""(^|\\.)[^.*]+\\.[^.*]*[a-z][^.*]*$ ]]""", """[a-z]*$ ]]"""),
    # Mythos P20: oeffentliche Endungen
    "Muster unter oeffentlicher Endung": ('    ! _oeffentliche_endung "$fest" \\\n', '    true \\\n'),
    "Platzhalterregel der Liste uebersehen": ('    [[ "$f" == *.* ]] && grep -Fxq -- "*.${f#*.}"', '    false && grep -Fxq -- "*.${f#*.}"'),
    "Ausnahmeregel der Liste uebersehen": ('&& ! grep -Fxq -- "!$f" "$PSL" ', ''),
    "fester Teil ab dem letzten * statt dahinter": ('fest="${fest#*.}"', 'fest="${fest#.}"'),
    "ohne Liste angenommen": ('    [[ -r "$PSL" ]] || fehler', '    [[ -r "$PSL" ]] || return 1; false || fehler'),
    "Muster, das fremde Namen trifft": ("""(^|\\.)[^.*]+\\.[^.*]""", """[^.*]+\\.[^.*]"""),
    "Laenge des Namens ungeprueft": ('(( ${#n} <= 120 )) ||', 'true ||'),
    "Laenge eines Namensteils ungeprueft": ('do (( ${#teil} <= 63 )) ||', 'do true ||'),
    "Komma am Ende": ('[[ "$z" != *, ]] ||', 'true ||'),
    "Grossschreibung bleibt": ('teil="${teil,,}"; ', ''),
    "Name ohne Benutzerbindung": ('_regel "$wort" "${wer}ip daddr @', '_regel "$wort" "ip daddr @'),
    "nur die Adressen, Namen fallen weg": ('for name in ${ZIEL_NAMEN[@]+"${ZIEL_NAMEN[@]}"}; do', 'for name in; do'),
    "Menge doppelt angelegt": ('[[ " ${MENGEN[*]-} " == *" $name "* ]] || MENGEN', 'MENGEN'),
    "Menge ohne Frist": ('flags timeout; size', 'size'),
    "Warteschlange ohne bypass": ('ct direction reply queue flags bypass to', 'ct direction reply queue to'),
    "Anfragen-Warteschlange ohne bypass": ('ct direction original queue flags bypass to', 'ct direction original queue to'),
    "auch Antworten ohne Anfrage": (' ct direction reply queue', ' queue'),
    "Benutzermuster ohne Treffer erlaubt": ('[[ -n "$uids" ]] || fehler', '[[ -n "$uids" ]] || uids=0; true || fehler'),
    "Benutzermuster mit Zeichenklassen": ('[[ "$muster" =~ ^[A-Za-z0-9._*-]+$ ]] ||', 'true ||'),
    "Benutzermuster trifft alle": ('if [[ "$name" == $muster ]]; then', 'if true; then'),
    "unbekannter Benutzer bricht nicht ab": ('uid="$(_uid "$muster")" || exit 1', 'uid="$(_uid "$muster")" || true'),
    "* als Benutzer wird zum Muster": ('[[ "$benutzer" =~ ^\\*+$ ]] && benutzer="alle"', 'true'),
    "Log ohne uid": (' flags skuid"', '"'),
    "Log ungedrosselt": ('echo "        limit rate $LOG_RATE log', 'echo "        log'),
    "bestehende Verbindungen fehlen": ('    echo "        ct state established,related accept"\n', ''),
    "Abbaupakete wieder im Protokoll": ('    echo "        ct state invalid counter $policy"\n', ''),
    "Abbaupakete im Sperrmodus durchgelassen": ('ct state invalid counter $policy"', 'ct state invalid counter accept"'),
    "invalid-Regel verwirft auch neue": ('ct state invalid counter $policy"', 'ct state invalid,new counter $policy"'),
    # Nachzuegler (2026-12-11): TCP ohne SYN, das conntrack fuer neu haelt
    "Nachzuegler wieder im Protokoll": ('    echo "        ct state new tcp flags & syn == 0 counter $policy"\n', ''),
    "Nachzuegler im Sperrmodus durchgelassen": ('syn == 0 counter $policy"', 'syn == 0 counter accept"'),
    "Nachzuegler-Regel trifft auch SYN": ('ct state new tcp flags & syn == 0 counter', 'ct state new counter'),
    "Nachzuegler ungezaehlt": ('syn == 0 counter $policy"', 'syn == 0 $policy"'),
    "Nachzuegler vor den Freigaben": (
        '    for r in ${REGELN[@]+"${REGELN[@]}"}; do echo "        $r"; done\n'
        '    for r in ${BLOCKADEN[@]+"${BLOCKADEN[@]}"}; do echo "        $r"; done\n'
        '    echo "        ct state new tcp flags & syn == 0 counter $policy"\n',
        '    echo "        ct state new tcp flags & syn == 0 counter $policy"\n'
        '    for r in ${REGELN[@]+"${REGELN[@]}"}; do echo "        $r"; done\n'
        '    for r in ${BLOCKADEN[@]+"${BLOCKADEN[@]}"}; do echo "        $r"; done\n'),
    # IGMP (2026-12-13): Mitgliedsmeldungen des Kernels, ohne Socket und UID
    "IGMP wieder im Protokoll": ('    echo "        ip daddr 224.0.0.0/4 meta l4proto igmp counter $policy"\n', ''),
    "IGMP im Sperrmodus durchgelassen": ('igmp counter $policy"', 'igmp counter accept"'),
    "IGMP-Regel trifft alles": ('ip daddr 224.0.0.0/4 meta l4proto igmp counter $policy"', 'counter $policy"'),
    "IGMP-Regel ohne Zielbedingung": ('ip daddr 224.0.0.0/4 meta l4proto igmp counter', 'meta l4proto igmp counter'),
    "IGMP-Regel nur 224.0.0.0/24": ('ip daddr 224.0.0.0/4 meta', 'ip daddr 224.0.0.0/24 meta'),
    "IGMP-Regel trifft auch udp": ('meta l4proto igmp counter', 'meta l4proto { igmp, udp } counter'),
    "IGMP ungezaehlt": ('igmp counter $policy"', 'igmp $policy"'),
    "IGMP mit Kommentar": ('igmp counter $policy"', 'igmp counter $policy comment \\"kernel\\""'),
    "IGMP vor den Freigaben": (
        '    for r in ${REGELN[@]+"${REGELN[@]}"}; do echo "        $r"; done\n'
        '    for r in ${BLOCKADEN[@]+"${BLOCKADEN[@]}"}; do echo "        $r"; done\n'
        '    echo "        ct state new tcp flags & syn == 0 counter $policy"\n'
        '    echo "        ip daddr 224.0.0.0/4 meta l4proto igmp counter $policy"\n',
        '    echo "        ip daddr 224.0.0.0/4 meta l4proto igmp counter $policy"\n'
        '    for r in ${REGELN[@]+"${REGELN[@]}"}; do echo "        $r"; done\n'
        '    for r in ${BLOCKADEN[@]+"${BLOCKADEN[@]}"}; do echo "        $r"; done\n'
        '    echo "        ct state new tcp flags & syn == 0 counter $policy"\n'),
    "anhaengen statt ersetzen": ('    echo "delete table inet $TABELLE"\n', ''),
    # udp/tcp (2026-12-06)
    "udp/tcp abgewiesen": ('            tcp|udp|icmp|udp/tcp) ;;\n', '            tcp|udp|icmp) ;;\n'),
    "tcp/udp nicht als udp/tcp": ('            tcp/udp) proto="udp/tcp" ;;\n', '            tcp/udp) ;;\n'),
    "udp/tcp nur als tcp": ('then was="meta l4proto { tcp, udp } th dport', 'then was="tcp dport'),
    "udp/tcp ohne Ports nur tcp": ('"-" ]]; then was="meta l4proto { tcp, udp }"', '"-" ]]; then was="meta l4proto tcp"'),
    "udp/tcp mit Ports ohne Portbedingung": ('was="meta l4proto { tcp, udp } th dport { ${ports//,/, } }"', 'was="meta l4proto { tcp, udp }"'),
    # Blockaden (2026-12-06)
    "blockiere abgewiesen": ('[[ ( "$wort" == "erlaube" || "$wort" == "blockiere" ) &&', '[[ ( "$wort" == "erlaube" ) &&'),
    "Blockade laesst durch": ('else urteil="counter drop"; fi', 'else urteil="accept"; fi'),
    "Blockade ungezaehlt": ('else urteil="counter drop"; fi', 'else urteil="drop"; fi'),
    "Blockade wird protokolliert": ('else urteil="counter drop"; fi', 'else urteil="counter log drop"; fi'),
    "Blockade landet bei den Freigaben": ('if [[ "$1" == "erlaube" ]]; then REGELN+=("$2"); else BLOCKADEN+=("$2"); fi',
                                          'REGELN+=("$2")'),
    "Blockaden vor den Freigaben": (
        '    for r in ${REGELN[@]+"${REGELN[@]}"}; do echo "        $r"; done\n'
        '    for r in ${BLOCKADEN[@]+"${BLOCKADEN[@]}"}; do echo "        $r"; done\n',
        '    for r in ${BLOCKADEN[@]+"${BLOCKADEN[@]}"}; do echo "        $r"; done\n'
        '    for r in ${REGELN[@]+"${REGELN[@]}"}; do echo "        $r"; done\n'),
    "Blockaden fallen weg": ('    for r in ${BLOCKADEN[@]+"${BLOCKADEN[@]}"}; do echo "        $r"; done\n', ''),
    "MODUS ungeprueft": ('*) fehler "Zeile $nr: MODUS muss', '*) MODUS=protokoll; : "'),
}


def lauf(pruefling):
    env = dict(os.environ, JARVIS_AUSGANG_PRUEFLING=str(pruefling))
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
    nicht_erkannt = 0
    with tempfile.TemporaryDirectory() as d:
        for name, paare in VERFAELSCHUNGEN.items():
            # ein Paar (alt, neu) oder eine Liste solcher Paare (eine Verfaelschung an
            # mehreren Stellen, z. B. die alte Pruefung als Ganzes)
            neu_text = text
            for alt, neu in ([paare] if isinstance(paare, tuple) else paare):
                if neu_text.count(alt) != 1:
                    print(f"  ABBRUCH: Stelle fuer '{name}' nicht eindeutig im Original")
                    return 2
                neu_text = neu_text.replace(alt, neu)
            kopie = Path(d) / "ausgang.sh"
            kopie.write_text(neu_text)
            rc, aus = lauf(kopie)
            fails = aus.count("✗")
            if rc == 1 and fails:   # Absturz endet auch mit 1, misst aber nichts
                print(f"  ✓ {name}: erkannt ({fails} FAIL)")
            else:
                nicht_erkannt += 1
                print(f"  ✗ {name}: NICHT erkannt (rc={rc})")
    print(f"\n{len(VERFAELSCHUNGEN) - nicht_erkannt}/{len(VERFAELSCHUNGEN)} erkannt")
    return 1 if nicht_erkannt else 0


if __name__ == "__main__":
    sys.exit(main())
