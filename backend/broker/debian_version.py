"""Bereitschaft fuer die naechste Debian-Hauptversion (Einstellungen -> Paket-Updates
und Integritaet -> Debian-Version). LIEST NUR – ein Upgrade gibt es hier noch nicht.

Auftrag des Betreibers (2026-12-23): der Wechsel auf Debian 14 soll spaeter ueber die
Einstellungen gehen. Bis Debian 14 erschienen und mit Jarvis erprobt ist, zeigt die Seite
je Punkt, was noch fehlt; der Upgrade-Knopf bleibt gesperrt (``UPGRADE_GEBAUT``).

Messregeln:
  - Welche Version die naechste ist, sagt ``distro-info-data`` (Version -> Codename). Das
    Datum dort kann GEPLANT sein und zaehlt deshalb nur, wenn keine Quelle etwas anderes
    sagt: Debian traegt ``Version:`` in die Kopfdatei erst bei der Veroeffentlichung ein,
    vorher steht dort ``Suite: testing`` (gemessen 2026-12-23). Ein eigener Spiegel
    (aptly) nennt beides nicht – dort entscheidet das Datum.
  - Ob eine Quelle die naechste Version anbietet, prueft ``apt-get update`` in einem
    Wegwerf-Verzeichnis mit umgeschriebenem Codenamen. So gelten Zugang (mTLS), Proxy
    und SIGNATUR genau wie im Betrieb; geladen werden nur die Kopfdateien.
  - Was der Server nicht messen kann (Freigabe eines Herstellers, Snapshot), ist ein
    HINWEIS und nie "ok". Was sich nicht messen liess, ist "unklar" und nie "ok".

Die Pruefung nimmt keine Angaben des Aufrufers entgegen: root fragt nur Adressen ab, die
ohnehin in den Paketquellen stehen. Ergebnis nur im Speicher des Brokers.
"""
from __future__ import annotations

import csv
import math
import os
import re
import shutil
import tempfile
import threading
import time
from datetime import date
from pathlib import Path

from backend.broker import paketquelle as pq

# Das Upgrade selbst entsteht erst mit dem Einfrieren von Debian 14 (Betreiber
# 2026-12-23). Solange False, ist der Knopf gesperrt – auch wenn alle Punkte gruen sind.
UPGRADE_GEBAUT = False
# Versionen, mit denen Jarvis nachweislich erprobt ist (Wegwerf-VM, dann Teststand)
ERPROBT: frozenset = frozenset()
# Python je Debian-Version (packages.debian.org, 2026-12-23). Fehlt eine, ist der Punkt "unklar".
PYTHON_JE_VERSION = {13: "3.13", 14: "3.14"}

DISTRO_CSV = "/usr/share/distro-info/debian.csv"
DEBIAN_VERSION = "/etc/debian_version"
NEUSTART = "/run/reboot-required"
CPUINFO = "/proc/cpuinfo"
SYS_BLOCK = "/sys/block"
LOCK_SKRIPT = Path(__file__).resolve().parents[2] / "deploy" / "lock_erneuern.py"
# Merkmale der Prozessorstufe x86-64-v2 (Namen aus /proc/cpuinfo)
CPU_V2 = ("cx16", "lahf_lm", "popcnt", "sse4_1", "sse4_2", "ssse3")
PROBE_TIMEOUT = 120
INDEX_MAX_TAGE = 7
BOOT_GB = 1
# Platz neben den Paketen: Python-Umgebung neu bauen (gemessen 2,6 GB) plus Luft
RESERVE_GB = 5
MIN_ABSTAND_S = 20
_ALTE_KERNEL = re.compile(r"^linux-(image|headers|kbuild|modules)-")
_NETZFEHLER = re.compile(r"Could not (resolve|connect|handshake)|Temporary failure|timed out|"
                         r"Connection (refused|failed|reset)|Network is unreachable|Cannot initiate", re.I)

_sperre = threading.Lock()
_letzte: dict | None = None


# ── Welche Version ist die naechste? ─────────────────────────────────────────

def _os_release() -> dict:
    felder = {}
    for z in (pq._lesen(pq.OS_RELEASE) or "").splitlines():
        if "=" in z:
            k, v = z.split("=", 1)
            felder[k.strip()] = v.strip().strip('"')
    return felder


def _datum(text) -> date | None:
    try:
        return date.fromisoformat(str(text or "").strip())
    except ValueError:
        return None


