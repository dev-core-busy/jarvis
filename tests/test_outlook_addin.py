#!/usr/bin/env python3
"""Waechter fuer das Outlook-Add-in (Manifest, Endpunkte, Aufgabenfenster).

Laeuft OHNE fastapi: die Endpunkte werden per Quelltext geprueft. ``backend.config``
wird ausdruecklich NICHT importiert – der echte Import migriert Profile und
schriebe die Live-``settings.json`` zurueck. Der Test bricht mit **Exit 2** ab,
wenn das echte Modul doch geladen ist: "konnte nicht laufen" muss von
"bestanden" unterscheidbar bleiben.

Nicht abgedeckt und bewusst nicht nachgebaut: die Gueltigkeit gegen die
XML-Schemata von Microsoft. Die wurde mit dem offiziellen Werkzeug geprueft
(``npx office-addin-manifest validate``, Ergebnis "The manifest is valid.");
ein nachgebauter Schema-Test waere eine zweite Meinung, die beim naechsten
Schema-Update falsch liegt. Was hier geprueft wird, ist das, was WIR
kaputtmachen koennen: Reihenfolge, URLs, Maskierung, Rechte.
"""

import ast
import os
import re
import sys
import types
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# ── Sandkasten: config-Stub VOR jedem Import aus backend ────────────────────
_stub = types.ModuleType("backend.config")


class _Cfg:
    def __init__(self):
        self.marke = ""

    def get_setting(self, key, vorgabe=None):
        return vorgabe

    def get_skill_states(self):
        if not self.marke:
            return {}
        return {"branding": {"enabled": True, "config": {"assistant_name": self.marke}}}


_stub.config = _Cfg()
sys.modules["backend.config"] = _stub

from backend import addin  # noqa: E402

if getattr(sys.modules.get("backend.config"), "__file__", None):
    print("ABBRUCH: das ECHTE backend.config wurde geladen – der Test wuerde die "
          "Live-settings.json zurueckschreiben.", file=sys.stderr)
    sys.exit(2)

MAIN = (ROOT / "backend" / "main.py").read_text(encoding="utf-8")
RUNNER = (ROOT / "backend" / "mail_runner.py").read_text(encoding="utf-8")
TASKPANE = (ROOT / "frontend" / "addin" / "taskpane.html").read_text(encoding="utf-8")
ADDINJS = (ROOT / "frontend" / "addin" / "addin.js").read_text(encoding="utf-8")
I18N = (ROOT / "frontend" / "js" / "i18n.js").read_text(encoding="utf-8")

BASIS = "https://jarvis.example.local"
_ok = _fail = 0


def pruefe(bedingung, text):
    global _ok, _fail
    if bedingung:
        _ok += 1
    else:
        _fail += 1
        print("  FAIL: %s" % text)


def abschnitt(titel):
    print("\n── %s" % titel)


# ═══ 1. Manifest: Aufbau ════════════════════════════════════════════════════
abschnitt("1. Manifest – Aufbau und Schema-Reihenfolge")
xml_text = addin.manifest(BASIS)
root = ET.fromstring(xml_text)          # wirft, wenn nicht wohlgeformt
pruefe(root.tag.endswith("OfficeApp"), "Wurzelelement ist OfficeApp")
pruefe(root.get("{http://www.w3.org/2001/XMLSchema-instance}type") == "MailApp",
       "xsi:type=MailApp")

# Die Reihenfolge ist Schema-Vorgabe. Ein vertauschtes Element laesst Exchange
# das Manifest mit einer generischen Meldung ablehnen, die nicht sagt, welche.
ERWARTET = ["Id", "Version", "ProviderName", "DefaultLocale", "DisplayName",
            "Description", "IconUrl", "HighResolutionIconUrl", "SupportUrl",
            "AppDomains", "Hosts", "Requirements", "FormSettings", "Permissions",
            "Rule", "DisableEntityHighlighting", "VersionOverrides"]
ist = [k.tag.split("}")[-1] for k in root]
pruefe(ist == ERWARTET, "Element-Reihenfolge entspricht dem Schema: %s" % ist)

# Seit 2026-12-03: ReadWriteItem (das Verfassen-Fenster fuegt einen Entwurf in
# die OFFENE Nachricht ein); ReadWriteMailbox NUR mit dem Schalter des
# Administrators (Add-in liest das Postfach selbst). Vorgabe ist der Schalter aus.
pruefe(root.find("{*}Permissions").text == "ReadWriteItem",
       "Permissions ist ReadWriteItem, solange der Administrator das Lesen des Postfachs nicht freigibt")
_formen = [f.get("{http://www.w3.org/2001/XMLSchema-instance}type") for f in root.find("{*}FormSettings")]
pruefe(_formen == ["ItemRead", "ItemEdit"], "FormSettings: Lesen UND Verfassen (%r)" % _formen)
_regeln = sorted(r.get("FormType") or "" for r in root.find("{*}Rule"))
pruefe(_regeln == ["Edit", "Read"], "Rule aktiviert das Add-in beim Lesen und Verfassen (%r)" % _regeln)
pruefe('xsi:type="MessageComposeCommandSurface"' in xml_text,
       "Menueband-Knopf auch im Verfassen-Fenster")
pruefe(root.find("{*}Version").text == addin.ADDIN_VERSION,
       "ohne Schalter traegt das Manifest ADDIN_VERSION")
# Mit Schalter: anderes Recht UND hoehere Version (sonst zeigt das Fenster kein Band)
_cfg_vorher = _stub.config.get_skill_states
_stub.config.get_skill_states = lambda: {
    "branding": {"enabled": True, "config": {"assistant_name": _stub.config.marke}},
    "email": {"enabled": True, "config": {"addin_client_ews": True}}}
try:
    _root_b = ET.fromstring(addin.manifest("https://jarvis.example.org").encode("utf-8"))
    pruefe(_root_b.find("{*}Permissions").text == "ReadWriteMailbox",
           "mit Schalter: Permissions ReadWriteMailbox")
    pruefe(_root_b.find("{*}Version").text == addin.ADDIN_VERSION_POSTFACH
           and addin.manifest_version() == addin.ADDIN_VERSION_POSTFACH,
           "mit Schalter: eigene Manifest-Version")
    _num = lambda v: [int(x) for x in v.split(".")]
    pruefe(_num(addin.ADDIN_VERSION_POSTFACH) > _num(addin.ADDIN_VERSION),
           "die Fassung mit Leserecht hat die HOEHERE Nummer")
    pruefe("mv=%s" % addin.ADDIN_VERSION_POSTFACH in addin.manifest("https://jarvis.example.org"),
           "mit Schalter: die Taskpane-URL traegt die neue Version")
finally:
    _stub.config.get_skill_states = _cfg_vorher
pruefe(addin.berechtigung() == "ReadWriteItem", "nach dem Zuruecksetzen wieder ReadWriteItem")
pruefe(root.find("{*}Requirements/{*}Sets/{*}Set").get("MinVersion") == addin.MAILBOX_MIN,
       "Mailbox-MinVersion aus der Konstante")
pruefe(addin.MAILBOX_MIN in ("1.1", "1.2", "1.3"),
       "MinVersion bleibt <= 1.3 – hoeher waere auf einem Exchange im Haus "
       "nicht installierbar")
pruefe(root.find("{*}Version").text == addin.ADDIN_VERSION, "Version aus der Konstante")
pruefe(re.match(r"^\d+\.\d+\.\d+\.\d+$", addin.ADDIN_VERSION or ""),
       "Version hat die vierteilige Form, die Outlook erwartet")

# ═══ 2. Manifest: URLs ══════════════════════════════════════════════════════
abschnitt("2. Manifest – URLs")
urls = re.findall(r'DefaultValue="(https?://[^"]+)"', xml_text)
urls += [e.text for e in root.iter() if e.tag.endswith("AppDomain")]
pruefe(len(urls) >= 8, "mindestens 8 URLs im Manifest (%d)" % len(urls))
pruefe(all(u.startswith("https://") for u in urls),
       "ALLE URLs sind https – Office laedt nichts ueber http")
pruefe(all(u.startswith(BASIS) for u in urls),
       "ALLE URLs zeigen auf die uebergebene Basis (kein fremder Host)")
