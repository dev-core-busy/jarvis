/*
 * Jira-Erweiterung zentral verteilen – Einstellungen -> Jira -> Browser Plugin
 * Bereitstellung.
 *
 * Zusaetzlich zum ZIP und zur Netzfreigabe darueber: Chrome und Edge holen die
 * Erweiterung selbst von diesem Server, sobald die AD-Verwaltung den hier
 * angezeigten Eintrag in die Gruppenrichtlinie uebernimmt. Vorgabe aus.
 * Regeln: backend/broker/erweiterung.py.
 *
 * Einschalten braucht den Freigabe-Code (wie paketquelle.js), weil es festlegt,
 * wohin die Erweiterung auf jedem Arbeitsplatz ihre Anmeldung schickt.
 */
(function () {
    'use strict';

    function $(id) { return document.getElementById(id); }
    function authHeaders(extra) {
        return Object.assign({ 'Authorization': 'Bearer ' + window.JarvisSitzung.token() }, extra || {});
    }
    function T(key, def) {
        var v = (typeof window.t === 'function') ? window.t(key) : key;
        return (v && v !== key) ? v : def;
    }
    function einsetzen(text, werte) {
        return String(text || '').replace(/\{(\w+)\}/g, function (m, k) {
            return (werte && werte[k] !== undefined) ? String(werte[k]) : m;
        });
    }

    var Av = {
        _gebunden: false,
        _gezeigt: false,
        _stand: null,
        _formOffen: false,

        onShow: function () { this._bind(); this._gezeigt = true; return this.laden(); },

        _bind: function () {
            if (this._gebunden) return;
            this._gebunden = true;
            var self = this;
            function an(id, ev, fn) { var el = $(id); if (el) el.addEventListener(ev, fn); }
            // Nur auf 'change' hoeren – das <label> schaltet selbst um
            an('addonv-an', 'change', function () { self._schalter($('addonv-an').checked); });
            an('addonv-speichern', 'click', function () { self.senden('einrichten'); });
            an('addonv-bauen', 'click', function () { self.senden('bauen'); });
            an('addonv-gpo', 'change', function () { self._richtlinieAktiv($('addonv-gpo').checked); });
            an('addonv-kopieren', 'click', function () { self._kopieren(); });
            an('addonv-anl-kopieren', 'click', function () { self._anleitungKopieren(); });
        },

        laden: function () {
            var self = this;
            return fetch('/api/broker/erweiterung/status', { headers: authHeaders() })
                .then(function (r) { return r.json().catch(function () { return null; }); })
                .then(function (d) { self.zeigen(d && d.ok ? d : null); })
                .catch(function () { self.zeigen(null); });
        },

        // Meldung des Brokers in der Oberflaechensprache (addonv.m_<code>), sonst sein Satz
        meldungText: function (d) {
            if (!d) return '';
            if (d.grund && window.Fernzugang && window.Fernzugang._codeText(d.grund)) {
                return window.Fernzugang._codeText(d.grund);
            }
            var t = d.code ? T('addonv.m_' + d.code, '') : '';
            return t ? einsetzen(t, d.werte) : (d.meldung || d.error || '');
        },

        // "Nicht abfragbar" wird nicht zu "aus" gemacht, "an, aber ohne Paket" nicht zu "an"
        statusText: function (d) {
            if (!d) return T('addonv.st_fehler', 'Der Zustand ließ sich nicht abfragen.');
            if (!d.an) return T('addonv.st_aus', 'Aus. Es gilt nur der Weg über Netzfreigabe und ZIP-Datei.');
            if (!d.paket) return T('addonv.st_ohne_paket', 'Eingeschaltet, aber es liegt kein gültiges Paket bereit – bitte „Paket neu bauen“.');
            return einsetzen(T('addonv.st_an', 'Bereit. Version {version}, gebaut am {zeit}.'), {
                version: d.version, zeit: d.gebaut ? new Date(d.gebaut * 1000).toLocaleString() : '?'
            });
        },

        hinweisText: function (d) {
            if (!d) return T('addonv.st_fehler', 'Der Zustand ließ sich nicht abfragen.');
            if (!d.richtlinie) return T('addonv.ad_neu', 'Den Eintrag gibt es noch nicht: Der Server erzeugt ihn beim ersten „Speichern und einschalten“ (Schalter oben). Danach steht er hier zum Kopieren. Die Schritte darunter gelten schon jetzt.');
            return d.an ? '' : T('addonv.ad_aus', 'Die zentrale Verteilung ist gerade aus. Mit diesem Eintrag installiert sich erst etwas, wenn sie oben eingeschaltet ist.');
        },

        // Alles, was die AD-Administration braucht, als reiner Text (Mail, Ticket):
        // sie hat in der Regel keinen Zugang zu dieser Seite.
        anleitungText: function () {
            function glatt(el) { return el.textContent.replace(/\s+/g, ' ').trim(); }
            function eigen(li) {
                var k = li.cloneNode(true);
                k.querySelectorAll('ul').forEach(function (u) { u.remove(); });
                return glatt(k);
            }
            var zeilen = [T('addonv.h', 'Zentral verteilen (Chrome und Edge)'), ''], wert = $('addonv-wert').value;
            if (wert) zeilen.push(T('addonv.wert', 'Eintrag für die Gruppenrichtlinie „ExtensionInstallForcelist“') + ':', wert, '');
            if ($('addonv-wert-hinweis').textContent) zeilen.push($('addonv-wert-hinweis').textContent, '');
            $('addonv-schritte').querySelectorAll('p').forEach(function (p) { zeilen.push(glatt(p), ''); });
            $('addonv-schritte').querySelectorAll('ol > li').forEach(function (li, i) {
                zeilen.push((i + 1) + '. ' + eigen(li));
                li.querySelectorAll('ul > li').forEach(function (u) { zeilen.push('   - ' + glatt(u)); });
            });
            return zeilen.join('\n');
        },

        _anleitungKopieren: function () {
            var self = this, ort = 'addonv-anl-result';
            function schief() {
                var b = document.createRange(), wahl = window.getSelection();
                b.selectNodeContents($('addonv-schritte'));
                wahl.removeAllRanges(); wahl.addRange(b);
                self._ergebnis('fehler', T('addonv.ad_nicht_kopiert', 'Kopieren nicht möglich – die Anleitung ist markiert, bitte mit Strg+C kopieren.'), ort);
            }
            if (!navigator.clipboard || !navigator.clipboard.writeText) { schief(); return Promise.resolve(); }
            return navigator.clipboard.writeText(self.anleitungText()).then(function () {
                self._ergebnis('ok', T('addonv.ad_kopiert', 'Anleitung kopiert, zum Weitergeben an die AD-Administration.'), ort);
            }, schief);
        },

        zeigen: function (d) {
            this._stand = d;
            var cb = $('addonv-an');
            if (!cb) return;
            cb.checked = !!(d && d.an) || this._formOffen;
            cb.disabled = !d;
            $('addonv-status').textContent = this.statusText(d);
            $('addonv-form').style.display = (d && (d.an || this._formOffen)) ? '' : 'none';
            // Die Schritte fuer die AD-Administration stehen IMMER da. Fehlt der Eintrag,
            // sagt der Hinweis, woher er kommt; ist die Verteilung aus, dass er noch nichts bewirkt.
            var eintrag = (d && d.richtlinie) || '', hinweis = this.hinweisText(d);
            $('addonv-wert-zeile').style.display = eintrag ? '' : 'none';
            $('addonv-wert').value = eintrag;
            $('addonv-wert-hinweis').textContent = hinweis;
            $('addonv-wert-hinweis').style.display = hinweis ? '' : 'none';
            $('addonv-gpo-block').style.display = (d && d.an && eintrag) ? '' : 'none';
            if (!d) return;
            var v = d.vorschlag || {}, basis = $('addonv-basis'), jira = $('addonv-jira');
            // Felder nur fuellen, wenn der Benutzer nicht gerade tippt. Ein bewusst leer
            // gespeichertes Jira-Feld bekommt keinen Vorschlag zurueck.
            if (!basis.value) basis.value = d.basis || v.basis || '';
            if (!jira.value) jira.value = d.eingerichtet ? (d.jira || '') : (v.jira || '');
            $('addonv-kennung').textContent = d.kennung || '–';
            $('addonv-gpo').checked = !!d.anleitung_zentral;
        },

        _ergebnis: function (art, text, ziel) {
            var el = $(ziel || 'addonv-result');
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

        _kopieren: function () {
            var self = this, feld = $('addonv-wert');
            function fertig() { self._ergebnis('ok', T('addonv.kopiert', 'Eintrag kopiert.')); }
            function schief() {
                feld.focus(); feld.select();
                self._ergebnis('fehler', T('addonv.nicht_kopiert', 'Kopieren nicht möglich – der Eintrag ist markiert, bitte mit Strg+C kopieren.'));
            }
            if (!navigator.clipboard || !navigator.clipboard.writeText) { schief(); return Promise.resolve(); }
            return navigator.clipboard.writeText(feld.value).then(fertig, schief);
        },

        // Gemerkt wird der EINTRAG, nicht ein Ja: nach einer neuen Adresse stimmt er nicht
        // mehr, und die Anleitung faellt von selbst auf den Handweg zurueck.
        _richtlinieAktiv: function (an) {
            var self = this, cb = $('addonv-gpo'), ort = 'addonv-gpo-result';
            cb.disabled = true;
            self._ergebnis('laeuft', T('addonv.gpo_laeuft', 'Wird gespeichert …'), ort);
            return fetch('/api/skills/jira/config', {
                method: 'POST', headers: authHeaders({ 'Content-Type': 'application/json' }),
                body: JSON.stringify({ addon_richtlinie_aktiv: an ? (self._stand || {}).richtlinie || '' : '' })
            }).then(function (r) {
                return r.json().catch(function () { return {}; }).then(function (d) {
                    if (!r.ok || d.success === false) throw new Error(d.error || d.detail || ('HTTP ' + r.status));
                });
            }).then(function () { return self.laden(); }).then(function () {
                // Der SERVER sagt, was jetzt gilt – nicht der Klick
                if (cb.checked !== an) throw new Error(T('addonv.gpo_gilt_nicht', 'Der Eintrag passt nicht mehr zum aktuellen Stand, bitte die Seite neu laden.'));
                self._ergebnis('ok', an ? T('addonv.gpo_an', 'Gespeichert. Die Anleitung sagt jetzt, dass die Erweiterung schon installiert ist.')
                    : T('addonv.gpo_aus', 'Gespeichert. Die Anleitung beschreibt wieder die Installation von Hand.'), ort);
            }).catch(function (e) {
                cb.checked = !!(self._stand && self._stand.anleitung_zentral);
                self._ergebnis('fehler', T('addonv.fehler', 'Fehlgeschlagen') + ': ' + (e && e.message || e), ort);
            }).then(function () { cb.disabled = false; });
        },

        _schalter: function (an) {
            var d = this._stand;
            if (an) {
                // Einschalten heisst: Formular zeigen. Wirksam erst mit dem Knopf.
                this._formOffen = true;
                this.zeigen(d);
                this._ergebnis('ok', T('addonv.ausfuellen', 'Adressen prüfen, dann „Speichern und einschalten“.'));
                return Promise.resolve();
            }
            this._formOffen = false;
            if (!d || !d.an) { this._ergebnis('ok', ''); this.zeigen(d); return Promise.resolve(); }
            return this.senden('aus');
        },

        senden: function (aktion) {
            var self = this;
            var body = { aktion: aktion };
            function zurueck() { self.zeigen(self._stand); return Promise.resolve(); }
            if (aktion === 'aus' && !window.confirm(T('addonv.frage_aus',
                'Zentrale Verteilung ausschalten? Bereits installierte Erweiterungen laufen weiter, bekommen aber keine Updates mehr.'))) return zurueck();
            if (aktion === 'einrichten') {
                body.basis = ($('addonv-basis').value || '').trim();
                body.jira = ($('addonv-jira').value || '').trim();
                var code = window.Fernzugang._code();
                if (code === null) return zurueck();
                body.nachweis = code;
            }
            var knoepfe = [$('addonv-an'), $('addonv-speichern'), $('addonv-bauen')];
            knoepfe.forEach(function (b) { b.disabled = true; });
            self._ergebnis('laeuft', aktion === 'aus' ? T('addonv.laeuft_aus', 'Wird ausgeschaltet …')
                : T('addonv.laeuft_bauen', 'Paket wird gebaut und signiert …'));
            return fetch('/api/broker/erweiterung', {
                method: 'POST', headers: authHeaders({ 'Content-Type': 'application/json' }),
                body: JSON.stringify(body)
            }).then(function (r) { return r.json().catch(function () { return {}; }); })
              .then(function (d) {
                  var text = self.meldungText(d);
                  if (d && d.ok) { self._formOffen = false; self._ergebnis('ok', text); }
                  else self._ergebnis('fehler', T('addonv.fehler', 'Fehlgeschlagen') + (text ? ': ' + text : ''));
              })
              .catch(function (e) { self._ergebnis('fehler', T('addonv.fehler', 'Fehlgeschlagen') + ': ' + (e && e.message || e)); })
              .then(function () {
                  knoepfe.forEach(function (b) { b.disabled = false; });
                  return self.laden();
              });
        }
    };
    window.AddonVerteilung = Av;

    var sprache = window._lang;
    window.addEventListener('jarvis-lang-changed', function () {
        if (window._lang === sprache) return;
        sprache = window._lang;
        if (Av._gezeigt) Av.zeigen(Av._stand);
    });
})();
