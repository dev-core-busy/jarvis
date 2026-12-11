"""Jarvis Cron-Scheduler – proaktiver Agent via APScheduler."""

import asyncio
import json

from backend import atomar as _atomar  # atomar + fail-closed (Code-Review 2026-10-18)
import time
import uuid
from pathlib import Path
from typing import Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

JOBS_FILE = Path("data/scheduled_jobs.json")

# Auftraggeber-Name für Jobs ohne gespeicherten Besitzer (Altbestand). Bewusst
# ein Name, der keinem echten Benutzer entspricht: er ist damit unprivilegiert
# UND besitzt keine Dokumente (Eigentümer-Schranke greift fail-closed).
_LEGACY_ACTOR = "__cron_ohne_besitzer__"

# Wird von main.py gesetzt
_agent_manager = None
_broadcast_fn = None  # async fn(msg, besitzer=) -> nur Besitzer + Admins (Pentest C3)


class JobsUnlesbar(ValueError):
    """Die Auftragsliste existiert, laesst sich aber nicht lesen oder deuten.

    ValueError, damit die vorhandenen Endpunkte (``except ValueError`` -> 400)
    den Grund an die Oberflaeche reichen, statt mit 500 zu enden."""


def init(agent_manager, broadcast_fn):
    global _agent_manager, _broadcast_fn
    _agent_manager = agent_manager
    _broadcast_fn = broadcast_fn


