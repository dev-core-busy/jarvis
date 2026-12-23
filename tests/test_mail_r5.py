#!/usr/bin/env python3
"""Waechter: Befund R5 (Sammelpunkt, 2026-12-21) – drei Reste aus Q11/Q13 und 46f987f9.

A  Stempel der Mailregeln (``mail_rules``/``mail_runner``): eine zurueckgehaltene oder
   gescheiterte Nachricht faellt NICHT aus der naechsten Abfrage, wenn danach eine neuere
   verarbeitet wird. Nachgestellt war: Mail 1 zurueckgehalten, Mail 2 verarbeitet, danach
   drei Durchgaenge ohne Vorlage. Gemessen ueber ``_neue_nachrichten`` mit einem Client,
   der wie EWS nur Nachrichten STRENG nach ``seit`` liefert (neueste zuerst, ``limit``).
     A0 Positivkontrolle: ohne offene Nachricht steigt der Stempel auf die neueste.
     A1 zurueckgehalten (``_zurueck_merken``) -> Mail 1 kommt in drei Durchgaengen wieder.
     A2 Fehlversuch (``merke_fehlversuch``) ebenso.
     A3 nach Erfolg/Aufgeben steigt der Stempel auf den hoechsten gesehenen.
     A4 das Abfragefenster waechst, solange etwas offen ist (sonst verdraengen die
        schon verarbeiteten neueren die offene aus der Liste).
     A6 eine offene, die ``OFFEN_FEHLT_MAX``-mal in Folge nicht in der Liste steht, haelt
        den Stempel nicht laenger fest; A7 hinter einer vollen Liste gilt sie nicht als weg.
     A5 Regel am Syntaxbaum: jeder Aufruf von ``_zurueck_merken``/``merke_fehlversuch``
        in ``mail_runner`` reicht den Zeitstempel mit.
B  Plaetze der Sichtbarkeitspruefung (``mail_sichtbar.aus_html``): ein Benutzer belegt
   hoechstens ``PLAETZE_JE_BENUTZER``, ``PLAETZE_REGEL`` bleiben dem Regel-Laeufer.
     B0 Positivkontrolle: Kindprozess-Attrappe liefert Text.
     B1 zwei Plaetze von A belegt -> A wird sofort zurueckgehalten, B laeuft.
     B2 alle Plaetze ausser der Reserve belegt -> Benutzer C zurueckgehalten, der
        Regel-Laeufer laeuft; Plaetze werden wieder frei.
     B3 Regel am Syntaxbaum: ``regel_lauf`` setzt ``fuer(owner, regel=not manuell)``,
        die Server-Wege in ``mail_postfach`` ``fuer(user)``.
C  DLP (``dlp``/``anonym_regeln``):
     C0 Positivkontrolle: "Kennwort: W" wird geschwaerzt, base64 (MIME/einzeilig) gilt als Daten.
     C1 lange Liste kurzer Zeilen gilt NICHT als Binaerdaten (Kennwort darin geschwaerzt).
     C2 hinterlegter Wert in echten Binaerdaten wird geschwaerzt (``baum`` und
        ``schwaerzen(daten=True)``), ohne Muster-Treffer im Bild.
     C3 Tabelle mit Kennwort-Spalte: auch Zeile 2.500 geschwaerzt.
     C4 neue Trenner: Gedankenstrich, Tab, Pfeil, "heisst"/"heißt"; Aussagen bleiben.

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import ast
import asyncio  # noqa: F401 – mail_runner erwartet ein geladenes asyncio
import base64
import importlib
import json
import os
import subprocess
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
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


# ── Attrappen VOR jedem Import ────────────────────────────────────────────────
TMP = Path(tempfile.mkdtemp(prefix="mail_r5_"))
(TMP / "data").mkdir()
EINSTELLUNGEN = {}


class _Cfg:
    SETTINGS_FILE = object()

    def get_skill_states(self):
        return {"email": {"enabled": True, "config": {}}}

    def get_setting(self, key, default=None):
        return default

    def save_setting(self, key, value):
        pass


_cfg = types.ModuleType("backend.config")
_cfg.config = _Cfg()
_cfg._lies_settings_datei = lambda pfad: EINSTELLUNGEN
sys.modules["backend.config"] = _cfg
_agent = types.ModuleType("backend.agent")
_agent.JarvisAgent = object
_agent.ist_lauf_abgewiesen = lambda a: False
sys.modules["backend.agent"] = _agent
_slog = types.ModuleType("backend.sicherheits_log")
_slog.ereignis = lambda *a, **k: None
sys.modules["backend.sicherheits_log"] = _slog

try:
    import backend  # noqa: E402
    backend.config = _cfg
    backend.sicherheits_log = _slog
    from backend import mail_rules as mr       # noqa: E402
    from backend import mail_sichtbar as ms    # noqa: E402
    from backend import mail_runner as mru     # noqa: E402
    from backend import dlp                    # noqa: E402
    from backend import anonym_regeln as ar    # noqa: E402
    from backend.mail_client import MailNachricht  # noqa: E402
except Exception as e:  # noqa: BLE001
    abbruch("Import gescheitert: %r" % e)
for m in (mr, ms, mru, dlp, ar):
    if not str(Path(m.__file__).resolve()).startswith(str(ROOT.resolve())):
        abbruch("%s kommt nicht aus %s" % (m.__name__, ROOT))

mr.DATA_DIR = TMP / "data"
mr.REGEL_DATEI = TMP / "data" / "email_rules.json"
mr.ZUSTAND_DATEI = TMP / "data" / "email_state.json"
mr.PROTOKOLL_DATEI = TMP / "data" / "email_log.jsonl"
for name in dir(mr):
    w = getattr(mr, name)
    if isinstance(w, Path) and name.isupper() and name != "PROJECT_ROOT":
        if w == ROOT / "data" or (ROOT / "data") in w.parents:
            abbruch("Sandkasten verletzt: mail_rules.%s = %s" % (name, w))

# ═════════════════════════════════════════════════════════════════════════════
print("[A] Stempel bleibt unter der aeltesten offenen Nachricht")


class _Client:
    """Wie EWS: STRENG nach ``seit``, neueste zuerst, ``limit`` Stueck."""

    def __init__(self, mails):
        self.mails = mails
        self.limits = []

    def liste(self, ordner="", seit=0.0, limit=25, nur_ungelesen=False, suche=""):
        self.limits.append(limit)
        raus = [n for n in self.mails if not seit or n.zeitstempel > seit]
        raus.sort(key=lambda n: -n.zeitstempel)
        return raus[:limit]


def _mail(nr: int, zeit: float) -> MailNachricht:
    return MailNachricht(id="m%d" % nr, schluessel="<m%d@beispiel.de>" % nr, ordner="INBOX",
                         von="kunde@beispiel.de", betreff="Anfrage %d" % nr, zeitstempel=zeit)


def _regel(rid):
    return {"id": rid, "owner": "tester", "name": rid, "prompt": "p", "ordner": "INBOX",
            "max_je_lauf": 3, "nur_ungelesen": False}


def _schluessel(liste):
    return [n.schluessel for n in liste]


M1, M2, M3 = _mail(1, 1000.0), _mail(2, 2000.0), _mail(3, 3000.0)

# A0 Positivkontrolle
r0 = _regel("r5-pos")
c = _Client([M1, M2])
erst = mru._neue_nachrichten(c, r0, "")
if _schluessel(erst) != [M1.schluessel, M2.schluessel]:
    abbruch("Positivkontrolle: Attrappen-Client liefert nicht beide Mails (%r)" % _schluessel(erst))
for n in erst:
    mr.merke_verarbeitet(r0["id"], n.schluessel, n.zeitstempel)
pruefe(mr.zustand_regel(r0["id"])["letzter_stempel"] == 2000.0,
       "A0 ohne offene Nachricht steigt der Stempel auf die neueste",
       mr.zustand_regel(r0["id"])["letzter_stempel"])
pruefe(mru._neue_nachrichten(_Client([M1, M2]), r0, "") == [],
       "A0 verarbeitete Nachrichten kommen nicht wieder")

for art in ("zurueckgehalten", "fehlversuch"):
    rid = "r5-" + art
    r = _regel(rid)
    if art == "zurueckgehalten":
        mru._zurueck_merken(rid, M1.schluessel, M1.zeitstempel)
    else:
        mr.merke_fehlversuch(rid, M1.schluessel, M1.zeitstempel)
    mr.merke_verarbeitet(rid, M2.schluessel, M2.zeitstempel)
    for durchgang in range(1, 4):
        liste = mru._neue_nachrichten(_Client([M1, M2, M3]), r, "")
        pruefe(M1.schluessel in _schluessel(liste),
               "A1/A2 %s: Mail 1 kommt in Durchgang %d wieder" % (art, durchgang),
               "%r, Stempel %s" % (_schluessel(liste), mr.zustand_regel(rid)["letzter_stempel"]))
        pruefe(M2.schluessel not in _schluessel(liste),
               "A1/A2 %s: die verarbeitete Mail 2 nicht (Durchgang %d)" % (art, durchgang))
    mr.merke_verarbeitet(rid, M3.schluessel, M3.zeitstempel)
    pruefe(mr.zustand_regel(rid)["letzter_stempel"] < M1.zeitstempel,
           "A1/A2 %s: auch Mail 3 hebt den Stempel nicht ueber Mail 1" % art,
           mr.zustand_regel(rid)["letzter_stempel"])
    mr.merke_verarbeitet(rid, M1.schluessel, M1.zeitstempel)   # Erfolg oder Aufgeben
    pruefe(mr.zustand_regel(rid)["letzter_stempel"] == M3.zeitstempel,
           "A3 %s: danach steigt der Stempel auf den hoechsten gesehenen" % art,
           mr.zustand_regel(rid)["letzter_stempel"])

# A4 Fenster: viele schon verarbeitete neuere Mails vor der offenen
rid = "r5-fenster"
r = _regel(rid)
alt = _mail(10, 500.0)
neuere = [_mail(100 + i, 600.0 + i) for i in range(40)]
mru._zurueck_merken(rid, alt.schluessel, alt.zeitstempel)
for n in neuere:
    mr.merke_verarbeitet(rid, n.schluessel, n.zeitstempel)
c = _Client([alt] + neuere)
liste = mru._neue_nachrichten(c, r, "")
pruefe(alt.schluessel in _schluessel(liste),
       "A4 offene Nachricht bleibt hinter 40 verarbeiteten neueren im Fenster",
       "limit %s" % c.limits)

# A6 Offene Nachricht verschwindet (gelesen, verschoben, geloescht). Vorher
# hielt sie den Stempel fuer immer fest (Review 2026-12-22).
rid = "r5-weg"
r = _regel(rid)
mr.merke_fehlversuch(rid, M1.schluessel, M1.zeitstempel)
mru._zurueck_merken(rid, M1.schluessel, M1.zeitstempel)
mr.merke_verarbeitet(rid, M2.schluessel, M2.zeitstempel)
for durchgang in range(1, mr.OFFEN_FEHLT_MAX):
    mru._neue_nachrichten(_Client([M2]), r, "")
pruefe(M1.schluessel in mr.zustand_regel(rid)["offen"],
       "A6 fehlt erst %d-mal: bleibt vorgemerkt (Liste kann gestoert sein)" % (mr.OFFEN_FEHLT_MAX - 1))
mru._neue_nachrichten(_Client([M1, M2]), r, "")
for durchgang in range(1, mr.OFFEN_FEHLT_MAX):
    mru._neue_nachrichten(_Client([M2]), r, "")
pruefe(M1.schluessel in mr.zustand_regel(rid)["offen"], "A6 zwischendurch da: es wird neu gezaehlt")
mru._neue_nachrichten(_Client([M2]), r, "")
z = mr.zustand_regel(rid)
pruefe(not z["offen"] and z["letzter_stempel"] == M2.zeitstempel,
       "A6 dauerhaft weg: nicht mehr vorgemerkt, der Stempel rueckt vor", z)
pruefe(not mr.fehlversuche(rid, M1.schluessel)
       and M1.schluessel not in (mr._zustand()[rid].get(mru._ZURUECK_FELD) or {}),
       "A6 auch ihre Zaehler sind weg", mr._zustand()[rid])
c = _Client([M2])
mru._neue_nachrichten(c, r, "")
pruefe(c.limits[0] < mr.MAX_GESEHEN, "A6 das Abfragefenster ist wieder klein", c.limits)

# A7 volle Liste: was dahinter liegen kann, gilt nicht als verschwunden
rid = "r5-voll"
jetzt = 10_000_000.0
z = mr._zustand()
z[rid] = {"gesehen": [], "letzter_stempel": 0.0, "letzter_lauf": 0}
mr.offen_eintragen(z[rid], "<frisch@x>", jetzt - 3600)
mr.offen_eintragen(z[rid], "<alt@x>", jetzt - mr.OFFEN_ALTER_S - 60)
mr._zustand_speichern(z)
for _ in range(mr.OFFEN_FEHLT_MAX):
    mr.offene_abgleichen(rid, [_mail(1, jetzt - 60)], True, jetzt=jetzt)
pruefe(list(mr.zustand_regel(rid)["offen"]) == ["<frisch@x>"],
       "A7 volle Liste: junge bleibt vorgemerkt, sehr alte nicht", mr.zustand_regel(rid)["offen"])

import time as _zeit  # noqa: E402
rid = "r5-voll-lauf"
r = _regel(rid)
jung = _mail(7, _zeit.time() - 9000)
mru._zurueck_merken(rid, jung.schluessel, jung.zeitstempel)
c = _Client([jung] + [_mail(10_000 + i, _zeit.time() - 8000 + i) for i in range(4000)])
for _ in range(mr.OFFEN_FEHLT_MAX + 1):
    liste = mru._neue_nachrichten(c, r, "")
if max(c.limits) >= 4000:
    abbruch("Pruefliste ist kleiner als das Abfragefenster (%s)" % max(c.limits))
pruefe(jung.schluessel in mr.zustand_regel(rid)["offen"],
       "A7 im Regel-Lauf: hinter 4000 neueren bleibt sie vorgemerkt", c.limits)

# A5 Regel am Syntaxbaum
baum = ast.parse((ROOT / "backend" / "mail_runner.py").read_text(encoding="utf-8"))
aufrufe = [k for k in ast.walk(baum) if isinstance(k, ast.Call)
           and ((isinstance(k.func, ast.Name) and k.func.id == "_zurueck_merken")
                or (isinstance(k.func, ast.Attribute) and k.func.attr == "merke_fehlversuch"))]
pruefe(len(aufrufe) >= 2, "A5 Positivkontrolle: Aufrufe gefunden (%d)" % len(aufrufe))
pruefe(all(len(k.args) + len(k.keywords) >= 3 for k in aufrufe),
       "A5 jeder Aufruf reicht den Zeitstempel mit",
       [ast.unparse(k) for k in aufrufe if len(k.args) + len(k.keywords) < 3])

# ═════════════════════════════════════════════════════════════════════════════
print("[B] Plaetze der Sichtbarkeitspruefung je Benutzer, Reserve fuer den Regel-Laeufer")
GESTARTET = []
_echt_run = ms.subprocess.run


def _run(*a, **k):
    GESTARTET.append(1)
    erg = {f.name: f.default for f in ms.fields(ms.Ergebnis)}
    erg["text"] = "Hallo"
    return subprocess.CompletedProcess(a[0] if a else [], 0, json.dumps(erg).encode(), b"")


ms.subprocess.run = _run
GROSS = "<p>" + "x" * (ms.DIREKT_MAX + 10) + "</p>"


def _pruefen(benutzer, regel=False):
    GESTARTET.clear()
    with ms.fuer(benutzer, regel=regel):
        e = ms.aus_html(GROSS)
    return e, bool(GESTARTET)


try:
    e, lief = _pruefen("b0")
    if not (lief and e.text == "Hallo" and not e.zurueckgehalten):
        abbruch("Positivkontrolle B0: Attrappe liefert keinen Text (%r)" % e)
    pruefe(True, "B0 Positivkontrolle: Kindprozess-Attrappe liefert Text")
    P = ms._plaetze
    pruefe(P.belegt == 0, "B0 nach dem Lauf ist der Platz wieder frei", P.belegt)

    # B1: A belegt seine Plaetze
    for _ in range(ms.PLAETZE_JE_BENUTZER):
        pruefe(P.nehmen("a", False) is None, "B1 Benutzer a nimmt einen Platz")
    e, lief = _pruefen("a")
    pruefe(e.zurueckgehalten and not lief,
           "B1 a mit vollen eigenen Plaetzen wird sofort zurueckgehalten (kein Kindprozess)")
    e, lief = _pruefen("b")
    pruefe(lief and not e.zurueckgehalten, "B1 Benutzer b laeuft trotzdem")

    # B2: bis auf die Reserve voll
    frei = ms.GLEICHZEITIG - ms.PLAETZE_REGEL - P.belegt
    andere = ["c%d" % i for i in range(frei)]
    for wer in andere:
        pruefe(P.nehmen(wer, False) is None, "B2 %s nimmt einen Platz" % wer)
    e, lief = _pruefen("d")
    pruefe(e.zurueckgehalten and not lief, "B2 die Reserve bekommt kein Benutzer")
    e, lief = _pruefen("a", regel=True)
    pruefe(lief and not e.zurueckgehalten,
           "B2 der Regel-Laeufer laeuft auf der Reserve (auch fuer den Besitzer a)")
    for wer in ["a"] * ms.PLAETZE_JE_BENUTZER + andere:
        P.geben(wer, False)
    pruefe(P.belegt == 0 and not P.je and P.regel == 0, "B2 alle Plaetze wieder frei",
           (P.belegt, P.je, P.regel))
    e, lief = _pruefen("a")
    pruefe(lief and not e.zurueckgehalten, "B2 danach laeuft a wieder")
finally:
    ms.subprocess.run = _echt_run

# B3 Regel am Syntaxbaum


def _fn(datei, name):
    b = ast.parse((ROOT / "backend" / datei).read_text(encoding="utf-8"))
    for k in ast.walk(b):
        if isinstance(k, (ast.FunctionDef, ast.AsyncFunctionDef)) and k.name == name:
            return k
    return None


def _fuer_aufrufe(fn):
    return [k for k in ast.walk(fn) if isinstance(k, ast.Call)
            and isinstance(k.func, ast.Attribute) and k.func.attr == "fuer"
            and isinstance(k.func.value, ast.Name) and k.func.value.id == "mail_sichtbar"]


rl = _fn("mail_runner.py", "regel_lauf")
f = _fuer_aufrufe(rl) if rl else []
pruefe(len(f) == 1 and ast.unparse(f[0]) == "mail_sichtbar.fuer(owner, regel=not manuell)",
       "B3 regel_lauf: Takt auf der Reserve, Testlauf als Benutzer", [ast.unparse(x) for x in f])
nl = _fn("mail_runner.py", "nachricht_lauf")
f = _fuer_aufrufe(nl) if nl else []
pruefe(len(f) == 1 and ast.unparse(f[0]) == "mail_sichtbar.fuer(owner)",
       "B3 nachricht_lauf zaehlt fuer den Besitzer (Handlung des Benutzers)")
for name in ("server_verlauf", "server_nachrichten"):
    fn = _fn("mail_postfach.py", name)
    f = _fuer_aufrufe(fn) if fn else []
    pruefe(len(f) == 1 and ast.unparse(f[0]) == "mail_sichtbar.fuer(user)",
           "B3 %s zaehlt fuer den Benutzer" % name)

# ═════════════════════════════════════════════════════════════════════════════
print("[C] DLP")
M = dlp.MARKE
t, n = dlp.schwaerzen("Das Kennwort: Sommer2026!", betrachter=dlp.ALLE)
if not (n == 1 and "Sommer2026" not in t):
    abbruch("Positivkontrolle C0: 'Kennwort: W' wird nicht geschwaerzt (%r)" % t)
mime = base64.encodebytes(os.urandom(57 * 100)).decode()   # volle Zeilen zu 76
einzeilig = base64.b64encode(os.urandom(6000)).decode()
pruefe(dlp.ist_daten(mime) and dlp.ist_daten(einzeilig),
       "C0 base64 (umgebrochen und einzeilig) gilt als Binaerdaten")

HW = "Zq7Hinterlegt"
liste = "\n".join(["Eintrag%d" % i for i in range(800)] + [HW] + ["Rest%d" % i for i in range(10)])
pruefe(len(liste) > 4096 and not dlp.ist_daten(liste),
       "C1 lange Liste kurzer Zeilen ist keine Binaerdaten", len(liste))
dlp.bekannt(HW)
try:
    neu, n = dlp.baum({"x": liste}, betrachter=dlp.ALLE)
    pruefe(HW not in neu["x"], "C1 hinterlegter Wert in der Liste geschwaerzt")
    # Der Wert als letzte (kurze) Zeile: das Bild gilt dann weiter als Daten –
    # sonst liefe die Probe ueber den gewoehnlichen Weg und mass ihn nicht
    bild = mime + HW
    if not dlp.ist_daten(bild):
        abbruch("C2: Testbild mit dem Wert gilt nicht als Binaerdaten")
    neu, n = dlp.baum({"bild": bild}, betrachter=dlp.ALLE)
    pruefe(HW not in neu["bild"], "C2 hinterlegter Wert in umgebrochenem base64 (baum) geschwaerzt")
    t, n = dlp.schwaerzen(bild, betrachter=dlp.ALLE, daten=True)
    pruefe(HW not in t and n == 1, "C2 schwaerzen(daten=True) findet den hinterlegten Wert", n)
    token_bild = einzeilig[:100] + "AKIA" + "B" * 16 + einzeilig[100:]
    t, n = dlp.schwaerzen(token_bild, betrachter=dlp.ALLE, daten=True)
    pruefe(n == 0 and t == token_bild, "C2 kein Muster-Treffer im Bild (daten=True)")
finally:
    dlp._zuruecksetzen_fuer_test()

kopf = "| Konto | Kennwort |\n|---|---|\n"
# Werte ohne Kennwortgestalt: nur der Tabellenleser darf sie treffen
zeilen = "".join("| u%d | sonne%d |\n" % (i, i) for i in range(2500))
if dlp.schwaerzen("| u | sonne2400 |", betrachter=dlp.ALLE)[1]:
    abbruch("C3: Probewert wird schon ohne Tabelle geschwaerzt (misst nichts)")
t = dlp.text(kopf + zeilen, betrachter=dlp.ALLE)
pruefe("sonne0 " not in t, "C3 Positivkontrolle: Zeile 1 der Tabelle geschwaerzt")
pruefe("sonne2400 " not in t and "sonne2499 " not in t, "C3 auch Zeile 2.400/2.500 geschwaerzt")

for roh, wert in (("Kennwort \u2013 Geheim99", "Geheim99"), ("Kennwort \u2014 Geheim99", "Geheim99"),
                  ("Kennwort\tgeheim99", "geheim99"), ("Kennwort -> Geheim99", "Geheim99"),
                  ("Kennwort \u2192 Geheim99", "Geheim99"),
                  ("Das Kennwort hei\u00dft Geheim99", "Geheim99"),
                  ("Das Kennwort heisst Geheim99", "Geheim99")):
    t = dlp.text(roh, betrachter=dlp.ALLE)
    pruefe(wert not in t and M in t, "C4 geschwaerzt: %r" % roh, t)
for roh in ("Kennwort \u2013 bitte \u00e4ndern", "Das Kennwort hei\u00dft abgelaufen",
            "Token\t4000", "Kennwort ist abgelaufen"):
    pruefe(dlp.schwaerzen(roh, betrachter=dlp.ALLE)[1] == 0, "C4 Aussage bleibt: %r" % roh)

print("\nBilanz: %d OK, %d FAIL" % (OK, FAIL))
sys.exit(1 if FAIL else 0)
