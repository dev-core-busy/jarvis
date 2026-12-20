#!/usr/bin/env python3
"""Waechter: zentraler Paket-Spiegel (backend/broker/paketquelle.py, meta.py, main.py).

Anlass ECHT 07.12.2026: von Hand auf einen Spiegel umgestellt – Node-Quelle still aus,
Sicherheitsupdates spielten wegen eines anderen Labels nichts mehr ein, AIDE kannte nichts.

Zusagen:
  [1] Eingaben: Adresse, Quellzeilen, PGP-Schluessel, Zertifikate werden geprueft; nichts,
      was eine Zeile in eine .sources-Datei schmuggeln koennte, kommt durch.
  [2] ``pruefen`` laedt NUR gegen den Spiegel (Wegwerf-Verzeichnis) und aendert am
      System nichts. Fehlt eine Quelle auf dem Spiegel, sagt die Antwort welche.
  [3] ``speichern`` ist fail-closed: scheitert die Probe, bleibt alles, wie es war.
      Gelingt sie: eigene Quelle mit Signed-By, mTLS, Muster fuer die Sicherheitsupdates
      (site= des Spiegels), JEDE andere aktive Quelle aus, Node auf den Spiegel oder aus.
  [4] Leere Felder behalten den hinterlegten Wert; der Client-Schluessel ist root:_apt
      0640-Art (Modus 0640) und steht NIE in Status, Antwort oder Audit.
  [5] ``aus`` legt die Originale byte-gleich zurueck – ausser, wo seitdem von Hand
      geaendert wurde (bleibt und wird genannt). Doppeltes Speichern verliert das
      Original nicht.
  [6] Meta-Op: speichern/aus nur mit Freigabe-Code, pruefen ohne Code nur das Hinterlegte
      (Befund Q14: neue Angaben pruefen nur mit Code); Audit ohne Geheimnisse.
  [7] Endpunkt (am Syntaxbaum aus main.py geschnitten): Admin-Schranke, no-store, nur
      Text und begrenzt an den Broker, Grund eines falschen Codes kommt durch.
  [8] Zusammenspiel: apt_upgrades nimmt GENAU das geschriebene Muster als "nur
      Sicherheit" an; das Node-Skript erkennt die abgeschaltete bzw. umgestellte Quelle;
      jede geschriebene Datei steht im AIDE-Register (eigene_dateien.gehoert).
  [9] lynis (ECHT 11.12.2026: PKGS-7388 erkennt die deb822-Quelle nicht, Index 83):
      mit Spiegel UND Sicherheitsmuster steht ``debian-skip-security-repository=yes``
      unter eigener Marke in /etc/lynis/custom.prf, sonst nicht; fremde Zeilen bleiben;
      der Broker-Start zieht die Zeile nach und vermerkt sie fuer AIDE.

Echtes gpg und openssl, apt-get als Attrappe (erzeugt Release-Dateien je Quelle).
Gegenprobe (tests/gegen_paketquelle.py): JARVIS_PAKETQUELLE_PRUEFLING / JARVIS_META_PRUEFLING /
JARVIS_MAIN_PRUEFLING / JARVIS_EIGENE_PRUEFLING / JARVIS_APTUP_PRUEFLING.
Exit 0 = gruen, 1 = FAIL, 2 = konnte nicht laufen.
"""
import ast
import asyncio
import importlib
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PQPY = Path(os.environ.get("JARVIS_PAKETQUELLE_PRUEFLING") or ROOT / "backend" / "broker" / "paketquelle.py")
META = Path(os.environ.get("JARVIS_META_PRUEFLING") or ROOT / "backend" / "broker" / "meta.py")
MAIN = Path(os.environ.get("JARVIS_MAIN_PRUEFLING") or ROOT / "backend" / "main.py")
DAEMON = Path(os.environ.get("JARVIS_DAEMON_PRUEFLING") or ROOT / "backend" / "broker" / "daemon.py")
NODE_SH = ROOT / "deploy" / "security" / "node_aktualisieren.sh"
OK = FAIL = 0


def check(name, bed, detail=""):
    global OK, FAIL
    if bed:
        OK += 1
        print(f"  OK   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}" + (f" – {str(detail)[:400]}" if detail != "" else ""))


def abbruch(grund):
    print(f"ABBRUCH: {grund}")
    sys.exit(2)


for w in ("gpg", "openssl", "bash"):
    if not shutil.which(w):
        abbruch(f"{w} fehlt")

SK = Path(tempfile.mkdtemp(prefix="jv_paketquelle_"))
W = SK / "wurzel"
BIN, LOG, FEHLT = SK / "bin", SK / "apt.log", SK / "fehlt"
for p in (BIN, W / "etc/apt/sources.list.d", W / "etc/apt/apt.conf.d", W / "etc/jarvis", W / "run", SK / "etc", SK / "gpg"):
    p.mkdir(parents=True)
(W / "etc/os-release").write_text('NAME="Debian GNU/Linux"\nVERSION_CODENAME=trixie\n')
KONF = W / "etc/jarvis/broker.conf"
KONF.write_text('QUELLE="github"\n')

# apt-get-Attrappe: mit Dir::State::Lists = Probe (Release je Quelle), sonst Systemlauf
(BIN / "apt-get").write_text(f'''#!{sys.executable}
import sys, re, pathlib
a = sys.argv[1:]
o = dict(a[i + 1].split("=", 1) for i, x in enumerate(a) if x == "-o" and "=" in a[i + 1])
fehlt = pathlib.Path("{FEHLT}").read_text().split() if pathlib.Path("{FEHLT}").exists() else []
lst = o.get("Dir::State::Lists")
with open("{LOG}", "a") as f:
    f.write(("probe " + " ".join(sorted(k + "=" + v for k, v in o.items() if k.startswith("Acquire::https")))
             if lst else "system " + " ".join(a)) + "\\n")
if not lst:
    sys.exit(100 if "system" in fehlt else 0)
rc = 0
for d in pathlib.Path(o["Dir::Etc::SourceParts"]).glob("*.sources"):
    for abschnitt in d.read_text().split("\\n\\n"):
        f = dict((k.strip(), v.strip()) for k, v in (z.split(":", 1) for z in abschnitt.splitlines() if ":" in z and not z.startswith("#")))
        if "URIs" not in f:
            continue
        uri, suite = f["URIs"], f["Suites"]
        if suite in fehlt:
            print("Err:1 " + uri + " " + suite + " InRelease"); print("E: Failed to fetch " + uri, file=sys.stderr); rc = 100; continue
        host_pfad = re.sub(r"^https?://", "", uri).replace("/", "_")
        pfad = uri.split("/")[-1]
        origin = "Debian" if pfad.startswith("debian") else pfad
        (pathlib.Path(lst) / (host_pfad + "_dists_" + suite + "_InRelease")).write_text(
            "Origin: %s\\nLabel: %s %s\\nSuite: %s\\nCodename: %s\\n" % (origin, pfad, suite, suite, suite))
sys.exit(rc)
''')
(BIN / "apt-get").chmod(0o755)
os.environ.update({
    "PATH": f"{BIN}:/usr/bin:/usr/sbin:/bin:/sbin", "JARVIS_PAKETQUELLE_WURZEL": str(W),
    "JARVIS_BROKER_CONF": str(KONF), "JARVIS_AIDE_WURZEL": str(SK / "aide"),
    "JARVIS_BROKER_FREIGABE_KEY": str(SK / "etc" / "freigabe.key"), "JARVIS_BROKER_FREIGABE_STATE": str(SK / "etc" / "freigabe.state"),
    "JARVIS_BROKER_POLICY": str(SK / "etc" / "policy.json"), "JARVIS_BROKER_AUDIT": str(SK / "audit.jsonl")})