pruefe("%s/addin/taskpane.html" % BASIS in xml_text, "SourceLocation zeigt aufs Fenster")
# Die Symbole kommen ueber den EIGENEN Endpunkt, nicht aus /static: nur der
# kann das Branding-Logo einsetzen (Vorgabe 2026-08-17). Zeigte das Manifest
# weiter auf /static, traege der Knopf im Menueband die Marke im Text und das
# Jarvis-Zeichen daneben.
pruefe("/addin/icon-16.png" in xml_text and "/addin/icon-80.png" in xml_text,
       "Menueband-Symbole in 16/32/80 vorhanden")
pruefe("/static/addin/icon-" not in xml_text,
       "kein Symbol mehr direkt aus /static (sonst am Branding vorbei)")
for grosse in (16, 32, 64, 80, 128):
    pruefe((ROOT / "frontend" / "addin" / ("icon-%d.png" % grosse)).exists(),
           "Symboldatei icon-%d.png liegt im Repo" % grosse)

# ═══ 3. Manifest: Maskierung (Branding ist Fremdeingabe) ════════════════════
abschnitt("3. Manifest – Maskierung")
_stub.config.marke = 'Nex"us & <b>Co</b>'
boese = addin.manifest(BASIS)
r2 = ET.fromstring(boese)               # muss trotzdem wohlgeformt sein
pruefe(r2.find("{*}DisplayName").get("DefaultValue").startswith('Nex"us & <b>'),
       "Sonderzeichen kommen beim Parser unveraendert an (also korrekt maskiert)")
pruefe("<b>Co</b>" not in boese, "kein rohes Markup im XML")
pruefe("&quot;" in boese, "Anfuehrungszeichen wird maskiert – escape() allein tut das NICHT")
pruefe(addin.x('a"b<c&d') == "a&quot;b&lt;c&amp;d", "x() maskiert alle vier Zeichen")
_stub.config.marke = ""

# XML verbietet "--" INNERHALB eines Kommentars, und dafuer gibt es keine
# Entity. Eine Umlaut-Domaene ist im Punycode genau so geschrieben
# (xn--mller-kva): ohne Entschaerfung waere das Manifest unlesbar, und Exchange
# meldete nur "Das Manifest ist ungueltig".
for _host in ("https://xn--mller-kva.example", "https://a--b.local"):
    try:
        _r = ET.fromstring(addin.manifest(_host))
        _urls = [e.get("DefaultValue") for e in _r.iter()
                 if (e.get("DefaultValue") or "").startswith("http")]
        pruefe(bool(_urls) and all(u.startswith(_host) for u in _urls),
               "Doppel-Bindestrich im Host: XML gueltig UND Adresse unveraendert (%s)"
               % _host)
    except Exception as _e:  # noqa: BLE001
        pruefe(False, "Doppel-Bindestrich im Host bricht das Manifest: %s (%s)"
               % (_host, _e))

# ═══ 4. Kennung und Basis-URL ═══════════════════════════════════════════════
abschnitt("4. Kennung und Basis-URL")
pruefe(addin.addin_id(BASIS) == addin.addin_id(BASIS),
       "Kennung ist stabil – sonst gilt jede Aktualisierung als neues Add-in")
pruefe(addin.addin_id("https://a.local") != addin.addin_id("https://b.local"),
       "zwei Instanzen am selben Exchange kollidieren nicht")
pruefe(addin.addin_id(BASIS) == addin.addin_id(BASIS.upper()),
       "Gross/Kleinschreibung der Basis aendert die Kennung nicht")
try:
    uuid.UUID(addin.addin_id(BASIS))
    pruefe(True, "Kennung ist eine gueltige UUID")
except ValueError:
    pruefe(False, "Kennung ist eine gueltige UUID")


class _Req:
    def __init__(self, b):
        self.base_url = b


os.environ.pop("JARVIS_ADDIN_BASE", None)
pruefe(addin.basis_url(_Req("http://x.local/")) == "https://x.local",
       "http wird zu https erzwungen")
pruefe(addin.basis_url(_Req("https://x.local/")) == "https://x.local",
       "abschliessender Schraegstrich faellt weg")
pruefe(addin.basis_url(None) == "", "ohne Anfrage und ohne Einstellung: leer")
os.environ["JARVIS_ADDIN_BASE"] = "jarvis.intern"
pruefe(addin.basis_url(_Req("https://falsch.local/")) == "https://jarvis.intern",
       "die Einstellung hat Vorrang vor dem Host-Kopf (Rueckwaertsproxy)")
os.environ.pop("JARVIS_ADDIN_BASE")

# Ein Manifest mit "localhost" laesst sich klaglos installieren und das
# Aufgabenfenster bleibt danach leer – ein Fehler, den niemand mit dem Abruf in
# Verbindung bringt. Deshalb fail-closed.
for lokal in ("https://localhost", "https://127.0.0.1:443", "http://LOCALHOST/",
              "https://[::1]", "https://0.0.0.0"):
    pruefe(addin.ist_lokale_basis(lokal), "als lokal erkannt: %s" % lokal)
for echt in ("https://jarvis.firma.intern", "https://192.168.10.5",
             "https://mail.example.com:8443", "https://localhost.firma.de"):
    pruefe(not addin.ist_lokale_basis(echt), "NICHT als lokal erkannt: %s" % echt)

# ═══ 5. Endpunkte ═══════════════════════════════════════════════════════════
abschnitt("5. Endpunkte in main.py")
pruefe('@app.get("/addin/manifest.xml")' in MAIN, "Manifest-Route registriert")
_mf = MAIN.split('@app.get("/addin/manifest.xml")', 1)[1].split("@app.", 1)[0]
pruefe("ist_lokale_basis(basis)" in _mf and "status_code=400" in _mf,
       "ein ueber localhost abgerufenes Manifest wird verweigert, nicht ausgeliefert")
pruefe("JARVIS_ADDIN_BASE" in _mf,
       "die Meldung nennt den Ausweg (JARVIS_ADDIN_BASE)")
pruefe('@app.get("/addin/taskpane.html"' in MAIN, "Aufgabenfenster-Route registriert")

for route, name in (("/addin/manifest.xml", "Manifest"), ("/addin/taskpane.html", "Fenster")):
    block = MAIN.split('@app.get("%s"' % route, 1)[1].split("@app.", 1)[0]
    kopf = block.split("\n\n", 1)[0]
    pruefe("Depends(" not in kopf.split(":")[0] or "Depends" not in kopf.split("):")[0],
           "%s haengt bewusst an keiner Anmeldung (Sideload holt es ohne Sitzung)" % name)

blk = MAIN.split('@app.post("/api/email/rules/{regel_id}/run_message")', 1)
pruefe(len(blk) == 2, "Endpunkt run_message registriert")
rm = blk[1].split("@app.", 1)[0]
pruefe("Depends(require_email_access)" in rm,
       "run_message haengt an require_email_access")
pruefe('r.get("owner") != mail_rules.norm_user(user)' in rm,
       "run_message prueft den Besitzer der Regel")
pruefe("status_code=404" in rm and "Regel nicht gefunden" in rm,
       "fremde Regel -> 404, kein Existenz-Orakel")
pruefe('body or {}).get("msg_id")' in rm, "msg_id kommt aus dem Rumpf")
pruefe(not re.search(r'\(body or \{\}\)\.get\("(user|owner|postfach|adresse|konto)"', rm),
       "KEIN Postfach/Benutzer aus dem Rumpf – sonst waere es der Weg in ein "
       "fremdes Postfach")
pruefe("_email_skill_hinweis()" in rm, "abgeschalteter Skill wird abgefangen")

# ═══ 6. mail_runner: eine Buchhaltung, nicht zwei ═══════════════════════════
abschnitt("6. mail_runner – gemeinsame Verarbeitung")
pruefe(RUNNER.count("async def _verarbeite_eine(") == 1,
       "_verarbeite_eine existiert genau einmal")
pruefe(RUNNER.count("async def nachricht_lauf(") == 1,
       "nachricht_lauf existiert genau einmal")
lauf = RUNNER.split("async def regel_lauf(", 1)[1].split("\nasync def _verarbeite_eine", 1)[0]
pruefe("await _verarbeite_eine(" in lauf,
       "regel_lauf benutzt die gemeinsame Verarbeitung")
