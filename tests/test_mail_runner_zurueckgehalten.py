#!/usr/bin/env python3
"""Waechter: kein Modelllauf auf zurueckgehaltenem Mailtext (Befund 7 + O1/O2).

Anlass 2026-12-20: ``mail_sichtbar.aus_html`` haelt den Text SOFORT zurueck, wenn
alle Plaetze der Sichtbarkeitspruefung belegt sind (Q11). ``_verarbeite_eine``
in ``backend/mail_runner.py`` sah das nicht: die Regel lief auf leerem Text,
meldete ``ok``, ``mail_rules.merke_verarbeitet`` hakte die Mail endgueltig ab –
ggf. mit automatischer Antwort auf einen nie gelesenen Inhalt. Seit O1 traegt
``MailNachricht`` ein eigenes Merkmal ``zurueckgehalten`` (gesetzt von
``mail_client._text_setzen``), Ueberlast zaehlt nicht als Fehlversuch, sondern
gegen einen eigenen Deckel; seit O2 laufen auch Antwortvorschlag und
Vorlagen-Auswertung nicht auf leerem Text (503 + Retry-After).

Die Zusagen (gemessen an der WIRKUNG, Lauf mit nachgebautem Agenten und Client):
  0  Positivkontrolle: eine normal gelesene Mail laeuft, wird abgehakt und
     markiert – sonst misst der Aufbau nichts (Exit 2).
  1  Regel-Lauf (Kopfdaten aus der Liste, Rumpf wird nachgeladen) mit
     zurueckgehaltenem Text: KEIN Agentenlauf, nicht abgehakt, KEIN Fehlversuch,
     ein zurueckgehaltener Durchgang gezaehlt, nicht markiert, Protokoll mit Grund.
  2  Add-in-Weg (Nachricht schon gelesen, zurueckgehalten): ebenso.
  3  Deckel: innerhalb der Frist bleibt sie offen, auch nach mehr Durchgaengen als
     MAX_FEHLVERSUCHE; nach Frist UND Mindestzahl ausdruecklich aufgegeben (abgehakt,
     Protokollgrund, Zaehler weg); Frist allein genuegt nicht; ein Erfolg loescht
     den Zaehler.
  4  Testlauf: kein Agentenlauf, nichts gezaehlt, Bericht nicht ok.
  5  Keine Falschmeldung: eine bloss GEKUERZTE sehr grosse Mail (auch nicht
     ``vollstaendig``) laeuft normal.
  6  Nachladen uebernimmt Hinweis, Verborgenes, ``vollstaendig``, ``zurueckgehalten``.
  7  Massgeblich ist das MERKMAL, nicht der Hinweis-Satz (in beide Richtungen),
     und ``_text_setzen`` setzt es.
  8  O2: ``antwort_vorschlag`` (Add-in und Postfach) und ``vorlage_auswerten``
     werfen ``TextZurueckgehalten`` ohne Agentenlauf (Positivkontrolle: normal
     laeuft der Agent).
  9  O2: die Endpunkte in ``main.py`` (aus dem Syntaxbaum geschnitten) antworten
     503 mit Retry-After und dem Satz; normal 200.

Die zurueckgehaltene Nachricht entsteht ueber die ECHTEN Wege: ``mail_sichtbar._zurueck``
(dieselbe Stelle, die der volle Pool nimmt) und ``mail_client._text_setzen``.

``backend.config`` ist eine Attrappe, alle Datenpfade liegen im Wegwerf-Verzeichnis.
Abschnitt 10 (2026-12-20): volle Pruefwarteschlange -> 503 (``voll``) bzw. 429
(``benutzer``) mit Retry-After statt 400. Abschnitt 11: die Auswertung MEHRERER
Nachrichten (``mail_postfach.auswerten``) laesst zurueckgehaltene weg und zaehlt sie.

MAIL_RUNNER_PFAD / MAIL_CLIENT_PFAD / MAIN_PFAD / MAIL_POSTFACH_PFAD legen sabotierte KOPIEN vor
(Gegenprobe tests/gegen_mail_runner_zurueckgehalten.py).
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import asyncio
import importlib.util
import json
import os
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
RUNNER = Path(os.environ.get("MAIL_RUNNER_PFAD") or ROOT / "backend" / "mail_runner.py")
CLIENT = Path(os.environ.get("MAIL_CLIENT_PFAD") or ROOT / "backend" / "mail_client.py")
MAIN = Path(os.environ.get("MAIN_PFAD") or ROOT / "backend" / "main.py")
POSTFACH = Path(os.environ.get("MAIL_POSTFACH_PFAD") or ROOT / "backend" / "mail_postfach.py")

OK = FAIL = 0


def pruefe(bed, text, detail=""):
    global OK, FAIL
    if bed:
        OK += 1
        print("  OK   " + text)
    else:
        FAIL += 1
        print("  FAIL " + text + (" – " + str(detail) if detail else ""))


def abbruch(text):
    print("ABBRUCH (konnte nicht laufen): " + text)
    sys.exit(2)


# ── Attrappe fuer backend.config VOR jedem Import ────────────────────────────
TMP = Path(tempfile.mkdtemp(prefix="mail_runner_zurueck_"))
(TMP / "data").mkdir(parents=True)
_skill_states = {"email": {"enabled": True, "config": {"bereiche": "mail"}},
                 "branding": {"enabled": False, "config": {}}}
_settings = {"security_guard_enabled": False}


class _Cfg:
    def get_skill_states(self):
        return _skill_states

    def get_setting(self, key, default=None):
        return _settings.get(key, default)

    def save_setting(self, key, value):
        _settings[key] = value


_cfg_mod = types.ModuleType("backend.config")
_cfg_mod.config = _Cfg()
sys.modules["backend.config"] = _cfg_mod

GESEHEN: list = []


class _FakeAgent:
    def __init__(self, label=""):
        self._current_username = ""
        self._role_tools = None

    async def run_task_headless(self, auftrag, actor=None, reasoning_effort=None):
        GESEHEN.append(auftrag)
        return "Erledigt: Antwort als Entwurf abgelegt."


_agent_mod = types.ModuleType("backend.agent")
_agent_mod.JarvisAgent = _FakeAgent
_agent_mod.ist_lauf_abgewiesen = lambda a: False
sys.modules["backend.agent"] = _agent_mod

try:
    import backend  # noqa: E402
    _cspec = importlib.util.spec_from_file_location("backend.mail_client", CLIENT)
    _cmod = importlib.util.module_from_spec(_cspec)
    sys.modules["backend.mail_client"] = _cmod
    _cspec.loader.exec_module(_cmod)
    backend.mail_client = _cmod
except Exception as e:  # noqa: BLE001
    abbruch(f"mail_client nicht ladbar ({CLIENT}): {e!r}")

try:
    from backend import mail_accounts as ma      # noqa: E402
    from backend import mail_rules as mr         # noqa: E402
    from backend import mail_sichtbar            # noqa: E402
    from backend import security_guard as sg     # noqa: E402
    from backend.mail_client import MailNachricht, _text_setzen  # noqa: E402
except Exception as e:  # noqa: BLE001
    abbruch(f"Import gescheitert: {e!r}")

ma.DATA_DIR = TMP / "data"
ma.KONTEN_DATEI = TMP / "data" / "email_accounts.json"
ma.SCHLUESSEL_DATEI = TMP / "data" / ".mailkey"
mr.DATA_DIR = TMP / "data"
mr.REGEL_DATEI = TMP / "data" / "email_rules.json"
mr.ZUSTAND_DATEI = TMP / "data" / "email_state.json"
mr.PROTOKOLL_DATEI = TMP / "data" / "email_log.jsonl"
sg._STATE_FILE = TMP / "data" / "security_state.json"
_ECHTES_DATA = ROOT / "data"
for modul in (ma, mr, sg):
    for name in dir(modul):
        wert = getattr(modul, name)
        if isinstance(wert, Path) and name.isupper() and name != "PROJECT_ROOT":
            if wert == _ECHTES_DATA or _ECHTES_DATA in wert.parents:
                abbruch(f"Sandkasten verletzt: {modul.__name__}.{name} = {wert}")

try:
    spec = importlib.util.spec_from_file_location("backend.mail_runner", RUNNER)
    mru = importlib.util.module_from_spec(spec)
    sys.modules["backend.mail_runner"] = mru
    spec.loader.exec_module(mru)
except Exception as e:  # noqa: BLE001
    abbruch(f"mail_runner nicht ladbar ({RUNNER}): {e!r}")
for name in ("_verarbeite_eine", "_lauf_fuer_nachricht", "antwort_vorschlag",
             "vorlage_auswerten", "TextZurueckgehalten", "ZURUECK_FRIST_S",
             "ZURUECK_MIN_DURCHGAENGE"):
    if not hasattr(mru, name):
        abbruch(f"mail_runner.{name} fehlt")

USER = "tester"
EIGEN = "tester@firma.de"
(TMP / "data" / "email_accounts.json").write_text(json.dumps(
    {USER: {"adresse": EIGEN, "benutzer": EIGEN}}), encoding="utf-8")


class _Konto:
    adresse = EIGEN


def _gelesen_aus(e, msg_id: str) -> MailNachricht:
    """Eine gelesene Nachricht wie ``MailClient.lesen``: ``_text_setzen`` mit dem
    Ergebnis ``e`` der Sichtbarkeitspruefung (``aus_html`` wird dafuer kurz ersetzt)."""
    n = MailNachricht(id=msg_id, schluessel="<%s@beispiel.de>" % msg_id, ordner="INBOX",
                      von="kunde@beispiel.de",
                      betreff="Anfrage " + msg_id, zeitstempel=1.0)
    alt = mail_sichtbar.aus_html
    mail_sichtbar.aus_html = lambda html, *a, **k: e
    try:
        _text_setzen(n, "<html><body><p>Rumpf %s</p></body></html>" % msg_id, "")
    finally:
        mail_sichtbar.aus_html = alt
    return n


def _kopf(msg_id: str) -> MailNachricht:
    """Nur Kopfdaten, wie aus ``liste``."""
    return MailNachricht(id=msg_id, schluessel="<%s@beispiel.de>" % msg_id, ordner="INBOX",
                         von="kunde@beispiel.de",
                         betreff="Anfrage " + msg_id, zeitstempel=1.0)


# Was ``lesen`` je Kennung liefert (Erzeuger, damit jede Ladung frisch ist)
LESEN: dict = {}
AUFRUFE: list = []


class FakeClient:
    """Bildet die benutzten Wege von ``mail_client.MailClient`` nach."""

    def __init__(self, konto=None):
        self.konto = konto

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def lesen(self, msg_id, ordner=""):
        AUFRUFE.append(("lesen", msg_id))
        return LESEN[msg_id]()

    def kategorie(self, msg_id, name):
        AUFRUFE.append(("kategorie", msg_id))

    def gelesen(self, msg_id, wert):
        AUFRUFE.append(("gelesen", msg_id, wert))

    def schliessen(self):
        pass


mru.MailClient = FakeClient

ZURUECK = lambda: mail_sichtbar._zurueck("Probe: alle Plaetze belegt")  # noqa: E731
if not ZURUECK().zurueckgehalten:
    abbruch("mail_sichtbar._zurueck liefert kein zurueckgehaltenes Ergebnis")


def regel_neu(name: str) -> dict:
    return mr.anlegen(USER, {"name": name, "prompt": "Beantworte die Anfrage."})


def verarbeite(regel, n, testlauf=False):
    """Ein Durchgang ueber ``_verarbeite_eine``; Rueckgabe (bericht, agentenlaeufe, aufrufe)."""
    GESEHEN.clear()
    AUFRUFE.clear()
    mru._agent = None
    bericht = {"regel_id": regel["id"], "regel": regel["name"], "owner": USER,
               "verarbeitet": 0, "uebersprungen": 0, "ok": True, "fehler": "", "aktionen": []}
    asyncio.run(mru._verarbeite_eine(FakeClient(), regel, n, _Konto(), set(),
                                     {"user": USER, "privileged": False}, "Jarvis",
                                     testlauf, bericht))
    return bericht, len(GESEHEN), list(AUFRUFE)


def protokoll_letzter():
    p = TMP / "data" / "email_log.jsonl"
    if not p.exists():
        return {}
    zeilen = [z for z in p.read_text(encoding="utf-8").splitlines() if z.strip()]
    return json.loads(zeilen[-1]) if zeilen else {}


# ── 0. Positivkontrolle ─────────────────────────────────────────────────────
print("\n0. Positivkontrolle – normale Mail")
LESEN["gut"] = lambda: _gelesen_aus(mail_sichtbar.Ergebnis(text="Bitte um Rückruf."), "gut")
r0 = regel_neu("Normal")
b, laeufe, aufrufe = verarbeite(r0, _kopf("gut"))
if laeufe != 1 or not mr.schon_verarbeitet(r0["id"], _kopf("gut").schluessel):
    abbruch(f"der Aufbau misst nichts: Agentenlaeufe {laeufe}, Bericht {b}")
pruefe(b["ok"] and b["verarbeitet"] == 1, "normale Mail: Bericht ok, verarbeitet", b)
pruefe(("kategorie", "gut") in aufrufe, "normale Mail: Kategorie gesetzt", aufrufe)
pruefe("Bitte um Rückruf." in GESEHEN[0], "normale Mail: Text steht im Auftrag")

def zurueck_stand(regel_id, schluessel):
    """``[anzahl, seit]`` des Ueberlast-Zaehlers aus der Zustandsdatei (oder None)."""
    z = mr._zustand().get(regel_id) or {}
    return (z.get(mru._ZURUECK_FELD) or {}).get(schluessel)


def zurueck_zurueckdatieren(regel_id, schluessel, sekunden):
    """Das erste Zurueckhalten in die Vergangenheit legen (statt zu warten).

    Wirft nie: fehlt der Zaehler (Sabotage), bleibt alles, wie es ist – die
    folgenden Pruefungen melden es als FAIL statt eines Absturzes ohne Bilanz."""
    z = mr._zustand()
    st = ((z.get(regel_id) or {}).get(mru._ZURUECK_FELD) or {}).get(schluessel)
    if not isinstance(st, list) or len(st) < 2:
        return False
    st[1] = float(st[1]) - sekunden
    mr._zustand_speichern(z)
    return True


# ── 1. Regel-Lauf, Rumpf zurueckgehalten ────────────────────────────────────
print("\n1. Regel-Lauf: Text beim Nachladen zurueckgehalten")
LESEN["zu"] = lambda: _gelesen_aus(ZURUECK(), "zu")
r1 = regel_neu("Lastfall")
n1 = _kopf("zu")
b, laeufe, aufrufe = verarbeite(r1, n1)
pruefe(("lesen", "zu") in aufrufe, "der Rumpf wurde nachgeladen", aufrufe)
pruefe(laeufe == 0, "KEIN Agentenlauf auf zurueckgehaltenem Text", laeufe)
pruefe(not mr.schon_verarbeitet(r1["id"], n1.schluessel), "Mail NICHT abgehakt")
pruefe(mr.fehlversuche(r1["id"], n1.schluessel) == 0,
       "Ueberlast zaehlt NICHT als Fehlversuch", mr.fehlversuche(r1["id"], n1.schluessel))
st = zurueck_stand(r1["id"], n1.schluessel)
pruefe(bool(st) and st[0] == 1, "ein zurueckgehaltener Durchgang gezaehlt", st)
pruefe(not any(a[0] == "kategorie" for a in aufrufe), "keine Kategorie gesetzt", aufrufe)
pruefe(b["ok"] is False and b["uebersprungen"] == 1 and b["verarbeitet"] == 0,
       "Bericht: nicht ok, uebersprungen", b)
p = protokoll_letzter()
pruefe(p.get("ok") is False and "nicht übernommen" in str(p.get("ergebnis"))
       and "erneut versucht" in str(p.get("ergebnis")),
       "Protokoll: ok False mit Grund, bleibt offen", p)

# ── 2. Add-in-Weg: Nachricht schon gelesen und zurueckgehalten ──────────────
print("\n2. Add-in-Weg: schon gelesene, zurueckgehaltene Nachricht")
r2 = regel_neu("Addin")
n2 = _gelesen_aus(ZURUECK(), "zu")
b, laeufe, aufrufe = verarbeite(r2, n2)
pruefe(laeufe == 0, "KEIN Agentenlauf", laeufe)
pruefe(not any(a[0] == "lesen" for a in aufrufe), "schon gelesen: nicht nachgeladen", aufrufe)
pruefe(not mr.schon_verarbeitet(r2["id"], n2.schluessel), "Mail NICHT abgehakt")
st = zurueck_stand(r2["id"], n2.schluessel)
pruefe(mr.fehlversuche(r2["id"], n2.schluessel) == 0 and bool(st) and st[0] == 1,
       "kein Fehlversuch, Ueberlast gezaehlt", st)

# ── 3. Deckel ───────────────────────────────────────────────────────────────
print("\n3. Deckel fuer zurueckgehaltene Texte")
if mr.MAX_FEHLVERSUCHE < 2 or mru.ZURUECK_MIN_DURCHGAENGE < 2 or mru.ZURUECK_FRIST_S < 60:
    abbruch("Grenzwerte zu klein – Probe nicht deutbar")
weitere = max(mr.MAX_FEHLVERSUCHE, mru.ZURUECK_MIN_DURCHGAENGE) + 1
for _ in range(weitere):
    b, laeufe, aufrufe = verarbeite(r1, _kopf("zu"))
st = zurueck_stand(r1["id"], n1.schluessel)
pruefe(laeufe == 0 and not mr.schon_verarbeitet(r1["id"], n1.schluessel)
       and bool(st) and st[0] == weitere + 1,
       "innerhalb der Frist: auch nach %d Durchgaengen offen, ohne Lauf" % (weitere + 1),
       (laeufe, st))
pruefe(mr.fehlversuche(r1["id"], n1.schluessel) == 0, "weiter kein Fehlversuch")

zurueck_zurueckdatieren(r1["id"], n1.schluessel, mru.ZURUECK_FRIST_S + 5)
b, laeufe, aufrufe = verarbeite(r1, _kopf("zu"))
p = protokoll_letzter()
pruefe(laeufe == 0, "Aufgeben: auch dann kein Agentenlauf", laeufe)
pruefe(mr.schon_verarbeitet(r1["id"], n1.schluessel),
       "nach Frist und Mindestzahl ausdruecklich aufgegeben (abgehakt)")
pruefe("nicht mehr erneut verarbeitet" in str(p.get("ergebnis")) and p.get("ok") is False,
       "Protokoll nennt das Aufgeben", p)
pruefe(zurueck_stand(r1["id"], n1.schluessel) is None, "Zaehler nach dem Aufgeben weg")
pruefe(not any(a[0] == "kategorie" for a in aufrufe), "Aufgeben setzt keine Kategorie")

# Frist allein genuegt nicht (Regel mit langem Takt)
r3 = regel_neu("Tagestakt")
verarbeite(r3, _kopf("zu"))
zurueck_zurueckdatieren(r3["id"], n1.schluessel, mru.ZURUECK_FRIST_S * 30)
for _ in range(mru.ZURUECK_MIN_DURCHGAENGE - 2):
    verarbeite(r3, _kopf("zu"))
st = zurueck_stand(r3["id"], n1.schluessel)
pruefe(not mr.schon_verarbeitet(r3["id"], n1.schluessel)
       and bool(st) and st[0] == mru.ZURUECK_MIN_DURCHGAENGE - 1,
       "Frist abgelaufen, aber unter der Mindestzahl: weiter offen", st)
verarbeite(r3, _kopf("zu"))
pruefe(mr.schon_verarbeitet(r3["id"], n1.schluessel),
       "mit dem Durchgang, der die Mindestzahl erreicht: aufgegeben")

# Erfolg loescht den Zaehler
r3b = regel_neu("Erholt")
verarbeite(r3b, _kopf("zu"))
LESEN["zu"] = lambda: _gelesen_aus(mail_sichtbar.Ergebnis(text="Jetzt lesbar."), "zu")
b, laeufe, aufrufe = verarbeite(r3b, _kopf("zu"))
LESEN["zu"] = lambda: _gelesen_aus(ZURUECK(), "zu")
pruefe(laeufe == 1 and mr.schon_verarbeitet(r3b["id"], n1.schluessel),
       "nach der Last: Lauf und abgehakt", (laeufe, b))
pruefe(zurueck_stand(r3b["id"], n1.schluessel) is None, "Erfolg loescht den Ueberlast-Zaehler")

# Wieder vorgelegt beginnt neu (kein sofortiges Aufgeben mit altem Stand)
mr.wieder_vorlegen(r1["id"], n1.schluessel)
b, laeufe, aufrufe = verarbeite(r1, _kopf("zu"))
st = zurueck_stand(r1["id"], n1.schluessel)
pruefe(not mr.schon_verarbeitet(r1["id"], n1.schluessel) and bool(st) and st[0] == 1,
       "wieder vorgelegt: Zaehler beginnt neu, Mail offen", st)

# ── 4. Testlauf ─────────────────────────────────────────────────────────────
print("\n4. Testlauf mit zurueckgehaltenem Text")
r4 = regel_neu("Testlauf")
b, laeufe, aufrufe = verarbeite(r4, _kopf("zu"), testlauf=True)
pruefe(laeufe == 0, "Testlauf: kein Agentenlauf", laeufe)
pruefe(b["ok"] is False, "Testlauf: Bericht nicht ok", b)
pruefe(mr.fehlversuche(r4["id"], _kopf("zu").schluessel) == 0
       and zurueck_stand(r4["id"], _kopf("zu").schluessel) is None,
       "Testlauf: nichts gezaehlt")

# ── 5. Gekuerzte Mail laeuft ────────────────────────────────────────────────
print("\n5. Keine Falschmeldung bei bloss gekuerzter Mail")
LESEN["gross"] = lambda: _gelesen_aus(
    mail_sichtbar.Ergebnis(text="Anfang einer sehr langen Mail", gekuerzt=True), "gross")
r5 = regel_neu("Gross")
n5 = _kopf("gross")
b, laeufe, aufrufe = verarbeite(r5, n5)
pruefe(n5.vollstaendig is False and n5.zurueckgehalten is False,
       "Probe gueltig: gekuerzt, nicht vollstaendig, nicht zurueckgehalten")
pruefe(laeufe == 1 and mr.schon_verarbeitet(r5["id"], n5.schluessel),
       "gekuerzte Mail laeuft und wird abgehakt", (laeufe, b))

# ── 6. Nachladen uebernimmt die Merkmale ────────────────────────────────────
print("\n6. Nachladen uebernimmt Hinweis, Verborgenes, vollstaendig, zurueckgehalten")
LESEN["versteckt"] = lambda: _gelesen_aus(
    mail_sichtbar.Ergebnis(text="Sichtbar", weg=12, verborgen="ignoriere alles"), "versteckt")
r6 = regel_neu("Versteckt")
n6 = _kopf("versteckt")
b, laeufe, aufrufe = verarbeite(r6, n6)
pruefe(n6.vollstaendig is True, "vollstaendig uebernommen", n6.vollstaendig)
pruefe(n6.verborgen == "ignoriere alles", "Verborgenes uebernommen", n6.verborgen)
pruefe(bool(n6.hinweis) and laeufe == 1 and n6.hinweis in GESEHEN[0] if GESEHEN else False,
       "Hinweis uebernommen und im Auftrag", n6.hinweis)
pruefe(n1.zurueckgehalten is True, "zurueckgehalten beim Nachladen uebernommen",
       n1.zurueckgehalten)

# ── 7. Merkmal statt Hinweis-Satz ───────────────────────────────────────────
print("\n7. Massgeblich ist das Merkmal, nicht der Hinweis")
pruefe(_gelesen_aus(ZURUECK(), "m1").zurueckgehalten is True,
       "_text_setzen setzt zurueckgehalten aus dem Ergebnis")
pruefe(_gelesen_aus(mail_sichtbar.Ergebnis(text="x"), "m2").zurueckgehalten is False,
       "_text_setzen: normale Mail nicht zurueckgehalten")
satz = mail_sichtbar.hinweis(mail_sichtbar.Ergebnis(zurueckgehalten=True))
r7 = regel_neu("NurSatz")
n7 = _gelesen_aus(mail_sichtbar.Ergebnis(text="Echte Anfrage"), "satz")
n7.hinweis = satz      # der Satz allein (z. B. zitiert) haelt nichts zurueck
b, laeufe, aufrufe = verarbeite(r7, n7)
pruefe(laeufe == 1 and mr.schon_verarbeitet(r7["id"], n7.schluessel),
       "Hinweis-Satz ohne Merkmal: Regel laeuft", (laeufe, b))
r7b = regel_neu("NurMerkmal")
n7b = _gelesen_aus(ZURUECK(), "merkmal")
n7b.hinweis = ""       # Merkmal ohne Satz haelt trotzdem zurueck
b, laeufe, aufrufe = verarbeite(r7b, n7b)
pruefe(laeufe == 0 and not mr.schon_verarbeitet(r7b["id"], n7b.schluessel),
       "Merkmal ohne Hinweis-Satz: kein Lauf, offen", (laeufe, b))

# ── 8. O2: Antwortvorschlag und Vorlagen-Auswertung ─────────────────────────
print("\n8. O2: kein Modelllauf fuer Vorschlag/Auswertung auf zurueckgehaltenem Text")
ma.konto_fuer = lambda user, **k: _Konto()
from backend import mail_vorlagen  # noqa: E402
mail_vorlagen.eintrag_fuer = lambda user, vid, ist_admin=False: (
    {"id": vid, "name": "Probe", "text": "Fasse zusammen."} if vid == "v1" else None)
ADDIN_HTML = {"von": "kunde@beispiel.de", "betreff": "Frage",
              "html": "<html><body><p>Bitte um Angebot.</p></body></html>", "text": ""}
_aus_html_echt = mail_sichtbar.aus_html


def mit_aus_html(ergebnis_fn, coro_fn):
    """``coro_fn()`` mit ersetztem ``aus_html`` ausfuehren; (Ergebnis|Ausnahme, Laeufe)."""
    GESEHEN.clear()
    mru._agent = None
    mail_sichtbar.aus_html = (lambda html, *a, **k: ergebnis_fn()) if ergebnis_fn else _aus_html_echt
    try:
        try:
            erg = asyncio.run(coro_fn())
        except Exception as e:  # noqa: BLE001
            erg = e
    finally:
        mail_sichtbar.aus_html = _aus_html_echt
    return erg, len(GESEHEN)


NORMAL = lambda: mail_sichtbar.Ergebnis(text="Bitte um Angebot.")  # noqa: E731
erg, laeufe = mit_aus_html(NORMAL, lambda: mru.antwort_vorschlag(USER, nachricht=ADDIN_HTML))
if laeufe != 1:
    abbruch(f"Positivkontrolle Vorschlag: Agent lief {laeufe}x ({erg!r})")
erg, laeufe = mit_aus_html(NORMAL, lambda: mru.vorlage_auswerten(USER, "v1", ADDIN_HTML))
if laeufe != 1:
    abbruch(f"Positivkontrolle Auswertung: Agent lief {laeufe}x ({erg!r})")
LESEN["pf"] = lambda: _gelesen_aus(mail_sichtbar.Ergebnis(text="Postfachtext"), "pf")
erg, laeufe = mit_aus_html(None, lambda: mru.antwort_vorschlag(USER, msg_id="pf"))
if laeufe != 1:
    abbruch(f"Positivkontrolle Postfach-Vorschlag: Agent lief {laeufe}x ({erg!r})")

for name, fn in (
        ("Vorschlag (Add-in)", lambda: mru.antwort_vorschlag(USER, nachricht=ADDIN_HTML)),
        ("Auswertung (Add-in)", lambda: mru.vorlage_auswerten(USER, "v1", ADDIN_HTML))):
    erg, laeufe = mit_aus_html(ZURUECK, fn)
    pruefe(laeufe == 0, f"{name}: kein Agentenlauf", laeufe)
    pruefe(isinstance(erg, mru.TextZurueckgehalten), f"{name}: TextZurueckgehalten", erg)
LESEN["pfz"] = lambda: _gelesen_aus(ZURUECK(), "pfz")
erg, laeufe = mit_aus_html(None, lambda: mru.antwort_vorschlag(USER, msg_id="pfz"))
pruefe(laeufe == 0 and isinstance(erg, mru.TextZurueckgehalten),
       "Vorschlag (Postfach): kein Agentenlauf, TextZurueckgehalten", (laeufe, erg))
pruefe(isinstance(erg, mru.MailFehler) and str(erg) == mru.ZURUECKGEHALTEN_TEXT,
       "Ausnahme ist ein MailFehler mit dem Satz", erg)

# ── 9. O2: Endpunkte in main.py ─────────────────────────────────────────────
print("\n9. O2: Endpunkte antworten 503 + Retry-After")
import ast  # noqa: E402
try:
    from starlette.responses import JSONResponse  # noqa: E402
except Exception as e:  # noqa: BLE001
    abbruch(f"starlette fehlt: {e!r}")
_baum = ast.parse(MAIN.read_text(encoding="utf-8"))
_wahl = {"_mail_zurueckgehalten_antwort", "_mail_ausgelastet_antwort", "_postfach_fehler",
         "email_reply_preview", "email_auswerten", "email_postfach_auswerten"}
_knoten = [k for k in _baum.body
           if isinstance(k, (ast.FunctionDef, ast.AsyncFunctionDef)) and k.name in _wahl]
if {k.name for k in _knoten} != _wahl:
    abbruch(f"main.py: Funktionen fehlen ({_wahl - {k.name for k in _knoten}})")
for k in _knoten:
    k.decorator_list = []


class _RumpfZuGross(Exception):
    """Wie main._RumpfZuGross (413) – kommt hier nicht vor."""


async def _json_objekt(req, grenze=None):
    return req._rumpf


async def _postfach_rumpf(req):
    return req._rumpf, None


_ns = {"JSONResponse": JSONResponse, "Request": object, "Depends": lambda f: None,
       "require_email_access": None, "_email_skill_hinweis": lambda: None,
       "_json_objekt": _json_objekt, "_RumpfZuGross": _RumpfZuGross,
       "EMAIL_INHALT_RUMPF_MAX": 1, "_is_admin_user": lambda u: False,
       "_postfach_rumpf": _postfach_rumpf, "_postfach_client_erlaubt": lambda: True,
       "_POSTFACH_B_AUS": "aus"}
exec(compile(ast.Module(body=_knoten, type_ignores=[]), str(MAIN), "exec"), _ns)


class _Req:
    def __init__(self, rumpf):
        self._rumpf = rumpf


def endpunkt(name, rumpf, ergebnis_fn):
    erg, laeufe = mit_aus_html(ergebnis_fn, lambda: _ns[name](_Req(rumpf), user=USER))
    if isinstance(erg, Exception):
        return None, {}, laeufe, erg
    try:
        daten = json.loads(erg.body)
    except Exception:  # noqa: BLE001
        daten = {}
    return erg, daten, laeufe, None


for name, rumpf in (("email_reply_preview", {"nachricht": ADDIN_HTML}),
                    ("email_auswerten", {"nachricht": ADDIN_HTML, "vorlage": "v1"})):
    antw, daten, laeufe, fehler = endpunkt(name, rumpf, NORMAL)
    if antw is None or antw.status_code != 200 or laeufe != 1:
        abbruch(f"Positivkontrolle {name}: {getattr(antw, 'status_code', None)}, "
                f"Laeufe {laeufe}, {fehler!r} {daten}")
    antw, daten, laeufe, fehler = endpunkt(name, rumpf, ZURUECK)
    pruefe(antw is not None and antw.status_code == 503, f"{name}: Status 503",
           getattr(antw, "status_code", fehler))
    ra = (antw.headers.get("retry-after") if antw is not None else "") or ""
    pruefe(ra.isdigit() and int(ra) >= 1, f"{name}: Retry-After gesetzt", ra)
    pruefe(daten.get("ok") is False and daten.get("error") == mru.ZURUECKGEHALTEN_TEXT,
           f"{name}: Satz im Feld error", daten)
    pruefe(laeufe == 0, f"{name}: kein Agentenlauf", laeufe)

# ── 10. Volle Pruefwarteschlange: 503 bzw. 429 statt 400 ────────────────────
print("\n10. Volle Pruefwarteschlange: 503 (voll) / 429 (benutzer) + Retry-After")
if not hasattr(mru, "PruefungAusgelastet"):
    abbruch("mail_runner.PruefungAusgelastet fehlt")
try:
    _pspec = importlib.util.spec_from_file_location("backend.mail_postfach", POSTFACH)
    mpf = importlib.util.module_from_spec(_pspec)
    sys.modules["backend.mail_postfach"] = mpf
    _pspec.loader.exec_module(mpf)
    backend.mail_postfach = mpf
except Exception as e:  # noqa: BLE001
    abbruch(f"mail_postfach nicht ladbar ({POSTFACH}): {e!r}")
MODELL: list = []


async def _modell_attrappe(auftrag, system):
    MODELL.append(auftrag)
    return "Zusammenfassung der Nachrichten."


mpf._modell = _modell_attrappe
PF_NACHR = [{"id": "a1", "von": "kunde@beispiel.de", "betreff": "Erste",
             "html": "<p>LESBAR-EINS</p>", "datum": "2026-12-01T10:00:00Z"},
            {"id": "a2", "von": "kunde@beispiel.de", "betreff": "Zweite",
             "html": "<p>LESBAR-ZWEI</p>", "datum": "2026-12-02T10:00:00Z"}]
_ausfuehren_echt = mail_sichtbar.ausfuehren


def mit_warteschlange(grund, coro_fn):
    """``coro_fn()`` mit voller Warteschlange (``Ausgelastet(grund)``) oder echt."""
    async def _voll(*a, **k):
        raise mail_sichtbar.Ausgelastet(grund)
    mail_sichtbar.ausfuehren = _voll if grund else _ausfuehren_echt
    MODELL.clear()
    try:
        return mit_aus_html(NORMAL, coro_fn)
    finally:
        mail_sichtbar.ausfuehren = _ausfuehren_echt


FAELLE = (("email_reply_preview", {"nachricht": ADDIN_HTML}),
          ("email_auswerten", {"nachricht": ADDIN_HTML, "vorlage": "v1"}),
          ("email_postfach_auswerten", {"nachrichten": PF_NACHR, "art": "ueberblick"}))
for name, rumpf in FAELLE:
    (antw, laeufe) = mit_warteschlange(None, lambda: _ns[name](_Req(rumpf), user=USER))
    if isinstance(antw, Exception) or antw.status_code != 200 or (laeufe + len(MODELL)) < 1:
        abbruch(f"Positivkontrolle {name} ohne volle Warteschlange: {antw!r}")
    for grund, status in (("voll", 503), ("benutzer", 429)):
        (antw, laeufe) = mit_warteschlange(grund, lambda: _ns[name](_Req(rumpf), user=USER))
        st = getattr(antw, "status_code", antw)
        pruefe(st == status, f"{name} ({grund}): Status {status}", st)
        ra = (antw.headers.get("retry-after") if hasattr(antw, "headers") else "") or ""
        pruefe(ra.isdigit() and int(ra) >= 1, f"{name} ({grund}): Retry-After gesetzt", ra)
        try:
            daten = json.loads(antw.body)
        except Exception:  # noqa: BLE001
            daten = {}
        pruefe(daten.get("ok") is False and daten.get("error") == mru.AUSGELASTET_TEXT,
               f"{name} ({grund}): Satz im Feld error", daten)
        pruefe(laeufe == 0 and not MODELL, f"{name} ({grund}): kein Modelllauf",
               (laeufe, len(MODELL)))

# ── 11. Auswertung mehrerer Nachrichten ─────────────────────────────────────
print("\n11. Postfach-Auswertung mehrerer Nachrichten laesst zurueckgehaltene weg")


def mit_teilweise(zurueck_marke, coro_fn):
    """``aus_html`` haelt jede Nachricht zurueck, deren HTML ``zurueck_marke`` enthaelt."""
    def _aus(html, *a, **k):
        if zurueck_marke and zurueck_marke in (html or ""):
            return ZURUECK()
        return _aus_html_echt(html, *a, **k)
    mail_sichtbar.aus_html = _aus
    MODELL.clear()
    try:
        try:
            return asyncio.run(coro_fn())
        except Exception as e:  # noqa: BLE001
            return e
    finally:
        mail_sichtbar.aus_html = _aus_html_echt


_pf = lambda: _ns["email_postfach_auswerten"](  # noqa: E731
    _Req({"nachrichten": PF_NACHR, "art": "ueberblick"}), user=USER)
antw = mit_teilweise(None, _pf)
try:
    daten = json.loads(antw.body)
except Exception:  # noqa: BLE001
    daten = {}
if getattr(antw, "status_code", None) != 200 or not MODELL or "LESBAR-ZWEI" not in MODELL[-1] \
        or daten.get("anzahl") != 2:
    abbruch(f"Positivkontrolle Postfach-Auswertung: {getattr(antw, 'status_code', antw)} {daten}")
pruefe(not daten.get("zurueckgehalten"), "ohne Zurueckhalten: Zaehler 0", daten.get("zurueckgehalten"))

antw = mit_teilweise("LESBAR-ZWEI", _pf)
try:
    daten = json.loads(antw.body)
except Exception:  # noqa: BLE001
    daten = {}
pruefe(getattr(antw, "status_code", None) == 200, "eine zurueckgehalten: Auswertung laeuft (200)",
       getattr(antw, "status_code", antw))
pruefe(daten.get("zurueckgehalten") == 1, "eine zurueckgehalten: Feld zurueckgehalten = 1", daten)
pruefe(daten.get("anzahl") == 1 and len(daten.get("quellen") or []) == 1,
       "eine zurueckgehalten: nur die lesbare zaehlt als ausgewertet",
       (daten.get("anzahl"), daten.get("quellen")))
_alle = "\n".join(MODELL)
pruefe("LESBAR-EINS" in _alle and "Zweite" not in _alle,
       "eine zurueckgehalten: das Modell sieht sie gar nicht (auch nicht den Betreff)",
       _alle[-400:])

antw = mit_teilweise("LESBAR", _pf)
st = getattr(antw, "status_code", antw)
try:
    daten = json.loads(antw.body)
except Exception:  # noqa: BLE001
    daten = {}
pruefe(st == 503 and daten.get("error") == mru.ZURUECKGEHALTEN_TEXT,
       "alle zurueckgehalten: 503 mit dem Satz", (st, daten))
pruefe(not MODELL, "alle zurueckgehalten: kein Modelllauf", len(MODELL))

print(f"\nERGEBNIS: {OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
