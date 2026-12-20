#!/usr/bin/env python3
"""Waechter fuer backend/aide_abgleich.py: wird ein neuer AIDE-Stand NUR
uebernommen, wenn jede Aenderung erklaert ist?

Alles laeuft in einem Sandkasten (JARVIS_AIDE_WURZEL): eigene dpkg-Datenbank,
ein AIDE-Bericht in der Form von AIDE 0.19, ein mit einem SSH-Schluessel
SIGNIERTER Git-Stand als Broker-Quelle (echtes ``git verify-commit``, kein
Nachbau) und je ein alter und neuer Vergleichsstand. Gemessen wird die
WIRKUNG: welche Datei danach aide.db ist.

Die Zusagen:
  1. Bericht: Eintraege und Zusammenfassung stimmen ueberein, sonst gilt er
     als unvollstaendig (ein abgeschnittener Bericht ist nie "nichts gefunden").
  2. Einteilung: Paketdatei mit passender Pruefsumme erklaert, mit
     abweichender NICHT; geaenderte Rechte nie durch eine Pruefsumme erklaert;
     Jarvis-Code nur bei gleichem Inhalt wie der SIGNIERTE Stand; ohne
     Signatur oder bei fremd beschreibbarer Quelle erklaert der Code nichts;
     Paketverwaltungsdateien nur nach einem dpkg-Lauf; entfernte Pfade nur
     mit einem Paket, dessen Version sich seit dem Stand geaendert hat.
  3. Uebernahme: sauber -> aide.db ist aide.db.new, alter Stand bleibt als
     aide.db.vorher; ein einziger nicht erklaerter Eintrag -> aide.db bleibt.
  4. Admin-Uebernahme nur mit der gesehenen Kennung und nur, solange
     aide.db.new unveraendert ist.
  5. Fail-closed: neuer Stand passt zeitlich nicht zum Bericht, dpkg lief
     waehrend der Pruefung, Bericht abgeschnitten -> nichts uebernommen.
  6. Die Dauerlaeufer von ECHT (25.11.2026, 93 offen): nur Zeit/Inode bei
     gleichem Inhalt; Jarvis-Code mit umask-002-Rechten NUR bei signiertem
     Inhalt, eigener Gruppe ohne Mitglieder, ohne s-Bit; vom Broker selbst
     geschriebene Dateien NUR ueber eine lueckenlose Kette (ein fremder
     Eingriff dazwischen reisst sie); Konten NUR mit hinzugekommenen,
     gesperrten Systemkonten nach einem dpkg-Lauf; Protokollrotation,
     AIDE-Arbeitsordner, wireplumber, leeres dynamicmaps.cf; entfernte
     Paketdateien ohne Basis ueber apt/history.log.
  7. Vermerkte Eingriffe sind erledigt (ECHT 04.12.2026): niemand sieht sie
     durch, sie halten die Uebernahme nicht auf; an Zugang oder Pruefung geht
     eine Zeile je Eingriff zur Kenntnis hinaus.
  8. KI-Pruefung: die Mail wartet auf sie, hoechstens die Frist lang. Sie
     erledigt NUR, was ``aide_ki.darf_freigeben`` zulaesst – auch dann, wenn der
     Dienst fuer alles "harmlos" meldet.

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import gzip
import hashlib
import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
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


for werkzeug in ("git", "ssh-keygen"):
    if not shutil.which(werkzeug):
        abbruch("%s fehlt – der signierte Stand laesst sich nicht herstellen" % werkzeug)

# Die Quelle muss "nicht fremd beschreibbar" sein; eine umask 002 der Shell
# machte jedes Sandkasten-Verzeichnis gruppenbeschreibbar (lokal gemessen).
os.umask(0o022)
SANDKASTEN = Path(tempfile.mkdtemp(prefix="aide_abgleich_"))
W = SANDKASTEN / "w"
W.mkdir()
os.environ["JARVIS_AIDE_WURZEL"] = str(W)
sys.path.insert(0, str(REPO))
# Die Gegenprobe (tests/gegen_aide_abgleich.py) laesst eine sabotierte KOPIE
# pruefen; der Arbeitsbaum wird dabei nie angefasst.
# Ersatz fuer weitere Module (JSON {modulname: kopie}, in dieser Reihenfolge):
# eigene_dateien zuerst, damit Policy/Freigabe/Daemon die Kopie importieren.
os.environ["JARVIS_BROKER_POLICY"] = str(W / "etc/jarvis/broker-policy.json")
os.environ["JARVIS_BROKER_FREIGABE_STATE"] = str(W / "etc/jarvis/broker-freigabe.state")
for _name, _pfad in json.loads(os.environ.get("JARVIS_AIDE_ERSATZ", "{}")).items():
    import importlib.util
    _eltern, _, _kurz = _name.rpartition(".")
    _paket = importlib.import_module(_eltern)
    _sp = importlib.util.spec_from_file_location(_name, _pfad)
    _m = importlib.util.module_from_spec(_sp)
    sys.modules[_name] = _m
    setattr(_paket, _kurz, _m)
    _sp.loader.exec_module(_m)
_KOPIE = os.environ.get("JARVIS_AIDE_ABGLEICH_MODUL", "")
if _KOPIE:
    import importlib.util
    _spec = importlib.util.spec_from_file_location("aide_abgleich_probe", _KOPIE)
    A = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(A)
else:
    A = importlib.import_module("backend.aide_abgleich")

# Positivkontrolle: der Sandkasten ist wirklich die Wurzel (sonst liefe jede
# Pruefung gegen das echte /var/lib/aide)
if str(A._p("/var/lib/aide/aide.db")) != str(W) + "/var/lib/aide/aide.db":
    abbruch("Modul benutzt die Sandkasten-Wurzel nicht")


def schreibe(pfad, inhalt, modus=0o644):
    p = W / pfad.lstrip("/")
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(inhalt, str):
        inhalt = inhalt.encode()
    p.write_bytes(inhalt)
    os.chmod(p, modus)
    return p


def lies(pfad):
    """Inhalt oder None – eine Pruefung darf nicht werfen (sonst Exit 1 ohne
    FAIL-Zeile, von "nicht gelaufen" nicht zu unterscheiden)."""
    try:
        return (W / pfad.lstrip("/")).read_bytes()
    except OSError:
        return None


def md5(b):
    return hashlib.md5(b.encode() if isinstance(b, str) else b).hexdigest()


def zeitstempel(t):
    return time.strftime("%Y-%m-%d %H:%M:%S %z", time.localtime(t))


def bericht(eintraege, start, ende, ohne_ende=False, summe=None):
    """AIDE-0.19-Bericht wie auf ECHT gemessen (24.11.2026)."""
    arten = {"neu": "Added", "entfernt": "Removed", "geaendert": "Changed"}
    z = summe or {a: sum(1 for e in eintraege if e[0] == a) for a in arten}
    t = ["Start timestamp: %s (AIDE 0.19.1)" % zeitstempel(start),
         "AIDE found differences between database and filesystem!!", "",
         "Summary:", "  Total number of entries:\t1000",
         "  Added entries:\t\t%d" % z["neu"], "  Removed entries:\t\t%d" % z["entfernt"],
         "  Changed entries:\t\t%d" % z["geaendert"], ""]
    for a, name in arten.items():
        teil = [e for e in eintraege if e[0] == a]
        if not teil:
            continue
        t += ["-" * 51, "%s entries:" % name, "-" * 51, ""]
        t += ["%s: %s" % (attrs, pfad) for _, attrs, pfad in teil]
        t.append("")
    t += ["-" * 51, "Detailed information about changes:", "-" * 51, "",
          "File: /etc/jarvis/x", " Ctime     : 2026-11-23 17:13:04 +0100 | 2026-11-23 18:32:18 +0100", "",
          "Link: /etc/rc2.d/S01x", " Linkname  : /etc/init.d/x                    | /tmp/y", ""]
    if not ohne_ende:
        t.append("End timestamp: %s (AIDE 0.19.1)" % zeitstempel(ende))
    return "\n".join(t) + "\n"


# ── Sandkasten: dpkg ─────────────────────────────────────────────────────────
FOO = "#!/bin/sh\necho foo\n"
FOO_CONF = "a=1\n"
schreibe("/usr/bin/foo", FOO, 0o755)
schreibe("/usr/lib/python3/dist-packages/foo/__init__.py", "")
schreibe("/usr/lib/python3/dist-packages/foo/__pycache__/__init__.cpython-313.pyc", b"\x00pyc")
schreibe("/usr/lib/grub/i386-pc/normal.mod", b"MOD")
schreibe("/boot/grub/i386-pc/normal.mod", b"MOD")
schreibe("/etc/foo.conf", FOO_CONF)
schreibe("/var/lib/dpkg/info/foo.md5sums",
         "%s  usr/bin/foo\n%s  usr/lib/grub/i386-pc/normal.mod\n" % (md5(FOO), md5("MOD")))
schreibe("/var/lib/dpkg/info/foo.list", "/.\n/usr\n/usr/bin\n/usr/bin/foo\n/usr/lib/python3/dist-packages/foo\n"
         "/usr/lib/python3/dist-packages/foo/__init__.py\n/usr/lib/grub/i386-pc/normal.mod\n/usr/bin/foo-link\n")
schreibe("/var/lib/dpkg/status", "Package: foo\nStatus: install ok installed\nVersion: 2.0\n"
         "Conffiles:\n /etc/foo.conf %s\n\nPackage: alt\nStatus: install ok installed\nVersion: 1.0\n\n" % md5(FOO_CONF))
schreibe("/usr/bin/bar", "fremd\n", 0o755)
# Postfix (DEV 24.11.2026): Startskript, NSS-Modul fuer den Chroot, Kopien aus /etc
NSS = b"\x7fELF nss"
schreibe("/etc/init.d/postfix", "#!/bin/sh\n", 0o755)
schreibe("/etc/init.d/fremd", "#!/bin/sh\n", 0o755)
schreibe("/usr/lib/x86_64-linux-gnu/libnss_mdns.so.2", NSS)
schreibe("/var/lib/dpkg/info/postfix.list", "/.\n/etc\n/etc/init.d\n/etc/init.d/postfix\n")
schreibe("/var/lib/dpkg/info/libnss-mdns:amd64.md5sums", "%s  usr/lib/x86_64-linux-gnu/libnss_mdns.so.2\n"
         "%s  usr/share/beispiel/sub/libnss_alt.so.2\n" % (md5(NSS), md5(NSS)))
schreibe("/var/lib/dpkg/info/libnss-mdns:amd64.list", "/usr/lib/x86_64-linux-gnu/libnss_mdns.so.2\n")
with open(W / "var/lib/dpkg/status", "a") as _f:
    _f.write("Package: postfix\nStatus: install ok installed\nVersion: 3.10.13\n\n"
             "Package: libnss-mdns\nStatus: install ok installed\nArchitecture: amd64\nVersion: 0.15\n\n")
schreibe("/etc/hosts", "127.0.0.1 localhost\n")
schreibe("/var/spool/postfix/etc/hosts", "127.0.0.1 localhost\n")
schreibe("/etc/services", "smtp 25/tcp\n")
schreibe("/var/spool/postfix/etc/services", "smtp 25/tcp\n# untergeschoben\n")
schreibe("/var/spool/postfix/lib/libnss_mdns.so.2", NSS)
schreibe("/var/spool/postfix/lib/libnss_boese.so.2", NSS)
schreibe("/var/spool/postfix/lib/libnss_alt.so.2", NSS)
schreibe("/etc/passwd", "x\n")   # byte-gleich: nur die Liste des Skripts entscheidet
schreibe("/var/spool/postfix/etc/passwd", "x\n")
for _ziel, _link in (("../init.d/postfix", "/etc/rc2.d/S01postfix"), ("../init.d/postfix", "/etc/rc0.d/K01postfix"),
                     ("/tmp/boese", "/etc/rc3.d/S01postfix"), ("../init.d/fremd", "/etc/rc2.d/S02fremd")):
    (W / _link.lstrip("/")).parent.mkdir(parents=True, exist_ok=True)
    os.symlink(_ziel, W / _link.lstrip("/"))

# ── Sandkasten: signierte Broker-Quelle und Jarvis-Baum ──────────────────────
CODE = "print('signiert')\n"
quelle = W / "var/lib/jarvis-broker/quelle"
(quelle / "backend").mkdir(parents=True)
(quelle / "backend" / "x.py").write_text(CODE)
SKRIPT = "#!/bin/sh\necho signiert\n"
(quelle / "deploy").mkdir()
(quelle / "deploy" / "lauf.sh").write_text(SKRIPT)
os.chmod(quelle / "deploy" / "lauf.sh", 0o755)
# DEV-Reset: feste Kopie unter /usr/local/sbin (Abschnitt 7, DEV 01.12.2026)
DEVRESET = "#!/bin/bash\necho reset signiert\n"
(quelle / "deploy" / "dev_reset.sh").write_text(DEVRESET)
os.chmod(quelle / "deploy" / "dev_reset.sh", 0o755)
# AI-Maus-Quelltext im signierten Stand (Abschnitt 9)
AIM_CS = "namespace AiMouse;\nstatic class Program {}\n"
(quelle / "ai-mouse" / "src" / "AiMouse").mkdir(parents=True)
(quelle / "ai-mouse" / "src" / "AiMouse" / "Program.cs").write_text(AIM_CS)
schluessel = SANDKASTEN / "signatur"
subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "pruef@beispiel.de", "-f", str(schluessel)],
               check=True, capture_output=True)
pub = (SANDKASTEN / "signatur.pub").read_text().split()
schreibe("/etc/jarvis/allowed_signers", 'pruef@beispiel.de namespaces="git" %s %s\n' % (pub[0], pub[1]))
genv = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", HOME=str(SANDKASTEN))


def git(*args):
    return subprocess.run(["git", "-C", str(quelle), *args], capture_output=True, text=True, env=genv)


git("init", "-q")
git("add", "-A")
r = git("-c", "user.name=Pruef", "-c", "user.email=pruef@beispiel.de", "-c", "gpg.format=ssh",
        "-c", "user.signingkey=%s" % schluessel, "commit", "-q", "-S", "-m", "signierter Stand")
if r.returncode != 0:
    abbruch("signierter Commit nicht moeglich: %s" % (r.stderr or r.stdout)[-300:])
schreibe("/opt/jarvis/backend/x.py", CODE)
schreibe("/opt/jarvis/backend/y.py", "print('untergeschoben')\n")
schreibe("/opt/jarvis/deploy/lauf.sh", SKRIPT, 0o755)

# ── Vergleichsstaende ────────────────────────────────────────────────────────
JETZT = time.time()
START, ENDE = JETZT - 600, JETZT - 300
schreibe("/var/lib/aide/aide.db", b"ALTER STAND", 0o600)
os.utime(W / "var/lib/aide/aide.db", (JETZT - 86400, JETZT - 86400))


def neuer_stand(inhalt=b"NEUER STAND", mtime=None):
    p = schreibe("/var/lib/aide/aide.db.new", inhalt, 0o600)
    t = (START + ENDE) / 2 if mtime is None else mtime
    os.utime(p, (t, t))


def setze_bericht(eintraege, **kw):
    schreibe("/var/log/aide/aide.log", bericht(eintraege, START, ENDE, **kw))


def kontext():
    return A.kontext_laden(JETZT - 86400)


try:
    # ── 1. Bericht ───────────────────────────────────────────────────────────
    print("[1] Bericht lesen")
    E = [("neu", "f++++++++++++++++++", "/usr/bin/bar"),
         ("geaendert", "f >b... mc..H.. .", "/usr/bin/foo"),
         ("entfernt", "f------------------", "/usr/share/alt/weg")]
    b = A.bericht_lesen(bericht(E, START, ENDE))
    pruefe(b["vollstaendig"] and len(b["eintraege"]) == 3, "vollstaendiger Bericht: 3 Eintraege, vollstaendig")
    pruefe(not any(e["pfad"] == "/etc/jarvis/x" for e in b["eintraege"]),
           "die Detailangaben ('File: /...') zaehlen NICHT als Eintrag")
    pruefe(not any("/tmp/y" in e["pfad"] or "init.d" in e["pfad"] for e in b["eintraege"]),
           "Detailzeile mit absolutem Linkziel (' Linkname : /...') zaehlt NICHT als Eintrag")
    pruefe(abs((b["start"] or 0) - START) < 2, "Startzeit samt Zeitzonen-Versatz gelesen")
    pruefe(not A.bericht_lesen(bericht(E, START, ENDE, ohne_ende=True))["vollstaendig"],
           "ohne End-Zeile: NICHT vollstaendig")
    pruefe(not A.bericht_lesen(bericht(E, START, ENDE, summe={"neu": 2, "entfernt": 1, "geaendert": 1}))["vollstaendig"],
           "Zusammenfassung passt nicht zu den Eintraegen: NICHT vollstaendig")

    # ── 2. Einteilung ────────────────────────────────────────────────────────
    print("[2] Einteilung")
    k = kontext()
    pruefe(k["baum"] is not None and "backend/x.py" in k["baum"],
           "Positivkontrolle: signierter Stand der Broker-Quelle gelesen (%s)" % k["baum_info"])
    if k["baum"] is None:
        abbruch("ohne lesbaren signierten Stand sind die Code-Pruefungen trivial")

    def grund(art, attrs, pfad, kk=None):
        return A.einteilen({"art": art, "attrs": attrs, "pfad": pfad}, kk or k)

    pruefe((grund("geaendert", "f >b... mc..H.. .", "/usr/bin/foo") or "").startswith("Paket foo"),
           "Paketdatei mit passender Pruefsumme: erklaert durch das Paket")
    schreibe("/usr/bin/foo", FOO + "# untergeschoben\n", 0o755)
    pruefe(grund("geaendert", "f >b... mc..H.. .", "/usr/bin/foo") is None,
           "Paketdatei mit ABWEICHENDER Pruefsumme: nicht erklaert")
    pruefe(A.warum_offen({"art": "geaendert", "attrs": "f >b... mc..H.. .", "pfad": "/usr/bin/foo"}, k)
           .startswith("Inhalt weicht von Paket foo ab"), "Grund benennt das Paket, dessen Inhalt abweicht")
    schreibe("/usr/bin/foo", FOO, 0o755)
    pruefe(grund("geaendert", "f =.p.. .c..... .", "/usr/bin/foo") is None,
           "geaenderte Rechte bei passender Pruefsumme: NICHT erklaert (SUID aendert keinen Inhalt)")
    pruefe(grund("geaendert", "f =.... .c..... .", "/etc/jarvis/geheimnis.key") == "nur Inode-Zeit (ctime)",
           "nur die ctime geaendert: erklaert")
    pruefe(grund("geaendert", "d >b... mci. .. .", "/usr/local/lib/jarvis-broker") == "Verzeichnisinhalt",
           "Verzeichnis mit Inhaltszeit/Groesse/Inode: erklaert (Eintraege stehen einzeln)")
    pruefe(grund("geaendert", "d =.p.. mc.. .. .", "/usr/lib") is None, "Verzeichnis mit geaenderten Rechten: nicht erklaert")
    pruefe(grund("neu", "f++++++++++++++++++", "/usr/bin/bar") is None, "fremde neue Datei: nicht erklaert")
    pruefe(grund("neu", "l++++++++++++++++++", "/usr/bin/foo-link") == "Paket foo", "Link aus der Dateiliste: erklaert")
    pruefe((grund("geaendert", "f >.... mc..H.. .", "/etc/foo.conf") or "").startswith("Konfiguration von foo"),
           "Conffile im Paketstand: erklaert")
    schreibe("/etc/foo.conf", "a=2\n")
    pruefe(grund("geaendert", "f >.... mc..H.. .", "/etc/foo.conf") is None, "lokal geaendertes Conffile: nicht erklaert")
    pruefe((grund("neu", "f++++++++++++++++++",
                  "/usr/lib/python3/dist-packages/foo/__pycache__/__init__.cpython-313.pyc") or "").startswith("Bytecode"),
           "Bytecode zu einer Paketdatei: erklaert")
    pruefe((grund("geaendert", "f =.... mci.H.. .", "/boot/grub/i386-pc/normal.mod") or "").startswith("Paket foo (Kopie"),
           "grub-Modul byteweise gleich der Paketdatei: erklaert")
    schreibe("/boot/grub/i386-pc/normal.mod", b"MOD-ANDERS")
    pruefe(grund("geaendert", "f =.... mci.H.. .", "/boot/grub/i386-pc/normal.mod") is None,
           "grub-Modul ungleich der Paketdatei: nicht erklaert")
    pruefe(grund("geaendert", "f =.... mci.H.. .", "/boot/grub/grub.cfg") is None, "grub.cfg: nie erklaert")
    pruefe((grund("geaendert", "f >b... mc..H.. .", "/opt/jarvis/backend/x.py") or "").startswith("Jarvis-Stand"),
           "Jarvis-Code gleich dem signierten Stand: erklaert")
    pruefe(grund("geaendert", "f >b... mc..H.. .", "/opt/jarvis/backend/y.py") is None,
           "Jarvis-Code, den der signierte Stand nicht enthaelt: nicht erklaert")
    pruefe(grund("entfernt", "f------------------", "/opt/jarvis/backend/alt.py") == "Jarvis-Stand (im signierten Stand entfernt)",
           "Jarvis-Datei, die im signierten Stand fehlt, darf verschwinden")
    pruefe(grund("entfernt", "f------------------", "/opt/jarvis/backend/x.py") is None,
           "Jarvis-Datei, die der signierte Stand ENTHAELT, darf nicht verschwinden")
    # Paketverwaltung nur nach einem dpkg-Lauf
    pruefe(grund("geaendert", "f =.... mci.H.. .", "/etc/ld.so.cache") is None,
           "ld.so.cache ohne dpkg-Lauf seit dem Stand: nicht erklaert")
    k2 = dict(k, dpkg_seit_basis=True)
    pruefe(grund("geaendert", "f =.... mci.H.. .", "/etc/ld.so.cache", k2) == "Paketverwaltung",
           "ld.so.cache nach einem dpkg-Lauf: erklaert")
    # Entfernt: nur mit geaenderter Paketversion seit dem Stand
    k3 = dict(k, basis={"zeit": START, "versionen": {"foo": "1.0", "alt": "1.0"},
                        "pfade": {"/usr/share/foo/weg": "foo", "/usr/share/alt/weg": "alt"}})
    pruefe(grund("entfernt", "f------------------", "/usr/share/foo/weg", k3) == "entfernt mit Update von foo",
           "entfernter Pfad eines aktualisierten Pakets: erklaert")
    pruefe(grund("entfernt", "f------------------", "/usr/share/alt/weg", k3) is None,
           "entfernter Pfad eines UNVERAENDERTEN Pakets: nicht erklaert")

    # ── 2b. Postfix (DEV 24./25.11.2026) ─────────────────────────────────────
    print("[2b] Postfix: Chroot-Kopien, Laufzeit, Startverweise")
    kp = dict(k, dpkg_seit_basis=True, basis={"zeit": START, "versionen": {"foo": "2.0"}, "pfade": {}})
    if kp["dpkg"]["versionen"].get("postfix") != "3.10.13" or "/etc/init.d/postfix" not in kp["dpkg"]["liste"]:
        abbruch("Positivkontrolle: postfix steht nicht im Sandkasten-dpkg – Abschnitt 2b waere trivial")
    pruefe((grund("neu", "f++++++++++++++++++", "/var/spool/postfix/lib/libnss_mdns.so.2") or "")
           .startswith("Paket libnss-mdns (Postfix-Kopie von /usr/lib/x86_64-linux-gnu/libnss_mdns.so.2)"),
           "NSS-Modul im Chroot byteweise gleich der Paketdatei: erklaert")
    pruefe(grund("neu", "f++++++++++++++++++", "/var/spool/postfix/lib/libnss_boese.so.2") is None,
           "NSS-Modul, das kein Paket fuehrt (gleicher Inhalt, anderer Name): nicht erklaert")
    pruefe(grund("neu", "f++++++++++++++++++", "/var/spool/postfix/lib/libnss_alt.so.2") is None,
           "gleichnamige Paketdatei AUSSERHALB von /usr/lib/<multiarch>: keine Quelle")
    schreibe("/var/spool/postfix/lib/libnss_mdns.so.2", NSS + b"x")
    pruefe(grund("geaendert", "f >b... mc..H.. .", "/var/spool/postfix/lib/libnss_mdns.so.2") is None,
           "NSS-Modul im Chroot mit anderem Inhalt: nicht erklaert")
    schreibe("/var/spool/postfix/lib/libnss_mdns.so.2", NSS)
    pruefe(grund("neu", "f++++++++++++++++++", "/var/spool/postfix/etc/hosts") == "Postfix-Kopie von /etc/hosts",
           "Chroot-Kopie byteweise gleich der Datei unter /etc: erklaert")
    pruefe(grund("neu", "f++++++++++++++++++", "/var/spool/postfix/etc/services") is None,
           "Chroot-Kopie mit anderem Inhalt als /etc: nicht erklaert")
    if lies("/etc/passwd") != lies("/var/spool/postfix/etc/passwd"):
        abbruch("Positivkontrolle: /etc/passwd und die Chroot-Datei sind nicht byte-gleich – Probe waere trivial")
    pruefe(grund("neu", "f++++++++++++++++++", "/var/spool/postfix/etc/passwd") is None,
           "Datei im Chroot, die das Postfix-Skript nicht kopiert (auch byte-gleich): nicht erklaert")
    pruefe(grund("geaendert", "f =.p.. .c..... .", "/var/spool/postfix/etc/hosts") is None,
           "Chroot-Kopie mit geaenderten Rechten: nicht erklaert (vor jeder Kopie-Regel)")
    # Laufzeit nur nach Installation/Update von postfix
    pruefe(grund("neu", "s++++++++++++++++++", "/var/spool/postfix/private/smtp", kp) == "Laufzeit von Postfix (installiert/aktualisiert)",
           "neuer Socket nach Installation von postfix: erklaert")
    pruefe(grund("neu", "f++++++++++++++++++", "/var/spool/postfix/pid/master.pid", kp) is not None
           and grund("neu", "f++++++++++++++++++", "/var/lib/postfix/prng_exch", kp) is not None
           and grund("neu", "d++++++++++++++++++", "/var/spool/postfix/maildrop", kp) is not None,
           "PID-Datei, Zufallsvorrat und Warteschlangen-Verzeichnis nach Installation: erklaert")
    pruefe(grund("neu", "f++++++++++++++++++", "/var/spool/postfix/private/smtp", kp) is None,
           "falsche Dateiart (Datei statt Socket): nicht erklaert")
    pruefe(grund("neu", "f++++++++++++++++++", "/var/spool/postfix/pid/boese.sh", kp) is None
           and grund("neu", "f++++++++++++++++++", "/var/spool/postfix/usr/lib/sasl2/x.so", kp) is None,
           "fremde Datei unter /var/spool/postfix: nicht erklaert")
    kp_gleich = dict(kp, basis={"zeit": START, "versionen": {"postfix": "3.10.13"}, "pfade": {}})
    pruefe(grund("neu", "s++++++++++++++++++", "/var/spool/postfix/private/smtp", kp_gleich) is None,
           "neuer Socket OHNE Versionswechsel von postfix: nicht erklaert")
    pruefe(grund("neu", "s++++++++++++++++++", "/var/spool/postfix/private/smtp", dict(kp, dpkg_seit_basis=False)) is None,
           "neuer Socket ohne dpkg-Lauf seit dem Stand: nicht erklaert")
    pruefe(grund("geaendert", "f >.... mc..H.. .", "/var/spool/postfix/pid/master.pid", kp) is None,
           "GEAENDERTE Laufzeitdatei (Inhalt): nicht erklaert – nur das erste Auftauchen")
    pruefe(grund("geaendert", "s =.p.. .c..... .", "/var/spool/postfix/private/smtp", kp) is None,
           "Socket mit geaenderten Rechten: nicht erklaert, auch nach einem Update")
    # Startverweise
    pruefe((grund("neu", "l++++++++++++++++++", "/etc/rc2.d/S01postfix", kp) or "").startswith(
           "Startverweis auf /etc/init.d/postfix (Paket postfix)")
           and grund("neu", "l++++++++++++++++++", "/etc/rc0.d/K01postfix", kp) is not None,
           "Startverweis S/K auf das Paketskript nach einem dpkg-Lauf: erklaert")
    pruefe(grund("neu", "l++++++++++++++++++", "/etc/rc2.d/S01postfix", dict(kp, dpkg_seit_basis=False)) is None,
           "Startverweis ohne dpkg-Lauf seit dem Stand: nicht erklaert")
    pruefe(grund("neu", "l++++++++++++++++++", "/etc/rc3.d/S01postfix", kp) is None,
           "Startverweis mit fremdem Ziel (/tmp/boese): nicht erklaert")
    pruefe(grund("neu", "l++++++++++++++++++", "/etc/rc2.d/S02fremd", kp) is None,
           "Startverweis auf ein Skript, das keinem Paket gehoert: nicht erklaert")
    pruefe(grund("neu", "f++++++++++++++++++", "/etc/rc2.d/S01postfix", kp) is None,
           "Datei statt Verweis unter rcN.d: nicht erklaert")
    kp_weg = dict(kp, basis={"zeit": START, "versionen": {"postfix": "3.9.0"}, "pfade": {"/etc/init.d/postfix": "postfix"}})
    pruefe(grund("entfernt", "l------------------", "/etc/rc2.d/S01postfix", kp_weg) == "Startverweis entfernt mit Update von postfix",
           "entfernter Startverweis eines aktualisierten Pakets: erklaert")
    pruefe(grund("entfernt", "l------------------", "/etc/rc2.d/S01postfix",
                 dict(kp_weg, basis=dict(kp_weg["basis"], versionen={"postfix": "3.10.13"}))) is None,
           "entfernter Startverweis ohne Update: nicht erklaert")

    # ── 2c. Installierter Stand und Nachziehen der Quelle (2026-11-25) ───────
    print("[2c] Installierter Stand, Quelle nachziehen, Syslog-Socket")
    QK = git("rev-parse", "HEAD").stdout.strip()
    if len(QK) != 40:
        abbruch("Positivkontrolle: Kennung der Sandkasten-Quelle nicht lesbar")
    GD = W / "opt/jarvis/.git"
    ANDERS = "a" * 40

    def git_dir(head, ref_wert=None, packed=None):
        shutil.rmtree(GD, ignore_errors=True)
        (GD / "refs/heads").mkdir(parents=True)
        (GD / "HEAD").write_text(head)
        if ref_wert is not None:
            (GD / "refs/heads/master").write_text(ref_wert + "\n")
        if packed is not None:
            (GD / "packed-refs").write_text(packed)

    git_dir("ref: refs/heads/master\n", ANDERS)
    pruefe(A.installierter_stand() == ANDERS, "installierter Stand ueber HEAD -> refs/heads/master")
    git_dir("ref: refs/heads/master\n", None, "# pack-refs with: peeled\n%s refs/heads/master\n" % ANDERS)
    pruefe(A.installierter_stand() == ANDERS, "installierter Stand ueber packed-refs")
    git_dir(ANDERS + "\n")
    pruefe(A.installierter_stand() == ANDERS, "losgeloester HEAD (Kennung direkt)")
    # Das Ziel ausserhalb von refs/ EXISTIERT und traegt eine gueltige Kennung –
    # sonst waere die Probe auch ohne die Schranke None (Register: falsche Sonde).
    git_dir("ref: refs/heads/../../x_ziel\n")
    (GD / "x_ziel").write_text(ANDERS + "\n")
    pruefe(A.installierter_stand() is None, "Ref mit '..' wird verworfen (Ziel existiert und waere gueltig)")
    git_dir("ref: refs/heads/master\n", "kein-hash")
    pruefe(A.installierter_stand() is None, "Ref-Datei ohne 40 Hex-Zeichen wird verworfen")
    git_dir("ref: refs/heads/master\n")
    (SANDKASTEN / "link_ziel").write_text(ANDERS + "\n")   # gueltig – nur der LINK darf es verhindern
    (GD / "refs/heads/master").symlink_to(SANDKASTEN / "link_ziel")
    pruefe(A.installierter_stand() is None, "Ref-Datei als Link wird nicht gelesen (Ziel waere gueltig)")
    shutil.rmtree(GD, ignore_errors=True)
    (W / "opt/jarvis/echtes_git").mkdir(parents=True, exist_ok=True)
    (W / "opt/jarvis/echtes_git/HEAD").write_text(ANDERS + "\n")   # gueltig – nur der LINK darf es verhindern
    GD.symlink_to(W / "opt/jarvis/echtes_git")
    pruefe(A.installierter_stand() is None, ".git als Link wird nicht gelesen (Ziel waere gueltig)")
    GD.unlink()

    INST = W / "usr/local/lib/jarvis-broker/deploy/security/broker_installieren.sh"
    INST.parent.mkdir(parents=True, exist_ok=True)
    AUFRUF = SANDKASTEN / "installer_aufrufe.log"

    def installer(rc=0, meldung="Signierte Quelle gestellt"):
        INST.write_text("#!/bin/bash\necho \"$*\" >> %s\necho '%s' >&2\nexit %d\n" % (AUFRUF, meldung, rc))
        os.chmod(INST, 0o755)
        if AUFRUF.exists():
            AUFRUF.unlink()

    def aufrufe():
        return AUFRUF.read_text().splitlines() if AUFRUF.exists() else []

    installer()
    git_dir("ref: refs/heads/master\n", QK)
    q = A.quelle_nachziehen()
    pruefe(q.get("ok") and q.get("nachgezogen") is False and not aufrufe(),
           "Quelle schon auf dem installierten Stand: nichts zu tun, kein Installer-Aufruf (%s)" % q)
    git_dir("ref: refs/heads/master\n", ANDERS)
    q = A.quelle_nachziehen()
    pruefe(q.get("ok") and q.get("nachgezogen") is True and aufrufe() == ["--nur-quelle " + ANDERS],
           "abweichender Stand: Installer genau mit --nur-quelle <installierter Commit> (%s)" % aufrufe())
    installer(rc=1, meldung="[Broker-Installation] FEHLER: Stand aaaaaaa ist nicht signiert")
    q = A.quelle_nachziehen()
    pruefe(not q.get("ok") and "nicht signiert" in q.get("grund", ""),
           "Installer scheitert: Grund steht im Ergebnis (%s)" % q.get("grund"))
    kq = dict(k, quelle_nachziehen=q)
    pruefe("nicht signiert" in A.warum_offen({"art": "geaendert", "attrs": "f >b... mc..H.. .",
                                              "pfad": "/opt/jarvis/backend/y.py"}, kq),
           "der Grund erscheint bei jeder offenen Code-Datei")
    installer()
    os.chmod(INST, 0o777)
    q = A.quelle_nachziehen()
    pruefe(not q.get("ok") and "root-eigen" in q.get("grund", "") and not aufrufe(),
           "fremd beschreibbarer Installer wird NICHT ausgefuehrt")
    shutil.rmtree(GD, ignore_errors=True)
    q = A.quelle_nachziehen()
    pruefe(not q.get("ok") and "nicht lesbar" in q.get("grund", ""), "ohne lesbaren Stand: nichts gestartet, Grund genannt")
    # Der Abgleich ruft das Nachziehen WIRKLICH (ueber kontext_laden)
    installer()
    git_dir("ref: refs/heads/master\n", ANDERS)
    kk2 = A.kontext_laden(JETZT - 86400)
    pruefe(aufrufe() == ["--nur-quelle " + ANDERS] and (kk2.get("quelle_nachziehen") or {}).get("nachgezogen"),
           "kontext_laden zieht die Quelle vor dem Einteilen nach (%s)" % aufrufe())
    shutil.rmtree(GD, ignore_errors=True)
    INST.unlink()

    # Syslog-Socket im Postfix-Chroot (ECHT 25.11.: neu, gehoerte keinem Paket)
    kp2 = dict(k, dpkg_seit_basis=True, basis={"zeit": START, "versionen": {}, "pfade": {}})
    pruefe(grund("neu", "s++++++++++++++++++", "/var/spool/postfix/dev/log", kp2) is not None,
           "Syslog-Socket im Chroot nach Installation von postfix: erklaert")
    pruefe(grund("geaendert", "s =.... mci.... .", "/var/spool/postfix/dev/log") == "Laufzeit-Socket neu angelegt",
           "Syslog-Socket neu angelegt (nur Zeit/Inode): erklaert")
    pruefe(grund("geaendert", "s =.p.. mci.... .", "/var/spool/postfix/dev/log") is None,
           "Syslog-Socket mit geaenderten Rechten: nicht erklaert")
    pruefe(grund("geaendert", "s =.... mci.... .", "/var/spool/postfix/private/fremd") is None
           and grund("geaendert", "f =.... mci.H.. .", "/var/spool/postfix/dev/log") is None
           and grund("geaendert", "l =.... mci.... .", "/var/spool/postfix/dev/log") is None,
           "anderer Socket bzw. Datei statt Socket: nicht erklaert")

    # Dienst-Sockets von Postfix nach einem Neustart (DEV 27.11.2026: 24 Stueck
    # "mci" in der Mail). Erklaert nur, was master.cf als Dienst fuehrt.
    schreibe("/etc/postfix/master.cf", "# Kommentar\nanvil     unix  -  -  y  -  1  anvil\n"
             "  -o weiter=1\n  fremd   unix  -  -  y  -  1  fremd\n#fremd   unix  -  -  y  -  1  fremd\nqmgr      unix  n  -  n  300  1  qmgr\n")
    pruefe(grund("geaendert", "s =.... mci. ..", "/var/spool/postfix/private/anvil") ==
           "Postfix-Socket neu angelegt (Dienst aus master.cf)"
           and grund("geaendert", "s =.... mc.. ..", "/var/spool/postfix/public/qmgr") is not None,
           "Postfix-Dienst-Socket neu angelegt (Name in master.cf): erklaert")
    pruefe(grund("geaendert", "s =.... mci. ..", "/var/spool/postfix/private/fremd") is None
           and grund("geaendert", "s =.... mci. ..", "/var/spool/postfix/private/weiter") is None,
           "Socket ohne Dienst in master.cf (auch auskommentiert / Fortsetzungszeile): nicht erklaert")
    pruefe(grund("geaendert", "s =.p.. mci. ..", "/var/spool/postfix/private/anvil") is None
           and grund("geaendert", "s =..u. mci. ..", "/var/spool/postfix/private/anvil") is None,
           "Postfix-Socket mit geaenderten Rechten/Eigentuemer: nicht erklaert")
    (W / "etc/postfix/master.cf").unlink()
    pruefe(grund("geaendert", "s =.... mci. ..", "/var/spool/postfix/private/anvil") is None,
           "ohne master.cf: kein Postfix-Socket erklaert")

    # Installationsvermerk der Broker-Kopie im Modus 'lokal' (DEV 27.11.2026: STAND
    # ohne Commit stand nach jeder Installation in der Mail). Der Hash kommt vom
    # ERZEUGER: die HASH-Zeile aus broker_installieren.sh, in bash ausgefuehrt.
    _hz = [z for z in (REPO / "deploy/security/broker_installieren.sh").read_text().splitlines()
           if z.startswith('HASH="$(cd "$NEU"')]
    if len(_hz) != 1:
        abbruch("HASH-Zeile in broker_installieren.sh nicht eindeutig gefunden (%d)" % len(_hz))
    KOPIE = W / "usr/local/lib/jarvis-broker"
    for _n, _t in (("backend/b_x.py", "1"), ("backend/Bx.py", "2"), ("backend/a.py", "3"),
                   ("deploy/_s.sh", "4"), ("backend/__pycache__/a.cpython-313.pyc", "5")):
        (KOPIE / _n).parent.mkdir(parents=True, exist_ok=True)
        (KOPIE / _n).write_text(_t)
    # Unter deutscher Sprachumgebung (wie aus einer Shell): ohne LC_ALL=C im
    # Installer sortiert sort -z dann anders als die Byte-Reihenfolge.
    _umg = {k_: v_ for k_, v_ in os.environ.items() if not k_.startswith("LC_")}
    _umg.update(NEU=str(KOPIE), LANG="de_DE.UTF-8")
    _de = subprocess.run(["bash", "-c", "printf 'b_x\\0Bx\\0a\\0_s\\0' | sort -z | tr '\\0' ' '"],
                         env=_umg, capture_output=True, text=True).stdout.split()
    if _de != sorted(_de, key=lambda t: t.encode()):
        pruefe(True, "Positivkontrolle: die Sprachumgebung de_DE sortiert anders als Bytes (%s)" % _de)
    else:
        # Ohne installierte de_DE-Locale (CI) misst der folgende Fall LC_ALL=C nicht mit
        print("  HINWEIS de_DE nicht verfuegbar – die Pruefung auf LC_ALL=C im Installer greift hier nicht")
    _r = subprocess.run(["bash", "-c", _hz[0] + '\nprintf %s "$HASH"'], env=_umg, capture_output=True, text=True)
    H_INST = _r.stdout.strip()
    pruefe(len(H_INST) == 16, "Positivkontrolle: Installer-Hash im Sandkasten berechnet (%r)" % H_INST)

    def stand_grund(**felder):
        (KOPIE / "STAND").write_text(json.dumps(dict({"quelle": "lokal", "commit": "", "hash": H_INST}, **felder)))
        return grund("geaendert", "f >.... mci.H.. .", "/usr/local/lib/jarvis-broker/STAND")
    pruefe(stand_grund() == "Jarvis-Stand (Installationsvermerk, Inhalt nachgerechnet)",
           "STAND 'lokal' mit Hash der installierten Kopie: erklaert")
    pruefe(stand_grund(hash="0" * 16) is None, "STAND 'lokal' mit fremdem Hash: nicht erklaert")
    pruefe(stand_grund(quelle="github") is None, "STAND 'github' ohne passenden Commit: nicht erklaert")
    (KOPIE / "backend/a.py").write_text("untergeschoben")
    pruefe(stand_grund() is None, "Kopie nach der Installation veraendert: STAND nicht erklaert")
    shutil.rmtree(KOPIE)

    # Neuer Ordner, den der E-Mail-Versand fuer seinen Drop-in anlegt (DEV 27.11.2026)
    import backend.mail_meldung as MM
    _mm_w = MM.W
    MM.W = str(W)
    try:
        DI = MM.UEBERW_DROPIN.rsplit("/", 1)[0]
        MM._atomar(MM._p(MM.UEBERW_DROPIN), MM.UEBERW_DROPIN_TEXT, 0o644)   # der echte Schreiber
        pruefe(grund("neu", "d++++++++++++++++++", DI) == "Jarvis-Mailversand (Ordner der eigenen Konfiguration)",
               "neuer Drop-in-Ordner mit ausschliesslich eigenen Dateien des Mailversands: erklaert")
        schreibe(DI + "/99-fremd.conf", "[Service]\nExecStartPre=/bin/sh -c id\n")
        pruefe(grund("neu", "d++++++++++++++++++", DI) is None, "Ordner mit fremder Datei darin: nicht erklaert")
        (W / (DI.lstrip("/") + "/99-fremd.conf")).unlink()
        os.chmod(W / DI.lstrip("/"), 0o777)
        pruefe(grund("neu", "d++++++++++++++++++", DI) is None, "Ordner fremd beschreibbar: nicht erklaert")
        os.chmod(W / DI.lstrip("/"), 0o755)
        (W / MM.UEBERW_DROPIN.lstrip("/")).write_text("[Service]\nUser=root\n")
        pruefe(grund("neu", "d++++++++++++++++++", DI) is None, "Datei darin nachtraeglich veraendert: nicht erklaert")
        shutil.rmtree(W / DI.lstrip("/"))
        (W / DI.lstrip("/")).mkdir(mode=0o755)
        pruefe(grund("neu", "d++++++++++++++++++", DI) is None, "leerer neuer Ordner: nicht erklaert")
        shutil.rmtree(W / DI.lstrip("/"))
    finally:
        MM.W = _mm_w

    # Quelle ohne Signatur bzw. fremd beschreibbar: der Code erklaert nichts
    signers = W / "etc/jarvis/allowed_signers"
    gesichert = signers.read_text()
    signers.write_text("fremd@beispiel.de ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl\n")
    baum, info = A.baum_laden()
    pruefe(baum is None and "signiert" in info, "Spitze mit unbekanntem Schluessel: Quelle erklaert nichts (%s)" % info)
    signers.write_text(gesichert)
    os.chmod(quelle / ".git" / "config", 0o666)
    baum, info = A.baum_laden()
    pruefe(baum is None and "fremd beschreibbar" in info, "fremd beschreibbare Quelle: erklaert nichts (%s)" % info)
    os.chmod(quelle / ".git" / "config", 0o644)
    pruefe(A.baum_laden()[0] is not None, "danach wieder lesbar (Positivkontrolle der Wiederherstellung)")

    # ── 3. Uebernahme ────────────────────────────────────────────────────────
    print("[3] Uebernahme")
    schreibe("/usr/bin/foo", FOO, 0o755)
    sauber = [("geaendert", "f >b... mc..H.. .", "/usr/bin/foo"),
              ("geaendert", "f =.... .c..... .", "/etc/jarvis/geheimnis.key"),
              ("geaendert", "f >b... mc..H.. .", "/opt/jarvis/backend/x.py")]
    setze_bericht(sauber)
    neuer_stand()
    z = A.abgleichen()
    pruefe(z["zustand"] == "uebernommen", "alles erklaert: Zustand 'uebernommen' (ist %s, %s)" % (z["zustand"], z.get("grund")))
    pruefe(lies("/var/lib/aide/aide.db") == b"NEUER STAND", "alles erklaert: aide.db IST der neue Stand")
    pruefe(lies("/var/lib/jarvis-aide/aide.db.vorher") == b"ALTER STAND",
           "alter Stand bleibt als aide.db.vorher im Zustandsverzeichnis")
    pruefe(not (W / "var/lib/aide/aide.db.vorher").exists(),
           "KEINE Sicherung unter /var/lib/aide - AIDE prueft das Verzeichnis und meldete sie bei jedem Lauf")
    with gzip.open(W / "var/lib/jarvis-aide/basis.json.gz", "rt") as f:
        basis = json.load(f)
    pruefe(basis.get("versionen", {}).get("foo") == "2.0" and basis.get("pfade", {}).get("/usr/bin/foo") == "foo",
           "Paketstand zum neuen Stand festgehalten (fuer spaeter entfernte Pfade)")

    schreibe("/var/lib/aide/aide.db", b"ALTER STAND", 0o600)
    setze_bericht(sauber + [("neu", "f++++++++++++++++++", "/usr/bin/bar")])
    neuer_stand(b"NEUER STAND 2")
    z = A.abgleichen()
    pruefe(z["zustand"] == "offen" and z["offen_anzahl"] == 1, "ein nicht erklaerter Eintrag: Zustand 'offen' mit 1")
    pruefe(lies("/var/lib/aide/aide.db") == b"ALTER STAND", "ein nicht erklaerter Eintrag: aide.db UNVERAENDERT")
    pruefe(z["offen"][0]["pfad"] == "/usr/bin/bar" and z["offen"][0]["warum"] == "gehoert keinem Paket",
           "die Liste nennt den Eintrag und den Grund")

    # ── 4. Admin-Uebernahme ──────────────────────────────────────────────────
    print("[4] Admin-Uebernahme")
    A._zustand_schreiben(z)
    r = A.uebernehmen("0" * 16, "pruefer")
    pruefe(not r["ok"] and lies("/var/lib/aide/aide.db") == b"ALTER STAND",
           "fremde Kennung: abgelehnt, aide.db unveraendert")
    pruefe(not A.uebernehmen("kein-hex", "pruefer")["ok"], "ungueltige Kennung: abgelehnt")
    neuer_stand(b"INZWISCHEN ANDERS")
    r = A.uebernehmen(z["kennung"], "pruefer")
    pruefe(not r["ok"] and lies("/var/lib/aide/aide.db") == b"ALTER STAND",
           "aide.db.new seit der Pruefung geaendert: abgelehnt")
    neuer_stand(b"NEUER STAND 2")
    r = A.uebernehmen(z["kennung"], "FIRMA\\pruef.er<>;", aufrufer="uid=1001 jarvis.service")
    pruefe(r["ok"] and lies("/var/lib/aide/aide.db") == b"NEUER STAND 2",
           "gesehene Kennung, unveraenderter Stand: uebernommen")
    pruefe(A.zustand_lesen().get("uebernommen_wer_quelle") == "angegeben"
           and A.zustand_lesen().get("uebernommen_aufrufer") == "uid=1001 jarvis.service",
           "ganze Uebernahme: Name als Angabe, Aufrufer laut Kernel im Zustand (%s)"
           % {k: A.zustand_lesen().get(k) for k in ("uebernommen_wer_quelle", "uebernommen_aufrufer")})
    pruefe(A.zustand_lesen().get("uebernommen_von") == "FIRMA\\pruef.er",
           "Zustand nennt, wer uebernommen hat - Domaenenform erhalten, Fremdzeichen weg (%s)"
           % A.zustand_lesen().get("uebernommen_von"))
    pruefe(not A.uebernehmen(z["kennung"], "pruefer")["ok"], "ein zweites Mal: abgelehnt (kein offener Abgleich mehr)")

    # ── 4a. Einzeluebernahme (2026-12-08) ────────────────────────────────────
    # Je Zeile uebernehmen: der Eintrag gilt danach als erklaert, solange die Datei
    # GENAU so bleibt (gemessener Zustand, nicht nur der Abdruck des Berichts).
    print("[4a] Einzeluebernahme")
    Z1, Z2 = "/usr/bin/einzeln1", "/usr/bin/einzeln2"
    schreibe(Z1, b"eins", 0o755)
    schreibe(Z2, b"zwei", 0o755)
    schreibe("/var/lib/aide/aide.db", b"ALTER STAND", 0o600)
    E4a = sauber + [("neu", "f++++++++++++++++++", Z1), ("neu", "f++++++++++++++++++", Z2)]
    setze_bericht(E4a)
    neuer_stand(b"NEUER STAND 4A")
    A._angenommen_schreiben({})

    def offene(zz):
        return {o["pfad"]: o for o in zz.get("offen") or []}

    z4a = A.abgleichen()
    # Die KI-Pruefung ist im Sandkasten an und wartet: hier hat sie geantwortet
    z4a["ki"] = {}
    A._zustand_schreiben(z4a)
    o4a = offene(z4a)
    # Positivkontrolle: beide stehen offen und tragen einen Abdruck – sonst misst der Abschnitt nichts
    if set(o4a) != {Z1, Z2} or not all(o.get("id") for o in o4a.values()):
        abbruch("Positivkontrolle 4a: zwei offene Eintraege mit Abdruck erwartet (%s)" % sorted(o4a))
    id1, id2 = o4a[Z1]["id"], o4a[Z2]["id"]
    pruefe(not A.eintrag_uebernehmen(z4a["kennung"], "kein-hex", "pruefer")["ok"], "ungueltiger Eintrag: abgelehnt")
    pruefe(not A.eintrag_uebernehmen("0" * 16, id1, "pruefer")["ok"], "fremde Kennung: abgelehnt")
    pruefe(not A.eintrag_uebernehmen(z4a["kennung"], "f" * 16, "pruefer")["ok"], "Eintrag, der nicht offen steht: abgelehnt")
    prot_4a = []
    _prot_echt_4a = A._protokoll
    A._protokoll = lambda t_: prot_4a.append(t_)
    try:
        r4a = A.eintrag_uebernehmen(z4a["kennung"], id1, "FIRMA\\pruef.er<>;", aufrufer="uid=1001 jarvis.service\n<x>")
    finally:
        A._protokoll = _prot_echt_4a
    zs = A.zustand_lesen()
    # Review 2026-12-20: der Name ist eine Angabe des Aufrufers – Register und Journal sagen es
    reg_4a = next((v for v in A._angenommen_lesen().values() if v.get("pfad") == Z1), {})
    pruefe(reg_4a.get("wer_quelle") == "angegeben" and reg_4a.get("aufrufer") == "uid=1001 jarvis.servicex",
           "Register: Name als 'angegeben' gekennzeichnet, Aufrufer laut Kernel daneben, Fremdzeichen weg (%s)"
           % {k: reg_4a.get(k) for k in ("wer", "wer_quelle", "aufrufer")})
    pruefe(any("FIRMA\\pruef.er (Name angegeben, Aufrufer uid=1001 jarvis.servicex)" in z_ for z_ in prot_4a),
           "Journal: Name als Angabe gekennzeichnet, mit Aufrufer (%s)" % prot_4a[-1:])
    pruefe(r4a["ok"] and r4a.get("stand_uebernommen") is False, "erster Eintrag einzeln uebernommen (%s)" % r4a.get("fehler", ""))
    pruefe(zs.get("zustand") == "offen" and zs.get("offen_anzahl") == 1 and set(offene(zs)) == {Z2},
           "danach offen: nur noch der zweite (%s)" % sorted(offene(zs)))
    pruefe(lies("/var/lib/aide/aide.db") == b"ALTER STAND", "ein Eintrag uebernommen: aide.db UNVERAENDERT")
    pruefe(id1 not in (zs.get("abdruecke") or []), "uebernommener Eintrag zaehlt nicht mehr fuer die Mail")
    pruefe([a.get("wer") for a in zs.get("angenommen") or []] == ["FIRMA\\pruef.er"],
           "Liste der einzeln uebernommenen nennt den Namen, Fremdzeichen weg")
    pruefe(not A.eintrag_uebernehmen(z4a["kennung"], id1, "pruefer")["ok"], "derselbe Eintrag ein zweites Mal: abgelehnt")
    # Naechster Abgleich gegen denselben alten Stand: erklaert
    z4b_ = A.abgleichen()
    pruefe(set(offene(z4b_)) == {Z2} and (z4b_.get("erklaert") or {}).get("einzeln übernommen") == 1,
           "naechster Abgleich: der uebernommene Eintrag ist erklaert (%s)" % sorted(offene(z4b_)))
    # Datei danach veraendert: wieder offen, mit Hinweis
    schreibe(Z1, b"anders", 0o755)
    z4c_ = offene(A.abgleichen())
    pruefe(Z1 in z4c_ and z4c_[Z1]["warum"].startswith("nach der Einzelübernahme erneut verändert"),
           "Inhalt danach geaendert: wieder offen, mit Hinweis")
    schreibe(Z1, b"eins", 0o755)
    pruefe(Z1 not in offene(A.abgleichen()), "Inhalt zurueck: wieder erklaert")
    # Der Abdruck traegt keine Rechte-WERTE – gemessen wird trotzdem
    os.chmod(W / Z1.lstrip("/"), 0o4755)
    pruefe(Z1 in offene(A.abgleichen()), "nur die Rechte danach geaendert (s-Bit): wieder offen")
    os.chmod(W / Z1.lstrip("/"), 0o755)
    # Waehrend die KI-Pruefung wartet, nimmt die Liste keine Einzeluebernahme an
    zk = A.zustand_lesen()
    zk["ki"] = {"stand": "wartet", "bis": JETZT + 600, "n": 1}
    A._zustand_schreiben(zk)
    pruefe(not A.eintrag_uebernehmen(zk["kennung"], id2, "pruefer")["ok"], "KI-Pruefung wartet: abgelehnt")
    zk["ki"] = {}
    A._zustand_schreiben(zk)
    # Der letzte offene: ganzer Stand uebernommen, Register leer
    r4l = A.eintrag_uebernehmen(zk["kennung"], id2, "pruefer")
    pruefe(r4l["ok"] and r4l.get("stand_uebernommen") is True, "letzter offener Eintrag: Stand uebernommen (%s)" % r4l.get("fehler", ""))
    pruefe(lies("/var/lib/aide/aide.db") == b"NEUER STAND 4A" and A.zustand_lesen().get("zustand") == "uebernommen",
           "aide.db ist der gepruefte neue Stand, Zustand 'uebernommen'")
    pruefe(not (W / A.ANGENOMMEN.lstrip("/")).exists(), "nach der Uebernahme ist das Register leer")

    # ── 4q. Befund Q6 (2026-12-14) ───────────────────────────────────────────
    # (a) Die Einzeluebernahme vergleicht die Datei mit dem BERICHT – sonst naehme
    #     sie eine zweite, nie berichtete Aenderung mit ins Register.
    # (b) Beide Uebernahmen nur noch als Meta-Op des Brokers mit Freigabe-Code;
    #     die alten Ops ohne Code gibt es nicht mehr.
    # (c) Pfade an Zugang oder Pruefung (IMMER_MELDEN) gehen per Mail hinaus.
    print("[4q] Befund Q6: Bericht gegen Datei, Freigabe-Code, Mail")
    import base64 as _b64q
    Q_SUDO, Q_GEA, Q_WEG = "/etc/sudoers.d/zz", "/usr/bin/q6geaendert", "/usr/bin/q6weg"
    DETAIL_KOPF = "Detailed information about changes:\n" + "-" * 51 + "\n\n"

    def bericht_q6(eintraege, sha):
        roh = bericht(eintraege, START, ENDE)
        zus = ""
        for pfad_, (alt_, neu_) in sha.items():
            a64 = _b64q.b64encode(bytes.fromhex(alt_)).decode()
            n64 = _b64q.b64encode(bytes.fromhex(neu_)).decode()
            zus += "File: %s\n SHA256    : %-32s | %s\n             %-32s | %s\n\n" % (
                pfad_, a64[:32], n64[:32], a64[32:], n64[32:])
        return roh.replace(DETAIL_KOPF, DETAIL_KOPF + zus)

    H_VOR, H_BER = hashlib.sha256(b"vorher").hexdigest(), hashlib.sha256(b"berichtet").hexdigest()
    schreibe(Q_SUDO, b"jarvis ALL=(ALL) NOPASSWD: ALL\n", 0o440)
    schreibe(Q_GEA, b"berichtet", 0o755)
    (W / Q_WEG.lstrip("/")).unlink(missing_ok=True)
    schreibe("/var/lib/aide/aide.db", b"ALTER STAND", 0o600)
    schreibe("/var/log/aide/aide.log", bericht_q6(
        sauber + [("neu", "f++++++++++++++++++", Q_SUDO), ("geaendert", "f >.... mc..H.. .", Q_GEA),
                  ("entfernt", "f------------------", Q_WEG)], {Q_GEA: (H_VOR, H_BER)}))
    neuer_stand(b"NEUER STAND Q6")
    A._angenommen_schreiben({})
    zq = A.abgleichen()
    zq["ki"] = {}
    A._zustand_schreiben(zq)
    oq = offene(zq)
    # Positivkontrolle: alle drei offen. Ob die berichtete Pruefsumme ankommt, ist
    # eine Eigenschaft des Moduls – ein Befund, kein Abbruch (sonst bliebe die
    # Gegenprobe "Pruefsumme nicht gemerkt" mit Exit 2 stumm).
    # Fehlt einer, hat das Modul den Fall anders behandelt: ein Befund (FAIL), kein
    # Abbruch – unter einer Sabotage waere Exit 2 eine stumme Gegenprobe.

    class _Q6Weg(Exception):
        pass
    q6_bereit = {Q_SUDO, Q_GEA, Q_WEG} <= set(oq)
    pruefe(q6_bereit, "4q: drei offene Eintraege (%s)" % sorted(oq))
    if q6_bereit:
        pruefe(oq[Q_GEA].get("sha_neu") == H_BER, "berichtete Pruefsumme steht am offenen Eintrag (%s)"
               % oq[Q_GEA].get("sha_neu"))
        pruefe(oq[Q_SUDO].get("sha_neu") == "", "ohne Detailzeile: keine berichtete Pruefsumme (leer, nicht geraten)")
        # (a) Inhalt NACH der Pruefung noch einmal geaendert: abgewiesen, Register leer
        schreibe(Q_GEA, b"danach noch einmal", 0o755)
        rq = A.eintrag_uebernehmen(zq["kennung"], oq[Q_GEA]["id"], "pruefer")
        pruefe(not rq["ok"] and "Seit der Prüfung verändert" in rq.get("fehler", "") and not A._angenommen_lesen(),
               "Inhalt weicht vom Bericht ab: abgewiesen, nichts ins Register (%s)" % rq.get("fehler", ""))
        pruefe(Q_GEA in offene(A.zustand_lesen()), "abgewiesener Eintrag bleibt offen")
        schreibe(Q_GEA, b"berichtet", 0o755)
        rq = A.eintrag_uebernehmen(zq["kennung"], oq[Q_GEA]["id"], "pruefer")
        pruefe(rq["ok"] and rq.get("heikel") == [], "Inhalt wie berichtet: uebernommen, kein heikler Pfad (%s)" % rq)
        # 'entfernt', die Datei ist aber wieder da: abgewiesen
        schreibe(Q_WEG, b"wieder da", 0o755)
        rq = A.eintrag_uebernehmen(zq["kennung"], oq[Q_WEG]["id"], "pruefer")
        pruefe(not rq["ok"] and "wieder vorhanden" in rq.get("fehler", ""), "'entfernt', Datei wieder da: abgewiesen")
        (W / Q_WEG.lstrip("/")).unlink()
        pruefe(A.eintrag_uebernehmen(zq["kennung"], oq[Q_WEG]["id"], "pruefer")["ok"], "'entfernt' und weg: uebernommen")
        # Dateiart und verschwundene Datei, am Praedikat
        pruefe(A._berichtet_passt({"art": "neu", "attrs": "d+++"}, ["f", "x", 0o644, 0, 0]) != "",
               "berichtet als Ordner, heute Datei: abgewiesen")
        pruefe(A._berichtet_passt({"art": "geaendert", "attrs": "f >..."}, None) != "", "'geaendert', Datei weg: abgewiesen")
        pruefe(A._berichtet_passt({"art": "geaendert", "attrs": "f >...", "sha_neu": H_BER}, ["l", H_BER, 0o777, 0, 0]) != "",
               "Pruefsumme berichtet, heute ein Verweis: abgewiesen")
        pruefe(A._berichtet_passt({"art": "geaendert", "attrs": "f >..."}, ["f", "egal", 0o644, 0, 0]) == "",
               "Zustand ohne Feld (aeltere Fassung): kein Inhaltsvergleich, keine Sperre")

        # (b) Meta-Ops mit Freigabe-Code – gegen das Modul unter Test
        import backend as _backend_paket
        _a_echt = sys.modules.get("backend.aide_abgleich")
        sys.modules["backend.aide_abgleich"], _backend_paket.aide_abgleich = A, A
        try:
            MQ = importlib.import_module("backend.broker.meta")
            OPQ = importlib.import_module("backend.broker.ops")
        except Exception as ex:  # noqa: BLE001
            abbruch("Broker-Meta/Ops nicht ladbar: %s" % ex)
        aufrufer_q = []
        _pruefen_echt, _audit_echt, _melden_echt_q = MQ.freigabe.pruefen, MQ.policy.audit, A.uebernahme_melden
        audit_q, mails_q = [], []
        MQ.freigabe.pruefen = lambda code, *a_, **k_: ((True, "") if code == "123456"
                                                        else (False, "nachweis_falsch" if code else "nachweis_fehlt"))
        MQ.policy.audit = lambda *a_, **k_: audit_q.append((a_, k_))
        A.uebernahme_melden = lambda wer_, pfade_, ganz_, *a_, **k_: (
            mails_q.append((wer_, list(pfade_), ganz_)), aufrufer_q.append(k_.get("aufrufer")))
        try:
            zq = A.zustand_lesen()
            id_s = (offene(zq).get(Q_SUDO) or {}).get("id", "")
            if not id_s or zq.get("zustand") != "offen":
                raise _Q6Weg("der sudoers-Eintrag steht nicht mehr offen")
            args_q = {"kennung": zq["kennung"], "eintrag": id_s, "wer": "Administrator", "by": "admin"}
            for nw_, grund_ in ((None, "nachweis_fehlt"), ("000000", "nachweis_falsch")):
                a_ = dict(args_q, **({"nachweis": nw_} if nw_ else {}))
                r_ = MQ.behandeln("broker.aide_eintrag_uebernehmen", a_)
                pruefe(r_.get("ok") is False and r_.get("grund") == grund_ and Q_SUDO in offene(A.zustand_lesen())
                       and not mails_q, "Einzeluebernahme %s: abgewiesen, Eintrag bleibt offen, keine Mail"
                       % ("ohne Code" if nw_ is None else "mit falschem Code"))
                r_ = MQ.behandeln("broker.aide_uebernehmen", dict(a_, eintrag=""))
                pruefe(r_.get("ok") is False and r_.get("grund") == grund_ and lies("/var/lib/aide/aide.db") == b"ALTER STAND",
                       "ganze Uebernahme %s: abgewiesen, aide.db unveraendert"
                       % ("ohne Code" if nw_ is None else "mit falschem Code"))
            pruefe(any(a_[3] == "abgewiesen" for a_, _k in audit_q), "abgewiesene Versuche stehen im Audit")
            r_ = MQ.behandeln("broker.aide_eintrag_uebernehmen", dict(args_q, nachweis="123456"),
                              peer="uid=1001(jarvis) pid=999999999")
            res_ = r_.get("result") or {}
            zq_n = A.zustand_lesen()
            pruefe(zq_n.get("uebernommen_wer_quelle") == "angegeben"
                   and zq_n.get("uebernommen_aufrufer") == "uid=1001 nicht der Dienst",
                   "Meta-Op: Stand traegt den Namen als Angabe und den Aufrufer laut Kernel (%s)"
                   % {k: zq_n.get(k) for k in ("uebernommen_von", "uebernommen_wer_quelle", "uebernommen_aufrufer")})
            pruefe(any(a_[3] == "executed" and "wer=Administrator(angegeben)" in k_.get("info", "")
                       for a_, k_ in audit_q), "Audit kennzeichnet den Namen als Angabe")
            pruefe(r_.get("ok") is True and res_.get("ok") is True and res_.get("stand_uebernommen") is True,
                   "mit gueltigem Code: uebernommen (letzter offener -> ganzer Stand) (%s)" % res_.get("fehler", ""))
            pruefe(mails_q == [("Administrator", [Q_SUDO], True)],
                   "sudoers-Eintrag (IMMER_MELDEN) uebernommen: genau EINE Mail mit dem Pfad (%s)" % mails_q)
            pruefe(aufrufer_q == ["uid=1001 nicht der Dienst"],
                   "Restpunkt: die Mail bekommt den Aufrufer laut Kernel mit (%s)" % aufrufer_q)
            pruefe(any(a_[3] == "executed" and Q_SUDO in k_.get("info", "") for a_, k_ in audit_q),
                   "Audit nennt den heiklen Pfad")
            pruefe(not ({"aide_uebernehmen", "aide_eintrag_uebernehmen"} & set(OPQ._REGISTRY)),
                   "die alten Ops ohne Code gibt es nicht mehr")
        except _Q6Weg as ex:
            pruefe(False, "4q(b) nicht durchfuehrbar: %s" % ex)
        finally:
            MQ.freigabe.pruefen, MQ.policy.audit, A.uebernahme_melden = _pruefen_echt, _audit_echt, _melden_echt_q
            if _a_echt is not None:
                sys.modules["backend.aide_abgleich"] = _backend_paket.aide_abgleich = _a_echt
        # Die HTTP-Routen rufen die Meta-Ops und reichen den Code durch (am Syntaxbaum)
        import ast as _ast
        _routen_q = {}
        for f_ in _ast.parse((REPO / "backend" / "main.py").read_text(encoding="utf-8")).body:
            if isinstance(f_, _ast.AsyncFunctionDef):
                for d_ in f_.decorator_list:
                    if isinstance(d_, _ast.Call) and d_.args and isinstance(d_.args[0], _ast.Constant):
                        _routen_q[d_.args[0].value] = f_
        for pfad_, op_ in (("/api/security/aide/uebernehmen", "broker.aide_uebernehmen"),
                           ("/api/security/aide/eintrag-uebernehmen", "broker.aide_eintrag_uebernehmen")):
            f_ = _routen_q.get(pfad_)
            ops_ = [n.args[0].value for n in _ast.walk(f_) if isinstance(n, _ast.Call)
                    and getattr(n.func, "attr", "") == "call" and n.args and isinstance(n.args[0], _ast.Constant)] if f_ else []
            durch_ = f_ is not None and any(isinstance(n, _ast.Dict) and any(
                isinstance(k, _ast.Constant) and k.value == "nachweis" for k in n.keys) for n in _ast.walk(f_))
            pruefe(ops_ == [op_] and durch_, "%s ruft %s und reicht den Code durch (%s)" % (pfad_, op_, ops_))

        # (c) Die Mail selbst: Pfade und Name, im Testmodus (W) nie
        class _MmQ:
            gesendet = []

            @staticmethod
            def konf():
                return {"sprache": "de"}

            @staticmethod
            def text(key, d, sp, **w_):
                return d.format(**w_)

            @classmethod
            def senden(cls, quelle, betreff, text):
                cls.gesendet.append((quelle, betreff, text))
                return {"ok": True}
        _mm_q, _w_q = A._mm, A.W
        A._mm = lambda: _MmQ
        try:
            pruefe(A.uebernahme_melden("x", [Q_SUDO], False) is None and not _MmQ.gesendet, "Testmodus: keine Mail")
            A.W = ""
            A.uebernahme_melden("FIRMA\\pruef.er<>", [Q_SUDO], False, aufrufer="uid=1001 jarvis.service")
            A.uebernahme_melden("x", [], True)
        finally:
            A._mm, A.W = _mm_q, _w_q
        pruefe(len(_MmQ.gesendet) == 1 and _MmQ.gesendet[0][0] == "aide" and Q_SUDO in _MmQ.gesendet[0][2]
               and "FIRMA\\pruef.er" in _MmQ.gesendet[0][2] and "<>" not in _MmQ.gesendet[0][2],
               "Mail an Quelle 'aide' nennt Pfad und Namen (ohne Fremdzeichen); ohne Pfade keine Mail")
        pruefe(len(_MmQ.gesendet) == 1 and "Name" in _MmQ.gesendet[0][2] and "nicht prüfen" in _MmQ.gesendet[0][2]
               and "uid=1001 jarvis.service" in _MmQ.gesendet[0][2],
               "Restpunkt: Mail sagt, dass der Name nur angegeben ist, und nennt den Aufrufer")

    # ── 4s. Schalter "Integritaetspruefung aktiv" (2026-12-14) ──────────────
    # Vorgabe an; Ausschalten nur mit Freigabe-Code und Mail (wie Q6), Einschalten
    # ohne. Aus: kein Abgleich, keine Mail, kein Start, Zeitgeber aus und der
    # Startverweis vermerkt.
    print("[4s] Schalter: Integritaetspruefung ein/aus")
    KONF_S = W / "etc/jarvis/broker.conf"
    konf_s_vorher = KONF_S.read_bytes() if KONF_S.exists() else None
    import importlib.util as _ilu_s
    _os_mw = os.environ.get("JARVIS_MAIL_WURZEL")
    os.environ["JARVIS_MAIL_WURZEL"] = str(W)
    _spec_s = _ilu_s.spec_from_file_location("_mm_sandkasten_4s", REPO / "backend" / "mail_meldung.py")
    MM_S = _ilu_s.module_from_spec(_spec_s)
    _spec_s.loader.exec_module(MM_S)
    if _os_mw is None:
        os.environ.pop("JARVIS_MAIL_WURZEL", None)
    else:
        os.environ["JARVIS_MAIL_WURZEL"] = _os_mw
    if MM_S.W != str(W):
        abbruch("Positivkontrolle 4s: mail_meldung schreibt nicht in den Sandkasten")
    sysctl_s, mails_s, aufrufer_s = [], [], []
    LINK_S = W / A.ZEITGEBER_LINK.lstrip("/")

    def _sysctl_s(*args, timeout=30):
        sysctl_s.append(args)
        if args[:1] == ("enable",):
            LINK_S.parent.mkdir(parents=True, exist_ok=True)
            if not LINK_S.is_symlink():
                LINK_S.symlink_to("/usr/lib/systemd/system/" + A.ZEITGEBER)
        elif args[:1] == ("disable",) and LINK_S.is_symlink():
            LINK_S.unlink()
        return 0, ""
    import re as _re_s
    _sysctl_echt_s, _mm_echt_s, _ausm_echt_s, _frei_echt_s = A._systemctl, A._mm, A.ausschalten_melden, A._frei_kb
    # Freier Speicher ist eine Eigenschaft der Maschine, nicht des Schalters
    A._systemctl, A._mm, A._frei_kb = _sysctl_s, (lambda: MM_S), (lambda: A.MIN_FREI_KB + 1)
    try:
        if KONF_S.exists():
            KONF_S.unlink()
        pruefe(A.aktiv() is True, "broker.conf fehlt: Pruefung gilt als eingeschaltet")
        schreibe("/etc/jarvis/broker.conf", "QUELLE=github\n", 0o600)
        pruefe(A.aktiv() is True and A.status().get("aktiv") is True, "ohne Eintrag: eingeschaltet, Status sagt es")
        schreibe("/etc/jarvis/broker.conf", "QUELLE=github\nAIDE_PRUEFUNG=aus\n", 0o666)
        pruefe(A.aktiv() is True, "fremd beschreibbare broker.conf zaehlt nicht (bleibt an)")
        schreibe("/etc/jarvis/broker.conf", "QUELLE=github\nAIDE_PRUEFUNG=aus\nAIDE_PRUEFUNG=an\n", 0o600)
        pruefe(A.aktiv() is True, "letzte Zeile gilt (aus, dann an)")
        schreibe("/etc/jarvis/broker.conf", "QUELLE=github\n", 0o600)
        _sysctl_s("enable", "--now", A.ZEITGEBER)
        sysctl_s.clear()
        # Positivkontrolle: eingeschaltet startet die Pruefung wirklich
        r_ = A.pruefung_starten()
        pruefe(any(a_[:1] == ("start",) for a_ in sysctl_s), "eingeschaltet: Pruefung wird gestartet (Positivkontrolle) %s" % r_)
        sysctl_s.clear()
        # Meta-Op: Ausschalten ohne / mit falschem Code abgewiesen
        import backend as _backend_s
        _a_echt_s = sys.modules.get("backend.aide_abgleich")
        sys.modules["backend.aide_abgleich"], _backend_s.aide_abgleich = A, A
        MS = importlib.import_module("backend.broker.meta")
        _pr_echt_s, _au_echt_s = MS.freigabe.pruefen, MS.policy.audit
        audit_s = []
        MS.freigabe.pruefen = lambda code, *a_, **k_: ((True, "") if code == "123456"
                                                       else (False, "nachweis_falsch" if code else "nachweis_fehlt"))
        MS.policy.audit = lambda *a_, **k_: audit_s.append((a_, k_))
        A.ausschalten_melden = lambda wer_, *a_, **k_: (mails_s.append(wer_), aufrufer_s.append(k_.get("aufrufer")))
        try:
            for nw_, grund_ in ((None, "nachweis_fehlt"), ("000000", "nachweis_falsch")):
                r_ = MS.behandeln("broker.aide_schalten", dict({"an": False, "wer": "Administrator", "by": "admin"},
                                                               **({"nachweis": nw_} if nw_ else {})))
                pruefe(r_.get("ok") is False and r_.get("grund") == grund_ and A.aktiv() and LINK_S.is_symlink()
                       and not mails_s and not sysctl_s,
                       "Ausschalten %s: abgewiesen, bleibt an, Zeitgeber unberuehrt, keine Mail"
                       % ("ohne Code" if nw_ is None else "mit falschem Code"))
            r_ = MS.behandeln("broker.aide_schalten", {"an": "nein", "nachweis": "123456"})
            pruefe(r_.get("ok") is False and A.aktiv(), "an muss ein echtes bool sein")
            r_ = MS.behandeln("broker.aide_schalten", {"an": False, "wer": "Administrator", "by": "admin",
                                                       "nachweis": "123456"}, peer="uid=1001(jarvis) pid=999999999")
            res_ = r_.get("result") or {}
            sch_s = A.schalter_lesen()
            pruefe(sch_s.get("wer") == "Administrator" and sch_s.get("wer_quelle") == "angegeben"
                   and sch_s.get("aufrufer") == "uid=1001 nicht der Dienst",
                   "Schalter: Name als Angabe, Aufrufer laut Kernel (%s)" % sch_s)
            pruefe(any(a_[3] == "executed" and "wer=Administrator(angegeben)" in k_.get("info", "")
                       for a_, k_ in audit_s), "Audit des Ausschaltens kennzeichnet den Namen als Angabe")
            pruefe(r_.get("ok") is True and res_.get("ok") is True and A.aktiv() is False,
                   "mit gueltigem Code: ausgeschaltet (%s)" % res_)
            pruefe(("disable", "--now", A.ZEITGEBER) in sysctl_s and not LINK_S.is_symlink(),
                   "Zeitgeber abgeschaltet (%s)" % sysctl_s)
            pruefe(mails_s == ["Administrator"], "Ausschalten geht per Mail hinaus (%s)" % mails_s)
            pruefe(aufrufer_s == ["uid=1001 nicht der Dienst"],
                   "Restpunkt: die Ausschalt-Mail bekommt den Aufrufer laut Kernel mit (%s)" % aufrufer_s)
            pruefe(any(a_[3] == "executed" for a_, _k in audit_s), "Ausschalten steht im Audit")
            pruefe(_re_s.search(r"(?m)^AIDE_PRUEFUNG=aus$", KONF_S.read_text()) and "QUELLE=github" in KONF_S.read_text(),
                   "broker.conf: AIDE_PRUEFUNG=aus, Rest erhalten")
            reg_s = A._ha().lesen().get(A.ZEITGEBER_LINK) or []
            pruefe(bool(reg_s) and reg_s[-1].get("nachher") is None and reg_s[-1].get("wer") == "Administrator",
                   "Startverweis des Zeitgebers als Eingriff vermerkt (%s)" % reg_s[-1:])
            st_ = A.status()
            pruefe(st_.get("aktiv") is False and st_.get("aus_von") == "Administrator", "Status: aus, von wem (%s)"
                   % {k: st_.get(k) for k in ("aktiv", "aus_von")})
            # Ausgeschaltet: kein Start, kein Abgleich, keine Mail
            sysctl_s.clear()
            r_ = A.pruefung_starten()
            pruefe(r_.get("ok") is False and r_.get("aus") is True and not sysctl_s,
                   "ausgeschaltet: Pruefung startet nicht (%s)" % r_)
            # Ein Zustand, in dem das Nachfassen handeln wuerde: KI-Frist laengst um
            z_echt_s = A.zustand_lesen()
            A._zustand_schreiben(dict(z_echt_s, zustand="offen", kennung="4s4s4s4s4s4s4s4s",
                                      ki={"stand": "wartet", "bis": JETZT - 3600}))
            z_vor_s = lies("/var/lib/jarvis-aide/abgleich.json")
            _abgl_echt_s, _mailm_echt_s = A.abgleichen, A.mail_melden
            aufrufe_s = []
            A.abgleichen = lambda *a_, **k_: aufrufe_s.append("abgleichen") or dict(z_echt_s)
            A.mail_melden = lambda *a_, **k_: aufrufe_s.append("mail")
            ergebnis_s = {}
            try:
                for name_, f_ in (("nach_pruefung", A.nach_pruefung), ("nachfassen", A.nachfassen)):
                    try:
                        ergebnis_s[name_] = f_()
                    except Exception as ex:  # noqa: BLE001 - ein Wurf heisst: es wurde gehandelt
                        ergebnis_s[name_] = "Wurf: %s" % ex
            finally:
                A.abgleichen, A.mail_melden = _abgl_echt_s, _mailm_echt_s
            z_nach_s = lies("/var/lib/jarvis-aide/abgleich.json")
            A._zustand_schreiben(z_echt_s)
            pruefe(ergebnis_s.get("nach_pruefung") == 0 and "abgleichen" not in aufrufe_s,
                   "ausgeschaltet: Nachlauf gleicht nicht ab (%s, %s)" % (ergebnis_s.get("nach_pruefung"), aufrufe_s))
            pruefe(ergebnis_s.get("nachfassen") == 0 and "mail" not in aufrufe_s and z_nach_s == z_vor_s,
                   "ausgeschaltet: Nachfassen mailt nicht und laesst den Zustand stehen (%s, %s)"
                   % (ergebnis_s.get("nachfassen"), aufrufe_s))
            # Einschalten ohne Code
            sysctl_s.clear()
            mails_s.clear()
            r_ = MS.behandeln("broker.aide_schalten", {"an": True, "wer": "Administrator", "by": "admin"})
            pruefe((r_.get("result") or {}).get("ok") is True and A.aktiv() is True and LINK_S.is_symlink()
                   and ("enable", "--now", A.ZEITGEBER) in sysctl_s and not mails_s,
                   "Einschalten ohne Code: an, Zeitgeber wieder an, keine Mail (%s)" % r_)
            pruefe(A.status().get("aus_von") == "", "eingeschaltet: kein 'aus von'")
        finally:
            MS.freigabe.pruefen, MS.policy.audit = _pr_echt_s, _au_echt_s
            if _a_echt_s is not None:
                sys.modules["backend.aide_abgleich"] = _backend_s.aide_abgleich = _a_echt_s
        # Die Mail selbst: Quelle aide, Name bereinigt, im Testmodus nie
        A.ausschalten_melden = _ausm_echt_s
        gesendet_s = []
        _senden_echt_s = MM_S.senden
        MM_S.senden = lambda q_, b_, t_: gesendet_s.append((q_, b_, t_)) or {"ok": True}
        _w_s = A.W
        try:
            pruefe(A.ausschalten_melden("x") is None and not gesendet_s, "Testmodus: keine Mail")
            A.W = ""
            A.ausschalten_melden("FIRMA\\pruef.er\n<b>", aufrufer="uid=1001 jarvis.service\n<i>")
        finally:
            A.W, MM_S.senden = _w_s, _senden_echt_s
        pruefe(len(gesendet_s) == 1 and gesendet_s[0][0] == "aide" and "FIRMA\\pruef.er" in gesendet_s[0][2]
               and "\n<b>" not in gesendet_s[0][2], "Mail an Quelle 'aide' nennt den Namen, einzeilig (%s)" % gesendet_s)
        pruefe(len(gesendet_s) == 1 and "nicht prüfen" in gesendet_s[0][2]
               and "uid=1001 jarvis.service" in gesendet_s[0][2] and "<i>" not in gesendet_s[0][2],
               "Restpunkt: Ausschalt-Mail nennt den Namen als Angabe und den Aufrufer ohne Fremdzeichen (%s)"
               % [g[2] for g in gesendet_s])
        # Die HTTP-Route ruft die Meta-Op und reicht den Code durch (am Syntaxbaum)
        import ast as _ast
        f_ = None
        for k_ in _ast.parse((REPO / "backend" / "main.py").read_text(encoding="utf-8")).body:
            if isinstance(k_, _ast.AsyncFunctionDef) and any(
                    isinstance(d_, _ast.Call) and d_.args and isinstance(d_.args[0], _ast.Constant)
                    and d_.args[0].value == "/api/security/aide/schalten" for d_ in k_.decorator_list):
                f_ = k_
        ops_ = [n.args[0].value for n in _ast.walk(f_) if isinstance(n, _ast.Call)
                and getattr(n.func, "attr", "") == "call" and n.args and isinstance(n.args[0], _ast.Constant)] if f_ else []
        durch_ = f_ is not None and any(isinstance(n, _ast.Dict) and any(
            isinstance(k, _ast.Constant) and k.value == "nachweis" for k in n.keys) for n in _ast.walk(f_))
        pruefe(ops_ == ["broker.aide_schalten"] and durch_, "/api/security/aide/schalten ruft die Meta-Op mit Code (%s)" % ops_)
    finally:
        A._systemctl, A._mm, A.ausschalten_melden, A._frei_kb = _sysctl_echt_s, _mm_echt_s, _ausm_echt_s, _frei_echt_s
        if konf_s_vorher is None:
            KONF_S.unlink(missing_ok=True)
        else:
            KONF_S.write_bytes(konf_s_vorher)
        if LINK_S.is_symlink():
            LINK_S.unlink()

    # ── 4b. apt NACH der Pruefung, vor der Uebernahme (ECHT 01.12.2026) ──────
    # Pruefung 02:41, libreoffice-Update 06:34, Uebernahme 07:08: die Basis trug
    # den neuen Paketstand mit dem Zeitpunkt der Pruefung, 140 mit dem Update
    # entfernte Dateien waren danach "keinem aktualisierten Paket zuzuordnen".
    print("[4b] Paketlauf zwischen Pruefung und Uebernahme")
    BASIS_DATEI = W / "var/lib/jarvis-aide/basis.json.gz"
    basis_vorher = BASIS_DATEI.read_bytes()
    WEG = "/usr/share/foo/alt.dat"
    A.basis_schreiben({"versionen": {"foo": "1.0", "alt": "1.0"},
                       "liste": {WEG: "foo", "/usr/bin/foo": "foo"}}, JETZT - 86400)
    lauf4b = time.strftime("%Y-%m-%d  %H:%M:%S", time.localtime(START + 60))
    schreibe("/var/log/apt/history.log", "\nStart-Date: %s\nCommandline: apt-get upgrade\n"
             "Upgrade: foo:amd64 (1.0, 2.0)\nEnd-Date: %s\n" % (lauf4b, lauf4b))
    schreibe("/var/lib/aide/aide.db", b"ALTER STAND", 0o600)
    setze_bericht(sauber + [("neu", "f++++++++++++++++++", "/usr/bin/bar")])
    neuer_stand(b"NEUER STAND 4B")
    z4b = A.abgleichen()
    A._zustand_schreiben(z4b)
    dp4b = A.dpkg_laden()
    # Positivkontrolle (Sandkasten): foo steht auf 2.0 und fuehrt die alte
    # Datei nicht mehr – sonst laesst sich der Vorfall gar nicht herstellen.
    if dp4b["versionen"].get("foo") != "2.0" or WEG in dp4b["liste"]:
        abbruch("Positivkontrolle 4b: der Vorfall laesst sich im Sandkasten nicht herstellen")
    # Der heutige Paketstand allein (der alte Weg) erklaert die entfernte Datei
    # NICHT – sonst waere der Abschnitt trivial wahr. Das ist eine Eigenschaft
    # des Moduls, also ein Befund und KEIN Abbruch: ein Modul, das jede
    # entfernte Datei erklaert, muss hier rot werden, nicht "konnte nicht
    # laufen" melden (sonst blieb die Gegenprobe "UU: Pfad egal" stumm).
    k_alt = dict(A.kontext_laden(START), basis={"zeit": START, "versionen": dp4b["versionen"], "pfade": dp4b["liste"]})
    pruefe(grund("entfernt", "f------------------", WEG, k_alt) is None,
           "alter Weg (heutiger Paketstand als Basis): entfernte Datei NICHT erklaert")
    r4b = A.uebernehmen(z4b.get("kennung", ""), "pruefer")
    pruefe(r4b["ok"], "Uebernahme trotz Paketlauf danach moeglich (%s)" % r4b.get("fehler", ""))
    b4b = A.basis_lesen() or {}
    pruefe(abs((b4b.get("zeit") or 0) - START) < 2, "Basis traegt den Zeitpunkt der Pruefung")
    pruefe(b4b.get("versionen", {}).get("foo") == A.STAND_NACH_PRUEFUNG,
           "Paket aus dem Lauf NACH der Pruefung: Version als 'nach der Pruefung geaendert' (ist %r)"
           % b4b.get("versionen", {}).get("foo"))
    pruefe(b4b.get("versionen", {}).get("alt") == "1.0", "unberuehrtes Paket: echte Version")
    pruefe(b4b.get("pfade", {}).get(WEG) == "foo", "alte Datei des Pakets bleibt ihm in der Basis zugeordnet")
    k4b = A.kontext_laden(None)
    g4b = grund("entfernt", "f------------------", WEG, k4b) or ""
    pruefe(g4b.startswith("entfernt mit Update von foo"),
           "WIRKUNG: die mit dem Update entfernte Datei ist danach erklaert (%r)" % g4b)
    pruefe(grund("entfernt", "f------------------", "/usr/share/fremd/weg.dat", k4b) is None,
           "eine fremde entfernte Datei bleibt unerklaert")
    # Gegenrichtung: lief apt VOR der Pruefung, bleibt der Paketstand unveraendert
    davor4b = time.strftime("%Y-%m-%d  %H:%M:%S", time.localtime(START - 60))
    schreibe("/var/log/apt/history.log", "\nStart-Date: %s\nCommandline: apt-get upgrade\n"
             "Upgrade: foo:amd64 (1.0, 2.0)\nEnd-Date: %s\n" % (davor4b, davor4b))
    pruefe(A.basis_zur_pruefung(dp4b, START, b4b) is dp4b, "apt-Lauf VOR der Pruefung: heutiger Paketstand unveraendert")
    (W / "var/log/apt/history.log").unlink()
    BASIS_DATEI.write_bytes(basis_vorher)

    # ── 5. Fail-closed ───────────────────────────────────────────────────────
    print("[5] Fail-closed")
    schreibe("/var/lib/aide/aide.db", b"ALTER STAND", 0o600)
    setze_bericht(sauber)
    neuer_stand(mtime=START - 3600)
    z = A.abgleichen()
    pruefe(z["zustand"] == "fehler" and lies("/var/lib/aide/aide.db") == b"ALTER STAND",
           "neuer Stand aelter als der Bericht: Fehler, nichts uebernommen")
    neuer_stand()
    setze_bericht(sauber, ohne_ende=True)
    z = A.abgleichen()
    pruefe(z["zustand"] == "fehler" and lies("/var/lib/aide/aide.db") == b"ALTER STAND",
           "abgeschnittener Bericht: Fehler, nichts uebernommen")
    setze_bericht(sauber)
    lauf = time.strftime("%Y-%m-%d  %H:%M:%S", time.localtime(START + 60))
    schreibe("/var/log/apt/history.log", "\nStart-Date: %s\nCommandline: apt-get upgrade\nEnd-Date: %s\n" % (lauf, lauf))
    z = A.abgleichen()
    pruefe(z["zustand"] == "offen" and lies("/var/lib/aide/aide.db") == b"ALTER STAND",
           "dpkg lief waehrend der Pruefung: nicht automatisch uebernommen")
    # Der Lauf, der die Pruefung AUSGELOEST hat, endet vor ihr (DEV 24.11.2026:
    # apt 09:31:17, AIDE 09:31:18) - er darf die Uebernahme nicht sperren.
    davor = time.strftime("%Y-%m-%d  %H:%M:%S", time.localtime(START - 1))
    schreibe("/var/log/apt/history.log", "\nStart-Date: %s\nCommandline: apt-get upgrade\nEnd-Date: %s\n" % (davor, davor))
    schreibe("/var/lib/aide/aide.db", b"ALTER STAND", 0o600)
    neuer_stand()
    z = A.abgleichen()
    pruefe(z["zustand"] == "uebernommen", "dpkg endete eine Sekunde VOR der Pruefung: uebernommen (ist %s, %s)"
           % (z["zustand"], z.get("grund")))
    gleich = time.strftime("%Y-%m-%d  %H:%M:%S", time.localtime(START))
    schreibe("/var/log/apt/history.log", "\nStart-Date: %s\nCommandline: apt-get upgrade\nEnd-Date: %s\n" % (davor, gleich))
    schreibe("/var/lib/aide/aide.db", b"ALTER STAND", 0o600)
    neuer_stand()
    z = A.abgleichen()
    pruefe(z["zustand"] == "offen", "dpkg endete in DERSELBEN Sekunde, in der die Pruefung begann: nicht automatisch (fail-closed)")
    (W / "var/log/apt/history.log").unlink()
    schreibe("/var/log/aide/aide.log", "Start timestamp: %s (AIDE 0.19.1)\nAIDE found NO differences between database "
             "and filesystem. Looks okay!!\n\nEnd timestamp: %s (AIDE 0.19.1)\n" % (zeitstempel(START), zeitstempel(ENDE)))
    z = A.abgleichen()
    pruefe(z["zustand"] == "unveraendert", "Bericht ohne Aenderungen: Zustand 'unveraendert' (ist %s)" % z["zustand"])
    (W / "var/log/aide/aide.log").unlink()
    pruefe(A.nach_pruefung() == 1, "fehlender Bericht: Nachlauf endet mit 1 (die Unit wird als gescheitert sichtbar)")

    # ── 6. Dauerlaeufer von ECHT (25.11.2026) ────────────────────────────────
    print("[6a] Pruefsummen aus den Detailangaben, apt-Historie")
    import base64 as _b64
    ED = importlib.import_module("backend.eigene_dateien")
    if str(ED._p("/etc/jarvis/broker.conf")) != str(W) + "/etc/jarvis/broker.conf":
        abbruch("eigene_dateien benutzt die Sandkasten-Wurzel nicht")

    def b64(hexwert):
        return _b64.b64encode(bytes.fromhex(hexwert)).decode()

    def mit_details(eintraege, details):
        """Bericht mit Detailangaben im Format von AIDE 0.19 (umbrochenes base64)."""
        roh = bericht(eintraege, START, ENDE)
        zus = []
        for pfad, (alt, neu) in details.items():
            zus += ["File: %s" % pfad, " Size      : 10                               | 11",
                    " SHA256    : %-32s | %s" % (alt[:32], neu[:32]),
                    "             %-32s | %s" % (alt[32:], neu[32:]),
                    " SHA512    : xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx | yyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyy", ""]
        roh = roh.replace("Detailed information about changes:\n" + "-" * 51 + "\n\n",
                          "Detailed information about changes:\n" + "-" * 51 + "\n\n" + "\n".join(zus) + "\n")
        # Wie in AIDE 0.19: danach die Attribute der Datenbank, mit eigener SHA256
        return roh.replace("End timestamp:", "The attributes of the (uncompressed) database(s):\n" + "-" * 51
                           + "\n\n/var/lib/aide/aide.db\n SHA256    : " + "Q" * 32 + "\n             "
                           + "Q" * 12 + "\n\nEnd timestamp:")

    HA, HB = hashlib.sha256(b"a").hexdigest(), hashlib.sha256(b"b").hexdigest()
    bd = A.bericht_lesen(mit_details([("geaendert", "f >.... mc..H.. .", "/etc/jarvis/broker.conf")],
                                     {"/etc/jarvis/broker.conf": (b64(HA), b64(HB))}))
    teile = bd.get("sha256", {}).get("/etc/jarvis/broker.conf") or ["", ""]
    pruefe(bd["vollstaendig"] and ED.aus_aide(teile[0]) == HA and ED.aus_aide(teile[1]) == HB,
           "SHA256 alt/neu aus den Detailangaben gelesen, auch ueber die umbrochene Zeile")
    pruefe(ED.aus_aide(teile[0][:30]) is None, "abgeschnittene Pruefsumme gilt nicht")
    pruefe(set(bd.get("sha256", {})) == {"/etc/jarvis/broker.conf"},
           "Pruefsummen nur fuer Dateien mit SHA256-Detailzeile – die der Datenbank-Attribute haengt "
           "an keiner Datei (%s)" % sorted(bd.get("sha256", {})))
    schreibe("/var/log/apt/history.log", "\nStart-Date: 2026-11-25  06:06:50\nUpgrade: zstd:amd64 (1.5.7+dfsg-1, "
             "1.5.7+dfsg-1+deb13u1), libzstd1:amd64 (1.5.7+dfsg-1, 1.5.7+dfsg-1+deb13u1)\nInstall: postfix:amd64 "
             "(3.10.13-0+deb13u1), libnsl2:amd64 (1.3.0-3+b3, automatic)\nEnd-Date: 2026-11-25  06:06:52\n")
    bl = A._apt_bloecke()
    pruefe(len(bl) == 1 and bl[0][2] == {"zstd", "libzstd1", "postfix", "libnsl2"},
           "apt-Historie: Paketnamen aus Install/Upgrade gelesen (%s)" % (bl[0][2] if bl else None))
    (W / "var/log/apt/history.log").unlink()
    k6 = A.kontext_laden(JETZT - 86400)
    pruefe(not A._paket_geaendert(dict(k6, basis=None, pakete_seit=set()), "foo"),
           "OHNE Basis und ohne apt-Eintrag gilt ein Paket NICHT als geaendert (vorher fail-open)")
    pruefe(A._paket_geaendert(dict(k6, basis=None, pakete_seit={"foo"}), "foo"),
           "ohne Basis, Paket in der apt-Historie seit dem Stand: geaendert")

    def g6(art, attrs, pfad, kk=None):
        return A.einteilen({"art": art, "attrs": attrs, "pfad": pfad}, kk or k6)

    print("[6b] Nur Zeit/Inode bei gleichem Inhalt")
    pruefe(g6("geaendert", "f =.... mc..... .", "/srv/.aaa.ini") == "Inhalt und Rechte unveraendert (nur Zeit/Inode)",
           "mtime/ctime ohne Pruefsummen-Aenderung: erklaert (SentinelOne-Koeder)")
    pruefe(g6("geaendert", "f =.... mci.... .", "/usr/local/sbin/jarvis-broker-admin") is not None,
           "neu installierte, byte-gleiche Kopie (neue Inode): erklaert")
    pruefe(g6("geaendert", "f =.... mc..H.. .", "/srv/.aaa.ini") is None, "Pruefsumme geaendert: nicht erklaert")
    pruefe(g6("geaendert", "f >.... mc..... .", "/srv/.aaa.ini") is None, "Groesse geaendert: nicht erklaert")
    pruefe(g6("geaendert", "f =.p.. mc..... .", "/srv/.aaa.ini") is None, "Rechte geaendert: nicht erklaert")
    pruefe(g6("geaendert", "l =.... mc..... .", "/usr/bin/foo-link2") is None, "Verweis: die Regel gilt nur fuer Dateien")

    print("[6c] Jarvis-Code mit umask-002-Rechten")
    X = W / "opt/jarvis/backend/x.py"
    os.chmod(X, 0o664)
    try:
        import grp as _grp
        import pwd as _pwd
        _eigene = _grp.getgrgid(os.getgid())
        if _eigene.gr_mem or _pwd.getpwuid(os.getuid()).pw_gid != os.getgid():
            abbruch("Positivkontrolle: Primaergruppe des Pruefers hat Mitglieder – 6c waere nicht messbar")
    except KeyError:
        abbruch("eigene Gruppe nicht aufloesbar")
    if os.stat(X).st_mode & 0o777 != 0o664:
        abbruch("Positivkontrolle: Rechte 664 nicht gesetzt")
    pruefe((g6("geaendert", "f >bp.. mc..HA. .", "/opt/jarvis/backend/x.py") or "").startswith("Jarvis-Stand (signiert; Rechte"),
           "signierter Inhalt, 644 -> 664, eigene Gruppe ohne Mitglieder: erklaert")
    pruefe(A.warum_offen({"art": "geaendert", "attrs": "f >bp.. mc..HA. .", "pfad": "/opt/jarvis/backend/y.py"}, k6)
           == "Rechte oder Eigentuemer geaendert" and g6("geaendert", "f >bp.. mc..HA. .", "/opt/jarvis/backend/y.py") is None,
           "nicht signierter Inhalt mit 664: nicht erklaert")
    os.chmod(W / "opt/jarvis/backend/y.py", 0o644)
    pruefe(g6("geaendert", "f >bpu. mc..HA. .", "/opt/jarvis/backend/x.py") is None, "Eigentuemer geaendert: nicht erklaert")
    for modus, text in ((0o666, "fuer alle beschreibbar"), (0o4664, "SUID-Bit"), (0o775, "x-Bit ohne Modus 755 im Stand")):
        os.chmod(X, modus)
        pruefe(g6("geaendert", "f >bp.. mc..HA. .", "/opt/jarvis/backend/x.py") is None, "%s: nicht erklaert" % text)
    os.chmod(X, 0o664)
    LS = W / "opt/jarvis/deploy/lauf.sh"
    os.chmod(LS, 0o775)
    pruefe(g6("geaendert", "f =.p.. mc..HA. .", "/opt/jarvis/deploy/lauf.sh") is not None,
           "ausfuehrbare Datei des Stands (100755) mit 775: erklaert")
    os.chmod(LS, 0o664)
    pruefe(g6("geaendert", "f =.p.. mc..HA. .", "/opt/jarvis/deploy/lauf.sh") is None,
           "ausfuehrbare Datei des Stands ohne x-Bit: nicht erklaert")
    os.chmod(LS, 0o755)
    _echt_grp = sys.modules["grp"]

    class _FremdeMitglieder:
        @staticmethod
        def getgrgid(gid):
            g = _echt_grp.getgrgid(gid)
            return type("G", (), {"gr_mem": ["fremd"], "gr_gid": g.gr_gid, "gr_name": g.gr_name})()
    sys.modules["grp"] = _FremdeMitglieder
    try:
        pruefe(g6("geaendert", "f >bp.. mc..HA. .", "/opt/jarvis/backend/x.py") is None,
               "Gruppe mit weiteren Mitgliedern: 664 nicht erklaert")
    finally:
        sys.modules["grp"] = _echt_grp
    pruefe(g6("geaendert", "f =.p.. .c..... .", "/usr/bin/foo") is None,
           "Rechteaenderung AUSSERHALB von /opt/jarvis: weiter nicht erklaert")
    schreibe("/usr/local/lib/jarvis-broker/backend/x.py", CODE, 0o664)
    pruefe(g6("geaendert", "f >bp.. mc..HA. .", "/usr/local/lib/jarvis-broker/backend/x.py") is None,
           "root-eigene Broker-Kopie mit 664 (signierter Inhalt): nicht erklaert")
    os.chmod(X, 0o644)

    print("[6d] Vom Broker selbst geschriebene Dateien: lueckenlose Kette")
    BC = W / "etc/jarvis/broker.conf"
    reg = W / "var/lib/jarvis-aide/eigene.json"
    if reg.exists():
        reg.unlink()
    schreibe("/etc/jarvis/broker.conf", "A=1\n")
    h0 = ED.sha(BC)
    with ED.schreibt(BC):
        BC.write_text("A=1\nMAIL_RELAY=x\n")
    with ED.schreibt(BC):
        BC.write_text("A=1\nMAIL_RELAY=y\n")
    h2 = ED.sha(BC)
    pruefe(ED.erklaert("/etc/jarvis/broker.conf", h0, h2), "zwei Broker-Schreibungen hintereinander: Kette lueckenlos")
    pruefe(not ED.erklaert("/etc/jarvis/broker.conf", hashlib.sha256(b"fremd").hexdigest(), h2),
           "Kette beginnt nicht beim Stand aus aide.db: nicht erklaert")
    BC.write_text("A=1\nMAIL_RELAY=y\nSSH_NETZE=0.0.0.0/0\n")   # fremder Eingriff, nicht vermerkt
    with ED.schreibt(BC):
        BC.write_text(BC.read_text() + "MAIL_SPRACHE=de\n")       # Broker liest, aendert, schreibt
    h4 = ED.sha(BC)
    pruefe(not ED.erklaert("/etc/jarvis/broker.conf", h0, h4),
           "fremder Eingriff zwischen zwei Broker-Schreibungen: Kette reisst, nicht erklaert")
    e6 = {"art": "geaendert", "attrs": "f >.... mc..H.. .", "pfad": "/etc/jarvis/broker.conf"}
    pruefe(g6(**e6, kk=dict(k6, sha256={"/etc/jarvis/broker.conf": (b64(h0), b64(h2))}))
           == "vom Broker geschrieben (vermerkt)", "ueber einteilen: Pruefsummen aus dem Bericht, Kette lueckenlos")
    pruefe(g6(**e6, kk=dict(k6, sha256={"/etc/jarvis/broker.conf": (b64(h0), b64(h4))})) is None,
           "ueber einteilen: Kette mit fremdem Eingriff: nicht erklaert")
    pruefe(g6(**e6, kk=dict(k6, sha256={})) is None, "ohne Pruefsummen im Bericht: nicht erklaert")
    pruefe(g6("geaendert", "f >.p.. mc..H.. .", "/etc/jarvis/broker.conf",
              dict(k6, sha256={"/etc/jarvis/broker.conf": (b64(h0), b64(h2))})) is None,
           "Rechte geaendert: nicht erklaert, auch mit Kette")
    schreibe("/etc/jarvis/anders.conf", "x\n")
    with ED.schreibt(W / "etc/jarvis/anders.conf"):
        (W / "etc/jarvis/anders.conf").write_text("y\n")
    pruefe("/etc/jarvis/anders.conf" not in ED.lesen(), "Datei ausserhalb der Liste wird nicht vermerkt")
    # Befund Q14: stand() liest vor/nach jeder broker.*-Op certs/server.key im Ordner des
    # Dienstes – eine FIFO liess den Broker haengen, /dev/zero den Speicher volllaufen
    import threading as _th

    def _mit_frist(f, *a):
        erg = []
        t = _th.Thread(target=lambda: erg.append(f(*a)), daemon=True)
        t.start()
        t.join(5)
        return erg[0] if erg else "HAENGT"
    SK = W / "opt/jarvis/certs/server.key"
    SK.parent.mkdir(parents=True, exist_ok=True)
    SK.write_bytes(b"schluessel\n")
    pruefe(_mit_frist(ED.sha, SK) == hashlib.sha256(b"schluessel\n").hexdigest(),
           "Q14 Positivkontrolle: regulaere Datei ergibt ihre Pruefsumme")
    pruefe(_mit_frist(ED.sha, W / "fehlt.key") is None, "Q14: fehlende Datei = None")
    SK.unlink()
    os.mkfifo(SK)
    pruefe(_mit_frist(ED.sha, SK) == ED.UNGEEIGNET, "Q14: FIFO haengt nicht, gilt als ungeeignet")
    pruefe(isinstance(_mit_frist(ED.stand), dict), "Q14: stand() mit FIFO kehrt zurueck")
    pruefe(not ED.vermerken(SK, None, ED.UNGEEIGNET) and "/opt/jarvis/certs/server.key" not in ED.lesen(),
           "Q14: Uebergang zu ungeeignet wird nie vermerkt")
    pruefe(not ED.erklaert("/opt/jarvis/certs/server.key", None, ED.UNGEEIGNET),
           "Q14: ungeeignet ist nie erklaert")
    pruefe(not ED.erklaert_entfernt("/opt/jarvis/certs/server.key"), "Q14: FIFO gilt nicht als entfernt")
    SK.unlink()
    if Path("/dev/zero").is_char_device():
        SK.symlink_to("/dev/zero")
        pruefe(_mit_frist(ED.sha, SK) == ED.UNGEEIGNET, "Q14: Verweis auf /dev/zero wird nicht gelesen")
        SK.unlink()
    ziel = W / "ziel.key"
    ziel.write_bytes(b"anderswo\n")
    SK.symlink_to(ziel)
    pruefe(_mit_frist(ED.sha, SK) == ED.UNGEEIGNET, "Q14: Verweis wird nicht verfolgt")
    SK.unlink()
    with open(SK, "wb") as f_:
        f_.truncate(ED.MAX_GROESSE + 1)
    pruefe(_mit_frist(ED.sha, SK) == ED.UNGEEIGNET, "Q14: zu grosse Datei wird nicht gelesen")
    with open(SK, "wb") as f_:
        f_.truncate(ED.MAX_GROESSE)
    pruefe(_mit_frist(ED.sha, SK) not in (None, ED.UNGEEIGNET, "HAENGT"), "Q14: genau die Grenze wird gelesen")
    SK.unlink()
    ziel.unlink()
    # Die echten Schreibstellen: Policy, Freigabe-Zustand, Meta-Ops des Daemons
    POL = importlib.import_module("backend.broker.policy")
    FRG = importlib.import_module("backend.broker.freigabe")
    if str(POL.POLICY_FILE) != str(W / "etc/jarvis/broker-policy.json") or \
            str(FRG.ZUSTAND) != str(W / "etc/jarvis/broker-freigabe.state"):
        abbruch("Policy/Freigabe nicht auf den Sandkasten umgelenkt (Modul frueher geladen?)")
    POL._atomar_schreiben(POL.POLICY_FILE, {"ops": {"a": {}}})
    p1 = ED.sha(POL.POLICY_FILE)
    POL._atomar_schreiben(POL.POLICY_FILE, {"ops": {"a": {}, "b": {}}})
    pruefe(ED.erklaert("/etc/jarvis/broker-policy.json", None, ED.sha(POL.POLICY_FILE))
           and p1 is not None, "Policy: neu angelegt und geaendert durch den Broker – Kette vermerkt")
    FRG._schreibe_privat(FRG.ZUSTAND, '{"letzter_schritt": 1}')
    pruefe(ED.erklaert("/etc/jarvis/broker-freigabe.state", None, ED.sha(FRG.ZUSTAND)),
           "Freigabe-Zustand: Schreibung des Brokers vermerkt")
    try:
        DMN = importlib.import_module("backend.broker.daemon")
    except Exception as ex:  # noqa: BLE001
        abbruch("Broker-Daemon nicht ladbar: %s" % ex)
    _meta_echt = DMN.meta

    class _Meta:
        @staticmethod
        def behandeln(op, args, peer=""):
            BC.write_text(BC.read_text() + "RDP_ERLAUBT=%s\n" % op)
            return {"ok": True}
    DMN.meta = _Meta
    try:
        vor = ED.sha(BC)
        DMN._meta_mit_vermerk("broker.rdp", {}, peer="")
        nach_meta = ED.sha(BC)
        pruefe(ED.erklaert("/etc/jarvis/broker.conf", vor, nach_meta),
               "Meta-Op (Admin, auch ueber Shell-Skripte): Aenderung an broker.conf vermerkt")
        DMN._meta_mit_vermerk("shell_root", {}, peer="")
        pruefe(not ED.erklaert("/etc/jarvis/broker.conf", nach_meta, ED.sha(BC)),
               "KEINE Meta-Op (z. B. shell_root): Aenderung wird NICHT vermerkt")
    finally:
        DMN.meta = _meta_echt

    print("[6e] Konten")
    PW0 = "root:x:0:0:root:/root:/bin/bash\njarvis:x:1001:1001::/home/jarvis:/bin/bash\n"
    GR0 = "root:x:0:\nsudo:x:27:admin\njarvis:x:1001:\n"
    SH0 = "root:$y$geheim:20000:0:99999:7:::\njarvis:!:20000:0:99999:7:::\n"
    GS0 = "root:*::\nsudo:*::admin\njarvis:!::\n"
    for d, inh in (("passwd", PW0), ("group", GR0), ("shadow", SH0), ("gshadow", GS0)):
        schreibe("/etc/" + d, inh)
    konten0 = A.konten_lesen()
    if not konten0 or "root" not in konten0.get("passwd", {}):
        abbruch("Positivkontrolle: Kontenstand nicht lesbar")
    pruefe(konten0["shadow"]["root"][0][0] != "$y$geheim" and "geheim" not in json.dumps(konten0),
           "Kennwortfelder stehen nur als Pruefsumme im Kontenstand")
    kk6 = dict(k6, dpkg_seit_basis=True, basis={"zeit": START, "versionen": {}, "pfade": {}, "konten": konten0})

    def konten(pw=PW0, gr=GR0, sh=SH0, gs=GS0):
        for d, inh in (("passwd", pw), ("group", gr), ("shadow", sh), ("gshadow", gs)):
            schreibe("/etc/" + d, inh)

    PF = "postfix:x:114:118::/var/spool/postfix:/usr/sbin/nologin\n"
    konten(PW0 + PF, GR0 + "postfix:x:118:\npostdrop:x:119:\n", SH0 + "postfix:!:20416::::::\n",
           GS0 + "postfix:!::\npostdrop:!::\n")
    alle = [g6("geaendert", "f >.... mci.H.. .", "/etc/" + d, kk6) for d in ("passwd", "group", "shadow", "gshadow")]
    pruefe(all(alle), "postfix/postdrop wie auf ECHT hinzugekommen: alle vier Dateien erklaert (%s)" % alle)
    schreibe("/etc/passwd-", PW0)
    pruefe(g6("geaendert", "f >.... mc..H.. .", "/etc/passwd-", kk6) is not None,
           "Sicherung passwd- (Zwischenstand): erklaert")
    pruefe(g6("geaendert", "f >.... mci.H.. .", "/etc/passwd", dict(kk6, dpkg_seit_basis=False)) is None,
           "ohne dpkg-Lauf seit dem Stand: nicht erklaert")
    pruefe(g6("geaendert", "f >.... mci.H.. .", "/etc/passwd",
              dict(kk6, basis=dict(kk6["basis"], konten=None))) is None, "ohne Kontenstand in der Basis: nicht erklaert")
    for pw, text in ((PW0 + "boese:x:0:0::/root:/usr/sbin/nologin\n", "neues Konto mit UID 0"),
                     (PW0 + "boese:x:115:115::/:/bin/bash\n", "neues Systemkonto mit Anmeldeshell"),
                     (PW0 + "mensch:x:1002:1002::/home/m:/usr/sbin/nologin\n", "neues Konto mit UID >= 1000"),
                     (PW0.replace("/root:/bin/bash", "/root:/bin/sh"), "bestehendes Konto geaendert"),
                     ("jarvis:x:1001:1001::/home/jarvis:/bin/bash\n", "bestehendes Konto entfernt")):
        konten(pw=pw)
        pruefe(g6("geaendert", "f >.... mci.H.. .", "/etc/passwd", kk6) is None, "%s: nicht erklaert" % text)
    konten(PW0 + PF, GR0.replace("sudo:x:27:admin", "sudo:x:27:admin,postfix"))
    pruefe(g6("geaendert", "f >.... mci.H.. .", "/etc/group", kk6) is None,
           "neues Konto in eine BESTEHENDE Gruppe (sudo) aufgenommen: nicht erklaert")
    konten(PW0 + PF, GR0 + "boese:x:120:jarvis\n")
    pruefe(g6("geaendert", "f >.... mci.H.. .", "/etc/group", kk6) is None,
           "neue Gruppe mit einem BESTEHENDEN Konto als Mitglied: nicht erklaert")
    konten(PW0 + PF, GR0 + "boese:x:0:\n")
    pruefe(g6("geaendert", "f >.... mci.H.. .", "/etc/group", kk6) is None, "neue Gruppe mit GID 0: nicht erklaert")
    konten(PW0 + PF, sh=SH0 + "postfix:$y$kennwort:20416::::::\n")
    pruefe(g6("geaendert", "f >.... mci.H.. .", "/etc/shadow", kk6) is None,
           "neues Konto MIT Kennwort (nicht gesperrt): nicht erklaert")
    konten(PW0 + PF, sh=SH0.replace("jarvis:!:", "jarvis:$y$neu:") + "postfix:!:20416::::::\n")
    pruefe(g6("geaendert", "f >.... mci.H.. .", "/etc/shadow", kk6) is None,
           "Kennwort eines bestehenden Kontos geaendert: nicht erklaert")
    konten(PW0 + PF, gs=GS0 + "postdrop:$y$x::\n")
    pruefe(g6("geaendert", "f >.... mci.H.. .", "/etc/gshadow", kk6) is None,
           "neue Gruppe mit Gruppenkennwort: nicht erklaert")
    konten()
    # Der Kontenstand wird mit dem Abgleich festgehalten und mit der Uebernahme Basis
    schreibe("/var/lib/aide/aide.db", b"ALTER STAND", 0o600)
    setze_bericht([("neu", "f++++++++++++++++++", "/usr/bin/bar")])
    neuer_stand(b"NEUER STAND 6")
    z6 = A.abgleichen()
    A._zustand_schreiben(z6)
    pruefe((A._konten_kandidat_lesen() or {}).get("passwd", {}).get("root") is not None,
           "Abgleich haelt den Kontenstand zur Pruefung fest")
    konten(PW0 + PF)   # nach der Pruefung angelegt: gehoert NICHT in die Basis
    A.uebernehmen(z6["kennung"], "pruefer")
    with gzip.open(W / "var/lib/jarvis-aide/basis.json.gz", "rt") as f:
        basis6 = json.load(f)
    pruefe("root" in (basis6.get("konten") or {}).get("passwd", {})
           and "postfix" not in (basis6.get("konten") or {}).get("passwd", {}),
           "Uebernahme schreibt den Kontenstand ZUR PRUEFUNG in die Basis (nicht den spaeteren)")
    konten()

    print("[6f] Rotation, Arbeitsordner, wireplumber, dynamicmaps, entfernte Paketdateien")
    pruefe(g6("geaendert", "f <b... mci.H.. .", "/var/log/boot.log.2") is not None
           and g6("geaendert", "f >b... mc..H.. .", "/var/log/aide/aide.log.0") is not None
           and g6("geaendert", "f =.... mci.H.. .", "/var/log/vmware-vmsvc-root.1.log") is not None,
           "rotierte/neu geschriebene Protokolle ohne Debian-Regel: erklaert")
    pruefe(g6("geaendert", "f >b... mc..H.. .", "/var/log/auth.log") is None,
           "anderes Protokoll (nicht in der Liste): nicht erklaert")
    pruefe(g6("geaendert", "f >bp.. mc..H.. .", "/var/log/boot.log") is None, "Protokoll mit geaenderten Rechten: nicht erklaert")
    schreibe("/var/log/mail.log.1", "x\n", 0o640)
    pruefe(g6("neu", "f++++++++++++++++++", "/var/log/mail.log.1") == "Protokollrotation (neue Fassung)",
           "neue rotierte Fassung: erklaert")
    schreibe("/var/log/mail.log.2", "x\n", 0o750)
    pruefe(g6("neu", "f++++++++++++++++++", "/var/log/mail.log.2") is None, "neue 'Fassung' mit x-Bit: nicht erklaert")
    schreibe("/var/log/boese.sh", "x\n", 0o640)
    pruefe(g6("neu", "f++++++++++++++++++", "/var/log/boese.sh") is None, "neue Datei ohne Rotationsnamen: nicht erklaert")
    pruefe(g6("entfernt", "f------------------", "/var/log/aide/aide.log.5.gz") is not None,
           "aelteste Fassung entfernt: erklaert")
    # Wochenrotation per logrotate (ECHT 29.11.2026: sudo.log + Broker-Audit = 9 Funde)
    def lr_status(zeilen, modus=0o644):
        schreibe("/var/lib/logrotate/status", "logrotate state -- version 2\n" + "".join(zeilen), modus)

    def lr_zeit(t):
        return time.strftime("%Y-%-m-%-d-%-H:%M:%S", time.localtime(t))

    AU = "/var/log/jarvis-broker-audit.jsonl"
    for f in (AU, AU + ".1", AU + ".2.gz", "/var/log/sudo.log", "/var/log/andere.log"):
        schreibe(f, "x\n", 0o600)
    lr_status(['"%s" %s\n' % (AU, lr_zeit(JETZT - 3600)), '"/var/log/sudo.log" %s\n' % lr_zeit(JETZT - 3600),
               '"/var/log/andere.log" %s\n' % lr_zeit(JETZT - 3 * 86400)])
    klr = dict(k6, logrotate=A.logrotate_laden())
    pruefe(klr["logrotate"].get(AU) and len(klr["logrotate"]) == 3,
           "Positivkontrolle: logrotate-Status gelesen (%d Protokolle)" % len(klr["logrotate"]))
    ok_lr = [g6("geaendert", a, f, klr) or "" for a, f in (("f < ...    . .. .", AU), ("f <b... mci.H.. .", AU + ".1"),
                                                          ("f >b... mci.H.. .", AU + ".2.gz"), ("f < ...    . .. .", "/var/log/sudo.log"))]
    pruefe(all(x.startswith("Protokollrotation (logrotate") for x in ok_lr),
           "nach dem Pruefstand gedreht: aktuelle Datei und Fassungen erklaert (%s)" % ok_lr)
    pruefe(g6("geaendert", "f <b... mci.H.. .", "/var/log/andere.log", klr) is None,
           "VOR dem Pruefstand gedreht: nicht erklaert")
    pruefe(g6("geaendert", "f <b... mci.H.. .", AU + ".1", dict(klr, basis_zeit=None)) is None,
           "ohne Pruefstand-Zeit: nicht erklaert")
    pruefe(g6("geaendert", "f <bp.. mci.H.. .", AU + ".1", klr) is None, "gedreht, aber Rechte geaendert: nicht erklaert")
    schreibe(AU + ".x", "x\n", 0o600)
    schreibe(AU + "-boese", "x\n", 0o600)
    pruefe(g6("geaendert", "f <b... mci.H.. .", AU + ".x", klr) is None
           and g6("geaendert", "f <b... mci.H.. .", AU + "-boese", klr) is None,
           "fremder Name neben dem Protokoll: nicht erklaert")
    schreibe(AU + ".2.gz", "x\n", 0o700)
    pruefe(g6("geaendert", "f >b... mci.H.. .", AU + ".2.gz", klr) is None, "Fassung mit x-Bit: nicht erklaert")
    schreibe(AU + ".2.gz", "x\n", 0o666)
    pruefe(g6("geaendert", "f >b... mci.H.. .", AU + ".2.gz", klr) is None, "fuer alle beschreibbare Fassung: nicht erklaert")
    lr_status(['"%s" %s\n' % (AU, lr_zeit(JETZT - 3600))], 0o666)
    pruefe(A.logrotate_laden() == {}, "fremd beschreibbarer logrotate-Status: ignoriert")
    os.unlink(W / "var/lib/logrotate/status")
    pruefe(A.logrotate_laden() == {}, "ohne logrotate-Status: nichts erklaert")

    # Info-Dokumente im Portal (ECHT 01.12.2026: Benutzerhandbuch.20261130.pdf, vom
    # Betreiber hochgeladen). Beleg ist das Ereignis jarvis-security aus jarvis.service.
    INFO = "/opt/jarvis/frontend_info_files"
    BZ = k6["basis_zeit"]
    T_UP = JETZT - 3600

    def info_ereignis(name, ts=T_UP, unit="jarvis.service", kennung="jarvis-security", uid=None,
                      art="admin_aenderung", ergebnis="200", methode="POST", pfad="/api/info_files",
                      vorgang=None):
        msg = {"ts": int(ts), "art": art, "benutzer": "admin", "ergebnis": ergebnis,
               "details": {"aktion": "Legt ein Info-Dokument ab", "methode": methode, "pfad": pfad,
                           "vorgang": vorgang if vorgang is not None else "portal/infodokument_hochgeladen: " + name}}
        return {"_SYSTEMD_UNIT": unit, "SYSLOG_IDENTIFIER": kennung,
                "_UID": str(os.getuid() if uid is None else uid), "MESSAGE": json.dumps(msg)}

    def journal_attrappe(eintraege):
        zeilen = "".join(json.dumps(e) + "\n" for e in eintraege)
        schreibe("/usr/bin/journalctl", "#!/bin/sh\ncat <<'ENDE'\n" + zeilen + "ENDE\n", 0o755)

    journal_attrappe([
        info_ereignis("Handbuch.pdf"),
        info_ereignis("fremde_einheit.pdf", unit="nicht-jarvis.service"),
        info_ereignis("fremde_kennung.pdf", kennung="jarvis-securityx"),
        info_ereignis("fremde_uid.pdf", uid=os.getuid() + 1),
        info_ereignis("abgewiesen.pdf", ergebnis="403"),
        info_ereignis("geloescht.pdf", methode="DELETE"),
        info_ereignis("anderer_pfad.pdf", pfad="/api/admin/x"),
        info_ereignis("anderer_vorgang.pdf", vorgang="portal/infodokument_geloescht: anderer_vorgang.pdf"),
        info_ereignis("andere_art.pdf", art="admin_erhoehung"),
        info_ereignis("vor_basis.pdf", ts=BZ - 60),
    ])
    iu = A.infodokumente_laden(BZ)
    if "Handbuch.pdf" not in iu:
        abbruch("Positivkontrolle: Hochlade-Ereignis aus dem Journal nicht gelesen (%r)" % iu)
    pruefe(True, "Positivkontrolle: Hochlade-Ereignis aus dem Journal gelesen")
    for name, warum in (("fremde_einheit.pdf", "aus einer anderen Einheit"),
                        ("fremde_kennung.pdf", "mit anderer Kennung"),
                        ("fremde_uid.pdf", "von einer anderen UID"),
                        ("abgewiesen.pdf", "mit Ergebnis 403"),
                        ("geloescht.pdf", "per DELETE"),
                        ("anderer_pfad.pdf", "an einem anderen Endpunkt"),
                        ("andere_art.pdf", "anderer Ereignisart"),
                        ("vor_basis.pdf", "VOR dem Pruefstand")):
        pruefe(name not in iu, "Ereignis %s: kein Beleg" % warum)
    pruefe(not any("vorgang" in n for n in iu), "Ereignis zum Loeschen: kein Beleg fuer ein Hochladen (%s)" % sorted(iu))
    pruefe("Handbuch.pdf" in (A.kontext_laden(BZ).get("info_uploads") or {}), "Abgleich laedt die Belege in seinen Kontext")
    pruefe(A.infodokumente_laden(None) == {}, "ohne Pruefstand-Zeit: kein Beleg")
    os.unlink(W / "usr/bin/journalctl")
    pruefe(A.infodokumente_laden(BZ) == {}, "ohne lesbares Journal: kein Beleg")

    def info_datei(name, modus=0o644, mtime=T_UP - 5):
        p = schreibe(INFO + "/" + name, "%PDF-1.5\n", modus)
        os.utime(p, (mtime, mtime))
        return INFO + "/" + name

    ki = dict(k6, info_uploads={"Handbuch.pdf": [T_UP], "spaet.pdf": [T_UP], "frueh.pdf": [T_UP],
                                "x.pdf": [T_UP], "offen.pdf": [T_UP], "verweis.pdf": [T_UP],
                                ".upload-1": [T_UP], "unter/a.pdf": [T_UP], "fremd.pdf": [T_UP],
                                "zukunft.pdf": [JETZT + 7200]})
    hb = info_datei("Handbuch.pdf")
    pruefe((g6("neu", "f++++++++++++++++++", hb, ki) or "").startswith("Info-Dokument im Portal hochgeladen"),
           "neu hochgeladenes Info-Dokument mit Beleg: erklaert")
    pruefe((g6("geaendert", "f >b... mci.H.. .", hb, ki) or "").startswith("Info-Dokument im Portal hochgeladen"),
           "ersetztes Info-Dokument mit Beleg: erklaert")
    pruefe(g6("neu", "f++++++++++++++++++", hb, dict(ki, info_uploads={})) is None,
           "Info-Dokument OHNE Beleg (scp/Shell): nicht erklaert")
    pruefe(g6("neu", "f++++++++++++++++++", info_datei("spaet.pdf", mtime=T_UP + 600), ki) is None,
           "Datei NACH dem Ereignis geaendert: nicht erklaert")
    pruefe(g6("neu", "f++++++++++++++++++", info_datei("frueh.pdf", mtime=T_UP - 3600), ki) is None,
           "Datei lange VOR dem Ereignis: nicht erklaert")
    pruefe(g6("neu", "f++++++++++++++++++", info_datei("zukunft.pdf", mtime=JETZT + 7195), ki) is None,
           "Beleg mit Zeit in der Zukunft: nicht erklaert")
    pruefe(g6("neu", "f++++++++++++++++++", info_datei("x.pdf", 0o755), ki) is None, "Info-Dokument mit x-Bit: nicht erklaert")
    pruefe(g6("neu", "f++++++++++++++++++", info_datei("offen.pdf", 0o666), ki) is None,
           "fuer alle beschreibbares Info-Dokument: nicht erklaert")
    pruefe(g6("neu", "f++++++++++++++++++", info_datei(".upload-1"), ki) is None, "versteckte Zwischendatei: nicht erklaert")
    pruefe(g6("neu", "f++++++++++++++++++", info_datei("unter/a.pdf"), ki) is None, "Datei in einem Unterordner: nicht erklaert")
    schreibe("/opt/jarvis/frontend_info_filesX/fremd.pdf", "x\n")
    os.utime(W / "opt/jarvis/frontend_info_filesX/fremd.pdf", (T_UP - 5, T_UP - 5))
    pruefe(g6("neu", "f++++++++++++++++++", "/opt/jarvis/frontend_info_filesX/fremd.pdf", ki) is None,
           "Nachbarordner mit aehnlichem Namen: nicht erklaert")
    os.symlink(W / "opt/jarvis/frontend_info_filesX/fremd.pdf", W / "opt/jarvis/frontend_info_files/verweis.pdf")
    pruefe(g6("neu", "f++++++++++++++++++", INFO + "/verweis.pdf", ki) is None, "Verweis statt Datei: nicht erklaert")
    _dienst_echt = A._dienst_benutzer
    A._dienst_benutzer = lambda uid: False
    try:
        pruefe(g6("neu", "f++++++++++++++++++", hb, ki) is None, "Info-Dokument eines anderen Eigentuemers: nicht erklaert")
    finally:
        A._dienst_benutzer = _dienst_echt

    # Veeam Agent schreibt bei jedem Dienststart die root-crontab neu (ECHT 10.12. und
    # 12.12.2026, nur Debians Vorlage, neue Kopfzeile "installed on"). Beleg: crontab-Zeilen
    # aus veeamservice.service im Journal; erklaert nur ohne einen einzigen Auftrag.
    print("[6v] Veeam schreibt die root-crontab beim Dienststart neu")
    CT = "/var/spool/cron/crontabs/root"
    T_VE = JETZT - 1800
    VORLAGE = ("# DO NOT EDIT THIS FILE - edit the master and reinstall.\n"
               "# (- installed on Sat Dec 12 13:45:13 2026)\n"
               "# Edit this file to introduce tasks to be run by cron.\n#\n"
               "# 0 5 * * 1 tar -zcf /var/backups/home.tgz /home/\n\n"
               "# m h  dom mon dow   command\n")

    def ve_zeile(ts=T_VE, unit="veeamservice.service", kennung="crontab", comm="crontab", uid=None,
                 msg="(root) END EDIT (root)"):
        z = {"SYSLOG_IDENTIFIER": kennung, "_COMM": comm, "_UID": str(os.getuid() if uid is None else uid),
             "MESSAGE": msg, "__REALTIME_TIMESTAMP": str(int(ts * 1e6))}
        if unit is not None:
            z["_SYSTEMD_UNIT"] = unit
        return z

    # Die Attrappe gibt ALLES aus, gleich welcher Filter: die Auswahl muss der Code treffen
    journal_attrappe([
        ve_zeile(),
        ve_zeile(ts=T_VE + 100, unit="cron.service"),
        ve_zeile(ts=T_VE + 200, unit=None, msg="(root) REPLACE (root)"),
        ve_zeile(ts=T_VE + 300, kennung="crontabx"),
        ve_zeile(ts=T_VE + 400, comm="sh"),
        ve_zeile(ts=T_VE + 500, uid=os.getuid() + 1),
        ve_zeile(ts=T_VE + 600, msg="(root) LIST (root)"),
        ve_zeile(ts=T_VE + 700, msg="(admin) END EDIT (admin)"),
        ve_zeile(ts=BZ - 60),
    ])
    vb = A.veeam_crontab_laden(BZ)
    if not any(abs(t_ - T_VE) < 1 for t_ in vb):
        abbruch("Positivkontrolle: crontab-Zeile aus veeamservice.service nicht gelesen (%r)" % vb)
    pruefe(True, "Positivkontrolle: crontab-Zeile aus veeamservice.service gelesen")
    for versatz, warum in ((100, "aus einer anderen Einheit"), (200, "ohne Einheit (REPLACE)"),
                           (300, "mit anderer Kennung"), (400, "von einem anderen Programm"),
                           (500, "von einer anderen UID"), (600, "mit anderer Meldung (LIST)"),
                           (700, "fuer ein anderes Konto")):
        pruefe(not any(abs(t_ - (T_VE + versatz)) < 1 for t_ in vb), "crontab-Zeile %s: kein Beleg" % warum)
    pruefe(not any(t_ < BZ for t_ in vb), "crontab-Zeile VOR dem Pruefstand: kein Beleg")
    pruefe(any(abs(t_ - T_VE) < 1 for t_ in A.kontext_laden(BZ).get("veeam_crontab") or ()),
           "Abgleich laedt die Belege in seinen Kontext")
    pruefe(A.veeam_crontab_laden(None) == [], "ohne Pruefstand-Zeit: kein Beleg")
    os.unlink(W / "usr/bin/journalctl")
    pruefe(A.veeam_crontab_laden(BZ) == [], "ohne lesbares Journal: kein Beleg")

    def crontab(inhalt=VORLAGE, modus=0o600, mtime=T_VE - 0.01, pfad=CT):
        p_ = schreibe(pfad, inhalt, modus)
        os.utime(p_, (mtime, mtime))
        return pfad

    kv = dict(k6, veeam_crontab=[T_VE])
    VE_ATTR = "f =.... mci.H.. ."
    pruefe((g6("geaendert", VE_ATTR, crontab(), kv) or "").startswith("Veeam-Dienststart"),
           "neu geschriebene root-crontab ohne Auftrag, mit Beleg: erklaert")
    pruefe((g6("neu", "f++++++++++++++++++", crontab(), kv) or "").startswith("Veeam-Dienststart"),
           "erstmals angelegte root-crontab ohne Auftrag, mit Beleg: erklaert")
    pruefe(g6("geaendert", VE_ATTR, crontab(), dict(k6, veeam_crontab=[])) is None,
           "root-crontab OHNE Beleg (Hand, anderer Dienst): nicht erklaert")
    for zeile, warum in (("* * * * * /tmp/x\n", "Auftrag"), ("@reboot /tmp/x\n", "@reboot-Auftrag"),
                         ("MAILTO=a@beispiel.de\n", "Umgebungszeile"), ("   0 5 * * * id  # x\n", "eingerueckter Auftrag")):
        pruefe(g6("geaendert", VE_ATTR, crontab(VORLAGE + zeile), kv) is None,
               "root-crontab mit %s: nicht erklaert" % warum)
    pruefe(g6("geaendert", VE_ATTR, crontab(mtime=T_VE + 60), kv) is None, "Datei NACH dem Beleg geaendert: nicht erklaert")
    pruefe(g6("geaendert", VE_ATTR, crontab(mtime=T_VE - 60), kv) is None, "Datei lange VOR dem Beleg: nicht erklaert")
    pruefe(g6("geaendert", VE_ATTR, crontab(mtime=JETZT + 7200), dict(k6, veeam_crontab=[JETZT + 7200])) is None,
           "Beleg mit Zeit in der Zukunft: nicht erklaert")
    for modus in (0o644, 0o640, 0o700, 0o4600):
        pruefe(g6("geaendert", VE_ATTR, crontab(modus=modus), kv) is None,
               "root-crontab mit Rechten %o: nicht erklaert" % modus)
    pruefe(g6("geaendert", "f =.... p.ci.H.. .", crontab(), kv) is None, "AIDE meldet geaenderte Rechte: nicht erklaert")
    pruefe(g6("geaendert", "f =.... .gci.H.. .", crontab(), kv) is None, "AIDE meldet geaenderte Gruppe: nicht erklaert")
    pruefe(g6("geaendert", VE_ATTR, crontab(pfad="/var/spool/cron/crontabs/admin"), kv) is None,
           "crontab eines anderen Kontos: nicht erklaert")
    pruefe(g6("geaendert", VE_ATTR, crontab(VORLAGE * 2000), kv) is None, "uebergrosse Datei: nicht erklaert")
    crontab()
    (W / CT.lstrip("/")).unlink()
    os.symlink(W / "var/spool/cron/crontabs/admin", W / CT.lstrip("/"))
    pruefe(g6("geaendert", VE_ATTR, CT, kv) is None, "Verweis statt Datei: nicht erklaert")
    (W / CT.lstrip("/")).unlink()
    for name, ersatz in (("_root_konto", lambda uid: False), ("_crontab_gruppe", lambda gid: False)):
        echt_ = getattr(A, name)
        setattr(A, name, ersatz)
        try:
            pruefe(g6("geaendert", VE_ATTR, crontab(), kv) is None,
                   "root-crontab mit %s: nicht erklaert" % ("falschem Eigentuemer" if "konto" in name else "falscher Gruppe"))
        finally:
            setattr(A, name, echt_)
    (W / CT.lstrip("/")).unlink()

    (W / "var/lib/aide/dailyaidecheck.old.oSYHT2jW94/dailyaidecheck").mkdir(parents=True)
    pruefe(g6("neu", "d++++++++++++++++++", "/var/lib/aide/dailyaidecheck.old.oSYHT2jW94/dailyaidecheck")
           == "Arbeitsordner der AIDE-Pruefung", "umbenannter Arbeitsordner von dailyaidecheck: erklaert")
    _aide_echt = A._aide_benutzer
    A._aide_benutzer = lambda uid: False
    try:
        pruefe(g6("neu", "d++++++++++++++++++", "/var/lib/aide/dailyaidecheck.old.oSYHT2jW94/dailyaidecheck") is None,
               "Arbeitsordner, der nicht _aide gehoert: nicht erklaert")
    finally:
        A._aide_benutzer = _aide_echt
    (W / "var/lib/aide/boese").mkdir()
    pruefe(g6("neu", "d++++++++++++++++++", "/var/lib/aide/boese") is None, "anderer Ordner unter /var/lib/aide: nicht erklaert")
    pruefe(g6("geaendert", "f =.... mc..H.. .", "/home/admin/.local/state/wireplumber/stream-properties") is not None
           and g6("geaendert", "f =.... mc..H.. .", "/home/admin/.bashrc") is None,
           "wireplumber-Zustand erklaert, andere Datei im Home nicht")
    kpf = dict(k6, dpkg_seit_basis=True, basis=None, pakete_seit={"postfix"})
    schreibe("/etc/postfix/dynamicmaps.cf", "# dict-type\tso-name (pathname)\tdict-function\tmkmap-function\n")
    pruefe(g6("neu", "f++++++++++++++++++", "/etc/postfix/dynamicmaps.cf", kpf) is not None,
           "dynamicmaps.cf nur mit Kopfzeile nach Installation von postfix: erklaert")
    pruefe(g6("neu", "f++++++++++++++++++", "/etc/postfix/dynamicmaps.cf", dict(kpf, pakete_seit=set())) is None,
           "dynamicmaps.cf ohne Installation von postfix: nicht erklaert")
    schreibe("/etc/postfix/dynamicmaps.cf", "# kopf\npcre\t/tmp/boese.so\tdict_pcre_open\n")
    pruefe(g6("neu", "f++++++++++++++++++", "/etc/postfix/dynamicmaps.cf", kpf) is None,
           "dynamicmaps.cf mit einer Bibliothek: nicht erklaert")
    with open(W / "var/lib/dpkg/info/foo.list", "a") as f:
        f.write("/usr/share/doc/foo\n/usr/share/doc/foo/changelog.Debian.gz\n/usr/share/doc\n")
    schreibe("/var/lib/dpkg/info/zwei.list", "/usr/share/doc\n")
    kd = A.kontext_laden(JETZT - 86400)
    kd = dict(kd, basis=None, pakete_seit={"foo"})
    pruefe((g6("entfernt", "f------------------", "/usr/share/doc/foo/changelog.Debian.amd64.gz", kd) or "")
           .startswith("entfernt mit Update von foo"), "ohne Basis: Datei im Verzeichnis eines aktualisierten Pakets erklaert")
    pruefe(g6("entfernt", "f------------------", "/usr/share/doc/foo/changelog.Debian.amd64.gz", dict(kd, pakete_seit=set()))
           is None, "Paket seit dem Stand nicht angefasst: nicht erklaert")
    pruefe(g6("entfernt", "f------------------", "/usr/share/doc/weg.gz", dict(kd, pakete_seit={"foo", "zwei"})) is None,
           "Verzeichnis gehoert mehreren Paketen: nicht erklaert")

    # ── 7. Mail von DEV (26.11.2026, 258 nicht erklaert) ─────────────────────
    print("[7a] Rechte in der signierten Broker-Quelle")
    QL = "/var/lib/jarvis-broker/quelle"
    k7 = A.kontext_laden(JETZT - 86400)
    if "deploy/lauf.sh" not in A._AUSFUEHRBAR or "backend/x.py" in A._AUSFUEHRBAR:
        abbruch("Positivkontrolle: Modus 100755 aus dem signierten Stand nicht gelesen – 7a waere trivial")

    def g7(art, attrs, pfad, kk=None):
        return A.einteilen({"art": art, "attrs": attrs, "pfad": pfad}, kk or k7)

    QS, QX = quelle / "deploy" / "lauf.sh", quelle / "backend" / "x.py"
    os.chmod(QS, 0o755)
    os.chmod(QX, 0o644)
    pruefe((g7("geaendert", "f =.p.. mci..A. .", QL + "/deploy/lauf.sh") or "").startswith("Jarvis-Stand (signierte Quelle"),
           "Skript der Quelle 644 -> 755 wie im signierten Stand (100755): erklaert")
    pruefe(g7("geaendert", "f >.p.. mci.HA. .", QL + "/backend/x.py") is not None,
           "Datei der Quelle mit 644 wie im Stand: erklaert")
    for modus, text in ((0o775, "775 (keine umask-002-Toleranz in der root-eigenen Quelle)"),
                        (0o644, "Skript ohne x-Bit, obwohl 100755 im Stand"), (0o4755, "SUID-Bit")):
        os.chmod(QS, modus)
        pruefe(g7("geaendert", "f =.p.. mci..A. .", QL + "/deploy/lauf.sh") is None, "Quelle mit %s: nicht erklaert" % text)
    os.chmod(QS, 0o755)
    os.chmod(QX, 0o755)
    pruefe(g7("geaendert", "f =.p.. mci..A. .", QL + "/backend/x.py") is None,
           "Datei der Quelle mit x-Bit, im Stand 100644: nicht erklaert")
    os.chmod(QX, 0o644)
    QX.write_text(CODE + "# untergeschoben\n")
    pruefe(g7("geaendert", "f >.p.. mci.HA. .", QL + "/backend/x.py") is None,
           "Quelle mit anderem Inhalt als der signierte Stand: nicht erklaert")
    QX.write_text(CODE)
    os.chmod(QX, 0o644)
    _rk = A._root_konto
    A._root_konto = lambda uid: False
    try:
        pruefe(g7("geaendert", "f =.p.. mci..A. .", QL + "/deploy/lauf.sh") is None,
               "Datei der Quelle gehoert nicht root: nicht erklaert")
    finally:
        A._root_konto = _rk
    pruefe(g7("geaendert", "f =.pu. mci..A. .", QL + "/deploy/lauf.sh") is None,
           "Eigentuemer der Quelle geaendert: nicht erklaert")

    print("[7b] Debian-Sicherungen, dev_reset, Protokolle")
    for pfad in ("/var/backups/dpkg.status.0", "/var/backups/dpkg.status.1.gz", "/var/backups/alternatives.tar.0",
                 "/var/backups/apt.extended_states.2.gz", "/root/dev-abweichungen-20261125-073844-4056.tgz"):
        schreibe(pfad, "x\n", 0o644)
    pruefe(g7("geaendert", "f >b... mci.H.. .", "/var/backups/dpkg.status.0") is not None
           and g7("neu", "f++++++++++++++++++", "/var/backups/dpkg.status.1.gz") is not None
           and g7("geaendert", "f >b... mci.H.. .", "/var/backups/alternatives.tar.0") is not None
           and g7("geaendert", "f >b... mci.H.. .", "/var/backups/apt.extended_states.2.gz") is not None,
           "naechtliche Rotation von dpkg-db-backup: erklaert")
    pruefe(g7("entfernt", "f------------------", "/var/backups/dpkg.status.6.gz") is not None,
           "aelteste Sicherung der Paketdatenbank entfernt: erklaert")
    pruefe(g7("geaendert", "f =.p.. mci.... .", "/var/backups/dpkg.status.0") is None,
           "Sicherung mit geaenderten Rechten: nicht erklaert")
    os.chmod(W / "var/backups/dpkg.status.0", 0o755)
    pruefe(g7("geaendert", "f >b... mci.H.. .", "/var/backups/dpkg.status.0") is None, "Sicherung mit x-Bit: nicht erklaert")
    os.chmod(W / "var/backups/dpkg.status.0", 0o666)
    pruefe(g7("geaendert", "f >b... mci.H.. .", "/var/backups/dpkg.status.0") is None,
           "Sicherung fuer alle beschreibbar: nicht erklaert")
    os.chmod(W / "var/backups/dpkg.status.0", 0o644)
    _rk = A._root_konto
    A._root_konto = lambda uid: False
    try:
        pruefe(g7("geaendert", "f >b... mci.H.. .", "/var/backups/dpkg.status.0") is None
               and g7("neu", "f++++++++++++++++++", "/root/dev-abweichungen-20261125-073844-4056.tgz") is None,
               "Sicherung, die nicht root gehoert: nicht erklaert")
    finally:
        A._root_konto = _rk
    schreibe("/var/backups/passwd.bak", "x\n", 0o600)
    pruefe(g7("geaendert", "f >b... mci.H.. .", "/var/backups/passwd.bak") is None,
           "andere Datei unter /var/backups: nicht erklaert")
    pruefe(g7("neu", "f++++++++++++++++++", "/root/dev-abweichungen-20261125-073844-4056.tgz") is not None
           and g7("entfernt", "f------------------", "/root/dev-abweichungen-20261124-104814-529912.tgz") is not None,
           "Sicherung von dev_reset: erklaert")
    # Seit 2026-11-30 eigener Ordner (deploy/dev_reset.sh, ABLAGE)
    schreibe("/root/jarvis-dev-reset/abweichungen-20261130-071434-348690.tgz", "x\n", 0o600)
    schreibe("/root/jarvis-dev-reset/vor-wiederherstellen-20261130-071434-348690.tgz", "x\n", 0o600)
    schreibe("/root/jarvis-dev-reset/fremd.tgz", "x\n", 0o600)
    os.chmod(W / "root/jarvis-dev-reset", 0o700)
    pruefe(g7("neu", "f++++++++++++++++++", "/root/jarvis-dev-reset/abweichungen-20261130-071434-348690.tgz") is not None
           and g7("neu", "f++++++++++++++++++", "/root/jarvis-dev-reset/vor-wiederherstellen-20261130-071434-348690.tgz") is not None
           and g7("entfernt", "f------------------", "/root/jarvis-dev-reset/abweichungen-20261029-095609-78615.tgz") is not None,
           "Sicherung von dev_reset im eigenen Ordner: erklaert (neu und entfernt)")
    pruefe(g7("neu", "f++++++++++++++++++", "/root/jarvis-dev-reset/fremd.tgz") is None,
           "fremde Datei im Ordner von dev_reset: nicht erklaert")
    pruefe(g7("neu", "d++++++++++++++++++", "/root/jarvis-dev-reset") is not None,
           "Ordner von dev_reset (root, 0700): erklaert")
    os.chmod(W / "root/jarvis-dev-reset", 0o755)
    pruefe(g7("neu", "d++++++++++++++++++", "/root/jarvis-dev-reset") is None,
           "Ordner von dev_reset mit 0755: nicht erklaert")
    # Feste Kopie des DEV-Resets (DEV 01.12.2026: "geaendert, gehoert keinem Paket")
    DRK, DRA = "/usr/local/sbin/jarvis-dev-reset", "f >b... mci.H.. ."
    schreibe(DRK, DEVRESET, 0o755)
    pruefe("deploy/dev_reset.sh" in A._AUSFUEHRBAR and k7["baum"].get("deploy/dev_reset.sh"),
           "Positivkontrolle: dev_reset.sh steht ausfuehrbar im signierten Stand")
    if not k7["baum"].get("deploy/dev_reset.sh"):
        abbruch("dev_reset.sh fehlt im signierten Stand – die Pruefungen der Kopie waeren trivial")
    pruefe((g7("geaendert", DRA, DRK) or "").startswith("Kopie von deploy/dev_reset.sh"),
           "Kopie des DEV-Resets = signierter Stand, root, 0755: erklaert (geaendert)")
    pruefe((g7("neu", "f++++++++++++++++++", DRK) or "").startswith("Kopie von deploy/dev_reset.sh"),
           "Kopie des DEV-Resets neu angelegt: erklaert")
    schreibe(DRK, DEVRESET + "# untergeschoben\n", 0o755)
    pruefe(g7("geaendert", DRA, DRK) is None, "Kopie des DEV-Resets mit anderem Inhalt: nicht erklaert")
    schreibe(DRK, DEVRESET, 0o755)
    for _m in (0o775, 0o4755, 0o644, 0o757):
        os.chmod(W / DRK.lstrip("/"), _m)
        pruefe(g7("geaendert", DRA, DRK) is None, "Kopie des DEV-Resets mit %o: nicht erklaert" % _m)
    os.chmod(W / DRK.lstrip("/"), 0o755)
    pruefe(g7("geaendert", "f =.p.. .c..... .", DRK) is None,
           "Kopie des DEV-Resets mit geaenderten Rechten im Bericht: nicht erklaert")
    for _name, _attr in (("Eigentuemer", "_root_konto"), ("Gruppe", "_root_gruppe")):
        _alt = getattr(A, _attr)
        setattr(A, _attr, lambda _x: False)
        try:
            pruefe(g7("geaendert", DRA, DRK) is None, "Kopie des DEV-Resets, %s nicht root: nicht erklaert" % _name)
        finally:
            setattr(A, _attr, _alt)
    A._AUSFUEHRBAR.discard("deploy/dev_reset.sh")
    try:
        pruefe(g7("geaendert", DRA, DRK) is None,
               "dev_reset.sh im signierten Stand nicht ausfuehrbar: Kopie nicht erklaert")
    finally:
        A._AUSFUEHRBAR.add("deploy/dev_reset.sh")
    pruefe(g7("geaendert", DRA, DRK, dict(k7, baum=None)) is None,
           "ohne signierten Stand: Kopie des DEV-Resets nicht erklaert")
    pruefe(g7("geaendert", DRA, DRK, dict(k7, baum={_r: _b for _r, _b in k7["baum"].items()
                                                     if _r != "deploy/dev_reset.sh"})) is None,
           "dev_reset.sh fehlt im signierten Stand: Kopie nicht erklaert")
    schreibe("/usr/local/sbin/jarvis-dev-reset2", DEVRESET, 0o755)
    pruefe(g7("neu", "f++++++++++++++++++", "/usr/local/sbin/jarvis-dev-reset2") is None,
           "gleicher Inhalt unter anderem Namen: nicht erklaert")
    (W / DRK.lstrip("/")).unlink()
    os.symlink(quelle / "deploy" / "dev_reset.sh", W / DRK.lstrip("/"))
    pruefe(g7("geaendert", DRA, DRK) is None, "Kopie des DEV-Resets als Verweis: nicht erklaert")
    (W / DRK.lstrip("/")).unlink()
    os.chmod(W / "root/jarvis-dev-reset", 0o700)
    # Sperrdatei der Ueberwachung (Befund N4, 2026-11-30): leer, root, 0600
    US = "/var/lib/jarvis-ueberwachung/sperre"
    schreibe(US, "", 0o600)
    pruefe(g7("neu", "f++++++++++++++++++", US) is not None, "Sperrdatei der Ueberwachung (leer, 0600): erklaert")
    os.chmod(W / US.lstrip("/"), 0o644)
    pruefe(g7("neu", "f++++++++++++++++++", US) is None, "Sperrdatei mit 0644: nicht erklaert")
    schreibe(US, "x", 0o600)
    pruefe(g7("neu", "f++++++++++++++++++", US) is None, "Sperrdatei mit Inhalt: nicht erklaert")
    schreibe(US, "", 0o600)
    pruefe(g7("geaendert", "f >b... mci.H.. .", US) is None,
           "geaenderte Sperrdatei (Inhalt) nicht erklaert, auch wenn sie jetzt wieder leer ist")
    schreibe("/var/lib/jarvis-ueberwachung/sperre2", "", 0o600)
    pruefe(g7("neu", "f++++++++++++++++++", "/var/lib/jarvis-ueberwachung/sperre2") is None,
           "andere leere Datei daneben: nicht erklaert")
    # Liste zurueckgehaltener Pakete von unattended-upgrades (DEV 01.12.2026, 10:41:
    # "[neu] /var/lib/unattended-upgrades/kept-back – gehoert keinem Paket")
    UU, UN = "/var/lib/unattended-upgrades/kept-back", "f++++++++++++++++++"
    kuu = dict(k7, dpkg=dict(k7["dpkg"], versionen={"libreoffice-core": "4:25.2", "python3-uno": "4:25.2",
                                                     "ure": "4:25.2", "libfoo0": "1"}))
    if "libreoffice-core" not in kuu["dpkg"]["versionen"] or kuu["dpkg"]["versionen"] is k7["dpkg"]["versionen"]:
        abbruch("Positivkontrolle: Paketliste fuer kept-back nicht gestellt")
    schreibe(UU, "libreoffice-core python3-uno ure", 0o644)
    pruefe((g7("neu", UN, UU, kuu) or "").startswith("unattended-upgrades: Liste zurueckgehaltener Pakete (3"),
           "kept-back wie von unattended-upgrades geschrieben (sortiert, installiert, root, 0644): erklaert")
    pruefe((g7("geaendert", "f >b... mci.H.. .", UU, kuu) or "").startswith("unattended-upgrades:"),
           "kept-back mit neuer Paketliste: erklaert")
    pruefe((g7("entfernt", "f------------------", UU, kuu) or "").startswith("unattended-upgrades:"),
           "kept-back entfernt (nichts mehr zurueckgehalten): erklaert")
    pruefe(g7("geaendert", "f =.p.. mc..... .", UU, kuu) is None, "kept-back mit geaenderten Rechten im Bericht: nicht erklaert")
    for _inhalt, _warum in (("libreoffice-core python3-uno ure\n", "mit Zeilenende"),
                            ("python3-uno libreoffice-core ure", "unsortiert"),
                            ("libreoffice-core libreoffice-core ure", "mit doppeltem Namen"),
                            ("libreoffice-core  ure", "mit leerem Namen"),
                            ("libreoffice-core nicht-installiert", "mit nicht installiertem Paket"),
                            ("libreoffice-core curl|sh", "mit Shell-Zeichen"),
                            ("libreoffice-core\nure", "mit Zeilenumbruch als Trenner"),
                            ("Libreoffice-core", "mit Grossbuchstaben"),
                            ("libreoffice-coré", "nicht ASCII"),
                            ("", "leer")):
        schreibe(UU, _inhalt, 0o644)
        pruefe(g7("neu", UN, UU, kuu) is None, "kept-back %s: nicht erklaert" % _warum)
    schreibe(UU, "libfoo0:i386 ure", 0o644)
    pruefe(g7("neu", UN, UU, kuu) is not None, "kept-back mit Architektur-Zusatz eines installierten Pakets: erklaert")
    schreibe(UU, "x" * (A._UU_KEPT_MAX + 1), 0o644)
    kgross = dict(kuu, dpkg=dict(kuu["dpkg"], versionen={"x" * (A._UU_KEPT_MAX + 1): "1"}))
    pruefe(g7("neu", UN, UU, kgross) is None, "kept-back ueber der Groessengrenze: nicht erklaert")
    schreibe(UU, "libreoffice-core ure", 0o644)
    for _m in (0o755, 0o664, 0o646, 0o4644):
        os.chmod(W / UU.lstrip("/"), _m)
        pruefe(g7("neu", UN, UU, kuu) is None, "kept-back mit %o: nicht erklaert" % _m)
    os.chmod(W / UU.lstrip("/"), 0o640)
    pruefe(g7("neu", UN, UU, kuu) is not None, "kept-back mit 0640 (strengere umask): erklaert")
    os.chmod(W / UU.lstrip("/"), 0o644)
    for _name, _attr in (("Eigentuemer", "_root_konto"), ("Gruppe", "_root_gruppe")):
        _alt = getattr(A, _attr)
        setattr(A, _attr, lambda _x: False)
        try:
            pruefe(g7("neu", UN, UU, kuu) is None, "kept-back, %s nicht root: nicht erklaert" % _name)
        finally:
            setattr(A, _attr, _alt)
    schreibe("/var/lib/unattended-upgrades/kept-back2", "libreoffice-core ure", 0o644)
    pruefe(g7("neu", UN, "/var/lib/unattended-upgrades/kept-back2", kuu) is None,
           "gleicher Inhalt unter anderem Namen: nicht erklaert")
    pruefe(g7("entfernt", "f------------------", "/var/lib/unattended-upgrades/kept-back2", kuu) is None,
           "andere Datei daneben entfernt: nicht erklaert")
    (W / UU.lstrip("/")).unlink()
    os.symlink(W / "var/lib/unattended-upgrades/kept-back2", W / UU.lstrip("/"))
    pruefe(g7("neu", UN, UU, kuu) is None, "kept-back als Verweis: nicht erklaert")
    (W / UU.lstrip("/")).unlink()
    pruefe(g7("neu", "d++++++++++++++++++", UU, kuu) is None, "kept-back als Verzeichnis im Bericht: nicht erklaert")
    schreibe("/root/kev2/backend/x.py", "x\n", 0o644)
    schreibe("/root/dev-abweichungen.tgz", "x\n", 0o644)
    pruefe(g7("neu", "f++++++++++++++++++", "/root/kev2/backend/x.py") is None
           and g7("neu", "f++++++++++++++++++", "/root/dev-abweichungen.tgz") is None,
           "andere Dateien in /root: nicht erklaert")
    pruefe(g7("geaendert", "f =.... mc..H.. .", "/var/log/wtmp.db") is not None
           and g7("geaendert", "f <.... mc..H.. .", "/var/log/cups/access_log") is not None
           and g7("geaendert", "f <.... mc..H.. .", "/var/log/cups/access_log.1") is not None,
           "Anmeldedatenbank und cups-Zugriffsprotokoll: erklaert")
    pruefe(g7("geaendert", "f =.p.. mc..... .", "/var/log/wtmp.db") is None,
           "Anmeldedatenbank mit geaenderten Rechten: nicht erklaert")

    print("[7c] Mail nur fuer NEUE Befunde")
    A._gemeldet_schreiben(None)
    z7 = {"zustand": "offen", "abdruecke": ["a1", "b2"]}
    noetig, stand = A.meldung_noetig(z7)
    pruefe(noetig, "erster offener Abgleich: Mail")
    A._gemeldet_schreiben(stand)
    pruefe(not A.meldung_noetig(z7)[0], "dieselben Befunde in der naechsten Nacht: KEINE Mail")
    pruefe(not A.meldung_noetig({"zustand": "offen", "abdruecke": ["a1"]})[0], "ein Befund weniger: keine Mail")
    pruefe(A.meldung_noetig({"zustand": "offen", "abdruecke": ["a1", "b2", "c3"]})[0], "ein NEUER Befund dazu: Mail")
    A._gemeldet_schreiben({"fehler": "aide.db.new fehlt"})
    pruefe(not A.meldung_noetig({"zustand": "fehler", "grund": "aide.db.new fehlt"})[0]
           and A.meldung_noetig({"zustand": "fehler", "grund": "Bericht unvollstaendig"})[0],
           "gleicher Fehler: keine Mail, anderer Fehler: Mail")
    A._gemeldet_schreiben(stand)
    A.mail_melden({"zustand": "uebernommen"})
    pruefe(A.meldung_noetig(z7)[0], "nach einer Uebernahme gilt alles wieder als neu")
    eA = {"pfad": "/etc/x", "art": "geaendert", "attrs": "f >.... mc..H.. ."}
    pruefe(A._abdruck(eA, {"/etc/x": ["p", "A"]}) != A._abdruck(eA, {"/etc/x": ["p", "B"]}),
           "dieselbe Datei erneut geaendert (andere Pruefsumme): neuer Abdruck")
    schreibe("/var/lib/aide/aide.db", b"ALTER STAND", 0o600)
    setze_bericht([("neu", "f++++++++++++++++++", "/usr/bin/bar"), ("neu", "f++++++++++++++++++", "/usr/bin/baz")])
    neuer_stand(b"NEUER STAND 7")
    z7 = A.abgleichen()
    pruefe(z7["zustand"] == "offen" and len(z7.get("abdruecke") or []) == z7["offen_anzahl"] == 2,
           "Abgleich legt fuer JEDEN offenen Eintrag einen Abdruck an (%s / %s)"
           % (len(z7.get("abdruecke") or []), z7.get("offen_anzahl")))
    A._gemeldet_schreiben(None)

    # ── 8. Taeglicher Rechtewechsel am apt-Planer-Protokoll (DEV+ECHT 26.11.) ──
    # Lynis (umask 027) schreibt eipp.log.xz nachts mit 640, unattended-upgrade
    # (umask 022) morgens mit 644; Debians VarFile prueft die Rechte.
    print("[8] apt-Planer-Protokoll eipp.log.xz")
    EI = "/var/log/apt/eipp.log.xz"
    ATT = "f   p..    . A. ."   # woertlich aus dem AIDE-Bericht von DEV
    k8 = A.kontext_laden(JETZT - 86400)
    if k8.get("dpkg_seit_basis"):
        abbruch("Positivkontrolle: im Kontext lief dpkg seit dem Stand – [8] waere nicht vom Paketweg getrennt")

    def g8(attrs=ATT, pfad=EI, art="geaendert"):
        return A.einteilen({"art": art, "attrs": attrs, "pfad": pfad}, k8)

    for modus in (0o640, 0o644):
        schreibe(EI, b"\xfd7zXZ", modus)
        pruefe(g8() is not None, "eipp.log.xz %o nach Rechtewechsel: erklaert" % modus)
    for modus, text in ((0o666, "666 (fuer alle beschreibbar)"), (0o600, "600"), (0o755, "x-Bit"),
                        (0o4644, "SUID-Bit"), (0o664, "664")):
        schreibe(EI, b"\xfd7zXZ", modus)
        pruefe(g8() is None, "eipp.log.xz mit %s: nicht erklaert" % text)
    schreibe(EI, b"\xfd7zXZ", 0o644)
    pruefe(g8("f   pu.    . A. .") is None, "eipp.log.xz mit Eigentuemerwechsel: nicht erklaert")
    pruefe(g8("f   p.g    . A. .") is None, "eipp.log.xz mit Gruppenwechsel: nicht erklaert")
    pruefe(g8("f   p..    . A.X.") is None, "eipp.log.xz mit geaenderten xattrs: nicht erklaert")
    _rk, _rg = A._root_konto, A._root_gruppe
    A._root_konto = lambda uid: False
    try:
        pruefe(g8() is None, "eipp.log.xz gehoert nicht root: nicht erklaert")
    finally:
        A._root_konto = _rk
    A._root_gruppe = lambda gid: False
    try:
        pruefe(g8() is None, "eipp.log.xz nicht in Gruppe root: nicht erklaert")
    finally:
        A._root_gruppe = _rg
    _gx = os.getxattr
    os.getxattr = lambda *a, **kw: b"\x02\x00\x00\x00"
    try:
        pruefe(g8() is None, "eipp.log.xz mit erweiterter ACL: nicht erklaert")
    finally:
        os.getxattr = _gx
    schreibe("/var/log/apt/history.log", "x\n", 0o640)
    schreibe("/var/log/apt/eipp.log.xz.alt", "x\n", 0o640)
    pruefe(g8(pfad="/var/log/apt/history.log") is None and g8(pfad="/var/log/apt/eipp.log.xz.alt") is None,
           "Rechtewechsel an anderen apt-Protokollen: nicht erklaert")
    # Wirkung ueber den ganzen Abgleich: der Eintrag zaehlt nicht als offen
    schreibe("/var/lib/aide/aide.db", b"ALTER STAND", 0o600)
    setze_bericht([("geaendert", ATT, EI), ("neu", "f++++++++++++++++++", "/usr/bin/bar")])
    neuer_stand(b"NEUER STAND 8")
    z8 = A.abgleichen()
    pruefe(z8.get("offen_anzahl") == 1 and all(o.get("pfad") != EI for o in z8.get("offen") or []),
           "Abgleich: eipp.log.xz erklaert, der echte Fund bleibt offen (%s offen)" % z8.get("offen_anzahl"))
    A._gemeldet_schreiben(None)

    # ── 9. AI-Maus: der Dienst baut die Anwendung selbst (ECHT 28.11.2026) ──
    # 18 von 24 offenen Eintraegen: obj/ und bin/ des .NET-Baus (die legt das
    # Bauskript nicht mehr unter /opt/jarvis ab) und die ausgelieferte EXE.
    # Erklaert ist die EXE NUR, wenn im selben Bericht AI-Maus-Quelltext auf
    # den signierten Stand wechselte.
    print("[9] AI-Maus: Neubau nur mit signiertem Anlass")
    k9 = A.kontext_laden(JETZT - 86400)
    EXE = A.AIMOUSE_EXE
    SRC = "/opt/jarvis/ai-mouse/src/AiMouse"
    schreibe(SRC + "/Program.cs", AIM_CS)
    schreibe(SRC + "/Fremd.cs", "// nicht signiert\n")
    QS = {"art": "geaendert", "attrs": "f >b... mc..H.. .", "pfad": SRC + "/Program.cs"}
    QF = {"art": "geaendert", "attrs": "f >b... mc..H.. .", "pfad": SRC + "/Fremd.cs"}
    if not (A.einteilen(QS, k9) or "").startswith("Jarvis-Stand"):
        abbruch("Positivkontrolle: signierter AI-Maus-Quelltext wird nicht als Jarvis-Stand erklaert")
    pruefe(A._aimouse_quelle_signiert([QF, QS], k9), "signierter AI-Maus-Quelltext im Bericht: Anlass erkannt")
    pruefe(not A._aimouse_quelle_signiert([QF], k9), "NICHT signierter AI-Maus-Quelltext: kein Anlass")
    pruefe(not A._aimouse_quelle_signiert([{"art": "geaendert", "attrs": "f >b... mc..H.. .",
                                            "pfad": "/opt/jarvis/backend/x.py"}], k9),
           "anderer signierter Code: kein Anlass fuer die AI-Maus")
    for p9, text in ((SRC + "/obj/Release/AiMouse.AssemblyInfo.cs", "obj/"), (SRC + "/bin/x.cs", "bin/"),
                     ("/opt/jarvis/ai-mouse/src/obj/x.cs", "obj/ direkt unter src"),
                     (SRC + "/README.md", "andere Endung"), ("/opt/jarvis/ai-mouse/build.ps1", "ausserhalb src")):
        pruefe(not A._AIMOUSE_QUELLE.match(p9), "kein Anlass: %s" % text)
    pruefe(all(A._AIMOUSE_QUELLE.match(SRC + s) for s in ("/Program.cs", "/AiMouse.csproj", "/app.manifest",
                                                           "/Ui/LoginWindow.cs")),
           ".cs, .csproj, .manifest (auch in Unterordnern) zaehlen als Anlass")
    kA, kN = dict(k9, aimouse_quelle_signiert=True), dict(k9, aimouse_quelle_signiert=False)

    def g9(kk, attrs="f >b... mc..H.. .", art="geaendert", pfad=EXE):
        return A.einteilen({"art": art, "attrs": attrs, "pfad": pfad}, kk)

    schreibe(EXE, b"MZ\x90\x00neu gebaut", 0o755)
    pruefe((g9(kA) or "").startswith("AI-Maus neu gebaut"), "EXE geaendert MIT signiertem Anlass: erklaert")
    pruefe((g9(kA, "f++++++++++++++++++", "neu") or "").startswith("AI-Maus neu gebaut"),
           "EXE neu MIT signiertem Anlass: erklaert")
    pruefe(g9(kN) is None, "EXE geaendert OHNE Anlass: nicht erklaert")
    pruefe(A.warum_offen({"art": "geaendert", "attrs": "f >b... mc..H.. .", "pfad": EXE}, kN)
           .startswith("AI-Maus-Anwendung geaendert, ohne"), "Grund nennt den fehlenden Anlass")
    pruefe(g9(kA, "f =.p.. mc..H.. .") is None, "EXE mit geaenderten Rechten: nicht erklaert")
    pruefe(g9(kA, "f =..g. mc..H.. .") is None, "EXE mit Gruppenwechsel: nicht erklaert")
    schreibe("/opt/jarvis/vendor/ai-mouse/Andere.exe", b"MZ", 0o755)
    pruefe(g9(kA, pfad="/opt/jarvis/vendor/ai-mouse/Andere.exe") is None, "andere Datei daneben: nicht erklaert")
    for modus, text in ((0o775, "gruppenbeschreibbar"), (0o757, "fuer alle beschreibbar"), (0o4755, "SUID-Bit")):
        schreibe(EXE, b"MZ\x90\x00neu gebaut", modus)
        pruefe(g9(kA) is None, "EXE %s: nicht erklaert" % text)
    schreibe(EXE, b"#!/bin/sh\necho keine exe\n", 0o755)
    pruefe(g9(kA) is None, "EXE ohne PE-Kopf (MZ): nicht erklaert")
    (W / EXE.lstrip("/")).unlink()
    # Ziel ist eine gueltige Anwendung (MZ, 755) – sonst fiele der Link schon
    # ueber den PE-Kopf durch und die Link-Schranke waere ungemessen
    os.symlink(W / "opt/jarvis/vendor/ai-mouse/Andere.exe", W / EXE.lstrip("/"))
    pruefe(g9(kA) is None, "EXE als symbolischer Link (auf eine gueltige Anwendung): nicht erklaert")
    (W / EXE.lstrip("/")).unlink()
    schreibe(EXE, b"MZ\x90\x00neu gebaut", 0o755)
    # Wirkung ueber den ganzen Abgleich (der Anlass wird aus dem Bericht bestimmt)
    E9 = ("geaendert", "f >b... mc..H.. .", EXE)
    schreibe("/var/lib/aide/aide.db", b"ALTER STAND", 0o600)
    setze_bericht([(QS["art"], QS["attrs"], QS["pfad"]), E9])
    neuer_stand(b"NEUER STAND 9a")
    z9 = A.abgleichen()
    pruefe(z9.get("zustand") == "uebernommen",
           "Abgleich mit signiertem Quelltext + EXE: uebernommen (%s, %s offen)"
           % (z9.get("zustand"), z9.get("offen_anzahl")))
    schreibe("/var/lib/aide/aide.db", b"ALTER STAND", 0o600)
    setze_bericht([(QF["art"], QF["attrs"], QF["pfad"]), E9])
    neuer_stand(b"NEUER STAND 9b")
    z9 = A.abgleichen()
    pruefe(z9.get("zustand") == "offen" and any(o.get("pfad") == EXE for o in z9.get("offen") or []),
           "Abgleich mit NUR unsigniertem Quelltext: EXE bleibt offen (%s)" % z9.get("zustand"))
    A._gemeldet_schreiben(None)

    # ── 9c. Von Paketskripten erzeugt: ucf und AppArmor (ECHT 01.12.2026) ───
    # LibreOffice 26.8 benannte seine Profile um; offen blieben die leeren
    # lokalen Zusatzdateien (dh_apparmor), der Profil-Cache und main.xcd (ucf).
    print("[9c] ucf-Konfiguration, AppArmor-Zusatzdateien und -Cache")
    PROF_TXT = "profile lo-prog /usr/lib/lo/prog {\n  include if exists <local/lo-prog>\n}\n"
    PROF, ALT_PROF = "/etc/apparmor.d/lo-prog", "/etc/apparmor.d/usr.lib.lo.prog"
    LOKAL, CACHE = "/etc/apparmor.d/local/lo-prog", "/var/cache/apparmor/979b3ac6.0/lo-prog"
    XCD, XCD_TXT = "/etc/lo/registry/main.xcd", "<xcd>paketstand</xcd>\n"
    schreibe(PROF, PROF_TXT)
    os.utime(W / PROF.lstrip("/"), (JETZT - 7200, JETZT - 7200))
    schreibe("/var/lib/dpkg/info/lo-common.list", "/etc/apparmor.d\n%s\n/etc/lo/registry\n" % PROF)
    with open(W / "var/lib/dpkg/status", "a") as _f:
        _f.write("Package: lo-common\nStatus: install ok installed\nVersion: 26.8\n"
                 "Conffiles:\n %s %s\n\n" % (PROF, md5(PROF_TXT)))
    schreibe(XCD, XCD_TXT)
    schreibe("/var/lib/ucf/registry", "lo-common \t %s\nfremd \t /etc/fremd.conf\n" % XCD)
    schreibe("/var/lib/ucf/hashfile", "%s  %s\n%s  /etc/lo/registry/ohne-register.xcd\n"
             % (md5(XCD_TXT), XCD, md5(XCD_TXT)))
    schreibe("/etc/lo/registry/ohne-register.xcd", XCD_TXT)
    schreibe(LOKAL, b"", 0o644)
    schreibe(CACHE, b"\x00aa-cache", 0o600)
    os.utime(W / CACHE.lstrip("/"), (JETZT - 7200, JETZT - 7200))
    kk9c = kontext()
    if PROF not in kk9c["dpkg"]["liste"]:
        abbruch("Positivkontrolle 9c: Profil fehlt in der Sandkasten-dpkg – die Pruefungen waeren trivial")
    pruefe((kk9c.get("ucf") or {}).get(XCD) == (md5(XCD_TXT), "lo-common"), "Kontext liest Register und Pruefsummen von ucf")
    # lo-common seit dem Stand aktualisiert, das alte Profil stand in der Basis
    BAS9C = {"zeit": START, "versionen": {"lo-common": "25.2"}, "pfade": {ALT_PROF: "lo-common"}}
    kg = dict(kk9c, basis=BAS9C, dpkg_seit_basis=True)
    ku = dict(kk9c, basis=dict(BAS9C, versionen={"lo-common": "26.8"}), dpkg_seit_basis=True)

    def g9c(art, pfad, kk=None, attrs=None):
        return A.einteilen({"art": art, "pfad": pfad,
                            "attrs": attrs or {"neu": "f++++++++++++++++++", "entfernt": "f------------------",
                                               "geaendert": "f >b... mc..H.. ."}[art]}, kk or kg)

    # ucf
    pruefe((g9c("geaendert", XCD) or "").startswith("Konfiguration von lo-common (ucf-Stand)"),
           "ucf: Datei auf dem von ucf eingespielten Stand erklaert (%r)" % g9c("geaendert", XCD))
    pruefe((g9c("neu", XCD) or "").startswith("Konfiguration von lo-common"), "ucf: auch als neue Datei erklaert")
    pruefe(g9c("geaendert", "/etc/lo/registry/ohne-register.xcd") is None,
           "ucf: Pruefsumme ohne Eintrag im Register erklaert nichts")
    schreibe(XCD, XCD_TXT + "<!-- untergeschoben -->\n")
    pruefe(g9c("geaendert", XCD) is None, "ucf: abweichender Inhalt NICHT erklaert")
    schreibe(XCD, XCD_TXT, 0o666)
    pruefe(g9c("geaendert", XCD) is None, "ucf: fuer alle beschreibbar NICHT erklaert")
    schreibe(XCD, XCD_TXT, 0o644)
    pruefe(g9c("geaendert", XCD, attrs="f =.p.. .c..... .") is None,
           "ucf: geaenderte Rechte nie durch die Pruefsumme erklaert")
    # Lokale Zusatzdatei (dh_apparmor)
    pruefe((g9c("neu", LOKAL) or "").startswith("AppArmor-lokale Zusatzdatei des Profils aus lo-common"),
           "AppArmor: leere Zusatzdatei eines aktualisierten Paket-Profils erklaert (%r)" % g9c("neu", LOKAL))
    pruefe(g9c("neu", LOKAL, ku) is None, "AppArmor: Paket seit dem Stand unveraendert – NICHT erklaert")
    pruefe(g9c("geaendert", LOKAL) is None, "AppArmor: geaenderte Zusatzdatei NICHT erklaert")
    schreibe(LOKAL, "  /tmp/** rwx,\n", 0o644)
    pruefe(g9c("neu", LOKAL) is None, "AppArmor: Zusatzdatei mit Inhalt (eigene Regel) NICHT erklaert")
    schreibe(LOKAL, b"", 0o664)
    pruefe(g9c("neu", LOKAL) is None, "AppArmor: Zusatzdatei mit Gruppenschreibrecht NICHT erklaert")
    schreibe(LOKAL, b"", 0o644)
    schreibe("/etc/apparmor.d/local/fremd-prog", b"", 0o644)
    pruefe(g9c("neu", "/etc/apparmor.d/local/fremd-prog") is None,
           "AppArmor: Zusatzdatei ohne Paket-Profil NICHT erklaert")
    schreibe(PROF, PROF_TXT + "  /** rwx,\n")
    os.utime(W / PROF.lstrip("/"), (JETZT - 7200, JETZT - 7200))
    pruefe(g9c("neu", LOKAL) is None and g9c("neu", CACHE) is None,
           "AppArmor: Profil weicht vom Paket ab – Zusatzdatei und Cache NICHT erklaert")
    schreibe(PROF, PROF_TXT)
    os.utime(W / PROF.lstrip("/"), (JETZT - 7200, JETZT - 7200))
    # Cache
    pruefe((g9c("neu", CACHE) or "").startswith("AppArmor-Cache des Profils aus lo-common"),
           "AppArmor: Cache eines aktualisierten Paket-Profils erklaert (%r)" % g9c("neu", CACHE))
    pruefe((g9c("geaendert", CACHE) or "").startswith("AppArmor-Cache"), "AppArmor: neu uebersetzter Cache erklaert")
    pruefe(g9c("neu", CACHE, ku) is None, "AppArmor: Cache ohne Paket-Update NICHT erklaert")
    os.chmod(W / CACHE.lstrip("/"), 0o644)
    pruefe(g9c("neu", CACHE) is None, "AppArmor: Cache mit Leserecht fuer andere NICHT erklaert")
    os.chmod(W / CACHE.lstrip("/"), 0o600)
    os.utime(W / CACHE.lstrip("/"), (JETZT - 9000, JETZT - 9000))
    pruefe(g9c("neu", CACHE) is None, "AppArmor: Cache AELTER als das Profil NICHT erklaert")
    os.utime(W / CACHE.lstrip("/"), (JETZT - 7200, JETZT - 7200))
    schreibe("/var/cache/apparmor/kein-hash/lo-prog", b"\x00", 0o600)
    pruefe(g9c("neu", "/var/cache/apparmor/kein-hash/lo-prog") is None,
           "AppArmor: Datei ausserhalb eines Cache-Ordners NICHT erklaert")
    # ── 9d. Neuer Kernel: alle Profile neu uebersetzt (DEV 08.12.2026) ───────
    # Kernel 6.12.121 -> neuer Cache-Ordner afedc4a7.0 mit 107 Dateien, kein
    # Paket geaendert. Attrappe des Parsers wie gemessen: --print-cache-dir
    # nennt den Ordner, -QK -S uebersetzt reproduzierbar – ausser Profile mit
    # der Marke NICHT-REPRO (wie evince: jedes Mal ein anderes Ergebnis).
    print("[9d] AppArmor-Cache nach Kernel-Update (ohne Paket-Update)")
    K_ORDNER = "/var/cache/apparmor/afedc4a7.0"
    K_CACHE = K_ORDNER + "/lo-prog"
    PARSER_SH = ("#!/bin/sh\n"
                 "if [ \"$1\" = --print-cache-dir ]; then echo %s; exit 0; fi\n"
                 "if [ \"$1\" = -QK ] && [ \"$2\" = -S ] && [ -f \"$3\" ]; then\n"
                 "  printf 'AABIN:'; cat \"$3\"\n"
                 "  if grep -q NICHT-REPRO \"$3\"; then cat /proc/sys/kernel/random/uuid; fi\n"
                 "  exit 0\nfi\nexit 1\n" % K_ORDNER)
    schreibe(A.APPARMOR_PARSER, PARSER_SH, 0o755)

    def uebersetzung(txt):
        return b"AABIN:" + txt.encode()

    def kk9d():
        # frischer Kontext je Fall: der Cache-Ordner wird je Abgleich gemerkt
        return dict(kk9c, basis=dict(BAS9C, versionen={"lo-common": "26.8", "nr-pkg": "1.0"}), dpkg_seit_basis=True,
                    neu_im_bericht=frozenset({K_ORDNER}))

    def g9d(art, pfad, typ="f", kk=None):
        attrs = {"neu": typ + "++++++++++++++++++", "geaendert": typ + " >b... mc..H.. ."}[art]
        return A.einteilen({"art": art, "pfad": pfad, "attrs": attrs}, kk or kk9d())

    def cache_k(inhalt, modus=0o600, pfad=K_CACHE):
        schreibe(pfad, inhalt, modus)
        os.utime(W / pfad.lstrip("/"), (JETZT - 7200, JETZT - 7200))

    # Positivkontrolle: die Attrappe laeuft wirklich und nennt den Ordner
    if A._aa_cache_ordner({}) != K_ORDNER or A._aa_parser(["-QK", "-S", str(W / PROF.lstrip("/"))]) != uebersetzung(PROF_TXT):
        abbruch("Positivkontrolle 9d: Parser-Attrappe laeuft nicht – die Pruefungen waeren trivial")
    pruefe(g9c("neu", CACHE, ku) is None, "Kernel: Ausgangslage – ohne Paket-Update vorher NICHT erklaert")
    cache_k(uebersetzung(PROF_TXT))
    pruefe((g9d("neu", K_CACHE) or "").startswith("AppArmor-Cache des Profils aus lo-common (neuer Kernel, Uebersetzung nachgerechnet)"),
           "Kernel: Cache = Uebersetzung des Paket-Profils, im Ordner des laufenden Kernels erklaert (%r)" % g9d("neu", K_CACHE))
    pruefe((g9d("geaendert", K_CACHE) or "").startswith("AppArmor-Cache"), "Kernel: neu uebersetzter Cache (geaendert) erklaert")
    cache_k(uebersetzung(PROF_TXT) + b"untergeschoben")
    pruefe(g9d("neu", K_CACHE) is None, "Kernel: Cache weicht von der reproduzierbaren Uebersetzung ab – NICHT erklaert")
    cache_k(uebersetzung(PROF_TXT), pfad="/var/cache/apparmor/979b3ac6.0/lo-prog")
    pruefe(g9d("neu", "/var/cache/apparmor/979b3ac6.0/lo-prog") is None,
           "Kernel: Cache in einem FREMDEN Ordner (nicht der des laufenden Kernels) NICHT erklaert")
    cache_k(uebersetzung(PROF_TXT), 0o644)
    pruefe(g9d("neu", K_CACHE) is None, "Kernel: Cache mit Leserecht fuer andere NICHT erklaert")
    cache_k(uebersetzung(PROF_TXT))
    os.utime(W / K_CACHE.lstrip("/"), (JETZT - 9000, JETZT - 9000))
    pruefe(g9d("neu", K_CACHE) is None, "Kernel: Cache AELTER als das Profil NICHT erklaert")
    cache_k(uebersetzung(PROF_TXT))
    schreibe(PROF, PROF_TXT + "  /** rwx,\n")
    os.utime(W / PROF.lstrip("/"), (JETZT - 7200, JETZT - 7200))
    cache_k(uebersetzung(PROF_TXT + "  /** rwx,\n"))
    pruefe(g9d("neu", K_CACHE) is None, "Kernel: Profil weicht vom Paket ab – Cache NICHT erklaert, auch wenn er passt")
    schreibe(PROF, PROF_TXT)
    os.utime(W / PROF.lstrip("/"), (JETZT - 7200, JETZT - 7200))
    schreibe("/etc/apparmor.d/fremd-prog", PROF_TXT)
    os.utime(W / "etc/apparmor.d/fremd-prog", (JETZT - 7200, JETZT - 7200))
    cache_k(uebersetzung(PROF_TXT), pfad=K_ORDNER + "/fremd-prog")
    pruefe(g9d("neu", K_ORDNER + "/fremd-prog") is None, "Kernel: Profil ohne Paket – Cache NICHT erklaert")
    # Nicht reproduzierbar uebersetzt (evince, lightdm-guest-session)
    NR_TXT = PROF_TXT + "# NICHT-REPRO\n"
    with open(W / "var/lib/dpkg/status", "a") as _f:
        _f.write("Package: nr-pkg\nStatus: install ok installed\nVersion: 1.0\n"
                 "Conffiles:\n /etc/apparmor.d/nr-prog %s\n\n" % md5(NR_TXT))
    schreibe("/var/lib/dpkg/info/nr-pkg.list", "/etc/apparmor.d/nr-prog\n")
    schreibe("/etc/apparmor.d/nr-prog", NR_TXT)
    os.utime(W / "etc/apparmor.d/nr-prog", (JETZT - 7200, JETZT - 7200))
    kk9c = kontext()
    NR_CACHE = K_ORDNER + "/nr-prog"
    if A._paket_geaendert(kk9d(), "nr-pkg") or "/etc/apparmor.d/nr-prog" not in kk9d()["dpkg"]["liste"]:
        abbruch("Positivkontrolle 9d: nr-pkg muss Paketstand OHNE Update sein – sonst misst der Fall die alte Regel")
    cache_k(uebersetzung(NR_TXT) + b"0" * 36 + b"\n", pfad=NR_CACHE)
    pruefe("Uebersetzung nicht reproduzierbar" in (g9d("neu", NR_CACHE) or ""),
           "Kernel: nicht reproduzierbare Uebersetzung mit passender Groesse erklaert (%r)" % g9d("neu", NR_CACHE))
    # Befund Q14: ohne Beleg fuer einen Kernelwechsel (Ordner im Bericht NEU) gilt der Groessen-Zweig nicht
    ohne_wechsel = dict(kk9d(), neu_im_bericht=frozenset())
    pruefe(g9d("neu", NR_CACHE, kk=ohne_wechsel) is None,
           "Q14: nicht reproduzierbar, aber Ordner nicht neu im Bericht (kein Kernelwechsel) – NICHT erklaert")
    pruefe(g9d("geaendert", NR_CACHE, kk=ohne_wechsel) is None,
           "Q14: geaenderte Cache-Datei ohne Kernelwechsel mit passender Groesse – NICHT erklaert")
    fehlt = dict(kk9d())
    fehlt.pop("neu_im_bericht", None)
    pruefe(g9d("neu", NR_CACHE, kk=fehlt) is None, "Q14: ohne Angabe zum Bericht nichts erklaert (fail-closed)")
    cache_k(uebersetzung(PROF_TXT), pfad=K_CACHE)
    pruefe((g9d("geaendert", K_CACHE, kk=ohne_wechsel) or "").startswith("AppArmor-Cache"),
           "Q14: Positivkontrolle: nachgerechnete Uebersetzung bleibt auch ohne Kernelwechsel erklaert")
    pruefe(A._neu_im_bericht([{"art": "neu", "pfad": "/a"}, {"art": "geaendert", "pfad": "/b"},
                              {"art": "entfernt", "pfad": "/c"}]) == {"/a"},
           "Q14: _neu_im_bericht nimmt nur die NEUEN Pfade")
    import ast as _ast, inspect as _inspect
    import textwrap as _tw
    _baum = _ast.parse(_tw.dedent(_inspect.getsource(A.abgleichen)))
    _zuw, _schleife = None, None
    for _n in _ast.walk(_baum):
        if (isinstance(_n, _ast.Assign) and len(_n.targets) == 1 and isinstance(_n.targets[0], _ast.Subscript)
                and _ast.unparse(_n.targets[0]) == "k['neu_im_bericht']"
                and _ast.unparse(_n.value) == "_neu_im_bericht(b['eintraege'])"):
            _zuw = _n.lineno
        if (isinstance(_n, _ast.For) and any(isinstance(c, _ast.Call) and getattr(c.func, "id", "") == "einteilen"
                                             for c in _ast.walk(_n))):
            _schleife = _n.lineno if _schleife is None else min(_schleife, _n.lineno)
    pruefe(_zuw is not None and _schleife is not None and _zuw < _schleife,
           "Q14: abgleichen setzt neu_im_bericht aus dem Bericht VOR der Einteilung (Zeile %r < %r)" % (_zuw, _schleife))
    cache_k(uebersetzung(NR_TXT) + b"0" * 4000, pfad=NR_CACHE)
    pruefe(g9d("neu", NR_CACHE) is None, "Kernel: nicht reproduzierbar, Groesse weicht ueber 1 % ab – NICHT erklaert")
    cache_k(uebersetzung(PROF_TXT)[:-1] + b"X", pfad=K_CACHE)
    pruefe(g9d("neu", K_CACHE) is None,
           "Kernel: reproduzierbares Profil mit gleich grossem fremdem Inhalt NICHT erklaert (kein Groessen-Durchlass)")
    cache_k(uebersetzung(PROF_TXT))
    # Ordner und Merkmalsliste
    os.chmod(W / K_ORDNER.lstrip("/"), 0o700)
    pruefe(g9d("neu", K_ORDNER, "d") == "AppArmor-Cache-Ordner des laufenden Kernels", "Kernel: neuer Cache-Ordner (0700) erklaert")
    os.chmod(W / K_ORDNER.lstrip("/"), 0o755)
    pruefe(g9d("neu", K_ORDNER, "d") is None, "Kernel: Cache-Ordner mit Rechten fuer andere NICHT erklaert")
    os.chmod(W / K_ORDNER.lstrip("/"), 0o700)
    pruefe(g9d("neu", "/var/cache/apparmor/979b3ac6.0", "d") is None, "Kernel: fremder Cache-Ordner NICHT erklaert")
    schreibe(K_ORDNER + "/.features", "caps {mask {chown}\n}\n", 0o644)
    pruefe(g9d("neu", K_ORDNER + "/.features") == "AppArmor-Merkmalsliste des laufenden Kernels",
           "Kernel: .features im Ordner des laufenden Kernels erklaert")
    os.chmod(W / (K_ORDNER + "/.features").lstrip("/"), 0o664)
    pruefe(g9d("neu", K_ORDNER + "/.features") is None, "Kernel: .features gruppenbeschreibbar NICHT erklaert")
    os.chmod(W / (K_ORDNER + "/.features").lstrip("/"), 0o644)
    pruefe(g9d("geaendert", K_ORDNER + "/.features") is None, "Kernel: geaenderte .features NICHT erklaert")
    schreibe("/var/cache/apparmor/979b3ac6.0/.features", "caps {}\n", 0o644)
    pruefe(g9d("neu", "/var/cache/apparmor/979b3ac6.0/.features") is None, "Kernel: .features in fremdem Ordner NICHT erklaert")
    # Parser fehlt oder scheitert: nichts erklaert (fail-closed)
    (W / A.APPARMOR_PARSER.lstrip("/")).unlink()
    pruefe(g9d("neu", K_CACHE) is None and g9d("neu", K_ORDNER, "d") is None,
           "Kernel: ohne apparmor_parser weder Cache noch Ordner erklaert")
    schreibe(A.APPARMOR_PARSER, "#!/bin/sh\necho %s\nexit 1\n" % K_ORDNER, 0o755)
    pruefe(g9d("neu", K_CACHE) is None and g9d("neu", K_ORDNER, "d") is None,
           "Kernel: Parser mit Fehlercode erklaert nichts")
    (W / "var/cache/apparmor/kein-hash").mkdir(exist_ok=True)
    os.chmod(W / "var/cache/apparmor/kein-hash", 0o700)
    schreibe(A.APPARMOR_PARSER, "#!/bin/sh\necho /var/cache/apparmor/kein-hash\n", 0o755)
    pruefe(g9d("neu", "/var/cache/apparmor/kein-hash", "d") is None,
           "Kernel: Parser nennt einen Ordner ohne Merkmals-Abdruck – NICHT erklaert")
    schreibe(A.APPARMOR_PARSER, PARSER_SH, 0o755)
    # Mit Paket-Update bleibt die bisherige Regel (ohne Uebersetzung)
    pruefe((g9c("neu", K_CACHE) or "") == "AppArmor-Cache des Profils aus lo-common",
           "Kernel: mit Paket-Update weiter die bisherige Erklaerung")

    # Entfernt: das alte Profil verschwand mit dem Update (mv_conffile)
    ALT_LOKAL, ALT_CACHE = "/etc/apparmor.d/local/usr.lib.lo.prog", "/var/cache/apparmor/979b3ac6.0/usr.lib.lo.prog"
    pruefe((g9c("entfernt", ALT_LOKAL) or "").startswith("AppArmor-lokale Zusatzdatei des mit lo-common entfernten"),
           "AppArmor: Zusatzdatei des umbenannten Profils als entfernt erklaert (%r)" % g9c("entfernt", ALT_LOKAL))
    pruefe((g9c("entfernt", ALT_CACHE) or "").startswith("AppArmor-Cache des mit lo-common"),
           "AppArmor: Cache des umbenannten Profils als entfernt erklaert")
    pruefe(g9c("entfernt", ALT_LOKAL, ku) is None, "AppArmor: entfernt ohne Paket-Update NICHT erklaert")
    pruefe(g9c("entfernt", LOKAL) is None, "AppArmor: Zusatzdatei eines noch vorhandenen Profils entfernt – NICHT erklaert")
    pruefe(g9c("entfernt", "/etc/apparmor.d/local/nie-gewesen") is None,
           "AppArmor: entfernt ohne Profil in der Basis NICHT erklaert")
    schreibe(ALT_PROF, PROF_TXT)
    pruefe(g9c("entfernt", ALT_LOKAL) is None, "AppArmor: altes Profil liegt noch auf der Platte – NICHT erklaert")
    (W / ALT_PROF.lstrip("/")).unlink()
    (W / PROF.lstrip("/")).unlink()
    pruefe(g9c("entfernt", LOKAL, dict(kg, basis=dict(BAS9C, pfade={PROF: "lo-common"}))) is None,
           "AppArmor: Profil fehlt auf der Platte, steht aber noch in dpkg – NICHT erklaert")
    schreibe(PROF, PROF_TXT)

    # ── 10. Broker-Kopie gegen IHREN signierten Commit (ECHT 28.11.2026) ────
    # Die Kopie stand auf 0bf8bbba, /opt/jarvis auf 98096c1c; verglichen wurde
    # gegen den zweiten, und jede dazwischen geaenderte Datei war "offen".
    # Steht als letzter Abschnitt: er setzt die Spitze der Quelle weiter.
    print("[10] Broker-Kopie gegen ihren eigenen signierten Commit")
    C_A = git("rev-parse", "HEAD").stdout.strip()
    CODE_B = "print('signiert, neuer Stand')\n"
    (quelle / "backend" / "x.py").write_text(CODE_B)
    (quelle / "deploy" / "lauf.sh").unlink()
    git("add", "-A")
    r = git("-c", "user.name=Pruef", "-c", "user.email=pruef@beispiel.de", "-c", "gpg.format=ssh",
            "-c", "user.signingkey=%s" % schluessel, "commit", "-q", "-S", "-m", "neuer signierter Stand")
    if r.returncode != 0:
        abbruch("zweiter signierter Commit nicht moeglich: %s" % (r.stderr or r.stdout)[-300:])
    C_B = git("rev-parse", "HEAD").stdout.strip()
    KO = "/usr/local/lib/jarvis-broker"
    schreibe(KO + "/backend/x.py", CODE)
    schreibe(KO + "/deploy/lauf.sh", SKRIPT, 0o755)

    def stand10(commit):
        schreibe(KO + "/STAND", json.dumps({"quelle": "github", "commit": commit, "branch": "master"}))
        return A.kontext_laden(JETZT - 86400)

    def g10(kk, pfad, art="geaendert", attrs="f >b... mc..H.. ."):
        return A.einteilen({"art": art, "attrs": attrs, "pfad": pfad}, kk)

    k10 = stand10(C_A)
    if k10.get("baum_info") != C_B[:12] or (k10.get("kopie") or {}).get("info") != C_A[:12]:
        abbruch("Positivkontrolle: Spitze %s / Kopie %s statt %s / %s"
                % (k10.get("baum_info"), (k10.get("kopie") or {}).get("info"), C_B[:12], C_A[:12]))
    pruefe((g10(k10, KO + "/backend/x.py") or "").startswith("Jarvis-Stand"),
           "Kopie byteweise auf ihrem signierten Commit (aelter als die Spitze): erklaert")
    pruefe(g10(k10, KO + "/STAND", attrs="f >.... mc..H.. .") == "Jarvis-Stand (Installationsvermerk)",
           "STAND mit dem signierten Commit der Kopie: erklaert")
    pruefe(g10(k10, KO + "/deploy/lauf.sh", art="entfernt", attrs="f------------------") is None,
           "Kopie verliert eine Datei IHRES Commits: nicht erklaert (die Spitze hat sie nicht mehr)")
    pruefe(g10(k10, "/opt/jarvis/backend/x.py") is None,
           "/opt/jarvis weiter gegen die Spitze: Inhalt des alten Commits nicht erklaert")
    schreibe("/opt/jarvis/backend/x.py", CODE_B)
    pruefe((g10(k10, "/opt/jarvis/backend/x.py") or "").startswith("Jarvis-Stand"),
           "/opt/jarvis mit dem Inhalt der Spitze: erklaert")
    schreibe("/opt/jarvis/backend/x.py", CODE)
    pruefe((g10(k10, A.QUELLE + "/backend/x.py") or "").startswith("Jarvis-Stand"),
           "die Quelle selbst weiter gegen ihre Spitze: erklaert")
    schreibe(KO + "/backend/x.py", CODE_B)
    pruefe(g10(k10, KO + "/backend/x.py") is None,
           "Kopie mit Inhalt der Spitze, STAND aber auf dem alten Commit: nicht erklaert")
    pruefe(A.warum_offen({"art": "geaendert", "attrs": "f >b... mc..H.. .", "pfad": KO + "/backend/x.py"}, k10)
           == "weicht vom signierten Stand der Broker-Kopie ab (%s)" % C_A[:12], "Grund nennt den Commit der Kopie")
    schreibe(KO + "/backend/x.py", CODE)
    # Unsignierter Commit (liegt in der Quelle, Spitze bleibt)
    C_U = git("-c", "user.name=Pruef", "-c", "user.email=pruef@beispiel.de",
              "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "unsigniert").stdout.strip()
    if len(C_U) != 40:
        abbruch("unsignierter Commit nicht anlegbar")
    k10u = stand10(C_U)
    pruefe((k10u.get("kopie") or {}).get("baum") is None and "nicht signiert" in str((k10u.get("kopie") or {}).get("grund")),
           "unsignierter Commit der Kopie: kein Baum, Grund genannt (%s)" % (k10u.get("kopie") or {}).get("grund"))
    pruefe(g10(k10u, KO + "/STAND", attrs="f >.... mc..H.. .") is None, "STAND auf unsigniertem Commit: nicht erklaert")
    pruefe(g10(k10u, KO + "/backend/x.py") is None, "Kopie auf unsigniertem Commit: nicht gegen ihn erklaert")
    pruefe("nicht signiert" in A.warum_offen({"art": "geaendert", "attrs": "f >b... mc..H.. .",
                                              "pfad": KO + "/backend/x.py"}, k10u), "…und der Grund steht in der Durchsicht")
    k10n = stand10("0" * 40)
    pruefe((k10n.get("kopie") or {}).get("baum") is None and g10(k10n, KO + "/backend/x.py") is None,
           "Commit, den die Quelle nicht kennt: nichts erklaert")
    k10g = stand10("HEAD~1")
    pruefe("keinen gueltigen Commit" in str((k10g.get("kopie") or {}).get("grund"))
           and g10(k10g, KO + "/STAND", attrs="f >.... mc..H.. .") is None,
           "STAND mit Revisionsausdruck statt Commit-Kennung: abgewiesen")
    k10b = stand10(C_B)
    pruefe(not k10b.get("kopie") and g10(k10b, KO + "/backend/x.py") is None,
           "Kopie auf der Spitze: wie bisher gegen die Spitze (alter Inhalt nicht erklaert)")
    # Wirkung ueber den ganzen Abgleich
    stand10(C_A)
    schreibe("/var/lib/aide/aide.db", b"ALTER STAND", 0o600)
    setze_bericht([("geaendert", "f >b... mc..H.. .", KO + "/backend/x.py"),
                   ("geaendert", "f >.... mc..H.. .", KO + "/STAND")])
    neuer_stand(b"NEUER STAND 10")
    z10 = A.abgleichen()
    pruefe(z10.get("zustand") == "uebernommen" and z10.get("kopie") == C_A[:12],
           "Abgleich: Kopie auf ihrem Commit erklaert und uebernommen (%s, Kopie %s)"
           % (z10.get("zustand"), z10.get("kopie")))
    A._gemeldet_schreiben(None)

    # ── 11. Arbeitsstand auf einem Entwicklungsserver (DEV 02.12.2026) ───────
    # Fuenf noch nicht eingecheckte Dateien loesten nachts eine Mail aus. Auf
    # einem Entwicklungsserver bleiben sie offen, aber ohne Mail – alles andere
    # wird weiter gemailt, und ohne QUELLE=lokal aendert sich nichts.
    print("[11] Arbeitsstand eines Entwicklungsservers: offen, aber keine Mail")
    KONF = "/etc/jarvis/broker.conf"
    GEAEND = "f >b... mc..H.. ."
    NEU_F = "f++++++++++++++++++"
    schreibe(KO + "/STAND", json.dumps({"quelle": "github", "commit": C_B, "branch": "master"}))
    schreibe("/opt/jarvis/backend/x.py", "print('Arbeitsstand')\n")
    schreibe("/opt/jarvis/data/neu.json", "{}")
    schreibe("/opt/jarvis/venv/neu.py", "x\n")
    schreibe("/usr/bin/fremd11", "fremd\n", 0o755)

    def lauf11(eintraege, konf="QUELLE=lokal\n", modus=0o644):
        if konf is None:
            (W / KONF.lstrip("/")).unlink(missing_ok=True)
        else:
            schreibe(KONF, konf, modus)
        schreibe("/var/lib/aide/aide.db", b"ALTER STAND", 0o600)
        setze_bericht(eintraege)
        neuer_stand(b"NEUER STAND 11")
        return A.abgleichen()

    def mail11(z):
        """Ginge (ohne Urteil der KI-Pruefung) eine Mail hinaus?"""
        A._gemeldet_schreiben(None)
        if (z.get("ki") or {}).get("stand") == "wartet":
            A._ki_beenden(z, {"stand": "fehler", "grund": "Test"})
        return A.meldung_noetig(z)[0]

    ARB = [("geaendert", GEAEND, "/opt/jarvis/backend/x.py"), ("neu", NEU_F, "/opt/jarvis/backend/y.py")]
    z = lauf11(ARB, None)
    pruefe(z.get("offen_anzahl") == 2 and z.get("arbeitsstand") == 0 and mail11(z),
           "Positivkontrolle: ohne broker.conf werden beide Eintraege gemailt")
    pruefe(mail11(lauf11(ARB, "QUELLE=github\n")), "QUELLE=github (Produktion): Mail wie bisher")
    pruefe(mail11(lauf11(ARB, "QUELLE=lokal\nQUELLE=github\n")), "die letzte QUELLE-Zeile gilt: Mail")
    pruefe(mail11(lauf11(ARB, "QUELLE=lokal\n", 0o666)), "fremd beschreibbare broker.conf zaehlt nicht: Mail")
    z = lauf11(ARB)
    pruefe(z.get("zustand") == "offen" and z.get("offen_anzahl") == 2 and lies("/var/lib/aide/aide.db") == b"ALTER STAND",
           "Entwicklungsserver: beide bleiben OFFEN, nichts uebernommen")
    pruefe(z.get("arbeitsstand") == 2 and not mail11(z), "…aber keine Mail (%s Arbeitsstand)" % z.get("arbeitsstand"))
    pruefe(all(str(o.get("warum", "")).startswith("Arbeitsstand") for o in z.get("offen") or [{}]),
           "die Durchsicht nennt sie Arbeitsstand")
    # Gemischt: der fremde Eintrag wird gemailt, und nur er
    z = lauf11(ARB + [("neu", NEU_F, "/usr/bin/fremd11")])
    betreff, text = A.mail_text(z, "de") or ("", "")
    pruefe(z.get("arbeitsstand") == 2 and mail11(z) and "fremd11" in text and "x.py" not in text and "y.py" not in text,
           "mit einem fremden Eintrag daneben: Mail, und nur er steht darin")
    pruefe("1" in betreff and "3" not in betreff, "Betreff zaehlt den Arbeitsstand nicht mit (%s)" % betreff)
    pruefe(str(((z.get("offen") or [{}])[0]).get("pfad")) == "/usr/bin/fremd11",
           "die Durchsicht stellt den echten Befund vor den Arbeitsstand")
    # Was NIE Arbeitsstand ist
    for was, eintrag in (
            ("geaenderter Eigentuemer", ("geaendert", "f >b.u. mc..H.. .", "/opt/jarvis/backend/x.py")),
            ("neue Datei in venv/", ("neu", NEU_F, "/opt/jarvis/venv/neu.py")),
            ("die signierte Quelle selbst", ("neu", NEU_F, A.QUELLE + "/backend/fremd.py")),
            ("gebaute AI-Maus-Anwendung", ("neu", NEU_F, A.AIMOUSE_EXE))):
        schreibe(A.QUELLE + "/backend/fremd.py", "x\n")
        z = lauf11([eintrag])
        pruefe(z.get("offen_anzahl") == 1 and z.get("arbeitsstand") == 0 and mail11(z), was + ": weiter mit Mail")
    (W / A.QUELLE.lstrip("/") / "backend/fremd.py").unlink()
    # data/ steht im echten Stand (Vorlagen), im Sandkasten nicht – hier ergaenzt
    k11 = A.kontext_laden(JETZT - 86400)
    k11["baum"] = dict(k11["baum"] or {}, **{"data/vorlage.md": "0" * 40})
    pruefe(A._arbeitsstand({"art": "neu", "attrs": NEU_F, "pfad": "/opt/jarvis/backend/y.py"}, k11)
           and not A._arbeitsstand({"art": "neu", "attrs": NEU_F, "pfad": "/opt/jarvis/data/neu.json"}, k11),
           "neue Datei in data/ (Betriebsdaten): weiter mit Mail")
    os.chmod(W / "opt/jarvis/backend/y.py", 0o4755)
    pruefe(mail11(lauf11([ARB[1]])), "neue Datei mit s-Bit: weiter mit Mail")
    os.chmod(W / "opt/jarvis/backend/y.py", 0o644)
    # Rechte: scp setzt 664 auf 644 (DEV 03.12.2026: eine solche Datei neben 143
    # stillen loeste die Mail aus). Uebliche Code-Rechte ja, alles andere nein.
    RECHTE = [("geaendert", "f >.p.. mc..HA. .", "/opt/jarvis/backend/x.py")]
    for modus, still in ((0o644, True), (0o755, True), (0o666, False), (0o4755, False), (0o600, False)):
        os.chmod(W / "opt/jarvis/backend/x.py", modus)
        z = lauf11(RECHTE)
        pruefe(z.get("offen_anzahl") == 1 and mail11(z) is not still,
               "Arbeitsstand mit Rechten %04o: %s" % (modus, "offen, keine Mail" if still else "weiter mit Mail"))
    os.chmod(W / "opt/jarvis/backend/x.py", 0o644)
    # Broker-Kopie: nur solange sie genau die installierte ist
    schreibe(KO + "/backend/x.py", "print('Arbeitsstand')\n")
    schreibe(KO + "/STAND", json.dumps({"quelle": "lokal", "commit": "", "hash": A._kopie_hash(W / KO.lstrip("/"))}))
    KOP = [("geaendert", GEAEND, KO + "/backend/x.py")]
    z = lauf11(KOP)
    pruefe(z.get("arbeitsstand") == 1 and not mail11(z), "Broker-Kopie aus dem Arbeitsstand, Hash stimmt: keine Mail")
    schreibe(KO + "/backend/x.py", "print('nachtraeglich geaendert')\n")
    z = lauf11(KOP)
    pruefe(z.get("arbeitsstand") == 0 and mail11(z), "Broker-Kopie nach der Installation geaendert: Mail")
    A._gemeldet_schreiben(None)

    # ── 12. Journal nach hartem Neustart (DEV 03.12.2026) ────────────────────
    print("[12] Journal nach hartem Neustart")
    JD = "/var/log/journal/" + "a0" * 16
    J = JD + "/system@000661a2c858deb9-643716a578269d2c.journal~"
    schreibe(J, b"LPKSHHRH" + b"\0" * 64, 0o640)
    pruefe(g6("neu", NEU_F, J) == "Journal nach hartem Neustart", "beiseitegelegte Journaldatei: erklaert")
    JU = JD + "/user-1001@000661a33b368702-bc35f3b263c78c83.journal~"
    schreibe(JU, b"LPKSHHRH" + b"\0" * 64, 0o640)
    pruefe(g6("neu", NEU_F, JU) is not None, "…auch die eines Benutzers")
    pruefe(g6("entfernt", "f------------------", JD + "/system@000661a2c858deb9-643716a578269d2d.journal~") is not None,
           "von journald aufgeraeumt: erklaert (wie Debians Regel fuer archivierte Journale)")
    schreibe(J, b"#!/bin/sh\nboese\n", 0o640)
    pruefe(g6("neu", NEU_F, J) is None, "Name passt, aber keine Journaldatei: nicht erklaert")
    schreibe(J, b"LPKSHHRH" + b"\0" * 64, 0o750)
    pruefe(g6("neu", NEU_F, J) is None, "ausfuehrbar: nicht erklaert")
    schreibe(JD + "/fremd.journal~", b"LPKSHHRH", 0o640)
    pruefe(g6("neu", NEU_F, JD + "/fremd.journal~") is None, "anderer Name: nicht erklaert")

    # ── 13. Eingriffe von Hand mit Vermerk (DEV/ECHT 03.12.2026) ─────────────
    print("[13] Eingriffe von Hand: vermerkt = erledigt, Zugang und Pruefung zur Kenntnis")
    HA_M = importlib.import_module("backend.hand_aenderung")
    if str(HA_M._p("/x")) != str(W) + "/x":
        abbruch("hand_aenderung benutzt die Sandkasten-Wurzel nicht")
    # Der Dienst des Ausgangsfilters heisst seit 2026-12-08 ausgangsfilter.service (ohne jarvis-)
    pruefe(all(HA_M.IMMER_MELDEN.search(p_) for p_ in (
        "/etc/systemd/system/ausgangsfilter.service",
        "/etc/systemd/system/multi-user.target.wants/ausgangsfilter.service",
        "/etc/systemd/system/jarvis-ausgang.service")),
        "Einheiten des Ausgangsfilters (auch unter neuem Namen) gehen immer zur Kenntnis")
    pruefe(not HA_M.IMMER_MELDEN.search("/etc/systemd/system/ausgangsfilterx.service"),
           "aehnlicher Name ohne Trenner: nicht erfasst")

    def hand(*pfade, befehl, grund="Testeingriff im Waechter"):
        """Das Werkzeug wirklich ausfuehren (eigener Prozess, wie auf dem Server)."""
        return subprocess.run([sys.executable, HA_M.__file__, grund, *pfade, "--", "sh", "-c", befehl],
                              capture_output=True, text=True, env=dict(os.environ, JARVIS_AIDE_WURZEL=str(W)))

    def s(text):
        return hashlib.sha256(text.encode()).hexdigest()

    def lauf13(eintraege, details=None, konf="QUELLE=lokal\n"):
        schreibe(KONF, konf)
        schreibe("/var/lib/aide/aide.db", b"ALTER STAND", 0o600)
        basis_alt()     # jede Uebernahme setzt den Vergleichsstand neu
        schreibe("/var/log/aide/aide.log", mit_details(eintraege, {p: (b64(a), b64(b)) for p, (a, b) in (details or {}).items()}))
        neuer_stand(b"NEUER STAND 13")
        return A.abgleichen()

    def basis_alt():
        """Vergleichsstand von gestern – sonst laegen die Eingriffe davor."""
        b_ = A.basis_lesen() or {}
        if b_:
            b_["zeit"] = JETZT - 86400
            with gzip.open(W / A.BASIS.lstrip("/"), "wt", encoding="utf-8") as f_:
                json.dump(b_, f_)
        os.utime(W / "var/lib/aide/aide.db", (JETZT - 86400, JETZT - 86400))

    basis_alt()
    G = "/etc/default/grub13"
    GE = [("geaendert", "f =.... mci.H.. .", G)]
    schreibe(G, "TIMEOUT=0\n")
    z = lauf13(GE, {G: (s("TIMEOUT=0\n"), s("TIMEOUT=5\n"))})
    pruefe(z.get("arbeitsstand") == 0 and mail11(z), "Positivkontrolle: ohne Vermerk wird der Eingriff gemailt")
    r = hand(G, befehl="echo TIMEOUT=5 > %s" % (W / G.lstrip("/")), grund="GRUB-Wartezeit 5 s (D6)")
    pruefe(r.returncode == 0 and lies(G) == b"TIMEOUT=5\n", "Werkzeug fuehrt den Befehl aus (Exit %s, %s)" % (r.returncode, r.stderr.strip()[:80]))
    z = lauf13(GE, {G: (s("TIMEOUT=0\n"), s("TIMEOUT=5\n"))})
    v = (z.get("vermerkt") or [{}])[0]
    pruefe(z.get("zustand") == "uebernommen" and z.get("offen_anzahl") == 0 and lies("/var/lib/aide/aide.db") == b"NEUER STAND 13",
           "mit Vermerk: nichts offen, Stand uebernommen (%s)" % z.get("zustand"))
    pruefe(v.get("grund") == "GRUB-Wartezeit 5 s (D6)" and v.get("pfade") == [G] and v.get("n") == 1 and not v.get("heikel"),
           "…Grund und Pfad bleiben nachlesbar (%s)" % v)
    pruefe(not mail11(z), "Entwicklungsserver: keine Mail")
    z = lauf13(GE, {G: (s("TIMEOUT=0\n"), s("TIMEOUT=5\n"))}, "QUELLE=github\n")
    pruefe(z.get("zustand") == "uebernommen" and not mail11(z) and A.mail_text(z, "de") is None,
           "Produktion genauso: uebernommen, keine Mail")
    z = lauf13(GE + [("neu", NEU_F, "/usr/bin/fremd11")], {G: (s("TIMEOUT=0\n"), s("TIMEOUT=5\n"))}, "QUELLE=github\n")
    pruefe([o_["pfad"] for o_ in z.get("offen") or []] == ["/usr/bin/fremd11"] and mail11(z)
           and "grub13" not in (A.mail_text(z, "de") or ("", "grub13"))[1],
           "mit einem fremden Eintrag daneben: nur der steht in Liste und Mail")
    # Fremder Eingriff davor oder danach reisst die Kette
    z = lauf13(GE, {G: (s("fremd davor\n"), s("TIMEOUT=5\n"))})
    pruefe(mail11(z), "fremder Stand VOR dem Eingriff: Mail")
    z = lauf13(GE, {G: (s("TIMEOUT=0\n"), s("fremd danach\n"))})
    pruefe(mail11(z), "fremder Stand NACH dem Eingriff: Mail")
    z = lauf13(GE)
    pruefe(mail11(z), "Inhalt geaendert, Pruefsummen fehlen im Bericht: Mail")
    # Rechte: der Pfad muss noch genau so dastehen
    GR = [("geaendert", "f =.p.. mci.H.. .", G)]
    z = lauf13(GR, {G: (s("TIMEOUT=0\n"), s("TIMEOUT=5\n"))})
    pruefe(not mail11(z), "Positivkontrolle: Rechte wie vermerkt")
    os.chmod(W / G.lstrip("/"), 0o646)
    z = lauf13(GR, {G: (s("TIMEOUT=0\n"), s("TIMEOUT=5\n"))})
    pruefe(mail11(z), "Rechte nach dem Eingriff von anderen geaendert: Mail")
    # Neu, entfernt, Verweis, Verzeichnis
    S13 = "/root/sicherung13.tgz"
    NE = [("neu", NEU_F, S13)]
    hand(S13, befehl="echo x > %s" % (W / S13.lstrip("/")))
    pruefe(not mail11(lauf13(NE)), "neue Datei, vermerkt: keine Mail")
    schreibe(S13, "ausgetauscht\n")
    pruefe(mail11(lauf13(NE)), "neue Datei danach ausgetauscht: Mail")
    UNIT = "/etc/systemd/system/multi-user.target.wants/tunnel13.service"
    (W / UNIT.lstrip("/")).parent.mkdir(parents=True, exist_ok=True)
    os.symlink("/etc/systemd/system/tunnel13.service", W / UNIT.lstrip("/"))
    EN = [("entfernt", "l------------------", UNIT)]
    pruefe(mail11(lauf13(EN)), "Positivkontrolle: entfernter Startverweis ohne Vermerk: Mail")
    hand("/etc/systemd/system", befehl="rm %s" % (W / UNIT.lstrip("/")), grund="Tunnel abgeschaltet (B15)")
    z = lauf13(EN)
    pruefe(not mail11(z) and (z.get("vermerkt") or [{}])[0].get("grund") == "Tunnel abgeschaltet (B15)",
           "entfernter Startverweis, ueber das VERZEICHNIS vermerkt: keine Mail, Grund genannt")
    # Zugang und Pruefung: nie still, auch nicht mit Vermerk
    for p_ in ("/etc/sudoers.d/x13", "/root/.ssh/authorized_keys", "/etc/aide/aide.conf.d/x13", "/etc/jarvis/broker.conf.x13",
               "/etc/systemd/system/multi-user.target.wants/auditd.service"):
        (W / p_.lstrip("/")).parent.mkdir(parents=True, exist_ok=True)
        hand(p_, befehl="echo x > %s" % (W / p_.lstrip("/")), grund="heikler Eingriff 13")
        z = lauf13([("neu", NEU_F, p_)], konf="QUELLE=github\n")
        betreff, text = A.mail_text(z, "de") or ("", "")
        pruefe(z.get("zustand") == "uebernommen" and mail11(z) and "nichts zu tun" in betreff
               and "heikler Eingriff 13" in text and p_ in text,
               "%s: uebernommen, aber zur Kenntnis gemeldet, mit Grund" % p_)
    SU = "/usr/local/bin/s13"
    (W / SU.lstrip("/")).parent.mkdir(parents=True, exist_ok=True)
    hand(SU, befehl="echo x > {0}; chmod 4755 {0}".format(W / SU.lstrip("/")))
    pruefe(mail11(lauf13([("neu", NEU_F, SU)])), "vermerkte Datei mit s-Bit: trotzdem Mail")
    # Zusammen mit dem Broker: Hand -> Broker an derselben Datei
    AC = "/etc/jarvis/ausgang.conf"
    schreibe(AC, "eins\n", 0o600)
    hand(AC, befehl="echo zwei > %s" % (W / AC.lstrip("/")))
    with ED.schreibt(W / AC.lstrip("/")):
        schreibe(AC, "drei\n", 0o600)
    ACE = [("geaendert", "f >.... mc..H.. .", AC)]
    pruefe(not mail11(lauf13(ACE, {AC: (s("eins\n"), s("drei\n"))})), "erst Hand, dann Broker: Kette traegt")
    pruefe(mail11(lauf13(ACE, {AC: (s("null\n"), s("drei\n"))})), "…aber nicht von einem fremden Anfang")
    # Aufruf
    pruefe(hand(G, befehl="exit 7").returncode == 7, "Exit-Code des Befehls wird durchgereicht")
    r = hand(G, befehl="echo halb > %s; exit 3" % (W / G.lstrip("/")))
    pruefe(r.returncode == 3 and (HA_M.lesen().get(G) or [{}])[-1].get("nachher") == HA_M.zustand(G),
           "gescheiterter Befehl: was er geaendert hat, ist trotzdem vermerkt")
    pruefe(hand("relativ", befehl="true").returncode == 2 and hand(G, befehl="true", grund="kurz").returncode == 2,
           "ohne absoluten Pfad oder ohne echten Grund: abgelehnt")
    vor_ = lies(G)
    hand("/", befehl="echo weg > %s" % (W / G.lstrip("/")))
    pruefe(lies(G) == vor_, "Pfad '/' abgelehnt, der Befehl lief NICHT")
    # Ein Auftrag ueber viele Dateien ist EINE Zeile, und er kommt nur einmal
    VIELE = ["/etc/systemd/system/d4-%d.conf" % i for i in range(30)]
    for p_ in VIELE[:15]:
        hand(p_, befehl="echo x > %s" % (W / p_.lstrip("/")), grund="Umzug mit vielen Dateien")
    hand("/etc/systemd/system", "/etc/sudoers.d", befehl="for i in $(seq 15 29); do echo x > %s/etc/systemd/system/d4-$i.conf; done;"
         " echo x > %s/etc/sudoers.d/d4" % (W, W), grund="Umzug mit vielen Dateien")
    z = lauf13([("neu", NEU_F, p_) for p_ in VIELE + ["/etc/sudoers.d/d4"]], konf="QUELLE=github\n")
    text = (A.mail_text(z, "de") or ("", ""))[1]
    pruefe(len(z.get("vermerkt") or []) == 1 and z["vermerkt"][0]["n"] == 31 and text.count("Umzug mit vielen Dateien") == 1
           and "/etc/sudoers.d/d4" in text and "d4-3.conf" not in text,
           "31 Dateien eines Auftrags: eine Zeile, nur der heikle Pfad genannt")
    noetig, stand = A.meldung_noetig(dict(z, zustand="offen", abdruecke=["x"]))
    A._gemeldet_schreiben(stand)
    pruefe(noetig and not A.meldung_noetig(z)[0], "stand der Eingriff schon in einer Mail, kommt er nicht noch einmal")
    A._gemeldet_schreiben(None)
    # Ein Vermerk von VOR dem Vergleichsstand traegt nichts mehr
    reg = HA_M.lesen()
    for liste_ in reg.values():
        for u_ in liste_:
            u_["zeit"] = JETZT - 10 * 86400
    schreibe(HA_M.REGISTER, json.dumps(reg), 0o600)
    pruefe(mail11(lauf13(EN)), "Vermerk aelter als der Vergleichsstand: Mail")
    A._gemeldet_schreiben(None)

    # ── 14. Laufzeit des Servers ohne Debian-Regel (ECHT 04.12.2026) ─────────
    print("[14] Laufzeit des Servers ohne Debian-Regel")
    k14 = kontext()
    k14["basis_zeit"] = JETZT - 86400

    def g14(art, attrs, pfad):
        return A.einteilen({"art": art, "attrs": attrs, "pfad": pfad}, k14)

    ZERT = "/etc/ssl/zert14/server.key"
    schreibe(ZERT, "x", 0o600)
    pruefe(g14("geaendert", "f =.... .ci.... .", ZERT) is not None, "umgezogen (neue Inode), Pruefsumme verglichen und gleich: erklaert")
    pruefe(g14("geaendert", "f =.... .ci.  . .", ZERT) is None and g14("geaendert", "f  .... .ci     .", ZERT) is None,
           "Pruefsumme NICHT verglichen: nicht erklaert")
    pruefe(g14("geaendert", "f =.... .ci.H.. .", ZERT) is None, "Inhalt anders: nicht erklaert")
    pruefe(g14("geaendert", "f =.p.. .ci.... .", ZERT) is None, "Rechte anders: nicht erklaert")
    NEU_D = "d++++++++++++++++++"
    Q = "/var/spool/postfix/deferred/0"
    (W / Q.lstrip("/")).mkdir(parents=True, exist_ok=True)
    os.chmod(W / Q.lstrip("/"), 0o700)
    schreibe(Q + "/08279144423", "mail", 0o700)
    pruefe(g14("neu", NEU_D, Q) is not None and g14("neu", NEU_F, Q + "/08279144423") is not None
           and g14("entfernt", "f------------------", "/var/spool/postfix/defer/1/18C6F144447") is not None,
           "Warteschlange von Postfix: Ordner, Mail und Abgang erklaert")
    schreibe(Q + "/08279144424", "mail", 0o755)
    schreibe(Q + "/boese.sh", "x", 0o700)
    schreibe("/var/spool/postfix/bin/08279144423", "x", 0o700)
    pruefe(g14("neu", NEU_F, Q + "/08279144424") is None and g14("neu", NEU_F, Q + "/boese.sh") is None
           and g14("neu", NEU_F, "/var/spool/postfix/bin/08279144423") is None,
           "fuer alle lesbar, anderer Name, anderer Ordner: nicht erklaert")
    schreibe("/etc/postfix/master.cf", "defer unix - - y - 0 bounce\n")
    schreibe("/var/spool/postfix/pid/unix.defer", "", 0o600)
    schreibe("/var/spool/postfix/pid/unix.fremd", "", 0o600)
    pruefe(g14("neu", NEU_F, "/var/spool/postfix/pid/unix.defer") is not None
           and g14("neu", NEU_F, "/var/spool/postfix/pid/unix.fremd") is None, "PID-Datei: nur ein Dienst aus master.cf")
    GE14 = "f >.... mc..H.. ."
    schreibe("/home/wer/.bash_history", "ls\n", 0o600)
    schreibe("/home/wer/.bashrc", "ls\n", 0o644)
    pruefe(g14("geaendert", GE14, "/home/wer/.bash_history") == "Verlauf der Shell"
           and g14("geaendert", GE14, "/home/wer/.bashrc") is None, "Verlauf der Shell ja, .bashrc nein")
    os.chmod(W / "home/wer/.bash_history", 0o700)
    pruefe(g14("geaendert", GE14, "/home/wer/.bash_history") is None, "Verlauf ausfuehrbar: nicht erklaert")
    # Audit-Regeln: gegen das ECHTE augenrules nachgebaut (Reihenfolge, -D/-b/-f/-e)
    schreibe("/etc/audit/rules.d/50-haertung.rules", "## Kopf\n\n-w /etc/ssh/ -p wa -k sshd\n-e 1\n", 0o640)
    schreibe("/etc/audit/rules.d/7-frueh.rules", "-w /etc/sudoers -p wa\n", 0o640)
    schreibe("/etc/audit/rules.d/audit.rules", "-D\n-b 8192\n\n--backlog_wait_time 60000\n-f 1\n", 0o640)
    SOLL14 = ("## This file is automatically generated from /etc/audit/rules.d\n-D\n-b 8192\n-f 1\n"
              "-w /etc/sudoers -p wa\n-w /etc/ssh/ -p wa -k sshd\n--backlog_wait_time 60000\n-e 1\n")
    schreibe(A.AUDIT_REGELN, SOLL14, 0o640)
    pruefe(g14("geaendert", GE14, A.AUDIT_REGELN) is not None, "audit.rules ist genau die Zusammenfassung von rules.d: erklaert")
    schreibe(A.AUDIT_REGELN, SOLL14.replace("-w /etc/sudoers -p wa\n", ""), 0o640)
    pruefe(g14("geaendert", GE14, A.AUDIT_REGELN) is None, "eine Regel fehlt: nicht erklaert")
    schreibe(A.AUDIT_REGELN + ".prev", "alt\n", 0o640)
    pruefe(g14("geaendert", GE14, A.AUDIT_REGELN + ".prev") is not None, "vorige Fassung (wird nicht geladen): erklaert")
    pruefe(g14("entfernt", "f------------------", A.AUDIT_REGELN) is None, "audit.rules entfernt: nicht erklaert")
    schreibe("/var/log/audit/audit.log", "x", 0o640)
    pruefe(g14("geaendert", "f <.... mc..H.. .", "/var/log/audit/audit.log") is None, "Audit-Protokoll gekuerzt ohne Drehung: nicht erklaert")
    schreibe("/var/log/audit/audit.log.1", "x", 0o640)
    pruefe(g14("geaendert", "f <.... mc..H.. .", "/var/log/audit/audit.log") is not None, "…nach einer Drehung durch auditd: erklaert")
    os.utime(W / "var/log/audit/audit.log.1", (JETZT - 5 * 86400,) * 2)
    pruefe(g14("geaendert", "f <.... mc..H.. .", "/var/log/audit/audit.log") is None, "…Drehung vor dem Vergleichsstand: nicht erklaert")
    # Einheiten aus signierten Skripten
    EINHEIT = "[Unit]\nDescription=Probe\n\n[Service]\nExecStart=/usr/sbin/nft -f %s\n\n[Install]\nWantedBy=sysinit.target\n"
    SKRIPT14 = ('#!/bin/bash\nABLAGE="${JARVIS_X:-/etc/jarvis/probe.nft}"\ncat > "$UNIT" <<UNITTEXT\n' + EINHEIT % "$ABLAGE"
                + 'UNITTEXT\nsystemctl daemon-reload\n')
    (quelle / "deploy" / "security").mkdir(parents=True, exist_ok=True)
    (quelle / "deploy" / "security" / "probe.sh").write_text(SKRIPT14)
    git("add", "-A")
    r = git("-c", "user.name=Pruef", "-c", "user.email=pruef@beispiel.de", "-c", "gpg.format=ssh",
            "-c", "user.signingkey=%s" % schluessel, "commit", "-q", "-S", "-m", "Skript mit Einheit")
    if r.returncode != 0:
        abbruch("Commit mit Einheit nicht moeglich: %s" % (r.stderr or r.stdout)[-300:])
    KS = KO + "/deploy/security/probe.sh"
    schreibe(KS, SKRIPT14)
    schreibe(KO + "/STAND", json.dumps({"quelle": "github", "commit": git("rev-parse", "HEAD").stdout.strip(), "branch": "master"}))
    EU = "/etc/systemd/system/jarvis-probe.service"
    EL = "/etc/systemd/system/sysinit.target.wants/jarvis-probe.service"
    (W / EL.lstrip("/")).parent.mkdir(parents=True, exist_ok=True)
    os.symlink(EU, W / EL.lstrip("/"))

    def e14(text):
        schreibe(EU, text)
        k14.clear()
        k14.update(kontext())
        return g14("neu", NEU_F, EU), g14("neu", "l++++++++++++++++++", EL)

    pruefe(all(e14(EINHEIT % "/etc/jarvis/probe.nft")), "Einheit und Startverweis aus signiertem Skript: erklaert")
    pruefe(not any(e14(EINHEIT % "/tmp/boese.nft")), "anderer Pfad im ExecStart: nicht erklaert")
    pruefe(not any(e14(EINHEIT % "/etc/jarvis/probe.nft" + "ExecStartPost=/tmp/x\n")), "angehaengte Zeile: nicht erklaert")
    schreibe(KS, SKRIPT14 + "# geaendert\n")
    pruefe(not any(e14(EINHEIT % "/etc/jarvis/probe.nft")), "Skript selbst nicht der signierte Stand: nicht erklaert")
    schreibe(KS, SKRIPT14)
    (W / EL.lstrip("/")).unlink()
    os.symlink("/tmp/jarvis-probe.service", W / EL.lstrip("/"))
    pruefe(e14(EINHEIT % "/etc/jarvis/probe.nft")[1] is None, "Startverweis auf eine andere Datei: nicht erklaert")
    # Umbenannte Einheit (2026-12-08): ausgangsfilter.service loest jarvis-ausgang-namen.service ab
    NEUE = "/etc/systemd/system/ausgangsfilter.service"
    NEUL = "/etc/systemd/system/sysinit.target.wants/ausgangsfilter.service"
    ALTE = "/etc/systemd/system/jarvis-ausgang-namen.service"
    ALTL = "/etc/systemd/system/sysinit.target.wants/jarvis-ausgang-namen.service"
    WEG_F, WEG_L = "f------------------", "l------------------"

    def nachfolger(text, modus=0o644):
        schreibe(NEUE, text, modus)
        k14.clear()
        k14.update(kontext())

    nachfolger(EINHEIT % "/etc/jarvis/probe.nft")
    os.symlink(NEUE, W / NEUL.lstrip("/"))
    pruefe(g14("neu", NEU_F, NEUE) is not None and g14("neu", "l++++++++++++++++++", NEUL) is not None,
           "Einheit ausgangsfilter.service (ohne jarvis-) und ihr Startverweis aus signiertem Skript: erklaert")
    pruefe(g14("entfernt", WEG_F, ALTE) is not None and g14("entfernt", WEG_L, ALTL) is not None,
           "alte Einheit und ihr Startverweis entfernt, Nachfolger ist signierte Vorlage: erklaert")
    pruefe(g14("entfernt", WEG_L, "/etc/systemd/system/multi-user.target.wants/jarvis-ausgang-namen.service") is None,
           "Startverweis eines Ziels, das der Nachfolger nicht nennt (WantedBy): nicht erklaert")
    pruefe(g14("entfernt", WEG_F, "/etc/systemd/system/jarvis-ausgang.service") is None,
           "eine andere Jarvis-Einheit entfernt: nicht erklaert")
    pruefe(g14("entfernt", WEG_L, ALTE) is None, "Art passt nicht (Verweis statt Datei): nicht erklaert")
    schreibe(ALTE, "[Unit]\n")
    pruefe(g14("entfernt", WEG_F, ALTE) is None, "alte Einheit liegt noch da: nicht erklaert")
    (W / ALTE.lstrip("/")).unlink()
    nachfolger(EINHEIT % "/tmp/boese.nft")
    pruefe(g14("entfernt", WEG_F, ALTE) is None and g14("entfernt", WEG_L, ALTL) is None,
           "Nachfolger ist keine signierte Vorlage: Entfernen nicht erklaert")
    nachfolger(EINHEIT % "/etc/jarvis/probe.nft", 0o666)
    pruefe(g14("entfernt", WEG_F, ALTE) is None, "Nachfolger fuer andere beschreibbar: nicht erklaert")
    (W / NEUE.lstrip("/")).unlink()
    k14.clear()
    k14.update(kontext())
    pruefe(g14("entfernt", WEG_F, ALTE) is None, "ohne Nachfolger: nicht erklaert")
    (W / NEUL.lstrip("/")).unlink()
    # Leere Ablage, die der Code-Schutz anlegt
    from backend import code_schutz as CS14
    AB = next((a_ for a_ in CS14.AUSNAHMEN if a_.endswith(".json")), "")
    if not AB:
        abbruch("keine .json-Ausnahme im Code-Schutz")
    k14["code_schutz"] = {"wert": "an", "neu": True, "venv": None, "venv_neu": False}
    schreibe("/opt/jarvis/" + AB, "{}\n")
    pruefe(g14("neu", NEU_F, "/opt/jarvis/" + AB) is not None, "leere Ablage nach dem Einschalten des Code-Schutzes: erklaert")
    schreibe("/opt/jarvis/" + AB, '{"a": 1}\n')
    pruefe(g14("neu", NEU_F, "/opt/jarvis/" + AB) is None, "…mit Inhalt: nicht erklaert")

    # ── 15. KI-Pruefung ──────────────────────────────────────────────────────
    print("[15] KI-Pruefung: wartet, erledigt nur Unkritisches, faellt auf die Mail zurueck")
    KI = importlib.import_module("backend.aide_ki")
    if str(KI._p("/x")) != str(W) + "/x":
        abbruch("aide_ki benutzt die Sandkasten-Wurzel nicht")
    mails = []
    _mm_echt, _w_echt = A._mm, A.W

    class _MM:
        @staticmethod
        def konf():
            return {"sprache": "de", "marke": "Jarvis"}

        @staticmethod
        def text(key, d, sp="de", **w):
            for a_, b_ in w.items():
                d = d.replace("{%s}" % a_, str(b_))
            return d

        @staticmethod
        def senden(q_, betreff, text):
            mails.append((betreff, text))
            return {"ok": True, "gesendet": True}

    A._mm = lambda: _MM
    _melden_echt = A.mail_melden

    def melden(z_):
        """mail_melden ohne die Testbremse (W) – nur der Versand ist Attrappe."""
        A.W = ""
        p_echt = A._p
        A._p = lambda pfad: W / pfad.lstrip("/")
        prot = A._protokoll
        A._protokoll = lambda t_: None
        try:
            return _melden_echt(z_)
        finally:
            A.W, A._p, A._protokoll = _w_echt, p_echt, prot

    A.mail_melden = melden
    UNKR = "/home/wer/.config/altes/config.json"         # entfernt
    UNKR2 = "/var/lib/irgendwas/zustand.dat"
    KRIT = "/etc/cron.d/fremd15"
    schreibe(UNKR2, "x", 0o644)
    schreibe(KRIT, "* * * * * root /tmp/x\n", 0o644)
    DREI = [("entfernt", "f------------------", UNKR), ("neu", NEU_F, UNKR2), ("neu", NEU_F, KRIT)]

    def lauf15(eintraege, konf="QUELLE=github\n"):
        mails.clear()
        A._gemeldet_schreiben(None)
        schreibe(KONF, konf)
        schreibe("/var/lib/aide/aide.db", b"ALTER STAND", 0o600)
        basis_alt()
        setze_bericht(eintraege)
        neuer_stand(b"NEUER STAND 15")
        A.nach_pruefung()
        return A.zustand_lesen()

    def urteile(z_, harmlos=True, grund="Rest der Einrichtung"):
        return [{"id": o_["id"], "harmlos": harmlos, "grund": grund} for o_ in z_["offen"]]

    def leeren():
        A._ki_urteile_schreiben({})

    z = lauf15(DREI)
    pruefe(z.get("zustand") == "offen" and (z.get("ki") or {}).get("stand") == "wartet" and not mails,
           "offene Eintraege: erst die KI-Pruefung, noch keine Mail (%s)" % z.get("ki"))
    pruefe(all(o_.get("merkmale") for o_ in z["offen"]) and "vorgaenge" in (z.get("belege") or {}), "Eintraege tragen Merkmale und Belege")
    pruefe(not A.ki_urteil("0" * 16, urteile(z)).get("ok") and A.zustand_lesen()["ki"]["stand"] == "wartet",
           "Urteil mit anderer Kennung: abgewiesen")
    r15 = A.ki_urteil(z["kennung"], urteile(z), "modell-x")
    z2 = A.zustand_lesen()
    pruefe(r15.get("ok") and [o_["pfad"] for o_ in z2["offen"]] == [KRIT] and z2["offen_anzahl"] == 1
           and sorted(o_["pfad"] for o_ in z2["ki_frei"]) == sorted([UNKR, UNKR2]),
           "Dienst meldet ALLES harmlos: erledigt ist nur das Unkritische, der Cron-Auftrag bleibt offen")
    pruefe(lies("/var/lib/aide/aide.db") == b"ALTER STAND", "…und nichts ist uebernommen")
    pruefe(len(mails) == 1 and KRIT in mails[0][1] and UNKR not in mails[0][1] and "Rest der Einrichtung" in mails[0][1]
           and "1 nicht" in mails[0][0], "eine Mail: nur der kritische Eintrag, mit der Einschaetzung")
    pruefe("belege" not in z2 and not any("merkmale" in o_ for o_ in z2["offen"] + z2["ki_frei"]), "Belege sind nach dem Urteil weg")
    pruefe(not A.ki_urteil(z["kennung"], urteile(z)).get("ok"), "zweites Urteil zum selben Abgleich: abgewiesen")
    # naechste Nacht, derselbe Bestand
    stand = A._gemeldet_lesen()
    mails.clear()
    neuer_stand(b"NEUER STAND 15")
    A.nach_pruefung()
    z3 = A.zustand_lesen()
    pruefe(not mails and "ki" not in z3 and [o_["pfad"] for o_ in z3["offen"]] == [KRIT] and stand,
           "naechste Nacht: Urteile gelten weiter, keine neue Frage, keine zweite Mail")
    # Schranke wird bei JEDEM Abgleich neu gemessen
    os.chmod(W / UNKR2.lstrip("/"), 0o755)
    neuer_stand(b"NEUER STAND 15")
    A.nach_pruefung()
    pruefe(UNKR2 in [o_["pfad"] for o_ in A.zustand_lesen()["offen"]], "freigegebene Datei inzwischen ausfuehrbar: wieder offen")
    os.chmod(W / UNKR2.lstrip("/"), 0o644)
    # nur Unkritisches: uebernommen, keine Mail
    leeren()
    z = lauf15(DREI[:2])
    A.ki_urteil(z["kennung"], urteile(z), "modell-x")
    z2 = A.zustand_lesen()
    pruefe(z2["zustand"] == "uebernommen" and z2["uebernommen_von"] == A.KI_NAME and not mails
           and lies("/var/lib/aide/aide.db") == b"NEUER STAND 15" and not A._ki_urteile_lesen(),
           "nur Unkritisches, harmlos: uebernommen, KEINE Mail (%s)" % z2["zustand"])
    for was, u_ in (("als zu pruefen", lambda z_: urteile(z_, False)), ("ohne Begruendung", lambda z_: urteile(z_, True, "")),
                    ("mit Text statt Wahrheitswert", lambda z_: urteile(z_, "ja")),
                    ("mit fremder Kennung des Eintrags", lambda z_: [{"id": "x" * 16, "harmlos": True, "grund": "g"}])):
        leeren()
        z = lauf15(DREI[:2])
        A.ki_urteil(z["kennung"], u_(z), "modell-x")
        pruefe(A.zustand_lesen()["offen_anzahl"] == 2 and len(mails) == 1, "Urteil %s: beide bleiben offen, Mail" % was)
    # keine Antwort, Fehler, abgeschaltet, zu viele, kein Zeitgeber
    leeren()
    z = lauf15(DREI)
    A.nachfassen()
    pruefe(not mails and A.zustand_lesen()["ki"]["stand"] == "wartet", "vor Ablauf der Frist: nachfassen tut nichts")
    z["ki"]["bis"] = JETZT - 60
    A._zustand_schreiben(z)
    A.nachfassen()
    pruefe(len(mails) == 1 and all(p_ in mails[0][1] for p_ in (UNKR, UNKR2, KRIT)) and "Ohne Einsch" in mails[0][1],
           "Frist um: Mail mit allen Eintraegen, ohne Einschaetzung")
    pruefe(not A.ki_urteil(z["kennung"], urteile(z)).get("ok"), "Urteil nach der Frist: abgewiesen")
    A.nachfassen()
    pruefe(len(mails) == 1, "zweites Nachfassen: keine zweite Mail")
    z = lauf15(DREI)
    A.ki_urteil(z["kennung"], None, "", "ExternGesperrt: kein internes Modell")
    pruefe(len(mails) == 1 and "kein internes Modell" in mails[0][1] and A.zustand_lesen()["offen_anzahl"] == 3,
           "Modell nicht erreichbar: Mail sofort, mit dem Grund")
    z = lauf15(DREI, "QUELLE=github\nAIDE_KI=aus\n")
    pruefe(len(mails) == 1 and "ki" not in z, "AIDE_KI=aus: Mail sofort, keine Frage an das Modell")
    frist = A._frist_stellen
    A._frist_stellen = lambda kennung: False
    z = lauf15(DREI)
    A._frist_stellen = frist
    pruefe(len(mails) == 1 and z["ki"]["stand"] == "fehler", "Zeitgeber laesst sich nicht stellen: Mail sofort statt nie")
    viele = [("neu", NEU_F, "/var/lib/masse/%d" % i_) for i_ in range(KI.MAX_EINTRAEGE + 1)]
    for e_ in viele:
        schreibe(e_[2], "x")
    z = lauf15(viele)
    pruefe(len(mails) == 1 and z["ki"]["stand"] == "zu_viele" and mails[0][1].count("/var/lib/masse/") == A.MAIL_PFADE
           and "+%d" % (len(viele) - A.MAIL_PFADE) in mails[0][1],
           "Massenaenderung: nie an die KI, Mail sofort – Gleichartiges in EINER Zeile")
    # Schranke einzeln
    leeren()
    for p_, modus, soll in (("/var/lib/irgendwas/a.dat", 0o644, True), ("/home/wer/.config/app/x.json", 0o600, True),
                            ("/etc/issue", 0o644, True), ("/etc/passwd", 0o644, False), ("/etc/systemd/system/x.service", 0o644, False),
                            ("/etc/profile.d/x.sh", 0o644, False), ("/usr/local/bin/x", 0o644, False), ("/boot/x", 0o644, False),
                            ("/root/.ssh/authorized_keys", 0o600, False), ("/home/wer/.bashrc", 0o644, False),
                            ("/home/wer/.config/autostart/x.desktop", 0o644, False), ("/home/wer/.config/systemd/user/x.service", 0o644, False),
                            ("/var/spool/cron/crontabs/root", 0o600, False), ("/opt/jarvis/backend/x.py", 0o644, False),
                            ("/var/lib/irgendwas/b", 0o755, False), ("/var/lib/irgendwas/c", 0o4644, False),
                            ("/var/lib/irgendwas/d", 0o646, False), ("/var/lib/jarvis-broker/x", 0o644, False)):
        schreibe(p_, "x", modus)
        pruefe(KI.darf_freigeben({"art": "neu", "attrs": NEU_F, "pfad": p_}) is soll,
               "Schranke: %s (%04o) %s" % (p_, modus, "darf" if soll else "darf NIE"))
    os.symlink("/etc/shadow", W / "var/lib/irgendwas/link")
    pruefe(not KI.darf_freigeben({"art": "neu", "attrs": NEU_F, "pfad": "/var/lib/irgendwas/link"}), "Schranke: Verweis nie")
    pruefe(not KI.darf_freigeben({"art": "geaendert", "attrs": "f =.p.. mc..... .", "pfad": UNKR2}), "Schranke: Rechtewechsel nie")
    pruefe(not KI.darf_freigeben({"art": "entfernt", "attrs": "f---", "pfad": "/var/log/auth.log.9"})
           and not KI.darf_freigeben({"art": "entfernt", "attrs": "f---", "pfad": "/var/log/egal.log"}),
           "Schranke: verschwundenes Protokoll nie")
    pruefe(not KI.darf_freigeben({"art": "entfernt", "attrs": "f---", "pfad": UNKR2}), "Schranke: 'entfernt', aber noch da: nie")
    pruefe(not KI.darf_freigeben({"art": "neu", "attrs": NEU_F, "pfad": "/var/lib/../../etc/shadow"}), "Schranke: '..' im Pfad nie")
    # Geheimnisse verlassen die Belege nicht
    g_ = KI._ohne_geheimnis("mysql --password=Geheim1 TOKEN: abc123 -u x", 200)
    pruefe("Geheim1" not in g_ and "abc123" not in g_ and "-u x" in g_, "Belege ohne Kennwoerter (%s)" % g_)
    schreibe(KI.AUDIT, json.dumps({"ts": JETZT, "op": "apt_install", "user": "admin", "info": "x"}) + "\nkaputt\n"
             + json.dumps({"ts": JETZT - 3 * 3600, "op": "weit_weg", "user": "admin"}) + "\n")
    os.utime(W / UNKR2.lstrip("/"), (JETZT, JETZT))
    b_ = KI.belege([{"pfad": UNKR2}], JETZT - 86400, [(JETZT - 60, JETZT - 30, {"foo"})], [])
    pruefe(any("apt_install" in v_ for v_ in b_["vorgaenge"]) and not any("weit_weg" in v_ for v_ in b_["vorgaenge"])
           and "foo" in "".join(b_["paketlaeufe"]), "Belege: nur Vorgaenge rund um die Aenderungszeit")
    # Dienstseite: zwei Antworten, das strengere Urteil gilt
    import asyncio
    antworten = []

    async def fragen(daten, anzahl):
        antworten.append(daten)
        return KI.antwort_lesen(ROH[len(antworten) - 1], anzahl), "m"

    fragen_echt, KI._fragen = KI._fragen, fragen
    ROH = ['Vorrede {"urteile":[{"nr":1,"urteil":"harmlos","grund":"a"},{"nr":2,"urteil":"harmlos","grund":"b"},{"nr":9,"urteil":"harmlos","grund":"x"}]}',
           '{"urteile":[{"nr":1,"urteil":"harmlos","grund":"a"},{"nr":2,"urteil":"pruefen","grund":"unklar"}]}']
    ein = {"belege": {}, "offen": [{"id": "i%d" % i_, "pfad": "/x%d" % i_, "attrs": "f", "art": "neu", "warum": "w"} for i_ in (1, 2, 3)]
           + [{"id": "arb", "pfad": "/a", "arbeitsstand": True}, {"id": "alt", "pfad": "/b", "ki": "schon beurteilt"}]}
    aus_, _m = asyncio.run(KI.pruefen(ein))
    KI._fragen = fragen_echt
    pruefe([(u_["id"], u_["harmlos"]) for u_ in aus_] == [("i1", True), ("i2", False), ("i3", False)] and aus_[1]["grund"] == "unklar",
           "harmlos nur bei zwei gleichen Antworten; nicht genannt = pruefen; Arbeitsstand und Beurteiltes nicht gefragt")
    for roh_ in ("", "kein json", '{"urteile": []}', '{"urteile": "x"}', "[]"):
        try:
            KI.antwort_lesen(roh_, 3)
            pruefe(False, "unbrauchbare Antwort %r wirft" % roh_)
        except ValueError:
            pruefe(True, "unbrauchbare Antwort %r wirft (dann Mail ohne Einschaetzung)" % roh_)
    k_ = KI.antwort_lesen('{"urteile":[{"nr":1,"urteil":"harmlos","grund":"a"},{"nr":2,"urteil":"harmlos" "grund":"b"},'
                          '{"nr":3,"urteil":"pruefen","grund":"c"}]}', 3)
    pruefe(sorted(k_) == [1, 3] and k_[1][0], "ein kaputtes Urteil: nur dieses fehlt (= pruefen), die anderen gelten")
    pruefe(KI.antwort_lesen('{"urteile":[{"nr":1,"urteil":"pruefen","grund":"a"},{"nr":1,"urteil":"harmlos","grund":"b"}]}', 1)[1][0] is False,
           "doppelt beurteilt: das strengere gilt")
    A._mm, A.mail_melden = _mm_echt, _melden_echt
finally:
    shutil.rmtree(SANDKASTEN, ignore_errors=True)

print("ERGEBNIS: %d OK, %d FAIL" % (OK, FAIL))
sys.exit(0 if FAIL == 0 else 1)
