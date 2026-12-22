#!/usr/bin/env python3
"""Gegenprobe zu test_ausgang_broker.py: beisst der Waechter?

Jede Verfaelschung trifft eine KOPIE von backend/broker/ausgang.py,
backend/broker/meta.py oder deploy/security/ausgang.sh; der Waechter laeuft gegen
die Kopie (JARVIS_AUSGANG_BROKER_PRUEFLING / JARVIS_AUSGANG_META_PRUEFLING /
JARVIS_AUSGANG_PRUEFLING) und muss mit
Exit 1 rot werden. Die Repo-Dateien werden nie angefasst.
Vorher muss der Basislauf gruen sein – sonst ist keine Gegenprobe deutbar.
Exit 0 = jede Verfaelschung erkannt, 1 = mindestens eine nicht, 2 = konnte nicht laufen.
"""
# Schreibschutz: kein Zurueckschreiben ueber fremde Aenderungen (Pflicht fuer
# jeden Harness). Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
AUSGANG = REPO / "backend" / "broker" / "ausgang.py"
META = REPO / "backend" / "broker" / "meta.py"
SKRIPT = REPO / "deploy" / "security" / "ausgang.sh"
WAECHTER = REPO / "tests" / "test_ausgang_broker.py"
VARIABLE = {AUSGANG: "JARVIS_AUSGANG_BROKER_PRUEFLING", META: "JARVIS_AUSGANG_META_PRUEFLING",
            SKRIPT: "JARVIS_AUSGANG_PRUEFLING"}

