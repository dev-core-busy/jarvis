"""Live auf DEV: Mustererkennung holt ein oeffentliches Repository selbst.

Aufruf auf dem Server als root (Hauptschluessel BSI M5 + 2FA-Code fuer die
Admin-Erhoehung aus dem Broker):

    python3 tests/live_mit_brokercode.py tests/live_muster_repo_dev.py

Gemessen ueber den ECHTEN HTTPS-Weg: Freigabeliste setzen (Verwaltung), Abruf
eines kleinen oeffentlichen Repositories (Commits kommen an, ein zweiter Abruf
ERSETZT statt zu verdoppeln), Abweisung eines nicht freigegebenen Servers, von
http:// und von Anmeldedaten in der Adresse, Abruf bei leerer Liste.

⚠ DIE PROBE STELLT DEN VORGEFUNDENEN ZUSTAND WIEDER HER (Register): die
Freigabeliste wird vorher gelesen und im ``finally`` zurueckgestellt, die
Probe-Analyse geloescht; am Ende wird beides NACHGEMESSEN. Freigaben des
Testbenutzers (Mustererkennung, Internet) werden NICHT veraendert – fehlen sie,
bricht die Probe mit Exit 2 ab.
"""
import json
import os
import ssl
import sys
import urllib.error
import urllib.request

sys.path.insert(0, "/opt/jarvis")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "deploy"))
import ziele  # noqa: E402

BASIS = "https://127.0.0.1"
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE
REPO = "https://github.com/octocat/Hello-World"   # klein, seit 2011 unveraendert
_ok = _fail = 0


def check(cond, label, detail=""):
    global _ok, _fail
    if cond:
        _ok += 1
        print("  OK   %s" % label)
    else:
        _fail += 1
        print("  FAIL %s%s" % (label, (" – %s" % str(detail)[:400]) if detail else ""))


def ruf(pfad, token, methode="GET", rumpf=None, timeout=360):
    daten = json.dumps(rumpf).encode() if rumpf is not None else None
    r = urllib.request.Request(BASIS + pfad, data=daten, method=methode)
    if token:
        r.add_header("Authorization", "Bearer " + token)
    if daten:
        r.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(r, context=CTX, timeout=timeout) as a:
            return a.status, json.loads(a.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode() or "{}")
        except ValueError:
            return e.code, {}


from backend import main as M  # noqa: E402

ADMIN = os.environ.get("MUSTER_TESTUSER") or ziele.wert("JARVIS_DEV_TESTUSER")
if not M._user_may_use_muster(ADMIN) or not M._skill_active(M._MUSTER_SKILL):
    print("ABBRUCH (Exit 2): Testbenutzer ohne Freigabe Mustererkennung oder Skill aus")
    sys.exit(2)
if not M._user_has_internet_access(ADMIN):
    print("ABBRUCH (Exit 2): Testbenutzer ohne Internet-Freigabe – GitHub waere zu Recht gesperrt")
    sys.exit(2)
TA = M.generate_token(ADMIN)

sys.path.insert(0, "/opt/jarvis/tests/lib")
from zweifaktor_code import code_quelle  # noqa: E402
_auth = M._get_user_auth_state(ADMIN)
if not _auth.get("totp_enabled"):
    print("ABBRUCH (Exit 2): Konto %s hat keine 2FA" % ADMIN)
    sys.exit(2)
_s, _r = ruf("/api/admin/erhoehen", TA, "POST", {"code": code_quelle(_auth.get("totp_secret"))()})
if _s != 200 or not _r.get("erhoeht"):
    print("ABBRUCH (Exit 2): Erhoehung am Zahnrad gelang nicht -> %s %s" % (_s, str(_r)[:200]))
    sys.exit(2)

# Vorgefundenen Zustand ROH sichern (Einstellung, nicht die API-Sicht) – auch,
# ob der Schluessel ueberhaupt existierte.
from backend import config as _cfg_mod  # noqa: E402
_SF = M.config.SETTINGS_FILE


def _extra():
    return (_cfg_mod._lies_settings_datei(_SF) or {}).get("extra", {})


