"""Jarvis Update-Manager – Git-basiertes Update-System mit Auto-Update-Cron."""

import asyncio
import os
import pwd
import re
import subprocess
import threading
import time
from pathlib import Path

from backend import code_schutz, update_selbsttest

# Im Root-Broker laeuft dieses Modul aus dessen Kopie und arbeitet am Projektbaum
# (JARVIS_PROJECT_ROOT, gesetzt von start_jarvis_root.sh) – siehe code_schutz.
PROJECT_ROOT = Path(os.environ.get("JARVIS_PROJECT_ROOT") or Path(__file__).parent.parent)

# Nur im Broker gesetzt (backend/broker/code_schutz.py): Umgebung fuer git als root –
# Deploy Key, Host-Anker, keine fremde Konfiguration.
ROOT_UMGEBUNG: dict | None = None

# Reiht Fetch der Pruefung und Pull des Updates hintereinander (Vorfall
# 2026-10-26, siehe check_update). Wirkt nur innerhalb des Dienstes; gegen
# fremde Prozesse schuetzt ``--no-write-fetch-head`` in der Pruefung.
_GIT_SPERRE = threading.Lock()

# ─── Eigentuemer-Diagnose ────────────────────────────────────────────────────
#
# Der Fall, der das gebaut hat (ECHT, 2026-07-31): `/opt/jarvis/tests` gehoerte
# root, alles andere jarvis. Der als jarvis laufende Update meldete
#     Fehler: unable to unlink old 'tests/…': Keine Berechtigung
#     Schwerwiegend: cannot create directory at 'tests/tools': Keine Berechtigung
# und das war alles, was der Betreiber zu sehen bekam. Aus dieser Meldung geht
# NICHT hervor, dass ein Verzeichnis dem falschen Benutzer gehoert – sie klingt
# nach einem kaputten Repository.
#
# Der Schluessel: Zum Ersetzen einer Datei oder Anlegen eines Verzeichnisses
# braucht git Schreibrecht auf dem UEBERGEORDNETEN Verzeichnis, nicht auf der
# Datei. Ein einzelnes fremdes Verzeichnis legt deshalb jeden Update lahm, der
# darin etwas aendert – und zwar erst dann, oft Monate spaeter.


def _gitfehler_riecht_nach_rechten(*texte: str) -> bool:
    """Deutet die Git-Ausgabe auf ein Rechteproblem hin?

    Die Marker sind bewusst die ENGLISCHEN Git-Fragmente: Git uebersetzt diese
    Meldungen nicht, wohl aber die errno-Beschreibung dahinter (auf ECHT stand
    dort „Keine Berechtigung", auf einem englischen System „Permission denied").
    Wer nur auf den uebersetzten Teil prueft, findet den Fall genau auf dem
    System nicht, auf dem er auftritt. Die deutschen/englischen errno-Texte
    stehen trotzdem mit drin – schaden nichts und fangen aeltere Git-Versionen.
    """
    heu = " ".join(t or "" for t in texte).lower()
    return any(m in heu for m in (
        "unable to unlink", "cannot create directory", "unable to create file",
        "unable to write", "permission denied", "keine berechtigung",
    ))


def _fremde_pfade(limit: int = 200) -> list[str]:
    """Versionierte Pfade (+ deren Verzeichnisse + .git), die NICHT uns gehoeren.

    Bewusst ueber `git ls-files` statt eines Verzeichnis-Durchlaufs: PROJECT_ROOT
    enthaelt `venv/` mit ~100.000 Dateien, die git gar nicht anfasst. Geprueft
    wird genau die Menge, auf die git beim Pull schreiben muss – die versionierten
    Dateien, ihre Elternverzeichnisse (dort entstehen neue Dateien) und `.git`.
    """
    try:
        me = os.geteuid()
    except Exception:
        return []
    rc, out, _ = _git("ls-files", "-z", timeout=30)
    if rc != 0:
        return []
    kandidaten: set[str] = {".", ".git"}
    for rel in out.split("\0"):
        if not rel:
            continue
        kandidaten.add(rel)
        # Jede Ebene darueber: das Schreibrecht haengt am Elternverzeichnis.
        teil = os.path.dirname(rel)
        while teil:
            kandidaten.add(teil)
            teil = os.path.dirname(teil)
    fremd = []
    for rel in sorted(kandidaten):
        try:
            st = os.lstat(os.path.join(PROJECT_ROOT, rel))
        except OSError:
            continue          # geloescht/unlesbar – hier nicht unser Thema
        if st.st_uid != me:
            fremd.append(rel)
            if len(fremd) >= limit:
                break
    return fremd


def _benutzername(uid: int) -> str:
    try:
        return pwd.getpwuid(uid).pw_name
    except Exception:
        return f"UID {uid}"


def diagnose_permissions() -> dict:
    """Prueft die Eigentuemerschaft des Arbeitsverzeichnisses.

    Rueckgabe: ``{"ok": True}`` wenn alles uns gehoert, sonst ``ok: False`` mit
    ``hint`` (fertiger Klartext fuer die Oberflaeche), ``paths`` (Beispiele) und
    ``fix`` (der Befehl, der es behebt).
    """
    # ALS ROOT GIBT ES DIESES PROBLEM NICHT – root umgeht die Rechtepruefung des
    # Dateisystems. Ohne diese Schranke meldet die Funktion, aufgerufen aus einer
    # Root-Shell, dass „200 Pfade jemand anderem gehoeren" und schlaegt
    # `chown -R root:root` vor. Das ist genau falsch herum: es wuerde dem
    # Dienstbenutzer das Verzeichnis entziehen und den Dienst lahmlegen.
    # (Beim Ausrollen am 2026-07-31 auf DEV genau so passiert und hier behoben.)
    try:
        if os.geteuid() == 0:
            return {"ok": True, "note": "als root ausgefuehrt – Eigentuemer sind hier ohne Belang"}
    except Exception:
        pass
    # Mit Code-Schutz (D3) gehoert der Baum absichtlich root – ein "chown" als
    # Behebung vorzuschlagen hiesse, den Schutz abzuschalten.
    if code_schutz.gesperrt(PROJECT_ROOT):
        return {"ok": True, "note": "Programmcode gehoert root (Code-Schutz)"}
    fremd = _fremde_pfade()
    if not fremd:
        return {"ok": True}
    me = _benutzername(os.geteuid())
    # Verzeichnisse zuerst nennen – sie sind die eigentliche Sperre.
    verz = [p for p in fremd if (PROJECT_ROOT / p).is_dir()]
    beispiele = (verz or fremd)[:5]
    try:
        besitzer = sorted({
            _benutzername(os.lstat(os.path.join(PROJECT_ROOT, p)).st_uid)
            for p in fremd[:20]
        })
    except Exception:
        besitzer = []
    # Fuer den chown die Kennung nehmen, die auch dann funktioniert, wenn der
    # Name nicht aufloesbar ist: chown akzeptiert numerische UIDs. Ein Befehl
    # wie `chown -R UID 1234:UID 1234` waere nicht nur nutzlos, sondern beim
    # Hineinkopieren gefaehrlich (zwei Argumente statt einem).
    uid = os.geteuid()
    kennung = me if me and not me.startswith("UID ") else str(uid)
    fix = f"sudo chown -R {kennung}:{kennung} {PROJECT_ROOT}"
    wem = "/".join(besitzer) if besitzer else "einem anderen Benutzer"
    liste = ", ".join(beispiele) + (" und weitere" if len(fremd) > len(beispiele) else "")
    hinweis = (
        f"Das Update laeuft als Benutzer '{me}', aber {len(fremd)} Pfad(e) unter "
        f"{PROJECT_ROOT} gehoeren '{wem}'. Git braucht Schreibrecht auf dem "
        f"uebergeordneten VERZEICHNIS, um eine Datei zu ersetzen oder anzulegen – "
        f"deshalb bricht der Pull ab, sobald ein Commit dort etwas aendert. "
        f"Betroffen: {liste}. Behebung auf dem Server: {fix}"
    )
    return {"ok": False, "hint": hinweis, "paths": fremd[:20], "fix": fix, "user": me}


