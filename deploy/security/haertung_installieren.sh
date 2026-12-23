#!/bin/bash
# systemd-Haertung (BSI M1) + Rotation des Broker-Audits (BSI M2) – als root.
#
# Aufruf: bash haertung_installieren.sh [JARVIS_DIR]
#   laeuft bei jedem Broker-Start (start_jarvis_root.sh, aus der root-eigenen
#   Kopie) und aus setup_broker.sh. Idempotent: schreibt nur, was sich aendert,
#   und laedt systemd nur dann neu.
#
# WARUM DROP-INS UND NICHT DIE UNIT-DATEIEN: die Units liegen auf Bestandsservern
# seit der Migration unveraendert in /etc/systemd/system – ein geaenderter
# deploy/security/jarvis.service erreicht dort nie einen Server. Ein Drop-in
# (jarvis.service.d/50-haertung.conf) legt sich ueber jede vorhandene Unit, und
# weil der Broker ihn bei jedem Start aus seiner root-eigenen Kopie schreibt,
# kommt eine Aenderung mit dem naechsten Update ueberall an.
#
# Abschalten (Notfall): HAERTUNG=aus in /etc/jarvis/broker.conf – die Drop-ins
# werden dann entfernt. Wirksam wird jede Aenderung erst mit dem naechsten
# Neustart des jeweiligen Dienstes.
#
# WAS BEWUSST FEHLT (auf DEV gemessen, 2026-10-05, systemd 257):
#   NoNewPrivileges      – die lokale Anmeldung prueft das Kennwort ueber
#                          PAM -> unix_chkpwd (setgid shadow). Mit NNP liefert
#                          es 9 (shadow nicht lesbar) statt 7: Konto "jarvis"
#                          kaeme nicht mehr herein. sudo ist fuer den
#                          Dienstbenutzer ohnehin nicht eingerichtet, und
#                          CapabilityBoundingSet nimmt einem setuid-Programm
#                          die Root-Faehigkeiten trotzdem.
#   ProtectKernelTunables, ProtectKernelLogs
#                        – bwrap kann darunter kein /proc mehr einhaengen
#                          ("Can't mount proc on /proc"): MCP-Isolation und
#                          Shell-Sandbox (BSI H10) fielen aus.
#   RestrictSUIDSGID     – bwrap scheitert ("Can't open source /").
#   ProtectHostname      – einzeln harmlos, aber ZUSAMMEN mit dem Mount-Namensraum
#                          aus ProtectSystem legt systemd /proc/sys/kernel/hostname
#                          read-only darueber, und bwrap --proc scheitert wieder
#                          ("Can't mount proc"). Erst im laufenden Dienst gesehen –
#                          die Einzelproben waren gruen. Gemessen wird deshalb
#                          immer der GANZE Drop-in (tests/live_bsi_m1_m2_dev.py).
#   PrivateTmp           – Backend, Broker und Sandbox-Laeufe teilen /tmp
#                          (Lauf-Verzeichnisse, Anhaenge, X11-Socket); ein
#                          privates /tmp truege jede Uebergabe ab.
#   RestrictNamespaces, MemoryDenyWriteExecute
#                        – bwrap braucht Namensraeume, Node/Chromium JIT.
#   PrivateDevices, ProtectClock (setzt eine Geraeteliste), ProtectProc
#                        – Vision/Audio-Geraete bzw. die Prozessuebersicht.
#                          Statt PrivateDevices: DevicePolicy=closed mit Audio,
#                          Kamera und Grafik (Haertungsliste, gemessen DEV
#                          11.12.2026) – Pseudoterminals und /dev/null & Co.
#                          bleiben, gesperrt sind u. a. /dev/fuse, /dev/net/tun.
#   ProtectHome=yes/tmpfs – blendet das Home des Dienstbenutzers aus (die
#                          Ausnahme in ReadWritePaths greift dann nicht);
#                          gesetzt ist deshalb nur ProtectHome=read-only.
#   PrivateUsers         – unix_chkpwd liefert 9 statt 7, Port 443 laesst sich
#                          nicht mehr binden.
#   UMask=0077           – bringt in systemd-analyze nichts; os.makedirs(mode=
#                          0o755) ergaebe 0700, Sandbox-Laeufe laesen keine
#                          Uebergaben mehr.
#   SystemCallFilter=@system-service (Positivliste)
#                        – bricht bwrap; mit zusaetzlich @mount startet Chrome
#                          nicht mehr.
#   IPAddressDeny        – sperrt jedes Ziel nach aussen (LLM, Updates); die
#                          Ziele begrenzt der Ausgangsfilter je Benutzer nach Namen.
# SCHREIBPFADE AUSSERHALB DES PROJEKTS (Haertungsliste 124, gemessen DEV 23.12.2026):
#   /tmp, /dev/shm       – bleiben: Uebergaben an Broker und Sandbox, Chrome und
#                          Semaphore. Beide liegen im Arbeitsspeicher.
#   /mnt, /media, /var/tmp
#                        – nur lesbar. Freigaben haengt der Broker ein (immer
#                          nur lesend) und legt den Einhaengepunkt selbst an; in
#                          /var/tmp hatte der Dienst auf DEV und ECHT keine Datei.
#                          SQLite weicht mit seinen Zwischendateien von selbst
#                          nach /tmp aus.
# Der Broker ist die Root-Komponente mit Root-Shell (shell_root, Freigabe
# per TOTP) und startet Xvfb/x11vnc/websockify sowie die Sandbox-Laeufe –
# er bekommt nur, was keine seiner Aufgaben einschraenkt. Kein UMask: er legt
# Verzeichnisse fuer das Backend und die Sandbox-Benutzer an, die diese lesen
# muessen (os.makedirs(mode=...) wird von der umask beschnitten).
set -u

