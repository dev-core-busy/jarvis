#!/usr/bin/env bash
# Ausgangsfilter fuer den ganzen Host (Haertung D1).
#
# Heute filtert nur `inet jarvis_egress` (backend/egress_guard.py) – und zwar
# allein den Sandbox-Benutzer. Dieses Skript legt eine EIGENE Tabelle
# `inet jarvis_ausgang` an, die jeden neuen ausgehenden Verkehr gegen eine
# Freigabeliste je Benutzer, Protokoll, Port und Ziel prueft.
#
# ZWEI STUFEN (MODUS in der Konfiguration):
#   protokoll  policy accept – nichts wird verworfen, aber jede neue Verbindung,
#              die keine Freigabe trifft, landet gedrosselt im Kernel-Journal
#              (Praefix "nft-aus-frei: ", mit uid). Vorgabe, wenn MODUS fehlt.
#   sperre     policy drop – dieselbe Zeile mit "nft-aus-drop: ", das Paket
#              wird verworfen.
# Erst wenn der Protokollmodus ueber einen laengeren Zeitraum nichts mehr
# meldet, was gebraucht wird, darf die Sperre kommen.
#
# KONFIGURATION: /etc/jarvis/ausgang.conf (umlenkbar mit JARVIS_AUSGANG_CONF).
# Echte Adressen stehen NUR dort, nie im Repo – Vorlage mit Platzhaltern:
# deploy/security/ausgang.conf.beispiel. Format, eine Freigabe je Zeile:
#   MODUS=protokoll|sperre
#   erlaube <benutzer|alle> <tcp|udp|udp/tcp|icmp> <ports|-> <ziele|*>
#   blockiere <benutzer|alle> <tcp|udp|udp/tcp|icmp> <ports|-> <ziele|*>
#     blockiere (seit 2026-12-06): bewusst NICHT freigegeben. Das Paket wird in
#               BEIDEN Modi verworfen, gezaehlt und OHNE Protokollzeile – der
#               Eintrag taucht damit nicht immer wieder in der Liste "ohne
#               Freigabe" (und nicht in der Warnung am Zahnrad) auf. Die Regeln
#               stehen HINTER den Freigaben: eine Blockade nimmt nie etwas weg,
#               das eine Freigabe erlaubt. Felder wie bei erlaube.
#     proto     "udp/tcp" gibt beide Protokolle mit denselben Ports frei (z. B. DNS);
#               "tcp/udp" ist dasselbe.
#     benutzer  Name oder uid; wird beim Erzeugen in die uid aufgeloest
#               (unbekannt = Abbruch). Mit "*" jedes Konto, das passt
#               ("jarvis*") – Stand beim Anwenden, ein spaeter angelegtes Konto
#               braucht ein neues Anwenden. "alle" (oder nur "*") bindet an KEINEN
#               Benutzer – noetig fuer Kernel-Sockets (CIFS), die keinen
#               Eigentuemer haben.
#     ports     "443" oder "22,443" oder "8000-8100"; "-" = alle Ports
#               (bei icmp Pflicht).
#     ziele     IPv4-Adressen/Netze und DNS-Namen, kommagetrennt; "*" = jedes Ziel.
#               "alle ... *" wird abgewiesen: das waere kein Filter mehr – ebenso
#               "alle" mit einem Netz kuerzer als /8 (z. B. 0.0.0.0/0).
#               Namen duerfen "*" enthalten ("*.beispiel.de" = die Namen eine Ebene
#               darunter: a.beispiel.de, nicht a.b.beispiel.de und nicht beispiel.de
#               selbst; "*" laeuft nie ueber einen Punkt, Befund Q14 – passt() in
#               backend/ausgang_namen.py); die letzten beiden Teile muessen fest sein,
#               sonst gaebe ein Muster Namen frei, die jeder registrieren kann.
#
# NAMEN: nftables kennt nur Adressen. Je Name entsteht eine Menge (n_<kennung>), die
# ausgangsfilter.service (backend/ausgang_namen.py) aus den DNS-Antworten
# fuellt, bevor sie beim Programm ankommen. Dafuer gibt die Kette "dns" Antworten an
# die Warteschlange 4711 – mit "bypass": ohne den Dienst gehen sie ungelesen durch.
#
# Aufruf:
#   ausgang.sh --zeigen     Regelsatz ausgeben (kein root noetig, fuer Waechter)
#   ausgang.sh --pruefen    Zustand melden, nichts aendern
#   ausgang.sh --anwenden   pruefen (nft -c), laden, speichern, Boot-Unit an
#   ausgang.sh --entfernen  Tabelle, gespeicherten Satz und Unit entfernen
#   ausgang.sh --umbenennen Dienst fuer die Namen unter altem Namen abloesen (Broker-Start)
#
# Die Tabelle stoert die anderen nicht: bei nft hat jede Tabelle eigene Ketten,
# ein Paket muss alle Hooks passieren. `jarvis_egress` bleibt unberuehrt.
set -euo pipefail
# Feste Zeichenklassen: in de_DE gehoerten Umlaute zu [a-z]
export LC_ALL=C