# Geprueft wird die SCHLEIFE, nicht die ganze Funktion: ein Protokolleintrag im
# Fehlerpfad davor (Postfach nicht erreichbar) ist ein anderer Fall und
# ausdruecklich erwuenscht.
# Am Syntaxbaum gemessen (seit 2026-12-23): "Stoppen" beendet jetzt den ganzen
# Durchgang, die Schleife traegt dafuer eine Abfrage. Gemeint war nie ihre
# Schreibweise oder Zeilenzahl, sondern: KEINE zweite Buchhaltung darin.
_rl = [k for k in ast.parse(RUNNER).body
       if isinstance(k, ast.AsyncFunctionDef) and k.name == "regel_lauf"]
_schleifen = [k for f in _rl for k in ast.walk(f) if isinstance(k, (ast.For, ast.AsyncFor))
              and any(isinstance(x, ast.Name) and x.id == "nachrichten" for x in ast.walk(k.iter))]
pruefe(len(_schleifen) == 1, "genau eine Schleife ueber die Nachrichten (%d)" % len(_schleifen))
_rufe = [k.func.attr if isinstance(k.func, ast.Attribute) else getattr(k.func, "id", "?")
         for s_ in _schleifen for b in s_.body for k in ast.walk(b) if isinstance(k, ast.Call)]
for stelle in ("merke_verarbeitet", "merke_fehlversuch", "_lesestatus_wahren",
               "protokoll_schreiben", "ergebnis_merken"):
    pruefe(stelle not in _rufe,
           "%s steht NICHT mehr doppelt in der Schleife (Drift-Gefahr)" % stelle)
    pruefe(RUNNER.count(stelle + "(") >= 1, "%s ist weiterhin vorhanden" % stelle)
pruefe(_rufe.count("_verarbeite_eine") == 1 and not set(_rufe) - {"_verarbeite_eine", "update", "len"},
       "die Schleife ruft nur die gemeinsame Verarbeitung (und meldet einen Stopp): %s" % _rufe)

nl = RUNNER.split("async def nachricht_lauf(", 1)[1].split("\nasync def ", 1)[0]
pruefe("mail_accounts.konto_fuer, owner" in nl,
       "nachricht_lauf laedt das Postfach des BESITZERS")
pruefe("client.lesen" in nl, "nachricht_lauf liest genau die benannte Nachricht")
pruefe("await _verarbeite_eine(" in nl, "nachricht_lauf teilt die Buchhaltung")
pruefe('if not owner' in nl, "Regel ohne Besitzer laeuft nicht (fail-closed)")
pruefe("client.schliessen()" in nl, "Verbindung wird in jedem Fall geschlossen")

ve = RUNNER.split("async def _verarbeite_eine(", 1)[1].split("\nasync def ", 1)[0]
pruefe("_lesestatus_wahren" in ve and "if not testlauf:" in ve,
       "Lesestatus wird AUSNAHMSLOS gewahrt, der Vermerk nur ausserhalb des Testlaufs")
pruefe(ve.index("if not testlauf:") < ve.index("await _lesestatus_wahren"),
       "Lesestatus zuletzt – die Antwort kann laengst heraus sein")

# ═══ 7. Aufgabenfenster: i18n vollstaendig ══════════════════════════════════
abschnitt("7. Aufgabenfenster – Sprachen")
de_block = I18N.split("de:", 1)[1].split("\n    en:", 1)[0] if "\n    en:" in I18N else I18N
en_block = I18N.split("\n    en:", 1)[1] if "\n    en:" in I18N else ""


def hat_key(block, key):
    return ("'%s'" % key) in block


benutzt = set(re.findall(r"T\('([a-z_]+\.[a-z0-9_]+)'", ADDINJS))
benutzt |= set(re.findall(r'data-i18n(?:-title|-placeholder)?="([a-z_]+\.[a-z0-9_]+)"', TASKPANE))
pruefe(len(benutzt) >= 30, "mindestens 30 Sprachschluessel im Fenster (%d)" % len(benutzt))
fehlt_de = sorted(k for k in benutzt if not hat_key(de_block, k))
fehlt_en = sorted(k for k in benutzt if not hat_key(en_block, k))
pruefe(not fehlt_de, "alle Schluessel auf Deutsch vorhanden – fehlt: %s" % fehlt_de)
pruefe(not fehlt_en, "alle Schluessel auf Englisch vorhanden – fehlt: %s" % fehlt_en)
addin_keys = sorted(k for k in benutzt if k.startswith("addin."))
pruefe(len(addin_keys) >= 15, "eigene addin.*-Schluessel angelegt (%d)" % len(addin_keys))

# ═══ 8. Aufgabenfenster: Gestaltung und Verhalten ═══════════════════════════
abschnitt("8. Aufgabenfenster – Gestaltung und Verhalten")
# Harte Farben brechen Branding und Hell-Modus. Erlaubt ist #fff auf dem
# Verlauf-Knopf (wie in /email) – geprueft wird auf alles ANDERE.
# HTML-ENTITIES AUSNEHMEN: `&#9432;` (das ⓘ-Zeichen) sah fuer den rohen Regex
# aus wie die Hexfarbe #9432. Ein Waechter, der Text ohne Kontext durchsucht,
# findet Dinge, die keine sind – hier gemessen am eigenen Fehlalarm.
_ohne_entities = re.sub(r"&#\d+;", "", TASKPANE)
farben = [f for f in re.findall(r"#[0-9a-fA-F]{3,6}\b", _ohne_entities)
          if f.lower() not in ("#fff", "#ffffff")]
pruefe(not farben, "keine harten Farben ausser #fff – gefunden: %s" % farben)
pruefe("var(--text-primary)" in TASKPANE and "var(--border)" in TASKPANE,
       "Farben kommen aus den Theme-Variablen")
pruefe("theme.css" in TASKPANE, "theme.css ist eingebunden")
# Seit BSI H4 (CSP, kein Inline-Skript) setzt theme_frueh.js den Modus – synchron
# DIREKT nach <body>, also weiterhin vor dem ersten Zeichnen. Der Waechter
# suchte das alte Inline-Skript ("jarvis_theme" in der Seite) und war seitdem
# rot (2026-10-25). Geprueft wird jetzt die Stellung UND der Inhalt der Datei.
_tf = (ROOT / "frontend" / "js" / "theme_frueh.js").read_text(encoding="utf-8")
_nach_body = re.search(r"<body[^>]*>\s*<script src=\"/static/js/theme_frueh\.js\?v=\d+\"></script>",
                       TASKPANE)
pruefe(_nach_body is not None and "jarvis_theme" in _tf,
       "Hell-Modus wird vor dem ersten Zeichnen gesetzt")

# Emoji werden je nach System farbig gerendert und folgen keinem Theme.
emoji = re.findall(r"[\U0001F300-\U0001FAFF☀-⛿]", TASKPANE + ADDINJS)
pruefe(not emoji, "keine farbig voreingestellten Emoji als Symbole: %s" % emoji)

pruefe("appsforoffice.microsoft.com/lib/1/hosted/office.js" in TASKPANE,
       "office.js wird von Microsoft eingebunden (Vorgabe)")
# `async`, NICHT `defer`: ein defer-Skript verzoegert `DOMContentLoaded`, und
# `addin.js` startet daran. Mit defer blieb das Fenster weiss, solange die
# Anfrage lief – bei einer blockierenden Firewall die volle TCP-Zeitgrenze
# (30–75 s), und die 4-Sekunden-Grenze kam nie zum Zug.
_tag = re.search(r"<script([^>]*)src=\"https://appsforoffice[^\"]*\"", TASKPANE)
pruefe(bool(_tag) and " async" in _tag.group(1),
       "office.js wird mit async geladen: %s" % (_tag and _tag.group(1).strip()))
pruefe(bool(_tag) and " defer" not in _tag.group(1),
       "NICHT mit defer – das wuerde DOMContentLoaded und damit das Fenster blockieren")
pruefe("OFFICE_WARTE_MS" in ADDINJS and "setTimeout" in ADDINJS,
       "Zeitgrenze fuer office.js – ohne Internet bleibt das Fenster nutzbar")