# (Datei, Name, alt, neu)
VERFAELSCHUNGEN = [
    (AUSGANG, "Speichern ohne Pruefung",
     '    probe = pruefen(text)\n    if not probe.get("ok"):\n        return probe\n',
     '    probe = {"ok": True, "text": _normieren(text) or ""}\n'),
    (AUSGANG, "kein Zurueckschreiben nach Fehlschlag", '            _schreiben(KONF, alt)\n', '            pass\n'),
    (AUSGANG, "neue Datei bleibt nach Fehlschlag", '                KONF.unlink()\n', '                pass\n'),
    (AUSGANG, "Datei 0644 statt 0600", 'os.O_TRUNC, 0o600)', 'os.O_TRUNC, 0o644)'),
    (AUSGANG, "keine Groessengrenze",
     'if len(text) > MAX_ZEICHEN or text.count("\\n") > MAX_ZEILEN or "\\x00" in text:', 'if False:'),
    (AUSGANG, "verworfen und aufgezeichnet vermischt",
     'art = "drop" if "nft-aus-drop:" in z else ("frei" if "nft-aus-frei:" in z else "")',
     'art = "frei" if "nft-aus-" in z else ""'),
    (AUSGANG, "seltenste zuerst", 'key=lambda e: (-e["anzahl"], -e["zuletzt"])', 'key=lambda e: (e["anzahl"], -e["zuletzt"])'),
    (AUSGANG, "unlesbares Protokoll gilt als leer",
     '    if r.returncode not in (0, 1):\n        return [], False\n', '    if r.returncode not in (0, 1):\n        return [], True\n'),
    (AUSGANG, "Zeitraum ungedeckelt", 'max(1, min(MAX_STUNDEN, int(stunden)))', 'max(1, int(stunden))'),
    (AUSGANG, "Protokoll nur des laufenden Starts", '["journalctl", "_TRANSPORT=kernel",', '["journalctl", "-k",'),
    (AUSGANG, "Kontoname fehlt", '"benutzer": _name(uid) if uid else "",', '"benutzer": "",'),
    (AUSGANG, "gefragte Namen fehlen", '        t["namen"] = gefragt.namen(t["ziel"])\n', '        t["namen"] = []\n'),
    (AUSGANG, "Adressen zum Namen fehlen", 'erg["aufgeloest"] = _aufgeloest(erg["freigaben"])', 'erg["aufgeloest"] = {}'),
    (AUSGANG, "Grossschreibung findet die Menge nicht", 'name = z.lower().rstrip(".")', 'name = z'),
    (AUSGANG, "unlesbare Mengen werfen", '    except Exception:  # noqa: BLE001\n        return {}\n    aus = {}', '    except KeyError:\n        return {}\n    aus = {}'),
    (AUSGANG, "stehender Dienst gilt als laufend", '.stdout.strip() == "active"', '.stdout.strip() != ""'),
    # Liste leeren (2026-12-06)
    (AUSGANG, "geleert: Feinfilter je Zeile fehlt", '        if seit and ts <= seit:\n            continue\n', ''),
    (AUSGANG, "geleert: Abfrage ab dem Zeitraum statt ab dem Leeren",
     'ab = f"@{int(seit)}" if seit > time.time() - stunden * 3600 else f"-{stunden}h"', 'ab = f"-{stunden}h"'),
    (AUSGANG, "geleert: Leeren vor dem Zeitraum verengt die Abfrage",
     'ab = f"@{int(seit)}" if seit > time.time() - stunden * 3600 else f"-{stunden}h"',
     'ab = f"@{int(seit)}" if seit else f"-{stunden}h"'),
    (AUSGANG, "geleert: nicht bestaetigt", '"skript": SKRIPT.is_file(), "seit": seit}', '"skript": SKRIPT.is_file()}'),
    (AUSGANG, "geleert: unbrauchbarer Zeitpunkt gilt", 'return seit if seit > 0 and seit == seit and seit < 1e11 else 0.0', 'return seit'),
    # Blockaden (2026-12-06)
    (AUSGANG, "Blockaden nicht gelesen", 'if len(t) == 5 and t[0] in ("erlaube", "blockiere"):', 'if len(t) == 5 and t[0] == "erlaube":'),
    (AUSGANG, "Blockaden als Freigaben gelesen", '(liste if t[0] == "erlaube" else blockaden).append(', '(liste).append('),
    (AUSGANG, "Blockaden nicht gemeldet", '"freigaben": liste, "blockaden": blockaden}', '"freigaben": liste}'),
    (AUSGANG, "Blockaderegeln nicht gezaehlt", '"blockaden": r.stdout.count(" drop comment ")}', '"blockaden": 0}'),
    (META, "geleert: Zeitpunkt nicht weitergereicht",
     'ausgang.status(args.get("stunden", ausgang.STUNDEN_VORGABE), args.get("seit"))',
     'ausgang.status(args.get("stunden", ausgang.STUNDEN_VORGABE))'),
    (SKRIPT, "bekannte Adressen gehen beim Laden verloren", '--elemente "$neu" >> "$voll"', '--elemente "$neu" > /dev/null'),
    (SKRIPT, "gespeichert wird der Satz MIT Adressen", '    mv -f "$neu" "$ABLAGE"\n', '    cp "$voll" "$ABLAGE"; rm -f "$neu"\n'),
    (SKRIPT, "Rest neben der Konfiguration", '    rm -f "$voll"\n    _namen_dienst', '    _namen_dienst'),
    (SKRIPT, "Dienst fuer Namen wird nicht gestartet", '        systemctl restart "$NAMEN_UNIT"\n', '        true\n'),
    (SKRIPT, "jedes Speichern startet den Dienst neu", 'if (( geaendert == 0 )) && systemctl', 'if false && systemctl'),
    (SKRIPT, "Ausschalten laesst den Dienst laufen", '    systemctl disable --now "$NAMEN_UNIT" >/dev/null 2>&1 || true\n', ''),
    # Umbenennen jarvis-ausgang-namen -> ausgangsfilter (2026-12-08)
    (AUSGANG, "Status fragt den alten Namen", 'NAMEN_UNIT = "ausgangsfilter.service"', 'NAMEN_UNIT = "jarvis-ausgang-namen.service"'),
    (SKRIPT, "alter Dienst wird nicht angehalten",
     '    systemctl disable --now "$NAMEN_UNIT_ALT" >/dev/null 2>&1 || true\n    rm -f "$UNIT_DIR/$NAMEN_UNIT_ALT"\n',
     '    rm -f "$UNIT_DIR/$NAMEN_UNIT_ALT"\n'),
    (SKRIPT, "Speichern laesst den alten Dienst laufen", '    local geaendert=0\n    _alten_namen_abloesen\n', '    local geaendert=0\n'),
    (SKRIPT, "Umbenennen startet den neuen Dienst nicht", '    if [[ -f "$ABLAGE" ]]; then\n        _namen_dienst', '    if false; then\n        _namen_dienst'),
    (SKRIPT, "Umbenennen richtet ohne Filter ein", '    if [[ -f "$ABLAGE" ]]; then\n        _namen_dienst', '    if true; then\n        _namen_dienst'),
    (SKRIPT, "Ausschalten laesst die alte Einheit liegen", '"$UNIT_DIR/$NAMEN_UNIT" "$UNIT_DIR/$NAMEN_UNIT_ALT" "$ABLAGE"', '"$UNIT_DIR/$NAMEN_UNIT" "$ABLAGE"'),
    (SKRIPT, "Vorlage der Einheit fuer AIDE nicht auffindbar", '    if _einheit "$NAMEN_UNIT" <<NAMENTEXT\n', '    if _einheit "$NAMEN_UNIT" <<NAMENTEXT && true\n'),
    (META, "Speichern ohne Code",
     '        if aktion != "warnung_zuruecksetzen":\n            fehler = _nachweis(args, by, op, audit_key, peer)\n            if fehler:\n                return fehler\n        from backend import ueberwachung',
     '        if aktion == "entfernen":\n            fehler = _nachweis(args, by, op, audit_key, peer)\n            if fehler:\n                return fehler\n        from backend import ueberwachung'),
    (META, "Entfernen ohne Code",
     '        if aktion != "warnung_zuruecksetzen":\n            fehler = _nachweis(args, by, op, audit_key, peer)\n            if fehler:\n                return fehler\n        from backend import ueberwachung',
     '        if aktion == "speichern":\n            fehler = _nachweis(args, by, op, audit_key, peer)\n            if fehler:\n                return fehler\n        from backend import ueberwachung'),
    (META, "Zuruecksetzen verlangt wieder den Code",
     '        if aktion != "warnung_zuruecksetzen":\n            fehler = _nachweis(args, by, op, audit_key, peer)\n            if fehler:\n                return fehler\n        from backend import ueberwachung',
     '        if True:\n            fehler = _nachweis(args, by, op, audit_key, peer)\n            if fehler:\n                return fehler\n        from backend import ueberwachung'),
    (META, "Speichern laesst die Warnung stehen",
     '            if erg.get("ok"):\n                # Die Warnung', '            if False:\n                # Die Warnung'),
    (META, "auch gescheitertes Speichern nimmt die Warnung weg",
     '            if erg.get("ok"):\n                # Die Warnung', '            if True:\n                # Die Warnung'),
    (META, "Anzahl behauptet, obwohl nichts zurueckgesetzt wurde",
     '                    if weg.get("ok"):\n', '                    if True:\n'),
    (SKRIPT, "Unit nur aktiviert, nicht gestartet", '    systemctl start "$UNIT" >/dev/null 2>&1 \\\n', '    true \\\n'),
    (SKRIPT, "Start vor daemon-reload", '    systemctl daemon-reload\n    systemctl enable "$UNIT" >/dev/null 2>&1\n',
     '    systemctl enable "$UNIT" >/dev/null 2>&1\n'),
    (SKRIPT, "gescheiterter Start bricht das Speichern ab", '        || echo "WARNUNG: $UNIT liess', '        || fehler "$UNIT liess'),
    (SKRIPT, "gescheiterter Start bleibt stumm", '        || echo "WARNUNG: $UNIT liess', '        || true "WARNUNG: $UNIT liess'),
    (META, "kein Audit",
     '        policy.audit(by, op, audit_key, "executed" if erg.get("ok") else "fehler",\n                     rc=erg.get("rc"), detail=str(erg.get("meldung", ""))[:200], peer=peer)\n        return erg\n    # ── GRUB-Kennwort',
     '        return erg\n    # ── GRUB-Kennwort'),
]