def laden(name, pfad):
    sp = importlib.util.spec_from_file_location(name, pfad)
    m = importlib.util.module_from_spec(sp)
    sys.modules[name] = m
    sp.loader.exec_module(m)
    return m


pq = laden("backend.broker.paketquelle", PQPY)
import backend.broker as paket  # noqa: E402
paket.paketquelle = pq
# Gegenprobe: eine sabotierte Kopie von freigabe.py VOR meta einhaengen (meta importiert sie)
if os.environ.get("JARVIS_FREIGABE_PRUEFLING"):
    paket.freigabe = laden("backend.broker.freigabe", os.environ["JARVIS_FREIGABE_PRUEFLING"])
meta = laden("backend.broker.meta", META)
freigabe = importlib.import_module("backend.broker.freigabe")
ed = laden("backend.eigene_dateien", os.environ.get("JARVIS_EIGENE_PRUEFLING") or ROOT / "backend" / "eigene_dateien.py")
apt_upgrades = laden("backend.apt_upgrades", os.environ.get("JARVIS_APTUP_PRUEFLING") or ROOT / "backend" / "apt_upgrades.py")

# ── Positivkontrolle: alles im Sandkasten, Attrappe wird benutzt ─────────────
if pq.W != str(W) or not str(pq._p(pq.QUELLE)).startswith(str(SK)) or pq.BROKER_CONF != str(KONF) \
        or not str(freigabe.SCHLUESSEL).startswith(str(SK)) or ed.W != str(SK / "aide"):
    abbruch("ein Pfad zeigt aus dem Sandkasten")
if shutil.which("apt-get") != str(BIN / "apt-get"):
    abbruch("apt-get-Attrappe liegt nicht vorn im PATH")

# ── Testmaterial: echter PGP-Schluessel, zwei Client-Paare ───────────────────
G = {"GNUPGHOME": str(SK / "gpg")}
(SK / "gpg").chmod(0o700)
r = subprocess.run(["gpg", "--batch", "--passphrase", "", "--quick-gen-key", "Spiegel <spiegel@beispiel.de>", "ed25519", "sign", "never"],
                   capture_output=True, text=True, env=dict(os.environ, **G))
PGP = subprocess.run(["gpg", "--batch", "--armor", "--export"], capture_output=True, text=True, env=dict(os.environ, **G)).stdout
if r.returncode != 0 or "BEGIN PGP PUBLIC KEY BLOCK" not in PGP:
    abbruch(f"PGP-Schluessel nicht erzeugbar: {r.stderr[-300:]}")


def paar(n):
    k, c = SK / f"k{n}.pem", SK / f"c{n}.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes",
                    "-keyout", str(k), "-out", str(c), "-subj", f"/CN=client{n}", "-days", "30"], capture_output=True, check=True)
    return c.read_text(), k.read_text()


Z1, K1 = paar(1)
Z2, K2 = paar(2)
KENC = subprocess.run(["openssl", "pkey", "-aes256", "-passout", "pass:geheim"], input=K1, capture_output=True, text=True).stdout
if "PRIVATE KEY" not in K1 or "ENCRYPTED" not in KENC:
    abbruch("Zertifikate nicht erzeugbar")

URL = "https://spiegel.beispiel.de"
HOST = "spiegel.beispiel.de"
BASIS = {"url": URL, "quellen": ["debian trixie main", "debian-security trixie-security main"],
         "schluessel": PGP, "ca": Z2, "zert": Z1, "privat": K1}

# Bestand: eine aktive Fremdquelle, eine reine Kommentar-Datei, eine aktive NodeSource
MIRROR = "# Handarbeit\ndeb [signed-by=/x.asc] https://alt.beispiel.de/debian/ trixie main\n\n# kommentiert\n"
NODE = "Types: deb\nURIs: https://deb.nodesource.com/node_22.x\nSuites: nodistro\nComponents: main\nSigned-By: /usr/share/keyrings/nodesource.gpg\n"
LISTE = "# Offizielle Repos deaktiviert\n"
(W / "etc/apt/sources.list").write_text(LISTE)
(W / "etc/apt/sources.list.d/mirror.list").write_text(MIRROR)
(W / "etc/apt/sources.list.d/nodesource.sources").write_text(NODE)
(W / "etc/apt/apt.conf.d/99mtls").write_text(f'Acquire::https::{HOST} {{ SslCert "/x"; }};\n')
# lynis-Profil mit Handarbeit: muss jeden Schritt ueberstehen
HAND_PRF = "# von Hand\nmachine-role=server\n"
(W / "etc/lynis").mkdir(parents=True)
(W / "etc/lynis/custom.prf").write_text(HAND_PRF)
PRF = W / "etc/lynis/custom.prf"


def baum():
    """Alle Dateien unter der Wurzel ausser /run: Pfad -> Bytes."""
    return {str(p.relative_to(W)): p.read_bytes() for p in W.rglob("*") if p.is_file() and not str(p.relative_to(W)).startswith("run")}


def apt_log():
    return LOG.read_text().splitlines() if LOG.exists() else []


def leer_run():
    return not any((W / "run").iterdir())


# ── [1] Eingaben ─────────────────────────────────────────────────────────────
print("[1] Eingaben")
for u, gut in ((URL, True), (URL + "/", True), ("https://spiegel.beispiel.de:8443/repo", True), ("http://192.0.2.1", False),
               ("http://spiegel.beispiel.de", False), ("HTTP://spiegel.beispiel.de", False),
               ("https://a@spiegel.beispiel.de", False), ("https://spiegel.beispiel.de/../x", False), ("ftp://x.de", False),
               ("https://x.de/?a=b", False), ("https://x.de\nURIs: https://boese.de", False), ("https://x.de:70000", False), ("", False)):
    _url, _h, f = pq.url_pruefen(u)
    check(f"Adresse {u!r}: {'angenommen' if gut else 'abgewiesen'}", (f is None) == gut, f)
