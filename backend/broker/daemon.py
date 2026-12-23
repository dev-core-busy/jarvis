"""Root-Broker-Daemon: Unix-Socket-Server fuer privilegierte Operationen.

Laeuft als root (jarvis-broker.service). Das unprivilegierte Backend verbindet
sich ueber /run/jarvis-broker.sock (root:<gruppe> 0660) und sendet EINE
JSON-Zeile pro Verbindung:

    {"op": "...", "args": {...}, "user": "...", "timeout": 120}

Antwort als NDJSON: beliebig viele {"type":"stream","line": "..."}-Zeilen
(Live-Ausgabe fuer shell-artige Ops), abgeschlossen mit
{"type":"result", "ok": ..., "decision": ..., ...}.

Meta-Operationen (Admin-UI), Regeln in backend/broker/meta.py:
- broker.ping           – Erreichbarkeits-/Versionscheck (+ Herkunft des Codes)
- broker.policy_list    – alle Policy-Eintraege
- broker.policy_decide  – {key, decision, by[, nachweis]}; 'allow' nur mit Freigabe-Code
- broker.policy_remove  – {key, nachweis} loeschen
- broker.audit_tail     – {n} letzte Audit-Eintraege
- broker.totp_pruefen   – {code, konto}; 2FA-Code der ANMELDUNG gegen denselben
                          Schluessel wie die Freigaben (ein App-Eintrag, meta.py)
- broker.ssh_status     – Fernzugang (SSH): Zustand, Konten, laufende Tests
- broker.ssh_protokoll  – SSH-Anmeldungen lesen {tage, art}; auditiert (fernzugang.ssh_protokoll)
- broker.ssh_haertung   – {aktion, root_modus, nachweis}; Regeln in fernzugang.py
- broker.ssh_netze      – {aktion, netze, nachweis}
- broker.dienst_netze   – {aktion, netze, modus, eigene, sperren, nachweis} (80/443 je Quellnetz;
                         aktion warnung_zuruecksetzen = Zahnrad-Befunde dienst_* quittieren)
- broker.ssh_schluessel – {aktion: hinzufuegen|entfernen, konto, schluessel|fingerabdruck, nachweis}
- broker.ssh_fehl_zuruecksetzen – {nachweis}: SSH-Fehlanmeldungen der Serverueberwachung
                          zuruecksetzen (Zahnrad), immer mit Freigabe-Code
- broker.aide_uebernehmen – {kennung, wer, nachweis}: offenen AIDE-Abgleich nach Durchsicht
                          uebernehmen, immer mit Freigabe-Code (Befund Q6)
- broker.aide_eintrag_uebernehmen – {kennung, eintrag, wer, nachweis}: einen Eintrag, ebenso
- broker.aide_schalten  – {an, wer, nachweis}: Integritaetspruefung ein/aus; Ausschalten nur
                          mit Freigabe-Code und Mail, Einschalten ohne
- broker.anonym_aufdecken – {eintrag, nachweis}: Freigabe-Code fuer die Aufdeckung
                         einer Anonymisierer-Zuordnung (Forensik), auditiert
- broker.rdp_status     – RDP (xrdp/3389): erlaubt, installiert, laeuft, im Filter frei
- broker.rdp            – {aktion: an|aus[, nachweis]}; "an" nur mit Freigabe-Code
- broker.ausgang_status – Ausgangsfilter (D1): Konfiguration, geladen, Protokoll {stunden, seit}
- broker.ausgang        – {aktion: pruefen|speichern|entfernen|warnung_zuruecksetzen,
                          text, nachweis}; speichern/entfernen nur mit Freigabe-Code (ausgang.py)
- broker.grub_status    – GRUB-Kennwort (D6): geschuetzt, eingerichtet, Hinweise
- broker.code_status    – Programmcode root-eigen (D3): an, wirksam, laufender Vorgang
- broker.code_schutz    – {aktion: pruefen|an|aus, nachweis}; an/aus nur mit Freigabe-Code
- broker.code_holen / broker.code_update – git fetch / Update im gesperrten Zustand
- broker.rueckweg_sichern / broker.rueckweg_neustart – Sicherung vor dem Update, Neustart danach (rueckweg.py)
- broker.code_auftrag   – {art: kern|skill|node, skill}: Pakete aus den Lock-Dateien
- broker.platte_status  – Datenplatte (D4): vorhanden, verschluesselt, Weg zum Entsperren, Vorgang
- broker.platte         – {aktion: pruefen|vorbereiten|an|aus|fortsetzen, modus, passphrase, nachweis};
                          an/aus nur mit Freigabe-Code, die Passphrase steht einmal in der Antwort
                          von vorbereiten (datendisk.py)
- broker.grub           – {aktion: setzen|entfernen, nachweis}; nur mit Freigabe-Code,
                          das erzeugte Kennwort steht einmal in der Antwort (grub.py)
- broker.paketquelle_status – Paketquelle: zentraler Spiegel, Zertifikate (ohne Inhalt), Fremdquellen
- broker.paketquelle    – {aktion: pruefen|speichern|aus, url, quellen, node, schluessel, ca, zert,
                          privat, nachweis}; speichern/aus nur mit Freigabe-Code (paketquelle.py)
- broker.debian_status / broker.debian_pruefen – Bereitschaft fuer die naechste Debian-Version;
                          lesen nur, ohne Angaben (debian_version.py)
- broker.erweiterung_status – Jira-Erweiterung zentral verteilen: an, Kennung, Version, Adressen
- broker.erweiterung    – {aktion: einrichten|aus, basis, jira, nachweis}; einrichten nur mit Freigabe-Code
- broker.erweiterung_bauen – {marke, akzent, symbole}: signiertes Paket bauen, nur vom Dienst (erweiterung.py)
- broker.mailversand_status – E-Mail-Versand: Postfix, Empfaenger, Relay, Quellen
- broker.mailversand     – {aktion: einrichten|speichern|test|aktiv|sprache, …}; ohne Freigabe-Code,
                          Ausschalten/Umleiten erst nach einer Mail an die bisherigen Empfaenger
- broker.mail_melden     – {art, benutzer, kanal, muster, ip, anzahl}: Sicherheitsmeldung

Start (seit 2026-09-29, Befund K1): aus der root-eigenen Kopie mit dem
System-Python – /usr/local/lib/jarvis-broker/start_jarvis_root.sh. Nie mehr
aus /opt/jarvis und nie mit dessen venv: beides gehoert dem Dienstbenutzer.
"""

