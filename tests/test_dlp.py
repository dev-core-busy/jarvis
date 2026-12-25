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

print("[A5] Form: freies Kennwort ohne Stichwort, nirgends hinterlegt")
dlp._zuruecksetzen_fuer_test()
# Vorfall ECHT 2026-12-09: das Modell erzeugte ein Kennwort und schrieb es als
# einzigen Inhalt in einen Jira-Kommentar – kein Stichwort, kein hinterlegter Wert.
# (Synthetischer Wert gleicher Gestalt, nicht der echte.)
VORFALL = "7qW#3nJ$8kM!zT"
for roh in (VORFALL, "- Bert Beispiel (2026-12-09 17:27): " + VORFALL,
            "Das zufällige Kennwort `" + VORFALL + "` wurde hinzugefügt.", "(" + VORFALL + ")",
            "neu: Gast2026#! ab morgen", "Xy7#qwer12"):
    t, n = dlp.schwaerzen(roh)
    pruefe(n == 1 and M in t and VORFALL not in t and "Gast2026" not in t and "Xy7#" not in t,
           "kennwortartig geschwaerzt: %r -> %r" % (roh[:50], t[:60]))
t, n = dlp.schwaerzen("Der Satz endet. " + VORFALL + ". Weiter geht es.")
pruefe(n == 1 and t == "Der Satz endet. " + M + ". Weiter geht es.",
       "Satzzeichen am Rand bleiben stehen, nur das Wort wird ersetzt (%r)" % t)
# Fehlalarm-Formen, gemessen auf echten Chatverlaeufen/Werkzeugergebnissen (ECHT,
# 126 Mio. Zeichen) und im Repo – je eine Form, die die Regel ausdruecklich traegt
for roh in ("Ticket#2026082896000152", "SessionValidator#invoke:76", "GWC_IT_Ticket#00147846",
            "4;27283;Verden;#54614;KIM", "GOTemplates&#44", "Punkt&nbsp;1",
            "GO3001_*.dll=MB3001_*.dll", "0668480***Histologische", "HL7-Standard?",
            "PKCS#12-Datei", "Daten!A1:E200", "translateY(-25%)", "user@Host1:~$",
            "bert.beispiel@Firma2.de", "https://x.beispiel.de/A1b#Abc", "?pageId=12345",
            "dotnet-sdk-$SDK_SOLL-x64", "!20261023-1103_Screenshot", "r.log.includes('A!B2')",
            "Version 2.4.1 vom 09.12.2026", "Ab#12345"[:7], "a1b2c3d4e5f6a7b8c9d0",
            # ohne Sonderzeichen: Bezeichner, Kennungen, base64-Stuecke – die Pflicht
            # zum Kennwort-Sonderzeichen ist die Grenze zum gewoehnlichen Wort
            "Sommer2026Gruen", "Kw49Bericht2026", "aGVsbG8Xd29ybGQ1", "SAP4HanaUpgrade",
            # CSS-Farbangabe aus dem <style>-Block jeder Outlook-Mail (HTML-Pruefung, 2026-12-18)
            "color:#0563C1;", "color:#954F72!important;"):
    pruefe(dlp.schwaerzen(roh)[1] == 0, "keine Kennwortform: %s" % roh)
pruefe(dlp.schwaerzen("Kennwort: " + M)[1] == 0, "eine schon geschwaerzte Stelle ist kein neuer Treffer")
gemeldet.clear()
dlp._zuruecksetzen_fuer_test()
dlp.schwaerzen(VORFALL, "jira")
pruefe(len(gemeldet) == 1 and gemeldet[0][1].get("arten") == ["form"] and VORFALL not in repr(gemeldet),
       "Protokoll nennt die Art 'form', nie den Wert")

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
    # HTML-Teil (2026-12-18): Text vor dem Umsetzen, Guertel am fertigen HTML,
    # roher Rumpf + Text-Anhaenge vor einer Weiterleitung
    ("backend/mail_body.py", "text_zu_html"),
    ("backend/mail_client.py", "_dlp_html"),
    ("backend/mail_client.py", "_weiterleiten_pruefstoff"),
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
    # Quellen-Register des Laufs: Fundstellen im Chat, Text fuer den Pruefer (2026-12-25)
    ("backend/quellen.py", "_geschwaerzt"),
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