pruefe("setInterval" in ADDINJS and "wennBereit" in ADDINJS,
       "auf spaeter eintreffendes office.js wird gewartet (async laedt nebenlaeufig)")
pruefe("addin.no_office" in ADDINJS, "Ausfall von office.js wird im Klartext gemeldet")

# Ohne Rueckfall im Arbeitsspeicher entsteht eine Anmeldeschleife mit RICHTIGEM
# Kennwort: im iframe von Outlook im Web ist der Speicher fremder Herkunft je
# nach Browsereinstellung gesperrt, `setItem` scheitert still, und `start()`
# faende keinen Token.
pruefe("_tokenRam" in ADDINJS and "return _tokenRam" in ADDINJS,
       "der Token hat einen Rueckfall im Arbeitsspeicher")
pruefe("_speicherGeht" in ADDINJS and "addin.no_storage" in ADDINJS,
       "ein gesperrter Speicher wird dem Benutzer gemeldet, nicht verschluckt")

# Der Aussetzer haelt die Regeln an, damit das Domaenenkonto nicht gesperrt
# wird. Wer nur in Outlook arbeitet, saehe sie sonst stillschweigend aufhoeren.
pruefe("_konto.ausgesetzt" in ADDINJS and "mail.paused_head" in ADDINJS,
       "ein ausgesetztes Postfach wird im Fenster erklaert")
pruefe("ausgesetzt_grund" in ADDINJS, "der Grund wird mitgenannt")

pruefe("if (pw) d.passwort = pw" in ADDINJS,
       "leeres Kennwortfeld heisst UNVERAENDERT – sonst loescht jedes Speichern das Kennwort")
pruefe("passwort_gesetzt" in ADDINJS and "d.passwort =" in ADDINJS,
       "das Kennwort wird nie angezeigt, nur sein Vorhandensein")
pruefe("'/api/logout'" in ADDINJS and "keepalive: true" in ADDINJS,
       "Abmeldesignal mit keepalive vor dem Verwerfen des Tokens")
pruefe(ADDINJS.index("fetch('/api/logout'") < ADDINJS.index("tokenLoeschen();\n            _status"),
       "Abmeldesignal geht VOR dem Verwerfen des Tokens raus")
pruefe("{ enabled: r.enabled === false }" in ADDINJS,
       "der Zeilen-Schalter sendet NUR enabled, nicht den Formularstand")
pruefe("_editHeim" in ADDINJS and "formularHeim()" in ADDINJS,
       "das wandernde Formular wird vor dem Neuaufbau heimgeholt")
pruefe("if (!_editHeim) _editHeim = f.parentNode" in ADDINJS,
       "Heimatplatz nur beim ERSTEN Verschieben merken")
pruefe("formularStand()" in ADDINJS and "formularStandSetzen" in ADDINJS,
       "Sprachwechsel verliert keine Eingaben")
pruefe("status.grenzen" in ADDINJS or "_status && _status.grenzen" in ADDINJS,
       "Grenzen kommen vom Server, nicht aus fest verdrahteten Zahlen")
pruefe("me.permissions && me.permissions.email" in ADDINJS,
       "fehlende Berechtigung fail-closed")
pruefe("imapKonto" in ADDINJS and "addin.imap_only" in ADDINJS,
       "IMAP-Postfach bekommt einen Klartext-Hinweis statt eines toten Knopfes")
pruefe("s.ews" in ADDINJS,
       "der wirksame Kanal beruecksichtigt die Vorgabe des Administrators")
pruefe("item.itemId" in ADDINJS, "die EWS-Kennung der Nachricht wird gelesen")
pruefe("window.confirm" in ADDINJS and "addin.run_confirm" in ADDINJS,
       "die echte Verarbeitung wird bestaetigt – die Aktionen sind echt")

# Fremdtext (Betreff, Absender, Regelname, Protokoll) darf nie roh ins DOM.
# Geprueft wird die KONKATENATION: bei `+ esc(x.betreff` steht `esc(` zwischen
# Plus und Feld, bei `+ x.betreff` nicht. Ein Muster ueber den ganzen
# innerHTML-Ausdruck ist zu grob – es findet auch die korrekt maskierten
# Stellen und meldet sie als Fehler (erste Fassung dieses Tests).
FREMD = r"(?:betreff|von|name|ergebnis|regel|mail_betreff|mail_von|adresse)"
roh = re.findall(r"\+\s*([A-Za-z_]\w*\.%s)\b" % FREMD, ADDINJS)
pruefe(not roh, "kein Fremdtext ohne esc() ins innerHTML: %s" % roh)
# Gegenprobe, damit das Muster nicht aus Versehen nie greift:
pruefe(re.findall(r"\+\s*([A-Za-z_]\w*\.%s)\b" % FREMD,
                  "html = '<b>' + x.betreff + '</b>'") == ["x.betreff"],
       "das Muster erkennt eine ungeschuetzte Stelle wirklich")
pruefe(ADDINJS.count("function esc(") == 1, "esc() existiert genau einmal")

pruefe("?v=" in TASKPANE, "Cache-Buster an den Skripten – WebView2 cacht hartnaeckig")

# ═══ 9. Auffindbarkeit: der Download steht in /email ════════════════════════
abschnitt("9. Auffindbarkeit fuer normale Benutzer")
EMAILHTML = (ROOT / "frontend" / "email.html").read_text(encoding="utf-8")
PORTALJS = (ROOT / "frontend" / "js" / "email_portal.js").read_text(encoding="utf-8")

# Ein Add-in, das nur in der Doku steht, findet niemand. Der Bereich /email
# steht JEDEM E-Mail-berechtigten Benutzer offen – kein Administrator noetig.
pruefe('href="/addin/manifest.xml"' in EMAILHTML,
       "der Manifest-Download ist in /email verlinkt")
pruefe("em-addin-help" in EMAILHTML and "em-addin-steps" in EMAILHTML,
       "eine Anleitung steht daneben")
# Vorgabe 2026-08-17: der Abschnitt steht an vierter und letzter Stelle –
# Postfach, Regeln und Protokoll sind die taegliche Arbeit, die Installation
# des Add-ins ist ein einmaliger Schritt.
pruefe(EMAILHTML.index('data-klapp="addin"') > EMAILHTML.index('data-klapp="log"'),
       "der Abschnitt steht an vierter Stelle (nach dem Protokoll)")
pruefe("require_local_auth" not in MAIN.split('@app.get("/addin/manifest.xml")', 1)[1]
       .split("@app.", 1)[0],
       "der Download verlangt keine Administrator-Rechte")

pruefe("em-addin-help" in PORTALJS and "addin_howto_hide" in PORTALJS,
       "der Umschalter ist verdrahtet und die Beschriftung folgt dem Zustand")

# DER FEHLER, DEN NUR DER DOM-ABZUG ZEIGTE: `binde()` benutzt eine geteilte
# Variable `var b`, die mehrfach zugewiesen wird. Eine Inline-Closure darueber
# sieht beim Klick den ZULETZT zugewiesenen Wert – der Handler beschriftete
# dadurch den Abmelde-Knopf oben rechts. Im Markup ist davon nichts zu sehen.
# ⚠ GESCHNITTEN UEBER DEN NAMEN, nicht bis zum ersten "});".
# Die alte Grenze war eine Textmarke und hielt nur zufaellig: seit der Handler
# ZWEI Knoepfe bedient (Download-Zeile und Pfad-Zeile, 2026-09-08), liegt das
# erste "});" bereits in der `.filter(function (e) { … })`-Zeile - der Schnitt
# war 95 Zeichen lang und die Pruefung damit sinnlos. Auch die Klammerbilanz
# taugt nicht: die Deklaration schliesst ihre Klammern selbst, der Rumpf steht
# in der FOLGENDEN Anweisung. Genommen wird deshalb der Bereich, in dem der
# Variablenname ueberhaupt vorkommt - genau dort muss die Eigenschaft gelten.
def _handler_block(js):
    i = js.find("em-addin-help")
    if i < 0:
        return ""
    start = js.rfind("\n", 0, i) + 1
    # Name der eigenen Variablen aus der Deklarationszeile lesen.
    zeile = js[start:js.find("\n", start)]
    m = re.search(r"var\s+([A-Za-z_$][\w$]*)", zeile)
    if not m:
        return zeile
    name = m.group(1)
    letzte = js.rfind(name)
    ende = js.find(";", letzte)
    return js[start:(ende + 1) if ende > 0 else len(js)]


