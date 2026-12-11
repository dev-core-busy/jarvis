#!/bin/bash
# DEV auf origin/master zuruecksetzen - ABER NIE ueber fremde Arbeit hinweg.
#
# ⚠ WARUM ES DIESES SKRIPT GIBT (Vorfall 2026-10-11). Der letzte Schritt von
# `c+p` ist auf DEV `git fetch` + `git reset --hard origin/master`. CLAUDE.md
# sagt dazu "vorher die abweichenden Dateien in ein tar sichern" - ich habe
# bei einem von fuenf Resets nur die ANZAHL ausgegeben und im selben Skript
# resettet. Auf DEV lagen fuenf per scp deployte Dateien eines parallelen
# Arbeitsstands (knowledge.js, vision.js, settings.html, wissen.html,
# vision_engine.py); der Reset hat sie ueberschrieben. Rekonstruierbar waren
# sie nur, weil dieselben Dateien im Arbeitsbaum noch lagen - das war Glueck,
# keine Vorsorge.
#
# Dass vier Resets davor "0 Abweichungen" zeigten, war genau das Problem: eine
# Regel, die meist nicht greift, wird nachlaessig behandelt. Deshalb entscheidet
# das jetzt nicht mehr ein Mensch im Augenblick, sondern dieses Skript:
#   · Abweichungen? -> SICHERN, BENENNEN, ABBRECHEN (Exit 3). Keine Aktion.
#   · Erst ein ausdrueckliches --uebernehmen setzt zurueck.
# Die Dateien werden NAMENTLICH ausgegeben, nicht gezaehlt: eine Zahl sagt
# nicht, was man verliert.
#
# ⚠ JEDER git-Aufruf laeuft als DIENSTBENUTZER. Auch lesende Aufrufe schreiben
# (`git status` aktualisiert .git/index); als root ausgefuehrt gehoert der Index
# danach root, und der naechste Abruf des Dienstes scheitert mit
# "Unzureichende Berechtigung ... .git/objects" (Register, am 2026-10-11 mit 45
# root-eigenen Objekten wiedergefunden).
#
# Aufruf (als root auf DEV) ueber die feste Kopie /usr/local/sbin/jarvis-dev-reset
# (einmalig: install -o root -g root -m 0755 deploy/dev_reset.sh <dort>):
#   jarvis-dev-reset --pruefen           nur melden, nie aendern
#   jarvis-dev-reset                     sichern; bei Abweichungen abbrechen
#   jarvis-dev-reset --uebernehmen       sichern UND zuruecksetzen
#   jarvis-dev-reset --uebernehmen --wiederherstellen
#                                        sichern, zuruecksetzen, Arbeitsstand
#                                        wieder drueberlegen (md5-belegt)
#   jarvis-dev-reset --wiederherstellen [--kein-neustart]
#                                        nur die neueste Sicherung zurueckholen
#   zusaetzlich: --dir <pfad> (Vorgabe /opt/jarvis), --dienst <name>,
#                --broker <name> (Vorgabe jarvis-broker.service, "" = keiner),
#                --kein-neustart (weder Broker noch Dienst)
# Exit: 0 = zurueckgesetzt (oder nichts zu tun) · 2 = falscher Aufruf/Umgebung
#       3 = Abweichungen vorhanden, NICHT zurueckgesetzt · 1 = Fehler
#
# ⚠ SICHERUNGEN RAEUMT DAS SKRIPT SELBST AUF (seit 2026-11-30). Bis dahin legte
# jedes --uebernehmen ein Archiv lose in /root ab und loeschte nie eines: auf DEV
# lagen 337 Stueck (218 MB, seit 12.10.), gefunden nur durch Zufall. Im
# Regelfall von c+p waren sie wertlos – per scp ausgerollt, dann committet: die
# Abweichungen auf DEV SIND der neue Commit (von Hand nachgeprueft: 7.325 von
# 7.762 Dateien byte-gleich, der Rest Zwischenstaende). Jetzt:
#   · Ablage in einem eigenen Ordner ($ABLAGE, 0700), nicht lose in /root;
#   · nach dem Reset: steht JEDE gesicherte Datei byte-gleich im neuen HEAD,
#     ist die Sicherung entbehrlich und wird entfernt (benannt, mit Commit);
#     weicht auch nur eine ab, bleibt sie, und die Dateien werden GENANNT;
#   · Frist: Sicherungen, die aelter sind als $FRIST_TAGE Tage, entfallen bei
#     jedem Lauf (ausser --pruefen, das verspricht "nichts aendern");
#   · jeder Lauf nennt den Bestand – sehen statt stolpern.