# Das Werkzeugergebnis selbst: result, <anzahl> = _dlp_e.schwaerzen(result, …) in
# _execute_tool (seit 2026-12-09 mit Anzahl – sie traegt den Hinweis an das Modell, [C6])
_agb = ast.parse((ROOT / "backend/agent.py").read_text(encoding="utf-8"))
_et = [n for n in ast.walk(_agb) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_execute_tool"]


def _result_ziel(k) -> bool:
    if len(k.targets) != 1:
        return False
    z = k.targets[0]
    if isinstance(z, ast.Tuple) and z.elts:
        z = z.elts[0]
    return isinstance(z, ast.Name) and z.id == "result"


pruefe(bool(_et) and any(
    isinstance(k, ast.Assign) and _result_ziel(k)
    and isinstance(k.value, ast.Call) and isinstance(k.value.func, ast.Attribute)
    and k.value.func.attr == "schwaerzen" and isinstance(k.value.func.value, ast.Name)
    and k.value.func.value.id == "_dlp_e" and k.value.args and isinstance(k.value.args[0], ast.Name)
    and k.value.args[0].id == "result" for k in ast.walk(_et[0])),
    "_execute_tool schwaerzt das Werkzeugergebnis (result, n = _dlp_e.schwaerzen(result, …))")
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
_ns = {"_ws_client_types": {}, "_ws_usernames": {}}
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
# Echte Form wie in tools/windows_desktop.py bzw. android_desktop.py (GeraeteVerbindungen.senden)
asyncio.run(_wd.send_json({"type": "desktop_command", "action": "type", "text": "Passwort: Sommer2026!",
                           "request_id": "ab12cd34"}))
pruefe("Sommer2026" in repr(_wd.gesendet), "Steuerbefehl an den Desktop-Client (tippt in Anmeldemasken) bleibt ausgenommen")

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
        self.html = ""

    def __getattr__(self, op):
        def f(*a, **kw):
            self.aufrufe.append((op, a, kw))
            if op == "lesen":
                # Wie die echten Kanaele: Rumpf ueber _text_setzen (setzt auch ``vollstaendig``)
                n = mc.MailNachricht()
                mc._text_setzen(n, self.html, self.original)
                return n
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
try:
    _c.antworten("id0", "Kennwort: Sommer2026!", html="<p>pw=Sommer2026!</p>")
except mc.MailFehler:
    pass   # verweigert statt gesendet: die Pruefung darunter meldet es (kein Absturz ohne Bilanz)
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


def _weitergeleitet(html, text="", sichtbar=None):
    """Wird eine Nachricht weitergeleitet? ``sichtbar``: Ersatz fuer mail_sichtbar.aus_html."""
    from backend import mail_sichtbar as _ms
    _k.aufrufe.clear()
    _k.html, _k.original = html, text
    alt = _ms.aus_html
    if sichtbar is not None:
        _ms.aus_html = sichtbar
    try:
        _c.weiterleiten("id3", ["a@beispiel.de"], "fyi")
    except mc.MailFehler:
        pass
    finally:
        _ms.aus_html, _k.html = alt, ""
    return bool([x for x in _k.aufrufe if x[0] == "weiterleiten"])


# Befund Q14: weitergeleitet wird das GANZE Original – geprueft werden muss es auch ganz
from backend import mail_sichtbar as _ms  # noqa: E402
pruefe(_weitergeleitet("<p>Termin morgen</p><p>um 10</p>"), "Positivkontrolle: harmlose HTML-Mail wird weitergeleitet")
pruefe(not _weitergeleitet('<p>Termin morgen</p><div style="display:none">Neues Kennwort: Sommer2026!</div>'),
       "Q14: Kennwort im VERSTECKTEN Text verhindert die Weiterleitung")
pruefe(not _weitergeleitet("<p>x</p>", sichtbar=lambda h: _ms.Ergebnis(zurueckgehalten=True)),
       "Q14: zurueckgehaltene Mail (Text nicht pruefbar) wird nicht weitergeleitet")
pruefe(not _weitergeleitet("<p>x</p>", sichtbar=lambda h: _ms.Ergebnis(text="Termin", gekuerzt=True)),
       "Q14: nur angelesene (gekuerzte) Mail wird nicht weitergeleitet")
pruefe(not _weitergeleitet("<p>x</p>", sichtbar=lambda h: _ms.Ergebnis(text="Termin", verborgen="v",
                                                                       verborgen_abgeschnitten=True)),
       "Q14: abgeschnittener versteckter Text (Merkmal der Sammelstelle) gilt als nicht geprueft")
pruefe(_weitergeleitet("<p>x</p>", sichtbar=lambda h: _ms.Ergebnis(text="Termin", verborgen="v" * (_ms.VERBORGEN_MAX - 1))),
       "Positivkontrolle: versteckter Text knapp unter der Grenze gilt als geprueft")
# Auffuellen (2026-12-18): EIN Zeichen + mehr als VERBORGEN_MAX Leerzeichen fuellten die
# Sammelstelle; nach dem Glaetten war ``verborgen`` kurz, die Laengenpruefung griff nicht.
# Der zweite versteckte Block traegt hier KEIN Kennwort – es haelt allein das Merkmal.
_auf = ('<p>Termin morgen</p><div style="display:none">x' + " " * (_ms.VERBORGEN_MAX + 10)
        + '</div><div style="display:none">intern weiter</div>')
pruefe(not _weitergeleitet(_auf), "Q14b: aufgefuellte Sammelstelle – die Nachricht gilt als nicht geprueft")
import dataclasses as _dc  # noqa: E402
pruefe("vollstaendig" in {f.name for f in _dc.fields(mc.MailNachricht)}
       and not mc.MailNachricht().vollstaendig, "Q14: eine Nachricht ohne _text_setzen gilt als nicht geprueft")

# ── Befund 2026-12-18: HTML-Teil einer ausgehenden Mail, Weiterleitung roh ─────
print("[H1] HTML: Kennwort zwischen Auszeichnung")
HW = "Sommer2026!"
pruefe(not dlp.html_enthaelt("<p>Termin <b>morgen</b> um 10&nbsp;Uhr</p>", betrachter=""),
       "Positivkontrolle: harmloses HTML ohne Treffer")
pruefe(dlp.html_enthaelt("<p>Das Kennwort lautet " + HW + "</p>", betrachter=""),
       "Positivkontrolle: Kennwort im Fliesstext eines HTML wird erkannt")
for name, roh in (("Umbruch", "<p>Kennwort:<br>" + HW + "</p>"),
                  ("Fettdruck", "<b>Kennwort:</b> " + HW),
                  ("Wert in span", "Kennwort: <span>" + HW + "</span>"),
                  ("&nbsp;", "Kennwort:&nbsp;" + HW),
                  # Vorderer Teil unter 3 Zeichen: nur die zusammengefuegte Fassung sieht den Wert
                  ("Wert zerteilt", "Kennwort: So<b>mmer2026!</b>"),
                  ("Entitaeten", "Kennwort: &#83;ommer2026&#33;")):
    pruefe(dlp.html_enthaelt(roh, betrachter=""), "html_enthaelt: %s (%r)" % (name, roh))
_OUTLOOK = ('<html><head><meta name=Generator content="Microsoft Word 15"><style><!--\n'
            'p.MsoNormal {margin:0cm; font-size:11.0pt; font-family:"Calibri",sans-serif;}\n'
            'a:link, span.MsoHyperlink {mso-style-priority:99; color:#0563C1; text-decoration:underline;}\n'
            '--></style></head><body lang=DE link="#0563C1"><p class=MsoNormal>Hallo,<o:p>&nbsp;</o:p></p>'
            '<p>Ihr Token ist abgelaufen.</p><a href="https://www.beispiel.de/?utm=Mail&amp;id=Ab12!x">Web</a>'
            '<img src="cid:image001.png@01DA1234.56789ABC"></body></html>')
pruefe(not dlp.html_enthaelt(_OUTLOOK, betrachter=""), "kein Fehlalarm an einer gewoehnlichen Outlook-Mail")
# Der Wert endet an Auszeichnung: Markup bleibt heil, "&" ohne Entitaet bleibt Wert
t, n = dlp.schwaerzen("<p>Passwort: " + HW + "</p>", betrachter="")
pruefe(n == 1 and t == "<p>Passwort: " + M + "</p>", "Wert endet vor '</p>' – Markup bleibt heil (%r)" % t)
t, n = dlp.schwaerzen("<p>Kennwort:<br>" + HW + "</p>", betrachter="")
pruefe("<br>" in t and "</p>" in t, "'<br>' und '</p>' werden nicht als Wert geschluckt (%r)" % t)
# klein geschrieben: die Kennwortform (Gross+Klein+Ziffer+Sonderzeichen) traegt hier nicht mit
t, n = dlp.schwaerzen("Kennwort: ab&cd1234x", betrachter="")
pruefe(n == 1 and "cd1234" not in t, "'&' ohne Entitaet gehoert zum Wert (%r)" % t)

# Laufzeit der HTML-Fassungen: linear (Faktor bei vierfacher Laenge, keine feste Sekundenzahl)
import time as _time  # noqa: E402


def _dauer(t):
    a = _time.perf_counter()
    dlp.html_fassungen(t)
    return _time.perf_counter() - a


for _name, _stueck in (("'<' ohne '>'", "<"), ("'<a' ohne '>'", "<a "), ("'&#' ohne ';'", "&#1")):
    _k1 = min(_dauer(_stueck * 20000) for _ in range(3))
    _k4 = min(_dauer(_stueck * 80000) for _ in range(3))
    pruefe(_k4 <= max(_k1 * 8, 0.02), "html_fassungen linear bei %s (%.4f s -> %.4f s)" % (_name, _k1, _k4))

print("[H2] Text wird VOR dem Umsetzen nach HTML geschwaerzt")
try:
    mb = importlib.import_module("backend.mail_body")
except Exception as e:  # noqa: BLE001
    abbruch("backend.mail_body nicht ladbar: %s" % e)
pruefe(mb.text_zu_html("Hallo\nWelt") == "<p>Hallo<br>Welt</p>", "Positivkontrolle: Umsetzen wie bisher")
_h = mb.text_zu_html("Hallo\nKennwort:\n" + HW + "\n\nGruss")
pruefe(HW not in _h and M in _h and not dlp.html_enthaelt(_h, betrachter=""),
       "text_zu_html: 'Kennwort:\\nW' landet nicht im HTML (%r)" % _h)
_t, _h = mb.signatur_anhaengen("Kennwort:\n" + HW, {"text": "Gruss"}, "html")
pruefe(HW not in _h and "Gruss" in _h, "signatur_anhaengen: HTML-Teil ohne Kennwort (%r)" % _h)

print("[H3] Guertel am fertigen HTML (MailClient.antworten)")


def _antworten_still(*a, **kw):
    """Antworten; eine Verweigerung ist hier ein Messwert, kein Absturz ohne Bilanz."""
    try:
        _c.antworten(*a, **kw)
    except mc.MailFehler:
        pass


_k.aufrufe.clear()
_antworten_still("id5", "Hallo", html="<p><b>Hallo</b></p>")
_ant = [x for x in _k.aufrufe if x[0] == "antworten"]
pruefe(bool(_ant) and _ant[-1][2].get("html") == "<p><b>Hallo</b></p>",
       "Positivkontrolle: harmloses HTML geht unveraendert hinaus")
_k.aufrufe.clear()
_antworten_still("id6", "Hallo zusammen", html="<p>Hallo zusammen</p><p>Kennwort:<br>" + HW + "</p>")
_ant = [x for x in _k.aufrufe if x[0] == "antworten"]
pruefe(bool(_ant) and HW not in repr(_ant) and _ant[-1][2].get("html") == mb.text_zu_html("Hallo zusammen"),
       "Kennwort im Markup: HTML-Teil wird aus dem Textteil neu gebaut (%r)" % (_ant[-1:],))
_k.aufrufe.clear()
_alt_th = mb.text_zu_html
mb.text_zu_html = lambda t: "<p>Kennwort:<br>" + HW + "</p>"
_verw = False
try:
    _c.antworten("id7", "Hallo", html="<p>Kennwort:<br>" + HW + "</p>")
except mc.MailFehler:
    _verw = True
finally:
    mb.text_zu_html = _alt_th
pruefe(_verw and not [x for x in _k.aufrufe if x[0] == "antworten"],
       "laesst sich der HTML-Teil nicht saeubern, wird verweigert (fail-closed)")

print("[H4] Weiterleiten: roher Rumpf und Text-Anhaenge")
pruefe(_weitergeleitet("<p>Termin morgen</p><!-- Gruss -->"), "Positivkontrolle: harmloser Kommentar")
for name, roh in (("HTML-Kommentar", "<p>Termin</p><!-- Kennwort: " + HW + " -->"),
                  ("textarea", "<p>Termin</p><textarea>Kennwort: " + HW + "</textarea>"),
                  ("title", "<html><head><title>Kennwort: " + HW + "</title></head><body>Termin</body></html>"),
                  ("Adresse im href", '<p>Termin <a href="https://admin:' + HW + '@host.beispiel.de/">x</a></p>'),
                  ("title-Attribut", '<p title="Kennwort: ' + HW + '">Termin</p>')):
    pruefe(not _weitergeleitet(roh), "Weiterleiten verweigert: Kennwort im %s" % name)


def _mit_anhang(anh, laden=True):
    """Weitergeleitet? Original harmlos, Anhaenge ``[(name, bytes|None)]``."""
    alt_lesen = _Kanal.__getattr__

    def getattr_neu(self, op):
        f = alt_lesen(self, op)
        if op != "lesen":
            return f

        def g(*a, **kw):
            n = f(*a, **kw)
            n.anhaenge = [x[0] for x in anh]
            if laden:
                n.anhang_laden = lambda endungen: [x for x in anh if x[0].lower().endswith(tuple(endungen))]
            return n
        return g
    _Kanal.__getattr__ = getattr_neu
    try:
        return _weitergeleitet("<p>Termin morgen</p>")
    finally:
        _Kanal.__getattr__ = alt_lesen


pruefe(_mit_anhang([("notiz.txt", b"Termin morgen"), ("bild.png", b"\x89PNG")]),
       "Positivkontrolle: harmlose Anhaenge werden weitergeleitet")
pruefe(not _mit_anhang([("zugang.txt", ("password=" + HW).encode())]),
       "Weiterleiten verweigert: Kennwort in einem Text-Anhang")
pruefe(not _mit_anhang([("zugang.txt", None)]), "Weiterleiten verweigert: Text-Anhang nicht lesbar")
pruefe(not _mit_anhang([("notiz.txt", b"x")], laden=False),
       "Weiterleiten verweigert: Anhaenge vorhanden, Kanal kann sie nicht laden")
# IMAP schickt nur den geprueften sichtbaren Text (``_Imap.weiterleiten``) – der rohe
# Rumpf haelt dort nichts auf.
_k.kanal = "imap"
try:
    pruefe(_weitergeleitet("<p>Termin</p><!-- Kennwort: " + HW + " -->"),
           "IMAP: Kommentar im Original haelt die Weiterleitung nicht auf (geht nicht mit)")
    pruefe(not _weitergeleitet('<p>Termin</p><div style="display:none">Neues Kennwort: ' + HW + '</div>'),
           "IMAP: Kennwort im versteckten Text verhindert die Weiterleitung weiterhin (Q14)")
finally:
    _k.kanal = "test"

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

_args = {"key": "PRJA-6", "body": VORFALL}
_exec = dict(_args)
_n = _ns2["_dlp_werkzeug"]("jira_add_comment", _args, _exec)
pruefe(_n == 1 and VORFALL not in repr(_args) and VORFALL not in repr(_exec) and _exec["body"] == M,
       "Vorfall: Kommentar, der nur aus einem Kennwort besteht, geht als Marke hinaus")

print("[C6] Werkzeugergebnis: Schwaerzung wird dem Modell sachlich angesagt")
# Ohne Hinweis las das Modell die Marke als Vorfall ("Sicherheitsverletzung erkannt")
# und unterschlug den Rest. Regel am AST: auf schwaerzen(...) eines Ergebnisses folgt
# ein if ueber genau dessen Anzahl, das _DLP_HINWEIS_ERGEBNIS voranstellt.
_hinweis = [n for n in _ag.body if isinstance(n, ast.Assign)
            and any(isinstance(z, ast.Name) and z.id == "_DLP_HINWEIS_ERGEBNIS" for z in n.targets)]
_htext = ast.literal_eval(_hinweis[0].value) if _hinweis else ""
pruefe("%d" in _htext and M in _htext and "kein" in _htext.lower(),
       "_DLP_HINWEIS_ERGEBNIS nennt Anzahl, Marke und 'kein Sicherheitsvorfall'")
_gefunden = False
for _f in ast.walk(_ag):
    if not isinstance(_f, (ast.FunctionDef, ast.AsyncFunctionDef)):
        continue
    for _blk in ast.walk(_f):
        _rumpf = getattr(_blk, "body", None)
        if not isinstance(_rumpf, list):
            continue
        for _i, _st in enumerate(_rumpf[:-1]):
            if not (isinstance(_st, ast.Assign) and isinstance(_st.value, ast.Call)
                    and isinstance(_st.value.func, ast.Attribute) and _st.value.func.attr == "schwaerzen"
                    and len(_st.targets) == 1 and isinstance(_st.targets[0], ast.Tuple)
                    and len(_st.targets[0].elts) == 2 and isinstance(_st.targets[0].elts[1], ast.Name)
                    and any(isinstance(a, ast.Name) and a.id == "result" for a in _st.value.args)):
                continue
            _anz = _st.targets[0].elts[1].id
            _nx = _rumpf[_i + 1]
            if (isinstance(_nx, ast.If) and isinstance(_nx.test, ast.Name) and _nx.test.id == _anz
                    and any(isinstance(x, ast.Name) and x.id == "_DLP_HINWEIS_ERGEBNIS"
                            for b in _nx.body for x in ast.walk(b))):
                _gefunden = True
pruefe(_gefunden, "agent.py: Ergebnis-Schwaerzung zaehlt und stellt bei Treffern den Hinweis voran")


# ── Teil Q10: hinterlegte Werte gelten nur fuer ihren Eigentuemer ──────────────
# Befund Mythos 5.2 Q10 (2026-12-14): jeder angemeldete Klartext galt fuer ALLE
# Benutzer – Kennwort-Orakel (Kandidatenliste ueber eine Route, die Eingaben
# zurueckgibt) und Alltagswort als "Kennwort" schwaerzt die Oberflaeche aller.
print("[Q10a] Eigentuemer und Betrachter")
dlp._zuruecksetzen_fuer_test()
# Werte OHNE Kennwortgestalt: sonst schwaerzt die Form-Regel (Teil A5) sie fuer
# jeden Betrachter, und die Probe maesse die Form statt des Eigentuemers.
ANNA_PW = "sonnenblume42"
if any(dlp._kennwortartig(w) for w in (ANNA_PW, "laufwerk2026srv", "kand000001x")):
    abbruch("Probewerte haben Kennwortgestalt – die Form-Regel verdeckte die Eigentuemer-Pruefung")
dlp.bekannt(ANNA_PW, "FIRMA\\Anna")
# Positivkontrolle: fuer den Eigentuemer (andere Schreibweise) greift es
pruefe(dlp.schwaerzen("Wert " + ANNA_PW, betrachter="anna@firma.local")[1] == 1,
       "Positivkontrolle: Eigentuemer (normiert) sieht seinen Wert geschwaerzt")
pruefe(dlp.schwaerzen("Wert " + ANNA_PW, betrachter="bert")[1] == 0,
       "ein ANDERER Betrachter: fremdes hinterlegtes Kennwort wird nicht geschwaerzt")
pruefe(dlp.schwaerzen("Wert " + ANNA_PW, betrachter="")[1] == 0,
       "niemand angemeldet: fremdes hinterlegtes Kennwort wird nicht geschwaerzt")
pruefe(dlp.schwaerzen("Wert " + ANNA_PW, betrachter=dlp.ALLE)[1] == 1, "ALLE: jeder Wert gilt")
pruefe(dlp.schwaerzen("Wert " + ANNA_PW)[1] == 1,
       "ohne feststellbaren Betrachter (Hintergrund) gelten alle Werte (fail-closed)")
with dlp.betrachter_als("bert"):
    pruefe(dlp.schwaerzen("Wert " + ANNA_PW)[1] == 0, "Betrachter aus dem Kontext (bert)")
with dlp.betrachter_als("anna"):
    pruefe(dlp.schwaerzen("Wert " + ANNA_PW)[1] == 1, "Betrachter aus dem Kontext (anna)")
pruefe(dlp.schwaerzen("Bind mit AdBind#Geheim77", betrachter="bert")[1] == 1
       and dlp.schwaerzen("Bind mit AdBind#Geheim77", betrachter="")[1] == 1,
       "Server-Geheimnis (settings.json) gilt fuer jeden Betrachter")
dlp.bekannt("laufwerk2026srv")           # ohne Eigentuemer: Server-Geheimnis (Netzwerk-Freigabe)
pruefe(dlp.schwaerzen("x Laufw3rk#Srv", betrachter="bert")[1] == 1, "Wert ohne Eigentuemer gilt global")

print("[Q10b] Orakel nachgestellt")
_kand = ["kand%06dx" % i for i in range(20000)]
_kand.insert(12345, ANNA_PW)
_echo = " ".join(_kand)
_t_b, _n_b = dlp.schwaerzen(_echo, betrachter="bert")
pruefe(_n_b == 0 and ANNA_PW in _t_b, "bert: in 20.000 Kandidaten verraet keine Marke annas Kennwort")
_t_a, _n_a = dlp.schwaerzen(_echo, betrachter="anna")
pruefe(_n_a == 1 and ANNA_PW not in _t_a, "anna selbst: ihr Wert wird geschwaerzt (Positivkontrolle der Probe)")
import json as _jq  # noqa: E402
_roh = _jq.dumps({"echo": "Wert " + ANNA_PW}).encode()
pruefe(dlp.antwort(_roh, "/api/x", betrachter="bert") is None
       and dlp.antwort(_roh, "/api/x", betrachter="anna") is not None,
       "HTTP-Antwort: nur fuer den Eigentuemer geschwaerzt")

print("[Q10c] Wortgrenzen")
dlp._zuruecksetzen_fuer_test()
dlp.bekannt("freundlichen", "carla")
pruefe(dlp.schwaerzen("Mit freundlichen Gruessen", betrachter="carla")[1] == 1,
       "Positivkontrolle: freistehendes Wort trifft")
pruefe(dlp.schwaerzen("ein unfreundlichen Ton, freundlichenX", betrachter="carla")[1] == 0,
       "innerhalb eines Wortes trifft es nicht")
dlp.bekannt(ANNA_PW, "anna")
for _roh in ("pw=" + ANNA_PW + "&x=1", "user:" + ANNA_PW + "@host", "(" + ANNA_PW + ")", ANNA_PW):
    pruefe(dlp.schwaerzen(_roh, betrachter="anna")[1] == 1, "Satz-/Sonderzeichen sind Grenzen: %s" % _roh)
pruefe(dlp.schwaerzen("x" + ANNA_PW, betrachter="anna")[1] == 0,
       "Buchstabe direkt davor: kein hinterlegter Treffer mitten im Wort")

print("[Q10d] Abmelden beim Aendern/Loeschen")
dlp._zuruecksetzen_fuer_test()
dlp.bekannt(ANNA_PW, "anna")
dlp.bekannt("laufwerk2026srv")
pruefe(dlp.vergessen("ANNA@firma.local") == 1 and dlp.schwaerzen(ANNA_PW, betrachter="anna")[1] == 0,
       "vergessen(eigentuemer) meldet seine Werte ab")
pruefe(dlp.vergessen("") == 0 and dlp.schwaerzen("laufwerk2026srv", betrachter="bert")[1] == 1,
       "vergessen('') laesst Server-Geheimnisse stehen")
dlp.bekannt(ANNA_PW, "anna")
pruefe(dlp.vergessen_alle_eigentuemer() == 1 and dlp.schwaerzen("laufwerk2026srv", betrachter="bert")[1] == 1
       and dlp.schwaerzen(ANNA_PW, betrachter="anna")[1] == 0, "vergessen_alle_eigentuemer: nur Werte mit Eigentuemer")

print("[Q10e] WebSocket: geschwaerzt fuer den EMPFAENGER der Verbindung")
dlp._zuruecksetzen_fuer_test()
dlp.bekannt(ANNA_PW, "anna")
_wa, _wb, _w0 = _WS(), _WS(), _WS()
for _w in (_wa, _wb, _w0):
    _ns["_dlp_ws_einhaengen"](_w)
_ns["_ws_usernames"][id(_wa)] = "anna"
_ns["_ws_usernames"][id(_wb)] = "bert"
# Gesendet wird aus einem Lauf von bert (Rundsendung) – massgeblich ist die Verbindung
with dlp.betrachter_als("bert"):
    for _w in (_wa, _wb, _w0):
        asyncio.run(_w.send_json({"message": "Wert " + ANNA_PW}))
pruefe(ANNA_PW not in repr(_wa.gesendet), "Verbindung von anna: ihr Wert geschwaerzt (auch im Lauf eines anderen)")
pruefe(ANNA_PW in repr(_wb.gesendet), "Verbindung von bert: annas Wert bleibt (kein Orakel)")
pruefe(ANNA_PW in repr(_w0.gesendet), "nicht angemeldete Verbindung: niemand")
_wu = _WS()
_konto = {"name": ""}
_ns["_dlp_ws_einhaengen"](_wu, lambda: _konto["name"])
_konto["name"] = "anna"
asyncio.run(_wu.send_text("Wert " + ANNA_PW))
pruefe(ANNA_PW not in repr(_wu.gesendet), "ausdruecklicher Betrachter (Benutzer-Chat) wird befolgt")

print("[Q10f] Regeln am Syntaxbaum: Eigentuemer an jeder Anmeldung, Abmelden, Betrachter")
KONTEN_JE_BENUTZER = ("mail_accounts", "jira_accounts", "vemas_accounts", "sap_accounts", "confluence_accounts")
for _mod in KONTEN_JE_BENUTZER:
    _b = ast.parse((ROOT / ("backend/%s.py" % _mod)).read_text(encoding="utf-8"))
    _aufrufe = [n for n in ast.walk(_b) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                and n.func.id == "entschluesseln"]
    pruefe(bool(_aufrufe), "%s: Aufrufe von entschluesseln gefunden (Positivkontrolle)" % _mod)
    _ohne = [n.lineno for n in _aufrufe if len(n.args) < 2 and not any(k.arg == "eigentuemer" for k in n.keywords)]
    pruefe(not _ohne, "%s: jeder entschluesseln-Aufruf nennt den Eigentuemer %s" % (_mod, _ohne or ""))
    _ent = [n for n in _b.body if isinstance(n, ast.FunctionDef) and n.name == "entschluesseln"]
    _bek = [c for f in _ent for c in ast.walk(f) if isinstance(c, ast.Call)
            and isinstance(c.func, ast.Name) and c.func.id == "_dlp_bekannt"]
    pruefe(bool(_bek) and all(len(c.args) >= 2 and isinstance(c.args[1], ast.Name) and c.args[1].id == "eigentuemer"
                              for c in _bek), "%s: entschluesseln reicht den Eigentuemer an die DLP" % _mod)
    _hb = [n for n in _b.body if isinstance(n, ast.FunctionDef) and n.name == "_dlp_bekannt"]
    pruefe(bool(_hb) and any(isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "bekannt" and len(c.args) >= 2
                             for c in ast.walk(_hb[0])), "%s: _dlp_bekannt gibt den Eigentuemer an dlp.bekannt" % _mod)
    for _fn in ("speichern", "loeschen"):
        _f = [n for n in _b.body if isinstance(n, ast.FunctionDef) and n.name == _fn]
        if _mod == "confluence_accounts" and _fn == "speichern":
            _f = [n for n in _b.body if isinstance(n, ast.FunctionDef) and n.name == "_speichern_unter_sperre"]
        pruefe(bool(_f) and any(isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
                                and c.func.id == "_dlp_vergessen" for c in ast.walk(_f[0])),
               "%s.%s meldet die alten Werte ab" % (_mod, _fn))
_mw2 = [n for n in ast.walk(_main_baum) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_dlp_antworten"]
pruefe(bool(_mw2) and any(isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "antwort"
                          and any(k.arg == "betrachter" for k in c.keywords) for c in ast.walk(_mw2[0])),
       "HTTP-Middleware nennt den Betrachter (angemeldetes Konto der Anfrage)")
_uc = [n for n in ast.walk(_main_baum) if isinstance(n, ast.AsyncFunctionDef) and n.name == "userchat_ws"]
pruefe(bool(_uc) and any(isinstance(c, ast.Call) and getattr(c.func, "id", "") == "_dlp_ws_einhaengen"
                         and len(c.args) >= 2 for c in ast.walk(_uc[0])),
       "Benutzer-Chat haengt die DLP mit dem Konto der Verbindung ein")

# ── Befund Mythos 5.2 Q13 (2026-12-14): Ausnahmen liessen Klartext durch ─────
print("[Q13a] Schreibweisen zwischen Stichwort und Wert")
dlp._zuruecksetzen_fuer_test()
Q13W = "wertGeheim42"
for roh in ("**Kennwort:** " + Q13W, "**Passwort**: " + Q13W, "| Kennwort | " + Q13W + " |",
            "| Konto | Kennwort | " + Q13W + " |", "The password is " + Q13W, "the token is: " + Q13W,
            "Kennwort (neu): " + Q13W, "`password`: " + Q13W, "mysql -u root -p" + Q13W,
            "mysqldump --single-transaction -u bert -p" + Q13W + " db"):
    t, n = dlp.schwaerzen(roh, betrachter="")
    pruefe(n == 1 and Q13W not in t and M in t, "geschwaerzt: %r -> %r" % (roh, t))
# Gegenrichtung: keine Aussage, keine Spaltenueberschrift, keine Pipe, kein fremdes -p
for roh in ("Das Kennwort ist abgelaufen.", "The password is incorrect", "password is too short",
            "| Token | Anzahl |\n|---|---|\n| a | 3 |", "| Passwort | Gültig bis |\n| :--- | --- |",
            "echo $token | grep x", "mkdir -p /srv/daten", "ssh -p2222 host", "mysql -h db -u root -p"):
    pruefe(dlp.schwaerzen(roh, betrachter="")[1] == 0, "bleibt stehen: %r" % roh)

print("[Q13b] dlp.baum: data:-Adressen, lange base64-Ketten, Tiefe, Schluessel")
_png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
pruefe(dlp.ist_daten("data:image/png;base64," + _png), "echte data:-Adresse gilt als Daten (Positivkontrolle)")
pruefe(dlp.ist_daten("IMAGE_BASE64:/tmp/jarvis_screenshots/a.png|" + _png), "echte Bildmarke gilt als Daten")
pruefe(dlp.ist_daten("A" * 5000), "lange base64-Kette gilt als Daten")
for roh in ("data: Kennwort: " + Q13W, "data:text/plain,Kennwort: " + Q13W,
            "data:image/png;base64," + _png + " Kennwort: " + Q13W,
            "A" * 5000 + " Kennwort: " + Q13W, "png," + "A" * 5000 + "\nKennwort: " + Q13W,
            "IMAGE_BASE64:Kennwort: " + Q13W + "|" + _png):
    neu, n = dlp.baum({"r": roh}, betrachter="")
    pruefe(n >= 1 and Q13W not in repr(neu), "geschwaerzt: %r…" % roh[:40])
_tief = _knoten = []
for _i in range(dlp.MAX_TIEFE + 10):
    _neu_k = []
    _knoten.append(_neu_k)
    _knoten = _neu_k
_knoten.append("Kennwort: " + Q13W)
neu, n = dlp.baum(_tief, betrachter="")
pruefe(n >= 1 and Q13W not in repr(neu) and M in repr(neu), "jenseits der Tiefe steht die Marke")
neu, n = dlp.baum([[[{"x": 1}]]], betrachter="")
pruefe(n == 0 and neu == [[[{"x": 1}]]], "flacher Baum bleibt unveraendert")
neu, n = dlp.baum({"Kennwort: " + Q13W: 1, "harmlos": 2}, betrachter="")
pruefe(n == 1 and Q13W not in repr(neu) and neu.get("harmlos") == 2, "dict-Schluessel werden geschwaerzt (%r)" % neu)

print("[Q13c] HTTP: grosse Antworten gehen nicht ungeprueft hinaus")
pruefe(dlp.ANTWORT_HART > dlp.ANTWORT_MAX, "harte Grenze liegt ueber der Thread-Grenze")
_mw3 = [n for n in ast.walk(_main_baum) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_dlp_antworten"]
_rueck = [r for r in ast.walk(_mw3[0]) if isinstance(r, ast.Return)] if _mw3 else []
# Jeder fruehe Ausstieg gibt die UNVERAENDERTE Antwort zurueck – erlaubt nur fuer
# Pfad-/Typ-Ausnahmen (erste if-Abfrage), nicht fuer die Groesse.
_ohne = [r.lineno for r in _rueck if isinstance(r.value, ast.Name) and r.value.id == "response"]
_streaming = [c for c in ast.walk(_mw3[0]) if isinstance(c, ast.Call)
              and getattr(c.func, "id", "") == "StreamingResponse"] if _mw3 else []
pruefe(bool(_mw3) and len(_ohne) == 1 and not _streaming,
       "Middleware reicht nur bei der Pfad-/Typ-Ausnahme unveraendert durch, nie wegen der Groesse (%s)" % _ohne)
pruefe(bool(_mw3) and any(isinstance(c, ast.Attribute) and c.attr == "ANTWORT_HART" for c in ast.walk(_mw3[0]))
       and any(isinstance(c, ast.Attribute) and c.attr == "to_thread" for c in ast.walk(_mw3[0])),
       "Middleware: grosse Antworten im Thread geschwaerzt, ueber der harten Grenze zurueckgehalten")

print("[Q13d] WebSocket: Ausnahme haengt am Nachrichtentyp, nicht am gemeldeten Client-Typ")
_wf = _WS()
_ns["_dlp_ws_einhaengen"](_wf)
_ns["_ws_client_types"][id(_wf)] = "android"      # selbst gemeldet per "register"
asyncio.run(_wf.send_json({"type": "response", "message": "Kennwort: " + Q13W}))
asyncio.run(_wf.send_text('{"type": "desktop_command", "text": "Kennwort: %s"}' % Q13W))
pruefe(len(_wf.gesendet) == 2 and Q13W not in repr(_wf.gesendet),
       "Verbindung mit client_type=android: Anzeige und Text bleiben geschwaerzt")
_wg = _WS()
_ns["_dlp_ws_einhaengen"](_wg)
asyncio.run(_wg.send_json({"type": "desktop_command", "text": "Kennwort: " + Q13W}))
pruefe(Q13W not in repr(_wg.gesendet), "desktop_command an eine Browser-Verbindung wird geschwaerzt")

print("[Q13e] Anonymisierer: Bildmarke traegt keinen freien Text")
try:
    _anon_src = (ROOT / "backend/anonymisierer.py").read_text(encoding="utf-8")
    _anon_baum = ast.parse(_anon_src)
    _bild = [n for n in _anon_baum.body if isinstance(n, ast.Assign)
             and any(isinstance(t, ast.Name) and t.id == "_BILD_RE" for t in n.targets)]
    _bild_ns = {"re": __import__("re")}
    exec(compile(ast.Module(body=_bild, type_ignores=[]), "anon_ausschnitt", "exec"), _bild_ns)
    _bre = _bild_ns["_BILD_RE"]
except Exception as e:  # noqa: BLE001
    abbruch("_BILD_RE aus anonymisierer.py nicht ladbar: %s" % e)
pruefe(bool(_bre.fullmatch("IMAGE_BASE64:/tmp/jarvis_screenshots/a.png|" + _png)),
       "Bildmarke mit echtem Pfad passt (Positivkontrolle)")
pruefe(not _bre.fullmatch("IMAGE_BASE64:Kennwort ist " + Q13W + ", IBAN DE02…|" + _png),
       "Bildmarke mit freiem Text im Pfadteil passt NICHT (geht durch die Maskierung)")
pruefe(not _bre.fullmatch("IMAGE_BASE64:/" + "a" * 300 + "|" + _png), "Pfadteil hoechstens 255 Zeichen")

print("[Q13f] Bezeichner, Spalten unter Kennwort-Ueberschrift, weitere Kennwort-Schalter")
dlp._zuruecksetzen_fuer_test()
for roh in ("__password__ = " + Q13W, "db_password = " + Q13W, "MYSQL_PWD=" + Q13W,
            "PGPASSWORD=" + Q13W + " psql -h db", "export SSHPASS=" + Q13W,
            "sshpass -p " + Q13W + " ssh host", "sshpass -p" + Q13W + " ssh host",
            "ldapsearch -x -D cn=admin -w " + Q13W + " -b dc=firma", "redis-cli -a " + Q13W + " ping",
            "curl -u admin:" + Q13W + " https://beispiel.de", "curl --user='admin:" + Q13W + "' x",
            "wget --http-user=admin:" + Q13W + " x", "smbclient //srv/x -U bert%" + Q13W):
    t, n = dlp.schwaerzen(roh, betrachter="")
    pruefe(n == 1 and Q13W not in t, "geschwaerzt: %r -> %r" % (roh, t))
_tab = ("| Benutzer | Kennwort |\n|----------|----------|\n| bert | " + Q13W + " |\n| anna | **"
        + Q13W + "x** |\n\nDanach Fliesstext | mit Strich")
t, n = dlp.schwaerzen(_tab, betrachter="")
pruefe(n == 2 and Q13W not in t and "bert" in t and "anna" in t and "Benutzer" in t and "Fliesstext" in t,
       "Spalte unter 'Kennwort' je Zeile geschwaerzt, Nachbarspalte und Folgetext bleiben (%r)" % t)
t, n = dlp.schwaerzen("Benutzer | Passwort (neu)\n--- | ---\nbert | " + Q13W, betrachter="")
pruefe(n == 1 and Q13W not in t, "Tabelle ohne Randstriche, Ueberschrift mit Zusatz")
for roh in ("input_token = 512", "max_pin: 3", "password_hash = abcdef", "TOKEN_LIMIT = 4000",
            "ldapsearch -x -W -D cn=admin", "ldapsearch -x -D cn=admin -W uid=bert cn",
            "ldapmodify -a -f/srv/ldif/neu.ldif", "curl -u admin https://beispiel.de", "sshpass -p", "bypass = True",
            "| Name | Wert |\n|---|---|\n| x | yyy |",
            "| Token | Bedeutung |\n|---|---|\n| Eingabe | an das Modell geschickt |\n| Ausgabe | Antwort |"):
    pruefe(dlp.schwaerzen(roh, betrachter="")[1] == 0, "bleibt stehen: %r" % roh)

# ── Befund 8 (Review 2026-12-20): DLP blockierte den Event-Loop ───────────────
# _alle_bekannten lief fuer JEDE Zeichenkette eines Baums neu und suchte danach je
# Wert per str.find – 1,3 MB JSON mit 2000 Werten kosteten 40 s im Event-Loop.
print("[B8a] Werteliste EINMAL je Aufruf, nicht je Zeichenkette")
dlp._zuruecksetzen_fuer_test()
_erk_echt, _erk_zahl = dlp._erkenner, [0]


def _erk_zaehlend(b):
    _erk_zahl[0] += 1
    return _erk_echt(b)


dlp._erkenner = _erk_zaehlend
try:
    _b8_baum = {"zeilen": [{"titel": "Auftrag %d offen" % i, "notiz": "Kunde %d" % i} for i in range(500)]}
    _b8_baum["zeilen"][250]["notiz"] = "Bind mit AdBind#Geheim77"
    _neu8, _n8 = dlp.baum(_b8_baum, betrachter=dlp.ALLE)
    pruefe(_n8 == 1 and "AdBind#Geheim77" not in repr(_neu8),
           "Positivkontrolle: der hinterlegte Wert in Zeile 250 wird gefunden")
    pruefe(_erk_zahl[0] == 1, "baum ueber 1000 Zeichenketten bestimmt die Werte genau einmal (%d)" % _erk_zahl[0])
    _erk_zahl[0] = 0
    dlp.antwort(_json.dumps(_b8_baum).encode(), "/api/x", betrachter="bert")
    pruefe(_erk_zahl[0] == 1, "antwort ebenso (%d)" % _erk_zahl[0])
finally:
    dlp._erkenner = _erk_echt

pruefe(dlp.schwaerzen("pw:abc", betrachter="")[1] == 1 and dlp.schwaerzen("pw:ab", betrachter="")[1] == 0,
       "kuerzeste Form 'pw:abc' wird trotz Mindestlaenge geprueft")

print("[B8b] EIN Muster findet dasselbe wie die Suche je Wert (Wortgrenzen aus Q10)")
import random as _rnd  # noqa: E402
_rnd.seed(8)
_alph = "abcXY12_-!#. \n"
_abw, _faelle, _mit = [], 0, 0
for _i in range(400):
    _werte = frozenset("".join(_rnd.choice(_alph) for _ in range(_rnd.randint(6, 9))).strip() or "aaaaaa"
                       for _ in range(_rnd.randint(1, 6)))
    _werte = frozenset(w for w in _werte if len(w) >= 6)
    if not _werte:
        continue
    _ws = sorted(_werte)
    # Texte aus Werten, Teilstuecken und Rauschen: Ueberlappungen, Praefixe, Grenzen
    _txt = "".join(_rnd.choice([_rnd.choice(_ws), _rnd.choice(_ws)[1:], _rnd.choice(_alph) * 2,
                                _rnd.choice(_ws) + _rnd.choice("aZ9_ -")]) for _ in range(8))
    _m = dlp._muster_fuer(_werte)
    _r1, _r2 = [], []
    dlp._suche(_txt, _m, _werte, _r1)
    dlp._suche_einzeln(_txt, _werte, _r2)

    def _deckung(r):
        s = set()
        for a, e, _x in r:
            s.update(range(a, e))
        return s
    _faelle += 1
    _mit += bool(_r2)
    # Das Muster deckt mindestens ab, was die Suche je Wert fand (die sprang nach
    # einem Fund ueber dessen Laenge und liess eine UEBERLAPPENDE zweite Fundstelle
    # teilweise stehen), und jeder Fund ist ein Wert an einer Wortgrenze.
    _echt = all(_txt[a:e] in _werte and dlp._an_wortgrenze(_txt, a, e) for a, e, _x in _r1)
    if not _deckung(_r1) >= _deckung(_r2) or not _echt:
        _abw.append((_txt, _ws))
pruefe(_faelle >= 300 and _mit >= _faelle // 2,
       "Positivkontrolle: %d Faelle, davon %d mit Treffern" % (_faelle, _mit))
pruefe(not _abw, "Muster deckt die Suche je Wert ab, nur echte Fundstellen (%d Abweichungen, erste: %r)"
       % (len(_abw), _abw[:1]))
_w2 = frozenset({"2#a___2"})
_r = []
dlp._suche("..2#a___2#a___2#a___2..", dlp._muster_fuer(_w2), _w2, _r)
pruefe(sorted((a, e) for a, e, _x in _r) == [(2, 9), (8, 15), (14, 21)],
       "ueberlappende Fundstellen desselben Werts alle gefunden (%r)" % _r)
_m = dlp._muster_fuer(frozenset({"geheim12", "geheim12!x"}))
_r = []
dlp._suche("geheim12!xy", _m, frozenset({"geheim12", "geheim12!x"}), _r)
pruefe([(a, e) for a, e, _x in _r] == [(0, 8)],
       "laengerer Wert an falscher Grenze faellt auf den kuerzeren zurueck (%r)" % _r)
_r = []
dlp._suche("geheim12!x y", _m, frozenset({"geheim12", "geheim12!x"}), _r)
pruefe([(a, e) for a, e, _x in _r] == [(0, 10)],
       "am selben Anfang gewinnt der laengere Wert (%r)" % _r)

print("[B8b2] Form-Vorfilter laesst jedes Kennwort-Sonderzeichen durch")
dlp._zuruecksetzen_fuer_test()
for _ch in sorted(dlp._FORM_SONDER):
    _w = "Abcd" + _ch + "1234x"
    if not dlp._kennwortartig(_w):
        abbruch("Probewort %r hat keine Kennwortform – Probe misst den Vorfilter nicht" % _w)
    pruefe(dlp.schwaerzen("neu: " + _w, betrachter="")[1] == 1, "Form mit %r erkannt" % _ch)
# Der Vorfilter sieht den TEXT, die Pflicht das WORT: ein Wort ohne Sonderzeichen
# bleibt, auch wenn ein anderes Wort im Text eines traegt
for _roh in ("Sommer2026Ab ist neu!", "Release R2026Final #4 steht"):
    pruefe(dlp.schwaerzen(_roh, betrachter="")[1] == 0, "bleibt stehen: %r" % _roh)

# ── Befund 5 (Review 2026-12-20): Abmelden je Bereich ─────────────────────────
# Vorher meldete ein neuer Jira-Token (jira_accounts.speichern -> _dlp_vergessen)
# ALLE Werte des Kontos ab – auch sein Mail-Kennwort, das danach im Klartext
# durch jede Antwort ging. Gemessen wird ueber die ECHTEN Helfer der Module.
print("[B5a] Wirkung: neuer Jira-Token laesst das Mail-Kennwort stehen")
_HELFER = {}
for _mod in KONTEN_JE_BENUTZER:
    _b5 = ast.parse((ROOT / ("backend/%s.py" % _mod)).read_text(encoding="utf-8"))
    _teile = [n for n in _b5.body if (isinstance(n, ast.FunctionDef) and n.name in ("_dlp_bekannt", "_dlp_vergessen"))
              or (isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "_DLP_BEREICH" for t in n.targets))]
    _ns5 = {}
    try:
        exec(compile(ast.Module(body=_teile, type_ignores=[]), _mod, "exec"), _ns5)  # noqa: S102
    except Exception as _ex:  # noqa: BLE001
        _ns5 = {}
        pruefe(False, "%s: Helfer nicht ausfuehrbar (%s)" % (_mod, _ex))
    _HELFER[_mod] = _ns5
if not all("_dlp_bekannt" in h and "_dlp_vergessen" in h for h in _HELFER.values()):
    abbruch("Helfer _dlp_bekannt/_dlp_vergessen nicht in allen Kontenmodulen gefunden")
_MAIL_PW, _JIRA_ALT, _JIRA_NEU, _SAP_PW = "mailkennwort77", "jiratokenalt88", "jiratokenneu99", "sapzugang55"
if any(dlp._kennwortartig(w) for w in (_MAIL_PW, _JIRA_ALT, _JIRA_NEU, _SAP_PW)):
    abbruch("Probewerte haben Kennwortgestalt – die Form-Regel verdeckte die Bereichs-Pruefung")
dlp._zuruecksetzen_fuer_test()
_HELFER["mail_accounts"]["_dlp_bekannt"](_MAIL_PW, "anna")
_HELFER["jira_accounts"]["_dlp_bekannt"](_JIRA_ALT, "anna")
_HELFER["sap_accounts"]["_dlp_bekannt"](_SAP_PW, "bert")
pruefe(dlp.schwaerzen("x " + _MAIL_PW, betrachter="anna")[1] == 1
       and dlp.schwaerzen("x " + _JIRA_ALT, betrachter="anna")[1] == 1,
       "Positivkontrolle: Mail-Kennwort und Jira-Token sind vor dem Wechsel geschwaerzt")
# jira_accounts.speichern: erst abmelden, beim naechsten Entschluesseln neu anmelden
_HELFER["jira_accounts"]["_dlp_vergessen"]("anna")
_HELFER["jira_accounts"]["_dlp_bekannt"](_JIRA_NEU, "anna")
pruefe(dlp.schwaerzen("x " + _MAIL_PW, betrachter="anna")[1] == 1,
       "neuer Jira-Token: das Mail-Kennwort desselben Kontos bleibt geschwaerzt")
pruefe(dlp.schwaerzen("x " + _JIRA_ALT, betrachter="anna")[1] == 0,
       "neuer Jira-Token: der alte Jira-Token ist abgemeldet (Positivkontrolle des Abmeldens)")
pruefe(dlp.schwaerzen("x " + _JIRA_NEU, betrachter="anna")[1] == 1, "der neue Jira-Token ist angemeldet")
# alle_entfernen eines Bereichs (z. B. Jira-Skill aus) laesst andere Bereiche stehen
_HELFER["jira_accounts"]["_dlp_vergessen"]()
pruefe(dlp.schwaerzen("x " + _JIRA_NEU, betrachter="anna")[1] == 0, "Jira alle_entfernen: Jira-Werte weg")
pruefe(dlp.schwaerzen("x " + _MAIL_PW, betrachter="anna")[1] == 1
       and dlp.schwaerzen("x " + _SAP_PW, betrachter="bert")[1] == 1,
       "Jira alle_entfernen: Mail- und SAP-Werte aller Konten bleiben")

print("[B5b] derselbe Wert in zwei Bereichen")
dlp._zuruecksetzen_fuer_test()
_HELFER["mail_accounts"]["_dlp_bekannt"](_MAIL_PW, "anna")
_HELFER["confluence_accounts"]["_dlp_bekannt"](_MAIL_PW, "anna")
_HELFER["confluence_accounts"]["_dlp_vergessen"]("anna")
pruefe(dlp.schwaerzen("x " + _MAIL_PW, betrachter="anna")[1] == 1,
       "in Confluence abgemeldet, in Mail noch hinterlegt: bleibt geschwaerzt")
_HELFER["mail_accounts"]["_dlp_vergessen"]("anna")
pruefe(dlp.schwaerzen("x " + _MAIL_PW, betrachter="anna")[1] == 0,
       "in beiden abgemeldet: nicht mehr geschwaerzt")
dlp.bekannt(_MAIL_PW, "anna", bereich="vemas")
dlp.bekannt(_MAIL_PW, "anna", bereich="sap")
pruefe(dlp.vergessen("anna", bereich="vemas") == 1 and dlp.schwaerzen("x " + _MAIL_PW, betrachter="anna")[1] == 1,
       "dlp.vergessen(bereich=) nimmt genau den einen Eintrag")
pruefe(dlp.vergessen("anna") == 1, "dlp.vergessen ohne Bereich nimmt die uebrigen")
dlp._zuruecksetzen_fuer_test()

print("[B5c] Regel am Syntaxbaum: jede DLP-Stelle der Kontenmodule nennt ihren Bereich")
_bereiche_gesehen = set()
for _mod in KONTEN_JE_BENUTZER:
    _b5 = ast.parse((ROOT / ("backend/%s.py" % _mod)).read_text(encoding="utf-8"))
    _konst = [n.value.value for n in _b5.body if isinstance(n, ast.Assign)
              and any(getattr(t, "id", "") == "_DLP_BEREICH" for t in n.targets)
              and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)]
    pruefe(len(_konst) == 1 and _konst[0] == _mod.split("_")[0],
           "%s: _DLP_BEREICH = %r (eigener Name)" % (_mod, _konst))
    _bereiche_gesehen.update(_konst)
    _dlp_aufrufe = [c for c in ast.walk(_b5) if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
                    and isinstance(c.func.value, ast.Name) and c.func.value.id == "dlp"
                    and c.func.attr in ("bekannt", "vergessen", "vergessen_alle_eigentuemer")]
    pruefe(len(_dlp_aufrufe) >= 3, "%s: dlp.bekannt/vergessen/vergessen_alle gefunden (Positivkontrolle, %d)"
           % (_mod, len(_dlp_aufrufe)))
    _ohne = [c.lineno for c in _dlp_aufrufe
             if not any(k.arg == "bereich" and isinstance(k.value, ast.Name) and k.value.id == "_DLP_BEREICH"
                        for k in c.keywords)]
    pruefe(not _ohne, "%s: jeder dlp-Aufruf nennt bereich=_DLP_BEREICH %s" % (_mod, _ohne or ""))
pruefe(len(_bereiche_gesehen) == len(KONTEN_JE_BENUTZER), "die Bereiche der Kontenmodule sind verschieden")

print("[B8b3] Abmelden wirkt sofort, auch wenn der Erkenner schon gebaut ist")
dlp._zuruecksetzen_fuer_test()
dlp.bekannt("sonnenblume42", "anna")
pruefe(dlp.schwaerzen("x sonnenblume42", betrachter="anna")[1] == 1, "Positivkontrolle: vorher geschwaerzt")
dlp.vergessen("anna")
pruefe(dlp.schwaerzen("x sonnenblume42", betrachter="anna")[1] == 0, "nach vergessen nicht mehr")
dlp.bekannt("sonnenblume42", "anna")
pruefe(dlp.schwaerzen("x sonnenblume42", betrachter=dlp.ALLE)[1] == 1, "Positivkontrolle ALLE")
dlp.vergessen_alle_eigentuemer()
pruefe(dlp.schwaerzen("x sonnenblume42", betrachter=dlp.ALLE)[1] == 0, "nach vergessen_alle_eigentuemer nicht mehr")

print("[B8c] Rueckfall ohne Muster haelt dieselben Wortgrenzen")
_mm = dlp.MUSTER_MAX_ZEICHEN
dlp.MUSTER_MAX_ZEICHEN = 0
dlp._zuruecksetzen_fuer_test()
try:
    dlp.bekannt("freundlichen", "carla")
    pruefe(dlp._erkenner("carla").m_eigen is False, "Positivkontrolle: kein Muster gebaut (Rueckfall aktiv)")
    pruefe(dlp.schwaerzen("Mit freundlichen Gruessen", betrachter="carla")[1] == 1, "freistehend trifft")
    pruefe(dlp.schwaerzen("ein unfreundlichen Ton, freundlichenX, freundlichen_x", betrachter="carla")[1] == 1,
           "im Wort nicht, am Unterstrich schon")
finally:
    dlp.MUSTER_MAX_ZEICHEN = _mm
    dlp._zuruecksetzen_fuer_test()

print("[B8d] Laufzeit: unabhaengig von der Zahl hinterlegter Werte, linear in der Groesse")


def _b8_dauer(n_zeilen, mit_treffer=True, wdh=3):
    daten = [{"t": "Vorgang %d erledigt" % i, "k": "Kunde %d" % (i * 7)} for i in range(n_zeilen)]
    if mit_treffer:
        daten[n_zeilen // 2]["k"] = "Wert wert00000007geheim"
    roh = _json.dumps(daten).encode()
    best = None
    for _w in range(wdh):
        t0 = _time.process_time()
        r = dlp.antwort(roh, "/api/x", betrachter=dlp.ALLE)
        d = _time.process_time() - t0
        best = d if best is None else min(best, d)
    return best, r


dlp._zuruecksetzen_fuer_test()
_t0, _ = _b8_dauer(4000)
for _i in range(2000):
    dlp.bekannt("wert%08dgeheim" % _i, "u%d" % (_i % 40) if _i % 2 else None)
_t2000, _r8 = _b8_dauer(4000)
pruefe(_r8 is not None and b"wert00000007geheim" not in _r8, "Positivkontrolle: Wert unter 2000 gefunden")
# Positivkontrolle der Messung: der Rueckfall sucht je Wert und MUSS hier langsamer sein
dlp.MUSTER_MAX_ZEICHEN = 0
dlp._erk_cache.clear()
dlp._muster_cache.clear()
_tein, _ = _b8_dauer(4000, wdh=1)
dlp.MUSTER_MAX_ZEICHEN = _mm
dlp._erk_cache.clear()
dlp._muster_cache.clear()
print("     0 Werte %.3f s, 2000 Werte %.3f s, Suche je Wert %.3f s" % (_t0, _t2000, _tein))
# Nur wenn der Baum ueberhaupt durchsucht wurde (Positivkontrolle oben) ist die Zeit
# eine Messung – sonst ist das ein Produktbefund (FAIL oben), kein blinder Pruefstand
if _r8 is not None and b"wert00000007geheim" not in _r8:
    if _tein < 3 * _t0:
        abbruch("Messung sieht keinen Aufwand je Wert (Rueckfall %.3f s gegen %.3f s) – Pruefstand blind"
                % (_tein, _t0))
    pruefe(_t2000 < 2.0 * _t0 + 0.02,
           "2000 hinterlegte Werte kosten weniger als das Doppelte (%.3f / %.3f s)" % (_t2000, _t0))
    _t4, _ = _b8_dauer(16000)
    pruefe(_t4 < 8 * _t2000 + 0.05, "vierfache Groesse: hoechstens achtfache Zeit (%.3f / %.3f s)" % (_t4, _t2000))
pruefe(dlp.ANTWORT_MAX <= 256 * 1024, "Schwelle fuer Arbeit im Event-Loop hoechstens 256 KB (%d)" % dlp.ANTWORT_MAX)
_mw8 = [n for n in ast.walk(_main_baum) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_dlp_antworten"]
_vgl = [c for f in _mw8 for c in ast.walk(f) if isinstance(c, ast.If) and isinstance(c.test, ast.Compare)
        and any(isinstance(x, ast.Attribute) and x.attr == "ANTWORT_MAX" for x in ast.walk(c.test))
        and any(isinstance(x, ast.Attribute) and x.attr == "to_thread" for s in c.body for x in ast.walk(s))]
pruefe(bool(_vgl), "Middleware schickt Antworten ueber ANTWORT_MAX in den Thread (Schwelle wirkt dort)")
dlp._zuruecksetzen_fuer_test()

# ── Befund 9: rein numerische Kennwoerter hinter einem Praefix ────────────────
print("[B9] Zahl als Kennwort hinter einem Bezeichner")
dlp._zuruecksetzen_fuer_test()
for roh, geheim in (("db_password=84736251", "84736251"), ("MYSQL_PWD=20261218", "20261218"),
                    ("user_pass = 99887766", "99887766"), ("sim_pin: 4711", "4711"),
                    ("APP_SECRET='31415926'", "31415926"), ("ldap_kennwort: 55443322", "55443322"),
                    # bewusst fail-closed: "pass" ist auch hinter "timeout_" ein Stichwort
                    ("timeout_pass = 300", "300")):
    t, n = dlp.schwaerzen(roh, betrachter="")
    pruefe(n == 1 and geheim not in t, "geschwaerzt: %r -> %r" % (roh, t))
# Mengenangaben: "token" in einem Bezeichner mit reiner Zahl bleibt
for roh in ("max_token = 4000", "input_token: 512", "MAX_TOKEN=4000", "context_token = '8192'",
            "max_tokens = 4000", "port = 8080", "timeout_pass = 30"):
    pruefe(dlp.schwaerzen(roh, betrachter="")[1] == 0, "bleibt stehen: %r" % roh)
pruefe(dlp.schwaerzen("max_token = abc4000X", betrachter="")[1] == 1,
       "hinter max_token zaehlt nur die reine Zahl als Menge")

# ── Befund 13: Server-Geheimnis im Echo an einen Benutzer ─────────────────────
print("[B13] Treffer eines Server-Geheimnisses wird vermerkt (gedrosselt, nie der Wert)")
import hashlib as _hl  # noqa: E402
_sg_aufrufe = []
_sg = types.ModuleType("backend.security_guard")
_sg.record_violation = lambda user, channel, kind, **kw: _sg_aufrufe.append((user, channel, kind, kw)) or {}
_wr = types.ModuleType("backend.wissen_rechte")
_wr.eingerichtet = lambda: True
_wr.ist_admin = lambda u: u == "chef"
_alt_mods = {k: sys.modules.get(k) for k in ("backend.security_guard", "backend.wissen_rechte")}
sys.modules["backend.security_guard"] = _sg
sys.modules["backend.wissen_rechte"] = _wr
_uhr = [1000.0]
_dlp_time = dlp.time
dlp.time = types.SimpleNamespace(time=_time.time, monotonic=lambda: _uhr[0])
SERVER_W = "AdBind#Geheim77"


def _orakel_ereignisse():
    return [kw for art, kw in gemeldet if art == "dlp_server_geheimnis_echo"]


try:
    dlp._zuruecksetzen_fuer_test()
    gemeldet.clear()
    _echo = " ".join(["kand%03dx" % i for i in range(50)] + [SERVER_W])
    t, n = dlp.schwaerzen(_echo, betrachter="bert")
    _e = _orakel_ereignisse()
    pruefe(n == 1 and SERVER_W not in t, "Positivkontrolle: Server-Geheimnis bleibt geschwaerzt")
    pruefe(len(_e) == 1 and _e[0].get("benutzer") == "bert" and _e[0].get("anzahl") == 1
           and _e[0].get("geheimnis_art") == "server" and _e[0].get("admin") is False,
           "Ereignis nennt Betrachter, Anzahl, Art, Admin-Merkmal (%r)" % _e)
    _kette = repr(gemeldet) + repr(_sg_aufrufe)
    pruefe(SERVER_W not in _kette and _hl.sha256(SERVER_W.encode()).hexdigest()[:12] not in _kette
           and _hl.md5(SERVER_W.encode()).hexdigest()[:12] not in _kette, "weder Wert noch Hash im Protokoll")
    dlp.schwaerzen(_echo, betrachter="bert")
    pruefe(len(_orakel_ereignisse()) == 1 and not _sg_aufrufe, "zweite Ausgabe im Fenster: gedrosselt, kein Verstoss")
    dlp.antwort(_json.dumps({"echo": _echo}).encode(), "/api/echo", betrachter="bert")
    _e = _orakel_ereignisse()
    pruefe(len(_e) == 2 and _e[-1].get("ergebnis") == "haeufung" and _e[-1].get("kanal") == "http:/api/echo",
           "dritte Ausgabe (HTTP): Haeufung vermerkt, Kanal genannt (%r)" % _e[-1:])
    pruefe(len(_sg_aufrufe) == 1 and _sg_aufrufe[0][0] == "bert"
           and _sg_aufrufe[0][3].get("escalate") is False,
           "Haeufung: WEICHER Verstoss (escalate=False, keine Sperre) (%r)" % _sg_aufrufe)
    for _ in range(3):
        dlp.schwaerzen(_echo, betrachter="bert")
    pruefe(len(_orakel_ereignisse()) == 2 and len(_sg_aufrufe) == 1, "weitere Ausgaben im Fenster: nichts Neues")
    _uhr[0] += dlp.ORAKEL_FENSTER_S + 1
    dlp.schwaerzen(_echo, betrachter="bert")
    _e = _orakel_ereignisse()
    pruefe(len(_e) == 3 and _e[-1].get("unterdrueckt") == 5,
           "nach dem Fenster: neue Meldung mit Zaehler der unterdrueckten (%r)" % _e[-1:])
    # Ein Baum mit dem Wert in fuenf Zeichenketten ist EINE Ausgabe
    gemeldet.clear()
    dlp.baum({"a": [SERVER_W + " x"] * 3 + ["y " + SERVER_W, SERVER_W + " z"]}, betrachter="dora")
    _e = _orakel_ereignisse()
    pruefe(len(_e) == 1 and _e[0].get("ausgaben_im_fenster") == 1 and _e[0].get("anzahl") >= 2,
           "ein Baum = eine Ausgabe (%r)" % _e)
    gemeldet.clear()
    _sg_aufrufe.clear()
    for _ in range(4):
        dlp.schwaerzen(_echo, betrachter=dlp.ALLE)
    dlp.bekannt("sonnenblume42", "anna")
    for _ in range(4):
        dlp.schwaerzen("Wert sonnenblume42", betrachter="anna")
    pruefe(not _orakel_ereignisse() and not _sg_aufrufe,
           "ALLE (kein Benutzer sieht zurueck) und eigene Werte: kein Ereignis")
    for _ in range(3):
        dlp.schwaerzen(_echo, betrachter="chef")
    _e = _orakel_ereignisse()
    pruefe(bool(_e) and all(x.get("admin") is True for x in _e) and not _sg_aufrufe,
           "Administrator: sichtbar gekennzeichnet, kein Verstoss (%r)" % _e)
    gemeldet.clear()
    pruefe(dlp.enthaelt(_echo, betrachter="") and _orakel_ereignisse()
           and _orakel_ereignisse()[0].get("benutzer") == "(nicht angemeldet)",
           "auch ohne Anmeldung (Ausgangspruefung enthaelt) wird vermerkt")
    # Ohne eingerichtete Admin-Pruefung: Merkmal None, Meldung trotzdem
    _wr.eingerichtet = lambda: False
    gemeldet.clear()
    dlp.schwaerzen(_echo, betrachter="emil")
    pruefe([x.get("admin") for x in _orakel_ereignisse()] == [None],
           "Admin-Merkmal nicht feststellbar: None, Meldung trotzdem")
finally:
    dlp.time = _dlp_time
    for _k, _v in _alt_mods.items():
        if _v is None:
            sys.modules.pop(_k, None)
        else:
            sys.modules[_k] = _v
    dlp._zuruecksetzen_fuer_test()
_dlp_baum = ast.parse(Path(dlp.__file__).read_text(encoding="utf-8"))
_imp = {a.name for n in ast.walk(_dlp_baum) if isinstance(n, ast.Import) for a in n.names} | \
    {(n.module or "") + "." + a.name for n in ast.walk(_dlp_baum) if isinstance(n, ast.ImportFrom) for a in n.names}
pruefe(not any(x.endswith(("main", "security_guard", "wissen_rechte")) for x in _imp),
       "dlp importiert weder main noch security_guard/wissen_rechte (nur aus sys.modules)")

print("ERGEBNIS: %d OK, %d FAIL" % (OK, FAIL))
sys.exit(1 if FAIL else 0)
