#!/usr/bin/env python3
"""Waechter: Jira-Erweiterung zentral verteilen (backend/broker/erweiterung.py,
backend/addon_verteilung.py, meta.py, main.py, oidc_anmeldung.py).

Zusagen:
  [1] Das Paket ist ein gueltiges CRX3: Kopf hier UNABHAENGIG zerlegt, Signatur mit
      openssl gegen den mitgelieferten Schluessel geprueft, Kennung passt zu ihm.
  [2] Inhalt: dieselben Dateien wie das ZIP (jira_assist.PAKET_DATEIEN), update_url,
      eigener Server und Jira als Rechte, kein ``key``; Marke attributsicher.
  [3] Version steigt NUR bei geaendertem Inhalt, dann immer; die Nummer ueberlebt das
      Ausschalten. Ein kaputter Stand faengt nicht still von vorn an.
  [4] Der Schluessel entsteht genau einmal (0600) und wird nie ersetzt – auch nicht,
      wenn er fehlt oder ein Verweis ins Leere ist. Er steht in keiner Antwort.
  [5] Eingaben: nur https-Ursprung, kein localhost; nur bekannte, kleine PNG.
  [6] Meta-Op: einrichten nur mit Freigabe-Code, bauen nur vom Dienst.
  [7] Dienst: glaubt nur dem root-eigenen Stand; aus = nichts ausgeliefert, Anmeldung
      bereits installierter Erweiterungen geht weiter; Neubau gedrosselt.
  [8] Anmeldung: die eigene Kennung bekommt den Code, eine fremde nicht.
  [9] Endpunkte: Verwaltung nur fuer Admins, Abrufe ohne Anmeldung und mit dem Typ, den
      Chrome zum Installieren verlangt.
 [10] Zusammenspiel: Installer kopiert die Quelle, Update startet den Broker neu,
      jede geschriebene Datei steht im AIDE-Register.

Gegenprobe: tests/gegen_erweiterung_verteilung.py (nur Kopien ueber JARVIS_*_PRUEFLING).
Exit 0 = gruen, 1 = FAIL, 2 = konnte nicht laufen.
"""
import ast
import asyncio
import base64
import hashlib
import importlib.util
import io
import json
import os
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import time
import types
import zipfile
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def pfad(var, *teile):
    return Path(os.environ.get(var) or ROOT.joinpath(*teile))


P_ERW = pfad("JARVIS_ERW_PRUEFLING", "backend", "broker", "erweiterung.py")
P_META = pfad("JARVIS_META_PRUEFLING", "backend", "broker", "meta.py")
P_DIENST = pfad("JARVIS_AV_PRUEFLING", "backend", "addon_verteilung.py")
P_OIDC = pfad("JARVIS_OIDC_PRUEFLING", "backend", "oidc_anmeldung.py")
P_MAIN = pfad("JARVIS_MAIN_PRUEFLING", "backend", "main.py")
P_INST = pfad("JARVIS_INST_PRUEFLING", "deploy", "security", "broker_installieren.sh")
P_UM = pfad("JARVIS_UM_PRUEFLING", "backend", "update_manager.py")
P_ED = pfad("JARVIS_EIGENE_PRUEFLING", "backend", "eigene_dateien.py")
OK = FAIL = 0


def check(name, bed, detail=""):
    global OK, FAIL
    if bed:
        OK += 1
        print(f"  OK   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}" + (f" – {str(detail)[:300]}" if detail != "" else ""))


def abbruch(grund):
    print(f"ABBRUCH: {grund}")
    sys.exit(2)


if not shutil.which("openssl"):
    abbruch("openssl fehlt")

SK = Path(tempfile.mkdtemp(prefix="jv_erweiterung_"))
W = SK / "wurzel"
for d in (W / "etc/jarvis", W / "var/lib", SK / "etc"):
    d.mkdir(parents=True)
os.environ.update({
    "JARVIS_ERWEITERUNG_WURZEL": str(W), "JARVIS_AIDE_WURZEL": str(SK / "aide"),
    "JARVIS_BROKER_FREIGABE_KEY": str(SK / "etc/freigabe.key"),
    "JARVIS_BROKER_FREIGABE_STATE": str(SK / "etc/freigabe.state"), "JARVIS_BROKER_POLICY": str(SK / "etc/policy.json"),
    "JARVIS_BROKER_AUDIT": str(SK / "audit.jsonl"), "PYTHONDONTWRITEBYTECODE": "1"})
sys.dont_write_bytecode = True


def laden(name, datei):
    spec = importlib.util.spec_from_file_location(name, datei)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    eltern, _, kurz = name.rpartition(".")
    setattr(sys.modules[eltern], kurz, m)
    return m