_h = _handler_block(PORTALJS)
# POSITIVKONTROLLE DES SCHNITTS: er muss den Handler-RUMPF enthalten (nicht nur
# die Deklarationszeile) und nicht die halbe Datei. Ohne sie waere jede Aussage
# darueber trivial.
pruefe(300 < len(_h) < 4000 and "addin_howto" in _h and "classList" in _h,
       "der Handler-Block ist plausibel geschnitten (%d Zeichen)" % len(_h))
pruefe(not re.search(r"\bb\.(textContent|dataset|classList)", _h),
       "der Anleitung-Handler benutzt NICHT die geteilte Variable b")
# GEPRUEFT WIRD DIE EIGENSCHAFT, NICHT DER NAME: die Pruefung hing an der
# Zeichenkette "hilfeKnopf" und meldete einen Fehler, als der Handler auf ZWEI
# Knoepfe umgestellt wurde (`hilfeKnoepfe`, seit 2026-09-08 - Download-Zeile und
# Pfad-Zeile haben je einen). Die Aussage, auf die es ankommt: er benutzt eine
# EIGENE Variable, nicht die mehrfach zugewiesene `b`.
pruefe(re.search(r"\bhilfeKn(opf|oepfe)\b", _h) is not None,
       "er benutzt eine eigene Variable")

# Ein <a> mit Knopf-Klasse ist ohne das hier unterstrichen und sieht aus wie
# ein Textlink im Knopf (im Screenshot gesehen).
pruefe(re.search(r"\.em-btn\s*\{[^}]*text-decoration:\s*none", EMAILHTML, re.S),
       ".em-btn setzt text-decoration: none (der Download ist ein Link)")

addin_i18n = sorted(set(re.findall(r'data-i18n(?:-html)?="(mail\.addin_[a-z0-9_]+)"',
                                   EMAILHTML)))
addin_i18n += ["mail.addin_howto_hide"]     # nur im JS gesetzt
pruefe(len(addin_i18n) >= 9, "mindestens 9 Sprachschluessel im Abschnitt (%d)" % len(addin_i18n))
f_de = [k for k in addin_i18n if not hat_key(de_block, k)]
f_en = [k for k in addin_i18n if not hat_key(en_block, k)]
pruefe(not f_de, "Add-in-Abschnitt vollstaendig auf Deutsch – fehlt: %s" % f_de)
pruefe(not f_en, "Add-in-Abschnitt vollstaendig auf Englisch – fehlt: %s" % f_en)

# Schluessel mit eingebetteter Auszeichnung MUESSEN data-i18n-html benutzen:
# `applyLang()` setzt bei data-i18n den textContent und wuerde <code>/<b>
# ersatzlos entfernen (Lehre vom E-Mail-Reiter, 2026-08-13).
# UMGESTELLT 2026-09-08: die drei Einzel-<li> (mail.addin_s1..s3) sind zwei
# vollstaendigen LISTEN gewichen (mail.addin_steps_dl / _pfad) - der erste
# Schritt hat je nach Bereitstellung zwei Fassungen, und zwei getrennte Listen
# sind der einzige tragfaehige Weg: `applyLang()` setzt `data-i18n-html` bei
# jedem Sprachwechsel neu und wuerde ein per JS getauschtes <li> wortlos
# zurueckdrehen. Die alten Schluessel sind entfernt, nicht bloss ungenutzt -
# ein toter i18n-Schluessel ist eine Pflegelast ohne Gegenwert.
for k in ("mail.addin_steps_dl", "mail.addin_steps_pfad", "mail.addin_pfad_note",
          "mail.addin_note"):
    pruefe('data-i18n="%s"' % k not in EMAILHTML,
           "%s benutzt nicht data-i18n (das wuerde das Markup loeschen)" % k)
    pruefe('data-i18n-html="%s"' % k in EMAILHTML, "%s benutzt data-i18n-html" % k)
# ⚠ GEPRUEFT WIRD DIE ANZAHL GEGEN DAS MARKUP, nicht ein blosses "<li> kommt
# vor". Beides ist eine Drift-Schranke: `applyLang()` ERSETZT den Inhalt der
# Liste durch den i18n-Text - ergaenzt jemand im Markup einen Schritt und
# vergisst den Text, sieht der Benutzer beim ersten Sprachwechsel einen Schritt
# WENIGER, ohne dass etwas auffaellt. Eine feste Zahl waere eine Zeitbombe
# (Register), deshalb ist das Markup der Massstab.
for _id, _key in (("em-addin-steps-dl", "mail.addin_steps_dl"),
                  ("em-addin-steps-pfad", "mail.addin_steps_pfad")):
    _m = re.search(r'id="%s"[^>]*>([\s\S]*?)</ol>' % _id, EMAILHTML)
    pruefe(_m is not None, "%s im Markup gefunden" % _id)
    _soll = _m.group(1).count("<li>") if _m else 0
    pruefe(_soll >= 3, "%s hat mehrere Schritte im Markup (%d)" % (_id, _soll))
    for block, spr in ((de_block, "DE"), (en_block, "EN")):
        w = re.search(r"'%s':\s*'([^']*)'" % re.escape(_key), block)
        pruefe(bool(w), "%s im %s-Block vorhanden" % (_key, spr))
        _txt = w.group(1) if w else ""
        pruefe(_txt.count("<li>") == _soll,
               "%s (%s) hat genauso viele Schritte wie das Markup (%d von %d)"
               % (_key, spr, _txt.count("<li>"), _soll))
        # Die eingebettete Auszeichnung ist der Grund fuer data-i18n-html -
        # ohne sie waere der Schluessel dort falsch aufgehaengt.
        pruefe("<b>" in _txt, "%s (%s) traegt seine Auszeichnung" % (_key, spr))
# Die alten Einzel-Schluessel sind WEG, nicht bloss ungenutzt.
for tot in ("mail.addin_s1", "mail.addin_s2", "mail.addin_s3"):
    pruefe(("'%s':" % tot) not in I18N, "%s ist entfernt (kein toter Schluessel)" % tot)

_note = re.search(r"'mail\.addin_note':\s*'([^']*)'", de_block)
pruefe(bool(_note) and "Exchange" in _note.group(1) and "Zertifikat" in _note.group(1),
       "der Hinweis nennt beides: die Grenze des neuen Outlook und das Zertifikat "
       "(die zwei Faelle, in denen es beim Benutzer nicht laeuft)")

# Cache-Buster: ohne Erhoehung behaelt der Browser die Fassung ohne den Abschnitt.
m_i18n = re.search(r"i18n\.js\?v=(\d+)", EMAILHTML)
m_js = re.search(r"email_portal\.js\?v=(\d+)", EMAILHTML)
pruefe(bool(m_i18n) and int(m_i18n.group(1)) >= 45,
       "i18n.js-Cache-Buster in email.html erhoeht (%s)" % (m_i18n and m_i18n.group(1)))
pruefe(bool(m_js) and int(m_js.group(1)) >= 4,
       "email_portal.js-Cache-Buster erhoeht (%s)" % (m_js and m_js.group(1)))

# ═══ 10. /email: einklappbare Karten ════════════════════════════════════════
abschnitt("10. Einklappbare Karten in /email")
karten = re.findall(r'<div class="em-card" data-klapp="([a-z]+)">', EMAILHTML)
# PFLICHT-Karten namentlich, die Zahl daraus ABGELEITET. Eine feste 4 hat beim
# Umzug der Stile in eine eigene Karte (2026-08-26) angeschlagen, ohne dass
# etwas kaputt war – geprueft werden soll die Eigenschaft "jede Karte ist
# vollstaendig ausgezeichnet", nicht wie viele es gerade gibt.
for _pflicht in ("acct", "styles", "sigs", "rules", "log", "addin"):
    pruefe(_pflicht in karten, "Karte '%s' vorhanden" % _pflicht)
pruefe(len(set(karten)) == len(karten), "keine Karte doppelt: %s" % karten)
pruefe(EMAILHTML.count('class="em-card-head"') == len(karten)
       and EMAILHTML.count('class="em-card-body"') == len(karten),
       "jede der %d Karten hat Kopfzeile und Koerper" % len(karten))
