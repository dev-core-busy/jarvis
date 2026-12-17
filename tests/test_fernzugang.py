#!/usr/bin/env python3
"""Waechter: Fernzugang (SSH) aus der Oberflaeche – BSI M7 per Klick.

Ausgefuehrt wird der ECHTE Weg: ``backend/broker/meta.py`` -> ``fernzugang.py``
-> ``ssh_haertung.sh`` / ``firewall.sh``, alles in einem Sandkasten:

  * erfundenes System (passwd/group/Homes mit ECHTEN ed25519-Schluesseln, damit
    ``ssh-keygen -lf`` echte Fingerabdruecke liefert), broker.conf, sshd_config;
  * Attrappen NUR fuer das, was root bzw. das echte System braucht: ``nft``,
    ``systemctl``, ``systemd-run``, ``sshd`` (protokollieren ihre Aufrufe);
  * ein eigener Freigabe-Schluessel (``freigabe.einrichten`` im Sandkasten),
    damit Codes WIRKLICH vom Broker-Code geprueft werden.

Geprueft: Status (Konten, Fingerabdruecke, wer nach der Umstellung herein
kaeme), Test -> Bestaetigen/Verwerfen/Aus fuer die Haertung, Netze mit Test,
Rueckfall auf den URSPRUENGLICHEN Wert, Bestaetigen (persistiert), Abweisung
boeser Eingaben, Aussperr-Schutz, eigene Sitzung ausserhalb der Netze,
Freigabe-Code (fehlt/falsch/gueltig, verwerfen ohne Code), Audit, die drei
API-Endpunkte samt Admin-Pflicht (AST) und dass der Broker die Meta-Ops nicht
im Event-Loop ausfuehrt. Abschnitt 9 (seit 2026-12-10): Dienstports 80/443 nur aus
benannten Netzen – Mitschreiben/Sperren, Aussperr-Schutz ueber die Adresse der
Web-Sitzung, Rueckfall, Code, Auswertung der mitgeschriebenen Quellen.

``backend.config`` wird nicht importiert. Exit 0 = gruen, 1 = FAIL, 2 = konnte nicht laufen.
"""
from __future__ import annotations

import ast
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

OK = 0
FAIL = 0


def check(name: str, bed: bool, detail: str = "") -> None:
    global OK, FAIL
    if bed:
        OK += 1
        print("  OK   " + name)
    else:
        FAIL += 1
        print("  FAIL " + name + (" – " + str(detail) if detail else ""))


def abbruch(grund: str) -> None:
    print("ABBRUCH: " + grund)
    sys.exit(2)


def abschnitt(t: str) -> None:
    print("\n── " + t)


for werkzeug in ("bash", "ssh-keygen", "python3"):
    if not shutil.which(werkzeug):
        abbruch(f"{werkzeug} fehlt")

# ════════════════════════════════════════════════════════════════════════════
# Sandkasten
# ════════════════════════════════════════════════════════════════════════════
SK = Path(tempfile.mkdtemp(prefix="jv_fernzugang_"))
BIN = SK / "bin"
LOG = SK / "aufrufe.log"
TIMER = SK / "timer"
for d in (BIN, TIMER, SK / "etc", SK / "units", SK / "dropin", SK / "sicherung"):
    d.mkdir(parents=True)

# Attrappen – jede schreibt ihren Aufruf ins Protokoll
(BIN / "nft").write_text(f"""#!/bin/sh
eingabe=""
case "$*" in "-f -"|"-c -f -") eingabe="$(cat)" ;; esac
printf 'nft %s\\n%s\\n--ende--\\n' "$*" "$eingabe" >> "{LOG}"
if [ "$1" = "list" ] && [ "$2" = "ruleset" ]; then
    cat "{SK}/ruleset" 2>/dev/null
    exit 0
fi
if [ "$1" = "list" ]; then
    [ -f "{SK}/fw_eingerichtet" ] || exit 1
    echo "table inet jarvis_fw {{ }}"
fi
exit 0
""")
(BIN / "systemctl").write_text(f"""#!/bin/sh
printf 'systemctl %s\\n' "$*" >> "{LOG}"
case "$1" in
  is-active) for a in "$@"; do case "$a" in
      *.timer) [ -f "{TIMER}/$a" ] && exit 0 || exit 3;;
      xrdp|xrdp.service) [ -f "{SK}/xrdp_aktiv" ] && exit 0 || exit 3;;
    esac; done; exit 3;;
  stop) for a in "$@"; do case "$a" in *.timer) rm -f "{TIMER}/$a";; esac; done;;
  # xrdp-Zustand fuer den RDP-Schalter (Abschnitt 8): installiert, solange
  # xrdp_fehlt nicht liegt; enable --now startet, disable --now haelt an
  cat) case "$2" in xrdp*) [ -f "{SK}/xrdp_fehlt" ] && exit 1;; esac;;
  enable) case "$*" in *xrdp*) [ -f "{SK}/xrdp_startfehler" ] && exit 1; : > "{SK}/xrdp_aktiv";; esac;;
  disable) case "$*" in *xrdp*) rm -f "{SK}/xrdp_aktiv";; esac;;
esac
exit 0
""")
# ss: lauschende Sockets aus einer Datei (leer = nichts lauscht) – sonst haenge
# das Ergebnis am Rechner, auf dem der Waechter laeuft
(BIN / "ss").write_text(f"""#!/bin/sh
cat "{SK}/ss_aus" 2>/dev/null
exit 0
""")
(BIN / "systemd-run").write_text(f"""#!/bin/sh
printf 'systemd-run %s\\n' "$*" >> "{LOG}"
for a in "$@"; do case "$a" in --unit=*) n="${{a#--unit=}}"; printf '%s\\n' "$*" > "{TIMER}/$n.timer";; esac; done
exit 0
""")
(BIN / "sshd").write_text(f"""#!/bin/sh
cat "{SK}/sshd_T" 2>/dev/null
""")
# ip -o addr show / journalctl: Form wie auf DEV gemessen (Debian 13, 2026-10-06)
(BIN / "ip").write_text(f"""#!/bin/sh
cat "{SK}/ip_addr" 2>/dev/null
""")
(BIN / "journalctl").write_text(f"""#!/bin/sh
printf 'journalctl %s\\n' "$*" >> "{LOG}"
cat "{SK}/journal" 2>/dev/null
""")
for f in BIN.iterdir():
    f.chmod(0o755)
(SK / "sshd_T").write_text("port 22\npasswordauthentication yes\nkbdinteractiveauthentication no\n"
                           "permitrootlogin without-password\npubkeyauthentication yes\n")

PFAD = f"{BIN}:/usr/bin:/bin"
r = subprocess.run(["bash", "-c", "command -v iptables"], env={"PATH": PFAD},
                   capture_output=True, text=True)
if r.returncode == 0:
    abbruch(f"iptables liegt im Suchpfad ({r.stdout.strip()}) – der nft-Weg waere nicht messbar")

# Konten: root (Schluessel), admin (sudo, Schluessel), anna (sudo, ohne), dienst (nologin)
nutzer = {"root": 0, "admin": 1000, "anna": 1001, "dienst": 999}
passwd = []
FPS: dict[str, str] = {}
for n, uid in nutzer.items():
    home = SK / "home" / n
    (home / ".ssh").mkdir(parents=True)
    shell = "/usr/sbin/nologin" if n == "dienst" else "/bin/bash"
    passwd.append(f"{n}:x:{uid}:{uid}::{home}:{shell}")
    if n in ("root", "admin", "dienst"):
        schl = SK / f"key_{n}"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", f"{n}@test",
                        "-f", str(schl)], check=True)
        shutil.copy(f"{schl}.pub", home / ".ssh" / "authorized_keys")
        FPS[n] = subprocess.run(["ssh-keygen", "-lf", f"{schl}.pub"], capture_output=True,
                                text=True).stdout.split()[1]
(SK / "passwd").write_text("\n".join(passwd) + "\n")
(SK / "group").write_text("root:x:0:\nsudo:x:27:admin,anna,dienst\n")
(SK / "sshd_config").write_text(f"Include {SK / 'dropin'}/*.conf\nUsePAM yes\n")
KONF = SK / "etc" / "broker.conf"
KONF.write_text("QUELLE=github\n")

os.environ.update({
    "PATH": PFAD,
    "JARVIS_BROKER_CONF": str(KONF),
    "JARVIS_FW_RUECKFALL": str(SK / "etc" / "ssh-netze.rueckfall"),
    "JARVIS_FW_DIENST_RUECKFALL": str(SK / "etc" / "dienst-netze.rueckfall"),
    "JARVIS_SSH_FRIST": str(SK / "frist.json"),
    "JARVIS_SSH_TEST": "1",
    "JARVIS_SSHD_CONFIG": str(SK / "sshd_config"),
    "JARVIS_SSHD_DROPIN_DIR": str(SK / "dropin"),
    "JARVIS_PASSWD": str(SK / "passwd"),
    "JARVIS_GROUP": str(SK / "group"),
    "JARVIS_FW_TEST": "1",
    "JARVIS_FW_ETC": str(SK / "etc"),
    "JARVIS_UNIT_DIR": str(SK / "units"),
    "JARVIS_FW_SICHERUNG": str(SK / "sicherung"),
    "JARVIS_BROKER_FREIGABE_KEY": str(SK / "etc" / "freigabe.key"),
    "JARVIS_BROKER_FREIGABE_STATE": str(SK / "etc" / "freigabe.state"),
    "JARVIS_BROKER_POLICY": str(SK / "etc" / "policy.json"),
    "JARVIS_BROKER_AUDIT": str(SK / "audit.jsonl"),
})
os.environ.pop("SSH_CONNECTION", None)
os.environ.pop("SUDO_USER", None)

fz = importlib.import_module("backend.broker.fernzugang")
meta = importlib.import_module("backend.broker.meta")
freigabe = importlib.import_module("backend.broker.freigabe")
DROPIN = SK / "dropin" / "05-jarvis-haertung.conf"
RUECK = SK / "etc" / "ssh-netze.rueckfall"

# Sandkasten-Waechter: kein Pfad darf ins echte System zeigen
for name, p in (("BROKER_CONF", fz.BROKER_CONF), ("RUECKFALL", fz.RUECKFALL_NETZE),
                ("RUECKFALL_DIENST", fz.RUECKFALL_DIENST),
                ("FRIST", fz.FRIST_DATEI), ("FREIGABE", freigabe.SCHLUESSEL)):
    if not str(p).startswith(str(SK)):
        abbruch(f"{name} zeigt aus dem Sandkasten: {p}")


