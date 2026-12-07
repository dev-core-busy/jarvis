"""Leserechte und Schreibrechte je Wissensgruppe – EINE Regel fuer alle Wege.

Festlegung des Betreibers (2026-12-01): Wissensgruppen sind eine LESESCHRANKE.
Bis dahin galten sie nur als frei waehlbarer Filter; jeder Angemeldete konnte
ueber Chat, Support, Avatar oder AI-Maus den Volltext aller Gruppen abrufen
(Festlegung 2026-08-04, damit abgeloest).

Je Wissensgruppe gibt es zwei Stufen:

* ``rw`` (lesen + schreiben): ``editors_users`` (AD-Konten, kommagetrennt) und
  ``editors_group`` (AD-Gruppen-DNs, zeilengetrennt) – die bisherigen Felder
  der gruppenspezifischen Wissens-Editoren, unveraendert in Form und Inhalt.
* ``r`` (nur lesen): ``readers_users`` / ``readers_group`` in derselben Form,
  dazu ``readers_alle`` (True = jeder angemeldete Benutzer).

Die globalen Wissenseditoren sind entfallen; ihre Eintraege werden einmalig in
jede Gruppe als ``rw`` uebernommen (``knowledge_groups.rechte_migrieren``).

Entscheidungen des Betreibers, die hier gelten:

* **Administratoren sehen alles** – lesen und schreiben in jeder Gruppe, dazu
  Ungruppiertes. Nur sie vergeben Rechte.
* **Ungruppiertes lesen nur Administratoren.** Eine Datei ohne Gruppe hat
  niemanden, dem sie freigegeben ist – fail-closed.
* **Bestand wird uebernommen:** Gruppen, die es beim Umstieg schon gab, lesen
  weiter alle Angemeldeten (``readers_alle``), bis ein Administrator
  einschraenkt. Eine NEU angelegte Gruppe liest niemand ausser ihren
  Berechtigten.

Das Modul kennt weder Sitzungen noch den AD-Cache – beides gehoert ``main.py``.
Dort wird ``einrichten()`` gerufen; ohne Einrichtung ist JEDER Aufruf
fail-closed (kein Admin, keine AD-Gruppe), damit ein vergessener Import nie
alles freigibt. Nur Standardbibliothek und ``knowledge_groups``.
"""

from __future__ import annotations

import threading

# Rueckgabe "alles, inklusive Ungruppiertem" (Administrator). Bewusst None und
# keine Menge: im ganzen Suchweg heisst ``kb_groups=None`` "kein Filter", und
# genau das soll ein Administrator bekommen.
ALLES = None

UNGRUPPIERT = "ungrouped"

RW = "rw"
R = "r"

_lock = threading.Lock()
_ist_admin = None          # callable(user) -> bool
_gruppen_dns = None        # callable(user) -> list[str] (memberOf-DNs)
_gruppe_passt = None       # callable(dns: list, raw: str) -> bool
_norm = None               # callable(name) -> str


def einrichten(*, ist_admin, gruppen_dns, gruppe_passt, norm) -> None:
    """Von ``main.py`` beim Import gerufen. Alle vier Argumente sind Pflicht."""
    global _ist_admin, _gruppen_dns, _gruppe_passt, _norm
    with _lock:
        _ist_admin, _gruppen_dns = ist_admin, gruppen_dns
        _gruppe_passt, _norm = gruppe_passt, norm


def eingerichtet() -> bool:
    return all(f is not None for f in (_ist_admin, _gruppen_dns, _gruppe_passt, _norm))


def _ist_kanal(name) -> bool:
    return str(name or "").strip().lower().startswith(("wa:", "tg:", "api:"))


def _n(name: str) -> str:
    # Kanal-Kennungen (``api:``/``wa:``/``tg:``) gehen NICHT durch die
    # Login-Normierung: die schneidet am Backslash, ``api:x\\alice`` erhielte
    # sonst die Rechte von ``alice`` (Mythos P5, 2026-12-07).
    roh = (name or "").strip()
    if _ist_kanal(roh):
        return roh.lower()
    if _norm is None:
        return (name or "").strip().lower()
    return _norm(name or "")


