"""Vorschau und Sichtpruefung einer erzeugten Praesentation (seit 2026-12-23).

WARUM: „wurde erstellt" sagt nichts darueber, wie die Folien AUSSEHEN. Ein
gerendertes Probedeck zeigte leere Folien und Text, der unten hinauslief. Der
Benutzer sieht deshalb nach dem Download-Chip alle Folien als ein Bild, und
messbare Fehler gehen an das Modell zurueck.

Gemessen wird am gerenderten PDF, NICHT von einem Bildmodell beurteilt: das
interne Modell uebersah den Ueberlauf in 3 von 3 Versuchen (DEV 2026-12-23).

⚠ LibreOffice laeuft hier IMMER eingesperrt (bwrap, ohne Netz, ohne /opt, /home
und fremdes /tmp). Die Datei kann aus der Shell eines Benutzers stammen und wird
hier von selbst geoeffnet, mit den Rechten des Dienstes. Verknuepfte Bilder auf
fremde Dateien laedt LibreOffice 26.8 nicht nach (gemessen, drei Formen); darauf
und auf Fehlerfreiheit seiner Leser verlaesst sich dieses Modul nicht. Ohne
bwrap gibt es deshalb keine Vorschau, statt einer ungeschuetzten.

⚠ Aufgerufen wird NACH der Anonymisierung (``agent._emit``): die Vorschau zeigt
genau die Fassung, die der Benutzer herunterlaedt.
"""

import html
import os
import re
import secrets
import shutil
import signal
import subprocess
import tempfile
import threading
import zipfile
from pathlib import Path

BWRAP, SETPRIV = "/usr/bin/bwrap", "/usr/bin/setpriv"
FRIST_S = 45
MAX_BYTES = 60 * 1024 * 1024
MAX_FOLIEN = 24
KACHEL_B, RAND = 480, 10
_PLATZ = threading.BoundedSemaphore(2)      # gleichzeitige Laeufe im ganzen Dienst

# Nur was LibreOffice und poppler zum Laufen brauchen. NICHT ganz /etc: dort
# liegen Dienst-Konfigurationen, die das Dienstkonto lesen darf.
_NUR_LESEN = ("/usr", "/bin", "/sbin", "/lib", "/lib64", "/etc/fonts", "/etc/libreoffice",
              "/etc/alternatives", "/etc/ld.so.cache", "/etc/ld.so.conf", "/etc/ld.so.conf.d")

# Speicherdeckel je Prozess (KB): der Dienst selbst hat keinen, und die Datei ist
# ungeprueft. -scale-to begrenzt die LANGE Kante – sonst wird eine extrem hohe
# Folie zu einem Bild von mehreren hundert MB.
_BEFEHL = (
    "ulimit -v 4000000; ulimit -f 400000; "
    "soffice --headless --norestore -env:UserInstallation=file:///tmp/lo "
    "--convert-to pdf --outdir /arbeit /arbeit/x.pptx >/dev/null 2>&1; "
    f"pdftoppm -l {MAX_FOLIEN} -scale-to {KACHEL_B} -png /arbeit/x.pdf /arbeit/s && "
    f"pdftotext -l {MAX_FOLIEN} -bbox /arbeit/x.pdf /arbeit/x.html"
)


def _schriftordner() -> list:
    """Hochgeladene Hausschriften – ohne sie zeigte die Vorschau eine Ersatzschrift."""
    try:
        from backend import branding_schriften
        return [str(branding_schriften.FONT_DIR)]
    except Exception:  # noqa: BLE001
        return []


def aufruf(ordner: str) -> list:
    """Die vollstaendige Befehlszeile; ``ordner`` ist als einziges beschreibbar.

    Kein Rueckfall ohne bwrap: fehlt es, scheitert der Start und damit die Vorschau."""
    a = [SETPRIV, "--inh-caps=-all", "--ambient-caps=-all", "--"] if os.path.exists(SETPRIV) else []
    a.append(BWRAP)
    for p in _NUR_LESEN:
        if os.path.exists(p):
            a += ["--ro-bind", p, p]
    a += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]
    for i, p in enumerate(_schriftordner()):
        if os.path.isdir(p):
            a += ["--ro-bind", p, f"/tmp/.fonts/{i}"]
    return a + ["--bind", ordner, "/arbeit", "--unshare-all", "--die-with-parent", "--new-session",
                "--clearenv", "--setenv", "HOME", "/tmp", "--setenv", "PATH", "/usr/bin:/bin",
                "--setenv", "LC_ALL", "C.UTF-8", "--chdir", "/arbeit", "--",
                "/bin/sh", "-c", _BEFEHL]