# Im MARKUP zaehlen, nicht im <style>-Block: seit den Feld-Erklaerungen gibt es
# die CSS-Regel `.em-info[aria-expanded="true"]`, und die zaehlte mit.
_markup = re.sub(r"<style>.*?</style>", "", EMAILHTML, flags=re.S)
pruefe(_markup.count('aria-expanded="true"') == len(karten) and 'role="button"' in _markup
       and 'tabindex="0"' in _markup,
       "die Kopfzeile ist als Schalter ausgezeichnet und fokussierbar (%d von %d)"
       % (_markup.count('aria-expanded="true"'), len(karten)))

# REIHENFOLGE: Titel zuerst, Pfeil als zweites Kind. Bei `space-between` schoebe
# die umgekehrte Reihenfolge den Titel an den rechten Rand – genau der Fehler,
# der am 2026-08-13 im Add-in-Fenster auftrat.
for kopf in re.findall(r'<div class="em-card-head"[^>]*>(.*?)</div>', EMAILHTML, re.S):
    pruefe(kopf.index("<h2") < kopf.index("em-caret"),
           "in der Kopfzeile steht der Titel VOR dem Pfeil")

# Seit den Unterkarten in "Vorlagen" (2026-12-15) mit Kindkombinator `>`.
pruefe(re.search(r"\.em-card\.is-zu\s*>\s*\.em-card-body\s*\{[^}]*display:\s*none", EMAILHTML),
       "zugeklappt blendet den Koerper aus")
pruefe("klappInit" in PORTALJS and "jarvis_email_zu" in PORTALJS,
       "die Logik ist verdrahtet und merkt sich den Zustand")
# OHNE die Ausnahme klappt jeder Knopf in einer Kopfzeile die Karte zu.
pruefe("closest('button, input, label, a, select, textarea')" in PORTALJS,
       "Klicks auf Bedienelemente klappen NICHT")
pruefe("'Enter'" in PORTALJS and "keydown" in PORTALJS,
       "mit der Tastatur bedienbar (role=button verlangt das)")
# Gespeichert werden die ZUGEKLAPPTEN: Vorgabe ist damit "alles offen"
# (verhaltensgleich zu vorher), und eine spaeter ergaenzte Karte ist automatisch
# offen statt still versteckt.
_ki = PORTALJS.split("function klappInit", 1)[1].split("\n    function ", 1)[0]
pruefe("zu.indexOf(id) >= 0" in _ki,
       "die gespeicherte Liste enthaelt die ZUGEKLAPPTEN, nicht die offenen")

m_js2 = re.search(r"email_portal\.js\?v=(\d+)", EMAILHTML)
pruefe(bool(m_js2) and int(m_js2.group(1)) >= 5,
       "Cache-Buster erneut erhoeht (%s)" % (m_js2 and m_js2.group(1)))

# ═══ 11. Branding: Marke im Fenster UND am Symbol ══════════════════════════
# GEMELDET 2026-08-17 (mit Screenshot): das Menueband trug korrekt "Fabrikam
# E-Mail", das Aufgabenfenster darunter aber "Jarvis E-Mail" und ein
# Jarvis-Zeichen. Der Name war also nur an EINER von drei Stellen gebrandet.
abschnitt("11. Branding im Fenster und am Symbol")

# ── Aufgabenfenster ──
pruefe("branding.js" in TASKPANE,
       "branding.js ist eingebunden (setzt Farben, Name und Logo)")
pruefe(TASKPANE.count('class="brand-app-name"') == 2,
       "beide Kopfzeilen (Anmeldung + Anwendung) tragen den Branding-Haken")
pruefe(TASKPANE.count('class="ad-logo topbar-avatar"') == 2,
       "beide Marken-Kreise tragen den Avatar-Haken von branding.js")
# Der Selektor muss zu dem passen, den branding.js wirklich bedient – eine
# selbst erfundene Klasse waere ein Haken ins Leere.
BRANDJS = (ROOT / "frontend" / "js" / "branding.js").read_text(encoding="utf-8")
# Auf die DEFINITION prüfen, nicht auf das erste Vorkommen: die Variable wird
# oben schon benutzt (resetBranding), dort steht die Liste nicht.
_avsel = re.search(r"AVATAR_SELECTOR\s*=\s*((?:'[^']*'\s*\+?\s*)+)", BRANDJS)
pruefe(bool(_avsel) and "topbar-avatar" in _avsel.group(1),
       "'topbar-avatar' steht wirklich im AVATAR_SELECTOR von branding.js")
pruefe(".brand-app-name" in BRANDJS,
       "'brand-app-name' wird von branding.js wirklich ersetzt")
pruefe("Jarvis E-Mail" not in TASKPANE,
       "kein fester Produktname mehr als Fenstertitel")
# Der Hinweis wird per textContent gesetzt – branding.js kaeme nicht mehr heran.
# GEPRUEFT WIRD DER OBERFLAECHENTEXT, NICHT DIE DATEI: die Begruendung, warum
# hier kein Produktname stehen darf, nennt den Produktnamen selbst. Dieselbe
# Falle wie beim Prompt-Waechter (2026-08-10) und beim Ordner-Marken-Test
# (2026-08-11) – ein Test, der Kommentare mitliest, schlaegt an der eigenen
# Erklaerung an.
def _ohne_kommentare(js: str) -> str:
    ohne_block = re.sub(r"/\*.*?\*/", "", js, flags=re.S)
    ohne = "\n".join(z for z in ohne_block.splitlines()
                     if not z.lstrip().startswith("//"))
    # `JarvisIcons` ist der Name des globalen Symbol-Moduls (frontend/js/icons.js),
    # also ein BEZEICHNER und kein Oberflaechentext – er erscheint nirgends im
    # Fenster. Geprueft wird, was ein Benutzer LIEST; ohne diese Zeile schlaegt
    # der Waechter am Aufruf `JarvisIcons.trash()` an.
    # Dasselbe fuer JEDEN Modulnamen der Form Jarvis+Grossbuchstabe
    # (JarvisSitzung, JarvisIcons …) – Fliesstext wie "Jarvis antwortet" bleibt
    # erfasst. Mit nur "JarvisIcons" schlug der Waechter an `JarvisSitzung` an.
    return re.sub(r"\bJarvis[A-Z]\w*", "", ohne)


pruefe("Jarvis" not in _ohne_kommentare(ADDINJS),
       "keine Marke in den TEXTEN von addin.js (textContent ist fuer branding.js unerreichbar)")
for _spr in ("addin.login_hint", ):
    pruefe(I18N.count("'%s'" % _spr) == 2, "%s in DE und EN vorhanden" % _spr)
pruefe("Jarvis-Zugang" not in I18N and "your Jarvis account" not in I18N,
       "der Anmeldehinweis nennt kein Produkt mehr")

# theme.js exportiert applyTheme, NICHT toggleTheme – die frueher geprueefte
# Funktion gab es nie. Ohne applyTheme feuert kein 'jarvis:themechange', und
# branding.js zoege die Hell-Farben der Marke nicht nach.
THEMEJS = (ROOT / "frontend" / "js" / "theme.js").read_text(encoding="utf-8")
pruefe("window.applyTheme" in THEMEJS, "theme.js exportiert applyTheme")
pruefe("window.toggleTheme" not in THEMEJS, "theme.js hat KEIN toggleTheme")
pruefe("window.applyTheme" in ADDINJS and "window.toggleTheme" not in ADDINJS,
       "der Umschalter im Fenster ruft applyTheme (feuert jarvis:themechange)")

# ── Reiterleiste: jeder Knopf braucht sein Pane ──
# Seit 2026-08-25 sind es FUENF (Stile wurde aus dem Postfach-Reiter
# herausgeloest). Geprueft wird die Paarung, nicht eine gepflegte Liste: ein
# Reiter ohne Pane ist ein Knopf, der nichts tut, und ein Pane ohne Reiter ist
# unerreichbarer Inhalt - beides faellt sonst erst im echten Outlook auf.
abschnitt("Reiterleiste")
_tabs = re.findall(r'class="ad-tab[^"]*"\s+data-tab="([a-z_]+)"', TASKPANE)
_panes = re.findall(r'class="ad-pane[^"]*"\s+data-pane="([a-z_]+)"', TASKPANE)
pruefe(_tabs == ["mail", "suche", "rules", "stile", "acct", "log"],
       "Reihenfolge ist Nachricht, Suche, Regeln, Stile, Postfach, Protokoll (%r)" % _tabs)
