#!/usr/bin/env python3
"""Waechter: Befund R3 (2026-12-21) – Anmelde-Drossel fuer unbewaehrte Zugangsdaten.

Befund: Die Drossel des Verbindungstests (Befund 12) bremste nur Formularwerte.
Wer einen Zugang mit FREMDEM Anmeldenamen und geratenem Kennwort SPEICHERTE und
danach den gespeicherten Stand testete (oder eine Ordnerliste, eine SAP- bzw.
VEMAS-Abfrage startete), riet unbegrenzt Kennwoerter gegen beliebige AD-Konten
– ein neues Kennwort setzt Fehlerzaehler und Aussetzer zurueck.

Gemessen wird die WIRKUNG am echten Modul ``backend/anmelde_drossel.py`` und an
den echten Kontenmodulen (Sandkasten, Attrappe nur fuer ``backend.config``):
  A  Modul: Grenze je Auftraggeber (Admins groesser), Grenze je ZIELKONTO ueber
     mehrere Auftraggeber und unter der AD-Sperrgrenze, Normalisierung, Erfolg
     gibt das Zielkonto frei, abgewiesene Versuche zaehlen nicht, dauerhaft
     (ein NEUER Prozess sieht dieselben Zaehler), fail-closed bei unbuchbarer
     Datei, Spur ohne Kennwort.
  B  Abdruck/bewaehrt: Regel fuer Vermerk und Altbestand.
  C  E-Mail: der Weg aus dem Befund (speichern mit fremdem Namen, dann
     ``konto_fuer`` ohne Formular) wird gebucht und gedrosselt; Spur
     ``zugang_fremder_anmeldename``; nach einem Erfolg ist der Stand bewaehrt
     und wird NICHT mehr gebucht; neues Kennwort = wieder unbewaehrt;
     Anmeldefehler loescht den Vermerk; ``MailClient`` meldet den Erfolg.
  D  VEMAS: Aufloesen allein bucht nichts (Statusseite), die erste echte
     Anfrage bucht, ein Erfolg macht den Stand bewaehrt, gedrosselt = 429
     OHNE Netzzugriff und OHNE Anmeldefehler-Zaehlung.
  E  SAP: Wache haengt am persoenlichen Zugang, Erfolg macht bewaehrt.

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

OK = FAIL = 0


def pruefe(bed, text, detail=""):
    global OK, FAIL
    if bed:
        OK += 1
        print("  OK   %s" % text)
    else:
        FAIL += 1
        print("  FAIL %s%s" % (text, (" – %r" % (detail,)) if detail != "" else ""))


def abbruch(grund):
    print("ABBRUCH (konnte nicht laufen): %s" % grund)
    sys.exit(2)


# ── Attrappe fuer backend.config VOR jedem Import ───────────────────────────
_SKILLS = {"email": {"enabled": True, "config": {}},
           "sap": {"enabled": True, "config": {}},
           "vemas": {"enabled": True, "config": {}}}


class _Cfg:
    def get_skill_states(self):
        return _SKILLS

    def get_setting(self, key, default=None):
        return default

    def save_setting(self, key, value):
        pass


_cfg_mod = types.ModuleType("backend.config")
_cfg_mod.config = _Cfg()
sys.modules["backend.config"] = _cfg_mod

EREIGNISSE: list = []
_slog = types.ModuleType("backend.sicherheits_log")


def _ereignis(art, *, benutzer="", ip="", ergebnis="", **details):
    EREIGNISSE.append({"art": art, "benutzer": benutzer, "ergebnis": ergebnis, **details})
    return {}


_slog.ereignis = _ereignis
sys.modules["backend.sicherheits_log"] = _slog

try:
    import backend  # noqa: E402
    backend.sicherheits_log = _slog
    from backend import anmelde_drossel as DR  # noqa: E402
    from backend import mail_accounts as ma  # noqa: E402
    from backend import mail_client as mc  # noqa: E402
    from backend import sap_accounts as sa  # noqa: E402
    from backend import sap_client as sc  # noqa: E402
    from backend import vemas_accounts as vk  # noqa: E402
    from backend import vemas_client as vc  # noqa: E402
except Exception as e:  # noqa: BLE001
    abbruch("Import gescheitert: %r" % e)

TMP = Path(tempfile.mkdtemp(prefix="anmelde_drossel_"))
import atexit  # noqa: E402
import shutil  # noqa: E402
atexit.register(shutil.rmtree, TMP, True)

DR.STANDARD_ORDNER = TMP / "std"
for modul, datei, schluessel in ((ma, "email_accounts.json", ".mailkey"),
                                 (sa, "sap_accounts.json", ".sapkey"),
                                 (vk, "vemas_accounts.json", ".vemaskey")):
    modul.DATA_DIR = TMP
    modul.KONTEN_DATEI = TMP / datei
    modul.SCHLUESSEL_DATEI = TMP / schluessel
ECHT = ROOT / "data"
for modul in (ma, sa, vk):
    for name in ("DATA_DIR", "KONTEN_DATEI", "SCHLUESSEL_DATEI"):
        p = Path(getattr(modul, name)).resolve()
        if p == ECHT or ECHT in p.parents:
            abbruch("%s.%s zeigt in den echten Datenbestand" % (modul.__name__, name))
if (ECHT / DR.DATEINAME).exists():
    VORHER_ECHT = (ECHT / DR.DATEINAME).read_bytes()
else:
    VORHER_ECHT = None


class Uhr:
    jetzt = 2_000_000.0

    @classmethod
    def time(cls):
        return cls.jetzt


DR.time = Uhr


def neu():
    for f in list(TMP.glob("anmelde_drossel*")) + list((TMP / "std").glob("*")):
        f.unlink()
    EREIGNISSE.clear()
    Uhr.jetzt += 10 * max(DR.FENSTER_S, DR.ZIEL_FENSTER_S)


def buche(wer, ziel, **kw):
    try:
        DR.buchen(wer, "email", ziel, ordner=TMP, **kw)
        return True
    except DR.Gedrosselt:
        return False


def zaehler():
    try:
        return json.loads((TMP / DR.DATEINAME).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"benutzer": {}, "ziel": {}}


# ── 0. Positivkontrolle ─────────────────────────────────────────────────────
print("\n0. Positivkontrolle")
neu()
if not buche("m.muster", "opfer") or not (TMP / DR.DATEINAME).exists():
    abbruch("eine Buchung landet nicht in der Zaehlerdatei des Sandkastens")
pruefe(zaehler()["ziel"].get("opfer"), "Buchung steht je Zielkonto in der Datei", zaehler())
if not hasattr(ma, "bewaehrt") or not hasattr(vk, "bewaehrt") or not hasattr(sa, "bewaehrt"):
    abbruch("Kontenmodule ohne 'bewaehrt'")

# ── A. Modul ────────────────────────────────────────────────────────────────
print("\nA. Drossel-Modul")
pruefe(DR.ZIEL_MAX < 3, "Zielkonto unter der AD-Sperrgrenze 3", DR.ZIEL_MAX)
pruefe(DR.ZIEL_FENSTER_S >= 1800, "Zielfenster mindestens das AD-Fenster", DR.ZIEL_FENSTER_S)
pruefe(DR.MAX <= 10 and DR.MAX < DR.MAX_ADMIN <= 30, "Grenzen je Auftraggeber eng",
       (DR.MAX, DR.MAX_ADMIN))
neu()
erg = [buche("m.muster", "z%d" % i) for i in range(DR.MAX + 1)]
pruefe(erg == [True] * DR.MAX + [False], "je Auftraggeber: MAX gehen, dann gedrosselt", erg)
pruefe(buche("FIRMA\\M.Muster", "neu") is False, "Schreibweise des Auftraggebers zaehlt mit")
pruefe(buche("b.anders", "neu2") is True, "anderer Auftraggeber ist frei")
vor = zaehler()
buche("m.muster", "z99")
pruefe(zaehler() == vor, "ein abgewiesener Versuch wird NICHT gebucht", zaehler())
neu()
erg = [buche("angreifer%d" % i, "FIRMA\\Chef") for i in range(DR.ZIEL_MAX + 1)]
pruefe(erg[-1] is False and all(erg[:-1]),
       "je Zielkonto ueber MEHRERE Auftraggeber gedrosselt", erg)
pruefe(buche("noch.einer", "chef@firma.local") is False,
       "Zielkonto normalisiert (UPN = Domaene\\Name)")
try:
    DR.buchen("noch.einer", "email", "chef", ordner=TMP)
    pruefe(False, "Gedrosselt nennt den Grund 'ziel'")
except DR.Gedrosselt as g:
    pruefe(g.grund == "ziel" and g.minuten >= 1 and "Kontosperre" in str(g),
           "Gedrosselt nennt den Grund 'ziel' und eine Wartezeit", (g.grund, g.minuten, str(g)))
DR.erfolg("chef", TMP)
pruefe(buche("noch.einer", "chef") is True, "ein Erfolg gibt das Zielkonto frei (badPwdCount)")
neu()
erg = [buche("chef.admin", "a%d" % i, admin=True) for i in range(DR.MAX_ADMIN + 1)]
pruefe(erg[-1] is False and all(erg[:-1]), "Admin: groessere, aber begrenzte Grenze", erg)
neu()
DR.admin_pruefer = None
erg = [buche("chef.admin", "b%d" % i) for i in range(DR.MAX + 1)]
pruefe(erg[-1] is False, "ohne Admin-Pruefer gilt die strengere Grenze (fail-closed)", erg)
neu()
for i in range(DR.MAX):
    buche("m.muster", "c%d" % i)
Uhr.jetzt += DR.FENSTER_S + 1
pruefe(buche("m.muster", "c99") is True, "nach Ablauf des Fensters wieder frei")

# Dauerhaft: ein NEUER Prozess liest dieselben Zaehler.
neu()
for i in range(DR.ZIEL_MAX):
    buche("x%d" % i, "dauer.opfer")
skript = (
    "import sys,types,time\n"
    "sys.path.insert(0, %r)\n"
    "m=types.ModuleType('backend.sicherheits_log'); m.ereignis=lambda *a,**k: {}\n"
    "sys.modules['backend.sicherheits_log']=m\n"
    "from backend import anmelde_drossel as D\n"
    "D.time=types.SimpleNamespace(time=lambda: %r)\n"
    "try:\n"
    "    D.buchen('frisch', 'email', 'dauer.opfer', ordner=%r); print('FREI')\n"
    "except D.Gedrosselt: print('GEDROSSELT')\n"
) % (str(ROOT), Uhr.jetzt, str(TMP))
r = subprocess.run([sys.executable, "-I", "-c", skript], capture_output=True, text=True,
                   timeout=60, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
pruefe(r.stdout.strip() == "GEDROSSELT",
       "dauerhaft: ein neuer Prozess sieht die Zaehler (kein Speicher-Zaehler)",
       r.stdout + r.stderr[-300:])

# Fail-closed: Datei nicht schreibbar.
neu()
alt_schreiben = DR._schreiben


def _kaputt(*a, **k):
    raise OSError("Platte voll")


DR._schreiben = _kaputt
pruefe(buche("m.muster", "y") is False, "nicht buchbar = nicht anmelden (fail-closed)")
DR._schreiben = alt_schreiben
(TMP / DR.DATEINAME).write_text("{kaputt", encoding="utf-8")
pruefe(buche("m.muster", "y") is True, "unlesbare Datei sperrt nicht fuer immer")

# Spur.
neu()
for i in range(DR.MAX + 1):
    buche("m.muster", "s%d" % i, kennwort=True, anlass="formular")
e = [x for x in EREIGNISSE if x["art"] == "anmeldung_gedrosselt"]
pruefe(len(e) == 1 and e[0]["ergebnis"] == "gedrosselt" and e[0]["grund"] == "benutzer"
       and e[0]["kennwort_eingegeben"] is True and e[0]["bereich"] == "email",
       "Drosselung im Sicherheitsprotokoll (art, Grund, Bereich)", EREIGNISSE)
EREIGNISSE.clear()
DR.fremder_name_gespeichert("m.muster", "sap", "FIRMA\\Administrator")
DR.fremder_name_gespeichert("m.muster", "sap", "m.muster@firma.local")
pruefe(len(EREIGNISSE) == 1 and EREIGNISSE[0]["art"] == "zugang_fremder_anmeldename"
       and EREIGNISSE[0]["ziel_konto"] == "administrator",
       "fremder Anmeldename beim Speichern protokolliert, eigener nicht", EREIGNISSE)

# Wache: bucht hoechstens einmal, nur wenn verlangt.
neu()
w = DR.Wache("m.muster", "vemas", "w.ziel", buchen=True, ordner=TMP)
w.vor()
w.vor()
pruefe(len(zaehler()["benutzer"].get("m.muster", [])) == 1, "Wache bucht EINMAL je Client")
w2 = DR.Wache("m.muster", "vemas", "w.ziel2", buchen=False, ordner=TMP)
w2.vor()
pruefe("w.ziel2" not in zaehler()["ziel"], "Wache fuer bewaehrte Daten bucht nicht")

# ── B. Abdruck / bewaehrt ───────────────────────────────────────────────────
print("\nB. Bewaehrt-Regel")
a1 = DR.abdruck("mail", "FIRMA\\X", ["enc1"])
pruefe(a1 == DR.abdruck("mail", "x@firma.local", ["enc1"]) and a1 != DR.abdruck("mail", "x", ["enc2"]),
       "Abdruck: Name normalisiert, Geheimnis zaehlt")
pruefe(DR.bewaehrt_nach({"erfolg_abdruck": a1}, a1, True), "Vermerk == heute -> bewaehrt")
pruefe(not DR.bewaehrt_nach({"erfolg_abdruck": a1}, a1, False), "ohne Geheimnis nie bewaehrt")
pruefe(not DR.bewaehrt_nach({"erfolg_abdruck": ""}, a1, True), "leerer Vermerk -> unbewaehrt")
pruefe(not DR.bewaehrt_nach({"erfolg_abdruck": "alt"}, a1, True), "anderer Vermerk -> unbewaehrt")
pruefe(DR.bewaehrt_nach({"letzter_erfolg": 20, "geaendert": 10}, a1, True),
       "Altbestand: Erfolg nach letzter Aenderung -> bewaehrt")
pruefe(not DR.bewaehrt_nach({"letzter_erfolg": 10, "geaendert": 20}, a1, True),
       "Altbestand: Aenderung nach Erfolg -> unbewaehrt")
pruefe(not DR.bewaehrt_nach({"letzter_erfolg": 20, "geaendert": 10, "anmeldefehler": 1}, a1, True),
       "Altbestand mit Anmeldefehler -> unbewaehrt")

# ── C. E-Mail: der Weg aus dem Befund ───────────────────────────────────────
print("\nC. E-Mail: speichern mit fremdem Namen, dann ohne Formular anmelden")
_SKILLS["email"]["config"] = {"ews_url": "https://mail.firma.local/EWS/Exchange.asmx",
                              "server_zugriff_benutzer": "alice,bob"}
if not ma.server_zugriff("alice"):
    abbruch("Serverzugriff fuer den Pruefbenutzer nicht herstellbar")
neu()
ma.speichern("alice", {"adresse": "alice@firma.local", "benutzer": "FIRMA\\administrator",
                       "passwort": "Rate1!"})
fremd = [x for x in EREIGNISSE if x["art"] == "zugang_fremder_anmeldename"]
pruefe(fremd and fremd[0]["ziel_konto"] == "administrator" and fremd[0]["bereich"] == "email",
       "Speichern mit fremdem Anmeldenamen ist protokolliert", EREIGNISSE)
ergebnisse = []
for i in range(DR.ZIEL_MAX + 1):
    if i:
        ma.speichern("alice", {"passwort": "Rate%d!" % (i + 1)})   # neues Kennwort = Zaehler 0
    try:
        ma.konto_fuer("alice", trotz_aussetzer=True)
        ergebnisse.append("frei")
    except mc.MailFehler as f:
        ergebnisse.append(f.kategorie)
pruefe(ergebnisse == ["frei"] * DR.ZIEL_MAX + ["gedrosselt"],
       "gespeicherter, unbewaehrter Stand wird gebucht und gedrosselt (R3)", ergebnisse)
pruefe("administrator" in zaehler()["ziel"], "gebucht auf das Zielkonto aus dem Speichern")
ma.speichern("alice", {"adresse": "alice@firma.local"})
pruefe(not ma.bewaehrt(ma._laden()["alice"]),
       "Speichern ohne Kennwort macht einen unbewaehrten Stand NICHT bewaehrt")
pruefe(mc.klartext(mc.MailFehler("x", "gedrosselt")) == "x" and "gedrosselt" in mc.KATEGORIEN,
       "Kategorie 'gedrosselt' wird im Klartext weitergereicht")

neu()
ma.speichern("bob", {"adresse": "bob@firma.local", "passwort": "Richtig1!"})
k = ma.konto_fuer("bob", trotz_aussetzer=True)
pruefe(callable(k.bei_erfolg), "unbewaehrter Stand: Konto traegt einen Erfolgs-Rueckruf")


class _Kanal:
    kanal = "ews"

    def __init__(self, fehler=None):
        self.fehler = fehler

    def test(self):
        if self.fehler:
            raise self.fehler
        return {"ok": True}


cl = mc.MailClient.__new__(mc.MailClient)
cl.konto = k
cl.aktiver_kanal = ""
cl._kandidaten = lambda: [_Kanal()]
cl._ruf("test")
pruefe(ma.bewaehrt(ma._laden()["bob"]), "MailClient meldet den Erfolg -> Stand bewaehrt")
vor = zaehler()
k2 = ma.konto_fuer("bob", trotz_aussetzer=True)
pruefe(zaehler() == vor and k2.bei_erfolg is None,
       "bewaehrter Stand wird NICHT mehr gebucht (Automatik unbegrenzt)")
ma.speichern("bob", {"adresse": "bob@firma.local"})
pruefe(ma.bewaehrt(ma._laden()["bob"]), "Speichern ohne neues Kennwort laesst den Stand bewaehrt")
ma.speichern("bob", {"passwort": "Neu2!"})
pruefe(not ma.bewaehrt(ma._laden()["bob"]), "neues Kennwort -> wieder unbewaehrt")
ma.speichern("bob", {"benutzer": "FIRMA\\jemand"})
pruefe(not ma.bewaehrt(ma._laden()["bob"]), "neuer Anmeldename -> unbewaehrt")

neu()
ma.speichern("bob", {"benutzer": "", "passwort": "Richtig1!"})
k = ma.konto_fuer("bob", trotz_aussetzer=True)
cl.konto = k
cl._ruf("test")
pruefe(ma.bewaehrt(ma._laden()["bob"]), "Vorbedingung: bewaehrt")
k = ma.konto_fuer("bob", trotz_aussetzer=True)
cl.konto = k
cl._kandidaten = lambda: [_Kanal(mc.MailFehler("abgelehnt", "auth"))]
try:
    cl._ruf("test")
except mc.MailFehler:
    pass
ma.merke_ergebnis("bob", False, "abgelehnt", art="auth")
pruefe(not ma.bewaehrt(ma._laden()["bob"]), "Anmeldefehler -> nicht mehr bewaehrt")

# C2. Kennwort in der Domaene gewechselt, die Regel-Automatik laeuft weiter
# (Review 2026-12-22): sie verbrauchte mit dem ALTEN Kennwort beide Plaetze des
# Zielkontos, das richtige neue wurde bis zu 30 Minuten lang abgewiesen.
print("\nC2. AD-Kennwort gewechselt: die Automatik laesst dem neuen Kennwort Platz")


def anmelden(fehler=None, **kw):
    """Ein Anmeldeversuch wie im Regel-Lauf bzw. Test; Rueckgabe: Ausgang."""
    try:
        cl.konto = ma.konto_fuer("bob", **kw)
    except mc.MailFehler as f:
        ma.merke_ergebnis("bob", False, str(f), f.kategorie)
        return f.kategorie
    cl._kandidaten = lambda: [_Kanal(mc.MailFehler("abgelehnt", "auth") if fehler else None)]
    try:
        cl._ruf("test")
    except mc.MailFehler as f:
        ma.merke_ergebnis("bob", False, str(f), f.kategorie)
        return f.kategorie
    ma.merke_ergebnis("bob", True)
    return "ok"


_uhr = {"t": time.time()}
_zeit_ma, _zeit_dr = ma.time, DR.time
ma.time = DR.time = types.SimpleNamespace(time=lambda: _uhr["t"], strftime=time.strftime,
                                          localtime=time.localtime, sleep=lambda s: None)
try:
    neu()
    ma.speichern("bob", {"passwort": "Alt1!"})
    pruefe(anmelden(trotz_aussetzer=True) == "ok" and ma.bewaehrt(ma._laden()["bob"]),
           "Vorbedingung: bewaehrter Zugang")
    pruefe(anmelden(fehler=True) == "auth" and len(zaehler()["ziel"].get("bob@firma.local")
                                                   or zaehler()["ziel"].get("bob") or []) == 1,
           "Ablehnung bewaehrter Daten zaehlt am Zielkonto mit", zaehler())
    takte = []
    for _ in range(5):
        _uhr["t"] += 300
        takte.append(anmelden(fehler=True))
    pruefe(takte == ["eingabe"] * 5, "danach meldet sich die Automatik im Fenster nicht mehr an", takte)
    pruefe(int(ma._laden()["bob"].get("anmeldefehler") or 0) == 1, "Warten zaehlt nicht als Anmeldefehler")
    stand = ma._laden()
    ma.speichern("bob", {"passwort": "Neu1!"})
    pruefe(anmelden() == "ok", "neues Kennwort: laeuft sofort, auch in der Automatik")
    ma._speichern(stand)
    DR._datei(ma.DATA_DIR).unlink(missing_ok=True)
    DR.fehlschlag_nachbuchen("bob@firma.local", ma.DATA_DIR)
    pruefe(anmelden(trotz_aussetzer=True) == "ok", "von Hand ist ein Versuch frei, und er gelingt")
    pruefe(anmelden() == "ok", "danach laeuft die Automatik wieder")
    pruefe(anmelden(fehler=True) == "auth", "Vorbedingung: erneut abgelehnt")
    _uhr["t"] += DR.ZIEL_FENSTER_S + 1
    pruefe(anmelden(fehler=True) == "auth", "nach dem Fenster genau ein neuer Versuch")
    pruefe(anmelden(fehler=True) == "eingabe", "und wieder Pause")
    _uhr["t"] += DR.ZIEL_FENSTER_S + 1
    anmelden(fehler=True)
    pruefe(bool(ma._laden()["bob"].get("ausgesetzt")), "nach drei Ablehnungen ausgesetzt wie bisher")
finally:
    ma.time, DR.time = _zeit_ma, _zeit_dr

# ── D. VEMAS ────────────────────────────────────────────────────────────────
print("\nD. VEMAS: gebucht wird an der Anmeldung, nicht beim Aufloesen")
_SKILLS["vemas"]["config"] = {"base_url": "https://vemas.firma.local/api", "read_only": True}
NETZ: list = []


class _Antwort:
    def __init__(self, status):
        self.status_code = status
        self.text = "{}"
        self.headers = {}
        self.url = "x"

    def json(self):
        return {}


ANTWORT = {"status": 200}


def _request(m, url, **kw):
    NETZ.append(url)
    return _Antwort(ANTWORT["status"])


vc.requests.request = _request
neu()
vk.speichern("carol", {"auth_kind": "basic", "username": "FIRMA\\chef", "password": "Rate1!"})
pruefe(any(x["art"] == "zugang_fremder_anmeldename" and x["bereich"] == "vemas" for x in EREIGNISSE),
       "VEMAS: fremder Anmeldename beim Speichern protokolliert")
z = vk.aufloesen("carol")
if z.get("quelle") != vk.QUELLE_PERSOENLICH:
    abbruch("VEMAS: persoenlicher Zugang nicht aufloesbar: %r" % z)
pruefe("chef" not in zaehler()["ziel"], "Aufloesen allein (Statusseite) bucht nichts")
c = z["client"]
try:
    c.anfrage("GET", "/x")
except Exception as e:  # noqa: BLE001
    pruefe(False, "erste Anfrage laeuft", repr(e))
pruefe(len(zaehler()["benutzer"].get("carol", [])) == 1 and "chef" not in zaehler()["ziel"],
       "erste echte Anfrage bucht EINMAL, der Erfolg gibt das Zielkonto wieder frei", zaehler())
pruefe(vk.bewaehrt("carol"), "Erfolg -> Stand bewaehrt")
vor = zaehler()
vk.aufloesen("carol")["client"].anfrage("GET", "/y")
pruefe(zaehler() == vor, "bewaehrter Stand bucht nicht mehr")

neu()
ANTWORT["status"] = 401
for i in range(DR.ZIEL_MAX):
    vk.speichern("carol", {"password": "Neu%d!" % i})
    try:
        vk.aufloesen("carol", trotz_aussetzer=True)["client"].anfrage("GET", "/z")
    except vc.VemasError:
        pass
pruefe(not vk.bewaehrt("carol"), "401 -> unbewaehrt")
vk.speichern("carol", {"password": "NochEins!"})
NETZ.clear()
fehler = None
try:
    vk.aufloesen("carol", trotz_aussetzer=True)["client"].anfrage("GET", "/z")
except vc.VemasError as e:
    fehler = e
pruefe(fehler is not None and fehler.status == 429 and NETZ == [],
       "gedrosselt: 429 OHNE Netzzugriff", (fehler, NETZ))
pruefe(fehler is not None and not vk.ist_anmeldefehler(fehler),
       "429 zaehlt NICHT als Anmeldefehler (kein Aussetzer durch die Drossel)")
ANTWORT["status"] = 200

# ── E. SAP ──────────────────────────────────────────────────────────────────
print("\nE. SAP: Wache am persoenlichen Zugang")
_SKILLS["sap"]["config"] = {"allowed_hosts": "s4.firma.local"}
neu()


def _get(url, **kw):
    NETZ.append(url)
    return _Antwort(ANTWORT["status"])


sc.requests.get = _get
sa.speichern("dave", {"connection_type": "odata", "odata_base_url": "https://s4.firma.local/odata",
                      "username": "SAPADMIN", "password": "Rate1!"})
z = sa.aufloesen("dave")
if z.get("quelle") != sa.QUELLE_PERSOENLICH:
    abbruch("SAP: persoenlicher Zugang nicht aufloesbar: %r" % z.get("hinweis"))
pruefe(isinstance(z["client"].odata.wache, DR.Wache), "Wache haengt am OData-Kanal")
pruefe("sapadmin" not in zaehler()["ziel"], "Aufloesen allein bucht nichts")
z["client"].odata.get("/Svc/Set")
pruefe(len(zaehler()["benutzer"].get("dave", [])) == 1 and "sapadmin" not in zaehler()["ziel"],
       "erste Anfrage bucht, der Erfolg gibt den SAP-Benutzer wieder frei", zaehler())
pruefe(sa.bewaehrt("dave"), "Erfolg -> Stand bewaehrt")
pruefe(getattr(sa.aufloesen("dave")["client"].odata.wache, "_offen", True) is False,
       "bewaehrter Stand: Wache bucht nicht")

# ── Sandkasten ──────────────────────────────────────────────────────────────
nachher = (ECHT / DR.DATEINAME).read_bytes() if (ECHT / DR.DATEINAME).exists() else None
pruefe(nachher == VORHER_ECHT, "die echte Zaehlerdatei blieb unberuehrt")

print("\nERGEBNIS: %d OK, %d FAIL" % (OK, FAIL))
sys.exit(1 if FAIL else 0)