# ─── Herkunft (BSI H1) ───────────────────────────────────────────────────────
#
# Befund H1 (BSI-Abgleich 2026-09-29): das Update zog, was auf GitHub lag – ohne
# zu pruefen, WER es dort hingelegt hat. Der Transport per SSH (Deploy Key, fester
# Host-Schluessel) belegt nur die Gegenstelle. Seit 2026-09-30 wird nur eine
# Spitze uebernommen, die mit einem Schluessel aus SIGNATUR_ANKER signiert ist.
#
# Die Pruefung sitzt IM Pull (``merge.verifySignatures``), nicht davor: ein
# eigenes verify-commit mit anschliessendem ``git pull`` holte zweimal – und
# zwischen Pruefen und Holen koennte sich die Spitze aendern.
#
# Der Anker ist root-eigen (signatur_einrichten.sh); fehlt er, bleibt es beim
# alten Verhalten (Bestand vor der Einrichtung, DEV). Der Broker-Installer
# prueft dieselbe Datei fuer seine root-eigene Kopie.
SIGNATUR_ANKER = Path(os.environ.get("JARVIS_SIGNATUR_ANKER", "/etc/jarvis/allowed_signers"))

SIGNATUR_HINWEIS = (
    "Update abgelehnt: der Stand auf GitHub ist nicht mit einem zugelassenen "
    "Schlüssel signiert. Übernommen wird nur, was der Betreiber signiert hat – "
    "bitte den Stand signiert neu veröffentlichen (signierter Commit auf master)."
)


def _signatur_optionen() -> list[str]:
    """Git-Optionen, die die Herkunftspruefung erzwingen – leer ohne Anker.

    Ausdruecklich uebergeben statt der Repo-Konfiguration zu vertrauen:
    ``.git/config`` kann jeder aendern, der im Baum schreiben darf, und ein
    geloeschter Eintrag wuerde die Pruefung still abschalten."""
    if not SIGNATUR_ANKER.exists():
        return []
    return ["-c", f"gpg.ssh.allowedSignersFile={SIGNATUR_ANKER}",
            "-c", "gpg.ssh.program=/usr/bin/ssh-keygen",
            "-c", "merge.verifySignatures=true"]


def signatur_status(ref: str) -> str:
    """'ok' / 'fehlt' (unsigniert oder fremder Schluessel) / 'ungeprueft' (kein Anker)."""
    opt = _signatur_optionen()
    if not opt:
        return "ungeprueft"
    rc, _, _ = _git(*opt, "verify-commit", ref, timeout=30)
    return "ok" if rc == 0 else "fehlt"


HISTORIE_HINWEIS = (
    "Update abgelehnt: der Stand auf GitHub setzt nicht auf dem Stand dieses "
    "Servers auf (die Versionsgeschichte wurde neu geschrieben). Ein automatisches "
    "Zusammenführen würde hier Konflikte hinterlassen – bitte den Server einmalig "
    "von Hand auf den neuen Stand umstellen (git fetch, verify-commit, reset --hard)."
)


KONFLIKT_HINWEIS = (
    "Update nicht möglich: ein früheres Update konnte lokale Änderungen nicht "
    "zurückspielen, im Arbeitsverzeichnis steht noch ein ungelöster Konflikt. "
    "Bitte einmalig von Hand auflösen (als Dienstbenutzer im Programmverzeichnis): "
    "die genannten Dateien auf den Stand der Software setzen "
    "(git checkout HEAD -- <datei>) und den gesicherten lokalen Stand prüfen "
    "(git stash list / git stash show -p) – danach läuft das Update wieder."
)


SELBSTTEST_HINWEIS = (
    "Update abgelehnt: der neue Stand ist unvollständig und würde nicht oder nur "
    "teilweise laufen (Selbsttest). Es wurde nichts geändert, der bisherige Stand "
    "läuft weiter. Gefunden wurde:"
)


RUECKWEG_HINWEIS = (
    "Update nicht eingespielt: vor dem Update werden der laufende Stand und die "
    "Daten gesichert, damit es einen Weg zurück gibt – das ist gescheitert. Es "
    "wurde nichts geändert, der bisherige Stand läuft weiter. Grund:"
)


# Neue Fassung neben der laufenden (Haertungsliste 116, backend/broker/code_schutz.py)
FASSUNG_HINWEIS = (
    "Update nicht eingespielt: die neue Fassung stimmt nicht mit dem "
    "veröffentlichten Stand überein. Der bisherige Stand läuft weiter. Gefunden wurde:"
)


NACHARBEIT_HINWEIS = (
    "Lokale Änderungen an diesen Dateien widersprachen dem neuen Stand und wurden "
    "NICHT zurückgespielt – es gilt der neue Stand. Die lokale Fassung ist "
    "gesichert und lässt sich mit git stash show -p ansehen bzw. mit "
    "git stash drop verwerfen, wenn sie überholt ist:"
)


ZUGANG_HINWEIS = (
    "Kein Lesezugang zum Repository – es ist privat. Einmalig als root "
    "einrichten: deploy/security/deploy_key_einrichten.sh (aus der root-eigenen "
    "Broker-Kopie), dann die beiden angezeigten Schlüssel bei GitHub als "
    "Deploy Key (nur lesend) eintragen."
)


def _gitfehler_zugang(*texte: str) -> bool:
    """Scheitert Git am ZUGANG zum Remote (privates Repository, fehlender
    Deploy Key) statt an Dateirechten?

    Seit 2026-09-30 ist das Repository privat; anonym per https meldet Git
    "could not read Username", per SSH ohne eingetragenen Schluessel
    "Permission denied (publickey)". Das zweite traf vorher die Rechte-Marker
    ("permission denied") und schickte die Diagnose auf die Suche nach fremden
    Dateien – eine Fehldiagnose mit dem Anschein einer Messung."""
    heu = " ".join(t or "" for t in texte).lower()
    return any(m in heu for m in (
        "could not read username", "permission denied (publickey)",
        "repository not found", "host key verification failed",
        "authentication failed", "terminal prompts disabled",
    ))


