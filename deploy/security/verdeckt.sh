#!/usr/bin/env bash
# Geheimnis an der Konsole nur verdeckt eingeben (Haertungsliste, Punkt 84).
#
# WARUM: ein Kennwort oder Token in einer Befehlszeile steht in der Prozessliste (fuer
# jeden lokalen Benutzer lesbar), im Verlauf der Shell, in sudo.log und im
# Audit-Protokoll. Es gilt dann als offengelegt und muss im Zielsystem neu erzeugt
# werden. Dieses Skript fragt mit systemd-ask-password und reicht den Wert weiter,
# ohne dass er je Argument oder Umgebungsvariable wird.
#
#   bash verdeckt.sh "Frage" -- BEFEHL [ARGUMENT …]
#       der Befehl bekommt das Geheimnis auf der Standardeingabe (eine Zeile)
#   bash verdeckt.sh --datei "Frage" -- BEFEHL … {} …
#       fuer Programme, die nur eine Datei lesen: {} wird durch den Pfad einer Datei
#       in /run ersetzt (Arbeitsspeicher, 0600), die danach geloescht wird
#
# Der Exit-Code ist der des Befehls. 2 = falscher Aufruf, 3 = keine Eingabe.
# Werte des Dienstes (Tokens, Sammelzugaenge) gehoeren NICHT hierher, sondern in die
# Einstellungen – dort werden sie verschluesselt abgelegt.
set -euo pipefail
set +x                      # auch bei "bash -x" nie den Wert ausgeben
ulimit -c 0                 # kein Speicherabbild mit dem Wert
umask 077

ABLAGE="${JARVIS_VERDECKT_ABLAGE:-/run}"

hilfe() {
    echo "Aufruf: $0 [--datei] \"Frage\" -- BEFEHL [ARGUMENT …]" >&2
    echo "        mit --datei steht {} fuer den Pfad der Datei" >&2
    exit 2
}

datei=0
if [[ "${1:-}" == "--datei" ]]; then datei=1; shift; fi
[[ $# -ge 3 && -n "$1" && "$1" != -* && "$2" == "--" ]] || hilfe
frage="$1"; shift 2

if (( datei )); then
    platz=0
    for a in "$@"; do if [[ "$a" == *"{}"* ]]; then platz=1; fi; done
    (( platz )) || { echo "FEHLER: mit --datei muss {} im Befehl stehen" >&2; exit 2; }
fi
command -v systemd-ask-password >/dev/null || { echo "FEHLER: systemd-ask-password fehlt" >&2; exit 3; }

wert="$(systemd-ask-password "$frage")" || { echo "FEHLER: keine Eingabe" >&2; exit 3; }
[[ -n "$wert" ]] || { echo "FEHLER: leere Eingabe" >&2; exit 3; }

rc=0
if (( datei )); then
    ordner="$(mktemp -d "$ABLAGE/jarvis-verdeckt.XXXXXX")"
    trap 'rm -rf -- "$ordner"' EXIT
    trap 'exit 130' INT TERM HUP
    printf '%s' "$wert" > "$ordner/geheimnis"      # printf ist eingebaut: kein Prozess
    unset wert
    befehl=()
    for a in "$@"; do befehl+=("${a//"{}"/"$ordner/geheimnis"}"); done
    "${befehl[@]}" || rc=$?
else
    # Prozess-Umleitung statt Pipe: der Exit-Code bleibt der des Befehls, auch wenn er
    # die Eingabe nicht zu Ende liest
    "$@" < <(printf '%s\n' "$wert") || rc=$?
    unset wert
fi
exit "$rc"
