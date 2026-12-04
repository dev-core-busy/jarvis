#!/usr/bin/env bash
# Baut die AI-Mouse-Anwendung und legt sie unter vendor/ai-mouse/ ab.
#
# ⚠ DAS GEHT AUF LINUX. Der erste Entwurf dieses Bereichs behauptete das
# Gegenteil ("eine Windows-EXE kann der Server nicht bauen") – GEMESSEN am
# 2026-09-09 auf DEV-Hardware: `dotnet publish -r win-x64 --self-contained`
# erzeugt in 25 Sekunden eine 65,9-MB-Datei, die `file` als
# "PE32+ executable for MS Windows (GUI), x86-64" ausweist. WinForms braucht
# dafuer nur `EnableWindowsTargeting=true`; laufen muss sie nicht hier.
#
# Warum trotzdem ein Skript und kein Bau bei jedem Abruf: 25 Sekunden je
# Download waeren eine Zumutung, und das NuGet-Verzeichnis muesste dem
# Dienstbenutzer gehoeren. Also einmal bauen, Ergebnis nach vendor/ – wie bei
# vendor/tika-app.jar.
#
#   bash deploy/ai_mouse_build.sh [--pruefen] [--runtime win-x64|win-arm64]
#
# --pruefen  meldet nur den Zustand und baut nichts (Exit 0 = liegt bereit).

set -euo pipefail

WURZEL="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROJEKT="$WURZEL/ai-mouse/src/AiMouse/AiMouse.csproj"
ZIEL="$WURZEL/vendor/ai-mouse"
RUNTIME="win-x64"
NUR_PRUEFEN=0

while [ $# -gt 0 ]; do
    case "$1" in
        --pruefen) NUR_PRUEFEN=1 ;;
        --runtime) shift; RUNTIME="${1:-win-x64}" ;;
        *) echo "Unbekanntes Argument: $1" >&2; exit 2 ;;
    esac
    shift
done

case "$RUNTIME" in
    win-x64|win-arm64) ;;
    *) echo "FEHLER: --runtime muss win-x64 oder win-arm64 sein." >&2; exit 2 ;;
esac

meldung() { printf '[AI-Mouse] %s\n' "$*"; }

# ── Zustand ─────────────────────────────────────────────────────────────────
# Geprueft wird der INHALT, nicht nur die Existenz: eine 0-Byte-Datei oder ein
# abgebrochener Download saehe sonst wie ein fertiger Stand aus. Die magischen
# Bytes "MZ" hat jede PE-Datei.
liegt_bereit() {
    [ -s "$ZIEL/AiMouse.exe" ] || return 1
    [ "$(head -c2 "$ZIEL/AiMouse.exe" 2>/dev/null)" = "MZ" ] || return 1
    aktuell
}

# ⚠ IST DIE VORHANDENE EXE AUCH AKTUELL? (gemeldet 2026-09-10 von ECHT:
# „trotz update ist noch eine alte exe"). Vorher zaehlte nur die EXISTENZ –
# damit war `--pruefen` nach einem `git pull` weiter zufrieden, und Schritt 6g
# des Bootstraps baute nichts nach. Auf ECHT gemessen: Quelltext 12:59,
# EXE 06:04.
#
# `obj/` und `bin/` sind ausgenommen: dort liegen die Ergebnisse des letzten
# Baus, die per Definition juenger sind als die EXE – ohne die Ausnahme waere
# JEDER Start ein Neubau.
#
# ⚠ FAIL-SAFE IST „AKTUELL": laesst sich der Quellbaum nicht lesen, bleibt die
# vorhandene Anwendung stehen. Ein Bau bei jedem Start waere teurer als eine
# Anwendung, die einen Tag alt ist.
aktuell() {
    quelle="$WURZEL/ai-mouse/src"
    [ -d "$quelle" ] || return 0
    neuere=$(find "$quelle" \( -name obj -o -name bin \) -prune -o \
             -type f \( -name '*.cs' -o -name '*.csproj' -o -name '*.manifest' \) \
             -newer "$ZIEL/AiMouse.exe" -print 2>/dev/null | head -1)
    [ -z "$neuere" ]
}