def lauf(env_extra):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **env_extra)
    p = subprocess.run([sys.executable, str(WAECHTER)], capture_output=True, text=True, timeout=600, env=env)
    return p.returncode, p.stdout


def main():
    for f in (AUSGANG, META, SKRIPT, WAECHTER):
        if not f.is_file():
            print(f"ABBRUCH: {f} fehlt")
            return 2
    rc, aus = lauf({})
    if rc != 0:
        print(f"ABBRUCH: Basislauf nicht gruen (rc={rc})\n{aus[-800:]}")
        return 2
    print("Basislauf gruen.")
    nicht = 0
    with tempfile.TemporaryDirectory() as d:
        for datei, name, alt, neu in VERFAELSCHUNGEN:
            text = datei.read_text()
            if text.count(alt) != 1:
                print(f"  ABBRUCH: Stelle fuer '{name}' nicht eindeutig ({text.count(alt)}x)")
                return 2
            kopie = Path(d) / datei.name
            kopie.write_text(text.replace(alt, neu))
            rc, aus = lauf({VARIABLE[datei]: str(kopie)})
            if rc == 1 and "  FAIL " in aus:   # Absturz endet auch mit 1, misst aber nichts
                print(f"  ✓ {name}: erkannt ({aus.count('  FAIL ')} FAIL)")
            else:
                nicht += 1
                print(f"  ✗ {name}: NICHT erkannt (rc={rc})")
    print(f"\n{len(VERFAELSCHUNGEN) - nicht}/{len(VERFAELSCHUNGEN)} erkannt")
    return 1 if nicht else 0


if __name__ == "__main__":
    sys.exit(main())