set -u

DIR="/opt/jarvis"
DIENST="jarvis.service"
MODUS="sichern"          # sichern | pruefen | uebernehmen
NEUSTART=1
WIEDERHER=0
SICHERUNG=""        # von --uebernehmen gesetzt; sonst die neueste
# Der Root-Broker hat eine EIGENE Code-Kopie und zieht beim Start die signierte
# Quelle fuer den AIDE-Abgleich nach (broker_installieren.sh, Modus 'lokal').
# Bis 2026-11-25 startete dieses Skript nur den Dienst neu: nach jedem c+p lief
# der Broker mit altem Code weiter, und die Quelle stand auf dem VORIGEN Commit
# – die naechtliche Integritaetspruefung haette jede Datei des neuen Commits als
# "nicht erklaert" gemeldet (gesehen nach 46d0d36a: 34 Dateien).
BROKER="jarvis-broker.service"
# Ueberschreibbar wie im Installer (Sandkasten-Probe); Vorgaben = DEV
QUELLE_DIR="${JARVIS_BROKER_CACHE:-/var/lib/jarvis-broker/quelle}"
BROKER_SOCK="${JARVIS_BROKER_SOCK:-/run/jarvis-broker.sock}"
INSTALLIERT="/usr/local/sbin/jarvis-dev-reset"   # feste, root-eigene Kopie
# Ablage der Sicherungen (ueberschreibbar fuer die Sandkasten-Probe) und Frist.
# Nicht /tmp: das wird geleert, und eine Sicherung soll den Neustart ueberleben.
ABLAGE="${JARVIS_DEV_RESET_ABLAGE:-/root/jarvis-dev-reset}"
FRIST_TAGE=30

meldung() { echo "[DEV-Reset] $*"; }
fehler()  { echo "[DEV-Reset] FEHLER: $*" >&2; exit 1; }

# Nur Archive mit dem Namensmuster DIESES Skripts – eine fremde Datei in der
# Ablage wird nie geloescht.
sicherungen() {
    find "$ABLAGE" -maxdepth 1 -type f \( -name 'abweichungen-*.tgz' -o -name 'vor-wiederherstellen-*.tgz' \) "$@" 2>/dev/null
}
bestand() {
    local n aelteste
    n=$(sicherungen | grep -c . || true)
    if [ "$n" -gt 0 ]; then
        aelteste="$(sicherungen -printf '%T@ %TY-%Tm-%Td\n' | sort -n | head -1 | cut -d' ' -f2)"
        meldung "Sicherungen in $ABLAGE: $n (aelteste vom $aelteste, entfallen nach $FRIST_TAGE Tagen)"
    else
        meldung "Sicherungen in $ABLAGE: keine"
    fi
}
# Frist: aelter als FRIST_TAGE Tage -> weg, jede Datei benannt.
frist_aufraeumen() {
    local f
    while IFS= read -r f; do
        [ -n "$f" ] || continue
        rm -f -- "$f" && meldung "Frist abgelaufen ($FRIST_TAGE Tage), entfernt: $f"
    done < <(sicherungen -mmin +$((FRIST_TAGE * 24 * 60)))
}

while [ $# -gt 0 ]; do
    case "$1" in
        --pruefen)       MODUS="pruefen"; shift ;;
        --uebernehmen)   MODUS="uebernehmen"; shift ;;
        --dir)           DIR="${2:-}"; shift 2 ;;
        --dienst)        DIENST="${2:-}"; shift 2 ;;
        --broker)        BROKER="${2-}"; shift 2 ;;
        --kein-neustart) NEUSTART=0; shift ;;
        --wiederherstellen) WIEDERHER=1; shift ;;
        *) echo "Unbekanntes Argument: $1" >&2; exit 2 ;;
    esac
done
[ "$(id -u)" = "0" ] || { echo "Nur als root." >&2; exit 2; }

