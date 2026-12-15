/*
 * Ausgangsfilter (Haertung D1) – KI & System -> Firewall (bis 2026-11-28 System-Einstellungen).
 *
 * Zeigt und bearbeitet /etc/jarvis/ausgang.conf ueber den Root-Broker
 * (backend/broker/ausgang.py, Regeln in deploy/security/ausgang.sh):
 *   - Freigaben als Tabelle (Benutzer, Protokoll, Ports, Ziele, Notiz), nach jeder
 *     Spalte sortierbar – nur die Ansicht, die Datei behaelt ihre Reihenfolge
 *   - Ziele duerfen DNS-Namen sein, auch mit "*" (backend/ausgang_namen.py), Benutzer
 *     ebenso ("jarvis*"). Unter dem Feld steht, was der Name gerade oeffnet
 *   - Modus: protokollieren oder sperren
 *   - Verbindungen OHNE Freigabe der letzten 24 h, je Ziel eine Zeile mit allen
 *     Ports und ein Knopf "Freigeben", der sie in die Tabelle uebernimmt. Was
 *     eine Freigabe der Tabelle abdeckt, steht dort nicht mehr: das Protokoll
 *     kennt den Eintrag noch bis zu 24 h, und er wurde deshalb mehrfach
 *     freigegeben (DEV 2026-12-03, doppelte Zeilen). Die Spalten sind sortierbar
 *   - ZWEI Arten von Namen: der GEFRAGTE (was ein Programm wirklich nachgeschlagen hat,
 *     kommt mit dem Status) ist freigebbar; der Name aus der Rueckwaertsaufloesung ist
 *     nur ein Hinweis, steht als solcher da und wird NACH den Tabellen geholt
 *   - Freigaben, die sich nur in den Ports unterscheiden, stehen in EINER Zeile
 *   - Blockiert (seit 2026-12-06): Eintraege, die bewusst NICHT freigegeben werden
 *     ("blockiere" in der Datei). Der Filter verwirft sie in beiden Modi ohne
 *     Protokollzeile, sie tauchen deshalb nicht immer wieder in der Liste auf; was
 *     noch aus den letzten 24 h im Protokoll steht, blendet die Liste aus wie bei
 *     einer Freigabe. Eigene Tabelle, Knopf "Blockieren" neben "Freigeben"; dieselbe
 *     Zeile im Stand mit dem Merkmal block, damit Sortierung, Loeschen und
 *     Zurueckholen der Eingaben fuer beide Tabellen EIN Weg bleiben
 *   - Schalter "Ausgangsfilter einschalten" wie "RDP erlauben" (2026-11-29):
 *     an = mit den Freigaben der Tabelle laden, aus = entfernen (beides mit
 *     Freigabe-Code); er zeigt immer den Stand des Servers
 *   - Pruefen (ohne Code, schreibt nichts); Speichern und anwenden (mit Code)
 *     nur bei eingeschaltetem Filter – sonst schaltete Speichern ihn still ein
 *   - Warnung am Zahnrad (Serverueberwachung, aus_dienst/aus_drop): anzeigen und
 *     zuruecksetzen (ohne Code, Betreiberentscheid 2026-12-03). Speichern und Ausschalten setzen sie mit zurueck;
 *     vorher blieb sie nach dem Freigeben bis zu 24 h stehen (DEV 2026-12-03)
 *
 * Kommentare der Datei bleiben erhalten: Kopfzeilen vor der ersten Regel
 * unveraendert, Kommentarzeilen direkt ueber einer Freigabe als deren Notiz.
 * Gepruft wird NUR im Skript (eine zweite Fassung der Regeln liefe auseinander);
 * die Tabelle prueft lediglich, dass kein Feld leer ist.
 */