def versionen() -> dict:
    """Laufende und naechste Version; ``naechste`` ist None, wenn unbekannt."""
    osr = _os_release()
    try:
        haupt = int(osr.get("VERSION_ID", "").split(".")[0])
    except ValueError:
        haupt = 0
    erg = {"haupt": haupt, "codename": osr.get("VERSION_CODENAME", ""),
           "version": (pq._lesen(DEBIAN_VERSION) or "").strip()[:20] or str(haupt or ""),
           "bis": "", "bis_lts": "", "naechste": None}
    for z in csv.DictReader((pq._lesen(DISTRO_CSV) or "").splitlines()):
        nr = (z.get("version") or "").strip()
        if not nr.isdigit() or not haupt:
            continue
        if int(nr) == haupt:
            erg["bis"], erg["bis_lts"] = z.get("eol") or "", z.get("eol-lts") or ""
        elif int(nr) == haupt + 1 and re.fullmatch(r"[a-z]{2,30}", z.get("series") or ""):
            erg["naechste"] = {"haupt": int(nr), "codename": z["series"], "datum": z.get("release") or ""}
    return erg


# ── Quellen umschreiben und pruefen ──────────────────────────────────────────

def _ziel_suite(suite: str, alt: str, neu: str) -> str:
    """``trixie-security`` -> ``forky-security``; '' = haengt nicht an der Version."""
    m = re.fullmatch(re.escape(alt) + r"([-/].*)?", suite) if alt else None
    return neu + (m.group(1) or "") if m else ""


def _abschnitte(text: str) -> list[list[tuple[str, list[str]]]]:
    """deb822: je Abschnitt (Feldname, Zeilen) samt Fortsetzungszeilen, ohne Kommentare."""
    erg = []
    for block in re.split(r"\n[ \t]*\n", text):
        felder: list[tuple[str, list[str]]] = []
        for z in block.splitlines():
            if z.startswith("#") or not z.strip():
                continue
            if z[:1].isspace():
                if felder:
                    felder[-1][1].append(z)
            elif ":" in z:
                felder.append((z.split(":", 1)[0].strip().lower(), [z]))
        if felder:
            erg.append(felder)
    return erg


def _wert(felder, name: str) -> list[str]:
    for k, zeilen in felder:
        if k == name:
            return " ".join([zeilen[0].split(":", 1)[1]] + zeilen[1:]).split()
    return []


def umschreiben(pfad: str, text: str | None, alt: str, neu: str) -> tuple[str, list[dict]]:
    """Quelldatei fuer die naechste Version: (Text der Probe, gepruefte Paare). Nur aktive
    Eintraege, deren Suite am Codenamen haengt – alles andere bleibt beim Wechsel gleich."""
    paare: list[dict] = []
    aus: list[str] = []

    def paar(uri, suite, ziel):
        if not any(p["uri"] == uri and p["ziel"] == ziel for p in paare):
            paare.append({"uri": uri, "suite": suite, "ziel": ziel})

    if not pfad.endswith(".sources"):
        for z in (text or "").splitlines():
            m = re.match(r"^\s*deb\s+(\[[^\]]*\]\s+)?(\S+)\s+(\S+)(\s.*)?$", z)
            ziel = _ziel_suite(m.group(3), alt, neu) if m else ""
            if ziel:
                aus.append("deb %s%s %s%s" % (m.group(1) or "", m.group(2), ziel, m.group(4) or ""))
                paar(m.group(2), m.group(3), ziel)
        return ("\n".join(aus) + "\n" if aus else ""), paare
    for felder in _abschnitte(text or ""):
        if (_wert(felder, "enabled") or ["yes"])[0].lower() in ("no", "false", "0"):
            continue
        if "deb" not in (_wert(felder, "types") or ["deb"]):
            continue
        ziele = [(s, z) for s in _wert(felder, "suites") if (z := _ziel_suite(s, alt, neu))]
        if not ziele:
            continue
        zeilen = ["Types: deb", "Suites: " + " ".join(z for _, z in ziele)]
        for k, original in felder:
            if k not in ("types", "suites", "enabled"):
                zeilen += original
        aus.append("\n".join(zeilen) + "\n")
        for uri in _wert(felder, "uris"):
            for s, z in ziele:
                paar(uri, s, z)
    return "\n".join(aus), paare


def _listenname(uri: str, suite: str) -> str:
    """Name der Kopfdatei wie apt ihn bildet (URItoFileName): ohne Schema und Zugang,
    Sonderzeichen als %xx, ``/`` als ``_``."""
    rest = re.sub(r"^[a-z0-9+.-]+://", "", uri, flags=re.I)
    kopf, _, pfad = rest.partition("/")
    rest = kopf.rsplit("@", 1)[-1] + "/" + pfad
    rest = rest.rstrip("/") + "/dists/" + suite + "/"
    return "".join("%%%02x" % ord(c) if c in '\\|{}[]<>"^~_=!@#$%^&*' else c for c in rest).replace("/", "_")


