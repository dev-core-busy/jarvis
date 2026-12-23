"""Meta-Operationen des Brokers (Freigabeliste, Audit) – EINE Fassung fuer beide Wege.

Bis 2026-09-29 standen sie zweimal: im Daemon und im root-Fallback des Clients
(``broker_client._local_dispatch``). Die zweite Fassung protokollierte beim
Loeschen nicht einmal – zwei Fassungen derselben Regel laufen auseinander.

Befund K2: ``broker.policy_decide`` war "immer erlaubt". Seitdem gilt:

* Eine Entscheidung, die etwas EINSCHRAENKT (``deny``, ``pending``), braucht
  keinen Nachweis – schlimmstenfalls kann ein kompromittiertes Backend eine
  Funktion sperren, aber keine Rechte gewinnen.
* ``allow`` und ``remove`` brauchen den Freigabe-Code (``freigabe.pruefen``).
  ``remove`` gehoert dazu, weil ein geloeschter Eintrag einer Systemoperation
  beim naechsten Aufruf wieder AUTOMATISCH erlaubt angelegt wird – das Loeschen
  einer Ablehnung waere sonst eine Freigabe durch die Hintertuer.
* Jede Entscheidung und jeder abgewiesene Versuch steht im Audit, mit der
  uid des Aufrufers aus dem Kernel (SO_PEERCRED), nicht mit dessen Angabe.
"""

import os
import re
from pathlib import Path

from backend.broker import freigabe, policy

# Sicherheitsmeldungen (broker.mail_melden) nimmt der Broker nur vom laufenden
# Dienst an. Befund DEV 2026-11-27 18:49: tests/test_bsi_m3.py lief als
# Dienstbenutzer (runuser) auf DEV, schnitt _mail_sicherheit aus main.py und
# erreichte damit den ECHTEN Broker – zwei Mails "Konto gesperrt" (Testkonten,
# Adressen aus 203.0.113.0/24) an den Betreiber, ohne ein Ereignis im
# Sicherheitsprotokoll des Dienstes. Die uid (SO_PEERCRED) traegt das nicht:
# jeder Prozess unter dem Dienstbenutzer haette Alarme faelschen koennen.
# Entschieden wird ueber die cgroup des Aufrufers laut Kernel.
# Verglichen wird der VOLLE Pfad: eine ``systemctl --user``-Einheit
# ``jarvis.service`` des Dienstbenutzers liegt unter
# ``/user.slice/user-<uid>.slice/user@<uid>.service/app.slice/jarvis.service``
# und haette denselben letzten Pfadteil (Befund Mythos 5.2, N8).
DIENST_CGROUP = "/system.slice/jarvis.service"
PROC = Path("/proc")  # Waechter lenken um


def _peer_pid(peer: str) -> int | None:
    """PID aus der Beschreibung von daemon._peer ("uid=… pid=N")."""
    m = re.search(r"(?:^|\s)pid=(\d+)(?:\s|$)", str(peer or ""))
    return int(m.group(1)) if m else None


def vom_dienst(peer: str) -> tuple[bool, str]:
    """(True, "") wenn der Aufrufer in der cgroup des Dienstes laeuft.

    Fail-closed: ohne PID, ohne lesbare cgroup oder in einer anderen Einheit
    (SSH-/runuser-Sitzung, ``systemd-run`` von deploy/als_dienst.sh, Sandbox-
    Scope) nicht. Der root-Ausweichweg (broker_client._local_dispatch,
    ``peer="lokal uid=…"``) ruft im EIGENEN Prozess – dort zaehlt dessen PID.
    Verglichen wird der VOLLE Pfad exakt (``DIENST_CGROUP``) – weder ein
    Suffix (``nicht-jarvis.service``) noch der letzte Pfadteil (gleichnamige
    Benutzer-Einheit) gelten als Dienst."""
    pid = _peer_pid(peer)
    if pid is None:
        if not str(peer or "").startswith("lokal "):
            return False, "Aufrufer ohne PID"
        pid = os.getpid()
    try:
        zeilen = (PROC / str(pid) / "cgroup").read_text(encoding="utf-8").splitlines()
    except OSError as e:
        return False, "cgroup von pid %d nicht lesbar (%s)" % (pid, e.__class__.__name__)
    pfade = [z.split(":", 2)[2] for z in zeilen if z.count(":") >= 2]
    for p in pfade:
        if p.rstrip("/") == DIENST_CGROUP:
            return True, ""
    return False, "pid %d laeuft nicht im Dienst (%s)" % (pid, (pfade[0] if pfade else "?")[:120])


def _aufrufer(peer: str) -> tuple[str, str]:
    """(Bindung, Text) des Aufrufers laut KERNEL: uid aus SO_PEERCRED und ob er in
    der cgroup des Dienstes laeuft (``vom_dienst``).

    Review 2026-12-20: ``by``/``wer`` nennt der Aufrufer selbst, und der
    Freigabe-Code gilt je Server, nicht je Konto – einen Benutzer kann der Broker
    nicht belegen. Belegt sind nur diese beiden Merkmale und der Code-Vorgang
    (``freigabe.vorgang``). Die PID gehoert NICHT in die Bindung: sie belegt
    nichts, was die cgroup nicht schon belegt, und nach einem Neustart des
    Dienstes waere ein offener Pruefschein sonst wertlos."""
    m = re.search(r"(?:^|\s)uid=(\d+)", str(peer or ""))
    uid = m.group(1) if m else "unbekannt"
    dienst = vom_dienst(peer)[0]
    return ("uid=%s;dienst=%s" % (uid, "ja" if dienst else "nein"),
            "uid=%s %s" % (uid, "jarvis.service" if dienst else "nicht der Dienst"))