import backend.broker  # noqa: E402
from backend.broker import freigabe  # noqa: E402
for ziel in (freigabe.SCHLUESSEL, freigabe.ZUSTAND):
    if not str(ziel).startswith(str(SK)):
        abbruch(f"Sandkasten undicht: {ziel}")
E = laden("backend.broker.erweiterung", P_ERW)
E.QUELLE = ROOT / "browser-addon"
if E.W != str(W):
    abbruch("Sandkasten undicht: Wurzel des Prueflings")
meta = laden("backend.broker.meta", P_META)
AV = laden("backend.addon_verteilung", P_DIENST)
SCHL, STAND, CRX = (W / p.lstrip("/") for p in (E.SCHLUESSEL, E.STAND, E.PAKET))
BASIS, JIRA = "https://jarvis.beispiel.de", "https://jira.beispiel.de"


# ── unabhaengiger Leser fuer CRX3 (bewusst nicht aus dem Pruefling) ──────────
def felder(roh):
    raus, i = [], 0

    def zahl(i):
        n = s = 0
        while True:
            b = roh[i]
            n |= (b & 127) << s
            i, s = i + 1, s + 7
            if not b & 128:
                return n, i
    while i < len(roh):
        marke, i = zahl(i)
        if marke & 7 != 2:
            raise ValueError("Feldtyp %d" % (marke & 7))
        n, i = zahl(i)
        raus.append((marke >> 3, roh[i:i + n]))
        i += n
    return raus


def zerlegen(roh):
    if roh[:4] != b"Cr24" or struct.unpack("<I", roh[4:8])[0] != 3:
        raise ValueError("kein CRX3")
    n = struct.unpack("<I", roh[8:12])[0]
    kopf, archiv = felder(roh[12:12 + n]), roh[12 + n:]
    d = dict(kopf)
    nachweis = dict(felder(d[2]))
    return {"der": nachweis[1], "sig": nachweis[2], "kopfdaten": d[10000],
            "id": dict(felder(d[10000]))[1], "archiv": archiv}


def signatur_gut(z):
    (SK / "pub.der").write_bytes(z["der"])
    (SK / "sig").write_bytes(z["sig"])
    (SK / "daten").write_bytes(b"CRX3 SignedData\0" + struct.pack("<I", len(z["kopfdaten"])) + z["kopfdaten"] + z["archiv"])
    return subprocess.run(["openssl", "dgst", "-sha256", "-keyform", "DER", "-verify", str(SK / "pub.der"),
                           "-signature", str(SK / "sig"), str(SK / "daten")], capture_output=True).returncode == 0


def version():
    return json.loads(STAND.read_text()).get("version")


print("[1] Paket")
check("ohne Einrichten wird nichts gebaut", E.bauen("Contoso", "", {}).get("code") == "nicht_an" and not CRX.exists())
r = E.einrichten(BASIS + "/", JIRA)
if not r.get("ok"):
    abbruch(f"Einrichten im Sandkasten scheitert: {r}")
KENNUNG = r["kennung"]
r = E.bauen('Con"toso <b>', "#1a2b3c", {})
if not r.get("ok") or not CRX.exists():
    abbruch(f"Paketbau im Sandkasten scheitert: {r}")
z = zerlegen(CRX.read_bytes())
check("Signatur gilt (openssl)", signatur_gut(z))
check("Positivkontrolle: ein veraendertes Archiv faellt durch", not signatur_gut({**z, "archiv": z["archiv"][:-1] + b"x"}))
h = hashlib.sha256(z["der"]).digest()[:16]
check("Kennung im Kopf und im Stand gehoert zum Schluessel", z["id"] == h
      and KENNUNG == "".join(chr(97 + n) for b in h for n in (b >> 4, b & 15)), KENNUNG)

print("[2] Inhalt")
arch = zipfile.ZipFile(io.BytesIO(z["archiv"]))
m = json.loads(arch.read("manifest.json"))
qm = json.loads((ROOT / "browser-addon/manifest.json").read_text(encoding="utf-8"))
tupel = {t.id: ast.literal_eval(k.value) for k in ast.parse((ROOT / "backend/jira_assist.py").read_text(encoding="utf-8")).body
         if isinstance(k, ast.Assign) for t in k.targets if isinstance(t, ast.Name) and t.id == "PAKET_DATEIEN"}
if not tupel:
    abbruch("PAKET_DATEIEN nicht in jira_assist gefunden")