for z, gut in (("debian trixie main", True), ("pfad/tief trixie main contrib", True), ("debian trixie", False),
               ("../etc trixie main", False), ("debian trixie main Signed-By:/x", False), ("debian trix$ie main", False)):
    _q, f = pq.quellen_pruefen([z])
    check(f"Quelle {z!r}: {'angenommen' if gut else 'abgewiesen'}", (f is None) == gut, f)
q, f = pq.quellen_pruefen("debian trixie main\nTypes: deb-src")
check("mehrzeiliger Text wird zeilenweise geprueft (eingeschmuggelte Zeile faellt auf)", f is not None, q)
check("Vorgabe-Quellen folgen dem Codenamen", pq.vorgabe_quellen() == ["debian trixie main", "debian-security trixie-security main"],
      pq.vorgabe_quellen())
for name, aenderung, code in (("ohne Schluessel", {"schluessel": ""}, "schluessel_fehlt"),
                              ("kaputter Schluessel", {"schluessel": "-----BEGIN PGP PUBLIC KEY BLOCK-----\nxyz\n-----END PGP PUBLIC KEY BLOCK-----"}, "schluessel_ungueltig"),
                              ("Zertifikat ohne Schluessel", {"privat": ""}, "mtls_halb"),
                              ("fremder Schluessel", {"privat": K2}, "mtls_passt_nicht"),
                              ("Schluessel mit Kennwort", {"privat": KENC}, "privat_kennwort"),
                              ("Adresse ueber http (Q14)", {"url": "http://spiegel.beispiel.de", "ca": "", "zert": "", "privat": ""}, "url_ungueltig"),
                              ("kein PEM", {"ca": "hallo"}, "ca_ungueltig")):
    vor = apt_log()
    r = pq.pruefen(dict(BASIS, **aenderung))
    check(f"{name}: abgewiesen ({code}), apt nicht gefragt", r.get("ok") is False and r.get("code") == code and apt_log() == vor, r)

DEBIAN_KR = Path("/usr/share/keyrings/debian-archive-keyring.gpg")
if DEBIAN_KR.is_file():
    gross = subprocess.run(["gpg", "--no-default-keyring", "--keyring", str(DEBIAN_KR), "--armor", "--export"],
                           capture_output=True, text=True, env=dict(os.environ, **G)).stdout
    r = pq.pruefen(dict(BASIS, schluessel=gross))
    check(f"echter Debian-Archivschluessel ({len(gross) // 1024} KB) wird angenommen (DEV 07.12.: 64-KB-Grenze zu klein)",
          len(gross) > 64 * 1024 and r.get("ok") is True, (len(gross), r.get("code")))
else:
    print("  (Debian-Archivschluessel nicht vorhanden – Pruefung uebersprungen)")

# ── [2] pruefen ──────────────────────────────────────────────────────────────
print("[2] Pruefen aendert nichts")
vor = baum()
r = pq.pruefen(BASIS)
check("Probe gelingt, alle Quellen ladbar", r.get("ok") is True and r.get("code") == "probe_ok"
      and [e["ok"] for e in r["probe"]["quellen"]] == [True, True], r)
check("Satz mit eingesetzten Werten (kein Platzhalter im Rohsatz)", r.get("meldung") == "Der Spiegel antwortet, alle 2 Quellen sind signiert und ladbar.", r.get("meldung"))
check("Probe liest Origin/Codename der Release-Datei", r["probe"]["quellen"][1].get("codename") == "trixie-security"
      and r["probe"]["quellen"][1].get("origin") == "Debian", r["probe"]["quellen"])
nachher = baum()
geaendert = {k for k in set(vor) | set(nachher) if vor.get(k) != nachher.get(k)}
check("am System nur das Pruefergebnis geschrieben", geaendert <= {"var/lib/jarvis-paketquelle/zustand.json"}, geaendert)
check("Wegwerf-Verzeichnis aufgeraeumt", leer_run(), list((W / "run").iterdir()))
check("Probe mit mTLS des Spiegels (Zertifikat und Schluessel)", any(f"Acquire::https::{HOST}::SslKey=" in z for z in apt_log() if z.startswith("probe")), apt_log()[-1:])
FEHLT.write_text("trixie-security")
r = pq.pruefen(BASIS)
check("fehlende Suite: abgewiesen, Quelle genannt", r.get("ok") is False and r.get("code") == "probe_quelle"
      and "trixie-security" in r.get("werte", {}).get("quellen", "") and "trixie-security" in r.get("meldung", "") and "{" not in r.get("meldung", ""), r)
FEHLT.unlink()

# ── [3] speichern ────────────────────────────────────────────────────────────
print("[3] Speichern")
FEHLT.write_text("trixie")
vor = baum()
r = pq.speichern(BASIS)
nachher = baum()
check("Probe scheitert: nichts eingerichtet (fail-closed)", r.get("ok") is False and r.get("geaendert") is False
      and {k for k in set(vor) | set(nachher) if vor.get(k) != nachher.get(k)} <= {"var/lib/jarvis-paketquelle/zustand.json"}, r)
FEHLT.unlink()
n_sys = sum(z.startswith("system") for z in apt_log())
r = pq.speichern(dict(BASIS, node="nodesource node_22.x nodistro main"))
check("gelingt", r.get("ok") is True and r.get("geaendert") is True and r.get("code") == "gespeichert", r)
q = (W / pq.QUELLE.lstrip("/")).read_text()
check("eigene Quelle: beide Suites, Signed-By auf den hinterlegten Schluessel",
      f"URIs: {URL}/debian\nSuites: trixie\n" in q and f"URIs: {URL}/debian-security\nSuites: trixie-security\n" in q
      and q.count(f"Signed-By: {pq.SCHLUESSEL}\n") == 2, q)
check("Schluessel abgelegt, Inhalt wie eingegeben", (W / pq.SCHLUESSEL.lstrip("/")).read_text().strip() == PGP.strip())
mt = (W / pq.MTLS_CONF.lstrip("/")).read_text()
check("mTLS: CA, Zertifikat, Schluessel fuer den Host", f"Acquire::https::{HOST} {{" in mt and pq.CA in mt and pq.ZERT in mt and pq.PRIVAT in mt, mt)
modus = stat.S_IMODE((W / pq.PRIVAT.lstrip("/")).stat().st_mode)
check("Client-Schluessel 0640", modus == 0o640, oct(modus))
ml = (W / "etc/apt/sources.list.d/mirror.list").read_text()
check("Fremdquelle abgeschaltet (Zeile mit Marke auskommentiert, Kommentare unberuehrt)",
      pq.aktive_eintraege("x.list", ml) == [] and pq.MARKE + "deb [signed-by" in ml and "\n# kommentiert\n" in ml, ml)