import asyncio
import concurrent.futures
import functools
import grp
import json
import os
import pwd
import signal
import socket
import struct
import sys

# Projekt-Root in sys.path (Start via `python -m backend.broker.daemon` aus
# dem Projektverzeichnis funktioniert auch ohne diesen Eintrag; absolute
# Aufrufe aus systemd nicht unbedingt).
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from backend.broker import SOCKET_PATH, meta, ops, policy  # noqa: E402

try:
    from backend import eigene_dateien  # noqa: E402
except ImportError:  # pragma: no cover
    eigene_dateien = None


def _meta_mit_vermerk(op: str, args: dict, peer: str = ""):
    """Meta-Op ausfuehren und ihre Wirkung auf die Broker-Dateien unter
    /etc/jarvis fuer den AIDE-Abgleich vermerken (backend/eigene_dateien.py).

    Hier statt an jeder Schreibstelle: broker.conf schreiben Mailversand,
    Fernzugang UND die Shell-Skripte firewall.sh/ssh_haertung.sh, die der
    Fernzugang startet. Nur Meta-Ops (Admin-Oberflaeche) – eine Shell-Op eines
    Benutzers darf eine Aenderung dieser Dateien nie "erklaeren"."""
    if eigene_dateien is None or not op.startswith("broker."):
        return meta.behandeln(op, args, peer=peer)
    vorher = eigene_dateien.stand()
    try:
        return meta.behandeln(op, args, peer=peer)
    finally:
        eigene_dateien.stand_vermerken(vorher)