def _rendern(ordner: str) -> bool:
    p = subprocess.Popen(aufruf(ordner), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.PIPE, start_new_session=True)
    try:
        _, fehler = p.communicate(timeout=FRIST_S)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        p.communicate()
        print(f"[Vorschau] Zeitlimit {FRIST_S} s ueberschritten", flush=True)
        return False
    if p.returncode:
        print(f"[Vorschau] nicht gerendert (rc={p.returncode}): "
              f"{fehler.decode('utf-8', 'replace')[:200]}", flush=True)
    return p.returncode == 0


# ── Messen ──────────────────────────────────────────────────────────────────
_SEITE = re.compile(r'<page width="([\d.]+)" height="([\d.]+)">(.*?)</page>', re.S)
_WORT = re.compile(r'<word xMin="([-\d.]+)" yMin="([-\d.]+)" xMax="([-\d.]+)" yMax="([-\d.]+)">(.*?)</word>', re.S)
UNTEN = 0.92                 # ab hier beginnt der Fussbereich
LUFT = 4.0                   # Punkt; Rundung und Schriftersatz


def _feldkaesten(folie) -> list:
    """Kaesten in Punkt: Formen der Folie und fester Text aus Layout und Master.

    Platzhalter von Layout und Master zaehlen NICHT, sie erscheinen auf der Folie
    nicht: ein Fusszeilenfeld des Masters verdeckte sonst jeden Ueberlauf, der
    genau dort endet (DEV 2026-12-23)."""
    raus = []
    for quelle in (folie, folie.slide_layout, folie.slide_layout.slide_master):
        for s in quelle.shapes:
            if (quelle is folie or not s.is_placeholder) and None not in (s.left, s.top, s.width, s.height):
                raus.append(tuple(v / 12700 for v in (s.left, s.top, s.left + s.width, s.top + s.height)))
    return raus


def _ausserhalb(w, kaesten) -> bool:
    x, y = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
    return not any(l - LUFT <= x <= r + LUFT and o - LUFT <= y <= u + LUFT for l, o, r, u in kaesten)


def _fehlen(folie, woerter) -> bool:
    """Steht deutlich mehr Text in der Datei als auf der Seite?

    pdftotext laesst Woerter ganz ausserhalb der Seite weg – was weit genug
    hinauslaeuft, ist im Bild also gar nicht mehr zu finden, nur zu vermissen."""
    soll = sum(len(s.text_frame.text.split()) for s in folie.shapes if s.has_text_frame)
    return soll - len(woerter) >= 4 and len(woerter) < soll * 0.9


def _ueberdeckt(woerter) -> int:
    """Wie viele Woerter ein ANDERES Wort zu gut einem Drittel ueberdecken."""
    n = 0
    liste = sorted(woerter[:600], key=lambda w: w[1])
    for i, a in enumerate(liste):
        for b in liste[i + 1:]:
            if b[1] >= a[3]:
                break
            breit, hoch = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
            if breit <= 0 or hoch <= 0 or a[4] == b[4]:
                continue
            klein = min((w[2] - w[0]) * (w[3] - w[1]) for w in (a, b))
            if breit * hoch > klein * 0.35:
                n += 1
                break
    return n


def _nur_titel(folie) -> bool:
    """Inhaltsfolie, auf der ausser der Ueberschrift nichts steht."""
    from pptx.enum.shapes import PP_PLACEHOLDER as PH
    if not any(p.placeholder_format.type == PH.OBJECT for p in folie.slide_layout.placeholders):
        return False                             # Titel-, Kapitel- oder Leerlayout
    titel = folie.shapes.title
    for s in folie.shapes:
        if titel is not None and s.shape_id == titel.shape_id:
            continue
        if not s.is_placeholder or not s.has_text_frame or s.text_frame.text.strip():
            return False
    return titel is not None and bool(titel.text_frame.text.strip())


