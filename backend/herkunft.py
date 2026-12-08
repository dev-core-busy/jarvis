"""Herkunft an JEDEM Protokolleintrag: von WO kam die Aktion (Festlegung 2026-11-28).

WARUM: DEV 2026-11-27 18:49/18:55. Im Werkzeug-Audit (``data/logs/audit.jsonl``),
im Verstossprotokoll (``security_state.json``, ``"ip": ""``) und in der
Token-Erfassung stand fuer ``tor.probe`` KEINE Adresse – der Lauf kam aus
keinem HTTP-Einstieg, sondern aus einem Skript in einer SSH-Sitzung. Ermitteln
liess sich die Quelle nur ueber das sshd-Journal, also ueber einen Umweg, den
bei einem echten Angriff niemand rechtzeitig geht. Vorgabe des Betreibers:
mindestens die IP gehoert in den Eintrag, und zwar verfolgbar.

ZWEI WEGE, eine Antwort (``eintrag()``):

* **HTTP/WebSocket** – die Client-Adresse aus dem Lauf-Kontext
  (``backend/log_kontext.py``, gesetzt an den Einstiegen und vererbt).
* **Prozess** – ohne Anfrage-Kontext die Herkunft DIESES Prozesses laut
  System: cgroup (Kernel) -> Einheit; liegt er in einer Anmeldesitzung
  (``session-N.scope``), nennt ``logind`` Dienst und Gegenstelle
  (``loginctl show-session``, die dokumentierte Schnittstelle – die Datei unter
  /run/systemd/sessions traegt "Do not parse"). Eine ``systemd-run``-Einheit
  (``run-p<PID>-i<N>.service``, z. B. deploy/als_dienst.sh) traegt die PID des
  aufrufenden systemd-run im Namen; solange er laeuft, wird EINE Ebene weit
  dessen Herkunft genommen. Dienst, Sitzung und systemd-run gelten nur am
  VOLLEN cgroup-Pfad (Befund Mythos 5.2, N8) – der letzte Pfadteil ist frei
  waehlbar und dient nur der Anzeige. Erst danach die Umgebung (``SSH_CONNECTION``) – die
  ist eine ANGABE des Prozesses und wird als solche gekennzeichnet
  (``beleg="umgebung"`` statt ``"logind"``).

Im Dienst selbst ohne Anfrage (Zeitplaner, Hintergrundarbeit) bleibt die IP
leer und ``weg="dienst"`` sagt das ausdruecklich – eine leere IP ohne diese
Angabe waere wieder die Unterschlagung, gegen die das Modul gebaut ist.

Nur Standardbibliothek: die Broker-Kopie (root) nutzt ``prozess(pid)`` fuer
den Aufrufer laut SO_PEERCRED. Keine Inhalte – nur Metadaten (Adresse,
Einheit, PID, Kennung), deshalb auch im sensiblen Lauf (backend/sensibel.py).
"""
from __future__ import annotations

import os
import re
import subprocess
import threading
from pathlib import Path

PROC = Path("/proc")      # Waechter lenken um
LOGINCTL = "/usr/bin/loginctl"
_ZEITLIMIT = 2.0
_MAX_WERT = 80
_CACHE_MAX = 256

# Der Dienst ist GENAU diese cgroup, nicht "eine Einheit namens jarvis.service":
# der Dienstbenutzer hat einen eigenen User-Manager (DEV: user@1001.service),
# eine ``systemctl --user``-Einheit gleichen Namens laege unter
# ``/user.slice/…/app.slice/jarvis.service`` und hat denselben letzten
# Pfadteil (Befund Mythos 5.2, N8). Gleiche Konstante in broker/meta.py.
DIENST_CGROUP = "/system.slice/jarvis.service"

# Sitzung und systemd-run ebenso am VOLLEN Pfad (Befund Mythos 5.2, N8, zweiter
# Teil): der User-Manager jedes Kontos legt Einheiten mit frei gewaehltem Namen
# an (``systemd-run --user --scope --unit=session-172``) – sie liegen unter
# ``/user.slice/user-<uid>.slice/user@<uid>.service/…/session-172.scope`` und
# haetten am letzten Pfadteil die Gegenstelle der FREMDEN Sitzung 172 geerbt
# (z. B. die SSH-Anmeldung des Administrators). Echte Anmeldesitzungen legt nur
# logind an, und zwar genau unter ``/user.slice/user-<uid>.slice/``; echte
# ``systemd-run``-Einheiten nur der System-Manager unter ``/system.slice/``.
_SITZUNG = re.compile(r"^/user\.slice/user-(\d+)\.slice/session-([A-Za-z0-9]+)\.scope$")
_SYSTEMD_RUN = re.compile(r"^/system\.slice/run-p(\d+)-i\d+\.service$")
_MANAGER = re.compile(r"^/user\.slice/user-\d+\.slice/(user@\d+\.service)/")
_ERLAUBT = re.compile(r"[^A-Za-z0-9._:@()\-/]")

