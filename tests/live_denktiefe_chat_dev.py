#!/usr/bin/env python3
"""Live auf DEV: Denktiefe im Chat ueber die ECHTEN Endpunkte.

Gemessen wird, was die Einheitentests nicht beantworten koennen:
  * die Routen sind erreichbar (`/api/chat/sessions/{sid}/denktiefe` wird nicht
    von `/api/chat/sessions/{sid}` gefangen), ohne Anmeldung 401,
  * Vorgabe und Sitzungswahl landen im laufenden Dienst und kommen zurueck,
  * fremde Sitzung 404, unbekannte Stufe 400 – und deren Text kommt auf
    Englisch, wenn die Oberflaeche Englisch ist (server_texte.json),
  * Seite und Modul werden ausgeliefert.

⚠ AUFGERAEUMT WIRD DER VORGEFUNDENE ZUSTAND: die Vorgabe des Kontos wird
   vorher gelesen und am Ende genau so zurueckgeschrieben; die Testsitzung wird
   geloescht, an vorhandenen Chats wird nichts angefasst.

Aufruf auf DEV (stellt Tokens aus, braucht den Hauptschluessel):
    bash /opt/jarvis/deploy/als_dienst.sh venv/bin/python tests/live_denktiefe_chat_dev.py
"""
import json
import ssl
import sys
import urllib.error
import urllib.request

sys.path.insert(0, "/opt/jarvis")

BASIS = "https://127.0.0.1"
_ctx = ssl.create_default_context()
_ctx.check_hostname = False
_ctx.verify_mode = ssl.CERT_NONE

_ok = _fail = 0


def check(text, bed, info=""):
    global _ok, _fail
    if bed:
        _ok += 1
        print(f"  OK   {text}")
    else:
        _fail += 1
        print(f"  FAIL {text}" + (f"  [{info}]" if info else ""))


def ruf(pfad, methode="GET", rumpf=None, token=None, sprache=None):
    """(status, json|text)."""
    daten = json.dumps(rumpf).encode() if rumpf is not None else None
    r = urllib.request.Request(BASIS + pfad, data=daten, method=methode)
    if daten is not None:
        r.add_header("Content-Type", "application/json")
    if token:
        r.add_header("Authorization", "Bearer " + token)
    if sprache:
        r.add_header("Cookie", "jarvis_lang=" + sprache)
    try:
        with urllib.request.urlopen(r, context=_ctx, timeout=25) as a:
            roh = a.read().decode("utf-8", "replace")
            try:
                return a.status, json.loads(roh)
            except Exception:  # noqa: BLE001
                return a.status, roh
    except urllib.error.HTTPError as e:
        roh = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(roh)
        except Exception:  # noqa: BLE001
            return e.code, roh


print("=" * 74)
print("LIVE auf DEV: Denktiefe im Chat")
print("=" * 74)

from backend import main as bm  # noqa: E402

U = "jarvis"
TOKEN = bm.generate_token(U)
FREMD = bm.generate_token("ein.anderer")

st, d = ruf("/api/chat/denktiefe", token=TOKEN)
if st != 200 or not isinstance(d, dict) or "wert" not in d:
    print(f"ABBRUCH: Vorgabe nicht lesbar ({st} {str(d)[:200]})")
    sys.exit(2)
VOR = d["wert"]
print(f"vorgefundene Vorgabe von {U}: {VOR!r}\n")
check("Positivkontrolle: GET Vorgabe 200 mit Stufenliste",
      d.get("stufen") == ["off", "low", "medium", "high", "max"], repr(d))

