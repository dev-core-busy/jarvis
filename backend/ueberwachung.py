#!/usr/bin/env python3
"""Serverueberwachung (Haertung B13, Checkliste 136).

WAS GEPRUEFT WIRD (alle 5 Minuten, jarvis-ueberwachung.timer, als root)
----------------------------------------------------------------------
* Dienste: eine aktivierte Unit (``is-enabled`` = enabled), die nicht laeuft,
  ist ein ALARM; jede Unit im Zustand ``failed`` eine WARNUNG. Eine Einheit von
  ``systemd-run`` heisst nur ``run-p231003-i231303`` – dort steht der Befehl
  dabei, OHNE Argumente (``befehl_kurz``). Hat SentinelOne sich selbst neu
  gestartet (Speichergrenze) und laeuft wieder, ist es ein Hinweis
  (``agent_neu_gestartet``, ECHT 2026-12-14); ab Fassung 26.3 heisst seine
  Einheit ``sentinel-agent-task-<uuid>`` (``_LAUF_NAME``).
* Freier Platz auf ``/`` und ``/var/log`` (je Dateisystem einmal): unter
  ``PLATZ_WARNUNG`` % eine Warnung, unter ``PLATZ_ALARM`` % ein Alarm.
* Ablauf des Server-Zertifikats: hoechstens 30 Tage = Warnung, hoechstens
  7 Tage oder abgelaufen = Alarm, unlesbar = Warnung.
* Fehlgeschlagene SSH-Anmeldungen (Journal von ssh.service) – gezaehlt je
  VERBINDUNG, nicht je Zeile (siehe ``ssh_fehlversuche``).
* Verworfene Pakete der Firewall (B11, Kernel-Journal):
  ``nft-out-drop`` mit der UID des Dienstbenutzers ist ein ALARM – der Dienst
  selbst wollte ins Netz und wurde abgewiesen; mit einer fremden UID eine
  Warnung; von den Sandbox-Benutzern ein Hinweis (dafuer gibt es die Sperre).
  ``nft-in-drop`` ist ein Hinweis mit Zaehler; ist die Drossel (5/min) in
  einem Lauf nahezu ausgeschoepft, eine Warnung.
* Ausgangsfilter (D1, ``deploy/security/ausgang.sh``): ``nft-aus-drop``
  (Sperrmodus) vom Dienstbenutzer ist ein ALARM – eine Funktion faellt aus,
  weil ihr eine Freigabe fehlt; von anderen Benutzern eine Warnung.
  ``nft-aus-frei`` (Protokollmodus, nichts verworfen) ist ein Hinweis.
* Dienstports 80/443 nur aus benannten Netzen (Haertungsliste 47/59/120,
  ``DIENST_NETZE`` in broker.conf): ein Zugriff aus einem Netz AUSSERHALB der
  Freigabe ist eine Warnung – im Modus "mitschreiben" (``nft-dienst-fremd``,
  zugelassen) wie im Modus "sperren" (``nft-in-drop`` auf 80/443, abgewiesen).
  Je Netz (/24 bzw. /64, wie der Netze-Helfer vorschlaegt); ein NEU auftauchendes
  Netz meldet sich erneut (Journal + Mail), auch wenn die Warnung schon steht.
  Netze, die inzwischen in der Freigabe stehen, fallen heraus – ebenso Netze,
  die inzwischen gesperrt sind (``DIENST_SPERREN``, seit 2026-12-17; firewall.sh
  verwirft sie ohne Protokollzeile, ein bewusst gesperrtes Netz ist kein Befund).
* Vermerkte Proben (``backend/probe_vermerk.py``): ein Verwurf (aus_drop,
  out_fremd) einer UID, die root VORHER mit Grund als Probe vermerkt hat, ist
  ein Hinweis „vermerkte Probe“ mit Grund und Urheber statt einer Warnung.
  Dienstbenutzer und Sandbox nie.

EREIGNISSE BLEIBEN 24 STUNDEN SICHTBAR
--------------------------------------
Eine Fehlanmeldung oder ein verworfenes Paket ist kein Zustand, der anhaelt:
im naechsten Lauf ist er vorbei. Damit ein Administrator ihn trotzdem sieht,
fuehrt der Zustand die Ereignisse ``HALTE_S`` lang mit und leitet daraus den
Befund ab.

ZURUECKSETZEN DER SSH-FEHLANMELDUNGEN (Betreiberentscheid 2026-11-29)
---------------------------------------------------------------------
Bis 2026-11-29 gab es bewusst KEIN Quittieren ueber die Oberflaeche – ein
Web-Weg, Befunde verschwinden zu lassen, waere ein Weg, Spuren wegzuerklaeren.
Anlass der Aenderung: eigene Fehlanmeldungen des Betreibers (ECHT 2026-11-28)
hielten das Zahnrad 24 h lang gelb, ohne dass es etwas zu tun gab. Jetzt geht
es fuer GENAU diese Befunde (``QUITTIERBAR``; seit 2026-12-03 auch die
Verwuerfe des Ausgangsfilters, seit 2026-12-17 die Zugriffe auf 80/443 von
ausserhalb der Freigabe, ``dienst_quittieren``) mit diesen Schranken:

* nur ueber den Broker mit Freigabe-Code (meta.py) – eine Web-Sitzung allein
  oder ein eingeschleuster Prozess des Dienstbenutzers reicht nicht;
* jede Ruecksetzung steht im Journal (``B13 QUITTIERT ssh: …``, wer, wie viele)
  und im Broker-Audit; die sshd-Zeilen selbst bleiben im Journal unberuehrt;
* geloescht werden nur die Ereignisse BIS zum Zeitpunkt der Ruecksetzung – ein
  Versuch danach erscheint sofort wieder. Die Zaehlschluessel (``ssh_gezaehlt``)
  bleiben, damit derselbe Versuch nicht erneut gezaehlt wird.

Lauf und Ruecksetzung schreiben denselben Zustand. Beide nehmen deshalb eine
Sperre (``flock`` auf die root-eigene Sperrdatei ``sperre`` mit 0600,
``_gesperrt``) vom Lesen bis zum Schreiben – sonst schriebe ein Lauf, der vor der Ruecksetzung gelesen hat, die
alten Ereignisse zurueck.

WOHIN GEMELDET WIRD
-------------------
1. Journal (syslog, Kennung ``jarvis-ueberwachung``, Facility daemon) – nur bei
   einer AENDERUNG (neu, Stufe geaendert, behoben) und fuer einen anhaltenden
   Alarm einmal je ``ERINNERN_S``. Jede Zeile beginnt mit ``B13 ALARM``,
   ``B13 WARNUNG`` oder ``B13 BEHOBEN`` – danach sucht eine zentrale Auswertung.
   Eine Ruecksetzung durch einen Administrator steht als ``B13 QUITTIERT``.
   Bei jedem Lauf zu schreiben wuerde das Journal fuellen und die eine wichtige
   Zeile unter tausend gleichen verstecken.
2. ``ZUSTAND_DATEI`` (root:jarvis 0640) – der Dienst liest sie (``lesen``) und
   zeigt Administratoren den Befund an der CPU-Anzeige. Die Sandbox-Benutzer
   koennen sie nicht lesen: sie nennt Quelladressen und Dienstnamen.

EIN STEHENGEBLIEBENER WAECHTER IST SELBST EIN BEFUND
----------------------------------------------------
Laeuft der Timer nicht mehr, aendert sich die Datei nicht – und eine Anzeige,
die den letzten Stand zeigt, sagte "alles in Ordnung". ``lesen`` meldet einen
Zustand, der aelter als ``VERALTET_S`` ist, deshalb als Warnung.

Das Modul importiert nur die Standardbibliothek: es laeuft als root aus der
root-eigenen Broker-Kopie (``/usr/local/lib/jarvis-broker/backend``) mit dem
System-Python, nicht aus /opt/jarvis (Befund K1).

Aufruf (root):  python3 -I ueberwachung.py --lauf | --zeigen
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import stat
import subprocess
import sys
import time
from pathlib import Path

ZUSTAND_DATEI = Path("/var/lib/jarvis-ueberwachung/zustand.json")
# Sperre fuer Lesen-bis-Schreiben: eigene Datei NEBEN dem Zustand, 0600 und
# root-eigen. NICHT unter /run (ProtectSystem=strict macht es fuer den Lauf
# schreibgeschuetzt, und die Unit kommt nur per system_haertung.sh von Hand).
SPERR_NAME = "sperre"
KONF_DATEI = Path("/etc/jarvis/ueberwachung.conf")
# AIDE-Abgleich (Nachlauf von dailyaidecheck.service, backend/aide_abgleich.py)
AIDE_ZUSTAND = Path("/var/lib/jarvis-aide/abgleich.json")
AIDE_DROPIN = Path("/etc/systemd/system/dailyaidecheck.service.d/80-jarvis-abgleich.conf")
# Der Timer laeuft taeglich um 01:50 mit bis zu 2 h Zufallsverzug (Debian-Unit)
AIDE_VERALTET_S = 2 * 86400 + 3 * 3600

TAKT_S = 300                 # Abstand der Laeufe (Timer)
VERALTET_S = 3 * TAKT_S      # drei verpasste Laeufe = der Waechter steht
HALTE_S = 24 * 3600          # so lange bleibt ein Ereignis sichtbar
VERLAUF_MAX = 10             # so viele Laeufe mit SSH-Fehlversuchen nennt der Befund
ERINNERN_S = 24 * 3600       # anhaltender Alarm: Erinnerung im Journal
# Geladener Satz des Ausgangsfilters (deploy/security/ausgang.sh, ABLAGE)
AUSGANG_ABLAGE = Path("/etc/jarvis/ausgang.nft")
# Freigabe der Dienstports (DIENST_NETZE + SSH_NETZE, wie firewall.sh sie liest)
BROKER_KONF = Path("/etc/jarvis/broker.conf")
DIENST_PORTE = ("80", "443")
# Befunde je Netz: ein neues Netz meldet sich erneut, auch bei gleicher Stufe
NETZ_BEFUNDE = ("dienst_fremd", "dienst_gesperrt")
NETZE_MAX = 10               # so viele Netze nennt ein Befund (die haeufigsten)
CRYPTTAB = Path("/etc/crypttab")
PLATTE_NAME = "jarvis-datendisk"   # wie NAME in broker/datendisk.py (Waechter: test_datendisk.py)
SPERRE_S = 60                # so lange wartet ein Lauf/eine Ruecksetzung auf die Sperre
# Befunde, die ein Administrator zuruecksetzen darf: Befund-ID -> Ereignisart.
# NUR Ereignisse, keine Zustaende (ein Dienst, der nicht laeuft, kaeme im
# naechsten Lauf wieder – ein Zuruecksetzen waere dort eine Taeuschung).
QUITTIERBAR = {"ssh": "ssh", "aus_dienst": "aus_dienst", "aus_drop": "aus_drop",
               "dienst_fremd": "dienst_fremd", "dienst_gesperrt": "dienst_gesperrt"}
# Verwuerfe des Ausgangsfilters – beide setzt der Abschnitt "Ausgangsfilter" in einem Zug zurueck
AUSGANG_BEFUNDE = ("aus_dienst", "aus_drop")

# Vorgaben – ueberschreibbar in KONF_DATEI (root-eigen, siehe konf_laden)
VORGABE = {
    "DIENSTE": ("jarvis.service jarvis-broker.service jarvis-firewall.service "
                "jarvis-egress.service jarvis-ausgang.service ausgangsfilter.service whatsapp-bridge.service auditd.service "
                "ssh.service chrony.service sentinelone.service"),
    "PFADE": "/ /var/log",
    "PLATZ_WARNUNG": "15",
    "PLATZ_ALARM": "5",
    "ZERT": "/opt/jarvis/certs/server.crt",
    "ZERT_WARNUNG_TAGE": "30",
    "ZERT_ALARM_TAGE": "7",
    "SSH_UNIT": "ssh.service",
    # Fehlversuche in EINEM Lauf, ab denen es ein Alarm ist (Durchprobieren)
    "SSH_ALARM": "10",
    # nft-in-drop-Zeilen in einem Lauf, ab denen die Drossel als ausgeschoepft
    # gilt: 5/min x 5 min = 25 moeglich
    "IN_WARNUNG": "20",
    "DIENSTBENUTZER": "jarvis",
    "SANDBOX_PRAEFIX": "jarvis_sandbox",
}

# Namen kurzlebiger Einheiten, die nichts ueber den Vorgang sagen: von systemd-run
# vergeben (ohne --unit) oder vom SentinelOne-Agenten ab 26.3 (vorher nahm er die
# von systemd-run; ECHT 2026-12-25: sein Selbstneustart kam dadurch als Warnung).
_LAUF_NAME = re.compile(r"(?:run-(?:p\d+-i\d+|u\d+|r[0-9a-f]{8,32})|"
                        r"sentinel-agent-task-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\.(?:service|scope)")
AGENT_UNIT = "sentinelone.service"
AGENT_BEFEHL = "/opt/sentinelone/bin/sentinelctl"
_WORT = re.compile(r"[a-z][a-z\-]{1,19}")
_GEHEIM_WORT = re.compile(r"pass|secret|token|key|cred|pwd|pw$|auth|login|geheim|kennwort")

STUFEN = ("ok", "info", "warnung", "alarm")
# Zustaende von ``systemctl is-active``, die kein Ausfall sind
UEBERGANG = ("active", "activating", "deactivating", "reloading", "refreshing")


def _rang(stufe: str) -> int:
    return STUFEN.index(stufe) if stufe in STUFEN else 0


# ── Konfiguration ────────────────────────────────────────────────────────────

def konf_laden(pfad: Path = KONF_DATEI) -> dict:
    """Vorgaben plus KONF_DATEI. Gelesen wird nur eine root-eigene Datei, die
    weder Gruppe noch andere beschreiben koennen – sonst bestimmte ein anderer
    Benutzer, welche Dienste und Pfade der root-Waechter (nicht) ansieht. Nur
    bekannte Schluessel; ``source`` waere Codeausfuehrung."""
    konf = dict(VORGABE)
    try:
        st = pfad.stat()
    except OSError:
        return konf
    if st.st_uid != 0 or st.st_mode & 0o022 or not pfad.is_file() or pfad.is_symlink():
        konf["_konf_fehler"] = "%s ist nicht root-eigen oder fremd beschreibbar - ignoriert" % pfad
        return konf
    for zeile in pfad.read_text(encoding="utf-8", errors="replace").split("\n"):  # nur an \n (Befund R1)
        zeile = zeile.strip()
        if not zeile or zeile.startswith("#") or "=" not in zeile:
            continue
        k, v = zeile.split("=", 1)
        k = k.strip()
        if k in VORGABE:
            konf[k] = v.strip().strip('"').strip("'")
    return konf


def _zahl(konf: dict, k: str) -> float:
    try:
        return float(konf.get(k, VORGABE[k]))
    except (TypeError, ValueError):
        return float(VORGABE[k])


# ── Sammeln (nur hier wird das System gefragt) ───────────────────────────────

def _befehl(argv: list[str], timeout: int = 30) -> tuple[int, str]:
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                           env=dict(os.environ, LC_ALL="C", SYSTEMD_COLORS="0"))
        return p.returncode, p.stdout
    except (OSError, subprocess.TimeoutExpired) as e:
        return 99, str(e)


def befehl_kurz(argv: list[str]) -> str:
    """Programmname und hoechstens zwei schlichte Unterbefehle, sonst nichts.

    Der SentinelOne-Agent ruft ``sentinelctl control restart --passphrase <wert>``
    auf (ECHT 2026-12-14). Der Zustand ist fuer den Dienstbenutzer lesbar und geht
    in Mail und Journal – deshalb wird nicht geschwaerzt, sondern nur uebernommen,
    was sicher kein Wert ist: Schluss beim ersten Argument, das kein einfaches
    kleingeschriebenes Wort ist, und nach jedem Wort, dem ein Geheimnis folgt."""
    if not argv:
        return ""
    name = re.sub(r"[^\w.+\-]", "", argv[0].rsplit("/", 1)[-1])[:40]
    aus = [name]
    for wort in argv[1:3]:
        if _GEHEIM_WORT.search(aus[-1].lower()) or not _WORT.fullmatch(wort):
            break
        aus.append(wort)
    return " ".join(aus) + (" …" if len(argv) > len(aus) else "")


def einheiten_lesen(text: str) -> dict[str, dict]:
    """Ausgabe von ``systemctl show`` fuer mehrere Units (Bloecke, Leerzeile
    dazwischen) -> {Id: Angaben}. Die Argumente verlassen diese Funktion nie."""
    aus: dict[str, dict] = {}
    for block in text.split("\n\n"):
        f: dict[str, str] = {}
        for zeile in block.splitlines():
            k, trenner, v = zeile.partition("=")
            if trenner:
                f.setdefault(k, v)
        if not f.get("Id"):
            continue
        m = re.search(r"\bargv\[\]=(.*?) ; ignore_errors=", f.get("ExecStart", ""))
        argv = m.group(1).split() if m else []

        def zahl(k: str) -> int:
            w = f.get(k, "").lstrip("@")
            return int(w) if w.isdigit() else 0
        aus[f["Id"]] = {"kurzlebig": f.get("Transient") == "yes",
                        "befehl": befehl_kurz(argv),
                        "agent_neustart": argv[:3] == [AGENT_BEFEHL, "control", "restart"],
                        "aktiv": f.get("ActiveState") == "active",
                        "gestartet": zahl("ExecMainStartTimestampMonotonic"),
                        "aktiv_seit": zahl("ActiveEnterTimestampMonotonic"),
                        "aktiv_uhr": zahl("ActiveEnterTimestamp")}
    return aus


def _einheiten(units: list[str]) -> dict[str, dict]:
    """Angaben zu den kurzlebigen Units und – zum Vergleich – zum Agenten."""
    lauf_units = [u for u in units if _LAUF_NAME.fullmatch(u)][:50]
    if not lauf_units:
        return {}
    argv = ["systemctl", "show", "--timestamp=unix"]
    for k in ("Id", "Transient", "ExecStart", "ActiveState", "ExecMainStartTimestampMonotonic",
              "ActiveEnterTimestampMonotonic", "ActiveEnterTimestamp"):
        argv += ["-p", k]
    rc, out = _befehl(argv + ["--"] + lauf_units + [AGENT_UNIT])
    return einheiten_lesen(out) if rc == 0 else {}


def agent_neu_gestartet(unit: str, einheiten: dict[str, dict]) -> bool:
    """Hat der Befehl dieser gescheiterten Unit den Agenten wirklich neu gestartet?

    ``sentinelctl`` endet dabei mit Fehler, weil der Agent, mit dem es spricht,
    sich gerade beendet. Verlangt ist, dass der Agent laeuft UND erst NACH dem
    Befehl gestartet wurde: ein abgewiesener Versuch (falsche Passphrase) laesst
    den alten Agenten laufen und bleibt eine Warnung."""
    e, agent = einheiten.get(unit) or {}, einheiten.get(AGENT_UNIT) or {}
    return bool(e.get("kurzlebig") and e.get("agent_neustart") and agent.get("aktiv")
                and 0 < e.get("gestartet", 0) < agent.get("aktiv_seit", 0))


def _journal(argv: list[str], cursor: str) -> tuple[list[dict], str]:
    """Neue Journal-Eintraege seit ``cursor`` (beim ersten Lauf: die letzten
    zwei Takte). Ein ungueltiger Cursor (Journal rotiert) faellt auf dasselbe
    Fenster zurueck, statt den ganzen Bestand erneut zu melden."""
    basis = ["journalctl", "--no-pager", "-o", "json", "-q"] + argv
    versuche = []
    if cursor:
        versuche.append(basis + ["--after-cursor", cursor])
    versuche.append(basis + ["--since", "-%ds" % (2 * TAKT_S)])
    for argv_ in versuche:
        rc, out = _befehl(argv_, timeout=60)
        if rc != 0:
            continue
        eintraege, neu = [], cursor
        for zeile in out.splitlines():
            try:
                e = json.loads(zeile)
            except ValueError:
                continue
            msg = e.get("MESSAGE", "")
            if isinstance(msg, list):          # nicht-UTF-8: Bytefolge
                msg = bytes(x & 0xFF for x in msg).decode("utf-8", "replace")
            msg = _mit_kennung(str(msg), e.get("SYSLOG_IDENTIFIER"))
            try:
                zeit = int(e.get("__REALTIME_TIMESTAMP", "0")) / 1e6
            except ValueError:
                zeit = 0.0
            eintraege.append({"zeit": zeit, "msg": str(msg)})
            neu = e.get("__CURSOR", neu)
        return eintraege, neu
    return [], cursor


def _mit_kennung(msg: str, kennung) -> str:
    """Eine Zeile, die NICHT der Kernel selbst nach /dev/kmsg schreibt (Facility
    user – z. B. eine Probe als root), zerlegt journald in SYSLOG_IDENTIFIER
    ``nft-out-drop`` und den Rest; das Praefix fehlt dann im Text (auf DEV
    gemessen 2026-11-20). Echte Firewall-Zeilen tragen es im Text. Fuer die
    Auswertung wird beides gleich: Kennung wieder voran."""
    if isinstance(kennung, str) and re.fullmatch(r"nft-(?:(?:in|out|fwd)-drop|aus-(?:drop|frei))", kennung) \
            and not msg.startswith(kennung + ":"):
        return kennung + ": " + msg
    return msg


def _uid(name: str) -> int | None:
    try:
        import pwd
        return pwd.getpwnam(name).pw_uid
    except (KeyError, ImportError):
        return None


def _sandbox_uids(praefix: str) -> list[int]:
    try:
        import pwd
        return sorted(p.pw_uid for p in pwd.getpwall() if p.pw_name.startswith(praefix))
    except ImportError:
        return []


def _zert_ablauf(pfad: str) -> tuple[float | None, str]:
    """Ablaufzeit (Epoche) des Zertifikats, oder (None, Grund)."""
    if not Path(pfad).is_file():
        return None, "Datei fehlt: %s" % pfad
    rc, out = _befehl(["openssl", "x509", "-noout", "-enddate", "-dateopt", "iso_8601", "-in", pfad])
    m = re.search(r"notAfter=(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d)Z", out) if rc == 0 else None
    if m:
        return _utc(m.group(1) + " " + m.group(2), "%Y-%m-%d %H:%M:%S"), ""
    # Aeltere OpenSSL ohne -dateopt: "notAfter=Nov  9 12:53:09 2028 GMT" (LC_ALL=C)
    rc, out = _befehl(["openssl", "x509", "-noout", "-enddate", "-in", pfad])
    m = re.search(r"notAfter=(\w{3}\s+\d+ \d\d:\d\d:\d\d \d{4}) GMT", out) if rc == 0 else None
    if m:
        return _utc(re.sub(r"\s+", " ", m.group(1)), "%b %d %H:%M:%S %Y"), ""
    return None, "nicht lesbar: %s" % pfad


def _utc(text: str, fmt: str) -> float:
    import calendar
    return float(calendar.timegm(time.strptime(text, fmt)))


def _ausgang_sperre() -> bool | None:
    """Sperrt der Ausgangsfilter (D1)? True = Sperrmodus, False = Protokollmodus
    oder entfernt, None = nicht feststellbar (dann bleibt alles wie gemessen).

    Gelesen wird der gespeicherte Satz, NICHT ``nft``: die Unit laeuft mit
    PrivateNetwork=yes, also in einem leeren Netz-Namensraum – dort gibt es die
    Tabelle nie, und ``nft`` endet mit demselben Exit 1 wie nach dem Entfernen.
    Bis 2026-12-02 galt der Filter deshalb IMMER als abgeschaltet, und jeder
    Verwurf wurde geloescht: der Alarm "Dienst abgewiesen" konnte nie kommen
    (DEV gemessen). ``ausgang.sh`` legt die Datei erst nach dem Laden ab und
    entfernt sie mit ``--entfernen``."""
    try:
        text = AUSGANG_ABLAGE.read_text(encoding="utf-8")
    except FileNotFoundError:
        return False
    except (OSError, UnicodeDecodeError):
        return None
    m = re.search(r"\bhook output\b[^\n]*\bpolicy (accept|drop)\b", text)
    return None if m is None else m.group(1) == "drop"


def _konf_wert(text: str, schluessel: str) -> str:
    """Letzte Zeile gewinnt, Anfuehrungszeichen weg – wie ``_netze_aus_konf`` in firewall.sh."""
    wert = ""
    for z in text.split("\n"):  # nur an \n (Befund R1)
        m = re.match(r"\s*" + schluessel + r"\s*=\s*(.*)$", z)
        if m:
            wert = m.group(1).replace('"', "").replace("'", "")
    return wert


def aide_aktiv(pfad: Path | None = None) -> bool:
    """Ist die Integritaetspruefung eingeschaltet? ``AIDE_PRUEFUNG=aus`` in
    broker.conf schaltet sie ab (Schalter in der Oberflaeche, mit Freigabe-Code).
    Vorgabe an; eine unlesbare Datei zaehlt als an – im Zweifel wird geprueft
    und gemeldet, nicht geschwiegen.
    Gelesen wird ueber ``aide_abgleich.aktiv_aus`` – dieselbe Lesart wie der
    Abgleich und system_haertung.sh (root-eigen, nicht fremd beschreibbar, nur
    genau ``aus``/``"aus"``). Ein ausdruecklicher ``pfad`` (Tests) verlangt das
    eigene Konto als Eigentuemer."""
    try:
        modul = _aide_modul()
    except Exception:  # noqa: BLE001 - ohne Modul im Zweifel pruefen
        return True
    return modul.aktiv_aus(pfad or BROKER_KONF, os.getuid() if pfad is not None else 0)


def _aide_modul():
    """aide_abgleich liegt neben dieser Datei (wie mail_meldung)."""
    try:
        from backend import aide_abgleich  # type: ignore
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import aide_abgleich  # type: ignore
    return aide_abgleich


def _dienst_freigabe(pfad: Path | None = None) -> list[str] | None:
    """Netze, aus denen 80/443 frei sind: DIENST_NETZE plus SSH_NETZE (firewall.sh
    nimmt die SSH-Netze immer dazu). ``[]`` = DIENST_NETZE leer, also aus allen
    Netzen (nichts zu melden); ``None`` = nicht lesbar (dann bleibt alles, wie
    gemessen). Ein ungueltiger Eintrag laesst firewall.sh abbrechen – hier wird er
    uebergangen, die Anzeige soll nicht an ihm haengen."""
    import ipaddress
    try:
        text = (pfad or BROKER_KONF).read_bytes().decode(encoding="utf-8")
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError):
        return None
    dienst = _konf_wert(text, "DIENST_NETZE").split()
    if not dienst:
        return []
    netze = []
    for t in dienst + _konf_wert(text, "SSH_NETZE").split():
        try:
            n = str(ipaddress.ip_network(t, strict=False))
        except ValueError:
            continue
        if n not in netze:
            netze.append(n)
    return netze


def _dienst_sperre(pfad: Path | None = None) -> list[str]:
    """Gesperrte Netze fuer 80/443 (``DIENST_SPERREN``). Nicht lesbar = ``[]``:
    dann faellt nichts heraus, es bleibt bei der Meldung (sicherer Fehler)."""
    import ipaddress
    try:
        text = (pfad or BROKER_KONF).read_bytes().decode(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    netze = []
    for t in _konf_wert(text, "DIENST_SPERREN").split():
        try:
            n = str(ipaddress.ip_network(t, strict=False))
        except ValueError:
            continue
        if n not in netze:
            netze.append(n)
    return netze


def _quellnetz(adresse: str) -> str | None:
    """Adresse -> /24 (IPv4) bzw. /64 (IPv6) – dieselbe Rechnung wie
    ``broker/fernzugang._quellnetz`` (der Netze-Helfer schlaegt diese Groesse vor;
    Gleichheit prueft tests/test_ueberwachung.py)."""
    import ipaddress
    try:
        a = ipaddress.ip_address(adresse)
    except ValueError:
        return None
    a = getattr(a, "ipv4_mapped", None) or a
    if a.is_loopback:
        return None
    return str(ipaddress.ip_network(f"{a}/{24 if a.version == 4 else 64}", strict=False))


def _abgedeckt(ips: list, freigabe: list[str]) -> bool:
    """Liegen ALLE gesehenen Adressen eines Netzes in der Freigabe? Dann ist es
    inzwischen aufgenommen – auch wenn nur die eine Adresse eingetragen wurde."""
    import ipaddress
    netze = []
    for n in freigabe:
        try:
            netze.append(ipaddress.ip_network(n, strict=False))
        except ValueError:
            continue
    if not ips or not netze:
        return False
    for ip in ips:
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            return False
        a = getattr(a, "ipv4_mapped", None) or a
        if not any(a.version == n.version and a in n for n in netze):
            return False
    return True


def _platte_gesperrt(crypttab: Path = CRYPTTAB, karten: Path = Path("/dev/mapper")) -> bool:
    """Ist die Datenplatte verschluesselt und noch nicht entsperrt? Dann steht Jarvis, und ohne
    Oberflaeche sagt es dem Administrator nur diese Meldung (Haertung D4, broker/datendisk.py)."""
    try:
        eingerichtet = any(z.split()[:1] == [PLATTE_NAME] for z in crypttab.read_text(encoding="utf-8").splitlines())
    except (OSError, UnicodeDecodeError):
        return False
    return eingerichtet and not (karten / PLATTE_NAME).exists()


def sammeln(konf: dict, vorher: dict) -> dict:
    """Alle Eingaben eines Laufs. Getrennt von ``auswerten``, damit die
    Auswertung ohne System pruefbar ist (tests/test_ueberwachung.py)."""
    eing: dict = {"dienste": {}, "fehlgeschlagen": [], "platz": {}}
    for unit in konf["DIENSTE"].split():
        _, en = _befehl(["systemctl", "is-enabled", unit])
        _, ak = _befehl(["systemctl", "is-active", unit])
        eing["dienste"][unit] = {"enabled": (en.strip().splitlines() or [""])[0],
                                 "active": (ak.strip().splitlines() or [""])[0]}
    rc, out = _befehl(["systemctl", "list-units", "--state=failed", "--no-legend", "--plain", "--all"])
    if rc == 0:
        eing["fehlgeschlagen"] = [z.split()[0] for z in out.splitlines() if z.split()]
    eing["einheiten"] = _einheiten(eing["fehlgeschlagen"])
    for pfad in konf["PFADE"].split():
        try:
            st = os.statvfs(pfad)
            eing["platz"][pfad] = {"frei": st.f_bavail * st.f_frsize, "gesamt": st.f_blocks * st.f_frsize,
                                   "geraet": os.stat(pfad).st_dev}
        except OSError as e:
            eing["platz"][pfad] = {"fehler": str(e)}
    eing["zert_ablauf"], eing["zert_fehler"] = _zert_ablauf(konf["ZERT"])
    cur = vorher.get("cursor") or {}
    eing["ssh"], c_ssh = _journal(["-u", konf["SSH_UNIT"]], cur.get("ssh", ""))
    eing["kern"], c_kern = _journal(["-k"], cur.get("kern", ""))
    eing["cursor"] = {"ssh": c_ssh, "kern": c_kern}
    eing["uid_dienst"] = _uid(konf["DIENSTBENUTZER"])
    eing["uid_sandbox"] = _sandbox_uids(konf["SANDBOX_PRAEFIX"])
    eing["ausgang_sperre"] = _ausgang_sperre()
    eing["dienst_freigabe"] = _dienst_freigabe()
    eing["dienst_sperre"] = _dienst_sperre()
    try:
        eing["aide_eingerichtet"] = AIDE_DROPIN.stat().st_mtime
    except OSError:
        eing["aide_eingerichtet"] = None
    eing["aide"] = _lesen_roh(AIDE_ZUSTAND) or None
    eing["aide_aktiv"] = aide_aktiv()
    eing["platte_gesperrt"] = _platte_gesperrt()
    # Vermerkte Proben (backend/probe_vermerk.py): nur ein root-eigenes Register zaehlt
    try:
        eing["proben"] = _probe_modul().lesen()
    except Exception:  # noqa: BLE001 - ohne Register bleibt jeder Verwurf, was er ist
        eing["proben"] = []
    return eing


# ── Auswerten (rein, ohne System) ────────────────────────────────────────────

_IP_PORT = re.compile(r"(?P<ip>(?:\d{1,3}\.){3}\d{1,3}|[0-9A-Fa-f]*:[0-9A-Fa-f:]+) port (?P<port>\d+)")
_IP = re.compile(r"\bfrom (?P<ip>(?:\d{1,3}\.){3}\d{1,3}|[0-9A-Fa-f]*:[0-9A-Fa-f:]+)")
# Zeilen, mit denen eine Verbindung als GESCHEITERT feststeht. "Failed
# publickey" gehoert NICHT dazu: ein Client bietet seine Schluessel der Reihe
# nach an, und mit LogLevel VERBOSE (B9) steht fuer jeden abgelehnten eine
# solche Zeile – auch vor einem "Accepted" (auf ECHT gemessen 2026-11-20).
# Gibt der Client danach auf, folgt "Connection closed by authenticating user".
_SSH_FEHL = re.compile(
    r"^(?:Failed (?:password|keyboard-interactive\S*) for"
    r"|Invalid user "
    r"|Connection (?:closed|reset) by (?:authenticating|invalid) user "
    r"|error: maximum authentication attempts exceeded"
    r"|Disconnecting (?:authenticating|invalid) user .*Too many authentication failures"
    r"|User \S+ from \S+ not allowed because )")
_SSH_OK = re.compile(r"^Accepted \S+ for ")
_SSH_USER = re.compile(r"(?:user|for|User) (?:invalid user )?(?P<u>[^\s]+) (?:from )?")


def ssh_fehlversuche(eintraege: list[dict]) -> list[dict]:
    """Gescheiterte VERBINDUNGEN: je (IP, Port) einmal, auch wenn sshd zwei
    Zeilen dafuer schreibt ("Invalid user x" + "Connection reset by invalid
    user x"); eine Verbindung mit "Accepted" zaehlt nie. Zeilen ohne Port
    (AllowUsers) zaehlen je Zeile."""
    verb: dict = {}
    for i, e in enumerate(eintraege):
        msg = e["msg"].strip()
        m = _IP_PORT.search(msg)
        if m:
            schluessel = "%s:%s" % (m.group("ip"), m.group("port"))
            ip = m.group("ip")
        else:
            mi = _IP.search(msg)
            if not mi:
                continue
            schluessel, ip = "%s:-%d:%d" % (mi.group("ip"), int(e["zeit"]), i), mi.group("ip")
        v = verb.setdefault(schluessel, {"ip": ip, "fehl": False, "ok": False, "zeit": e["zeit"], "user": ""})
        if _SSH_OK.match(msg):
            v["ok"] = True
        elif _SSH_FEHL.match(msg):
            v["fehl"] = True
            v["zeit"] = e["zeit"]
            mu = _SSH_USER.search(msg)
            if mu and not v["user"]:
                v["user"] = mu.group("u")
    return [dict(v, schluessel=k) for k, v in verb.items() if v["fehl"] and not v["ok"]]


# Ausgangsfilter (D1, deploy/security/ausgang.sh): nft-aus-drop im Sperrmodus,
# nft-aus-frei im Protokollmodus (nichts verworfen, nur aufgezeichnet)
# Dienstports aus einem Netz ausserhalb der Freigabe, Modus "mitschreiben"
_NFT = re.compile(r"nft-(?:(?P<r>in|out|fwd)-drop|aus-(?P<a>drop|frei)|(?P<d>dienst-fremd)): ")


def nft_zeilen(eintraege: list[dict]) -> list[dict]:
    aus = []
    for e in eintraege:
        m = _NFT.search(e["msg"])
        if not m:
            continue
        felder = dict(re.findall(r"\b([A-Z]+)=(\S*)", e["msg"][m.end():]))
        richtung = "dienst_fremd" if m.group("d") else (m.group("r") or "aus_" + m.group("a"))
        aus.append({"richtung": richtung, "zeit": e["zeit"], "src": felder.get("SRC", ""),
                    "dst": felder.get("DST", ""), "dpt": felder.get("DPT", ""),
                    "uid": felder.get("UID", "")})
    return aus


def _befund(bid: str, art: str, stufe: str, text: str, **werte) -> dict:
    return {"id": bid, "art": art, "stufe": stufe, "text": text, "werte": werte}


def _gb(n: float) -> str:
    return ("%.1f GB" % (n / 1e9)).replace(".", ",")


def _uhr(t: float) -> str:
    return time.strftime("%d.%m. %H:%M", time.localtime(t))


def auswerten(eing: dict, vorher: dict, konf: dict, jetzt: float) -> tuple[dict, list[tuple[str, str]]]:
    """Neuer Zustand + Journal-Meldungen [(stufe, text)] aus den Eingaben."""
    befunde: list[dict] = []

    # Zuerst: der Betreff der Mail ist der erste Befund, und hier steht, was zu tun ist. Die
    # stehenden Dienste darunter sind nur die Folge.
    if eing.get("platte_gesperrt"):
        befunde.append(_befund("platte", "platte_gesperrt", "alarm",
                               "Die Datenplatte ist nach dem Neustart noch gesperrt, Jarvis steht. "
                               "Per SSH anmelden und ausfuehren: sudo jarvis-datendisk entsperren",
                               befehl="sudo jarvis-datendisk entsperren"))

    # Dienste. Uebergaenge zaehlen nicht als Ausfall – auch "deactivating"
    # nicht: auf ECHT traf der erste Lauf am 2026-11-21 genau die 5 Sekunden
    # eines Neustarts von jarvis.service und meldete einen Alarm, der keiner
    # war. Ein Neustart durchlaeuft deactivating -> activating ohne "inactive";
    # ein haengendes Beenden endet in failed oder inactive und wird dann gemeldet.
    for unit, z in sorted(eing.get("dienste", {}).items()):
        if z.get("enabled") in ("enabled", "enabled-runtime") \
                and z.get("active") not in UEBERGANG:
            befunde.append(_befund("dienst:" + unit, "dienst_aus", "alarm",
                                   "%s ist aktiviert, laeuft aber nicht (%s)" % (unit, z.get("active") or "?"),
                                   unit=unit, zustand=z.get("active", "")))
    einheiten = eing.get("einheiten") or {}
    fehl, neustarts = [], 0
    for unit in sorted(set(eing.get("fehlgeschlagen") or [])):
        if agent_neu_gestartet(unit, einheiten):
            neustarts += 1
            continue
        # Der Name einer systemd-run-Einheit sagt nichts – der Befehl schon
        befehl = (einheiten.get(unit) or {}).get("befehl") if _LAUF_NAME.fullmatch(unit) else ""
        fehl.append("%s (%s)" % (unit, befehl) if befehl else unit)
    if neustarts:
        uhr = einheiten[AGENT_UNIT].get("aktiv_uhr") or jetzt
        befunde.append(_befund("agent_neustart", "agent_neustart", "info",
                               "Der Virenschutz SentinelOne wurde neu gestartet (%s) und laeuft wieder" % _uhr(uhr),
                               anzahl=neustarts, zuletzt=uhr))
    if fehl:
        befunde.append(_befund("failed", "units_failed", "warnung",
                               "Units im Zustand failed: %s" % ", ".join(fehl), units=fehl))

    # Platz – je Dateisystem einmal (auf ECHT liegt /var/log auf /)
    gesehen = set()
    for pfad, p in eing.get("platz", {}).items():
        if "fehler" in p:
            befunde.append(_befund("platz:" + pfad, "platz_fehler", "warnung",
                                   "Freier Platz auf %s nicht messbar: %s" % (pfad, p["fehler"]), pfad=pfad))
            continue
        if p.get("geraet") in gesehen or not p.get("gesamt"):
            continue
        gesehen.add(p.get("geraet"))
        anteil = 100.0 * p["frei"] / p["gesamt"]
        stufe = "alarm" if anteil < _zahl(konf, "PLATZ_ALARM") else \
            "warnung" if anteil < _zahl(konf, "PLATZ_WARNUNG") else ""
        if stufe:
            befunde.append(_befund("platz:" + pfad, "platz", stufe,
                                   "Auf %s sind nur noch %.1f %% frei (%s)" % (pfad, anteil, _gb(p["frei"])),
                                   pfad=pfad, prozent=round(anteil, 1), frei=p["frei"]))

    # Zertifikat
    ab = eing.get("zert_ablauf")
    if ab is None:
        befunde.append(_befund("zert", "zert_fehler", "warnung",
                               "Server-Zertifikat nicht pruefbar: %s" % (eing.get("zert_fehler") or "?"),
                               grund=eing.get("zert_fehler") or ""))
    else:
        tage = (ab - jetzt) / 86400.0
        stufe = "alarm" if tage <= _zahl(konf, "ZERT_ALARM_TAGE") else \
            "warnung" if tage <= _zahl(konf, "ZERT_WARNUNG_TAGE") else ""
        if stufe:
            befunde.append(_befund("zert", "zert_ablauf", stufe,
                                   ("Server-Zertifikat ist abgelaufen (%s)" if tage < 0 else
                                    "Server-Zertifikat laeuft in %d Tagen ab (%%s)" % int(tage))
                                   % time.strftime("%d.%m.%Y", time.localtime(ab)),
                                   tage=int(tage), ablauf=ab))

    # Ereignisse: neue anhaengen, alte (> HALTE_S) verwerfen. Zurueckgesetzte
    # Arten (``quittieren``) verlieren alles bis zum Zeitpunkt der Ruecksetzung –
    # die Quittung selbst wird HALTE_S lang mitgefuehrt.
    quittiert = {k: q for k, q in (vorher.get("quittiert") or {}).items()
                 if k in QUITTIERBAR and isinstance(q, dict) and jetzt - float(q.get("zeit") or 0) <= HALTE_S}
    ereignisse = [e for e in (vorher.get("ereignisse") or []) if jetzt - e.get("zeit", 0) <= HALTE_S
                  and not _vor_quittung(e, quittiert)]
    gezaehlt = {k: t for k, t in (vorher.get("ssh_gezaehlt") or {}).items() if jetzt - t <= HALTE_S}
    ssh_neu = [v for v in ssh_fehlversuche(eing.get("ssh") or []) if v["schluessel"] not in gezaehlt]
    for v in ssh_neu:
        gezaehlt[v["schluessel"]] = v["zeit"] or jetzt
    if len(gezaehlt) > 2000:            # Deckel: ein Durchprobieren darf die Datei nicht aufblaehen
        gezaehlt = dict(sorted(gezaehlt.items(), key=lambda kv: kv[1])[-2000:])
    if ssh_neu:
        letzte = max(ssh_neu, key=lambda v: v["zeit"])
        ereignisse.append({"zeit": jetzt, "art": "ssh", "anzahl": len(ssh_neu),
                           "ip": letzte["ip"], "user": letzte["user"],
                           "ips": sorted({v["ip"] for v in ssh_neu})[:10]})

    uid_dienst = eing.get("uid_dienst")
    freigabe = eing.get("dienst_freigabe")
    sandbox = {str(u) for u in eing.get("uid_sandbox") or []}
    proben = eing.get("proben") or []
    zaehl: dict = {}
    for z in nft_zeilen(eing.get("kern") or []):
        if z["richtung"] == "out":
            art = "out_dienst" if uid_dienst is not None and z["uid"] == str(uid_dienst) else \
                "out_sandbox" if z["uid"] in sandbox else "out_fremd"
        elif z["richtung"] == "aus_drop":
            # Sperrmodus: der Dienst selbst abgewiesen = eine Funktion faellt aus
            art = "aus_dienst" if uid_dienst is not None and z["uid"] == str(uid_dienst) else "aus_drop"
        elif z["richtung"] == "aus_frei":
            art = "aus_frei"
        elif z["richtung"] == "dienst_fremd":
            art = "dienst_fremd"
        elif z["richtung"] == "in" and z["dpt"] in DIENST_PORTE and freigabe:
            # Modus "sperren": 80/443 aus einem fremden Netz endet im allgemeinen
            # Verwurf. Nur mit einer Liste – ohne sind 80/443 aus allen Netzen frei.
            art = "dienst_gesperrt"
        else:
            art = z["richtung"] + "_drop"
        # Vermerkte Probe (ECHT 09.12.2026: "wer ist nobody, war das ein Angriff?"):
        # gewollt abgewiesen, Grund und Urheber stehen dabei. Nie fuer den Dienst
        # (aus_dienst/out_dienst bleiben ein Ausfall) und nie fuer die Sandbox.
        probe = None
        if art in ("aus_drop", "out_fremd") and proben and z["zeit"]:
            probe = _probe_modul().zutreffend(proben, z["uid"], z["zeit"])
            if probe:
                art = "probe"
        # Nach einer Ruecksetzung gelesen, aber davor verworfen: gehoert zum
        # zurueckgesetzten Stand. Das Ereignis traegt die Zeit des LAUFS – ohne
        # diese Pruefung kaeme die Warnung bis zu TAKT_S spaeter wieder.
        if z["zeit"] and _vor_quittung({"art": art, "zeit": z["zeit"]}, quittiert):
            continue
        e = zaehl.setdefault(art, {"zeit": jetzt, "art": art, "anzahl": 0, "ziele": [], "uids": []})
        e["anzahl"] += 1
        ziel = "%s:%s" % (z["dst"] if z["richtung"] in ("out", "aus_drop", "aus_frei") else z["src"], z["dpt"])
        if ziel not in e["ziele"] and len(e["ziele"]) < 10:
            e["ziele"].append(ziel)
        if z["uid"] and z["uid"] not in e["uids"]:
            e["uids"].append(z["uid"])
        if art in NETZ_BEFUNDE:
            netz = _quellnetz(z["src"])
            netze = e.setdefault("netze", {})
            # Deckel je Lauf: ein Durchmustern vieler Netze darf den Zustand nicht aufblaehen
            if netz and (netz in netze or len(netze) < 200):
                n = netze.setdefault(netz, {"anzahl": 0, "ips": []})
                n["anzahl"] += 1
                if z["src"] not in n["ips"] and len(n["ips"]) < 5:
                    n["ips"].append(z["src"])
        if probe:
            g = "%s (%s)" % (probe.get("grund", ""), probe.get("wer", ""))
            e.setdefault("gruende", [])
            if g not in e["gruende"] and len(e["gruende"]) < 5:
                e["gruende"].append(g)
    ereignisse.extend(zaehl.values())
    # Sperrt der Ausgangsfilter nicht mehr (entfernt oder Protokollmodus), sind
    # seine Verwuerfe Vergangenheit: nichts wird mehr abgewiesen. Sonst blieb
    # das Zahnrad nach dem Abschalten 24 h rot (ECHT 2026-11-28) – der Alarm
    # meldete einen Ausfall, den es nicht mehr gab. Das Journal behaelt sie.
    if eing.get("ausgang_sperre") is False:
        ereignisse = [e for e in ereignisse if e.get("art") not in ("aus_dienst", "aus_drop")]
    # Dienstports: was inzwischen in der Freigabe steht, ist erledigt – auch
    # rueckwirkend (aufnehmen ist der Weg, die Warnung loszuwerden). Ohne Liste
    # (80/443 aus allen Netzen) gibt es nichts zu melden. Ebenso erledigt ist,
    # was inzwischen GESPERRT ist (der zweite Weg, seit 2026-12-17).
    sperre = eing.get("dienst_sperre") or []
    if freigabe is not None or sperre:
        bleibt = []
        for e in ereignisse:
            if e.get("art") in NETZ_BEFUNDE:
                alle = e.get("netze") or {}
                netze = {k: v for k, v in alle.items()
                         if (freigabe is None or (freigabe and not _abgedeckt(v.get("ips") or [], freigabe)))
                         and not (sperre and _abgedeckt(v.get("ips") or [], sperre))}
                if not netze:
                    continue
                # Abziehen statt neu summieren: jenseits des Deckels gezaehlte Zugriffe bleiben
                weg = sum(int(v.get("anzahl") or 0) for k, v in alle.items() if k not in netze)
                e = dict(e, netze=netze, anzahl=max(0, int(e.get("anzahl") or 0) - weg))
            bleibt.append(e)
        ereignisse = bleibt

    def summe(art):
        es = [e for e in ereignisse if e["art"] == art]
        return sum(e["anzahl"] for e in es), es

    n, es = summe("ssh")
    if n:
        spitze = max(e["anzahl"] for e in es)
        letzt = es[-1]
        befunde.append(_befund("ssh", "ssh_fehl", "alarm" if spitze >= _zahl(konf, "SSH_ALARM") else "warnung",
                               "%d fehlgeschlagene SSH-Anmeldungen in 24 h, zuletzt %s von %s%s"
                               % (n, _uhr(letzt["zeit"]), letzt["ip"],
                                  (" (Benutzer %s)" % letzt["user"]) if letzt.get("user") else ""),
                               anzahl=n, spitze=spitze, ip=letzt["ip"], user=letzt.get("user", ""),
                               zuletzt=letzt["zeit"],
                               # Die einzelnen Laeufe, juengster zuerst: das Zahnrad
                               # klappt sie auf (ein Klick muss etwas zeigen). Gedeckelt;
                               # die Gesamtzahl steht in "anzahl", "verlauf_gesamt" sagt,
                               # wie viele Laeufe es waren.
                               verlauf=[{"zeit": e["zeit"], "anzahl": e["anzahl"],
                                         "ips": list(e.get("ips") or [e.get("ip", "")])[:10],
                                         "user": e.get("user", "")}
                                        for e in reversed(es)][:VERLAUF_MAX],
                               verlauf_gesamt=len(es)))
    for art, stufe, satz in (
            ("out_dienst", "alarm", "Der Dienstbenutzer wollte ins Netz und wurde abgewiesen: %d Pakete in 24 h, Ziele %s"),
            ("out_fremd", "warnung", "Abgewiesene Verbindungen eines unerwarteten Benutzers (UID %s): %d Pakete in 24 h"),
            ("out_sandbox", "info", "Abgewiesene Internetzugriffe der Sandbox: %d Pakete in 24 h"),
            ("fwd_drop", "info", "Verworfene weitergeleitete Pakete: %d in 24 h"),
            ("aus_dienst", "alarm", "Der Ausgangsfilter hat Verbindungen des Dienstbenutzers verworfen: %d Pakete in 24 h, Ziele %s"),
            ("aus_drop", "warnung", "Der Ausgangsfilter hat Verbindungen ohne Freigabe verworfen: %d Pakete in 24 h, Ziele %s"),
            ("aus_frei", "info", "Verbindungen ohne Freigabe (nur aufgezeichnet): %d in 24 h, Ziele %s")):
        n, es = summe(art)
        if not n:
            continue
        ziele = sorted({z for e in es for z in e.get("ziele", [])})[:10]
        uids = sorted({u for e in es for u in e.get("uids", [])})
        if art in ("out_dienst", "aus_dienst", "aus_drop", "aus_frei"):
            text = satz % (n, ", ".join(ziele))
        elif art == "out_fremd":
            text = satz % (", ".join(uids), n)
        else:
            text = satz % n
        befunde.append(_befund(art, art, stufe, text, anzahl=n, ziele=ziele, uids=uids,
                               zuletzt=es[-1]["zeit"]))
    for art, satz in (
            ("dienst_fremd", "Zugriffe auf die Weboberflaeche aus Netzen ausserhalb der Freigabe "
                             "(zugelassen, nur aufgezeichnet): %d in 24 h, Netze %s"),
            ("dienst_gesperrt", "Zugriffe auf die Weboberflaeche aus Netzen ausserhalb der Freigabe "
                                "abgewiesen: %d in 24 h, Netze %s")):
        n, es = summe(art)
        if not n:
            continue
        je_netz: dict = {}
        for e in es:
            for k, v in (e.get("netze") or {}).items():
                je_netz[k] = je_netz.get(k, 0) + int(v.get("anzahl") or 0)
        alle = sorted(je_netz, key=lambda k: (-je_netz[k], k))
        b = _befund(art, art, "warnung", satz % (n, ", ".join(alle[:NETZE_MAX])),
                    anzahl=n, netze=alle[:NETZE_MAX], netze_gesamt=len(alle), zuletzt=es[-1]["zeit"])
        # Alle Netze (nicht nur die angezeigten): daran misst sich "neu" beim Melden
        b["netze_alle"] = alle[:500]
        befunde.append(b)
    n, es = summe("probe")
    if n:
        ziele = sorted({z for e in es for z in e.get("ziele", [])})[:10]
        gruende = []
        for e in es:
            for g in e.get("gruende", []):
                if g not in gruende:
                    gruende.append(g)
        befunde.append(_befund("probe", "probe", "info",
                               "Vermerkte Probe, gewollt abgewiesen: %d Pakete in 24 h, Ziele %s – %s"
                               % (n, ", ".join(ziele), "; ".join(gruende[:5])),
                               anzahl=n, ziele=ziele, uids=sorted({u for e in es for u in e.get("uids", [])}),
                               gruende=gruende[:5], zuletzt=es[-1]["zeit"]))
    n, es = summe("in_drop")
    if n:
        spitze = max(e["anzahl"] for e in es)
        voll = spitze >= _zahl(konf, "IN_WARNUNG")
        befunde.append(_befund("in_drop", "in_drop", "warnung" if voll else "info",
                               ("Verworfene eingehende Verbindungen: %d in 24 h" % n)
                               + (" – die Drossel war in einem Lauf ausgeschoepft (%d), es wurde mehr verworfen als protokolliert" % spitze
                                  if voll else ""),
                               anzahl=n, spitze=spitze, quellen=sorted({z for e in es for z in e.get("ziele", [])})[:10],
                               zuletzt=es[-1]["zeit"]))
    if konf.get("_konf_fehler"):
        befunde.append(_befund("konf", "konf_fehler", "warnung", konf["_konf_fehler"]))

    # AIDE-Abgleich: ein offener Abgleich wartet auf die Durchsicht eines
    # Administrators – bis dahin bleibt der alte Stand, und jede Nacht meldet
    # AIDE dieselben Aenderungen weiter. Ein Abgleich, der nicht mehr laeuft,
    # ist selbst ein Befund (dieselbe Ueberlegung wie VERALTET_S).
    aide_ki = ""
    # Ausgeschaltet (AIDE_PRUEFUNG=aus): keine AIDE-Befunde – sonst meldete das
    # Zahnrad nach einem Tag "seit … nicht mehr gelaufen", obwohl das gewollt ist.
    # Fehlt das Feld (aelterer Aufrufer), gilt sie als eingeschaltet.
    if eing.get("aide_eingerichtet") and eing.get("aide_aktiv", True) is not False:
        a = eing.get("aide") or {}
        zeit = a.get("zeit") or 0
        # Solange die KI-Pruefung laeuft, ist noch nichts durchzusehen. Nach der
        # Frist (mit Luft fuer den Zeitgeber) steht der Befund wieder da.
        if aide_wartet(a, jetzt):
            aide_ki = str(a.get("kennung") or "")
        elif a.get("zustand") == "offen" and a.get("offen_anzahl") != 0:
            # 0 offen: nur die Paketverwaltung kam dazwischen, das loest die naechste Nacht
            befunde.append(_befund("aide", "aide_offen", "warnung",
                                   "AIDE: %d Aenderung(en) seit dem letzten Stand nicht erklaert (Pruefung %s) – "
                                   "Durchsicht unter Einstellungen > KI & System > Paket-Updates und Integritaet"
                                   % (a.get("offen_anzahl", 0), _uhr(zeit)),
                                   anzahl=a.get("offen_anzahl", 0), kennung=a.get("kennung", ""),
                                   zuletzt=zeit))
        elif a.get("zustand") == "fehler":
            befunde.append(_befund("aide", "aide_fehler", "warnung",
                                   "AIDE-Abgleich gescheitert: %s" % (a.get("grund") or "?"),
                                   grund=a.get("grund") or "?"))
        juengst = zeit or eing["aide_eingerichtet"]
        if jetzt - juengst > AIDE_VERALTET_S:
            befunde.append(_befund("aide_alt", "aide_veraltet", "warnung",
                                   "AIDE-Abgleich seit %s nicht mehr gelaufen" % _uhr(juengst),
                                   zuletzt=juengst))

    # "seit" und "gemeldet" aus dem Vorzustand fortfuehren; Meldungen bei Aenderung
    alt = {b["id"]: b for b in (vorher.get("befunde") or [])}
    meldungen: list[tuple[str, str]] = []
    for b in befunde:
        a = alt.get(b["id"])
        gleich = a is not None and a.get("stufe") == b["stufe"]
        b["seit"] = a.get("seit", jetzt) if gleich else jetzt
        b["gemeldet"] = a.get("gemeldet", 0) if gleich else 0
        # Ein Netz, das im letzten Lauf nicht dabei war: das ist die Nachricht
        neues_netz = gleich and b["art"] in NETZ_BEFUNDE \
            and bool(set(b.get("netze_alle") or []) - set(a.get("netze_alle") or []))
        if b["stufe"] in ("warnung", "alarm"):
            erinnern = b["stufe"] == "alarm" and jetzt - b["gemeldet"] >= ERINNERN_S
            if not gleich or erinnern or not b["gemeldet"] or neues_netz:
                meldungen.append((b["stufe"], "B13 %s %s: %s" % (b["stufe"].upper(), b["id"], b["text"])))
                b["gemeldet"] = jetzt
    neu_ids = {b["id"] for b in befunde}
    for bid, a in alt.items():
        if bid not in neu_ids and a.get("stufe") in ("warnung", "alarm"):
            meldungen.append(("behoben", "B13 BEHOBEN %s: %s" % (bid, a.get("text", ""))))

    befunde.sort(key=lambda b: (-_rang(b["stufe"]), b["id"]))
    zustand = {
        "version": 1, "zeit": jetzt, "takt_s": TAKT_S,
        "stufe": befunde[0]["stufe"] if befunde else "ok",
        "befunde": befunde, "ereignisse": ereignisse, "ssh_gezaehlt": gezaehlt,
        "cursor": eing.get("cursor") or vorher.get("cursor") or {},
        "quittiert": quittiert,
        # Auftrag an den Dienst: dieser Abgleich wartet auf die KI-Pruefung
        "aide_ki": aide_ki,
    }
    return zustand, meldungen


def aide_wartet(z: dict, jetzt: float) -> bool:
    """Wartet der Abgleich noch auf die KI-Pruefung (backend/aide_ki.py)?"""
    ki = z.get("ki") if isinstance(z.get("ki"), dict) else {}
    try:
        return z.get("zustand") == "offen" and ki.get("stand") == "wartet" and jetzt <= float(ki.get("bis") or 0) + 900
    except (TypeError, ValueError):
        return False


def _vor_quittung(ereignis: dict, quittiert: dict) -> bool:
    """Liegt das Ereignis vor der Ruecksetzung seiner Art?"""
    for bid, art in QUITTIERBAR.items():
        q = quittiert.get(bid)
        if q and ereignis.get("art") == art and float(ereignis.get("zeit") or 0) <= float(q.get("zeit") or 0):
            return True
    return False


# ── Ablage ───────────────────────────────────────────────────────────────────

def _lesen_roh(pfad: Path) -> dict:
    try:
        return json.loads(pfad.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def schreiben(zustand: dict, pfad: Path = ZUSTAND_DATEI, gruppe: str = "jarvis") -> None:
    """Atomar, root:<gruppe> 0640. Ohne die Gruppe (fremdes System) 0600."""
    pfad.parent.mkdir(parents=True, exist_ok=True)
    tmp = pfad.with_name(pfad.name + ".tmp")
    tmp.write_text(json.dumps(zustand, ensure_ascii=False, indent=1), encoding="utf-8")
    modus = 0o600
    try:
        import grp
        os.chown(tmp, 0, grp.getgrnam(gruppe).gr_gid)
        modus = 0o640
    except (KeyError, ImportError, PermissionError):
        pass
    os.chmod(tmp, modus)
    os.replace(tmp, pfad)


def melden(meldungen: list[tuple[str, str]]) -> None:
    import syslog
    prio = {"alarm": syslog.LOG_CRIT, "warnung": syslog.LOG_WARNING, "behoben": syslog.LOG_NOTICE,
            "quittiert": syslog.LOG_NOTICE}
    syslog.openlog("jarvis-ueberwachung", 0, syslog.LOG_DAEMON)
    for stufe, text in meldungen:
        syslog.syslog(prio.get(stufe, syslog.LOG_INFO), text)
    syslog.closelog()


def _probe_modul():
    """probe_vermerk liegt neben dieser Datei (wie mail_meldung)."""
    try:
        from backend import probe_vermerk  # type: ignore
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import probe_vermerk  # type: ignore
    return probe_vermerk


def _mail_modul():
    """mail_meldung liegt neben dieser Datei – als Skript (Broker-Kopie, -I)
    ohne Paket, im Test als ``backend.mail_meldung``."""
    try:
        from backend import mail_meldung  # type: ignore
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import mail_meldung  # type: ignore
    return mail_meldung


_MELDUNG = re.compile(r"^B13 (ALARM|WARNUNG|BEHOBEN) (\S+): ")

# Befunde, die eine EIGENE Mailquelle schon meldet. DEV 27.11.2026: der
# AIDE-Abgleich mailte um 02:36 seine 28 offenen Eintraege (Quelle "aide"),
# drei Minuten spaeter kam dieselbe Sache noch einmal als "Serverueberwachung:
# WARNUNG: 28 Aenderung(en) … nicht erklaert". Ein Befund = eine Mail. Der
# Abgleich mailt "offen" und "fehler" selbst (aide_abgleich.mail_melden); dass er
# gar nicht mehr laeuft, kann er nicht melden – "aide_alt" bleibt deshalb hier.
# Journal und Zahnrad zeigen weiterhin alles.
NICHT_MAILEN = frozenset({"aide"})


def mail_melden(meldungen: list[tuple[str, str]], zustand: dict | None = None,
                vorher: dict | None = None) -> dict | None:
    """Dieselben Meldungen wie im Journal als EINE Mail (Quelle "ueberwachung"),
    also auch nur bei einer Aenderung – aber in der Sprache der Oberflaeche:
    der Text jedes Befunds kommt aus seiner Art und seinen Werten
    (mail_meldung.befund_text, dieselben Vorlagen wie am Zahnrad). Der
    Journaltext bleibt deutsch. Ob die Quelle an ist, entscheidet mail_meldung;
    ein Fehler dort haelt die Ueberwachung nie an."""
    if not meldungen:
        return None
    try:
        mm = _mail_modul()
        k = mm.konf()
        sp, marke = k.get("sprache", "de"), k.get("marke", "Jarvis")
        jetzt_b = {b["id"]: b for b in (zustand or {}).get("befunde") or []}
        alt_b = {b["id"]: b for b in (vorher or {}).get("befunde") or []}
        zeilen = []
        for stufe, roh in meldungen:
            m = _MELDUNG.match(roh)
            b = None
            if m:
                if m.group(2) in NICHT_MAILEN:
                    continue
                b = (alt_b if m.group(1) == "BEHOBEN" else jetzt_b).get(m.group(2))
            if b is None:
                # Kein Befund zur Zeile (unbekannte Form): die Journalzeile unveraendert
                zeilen.append((stufe, roh))
                continue
            etikett = mm.text("mvm.ue_" + stufe, stufe.upper(), sp)
            zeilen.append((stufe, "%s: %s" % (etikett, mm.befund_text(b, sp, marke))))
        if not zeilen:
            return None
        oberste = max((s for s, _ in zeilen), key=lambda s: {"alarm": 3, "warnung": 2}.get(s, 1))
        erste = next(t for s, t in zeilen if s == oberste)
        betreff = erste if len(zeilen) == 1 else \
            "%s %s" % (erste, mm.text("mvm.ue_weitere", "(+{n} weitere)", sp, n=len(zeilen) - 1))
        return mm.senden("ueberwachung", betreff, "\n".join(t for _, t in zeilen))
    except Exception as e:  # noqa: BLE001
        print("Mail nicht verschickt: %s" % e, file=sys.stderr)
        return None


class SperreFehler(RuntimeError):
    """Die Sperre des Zustands war nicht zu bekommen (gehalten oder unsicher)."""


def _sperre_oeffnen(sperre: Path) -> int:
    """Sperrdatei oeffnen bzw. anlegen – NUR, wenn sie dem eigenen Konto
    gehoert und niemand sonst sie oeffnen kann.

    Befund Mythos 5.2 N4 (2026-11-30): bis dahin galt ``flock`` auf das
    Zustandsverzeichnis (0755). Jeder lokale Benutzer konnte es lesend oeffnen,
    die Sperre halten und damit jeden Lauf anhalten. Eine Datei mit 0600 kann
    ein fremdes Konto gar nicht oeffnen, also auch nicht sperren. Kein
    Symlink (O_NOFOLLOW), nur eine gewoehnliche Datei, Ordner nicht fremd
    beschreibbar (sonst liesse sich die Datei austauschen)."""
    euid = os.geteuid()
    ordner = os.lstat(sperre.parent)
    fremd_schreibbar = ordner.st_mode & 0o002 or (ordner.st_mode & 0o020 and ordner.st_gid != os.getegid())
    if not stat.S_ISDIR(ordner.st_mode) or ordner.st_uid != euid or fremd_schreibbar:
        raise SperreFehler("Sperre der Überwachung unsicher: Ordner %s gehört nicht uid %d "
                           "oder ist fremd beschreibbar" % (sperre.parent, euid))
    try:
        fd = os.open(sperre, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    except OSError as e:
        raise SperreFehler("Sperre der Überwachung nicht zu öffnen (%s): %s" % (sperre, e)) from e
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_uid != euid:
        os.close(fd)
        raise SperreFehler("Sperre der Überwachung unsicher: %s ist keine eigene Datei" % sperre)
    # Bewusst doppelt zum 0600 beim Anlegen: das gilt nur fuer eine NEUE
    # Datei, eine vorhandene (von Hand angelegt, alte umask) zieht erst dies nach.
    if st.st_mode & 0o077:
        os.fchmod(fd, 0o600)
    return fd


@contextlib.contextmanager
def _gesperrt(pfad: Path, warten_s: float | None = None):
    """Exklusive Sperre fuer Lesen-bis-Schreiben des Zustands.

    ``flock`` auf eine eigene Sperrdatei, nicht auf die Zustandsdatei:
    ``schreiben`` ersetzt diese per ``os.replace`` – eine Sperre auf der alten
    Datei schuetzte danach nichts mehr. Die Sperrdatei wird nie ersetzt oder
    geloescht (sonst saehen zwei Prozesse zwei Inodes). Wirft ``SperreFehler``,
    wenn die Sperre nach ``SPERRE_S`` nicht frei ist oder unsicher waere."""
    pfad.parent.mkdir(parents=True, exist_ok=True)
    fd = _sperre_oeffnen(pfad.parent / SPERR_NAME)
    try:
        ende = time.monotonic() + (SPERRE_S if warten_s is None else warten_s)
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= ende:
                    raise SperreFehler("Zustand der Überwachung ist gesperrt (laufender Lauf?)")
                time.sleep(0.2)
        yield
    finally:
        os.close(fd)        # gibt die Sperre frei


def lauf(pfad: Path = ZUSTAND_DATEI) -> int:
    konf = konf_laden()
    try:
        with _gesperrt(pfad):
            vorher = _lesen_roh(pfad)
            jetzt = time.time()
            zustand, meldungen = auswerten(sammeln(konf, vorher), vorher, konf, jetzt)
            schreiben(zustand, pfad)
    except SperreFehler as e:
        # Ein Lauf, der die Sperre nicht bekommt, wertet nichts aus – das ist
        # selbst ein Alarm (Befund N4: sonst endete er mit einem Stacktrace,
        # ohne Journalzeile und ohne Mail).
        ausfall = [("alarm", "B13 ALARM sperre: %s" % e)]
        melden(ausfall)
        mail_melden(ausfall)
        print(ausfall[0][1], file=sys.stderr)
        return 1
    melden(meldungen)
    mail_melden(meldungen, zustand, vorher)
    for stufe, text in meldungen:
        print(text)
    print("Stufe: %s, %d Befund(e)" % (zustand["stufe"], len(zustand["befunde"])))
    return 0


def quittieren(bid: str, wer: str, pfad: Path | None = None, jetzt: float | None = None) -> dict:
    """Einen Ereignis-Befund zuruecksetzen (Broker-Ops ``broker.ssh_fehl_zuruecksetzen``
    und ``broker.ausgang``, Freigabe-Code prueft meta.py). Entfernt Befund und Ereignisse bis JETZT,
    vermerkt die Quittung im Zustand und meldet sie ins Journal. Ohne Befund
    ist es kein Fehler (der Administrator sah einen Stand von vor dem Lauf),
    es wird dann auch nichts gemeldet."""
    if bid not in QUITTIERBAR:
        return {"ok": False, "meldung": "Dieser Befund lässt sich nicht zurücksetzen"}
    wer = re.sub(r"[^\w.@$-]", "_", str(wer or ""))[:64] or "?"
    art = QUITTIERBAR[bid]
    pfad = ZUSTAND_DATEI if pfad is None else pfad
    try:
        with _gesperrt(pfad):
            z = _lesen_roh(pfad)
            if not z or "zeit" not in z:
                return {"ok": False, "meldung": "Zustand der Überwachung nicht lesbar"}
            jetzt = time.time() if jetzt is None else jetzt
            befund = next((b for b in z.get("befunde") or [] if isinstance(b, dict) and b.get("id") == bid), None)
            try:
                anzahl = int(((befund or {}).get("werte") or {}).get("anzahl") or 0)
            except (TypeError, ValueError):
                anzahl = 0
            z["ereignisse"] = [e for e in z.get("ereignisse") or []
                               if not (isinstance(e, dict) and e.get("art") == art)]
            z["befunde"] = [b for b in z.get("befunde") or [] if not (isinstance(b, dict) and b.get("id") == bid)]
            z["stufe"] = max((b.get("stufe", "ok") for b in z["befunde"]), key=_rang, default="ok")
            q = dict(z.get("quittiert") or {})
            q[bid] = {"zeit": jetzt, "wer": wer, "anzahl": anzahl}
            z["quittiert"] = q
            schreiben(z, pfad)
    except SperreFehler as e:
        return {"ok": False, "meldung": str(e)}
    if befund is not None:
        melden([("quittiert", "B13 QUITTIERT %s: %s – zurueckgesetzt von %s"
                 % (bid, befund.get("text", ""), wer))])
    einheit = {"ssh": "Fehlanmeldung(en)", "dienst_fremd": "Zugriff(e)", "dienst_gesperrt": "Zugriff(e)"}
    return {"ok": True, "entfernt": anzahl, "befund": befund is not None,
            "meldung": "%d %s zurückgesetzt" % (anzahl, einheit.get(bid, "Paket(e)"))}


def ausgang_quittieren(wer: str) -> dict:
    """Beide Warnungen des Ausgangsfilters zuruecksetzen – auf Knopfdruck und nach
    jedem Anwenden neuer Freigaben (meta.py): die Verwuerfe davor entstanden unter
    Regeln, die nicht mehr gelten. Bis 2026-12-03 blieb das Zahnrad nach dem
    Freigeben bis zu 24 h stehen. Was weiter abgewiesen wird, meldet der naechste
    Lauf neu; das Journal behaelt alles. Ohne Ueberwachung gibt es nichts zu tun."""
    if not ZUSTAND_DATEI.exists():
        return {"ok": True, "entfernt": 0, "meldung": "Serverüberwachung nicht eingerichtet"}
    entfernt = 0
    for bid in AUSGANG_BEFUNDE:
        erg = quittieren(bid, wer)
        if not erg.get("ok"):
            return dict(erg, entfernt=entfernt)
        entfernt += erg["entfernt"]
    return {"ok": True, "entfernt": entfernt, "meldung": "%d Paket(e) zurückgesetzt" % entfernt}


def dienst_quittieren(wer: str) -> dict:
    """Beide Warnungen zu 80/443 von ausserhalb der Freigabe zuruecksetzen
    (``dienst_fremd`` = mitgeschrieben, ``dienst_gesperrt`` = abgewiesen) –
    Broker-Op ``broker.dienst_netze`` mit Aktion ``warnung_zuruecksetzen``, OHNE
    Freigabe-Code (Betreiberentscheid 2026-12-17, wie beim Ausgangsfilter). Wer danach wieder zugreift, erscheint im
    naechsten Lauf neu; das Kernel-Journal behaelt alles."""
    if not ZUSTAND_DATEI.exists():
        return {"ok": True, "entfernt": 0, "meldung": "Serverüberwachung nicht eingerichtet"}
    entfernt = 0
    for bid in NETZ_BEFUNDE:
        erg = quittieren(bid, wer)
        if not erg.get("ok"):
            return dict(erg, entfernt=entfernt)
        entfernt += erg["entfernt"]
    return {"ok": True, "entfernt": entfernt, "meldung": "%d Zugriff(e) zurückgesetzt" % entfernt}


# ── Abgleich mit dem AIDE-Zustand (Dienst) ───────────────────────────────────

UNIT = "jarvis-ueberwachung.service"


def aide_weicht_ab(befunde: list, aide: dict | None, jetzt: float | None = None) -> bool:
    """Steht in den Befunden der Ueberwachung ein ANDERER AIDE-Zustand als im
    Abgleich selbst (``aide_abgleich.status()``)?

    WARUM: die Zahnrad-Badge zaehlt die Befunde dieser Datei, und die schreibt
    der Timer nur alle TAKT_S. Wer einen offenen Abgleich uebernimmt (oder eine
    Pruefung durchlaufen ist), sah die Badge bis zu fuenf Minuten lang weiter
    "AIDE: n Aenderungen nicht erklaert" melden (DEV 2026-11-26). Ist die Antwort
    hier ja, stoesst der Dienst einen Lauf an (Broker-Op ``ueberwachung_auffrischen``).

    Rein (ohne System) – geprueft in tests/test_ueberwachung_aide_frisch.py.
    Ohne belegten AIDE-Zustand (Fehler, nicht eingerichtet): nein – ein Lauf,
    den man nicht begruenden kann, ist Last ohne Aussage.
    """
    if not isinstance(aide, dict) or not aide.get("eingerichtet") or aide.get("fehler"):
        return False
    if aide.get("aktiv") is False:
        # Ausgeschaltet: abweichend ist nur ein noch stehender AIDE-Befund
        return any(isinstance(b, dict) and b.get("art") in ("aide_offen", "aide_fehler", "aide_veraltet")
                   for b in befunde or [])
    jetzt = time.time() if jetzt is None else jetzt
    z = aide.get("zustand") if isinstance(aide.get("zustand"), dict) else {}
    soll = set()
    if z.get("zustand") == "offen" and z.get("offen_anzahl") != 0 and not aide_wartet(z, jetzt):
        soll.add(("aide_offen", str(z.get("kennung") or "")))
    elif z.get("zustand") == "fehler":
        soll.add(("aide_fehler", ""))
    # "Veraltet" laesst sich aus dem Abgleich allein nur bei bekannter Zeit
    # sagen (der Einrichtungszeitpunkt liegt nur als Datei-mtime vor, die liest
    # der Dienst nicht) – ohne Zeit bleibt der Befund unbewertet.
    zeit = z.get("zeit")
    veraltet_soll = (jetzt - float(zeit) > AIDE_VERALTET_S) if isinstance(zeit, (int, float)) and zeit else None
    ist = set()
    veraltet_ist = False
    for b in befunde or []:
        if not isinstance(b, dict):
            continue
        art = b.get("art")
        if art == "aide_offen":
            werte = b.get("werte") if isinstance(b.get("werte"), dict) else {}
            ist.add(("aide_offen", str(werte.get("kennung") or "")))
        elif art == "aide_fehler":
            ist.add(("aide_fehler", ""))
        elif art == "aide_veraltet":
            veraltet_ist = True
    if soll != ist:
        return True
    return veraltet_soll is not None and veraltet_soll != veraltet_ist


# ── Lesen (Dienst, fuer die Anzeige) ─────────────────────────────────────────

def _systemstart(stat_pfad: Path = Path("/proc/stat")) -> float | None:
    """Startzeit des Systems (``btime``, Sekunden seit 1970) – None, wenn unbekannt."""
    try:
        for zeile in stat_pfad.read_text(encoding="ascii").splitlines():
            teile = zeile.split()
            if len(teile) == 2 and teile[0] == "btime" and teile[1].isdigit():
                return float(teile[1])
    except (OSError, UnicodeDecodeError):
        pass
    return None


def lesen(pfad: Path = ZUSTAND_DATEI, jetzt: float | None = None, start: float | None = None) -> dict:
    """Fuer die Oberflaeche: Stufe, Befunde, Alter. Ohne Datei heisst es
    "nicht eingerichtet" (kein Alarm – auf einem System ohne B13 waere ein
    Dauerhinweis Laerm); eine VERALTETE Datei ist eine Warnung, denn dann steht
    der Waechter und die Anzeige zeigte sonst einen alten guten Stand.

    Stammt der letzte Lauf von VOR dem Systemstart (der Timer laeuft erst
    ``OnBootSec`` nach dem Start), traegt jeder Befund ``vor_neustart`` und die
    Antwort ``vor_neustart: True``: die Befunde bleiben sichtbar, die Anzeige
    kennzeichnet sie als Stand vor dem Neustart (ISO-Testserver 2026-12-08: eine
    laengst behobene Warnung stand nach dem Neustart drei Minuten als aktuell da).
    ``start`` = Startzeit des Systems, ohne Angabe aus ``/proc/stat``."""
    jetzt = time.time() if jetzt is None else jetzt
    start = _systemstart() if start is None else start
    if not pfad.exists():
        return {"ok": True, "eingerichtet": False, "stufe": "ok", "befunde": []}
    z = _lesen_roh(pfad)
    if not z or "zeit" not in z:
        return {"ok": True, "eingerichtet": True, "stufe": "warnung", "alter_s": None, "befunde": [
            _befund("lesbar", "unlesbar", "warnung", "Zustand der Ueberwachung nicht lesbar")]}
    alter = max(0.0, jetzt - float(z.get("zeit", 0)))
    befunde = [{k: b.get(k) for k in ("id", "art", "stufe", "text", "werte", "seit")}
               for b in z.get("befunde") or []]
    vor_neustart = start is not None and float(z.get("zeit", 0)) < start
    if vor_neustart:
        for b in befunde:
            b["vor_neustart"] = True
    # Nach einem Neustart ist ein alter Zustand kein stehender Waechter, solange sein
    # erster Lauf noch nicht faellig sein konnte (sonst hiesse jede laengere Abschaltung
    # beim Hochfahren "Ueberwachung laeuft nicht"). Danach gilt die Frist wie sonst.
    veraltet = alter > VERALTET_S and not (vor_neustart and jetzt - start <= VERALTET_S)
    if veraltet:
        befunde.insert(0, dict(_befund("veraltet", "veraltet", "warnung",
                                       "Die Ueberwachung laeuft nicht: letzter Lauf vor %d Minuten" % (alter // 60),
                                       minuten=int(alter // 60)), seit=z.get("zeit")))
    stufe = max((b["stufe"] for b in befunde), key=_rang, default="ok")
    # Letzte Ruecksetzung je Befund (Abschnitt "Fernzugang (SSH)"): nur Zeit,
    # Konto und Anzahl, Typen hart gesetzt.
    quittiert = {}
    for bid, q in (z.get("quittiert") or {}).items():
        if bid in QUITTIERBAR and isinstance(q, dict):
            try:
                quittiert[bid] = {"zeit": float(q.get("zeit") or 0), "wer": str(q.get("wer") or "")[:64],
                                  "anzahl": int(q.get("anzahl") or 0)}
            except (TypeError, ValueError):
                continue
    return {"ok": True, "eingerichtet": True, "stufe": stufe, "zeit": z.get("zeit"),
            "alter_s": int(alter), "veraltet": veraltet, "takt_s": z.get("takt_s", TAKT_S),
            "vor_neustart": vor_neustart,
            "befunde": befunde, "quittiert": quittiert,
            "aide_ki": str(z.get("aide_ki") or "")[:16]}


def main(argv: list[str]) -> int:
    if argv[1:] == ["--lauf"]:
        if os.geteuid() != 0:
            print("ueberwachung.py --lauf: nur als root", file=sys.stderr)
            return 2
        return lauf()
    if argv[1:] == ["--zeigen"]:
        print(json.dumps(lesen(), ensure_ascii=False, indent=1))
        return 0
    print("Aufruf: ueberwachung.py --lauf | --zeigen", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
