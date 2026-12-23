/*
 * Debian-Version – KI & System -> Paket-Updates und Integritaet.
 *
 * Zeigt, ob der Server fuer die naechste Debian-Hauptversion bereit ist: je Punkt ein
 * Zustand (erfuellt, offen, selbst klaeren, nicht messbar) und der naechste Schritt.
 * Regeln und Messung: backend/broker/debian_version.py.
 *
 *  - "Jetzt pruefen" misst nur; am System aendert sich nichts, deshalb ohne Code.
 *  - Der Upgrade-Knopf hat noch KEINE Aktion. Frei wird er allein durch
 *    ``upgrade.frei`` vom Broker – die Seite rechnet das nicht selbst aus.
 *  - "Nicht messbar" wird nie als erfuellt gezeigt.
 */
(function () {
    'use strict';

    function $(id) { return document.getElementById(id); }
    function kopfzeilen() { return { 'Authorization': 'Bearer ' + window.JarvisSitzung.token() }; }
    // Fehlt ein Schluessel, kommt '' zurueck (t() liefert dann den Schluessel selbst).
    // {marke} setzt t() nicht ein – das ist Sache des Aufrufers (wie security_incidents.js).
    function T(key) {
        var v = (typeof window.t === 'function') ? window.t(key) : key;
        if (!v || v === key) return '';
        if (v.indexOf('{marke}') < 0) return v;
        var marke = 'Jarvis';
        try { if (window.jarvisMarke) marke = window.jarvisMarke() || marke; } catch (e) { /* Rueckfall bleibt */ }
        return v.split('{marke}').join(marke);
    }
    function text(key, werte) {
        return T(key).replace(/\{(\w+)\}/g, function (m, k) {
            return werte && werte[k] !== undefined && werte[k] !== null ? String(werte[k]) : m;
        });
    }
    // 2028-08-09 -> Datum in der Schreibweise der Oberflaeche
    function datum(iso) {
        var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || '');
        return m ? new Date(+m[1], +m[2] - 1, +m[3]).toLocaleDateString(window._lang || undefined) : (iso || '');
    }

    var PUNKT = { ok: 'jv-punkt-ok', offen: 'jv-punkt-err', hinweis: 'jv-punkt-warn', unklar: 'jv-punkt-aus' };

    var Dv = {
        _gebunden: false,
        _gezeigt: false,
        _stand: null,

        onShow: function () {
            var self = this;
            if (!this._gebunden) {
                this._gebunden = true;
                var b = $('dv-pruefen');
                if (b) b.addEventListener('click', function () { self.pruefen(); });
            }
            this._gezeigt = true;
            return this.laden();
        },

        laden: function () {
            var self = this;
            return fetch('/api/broker/debian/status', { headers: kopfzeilen() })
                .then(function (r) { return r.json().catch(function () { return null; }); })
                .then(function (d) { self.zeigen(d && d.ok ? d : null); })
                .catch(function () { self.zeigen(null); });
        },

        statusText: function (d) {
            if (!d) return T('dv.st_fehler');
            var saetze = [text('dv.st_ist', d)];
            if (d.bis && d.bis_lts) saetze.push(text('dv.st_bis', { bis: datum(d.bis), lts: datum(d.bis_lts) }));
            saetze.push(d.naechste ? text('dv.st_naechste', d.naechste) : T('dv.st_unbekannt'));
            return saetze.join(' ');
        },

        punktText: function (p, haupt) {
            var w = Object.assign({ haupt: haupt }, p.werte || {});
            var key = 'dv.' + p.id + '_' + p.stand;
            if (p.id === 'erschienen' && p.stand === 'offen' && w.datum) {
                key += '_datum';
                w.datum = datum(w.datum);
            }
            return text(key, w);
        },

        zeigen: function (d) {
            this._stand = d;
            var n = d && d.naechste, l = d && d.letzte;
            var st = $('dv-status');
            if (st) st.textContent = this.statusText(d);
            var knopf = $('dv-pruefen');
            if (knopf) knopf.disabled = !n;
            var up = $('dv-upgrade');
            if (up) {
                up.disabled = !(d && d.upgrade && d.upgrade.frei);
                up.textContent = n ? text('dv.upgrade_auf', n) : T('dv.upgrade');
            }
            var ges = $('dv-gesperrt');
            if (ges) {
                ges.textContent = !n || !up || !up.disabled ? ''
                    : text(d.upgrade && d.upgrade.gebaut ? 'dv.gesperrt_punkte' : 'dv.gesperrt_gebaut', n);
            }
            this._punkte(l, n);
        },

        _punkte: function (l, n) {
            var kopf = $('dv-kopf'), box = $('dv-punkte'), self = this;
            if (!kopf || !box) return;
            box.textContent = '';
            if (!l) { kopf.textContent = n ? T('dv.nie') : ''; return; }
            var punkte = l.punkte || [];
            kopf.textContent = text('dv.kopf', {
                zeit: new Date(l.zeit * 1000).toLocaleString(window._lang || undefined),
                erledigt: punkte.filter(function (p) { return p.stand === 'ok'; }).length,
                gesamt: punkte.length
            });
            punkte.forEach(function (p) {
                var z = document.createElement('div');
                z.className = 'kb-hint';
                z.style.margin = '4px 0';
                z.setAttribute('data-punkt', p.id);
                var farbe = document.createElement('span');
                farbe.className = 'jv-punkt ' + (PUNKT[p.stand] || PUNKT.unklar);
                z.appendChild(farbe);
                var name = document.createElement('strong');
                // Farbe allein ist keine Auskunft: der Zustand steht als Wort daneben
                name.textContent = ' ' + T('dv.p_' + p.id) + ' (' + (T('dv.w_' + p.stand) || p.stand) + '): ';
                z.appendChild(name);
                z.appendChild(document.createTextNode(self.punktText(p, l.ziel)));
                (p.liste || []).forEach(function (e) {
                    var u = document.createElement('div');
                    u.style.margin = '1px 0 1px 18px';
                    u.style.overflowWrap = 'anywhere';
                    u.textContent = '– ' + e;
                    z.appendChild(u);
                });
                box.appendChild(z);
            });
        },

        _ergebnis: function (art, satz) {
            var el = $('dv-result');
            if (!el) return;
            el.className = 'sec-ssh-result ' + (art === 'fehler' ? 'fehler' : 'ok');
            el.textContent = '';
            if (art === 'laeuft') {
                var k = document.createElement('span');
                k.className = 'jv-pkg-spin';
                el.appendChild(k);
                el.appendChild(document.createTextNode(' '));
            }
            el.appendChild(document.createTextNode(satz || ''));
            el.style.display = satz ? '' : 'none';
        },

        pruefen: function () {
            var self = this, knopf = $('dv-pruefen');
            if (knopf) knopf.disabled = true;
            this._ergebnis('laeuft', T('dv.laeuft'));
            return fetch('/api/broker/debian/pruefen', { method: 'POST', headers: kopfzeilen() })
                .then(function (r) { return r.json().catch(function () { return {}; }); })
                .then(function (d) {
                    if (d && d.ok) {
                        self.zeigen(d);
                        self._ergebnis('ok', T('dv.fertig'));
                        return;
                    }
                    var grund = (d && d.code && T('dv.m_' + d.code)) || (d && (d.error || d.meldung)) || '';
                    self._ergebnis('fehler', T('dv.fehler') + (grund ? ': ' + grund : ''));
                })
                .catch(function (e) { self._ergebnis('fehler', T('dv.fehler') + ': ' + (e && e.message || e)); })
                .then(function () { if (knopf) knopf.disabled = !(self._stand && self._stand.naechste); });
        }
    };
    window.DebianVersion = Dv;

    var sprache = window._lang;
    window.addEventListener('jarvis-lang-changed', function () {
        if (window._lang === sprache) return;
        sprache = window._lang;
        if (Dv._gezeigt) Dv.zeigen(Dv._stand);
    });
})();
