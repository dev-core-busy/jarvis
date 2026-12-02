#!/usr/bin/env bash
# GRUB-Kennwort (Haertung D6, Checkliste 34) – als root.
#
# Der uebliche Weg ist der Schalter in den Einstellungen (KI & System ->
# Paket-Updates und Integritaet): dort erzeugt der Root-Broker das Kennwort selbst und
# ruft dieses Skript (backend/broker/grub.py). An der Konsole geht es genauso:
#
#   bash grub_kennwort.sh --pruefen     nur melden (Exit 0 = geschuetzt, 1 = nicht)
#   bash grub_kennwort.sh --setzen      Kennwort abfragen, einrichten oder wechseln
#   bash grub_kennwort.sh --entfernen   Schutz wieder wegnehmen
#
# WIRKUNG: Das Bearbeiten eines Starteintrags ("e") und die GRUB-Konsole ("c")
# verlangen Benutzer und Kennwort. Ohne das startet jeder, der die Konsole der VM
# sieht, mit init=/bin/bash eine root-Shell ohne Anmeldung. Der normale Start, auch
# der eines aelteren Kernels (grub-reboot), bleibt OHNE Abfrage.
#
# DER GEFAEHRLICHE FEHLER ist nicht ein fehlendes Kennwort, sondern ein Server, der
# beim unbeaufsichtigten Neustart danach FRAGT: setzt GRUB "superusers", verlangt
# jeder Eintrag ohne --unrestricted das Kennwort, auch der Standardeintrag (in QEMU
# nachgestellt, tests/live_grub_kennwort.py). Deshalb:
#   * Die Freigabe haengt an $menuentry_id_option, das Debians 10_linux in JEDEN
#     Eintrag schreibt. Keine Datei des GRUB-Pakets wird geaendert – eine geaenderte
#     10_linux erzeugte bei jedem Paket-Update eine Rueckfrage, und
#     unattended-upgrades liesse das Paket dann liegen.
#   * Unsere Datei prueft bei JEDEM update-grub (also bei jedem Kernel-Update), ob
#     10_linux das noch tut. Wenn nicht, gibt sie KEIN Kennwort aus und sagt es:
#     lieber ungeschuetzt als ein Server, der nicht mehr hochkommt.
#   * --setzen erzeugt die neue grub.cfg zuerst daneben, prueft sie und ersetzt die
#     alte erst danach.
#
# KENNWORT: nur Zeichen, die auf deutscher und amerikanischer Tastatur an derselben
# Stelle liegen (kein y, z, keine Umlaute und Sonderzeichen). GRUB kennt nur die
# amerikanische Belegung – ein Kennwort mit "z" liesse sich an der Konsole sonst
# nicht eingeben. Es steht nie in der Befehlszeile und nie im Klartext auf der
# Platte; gespeichert wird nur der PBKDF2-Wert, lesbar allein fuer root.
set -euo pipefail

GRUB_D="${JARVIS_GRUB_D:-/etc/grub.d}"
GRUB_CFG="${JARVIS_GRUB_CFG:-/boot/grub/grub.cfg}"
DATEI="$GRUB_D/01_jarvis_kennwort"      # nach 00_header (dort entsteht die Variable)
BENUTZER="grubadmin"
ITERATIONEN=100000
MIN_LAENGE=16

fehler() { echo "FEHLER: $*" >&2; exit 1; }
_ist_root() {
    [[ -n "${JARVIS_GRUB_TEST:-}" ]] && return 0    # Waechter-Sandkasten
    [[ "$(id -u)" == "0" ]] || fehler "nur als root"
}

# Traegt jeder Eintrag, den 10_linux erzeugt, die Variable? (dieselbe Pruefung
# steht in der erzeugten Datei – dort laeuft sie bei jedem update-grub)
_vorlage_ok() {
    local zeilen
    zeilen="$(grep -E '^[[:space:]]*echo "(menuentry|submenu) ' "$GRUB_D/10_linux" 2>/dev/null || true)"
    [[ -n "$zeilen" ]] && ! grep -qvF 'menuentry_id_option' <<<"$zeilen"
}