KONF="${JARVIS_AUSGANG_CONF:-/etc/jarvis/ausgang.conf}"
ABLAGE="${JARVIS_AUSGANG_ABLAGE:-/etc/jarvis/ausgang.nft}"
UNIT_DIR="${JARVIS_UNIT_DIR:-/etc/systemd/system}"
UNIT="jarvis-ausgang.service"
NAMEN_UNIT="ausgangsfilter.service"
# Bis 2026-12-08 hiess der Dienst so. Beide duerfen nie zugleich laufen: nur einer
# bekommt die Warteschlange, der andere startet im Kreis neu.
NAMEN_UNIT_ALT="jarvis-ausgang-namen.service"
# Fest die root-eigene Kopie, auch beim Aufruf aus einem anderen Baum: was die Unit
# startet, darf der Dienstbenutzer nicht aendern koennen
NAMEN_PROG="/usr/local/lib/jarvis-broker/backend/ausgang_namen.py"
NAMEN_MODUL="${JARVIS_AUSGANG_NAMEN_MODUL:-$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../../backend/ausgang_namen.py}"
WARTESCHLANGE=4711
TABELLE="jarvis_ausgang"
LOG_RATE="30/minute"
PRAEFIX_FREI="nft-aus-frei: "
PRAEFIX_DROP="nft-aus-drop: "

fehler() { echo "FEHLER: $*" >&2; exit 1; }

MODUS="protokoll"
REGELN=()
BLOCKADEN=()        # hinter den Freigaben, vor der Log-Regel
MENGEN=()           # Namen und Muster in der Reihenfolge ihres ersten Auftretens
ZIEL_IP=""
ZIEL_NAMEN=()

# _uid <name|zahl> – gibt die uid aus oder bricht ab. Zahlen werden nicht
# nachgeschlagen: eine uid ohne Namen (Kernel-Thread, geloeschter Benutzer) ist
# zulaessig, ein Tippfehler im Namen nicht.
_uid() {
    if [[ "$1" =~ ^[0-9]+$ ]]; then echo "$1"; return; fi
    id -u -- "$1" 2>/dev/null || fehler "Benutzer unbekannt: $1"
}

# _uid_bedingung <benutzer> – "meta skuid ..."; mit "*" jedes passende Konto.
# Das Muster ist vorher auf Buchstaben, Ziffern und "._-*" beschraenkt: in [[ == ]]
# waeren auch ? und [ Platzhalter.
_uid_bedingung() {
    local muster="$1" name uid uids
    if [[ "$muster" != *"*"* ]]; then
        uid="$(_uid "$muster")" || exit 1      # set -e gilt in $(...) nicht
        echo "meta skuid $uid "
        return
    fi
    [[ "$muster" =~ ^[A-Za-z0-9._*-]+$ ]] || fehler "Benutzer ungueltig: $muster"
    uids="$(getent passwd | while IFS=: read -r name _ uid _; do
        # shellcheck disable=SC2053
        if [[ "$name" == $muster ]]; then echo "$uid"; fi
    done | sort -nu | paste -sd, -)"
    [[ -n "$uids" ]] || fehler "Kein Benutzer passt auf: $muster"
    echo "meta skuid { ${uids//,/, } } "
}

_ports_pruefen() {
    local p="$1" teil
    [[ "$p" == "-" ]] && return 0
    IFS=, read -ra teile <<<"$p"
    for teil in "${teile[@]}"; do
        if [[ "$teil" =~ ^([0-9]{1,5})(-([0-9]{1,5}))?$ ]]; then
            (( BASH_REMATCH[1] >= 1 && BASH_REMATCH[1] <= 65535 )) || fehler "Port ausserhalb 1-65535: $teil"
            if [[ -n "${BASH_REMATCH[3]}" ]]; then
                (( BASH_REMATCH[3] <= 65535 && BASH_REMATCH[3] > BASH_REMATCH[1] )) || fehler "Portbereich ungueltig: $teil"
            fi
        else
            fehler "Port ungueltig: $teil"
        fi
    done
}

