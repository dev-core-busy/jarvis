#!/usr/bin/env python3
"""Gegenprobe zu test_ausgangsfilter_ui.js: beisst der Waechter?

Jede Verfaelschung trifft eine KOPIE von frontend/js/ausgangsfilter.js; der
Waechter laeuft gegen die Kopie (JARVIS_AUSGANGSFILTER_PRUEFLING) und muss mit
Exit 1 rot werden. Die Repo-Datei wird nie angefasst.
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
ORIGINAL = REPO / "frontend" / "js" / "ausgangsfilter.js"
WAECHTER = REPO / "tests" / "test_ausgangsfilter_ui.js"

VERFAELSCHUNGEN = {
    "Notiz geht verloren": ("            if (r.notiz) aus.push('# ' + String(r.notiz).replace(/\\s*\\n\\s*/g, ' '));\n", ""),
    "Kopf geht verloren": ("        (stand.kopf || []).forEach(function (z) { aus.push(z); });\n", ""),
    "unbekannte Zeile faellt weg": ("            if (r.roh != null) { aus.push(r.roh); return; }", "            if (r.roh != null) { return; }"),
    "Pruefen fragt nach dem Code": ("            if (aktion !== 'pruefen') {\n", "            if (true) {\n"),
    "keine Rueckfrage": ("                if (!window.confirm(frage)) { abbruch(); return; }\n", ""),
    "Code wird nicht mitgeschickt": ("                body.nachweis = String(c).replace(/\\D/g, '');", "                body.nachweis = '';"),
    "leeres Feld wird gesendet": ("                if (leer) {\n", "                if (false) {\n"),
    "Loeschen verwirft Eingaben": ("                    self._ausTabelle();\n                    self._stand.zeilen.splice(i, 1);", "                    self._stand.zeilen.splice(i, 1);"),
    "Vorschlag in Grossschrift": ("        var proto = String(tr.proto || '').toLowerCase();\n        if (['tcp'", "        var proto = String(tr.proto || '');\n        if (['tcp'"),
    "kein drehender Kreis": ("            if (art === 'laeuft') el.innerHTML = '<span class=\"jv-pkg-spin\"></span> ' + esc(text);\n            else el.textContent = text || '';",
                             "            el.textContent = text || '';"),
    "Sprachwechsel verwirft Bearbeitung": ("            Af._ausTabelle();\n            var st = $('af-status');", "            Af.zeigen(Af._daten);\n            var st = $('af-status');"),
    "Startzustand verkehrt": ("            teile.push(d.unit === 'enabled'", "            teile.push(d.unit !== 'enabled'"),
    # Seit 2026-11-29 Ein/Aus ueber den Schalter (wie "RDP erlauben")
    "Speichern auch bei ausgeschaltetem Filter": ("            if (sp) sp.style.display = an ? '' : 'none';", "            if (sp) sp.style.display = '';"),
    "Schalter zeigt den geladenen Filter nicht": ("        _an: function (d) { return !!(d && d.geladen === true); },", "        _an: function (d) { return false; },"),
    "Schalter springt nach Abbruch nicht zurueck": ("            function abbruch() { if (vomSchalter) self._schalterZurueck(); }", "            function abbruch() {}"),
    "Schalter falsch herum verdrahtet": ("self.senden(cb.checked ? 'speichern' : 'entfernen', true)", "self.senden(cb.checked ? 'entfernen' : 'speichern', true)"),
    "Schalter ohne Skript bedienbar": ("                cb.disabled = this._belegt || !d || !d.skript || d.geladen === null;", "                cb.disabled = this._belegt || !d;"),
    "kein Neuladen nach Speichern": ("                  if (aktion !== 'pruefen' && d && d.ok) return self.laden();\n", ""),
    # Seit 2026-12-03: Freigegebenes verschwindet, gleiche Ziele in einer Zeile
    "Freigegebenes bleibt in der Liste": ("filter(function (t) { return !abgedeckt(t, zeilen); })", "filter(function () { return true; })"),
    "Liste nach Freigeben nicht neu gezeichnet": ("                self._stand.zeilen = zusammenfassen(self._stand.zeilen);\n                self._tabelle();\n                self._trefferZeigen(self._daten);\n",
                                                  "                self._stand.zeilen = zusammenfassen(self._stand.zeilen);\n                self._tabelle();\n"),
    "Liste nach Loeschen nicht neu gezeichnet": ("                    self._stand.zeilen.splice(i, 1);\n                    self._tabelle();\n                    self._trefferZeigen(self._daten);\n",
                                                 "                    self._stand.zeilen.splice(i, 1);\n                    self._tabelle();\n"),
    "Handeingabe wirkt nicht auf die Liste": ("                    self._ausTabelle();\n                    self._trefferZeigen(self._daten);\n", ""),
    "Knoepfe werden immer ausgetauscht": ("if (html !== self._trefferHtml) box", "box"),
    "Hinweis auf Ausgeblendetes fehlt": ("alle.length === offen.length ? ''", "true ? ''"),
    "fremder Benutzer gilt als abgedeckt": ("            if (r.benutzer !== 'alle' && !/^\\*+$/.test(r.benutzer) && r.benutzer !== tr.uid\n                && !(tr.benutzer && musterTrifft(r.benutzer, tr.benutzer))) return false;\n", ""),
    "Benutzermuster trifft den Kernel": ("!(tr.benutzer && musterTrifft(r.benutzer, tr.benutzer))", "!musterTrifft(r.benutzer, tr.benutzer || '_apt')"),
    "'*' als Benutzer ist nicht alle": (" && !/^\\*+$/.test(r.benutzer)", ""),
    # DNS-Namen
    "Muster: Punkt als beliebiges Zeichen": ("return t.replace(/[.*+?^${}()|[\\]\\\\]/g, '\\\\$&');", "return t;"),
    "Muster ohne Ende": (".join('[^.]*') + '$').test(name)", ".join('[^.]*')).test(name)"),
    "Q14: * laeuft ueber Punkte": (".join('[^.]*') + '$').test(name)", ".join('.*') + '$').test(name)"),
    "Name deckt ab, obwohl nicht gefragt": ("return (namen || []).some(", "return !namen || !namen.length || namen.some("),
    "Grossschreibung im Ziel trifft nicht": ("function nameNormal(ziel) { return ziel.toLowerCase().replace(/\\.$/, ''); }", "function nameNormal(ziel) { return ziel; }"),
    "Muster ueber eine ganze Endung angeboten": ("return t.length >= 3 ?", "return t.length >= 2 ?"),
    "Auswahl wird nicht beachtet": ("vorschlag(t, wahl ? wahl.value : '', block)", "vorschlag(t, '', block)"),
    "gefragter Name nicht sichtbar": ("+ esc(namen[0])\n", "\n"),
    "Name ungeschuetzt im Markup": ("title=\"' + esc(namen.join('\\n')) + '\"", "title=\"' + namen.join('\\n') + '\""),
    "Rueckwaertsaufloesung als sicher ausgegeben": ("T('af.name_ptr', 'vermutlich {n}').replace('{n}', n)", "n"),
    "unter dem Feld steht nichts": ("                self._unterZiel(el);\n", ""),
    "Nicht-Angewandtes als geschlossen behauptet": ("                if (!a) return;\n", "                if (!a) a = {};\n"),
    "viele Namen ungekuerzt": ("var MAX_UNTER = 3;", "var MAX_UNTER = 99;"),
    "stehender Namensdienst verschwiegen": ("if (d.geladen && d.namen_dienst === false)", "if (false)"),
    "Namensdienst auch bei ausgeschaltetem Filter gemeldet": ("if (d.geladen && d.namen_dienst === false)", "if (!d.namen_dienst)"),
    # Freigaben sortieren
    "Freigaben: Sortierung wirkungslos": ("            var hier = this._reihenfolge().filter(", "            var hier = zeilen.map(function (_, i) { return i; }).filter("),
    "ruhender Kopf ohne Zeichen": ("(an ? '' : ' af-ruht')", "''"),
    "Freigaben: zweiter Klick kehrt nicht um": ("ab: this._sortFrei.nach === nach && !this._sortFrei.ab }", "ab: false }"),
    "Freigaben: Sortieren verwirft Eingaben": ("            if (!SPALTEN_FREI[nach] || !this._stand) return;\n            this._ausTabelle();\n", "            if (!SPALTEN_FREI[nach] || !this._stand) return;\n"),
    "Freigaben: neue Zeile wird einsortiert": ("return x.r.roh != null || x.r.neu;", "return x.r.roh != null;"),
    "Freigaben: Nummer nach der Datei": ("return { n: folge.filter(function (j) { return inTabelle(zeilen[j], block); }).indexOf(i) + 1,", "return { n: i + 1,"),
    "Freigaben: Fokus geht verloren": ("data-af-fsort=\"' + nach + '\"]');\n            if (k) k.focus();\n", "data-af-fsort=\"' + nach + '\"]');\n"),
    "Port wird nicht verglichen": ("            if (r.ports === '-') return true;\n", "            return true;\n"),
    "Netzmaske falsch": ("Math.pow(2, 32 - m[2])", "Math.pow(2, 33 - m[2])"),
    "Ports nicht gruppiert": ("            if (!g) { aus.push(", "            if (true) { aus.push("),
    "Gruppe trennt Benutzer nicht": ("JSON.stringify([t.art, t.uid, t.proto", "JSON.stringify([t.art, t.proto"),
    "Anzahl nicht summiert": ("            g.anzahl += t.anzahl;\n", ""),
    # Anker mit der Zeile davor: dieselbe Zuweisung steht seit der KI-Analyse auch beim Uebernehmen
    "gespeicherte Freigaben nicht zusammengefasst": ("            var z = zerlegen(d && d.text);\n            z.zeilen = zusammenfassen(z.zeilen);\n",
                                                     "            var z = zerlegen(d && d.text);\n"),
    "Notiz geht beim Zusammenfassen unter": ("r.proto, r.ziele, r.notiz || '']", "r.proto, r.ziele]"),
    "Ueberlappende Ports bleiben stehen": ("if (l && p[0] <= l[1])", "if (l && p[0] === l[0])"),
    # Name zur Zieladresse als Tooltip
    "Namen werden nicht geholt": (" self.namenLaden(); })", " })"),
    "laden wartet auf die Namen": (" self.namenLaden(); })", " return self.namenLaden(); })"),
    "Tooltip geht beim Neuzeichnen verloren": ("            setze(html + '</tbody></table>' + weg);\n            this._namenZeigen();\n", "            setze(html + '</tbody></table>' + weg);\n"),
    "Adressen mehrfach gefragt": ("ips.indexOf(ip) < 0 && ", ""),
    "Bekanntes wird erneut gefragt": (" && !self._namen[ip] && ", " && "),
    "kein Eintrag gilt als nicht abfragbar": ("(n === '' ?", "(false ?"),
    "nicht abfragbar gilt als kein Eintrag": ("typeof n[ip] === 'string' ? n[ip] : null", "n[ip] || ''"),
    "Adresse ohne Namen gekennzeichnet": ("toggle('af-mit-name', !!self._namen[ip])", "toggle('af-mit-name', true)"),
    "Freigaben ohne Namen": ("            ((this._stand && this._stand.zeilen) || []).forEach(function (r) { adressen(r.ziele).forEach(dazu); });\n", ""),
    "Freigaben ohne Tooltip": ("if (frei) frei.querySelectorAll", "if (false) frei.querySelectorAll"),
    "Freigaben: Adresse ohne Namen gekennzeichnet": ("ips.some(function (ip) { return !!self._namen[ip]; })", "ips.length > 0"),
    "Freigaben: Name ohne Adresse bei mehreren": ("(eine ? '' : ip + ': ')", "''"),
    "Freigaben: Tooltip geht beim Neuzeichnen verloren": ("            TABELLEN.forEach(function (tb) { self._tabelleIn($(tb.id), tb.block); });\n            this._namenZeigen();\n", "            TABELLEN.forEach(function (tb) { self._tabelleIn($(tb.id), tb.block); });\n"),
    "Freigaben: alter Name bleibt nach der Eingabe": ("                    self._namenZeigen();\n                    self.namenLaden(true);\n", "                    self.namenLaden(true);\n"),
    "Freigaben: neue Adresse wird nicht gefragt": ("                self.namenLaden(true);\n", ""),
    "Freigaben: jede Eingabe fragt erneut": ("self.namenLaden(true)", "self.namenLaden()"),
    "ungueltige Adresse wird gefragt": (" && z.split('.').every(function (o) { return +o < 256; })", ""),
    "mehr als 200 Adressen in einer Anfrage": ("i += 200) teile.push(this._namenHolen(ips.slice(i, i + 200)))", "i += 2000) teile.push(this._namenHolen(ips.slice(i, i + 2000)))"),
    # Spalten der Liste "ohne Freigabe" sortierbar
    "Sortierung wirkungslos": ("sortieren(gruppieren(offen), this._sort.nach, this._sort.ab)", "gruppieren(offen)"),
    "Adressen als Text sortiert": ("x.localeCompare(y, undefined, { numeric: true })", "x.localeCompare(y)"),
    "Ports als Text sortiert": ("        ports: portZahl,", "        ports: function (t) { return String(t.port).split('').join(' '); },"),
    "zweiter Klick kehrt nicht um": ("this._sort.nach === nach ? !this._sort.ab : !!ABSTEIGEND[nach]", "!!ABSTEIGEND[nach]"),
    "Zahlen beginnen mit dem kleinsten": ("var ABSTEIGEND = { anzahl: true, zuletzt: true };", "var ABSTEIGEND = {};"),
    "Richtung fehlt am Kopf": ("(an ? (ab ? 'descending' : 'ascending') : 'none')", "'none'"),
    "Fokus geht beim Sortieren verloren": ("data-af-sort=\"' + nach + '\"]');\n            if (k) k.focus();\n", "data-af-sort=\"' + nach + '\"]');\n"),
    "Freigeben trifft die Grundordnung": ("var t = (self._treffer || [])[", "var t = gruppieren(((self._daten || {}).treffer || []).slice())["),
    # Warnung am Zahnrad (DEV 2026-12-03)
    "Warnung wird nicht geladen": ("Promise.all([stand, this.warnungLaden()])", "Promise.all([stand])"),
    "Warnung zaehlt fremde Befunde": ("                if (!b || (b.art !== 'aus_dienst' && b.art !== 'aus_drop')) return;\n", ""),
    "nicht abrufbar gilt als keine Warnung": ("            if (!d || !d.ok) txt = T('af.warnung_unbekannt'", "            if (false) txt = T('af.warnung_unbekannt'"),
    "Zuruecksetzen ohne Rueckfrage": ("            if (!window.confirm(T('af.warnung_frage'", "            if (false && !window.confirm(T('af.warnung_frage'"),
    "Zuruecksetzen fragt wieder nach dem Code": ("            if (knopf) knopf.disabled = true;\n            self._ergebnis('laeuft', T('af.warnung_laeuft'",
                                                 "            if (window.prompt('') === null) return;\n            if (knopf) knopf.disabled = true;\n            self._ergebnis('laeuft', T('af.warnung_laeuft'"),
    "nach dem Zuruecksetzen nicht neu geladen": ("                      return self.warnungLaden();\n", ""),
    # Anker mit dem Rueckgabewert: seit "Liste leeren" (5d6ea127) steht derselbe Aufruf vor "return self.laden()"
    "Badge nach dem Zuruecksetzen nicht nachgezogen": ("                      self._zahnrad();\n                      return self.warnungLaden();",
                                                       "                      return self.warnungLaden();"),
    "Badge nach dem Speichern nicht nachgezogen": ("                      if (aktion !== 'pruefen') self._zahnrad();\n", ""),
    "Ruecksetzung beim Speichern immer behauptet": ("(d.entfernt > 0 ?", "(true ?"),
    # udp/tcp und Liste leeren (2026-12-06)
    "udp/tcp fehlt im Klappmenue": ("var PROTOKOLLE = ['tcp', 'udp', 'udp/tcp', 'icmp'];", "var PROTOKOLLE = ['tcp', 'udp', 'icmp'];"),
    "tcp/udp wird nicht vereinheitlicht": ("proto: t[2] === 'tcp/udp' ? 'udp/tcp' : t[2],", "proto: t[2],"),
    "unbekanntes Protokoll wird still tcp": ("PROTOKOLLE.concat(PROTOKOLLE.indexOf(r.proto) < 0 && r.proto ? [r.proto] : [])", "PROTOKOLLE"),
    "udp/tcp deckt nichts ab": ("return freigabe === eintrag || (freigabe === 'udp/tcp' && (eintrag === 'tcp' || eintrag === 'udp'));", "return freigabe === eintrag;"),
    "udp/tcp deckt alles ab": ("(freigabe === 'udp/tcp' && (eintrag === 'tcp' || eintrag === 'udp'))", "freigabe === 'udp/tcp'"),
    "Leeren ohne Rueckfrage": ("            if (!window.confirm(T('af.leeren_frage'", "            if (false && !window.confirm(T('af.leeren_frage'"),
    # seit 5d6ea127 steht der Zahnrad-Abgleich (mit Kommentar) zwischen Meldung und Neuladen
    "nach dem Leeren nicht neu geladen": ("                      self._zahnrad();\n                      return self.laden();\n",
                                          "                      self._zahnrad();\n"),
    "Leeren-Fehler verschluckt": ("                  self._ergebnis('fehler', self._fehlerText(d), 'af-leeren-result');\n", ""),
    "Vermerk zum Leeren fehlt": ("            this._geleertZeigen(d);\n            // Schalter", "            // Schalter"),
    "Leertext ignoriert das Leeren": ("var leer = d.geleert && d.geleert.ts >", "var leer = false && d.geleert.ts >"),
    "Knopf auch ohne lesbares Protokoll": ("knopf.style.display = d && d.protokoll_lesbar ? '' : 'none';", "knopf.style.display = '';"),
    # Blockiert (2026-12-06)
    "blockiere wird nicht erkannt": ("(t[0] === 'erlaube' || t[0] === 'blockiere')", "t[0] === 'erlaube'"),
    "Blockade wird als Freigabe geschrieben": ("[r.block ? 'blockiere' : 'erlaube', ", "['erlaube', "),
    "Blockade und Freigabe zusammengelegt": ("JSON.stringify([!!r.block, r.benutzer", "JSON.stringify([r.benutzer"),
    "Blockade steht auch bei den Freigaben": ("return block ? !!r.block && r.roh == null : !r.block || r.roh != null; }", "return block ? !!r.block && r.roh == null : true; }"),
    "Blockieren legt eine Freigabe an": ("var block = b.hasAttribute('data-af-block');", "var block = false;"),
    "kein Blockieren-Knopf": ("data-af-block=\"' + i + '\"", "data-af-x=\"' + i + '\""),
    "+ Blockade legt eine Freigabe an": ("ziele: '', notiz: '', block: true }); });", "ziele: '', notiz: '' }); });"),
    "Eingaben der Blockaden gehen verloren": ("            TABELLEN.forEach(function (tb) {\n                var box = $(tb.id);", "            [TABELLEN[0]].forEach(function (tb) {\n                var box = $(tb.id);"),
    "Rueckfrage verschweigt das Verwerfen": ("if (bl && self._stand.modus !== 'sperre')", "if (false)"),
    "Rueckfrage auch im Sperrmodus": ("if (bl && self._stand.modus !== 'sperre')", "if (bl)"),
    "Status verschweigt Blockaden": ("+ (nb ? ' ' + T('af.st_blockaden'", "+ (false ? ' ' + T('af.st_blockaden'"),
    "Status: nichts wird gesperrt trotz Blockade": ("            else if (nb) teile.push(", "            else if (false) teile.push("),
    "Blockaden zaehlen als Freigaben": ("var n = alle.filter(function (r) { return !r.block; }).length;", "var n = alle.length;"),
    "leere Blockade als Freigabe gemeldet": ("var block = !!r.block;", "var block = false;"),
    "Pruefen verschweigt Blockaderegeln": ("(d.blockaden > 0 ?", "(false ?"),
    "Statuszeile zaehlt die Datei": ("zusammenfassen(zerlegen(d.text).zeilen).filter", "zerlegen(d.text).zeilen.filter"),
}


def lauf(pruefling):
    env = dict(os.environ, JARVIS_AUSGANGSFILTER_PRUEFLING=str(pruefling))
    p = subprocess.run(["node", str(WAECHTER)], capture_output=True, text=True, timeout=300, env=env)
    return p.returncode, p.stdout


def main():
    if not ORIGINAL.is_file() or not WAECHTER.is_file():
        print("ABBRUCH: Original oder Waechter fehlt")
        return 2
    rc, aus = lauf(ORIGINAL)
    if rc != 0:
        print(f"ABBRUCH: Basislauf nicht gruen (rc={rc})\n{aus[-800:]}")
        return 2
    print("Basislauf gruen.")
    text = ORIGINAL.read_text()
    nicht = 0
    with tempfile.TemporaryDirectory() as d:
        for name, (alt, neu) in VERFAELSCHUNGEN.items():
            if text.count(alt) != 1:
                print(f"  ABBRUCH: Stelle fuer '{name}' nicht eindeutig ({text.count(alt)}x)")
                return 2
            kopie = Path(d) / "ausgangsfilter.js"
            kopie.write_text(text.replace(alt, neu))
            rc, aus = lauf(kopie)
            if rc == 1 and "  FAIL " in aus:   # Absturz endet auch mit 1, misst aber nichts
                print(f"  ✓ {name}: erkannt ({aus.count('  FAIL ')} FAIL)")
            else:
                nicht += 1
                print(f"  ✗ {name}: NICHT erkannt (rc={rc})")
    print(f"\n{len(VERFAELSCHUNGEN) - nicht}/{len(VERFAELSCHUNGEN)} erkannt")
    return 1 if nicht else 0


if __name__ == "__main__":
    sys.exit(main())