def ist_admin(user: str) -> bool:
    """Fail-closed: ohne Einrichtung oder bei einem Fehler ist niemand Admin."""
    if not user or _ist_admin is None:
        return False
    try:
        return bool(_ist_admin(user))
    except Exception:  # noqa: BLE001
        return False


def _konten(raw) -> set:
    return {_n(u) for u in str(raw or "").split(",") if u.strip()}


def _in_gruppe(dns, raw) -> bool:
    if not str(raw or "").strip() or _gruppe_passt is None:
        return False
    try:
        return bool(_gruppe_passt(dns, str(raw)))
    except Exception:  # noqa: BLE001
        return False


def _dns(user: str) -> list:
    # Kanal-Kennungen haben keine AD-Gruppen; die DN-Abfrage normiert per
    # Login-Regel und landete bei ``api:x\\alice`` in den Gruppen von alice.
    if _gruppen_dns is None or _ist_kanal(user):
        return []
    try:
        return list(_gruppen_dns(user) or [])
    except Exception:  # noqa: BLE001
        return []


def recht_in_gruppe(user: str, gruppe: dict, *, admin: bool | None = None,
                    dns: list | None = None) -> str | None:
    """``"rw"``, ``"r"`` oder ``None`` fuer genau diese Gruppe.

    ``admin``/``dns`` duerfen vorberechnet uebergeben werden (Schleifen ueber
    alle Gruppen); sonst werden sie hier ermittelt."""
    if not user or not isinstance(gruppe, dict):
        return None
    if admin is None:
        admin = ist_admin(user)
    if admin:
        return RW
    plain = _n(user)
    if dns is None:
        dns = _dns(plain)
    if plain in _konten(gruppe.get("editors_users")) or _in_gruppe(dns, gruppe.get("editors_group")):
        return RW
    if gruppe.get("readers_alle") is True:
        return R
    if plain in _konten(gruppe.get("readers_users")) or _in_gruppe(dns, gruppe.get("readers_group")):
        return R
    return None


def rechte_je_gruppe(user: str, gruppen: list | None = None) -> dict:
    """``{gruppen_id: "rw"|"r"}`` fuer alle Gruppen, in denen der Benutzer
    ueberhaupt etwas darf. Gruppen ohne Recht fehlen."""
    if gruppen is None:
        from backend import knowledge_groups as kg
        gruppen = kg.load().get("groups", [])
    admin = ist_admin(user)
    dns = None if admin else _dns(_n(user))
    out = {}
    for g in gruppen or []:
        if not isinstance(g, dict) or not g.get("id"):
            continue
        r = recht_in_gruppe(user, g, admin=admin, dns=dns)
        if r:
            out[g["id"]] = r
    return out


def lesbare_gruppen(user: str):
    """``ALLES`` (None) fuer Administratoren, sonst die Menge der lesbaren
    Gruppen-IDs – OHNE ``ungrouped``. Fail-closed: jeder Fehler ergibt die
    leere Menge."""
    try:
        if ist_admin(user):
            return ALLES
        return set(rechte_je_gruppe(user))
    except Exception as e:  # noqa: BLE001
        print(f"[wissen_rechte] Leserechte fuer {user!r} nicht ermittelbar: {e}", flush=True)
        return set()


def schreibbare_gruppen(user: str):
    """``ALLES`` (None) fuer Administratoren, sonst die Gruppen mit ``rw``."""
    try:
        if ist_admin(user):
            return ALLES
        return {gid for gid, r in rechte_je_gruppe(user).items() if r == RW}
    except Exception as e:  # noqa: BLE001
        print(f"[wissen_rechte] Schreibrechte fuer {user!r} nicht ermittelbar: {e}", flush=True)
        return set()


