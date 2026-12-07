#!/usr/bin/env python3
"""Waechter: die Sprachausgabe rechnet LOKAL – kein vorgelesener Text verlaesst den Server.

WARUM (2026-12-06): ``/api/tts`` lief ueber edge-tts, also ueber einen
Microsoft-Dienst (speech.platform.bing.com); jeder vorgelesene Text ging nach
aussen, auch aus sensiblen Chats. Vorgabe des Betreibers: keine Daten nach
extern. Ersatz ist Piper (backend/sprachausgabe.py).

Die Zusagen:
  A. REGEL ueber den Baum: kein ``import edge_tts`` in backend/ und skills/
     (AST), kein ``edge-tts`` in requirements.txt / requirements.lock / den
     Skill-Manifesten, kein Microsoft-Sprachdienst im Code.
  B. Piper laeuft als EIGENER Prozess: kein import von ``piper`` im Modul
     (AST), Aufruf ``python -I -m piper``, der TEXT geht ueber die
     Standardeingabe – nie in die Kommandozeile (die sieht jeder Benutzer des
     Servers in der Prozessliste) –, die Umgebung erbt nichts vom Dienst.
  C. Katalog: feste Revision (40 Hex, nicht "main"), je Datei Groesse und
     sha256, nur Stimmen ohne Nutzungsbeschraenkung, Kennungen im Format
     ``xx-XX-Name`` (daran erkennt die Windows-App eine Server-Stimme),
     jede Vorgabestimme steht im Katalog.
  D. Stimmenwahl: Altwerte (``de-DE-ConradNeural``) fallen auf die Vorgabe
     der Sprache, Unbekanntes auf Deutsch.
  E. Herunterladen: Datei landet NUR bei passender Groesse UND Pruefsumme,
     ein zu langer Strom bricht ab, nichts bleibt halb liegen.
  F. Durchstich mit Attrappe des Prozessaufrufs: Text kommt per stdin an,
     MP3 ueber ffmpeg (falls vorhanden), fehlendes Modell -> NichtBereit
     ("laedt") und das Laden wird angestossen.
  G. Endpunkt: ``tts_synthesize`` ruft ``sprachausgabe.synthese`` ueber
     ``sprachausgabe.ausfuehren`` (eigener Pool, kein Event-Loop), ``tts_voices``
     liefert den Katalog.

Lauf:  python3 tests/test_sprachausgabe.py [sprachausgabe.py] [main.py]
       (die Argumente nimmt die Gegenprobe – sie sabotiert KOPIEN)
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen
"""
from __future__ import annotations

import ast
import contextlib
import hashlib
import importlib.util
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODUL = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "backend" / "sprachausgabe.py"
MAIN = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "backend" / "main.py"

OK = FAIL = 0


def check(was, bedingung, detail=""):
    global OK, FAIL
    if bedingung:
        OK += 1
        print(f"  \033[32m✓\033[0m {was}")
    else:
        FAIL += 1
        print(f"  \033[31m✗\033[0m {was}" + (f"\n      {detail}" if detail else ""))


def abbruch(grund):
    print(f"\nABBRUCH (konnte nicht laufen): {grund}")
    sys.exit(2)


for p in (MODUL, MAIN):
    if not p.is_file():
        abbruch(f"{p} fehlt")

QUELLE = MODUL.read_text(encoding="utf-8")
BAUM = ast.parse(QUELLE)


def lade_modul():
    spec = importlib.util.spec_from_file_location("sprachausgabe_pruefling", MODUL)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


try:
    sa = lade_modul()
except Exception as e:  # noqa: BLE001
    abbruch(f"Modul nicht ladbar: {e}")


# ── A. Regel ueber den Baum ──────────────────────────────────────────────────
print("\n=== A. Kein edge-tts, kein Microsoft-Sprachdienst ===")