def konf(schluessel: str) -> str | None:
    return fz._konf().get(schluessel)


def log() -> str:
    return LOG.read_text() if LOG.exists() else ""


def log_leeren() -> None:
    LOG.write_text("")


def nft_regeln() -> str:
    """Der LETZTE per nft -f gesetzte Regelsatz."""
    teile = re.findall(r"nft -f -\n(.*?)\n--ende--", log(), re.S)
    return teile[-1] if teile else ""


def allgemein(regeln: str) -> set[str]:
    m = re.search(r"^\s*tcp dport \{([^}]*)\} ct state new accept\s*$", regeln, re.M)
    return {p.strip() for p in m.group(1).split(",")} if m else set()


# ════════════════════════════════════════════════════════════════════════════
abschnitt("1. Status")
st = fz.status()
if not st.get("ok") or not st.get("konten"):
    print(json.dumps(st, indent=1)[:2000])
    abbruch("status() liefert keine Konten (Messaufbau)")
kn = {k["name"]: k for k in st["konten"]}
check("Konten: root, admin, anna – nicht das nologin-Konto",
      set(kn) == {"root", "admin", "anna"}, set(kn))
check("Fingerabdruck admin = ssh-keygen -lf des hinterlegten Schluessels",
      [s["fingerabdruck"] for s in kn.get("admin", {}).get("schluessel", [])] == [FPS["admin"]],
      kn.get("admin"))
check("Typ/Kommentar mitgeliefert",
      (kn.get("admin", {}).get("schluessel") or [{}])[0].get("typ") == "ED25519"
      and (kn["admin"]["schluessel"][0].get("kommentar") == "admin@test"), kn.get("admin"))
check("anna ohne Schluessel zaehlt nicht", kn.get("anna", {}).get("zaehlt") is False)
check("admin mit Schluessel zaehlt", kn.get("admin", {}).get("zaehlt") is True)
check("root zaehlt bei SSH_ROOT=nein NICHT", kn.get("root", {}).get("zaehlt") is False)
check("zugang_moeglich je Modus", st.get("zugang_moeglich") == {"nein": True, "schluessel": True},
      st.get("zugang_moeglich"))
check("sshd -T ausgewertet", st.get("sshd", {}).get("passwordauthentication") == "yes", st.get("sshd"))
check("Paketfilter nicht eingerichtet erkannt", st.get("firewall_eingerichtet") is False)
check("kein Test laeuft", not st["test"]["haertung"]["laeuft"] and not st["test"]["netze"]["laeuft"])
KONF.write_text("SSH_ROOT=schluessel\n")
st2 = fz.status()
check("root zaehlt bei SSH_ROOT=schluessel",
      next(k for k in st2["konten"] if k["name"] == "root")["zaehlt"] is True)
KONF.write_text("QUELLE=github\n")

# ════════════════════════════════════════════════════════════════════════════
abschnitt("2. Haertung: test -> bestaetigen / verwerfen / aus")
r = fz.haertung("test", "falsch")
check("ungueltiger root_modus abgewiesen, nichts geschrieben",
      not r["ok"] and not DROPIN.exists() and konf("SSH_ROOT") is None, r)
r = fz.haertung("test", "nein")
check("test: ok", r["ok"], r)
check("test: Drop-in mit PasswordAuthentication no",
      DROPIN.is_file() and "PasswordAuthentication no" in DROPIN.read_text())
check("test: SSH_ROOT=nein in broker.conf", konf("SSH_ROOT") == "nein")
def frist(art: str) -> float:
    """Gemerktes Fristende oder 0 – wirft nie (eine fehlende Datei ist ein FAIL, kein Absturz)."""
    try:
        return float(json.loads((SK / "frist.json").read_text()).get(art) or 0)
    except Exception:  # noqa: BLE001
        return 0.0


check("test: Frist gemerkt (~300 s)", abs(frist("haertung") - (time.time() + 300)) < 30,
      frist("haertung"))
check("test: SSH_HAERTUNG noch NICHT an (erst nach Bestaetigung)", konf("SSH_HAERTUNG") is None)
r = fz.haertung("bestaetigen")
check("bestaetigen ohne laufenden Timer abgewiesen", not r["ok"] and konf("SSH_HAERTUNG") is None, r)
(TIMER / "ssh-rollback.timer").write_text("x")
st = fz.status()
check("Status meldet laufenden Test mit Restfrist",
      st["test"]["haertung"]["laeuft"] and 250 < (st["test"]["haertung"]["rest_s"] or 0) <= 300,
      st["test"]["haertung"])
r = fz.haertung("bestaetigen")
check("bestaetigen im Test: ok, SSH_HAERTUNG=an", r["ok"] and konf("SSH_HAERTUNG") == "an", r)
check("…Timer gestoppt", not (TIMER / "ssh-rollback.timer").exists())
(TIMER / "ssh-rollback.timer").write_text("x")   # ein verirrter Timer nach der Bestaetigung
r = fz.haertung("verwerfen")
check("verwerfen (ohne Code) nimmt eine BESTAETIGTE Haertung nicht zurueck",
      not r["ok"] and DROPIN.is_file(), r)
(TIMER / "ssh-rollback.timer").unlink()
r = fz.haertung("test", "schluessel")
check("erneuter Test bei aktiver Haertung abgewiesen (Rueckfall wuerde sie entfernen)",
      not r["ok"] and r.get("rc") == 6 and DROPIN.is_file(), r)
# Code-Review 2026-10-07: der abgewiesene Test liess SSH_ROOT=schluessel stehen,
# und der naechste Broker-Start schrieb es per --erneuern in die sshd-Konfiguration.
check("⚠ …und SSH_ROOT bleibt beim bestaetigten Wert (nein), nicht 'schluessel'",
      konf("SSH_ROOT") == "nein", konf("SSH_ROOT"))
r = fz.haertung("verwerfen")
check("verwerfen ohne Test abgewiesen, Drop-in bleibt", not r["ok"] and DROPIN.is_file(), r)
r = fz.haertung("aus")
check("aus: Drop-in weg, SSH_HAERTUNG=aus", r["ok"] and not DROPIN.exists()
      and konf("SSH_HAERTUNG") == "aus", r)
KONF.write_text("QUELLE=github\n")
fz.haertung("test", "nein")
(TIMER / "ssh-rollback.timer").write_text("x")
r = fz.haertung("verwerfen")
check("verwerfen im Test: Drop-in weg", r["ok"] and not DROPIN.exists(), r)

abschnitt("3. Aussperr-Schutz kommt aus dem Skript")
KONF.write_text("QUELLE=github\n")
gespart = (SK / "home" / "admin" / ".ssh" / "authorized_keys").read_text()
(SK / "home" / "admin" / ".ssh" / "authorized_keys").unlink()
r = fz.haertung("test", "nein")
check("niemand kaeme herein -> abgewiesen (rc 3), Meldung nennt den Grund",
      not r["ok"] and r.get("rc") == 3 and "ABBRUCH" in r.get("meldung", "")
      and not DROPIN.exists(), r)
check("⚠ …und SSH_ROOT steht danach NICHT in broker.conf (war vorher nicht da)",
      konf("SSH_ROOT") is None and "QUELLE=github" in KONF.read_text(), KONF.read_text())
r = fz.haertung("test", "schluessel")
check("…mit root per Schluessel geht es (root hat einen)", r["ok"], r)
fz.haertung("aus")
(SK / "home" / "admin" / ".ssh" / "authorized_keys").write_text(gespart)
KONF.write_text("QUELLE=github\n")

# ════════════════════════════════════════════════════════════════════════════
abschnitt("4. Netze")
log_leeren()
r = fz.netze("test", "192.0.2.0/24; touch /tmp/x")
check("Steuerzeichen abgewiesen, Skript nicht aufgerufen",
      not r["ok"] and log() == "" and konf("SSH_NETZE") is None, r)
r = fz.netze("test", "192.0.2.0/24")
check("Paketfilter nicht eingerichtet -> abgewiesen (rc 7)",
      not r["ok"] and r.get("rc") == 7 and konf("SSH_NETZE") is None and not RUECK.exists(), r)
(SK / "fw_eingerichtet").write_text("1")
check("…danach als eingerichtet erkannt", fz.status()["firewall_eingerichtet"] is True)
r = fz.netze("test", "999.1.1.1/8")
check("ungueltiges Netz abgewiesen, nichts geaendert",
      not r["ok"] and konf("SSH_NETZE") is None and not RUECK.exists(), r)

KONF.write_text('QUELLE=github\nSSH_NETZE="198.51.100.0/24"\n')
log_leeren()
r = fz.netze("test", "192.0.2.0/24 203.0.113.7")
check("test: ok", r["ok"], r)
check("test: Wert normiert in broker.conf", konf("SSH_NETZE") == "192.0.2.0/24 203.0.113.7/32",
      konf("SSH_NETZE"))
check("test: Rueckfall-Datei haelt den ALTEN Wert",
      RUECK.is_file() and RUECK.read_text().strip() == "198.51.100.0/24")
tm = (TIMER / "fw-ssh-rueckfall.timer")
check("test: Rueckfall-Timer mit --rueckfall gesetzt",
      tm.is_file() and "--rueckfall" in tm.read_text() and "--on-active=300" in tm.read_text(),
      tm.read_text() if tm.exists() else "")
regeln = nft_regeln()
check("test: Regeln gesetzt – 22 nicht mehr allgemein",
      "22" not in allgemein(regeln) and "443" in allgemein(regeln), allgemein(regeln))
check("test: 22 nur aus den neuen Netzen",
      re.search(r"ip saddr \{ 192\.0\.2\.0/24, 203\.0\.113\.7/32 \} tcp dport 22", regeln) is not None,
      regeln)
check("test: NICHT persistiert", not (SK / "etc" / "firewall.nft").exists())
st = fz.status()
check("Status: Netze-Test laeuft, Restfrist", st["test"]["netze"]["laeuft"]
      and (st["test"]["netze"]["rest_s"] or 0) > 250, st["test"]["netze"])
r = fz.netze("test", "192.0.2.128/25")
check("zweiter Test: Rueckfall bleibt der URSPRUENGLICHE Wert",
      r["ok"] and RUECK.read_text().strip() == "198.51.100.0/24", RUECK.read_text())