_datei_text() {   # $1 = PBKDF2-Wert
    cat <<DATEI
#!/bin/sh
# GRUB-Kennwort (Haertung D6). Erzeugt von deploy/security/grub_kennwort.sh –
# nicht von Hand aendern. Begruendungen stehen dort.
set -e
zeilen="\$(grep -E '^[[:space:]]*echo "(menuentry|submenu) ' "\$(dirname "\$0")/10_linux" 2>/dev/null || true)"
if [ -z "\$zeilen" ] || printf '%s\\n' "\$zeilen" | grep -qvF 'menuentry_id_option'; then
    echo "WARNUNG: 10_linux hat sich geaendert - GRUB-Kennwort NICHT gesetzt, sonst bliebe der Server beim Start stehen (deploy/security/grub_kennwort.sh)." >&2
    exit 0
fi
cat <<'GRUB'
set superusers="$BENUTZER"
export superusers
password_pbkdf2 $BENUTZER $1
if [ x"\${feature_menuentry_id}" = xy ]; then
  menuentry_id_option="--unrestricted --id"
else
  menuentry_id_option="--unrestricted"
fi
export menuentry_id_option
GRUB
DATEI
}

# cfg_pruefen <datei>: geschuetzt UND startet ohne Abfrage? Nennt den Grund.
cfg_pruefen() {
    local cfg="$1" schutz frei erster
    [[ -r "$cfg" ]] || { echo "$cfg nicht lesbar"; return 1; }
    grep -qE '^[[:space:]]*set superusers="[^"]+"' "$cfg" \
        && grep -qE "^[[:space:]]*password_pbkdf2 [^ ]+ grub\\.pbkdf2\\." "$cfg" \
        || { echo "kein Kennwort in $cfg"; return 1; }
    schutz="$(grep -nE '^[[:space:]]*set superusers=' "$cfg" | head -1 | cut -d: -f1)"
    frei="$(grep -nE '^[[:space:]]*menuentry_id_option="--unrestricted' "$cfg" | head -1 | cut -d: -f1)"
    erster="$(grep -nE '^[[:space:]]*(menuentry|submenu) ' "$cfg" | head -1 | cut -d: -f1)"
    [[ -n "$erster" ]] || { echo "kein Starteintrag in $cfg"; return 1; }
    [[ -n "$frei" && "$frei" -gt "$schutz" && "$frei" -lt "$erster" ]] \
        || { echo "Start waere NICHT frei: --unrestricted fehlt vor dem ersten Eintrag"; return 1; }
    # Jeder Eintrag aus 10_linux muss die Variable tragen. Eintraege anderer
    # Quellen (Firmware-Menue, 40_custom) duerfen nach dem Kennwort fragen.
    if sed -n '/^### BEGIN .*\/10_linux ###/,/^### END .*\/10_linux ###/p' "$cfg" \
            | grep -E '^[[:space:]]*(menuentry|submenu) ' | grep -qvF '$menuentry_id_option'; then
        echo "Start waere NICHT frei: ein Linux-Eintrag ohne \$menuentry_id_option"; return 1
    fi
    return 0
}

pruefen() {
    local grund rechte rc=0
    if [[ ! -f "$DATEI" ]]; then
        echo "fehlt   GRUB-Kennwort (einrichten: $0 --setzen)"; return 1
    fi
    rechte="$(stat -c '%a' "$DATEI")"
    if [[ "$rechte" != "700" ]]; then echo "offen   $DATEI hat Rechte $rechte statt 700"; rc=1; fi
    if ! _vorlage_ok; then
        echo "offen   10_linux hat sich geaendert, das naechste update-grub setzt kein Kennwort mehr"; rc=1
    fi
    if grund="$(cfg_pruefen "$GRUB_CFG")"; then
        echo "ok      Bearbeiten und GRUB-Konsole verlangen ein Kennwort, der Start ist frei"
    else
        echo "offen   $grund"; rc=1
    fi
    rechte="$(stat -c '%a' "$GRUB_CFG" 2>/dev/null || echo '?')"
    if [[ "$rechte" != *00 ]]; then echo "offen   $GRUB_CFG ist fuer andere lesbar ($rechte)"; rc=1; fi
    return $rc
}