def anzeige_adresse(uri: str) -> str:
    """Adresse ohne Zugangsdaten (``https://benutzer:wort@host/``) fuer Anzeige und Antwort."""
    return re.sub(r"//[^/@]*@", "//", uri)[:200]


def _kopf(text: str) -> dict:
    felder = {}
    for z in text.splitlines():
        if z.startswith((" ", "MD5Sum:", "SHA256:")):
            break
        m = re.match(r"^(Origin|Suite|Codename|Version): *(.*)$", z)
        if m:
            # "suite" traegt schon den Namen aus der Quelldatei
            felder["suite_kopf" if m.group(1) == "Suite" else m.group(1).lower()] = m.group(2).strip()[:80]
    return felder


def _index_aus() -> list[str]:
    """apt soll nur Kopfdateien holen: jede Art Paketliste einzeln abschalten."""
    r = pq._lauf(["apt-config", "dump"], timeout=20)
    arten = {"Packages", "Translations"}
    arten |= set(re.findall(r"^Acquire::IndexTargets::deb::([A-Za-z0-9-]+)", r.stdout or "", re.M))
    aus = []
    for a in sorted(arten):
        aus += ["-o", "Acquire::IndexTargets::deb::%s::DefaultEnabled=false" % a]
    return aus


def quellen_probe(alt: str, neu: str) -> dict:
    """Bietet jede an die Version gebundene Quelle ``neu`` an? Aendert am System nichts."""
    tmp = Path(tempfile.mkdtemp(prefix="jarvis-debian-", dir=str(pq._p("/run"))))
    try:
        tmp.chmod(0o755)    # apt laedt als _apt
        for d in ("teile", "listen/partial", "cache/archives/partial"):
            (tmp / d).mkdir(parents=True, exist_ok=True)
        if not pq.W:
            for d in ("listen/partial", "cache/archives/partial"):
                shutil.chown(tmp / d, user="_apt")
        paare = []
        for i, pfad in enumerate([pq.QUELLE] + pq._fremde_dateien()):
            text, neue = umschreiben(pfad, pq._lesen(pfad), alt, neu)
            if neue:
                endung = ".sources" if pfad.endswith(".sources") else ".list"
                (tmp / "teile" / ("probe%d%s" % (i, endung))).write_text(text, encoding="utf-8")
                paare += neue
        if not paare:
            return {"quellen": [], "netzfehler": False, "fehler": []}
        r = pq._lauf(["apt-get", "update", *_index_aus(),
                      "-o", f"Dir::Etc::SourceParts={tmp / 'teile'}", "-o", "Dir::Etc::SourceList=/dev/null",
                      "-o", f"Dir::State::Lists={tmp / 'listen'}", "-o", f"Dir::Cache={tmp / 'cache'}",
                      "-o", "Acquire::Retries=1"], timeout=PROBE_TIMEOUT)
        vorhanden = {e.name: e for e in (tmp / "listen").iterdir() if e.is_file()}
        quellen = []
        for p in paare:
            name = _listenname(p["uri"], p["ziel"])
            datei = vorhanden.get(name + "InRelease") or vorhanden.get(name + "Release")
            kopf = _kopf(datei.read_text(encoding="utf-8", errors="replace")) if datei else {}
            quellen.append({"adresse": anzeige_adresse(p["uri"]), "suite": p["suite"], "ziel": p["ziel"],
                            "ok": bool(datei), **kopf})
        fehler = [anzeige_adresse(z) for z in ((r.stdout or "") + "\n" + (r.stderr or "")).splitlines()
                  if z.startswith(("E:", "Err:"))]
        netz = r.returncode in (124, 127) or bool(_NETZFEHLER.search((r.stdout or "") + (r.stderr or "")))
        return {"quellen": quellen, "netzfehler": netz, "fehler": fehler[:6]}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ── Die einzelnen Punkte ─────────────────────────────────────────────────────

def _punkt(kennung: str, stand: str, werte: dict | None = None, liste: list | None = None) -> dict:
    return {"id": kennung, "stand": stand, "werte": werte or {}, "liste": (liste or [])[:40]}


