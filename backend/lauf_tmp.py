"""Privates ``/tmp`` pro Agent-Lauf – eine Stelle fuer Verzeichnis, Bindung, Aufloesung.

WARUM ES DAS GIBT
-----------------
Alle Domain-Benutzer fuehren Shell-Befehle als EIN OS-Benutzer aus
(``jarvis_sandbox``). Die Trennung Dienst <-> Sandbox ist intakt
(``data/documents`` und ``data/chats`` sind 0750), die Trennung Benutzer <->
Benutzer in ``/tmp`` gab es aber NICHT: ``/tmp`` ist 1777, eine Anhang-
Arbeitskopie entsteht 0644, und weil alle Laeufe dieselbe uid haben, konnte
jeder Lauf die Dateien jedes anderen lesen (auf DEV nachgestellt: ``cat`` auf
eine fremde Arbeitskopie liefert den Inhalt, ``ls /tmp`` listete 110 Eintraege).

**Dateirechte sind fuer dieses Problem die falsche Ebene** (gemessen): ein
Unterverzeichnis mit 0700 hilft nicht, weil der zweite Lauf dieselbe uid hat.
Ein OS-Benutzer je Person ist ausdruecklich verworfen – er loest es auch nicht,
``/tmp`` bliebe gemeinsam. Die Loesung ist ein MOUNT-NAMESPACE je Lauf.

DER KERN: EIN ARBEITSVERZEICHNIS JE BENUTZER WIRD AUF ``/tmp`` GEMOUNTET
------------------------------------------------------------------------
Der eigentliche Aufwand liegt nicht in der Isolation, sondern in den
UEBERGABEN – der Agent arbeitet strukturell in ``/tmp`` (Skripte, Ergebnis-
dateien, ``plt.savefig``), und der System-Prompt sagt ihm das an sieben
Stellen. Ein blosses ``--tmpfs /tmp`` wuerde jedes Ergebnis beim Prozessende
vernichten und den Download-Chip ausfallen lassen.

Deshalb: ``bwrap --bind <arbeitsverzeichnis> /tmp``. Innerhalb des Laufs IST
``/tmp`` das Arbeitsverzeichnis DIESES BENUTZERS.

* Der MODELL-Pfad bleibt ``/tmp/ergebnis.xlsx`` – kein Prompt muss sich aendern.
* Auf dem HOST liegt die Datei in ``/tmp/jarvis-arbeit/<kennung>/`` und ist
  damit fuer das Backend erreichbar (``_deliver_docs``).
* Fremde ``/tmp``-Inhalte sind im Lauf NICHT VORHANDEN – nicht "nicht lesbar",
  sondern nicht existent. Das ist der Unterschied zu jeder Rechte-Loesung.

**WARUM JE BENUTZER UND NICHT JE LAUF** (Vorgabe des Nutzers, 2026-08-23, nach
einer ersten Fassung mit einem Verzeichnis je Lauf): die Trennung, die FEHLTE,
war Benutzer gegen Benutzer. Zwei Laeufe DERSELBEN Person voreinander zu
verbergen loest kein Sicherheitsproblem, kostet aber etwas, das vorher ging –
ein Zwischenprodukt, das der Agent nicht als Ergebnis nennt, waere nach dem Lauf
weg, und "und jetzt filtere Spalte C" liefe in ``No such file or directory``.
Genau diese Fehlerklasse hat am 2026-08-12 einen Vorfall ausgeloest (Anhang in
der Folgefrage). Je Benutzer bleibt die Weiterarbeit erhalten UND die Grenze
gewahrt.

Der Preis ist ehrlich zu benennen: das Aufraeumen ist damit nicht mehr
deterministisch ("Lauf zu Ende, Verzeichnis weg"), sondern haengt an einer Frist
(``attachments.cleanup_arbeit`` bzw. dieselbe Broker-Op). Und ein Lauf kann
Dateien eines FRUEHEREN Laufs derselben Person sehen – so wie vor diesem Umbau
auch.

ANHAENGE GEHEN DEN ANDEREN WEG: HOST-PFAD = MODELL-PFAD
-------------------------------------------------------
Eine Arbeitskopie muss zwei Welten bedienen: die Shell IM Namespace und die
BACKEND-Werkzeuge (``xlsx_inspect``, ``pdf_formular_extrakt``, ``create_chart``,
``filesystem``), die im Dienstprozess laufen und den Pfad so oeffnen, wie das
Modell ihn nennt. Ein uebersetzter Pfad waere dort tot.

Deshalb liegen Anhaenge in ``/tmp/jarvis-anhaenge/<kennung>/`` und werden mit
``--ro-bind`` auf DENSELBEN Pfad in den Lauf gehaengt: eine Bindung je Lauf,
unabhaengig von der Anzahl der Dateien, und beide Welten sehen denselben Pfad.
Zwei Nebenwirkungen, beide gewollt:

* ``authorize_fs`` kann die Zugehoerigkeit am VERZEICHNIS pruefen und damit den
  Backend-Weg schliessen (vorher konnte ein Domain-Benutzer die Arbeitskopie
  eines anderen ueber ``office_read``/``xlsx_read_range`` oeffnen, sobald er den
  Namen kannte – und ``filesystem list /tmp`` nannte ihm die Namen).
* ``--ro-bind`` macht die Eingabedatei im Lauf unveraenderlich; der Agent kann
  den Upload des Benutzers nicht mehr beschaedigen.

FAIL-CLOSED SEIT BSI H10 (2026-10-05)
------------------------------------
Bis zum 2026-10-05 galt hier fail-OPEN: ohne ``bwrap`` lief ein Befehl im
gemeinsamen ``/tmp`` weiter. Der BSI-Abgleich verlangt "Abbruch statt
Weiterlaufen ohne Isolation", und der Betreiber hat so entschieden: fehlt die
Isolation, bekommt ein Domain-Benutzer KEINE Shell, sondern eine Meldung mit
dem Grund (``backend/sandbox_grenzen.py::bereit``, Broker-Op ``sandbox_lauf``).
Die Funktionen hier bleiben dabei ausdrucksgleich: ``lauf_scope`` oeffnet ohne
``bwrap`` weiter keinen Lauf – und GENAU DAS ist jetzt das Signal fuer den
Dispatch, den Befehl abzuweisen. ``start_jarvis_root.sh`` installiert das
Paket bei Bedarf nach, ``bericht()`` meldet den Zustand.

``JARVIS_LAUF_ISOLATION=0`` schaltet die Isolation weiter ab – und damit die
Shell fuer Domain-Benutzer.

WAS DAS NICHT LOEST
-------------------
Privilegierte Laeufe (lokaler ``jarvis``, Systemlaeufe) bekommen KEIN eigenes
Arbeitsverzeichnis: sie laufen als Dienstbenutzer, haben ohnehin Root-Wege und
brauchen das echte ``/tmp`` (Screenshot-Werkzeug, Chrome-Profil, Desktop).
Isolation zwischen Administratoren ist kein Ziel dieses Moduls. Ebenso nicht:
zwei gleichzeitige Laeufe derselben Person teilen ihr Arbeitsverzeichnis und
koennen sich gegenseitig eine Datei ueberschreiben – das war vorher genauso.
"""

from __future__ import annotations

import contextlib
import contextvars
import hashlib
import os
import re
import shlex
import shutil
import stat
import subprocess
import threading
import time
import uuid
from pathlib import Path

from backend import pfad_sicher as _pfad_sicher

# Im Root-Broker zeigt __file__ auf dessen root-eigene Code-Kopie – die
# Verwaltungswurzel, die hier ausgeschlossen wird, ist aber der PROJEKTBAUM.
PROJECT_ROOT = Path(os.environ.get("JARVIS_PROJECT_ROOT")
                    or Path(__file__).resolve().parent.parent)

# Alles liegt unter /tmp: es ist auf beiden Servern ein tmpfs (schnell, wird
# beim Reboot geleert) und der einzige Ort, den der Sandbox-Benutzer sicher
# beschreiben darf. Eigene Wurzeln, damit `filesystem list /tmp` im Lauf nicht
# ploetzlich Verwaltungsverzeichnisse zeigt.
TMP_ECHT = Path("/tmp")
ARBEIT_ROOT = TMP_ECHT / "jarvis-arbeit"

# Modus der Arbeitsverzeichnisse: 0770 PLUS setgid (Vorfall 2026-09-03, ECHT).
#
# IN DIESEM VERZEICHNIS SCHREIBEN ZWEI IDENTITAETEN: die Shell als
# ``jarvis_sandbox*``, die Backend-Werkzeuge (filesystem, office, xlsx_*,
# create_chart) als Dienstbenutzer. Mit umask 022 entstehen dabei 0644-Dateien –
# und eine vorhandene Datei zu UEBERSCHREIBEN verlangt Schreibrecht auf der
# DATEI, nicht auf dem Verzeichnis. Ergebnis: keine Seite konnte die Datei der
# anderen ersetzen. Gemeldet als "Zugriff verweigert:
# /tmp/jarvis-arbeit/<kennung>/firewall_chart.py" – eine Meldung, die wie eine
# Sicherheitsentscheidung aussieht und ein simpler EACCES ist. Weil das
# Verzeichnis am BENUTZER haengt und Stunden ueberlebt, blockiert auch das
# Zwischenprodukt von vorhin.
#
# ``setgid`` gibt jeder neu erzeugten Datei die Gruppe des Verzeichnisses
# (= Dienstgruppe) statt der Primaergruppe des Erzeugers. Zusammen mit
# ``umask 002`` in der Sandbox (siehe ``sandbox_befehl``) ist eine Datei der
# Shell damit fuer das Backend beschreibbar. Es vererbt sich auch auf
# Unterverzeichnisse, die der Lauf selbst anlegt (``mkdir /tmp/zwischen``, der
# matplotlib-Cache) – die gehoerten vorher dem Sandbox-Benutzer mit dessen
# eigener Gruppe, und das Aufraeumen durch den Dienst scheiterte daran STILL.
ARBEIT_MODUS = 0o2770

