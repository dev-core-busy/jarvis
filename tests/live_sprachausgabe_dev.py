#!/usr/bin/env python3
"""Live auf DEV: lokale Sprachausgabe (Piper) ueber ``/api/tts`` und ``/api/tts/voices``.

WARUM (2026-12-06): edge-tts ist entfernt – es schickte jeden vorgelesenen Text
an einen Microsoft-Dienst. Diese Probe misst am laufenden Dienst, dass die
Sprachausgabe lokal funktioniert UND verstaendliche Sprache erzeugt: die Antwort
geht zurueck durch die lokale Spracherkennung (``/api/stt``, Whisper), und der
Satz muss wieder herauskommen – sonst waere „liefert irgendein Audio" schon gruen.

Fehlt das Stimmenmodell noch, antwortet ``/api/tts`` mit 503 und laedt es im
Hintergrund (einmalig ~63 MB je Stimme); die Probe wartet darauf.

Veraendert am Serverzustand nur das: das Modell der Vorgabestimme liegt danach in
``data/tts/piper`` (das ist der gewollte Betriebszustand, kein Testrest).

Aufruf AUF dem Server (stellt ein Token aus, braucht den Hauptschluessel):
    cd /opt/jarvis && bash deploy/als_dienst.sh venv/bin/python tests/live_sprachausgabe_dev.py

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import json
import os
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/opt/jarvis")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "deploy"))
import ziele  # noqa: E402  (Testkonto aus .env, nie aus dem Repo)

BASIS = "https://127.0.0.1"
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE
SATZ = "Wie wird das Wetter morgen in Berlin?"
FRIST_LADEN = 600
_ok = _fail = 0


def check(cond, label, detail=""):
    global _ok, _fail
    if cond:
        _ok += 1
        print("  OK   %s" % label)
    else:
        _fail += 1
        print("  FAIL %s%s" % (label, (" – %s" % detail) if detail else ""))


def ruf(pfad, token=None, daten=None, typ=None):
    r = urllib.request.Request(BASIS + pfad, data=daten, method="POST" if daten is not None else "GET")
    if token:
        r.add_header("Authorization", "Bearer " + token)
    if typ:
        r.add_header("Content-Type", typ)
    try:
        with urllib.request.urlopen(r, context=CTX, timeout=300) as a:
            return a.status, a.read(), a.headers.get("content-type", "")
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers.get("content-type", "")


def js(roh):
    try:
        return json.loads(roh.decode() or "{}")
    except Exception:  # noqa: BLE001
        return {}


def dauer(audio: bytes, d: str) -> float:
    p = os.path.join(d, "a.mp3")
    with open(p, "wb") as f:
        f.write(audio)
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "default=nw=1:nk=1", p], capture_output=True, text=True, timeout=60)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def nach_webm(audio: bytes, d: str) -> bytes:
    q, z = os.path.join(d, "q.mp3"), os.path.join(d, "z.webm")
    with open(q, "wb") as f:
        f.write(audio)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", q, "-ac", "1", "-ar", "48000",
                    "-c:a", "libopus", z], check=True, timeout=60)
    with open(z, "rb") as f:
        return f.read()


from backend import main as M  # noqa: E402

BENUTZER = ziele.wert("JARVIS_DEV_TESTUSER")
tok = M.generate_token(BENUTZER)

print("Live DEV: lokale Sprachausgabe (Piper)")
st, _r, _t = ruf("/api/me", tok)
if st != 200:
    print("NICHT PRUEFBAR: /api/me -> %s (Testkonto nicht anmeldbar?)" % st)
    sys.exit(2)
check(True, "(Positivkontrolle) Testkonto angemeldet")

# ── Stimmenliste ────────────────────────────────────────────────────────────
st, roh, _t = ruf("/api/tts/voices", tok)
liste = js(roh) if st == 200 else []
namen = [v.get("name") for v in liste] if isinstance(liste, list) else []
check(st == 200 and "de-DE-Thorsten" in namen, "/api/tts/voices liefert die deutschen Stimmen", "%s %s" % (st, namen))
check(any(not n.startswith("de-") for n in namen), "ohne locale alle Sprachen (kein Vorgabe-Filter)", str(namen))
st, roh, _t = ruf("/api/tts/voices?locale=de-", tok)
check(st == 200 and js(roh) and all(v.get("name", "").startswith("de-") for v in js(roh)), "locale=de- liefert nur deutsche Stimmen")
st, roh, _t = ruf("/api/tts/voices?locale=fr-", tok)
check(st == 200 and {v.get("name") for v in js(roh)} >= {"fr-FR-Siwis"}, "locale=fr- liefert franzoesische Stimmen")

# ── Synthese; ein Altwert der edge-Zeit muss auf die Vorgabe fallen ───────────
koerper = json.dumps({"text": SATZ, "voice": "de-DE-ConradNeural"}).encode()
ende = time.monotonic() + FRIST_LADEN
st, audio, typ = ruf("/api/tts", tok, koerper, "application/json")
gewartet = 0
while st == 503 and "eingerichtet" in str(js(audio).get("error", "")) and time.monotonic() < ende:
    time.sleep(10)
    gewartet += 10
    st, audio, typ = ruf("/api/tts", tok, koerper, "application/json")
if gewartet:
    print("  (Stimme wurde eingerichtet, %d s gewartet)" % gewartet)
if st != 200:
    print("NICHT PRUEFBAR: /api/tts -> %s %s" % (st, audio[:300]))
    sys.exit(1 if st in (500, 503, 504) else 2)
check(typ.startswith("audio/mpeg"), "Antwort ist MP3 (wie die Clients erwarten)", typ)

t0 = time.monotonic()
st2, audio2, _t = ruf("/api/tts", tok, koerper, "application/json")
sek = time.monotonic() - t0
check(st2 == 200 and len(audio2) > 2000, "zweiter Aufruf mit geladenem Modell: 200 (%.1f s)" % sek, str(st2))
check(sek < 15, "zweiter Aufruf unter 15 s", "%.1f s" % sek)

with tempfile.TemporaryDirectory() as d:
    lang = dauer(audio, d)
    check(1.0 < lang < 15.0, "Dauer plausibel fuer einen Satz (%.1f s)" % lang)
    webm = nach_webm(audio, d)
for i in range(2):   # eine Modellantwort ist erst nach Wiederholung eine Messung
    st, roh, _t = ruf("/api/stt?lang=de", tok, webm, "audio/webm")
    text = str(js(roh).get("text", "")).lower()
    check(st == 200 and "wetter" in text and "berlin" in text,
          "Rueckweg ueber die Spracherkennung, Lauf %d: Satz erkannt" % (i + 1), repr(text))

# ── Schranken ───────────────────────────────────────────────────────────────
st, _r, _t = ruf("/api/tts", None, koerper, "application/json")
check(st == 401, "ohne Anmeldung -> 401", str(st))
st, _r, _t = ruf("/api/tts", tok, json.dumps({"text": "   "}).encode(), "application/json")
check(st == 400, "leerer Text -> 400", str(st))

# ── Verwaltung der Stimmen (Einstellungen, nur Admin) ───────────────────────
# Ueber HTTP messbar ist nur die SCHRANKE: die Admin-Erhoehung (Zahnrad + 2FA) lebt
# im Speicher des Dienstes, ein Token aus diesem Prozess kennt sie nicht – auch der
# bestehende Endpunkt /api/settings/stt antwortet hier 403 (DEV 2026-12-06 gemessen).
# Die Verwaltung selbst laeuft deshalb hier im Prozess, als Dienstbenutzer, mit echtem
# Download, echter Platte und echtem Loeschen – derselbe Code wie hinter dem Endpunkt.
# Stellt den VORGEFUNDENEN Zustand wieder her: fehlte Kerstin vorher, wird sie am
# Ende wieder entfernt (Register: eine Messung raet den Zustand nicht).
print("\nVerwaltung der Stimmen")
for pfad in ("/api/settings/tts/stimmen",):
    st, roh, _t = ruf(pfad, tok)
    check(st == 403, "GET %s ohne Admin-Erhoehung -> 403" % pfad, str(st))
st, roh, _t = ruf("/api/settings/tts/stimmen/de-DE-Kerstin/laden", tok, b"")
check(st == 403, "POST …/laden ohne Admin-Erhoehung -> 403", str(st))

from backend import sprachausgabe as SA  # noqa: E402
K = "de-DE-Kerstin"
vorher = SA.zustand(K)["zustand"]
check(SA.zustand("de-DE-Thorsten")["zustand"] == "installiert", "(Positivkontrolle) Thorsten liegt auf der Platte")
if vorher != "installiert":
    check(SA.laden_anstossen(K) is True, "Laden angestossen")
    prozent = set()
    ende = time.monotonic() + FRIST_LADEN
    while time.monotonic() < ende:
        z = SA.zustand(K)
        if z["zustand"] != "laedt":
            break
        if z.get("gesamt"):
            prozent.add(int(100 * z.get("geladen", 0) / z["gesamt"]))
        time.sleep(0.5)
    check(z["zustand"] == "installiert", "nach dem Laden: installiert (Pruefsumme passte)", str(z))
    check(len(prozent) >= 2, "Fortschritt bewegt sich (%s %%)" % sorted(prozent)[:12])
st, audio, typ = ruf("/api/tts", tok, json.dumps({"text": SATZ, "voice": K}).encode(), "application/json")
check(st == 200 and typ.startswith("audio/mpeg"), "Dienst spricht mit Kerstin", "%s %s" % (st, typ))
if vorher != "installiert":
    check(SA.modell_loeschen(K) is True and SA.zustand(K)["zustand"] == "fehlt",
          "entfernt -> fehlt (vorgefundener Zustand wiederhergestellt)", str(SA.zustand(K)))

print("\nErgebnis: %d OK, %d FAIL" % (_ok, _fail))
sys.exit(1 if _fail else 0)