def erschienen(naechste: dict, probe: dict, heute: date | None = None) -> dict:
    """Ist die naechste Version offiziell stabil? Die Kopfdatei geht vor, das Datum springt nur ein."""
    kopf = [q for q in probe["quellen"] if q["ok"] and q.get("codename") == naechste["codename"]
            and q.get("origin") == "Debian"]
    werte = {"datum": naechste["datum"]}
    if any((q.get("version") or "").split(".")[0] == str(naechste["haupt"]) for q in kopf):
        return _punkt("erschienen", "ok", werte)
    if any(q.get("suite_kopf") == "testing" for q in kopf):
        return _punkt("erschienen", "offen", werte)
    tag = _datum(naechste["datum"])
    if tag and tag <= (heute or date.today()):
        return _punkt("erschienen", "ok", werte)
    # Nichts erreicht und kein Datum: das ist "nicht gemessen", nicht "noch nicht erschienen"
    return _punkt("erschienen", "unklar" if probe["netzfehler"] and not kopf and not tag else "offen", werte)


def _p_quellen(probe: dict) -> dict:
    q = probe["quellen"]
    fehlt = [x for x in q if not x["ok"]]
    werte = {"anzahl": len(q), "fehlen": len(fehlt)}
    if not q:
        return _punkt("quellen", "unklar", werte)
    if not fehlt:
        return _punkt("quellen", "ok", werte)
    return _punkt("quellen", "unklar" if probe["netzfehler"] else "offen", werte,
                  ["%s %s" % (x["adresse"], x["ziel"]) for x in fehlt])


def _p_updates() -> dict:
    from backend import cve_apt, paket_updates
    plan, fehler = paket_updates._plan()
    alter = (time.time() - cve_apt.index_alter()) / 86400
    if fehler or alter > INDEX_MAX_TAGE:
        return _punkt("updates", "unklar", {"tage": int(min(alter, 9999))})
    n = len(plan["pakete"]) + len(plan["zurueckgehalten"])
    return _punkt("updates", "offen" if n else "ok", {"anzahl": n})


def _p_paketzustand() -> dict:
    audit = pq._lauf(["dpkg", "--audit"], timeout=60)
    halt = pq._lauf(["apt-mark", "showhold"], timeout=60)
    if halt.returncode != 0 or audit.returncode in (124, 127):
        return _punkt("paketzustand", "unklar")
    gehalten = (halt.stdout or "").split()
    halb = bool((audit.stdout or "").strip()) or audit.returncode != 0
    return _punkt("paketzustand", "offen" if gehalten or halb else "ok",
                  {"gehalten": len(gehalten), "halb": int(halb)}, gehalten)


def _p_platz() -> dict:
    r = pq._lauf(["dpkg-query", "-W", "-f=${Installed-Size}\n"], timeout=60)
    kb = sum(int(z) for z in (r.stdout or "").split() if z.isdigit())
    if r.returncode != 0 or not kb:
        return _punkt("platz", "unklar")
    # Schaetzung nach oben: Pakete geladen UND ausgepackt neben dem alten Stand, je etwa
    # ein Viertel des Installierten; dazu die Reserve. Genau rechnet apt erst beim Upgrade.
    bedarf = math.ceil(kb / 1048576 / 2) + RESERVE_GB
    orte: dict[int, tuple[str, int, int]] = {}
    for ort, noetig in (("/", bedarf), ("/usr", bedarf), ("/var", bedarf), ("/opt", bedarf), ("/boot", BOOT_GB)):
        try:
            geraet = os.stat(pq._p(ort)).st_dev
            frei = int(shutil.disk_usage(pq._p(ort)).free / 1024 ** 3)
        except OSError:
            continue
        if geraet not in orte:
            orte[geraet] = (ort, frei, noetig)
    if not orte:
        return _punkt("platz", "unklar")
    eng = [o for o in orte.values() if o[1] < o[2]]
    ort, frei, noetig = min(eng or orte.values(), key=lambda o: o[1] - o[2])
    return _punkt("platz", "offen" if eng else "ok", {"ort": ort, "frei": frei, "bedarf": noetig})


def _p_fremdpakete() -> dict:
    """Programme, die nicht von Debian kommen. Ob ihr Hersteller die neue Version traegt,
    kann der Server nicht messen – Hinweis, nie gruen, solange eines da ist."""
    r = pq._lauf(["apt", "list", "?installed?not(?origin(Debian))"], timeout=90)
    if r.returncode != 0:
        return _punkt("fremdpakete", "unklar")
    namen = []
    for z in (r.stdout or "").splitlines():
        m = re.match(r"^([a-z0-9][a-z0-9+.-]*)/\S* (\S+) ", z)
        if m and not _ALTE_KERNEL.match(m.group(1)):
            namen.append("%s %s" % (m.group(1), m.group(2)))
    return _punkt("fremdpakete", "hinweis" if namen else "ok", {"anzahl": len(namen)}, namen)


