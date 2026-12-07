"""Lokale Sprachausgabe mit Piper – kein Text verlaesst den Server.

WARUM (2026-12-06): bis dahin lief jede Sprachausgabe (Chat, Avatar, Android-
und Windows-App, Begruessung der Gesichtserkennung) ueber edge-tts, also ueber
einen Microsoft-Dienst (speech.platform.bing.com). Jeder vorgelesene Text ging
damit nach aussen – auch aus sensiblen Chats, denn ``/api/tts`` ist eine eigene
Anfrage ohne das Merkmal des Laufs. Vorgabe des Betreibers: keine Daten nach
extern. Piper rechnet das Sprachmodell (ONNX) auf dem eigenen Server.

DREI ENTSCHEIDUNGEN:
  1. Piper laeuft als EIGENER Prozess (``python -I -m piper``), nie per import
     im Dienst. Das Paket steht unter GPL-3.0, und onnxruntime ist native Code:
     ein Absturz (z. B. ein Maschinenbefehl, den die CPU nicht kennt) traefe
     sonst den ganzen Dienst. Der Preis: das Modell wird je Aufruf geladen
     (auf der DEV-VM 1,3 s fuer einen Satz samt Laden).
  2. Der Stimmenkatalog ist FEST, mit Groesse und sha256 je Datei und einer
     festen Revision des Modell-Archivs. Heruntergeladen wird nur aus dieser
     Tabelle; eine Datei, deren Pruefsumme nicht passt, wird verworfen. In den
     Katalog kommen nur Stimmen, deren Modellkarte eine Nutzung ohne
     Einschraenkung erlaubt (CC0, gemeinfrei, CC BY 4.0) – mehrere bekannte
     Piper-Stimmen sind „nicht kommerziell" und fehlen deshalb absichtlich.
  3. Das Herunterladen ist die EINZIGE Verbindung nach aussen und traegt keine
     Nutzdaten: ein GET auf eine feste Datei. Es laeuft einmal je Stimme im
     Hintergrund; bis dahin antwortet ``/api/tts`` mit 503 und einem Grund.

Die Kennungen nach aussen haben die Form ``de-DE-Thorsten`` (Sprache-Region-
Name): die Windows-App erkennt eine Server-Stimme an genau diesem Muster
(``isBackendVoice``), und gespeicherte Altwerte wie ``de-DE-ConradNeural``
fallen ueber Sprache und Region auf die Vorgabestimme zurueck.

Ausgabe: MP3 ueber ffmpeg (die Clients erwarten MP3 – die Windows-App spielt
ueber MCI ``mpegvideo``), ohne ffmpeg WAV.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

log = logging.getLogger(__name__)

WURZEL = Path(__file__).resolve().parent.parent
MODELL_ORDNER = WURZEL / "data" / "tts" / "piper"

# Modell-Archiv: feste Revision (Commit), nicht "main" – sonst koennte sich eine
# Datei unter derselben Adresse aendern und die Pruefsumme schluege fehl.
ARCHIV = "https://huggingface.co/rhasspy/piper-voices/resolve"
REVISION = "a6a610ca99eea18a5730d7db5b46ad129b80d5ac"

# Hoechstlaenge des vorgelesenen Textes (Zeichen). Eine Chat-Antwort ist selten
# laenger; der Deckel haelt einen einzelnen Aufruf unter einer Minute Rechenzeit.
MAX_ZEICHEN = 6000
# Zeitdeckel je Synthese (Sekunden) und gleichzeitige Synthesen (je ~240 MB).
FRIST_SYNTHESE = 120
GLEICHZEITIG = 2
FRIST_LADEN = 600
# Warteschlange im Dienst (P11, Mythos 2026-12-07): hoechstens so viele Auftraege
# warten zusaetzlich zu den laufenden, je Benutzer hoechstens JE_BENUTZER
# (laufend + wartend). Darueber antwortet der Endpunkt 429 statt zu stapeln.
WARTEND_MAX = 6
JE_BENUTZER = 2

# Kennung -> Eintrag. Lizenzen aus der MODEL_CARD der jeweiligen Stimme.
STIMMEN: dict[str, dict] = {
    "de-DE-Thorsten": {
        "datei": "de_DE-thorsten-medium", "pfad": "de/de_DE/thorsten/medium",
        "onnx": (63221984, "fd270eb3d1ebf91d763f8a0f949b1b1bebdfefaea18c3aaf8577dd34536e064f"),
        "json": (6455, "e5bb7410dcbbcc0be6f4544f6bc66612b315ab5cb3099ec44bb46d860bc7cca9"),
        "gender": "Male", "anzeige": "Thorsten (Deutsch)", "lizenz": "CC0",
    },
    "de-DE-Kerstin": {
        "datei": "de_DE-kerstin-medium", "pfad": "de/de_DE/kerstin/medium",
        "onnx": (63221984, "c56d70475fb99248a20e60dafbcd107475e60d7e01deec18ba65201d288d015d"),
        "json": (6390, "cf620f4fa16400f7e49d16b08fda3979d50f12d245870c0657e3b2e7ebf05081"),
        "gender": "Female", "anzeige": "Kerstin (Deutsch)", "lizenz": "CC0",
    },
    "en-US-John": {
        "datei": "en_US-john-medium", "pfad": "en/en_US/john/medium",
        "onnx": (63531379, "789c6c875726e627ddee93d51d8727859abe9c091c3d141591f4b83c2072e988"),
        "json": (4965, "af60f177b6b550f3d7a302720c0fb89e7f94a82b5dca464775ef63b1c69ba09a"),
        "gender": "Male", "anzeige": "John (English, US)", "lizenz": "gemeinfrei",
    },
    "en-US-Linda": {
        "datei": "en_US-ljspeech-medium", "pfad": "en/en_US/ljspeech/medium",
        "onnx": (63531379, "6f52a751e2349abe7a76735eb09dc1875298c77ea2342ffd2fef79ff81b87f22"),
        "json": (4972, "141d612cc0a95ed7efc1ca936b845c2364967f2e9217c5dbfcf69fc4d6c65860"),
        "gender": "Female", "anzeige": "Linda (English, US)", "lizenz": "gemeinfrei (LJSpeech)",
    },
    "fr-FR-Siwis": {
        "datei": "fr_FR-siwis-medium", "pfad": "fr/fr_FR/siwis/medium",
        "onnx": (63221984, "b1d946fd68d0347155fa59bce0a018924abbef3c1561181db45ca463d83963ef"),
        "json": (6369, "3b3efdbcdcae930c40d8255527170ec5c87bf05e510b67f53d75fd028df40f43"),
        "gender": "Female", "anzeige": "Siwis (Français)", "lizenz": "CC BY 4.0",
    },
    "fr-FR-Gilles": {
        "datei": "fr_FR-gilles-low", "pfad": "fr/fr_FR/gilles/low",
        "onnx": (63104526, "5cd711846720e261c2a176f6924c198a7424d0a75dd4b0a5357a5fb9cb739285"),
        "json": (4158, "5a47cc0789e91267d17666bbec842dd92950669271a09023eb6970ee364cf88a"),
        "gender": "Male", "anzeige": "Gilles (Français)", "lizenz": "CC0",
    },
    "nl-NL-Pim": {
        "datei": "nl_NL-pim-medium", "pfad": "nl/nl_NL/pim/medium",
        "onnx": (63221984, "1e1ed370c3b60ca734e525bdcd1f05f71b42bfb0a15693f1e89c012d72052d2a"),
        "json": (6288, "eaf09475a6b62191e2f3045202d63b9eb77d5f9769cf2de2f12d4d3c046bf3ac"),
        "gender": "Male", "anzeige": "Pim (Nederlands)", "lizenz": "CC0",
    },
    "nl-BE-Nathalie": {
        "datei": "nl_BE-nathalie-medium", "pfad": "nl/nl_BE/nathalie/medium",
        "onnx": (63221984, "2f12aea027806c24a0e9fb00080d2ee4cb0954604cc74e2fcdfe40b5d1015a09"),
        "json": (6251, "eb3acc456a61317d72c34a5ca97a047e60a6e7b8b31a9b9cb9318d5217374034"),
        "gender": "Female", "anzeige": "Nathalie (Nederlands, België)", "lizenz": "CC0",
    },
}

# Vorgabestimme je Sprache (die ersten zwei Zeichen einer Kennung).
VORGABE = {"de": "de-DE-Thorsten", "en": "en-US-Linda", "fr": "fr-FR-Siwis", "nl": "nl-NL-Pim"}
VORGABE_SPRACHE = "de"


class NichtBereit(Exception):
    """Sprachausgabe gerade nicht moeglich; ``grund`` ist eine Kennung fuer den Aufrufer.

    Kennungen: ``paket`` (piper-tts fehlt), ``laedt`` (Stimme wird eingerichtet),
    ``laden_fehlgeschlagen`` (Herunterladen gescheitert, ``detail`` sagt warum),
    ``synthese`` (Piper lief, lieferte aber nichts Brauchbares).
    """

    def __init__(self, grund: str, detail: str = ""):
        super().__init__(f"{grund}: {detail}" if detail else grund)
        self.grund = grund
        self.detail = detail


class Ausgelastet(Exception):
    """Warteschlange voll (``grund`` = ``voll``) oder der Benutzer hat schon
    JE_BENUTZER Auftraege offen (``grund`` = ``benutzer``)."""

    def __init__(self, grund: str):
        super().__init__(grund)
        self.grund = grund


# ── Stimme waehlen ───────────────────────────────────────────────────────────

def stimme_waehlen(wunsch: str | None, sprache: str | None = None) -> str:
    """Kennung aus dem Katalog fuer einen Wunsch des Clients.

    Bekannte Kennung -> sie selbst. Sonst (Altwert wie ``de-DE-ConradNeural``,
    leer, Unsinn) die Vorgabe der Sprache aus den ersten zwei Zeichen des
    Wunschs, dann aus ``sprache``, zuletzt Deutsch.
    """
    w = (wunsch or "").strip()
    if w in STIMMEN:
        return w
    for kandidat in (w[:2].lower(), (sprache or "")[:2].lower()):
        if kandidat in VORGABE:
            return VORGABE[kandidat]
    return VORGABE[VORGABE_SPRACHE]


def katalog(locale_praefix: str = "") -> list[dict]:
    """Stimmen fuer ``/api/tts/voices`` – dieselbe Form wie frueher bei edge-tts.

    ``locale_praefix`` wie ``de-`` filtert nach dem Anfang der Region
    (``de-DE``); Unterstrich und Gross-/Kleinschreibung spielen keine Rolle.
    """
    p = (locale_praefix or "").replace("_", "-").lower()
    raus = []
    for kennung, e in STIMMEN.items():
        locale = "-".join(kennung.split("-")[:2])
        if p and not locale.lower().startswith(p):
            continue
        raus.append({
            "name": kennung,
            "gender": e["gender"],
            "locale": locale,
            "display": e["anzeige"],
            "installiert": modell_vorhanden(kennung),
        })
    return raus


# ── Modelle ──────────────────────────────────────────────────────────────────

def _pfade(kennung: str) -> tuple[Path, Path]:
    datei = STIMMEN[kennung]["datei"]
    return MODELL_ORDNER / f"{datei}.onnx", MODELL_ORDNER / f"{datei}.onnx.json"


def modell_vorhanden(kennung: str) -> bool:
    """Beide Dateien da und GROESSE wie im Katalog (die Pruefsumme sah das Laden)."""
    if kennung not in STIMMEN:
        return False
    e = STIMMEN[kennung]
    onnx, cfg = _pfade(kennung)
    try:
        return onnx.stat().st_size == e["onnx"][0] and cfg.stat().st_size == e["json"][0]
    except OSError:
        return False


_lade_sperre = threading.Lock()
_laeuft: set[str] = set()
_fehler: dict[str, str] = {}
# Kennung -> [geladene Bytes, Bytes gesamt] waehrend des Ladens (fuer die Anzeige)
_fortschritt: dict[str, list] = {}


def _hole(url: str, ziel: Path, groesse: int, sha256: str, melde=None) -> None:
    """Eine Datei laden und NUR bei passender Groesse und Pruefsumme ablegen.

    ``melde(n)`` bekommt je Stueck die Zahl der neu geladenen Bytes (Fortschritt).
    """
    import httpx  # noqa: PLC0415 – nur beim Herunterladen gebraucht

    teil = ziel.with_name(ziel.name + ".teil")
    h = hashlib.sha256()
    n = 0
    try:
        with httpx.stream("GET", url, follow_redirects=True, timeout=60.0) as r:
            r.raise_for_status()
            with open(teil, "wb") as f:
                for stueck in r.iter_bytes(1 << 20):
                    n += len(stueck)
                    if n > groesse:
                        raise ValueError(f"mehr als die erwarteten {groesse} Bytes")
                    h.update(stueck)
                    f.write(stueck)
                    if melde:
                        melde(len(stueck))
        # Eine abgeschnittene Datei trifft die Pruefsumme nie – ein eigener
        # Groessenvergleich waere eine zweite Schranke fuer dieselbe Frage.
        if h.hexdigest() != sha256:
            raise ValueError(f"Pruefsumme passt nicht ({n} von {groesse} Bytes)")
        os.replace(teil, ziel)
    finally:
        try:
            teil.unlink()
        except FileNotFoundError:
            pass


def _laden(kennung: str) -> None:
    e = STIMMEN[kennung]
    onnx, cfg = _pfade(kennung)
    basis = f"{ARCHIV}/{REVISION}/{e['pfad']}/{e['datei']}"

    def melde(n: int) -> None:
        with _lade_sperre:
            if kennung in _fortschritt:
                _fortschritt[kennung][0] += n

    try:
        MODELL_ORDNER.mkdir(parents=True, exist_ok=True)
        # JSON zuerst: klein, und ohne sie gilt das Modell nicht als vorhanden
        _hole(basis + ".onnx.json", cfg, *e["json"], melde=melde)
        _hole(basis + ".onnx", onnx, *e["onnx"], melde=melde)
        log.info("Sprachausgabe: Stimme %s eingerichtet (%s)", kennung, onnx.name)
        with _lade_sperre:
            _fehler.pop(kennung, None)
    except Exception as ex:  # noqa: BLE001 – Grund wird gemeldet, nicht verschluckt
        grund = f"{type(ex).__name__}: {ex}"[:300]
        log.warning("Sprachausgabe: Stimme %s nicht ladbar – %s", kennung, grund)
        with _lade_sperre:
            _fehler[kennung] = grund
    finally:
        with _lade_sperre:
            _laeuft.discard(kennung)
            _fortschritt.pop(kennung, None)


def laden_anstossen(kennung: str) -> bool:
    """Herunterladen im Hintergrund starten; False, wenn es schon laeuft."""
    with _lade_sperre:
        if kennung in _laeuft:
            return False
        _laeuft.add(kennung)
        _fehler.pop(kennung, None)
        e = STIMMEN[kennung]
        _fortschritt[kennung] = [0, e["onnx"][0] + e["json"][0]]
    threading.Thread(target=_laden, args=(kennung,), name=f"tts-laden-{kennung}",
                     daemon=True).start()
    return True


def zustand(kennung: str) -> dict:
    """Zustand einer Stimme fuer die Verwaltung in den Einstellungen.

    ``zustand``: ``installiert`` | ``laedt`` | ``fehler`` | ``fehlt``. Waehrend
    des Ladens zusaetzlich ``geladen``/``gesamt`` (Bytes), nach einem
    gescheiterten Versuch ``fehler`` (Grund).
    """
    e = STIMMEN[kennung]
    with _lade_sperre:
        laeuft = kennung in _laeuft
        fehler = _fehler.get(kennung, "")
        fort = list(_fortschritt.get(kennung) or [0, 0])
    aus = {
        "name": kennung,
        "display": e["anzeige"],
        "locale": "-".join(kennung.split("-")[:2]),
        "gender": e["gender"],
        "lizenz": e["lizenz"],
        "groesse": e["onnx"][0] + e["json"][0],
        "vorgabe": kennung in VORGABE.values(),
    }
    if laeuft:
        aus.update(zustand="laedt", geladen=fort[0], gesamt=fort[1])
    elif modell_vorhanden(kennung):
        aus["zustand"] = "installiert"
    elif fehler:
        aus.update(zustand="fehler", fehler=fehler)
    else:
        aus["zustand"] = "fehlt"
    return aus


def stimmen_status() -> list[dict]:
    """Alle Stimmen des Katalogs mit ihrem Zustand (Reihenfolge des Katalogs)."""
    return [zustand(k) for k in STIMMEN]


def modell_loeschen(kennung: str) -> bool:
    """Modell einer Stimme vom Server entfernen. False, solange sie gerade laedt.

    Die Stimme bleibt im Katalog: beim naechsten Gebrauch wird sie neu geladen.
    """
    with _lade_sperre:
        if kennung in _laeuft:
            return False
        _fehler.pop(kennung, None)
    onnx, cfg = _pfade(kennung)
    for p in (onnx, cfg, onnx.with_name(onnx.name + ".teil"), cfg.with_name(cfg.name + ".teil")):
        try:
            p.unlink()
        except FileNotFoundError:
            pass
    return True


def _bereit_oder_werfen(kennung: str) -> None:
    """Wirft NichtBereit, solange das Modell fehlt (und stoesst das Laden an)."""
    if modell_vorhanden(kennung):
        return
    with _lade_sperre:
        laeuft = kennung in _laeuft
        fehler = _fehler.get(kennung)
    if laeuft:
        raise NichtBereit("laedt")
    if fehler:
        # Erneut versuchen – ein Netzfehler kann vorbei sein –, den alten Grund
        # aber melden, damit eine dauerhafte Sperre (Ausgangsfilter) sichtbar wird.
        laden_anstossen(kennung)
        raise NichtBereit("laden_fehlgeschlagen", fehler)
    laden_anstossen(kennung)
    raise NichtBereit("laedt")


# ── Synthese ─────────────────────────────────────────────────────────────────

def paket_vorhanden() -> bool:
    """piper-tts installiert? (ohne es zu importieren – das waere GPL im Dienst)."""
    import importlib.util  # noqa: PLC0415
    return importlib.util.find_spec("piper") is not None


# Grenze fuer Aufrufer AUSSERHALB von ``ausfuehren`` (Skripte, kuenftige Hintergrund-
# Threads). Im Dienst haelt schon der TTS-Pool die Grenze – bewusst doppelt, die
# Gegenprobe nimmt deshalb beide zugleich weg (gegen_tts_warteschlange.py).
_gleichzeitig = threading.BoundedSemaphore(GLEICHZEITIG)


def _umgebung(tmp: str) -> dict:
    """Schmale Umgebung fuer den Piper-Prozess: nichts vom Dienst erben."""
    return {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": tmp,
        "TMPDIR": tmp,
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
    }


def _lauf(befehl: list, eingabe: bytes | None, tmp: str, frist: int) -> subprocess.CompletedProcess:
    """Unterprozess mit eigener Prozessgruppe; bei Fristablauf faellt die ganze Gruppe."""
    p = subprocess.Popen(befehl, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, cwd=tmp, env=_umgebung(tmp),
                         start_new_session=True)
    try:
        aus, err = p.communicate(eingabe, timeout=frist)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        p.communicate()
        raise
    return subprocess.CompletedProcess(befehl, p.returncode, aus, err)


def text_vorbereiten(text: str) -> str:
    """Eine Zeile je Absatz (Piper spricht zeilenweise), gedeckelt auf MAX_ZEICHEN."""
    zeilen = [" ".join(z.split()) for z in (text or "").splitlines()]
    sauber = "\n".join(z for z in zeilen if z)
    return sauber[:MAX_ZEICHEN]


def synthese(text: str, wunsch: str | None = None, sprache: str | None = None) -> tuple[bytes, str]:
    """Text -> (Audio, Medientyp). Blockiert – im Dienst NUR ueber ``ausfuehren`` rufen
    (eigener Pool, gedeckelte Warteschlange), nie per ``asyncio.to_thread`` (P11).

    Wirft NichtBereit (Paket fehlt, Stimme laedt/fehlgeschlagen, Synthese leer)
    und ``subprocess.TimeoutExpired`` bei Fristablauf.
    """
    sauber = text_vorbereiten(text)
    if not sauber:
        raise ValueError("leerer Text")
    if not paket_vorhanden():
        raise NichtBereit("paket")
    kennung = stimme_waehlen(wunsch, sprache)
    _bereit_oder_werfen(kennung)
    onnx, cfg = _pfade(kennung)

    with _gleichzeitig, tempfile.TemporaryDirectory(prefix="jarvis-tts-") as tmp:
        wav = Path(tmp) / "aus.wav"
        befehl = [sys.executable, "-I", "-W", "ignore", "-m", "piper",
                  "-m", str(onnx), "-c", str(cfg), "-f", str(wav),
                  "--sentence-silence", "0.25"]
        r = _lauf(befehl, sauber.encode("utf-8"), tmp, FRIST_SYNTHESE)
        if r.returncode != 0 or not wav.is_file() or wav.stat().st_size <= 44:
            fehler = (r.stderr or b"").decode("utf-8", "replace").strip()[-300:]
            raise NichtBereit("synthese", f"rc={r.returncode} {fehler}".strip())
        ffmpeg = shutil.which("ffmpeg", path=_umgebung(tmp)["PATH"])
        if ffmpeg:
            mp3 = Path(tmp) / "aus.mp3"
            k = _lauf([ffmpeg, "-nostdin", "-loglevel", "error", "-y", "-i", str(wav),
                       "-codec:a", "libmp3lame", "-b:a", "64k", str(mp3)],
                      None, tmp, FRIST_SYNTHESE)
            if k.returncode == 0 and mp3.is_file() and mp3.stat().st_size > 0:
                return mp3.read_bytes(), "audio/mpeg"
            log.warning("Sprachausgabe: ffmpeg rc=%s – liefere WAV", k.returncode)
        return wav.read_bytes(), "audio/wav"


# ── Ausfuehren im Dienst (P11) ──────────────────────────────────────────────
#
# Bis 2026-12-07 rief /api/tts ``asyncio.to_thread(synthese)``: die Grenze von
# GLEICHZEITIG Laeufen war das blockierende ``_gleichzeitig`` IM Thread – jeder
# wartende Aufruf belegte einen Thread des GEMEINSAMEN Pools. 40 Aufrufe mit
# einer 1-s-Attrappe liessen ein fremdes ``to_thread`` 12-18 s warten (Anmeldung,
# Dateiablage, alles, was im Dienst ``to_thread`` nutzt). Jetzt:
#   * gerechnet wird in einem EIGENEN Pool mit GLEICHZEITIG Threads – er IST die
#     Grenze der gleichzeitigen Laeufe; wer wartet, wartet in dessen Auftragsliste
#     (belegt keinen Thread, ein Abbruch nimmt den Auftrag wieder heraus),
#   * die Warteschlange ist gedeckelt, je Benutzer und insgesamt (Ausgelastet).
# Bewusst KEINE zusaetzliche asyncio.Semaphore davor: sie waere eine zweite Schranke
# fuer dieselbe Frage (Grenze = Poolgroesse) und machte jede Gegenprobe stumm.
_pool = ThreadPoolExecutor(max_workers=GLEICHZEITIG, thread_name_prefix="jarvis-tts")
_offen_gesamt = 0
_offen_je: dict[str, int] = {}


async def ausfuehren(fn, *args, benutzer: str = ""):
    """``fn(*args)`` (blockierend, z. B. ``synthese``) im eigenen TTS-Pool ausfuehren.

    Wirft ``Ausgelastet``, BEVOR etwas wartet, wenn die Warteschlange voll ist oder
    ``benutzer`` schon JE_BENUTZER Auftraege offen hat. Zaehlen und Pruefen liegen
    ohne ``await`` dazwischen in der Ereignisschleife – also ohne Wettlauf.
    """
    global _offen_gesamt
    schluessel = str(benutzer or "").strip().lower()
    if _offen_je.get(schluessel, 0) >= JE_BENUTZER:
        raise Ausgelastet("benutzer")
    if _offen_gesamt >= GLEICHZEITIG + WARTEND_MAX:
        raise Ausgelastet("voll")
    _offen_gesamt += 1
    _offen_je[schluessel] = _offen_je.get(schluessel, 0) + 1
    try:
        return await asyncio.get_running_loop().run_in_executor(_pool, lambda: fn(*args))
    finally:
        _offen_gesamt -= 1
        rest = _offen_je.get(schluessel, 1) - 1
        if rest > 0:
            _offen_je[schluessel] = rest
        else:
            _offen_je.pop(schluessel, None)


def datei_erzeugen(text: str, ziel: Path, wunsch: str | None = None) -> Path | None:
    """Fuer Aufrufer ohne HTTP (Begruessung der Gesichtserkennung): Audio nach ``ziel``.

    Die Endung von ``ziel`` wird an den gelieferten Typ angepasst (.mp3/.wav).
    Rueckgabe: geschriebener Pfad oder None, wenn die Stimme (noch) nicht bereit ist.
    """
    try:
        daten, typ = synthese(text, wunsch)
    except NichtBereit as e:
        log.info("Sprachausgabe nicht bereit (%s)", e)
        return None
    pfad = ziel.with_suffix(".mp3" if typ == "audio/mpeg" else ".wav")
    pfad.write_bytes(daten)
    return pfad