if [ "$NUR_PRUEFEN" = "1" ]; then
    if liegt_bereit; then
        meldung "bereit: $ZIEL/AiMouse.exe ($(du -h "$ZIEL/AiMouse.exe" | cut -f1))"
        exit 0
    fi
    # ⚠ „veraltet" und „fehlt" sind ZWEI Befunde. Wer bei vorhandener Datei
    #   „NICHT vorhanden" liest, sucht am falschen Ende – dieselbe Klasse wie
    #   „mount error(13)" (Register).
    if [ -s "$ZIEL/AiMouse.exe" ]; then
        meldung "veraltet (Quelltext ist neuer): $ZIEL/AiMouse.exe"
    else
        meldung "NICHT vorhanden: $ZIEL/AiMouse.exe"
    fi
    exit 1
fi

# ── SDK finden oder holen ───────────────────────────────────────────────────
# ⚠ AUF DEBIAN 13 GIBT ES KEIN apt-PAKET `dotnet-sdk-8.0` (gemessen auf DEV am
# 2026-09-09: "kann nicht gefunden werden" in trixie main). Microsoft liefert
# das SDK ueber ein eigenes Repo oder als Archiv zum Auspacken – und der
# zweite Weg braucht KEINE Root-Rechte: er legt das SDK einfach in ein
# Verzeichnis. Genau das tun wir, unter vendor/, das ohnehin dem Dienstbenutzer
# gehoert. Kein apt, kein fremdes Repo, kein Broker.
# Mit Code-Schutz (Haertung D3) gehoert vendor/ root: ein dort fehlendes SDK
# kommt dann nach data/werkzeuge (Suchorte auch in backend/ai_mouse.py).
DOTNET_EIGEN="$WURZEL/vendor/dotnet"
if [ ! -x "$DOTNET_EIGEN/dotnet" ] && [ -d "$WURZEL/vendor" ] && [ ! -w "$WURZEL/vendor" ]; then
    DOTNET_EIGEN="$WURZEL/data/werkzeuge/dotnet"
fi
if [ -x "$DOTNET_EIGEN/dotnet" ]; then
    export PATH="$DOTNET_EIGEN:$PATH"
    export DOTNET_ROOT="$DOTNET_EIGEN"
fi

# ⚠ NUR MIT FESTER PRUEFSUMME (Haertungsliste Punkt 112, 2026-12-04). Bis dahin
# holte dieser Schritt Microsofts dotnet-install.sh und fuehrte es ungeprueft
# aus; das Archiv dahinter pruefte niemand. Jetzt: ein festes Archiv, SHA-512 aus
# deploy/ai_mouse_pruefsummen.txt, ausgepackt erst NACH der Pruefung und an seinen
# Platz geschoben erst, wenn es vollstaendig ist.
SUMMEN="$WURZEL/deploy/ai_mouse_pruefsummen.txt"
SDK_QUELLE="${JARVIS_AIMOUSE_SDK_QUELLE:-https://builds.dotnet.microsoft.com/dotnet/Sdk}"