def _mit_diagnose(fehler: str, *roh: str) -> str:
    """Haengt die Klartext-Diagnose an, wenn die Git-Ausgabe nach Rechten riecht.

    Zugangsfehler (privates Repository) kommen ZUERST und bekommen ihren
    eigenen Hinweis – die Rechte-Diagnose waere dort falsch.
    Fail-safe: Schlaegt die Diagnose selbst fehl, bleibt die Original-Meldung
    stehen. Eine kaputte Fehlerbehandlung darf die Fehlermeldung nicht ersetzen.
    """
    try:
        if _gitfehler_zugang(fehler, *roh):
            return f"{fehler}\n\n⚠ {ZUGANG_HINWEIS}"
        if not _gitfehler_riecht_nach_rechten(fehler, *roh):
            return fehler
        d = diagnose_permissions()
        if d.get("ok"):
            return fehler
        return f"{fehler}\n\n⚠ {d['hint']}"
    except Exception:
        return fehler


# ─── Git-Hilfsfunktionen ─────────────────────────────────────────────────────

def _git_umgebung() -> dict | None:
    """Umgebung fuer git: Meldungen englisch, wenn die Oberflaeche nicht deutsch ist.

    Der Dienst laeuft mit deutscher Locale, git meldet dann „Schwerwiegend:
    konnte nicht … zugreifen" – und genau dieser Rohtext steht in der
    Fehlermeldung der Update-Pill, auch bei franzoesischer Oberflaeche.
    Eigene Kataloge fuer fr/nl bringt git nicht mit; Englisch ist der neutrale
    Rueckfall. ``LANGUAGE`` statt ``LC_ALL``: es betrifft nur die Meldungen,
    Zeichensatz und Sortierung bleiben. Die Rechte-/Zugangsmarker oben sind
    ohnehin die englischen Fragmente. Ohne Sprachkontext (Auto-Update) bleibt
    alles wie bisher (None = geerbte Umgebung)."""
    if ROOT_UMGEBUNG is not None:
        return ROOT_UMGEBUNG
    try:
        from backend import sprache as _sp  # noqa: PLC0415
        if _sp.aktuell() in ("", "de"):
            return None
    except Exception:  # noqa: BLE001 – im Zweifel die geerbte Umgebung
        return None
    return {**os.environ, "LANGUAGE": "en"}


def _git(*args, timeout=20) -> tuple[int, str, str]:
    """Führt einen Git-Befehl aus und gibt (returncode, stdout, stderr) zurück."""
    try:
        vor = code_schutz.git_optionen(PROJECT_ROOT) if code_schutz.gesperrt(PROJECT_ROOT) else []
        r = subprocess.run(
            ["git", *vor, *args],
            cwd=PROJECT_ROOT,
            capture_output=True, text=True, timeout=timeout,
            env=_git_umgebung(),
        )
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except subprocess.TimeoutExpired:
        return -1, "", "Timeout"
    except Exception as e:
        return -1, "", str(e)


# ─── Commit-Liste im Update-Popup ────────────────────────────────────────────
#
# Je ausstehendem Commit ein Satz Beschreibung fuer den Administrator. Quelle
# ist eine eigene Zeile ``Kurz: <Satz>`` im Commit-Text (darf ueber mehrere
# Zeilen umbrechen, endet an der Leerzeile); fehlt sie, der erste Satz des
# ersten Absatzes. Gelistet werden NUR die Commits, die das Update bringt
# (HEAD..origin) – bis 2026-10-30 stand hier ``log origin/<branch> -5``, also
# immer die letzten fuenf, auch bereits eingespielte, und bei mehr als fuenf
# fehlte der Rest ohne Hinweis.

MAX_COMMIT_LISTE = 30     # mehr liest im Popup niemand; der Rest wird beziffert
MAX_BESCHREIBUNG = 240    # Zeichen; ein Satz, kein Absatz

_KURZ_MARKE = "kurz:"
# Git-Trailer (Co-Authored-By, Signed-off-by …) tragen einen Bindestrich im
# Schluessel. "Gemeldet:" oder "Waechter:" sind Fliesstext und bleiben.
_TRAILER = re.compile(r"^[A-Za-z]+(?:-[A-Za-z]+)+:\s")
# Satzende: Punkt/Ausrufe-/Fragezeichen, danach Leerraum und KEIN Kleinbuchstabe
# (sonst endet "z. B. der" nach dem "z.").
_SATZENDE = re.compile(r"[.!?](?=\s+[^a-zäöüß\s]|\s*$)")
# Abkuerzungen, an deren Punkt kein Satz endet (dazu jeder Einzelbuchstabe wie
# in "z. B."). Gesehen: 'meldete nur "Katalog erreichbar" bzw.' als Satz.
_ABKUERZUNGEN = {"bzw", "ggf", "usw", "vgl", "ca", "inkl", "evtl", "nr", "etc",
                 "zzgl", "max", "min", "sog", "bspw", "eg", "ie", "vs"}


def _kuerzen(text: str) -> str:
    text = " ".join(text.split())
    if len(text) <= MAX_BESCHREIBUNG:
        return text
    schnitt = text[:MAX_BESCHREIBUNG].rsplit(" ", 1)[0]
    return schnitt.rstrip(" ,;:-") + " …"


def kurzbeschreibung(text: str) -> str:
    """Ein Satz aus dem Commit-Text (ohne Betreffzeile); leer, wenn es keinen gibt."""
    zeilen = (text or "").replace("\r", "").split("\n")
    # 1) Ausdrueckliche Zeile "Kurz: …" samt Fortsetzungszeilen bis zur Leerzeile
    for i, z in enumerate(zeilen):
        if z.strip().lower().startswith(_KURZ_MARKE):
            teile = [z.strip()[len(_KURZ_MARKE):]]
            for f in zeilen[i + 1:]:
                if not f.strip() or _TRAILER.match(f.strip()):
                    break
                teile.append(f)
            satz = _kuerzen(" ".join(teile))
            if satz:
                return satz
    # 2) Rueckfall: erster Absatz; ist er ein Trailer-Block, gibt es keinen Satz
    absatz: list[str] = []
    for z in zeilen + [""]:
        s = z.strip()
        if s.lower().startswith(_KURZ_MARKE):
            s = ""                 # leere Kurz-Zeile: ihr Absatz zaehlt nicht
        if s:
            absatz.append(s)
            continue
        if absatz:
            break
    if not absatz or all(_TRAILER.match(a) for a in absatz):
        return ""
    fliess = " ".join(absatz)
    if fliess.startswith("- "):
        fliess = fliess[2:]
    for m in _SATZENDE.finditer(fliess):
        wort = re.split(r"[\s(\"']", fliess[:m.start()])[-1]
        if len(wort) <= 1 or wort.lower() in _ABKUERZUNGEN:
            continue
        return _kuerzen(fliess[:m.end()])
    return _kuerzen(fliess)


# Feld- und Satztrenner als Steuerzeichen: Betreff und Text duerfen alles
# enthalten, auch "|" (die alte Zerlegung daran brach bei einem Betreff damit).
# NICHT \x1c-\x1f: Python zaehlt sie zum Leerraum, das strip() in _git frass
# damit beim aeltesten Commit ohne Text die letzten Trenner weg.
_LOG_FORMAT = "--format=%H%x02%s%x02%ai%x02%an%x02%b%x03"


