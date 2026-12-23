"""Live-Probe: Verzeichnis-Zugriffe gegen den echten Domain-Controller, mit Blick auf Verweise.

Anlass 2026-12-23: ldap3 folgte Verweisen des DC selbst und nahm das Kennwort
mit (``auto_referrals``). Diese Probe zaehlt je Zugriff die Treffer, die
Ergebniscodes und die Verweise – vor und nach einer Aenderung verglichen zeigt
sie, ob etwas verloren geht. Ausgegeben werden nur Zahlen, keine Namen.

⚠ DIESE PROBE AENDERT NICHTS – sie liest mit dem Dienstkonto.

Aufruf auf DEV (Kennwoerter nur mit Hauptschluessel, siehe BSI M5):
  bash /opt/jarvis/deploy/als_dienst.sh venv/bin/python tests/live_ldap_verweis_dev.py
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import sys

sys.path.insert(0, "/opt/jarvis")

import ldap3                                                       # noqa: E402
from ldap3.strategy.base import BaseStrategy                       # noqa: E402

from backend import ldap_directory as D                            # noqa: E402
from backend.config import config                                  # noqa: E402

_fail = 0
codes: list = []
gefolgt: list = []

_suche = ldap3.Connection.search
_folgen = BaseStrategy.create_referral_connection


def _suche_mit(self, *a, **k):
    r = _suche(self, *a, **k)
    codes.append((self.result or {}).get("result"))
    return r


def _folgen_mit(self, referrals):
    gefolgt.append(len(referrals or []))
    return _folgen(self, referrals)


ldap3.Connection.search = _suche_mit
BaseStrategy.create_referral_connection = _folgen_mit


def messen(name, fn, mindestens=1):
    global _fail
    codes.clear()
    gefolgt.clear()
    try:
        n = fn()
    except Exception as e:                                         # noqa: BLE001
        n = "%s: %s" % (type(e).__name__, str(e)[:120])
    gut = isinstance(n, int) and n >= mindestens and set(codes) <= {0} and not gefolgt
    _fail += not gut
    print("  %s %-34s Treffer %-6s Codes %s  Verweise verfolgt: %d"
          % ("OK  " if gut else "FAIL", name, n, sorted(set(codes), key=str), len(gefolgt)))


konto = (config.get_setting("ad_bind_user", "") or "").strip().split("\\")[-1].split("@")[0]
try:
    gruppen = D.search_groups("", limit=100)
except Exception as e:                                             # noqa: BLE001
    print("ABBRUCH: kein Dienst-Bind (%s)" % str(e)[:160])
    sys.exit(2)
if not konto or "=" in konto or not gruppen:
    print("ABBRUCH: Dienstkonto oder Gruppen nicht verwendbar – nichts zu messen")
    sys.exit(2)

messen("Benutzersuche (alle)", lambda: len(D.search_users("")))
messen("Benutzersuche (Dienstkonto)", lambda: len(D.search_users(konto)))
messen("Gruppensuche", lambda: len(D.search_groups("")))
messen("Mitglieder von 25 Gruppen",
       lambda: sum(D.group_members(g["dn"])["count"] for g in gruppen[:25]))
messen("Gruppen des Dienstkontos",
       lambda: 1 + len(D.user_groups(konto)["direkt"]))
messen("Sperrrichtlinie", lambda: 1 if D.sperrrichtlinie() else 0)

print("\n%d Befunde" % _fail)
sys.exit(1 if _fail else 0)
