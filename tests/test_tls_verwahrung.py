#!/usr/bin/env python3
"""Waechter: TLS-Schluessel in Verwahrung von root (Haertungsliste, Checkliste 110).

Zusage (backend/broker/zert_kopie.py, deploy/security/haertung_installieren.sh,
start_jarvis.sh, backend/security.py):

  A  ``verwahren`` uebernimmt nur einen Schluessel, der zum Zertifikat in
     certs/ passt, legt ihn 0600 an der Ablage ab und laesst certs/ stehen;
     ``aufraeumen`` entfernt certs/server.key nur, wenn er byte-gleich verwahrt
     ist. Kein Verweis wird verfolgt, der Ordner der Ablage nie angelegt.
     ``waehlen`` nimmt das Credential – ausser ein neuer Schluessel in certs/
     passt zum Zertifikat und das Credential nicht. Let's Encrypt schreibt bei
     bestehender Verwahrung an die Ablage.
  B  Das Haertungsskript (echt ausgefuehrt, Testmodus) verwahrt, schreibt den
     Drop-in 45-tls.conf mit LoadCredential und raeumt certs/ erst danach ab;
     ohne passenden Schluessel kein Drop-in. Ein Dienst ohne Credential wird
     EINMAL nachgestartet.
  C  Der Auswahlblock aus start_jarvis.sh (echt ausgefuehrt) reicht uvicorn
     die richtige Datei.
  D  Sandbox-Sperre und AIDE-Register kennen die Ablage.

Positivkontrolle: zwei erzeugte Schluesselpaare muessen sich per ``passt``
unterscheiden lassen – sonst ist jede Pruefung darauf trivial (Exit 2).

Exit 0 = gruen, 1 = FAIL, 2 = konnte nicht laufen.
"""
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL))
SKRIPT = WURZEL / "backend" / "broker" / "zert_kopie.py"
HAERTUNG = WURZEL / "deploy" / "security" / "haertung_installieren.sh"
START = WURZEL / "start_jarvis.sh"

_ok = _fail = 0


def check(cond, label, detail=""):
    global _ok, _fail
    if cond:
        _ok += 1
        print("  OK   %s" % label)
    else:
        _fail += 1
        print("  FAIL %s%s" % (label, (" – %s" % detail) if detail else ""))


def abbruch(text):
    print("ABBRUCH (Exit 2): %s" % text)
    sys.exit(2)


def abschnitt(t):
    print("\n── %s" % t)


if not shutil.which("openssl"):
    abbruch("openssl fehlt")

TMP = Path(tempfile.mkdtemp(prefix="tls_verwahrung_"))
# Sandkasten: jeder Aufruf ohne ausdrueckliches Ziel darf NIE die echte Ablage
# (/etc/jarvis/tls.key) treffen – auf einem Server mit Verwahrung schriebe
# kopieren() sonst dorthin (Kinder erben die Variable).
os.environ["JARVIS_TLS_SCHLUESSEL"] = str(TMP / "keine_verwahrung" / "tls.key")


def paar(name):
    k, c = TMP / f"{name}.key", TMP / f"{name}.crt"
    r = subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt",
                        "ec_paramgen_curve:P-256", "-nodes", "-keyout", str(k), "-out", str(c),
                        "-subj", f"/CN={name}.beispiel.de", "-days", "2"],
                       capture_output=True, timeout=60)
    if r.returncode != 0:
        abbruch("openssl req scheiterte: %s" % r.stderr[-200:])
    return k.read_bytes(), c.read_bytes()


def certs_mit(ordner, schluessel=None, zert=None):
    shutil.rmtree(ordner, ignore_errors=True)
    ordner.mkdir(parents=True)
    if schluessel is not None:
        (ordner / "server.key").write_bytes(schluessel)
    if zert is not None:
        (ordner / "server.crt").write_bytes(zert)
    return ordner


def cli(*args, env=None):
    e = dict(os.environ, **(env or {}))
    return subprocess.run([sys.executable, "-I", str(SKRIPT), *args], capture_output=True,
                          text=True, timeout=60, env=e)