def _commits_zerlegen(log_str: str) -> list[dict]:
    """Ausgabe von ``git log`` mit _LOG_FORMAT -> Liste von Commits."""
    commits = []
    for satz in log_str.split("\x03"):
        felder = satz.lstrip("\n").split("\x02")
        if len(felder) != 5:
            continue
        h, msg, date, author, text = felder
        commits.append({
            "hash": h[:7],
            "hash_voll": h.strip(),
            "message": msg.strip(),
            "beschreibung": kurzbeschreibung(text),
            "date": date.strip()[:16],
            "author": author.strip(),
        })
    return commits


def ausstehende_commits(branch: str) -> dict:
    """Die Commits, die ein Update bringen wuerde, neueste zuerst."""
    bereich = f"HEAD..origin/{branch}"
    _, log_str, _ = _git("log", bereich, f"-{MAX_COMMIT_LISTE}", "--no-merges", _LOG_FORMAT)
    commits = _commits_zerlegen(log_str)
    _, anzahl, _ = _git("rev-list", "--count", "--no-merges", bereich)
    gesamt = int(anzahl) if anzahl.isdigit() else len(commits)
    return {"recent_commits": commits,
            "commits_weitere": max(0, gesamt - len(commits))}


# ─── Aenderungsverlauf (Knopf im Update-Popup) ──────────────────────────────
#
# Die Commit-Liste oben zeigt nur, was ein Update BRINGT – auf einem aktuellen
# Server ist sie leer, und die bisherigen Aenderungen waren nirgends einsehbar
# (gemeldet 2026-10-31). Der Verlauf listet die letzten Commits von
# origin/<branch> (Stand des letzten Fetch der Statuspruefung, hier wird NICHT
# geholt) und markiert je Commit, ob er auf diesem Server schon eingespielt ist.

MAX_VERLAUF = 200


def _web_basis() -> str:
    """https-Adresse des GitHub-Repos aus ``origin``; leer, wenn es keines ist.

    Nur github.com wird umgeschrieben – eine fremde Ablage wuerde mit einer
    geratenen Adresse auf eine falsche Seite verlinken.
    """
    _, url, _ = _git("remote", "get-url", "origin")
    m = re.match(r"^(?:git@github\.com:|ssh://git@github\.com/|https://github\.com/)"
                 r"([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", (url or "").strip())
    return f"https://github.com/{m.group(1)}/{m.group(2)}" if m else ""


def commit_verlauf(limit: int = 50) -> dict:
    """Die letzten ``limit`` Commits (neueste zuerst) mit Kennzeichen "eingespielt"."""
    try:
        limit = max(1, min(int(limit), MAX_VERLAUF))
    except (TypeError, ValueError):
        limit = 50
    _, branch, _ = _git("rev-parse", "--abbrev-ref", "HEAD")
    branch = branch or "master"
    ref = f"origin/{branch}"
    if _git("rev-parse", "--verify", "--quiet", ref)[0] != 0:
        ref = "HEAD"          # kein Remote-Stand bekannt: wenigstens der eigene Verlauf
    rc, log_str, err = _git("log", ref, f"-{limit}", "--no-merges", _LOG_FORMAT)
    if rc != 0:
        return {"ok": False, "error": err or "git log fehlgeschlagen", "commits": []}
    commits = _commits_zerlegen(log_str)
    # Ausstehend = auf origin, aber nicht in HEAD. Ueber die Menge statt je Commit
    # ein merge-base: ein git-Aufruf statt bis zu MAX_VERLAUF.
    _, ausstehend_str, _ = _git("rev-list", "--no-merges", f"HEAD..{ref}")
    ausstehend = set(ausstehend_str.split())
    for c in commits:
        c["eingespielt"] = c["hash_voll"] not in ausstehend
    _, anzahl, _ = _git("rev-list", "--count", "--no-merges", ref)
    gesamt = int(anzahl) if anzahl.isdigit() else len(commits)
    return {"ok": True, "branch": branch, "ref": ref, "web": _web_basis(),
            "commits": commits, "weitere": max(0, gesamt - len(commits))}


def fetch_lokal(branch: str = "") -> tuple[int, str, str]:
    """Der eine ``git fetch`` der Pruefung (Begruendung in check_update)."""
    if not branch:
        _, branch, _ = _git("rev-parse", "--abbrev-ref", "HEAD")
        branch = branch or "master"
    return _git("fetch", "--no-write-fetch-head", "origin", branch, timeout=15)


def _ueber_broker(op: str, timeout: int) -> dict:
    """Programmcode gehoert root (Code-Schutz, D3): holen und anwenden kann nur der Broker.

    Wer und von welcher Adresse reist mit: der Broker sieht sonst nur den Dienst,
    und im Filterprotokoll steht dann eine Verbindung von root ohne Verursacher
    (ECHT 2026-12-04 04:41)."""
    from backend import broker_client
    try:
        from backend import sprache as _sp
        sp = _sp.aktuell() or ""
    except Exception:  # noqa: BLE001
        sp = ""
    try:
        from backend import log_kontext
        k = log_kontext.aktuell()
    except Exception:  # noqa: BLE001 – die Herkunft darf kein Update kosten
        k = {}
    wer = k.get("wer") or "system"
    return broker_client.call_sync(op, {"sprache": sp, "by": wer, "ip": k.get("ip", "")}, user=wer, timeout=timeout)


def check_update() -> dict:
    """Prüft ob Updates verfügbar sind. Führt git fetch aus."""
    # Aktuellen Commit
    _, current_hash, _ = _git("rev-parse", "HEAD")
    _, current_short, _ = _git("rev-parse", "--short", "HEAD")
    _, branch, _ = _git("rev-parse", "--abbrev-ref", "HEAD")
    branch = branch or "master"

    # Remote abrufen (Silent Fetch)
    #
    # ``--no-write-fetch-head``: die Pruefung braucht nur origin/<branch>.
    # ⚠ VORFALL 2026-10-26 (ECHT): der Update-Knopf meldete "Kann nicht zu
    # mehreren Branches vorspulen", der zweite Klick lief durch. git fetch
    # KUERZT FETCH_HEAD zu Beginn und HAENGT am Ende an - laufen zwei Fetches
    # gleichzeitig (Pruefung beim Oeffnen der Pill + Pull des Knopfs), stehen
    # danach zwei Merge-Zeilen darin, und ``pull --ff-only`` bricht ab. Im
    # Sandkasten nachgestellt: 199 von 200 Laeufen. Ohne FETCH_HEAD-Schreiben
    # kann die Pruefung den Pull nicht mehr stoeren - auch nicht einen
    # ``git pull`` aus einem anderen Prozess (Auto-Update per Agent-Shell).
    with _GIT_SPERRE:
        if code_schutz.gesperrt(PROJECT_ROOT):
            r = _ueber_broker("broker.code_holen", 60)
            rc_fetch, fetch_err = (0, "") if r.get("ok") else (1, str(r.get("meldung") or r.get("error") or ""))
        else:
            rc_fetch, _, fetch_err = fetch_lokal(branch)
    if rc_fetch != 0:
        # Auch der Fetch kann an Rechten scheitern: er schreibt .git/FETCH_HEAD.
        return {
            "ok": False,
            "error": _mit_diagnose(f"git fetch fehlgeschlagen: {fetch_err}", fetch_err),
            "current_hash": current_short,
            "branch": branch,
            "has_update": False,
            "commits_behind": 0,
        }

    # Anzahl Commits hinter Remote
    _, behind_str, _ = _git("rev-list", f"HEAD..origin/{branch}", "--count")
    commits_behind = int(behind_str) if behind_str.isdigit() else 0

    latest_info = {}
    if commits_behind > 0:
        latest_info = ausstehende_commits(branch)

    return {
        "ok": True,
        "has_update": commits_behind > 0,
        "commits_behind": commits_behind,
        # Herkunft der Spitze, die ein Update uebernaehme (H1). "fehlt" heisst:
        # apply_update wird sie ablehnen.
        "signatur": signatur_status(f"origin/{branch}") if commits_behind > 0 else "",
        "current_hash": current_short,
        "current_hash_full": current_hash,
        "branch": branch,
        **latest_info,
    }