_lock = threading.Lock()
_cache: dict[tuple[int, str], dict] = {}


def _wert(v) -> str:
    """Feldwert ohne Leerraum, ohne '=' (Beschreibungen sind ``k=v``-Folgen –
    ein eingeschleustes ``pid=1`` darf keine zweite PID vortaeuschen), gekuerzt."""
    return _ERLAUBT.sub("_", str(v if v is not None else "").strip())[:_MAX_WERT]


def _lesen(pid: int, datei: str) -> str:
    try:
        return (PROC / str(pid) / datei).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _startzeit(pid: int) -> str:
    """Feld 22 aus /proc/<pid>/stat – mit der PID zusammen ein Schluessel, der
    eine wiederverwendete PID nicht fuer den alten Prozess haelt."""
    roh = _lesen(pid, "stat")
    rest = roh.rsplit(")", 1)[-1].split()
    return rest[19] if len(rest) > 19 else ""


def _cgroup_pfad(pid: int) -> str:
    """Voller cgroup-Pfad (v2; bei v1 die systemd-Zeile, sonst die erste)."""
    zeilen = [z for z in _lesen(pid, "cgroup").splitlines() if z.count(":") >= 2]
    pfade = [z.split(":", 2)[2] for z in zeilen]
    bevorzugt = [z.split(":", 2)[2] for z in zeilen if z.split(":", 2)[1] in ("", "name=systemd")]
    for p in bevorzugt + pfade:
        if p.rstrip("/"):
            return p.rstrip("/")
    return ""


def _einheit(pid: int) -> str:
    """Letzter Pfadteil der cgroup – nur zur ANZEIGE, nie als Identitaet."""
    return _cgroup_pfad(pid).rsplit("/", 1)[-1]


def _startzahl(pid: int) -> int | None:
    s = _startzeit(pid)
    return int(s) if s.isdigit() else None


def _uid(pid: int) -> str:
    for z in _lesen(pid, "status").splitlines():
        if z.startswith("Uid:"):
            teile = z.split()
            return teile[1] if len(teile) > 1 else ""
    return ""


def _logind(sitzung: str) -> dict:
    """Dienst, Gegenstelle und Anmeldename einer Sitzung laut logind.
    Leer, wenn die Sitzung schon beendet ist oder loginctl fehlt."""
    try:
        r = subprocess.run([LOGINCTL, "show-session", sitzung, "-p", "Remote", "-p", "RemoteHost",
                            "-p", "Service", "-p", "Name"],
                           capture_output=True, text=True, timeout=_ZEITLIMIT)
    except (OSError, subprocess.SubprocessError):
        return {}
    if r.returncode != 0:
        return {}
    werte = {}
    for z in r.stdout.splitlines():
        k, _, v = z.partition("=")
        werte[k.strip()] = v.strip()
    return werte


def _umgebung_ssh(pid: int, eigen: bool) -> str:
    """Erste Angabe aus SSH_CONNECTION ("<von> <port> <an> <port>")."""
    if eigen:
        roh = os.environ.get("SSH_CONNECTION", "")
    else:
        roh = ""
        for t in _lesen(pid, "environ").split("\0"):
            if t.startswith("SSH_CONNECTION="):
                roh = t.split("=", 1)[1]
                break
    return roh.split()[0] if roh.split() else ""