try:
    import importlib.util
    spec = importlib.util.spec_from_file_location("zert_kopie_pruefling", SKRIPT)
    ZK = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ZK)

    if not ZK.ablage().startswith(str(TMP) + os.sep) or ZK.verwahrt():
        abbruch("Ablage zeigt aus dem Sandkasten heraus: %s" % ZK.ablage())
    K1, C1 = paar("eins")
    K2, C2 = paar("zwei")
    K3, C3 = paar("drei")
    if not (ZK.passt(K1, C1) and ZK.passt(K2, C2)) or ZK.passt(K1, C2) or ZK.passt(K2, C1):
        abbruch("Positivkontrolle: passt() unterscheidet die beiden Paare nicht")
    check(True, "Positivkontrolle: passt() erkennt zugehoerige und fremde Paare")
    check(not ZK.passt(b"kein schluessel", C1) and not ZK.passt(K1, b""),
          "Unlesbares passt nie")

    # ══ A ════════════════════════════════════════════════════════════════
    abschnitt("A – verwahren, aufraeumen, waehlen, Let's Encrypt")
    ablage_dir = TMP / "ablage"
    ablage_dir.mkdir()
    ABL = str(ablage_dir / "tls.key")
    certs = certs_mit(TMP / "certs", K1, C1)

    check(ZK.verwahren(str(certs), ABL) == "uebernommen", "passender Schluessel wird uebernommen")
    check(Path(ABL).read_bytes() == K1, "… die Ablage enthaelt ihn byte-gleich")
    check(stat.S_IMODE(os.stat(ABL).st_mode) == 0o600, "… mit Modus 0600",
          oct(os.stat(ABL).st_mode))
    check((certs / "server.key").exists(), "⚠ verwahren laesst certs/server.key STEHEN (erst nach dem Drop-in weg)")
    check(ZK.verwahren(str(certs), ABL) == "gleich", "zweiter Lauf: schon verwahrt, nichts geschrieben")
    check(ZK.aufraeumen(str(certs), ABL) == "entfernt" and not (certs / "server.key").exists(),
          "aufraeumen entfernt den byte-gleich verwahrten Schluessel")
    check(ZK.aufraeumen(str(certs), ABL) == "keiner", "… danach gibt es nichts mehr aufzuraeumen")
    check(ZK.verwahren(str(certs), ABL) == "verwahrt", "ohne Schluessel in certs/: 'verwahrt'")

    # Fremder Schluessel zum Zertifikat: weder uebernehmen noch entfernen
    (certs / "server.key").write_bytes(K2)
    check(ZK.verwahren(str(certs), ABL) == "passt nicht" and Path(ABL).read_bytes() == K1,
          "⚠ ein Schluessel, der nicht zum Zertifikat passt, wird NICHT uebernommen")
    check(ZK.aufraeumen(str(certs), ABL) == "bleibt" and (certs / "server.key").read_bytes() == K2,
          "⚠ … und nicht entfernt (er ist nirgends verwahrt)")

    # Neues Paar in certs/ (Upload): wird uebernommen und ersetzt die Ablage
    certs_mit(certs, K2, C2)
    check(ZK.verwahren(str(certs), ABL) == "uebernommen" and Path(ABL).read_bytes() == K2,
          "neues Paar in certs/ ersetzt den verwahrten Schluessel")

    # Verweise: nie folgen
    opfer = TMP / "opfer.txt"
    opfer.write_bytes(K3)
    certs_mit(certs, None, C3)
    (certs / "server.key").symlink_to(opfer)
    try:
        erg = ZK.verwahren(str(certs), ABL)
    except ValueError:
        erg = "abgewiesen"
    check(erg == "abgewiesen" and Path(ABL).read_bytes() == K2,
          "⚠ certs/server.key als Verweis: abgewiesen, Ablage unveraendert", erg)
    r = cli("--verwahren", str(certs), env={"JARVIS_TLS_SCHLUESSEL": ABL})
    check(r.returncode == 1 and "TLS-Schluessel" in r.stderr, "… ueber die Kommandozeile Exit 1 mit Grund",
          "rc=%s %s" % (r.returncode, r.stderr[-120:]))
    verweis_dir = TMP / "certs_verweis"
    verweis_dir.symlink_to(certs_mit(TMP / "certs_echt", K3, C3))
    try:
        erg = ZK.verwahren(str(verweis_dir), ABL)
    except OSError:
        erg = "abgewiesen"
    check(erg == "abgewiesen", "⚠ certs/ selbst als Verweis: abgewiesen", erg)

    # Ablage-Ordner fehlt (Datendisk nicht eingehaengt): Fehler, kein Anlegen
    fehlt = TMP / "nicht_da" / "tls.key"
    try:
        ZK._ablegen(str(fehlt), K1)
        erg = "angelegt"
    except OSError:
        erg = "fehler"
    check(erg == "fehler" and not fehlt.parent.exists(),
          "⚠ fehlender Ablage-Ordner wird NIE angelegt (keine Datei auf der Systemdisk)")

    # waehlen
    cred_dir = TMP / "cred"
    cred_dir.mkdir()
    cred = cred_dir / "tls-schluessel"
    cred.write_bytes(K1)
    certs = certs_mit(TMP / "certs", None, C1)
    check(ZK.waehlen(str(certs), str(cred))[0] == str(cred), "waehlen: nur Credential -> Credential")
    certs_mit(certs, K2, C2)
    pfad, hinweis = ZK.waehlen(str(certs), str(cred))
    check(pfad == str(certs / "server.key") and hinweis,
          "⚠ waehlen: neues Paar in certs/, Credential passt nicht -> certs/ (mit Hinweis)", pfad)
    certs_mit(certs, K2, C1)
    check(ZK.waehlen(str(certs), str(cred))[0] == str(cred),
          "waehlen: Schluessel in certs/ passt nicht zum Zertifikat -> Credential")
    certs_mit(certs, K1, C1)
    check(ZK.waehlen(str(certs), str(cred))[0] == str(cred),
          "waehlen: beide passen -> Credential (die verwahrte Datei hat Vorrang)")
    check(ZK.waehlen(str(certs), str(TMP / "gibts_nicht"))[0] == str(certs / "server.key"),
          "waehlen: ohne Credential -> certs/server.key")

    # Let's Encrypt
    le = TMP / "le"
    le.mkdir()
    (le / "fullchain.pem").write_bytes(C3)
    (le / "privkey.pem").write_bytes(K3)
    certs = certs_mit(TMP / "certs", K1, C1)
    os.environ["JARVIS_TLS_SCHLUESSEL"] = ABL
    try:
        erg = ZK.kopieren("jarvis.beispiel.de", str(certs), os.getuid(), os.getgid(), str(le))
    finally:
        del os.environ["JARVIS_TLS_SCHLUESSEL"]
    check(Path(ABL).read_bytes() == K3 and (certs / "server.crt").read_bytes() == C3
          and not (certs / "server.key").exists(),
          "⚠ Let's Encrypt bei Verwahrung: Schluessel an die Ablage, certs/ ohne Schluessel", erg)
    certs = certs_mit(TMP / "certs", K1, C1)
    os.environ["JARVIS_TLS_SCHLUESSEL"] = str(TMP / "keine_ablage.key")
    try:
        ZK.kopieren("jarvis.beispiel.de", str(certs), os.getuid(), os.getgid(), str(le))
    finally:
        del os.environ["JARVIS_TLS_SCHLUESSEL"]
    check((certs / "server.key").read_bytes() == K3, "Let's Encrypt ohne Verwahrung: wie bisher nach certs/")

    # AIDE: das Entfernen aus certs/ ist im Register vermerkt (Testwurzel)
    aw = TMP / "aide_a"
    certs_w = certs_mit(aw / "opt/jarvis/certs", K1, C1)
    abl_w = aw / "etc/jarvis"
    abl_w.mkdir(parents=True)
    env_w = {"JARVIS_AIDE_WURZEL": str(aw), "JARVIS_TLS_SCHLUESSEL": str(abl_w / "tls.key")}
    r1 = cli("--verwahren", str(certs_w), env=env_w)
    r2 = cli("--aufraeumen", str(certs_w), env=env_w)
    frage = ("import sys; sys.path.insert(0, %r); import eigene_dateien as E; "
             "print(E.erklaert_entfernt('/opt/jarvis/certs/server.key'), "
             "E.erklaert('/etc/jarvis/tls.key', None, E.sha(%r)))"
             % (str(WURZEL / "backend"), str(abl_w / "tls.key")))
    e = subprocess.run([sys.executable, "-I", "-c", frage], capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, JARVIS_AIDE_WURZEL=str(aw)))
    check(r2.stdout.strip() == "entfernt" and e.stdout.split() == ["True", "True"],
          "⚠ AIDE-Register: Verwahrung und Entfernen aus certs/ sind vermerkt",
          "%s %s / %s %s" % (r1.stdout.strip(), r2.stdout.strip(), e.stdout.strip(), e.stderr[-200:]))

    # Ablage folgt dem Hauptschluessel (ECHT: Verweis auf die Datendisk)
    disk = TMP / "srv_schluessel"
    disk.mkdir()
    (disk / "geheimnis.key").write_text("x")
    verweis = TMP / "etc_geheimnis.key"
    verweis.symlink_to(disk / "geheimnis.key")
    r = cli("--ablage", env={"JARVIS_GEHEIMNIS_DATEI": str(verweis), "JARVIS_TLS_SCHLUESSEL": ""})
    check(r.stdout.strip() == str(disk / "tls.key"),
          "Ablage liegt neben dem AUFGELOESTEN Hauptschluessel (Datendisk)", r.stdout.strip())

    # ══ B ════════════════════════════════════════════════════════════════
    abschnitt("B – haertung_installieren.sh (Testmodus, echt ausgefuehrt)")

    def haerten(certs_dir, cred_root=None, systemctl=None, aide_wurzel=None):
        d = TMP / ("inst_%d" % len(list(TMP.glob("inst_*"))))
        units = (Path(aide_wurzel) / "etc/systemd/system") if aide_wurzel else d / "units"
        units.mkdir(parents=True)
        d.mkdir(parents=True, exist_ok=True)
        if aide_wurzel:
            (d / "units").symlink_to(units)
        (d / "logrotate").mkdir()
        (units / "jarvis.service").write_text("[Service]\nUser=jarvis\n")
        env = dict(os.environ, JARVIS_HAERTUNG_TEST="1", JARVIS_UNIT_DIR=str(units),
                   JARVIS_LOGROTATE_DIR=str(d / "logrotate"), JARVIS_BROKER_CONF=str(d / "broker.conf"),
                   JARVIS_BROKER_AUDIT=str(d / "audit.jsonl"))
        for k in ("JARVIS_GEHEIMNIS_DATEI", "JARVIS_TLS_SCHLUESSEL", "JARVIS_TLS_CERTS",
                  "JARVIS_SYSTEMCTL", "JARVIS_CRED_ROOT"):
            env.pop(k, None)
        if certs_dir is not None:
            env["JARVIS_TLS_CERTS"] = str(certs_dir)
        if cred_root is not None:
            env["JARVIS_CRED_ROOT"] = str(cred_root)
        if systemctl is not None:
            env["JARVIS_SYSTEMCTL"] = str(systemctl)
        if aide_wurzel is not None:
            env["JARVIS_AIDE_WURZEL"] = str(aide_wurzel)
        else:
            env.pop("JARVIS_AIDE_WURZEL", None)
        r = subprocess.run(["bash", str(HAERTUNG), "/opt/jarvis"], env=env, capture_output=True,
                           text=True, timeout=120)
        return d, r

    certs = certs_mit(TMP / "certs_b", K1, C1)
    d, r = haerten(certs)
    dropin = d / "units" / "jarvis.service.d" / "45-tls.conf"
    abl_b = d / "tls.key"
    if r.returncode != 0:
        abbruch("Haertungsskript lief nicht (rc=%s): %s" % (r.returncode, (r.stderr or r.stdout)[-300:]))
    check(abl_b.exists() and abl_b.read_bytes() == K1, "Skript verwahrt den Schluessel (Testablage neben den Units)")
    check(dropin.exists() and ("LoadCredential=tls-schluessel:%s" % abl_b) in dropin.read_text(),
          "⚠ Drop-in reicht ihn per LoadCredential an jarvis.service",
          dropin.read_text() if dropin.exists() else "fehlt")
    check(not (certs / "server.key").exists(), "certs/server.key ist danach entfernt")
    d2, r2 = haerten(certs)
    check(r2.returncode == 0 and (d2 / "units" / "jarvis.service.d" / "45-tls.conf").exists() is False,
          "frische Units ohne verwahrten Schluessel in DIESER Testablage: kein Drop-in")

    certs = certs_mit(TMP / "certs_b2", K2, C1)
    d, r = haerten(certs)
    check(not (d / "units" / "jarvis.service.d" / "45-tls.conf").exists()
          and (certs / "server.key").exists() and not (d / "tls.key").exists(),
          "⚠ unpassender Schluessel: keine Verwahrung, kein Drop-in, certs/ unberuehrt")
    check("passt nicht" in r.stdout + r.stderr, "… und das Journal nennt den Grund", (r.stderr or r.stdout)[-200:])

    d, r = haerten(None)
    check(not (d / "units" / "jarvis.service.d" / "45-tls.conf").exists() and not (d / "tls.key").exists(),
          "⚠ Testmodus ohne JARVIS_TLS_CERTS fasst kein certs/ an (nie /opt/jarvis/certs)")

    # Nachstart: Dienst laeuft ohne TLS-Credential, der Hauptschluessel ist da
    protokoll = TMP / "systemctl.log"
    fake = TMP / "systemctl"
    fake.write_text("#!/bin/sh\necho \"$*\" >> %s\nexit 0\n" % protokoll)
    fake.chmod(0o755)
    cred_root = TMP / "credroot"
    (cred_root / "jarvis.service").mkdir(parents=True)
    (cred_root / "jarvis.service" / "geheimnis").write_text("x")
    certs = certs_mit(TMP / "certs_b3", K1, C1)
    d, r = haerten(certs, cred_root=cred_root, systemctl=fake)
    aufrufe = protokoll.read_text().splitlines() if protokoll.exists() else []
    neustarts = [z for z in aufrufe if z.startswith("try-restart")]
    check(len(neustarts) == 1 and "[TLS]" in r.stderr,
          "⚠ Dienst ohne TLS-Credential wird EINMAL nachgestartet", "%r / %s" % (aufrufe, r.stderr[-200:]))
    (cred_root / "jarvis.service" / "tls-schluessel").write_text("x")
    protokoll.unlink()
    certs = certs_mit(TMP / "certs_b4", K1, C1)
    d, r = haerten(certs, cred_root=cred_root, systemctl=fake)
    aufrufe = protokoll.read_text().splitlines() if protokoll.exists() else []
    check(not [z for z in aufrufe if z.startswith("try-restart")],
          "mit beiden Credentials kein Nachstart", repr(aufrufe))
    (cred_root / "jarvis.service" / "geheimnis").unlink()
    (cred_root / "jarvis.service" / "tls-schluessel").unlink()
    protokoll.unlink(missing_ok=True)
    certs = certs_mit(TMP / "certs_b5", K1, C1)
    d, r = haerten(certs, cred_root=cred_root, systemctl=fake)
    aufrufe = protokoll.read_text().splitlines() if protokoll.exists() else []
    check(len([z for z in aufrufe if z.startswith("try-restart")]) == 1,
          "fehlen beide Credentials: trotzdem nur EIN Nachstart", repr(aufrufe))

    # AIDE: der Drop-in ist im Register vermerkt (sonst stuende er in der Nachtmail)
    wurzel = TMP / "aide_wurzel"
    certs = certs_mit(TMP / "certs_b6", K1, C1)
    d, r = haerten(certs, aide_wurzel=wurzel)
    dropin_w = wurzel / "etc/systemd/system/jarvis.service.d/45-tls.conf"
    frage = ("import sys; sys.path.insert(0, %r); import eigene_dateien as E; "
             "print(E.erklaert(%r, None, E.sha(%r)))"
             % (str(WURZEL / "backend"), "/etc/systemd/system/jarvis.service.d/45-tls.conf", str(dropin_w)))
    e = subprocess.run([sys.executable, "-I", "-c", frage], capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, JARVIS_AIDE_WURZEL=str(wurzel)))
    check(dropin_w.exists() and e.stdout.strip() == "True",
          "⚠ neuer Drop-in ist im AIDE-Register vermerkt (Abgleich erklaert ihn)",
          "%s / %s" % (e.stdout.strip(), (e.stderr or r.stderr)[-200:]))

    # Reihenfolge im Skript: Drop-in schreiben -> neu laden -> erst dann aufraeumen
    text = HAERTUNG.read_text()
    p_dropin = text.find('schreibe "$TLS_DROPIN"')
    p_reload = text.find("systemctl daemon-reload", p_dropin if p_dropin >= 0 else 0)
    # das ERSTE Aufraeumen im ganzen Skript – ein vorgezogenes zaehlt mit
    p_auf = text.find("--aufraeumen")
    check(0 <= p_dropin < p_reload < p_auf,
          "⚠ Reihenfolge: Drop-in, daemon-reload, ERST DANN certs/server.key entfernen",
          "%d/%d/%d" % (p_dropin, p_reload, p_auf))

    # ══ C ════════════════════════════════════════════════════════════════
    abschnitt("C – Auswahlblock aus start_jarvis.sh (echt ausgefuehrt)")
    start = START.read_text()
    m = re.search(r"^TLS_SCHLUESSEL=\./certs/server\.key\n.*?^fi\n", start, re.S | re.M)
    if not m:
        abbruch("Auswahlblock in start_jarvis.sh nicht gefunden")
    block = m.group(0)
    check('--ssl-keyfile "$TLS_SCHLUESSEL"' in start and "--ssl-keyfile ./certs" not in start,
          "uvicorn bekommt die ausgewaehlte Datei (nicht fest certs/server.key)")
    bau = TMP / "start"
    (bau / "venv" / "bin").mkdir(parents=True)
    (bau / "venv" / "bin" / "python").symlink_to(sys.executable)
    (bau / "backend" / "broker").mkdir(parents=True)
    shutil.copy(SKRIPT, bau / "backend" / "broker" / "zert_kopie.py")

    def auswahl(cred_inhalt, certs_key, certs_crt):
        certs_mit(bau / "certs", certs_key, certs_crt)
        cd = bau / "credentials"
        shutil.rmtree(cd, ignore_errors=True)
        env = {k: v for k, v in os.environ.items() if k != "CREDENTIALS_DIRECTORY"}
        if cred_inhalt is not None:
            cd.mkdir()
            (cd / "tls-schluessel").write_bytes(cred_inhalt)
            env["CREDENTIALS_DIRECTORY"] = str(cd)
        r = subprocess.run(["bash", "-c", block + 'printf "%s" "$TLS_SCHLUESSEL"'], cwd=bau, env=env,
                           capture_output=True, text=True, timeout=60)
        return r.stdout

    check(auswahl(None, K1, C1) == "./certs/server.key", "ohne Credential: ./certs/server.key")
    check(auswahl(K1, None, C1) == str(bau / "credentials" / "tls-schluessel"),
          "⚠ verwahrt: uvicorn bekommt das Credential")
    check(auswahl(K1, K2, C2) == "./certs/server.key",
          "⚠ neues Paar in certs/ vor der Uebernahme: certs/ gewinnt")
    check(auswahl(K1, K2, C1) == str(bau / "credentials" / "tls-schluessel"),
          "unpassender Schluessel in certs/: Credential bleibt")

    # ══ D ════════════════════════════════════════════════════════════════
    abschnitt("D – Sandbox-Sperre, AIDE-Register")
    from backend import sandbox as SB
    for cmd in ("cat /etc/jarvis/tls.key", "cat $CREDENTIALS_DIRECTORY/tls-schluessel",
                "cp /srv/jarvis/schluessel/tls.key /tmp/x"):
        check(bool(SB.SHELL_SECRET_PATHS.search(cmd)), "Shell gesperrt: %s" % cmd)
    check(not SB.SHELL_SECRET_PATHS.search("echo tls-schluesselbund"),
          "kein Fehlalarm fuer ein laengeres Wort (tls-schluesselbund)")
    for p in ("/etc/jarvis/tls.key", "/run/credentials/jarvis.service/tls-schluessel"):
        check(SB.is_sensitive(Path(p)), "Dateizugriff gesperrt: %s" % p)
    from backend import eigene_dateien as ED
    check(ED.gehoert("/etc/jarvis/tls.key") and ED.gehoert("/srv/jarvis/schluessel/tls.key")
          and ED.gehoert("/etc/systemd/system/jarvis.service.d/45-tls.conf")
          and ED.gehoert("/opt/jarvis/certs/server.key"),
          "AIDE-Register fuehrt beide Ablageorte, den Drop-in und certs/server.key")
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print("\nErgebnis: %d OK, %d FAIL" % (_ok, _fail))
sys.exit(1 if _fail else 0)