JARVIS_DIR="${1:-${JARVIS_DIR:-/opt/jarvis}}"
UNIT_DIR="${JARVIS_UNIT_DIR:-/etc/systemd/system}"
LOGROTATE_DIR="${JARVIS_LOGROTATE_DIR:-/etc/logrotate.d}"
BROKER_CONF="${JARVIS_BROKER_CONF:-/etc/jarvis/broker.conf}"
AUDIT_DATEI="${JARVIS_BROKER_AUDIT:-/var/log/jarvis-broker-audit.jsonl}"

if [ "$(id -u)" != "0" ] && [ -z "${JARVIS_HAERTUNG_TEST:-}" ]; then
    echo "haertung_installieren.sh: muss als root laufen" >&2
    exit 1
fi

geaendert=0

# schreibe <ziel> <inhalt>: nur bei Abweichung, 0644 root
schreibe() {
    local ziel="$1" inhalt="$2"
    if [ -f "$ziel" ] && [ "$(cat "$ziel")" = "$inhalt" ]; then
        return 0
    fi
    mkdir -p "$(dirname "$ziel")"
    printf '%s\n' "$inhalt" > "$ziel.tmp" && chmod 0644 "$ziel.tmp" && mv "$ziel.tmp" "$ziel"
    echo "[Haertung] geschrieben: $ziel"
    geaendert=1
}

entferne() {
    if [ -f "$1" ]; then
        rm -f "$1"
        echo "[Haertung] entfernt: $1"
        geaendert=1
    fi
}

# ── Hauptschluessel fuer Geheimnisse (BSI M5) ──────────────────────────────
# Verpackt die Modulschluessel in data/ (.mailkey, .sapkey, …) und die
# Geheimfelder in settings.json (backend/geheimnis_tresor.py). Er liegt
# root-eigen AUSSERHALB von data/ – wer data/ kopiert, hat das Chiffrat, aber
# nicht den Schluessel. Der Dienstbenutzer liest die Datei NICHT selbst:
# systemd reicht ihm eine Kopie per LoadCredential (nur sein Prozess sieht sie).
#
# ⚠ UNABHAENGIG VON HAERTUNG=aus. Der Notschalter nimmt die Haertung zurueck,
# nicht den Zugang zu den Geheimnissen – ohne den Drop-in liefe der Dienst
# weiter, koennte aber kein gespeichertes Kennwort mehr oeffnen.
# ⚠ NIE UEBERSCHREIBEN: ein neuer Schluessel entwertet jedes verpackte
# Kennwort. Angelegt wird nur, wenn die Datei fehlt oder leer ist.
# ⚠ SICHERUNG: die Datei gehoert in jede Sicherung von data/ – getrennt
# aufbewahrt. Ein Restore von data/ OHNE sie heisst: alle Kennwoerter neu
# eintragen.
GEHEIMNIS_DATEI="${JARVIS_GEHEIMNIS_DATEI:-/etc/jarvis/geheimnis.key}"
# Ein Testlauf legt NIE einen echten Schluessel in /etc/jarvis an.
if [ -n "${JARVIS_HAERTUNG_TEST:-}" ] && [ -z "${JARVIS_GEHEIMNIS_DATEI:-}" ]; then
    GEHEIMNIS_DATEI="$(dirname "$UNIT_DIR")/geheimnis.key"
