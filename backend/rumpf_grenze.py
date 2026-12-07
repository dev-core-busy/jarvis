"""Groesse und Plattenplatz fuer Upload-Ruempfe NACH der Anmeldung (Befund N3, Teil 2).

Teil 1 (``zugang_regel``) weist einen Upload ohne Nachweis ab, bevor ein Byte
gelesen ist. Danach las FastAPI den Rumpf eines ANGEMELDETEN Kontos weiter
ohne Grenze in den Temp-Ordner (Starlette spoolt jede Datei ab 1 MB nach
``tempfile.gettempdir()``) – die Grenzen der Endpunkte griffen erst, nachdem
alles auf der Platte lag. Diese Schicht laeuft fuer dieselben Routen (Rumpf
vor den Dependencies) und haelt zwei Grenzen waehrend des Empfangs:

* **feste Grenze je Route** – dieselbe Zahl, die der Endpunkt selbst prueft,
  plus Aufschlag fuer die Multipart-Koepfe (Tabelle ``_RUMPF_GRENZEN`` in
  main.py). Angekuendigte Laenge darueber → 413 ohne zu lesen; ohne oder mit
  falscher Ankuendigung wird gezaehlt und beim Ueberschreiten abgebrochen.
* **Plattenplatz** – fuer JEDE dieser Routen, auch die bewusst unbegrenzten
  (Wissens-Upload fuer Editoren, SQL-Schema, Muster-Archive): nach dem Upload
  muessen im Temp-Ordner noch ``RESERVE`` Byte frei bleiben, abzueglich dessen,
  was gleichzeitig laufende Uploads noch angekuendigt haben. Sonst 507.
  ⚠ Eine Ankuendigung ist eine BEHAUPTUNG (Mythos P19, 2026-12-07): 48 GB
  angekuendigt und nichts gesendet liessen jeden fremden Upload mit 507
  scheitern. Ein anderer Upload belegt deshalb hoechstens, was er schon
  GESENDET hat, plus ``VORSCHUSS`` – die Belegung waechst nur, solange Daten
  fliessen. Damit der Platz trotzdem haelt, prueft jeder Upload alle
  ``PLATZ_PRUEF_ABSTAND`` Byte nach, ob sein REST noch passt.
  Eine feste Zahl fuer die unbegrenzten Routen waere eine neue
  Produktentscheidung; der Platz-Deckel verhindert nur, dass die Platte voll
  laeuft.

Beim Abbruch bekommt die Anwendung ``http.disconnect`` (Starlette bricht das
Einlesen ab und raeumt die Zwischendateien weg), ihre eigene Antwort wird
verworfen und stattdessen 413/507 gesendet.
"""
from __future__ import annotations

import json
import shutil
import tempfile

MB = 1024 * 1024
RESERVE = 2 * 1024 * MB            # wie MUSTER_UPLOAD_MIN_FREI / SQL_UPLOAD_MIN_FREI
AUFSCHLAG_FEST = MB                 # Koepfe, Formularfelder, Grenzzeilen
AUFSCHLAG_JE_DATEI = 64 * 1024
PLATZ_PRUEF_ABSTAND = 8 * MB        # waehrend des Empfangs: so oft den Platz nachsehen
VORSCHUSS = 64 * MB                 # so viel belegt eine Ankuendigung ueber das Gesendete hinaus

ZU_GROSS = "Die Anfrage ist zu groß (höchstens {} MB)."
ZU_WENIG_PLATZ = "Zu wenig freier Speicher auf dem Server für diesen Upload."


def aufschlag(dateien: int = 1) -> int:
    """Multipart-Aufschlag fuer ``dateien`` Dateiteile."""
    return AUFSCHLAG_FEST + max(1, int(dateien)) * AUFSCHLAG_JE_DATEI


