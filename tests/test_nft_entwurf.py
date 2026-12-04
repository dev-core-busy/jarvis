#!/usr/bin/env python3
"""Waechter: jede nftables-Aenderung wird als Entwurf geprueft, bevor sie gilt.

WARUM (Haertungsliste Punkt 53, 2026-12-04): fuenf der sechs Stellen, die Regeln
laden, schickten sie ungeprueft an `nft -f`. Der Egress-Guard ueberschrieb dabei
zuerst seine Boot-Datei: eine abgelehnte Fassung haette die gute ersetzt, und nach
dem naechsten Start waere der netzgesperrte Sandbox-Benutzer frei im Netz gewesen.

AUSGEFUEHRT wird der echte Code mit einer `nft`-Attrappe, die jeden Aufruf
mitschreibt und den Entwurf auf Wunsch ablehnt. ausgang.sh prueft
test_ausgang_broker.py, das Speichern der Firewall test_firewall_*.py.

Exit 0 = gruen, 1 = FAIL, 2 = konnte nicht laufen.
Gegenprobe: tests/gegen_nft_entwurf.py
"""
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
# Die Gegenprobe legt sabotierte Kopien in einen eigenen Baum.
BAUM = Path(os.environ.get("JARVIS_NFT_BAUM") or REPO)
OK = FAIL = 0


def pruefe(bed, text):
    global OK, FAIL
    if bed:
        OK += 1
        print("  OK   " + text)
    else:
        FAIL += 1
        print("  FAIL " + text)


def abbruch(text):
    print("ABBRUCH: " + text)
    sys.exit(2)


TMP = Path(tempfile.mkdtemp(prefix="nft_entwurf_"))
PROT, ABLEHNEN = TMP / "aufrufe", TMP / "ablehnen"
NFT = TMP / "bin" / "nft"
NFT.parent.mkdir()
NFT.write_text("""#!/bin/bash
art=anders
[ "$1" = -f ] && art=laden
[ "$1" = -c ] && [ "$2" = -f ] && art=entwurf
datei="${@: -1}"
if [ $art != anders ]; then
    if [ "$datei" = - ]; then inhalt="$(cat)"; else inhalt="$(cat "$datei")"; fi
    echo "$art $(printf '%%s' "$inhalt" | md5sum | cut -c1-8) $([ -n "$inhalt" ] && echo voll || echo leer)" >> %s
fi
if [ $art = entwurf ] && [ -e %s ]; then echo 'Error: syntax error' >&2; exit 1; fi
exit 0
""" % (PROT, ABLEHNEN))
NFT.chmod(0o755)


def aufrufe():
    z = [x.split() for x in PROT.read_text().splitlines()] if PROT.exists() else []
    PROT.unlink(missing_ok=True)
    return z


def bewerte(name, gut, schlecht):
    """gut/schlecht: Aufrufe mit angenommenem bzw. abgelehntem Entwurf."""
    pruefe([a[0] for a in gut] == ["entwurf", "laden"], "%s: erst Entwurf, dann laden (%s)" % (name, [a[0] for a in gut]))
    pruefe(len(gut) == 2 and gut[0][1:] == gut[1][1:] and gut[0][2] == "voll", "%s: geprueft wird genau das Geladene" % name)
    pruefe([a[0] for a in schlecht] == ["entwurf"], "%s: abgelehnter Entwurf wird nicht geladen (%s)" % (name, [a[0] for a in schlecht]))