# Der Timer laeuft ab: GENAU den Befehl ausfuehren, den systemd-run bekommen hat
befehl = tm.read_text().split()
idx = befehl.index("--rueckfall") if "--rueckfall" in befehl else -1
log_leeren()
if idx > 0:
    subprocess.run(befehl[idx - 2:idx + 1], capture_output=True, text=True, timeout=60)
check("Ablauf der Frist: alter Wert zurueck", konf("SSH_NETZE") == "198.51.100.0/24",
      konf("SSH_NETZE"))
check("…Rueckfall-Datei weg", not RUECK.exists())
check("…Regeln wieder mit dem alten Netz",
      "198.51.100.0/24" in nft_regeln() and "192.0.2.128/25" not in nft_regeln(), nft_regeln())

r = fz.netze("test", "192.0.2.0/24")
(TIMER / "fw-ssh-rueckfall.timer").write_text("x")
r = fz.netze("verwerfen")
check("verwerfen: alter Wert zurueck, Datei weg",
      r["ok"] and konf("SSH_NETZE") == "198.51.100.0/24" and not RUECK.exists(), r)
r = fz.netze("verwerfen")
check("verwerfen ohne Test abgewiesen", not r["ok"], r)
r = fz.netze("bestaetigen")
check("bestaetigen ohne Test abgewiesen", not r["ok"], r)

fz.netze("test", "192.0.2.0/24")
r = fz.netze("bestaetigen")
check("bestaetigen: ok, neuer Wert bleibt", r["ok"] and konf("SSH_NETZE") == "192.0.2.0/24", r)
check("…Rueckfall-Datei weg, Timer gestoppt",
      not RUECK.exists() and not (TIMER / "fw-ssh-rueckfall.timer").exists())
check("…persistiert (Regeldatei + Boot-Unit)",
      (SK / "etc" / "firewall.nft").is_file() and (SK / "units" / "jarvis-firewall.service").is_file())

r = fz.netze("test", "")
check("leer = aus allen Netzen: 22 wieder allgemein",
      r["ok"] and konf("SSH_NETZE") == "" and "22" in allgemein(nft_regeln()), (r, allgemein(nft_regeln())))
fz.netze("verwerfen")

os.environ["SSH_CONNECTION"] = "203.0.113.50 50000 192.0.2.254 22"
r = fz.netze("test", "192.0.2.0/24")
check("eigene SSH-Sitzung ausserhalb -> rc 3, alter Wert zurueck, keine Rueckfall-Datei",
      not r["ok"] and r.get("rc") == 3 and konf("SSH_NETZE") == "192.0.2.0/24"
      and not RUECK.exists(), (r, konf("SSH_NETZE")))
os.environ.pop("SSH_CONNECTION")

# ════════════════════════════════════════════════════════════════════════════
abschnitt("5. Freigabe-Code + Audit (meta.py)")
KONF.write_text("QUELLE=github\n")
r = meta.behandeln("broker.ssh_haertung", {"aktion": "test", "root_modus": "nein", "by": "admin"})
check("ohne eingerichteten Code: abgewiesen, nichts geschrieben",
      r.get("ok") is False and r.get("grund") == "nicht_eingerichtet" and not DROPIN.exists(), r)
freigabe.einrichten()
schluessel = freigabe._lade()
if schluessel is None:
    abbruch("Freigabe-Schluessel im Sandkasten nicht ladbar (Messaufbau)")
r = meta.behandeln("broker.ssh_haertung", {"aktion": "test", "root_modus": "nein", "by": "admin",
                                            "nachweis": "000000"})
check("falscher Code: abgewiesen", r.get("ok") is False and r.get("grund") in
      ("nachweis_falsch", "nachweis_verbraucht") and not DROPIN.exists(), r)
