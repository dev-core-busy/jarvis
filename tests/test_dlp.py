#!/usr/bin/env python3
"""Waechter fuer Data Loss Protection (backend/dlp.py) und ihre Engstellen.

Teil A misst den Kern an Texten (Muster, hinterlegte Werte, Platzhalter,
Protokoll ohne Wert). Teil B prueft am Syntaxbaum, dass jede Engstelle aus
``ENGSTELLEN`` durch ``dlp`` laeuft – eine Engstelle, die den Aufruf verliert,
ist eine Luecke, die niemand bemerkt.

``backend.config`` nur als Stub (der echte Import schreibt die Live-settings.json).
JARVIS_DLP_WURZEL lenkt auf eine Kopie des Repos (Gegenprobe tests/gegen_dlp.py).

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import ast
import importlib
import os
import sys
import types
from pathlib import Path

ROOT = Path(os.environ.get("JARVIS_DLP_WURZEL") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(ROOT))
OK = FAIL = 0


def pruefe(bed, text):
    global OK, FAIL
    if bed:
        OK += 1
        print("  \033[32m✓\033[0m " + text)
    else:
        FAIL += 1
        print("  \033[31m✗\033[0m " + text)


def abbruch(text):
    print("ABBRUCH: " + text)
    print("ERGEBNIS: %d OK, %d FAIL" % (OK, FAIL))
    sys.exit(2)


# backend.config als Stub: settings mit einem geheimen Feld und einem harmlosen
EINSTELLUNGEN = {
    "ldap": {"bind_password": "AdBind#Geheim77", "server": "dc.firma.local"},
    "llm_profiles": [{"name": "x", "api_key": "sk-stubwert-0123456789abcdef"}],
    "agent_api_keys": [{"name": "n8n", "key": "agentkey-ZZ99yy88"}],
    "skills": {"vemas": {"config": {"token_json_path": "data.token"}}},
    "titel": "Hausname",
}
# Der Stub bildet die ECHTE Schnittstelle nach (Modul-Funktion _lies_settings_datei
# + Objekt config mit SETTINGS_FILE) – eine bequemere Form (load_settings()) hat
# hier schon einmal einen Aufruf gruen gemeldet, den es in config.py nicht gibt.
_cfg_baum = ast.parse((ROOT / "backend/config.py").read_text(encoding="utf-8"))
_cfg_hat_lesen = any(isinstance(n, ast.FunctionDef) and n.name == "_lies_settings_datei" for n in _cfg_baum.body)
_cfg_hat_objekt = any(isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "config" for t in n.targets)
                      for n in _cfg_baum.body)
_cfg_hat_datei = "SETTINGS_FILE" in {t.id for n in ast.walk(_cfg_baum) if isinstance(n, ast.AnnAssign)
                                     for t in [n.target] if isinstance(t, ast.Name)} | \
    {t.id for n in ast.walk(_cfg_baum) if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
stub = types.ModuleType("backend.config")
_STUB_DATEI = object()
stub.config = types.SimpleNamespace(SETTINGS_FILE=_STUB_DATEI)
stub._lies_settings_datei = lambda pfad: EINSTELLUNGEN if pfad is _STUB_DATEI else {}
backend_pkg = importlib.import_module("backend")
sys.modules["backend.config"] = stub
backend_pkg.config = stub
gemeldet = []
slog = types.ModuleType("backend.sicherheits_log")
slog.ereignis = lambda art, **kw: gemeldet.append((art, kw))
sys.modules["backend.sicherheits_log"] = slog
backend_pkg.sicherheits_log = slog

try:
    dlp = importlib.import_module("backend.dlp")
except Exception as e:  # noqa: BLE001
    abbruch("backend.dlp nicht ladbar: %s" % e)
if not str(Path(dlp.__file__).resolve()).startswith(str(ROOT.resolve())):
    abbruch("backend.dlp kommt nicht aus %s (%s)" % (ROOT, dlp.__file__))
M = dlp.MARKE

print("[S] Stub entspricht der echten config.py")
pruefe(_cfg_hat_lesen and _cfg_hat_objekt and _cfg_hat_datei,
       "config.py hat _lies_settings_datei, config und SETTINGS_FILE (Stub bildet nichts Erfundenes nach)")
print("[A0] Positivkontrolle")
pruefe(dlp.schwaerzen("Guten Morgen, alles ruhig.")[1] == 0, "harmloser Text bleibt unveraendert")
t, n = dlp.schwaerzen("Das Kennwort lautet Sommer2026!")
# Ein Ausfall hier ist ein PRODUKTbefund (FAIL), kein "konnte nicht laufen":
# die Folgepruefungen pruefen je selbst einen Treffer, sind also nicht trivial.
pruefe(n == 1 and "Sommer2026" not in t and M in t, "Positivkontrolle: 'Kennwort lautet X' wird geschwaerzt (%r)" % t)

print("[A1] Muster")
for roh, geheim in (
        ("password=Hunter2xyz", "Hunter2xyz"),
        ("Passwort: 'Mein Wort 99'", "Mein Wort 99"),
        ('{"client_secret": "abcDEF123456"}', "abcDEF123456"),
        ("Authorization: Bearer eyAbCdEfGhIjKlMnOp", "eyAbCdEfGhIjKlMnOp"),
        ("smb://bert:Pw-Fuer-Share@nas.firma.local/x", "Pw-Fuer-Share"),
        ("Token ghp_" + "A1" * 18, "ghp_" + "A1" * 18),
        ("-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----", "MIIabc")):
    t, n = dlp.schwaerzen(roh)
    pruefe(n >= 1 and geheim not in t, "geschwaerzt: %s" % roh.splitlines()[0][:40])
for roh in ('password = os.environ["DB_PASS"]', "Kennwort: <kennwort>", "token: ${TOKEN}",
            "passwort: ********", "Kennwort: " + M, "api_key = settings.get('x')"):
    pruefe(dlp.schwaerzen(roh)[1] == 0, "Platzhalter bleibt stehen: %s" % roh)

print("[A2] Hinterlegte Werte (ohne Stichwort)")
dlp._zuruecksetzen_fuer_test()
t, n = dlp.schwaerzen("Bind mit AdBind#Geheim77 an dc.firma.local")
pruefe(n == 1 and "AdBind#Geheim77" not in t and "dc.firma.local" in t,
       "geheimes Feld aus settings.json wird erkannt, harmloses nicht (%r)" % t)
pruefe("sk-stubwert-0123456789abcdef" not in dlp.text("key sk-stubwert-0123456789abcdef"),
       "LLM-Schluessel aus einer Profil-Liste")
pruefe("agentkey-ZZ99yy88" not in dlp.text("nutze agentkey-ZZ99yy88"), "Agent-API-Key (Feld key)")
pruefe(dlp.schwaerzen("Pfad data.token")[1] == 0, "token_json_path ist kein Geheimnis")
pruefe(dlp.schwaerzen("Hausname")[1] == 0, "Wert eines harmlosen Feldes bleibt")
dlp.bekannt("Kont0Pw!Mail")
t, n = dlp.schwaerzen("Ihr Postfach nutzt Kont0Pw!Mail, zweimal: Kont0Pw!Mail")
pruefe(n == 2 and "Kont0Pw" not in t, "angemeldeter Klartext an jeder Stelle (%d)" % n)
dlp.bekannt("admin")
pruefe(dlp.schwaerzen("admin meldet sich an")[1] == 0, "zu kurzer Wert wird nicht angemeldet")

print("[A3] Baum (Werkzeugargumente)")
args = {"summary": "Zugang", "body": "Kennwort: Sommer2026!", "felder": [{"v": "Kont0Pw!Mail"}], "n": 3}
neu, n = dlp.baum(args, "test")
pruefe(n == 2 and "Sommer2026" not in str(neu) and "Kont0Pw" not in str(neu) and neu["n"] == 3
       and args["body"] == "Kennwort: Sommer2026!", "Baum geschwaerzt, Original unberuehrt (%d)" % n)

print("[A4] Protokoll ohne Wert")
gemeldet.clear()
dlp._zuruecksetzen_fuer_test()
dlp.schwaerzen("Kennwort: Sommer2026!", "jira")
pruefe(len(gemeldet) == 1 and gemeldet[0][1].get("kanal") == "jira" and gemeldet[0][1].get("anzahl") == 1,
       "Sicherheitsprotokoll nennt Kanal und Anzahl")
pruefe("Sommer2026" not in repr(gemeldet), "der Wert steht nirgends im Protokoll")

# ── Teil B: Engstellen ───────────────────────────────────────────────────────
print("[B] Engstellen rufen dlp")
# (Datei, Funktion) – die Funktion muss im Rumpf dlp.<etwas>( aufrufen
ENGSTELLEN = [
    ("backend/sap_accounts.py", "entschluesseln"),
    ("backend/mount_credentials.py", "entschluesseln"),
    ("backend/confluence_accounts.py", "entschluesseln"),
    ("backend/vemas_accounts.py", "entschluesseln"),
    ("backend/mail_accounts.py", "entschluesseln"),
    ("backend/jira_accounts.py", "entschluesseln"),
    # Anzeige
    ("backend/main.py", "_dlp_ws_einhaengen"),
    ("backend/main.py", "_dlp_antworten"),
    # Werkzeuge: Argumente mit Aussenwirkung + jedes Ergebnis
    ("backend/agent.py", "_dlp_werkzeug"),
    ("backend/agent.py", "_execute_tool"),
    # Ausgaenge
    ("backend/jira_client.py", "_request"),
    ("backend/confluence_client.py", "_request"),
    ("backend/mail_client.py", "_dlp_mail"),
    ("backend/mail_client.py", "MailClient.senden"),
    ("backend/mail_client.py", "MailClient.antworten"),
    ("backend/mail_client.py", "MailClient.weiterleiten"),
    ("backend/tools/google_gmail.py", "_send_mail"),
    ("backend/tools/google_gmail.py", "_reply_mail"),
    ("backend/main.py", "_wa_bridge_request"),
    ("backend/tools/whatsapp.py", "WhatsAppSendTool.execute"),
    ("backend/reminders.py", "_send_whatsapp"),
    ("backend/tools/reflection.py", "_send"),
    ("backend/file_watcher.py", "_do_webhook"),
    ("backend/file_watcher.py", "_do_email"),
    ("skills/telegram/main.py", "send_message"),
    ("skills/telegram/main.py", "_on_message"),
    # Dauerhafte Ablagen aus Modell-Auszuegen von Fremdtext (2026-12-09)
    ("backend/learning.py", "_sanitize_learned"),
    ("backend/loesungsarchiv.py", "_geheim"),
]
# Beide WebSocket-Endpunkte haengen die Schwaerzung ein
WS_ENDPUNKTE = ("websocket_endpoint", "userchat_ws")
ENGSTELLEN += [tuple(z.split("::")) for z in os.environ.get("JARVIS_DLP_ENGSTELLEN_EXTRA", "").split(",") if z]


def ruft_dlp(knoten) -> bool:
    for k in ast.walk(knoten):
        if isinstance(k, ast.Call):
            f = k.func
            if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "dlp":
                return True
            if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) \
                    and f.value.id in ("_dlp", "_dlp_e", "_dlp_http") and f.attr in ("baum", "text", "antwort", "schwaerzen"):
                return True
            if isinstance(f, ast.Name) and f.id in ("_dlp_bekannt", "_dlp_mail", "_dlp_werkzeug"):
                return True
    return False


for datei, funk in ENGSTELLEN:
    p = ROOT / datei
    if not p.is_file():
        pruefe(False, "%s fehlt" % datei)
        continue
    baumq = ast.parse(p.read_text(encoding="utf-8"))
    bereich = baumq
    if "." in funk:                       # Klasse.methode – gleichnamige Methoden anderer Klassen zaehlen nicht
        klasse, funk = funk.split(".", 1)
        bereich = next((n for n in ast.walk(baumq) if isinstance(n, ast.ClassDef) and n.name == klasse), None)
    treffer = [n for n in ast.walk(bereich) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
               and n.name == funk] if bereich is not None else []
    pruefe(len(treffer) >= 1 and all(ruft_dlp(n) for n in treffer), "%s:%s ruft dlp" % (datei, funk))

# Das Werkzeugergebnis selbst: result = _dlp_e.text(result, …) in _execute_tool
_agb = ast.parse((ROOT / "backend/agent.py").read_text(encoding="utf-8"))
_et = [n for n in ast.walk(_agb) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_execute_tool"]
pruefe(bool(_et) and any(
    isinstance(k, ast.Assign) and any(isinstance(z, ast.Name) and z.id == "result" for z in k.targets)
    and isinstance(k.value, ast.Call) and isinstance(k.value.func, ast.Attribute)
    and k.value.func.attr == "text" and isinstance(k.value.func.value, ast.Name)
    and k.value.func.value.id == "_dlp_e" and k.value.args and isinstance(k.value.args[0], ast.Name)
    and k.value.args[0].id == "result" for k in ast.walk(_et[0])),
    "_execute_tool schwaerzt das Werkzeugergebnis (result = _dlp_e.text(result, …))")
_main_baum = ast.parse((ROOT / "backend/main.py").read_text(encoding="utf-8"))
for name in WS_ENDPUNKTE:
    f = [n for n in ast.walk(_main_baum) if isinstance(n, ast.AsyncFunctionDef) and n.name == name]
    ruft = bool(f) and any(isinstance(k, ast.Call) and isinstance(k.func, ast.Name)
                           and k.func.id == "_dlp_ws_einhaengen" for k in ast.walk(f[0]))
    pruefe(ruft, "WebSocket %s haengt die Schwaerzung ein" % name)
# Die HTTP-Schwaerzung ist als Middleware registriert, nicht nur definiert
_mw = [n for n in ast.walk(_main_baum) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_dlp_antworten"]
pruefe(bool(_mw) and any(isinstance(d, ast.Call) and getattr(d.func, "attr", "") == "middleware"
                         for d in _mw[0].decorator_list), "_dlp_antworten ist als HTTP-Middleware registriert")

# ── Teil C: Wirkung an den echten Funktionen ─────────────────────────────────
print("[C1] WebSocket: Browser geschwaerzt, Desktop-Client nicht")
import asyncio  # noqa: E402
_fn = [n for n in _main_baum.body if isinstance(n, ast.FunctionDef) and n.name == "_dlp_ws_einhaengen"]
if not _fn:
    abbruch("_dlp_ws_einhaengen fehlt in main.py")
_ns = {"_ws_client_types": {}}
exec(compile(ast.Module(body=[_fn[0]], type_ignores=[]), "main_ausschnitt", "exec"), _ns)


class _WS:
    def __init__(self):
        self.gesendet = []

    async def send_json(self, data, mode="text"):
        self.gesendet.append(data)

    async def send_text(self, data):
        self.gesendet.append(data)


_ws = _WS()
_ns["_dlp_ws_einhaengen"](_ws)
asyncio.run(_ws.send_json({"type": "status", "message": "Das Passwort ist Sommer2026!"}))
asyncio.run(_ws.send_text('{"message": "pw=Sommer2026!"}'))
pruefe(len(_ws.gesendet) == 2 and "Sommer2026" not in repr(_ws.gesendet),
       "Browser bekommt Status und Text geschwaerzt")
_wd = _WS()
_ns["_dlp_ws_einhaengen"](_wd)
_ns["_ws_client_types"][id(_wd)] = "windows_desktop"
asyncio.run(_wd.send_json({"type": "type_text", "text": "Passwort: Sommer2026!"}))
pruefe("Sommer2026" in repr(_wd.gesendet), "Desktop-Client (tippt in Anmeldemasken) bleibt ausgenommen")

print("[C2] HTTP-Antworten")
pruefe(dlp.http_pfad_pruefen("/api/chat/shared-history") and dlp.http_pfad_pruefen("/api/email/messages")
       and dlp.http_pfad_pruefen("/api/jira/search"), "Chat-, Mail- und Jira-Antworten werden geprueft")
for frei in ("/api/secret/reveal", "/api/login", "/api/auth/totp/setup", "/api/agent/keys",
             "/api/settings", "/api/jira/admin/x", "/api/email/account"):
    pruefe(not dlp.http_pfad_pruefen(frei), "Ausnahme: %s" % frei)
import json as _json  # noqa: E402
_neu = dlp.antwort(_json.dumps({"items": [{"text": "Kennwort: Sommer2026!"}], "n": 1}).encode(), "/api/x")
pruefe(_neu is not None and b"Sommer2026" not in _neu and _json.loads(_neu)["n"] == 1,
       "JSON-Antwort geschwaerzt, Rest gleich")
pruefe(dlp.antwort(b'{"a": "harmlos"}', "/api/x") is None, "ohne Fund unveraendert (None)")
pruefe(dlp.schwaerzen("/api/download?token=abc123def456")[1] == 0, "Abruf-Token in einer Adresse bleibt")

print("[C3] E-Mail")
try:
    mc = importlib.import_module("backend.mail_client")
except Exception as e:  # noqa: BLE001
    abbruch("backend.mail_client nicht ladbar: %s" % e)
_b, _t, _a = mc._dlp_mail("Zugang", "Hallo, das Kennwort lautet Sommer2026!",
                          [("zugang.txt", b"password=Sommer2026!"), ("bild.png", b"\x89PNG")])
pruefe("Sommer2026" not in _t and b"Sommer2026" not in _a[0][1] and _a[1][1] == b"\x89PNG",
       "Text und Text-Anhang geschwaerzt, Binaeranhang unveraendert")


class _Kanal:
    kanal = "test"

    def __init__(self):
        self.aufrufe = []
        self.original = ""

    def __getattr__(self, op):
        def f(*a, **kw):
            self.aufrufe.append((op, a, kw))
            if op == "lesen":
                return mc.MailNachricht(text=self.original)
            return "ok"
        return f


_k = _Kanal()
_k.original = "Neues Kennwort: Sommer2026!"
_c = mc.MailClient.__new__(mc.MailClient)
_c._kandidaten = lambda: [_k]
_c.aktiver_kanal = ""
_c.senden(["a@beispiel.de"], "Zugang", "Passwort: Sommer2026!")
_ges = [x for x in _k.aufrufe if x[0] == "senden"]
pruefe(bool(_ges) and "Sommer2026" not in repr(_ges), "MailClient.senden schickt geschwaerzt")
_c.antworten("id0", "Kennwort: Sommer2026!", html="<p>pw=Sommer2026!</p>")
_ant = [x for x in _k.aufrufe if x[0] == "antworten"]
pruefe(bool(_ant) and "Sommer2026" not in repr(_ant), "MailClient.antworten schickt Text und HTML geschwaerzt")
_verw = False
try:
    _c.weiterleiten("id1", ["a@beispiel.de"], "fyi")
except mc.MailFehler:
    _verw = True
pruefe(_verw and not [x for x in _k.aufrufe if x[0] == "weiterleiten"],
       "Weiterleiten einer Mail mit Kennwort wird verweigert")
_k.original = "Termin morgen um 10"
_c.weiterleiten("id2", ["a@beispiel.de"], "fyi")
pruefe(bool([x for x in _k.aufrufe if x[0] == "weiterleiten"]), "Positivkontrolle: harmlose Mail wird weitergeleitet")

print("[C4] Jira")
try:
    jc = importlib.import_module("backend.jira_client")
except Exception as e:  # noqa: BLE001
    abbruch("backend.jira_client nicht ladbar: %s" % e)


class _R:
    status_code = 200

    def json(self):
        return {}


_jira_gesendet = []
jc.requests.request = lambda method, url, **kw: (_jira_gesendet.append(kw.get("json")), _R())[1]


class _Jira(jc.JiraClient):
    def __init__(self):
        self.schreiben, self.base = True, "https://jira.beispiel.de"

    @property
    def configured(self):
        return True

    def _headers(self, extra=None):
        return {}


_Jira()._request("POST", "/rest/api/2/issue/X-1/comment", json={"body": "pw: Sommer2026!"})
pruefe(bool(_jira_gesendet) and "Sommer2026" not in repr(_jira_gesendet), "Jira-Kommentar geht geschwaerzt hinaus")

print("[C5] Werkzeug mit Aussenwirkung (agent._dlp_werkzeug)")
_ag = ast.parse((ROOT / "backend/agent.py").read_text(encoding="utf-8"))
_wf = [n for n in _ag.body if isinstance(n, ast.FunctionDef) and n.name == "_dlp_werkzeug"]
if not _wf:
    abbruch("_dlp_werkzeug fehlt in agent.py")
_ns2: dict = {}
exec(compile(ast.Module(body=[_wf[0]], type_ignores=[]), "agent_ausschnitt", "exec"), _ns2)
_args = {"text": "Kennwort: Sommer2026!", "an": "x@beispiel.de"}
_exec = dict(_args, _broker_user="bert")
_n = _ns2["_dlp_werkzeug"]("email_senden", _args, _exec)
pruefe(_n == 1 and "Sommer2026" not in repr(_args) and "Sommer2026" not in repr(_exec)
       and _exec["_broker_user"] == "bert", "Karte und Ausfuehrung bekommen dieselben geschwaerzten Argumente")

print("ERGEBNIS: %d OK, %d FAIL" % (OK, FAIL))
sys.exit(1 if FAIL else 0)