try:
    print("[1] Egress-Guard (backend/egress_guard.py)")
    quelle = BAUM / "backend" / "egress_guard.py"
    if not quelle.is_file():
        abbruch("egress_guard.py fehlt")
    gespeichert = []
    cfg = types.ModuleType("backend.config")
    cfg.config = types.SimpleNamespace(get_setting=lambda *a: "", save_setting=lambda k, v: gespeichert.append((k, v)))
    paket = types.ModuleType("backend")
    paket.__path__ = []
    sys.modules["backend"], sys.modules["backend.config"] = paket, cfg
    spec = importlib.util.spec_from_file_location("eg", quelle)
    eg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(eg)
    eg.NFT, eg.SYSTEMCTL, eg.RUNUSER = str(NFT), "/bin/true", "/bin/false"
    eg._uid = lambda n: 4242
    conf = TMP / "etc" / "egress.conf"
    conf.parent.mkdir()
    eg.NFT_CONF, eg.SVC_PATH = str(conf), str(TMP / "etc" / "egress.service")
    conf.write_text("ALT\n")
    ABLEHNEN.write_text("")
    erg = eg.setup()
    schlecht = aufrufe()
    pruefe(erg.get("ok") is False and "lehnt" in (erg.get("error") or ""), "abgelehnt: Fehler mit Grund (%s)" % erg.get("error"))
    pruefe(conf.is_file() and conf.read_text() == "ALT\n", "abgelehnt: die Boot-Datei bleibt die alte")
    pruefe(not gespeichert and not Path(eg.SVC_PATH).exists(), "abgelehnt: nichts weiter eingerichtet")
    pruefe([p.name for p in conf.parent.iterdir()] == ["egress.conf"], "abgelehnt: kein Entwurf bleibt liegen")
    ABLEHNEN.unlink()
    erg = eg.setup()
    gut = aufrufe()
    if not any(s["name"] == "Firewall geladen" for s in erg.get("steps", [])):
        abbruch("setup() lief mit angenommenem Entwurf nicht durch: %s" % erg)
    pruefe("4242" in conf.read_text() and "table inet" in conf.read_text(), "angenommen: die neue Fassung steht in der Boot-Datei")
    pruefe(sorted(p.name for p in conf.parent.iterdir()) == ["egress.conf", "egress.service"], "angenommen: kein Entwurf bleibt liegen")
    pruefe(oct(conf.stat().st_mode & 0o777) == "0o644", "Rechte der Boot-Datei wie bisher")
    bewerte("Egress-Guard", gut, schlecht)

    def shell(skript):
        r = subprocess.run(["bash", "-c", skript], capture_output=True, text=True, timeout=30,
                           env={"PATH": "%s:/usr/bin:/bin" % NFT.parent, "LANG": "C.UTF-8"})
        return r, aufrufe()

    print("[2] Firewall (deploy/security/firewall.sh)")
    fw = (BAUM / "deploy" / "security" / "firewall.sh").read_text(encoding="utf-8")
    m = re.search(r"^regeln_setzen_nft\(\) \{\n.*?^\}", fw, re.S | re.M)
    if not m:
        abbruch("regeln_setzen_nft nicht gefunden")
    sk = "set -euo pipefail\n_nft_regeln_text() { echo 'table inet x {}'; }\n%s\nregeln_setzen_nft\n" % m.group(0)
    r1, gut = shell(sk)
    ABLEHNEN.write_text("")
    r2, schlecht = shell(sk)
    ABLEHNEN.unlink()
    pruefe(r1.returncode == 0 and r2.returncode != 0, "Firewall: der Fehlschlag kommt beim Aufrufer an")
    bewerte("Firewall", gut, schlecht)

    print("[2b] --test und --anwenden melden die Ablehnung (ganzes Skript)")
    # Bis 2026-12-04 lief ein Fehlschlag weiter: --anwenden speicherte die alten
    # Regeln und meldete Erfolg, --test kuendigte einen Rueckfall an, der nichts
    # zurueckzunehmen hatte.
    if subprocess.run(["bash", "-c", "command -v iptables"], env={"PATH": "/usr/bin:/bin"}, capture_output=True).returncode == 0:
        abbruch("iptables liegt im Systempfad – der nft-Weg waere nicht messbar")
    SYS = TMP / "systemctl.log"
    for n, rumpf in (("systemctl", 'echo "$*" >> "%s"; [ "$1" = is-active ] && exit 3; exit 0' % SYS),
                     ("systemd-run", "exit 0"), ("ss", "exit 0")):
        q = NFT.parent / n
        q.write_text("#!/bin/sh\n%s\n" % rumpf)
        q.chmod(0o755)

    def ganz(aktion, ablehnen):
        d = TMP / ("fw_%s_%d" % (aktion.strip("-"), ablehnen))
        for n in ("etc", "sicherung", "units"):
            (d / n).mkdir(parents=True)
        SYS.unlink(missing_ok=True)
        ABLEHNEN.write_text("") if ablehnen else ABLEHNEN.unlink(missing_ok=True)
        r = subprocess.run(["bash", str(BAUM / "deploy/security/firewall.sh"), aktion], capture_output=True, text=True,
                           timeout=60, stdin=subprocess.DEVNULL,
                           env={"PATH": "%s:/usr/bin:/bin" % NFT.parent, "HOME": str(d), "JARVIS_FW_TEST": "1",
                                "JARVIS_FW_SICHERUNG": str(d / "sicherung"), "JARVIS_FW_ETC": str(d / "etc"),
                                "JARVIS_UNIT_DIR": str(d / "units"), "JARVIS_BROKER_CONF": str(d / "etc" / "broker.conf")})
        ABLEHNEN.unlink(missing_ok=True)
        aufrufe()
        return r, (d / "etc" / "firewall.nft").is_file(), SYS.read_text() if SYS.exists() else ""

    r, da, _ = ganz("--anwenden", False)
    if r.returncode != 0 or not da:
        abbruch("--anwenden laeuft im Sandkasten nicht durch: %s" % (r.stdout + r.stderr)[-400:])
    r, da, _ = ganz("--anwenden", True)
    pruefe(r.returncode != 0 and "lehnt die Regeln ab" in r.stderr, "--anwenden: Fehler statt Erfolg (Exit %d)" % r.returncode)
    pruefe(not da, "--anwenden: es wird nichts gespeichert")
    r, _, _ = ganz("--test", False)
    if r.returncode != 0 or "Wenn alles laeuft" not in r.stdout:
        abbruch("--test laeuft im Sandkasten nicht durch: %s" % (r.stdout + r.stderr)[-400:])
    r, _, sy = ganz("--test", True)
    pruefe(r.returncode != 0 and "Wenn alles laeuft" not in r.stdout, "--test: Fehler statt laufendem Test (Exit %d)" % r.returncode)
    pruefe("stop fw-rollback.timer" in sy, "--test: der Rueckfall-Timer ist wieder weg")

    print("[3] Desktop-Sperre (start_jarvis_root.sh)")
    st = (BAUM / "start_jarvis_root.sh").read_text(encoding="utf-8")
    m = re.search(r"^if command -v nft >/dev/null 2>&1; then\n(?:(?!^fi$).)*?_vnc_sperre_regeln.*?^fi$", st, re.S | re.M)
    if not m:
        abbruch("Block der Desktop-Sperre nicht gefunden")
    sk = "_vnc_sperre_regeln() { echo \"table inet y { $1 }\"; }\nVNC_UIDS='0, 1'\n%s\n" % m.group(0)
    r1, gut = shell(sk)
    ABLEHNEN.write_text("")
    r2, schlecht = shell(sk)
    ABLEHNEN.unlink()
    pruefe("nur fuer uid" in r1.stdout and "WARNUNG" not in r1.stderr, "Desktop-Sperre: Erfolg wird gemeldet")
    pruefe("WARNUNG" in r2.stderr, "Desktop-Sperre: Ablehnung wird gemeldet")
    bewerte("Desktop-Sperre", gut, schlecht)

    print("[3b] Sandbox-Sperren (backend/sandbox_grenzen.py)")
    spec = importlib.util.spec_from_file_location("sg", BAUM / "backend" / "sandbox_grenzen.py")
    sg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sg)
    if not callable(getattr(sg, "_nft_laden", None)):
        abbruch("_nft_laden fehlt in sandbox_grenzen.py")
    sg._nft = lambda: str(NFT)
    sg.os = types.SimpleNamespace(**{**vars(os), "geteuid": lambda: 0})
    sg.sandbox_uids = lambda *a, **k: [4242]
    for name, f in (("Loopback-Sperre", sg.lo_sperre_sicherstellen), ("Netz-Sperre", sg.netz_sperre_sicherstellen)):
        r1 = f(erzwingen=True)
        gut = aufrufe()
        ABLEHNEN.write_text("")
        r2 = f(erzwingen=True)
        schlecht = aufrufe()
        ABLEHNEN.unlink()
        pruefe(r1[0] is True and r2[0] is False, "%s: Erfolg und Ablehnung kommen beim Aufrufer an (%s, %s)" % (name, r1, r2))
        bewerte(name, gut, schlecht)

    print("[4] keine weitere Stelle laedt ungeprueft")
    # Wer `nft -f` ruft, prueft in derselben Datei mit `nft -c -f`. Ausgenommen sind
    # Units (ExecStart): sie laden beim Boot die vorher gepruefte Datei.
    treffer = {}
    for p in [BAUM / "start_jarvis_root.sh", *sorted((BAUM / "deploy").rglob("*.sh")), *sorted((BAUM / "backend").rglob("*.py"))]:
        t = "\n".join(z for z in p.read_text(encoding="utf-8", errors="replace").splitlines()
                      if not z.lstrip().startswith("#") and "ExecStart=" not in z and "ExecReload=" not in z)
        laden = len(re.findall(r'nft -f |\[NFT, "-f"|"nft", "-f"|_nft\(\), "-f"|\["-f", "-"\]', t))
        pruefen = len(re.findall(r'nft -c -f |\[NFT, "-c", "-f"|\["-c", "-f", "-"\]', t))
        if laden:
            treffer[p.relative_to(BAUM).as_posix()] = (laden, pruefen)
    pruefe(len(treffer) >= 5, "Positivkontrolle: bekannte Ladestellen gefunden (%s)" % sorted(treffer))
    ohne = [n for n, (a, b) in treffer.items() if not b]
    pruefe(not ohne, "jede davon prueft vorher (%s)" % (ohne or "alle"))
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print("ERGEBNIS: %d OK, %d FAIL" % (OK, FAIL))
sys.exit(0 if FAIL == 0 else 1)