def pruefen(pptx, bbox: str) -> list:
    """Messbare Darstellungsfehler: je Folie hoechstens einer, je Art eine Zeile.

    Bewusst zurueckhaltend: Text, der aus seinem Kasten in freie Flaeche ragt,
    ist kein Fehler (python-pptx kennt die gewachsene Hoehe nicht). Gemeldet
    wird erst, was unten in den Fussbereich oder aus der Folie laeuft."""
    from pptx import Presentation
    # LibreOffice laesst ausgeblendete Folien im PDF weg.
    folien = [(n, s) for n, s in enumerate(Presentation(str(pptx)).slides, 1)
              if s._element.get("show") not in ("0", "false")][:MAX_FOLIEN]
    seiten = _SEITE.findall(bbox)
    if len(seiten) != len(folien):
        return []                                # Zuordnung unklar: nichts behaupten
    raus = {}
    for (nr, folie), (b, h, inhalt) in zip(folien, seiten):
        b, h = float(b), float(h)
        woerter = [(float(m[0]), float(m[1]), float(m[2]), float(m[3]), html.unescape(m[4]))
                   for m in _WORT.findall(inhalt)]
        kaesten = _feldkaesten(folie)
        if any(w[3] > h + LUFT or w[2] > b + LUFT or w[0] < -LUFT or w[1] < -LUFT
               or ((w[1] + w[3]) / 2 > h * UNTEN and _ausserhalb(w, kaesten)) for w in woerter) or _fehlen(folie, woerter):
            raus.setdefault("Text läuft aus der Folie.", []).append(nr)
        elif _ueberdeckt(woerter) >= 3:
            raus.setdefault("Texte überdecken sich.", []).append(nr)
        elif _nur_titel(folie):
            raus.setdefault("außer dem Titel steht nichts darauf.", []).append(nr)
    return [f"Folie {', '.join(map(str, nummern))}: {text}" for text, nummern in raus.items()]


# ── Datei ───────────────────────────────────────────────────────────────────
BESCHAEDIGT = "Die Datei ist beschädigt, PowerPoint bietet beim Öffnen eine Reparatur an."
OHNE_VORLAGE = "Die Präsentation beruht nicht auf der Hausvorlage."
_MASS_TAG = re.compile(r"<a:(?:off|ext|chOff|chExt|ln|rPr|defRPr|endParaRPr|gridCol|tr|tcPr|bodyPr|pPr)\b[^<>]*>")
_KOMMAZAHL = re.compile(r'="(-?\d+\.\d+)"')


def richten(pptx) -> bool:
    """Rundet Masse mit Nachkommastellen; ``True``, wenn etwas zu richten war.

    python-pptx schreibt ``Inches(1) / 2`` ungeprueft als ``x="457200.0"``. Das
    Format erlaubt nur ganze Zahlen: PowerPoint meldet beim Oeffnen ein Problem,
    LibreOffice zeigt die Datei klaglos (ECHT 2026-12-23). Wirft nie."""
    pptx = Path(pptx)
    neu = pptx.with_name(pptx.name + ".neu")
    try:
        if pptx.stat().st_size > MAX_BYTES:
            return False
        ersatz = {}
        with zipfile.ZipFile(pptx) as z:
            for n in z.namelist():
                if n.startswith("ppt/slides/") and n.endswith(".xml"):
                    alt = z.read(n).decode("utf-8")
                    text = _MASS_TAG.sub(lambda t: _KOMMAZAHL.sub(
                        lambda m: f'="{round(float(m[1]))}"', t[0]), alt)
                    if text != alt:
                        ersatz[n] = text.encode("utf-8")
            if not ersatz:
                return False
            with zipfile.ZipFile(neu, "w", zipfile.ZIP_DEFLATED) as ziel:
                for info in z.infolist():
                    ziel.writestr(info, ersatz.get(info.filename) or z.read(info))
        os.replace(neu, pptx)
        print(f"[Vorschau] Kommazahlen in Massen gerundet: {len(ersatz)} Folie(n)", flush=True)
        return True
    except Exception as e:  # noqa: BLE001
        print(f"[Vorschau] nicht gerichtet: {type(e).__name__}", flush=True)
        try:
            neu.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def datei_fehler(pptx) -> list:
    """Was sich ohne Rendern sagen laesst: beschaedigt, ohne Hausvorlage."""
    import pptx as _bibliothek
    try:
        prs = _bibliothek.Presentation(str(pptx))
    except ValueError:
        return []                                # lesbar, aber Vorlage/Bildschirmschau: kein Schaden
    except Exception as e:  # noqa: BLE001
        print(f"[Vorschau] Datei nicht lesbar: {type(e).__name__}", flush=True)
        return [BESCHAEDIGT]
    try:
        for folie in prs.slides:
            for s in folie.shapes:
                (s.left, s.top, s.width, s.height)   # wirft bei ungueltigen Massen
    except Exception as e:  # noqa: BLE001
        print(f"[Vorschau] Datei nicht lesbar: {type(e).__name__}", flush=True)
        return [BESCHAEDIGT]
    # ``Presentation()`` ohne Argument bringt immer DIESES Design mit, Byte fuer
    # Byte – eine Datei des Benutzers oder eine Firmenvorlage hat ein anderes.
    design = "ppt/theme/theme1.xml"
    try:
        with zipfile.ZipFile(pptx) as z, zipfile.ZipFile(
                Path(_bibliothek.__file__).parent / "templates" / "default.pptx") as v:
            return [OHNE_VORLAGE] if z.read(design) == v.read(design) else []
    except (OSError, KeyError, zipfile.BadZipFile):
        return []