# die Symbole stehen dort nicht in der Liste, sie kommen aus symbole_bauen
soll = set(tupel["PAKET_DATEIEN"]) | {"manifest.json"} | set(qm["icons"].values())
check("dieselben Dateien wie das ZIP", set(arch.namelist()) == soll, set(arch.namelist()) ^ soll)
check("jede im Manifest genannte Datei ist dabei", set(m["icons"].values()) | {m["background"]["service_worker"], m["action"]["default_popup"]}
      <= set(arch.namelist()))
check("update_url auf diesen Server, kein key", m.get("update_url") == BASIS + AV.PFAD_UPDATE and "key" not in m, m.get("update_url"))
check("Positivkontrolle: die Quelle traegt einen key", "key" in qm)
check("Rechte: Server und Jira, sonst wie die Quelle", m["host_permissions"] == [BASIS + "/*", JIRA + "/*"]
      and m["permissions"] == qm["permissions"] and m["optional_host_permissions"] == qm["optional_host_permissions"], m.get("host_permissions"))
check("Marke im Namen, Version aus der Quelle plus Nummer", m["name"].startswith('Con"toso <b> ') and m["version"] == qm["version"] + ".1", (m["name"], m["version"]))
fenster = arch.read("popup.html").decode()
check("Fenster: Marke attributsicher, Adresse und Farbe eingetragen", 'content="Con&quot;toso &lt;b&gt;"' in fenster
      and 'content="%s"' % BASIS in fenster and 'content="#1a2b3c"' in fenster)
check("Code unveraendert aus der root-eigenen Quelle", all(arch.read(n) == (ROOT / "browser-addon" / n).read_bytes() for n in E.DATEIEN if n.endswith((".js", ".css"))))

print("[3] Version")
vor = CRX.read_bytes()
r = E.bauen('Con"toso <b>', "#1a2b3c", {})
check("gleicher Inhalt: kein neues Paket", r.get("neu") is False and CRX.read_bytes() == vor and version().endswith(".1"), r)
r = E.bauen("Fabrikam", "#1a2b3c", {})
check("anderer Name: naechste Nummer", r.get("neu") is True and version().endswith(".2"), r)
bild = (ROOT / "browser-addon/icons/icon-32.png").read_bytes()
r = E.bauen("Fabrikam", "#1a2b3c", {"icons/icon-16.png": base64.b64encode(bild).decode()})
check("anderes Symbol: naechste Nummer, Symbol im Paket", version().endswith(".3")
      and zipfile.ZipFile(io.BytesIO(zerlegen(CRX.read_bytes())["archiv"])).read("icons/icon-16.png") == bild, r)
E.einrichten(BASIS, "")
E.bauen("Fabrikam", "#1a2b3c", {"icons/icon-16.png": base64.b64encode(bild).decode()})
check("andere Adressen: naechste Nummer", version().endswith(".4"))
CRX.write_bytes(b"kaputt")
check("beschaedigtes Paket: Status sagt es", E.status()["paket"] is False)
# dieselben Angaben wie zuletzt: nur das beschaedigte Paket ist der Anlass
E.bauen("Fabrikam", "#1a2b3c", {"icons/icon-16.png": base64.b64encode(bild).decode()})
check("… und der Neubau heilt es", E.status()["paket"] is True and version().endswith(".5"), version())
check("aus gelingt", E.aus().get("ok") is True and E.status()["an"] is False)
check("aus: kein Bau", E.bauen("Fabrikam", "", {}).get("code") == "nicht_an")
r = E.einrichten(BASIS, JIRA)
E.bauen("Fabrikam", "", {})
check("wieder an: dieselbe Kennung, Nummer laeuft weiter", r.get("kennung") == KENNUNG and version().endswith(".6"), (r, version()))
heil = STAND.read_text()
STAND.write_text("{kaputt")
check("kaputter Stand: alles verweigert, Datei bleibt", E.einrichten(BASIS, "").get("code") == "stand_kaputt"
      and E.bauen("F", "", {}).get("code") == "stand_kaputt" and E.status().get("ok") is False and STAND.read_text() == "{kaputt")
STAND.write_text(heil)

print("[3b] Versionsnummer nicht aufbrauchbar (Befund Q14)")


def stand_setzen(**felder):
    d = json.loads(STAND.read_text())
    d.update(felder)
    STAND.write_text(json.dumps(d))