def _ermitteln(pid: int, eigen: bool, tiefe: int = 0) -> dict:
    pfad = _cgroup_pfad(pid)
    h: dict = {"weg": "prozess", "pid": pid, "uid": _wert(_uid(pid)),
               "einheit": _wert(pfad.rsplit("/", 1)[-1])}
    if pfad == DIENST_CGROUP:
        h["weg"] = "dienst"
        return h
    mg = _MANAGER.match(pfad)
    if mg:
        # Einheit des User-Managers: der Name ist frei gewaehlt – die Anzeige
        # sagt dazu, wessen Manager sie angelegt hat.
        h["manager"] = _wert(mg.group(1))
    m = _SITZUNG.match(pfad)
    if m:
        lg = _logind(m.group(2))
        h["sitzung"] = _wert(m.group(2))
        if lg.get("Service"):
            h["sitzung_dienst"] = _wert(lg["Service"])
        if lg.get("Name"):
            h["sitzung_konto"] = _wert(lg["Name"])
        if lg.get("Remote") == "yes" and lg.get("RemoteHost"):
            h["ip"] = _wert(lg["RemoteHost"])
            h["beleg"] = "logind"
            return h
    m = _SYSTEMD_RUN.match(pfad)
    if m and tiefe == 0:
        aufrufer = int(m.group(1))
        # Der aufrufende systemd-run startete VOR der Einheit; eine spaeter
        # gestartete PID gleicher Nummer ist ein anderer Prozess (Name per
        # prctl frei waehlbar), dessen Herkunft hier nichts belegt.
        s_auf, s_ich = _startzahl(aufrufer), _startzahl(pid)
        frueher = s_auf is not None and s_ich is not None and s_auf <= s_ich
        if frueher and _lesen(aufrufer, "comm").strip() == "systemd-run":
            oben = _ermitteln(aufrufer, False, tiefe + 1)
            h["aufrufer"] = {k: v for k, v in oben.items() if k != "aufrufer"}
            if oben.get("ip"):
                h["ip"] = oben["ip"]
                h["beleg"] = oben.get("beleg", "") + "+systemd-run"
                return h
    ssh = _umgebung_ssh(pid, eigen)
    if ssh:
        h["ip"] = _wert(ssh)
        h["beleg"] = "umgebung"
    return h


def prozess(pid: int | None = None) -> dict:
    """Herkunft eines Prozesses (ohne Angabe: dieser). Gecacht je
    (PID, Startzeit) – ein Prozess wechselt seine Sitzung nicht, und der
    Aufruf von loginctl soll nicht an jeder Protokollzeile haengen."""
    eigen = pid is None
    pid = os.getpid() if eigen else int(pid)
    schluessel = (pid, _startzeit(pid))
    with _lock:
        if schluessel in _cache:
            return dict(_cache[schluessel])
    h = _ermitteln(pid, eigen)
    with _lock:
        if len(_cache) >= _CACHE_MAX:
            _cache.pop(next(iter(_cache)))
        _cache[schluessel] = h
    return dict(h)


def kurz(h: dict) -> str:
    """Eine Zeile fuer Text-Protokolle: ``einheit=… ip=…(beleg)``, ohne Leerraum
    in den Werten (greppbar, und keine Felder einschleusbar)."""
    teile = []
    if h.get("einheit"):
        teile.append("einheit=" + (_wert(h["manager"]) + "/" if h.get("manager") else "")
                     + _wert(h["einheit"]))
    if h.get("sitzung_dienst"):
        teile.append("sitzung=" + _wert(h["sitzung_dienst"]) + ":" + _wert(h.get("sitzung_konto", "")))
    if h.get("ip"):
        teile.append("ip=" + _wert(h["ip"]) + ("(" + _wert(h["beleg"]) + ")" if h.get("beleg") else ""))
    return " ".join(teile)


def _kontext() -> dict:
    try:
        from backend import log_kontext
        return log_kontext.aktuell()
    except Exception:  # noqa: BLE001
        return {}


def eintrag() -> dict:
    """Felder fuer eine JSON-Senke: ``{"ip": …, "herkunft": {…}}``.

    Mit Anfrage-Kontext die Client-Adresse (``weg="http"``, dazu Kanal und
    Methode/Pfad); sonst die Herkunft des Prozesses. ``ip`` ist in beiden
    Faellen die Adresse, von der die Aktion ausging – ``herkunft.weg`` sagt,
    welche Art Adresse es ist."""
    k = _kontext()
    if k.get("ip"):
        h = {"weg": "http", "ip": k["ip"]}
        for f in ("kanal", "weg"):
            if k.get(f):
                h["kanal" if f == "kanal" else "anfrage"] = k[f]
        return {"ip": k["ip"], "herkunft": h}
    try:
        h = prozess()
    except Exception as e:  # noqa: BLE001
        # Ein Protokoll-Hilfsmittel darf nie einen Eintrag kosten – aber es
        # sagt, dass es nichts weiss, statt eine leere Adresse zu behaupten.
        h = {"weg": "unbekannt", "fehler": e.__class__.__name__}
    if k.get("kanal"):
        h["kanal"] = k["kanal"]
    return {"ip": h.get("ip", ""), "herkunft": h}


def ergaenzen(ziel: dict, ip_feld: str = "ip") -> dict:
    """``ziel`` um Adresse und Herkunft ergaenzen; eine vom Aufrufer schon
    gesetzte Adresse bleibt (sie ist die spezifischere)."""
    e = eintrag()
    if not ziel.get(ip_feld):
        ziel[ip_feld] = e["ip"]
    ziel.setdefault("herkunft", e["herkunft"])
    return ziel


def _reset_fuer_tests() -> None:
    with _lock:
        _cache.clear()