check("reine Kommentar-Datei nicht angefasst", (W / "etc/apt/sources.list").read_text() == LISTE)
nd = (W / "etc/apt/sources.list.d/nodesource.sources").read_text()
check("Node-Quelle zeigt auf den Spiegel", f"URIs: {URL}/nodesource\nSuites: node_22.x\n" in nd and "deb.nodesource.com" not in nd, nd)
uu = (W / pq.UU_CONF.lstrip("/")).read_text()
check("Muster fuer Sicherheitsupdates mit site= des Spiegels", f'"origin=Debian,codename=${{distro_codename}}-security,site={HOST}";' in uu, uu)
k = pq.konf()
check("broker.conf: an, Adresse, Quellen, Node", k == {"an": True, "url": URL, "quellen": BASIS["quellen"], "node": "nodesource node_22.x nodistro main"}
      and 'QUELLE="github"' in KONF.read_text() and 'PAKET_SPIEGEL="an"' in KONF.read_text(), (k, KONF.read_text()))
check("broker.conf nur an EINER Stelle (keine Kopie unter der Wurzel)", [p for p in W.rglob("broker.conf") if p != KONF] == [])
check("apt-get update gegen das System danach", sum(z.startswith("system") for z in apt_log()) == n_sys + 1, apt_log()[-2:])
st = pq.status()
check("Status: an, keine Fremdquellen, Node auf dem Spiegel, Muster da",
      st["an"] and st["fremde"] == [] and st["node_quelle"] == "spiegel" and st["uu_muster"] and "fremde_aktiv" not in st["hinweise"], st)
check("Status nennt die fremde mTLS-Einstellung", st["fremde_konf"] == ["/etc/apt/apt.conf.d/99mtls"] and "fremde_konf" in st["hinweise"], st.get("fremde_konf"))
check("Status: Zertifikat mit Betreff, Schluessel nur 'da'", "client1" in st["zert"].get("betreff", "") and st["privat"] == {"da": True}
      and st["schluessel"]["fingerabdruecke"], (st["zert"], st["privat"]))
check("lynis: eigener Block steht in custom.prf, Handarbeit davor unberuehrt",
      PRF.read_text() == HAND_PRF + pq.LYNIS_MARKE + "\n" + pq.LYNIS_ZEILE + "\n" and st.get("lynis_ausnahme") is True,
      PRF.read_text())
alles = json.dumps(st) + json.dumps(r)
check("privater Schluessel steht nie in Status oder Antwort", "PRIVATE KEY" not in alles and K1.splitlines()[1] not in alles)

# ── [4] Leere Felder behalten den Wert ───────────────────────────────────────
print("[4] Leere Felder")
schl_vor, priv_vor = (W / pq.SCHLUESSEL.lstrip("/")).read_bytes(), (W / pq.PRIVAT.lstrip("/")).read_bytes()
r = pq.speichern({"url": URL, "quellen": BASIS["quellen"]})
check("ohne Schluessel/Zertifikate erneut gespeichert: hinterlegte bleiben", r.get("ok") is True
      and (W / pq.SCHLUESSEL.lstrip("/")).read_bytes() == schl_vor and (W / pq.PRIVAT.lstrip("/")).read_bytes() == priv_vor, r)
nd = (W / "etc/apt/sources.list.d/nodesource.sources").read_text()
check("ohne Node-Pfad: Node-Quelle aus", pq.aktive_eintraege(pq.NODE_QUELLE, nd) == [], nd)
check("Status meldet Node ohne Quelle", "node_ohne_quelle" in pq.status()["hinweise"])
r = pq.speichern(dict({"url": URL, "quellen": BASIS["quellen"]}, ca_entfernen=True, zert_entfernen=True, privat_entfernen=True))
mt_da = (W / pq.MTLS_CONF.lstrip("/")).exists()
check("Zertifikate ausdruecklich entfernen: Dateien und mTLS weg", r.get("ok") is True and not mt_da
      and not (W / pq.PRIVAT.lstrip("/")).exists() and not (W / pq.ZERT.lstrip("/")).exists(), r)
r = pq.speichern(dict(BASIS, node="nodesource node_22.x nodistro main"))
check("wieder mit mTLS und Node gespeichert", r.get("ok") is True)

# ── [5] aus ──────────────────────────────────────────────────────────────────
print("[5] Ausschalten")
(W / "etc/apt/sources.list.d/neu.list").write_text("deb https://drittquelle.beispiel.de/ x main\n")
r = pq.speichern(BASIS)
check("eine spaeter dazugekommene Quelle wird beim naechsten Speichern abgeschaltet",
      pq.aktive_eintraege("neu.list", (W / "etc/apt/sources.list.d/neu.list").read_text()) == [], r.get("meldung"))
r = pq.aus()
check("aus gelingt", r.get("ok") is True and r.get("code") == "aus" and r.get("behalten") == [], r)
check("mirror.list byte-gleich zurueck (Original vom ERSTEN Speichern)", (W / "etc/apt/sources.list.d/mirror.list").read_text() == MIRROR)
check("NodeSource byte-gleich zurueck", (W / "etc/apt/sources.list.d/nodesource.sources").read_text() == NODE)
check("spaeter dazugekommene Quelle zurueck", (W / "etc/apt/sources.list.d/neu.list").read_text().startswith("deb https://drittquelle"))
check("eigene Quelle, mTLS und Muster weg", not any((W / p.lstrip("/")).exists() for p in (pq.QUELLE, pq.MTLS_CONF, pq.UU_CONF)))
check("broker.conf: aus", pq.konf()["an"] is False and not pq.status()["an"])
check("lynis: nach dem Ausschalten custom.prf byte-gleich wie vorgefunden", PRF.read_text() == HAND_PRF, PRF.read_text())
check("keine Sicherungen liegen mehr", not any((W / pq.VORHER_DIR.lstrip("/")).glob("*")))
r = pq.speichern(BASIS)
(W / "etc/apt/sources.list.d/mirror.list").write_text("deb https://hand.beispiel.de/ y main\n")
r = pq.aus()
check("von Hand geaendert: bleibt stehen und wird genannt", r.get("code") == "aus_teilweise"
      and r.get("behalten") == ["/etc/apt/sources.list.d/mirror.list"]
      and (W / "etc/apt/sources.list.d/mirror.list").read_text().startswith("deb https://hand"), r)
check("die uebrigen trotzdem zurueck", (W / "etc/apt/sources.list.d/nodesource.sources").read_text() == NODE)
(W / "etc/apt/sources.list.d/mirror.list").write_text(MIRROR)

# ── [6] Meta-Op ──────────────────────────────────────────────────────────────
print("[6] Freigabe-Code")
freigabe.einrichten()
schluessel = freigabe._lade()