fi
GEHEIMNIS_DROPIN="$UNIT_DIR/jarvis.service.d/40-geheimnis.conf"
if [ ! -s "$GEHEIMNIS_DATEI" ]; then
    mkdir -p "$(dirname "$GEHEIMNIS_DATEI")"
    # Fernet-Format: 32 Zufallsbytes, url-sicheres Base64 (44 Zeichen)
    ( umask 077; head -c 32 /dev/urandom | base64 | tr '+/' '-_' > "$GEHEIMNIS_DATEI.tmp" ) \
        && chmod 0600 "$GEHEIMNIS_DATEI.tmp" && mv "$GEHEIMNIS_DATEI.tmp" "$GEHEIMNIS_DATEI" \
        && echo "[Geheimnis] Hauptschluessel angelegt: $GEHEIMNIS_DATEI – in die Sicherung aufnehmen!"
fi
if [ -s "$GEHEIMNIS_DATEI" ]; then
    if [ -z "${JARVIS_HAERTUNG_TEST:-}" ]; then
        chown root:root "$GEHEIMNIS_DATEI" 2>/dev/null
    fi
    chmod 0600 "$GEHEIMNIS_DATEI"
    schreibe "$GEHEIMNIS_DROPIN" "# BSI M5 – geschrieben von deploy/security/haertung_installieren.sh
# (bei jedem Broker-Start, unabhaengig von HAERTUNG=aus). Hauptschluessel fuer
# die Geheimnisse des Dienstes; Begruendung in backend/geheimnis_tresor.py.
[Service]
LoadCredential=geheimnis:$GEHEIMNIS_DATEI"
else
    echo "[Geheimnis] $GEHEIMNIS_DATEI fehlt und liess sich nicht anlegen – Geheimnisse bleiben unverpackt" >&2
    entferne "$GEHEIMNIS_DROPIN"
fi

# ── TLS-Schluessel in Verwahrung von root (Haertungsliste, Checkliste 110) ──
# Der Dienst beantwortet TLS selbst (kein Reverse Proxy, F3) und braucht den
# Schluessel im Speicher – als Datei soll er ihn nicht halten. root nimmt einen
# zum Zertifikat passenden certs/server.key in Verwahrung (neben dem
# Hauptschluessel, auf ECHT also auf der Datendisk), systemd reicht ihn per
# LoadCredential. Regeln und Begruendung: backend/broker/zert_kopie.py.
# ⚠ REIHENFOLGE: (1) verwahren, (2) Drop-in schreiben UND systemd sofort neu
# laden, (3) erst dann certs/server.key entfernen. Ein Dienst, der zwischen (1)
# und (2) startet, findet die Datei in certs/ noch; einer nach (3) hat den
# Drop-in. Entfernt vor dem Neuladen, startete er ohne beides (Vorfall-Klasse
# M5, ECHT 2026-10-05: Broker und Backend starten beim Update gleichzeitig).
# Unabhaengig von HAERTUNG=aus: ist der Schluessel verwahrt, braucht der Dienst
# den Drop-in, um ueberhaupt TLS zu sprechen.
ZERT_SKRIPT="$(dirname "${BASH_SOURCE[0]}")/../../backend/broker/zert_kopie.py"
# AIDE-Register (backend/eigene_dateien.py): der Drop-in gehoert zu den Dateien,
# deren Uebergaenge der Abgleich als "vom Broker geschrieben" erklaert
ED_SKRIPT="$(dirname "${BASH_SOURCE[0]}")/../../backend/eigene_dateien.py"
TLS_CERTS="$JARVIS_DIR/certs"
TLS_DROPIN="$UNIT_DIR/jarvis.service.d/45-tls.conf"
CREDENTIAL_TLS="tls-schluessel"   # = zert_kopie.CREDENTIAL, Name in start_jarvis.sh
# Ein Testlauf fasst NIE das echte certs/ oder /etc/jarvis an.
if [ -n "${JARVIS_HAERTUNG_TEST:-}" ]; then
    TLS_CERTS="${JARVIS_TLS_CERTS:-}"
    export JARVIS_TLS_SCHLUESSEL="${JARVIS_TLS_SCHLUESSEL:-$(dirname "$UNIT_DIR")/tls.key}"