sdk_holen() {
    local version summe ablage archiv
    read -r version summe < <(awk '$1=="sdk"{print $2, $3; exit}' "$SUMMEN" 2>/dev/null) || true
    if [ -z "${version:-}" ] || [ "${#summe}" -ne 128 ]; then
        meldung "WARNUNG: in $SUMMEN steht keine Pruefsumme fuer das SDK - es wird nichts geladen."
        return 1
    fi
    meldung "kein .NET-SDK gefunden – hole $version nach $DOTNET_EIGEN (~220 MB, einmalig)…"
    # Neben dem Ziel, nicht in /tmp: dort liegt auf den Servern ein tmpfs.
    mkdir -p "$(dirname "$DOTNET_EIGEN")" || return 1
    ablage="$(mktemp -d "$(dirname "$DOTNET_EIGEN")/.dotnet-neu.XXXXXX")" || return 1
    archiv="$ablage/sdk.tar.gz"
    if ! curl -fsSL --max-time 1200 "$SDK_QUELLE/$version/dotnet-sdk-$version-linux-x64.tar.gz" -o "$archiv" 2>/dev/null; then
        meldung "WARNUNG: das SDK ist nicht abrufbar (kein Netzweg zu $SDK_QUELLE?)."
    elif [ "$(sha512sum "$archiv" | cut -d' ' -f1)" != "$summe" ]; then
        meldung "WARNUNG: die Pruefsumme des geladenen SDK stimmt NICHT – verworfen."
    elif ! mkdir "$ablage/sdk" || ! tar -xzf "$archiv" -C "$ablage/sdk" --no-same-owner; then
        meldung "WARNUNG: das SDK liess sich nicht auspacken (Platz?)."
    elif [ -e "$DOTNET_EIGEN" ] && ! rm -rf "$DOTNET_EIGEN"; then
        meldung "WARNUNG: der Rest eines alten SDK unter $DOTNET_EIGEN laesst sich nicht entfernen."
    elif mv "$ablage/sdk" "$DOTNET_EIGEN"; then
        rm -rf "$ablage"
        # Auf einer Datendisk mit noexec laeuft dort nichts (D4).
        if ! "$DOTNET_EIGEN/dotnet" --version >/dev/null 2>&1; then
            meldung "WARNUNG: das SDK unter $DOTNET_EIGEN laesst sich dort nicht ausfuehren (noexec?)."
            return 1
        fi
        export PATH="$DOTNET_EIGEN:$PATH"
        export DOTNET_ROOT="$DOTNET_EIGEN"
        meldung "SDK bereit: $version (Pruefsumme stimmt)"
        return 0
    fi
    rm -rf "$ablage"
    return 1
}

if ! command -v dotnet >/dev/null 2>&1 && [ "${JARVIS_AIMOUSE_SDK_AUTO:-1}" != "0" ]; then
    sdk_holen || true
fi

if ! command -v dotnet >/dev/null 2>&1; then
    # Fail-closed MIT WEG: eine Meldung "dotnet fehlt" allein sagt nicht, dass
    # es das SDK sein muss (die Runtime genuegt nicht) und auch nicht, dass es
    # eine Alternative gibt.
    cat >&2 <<'ENDE'
[AI-Mouse] FEHLER: Es ist kein .NET SDK installiert.

Der automatische Weg hat nicht funktioniert, der Grund steht darueber -
meist fehlt der Netzweg zu builds.dotnet.microsoft.com.

Abhilfe, eine von beiden:
  a) Das Archiv dotnet-sdk-<Version>-linux-x64.tar.gz auf einem anderen Rechner
     laden, die SHA-512 mit deploy/ai_mouse_pruefsummen.txt vergleichen und nach
     vendor/dotnet auspacken (dort liegt dann vendor/dotnet/dotnet).
  b) Die Datei auf einem anderen Rechner bauen (ai-mouse/build.ps1 unter
     Windows oder dieses Skript auf einem Rechner mit SDK) und die
     entstandene AiMouse.exe nach vendor/ai-mouse/ kopieren.

Ohne die Datei bleibt der Download-Knopf unter /ai-mouse aus; alles andere
(Auswertung von Bildausschnitten) funktioniert unabhaengig davon.
ENDE
    exit 1
fi

if [ ! -f "$PROJEKT" ]; then
    echo "[AI-Mouse] FEHLER: Projekt nicht gefunden: $PROJEKT" >&2
    exit 1
fi

