#!/usr/bin/env python3
"""Waechter: "Verbindung testen" prueft die GERADE im Formular stehenden Werte
(Auftrag 2026-12-16), nicht den gespeicherten Stand.

Zusagen:

* ``main._skill_formular_konfig`` (Admin-Masken Jira, Confluence,
  Kundenverwaltung, SAP, VEMAS): Formular vor Gespeichertem, leeres Geheimfeld
  = das gespeicherte, aber NICHT bei geaenderter Adresse
  (``geheimnis_neu_eingeben``) – sonst ginge der gespeicherte Wert ungefragt an
  ein neues Ziel. Nichts wird geschrieben.
* ``vemas_accounts.formular_cfg``: getippte Werte vor gespeicherten, Adresse
  bleibt beim Administrator, nichts wird geschrieben, ``abweichend`` stimmt.
* ``jira_accounts.testen`` / ``confluence_accounts.testen`` mit ``api_token``:
  der getippte Token geht hinaus, am Zugang wird NICHTS vermerkt.
* Verdrahtung (Syntaxbaum von ``main.py``): jede neue POST-Testroute benutzt
  ihren Formular-Baustein.

SAP: ``tests/test_sap_accounts.py`` Abschnitt 5b. E-Mail: ``test_email_rules.py``.
Oberflaechen: ``test_email_ui.js``, ``test_jira_addon_ui.js``,
``test_confluence_addon_ui.js``.

Sabotierte Kopien fuer eine Gegenprobe ueber ``VTF_MAIN``.
Exit 0 = bestanden, 1 = FAIL, 2 = konnte nicht laufen.
"""
import ast
import os
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_ok = _fail = 0


def check(cond, label, detail=""):
    global _ok, _fail
    if cond:
        _ok += 1
        print(f"  OK   {label}")
    else:
        _fail += 1
        print(f"  FAIL {label}" + (f" – {detail}" if detail else ""))


def section(t):
    print(f"\n{t}")


# ── Attrappe fuer backend.config VOR jedem Import (der echte schreibt die
#    Live-settings.json zurueck) ─────────────────────────────────────────────
TMP = Path(tempfile.mkdtemp(prefix="vtf_test_"))
_skill_states: dict = {}


class _Cfg:
    def get_skill_states(self):
        return _skill_states

    def get_setting(self, key, default=None):
        return default

    def save_setting(self, key, value):
        raise AssertionError("ein Verbindungstest darf nichts speichern")


_cfg_mod = types.ModuleType("backend.config")
_cfg_mod.config = _Cfg()
sys.modules["backend.config"] = _cfg_mod

MAIN_PFAD = Path(os.environ.get("VTF_MAIN") or ROOT / "backend" / "main.py")
try:
    MAIN = MAIN_PFAD.read_text(encoding="utf-8")
    BAUM = ast.parse(MAIN)
    from backend import secret_reveal  # noqa: F401,E402
    from backend import vemas_accounts as va  # noqa: E402
    from backend import jira_accounts as ja  # noqa: E402
    from backend import confluence_accounts as ca  # noqa: E402
except Exception as e:  # noqa: BLE001
    print(f"ABBRUCH: Vorbereitung gescheitert: {e}")
    sys.exit(2)

for _mod, _name in ((va, "vemas"), (ja, "jira"), (ca, "confluence")):
    _mod.DATA_DIR = TMP
    _mod.KONTEN_DATEI = TMP / f"{_name}_accounts.json"
    _mod.SCHLUESSEL_DATEI = TMP / f".{_name}key"
    if not str(_mod.KONTEN_DATEI).startswith(str(TMP)):
        print(f"SANDKASTEN VERLETZT: {_mod.KONTEN_DATEI}")
        sys.exit(2)


# ═══════════════════════════════════════════════════════════════════════════
section("1. _skill_formular_konfig (Admin-Masken)")
# ═══════════════════════════════════════════════════════════════════════════
_fn = next((n for n in BAUM.body if isinstance(n, ast.FunctionDef)
            and n.name == "_skill_formular_konfig"), None)
check(_fn is not None, "Positivkontrolle: _skill_formular_konfig steht in main.py")
if _fn is None:
    print("ABBRUCH: ohne den Baustein ist nichts zu pruefen")
    sys.exit(2)


class _Antwort:
    def __init__(self, inhalt, status_code=200):
        self.inhalt, self.status_code = inhalt, status_code