# ── Bild ────────────────────────────────────────────────────────────────────
def _bogen(bilder: list, ziel: Path) -> None:
    """Alle Folien als EIN Bild – der Chat bleibt lesbar."""
    from PIL import Image
    kacheln = []
    for p in bilder:
        with Image.open(p) as im:
            kacheln.append(im.convert("RGB"))
    spalten = 1 if len(kacheln) == 1 else 2 if len(kacheln) <= 4 else 3
    zeilen = -(-len(kacheln) // spalten)
    b, h = max(k.width for k in kacheln), max(k.height for k in kacheln)
    bogen = Image.new("RGB", (spalten * (b + RAND) + RAND, zeilen * (h + RAND) + RAND), (128, 128, 128))
    for i, k in enumerate(kacheln):
        bogen.paste(k, (RAND + i % spalten * (b + RAND), RAND + i // spalten * (h + RAND)))
    bogen.save(ziel, "PNG", optimize=True)


def erzeugen(pptx, zielordner) -> tuple:
    """``(Dateiname der Vorschau, Fehlerliste)`` – ``("", [])``, wenn es keine gibt.

    Blockiert (im Thread rufen). Wirft nie: eine fehlende Vorschau darf die
    Auslieferung der Praesentation nicht aufhalten."""
    pptx = Path(pptx)
    ordner = ""
    fehler = []
    if not _PLATZ.acquire(timeout=FRIST_S):
        return "", []
    try:
        if pptx.stat().st_size > MAX_BYTES:
            return "", []
        fehler = datei_fehler(pptx)
        ordner = tempfile.mkdtemp(prefix="jvorschau_")
        shutil.copyfile(pptx, os.path.join(ordner, "x.pptx"))
        if not _rendern(ordner):
            return "", fehler
        bilder = sorted(Path(ordner).glob("s-*.png"))
        if not bilder:
            return "", fehler
        basis = pptx.stem.split("__", 1)[-1]
        name = f"{secrets.token_hex(16)}__{basis}_Vorschau.png"
        _bogen(bilder, Path(zielordner) / name)
        try:
            fehler = fehler + pruefen(pptx, Path(ordner, "x.html").read_text("utf-8", "replace"))
        except Exception as e:  # noqa: BLE001
            print(f"[Vorschau] Pruefung nicht moeglich: {type(e).__name__}", flush=True)
        return name, fehler
    except Exception as e:  # noqa: BLE001
        print(f"[Vorschau] nicht moeglich: {type(e).__name__}", flush=True)
        return "", fehler
    finally:
        _PLATZ.release()
        if ordner:
            shutil.rmtree(ordner, ignore_errors=True)
