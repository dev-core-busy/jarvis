#!/bin/bash
# ─────────────────────────────────────────────────────────────────────────────
# Paketfilter: DROP als Vorgabe, nur die gebrauchten Ports offen
#
# DER BEFUND (gemessen 2026-08-11): Die INPUT-Chain hatte `policy ACCEPT` und
# darunter drei ACCEPT-Regeln fuer 80, 443 und 6080 – aber KEINE abschliessende
# DROP-Regel. Die drei Regeln erlaubten also nur, was ohnehin erlaubt war: offen
# war alles, was lauscht. Auf DEV waren das zusaetzlich 22 (SSH) und 3389 (xrdp),
# auf ECHT 5900 (x11vnc, ohne Passwort), 111 (rpcbind) und 3128 (squid).
#
# WARUM DIE REIHENFOLGE HIER LEBENSWICHTIG IST: wer `policy DROP` setzt, bevor
# SSH und ESTABLISHED erlaubt sind, sperrt sich selbst aus – ueber genau die
# Verbindung, mit der er arbeitet. Deshalb wird die Policy ZULETZT gesetzt, und
# `--test` legt vorher einen Rueckfall-Timer, der die Regeln nach n Sekunden
# wiederherstellt, falls die Sitzung abbricht.
#
# TAILSCALE bleibt unangetastet: die `ts-input`/`ts-forward`-Chains gehoeren dem
# Dienst, werden von ihm verwaltet und laufen VOR den eigenen Regeln (INPUT
# springt als erstes dorthin). Sie werden nicht geleert.
#
#   bash deploy/security/firewall.sh --test [sekunden]   # mit Rueckfall-Timer
#   bash deploy/security/firewall.sh --anwenden          # dauerhaft
#   bash deploy/security/firewall.sh --status
#   bash deploy/security/firewall.sh --zeigen            # Regelsatz, ohne anzuwenden
#
# SSH_NETZE MIT BESTAETIGUNGSFRIST (Oberflaeche, backend/broker/fernzugang.py):
#   --ssh-netze-test "<netze>" [sek]  neue Netze setzen + Rueckfall-Timer; der alte
#                                     Wert wartet in $RUECKFALL_DATEI
#   --ssh-netze-bestaetigen           Timer weg, Regeln dauerhaft (wie --anwenden)
#   --rueckfall                       alter Wert zurueck, Regeln neu (macht der Timer)
#   --eingerichtet                    Exit 0, wenn der Filter dieses Skripts steht
#   --rdp an|aus                      RDP_ERLAUBT setzen, xrdp starten/anhalten,
#                                     Filter neu setzen (nur wenn eingerichtet)
# Voraussetzung ist ein schon EINGERICHTETER Filter: der Rueckfall stellt nur
# SSH_NETZE zurueck, nicht "kein Filter" – eine Erst-Einrichtung bleibt Konsole.
#
# PORT 22 NUR AUS ADMIN-NETZEN (BSI M7): steht in /etc/jarvis/broker.conf
#   SSH_NETZE="192.0.2.0/24 2001:db8::/48"
# (Leerzeichen-getrennt, IPv4 und IPv6), nimmt der Filter SSH nur noch von dort
# an. Leer/fehlend = wie bisher aus allen Netzen. Tailscale ist ein eigenes Netz:
# wer per Tailnet administriert, nimmt 100.64.0.0/10 mit auf. Bevor ein Filter
# mit SSH_NETZE gesetzt wird, prueft das Skript, ob die EIGENE Sitzung
# ($SSH_CONNECTION) darin liegt – sonst Abbruch (ERZWINGEN=1 uebergeht das).
#
# DIENSTPORTS 80/443 NUR AUS BENANNTEN NETZEN (Haertungsliste Punkte 47, 59, 120,
# seit 2026-12-10): in /etc/jarvis/broker.conf
#   DIENST_NETZE="192.0.2.0/24 198.51.100.0/24"
#   DIENST_NETZE_MODUS=mitschreiben|sperren
# Leer/fehlend = 80 und 443 aus allen Netzen (wie bisher). Die Netze aus SSH_NETZE
# gehoeren immer dazu – wer per SSH administriert, erreicht auch die Oberflaeche.
# "mitschreiben" (Vorgabe) laesst jede Quelle weiter herein und protokolliert die
# NICHT genannten mit "nft-dienst-fremd: " (gedrosselt) – so zeigt sich vor dem
# Sperren, wer sonst noch kommt (VPN, Standorte, Webhooks). Erst "sperren" verwirft.
#   --dienst-netze-test "<netze>" <modus> [sek] ["<gesperrte netze>"]
#                                                  wie --ssh-netze-test, eigener Timer
#   --dienst-netze-bestaetigen / --dienst-rueckfall
# Vor "sperren" prueft das Skript die Adresse der Web-Sitzung, die den Test
# ausloest ($JARVIS_EIGENE_ADRESSE, vom Broker gesetzt) – liegt sie nicht in der
# Freigabe, Abbruch: die Oberflaeche ist der Weg, die Sperre zurueckzunehmen.
#
# GESPERRTE NETZE FUER 80/443 (seit 2026-12-17, Betreiber: "Bereiche sperren
# wuerde Sinn machen"): DIENST_SPERREN="203.0.113.0/24 …" in broker.conf. Gilt in
# JEDER Wirkung und auch ohne DIENST_NETZE – die Regel steht VOR allen Freigaben
# fuer 80/443 (auch vor den SSH-Netzen) und verwirft ohne Protokollzeile: ein
# bewusst gesperrtes Netz ist kein Befund, sonst hielte es das Zahnrad gelb.
# Laufende Verbindungen (established) bleiben bis zu ihrem Ende. Liegt die
# eigene Web-Sitzung in einem gesperrten Netz, Abbruch (rc 3) wie oben.
# ─────────────────────────────────────────────────────────────────────────────
set -uo pipefail

