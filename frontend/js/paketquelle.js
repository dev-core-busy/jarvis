/*
 * Paketquelle (zentraler Spiegel) – KI & System -> Paket-Updates und Integritaet.
 *
 * Statt der oeffentlichen Debian-/NodeSource-Quellen holt der Server seine Pakete
 * von einem internen Spiegel (aptly o. ae., signiert, Zugang ggf. nur mit
 * Client-Zertifikat). Regeln: backend/broker/paketquelle.py.
 *
 *  - "Pruefen" laedt die Paketlisten NUR gegen den Spiegel in ein Wegwerf-
 *    Verzeichnis – am System aendert sich nichts. Ohne Freigabe-Code nur fuer das
 *    Hinterlegte; mit geaenderten Angaben fragt es nach dem Code (Befund Q14: root
 *    legte sonst einer frei gewaehlten Adresse das Client-Zertifikat vor).
 *  - "Speichern und anwenden" prueft dasselbe und richtet erst danach ein; alle
 *    anderen Quellen werden abgeschaltet (gesichert, beim Ausschalten zurueck).
 *  - Leere Felder behalten den hinterlegten Wert. Der Client-Schluessel geht nur
 *    hinein: nach dem Senden wird das Feld geleert, der Server zeigt nur
 *    "hinterlegt".
 *
 * Speichern und Ausschalten brauchen den Freigabe-Code (wie grub_schutz.js).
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
    function einsetzen(text, werte) {
        return String(text || '').replace(/\{(\w+)\}/g, function (m, k) {
            return (werte && werte[k] !== undefined) ? String(werte[k]) : m;
        });
    }

    var FELDER = ['pq-schluessel', 'pq-ca', 'pq-zert', 'pq-privat'];

    var Pq = {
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
            an('pq-an', 'change', function () { self._schalter($('pq-an').checked); });
            an('pq-pruefen', 'click', function () { self.senden('pruefen'); });
            an('pq-speichern', 'click', function () { self.senden('speichern'); });
            an('pq-vorgabe', 'click', function () {
                var d = self._stand;
                if (d && d.vorgabe_quellen) $('pq-quellen').value = d.vorgabe_quellen.join('\n');
            });
        },

        laden: function () {
            var self = this;
            return fetch('/api/broker/paketquelle/status', { headers: authHeaders() })
                .then(function (r) { return r.json().catch(function () { return null; }); })
                .then(function (d) { self.zeigen(d && d.ok ? d : null); })
                .catch(function () { self.zeigen(null); });
        },

        // Meldung des Brokers in der Oberflaechensprache (pq.m_<code>), sonst sein Satz
        meldungText: function (d) {
            if (!d) return '';
            if (d.grund && window.Fernzugang && window.Fernzugang._codeText(d.grund)) {
                return window.Fernzugang._codeText(d.grund);
            }
            if (d.code) {
                var t = T('pq.m_' + d.code, '');
                if (t) return einsetzen(t, d.werte);
            }
            return d.meldung || d.error || '';
        },

        // "Nicht abfragbar" wird nicht zu "aus" gemacht
        statusText: function (d) {
            if (!d) return T('pq.st_fehler', 'Der Zustand ließ sich nicht abfragen.');
            if (!d.an) return T('pq.st_aus', 'Aus. Der Server holt seine Pakete aus den eingetragenen öffentlichen Quellen.');
            return einsetzen(T('pq.st_an', 'Pakete kommen vom zentralen Spiegel {url}.'), { url: d.url });
        },

        hinweisText: function (h) {
            return {
                quelle_fehlt: T('pq.h_quelle_fehlt', 'Die Quelldatei des Spiegels fehlt – bitte erneut speichern.'),
                fremde_aktiv: T('pq.h_fremde_aktiv', 'Weitere Paketquellen sind aktiv (unten aufgeführt). Speichern schaltet sie ab.'),
                uu_kein_muster: T('pq.h_uu_kein_muster', 'Der Spiegel liefert keine erkennbare Debian-Sicherheitsquelle – automatische Sicherheitsupdates spielen nichts ein.'),
                node_ohne_quelle: T('pq.h_node_ohne_quelle', 'Node.js hat keine Quelle auf dem Spiegel und bekommt keine Updates. Den Node-Pfad eintragen, sobald der Spiegel ihn anbietet.'),
                fremde_konf: T('pq.h_fremde_konf', 'Für diesen Spiegel gibt es weitere apt-Einstellungen außerhalb dieser Seite (unten aufgeführt); sie gehen vor.')
            }[h] || h;
        },

        zeigen: function (d) {
            this._stand = d;
            var cb = $('pq-an');
            if (cb) { cb.checked = !!(d && d.an) || this._formOffen; cb.disabled = !d; }
            var st = $('pq-status');
            if (st) st.textContent = this.statusText(d);
            var form = $('pq-form');
            if (form) form.style.display = (d && (d.an || this._formOffen)) ? '' : 'none';
            if (!d) return;
            // Felder nur fuellen, wenn der Benutzer nicht gerade tippt (leer = vom Server)
            var url = $('pq-url'), q = $('pq-quellen'), node = $('pq-node');
            if (url && !url.value) url.value = d.url || '';
            if (q && !q.value) q.value = (d.quellen || []).join('\n');
            if (node && !node.value) node.value = d.node || '';
            this._hinterlegt(d);
            this._liste(d);
        },

        _hinterlegt: function (d) {
            function setze(id, text) { var el = $(id); if (el) el.textContent = text; }
            var leer = T('pq.nicht_hinterlegt', 'nicht hinterlegt');
            var s = d.schluessel || {};
            setze('pq-schluessel-ist', s.da ? einsetzen(T('pq.hinterlegt_fpr', 'hinterlegt, Fingerabdruck {fpr}'),
                { fpr: (s.fingerabdruecke || []).join(', ') || '?' }) : leer);
            ['ca', 'zert'].forEach(function (k) {
                var z = d[k] || {};
                setze('pq-' + k + '-ist', z.da ? einsetzen(T('pq.hinterlegt_zert', 'hinterlegt: {betreff}, gültig bis {bis}'),
                    { betreff: z.betreff || '?', bis: z.bis || '?' }) : leer);
            });
            setze('pq-privat-ist', (d.privat || {}).da ? T('pq.hinterlegt', 'hinterlegt') : leer);
        },

        _liste: function (d) {
            var box = $('pq-details');
            if (!box) return;
            box.textContent = '';
            function zeile(text, art) {
                var div = document.createElement('div');
                div.className = 'kb-hint';
                div.style.margin = '2px 0';
                if (art) {
                    var s = document.createElement('strong');
                    s.textContent = art + ': ';
                    div.appendChild(s);
                }
                div.appendChild(document.createTextNode(text));
                box.appendChild(div);
            }
            var self = this;
            (d.hinweise || []).forEach(function (h) {
                zeile(self.hinweisText(h), T('pq.hinweis_wort', 'Hinweis'));
            });
            (d.fremde || []).forEach(function (f) {
                zeile(f.pfad + ' – ' + (f.eintraege || []).join(' | '), T('pq.fremd_wort', 'Aktive Quelle'));
            });
            (d.fremde_konf || []).forEach(function (p) { zeile(p, T('pq.konf_wort', 'apt-Einstellung')); });
            if ((d.abgeschaltet || []).length) {
                zeile(d.abgeschaltet.join(', '), T('pq.abgeschaltet_wort', 'Abgeschaltet (wird beim Ausschalten zurückgelegt)'));
            }
            var pr = d.letzte_pruefung;
            if (pr && pr.quellen) this._probeZeigen(pr);
            box.style.display = box.childNodes.length ? '' : 'none';
        },

        _probeZeigen: function (pr) {
            var box = $('pq-details');
            var kopf = document.createElement('div');
            kopf.className = 'kb-hint';
            kopf.style.margin = '6px 0 2px';
            kopf.textContent = einsetzen(T('pq.probe_kopf', 'Letzte Prüfung ({zeit}):'),
                { zeit: pr.zeit ? new Date(pr.zeit * 1000).toLocaleString() : '?' });
            box.appendChild(kopf);
            (pr.quellen || []).forEach(function (q) {
                var div = document.createElement('div');
                div.className = 'kb-hint';
                div.style.margin = '1px 0 1px 12px';
                div.textContent = (q.ok ? T('pq.probe_ok', 'ladbar') : T('pq.probe_fehlt', 'fehlt')) + ' – ' + q.quelle
                    + (q.label ? ' (' + q.label + ')' : '');
                box.appendChild(div);
            });
        },

        _ergebnis: function (art, text) {
            var el = $('pq-result');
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

        _schalter: function (an) {
            var d = this._stand;
            if (an) {
                // Einschalten heisst: Formular zeigen. Wirksam erst mit "Speichern und anwenden".
                this._formOffen = true;
                this.zeigen(d);
                this._ergebnis('ok', T('pq.ausfuellen', 'Adresse und Schlüssel eintragen, prüfen, dann „Speichern und anwenden“.'));
                return;
            }
            if (!d || !d.an) { this._formOffen = false; this._ergebnis('ok', ''); this.zeigen(d); return; }
            this.senden('aus');
        },

        _body: function (aktion) {
            var b = { aktion: aktion };
            if (aktion === 'aus') return b;
            b.url = ($('pq-url').value || '').trim();
            b.quellen = ($('pq-quellen').value || '').split('\n').map(function (z) { return z.trim(); }).filter(Boolean);
            b.node = ($('pq-node').value || '').trim();
            b.schluessel = $('pq-schluessel').value || '';
            b.ca = $('pq-ca').value || '';
            b.zert = $('pq-zert').value || '';
            b.privat = $('pq-privat').value || '';
            return b;
        },

        // Weicht das Formular vom Hinterlegten ab? Dann braucht auch "Pruefen" den
        // Code (der Broker entscheidet genauso – hier nur, damit nicht erst eine
        // Abweisung kommt). Gleich = nur die Aktion schicken, der Broker nimmt das Hinterlegte.
        _neueAngaben: function (b) {
            var d = this._stand || {};
            return b.url !== (d.url || '') || b.node !== (d.node || '')
                || b.quellen.join('\n') !== (d.quellen || []).join('\n')
                || !!(b.schluessel || b.ca || b.zert || b.privat);
        },

        // Abdruck der Eingaben fuer den Pruefschein: Speichern ohne zweiten Code nur
        // mit genau dem, was eben mit Code geprueft wurde (der Broker prueft dasselbe).
        // Gemerkt wird NUR der SHA-256: der Rumpf traegt den Client-Schluessel, und der
        // Schein lebt bis zu 10 Minuten im Seitenspeicher (Review 2026-12-18). Ohne
        // WebCrypto (unsicherer Kontext) gibt es keinen Abdruck ('') – dann verlangt
        // Speichern wieder den Code, statt den Klartext zu behalten.
        _abdruck: function (b) {
            var c = Object.assign({}, b);
            delete c.aktion; delete c.nachweis; delete c.pruefschein;
            var k = window.crypto && window.crypto.subtle, Kod = window.TextEncoder;
            if (!k || !Kod) return Promise.resolve('');
            return Promise.resolve().then(function () {
                return k.digest('SHA-256', new Kod().encode(JSON.stringify(c)));
            }).then(function (h) {
                return Array.prototype.map.call(new Uint8Array(h), function (x) {
                    return ('0' + x.toString(16)).slice(-2);
                }).join('');
            }).catch(function () { return ''; });
        },

        senden: function (aktion, ohneFrage) {
            var self = this;
            var body = this._body(aktion);
            var mitCode = aktion !== 'pruefen' || this._neueAngaben(body);
            if (aktion === 'pruefen' && !mitCode) body = { aktion: 'pruefen' };
            var vorlage = aktion === 'speichern' && this._schein ? this._abdruck(body) : Promise.resolve('');
            return vorlage.then(function (abd) { return self._senden(aktion, ohneFrage, body, mitCode, abd); });
        },

        _senden: function (aktion, ohneFrage, body, mitCode, abd) {
            var self = this;
            function zurueck() { self.zeigen(self._stand); }
            var schein = this._schein && this._schein.abdruck === abd ? this._schein.wert : '';
            if (aktion !== 'pruefen') this._schein = null;   // einmal vorgelegt = verbraucht
            if (mitCode) {
                var frage = aktion === 'aus'
                    ? T('pq.frage_aus', 'Zentralen Spiegel abschalten? Die vorherigen Paketquellen gelten danach wieder.')
                    : T('pq.frage_speichern', 'Spiegel einrichten? Alle anderen Paketquellen werden abgeschaltet (gesichert, beim Ausschalten zurückgelegt).');
                if (aktion !== 'pruefen' && !ohneFrage && !window.confirm(frage)) { zurueck(); return Promise.resolve(); }
                if (schein) {
                    body.pruefschein = schein;
                } else {
                    var code = window.Fernzugang._code();
                    if (code === null) { zurueck(); return Promise.resolve(); }
                    body.nachweis = code;
                }
            }
            var knoepfe = [$('pq-an'), $('pq-pruefen'), $('pq-speichern')].filter(Boolean);
            knoepfe.forEach(function (b) { b.disabled = true; });
            self._ergebnis('laeuft', {
                pruefen: T('pq.laeuft_pruefen', 'Paketlisten werden vom Spiegel geladen …'),
                speichern: T('pq.laeuft_speichern', 'Wird geprüft und eingerichtet …'),
                aus: T('pq.laeuft_aus', 'Wird abgeschaltet …')
            }[aktion]);
            return fetch('/api/broker/paketquelle', {
                method: 'POST', headers: authHeaders({ 'Content-Type': 'application/json' }),
                body: JSON.stringify(body)
            }).then(function (r) { return r.json().catch(function () { return {}; }); })
              .then(function (d) {
                  // Schein abgelaufen oder nicht angenommen: einmal mit Code nachfragen
                  if (schein && d && !d.ok && d.grund) return 'nochmal';
                  var text = self.meldungText(d);
                  if (d && d.ok) {
                      if (aktion === 'pruefen' && d.pruefschein) {
                          return self._abdruck(body).then(function (abd) {
                              if (abd) {
                                  self._schein = { wert: String(d.pruefschein), abdruck: abd };
                                  text += ' ' + T('pq.schein_hinweis', 'Speichern innerhalb von 10 Minuten braucht keinen zweiten Code.');
                              }
                              self._ergebnis('ok', text);
                          });
                      }
                      self._ergebnis('ok', text);
                      if (aktion !== 'pruefen') {
                          // Der Client-Schluessel geht nur hinein: nach dem Senden aus dem Dokument
                          FELDER.forEach(function (id) { var el = $(id); if (el) el.value = ''; });
                          self._formOffen = false;
                      }
                  } else {
                      self._ergebnis('fehler', T('pq.fehler', 'Fehlgeschlagen') + (text ? ': ' + text : ''));
                  }
              })
              .catch(function (e) { self._ergebnis('fehler', T('pq.fehler', 'Fehlgeschlagen') + ': ' + (e && e.message || e)); })
              .then(function (weiter) {
                  knoepfe.forEach(function (b) { b.disabled = false; });
                  if (weiter === 'nochmal') return self.senden(aktion, true);
                  return self.laden();
              });
        }
    };
    window.PaketQuelle = Pq;

    var sprache = window._lang;
    window.addEventListener('jarvis-lang-changed', function () {
        if (window._lang === sprache) return;
        sprache = window._lang;
        if (Pq._gezeigt) Pq.zeigen(Pq._stand);
    });
})();