# ⚠ Als root ausgefuehrt darf dieses Skript nicht aus einem Ort kommen, den ein
# anderer aendern kann - sonst ist es selbst der Weg zu root (Befund K1).
# Genau das ist hier naheliegend: die Datei liegt im Repo unter
# deploy/dev_reset.sh, und /opt/jarvis gehoert dem DIENSTBENUTZER. Wer sie von
# dort als root startet, laesst root ausfuehren, was `jarvis` hineinschreibt.
# Dieselbe Schranke wie in deploy/security/deploy_key_einrichten.sh.
SELF="$(readlink -f "$0")"
for p in "$SELF" "$(dirname "$SELF")"; do
    if [ "$(stat -c '%u' "$p")" != "0" ] || [ $(( 0$(stat -c '%a' "$p") & 022 )) -ne 0 ]; then
        echo "[DEV-Reset] FEHLER: $p gehoert nicht root oder ist fremd beschreibbar." >&2
        echo "            Einmalig (nach Durchsicht) fest installieren:" >&2
        echo "              install -o root -g root -m 0755 $SELF $INSTALLIERT" >&2
        echo "              $INSTALLIERT $*" >&2
        exit 2
    fi
done
[[ "$DIR" =~ ^/[A-Za-z0-9._/-]+$ ]] || { echo "--dir ungueltig" >&2; exit 2; }
[[ "$ABLAGE" =~ ^/[A-Za-z0-9._/-]+$ ]] || { echo "Ablage ungueltig" >&2; exit 2; }
[ -d "$DIR/.git" ] || { echo "$DIR ist kein git-Arbeitsbaum" >&2; exit 2; }

# ⚠ DIE INSTALLIERTE FASSUNG WIRD NIE AUTOMATISCH AUS DEM REPO ERNEUERT: das
# hiesse wieder, dass root ausfuehrt, was der Dienstbenutzer hineinschreibt
# (die Schranke oben). Weicht die Repo-Fassung ab, wird das LAUT gemeldet, mit
# Diff und Befehl - erneuern ist eine Entscheidung nach Durchsicht. Weiter
# gearbeitet wird trotzdem: auch eine aeltere Fassung bricht bei Abweichungen
# ab, sie ist nicht gefaehrlich, nur nicht die neueste.
REPO_FASSUNG="$DIR/deploy/dev_reset.sh"
if [ -f "$REPO_FASSUNG" ] && ! cmp -s "$SELF" "$REPO_FASSUNG"; then
    echo "[DEV-Reset] ⚠ $REPO_FASSUNG weicht von der laufenden Fassung ($SELF) ab:" >&2
    diff -u "$SELF" "$REPO_FASSUNG" | head -40 | sed 's/^/            /' >&2
    echo "            Nach Durchsicht erneuern:" >&2
    echo "              install -o root -g root -m 0755 $REPO_FASSUNG $INSTALLIERT" >&2
fi

# Dienstbenutzer = Eigentuemer des Arbeitsbaums. NICHT geraten: ein falscher
# Benutzer hinterlaesst genau die Eigentuemer-Schaeden, die oben stehen.
NUTZER="$(stat -c %U "$DIR")"
id "$NUTZER" >/dev/null 2>&1 || { echo "Eigentuemer '$NUTZER' von $DIR ist kein Konto" >&2; exit 2; }
g() { runuser -u "$NUTZER" -- git -C "$DIR" "$@"; }

meldung "Arbeitsbaum $DIR, Dienstbenutzer $NUTZER"
[ "$MODUS" = "pruefen" ] || frist_aufraeumen
VORHER="$(g rev-parse --short HEAD)" || fehler "HEAD nicht lesbar"
meldung "HEAD vorher: $VORHER"

# ── Abweichungen feststellen ──────────────────────────────────────────────
# --ignored bewusst NICHT: erzeugte Dateien (__pycache__, node_modules) sind
# kein Arbeitsstand. Verfolgte Aenderungen und unverfolgte Dateien sind es.
ABW="$(g status --porcelain)" || fehler "git status fehlgeschlagen"
ANZ=$(printf '%s' "$ABW" | grep -c . || true)

# ⚠ --wiederherstellen OHNE --uebernehmen ist ein EIGENER Vorgang, kein Reset.
# Die Schranke unten fragt "darf ich verfolgte Aenderungen wegwerfen?" - das
# ist hier die falsche Frage, denn es wird nichts zurueckgesetzt, sondern eine
# Sicherung zurueckgeholt. Beim Bau lief dieser Fall in die Schranke und endete
# mit Exit 3 und der Meldung "es wird nichts zurueckgesetzt" - richtig und
# irrefuehrend, weil niemand einen Reset verlangt hatte (gemessen 2026-10-12,
# zwei meiner eigenen Proben waren dadurch wertlos).
if [ "$WIEDERHER" = "1" ] && [ "$MODUS" != "uebernehmen" ]; then
    NUR_WIEDERHER=1
    meldung "nur Wiederherstellen - kein fetch, kein reset."