# Die GEGENRICHTUNG braucht mehr, und das ist eine gemessene Einschraenkung, kein
# Versehen: die Sandbox-Konten sind ausschliesslich in ihrer EIGENEN Gruppe
# (nachgemessen ``uid=996(jarvis_sandbox_noinet) Gruppen=986(...)``) – und das
# muss so bleiben, sonst kaemen sie ueber die Dienstgruppe an ``data/documents``,
# ``data/chats`` und ``data/logs``. Eine Datei des Dienstes ist fuer die Shell
# also nur ueber das "other"-Bit erreichbar. Deshalb 0666 fuer Dateien, die das
# Backend IM Arbeitsverzeichnis anlegt.
#
# Das ist keine Weltfreigabe: das Verzeichnis selbst ist 0770 – wer nicht der
# Sandbox-Benutzer ist und nicht in der Dienstgruppe, kann den Pfad nicht einmal
# aufloesen (Positivkontrolle im Waechter). Dieselbe Argumentation wie bei den
# Anhang-Arbeitskopien (Verzeichnis-Gate statt Dateirechte).
LAUF_DATEI_MODUS = 0o666
ANH_ROOT = TMP_ECHT / "jarvis-anhaenge"
# Sperre zwischen "Verzeichnis anlegen/auffrischen" und "leeres Verzeichnis
# abraeumen" (``attachments._leere_kennungen_entfernen``). Beide laufen im
# Backend-Prozess – ein Thread-Lock genuegt.
ANH_VERZ_SPERRE = threading.Lock()

# Ziel des matplotlib-Caches IM Lauf. Er liegt jetzt einfach IM Arbeits-
# verzeichnis – das ist je Benutzer und ueberlebt den Lauf, also braucht es
# weder eine eigene Wurzel noch eine Bindung. Wichtig ist nur, dass der Cache
# nicht je LAUF entsteht: der Schriftarten-Index kostet beim ersten Aufbau
# Sekunden, pro Shell-Befehl waere das ein Rueckschritt.
MPL_ZIEL = "/tmp/.mplcache"

BWRAP = "/usr/bin/bwrap"
SETPRIV = "/usr/bin/setpriv"

# Benutzer-Kennung: 8 Hex. Wird zum Verzeichnisnamen und ueber den Broker
# uebergeben – deshalb ein hartes Muster und keine Freitext-Uebernahme.
_KENNUNG_RE = re.compile(r"^[0-9a-f]{8}$")
# Zielpfad einer ro-Bindung: genau eine Datei/ein Verzeichnis unter /tmp.
_BIND_RE = re.compile(r"^/tmp/[A-Za-z0-9._\-/]{1,160}$")


def _log(msg: str) -> None:
    print(f"[LAUF-TMP] {msg}", flush=True)


# ── Zustand des Laufs ────────────────────────────────────────────────────────

class Lauf:
    """Der laufende Auftrag: Auftraggeber, Kennung, Arbeitsverzeichnis.

    Es gibt bewusst KEINE Lauf-Kennung mehr. Das Verzeichnis gehoert dem
    BENUTZER und wird von allen seinen Laeufen geteilt; eine Kennung je Lauf
    haette nur den Anschein einer Trennung erzeugt, die es nicht mehr gibt.
    """

    __slots__ = ("verzeichnis", "benutzer", "kennung")

    def __init__(self, verzeichnis: Path, benutzer: str, kennung: str):
        self.verzeichnis = verzeichnis
        self.benutzer = benutzer
        self.kennung = kennung


# ContextVar und NICHT ein Objekt-Attribut – genau wie bei der Actor-Bindung:
# der Hauptagent ist GETEILT, ein Cron-Lauf und ein Chat-Auftrag koennen
# gleichzeitig auf demselben Objekt liegen. Ein Attribut wuerde das
# Lauf-Verzeichnis des jeweils anderen Laufs mitregieren – und damit dessen
# Dateien sichtbar machen.
_lauf_cv: contextvars.ContextVar = contextvars.ContextVar("jarvis_lauf_tmp", default=None)


def aktueller_lauf():
    """Der Lauf dieses asyncio.Task – oder None (privilegiert / Isolation aus)."""
    return _lauf_cv.get()


def verzeichnis() -> Path | None:
    """Host-Verzeichnis des laufenden Auftrags – oder None."""
    lauf = _lauf_cv.get()
    return lauf.verzeichnis if lauf else None


def benutzer_kennung(benutzer: str) -> str:
    """Stabile, kurze Kennung eines Benutzers fuer Verzeichnisnamen.

    Aus dem NORMALISIERTEN Namen abgeleitet (klein, ohne Domaenen-Praefix und
    UPN-Suffix) – sonst haette dieselbe Person je Anmeldeform ein eigenes
    Anhang-Verzeichnis und wuerde ihre eigenen Dateien nicht mehr finden.
    Das ist dieselbe Lehre wie bei der Sperrliste und dem Cron-Filter.
    """
    norm = _norm_user(benutzer)
    if not norm:
        return ""
    return hashlib.sha256(norm.encode("utf-8", "replace")).hexdigest()[:8]


def _norm_user(benutzer: str) -> str:
    """Klein, ohne ``domaene\\`` und ohne ``@upn`` – wie in conv_log.norm_user."""
    s = (benutzer or "").strip().lower()
    if not s:
        return ""
    # Kanal-Kennungen bleiben ganz – auch kein Schnitt am Backslash, sonst
    # waere ``api:x\\alice`` die Ablage von ``alice`` (Mythos P5, 2026-12-07).
    if s.startswith(("wa:", "tg:", "api:")):
        return s
    if "\\" in s:
        s = s.rsplit("\\", 1)[-1]
    if "@" in s:
        s = s.split("@", 1)[0]
    return s


# ── Verfuegbarkeit der Isolation ─────────────────────────────────────────────

_verf_cache: dict = {}
_VERF_TTL = 300.0


def isolation_gewuenscht() -> bool:
    """Schalter. Vorgabe AN; ``JARVIS_LAUF_ISOLATION=0`` schaltet ab."""
    return (os.environ.get("JARVIS_LAUF_ISOLATION", "1").strip().lower()
            not in ("0", "false", "aus", "no"))


def bwrap_verfuegbar(als_benutzer: str = "") -> bool:
    """Prueft mit GENAU DEM AUFRUF, den ``sandbox_befehl()`` spaeter baut.

    Die Lehre stammt aus dem MCP-Client: eine erste Fassung pruefte dort nur mit
    ``--ro-bind /usr /usr`` und meldete auf einem gesunden System ``False``,
    weil schon ``/bin/true`` an der fehlenden libc scheiterte. Und weil der
    Befehl spaeter als SANDBOX-Benutzer laeuft (nicht als root), wird auch der
    ``runuser``-Umweg mitgeprueft – sonst misst man die Rechte des Pruefers.
    """
    if not isolation_gewuenscht():
        return False
    schluessel = als_benutzer or "-"
    treffer = _verf_cache.get(schluessel)
    # Ein ERFOLG wird dauerhaft gemerkt (der Aufruf steht auf jedem Lauf-Start,
    # ein Unterprozess je Lauf waere Verschwendung); ein Fehlschlag nur auf
    # Frist, damit ein nachinstalliertes Paket ohne Dienst-Neustart greift.
    if treffer and (treffer[1] or (time.time() - treffer[0]) < _VERF_TTL):
        return bool(treffer[1])
    ok = False
    try:
        if os.path.exists(BWRAP):
            _wurzel_sicherstellen(ARBEIT_ROOT, 0o755)
            probe = ARBEIT_ROOT / ("probe_" + uuid.uuid4().hex[:8])
            probe.mkdir(parents=True, exist_ok=True)
            try:
                # Alle Argumente NAMENTLICH: eine Signaturaenderung hat hier
                # schon einmal ein Positionsargument auf `_pruefen` geschoben –
                # die Pruefung schlug dann mit TypeError fehl, die Isolation war
                # STILL AUS (fail-open), und kein Unit-Test sah es, weil sie
                # genau diese Funktion durch einen festen Wert ersetzen.
                befehl = sandbox_befehl(als_benutzer, "test -d /tmp && echo JA",
                                        lauf_dir=probe, ro_binds=(), _pruefen=True)
                res = subprocess.run(["/bin/bash", "-c", befehl], capture_output=True,
                                     text=True, timeout=20)
                ok = "JA" in (res.stdout or "")
                if not ok:
                    _log("Isolationspruefung fehlgeschlagen: "
                         f"rc={res.returncode} {(res.stderr or '').strip()[:200]}")
            finally:
                shutil.rmtree(probe, ignore_errors=True)
        else:
            _log("bwrap ist nicht installiert – Laeufe teilen /tmp wie bisher "
                 "(Abhilfe: apt-get install -y bubblewrap)")
    except Exception as e:  # noqa: BLE001
        _log(f"Isolationspruefung nicht moeglich: {e}")
        ok = False
    _verf_cache[schluessel] = (time.time(), ok)
    return ok


# ── Wirkt die Isolation auch auf der AUSFUEHRENDEN Seite? ────────────────────
# ``bwrap_verfuegbar()`` misst den EIGENEN Prozess. Im getrennten Betrieb fuehrt
# die Shell-Befehle aber der Root-Broker aus – ein EIGENER Prozess mit einer
# EIGENEN Kopie von ``backend/broker/*``, der nur beim Dienst-Neustart neu
# geladen wird. Laeuft er noch mit einer Fassung von VOR diesem Umbau, nimmt er
# die Argumente ``arbeit``/``ro_binds`` klaglos an, ignoriert sie und schreibt
# ins gemeinsame ``/tmp`` – waehrend das Backend weiter uebersetzt und die
# Ergebnisdatei im Lauf-Verzeichnis sucht, wo nie etwas angekommen ist.
#
# VORFALL 2026-08-24 auf ECHT: der Broker lief seit sechs Tagen, das Backend
# hatte den Umbau in der Nacht bekommen. Ein Shell-Skript schrieb
# ``/tmp/kontrakte_….xlsx`` (echtes /tmp), der Liefer-Marker zeigte auf
# ``/tmp/jarvis-arbeit/<kennung>/kontrakte_….xlsx`` – nicht vorhanden, also kein
# Download-Chip. Die Antwort im Chat lautete trotzdem „nutze diesen Link:" und
# endete im Nichts. Vier Laeufe, zwei fertige Auswertungen unerreichbar.
#
# **Die Lehre ist die Asymmetrie, nicht der alte Prozess:** wer eine Isolation
# fail-OPEN baut, muss den Rueckfall auf BEIDEN Seiten gleich beantworten. Fiel
# nur eine Haelfte zurueck, war die Isolation halb aktiv – und das ist schlimmer
# als gar keine, weil die Pfade beider Welten auseinanderlaufen.
_ausf_isoliert = None          # None = noch nichts gemessen


