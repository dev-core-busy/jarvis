/*
 * Festplattenverschluesselung der Datenplatte (Haertung D4) – KI & System -> System-Einstellungen.
 *
 * Geschaltet wird im Root-Broker (backend/broker/datendisk.py). Einschalten in drei Schritten:
 *   1. pruefen: geht es hier, und wie wird entsperrt – vom TPM oder nach jedem Neustart von Hand?
 *   2. vorbereiten: die Passphrase erscheint EINMAL. Danach ist sie hier weg und muss aus dem Tresor
 *      zurueckkommen: wer sie verliert, verliert mit der naechsten gesperrten Platte alle Daten.
 *   3. starten: Freigabe-Code (wie fernzugang.js), dann laeuft der Vorgang auf dem Server.
 * Ohne TPM steht die Warnung schon VOR dem Einschalten da und braucht ein eigenes Haekchen –
 * danach startet der Server nicht mehr ohne Menschen.
 *
 * Waehrend die Dienste stillstehen, antwortet niemand: der letzte Stand bleibt dann stehen, und es
 * wird weitergefragt (dieselbe Regel wie im Code-Schutz, code_schutz.js).
 */
(function () {
    'use strict';

    function token() { return window.JarvisSitzung.token(); }
    function authHeaders(extra) { return Object.assign({ 'Authorization': 'Bearer ' + token() }, extra || {}); }
    function $(id) { return document.getElementById(id); }
    function T(key, def) {
        var v = (typeof window.t === 'function') ? window.t(key) : key;
        v = (v && v !== key) ? v : def;
        var marke = 'Jarvis';
        try { if (window.jarvisMarke) marke = window.jarvisMarke() || marke; } catch (e) { /* Rueckfall bleibt */ }
        return v.split('{marke}').join(marke);
    }
    function json(r) { return r.json().catch(function () { return {}; }); }
    function zeige(id, an) { var el = $(id); if (el) el.style.display = an ? '' : 'none'; }
    function setze(id, text) { var el = $(id); if (el) el.textContent = text; }

    var TAKT_MS = 3000;
    var OHNE_MELDUNG_MAX = 20;      // so viele Abfragen (rund 1 Minute) darf der Vorgang unbekannt bleiben

    var Ps = {
        _gebunden: false,
        _gezeigt: false,
        _stand: null,
        _pruefung: null,    // Antwort von "pruefen", solange der Dialog offen ist
        _zweck: '',         // wofuer der Dialog offen ist: an | aus | fortsetzen
        _wecker: null,
        _beobachtet: '',    // Kennung des Vorgangs, dessen Ende hier gemeldet werden soll
        _art: '',
        _ohneMeldung: 0,

        onShow: function () { this._bind(); this._gezeigt = true; return this.laden(); },

        _bind: function () {
            if (this._gebunden) return;
            this._gebunden = true;
            var self = this;
            function an(id, ev, fn) { var el = $(id); if (el) el.addEventListener(ev, fn); }
            // Nur auf 'change' hoeren – das <label> schaltet selbst um
            an('plv-an', 'change', function () { return $('plv-an').checked ? self.vorbereiten() : self.eingabe('aus'); });
            an('plv-fortsetzen', 'click', function () { self.eingabe('fortsetzen'); });
            an('plv-verstanden', 'change', function () { self._weiterFrei(); });
            an('plv-kopieren', 'click', function () { self._kopieren(); });
            an('plv-weiter', 'click', function () { self.eingabe('an'); });
            an('plv-los', 'click', function () { self.starten(); });
            an('plv-feld', 'keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); self.starten(); } });
            document.querySelectorAll('#platten-schutz .plv-abbrechen').forEach(function (b) {
                b.addEventListener('click', function () { self._dialogZu(); self.zeigen(self._stand); });
            });
        },

        laden: function () {
            var self = this;
            return fetch('/api/broker/platte/status', { headers: authHeaders() })
                .then(function (r) {
                    // Abgelaufene Anmeldung: weiterfragen hilft nicht, der Vorgang laeuft trotzdem
                    if (self._beobachtet && (r.status === 401 || r.status === 403)) {
                        self._beobachtet = '';
                        return self._ergebnis('fehler', T('csz.abgemeldet', 'Die Anmeldung ist abgelaufen. Der Vorgang läuft auf dem Server weiter, nach dem Anmelden steht hier der Stand.'));
                    }
                    return json(r).then(function (d) { self.zeigen(d && d.ok ? d : null); });
                })
                .catch(function () { self.zeigen(null); });
        },

        // ── Texte ───────────────────────────────────────────────────────
        // "Nicht abfragbar" wird nicht zu "nicht verschluesselt" gemacht
        statusText: function (d) {
            if (!d) return T('plv.st_fehler', 'Der Zustand ließ sich nicht abfragen.');
            if (!d.platte) return T('plv.st_keine', 'Dieser Server hat keine eigene Datenplatte. Verschlüsselt wird nur eine getrennte Platte mit den Daten, nicht die Systemplatte.');
            if (d.lauf && d.lauf.laeuft) return T('plv.st_laeuft', 'Gerade läuft eine Umstellung.');
            if (d.neustart) return T('plv.st_neustart', 'Die Umstellung wurde hart beendet, ein Teil der Platte steht still. Ein normaler Neustart bliebe hängen. Bitte auf dem Server ausführen: sudo jarvis-datendisk neustart – nach dem Entsperren geht es von selbst weiter. Die Daten sind nicht verloren.');
            if (d.umstellung) return T('plv.st_unterbrochen', 'Die Umstellung wurde unterbrochen. Die Daten sind vollständig, geschützt ist aber nur ein Teil davon.');
            if (!d.an) return T('plv.st_aus', 'Nicht verschlüsselt. Wer die Platte oder ein Abbild des Servers in die Hand bekommt, kann alle Daten lesen.');
            var text = d.modus === 'tpm'
                ? T('plv.st_tpm', 'Verschlüsselt seit {datum}. Der Server entsperrt die Platte beim Start selbst.')
                : T('plv.st_passphrase', 'Verschlüsselt seit {datum}. Nach jedem Neustart muss die Platte von Hand entsperrt werden.');
            return text.replace('{datum}', d.seit ? new Date(d.seit * 1000).toLocaleString() : '?');
        },

        // Warnung ohne TPM: erst der Grund, dann die Folge. '' = es gibt eines
        tpmWarnung: function (tpm) {
            if (!tpm || tpm.da) return '';
            var grund = {
                version: T('plv.tpm_version', 'Das TPM (Sicherheitschip) dieses Servers ist nicht verwendbar, nötig ist Version 2.0.'),
                unbrauchbar: T('plv.tpm_unbrauchbar', 'Dieser Server hat ein TPM (Sicherheitschip), es hat in der Generalprobe aber nicht funktioniert.')
            }[tpm.grund] || T('plv.tpm_keins', 'Dieser Server hat kein TPM (Sicherheitschip), das die Platte beim Start entsperren könnte.');
            return grund + ' ' + T('plv.tpm_folge', 'Mit Verschlüsselung bleibt {marke} deshalb nach jedem Neustart aus, auch nach einem Update oder Stromausfall, bis ein Administrator sich per SSH anmeldet und die Passphrase eingibt.');
        },

        grundText: function (g) {
            return {
                keine_platte: T('plv.g_keine_platte', 'Es gibt keine eigene Datenplatte.'),
                schon_an: T('plv.g_schon_an', 'Die Datenplatte ist schon verschlüsselt.'),
                aufbau: T('plv.g_aufbau', 'Die Datenplatte ist anders aufgebaut als erwartet. Nötig ist eine einzelne Partition mit dem Dateisystem ext4.'),
                fstab: T('plv.g_fstab', 'Die Datenplatte ist in /etc/fstab nicht über UUID oder LABEL eingetragen.'),
                startvorbehalt: T('plv.g_startvorbehalt', '{marke} würde auch ohne Datenplatte starten und dann neue Schlüssel anlegen. Zuerst muss der Start an die Platte gebunden werden.'),
                voll: T('plv.g_voll', 'Auf der Datenplatte ist zu wenig Platz frei.')
            }[g] || g;
        },

        hinweisText: function (h) {
            return {
                auslagerung: T('plv.h_auslagerung', 'Der Server lagert Arbeitsspeicher auf die Systemplatte aus. Teile der Daten können dort weiter unverschlüsselt liegen.'),
                sicherer_start: T('plv.h_sicherer_start', 'Der sichere Start (Secure Boot) ist aus. Das TPM schützt dann die einzelne Platte, aber nicht vor jemandem, der den ganzen Server startet.')
            }[h] || h;
        },

        schrittText: function (lauf) {
            return {
                pakete: T('plv.s_pakete', 'Programme für die Verschlüsselung werden eingespielt …'),
                probe: T('plv.s_probe', 'Generalprobe an einer Wegwerfplatte …'),
                anhalten: T('plv.s_anhalten', 'Die Platte wird umgestellt, {marke} ist kurz nicht erreichbar …'),
                verschluesseln: T('plv.s_verschluesseln', 'Der Inhalt wird verschlüsselt, {marke} läuft weiter …'),
                entschluesseln: T('plv.s_entschluesseln', 'Der Inhalt wird entschlüsselt, {marke} läuft weiter …'),
                umstellen: T('plv.s_umstellen', 'Die Platte wird zurückgestellt, {marke} ist kurz nicht erreichbar …'),
                abschluss: T('plv.s_abschluss', 'Letzte Schritte …')
            }[lauf.schritt] || T('plv.s_start', 'Wird vorbereitet …');
        },

        // ── Anzeige ─────────────────────────────────────────────────────
        zeigen: function (d) {
            if (!d && this._beobachtet) return this._wieder();
            this._stand = d;
            var lauf = (d && d.lauf) || {}, laeuft = !!lauf.laeuft, cb = $('plv-an');
            var wartet = !!this._beobachtet && !laeuft && lauf.kennung !== this._beobachtet;
            if (wartet && ++this._ohneMeldung > OHNE_MELDUNG_MAX) {
                wartet = false;
                this._beobachtet = '';
                this._ergebnis('fehler', T('csz.verloren', 'Zu diesem Vorgang gibt es keine Rückmeldung mehr. Der Zustand oben ist der aktuelle.'));
            }
            var unterwegs = laeuft || wartet, offen = !!(d && d.umstellung) && !unterwegs;
            if (cb) {
                cb.checked = unterwegs ? (wartet ? this._art : lauf.art) === 'an' : !!(d && d.an);
                // Eine angefangene Umstellung wird zuerst beendet, nicht umgekehrt
                cb.disabled = !d || !d.platte || unterwegs || offen;
            }
            setze('plv-status', this.statusText(d));
            zeige('plv-fortsetzen', offen && !d.neustart && !this._zweck);
            var warnung = d && d.platte && !(d.an && d.modus === 'tpm') ? this.tpmWarnung(d.tpm) : '';
            setze('plv-warnung-text', warnung);
            setze('plv-befehl', (d && d.befehl) || '');
            zeige('plv-warnung', !!warnung);
            if (unterwegs) {
                if (laeuft) { this._beobachtet = lauf.kennung; this._ohneMeldung = 0; }
                this._laufend(laeuft ? lauf : { art: this._art });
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

        // Einmal aufbauen, danach nur fuellen – sonst faengt der Kreis bei jeder Abfrage neu an
        _laufend: function (lauf) {
            var el = $('plv-result');
            if (!el) return;
            if (!el.querySelector('.vis-progress-bar')) {
                this._ergebnis('laeuft', ' ');
                var text = document.createElement('span'), balken = document.createElement('div'), fuell = document.createElement('div'), unten = document.createElement('div');
                text.className = 'plv-schritt';
                el.replaceChild(text, el.lastChild);
                balken.className = 'vis-progress-bar';
                balken.setAttribute('role', 'progressbar');
                balken.setAttribute('aria-valuemin', '0');
                balken.setAttribute('aria-valuemax', '100');
                fuell.className = 'vis-progress-fill vis-progress-pulse';
                balken.appendChild(fuell);
                unten.className = 'csz-dauer plv-dauer';
                el.appendChild(balken);
                el.appendChild(unten);
            }
            el.querySelector('.plv-schritt').textContent = this.schrittText(lauf);
            var p = Math.max(0, Math.min(100, Number(lauf.prozent) || 0)), teile = [p + ' %'];
            el.querySelector('.vis-progress-fill').style.width = Math.max(2, p) + '%';
            el.querySelector('.vis-progress-bar').setAttribute('aria-valuenow', String(p));
            if (typeof lauf.rest_s === 'number') teile.push(T('plv.rest', 'noch etwa {min} min').replace('{min}', Math.max(1, Math.round(lauf.rest_s / 60))));
            teile.push(T('plv.zu', 'Die Seite kann geschlossen werden, der Vorgang läuft auf dem Server weiter.'));
            el.querySelector('.plv-dauer').textContent = teile.join(' · ');
        },

        _fertig: function (lauf) {
            if (!lauf.erfolg) {
                return this._ergebnis('fehler', T('plv.fehler', 'Nicht beendet') + (lauf.fehler ? ': ' + lauf.fehler : ''));
            }
            if (lauf.art === 'aus') return this._ergebnis('ok', T('plv.ok_aus', 'Die Datenplatte ist nicht mehr verschlüsselt.'));
            if (lauf.warnung === 'tpm') {
                return this._ergebnis('fehler', T('plv.ok_ohne_tpm', 'Die Datenplatte ist verschlüsselt, das TPM ließ sich aber nicht verbinden. Nach einem Neustart ist die Passphrase nötig.'));
            }
            this._ergebnis('ok', T('plv.ok_an', 'Die Datenplatte ist verschlüsselt. Ältere Backups und Snapshots des Servers sind es nicht – sie sollten gelöscht werden, sobald es ein neues Backup gibt.'));
        },

        _ergebnis: function (art, text) {
            var el = $('plv-result');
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

        // ── Dialog ──────────────────────────────────────────────────────
        _post: function (rumpf) {
            return fetch('/api/broker/platte', {
                method: 'POST', headers: authHeaders({ 'Content-Type': 'application/json' }), body: JSON.stringify(rumpf)
            }).then(json);
        },

        _abgelehnt: function (d) {
            var text = (d && d.grund && window.Fernzugang._codeText(d.grund))
                || (d && d.kennwort && T('plv.falsch', 'Die Passphrase stimmt nicht.')) || (d && (d.meldung || d.error)) || '';
            this._ergebnis('fehler', T('csz.abgelehnt', 'Nicht gestartet') + (text ? ': ' + text : ''));
        },

        _dialogZu: function () {
            this._zweck = '';
            this._pruefung = null;
            setze('plv-wert', '');
            if ($('plv-feld')) $('plv-feld').value = '';
            if ($('plv-verstanden')) $('plv-verstanden').checked = false;
            zeige('plv-ablegen', false);
            zeige('plv-eingabe', false);
        },

        // Schritt 1 und 2: geht es, und die Passphrase zeigen
        vorbereiten: function () {
            var self = this, cb = $('plv-an');
            function zurueck() { self._dialogZu(); self.zeigen(self._stand); }
            if (cb) cb.disabled = true;
            self._ergebnis('laeuft', T('csz.prueft', 'Wird geprüft …'));
            return self._post({ aktion: 'pruefen' }).then(function (p) {
                if (!p || !p.ok || !p.moeglich) {
                    self._abgelehnt(p && p.ok ? { meldung: (p.gruende || []).map(self.grundText).join(' ') } : p);
                    return zurueck();
                }
                return self._post({ aktion: 'vorbereiten' }).then(function (v) {
                    if (!v || !v.ok || !v.passphrase) { self._abgelehnt(v); return zurueck(); }
                    self._ergebnis('ok', '');
                    self._pruefung = p;
                    self._zweck = 'an';
                    var ohne = p.modus !== 'tpm';
                    setze('plv-wert', v.passphrase);
                    setze('plv-kopieren', T('gs.kopieren', 'Kopieren'));
                    setze('plv-wofuer', ohne
                        ? T('plv.wofuer_ohne', 'Sie wird nach jedem Neustart gebraucht und hier nur dieses eine Mal angezeigt. Geht sie verloren, sind alle Daten verloren.')
                        : T('plv.wofuer_tpm', 'Im Alltag wird sie nicht gebraucht, nur wenn das TPM ausfällt oder die Platte umzieht. Sie wird hier nur dieses eine Mal angezeigt. Geht sie verloren, sind die Daten in so einem Fall verloren.'));
                    setze('plv-hinweise', [T('plv.ablauf', 'Legen Sie vorher ein Backup an. Zum Umstellen steht {marke} etwa eine Minute still, alle Benutzer werden getrennt. Danach wird im Hintergrund verschlüsselt, je nach Größe bis zu einer Stunde oder länger.')]
                        .concat((p.hinweise || []).map(self.hinweisText)).join('\n\n'));
                    zeige('plv-verstanden-zeile', ohne);
                    self._weiterFrei();
                    zeige('plv-ablegen', true);
                });
            }).catch(function (e) { self._abgelehnt({ error: e && e.message }); zurueck(); });
        },

        _weiterFrei: function () {
            var k = $('plv-weiter');
            if (k) k.disabled = !!this._pruefung && this._pruefung.modus !== 'tpm' && !$('plv-verstanden').checked;
        },

        _kopieren: function () {
            var wert = $('plv-wert');
            function markieren() {
                var r = document.createRange(), s = window.getSelection();
                r.selectNodeContents(wert);
                s.removeAllRanges();
                s.addRange(r);
                setze('plv-kopieren', T('gs.markiert', 'Markiert – mit Strg+C kopieren'));
            }
            if (navigator.clipboard && navigator.clipboard.writeText) {
                return navigator.clipboard.writeText(wert.textContent)
                    .then(function () { setze('plv-kopieren', T('gs.kopiert', 'Kopiert')); }, markieren);
            }
            markieren();
        },

        // Schritt 3: Passphrase zurueckholen – zum Einschalten, Ausschalten und Fortsetzen
        eingabe: function (zweck) {
            this._zweck = zweck;
            setze('plv-wert', '');      // ab hier kennt nur noch der Tresor sie
            zeige('plv-ablegen', false);
            this._ergebnis('ok', '');
            setze('plv-frage', {
                an: T('plv.frage_an', 'Passphrase jetzt aus dem Tresor einfügen. So ist sicher, dass sie dort angekommen ist.'),
                aus: T('plv.frage_aus', 'Verschlüsselung ausschalten? Danach liegen alle Daten wieder lesbar auf der Platte. Der Inhalt wird im Hintergrund entschlüsselt, am Ende steht {marke} kurz still.'),
                fortsetzen: T('plv.frage_fortsetzen', 'Die unterbrochene Umstellung wird dort fortgesetzt, wo sie stehen blieb.')
            }[zweck]);
            setze('plv-los', {
                an: T('plv.los_an', 'Verschlüsselung starten'),
                aus: T('plv.los_aus', 'Verschlüsselung ausschalten'),
                fortsetzen: T('plv.los_fortsetzen', 'Fortsetzen')
            }[zweck]);
            zeige('plv-fortsetzen', false);
            zeige('plv-eingabe', true);
            if ($('plv-an')) $('plv-an').disabled = true;
            if ($('plv-feld')) { $('plv-feld').value = ''; $('plv-feld').focus(); }
        },

        starten: function () {
            var self = this, zweck = self._zweck, feld = $('plv-feld'), los = $('plv-los'), code = '';
            if (!zweck || !feld || los.disabled) return Promise.resolve();
            if (!feld.value.trim()) { feld.focus(); return Promise.resolve(); }
            if (zweck !== 'fortsetzen') {
                code = window.Fernzugang._code();
                if (code === null) return Promise.resolve();
            }
            los.disabled = true;
            self._ergebnis('laeuft', T('plv.s_start', 'Wird vorbereitet …'));
            return self._post({ aktion: zweck, passphrase: feld.value, nachweis: code,
                                modus: self._pruefung ? self._pruefung.modus : '' }).then(function (d) {
                // Falscher Code oder Vertipper: der Dialog bleibt offen, die Passphrase gilt weiter
                if (!d || !d.ok) return self._abgelehnt(d);
                self._beobachtet = d.kennung;
                self._art = d.art;
                self._ohneMeldung = 0;
                self._dialogZu();
                return self.laden();
            }).catch(function (e) { self._abgelehnt({ error: e && e.message }); })
              .then(function () { los.disabled = false; });
        }
    };
    window.PlattenSchutz = Ps;

    // Sprachwechsel: nur neu beschriften. Eine gerade angezeigte Passphrase bleibt stehen –
    // sie kommt kein zweites Mal vom Server.
    var sprache = window._lang;
    window.addEventListener('jarvis-lang-changed', function () {
        if (window._lang === sprache) return;
        sprache = window._lang;
        if (Ps._gezeigt && !Ps._zweck) Ps.zeigen(Ps._stand);
    });
})();