else
    NUR_WIEDERHER=0
fi

if [ "$NUR_WIEDERHER" = "0" ] && [ "$ANZ" -gt 0 ]; then
    # ⚠ NUR VERFOLGTE AENDERUNGEN GEHEN BEIM RESET VERLOREN. `git reset --hard`
    # laesst unverfolgte Dateien stehen (im Sandkasten am 2026-10-11 gemessen:
    # wip.txt ueberlebte). Beides in einen Topf zu werfen waere eine
    # Falschaussage im Warntext - und ein Warntext, der uebertreibt, wird
    # beim dritten Mal ueberlesen.
    VERLUST="$(printf '%s\n' "$ABW" | grep -v '^??' || true)"
    BLEIBT="$(printf '%s\n' "$ABW" | grep '^??' || true)"
    N_VERLUST=$(printf '%s' "$VERLUST" | grep -c . || true)
    N_BLEIBT=$(printf '%s' "$BLEIBT" | grep -c . || true)

    meldung "$ANZ Abweichung(en) gefunden – NAMENTLICH:"
    if [ "$N_VERLUST" -gt 0 ]; then
        meldung "  $N_VERLUST verfolgte Aenderung(en) – DIESE gehen beim Reset verloren:"
        printf '%s\n' "$VERLUST" | sed 's/^/      /'
    fi
    if [ "$N_BLEIBT" -gt 0 ]; then
        meldung "  $N_BLEIBT unverfolgte Datei(en) – die ueberleben den Reset:"
        printf '%s\n' "$BLEIBT" | sed 's/^/      /'
    fi

    # --pruefen legt KEINE Sicherung an: es verspricht "nur melden, nie
    # aendern", und eine Datei in /root ist eine Aenderung. Ein Vertrag, der
    # nicht gilt, ist sein eigener Defekt - gemessen und behoben, bevor das
    # Skript in Gebrauch ging.
    if [ "$MODUS" = "pruefen" ]; then
        meldung "--pruefen: keine Sicherung angelegt, nichts geaendert."
        meldung "Zum Sichern ohne Reset: $0${DIR:+ --dir $DIR}"
        bestand
        exit 3
    fi

    # Sichern, bevor irgendetwas angefasst wird. In die eigene Ablage (0700,
    # root), nicht nach /tmp: /tmp wird geleert (Register).
    # ⚠ Sekundengenauer Name KOLLIDIERT: zwei Laeufe in derselben Sekunde
    # schrieben am 2026-10-11 im Sandkasten dieselbe Datei, der zweite hat die
    # Sicherung des ersten UEBERSCHRIEBEN. Eine Sicherung, die eine Sicherung
    # zerstoert, ist keine. Deshalb zusaetzlich die PID und keine Ueberschreibung.
    install -d -o root -g root -m 0700 "$ABLAGE" || fehler "Ablage $ABLAGE nicht anlegbar – es wird NICHTS zurueckgesetzt."
    ZIEL="$ABLAGE/abweichungen-$(date +%Y%m%d-%H%M%S)-$$.tgz"
    [ -e "$ZIEL" ] && fehler "Sicherungsziel $ZIEL existiert bereits – es wird NICHTS zurueckgesetzt."
    # Verfolgte Aenderungen UND unverfolgte Dateien - aber nur, was es im Baum
    # GIBT.
    # ⚠ BIS 2026-11-02 KAM DIE LISTE AUS "$ABW" (Anzeigeform, `sed 's/^...//'`).
    # Eine auf DEV GELOESCHTE verfolgte Datei steht dort als " D pfad"; tar
    # findet sie nicht, die Sicherung scheitert, und der Reset bricht ab -
    # fail-closed richtig, aber jeder Reset nach einem per scp ausgerollten
    # Loeschen blieb haengen (gesehen beim c+p ce4e6cc7). Dieselbe Anzeigeform
    # brach auch an Umbenennungen ("R alt -> neu") und an Pfaden, die git in
    # Anfuehrungszeichen setzt. Deshalb kommt die Liste jetzt direkt aus git:
    # -z (NUL-getrennt, nie gequotet), --no-renames (eine Umbenennung ist
    # Loeschen + Neu). Eine geloeschte Datei hat nichts zu sichern - ihr Inhalt
    # liegt in git, der Reset legt sie wieder hin -, sie wird aber BENANNT.
    LISTE="$(mktemp)"
    GELOESCHT=""
    while IFS= read -r -d '' e; do
        p="${e:3}"
        if [ -e "$DIR/$p" ] || [ -L "$DIR/$p" ]; then
            printf '%s\0' "$p" >> "$LISTE"
        else
            GELOESCHT="$GELOESCHT      $p"$'\n'
        fi
    done < <(g status --porcelain -z --no-renames)
    if [ -n "$GELOESCHT" ]; then
        meldung "  auf DEV geloescht (nichts zu sichern, der Inhalt liegt in git – der Reset legt sie wieder hin):"
        printf '%s' "$GELOESCHT"
    fi
    if tar czf "$ZIEL" -C "$DIR" --null -T "$LISTE" 2>/dev/null; then
        rm -f "$LISTE"
        chmod 0600 "$ZIEL"
        meldung "gesichert: $ZIEL ($(stat -c %s "$ZIEL") Bytes, $(tar tzf "$ZIEL" | wc -l) Eintraege)"
        SICHERUNG="$ZIEL"
    else
        # Ein angefangenes Archiv sieht wie eine Sicherung aus und wuerde von
        # --wiederherstellen als "neueste" genommen - weg damit.
        rm -f "$LISTE" "$ZIEL"
        fehler "Sicherung nach $ZIEL fehlgeschlagen – es wird NICHTS zurueckgesetzt."
    fi

    if [ "$MODUS" != "uebernehmen" ]; then
        meldung "ABBRUCH: es wird nichts zurueckgesetzt."
        meldung "Diese Dateien gehen beim Reset verloren. Entweder committen/woanders"
        meldung "sichern, oder den Verlust ausdruecklich in Kauf nehmen:"
        meldung "    $0 --uebernehmen${DIR:+ --dir $DIR}"
        meldung "Wiederherstellen aus der Sicherung: tar xzf $ZIEL -C $DIR"
        bestand
        exit 3
    fi
    meldung "--uebernehmen gesetzt: der Reset laeuft, die Sicherung liegt oben."