def importe(baum):
    for n in ast.walk(baum):
        if isinstance(n, ast.Import):
            for a in n.names:
                yield a.name
        elif isinstance(n, ast.ImportFrom) and n.module:
            yield n.module


py_dateien = [p for wurzel in ("backend", "skills") for p in (ROOT / wurzel).rglob("*.py")
              if "__pycache__" not in p.parts and "node_modules" not in p.parts]
check("Positivkontrolle: Python-Dateien unter backend/ und skills/ gefunden (> 100)",
      len(py_dateien) > 100, str(len(py_dateien)))
mit_edge = []
for p in py_dateien:
    try:
        b = ast.parse(p.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError):
        continue
    if any(i.split(".")[0] == "edge_tts" for i in importe(b)):
        mit_edge.append(str(p.relative_to(ROOT)))
check("kein `import edge_tts` in backend/ und skills/", not mit_edge, ", ".join(mit_edge))

# Positivkontrolle der Import-Erkennung: sie MUSS einen synthetischen Fall finden
check("Positivkontrolle: Import-Erkennung findet `import edge_tts as x`",
      any(i == "edge_tts" for i in importe(ast.parse("import edge_tts as x"))))

paketdateien = [ROOT / "requirements.txt", ROOT / "requirements.lock",
                *sorted((ROOT / "skills").glob("*/skill.json")),
                *sorted((ROOT / "skills").glob("*/requirements*"))]
treffer = []
for p in paketdateien:
    for z in p.read_text(encoding="utf-8").splitlines():
        roh = z.split("#", 1)[0] if p.suffix in (".txt", ".lock") or p.name.startswith("requirements") else z
        if re.search(r"(?i)\bedge[-_]tts\b", roh):
            treffer.append(f"{p.relative_to(ROOT)}: {z.strip()[:80]}")
check("kein edge-tts in requirements/Lock/Skill-Manifesten", not treffer, "; ".join(treffer[:5]))
check("Positivkontrolle: piper-tts steht in requirements.txt",
      re.search(r"(?m)^piper-tts==", (ROOT / "requirements.txt").read_text(encoding="utf-8")) is not None)

MS_DIENST = re.compile(r"speech\.platform\.bing\.com|tts\.speech\.microsoft\.com|\.tts\.speech\.")


def code_zeichenketten(baum):
    """Alle str-Konstanten AUSSER Docstrings – ein Waechter, der seine eigene
    Begruendung liest, prueft nichts (Register). Kommentare kennt der AST nicht."""
    doc = set()
    for n in ast.walk(baum):
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body:
            k = n.body[0]
            if isinstance(k, ast.Expr) and isinstance(k.value, ast.Constant) and isinstance(k.value.value, str):
                doc.add(id(k.value))
    return [n.value for n in ast.walk(baum)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in doc]


check("Positivkontrolle: Adresse in Code-Zeichenkette erkannt, im Docstring nicht",
      any(MS_DIENST.search(z) for z in code_zeichenketten(ast.parse('U = "wss://speech.platform.bing.com/x"')))
      and not any(MS_DIENST.search(z) for z in code_zeichenketten(ast.parse('"""speech.platform.bing.com"""'))))
dienst = []
for p in py_dateien:
    try:
        b = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        continue
    if any(MS_DIENST.search(z) for z in code_zeichenketten(b)):
        dienst.append(str(p.relative_to(ROOT)))
check("kein Microsoft-Sprachdienst im Python-Code", not dienst, ", ".join(dienst))


# ── B. Eigener Prozess, Text ueber stdin ─────────────────────────────────────
print("\n=== B. Piper als eigener Prozess ===")
eigene_importe = list(importe(BAUM))
check("Positivkontrolle: Importe des Moduls erkannt", "subprocess" in eigene_importe, str(eigene_importe))
check("kein import von piper im Modul (GPL/native Code nicht im Dienst)",
      not any(i.split(".")[0] in ("piper", "piper_tts") for i in eigene_importe),
      str([i for i in eigene_importe if "piper" in i]))
