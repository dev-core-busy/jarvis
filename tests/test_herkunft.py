#!/usr/bin/env python3
"""Waechter: Herkunft (Adresse + Weg) an jedem Protokolleintrag (backend/herkunft.py).

Befund DEV 2026-11-27: ``tor.probe`` stand im Werkzeug-Audit, im
Verstossprotokoll (``"ip": ""``) und in der Token-Erfassung OHNE Adresse – der
Lauf kam aus einer SSH-Sitzung, nicht ueber HTTP. Die Quelle fand sich nur im
sshd-Journal.

Gemessen an der WIRKUNG, alles im Sandkasten:
  [1] ``prozess()`` ueber ein nachgebautes /proc und ein ECHT ausgefuehrtes
      Ersatz-``loginctl`` (eigenes Programm, gleiche Aufrufform): Dienst,
      SSH-Sitzung (logind), systemd-run eine Ebene hoch, Umgebung als ANGABE
      gekennzeichnet, nichts bekannt, PID-Wiederverwendung, Zwischenspeicher.
  [2] ``eintrag()``: mit Anfrage-Kontext die Client-Adresse, sonst der Prozess.
  [3] Die Senken: Audit, Token-Erfassung, Verstoss und Vorfall
      (security_guard), Sicherheitsprotokoll (Kette schuetzt die Herkunft),
      Forensik-Ablage des Anonymisierers.
      Positivkontrolle ist der Vorfall selbst: tor.probe aus einer
      SSH-Sitzung -> die Gegenstelle steht im Eintrag.
  [4] Broker: die Aufruferbeschreibung traegt Einheit und Gegenstelle, vor der
      Zulassung OHNE loginctl, und eingeschleuste ``pid=`` werden neutralisiert.

``backend.config`` nur als Stub. Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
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


_cfg = types.ModuleType("backend.config")
_cfg.config = types.SimpleNamespace(get_setting=lambda k, d=None: d, SECRET_KEY="k" * 64)
sys.modules["backend.config"] = _cfg

TMP = Path(tempfile.mkdtemp(prefix="herkunft_"))
from backend import herkunft as H  # noqa: E402
from backend import log_kontext  # noqa: E402

H.PROC = TMP / "proc"
EIGEN = os.getpid()

# ── Ersatz-loginctl: ein echtes Programm, die Antworten aus einer Datei ──────
LG_DATEN = TMP / "logind.json"
LG_AUFRUFE = TMP / "logind_aufrufe.txt"
lg = TMP / "loginctl"
lg.write_text(
    "#!%s\n"
    "import json, sys\n"
    "open(%r, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
    "d = json.load(open(%r)).get(sys.argv[2])\n"
    "if d is None:\n"
    "    print('Failed to get session: No session', file=sys.stderr); sys.exit(1)\n"
    "for k in ('Remote', 'RemoteHost', 'Service', 'Name'):\n"
    "    if k in d: print(k + '=' + d[k])\n" % (sys.executable, str(LG_AUFRUFE), str(LG_DATEN)),
    encoding="utf-8")
lg.chmod(lg.stat().st_mode | stat.S_IXUSR)
H.LOGINCTL = str(lg)


def logind(d: dict):
    LG_DATEN.write_text(json.dumps(d), encoding="utf-8")


def lg_aufrufe() -> int:
    return len(LG_AUFRUFE.read_text().splitlines()) if LG_AUFRUFE.exists() else 0


def proc(pid, cgroup, comm="python3", uid=1001, start=4711, environ=""):
    d = H.PROC / str(pid)
    d.mkdir(parents=True, exist_ok=True)
    (d / "cgroup").write_text(cgroup, encoding="utf-8")
    (d / "comm").write_text(comm + "\n", encoding="utf-8")
    (d / "status").write_text("Name:\t%s\nUid:\t%d\t%d\t%d\t%d\n" % (comm, uid, uid, uid, uid), encoding="utf-8")
    (d / "stat").write_text("%d (%s) S %s %d\n" % (pid, comm, " ".join(["0"] * 18), start), encoding="utf-8")
    (d / "environ").write_text(environ, encoding="utf-8")


def frisch():
    H._reset_fuer_tests()
    LG_AUFRUFE.unlink(missing_ok=True)


logind({"172": {"Remote": "yes", "RemoteHost": "192.0.2.15", "Service": "sshd", "Name": "root"},
        "9": {"Remote": "no", "Service": "lightdm-autologin", "Name": "jarvis"}})

try:
    # ── 0. Positivkontrolle der Messvorrichtung ──────────────────────────────
    print("[0] Positivkontrolle")
    proc(101, "0::/user.slice/user-0.slice/session-172.scope\n")
    frisch()
    h = H.prozess(101)
    if lg_aufrufe() != 1:
        abbruch("Ersatz-loginctl wurde nicht ausgefuehrt (%d Aufrufe) – Messung blind" % lg_aufrufe())
    pruefe(h.get("ip") == "192.0.2.15", "SSH-Sitzung: Gegenstelle laut logind (%s)" % h.get("ip"))

    # ── 1. prozess() ─────────────────────────────────────────────────────────
    print("[1] Herkunft eines Prozesses")
    pruefe(h.get("beleg") == "logind" and h.get("sitzung_dienst") == "sshd"
           and h.get("sitzung_konto") == "root" and h.get("einheit") == "session-172.scope",
           "Beleg logind, Dienst sshd, Anmeldekonto, Einheit")
    pruefe(h.get("uid") == "1001" and h.get("pid") == 101, "uid und pid stehen drin")
    frisch()
    proc(102, "0::/system.slice/jarvis.service\n")
    h = H.prozess(102)
    pruefe(h.get("weg") == "dienst" and not h.get("ip") and lg_aufrufe() == 0,
           "jarvis.service: weg=dienst, keine Adresse, kein loginctl")
    # Befund Mythos 5.2, N8: "systemctl --user" des Dienstbenutzers, gleicher Name
    frisch()
    proc(105, "0::/user.slice/user-1001.slice/user@1001.service/app.slice/jarvis.service\n")
    h = H.prozess(105)
    pruefe(h.get("weg") != "dienst" and h.get("einheit") == "jarvis.service",
           "Benutzer-Einheit 'jarvis.service' gilt NICHT als Dienst (Einheit wird angezeigt)")
    # Befund Mythos 5.2, N8 (zweiter Teil): der User-Manager legt eine Einheit
    # mit dem Namen einer FREMDEN Sitzung an (systemd-run --user --scope --unit=session-172)
    frisch()
    proc(106, "0::/user.slice/user-1001.slice/user@1001.service/app.slice/session-172.scope\n")
    h = H.prozess(106)
    pruefe(not h.get("ip") and not h.get("sitzung") and lg_aufrufe() == 0,
           "Benutzer-Einheit 'session-172.scope': keine fremde Gegenstelle, kein loginctl (%s)" % h.get("ip"))
    t = H.kurz(h)
    pruefe("einheit=user@1001.service/session-172.scope" in t,
           "Anzeige nennt den User-Manager vor dem frei gewaehlten Namen (%s)" % t)
    frisch()
    proc(103, "0::/user.slice/user-1001.slice/session-9.scope\n")
    h = H.prozess(103)
    pruefe(not h.get("ip") and h.get("sitzung_dienst") == "lightdm-autologin",
           "lokale Sitzung (Remote=no): keine Adresse, aber Dienst genannt")
    # systemd-run (deploy/als_dienst.sh): Einheit nennt die PID des Aufrufers
    frisch()
    proc(201, "0::/user.slice/user-0.slice/session-172.scope\n", comm="systemd-run", uid=0)
    proc(202, "0::/system.slice/run-p201-i5000.service\n")
    h = H.prozess(202)
    pruefe(h.get("ip") == "192.0.2.15" and h.get("beleg") == "logind+systemd-run"
           and (h.get("aufrufer") or {}).get("einheit") == "session-172.scope",
           "systemd-run: Herkunft des aufrufenden systemd-run (eine Ebene)")
    frisch()
    proc(203, "0::/user.slice/user-0.slice/session-172.scope\n", comm="bash", uid=0)
    proc(204, "0::/system.slice/run-p203-i5001.service\n")
    h = H.prozess(204)
    pruefe(not h.get("ip"), "systemd-run-PID inzwischen ein anderer Prozess: nicht uebernommen")
    # N8: Benutzer-Einheit mit dem Namen einer systemd-run-Einheit (PID eines
    # echten systemd-run aus der Admin-Sitzung im Namen)
    frisch()
    proc(205, "0::/user.slice/user-1001.slice/user@1001.service/app.slice/run-p201-i5002.service\n")
    h = H.prozess(205)
    pruefe(not h.get("ip") and not h.get("aufrufer") and lg_aufrufe() == 0,
           "Benutzer-Einheit 'run-p201-…': Herkunft des fremden systemd-run NICHT geerbt")
    # PID wiederverwendet: ein spaeter gestarteter Prozess heisst 'systemd-run'
    frisch()
    proc(206, "0::/user.slice/user-0.slice/session-172.scope\n", comm="systemd-run", uid=0, start=9000)
    proc(207, "0::/system.slice/run-p206-i5003.service\n", start=8000)
    h = H.prozess(207)
    pruefe(not h.get("ip") and not h.get("aufrufer"),
           "systemd-run-PID nach der Einheit gestartet (wiederverwendet): nicht uebernommen")
    # Umgebung: nur als ANGABE, nach logind
    frisch()
    proc(301, "0::/user.slice/user-0.slice/session-999.scope\n",
         environ="HOME=/x\0SSH_CONNECTION=198.51.100.7 5000 192.0.2.1 22\0")
    h = H.prozess(301)
    pruefe(h.get("ip") == "198.51.100.7" and h.get("beleg") == "umgebung",
           "Sitzung schon beendet: SSH_CONNECTION aus der Umgebung, als 'umgebung' gekennzeichnet")
    frisch()
    proc(EIGEN, "0::/system.slice/cron.service\n")
    alt = os.environ.get("SSH_CONNECTION")
    os.environ["SSH_CONNECTION"] = "198.51.100.8 5000 192.0.2.1 22"
    h = H.prozess()
    pruefe(h.get("ip") == "198.51.100.8" and h.get("beleg") == "umgebung" and h.get("pid") == EIGEN,
           "eigener Prozess: Umgebung aus os.environ")
    if alt is None:
        os.environ.pop("SSH_CONNECTION", None)
    else:
        os.environ["SSH_CONNECTION"] = alt
    frisch()
    proc(302, "0::/system.slice/cron.service\n")
    h = H.prozess(302)
    pruefe(h.get("weg") == "prozess" and not h.get("ip") and h.get("einheit") == "cron.service",
           "nichts bekannt: weg=prozess mit Einheit, keine erfundene Adresse")
    # Zwischenspeicher je (PID, Startzeit)
    frisch()
    H.prozess(101)
    H.prozess(101)
    pruefe(lg_aufrufe() == 1, "zweiter Aufruf aus dem Zwischenspeicher (kein zweites loginctl)")
    proc(101, "0::/system.slice/jarvis.service\n", start=9999)
    h = H.prozess(101)
    pruefe(h.get("weg") == "dienst", "PID wiederverwendet (andere Startzeit): neu ermittelt")
    proc(101, "0::/user.slice/user-0.slice/session-172.scope\n")
    # Werte ohne Leerraum/'=' – keine eingeschleusten Felder
    frisch()
    logind({"172": {"Remote": "yes", "RemoteHost": "a b pid=1", "Service": "sshd", "Name": "root"}})
    t = H.kurz(H.prozess(101))
    pruefe(" pid=" not in " " + t and "a_b_pid_1" in t, "RemoteHost mit Leerraum/'=' neutralisiert: %s" % t)
    logind({"172": {"Remote": "yes", "RemoteHost": "192.0.2.15", "Service": "sshd", "Name": "root"},
            "9": {"Remote": "no", "Service": "lightdm-autologin", "Name": "jarvis"}})

    # ── 2. eintrag() ─────────────────────────────────────────────────────────
    print("[2] eintrag()")
    frisch()
    proc(EIGEN, "0::/user.slice/user-0.slice/session-172.scope\n")
    with log_kontext.lauf(ip="203.0.113.9", kanal="chat", weg="POST /api/chat"):
        e = H.eintrag()
    pruefe(e["ip"] == "203.0.113.9" and e["herkunft"].get("weg") == "http"
           and e["herkunft"].get("kanal") == "chat" and "api/chat" in e["herkunft"].get("anfrage", ""),
           "mit Anfrage-Kontext: Client-Adresse, Kanal, Anfrage")
    e = H.eintrag()
    pruefe(e["ip"] == "192.0.2.15" and e["herkunft"].get("einheit") == "session-172.scope",
           "ohne Anfrage-Kontext: Herkunft des Prozesses")
    z = H.ergaenzen({"ip": "203.0.113.50"})
    pruefe(z["ip"] == "203.0.113.50" and z["herkunft"].get("einheit"), "uebergebene Adresse bleibt, Herkunft kommt dazu")

    # ── 3. Senken ────────────────────────────────────────────────────────────
    # Der Vorfall: Prozess in der SSH-Sitzung 172 (Gegenstelle 192.0.2.15)
    print("[3] Senken")
    frisch()
    from backend import audit_log
    audit_log.AUDIT_FILE = TMP / "audit.jsonl"
    audit_log.log_tool("tor.probe", "shell_execute", {"command": "echo x >> README.md"}, 10, 5)
    a = json.loads(audit_log.AUDIT_FILE.read_text().splitlines()[-1])
    pruefe(a.get("ip") == "192.0.2.15" and (a.get("herkunft") or {}).get("beleg") == "logind",
           "Audit (Vorfall tor.probe): Gegenstelle mit Beleg im Eintrag")
    with log_kontext.lauf(ip="203.0.113.9", kanal="web"):
        audit_log.log_task("max", "auftrag", client_type="web", client_ip="203.0.113.9")
    a = json.loads(audit_log.AUDIT_FILE.read_text().splitlines()[-1])
    pruefe(a.get("ip") == "203.0.113.9" and a["herkunft"].get("weg") == "http", "Audit ueber HTTP: Client-Adresse")

    from backend import token_verbrauch as TV
    TV._DIR = TMP / "token"
    zl = TV.erfassen(anbieter="x", modell="m", usage=None, dauer_ms=1, fehler=False,
                     benutzer="tor.probe", dienst="__main__", kanal="", werkzeuge=[])
    gespeichert = json.loads(next(TV._DIR.glob("*.jsonl")).read_text().splitlines()[-1])
    pruefe(gespeichert.get("ip") == "192.0.2.15" and (gespeichert.get("her") or {}).get("einheit") == "session-172.scope",
           "Token-Erfassung: Adresse und Herkunft gespeichert")

    from backend import aktivitaet as AK
    AK.DATEI = TMP / "aktivitaet.jsonl"
    AK.eintragen("tor.probe", "wissen", "geaendert", "README.md")
    ak = json.loads(AK.DATEI.read_text().splitlines()[-1])
    pruefe((ak.get("details") or {}).get("ip") == "192.0.2.15" and (ak.get("herkunft") or {}).get("beleg") == "logind",
           "Aktivitaet: details.ip (die Oberflaeche zeigt es) aus der Herkunft, dazu die Herkunft")
    AK.eintragen("max", "wissen", "geaendert", "x", ip="203.0.113.60")
    ak = json.loads(AK.DATEI.read_text().splitlines()[-1])
    pruefe(ak["details"].get("ip") == "203.0.113.60", "Aktivitaet: uebergebene Adresse bleibt")

    # Zugriffsprotokoll (backend/zugriffs_log.py, 2026-12-06): EINE Schreibstelle
    from backend import zugriffs_log as ZL
    ZL.DATEI = TMP / "zugriff.jsonl"
    ZL._syslog = types.SimpleNamespace(info=lambda *a, **k: None)
    ZL.schreiben({"ts": 1, "benutzer": "tor.probe", "methode": "GET", "pfad": "/api/x"})
    zg = json.loads(ZL.DATEI.read_text().splitlines()[-1])
    pruefe(zg.get("ip") == "192.0.2.15" and (zg.get("herkunft") or {}).get("beleg") == "logind",
           "Zugriffsprotokoll: ohne Adresse traegt der Eintrag die Gegenstelle mit Beleg")
    ZL.schreiben({"ts": 1, "benutzer": "max", "ip": "203.0.113.61", "methode": "GET", "pfad": "/api/x"})
    zg = json.loads(ZL.DATEI.read_text().splitlines()[-1])
    pruefe(zg.get("ip") == "203.0.113.61" and zg.get("herkunft"), "Zugriffsprotokoll: uebergebene Adresse bleibt, Herkunft dazu")

    # Anonymisierer: Forensik-Ablage (backend/anonym_forensik.py, 2026-12-03)
    from backend import anonym_forensik as AF
    AF.DATA_DIR = TMP
    AF.DATEI = TMP / "anonym_forensik.jsonl"
    AF.SCHLUESSEL_DATEI = TMP / ".anonymkey"
    AF.speichern({"benutzer": "tor.probe", "kanal": "chat"}, {"PERSON_1": ["Probe", "PERSON"]})
    af = json.loads(AF.DATEI.read_text().splitlines()[-1])
    pruefe(af.get("ip") == "192.0.2.15" and (af.get("herkunft") or {}).get("beleg") == "logind",
           "Anonymisierer-Forensik: Gegenstelle mit Beleg im Eintrag")

    from backend import security_guard as SG
    SG._STATE_FILE = TMP / "security_state.json"
    SG.record_violation("tor.probe", "chat", "shell-write", detail="d", escalate=False)
    v = json.loads(SG._STATE_FILE.read_text())["violations"]["tor.probe"][-1]
    pruefe(v.get("ip") == "192.0.2.15" and (v.get("herkunft") or {}).get("sitzung_dienst") == "sshd",
           "Verstoss: leere Adresse aus der Herkunft gefuellt (vorher \"ip\": \"\")")
    SG.record_violation("max", "web", "shell-write", detail="d", ip="203.0.113.77", escalate=False)
    v = json.loads(SG._STATE_FILE.read_text())["violations"]["max"][-1]
    pruefe(v.get("ip") == "203.0.113.77" and v.get("herkunft"), "Verstoss: uebergebene Adresse bleibt")
    SG._mail = lambda *a, **k: None
    inc = SG._record("pentest.niemand", "chat", "heuristic", "persona", "text")
    pruefe(inc.get("ip") == "192.0.2.15" and inc.get("herkunft"), "Vorfall (Sperre): Adresse und Herkunft")

    from backend import sicherheits_log as SL

    class _Fang:
        zeilen: list = []

        def log(self, stufe, text):
            self.zeilen.append(text)

    SL._syslog = _Fang()
    SL.DATEI = TMP / "sicherheit.jsonl"
    SL._letzter_hash = SL._letzte_datei = SL._letzte_groesse = None
    SL.schluessel_setzen("test-geheimnis-herkunft")
    SL._selbst_geladen = True
    if not str(SL.DATEI).startswith(str(TMP)):
        abbruch("Sicherheitsprotokoll zeigt aus dem Sandkasten")
    e = SL.ereignis("anmeldung_fehlgeschlagen", benutzer="probe.niemand", ergebnis="401")
    pruefe(e.get("ip") == "192.0.2.15" and (e.get("herkunft") or {}).get("einheit") == "session-172.scope",
           "Sicherheitsprotokoll: Ereignis ohne Anfrage traegt die Gegenstelle")
    pruefe(any("192.0.2.15" in z for z in _Fang.zeilen), "auch die syslog-Kopie traegt sie")
    pruefe(SL.pruefen().get("ok"), "Kette ueber den Eintrag mit Herkunft gueltig")
    # Manipulation der Herkunft muss die Kette brechen. Fehlt das Feld, ist das
    # ein FAIL dieser Pruefung – kein Absturz (sonst Exit 2 statt Befund).
    zeilen = SL.DATEI.read_text().splitlines()
    roh = json.loads(zeilen[-1])
    hat_herkunft = isinstance(roh.get("herkunft"), dict)
    if hat_herkunft:
        roh["herkunft"]["ip"] = "203.0.113.1"
        SL.DATEI.write_text("\n".join(zeilen[:-1] + [json.dumps(roh, ensure_ascii=False)]) + "\n")
        SL._letzter_hash = SL._letzte_datei = SL._letzte_groesse = None
    pruefe(hat_herkunft and not SL.pruefen().get("ok"), "nachtraeglich geaenderte Herkunft bricht die Kette")

    # ── 4. Broker ────────────────────────────────────────────────────────────
    print("[4] Broker")
    from backend.broker import daemon, meta
    frisch()
    t = daemon._herkunft_text("uid=1001(jarvis) pid=101", voll=False)
    pruefe(t == " einheit=session-172.scope" and lg_aufrufe() == 0,
           "vor der Zulassung: nur die Einheit, kein loginctl (%r)" % t)
    peer = "uid=1001(jarvis) pid=101" + daemon._herkunft_text("uid=1001(jarvis) pid=101", voll=True)
    pruefe("ip=192.0.2.15(logind)" in peer and "sitzung=sshd:root" in peer and lg_aufrufe() == 1,
           "nach der Zulassung: Gegenstelle mit Beleg (%s)" % peer)
    pruefe(meta._peer_pid(peer) == 101, "die erweiterte Beschreibung liefert weiter die echte PID")
    proc(401, "0::/system.slice/jarvis.service\n")
    peer = "uid=1001(jarvis) pid=401" + daemon._herkunft_text("uid=1001(jarvis) pid=401", voll=True)
    meta.PROC = H.PROC
    pruefe(meta.vom_dienst(peer)[0] and "einheit=jarvis.service" in peer, "Dienst bleibt Dienst (vom_dienst)")
    proc(402, "0::/user.slice/user-1001.slice/user@1001.service/app.slice/jarvis.service\n")
    pruefe(not meta.vom_dienst("uid=1001(jarvis) pid=402")[0],
           "Benutzer-Einheit 'jarvis.service' ist nicht der Dienst (vom_dienst)")
    pruefe(daemon._herkunft_text("unbekannt", voll=True) == "", "ohne PID keine erfundene Herkunft")
except SystemExit:
    raise
except Exception as e:  # noqa: BLE001
    import traceback
    traceback.print_exc()
    abbruch("Ausnahme im Waechter: %s" % e)

print("\nERGEBNIS: %d OK, %d FAIL" % (OK, FAIL))
sys.exit(1 if FAIL else 0)