# ─── Gepufferter Status fuer die Versions-Pille ─────────────────────────────
#
# Die Pille steht auf JEDER Seite. Bis 2026-12-07 merkte sich der Browser das
# Ergebnis 15 min und fragte offene Seiten nur alle 30 min nach – damit nicht
# jeder Seitenwechsel einen ``git fetch`` ausloest. Folge (gemeldet 2026-12-07,
# „die Pille wird nicht mehr zuverlaessig gruen oder rot“): nach einem Update,
# einem Reset auf DEV oder einem Push zeigte sie bis zu einer halben Stunde
# den alten Stand – rot auf einem aktuellen Server, gruen trotz neuem Commit.
# Jetzt fragt die Seite immer, und der Puffer haelt den git-Server fern:
# hoechstens ein Abruf je STATUS_FRIST_S, und ein geaenderter HEAD (Update,
# Reset) verwirft den Puffer sofort.

STATUS_FRIST_S = 120.0
_PUFFER_SPERRE = threading.Lock()
_puffer: dict = {}


def status_gepuffert(frist_s: float | None = None) -> dict:
    """Update-Status, hoechstens ``frist_s`` Sekunden alt (Vorgabe STATUS_FRIST_S).

    ``frist_s=0`` holt immer neu (Popup geoeffnet, „Erneut pruefen“) und
    erneuert dabei den Puffer. Ein Fehlschlag wird NICHT gepuffert – sonst
    stuende ein voruebergehender Netzfehler zwei Minuten lang in der Pille.
    Die Sperre umfasst den Abruf: gleichzeitige Seiten warten auf EINEN Fetch
    und bekommen dessen Ergebnis, statt je einen eigenen zu starten."""
    frist = STATUS_FRIST_S if frist_s is None else frist_s
    with _PUFFER_SPERRE:
        _, head, _ = _git("rev-parse", "HEAD")
        p = _puffer.get("stand")
        jetzt = time.monotonic()
        # Frist 0 verfehlt die Bedingung von selbst (0 <= alter < 0).
        if (p and head and p["head"] == head
                and 0 <= jetzt - p["zeit"] < frist):
            return dict(p["erg"])
        erg = check_update()
        if erg.get("ok") and head:
            _puffer["stand"] = {"head": head, "zeit": jetzt, "erg": dict(erg)}
        else:
            _puffer.pop("stand", None)
        return dict(erg)


def _selbsttest(branch: str) -> list[str]:
    """Den Stand auf GitHub holen und pruefen, ohne den Arbeitsbaum anzufassen.

    Leer = einspielen. Das gilt auch, wenn der Test nicht LAUFEN konnte (kein Netz,
    fremde Signatur, abweichende Historie): dafuer hat der Pull danach die
    passende Meldung, eine zweite von hier wuerde sie verdecken. Ein Stand ohne
    gueltige Signatur wird gar nicht erst gelesen.

    Der Pull holt danach selbst noch einmal – die Signaturpruefung muss in ihm
    sitzen (BSI H1). Kommt in diesen Sekunden ein weiterer Commit dazu, ist er
    ungeprueft; das ist der Stand von vorher, nicht schlechter."""
    rc, _, _ = _git("fetch", "origin", branch, timeout=60)
    if rc != 0 or signatur_status("FETCH_HEAD") == "fehlt":
        return []
    rc, rev, _ = _git("rev-parse", "-q", "--verify", "FETCH_HEAD^{commit}")
    if rc != 0 or _git("merge-base", "--is-ancestor", "HEAD", rev)[0] != 0:
        return []

    def dateien(stand: str) -> dict:
        orte = [o for o in update_selbsttest.ORTE if _git("cat-file", "-e", f"{stand}:{o}")[0] == 0]
        if not orte:
            return {}
        vor = code_schutz.git_optionen(PROJECT_ROOT) if code_schutz.gesperrt(PROJECT_ROOT) else []
        r = subprocess.run(["git", *vor, "archive", "--format=tar", stand, "--", *orte],
                           cwd=PROJECT_ROOT, capture_output=True, timeout=60, env=_git_umgebung())
        if r.returncode != 0:
            raise RuntimeError(r.stderr.decode("utf-8", "replace")[-200:])
        return update_selbsttest.aus_archiv(r.stdout)

    try:
        return update_selbsttest.neue_maengel(dateien(rev), lambda: dateien("HEAD"))
    except Exception as e:  # noqa: BLE001 – ein kaputter Test darf kein Update sperren
        print(f"[Update] Selbsttest konnte nicht laufen: {e}", flush=True)
        return []


def _stash_count() -> int:
    """Anzahl der vorhandenen Stash-Einträge (locale-unabhängig)."""
    rc, out, _ = _git("stash", "list")
    if rc != 0 or not out:
        return 0
    return len(out.splitlines())


def _konfliktdateien() -> list[str]:
    """Pfade mit ungeloestem Konflikt im Index (locale-unabhaengig, -z gegen Quoting)."""
    rc, out, _ = _git("diff", "--name-only", "--diff-filter=U", "-z")
    if rc != 0 or not out:
        return []
    return [p for p in out.split("\0") if p.strip()]


# Dateien, die der Server SELBST erzeugt und die deshalb nicht versioniert
# sind. Vor einem Pull wird eine noch verfolgte Fassung zurueckgesetzt - siehe
# die ausfuehrliche Begruendung in apply_update().
_ERZEUGTE_DATEIEN = (
    "ai-mouse/src/AiMouse/Configuration/Vorgaben.cs",
)


def apply_update(vor_pull=None) -> dict:
    """Führt git pull aus. Lokal geänderte Dateien werden per stash/pop bewahrt.

    ``vor_pull(vorher_commit) -> dict``: Sicherung vor dem Pull (Rueckweg,
    ``backend/broker/rueckweg.py``). Der Broker gibt sie selbst mit; im Dienst
    ohne Code-Schutz legt sie der Broker ueber ``broker.rueckweg_sichern`` an –
    die Ablage gehoert root.

    Unter ``_GIT_SPERRE``: zwei Updates (zwei Reiter) oder Update + Pruefung
    duerfen nicht gleichzeitig holen - siehe Vorfall in check_update()."""
    with _GIT_SPERRE:
        if code_schutz.gesperrt(PROJECT_ROOT):
            # Erste Sicherung kopiert data/ ganz (ECHT 5,7 GB) – daher mehr als 300 s
            r = _ueber_broker("broker.code_update", 900)
            # Ein Fehler VOR der Op (Broker weg) kommt ohne "output" – die
            # Oberflaeche erwartet beide Felder.
            return {"output": "", "error": "", **r} if not r.get("ok") else r
        if vor_pull is None and os.geteuid() != 0:
            vor_pull = _rueckweg_ueber_broker
        return _apply_update_gesperrt(vor_pull)