else
    meldung "keine Abweichungen."
fi

[ "$MODUS" = "pruefen" ] && { meldung "--pruefen: nichts geaendert."; bestand; exit 0; }

if [ "$NUR_WIEDERHER" = "1" ]; then
    NACHHER="$VORHER"          # nichts bewegt sich am HEAD
else

# ── Abruf und Reset ───────────────────────────────────────────────────────
# ⚠ Exit-Code VOR jedem Pipe pruefen. `git fetch | tail` meldet den Code von
# `tail`, `set -e` greift nicht, und der folgende Reset laeuft dann gegen den
# ALTEN origin/master - was wie ein Erfolg aussieht (Register).
g fetch origin
RC=$?
[ "$RC" -eq 0 ] || fehler "git fetch fehlgeschlagen (Exit $RC) – NICHT zurueckgesetzt."

ZIELSTAND="$(g rev-parse --short origin/master)" || fehler "origin/master nicht lesbar"
meldung "origin/master: $ZIELSTAND"

g reset --hard origin/master >/dev/null
RC=$?
[ "$RC" -eq 0 ] || fehler "git reset fehlgeschlagen (Exit $RC)"

NACHHER="$(g rev-parse --short HEAD)"
meldung "HEAD nachher: $NACHHER"
[ "$NACHHER" = "$ZIELSTAND" ] || fehler "HEAD ($NACHHER) != origin/master ($ZIELSTAND)"
REST=$(g status --porcelain | grep -c . || true)
meldung "Abweichungen danach: $REST"

