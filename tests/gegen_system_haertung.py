#!/usr/bin/env python3
"""Gegenprobe zu tests/test_system_haertung.py: beisst der Waechter?

Jede Probe sabotiert eine KOPIE von deploy/security/system_haertung.sh in
einem Wegwerf-Verzeichnis und laesst den Waechter gegen diese Kopie laufen
(JARVIS_SYSTEM_HAERTUNG_SKRIPT). Die Repo-Datei wird nie angefasst – ein
abgebrochener Lauf hinterlaesst also keinen Rueckstand im Arbeitsbaum.

Erwartet je Probe: Waechter Exit 1 (Befund). Exit 0 = Probe beisst NICHT,
Exit 2 = Waechter konnte nicht laufen (zaehlt ebenfalls nicht als Biss).
Vorab muss der Basislauf gegen die unveraenderte Kopie gruen sein.

BEWUSST NICHT sabotiert: "Testmodus ohne Wurzel erlaubt". Eine solche Kopie
wuerde im Testmodus auf das ECHTE / schreiben – eine Gegenprobe darf keinen
Zustand ausserhalb ihres Sandkastens herstellen.

Exit 0 = alle Proben beissen, 1 = mindestens eine stumm, 2 = konnte nicht laufen.
"""

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKRIPT = REPO / "deploy" / "security" / "system_haertung.sh"
AIDE_MODUL = REPO / "backend" / "aide_abgleich.py"
WAECHTER = REPO / "tests" / "test_system_haertung.py"