def _angabe_info(wer: str, vorgang: int) -> str:
    """Audit-Zusatz: Name als ANGABE gekennzeichnet, dazu der belegte Code-Vorgang."""
    return "wer=%s(angegeben) vorgang=%d" % (_angabe(wer), vorgang)


def _stand() -> dict:
    """Woher kommt der laufende Broker-Code? (STAND-Datei der Installation)"""
    from backend.broker import CODE_ROOT
    try:
        import json
        return json.loads((CODE_ROOT / "STAND").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {"quelle": "arbeitsbaum", "pfad": str(CODE_ROOT)}


def _angabe(wert) -> str:
    """Angabe des Aufrufers fuer eine Journalzeile: ohne Leerraum, Umbruch und '='
    (sie koennte sonst eine zweite Zeile oder eine andere uid vortaeuschen)."""
    from backend import herkunft
    return herkunft._wert(wert)


def _nachweis(args: dict, by: str, op: str, key: str, peer: str) -> dict | None:
    """None = Nachweis gueltig; sonst die Fehlerantwort (bereits auditiert)."""
    ok, grund = freigabe.pruefen(args.get("nachweis"))
    if ok:
        return None
    policy.audit(by, op, key, "abgewiesen", detail=f"Freigabe-Code: {grund}", peer=peer)
    return {"ok": False, "grund": grund,
            "error": freigabe.MELDUNG.get(grund, "Freigabe-Code ungueltig")}


def behandeln(op: str, args: dict, peer: str = "") -> dict | None:
    """Antwort fuer eine Meta-Op, oder None, wenn ``op`` keine ist."""
    try:
        return _behandeln(op, args, peer)
    except policy.PolicyUnlesbar as e:
        return {"ok": False, "error": policy.MELDUNG_UNLESBAR % e}


def _abschied_abgewiesen(mail_meldung, abschied: dict, by: str, op: str, audit_key: str, peer: str) -> dict:
    """Aenderung am Mailversand abgewiesen, weil die Mitteilung an die bisherigen
    Empfaenger gedrosselt ist – sonst schaltete man nach der Grenze unbemerkt ab."""
    policy.audit(by, op, audit_key, "abgewiesen",
                 detail="Mitteilung an bisherige Empfaenger gedrosselt", peer=peer)
    n = int(abschied.get("max") or mail_meldung.GRENZE_AENDERUNG)
    return mail_meldung.antwort(False, mail_meldung.Meldung(
        "aenderung_gedrosselt", "Zu viele Änderungen am E-Mail-Versand in der letzten Stunde (höchstens %d) – "
        "bitte später erneut versuchen" % n, n=n))


def _behandeln(op: str, args: dict, peer: str = "") -> dict | None:
    args = args or {}
    by = str(args.get("by", ""))
    key = str(args.get("key", ""))
    if op == "broker.ping":
        return {"ok": True, "pid": os.getpid(), "euid": os.geteuid(),
                "stand": _stand(), "freigabe_code": freigabe.eingerichtet()}
    if op == "broker.policy_list":
        return {"ok": True, "ops": policy.list_ops(),
                "freigabe_code": freigabe.eingerichtet()}
    if op == "broker.audit_tail":
        return {"ok": True, "entries": policy.audit_tail(int(args.get("n") or 100))}
    if op == "broker.policy_decide":
        decision = str(args.get("decision", ""))
        if decision == policy.ALLOW:
            fehler = _nachweis(args, by, op, key, peer)
            if fehler:
                return fehler
        entry = policy.decide(key, decision, by)
        if entry is None:
            return {"ok": False, "error": "Unbekannter Key oder ungueltige Entscheidung"}
        policy.audit(by, op, key, decision, peer=peer)
        return {"ok": True, "entry": entry}
    # ── Fernzugang/SSH (BSI M7 in der Oberflaeche, Regeln in fernzugang.py) ──
    if op == "broker.ssh_status":
        from backend.broker import fernzugang
        return fernzugang.status()
    # SSH-Anmeldungen lesen (Einstellungen -> Protokolle). Nur lesen, aber
    # AUDITIERT – anders als ssh_status: wer wann die Anmeldedaten des Servers
    # eingesehen hat, ist forensisch von Wert (wie journal_lesen, BSI M8).
    if op == "broker.ssh_protokoll":
        from backend.broker import fernzugang
        art = str(args.get("art", ""))[:20]
        erg = fernzugang.ssh_protokoll(args.get("tage", 7), art)
        policy.audit(by, op, f"{op}:{art or 'alle'}", "executed" if erg.get("ok") else "fehler",
                     info=f"tage={erg.get('tage', '')}", peer=peer)
        return erg
    if op in ("broker.ssh_haertung", "broker.ssh_netze", "broker.dienst_netze"):
        from backend.broker import fernzugang
        aktion = str(args.get("aktion", ""))
        audit_key = f"{op}:{aktion}"
        # verwerfen stellt nur den bestaetigten Stand her – wie der Timer.
        # warnung_zuruecksetzen (nur broker.dienst_netze) nimmt nur die Meldung am
        # Zahnrad weg – OHNE Code (Betreiberentscheid 2026-12-17, wie beim
        # Ausgangsfilter): der Filter wirkt weiter, Journal und Audit behalten alles.
        ohne_code = aktion == "verwerfen" or (op == "broker.dienst_netze" and aktion == "warnung_zuruecksetzen")
        if not ohne_code:
            fehler = _nachweis(args, by, op, audit_key, peer)
            if fehler:
                return fehler
        if op == "broker.ssh_haertung":
            erg = fernzugang.haertung(aktion, str(args.get("root_modus", "")))
            info = f"root_modus={args.get('root_modus', '')}" if aktion == "test" else ""
        elif op == "broker.ssh_netze":
            erg = fernzugang.netze(aktion, str(args.get("netze", "")))
            info = f"netze={str(args.get('netze', ''))[:200]}" if aktion == "test" else ""
        elif aktion == "warnung_zuruecksetzen":
            # Zahnrad-Warnung "Zugriffe von ausserhalb der Freigabe" (Befunde
            # dienst_fremd/dienst_gesperrt) zuruecksetzen – ohne Code (siehe oben),
            # protokolliert im Broker-Audit und im Journal (B13 QUITTIERT).
            from backend import ueberwachung
            erg = ueberwachung.dienst_quittieren(by)
            info = f"entfernt={erg.get('entfernt', 0)}"
        else:
            # Dienstports 80/443 (firewall.sh DIENST_NETZE); "eigene" ist die
            # Adresse der Web-Sitzung fuer den Aussperr-Schutz. "sperren" fehlt im
            # Rumpf alter Oberflaechen – dann bleibt DIENST_SPERREN unveraendert.
            sperren = args.get("sperren")
            erg = fernzugang.dienst_netze(aktion, str(args.get("netze", "")), str(args.get("modus", "")),
                                          str(args.get("eigene", "")),
                                          None if sperren is None else str(sperren))
            info = (f"netze={str(args.get('netze', ''))[:200]} modus={str(args.get('modus', ''))[:20]}"
                    f" sperren={str(sperren or '')[:200]}" if aktion == "test" else "")
        policy.audit(by, op, audit_key, "executed", rc=erg.get("rc"),
                     detail=str(erg.get("meldung", ""))[:200], info=info, peer=peer)
        return erg
    # SSH-Fehlanmeldungen am Zahnrad zuruecksetzen (Betreiberentscheid
    # 2026-11-29). IMMER mit Code: ein Befund, der verschwindet, ist eine
    # gelockerte Ueberwachung – ein eingeschleuster Prozess des Dienstbenutzers
    # koennte sonst die Spur eines Durchprobierens verwischen (K2).
    if op == "broker.ssh_fehl_zuruecksetzen":
        from backend import ueberwachung
        audit_key = op
        fehler = _nachweis(args, by, op, audit_key, peer)
        if fehler:
            return fehler
        erg = ueberwachung.quittieren("ssh", by)
        policy.audit(by, op, audit_key, "executed" if erg.get("ok") else "fehler",
                     detail=str(erg.get("meldung", ""))[:200],
                     info=f"entfernt={erg.get('entfernt', 0)}", peer=peer)
        return erg
    # ── AIDE: nicht erklaerte Aenderungen nach Durchsicht uebernehmen ──
    # IMMER mit Code (Befund Q6, 2026-12-14): bis dahin normale Ops ohne Nachweis.
    # Die Admin-Pruefung sass nur in der HTTP-Route – jeder Prozess des
    # Dienstkontos konnte Eintraege fuer /etc/sudoers.d oder authorized_keys
    # uebernehmen und einen frei gewaehlten Namen ins Register schreiben. Ein
    # uebernommener Dienst naehme so die Spur seiner Aenderungen aus der
    # Integritaetspruefung (dieselbe Begruendung wie broker.ssh_fehl_zuruecksetzen).
    # Pfade an Zugang oder Pruefung (hand_aenderung.IMMER_MELDEN) gehen
    # zusaetzlich per Mail hinaus.
    if op in ("broker.aide_uebernehmen", "broker.aide_eintrag_uebernehmen"):
        from backend import aide_abgleich
        kennung = str(args.get("kennung") or "")[:32]
        eintrag = str(args.get("eintrag") or "")[:32]
        einzeln = op == "broker.aide_eintrag_uebernehmen"
        audit_key = f"{op}:{kennung}" + (f":{eintrag}" if einzeln else "")
        fehler = _nachweis(args, by, op, audit_key, peer)
        if fehler:
            return fehler
        # Name: Angabe des Aufrufers (nicht pruefbar, so gekennzeichnet); belegt sind
        # der Code-Vorgang und der Aufrufer laut Kernel (siehe _aufrufer).
        wer = str(args.get("wer") or by)
        vorgang = freigabe.vorgang()
        aufrufer = _aufrufer(peer)[1]
        erg = (aide_abgleich.eintrag_uebernehmen(kennung, eintrag, wer, aufrufer=aufrufer) if einzeln
               else aide_abgleich.uebernehmen(kennung, wer, aufrufer=aufrufer))
        heikel = [p for p in (erg.get("heikel") or []) if isinstance(p, str)] if erg.get("ok") else []
        if heikel:
            aide_abgleich.uebernahme_melden(wer, heikel, bool(erg.get("stand_uebernommen")) or not einzeln,
                                            aufrufer=aufrufer)
        policy.audit(by, op, audit_key, "executed" if erg.get("ok") else "fehler",
                     detail=str(erg.get("fehler", ""))[:200],
                     info=(_angabe_info(wer, vorgang) + (" heikel=" + ",".join(heikel) if heikel else ""))[:300],
                     peer=peer)
        return {"ok": True, "result": erg}
    # ── Integritaetspruefung (AIDE) ein-/ausschalten ──
    # Ausschalten nimmt dem Server die Pruefung auf veraenderte Dateien – wer den
    # Dienst uebernommen hat, wuerde genau das tun (Begruendung wie Befund Q6).
    # Also nur mit Freigabe-Code, und es geht eine Mail hinaus. Einschalten
    # verschaerft nur und braucht keinen Code.
    if op == "broker.aide_schalten":
        from backend import aide_abgleich
        an = args.get("an")
        if not isinstance(an, bool):
            return {"ok": False, "error": "an: true|false"}
        audit_key = f"{op}:{'an' if an else 'aus'}"
        if not an:
            fehler = _nachweis(args, by, op, audit_key, peer)
            if fehler:
                return fehler
        wer = str(args.get("wer") or by)
        vorgang = freigabe.vorgang() if not an else 0
        aufrufer = _aufrufer(peer)[1]
        erg = aide_abgleich.schalten(an, wer, aufrufer=aufrufer)
        if erg.get("ok") and not an and not erg.get("unveraendert"):
            aide_abgleich.ausschalten_melden(wer, aufrufer=aufrufer)
        policy.audit(by, op, audit_key, "executed" if erg.get("ok") else "fehler",
                     detail=str(erg.get("fehler") or erg.get("hinweis") or "")[:200],
                     info=_angabe_info(wer, vorgang), peer=peer)
        return {"ok": True, "result": erg}
    # ── Anonymisierer: Zuordnung eines Laufs aufdecken (Forensik) ──
    # Der Schluessel liegt beim Dienst; der Broker ist die SCHRANKE: ohne
    # gueltigen Freigabe-Code kein "ok", und jede Aufdeckung steht in seinem
    # Audit (root-eigen, vom Dienst nicht zu tilgen).
    if op == "broker.anonym_aufdecken":
        eintrag = str(args.get("eintrag", ""))[:32]
        audit_key = f"{op}:{eintrag}"
        fehler = _nachweis(args, by, op, audit_key, peer)
        if fehler:
            return fehler
        policy.audit(by, op, audit_key, "executed",
                     detail="Forensik: Zuordnung des Anonymisierers aufgedeckt", peer=peer)
        return {"ok": True}
    # ── RDP erlauben (xrdp/3389, Schalter unter KI & System) ──
    if op == "broker.rdp_status":
        from backend.broker import fernzugang
        return fernzugang.rdp_status()
    # Einschalten oeffnet einen Anmeldeweg von aussen -> Freigabe-Code (wie
    # 'allow'); Ausschalten schraenkt nur ein und braucht ihn nicht (K2).
    if op == "broker.rdp":
        from backend.broker import fernzugang
        aktion = str(args.get("aktion", ""))
        audit_key = f"{op}:{aktion}"
        if aktion == "an":
            fehler = _nachweis(args, by, op, audit_key, peer)
            if fehler:
                return fehler
        erg = fernzugang.rdp(aktion)
        policy.audit(by, op, audit_key, "executed" if erg.get("ok") else "fehler",
                     rc=erg.get("rc"), detail=str(erg.get("meldung", ""))[:200], peer=peer)
        return erg
    # ── Ausgangsfilter (Haertung D1, Regeln in deploy/security/ausgang.sh) ──
    if op == "broker.ausgang_status":
        from backend.broker import ausgang
        return ausgang.status(args.get("stunden", ausgang.STUNDEN_VORGABE), args.get("seit"))
    # pruefen schreibt nichts (Wegwerf-Kopie) und braucht keinen Code;
    # speichern und entfernen entscheiden, was der Server nach aussen darf.
    # warnung_zuruecksetzen nimmt nur die Meldung am Zahnrad weg – OHNE Code
    # (Betreiberentscheid 2026-12-03, anders als broker.ssh_fehl_zuruecksetzen):
    # der Filter sperrt weiter, Journal und Audit behalten alles.
    if op == "broker.ausgang":
        from backend.broker import ausgang
        aktion = str(args.get("aktion", ""))
        audit_key = f"{op}:{aktion}"
        if aktion == "pruefen":
            return ausgang.pruefen(args.get("text"))
        if aktion not in ("speichern", "entfernen", "warnung_zuruecksetzen"):
            return {"ok": False, "meldung": f"Unbekannte Aktion: {aktion[:40]}"}
        if aktion != "warnung_zuruecksetzen":
            fehler = _nachweis(args, by, op, audit_key, peer)
            if fehler:
                return fehler
        from backend import ueberwachung
        if aktion == "warnung_zuruecksetzen":
            erg = ueberwachung.ausgang_quittieren(by)
        else:
            erg = ausgang.speichern(args.get("text")) if aktion == "speichern" else ausgang.entfernen()
            if erg.get("ok"):
                # Die Warnung stammt von den bisherigen Regeln. Ein Fehlschlag hier
                # macht das gelungene Anwenden nicht ungeschehen – "entfernt" fehlt dann.
                try:
                    weg = ueberwachung.ausgang_quittieren(by)
                    if weg.get("ok"):
                        erg["entfernt"] = weg.get("entfernt", 0)
                except Exception as e:  # noqa: BLE001
                    print(f"[broker] Warnung des Ausgangsfilters nicht zurueckgesetzt: {e}", flush=True)
        policy.audit(by, op, audit_key, "executed" if erg.get("ok") else "fehler",
                     rc=erg.get("rc"), detail=str(erg.get("meldung", ""))[:200], peer=peer)
        return erg
    # ── GRUB-Kennwort (Haertung D6, Regeln in deploy/security/grub_kennwort.sh) ──
    if op == "broker.grub_status":
        from backend.broker import grub
        return grub.status()
    # Das Audit nennt die Aktion, NIE das Kennwort – es steht nur in der Antwort
    if op == "broker.grub":
        from backend.broker import grub
        aktion = str(args.get("aktion", ""))
        if aktion not in ("setzen", "entfernen"):
            return {"ok": False, "meldung": f"Unbekannte Aktion: {aktion[:40]}"}
        audit_key = f"{op}:{aktion}"
        fehler = _nachweis(args, by, op, audit_key, peer)
        if fehler:
            return fehler
        erg = grub.setzen() if aktion == "setzen" else grub.entfernen()
        policy.audit(by, op, audit_key, "executed" if erg.get("ok") else "fehler",
                     rc=erg.get("rc"), detail=str(erg.get("meldung", ""))[:200], peer=peer)
        return erg
    # ── Paketquelle: zentraler Spiegel (Regeln in paketquelle.py) ──
    if op == "broker.paketquelle_status":
        from backend.broker import paketquelle
        return paketquelle.status()
    # ``pruefen`` schreibt nichts ausser dem Ergebnis der Probe – ohne Code aber
    # NUR das Hinterlegte (Befund Q14): mit Eingaben startete root ``apt-get update``
    # gegen eine vom Dienstkonto gewaehlte Adresse und legte ihr das hinterlegte
    # Client-Zertifikat vor. Neue Angaben pruefen, ``speichern`` und ``aus`` mit
    # Freigabe-Code: das bestimmt, woher root Programme installiert.
    # Das Audit nennt Aktion und Adresse, NIE Schluessel oder Zertifikate.
    if op == "broker.paketquelle":
        from backend.broker import paketquelle
        aktion = str(args.get("aktion", ""))
        if aktion not in ("pruefen", "speichern", "aus"):
            return {"ok": False, "meldung": f"Unbekannte Aktion: {aktion[:40]}"}
        audit_key = f"{op}:{aktion}"
        nur_hinterlegt = aktion == "pruefen" and not paketquelle.hat_eingaben(args)
        # Speichern genau der Eingaben, die eben MIT Code geprueft wurden: der Pruefschein
        # ersetzt den zweiten Code (einmal, kurz, an Code-Vorgang, Aufrufer laut Kernel
        # und Eingaben gebunden; der Name ``by`` ist nur Angabe – paketquelle.py)
        bindung = _aufrufer(peer)[0]
        vorgang = (paketquelle.pruefschein_einloesen(args.get("pruefschein"), args, by, bindung)
                   if aktion == "speichern" else 0)
        mit_schein = vorgang > 0
        if not nur_hinterlegt and not mit_schein:
            fehler = _nachweis(args, by, op, audit_key, peer)
            if fehler:
                return fehler
            vorgang = freigabe.vorgang()
        if nur_hinterlegt:
            erg = paketquelle.pruefen_hinterlegt()
        elif aktion == "pruefen":
            erg = paketquelle.pruefen(args)
            schein = paketquelle.pruefschein_ausstellen(args, by, vorgang, bindung) if erg.get("ok") else ""
            if schein:
                erg["pruefschein"] = schein
        elif aktion == "speichern":
            erg = paketquelle.speichern(args)
        else:
            erg = paketquelle.aus()
        url = ("(hinterlegt)" if nur_hinterlegt else str(args.get("url") or "")[:120]) if aktion != "aus" else ""
        if mit_schein:
            url += " (geprueft mit Freigabe-Code)"
        policy.audit(by, op, audit_key, "executed" if erg.get("ok") else "fehler",
                     detail=(url + " " + str(erg.get("meldung", ""))).strip()[:200],
                     info=_angabe_info(by, vorgang) if not nur_hinterlegt else "", peer=peer)
        return erg
    # ── Debian-Version: Bereitschaft fuer die naechste Hauptversion (debian_version.py) ──
    # Beide lesen nur und nehmen KEINE Angaben entgegen, deshalb ohne Freigabe-Code: root
    # fragt nur Adressen ab, die schon in den Paketquellen stehen. Ein Upgrade gibt es
    # hier nicht – kommt es, braucht es eine eigene Op MIT Freigabe-Code.
    if op == "broker.debian_status":
        from backend.broker import debian_version
        return debian_version.status()
    if op == "broker.debian_pruefen":
        from backend.broker import debian_version
        erg = debian_version.pruefen()
        policy.audit(by, op, op, "executed" if erg.get("ok") else "fehler",
                     detail=str(erg.get("meldung", ""))[:200], peer=peer)
        return erg
    # ── Jira-Erweiterung zentral verteilen (Regeln in erweiterung.py) ──
    if op == "broker.erweiterung_status":
        from backend.broker import erweiterung
        return erweiterung.status()
    # Einrichten mit Freigabe-Code: es legt fest, an welche Adresse die Erweiterung
    # auf JEDEM Arbeitsplatz ihre Anmeldung schickt. Ausschalten schraenkt nur ein.
    if op == "broker.erweiterung":
        from backend.broker import erweiterung
        aktion = str(args.get("aktion", ""))
        if aktion not in ("einrichten", "aus"):
            return {"ok": False, "meldung": f"Unbekannte Aktion: {aktion[:40]}"}
        audit_key = f"{op}:{aktion}"
        if aktion == "einrichten":
            fehler = _nachweis(args, by, op, audit_key, peer)
            if fehler:
                return fehler
            erg = erweiterung.einrichten(args.get("basis"), args.get("jira"))
        else:
            erg = erweiterung.aus()
        policy.audit(by, op, audit_key, "executed" if erg.get("ok") else "fehler",
                     detail=str(erg.get("meldung", ""))[:200],
                     info=f"basis={str(args.get('basis', ''))[:120]} jira={str(args.get('jira', ''))[:120]}"
                     if aktion == "einrichten" else "", peer=peer)
        return erg
    # Paket neu bauen: OHNE Code, aber nur vom laufenden Dienst. Der Code stammt aus
    # der Broker-Kopie, die Adressen aus dem root-eigenen Stand; der Dienst bestimmt
    # nur Name, Farbe und Symbole.
    if op == "broker.erweiterung_bauen":
        from backend.broker import erweiterung
        ok, grund = vom_dienst(peer)
        if not ok:
            policy.audit(by or "system", op, op, "abgewiesen", detail=grund, peer=peer)
            return {"ok": False, "error": "Nur der Dienst darf das anfordern"}
        erg = erweiterung.bauen(args.get("marke"), args.get("akzent"), args.get("symbole"))
        if erg.get("neu") or not erg.get("ok"):
            policy.audit(by or "system", op, op, "executed" if erg.get("ok") else "fehler",
                         detail=str(erg.get("meldung", ""))[:200], peer=peer)
        return erg
    # ── Programmcode gehoert root (Haertung D3, Regeln in code_schutz.py) ──
    if op == "broker.code_status":
        from backend.broker import code_schutz
        return code_schutz.status()
    # Ein- und Ausschalten mit Freigabe-Code: Ausschalten gaebe einem
    # eingeschleusten Prozess den Programmcode zurueck, Einschalten haelt den
    # Dienst an. ``pruefen`` aendert nichts.
    if op == "broker.code_schutz":
        from backend.broker import code_schutz
        aktion = str(args.get("aktion", ""))
        if aktion == "pruefen":
            return {"ok": True, **code_schutz.vorpruefung()}
        if aktion not in ("an", "aus"):
            return {"ok": False, "meldung": f"Unbekannte Aktion: {aktion[:40]}"}
        audit_key = f"{op}:{aktion}"
        fehler = _nachweis(args, by, op, audit_key, peer)
        if fehler:
            return fehler
        erg = code_schutz.starten(aktion, wer=by)
        policy.audit(by, op, audit_key, "executed" if erg.get("ok") else "fehler",
                     detail=str(erg.get("meldung", ""))[:200], peer=peer)
        return erg
    # ── Datenplatte verschluesseln (Haertung D4, Regeln in datendisk.py) ──
    if op == "broker.platte_status":
        from backend.broker import datendisk
        return datendisk.status()
    # ``pruefen`` und ``vorbereiten`` aendern nichts (die Passphrase wird erst mit "an" gueltig).
    # An und aus mit Freigabe-Code: an sperrt den Server im Zweifel nach jedem Neustart, aus hebt
    # den Schutz auf. ``fortsetzen`` beendet nur, was mit Code begonnen wurde, und braucht die
    # Passphrase. Das Audit nennt sie nie.
    if op == "broker.platte":
        from backend.broker import datendisk
        aktion = str(args.get("aktion", ""))
        if aktion == "pruefen":
            return {"ok": True, **datendisk.vorpruefung()}
        if aktion not in ("vorbereiten", "an", "aus", "fortsetzen"):
            return {"ok": False, "meldung": f"Unbekannte Aktion: {aktion[:40]}"}
        audit_key = f"{op}:{aktion}"
        if aktion == "vorbereiten":
            erg = datendisk.vorbereiten()
        else:
            if aktion != "fortsetzen":
                fehler = _nachweis(args, by, op, audit_key, peer)
                if fehler:
                    return fehler
            erg = datendisk.starten(aktion, str(args.get("passphrase", ""))[:80], str(args.get("modus", ""))[:16], wer=by)
        policy.audit(by, op, audit_key, "executed" if erg.get("ok") else "fehler",
                     detail=str(erg.get("meldung", ""))[:200], info=f"modus={str(args.get('modus', ''))[:16]}" if aktion == "an" else "",
                     peer=peer)
        return erg
    # Update und Pakete im gesperrten Zustand. OHNE Code, wie bisher die
    # Update-Pille: der Dienst bestimmt nur, DASS etwas geschieht. WAS eingespielt
    # wird, steht im signierten Stand (Spitze von master, Lock-Dateien).
    if op == "broker.code_holen":
        from backend.broker import code_schutz
        erg = code_schutz.update_holen(str(args.get("sprache", ""))[:5])
        # Journal statt Audit: jeder offene Admin-Reiter fragt alle 30 Minuten.
        # user und ip sind Angaben des Dienstes, peer stammt vom Kernel.
        print("[Broker] op=%s (Update-Abruf, git fetch) user=%s ip=%s ergebnis=%s %s" % (
            op, _angabe(by) or "system", _angabe(args.get("ip")) or "-", "ok" if erg.get("ok") else "fehler", peer), flush=True)
        return erg
    if op == "broker.code_update":
        from backend.broker import code_schutz
        erg = code_schutz.update_anwenden(str(args.get("sprache", ""))[:5], wer=_angabe(by))
        ip = _angabe(args.get("ip"))
        policy.audit(by or "system", op, op, "executed" if erg.get("ok") else "fehler",
                     detail=str(erg.get("error") or erg.get("output") or "")[:200],
                     info=f"ip={ip}" if ip else "", peer=peer)
        return erg
    # Update mit Rueckweg (backend/broker/rueckweg.py). Nur vom laufenden Dienst: die
    # Sicherung kostet Platz und Minuten, der Neustart stoppt den Dienst.
    if op in ("broker.rueckweg_sichern", "broker.rueckweg_neustart"):
        from backend.broker import rueckweg
        ok, grund = vom_dienst(peer)
        if not ok:
            policy.audit(by or "system", op, op, "abgewiesen", detail=grund, peer=peer)
            return {"ok": False, "error": "Nur der Dienst darf das anfordern"}
        if op == "broker.rueckweg_neustart":
            erg = rueckweg.neustart_starten(str(args.get("name", ""))[:64])
        else:
            # Befund Q14: unter der Sperre (kein zweiter Lauf, kein Rueckweg dazwischen)
            # und VORLAEUFIG – erst das folgende Update bestaetigt den Stand; bis dahin
            # verdraengt er keinen anderen.
            try:
                with rueckweg.cs.sperre():
                    erg = rueckweg.sichern(wer=_angabe(by), vom_dienst=True)
            except rueckweg.Fehler as e:
                erg = {"ok": False, "error": str(e)}
        policy.audit(by or "system", op, op, "executed" if erg.get("ok") else "fehler",
                     detail=str(erg.get("error") or erg.get("name") or "")[:200], peer=peer)
        return erg
    if op == "broker.code_auftrag":
        from backend.broker import code_schutz
        art, skill = str(args.get("art", ""))[:16], str(args.get("skill", ""))[:64]
        if art not in ("kern", "skill", "node"):
            return {"ok": False, "meldung": "Unbekannter Auftrag"}
        erg = code_schutz.starten(art, skill, wer=by)
        policy.audit(by or "system", op, f"{op}:{art}:{skill}", "executed" if erg.get("ok") else "fehler",
                     detail=str(erg.get("meldung", ""))[:200], peer=peer)
        return erg
    # Schluessel hinterlegen/entfernen: IMMER mit Code – ein Schluessel ist ein
    # dauerhafter Weg zu root, der Jarvis ueberlebt (Schranken in fernzugang.py)
    if op == "broker.ssh_schluessel":
        from backend.broker import fernzugang
        aktion = str(args.get("aktion", ""))
        konto = str(args.get("konto", ""))[:64]
        audit_key = f"{op}:{aktion}:{konto}"
        fehler = _nachweis(args, by, op, audit_key, peer)
        if fehler:
            return fehler
        erg = fernzugang.schluessel(aktion, konto, str(args.get("schluessel", ""))[:16384],
                                    str(args.get("fingerabdruck", ""))[:80])
        policy.audit(by, op, audit_key, "executed" if erg.get("ok") else "abgewiesen",
                     detail=str(erg.get("meldung", ""))[:200],
                     info=f"fingerabdruck={erg.get('fingerabdruck') or args.get('fingerabdruck', '')}",
                     peer=peer)
        return erg
    # ── Zwei-Faktor-Code der ANMELDUNG gegen denselben Schluessel pruefen ──
    # Betreiberentscheid 2026-10-20: genau EIN Eintrag in der Authenticator-App.
    # Deshalb liegt das Geheimnis nur noch hier (root-eigen) und die Anmeldung
    # fragt den Broker, statt es selbst in ``data/auth_state.json`` zu halten –
    # die Richtung ist entscheidend, denn andersherum (Broker prueft gegen das
    # Geheimnis des Backends) waere Befund K2 wieder offen.
    #
    # ⚠ KEIN Nachweis-Aufruf hier: diese Op IST die Nachweispruefung. Sie ist
    # damit ein Orakel, das jeder Prozess des Dienstbenutzers befragen kann –
    # die einzige Schranke dagegen ist die Fehlversuch-Sperre in
    # ``freigabe.pruefen`` (eigener Zaehler fuer ``login``, siehe dort).
    #
    # ⚠ DER SCHLUESSEL GILT JE SERVER, NICHT JE KONTO. ``konto`` steht nur im
    # Audit. Mehrere Konten mit ``totp_secret == "broker"`` teilen sich denselben
    # Code – das ist fuer EINEN Administrator gedacht; Waechter
    # ``tests/test_broker_totp.py`` prueft, dass es bei einem bleibt.
    if op == "broker.totp_pruefen":
        konto = str(args.get("konto", ""))
        audit_key = f"login:{konto}"
        ok, grund = freigabe.pruefen(args.get("code"), zweck=freigabe.ZWECK_LOGIN)
        policy.audit(by, op, audit_key, "ok" if ok else "abgewiesen",
                     detail="" if ok else f"2FA-Code: {grund}", peer=peer)
        return {"ok": ok, "grund": grund,
                "error": "" if ok else freigabe.MELDUNG.get(grund, "Code ungueltig")}
    # ── E-Mail-Versand (KI & System -> E-Mail-Versand, backend/mail_meldung.py) ──
    if op == "broker.mailversand_status":
        from backend import mail_meldung
        return mail_meldung.status()
    # KEIN Freigabe-Code (Betreiberentscheid 2026-11-24): Administratoren sind
    # mit Zwei-Faktor angemeldet, ein zweiter Code fuer Absender/Empfaenger war
    # "bullshit fuer Admins". Jede Aenderung steht im Audit (Wer, Werte).
    if op == "broker.mailversand":
        from backend import mail_meldung
        aktion = str(args.get("aktion", ""))
        audit_key = f"{op}:{aktion}"
        abschied: dict = {}
        if aktion == "test":
            erg = mail_meldung.test()
            policy.audit(by, op, audit_key, "executed" if erg.get("ok") else "fehler",
                         detail=str(erg.get("meldung", ""))[:200], peer=peer)
            return erg
        if aktion == "einrichten":
            erg = mail_meldung.einrichten()
        elif aktion == "aktiv":
            # Schalter "E-Mail-Versand einschalten" (wie "RDP erlauben", 2026-11-29);
            # nur ein echtes True schaltet ein – alles andere ist "aus".
            abschied = mail_meldung.aenderung_melden({"aktiv": args.get("an") is True}, by, peer)
            if not abschied.get("weiter"):
                return _abschied_abgewiesen(mail_meldung, abschied, by, op, audit_key, peer)
            erg = mail_meldung.aktiv_setzen(args.get("an") is True)
        elif aktion == "sprache":
            # Nur Sprache und Markenname (beim Umschalten der Oberflaechensprache)
            sprache = str(args.get("sprache", ""))
            marke, f = mail_meldung.text_pruefen(args.get("marke", ""), "Marke")
            if sprache not in mail_meldung.SPRACHEN or f:
                return mail_meldung.antwort(False, f or mail_meldung.Meldung(
                    "sprache_unbekannt", "Unbekannte Sprache", wert=sprache[:5]))
            werte = {"MAIL_SPRACHE": sprache}
            if marke:
                werte["MAIL_MARKE"] = marke
            mail_meldung._konf_schreiben(werte)
            erg = mail_meldung.antwort(True, mail_meldung.Meldung("sprache_uebernommen", "Sprache übernommen"),
                                       gespeichert=werte)
        elif aktion == "speichern":
            empf, f1 = mail_meldung.empfaenger_pruefen(args.get("empfaenger", ""))
            relay, f2 = mail_meldung.relay_pruefen(args.get("relay", ""))
            quellen, f3 = mail_meldung.quellen_pruefen(args.get("quellen", []))
            absender, f4 = mail_meldung.absender_pruefen(args.get("absender", ""))
            name, f5 = mail_meldung.text_pruefen(args.get("absender_name", ""), "Name")
            betreff, f6 = mail_meldung.text_pruefen(args.get("betreff", ""), "Betreff")
            marke, f7 = mail_meldung.text_pruefen(args.get("marke", ""), "Marke")
            sprache = str(args.get("sprache", "") or mail_meldung.konf()["sprache"])
            f8 = "" if sprache in mail_meldung.SPRACHEN else mail_meldung.Meldung(
                "sprache_unbekannt", "Unbekannte Sprache", wert=sprache[:5])
            fehler = f1 or f2 or f3 or f4 or f5 or f6 or f7 or f8
            if fehler:
                return mail_meldung.antwort(False, fehler)
            # Letzte Mail an die bisherigen Empfaenger, BEVOR die Aenderung wirkt
            # (Betreiberentscheid 2026-12-22, mail_meldung.aenderung_melden).
            abschied = mail_meldung.aenderung_melden({"empfaenger": empf, "relay": relay, "quellen": quellen},
                                                     by, peer)
            if not abschied.get("weiter"):
                return _abschied_abgewiesen(mail_meldung, abschied, by, op, audit_key, peer)
            mail_meldung._konf_schreiben({"MAIL_EMPFAENGER": ",".join(empf), "MAIL_RELAY": relay,
                                          "MAIL_QUELLEN": ",".join(quellen), "MAIL_ABSENDER": absender,
                                          "MAIL_ABSENDER_NAME": name, "MAIL_BETREFF": betreff,
                                          "MAIL_SPRACHE": sprache,
                                          "MAIL_MARKE": marke or mail_meldung.konf()["marke"]})
            erg = mail_meldung.anwenden() if mail_meldung.installiert() else \
                mail_meldung.antwort(True, mail_meldung.Meldung(
                    "gespeichert_ohne_mailserver", "Gespeichert – wirksam, sobald der Mailserver eingerichtet ist"))
            erg["gespeichert"] = {"empfaenger": empf, "relay": relay, "quellen": quellen,
                                  "absender": absender, "absender_name": name, "betreff": betreff,
                                  "sprache": sprache}
        else:
            return mail_meldung.antwort(False, mail_meldung.Meldung(
                "aktion_unbekannt", f"Unbekannte Aktion: {aktion}", wert=aktion[:40]))
        detail = str(erg.get("meldung", ""))[:200]
        if abschied.get("noetig"):
            # Ergebnis der letzten Mail an die bisherigen Empfaenger: in Antwort UND Audit
            erg["abschied"] = {"ok": bool(abschied.get("ok")), "code": str(abschied.get("code") or ""),
                               "zugestellt": abschied.get("zugestellt")}
            detail = ("%s; Mitteilung an bisherige Empfaenger: %s" % (detail, abschied.get("code") or "?"))[:300]
        policy.audit(by, op, audit_key, "executed" if erg.get("ok") else "fehler",
                     detail=detail,
                     info=str(erg.get("gespeichert", ""))[:300], peer=peer)
        return erg
    # Sicherheitsmeldung des Dienstes: nur feste Arten und wenige gekuerzte
    # Felder (mail_meldung.sicherheit baut den Text), gedrosselt, ohne Audit –
    # das Ereignis selbst steht schon im Sicherheitsprotokoll. Das gilt aber
    # nur, wenn der DIENST fragt (vom_dienst): ein Testprozess hat ein eigenes
    # Protokoll, und seine Mail haette kein Ereignis hinter sich.
    if op == "broker.mail_melden":
        ok, grund = vom_dienst(peer)
        if not ok:
            print("[Broker] Sicherheitsmeldung abgewiesen (%s): %s" % (grund, peer), flush=True)
            policy.audit(by, op, str(args.get("art", ""))[:40], "abgewiesen",
                         detail="nicht vom Dienst: " + grund, peer=peer)
            return {"ok": False, "gesendet": False, "error": "Sicherheitsmeldungen nur vom Dienst"}
        from backend import mail_meldung
        return mail_meldung.sicherheit(args)
    if op == "broker.policy_remove":
        fehler = _nachweis(args, by, op, key, peer)
        if fehler:
            return fehler
        ok = policy.remove(key)
        if ok:
            policy.audit(by, op, key, "removed", peer=peer)
        return {"ok": ok}
    return None