def _rueckweg_ueber_broker(vorher: str) -> dict:
    """Sicherung vor dem Pull ueber den Broker (Dienst ohne Code-Schutz). Den Stand
    liest der Broker selbst; ``vorher`` reist nicht mit."""
    return _ueber_broker("broker.rueckweg_sichern", 900)


def _apply_update_gesperrt(vor_pull=None) -> dict:
    # Aktuellen Branch ermitteln (für gezieltes Pull ohne Upstream-Tracking)
    _, branch, _ = _git("rev-parse", "--abbrev-ref", "HEAD")
    branch = branch or "master"

    # Ungeloester Konflikt aus einem frueheren Lauf? Dann scheitern stash UND
    # pull mit einer Git-Meldung, die nicht sagt, was zu tun ist ("Pullen ist
    # nicht moeglich, weil Sie nicht zusammengefuehrte Dateien haben"). Hier
    # wird NICHT selbst aufgeloest: woher der Konflikt stammt und ob der Stash
    # dazu noch existiert, weiss dieser Lauf nicht.
    vorab = _konfliktdateien()
    if vorab:
        return {"ok": False, "konflikt": vorab,
                "error": KONFLIKT_HINWEIS + "\n\n" + "\n".join(vorab[:20])}

    # Neuen Stand pruefen, solange noch nichts angefasst ist (Haertung, Punkt 118).
    maengel = _selbsttest(branch)
    if maengel:
        rest = len(maengel) - update_selbsttest.MAX_MELDUNGEN
        liste = maengel[:update_selbsttest.MAX_MELDUNGEN] + ([f"… und {rest} weitere"] if rest > 0 else [])
        print("[Update] Selbsttest nicht bestanden: " + " | ".join(liste), flush=True)
        return {"ok": False, "selbsttest": maengel, "output": "",
                "error": SELBSTTEST_HINWEIS + "\n\n" + "\n".join(liste)}

    # Rueckweg (Haertung, Abschnitt Betrieb): vorigen Stand und data/ sichern,
    # solange noch nichts angefasst ist. Ohne Sicherung wird NICHT eingespielt.
    rueckweg = ""
    if vor_pull is not None:
        _, kopf, _ = _git("rev-parse", "HEAD")
        try:
            r = vor_pull(kopf.strip())
        except Exception as e:  # noqa: BLE001 – der Grund gehoert in die Oberflaeche
            r = {"ok": False, "error": str(e)}
        if not r.get("ok"):
            grund = str(r.get("error") or r.get("meldung") or "unbekannter Fehler")[:600]
            if r.get("fassung"):
                print(f"[Update] Neue Fassung verworfen: {grund}", flush=True)
                return {"ok": False, "fassung": r["fassung"], "output": "", "error": FASSUNG_HINWEIS + "\n\n" + grund}
            print(f"[Update] Sicherung vor dem Update gescheitert: {grund}", flush=True)
            return {"ok": False, "rueckweg": "fehlt", "output": "", "error": RUECKWEG_HINWEIS + "\n\n" + grund}
        rueckweg = str(r.get("name") or "")

    # 0. ERZEUGTE Dateien zuruecksetzen, BEVOR gestasht wird.
    #
    # ⚠ GEMESSEN AM 2026-09-15, und der Befund ist die Begruendung: eine Datei,
    # die hier VERFOLGT und lokal GEAENDERT ist und im eingehenden Commit aus
    # dem Index faellt, laesst `stash pop` mit einem ungelosten Konflikt
    # zurueck (`DU`, aendern/loeschen). Der Dienst startet zwar - es entstehen
    # keine Konfliktmarker -, aber **jeder weitere Pull scheitert**, bis jemand
    # den Konflikt von Hand aufloest. Genau dieser Zustand hat ECHT am
    # 2026-08-30 handlungsunfaehig gemacht, und der Betreiber kann ihn ohne
    # fremde Hilfe nicht einmal SEHEN: sein Update meldet Erfolg.
    #
    # Betroffen ist `Vorgaben.cs` (Marke, Akzent, Adresse der AI-Maus): sie
    # wird vor JEDEM Bau neu geschrieben und steht seit dem 2026-09-15 in der
    # .gitignore. Das Zuruecksetzen ist verlustfrei - die Hauswerte schreibt
    # der naechste Bau ohnehin aus dem Branding des Servers.
    #
    # Nach der Migration laeuft die Schleife ins Leere (die Datei ist dann
    # nicht mehr verfolgt, `ls-files` liefert nichts). Sie bleibt trotzdem
    # stehen: ein Server, der diesen Commit erst spaeter zieht, braucht sie -
    # und ein zweiter Eintrag kostet nichts.
    for _erzeugt in _ERZEUGTE_DATEIEN:
        rc, aus, _ = _git("ls-files", "--error-unmatch", _erzeugt)
        if rc == 0 and aus.strip():
            _git("checkout", "--", _erzeugt)

    # 1. Lokale Änderungen stashen – verhindert Merge-Konflikte bei data/-Dateien
    #    Locale-unabhängig: Stash-Anzahl vor/nach push vergleichen statt den
    #    lokalisierten Git-Text ("No local changes to save" / "Keine lokalen
    #    Änderungen zum Speichern") zu parsen.
    count_before = _stash_count()
    _git("stash", "push", "-m", "jarvis-auto-pre-update")
    stashed = _stash_count() > count_before

    # Stand VOR dem Pull merken - nur so laesst sich hinterher feststellen,
    # WAS sich geaendert hat (siehe broker_betroffen unten).
    _, vorher_hash, _ = _git("rev-parse", "HEAD")

    # 2. Pull (mit explizitem Branch – funktioniert auch ohne Upstream-Tracking)
    #    Mit Anker prueft der Pull selbst die Signatur der Spitze (H1).
    #
    #    ``--ff-only``: ein Server committet nie, ein Update ist also immer ein
    #    Vorspulen. GEMESSEN AM 2026-09-30 auf ECHT: nach dem Umschreiben der
    #    Historie (Echtwerte -> Platzhalter) stand ECHT 511 voraus / 513 hinterher;
    #    der Merge-Pull haette in ueber 30 Dateien Konflikte hinterlassen und jeder
    #    weitere Pull waere gescheitert. So wird abgelehnt, HEAD bleibt stehen.
    sig_opt = _signatur_optionen()
    rc, out, err = _git(*sig_opt, "pull", "--ff-only", "origin", branch, timeout=60)
    if rc != 0:
        # Pull fehlgeschlagen → Stash sofort zurückspielen
        if stashed:
            _git("stash", "pop")
        # Abgelehnt wegen der Herkunft? Git sagt das auf Englisch und je nach
        # Fall anders ("does not have a GPG signature", "untrusted", "No
        # principal matched") – deshalb am geholten Stand nachpruefen statt
        # Texte zu raten.
        if sig_opt and signatur_status("FETCH_HEAD") == "fehlt":
            return {"ok": False, "signatur": "fehlt",
                    "error": SIGNATUR_HINWEIS + "\n\n" + (err or out)[-400:],
                    "output": out}
        # Nicht vorspulbar: HEAD ist kein Vorfahre des geholten Stands.
        if _git("rev-parse", "-q", "--verify", "FETCH_HEAD")[0] == 0 and \
                _git("merge-base", "--is-ancestor", "HEAD", "FETCH_HEAD")[0] == 1:
            return {"ok": False, "historie": "abweichend",
                    "error": HISTORIE_HINWEIS + "\n\n" + (err or out)[-400:],
                    "output": out}
        # NIE leer zurueckgeben, sonst zeigt das Frontend nur "Unbekannter Fehler".
        roh = err or out or f"git pull fehlgeschlagen (Code {rc}, keine Ausgabe)"
        return {"ok": False, "error": _mit_diagnose(roh, err, out), "output": out}

    # 3. Stash zurückspielen
    #
    # ⚠ VORFALL 2026-10-02 (ECHT): ein Pop mit Konflikt liess den Index mit
    # einem ungeloesten Eintrag zurueck (`UU frontend/userchat.html`), das
    # Update meldete trotzdem Erfolg – und JEDER weitere Pull scheiterte, bis
    # jemand von Hand aufloeste. Bei einem Konflikt gilt deshalb der NEUE
    # Stand: `stash pop` verwirft den Stash bei Konflikt nicht, die lokale
    # Fassung bleibt also verlustfrei gesichert. Danach den Index leeren, damit
    # die sauber zurueckgespielten Dateien wie im Regelfall nur im
    # Arbeitsbaum liegen (pop staged sie bei einem Konflikt).
    pop_note = ""
    nacharbeit = None
    if stashed:
        pop_rc, pop_out, pop_err = _git("stash", "pop")
        if pop_rc != 0:
            konflikt = _konfliktdateien()
            if konflikt:
                _git("checkout", "HEAD", "--", *konflikt)
                _git("reset", "-q")
                rest = _konfliktdateien()
                nacharbeit = {"dateien": konflikt,
                              "gesichert": _stash_count() > count_before,
                              "ungeloest": rest}
                pop_note = ("\n⚠ " + NACHARBEIT_HINWEIS + "\n" + "\n".join(konflikt[:20]))
                if rest:
                    pop_note += "\n⚠ " + KONFLIKT_HINWEIS
            else:
                pop_note = ("\n⚠ Lokale Änderungen konnten nicht automatisch wiederhergestellt "
                            "werden: " + _mit_diagnose(pop_err, pop_err, pop_out))

    erg = {"ok": True, "output": out + pop_note,
           "broker_betroffen": _broker_betroffen(vorher_hash)}
    if rueckweg:
        erg["rueckweg"] = rueckweg
    if nacharbeit:
        erg["nacharbeit"] = nacharbeit
    return erg