# Offen nach aussen. Wer hier etwas ergaenzt, sollte dazu sagen, WARUM – ein
# Port ohne Begruendung ist der Anfang des Zustands, den dieses Skript behebt.
TCP_OFFEN=(
    22      # SSH – Administration. OHNE DIESE ZEILE SPERRT SICH DAS SKRIPT AUS.
    80      # HTTP, leitet auf HTTPS um
    443     # Jarvis (FastAPI) – hierueber laeuft auch der Desktop:
            #   /novnc (Oberflaeche) + /ws/vnc (Datenstrom), beides mit Token
            #   und seit 2026-08-18 nur fuer Administratoren.
)
# 6080 IST HIER BEWUSST NICHT MEHR DRIN (gemessen und entfernt 2026-08-18).
# Der Kommentar an dieser Stelle lautete "der EINZIGE vorgesehene Weg zum
# Desktop" – das war falsch und teuer: websockify lauschte auf 0.0.0.0:6080,
# lieferte noVNC OHNE JEDE ANMELDUNG aus (HTTP 200 samt Directory-Listing) und
# proxyte auf x11vnc, das mit `-nopw` laeuft. Wer den Host im Netz erreichte,
# hatte Maus und Tastatur auf dem Desktop – die x11vnc-Haertung vom 2026-08-11
# (`-localhost` auf 5900) war damit umgangen. websockify bindet jetzt nur noch
# 127.0.0.1 (start_jarvis*.sh), der Port braucht also gar keine Freigabe mehr.
# xrdp (3389): Freigabe nur, wenn der Betreiber RDP ERLAUBT hat (Schalter
# "RDP erlauben" unter KI & System -> System-Einstellungen, schreibt
# RDP_ERLAUBT=ja in broker.conf) UND der Dienst auf diesem Host laeuft – siehe
# unten nach BROKER_CONF. Vorgabe ist AUS (2026-11-17): bis dahin genuegte ein
# laufendes xrdp, und ein einmal installierter Dienst war damit still von aussen
# erreichbar.
# Ausdruecklich NICHT freigegeben, obwohl es lauscht (Befunde vom 2026-08-11):
#   111  rpcbind – braucht von aussen niemand
#   3128 SSH-Tunnel auf einen Squid (`ssh -L *:3128 …`, seit Wochen als root).
#        Der Tunnel bleibt unangetastet: apt-Updates haengen daran, und der
#        Filter macht ihn von aussen dicht, ohne einen laufenden Prozess zu
#        stoeren. Wer ihn richtig stellen will: `-L 127.0.0.1:3128` statt `*`.
SICHERUNG_DIR="${JARVIS_FW_SICHERUNG:-/root/fw-backup}"
# Ablage der persistierten Regeln + Boot-Unit; umlenkbar nur fuer den Waechter
# (tests/test_fernzugang.py). Die ExecStart-Zeilen der Unit nennen bewusst fest
# /etc/jarvis – die Unit gilt nur fuer den echten Ort.
FW_ETC="${JARVIS_FW_ETC:-/etc/jarvis}"
FW_UNIT_DIR="${JARVIS_UNIT_DIR:-/etc/systemd/system}"
SELF="$(readlink -f "${BASH_SOURCE[0]}")"
RUECKFALL_DATEI="${JARVIS_FW_RUECKFALL:-/etc/jarvis/ssh-netze.rueckfall}"
DIENST_RUECKFALL="${JARVIS_FW_DIENST_RUECKFALL:-/etc/jarvis/dienst-netze.rueckfall}"
# Die Ports des Dienstes – nur sie werden nach Quellnetz begrenzt
DIENST_PORTE=(80 443)

# Protokoll verworfener Pakete (Haertung B11). Die Praefixe sind die Suchmarken
# fuer die Ueberwachung (B13) – auf BEIDEN Wegen dieselben, auch auf dem
# iptables-Weg (iptables-nft schreibt ohnehin in nftables). Ausgehend
# protokolliert backend/egress_guard.py mit "nft-out-drop: ".
FW_LOG_RATE="5/minute"
FW_LOG_PREFIX_IN="nft-in-drop: "
FW_LOG_PREFIX_FWD="nft-fwd-drop: "
# Mitschreiben fremder Quellen an 80/443 (DIENST_NETZE_MODUS=mitschreiben). Eigenes
# Praefix: es ist kein Verwurf und darf die Ueberwachung nicht als solcher zaehlen.
FW_LOG_PREFIX_DIENST="nft-dienst-fremd: "
FW_DIENST_RATE="10/minute"

# ── SSH_NETZE (BSI M7) ───────────────────────────────────────────────────────
BROKER_CONF="${JARVIS_BROKER_CONF:-/etc/jarvis/broker.conf}"

# ── RDP (xrdp, Port 3389) ────────────────────────────────────────────────────
# Erlaubt nur bei RDP_ERLAUBT=ja; fehlt die Zeile, gilt "nein". Zusaetzlich muss
# xrdp laufen – ein erlaubter, aber nicht installierter Dienst waere ein offener
# Port fuer nichts.
_rdp_erlaubt() {
    local wert
    wert="$(sed -n 's/^[[:space:]]*RDP_ERLAUBT[[:space:]]*=[[:space:]]*//p' "$BROKER_CONF" 2>/dev/null \
            | tail -1 | tr -d '"'"'" | tr -d '[:space:]')"
    [ "$wert" = "ja" ]
}
_xrdp_laeuft() {
    systemctl is-active --quiet xrdp 2>/dev/null || ss -tlnH 2>/dev/null | grep -q ':3389\b'
}
if _rdp_erlaubt && _xrdp_laeuft; then
    TCP_OFFEN+=(3389)
fi