r = meta.behandeln("broker.ssh_haertung", {"aktion": "test", "root_modus": "nein", "by": "admin"})
check("fehlender Code: abgewiesen", r.get("grund") == "nachweis_fehlt" and not DROPIN.exists(), r)
code = freigabe._code(schluessel, int(time.time() // freigabe.SCHRITT_S))
r = meta.behandeln("broker.ssh_haertung", {"aktion": "test", "root_modus": "nein", "by": "admin",
                                            "nachweis": code})
check("gueltiger Code: Test laeuft", r.get("ok") is True and DROPIN.is_file(), r)
r = meta.behandeln("broker.ssh_haertung", {"aktion": "aus", "by": "admin", "nachweis": code})
check("derselbe Code ein zweites Mal: abgewiesen",
      r.get("grund") == "nachweis_verbraucht" and DROPIN.is_file(), r)
(TIMER / "ssh-rollback.timer").write_text("x")
r = meta.behandeln("broker.ssh_haertung", {"aktion": "verwerfen", "by": "admin"})
check("verwerfen ohne Code geht durch (stellt nur den alten Stand her)",
      r.get("ok") is True and not DROPIN.exists(), r)
r = meta.behandeln("broker.ssh_netze", {"aktion": "test", "netze": "192.0.2.0/24", "by": "admin"})
check("Netze ohne Code: abgewiesen", r.get("grund") == "nachweis_fehlt" and not RUECK.exists(), r)
audit = [json.loads(z) for z in (SK / "audit.jsonl").read_text().splitlines() if z.strip()]
check("Audit: abgewiesene Versuche stehen drin",
      any(a.get("op") == "broker.ssh_haertung" and a.get("decision") == "abgewiesen" for a in audit))
check("Audit: ausgefuehrter Test mit root_modus",
      any(a.get("op") == "broker.ssh_haertung" and a.get("decision") == "executed"
          and "root_modus=nein" in (a.get("info") or "") for a in audit))
st = meta.behandeln("broker.ssh_status", {})
check("broker.ssh_status ohne Code", st.get("ok") is True and "konten" in st)

# ════════════════════════════════════════════════════════════════════════════
abschnitt("6. Vorschlaege fuer den Netze-Helfer")
(SK / "ip_addr").write_text(
    "1: lo    inet 127.0.0.1/8 scope host lo\\       valid_lft forever preferred_lft forever\n"
    "1: lo    inet6 ::1/128 scope host noprefixroute \\       valid_lft forever\n"
    "2: ens192    inet 198.51.100.30/22 brd 198.51.103.255 scope global ens192\\       valid_lft forever\n"
    "2: ens192    inet6 2001:db8:5::30/64 scope global \\       valid_lft forever\n"
    "2: ens192    inet6 fe80::250:56ff:fe94:e3a5/64 scope link \\       valid_lft forever\n"
    "3: tailscale0    inet 100.64.12.34/32 scope global tailscale0\\       valid_lft forever\n"
    "4: wg0    inet 10.9.0.5/32 scope global wg0\\       valid_lft forever\n")
zeilen = []
for i in range(20):
    zeilen.append(f"2026-09-{10 + i:02d}T10:00:00+02:00 host sshd-session[1]: Accepted publickey for root "
                  f"from 192.0.2.{i + 1} port 5000{i} ssh2: RSA SHA256:x")
zeilen += [
    "2026-10-06T09:00:00+02:00 host sshd-session[2]: Accepted publickey for root from 203.0.113.7 port 1 ssh2: ED25519 SHA256:y",
    "2026-10-05T09:00:00+02:00 host sshd-session[3]: Accepted password for kollege from 203.0.113.7 port 2 ssh2",
    "2026-10-06T08:00:00+02:00 host sshd-session[4]: Failed password for root from 198.51.100.99 port 3 ssh2",
    "2026-10-06T07:00:00+02:00 host sshd-session[5]: Accepted publickey for root from 2001:db8:5::99 port 4 ssh2: RSA SHA256:z",
    "2026-10-06T06:00:00+02:00 host sshd-session[6]: Accepted publickey for root from kein-ip port 5 ssh2: RSA SHA256:z",
]
(SK / "journal").write_text("\n".join(zeilen) + "\n")
vs = fz._vorschlaege()
check("lokale Netze: IPv4 + IPv6 der Schnittstelle, Host-Bits genullt",
      vs["lokal"] == [{"netz": "198.51.100.0/22", "schnittstelle": "ens192"},
                      {"netz": "2001:db8:5::/64", "schnittstelle": "ens192"}], vs["lokal"])
check("Einzeladressen (/32, z. B. VPN-Tunnel) sind kein Netz-Vorschlag",
      not any(l["schnittstelle"] == "wg0" for l in vs["lokal"]), vs["lokal"])
check("Tailscale erkannt", vs["tailscale"] is True)
an = {a["ip"]: a for a in vs["anmeldungen"]}
check("hoechstens 15 Adressen", len(vs["anmeldungen"]) == 15, len(vs["anmeldungen"]))
check("juengste zuerst", vs["anmeldungen"][0]["ip"] == "203.0.113.7", vs["anmeldungen"][0])
check("je Adresse gezaehlt, Konten gesammelt, juengster Zeitpunkt",
      an.get("203.0.113.7", {}).get("anzahl") == 2
      and an["203.0.113.7"]["konten"] == ["root", "kollege"]
      and an["203.0.113.7"]["zuletzt"].startswith("2026-10-06T09"), an.get("203.0.113.7"))
check("IPv6-Quelle mitgenommen", "2001:db8:5::99" in an)
check("Fehlversuche zaehlen NICHT", "198.51.100.99" not in an)
check("keine Nicht-Adresse", "kein-ip" not in an)
check("die aeltesten fallen bei mehr als 15 heraus",
      "192.0.2.1" not in an and "192.0.2.20" in an)
check("Journal: nur die SSH-Units, 30 Tage", re.search(r"journalctl .*-u ssh -u sshd --since -30d", log()) is not None)
check("Vorschlaege stehen im Status", fz.status().get("vorschlaege", {}).get("tailscale") is True)
(SK / "journal").write_text("")
(SK / "ip_addr").write_text("")
leer = fz._vorschlaege()
check("ohne Daten: leere Listen, kein Fehler",
      leer == {"lokal": [], "tailscale": False, "anmeldungen": []}, leer)

# ════════════════════════════════════════════════════════════════════════════
abschnitt("6b. Schluessel hinterlegen / entfernen (seit 2026-10-20)")
KONF.write_text("QUELLE=github\n")
for t in TIMER.iterdir():
    t.unlink()


def neuer_schluessel(name: str, art: str = "ed25519", bits: str = "") -> tuple[str, str, str]:
    """(oeffentliche Zeile, Fingerabdruck laut ssh-keygen, privater Text)."""
    f = SK / f"neu_{name}"
    befehl = ["ssh-keygen", "-q", "-t", art, "-N", "", "-C", f"{name}@rechner", "-f", str(f)]
    if bits:
        befehl[4:4] = ["-b", bits]
    subprocess.run(befehl, check=True)
    fp = subprocess.run(["ssh-keygen", "-lf", f"{f}.pub"], capture_output=True, text=True).stdout.split()[1]
    return Path(f"{f}.pub").read_text().strip(), fp, Path(f).read_text()


def ak(n: str, datei: str = "authorized_keys") -> Path:
    return SK / "home" / n / ".ssh" / datei


def lies(pf: Path) -> str:
    return pf.read_text() if pf.exists() and not pf.is_symlink() else ""


PUB, FP_NEU, PRIV = neuer_schluessel("anna")
shutil.rmtree(SK / "home" / "anna" / ".ssh")
r = fz.schluessel("hinzufuegen", "anna", PUB)
check("hinzufuegen: ok, als neu gemeldet, Fingerabdruck = ssh-keygen",
      r.get("ok") is True and r.get("neu") is True and r.get("fingerabdruck") == FP_NEU, r)
check(".ssh fehlte: vom Broker mit 0700 angelegt",
      (SK / "home" / "anna" / ".ssh").is_dir()
      and ((SK / "home" / "anna" / ".ssh").stat().st_mode & 0o777) == 0o700,
      oct((SK / "home" / "anna" / ".ssh").stat().st_mode) if (SK / "home" / "anna" / ".ssh").exists() else "fehlt")
check("authorized_keys mit 0600", ak("anna").is_file() and (ak("anna").stat().st_mode & 0o777) == 0o600)
check("Inhalt: genau die eine Zeile, Typ + Daten + Kommentar", lies(ak("anna")) == PUB + "\n", lies(ak("anna")))
kn = {k["name"]: k for k in fz.status()["konten"]}
check("Status: anna mit dem neuen Fingerabdruck, zaehlt jetzt",
      [x["fingerabdruck"] for x in kn["anna"]["schluessel"]] == [FP_NEU] and kn["anna"]["zaehlt"] is True, kn["anna"])
r = fz.schluessel("hinzufuegen", "anna", PUB)
check("derselbe Schluessel nochmal: ok, nicht neu, keine zweite Zeile",
      r.get("ok") is True and r.get("neu") is False and lies(ak("anna")).count("\n") == 1, r)

# Abweisungen – jede ohne Aenderung an der Datei
vorher_anna = lies(ak("anna"))
typ, daten = PUB.split()[:2]
PUB_RSA_KLEIN, _, _ = neuer_schluessel("klein", "rsa", "2048")
PUB_RSA_OK, FP_RSA, _ = neuer_schluessel("gross", "rsa", "3072")
boese = {
    "privater Schluessel": (PRIV, "PRIVATER"),
    "Option command= davor": (f'command="/bin/sh" {PUB}', "unterstützter"),
    "Option from= davor": (f'from="0.0.0.0/0" {PUB}', "unterstützter"),
    "zwei Zeilen": (PUB + "\n" + PUB_RSA_OK, "genau einen"),
    "unbekannter Typ (ssh-dss)": (f"ssh-dss {daten}", "unterstützter"),
    "Typ passt nicht zu den Daten": (f"ssh-rsa {daten} x", "Typangabe"),
    "kaputtes base64": (f"{typ} {daten[:-5]}!!!!!", "unterstützter"),
    "abgeschnittene Daten": (f"{typ} {daten[:20]}", "ssh-keygen lehnt"),
    "RSA 2048": (PUB_RSA_KLEIN, "zu schwach"),
    "leer": ("   ", "Kein Schlüssel"),
}
for name, (text, erwartet) in boese.items():
    r = fz.schluessel("hinzufuegen", "anna", text)
    check(f"abgewiesen: {name}", r.get("ok") is False and erwartet in r.get("meldung", "")
          and lies(ak("anna")) == vorher_anna, r)
r = fz.schluessel("hinzufuegen", "anna", PUB_RSA_OK)
check("RSA 3072: angenommen", r.get("ok") is True and r.get("fingerabdruck") == FP_RSA, r)
vorher_anna = lies(ak("anna"))
pub_k, fp_k, _ = neuer_schluessel("kommentar")
r = fz.schluessel("hinzufuegen", "anna", f"{pub_k.rsplit(' ', 1)[0]} a\x07b\x1b[31mc")
zeile = lies(ak("anna")).splitlines()[-1] if r.get("ok") else ""
check("Steuerzeichen im Kommentar werden entfernt",
      r.get("ok") is True and zeile.endswith(" ab[31mc") and all(c.isprintable() for c in zeile), repr(zeile))

for konto in ("dienst", "kollege", "../root", ""):
    vorher_d = lies(ak("dienst"))
    r = fz.schluessel("hinzufuegen", konto, PUB)
    check(f"Konto {konto!r}: abgewiesen (nur die angezeigten Administrator-Konten)",
          r.get("ok") is False and "Unbekanntes Konto" in r.get("meldung", "") and lies(ak("dienst")) == vorher_d, r)

# Symlinks: root schreibt nie ueber einen Link hinaus
ZIEL = SK / "fremd.txt"
ZIEL.write_text("unberuehrt\n")
admin_ak = ak("admin")
admin_alt = admin_ak.read_text()
admin_ak.rename(SK / "admin_ak.bak")
admin_ak.symlink_to(ZIEL)
r = fz.schluessel("hinzufuegen", "admin", PUB)
check("authorized_keys ist ein Symlink: abgewiesen, Ziel unberuehrt",
      r.get("ok") is False and ZIEL.read_text() == "unberuehrt\n" and admin_ak.is_symlink(), r)
admin_ak.unlink()
ssh_admin = SK / "home" / "admin" / ".ssh"
ssh_admin.rename(SK / "admin_ssh.bak")
(SK / "fremd_dir").mkdir()
ssh_admin.symlink_to(SK / "fremd_dir")
r = fz.schluessel("hinzufuegen", "admin", PUB)
check(".ssh ist ein Symlink: abgewiesen, nichts im Ziel angelegt",
      r.get("ok") is False and not any((SK / "fremd_dir").iterdir()), r)
ssh_admin.unlink()
(SK / "admin_ssh.bak").rename(ssh_admin)
(SK / "admin_ak.bak").rename(admin_ak)
check("Positivkontrolle: admin wiederhergestellt", admin_ak.read_text() == admin_alt)

# Entfernen
ak("anna").write_text("# Kommentarzeile bleibt\n" + lies(ak("anna")))
r = fz.schluessel("entfernen", "anna", fingerabdruck=FP_NEU)
rest = lies(ak("anna"))
check("entfernen: ok, Zeile weg, Kommentar und andere Schluessel bleiben",
      r.get("ok") is True and PUB.split()[1] not in rest and "# Kommentarzeile bleibt" in rest
      and PUB_RSA_OK.split()[1] in rest, rest)
check("entfernen: Rechte bleiben 0600", (ak("anna").stat().st_mode & 0o777) == 0o600)
for fp_falsch, grund in (("SHA256:quatsch", "Ungültiger"), (FP_NEU, "nicht hinterlegt"),
                         ("SHA256:" + "A" * 43, "nicht hinterlegt")):
    r = fz.schluessel("entfernen", "anna", fingerabdruck=fp_falsch)
    check(f"entfernen {fp_falsch[:16]}…: abgewiesen ({grund})",
          r.get("ok") is False and grund in r.get("meldung", "") and lies(ak("anna")) == rest, r)
r = fz.schluessel("entfernen", "dienst", fingerabdruck=FPS["dienst"])
check("entfernen beim nologin-Konto: abgewiesen", r.get("ok") is False and lies(ak("dienst")), r)
# authorized_keys2 zaehlt mit
root2 = ak("root", "authorized_keys2")
shutil.copy(SK / "key_root.pub", root2)
r = fz.schluessel("entfernen", "root", fingerabdruck=FPS["root"])
check("entfernen raeumt authorized_keys UND authorized_keys2",
      r.get("ok") is True and FPS["root"] not in json.dumps(fz.status()["konten"]), r)

# Aussperr-Schutz: Haertung an, root zaehlt nicht (SSH_ROOT=nein); anna vorher leeren,
# damit admin das einzige zaehlende Konto ist
fz.schluessel("entfernen", "anna", fingerabdruck=FP_RSA)
fz.schluessel("entfernen", "anna", fingerabdruck=fp_k)
KONF.write_text("SSH_HAERTUNG=an\n")
r = fz.schluessel("entfernen", "admin", fingerabdruck=FPS["admin"])
check("Aussperr-Schutz: letzter zaehlender Schluessel bleibt (Haertung an)",
      r.get("ok") is False and "ABBRUCH" in r.get("meldung", "") and admin_ak.read_text() == admin_alt, r)
KONF.write_text("QUELLE=github\n")
(TIMER / "ssh-rollback.timer").write_text("x")
r = fz.schluessel("entfernen", "admin", fingerabdruck=FPS["admin"])
check("Aussperr-Schutz greift auch waehrend eines Tests",
      r.get("ok") is False and "ABBRUCH" in r.get("meldung", ""), r)
(TIMER / "ssh-rollback.timer").unlink()
fz.schluessel("hinzufuegen", "anna", PUB)
KONF.write_text("SSH_HAERTUNG=an\n")
r = fz.schluessel("entfernen", "admin", fingerabdruck=FPS["admin"])
check("…mit einem anderen zaehlenden Konto (anna) geht es",
      r.get("ok") is True and FPS["admin"] not in lies(admin_ak), r)
KONF.write_text("QUELLE=github\n")
admin_ak.write_text(admin_alt)

# Ueber meta.py: immer Code, Audit mit Fingerabdruck
freigabe.ZUSTAND.unlink(missing_ok=True)   # Wiederholschutz/Sperre aus Abschnitt 5 (Sandkasten)
vorher_anna = lies(ak("anna"))
r = meta.behandeln("broker.ssh_schluessel", {"aktion": "entfernen", "konto": "anna",
                                              "fingerabdruck": FP_NEU, "by": "admin"})
check("meta: entfernen ohne Code abgewiesen", r.get("grund") == "nachweis_fehlt"
      and lies(ak("anna")) == vorher_anna, r)
pub_m, fp_m, _ = neuer_schluessel("meta")
r = meta.behandeln("broker.ssh_schluessel", {"aktion": "hinzufuegen", "konto": "anna",
                                              "schluessel": pub_m, "by": "admin", "nachweis": "000000"})
check("meta: hinzufuegen mit falschem Code abgewiesen", r.get("ok") is False and r.get("grund")
      and fp_m not in json.dumps(fz.status()["konten"]), r)
freigabe.ZUSTAND.unlink(missing_ok=True)
code = freigabe._code(schluessel, int(time.time() // freigabe.SCHRITT_S))
r = meta.behandeln("broker.ssh_schluessel", {"aktion": "hinzufuegen", "konto": "anna",
                                              "schluessel": pub_m, "by": "admin", "nachweis": code})
check("meta: mit gueltigem Code hinterlegt", r.get("ok") is True and r.get("fingerabdruck") == fp_m, r)
audit = [json.loads(z) for z in (SK / "audit.jsonl").read_text().splitlines() if z.strip()]
check("Audit: Vorgang mit Konto und Fingerabdruck",
      any(a.get("op") == "broker.ssh_schluessel" and a.get("decision") == "executed"
          and a.get("key") == "broker.ssh_schluessel:hinzufuegen:anna"
          and fp_m in (a.get("info") or "") for a in audit), audit[-1:])
check("Audit: abgewiesener Versuch steht drin",
      any(a.get("op") == "broker.ssh_schluessel" and a.get("decision") == "abgewiesen" for a in audit))

# SSH-Fehlanmeldungen am Zahnrad zuruecksetzen (2026-11-29): immer mit Code, auditiert
ueberw = importlib.import_module("backend.ueberwachung")
UE_Z = SK / "ueberw" / "zustand.json"
UE_Z.parent.mkdir()
_ue_alt = (ueberw.ZUSTAND_DATEI, ueberw.melden)
ueberw.ZUSTAND_DATEI = UE_Z
ueberw.melden = lambda m: None          # kein echtes syslog im Sandkasten
_t = time.time()
UE_Z.write_text(json.dumps({"version": 1, "zeit": _t, "stufe": "warnung", "befunde": [
    {"id": "ssh", "art": "ssh_fehl", "stufe": "warnung", "text": "8 fehlgeschlagene", "werte": {"anzahl": 8}}],
    "ereignisse": [{"zeit": _t - 60, "art": "ssh", "anzahl": 8, "ip": "198.51.100.15"}],
    "ssh_gezaehlt": {}, "cursor": {}}))
ue_vorher = UE_Z.read_text()
freigabe.ZUSTAND.unlink(missing_ok=True)
r = meta.behandeln("broker.ssh_fehl_zuruecksetzen", {"by": "admin"})
check("meta: Zuruecksetzen ohne Code abgewiesen, Zustand unberuehrt",
      r.get("grund") == "nachweis_fehlt" and UE_Z.read_text() == ue_vorher, r)
r = meta.behandeln("broker.ssh_fehl_zuruecksetzen", {"by": "admin", "nachweis": "000000"})
check("meta: Zuruecksetzen mit falschem Code abgewiesen", r.get("ok") is False and r.get("grund")
      and UE_Z.read_text() == ue_vorher, r)
freigabe.ZUSTAND.unlink(missing_ok=True)
code = freigabe._code(schluessel, int(time.time() // freigabe.SCHRITT_S))
r = meta.behandeln("broker.ssh_fehl_zuruecksetzen", {"by": "admin", "nachweis": code})
_nach = json.loads(UE_Z.read_text())
check("meta: mit gueltigem Code zurueckgesetzt (Befund und Ereignisse weg)",
      r.get("ok") is True and r.get("entfernt") == 8 and not _nach["befunde"] and not _nach["ereignisse"]
      and _nach["quittiert"]["ssh"]["wer"] == "admin", r)
audit = [json.loads(z) for z in (SK / "audit.jsonl").read_text().splitlines() if z.strip()]
check("Audit: Zuruecksetzen mit Anzahl, abgewiesene Versuche ebenfalls",
      any(a.get("op") == "broker.ssh_fehl_zuruecksetzen" and a.get("decision") == "executed"
          and "entfernt=8" in (a.get("info") or "") for a in audit)
      and any(a.get("op") == "broker.ssh_fehl_zuruecksetzen" and a.get("decision") == "abgewiesen" for a in audit),
      audit[-1:])
ueberw.ZUSTAND_DATEI, ueberw.melden = _ue_alt

# ════════════════════════════════════════════════════════════════════════════
abschnitt("7. API und Broker-Prozess (AST)")
baum = ast.parse((ROOT / "backend" / "main.py").read_text(encoding="utf-8"))
routen = {}
for f in baum.body:
    if isinstance(f, ast.AsyncFunctionDef):
        for d in f.decorator_list:
            if (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
                    and d.args and isinstance(d.args[0], ast.Constant)):
                routen[(d.func.attr, d.args[0].value)] = f


def admin_pflicht(f: ast.AsyncFunctionDef) -> bool:
    for v in f.args.defaults + f.args.kw_defaults:
        if (isinstance(v, ast.Call) and getattr(v.func, "id", "") == "Depends"
                and v.args and getattr(v.args[0], "id", "") == "require_local_auth"):
            return True
    return False


for meth, pfad in (("get", "/api/broker/ssh/status"), ("post", "/api/broker/ssh/haertung"),
                   ("post", "/api/broker/ssh/netze"), ("post", "/api/broker/ssh/schluessel"),
                   ("post", "/api/broker/dienst/netze"), ("post", "/api/broker/dienst/warnung-zuruecksetzen"),
                   ("post", "/api/broker/ssh/fehlversuche-zuruecksetzen"),
                   ("get", "/api/broker/rdp/status"), ("post", "/api/broker/rdp")):
    f = routen.get((meth, pfad))
    check(f"{meth.upper()} {pfad} vorhanden und nur fuer Admins", f is not None and admin_pflicht(f))
f = routen.get(("get", "/api/broker/ssh/status"))
gesetzt = f is not None and any(
    isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Subscript)
    and getattr(n.targets[0].slice, "value", None) == "deine_adresse" for n in ast.walk(f))
check("Status-Endpunkt liefert die Adresse der Web-Sitzung (deine_adresse)", gesetzt)
# Dienst-Netze: die eigene Adresse setzt der SERVER (zusatz aus request.client),
# der Rumpf darf sie nicht liefern – sonst waere der Aussperr-Schutz abschaltbar
f = routen.get(("post", "/api/broker/dienst/netze"))
_aufruf = [n for n in ast.walk(f) if isinstance(n, ast.Call)
           and getattr(n.func, "id", "") == "_broker_ssh_aktion"] if f else []
_felder = [ast.literal_eval(n.args[3]) for n in _aufruf if len(n.args) > 3 and isinstance(n.args[3], ast.Tuple)]
_zusatz = [k for n in _aufruf for k in n.keywords if k.arg == "zusatz"]
check("Dienst-Netze: Op broker.dienst_netze, Felder aus dem Rumpf nur netze/modus",
      len(_aufruf) == 1 and isinstance(_aufruf[0].args[2], ast.Constant)
      and _aufruf[0].args[2].value == "broker.dienst_netze" and _felder == [("netze", "modus")], ast.dump(f)[:300] if f else None)
_optional = [k for n in _aufruf for k in n.keywords if k.arg == "optional"]
check("…gesperrte Netze nur als OPTIONALES Feld (fehlt = Sperrliste unveraendert)",
      len(_optional) == 1 and ast.literal_eval(_optional[0].value) == ("sperren",))
f = routen.get(("post", "/api/broker/dienst/warnung-zuruecksetzen"))
_ops = [c for c in ast.walk(f) if isinstance(c, ast.Call) and ast.unparse(c.func).endswith("broker_client.call")] if f else []
check("Zahnrad-Warnung zuruecksetzen: ueber broker.dienst_netze mit Aktion warnung_zuruecksetzen",
      len(_ops) == 1 and isinstance(_ops[0].args[0], ast.Constant) and _ops[0].args[0].value == "broker.dienst_netze"
      and "warnung_zuruecksetzen" in ast.unparse(f), ast.unparse(f)[:300] if f else None)
check("…eigene Adresse aus request.client (zusatz), nicht aus dem Rumpf",
      len(_zusatz) == 1 and "request.client" in ast.unparse(_zusatz[0].value)
      and "eigene" in ast.unparse(_zusatz[0].value))
f = routen.get(("post", "/api/broker/ssh/fehlversuche-zuruecksetzen"))
_ops = [n.args[0].value for n in ast.walk(f) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "call"
        and n.args and isinstance(n.args[0], ast.Constant)] if f else []
_nachweis_durch = f is not None and any(isinstance(n, ast.Dict) and any(
    isinstance(k, ast.Constant) and k.value == "nachweis" for k in n.keys) for n in ast.walk(f))
check("Zuruecksetzen geht ueber broker.ssh_fehl_zuruecksetzen und reicht den Code durch",
      _ops == ["broker.ssh_fehl_zuruecksetzen"] and _nachweis_durch, _ops)
dm = ast.parse((ROOT / "backend" / "broker" / "daemon.py").read_text(encoding="utf-8"))
# Seit 2026-11-25 laeuft im Pool ein Wrapper (_meta_mit_vermerk, AIDE-Register),
# der meta.behandeln SYNCHRON ruft. Gemessen wird deshalb die Eigenschaft: im
# Executor laeuft behandeln selbst oder eine synchrone Modulfunktion, die es ruft,
# und KEINE async-Funktion ruft behandeln direkt (das waere der Event-Loop).
_sync_mit_behandeln = {
    f.name for f in dm.body if isinstance(f, ast.FunctionDef)
    and any(isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "behandeln" for n in ast.walk(f))}


def _ziel_ok(knoten):
    return getattr(knoten, "attr", "") == "behandeln" or getattr(knoten, "id", "") in _sync_mit_behandeln


im_thread = any(
    (isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "to_thread" and n.args and _ziel_ok(n.args[0]))
    # seit 2026-10-18 im eigenen Pool: run_in_executor(_KURZ, functools.partial(<ziel>, …))
    or (isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "run_in_executor"
        and len(n.args) >= 2 and isinstance(n.args[1], ast.Call)
        and getattr(n.args[1].func, "attr", "") == "partial" and n.args[1].args
        and _ziel_ok(n.args[1].args[0]))
    for n in ast.walk(dm))
direkt = any(
    isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "behandeln"
    for f in ast.walk(dm) if isinstance(f, ast.AsyncFunctionDef) for n in ast.walk(f))
check("Broker: Meta-Ops im Thread, nicht im Event-Loop", im_thread and not direkt)

# ════════════════════════════════════════════════════════════════════════════
abschnitt("8. RDP erlauben (xrdp/3389, Vorgabe AUS)")
FW = ["bash", str(ROOT / "deploy" / "security" / "firewall.sh")]
KONF.write_text("QUELLE=github\n")
(SK / "fw_eingerichtet").write_text("x")
for m in ("xrdp_fehlt", "xrdp_startfehler", "ss_aus", "ruleset"):
    (SK / m).unlink(missing_ok=True)


def zeigen_ports() -> set[str]:
    r = subprocess.run(FW + ["--zeigen"], capture_output=True, text=True, env=os.environ.copy())
    return allgemein(r.stdout)


def rdp_konf() -> str | None:
    return konf("RDP_ERLAUBT")


# Positivkontrolle: der Trockenlauf liefert ueberhaupt eine Portliste
(SK / "xrdp_aktiv").unlink(missing_ok=True)
basis = zeigen_ports()
if not {"80", "443"} <= basis:
    abbruch(f"--zeigen liefert keine Portliste ({basis}) – Abschnitt 8 nicht messbar")
check("ohne Einstellung, xrdp aus: 3389 zu", "3389" not in basis, basis)

# Der Kern: ein LAUFENDES xrdp oeffnet den Port nicht mehr von selbst
(SK / "xrdp_aktiv").write_text("")
check("Vorgabe AUS: laufendes xrdp, keine Erlaubnis -> 3389 zu", "3389" not in zeigen_ports())
(SK / "xrdp_aktiv").unlink()
(SK / "ss_aus").write_text("LISTEN 0 2 *:3389 *:*\n")
check("Vorgabe AUS: lauschendes 3389 ohne Erlaubnis -> zu", "3389" not in zeigen_ports())
KONF.write_text("QUELLE=github\nRDP_ERLAUBT=ja\n")
check("erlaubt + lauscht -> 3389 offen", "3389" in zeigen_ports())
(SK / "ss_aus").unlink()
check("erlaubt, aber xrdp laeuft nicht -> 3389 zu (offener Port fuer nichts)",
      "3389" not in zeigen_ports())
(SK / "xrdp_aktiv").write_text("")
check("erlaubt + laeuft -> 3389 offen", "3389" in zeigen_ports())
KONF.write_text("QUELLE=github\nRDP_ERLAUBT=nein\n")
check("RDP_ERLAUBT=nein + laeuft -> zu", "3389" not in zeigen_ports())
(SK / "xrdp_aktiv").unlink()
KONF.write_text("QUELLE=github\n")

# Ueber meta.py: einschalten nur mit Code
log_leeren()
r = meta.behandeln("broker.rdp", {"aktion": "an", "by": "admin"})
check("an ohne Code: abgewiesen, nichts gestartet",
      r.get("grund") == "nachweis_fehlt" and rdp_konf() is None
      and "enable" not in log() and not (SK / "xrdp_aktiv").exists(), r)
r = meta.behandeln("broker.rdp", {"aktion": "an", "by": "admin", "nachweis": "000000"})
check("an mit falschem Code: abgewiesen", r.get("ok") is False and r.get("grund")
      and rdp_konf() is None, r)
freigabe.ZUSTAND.unlink(missing_ok=True)
code = freigabe._code(schluessel, int(time.time() // freigabe.SCHRITT_S))
log_leeren()
r = meta.behandeln("broker.rdp", {"aktion": "an", "by": "admin", "nachweis": code})
check("an mit Code: ok, RDP_ERLAUBT=ja, xrdp gestartet",
      r.get("ok") is True and rdp_konf() == "ja" and (SK / "xrdp_aktiv").exists()
      and "enable --now xrdp.service" in log(), r)
check("an: Filter neu gesetzt MIT 3389", "3389" in allgemein(nft_regeln()), nft_regeln()[-400:])
check("an: Filter dauerhaft gespeichert", (SK / "etc" / "firewall.nft").is_file())

# Status: Regelsatz in beiden Schreibweisen (Menge wie ECHT, Einzelregel wie DEV)
(SK / "ruleset").write_text("table inet jarvis_fw {\n chain input {\n"
                            "  tcp dport { 22, 80, 443, 3389 } ct state new accept\n }\n}\n")
st = fz.rdp_status()
check("Status: erlaubt, installiert, laeuft, im Filter frei",
      st.get("erlaubt") is True and st.get("installiert") is True and st.get("aktiv") is True
      and st.get("freigegeben") is True and st.get("firewall_eingerichtet") is True, st)
(SK / "ruleset").write_text("table ip filter {\n chain INPUT {\n"
                            "  tcp dport 3389 ct state new counter packets 0 bytes 0 accept\n }\n}\n")
check("Status: Einzelregel (iptables-nft) wird erkannt", fz.rdp_status().get("freigegeben") is True)
(SK / "ruleset").write_text("table inet jarvis_fw {\n chain input {\n"
                            "  tcp dport { 22, 80, 443, 33890 } ct state new accept\n"
                            "  tcp dport 13389 accept\n }\n}\n")
check("Status: 33890/13389 sind NICHT 3389", fz.rdp_status().get("freigegeben") is False)
(SK / "ruleset").unlink()

# Ausschalten braucht keinen Code
log_leeren()
r = meta.behandeln("broker.rdp", {"aktion": "aus", "by": "admin"})
check("aus ohne Code: ok, RDP_ERLAUBT=nein, xrdp angehalten",
      r.get("ok") is True and rdp_konf() == "nein" and not (SK / "xrdp_aktiv").exists()
      and "disable --now xrdp.service" in log(), r)
check("aus: Filter neu gesetzt OHNE 3389", nft_regeln() != "" and "3389" not in allgemein(nft_regeln()),
      nft_regeln()[-400:])
st = fz.rdp_status()
check("Status nach aus: nicht erlaubt, laeuft nicht", st.get("erlaubt") is False
      and st.get("aktiv") is False, st)

# Fehlerfaelle direkt am Skript-Weg
(SK / "xrdp_fehlt").write_text("")
r = fz.rdp("an")
check("xrdp nicht installiert: Abbruch mit Grund, bleibt verboten",
      r.get("ok") is False and "nicht installiert" in r.get("meldung", "") and rdp_konf() == "nein", r)
check("Status ohne xrdp: installiert=False", fz.rdp_status().get("installiert") is False)
(SK / "xrdp_fehlt").unlink()
(SK / "xrdp_startfehler").write_text("")
r = fz.rdp("an")
check("xrdp startet nicht: Abbruch, RDP_ERLAUBT zurueck auf nein",
      r.get("ok") is False and rdp_konf() == "nein", r)
(SK / "xrdp_startfehler").unlink()
(SK / "fw_eingerichtet").unlink()
log_leeren()
r = fz.rdp("an")
check("Filter nicht eingerichtet: nur Dienst, keine Erst-Einrichtung",
      r.get("ok") is True and rdp_konf() == "ja" and "nft -f" not in log(), r)
check("Status ohne Filter: freigegeben unbekannt (None), nicht False",
      fz.rdp_status().get("freigegeben") is None)
fz.rdp("aus")
check("unbekannte Aktion abgewiesen", fz.rdp("vielleicht").get("ok") is False)
r = meta.behandeln("broker.rdp", {"aktion": "vielleicht", "by": "admin"})
check("meta: unbekannte Aktion abgewiesen", r.get("ok") is False, r)
audit = [json.loads(z) for z in (SK / "audit.jsonl").read_text().splitlines() if z.strip()]
check("Audit: an (ausgefuehrt) und abgewiesener Versuch",
      any(a.get("key") == "broker.rdp:an" and a.get("decision") == "executed" for a in audit)
      and any(a.get("key") == "broker.rdp:an" and a.get("decision") == "abgewiesen" for a in audit))
check("Audit: aus", any(a.get("key") == "broker.rdp:aus" and a.get("decision") == "executed"
                        for a in audit))
st = meta.behandeln("broker.rdp_status", {})
check("broker.rdp_status ohne Code", st.get("ok") is True and "erlaubt" in st, st)

# ════════════════════════════════════════════════════════════════════════════
abschnitt("9. Dienstports 80/443 nur aus benannten Netzen (seit 2026-12-10)")
RUECK_D = SK / "etc" / "dienst-netze.rueckfall"
TM_D = TIMER / "fw-dienst-rueckfall.timer"
KONF.write_text('QUELLE=github\nSSH_NETZE="192.0.2.0/24"\n')
(SK / "fw_eingerichtet").unlink(missing_ok=True)
(SK / "etc" / "firewall.nft").unlink(missing_ok=True)
log_leeren()
r = fz.dienst_netze("test", "198.51.100.0/24; reboot", "mitschreiben")
check("Steuerzeichen abgewiesen, Skript nicht aufgerufen", not r["ok"] and log() == "" and konf("DIENST_NETZE") is None, r)
r = fz.dienst_netze("test", "198.51.100.0/24", "offen")
check("unbekannte Wirkung abgewiesen, Skript nicht aufgerufen", not r["ok"] and log() == "", r)
r = fz.dienst_netze("test", "198.51.100.0/24", "mitschreiben")
check("Paketfilter nicht eingerichtet -> rc 7, nichts geschrieben",
      not r["ok"] and r.get("rc") == 7 and konf("DIENST_NETZE") is None and not RUECK_D.exists(), r)
(SK / "fw_eingerichtet").write_text("1")
r = fz.dienst_netze("test", "999.1.1.1/8", "mitschreiben")
check("ungueltiges Netz abgewiesen, nichts geaendert", not r["ok"] and konf("DIENST_NETZE") is None and not RUECK_D.exists(), r)

log_leeren()
r = fz.dienst_netze("test", "198.51.100.0/24 203.0.113.7", "mitschreiben", eigene="203.0.113.99")
check("mitschreiben: ok, auch fuer eine fremde Web-Sitzung (sie kommt weiter herein)", r["ok"], r)
check("…Netze normiert, Wirkung gesetzt",
      konf("DIENST_NETZE") == "198.51.100.0/24 203.0.113.7/32" and konf("DIENST_NETZE_MODUS") == "mitschreiben",
      (konf("DIENST_NETZE"), konf("DIENST_NETZE_MODUS")))
check("…Rueckfall-Datei haelt den ALTEN Stand (leer, leer, leer)", RUECK_D.is_file() and RUECK_D.read_text() == "\n\n\n",
      RUECK_D.read_text() if RUECK_D.exists() else "")
check("…eigener Timer mit --dienst-rueckfall, SSH-Timer unberuehrt",
      TM_D.is_file() and "--dienst-rueckfall" in TM_D.read_text() and "--on-active=300" in TM_D.read_text()
      and not (TIMER / "fw-ssh-rueckfall.timer").exists())
regeln = nft_regeln()
check("Regeln: 80/443 aus Dienst- UND SSH-Netzen angenommen",
      re.search(r"ip saddr \{ 198\.51\.100\.0/24, 203\.0\.113\.7/32, 192\.0\.2\.0/24 \} tcp dport \{ 80, 443 \} ct state new accept", regeln)
      is not None, regeln)
check("…fremde Quellen gedrosselt protokolliert (eigenes Praefix) und angenommen",
      re.search(r"tcp dport \{ 80, 443 \} ct state new limit rate \S+ log prefix \"nft-dienst-fremd: \"\n\s*tcp dport \{ 80, 443 \} ct state new accept", regeln)
      is not None, regeln)
check("…22 bleibt auf die SSH-Netze begrenzt", re.search(r"ip saddr \{ 192\.0\.2\.0/24 \} tcp dport 22 ", regeln) is not None)
check("…NICHT persistiert", not (SK / "etc" / "firewall.nft").exists())
st = fz.status()
check("Status: Netze, Wirkung, Test laeuft mit Restfrist",
      st["dienst_netze"] == "198.51.100.0/24 203.0.113.7/32" and st["dienst_modus"] == "mitschreiben"
      and st["test"]["dienst"]["laeuft"] and (st["test"]["dienst"]["rest_s"] or 0) > 250, (st.get("dienst_netze"), st["test"].get("dienst")))

# Sperren: Aussperr-Schutz ueber die Adresse der Web-Sitzung
log_leeren()
r = fz.dienst_netze("test", "198.51.100.0/24", "sperren", eigene="203.0.113.99")
# Der Rueckfall laedt den bestaetigten Satz neu – geladen werden darf also nur einer,
# in dem 80/443 aus allen Netzen offen sind, nie der abgewiesene
check("sperren mit eigener Adresse ausserhalb -> rc 3, der abgewiesene Satz wurde NIE geladen",
      not r["ok"] and r.get("rc") == 3
      and all("198.51.100.0/24" not in t for t in re.findall(r"nft -f -\n(.*?)\n--ende--", log(), re.S))
      and {"80", "443"} <= allgemein(nft_regeln()), (r, nft_regeln()))
check("…Stand auf das zuletzt BESTAETIGTE zurueck (leer), Rueckfall-Datei weg",
      (konf("DIENST_NETZE") or "") == "" and not RUECK_D.exists(), (konf("DIENST_NETZE"), RUECK_D.exists()))
r = fz.dienst_netze("test", "198.51.100.0/24", "sperren", eigene="192.0.2.50")
check("sperren mit eigener Adresse in den SSH-Netzen: ok", r["ok"], r)
regeln = nft_regeln()
check("…Regeln: nur benannte Quellen, kein Protokollieren, kein allgemeines Annehmen von 80/443",
      "ip saddr { 198.51.100.0/24, 192.0.2.0/24 } tcp dport { 80, 443 }" in regeln
      and "nft-dienst-fremd" not in regeln
      and re.search(r"^\s*tcp dport \{[^}]*\b443\b[^}]*\} ct state new accept", regeln, re.M) is None, regeln)
fz.dienst_netze("verwerfen")
r = fz.dienst_netze("test", "198.51.100.0/24", "sperren", eigene="::ffff:198.51.100.20")
check("sperren: IPv4-gemappte Adresse der Sitzung wird erkannt", r["ok"], r)
fz.dienst_netze("verwerfen")
r = fz.dienst_netze("test", "198.51.100.0/24", "sperren", eigene="127.0.0.1")
check("sperren von der Konsole/Loopback: ok", r["ok"], r)
r = fz.dienst_netze("test", "198.51.100.0/24", "sperren", eigene="203.0.113.99; rm -rf /")
check("Muell als eigene Adresse wird nicht durchgereicht (= keine Pruefung, wie Konsole)",
      r["ok"], r)
fz.dienst_netze("verwerfen")

# Ablauf der Frist: GENAU den Befehl ausfuehren, den systemd-run bekommen hat
KONF.write_text('QUELLE=github\nSSH_NETZE="192.0.2.0/24"\nDIENST_NETZE="198.51.100.0/24"\nDIENST_NETZE_MODUS=mitschreiben\n')
fz.dienst_netze("test", "198.51.100.0/25", "sperren", eigene="192.0.2.5")
fz.dienst_netze("test", "198.51.100.0/26", "sperren", eigene="192.0.2.5")
check("zweiter Test: Rueckfall bleibt der URSPRUENGLICHE Stand",
      RUECK_D.is_file() and RUECK_D.read_text() == "198.51.100.0/24\nmitschreiben\n\n", RUECK_D.read_text() if RUECK_D.exists() else "")
befehl = TM_D.read_text().split() if TM_D.exists() else []
idx = befehl.index("--dienst-rueckfall") if "--dienst-rueckfall" in befehl else -1
log_leeren()
if idx > 0:
    subprocess.run(befehl[idx - 2:idx + 1], capture_output=True, text=True, timeout=60)
check("Ablauf der Frist: Netze UND Wirkung zurueck",
      konf("DIENST_NETZE") == "198.51.100.0/24" and konf("DIENST_NETZE_MODUS") == "mitschreiben" and not RUECK_D.exists(),
      (konf("DIENST_NETZE"), konf("DIENST_NETZE_MODUS"), idx))
check("…Regeln wieder mit Protokollieren", "nft-dienst-fremd" in nft_regeln())

r = fz.dienst_netze("verwerfen")
check("verwerfen ohne Test abgewiesen", not r["ok"], r)
r = fz.dienst_netze("bestaetigen")
check("bestaetigen ohne Test abgewiesen", not r["ok"], r)
fz.dienst_netze("test", "198.51.100.0/24", "sperren", eigene="198.51.100.9")
r = fz.dienst_netze("bestaetigen")
check("bestaetigen: neuer Stand bleibt, Rueckfall weg, Timer gestoppt",
      r["ok"] and konf("DIENST_NETZE_MODUS") == "sperren" and not RUECK_D.exists() and not TM_D.exists(), r)
fw = (SK / "etc" / "firewall.nft")
# Inhalt der Datei kommt aus `nft list table` (hier Attrappe) – gemessen wird, dass
# gespeichert wurde und der zuletzt GELADENE Satz der bestaetigte ist
check("…persistiert, geladen ist der bestaetigte Satz", fw.is_file()
      and "ip saddr { 198.51.100.0/24, 192.0.2.0/24 } tcp dport { 80, 443 }" in nft_regeln()
      and "nft-dienst-fremd" not in nft_regeln(), nft_regeln())
r = fz.dienst_netze("test", "", "mitschreiben")
check("leer = aus allen Netzen: 80/443 wieder allgemein, nichts protokolliert",
      r["ok"] and {"80", "443"} <= allgemein(nft_regeln()) and "nft-dienst-fremd" not in nft_regeln(), (r, allgemein(nft_regeln())))
fz.dienst_netze("verwerfen")

# Gesperrte Netze (DIENST_SPERREN, seit 2026-12-17): in jeder Wirkung, vor jeder Freigabe
KONF.write_text('QUELLE=github\nSSH_NETZE="192.0.2.0/24"\n')
log_leeren()
r = fz.dienst_netze("test", "", "mitschreiben", eigene="192.0.2.50", sperren="203.0.113.0/24; reboot")
check("Sperrliste: Steuerzeichen abgewiesen, Skript nicht aufgerufen", not r["ok"] and log() == "", r)
r = fz.dienst_netze("test", "", "mitschreiben", eigene="192.0.2.50", sperren="203.0.113.9 203.0.113.0/24")
regeln = nft_regeln()
check("Sperrliste ohne Freigabeliste: ok, normiert in broker.conf",
      r["ok"] and konf("DIENST_SPERREN") == "203.0.113.9/32 203.0.113.0/24", (r, konf("DIENST_SPERREN")))
_sp = re.search(r"ip saddr \{ 203\.0\.113\.9/32, 203\.0\.113\.0/24 \} tcp dport \{ 80, 443 \} drop", regeln)
_al = re.search(r"^\s*tcp dport \{[^}]*\b443\b[^}]*\} ct state new accept", regeln, re.M)
check("…Regel verwirft 80/443 aus den gesperrten Netzen VOR dem allgemeinen Annehmen, ohne Protokollzeile",
      _sp is not None and _al is not None and _sp.start() < _al.start()
      and "log" not in regeln[_sp.start():_sp.end()], regeln)
check("…22 bleibt unberuehrt (Sperre nur fuer 80/443)",
      re.search(r"203\.0\.113\.0/24 \} tcp dport 22", regeln) is None)
fz.dienst_netze("verwerfen")
check("verwerfen: Sperrliste zurueck auf den bestaetigten Stand (leer)", (konf("DIENST_SPERREN") or "") == "",
      konf("DIENST_SPERREN"))
r = fz.dienst_netze("test", "198.51.100.0/24", "sperren", eigene="192.0.2.50", sperren="203.0.113.0/24")
regeln = nft_regeln()
_sp = re.search(r"ip saddr \{ 203\.0\.113\.0/24 \} tcp dport \{ 80, 443 \} drop", regeln)
_fr = re.search(r"ip saddr \{ 198\.51\.100\.0/24, 192\.0\.2\.0/24 \} tcp dport \{ 80, 443 \} ct state new accept", regeln)
check("mit Freigabe (sperren): Sperrregel steht VOR der Freigabe", r["ok"] and _sp and _fr and _sp.start() < _fr.start(),
      (r, regeln))
fz.dienst_netze("verwerfen")
r = fz.dienst_netze("test", "", "mitschreiben", eigene="203.0.113.77", sperren="203.0.113.0/24")
check("eigene Web-Sitzung in einem gesperrten Netz -> rc 3, auch bei 'mitschreiben', nichts bleibt",
      not r["ok"] and r.get("rc") == 3 and (konf("DIENST_SPERREN") or "") == "" and not RUECK_D.exists(), r)
r = fz.dienst_netze("test", "", "mitschreiben", eigene="::ffff:203.0.113.77", sperren="203.0.113.0/24")
check("…auch als IPv4-gemappte Adresse erkannt", not r["ok"] and r.get("rc") == 3, r)
KONF.write_text('QUELLE=github\nSSH_NETZE="192.0.2.0/24"\nDIENST_SPERREN="198.51.100.0/24"\n')
r = fz.dienst_netze("test", "", "mitschreiben", eigene="192.0.2.50")
check("ohne Feld sperren (alte Oberflaeche): Sperrliste bleibt unveraendert",
      r["ok"] and konf("DIENST_SPERREN") == "198.51.100.0/24" and "198.51.100.0/24 } tcp dport { 80, 443 } drop" in nft_regeln(),
      (r, konf("DIENST_SPERREN")))
check("…Rueckfall-Datei haelt die alte Sperrliste in Zeile 3",
      RUECK_D.is_file() and RUECK_D.read_text().split("\n")[2] == "198.51.100.0/24", RUECK_D.read_text() if RUECK_D.exists() else "")
fz.dienst_netze("test", "", "mitschreiben", eigene="192.0.2.50", sperren="")
check("…leere Sperrliste hebt die Sperre auf", (konf("DIENST_SPERREN") or "") == "" and "} drop" not in nft_regeln(), nft_regeln())
befehl = TM_D.read_text().split() if TM_D.exists() else []
idx = befehl.index("--dienst-rueckfall") if "--dienst-rueckfall" in befehl else -1
if idx > 0:
    subprocess.run(befehl[idx - 2:idx + 1], capture_output=True, text=True, timeout=60)
check("Ablauf der Frist: Sperrliste zurueck", konf("DIENST_SPERREN") == "198.51.100.0/24" and not RUECK_D.exists(),
      (konf("DIENST_SPERREN"), idx))
# Rueckfall-Datei von VOR 2026-12-17 (zwei Zeilen): Sperrliste wird leer, kein Fehler
RUECK_D.write_text("198.51.100.0/24\nmitschreiben\n")
r = fz.dienst_netze("verwerfen")
check("alte Rueckfall-Datei (2 Zeilen): verwerfen geht, Sperrliste leer",
      r["ok"] and (konf("DIENST_SPERREN") or "") == "" and konf("DIENST_NETZE") == "198.51.100.0/24", (r, konf("DIENST_SPERREN")))
KONF.write_text('QUELLE=github\nSSH_NETZE="192.0.2.0/24"\n')
st = fz.status()
check("Status nennt die Sperrliste (leer)", st.get("dienst_sperren") == "", st.get("dienst_sperren"))

# Ueber meta.py: Code, Audit, eigene Adresse wird durchgereicht
r = meta.behandeln("broker.dienst_netze", {"aktion": "test", "netze": "203.0.113.0/24", "modus": "mitschreiben", "by": "admin"})
check("meta: ohne Code abgewiesen", r.get("grund") == "nachweis_fehlt" and not RUECK_D.exists(), r)
freigabe.ZUSTAND.unlink(missing_ok=True)
code = freigabe._code(schluessel, int(time.time() // freigabe.SCHRITT_S))
r = meta.behandeln("broker.dienst_netze", {"aktion": "test", "netze": "203.0.113.0/24", "modus": "sperren",
                                            "eigene": "198.51.100.77", "by": "admin", "nachweis": code})
check("meta: eigene Adresse wird durchgereicht (ausserhalb -> rc 3)", r.get("ok") is False and r.get("rc") == 3, r)
freigabe.ZUSTAND.unlink(missing_ok=True)
code = freigabe._code(schluessel, int(time.time() // freigabe.SCHRITT_S))
r = meta.behandeln("broker.dienst_netze", {"aktion": "test", "netze": "203.0.113.0/24", "modus": "mitschreiben",
                                            "by": "admin", "nachweis": code})
check("meta: mit Code ok", r.get("ok") is True and RUECK_D.exists(), r)
r = meta.behandeln("broker.dienst_netze", {"aktion": "verwerfen", "by": "admin"})
check("meta: verwerfen ohne Code", r.get("ok") is True and not RUECK_D.exists(), r)
freigabe.ZUSTAND.unlink(missing_ok=True)
code = freigabe._code(schluessel, int(time.time() // freigabe.SCHRITT_S))
r = meta.behandeln("broker.dienst_netze", {"aktion": "test", "netze": "", "modus": "mitschreiben",
                                            "sperren": "203.0.113.0/24", "by": "admin", "nachweis": code})
check("meta: Sperrliste wird durchgereicht", r.get("ok") is True and konf("DIENST_SPERREN") == "203.0.113.0/24", r)
meta.behandeln("broker.dienst_netze", {"aktion": "verwerfen", "by": "admin"})
# Zahnrad-Warnung zuruecksetzen: OHNE Code (Betreiberentscheid 2026-12-17), ruft
# ueberwachung.dienst_quittieren – die Ausnahme gilt NUR fuer diese Aktion dieser Op
from backend import ueberwachung as _ue
_aufrufe = []
_alt_dq = getattr(_ue, "dienst_quittieren", None)
_ue.dienst_quittieren = lambda wer: (_aufrufe.append(wer), {"ok": True, "entfernt": 4, "meldung": "4 Zugriff(e)"})[1]
try:
    r = meta.behandeln("broker.dienst_netze", {"aktion": "warnung_zuruecksetzen", "by": "admin"})
    check("meta: Warnung zuruecksetzen ohne Code, Konto weitergereicht",
          r.get("ok") is True and r.get("entfernt") == 4 and _aufrufe == ["admin"], (r, _aufrufe))
    _audit = [json.loads(z) for z in (SK / "audit.jsonl").read_text().splitlines() if z.strip()]
    check("…im Broker-Audit protokolliert", any(a.get("key") == "broker.dienst_netze:warnung_zuruecksetzen"
                                                 and a.get("decision") == "executed" for a in _audit))
    for _op in ("broker.ssh_netze", "broker.ssh_haertung"):
        r = meta.behandeln(_op, {"aktion": "warnung_zuruecksetzen", "by": "admin"})
        check(f"…die Ausnahme gilt nicht fuer {_op} (ohne Code abgewiesen)", r.get("grund") == "nachweis_fehlt", r)
    r = meta.behandeln("broker.dienst_netze", {"aktion": "test", "netze": "", "modus": "mitschreiben", "by": "admin"})
    check("…Test der Dienst-Netze braucht weiter den Code", r.get("grund") == "nachweis_fehlt", r)
finally:
    if _alt_dq is not None:
        _ue.dienst_quittieren = _alt_dq
audit = [json.loads(z) for z in (SK / "audit.jsonl").read_text().splitlines() if z.strip()]
check("Audit: Test mit Netzen und Wirkung, abgewiesener Versuch",
      any(a.get("op") == "broker.dienst_netze" and a.get("decision") == "executed"
          and "modus=mitschreiben" in (a.get("info") or "") and "203.0.113.0/24" in (a.get("info") or "") for a in audit)
      and any(a.get("op") == "broker.dienst_netze" and a.get("decision") == "abgewiesen" for a in audit))

# Auswertung der mitgeschriebenen Quellen (Kernel-Journal, Form wie journalctl -o short-unix)
j = SK / "journal"
vorher_j = j.read_text() if j.exists() else None
j.write_text(
    "1765360000.100000 host kernel: nft-dienst-fremd: IN=ens192 OUT= SRC=203.0.113.5 DST=192.0.2.1 PROTO=TCP DPT=443\n"
    "1765360100.200000 host kernel: nft-dienst-fremd: IN=ens192 OUT= SRC=203.0.113.200 DST=192.0.2.1 PROTO=TCP DPT=80\n"
    "1765350000.000000 host kernel: nft-dienst-fremd: IN=ens192 OUT= SRC=2001:0db8:0001:0002::5 DST=2001:db8::1 DPT=443\n"
    "1765360200.000000 host kernel: nft-in-drop: IN=ens192 OUT= SRC=198.51.100.9 DST=192.0.2.1 DPT=8080\n"
    # Modus "sperren": 80/443 aus einem fremden Netz endet im allgemeinen Verwurf
    "1765360400.000000 host kernel: nft-in-drop: IN=ens192 OUT= SRC=198.51.100.44 DST=192.0.2.1 DPT=443\n"
    "1765360500.000000 host kernel: nft-in-drop: IN=ens192 OUT= SRC=192.0.2.200 DST=192.0.2.1 DPT=4430\n"
    "1765360300.000000 host kernel: nft-dienst-fremd: IN=lo OUT= SRC=127.0.0.1 DST=127.0.0.1 DPT=443\n"
    "kaputte zeile nft-dienst-fremd: SRC=kein.ip\n")
fr = fz.dienst_fremd()
check("Auswertung: je /24 bzw. /64 zusammengefasst, Anzahl und letzter Zeitpunkt",
      fr[:1] == [{"netz": "203.0.113.0/24", "anzahl": 2, "zuletzt": 1765360100.2}]
      and {"netz": "2001:db8:1:2::/64", "anzahl": 1, "zuletzt": 1765350000.0} in fr, fr)
check("sperren: Verwurf auf 443 zaehlt mit (sonst stuende nach dem Scharfschalten nichts mehr da)",
      {"netz": "198.51.100.0/24", "anzahl": 1, "zuletzt": 1765360400.0} in fr, fr)
check("…Verwuerfe anderer Ports und Praefixe, Loopback und Muell zaehlen nicht", len(fr) == 3, fr)
check("…journalctl filtert auf beide Praefixe", "nft-(dienst-fremd|in-drop): " in log(), log()[-300:])
check("…liest das KERNEL-Journal mit Zeitfenster", re.search(r"journalctl -k .*--since -7 days", log()) is not None)
if vorher_j is None:
    j.unlink()
else:
    j.write_text(vorher_j)
(BIN / "journalctl").write_text("#!/bin/sh\nexit 1\n")
check("Journal nicht lesbar: leere Liste statt Fehler", fz.dienst_fremd() == [])

shutil.rmtree(SK, ignore_errors=True)
print("\n" + "=" * 60)
print(f"Ergebnis: {OK} OK, {FAIL} FAIL")
print("=" * 60)
sys.exit(1 if FAIL else 0)