SOCKET_GROUP = os.environ.get("JARVIS_BROKER_GROUP", "jarvis")
# Wer ueberhaupt verbinden darf: root und der Dienstbenutzer. Die Socket-Rechte
# (0660, Gruppe jarvis) sagen dasselbe – hier steht es ein zweites Mal, weil
# ein weiteres Mitglied der Gruppe sonst stillschweigend mitreden duerfte.
SERVICE_USER = os.environ.get("JARVIS_BROKER_SERVICE_USER", SOCKET_GROUP)
MAX_REQUEST_BYTES = 512 * 1024
DEFAULT_TIMEOUT = 120
MAX_TIMEOUT = 900

# Eigene Threadpools (Code-Review 2026-10-18): bis dahin liefen Meta-Ops UND
# jede Op ueber asyncio.to_thread, also den Standard-Executor
# (min(32, CPU+4) Threads). Lange Shell-Befehle der Domain-Benutzer
# (sandbox_lauf, bis zu Stunden) belegten ihn – auf einer 4-Kern-VM reichten
# 8 davon, und Ping, Freigaben und systemctl hingen. Jetzt:
#   _KURZ: Meta-Ops und kurze Ops – bleibt bedienbar, auch unter Last
#   _LANG: Ops, die Minuten bis Stunden laufen koennen, gedeckelt; ist er
#          voll, wird abgewiesen statt endlos eingereiht.
LANGE_OPS = frozenset({"sandbox_lauf", "shell_root", "certbot_obtain", "tika_setup",
                       "apt_upgrades_setup", "mount_share", "mount_diagnose",
                       "egress_setup", "sandbox_setup",
                       # apt-get update + install: bis zu 45 Minuten (cve_apt.beheben)
                       "cve_beheben",
                       # apt-get update + unattended-upgrade: bis zu 30 Minuten
                       # (apt_upgrades.jetzt_ausfuehren)
                       "apt_upgrades_jetzt",
                       # apt-get update + upgrade aller offenen Pakete: bis zu 50 Minuten
                       # (paket_updates.einspielen)
                       "paket_updates_einspielen"})
LANG_MAX = int(os.environ.get("JARVIS_BROKER_LANG_MAX", "24"))
_KURZ = concurrent.futures.ThreadPoolExecutor(max_workers=8, thread_name_prefix="broker-kurz")
_LANG = concurrent.futures.ThreadPoolExecutor(max_workers=LANG_MAX, thread_name_prefix="broker-lang")
_lang_aktiv = 0


def _zahl(wert, vorgabe: int) -> int:
    try:
        return int(wert if wert not in (None, "") else vorgabe)
    except (TypeError, ValueError):
        return vorgabe


def _peer(writer) -> tuple[int | None, str]:
    """(uid, Beschreibung) des Aufrufers laut KERNEL (SO_PEERCRED).

    Der Aufrufer schreibt ``user`` und ``by`` selbst in die Anfrage – das ist
    eine Angabe, kein Nachweis. SO_PEERCRED stammt vom Kernel.
    """
    try:
        sock = writer.get_extra_info("socket")
        roh = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        pid, uid, gid = struct.unpack("3i", roh)
        try:
            name = pwd.getpwuid(uid).pw_name
        except KeyError:
            name = str(uid)
        return uid, f"uid={uid}({name}) pid={pid}"
    except Exception:  # noqa: BLE001
        return None, "unbekannt"