# Dazu die Module, die als root AUS DER BROKER-KOPIE laufen (Timer/Drop-ins
# rufen /usr/local/lib/jarvis-broker/backend/<datei>): ohne Broker-Neustart
# bliebe dort der alte Stand (2026-11-24 beim E-Mail-Versand gefunden – fuer
# ueberwachung.py und aide_abgleich.py galt die Luecke schon vorher).
# Die Uebersetzungen liegen ebenfalls in der Broker-Kopie (Mailtexte in der
# Oberflaechensprache, broker_installieren.sh).
#
# ⚠ DAS IST NUR DER FESTE GRUNDBESTAND (Dateien, die kein Import verraet:
# Shell-Skripte, Uebersetzungen, und die Module, die Timer DIREKT aus der Kopie
# starten). Welche Backend-Module der Broker-Prozess sonst laedt, leitet
# ``_broker_module`` seit 2026-12-01 aus den Importen ab – vorher stand hier eine
# gepflegte Liste, und ihr fehlten 13 vom Broker direkt importierte Module
# (darunter lauf_tmp.py: daraus baut der Broker die Wurzel jedes Shell-Laufs;
# so lief 82669d49 auf ECHT ohne wirksame Shell-Wurzel).
_BROKER_PFADE = ("backend/broker/", "start_jarvis_root.sh", "deploy/security/",
                 "backend/mail_meldung.py", "backend/ueberwachung.py", "backend/aide_abgleich.py",
                 "backend/eigene_dateien.py", "backend/herkunft.py",
                 # Neue SDK-Fassung fuer den AI-Maus-Bau: mit Code-Schutz tauscht sie
                 # nur der Broker, und nur beim Start (backend/broker/aimaus_sdk.py)
                 "deploy/ai_mouse_pruefsummen.txt",
                 # Daraus baut der Broker das signierte Paket (backend/broker/erweiterung.py)
                 "browser-addon/",
                 "frontend/js/i18n.js", "frontend/js/i18n_fr.js", "frontend/js/i18n_nl.js")


def _broker_module(wurzel=None) -> set:
    """Backend-Module, die der Root-Broker aus SEINER Kopie laedt – abgeleitet
    aus den Importen, nicht gepflegt.

    Die Regel (gemessen 2026-12-01: 22 Module):
      1. alles, was ``backend/broker/*.py`` importiert – auf JEDER Ebene, auch in
         Funktionen: diese Dateien laufen im Broker;
      2. davon auch die Importe IN Funktionen, eine Ebene tief – der Broker ruft
         genau diese Funktionen (z.B. sandbox_guard -> config);
      3. fuer alles Weitere nur Importe auf MODULEBENE, transitiv – die laedt
         Python beim Import zwingend. Tiefere Funktions-Importe sind
         Backend-Pfade: ueber sie fuehrt der Abschluss sonst ueber config ->
         llm_standort -> … nach main.py, und JEDES Update startete den Broker.
    Rueckgabe: Pfade relativ zur Wurzel (``backend/lauf_tmp.py``). Ein Fehler
    WIRFT – der Aufrufer entscheidet fail-closed (Broker neu starten)."""
    import ast as _ast
    wurzel = Path(wurzel or PROJECT_ROOT)
    broker_dir = (wurzel / "backend" / "broker").resolve()

    def _pfad(name):
        for kand in (wurzel / (name.replace(".", "/") + ".py"),
                     wurzel / name.replace(".", "/") / "__init__.py"):
            if kand.is_file():
                return kand.resolve()
        return None

    def _importe(datei, nur_modulebene):
        baum = _ast.parse(datei.read_text(encoding="utf-8"))
        if nur_modulebene:
            knoten, stapel = [], list(baum.body)
            while stapel:
                k = stapel.pop()
                if isinstance(k, (_ast.FunctionDef, _ast.AsyncFunctionDef, _ast.ClassDef)):
                    continue
                knoten.append(k)
                for feld in ("body", "orelse", "finalbody"):
                    stapel.extend(x for x in getattr(k, feld, []) or [] if isinstance(x, _ast.stmt))
                for h in getattr(k, "handlers", []) or []:
                    stapel.extend(h.body)
        else:
            knoten = list(_ast.walk(baum))
        out = set()
        for k in knoten:
            namen = []
            if isinstance(k, _ast.ImportFrom) and k.module and (
                    k.module == "backend" or k.module.startswith("backend.")):
                namen = [(k.module + "." + a.name, k.module) for a in k.names]
            elif isinstance(k, _ast.Import):
                namen = [(a.name, None) for a in k.names if a.name.startswith("backend.")]
            for voll, paket in namen:
                ziel = _pfad(voll) or (_pfad(paket) if paket else None)
                # Verzeichnis vergleichen, nicht Teilstring: "backend/broker"
                # steckt auch in "backend/broker_client.py".
                if ziel and ziel.name != "__init__.py" and ziel.parent != broker_dir:
                    out.add(ziel)
        return out

    stufe1 = set()
    for d in sorted(broker_dir.glob("*.py")):
        stufe1 |= _importe(d, nur_modulebene=False)
    menge = set(stufe1)
    for d in stufe1:
        menge |= _importe(d, nur_modulebene=False)
    offen = list(menge)
    while offen:
        d = offen.pop()
        for q in _importe(d, nur_modulebene=True):
            if q not in menge:
                menge.add(q)
                offen.append(q)
    basis = wurzel.resolve()
    return {q.relative_to(basis).as_posix() for q in menge}