_ns = {"config": _cfg_mod.config, "JSONResponse": _Antwort}
exec(compile(ast.Module(body=[_fn], type_ignores=[]), "main.py", "exec"), _ns)
fk = _ns["_skill_formular_konfig"]

_skill_states["jira"] = {"config": {"base_url": "https://jira.beispiel.de",
                                    "api_token": "GESPEICHERT", "max_results": 50}}
_vorher = {k: dict(v["config"]) for k, v in _skill_states.items()}

cfg, f = fk("jira", {"base_url": "https://jira.beispiel.de", "api_token": ""})
check(f is None and cfg.get("api_token") == "GESPEICHERT",
      "gleiche Adresse, leeres Token: der gespeicherte Token gilt", str(f and f.inhalt))
cfg, f = fk("jira", {"base_url": "https://jira.beispiel.de", "api_token": "GETIPPT"})
check(f is None and cfg.get("api_token") == "GETIPPT", "getipptes Token geht vor")
cfg, f = fk("jira", {"base_url": "https://anders.beispiel.de", "api_token": "GETIPPT"})
check(f is None and cfg.get("base_url") == "https://anders.beispiel.de",
      "neue Adresse MIT neuem Token: die Formularwerte gelten")
cfg, f = fk("jira", {"base_url": "https://boese.beispiel.org", "api_token": ""})
check(cfg is None and f is not None and f.status_code == 400
      and f.inhalt.get("code") == "geheimnis_neu_eingeben",
      "⚠ neue Adresse + leeres Token wird abgewiesen (geheimnis_neu_eingeben)",
      str(f and f.inhalt))
check({k: v["config"] for k, v in _skill_states.items()} == _vorher,
      "die gespeicherte Konfiguration bleibt unberuehrt")


# ═══════════════════════════════════════════════════════════════════════════
section("2. vemas_accounts.formular_cfg (eigener Zugang)")
# ═══════════════════════════════════════════════════════════════════════════
_skill_states["vemas"] = {"enabled": True, "config": {
    "base_url": "https://vemas.beispiel.de/api", "auth_kind": "basic",
    "username": "SAMMEL", "password": "sammel-kennwort"}}
va.speichern("muster", {"auth_kind": "basic", "username": "MUSTER",
                        "password": "gespeichert-4711"})
_dv = va.KONTEN_DATEI.read_text(encoding="utf-8")
cfg, abw = va.formular_cfg("muster", {"auth_kind": "basic", "username": "MUSTER",
                                      "password": ""})
check(cfg.get("password") == "gespeichert-4711" and abw is False,
      "Positivkontrolle: unveraendert + leeres Kennwort = das gespeicherte, nicht abweichend")
cfg, abw = va.formular_cfg("muster", {"username": "ANDERS", "password": "getippt"})
check(cfg.get("username") == "ANDERS" and cfg.get("password") == "getippt" and abw is True,
      "getippter Benutzer und getipptes Kennwort gehen vor (abweichend)")
check(cfg.get("base_url") == "https://vemas.beispiel.de/api",
      "die Serveradresse kommt aus der Administrator-Konfiguration")
check(va.KONTEN_DATEI.read_text(encoding="utf-8") == _dv,
      "der Formular-Test schreibt nichts in die Kontodatei")
try:
    va.formular_cfg("muster", {"base_url": "https://boese.beispiel.org"})
    check(False, "ein Adressfeld im Formular wird abgewiesen")
except va.VemasKontoFehler:
    check(True, "ein Adressfeld im Formular wird abgewiesen")