def melde_ausfuehrung(isoliert: bool) -> None:
    """Die ausfuehrende Seite hat gemeldet, ob sie den Lauf isoliert hat.

    Aufgerufen aus ``tools/shell.py`` mit dem Feld ``isolation`` der
    Broker-Antwort. **Ein FEHLENDES Feld ist die Aussage "nein"** – genau so
    verhaelt sich eine Fassung, die den Umbau nicht kennt; auf ein neues Feld zu
    warten waere die Pruefung, die den Vorfall nicht gefunden haette.
    """
    global _ausf_isoliert
    vorher = _ausf_isoliert
    _ausf_isoliert = bool(isoliert)
    if vorher is not _ausf_isoliert:
        if _ausf_isoliert:
            _log("Lauf-Isolation wirkt auch beim Ausfuehrenden (Broker) – "
                 "private /tmp-Verzeichnisse aktiv")
        else:
            _log("Lauf-Isolation wirkt beim Ausfuehrenden NICHT – Laeufe teilen "
                 "/tmp wie vor dem Umbau. Pfad-Uebersetzung deshalb AUS "
                 "(sonst suchen Auslieferung und Werkzeuge an einer Stelle, an "
                 "der nichts liegt). Abhilfe: jarvis-broker.service neu starten, "
                 "damit er die aktuelle Fassung von backend/broker/ laedt.")


def ausfuehrung_unwirksam() -> bool:
    """True, wenn GEMESSEN wurde, dass die Ausfuehrung nicht isoliert.

    ``None`` (nichts gemessen) ist bewusst NICHT unwirksam: der erste Befehl
    eines Laufs muss die Klammer bekommen, sonst waere die Isolation nach jedem
    Dienststart einmal aus. Der Preis ist genau EIN Befehl, dessen Ergebnis im
    gemeinsamen /tmp landet – und weil die Meldung vor der Auslieferung
    eintrifft, findet der Chip die Datei trotzdem.
    """
    return _ausf_isoliert is False


def bericht() -> dict:
    """Zustand fuer Journal und Statusanzeige – der Ausfall soll sichtbar sein."""
    gewuenscht = isolation_gewuenscht()
    return {
        "gewuenscht": gewuenscht,
        "bwrap": os.path.exists(BWRAP),
        "aktiv": gewuenscht and os.path.exists(BWRAP),
        "arbeit_root": str(ARBEIT_ROOT),
        "anhang_root": str(ANH_ROOT),
        "ausfuehrung_isoliert": _ausf_isoliert,
    }


# ── Verzeichnisse anlegen (root-Seite: Broker bzw. Alt-Betrieb) ──────────────

def _dienst_ids() -> tuple[int, int]:
    """(uid, gid) des Dienstbenutzers – abgeleitet vom Projektverzeichnis bzw.,
    wenn das root gehoert, von dessen ``data``.

    Der Broker laeuft als root und darf die Wurzeln NICHT root:root anlegen,
    sonst kann das unprivilegierte Backend darin kein Lauf-Verzeichnis erzeugen
    (und legt eines an, sobald ein Werkzeug vor dem ersten Shell-Befehl nach
    /tmp schreibt). Der Eigentuemer von ``/opt/jarvis`` ist die verlaessliche
    Quelle – dieselbe Annahme, auf der `start_jarvis_root.sh` Schritt 6b beruht.

    ⚠ AUSNAHME CODE-SCHUTZ (Haertung D3): dort gehoert ``/opt/jarvis`` root, und
    diese Funktion lieferte 0:0. Auf DEV am 2026-12-03 gemessen: der Broker gab
    ``/tmp/jarvis-arbeit`` root, der Dienst konnte kein Lauf-Verzeichnis mehr
    anlegen – kein Domain-Benutzer bekam noch einen isolierten Shell-Lauf.
    ``data`` gehoert in beiden Betriebsarten dem Dienst; vertauschen kann er es
    in einem root-eigenen Ordner nicht.
    """
    projekt = _eigner(PROJECT_ROOT)
    if projekt and projekt[0] != 0:
        return projekt
    return _eigner(PROJECT_ROOT / "data") or projekt or (os.getuid(), os.getgid())


def _eigner(ordner) -> tuple[int, int] | None:
    """(uid, gid) eines echten Verzeichnisses; None bei Verweis oder Fehler."""
    try:
        st = os.lstat(ordner)
    except OSError:
        return None
    return (st.st_uid, st.st_gid) if stat.S_ISDIR(st.st_mode) else None