# ── Hauswerte einsetzen ─────────────────────────────────────────────────────
# ⚠ HIER UND NICHT NUR IM DIENST. Bis zum 2026-09-09 setzte allein der
# Python-Weg die Marke; dieses Skript rufen aber auch der Bootstrap (Schritt 6g)
# und ein Administrator von Hand – die so gebaute Anwendung trug dann weder
# Marke noch Farbe des Hauses. Gemeldet als "das branding muss in die exe".
#
# Es ist idempotent: stehen die Werte schon richtig in Vorgaben.cs, passiert
# nichts. Schlaegt es fehl, wird trotzdem gebaut (fail-open) – eine Anwendung
# mit Vorgabemarke ist besser als keine.
PY="$WURZEL/venv/bin/python"
[ -x "$PY" ] || PY="$(command -v python3 || true)"
if [ -n "$PY" ]; then
    if ! "$PY" -c "
import sys
sys.path.insert(0, '$WURZEL')
from backend import ai_mouse
ai_mouse._hauswerte_schreiben()
" 2>/dev/null; then
        meldung "WARNUNG: Hauswerte konnten nicht gesetzt werden - baue mit den vorhandenen."
    fi
fi

# ⚠ FAIL-OPEN GILT NUR, SOLANGE DIE DATEI DA IST. Sie steht seit 2026-09-15 in
# .gitignore (erzeugt, nicht gepflegt) - ein frischer Klon hat sie also nicht.
# Ohne sie stirbt `dotnet publish` an einem Compilerfehler, den niemand dieser
# Ursache zuordnet. Ein Abbruch MIT GRUND ist der bessere Ausgang.
VORGABEN="$WURZEL/ai-mouse/src/AiMouse/Configuration/Vorgaben.cs"
if [ ! -f "$VORGABEN" ]; then
    meldung "FEHLER: $VORGABEN fehlt und konnte nicht erzeugt werden."
    meldung "  Sie wird aus dem Branding des Servers geschrieben"
    meldung "  (backend/ai_mouse.py::_hauswerte_schreiben) und steht bewusst"
    meldung "  nicht im Repo. Laeuft der Dienst? Ist backend/ erreichbar?"
    exit 1
fi

meldung "baue $RUNTIME (dauert etwa eine halbe Minute)…"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# ── Zwischenstaende des Baus AUSSERHALB des Quellbaums ─────────────────────
# ⚠ WARUM (ECHT 28.11.2026, AIDE-Mail „nicht erklaert"): ohne Angabe legt
# `dotnet publish` seine Zwischenstaende als obj/ und bin/ NEBEN das Projekt,
# also unter /opt/jarvis (auf DEV zusammen 330 MB). Beides ist gitignoriert,
# steht damit in keinem signierten Stand, und der AIDE-Abgleich meldete nach
# jedem Bau 17 Dateien als „nicht erklaert" – Dateien, die niemand ausfuehrt
# und niemand ausliefert. `--artifacts-path` (.NET 8) legt sie in den
# Arbeitsordner, den der trap oben am Ende loescht.
# Die Reste frueherer Baue raeumen wir weg: ihr „entfernt" erklaert der
# Abgleich (nicht im signierten Stand), ihr Liegenbleiben nie.
PROJEKT_ORDNER="$(dirname "$PROJEKT")"
rm -rf "$PROJEKT_ORDNER/obj" "$PROJEKT_ORDNER/bin"

# `EnableWindowsTargeting` ist auf Nicht-Windows Pflicht – ohne das bricht der
# Bau mit einem Hinweis auf das fehlende Windows-Desktop-Paket ab.
BAU_ARGS=(--runtime "$RUNTIME" -p:PublishSingleFile=true -p:EnableWindowsTargeting=true
          --artifacts-path "$TMP/zwischen" --nologo)