SID = None
try:
    st, _ = ruf("/api/chat/denktiefe")
    check("ohne Anmeldung: 401", st == 401, st)

    st, d = ruf("/api/chat/denktiefe", "PUT", {"wert": "high"}, token=TOKEN)
    check("PUT Vorgabe 'high': 200", st == 200 and d.get("wert") == "high", f"{st} {d}")
    st, d = ruf("/api/chat/denktiefe", token=TOKEN)
    check("... und der Dienst liefert sie zurueck", d.get("wert") == "high", repr(d))
    # `ein.anderer` hat keine Chat-Freigabe: require_auth weist es VOR dem
    # Endpunkt ab. Das belegt die Tuer, nicht die Trennung je Konto (die misst
    # die Fremdsitzung unten und der Einheitentest an der Ablage).
    st, d = ruf("/api/chat/denktiefe", "PUT", {"wert": "max", "user": U}, token=FREMD)
    check("nicht freigegebenes Konto: von der Anmeldung abgewiesen (401/403)", st in (401, 403), f"{st} {d}")
    st, d = ruf("/api/chat/denktiefe", token=TOKEN)
    check("... und die Vorgabe blieb 'high'", d.get("wert") == "high", repr(d))

    st, d = ruf("/api/chat/denktiefe", "PUT", {"wert": "turbo"}, token=TOKEN)
    check("unbekannte Stufe: 400 mit deutschem Text",
          st == 400 and isinstance(d, dict) and d.get("error") == "Unbekannte Denktiefe.", f"{st} {d}")
    st, d = ruf("/api/chat/denktiefe", "PUT", {"wert": "turbo"}, token=TOKEN, sprache="en")
    check("... und auf Englisch bei englischer Oberflaeche",
          st == 400 and isinstance(d, dict) and d.get("error") == "Unknown reasoning depth.", f"{st} {d}")

    st, d = ruf("/api/chat/sessions", "POST", {"title": "Denktiefe-Probe"}, token=TOKEN)
    SID = (d.get("session") or {}).get("id") if isinstance(d, dict) else None
    if not SID:
        print(f"ABBRUCH: Testsitzung nicht angelegt ({st} {d})")
        sys.exit(2)
    st, d = ruf(f"/api/chat/sessions/{SID}", token=TOKEN)
    check("frische Sitzung: denktiefe_set False", st == 200 and d.get("denktiefe_set") is False, repr(d)[:200])

    st, d = ruf(f"/api/chat/sessions/{SID}/denktiefe", "PUT", {"wert": "low"}, token=TOKEN)
    check("PUT Sitzung 'low': 200 (Route nicht vom Einzelabruf gefangen)",
          st == 200 and isinstance(d, dict) and d.get("wert") == "low", f"{st} {d}")
    st, d = ruf(f"/api/chat/sessions/{SID}", token=TOKEN)
    check("Einzelabruf: low, gesetzt", d.get("denktiefe") == "low" and d.get("denktiefe_set") is True, repr(d)[:200])
    st, d = ruf(f"/api/chat/sessions/{SID}/denktiefe", "PUT", {"wert": "auto"}, token=TOKEN)
    st2, d2 = ruf(f"/api/chat/sessions/{SID}", token=TOKEN)
    check("'Auto' als eigene Wahl: '' und gesetzt",
          st == 200 and d2.get("denktiefe") == "" and d2.get("denktiefe_set") is True, repr(d2)[:200])
    # Die eigentliche Schranke: eine Sitzung eines ANDEREN Benutzers, auf
    # Dateiebene angelegt (eine zweite Anmeldung ist auf DEV nicht herstellbar).
    from backend import chat_sessions as cs
    FREMD_U = "pruef.fremd.denktiefe"
    if cs._user_dir(FREMD_U).exists():
        print(f"ABBRUCH: Ordner {cs._user_dir(FREMD_U)} existiert schon – nicht von dieser Probe.")
        sys.exit(2)
    try:
        fs = cs.create_session(FREMD_U, "Fremder Chat")
        cs.save_session_denktiefe(FREMD_U, fs["id"], "low")
        st, d = ruf(f"/api/chat/sessions/{fs['id']}/denktiefe", "PUT", {"wert": "max"}, token=TOKEN)
        check("⚠ FREMDE Sitzung mit gueltiger Anmeldung: 404", st == 404, f"{st} {d}")
        check("... und ihre Wahl blieb unangetastet",
              (cs.get_meta(FREMD_U, fs["id"]) or {}).get("denktiefe") == "low")
    finally:
        import shutil
        shutil.rmtree(cs._user_dir(FREMD_U), ignore_errors=True)
        check("Testbenutzer restlos entfernt", not cs._user_dir(FREMD_U).exists())

    st, html = ruf("/chat")
    check("chat.html ausgeliefert mit Pulldown und Modul",
          st == 200 and isinstance(html, str) and 'id="dt-wahl"' in html
          and "/static/js/denktiefe_chat.js?v=" in html, st)
    st, js = ruf("/static/js/denktiefe_chat.js")
    check("Modul ausgeliefert", st == 200 and isinstance(js, str) and "JarvisDenktiefe" in js, st)
finally:
    st, d = ruf("/api/chat/denktiefe", "PUT", {"wert": VOR}, token=TOKEN)
    st2, d2 = ruf("/api/chat/denktiefe", token=TOKEN)
    check(f"Vorgabe zurueckgestellt auf {VOR!r}", d2.get("wert") == VOR, repr(d2))
    if SID:
        st, _ = ruf(f"/api/chat/sessions/{SID}", "DELETE", token=TOKEN)
        check("Testsitzung geloescht", st == 200, st)

print("\n" + "=" * 74)
print(f"Ergebnis: {_ok} OK, {_fail} FAIL")
print("=" * 74)
sys.exit(1 if _fail else 0)