# _name_pruefen <name> – klein geschrieben, ohne Punkt am Ende
_name_pruefen() {
    local n="$1" teil
    [[ "$n" =~ ^[a-z0-9_.*-]+$ ]] || fehler "Ziel ungueltig (Adresse, Netz oder Name): $n"
    # Mehr fasst der Vermerk an der Menge nicht (128 Byte), ein Namensteil hoechstens 63
    (( ${#n} <= 120 )) || fehler "Name zu lang: $n"
    [[ "$n" == *.* && "$n" != .* && "$n" != *..* ]] || fehler "Name unvollstaendig (gebraucht wird z. B. server.beispiel.de): $n"
    IFS=. read -ra teile <<<"$n"
    for teil in "${teile[@]}"; do (( ${#teil} <= 63 )) || fehler "Name ungueltig: $n"; done
    [[ "$n" =~ (^|\.)[^.*]+\.[^.*]*[a-z][^.*]*$ ]] \
        || fehler "Bei * muessen die letzten beiden Namensteile fest sein (z. B. *.beispiel.de): $n"
    # Mythos P20: der feste Teil hinter dem letzten "*" darf keine oeffentliche Endung
    # sein (co.uk, github.io, s3.amazonaws.com) – darunter legt JEDER Namen an
    [[ "$n" == *"*"* ]] || return 0
    local fest="${n##*\*}"; fest="${fest#*.}"
    ! _oeffentliche_endung "$fest" \
        || fehler "Bei * muss davor ein eigener Name stehen – unter $fest kann jeder Namen anlegen (z. B. *.beispiel.github.io statt *.github.io): $n"
}

# _oeffentliche_endung <name> – steht er in der Public-Suffix-Liste (Regel, Platzhalter-
# regel "*.<rest>" ohne Ausnahme "!<name>")? Fehlt die Liste: Abbruch (fail-closed)
PSL="${JARVIS_AUSGANG_PSL:-/usr/share/publicsuffix/public_suffix_list.dat}"
_oeffentliche_endung() {
    local f="$1"
    [[ -r "$PSL" ]] || fehler "Liste oeffentlicher Namensendungen fehlt ($PSL, Paket publicsuffix) – Muster mit * nicht pruefbar"
    grep -Fxq -- "$f" "$PSL" && return 0
    [[ "$f" == *.* ]] && grep -Fxq -- "*.${f#*.}" "$PSL" && ! grep -Fxq -- "!$f" "$PSL" && return 0
    return 1
}

# Menge zu einem Namen – dieselbe Rechnung wie menge_zu() in ausgang_namen.py
_menge() { echo "n_$(printf '%s' "$1" | sha256sum | cut -c1-12)"; }

# Adresse/Netz nur in EINER Schreibweise: Dezimalzahlen ohne fuehrende Null (die 0
# allein ist erlaubt), Netzpraefix 0-32. Befund Review N2 (2026-12-20): "/00" und "/07"
# liefen an der Grenze /8 vorbei (Textvergleich), nft las sie als /0 bzw. /7; eine
# Oktettzahl mit fuehrender Null liest nft OKTAL (010.0.0.1 = 8.0.0.1), bash rechnete
# "08" gar nicht. Dieselbe Grammatik steht in _ADRESSE in backend/ausgang_ki.py.
OKTETT='(0|[1-9][0-9]{0,2})'
ADRESSE="^$OKTETT\.$OKTETT\.$OKTETT\.$OKTETT(/(0|[1-9][0-9]?))?\$"

# Zerlegt die Ziele in ZIEL_IP (fertig fuer nft) und ZIEL_NAMEN; ZIEL_KUERZESTES =
# kuerzester Netzpraefix der Zeile als Zahl (33 = keine Adresse/kein Netz)
_ziele_lesen() {
    local z="$1" teil o ziele praefix
    ZIEL_IP=""; ZIEL_NAMEN=(); ZIEL_KUERZESTES=33
    [[ "$z" == "*" ]] && return 0
    [[ "$z" != *, ]] || fehler "Ziel fehlt nach dem Komma: $z"       # read liesse es still weg
    IFS=, read -ra ziele <<<"$z"
    for teil in "${ziele[@]}"; do
        if [[ "$teil" == *[!0-9./]* ]]; then
            teil="${teil,,}"; teil="${teil%.}"
            _name_pruefen "$teil"
            [[ " ${ZIEL_NAMEN[*]-} " == *" $teil "* ]] || ZIEL_NAMEN+=("$teil")
            continue
        fi
        [[ "$teil" =~ $ADRESSE ]] || fehler "Ziel ungueltig (Adresse, Netz oder Name): $teil"
        # 10#: nie oktal rechnen, auch wenn die Grammatik oben fuehrende Nullen schon abweist
        for o in 1 2 3 4; do (( 10#${BASH_REMATCH[o]} <= 255 )) || fehler "Ziel ungueltig: $teil"; done
        praefix=32
        [[ -z "${BASH_REMATCH[6]}" ]] || praefix=$(( 10#${BASH_REMATCH[6]} ))
        (( praefix <= 32 )) || fehler "Netzmaske ungueltig: $teil"
        (( praefix >= ZIEL_KUERZESTES )) || ZIEL_KUERZESTES=$praefix
        ZIEL_IP+="${ZIEL_IP:+, }$teil"
    done
}

# _regel <erlaube|blockiere> <nft-Zeile> – in die Liste des Schluesselworts
_regel() {
    if [[ "$1" == "erlaube" ]]; then REGELN+=("$2"); else BLOCKADEN+=("$2"); fi
}

# Liest die Konfiguration und baut je Freigabe/Blockade eine nft-Zeile. Jeder Fehler
# bricht ab, BEVOR etwas ausgegeben wird – ein halber Satz waere schlimmer als
# keiner.
_laden() {
    [[ -f "$KONF" ]] || fehler "Konfiguration fehlt: $KONF (Vorlage: deploy/security/ausgang.conf.beispiel)"
    local zeile nr=0 wort benutzer proto ports ziele rest wer was name urteil notiz
    while IFS= read -r zeile || [[ -n "$zeile" ]]; do
        nr=$((nr + 1))
        zeile="${zeile%%#*}"
        zeile="$(echo "$zeile" | tr -s '[:space:]' ' ' | sed 's/^ //; s/ $//')"
        [[ -z "$zeile" ]] && continue
        if [[ "$zeile" =~ ^MODUS=(.*)$ ]]; then
            case "${BASH_REMATCH[1]}" in
                protokoll|sperre) MODUS="${BASH_REMATCH[1]}" ;;
                *) fehler "Zeile $nr: MODUS muss protokoll oder sperre sein" ;;
            esac
            continue
        fi
        read -r wort benutzer proto ports ziele rest <<<"$zeile"
        [[ ( "$wort" == "erlaube" || "$wort" == "blockiere" ) && -n "${ziele:-}" && -z "${rest:-}" ]] \
            || fehler "Zeile $nr: erwartet 'erlaube|blockiere <benutzer|alle> <proto> <ports|-> <ziele|*>'"
        case "$proto" in
            tcp|udp|icmp|udp/tcp) ;;
            tcp/udp) proto="udp/tcp" ;;
            *) fehler "Zeile $nr: Protokoll muss tcp, udp, udp/tcp oder icmp sein" ;;
        esac
        [[ "$proto" != "icmp" || "$ports" == "-" ]] || fehler "Zeile $nr: icmp hat keine Ports (\"-\")"
        [[ "$benutzer" =~ ^\*+$ ]] && benutzer="alle"
        # Auch bei blockiere: alles eines Protokolls still zu verwerfen waere der
        # Sperrmodus ohne Protokoll – dafuer gibt es MODUS=sperre
        [[ "$benutzer" != "alle" || "$ziele" != "*" ]] || fehler "Zeile $nr: 'alle' mit Ziel '*' waere kein Filter"
        _ports_pruefen "$ports"
        _ziele_lesen "$ziele"
        # Ein Netz kuerzer als /8 wirkt wie "*" (Befund Q14: 0.0.0.0/0 ging durch) –
        # dieselbe Grenze wie ALLES_UNTER in backend/ausgang_ki.py. Verglichen wird die
        # ZAHL aus _ziele_lesen, nicht der Text (Befund Review N2: "/00", "/07").
        if [[ "$benutzer" == "alle" ]] && (( ZIEL_KUERZESTES < 8 )); then
            fehler "Zeile $nr: 'alle' mit einem Netz kuerzer als /8 waere kein Filter"
        fi
        wer=""
        [[ "$benutzer" == "alle" ]] || wer="$(_uid_bedingung "$benutzer")" || exit 1
        # udp/tcp: beide Protokolle in EINER Regel, die Ports ueber den gemeinsamen
        # Transportkopf (th dport) – tcp/udp dport gaebe es nur je Protokoll
        if [[ "$proto" == "icmp" ]]; then was="ip protocol icmp"
        elif [[ "$proto" == "udp/tcp" && "$ports" == "-" ]]; then was="meta l4proto { tcp, udp }"
        elif [[ "$proto" == "udp/tcp" ]]; then was="meta l4proto { tcp, udp } th dport { ${ports//,/, } }"
        elif [[ "$ports" == "-" ]]; then was="meta l4proto $proto"
        else was="$proto dport { ${ports//,/, } }"; fi
        # Eine Freigabe laesst durch; eine Blockade verwirft gezaehlt (der Zaehler
        # zeigt in `nft list`, dass sie greift – eine Protokollzeile gibt es nicht).
        # Seit 2026-12-09 zaehlt auch jede Freigabe: sie steht HINTER "established",
        # zaehlt also neue Verbindungen. Ohne Zaehler liess sich nicht sagen, ob eine
        # Freigabe noch gebraucht wird (ECHT 09.12.: zwei ungenutzte nur aus der
        # Konfiguration erschlossen). Der Kommentar traegt die Zeile der Datei
        # ("<benutzer> z<nr>"), damit backend/broker/ausgang.py die Zaehler der
        # Freigabe zuordnet – eine Zeile kann mehrere Regeln ergeben (Namen).
        if [[ "$wort" == "erlaube" ]]; then urteil="counter accept"; else urteil="counter drop"; fi
        notiz="$benutzer z$nr"
        if [[ "$ziele" == "*" ]]; then
            _regel "$wort" "$wer$was $urteil comment \"$notiz\""
        elif [[ -n "$ZIEL_IP" ]]; then
            _regel "$wort" "${wer}ip daddr { $ZIEL_IP } $was $urteil comment \"$notiz\""
        fi
        for name in ${ZIEL_NAMEN[@]+"${ZIEL_NAMEN[@]}"}; do
            [[ " ${MENGEN[*]-} " == *" $name "* ]] || MENGEN+=("$name")
            _regel "$wort" "${wer}ip daddr @$(_menge "$name") $was $urteil comment \"$notiz\""
        done
    done < "$KONF"
}

# Der Regelsatz als Text – eine Quelle fuer --zeigen und --anwenden.
# `table` + `delete` am Anfang ersetzt eine vorhandene Tabelle in DERSELBEN
# Transaktion (nft -f haengt sonst an und verdoppelt jede Regel, siehe
# firewall.sh) und ist auch beim ersten Lauf fehlerfrei.
# Reihenfolge: loopback und bestehende Verbindungen zuerst, dann die
# Freigaben, dann die Blockaden (verworfen, ohne Protokoll), die Log-Zeile
# ZULETZT – davor protokollierte sie Erlaubtes bzw. Blockiertes.
# `ct state invalid` (FIN/RST einer Verbindung, die conntrack nicht mehr kennt)
# kann nie eine Verbindung aufbauen und bekommt deshalb eine eigene, gezaehlte
# Regel OHNE Protokollzeile. Auf DEV waren das 110 von 127 Zeilen in fuenf Tagen:
# der Kernel schliesst eine verwaiste Verbindung (ohne Benutzer) und wiederholt
# das FIN – im Sperrmodus haette die Ueberwachung dafuer taeglich gewarnt.
# Nachzuegler (seit 2026-12-11): ein TCP-Paket OHNE SYN, das conntrack fuer NEU
# haelt. Mit nf_conntrack_tcp_loose=1 (Vorgabe) ist das nicht `invalid`, sondern
# eine aufgegriffene Verbindung – der Kernel wiederholt die letzten Daten einer
# Verbindung, deren Gegenstelle laengst weg und deren conntrack-Eintrag abgelaufen
# ist (ECHT 11.12.: viermal ACK+PSH von Port 443 an den Client-Port, ohne Benutzer).
# Aus so einem Paket entsteht nie eine neue Verbindung des Servers. Die Regel steht
# HINTER Freigaben und Blockaden: eine freigegebene Verbindung, deren Eintrag
# verloren ging, darf weiter aufgegriffen werden; nur die Protokollzeile entfaellt,
# das Urteil (policy) bleibt dasselbe wie ohne die Regel. Bewusst OHNE Kommentar:
# backend/broker/ausgang.py zaehlt Freigaben/Blockaden an " accept|drop comment ".
# IGMP (seit 2026-12-13): Mitgliedsmeldungen des Kernels an Multicast-Adressen
# (IGMPv3 an 224.0.0.22, IGMPv2 an die Gruppe selbst bzw. 224.0.0.2). Der Kernel
# schickt sie beim Hochkommen der Netzkarte und bei jedem Gruppenwechsel, je
# zweimal. Sie haben keinen Socket und damit keine UID, conntrack haelt sie fuer
# NEU – sie liefen in die Log-Regel (ECHT 12.12.2026 13:44:44/45 nach dem
# Neustart als nft-aus-drop, Warnung "Verbindungen ohne Freigabe verworfen";
# DEV sechsmal nft-aus-frei). IGMP traegt immer TTL 1 und verlaesst das
# Netzsegment nie; keine Freigabe kann es treffen (Protokolle tcp/udp/icmp).
# Gezaehlt, ohne Protokollzeile, Urteil = policy wie beim Nachzuegler, ohne
# Kommentar aus demselben Grund. 224.0.0.0/4 statt /24: IGMPv2-Meldungen gehen
# an die Gruppenadresse. IPv6 (MLD) kam auf DEV und ECHT nicht vor.
_regeln_text() {
    local policy praefix r n
    # policy und das Urteil ueber `ct state invalid` sind je Modus dasselbe Wort
    if [[ "$MODUS" == "sperre" ]]; then policy="drop"; praefix="$PRAEFIX_DROP"
    else policy="accept"; praefix="$PRAEFIX_FREI"; fi
    echo "table inet $TABELLE {}"
    echo "delete table inet $TABELLE"
    echo "table inet $TABELLE {"
    for n in ${MENGEN[@]+"${MENGEN[@]}"}; do
        echo "    set $(_menge "$n") { type ipv4_addr; flags timeout; size 16384; comment \"$n\"; }"
    done
    echo "    chain out {"
    echo "        type filter hook output priority filter; policy $policy;"
    echo "        oifname \"lo\" accept"
    echo "        ct state established,related accept"
    echo "        ct state invalid counter $policy"
    for r in ${REGELN[@]+"${REGELN[@]}"}; do echo "        $r"; done
    for r in ${BLOCKADEN[@]+"${BLOCKADEN[@]}"}; do echo "        $r"; done
    echo "        ct state new tcp flags & syn == 0 counter $policy"
    echo "        ip daddr 224.0.0.0/4 meta l4proto igmp counter $policy"
    echo "        limit rate $LOG_RATE log prefix \"$praefix\" flags skuid"
    echo "    }"
    # Nur Antworten auf eigene Anfragen. Auch ohne Namensfreigabe: die Oberflaeche
    # zeigt zu jeder Verbindung den Namen, den das Programm gefragt hat.
    # Nach der Firewall (filter): was sie verwirft, wird nicht ausgewertet.
    echo "    chain dns {"
    echo "        type filter hook input priority filter + 10; policy accept;"
    echo "        meta l4proto { tcp, udp } th sport 53 ct direction reply queue flags bypass to $WARTESCHLANGE"
    echo "    }"
    # Eigene Anfragen ebenfalls lesen (Mythos P8, 2026-12-07): der Dienst nimmt nur
    # Antworten an, deren Kennung, Frage und Port er zuvor ausgehend gesehen hat.
    # Dieselbe Zeile steht in ausgang_namen.FRAGE_REGEL (Waechter vergleicht).
    echo "    chain dnsfrage {"
    echo "        type filter hook output priority filter + 10; policy accept;"
    echo "        meta l4proto { tcp, udp } th dport 53 ct direction original queue flags bypass to $WARTESCHLANGE"
    echo "    }"
    echo "}"
}

_ist_root() { [[ "$(id -u)" == "0" ]] || fehler "nur als root"; }

zeigen() {
    _laden
    _regeln_text
}

pruefen() {
    echo "── Konfiguration: $KONF"
    if [[ -f "$KONF" ]]; then
        ( _laden; echo "   MODUS=$MODUS, ${#REGELN[@]} Freigaben, ${#BLOCKADEN[@]} Blockaden" ) || echo "   ungueltig (siehe FEHLER)"
    else
        echo "   fehlt"
    fi
    echo "── Tabelle inet $TABELLE:"
    if nft list table inet "$TABELLE" >/dev/null 2>&1; then
        nft list chain inet "$TABELLE" out | grep -E 'policy' | sed 's/^ */   /'
    else
        echo "   nicht geladen"
    fi
    echo "── Boot-Unit $UNIT: $(systemctl is-enabled "$UNIT" 2>/dev/null || echo fehlt), $(systemctl is-active "$UNIT" 2>/dev/null || true)"
    echo "── Namen: $NAMEN_UNIT $(systemctl is-active "$NAMEN_UNIT" 2>/dev/null || true)"
    echo "── Gespeicherter Satz: $([[ -f "$ABLAGE" ]] && echo "$ABLAGE" || echo fehlt)"
}

# Einheit schreiben; Exit 0, wenn sich ihr Text geaendert hat
_einheit() {
    local ziel="$UNIT_DIR/$1" neu
    neu="$(cat)"
    [[ -f "$ziel" && "$(cat "$ziel")" == "$neu" ]] && return 1
    printf '%s\n' "$neu" > "$ziel"
}

# Den Dienst unter dem alten Namen anhalten und entfernen. Exit 0, wenn es ihn gab.
# Er muss VOR dem Start des neuen weg sein: die Warteschlange bindet nur einer.
_alten_namen_abloesen() {
    [[ -e "$UNIT_DIR/$NAMEN_UNIT_ALT" ]] || return 1
    systemctl disable --now "$NAMEN_UNIT_ALT" >/dev/null 2>&1 || true
    rm -f "$UNIT_DIR/$NAMEN_UNIT_ALT"
    systemctl daemon-reload
    systemctl reset-failed "$NAMEN_UNIT_ALT" >/dev/null 2>&1 || true
}

# Umstellung beim Broker-Start (start_jarvis_root.sh 6k): ein Update bringt den neuen
# Namen, eingerichtet war der alte. Laeuft der Filter (Satz gespeichert), uebernimmt
# der neue Dienst sofort – sonst gingen Freigaben mit Namen bis zum naechsten
# "Speichern und anwenden" verloren. Ohne alte Einheit: nichts zu tun.
umbenennen() {
    _ist_root
    _alten_namen_abloesen || { echo "nichts umzustellen"; return 0; }
    if [[ -f "$ABLAGE" ]]; then
        _namen_dienst >/dev/null 2>&1 \
            || fehler "$NAMEN_UNIT liess sich nicht starten (systemctl status $NAMEN_UNIT)"
        echo "$NAMEN_UNIT_ALT abgeloest, $NAMEN_UNIT laeuft."
    else
        echo "$NAMEN_UNIT_ALT entfernt (Ausgangsfilter nicht eingerichtet)."
    fi
}

# Der Dienst fuer die Namen. Nur was er braucht: das Recht auf den Paketfilter,
# die root-eigenen Dateien lesen, sein Verzeichnis unter /run.
# RuntimeDirectoryPreserve: ein Neustart vergisst keine bekannten Adressen.
_namen_dienst() {
    local geaendert=0
    _alten_namen_abloesen
    # "<<NAMENTEXT" muss am Zeilenende stehen: so findet der AIDE-Abgleich die Vorlage
    if _einheit "$NAMEN_UNIT" <<NAMENTEXT
[Unit]
Description=Jarvis Ausgangsfilter: Freigaben nach DNS-Namen (Haertung D1)
After=$UNIT
Before=network.target

[Service]
Type=notify
ExecStart=/usr/bin/python3 -I $NAMEN_PROG --dienst
Restart=always
RestartSec=2
WatchdogSec=20
RuntimeDirectory=jarvis-ausgang
RuntimeDirectoryMode=0700
RuntimeDirectoryPreserve=yes
UMask=0077
CapabilityBoundingSet=CAP_NET_ADMIN
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelLogs=yes
ProtectControlGroups=yes
ProtectClock=yes
RestrictNamespaces=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
LockPersonality=yes
MemoryDenyWriteExecute=yes
RestrictAddressFamilies=AF_NETLINK AF_UNIX AF_INET
SystemCallArchitectures=native
SystemCallFilter=@system-service
MemoryMax=256M

[Install]
WantedBy=multi-user.target
NAMENTEXT
    then geaendert=1; fi
    systemctl daemon-reload
    systemctl enable "$NAMEN_UNIT" >/dev/null 2>&1
    if (( geaendert == 0 )) && systemctl is-active --quiet "$NAMEN_UNIT" 2>/dev/null; then
        # Laeuft: nur den neuen Satz lesen. Ein Neustart liesse Antworten in der
        # Zwischenzeit ungelesen durch.
        systemctl kill --kill-whom=main --signal=HUP "$NAMEN_UNIT"
    else
        systemctl reset-failed "$NAMEN_UNIT" >/dev/null 2>&1 || true
        systemctl restart "$NAMEN_UNIT"
    fi
}

anwenden() {
    _ist_root
    _laden
    local neu="$ABLAGE.neu" voll="$ABLAGE.voll"
    mkdir -p "$(dirname "$ABLAGE")"
    _regeln_text > "$neu"
    # Erst pruefen, dann laden, dann ersetzen: eine kaputte Datei darf weder
    # den laufenden Satz noch den des naechsten Starts verdraengen.
    if ! nft -c -f "$neu"; then
        echo "FEHLER: Regelsatz ungueltig – nichts geaendert ($neu zur Ansicht)." >&2
        exit 1
    fi
    # Die Tabelle entsteht neu, ihre Mengen waeren leer: bekannte Adressen kommen in
    # DERSELBEN Transaktion mit, sonst wiese der Filter freigegebene Namen ab, bis das
    # Programm sie erneut nachschlaegt. Gespeichert wird der Satz ohne sie. Fehlt
    # diese Zugabe oder passt sie nicht, gilt der Satz allein.
    cp "$neu" "$voll"
    if (( ${#MENGEN[@]} > 0 )); then
        timeout 20 /usr/bin/python3 -I "$NAMEN_MODUL" --elemente "$neu" >> "$voll" \
            && nft -c -f "$voll" \
            || { echo "WARNUNG: bekannte Adressen nicht uebernommen – Namen gelten ab der naechsten Abfrage." >&2; cp "$neu" "$voll"; }
    fi
    if ! nft -f "$voll"; then rm -f "$voll"; fehler "Regelsatz liess sich nicht laden"; fi
    mv -f "$neu" "$ABLAGE"
    chmod 0600 "$ABLAGE"
    # Unit wie jarvis-firewall.service: frueh im Start, ohne `|| true` – ein
    # Fehlschlag haelt den Start nicht an, wird aber sichtbar (systemctl --failed).
    cat > "$UNIT_DIR/$UNIT" <<UNITTEXT
[Unit]
Description=Jarvis Ausgangsfilter (nftables, Haertung D1)
DefaultDependencies=no
Before=network-pre.target
Wants=network-pre.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/nft -f $ABLAGE

[Install]
WantedBy=sysinit.target
UNITTEXT
    systemctl daemon-reload
    systemctl enable "$UNIT" >/dev/null 2>&1
    # Auch STARTEN: "aktiviert, aber nicht gelaufen" meldet die Ueberwachung als
    # Alarm "Dienst laeuft nicht" – bis zum naechsten Systemstart, obwohl der Satz
    # geladen ist (Produktivserver 2026-12-03, 20:18). Der Start laedt denselben
    # Satz noch einmal in einer Transaktion; laeuft die Unit schon, tut er nichts.
    # Scheitert nur das, ist der Filter trotzdem wirksam: Warnung statt Fehler,
    # sonst schriebe der Broker die alte Konfiguration zum neuen Satz zurueck.
    systemctl start "$UNIT" >/dev/null 2>&1 \
        || echo "WARNUNG: $UNIT liess sich nicht starten – der Satz ist geladen, die Ueberwachung meldet die Unit (systemctl status $UNIT)." >&2
    # Der Start hat den gespeicherten Satz geladen, also mit leeren Mengen
    (( ${#MENGEN[@]} == 0 )) || nft -f "$voll" || true
    rm -f "$voll"
    _namen_dienst >/dev/null 2>&1 \
        || echo "WARNUNG: $NAMEN_UNIT liess sich nicht starten – Freigaben mit Namen greifen nicht (systemctl status $NAMEN_UNIT)." >&2
    echo "Ausgangsfilter geladen (MODUS=$MODUS, ${#REGELN[@]} Freigaben, ${#BLOCKADEN[@]} Blockaden), gespeichert in $ABLAGE, $UNIT aktiv."
}

entfernen() {
    _ist_root
    nft delete table inet "$TABELLE" 2>/dev/null || true
    systemctl disable "$UNIT" >/dev/null 2>&1 || true
    # Einzeln: fehlt eine der Einheiten, bricht ein gemeinsamer Aufruf fuer beide ab
    systemctl disable --now "$NAMEN_UNIT" >/dev/null 2>&1 || true
    systemctl disable --now "$NAMEN_UNIT_ALT" >/dev/null 2>&1 || true
    rm -f "$UNIT_DIR/$UNIT" "$UNIT_DIR/$NAMEN_UNIT" "$UNIT_DIR/$NAMEN_UNIT_ALT" "$ABLAGE"
    systemctl daemon-reload
    if nft list table inet "$TABELLE" >/dev/null 2>&1; then
        fehler "Tabelle inet $TABELLE ist noch da"
    fi
    echo "Ausgangsfilter entfernt."
}

case "${1:-}" in
    --zeigen)    zeigen ;;
    --pruefen)   pruefen ;;
    --anwenden)  anwenden ;;
    --entfernen) entfernen ;;
    --umbenennen) umbenennen ;;
    *) echo "Aufruf: $0 --zeigen | --pruefen | --anwenden | --entfernen | --umbenennen" >&2; exit 2 ;;
esac