stand_setzen(bauten=[])
vor_v = version()
ok_n = sum(E.bauen(("Contoso", "Fabrikam")[i % 2], "", {}).get("neu") is True for i in range(E.BAU_JE_TAG + 5))
r = E.bauen("Anders", "", {})
check("Positivkontrolle: ohne Grenze baute jeder Wechsel neu", vor_v.endswith(".6") and ok_n >= 1, (vor_v, ok_n))
check(f"Kreislauf zweier Marken: hoechstens {E.BAU_JE_TAG} Bauten in 24 Stunden", ok_n == E.BAU_JE_TAG, ok_n)
nach_v = version()
check("danach abgewiesen mit Wartezeit, Paket und Version bleiben", r.get("ok") is False and r.get("code") == "gedrosselt"
      and 1380 <= int(r.get("werte", {}).get("minuten", 0)) <= 1441 and version() == nach_v, r)
alt = time.time() - E.BAU_FENSTER_S - 5
stand_setzen(bauten=[alt] * E.BAU_JE_TAG)
check("Bauten aelter als 24 Stunden zaehlen nicht", E.bauen("Wieder", "", {}).get("neu") is True)
d = json.loads(STAND.read_text())
stand_setzen(bauten=[time.time() + 3600] * E.BAU_JE_TAG)
check("Zeitstempel aus der Zukunft zaehlen nicht", E.bauen("Zukunft", "", {}).get("neu") is True)
n_vor = json.loads(STAND.read_text())["nummer"]
stand_setzen(bauten=[], version="0.0.0.%d" % n_vor)
E.bauen("Neuer Stamm", "", {})
check("hoeherer Stamm der Quelle: Nummer beginnt wieder bei 1", version() == qm["version"] + ".1"
      and json.loads(STAND.read_text())["nummer"] == 1, version())
E.bauen("Gleicher Stamm", "", {})
check("gleicher Stamm: Nummer laeuft weiter", version() == qm["version"] + ".2", version())
stand_setzen(bauten=[])

print("[4] Schluessel")
pem = SCHL.read_bytes()
check("0600, Stand und Paket lesbar fuer den Dienst", stat.S_IMODE(SCHL.stat().st_mode) == 0o600
      and stat.S_IMODE(STAND.stat().st_mode) == 0o644 and stat.S_IMODE(CRX.stat().st_mode) == 0o644
      and stat.S_IMODE(STAND.parent.stat().st_mode) == 0o755)
