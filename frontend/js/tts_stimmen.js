/*
 * Stimmen der Sprachausgabe verwalten – Einstellungen -> System-Einstellungen,
 * Zeile "Sprachausgabe (TTS)" -> "Stimmen verwalten".
 *
 * Die Sprachausgabe rechnet auf dem Server (backend/sprachausgabe.py, Piper). Eine
 * Stimme braucht ein Sprachmodell (~60 MB), das der Server einmalig vom Modell-Archiv
 * laedt – sonst erst beim ersten Gebrauch, und der erste Satz bleibt stumm. Hier sieht
 * der Administrator, welche Stimmen schon da sind, und kann sie vorab laden oder wieder
 * entfernen.
 *
 * Endpunkte (nur Admin): GET /api/settings/tts/stimmen,
 * POST /api/settings/tts/stimmen/<kennung>/laden, DELETE /api/settings/tts/stimmen/<kennung>.
 * Waehrend eine Stimme laedt, fragt die Liste alle zwei Sekunden nach (nur solange die
 * Zeile offen ist).
 */
(function () {
    'use strict';

    function token() { return window.JarvisSitzung.token(); }
    function authHeaders() { return { 'Authorization': 'Bearer ' + token() }; }
    function $(id) { return document.getElementById(id); }
    function T(key, def) {
        var v = (typeof window.t === 'function') ? window.t(key) : key;
        return (v && v !== key) ? v : def;
    }
    function esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
        });
    }
    function mb(bytes) { return Math.round((Number(bytes) || 0) / 1e6) + ' MB'; }

    var TAKT_MS = 2000;

    var Ts = {
        _wecker: null,
        _liste: null,
        _fehler: '',

        // Die Zeile ist offen, wenn ihr Behaelter sichtbar ist (settings_bedienung.js klappt sie)
        offen: function () {
            var box = $('tts-stimmen');
            var zeile = box && box.closest('tr');
            return !!(zeile && !zeile.hidden);
        },

        laden: function () {
            var self = this;
            return fetch('/api/settings/tts/stimmen', { headers: authHeaders() })
                .then(function (r) {
                    return r.json().catch(function () { return {}; }).then(function (d) {
                        if (!r.ok || !d || !d.ok) {
                            self._fehler = (d && (d.error || d.detail)) || ('HTTP ' + r.status);
                            self._liste = null;
                        } else {
                            self._fehler = '';
                            self._liste = d;
                        }
                        self.zeigen();
                    });
                })
                .catch(function (e) { self._fehler = String(e); self._liste = null; self.zeigen(); });
        },

        // Nachfragen nur, solange etwas laedt UND die Zeile offen ist
        _takt: function () {
            var self = this;
            clearTimeout(this._wecker);
            this._wecker = null;
            var laeuft = !!(this._liste && (this._liste.stimmen || []).some(function (s) { return s.zustand === 'laedt'; }));
            if (laeuft && this.offen()) {
                this._wecker = setTimeout(function () { self.laden(); }, TAKT_MS);
            }
        },

        zustandHtml: function (s) {
            if (s.zustand === 'installiert') {
                return '<span class="jv-punkt jv-punkt-ok"></span> ' + esc(T('ttsst.z_installiert', 'Auf dem Server'));
            }
            if (s.zustand === 'laedt') {
                var pz = s.gesamt ? Math.min(100, Math.floor(100 * (s.geladen || 0) / s.gesamt)) : 0;
                return '<span class="jv-pkg-spin"></span>' +
                    esc(T('ttsst.z_laedt', 'Wird geladen … {pz} %').replace('{pz}', pz));
            }
            if (s.zustand === 'fehler') {
                return '<span class="jv-punkt jv-punkt-err"></span> ' + esc(T('ttsst.z_fehler', 'Laden fehlgeschlagen')) +
                    '<br><small>' + esc(T('ttsst.z_fehler_hinweis', 'Erreicht der Server das Modell-Archiv (huggingface.co)? Bei aktivem Ausgangsfilter braucht es eine Freigabe.')) +
                    '</small><br><small class="jv-pkg-n">' + esc(s.fehler || '') + '</small>';
            }
            return '<span class="jv-punkt jv-punkt-aus"></span> ' + esc(T('ttsst.z_fehlt', 'Nicht geladen'));
        },

        aktionHtml: function (s) {
            var k = esc(s.name);
            if (s.zustand === 'installiert') {
                var muell = (window.JarvisIcons && window.JarvisIcons.trash) ? window.JarvisIcons.trash() : '';
                return '<button type="button" class="kb-hdr-btn is-danger" data-tts-entfernen="' + k + '"' +
                    ' title="' + esc(T('ttsst.entfernen', 'Vom Server entfernen')) + '"' +
                    ' aria-label="' + esc(T('ttsst.entfernen', 'Vom Server entfernen')) + '">' + muell + '</button>';
            }
            if (s.zustand === 'laedt') return '';
            return '<button type="button" class="sec-btn small" data-tts-laden="' + k + '">' +
                esc(s.zustand === 'fehler' ? T('ttsst.erneut', 'Erneut laden') : T('ttsst.laden', 'Laden')) + '</button>';
        },

        zeigen: function () {
            var box = $('tts-stimmen');
            if (!box) return;
            if (this._fehler) {
                box.innerHTML = '<p class="tab-note"><span class="jv-punkt jv-punkt-err"></span> ' +
                    esc(T('ttsst.liste_fehler', 'Die Stimmen ließen sich nicht abfragen:')) + ' ' + esc(this._fehler) + '</p>';
                return;
            }
            if (!this._liste) {
                box.innerHTML = '<p class="tab-note"><span class="jv-pkg-spin"></span>' + esc(T('ttsst.liste_laedt', 'Stimmen werden abgefragt …')) + '</p>';
                return;
            }
            var self = this;
            var kopf = '<p class="tab-note">' + esc(T('ttsst.intro',
                'Die Sprachausgabe rechnet auf diesem Server; vorgelesene Texte verlassen ihn nicht. Jede Stimme wird einmalig vom Modell-Archiv geladen (rund 60 MB). Ohne vorheriges Laden geschieht das beim ersten Gebrauch – dieser erste Satz bleibt dann stumm.')) + '</p>';
            if (this._liste.paket === false) {
                kopf += '<p class="tab-note"><span class="jv-punkt jv-punkt-warn"></span> ' +
                    esc(T('ttsst.ohne_paket', 'Die lokale Sprachausgabe ist auf diesem Server nicht installiert. Geladene Stimmen werden erst nach der Installation benutzt.')) + '</p>';
            }
            var zeilen = (this._liste.stimmen || []).map(function (s) {
                var vorgabe = s.vorgabe ? ' <small>(' + esc(T('ttsst.vorgabe', 'Vorgabe der Sprache')) + ')</small>' : '';
                return '<tr data-tts-stimme="' + esc(s.name) + '">' +
                    '<td>' + esc(s.display) + vorgabe + '</td>' +
                    '<td class="jv-pkg-n">' + esc(s.locale) + '</td>' +
                    '<td>' + esc(s.lizenz) + '</td>' +
                    '<td class="jv-pkg-n">' + esc(mb(s.groesse)) + '</td>' +
                    '<td data-tts-zustand="' + esc(s.zustand) + '">' + self.zustandHtml(s) + '</td>' +
                    '<td>' + self.aktionHtml(s) + '</td>' +
                    '</tr>';
            }).join('');
            box.innerHTML = kopf +
                '<table class="jv-pkg-tab"><thead><tr>' +
                '<th>' + esc(T('ttsst.sp_stimme', 'Stimme')) + '</th>' +
                '<th>' + esc(T('ttsst.sp_sprache', 'Sprache')) + '</th>' +
                '<th>' + esc(T('ttsst.sp_lizenz', 'Lizenz')) + '</th>' +
                '<th>' + esc(T('ttsst.sp_groesse', 'Größe')) + '</th>' +
                '<th>' + esc(T('ttsst.sp_zustand', 'Zustand')) + '</th>' +
                '<th></th></tr></thead><tbody>' + zeilen + '</tbody></table>';
            this._takt();
        },

        stimmeLaden: function (kennung) {
            var self = this;
            return fetch('/api/settings/tts/stimmen/' + encodeURIComponent(kennung) + '/laden',
                         { method: 'POST', headers: authHeaders() })
                .then(function () { return self.laden(); })
                .catch(function () { return self.laden(); });
        },

        stimmeEntfernen: function (kennung, anzeige) {
            var self = this;
            var frage = T('ttsst.entfernen_frage', 'Stimme „{name}“ vom Server entfernen? Sie wird beim nächsten Gebrauch erneut geladen.')
                .replace('{name}', anzeige || kennung);
            if (!window.confirm(frage)) return Promise.resolve();
            return fetch('/api/settings/tts/stimmen/' + encodeURIComponent(kennung),
                         { method: 'DELETE', headers: authHeaders() })
                .then(function () { return self.laden(); })
                .catch(function () { return self.laden(); });
        },

        _bind: function () {
            var self = this, box = $('tts-stimmen'), knopf = $('btn-tts-stimmen');
            if (!box || box.dataset.gebunden) return;
            box.dataset.gebunden = '1';
            box.addEventListener('click', function (ev) {
                var b = ev.target.closest('button');
                if (!b) return;
                if (b.dataset.ttsLaden) { b.disabled = true; self.stimmeLaden(b.dataset.ttsLaden); }
                else if (b.dataset.ttsEntfernen) {
                    var s = ((self._liste && self._liste.stimmen) || []).filter(function (x) { return x.name === b.dataset.ttsEntfernen; })[0];
                    self.stimmeEntfernen(b.dataset.ttsEntfernen, s && s.display);
                }
            });
            // settings_bedienung.js klappt die Zeile per onclick; dieser Zuhoerer laeuft danach
            if (knopf) knopf.addEventListener('click', function () { if (self.offen()) self.laden(); });
        }
    };

    window.TtsStimmen = Ts;
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', function () { Ts._bind(); });
    else Ts._bind();
})();
