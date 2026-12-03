/*
 * Programmcode schuetzen (Haertung D3) – KI & System -> System-Einstellungen.
 *
 * Ein Schalter wie der Startschutz, aber mit einem Vorgang, der Minuten dauert: beim
 * Einschalten baut der Root-Broker die Python-Umgebung neu (backend/broker/code_schutz.py)
 * und startet den Dienst einmal neu. Der Stand steht deshalb auf dem Server, nicht hier –
 * wer die Seite neu laedt oder waehrend des Neustarts ins Leere fragt, sieht danach
 * denselben Vorgang weiterlaufen.
 *
 * Nach dem Start braucht der Vorgang einen Augenblick, bis er seinen Stand schreibt. Bis
 * dahin kennt ihn die Statusantwort nicht – das ist "noch nicht da", nicht "zu Ende". (Auf
 * DEV fragte die Seite deshalb am 2026-12-03 genau einmal und blieb auf "Wird vorbereitet"
 * stehen, waehrend der Server nach gut 6 Minuten laengst fertig war.)
 *
 * Vor dem Einschalten fragt die Seite den Broker, ob es ueberhaupt ginge ("pruefen",
 * aendert nichts). Ein und Aus brauchen den Freigabe-Code (wie fernzugang.js).
 */
(function () {
    'use strict';

    function token() { return window.JarvisSitzung.token(); }
    function authHeaders(extra) { return Object.assign({ 'Authorization': 'Bearer ' + token() }, extra || {}); }
    function $(id) { return document.getElementById(id); }
    function T(key, def) {
        var v = (typeof window.t === 'function') ? window.t(key) : key;
        return (v && v !== key) ? v : def;
    }
    function json(r) { return r.json().catch(function () { return {}; }); }

    var TAKT_MS = 3000;
    var OHNE_MELDUNG_MAX = 20;      // so viele Abfragen (rund 1 Minute) darf der Vorgang unbekannt bleiben

    var Cs = {
        _gebunden: false,
        _gezeigt: false,
        _stand: null,
        _wecker: null,
        _beobachtet: '',    // Kennung des Vorgangs, dessen Ende hier gemeldet werden soll
        _art: '',           // was hier gestartet wurde, bis der Vorgang sich selbst meldet
        _ohneMeldung: 0,

        onShow: function () { this._bind(); this._gezeigt = true; return this.laden(); },

        _bind: function () {
            if (this._gebunden) return;
            this._gebunden = true;
            var self = this, cb = $('csz-an');
            // Nur auf 'change' hoeren – das <label> schaltet selbst um
            if (cb) cb.addEventListener('change', function () { self.umschalten(cb.checked); });
        },

        laden: function () {
            var self = this;
            return fetch('/api/broker/code/status', { headers: authHeaders() })
                .then(function (r) {
                    // Abgelaufene Anmeldung: weiterfragen hilft nicht, der Vorgang laeuft trotzdem
                    if (self._beobachtet && (r.status === 401 || r.status === 403)) { self._abgemeldet(); return; }
                    return json(r).then(function (d) { self.zeigen(d && d.ok ? d : null); });
                })
                .catch(function () { self.zeigen(null); });
        },

        // "Nicht abfragbar" wird nicht zu "nicht geschuetzt" gemacht
        statusText: function (d) {
            if (!d) return T('csz.st_fehler', 'Der Zustand ließ sich nicht abfragen.');
            if (d.an && d.wirksam) return T('csz.st_an', 'Geschützt. Der Dienst kann sein eigenes Programm nicht ändern.');
            if (d.an && !d.abweichung) return T('csz.st_laeuft', 'Eingeschaltet. Gerade läuft ein Vorgang.');
            if (d.an) return T('csz.st_problem', 'Eingeschaltet, aber nicht wirksam: {pfad} ist änderbar. Ein Neustart des Root-Brokers behebt das meistens.').replace('{pfad}', d.abweichung);
            return T('csz.st_aus', 'Nicht geschützt. Wer den Dienst übernimmt, kann das Programm dauerhaft verändern.');
        },

        schrittText: function (lauf) {
            var s = {
                holen: T('csz.s_holen', 'Programmstand wird frisch geholt und geprüft …'),
                laden: T('csz.s_laden', 'Pakete werden geladen und gebaut. Das dauert einige Minuten, der Dienst läuft weiter …'),
                einspielen: T('csz.s_einspielen', 'Pakete werden eingespielt …'),
                umstellen: T('csz.s_umstellen', 'Wird umgestellt, der Dienst ist kurz nicht erreichbar …'),
                start: T('csz.s_start', 'Der Dienst startet …'),
                zurueck: T('csz.s_zurueck', 'Der vorige Zustand wird wiederhergestellt …'),
                festhalten: T('csz.s_festhalten', 'Prüfsummen werden festgehalten …')
            }[lauf.schritt];
            return s || T('csz.s_start_allg', 'Wird vorbereitet …');
        },

        zeigen: function (d) {
            // Waehrend der Dienst neu startet, antwortet niemand: den letzten Stand
            // stehen lassen, solange hier ein Vorgang beobachtet wird.
            if (!d && this._beobachtet) return this._wieder();
            this._stand = d;
            var lauf = (d && d.lauf) || {}, laeuft = !!lauf.laeuft, cb = $('csz-an');
            var wartet = !!this._beobachtet && !laeuft && lauf.kennung !== this._beobachtet;
            if (wartet && ++this._ohneMeldung > OHNE_MELDUNG_MAX) {
                wartet = false;
                this._beobachtet = '';
                this._ergebnis('fehler', T('csz.verloren', 'Zu diesem Vorgang gibt es keine Rückmeldung mehr. Der Zustand oben ist der aktuelle.'));
            }
            if (cb) {
                cb.checked = wartet ? this._art === 'an' : !!(d && d.an) || (laeuft && lauf.art === 'an');
                cb.disabled = !d || laeuft || wartet;
            }
            var st = $('csz-status');
            if (st) st.textContent = this.statusText(d);
            if (wartet) {
                this._laufend({ art: this._art });
                return this._wieder();
            }
            if (laeuft) {
                this._beobachtet = lauf.kennung;
                this._ohneMeldung = 0;
                this._laufend(lauf);
                return this._wieder();
            }
            if (this._beobachtet && this._beobachtet === lauf.kennung) {
                this._beobachtet = '';
                this._fertig(lauf);
            }
        },

        _wieder: function () {
            var self = this;
            clearTimeout(this._wecker);
            this._wecker = setTimeout(function () { self.laden(); }, TAKT_MS);
        },

        _abgemeldet: function () {
            clearTimeout(this._wecker);
            this._beobachtet = '';
            this._ergebnis('fehler', T('csz.abgemeldet', 'Die Anmeldung ist abgelaufen. Der Vorgang läuft auf dem Server weiter, nach dem Anmelden steht hier der Stand.'));
        },

        // Wo steht er? Schritt, Paket und was gerade lange dauert
        standText: function (lauf) {
            var teile = [], p = lauf.paket;
            function setze(text, n, m) { return text.replace('{n}', n).replace('{m}', m); }
            if (lauf.schritt_nr && lauf.schritte > 1) teile.push(setze(T('csz.f_schritt', 'Schritt {n} von {m}'), lauf.schritt_nr, lauf.schritte));
            if (p && p.von) teile.push(setze(T('csz.f_paket', 'Paket {n} von {m}'), p.nr, p.von));
            if (p && p.name) teile.push(p.bau ? T('csz.f_bau', '{paket} wird gebaut, große Pakete brauchen einige Minuten').replace('{paket}', function () { return p.name; }) : p.name);
            return teile.join(' · ');
        },

        dauerText: function (lauf) {
            var s = lauf.dauer_s, teile = [];
            if (s >= 0) teile.push(T('csz.f_zeit', 'Läuft seit {zeit} min.').replace('{zeit}', Math.floor(s / 60) + ':' + ('0' + s % 60).slice(-2)));
            if (lauf.art === 'an') teile.push(T('csz.f_dauer', 'Meist dauert es 5 bis 20 Minuten. Die Seite kann geschlossen werden, der Vorgang läuft auf dem Server weiter.'));
            return teile.join(' ');
        },

        // Einmal aufbauen, danach nur fuellen – sonst faengt der Kreis bei jeder Abfrage neu an
        _laufend: function (lauf) {
            var el = $('csz-result');
            if (!el) return;
            if (!el.querySelector('.vis-progress-bar')) {
                this._ergebnis('laeuft', ' ');
                var text = document.createElement('span');
                text.className = 'csz-schritt';
                el.replaceChild(text, el.lastChild);
                ['csz-stand', 'vis-progress-bar', 'csz-dauer'].forEach(function (k) {
                    var z = document.createElement('div');
                    z.className = k;
                    el.appendChild(z);
                });
                var balken = el.querySelector('.vis-progress-bar'), fuell = document.createElement('div');
                balken.setAttribute('role', 'progressbar');
                balken.setAttribute('aria-valuemin', '0');
                balken.setAttribute('aria-valuemax', '100');
                fuell.className = 'vis-progress-fill vis-progress-pulse';
                balken.appendChild(fuell);
            }
            function fuelle(klasse, inhalt) {
                var z = el.querySelector(klasse);
                z.textContent = inhalt;
                z.style.display = inhalt ? '' : 'none';
            }
            fuelle('.csz-schritt', this.schrittText(lauf));
            fuelle('.csz-stand', this.standText(lauf));
            fuelle('.csz-dauer', this.dauerText(lauf));
            var b = el.querySelector('.vis-progress-bar'), hat = typeof lauf.prozent === 'number';
            b.style.display = hat ? '' : 'none';
            if (hat) {
                // Ein Rest bleibt sichtbar: bei 0 saehe man keinen Balken, nur eine Linie
                b.firstChild.style.width = Math.max(2, Math.min(100, lauf.prozent)) + '%';
                b.setAttribute('aria-valuenow', String(lauf.prozent));
            }
        },

        _fertig: function (lauf) {
            if (!lauf.erfolg) {
                return this._ergebnis('fehler', T('csz.fehler', 'Fehlgeschlagen, der vorige Zustand gilt weiter') + (lauf.fehler ? ': ' + lauf.fehler : ''));
            }
            if (lauf.art === 'aus') return this._ergebnis('ok', T('csz.ok_aus', 'Der Schutz ist ausgeschaltet.'));
            if (lauf.art !== 'an') return this._ergebnis('ok', T('csz.ok_pakete', 'Pakete eingespielt.'));
            var weg = lauf.aussortiert || [], text = T('csz.ok_an', 'Der Programmcode ist geschützt.');
            if (weg.length) {
                text += ' ' + T('csz.aussortiert', '{n} Datei(en) gehörten nicht zum Programm und wurden beiseitegelegt: {liste}')
                    .replace('{n}', weg.length).replace('{liste}', weg.slice(0, 8).join(', ') + (weg.length > 8 ? ' …' : ''));
            }
            this._ergebnis('ok', text);
        },

        _ergebnis: function (art, text) {
            var el = $('csz-result');
            if (!el) return;
            el.className = 'sec-ssh-result ' + (art === 'fehler' ? 'fehler' : 'ok');
            el.textContent = '';
            if (art === 'laeuft') {
                var k = document.createElement('span');
                k.className = 'jv-pkg-spin';
                el.appendChild(k);
                el.appendChild(document.createTextNode(' '));
            }
            el.appendChild(document.createTextNode(text || ''));
            el.style.display = text ? '' : 'none';
        },

        _post: function (rumpf) {
            return fetch('/api/broker/code', {
                method: 'POST', headers: authHeaders({ 'Content-Type': 'application/json' }), body: JSON.stringify(rumpf)
            }).then(json);
        },

        umschalten: function (an) {
            var self = this, cb = $('csz-an');
            function zurueck() { self.zeigen(self._stand); }
            function fehler(d) {
                var text = (d && d.grund && window.Fernzugang._codeText(d.grund)) || (d && (d.meldung || d.error)) || '';
                self._ergebnis('fehler', T('csz.abgelehnt', 'Nicht gestartet') + (text ? ': ' + text : ''));
                zurueck();
            }
            function los(frage) {
                if (!window.confirm(frage)) { zurueck(); return; }
                var code = window.Fernzugang._code();
                if (code === null) { zurueck(); return; }
                self._ergebnis('laeuft', T('csz.s_start_allg', 'Wird vorbereitet …'));
                return self._post({ aktion: an ? 'an' : 'aus', nachweis: code }).then(function (d) {
                    if (!d || !d.ok) return fehler(d);
                    self._beobachtet = d.kennung;
                    self._art = an ? 'an' : 'aus';
                    self._ohneMeldung = 0;
                    return self.laden();
                });
            }
            if (cb) cb.disabled = true;
            if (!an) {
                return Promise.resolve(los(T('csz.frage_aus', 'Schutz ausschalten? Danach kann der Dienst sein Programm wieder ändern.')))
                    .catch(function (e) { fehler({ error: e && e.message }); });
            }
            self._ergebnis('laeuft', T('csz.prueft', 'Wird geprüft …'));
            return self._post({ aktion: 'pruefen' }).then(function (d) {
                self._ergebnis('ok', '');
                if (!d || !d.ok) return fehler(d);
                if (!d.moeglich) return fehler({ meldung: (d.gruende || []).join('; ') });
                return los(T('csz.frage_an', 'Programmcode schützen? Die Python-Umgebung wird neu aufgebaut, das dauert meist 5 bis 20 Minuten. Am Ende startet der Dienst einmal neu, dabei werden alle Benutzer getrennt. Klappt etwas nicht, gilt der jetzige Zustand weiter.')
                    + ((d.hinweise || []).length ? '\n\n' + d.hinweise.join('\n') : ''));
            }).catch(function (e) { fehler({ error: e && e.message }); });
        }
    };
    window.CodeSchutz = Cs;

    var sprache = window._lang;
    window.addEventListener('jarvis-lang-changed', function () {
        if (window._lang === sprache) return;
        sprache = window._lang;
        if (Cs._gezeigt) Cs.zeigen(Cs._stand);
    });
})();