fi
TLS_PY="/usr/bin/python3"
[ -x "$TLS_PY" ] || TLS_PY="python3"
if [ -f "$ZERT_SKRIPT" ] && [ -n "$TLS_CERTS" ] && [ -d "$TLS_CERTS" ]; then
    TLS_DATEI="$("$TLS_PY" -I "$ZERT_SKRIPT" --ablage)"
    tls_erg="$("$TLS_PY" -I "$ZERT_SKRIPT" --verwahren "$TLS_CERTS")" || tls_erg="fehler"
    case "$tls_erg" in
        uebernommen) echo "[TLS] Schluessel aus $TLS_CERTS in Verwahrung genommen: $TLS_DATEI" ;;
        "passt nicht") echo "[TLS] $TLS_CERTS/server.key passt nicht zum Zertifikat – nicht uebernommen" >&2 ;;
        fehler) echo "[TLS] Verwahrung gescheitert – der Schluessel bleibt in $TLS_CERTS" >&2 ;;
    esac
    if [ -n "$TLS_DATEI" ] && [ -s "$TLS_DATEI" ]; then
        tls_vorher=$geaendert
        geaendert=0
        tls_sha="$("$TLS_PY" -I "$ED_SKRIPT" --sha "$TLS_DROPIN" 2>/dev/null)" || tls_sha=""
        schreibe "$TLS_DROPIN" "# Haertungsliste Checkliste 110 – geschrieben von deploy/security/haertung_installieren.sh
# (bei jedem Broker-Start, unabhaengig von HAERTUNG=aus). TLS-Schluessel in
# Verwahrung von root; Regeln in backend/broker/zert_kopie.py, Auswahl in start_jarvis.sh.
[Service]
LoadCredential=$CREDENTIAL_TLS:$TLS_DATEI"
        tls_neu=$geaendert
        [ "$tls_neu" = "1" ] && "$TLS_PY" -I "$ED_SKRIPT" --vermerken "$TLS_DROPIN" "$tls_sha" >/dev/null 2>&1
        [ "$tls_vorher" = "1" ] && geaendert=1
        if [ "$tls_neu" = "1" ] && [ -z "${JARVIS_HAERTUNG_TEST:-}" ]; then
            systemctl daemon-reload
        fi
        tls_weg="$("$TLS_PY" -I "$ZERT_SKRIPT" --aufraeumen "$TLS_CERTS")" || tls_weg="fehler"
        [ "$tls_weg" = "entfernt" ] && echo "[TLS] $TLS_CERTS/server.key entfernt – der Dienst bekommt den Schluessel per LoadCredential"
    else
        tls_sha="$("$TLS_PY" -I "$ED_SKRIPT" --sha "$TLS_DROPIN" 2>/dev/null)" || tls_sha=""
        entferne "$TLS_DROPIN"
        [ "$tls_sha" != "-" ] && [ -n "$tls_sha" ] && \
            "$TLS_PY" -I "$ED_SKRIPT" --vermerken "$TLS_DROPIN" "$tls_sha" >/dev/null 2>&1
    fi
fi

modus="an"
if [ -f "$BROKER_CONF" ] && grep -qiE '^[[:space:]]*HAERTUNG[[:space:]]*=[[:space:]]*"?aus' "$BROKER_CONF"; then
    modus="aus"
fi

BACKEND_DROPIN="$UNIT_DIR/jarvis.service.d/50-haertung.conf"

