// E-Mail-Versand (Einstellungen -> KI & System -> E-Mail-Versand, 2026-11-24).
// Empfaenger, weiterleitender Mailserver, Absender, Betreff und die vier
// Meldungsarten; Speichern und Einrichten laufen ueber den Broker
// (backend/broker/meta.py). KEIN Freigabe-Code (Betreiberentscheid 2026-11-24:
// Administratoren sind mit Zwei-Faktor angemeldet).
(function () {
    'use strict';

    function $(id) { return document.getElementById(id); }
    function authHeaders(extra) {
        return Object.assign({ 'Authorization': 'Bearer ' + window.JarvisSitzung.token() }, extra || {});
    }
    function T(key, def, vars) {
        var s = (typeof window.t === 'function') ? window.t(key) : '';
        if (!s || s === key) s = def;
        Object.keys(vars || {}).forEach(function (k) { s = s.split('{' + k + '}').join(vars[k]); });
        return s;
    }
    // Rueckmeldung des Servers in der gewaehlten Sprache: der Server schickt
    // eine Kennung (code) und Werte, der deutsche Satz (meldung) ist nur der
    // Rueckfall fuer eine unbekannte Kennung (gemeldet 2026-11-24: bei FR kam
    // "Échec : Keine gültige Absenderadresse").
    function meldungText(d) {
        if (!d) return '';
        var w = d.werte || {};
        var vorlage = d.code ? T('mv.m_' + d.code, '') : '';
        if (!vorlage) return String(d.meldung || d.error || '');
        return vorlage.replace(/\{(\w+)\}/g, function (_, k) {
            if (k === 'feld' && w.feld) return T('mv.feld_' + w.feld, String(w.feld));
            return w[k] == null ? '' : String(w[k]);
        });
    }
    function zeit(ts) {
        try { return new Date(ts * 1000).toLocaleString(); } catch (e) { return ''; }
    }

    var Mv = {
        _bound: false,
        _stand: null,

        onShow: function () { this._bind(); this.laden(); },

        _bind: function () {
            if (this._bound) return;
            this._bound = true;
            var self = this;
            var an = function (id, fn) { var el = $(id); if (el) el.addEventListener('click', fn); };
            an('mv-speichern', function () { self.speichern(); });
            an('mv-test', function () { self.test(); });
            an('mv-einrichten', function () { self.einrichten(); });
            // Schalter "E-Mail-Versand einschalten" (wie "RDP erlauben", 2026-11-29).
            // Nur auf 'change' hoeren – das <label> schaltet selbst um.
            var cb = $('mv-an');
            if (cb) cb.addEventListener('change', function () { self.schalten(cb.checked); });
            // Mails in der Oberflaechensprache (gemeldet 2026-11-24): wer die
            // Sprache umschaltet, stellt die Mails mit um. i18n.js loest das
            // Ereignis am WINDOW aus – die erste Fassung hoerte am document und
            // bekam es nie (auf ECHT gemeldet: FR gewaehlt, Mail deutsch).
            window.addEventListener('jarvis-lang-changed', function () { self.spracheNachziehen(); });
        },

        // felderBehalten: nach einem GESCHEITERTEN Speichern bleiben die
        // Eingaben stehen – sonst ueberschrieb der Server-Stand sie, und der
        // Benutzer musste alles neu tippen (gemeldet 2026-11-24).
        laden: function (felderBehalten) {
            var self = this;
            return fetch('/api/broker/mailversand/status', { headers: authHeaders() })
                .then(function (r) { return r.json().catch(function () { return null; }); })
                .then(function (d) {
                    self.zeigen(d && d.ok ? d : null, felderBehalten);
                    // Beim Oeffnen: weicht die gespeicherte Mailsprache von der
                    // gewaehlten ab (Sprache vorher woanders umgestellt), gleich
                    // nachziehen. Nach einem Nachziehen kommt felderBehalten=true
                    // – keine Schleife.
                    if (!felderBehalten && d && d.ok && d.installiert && d.sprache !== self.aktuelleSprache()) {
                        return self.spracheNachziehen();
                    }
                })
                .catch(function () { self.zeigen(null); });
        },

        // Statuszeilen aus dem Zustand; "unbekannt" bleibt unbekannt.
        statusZeilen: function (d) {
            if (!d) return [T('mv.st_fehler', 'Der Zustand ließ sich nicht abfragen.')];
            if (!d.installiert) return [T('mv.st_fehlt', 'Auf diesem Server ist noch kein Mailserver eingerichtet – es werden keine E-Mails verschickt.')];
            var z = [];
            // Schalter aus: das ist die Aussage – "Bereit" waere hier falsch.
            if (d.versand_an === false) z.push(T('mv.st_versand_aus', 'Ausgeschaltet – es werden keine Meldungen per E-Mail verschickt. Empfänger und Meldungsarten bleiben gespeichert.'));
            else if (!d.aktiv) z.push(T('mv.st_aus', 'Der Mailserver ist eingerichtet, läuft aber nicht.'));
            else if (!(d.empfaenger || []).length) z.push(T('mv.st_kein_empf', 'Bereit – aber es ist noch kein Empfänger eingetragen.'));
            else z.push(T('mv.st_ok', 'Bereit – Meldungen gehen an {empf}.', { empf: d.empfaenger.join(', ') }));
            if (d.konfig_aktuell === false) z.push(T('mv.st_veraltet', 'Die Konfiguration des Mailservers weicht von diesen Einstellungen ab – bitte einmal speichern.'));
            if ((d.lauscht || []).length) z.push(T('mv.st_lauscht', 'Achtung: der Mailserver nimmt Verbindungen an ({adr}).', { adr: d.lauscht.join(', ') }));
            var w = d.warteschlange || {};
            if (w.anzahl) z.push(T('mv.st_warteschlange', '{n} Nachricht(en) warten auf Zustellung.', { n: w.anzahl }) + (w.grund ? ' (' + w.grund + ')' : ''));
            z.push(T('mv.st_sprache', 'Meldungen werden auf {sprache} verschickt.', { sprache: this.sprachName(d.sprache) }));
            return z;
        },

        sprachName: function (code) {
            return T('mv.sprache_' + (code || 'de'), { de: 'Deutsch', en: 'Englisch', fr: 'Französisch', nl: 'Niederländisch' }[code] || 'Deutsch');
        },

        aktuelleSprache: function () {
            var l = window._lang || 'de';
            return ['de', 'en', 'fr', 'nl'].indexOf(l) >= 0 ? l : 'de';
        },

        marke: function () {
            try { if (window.jarvisMarke) return window.jarvisMarke() || ''; } catch (e) { /* Rueckfall leer */ }
            return '';
        },

        // Nach einem Sprachwechsel: nur Sprache und Marke speichern, und nur
        // wenn der Stand geladen ist und wirklich abweicht – kein Schreiben bei
        // jedem Aufruf. Scheitert es, bleibt die Statuszeile ehrlich (sie nennt
        // die Sprache des SERVERS).
        spracheNachziehen: function () {
            var self = this, d = this._stand;
            if (!d || !d.installiert || d.sprache === this.aktuelleSprache()) { if (d) this.zeigen(d, true); return null; }
            return fetch('/api/broker/mailversand', {
                method: 'POST', headers: authHeaders({ 'Content-Type': 'application/json' }),
                body: JSON.stringify({ aktion: 'sprache', sprache: this.aktuelleSprache(), marke: this.marke() })
            }).then(function (r) { return r.json().catch(function () { return {}; }); })
              .catch(function () { return {}; })
              .then(function () { return self.laden(true); });
        },

        zeigen: function (d, felderBehalten) {
            this._stand = d;
            var box = $('mv-status');
            if (box) box.textContent = this.statusZeilen(d).join(' ');
            var ein = $('mv-einrichten');
            if (ein) ein.style.display = (d && !d.installiert) ? '' : 'none';
            // Schalter: Stand des Servers; ohne Mailserver gibt es nichts einzuschalten
            var sch = $('mv-an');
            if (sch) {
                sch.checked = !!(d && d.installiert && d.versand_an !== false);
                sch.disabled = !d || !d.installiert || !!this._belegt;
            }
            var e = $('mv-empfaenger'), r = $('mv-relay');
            if (d && !felderBehalten) {
                if (e) e.value = (d.empfaenger || []).join(', ');
                if (r) r.value = d.relay || '';
                var vg = d.vorgabe || {};
                [['mv-absender', 'absender'], ['mv-absender-name', 'absender_name'], ['mv-betreff', 'betreff']].forEach(function (f) {
                    var el = $(f[0]);
                    if (!el) return;
                    el.value = d[f[1]] || '';
                    // Die Vorgabe ist der ECHTE Wert, der ohne Eingabe gilt – also
                    // ein Vorschlag, den TAB uebernimmt (tabfill.js, Platzhalter UND
                    // Markierung in einem Zug; gemeldet 2026-11-24).
                    if (window.JarvisTabfill) window.JarvisTabfill.vorschlag(el, vg[f[1]] || '');
                });
                document.querySelectorAll('#mv-quellen input[data-quelle]').forEach(function (cb) {
                    cb.checked = (d.quellen || []).indexOf(cb.getAttribute('data-quelle')) >= 0;
                });
            }
            ['mv-speichern', 'mv-test'].forEach(function (id) { var b = $(id); if (b) b.disabled = !d; });
            var t = $('mv-test');
            if (t) t.disabled = !d || !d.installiert || !(d.empfaenger || []).length;
            this._letzte(d);
        },

        _letzte: function (d) {
            var el = $('mv-letzte');
            if (!el) return;
            el.textContent = '';
            var liste = (d && d.letzte) || [];
            if (!liste.length) return;
            var kopf = document.createElement('div');
            kopf.className = 'systab-label';
            kopf.textContent = T('mv.letzte_titel', 'Zuletzt verschickt');
            el.appendChild(kopf);
            liste.slice().reverse().slice(0, 5).forEach(function (x) {
                var zeile = document.createElement('div');
                zeile.className = 'kb-hint';
                zeile.style.margin = '0';
                zeile.textContent = zeit(x.zeit) + ' – ' + (x.betreff || '') + ' – '
                    + (x.ok ? T('mv.letzte_ok', 'übergeben') : T('mv.letzte_fehler', 'Fehler') + ': ' + (x.fehler || ''));
                el.appendChild(zeile);
            });
        },

        _ergebnis: function (ok, text) {
            var el = $('mv-result');
            if (!el) return;
            el.className = 'sec-ssh-result ' + (ok ? 'ok' : 'fehler');
            el.textContent = text || '';
            el.style.display = text ? '' : 'none';
        },

        _quellen: function () {
            var q = [];
            document.querySelectorAll('#mv-quellen input[data-quelle]').forEach(function (cb) {
                if (cb.checked) q.push(cb.getAttribute('data-quelle'));
            });
            return q;
        },

        _senden: function (body, okText) {
            var self = this;
            var knoepfe = ['mv-speichern', 'mv-test', 'mv-einrichten', 'mv-an'].map($).filter(Boolean);
            var gelungen = false;
            self._belegt = true;
            knoepfe.forEach(function (b) { b.disabled = true; });
            self._ergebnis(true, T('mv.laeuft', 'Wird ausgeführt …'));
            return fetch('/api/broker/mailversand', {
                method: 'POST', headers: authHeaders({ 'Content-Type': 'application/json' }),
                body: JSON.stringify(body)
            }).then(function (r) { return r.json().catch(function () { return {}; }); })
              .then(function (d) {
                  if (d && d.ok && d.gedrosselt) self._ergebnis(false, T('mv.gedrosselt', 'Zu viele Testnachrichten in der letzten Stunde – bitte später erneut versuchen.'));
                  // ok, aber nichts verschickt (kein Empfaenger, Art aus): sagen, warum
                  else if (d && d.ok && d.gesendet === false) self._ergebnis(false, meldungText(d));
                  // Ausschalten/Umleiten: vorher ging eine Mail an die bisherigen
                  // Empfaenger. Scheiterte sie, bleibt der Hinweis stehen (Fehlerfarbe).
                  else if (d && d.ok && d.abschied && !d.abschied.ok) {
                      gelungen = true;
                      self._ergebnis(false, d.abschied.code === 'abschied_wartet'
                          ? T('mv.abschied_wartet', 'Übernommen – die Benachrichtigung an die bisherigen Empfänger lag noch in der Warteschlange und geht jetzt über den neuen Mailserver hinaus. Bitte prüfen Sie, ob sie ankommt.')
                          : T('mv.abschied_fehler', 'Übernommen – aber die Benachrichtigung an die bisherigen Empfänger ging nicht hinaus. Bitte informieren Sie sie selbst.'));
                  }
                  else if (d && d.ok && d.abschied) {
                      gelungen = true;
                      self._ergebnis(true, okText + ' ' + T('mv.abschied_ok', 'Die bisherigen Empfänger wurden per E-Mail benachrichtigt.'));
                  }
                  else if (d && d.ok) { gelungen = true; self._ergebnis(true, okText); }
                  else {
                      var text = meldungText(d);
                      self._ergebnis(false, T('mv.fehler', 'Fehlgeschlagen') + (text ? ': ' + text : ''));
                  }
              })
              .catch(function (e) { self._ergebnis(false, T('mv.fehler', 'Fehlgeschlagen') + ': ' + (e && e.message || e)); })
              .then(function () {
                  self._belegt = false;
                  knoepfe.forEach(function (b) { b.disabled = false; });
                  // Nur nach Erfolg zeigt das Formular wieder den Server-Stand;
                  // nach einem Fehler bleiben die Eingaben zum Korrigieren stehen.
                  return self.laden(!gelungen);
              });
        },

        speichern: function () {
            var empf = ($('mv-empfaenger') || {}).value || '';
            var relay = ($('mv-relay') || {}).value || '';
            var wert = function (id) { return ($(id) || {}).value || ''; };
            var body = { aktion: 'speichern', empfaenger: empf, relay: relay, quellen: this._quellen(),
                         sprache: this.aktuelleSprache(), marke: this.marke(),
                         absender: wert('mv-absender'), absender_name: wert('mv-absender-name'),
                         betreff: wert('mv-betreff') };
            return this._senden(body, T('mv.ok_gespeichert', 'Gespeichert.'));
        },

        einrichten: function () {
            if (!window.confirm(T('mv.einrichten_frage', 'Den Mailserver installieren und einrichten? Er verschickt nur Meldungen dieses Servers und nimmt keine Verbindungen von außen an.'))) return;
            return this._senden({ aktion: 'einrichten' }, T('mv.ok_eingerichtet', 'Mailserver eingerichtet.'));
        },

        // Schalter: Rueckfrage, dann speichern; danach zeigt laden() den Stand
        // des Servers (ein gescheiterter Klick springt dort zurueck). Kein
        // Freigabe-Code – wie beim uebrigen Mailversand (Betreiberentscheid 2026-11-24).
        schalten: function (an) {
            var frage = an
                ? T('mv.an_frage', 'E-Mail-Versand einschalten? Meldungen der eingeschalteten Arten gehen danach an die eingetragenen Empfänger.')
                : T('mv.aus_frage', 'E-Mail-Versand ausschalten? Danach geht keine Meldung mehr per E-Mail hinaus, auch keine Systemmeldung. Empfänger und Meldungsarten bleiben gespeichert.');
            if (!window.confirm(frage)) {
                var cb = $('mv-an');
                if (cb) cb.checked = !an;
                return null;
            }
            return this._senden({ aktion: 'aktiv', an: !!an },
                an ? T('mv.m_versand_an', 'E-Mail-Versand eingeschaltet') : T('mv.m_versand_aus', 'E-Mail-Versand ausgeschaltet'));
        },

        test: function () {
            var self = this;
            // Erst die Sprache angleichen, dann senden – sonst kaeme die Testmail
            // in der alten Sprache (auf ECHT gemeldet, 2026-11-24).
            return Promise.resolve(this.spracheNachziehen()).then(function () { return self._testSenden(); });
        },

        _testSenden: function () {
            return this._senden({ aktion: 'test' }, T('mv.ok_test', 'Testnachricht übergeben – sie sollte in wenigen Minuten ankommen.'));
        }
    };

    Mv._meldungText = meldungText;
    window.MailVersand = Mv;
})();