vorher_da = "muster_repo_hosts" in _extra()
vorher_roh = _extra().get("muster_repo_hosts")
aid = None
try:
    s, r = ruf("/api/admin/muster/einstellungen", TA, "PUT", {"repo_hosts": "GitHub.com\nhttps://github.com/"})
    check(s == 200 and r.get("repo_hosts") == ["github.com"], "Verwaltung speichert die normierte Liste", (s, r))
    s, r = ruf("/api/muster/analysen", TA)
    check(s == 200 and r.get("repo_hosts") == ["github.com"], "Seite bekommt die freigegebenen Server", (s, r.get("repo_hosts")))

    s, r = ruf("/api/muster/analysen", TA, "POST", {"name": "Probe Repository-Abruf"})
    aid = (r.get("analyse") or {}).get("id")
    if s != 200 or not aid:
        print("ABBRUCH (Exit 2): Probe-Analyse nicht anlegbar -> %s %s" % (s, r))
        sys.exit(2)
    s, r = ruf(f"/api/muster/analysen/{aid}/quellen", TA, "POST", {"name": "Code"})
    qid = (r.get("quelle") or {}).get("id") if s == 200 else None
    if not qid:
        print("ABBRUCH (Exit 2): Probe-Quelle nicht anlegbar -> %s %s" % (s, r))
        sys.exit(2)
    pfad = f"/api/muster/analysen/{aid}/quellen/{qid}/repo"

    s, r = ruf(pfad, TA, "POST", {"adresse": REPO})
    rp = r.get("repo") or {}
    check(s == 200 and rp.get("neu", 0) >= 3, "Positivkontrolle: oeffentliches Repository geholt", (s, r.get("error") or rp))
    q = [x for x in ((r.get("analyse") or {}).get("quellen") or []) if x.get("id") == qid]
    check(bool(q) and q[0].get("dokumente", 0) == rp.get("gesamt"), "Quelle zaehlt die Commits", q[:1])
    check(bool(q) and any(i.get("art") == "repo" and i.get("name") == "github.com/octocat/Hello-World"
                          for i in q[0].get("inhalte") or []), "Inhalt als Repository vermerkt", q[:1])
    s, r = ruf(pfad, TA, "POST", {"adresse": REPO})
    rp2 = r.get("repo") or {}
    check(s == 200 and rp2.get("neu") == 0 and rp2.get("ersetzt") == rp.get("neu"),
          "zweiter Abruf ersetzt statt zu verdoppeln", rp2)

    for adr, warum in [("https://gitlab.com/gitlab-org/gitlab", "nicht freigegebener Server"),
                       ("http://github.com/octocat/Hello-World", "http://"),
                       ("https://x:y@github.com/octocat/Hello-World", "Anmeldedaten in der Adresse")]:
        s, r = ruf(pfad, TA, "POST", {"adresse": adr})
        check(s == 400 and r.get("error"), f"abgewiesen: {warum}", (s, r))
    s, r = ruf(pfad, TA, "POST", {"adresse": "https://github.com/octocat/gibt-es-nicht-probe"})
    check(s == 400 and "öffentlich" in (r.get("error") or ""), "fehlendes/privates Repository: verstaendliche Meldung", (s, r))

    s, r = ruf("/api/admin/muster/einstellungen", TA, "PUT", {"repo_hosts": ""})
    s, r = ruf(pfad, TA, "POST", {"adresse": REPO})
    check(s == 400 and "nicht eingerichtet" in (r.get("error") or ""), "leere Liste = Abruf aus", (s, r))
finally:
    if aid:
        ruf(f"/api/admin/muster/analysen/{aid}", TA, "DELETE")
    if vorher_da:
        M.config.save_setting("muster_repo_hosts", vorher_roh)
    else:
        _d = _cfg_mod._lies_settings_datei(_SF) or {}
        if "muster_repo_hosts" in _d.get("extra", {}):
            del _d["extra"]["muster_repo_hosts"]
            _cfg_mod._schreibe_settings_datei(_SF, _d)

s, r = ruf("/api/admin/muster/analysen", TA)
check(not any(a.get("id") == aid for a in r.get("analysen") or []), "Probe-Analyse wieder entfernt")
check(("muster_repo_hosts" in _extra()) == vorher_da and _extra().get("muster_repo_hosts") == vorher_roh,
      "Freigabeliste wie vorgefunden (roh, samt Vorhandensein)", (vorher_da, vorher_roh))
print("\nErgebnis: %d OK, %d FAIL" % (_ok, _fail))
sys.exit(1 if _fail else 0)