def _herkunft_text(peer: str, voll: bool) -> str:
    """`` einheit=… sitzung=… ip=…(beleg)`` fuer die Beschreibung des Aufrufers.

    DEV 2026-11-27: im Audit stand nur ``uid=1001(jarvis) pid=…`` – ob der
    Aufruf aus dem Dienst oder aus einer SSH-Sitzung kam, und von welcher
    Gegenstelle, war nicht mehr zu sehen, sobald der Prozess weg war. Die
    Werte sind von Leerraum und '=' befreit (backend/herkunft._wert): sie
    stehen HINTER ``pid=``, und meta.vom_dienst liest die erste PID.

    ``voll=False`` (VOR der Zulassung): nur die cgroup-Einheit aus /proc –
    kein loginctl. Sonst koennte jeder lokale Benutzer mit vielen
    Verbindungen aus neuen Prozessen den Broker je bis zum Zeitlimit binden."""
    try:
        from backend import herkunft
        from backend.broker import meta
        pid = meta._peer_pid(peer)
        if pid is None:
            return ""
        if not voll:
            e = herkunft._wert(herkunft._einheit(pid))
            return " einheit=" + e if e else ""
        t = herkunft.kurz(herkunft.prozess(pid))
        return " " + t if t else ""
    except Exception as e:  # noqa: BLE001
        return " herkunft=unbekannt(%s)" % e.__class__.__name__


def _zugelassen(uid: int | None) -> bool:
    """Fail-closed: unbekannter Aufrufer ist nicht zugelassen."""
    if uid is None:
        return False
    if uid == 0:
        return True
    try:
        return uid == pwd.getpwnam(SERVICE_USER).pw_uid
    except KeyError:
        return False


async def _handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
    loop = asyncio.get_running_loop()

    async def send(obj: dict):
        writer.write((json.dumps(obj, ensure_ascii=False) + "\n").encode())
        await writer.drain()

    peer_uid, peer = _peer(writer)
    try:
        if not _zugelassen(peer_uid):
            peer += _herkunft_text(peer, voll=False)
            print(f"[Broker] Verbindung abgewiesen: {peer}", flush=True)
            policy.audit("", "broker.verbindung", "", "abgewiesen", peer=peer)
            await send({"type": "result", "ok": False,
                        "error": "Aufrufer nicht zugelassen"})
            return
        # Volle Herkunft erst nach der Zulassung und ausserhalb des Loops
        # (loginctl kann bis zum Zeitlimit dauern; gecacht je Prozess).
        peer += await loop.run_in_executor(_KURZ, functools.partial(_herkunft_text, peer, True))
        try:
            raw = await asyncio.wait_for(reader.readline(), timeout=30)
        except (asyncio.LimitOverrunError, ValueError):
            # readline() wirft ueber dem Puffer (limit beim Serverstart) –
            # vorher war das ein "Separator is not found…" ohne Hinweis.
            await send({"type": "result", "ok": False,
                        "error": f"Anfrage zu gross (hoechstens {MAX_REQUEST_BYTES // 1024} KiB)"})
            return
        if not raw or len(raw) > MAX_REQUEST_BYTES:
            await send({"type": "result", "ok": False, "error": "Leere/zu grosse Anfrage"})
            return
        try:
            req = json.loads(raw.decode("utf-8", errors="replace"))
        except Exception:  # noqa: BLE001
            await send({"type": "result", "ok": False, "error": "Ungueltiges JSON"})
            return

        op = str(req.get("op", ""))
        args = req.get("args") or {}
        user = str(req.get("user", ""))
        if not isinstance(args, dict):
            await send({"type": "result", "ok": False, "error": "args muss ein Objekt sein"})
            return
        timeout = max(1, min(_zahl(req.get("timeout"), DEFAULT_TIMEOUT), MAX_TIMEOUT))
        # Wartezeit auf das Ergebnis: mindestens so lang wie das Op-Argument
        # (gleich geklemmt wie in der Op selbst), sonst meldete der Daemon
        # "Timeout", waehrend die Op weiterlief.
        warte = max(timeout, ops.timeout_arg(args, timeout)) if op in LANGE_OPS else timeout

        # Meta-Operationen direkt beantworten – im Thread des KURZ-Pools: die
        # SSH-/Firewall-Ops (fernzugang.py) laufen Sekunden und haetten sonst
        # jede andere Verbindung des Brokers so lange angehalten
        antwort = await loop.run_in_executor(_KURZ, functools.partial(_meta_mit_vermerk, op, args, peer=peer))
        if antwort is not None:
            await send({"type": "result", **antwort})
            return

        # Streaming-Callback: aus dem Worker-Thread thread-sicher in den Loop
        def stream_cb(line: str):
            asyncio.run_coroutine_threadsafe(
                send({"type": "stream", "line": str(line)[:4000]}), loop)

        print(f"[Broker] op={op} user={user} {peer} args={ops.redact_args(op, args)}", flush=True)
        global _lang_aktiv
        lang = op in LANGE_OPS
        if lang and _lang_aktiv >= LANG_MAX:
            await send({"type": "result", "ok": False,
                        "error": f"Broker ausgelastet: {LANG_MAX} lange Befehle laufen bereits – "
                                 f"bitte gleich erneut versuchen."})
            return
        if lang:
            _lang_aktiv += 1
        try:
            # ⚠ wait_for bricht den Thread NICHT ab (Register) – die Op selbst
            # beendet ihren Prozessbaum ueber ihren eigenen Wachhund.
            result = await asyncio.wait_for(
                loop.run_in_executor(_LANG if lang else _KURZ,
                                     ops.dispatch, op, args, user, stream_cb, peer),
                timeout=warte + 30,   # Puffer: Op-interne Timeouts greifen zuerst
            )
        except asyncio.TimeoutError:
            result = {"ok": False, "error": f"Broker-Timeout nach {warte}s"}
        finally:
            if lang:
                _lang_aktiv -= 1
        await send({"type": "result", **result})

    except (asyncio.TimeoutError, ConnectionResetError, BrokenPipeError):
        pass
    except Exception as e:  # noqa: BLE001
        try:
            await send({"type": "result", "ok": False, "error": f"Broker-Fehler: {e}"})
        except Exception:  # noqa: BLE001
            pass
    finally:
        try:
            writer.close()
            await writer.wait_closed()
        except Exception:  # noqa: BLE001
            pass