_kennwort_fragen() {
    local eins zwei
    echo "Kennwort fuer GRUB: mindestens $MIN_LAENGE Zeichen aus a-x, A-X, 0-9, Punkt und Komma." >&2
    echo "(y, z und Sonderzeichen liegen auf der GRUB-Tastatur woanders.) Benutzername: $BENUTZER" >&2
    IFS= read -rsp "Kennwort: " eins || fehler "keine Eingabe"; echo >&2
    IFS= read -rsp "Wiederholen: " zwei || fehler "keine Eingabe"; echo >&2
    [[ "$eins" == "$zwei" ]] || fehler "die Eingaben sind verschieden"
    (( ${#eins} >= MIN_LAENGE )) || fehler "zu kurz (mindestens $MIN_LAENGE Zeichen)"
    # LC_ALL=C: sonst zaehlt a-x je nach Sprache auch Umlaute mit
    ( LC_ALL=C; [[ "$eins" =~ ^[a-xA-X0-9.,]+$ ]] ) || fehler "unzulaessiges Zeichen (erlaubt: a-x, A-X, 0-9, Punkt, Komma)"
    KENNWORT="$eins"
}

setzen() {
    _ist_root
    command -v grub-mkconfig >/dev/null && command -v grub-mkpasswd-pbkdf2 >/dev/null || fehler "GRUB-Werkzeuge fehlen"
    _vorlage_ok || fehler "10_linux sieht anders aus als erwartet – der Start waere nicht sicher frei. Nichts geaendert."
    _kennwort_fragen
    local wert neu="$GRUB_CFG.jarvis" alt="" grund
    # Kennwort nur ueber stdin; die Ausgabe ist uebersetzt, deshalb nach dem Wert suchen
    wert="$(printf '%s\n%s\n' "$KENNWORT" "$KENNWORT" | grub-mkpasswd-pbkdf2 -c "$ITERATIONEN" 2>/dev/null \
            | grep -oE 'grub\.pbkdf2\.[A-Za-z0-9.]+' | head -1)" || true
    unset KENNWORT
    [[ "$wert" == grub.pbkdf2.sha512."$ITERATIONEN".* ]] || fehler "der Kennwort-Wert liess sich nicht erzeugen. Nichts geaendert."
    if [[ -f "$DATEI" ]]; then alt="$(cat "$DATEI"; echo x)"; alt="${alt%x}"; fi
    _datei_schreiben "$(_datei_text "$wert"; echo x)"
    if ! grub-mkconfig -o "$neu" >/dev/null 2>&1; then grund="grub-mkconfig ist gescheitert"
    elif ! grund="$(cfg_pruefen "$neu")"; then :
    else
        chmod 0600 "$neu"
        mv -f "$neu" "$GRUB_CFG"
        echo "GRUB-Kennwort gesetzt (Benutzer $BENUTZER). Der normale Start bleibt ohne Abfrage."
        echo "Jetzt im Tresor ablegen – es laesst sich nicht auslesen, nur neu setzen."
        return 0
    fi
    # Nichts uebernommen: alten Zustand der Quelldatei wiederherstellen
    rm -f "$neu" "$neu.new"
    if [[ -n "$alt" ]]; then _datei_schreiben "${alt}x"; else rm -f "$DATEI"; fi
    fehler "$grund. $GRUB_CFG ist unveraendert."
}

# Inhalt mit angehaengtem "x" (sonst schneidet $(…) die letzte Leerzeile ab);
# 0700 VOR dem Umbenennen – kein Moment mit weiteren Rechten
_datei_schreiben() {
    local tmp
    tmp="$(mktemp "$(dirname "$GRUB_CFG")/.jarvis-kennwort.XXXXXX")"
    printf '%s' "${1%x}" > "$tmp"
    chmod 0700 "$tmp"
    mv -f "$tmp" "$DATEI"
}

entfernen() {
    _ist_root
    [[ -f "$DATEI" ]] || { echo "Es ist kein GRUB-Kennwort eingerichtet."; return 0; }
    local neu="$GRUB_CFG.jarvis" merk
    merk="$(cat "$DATEI"; echo x)"
    rm -f "$DATEI"
    if grub-mkconfig -o "$neu" >/dev/null 2>&1 && ! grep -q 'superusers' "$neu"; then
        chmod 0600 "$neu"
        mv -f "$neu" "$GRUB_CFG"
        echo "GRUB-Kennwort entfernt."
        return 0
    fi
    rm -f "$neu" "$neu.new"
    _datei_schreiben "$merk"
    fehler "die neue grub.cfg liess sich nicht erzeugen. Der Schutz besteht unveraendert weiter."
}

case "${1:-}" in
    --pruefen)   pruefen ;;
    --setzen)    setzen ;;
    --entfernen) entfernen ;;
    *) echo "Aufruf: $0 --pruefen | --setzen | --entfernen" >&2; exit 2 ;;
esac