class PlatzBuch:
    """Was laufende Uploads noch angekuendigt haben (ein Prozess, eine Schleife).

    ``frei`` und ``ort`` sind einstellbar, damit der Waechter den Platz
    vorgeben kann, ohne die Platte zu fuellen.
    """

    def __init__(self, ort=tempfile.gettempdir, frei=None, reserve: int = RESERVE):
        self._ort = ort
        self._frei = frei or (lambda pfad: shutil.disk_usage(pfad).free)
        self.reserve = reserve
        self._offen: dict = {}          # Schluessel -> [angekuendigt, empfangen]
        self._naechster = 0

    def anmelden(self, angekuendigt: int) -> int:
        self._naechster += 1
        self._offen[self._naechster] = [max(0, int(angekuendigt)), 0]
        return self._naechster

    def empfangen(self, schluessel: int, n: int) -> None:
        e = self._offen.get(schluessel)
        if e is not None:
            e[1] += n

    def abmelden(self, schluessel: int) -> None:
        self._offen.pop(schluessel, None)

    def _fremd_offen(self, schluessel: int) -> int:
        """Was die ANDEREN Uploads noch belegen: der Rest ihrer Ankuendigung, aber
        hoechstens so viel, wie sie schon gesendet haben, plus ``VORSCHUSS`` (P19)."""
        return sum(max(0, min(a - e, e + VORSCHUSS)) for k, (a, e) in self._offen.items()
                   if k != schluessel)

    def reicht(self, schluessel: int, noch: int) -> bool:
        """Bleiben nach ``noch`` weiteren Byte die Reserve und die Ankuendigungen
        der anderen Uploads frei? Ein Fehler beim Nachsehen gilt als "reicht" –
        der Platz-Deckel ist ein Schutz gegen Vollaufen, kein Grund, jeden
        Upload zu sperren, wenn ``statvfs`` einmal scheitert."""
        try:
            frei = self._frei(self._ort())
        except Exception as e:  # noqa: BLE001
            print(f"[Upload] Freier Platz nicht messbar ({e}) – Platz-Deckel aus", flush=True)
            return True
        return frei - self.reserve - self._fremd_offen(schluessel) >= max(0, noch)


BUCH = PlatzBuch()


async def _antwort(send, status: int, text: str) -> None:
    body = json.dumps({"success": False, "ok": False, "error": text, "detail": text},
                      ensure_ascii=False).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode()),
                            (b"connection", b"close")]})
    await send({"type": "http.response.body", "body": body})


def _text_zu_gross(grenze: int) -> str:
    return ZU_GROSS.format(max(1, -(-grenze // MB)))


async def deckeln(app, scope, receive, send, grenze: "int | None",
                  buch: "PlatzBuch | None" = None) -> None:
    """``app`` mit gedeckeltem Rumpf aufrufen (``grenze=None``: nur Platz)."""
    buch = buch or BUCH
    laenge = None
    for name, wert in scope.get("headers") or ():
        if name == b"content-length":
            try:
                laenge = int(wert)
            except ValueError:
                laenge = None
                if grenze is not None:
                    # Unlesbare Ankuendigung: wie RumpfDeckel – lieber abweisen
                    await _antwort(send, 413, _text_zu_gross(grenze))
                    return
    if grenze is not None and laenge is not None and laenge > grenze:
        await _antwort(send, 413, _text_zu_gross(grenze))
        return
    schluessel = buch.anmelden(laenge or 0)
    try:
        if laenge is not None and not buch.reicht(schluessel, laenge):
            print(f"[Upload] {scope.get('path', '')}: {laenge} Byte angekuendigt, "
                  "zu wenig Platz im Temp-Ordner – 507", flush=True)
            await _antwort(send, 507, ZU_WENIG_PLATZ)
            return
        z = {"n": 0, "seit": 0, "verstoss": None, "gestartet": False}

        async def empfang():
            if z["verstoss"]:
                return {"type": "http.disconnect"}
            m = await receive()
            if m.get("type") == "http.request":
                b = len(m.get("body", b""))
                z["n"] += b
                z["seit"] += b
                buch.empfangen(schluessel, b)
                if grenze is not None and z["n"] > grenze:
                    z["verstoss"] = (413, _text_zu_gross(grenze))
                    return {"type": "http.disconnect"}
                if z["seit"] >= PLATZ_PRUEF_ABSTAND:
                    # Auch MIT Ankuendigung (P19): die Belegung der anderen waechst
                    # erst mit ihren Daten – passt der eigene Rest noch?
                    z["seit"] = 0
                    rest = 0 if laenge is None or z["n"] > laenge else laenge - z["n"]
                    if not buch.reicht(schluessel, rest):
                        print(f"[Upload] {scope.get('path', '')}: Temp-Ordner unter der Reserve "
                              f"nach {z['n']} Byte – abgebrochen (507)", flush=True)
                        z["verstoss"] = (507, ZU_WENIG_PLATZ)
                        return {"type": "http.disconnect"}
            return m

        async def senden(m):
            if z["verstoss"]:
                return                  # Antwort der Anwendung verwerfen, unsere folgt
            if m.get("type") == "http.response.start":
                z["gestartet"] = True
            await send(m)

        try:
            await app(scope, empfang, senden)
        except Exception:
            if not z["verstoss"]:
                raise
        if z["verstoss"] and not z["gestartet"]:
            await _antwort(send, *z["verstoss"])
    finally:
        buch.abmelden(schluessel)