def _broker_ausloeser() -> tuple:
    """Fester Grundbestand + abgeleitete Broker-Module. ``None``, wenn sich die
    Ableitung nicht rechnen laesst (Aufrufer: fail-closed neu starten)."""
    try:
        return _BROKER_PFADE + tuple(sorted(_broker_module()))
    except Exception as e:  # noqa: BLE001
        print(f"[Update] Broker-Module nicht ableitbar ({e}) – Broker wird neu gestartet",
              flush=True)
        return None


def _broker_betroffen(vorher_hash: str) -> bool:
    """Hat der Pull ``backend/broker/*`` angefasst?

    ⚠ DER FALLSTRICK, DEN DIESE FUNKTION SCHLIESST: Der Root-Broker ist ein
    EIGENER Prozess mit einer EIGENEN Kopie von ``backend/broker/*``. Die
    Update-Pille startete bisher ausschliesslich ``jarvis.service`` neu - der
    Broker lief danach mit ALTEM Code weiter, und jede neu hinzugekommene Op
    antwortete ``502 unbekannte Op``. Im Register steht das seit Langem als
    Deploy-Fallstrick; ausgerechnet der automatische Update-Weg hat es nie
    beruecksichtigt. Ein Server, der ueber die Pille aktualisiert, bekam damit
    stillschweigend einen halben Stand.

    Fail-closed in die SICHERE Richtung: laesst sich der Vergleich nicht
    fuehren (kein alter Hash, git antwortet nicht), wird der Broker
    vorsichtshalber MIT neu gestartet. Ein Neustart zu viel kostet ein paar
    Sekunden, ein vergessener kostet eine unerklaerliche Fehlfunktion.
    """
    if not vorher_hash:
        return True
    rc, out, _ = _git("diff", "--name-only", vorher_hash, "HEAD", timeout=30)
    if rc != 0:
        return True
    # ⚠ NICHT NUR backend/broker/: der Broker fuehrt beim START auch
    # start_jarvis_root.sh und deploy/security/* aus (Haertung, SSH-Erneuerung,
    # Node-Automatik) und ruft deploy/security/* in seinen Ops (Fernzugang).
    # ECHT 2026-10-06: ein Update brachte die Node-Automatik in beide Dateien,
    # der Broker lief trotzdem mit der alten Kopie weiter.
    ausloeser = _broker_ausloeser()
    if ausloeser is None:
        return True
    return any(z.strip().startswith(ausloeser) for z in out.splitlines())


def restart_service_delayed(delay_sec: float = 2.0, context: str = "Auto-Update angewendet",
                           auch_broker: bool = False, rueckweg: str = ""):
    """Startet den Service nach delay_sec Sekunden neu (in einem Thread, via Root-Broker).

    ``auch_broker=True`` startet ZUERST den Root-Broker neu - noetig, sobald ein
    Update ``backend/broker/*`` angefasst hat (siehe ``_broker_betroffen``).

    ⚠ ZUR REIHENFOLGE: erst der Broker, dann das Backend. Andersherum liefe das
    frisch gestartete Backend gegen einen Broker mit altem Code.

    ⚠ DER SELBSTNEUSTART SIEHT WIE EIN FEHLER AUS UND IST KEINER: der Broker
    fuehrt den Befehl aus und beendet sich dabei selbst, die Antwort erreicht
    uns also oft nicht mehr. Der Auftrag liegt zu diesem Zeitpunkt bereits bei
    systemd. Deshalb wird der Rueckgabewert NICHT als Erfolgskriterium genommen
    - gewartet wird auf den neuen Socket.

    context: informativer Ausloeser fuers Broker-Audit (Standard: Auto-Update).

    ``rueckweg``: Name der Sicherung vor diesem Update. Dann startet der Broker
    neu (``broker.rueckweg_neustart``): Dienst stoppen, ``data/`` bei GESTOPPTEM
    Dienst ein zweites Mal sichern, mit dem neuen Stand starten. Kennt der Broker
    die Op nicht, bleibt es beim gewoehnlichen Neustart – die Sicherung ist dann
    die vor dem Pull bei laufendem Dienst."""
    def _do():
        time.sleep(delay_sec)
        from backend import broker_client
        if auch_broker:
            # Pfade aus _BROKER_PFADE, nicht abgetippt: ECHT 2026-10-12 nannte
            # die Zeile "backend/broker/*", geaendert war start_jarvis_root.sh.
            # "betroffen" statt "geaendert": _broker_betroffen startet auch
            # fail-closed neu, wenn sich der Vergleich nicht fuehren laesst.
            print(f"[Update] Broker-Teil betroffen ({', '.join(_BROKER_PFADE)} oder ein "
                  "vom Broker geladenes Modul, siehe _broker_module) – "
                  "starte den Root-Broker mit neu (sonst bleibt er auf altem "
                  "Code).", flush=True)
            try:
                broker_client.systemctl_sync("restart", "jarvis-broker.service",
                                             user="system", context=context)
            except Exception as e:                            # noqa: BLE001
                print(f"[Update] Broker-Neustart: {e} (erwartbar – er beendet "
                      f"sich dabei selbst)", flush=True)
            # Auf den neuen Socket warten. Der Bootstrap startet erst x11vnc und
            # websockify; wer sofort danach eine Op ruft, bekommt 502 und sucht
            # den Fehler im Code (Register).
            sock = getattr(broker_client, "SOCKET_PATH", "/run/jarvis-broker.sock")
            for _ in range(40):
                time.sleep(1)
                if os.path.exists(sock):
                    break
            else:
                print("[Update] ⚠ Der Broker-Socket ist nach 40 s nicht da – "
                      "der Neustart von jarvis.service laeuft trotzdem.", flush=True)
        if rueckweg:
            res = broker_client.call_sync("broker.rueckweg_neustart", {"name": rueckweg, "by": "system"},
                                          user="system", timeout=30)
            if res.get("ok"):
                return
            print(f"[Update] Neustart mit Abschluss der Sicherung nicht möglich "
                  f"({res.get('error') or res.get('decision')}) – gewöhnlicher Neustart", flush=True)
        res = broker_client.systemctl_sync("restart", "jarvis.service", user="system", context=context)
        if not res.get("ok"):
            print(f"[Update] Neustart via Broker fehlgeschlagen: {res.get('error') or res.get('stderr')}", flush=True)
    threading.Thread(target=_do, daemon=True).start()