def _p_python(haupt: int) -> dict:
    """Fuer welche Python-Fassung sind die Paketlisten von Jarvis aufgeloest?"""
    ziel = PYTHON_JE_VERSION.get(haupt, "")
    try:
        m = re.search(r'^PYTHON = "(\d+\.\d+)"', LOCK_SKRIPT.read_text(encoding="utf-8"), re.M)
    except OSError:
        m = None
    ist = m.group(1) if m else ""
    if not ziel or not ist:
        return _punkt("python", "unklar", {"ist": ist, "ziel": ziel})
    return _punkt("python", "ok" if ist == ziel else "offen", {"ist": ist, "ziel": ziel})


def _p_cpu() -> dict | None:
    """Neuere Rechenpakete setzen die Prozessorstufe x86-64-v2 voraus. None = andere Bauart."""
    m = re.search(r"^flags\s*:\s*(.*)$", pq._lesen(CPUINFO) or "", re.M)
    if not m:
        return None
    fehlt = [f for f in CPU_V2 if f not in m.group(1).split()]
    return _punkt("cpu", "hinweis" if fehlt else "ok", {"anzahl": len(fehlt)}, fehlt)


def _p_snapshot() -> dict:
    try:
        platten = [n for n in os.listdir(pq._p(SYS_BLOCK)) if re.match(r"^(sd|vd|xvd|nvme)", n)]
    except OSError:
        platten = []
    return _punkt("snapshot", "hinweis", {"platten": len(platten)})


def _messen(name: str, fn, *a) -> dict | None:
    """Ein Punkt, der wirft, ist "unklar" – er nimmt die anderen nicht mit."""
    try:
        return fn(*a)
    except Exception as e:  # noqa: BLE001
        print(f"[debian] Punkt {name} nicht messbar: {type(e).__name__}: {e}", flush=True)
        return _punkt(name, "unklar")


# ── Aktionen ─────────────────────────────────────────────────────────────────

def _upgrade(letzte: dict | None) -> dict:
    bereit = bool(letzte and letzte.get("bereit"))
    return {"frei": bool(UPGRADE_GEBAUT and bereit), "gebaut": UPGRADE_GEBAUT, "bereit": bereit}


def status() -> dict:
    """Version und letztes Ergebnis – misst nichts im Netz."""
    return {"ok": True, **versionen(), "letzte": _letzte, "laeuft": _sperre.locked(),
            "upgrade": _upgrade(_letzte)}


def pruefen() -> dict:
    """Alle Punkte messen. Aendert am System nichts und nimmt keine Angaben entgegen."""
    global _letzte
    if not _sperre.acquire(blocking=False):
        return {"ok": False, "code": "laeuft", "meldung": "Es laeuft bereits eine Pruefung."}
    try:
        if _letzte and time.time() - _letzte["zeit"] < MIN_ABSTAND_S:
            return {**status(), "laeuft": False}
        v = versionen()
        n = v["naechste"]
        if not n:
            return {"ok": False, "code": "unbekannt",
                    "meldung": "Die naechste Debian-Version ist auf diesem Server nicht bekannt."}
        try:
            probe = quellen_probe(v["codename"], n["codename"])
        except Exception as e:  # noqa: BLE001
            print(f"[debian] Quellen nicht pruefbar: {type(e).__name__}: {e}", flush=True)
            probe = {"quellen": [], "netzfehler": True, "fehler": [type(e).__name__]}
        punkte = [
            erschienen(n, probe),
            _punkt("jarvis", "ok" if n["haupt"] in ERPROBT else "offen"),
            _messen("python", _p_python, n["haupt"]),
            _p_quellen(probe),
            _messen("updates", _p_updates),
            _messen("paketzustand", _p_paketzustand),
            _punkt("neustart", "offen" if pq._p(NEUSTART).exists() else "ok"),
            _messen("platz", _p_platz),
            _messen("fremdpakete", _p_fremdpakete),
            _messen("cpu", _p_cpu),
            _p_snapshot(),
        ]
        punkte = [p for p in punkte if p]
        _letzte = {"zeit": int(time.time()), "ziel": n["haupt"], "punkte": punkte, "fehler": probe["fehler"],
                   "bereit": all(p["stand"] in ("ok", "hinweis") for p in punkte)}
        return {**status(), "laeuft": False}
    finally:
        _sperre.release()
