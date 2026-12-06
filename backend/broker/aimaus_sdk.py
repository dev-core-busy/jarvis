"""Das .NET-SDK fuer den Bau der AI-Maus aktuell halten, wenn ``vendor/`` root gehoert.

WARUM (2026-12-04, .NET 8 ist seit 10.11.2026 ohne Support): die AI-Maus enthaelt die
.NET-Laufzeit selbst, ihre Fassung bestimmt das SDK unter ``vendor/dotnet``. Das
Bauskript (``deploy/ai_mouse_build.sh``, laeuft als Dienstbenutzer) holt und tauscht es
selbst – mit Code-Schutz (Haertung D3) kann es das nicht mehr, dort gehoert ``vendor/``
root. Ein Ausweichort unter ``data/`` hilft nicht: die Datendisk ist mit noexec
eingehaengt, dort laeuft kein SDK.

WER WAS TUT:
  * geladen wird als DIENSTBENUTZER – root kommt durch den Ausgangsfilter (D1) nicht ins
    Netz (DEV gemessen). Die Ausgabe geht in eine Datei, die root offen haelt; der
    Dienstbenutzer kann sie weder vorher noch nachher beschreiben;
  * root vergleicht die SHA-512 mit ``ai_mouse_pruefsummen.txt`` aus der root-eigenen
    Broker-Kopie und packt erst danach aus;
  * root fuehrt aus dem SDK NICHTS aus, auch die Probe laeuft als Dienstbenutzer;
  * getauscht wird per Umbenennen, erst wenn das neue vollstaendig ist und laeuft. Bis
    dahin und bei jedem Fehler bleibt das bisherige stehen.

Die Pruefsummen aller Dateien liegen danach in ``sdk_stand.json.gz`` neben dem Beleg der
venv: der AIDE-Abgleich erklaert damit genau das Eingespielte und nichts anderes (rund
5000 Dateien neu, ebenso viele entfernt).

Aufruf (start_jarvis_root.sh, 6g): ``python3 -m backend.broker.aimaus_sdk``
Exit 0 = das SDK steht · 3 = Code-Schutz ist aus, der Dienst kuemmert sich selbst · 1 = Fehler
"""

from __future__ import annotations

import fcntl
import hashlib
import os
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

from backend.broker import CODE_ROOT, PROJECT_ROOT
from backend.broker import code_schutz as cs
from backend.broker.code_schutz import Fehler

SUMMEN = CODE_ROOT / "deploy" / "ai_mouse_pruefsummen.txt"
QUELLE = os.environ.get("JARVIS_AIMOUSE_SDK_QUELLE", "https://builds.dotnet.microsoft.com/dotnet/Sdk")
SPERRE = Path(os.environ.get("JARVIS_AIMOUSE_SDK_SPERRE", "/run/jarvis-aimaus-sdk.sperre"))
VENDOR = PROJECT_ROOT / "vendor"
ZIEL = VENDOR / "dotnet"
BELEG = "sdk_stand.json.gz"
# Archiv 243 MB, ausgepackt 626 MB (10.0.404), das alte bleibt bis zum Tausch liegen
MIN_FREI = 2 * 1024 ** 3
ARCHIV_MAX = 600 * 1024 ** 2
WARTEN_S = 600


def soll() -> tuple[str, str]:
    """(Fassung, SHA-512) – massgeblich ist die ERSTE sdk-Zeile, wie im Bauskript."""
    for zeile in SUMMEN.read_text(encoding="utf-8").splitlines():
        t = zeile.split()
        if t[:1] == ["sdk"]:
            if len(t) == 3 and re.fullmatch(r"\d+\.\d+\.\d+", t[1]) and re.fullmatch(r"[0-9a-f]{128}", t[2]):
                return t[1], t[2]
            break
    raise Fehler(f"in {SUMMEN} steht keine gültige Prüfsumme für das SDK")


def _als_dienst(argv: list, **kw) -> subprocess.CompletedProcess:
    """Befehl als Dienstbenutzer, ohne die Umgebung des Brokers (im Waechter: der Pruefer)."""
    konto = cs.dienstkonto()
    # Voller Pfad: gesucht wird im PATH der neuen Umgebung, dort fehlt /usr/sbin
    vor = ["/usr/sbin/runuser", "-u", konto.pw_name, "--"] if os.geteuid() == 0 else []
    umg = {"PATH": "/usr/bin:/bin", "HOME": konto.pw_dir, "LANG": "C.UTF-8",
           "DOTNET_NOLOGO": "1", "DOTNET_CLI_TELEMETRY_OPTOUT": "1"}
    umg.update({k: v for k, v in os.environ.items() if k.lower() in ("https_proxy", "http_proxy", "no_proxy")})
    return subprocess.run([*vor, *[str(a) for a in argv]], env=umg, cwd="/", stdin=subprocess.DEVNULL, **kw)


