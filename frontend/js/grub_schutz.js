/*
 * Startschutz (GRUB-Kennwort, Haertung D6) – KI & System -> Paket-Updates und
 * Integritaet.
 *
 * Ein Schalter wie "RDP erlauben": Einschalten laesst den Root-Broker ein Kennwort
 * ERZEUGEN und einrichten (backend/broker/grub.py, Regeln in
 * deploy/security/grub_kennwort.sh). Der Administrator tippt nichts aus, er legt das
 * angezeigte Kennwort im Tresor ab. Es kommt genau einmal vom Server, steht hier nur
 * im Fenster und wird mit "ausblenden", beim Ausschalten und beim naechsten Vorgang
 * aus dem Dokument genommen – nie in localStorage, nie in eine Adresse.
 *
 * Ein, Aus und "Neues Kennwort" brauchen den Freigabe-Code (wie fernzugang.js).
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

    var Gs = {
        _gebunden: false,
        _gezeigt: false,
        _stand: null,

        onShow: function () { this._bind(); this._gezeigt = true; return this.laden(); },

        _bind: function () {
            if (this._gebunden) return;
            this._gebunden = true;
            var self = this;
            function an(id, ev, fn) { var el = $(id); if (el) el.addEventListener(ev, fn); }
            // Nur auf 'change' hoeren – das <label> schaltet selbst um
            an('gs-an', 'change', function () { self.senden($('gs-an').checked ? 'an' : 'aus'); });
            an('gs-neu', 'click', function () { self.senden('neu'); });
            an('gs-kopieren', 'click', function () { self._kopieren(); });
            an('gs-fertig', 'click', function () { self._kennwortWeg(); });
        },

        laden: function () {
            var self = this;
            return fetch('/api/broker/grub/status', { headers: authHeaders() })
                .then(function (r) { return r.json().catch(function () { return null; }); })
                .then(function (d) { self.zeigen(d && d.ok ? d : null); })
                .catch(function () { self.zeigen(null); });
        },

        // "Nicht abfragbar" wird nicht zu "nicht geschuetzt" gemacht
        statusText: function (d) {
            if (!d) return T('gs.st_fehler', 'Der Zustand ließ sich nicht abfragen.');
            if (!d.verfuegbar) return T('gs.st_fehlt', 'Auf diesem Server gibt es kein GRUB-Startmenü, das sich schützen lässt.');
            if (d.geschuetzt) {
                return T('gs.st_an', 'Geschützt seit {datum}. Änderungen im Startmenü verlangen ein Kennwort, der normale Start läuft ohne Abfrage.')
                    .replace('{datum}', d.seit ? new Date(d.seit * 1000).toLocaleString() : '?');
            }
            if (d.eingerichtet) {
                return T('gs.st_problem', 'Eingerichtet, aber nicht wirksam: {grund}. Ein neues Kennwort zu erzeugen behebt das meistens.')
                    .replace('{grund}', (d.hinweise || []).join('; ') || '?');
            }
            return T('gs.st_aus', 'Nicht geschützt. Wer die Konsole des Servers sieht, kann ihn beim Start ohne Anmeldung übernehmen.');
        },

        zeigen: function (d) {
            this._stand = d;
            var cb = $('gs-an');
            if (cb) {
                cb.checked = !!(d && d.eingerichtet);
                cb.disabled = !d || !d.verfuegbar;
            }
            var st = $('gs-status');
            if (st) st.textContent = this.statusText(d);
            var neu = $('gs-neu');
            if (neu) neu.style.display = d && d.verfuegbar && d.eingerichtet ? '' : 'none';
        },

        _ergebnis: function (art, text) {
            var el = $('gs-result');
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

        _kennwortZeigen: function (d) {
            $('gs-kw-benutzer').textContent = d.benutzer || '';
            $('gs-kw-wert').textContent = d.kennwort || '';
            $('gs-kopieren').textContent = T('gs.kopieren', 'Kopieren');
            $('gs-kennwort').style.display = '';
        },

        _kennwortWeg: function () {
            var w = $('gs-kw-wert');
            if (w) w.textContent = '';
            var box = $('gs-kennwort');
            if (box) box.style.display = 'none';
        },

        _kopieren: function () {
            var knopf = $('gs-kopieren'), wert = $('gs-kw-wert');
            function fertig() { knopf.textContent = T('gs.kopiert', 'Kopiert'); }
            // Ohne Zwischenablage-Recht: markieren, dann genuegt Strg+C
            function markieren() {
                var r = document.createRange();
                r.selectNodeContents(wert);
                var s = window.getSelection();
                s.removeAllRanges();
                s.addRange(r);
                knopf.textContent = T('gs.markiert', 'Markiert – mit Strg+C kopieren');
            }
            if (navigator.clipboard && navigator.clipboard.writeText) {
                return navigator.clipboard.writeText(wert.textContent).then(fertig, markieren);
            }
            markieren();
        },

        senden: function (was) {
            var self = this;
            var frage = {
                an: T('gs.frage_an', 'Startmenü schützen? Es wird ein Kennwort erzeugt und einmal angezeigt. Der Server startet weiter ohne Abfrage.'),
                neu: T('gs.frage_neu', 'Neues Kennwort erzeugen? Das bisherige gilt danach nicht mehr.'),
                aus: T('gs.frage_aus', 'Startschutz entfernen? Danach lässt sich der Server über seine Konsole beim Start ohne Anmeldung übernehmen.')
            }[was];
            function zurueck() { self.zeigen(self._stand); }
            if (!window.confirm(frage)) { zurueck(); return Promise.resolve(); }
            var code = window.Fernzugang._code();
            if (code === null) { zurueck(); return Promise.resolve(); }
            var knoepfe = [$('gs-an'), $('gs-neu')].filter(Boolean);
            knoepfe.forEach(function (b) { b.disabled = true; });
            self._kennwortWeg();
            self._ergebnis('laeuft', was === 'aus' ? T('gs.laeuft_aus', 'Wird entfernt …') : T('gs.laeuft', 'Kennwort wird erzeugt und eingerichtet …'));
            return fetch('/api/broker/grub', {
                method: 'POST', headers: authHeaders({ 'Content-Type': 'application/json' }),
                body: JSON.stringify({ aktion: was === 'aus' ? 'entfernen' : 'setzen', nachweis: code })
            }).then(function (r) { return r.json().catch(function () { return {}; }); })
              .then(function (d) {
                  if (d && d.ok) {
                      if (was === 'aus') self._ergebnis('ok', T('gs.ok_aus', 'Der Startschutz ist entfernt.'));
                      else { self._ergebnis('ok', ''); self._kennwortZeigen(d); }
                  } else {
                      var text = (d && d.grund && window.Fernzugang._codeText(d.grund)) || (d && (d.meldung || d.error)) || '';
                      self._ergebnis('fehler', T('gs.fehler', 'Fehlgeschlagen') + (text ? ': ' + text : ''));
                  }
              })
              .catch(function (e) { self._ergebnis('fehler', T('gs.fehler', 'Fehlgeschlagen') + ': ' + (e && e.message || e)); })
              .then(function () {
                  knoepfe.forEach(function (b) { b.disabled = false; });
                  return self.laden();
              });
        }
    };
    window.GrubSchutz = Gs;

    // Sprachwechsel: nur neu beschriften. Ein gerade angezeigtes Kennwort bleibt stehen –
    // es kommt kein zweites Mal vom Server.
    var sprache = window._lang;
    window.addEventListener('jarvis-lang-changed', function () {
        if (window._lang === sprache) return;
        sprache = window._lang;
        if (Gs._gezeigt) Gs.zeigen(Gs._stand);
    });
})();