check("kein import von onnxruntime im Modul",
      not any(i.split(".")[0] == "onnxruntime" for i in eigene_importe))


# ── C. Katalog ───────────────────────────────────────────────────────────────
print("\n=== C. Stimmenkatalog ===")
check("Positivkontrolle: Katalog hat Stimmen", len(getattr(sa, "STIMMEN", {})) >= 4,
      str(len(getattr(sa, "STIMMEN", {}))))
check("Revision ist ein fester Commit (40 Hex)", re.fullmatch(r"[0-9a-f]{40}", sa.REVISION or "") is not None,
      repr(sa.REVISION))
check("Archiv ist https", str(sa.ARCHIV).startswith("https://"), sa.ARCHIV)
SPERRE = re.compile(r"(?i)\bnc\b|non.?commercial|nicht kommerziell|all rights reserved|agpl|see url")
for k, e in sa.STIMMEN.items():
    gut = (re.fullmatch(r"[a-z]{2}-[A-Z]{2}-[A-Za-z]+", k)
           and isinstance(e.get("onnx"), tuple) and isinstance(e.get("json"), tuple)
           and all(isinstance(t[0], int) and t[0] > 0 and re.fullmatch(r"[0-9a-f]{64}", t[1])
                   for t in (e["onnx"], e["json"]))
           and e.get("lizenz") and not SPERRE.search(e["lizenz"])
           and re.fullmatch(r"[a-z]{2}_[A-Z]{2}-[a-z_]+-(x_low|low|medium|high)", e.get("datei", "")))
    check(f"Eintrag {k}: Format, Groesse, sha256, Lizenz", bool(gut), json.dumps(e)[:200])
    # Windows-App: isBackendVoice verlangt >= 3 Teile, die ersten beiden je 2 Zeichen
    teile = k.split("-")
    check(f"Eintrag {k}: von der Windows-App als Server-Stimme erkannt",
          len(teile) >= 3 and len(teile[0]) == 2 and len(teile[1]) == 2)
for spr, k in sa.VORGABE.items():
    check(f"Vorgabe {spr} -> {k} steht im Katalog", k in sa.STIMMEN and k.startswith(spr))
check("Vorgaben fuer de, en, fr, nl", set(sa.VORGABE) >= {"de", "en", "fr", "nl"}, str(sa.VORGABE))


# ── D. Stimmenwahl ───────────────────────────────────────────────────────────
print("\n=== D. Stimmenwahl ===")
check("bekannte Kennung bleibt", sa.stimme_waehlen("de-DE-Kerstin") == "de-DE-Kerstin")
check("Altwert de-DE-ConradNeural -> deutsche Vorgabe",
      sa.stimme_waehlen("de-DE-ConradNeural") == sa.VORGABE["de"], sa.stimme_waehlen("de-DE-ConradNeural"))
check("Altwert fr-FR-DeniseNeural -> franzoesische Vorgabe",
      sa.stimme_waehlen("fr-FR-DeniseNeural") == sa.VORGABE["fr"])
check("leer + Sprache nl -> niederlaendische Vorgabe", sa.stimme_waehlen("", "nl") == sa.VORGABE["nl"])
check("Unsinn -> Deutsch", sa.stimme_waehlen("xx-YY-Zz", "qq") == sa.VORGABE["de"])
kat = sa.katalog("de-")
check("katalog('de-') nur deutsche Stimmen, Form wie frueher",
      kat and all(v["locale"].startswith("de-") and {"name", "gender", "locale", "display"} <= set(v) for v in kat),
      json.dumps(kat)[:200])
check("katalog('') liefert alle", len(sa.katalog("")) == len(sa.STIMMEN))


# ── E. Herunterladen ─────────────────────────────────────────────────────────
print("\n=== E. Herunterladen nur mit passender Pruefsumme ===")


