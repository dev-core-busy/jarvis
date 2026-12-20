#!/usr/bin/env python3
"""Waechter: Formular-Verbindungstests sind kein Kennwort-Orakel (Befund 12, 2026-12-20).

``POST /api/email/test``, ``/api/sap/test``, ``/api/vemas/test`` pruefen frei
eingegebene Konto/Kennwort-Paare gegen Exchange/SAP/VEMAS. Weil dabei
``abweichend`` gilt, unterbleibt ``merke_ergebnis`` – bis zum Befund ohne
Fehlerzaehler, Spur und Drossel (AD sperrt das Opferkonto nach wenigen
Fehlversuchen).

Die Zusagen – gemessen an der WIRKUNG: die ECHTEN Endpunkt-Funktionen und
Helfer werden am Syntaxbaum aus ``backend/main.py`` geschnitten und mit
Attrappen der Konten-/Client-Module AUSGEFUEHRT:
  0  Positivkontrolle: ein Formular-Test laeuft durch und erreicht den Client.
  1  Drossel je angemeldetem Benutzer: n Tests mit abweichenden Daten gehen,
     der n+1-te -> 429 mit verstaendlichem Text, OHNE Anmeldeversuch.
  2  EIN Zaehler fuer alle drei Bereiche (dasselbe AD-Konto steht dahinter).
  3  Administratoren: groessere, aber begrenzte Grenze.
  4  Der gespeicherte Stand (nicht abweichend) bleibt frei – Rueckweg aus dem Aussetzer.
  5  Zeitfenster: nach Ablauf wieder frei; Deckel fuer die Zahl der Benutzer.
  6  Spur (``sicherheits_log.ereignis``): fremdes Konto (normalisiert: Domaene/UPN),
     jeder Fehlschlag, jede Drosselung; eigener Erfolg ohne Eintrag; NIE ein Kennwort.

``backend.config`` wird nicht geladen. VERBINDUNGSTEST_MAIN legt eine sabotierte
KOPIE von main.py vor (Gegenprobe tests/gegen_verbindungstest_drossel.py).
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import ast
import asyncio
import json
import os
import sys
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tests" / "lib"))
from quell_ausschnitt import segment  # noqa: E402

MAIN = Path(os.environ.get("VERBINDUNGSTEST_MAIN") or REPO / "backend" / "main.py")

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


try:
    from starlette.responses import JSONResponse
except Exception as e:  # noqa: BLE001
    abbruch(f"starlette fehlt: {e!r}")

QUELLE = MAIN.read_text(encoding="utf-8")
BAUM = ast.parse(QUELLE)
FUNKTIONEN = ("_norm_login", "_formular_test_spur", "_formular_test_bremse",
              "_sap_formular_konto", "email_test", "sap_test_formular", "vemas_test_formular")
KONSTANTEN = ("_FORMULAR_TEST_FENSTER_S", "_FORMULAR_TEST_MAX", "_FORMULAR_TEST_MAX_ADMIN",
              "_FORMULAR_TEST_DECKEL", "_formular_tests")
gefunden = {}
for knoten in BAUM.body:
    if isinstance(knoten, (ast.FunctionDef, ast.AsyncFunctionDef)) and knoten.name in FUNKTIONEN:
        gefunden.setdefault(knoten.name, []).append(segment(QUELLE, knoten))
    elif isinstance(knoten, (ast.Assign, ast.AnnAssign)):
        ziele = knoten.targets if isinstance(knoten, ast.Assign) else [knoten.target]
        for z in ziele:
            if isinstance(z, ast.Name) and z.id in KONSTANTEN:
                gefunden.setdefault(z.id, []).append(segment(QUELLE, knoten))
fehlt = [n for n in FUNKTIONEN + KONSTANTEN if n not in gefunden]
if fehlt:
    abbruch(f"in main.py nicht gefunden: {fehlt}")
doppelt = [n for n, v in gefunden.items() if len(v) != 1]
pruefe(not doppelt, "jede Funktion/Konstante genau einmal auf Modulebene", doppelt)


# ── Attrappen ───────────────────────────────────────────────────────────────
class Uhr:
    jetzt = 1_000_000.0

    @classmethod
    def time(cls):
        return cls.jetzt


EREIGNISSE: list = []
ANMELDUNGEN: list = []      # jeder Versuch, der den Client erreicht: (bereich, konto)
ADMINS: set = set()


class _Slog:
    @staticmethod
    def ereignis(art, *, benutzer="", ip="", ergebnis="", **details):
        EREIGNISSE.append({"art": art, "benutzer": benutzer, "ip": ip,
                           "ergebnis": ergebnis, **details})
        return {}


class _Client:
    host = "192.0.2.10"


class Anfrage:
    """Nachbau von ``fastapi.Request`` im benutzten Umfang."""

    def __init__(self, rumpf=None):
        self.rumpf = rumpf
        self.client = _Client()
        self.headers = {"content-length": "0" if rumpf is None else str(len(json.dumps(rumpf)))}


async def _json_objekt(req):
    return dict(req.rumpf or {})


# E-Mail
class MailFehler(Exception):
    def __init__(self, text, kategorie="anmeldung"):
        super().__init__(text)
        self.kategorie = kategorie


MAIL = {"gespeichert": {"benutzer": "", "adresse": "", "passwort": "richtig"}, "ok_kennwort": "richtig"}


class _MailKonto:
    def __init__(self, benutzer, adresse, passwort):
        self.benutzer, self.adresse, self.passwort = benutzer, adresse, passwort

    def anmeldename(self):
        return (self.benutzer or "").strip() or (self.adresse or "").strip()


def _formular_weicht_ab(user, formular):
    if not formular:
        return False
    if str(formular.get("passwort") or "").strip():
        return True
    g = MAIL["gespeichert"]
    return any(str(formular.get(f) or "") != str(g.get(f) or "") for f in ("benutzer", "adresse")
               if f in formular)


def _konto_fuer(user, trotz_aussetzer=False, formular=None):
    g = dict(MAIL["gespeichert"])
    f = dict(formular or {})
    pw = str(f.pop("passwort", "") or "") or g["passwort"]
    g.update({k: v for k, v in f.items() if k in ("benutzer", "adresse")})
    return _MailKonto(g["benutzer"] or user, g["adresse"], pw)


class MailClient:
    def __init__(self, konto):
        self.konto = konto

    def test(self):
        ANMELDUNGEN.append(("email", self.konto.anmeldename()))
        if self.konto.passwort != MAIL["ok_kennwort"]:
            raise MailFehler("Anmeldung fehlgeschlagen", "anmeldung")
        return {"kanal": "ews"}

    def schliessen(self):
        pass


mail_accounts = types.ModuleType("backend.mail_accounts")
mail_accounts.formular_weicht_ab = _formular_weicht_ab
mail_accounts.konto_fuer = _konto_fuer
mail_accounts.merke_ergebnis = lambda *a, **k: None
mail_client = types.ModuleType("backend.mail_client")
mail_client.MailClient = MailClient
mail_client.MailFehler = MailFehler
mail_client.klartext = lambda f: str(f)


# SAP
class SapKontoFehler(Exception):
    pass


SAP = {"gespeichert": {"connection_type": "odata", "username": "", "password": "richtig"}}


def _sap_formular_cfg(user, felder):
    cfg = dict(SAP["gespeichert"])
    cfg["username"] = cfg["username"] or user
    getippt = {k: v for k, v in felder.items() if v not in ("", None)}
    cfg.update(getippt)
    abweichend = any(str(v) != str(SAP["gespeichert"].get(k) or "") for k, v in getippt.items())
    return cfg, abweichend


sap_accounts = types.ModuleType("backend.sap_accounts")
sap_accounts.formular_cfg = _sap_formular_cfg
sap_accounts.SapKontoFehler = SapKontoFehler
sap_accounts.GEHEIMFELDER = ("password", "bearer_token", "hana_password", "rfc_password")
sap_accounts.QUELLE_PERSOENLICH = "persoenlich"


class SapClient:
    def __init__(self, cfg=None):
        self.cfg = dict(cfg or {})


async def _sap_test_antwort(c, quelle, hinweis, user, merken=True):
    ct = c.cfg.get("connection_type")
    konto = c.cfg.get({"hana": "hana_user", "rfc": "rfc_user"}.get(ct, "username"))
    ANMELDUNGEN.append(("sap", konto))
    pw = c.cfg.get({"hana": "hana_password", "rfc": "rfc_password"}.get(ct, "password"))
    ok = pw == "richtig"
    return JSONResponse({"ok": ok, "configured": True, "quelle": quelle,
                         **({} if ok else {"error": "401", "status": 401})})


sap_client = types.ModuleType("backend.sap_client")
sap_client.SapClient = SapClient
sap_client.SapError = type("SapError", (Exception,), {})


# VEMAS
class VemasKontoFehler(Exception):
    pass


class VemasError(Exception):
    status = 401


VEMAS = {"gespeichert": {"auth_kind": "basic", "username": "", "password": "richtig"}}


def _vemas_formular_cfg(user, felder):
    cfg = dict(VEMAS["gespeichert"])
    cfg["username"] = cfg["username"] or user
    getippt = {k: v for k, v in felder.items() if v not in ("", None)}
    cfg.update(getippt)
    abweichend = any(str(v) != str(VEMAS["gespeichert"].get(k) or "") for k, v in getippt.items())
    return cfg, abweichend


class VemasClient:
    def __init__(self, cfg):
        self.cfg = dict(cfg)
        self.configured = True

    def test(self):
        ANMELDUNGEN.append(("vemas", self.cfg.get("username")))
        if self.cfg.get("password") != "richtig":
            raise VemasError("Anmeldung abgelehnt")
        return {"detail": "ok"}


vemas_accounts = types.ModuleType("backend.vemas_accounts")
vemas_accounts.formular_cfg = _vemas_formular_cfg
vemas_accounts.VemasKontoFehler = VemasKontoFehler
vemas_accounts.GEHEIMFELDER = ("password", "api_token")
vemas_accounts.QUELLE_PERSOENLICH = "persoenlich"
vemas_accounts.merke_ergebnis = lambda *a, **k: None
vemas_accounts.ist_anmeldefehler = lambda e: True
vemas_client = types.ModuleType("backend.vemas_client")
vemas_client.VemasClient = VemasClient
vemas_client.VemasError = VemasError

import backend  # noqa: E402
for name, modul in (("mail_accounts", mail_accounts), ("mail_client", mail_client),
                    ("sap_accounts", sap_accounts), ("sap_client", sap_client),
                    ("vemas_accounts", vemas_accounts), ("vemas_client", vemas_client)):
    sys.modules["backend." + name] = modul
    setattr(backend, name, modul)

NS = {
    "__name__": "main_ausschnitt", "asyncio": asyncio, "json": json, "time": Uhr,
    "Request": Anfrage, "JSONResponse": JSONResponse, "Depends": lambda f=None: None,
    "require_email_access": None, "require_sap_access": None, "require_vemas_access": None,
    "_json_objekt": _json_objekt, "_email_skill_hinweis": lambda: None,
    "_is_admin_user": lambda u: u in ADMINS, "_sicherheits_log": _Slog,
    "_sap_test_antwort": _sap_test_antwort,
}
try:
    for name in KONSTANTEN + FUNKTIONEN:
        exec(compile(gefunden[name][0], f"main.py:{name}", "exec"), NS)  # noqa: S102
except Exception as e:  # noqa: BLE001
    abbruch(f"Ausschnitt nicht ausfuehrbar: {e!r}")

MAX = NS["_FORMULAR_TEST_MAX"]
MAX_ADMIN = NS["_FORMULAR_TEST_MAX_ADMIN"]
FENSTER = NS["_FORMULAR_TEST_FENSTER_S"]
DECKEL = NS["_FORMULAR_TEST_DECKEL"]
if not (isinstance(MAX, int) and isinstance(MAX_ADMIN, int) and MAX > 0):
    abbruch(f"Grenzen nicht lesbar: {MAX!r}/{MAX_ADMIN!r}")


def neu():
    NS["_formular_tests"].clear()
    EREIGNISSE.clear()
    ANMELDUNGEN.clear()
    ADMINS.clear()
    Uhr.jetzt += 10 * FENSTER


def rufe(fn, user, rumpf):
    antwort = asyncio.run(NS[fn](Anfrage(rumpf), user=user))
    try:
        daten = json.loads(antwort.body)
    except Exception:  # noqa: BLE001
        daten = {}
    return antwort.status_code, daten


GEHEIM = "Sommer2026!geheim"

# ── 0. Positivkontrolle ─────────────────────────────────────────────────────
print("\n0. Positivkontrolle")
neu()
code, d = rufe("email_test", "m.muster", {"benutzer": "a.fremd", "passwort": "richtig"})
if code != 200 or ANMELDUNGEN != [("email", "a.fremd")]:
    abbruch(f"Formular-Test erreicht den Client nicht: {code} {d} {ANMELDUNGEN}")
pruefe(d.get("ok") is True, "E-Mail-Formular-Test mit richtigem Kennwort ok")

# ── 1. Drossel ──────────────────────────────────────────────────────────────
print("\n1. Drossel je Benutzer")
pruefe(MAX <= 10, f"Grenze fuer Benutzer eng ({MAX} je Fenster)", MAX)
pruefe(FENSTER >= 300, f"Fenster mindestens 5 Minuten ({FENSTER} s)", FENSTER)
neu()
codes = [rufe("email_test", "m.muster", {"benutzer": "opfer", "passwort": GEHEIM + str(i)})[0]
         for i in range(MAX)]
pruefe(all(c == 400 for c in codes), f"{MAX} Fehlversuche laufen (400 = Anmeldung abgelehnt)", codes)
vorher = len(ANMELDUNGEN)
code, d = rufe("email_test", "m.muster", {"benutzer": "opfer", "passwort": GEHEIM})
pruefe(code == 429, f"Versuch {MAX + 1} -> 429", code)
pruefe(len(ANMELDUNGEN) == vorher, "gedrosselter Versuch erreicht den Server NICHT",
       ANMELDUNGEN[vorher:])
pruefe("Zu viele Verbindungstests" in str(d.get("error")), "verstaendlicher Text", d)
code2, _ = rufe("email_test", "b.anders", {"benutzer": "opfer", "passwort": GEHEIM})
pruefe(code2 == 400, "anderer Benutzer ist nicht mitgedrosselt (Zaehler je Benutzer)", code2)
code3, _ = rufe("email_test", "FIRMA\\M.Muster", {"benutzer": "opfer", "passwort": GEHEIM})
pruefe(code3 == 429, "andere Schreibweise desselben Anmeldenamens zaehlt mit", code3)

# ── 2. Ein Zaehler fuer alle Bereiche ───────────────────────────────────────
print("\n2. Gemeinsamer Zaehler fuer E-Mail, SAP, VEMAS")
neu()
reihe = ["email_test", "sap_test_formular", "vemas_test_formular"]
for i in range(MAX):
    fn = reihe[i % 3]
    feld = {"email_test": "passwort"}.get(fn, "password")
    rufe(fn, "m.muster", {"username" if fn != "email_test" else "benutzer": "opfer", feld: "x%d" % i})
codes = [rufe(fn, "m.muster", {"password" if fn != "email_test" else "passwort": "y"})[0]
         for fn in reihe]
pruefe(codes == [429, 429, 429], "nach der Grenze sind alle drei Bereiche gedrosselt", codes)

# ── 3. Administratoren ──────────────────────────────────────────────────────
print("\n3. Administratoren")
pruefe(MAX < MAX_ADMIN <= 30, f"Admin-Grenze groesser, aber begrenzt ({MAX_ADMIN})", MAX_ADMIN)
neu()
ADMINS.add("chef")
codes = [rufe("sap_test_formular", "chef", {"username": "opfer", "password": "z%d" % i})[0]
         for i in range(MAX_ADMIN)]
pruefe(all(c == 200 for c in codes), f"Admin: {MAX_ADMIN} Formular-Tests laufen", codes)
code, _ = rufe("sap_test_formular", "chef", {"username": "opfer", "password": "z"})
pruefe(code == 429, f"Admin: Versuch {MAX_ADMIN + 1} -> 429", code)
pruefe(any(e.get("ergebnis") == "gedrosselt" and e.get("benutzer") == "chef" for e in EREIGNISSE),
       "Admin: gleiche Spur (Drosselung protokolliert)")

# ── 4. Gespeicherter Stand bleibt frei ──────────────────────────────────────
print("\n4. Test des gespeicherten Stands wird nicht gedrosselt")
neu()
for i in range(MAX):
    rufe("email_test", "m.muster", {"passwort": "falsch%d" % i})
code_leer, _ = rufe("email_test", "m.muster", None)
code_gleich, _ = rufe("email_test", "m.muster", {"benutzer": ""})
code_vemas, _ = rufe("vemas_test_formular", "m.muster", {})
pruefe(code_leer == 200, "ohne Rumpf (gespeicherter Stand) frei", code_leer)
pruefe(code_gleich == 200, "Formular gleich dem Gespeicherten frei", code_gleich)
pruefe(code_vemas == 200, "VEMAS mit gespeichertem Stand frei", code_vemas)

# ── 5. Zeitfenster und Deckel ───────────────────────────────────────────────
print("\n5. Zeitfenster und Deckel")
neu()
for i in range(MAX):
    rufe("vemas_test_formular", "m.muster", {"password": "f%d" % i})
pruefe(rufe("vemas_test_formular", "m.muster", {"password": "f"})[0] == 429, "Grenze erreicht")
Uhr.jetzt += FENSTER + 1
pruefe(rufe("vemas_test_formular", "m.muster", {"password": "f"})[0] != 429,
       "nach Ablauf des Fensters wieder frei")
neu()
for i in range(DECKEL + 50):
    NS["_formular_tests"]["alt%d" % i] = [Uhr.jetzt - 1]
rufe("vemas_test_formular", "m.muster", {"password": "f"})
pruefe(len(NS["_formular_tests"]) <= DECKEL, f"hoechstens {DECKEL} Benutzer im Speicher",
       len(NS["_formular_tests"]))
pruefe("m.muster" in NS["_formular_tests"], "der gerade gebuchte Benutzer bleibt")

# ── 6. Spur ─────────────────────────────────────────────────────────────────
print("\n6. Spur im Sicherheitsprotokoll")
neu()
rufe("email_test", "m.muster", {"benutzer": "m.muster@firma.local", "passwort": "richtig"})
rufe("email_test", "m.muster", {"benutzer": "FIRMA\\m.muster", "passwort": "richtig"})
pruefe(EREIGNISSE == [], "eigenes Konto (UPN/Domaene) mit Erfolg: kein Eintrag", EREIGNISSE)
rufe("email_test", "m.muster", {"benutzer": "a.fremd", "passwort": "richtig"})
e = EREIGNISSE[-1] if EREIGNISSE else {}
pruefe(e.get("art") == "verbindungstest_formular" and e.get("ergebnis") == "ok"
       and e.get("fremdes_konto") is True and e.get("ziel_konto") == "a.fremd"
       and e.get("bereich") == "email" and e.get("benutzer") == "m.muster",
       "fremdes Konto mit Erfolg: Eintrag mit wer/Ziel/Bereich", e)
pruefe(e.get("ip") == "192.0.2.10", "Eintrag traegt die Client-Adresse", e.get("ip"))
neu()
rufe("email_test", "m.muster", {"benutzer": "m.muster", "passwort": GEHEIM})
e = EREIGNISSE[-1] if EREIGNISSE else {}
pruefe(e.get("ergebnis") == "fehlgeschlagen" and e.get("fremdes_konto") is False
       and e.get("kennwort_eingegeben") is True,
       "eigener Fehlversuch: Eintrag 'fehlgeschlagen'", e)
neu()
rufe("sap_test_formular", "m.muster",
     {"connection_type": "hana", "hana_user": "SAPADMIN", "hana_password": GEHEIM})
e = EREIGNISSE[-1] if EREIGNISSE else {}
pruefe(e.get("bereich") == "sap" and e.get("ziel_konto") == "sapadmin"
       and e.get("fremdes_konto") is True and e.get("ergebnis") == "fehlgeschlagen",
       "SAP/HANA: getesteter HANA-Benutzer als fremdes Konto, Fehlschlag", e)
neu()
rufe("vemas_test_formular", "m.muster", {"username": "opfer", "password": GEHEIM})
e = EREIGNISSE[-1] if EREIGNISSE else {}
pruefe(e.get("bereich") == "vemas" and e.get("ergebnis") == "fehlgeschlagen"
       and e.get("ziel_konto") == "opfer", "VEMAS: Fehlschlag mit Zielkonto", e)
neu()
for i in range(MAX + 1):
    rufe("email_test", "m.muster", {"benutzer": "opfer", "passwort": GEHEIM + "%d" % i})
pruefe(any(x.get("ergebnis") == "gedrosselt" for x in EREIGNISSE), "Drosselung protokolliert")
alle = json.dumps(EREIGNISSE, ensure_ascii=False)
pruefe(GEHEIM not in alle and "richtig" not in alle and len(EREIGNISSE) >= MAX,
       "kein Kennwort in irgendeinem Eintrag", [k for x in EREIGNISSE for k in x][:12])

print(f"\nERGEBNIS: {OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