pruefe(sorted(_tabs) == sorted(_panes),
       "zu jedem Reiter gibt es genau ein Pane (%r vs %r)" % (sorted(_tabs), sorted(_panes)))
pruefe(len(_tabs) == len(set(_tabs)), "keine doppelte Reiter-Kennung")

# Die Stile muessen im EIGENEN Pane liegen - lagen sie noch im Postfach-Pane,
# waere der neue Reiter leer und der alte unveraendert lang.
_i_stile = TASKPANE.find('data-pane="stile"')
_i_acct = TASKPANE.find('data-pane="acct"')
_i_liste = TASKPANE.find('id="ad-stile"')
pruefe(_i_stile != -1 and _i_acct != -1 and _i_liste != -1,
       "Stile-Pane, Postfach-Pane und die Stilliste sind vorhanden")
pruefe(_i_stile < _i_liste < _i_acct,
       "die Stilliste liegt IM Stile-Pane, nicht mehr im Postfach-Pane")
for _id in ("ad-stil-edit", "ad-stil-neu", "ad-stil-status", "ad-help-styles"):
    _i = TASKPANE.find('id="%s"' % _id)
    pruefe(_i_stile < _i < _i_acct, "%s ist mitgewandert" % _id)

# Die Weiche im Skript muss den neuen Namen kennen, sonst zeigt der Reiter
# eine Liste, die seit dem letzten Statuslauf veraltet ist.
ADDINJS = (ROOT / "frontend" / "addin" / "addin.js").read_text(encoding="utf-8")
pruefe("if (name === 'stile')" in _ohne_kommentare(ADDINJS),
       "reiter() behandelt 'stile' (auf den Aufruf geprueft, nicht auf das Wort)")

# Beschriftung in BEIDEN Sprachen - ein Reiter ohne Key zeigt nach dem ersten
# Sprachwechsel einen leeren Knopf.
I18N = (ROOT / "frontend" / "js" / "i18n.js").read_text(encoding="utf-8")
pruefe(I18N.count("'addin.tab_stile'") == 2,
       "addin.tab_stile ist in DE und EN belegt (%d Treffer)" % I18N.count("'addin.tab_stile'"))
pruefe('data-i18n="addin.tab_stile"' in TASKPANE,
       "der Knopf traegt den i18n-Haken")

# ── Dateiname des Downloads ──
_stub.config.marke = "Fabrikam"
pruefe(addin.dateiname() == "fabrikam-outlook-addin.xml",
       "der Download-Name folgt der Marke (%s)" % addin.dateiname())
_stub.config.marke = 'Nex"us AG / Ö'
_n = addin.dateiname()
pruefe('"' not in _n and "\n" not in _n and "\r" not in _n and ";" not in _n,
       "nichts, was den Content-Disposition-Kopf zerlegen koennte (%s)" % _n)
pruefe(_n.endswith("-outlook-addin.xml") and _n.isascii(), "reines ASCII (%s)" % _n)
pruefe("--" not in _n and not _n.startswith("-"), "keine leeren Namensteile (%s)" % _n)
_stub.config.marke = "Ф Ы"          # nach dem Entschaerfen bleibt nichts uebrig
pruefe(addin.dateiname() == "jarvis-outlook-addin.xml",
       "Rueckfall auf einen generischen Stamm statt eines Namens ohne Stamm")
_stub.config.marke = ""
pruefe("filename=\"%s\"" % "jarvis-outlook-addin.xml" not in MAIN,
       "der Endpunkt hat den Namen nicht mehr fest verdrahtet")
pruefe("addin.dateiname()" in MAIN, "der Endpunkt fragt den Branding-Namen ab")

# ── Symbol-Endpunkt ──
_ico = MAIN.split('@app.get("/addin/icon-{groesse}.png")', 1)
pruefe(len(_ico) == 2, "Endpunkt /addin/icon-{groesse}.png existiert")
_ico = _ico[1].split("@app.", 1)[0]
# Seit dem Excel-Add-in (2026-08-20) liegt die Logik im GEMEINSAMEN Helfer
# `_addin_icon_response` – beide Add-ins benutzen ihn, damit ein Branding-Fix
# nicht nur eines von beiden erreicht. Wer ab hier nur den Routen-Rumpf prueft,
# misst eine leere Huelle und alle Aussagen darunter werden trivial falsch.
if "_addin_icon_response" in _ico:
    _h = MAIN.split("def _addin_icon_response", 1)
    pruefe(len(_h) == 2, "der gemeinsame Icon-Helfer ist vorhanden")
    if len(_h) == 2:
        _ico += _h[1].split("\n@app.", 1)[0]
pruefe("Depends(" not in _ico,
       "ohne Anmeldung – die Symbole holt der Client bzw. Exchange ohne Sitzung")
pruefe("ICON_GROESSEN" in _ico and "status_code=404" in _ico,
       "nur die vorgesehenen Groessen, sonst 404")
# JEDE im Manifest angeforderte Groesse muss der Endpunkt auch bedienen –
# sonst zeichnet Outlook den Knopf ohne Bild. Die Liste wird aus dem Manifest
# GELESEN, nicht danebengeschrieben: eine gepflegte Zweitliste liefe beim
# naechsten Groessen-Wechsel auseinander.
_verlangt = sorted({int(m) for m in re.findall(r"/addin/icon-(\d+)\.png", xml_text)})
pruefe(bool(_verlangt), "das Manifest fordert Symbole an (%s)" % _verlangt)
pruefe(all(g in addin.ICON_GROESSEN for g in _verlangt),
       "der Endpunkt bedient jede angeforderte Groesse (%s / %s)"
       % (_verlangt, list(addin.ICON_GROESSEN)))
for _g in _verlangt:
    pruefe((ROOT / "frontend" / "addin" / ("icon-%d.png" % _g)).exists(),
           "eingebautes Rueckfall-Zeichen fuer %dpx vorhanden" % _g)
pruefe('_branding_logo_path("dark")' in _ico,
       "es wird das runde Logo genommen – dasselbe wie in den Kopfzeilen")
pruefe('".svg"' in _ico,
       "ein SVG-Logo faellt bewusst auf das eingebaute Zeichen zurueck (Pillow kann kein SVG)")
pruefe("_eingebaut()" in _ico and _ico.count("_eingebaut()") >= 3,
       "fail-safe: jeder Fehlerweg endet beim eingebauten Zeichen, nicht in einem Loch")
pruefe("except Exception" in _ico, "ein kaputtes Logo kippt den Endpunkt nicht")

# ── Der Akzent-Verlauf muss der Marke folgen ──
# `--gradient` steht in `:root` und verweist auf `var(--accent)`. Eine Custom
# Property wird auf dem Element BERECHNET, auf dem sie deklariert ist; der
# fertige Verlauf wird danach nur weitervererbt. branding.js setzt die
# Markenfarbe aber per Inline-Style auf <body> – eine Ebene darunter. Der
# Anmelden-Knopf blieb deshalb Jarvis-Violett neben rotem Logo und rotem
# Markennamen (im Screenshot gesehen; jsdom rechnet kein CSS und sieht das nie).
THEMECSS = (ROOT / "frontend" / "css" / "theme.css").read_text(encoding="utf-8")
_body_regeln = re.findall(r"(?m)^body\s*\{(.*?)^\}", THEMECSS, re.S)
pruefe(any("--gradient" in b for b in _body_regeln),
       "theme.css deklariert --gradient auch auf <body> (sonst greift Branding nie)")
pruefe("body.style" in BRANDJS or "document.body" in BRANDJS,
       "branding.js setzt die Farben tatsaechlich auf <body> – Grundlage der Regel oben")
# Der Cache-Buster muss mitziehen, sonst behaelt jeder Browser die alte Datei.
_tv = {int(m) for m in re.findall(r"theme\.css\?v=(\d+)", TASKPANE + EMAILHTML)}
pruefe(_tv and min(_tv) >= 10, "theme.css-Cache-Buster erhoeht (%s)" % sorted(_tv))