def _sock_kennung():
    """(st_dev, st_ino) des Socket-Pfads oder None."""
    try:
        st = os.stat(SOCKET_PATH)
        return (st.st_dev, st.st_ino)
    except OSError:
        return None


async def main():
    if os.geteuid() != 0:
        print("[Broker] WARNUNG: laeuft nicht als root – Root-Ops werden scheitern.", flush=True)

    # Ops, die ihre Automatik verloren haben: bestehende auto-Eintraege
    # zuruecksetzen, sonst bliebe die Registry-Aenderung wirkungslos.
    for key in policy.herabstufen(ops.OHNE_AUTOMATIK):
        print(f"[Broker] Freigabe zurueckgesetzt (braucht jetzt Admin-Freigabe): {key}", flush=True)
    from backend.broker import CODE_ROOT, PROJECT_ROOT
    print(f"[Broker] Code aus {CODE_ROOT}, Daten in {PROJECT_ROOT}", flush=True)

    # Wurzeln der Lauf-Verzeichnisse VOR dem ersten Auftrag (Begruendung dort).
    # Ein Fehler hier darf den Broker nicht aufhalten.
    try:
        from backend import lauf_tmp
        lauf_tmp.wurzeln_beim_brokerstart()
    except Exception as e:  # noqa: BLE001
        print(f"[Broker] Lauf-Wurzeln nicht bereitgestellt: {e}", flush=True)

    # lynis-Ausnahme des Paket-Spiegels nachziehen (paketquelle.lynis_abgleichen):
    # ein Server mit laengst eingerichtetem Spiegel bekaeme sie sonst nie. Der
    # Uebergang geht ins AIDE-Register wie bei einer Op.
    try:
        from backend.broker import paketquelle
        vorher = eigene_dateien.stand() if eigene_dateien else None
        if paketquelle.lynis_abgleichen():
            print("[Broker] lynis-Ausnahme des Paket-Spiegels nachgezogen", flush=True)
        if eigene_dateien and vorher is not None:
            eigene_dateien.stand_vermerken(vorher)
    except Exception as e:  # noqa: BLE001
        print(f"[Broker] lynis-Ausnahme nicht abgeglichen: {e}", flush=True)

    # Update mit Rueckweg: Befehl jarvis-rueckweg und AIDE-Ausnahme der Ablage
    # (backend/broker/rueckweg.py). Der Uebergang geht ins AIDE-Register wie bei einer Op.
    try:
        from backend.broker import rueckweg
        vorher = eigene_dateien.stand() if eigene_dateien else None
        if rueckweg.einrichten():
            print("[Broker] Rückweg eingerichtet (jarvis-rueckweg, AIDE-Ausnahme)", flush=True)
        if eigene_dateien and vorher is not None:
            eigene_dateien.stand_vermerken(vorher)
    except Exception as e:  # noqa: BLE001
        print(f"[Broker] Rückweg nicht eingerichtet: {e}", flush=True)

    # Alten Socket entfernen (Neustart)
    try:
        os.unlink(SOCKET_PATH)
    except FileNotFoundError:
        pass

    # limit: Puffer fuer readline() – Standard waeren 64 KiB, MAX_REQUEST_BYTES
    # war damit toter Code und jede groessere Anfrage scheiterte unverstaendlich.
    server = await asyncio.start_unix_server(_handle, path=SOCKET_PATH,
                                             limit=MAX_REQUEST_BYTES + 1)

    # Socket: root:<gruppe> 0660 – nur der Dienst-Benutzer darf verbinden
    try:
        gid = grp.getgrnam(SOCKET_GROUP).gr_gid
        os.chown(SOCKET_PATH, 0, gid)
    except KeyError:
        print(f"[Broker] WARNUNG: Gruppe '{SOCKET_GROUP}' fehlt – Socket bleibt root-only.", flush=True)
    os.chmod(SOCKET_PATH, 0o660)
    # Eigene Kennung des Sockets merken – beim Beenden wird nur DIESER entfernt.
    eigener = _sock_kennung()

    print(f"[Broker] Bereit auf {SOCKET_PATH} (Gruppe: {SOCKET_GROUP})", flush=True)

    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    async with server:
        await stop.wait()
    # Gesammelte Nutzungszaehler nicht verlieren (policy.ZAEHLER_FLUSH_S)
    try:
        policy.flush()
    except Exception as e:  # noqa: BLE001
        print(f"[Broker] Zaehler nicht geschrieben: {e}", flush=True)
    # Nur den EIGENEN Socket entfernen. Bis 2026-09-30 blind: ein verwaister
    # Alt-Broker (DEV, seit 11.08., sein Socket laengst durch den des Dienstes
    # ersetzt) loeschte beim Beenden den Pfad des LAUFENDEN Brokers – das
    # Backend erreichte ihn danach nicht mehr, bis der Dienst neu startete.
    # Ab Python 3.13 raeumt asyncio beim Schliessen den eigenen Socket bereits
    # selbst weg (``cleanup_socket``, nur wenn er nicht ersetzt wurde) – "Pfad
    # fehlt" ist dann der NORMALFALL. Die erste Fassung (2026-09-30) meldete
    # genau das als "gehoert einem anderen Broker", bei jedem Neustart.
    jetzt = _sock_kennung()
    if jetzt is None:
        pass
    elif jetzt == eigener:
        try:
            os.unlink(SOCKET_PATH)
        except FileNotFoundError:
            pass
    else:
        print("[Broker] Socket-Pfad gehoert inzwischen einem anderen Broker – bleibt stehen.",
              flush=True)
    print("[Broker] Beendet.", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