# ── Pakete holen, PRUEFEN, dann erst bauen ──────────────────────────────────
# ⚠ WARUM NICHT DIE SIGNATURPRUEFUNG VON NUGET (gemessen 2026-12-04, SDK 8.0.428):
# unter Linux ist sie aus, und auch mit DOTNET_NUGET_SIGNATURE_VERIFICATION=true
# gab ein veraendertes Paket nur eine WARNUNG (NU3005) – der Bau lief durch, die
# Anwendung enthielt es. Deshalb getrennt: restore laedt, wir vergleichen jedes
# Paket mit deploy/ai_mouse_pruefsummen.txt, erst danach wird gebaut (--no-restore).
# Was dort nicht steht, wird nicht eingebaut (fail-closed): ein Paket, das niemand
# geprueft hat, landet sonst auf jedem Arbeitsplatz. Die vorhandene EXE bleibt.
if ! dotnet restore "$PROJEKT" "${BAU_ARGS[@]}" -p:SelfContained=true >"$TMP/bau.log" 2>&1; then
    echo "[AI-Mouse] FEHLER: die Pakete fuer den Bau liessen sich nicht holen:" >&2
    tail -20 "$TMP/bau.log" >&2
    exit 1
fi
if [ -z "$PY" ] || ! "$PY" -I - "$SUMMEN" "$TMP/zwischen" >"$TMP/pakete.log" 2>&1 <<'ENDE'
import hashlib, json, shutil, sys
from pathlib import Path

soll = {}
for z in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines():
    t = z.split()
    if len(t) == 3 and t[0] == "paket":
        soll[t[2]] = t[1]
listen = list(Path(sys.argv[2]).rglob("project.assets.json"))
if len(listen) != 1:
    sys.exit("Paketliste des Baus nicht gefunden (%d Treffer)" % len(listen))
d = json.loads(listen[0].read_text(encoding="utf-8"))
brauch = {tuple(n.lower().split("/", 1)) for n, x in d["libraries"].items() if x.get("type") == "package"}
for rahmen in d["project"]["frameworks"].values():
    for x in rahmen.get("downloadDependencies", []):
        brauch.add((x["name"].lower(), x["version"].strip("[]").split(",")[0].strip().lower()))
if not brauch:
    sys.exit("die Paketliste des Baus ist leer")
fehler = []
for name, version in sorted(brauch):
    datei = "%s.%s.nupkg" % (name, version)
    orte = [p for p in (Path(o) / name / version / datei for o in d["packageFolders"]) if p.is_file()]
    if datei not in soll:
        fehler.append("%s: keine Pruefsumme hinterlegt" % datei)
    elif not orte:
        fehler.append("%s: nicht gefunden" % datei)
    else:
        for p in orte:
            if hashlib.sha256(p.read_bytes()).hexdigest() != soll[datei]:
                fehler.append("%s: PRUEFSUMME STIMMT NICHT (%s)" % (datei, p))
                # Sonst nimmt NuGet es beim naechsten Versuch wieder aus dem Zwischenspeicher.
                shutil.rmtree(p.parent, ignore_errors=True)
if fehler:
    sys.exit("\n".join(fehler))
print("%d Pakete geprueft" % len(brauch))
ENDE
then
    echo "[AI-Mouse] FEHLER: Pakete nicht freigegeben, es wird nicht gebaut" >&2
    echo "(deploy/ai_mouse_pruefsummen.txt; bei einem anderen SDK als dort genannt fehlen dessen Pakete):" >&2
    cat "$TMP/pakete.log" >&2
    exit 1
fi
meldung "$(cat "$TMP/pakete.log")"

if ! dotnet publish "$PROJEKT" "${BAU_ARGS[@]}" \
        --no-restore \
        --configuration Release \
        --self-contained true \
        --output "$TMP" >"$TMP/bau.log" 2>&1; then
    echo "[AI-Mouse] FEHLER: der Bau ist fehlgeschlagen:" >&2
    tail -20 "$TMP/bau.log" >&2
    exit 1
fi

if [ ! -s "$TMP/AiMouse.exe" ]; then
    echo "[AI-Mouse] FEHLER: der Bau meldete Erfolg, aber es gibt keine EXE." >&2
    exit 1
fi

# ⚠ MASSGEBLICH IST DER ZUSTAND AUF PLATTE, NICHT DER RUECKGABEWERT – dieselbe
# Regel wie bei tika_setup: ein "Erfolg", der nichts hergestellt hat, ist eine
# Zusage, die der naechste Abruf kassiert.
if [ "$(head -c2 "$TMP/AiMouse.exe")" != "MZ" ]; then
    echo "[AI-Mouse] FEHLER: die erzeugte Datei ist keine Windows-Anwendung." >&2
    exit 1