(function () {
    'use strict';

    function token() { return window.JarvisSitzung.token(); }
    function authHeaders(extra) { return Object.assign({ 'Authorization': 'Bearer ' + token() }, extra || {}); }
    function $(id) { return document.getElementById(id); }
    function esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
        });
    }
    function T(key, def) {
        var v = (typeof window.t === 'function') ? window.t(key) : key;
        return (v && v !== key) ? v : def;
    }
    function fz() { return window.Fernzugang || null; }

    // ── Text <-> Tabelle ─────────────────────────────────────────────────────
    // Zerlegt die Konfiguration: Kopf (Kommentare vor der ersten Regel/MODUS),
    // Modus und Freigaben mit Notiz (Kommentarzeilen direkt darueber oder ein
    // Kommentar am Zeilenende). Unbekannte Zeilen landen als "roh" in der
    // Liste und werden unveraendert zurueckgeschrieben – das Skript meldet sie.
    function zerlegen(text) {
        var kopf = [], modus = 'protokoll', zeilen = [], notiz = [], begonnen = false;
        String(text || '').split('\n').forEach(function (z) {
            var roh = z.replace(/\s+$/, '');
            var ohne = roh.split('#')[0].trim();
            var kommentar = roh.indexOf('#') >= 0 ? roh.slice(roh.indexOf('#') + 1).trim() : '';
            if (!ohne) {
                // Leerzeile: im Kopf behalten; zwischen Regeln faellt sie weg, ein
                // Kommentar darueber geht dann an die naechste Freigabe (nichts geht verloren)
                if (!kommentar) { if (!begonnen) kopf.push(roh); return; }
                if (!begonnen) { kopf.push(roh); return; }
                notiz.push(kommentar);
                return;
            }
            if (/^MODUS=/.test(ohne)) {
                modus = ohne.slice(6).trim();
                if (!begonnen) { begonnen = true; }
                notiz = [];
                return;
            }
            begonnen = true;
            var t = ohne.split(/\s+/);
            if (t.length === 5 && (t[0] === 'erlaube' || t[0] === 'blockiere')) {
                if (kommentar) notiz.push(kommentar);
                // "tcp/udp" ist im Skript dasselbe wie "udp/tcp" – eine Schreibweise im Klappmenue
                var r = { benutzer: t[1], proto: t[2] === 'tcp/udp' ? 'udp/tcp' : t[2], ports: t[3], ziele: t[4], notiz: notiz.join(' ') };
                if (t[0] === 'blockiere') r.block = true;
                zeilen.push(r);
            } else {
                zeilen.push({ roh: roh });
            }
            notiz = [];
        });
        while (kopf.length && !kopf[kopf.length - 1].trim()) kopf.pop();
        return { kopf: kopf, modus: modus, zeilen: zeilen };
    }

    function zusammensetzen(stand) {
        var aus = [];
        (stand.kopf || []).forEach(function (z) { aus.push(z); });
        if (aus.length) aus.push('');
        aus.push('MODUS=' + (stand.modus === 'sperre' ? 'sperre' : 'protokoll'));
        (stand.zeilen || []).forEach(function (r) {
            if (r.roh != null) { aus.push(r.roh); return; }
            if (r.notiz) aus.push('# ' + String(r.notiz).replace(/\s*\n\s*/g, ' '));
            aus.push([r.block ? 'blockiere' : 'erlaube', r.benutzer, r.proto, r.ports, r.ziele].map(function (x) {
                return String(x == null ? '' : x).trim();
            }).join(' '));
        });
        return aus.join('\n') + '\n';
    }

    // Protokolle im Klappmenue; "udp/tcp" gibt beide mit denselben Ports frei
    var PROTOKOLLE = ['tcp', 'udp', 'udp/tcp', 'icmp'];

    // Deckt das Protokoll einer Freigabe das eines Protokolleintrags ab?
    function protoDeckt(freigabe, eintrag) {
        return freigabe === eintrag || (freigabe === 'udp/tcp' && (eintrag === 'tcp' || eintrag === 'udp'));
    }

    // ── Ports und Ziele ──────────────────────────────────────────────────────
    // "22,8000-8100" -> [[22,22],[8000,8100]]; null = unlesbar (auch "-")
    function portBereiche(text) {
        var aus = [];
        var gut = String(text == null ? '' : text).split(',').every(function (teil) {
            var m = /^(\d{1,5})(?:-(\d{1,5}))?$/.exec(teil.trim());
            if (!m) return false;
            aus.push([+m[1], m[2] ? +m[2] : +m[1]]);
            return aus[aus.length - 1][0] <= aus[aus.length - 1][1];
        });
        return gut ? aus : null;
    }

    // Zwei Portangaben vereinen; null = geht nicht. Ueberlappendes wird EIN
    // Bereich, weil nft sich ueberschneidende Angaben in einer Liste abweist;
    // benachbarte Ports bleiben einzeln stehen.
    function portsVereinen(a, b) {
        if (a === b) return a;
        if (a === '-' || b === '-') return '-';
        var x = portBereiche(a), y = portBereiche(b);
        if (!x || !y) return null;
        var aus = [];
        x.concat(y).sort(function (p, q) { return p[0] - q[0] || p[1] - q[1]; }).forEach(function (p) {
            var l = aus[aus.length - 1];
            if (l && p[0] <= l[1]) l[1] = Math.max(l[1], p[1]);
            else aus.push(p.slice());
        });
        return aus.map(function (p) { return p[0] === p[1] ? String(p[0]) : p[0] + '-' + p[1]; }).join(',');
    }

    // Freigaben mit gleichem Benutzer, Protokoll, Ziel UND gleicher Notiz zu einer
    // Zeile vereinen. Erlaubt ist danach genau dasselbe; eine abweichende Notiz
    // bleibt eine eigene Zeile, sonst beschriebe sie fremde Ports. Blockaden ebenso,
    // aber nie mit einer Freigabe.
    function zusammenfassen(zeilen) {
        var aus = [], je = {};
        (zeilen || []).forEach(function (r) {
            if (r.roh != null || !r.benutzer || !r.ports || !r.ziele) { aus.push(r); return; }
            var k = JSON.stringify([!!r.block, r.benutzer, r.proto, r.ziele, r.notiz || '']);
            var ports = je[k] ? portsVereinen(je[k].ports, r.ports) : null;
            if (ports !== null) { je[k].ports = ports; return; }
            var neu = Object.assign({}, r);
            if (!je[k]) je[k] = neu;
            aus.push(neu);
        });
        return aus;
    }

    // "*" = beliebig viele Zeichen innerhalb EINES Namensteils (kein Punkt),
    // wie passt() in ausgang_namen.py (Befund Q14)
    function musterTrifft(muster, name) {
        return new RegExp('^' + String(muster).split('*').map(function (t) {
            return t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        }).join('[^.]*') + '$').test(name);
    }
    function istName(ziel) { return /[a-z]/i.test(ziel); }
    function nameNormal(ziel) { return ziel.toLowerCase().replace(/\.$/, ''); }
    // Namen und Muster einer Zielangabe
    function zielNamen(ziele) {
        return String(ziele || '').split(',').map(function (z) { return z.trim(); }).filter(istName).map(nameNormal);
    }
    // "api.beispiel.de" -> "*.beispiel.de"; null, wenn davon keine zwei Teile bleiben
    function oberhalb(name) {
        var t = name.split('.');
        return t.length >= 3 ? '*.' + t.slice(1).join('.') : null;
    }

    function ipZahl(s) {
        var m = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec(s);
        return m ? ((+m[1] * 256 + +m[2]) * 256 + +m[3]) * 256 + +m[4] : null;
    }
    // namen: was zu dieser Adresse GEFRAGT wurde – nur danach oeffnet der Filter
    function imZiel(ip, ziele, namen) {
        return String(ziele).split(',').some(function (z) {
            z = z.trim();
            if (z === '*' || z === ip) return true;
            if (istName(z)) return (namen || []).some(function (n) { return musterTrifft(nameNormal(z), n); });
            var m = /^([\d.]+)\/(\d{1,2})$/.exec(z);
            var netz = m ? ipZahl(m[1]) : null, zahl = ipZahl(ip);
            if (netz === null || zahl === null || +m[2] > 32) return false;
            var groesse = Math.pow(2, 32 - m[2]);
            return Math.floor(netz / groesse) === Math.floor(zahl / groesse);
        });
    }

    // Einzelne Adressen einer Zielangabe; Netze und "*" haben keinen Namen
    function adressen(ziele) {
        var aus = [];
        String(ziele || '').split(',').forEach(function (z) {
            z = z.trim();
            if (ipZahl(z) !== null && z.split('.').every(function (o) { return +o < 256; }) && aus.indexOf(z) < 0) aus.push(z);
        });
        return aus;
    }

    // Deckt eine Freigabe oder Blockade der Tabellen diesen Protokolleintrag ab?
    // Beides nimmt ihn aus der Liste: das eine laesst ihn durch, das andere
    // verwirft ihn ohne Protokollzeile. Nur fuer die ANZEIGE – was wirklich
    // durchgeht, entscheidet allein der geladene Filter.
    // Ohne Benutzer (Kernel) hilft nur "alle", wie im Regelsatz.
    function abgedeckt(tr, zeilen) {
        var proto = String(tr.proto || '').toLowerCase();
        return (zeilen || []).some(function (r) {
            if (r.roh != null || !r.benutzer || !r.ports || !r.ziele || !protoDeckt(r.proto, proto)) return false;
            if (r.benutzer !== 'alle' && !/^\*+$/.test(r.benutzer) && r.benutzer !== tr.uid
                && !(tr.benutzer && musterTrifft(r.benutzer, tr.benutzer))) return false;
            if (!imZiel(tr.ziel, r.ziele, tr.namen)) return false;
            if (r.ports === '-') return true;
            return !!tr.port && (portBereiche(r.ports) || []).some(function (p) { return +tr.port >= p[0] && +tr.port <= p[1]; });
        });
    }

    // Eintraege, die sich nur im Port unterscheiden, zu einer Zeile: Ports als
    // Liste, Anzahl summiert, juengster Zeitpunkt.
    function gruppieren(treffer) {
        var aus = [], je = {};
        treffer.forEach(function (t) {
            var k = JSON.stringify([t.art, t.uid, t.proto, t.ziel, !!t.port]);
            var g = je[k];
            if (!g) { aus.push(je[k] = Object.assign({}, t)); return; }
            g.port = portsVereinen(g.port, t.port);
            g.anzahl += t.anzahl;
            g.zuletzt = Math.max(g.zuletzt, t.zuletzt);
        });
        return aus.sort(function (a, b) { return b.anzahl - a.anzahl || b.zuletzt - a.zuletzt; });
    }

    // ── Sortierung beider Tabellen ───────────────────────────────────────────
    function wirkung(t) { return t.art === 'drop' ? T('af.art_drop', 'verworfen') : T('af.art_frei', 'nur aufgezeichnet'); }
    function werText(t) { return t.benutzer || (t.uid ? 'uid ' + t.uid : T('af.ohne_benutzer', 'ohne Benutzer (Kernel)')); }
    var MAX_UNTER = 3;      // so viele Zeilen stehen unter dem Feld "Ziele"
    function portZahl(t) { var b = portBereiche(t.port); return b ? b[0][0] : -1; }
    var SPALTEN = {
        wirkung: wirkung,
        benutzer: werText,
        proto: function (t) { return String(t.proto || ''); },
        // Nach dem, was in der Spalte oben steht: Name, sonst Adresse
        ziel: function (t) { return String((t.namen || [])[0] || t.ziel || ''); },
        ports: portZahl,
        anzahl: function (t) { return t.anzahl; },
        zuletzt: function (t) { return t.zuletzt; }
    };
    var SPALTEN_FREI = {
        benutzer: function (r) { return String(r.benutzer || ''); },
        proto: function (r) { return String(r.proto || ''); },
        ports: function (r) { var b = portBereiche(r.ports); return b ? b[0][0] : -1; },
        ziele: function (r) { return String(r.ziele || ''); },
        notiz: function (r) { return String(r.notiz || ''); }
    };
    // Diese Spalten beginnen mit dem groessten Wert
    var ABSTEIGEND = { anzahl: true, zuletzt: true };

    // Gleichstand behaelt die Reihenfolge von gruppieren() (haeufigste zuerst).
    // numeric: als reiner Text stuende 192.0.2.100 vor 192.0.2.9
    function sortieren(liste, nach, ab, spalten) {
        var wert = (spalten || SPALTEN)[nach];
        if (!wert) return liste;
        return liste.slice().sort(function (a, b) {
            var x = wert(a), y = wert(b), d;
            if (typeof x === 'number') d = x - y;
            else d = x.localeCompare(y, undefined, { numeric: true });
            return ab ? -d : d;
        });
    }

    // Spaltenkopf mit Sortierknopf; merkmal unterscheidet die beiden Tabellen
    function kopfzelle(merkmal, stand, nach, titel) {
        var an = stand.nach === nach, ab = stand.ab;
        return '<th aria-sort="' + (an ? (ab ? 'descending' : 'ascending') : 'none') + '">'
            + '<button type="button" class="rmx-sort af-sort' + (an ? ' rmx-sort-an' : '') + '" ' + merkmal + '="' + nach + '" title="'
            + esc(T('load.sort', 'Nach dieser Spalte sortieren – erneut klicken kehrt die Reihenfolge um')) + '">'
            + esc(titel) + '<span class="rmx-pfeil' + (an ? '' : ' af-ruht') + '" aria-hidden="true">' + (an ? (ab ? '▼' : '▲') : '↕') + '</span></button></th>';
    }

    // Was "Freigeben" fuer diese Zeile anbietet: gefragte Namen (zuletzt gefragter
    // zuerst), je ein Muster darueber, die Adresse. Ohne gefragten Namen nur die Adresse.
    function zielWahl(tr) {
        var namen = tr.namen || [], aus = namen.slice();
        namen.forEach(function (n) { var o = oberhalb(n); if (o && aus.indexOf(o) < 0) aus.push(o); });
        return aus.concat(tr.ziel ? [tr.ziel] : []);
    }

    // Eine Zeile "ohne Freigabe" als Vorschlag fuer die Tabelle; block = als Blockade
    function vorschlag(tr, ziel, block) {
        var proto = String(tr.proto || '').toLowerCase();
        if (['tcp', 'udp', 'icmp'].indexOf(proto) < 0) return null;
        var r = {
            benutzer: tr.benutzer || tr.uid || 'alle',
            proto: proto,
            ports: proto === 'icmp' ? '-' : (tr.port || '-'),
            ziele: ziel || tr.ziel || '*',
            notiz: ''
        };
        if (block) r.block = true;
        return r;
    }

    // Die beiden Tabellen: Kasten-id, Merkmal im Stand
    var TABELLEN = [{ id: 'af-freigaben', block: false }, { id: 'af-blockaden', block: true }];
    // Gehoert eine Zeile des Stands in diese Tabelle? Unlesbares steht bei den Freigaben.
    function inTabelle(r, block) { return block ? !!r.block && r.roh == null : !r.block || r.roh != null; }

    var Af = {
        _stand: null,
        _gezeigt: false,
        _gebunden: false,
        _namen: {},     // Zieladresse -> Name | '' (kein Eintrag) | null (nicht abfragbar)
        _sort: { nach: 'anzahl', ab: true },
        _sortFrei: { nach: '', ab: false },     // '' = Reihenfolge der Datei

        onShow: function () { this._bind(); this._gezeigt = true; this.laden(); },

        _bind: function () {
            if (this._gebunden) return;
            this._gebunden = true;
            var self = this;
            function an(id, fn) { var el = $(id); if (el) el.addEventListener('click', fn); }
            an('af-neu', function () { self._zeileHinzu({ benutzer: '', proto: 'tcp', ports: '', ziele: '', notiz: '' }); });
            an('af-neu-block', function () { self._zeileHinzu({ benutzer: '', proto: 'tcp', ports: '', ziele: '', notiz: '', block: true }); });
            an('af-pruefen', function () { self.senden('pruefen'); });
            an('af-speichern', function () { self.senden('speichern'); });
            // Nur auf 'change' hoeren – das <label> schaltet selbst um
            var cb = $('af-an');
            if (cb) cb.addEventListener('change', function () { self.senden(cb.checked ? 'speichern' : 'entfernen', true); });
            an('af-neu-laden', function () { self.laden(); });
            an('af-warnung-weg', function () { self.warnungZuruecksetzen(); });
            an('af-leeren', function () { self.listeLeeren(); });
            an('af-ki-start', function () { self.kiAnalyse(); });
            var ki = $('af-ki-ergebnis');
            if (ki) ki.addEventListener('click', function (e) {
                if (e.target.closest('#af-ki-uebernehmen')) self.kiUebernehmen();
            });
            // Kaestchen je Vorschlag: Auswahl merken (ueberlebt den Sprachwechsel)
            if (ki) ki.addEventListener('change', function (e) {
                var cb = e.target.closest('input.af-ki-wahl');
                if (!cb) return;
                self._kiWahl[cb.getAttribute('data-af-ki-nr')] = cb.checked;
                self._kiKnopfStand();
            });
            // Beide Tabellen gehen ueber denselben Stand (Stellen in _stand.zeilen)
            TABELLEN.forEach(function (tb) {
                var tab = $(tb.id);
                if (tab) tab.addEventListener('click', function (e) {
                    var s = e.target.closest('[data-af-fsort]');
                    if (s) { self._umsortierenFrei(s.getAttribute('data-af-fsort'), tb.id); return; }
                    var b = e.target.closest('[data-af-weg]');
                    if (!b) return;
                    var i = parseInt(b.getAttribute('data-af-weg'), 10);
                    self._ausTabelle();
                    self._stand.zeilen.splice(i, 1);
                    self._tabelle();
                    self._trefferZeigen(self._daten);
                });
                // Auch eine von Hand eingetragene Zeile nimmt ihre Eintraege aus der Liste
                if (tab) tab.addEventListener('change', function () {
                    self._ausTabelle();
                    self._trefferZeigen(self._daten);
                    self._namenZeigen();
                    self.namenLaden(true);
                });
            });
            var tr = $('af-treffer');
            if (tr) tr.addEventListener('click', function (e) {
                var s = e.target.closest('[data-af-sort]');
                if (s) { self._umsortieren(s.getAttribute('data-af-sort')); return; }
                var b = e.target.closest('[data-af-frei],[data-af-block]');
                if (!b) return;
                var block = b.hasAttribute('data-af-block');
                var t = (self._treffer || [])[parseInt(b.getAttribute(block ? 'data-af-block' : 'data-af-frei'), 10)];
                var wahl = b.parentNode.querySelector('[data-af-wahl]');
                var v = t && vorschlag(t, wahl ? wahl.value : '', block);
                if (!v) return;
                self._zeileHinzu(v);
                self._stand.zeilen = zusammenfassen(self._stand.zeilen);
                self._tabelle();
                self._trefferZeigen(self._daten);
            });
        },

        laden: function () {
            var self = this;
            var stand = fetch('/api/broker/ausgang/status', { headers: authHeaders() })
                .then(function (r) { return r.json().catch(function () { return null; }); })
                .then(function (d) { self.zeigen(d && d.ok ? d : null); self.namenLaden(); })
                .catch(function () { self.zeigen(null); });
            return Promise.all([stand, this.warnungLaden()]);
        },

        // ── Namen zu den Zieladressen ────────────────────────────────────────
        // laden() wartet nicht darauf: ein stummer DNS-Server hielte sonst die Seite auf
        // nurNeue: bereits Gefragtes nicht wiederholen (nach jeder Eingabe in der Tabelle)
        namenLaden: function (nurNeue) {
            var self = this, ips = [];
            function dazu(ip) {
                if (ip && ips.indexOf(ip) < 0 && !self._namen[ip] && !(nurNeue && ip in self._namen)) ips.push(ip);
            }
            ((this._daten && this._daten.treffer) || []).forEach(function (t) { dazu(t.ziel); });
            ((this._stand && this._stand.zeilen) || []).forEach(function (r) { adressen(r.ziele).forEach(dazu); });
            // Der Server beantwortet hoechstens 200 Adressen je Anfrage
            var teile = [];
            for (var i = 0; i < ips.length; i += 200) teile.push(this._namenHolen(ips.slice(i, i + 200)));
            return Promise.all(teile);
        },

        _namenHolen: function (ips) {
            var self = this;
            return fetch('/api/broker/ausgang/namen', {
                method: 'POST', headers: authHeaders({ 'Content-Type': 'application/json' }),
                body: JSON.stringify({ ips: ips })
            }).then(function (r) { return r.ok ? r.json() : null; })
              .catch(function () { return null; })
              .then(function (d) {
                  var n = (d && d.ok && d.namen) || {};
                  ips.forEach(function (ip) { self._namen[ip] = typeof n[ip] === 'string' ? n[ip] : null; });
                  self._namenZeigen();
              });
        },

        _nameText: function (ip) {
            var n = this._namen[ip];
            if (n === undefined) return '';
            return n || (n === '' ? T('af.name_keiner', 'Zu dieser Adresse ist im DNS kein Name eingetragen.')
                : T('af.name_fehler', 'Der Name zu dieser Adresse ließ sich nicht abfragen.'));
        },

        // Nur das title-Attribut setzen, nie die Zeilen neu zeichnen (siehe setze())
        _namenZeigen: function () {
            var self = this, box = $('af-treffer');
            if (box) box.querySelectorAll('[data-af-ip]').forEach(function (el) {
                var ip = el.getAttribute('data-af-ip');
                el.title = self._nameText(ip);
                el.classList.toggle('af-mit-name', !!self._namen[ip]);
            });
            if (box) box.querySelectorAll('[data-af-ptr]').forEach(function (el) {
                var n = self._namen[el.getAttribute('data-af-ptr')];
                el.textContent = n ? T('af.name_ptr', 'vermutlich {n}').replace('{n}', n) : '';
                el.title = n ? T('af.name_ptr_titel', 'Laut Rückwärtsauflösung der Adresse. Welchen Namen das Programm gefragt hat, ist nicht bekannt – freigeben lässt sich deshalb nur die Adresse.') : '';
            });
            // Freigaben/Blockaden: ein Feld kann mehrere Adressen nennen, dann eine Zeile je Adresse
            TABELLEN.forEach(function (tb) {
              var frei = $(tb.id);
              if (frei) frei.querySelectorAll('[data-f="ziele"]').forEach(function (el) {
                var ips = adressen(el.value).filter(function (ip) { return self._nameText(ip); });
                var eine = el.value.trim() === ips[0];
                el.title = ips.map(function (ip) { return (eine ? '' : ip + ': ') + self._nameText(ip); }).join('\n');
                el.classList.toggle('af-mit-name', ips.some(function (ip) { return !!self._namen[ip]; }));
                self._unterZiel(el);
              });
            });
        },

        // Zeilen unter dem Feld "Ziele": Name zur Adresse, Adressen zum Namen
        _unterZiel: function (el) {
            var self = this, box = el.parentNode.querySelector('[data-af-unter]');
            if (!box) return;
            var offen = (this._daten && this._daten.aufgeloest) || {}, zeilen = [];
            zielNamen(el.value).forEach(function (n) {
                var a = Object.prototype.hasOwnProperty.call(offen, n) ? offen[n] : null;
                // Noch nicht angewandt: darueber ist nichts bekannt
                if (!a) return;
                zeilen.push({ t: n + ': ' + (a.anzahl ? T('af.adressen_n', 'zurzeit {n} Adressen offen').replace('{n}', a.anzahl)
                    : T('af.adressen_keine', 'noch nicht nachgeschlagen')), h: (a.adressen || []).join('\n') });
            });
            adressen(el.value).forEach(function (ip) {
                // Nur eine Angabe des Adressinhabers (Rueckwaertsaufloesung) – nie als Tatsache
                if (self._namen[ip]) zeilen.push({ t: ip + ' = ' + T('af.name_ptr', 'vermutlich {n}').replace('{n}', self._namen[ip]), h: '' });
            });
            var mehr = zeilen.slice(MAX_UNTER);
            box.textContent = '';
            zeilen.slice(0, MAX_UNTER).forEach(function (z) {
                var d = document.createElement('div');
                d.textContent = z.t; if (z.h) d.title = z.h;
                box.appendChild(d);
            });
            if (mehr.length) {
                var d = document.createElement('div');
                d.textContent = T('af.weitere', '… und {n} weitere').replace('{n}', mehr.length);
                d.title = mehr.map(function (z) { return z.t; }).join('\n');
                box.appendChild(d);
            }
        },

        // Zeilen in der Reihenfolge der Ansicht, als Stellen im Stand. Unlesbares und
        // frisch Angelegtes bleiben unten – dort sucht man es.
        _reihenfolge: function () {
            var alle = ((this._stand && this._stand.zeilen) || []).map(function (r, i) { return { r: r, i: i }; });
            if (!SPALTEN_FREI[this._sortFrei.nach]) return alle.map(function (x) { return x.i; });
            var unten = function (x) { return x.r.roh != null || x.r.neu; };
            var werte = {};
            Object.keys(SPALTEN_FREI).forEach(function (k) { werte[k] = function (x) { return SPALTEN_FREI[k](x.r); }; });
            return sortieren(alle.filter(function (x) { return !unten(x); }), this._sortFrei.nach, this._sortFrei.ab, werte)
                .concat(alle.filter(unten)).map(function (x) { return x.i; });
        },

        _umsortierenFrei: function (nach, kasten) {
            if (!SPALTEN_FREI[nach] || !this._stand) return;
            this._ausTabelle();
            this._stand.zeilen.forEach(function (r) { delete r.neu; });
            this._sortFrei = { nach: nach, ab: this._sortFrei.nach === nach && !this._sortFrei.ab };
            this._tabelle();
            var k = document.querySelector('#' + (kasten || 'af-freigaben') + ' [data-af-fsort="' + nach + '"]');
            if (k) k.focus();
        },

        _umsortieren: function (nach) {
            if (!SPALTEN[nach]) return;
            this._sort = { nach: nach, ab: this._sort.nach === nach ? !this._sort.ab : !!ABSTEIGEND[nach] };
            this._trefferZeigen(this._daten);
            // Das Neuzeichnen ersetzt den Knopf – die Tastatur behaelt ihren Platz
            var k = document.querySelector('#af-treffer [data-af-sort="' + nach + '"]');
            if (k) k.focus();
        },

        // ── Warnung am Zahnrad ───────────────────────────────────────────────
        warnungLaden: function () {
            var self = this;
            return fetch('/api/system/ueberwachung', { headers: authHeaders() })
                .then(function (r) { return r.ok ? r.json().catch(function () { return null; }) : null; })
                .then(function (d) { self.warnungZeigen(d); })
                .catch(function () { self.warnungZeigen(null); });
        },

        warnungZeigen: function (d) {
            this._ue = d;
            var box = $('af-warnung'), knopf = $('af-warnung-weg'), quit = $('af-warnung-quittung');
            if (!box) return;
            function datum(sek) {
                try {
                    return new Date(sek * 1000).toLocaleString(({ en: 'en-GB', fr: 'fr-FR', nl: 'nl-NL' }[window._lang] || 'de-DE'),
                        { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
                } catch (e) { return ''; }
            }
            var n = 0, zuletzt = 0, da = false, txt = '';
            ((d && d.befunde) || []).forEach(function (b) {
                if (!b || (b.art !== 'aus_dienst' && b.art !== 'aus_drop')) return;
                da = true;
                n += Number((b.werte || {}).anzahl) || 0;
                zuletzt = Math.max(zuletzt, Number((b.werte || {}).zuletzt) || 0);
            });
            // Nicht abrufbar ist nicht "keine Warnung"
            if (!d || !d.ok) txt = T('af.warnung_unbekannt', 'Ob am Zahnrad eine Warnung zum Ausgangsfilter steht, ließ sich nicht abfragen.');
            else if (da) txt = T('af.warnung_n', 'Warnung am Zahnrad: {n} abgewiesene Pakete in 24 Stunden, zuletzt {t}.')
                .replace('{n}', String(n)).replace('{t}', datum(zuletzt));
            box.innerHTML = txt ? '<div class="sec-ssh-zeile sec-ssh-warn"><span class="sec-ssh-v">' + esc(txt) + '</span></div>' : '';
            box.style.display = txt ? '' : 'none';
            if (knopf) knopf.style.display = da ? '' : 'none';
            var q = null;
            ['aus_dienst', 'aus_drop'].forEach(function (k) {
                var e = d && d.quittiert && d.quittiert[k];
                if (e && e.zeit && (!q || e.zeit > q.zeit)) q = e;
            });
            if (quit) quit.textContent = q
                ? T('af.warnung_quittiert', 'Zuletzt zurückgesetzt am {t} von {wer}.')
                    .replace('{t}', datum(Number(q.zeit))).replace('{wer}', String(q.wer || '?'))
                : '';
        },

        // Badge sofort nachziehen statt bis zum naechsten Takt
        _zahnrad: function () {
            try { if (window.JarvisSettingsBtn) window.JarvisSettingsBtn.aktualisiere(); } catch (e) { /* der Takt holt es nach */ }
        },

        warnungZuruecksetzen: function () {
            var self = this, knopf = $('af-warnung-weg');
            if (!window.confirm(T('af.warnung_frage', 'Warnung zum Ausgangsfilter zurücksetzen? Die Meldung am Zahnrad verschwindet. Wird erneut eine Verbindung abgewiesen, erscheint sie wieder.'))) return;
            if (knopf) knopf.disabled = true;
            self._ergebnis('laeuft', T('af.warnung_laeuft', 'Wird zurückgesetzt …'), 'af-warnung-result');
            return fetch('/api/broker/ausgang', {
                method: 'POST', headers: authHeaders({ 'Content-Type': 'application/json' }),
                body: JSON.stringify({ aktion: 'warnung_zuruecksetzen' })
            }).then(function (r) { return r.json().catch(function () { return {}; }); })
              .then(function (d) {
                  if (d && d.ok) {
                      self._ergebnis('ok', T('af.warnung_ok', 'Die Warnung ist zurückgesetzt.'), 'af-warnung-result');
                      self._zahnrad();
                      return self.warnungLaden();
                  }
                  self._ergebnis('fehler', self._fehlerText(d), 'af-warnung-result');
              })
              .catch(function (e) { self._ergebnis('fehler', T('af.fehler', 'Fehlgeschlagen') + ': ' + (e && e.message || e), 'af-warnung-result'); })
              .then(function () { if (knopf) knopf.disabled = false; });
        },

        // "Zuletzt geleert am … von …" unter der Liste; ohne Stand kein Knopf
        _geleertZeigen: function (d) {
            var el = $('af-geleert'), knopf = $('af-leeren');
            if (knopf) knopf.style.display = d && d.protokoll_lesbar ? '' : 'none';
            if (!el) return;
            var g = d && d.geleert;
            el.textContent = g && g.ts
                ? T('af.geleert', 'Zuletzt geleert am {t} von {wer} – ältere Einträge sind ausgeblendet.')
                    .replace('{t}', new Date(g.ts * 1000).toLocaleString()).replace('{wer}', String(g.wer || '?'))
                : '';
        },

        listeLeeren: function () {
            var self = this, knopf = $('af-leeren');
            if (!window.confirm(T('af.leeren_frage', 'Liste leeren? Die bisherigen Einträge werden ausgeblendet, im Systemprotokoll des Servers bleiben sie erhalten. Was danach ohne Freigabe verbunden wird, erscheint wieder.'))) return;
            if (knopf) knopf.disabled = true;
            self._ergebnis('laeuft', T('af.leeren_laeuft', 'Wird geleert …'), 'af-leeren-result');
            return fetch('/api/broker/ausgang/leeren', {
                method: 'POST', headers: authHeaders({ 'Content-Type': 'application/json' }), body: '{}'
            }).then(function (r) { return r.json().catch(function () { return {}; }); })
              .then(function (d) {
                  if (d && d.ok) {
                      self._ergebnis('ok', T('af.leeren_ok', 'Die Liste ist geleert.'), 'af-leeren-result');
                      // Der Server setzt dabei auch die Warnung am Zahnrad zurueck –
                      // das Zahnrad sofort nachziehen, nicht erst im Takt (die
                      // Warnungszeile laedt ``laden`` ohnehin mit).
                      self._zahnrad();
                      return self.laden();
                  }
                  self._ergebnis('fehler', self._fehlerText(d), 'af-leeren-result');
              })
              .catch(function (e) { self._ergebnis('fehler', T('af.fehler', 'Fehlgeschlagen') + ': ' + (e && e.message || e), 'af-leeren-result'); })
              .then(function () { if (knopf) knopf.disabled = false; });
        },

        _fehlerText: function (d) {
            var text = (d && d.grund && fz() && fz()._codeText(d.grund)) || (d && (d.meldung || d.error)) || '';
            var vorsatz = d && d.zurueck ? T('af.zurueck', 'Nicht angewendet, die vorherigen Freigaben gelten weiter') : T('af.fehler', 'Fehlgeschlagen');
            return vorsatz + (text ? ': ' + text : '');
        },

        // Statuszeile: "unbekannt" (nicht lesbar) wird nicht zu "aus" gemacht.
        statusText: function (d) {
            if (!d) return T('af.st_fehler', 'Der Zustand ließ sich nicht abfragen.');
            if (!d.skript) return T('af.st_ohne_skript', 'Dieser Server hat das Programm für den Ausgangsfilter noch nicht – erst ein Update einspielen.');
            if (!d.konfiguration) return T('af.st_keine', 'Nicht eingerichtet – ausgehende Verbindungen werden nicht gefiltert. Lege Freigaben an und schalte den Filter ein.');
            // Gezaehlt wie in der Tabelle, nicht die Zeilen der Datei
            var alle = zusammenfassen(zerlegen(d.text).zeilen).filter(function (r) { return r.roh == null; });
            var n = alle.filter(function (r) { return !r.block; }).length;
            var nb = alle.length - n;
            // Blockaden nur nennen, wenn es welche gibt
            var anzahl = T('af.st_anzahl', '{n} Freigaben.').replace('{n}', n)
                + (nb ? ' ' + T('af.st_blockaden', '{n} blockiert.').replace('{n}', nb) : '');
            // Entfernt (nicht geladen, kein Start-Eintrag) ist AUS, kein Fehler: der
            // Satz "nicht geladen – Speichern laedt ihn" liess das Entfernen wie
            // einen Defekt aussehen, und es wurde gleich wieder eingeschaltet
            // (ECHT 2026-11-28).
            if (d.geladen === false && d.unit !== 'enabled')
                return T('af.st_aus', 'Ausgeschaltet – ausgehende Verbindungen werden weder gefiltert noch aufgezeichnet. Die Freigaben bleiben gespeichert; der Schalter schaltet den Filter wieder ein.')
                    + ' ' + anzahl;
            var teile = [];
            if (d.geladen === null) teile.push(T('af.st_unbekannt', 'Ob der Filter geladen ist, ließ sich nicht prüfen.'));
            else if (!d.geladen) teile.push(T('af.st_nicht_geladen', 'Die Freigaben sind gespeichert, der Filter ist aber nicht geladen – der Schalter lädt ihn wieder.'));
            else if (d.policy === 'drop') teile.push(T('af.st_sperre', 'Sperrmodus: Verbindungen ohne Freigabe werden verworfen.'));
            // Mit Blockaden stimmt "nichts wird gesperrt" nicht mehr
            else if (nb) teile.push(T('af.st_protokoll_block', 'Protokollmodus: Verbindungen ohne Freigabe werden nur aufgezeichnet, blockierte Einträge verworfen.'));
            else teile.push(T('af.st_protokoll', 'Protokollmodus: nichts wird gesperrt, Verbindungen ohne Freigabe werden nur aufgezeichnet.'));
            teile.push(anzahl);
            teile.push(d.unit === 'enabled'
                ? T('af.st_start_an', 'Wird beim Systemstart geladen.')
                : T('af.st_start_aus', 'Wird beim Systemstart NICHT geladen.'));
            // Ohne den Dienst werden Namen weder erkannt noch geoeffnet
            if (d.geladen && d.namen_dienst === false) teile.push(T('af.st_namen_aus', 'DNS-Namen werden nicht erfasst, Freigaben mit Namen greifen nicht – einmal „Speichern und anwenden“ richtet das ein.'));
            if (d.gueltig === false) teile.push(T('af.st_ungueltig', 'Die gespeicherte Datei ist fehlerhaft:') + ' ' + (d.fehler || ''));
            return teile.join(' ');
        },

        zeigen: function (d) {
            this._daten = d;
            var st = $('af-status');
            if (st) st.textContent = this.statusText(d);
            var z = zerlegen(d && d.text);
            z.zeilen = zusammenfassen(z.zeilen);
            if (d && !d.konfiguration) z.modus = 'protokoll';
            this._stand = z;
            var m = $('af-modus');
            if (m) m.value = z.modus === 'sperre' ? 'sperre' : 'protokoll';
            this._tabelle();
            this._trefferZeigen(d);
            this._geleertZeigen(d);
            // Schalter: an = Kette geladen. Unbekannt (nicht lesbar) wird nicht zu
            // "aus" gemacht, sondern nicht bedienbar; ohne Skript gibt es nichts.
            var an = this._an(d);
            var cb = $('af-an');
            if (cb) {
                cb.checked = an;
                cb.disabled = this._belegt || !d || !d.skript || d.geladen === null;
            }
            var sp = $('af-speichern');
            if (sp) sp.style.display = an ? '' : 'none';
        },

        _an: function (d) { return !!(d && d.geladen === true); },
        _schalterZurueck: function () {
            var cb = $('af-an');
            if (cb) cb.checked = this._an(this._daten);
        },

        _tabelle: function () {
            var self = this;
            TABELLEN.forEach(function (tb) { self._tabelleIn($(tb.id), tb.block); });
            this._namenZeigen();
        },

        // Eine der beiden Tabellen zeichnen; die Zeilen tragen ihre Stelle im Stand
        _tabelleIn: function (box, block) {
            if (!box) return;
            var zeilen = (this._stand && this._stand.zeilen) || [];
            var hier = this._reihenfolge().filter(function (i) { return inTabelle(zeilen[i], block); });
            if (!hier.length) {
                box.innerHTML = '<div class="kb-hint">' + esc(block
                    ? T('af.leer_block', 'Nichts blockiert. Einträge aus der Liste darunter lassen sich mit „Blockieren“ hierher übernehmen.')
                    : T('af.leer', 'Noch keine Freigaben.')) + '</div>';
                return;
            }
            var weg = esc(block ? T('af.weg_block', 'Blockade löschen') : T('af.weg', 'Freigabe löschen'));
            var muell = window.JarvisIcons ? window.JarvisIcons.trash() : '';
            var sf = this._sortFrei;
            function th(nach, titel) { return kopfzelle('data-af-fsort', sf, nach, titel); }
            var html = '<table class="audit-table af-tabelle"><thead><tr>'
                + th('benutzer', T('af.sp_benutzer', 'Benutzer'))
                + th('proto', T('af.sp_proto', 'Protokoll'))
                + th('ports', T('af.sp_ports', 'Ports'))
                + th('ziele', T('af.sp_ziele', 'Ziele'))
                + th('notiz', T('af.sp_notiz', 'Notiz')) + '<th></th></tr></thead><tbody>';
            hier.forEach(function (i) {
                var r = zeilen[i];
                if (r.roh != null) {
                    html += '<tr data-af-roh="' + i + '"><td colspan="5"><code>' + esc(r.roh) + '</code></td>'
                        + '<td><button type="button" class="sec-btn small danger" data-af-weg="' + i + '" title="' + weg + '" aria-label="' + weg + '">' + muell + '</button></td></tr>';
                    return;
                }
                html += '<tr data-af-zeile="' + i + '">'
                    + '<td><input data-tabfill-nein="Freigabe im Ausgangsfilter – ein Beispielwert darf nicht per Tab zur Regel werden" type="text" data-f="benutzer" value="' + esc(r.benutzer) + '" placeholder="jarvis"></td>'
                    // Ein unbekannter Wert aus der Datei bleibt waehlbar, statt beim
                    // naechsten Speichern still zu "tcp" zu werden – das Skript meldet ihn
                    + '<td><select data-f="proto">' + PROTOKOLLE.concat(PROTOKOLLE.indexOf(r.proto) < 0 && r.proto ? [r.proto] : []).map(function (p) {
                        return '<option value="' + esc(p) + '"' + (r.proto === p ? ' selected' : '') + '>' + esc(p) + '</option>';
                    }).join('') + '</select></td>'
                    + '<td><input data-tabfill-nein="Freigabe im Ausgangsfilter – ein Beispielwert darf nicht per Tab zur Regel werden" type="text" data-f="ports" value="' + esc(r.ports) + '" placeholder="443"></td>'
                    + '<td><input data-tabfill-nein="Freigabe im Ausgangsfilter – ein Beispielwert darf nicht per Tab zur Regel werden" type="text" data-f="ziele" value="' + esc(r.ziele) + '" placeholder="*.beispiel.de"><div class="af-unter" data-af-unter></div></td>'
                    + '<td><input type="text" data-f="notiz" value="' + esc(r.notiz) + '"></td>'
                    + '<td><button type="button" class="sec-btn small danger" data-af-weg="' + i + '" title="' + weg + '" aria-label="' + weg + '">' + muell + '</button></td></tr>';
            });
            box.innerHTML = html + '</tbody></table>';
        },

        // Eingaben aus der Tabelle in den Stand zurueckholen
        _ausTabelle: function () {
            var self = this;
            if (!self._stand) return;
            TABELLEN.forEach(function (tb) {
                var box = $(tb.id);
                if (box) box.querySelectorAll('tr[data-af-zeile]').forEach(function (tr) {
                    var r = self._stand.zeilen[parseInt(tr.getAttribute('data-af-zeile'), 10)];
                    if (!r) return;
                    tr.querySelectorAll('[data-f]').forEach(function (el) { r[el.getAttribute('data-f')] = el.value.trim(); });
                });
            });
            var m = $('af-modus');
            if (m) self._stand.modus = m.value;
        },

        _zeileHinzu: function (r) {
            if (!this._stand) this._stand = zerlegen('');
            this._ausTabelle();
            r.neu = true;
            this._stand.zeilen.push(r);
            this._tabelle();
        },

        _trefferZeigen: function (d) {
            var box = $('af-treffer');
            if (!box) return;
            var alle = (d && d.treffer) || [];
            var zeilen = (this._stand && this._stand.zeilen) || [];
            var offen = alle.filter(function (t) { return !abgedeckt(t, zeilen); });
            this._treffer = sortieren(gruppieren(offen), this._sort.nach, this._sort.ab);
            // Nur bei geaendertem Inhalt neu zeichnen: ein Klick auf "Freigeben" direkt aus
            // einem bearbeiteten Feld loest erst dessen 'change' aus – ein ausgetauschter
            // Knopf bekaeme den Klick nicht mehr.
            var self = this;
            function setze(html) { if (html !== self._trefferHtml) box.innerHTML = self._trefferHtml = html; }
            if (!d) { setze(''); return; }
            if (!d.protokoll_lesbar) {
                setze('<div class="kb-hint">' + esc(T('af.tr_nicht_lesbar', 'Das Protokoll ließ sich nicht lesen.')) + '</div>');
                return;
            }
            // Ausgeblendetes nennen: "keine Verbindung ohne Freigabe" waere sonst falsch,
            // und eine eben uebernommene Freigabe wirkt erst nach dem Speichern
            var weg = alle.length === offen.length ? '' : '<div class="kb-hint" data-af-ausgeblendet>'
                + esc(T('af.tr_ausgeblendet', 'Einträge, die eine Freigabe oder Blockade aus den Tabellen oben abdeckt, sind ausgeblendet. Neue Freigaben und Blockaden gelten erst nach dem Speichern.')) + '</div>';
            if (!this._treffer.length) {
                // Nach dem Leeren nicht "in den letzten 24 Stunden": davor ist ausgeblendet
                var leer = d.geleert && d.geleert.ts > Date.now() / 1000 - (d.stunden || 24) * 3600
                    ? T('af.tr_leer_geleert', 'Seit dem Leeren der Liste gab es keine Verbindung ohne Freigabe.')
                    : T('af.tr_leer', 'In den letzten {h} Stunden gab es keine Verbindung ohne Freigabe.').replace('{h}', d.stunden || 24);
                setze(weg || '<div class="kb-hint">' + esc(leer) + '</div>');
                return;
            }
            function th(nach, titel) { return kopfzelle('data-af-sort', self._sort, nach, titel); }
            var html = '<table class="audit-table af-tabelle"><thead><tr>'
                + th('wirkung', T('af.sp_wirkung', 'Wirkung'))
                + th('benutzer', T('af.sp_benutzer', 'Benutzer'))
                + th('proto', T('af.sp_proto', 'Protokoll'))
                + th('ziel', T('af.sp_ziel', 'Ziel'))
                + th('ports', T('af.sp_ports', 'Ports'))
                + th('anzahl', T('af.sp_anzahl', 'Anzahl'))
                + th('zuletzt', T('af.sp_zuletzt', 'Zuletzt')) + '<th></th></tr></thead><tbody>';
            this._treffer.forEach(function (t, i) {
                var zeit = t.zuletzt ? new Date(t.zuletzt * 1000).toLocaleString() : '';
                var geht = !!vorschlag(t), namen = t.namen || [], wahl = zielWahl(t);
                var ziel = namen.length
                    ? '<div class="af-name" title="' + esc(namen.join('\n')) + '">' + esc(namen[0])
                        + (namen.length > 1 ? ' <span class="af-unter">' + esc(T('af.weitere', '… und {n} weitere').replace('{n}', namen.length - 1)) + '</span>' : '') + '</div>'
                    : '<div class="af-unter" data-af-ptr="' + esc(t.ziel) + '"></div>';
                html += '<tr><td>' + esc(wirkung(t)) + '</td>'
                    + '<td>' + esc(werText(t)) + '</td><td>' + esc(t.proto) + '</td><td>' + ziel + '<span data-af-ip="' + esc(t.ziel) + '">' + esc(t.ziel) + '</span></td>'
                    + '<td>' + esc(String(t.port || '–').replace(/,/g, ', ')) + '</td><td>' + esc(t.anzahl) + '</td><td>' + esc(zeit) + '</td>'
                    + '<td class="af-tun">' + (geht && wahl.length > 1 ? '<select data-af-wahl aria-label="' + esc(T('af.wahl', 'Was freigegeben wird')) + '">' + wahl.map(function (w) {
                        return '<option value="' + esc(w) + '">' + esc(w) + '</option>';
                    }).join('') + '</select>' : '') + (geht ? '<button type="button" class="sec-btn small" data-af-frei="' + i + '">' + esc(T('af.freigeben', 'Freigeben')) + '</button>'
                        + '<button type="button" class="sec-btn small" data-af-block="' + i + '" title="' + esc(T('af.blockieren_titel', 'In die Liste „Blockiert“ übernehmen: wird nach dem Speichern verworfen, ohne aufgezeichnet zu werden, und erscheint hier nicht mehr.')) + '">'
                        + esc(T('af.blockieren', 'Blockieren')) + '</button>' : '') + '</td></tr>';
            });
            setze(html + '</tbody></table>' + weg);
            this._namenZeigen();
        },

        // ── KI-Analyse (2026-12-09, backend/ausgang_ki.py) ───────────────────
        // Befunde rechnet der Server ohne Modell; Bewertung und Vorschlaege kommen
        // von einem INTERNEN Modell, jede Zeile vom Skript geprueft. Gespeichert
        // wird hier nie: "In die Tabelle uebernehmen" ersetzt nur die Bearbeitung,
        // angewandt wird wie immer mit Freigabe-Code. Je gueltigem Vorschlag ein
        // Kaestchen (vorbelegt an, ausser bei Freigaben, die etwas oeffnen); eine
        // Teilauswahl baut und prueft der Server.
        _kiWahl: {},

        kiAnalyse: function () {
            var self = this, knopf = $('af-ki-start'), box = $('af-ki-ergebnis');
            // Bewusst doppelt zum gesperrten Knopf: ein Aufruf aus dem Code geht an ihm vorbei
            if (!box || this._kiLaeuft) return Promise.resolve();
            this._kiLaeuft = true;
            if (knopf) knopf.disabled = true;
            box.style.display = '';
            box.innerHTML = '<div class="kb-hint" style="margin:0;"><span class="jv-pkg-spin"></span> '
                + esc(T('af.ki.laeuft', 'Die Freigaben werden analysiert … das interne Modell braucht dafür einige Minuten.')) + '</div>';
            return fetch('/api/broker/ausgang/ki-analyse', { method: 'POST', headers: authHeaders({ 'Content-Type': 'application/json' }), body: '{}' })
                .then(function (r) { return r.json().catch(function () { return { ok: false, fehler: 'antwort' }; }); })
                .catch(function () { return { ok: false, fehler: 'netz' }; })
                .then(function (d) {
                    self._ki = d;
                    self._kiWahl = {};
                    // Vorab angehakt nur, was nichts Neues oeffnet (Befund Q14): eine neue
                    // oder erweiterte Freigabe waehlt der Administrator selbst. Fehlt die
                    // Angabe (alter Server), ist nichts vorab angehakt.
                    ((d && d.vorschlaege) || []).forEach(function (v) { if (v.gueltig && v.oeffnet === false) self._kiWahl[v.nr] = true; });
                    self._kiZeigen(d);
                    self._kiLaeuft = false;
                    if (knopf) knopf.disabled = false;
                    return d;
                });
        },

        _kiText: function (art, wert, fallback) {
            return esc(T('af.ki.' + art, fallback)).replace('{wert}', esc(wert == null ? '' : wert));
        },

        _kiZeigen: function (d) {
            var box = $('af-ki-ergebnis');
            if (!box || !d) return;
            var self = this, h = '';
            if (!d.ok) {
                box.innerHTML = '<div class="sec-ssh-result fehler">'
                    + esc(T('af.ki.f_' + (d.fehler || 'status_fehlt'), T('af.ki.f_status_fehlt', 'Der Zustand des Filters ließ sich nicht abfragen.'))) + '</div>';
                return;
            }
            // Nutzung: ohne Zaehler ist "ungenutzt" nicht entscheidbar – das steht oben
            // Unter einer Stunde stuende "seit 0 Stunden" da (DEV 09.12.)
            h += '<div class="kb-hint" style="margin:0 0 6px;">' + (d.zaehler_zur_konf
                ? ((d.laufzeit_stunden || 0) < 1
                    ? esc(T('af.ki.zaehlt_kurz', 'Nutzung je Freigabe gezählt seit weniger als einer Stunde – eine 0 sagt noch nichts.'))
                    : esc(T('af.ki.zaehlt', 'Nutzung je Freigabe gezählt seit {h} Stunden.').replace('{h}', Math.round(d.laufzeit_stunden))))
                : esc(T('af.ki.zaehlt_nicht', 'Wie oft eine Freigabe benutzt wird, ist noch unbekannt – der Filter zählt mit, sobald er einmal gespeichert und angewendet wurde.'))) + '</div>';
            if (d.bewertung) {
                h += '<div style="font-size:0.82rem;font-weight:600;margin:6px 0 4px;">' + esc(T('af.ki.bewertung', 'Einschätzung'))
                    + (d.modell ? ' <span class="af-unter">(' + esc(d.modell) + ')</span>' : '') + '</div>'
                    + '<div class="af-ki-text">' + esc(d.bewertung) + '</div>';
            }
            var bef = d.befunde || [];
            h += '<div style="font-size:0.82rem;font-weight:600;margin:10px 0 4px;">' + esc(T('af.ki.befunde', 'Befunde')) + '</div>';
            if (!bef.length) h += '<div class="kb-hint" style="margin:0;">' + esc(T('af.ki.keine_befunde', 'Keine Auffälligkeiten.')) + '</div>';
            else {
                h += '<div class="af-box"><table class="audit-table af-tabelle"><thead><tr><th>' + esc(T('af.ki.sp_zeile', 'Zeile')) + '</th><th>'
                    + esc(T('af.ki.sp_regel', 'Regel')) + '</th><th>' + esc(T('af.ki.sp_befund', 'Befund')) + '</th></tr></thead><tbody>';
                bef.forEach(function (b) {
                    h += '<tr><td>' + esc(b.zeile == null ? '–' : b.zeile) + '</td><td><code>' + esc(b.text) + '</code></td><td>'
                        + self._kiText('b_' + b.art, b.wert, b.art) + '</td></tr>';
                });
                h += '</tbody></table></div>';
            }
            if (d.ki_fehler) {
                h += '<div class="sec-ssh-result fehler" style="margin-top:8px;">' + esc(T('af.ki.f_' + d.ki_fehler, T('af.ki.f_modell_fehler', 'Das Modell hat nicht geantwortet – die Befunde oben gelten trotzdem.')))
                    + (d.ki_detail ? ' (' + esc(d.ki_detail) + ')' : '') + '</div>';
            }
            var vs = d.vorschlaege || [];
            if (!d.ki_fehler) {
                h += '<div style="font-size:0.82rem;font-weight:600;margin:10px 0 4px;">' + esc(T('af.ki.vorschlaege', 'Vorschläge')) + '</div>';
                if (!vs.length) h += '<div class="kb-hint" style="margin:0;">' + esc(T('af.ki.keine_vorschlaege', 'Das Modell schlägt keine Änderung vor.')) + '</div>';
            }
            if (vs.length) {
                h += '<div class="af-box"><table class="audit-table af-tabelle"><thead><tr><th class="af-ki-wahl-sp">' + esc(T('af.ki.sp_wahl', 'Übernehmen'))
                    + '</th><th>' + esc(T('af.ki.sp_aktion', 'Änderung')) + '</th><th>'
                    + esc(T('af.ki.sp_zeile', 'Zeile')) + '</th><th>' + esc(T('af.ki.sp_vorher', 'Bisher')) + '</th><th>' + esc(T('af.ki.sp_nachher', 'Neu'))
                    + '</th><th>' + esc(T('af.ki.sp_risiko', 'Risiko')) + '</th><th>' + esc(T('af.ki.sp_grund', 'Begründung')) + '</th></tr></thead><tbody>';
                vs.forEach(function (v) {
                    var risiko = v.gueltig
                        ? '<span class="af-ki-risiko af-ki-' + esc(v.risiko) + '">' + esc(T('af.ki.r_' + v.risiko, v.risiko)) + '</span>'
                        : esc(T('af.ki.verworfen', 'verworfen')) + ': ' + esc(T('af.ki.v_' + v.fehler, v.fehler) + (v.meldung ? ' – ' + v.meldung : ''));
                    // Nur ein gueltiger Vorschlag ist waehlbar – ein verworfener hat kein Kaestchen
                    var wahl = v.gueltig
                        ? '<input type="checkbox" class="af-ki-wahl" data-af-ki-nr="' + esc(v.nr) + '"' + (self._kiWahl[v.nr] ? ' checked' : '')
                            + ' title="' + esc(T('af.ki.wahl_titel', 'Diesen Vorschlag in die Tabelle übernehmen')) + '"'
                            + ' aria-label="' + esc(T('af.ki.wahl_titel', 'Diesen Vorschlag in die Tabelle übernehmen')) + '">'
                        : '';
                    h += '<tr' + (v.gueltig ? '' : ' class="af-ruht"') + '><td class="af-ki-wahl-sp">' + wahl + '</td><td>' + esc(T('af.ki.a_' + v.aktion, v.aktion)) + '</td><td>'
                        + esc(v.zeile == null ? '–' : v.zeile) + '</td><td class="af-ki-regel">' + (v.alt ? '<code>' + esc(v.alt) + '</code>' : '–') + '</td><td class="af-ki-regel">'
                        + (v.neu ? '<code>' + esc(v.neu) + '</code>' : '–') + '</td><td>' + risiko + '</td><td class="af-ki-grund">' + esc(v.grund) + '</td></tr>';
                });
                h += '</tbody></table></div>';
            }
            // Alle zusammen ungueltig: Hinweis, aber der Knopf bleibt – eine Teilauswahl
            // kann gueltig sein (prueft der Server beim Uebernehmen)
            if (d.neu_gueltig === false) {
                h += '<div class="sec-ssh-result fehler" style="margin-top:8px;">' + esc(T('af.ki.neu_ungueltig', 'Alle Vorschläge zusammen ergeben keine gültige Konfiguration – einzelne abwählen und dann übernehmen.'))
                    + (d.neu_fehler ? ' (' + esc(d.neu_fehler) + ')' : '') + '</div>';
            }
            if (vs.some(function (v) { return v.gueltig; })) {
                h += '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:8px;">'
                    + '<button type="button" id="af-ki-uebernehmen" class="sec-btn">' + esc(T('af.ki.uebernehmen', 'In die Tabelle übernehmen')) + '</button>'
                    + '<span class="kb-hint" style="margin:0;">' + esc(T('af.ki.uebernehmen_hinweis', 'Übernimmt die angehakten Vorschläge in die Tabelle – gespeichert wird erst mit „Speichern und anwenden“.')) + '</span></div>';
            }
            h += '<div id="af-ki-result" class="sec-ssh-result" style="display:none;margin-top:6px;"></div>';
            box.innerHTML = h;
            box.style.display = '';
            this._kiKnopfStand();
        },

        // Nummern der angehakten GUELTIGEN Vorschlaege, in der Folge der Liste
        _kiGewaehlt: function () {
            var self = this;
            return ((this._ki && this._ki.vorschlaege) || []).filter(function (v) { return v.gueltig && self._kiWahl[v.nr]; })
                .map(function (v) { return v.nr; });
        },

        _kiKnopfStand: function () {
            var k = $('af-ki-uebernehmen');
            if (k) k.disabled = !!this._kiUebernimmt || !this._kiGewaehlt().length;
        },

        // Alle gueltigen angehakt: der schon gepruefte Gesamttext der Analyse, ohne
        // Server. Teilauswahl: der Server baut den Text aus SEINER letzten Analyse
        // und laesst ihn pruefen (der Browser schickt nur Nummern). Gespeichert wird nie.
        kiUebernehmen: function () {
            var self = this, d = this._ki;
            if (!d || !d.ok || !this._stand || this._kiUebernimmt) return Promise.resolve(false);
            var gueltige = (d.vorschlaege || []).filter(function (v) { return v.gueltig; });
            var nr = this._kiGewaehlt();
            if (!nr.length) return Promise.resolve(false);
            if (nr.length === gueltige.length) {
                if (d.neu_gueltig !== true || !d.neu_text) {
                    this._ergebnis('fehler', T('af.ki.neu_ungueltig', 'Alle Vorschläge zusammen ergeben keine gültige Konfiguration – einzelne abwählen und dann übernehmen.')
                        + (d.neu_fehler ? ' (' + d.neu_fehler + ')' : ''), 'af-ki-result');
                    return Promise.resolve(false);
                }
                return Promise.resolve(this._kiEinsetzen(d.neu_text));
            }
            this._kiUebernimmt = true;
            this._kiKnopfStand();
            this._ergebnis('laeuft', T('af.ki.auswahl_laeuft', 'Die Auswahl wird geprüft …'), 'af-ki-result');
            return fetch('/api/broker/ausgang/ki-auswahl', { method: 'POST', headers: authHeaders({ 'Content-Type': 'application/json' }),
                                                            body: JSON.stringify({ nr: nr }) })
                .then(function (r) { return r.json().catch(function () { return { ok: false, fehler: 'antwort' }; }); })
                .catch(function () { return { ok: false, fehler: 'netz' }; })
                .then(function (a) {
                    self._kiUebernimmt = false;
                    self._kiKnopfStand();
                    if (!a || !a.ok) {
                        self._ergebnis('fehler', T('af.ki.f_' + ((a && a.fehler) || 'antwort'), T('af.ki.f_antwort', 'Der Server hat keine lesbare Antwort geliefert.')), 'af-ki-result');
                        return false;
                    }
                    if (a.neu_gueltig !== true || !a.neu_text) {
                        self._ergebnis('fehler', T('af.ki.auswahl_ungueltig', 'Die ausgewählten Vorschläge ergeben zusammen keine gültige Konfiguration.')
                            + (a.neu_fehler ? ' (' + a.neu_fehler + ')' : ''), 'af-ki-result');
                        return false;
                    }
                    return self._kiEinsetzen(a.neu_text);
                });
        },

        _kiEinsetzen: function (text) {
            // Ungespeicherte Eingaben in der Tabelle gingen verloren – vorher fragen
            this._ausTabelle();
            var bearbeitet = this._daten && zusammensetzen(this._stand) !== (function (t) {
                var z = zerlegen(t); z.zeilen = zusammenfassen(z.zeilen); return zusammensetzen(z);
            })(this._daten.text);
            if (bearbeitet && !window.confirm(T('af.ki.frage_ersetzen', 'Die Tabelle enthält ungespeicherte Änderungen. Durch den Vorschlag ersetzen?'))) {
                this._ergebnis('ok', '', 'af-ki-result');
                return false;
            }
            var z = zerlegen(text);
            z.zeilen = zusammenfassen(z.zeilen);
            this._stand = z;
            var m = $('af-modus');
            if (m) m.value = z.modus === 'sperre' ? 'sperre' : 'protokoll';
            this._tabelle();
            this._trefferZeigen(this._daten);
            this._ergebnis('ok', T('af.ki.uebernommen', 'Vorschlag in die Tabelle übernommen – noch nicht gespeichert. Prüfen, dann „Speichern und anwenden“.'), 'af-ki-result');
            return true;
        },

        _ergebnis: function (art, text, id) {
            var el = $(id || 'af-result');
            if (!el) return;
            el.className = 'sec-ssh-result ' + (art === 'fehler' ? 'fehler' : 'ok');
            if (art === 'laeuft') el.innerHTML = '<span class="jv-pkg-spin"></span> ' + esc(text);
            else el.textContent = text || '';
            el.style.display = text ? '' : 'none';
        },

        // Eine leere Zelle wuerde das Skript ablehnen – hier schon mit Zeilennummer.
        // null = alles ausgefuellt, sonst {n, block}: n-te Zeile ihrer Tabelle.
        _leereZeile: function () {
            var zeilen = (this._stand && this._stand.zeilen) || [];
            var folge = this._reihenfolge();
            for (var i = 0; i < zeilen.length; i++) {
                var r = zeilen[i];
                if (r.roh != null) continue;
                // Gezaehlt wird, wie es der Benutzer sieht: in SEINER Tabelle
                if (!r.benutzer || !r.proto || !r.ports || !r.ziele) {
                    var block = !!r.block;
                    return { n: folge.filter(function (j) { return inTabelle(zeilen[j], block); }).indexOf(i) + 1, block: block };
                }
            }
            return null;
        },

        // vomSchalter: Einschalten ('speichern') bzw. Ausschalten ('entfernen')
        // ueber den Schalter – jeder Abbruch stellt ihn auf den Server-Stand zurueck.
        senden: function (aktion, vomSchalter) {
            var self = this;
            function abbruch() { if (vomSchalter) self._schalterZurueck(); }
            self._ausTabelle();
            var body = { aktion: aktion };
            if (aktion !== 'entfernen') {
                var leer = self._leereZeile();
                if (leer) {
                    self._ergebnis('fehler', (leer.block
                        ? T('af.leeres_feld_block', 'Blockade {n}: Benutzer, Protokoll, Ports und Ziele müssen ausgefüllt sein („-“ = alle Ports).')
                        : T('af.leeres_feld', 'Freigabe {n}: Benutzer, Protokoll, Ports und Ziele müssen ausgefüllt sein („-“ = alle Ports, „*“ = jedes Ziel).')).replace('{n}', leer.n));
                    abbruch();
                    return;
                }
                body.text = zusammensetzen(self._stand);
            }
            if (aktion !== 'pruefen') {
                var frage = aktion === 'entfernen'
                    ? T('af.frage_entfernen', 'Ausgangsfilter ausschalten? Danach werden ausgehende Verbindungen weder gefiltert noch aufgezeichnet. Die Freigaben bleiben gespeichert.')
                    : (self._stand.modus === 'sperre'
                        ? T('af.frage_sperre', 'Im Sperrmodus speichern? Jede Verbindung ohne Freigabe wird ab sofort verworfen – fehlt eine Freigabe, fällt die betroffene Funktion aus.')
                        : (vomSchalter
                            ? T('af.frage_an', 'Ausgangsfilter mit den Freigaben aus der Tabelle einschalten?')
                            : T('af.frage_speichern', 'Freigaben speichern und anwenden?')));
                // Blockaden verwerfen auch im Protokollmodus – das sagt die Rueckfrage dazu
                var bl = aktion === 'entfernen' ? 0 : self._stand.zeilen.filter(function (r) { return r.block && r.roh == null; }).length;
                if (bl && self._stand.modus !== 'sperre')
                    frage += '\n\n' + T('af.frage_block', '{n} blockierte Einträge werden ab sofort verworfen – auch im Modus „Nur aufzeichnen“.').replace('{n}', bl);
                if (!window.confirm(frage)) { abbruch(); return; }
                var c = fz() ? fz()._code() : window.prompt(T('security.broker_code_prompt', 'Freigabe-Code:'), '');
                if (c === null) { abbruch(); return; }
                body.nachweis = String(c).replace(/\D/g, '');
            }
            self._belegt = true;
            ['af-pruefen', 'af-speichern', 'af-an'].forEach(function (id) { var b = $(id); if (b) b.disabled = true; });
            self._ergebnis('laeuft', aktion === 'pruefen' ? T('af.prueft', 'Wird geprüft …') : T('af.laeuft', 'Wird angewendet …'));
            return fetch('/api/broker/ausgang', {
                method: 'POST', headers: authHeaders({ 'Content-Type': 'application/json' }),
                body: JSON.stringify(body)
            }).then(function (r) { return r.json().catch(function () { return {}; }); })
              .then(function (d) {
                  if (d && d.ok) {
                      self._ergebnis('ok', aktion === 'pruefen'
                          ? T('af.ok_pruefen', 'Die Freigaben sind gültig ({n} Regeln). Gespeichert ist noch nichts.').replace('{n}', d.regeln == null ? '?' : d.regeln)
                            + (d.blockaden > 0 ? ' ' + T('af.ok_pruefen_block', 'Dazu {n} Blockaderegeln.').replace('{n}', d.blockaden) : '')
                          : (aktion === 'entfernen' ? T('af.ok_entfernen', 'Der Ausgangsfilter ist ausgeschaltet.') : T('af.ok_speichern', 'Gespeichert und angewendet.'))
                          + (d.entfernt > 0 ? ' ' + T('af.ok_warnung', 'Die Warnung am Zahnrad ist zurückgesetzt; was weiterhin abgewiesen wird, meldet sich dort neu.') : ''));
                      if (aktion !== 'pruefen') self._zahnrad();
                  } else {
                      self._ergebnis('fehler', self._fehlerText(d));
                  }
                  return d;
              })
              .catch(function (e) { self._ergebnis('fehler', T('af.fehler', 'Fehlgeschlagen') + ': ' + (e && e.message || e)); })
              .then(function (d) {
                  self._belegt = false;
                  ['af-pruefen', 'af-speichern'].forEach(function (id) { var b = $(id); if (b) b.disabled = false; });
                  // Nach Pruefen bleibt die Bearbeitung stehen; sonst den Server-Stand zeigen.
                  // Ein gescheiterter Schalter-Klick behaelt die Tabelle (die Eingaben
                  // gingen sonst verloren) und springt nur selbst zurueck.
                  if (aktion !== 'pruefen' && d && d.ok) return self.laden();
                  var cb = $('af-an');
                  if (cb) cb.disabled = !self._daten || !self._daten.skript || self._daten.geladen === null;
                  abbruch();
              });
        }
    };

    // Rechenhelfer fuer den Waechter (tests/test_ausgangsfilter_ui.js)
    Af._rechnen = { zerlegen: zerlegen, zusammensetzen: zusammensetzen, vorschlag: vorschlag, inTabelle: inTabelle,
                    zusammenfassen: zusammenfassen, abgedeckt: abgedeckt, protoDeckt: protoDeckt, gruppieren: gruppieren,
                    sortieren: sortieren, adressen: adressen, musterTrifft: musterTrifft, zielWahl: zielWahl };
    window.Ausgangsfilter = Af;

    var sprache = window._lang;
    window.addEventListener('jarvis-lang-changed', function () {
        if (window._lang === sprache) return;
        sprache = window._lang;
        // Bearbeitung behalten: nur neu zeichnen, nicht neu zerlegen
        if (Af._gezeigt) {
            Af._ausTabelle();
            var st = $('af-status');
            if (st) st.textContent = Af.statusText(Af._daten);
            Af.warnungZeigen(Af._ue);
            Af._tabelle();
            Af._trefferZeigen(Af._daten);
            Af._geleertZeigen(Af._daten);
            if (Af._ki && !Af._kiLaeuft) Af._kiZeigen(Af._ki);
        }
    });
})();
