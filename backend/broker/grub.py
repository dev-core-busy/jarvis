"""GRUB-Kennwort (Haertung D6) aus der Oberflaeche: ein Schalter statt Handarbeit.

Die REGELN – was geschuetzt wird, warum der normale Start frei bleibt, wie ein
Fehlschlag zurueckgenommen wird – stehen nur in ``deploy/security/grub_kennwort.sh``,
dasselbe Skript, das auch die Konsole benutzt. Dieses Modul ruft es aus der
ROOT-EIGENEN Kopie (``CODE_ROOT``, Befund K1).

DAS KENNWORT ERZEUGT DER BROKER, nicht der Mensch und nicht das Backend: 20 Zeichen
aus ``secrets``, nur solche, die auf der amerikanischen GRUB-Tastatur an derselben
Stelle liegen und die man beim Abtippen nicht verwechselt. Es geht ueber stdin an das
Skript (nie als Argument) und GENAU EINMAL in der Antwort zurueck, damit der
Administrator es im Tresor ablegt. Gespeichert wird nur der PBKDF2-Wert; Audit und
Journal nennen es nicht. Verloren heisst: neu erzeugen, nicht wiederherstellen.

Freigabe-Code (meta.py): ``setzen`` und ``entfernen`` brauchen ihn. ``entfernen`` hebt
den Schutz der Konsole auf, ``setzen`` ueberschreibt ein im Tresor liegendes Kennwort.

Nur Standardbibliothek (System-Python des Brokers).
"""

from __future__ import annotations

import os
import secrets
import shutil
import subprocess
from pathlib import Path

from backend.broker import CODE_ROOT

SKRIPT = CODE_ROOT / "deploy" / "security" / "grub_kennwort.sh"
GRUB_D = Path(os.environ.get("JARVIS_GRUB_D", "/etc/grub.d"))
DATEI = GRUB_D / "01_jarvis_kennwort"
BENUTZER = "grubadmin"
LAENGE = 20
# Ohne y/z (Tastatur) und ohne l, o, I, O, 0, 1 (Verwechslung beim Abtippen)
ZEICHEN = "abcdefghijkmnpqrstuvwxABCDEFGHJKLMNPQRSTUVWX23456789"


def _lauf(aktion: str, eingabe: str = "", timeout: int = 180) -> subprocess.CompletedProcess:
    umg = dict(os.environ, LC_ALL="C.UTF-8", LANG="C.UTF-8")
    return subprocess.run(["bash", str(SKRIPT), aktion], input=eingabe, capture_output=True,
                          text=True, timeout=timeout, env=umg)


def _fehlertext(r: subprocess.CompletedProcess) -> str:
    for z in (r.stderr or "").splitlines():
        if z.startswith("FEHLER:"):
            return z[len("FEHLER:"):].strip()[:300]
    return "Das Skript ist gescheitert."


def status() -> dict:
    """geschuetzt: Kennwort UND freier Start in der wirksamen grub.cfg nachgewiesen.
    eingerichtet ohne geschuetzt heisst: da stimmt etwas nicht (hinweise)."""
    verfuegbar = SKRIPT.is_file() and (GRUB_D / "10_linux").is_file() and bool(shutil.which("grub-mkconfig"))
    erg = {"ok": True, "verfuegbar": verfuegbar, "eingerichtet": DATEI.is_file(), "geschuetzt": False,
           "hinweise": [], "seit": None, "benutzer": BENUTZER}
    if erg["eingerichtet"]:
        try:
            erg["seit"] = DATEI.stat().st_mtime
        except OSError:
            pass
    if not verfuegbar:
        return erg
    try:
        r = _lauf("--pruefen", timeout=30)
    except Exception as e:  # noqa: BLE001
        erg["hinweise"] = [str(e)[:200]]
        return erg
    erg["geschuetzt"] = r.returncode == 0
    erg["hinweise"] = [z[len("offen"):].strip()[:300] for z in r.stdout.splitlines() if z.startswith("offen")]
    return erg


def setzen() -> dict:
    """Neues Kennwort erzeugen und einrichten. Das Kennwort steht nur in dieser Antwort."""
    kennwort = "".join(secrets.choice(ZEICHEN) for _ in range(LAENGE))
    try:
        r = _lauf("--setzen", f"{kennwort}\n{kennwort}\n")
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "meldung": type(e).__name__}
    if r.returncode != 0:
        return {"ok": False, "rc": r.returncode, "meldung": _fehlertext(r)}
    return {"ok": True, "rc": 0, "meldung": "GRUB-Kennwort gesetzt", "benutzer": BENUTZER, "kennwort": kennwort}


def entfernen() -> dict:
    try:
        r = _lauf("--entfernen")
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "meldung": type(e).__name__}
    if r.returncode != 0:
        return {"ok": False, "rc": r.returncode, "meldung": _fehlertext(r)}
    return {"ok": True, "rc": 0, "meldung": "GRUB-Kennwort entfernt"}