# ── Ist die Sicherung entbehrlich? ────────────────────────────────────────
# Regelfall von c+p: per scp ausgerollt, dann committet – jede gesicherte Datei
# steht dann byte-gleich im neuen HEAD, die Sicherung haelt nichts fest, was
# git nicht hat. Verglichen wird die git-Pruefsumme des ARCHIVINHALTS mit dem
# Blob in HEAD (nicht mit dem Arbeitsbaum: der ist nach dem Reset per
# Definition HEAD und waere ein trivial wahrer Vergleich).
# Eine UNVERFOLGTE Datei ueberlebt den Reset (Kopf dieses Skripts) – sie ist
# gedeckt, wenn sie in HEAD fehlt und unveraendert noch im Baum liegt. Fuehrt
# der neue Commit denselben Pfad mit ANDEREM Inhalt, hat der Reset sie
# ueberschrieben: dann bleibt die Sicherung. Der INHALTSVERGLEICH der
# unverfolgten Datei ist bewusst doppelt: der Reset selbst aendert eine
# unverfolgte Datei ausserhalb von HEAD nie – er faengt eine Aenderung durch
# jemand anderen ZWISCHEN Sicherung und Pruefung (paralleles Arbeiten auf DEV,
# Vorfall 2026-10-11). Die Sandkasten-Probe kann diesen Moment nicht herstellen;
# eine Sabotage dieser Zeile bleibt dort stumm – das ist erwartet, kein Loch.
# Bei --wiederherstellen bleibt sie in jedem Fall: sie wird gleich gebraucht.
if [ -n "$SICHERUNG" ] && [ "$WIEDERHER" = "0" ] && [ -f "$SICHERUNG" ]; then
    N_GLEICH=0; N_UNVERFOLGT=0; ABWEICHEND=""
    while IFS= read -r -d '' f; do
        case "$f" in */) continue ;; esac
        IST_H="$(tar xzOf "$SICHERUNG" -- "$f" 2>/dev/null | (cd / && git hash-object --stdin))"
        SOLL_H="$(g rev-parse -q --verify "HEAD:$f" 2>/dev/null)"
        if [ -n "$IST_H" ] && [ "$IST_H" = "$SOLL_H" ]; then
            N_GLEICH=$((N_GLEICH + 1))
        elif [ -n "$IST_H" ] && [ -z "$SOLL_H" ] && [ -f "$DIR/$f" ] && [ ! -L "$DIR/$f" ] \
                && [ "$(cd / && git hash-object --no-filters -- "$DIR/$f")" = "$IST_H" ]; then
            N_GLEICH=$((N_GLEICH + 1)); N_UNVERFOLGT=$((N_UNVERFOLGT + 1))
        else
            ABWEICHEND="$ABWEICHEND      $f"$'\n'
        fi
    done < <(tar tzf "$SICHERUNG" --quoting-style=literal | tr '\n' '\0')
    if [ -z "$ABWEICHEND" ] && [ "$N_GLEICH" -gt 0 ]; then
        rm -f -- "$SICHERUNG"
        if [ "$N_UNVERFOLGT" -gt 0 ]; then
            meldung "Sicherung entbehrlich: alle $N_GLEICH Datei(en) stehen so in $NACHHER oder liegen unveraendert unverfolgt im Baum ($N_UNVERFOLGT) – entfernt."
        else
            meldung "Sicherung entbehrlich: alle $N_GLEICH Datei(en) stehen so in $NACHHER – entfernt."
        fi
        SICHERUNG=""
    else
        meldung "Sicherung BLEIBT ($SICHERUNG) – nicht so in $NACHHER:"
        printf '%s' "$ABWEICHEND" | head -20
    fi
fi

# Eigentuemer-Schaeden einsammeln, falls doch jemand als root git gerufen hat.
# Mit Code-Schutz (D3) ist der Baum root-eigen und NUTZER=root: nichts zu richten.
ROOTIG=0
[ "$NUTZER" = "root" ] || ROOTIG=$(find "$DIR/.git" -user root | wc -l)
if [ "$ROOTIG" -gt 0 ]; then
    meldung "$ROOTIG root-eigene Datei(en) in .git – richtiggestellt."
    chown -R "$NUTZER":"$NUTZER" "$DIR/.git"
fi

fi