class CronManager:
    def __init__(self):
        self._scheduler = AsyncIOScheduler(timezone="Europe/Berlin")
        self._jobs: list[dict] = []
        # ⚠ DER BESTAND IST ERST NACH _load() GUELTIG - und das ist keine
        # Feinheit, sondern ein bezahlter Datenverlust (2026-09-21, ECHT):
        # ein Startup-Hook rief add_job(), BEVOR start() gelaufen war. _jobs war
        # dabei die leere Liste aus diesem Konstruktor, add_job haengte an, und
        # _save() schrieb eine Liste mit GENAU EINEM Eintrag auf die Platte -
        # der taegliche Auto-Update-Auftrag war damit weg. Kein Fehler, keine
        # Meldung: das Journal sagte nur "1 Jobs geladen", wie an jedem Tag
        # davor auch (dort war es der andere Job).
        # Deshalb entscheidet ab jetzt NICHT mehr die Aufrufreihenfolge:
        # jeder Zugriff laedt bei Bedarf selbst (_ensure_loaded), und _save()
        # verweigert den Dienst, solange nie geladen wurde.
        self._geladen = False
        # Zuletzt gemeldeter Ladefehler - damit ein dauerhaft unlesbarer
        # Bestand das Journal nicht bei JEDEM Zugriff erneut fuellt.
        self._ladefehler = ""

    # ─── Lifecycle ───────────────────────────────────────────────────────────

    def start(self):
        JOBS_FILE.parent.mkdir(parents=True, exist_ok=True)
        self._ensure_loaded()
        for job in self._jobs:
            if job.get("enabled"):
                self._register(job)
        self._scheduler.start()
        print(f"[Scheduler] gestartet – {len(self._jobs)} Jobs geladen", flush=True)

    def stop(self):
        if self._scheduler.running:
            self._scheduler.shutdown(wait=False)

    # ─── CRUD ────────────────────────────────────────────────────────────────

    def list_jobs(self) -> list[dict]:
        self._ensure_loaded()
        return self._jobs

    def get_job(self, job_id: str) -> Optional[dict]:
        self._ensure_loaded()
        return next((j for j in self._jobs if j["id"] == job_id), None)

    def add_job(self, label: str, cron: str, task: str, enabled: bool = True,
                job_id: str | None = None, once: bool = False,
                owner: str = "", owner_privileged: bool = False,
                created_via: str = "", kind: str = "agent",
                payload: dict | None = None, aussenwirkung: bool = False) -> dict:
        """Legt einen Job an.

        owner/owner_privileged sind die AUFTRAGGEBER-BINDUNG: sie entscheiden,
        mit welchen Rechten der Job spaeter laeuft (siehe _execute). Ohne diese
        Bindung lief ein Job mit der Identitaet, die zufaellig am geteilten
        Hauptagenten hing – ein leerer Wert galt als privilegiert, ein Job eines
        Domain-Nutzers konnte also mit Root-Rechten feuern.
        Default ist bewusst unprivilegiert: privilegiert wird nur, wer es
        ausdruecklich anfordert und es auch selbst sein darf (siehe Aufrufer).

        kind unterscheidet ZWEI Job-Arten (seit 2026-07-29):
          'agent'    – der Auftragstext geht an den Agenten (Werkzeugkasten).
                       Nur Administratoren duerfen solche Jobs anlegen.
          'reminder' – reiner Sendeauftrag, `payload` = {channel,to,message}.
                       Wird DIREKT versendet, ohne LLM und ohne Werkzeuge
                       (siehe backend/reminders.py). Nur so kann ein
                       unprivilegierter Messenger-Absender eine Erinnerung
                       setzen, ohne sich damit einen zeitversetzten
                       Agentenlauf einzurichten.
          'wissensabgleich' – Wartungsauftrag (seit 2026-09-21): sieht nach, ob
                       sich in den Wissensordnern etwas geaendert hat, und
                       indiziert nur dann nach. Ebenfalls OHNE LLM und OHNE
                       Werkzeuge - ein Modell zu bitten, einen Reindex
                       anzustossen, waere teuer, unzuverlaessig und voellig
                       unnoetig fuer eine deterministische Wartungsaufgabe.
          'cve_pruefung' – Sicherheitsluecken der installierten Pakete pruefen
                       (seit 2026-10-29, backend/cve_pruefung.py), `payload` =
                       {beheben: bool, schwelle: ""|alle|ab_niedrig|ab_mittel}.
                       Ebenfalls ohne LLM und ohne Werkzeuge.
          'loesungsarchiv' – geschlossene Jira-Tickets ins Loesungsarchiv
                       uebernehmen (seit 2026-11-01, backend/loesungsarchiv.py).
                       KEIN Agent: je Ticket hoechstens zwei Modellaufrufe mit
                       ``tools=[]``, der Ticketinhalt ist Fremdtext.

        ⚠ EINE NEUE ART GEHOERT IN DIE WHITELIST WEITER UNTEN. Steht sie nicht
        darin, wird der Job STILL zu einem Agentenlauf - er laeuft dann, tut
        etwas voellig anderes als bestellt, und niemand sieht warum.
        """
        self._schreibbar()
        job = {
            "id": job_id or str(uuid.uuid4()),
            "label": label,
            "cron": cron,
            "task": task,
            "enabled": enabled,
            "once": once,   # True → Job löscht sich nach einmaligem Ausführen
            "kind": kind if kind in ("agent", "reminder", "wissensabgleich",
                                     "cve_pruefung", "loesungsarchiv") else "agent",
            "payload": dict(payload or {}),
            "owner": owner or "",
            "owner_privileged": bool(owner_privileged),
            "created_via": created_via or "",
            # BSI H8/H9-Rest (2026-10-11): darf der Agentenlauf dieses Auftrags
            # nach aussen wirken/loeschen? Vorgabe NEIN – nur ein echtes True.
            "aussenwirkung": aussenwirkung is True,
            "created_at": int(time.time()),
            "last_run": None,
            "last_result": None,
        }
        self._validate_cron(cron)
        # Vorhandenen Job mit gleicher ID ersetzen
        self._jobs = [j for j in self._jobs if j["id"] != job["id"]]
        self._jobs.append(job)
        self._unregister(job["id"])
        if enabled:
            self._register(job)
        self._save()
        return job

    # Nur diese Felder dürfen von aussen geändert werden. Die Auftraggeber-Bindung
    # (owner/owner_privileged) ist NICHT dabei: sonst könnte sich ein Domain-Nutzer
    # per PUT selbst `owner_privileged: true` setzen und hätte damit genau die
    # Rechteerhöhung, die diese Bindung verhindern soll. Übernahme nur über
    # claim_job() (Admin).
    # Ebenfalls NICHT dabei: `kind`/`payload` (seit 2026-07-29) – ein
    # Erinnerungs-Job (reiner Versand) dürfte sonst nachträglich in einen
    # Agenten-Job umgeschrieben werden und wäre damit wieder ein zeitversetzter
    # Auftrag mit Werkzeugkasten.
    # `aussenwirkung` (BSI H8/H9-Rest) IST dabei: der PUT ist admin-only
    # (_require_trigger_admin), und genau dort setzt ein Admin die Freigabe.
    UPDATABLE_FIELDS = {"label", "cron", "task", "enabled", "once", "aussenwirkung"}

    def set_cve_payload(self, job_id: str, payload: dict) -> dict:
        """Optionen eines CVE-Pruefauftrags aendern – NUR fuer diese Art.

        `payload` steht bewusst NICHT in UPDATABLE_FIELDS (ein Erinnerungs-
        Auftrag liesse sich sonst umschreiben). Hier geht es ausschliesslich
        um den Haken "beheben" und die Schwelle eines Auftrags, der schon
        `cve_pruefung` IST; die Art selbst bleibt unveraenderlich.
        """
        self._schreibbar()
        job = self.get_job(job_id)
        if not job:
            raise ValueError(f"Job {job_id} nicht gefunden")
        job["payload"] = self._cve_payload_pruefen(job, payload)
        self._save()
        return job

    @staticmethod
    def _cve_payload_pruefen(job: dict, payload) -> dict:
        """Geprueftes CVE-Payload fuer ``job`` – wirft ValueError, aendert NICHTS."""
        from backend import cve_pruefung
        if job.get("kind") != "cve_pruefung":
            raise ValueError("Nur CVE-Pruefauftraege haben diese Optionen")
        return cve_pruefung.auftrag_payload(payload)

    def update_job(self, job_id: str, **fields) -> dict:
        """Aendert die freigegebenen Felder eines Auftrags (``UPDATABLE_FIELDS``)
        und – nur bei CVE-Pruefauftraegen – dessen Optionen unter ``cve``.

        ⚠ ERST ALLES PRUEFEN, DANN AENDERN (Code-Review 2026-11-01): bis dahin
        speicherte der Endpunkt die CVE-Optionen ueber ``set_cve_payload`` VOR
        diesem Aufruf. Scheiterte danach der Cron-Ausdruck, antwortete er mit
        400 – und ``beheben: true`` stand trotzdem auf der Platte, der Auftrag
        behob also automatisch, waehrend die Oberflaeche "nicht gespeichert"
        meldete.
        """
        self._schreibbar()
        job = self.get_job(job_id)
        if not job:
            raise ValueError(f"Job {job_id} nicht gefunden")
        payload = self._cve_payload_pruefen(job, fields["cve"]) if "cve" in fields else None
        fields = {k: v for k, v in fields.items() if k in self.UPDATABLE_FIELDS}
        if "aussenwirkung" in fields and not isinstance(fields["aussenwirkung"], bool):
            raise ValueError("aussenwirkung muss true/false sein")
        # Cron prüfen wenn geändert
        if "cron" in fields:
            self._validate_cron(fields["cron"])
        if payload is not None:
            job["payload"] = payload
        job.update(fields)
        # APScheduler-Job neu registrieren
        self._unregister(job_id)
        if job.get("enabled"):
            self._register(job)
        self._save()
        return job

    def delete_job(self, job_id: str):
        self._schreibbar()
        job = self.get_job(job_id)
        if not job:
            raise ValueError(f"Job {job_id} nicht gefunden")
        self._unregister(job_id)
        self._jobs = [j for j in self._jobs if j["id"] != job_id]
        self._save()

    async def run_now(self, job_id: str, von: str = "", konfig: str | None = None) -> str:
        """Job sofort ausführen (unabhängig vom Zeitplan).

        ``von`` = wer ausgeloest hat – steht im Protokoll (backend/cron_log.py).
        Die RECHTE des Laufs haengen weiter am Besitzer (_actor_for), nicht hieran.
        ``konfig`` gilt nur fuer das Loesungsarchiv: "Jetzt auswerten" einer
        EINZELNEN Konfiguration ueber den gemeinsamen Auftrag (seit 2026-12-11).
        """
        job = self.get_job(job_id)
        if not job:
            raise ValueError(f"Job {job_id} nicht gefunden")
        return await self._execute(job_id, ausloeser="manuell", von=von, konfig=konfig)

    def naechster_lauf(self, job_id: str) -> int | None:
        """Zeitpunkt (Epoch-Sekunden) des naechsten GEPLANTEN Laufs.

        Quelle ist der APScheduler selbst, nicht eine Nachrechnung des
        Cron-Ausdrucks: nur so stimmt die Anzeige mit dem ueberein, was
        wirklich feuert (Zeitzone, pausierter Auftrag, nicht registrierbarer
        Ausdruck). ``None`` = es ist kein Lauf geplant – die Anzeige sagt dann
        "nicht geplant" und nicht "nie"."""
        try:
            j = self._scheduler.get_job(job_id)
            t = getattr(j, "next_run_time", None) if j else None
            return int(t.timestamp()) if t else None
        except Exception:  # noqa: BLE001 – eine Anzeige darf nichts kippen
            return None

    def claim_job(self, job_id: str, user: str, privileged: bool) -> dict:
        """Auftraggeber-Bindung eines Jobs neu setzen (Admin-Übernahme).

        Der einzige Weg, einem Job Systemrechte zu geben – bewusst eine
        ausdrückliche Handlung eines Admins und kein Nebeneffekt eines Updates
        (vgl. UPDATABLE_FIELDS). Damit ist auch ein Altbestand-Job ohne Besitzer
        reparierbar, statt dauerhaft unprivilegiert zu scheitern.
        """
        self._schreibbar()
        job = self.get_job(job_id)
        if not job:
            raise ValueError(f"Job {job_id} nicht gefunden")
        job["owner"] = user or ""
        job["owner_privileged"] = bool(privileged)
        job["claimed_at"] = int(time.time())
        self._save()
        return job

    # ─── Interna ─────────────────────────────────────────────────────────────

    def _register(self, job: dict):
        """Job im APScheduler registrieren."""
        try:
            trigger = CronTrigger.from_crontab(job["cron"], timezone="Europe/Berlin")
            # AsyncIOScheduler führt async-Funktionen direkt im Event-Loop aus –
            # kein synchroner Wrapper nötig (der hatte RuntimeError in Thread-Pool)
            self._scheduler.add_job(
                self._execute,
                trigger=trigger,
                id=job["id"],
                args=[job["id"]],
                replace_existing=True,
                misfire_grace_time=300,
            )
        except Exception as e:
            print(f"[Scheduler] Fehler beim Registrieren von '{job['label']}': {e}", flush=True)

    def _unregister(self, job_id: str):
        try:
            if self._scheduler.get_job(job_id):
                self._scheduler.remove_job(job_id)
        except Exception:
            pass

    async def _execute(self, job_id: str, ausloeser: str = "zeitplan",
                       von: str = "", konfig: str | None = None) -> str:
        """Job ausführen: Agent-Task headless starten.

        ``ausloeser``/``von`` gehen nur ins Protokoll. Der APScheduler ruft mit
        ``args=[job_id]`` – also immer "zeitplan"."""
        job = self.get_job(job_id)
        if not job:
            return "Job nicht gefunden"

        task_text = job["task"]
        label = job["label"]
        print(f"[Scheduler] Starte Job '{label}': {task_text[:60]}...", flush=True)

        # Broadcast: Job gestartet
        if _broadcast_fn:
            await _broadcast_fn({
                "type": "cron_event",
                "event": "started",
                "job_id": job_id,
                "label": label,
            }, besitzer=(job.get("owner") or ""))

        result = "Fehler: AgentManager nicht verfügbar"
        # Status des Laufs, wenn er einen eigenen meldet (Loesungsarchiv);
        # sonst entscheidet das Protokoll am Text (cron_log.ist_fehler).
        status_ok: bool | None = None
        t0 = time.time()
        try:
            if job.get("kind") == "reminder":
                # Reiner Sendeauftrag: KEIN Agent, kein LLM, kein Werkzeug.
                # Das ist die ganze Sicherheitsaussage der Erinnerungs-Ausnahme
                # (backend/reminders.py) – wer das hier durch einen Agentenlauf
                # ersetzt, macht aus jeder Erinnerung wieder einen zeitversetzten
                # Auftrag, den ein injizierter Nachrichtentext steuern kann.
                from backend import reminders
                result = await reminders.deliver(job.get("payload") or {})
            elif job.get("kind") == "wissensabgleich":
                # Wartungsauftrag: KEIN Agent, kein LLM, kein Werkzeug - aus
                # demselben Grund wie oben, nur andersherum begruendet: hier
                # gibt es schlicht nichts zu entscheiden. Der Lauf sieht nach,
                # ob sich etwas geaendert hat, und indiziert nur dann nach.
                #
                # ⚠ ERST Confluence, DANN der Index (Vorgabe 2026-09-27): der
                # Confluence-Abgleich schreibt geaenderte Seiten als Dateien in
                # die Wissensordner, und der Index-Abgleich danach nimmt sie im
                # SELBEN Takt auf - ueber den einen vorhandenen Indizierweg.
                # Andersherum laege jede Aenderung einen Takt laenger brach.
                from backend import rag_autoindex, confluence_abgleich
                cf = await asyncio.to_thread(confluence_abgleich.lauf)
                erg = await asyncio.to_thread(rag_autoindex.lauf)
                result = str(erg.get("grund") or "")
                if cf.get("aktiv"):
                    result += " · Confluence: " + str(cf.get("grund") or "")
            elif job.get("kind") == "cve_pruefung":
                # Wartungsauftrag OHNE Agent: pruefen und – nur wenn im Auftrag
                # angehakt – beheben. Die Behebung laeuft ueber die Broker-Op
                # cve_beheben mit deren eigenen Grenzen.
                from backend import cve_pruefung
                pl = job.get("payload") or {}
                erg = await asyncio.to_thread(
                    cve_pruefung.lauf, beheben=pl.get("beheben") is True,
                    schwelle=pl.get("schwelle") or None, ausloeser="auftrag",
                    von=f"Auftrag '{label}'")
                result = cve_pruefung.kurzbericht(erg)
            elif job.get("kind") == "loesungsarchiv":
                # Ohne Agent (backend/loesungsarchiv.py): Modellaufrufe nur mit
                # tools=[], der Ticketverlauf ist Fremdtext. Laeuft im
                # Dienst-Loop, weil der Provider-Client daran haengt.
                # Seit 2026-12-11 EIN Auftrag fuer alle Konfigurationen, die
                # nacheinander laufen; ``konfig`` nur bei "Jetzt auswerten"
                # einer einzelnen (loesungsarchiv.auftrag_ausfuehren).
                from backend import loesungsarchiv
                erg = await loesungsarchiv.auftrag_ausfuehren(
                    job, ausloeser=ausloeser, konfig_id=konfig)
                result = str(erg.get("grund") or "")
                # Der Lauf kennt seinen Ausgang selbst (ok = keine Fehler) –
                # dieselbe Aussage wie "Letzter Lauf" im Loesungsarchiv. Ohne
                # das stuende ein Lauf mit Ticket-Fehlern hier als erfolgreich.
                if isinstance(erg.get("ok"), bool):
                    status_ok = erg["ok"]
            elif _agent_manager:
                agent = _agent_manager.get_or_create_main()
                from backend import wirkung as _wirkung
                with _wirkung.auftrag(f"Cron-Auftrag '{label}'",
                                      job.get("aussenwirkung") is True):
                    result = await agent.run_task_headless(
                        task_text, actor=self._actor_for(job))
            duration = round(time.time() - t0, 1)
            result_short = (result[:200] + "…") if len(result) > 200 else result
            print(f"[Scheduler] Job '{label}' abgeschlossen in {duration}s", flush=True)
        except asyncio.CancelledError as e:
            # Abbruch ist keine Exception (BaseException) und lief am Zweig
            # darunter vorbei: der Lauf hinterliess KEINEN Protokolleintrag,
            # das Protokoll sah aus wie "nie gelaufen" (DEV 2026-11-02, ein
            # Dienst-Neustart mitten im Loesungsarchiv). Jetzt wird
            # protokolliert und dann WEITERGEWORFEN – ein verschluckter Abbruch
            # haelt den Dienst beim Beenden fest. Ein Lauf darf in den args einen
            # genaueren Grund mitgeben (Fortschritt).
            detail = str(e.args[0]) if e.args and e.args[0] else ""
            result = detail or (
                f"Fehler: abgebrochen nach {round(time.time() - t0, 1)} s "
                "(Dienst beendet oder Auftrag gestoppt) – der Lauf ist nicht "
                "zu Ende gekommen.")
            print(f"[Scheduler] Job '{label}' abgebrochen", flush=True)
            self._abbruch_protokollieren(job, t0, result, ausloeser, von)
            raise
        except Exception as e:
            result = f"Fehler: {e}"
            duration = round(time.time() - t0, 1)
            print(f"[Scheduler] Job '{label}' Fehler: {e}", flush=True)

        # Ergebnis speichern
        job["last_run"] = int(time.time())
        job["last_result"] = result[:500] if result else ""
        self._save()

        # Protokoll: EIN Eintrag je Lauf (Vorgabe 2026-09-28). last_result
        # oben kennt nur den LETZTEN Lauf – der naechste ueberschreibt ihn.
        # ⚠ Wirft nie (cron_log.eintragen) – und steht VOR dem Loeschen eines
        # Einmal-Jobs, damit auch dessen einziger Lauf nachweisbar bleibt.
        try:
            from backend import cron_log
            cron_log.eintragen(job, t0, time.time(), result or "",
                               ausloeser=ausloeser, von=von, ok=status_ok)
        except Exception as _le:  # noqa: BLE001
            print(f"[Scheduler] Protokoll nicht geschrieben: {_le}", flush=True)

        # Einmalige Jobs nach Ausführung automatisch löschen
        if job.get("once"):
            try:
                self.delete_job(job_id)
                print(f"[Scheduler] Einmaliger Job '{label}' gelöscht.", flush=True)
            except Exception as _de:
                print(f"[Scheduler] Fehler beim Löschen von Einmal-Job: {_de}", flush=True)

        # Broadcast: Job fertig
        if _broadcast_fn:
            await _broadcast_fn({
                "type": "cron_event",
                "event": "finished",
                "job_id": job_id,
                "label": label,
                "result": job["last_result"],
            }, besitzer=(job.get("owner") or ""))

        return result

    def _abbruch_protokollieren(self, job: dict, t0: float, result: str,
                                ausloeser: str, von: str) -> None:
        """Abgebrochenen Lauf festhalten. Wirft NIE – es laeuft mitten im
        Beenden des Dienstes, und ein Fehler hier darf den Abbruch nicht
        ersetzen. Kein Broadcast (es wird nicht mehr abgewartet) und kein
        Loeschen eines Einmal-Jobs: der ist nicht gelaufen, nur angefangen."""
        try:
            job["last_run"] = int(time.time())
            job["last_result"] = result[:500]
            self._save()
        except Exception as _se:  # noqa: BLE001
            print(f"[Scheduler] Abbruch nicht gespeichert: {_se}", flush=True)
        try:
            from backend import cron_log
            cron_log.eintragen(job, t0, time.time(), result,
                               ausloeser=ausloeser, von=von)
        except Exception as _le:  # noqa: BLE001
            print(f"[Scheduler] Abbruch nicht protokolliert: {_le}", flush=True)

    def _actor_for(self, job: dict) -> dict:
        """Auftraggeber-Bindung eines Jobs in die Form für run_task_headless.

        Ein Job ohne Besitzer (Altbestand vor 2026-07-28) läuft UNPRIVILEGIERT –
        fail-closed. Sein Besitzer ist nicht rekonstruierbar, und die Alternative
        wäre genau die Lücke: bis 2026-07-28 erbte so ein Job die Rechte des
        zuletzt aktiven Chat-Nutzers, bei leerem Wert also Root über den Broker.
        Ein Admin kann ihn über claim_job() übernehmen.
        """
        owner = (job.get("owner") or "").strip()
        return {
            "user": owner or _LEGACY_ACTOR,
            "privileged": bool(job.get("owner_privileged")) and bool(owner),
            "internet": True,
            "sap": False,
        }

    def _validate_cron(self, cron_expr: str):
        """Wirft ValueError wenn Cron-Ausdruck ungültig."""
        try:
            CronTrigger.from_crontab(cron_expr)
        except Exception as e:
            raise ValueError(f"Ungültiger Cron-Ausdruck '{cron_expr}': {e}")

    def _schreibbar(self):
        """Vor jeder AENDERUNG: nur auf einem wirklich geladenen Bestand.

        ⚠ Code-Review 2026-09-28: bei einer unlesbaren ``jobs.json`` galt der
        Bestand trotzdem als geladen (``_jobs = []``) - der naechste
        ``add_job`` (etwa der Wissensabgleich beim Start) schrieb dann eine
        Liste mit genau EINEM Eintrag ueber die echten Auftraege. Dieselbe
        Folge wie am 2026-09-21, nur ueber den Ladefehler statt ueber die
        Reihenfolge. Hier wird LAUT abgewiesen, BEVOR ``_jobs`` oder der
        APScheduler angefasst werden - ein stiller Speicher-Verzicht liesse
        einen Auftrag im Speicher zurueck, den es auf der Platte nie gab."""
        self._ensure_loaded()
        if not self._geladen:
            raise JobsUnlesbar(
                "Die Liste der zeitgesteuerten Aufträge kann gerade nicht gelesen "
                "werden – es wird nichts verändert. Bitte den Administrator informieren.")

    def _ensure_loaded(self):
        """Den Bestand von der Platte holen, falls das noch nicht geschehen ist.

        ⚠ JEDER Zugriff auf _jobs laeuft hierueber - auch die lesenden. Der
        Grund ist der Vorfall vom 2026-09-21: ein Aufrufer VOR start() sah die
        leere Anfangsliste und hat damit den Bestand ueberschrieben. Wer das
        ueber die Reihenfolge der Startup-Hooks loesen will, loest es nur fuer
        die Hooks, die es heute gibt.
        """
        if not self._geladen:
            self._load()

    def _load(self):
        if JOBS_FILE.exists():
            try:
                jobs = json.loads(JOBS_FILE.read_text())
                if not isinstance(jobs, list) or not all(isinstance(j, dict) for j in jobs):
                    raise ValueError("unerwartete Form (keine Liste von Auftraegen)")
            except Exception as e:
                # ⚠ NICHT als geladen markieren: eine leere Liste aus einem
                # FEHLER ist kein Bestand und darf nie gespeichert werden
                # (_save verweigert, _schreibbar weist ab). Der naechste Zugriff
                # versucht es erneut - ein behobenes Rechteproblem heilt damit
                # ohne Neustart.
                grund = f"{type(e).__name__}: {e}"
                if grund != self._ladefehler:
                    print(f"[Scheduler] ⚠ {JOBS_FILE} nicht lesbar ({grund}) – "
                          f"Auftraege ruhen, Aendern ist gesperrt.", flush=True)
                    self._ladefehler = grund
                self._jobs = []
                return
            self._jobs = jobs
        else:
            self._jobs = []
        self._ladefehler = ""
        # Altbestand ohne Auftraggeber-Bindung sichtbar machen. Nicht geraten:
        # ohne Besitzer laeuft der Job unprivilegiert (siehe _actor_for), und die
        # Oberflaeche zeigt es an, damit ein Admin ihn bewusst uebernehmen kann.
        _legacy = 0
        for job in self._jobs:
            if "owner" not in job:
                job["owner"] = ""
                job["owner_privileged"] = False
                job["created_via"] = job.get("created_via") or "legacy"
                _legacy += 1
        if _legacy:
            print(f"[Scheduler] {_legacy} Job(s) ohne Auftraggeber – laufen "
                  f"unprivilegiert bis ein Admin sie uebernimmt "
                  f"(Einstellungen -> Cron -> Übernehmen)", flush=True)
        # BSI H8/H9-Rest (2026-10-11): Bestand behaelt sein Verhalten. Ein
        # Auftrag ohne das Feld stammt aus der Zeit, in der das Anlegen selbst
        # als Zustimmung galt (Betreiberentscheid 04.10.) – er bekommt die
        # Freigabe EINMALIG ausdruecklich festgeschrieben; neue starten ohne.
        _alt = [j for j in self._jobs if "aussenwirkung" not in j]
        for job in _alt:
            job["aussenwirkung"] = True
        # Erst ab hier ist _jobs der Bestand der Platte - vorher ist es die
        # leere Anfangsliste, und die darf nie gespeichert werden.
        self._geladen = True
        if _alt:
            print(f"[Scheduler] {len(_alt)} bestehende(r) Auftrag/Auftraege: Freigabe "
                  f"'Darf nach außen wirken' festgeschrieben (Bestand, BSI H9)", flush=True)
            self._save()

    def _save(self):
        """Den Bestand schreiben - aber NIE einen, der nie gelesen wurde.

        ⚠ FAIL-CLOSED, und die Richtung ist eine Abwaegung: eine nicht
        gespeicherte Aenderung ist nach dem naechsten Neustart weg (aergerlich),
        eine gespeicherte LEERE Liste loescht fremde Auftraege (teuer, und am
        2026-09-21 auf ECHT wirklich passiert). Im Normalbetrieb ist dieser
        Zweig unerreichbar, weil jeder CRUD-Weg vorher _ensure_loaded() ruft -
        er faengt den NAECHSTEN Pfad ab, der _jobs direkt anfasst.
        Still ist er nicht: ein uebergangener Schreibvorgang gehoert ins
        Journal, sonst sucht niemand nach der fehlenden Aenderung.
        """
        if not self._geladen:
            print("[Scheduler] ⚠ Speichern uebersprungen: der Bestand wurde nie "
                  "geladen. Das haette bestehende Auftraege geloescht.",
                  flush=True)
            return
        _atomar.schreiben(JOBS_FILE, self._jobs)  # atomar (Code-Review 2026-10-18)


# Singleton
cron_manager = CronManager()