class FakeAntwort:
    def __init__(self, daten, zaehler):
        self.daten = daten
        self.zaehler = zaehler

    def raise_for_status(self):
        return None

    def iter_bytes(self, n):
        for i in range(0, len(self.daten), 7):
            self.zaehler["geliefert"] += len(self.daten[i:i + 7])
            yield self.daten[i:i + 7]


class FakeHttpx:
    def __init__(self):
        self.daten = b""
        self.urls = []
        self.zaehler = {"geliefert": 0}

    @contextlib.contextmanager
    def stream(self, methode, url, **kw):
        self.urls.append((methode, url))
        yield FakeAntwort(self.daten, self.zaehler)


fake = FakeHttpx()
echte_httpx = sys.modules.get("httpx")
sys.modules["httpx"] = fake
try:
    with tempfile.TemporaryDirectory() as tmp:
        ziel = Path(tmp) / "x.onnx"
        inhalt = b"modell-inhalt-" * 10
        sha = hashlib.sha256(inhalt).hexdigest()

        fake.daten = inhalt
        sa._hole("https://beispiel.invalid/x", ziel, len(inhalt), sha)
        check("Positivkontrolle: passende Datei wird abgelegt", ziel.is_file() and ziel.read_bytes() == inhalt)
        ziel.unlink()

        fake.daten = inhalt[:-1] + b"X"
        try:
            sa._hole("https://beispiel.invalid/x", ziel, len(inhalt), sha)
            geworfen = False
        except Exception:  # noqa: BLE001
            geworfen = True
        check("falsche Pruefsumme: wirft und legt NICHT ab", geworfen and not ziel.exists())

        # Ein Strom weit ueber der erwarteten Groesse: der Abbruch muss MITTEN im
        # Strom kommen (Platte/Netz schonen), nicht erst nach dem letzten Byte –
        # sonst traegt allein der Groessenvergleich am Ende (zwei Schranken).
        fake.daten = inhalt + b"x" * 5000
        fake.zaehler["geliefert"] = 0
        try:
            sa._hole("https://beispiel.invalid/x", ziel, len(inhalt), sha)
            geworfen = False
        except Exception:  # noqa: BLE001
            geworfen = True
        check("zu langer Strom: wirft und legt NICHT ab", geworfen and not ziel.exists())
        check("zu langer Strom: Abbruch kurz nach der erwarteten Groesse",
              fake.zaehler["geliefert"] <= len(inhalt) + 7, str(fake.zaehler["geliefert"]))

        fake.daten = inhalt[:-3]
        try:
            sa._hole("https://beispiel.invalid/x", ziel, len(inhalt), sha)
            geworfen = False
        except Exception:  # noqa: BLE001
            geworfen = True
        check("zu kurzer Strom: wirft und legt NICHT ab", geworfen and not ziel.exists())
        check("kein Teilstueck bleibt liegen", not list(Path(tmp).glob("*.teil")),
              str(list(Path(tmp).iterdir())))

        # _laden baut die Adresse NUR aus Archiv + Revision + Katalog
        fake.urls.clear()
        alt_ordner = sa.MODELL_ORDNER
        sa.MODELL_ORDNER = Path(tmp) / "modelle"
        try:
            sa._laeuft.add("de-DE-Thorsten")
            sa._laden("de-DE-Thorsten")   # scheitert an der Pruefsumme – gemessen wird die Adresse
        finally:
            sa.MODELL_ORDNER = alt_ordner
        erwartet = f"{sa.ARCHIV}/{sa.REVISION}/{sa.STIMMEN['de-DE-Thorsten']['pfad']}/"
        check("Positivkontrolle: _laden hat geladen", len(fake.urls) >= 1, str(fake.urls))
        check("Adresse = Archiv/Revision/Katalogpfad",
              fake.urls and all(u.startswith(erwartet) for _, u in fake.urls), str(fake.urls))
        check("gescheitertes Laden wird gemerkt (Grund fuer die Meldung)",
              "de-DE-Thorsten" in sa._fehler and "de-DE-Thorsten" not in sa._laeuft, str(sa._fehler))
        sa._fehler.clear()
