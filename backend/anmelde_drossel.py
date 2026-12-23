"""Drossel fuer Anmeldungen mit UNBEWAEHRTEN Zugangsdaten (Befund R3, 2026-12-21).

Vorgeschichte: Befund 12 (2026-12-20) bremste nur den Verbindungstest MIT
Formularwerten. Der Umweg lag daneben: Kennwort (und fremden Anmeldenamen)
SPEICHERN, dann den gespeicherten Stand testen – oder Ordnerliste, Vorschau,
Regel-Lauf, SAP-/VEMAS-Abfrage. ``speichern`` setzt bei neuem Kennwort
Fehlerzaehler und Aussetzer zurueck, also war das ein unbegrenztes
Kennwort-Orakel gegen beliebige AD-Konten (und ein Weg, fremde Konten am
Domain-Controller sperren zu lassen).

Die Regel jetzt: JEDE Anmeldung, deren Zugangsdaten sich seit dem letzten
ERFOLG geaendert haben (oder die nie gelungen sind, oder zuletzt mit
Anmeldefehler scheiterten), wird hier gebucht – gleich ueber welchen Weg.
Wer "bewaehrt" ist, entscheidet das Kontenmodul (``bewaehrt``); hier wird nur
gezaehlt. Zwei Zaehler, beide auf der Platte (ein Neustart setzt nichts
zurueck):

* je AUFTRAGGEBER (normalisierter Jarvis-Benutzer): Rate des Ratens.
  Administratoren duerfen mehr, aber nicht unbegrenzt.
* je ZIELKONTO (normalisierter Anmeldename, bereichsuebergreifend – hinter
  E-Mail, SAP und VEMAS steht oft dasselbe Konto): bleibt UNTER der
  AD-Sperrgrenze (gemessen: 3 Fehlversuche in 30 Minuten), damit Jarvis kein
  Werkzeug zum Aussperren fremder Konten ist – auch nicht mit mehreren
  Jarvis-Konten gleichzeitig. Ein Erfolg loescht die Buchungen des Zielkontos
  (``erfolg``), so wie AD den Fehlzaehler nach einer gelungenen Anmeldung
  zuruecksetzt.

Ein bewaehrter Zugang wird NIE gebucht: die Automatik mit funktionierendem
Kennwort laeuft unbegrenzt, und der gespeicherte Stand bleibt der Rueckweg aus
dem Aussetzer, sobald er einmal funktioniert hat.

Nur Standardbibliothek; Spur ueber ``sicherheits_log`` (nur Metadaten, nie ein
Kennwort).
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATEINAME = "anmelde_drossel.json"
# Die Kontenmodule uebergeben ihr ``DATA_DIR`` (``ordner``) – im Betrieb
# dasselbe ``data/``, in Pruefstaenden deren Sandkasten. Ohne Angabe gilt
# ``data/`` des Projekts.
STANDARD_ORDNER = PROJECT_ROOT / "data"
DATEI_MODUS = 0o640

FENSTER_S = 900          # je Auftraggeber
MAX = 5
MAX_ADMIN = 15
ZIEL_FENSTER_S = 1800    # je Zielkonto – AD-Beobachtungsfenster
ZIEL_MAX = 2             # unter der AD-Sperrgrenze (3)
DECKEL = 5000            # Eintraege je Tabelle, danach die aeltesten weg

# Wird von main.py gesetzt (``_is_admin_user``). Ohne Pruefer gilt die
# strengere Grenze – fail-closed.
admin_pruefer = None

_lock = threading.Lock()


class Gedrosselt(Exception):
    """Anmeldung abgewiesen, BEVOR ein Versuch den Server erreicht."""

    def __init__(self, minuten: int, grund: str):
        self.minuten = max(1, int(minuten))
        self.grund = grund   # "benutzer" | "ziel"
        super().__init__(text(self.minuten, grund))


def text(minuten: int, grund: str) -> str:
    if grund == "ziel":
        return ("Für dieses Anmeldekonto wurden zu viele ungeprüfte Anmeldungen "
                "versucht – zum Schutz vor einer Kontosperre bitte in %d Minuten "
                "erneut versuchen." % minuten)
    return ("Zu viele Anmeldungen mit neuen oder ungeprüften Zugangsdaten. "
            "Bitte in %d Minuten erneut versuchen." % minuten)


def norm(name: str) -> str:
    """Anmeldename ohne Domaene/UPN-Suffix, klein (EINE Regel: benutzername)."""
    try:
        from backend.benutzername import norm_login  # noqa: PLC0415
        return norm_login(name or "")
    except Exception:  # noqa: BLE001
        return (name or "").split("@")[0].split("\\")[-1].strip().lower()


def fremd(benutzer: str, ziel: str) -> bool:
    """Ist der getestete Anmeldename ein anderer als der eigene?"""
    z = norm(ziel)
    return bool(z) and z != norm(benutzer)


def _datei(ordner) -> Path:
    return Path(ordner or STANDARD_ORDNER) / DATEINAME


def _laden(datei: Path) -> dict:
    try:
        d = json.loads(datei.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"benutzer": {}, "ziel": {}}
    except Exception as e:  # noqa: BLE001
        # Unlesbar: mit leerer Tabelle weiter (sonst sperrte eine kaputte Datei
        # jede neue Anmeldung fuer immer). Beschreiben kann sie nur der Dienst;
        # sie steht in den Sperrlisten der Sandbox. Laut im Journal.
        print("[Drossel] Zaehlerdatei nicht lesbar (%s) – beginne neu"
              % type(e).__name__, flush=True)
        return {"benutzer": {}, "ziel": {}}
    if not isinstance(d, dict):
        return {"benutzer": {}, "ziel": {}}
    for t in ("benutzer", "ziel"):
        if not isinstance(d.get(t), dict):
            d[t] = {}
    return d


def _schreiben(datei: Path, d: dict) -> None:
    datei.parent.mkdir(parents=True, exist_ok=True)
    tmp = datei.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    try:
        os.chmod(tmp, DATEI_MODUS)
    except Exception:  # noqa: BLE001
        pass
    os.replace(tmp, datei)


def _frisch(liste, jetzt: float, fenster: int) -> list:
    out = []
    for z in liste if isinstance(liste, list) else []:
        try:
            z = float(z)
        except (TypeError, ValueError):
            continue
        if 0 <= jetzt - z < fenster:
            out.append(z)
    return out


def _deckeln(tab: dict) -> None:
    if len(tab) <= DECKEL:
        return
    for k in sorted(tab, key=lambda k: max(tab[k] or [0]))[: len(tab) - DECKEL]:
        tab.pop(k, None)


def _ist_admin(benutzer: str, admin) -> bool:
    if admin is not None:
        return bool(admin)
    if admin_pruefer is None:
        return False
    try:
        return bool(admin_pruefer(benutzer))
    except Exception:  # noqa: BLE001
        return False


def spur(art: str, benutzer: str, ergebnis: str, **details) -> None:
    """Sicherheitsereignis – NUR Metadaten."""
    try:
        from backend import sicherheits_log  # noqa: PLC0415
        sicherheits_log.ereignis(art, benutzer=norm(benutzer), ergebnis=ergebnis,
                                 **details)
    except Exception as e:  # noqa: BLE001
        print("[Drossel] Ereignis nicht protokolliert: %s" % type(e).__name__, flush=True)


def buchen(benutzer: str, bereich: str, ziel: str, *, kennwort: bool = False,
           admin: bool | None = None, anlass: str = "", ordner=None) -> None:
    """Eine Anmeldung mit unbewaehrten Daten buchen. Wirft ``Gedrosselt``.

    Gebucht wird VOR dem Versuch; ein abgewiesener Versuch zaehlt nicht mit
    (sonst verlaengerte jedes Nachfragen die Sperre)."""
    jetzt = time.time()
    wer = norm(benutzer)
    zk = norm(ziel)
    grenze = MAX_ADMIN if _ist_admin(benutzer, admin) else MAX
    datei = _datei(ordner)
    with _lock:
        d = _laden(datei)
        eigen = _frisch(d["benutzer"].get(wer), jetzt, FENSTER_S)
        zl = _frisch(d["ziel"].get(zk), jetzt, ZIEL_FENSTER_S) if zk else []
        grund = ""
        if len(eigen) >= grenze:
            grund, minuten = "benutzer", (FENSTER_S - (jetzt - eigen[0])) // 60 + 1
        elif zk and len(zl) >= ZIEL_MAX:
            grund, minuten = "ziel", (ZIEL_FENSTER_S - (jetzt - zl[0])) // 60 + 1
        if not grund:
            eigen.append(jetzt)
            d["benutzer"][wer] = eigen
            if zk:
                zl.append(jetzt)
                d["ziel"][zk] = zl
            _deckeln(d["benutzer"])
            _deckeln(d["ziel"])
            try:
                _schreiben(datei, d)
            except Exception as e:  # noqa: BLE001
                # Nicht buchbar = nicht anmelden (fail-closed).
                print("[Drossel] Zaehler nicht gespeichert: %s" % e, flush=True)
                raise Gedrosselt(1, "benutzer") from e
            return
    spur("anmeldung_gedrosselt", benutzer, "gedrosselt", bereich=bereich,
         ziel_konto=zk, fremdes_konto=fremd(benutzer, ziel),
         kennwort_eingegeben=bool(kennwort), grund=grund, anlass=anlass,
         grenze=grenze if grund == "benutzer" else ZIEL_MAX)
    raise Gedrosselt(int(minuten), grund)


def fehlschlag_nachbuchen(ziel: str, ordner=None) -> None:
    """Abgelehnte Anmeldung mit BEWAEHRTEN Daten am Zielkonto nachtragen.

    Vorher fragt fuer bewaehrte Daten niemand die Drossel (kein Schreiben je
    Lauf); die Domaene zaehlt den Fehlversuch aber mit. Wirft nie."""
    zk = norm(ziel)
    if not zk:
        return
    jetzt = time.time()
    datei = _datei(ordner)
    with _lock:
        d = _laden(datei)
        d["ziel"][zk] = _frisch(d["ziel"].get(zk), jetzt, ZIEL_FENSTER_S) + [jetzt]
        _deckeln(d["ziel"])
        try:
            _schreiben(datei, d)
        except Exception as e:  # noqa: BLE001
            print("[Drossel] Zaehler nicht gespeichert: %s" % e, flush=True)


def erfolg(ziel: str, ordner=None) -> None:
    """Anmeldung gelungen: Buchungen des Zielkontos verfallen (wie badPwdCount)."""
    zk = norm(ziel)
    if not zk:
        return
    datei = _datei(ordner)
    with _lock:
        d = _laden(datei)
        if d["ziel"].pop(zk, None) is None:
            return
        try:
            _schreiben(datei, d)
        except Exception as e:  # noqa: BLE001
            print("[Drossel] Zaehler nicht gespeichert: %s" % e, flush=True)


def fremder_name_gespeichert(benutzer: str, bereich: str, ziel: str) -> None:
    """Spur, wenn ein Zugang mit FREMDEM Anmeldenamen gespeichert wird."""
    if fremd(benutzer, ziel):
        spur("zugang_fremder_anmeldename", benutzer, "gespeichert",
             bereich=bereich, ziel_konto=norm(ziel))



def abdruck(bereich: str, name: str, teile) -> str:
    """Abdruck eines Zugangs: Anmeldename + VERSCHLUESSELTE Geheimnisse (bzw. die
    Kennung einer Kachel-Anmeldung) – nie ein Hash des Klartexts. Ein neu
    gespeichertes Kennwort ergibt einen neuen Abdruck (Fernet ist je
    Verschluesselung anders)."""
    import hashlib  # noqa: PLC0415
    roh = "|".join([bereich, norm(name)] + [str(t or "") for t in teile])
    return hashlib.sha256(roh.encode("utf-8")).hexdigest()


def bewaehrt_nach(k: dict, aktuell: str, hat_geheimnis: bool) -> bool:
    """Gemeinsame Regel der Kontenmodule: bewaehrt = der beim letzten Erfolg
    vermerkte Abdruck ist der heutige. Altbestand ohne Vermerk (vor R3): der
    letzte Erfolg liegt NACH der letzten Aenderung, seitdem kein Fehler."""
    if not hat_geheimnis:
        return False
    if "erfolg_abdruck" in k:
        return bool(k.get("erfolg_abdruck")) and k.get("erfolg_abdruck") == aktuell
    erfolg_ts = int(k.get("letzter_erfolg", 0) or 0)
    return (erfolg_ts > 0 and erfolg_ts >= int(k.get("geaendert", 0) or 0)
            and not int(k.get("anmeldefehler", 0) or 0)
            and not (k.get("letzter_fehler") or "").strip())


class Wache:
    """Haengt an einem Client: bucht VOR dem ersten Netzzugriff einmal (nur bei
    unbewaehrten Daten) und meldet Erfolg (einmal) bzw. Fehler (jedes Mal) an
    das Kontenmodul. So zaehlt nur eine echte Anmeldung – eine Statusseite,
    die den Zugang nur AUFLOEST, bucht nichts."""

    def __init__(self, benutzer: str, bereich: str, ziel: str, *, buchen: bool,
                 bei_erfolg=None, bei_fehler=None, anlass: str = "gespeichert",
                 ordner=None):
        self.benutzer, self.bereich, self.ziel = benutzer, bereich, ziel
        self.ordner = ordner
        self.anlass = anlass
        self._offen = bool(buchen)
        self._bei_erfolg, self._bei_fehler = bei_erfolg, bei_fehler
        self._erfolg_gemeldet = False

    def vor(self) -> None:
        """Wirft ``Gedrosselt``."""
        if self._offen:
            buchen(self.benutzer, self.bereich, self.ziel, anlass=self.anlass,
                   ordner=self.ordner)
            self._offen = False

    def erfolg(self) -> None:
        if self._erfolg_gemeldet:
            return
        self._erfolg_gemeldet = True
        try:
            erfolg(self.ziel, self.ordner)
            if self._bei_erfolg:
                self._bei_erfolg()
        except Exception as e:  # noqa: BLE001
            print("[Drossel] Erfolg nicht vermerkt: %s" % type(e).__name__, flush=True)

    def fehler(self, fehler: Exception) -> None:
        if not self._bei_fehler:
            return
        try:
            self._bei_fehler(fehler)
        except Exception as e:  # noqa: BLE001
            print("[Drossel] Fehler nicht vermerkt: %s" % type(e).__name__, flush=True)