# ── Wiederherstellen (--wiederherstellen) ─────────────────────────────────
# ⚠ WARUM DAS INS SKRIPT GEHOERT. Dreimal habe ich am 2026-10-12 nach dem
# Reset von Hand `tar xzf` gerufen, und zweimal ging es schief:
#   · als root ausgepackt -> .git/index gehoerte danach root, und der naechste
#     Abruf des Dienstbenutzers waere an "Unzureichende Berechtigung ...
#     .git/objects" gescheitert - genau die Falle, die dieses Skript intern
#     ueberall meidet.
#   · als Dienstbenutzer ausgepackt -> "Keine Berechtigung", denn die Sicherung
#     liegt mit 0600 bei root (richtig fuer Geheimnisse, aber dann kann er sie
#     nicht lesen).
# Ein Schritt, der nur AUSSERHALB des Skripts stattfindet, umgeht alle seine
# Schranken. Deshalb hier: als root auspacken, danach die ausgepackten Pfade
# dem Dienstbenutzer geben, und die Rueckgabe per md5 BELEGEN statt annehmen.
if [ "$WIEDERHER" = "1" ]; then
    A="$SICHERUNG"
    if [ -z "$A" ]; then
        A="$(ls -1t "$ABLAGE"/abweichungen-*.tgz 2>/dev/null | head -1)"
        [ -n "$A" ] && meldung "keine eigene Sicherung in diesem Lauf - nehme die neueste: $A"
    fi
    [ -n "$A" ] && [ -f "$A" ] || fehler "keine Sicherung zum Wiederherstellen gefunden"

    # Soll-Pruefsummen AUS DEM ARCHIV, bevor etwas angefasst wird.
    # ⚠ WAS DIESER VERGLEICH BELEGT UND WAS NICHT: er stellt Archiv gegen die
    # entpackte Datei, beweist also ein TREUES Auspacken (nichts abgeschnitten,
    # nichts von der Platte verfaelscht, Rechte haben den Schreibvorgang nicht
    # verhindert). Er kann NICHT sagen, ob das Archiv der richtige Stand ist -
    # ein falsches oder vertauschtes Archiv wird klaglos "byte-gleich"
    # wiederhergestellt. Beim Bau am 2026-10-12 habe ich genau das falsch
    # geprueft: ein absichtlich verfaelschtes Archiv meldete BYTE-GLEICH, und
    # das war richtig - meine Probe war die falsche. Wer den Stand pruefen
    # will, vergleicht gegen den Arbeitsbaum, nicht gegen das Archiv.
    SOLL="$(mktemp)"; IST="$(mktemp)"
    tar xzf "$A" -O --to-stdout >/dev/null 2>&1 || true   # Archiv lesbar?
    while IFS= read -r f; do
        case "$f" in */) continue ;; esac
        echo "$(tar xzOf "$A" "$f" 2>/dev/null | md5sum | cut -d' ' -f1)  $f" >> "$SOLL"
    done < <(tar tzf "$A")
    meldung "Wiederherstellen aus $A ($(grep -c . "$SOLL") Datei(en))"

    # ⚠ Auch das Wiederherstellen UEBERSCHREIBT - also vorher sichern, was es
    # trifft. Ein Vorgang, der nicht zurueckgenommen werden kann, braucht
    # keinen Schalter, sondern eine Sicherung.
    install -d -o root -g root -m 0700 "$ABLAGE" || fehler "Ablage $ABLAGE nicht anlegbar"
    VOR_WH="$ABLAGE/vor-wiederherstellen-$(date +%Y%m%d-%H%M%S)-$$.tgz"
    if tar tzf "$A" | sed 's|/$||' | (cd "$DIR" && tr '\n' '\0' \
            | tar czf "$VOR_WH" -C "$DIR" --null -T - 2>/dev/null); then
        chmod 0600 "$VOR_WH"
        meldung "vorheriger Stand gesichert: $VOR_WH"
    else
        meldung "(nichts zu sichern - die Dateien gibt es im Baum noch nicht)"
    fi
    tar xzf "$A" -C "$DIR" || fehler "Auspacken nach $DIR fehlgeschlagen"
    # Nur die ausgepackten Pfade umhaengen - kein chown -R ueber den ganzen Baum.
    while IFS= read -r f; do
        case "$f" in */) continue ;; esac
        [ -e "$DIR/$f" ] && chown "$NUTZER":"$NUTZER" "$DIR/$f"
    done < <(tar tzf "$A")

    while IFS= read -r f; do
        case "$f" in */) continue ;; esac
        echo "$(md5sum "$DIR/$f" 2>/dev/null | cut -d' ' -f1)  $f" >> "$IST"
    done < <(tar tzf "$A")
    if diff -q <(sort "$SOLL") <(sort "$IST") >/dev/null; then
        meldung "wiederhergestellt und BYTE-GLEICH ($(grep -c . "$SOLL") Datei(en))"
    else
        diff <(sort "$SOLL") <(sort "$IST") | head -10
        rm -f "$SOLL" "$IST"
        fehler "Wiederherstellung NICHT byte-gleich - siehe Abweichungen oben"
    fi
    rm -f "$SOLL" "$IST"
    # Ein root-Rueckstand in .git waere genau der Schaden, den das Auspacken
    # sonst anrichtet - also noch einmal nachsehen.
    R2=0
    [ "$NUTZER" = "root" ] || R2=$(find "$DIR/.git" -user root | wc -l)
    if [ "$R2" -gt 0 ]; then
        chown -R "$NUTZER":"$NUTZER" "$DIR/.git"
        meldung "$R2 root-eigene Datei(en) in .git nach dem Auspacken - richtiggestellt."
    fi
    meldung "Abweichungen jetzt: $(g status --porcelain | grep -c . || true) (der Arbeitsstand ist zurueck)"