# (Name, alt, neu, erwartete Trefferzahl von 'alt')
PROBEN = [
    ("root fehlt in den Limits", "\nroot    hard    core    0'", "'", 1),
    ("ptrace_scope locker", "kernel.yama.ptrace_scope = 2", "kernel.yama.ptrace_scope = 0", 1),
    ("modules_disabled gesetzt", "dev.tty.ldisc_autoload = 0",
     "dev.tty.ldisc_autoload = 0\nkernel.modules_disabled = 1", 1),
    ("AIDE prueft die Netzfreigaben", "!/mnt\n", "", 1),
    ("AIDE nimmt den Code aus", "!/media\n", "!/media\n!/opt/jarvis\n", 1),
    ("AIDE haengt an SentinelOne-tracefs", "!/opt/sentinelone/mount\n", "", 1),
    ("root-cmd auch fuer Dienste", "-F auid>=1000 -F auid!=unset -k root-cmd",
     "-F auid>=1000 -k root-cmd", 2),
    ("Journalfrist weicht von der Protokollfrist ab", "JOURNAL_FRIST_TAGE=90\n", "JOURNAL_FRIST_TAGE=365\n", 1),
    ("Journaldatei laeuft einen Monat", "MaxFileSec=1week", "MaxFileSec=1month", 1),
    ("Journalfrist ohne Abschnitt", "[Journal]\n", "", 1),
    ("needrestart startet selbst neu", "'\"'\"'l'\"'\"'", "'\"'\"'a'\"'\"'", 1),
    ("Skript schreibt in apt", "etc/aide/aide.conf.d/95_jarvis_ausnahmen|0644|AIDE",
     "etc/aide/aide.conf.d/95_jarvis_ausnahmen|0644|AIDE\netc/apt/apt.conf.d/52haertung|0644|LIMITS", 1),
    # Anker 2026-11-20 nachgezogen: die Schranke nimmt seit d246ae87 die
    # Begruendung von visudo mit und benutzt seit aec7baaf+1 $VISUDO. Die alte
    # Zeile gab es nicht mehr - die Probe war stumm und haette es erst beim
    # naechsten Lauf dieses Harness gemeldet ("PROBE KAPUTT").
    ("sudoers ohne visudo-Pruefung",
     'if ! visudo_sagt="$(LC_ALL=C "$VISUDO" -cf "$tmp" 2>&1)"; then', "if false; then", 1),
    # Der Schalter fuer das Pruefwerkzeug darf nur im Testmodus wirken.
    ("JARVIS_VISUDO wirkt auch im Produktivlauf",
     'if [ -n "$TEST" ] && [ -n "${JARVIS_VISUDO:-}" ]; then',
     'if [ -n "${JARVIS_VISUDO:-}" ]; then', 1),
    ("schreibt immer (nicht idempotent)", 'echo "  unveraendert $ziel"\n        return 0', "true", 1),
    ("--pruefen schreibt", "        dateien pruefen\n", "        dateien anwenden\n", 1),
    ("Drop-in ohne LimitCORE=0", "LimitCORE=0'", "LimitCORE=infinity'", 1),
    ("Broker-Zaehler voll geprueft", "/var/lib/jarvis-broker/zaehler\\.json$ f VarFile\n", "", 1),
    ("sudo.log ohne Rotation", "etc/logrotate.d/sudo-haertung|0644|LOGROTATE\n", "", 1),
    ("sudo.log voll geprueft", "/var/log/sudo\\.log$ f Log\n", "", 1),
    ("auditd behaelt 5 x 8 MB", 'AUDITD_WERTE="max_log_file=50 num_logs=20"', 'AUDITD_WERTE=""', 1),
    ("AIDE nimmt ganz /var/log aus", "!/media\n", "!/media\n!/var/log\n", 1),
    ("Sandbox-Arbeitsverzeichnisse voll geprueft", "!/tmp\n", "", 1),
    # AIDE-Abgleich (24.11.2026)
    ("AIDE prueft /run", "!/run\n", "", 1),
    ("AIDE nimmt die ganze Broker-Quelle aus", "!/var/lib/jarvis-broker/quelle/\\.git\n",
     "!/var/lib/jarvis-broker/quelle\n", 1),
    ("AIDE nimmt SentinelOne ganz aus", "!/opt/sentinelone/crash_dumps\n", "!/opt/sentinelone\n", 1),
    ("cups-Protokoll voll geprueft", "/var/log/cups/[^/]+$ f LowLog+ANF+ARF\n", "", 1),
    ("Abgleich laeuft als _aide (ohne +)", "ExecStartPost=+/usr/bin/python3", "ExecStartPost=/usr/bin/python3", 1),
    ("Abgleich ersetzt die Pruefung", "ExecStartPost=+/usr/bin/python3 -I $AIDE_PROG --nach-pruefung",
     "ExecStart=\nExecStartPost=+/usr/bin/python3 -I $AIDE_PROG --nach-pruefung", 1),
    ("Drop-in ohne Programm-Schranke", '&& [ ! -f "$W$AIDE_PROG" ]; then', "&& false; then", 1),
    ("Freigabeliste als wechselnd gelockert", "/var/lib/jarvis-broker$ d VarDir\n",
     "/var/lib/jarvis-broker$ d VarDir\n/etc/jarvis/broker-policy\\.json$ f VarFile\n", 1),
    # B14
    ("jarvis-web mit faillock", "auth     required   pam_unix.so\n",
     "auth     requisite  pam_faillock.so preauth\nauth     required   pam_unix.so\n", 1),
    ("faillock nach 3 statt 5 Versuchen", 'FAILLOCK_ARGS="deny=5 ', 'FAILLOCK_ARGS="deny=3 ', 1),
    ("faillock sperrt auch root", 'fail_interval=900"', 'fail_interval=900 even_deny_root"', 1),
    ("Profile mit verschiedenen Werten", "pam_faillock.so authfail $FAILLOCK_ARGS",
     "pam_faillock.so authfail deny=10 unlock_time=900 fail_interval=900", 1),
    ("Profil ohne Zuruecksetzen (account)", "Account:\n\trequired\tpam_faillock.so", "Account:\n\trequired\tpam_permit.so", 1),
    ("pwquality minlen 8", "minlen = 14'", "minlen = 8'", 1),
    ("Paket libpam-pwquality fehlt", " lynis libpam-pwquality\"", " lynis\"", 1),
    ("Paket apt-listchanges fehlt (B2)", "needrestart apt-listchanges ", "needrestart ", 1),
    ("Schranke alter Code fehlt", 'if [ -f "$code" ] && ! grep -q', 'if false && ! grep -q', 1),
    ("--pruefen blind fuer preauth",
     "pam_faillock\\.so[[:space:]]+preauth' \"$d/common-auth\" 2>/dev/null \\\n        ||",
     "pam_faillock\\.so[[:space:]]+preauth' \"$d/common-auth\" 2>/dev/null \\\n        || true ||", 1),
    ("pam-auth-update bei jedem Lauf", '    if [ "$fehlt" -eq 0 ]; then', '    if false; then', 1),
    ("Testmodus ruft echtes pam-auth-update",
     '    if [ -n "$TEST" ] && [ -z "${JARVIS_PAM_AUTH_UPDATE:-}" ]; then', '    if false; then', 1),
    ("JARVIS_PAM_AUTH_UPDATE auch im Produktivlauf",
     'if [ -n "$TEST" ] && [ -n "${JARVIS_PAM_AUTH_UPDATE:-}" ]; then',
     'if [ -n "${JARVIS_PAM_AUTH_UPDATE:-}" ]; then', 1),
    # D8 IPv6
    ("IPv6: lo nicht ausgenommen", "\nnet.ipv6.conf.lo.disable_ipv6 = 0'", "'", 1),
    ("IPv6: lo-Zeile vor all",
     "net.ipv6.conf.all.disable_ipv6 = 1\nnet.ipv6.conf.default.disable_ipv6 = 1\nnet.ipv6.conf.lo.disable_ipv6 = 0'",
     "net.ipv6.conf.lo.disable_ipv6 = 0\nnet.ipv6.conf.all.disable_ipv6 = 1\nnet.ipv6.conf.default.disable_ipv6 = 1'", 1),
    ("IPv6: Schranke blind fuer globale Adresse", '-6 -o addr show scope global 2>/dev/null)" ]; then',
     '-6 -o addr show scope nirgends 2>/dev/null)" ]; then', 1),
    ("IPv6: Schranke blind fuer Standardroute", '-6 route show default 2>/dev/null)" ]; then',
     '-6 route show nichts 2>/dev/null)" ]; then', 1),
    ("IPv6: IPV6_ERLAUBT wirkungslos", '    if [ "$wert" = "ja" ]; then\n        echo "IPV6_ERLAUBT',
     '    if [ "$wert" = "nie" ]; then\n        echo "IPV6_ERLAUBT', 1),
    ("IPv6: Schranke umgangen (Datei immer)", 'if [ "$var" = "SYSCTL_IPV6" ] && [ -n "$IPV6_GRUND" ]; then',
     'if false; then', 1),
    ("IPv6: eigene Datei bleibt trotz Grund", '        rm -f "$ziel"\n        echo "  entfernt',
     '        true\n        echo "  entfernt', 1),
    ("IPv6: fremde Datei wird entfernt", '    elif [ "$(cat "$ziel")" = "$SYSCTL_IPV6" ]; then', '    elif true; then', 1),
    ("IPv6: Widerspruch nicht gezaehlt",
     '(IPv6 soll an bleiben: $IPV6_GRUND)"\n        abweichungen=$((abweichungen + 1))',
     '(IPv6 soll an bleiben: $IPV6_GRUND)"', 1),
    ("IPv6: lo wird abgeschaltet", '        case "$if" in all|default|lo) continue ;; esac',
     '        case "$if" in all|default) continue ;; esac', 1),
    ("IPv6: Laufzeitwert nicht gesetzt", '            if ipv6_aus "$if"; then', '            if true; then', 1),
    ("IPv6: --pruefen blind fuer Laufzeit", '    ipv6_system pruefen\n', '', 1),
    ("IPv6: NM-Profil nicht angepasst",
     '            if "$NMCLI" connection modify "$con" ipv6.method disabled; then', '            if true; then', 1),
    ("IPv6: NM auch fuer extern verbundene",
     '"$NMCLI" -g GENERAL.STATE device show "$if" 2>/dev/null | head -1)" = "100 (connected)" ]',
     '"$NMCLI" -g GENERAL.STATE device show "$if" 2>/dev/null | head -1)" != "" ]', 1),
    ("IPv6: NM baut Verbindung neu auf",
     '                echo "  gesetzt      NetworkManager',
     '                "$NMCLI" device reapply "$if"\n                echo "  gesetzt      NetworkManager', 1),
    ("JARVIS_IP auch im Produktivlauf", 'if [ -n "$TEST" ] && [ -n "${JARVIS_IP:-}" ]; then',
     'if [ -n "${JARVIS_IP:-}" ]; then', 1),
    ("JARVIS_IPV6_CONF auch im Produktivlauf", 'if [ -n "$TEST" ]; then\n    IPV6_CONF=',
     'if true; then\n    IPV6_CONF=', 1),
    ("Testmodus liest das echte /proc", '    IPV6_CONF="${JARVIS_IPV6_CONF:-}"',
     '    IPV6_CONF="${JARVIS_IPV6_CONF:-/proc/sys/net/ipv6/conf}"', 1),
    # D5 kein Swap
    ("Swap: Broker ohne MemorySwapMax", "etc/systemd/system/jarvis-broker.service.d/75-swap.conf|0644|SWAP_DROPIN\n",
     "", 1),
    ("Swap: MemorySwapMax begrenzt statt 0", "\nMemorySwapMax=0'", "\nMemorySwapMax=512M'", 1),
    ("Swap: fstab ohne Marke auskommentiert",
     """awk -v m="$SWAP_MARKE" '!/^[[:space:]]*#/ && $3 == "swap" {print m $0; next} {print}'""",
     """awk '!/^[[:space:]]*#/ && $3 == "swap" {print "# " $0; next} {print}'""", 1),
    ("Swap: fstab-Zeilen geloescht statt auskommentiert",
     """{print m $0; next} {print}'""", """{next} {print}'""", 1),
    ("Swap: Rechte der fstab nicht uebernommen", '    chmod --reference="$FSTAB" "$tmp"\n', "", 1),
    ("Swap: SWAP_ERLAUBT wirkungslos", '[ "$wert" = "ja" ] && echo "SWAP_ERLAUBT', '[ "$wert" = "nie" ] && echo "SWAP_ERLAUBT', 1),
    ("Swap: Zuruecknehmen trifft jede Kommentarzeile",
     '''fstab_schreiben "$(sed "s/^$SWAP_MARKE//" "$FSTAB")"''',
     '''fstab_schreiben "$(sed -E "s/^# ?//; s/^haertung-D5# //" "$FSTAB")"''', 1),
    ("Swap: --pruefen blind fuer die fstab", "    swap_fstab pruefen\n", "", 1),
    ("Swap: --pruefen blind fuer den laufenden Swap", "    swap_system pruefen\n", "", 1),
    ("Swap: keine Speicher-Schranke vor swapoff",
     '[ $((verfuegbar - belegt)) -lt "$SWAP_RESERVE_KB" ]', '[ "$verfuegbar" -lt 0 ]', 1),
    ("Swap: Schranke ohne belegten Swap", '[ $((verfuegbar - belegt)) -lt', '[ $((verfuegbar)) -lt', 1),
    ("Swap: unbekanntes MemAvailable gilt als genug", '    if [ -z "$verfuegbar" ] || [ $((verfuegbar',
     '    if [ $((${verfuegbar:-99999999}', 1),
    ("Swap: swapoff trotz SWAP_ERLAUBT", '    [ -n "$SWAP_GRUND" ] && return 0\n    [ -n "$PROC_SWAPS" ]',
     '    [ -n "$PROC_SWAPS" ]', 1),
    ("Swap: swapoff schon beim Pruefen",
     '            echo "  SWAP an     $g"\n', '            echo "  SWAP an     $g"\n            "$SWAPOFF" "$g"\n', 1),
    ("JARVIS_PROC_SWAPS auch im Produktivlauf", 'if [ -n "$TEST" ]; then\n    PROC_SWAPS=',
     'if true; then\n    PROC_SWAPS=', 1),
    ("Testmodus liest das echte /proc/swaps", '    PROC_SWAPS="${JARVIS_PROC_SWAPS:-}"',
     '    PROC_SWAPS="${JARVIS_PROC_SWAPS:-/proc/swaps}"', 1),
    # E2 /dev/shm ohne Ausfuehrung
    ("shm: fstab-Zeile ohne noexec", 'SHM_ZEILE="tmpfs /dev/shm tmpfs defaults,nosuid,nodev,noexec 0 0"',
     'SHM_ZEILE="tmpfs /dev/shm tmpfs defaults,nosuid,nodev 0 0"', 1),
    ("shm: remount ohne noexec", '"$MOUNT" -o remount,nosuid,nodev,noexec /dev/shm', '"$MOUNT" -o remount,nosuid,nodev /dev/shm', 1),
    ("shm: fremde Zeile wird ueberschrieben", '    if [ -z "$opts" ]; then\n        if [ "$aktion" = "pruefen" ]; then\n            echo "  FEHLT       $FSTAB: /dev/shm',
     '    if true; then\n        if [ "$aktion" = "pruefen" ]; then\n            echo "  FEHLT       $FSTAB: /dev/shm', 1),
    ("shm: fremde Zeile ohne noexec nicht gemeldet", 'for o in nosuid nodev noexec; do', 'for o in nosuid nodev; do', 1),
    ("shm: --pruefen blind fuer fstab", "    shm_fstab pruefen\n", "", 1),
    ("shm: --pruefen blind fuer Laufzeit", "    shm_system pruefen\n", "", 1),
    ("shm: kein remount", '    shm_system anwenden\n        return 0', '        return 0', 1),
    ("shm: remount auch bei schon noexec", '    case ",$opts," in *",noexec,"*) return 0 ;; esac\n', "", 1),
    # D3 (Punkt 96) /etc/jarvis
    ("konf: Modus vor der Gruppe", 'elif chown "${soll%% *}" "$KONF_ORDNER" && chmod 0750 "$KONF_ORDNER"; then',
     'elif chmod 0750 "$KONF_ORDNER" && chown "${soll%% *}" "$KONF_ORDNER"; then', 1),
    ("konf: Ordner bleibt fuer alle lesbar", '&& chmod 0750 "$KONF_ORDNER"; then', '&& chmod 0755 "$KONF_ORDNER"; then', 1),
    ("konf: --pruefen blind", "    konf_rechte pruefen\n", "", 1),
    ("konf: --anwenden ohne Wirkung", "    konf_rechte anwenden\n", "", 1),
    ("konf: Gruppe zaehlt nicht", '    [ "$ist" = "$soll" ] && return 0\n', '    [ "${ist##* }" = "${soll##* }" ] && return 0\n', 1),
    ("konf: Verweis wird verfolgt", '&& [ ! -L "$KONF_ORDNER" ] || return 0', '|| return 0', 1),
    # B8 Hinweis an der Konsole, F2 Dienste ohne Geraet
    ("Hinweis: /etc/issue fehlt in den Zielen", "etc/issue|0644|ISSUE\n", "", 1),
    ("Hinweis: /etc/issue.net fehlt in den Zielen", "etc/issue.net|0644|ISSUE\n", "", 1),
    ("Hinweis verraet die Debian-Fassung", "ISSUE='Zugang nur", "ISSUE='Debian GNU/Linux 13 Zugang nur", 1),
    ("Dienste: --pruefen blind", "    dienste_ohne_geraet pruefen\n", "", 1),
    ("Dienste: --anwenden ohne Wirkung", "    dienste_ohne_geraet anwenden\n", "", 1),
    ("Dienste: WLAN zaehlt nicht", 'for g in "$s"/class/ieee80211/*; do', 'for g in "$s"/class/keins/*; do', 1),
    ("Dienste: Bluetooth zaehlt nicht", 'for g in "$s"/class/bluetooth/*; do', 'for g in "$s"/class/keins/*; do', 1),
    ("Dienste: 802.1X (NetworkManager) zaehlt nicht", "'^[[:space:]]*\\[802-1x\\]'", "'^KEINS$'", 1),
    ("Dienste: 802.1X nur unter /etc", ' \\\n                    "$W/run/NetworkManager/system-connections"', "", 1),
    ("Dienste: 802.1X (ifupdown) zaehlt nicht", "'^[[:space:]]*wpa-'", "'^KEINS$'", 1),
    ("Dienste: 802.1X nicht in interfaces.d", ' "$W/etc/network/interfaces.d"; then', "; then", 1),
    ("Dienste: wwan-Klasse zaehlt nicht", '"$s"/class/wwan/* ', "", 1),
    ("Dienste: wwan-Schnittstelle zaehlt nicht", '"$s"/class/net/wwan* ', "", 1),
    ("Dienste: ttyUSB zaehlt nicht", '"$s"/class/tty/ttyUSB* ', "", 1),
    ("Dienste: ttyACM zaehlt nicht", ' "$s"/class/tty/ttyACM*; do', "; do", 1),
    ("Dienste: Wechsellaufwerk zaehlt nicht", '2>/dev/null)" = "1" ] && { g=', '2>/dev/null)" = "9" ] && { g=', 1),
    ("Dienste: jede Platte gilt als Wechsellaufwerk", '2>/dev/null)" = "1" ] && { g=', '2>/dev/null)" != "" ] && { g=', 1),
    ("Dienste: ohne /sys wird maskiert", ' && [ -d "$SYS_GERAETE/class" ] && [ -d "$SYS_GERAETE/block" ] || return 0',
     " || return 0", 1),
    ("Dienste: nicht installierte gemeldet", '        [ -e "$W/usr/lib/systemd/system/$u.service" ] || continue\n', "", 1),
    ("Dienste: schon beim Pruefen maskiert", '            echo "  UNNOETIG    $u.service',
     '            "$SYSTEMCTL" mask --now "$u.service"; echo "  UNNOETIG    $u.service', 1),
    ("Dienste: nicht idempotent", '        [ "$maske" = "/dev/null" ] && continue\n', "", 1),
    ("Dienste: Fehlschlag als Erfolg", 'if "$SYSTEMCTL" mask --now "$u.service" >/dev/null 2>&1; then',
     '"$SYSTEMCTL" mask --now "$u.service" >/dev/null 2>&1; if true; then', 1),
    ("JARVIS_SYSTEMCTL auch im Produktivlauf", 'if [ -n "$TEST" ]; then\n    SYS_GERAETE=',
     'if true; then\n    SYS_GERAETE=', 1),
    ("JARVIS_MOUNT auch im Produktivlauf", 'if [ -n "$TEST" ]; then\n    MOUNT=', 'if true; then\n    MOUNT=', 1),
    # ── Haertungsliste 226: Lesezugriffe von Personen auf die Daten ──
    ("226: Lesen in data nur fuer b32", "-a always,exit -F arch=b64 -F dir=/opt/jarvis/data", "-a always,exit -F arch=b32 -F dir=/opt/jarvis/data", 1),
    ("226: Lesen auch ohne Person (auid unset)", "-F perm=r -F auid>=1000 -F auid!=unset -k daten-lesen",
     "-F perm=r -F auid>=1000 -k daten-lesen", 4),
    ("226: Schreiben statt Lesen", "-F dir=/opt/jarvis/data -F perm=r ", "-F dir=/opt/jarvis/data -F perm=w ", 2),
    ("226: Schluessel-Ordner nur beim Schreiben", "-w /srv/jarvis/schluessel/ -p rwa -k geheimnis",
     "-w /srv/jarvis/schluessel/ -p wa -k geheimnis", 1),
    ("226: Datendisk-Regeln ohne Datendisk", '        if [ "$var" = "AUDIT_DATENDISK" ] && ! datendisk_da; then\n            continue\n        fi\n', "", 1),
    ("226: Datendisk am Ordner erkannt", 'label="$(findmnt -no LABEL /srv/jarvis 2>/dev/null | head -1)"',
     'label="$( [ -d /srv/jarvis ] && echo jarvis-daten)"', 1),
    ("226: Datendisk-Regeln nicht geladen", '*" AUDIT "*|*" AUDIT_DATENDISK "*) augenrules', '*" AUDIT "*) augenrules', 1),
    # ── Haertungsliste 92: apt ohne Empfehlungen ──
    ("92: Empfehlungen an", 'APT::Install-Recommends "0";', 'APT::Install-Recommends "1";', 1),
    ("92: Vorschlaege fehlen", 'APT::Install-Recommends "0";\nAPT::Install-Suggests "0";\'', 'APT::Install-Recommends "0";\'', 1),
    ("92: Aktualisierung in derselben Datei", 'APT::Install-Suggests "0";\'', 'APT::Install-Suggests "0";\nAPT::Periodic::Unattended-Upgrade "0";\'', 1),
    # ── Review 2026-12-20: Shell und aide_abgleich.aktiv() lesen AIDE_PRUEFUNG gleich ──
    # Proben mit fuenftem Feld "py" sabotieren eine Kopie von backend/aide_abgleich.py
    # (der Waechter laedt sie ueber JARVIS_AIDE_ABGLEICH_MODUL), das Skript bleibt.
    ("AIDE-Lesart Shell: alte Fassung",
     "    LC_ALL=C grep -a -E '^[[:blank:]]*AIDE_PRUEFUNG[[:blank:]]*=' \"$BROKER_CONF\" 2>/dev/null \\\n"
     "        | tail -n 1 | LC_ALL=C sed 's/\\r$//' \\\n"
     "        | LC_ALL=C grep -q -a -x -E '[[:blank:]]*AIDE_PRUEFUNG[[:blank:]]*=[[:blank:]]*(aus|\"aus\")[[:blank:]]*'\n",
     "    local wert\n"
     "    wert=\"$(sed -n 's/^[[:space:]]*AIDE_PRUEFUNG[[:space:]]*=[[:space:]]*//p' \"$BROKER_CONF\" 2>/dev/null \\\n"
     "            | tail -1 | tr -d '\"'\"'\" | tr -d '[:space:]')\"\n"
     "    [ \"$wert\" = \"aus\" ]\n", 1),
    ("AIDE-Lesart Shell: Eigentuemer egal", '    [ "$(stat -c %u "$BROKER_CONF" 2>/dev/null)" = "$eigner" ] || return 1\n', "", 1),
    ("AIDE-Lesart Shell: Rechte egal", "    [ $(( 8#$modus & 8#022 )) -eq 0 ] || return 1\n", "", 1),
    ("AIDE-Lesart Shell: Verweis zaehlt",
     '    [ -f "$BROKER_CONF" ] && [ ! -L "$BROKER_CONF" ] || return 1\n'
     '    [ "$(stat -c %u "$BROKER_CONF" 2>/dev/null)" = "$eigner" ] || return 1\n'
     '    modus="$(stat -c %a "$BROKER_CONF" 2>/dev/null)" || return 1\n',
     '    [ -f "$BROKER_CONF" ] || return 1\n'
     '    [ "$(stat -L -c %u "$BROKER_CONF" 2>/dev/null)" = "$eigner" ] || return 1\n'
     '    modus="$(stat -L -c %a "$BROKER_CONF" 2>/dev/null)" || return 1\n', 1),
    ("AIDE-Lesart Shell: CR bleibt", "        | tail -n 1 | LC_ALL=C sed 's/\\r$//' \\\n", "        | tail -n 1 \\\n", 1),
    ("AIDE-Lesart Shell: erste statt letzte Zeile", "        | tail -n 1 | LC_ALL=C sed", "        | head -n 1 | LC_ALL=C sed", 1),
    ("AIDE-Lesart Shell: Grossschreibung gilt", '=[[:blank:]]*(aus|"aus")[[:blank:]]*', '=[[:blank:]]*(aus|"aus"|AUS)[[:blank:]]*', 1),
    ("AIDE-Lesart Py: alte Fassung",
     '    letzte = None\n    for zeile in b"".join(teile).decode("latin-1").split("\\n"):\n'
     '        if _AIDE_SCHLUESSEL.match(zeile):\n            letzte = zeile\n    if letzte is None:\n        return True\n'
     '    if letzte.endswith("\\r"):\n        letzte = letzte[:-1]\n    return _AIDE_AUS.fullmatch(letzte) is None\n',
     '    wert = ""\n    for zeile in b"".join(teile).decode("utf-8", "replace").splitlines():\n'
     "        m = re.fullmatch(r'\\s*AIDE_PRUEFUNG\\s*=\\s*\"?(an|aus)\"?\\s*', zeile)\n"
     '        if m:\n            wert = m.group(1)\n    return wert != "aus"\n', 1, "py"),
    ("AIDE-Lesart Py: letzte gueltige statt letzte Zeile", "        if _AIDE_SCHLUESSEL.match(zeile):\n",
     "        if _AIDE_AUS.fullmatch(zeile.rstrip('\\r')) or re.fullmatch(r'[ \\t]*AIDE_PRUEFUNG[ \\t]*=[ \\t]*(?:an|\"an\")[ \\t]*', zeile.rstrip('\\r')):\n",
     1, "py"),
    ("AIDE-Lesart Py: CR bleibt", '    if letzte.endswith("\\r"):\n        letzte = letzte[:-1]\n', "", 1, "py"),
    ("AIDE-Lesart Py: Rechte egal", " or st.st_uid != eigner or st.st_mode & 0o022:", " or st.st_uid != eigner:", 1, "py"),
    ("AIDE-Lesart Py: Verweis zaehlt", "os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC",
     "os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC", 1, "py"),
    ("AIDE-Lesart Py: Pipe blockiert", "os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC",
     "os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC", 1, "py"),
    ("AIDE-Lesart Py: jeder Leerraum", "_AIDE_AUS = re.compile(r'[ \\t]*AIDE_PRUEFUNG[ \\t]*=[ \\t]*(?:aus|\"aus\")[ \\t]*')",
     "_AIDE_AUS = re.compile(r'\\s*AIDE_PRUEFUNG\\s*=\\s*(?:aus|\"aus\")\\s*')", 1, "py"),
]