finally:
    if echte_httpx is not None:
        sys.modules["httpx"] = echte_httpx
    else:
        sys.modules.pop("httpx", None)


# ── F. Durchstich mit Attrappe des Prozessaufrufs ────────────────────────────
print("\n=== F. Durchstich (Prozessaufruf als Attrappe) ===")


def wav_bytes(sekunden=0.2, rate=22050):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(rate * sekunden))
    return b.getvalue()


aufrufe = []
echter_lauf = sa._lauf


def fake_lauf(befehl, eingabe, tmp, frist):
    aufrufe.append((list(befehl), eingabe, tmp, sa._umgebung(tmp)))
    if "-m" in befehl and "piper" in befehl:
        ziel = Path(befehl[befehl.index("-f") + 1])
        ziel.write_bytes(wav_bytes())
        return subprocess.CompletedProcess(befehl, 0, b"", b"")
    return echter_lauf(befehl, eingabe, tmp, frist)   # ffmpeg echt


SATZ = "Geheimer Satz 4711, der den Server nicht verlassen darf."
with tempfile.TemporaryDirectory() as tmp:
    alt_ordner = sa.MODELL_ORDNER
    sa.MODELL_ORDNER = Path(tmp)
    echtes_anstossen, echtes_paket = sa.laden_anstossen, sa.paket_vorhanden
    sa._lauf = fake_lauf
    sa.paket_vorhanden = lambda: True
    angestossen = []
    sa.laden_anstossen = lambda k: angestossen.append(k) or True
    try:
        # fehlendes Modell -> NichtBereit("laedt"), Laden angestossen
        try:
            sa.synthese(SATZ, "de-DE-Thorsten")
            grund = None
        except sa.NichtBereit as e:
            grund = e.grund
        check("fehlendes Modell -> NichtBereit('laedt')", grund == "laedt", repr(grund))
        check("... und das Laden wurde angestossen", angestossen == ["de-DE-Thorsten"], str(angestossen))
        check("... ohne Prozessaufruf", not aufrufe, str(aufrufe)[:200])

        # Modell da (duenne Dateien in Katalog-Groesse)
        e = sa.STIMMEN["de-DE-Thorsten"]
        onnx, cfg = sa._pfade("de-DE-Thorsten")
        with open(onnx, "wb") as f:
            f.truncate(e["onnx"][0])
        with open(cfg, "wb") as f:
            f.truncate(e["json"][0])
        check("Positivkontrolle: Modell gilt als vorhanden", sa.modell_vorhanden("de-DE-Thorsten"))
        daten, typ = sa.synthese(SATZ, "de-DE-ConradNeural")
        piper_aufrufe = [a for a in aufrufe if "piper" in a[0]]
        check("Positivkontrolle: Piper wurde aufgerufen", len(piper_aufrufe) == 1, str(len(piper_aufrufe)))
        if piper_aufrufe:
            befehl, eingabe, tmpd, umg = piper_aufrufe[0]
            m_pos = befehl.index("-m") if "-m" in befehl else -1
            check("Aufruf: python -I -m piper",
                  befehl[0] == sys.executable and "-I" in befehl and m_pos > 0
                  and m_pos + 1 < len(befehl) and befehl[m_pos + 1] == "piper", str(befehl))
            check("Text kommt per stdin an", eingabe is not None and "4711" in eingabe.decode("utf-8"))
            check("Text steht NICHT in der Kommandozeile", not any("4711" in str(t) for t in befehl), str(befehl))
            check("Modell des Katalogs (Altwert -> Vorgabe)", str(onnx) in befehl, str(befehl))
            check("Umgebung schmal: kein Geheimnis aus dem Dienst",
                  set(umg) <= {"PATH", "HOME", "TMPDIR", "LANG", "PYTHONDONTWRITEBYTECODE", "PYTHONNOUSERSITE"},
                  str(sorted(umg)))
        if shutil.which("ffmpeg"):
            check("mit ffmpeg: MP3", typ == "audio/mpeg" and (daten[:3] == b"ID3" or daten[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2")),
                  f"{typ} {daten[:4]!r}")
        else:
            check("ohne ffmpeg: WAV", typ == "audio/wav" and daten[:4] == b"RIFF", typ)
        try:
            sa.synthese("  \n  ", None)
            leer_ok = False
        except ValueError:
            leer_ok = True
        check("nur Leerraum -> ValueError (kein Prozess)", leer_ok)
        lang = sa.text_vorbereiten("a" * (sa.MAX_ZEICHEN + 500))
        check("Text auf MAX_ZEICHEN gedeckelt", len(lang) == sa.MAX_ZEICHEN, str(len(lang)))
    finally:
        sa.MODELL_ORDNER = alt_ordner
        sa._lauf = echter_lauf
        # Zuruecklegen – sonst saehe Abschnitt H die Attrappen statt des Moduls
        sa.laden_anstossen, sa.paket_vorhanden = echtes_anstossen, echtes_paket


# ── G. Endpunkt ──────────────────────────────────────────────────────────────
print("\n=== G. Endpunkte in main.py ===")
main_baum = ast.parse(MAIN.read_text(encoding="utf-8"))
fn = {n.name: n for n in ast.walk(main_baum) if isinstance(n, ast.AsyncFunctionDef)
      and n.name in ("tts_synthesize", "tts_voices")}
check("Positivkontrolle: beide Endpunkte gefunden", set(fn) == {"tts_synthesize", "tts_voices"}, str(set(fn)))


def to_thread_mit(knoten, attr):
    for c in ast.walk(knoten):
        if (isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr == "to_thread"
                and c.args and isinstance(c.args[0], ast.Attribute) and c.args[0].attr == attr):
            return True
    return False


def ausfuehren_mit(knoten, attr):
    for c in ast.walk(knoten):
        if (isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr == "ausfuehren"
                and c.args and isinstance(c.args[0], ast.Attribute) and c.args[0].attr == attr):
            return True
    return False


if "tts_synthesize" in fn:
    f = fn["tts_synthesize"]
    # Seit P11 (2026-12-07) ueber den eigenen TTS-Pool (``sprachausgabe.ausfuehren``) statt
    # ``asyncio.to_thread`` – die Deckel misst tests/test_tts_warteschlange.py.
    check("tts_synthesize: sprachausgabe.synthese ueber sprachausgabe.ausfuehren (nicht im Event-Loop)",
          ausfuehren_mit(f, "synthese"))
    check("tts_synthesize: kein edge_tts", not any(i.split(".")[0] == "edge_tts" for i in importe(f)))
if "tts_voices" in fn:
    f = fn["tts_voices"]
    ruft_katalog = any(isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr == "katalog"
                       for c in ast.walk(f))
    check("tts_voices: liefert sprachausgabe.katalog()", ruft_katalog)
    # Ohne ?locale= ALLE Stimmen: Einstellungen, Chat, Windows-App und Android fragen
    # ohne Parameter; mit Vorgabe "de-" zeigte die Auswahl nur Thorsten/Kerstin (2026-12-06).
    vorgaben = [c.args[1] for c in ast.walk(f)
                if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr == "get"
                and len(c.args) >= 1 and isinstance(c.args[0], ast.Constant) and c.args[0].value == "locale"
                and len(c.args) >= 2]
    check("tts_voices: ohne locale kein Sprachfilter (Vorgabe leer)",
          bool(vorgaben) and all(isinstance(v, ast.Constant) and v.value == "" for v in vorgaben), ast.dump(vorgaben[0]) if vorgaben else "kein get('locale', …)")
    check("tts_voices: kein edge_tts", not any(i.split(".")[0] == "edge_tts" for i in importe(f)))


# ── H. Verwaltung der Stimmen (Einstellungen) ────────────────────────────────
print("\n=== H. Stimmen verwalten: Zustand, Fortschritt, Loeschen, Rechte ===")
with tempfile.TemporaryDirectory() as tmp:
    alt_ordner = sa.MODELL_ORDNER
    sa.MODELL_ORDNER = Path(tmp)
    sa._laeuft.clear(); sa._fehler.clear(); sa._fortschritt.clear()
    try:
        k = "de-DE-Kerstin"
        e = sa.STIMMEN[k]
        z = sa.zustand(k)
        check("Positivkontrolle: Zustand traegt Name, Groesse, Lizenz",
              z.get("name") == k and z.get("groesse") == e["onnx"][0] + e["json"][0] and z.get("lizenz") == e["lizenz"], str(z))
        check("ohne Dateien: fehlt", z.get("zustand") == "fehlt", str(z))
        check("Vorgabestimme markiert, andere nicht",
              sa.zustand(sa.VORGABE["de"]).get("vorgabe") is True and z.get("vorgabe") is False)
        check("stimmen_status: alle Stimmen in Katalog-Reihenfolge",
              [x["name"] for x in sa.stimmen_status()] == list(sa.STIMMEN))

        # laden_anstossen ohne echten Faden: Fortschritt beginnt bei 0 von gesamt
        echter_faden = sa.threading.Thread

        class KeinFaden:
            def __init__(self, *a, **kw):
                pass

            def start(self):
                pass

        sa.threading.Thread = KeinFaden
        try:
            gestartet = sa.laden_anstossen(k)
            zweimal = sa.laden_anstossen(k)
        finally:
            sa.threading.Thread = echter_faden
        z = sa.zustand(k)
        check("laden_anstossen: startet einmal, zweiter Aufruf nicht", gestartet is True and zweimal is False)
        check("waehrend des Ladens: laedt mit 0 von gesamt",
              z.get("zustand") == "laedt" and z.get("geladen") == 0 and z.get("gesamt") == e["onnx"][0] + e["json"][0], str(z))
        check("loeschen waehrend des Ladens: abgewiesen", sa.modell_loeschen(k) is False)
        sa._laeuft.discard(k); sa._fortschritt.pop(k, None)

        sa._fehler[k] = "ConnectError: x"
        z = sa.zustand(k)
        check("nach Fehlschlag: fehler mit Grund", z.get("zustand") == "fehler" and "ConnectError" in z.get("fehler", ""), str(z))

        onnx, cfg = sa._pfade(k)
        for pfad, groesse in ((onnx, e["onnx"][0]), (cfg, e["json"][0])):
            with open(pfad, "wb") as f:
                f.truncate(groesse)
        (Path(tmp) / (onnx.name + ".teil")).write_bytes(b"rest")
        check("mit Dateien: installiert (Fehler von frueher zaehlt nicht mehr)", sa.zustand(k).get("zustand") == "installiert")
        check("loeschen: True", sa.modell_loeschen(k) is True)
        check("loeschen: Modell, Konfiguration und Teilstueck weg, Fehler vergessen",
              not onnx.exists() and not cfg.exists() and not list(Path(tmp).glob("*.teil")) and k not in sa._fehler,
              str(list(Path(tmp).iterdir())))
        check("nach dem Loeschen: fehlt", sa.zustand(k).get("zustand") == "fehlt")

        # Fortschritt waehrend _laden: melde() zaehlt die Bytes beider Dateien
        fake2 = FakeHttpx()
        fake2.daten = b"x" * 10
        sys.modules["httpx"] = fake2
        gesehen = []
        echtes_hole = sa._hole

        def hole_mit_blick(url, ziel, groesse, sha, melde=None):
            try:
                return echtes_hole(url, ziel, groesse, sha, melde=melde)
            finally:
                gesehen.append(list(sa._fortschritt.get(k) or []))

        sa._hole = hole_mit_blick
        try:
            sa._laeuft.add(k); sa._fortschritt[k] = [0, 999]
            sa._laden(k)   # scheitert an der Pruefsumme – gemessen wird der Zaehler
        finally:
            sa._hole = echtes_hole
            if echte_httpx is not None:
                sys.modules["httpx"] = echte_httpx
            else:
                sys.modules.pop("httpx", None)
        check("Fortschritt zaehlt die geladenen Bytes mit", bool(gesehen) and gesehen[0][:1] == [10], str(gesehen))
        check("nach dem Laden: Fortschritt und Lauf abgeraeumt", k not in sa._fortschritt and k not in sa._laeuft)
        sa._fehler.clear()
    finally:
        sa.MODELL_ORDNER = alt_ordner

routen = {}
for n in ast.walk(main_baum):
    if isinstance(n, ast.AsyncFunctionDef):
        for d in n.decorator_list:
            if (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.args
                    and isinstance(d.args[0], ast.Constant) and "tts/stimmen" in str(d.args[0].value)):
                routen[(d.func.attr, d.args[0].value)] = n
erwartet = {("get", "/api/settings/tts/stimmen"), ("post", "/api/settings/tts/stimmen/{kennung}/laden"),
            ("delete", "/api/settings/tts/stimmen/{kennung}")}
check("Positivkontrolle: drei Verwaltungs-Endpunkte unter /api/settings/", set(routen) == erwartet, str(sorted(routen)))


def nur_admin(fn):
    """Parameter mit Depends(require_local_auth) – die Admin-Schranke dieses Projekts."""
    for a, d in zip(reversed(fn.args.args), reversed(fn.args.defaults)):
        if (isinstance(d, ast.Call) and isinstance(d.func, ast.Name) and d.func.id == "Depends"
                and d.args and isinstance(d.args[0], ast.Name) and d.args[0].id == "require_local_auth"):
            return True
    return False


for r, fn in sorted(routen.items()):
    check(f"{r[0].upper()} {r[1]}: nur Admin (require_local_auth)", nur_admin(fn))
for r in (("post", "/api/settings/tts/stimmen/{kennung}/laden"), ("delete", "/api/settings/tts/stimmen/{kennung}")):
    fn = routen.get(r)
    if fn is None:
        continue
    prueft = any(isinstance(c, ast.Compare) and any(isinstance(o, ast.NotIn) for o in c.ops)
                 and isinstance(c.left, ast.Name) and c.left.id == "kennung" for c in ast.walk(fn))
    check(f"{r[0].upper()}: unbekannte Kennung wird abgewiesen (nur Katalog)", prueft)
    ereignisse = [c.args[0].value for c in ast.walk(fn) if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
                  and c.func.attr == "ereignis" and c.args and isinstance(c.args[0], ast.Constant)]
    check(f"{r[0].upper()}: im Sicherheitsprotokoll vermerkt", len(ereignisse) == 1, str(ereignisse))

spec = importlib.util.spec_from_file_location("agent_schluessel_p", ROOT / "backend" / "agent_schluessel.py")
ags = importlib.util.module_from_spec(spec)
try:
    spec.loader.exec_module(ags)
    check("Positivkontrolle: /api/tts gehoert dem Bereich sprache", ags.bereich_fuer_pfad("/api/tts") == "sprache")
    check("Verwaltung liegt AUSSERHALB der Agent-Schluessel-Bereiche",
          ags.bereich_fuer_pfad("/api/settings/tts/stimmen/de-DE-Thorsten/laden") == "")
except Exception as ex:  # noqa: BLE001
    check("agent_schluessel ladbar", False, str(ex))

print(f"\n{OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