# Haertungsliste 347: wohin der Dienst im Projektbaum schreiben darf.
# Ohne Code-Schutz (D3) holt er Updates und Pakete selbst - der ganze Baum.
# MIT Code-Schutz gehoert der Programmcode root, und dem Dienst bleiben nur die
# Ausnahmen aus backend/code_schutz.py (AUSNAHMEN, eine Quelle: gelesen, nicht
# abgetippt). Eng nur, wenn der Schutz GEMESSEN wirkt (Schalter UND Wurzel wie
# backend/ root-eigen) - ein umgelegter Schalter ohne Umstellung bekaeme sonst
# einen Dienst, der seinen eigenen Baum nicht mehr schreiben kann. Jeder Pfad
# mit "-": eine fehlende Ausnahme haelt den Start nicht auf. Laesst sich die
# Liste nicht lesen, bleibt der ganze Baum (Zustand vor 347; die Dateirechte
# schuetzen den Code weiter). Ein- und Ausschalten des Code-Schutzes rufen
# dieses Skript vor dem Dienststart selbst (backend/broker/code_schutz.py).
CS_QUELLE="${JARVIS_CS_QUELLE:-$(dirname "${BASH_SOURCE[0]}")/../../backend/code_schutz.py}"
cs_eigner() {
    if [ -n "${JARVIS_HAERTUNG_TEST:-}" ] && [ -n "${JARVIS_CS_EIGNER+x}" ]; then
        echo "$JARVIS_CS_EIGNER"
    else
        stat -c %u "$1" 2>/dev/null
    fi
}
projekt_schreibpfade() {
    grep -qiE '^[[:space:]]*CODE_SCHUTZ[[:space:]]*=[[:space:]]*"?an' "$BROKER_CONF" 2>/dev/null || return 1
    [ "$(cs_eigner "$JARVIS_DIR")" = "0" ] && [ "$(cs_eigner "$JARVIS_DIR/backend")" = "0" ] || return 1
    [ -f "$CS_QUELLE" ] || return 1
    "${TLS_PY:-python3}" -I - "$CS_QUELLE" "$JARVIS_DIR" <<'PY'
import ast, re, sys
werte = None
for k in ast.parse(open(sys.argv[1], encoding="utf-8").read()).body:
    if isinstance(k, ast.Assign) and any(getattr(t, "id", "") == "AUSNAHMEN" for t in k.targets):
        werte = ast.literal_eval(k.value)
if not isinstance(werte, tuple) or not werte:
    sys.exit(1)
aus = []
for a in werte:
    rel = a.rstrip("/") if isinstance(a, str) else ""
    # relativ, ohne "..", ohne Leerraum (systemd trennt die Liste an Leerzeichen)
    if not re.fullmatch(r"[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*", rel) or ".." in rel.split("/"):
        sys.exit(1)
    aus.append("-%s/%s" % (sys.argv[2].rstrip("/"), rel))
print(" ".join(aus))
PY
}
if rw_projekt="$(projekt_schreibpfade)" && [ -n "$rw_projekt" ]; then
    echo "[Haertung] Code-Schutz wirkt: der Dienst schreibt im Projektbaum nur noch in die Ausnahmen."
else
    rw_projekt="$JARVIS_DIR"
fi
BROKER_DROPIN="$UNIT_DIR/jarvis-broker.service.d/50-haertung.conf"

if [ "$modus" = "aus" ]; then
    echo "[Haertung] HAERTUNG=aus in $BROKER_CONF – Drop-ins werden entfernt." >&2
    entferne "$BACKEND_DROPIN"
    entferne "$BROKER_DROPIN"
else
    # Dienstbenutzer + dessen Home aus der Unit (Alt-Betrieb als root: keine
    # Backend-Haertung – CapabilityBoundingSet wuerde dort alles brechen)
    svc_user="$(sed -n 's/^User=//p' "$UNIT_DIR/jarvis.service" 2>/dev/null | head -1)"
    if [ -n "$svc_user" ] && [ "$svc_user" != "root" ]; then
        svc_home="$(getent passwd "$svc_user" 2>/dev/null | cut -d: -f6)"
        [ -n "$svc_home" ] || svc_home="/home/$svc_user"
        schreibe "$BACKEND_DROPIN" "# BSI M1 – geschrieben von deploy/security/haertung_installieren.sh
# (bei jedem Broker-Start). Nicht von Hand aendern; Begruendung der Auswahl
# und der ausgelassenen Optionen steht im Skript.
[Service]
ProtectSystem=strict
ReadWritePaths=$rw_projekt -$svc_home /tmp -/dev/shm
ProtectHome=read-only
ProtectKernelModules=yes
ProtectControlGroups=yes
DevicePolicy=closed
DeviceAllow=char-alsa rw
DeviceAllow=char-video4linux rw
DeviceAllow=char-drm rw
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
LockPersonality=yes
RestrictRealtime=yes
SystemCallArchitectures=native
SystemCallFilter=~@clock @cpu-emulation @module @obsolete @raw-io @reboot @swap"
    else
        entferne "$BACKEND_DROPIN"
    fi

    schreibe "$BROKER_DROPIN" "# BSI M1 – geschrieben von deploy/security/haertung_installieren.sh