def waechter(skript, aide_modul=None):
    env = dict(os.environ, JARVIS_SYSTEM_HAERTUNG_SKRIPT=str(skript))
    if aide_modul:
        env["JARVIS_AIDE_ABGLEICH_MODUL"] = str(aide_modul)
    p = subprocess.run([sys.executable, str(WAECHTER)], env=env,
                       capture_output=True, text=True, timeout=180)
    fails = sum(1 for z in p.stdout.splitlines() if z.startswith("  FAIL"))
    return p.returncode, fails


def main():
    if not SKRIPT.is_file() or not WAECHTER.is_file():
        print("ABBRUCH: Skript oder Waechter fehlt")
        return 2
    original = SKRIPT.read_text(encoding="utf-8")
    tmp = Path(tempfile.mkdtemp(prefix="gegen_sys_haertung_"))
    try:
        basis = tmp / "basis.sh"
        basis.write_text(original, encoding="utf-8")
        rc, f = waechter(basis)
        if rc != 0:
            print("ABBRUCH: Basislauf nicht gruen (Exit %d, %d FAIL) – keine Probe deutbar" % (rc, f))
            return 2
        print("Basislauf gruen")
        stumm = 0
        # GEGEN_SYS_NUR=<Praefix>: nur Proben, deren Name so beginnt (Teillauf beim Bauen)
        nur = os.environ.get("GEGEN_SYS_NUR", "")
        proben = [p_ for p_ in PROBEN if p_[0].startswith(nur)]
        for probe in proben:
            name, alt, neu, n = probe[:4]
            py = len(probe) > 4 and probe[4] == "py"
            quelle = AIDE_MODUL.read_text(encoding="utf-8") if py else original
            treffer = quelle.count(alt)
            if treffer != n:
                print("  PROBE KAPUTT  %-38s Anker %d statt %d Treffer" % (name, treffer, n))
                stumm += 1
                continue
            kopie = tmp / ("probe_aide.py" if py else "probe.sh")
            kopie.write_text(quelle.replace(alt, neu), encoding="utf-8")
            rc, f = waechter(basis, kopie) if py else waechter(kopie)
            if rc == 1 and f > 0:
                print("  beisst        %-38s %d FAIL" % (name, f))
            else:
                print("  STUMM         %-38s Exit %d, %d FAIL" % (name, rc, f))
                stumm += 1
        print("ERGEBNIS: %d von %d Proben beissen" % (len(proben) - stumm, len(proben)))
        return 0 if stumm == 0 else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