# Outlook laedt ein geaendertes Manifest nur bei GESTIEGENER Version neu – ohne
# das behielten installierte Add-ins die alten /static-Symbol-URLs.
pruefe(addin.ADDIN_VERSION != "1.0.0.0",
       "ADDIN_VERSION erhoeht (%s), sonst zieht Outlook die neuen Symbole nie" % addin.ADDIN_VERSION)

# ═══ 12. Anbindungs-Zustand schon auf dem Anmeldebildschirm ════════════════
# office.js kommt aus dem Netz von Microsoft. Ein Firmennetz, das den Zugang
# sperrt, ist die haeufigste Ursache dafuer, dass sich ein Aufgabenfenster
# merkwuerdig verhaelt – und die Aussage stand bisher NUR hinter der Anmeldung
# (ad-global). Genau derjenige, der an der Anmeldung haengenbleibt, konnte sie
# also nicht lesen.
abschnitt("12. Anbindungs-Zustand vor der Anmeldung")
pruefe('id="ad-login-office"' in TASKPANE, "Platz fuer den Zustand im Anmeldeblock")
_zl = ADDINJS.split("function zeigeLogin", 1)
pruefe(len(_zl) == 2, "zeigeLogin existiert")
_zl = _zl[1].split("\n    function ", 1)[0]
pruefe("ad-login-office" in _zl, "zeigeLogin setzt den Zustand")
pruefe("_officeGrund" in _zl and "_office" in _zl,
       "beide Faelle: verbunden UND der Grund, warum nicht")
pruefe(I18N.count("'addin.office_ok'") == 2, "addin.office_ok in DE und EN")

# ═══ 13. zert_namen: der CN zaehlt NUR ohne SAN ════════════════════════════
# GEMESSEN AUF ECHT (2026-10-13): das Zertifikat traegt einen INTERNEN
# Rechnernamen als CN und ein SAN mit zwei ANDEREN Namen. zert_namen
# zaehlte den CN mit und wies ihn damit als "gedeckt" aus – liegt ein SAN vor,
# ignoriert jeder Client den CN (RFC 6125). Wer `addin_base_url` auf diese
# Adresse setzt, bekaeme hier "passt" und von Office die Meldung, es vertraue
# dem Add-in nicht: genau die Fehlmeldung, gegen die die Funktion gebaut ist.
#
# Geprueft wird die ECHTE Parsung gegen ECHTE Zertifikate (CERT_FILE wird
# umgebogen), nicht eine Attrappe von zert_namen – test_excel_addin ersetzt die
# Funktion durch ein Lambda und kann die Parsung deshalb nicht sehen. Genau
# darum ist der Fehler nie aufgefallen.
abschnitt("13. zert_namen – CN nur ohne SAN")
import ipaddress as _ipa           # noqa: E402
import tempfile as _tf             # noqa: E402
try:
    import datetime as _dt         # noqa: E402
    from cryptography import x509 as _x509                           # noqa: E402
    from cryptography.hazmat.primitives import hashes as _hs         # noqa: E402
    from cryptography.hazmat.primitives import serialization as _ser  # noqa: E402
    from cryptography.hazmat.primitives.asymmetric import ec as _ec   # noqa: E402
    from cryptography.x509.oid import NameOID as _oid                # noqa: E402
except Exception as _e:  # noqa: BLE001
    print("  konnte nicht laufen: cryptography fehlt (%s)" % _e)
    sys.exit(2)

_tmpdir = _tf.mkdtemp(prefix="jarvis_zert_")


def _baue_zert(dateiname, cn, san=None):
    """Zertifikat mit gegebenem CN und optionalem SAN – vom Erzeuger gebaut."""
    schl = _ec.generate_private_key(_ec.SECP256R1())
    nm = _x509.Name([_x509.NameAttribute(_oid.COMMON_NAME, cn)])
    jetzt = _dt.datetime.now(_dt.timezone.utc)
    b = (_x509.CertificateBuilder().subject_name(nm).issuer_name(nm)
         .public_key(schl.public_key()).serial_number(1)
         .not_valid_before(jetzt)
         .not_valid_after(jetzt + _dt.timedelta(days=1)))
    if san:
        eintraege = []
        for s in san:
            try:
                eintraege.append(_x509.IPAddress(_ipa.ip_address(s)))
            except ValueError:
                eintraege.append(_x509.DNSName(s))
        b = b.add_extension(_x509.SubjectAlternativeName(eintraege), critical=False)
    pfad = os.path.join(_tmpdir, dateiname)
    with open(pfad, "wb") as f:
        f.write(b.sign(schl, _hs.SHA256()).public_bytes(_ser.Encoding.PEM))
    return pfad


from pathlib import Path as _P       # noqa: E402
from backend import security as _sec  # noqa: E402
_cert_vorher = _sec.CERT_FILE          # Vorzustand – wird unten zurueckgestellt
try:
    # (a) MIT SAN: der CN ist ein ANDERER Name und darf nicht auftauchen.
    _sec.CERT_FILE = _P(_baue_zert("mit_san.crt", "hh-vm-intern.beispiel.local",
                                   ["dp.beispiel.de", "dp2.beispiel.de", "192.0.2.10"]))
    _mit = addin.zert_namen()
    # Positivkontrolle VOR den inhaltlichen Pruefungen: wurde ueberhaupt
    # gelesen? Eine leere Liste macht jede Folgepruefung trivial wahr.
    if not _mit:
        print("  konnte nicht laufen: zert_namen() liest das Testzertifikat "
              "nicht (openssl fehlt?)")
        sys.exit(2)
    pruefe("dp.beispiel.de" in _mit and "dp2.beispiel.de" in _mit,
           "mit SAN: die SAN-Namen sind drin")
    pruefe("192.0.2.10" in _mit, "mit SAN: die SAN-IP ist drin")
    pruefe("hh-vm-intern.beispiel.local" not in _mit,
           "mit SAN: der CN ist NICHT drin (RFC 6125) – war der Fehler auf ECHT")
    pruefe(addin.zert_deckt_basis("https://hh-vm-intern.beispiel.local")[0] is False,
           "mit SAN: der CN gilt nicht als gedeckt")
    pruefe(addin.zert_deckt_basis("https://dp.beispiel.de")[0] is True,
           "mit SAN: ein SAN-Name gilt als gedeckt")

    # (b) OHNE SAN: dann IST der CN der Name, auf den ein Client sich stuetzt.
    _sec.CERT_FILE = _P(_baue_zert("ohne_san.crt", "alt.beispiel.de"))
    _ohne = addin.zert_namen()
    pruefe(_ohne == ["alt.beispiel.de"],
           "ohne SAN: der CN traegt (Altbestand) – %r" % (_ohne,))
    pruefe(addin.zert_deckt_basis("https://alt.beispiel.de")[0] is True,
           "ohne SAN: der CN gilt als gedeckt")

    # (c) Gegenkontrolle, dass (a) nicht aus einem Parse-Fehler gruen ist:
    #     die beiden Zertifikate muessen VERSCHIEDENE Listen ergeben.
    pruefe(_mit != _ohne, "beide Zertifikate liefern verschiedene Namen")

    # (d) nicht lesbar = leere Liste ("nicht ermittelbar"), nicht "deckt nichts"
    _sec.CERT_FILE = _P(os.path.join(_tmpdir, "gibtsnicht.crt"))
    pruefe(addin.zert_namen() == [], "fehlende Datei: leere Liste")
    pruefe(addin.zert_deckt_basis("https://dp.beispiel.de")[0] is None,
           "ohne lesbares Zertifikat: None (nicht feststellbar), nicht False")
finally:
    # Eine Messung stellt den VORGEFUNDENEN Zustand wieder her.
    _sec.CERT_FILE = _cert_vorher
    import shutil as _sh  # noqa: E402
    _sh.rmtree(_tmpdir, ignore_errors=True)
pruefe(_sec.CERT_FILE is _cert_vorher, "CERT_FILE ist zurueckgestellt")

# ═══ Ergebnis ═══════════════════════════════════════════════════════════════
print("\n%s  %d bestanden, %d fehlgeschlagen" %
      ("OK  " if not _fail else "FEHL", _ok, _fail))
sys.exit(0 if not _fail else 1)