# (bei jedem Broker-Start). Nur, was keine Broker-Aufgabe einschraenkt.
[Service]
LockPersonality=yes
RestrictRealtime=yes
SystemCallArchitectures=native
SystemCallFilter=~@cpu-emulation @obsolete"
fi

# Rotation des Broker-Audits (BSI M2). NUR nach Alter: woechentlich drehen,
# nach 365 Tagen loeschen – "rotate" ist bewusst so hoch, dass die Stueckzahl
# nie vor dem Alter greift. delaycompress: die juengste Vorgaengerdatei bleibt
# lesbar (audit_tail liest sie mit, wenn die aktuelle Datei zu kurz ist).
schreibe "$LOGROTATE_DIR/jarvis-broker-audit" "# BSI M2 – geschrieben von deploy/security/haertung_installieren.sh
$AUDIT_DATEI {
    weekly
    maxage 365
    rotate 1000
    missingok
    notifempty
    compress
    delaycompress
    create 0600 root root
}"

# SSH nur per Schluessel (BSI M7). Die ERSTE Umstellung macht ein Mensch
# (ssh_haertung.sh --test / --anwenden, Aussperr-Gefahr); erst danach steht
# SSH_HAERTUNG=an in broker.conf, und jeder Broker-Start haelt den Drop-in auf
# dem Stand des Skripts. Ohne den Eintrag: nur ein Hinweis im Journal.
SSH_SKRIPT="$(dirname "${BASH_SOURCE[0]}")/ssh_haertung.sh"
if [ -f "$SSH_SKRIPT" ] && { [ -z "${JARVIS_HAERTUNG_TEST:-}" ] || [ -n "${JARVIS_SSH_TEST:-}" ]; }; then
    JARVIS_BROKER_CONF="$BROKER_CONF" bash "$SSH_SKRIPT" --erneuern || true
fi

# ── Dienstbenutzer ohne Systemprotokolle (BSI M8) ───────────────────────────
# jarvis stand in adm und systemd-journal (frueher von setup_broker.sh gesetzt)
# und las damit JEDES Systemprotokoll – fremde Dienste, Anmeldungen, sudo.
# Die Einsicht in die eigenen Dienste laeuft ueber die Broker-Op journal_lesen
# (backend/broker/journal.py). Eine Mitgliedschaft wirkt erst beim naechsten
# Prozessstart; laeuft das Backend noch MIT einer dieser Gruppen, wird es
# einmal nachgestartet (gleiches Muster wie beim Hauptschluessel unten).
# Notausgang wie die uebrige Haertung: HAERTUNG=aus laesst die Gruppen stehen.
M8_GRUPPEN="${JARVIS_M8_GRUPPEN:-adm systemd-journal}"
GPASSWD="${JARVIS_GPASSWD:-gpasswd}"
ID_BEFEHL="${JARVIS_ID:-id}"
m8_user="$(sed -n 's/^User=//p' "$UNIT_DIR/jarvis.service" 2>/dev/null | head -1)"
m8_nachstart=0
# Ein Testlauf fasst echte Gruppen NIE an – nur mit ausdruecklicher Attrappe.
m8_aktiv=1
if [ -n "${JARVIS_HAERTUNG_TEST:-}" ] && [ -z "${JARVIS_GPASSWD:-}" ]; then
    m8_aktiv=0