def op(aktion, code=True, **mehr):
    args = dict(BASIS, aktion=aktion, by="admin", **mehr)
    if code is True:
        freigabe.ZUSTAND.unlink(missing_ok=True)
        args["nachweis"] = freigabe._code(schluessel, int(time.time() // freigabe.SCHRITT_S))
    elif code:
        args["nachweis"] = code
    return meta.behandeln("broker.paketquelle", args)


for a in ("speichern", "aus"):
    vor = baum()
    r = op(a, None)
    check(f"{a} ohne Code: abgewiesen, nichts geaendert", r.get("grund") == "nachweis_fehlt" and baum() == vor, r)
r = op("speichern", "000000")
check("speichern mit falschem Code: abgewiesen", r.get("ok") is False and r.get("grund") and not pq.konf()["an"], r)
# Befund Q14: ohne Code nur das Hinterlegte – jede Eingabe verlangt den Code
vor = apt_log()
r = op("pruefen", None)
check("Q14: pruefen MIT Eingaben ohne Code: abgewiesen, apt nicht gefragt",
      r.get("grund") == "nachweis_fehlt" and apt_log() == vor, r)
for feld in ("url", "quellen", "node", "schluessel", "ca", "zert", "privat"):   # eigene Liste, nicht die des Prueflings
    wert = BASIS.get(feld) or "debian trixie main"
    r = meta.behandeln("broker.paketquelle", {"aktion": "pruefen", "by": "admin", feld: wert})
    check(f"Q14: schon '{feld}' allein verlangt den Code", r.get("grund") == "nachweis_fehlt" and apt_log() == vor, r)
for feld in ("ca", "zert", "privat"):
    r = meta.behandeln("broker.paketquelle", {"aktion": "pruefen", "by": "admin", feld + "_entfernen": True})
    check(f"Q14: '{feld}_entfernen' verlangt den Code", r.get("grund") == "nachweis_fehlt" and apt_log() == vor, r)
r = op("pruefen", "000000")
check("Q14: pruefen mit Eingaben und falschem Code: abgewiesen", r.get("ok") is False and r.get("grund") and apt_log() == vor, r)
r = op("pruefen")
check("pruefen mit Eingaben und Code", r.get("ok") is True and r.get("code") == "probe_ok", r)
konf_vor = KONF.read_text()
KONF.write_text('QUELLE="github"\n')
vor = apt_log()
r = meta.behandeln("broker.paketquelle", {"aktion": "pruefen", "by": "admin", "url": "", "quellen": [], "node": ""})
check("Q14: ohne Code und ohne hinterlegten Spiegel: Hinweis, apt nicht gefragt",
      r.get("ok") is False and r.get("code") == "nichts_hinterlegt" and apt_log() == vor, r)
KONF.write_text(konf_vor)
check("unbekannte Aktion: abgewiesen", op("loeschen").get("ok") is False)
# Pruef-Bestaetigung: nach Pruefung MIT Code genau diese Eingaben einmal ohne zweiten Code speichern
r = op("pruefen")
S1 = r.get("pruefschein")
check("Schein: Pruefung mit Code stellt einen Pruefschein aus", r.get("ok") is True and isinstance(S1, str) and len(S1) >= 24, r)
vor = baum()
r = op("speichern", None, pruefschein=S1, node="anders")
check("Schein: geaenderte Eingabe – Code verlangt, nichts geaendert", r.get("grund") == "nachweis_fehlt" and baum() == vor, r)
r = op("speichern", None, pruefschein=S1)
check("Schein: nach einem Fehlversuch verbraucht", r.get("grund") == "nachweis_fehlt" and baum() == vor, r)
S2 = op("pruefen").get("pruefschein")
# Jede Pruefung schreibt letzte_pruefung (mit Zeit) nach zustand.json - der Vergleichsstand
# gehoert deshalb HINTER die Pruefung, sonst misst er die Uhr (CI langsamer: rot).
vor = baum()
r = meta.behandeln("broker.paketquelle", dict(BASIS, aktion="speichern", by="mallory", pruefschein=S2))
check("Schein: anderer Benutzer – Code verlangt", r.get("grund") == "nachweis_fehlt" and baum() == vor, r)
r = op("speichern", None, pruefschein="x" * 32)
check("Schein: erfundener Schein – Code verlangt", r.get("grund") == "nachweis_fehlt" and baum() == vor, r)
schein_frist = pq.PRUEFSCHEIN_S
pq.PRUEFSCHEIN_S = -1
S3 = op("pruefen").get("pruefschein")
pq.PRUEFSCHEIN_S = schein_frist
vor = baum()
r = op("speichern", None, pruefschein=S3)
check("Schein: abgelaufen – Code verlangt", r.get("grund") == "nachweis_fehlt" and baum() == vor, r)
S4 = op("pruefen").get("pruefschein")
r = op("pruefen", None, pruefschein=S4)
check("Schein: gilt nicht fuer eine Pruefung ohne Code", r.get("grund") == "nachweis_fehlt", r)
r = op("speichern", None, pruefschein=S4)
check("Schein: Speichern genau der geprueften Eingaben ohne zweiten Code",
      r.get("ok") is True and pq.konf()["an"], r.get("meldung"))
r = op("speichern", None, pruefschein=S4)
check("Schein: einmal eingeloest, danach verbraucht", r.get("grund") == "nachweis_fehlt", r)
for _ in range(pq._PRUEFSCHEIN_MAX + 3):
    pq.pruefschein_ausstellen(BASIS, "admin", 1, "uid=1;dienst=ja")
check("Schein: der Speicher bleibt begrenzt", len(pq._scheine) <= pq._PRUEFSCHEIN_MAX, len(pq._scheine))
# Review 2026-12-20: der Broker kennt keinen geprueften Benutzer (Code je Server, Name
# vom Aufrufer). Gebunden wird an den Code-VORGANG und an den Aufrufer laut KERNEL
# (uid aus SO_PEERCRED + cgroup des Dienstes); der Name ist nur Angabe.
print("[6b] Pruefschein: Code-Vorgang und Aufrufer laut Kernel")
for v_ in (0, -3, True, None, "7"):
    check(f"Schein: ohne gueltigen Vorgang ({v_!r}) keiner ausgestellt",
          pq.pruefschein_ausstellen(BASIS, "admin", v_, "uid=1;dienst=ja") == "")
PROC_A = SK / "proc"
for pid_, cg_ in (("4001", "/system.slice/jarvis.service"), ("4002", "/user.slice/user-1001.slice/session-3.scope"),
                  ("4003", "/system.slice/jarvis.service")):
    (PROC_A / pid_).mkdir(parents=True, exist_ok=True)
    (PROC_A / pid_ / "cgroup").write_text("0::" + cg_ + "\n")
proc_echt = meta.PROC
meta.PROC = PROC_A
DIENST_A, SITZUNG_A = "uid=1001(jarvis) pid=4001", "uid=1001(jarvis) pid=4002"
DIENST_B, FREMD_UID = "uid=1001(jarvis) pid=4003", "uid=1002(andere) pid=4003"
check("Positivkontrolle: Aufrufer im Dienst wird als Dienst erkannt, Sitzung nicht",
      meta.vom_dienst(DIENST_A)[0] is True and meta.vom_dienst(SITZUNG_A)[0] is False)


def op_peer(aktion, peer, code=True, **mehr):
    args = dict(BASIS, aktion=aktion, by="admin", **mehr)
    if code is True:
        freigabe.ZUSTAND.unlink(missing_ok=True)
        args["nachweis"] = freigabe._code(schluessel, int(time.time() // freigabe.SCHRITT_S))
    return meta.behandeln("broker.paketquelle", args, peer=peer)


def audit_paketquelle():
    try:
        zeilen = Path(os.environ["JARVIS_BROKER_AUDIT"]).read_text().splitlines()
    except OSError:
        return []
    out = []
    for z_ in zeilen:
        try:
            e_ = json.loads(z_)
        except ValueError:
            continue
        if e_.get("op") == "broker.paketquelle":
            out.append(e_)
    return out


try:
    S5 = op_peer("pruefen", DIENST_A).get("pruefschein")
    check("Schein: Pruefung aus dem Dienst stellt einen aus", isinstance(S5, str) and len(S5) >= 24, S5)
    vor = baum()
    r = op_peer("speichern", SITZUNG_A, None, pruefschein=S5)
    check("Schein: gleiche uid, aber ausserhalb des Dienstes (runuser/SSH) – Code verlangt",
          r.get("grund") == "nachweis_fehlt" and baum() == vor, r)
    S6 = op_peer("pruefen", DIENST_A).get("pruefschein")
    vor = baum()
    r = op_peer("speichern", FREMD_UID, None, pruefschein=S6)
    check("Schein: andere uid – Code verlangt", r.get("grund") == "nachweis_fehlt" and baum() == vor, r)
    schritt_vor = int(time.time() // freigabe.SCHRITT_S)
    S7 = op_peer("pruefen", DIENST_A).get("pruefschein")
    schritt_nach = int(time.time() // freigabe.SCHRITT_S)
    au_pruef = (audit_paketquelle() or [{}])[-1]
    r = op_peer("speichern", DIENST_B, None, pruefschein=S7)
    au_speich = (audit_paketquelle() or [{}])[-1]
    check("Schein: derselbe Dienst (anderer Prozess nach Neustart) – ohne zweiten Code gespeichert",
          r.get("ok") is True and pq.konf()["an"], r.get("meldung"))
    import re as _re6b
    v_pruef = _re6b.search(r"vorgang=(\d+)", au_pruef.get("info", ""))
    v_speich = _re6b.search(r"vorgang=(\d+)", au_speich.get("info", ""))
    check("Audit der Pruefung nennt den Code-Vorgang (Zeitschritt des verbrauchten Codes)",
          v_pruef is not None and schritt_vor <= int(v_pruef.group(1)) <= schritt_nach, au_pruef)
    check("Audit des Speicherns mit Schein nennt DENSELBEN Vorgang",
          v_speich is not None and v_pruef is not None and v_speich.group(1) == v_pruef.group(1)
          and "geprueft mit Freigabe-Code" in au_speich.get("detail", ""), au_speich)
    check("Audit kennzeichnet den Namen als Angabe", "wer=admin(angegeben)" in au_speich.get("info", ""), au_speich)
    # Ohne angenommenen Code-Vorgang kein Schein: freigabe.vorgang() meldet 0
    _vorgang_echt = meta.freigabe.vorgang
    meta.freigabe.vorgang = lambda: 0
    try:
        r = op_peer("pruefen", DIENST_A)
    finally:
        meta.freigabe.vorgang = _vorgang_echt
    check("Schein: Pruefung ohne belegten Code-Vorgang stellt keinen aus", r.get("ok") is True and "pruefschein" not in r, r)
    # freigabe.vorgang: nach einer Abweisung 0, nie ein Rest der vorigen Pruefung
    freigabe.ZUSTAND.unlink(missing_ok=True)
    ok_, _g = freigabe.pruefen(freigabe._code(schluessel, int(time.time() // freigabe.SCHRITT_S)))
    v_ok = freigabe.vorgang()
    freigabe.pruefen("000000")
    check("freigabe.vorgang: nach gueltigem Code der Schritt, nach einer Abweisung 0",
          ok_ and v_ok > 0 and freigabe.vorgang() == 0, (ok_, v_ok, freigabe.vorgang()))
finally:
    meta.PROC = proc_echt
r = meta.behandeln("broker.paketquelle", {"aktion": "pruefen", "by": "admin", "url": "", "quellen": [], "node": ""})
check("Schein: Probe des Hinterlegten (ohne Code) stellt keinen aus", r.get("ok") is True and "pruefschein" not in r, r)
r = op("speichern")
check("speichern mit Code", r.get("ok") is True and pq.konf()["an"], r.get("meldung"))
vor = apt_log()
r = meta.behandeln("broker.paketquelle", {"aktion": "pruefen", "by": "admin", "url": "", "quellen": [], "node": "",
                                          "schluessel": "", "ca": "", "zert": "", "privat": ""})
neu = apt_log()[len(vor):]
check("Q14: pruefen ohne Code prueft das Hinterlegte (Adresse und Zertifikat von der Platte)",
      r.get("ok") is True and r.get("code") == "probe_ok" and len(neu) == 1
      and f"Acquire::https::{HOST}::SslCert=" in neu[0], (r.get("code"), neu))
st = meta.behandeln("broker.paketquelle_status", {})
check("Status-Op ohne Code", st.get("ok") is True and st.get("an") is True)
r = op("aus")
check("aus mit Code", r.get("ok") is True and not pq.konf()["an"], r.get("meldung"))
audit = [json.loads(z) for z in (SK / "audit.jsonl").read_text().splitlines() if z.strip()]
schluessel_im_audit = [e for e in audit if any(s in json.dumps(e) for s in ("PRIVATE KEY", "BEGIN CERTIFICATE", "PGP PUBLIC", K1.splitlines()[1]))]
check("Audit nennt Speichern, Aus und Abweisung", {("broker.paketquelle:speichern", "executed"), ("broker.paketquelle:aus", "executed"),
                                                   ("broker.paketquelle:speichern", "abgewiesen")} <= {(e.get("key"), e.get("decision")) for e in audit}, audit[-4:])
check("Audit ohne Schluessel und Zertifikate", schluessel_im_audit == [], schluessel_im_audit[:1])
check("Audit nennt die Adresse", any(URL in str(e.get("detail", "")) for e in audit if e.get("key") == "broker.paketquelle:speichern"))
check("Schein: Audit vermerkt das Speichern mit Pruefschein",
      any(e.get("key") == "broker.paketquelle:speichern" and e.get("decision") == "executed"
          and "(geprueft mit Freigabe-Code)" in str(e.get("detail", "")) for e in audit), audit[-6:])
check("Q14: Audit trennt Probe des Hinterlegten von abgewiesener Probe mit Eingaben",
      any(e.get("key") == "broker.paketquelle:pruefen" and e.get("decision") == "executed"
          and str(e.get("detail", "")).startswith("(hinterlegt)") for e in audit)
      and ("broker.paketquelle:pruefen", "abgewiesen") in {(e.get("key"), e.get("decision")) for e in audit}, audit[-6:])

# ── [7] Endpunkte ────────────────────────────────────────────────────────────
print("[7] Endpunkte")
baum_main = ast.parse(MAIN.read_text(encoding="utf-8"))
fn = {k.name: k for k in baum_main.body if isinstance(k, (ast.AsyncFunctionDef, ast.FunctionDef))
      and k.name in ("broker_paketquelle", "broker_paketquelle_status", "_paketquelle_args")}
if len(fn) != 3:
    abbruch(f"Endpunkte fehlen in main.py: {sorted(fn)}")
for n in ("broker_paketquelle", "broker_paketquelle_status"):
    dep = [d.args[0].id for d in fn[n].args.defaults if isinstance(d, ast.Call) and d.args and isinstance(d.args[0], ast.Name)]
    check(f"{n}: nur fuer Admins", dep == ["require_local_auth"], dep)


class Antwort:
    def __init__(self, inhalt, status_code=200, headers=None):
        self.inhalt, self.status, self.headers = inhalt, status_code, headers or {}


ruf = []


def endpunkt(body, antwort):
    import backend
    bc = types.ModuleType("backend.broker_client")

    async def call(o, args=None, *, user="", timeout=0, stream_cb=None):
        ruf.append((o, args, timeout))
        return dict(antwort)
    bc.call = call
    sys.modules["backend.broker_client"] = bc
    backend.broker_client = bc

    async def _json(_r):
        return body
    k = ast.AsyncFunctionDef(**{f: getattr(fn["broker_paketquelle"], f) for f in fn["broker_paketquelle"]._fields})
    k.decorator_list, k.args = [], ast.arguments(posonlyargs=[], args=[ast.arg("request"), ast.arg("user")], kwonlyargs=[], kw_defaults=[], defaults=[])
    ns = {"JSONResponse": Antwort, "_json_objekt": _json}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[fn["_paketquelle_args"], k], type_ignores=[])), "main", "exec"), ns)
    return asyncio.run(ns["broker_paketquelle"](None, "admin"))


a = endpunkt({"aktion": "speichern", "nachweis": "123456", "url": URL, "quellen": ["debian trixie main", 7], "privat": K1,
              "by": "boese", "schluessel": {"kein": "text"}, "ca_entfernen": "ja", "zert_entfernen": True},
             {"ok": True, "meldung": "x", "code": "gespeichert"})
o, args, to = ruf[-1]
check("speichern: 200, no-store", a.status == 200 and "no-store" in a.headers.get("Cache-Control", ""), (a.status, a.headers))
check("Benutzer vom Server, nicht aus dem Rumpf", args.get("by") == "admin", args.get("by"))
check("nur Text geht durch (Zahl, Objekt, 'ja' fallen weg)", args["quellen"] == ["debian trixie main"] and args["schluessel"] == ""
      and "ca_entfernen" not in args and args.get("zert_entfernen") is True, args)
check("Code und Schluessel kommen an", args["nachweis"] == "123456" and args["privat"] == K1)
a = endpunkt({"aktion": "speichern", "pruefschein": "  s" * 40}, {"ok": True, "meldung": "x"})
check("Schein: der Endpunkt reicht den Pruefschein durch (Text, begrenzt)",
      ruf[-1][1].get("pruefschein") == ("  s" * 40)[:64].strip(), ruf[-1][1].get("pruefschein"))
a = endpunkt({"aktion": "speichern", "pruefschein": {"kein": "text"}}, {"ok": True, "meldung": "x"})
check("Schein: kein Text – leer", ruf[-1][1].get("pruefschein") == "", ruf[-1][1].get("pruefschein"))
check("langer Vorgang: Wartezeit reicht fuer Probe + Update", to >= pq.PROBE_TIMEOUT + pq.UPDATE_TIMEOUT, to)
a = endpunkt({"aktion": "speichern", "url": "x" * 5000, "schluessel": "y" * 600000}, {"ok": False, "meldung": "kaputt"})
o, args, to = ruf[-1]
check("Fehlschlag: 409; Felder begrenzt", a.status == 409 and len(args["url"]) <= 300 and len(args["schluessel"]) == pq.MAX_PGP, (a.status, len(args["url"])))
a = endpunkt({"aktion": "aus"}, {"ok": False, "grund": "nachweis_falsch", "error": "e"})
check("falscher Code: 403 mit Grund", a.status == 403 and a.inhalt.get("grund") == "nachweis_falsch", a.inhalt)
n = len(ruf)
a = endpunkt({"aktion": "alles"}, {"ok": True})
check("unbekannte Aktion: 400, Broker nicht gefragt", a.status == 400 and len(ruf) == n)

# ── [8] Zusammenspiel ────────────────────────────────────────────────────────
print("[8] Zusammenspiel")
muster = [z.strip().strip('";') for z in pq.uu_text(HOST).splitlines() if z.strip().startswith('"origin=')]
check("apt_upgrades: geschriebenes Muster gilt als 'nur Sicherheit'", len(muster) == 1 and apt_upgrades._nur_sicherheit(muster[0]), muster)
for falsch in ("origin=Debian,codename=${distro_codename},site=" + HOST, "origin=Debian,site=" + HOST,
               "origin=Debian,codename=${distro_codename}-security,site=" + HOST + ",label=Debian"):
    check(f"apt_upgrades: {falsch[:60]} gilt NICHT als nur Sicherheit", not apt_upgrades._nur_sicherheit(falsch))
def sh_funktion(name):
    """Funktion aus dem Node-Skript schneiden: von ``name() {`` bis zur ersten ``}``-Zeile."""
    zeilen, drin, aus = NODE_SH.read_text().splitlines(), False, []
    for z in zeilen:
        drin = drin or z.startswith(name + "() {")
        if drin:
            aus.append(z)
            if z == "}":
                break
    return "\n".join(aus) if aus and aus[-1] == "}" else ""


aktiv_fn, spiegel_fn = sh_funktion("_quelle_aktiv"), sh_funktion("_spiegel_an")
if not aktiv_fn or not spiegel_fn:
    abbruch("_quelle_aktiv/_spiegel_an fehlen in node_aktualisieren.sh")


def node_aktiv(text):
    f = SK / "node.sources"
    f.write_text(text)
    return subprocess.run(["bash", "-c", f'QUELLE="{f}"; {aktiv_fn}\n_quelle_aktiv'], capture_output=True).returncode == 0


check("Node-Skript: Positivkontrolle (Original aktiv)", node_aktiv(NODE))
check("Node-Skript: abgeschaltete Quelle gilt als aus", not node_aktiv(pq.abschalten(NODE)))
check("Node-Skript: Quelle auf dem Spiegel gilt als aktiv", node_aktiv(pq.sources_text(URL, ["nodesource node_22.x nodistro main"], pq.SCHLUESSEL)))
pq.speichern(dict(BASIS, node="nodesource node_22.x nodistro main"))
check("Node-Skript erkennt den eingeschalteten Spiegel in broker.conf", subprocess.run(
    ["bash", "-c", f'KONF="{KONF}"; {spiegel_fn}\n_spiegel_an'], capture_output=True).returncode == 0, KONF.read_text())
geschrieben = ["/" + k for k in baum() if k not in ("etc/os-release", "etc/jarvis/broker.conf", "etc/apt/apt.conf.d/99mtls")]
fehlt = [p for p in geschrieben if not ed.gehoert(p)]
check("AIDE-Register: jede geschriebene Datei gehoert dazu", geschrieben and fehlt == [], fehlt)
check("AIDE-Register: broker.conf steht in PFADE", "/etc/jarvis/broker.conf" in ed.PFADE)
konst = [getattr(pq, n) for n in ("SCHLUESSEL", "CA", "ZERT", "PRIVAT", "QUELLE", "NODE_QUELLE", "MTLS_CONF", "UU_CONF", "SOURCES_LIST", "ZUSTAND", "LYNIS_PRF")]
check("AIDE-Register: alle Pfadkonstanten des Moduls", [p for p in konst if not ed.gehoert(p)] == [], [p for p in konst if not ed.gehoert(p)])
pq.aus()
check("Node-Skript: nach dem Ausschalten kein Spiegel mehr", subprocess.run(
    ["bash", "-c", f'KONF="{KONF}"; {spiegel_fn}\n_spiegel_an'], capture_output=True).returncode == 1, KONF.read_text())

# ── [9] lynis ────────────────────────────────────────────────────────────────
print("[9] lynis")
B = pq.LYNIS_MARKE + "\n" + pq.LYNIS_ZEILE + "\n"
check("Text: leer + an = nur der Block", pq.lynis_prf_text(None, True) == B)
check("Text: nur Block + aus = Datei weg", pq.lynis_prf_text(B, False) is None)
check("Text: zweimal an = Block genau einmal", pq.lynis_prf_text(pq.lynis_prf_text(HAND_PRF, True), True).count(pq.LYNIS_ZEILE) == 1)
check("Text: fremde leere Datei bleibt beim Ausschalten", pq.lynis_prf_text("", False) == "")
HANDZEILE = "# eigene Entscheidung\n" + pq.LYNIS_ZEILE + "\n"
check("Text: gleichlautende Zeile OHNE Marke bleibt beim Ausschalten", pq.lynis_prf_text(HANDZEILE, False) == HANDZEILE,
      pq.lynis_prf_text(HANDZEILE, False))
check("Text: Block mitten in der Datei wird sauber entfernt",
      pq.lynis_prf_text("a=1\n" + B + "b=2\n", False) == "a=1\nb=2\n")
PRF.unlink()
r = pq.speichern(BASIS)
check("ohne custom.prf: Spiegel legt sie mit dem Block an", r.get("ok") is True and PRF.read_text() == B, PRF.read_text() if PRF.exists() else "fehlt")
pq.aus()
check("... und das Ausschalten entfernt sie wieder", not PRF.exists())
r = pq.speichern(dict(BASIS, quellen=["debian trixie main"]))
check("Spiegel OHNE Sicherheits-Suite: kein Muster, keine lynis-Ausnahme",
      r.get("ok") is True and not (W / pq.UU_CONF.lstrip("/")).exists() and not PRF.exists(), r.get("meldung"))
pq.aus()
weg = W / "etc/lynis.weg"
(W / "etc/lynis").rename(weg)
r = pq.speichern(BASIS)
check("ohne lynis (kein /etc/lynis): nichts angelegt", r.get("ok") is True and not (W / "etc/lynis").exists())
weg.rename(W / "etc/lynis")
# Server mit laengst eingerichtetem Spiegel: Zeile fehlt, Abgleich zieht sie nach
check("Abgleich auf einem Altbestand: zieht nach (True), danach nichts mehr zu tun (False)",
      pq.lynis_abgleichen() is True and PRF.read_text() == B and pq.lynis_abgleichen() is False)
(W / pq.UU_CONF.lstrip("/")).unlink()
check("Abgleich ohne Sicherheitsmuster: Block weg", pq.lynis_abgleichen() is True and not PRF.exists())
pq.aus()
check("AIDE-Register: custom.prf gehoert dazu", ed.gehoert(pq.LYNIS_PRF))
# Broker-Start: Regel am Syntaxbaum von daemon.main()
dm = next((k for k in ast.parse(DAEMON.read_text(encoding="utf-8")).body
           if isinstance(k, ast.AsyncFunctionDef) and k.name == "main"), None)
if dm is None:
    abbruch("daemon.main() fehlt")


def aufrufe(knoten, name):
    return [n for n in ast.walk(knoten) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == name]


abgl, server = aufrufe(dm, "lynis_abgleichen"), aufrufe(dm, "start_unix_server")
stand, verm = aufrufe(dm, "stand"), aufrufe(dm, "stand_vermerken")
check("Broker-Start ruft lynis_abgleichen, bevor er Auftraege annimmt",
      len(abgl) == 1 and server and abgl[0].lineno < server[0].lineno, [n.lineno for n in abgl])
tries = [t for t in ast.walk(dm) if isinstance(t, ast.Try) and any(a in list(ast.walk(t)) for a in abgl)]
# Stand und Vermerk im SELBEN try wie der Abgleich: ein Vermerk eines spaeteren Blocks
# (Rueckweg) zaehlt nicht – mit ihm blieb die Gegenprobe "vermerkt nicht" stumm
stand = [n for t in tries[:1] for n in aufrufe(t, "stand")]
verm = [n for t in tries[:1] for n in aufrufe(t, "stand_vermerken")]
check("... mit Stand davor und Vermerk danach (AIDE-Register), im selben Block",
      abgl and stand and verm and stand[0].lineno < abgl[0].lineno < verm[0].lineno,
      ([n.lineno for n in stand], [n.lineno for n in verm]))
check("... in einem try (ein Fehler haelt den Broker nicht auf)", bool(tries) and all(t.handlers for t in tries))

shutil.rmtree(SK, ignore_errors=True)
print(f"\nERGEBNIS: {OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