def _verzeichnis_fd(pfad, anlegen_modus: int | None = None) -> int:
    """Deskriptor auf das Verzeichnis ``pfad`` – OHNE an irgendeiner Stelle einem
    Symlink zu folgen. Fehlende Teile legt es mit ``anlegen_modus`` an (None =
    nichts anlegen). Der Aufrufer schliesst den Deskriptor.

    ⚠ Warum (Code-Review 2026-10-07): die ROOT-Seite (Broker-Op ``sandbox_lauf``,
    automatisch erlaubt) rief ``mkdir(exist_ok)``/``chown``/``chmod`` ueber
    PFADE auf. ``ARBEIT_ROOT`` gehoert dem Dienstbenutzer und ist nicht sticky –
    ``fs.protected_symlinks`` greift dort nicht. Ein Symlink
    ``/tmp/jarvis-arbeit/<kennung> -> /etc`` gab ``/etc`` damit Modus 2770 und
    die Dienstgruppe: ein Weg vom Dienstbenutzer zu root. Jetzt wird Teil fuer
    Teil mit ``O_NOFOLLOW`` geoeffnet und am DESKRIPTOR geaendert; ein Symlink
    ist ein Fehler (ELOOP/ENOTDIR), kein Umweg."""
    pfad = Path(pfad)
    if not pfad.is_absolute():
        raise ValueError(f"kein absoluter Pfad: {pfad}")
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for teil in pfad.parts[1:]:
            if teil in (".", "..") or "/" in teil:
                raise ValueError(f"unzulässiger Pfadteil: {teil!r}")
            if anlegen_modus is not None:
                try:
                    os.mkdir(teil, anlegen_modus, dir_fd=fd)
                except FileExistsError:
                    pass
            neu = os.open(teil, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = neu
        return fd
    except BaseException:
        os.close(fd)
        raise


def _wurzel_sicherstellen(pfad: Path, modus: int = 0o755) -> None:
    """Legt eine Wurzel an; als root mit dem Dienstbenutzer als Eigentuemer.

    Als root ausschliesslich ueber `_verzeichnis_fd` (kein Symlink wird verfolgt)."""
    if os.geteuid() != 0:
        pfad.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(pfad, modus)
        except Exception as e:  # noqa: BLE001
            _log(f"Wurzel {pfad} nicht einstellbar: {e}")
        return
    try:
        fd = _verzeichnis_fd(pfad, modus)
        try:
            os.fchmod(fd, modus)
            uid, gid = _dienst_ids()
            os.fchown(fd, uid, gid)
        finally:
            os.close(fd)
    except Exception as e:  # noqa: BLE001
        _log(f"Wurzel {pfad} nicht einstellbar: {e}")


def wurzeln_beim_brokerstart() -> None:
    """ROOT-Seite: beide Wurzeln beim Start des Brokers dem Dienst geben.

    Eine Wurzel mit falschem Eigentuemer heilt sonst nie: der Dienst kann darin
    kein Lauf-Verzeichnis anlegen, bricht deshalb VOR dem Broker-Aufruf ab, und
    nur der Broker koennte den Eigentuemer richten (DEV 2026-12-03).
    """
    if os.geteuid() != 0:
        return
    for wurzel in (ARBEIT_ROOT, ANH_ROOT):
        _wurzel_sicherstellen(wurzel, 0o755)


def arbeit_bereitstellen(kennung: str, sandbox_user: str) -> Path | None:
    """ROOT-Seite: Arbeitsverzeichnis anlegen und Eigentuemer richtig setzen.

    Aufgerufen aus der Broker-Operation ``sandbox_exec`` (und im Alt-Betrieb
    direkt). Modus 0770 mit Eigentuemer ``jarvis_sandbox`` und Gruppe des
    DIENSTES – beide Seiten brauchen Schreibrecht:

    * der Lauf schreibt seine Ergebnisse hinein,
    * das Backend muss sie ausliefern (``_deliver_docs`` kopiert und raeumt auf)
      und ggf. vorher selbst etwas ablegen (``filesystem write /tmp/…``).

    Ein bereits vom Backend angelegtes Verzeichnis wird UEBERNOMMEN (chown), es
    ist also gleichgueltig, welche Seite zuerst kommt. Ohne diese Uebernahme
    haette die Reihenfolge entschieden, ob der Lauf schreiben darf – ein Fehler,
    der nur bei bestimmten Aufgaben auftritt und dann unerklaerlich aussieht.
    """
    if not kennung or not _KENNUNG_RE.match(kennung):
        return None
    if os.geteuid() != 0:
        return None
    import pwd
    try:
        pw = pwd.getpwnam(sandbox_user)
    except KeyError:
        _log(f"Sandbox-Benutzer fehlt: {sandbox_user}")
        return None
    if pw.pw_uid == 0:
        return None
    _wurzel_sicherstellen(ARBEIT_ROOT, 0o755)
    ziel = ARBEIT_ROOT / kennung
    try:
        # Ueber den Deskriptor, nie ueber den Pfad: ARBEIT_ROOT gehoert dem
        # Dienstbenutzer, ``<kennung>`` kann dort ein Symlink sein.
        fd = _verzeichnis_fd(ziel, 0o700)
        try:
            _, gid = _dienst_ids()
            os.fchown(fd, pw.pw_uid, gid)
            # chmod NACH chown: ein chown loescht setgid/setuid wieder.
            os.fchmod(fd, ARBEIT_MODUS)
        finally:
            os.close(fd)
        return ziel
    except Exception as e:  # noqa: BLE001
        _log(f"Arbeitsverzeichnis {ziel} nicht bereitstellbar: {e}")
        return None


# ── Lauf-Klammer ────────────────────────────────────────────────────────────

@contextlib.contextmanager
def lauf_scope(benutzer: str, privilegiert: bool):
    """Bindet einen Auftrag an das private ``/tmp`` seines Auftraggebers.

    Drei Entscheidungen stecken darin:

    * **Privilegierte Laeufe bekommen keines** (Rueckgabe None): sie laufen als
      Dienstbenutzer, brauchen das echte ``/tmp`` (Screenshots, Chrome-Profil)
      und haben ohnehin Root-Wege – Isolation zwischen Administratoren ist kein
      Ziel.
    * **Verschachtelte Klammern erben** statt neu zu binden. Ein Sub-Agent
      (``spawn_agent``, ``delegate``) ruft ``run_task`` erneut auf – mit einem
      anderen Verzeichnis saehe er die Dateien seines Eltern-Laufs nicht mehr,
      und "erzeuge die Datei, der Sub-Agent wertet sie aus" waere still kaputt.
      (Bei gleichem Benutzer waere es dasselbe Verzeichnis; die Klammer bleibt
      trotzdem verschachtelbar, weil ein Rollen-Lauf einen anderen Actor haben
      kann.)
    * **Beim Verlassen wird NICHTS geloescht.** Das Verzeichnis gehoert dem
      Benutzer, nicht dem Auftrag: eine Folgefrage soll das Zwischenprodukt noch
      finden. Abgeraeumt wird nach FRIST (``attachments.cleanup_arbeit`` bzw. die
      Broker-Op ``lauf_aufraeumen``) – wer das aendert, nimmt der Weiterarbeit
      genau die Datei weg, um die es geht.
    """
    lauf = _lauf_cv.get()
    if lauf is not None:                      # geerbt (Sub-Agent / Rolle)
        yield lauf
        return
    kennung = benutzer_kennung(benutzer)
    # ``ausfuehrung_unwirksam()`` steht NEBEN ``bwrap_verfuegbar()``, weil beide
    # dieselbe Frage aus verschiedenen Prozessen beantworten: kann der, der den
    # Befehl WIRKLICH startet, ihn isolieren? Fehlt die zweite Haelfte, ist die
    # Isolation halb aktiv (Backend uebersetzt, Ausfuehrung nicht) – und das
    # kostet Ergebnisdateien.
    if (privilegiert or not kennung or ausfuehrung_unwirksam()
            or not bwrap_verfuegbar()):
        yield None
        return
    # Sensibler Lauf (backend/sensibel.py): ein EIGENES Verzeichnis statt des
    # gemeinsamen des Benutzers – die Ausnahme von "je Benutzer, nicht je Lauf"
    # oben. Nur so laesst es sich am Laufende restlos loeschen, ohne die
    # Zwischenprodukte anderer Laeufe derselben Person mitzunehmen. Der Preis
    # (die Folgefrage findet das Zwischenprodukt nicht mehr) ist hier gewollt.
    try:
        from backend import sensibel as _sens
        _sk = _sens.arbeit_kennung()
        if _sk:
            kennung = _sk
    except Exception:  # noqa: BLE001
        pass
    neu = Lauf(ARBEIT_ROOT / kennung, benutzer, kennung)
    token = _lauf_cv.set(neu)
    try:
        yield neu
    finally:
        try:
            _lauf_cv.reset(token)
        except Exception:  # noqa: BLE001
            pass


def aufraeumen_root(kennung: str = "", alter_min: int = 0) -> list:
    """ROOT-Seite: Arbeitsverzeichnisse abraeumen – ein bestimmtes oder alte.

    Braucht root, weil der Agent im Lauf eigene Unterverzeichnisse anlegt
    (``mkdir /tmp/zwischen``, der matplotlib-Cache); die gehoeren dem
    Sandbox-Benutzer mit dessen eigener Gruppe, und das unprivilegierte Backend
    darf darin nichts loeschen – ``rmtree(ignore_errors=True)`` scheitert dann
    STILL. Auf DEV gemessen: genau daran blieben Verzeichnisse liegen.

    Ohne ``kennung`` werden alle Verzeichnisse entfernt, die seit ``alter_min``
    Minuten nicht mehr angefasst wurden. **Die Frist ist die einzige Schranke
    gegen einen laufenden Auftrag** – ein Verzeichnis, in dem gearbeitet wird,
    traegt eine frische mtime (jede angelegte oder geloeschte Datei aktualisiert
    sie), deshalb ist die Vorgabe bewusst gross.

    Die Kennung wird hart geprueft (8 Hex) und ausschliesslich unter
    ``ARBEIT_ROOT`` aufgeloest: ein Pfad aus einem Argument darf hier keine
    Loeschung an anderer Stelle ausloesen. ``lstat`` statt ``stat``, damit ein
    Symlink nicht verfolgt wird.
    """
    weg = []
    try:
        if not ARBEIT_ROOT.is_dir():
            return []
        import stat as _stat
        if kennung:
            if not _KENNUNG_RE.match(kennung):
                return []
            kandidaten = [ARBEIT_ROOT / kennung]
        else:
            grenze = time.time() - max(60, int(alter_min or 240)) * 60
            kandidaten = []
            for d in ARBEIT_ROOT.iterdir():
                try:
                    if _KENNUNG_RE.match(d.name) and d.lstat().st_mtime < grenze:
                        kandidaten.append(d)
                except OSError:
                    continue
        for d in kandidaten:
            try:
                if not _stat.S_ISDIR(d.lstat().st_mode):
                    continue
                shutil.rmtree(d, ignore_errors=True)
                if not d.exists():
                    weg.append(d.name)
            except FileNotFoundError:
                continue
            except Exception as e:  # noqa: BLE001
                _log(f"{d} nicht entfernbar: {e}")
    except Exception as e:  # noqa: BLE001
        _log(f"Aufraeumen fehlgeschlagen: {e}")
    return weg


def eigenes_verzeichnis_anlegen() -> Path | None:
    """BACKEND-Seite: legt das Arbeitsverzeichnis an, falls noch keiner es tat.

    Noetig, weil ein Werkzeug im DIENSTPROZESS (``filesystem write /tmp/x``)
    vor dem ersten Shell-Befehl schreiben kann. Der Broker uebernimmt das
    Verzeichnis danach per ``chown`` – die Reihenfolge ist damit gleichgueltig.
    """
    lauf = _lauf_cv.get()
    if not lauf:
        return None
    try:
        _wurzel_sicherstellen(ARBEIT_ROOT, 0o755)
        lauf.verzeichnis.mkdir(parents=True, exist_ok=True)
        # Modus nur setzen, wenn wir es SELBST angelegt haben. Hat der Broker das
        # Verzeichnis schon uebernommen (Eigentuemer jarvis_sandbox), scheitert
        # chmod als Dienstbenutzer mit EPERM – und die erste Fassung hat daraus
        # eine Fehlermeldung bei JEDEM weiteren Shell-Befehl gemacht, obwohl
        # alles in Ordnung war. Eine Meldung, die im Normalbetrieb erscheint,
        # entwertet das Journal.
        if lauf.verzeichnis.stat().st_uid == os.getuid():
            os.chmod(lauf.verzeichnis, ARBEIT_MODUS)
    except Exception as e:  # noqa: BLE001
        _log(f"Arbeitsverzeichnis nicht anlegbar: {e}")
        return None
    return lauf.verzeichnis


# ── Anhaenge ────────────────────────────────────────────────────────────────

def anhang_verzeichnis(benutzer: str, anlegen: bool = False) -> Path | None:
    """Verzeichnis der Arbeitskopien EINES Benutzers – oder None ohne Isolation.

    Ohne Isolation gibt es kein eigenes Verzeichnis: die Kopie liegt dann wie
    bisher direkt in ``/tmp``. Das ist wichtig fuer die Rueckfall-Ebene – der
    Modell-Pfad muss in BEIDEN Betriebsarten gueltig sein, sonst zeigt der
    Hinweis im Chat auf eine Datei, die es nicht gibt.
    """
    kennung = benutzer_kennung(benutzer)
    if not kennung or not bwrap_verfuegbar():
        return None
    # Sensibler Lauf: dieselbe eigene Kennung wie das Arbeitsverzeichnis
    # (``lauf_scope``) – der Broker bindet Anhaenge nur aus dem Verzeichnis
    # der Lauf-Kennung ein (``binds_pruefen``), mit der Benutzer-Kennung
    # waeren sie in der Shell nicht vorhanden.
    try:
        from backend import sensibel as _sens
        kennung = _sens.arbeit_kennung() or kennung
    except Exception:  # noqa: BLE001
        pass
    ziel = ANH_ROOT / kennung
    if anlegen:
        try:
            # ⚠ AUFFRISCHEN UNTER DER SPERRE (Review 2026-09-28): ein bereits
            # vorhandenes, leeres und altes Verzeichnis konnte zwischen diesem
            # `mkdir` und dem Schreiben der Kopie vom Aufraeumer per `rmdir`
            # entfernt werden – die Kopie scheiterte mit FileNotFoundError.
            # `mkdir(exist_ok)` und `chmod` aendern die mtime NICHT; erst
            # `utime` macht das Verzeichnis frisch, und die Sperre sorgt dafuer,
            # dass der Aufraeumer die alte mtime nicht schon gelesen hat.
            with ANH_VERZ_SPERRE:
                _wurzel_sicherstellen(ANH_ROOT, 0o755)
                ziel.mkdir(parents=True, exist_ok=True)
                os.chmod(ziel, 0o755)
                os.utime(ziel)
        except Exception as e:  # noqa: BLE001
            _log(f"Anhang-Verzeichnis nicht anlegbar: {e}")
            return None
    return ziel


def anhang_ziel(benutzer: str, sicherer_name: str) -> Path:
    """Wohin die Arbeitskopie gehoert. Host-Pfad = Modell-Pfad (siehe Modul-Doku).

    Der Dateiname folgt weiter GENAU ``anhang_<12 Hex>_<name>`` – daran haengt
    das Abraeumen in ``backend/attachments.py`` (vier Schranken, u.a. das exakte
    Namensmuster). Ein eigenes Praefix wuerde dort nicht getroffen und die
    Kopien blieben bis zum Reboot liegen.
    """
    name = "anhang_%s_%s" % (uuid.uuid4().hex[:12], sicherer_name)
    verz = anhang_verzeichnis(benutzer, anlegen=True)
    ziel = (verz / name) if verz else (TMP_ECHT / name)
    # Sensibler Lauf (backend/sensibel.py): die Kopie faellt am Laufende, nicht
    # erst nach JARVIS_ATTACH_TTL_MIN. Hier statt bei jedem Aufrufer – es gibt
    # drei (Chat-Anhang, Track-Ablage, Track-Referenz).
    try:
        from backend import sensibel as _sens
        _sens.datei_merken(ziel)
    except Exception:  # noqa: BLE001
        pass
    return ziel


def anhang_binds(benutzer: str) -> list:
    """Was in den Lauf gehaengt wird: EIN Verzeichnis, nicht N Dateien.

    Eine Bindung je Datei haette zwei Nachteile: die Zahl der bwrap-Argumente
    waechst mit den Anhaengen, und jede ``--ro-bind``-Bindung legt im
    Lauf-Verzeichnis eine 0-Byte-Attrappe als Einhaengepunkt ab – die dann als
    "Ergebnis" ausgeliefert werden koennte. Die Verzeichnis-Bindung zeigt
    ausserdem Dateien, die WAEHREND des Laufs dazukommen.
    """
    verz = anhang_verzeichnis(benutzer)
    if verz and verz.is_dir():
        return [str(verz)]
    return []


def ist_verwaltungswurzel(pfad) -> bool:
    """True fuer ``ANH_ROOT``/``ARBEIT_ROOT`` SELBST – nicht fuer deren Inhalt.

    ⚠ DIE WURZEL WAR AUFLISTBAR, UND DAS WAR EIN LECK (Vorfall 2026-09-15, ECHT).
    ``gehoert_anhang``/``gehoert_arbeitsbereich`` geben fuer die Wurzel ``None``
    zurueck ("die Frage stellt sich nicht") – richtig fuer die EIGENTUEMER-Frage,
    aber damit liess ``authorize_fs`` ein ``filesystem list /tmp/jarvis-anhaenge``
    durch und nannte jedem Domain-Benutzer die Kennungen ALLER anderen.

    Die Kennung ist ``sha256(benutzername)[:8]`` – mit einer Namensliste, die im
    Haus jeder hat, in Sekunden rueckrechenbar (drei von sieben beim ersten
    Versuch). Ablesbar war damit, WER WANN mit Jarvis gearbeitet hat. Der Umbau
    vom 23.08. hat die Dateinamen verborgen und dabei die PERSONEN offengelegt –
    die Enumeration war nicht geschlossen, sondern eine Ebene nach oben
    verschoben.

    Der Inhalt bleibt ueber die Eigentuemer-Schranke geregelt; hier geht es nur
    um das Verzeichnis, das die Liste TRAEGT.
    """
    try:
        rp = Path(pfad).resolve()
    except Exception:  # noqa: BLE001
        return False
    for wurzel in (ANH_ROOT, ARBEIT_ROOT):
        try:
            if rp == wurzel.resolve():
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


def gehoert_anhang(pfad, benutzer: str) -> bool | None:
    """Gehoert eine Datei unter ANH_ROOT diesem Benutzer?

    ``None`` = die Frage stellt sich nicht (Pfad liegt nicht dort). ``False``
    schliesst den BACKEND-Weg: ohne diese Pruefung konnte ein Domain-Benutzer
    die Arbeitskopie eines anderen ueber ``office_read``/``xlsx_read_range``
    oeffnen, sobald er den Namen kannte – und vor dieser Aenderung nannte
    ``filesystem list /tmp`` ihm alle Namen.

    Fail-closed: ein leerer Benutzer bekommt hier ``False``, wenn der Pfad in
    einem FREMDEN Kennungs-Verzeichnis liegt. Anders als bei
    ``may_see_document`` heisst "kein Benutzer" hier nicht "keine Schranke" –
    privilegierte Laeufe kommen ohnehin nicht in diesen Zweig, weil sie kein
    Lauf-Verzeichnis haben und ihre Anhaenge in ``/tmp`` liegen.
    """
    try:
        rp = Path(pfad).resolve()
    except Exception:  # noqa: BLE001
        return None
    root = ANH_ROOT.resolve()
    if rp == root or root not in rp.parents:
        return None
    try:
        eigen = rp.relative_to(root).parts[0]
    except Exception:  # noqa: BLE001
        return None
    if eigen == benutzer_kennung(benutzer):
        return True
    # Anhang-Verzeichnis eines sensiblen Laufs (``anhang_verzeichnis``): nur
    # innerhalb DIESES Laufs – die Kennung ist zufaellig und lebt nur dort.
    try:
        from backend import sensibel as _sens
        _sk = _sens.vorhandene_kennung()
        return bool(_sk) and eigen == _sk and bool(benutzer_kennung(benutzer))
    except Exception:  # noqa: BLE001
        return False


# ── Pfad-Aufloesung fuer Werkzeuge im Dienstprozess ─────────────────────────

def aufloesen(pfad: str) -> str:
    """Uebersetzt einen MODELL-Pfad in den HOST-Pfad dieses Laufs.

    ``/tmp/ergebnis.xlsx`` -> ``/tmp/jarvis-laeufe/<lauf>/ergebnis.xlsx``.

    Gebraucht wird das an genau einer Sorte Stelle: Werkzeuge, die im
    DIENSTPROZESS laufen und einen vom Modell genannten Pfad oeffnen
    (``filesystem``, ``create_chart(source.file)``, ``xlsx_*``,
    ``pdf_formular_extrakt``). Ohne die Uebersetzung liefe das Modell in einen
    Widerspruch: die Shell schreibt ``/tmp/x.xlsx``, das naechste Werkzeug
    findet dort nichts – und niemand kann sich erklaeren, warum.

    NICHT uebersetzt werden die Verwaltungswurzeln selbst: ``ANH_ROOT`` ist
    bereits ein Host-Pfad (Host = Modell), und ``ARBEIT_ROOT`` ist es ohnehin.
    """
    lauf = _lauf_cv.get()
    if not lauf or not pfad:
        return pfad
    # Gemessen, dass die ausfuehrende Seite NICHT isoliert (alter Broker,
    # fail-open im Broker)? Dann liegt die Datei im echten /tmp, und eine
    # Uebersetzung wuerde ins Leere zeigen – der Vorfall vom 2026-08-24.
    if ausfuehrung_unwirksam():
        return pfad
    s = str(pfad)
    if not s.startswith("/"):
        return pfad
    # ERST normieren, dann vergleichen. Verglichen wurde bis 2026-12-02 die
    # SCHREIBWEISE: ``/./tmp/x``, ``//tmp/x`` und ``/tmp/jarvis-arbeit/../x``
    # liefen an der Uebersetzung vorbei und zeigten ins ECHTE /tmp – also in
    # die Dateien aller (auf DEV gemessen).
    s = "/" + os.path.normpath(s).lstrip("/")
    if s != str(TMP_ECHT) and not s.startswith(str(TMP_ECHT) + "/"):
        return pfad
    try:
        rp = Path(s)
        # Verwaltungswurzeln unveraendert lassen (Host-Pfad = Modell-Pfad).
        for wurzel in (ANH_ROOT, ARBEIT_ROOT):
            if rp == wurzel or str(rp).startswith(str(wurzel) + "/"):
                return s
        if rp == TMP_ECHT:
            return str(lauf.verzeichnis)
        rest = rp.relative_to(TMP_ECHT)
    except Exception:  # noqa: BLE001
        return pfad
    return str(lauf.verzeichnis / rest)


def temp_verzeichnis() -> Path:
    """Wohin der DIENSTPROZESS ein Skript legt, das der Lauf ausfuehren soll.

    Mit Lauf-Isolation ist das das Lauf-Verzeichnis: der Lauf sieht es dort als
    ``/tmp/<name>``, es braucht also KEINE eigene Bindung. Ohne Isolation das
    echte ``/tmp`` wie bisher.

    Die Alternative – Datei im echten /tmp und per ``--ro-bind`` einhaengen –
    war die erste Fassung und hatte zwei Nachteile: jede Bindung legt im
    Lauf-Verzeichnis einen Einhaengepunkt an, und die Datei blieb 0600 (siehe
    ``temp_datei_freigeben``).
    """
    lauf = _lauf_cv.get()
    if lauf:
        try:
            eigenes_verzeichnis_anlegen()
            if lauf.verzeichnis.is_dir():
                return lauf.verzeichnis
        except Exception:  # noqa: BLE001
            pass
    return TMP_ECHT


def im_lauf(pfad) -> bool:
    """Liegt dieser Pfad in EINEM Arbeitsverzeichnis (egal welchem)?"""
    try:
        Path(os.path.realpath(str(pfad))).relative_to(ARBEIT_ROOT)
        return True
    except Exception:  # noqa: BLE001
        return False


def im_lauf_freigeben(pfad) -> None:
    """Macht eine vom DIENST geschriebene Datei im Arbeitsverzeichnis auch fuer
    die Shell beschreibbar (``LAUF_DATEI_MODUS``).

    Die Gegenrichtung zu ``umask 002`` + setgid: das Backend legt mit umask 022
    an, und der Sandbox-Benutzer ist in keiner gemeinsamen Gruppe – ohne diesen
    Schritt scheitert `echo x >> /tmp/daten.csv` im Lauf an einer Datei, die das
    Modell selbst kurz zuvor per `filesystem write` angelegt hat.

    **Ausserhalb der Arbeitsverzeichnisse passiert NICHTS.** Im echten ``/tmp``
    (1777) waere 0666 eine Freigabe an jeden; die Schranke ist hier das
    Verzeichnis-Gate 0770, nicht das Datei-Bit. Fail-safe in die richtige
    Richtung: was nicht sicher im Arbeitsbereich liegt, bleibt wie es ist.
    """
    try:
        if not im_lauf(pfad):
            return
        fd = _pfad_sicher.oeffnen(pfad)
    except (OSError, ValueError):
        return                      # fremde Datei ohne Leserecht, Verweis, weg
    try:
        # Am DESKRIPTOR: den Namen kann die Shell-Seite austauschen, ein
        # ``chmod`` ueber den Pfad gaebe dann eine Dienstdatei frei.
        st = os.fstat(fd)
        # NUR als Eigentuemer, und nur wenn wirklich etwas fehlt. Die Datei kann
        # der Shell-Seite gehoeren (dann ist sie durch setgid + umask 002 schon
        # richtig) – ``chmod`` auf eine fremde Datei ist EPERM, und die erste
        # Fassung machte daraus im LIVE-Lauf eine Fehlerzeile bei JEDEM
        # `filesystem write`, obwohl alles funktionierte. Dieselbe Falle wie in
        # ``eigenes_verzeichnis_anlegen`` (2026-08-23): eine Meldung, die im
        # Normalbetrieb erscheint, entwertet das Journal.
        if (st.st_mode & 0o777) == LAUF_DATEI_MODUS or st.st_uid != os.getuid():
            return
        os.fchmod(fd, LAUF_DATEI_MODUS)
    except OSError as e:
        _log(f"Datei im Lauf nicht freigebbar ({pfad}): {e}")
    finally:
        os.close(fd)


def temp_datei_freigeben(pfad: str) -> None:
    """Macht ein vom Dienst geschriebenes Skript fuer den Lauf LESBAR (0644).

    ALTFEHLER, unabhaengig von der Isolation: ``tempfile.NamedTemporaryFile``
    legt mit 0600 an. Ein Domain-Benutzer fuehrt seine Befehle aber als
    ``jarvis_sandbox`` aus – ``python3 /tmp/jarvis_x.py`` scheiterte damit
    reproduzierbar mit ``Errno 13``, und zwar seit es den Sandbox-Benutzer gibt.
    Der Parameter ``code`` von ``shell_execute`` war fuer Netzwerk-Benutzer also
    nie benutzbar; sichtbar wurde es erst bei der Abnahme dieses Umbaus.

    Kein Geheimnis: der Inhalt ist der Code, den das Modell gerade selbst
    geschrieben hat. Fremde Laeufe sehen die Datei nicht – sie liegt im
    Lauf-Verzeichnis.
    """
    try:
        # Im Arbeitsverzeichnis gleich beidseitig beschreibbar (LAUF_DATEI_MODUS),
        # sonst wie bisher 0644: im echten /tmp waere 0666 eine Weltfreigabe.
        fd = _pfad_sicher.oeffnen(pfad)
        try:
            os.fchmod(fd, LAUF_DATEI_MODUS if im_lauf(pfad) else 0o644)
        finally:
            os.close(fd)
    except OSError as e:
        _log(f"Temp-Skript nicht freigebbar ({pfad}): {e}")


# ── Eingaben im Arbeitsverzeichnis (Vorfall 2026-11-09, ECHT) ────────────────
# Ein Download-Werkzeug (``confluence_download_attachment``) legt seine Datei ins
# Arbeitsverzeichnis, damit die Shell sie unter ``/tmp/<name>`` findet. Dort
# liegen aber auch die ERGEBNISSE – und ``_deliver_docs`` erkennt einen
# ``/tmp/…pdf``-Pfad in jedem Werkzeug-Ergebnis als Ergebnisdatei, VERSCHIEBT sie
# nach data/documents und stellt einen Download-Chip ein. Gemessen auf ECHT:
# das 59-MB-Anwenderhandbuch war 0,5 s nach dem Download weg, `pdftotext` lief
# in "No such file or directory", ein zweiter Download blieb liegen (der Pfad
# stand schon in ``delivered``). Die Fehleranalyse hielt das fuer eine Race
# Condition. Es war keine: es war die Auslieferung.
#
# Am ORT ist Eingabe und Ergebnis nicht zu unterscheiden; das weiss nur, wer die
# Datei geschrieben hat. Deshalb meldet der Schreiber sie hier an.
#
# Gemerkt wird (inode, mtime_ns), nicht nur der Pfad: ueberschreibt der Lauf die
# Datei spaeter mit einem echten Ergebnis gleichen Namens, ist sie keine
# Eingabe mehr und wird wie jedes Ergebnis ausgeliefert. Prozessweit statt je
# Lauf, weil auch ausserhalb der Lauf-Klammer ausgeliefert wird (Short Tracks
# nach ``run_task_headless``); ein Dienst-Neustart vergisst die Liste – dann
# schuetzt nur noch das mtime-Fenster von ``_deliver_docs``.
_eingaben: dict = {}
_EINGABEN_DECKEL = 512
_eingaben_lock = threading.Lock()


def _datei_kennung(pfad) -> tuple[str, tuple[int, int]] | None:
    """(aufgeloester Pfad, (inode, mtime_ns)) einer regulaeren Datei – sonst None."""
    try:
        p = os.path.realpath(str(pfad))
        st = os.stat(p)
        if not stat.S_ISREG(st.st_mode):
            return None
        return p, (st.st_ino, st.st_mtime_ns)
    except OSError:
        return None


def eingabe_merken(pfad) -> None:
    """Meldet eine Datei als EINGABE an: die Auslieferung zieht sie nicht weg.

    Aufzurufen von jedem Werkzeug, das eine fremde Datei (Download, Abruf) an
    einen Ort legt, an dem auch Ergebnisse entstehen. Mit dem HOST-Pfad.
    """
    k = _datei_kennung(pfad)
    if not k:
        return
    with _eingaben_lock:
        _eingaben.pop(k[0], None)          # neu einsortieren (Reihenfolge = Alter)
        _eingaben[k[0]] = k[1]
        while len(_eingaben) > _EINGABEN_DECKEL:
            _eingaben.pop(next(iter(_eingaben)))


def ist_eingabe(pfad) -> bool:
    """True, wenn genau DIESE Fassung der Datei als Eingabe angemeldet wurde."""
    k = _datei_kennung(pfad)
    if not k:
        return False
    with _eingaben_lock:
        return _eingaben.get(k[0]) == k[1]


# ── Arbeitskopien von Anhaengen sind IMMER Eingaben (Vorfall 2026-11-23, ECHT) ─
#
# Ein Benutzer haengte ein 7z-Archiv an. Erster Schritt des Laufs: ein Werkzeug,
# dessen Ergebnis den Pfad der Arbeitskopie nannte
# (``/tmp/jarvis-anhaenge/<kennung>/anhang_<12 Hex>_<name>.7z``). Zweig (b) von
# ``_deliver_docs`` hielt ihn fuer eine Ergebnisdatei: ``/tmp`` gehoert zu den
# Arbeitswurzeln (``such_wurzeln`` nennt TMP_ECHT immer mit), die Kopie war
# Millisekunden vor Laufbeginn entstanden, also "aus diesem Lauf" – und sie wurde
# nach data/documents VERSCHOBEN. Der naechste Schritt fand ein leeres
# Verzeichnis, das Modell bat den Benutzer, die Datei erneut anzuhaengen.
#
# Die Annahme in der Regel vom 2026-11-09 ("Uploads liegen in ANH_ROOT,
# ausserhalb der Arbeitswurzeln, und sind damit nie betroffen") war falsch:
# ANH_ROOT liegt UNTER /tmp. Anders als ein Download braucht eine Arbeitskopie
# aber keine Anmeldung – hier entscheidet der ORT, und zwar endgueltig: in
# ANH_ROOT schreibt nur die Anhang-Ablage (``anhang_ziel``), nie ein Lauf (die
# Bindung dort ist ``--ro-bind``). Ortsbasiert statt ueber ``eingabe_merken``,
# weil (1) ein Dienst-Neustart das Register vergisst, die Kopie aber 240
# Minuten lebt, und (2) es DREI Erzeuger gibt (Chat-Upload, Short Tracks,
# AI-Maus) – eine Anmeldung, die einer vergisst, faellt nicht auf.
#
# Ohne Isolation liegt die Kopie direkt in /tmp (``anhang_ziel``); dort traegt
# nur das exakte Namensmuster, und nur direkt unter /tmp.
_ANHANG_NAME_RE = re.compile(r"^anhang_[0-9a-f]{12}_.+")


def ist_anhang_kopie(pfad) -> bool:
    """True, wenn ``pfad`` die Arbeitskopie eines Anhangs ist (= Eingabe).

    Gemessen am AUFGELOESTEN Pfad, damit ein Symlink im Arbeitsverzeichnis
    weder hinein- noch herausfuehrt.
    """
    try:
        p = Path(os.path.realpath(str(pfad)))
        anh = Path(os.path.realpath(str(ANH_ROOT)))
        tmp = Path(os.path.realpath(str(TMP_ECHT)))
    except (OSError, ValueError):
        return False
    if anh in p.parents:
        return True
    return p.parent == tmp and bool(_ANHANG_NAME_RE.match(p.name))


def gehoert_arbeitsbereich(pfad, benutzer: str) -> bool | None:
    """Gehoert ein Pfad unter ARBEIT_ROOT DIESEM Benutzer?

    ``None`` = Frage stellt sich nicht. ``False`` schliesst dieselbe Luecke wie
    ``gehoert_anhang`` fuer die Ergebnisdateien: der Namespace verbirgt fremde
    Arbeitsverzeichnisse nur vor der SHELL. Ein Backend-Werkzeug
    (``xlsx_read_range``, ``office_read``, ``filesystem read``) laeuft im
    Dienstprozess und koennte ``/tmp/jarvis-arbeit/<fremd>/ergebnis.xlsx`` sonst
    einfach oeffnen – und vor diesem Umbau nannte ``filesystem list /tmp`` ihm
    alle Namen.

    Geprueft wird gegen den BENUTZER, nicht gegen den laufenden Auftrag: die
    Grenze ist Benutzer gegen Benutzer, und so gilt sie auch fuer einen Aufruf
    ausserhalb eines Agentenlaufs. Fail-closed: ohne bekannten Benutzer ist
    jedes Arbeitsverzeichnis fremd.
    """
    try:
        rp = Path(pfad).resolve()
        root = ARBEIT_ROOT.resolve()
    except Exception:  # noqa: BLE001
        return None
    if rp == root or root not in rp.parents:
        return None
    eigen = benutzer_kennung(benutzer)
    if not eigen:
        return False
    try:
        teil = rp.relative_to(root).parts[0]
    except Exception:  # noqa: BLE001
        return False
    if teil == eigen:
        return True
    # Eigenes Verzeichnis eines sensiblen Laufs (``lauf_scope``): gehoert dem
    # Benutzer nur INNERHALB dieses Laufs – danach ist es ohnehin geloescht.
    lauf = _lauf_cv.get()
    return bool(lauf is not None and lauf.kennung == teil
                and _norm_user(lauf.benutzer) == _norm_user(benutzer))


def fremder_tmp_bereich(pfad, benutzer: str) -> bool:
    """Liegt der (aufgeloeste) Pfad im echten ``/tmp``, aber nicht beim Benutzer?

    ``/tmp`` ist fuer Domain-Benutzer Lese- und Schreibwurzel – gemeint ist ihr
    EIGENES. Was im echten liegt (Dateien der Administratoren, Chrome-Profil,
    Zwischenstaende des Dienstes), gehoert ihnen nicht. Deshalb gilt in einem
    isolierten Lauf eine Positivliste: eigenes Arbeitsverzeichnis und eigene
    Anhaenge. Eine Liste gesperrter Ordner waere mit dem naechsten neuen Ordner
    wieder offen.

    Ohne eigenes ``/tmp`` (Server ohne ``bwrap``) ist das echte der
    Arbeitsbereich.
    """
    try:
        rp = Path(os.path.realpath(str(pfad)))
        tmp = Path(os.path.realpath(str(TMP_ECHT)))
        if rp != tmp and tmp not in rp.parents:
            return False
        if gehoert_anhang(rp, benutzer) is True or gehoert_arbeitsbereich(rp, benutzer) is True:
            return False
        return _lauf_cv.get() is not None and not ausfuehrung_unwirksam()
    except Exception:  # noqa: BLE001
        return True                 # nicht pruefbar = nicht seins


def einhaengepunkte(lauf_dir, ziele, sandbox_user: str) -> None:
    """ROOT-Seite: Einhaengepunkte im Lauf-Verzeichnis VORBEREITEN.

    Ohne diesen Schritt legt ``bwrap`` sie selbst an – als Sandbox-Benutzer und
    mit dessen EIGENER Gruppe (auf DEV gemessen: ``drwx------
    jarvis_sandbox:jarvis_sandbox``). Danach kommt das Backend nicht mehr hinein
    und das Aufraeumen des Lauf-Verzeichnisses scheitert STILL (rmtree mit
    ignore_errors) – die Verzeichnisse blieben liegen, also genau der Zustand,
    den dieser Umbau beseitigt.

    Deshalb erzeugt sie root: Eigentuemer Sandbox-Benutzer, Gruppe des Dienstes,
    0770 – beide Seiten kommen hinein. ``ziele`` sind die ZIELPFADE im Lauf
    (Anhang-Verzeichnis), nicht die Quellen.
    """
    if not lauf_dir or os.geteuid() != 0:
        return
    import pwd
    try:
        uid = pwd.getpwnam(sandbox_user).pw_uid
    except KeyError:
        return
    _, gid = _dienst_ids()
    for ziel in list(ziele or []):
        try:
            rel = str(ziel)
            if not rel.startswith("/tmp/"):
                continue
            innen = Path(lauf_dir) / rel[len("/tmp/"):]
            # Nur Verzeichnisse: eine Datei-Bindung braucht eine Datei als
            # Einhaengepunkt, die legt bwrap selbst an (sie stoert nicht, weil
            # sie im Lauf-Verzeichnis liegt und mit ihm verschwindet).
            if Path(rel).is_file():
                continue
            # Teil fuer Teil ueber Deskriptoren: das Lauf-Verzeichnis beschreiben
            # Dienst- UND Sandbox-Benutzer, jeder Teil kann ein Symlink sein.
            teil = Path(lauf_dir)
            for stueck in innen.relative_to(lauf_dir).parts:
                teil = teil / stueck
                fd = _verzeichnis_fd(teil, 0o700)
                try:
                    os.fchown(fd, uid, gid)
                    os.fchmod(fd, ARBEIT_MODUS)
                finally:
                    os.close(fd)
        except Exception as e:  # noqa: BLE001
            _log(f"Einhaengepunkt {ziel} nicht vorbereitbar: {e}")


def such_wurzeln() -> list:
    """Verzeichnisse, in denen Ergebnisdateien dieses Laufs liegen koennen.

    Bewusst BEIDE: das Lauf-Verzeichnis und das echte ``/tmp``. Letzteres,
    weil derselbe Code auf Servern ohne ``bwrap`` laeuft und weil privilegierte
    Laeufe weiterhin direkt in ``/tmp`` arbeiten. Ein Chip, der fehlt, ist der
    schlimmere Fehler – dann hat der Benutzer gar nichts.
    """
    lauf = _lauf_cv.get()
    if lauf and lauf.verzeichnis.is_dir():
        return [lauf.verzeichnis, TMP_ECHT]
    return [TMP_ECHT]


# ── Der bwrap-Aufruf ────────────────────────────────────────────────────────

def binds_pruefen(rohe, kennung: str = "") -> list:
    """Validiert die ro-Bindungen (ROOT-Seite, vor dem Ausfuehren).

    Die Liste kommt aus dem Backend, also aus demselben Vertrauensbereich – die
    Pruefung sitzt trotzdem hier, weil der Broker die Sicherheitsgrenze ist und
    ein Pfad aus einem Werkzeug-Argument stammen KOENNTE. Verlangt wird: unter
    ``/tmp``, vorhanden, kein Symlink-Umweg nach draussen und nicht fuer Fremde
    beschreibbar (sonst koennte ein zweiter Lauf die Quelle austauschen).

    Code-Review 2026-10-18: bis dahin schloss diese
    Pruefung die Verwaltungswurzeln NICHT aus. Eine lesende Bindung von
    ANH_ROOT oder ARBEIT_ROOT haette die Arbeitskopien und -verzeichnisse
    ALLER Domain-Benutzer in einen Lauf gebracht (sie gehoeren alle demselben
    Sandbox-Konto – die Trennung haengt allein am Namespace). Jetzt: die
    Wurzeln selbst und alles unter ARBEIT_ROOT nie; unter ANH_ROOT nur das
    Verzeichnis der uebergebenen ``kennung`` (des Laufs).
    """
    ok = []
    anh, arb = str(ANH_ROOT), str(ARBEIT_ROOT)
    eigen = (anh + "/" + kennung) if _KENNUNG_RE.fullmatch(kennung or "") else None
    for eintrag in (rohe or []):
        try:
            p = Path(str(eintrag))
            if not str(p).startswith("/tmp/") or not _BIND_RE.match(str(p)):
                continue
            rp = p.resolve()
            if not str(rp).startswith("/tmp/") or not rp.exists():
                continue
            s = str(rp)
            if s in (anh, arb, "/tmp") or s.startswith(arb + "/"):
                continue
            if s.startswith(anh + "/") and not (eigen and (s == eigen or s.startswith(eigen + "/"))):
                continue
            st = os.stat(rp)
            if st.st_mode & 0o002:          # world-writable Quelle: nein
                continue
            ok.append(str(rp))
        except Exception:  # noqa: BLE001
            continue
    return ok[:64]


class IsolationFehlt(RuntimeError):
    """Der Lauf soll isoliert werden, kann es aber nicht (BSI H10: fail-closed)."""


# ── Minimal-Dateisystem fuer isolierte Laeufe (Pentest "Hardening" F-13/F-19) ──
# Bis 2026-11-17 sah ein Lauf per ``--dev-bind / /`` das GANZE Dateisystem des
# Servers; die harte Grenze waren allein die OS-Rechte. Auf DEV gemessen las der
# Sandbox-Benutzer damit 72.722 Dateien unter /opt/jarvis (Quellcode, Tests,
# .git), dazu /var/log, /etc/jarvis (broker.conf, Firewall-Regeln) und /run.
# Und weil der Liefer-Marker alles ausliefert, was im Arbeitsverzeichnis liegt,
# genuegte ``cp /opt/jarvis/<datei> /tmp/`` fuer einen Download (F-19).
#
# Jetzt baut der Lauf eine EIGENE Wurzel: Programme und Bibliotheken (/usr samt
# der Debian-Verweise /bin, /lib ...), /etc ohne die Jarvis- und SSH-Konfiguration,
# frische /dev und /proc, das eigene /tmp, die eigenen Anhaenge und die
# Wissensorte, die auch das filesystem-Werkzeug lesen darf (sandbox.READ_ROOTS
# ohne /tmp und data/documents – Gleichstand prueft der Waechter). Alles andere
# ist im Lauf NICHT VORHANDEN – nicht "nicht lesbar".
#
# Auf DEV gemessen, dass alles Benutzte weiter laeuft: pandas + multiprocessing,
# matplotlib, openpyxl, LibreOffice-Export, ImageMagick, pdftoppm, tesseract,
# DNS + curl, ``2>/dev/null``.
#
# ⚠ SEIT 2026-12-01 BINDET DER LAUF KEINEN WISSENSORT MEHR EIN (Betreiber-
# entscheid). Wissensgruppen sind seitdem eine Leseschranke, und alle
# Domain-Benutzer teilen sich einen Sandbox-Benutzer – eine schreibgeschuetzte
# Bindung von data/rag bzw. /mnt/rag haette jede Schranke per ``cat``
# umgangen. Ordner nach Gruppen einzubinden geht nicht: Gruppen sind Etiketten
# an DATEIEN, nicht an Ordnern. Wissen kommt in den Lauf nur noch ueber die
# Wissenssuche und die Backend-Werkzeuge (filesystem, office_read, xlsx_* …),
# die je Datei ``sandbox.authorize_fs`` fragen; ``filesystem copy`` legt eine
# freigegebene Wissensdatei als Arbeitskopie in /tmp, wo die Shell sie sieht.
# Die Liste bleibt als (leerer) Aufhaenger stehen, damit minimal_wurzel und der
# Waechter eine Stelle haben.
WISSEN_ORTE: tuple = ()
# Innerhalb eines Wissensortes: die interne Ablage der Wissensverwaltung
# (ungepruefte Extraktor-Entwuerfe, Pentest F-18). Im Lauf ein leeres tmpfs –
# dieselbe Ablage sperrt sandbox.WISSEN_INTERN_REL fuer das Dateiwerkzeug (der
# Waechter prueft, dass jeder Ordner dort auch hier steht). Die
# Gruppenkonfiguration ist eine DATEI und laesst sich nicht verdecken; sie ist
# per OS-Recht 0640 fuer den Sandbox-Benutzer unlesbar.
WISSEN_VERDECKT = (str(PROJECT_ROOT / "data" / "knowledge" / "pending"),)
# Teile von /etc, die im Lauf leer erscheinen: Broker-Konfiguration, Firewall-
# Regeln, Signierschluessel-Liste (/etc/jarvis) und die SSH-Konfiguration.
ETC_VERBORGEN = ("/etc/jarvis", "/etc/ssh")
# Debian 13 (merged /usr): Verweise. Ein System ohne merged /usr hat echte
# Verzeichnisse – dann werden sie schreibgeschuetzt eingebunden.
_WURZEL_VERWEISE = ("bin", "sbin", "lib", "lib32", "lib64", "libx32")


# Haus- und Firmenvorlagen (standard.pptx/.docx). Der Prompt und
# ``office_template_info`` nennen ihren Pfad, aber ``data`` ist 0700 und seit
# 2026-11-17 im Lauf gar nicht vorhanden: jedes python-pptx-Skript eines
# Domain-Benutzers lief ins Leere und wich auf das Standarddesign aus (ECHT
# 2026-12-23). Deshalb legt der DIENST Kopien ins Arbeitsverzeichnis, und im
# Lauf ist der gewohnte Pfad ein Verweis dorthin – ohne Zugang zu ``data``.
VORLAGEN_PFAD = str(PROJECT_ROOT / "data" / "vorlagen")
VORLAGEN_ABLAGE = ".hausvorlage"


def vorlagen_bereitstellen(verzeichnis) -> None:
    """Kopien der Vorlagen ins Arbeitsverzeichnis; nur, was fehlt oder sich aenderte.

    Mit der Zeit des Originals: eine Vorlage ist damit nie "aus diesem Lauf"
    und wird nicht als Ergebnis ausgeliefert. Wirft nie."""
    try:
        namen = [n for n in os.listdir(VORLAGEN_PFAD)
                 if n.lower().endswith((".pptx", ".docx")) and not n.startswith(".")]
    except OSError:
        return
    for n in namen:
        quelle, ziel = Path(VORLAGEN_PFAD) / n, Path(verzeichnis) / VORLAGEN_ABLAGE / n
        try:
            soll = os.lstat(quelle)
            try:
                ist = os.lstat(ziel)
                if (ist.st_size, ist.st_mtime_ns) == (soll.st_size, soll.st_mtime_ns):
                    continue
            except OSError:
                pass
            _pfad_sicher.kopieren(quelle, ziel, zeiten=True)
        except (OSError, ValueError) as e:
            print(f"[LAUF-TMP] Vorlage {n} nicht bereitgestellt: {type(e).__name__}", flush=True)


def minimal_wurzel() -> list:
    """bwrap-Argumente fuer die eigene Wurzel eines isolierten Laufs.

    Reihenfolge ist Pflicht: erst die Wurzel, DANACH ``--bind <lauf> /tmp`` und
    die Anhang-Bindungen (sie landen in dieser Wurzel). ``--dev /dev``
    legt echte Geraeteknoten an – ``2>/dev/null`` funktioniert damit, was mit
    einer gewoehnlichen Bindung (nodev) nicht der Fall war.
    """
    teile = ["--ro-bind", "/usr", "/usr"]
    for name in _WURZEL_VERWEISE:
        p = "/" + name
        if os.path.islink(p):
            teile += ["--symlink", os.readlink(p), p]
        elif os.path.isdir(p):
            teile += ["--ro-bind", p, p]
    teile += ["--ro-bind", "/etc", "/etc"]
    for v in ETC_VERBORGEN:
        # Nur vorhandene: ein fehlender Punkt liesse bwrap im schreibgeschuetzten
        # /etc einen Einhaengepunkt anlegen wollen und abbrechen.
        if os.path.isdir(v) and not os.path.islink(v):
            teile += ["--tmpfs", v]
    # /etc/resolv.conf ist auf manchen Systemen ein Verweis nach /run – das
    # Ziel muss mit hinein, sonst gibt es im Lauf keine Namensaufloesung.
    try:
        if os.path.islink("/etc/resolv.conf"):
            ziel = os.path.realpath("/etc/resolv.conf")
            if os.path.isfile(ziel) and not ziel.startswith("/etc/"):
                teile += ["--ro-bind", ziel, ziel]
    except OSError:
        pass
    teile += ["--dev", "/dev"]
    # Kerne/Cache-Topologie fuer numpy/OpenBLAS; sonst nichts aus /sys.
    if os.path.isdir("/sys/devices/system/cpu"):
        teile += ["--ro-bind", "/sys/devices/system/cpu", "/sys/devices/system/cpu"]
    # /var bleibt leer bis auf den Schriftarten-Cache; /var/tmp zeigt ins eigene /tmp.
    teile += ["--dir", "/var"]
    if os.path.isdir("/var/cache/fontconfig"):
        teile += ["--ro-bind", "/var/cache/fontconfig", "/var/cache/fontconfig"]
    teile += ["--symlink", "../tmp", "/var/tmp"]
    teile += ["--symlink", "/tmp/" + VORLAGEN_ABLAGE, VORLAGEN_PFAD]
    for w in WISSEN_ORTE:
        if os.path.isdir(w):
            teile += ["--ro-bind", w, w]
    # NACH den Wissensorten: das tmpfs muss ueber der Bindung liegen.
    for v in WISSEN_VERDECKT:
        if os.path.isdir(v) and any(v.startswith(w + "/") for w in WISSEN_ORTE
                                    if os.path.isdir(w)):
            teile += ["--tmpfs", v]
    return teile


def sandbox_befehl(sandbox_user: str, command: str, lauf_dir=None,
                   ro_binds=(), _pruefen: bool = False,
                   *, pflicht: bool = False, ohne_netz: bool = False,
                   verbergen=(), praefix=()) -> str:
    """Baut den vollstaendigen Aufruf: ``runuser`` -> ``setpriv`` -> ``bwrap``.

    BSI H10 (2026-10-05) – vier Ergaenzungen, alle NUR auf Anforderung, damit
    die Pruefung ``bwrap_verfuegbar()`` und die Bestandsaufrufer unveraendert
    bleiben:

    * ``pflicht``: kein stiller Rueckfall auf den nackten ``runuser``-Aufruf –
      fehlt ``bwrap``, wird ``IsolationFehlt`` geworfen. Mit ``pflicht`` ist
      ``bwrap`` auch OHNE Lauf-Verzeichnis Pflicht (Administratoren mit
      Schalter "Sandbox auch fuer Administratoren": eigener Namespace, aber das
      echte ``/tmp``).
    * ``ohne_netz``: ``--unshare-net`` – im Lauf gibt es nur ein eigenes, leeres
      ``lo``. Fuer Benutzer ohne Internet-Freigabe.
    * ``verbergen``: Verzeichnisse, die im Lauf durch ein leeres ``tmpfs``
      ersetzt werden (die privaten Bereiche der Domain-Benutzer, wenn ein
      Administrator im echten ``/tmp`` arbeitet). Sie muessen EXISTIEREN – ein
      fehlender Punkt wuerde ``bwrap`` im echten ``/tmp`` als Sandbox-Benutzer
      anlegen lassen (Register: Einhaengepunkte legt root an).
    * ``praefix``: Befehlsteile VOR ``runuser`` – die Ressourcengrenzen
      (``sandbox_grenzen.scope_praefix``).

    EINE Fassung fuer beide Wege (Broker-Betrieb und Alt-Betrieb mit
    root-Backend). Zwei Feinheiten, die beide Geld gekostet haben:

    * **Echte Geraeteknoten.** Eine gewoehnliche Bindung mountet mit
      ``nodev``; damit scheitert ``2>/dev/null`` mit "Keine Berechtigung" –
      also genau die Umleitung, die 2026-08-05 vier Konten gesperrt hat. Mit
      Lauf-Verzeichnis liefert das ``--dev /dev`` der eigenen Wurzel
      (``minimal_wurzel``), ohne es ``--dev-bind / /``. Auf DEV gemessen.
    * **``setpriv`` davor.** ``jarvis.service`` gibt dem Backend
      ``CAP_NET_BIND_SERVICE`` als Ambient-Capability, und die wird an JEDES
      Kind vererbt – ``bwrap`` bricht dann mit "Unexpected capabilities but not
      setuid" ab. Dieselbe Falle wie beim MCP-Client; sie faellt bei einer
      Handprobe per ``runuser`` nicht auf, nur im Dienst.

    Ohne Lauf-Verzeichnis oder ohne ``bwrap`` entsteht ohne ``pflicht`` der
    bisherige Aufruf; mit ``pflicht`` gibt es keinen solchen Rueckfall.
    """
    vorn = "".join(shlex.quote(str(t)) + " " for t in (praefix or ()))
    innen = vorn + (("runuser -u %s -- " % shlex.quote(sandbox_user)) if sandbox_user else "")
    if pflicht:
        if not _pruefen and not bwrap_verfuegbar(sandbox_user):
            raise IsolationFehlt("bubblewrap nicht verfügbar")
    elif not lauf_dir or (not _pruefen and not bwrap_verfuegbar(sandbox_user)):
        return innen + "/bin/bash -c %s" % shlex.quote(command)
    for v in (verbergen or ()):
        if not os.path.isdir(str(v)):
            raise IsolationFehlt(f"zu verbergendes Verzeichnis fehlt: {v}")
    teile = []
    if os.path.exists(SETPRIV):
        teile += [SETPRIV, "--inh-caps=-all", "--ambient-caps=-all", "--"]
    teile += [BWRAP]
    if lauf_dir:
        # Domain-Benutzer: eigene Wurzel statt des Server-Dateisystems
        # (F-13/F-19, siehe minimal_wurzel). Die fruehere Begruendung fuer
        # ``--dev-bind / /`` ("eine Whitelist schneidet Wissens-Shares ab")
        # traegt nicht mehr: die Wissensorte sind ausdruecklich eingebunden.
        teile += minimal_wurzel()
    else:
        # Administratoren mit Schalter "Sandbox auch fuer Administratoren":
        # echtes Dateisystem wie bisher, nur die privaten Bereiche verdeckt.
        teile += ["--dev-bind", "/", "/"]
    if lauf_dir:
        # DAS ist die Isolation: /tmp ist ab hier NUR das Arbeitsverzeichnis
        # dieses Benutzers. Der matplotlib-Cache liegt einfach darin (MPL_ZIEL) –
        # kein eigener Mount noetig, und er ueberlebt den Lauf.
        teile += ["--bind", str(lauf_dir), "/tmp"]
    for v in (verbergen or ()):
        teile += ["--tmpfs", str(v)]
    for q in ro_binds:
        teile += ["--ro-bind", str(q), str(q)]
    teile += [
        "--proc", "/proc",
        # Kein Blick auf fremde Prozesse und keine Signale an sie. Genau der
        # Punkt, den die Rechte-Loesungen NICHT abdecken konnten (gemessen:
        # 288 sichtbare Prozesse ohne, 4 mit).
        "--unshare-pid",
    ]
    if ohne_netz:
        # BSI H10: eigener Netz-Namespace mit nur einem leeren lo. Gemessen auf
        # DEV (2026-10-05): 127.0.0.1:443, ein oeffentliches Ziel und die eigene
        # Adresse des Servers sind darin alle unerreichbar.
        teile += ["--unshare-net"]
    teile += [
        "--die-with-parent",
        "--new-session",
        "--chdir", "/tmp",
        # umask 002: alles, was der Lauf in /tmp anlegt, wird gruppen-beschreibbar
        # (0664/2775). Zusammen mit dem setgid-Bit des Arbeitsverzeichnisses
        # (ARBEIT_MODUS) traegt die Datei damit die DIENSTgruppe und das Backend
        # kann sie ersetzen – der gemeldete Fall vom 2026-09-03.
        #
        # NUR im isolierten Zweig: ohne Isolation liegt der Befehl im gemeinsamen
        # /tmp (1777), dort waere eine Lockerung ohne jeden Gewinn – die Gruppe
        # ist dann die Primaergruppe des Sandbox-Benutzers, in der niemand sonst
        # ist. Und es steht VOR dem Befehl, nicht danach: ein `exit` im Befehl
        # wuerde einen nachgestellten Teil verschlucken.
        "--", "/bin/bash", "-c", ("umask 002; " + command) if lauf_dir else command,
    ]
    return innen + " ".join(shlex.quote(t) for t in teile)