fi

mkdir -p "$ZIEL"
# Erst daneben legen, dann umbenennen: ein abgebrochenes Kopieren darf keine
# halbe EXE hinterlassen, die "liegt_bereit" fuer fertig haelt.
cp "$TMP/AiMouse.exe" "$ZIEL/.AiMouse.exe.neu"
mv "$ZIEL/.AiMouse.exe.neu" "$ZIEL/AiMouse.exe"

# ── Signieren ───────────────────────────────────────────────────────────────
# ⚠ HIER UND NICHT NUR IM DIENST – dieselbe Begruendung wie bei den Hauswerten
# ein paar Zeilen weiter oben, und derselbe Fehler, der dort am 2026-09-09
# bezahlt wurde: dieses Skript rufen auch der Bootstrap (Schritt 6g) und ein
# Administrator von Hand. Stuende die Signatur nur im Python-Weg, bauten genau
# diese Wege eine UNSIGNIERTE Anwendung – und niemand saehe warum.
#
# ⚠ ES MUSS NACH DEM BAU PASSIEREN. Eine Signatur haengt am Inhalt der Datei;
# wer danach noch etwas an ihr aendert, macht sie ungueltig.
#
# Fail-open (Entscheidung des Betreibers): ist kein Zertifikat hinterlegt,
# passiert nichts. Scheitert das Signieren, wird die Anwendung trotzdem
# ausgeliefert – der Grund steht im Journal und in der Oberflaeche.
if [ -n "$PY" ]; then
    # ⚠ AUSGABE IN EINE VARIABLE, DANN AUSWERTEN – nicht `… | grep`: eine
    # Pipeline liefert den Exit-Code ihres LETZTEN Glieds, und genau dieser
    # Fallstrick hat im Projekt schon zweimal einen Fehlschlag als Erfolg
    # gemeldet. Die letzte Zeile genuegt, weil die Funktion genau eine schreibt;
    # ein Traceback landet ebenfalls dort und faellt in den `*`-Zweig.
    # ⚠ DREI ZUSTAENDE, NICHT ZWEI. "kein Zertifikat hinterlegt" ist der
    # Normalfall und KEIN Fehler – eine Warnung ohne Grund bei jedem Bau waere
    # genau die Zeile, die nach zwei Tagen niemand mehr liest.
    SIG="$("$PY" - "$WURZEL" "$ZIEL/AiMouse.exe" <<'ENDE' 2>&1 | tail -1
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
try:
    from backend import ai_mouse_signatur as s
    ok, grund = s.signieren(Path(sys.argv[2]))
    print(("OK " + grund if ok else ("FEHLER " + grund if grund else "AUS")).strip())
except Exception as e:          # noqa: BLE001
    print("FEHLER %s" % e)
ENDE
)"
    case "$SIG" in
        "AUS")      : ;;   # kein Zertifikat hinterlegt – still, wie gewollt
        "OK "*)     meldung "signiert. ${SIG#OK }" ;;
        "OK")       meldung "signiert." ;;
        "FEHLER "*) meldung "WARNUNG: nicht signiert – ${SIG#FEHLER }" ;;
        *)          meldung "WARNUNG: Signaturschritt unklar – $SIG" ;;
    esac
fi

# Dem Dienstbenutzer uebereignen, falls als root gelaufen – sonst kann das
# Backend die Datei spaeter nicht ersetzen (Register: als root angelegte
# Dateien legen den naechsten Lauf lahm).
if [ "$(id -u)" = "0" ] && id jarvis >/dev/null 2>&1; then
    chown jarvis:jarvis "$ZIEL/AiMouse.exe"
fi

meldung "fertig: $ZIEL/AiMouse.exe ($(du -h "$ZIEL/AiMouse.exe" | cut -f1))"