alles = json.dumps(E.status()) + STAND.read_text() + CRX.read_bytes().decode("latin-1")
check("der Schluessel steht nirgends sonst", "PRIVATE KEY" in pem.decode() and "PRIVATE KEY" not in alles and pem.splitlines()[2].decode() not in alles)
SCHL.unlink()
check("Schluessel weg: kein neuer", E.einrichten(BASIS, JIRA).get("code") == "schluessel_fehlt" and not SCHL.exists())
SCHL.unlink(missing_ok=True)
SCHL.symlink_to(SK / "nicht_eingehaengt" / "s.pem")
r = E.einrichten(BASIS, JIRA)
check("Verweis ins Leere: kein neuer, Verweis bleibt", r.get("code") == "schluessel_fehlt" and SCHL.is_symlink(), r)
# Ohne Stand traegt nur die Pruefung des Verweises selbst
STAND.unlink()
r = E.einrichten(BASIS, JIRA)
check("… auch wenn der Stand fehlt", r.get("code") == "schluessel_fehlt" and SCHL.is_symlink(), r)
STAND.write_text(heil)
SCHL.unlink()
SCHL.write_bytes(subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048"], capture_output=True).stdout)
vor = CRX.read_bytes()
check("fremder Schluessel: kein Einrichten, kein Bau", E.einrichten(BASIS, JIRA).get("code") == "schluessel_anders"
      and E.bauen("Anders", "", {}).get("code") == "schluessel_anders" and CRX.read_bytes() == vor)
SCHL.write_bytes(pem)
SCHL.chmod(0o600)

print("[5] Eingaben")
for w in ("http://jarvis.beispiel.de", "https://localhost", "https://127.0.0.1", "https://x.localhost:8443", "https://a.de/pfad",
          "https://nutzer@a.de", "https://a.de:99999", "https://a..de", "https://a.de?x=1", "https://a.de\" x=\"", "", None, "https://*.de"):
    check(f"Server {w!r}: abgewiesen", E.einrichten(w, "").get("code") == "adresse_basis")
check("Jira ungueltig: abgewiesen", E.einrichten(BASIS, "http://jira.beispiel.de").get("code") == "adresse_jira")
check("Abweisung aendert nichts", json.loads(STAND.read_text())["basis"] == BASIS and STAND.read_text() == heil)
gut = base64.b64encode(bild).decode()
for name, s in (("fremder Name", {"background.js": gut}), ("Ausbruch", {"../x.png": gut}), ("kein PNG", {"icons/icon-16.png": base64.b64encode(b"<svg>").decode()}),
                ("kein base64", {"icons/icon-16.png": "%%%"}), ("zu gross", {"icons/icon-16.png": base64.b64encode(bild + b"0" * 70000).decode()})):
    check(f"Symbol {name}: abgewiesen", E.bauen("F", "", s).get("code") == "symbol")
check("leere Marke: abgewiesen", E.bauen("  ", "", {}).get("code") == "marke")
E.bauen("Fabrikam", 'red" onload="x', {})
check("Farbe nur als Hexwert", "onload" not in zipfile.ZipFile(io.BytesIO(zerlegen(CRX.read_bytes())["archiv"])).read("popup.html").decode())

print("[6] Meta-Op")
freigabe.einrichten()
geheim = freigabe._lade()
vor = STAND.read_text()


def op(name, **args):
    peer = args.pop("peer", "")
    if args.pop("code", False):
        freigabe.ZUSTAND.unlink(missing_ok=True)
        args["nachweis"] = freigabe._code(geheim, int(time.time() // freigabe.SCHRITT_S))
    return meta.behandeln(name, {"by": "admin", **args}, peer=peer)


NEU = "https://neu.beispiel.de"
r = op("broker.erweiterung", aktion="einrichten", basis=NEU)
check("einrichten ohne Code: abgewiesen", r.get("grund") == "nachweis_fehlt" and STAND.read_text() == vor, r)
r = op("broker.erweiterung", aktion="einrichten", basis=NEU, nachweis="000000")
check("einrichten mit falschem Code: abgewiesen", r.get("ok") is False and r.get("grund") and STAND.read_text() == vor, r)
r = op("broker.erweiterung", aktion="einrichten", basis=NEU, code=True)
check("einrichten mit Code", r.get("ok") is True and json.loads(STAND.read_text())["basis"] == NEU, r)
check("unbekannte Aktion: abgewiesen", op("broker.erweiterung", aktion="loeschen", code=True).get("ok") is False)
check("bauen von ausserhalb des Dienstes: abgewiesen", op("broker.erweiterung_bauen", marke="Boese", akzent="", symbole={},
      peer="pid=%d uid=1" % os.getpid()).get("ok") is False and "Boese" not in STAND.read_text())
meta.vom_dienst = lambda peer: (True, "")
check("bauen vom Dienst", op("broker.erweiterung_bauen", marke="Contoso", akzent="", symbole={}).get("neu") is True)
check("Status-Op ohne Code", op("broker.erweiterung_status").get("kennung") == KENNUNG)
audit = [json.loads(x) for x in (SK / "audit.jsonl").read_text().splitlines() if x.strip()]
check("Audit: Adresse, Abweisung und Bau", {("broker.erweiterung:einrichten", "executed"), ("broker.erweiterung:einrichten", "abgewiesen"),
      ("broker.erweiterung_bauen", "abgewiesen"), ("broker.erweiterung_bauen", "executed")} <= {(e.get("key"), e.get("decision")) for e in audit}
      and NEU in json.dumps(audit), audit[-3:])

print("[7] Dienst")
E.einrichten(BASIS, JIRA)
E.bauen("Contoso", "", {})
AV.ABLAGE = STAND.parent
AV.ROOT_UID = os.getuid()
wurzel = ElementTree.fromstring(AV.update_xml())
NS = "{http://www.google.com/update2/response}"
app, uc = wurzel.find(NS + "app"), wurzel.find(NS + "app/" + NS + "updatecheck")
check("Update-Auskunft: Kennung, Version, Adresse, Pruefsumme", wurzel.tag == NS + "gupdate" and app.get("appid") == KENNUNG
      and uc.get("version") == version() and uc.get("codebase") == BASIS + AV.PFAD_PAKET
      and uc.get("hash_sha256") == hashlib.sha256(CRX.read_bytes()).hexdigest(), AV.update_xml())
check("Paket wird ausgeliefert", AV.paket() == CRX.read_bytes())
check("Eintrag fuer die Richtlinie", AV.richtlinie(AV.stand()) == f"{KENNUNG};{BASIS}{AV.PFAD_UPDATE}" and AV.richtlinie({}) == "")
check("dieselben Pfade wie im Broker", (AV.PFAD_UPDATE, AV.PFAD_PAKET) == (E.PFAD_UPDATE, E.PFAD_PAKET)
      and str(E.ZUSTAND_DIR) == "/var/lib/jarvis-erweiterung")
check("Kennung bekannt", AV.kennungen() == {KENNUNG})
AV.ROOT_UID = os.getuid() + 1
check("Stand gehoert nicht root: keine Kennung, kein Paket", AV.kennungen() == frozenset() and AV.paket() == b"" and AV.update_xml() == "")
AV.ROOT_UID = os.getuid()
STAND.chmod(0o666)
check("Stand fuer alle schreibbar: nicht geglaubt", AV.kennungen() == frozenset())
STAND.chmod(0o644)
STAND.rename(SK / "woanders.json")
STAND.symlink_to(SK / "woanders.json")
check("Stand ist ein Verweis: nicht geglaubt", AV.kennungen() == frozenset())
STAND.unlink()
check("kein Stand: nichts", AV.kennungen() == frozenset() and AV.update_xml() == "" and AV.paket() == b"" and not AV.nachsehen_faellig())
(SK / "woanders.json").rename(STAND)
roh = CRX.read_bytes()
CRX.write_bytes(roh + b"x")
check("Paket passt nicht zum Stand: nicht ausgeliefert", AV.paket() == b"")
CRX.write_bytes(roh)
AV._letzter_bau = 0.0
check("Neubau: einmal faellig, dann gedrosselt", AV.nachsehen_faellig() is True and AV.nachsehen_faellig() is False)
E.aus()
AV._letzter_bau = 0.0
check("aus: keine Auskunft, kein Paket, kein Neubau", AV.update_xml() == "" and AV.paket() == b"" and not AV.nachsehen_faellig())
check("aus: installierte Erweiterungen melden sich weiter an", AV.kennungen() == {KENNUNG})

print("[7a] Anleitung im Portal")
# Nach dem Ausschalten oben: fuer die Positivkontrolle wieder an, mit gueltigem Paket
_vor = STAND.read_text()
STAND.write_text(json.dumps(dict(json.loads(_vor), an=True)))
JCFG: dict = {}
_jc = types.ModuleType("backend.jira_client")
_jc.get_jira_config = lambda: JCFG
_jc_alt = sys.modules.get("backend.jira_client")
sys.modules["backend.jira_client"] = sys.modules["backend"].jira_client = _jc
check("an, aber nicht als aktiv gemeldet: Handweg", AV.update_xml() != "" and AV.anleitung_zentral() is False)
EINTRAG = AV.richtlinie(AV.stand())
JCFG["addon_richtlinie_aktiv"] = EINTRAG
check("als aktiv gemeldet: schon installiert", AV.anleitung_zentral() is True)
JCFG["addon_richtlinie_aktiv"] = True
check("ein blosses Ja zaehlt nicht", AV.anleitung_zentral() is False)
JCFG["addon_richtlinie_aktiv"] = EINTRAG
STAND.write_text(json.dumps(dict(json.loads(_vor), an=True, basis="https://neu.beispiel.de")))
check("neue Adresse: wieder Handweg", AV.richtlinie(AV.stand()) != EINTRAG and AV.anleitung_zentral() is False)
STAND.write_text(json.dumps(dict(json.loads(_vor), an=False)))
check("Verteilung aus: wieder Handweg", AV.anleitung_zentral() is False)
STAND.rename(SK / "weg.json")
JCFG["addon_richtlinie_aktiv"] = ""
check("nie eingerichtet, Feld leer: Handweg", AV.anleitung_zentral() is False)
(SK / "weg.json").rename(STAND)
STAND.write_text(_vor)
if _jc_alt is None:
    del sys.modules["backend.jira_client"]
else:
    sys.modules["backend.jira_client"] = sys.modules["backend"].jira_client = _jc_alt
check("das Feld steht in der Skill-Beschreibung",
      AV.FELD_AKTIV in json.loads((ROOT / "skills/jira/skill.json").read_text())["config_schema"])
_baum = ast.parse(P_MAIN.read_text(encoding="utf-8"))
for _fn, _schl in (("jira_assist_health", "zentral_verteilt"), ("broker_erweiterung_status", "anleitung_zentral")):
    _f = next((k for k in ast.walk(_baum) if isinstance(k, ast.AsyncFunctionDef) and k.name == _fn), None)
    _wert = None
    for k in ast.walk(_f) if _f else ():
        if isinstance(k, ast.Dict):
            for s_, w_ in zip(k.keys, k.values):
                if isinstance(s_, ast.Constant) and s_.value == _schl:
                    _wert = ast.unparse(w_)
        if isinstance(k, ast.Assign) and isinstance(k.targets[0], ast.Subscript) \
                and getattr(k.targets[0].slice, "value", None) == _schl:
            _wert = ast.unparse(k.value)
    check(f"{_fn} liefert {_schl} aus derselben Entscheidung",
          _wert == "await asyncio.to_thread(addon_verteilung.anleitung_zentral)", _wert)

print("[8] Anmeldung")
O = laden("backend.oidc_anmeldung", P_OIDC)
eigen, alt = (f"https://{k}.chromiumapp.org/" for k in (KENNUNG, "ebaakmblfkohgobiloljcpommakipbcd"))
fremd = "https://" + "abcdefghijklmnop" * 2 + ".chromiumapp.org/"
check("eigene Kennung bekommt den Code", O.app_rueck("browser", eigen, BASIS) == eigen)
check("die von Hand geladene Fassung weiterhin", O.app_rueck("browser", alt, BASIS) == alt)
check("fremde Kennung nicht", O.app_rueck("browser", fremd, BASIS) == "")
check("eigene Kennung als Firefox-Adresse nicht", O.app_rueck("browser", eigen.replace("chromiumapp.org", "extensions.allizom.org"), BASIS) == "")
AV.ROOT_UID = os.getuid() + 1
check("ohne root-eigenen Stand nur die alte", O.app_rueck("browser", eigen, BASIS) == "" and O.app_rueck("browser", alt, BASIS) == alt)
AV.ROOT_UID = os.getuid()

print("[9] Endpunkte")
mb = ast.parse(P_MAIN.read_text(encoding="utf-8"))
NAMEN = ("broker_erweiterung", "broker_erweiterung_status", "erweiterung_updates", "erweiterung_paket")
fn = {k.name: k for k in mb.body if isinstance(k, ast.AsyncFunctionDef) and k.name in NAMEN}
if len(fn) != 4:
    abbruch(f"Endpunkte fehlen in main.py: {sorted(fn)}")


def abhaengig(k):
    return [d.args[0].id for d in k.args.defaults if isinstance(d, ast.Call) and d.args and isinstance(d.args[0], ast.Name)]


def strecke(k):
    return [(d.func.attr, d.args[0].value) for d in k.decorator_list if isinstance(d, ast.Call) and d.args]


for n in NAMEN[:2]:
    check(f"{n}: nur fuer Admins", abhaengig(fn[n]) == ["require_local_auth"], abhaengig(fn[n]))
check("Abrufe unter den Adressen aus Paket und Richtlinie", strecke(fn["erweiterung_updates"]) == [("get", E.PFAD_UPDATE)]
      and strecke(fn["erweiterung_paket"]) == [("get", E.PFAD_PAKET)])


class Antwort:
    def __init__(self, content=b"", status_code=200, headers=None, media_type="", background=None):
        self.inhalt, self.status, self.headers, self.typ, self.danach = content, status_code, headers or {}, media_type, background


async def rufen(name, *args, **ns):
    k = fn[name]
    k = ast.AsyncFunctionDef(**{f: getattr(k, f) for f in k._fields})
    k.decorator_list, k.args = [], ast.arguments(posonlyargs=[], args=[ast.arg(a.arg) for a in k.args.args], kwonlyargs=[], kw_defaults=[], defaults=[])
    raum = {"JSONResponse": Antwort, "Response": Antwort, "asyncio": asyncio, **ns}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[k], type_ignores=[])), "main", "exec"), raum)
    return await raum[name](*args)