fi
if [ "$m8_aktiv" = "1" ] && [ "$modus" = "an" ] && [ -n "$m8_user" ] && [ "$m8_user" != "root" ]; then
    for grp in $M8_GRUPPEN; do
        if "$ID_BEFEHL" -nG "$m8_user" 2>/dev/null | tr ' ' '\n' | grep -qx "$grp"; then
            if "$GPASSWD" -d "$m8_user" "$grp" >/dev/null 2>&1; then
                echo "[Haertung] $m8_user aus Gruppe $grp entfernt (BSI M8)"
            else
                echo "[Haertung] $m8_user liess sich nicht aus $grp entfernen" >&2
            fi
        fi
        gid="$(${JARVIS_GETENT:-getent} group "$grp" 2>/dev/null | cut -d: -f3)"
        pid="$(${JARVIS_SYSTEMCTL:-systemctl} show -p MainPID --value jarvis.service 2>/dev/null)"
        if [ -n "$gid" ] && [ -n "$pid" ] && [ "$pid" != "0" ] \
                && grep -qE "^Groups:.*(^|[[:space:]])$gid([[:space:]]|$)" \
                   "${JARVIS_PROC_ROOT:-/proc}/$pid/status" 2>/dev/null; then
            m8_nachstart=1
        fi
    done
fi

if [ "$geaendert" = "1" ] && [ -z "${JARVIS_HAERTUNG_TEST:-}" ]; then
    systemctl daemon-reload
    echo "[Haertung] systemd neu geladen – wirksam ab dem naechsten Neustart von jarvis.service / jarvis-broker.service."
fi

# ── Backend ohne Hauptschluessel? Einmal nachstarten (BSI M5) ───────────────
# VORFALL ECHT 2026-10-05 22:53: beim Update starteten Broker und Backend
# GLEICHZEITIG. Der Broker schrieb 40-geheimnis.conf erst waehrend seines
# Starts – das Backend lief da schon, OHNE LoadCredential. Der Broker (root,
# liest die Datei direkt) hatte settings.json und .secret_key aber bereits
# verpackt: das Backend sah 12 Minuten lang nur verpackte LLM-Schluessel und
# Tokens, und jede Sitzung war ungueltig. Gegenmittel: laeuft jarvis.service,
# obwohl der Drop-in da ist, ohne Credential, wird er EINMAL neu gestartet –
# --no-block, weil er per After= auf diesen Broker wartet.
SYSTEMCTL="${JARVIS_SYSTEMCTL:-systemctl}"
CRED_DATEI="${JARVIS_CRED_ROOT:-/run/credentials}/jarvis.service/geheimnis"
nachgestartet=0
if [ -f "$GEHEIMNIS_DROPIN" ] && { [ -z "${JARVIS_HAERTUNG_TEST:-}" ] || [ -n "${JARVIS_SYSTEMCTL:-}" ]; }; then
    if "$SYSTEMCTL" is-active --quiet jarvis.service && [ ! -e "$CRED_DATEI" ]; then
        echo "[Geheimnis] jarvis.service laeuft OHNE Hauptschluessel (gestartet vor dem Drop-in) – wird neu gestartet." >&2
        "$SYSTEMCTL" try-restart --no-block jarvis.service || true
        m8_nachstart=0
        nachgestartet=1
    fi
fi
# Dasselbe fuer den TLS-Schluessel: ein Dienst, der vor dem Drop-in startete,
# haelt den Schluessel aus certs/ – den hat Schritt (3) oben gerade entfernt,
# ein spaeterer Neustart (Restart=on-failure) faende ihn nicht mehr.
CRED_TLS_DATEI="${JARVIS_CRED_ROOT:-/run/credentials}/jarvis.service/$CREDENTIAL_TLS"
if [ -f "$TLS_DROPIN" ] && [ "$nachgestartet" = "0" ] && { [ -z "${JARVIS_HAERTUNG_TEST:-}" ] || [ -n "${JARVIS_SYSTEMCTL:-}" ]; }; then
    if "$SYSTEMCTL" is-active --quiet jarvis.service && [ ! -e "$CRED_TLS_DATEI" ]; then
        echo "[TLS] jarvis.service laeuft OHNE verwahrten TLS-Schluessel (gestartet vor dem Drop-in) – wird neu gestartet." >&2
        "$SYSTEMCTL" try-restart --no-block jarvis.service || true
        m8_nachstart=0
    fi
fi
# BSI M8: Backend laeuft noch mit adm/systemd-journal -> einmal nachstarten.
if [ "$m8_nachstart" = "1" ] && { [ -z "${JARVIS_HAERTUNG_TEST:-}" ] || [ -n "${JARVIS_SYSTEMCTL:-}" ]; }; then
    echo "[Haertung] jarvis.service laeuft noch mit Gruppe adm/systemd-journal – wird neu gestartet (BSI M8)." >&2
    "$SYSTEMCTL" try-restart --no-block jarvis.service || true
fi
exit 0