SSH_NETZE_V4=()
SSH_NETZE_V6=()
DIENST_NETZE_V4=()
DIENST_NETZE_V6=()
DIENST_SPERREN_V4=()
DIENST_SPERREN_V6=()
# Liest eine Netzliste (SSH_NETZE, DIENST_NETZE) und sortiert nach Familie. Ein
# ungueltiger Eintrag bricht ab – ein still verworfenes Netz hiesse: Port enger
# als gewollt (Aussperren).
_netze_aus_konf() {
    local schluessel="$1" roh zeile
    local -n _v4="$2" _v6="$3"
    [ -f "$BROKER_CONF" ] || return 0
    roh="$(sed -n "s/^[[:space:]]*${schluessel}[[:space:]]*=[[:space:]]*//p" "$BROKER_CONF" | tail -1 | tr -d '"'"'")"
    [ -n "${roh// /}" ] || return 0
    while read -r zeile; do
        case "$zeile" in
            4\ *) _v4+=("${zeile#4 }") ;;
            6\ *) _v6+=("${zeile#6 }") ;;
            *)    echo "$schluessel ungueltig: $zeile" >&2; exit 1 ;;
        esac
    done < <(/usr/bin/python3 -I -c '
import ipaddress, sys
for t in sys.argv[1:]:
    try:
        n = ipaddress.ip_network(t, strict=False)
    except ValueError:
        print("? " + t); continue
    print(f"{n.version} {n}")
' $roh)
}
_ssh_netze_laden() { _netze_aus_konf SSH_NETZE SSH_NETZE_V4 SSH_NETZE_V6; }
_ssh_netze_laden
if (( ${#SSH_NETZE_V4[@]} + ${#SSH_NETZE_V6[@]} > 0 )); then
    # 22 aus der allgemeinen Liste nehmen – er bekommt eigene Regeln je Netz
    _ohne22=()
    for _p in "${TCP_OFFEN[@]}"; do [ "$_p" = "22" ] || _ohne22+=("$_p"); done
    TCP_OFFEN=("${_ohne22[@]}")
    SSH_BEGRENZT=1
else
    SSH_BEGRENZT=0
fi

# ── DIENST_NETZE (80/443 nur aus benannten Netzen) ───────────────────────────
_netze_aus_konf DIENST_NETZE DIENST_NETZE_V4 DIENST_NETZE_V6
# Gesperrte Netze fuer 80/443 – unabhaengig von DIENST_NETZE und der Wirkung
_netze_aus_konf DIENST_SPERREN DIENST_SPERREN_V4 DIENST_SPERREN_V6
DIENST_MODUS="$(sed -n 's/^[[:space:]]*DIENST_NETZE_MODUS[[:space:]]*=[[:space:]]*//p' "$BROKER_CONF" 2>/dev/null \
                | tail -1 | tr -d '"'"'" | tr -d '[:space:]')"
# Alles ausser "sperren" heisst mitschreiben: ein Tippfehler darf nicht sperren
[ "$DIENST_MODUS" = "sperren" ] || DIENST_MODUS="mitschreiben"
DIENST_FREI_V4=()
DIENST_FREI_V6=()
if (( ${#DIENST_NETZE_V4[@]} + ${#DIENST_NETZE_V6[@]} > 0 )); then
    DIENST_BEGRENZT=1
    # Freigegeben: die Dienst-Netze UND die SSH-Netze (Administratoren), ohne Doppel
    _n=""
    for _n in "${DIENST_NETZE_V4[@]}" "${SSH_NETZE_V4[@]}"; do
        [[ " ${DIENST_FREI_V4[*]} " == *" $_n "* ]] || DIENST_FREI_V4+=("$_n")
    done
    for _n in "${DIENST_NETZE_V6[@]}" "${SSH_NETZE_V6[@]}"; do
        [[ " ${DIENST_FREI_V6[*]} " == *" $_n "* ]] || DIENST_FREI_V6+=("$_n")
    done
    # 80/443 aus der allgemeinen Liste nehmen – sie bekommen eigene Regeln
    _rest=()
    for _p in "${TCP_OFFEN[@]}"; do
        [[ " ${DIENST_PORTE[*]} " == *" $_p "* ]] || _rest+=("$_p")
    done
    TCP_OFFEN=("${_rest[@]}")
else
    DIENST_BEGRENZT=0
fi

# Sperren nur, wenn die Web-Sitzung, die es ausloest, danach noch hereinkommt –
# sonst ist der Weg zum Zuruecknehmen zu. Nur fuer "sperren"; Konsole (keine
# Adresse) und Loopback pruefen nichts.
_dienst_sitzung_pruefen() {
    local client="${JARVIS_EIGENE_ADRESSE:-}"
    [ -n "$client" ] || return 0
    # Gesperrte Netze: in JEDER Wirkung – auch "mitschreiben" laesst sie nicht herein
    if (( ${#DIENST_SPERREN_V4[@]} + ${#DIENST_SPERREN_V6[@]} > 0 )) && /usr/bin/python3 -I -c '
import ipaddress, sys
ip = ipaddress.ip_address(sys.argv[1])
ip = getattr(ip, "ipv4_mapped", None) or ip
sys.exit(0 if not ip.is_loopback and any(ip.version == n.version and ip in n
         for n in (ipaddress.ip_network(t, strict=False) for t in sys.argv[2:])) else 1)
' "$client" "${DIENST_SPERREN_V4[@]}" "${DIENST_SPERREN_V6[@]}" 2>/dev/null; then
        if [ "${ERZWINGEN:-0}" = "1" ]; then
            echo "WARNUNG (ERZWINGEN=1): eigene Web-Sitzung $client liegt in DIENST_SPERREN." >&2
        else
            echo "ABBRUCH: eigene Web-Sitzung $client liegt in einem gesperrten Netz – die Oberfläche wäre danach gesperrt." >&2
            exit 3
        fi
    fi
    [ "$DIENST_BEGRENZT" = "1" ] && [ "$DIENST_MODUS" = "sperren" ] || return 0
    if /usr/bin/python3 -I -c '
import ipaddress, sys
ip = ipaddress.ip_address(sys.argv[1])
if ip.is_loopback or getattr(ip, "ipv4_mapped", None) and ip.ipv4_mapped.is_loopback:
    sys.exit(0)
ip = getattr(ip, "ipv4_mapped", None) or ip
sys.exit(0 if any(ip in ipaddress.ip_network(n, strict=False) for n in sys.argv[2:]) else 1)
' "$client" "${DIENST_FREI_V4[@]}" "${DIENST_FREI_V6[@]}" 2>/dev/null; then
        return 0
    fi
    if [ "${ERZWINGEN:-0}" = "1" ]; then
        echo "WARNUNG (ERZWINGEN=1): eigene Web-Sitzung $client liegt nicht in DIENST_NETZE." >&2
        return 0
    fi
    echo "ABBRUCH: eigene Web-Sitzung $client liegt nicht in den freigegebenen Netzen – die Oberfläche wäre danach gesperrt." >&2
    exit 3
}

# Liegt die laufende SSH-Sitzung in SSH_NETZE? Sonst sperrt sich der Aufrufer
# mit dem naechsten Verbindungsaufbau aus (die laufende haelt ESTABLISHED).
_ssh_sitzung_pruefen() {
    [ "$SSH_BEGRENZT" = "1" ] || return 0
    # ${…:-}: an der Konsole gibt es keine SSH-Sitzung, und set -u bricht sonst ab
    local sitzung="${SSH_CONNECTION:-}" client
    client="${sitzung%% *}"
    [ -n "$client" ] || return 0
    if /usr/bin/python3 -I -c '
import ipaddress, sys
ip = ipaddress.ip_address(sys.argv[1])
sys.exit(0 if any(ip in ipaddress.ip_network(n, strict=False) for n in sys.argv[2:]) else 1)
' "$client" "${SSH_NETZE_V4[@]}" "${SSH_NETZE_V6[@]}"; then
        return 0
    fi
    if [ "${ERZWINGEN:-0}" = "1" ]; then
        echo "WARNUNG (ERZWINGEN=1): eigene Sitzung $client liegt nicht in SSH_NETZE." >&2
        return 0
    fi
    echo "ABBRUCH: eigene Sitzung $client liegt nicht in SSH_NETZE – das naechste Login waere gesperrt." >&2
    exit 3
}

# _konf_setzen <schluessel> <wert> – Zeile in broker.conf ersetzen oder anhaengen
_konf_setzen() {
    mkdir -p "$(dirname "$BROKER_CONF")"
    touch "$BROKER_CONF"
    if grep -qE "^[[:space:]]*$1[[:space:]]*=" "$BROKER_CONF"; then
        sed -i -E "s|^[[:space:]]*$1[[:space:]]*=.*|$1=$2|" "$BROKER_CONF"
    else
        printf '%s=%s\n' "$1" "$2" >> "$BROKER_CONF"
    fi
}

_fw_eingerichtet() {
    if _hat_iptables; then iptables -S JARVIS-IN >/dev/null 2>&1
    else nft list table inet jarvis_fw >/dev/null 2>&1; fi
}

# Netzliste pruefen und normieren ("192.0.2.1" -> "192.0.2.1/32"); leer bleibt
# leer (= SSH aus allen Netzen). Nur Ziffern, Hex, Punkt, Doppelpunkt, Schraegstrich
# kommen heraus – der Wert landet in broker.conf und in nft-Regeln.
_netze_normieren() {
    /usr/bin/python3 -I -c '
import ipaddress, sys
aus = []
for t in sys.argv[1].replace(",", " ").split():
    try:
        aus.append(str(ipaddress.ip_network(t, strict=False)))
    except ValueError:
        print("ungueltig: " + t, file=sys.stderr); sys.exit(1)
print(" ".join(dict.fromkeys(aus)))
' "$1"
}

_ist_root() {
    [[ -n "${JARVIS_FW_TEST:-}" ]] && return 0   # Waechter-Sandkasten (nft/systemctl sind dort Attrappen)
    [[ $EUID -eq 0 ]] || { echo "Bitte als root ausfuehren."; exit 1; }
}

status() {
    if [ "$SSH_BEGRENZT" = "1" ]; then
        echo "── SSH (Port 22) nur aus: ${SSH_NETZE_V4[*]} ${SSH_NETZE_V6[*]}"
    else
        echo "── SSH (Port 22) aus allen Netzen (SSH_NETZE in $BROKER_CONF leer – BSI M7)"
    fi
    if [ "$DIENST_BEGRENZT" = "1" ]; then
        echo "── Dienst (80/443) frei fuer: ${DIENST_FREI_V4[*]} ${DIENST_FREI_V6[*]} – Modus: $DIENST_MODUS"
    else
        echo "── Dienst (80/443) aus allen Netzen (DIENST_NETZE leer)"
    fi
    if (( ${#DIENST_SPERREN_V4[@]} + ${#DIENST_SPERREN_V6[@]} > 0 )); then
        echo "── Dienst (80/443) gesperrt fuer: ${DIENST_SPERREN_V4[*]} ${DIENST_SPERREN_V6[*]}"
    fi
    if ! _hat_iptables; then
        echo "── nftables: Tabelle jarvis_fw ──────────────────────────"
        nft list table inet jarvis_fw 2>/dev/null | grep -E 'policy|dport|accept' | sed 's/^/  /' \
            || echo "  (Tabelle jarvis_fw existiert nicht – kein Filter aktiv)"
        echo "── Lauschend auf allen Adressen ─────────────────────────"
        ss -tlnH | awk '{if ($4 !~ /^127\.0\.0\.1/ && $4 !~ /^\[::1\]/) print "  " $4}' | sort -u
        return
    fi
    echo "── INPUT-Policy ─────────────────────────────────────────"
    iptables -S INPUT | head -1
    ip6tables -S INPUT 2>/dev/null | head -1
    echo "── Freigaben (TCP) ──────────────────────────────────────"
    # Die Freigaben stehen in der eigenen Kette JARVIS-IN, nicht in INPUT. Die
    # erste Fassung grepte nur INPUT und meldete "(keine)", obwohl fuenf Regeln
    # standen – eine Anzeige, die den eigenen Zustand verschweigt.
    { iptables -S JARVIS-IN 2>/dev/null; iptables -S INPUT; } \
        | grep -E '\-\-dport' | sed 's/^/  /' || echo "  (keine)"
    echo "── Lauschend auf allen Adressen (waere ohne Freigabe gefiltert) ─"
    ss -tlnH | awk '{split($4,a,":"); port=a[length(a)];
                     if ($4 !~ /^127\.0\.0\.1/ && $4 !~ /^\[::1\]/) print "  " $4, "(Port " port ")"}' \
        | sort -u
}

sichern() {
    mkdir -p "$SICHERUNG_DIR"
    local ts; ts=$(date +%Y%m%d-%H%M%S)
    if _hat_iptables; then
        iptables-save  > "$SICHERUNG_DIR/iptables-$ts.rules"
        ip6tables-save > "$SICHERUNG_DIR/ip6tables-$ts.rules" 2>/dev/null || true
        echo "$SICHERUNG_DIR/iptables-$ts.rules"
    else
        nft list ruleset > "$SICHERUNG_DIR/nft-$ts.rules"
        echo "$SICHERUNG_DIR/nft-$ts.rules"
    fi
}

# Gibt es iptables? Auf DEV ja (iptables-nft), auf ECHT NICHT – dort ist nur
# `nft` vorhanden. Ein zweites Skript waere Drift-Gefahr, deshalb beide Wege
# hier, mit derselben Portliste als einziger Quelle.
_hat_iptables() { command -v iptables >/dev/null 2>&1; }

# ── nftables-Weg ─────────────────────────────────────────────────────────────
# EIGENE Tabelle `inet jarvis_fw`. Die vorhandene `inet jarvis_egress`
# (backend/egress_guard.py, Ausgangssperre fuer den Sandbox-Benutzer) wird NICHT
# angefasst: bei nft hat jede Tabelle ihre eigenen Ketten, und ein Paket muss
# alle Hooks passieren – die beiden stoeren sich also nicht.
# Der Regelsatz als Text – eine Quelle fuer das Setzen UND fuer --zeigen
# (Trockenlauf ohne root; daran misst auch tests/test_bsi_m6_m7.py).
_nft_regeln_text() {
    local ports=""
    local p
    for p in "${TCP_OFFEN[@]}"; do ports+="$p, "; done
    ports="${ports%, }"
    local ssh_regeln="" dienst_regeln="" offen_regel="" sperr_regeln="" nl=$'\n'
    # Gesperrte Netze fuer 80/443 VOR jeder Freigabe (auch vor der allgemeinen
    # Portliste und den SSH-Netzen), ohne Protokollzeile
    local sp; sp="$(IFS=,; echo "${DIENST_PORTE[*]}")"; sp="${sp//,/, }"
    if (( ${#DIENST_SPERREN_V4[@]} )); then
        local s4; s4="$(IFS=,; echo "${DIENST_SPERREN_V4[*]}")"
        sperr_regeln+="${nl}        ip saddr { ${s4//,/, } } tcp dport { $sp } drop"
    fi
    if (( ${#DIENST_SPERREN_V6[@]} )); then
        local s6; s6="$(IFS=,; echo "${DIENST_SPERREN_V6[*]}")"
        sperr_regeln+="${nl}        ip6 saddr { ${s6//,/, } } tcp dport { $sp } drop"
    fi
    if (( ${#SSH_NETZE_V4[@]} )); then
        local v4; v4="$(IFS=,; echo "${SSH_NETZE_V4[*]}")"
        ssh_regeln+="${nl}        ip saddr { ${v4//,/, } } tcp dport 22 ct state new accept"
    fi
    if (( ${#SSH_NETZE_V6[@]} )); then
        local v6; v6="$(IFS=,; echo "${SSH_NETZE_V6[*]}")"
        ssh_regeln+="${nl}        ip6 saddr { ${v6//,/, } } tcp dport 22 ct state new accept"
    fi
    # Ohne uebrige offene Ports (22 und 80/443 je eigen geregelt) keine leere Menge –
    # "tcp dport { }" lehnt nft ab
    [ -n "$ports" ] && offen_regel="${nl}        tcp dport { $ports } ct state new accept"
    if [ "$DIENST_BEGRENZT" = "1" ]; then
        local dp; dp="$(IFS=,; echo "${DIENST_PORTE[*]}")"; dp="${dp//,/, }"
        if (( ${#DIENST_FREI_V4[@]} )); then
            local d4; d4="$(IFS=,; echo "${DIENST_FREI_V4[*]}")"
            dienst_regeln+="${nl}        ip saddr { ${d4//,/, } } tcp dport { $dp } ct state new accept"
        fi
        if (( ${#DIENST_FREI_V6[@]} )); then
            local d6; d6="$(IFS=,; echo "${DIENST_FREI_V6[*]}")"
            dienst_regeln+="${nl}        ip6 saddr { ${d6//,/, } } tcp dport { $dp } ct state new accept"
        fi
        # Mitschreiben: fremde Quelle protokollieren und TROTZDEM annehmen. Beim
        # Sperren fehlen beide Zeilen – das Paket faellt an der Policy (und an der
        # Protokollzeile darunter, wie jeder andere Verwurf).
        if [ "$DIENST_MODUS" = "mitschreiben" ]; then
            dienst_regeln+="${nl}        tcp dport { $dp } ct state new limit rate $FW_DIENST_RATE log prefix \"$FW_LOG_PREFIX_DIENST\""
            dienst_regeln+="${nl}        tcp dport { $dp } ct state new accept"
        fi
    fi
    # `nft -f` mit einer Tabellendefinition HAENGT AN, es ersetzt nicht: ein
    # zweiter Lauf (erst --test, dann --anwenden) verdoppelte jede Regel. Auf ECHT
    # nachgemessen: 2x jede Zeile. Deshalb die eigene Tabelle vorher wegwerfen –
    # `delete` in derselben Transaktion, damit zwischen Loeschen und Anlegen kein
    # Zeitfenster ohne Filter entsteht. Das `table`+`delete`-Paar am Anfang macht
    # das auch beim ERSTEN Lauf fehlerfrei (delete auf eine nicht vorhandene
    # Tabelle waere sonst ein Fehler).
    # VERWORFENES PROTOKOLLIEREN (Haertung B11, Checkliste 52): die LETZTE Regel
    # jeder Kette schreibt, was gleich an der policy drop scheitert, mit
    # $FW_LOG_PREFIX_* ins Kernel-Journal (journalctl -k). Sie muss HINTER allen
    # accept-Regeln stehen – davor protokollierte sie auch erlaubten Verkehr.
    # Gedrosselt auf $FW_LOG_RATE: ein Portscan schreibt sonst das Journal voll.
    # NUR an den Host gerichtete Pakete (meta pkttype host): auf DEV gemessen
    # (2026-11-20) verbrauchte mDNS-Multicast aus dem LAN (224.0.0.251:5353)
    # drei der fuenf Zeilen je Minute, ein Zugriff von aussen bekam nur zwei.
    # Rundsendungen sind Grundrauschen, kein Zugriff – sie fallen weiter an der
    # Policy, nur ohne Zeile. Die Regel verwirft selbst nichts.
    cat <<NFT
table inet jarvis_fw {}
delete table inet jarvis_fw
table inet jarvis_fw {
    chain input {
        type filter hook input priority filter; policy drop;

        iif lo accept
        ct state established,related accept
        ip protocol icmp accept
        ip6 nexthdr ipv6-icmp accept$sperr_regeln$offen_regel$ssh_regeln$dienst_regeln
        meta pkttype host limit rate $FW_LOG_RATE log prefix "$FW_LOG_PREFIX_IN"
    }
    chain forward {
        type filter hook forward priority filter; policy drop;
        meta pkttype host limit rate $FW_LOG_RATE log prefix "$FW_LOG_PREFIX_FWD"
    }
}
NFT
}

regeln_setzen_nft() {
    # Erst als Entwurf pruefen, dann laden (Haertungsliste Punkt 53).
    _nft_regeln_text | nft -c -f - || return 1
    _nft_regeln_text | nft -f -
}

_nft_speichern() {
    mkdir -p "$FW_ETC"
    # NUR die eigene Tabelle sichern – ein `nft list ruleset` wuerde die
    # Tailscale- und egress_guard-Tabellen mitschreiben und beim Laden
    # verdoppeln.
    #
    # Erst in eine Zwischendatei, dann mit `nft -c` PRUEFEN, erst danach
    # ersetzen (Pentest-Vorbereitung 2026-11-08): eine kaputte Datei ersetzte
    # sonst die gute, und der naechste Boot liefe ohne Paketfilter. Scheitert
    # die Pruefung, bleibt die alte Datei stehen und das Skript endet mit Fehler.
    local neu="$FW_ETC/firewall.nft.neu"
    { echo 'table inet jarvis_fw'; echo 'delete table inet jarvis_fw'; \
      nft list table inet jarvis_fw; } > "$neu"
    if ! nft -c -f "$neu"; then
        echo "FEHLER: erzeugte Regeldatei ist ungueltig – $FW_ETC/firewall.nft bleibt unveraendert ($neu zur Ansicht)." >&2
        return 1
    fi
    mv -f "$neu" "$FW_ETC/firewall.nft"
}

regeln_setzen() {
    local ipt
    for ipt in iptables ip6tables; do
        command -v "$ipt" >/dev/null || continue

        # Eigene Kette, damit die Tailscale-Regeln und die Chain-Struktur
        # unberuehrt bleiben. Vorhandene Fassung leeren = idempotent.
        "$ipt" -N JARVIS-IN 2>/dev/null || "$ipt" -F JARVIS-IN

        # 1) Loopback zuerst: Broker-Socket, WhatsApp-Bridge (3001), CUPS und
        #    jeder localhost-Aufruf des Backends laufen darueber.
        "$ipt" -A JARVIS-IN -i lo -j ACCEPT
        # 2) Antworten auf ausgehende Verbindungen. OHNE DIESE ZEILE bricht
        #    alles Ausgehende: DNS, apt, die LLM-Anbieter, git.
        "$ipt" -A JARVIS-IN -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
        # 3) ICMP: ping und – wichtiger – MTU-Discovery. Ein pauschales DROP
        #    von ICMP erzeugt haengende Verbindungen, die niemand mit der
        #    Firewall in Verbindung bringt.
        if [[ "$ipt" == "iptables" ]]; then
            "$ipt" -A JARVIS-IN -p icmp -j ACCEPT
        else
            "$ipt" -A JARVIS-IN -p ipv6-icmp -j ACCEPT
        fi
        # 3b) Gesperrte Netze fuer 80/443 VOR jeder Freigabe, ohne Protokollzeile
        local sperr_netz sperr_ports; sperr_ports="$(IFS=,; echo "${DIENST_PORTE[*]}")"
        if [[ "$ipt" == "iptables" ]]; then
            for sperr_netz in "${DIENST_SPERREN_V4[@]}"; do
                "$ipt" -A JARVIS-IN -p tcp -s "$sperr_netz" -m multiport --dports "$sperr_ports" -j DROP
            done
        else
            for sperr_netz in "${DIENST_SPERREN_V6[@]}"; do
                "$ipt" -A JARVIS-IN -p tcp -s "$sperr_netz" -m multiport --dports "$sperr_ports" -j DROP
            done
        fi
        # 4) Die vorgesehenen Dienste
        local p
        for p in "${TCP_OFFEN[@]}"; do
            "$ipt" -A JARVIS-IN -p tcp --dport "$p" -m conntrack --ctstate NEW -j ACCEPT
        done
        # 4b) SSH nur aus SSH_NETZE (BSI M7), je Familie die passende Liste
        local netz
        if [[ "$ipt" == "iptables" ]]; then
            for netz in "${SSH_NETZE_V4[@]}"; do
                "$ipt" -A JARVIS-IN -p tcp -s "$netz" --dport 22 -m conntrack --ctstate NEW -j ACCEPT
            done
        else
            for netz in "${SSH_NETZE_V6[@]}"; do
                "$ipt" -A JARVIS-IN -p tcp -s "$netz" --dport 22 -m conntrack --ctstate NEW -j ACCEPT
            done
        fi
        # 4b2) 80/443 nur aus DIENST_NETZE + SSH_NETZE; mitschreiben = fremde
        #      Quelle protokollieren und trotzdem annehmen
        if [ "$DIENST_BEGRENZT" = "1" ]; then
            local dports; dports="$(IFS=,; echo "${DIENST_PORTE[*]}")"
            if [[ "$ipt" == "iptables" ]]; then
                for netz in "${DIENST_FREI_V4[@]}"; do
                    "$ipt" -A JARVIS-IN -p tcp -s "$netz" -m multiport --dports "$dports" -m conntrack --ctstate NEW -j ACCEPT
                done
            else
                for netz in "${DIENST_FREI_V6[@]}"; do
                    "$ipt" -A JARVIS-IN -p tcp -s "$netz" -m multiport --dports "$dports" -m conntrack --ctstate NEW -j ACCEPT
                done
            fi
            if [ "$DIENST_MODUS" = "mitschreiben" ]; then
                "$ipt" -A JARVIS-IN -p tcp -m multiport --dports "$dports" -m conntrack --ctstate NEW \
                    -m limit --limit "${FW_DIENST_RATE/minute/min}" -j LOG --log-prefix "$FW_LOG_PREFIX_DIENST"
                "$ipt" -A JARVIS-IN -p tcp -m multiport --dports "$dports" -m conntrack --ctstate NEW -j ACCEPT
            fi
        fi
        # 4c) Verworfenes protokollieren (B11) – als LETZTE Regel der Kette:
        #     was hier ankommt, faellt nach dem Ruecksprung an der Policy DROP.
        #     JARVIS-IN wird oben geleert, die Zeile steht also genau einmal da.
        #     Nur Unicast an den Host – Begruendung bei _nft_regeln_text.
        local log_arg=(-m pkttype --pkt-type unicast -m limit --limit "${FW_LOG_RATE/minute/min}" -j LOG)
        "$ipt" -A JARVIS-IN "${log_arg[@]}" --log-prefix "$FW_LOG_PREFIX_IN"
        # FORWARD hat keine eigene Kette (Tailscale haengt dort seine ein):
        # anhaengen nur, wenn die Zeile noch fehlt – sonst waechst sie je Lauf.
        "$ipt" -C FORWARD "${log_arg[@]}" --log-prefix "$FW_LOG_PREFIX_FWD" 2>/dev/null \
            || "$ipt" -A FORWARD "${log_arg[@]}" --log-prefix "$FW_LOG_PREFIX_FWD"

        # Kette einhaengen (nur einmal) – NACH ts-input, damit Tailscale zuerst
        # entscheidet.
        "$ipt" -C INPUT -j JARVIS-IN 2>/dev/null || "$ipt" -A INPUT -j JARVIS-IN

        # Die alten Einzelregeln in INPUT sind jetzt doppelt: entfernen, damit
        # nur noch EINE Stelle die Freigaben bestimmt.
        for p in 80 443 6080; do
            while "$ipt" -C INPUT -p tcp --dport "$p" -j ACCEPT 2>/dev/null; do
                "$ipt" -D INPUT -p tcp --dport "$p" -j ACCEPT
            done
        done

        # 5) ZULETZT die Policy. Vorher waere jede der Zeilen oben ein Rennen
        #    gegen die eigene SSH-Verbindung.
        "$ipt" -P INPUT DROP
        # Der Host routet nicht (Tailscale bringt seine ts-forward-Regeln selbst
        # mit und laeuft davor).
        "$ipt" -P FORWARD DROP
        "$ipt" -P OUTPUT ACCEPT
    done
}

# Die Regeln hat regeln_setzen(_nft) schon geladen; persistieren() aktiviert die
# Unit fuer den naechsten Boot. Ohne Start stand sie bis dahin als "aktiviert,
# laeuft aber nicht (inactive)" da, und die Serverueberwachung meldete einen
# Ausfall, den es nicht gab (frisch installierte VM, 2026-11-26). Der Start laedt
# die eben gespeicherte Datei erneut: die nft-Datei loescht und legt ihre Tabelle
# in EINER Transaktion an, iptables-restore ersetzt die Tabellen – beides ohne
# Luecke und ohne Verdopplung. Eine schon laufende Unit bleibt unberuehrt. Ein
# gescheiterter Start bricht nicht ab: die Regeln stehen bereits.
_unit_starten() {
    systemctl is-active --quiet jarvis-firewall.service && return 0
    systemctl start jarvis-firewall.service >/dev/null 2>&1 \
        || echo "WARNUNG: jarvis-firewall.service liess sich nicht starten – die Regeln sind trotzdem geladen (systemctl status jarvis-firewall)." >&2
}

persistieren() {
    # Kein netfilter-persistent installiert – die Regeln werden beim Boot aus
    # der gespeicherten Datei geladen. Eigene Unit statt eines Eintrags in
    # start_jarvis_root.sh: der Filter soll stehen, BEVOR Dienste lauschen,
    # und auch dann, wenn der Jarvis-Bootstrap scheitert.
    mkdir -p "$FW_ETC"
    if ! _hat_iptables; then
        _nft_speichern || return 1
        # KEIN `|| true` im ExecStart (Pentest-Vorbereitung 2026-11-08): die
        # Unit haengt nur per WantedBy=sysinit.target am Boot – scheitert sie,
        # bootet der Server trotzdem. `|| true` verhinderte nur, dass der
        # Fehlschlag SICHTBAR wird (systemctl --failed); ein Server ohne
        # Paketfilter sah aus wie einer mit.
        cat > "$FW_UNIT_DIR/jarvis-firewall.service" <<'UNIT2'
[Unit]
Description=Jarvis Paketfilter (nftables, DROP als Vorgabe)
DefaultDependencies=no
Before=network-pre.target
Wants=network-pre.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/nft -f /etc/jarvis/firewall.nft

[Install]
WantedBy=sysinit.target
UNIT2
        systemctl daemon-reload
        systemctl enable jarvis-firewall.service >/dev/null 2>&1
        _unit_starten
        echo "Regeln gespeichert (/etc/jarvis/firewall.nft) + Unit aktiviert."
        return
    fi
    iptables-save  > "$FW_ETC/firewall-v4.rules"
    ip6tables-save > "$FW_ETC/firewall-v6.rules" 2>/dev/null || true
    cat > "$FW_UNIT_DIR/jarvis-firewall.service" <<'UNIT'
[Unit]
Description=Jarvis Paketfilter (DROP als Vorgabe)
DefaultDependencies=no
Before=network-pre.target
Wants=network-pre.target
After=systemd-modules-load.service

[Service]
Type=oneshot
RemainAfterExit=yes
# Kein `|| true` (2026-11-08): die Unit haengt nur per WantedBy am Boot, ein
# Fehlschlag haelt ihn NICHT an – er wird aber sichtbar (systemctl --failed).
ExecStart=/bin/sh -c 'iptables-restore < /etc/jarvis/firewall-v4.rules'
# v6 nur, wenn gespeichert (ip6tables-save darf beim Sichern fehlen) – sonst
# schluege die Unit ohne echten Fehler fehl.
ExecStart=/bin/sh -c 'if [ -s /etc/jarvis/firewall-v6.rules ]; then ip6tables-restore < /etc/jarvis/firewall-v6.rules; fi'

[Install]
WantedBy=sysinit.target
UNIT
    systemctl daemon-reload
    systemctl enable jarvis-firewall.service >/dev/null 2>&1
    _unit_starten
    echo "Regeln gespeichert (/etc/jarvis/firewall-v*.rules) + Unit aktiviert."
}

case "${1:---status}" in
    --status)
        status
        ;;
    --eingerichtet)
        _fw_eingerichtet
        ;;
    --setzen)
        # Regeln aus der AKTUELLEN Konfiguration setzen, ohne zu persistieren
        _ist_root
        if _hat_iptables; then regeln_setzen; else regeln_setzen_nft; fi
        ;;
    --ssh-netze-test)
        _ist_root
        _fw_eingerichtet || { echo "ABBRUCH: Paketfilter nicht eingerichtet – erst an der Konsole: bash $SELF --test / --anwenden" >&2; exit 7; }
        NEU="$(_netze_normieren "${2:-}")" || exit 1
        SEK="${3:-300}"
        case "$SEK" in ''|*[!0-9]*) SEK=300 ;; esac
        ALT="$(sed -n 's/^[[:space:]]*SSH_NETZE[[:space:]]*=[[:space:]]*//p' "$BROKER_CONF" 2>/dev/null | tail -1 | tr -d '"'"'")"
        # Laeuft schon ein Test, bleibt der URSPRUENGLICHE Wert der Rueckfall
        if [ ! -f "$RUECKFALL_DATEI" ]; then
            mkdir -p "$(dirname "$RUECKFALL_DATEI")"
            printf '%s\n' "$ALT" > "$RUECKFALL_DATEI"
        fi
        _konf_setzen SSH_NETZE "\"$NEU\""
        # Eigene Sitzung (Konsole/SSH) gegen die neuen Netze – ueber --zeigen,
        # damit es dieselbe Pruefung ist und die neue Konfiguration gelesen wird
        if ! bash "$SELF" --zeigen >/dev/null; then
            bash "$SELF" --rueckfall >/dev/null 2>&1
            exit 3
        fi
        systemctl stop fw-ssh-rueckfall.timer >/dev/null 2>&1
        systemctl reset-failed fw-ssh-rueckfall.service fw-ssh-rueckfall.timer >/dev/null 2>&1
        if ! systemd-run --on-active="$SEK" --unit=fw-ssh-rueckfall \
                --description="SSH-Netze Rueckfall" /bin/bash "$SELF" --rueckfall >/dev/null 2>&1; then
            echo "ABBRUCH: Rueckfall-Timer konnte nicht gesetzt werden – nichts geaendert." >&2
            bash "$SELF" --rueckfall >/dev/null 2>&1
            exit 6
        fi
        bash "$SELF" --setzen || { bash "$SELF" --rueckfall; exit 1; }
        echo "SSH-Netze im Test: ${NEU:-alle} – Rueckfall in ${SEK}s"
        ;;
    --ssh-netze-bestaetigen)
        _ist_root
        [ -f "$RUECKFALL_DATEI" ] || { echo "ABBRUCH: kein laufender Test." >&2; exit 8; }
        systemctl stop fw-ssh-rueckfall.timer >/dev/null 2>&1
        rm -f "$RUECKFALL_DATEI"
        bash "$SELF" --anwenden
        ;;
    --rueckfall)
        _ist_root
        systemctl stop fw-ssh-rueckfall.timer >/dev/null 2>&1
        if [ -f "$RUECKFALL_DATEI" ]; then
            _konf_setzen SSH_NETZE "\"$(head -1 "$RUECKFALL_DATEI")\""
            rm -f "$RUECKFALL_DATEI"
            bash "$SELF" --setzen
            echo "SSH-Netze zurueckgesetzt."
        fi
        ;;
    --dienst-netze-test)
        # Wie --ssh-netze-test, eigene Rueckfall-Datei und eigener Timer: beide
        # Tests duerfen nebeneinander laufen, keiner setzt den anderen zurueck.
        _ist_root
        _fw_eingerichtet || { echo "ABBRUCH: Paketfilter nicht eingerichtet – erst an der Konsole: bash $SELF --test / --anwenden" >&2; exit 7; }
        NEU="$(_netze_normieren "${2:-}")" || exit 1
        case "${3:-}" in
            mitschreiben|sperren) MODUS="$3" ;;
            *) echo "ABBRUCH: Modus muss mitschreiben oder sperren sein." >&2; exit 1 ;;
        esac
        SEK="${4:-300}"
        case "$SEK" in ''|*[!0-9]*) SEK=300 ;; esac
        # Gesperrte Netze (optional, 5. Argument): fehlt es, bleibt der bisherige Wert
        if [ "$#" -ge 5 ]; then
            NEU_S="$(_netze_normieren "${5:-}")" || exit 1
        else
            NEU_S="$(sed -n 's/^[[:space:]]*DIENST_SPERREN[[:space:]]*=[[:space:]]*//p' "$BROKER_CONF" 2>/dev/null | tail -1 | tr -d '"'"'")"
        fi
        if [ ! -f "$DIENST_RUECKFALL" ]; then
            mkdir -p "$(dirname "$DIENST_RUECKFALL")"
            # Zeile 1 die alten Netze, Zeile 2 der alte Modus, Zeile 3 die alten
            # gesperrten Netze (je leer, wenn nicht gesetzt)
            ALT_N="$(sed -n 's/^[[:space:]]*DIENST_NETZE[[:space:]]*=[[:space:]]*//p' "$BROKER_CONF" 2>/dev/null | tail -1 | tr -d '"'"'")"
            ALT_M="$(sed -n 's/^[[:space:]]*DIENST_NETZE_MODUS[[:space:]]*=[[:space:]]*//p' "$BROKER_CONF" 2>/dev/null | tail -1 | tr -d '"'"'")"
            ALT_S="$(sed -n 's/^[[:space:]]*DIENST_SPERREN[[:space:]]*=[[:space:]]*//p' "$BROKER_CONF" 2>/dev/null | tail -1 | tr -d '"'"'")"
            printf '%s\n%s\n%s\n' "$ALT_N" "$ALT_M" "$ALT_S" > "$DIENST_RUECKFALL"
        fi
        _konf_setzen DIENST_NETZE "\"$NEU\""
        _konf_setzen DIENST_NETZE_MODUS "$MODUS"
        _konf_setzen DIENST_SPERREN "\"$NEU_S\""
        # Eigene Sitzungen (SSH und Web) gegen die neue Konfiguration – ueber
        # --zeigen, damit es dieselbe Pruefung ist
        if ! bash "$SELF" --zeigen >/dev/null; then
            bash "$SELF" --dienst-rueckfall >/dev/null 2>&1
            exit 3
        fi
        systemctl stop fw-dienst-rueckfall.timer >/dev/null 2>&1
        systemctl reset-failed fw-dienst-rueckfall.service fw-dienst-rueckfall.timer >/dev/null 2>&1
        if ! systemd-run --on-active="$SEK" --unit=fw-dienst-rueckfall \
                --description="Dienst-Netze Rueckfall" /bin/bash "$SELF" --dienst-rueckfall >/dev/null 2>&1; then
            echo "ABBRUCH: Rueckfall-Timer konnte nicht gesetzt werden – nichts geaendert." >&2
            bash "$SELF" --dienst-rueckfall >/dev/null 2>&1
            exit 6
        fi
        bash "$SELF" --setzen || { bash "$SELF" --dienst-rueckfall; exit 1; }
        echo "Dienst-Netze im Test: ${NEU:-alle} ($MODUS), gesperrt: ${NEU_S:-keine} – Rueckfall in ${SEK}s"
        ;;
    --dienst-netze-bestaetigen)
        _ist_root
        [ -f "$DIENST_RUECKFALL" ] || { echo "ABBRUCH: kein laufender Test." >&2; exit 8; }
        systemctl stop fw-dienst-rueckfall.timer >/dev/null 2>&1
        rm -f "$DIENST_RUECKFALL"
        bash "$SELF" --anwenden
        ;;
    --dienst-rueckfall)
        _ist_root
        systemctl stop fw-dienst-rueckfall.timer >/dev/null 2>&1
        if [ -f "$DIENST_RUECKFALL" ]; then
            _konf_setzen DIENST_NETZE "\"$(sed -n 1p "$DIENST_RUECKFALL")\""
            ALT_MODUS="$(sed -n 2p "$DIENST_RUECKFALL")"
            _konf_setzen DIENST_NETZE_MODUS "${ALT_MODUS:-mitschreiben}"
            # Zeile 3 fehlt in einer Rueckfall-Datei von vor 2026-12-17: dann leer
            _konf_setzen DIENST_SPERREN "\"$(sed -n 3p "$DIENST_RUECKFALL")\""
            rm -f "$DIENST_RUECKFALL"
            bash "$SELF" --setzen
            echo "Dienst-Netze zurueckgesetzt."
        fi
        ;;
    --rdp)
        # RDP erlauben/verbieten (Schalter in der Oberflaeche, fernzugang.rdp).
        # Kein Rueckfall-Timer wie bei SSH: 3389 zu oeffnen oder zu schliessen
        # kann den Administrator nicht aussperren (SSH und 443 bleiben).
        _ist_root
        case "${2:-}" in
            an)
                systemctl cat xrdp.service >/dev/null 2>&1 \
                    || { echo "ABBRUCH: xrdp ist auf diesem Server nicht installiert." >&2; exit 9; }
                _konf_setzen RDP_ERLAUBT ja
                # Erst den Dienst, dann den Filter – die Freigabe verlangt einen
                # laufenden xrdp. Scheitert der Start, bleibt RDP verboten.
                if ! systemctl enable --now xrdp.service >/dev/null 2>&1; then
                    _konf_setzen RDP_ERLAUBT nein
                    echo "ABBRUCH: xrdp liess sich nicht starten – RDP bleibt verboten." >&2
                    exit 1
                fi
                ;;
            aus)
                _konf_setzen RDP_ERLAUBT nein
                if systemctl cat xrdp.service >/dev/null 2>&1; then
                    systemctl disable --now xrdp.service xrdp-sesman.service >/dev/null 2>&1 \
                        || echo "WARNUNG: xrdp liess sich nicht vollstaendig anhalten." >&2
                fi
                ;;
            *)
                echo "Aufruf: $0 --rdp an|aus" >&2
                exit 1
                ;;
        esac
        # Ohne eingerichteten Filter gibt es keine Portliste zu pflegen – der
        # Dienst ist dann der einzige Riegel (Erst-Einrichtung bleibt Konsole).
        if _fw_eingerichtet; then
            bash "$SELF" --anwenden >/dev/null \
                || { echo "FEHLER: Paketfilter nicht neu gesetzt." >&2; exit 1; }
        fi
        echo "RDP: ${2}"
        ;;
    --zeigen)
        # Trockenlauf: was --test/--anwenden setzen wuerde (nft-Form), ohne root
        _ssh_sitzung_pruefen
        _dienst_sitzung_pruefen
        _nft_regeln_text
        ;;
    --test)
        _ist_root
        _ssh_sitzung_pruefen
        _dienst_sitzung_pruefen
        SEK="${2:-300}"
        # Laeuft schon ein Test, haelt SEIN Timer den Stand von VOR dem ersten
        # Test. Ein zweiter Test wuerde ihn ersetzen (systemd-run scheitert an
        # der vorhandenen Unit) – und der Rueckfall fuehrte dann nur noch auf
        # den Teststand zurueck (Code-Review 2026-10-07).
        if systemctl is-active --quiet fw-rollback.timer; then
            echo "ABBRUCH: Es laeuft bereits ein Firewall-Test – erst bestaetigen (--anwenden) oder den Rueckfall abwarten." >&2
            exit 6
        fi
        systemctl reset-failed fw-rollback.service fw-rollback.timer >/dev/null 2>&1
        SICH=$(sichern)
        echo "Sicherung: $SICH"
        # Rueckfall-Timer VOR der Aenderung: bricht die Sitzung ab, stellt er den
        # alten Stand wieder her. Das ist der Unterschied zwischen einem Test und
        # einem Ausfall.
        if _hat_iptables; then
            # IPv4 UND IPv6: regeln_setzen setzt auch ip6tables -P INPUT DROP;
            # ein Rueckfall nur fuer IPv4 liesse eine Aussperrung ueber IPv6
            # stehen (Code-Review 2026-10-07). sichern() legt beide mit
            # demselben Zeitstempel ab.
            SICH6="${SICH%/*}/ip6tables-${SICH##*/iptables-}"
            systemd-run --on-active="$SEK" --unit=fw-rollback --description="Firewall-Rueckfall" \
                /bin/sh -c 'iptables-restore "$1"; if [ -s "$2" ]; then ip6tables-restore "$2"; fi' \
                fw-rollback "$SICH" "$SICH6" >/dev/null 2>&1
        else
            # nft: die eigene Tabelle wieder entfernen = Zustand von vorher.
            systemd-run --on-active="$SEK" --unit=fw-rollback --description="Firewall-Rueckfall" \
                /usr/sbin/nft delete table inet jarvis_fw >/dev/null 2>&1
        fi
        # OHNE Rueckfall keine Aenderung: frueher nur eine WARNUNG, und die
        # Regeln kamen trotzdem – ein Test ohne Netz war dann ein Ausfall.
        if [[ $? -ne 0 ]]; then
            echo "ABBRUCH: Rueckfall-Timer konnte nicht gesetzt werden – nichts geaendert." >&2
            exit 6
        fi
        echo "Rueckfall-Timer aktiv: in ${SEK}s zurueck (Abbruch: systemctl stop fw-rollback.timer)"
        # Lehnt nft die Regeln ab, gilt weiter der alte Stand: kein Test, kein Rueckfall.
        if _hat_iptables; then regeln_setzen; elif ! regeln_setzen_nft; then
            systemctl stop fw-rollback.timer >/dev/null 2>&1
            echo "FEHLER: nft lehnt die Regeln ab – nichts geaendert." >&2
            exit 1
        fi
        echo
        status
        echo
        echo "Wenn alles laeuft:  systemctl stop fw-rollback.timer && bash $0 --anwenden"
        ;;
    --anwenden)
        _ist_root
        _ssh_sitzung_pruefen
        _dienst_sitzung_pruefen
        sichern >/dev/null
        systemctl stop fw-rollback.timer 2>/dev/null || true
        # Frueher lief ein Fehlschlag weiter: gespeichert wurden dann die ALTEN
        # Regeln, und gemeldet wurde Erfolg (2026-12-04).
        if _hat_iptables; then regeln_setzen; elif ! regeln_setzen_nft; then
            echo "FEHLER: nft lehnt die Regeln ab – der bisherige Filter bleibt." >&2
            exit 1
        fi
        # Ohne `set -e` liefe ein Fehlschlag sonst in "status" weiter und das
        # Skript endete mit Exit 0 – genau der stille Ausfall, der hier weg soll.
        persistieren || { echo "FEHLER: Regeln NICHT dauerhaft gespeichert." >&2; exit 1; }
        echo
        status
        ;;
    *)
        echo "Aufruf: $0 [--status|--zeigen|--test [sekunden]|--anwenden|--ssh-netze-test <netze> [sek]|--ssh-netze-bestaetigen|--rueckfall|--dienst-netze-test <netze> <mitschreiben|sperren> [sek]|--dienst-netze-bestaetigen|--dienst-rueckfall|--rdp an|aus]"
        exit 1
        ;;
esac