hb = types.ModuleType("starlette.background")
hb.BackgroundTask = lambda f: f
sys.modules.setdefault("starlette", types.ModuleType("starlette"))
sys.modules["starlette.background"] = hb
E.einrichten(BASIS, JIRA)
AV._letzter_bau = 0.0
a = asyncio.run(rufen("erweiterung_updates"))
check("Update-Auskunft: 200, XML, danach Nachsehen", a.status == 200 and a.typ == "text/xml" and a.danach is AV.bauen, (a.status, a.typ))
a = asyncio.run(rufen("erweiterung_paket"))
check("Paket mit dem Typ, den Chrome zum Installieren verlangt", a.status == 200 and a.typ == "application/x-chrome-extension" and a.inhalt == CRX.read_bytes(), a.typ)
E.aus()
check("aus: beide 404", [asyncio.run(rufen(n)).status for n in NAMEN[2:]] == [404, 404])

ruf, baute = [], []
bc = types.ModuleType("backend.broker_client")
bc.antwort = {"ok": True, "code": "eingerichtet", "meldung": "x"}


async def _call(o, args=None, *, user="", timeout=0, stream_cb=None):
    ruf.append((o, args))
    return dict(bc.antwort)
bc.call = _call
sys.modules["backend.broker_client"] = backend.broker_client = bc


