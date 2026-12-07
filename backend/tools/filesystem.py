"""Dateisystem Tool – Dateien lesen, schreiben, auflisten."""

import os
from pathlib import Path

from backend import pfad_sicher
from backend.tools.base import BaseTool


class FileSystemTool(BaseTool):
    """Liest, schreibt und listet Dateien/Verzeichnisse auf."""

    # Deckel fuer ``copy``: eine Arbeitskopie, kein Weg fuer ganze Archive.
    KOPIE_MAX_BYTES = 200 * 1024 * 1024

    @property
    def name(self) -> str:
        return "filesystem"

    @property
    def description(self) -> str:
        return (
            "Dateisystem-Operationen. Aktionen: "
            "'read' – Datei lesen (gibt Inhalt zurück). "
            "'write' – Datei schreiben (erstellt/überschreibt). "
            "'append' – Text an Datei anhängen. "
            "'list' – Verzeichnisinhalt auflisten. "
            "'exists' – Prüfen ob Datei/Verzeichnis existiert. "
            "'mkdir' – Verzeichnis erstellen. "
            "'copy' – Datei von 'path' nach 'target' kopieren, z.B. eine Wissensdatei "
            "als Arbeitskopie nach /tmp, damit die Shell sie verarbeiten kann "
            "(Wissensordner sind in der Shell nicht sichtbar)."
        )

    def parameters_schema(self) -> dict:
        return {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": "Aktion: read, write, append, list, exists, mkdir, copy",
                },
                "target": {
                    "type": "STRING",
                    "description": "Zielpfad für copy (im Arbeitsbereich, z.B. /tmp/kopie.xlsx)",
                },
                "path": {
                    "type": "STRING",
                    "description": "Pfad zur Datei oder zum Verzeichnis",
                },
                "content": {
                    "type": "STRING",
                    "description": "Inhalt zum Schreiben (für write/append)",
                },
            },
            "required": ["action", "path"],
        }

    @staticmethod
    def _claim(p: Path) -> None:
        """Selbst geschriebene Datei in data/documents dem Benutzer zuordnen.

        Die Eigentuemer-Schranke ist fail-closed: ohne Eintrag waere eine gerade
        selbst geschriebene Datei fuer den Schreiber sofort wieder unsichtbar.
        """
        try:
            from backend import documents as _documents, sandbox as _sbx
            u = _sbx.tool_user()
            if u and p.resolve().parent == _sbx.DOCS_ROOT:
                _documents.register_upload(p.name, u)
        except Exception:
            pass

    @staticmethod
    def _schreibe(p: Path, text: str, anhaengen: bool) -> None:
        """Schreibt – und ERSETZT eine Datei, die der Shell-Seite gehoert.

        WARUM DAS NOETIG IST (Vorfall 2026-09-03, ECHT): im Arbeitsverzeichnis
        eines Benutzers schreiben ZWEI Identitaeten – die Shell als
        ``jarvis_sandbox*``, dieses Werkzeug als Dienstbenutzer. Eine vorhandene
        Datei zu ueberschreiben verlangt Schreibrecht auf der DATEI; das
        Verzeichnis-Bit hilft dabei nicht. Gemeldet wurde deshalb ein blankes
        "Zugriff verweigert: /tmp/jarvis-arbeit/<kennung>/firewall_chart.py" –
        ein EACCES, der wie eine Sicherheitsentscheidung aussieht, waehrend die
        Datei dem Benutzer selbst gehoert und nur ein Shell-Schritt davor sie
        angelegt hat.

        ``ARBEIT_MODUS``/``umask 002`` beseitigen die Ursache fuer NEUE Dateien.
        Dieser Zweig ist das Netz fuer den Altbestand: nach einem Deploy liegen
        genau die 0644-Dateien der letzten Stunden noch da – und das
        Arbeitsverzeichnis haengt am Benutzer, nicht am Lauf.

        Ersetzen ist ueber das VERZEICHNIS erlaubt (0770, Dienstgruppe), also
        ``unlink`` + neu anlegen. Beim Anhaengen wird der alte Inhalt vorher
        gelesen – lesen darf der Dienst immer.

        **Nur im Arbeitsverzeichnis** (``lauf_tmp.im_lauf``): sonst waere das ein
        allgemeiner "loesche, was du nicht ueberschreiben darfst"-Mechanismus.
        Dass der Pfad ueberhaupt hierher kommt, hat ``authorize_fs`` entschieden –
        seit demselben Tag prueft es auch beim Schreiben, dass der Arbeitsbereich
        dem Benutzer gehoert.
        """
        try:
            pfad_sicher.schreiben(p, text.encode("utf-8"), anhaengen)
        except pfad_sicher.VerweisImPfad:
            raise                 # kein Rechteproblem: hier wird nichts ersetzt
        except PermissionError:
            from backend import lauf_tmp as _lt
            if not (p.is_file() and _lt.im_lauf(p)):
                raise
            alt = ""
            if anhaengen:
                try:
                    alt = pfad_sicher.lesen(p).decode("utf-8", errors="replace")
                except OSError:
                    raise                       # nicht lesbar -> nichts erfinden
            pfad_sicher.entfernen(p)
            pfad_sicher.schreiben(p, (alt + text).encode("utf-8"))
            print(f"[FS] {p} gehoerte der Shell-Seite – ersetzt", flush=True)
        # Beide Seiten sollen die Datei anfassen koennen: das Backend hat gerade
        # mit umask 022 geschrieben, der Sandbox-Benutzer ist in keiner
        # gemeinsamen Gruppe. Ohne diesen Schritt scheitert `>> /tmp/daten.csv`
        # im Lauf an einer Datei, die das Modell selbst angelegt hat.
        try:
            from backend import lauf_tmp as _lt
            _lt.im_lauf_freigeben(p)
        except Exception:  # noqa: BLE001
            pass

    async def execute(
        self,
        action: str,
        path: str,
        content: str | None = None,
        **kwargs,
    ) -> str:
        """Dateisystem-Operation ausführen."""
        # Geoeffnet wird ueber ``pfad_sicher``: keinem Verweis folgen. Fuer einen
        # Domain-Benutzer hat der Dispatch den Pfad schon aufgeloest und GENAU
        # DIESEN freigegeben – hier noch einmal aufzuloesen hiesse, einem
        # Verweis zu folgen, der seitdem hineingetauscht wurde. Administratoren
        # duerfen Verweise benutzen, fuer sie wird hier aufgeloest.
        from backend import sandbox as _sbx
        p = Path(path).expanduser()
        p = Path(os.path.abspath(p)) if _sbx.tool_user() else p.resolve()
        # ⚠ WARUM (DEV 2026-10-25): ein abgeschnittener Werkzeugaufruf (270.000
        # Zeichen CSV sollten als `content` wiederholt werden) kam OHNE `content`
        # an – `write` legte eine 0-Byte-Datei an und meldete "✅ … (0 Zeichen)".
        # Ein FEHLENDES Feld ist kein leerer Inhalt; ausdruecklich "" bleibt erlaubt.
        if action in ("write", "append") and content is None:
            return ("❌ 'content' fehlt – es wurde nichts geschrieben. Wahrscheinlich war "
                    "der Inhalt zu lang für einen einzelnen Aufruf. Große Daten nicht "
                    "abschreiben: liegt das Ergebnis schon als Datei vor, diese benutzen "
                    "bzw. per Skript erzeugen.")
        if content is None:
            content = ""

        try:
            if action == "read":
                if not p.exists():
                    return f"Datei nicht gefunden: {p}"
                if p.is_dir():
                    return f"{p} ist ein Verzeichnis, nicht eine Datei"
                BINARY_EXTENSIONS = {".docx", ".doc", ".pdf", ".xlsx", ".xls", ".pptx", ".ppt", ".odt", ".ods", ".odp", ".zip", ".tar", ".gz", ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".mp3", ".mp4", ".wav"}
                if p.suffix.lower() in BINARY_EXTENSIONS:
                    return f"❌ '{p.name}' ist eine Binärdatei ({p.suffix}) und kann nicht direkt gelesen werden. Für Dokumentinhalte knowledge_search verwenden – der Inhalt ist dort bereits korrekt geparst."
                text = pfad_sicher.lesen(p).decode("utf-8", errors="replace")
                text = text.replace("\r\n", "\n").replace("\r", "\n")
                if len(text) > 10000:
                    return text[:10000] + f"\n\n... (gekürzt, {len(text)} Zeichen gesamt)"
                return text

            elif action == "write":
                self._schreibe(p, content, anhaengen=False)
                self._claim(p)
                return f"✅ Datei geschrieben: {p} ({len(content)} Zeichen)"

            elif action == "append":
                self._schreibe(p, content, anhaengen=True)
                self._claim(p)
                return f"✅ An Datei angehängt: {p}"

            elif action == "list":
                if not p.exists():
                    return f"Verzeichnis nicht gefunden: {p}"
                if not p.is_dir():
                    return f"{p} ist kein Verzeichnis"

                entries = []
                verborgen = 0
                for name, ist_ordner, groesse in pfad_sicher.auflisten(p):
                    # Eigentuemer-Schranke: in data/documents liegen die Ergebnis-
                    # und Anhangsdateien ALLER Benutzer. Ein Domain-Benutzer sah
                    # hier bis 2026-07-28 fremde Dateinamen (Jira-Exporte,
                    # Angebote). Die Entscheidung trifft backend/sandbox.py.
                    if not _sbx.may_list_entry(p, name):
                        verborgen += 1
                        continue
                    prefix = "📁" if ist_ordner else "📄"
                    size = ""
                    if groesse is not None:
                        s = groesse
                        if s < 1024:
                            size = f" ({s} B)"
                        elif s < 1024 * 1024:
                            size = f" ({s / 1024:.1f} KB)"
                        else:
                            size = f" ({s / (1024 * 1024):.1f} MB)"
                    entries.append(f"{prefix} {name}{size}")

                # Die Zahl der ausgeblendeten Einträge nennen, aber KEINE Namen:
                # sonst wüsste das Modell wieder, dass fremde Dateien existieren.
                # Der Hinweis verhindert, dass es eine gefilterte Liste für
                # vollständig hält und daraus falsche Schlüsse zieht.
                rest = (f"\n({verborgen} Datei(en) anderer Benutzer ausgeblendet)"
                        if verborgen else "")
                if not entries:
                    return f"(Verzeichnis ist leer: {p}){rest}"
                return "\n".join(entries) + rest

            elif action == "exists":
                if p.exists():
                    kind = "Verzeichnis" if p.is_dir() else "Datei"
                    return f"✅ Existiert ({kind}): {p}"
                return f"❌ Existiert nicht: {p}"

            elif action == "mkdir":
                pfad_sicher.ordner_anlegen(p)
                return f"✅ Verzeichnis erstellt: {p}"

            elif action == "copy":
                # Seit 2026-12-01 sieht die Shell keine Wissensordner mehr
                # (lauf_tmp.WISSEN_ORTE). Dieser Weg bringt eine Datei, deren
                # LESEN der Dispatch per authorize_fs freigegeben hat, als
                # Arbeitskopie an einen Ort, dessen SCHREIBEN er ebenfalls
                # freigegeben hat (/tmp bzw. data/documents).
                ziel_roh = str(kwargs.get("target") or "").strip()
                if not ziel_roh:
                    return "❌ 'target' fehlt – wohin soll kopiert werden (z.B. /tmp/kopie.xlsx)?"
                if not p.is_file():
                    return f"Datei nicht gefunden: {p}"
                ziel = Path(ziel_roh).expanduser()
                ziel = Path(os.path.abspath(ziel)) if _sbx.tool_user() else ziel.resolve()
                if ziel.is_dir():
                    ziel = ziel / p.name
                    # Der Dispatch hat nur ``target`` (das Verzeichnis) freigegeben;
                    # geschrieben wird ``target/<name>`` – das ENDGUELTIGE Ziel
                    # braucht dieselbe Freigabe. Sonst ueberschrieb `copy` mit
                    # data/documents als Ziel eine fremde Datei gleichen Namens
                    # (Mythos P10, 2026-12-07).
                    if _sbx.tool_user():
                        _ok, _warum = _sbx.authorize_fs("write", str(ziel))
                        if not _ok:
                            return f"❌ Zugriff verweigert: {_warum}."
                if p.stat().st_size > self.KOPIE_MAX_BYTES:
                    return (f"❌ '{p.name}' ist größer als {self.KOPIE_MAX_BYTES // (1024 * 1024)} MB "
                            "und wird nicht kopiert.")
                pfad_sicher.kopieren(p, ziel)
                try:
                    from backend import lauf_tmp as _lt
                    _lt.im_lauf_freigeben(ziel)
                    # EINGABE, kein Ergebnis: sonst verschoebe die Auslieferung
                    # die Kopie nach data/documents (Vorfall 2026-11-09).
                    _lt.eingabe_merken(ziel)
                except Exception:  # noqa: BLE001
                    pass
                self._claim(ziel)
                return f"✅ Kopiert: {p.name} -> {ziel_roh}"

            else:
                return f"Unbekannte Aktion: {action}"

        except PermissionError as e:
            # Kein Policy-Verbot, sondern das Betriebssystem – das muss die
            # Meldung sagen. "Zugriff verweigert" allein hat auf ECHT die Suche
            # in die falsche Richtung geschickt (vermutete Sandbox-Regel), und
            # das Modell wich auf einen anderen Weg aus statt den Pfad zu aendern.
            return (f"❌ Dateisystem-Fehler (keine Berechtigung) bei {p}: {e.strerror}. "
                    "Das ist keine Sicherheitssperre – die Datei gehört einem anderen "
                    "Systemkonto. Versuche einen anderen Dateinamen.")
        except Exception as e:
            return f"Fehler: {str(e)}"