def _laden(version: str, archiv: Path) -> None:
    url = f"{QUELLE}/{version}/dotnet-sdk-{version}-linux-x64.tar.gz"
    with open(archiv, "xb") as f:
        r = _als_dienst(["curl", "-fsSL", "--max-time", "1200", "--max-filesize", str(ARCHIV_MAX), url],
                        stdout=f, stderr=subprocess.PIPE, text=True, errors="replace")
    if r.returncode != 0:
        raise Fehler(f"das SDK ist nicht abrufbar ({url}): {r.stderr.strip()[-200:]}")


def _sha512(pfad: Path) -> str:
    with open(pfad, "rb") as f:
        return hashlib.file_digest(f, "sha512").hexdigest()


def _wartend_sperren():
    """Die Sperre des Code-Schutzes: nicht umbenennen, waehrend ein Update die
    Eigentuemer im selben Baum setzt. Gehalten wird sie nur fuer den Tausch."""
    ende = time.monotonic() + WARTEN_S
    while True:
        sperre = cs.sperre()
        try:
            sperre.__enter__()
            return sperre
        except Fehler:
            if time.monotonic() >= ende:
                raise
            time.sleep(2)


def _einwechseln(neu: Path, bau: Path) -> None:
    sperre = _wartend_sperren()
    try:
        alt = bau / "alt"
        if os.path.lexists(ZIEL):
            os.rename(ZIEL, alt)
        try:
            os.rename(neu, ZIEL)
        except OSError:
            if os.path.lexists(alt):
                os.rename(alt, ZIEL)
            raise
    finally:
        sperre.__exit__(None, None, None)


def halten() -> int:
    if cs.konf()["CODE_SCHUTZ"] != "an":
        return 3
    version, summe = soll()
    if (ZIEL / "sdk" / version).is_dir():
        return 0
    if not VENDOR.exists():
        VENDOR.mkdir(mode=0o755)
    if not cs.vertrauenswuerdig(VENDOR):
        raise Fehler(f"{VENDOR} gehört nicht root – es wird nichts abgelegt")
    # Reste eines abgebrochenen Laufs
    for rest in VENDOR.glob(".dotnet-neu-*"):
        cs._weg(rest)
    if shutil.disk_usage(VENDOR).free < MIN_FREI:
        raise Fehler("zu wenig Platz für das neue SDK (2 GB nötig)")
    print(f"[AI-Mouse] .NET-SDK {version} fehlt – lade es (~240 MB)...", flush=True)
    bau = VENDOR / f".dotnet-neu-{secrets.token_hex(4)}"
    bau.mkdir(mode=0o755)
    try:
        archiv, neu = bau / "sdk.tar.gz", bau / "sdk"
        _laden(version, archiv)
        if _sha512(archiv) != summe:
            raise Fehler("die Prüfsumme des geladenen SDK stimmt NICHT – verworfen")
        neu.mkdir(mode=0o755)
        with tarfile.open(archiv, "r:gz") as t:
            t.extractall(neu, filter="data")
        archiv.unlink()
        r = _als_dienst([neu / "dotnet", "--version"], capture_output=True, text=True, errors="replace", timeout=120)
        if r.returncode != 0 or r.stdout.strip() != version:
            raise Fehler(f"das neue SDK läuft hier nicht: {(r.stderr or r.stdout).strip()[-200:]}")
        # Der Beleg kommt VOR dem Tausch: bricht er danach ab, fehlt er nicht
        n = cs.stand_festhalten(neu, BELEG)
        _einwechseln(neu, bau)
    finally:
        cs._weg(bau)
    print(f"[AI-Mouse] .NET-SDK {version} steht (Prüfsumme stimmt, {n} Dateien)", flush=True)
    return 0


def main() -> int:
    os.umask(0o022)
    if os.environ.get("JARVIS_AIMOUSE_SDK_AUTO", "1") == "0":
        return 0
    try:
        fd = os.open(SPERRE, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            return halten()
        finally:
            os.close(fd)
    except (Fehler, OSError, subprocess.SubprocessError, tarfile.TarError, EOFError) as e:
        print(f"[AI-Mouse] WARNUNG: .NET-SDK nicht erneuert, das bisherige bleibt: {e}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