async def _bauen(user="", warten=False):
    baute.append(user)
    return {"ok": True, "code": "gebaut", "meldung": "y"}
AV.bauen = _bauen


def post(body, antwort=None):
    ruf.clear()
    baute.clear()
    bc.antwort = antwort or {"ok": True, "code": "eingerichtet", "meldung": "x"}

    async def _json(_r):
        return body
    return asyncio.run(rufen("broker_erweiterung", None, "admin", _json_objekt=_json))


a = post({"aktion": "einrichten", "basis": "x" * 900, "jira": {"kein": "text"}, "nachweis": "123456", "by": "boese"})
args = ruf[0][1]
check("einrichten: Benutzer vom Server, nur Text, begrenzt, danach gebaut", a.status == 200 and args["by"] == "admin" and len(args["basis"]) == 300
      and args["jira"] == "" and args["nachweis"] == "123456" and baute == ["admin"] and a.inhalt["code"] == "gebaut", args)
a = post({"aktion": "einrichten"}, {"ok": False, "grund": "nachweis_falsch", "error": "e"})
check("falscher Code: 403 mit Grund, kein Bau", a.status == 403 and a.inhalt["grund"] == "nachweis_falsch" and baute == [])
a = post({"aktion": "einrichten"}, {"ok": False, "code": "adresse_basis", "meldung": "m"})
check("abgelehnte Adresse: 409, kein Bau", a.status == 409 and baute == [])
a = post({"aktion": "aus"})
check("aus: kein Bau", a.status == 200 and ruf[0][1]["aktion"] == "aus" and baute == [])
a = post({"aktion": "bauen"})
check("bauen: kein Einrichten", a.status == 200 and ruf == [] and baute == ["admin"])
check("unbekannte Aktion: 400, niemand gefragt", post({"aktion": "x"}).status == 400 and ruf == [] and baute == [])