fi

# ── Neustart (Broker, dann Dienst) – IMMER als letzter Schritt ─────────────
# ⚠ WARUM HIER UND NICHT IM RESET-ZWEIG (2026-12-11). Bis dahin stand der
# Neustart direkt nach dem Reset, also VOR dem Wiederherstellen: bei
# `--uebernehmen --wiederherstellen` liefen Broker und Dienst danach mit dem
# Code von HEAD, waehrend auf der Platte der zurueckgelegte Arbeitsstand lag
# (DEV, c+p d374f26d: fernzugang.py/ueberwachung.py, von Hand nachgestartet).
# `--wiederherstellen` allein startete gar nicht neu, obwohl die Hilfe
# `--kein-neustart` dafuer anbietet. Ein Neustart gilt dem Stand, der am Ende
# auf der Platte liegt – also nach JEDEM Schritt, der dort schreibt.
if [ "$NEUSTART" = "1" ] && [ -n "$BROKER" ] && systemctl cat "$BROKER" >/dev/null 2>&1; then
    # Broker VOR dem Dienst (Register: so gibt es keinen Moment, in dem das
    # Backend neuer ist als der Broker). Danach braucht der Socket einige
    # Sekunden – wer sofort weitermacht, sieht 502.
    systemctl restart "$BROKER"
    RC=$?
    [ "$RC" -eq 0 ] || fehler "Neustart von $BROKER fehlgeschlagen (Exit $RC) – Dienst NICHT neu gestartet"
    for _ in $(seq 1 30); do
        systemctl is-active -q "$BROKER" && [ -S "$BROKER_SOCK" ] && break
        sleep 2
    done
    B_AKTIV="$(systemctl is-active "$BROKER")"
    meldung "$BROKER: $B_AKTIV"
    [ "$B_AKTIV" = "active" ] || fehler "$BROKER laeuft nach dem Neustart nicht"
    # Steht die signierte Quelle jetzt auf dem neuen Stand? Die Quelle gehoert
    # root (kein git im Baum des Dienstbenutzers, Befund K1).
    if [ -d "$QUELLE_DIR/.git" ]; then
        Q="$(HOME=/root GIT_CONFIG_NOSYSTEM=1 git -C "$QUELLE_DIR" rev-parse HEAD 2>/dev/null)"
        SOLL="$(g rev-parse HEAD)"
        if [ -n "$Q" ] && [ "$Q" = "$SOLL" ]; then
            meldung "Signierte Quelle (AIDE-Abgleich): ${Q:0:8} = HEAD"
        else
            meldung "WARNUNG: signierte Quelle steht auf ${Q:0:8} statt ${SOLL:0:8} – die naechtliche"
            meldung "  Integritaetspruefung meldet den neuen Code als nicht erklaert. Grund im Journal:"
            meldung "  journalctl -u $BROKER | grep Broker-Installation"
        fi
    fi
fi

if [ "$NEUSTART" = "1" ]; then
    systemctl restart "$DIENST"
    RC=$?
    [ "$RC" -eq 0 ] || fehler "Neustart von $DIENST fehlgeschlagen (Exit $RC)"
    sleep 5
    AKTIV="$(systemctl is-active "$DIENST")"
    meldung "$DIENST: $AKTIV"
    [ "$AKTIV" = "active" ] || fehler "$DIENST laeuft nach dem Neustart nicht"
fi

bestand
meldung "fertig: $VORHER -> $NACHHER"
exit 0