# ═══════════════════════════════════════════════════════════════════════════
section("3. Eigener Jira-/Confluence-Token: getippt, nicht vermerkt")
# ═══════════════════════════════════════════════════════════════════════════
for mod, name in ((ja, "jira"), (ca, "confluence")):
    gesehen: list = []
    vermerkt: list = []

    class _Client:
        configured = True

        def __init__(self, cfg=None, **_k):
            gesehen.append(dict(cfg or {}))

        def myself(self):
            return {"displayName": "Probe", "name": "probe"}

        def current_user(self):
            return {"displayName": "Probe", "username": "probe"}

    _alt = (getattr(mod, "JiraClient", None), getattr(mod, "ConfluenceClient", None),
            mod.merke_ergebnis, mod.persoenlich_erlaubt, mod.basis_url)
    try:
        if hasattr(mod, "JiraClient"):
            mod.JiraClient = _Client
        if hasattr(mod, "ConfluenceClient"):
            mod.ConfluenceClient = _Client
        mod.merke_ergebnis = lambda *a, **k: vermerkt.append(a)
        mod.persoenlich_erlaubt = lambda *a, **k: True
        mod.basis_url = lambda *a, **k: f"https://{name}.beispiel.de"
        try:
            mod.testen("probe.benutzer", api_token="  GETIPPT-TOKEN ")
            _wurf = ""
        except Exception as e:  # noqa: BLE001 – ein Wurf ist hier ein FAIL, kein Abbruch
            _wurf = f"{type(e).__name__}: {e}"
        check(not _wurf, f"{name}: der Test mit getipptem Token laeuft ohne Wurf", _wurf)
        check(any(g.get("api_token") == "GETIPPT-TOKEN" for g in gesehen),
              f"{name}: der getippte Token geht hinaus (ohne gespeicherten Zugang)",
              str(gesehen))
        check(not vermerkt, f"{name}: ein ungespeicherter Token wird NICHT am Zugang vermerkt",
              str(vermerkt))
        try:
            mod.testen("probe.benutzer")
            check(False, f"{name}: Positivkontrolle – ohne Token und ohne Zugang wird abgewiesen")
        except Exception:  # noqa: BLE001
            check(True, f"{name}: Positivkontrolle – ohne Token und ohne Zugang wird abgewiesen")
    finally:
        if _alt[0] is not None:
            mod.JiraClient = _alt[0]
        if _alt[1] is not None:
            mod.ConfluenceClient = _alt[1]
        mod.merke_ergebnis, mod.persoenlich_erlaubt, mod.basis_url = _alt[2:]


# ═══════════════════════════════════════════════════════════════════════════
section("4. Verdrahtung der POST-Testrouten (Syntaxbaum)")
# ═══════════════════════════════════════════════════════════════════════════
def _post_routen() -> dict:
    aus = {}
    for n in ast.walk(BAUM):
        if not isinstance(n, ast.AsyncFunctionDef):
            continue
        for d in n.decorator_list:
            if (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
                    and d.func.attr == "post" and d.args
                    and isinstance(d.args[0], ast.Constant)):
                aus[str(d.args[0].value)] = n
    return aus


def _ruft(fn, name: str) -> bool:
    for n in ast.walk(fn):
        if isinstance(n, ast.Call):
            f = n.func
            if (isinstance(f, ast.Name) and f.id == name) or \
                    (isinstance(f, ast.Attribute) and f.attr == name):
                return True
    return False


ROUTEN = _post_routen()
ERWARTET = {
    "/api/jira/test": "_skill_formular_konfig",
    "/api/confluence/test": "_skill_formular_konfig",
    "/api/kundenverwaltung/test": "_skill_formular_konfig",
    "/api/sap/test/sammel": "_skill_formular_konfig",
    "/api/vemas/test/sammel": "_skill_formular_konfig",
    "/api/sap/test": "formular_cfg",
    "/api/vemas/test": "formular_cfg",
    "/api/email/test": "formular_weicht_ab",
    "/api/jira/account/test": "_test_formularwert",
    "/api/confluence/account/test": "_test_formularwert",
}
check(len(ROUTEN) > 50, "Positivkontrolle: POST-Routen gefunden", str(len(ROUTEN)))
for pfad, baustein in ERWARTET.items():
    fn = ROUTEN.get(pfad)
    check(fn is not None and _ruft(fn, baustein),
          f"POST {pfad} benutzt {baustein}", "fehlt" if fn is None else "ruft ihn nicht")
_mail = ROUTEN.get("/api/email/test")
check(_mail is not None and any(
    isinstance(k, ast.keyword) and k.arg == "formular"
    for n in ast.walk(_mail) if isinstance(n, ast.Call) for k in n.keywords),
    "POST /api/email/test reicht das Formular an konto_fuer weiter")
_idp = ROUTEN.get("/api/admin/oidc/test")
check(_idp is not None and "oidc_issuer" in {
    n.value for n in ast.walk(_idp) if isinstance(n, ast.Constant) and isinstance(n.value, str)},
    "POST /api/admin/oidc/test liest oidc_issuer aus dem Rumpf")

print(f"\n{'=' * 60}\nErgebnis: {_ok} OK, {_fail} FAIL")
sys.exit(1 if _fail else 0)