print("[10] Zusammenspiel")
zeilen = P_INST.read_text(encoding="utf-8").splitlines()
von = next((i for i, x in enumerate(zeilen) if x.startswith('I18N_DATEIEN="')), -1)
bis = next((i for i, x in enumerate(zeilen) if x.startswith("TAR_RC=(")), -1)
if von < 0 or bis < von:
    abbruch("Kopierteil des Installers nicht gefunden")
TEIL = "fehler() { echo \"FEHLER $*\"; exit 1; }\n" + "\n".join(zeilen[von:bis + 1]) + '\n[ "${TAR_RC[0]}" = 0 ] && [ "${TAR_RC[1]}" = 0 ]'


def kopie(name, mit=True, verweis=False):
    q, n = SK / ("q_" + name), SK / ("n_" + name)
    for d in ("backend", "deploy", "frontend/js", *(["browser-addon"] if mit else [])):
        (q / d).mkdir(parents=True)
        (q / d / "x.txt").write_text("x")
    for d in ("start_jarvis_root.sh", "jarvis.service", "frontend/js/i18n.js", "frontend/js/i18n_fr.js", "frontend/js/i18n_nl.js"):
        (q / d).write_text("x")
    if mit:
        (q / "browser-addon/manifest.json").write_text("{}")
    if verweis:
        (q / "browser-addon/geheim").symlink_to("/etc/hostname")
    n.mkdir()
    p = subprocess.run(["bash", "-c", TEIL], capture_output=True, text=True, env={"PATH": os.environ["PATH"], "SRC": str(q), "NEU": str(n)})
    return p.returncode, n, p.stdout


rc, n, _ = kopie("mit")
check("Installer kopiert die Erweiterung mit", rc == 0 and (n / "browser-addon/manifest.json").exists() and (n / "backend/x.txt").exists(), rc)
rc, n, _ = kopie("ohne", mit=False)
check("… und laeuft ohne sie durch", rc == 0 and (n / "backend/x.txt").exists() and not (n / "browser-addon").exists(), rc)
rc, n, aus = kopie("verweis", verweis=True)
check("Verweis in der Erweiterung: Abbruch", rc != 0 and "FEHLER" in aus, (rc, aus))
pfade = [ast.literal_eval(k.value) for k in ast.parse(P_UM.read_text(encoding="utf-8")).body if isinstance(k, ast.Assign)
         and any(isinstance(t, ast.Name) and t.id == "_BROKER_PFADE" for t in k.targets)]
check("Aenderung an der Erweiterung startet den Broker neu", bool(pfade) and "browser-addon/" in pfade[0])
ed = laden("backend.eigene_dateien", P_ED)
check("AIDE-Register kennt Schluessel, Stand und Paket", all(ed.gehoert(p) for p in (E.SCHLUESSEL, E.STAND, E.PAKET)),
      [p for p in (E.SCHLUESSEL, E.STAND, E.PAKET) if not ed.gehoert(p)])

shutil.rmtree(SK, ignore_errors=True)
print(f"\nErgebnis: {OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