def wirksame_auswahl(lesbar, gewaehlt):
    """Schneidet die Auswahl eines Benutzers (Gruppenfilter im Chat) auf das,
    was er lesen darf.

    Semantik wie ``kb_groups`` im ganzen Suchweg: ``None`` = kein Filter,
    ``[]`` = gar nichts, ``[ids]`` = nur diese (ODER).

    * Administrator (``lesbar is ALLES``): die Auswahl unveraendert.
    * sonst: nie ``None`` – ein Nicht-Administrator bekommt immer eine
      ausdrueckliche Liste, sonst hiesse "kein Filter" "alles lesen".
      ``ungrouped`` faellt dabei heraus (nur Administratoren).
    """
    if lesbar is ALLES:
        if gewaehlt is None:
            return None
        return [g for g in gewaehlt if isinstance(g, str) and g]
    erlaubt = set(lesbar or ())
    if gewaehlt is None:
        return sorted(erlaubt)
    return [g for g in gewaehlt if isinstance(g, str) and g in erlaubt]


_karte_cache: dict = {"schluessel": None, "karte": {}}


def _zuordnungen() -> dict:
    """Zuordnungs-Karte des Manifests, gemerkt bis sich die Datei aendert.

    Eine Verzeichnisliste fragt je Eintrag – ohne Cache waere das je Datei ein
    vollstaendiges Lesen und Parsen des Manifests. Schluessel ist
    (mtime_ns, Groesse); jeder Schreibvorgang (``atomar.schreiben``) ersetzt
    die Datei – siehe die Inode im Schluessel."""
    from backend import knowledge_groups as kg
    try:
        st = kg.MANIFEST_PATH.stat()
        # ⚠ DIE INODE IST DER TRAGENDE TEIL: mtime + Groesse allein liessen den
        # Cache veraltet, wenn zwei Schreibvorgaenge im selben Zeittakt eine
        # gleich grosse Datei ergeben (gemessen: Zuordnung hin und zurueck).
        # ``atomar.schreiben`` legt die neue Fassung an, WAEHREND die alte noch
        # existiert, und benennt dann um – zwei aufeinanderfolgende Fassungen
        # haben deshalb nie dieselbe Inode.
        schluessel = (str(kg.MANIFEST_PATH), st.st_ino, st.st_mtime_ns, st.st_size)
    except OSError:
        schluessel = None
    with _lock:
        if schluessel is not None and _karte_cache["schluessel"] == schluessel:
            return _karte_cache["karte"]
    karte = kg.get_assignments_map()
    with _lock:
        _karte_cache["schluessel"], _karte_cache["karte"] = schluessel, karte
    return karte


def darf_pfad_lesen(user: str, rel_pfad: str, lesbar=False) -> bool:
    """Darf der Benutzer diese Wissensdatei lesen? ``lesbar`` darf vorberechnet
    uebergeben werden (``False`` = hier ermitteln). Ungruppiert = nur Admin."""
    if lesbar is False:
        lesbar = lesbare_gruppen(user)
    if lesbar is ALLES:
        return True
    if not lesbar:
        return False
    try:
        from backend import knowledge_groups as kg
        gids = _zuordnungen().get(kg._rel(rel_pfad), [])
    except Exception:  # noqa: BLE001
        return False
    return bool(gids) and bool(set(gids) & set(lesbar))


def pfade_filtern(user: str, pfade, lesbar=False) -> list:
    """Behaelt nur die lesbaren Pfade (Reihenfolge bleibt). Fail-closed."""
    pfade = list(pfade or [])
    if lesbar is False:
        lesbar = lesbare_gruppen(user)
    if lesbar is ALLES:
        return pfade
    if not lesbar:
        return []
    try:
        from backend import knowledge_groups as kg
        return kg.filter_paths_by_groups(pfade, sorted(lesbar))
    except Exception:  # noqa: BLE001
        return []
