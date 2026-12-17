/* Fernzugang (SSH) – Einstellungen → Sicherheit (BSI M7).
   Zustand und Aenderungen ueber /api/broker/ssh/* (Broker: backend/broker/fernzugang.py,
   Regeln in deploy/security/ssh_haertung.sh und firewall.sh).

   Jede Aenderung ist ZWEISTUFIG: "Test" wirkt sofort und wird nach der Frist vom
   Server selbst zurueckgenommen; erst "Bestaetigen" macht sie dauerhaft. Die
   Weboberflaeche kann nicht pruefen, ob ein NEUES SSH-Login noch geht – das muss
   der Mensch in einem zweiten Terminal tun, bevor er bestaetigt.

   Oeffentliche Schluessel hinterlegen/entfernen (seit 2026-10-20, vorher
   bewusst nur Anleitung): immer mit Freigabe-Code, Pruefen, Schreiben und
   Rechte macht der BROKER (fernzugang.schluessel). Der Fingerabdruck hier ist
   nur die VORSCHAU zum Abgleich mit dem eigenen Rechner.

   Fehlgeschlagene Anmeldungen (seit 2026-11-29, Betreiberentscheid): der
   SSH-Befund der Serverueberwachung (/api/system/ueberwachung, derselbe, den das
   Zahnrad zaehlt) mit Knopf "Warnung zuruecksetzen" – immer mit Freigabe-Code,
   den der BROKER prueft (broker.ssh_fehl_zuruecksetzen). Danach wird die
   Zahnrad-Badge sofort nachgezogen (JarvisSettingsBtn.aktualisiere).

   Erlaubte Netze fuer die Weboberflaeche (seit 2026-12-17, Betreiber: "Bereiche
   sperren wuerde Sinn machen"): neben der Freigabe eine Liste GESPERRTER Netze
   (DIENST_SPERREN, gilt in jeder Wirkung) – Knopf "Sperren" an jedem fremden
   Netz und an der Eingabezeile, Pills mit Muelleimer, im selben Test/Bestaetigen.
   Dazu die Zahnrad-Warnung "Zugriffe von ausserhalb der Freigabe" mit Knopf
   "Warnung zuruecksetzen" (OHNE Freigabe-Code, Betreiberentscheid 2026-12-17;
   broker.dienst_netze warnung_zuruecksetzen). */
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
        return (window.t && window.t(key) !== key ? window.t(key) : null) || def;
    }
    // ── Adressen rechnen (nur IPv4, als BigInt) ─────────────────────────────
    // Nur fuer die ANZEIGE im Helfer (enthalten? doppelt?). Massgeblich prueft
    // und normiert der Server (firewall.sh, Python ipaddress). IPv6 wird in
    // diesem Haus nicht verwendet: es gilt hier als ungueltige Eingabe und
    // erscheint nicht als Vorschlag (Betreiber 2026-12-10).
    function ipZuZahl(ip) {
        ip = String(ip || '').trim();
        var m = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec(ip);
        if (!m) return null;
        var t = m.slice(1).map(Number);
        if (t.some(function (x) { return x > 255; })) return null;
        return { v: 4, n: BigInt(((t[0] * 256 + t[1]) * 256 + t[2]) * 256 + t[3]) };
    }
    function zahlZuIp(n) {
        var o = [];
        for (var i = 0; i < 4; i++) { o.unshift(Number(n & BigInt(255))); n >>= BigInt(8); }
        return o.join('.');
    }
    /* "adresse[/praefix]" -> {v, netz, praefix, text} oder null. Ohne Praefix
       gilt `umfang`: einzeln (/32), klein (/24), gross (/16). Host-Bits werden
       genullt wie bei ipaddress(strict=False). */
    function netzNormieren(eingabe, umfang) {
        var roh = String(eingabe || '').trim();
        var teile = roh.split('/');
        if (teile.length > 2) return null;
        var ip = ipZuZahl(teile[0]);
        if (!ip) return null;
        var p;
        if (teile.length === 2) {
            if (!/^\d{1,2}$/.test(teile[1])) return null;
            p = Number(teile[1]);
        } else {
            p = { einzeln: 32, klein: 24, gross: 16 }[umfang || 'einzeln'];
        }
        if (!(p >= 0 && p <= 32)) return null;
        var maske = ((BigInt(1) << BigInt(32)) - BigInt(1)) ^ ((BigInt(1) << BigInt(32 - p)) - BigInt(1));
        var netz = ip.n & maske;
        return { v: 4, netz: netz, praefix: p, text: zahlZuIp(netz) + '/' + p };
    }
    function enthaelt(netzText, ipText) {
        var n = netzNormieren(netzText), ip = ipZuZahl(ipText);
        if (!n || !ip) return false;
        return (ip.n >> BigInt(32 - n.praefix)) === (n.netz >> BigInt(32 - n.praefix));
    }
    function mmss(s) {
        s = Math.max(0, Math.floor(s || 0));
        return Math.floor(s / 60) + ':' + ('0' + (s % 60)).slice(-2);
    }
    // ── Oeffentlichen Schluessel lesen (nur Vorschau) ───────────────────────
    // Gibt {typ, daten, kommentar} oder {fehler: '<i18n-Kennung>'} zurueck.
    // Massgeblich prueft der Broker (ssh-keygen); hier geht es um die sofortige
    // Rueckmeldung und den Fingerabdruck zum Abgleich.
    var SCHL_TYPEN = ['ssh-ed25519', 'sk-ssh-ed25519@openssh.com', 'ecdsa-sha2-nistp256',
        'ecdsa-sha2-nistp384', 'ecdsa-sha2-nistp521', 'sk-ecdsa-sha2-nistp256@openssh.com', 'ssh-rsa'];
    function schluesselLesen(text) {
        var roh = String(text || '').trim();
        if (!roh) return null;
        if (roh.indexOf('PRIVATE KEY') >= 0) return { fehler: 'privat' };
        if (/[\r\n]/.test(roh)) return { fehler: 'mehrere' };
        var m = /^(\S+)\s+([A-Za-z0-9+/]+={0,3})(?:\s+(.*))?$/.exec(roh);
        if (!m || SCHL_TYPEN.indexOf(m[1]) < 0) return { fehler: 'format' };
        var blob;
        try { blob = atob(m[2]); } catch (e) { return { fehler: 'kaputt' }; }
        var laenge = blob.length >= 4
            ? ((blob.charCodeAt(0) << 24) | (blob.charCodeAt(1) << 16) | (blob.charCodeAt(2) << 8) | blob.charCodeAt(3)) : -1;
        if (laenge < 0 || blob.substr(4, laenge) !== m[1]) return { fehler: 'kaputt' };
        return { typ: m[1], daten: m[2], kommentar: (m[3] || '').trim(), blob: blob };
    }
    // OpenSSH-Fingerabdruck: SHA256 ueber die Schluesseldaten, base64 ohne '='
    function fingerabdruck(blob) {
        var c = window.crypto && window.crypto.subtle;
        if (!c) return Promise.resolve('');
        var bytes = new Uint8Array(blob.length);
        for (var i = 0; i < blob.length; i++) bytes[i] = blob.charCodeAt(i);
        return c.digest('SHA-256', bytes).then(function (h) {
            var s = '', a = new Uint8Array(h);
            for (var j = 0; j < a.length; j++) s += String.fromCharCode(a[j]);
            return 'SHA256:' + btoa(s).replace(/=+$/, '');
        }).catch(function () { return ''; });
    }

    var Fz = {
        _bound: false,
        _stand: null,
        _netze: [],          // Liste im Helfer (normierte Texte)
        _netzeGeaendert: false,
        _uhr: null,
        _fristBis: { haertung: 0, netze: 0, dienst: 0 },
        _dienstGeaendert: false,   // Eingabe der Dienst-Netze angefangen, noch nicht uebernommen
        _dienstNetze: [],          // Dienst-Netze im Helfer (normierte Texte, ohne die SSH-Netze)
        _dienstSperren: [],        // gesperrte Netze fuer 80/443 (normierte Texte)

        onShow: function () { this._bind(); this._gezeigt = true; this.laden(); },

        _bind: function () {
            if (this._bound) return;
            this._bound = true;
            var self = this;
            function an(id, fn) { var el = $(id); if (el) el.addEventListener('click', fn); }
            an('sec-ssh-refresh', function () { self.laden(); });
            an('sec-ssh-fehl-weg', function () { self.fehlZuruecksetzen(); });
            an('sec-dienst-warn-weg', function () { self.dienstWarnungZuruecksetzen(); });
            an('sec-ssh-h-test', function () { self.haertung('test'); });
            an('sec-ssh-h-ok', function () { self.haertung('bestaetigen'); });
            an('sec-ssh-h-weg', function () { self.haertung('verwerfen'); });
            an('sec-ssh-h-aus', function () { self.haertung('aus'); });
            an('sec-ssh-n-test', function () { self.netze('test'); });
            an('sec-ssh-n-ok', function () { self.netze('bestaetigen'); });
            an('sec-ssh-n-weg', function () { self.netze('verwerfen'); });
            // Dienstports 80/443 (seit 2026-12-10)
            an('sec-dienst-test', function () { self.dienst('test'); });
            an('sec-dienst-ok', function () { self.dienst('bestaetigen'); });
            an('sec-dienst-weg', function () { self.dienst('verwerfen'); });
            // Maus-Helfer wie bei SSH: Pills mit Muelleimer, Vorschlaege und fremde
            // Zugriffe zum Anklicken, Eingabezeile mit Umfang (Delegation, CSP H4)
            var dModus = $('sec-dienst-modus');
            if (dModus) dModus.addEventListener('change', function () {
                self._dienstGeaendert = true; self._dienstZeigen(self._stand || {});
            });
            an('sec-dienst-netz-add', function () { self.dienstEingabeHinzu(); });
            an('sec-dienst-netz-sperren', function () { self.dienstEingabeHinzu(true); });
            var dNeu = $('sec-dienst-netz-neu');
            if (dNeu) dNeu.addEventListener('keydown', function (e) {
                if (e.key === 'Enter') { e.preventDefault(); self.dienstEingabeHinzu(); }
            });
            var dListe = $('sec-dienst-netze-liste');
            if (dListe) dListe.addEventListener('click', function (e) {
                var k = e.target.closest && e.target.closest('[data-dienst-weg]');
                if (k) self.dienstWeg(k.getAttribute('data-dienst-weg'));
            });
            var sListe = $('sec-dienst-sperren-liste');
            if (sListe) sListe.addEventListener('click', function (e) {
                var k = e.target.closest && e.target.closest('[data-dienst-sperr-weg]');
                if (k) self.dienstSperreWeg(k.getAttribute('data-dienst-sperr-weg'));
            });
            ['sec-dienst-vorschlaege', 'sec-dienst-fremd'].forEach(function (id) {
                var box = $(id);
                if (box) box.addEventListener('click', function (e) {
                    var s = e.target.closest && e.target.closest('[data-dienst-sperren]');
                    if (s) { if (!s.disabled) self.dienstSperren(s.getAttribute('data-dienst-sperren')); return; }
                    var k = e.target.closest && e.target.closest('[data-dienst-dazu]');
                    if (k && !k.disabled) self.dienstHinzu(k.getAttribute('data-dienst-dazu'));
                });
            });
            // Maus-Helfer: Hinzufuegen per Knopf oder Enter, Entfernen und
            // Vorschlaege per Delegation (kein Inline-Handler, CSP H4)
            an('sec-ssh-netz-add', function () { self.netzEingabeHinzu(); });
            var neu = $('sec-ssh-netz-neu');
            if (neu) neu.addEventListener('keydown', function (e) {
                if (e.key === 'Enter') { e.preventDefault(); self.netzEingabeHinzu(); }
            });
            var liste = $('sec-ssh-netze-liste');
            if (liste) liste.addEventListener('click', function (e) {
                var k = e.target.closest && e.target.closest('[data-netz-weg]');
                if (k) self.netzWeg(k.getAttribute('data-netz-weg'));
            });
            var vs = $('sec-ssh-netze-vorschlaege');
            if (vs) vs.addEventListener('click', function (e) {
                var k = e.target.closest && e.target.closest('[data-netz-dazu]');
                if (k && !k.disabled) self.netzHinzu(k.getAttribute('data-netz-dazu'));
            });
            // Schluessel: Muelleimer je Schluessel (Delegation), Eingabe + Datei
            var konten = $('sec-ssh-konten');
            if (konten) konten.addEventListener('click', function (e) {
                var k = e.target.closest && e.target.closest('[data-schl-weg]');
                if (k) self.schluesselEntfernen(k.getAttribute('data-konto'), k.getAttribute('data-schl-weg'));
            });
            an('sec-ssh-schl-add', function () { self.schluesselHinzu(); });
            an('sec-ssh-schl-datei-btn', function () { var f = $('sec-ssh-schl-datei'); if (f) f.click(); });
            var datei = $('sec-ssh-schl-datei');
            if (datei) datei.addEventListener('change', function () {
                var f = datei.files && datei.files[0];
                if (!f) return;
                // Ein oeffentlicher Schluessel hat wenige KB; alles darueber ist etwas anderes
                if (f.size > 16384) { self._ergebnis('sec-ssh-schl-result', false, T('security.ssh_schl_zu_gross', 'Die Datei ist zu groß für einen öffentlichen Schlüssel.')); datei.value = ''; return; }
                var r = new FileReader();
                r.onload = function () {
                    var feld = $('sec-ssh-schl-text');
                    if (feld) feld.value = String(r.result || '').trim();
                    datei.value = '';
                    self.schluesselVorschau();
                };
                r.readAsText(f);
            });
            var text = $('sec-ssh-schl-text');
            if (text) text.addEventListener('input', function () { self.schluesselVorschau(); });
        },

        laden: function () {
            var self = this;
            var fehl = fetch('/api/system/ueberwachung', { headers: authHeaders() })
                .then(function (r) { return r.ok ? r.json().catch(function () { return null; }) : null; })
                .then(function (d) { self.fehlZeigen(d); self.dienstWarnZeigen(d); })
                .catch(function () { self.fehlZeigen(null); self.dienstWarnZeigen(null); });
            var stand = fetch('/api/broker/ssh/status', { headers: authHeaders() })
                .then(function (r) { return r.json().catch(function () { return null; }); })
                .then(function (d) { self.zeigen(d); })
                .catch(function () { self.zeigen(null); });
            return Promise.all([fehl, stand]);
        },

        // ── Fehlgeschlagene Anmeldungen (Serverueberwachung) ─────────────────
        _datum: function (sek) {
            if (!sek) return '';
            try {
                return new Date(sek * 1000).toLocaleString(({ en: 'en-GB', fr: 'fr-FR', nl: 'nl-NL' }[window._lang] || 'de-DE'),
                    { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
            } catch (e) { return ''; }
        },

        fehlZeigen: function (d) {
            var box = $('sec-ssh-fehl');
            var knopf = $('sec-ssh-fehl-weg');
            var quit = $('sec-ssh-fehl-quittung');
            if (!box) return;
            this._fehl = null;
            var befund = null;
            if (d && d.ok && Array.isArray(d.befunde)) {
                d.befunde.forEach(function (b) { if (b && b.art === 'ssh_fehl' && !befund) befund = b; });
            }
            var txt, art;
            if (!d || !d.ok) {
                txt = T('security.ssh_fehl_unbekannt', 'Zustand der Serverüberwachung nicht abrufbar.'); art = 'warn';
            } else if (d.eingerichtet === false) {
                txt = T('security.ssh_fehl_aus', 'Die Serverüberwachung ist auf diesem Server nicht eingerichtet.'); art = 'warn';
            } else if (befund) {
                var w = befund.werte || {};
                this._fehl = { anzahl: Number(w.anzahl) || 0 };
                // Adresse und Benutzer stammen aus dem sshd-Journal: Fremdtext, maskiert (esc unten)
                txt = T('security.ssh_fehl_n', '{n} fehlgeschlagene Anmeldungen in 24 Stunden, zuletzt {t} von {ip}')
                    .replace('{n}', String(Number(w.anzahl) || 0))
                    .replace('{t}', this._datum(Number(w.zuletzt) || 0))
                    .replace('{ip}', String(w.ip || '?'));
                if (w.user) txt += ' (' + String(w.user) + ')';
                art = 'warn';
            } else {
                txt = T('security.ssh_fehl_keine', 'Keine fehlgeschlagenen Anmeldungen in den letzten 24 Stunden.'); art = 'ok';
            }
            box.innerHTML = '<div class="sec-ssh-zeile sec-ssh-' + art + '"><span class="sec-ssh-v">'
                + esc(txt) + '</span></div>';
            if (knopf) knopf.style.display = befund ? '' : 'none';
            var q = d && d.quittiert && d.quittiert.ssh;
            if (quit) {
                quit.textContent = (q && q.zeit)
                    ? T('security.ssh_fehl_quittiert', 'Zuletzt zurückgesetzt am {t} von {wer} ({n} Fehlanmeldungen).')
                        .replace('{t}', this._datum(Number(q.zeit) || 0))
                        .replace('{wer}', String(q.wer || '?'))
                        .replace('{n}', String(Number(q.anzahl) || 0))
                    : '';
            }
        },

        fehlZuruecksetzen: function () {
            var n = (this._fehl && this._fehl.anzahl) || 0;
            if (!window.confirm(T('security.ssh_fehl_confirm',
                '{n} fehlgeschlagene SSH-Anmeldungen zurücksetzen? Die Warnung am Zahnrad verschwindet; neue Fehlversuche erscheinen sofort wieder.')
                .replace('{n}', String(n)))) return;
            var c = this._code();
            if (c === null) return;
            return this._senden('/api/broker/ssh/fehlversuche-zuruecksetzen', { nachweis: c },
                'sec-ssh-fehl-result', 'sec-ssh-fehl-weg', function () {
                    // Zahnrad-Badge sofort nachziehen statt bis zum naechsten Takt
                    try { if (window.JarvisSettingsBtn && window.JarvisSettingsBtn.aktualisiere) window.JarvisSettingsBtn.aktualisiere(); } catch (e) { /* Takt holt es nach */ }
                }, function (d) {
                    return T('security.ssh_fehl_ok', '{n} Fehlanmeldungen zurückgesetzt.')
                        .replace('{n}', String(Number(d.entfernt) || 0));
                });
        },

        // ── Zahnrad-Warnung zu 80/443 (Befunde dienst_fremd/dienst_gesperrt) ──
        dienstWarnZeigen: function (d) {
            var box = $('sec-dienst-zahnrad');
            var knopf = $('sec-dienst-warn-weg');
            var quit = $('sec-dienst-warn-quittung');
            if (!box) return;
            var self = this, befunde = [];
            if (d && d.ok && Array.isArray(d.befunde)) {
                befunde = d.befunde.filter(function (b) {
                    return b && (b.art === 'dienst_fremd' || b.art === 'dienst_gesperrt');
                });
            }
            this._dienstWarn = befunde.reduce(function (n, b) { return n + (Number((b.werte || {}).anzahl) || 0); }, 0);
            var zeilen;
            if (!d || !d.ok) {
                zeilen = [[T('security.ssh_fehl_unbekannt', 'Zustand der Serverüberwachung nicht abrufbar.'), 'warn']];
            } else if (d.eingerichtet === false) {
                zeilen = [[T('security.ssh_fehl_aus', 'Die Serverüberwachung ist auf diesem Server nicht eingerichtet.'), 'warn']];
            } else if (befunde.length) {
                zeilen = befunde.map(function (b) {
                    var w = b.werte || {};
                    // Netze stammen aus dem Kernel-Journal: Fremdtext, maskiert (esc unten)
                    var netze = (Array.isArray(w.netze) ? w.netze : []).join(', ');
                    var mehr = (Number(w.netze_gesamt) || 0) - (Array.isArray(w.netze) ? w.netze.length : 0);
                    if (mehr > 0) netze += ' +' + mehr;
                    return [(b.art === 'dienst_gesperrt'
                        ? T('security.dienst_warn_gesperrt_n', '{n} abgewiesene Zugriffe von außerhalb der Liste in 24 Stunden, zuletzt {t}: {netze}')
                        : T('security.dienst_warn_fremd_n', '{n} Zugriffe von außerhalb der Liste in 24 Stunden (zugelassen, mitgeschrieben), zuletzt {t}: {netze}'))
                        .replace('{n}', String(Number(w.anzahl) || 0))
                        .replace('{t}', self._datum(Number(w.zuletzt) || 0))
                        .replace('{netze}', netze || '?'), 'warn'];
                });
            } else {
                zeilen = [[T('security.dienst_warn_keine', 'Keine Warnung am Zahnrad zu Zugriffen auf die Weboberfläche.'), 'ok']];
            }
            box.innerHTML = zeilen.map(function (z) {
                return '<div class="sec-ssh-zeile sec-ssh-' + z[1] + '"><span class="sec-ssh-v">' + esc(z[0]) + '</span></div>';
            }).join('');
            if (knopf) knopf.style.display = befunde.length ? '' : 'none';
            // Juengste der beiden Quittungen
            var q = null;
            ['dienst_fremd', 'dienst_gesperrt'].forEach(function (k) {
                var x = d && d.quittiert && d.quittiert[k];
                if (x && x.zeit && (!q || Number(x.zeit) > Number(q.zeit))) q = x;
            });
            if (quit) {
                quit.textContent = q
                    ? T('security.dienst_warn_quittiert', 'Zuletzt zurückgesetzt am {t} von {wer}.')
                        .replace('{t}', this._datum(Number(q.zeit) || 0))
                        .replace('{wer}', String(q.wer || '?'))
                    : '';
            }
        },

        dienstWarnungZuruecksetzen: function () {
            var n = this._dienstWarn || 0;
            if (!window.confirm(T('security.dienst_warn_confirm',
                'Warnung zu {n} Zugriffen von außerhalb der Liste zurücksetzen? Sie verschwindet am Zahnrad; wer danach wieder zugreift, erscheint sofort neu. Das Zurücksetzen wird protokolliert.')
                .replace('{n}', String(n)))) return;
            return this._senden('/api/broker/dienst/warnung-zuruecksetzen', {},
                'sec-dienst-warn-result', 'sec-dienst-warn-weg', function () {
                    try { if (window.JarvisSettingsBtn && window.JarvisSettingsBtn.aktualisiere) window.JarvisSettingsBtn.aktualisiere(); } catch (e) { /* Takt holt es nach */ }
                }, function (d) {
                    return T('security.dienst_warn_ok', 'Warnung zurückgesetzt ({n} Zugriffe).')
                        .replace('{n}', String(Number(d.entfernt) || 0));
                });
        },

        // ── Anzeige ────────────────────────────────────────────────────────
        zeigen: function (d) {
            this._stand = d;
            var box = $('sec-ssh-status');
            if (!box) return;
            if (!d || !d.ok) {
                // Ein Broker ohne diese Ops sagt "unbekannte Operation" – der Grund
                // ist dann fast immer ein fehlender Neustart nach dem Update.
                box.innerHTML = '<div class="sec-ssh-zeile sec-ssh-warn">'
                    + esc(T('security.ssh_nicht_erreichbar',
                        'Zustand nicht abrufbar. Ist der Root-Broker aktuell? Nach einem Update: jarvis-broker.service neu starten.'))
                    + (d && d.error ? ' (' + esc(d.error) + ')' : '') + '</div>';
                this._knoepfe(null);
                this._badge(null);
                return;
            }
            var s = d.sshd || {};
            var kennwort = s.passwordauthentication === 'yes' || s.kbdinteractiveauthentication === 'yes';
            var rootTxt = {
                'no': T('security.ssh_root_no', 'nicht erlaubt'),
                'prohibit-password': T('security.ssh_root_key', 'nur per Schlüssel'),
                'without-password': T('security.ssh_root_key', 'nur per Schlüssel'),
                'yes': T('security.ssh_root_yes', 'auch per Kennwort')
            }[s.permitrootlogin] || (s.permitrootlogin || '?');
            var netzTxt = d.netze ? d.netze : T('security.ssh_netze_alle', 'aus allen Netzen');
            var zeilen = [
                [T('security.ssh_st_kennwort', 'Anmeldung per Kennwort'),
                    s.passwordauthentication ? (kennwort ? T('security.ssh_erlaubt', 'erlaubt') : T('security.ssh_aus', 'abgeschaltet')) : '?',
                    kennwort ? 'warn' : 'ok'],
                [T('security.ssh_st_root', 'Anmeldung als root'), rootTxt,
                    s.permitrootlogin === 'yes' ? 'warn' : 'ok'],
                [T('security.ssh_st_netze', 'SSH erreichbar'), netzTxt, d.netze ? 'ok' : 'warn'],
                [T('security.dienst_st', 'Weboberfläche erreichbar'),
                    !d.dienst_netze ? T('security.ssh_netze_alle', 'aus allen Netzen')
                        : (d.dienst_modus === 'sperren'
                            ? T('security.dienst_st_sperren', 'nur aus den freigegebenen Netzen')
                            : T('security.dienst_st_mitschreiben', 'aus allen Netzen – fremde Zugriffe werden mitgeschrieben')),
                    d.dienst_netze && d.dienst_modus === 'sperren' ? 'ok' : 'warn']
            ];
            box.innerHTML = zeilen.map(function (z) {
                return '<div class="sec-ssh-zeile sec-ssh-' + z[2] + '"><span class="sec-ssh-k">'
                    + esc(z[0]) + '</span><span class="sec-ssh-v">' + esc(z[1]) + '</span></div>';
            }).join('');

            this._konten(d);
            var root = d.root_modus === 'schluessel' ? 'schluessel' : 'nein';
            document.querySelectorAll('input[name="sec-ssh-root"]').forEach(function (r) {
                r.checked = (r.value === root);
            });
            // Eine angefangene, noch nicht uebernommene Liste nicht ueberschreiben
            if (!this._netzeGeaendert) {
                this._netze = String(d.netze || '').split(/\s+/).filter(Boolean);
            }
            this._netzeZeigen();
            if (!this._dienstGeaendert) {
                var dM = $('sec-dienst-modus');
                this._dienstNetze = String(d.dienst_netze || '').split(/\s+/).filter(Boolean);
                this._dienstSperren = String(d.dienst_sperren || '').split(/\s+/).filter(Boolean);
                if (dM) dM.value = d.dienst_modus === 'sperren' ? 'sperren' : 'mitschreiben';
            }
            this._dienstZeigen(d);
            this._knoepfe(d);
            this._badge(d, kennwort);
        },

        // ── Dienstports 80/443: Liste, fremde Zugriffe, Warnungen ──────────────
        _dienstListe: function () {
            return this._dienstNetze.slice();
        },

        dienstHinzu: function (text) {
            var n = netzNormieren(text);
            if (!n) return false;
            if (this._dienstNetze.indexOf(n.text) < 0) this._dienstNetze.push(n.text);
            this._dienstSperren = this._dienstSperren.filter(function (x) { return x !== n.text; });
            this._dienstGeaendert = true;
            this._dienstZeigen(this._stand || {});
            return true;
        },

        dienstWeg: function (text) {
            this._dienstNetze = this._dienstNetze.filter(function (x) { return x !== text; });
            this._dienstGeaendert = true;
            this._dienstZeigen(this._stand || {});
        },

        // Gesperrtes Netz: in jeder Wirkung zu. Steht es in der Freigabe, faellt
        // es dort heraus – beides zugleich waere ein Widerspruch.
        dienstSperren: function (text) {
            var n = netzNormieren(text);
            if (!n) return false;
            if (this._dienstSperren.indexOf(n.text) < 0) this._dienstSperren.push(n.text);
            this._dienstNetze = this._dienstNetze.filter(function (x) { return x !== n.text; });
            this._dienstGeaendert = true;
            this._dienstZeigen(this._stand || {});
            return true;
        },

        dienstSperreWeg: function (text) {
            this._dienstSperren = this._dienstSperren.filter(function (x) { return x !== text; });
            this._dienstGeaendert = true;
            this._dienstZeigen(this._stand || {});
        },

        // Liegt die Adresse/das Netz in einem gesperrten Netz?
        _dienstGesperrt: function (netzOderIp) {
            var ip = String(netzOderIp).split('/')[0];
            var n = netzNormieren(netzOderIp);
            return this._dienstSperren.some(function (x) {
                var xn = netzNormieren(x);
                return n && xn && n.praefix >= xn.praefix && enthaelt(x, ip);
            });
        },

        dienstEingabeHinzu: function (sperren) {
            var feld = $('sec-dienst-netz-neu'), umfang = ($('sec-dienst-netz-praefix') || {}).value;
            var fehler = $('sec-dienst-netz-fehler');
            var roh = (feld && feld.value || '').trim();
            var n = netzNormieren(roh, umfang);
            var meldung = '';
            if (!roh) meldung = '';
            else if (!n) meldung = T('security.ssh_netz_ungueltig', 'Keine gültige IPv4-Adresse: %s').replace('%s', roh);
            else if ((sperren ? this._dienstSperren : this._dienstNetze).indexOf(n.text) >= 0) meldung = T('security.ssh_netz_doppelt', 'Schon enthalten: %s').replace('%s', n.text);
            if (fehler) { fehler.textContent = meldung; fehler.style.display = meldung ? '' : 'none'; }
            if (!n || meldung) return;
            if (sperren) this.dienstSperren(n.text); else this.dienstHinzu(n.text);
            if (feld) feld.value = '';
        },

        // Liegt die Adresse in der eingegebenen Liste oder in den SSH-Netzen (die
        // gehoeren immer dazu)? ``nurEigene``: nur die eigene Liste – so sperren
        // die Vorschlagsknoepfe wie beim SSH-Helfer nur, was schon IN der Liste
        // steht (ECHT 2026-12-10: alle Vorschlaege lagen in den SSH-Netzen und
        // waren dadurch grau und nicht anklickbar).
        _dienstAbgedeckt: function (netzOderIp, d, nurEigene) {
            var ip = String(netzOderIp).split('/')[0];
            var n = netzNormieren(netzOderIp);
            if (nurEigene) d = null;
            var frei = this._dienstListe().concat(String((d && d.netze) || '').split(/\s+/).filter(Boolean));
            return frei.some(function (x) {
                var xn = netzNormieren(x);
                return n && xn && n.praefix >= xn.praefix && enthaelt(x, ip);
            });
        },

        _dienstZeigen: function (d) {
            var self = this;
            var versteckt = $('sec-dienst-netze');
            if (versteckt) versteckt.value = this._dienstNetze.join(' ');
            // Pills: eigene Eintraege mit Muelleimer; die SSH-Netze gelten nur mit einer
            // Liste mit (ohne Liste ist nichts begrenzt) und sind hier nicht entfernbar
            var sshNetze = String((d && d.netze) || '').split(/\s+/).filter(Boolean);
            var lbox = $('sec-dienst-netze-liste');
            if (lbox) {
                lbox.innerHTML = this._dienstNetze.length
                    ? this._dienstNetze.map(function (x) {
                        return '<span class="sec-ssh-chip"><code>' + esc(x) + '</code>'
                            + '<button type="button" class="sec-ssh-chip-weg" data-dienst-weg="' + esc(x) + '" title="'
                            + esc(T('security.ssh_entfernen', 'Entfernen')) + '" aria-label="'
                            + esc(T('security.ssh_entfernen', 'Entfernen')) + ' ' + esc(x) + '">'
                            + (window.JarvisIcons ? window.JarvisIcons.trash() : '') + '</button></span>';
                    }).concat(sshNetze.filter(function (x) { return self._dienstNetze.indexOf(x) < 0; }).map(function (x) {
                        return '<span class="sec-ssh-chip sec-ssh-chip-fest"><code>' + esc(x) + '</code>'
                            + '<span class="sec-ssh-chip-hinweis">' + esc(T('security.dienst_chip_ssh', 'über SSH freigegeben')) + '</span></span>';
                    })).join('')
                    : '<span class="sec-ssh-leer">' + esc(T('security.dienst_netze_leer', 'Keine Einschränkung – die Weboberfläche ist aus allen Netzen erreichbar.')) + '</span>';
            }
            // Gesperrte Netze: Pills mit Muelleimer
            var sbox = $('sec-dienst-sperren-liste');
            if (sbox) {
                sbox.innerHTML = this._dienstSperren.length
                    ? this._dienstSperren.map(function (x) {
                        return '<span class="sec-ssh-chip sec-dienst-chip-gesperrt"><code>' + esc(x) + '</code>'
                            + '<button type="button" class="sec-ssh-chip-weg" data-dienst-sperr-weg="' + esc(x) + '" title="'
                            + esc(T('security.ssh_entfernen', 'Entfernen')) + '" aria-label="'
                            + esc(T('security.ssh_entfernen', 'Entfernen')) + ' ' + esc(x) + '">'
                            + (window.JarvisIcons ? window.JarvisIcons.trash() : '') + '</button></span>';
                    }).join('')
                    : '<span class="sec-ssh-leer">' + esc(T('security.dienst_sperren_leer', 'Kein Netz gesperrt.')) + '</span>';
            }
            // Vorschlaege wie beim SSH-Helfer, aber als NETZE: die Weboberflaeche
            // benutzen alle Mitarbeiter, Einzeladressen waeren als Freigabe nutzlos.
            // Eigene Adresse, Netze mit Anmeldungen (je /24), SSH-Netze, Tailscale,
            // Netze des Servers – nur IPv4.
            var vs = (d && d.vorschlaege) || {}, items = [], gesehen = {};
            function dazu(netz, hinweis, istSsh) {
                var n = netzNormieren(netz);
                if (!n) return;
                if (gesehen[n.text] !== undefined) {
                    var alt = items[gesehen[n.text]];
                    alt.hinweise.push(hinweis); alt.ssh = alt.ssh || !!istSsh; return;
                }
                gesehen[n.text] = items.length;
                items.push({ netz: n.text, hinweise: [hinweis], ssh: !!istSsh });
            }
            if (d && d.deine_adresse && ipZuZahl(d.deine_adresse)) {
                dazu(d.deine_adresse, T('security.ssh_vs_deine', 'deine aktuelle Adresse (Weboberfläche)'));
            }
            var webNetze = ((d && d.web_anmeldungen) || []).filter(function (a) { return netzNormieren(a.netz); });
            webNetze.forEach(function (a) {
                var tag = '';
                try { tag = new Date(a.zuletzt * 1000).toLocaleDateString(({ en: 'en-GB', fr: 'fr-FR', nl: 'nl-NL' }[window._lang] || 'de-DE')); } catch (e) { tag = ''; }
                var konten = (a.konten || []).join(', ');
                var mehr = (a.konten_zahl || 0) - (a.konten || []).length;
                if (mehr > 0) konten += ' +' + mehr;
                var adr = a.adressen === 1 ? T('security.dienst_adr_1', '1 Adresse')
                    : T('security.dienst_adr_n', '%a Adressen').replace('%a', a.adressen);
                dazu(a.netz, T('security.dienst_vs_web', '%n× aus %a an der Weboberfläche angemeldet (%k), zuletzt %d')
                    .replace('%n', a.anzahl).replace('%a', adr).replace('%k', konten).replace('%d', tag));
            });
            sshNetze.forEach(function (x) { dazu(x, T('security.dienst_vs_ssh', 'SSH-Netz'), true); });
            if (vs.tailscale) dazu('100.64.0.0/10', T('security.ssh_vs_tailscale', 'Tailscale-Netz'));
            (vs.lokal || []).forEach(function (l) {
                dazu(l.netz, T('security.ssh_vs_lokal', 'Netz des Servers (%s)').replace('%s', l.schnittstelle || ''));
            });
            // Netze in den SSH-Netzen sind mit einer eigenen Liste schon frei (die
            // SSH-Netze gelten dann auch fuer 80/443) – grau wie "enthalten". Ohne
            // Liste gilt keine Begrenzung, dann bleiben sie anklickbar (ECHT
            // 2026-12-10: ohne Liste war sonst fast alles grau). Die SSH-Netze selbst
            // bleiben anklickbar: so stehen sie unabhaengig von SSH in der Liste.
            var mitListe = this._dienstListe().length > 0;
            var vbox = $('sec-dienst-vorschlaege');
            if (vbox) {
                vbox.innerHTML = items.length ? items.map(function (it) {
                    var drin = self._dienstAbgedeckt(it.netz, d, true);
                    var inSsh = !drin && !it.ssh && self._dienstAbgedeckt(it.netz, d);
                    var grau = drin || (inSsh && mitListe);
                    return '<button type="button" class="sec-ssh-vorschlag" data-dienst-dazu="' + esc(it.netz) + '"'
                        + (grau ? ' disabled' : '') + '><span class="sec-ssh-vs-netz">' + (grau ? '' : '+ ') + esc(it.netz) + '</span>'
                        + '<span class="sec-ssh-vs-hinweis">' + esc(it.hinweise.join(' · '))
                        + (drin ? ' · ' + esc(T('security.ssh_enthalten', 'enthalten')) : '')
                        + (inSsh ? ' · ' + esc(mitListe ? T('security.dienst_chip_ssh', 'über SSH freigegeben')
                            : T('security.dienst_in_ssh', 'liegt in den SSH-Netzen')) : '') + '</span></button>';
                }).join('') : '<span class="sec-ssh-leer">' + esc(T('security.ssh_keine_vorschlaege', 'Keine Vorschläge verfügbar.')) + '</span>';
            }
            var box = $('sec-dienst-fremd');
            var fremd = ((d && d.dienst_fremd) || []).filter(function (f) { return netzNormieren(f.netz); });
            var modus = (($('sec-dienst-modus') || {}).value) || 'mitschreiben';
            if (box) {
                if (fremd.length) {
                    // Je Netz zwei Wege: freigeben (+) oder sperren
                    box.innerHTML = fremd.map(function (f) {
                        var gesperrt = self._dienstGesperrt(f.netz);
                        var drin = !gesperrt && self._dienstAbgedeckt(f.netz, d, true);
                        var aus = drin || gesperrt;
                        var tag = '';
                        try { tag = new Date(f.zuletzt * 1000).toLocaleString(({ en: 'en-GB', fr: 'fr-FR', nl: 'nl-NL' }[window._lang] || 'de-DE')); } catch (e) { tag = ''; }
                        return '<span class="sec-dienst-fremd-zeile">'
                            + '<button type="button" class="sec-ssh-vorschlag" data-dienst-dazu="' + esc(f.netz) + '"'
                            + (aus ? ' disabled' : '') + '><span class="sec-ssh-vs-netz">' + (aus ? '' : '+ ') + esc(f.netz) + '</span>'
                            + '<span class="sec-ssh-vs-hinweis">'
                            + esc(T('security.dienst_fremd_zeile', '%n Zugriffe, zuletzt %d').replace('%n', f.anzahl).replace('%d', tag))
                            + (drin ? ' · ' + esc(T('security.ssh_enthalten', 'enthalten')) : '')
                            + (gesperrt ? ' · ' + esc(T('security.dienst_gesperrt_marke', 'gesperrt')) : '') + '</span></button>'
                            + (aus ? '' : '<button type="button" class="sec-btn sec-dienst-sperren-knopf" data-dienst-sperren="' + esc(f.netz) + '"'
                                + ' title="' + esc(T('security.dienst_sperren_title', 'Dieses Netz für die Weboberfläche sperren')) + '">'
                                + esc(T('security.dienst_sperren_knopf', 'Sperren')) + '</button>')
                            + '</span>';
                    }).join('');
                } else {
                    var leer = !(d && d.dienst_netze)
                        ? T('security.dienst_fremd_ohne', 'Noch keine Liste übernommen – solange wird nichts mitgeschrieben.')
                        : (d.dienst_modus === 'sperren'
                            ? T('security.dienst_fremd_gesperrt', 'Beim Sperren wird nicht mitgeschrieben – abgewiesene Zugriffe erscheinen in der Serverüberwachung (Zahnrad) als verworfene Verbindungen.')
                            : T('security.dienst_fremd_keine', 'In den letzten 7 Tagen kein Zugriff von außerhalb der Liste.'));
                    box.innerHTML = '<span class="sec-ssh-leer">' + esc(leer) + '</span>';
                }
            }
            // Warnungen vor dem Sperren
            var warn = [];
            if (d && d.deine_adresse && ipZuZahl(d.deine_adresse) && this._dienstGesperrt(d.deine_adresse)) {
                warn.push(T('security.dienst_warn_deine_gesperrt',
                    'Deine aktuelle Adresse %s liegt in einem gesperrten Netz – du wärst danach selbst ausgesperrt. Der Server lehnt das ab.')
                    .replace('%s', d.deine_adresse));
            }
            if (modus === 'sperren' && this._dienstListe().length) {
                if (d && d.deine_adresse && ipZuZahl(d.deine_adresse) && !this._dienstAbgedeckt(d.deine_adresse, d)) {
                    warn.push(T('security.dienst_warn_deine',
                        'Deine aktuelle Adresse %s ist nicht enthalten – du wärst nach dem Sperren selbst ausgesperrt. Der Server lehnt das ab.')
                        .replace('%s', d.deine_adresse));
                }
                var offen = fremd.filter(function (f) { return !self._dienstAbgedeckt(f.netz, d); });
                if (offen.length) {
                    warn.push(T('security.dienst_warn_fremd',
                        'Aus %n Netzen außerhalb der Liste wurde in den letzten 7 Tagen zugegriffen. Nach dem Sperren kommen sie nicht mehr herein.')
                        .replace('%n', offen.length));
                }
            }
            if (this._dienstListe().length) {
                var webFehlen = webNetze.filter(function (a) { return !self._dienstAbgedeckt(a.netz, d); })
                    .map(function (a) { return a.netz; });
                if (webFehlen.length) {
                    warn.push(T('security.dienst_warn_web',
                        'Nicht enthalten sind Netze, aus denen sich in den letzten 7 Tagen jemand an der Weboberfläche angemeldet hat: %s')
                        .replace('%s', webFehlen.join(', ')));
                }
            }
            var dGespeichert = String((d && d.dienst_netze) || '').split(/\s+/).filter(Boolean).join(' ');
            var mGespeichert = d && d.dienst_modus === 'sperren' ? 'sperren' : 'mitschreiben';
            var sGespeichert = String((d && d.dienst_sperren) || '').split(/\s+/).filter(Boolean).join(' ');
            if (this._dienstNetze.join(' ') !== dGespeichert || (this._dienstNetze.length && modus !== mGespeichert)
                || this._dienstSperren.join(' ') !== sGespeichert)
                warn.push(T('security.ssh_ungespeichert', 'Noch nicht übernommen – zum Ausprobieren „Übernehmen (Test, 5 Min.)“ klicken.'));
            var wbox = $('sec-dienst-warnung');
            if (wbox) {
                wbox.innerHTML = warn.map(function (t) { return '<div>' + esc(t) + '</div>'; }).join('');
                wbox.style.display = warn.length ? '' : 'none';
            }
        },

        _konten: function (d) {
            var box = $('sec-ssh-konten');
            if (!box) return;
            var konten = d.konten || [];
            var html;
            if (!konten.length) {
                html = '<div class="sec-ssh-zeile sec-ssh-warn">'
                    + esc(T('security.ssh_keine_konten', 'Kein Konto gefunden, das Administrator werden kann.')) + '</div>';
            } else {
                html = konten.map(function (k) {
                    // root heisst schon so – die Art nur bei sudo-Konten dazuschreiben
                    var art = k.art === 'root' ? '' : ' · ' + esc(T('security.ssh_art_admin', 'Administrator (sudo)'));
                    var keys = (k.schluessel || []).map(function (s) {
                        var weg = T('security.ssh_schl_weg', 'Schlüssel entfernen');
                        return '<div class="sec-ssh-key"><span class="sec-ssh-key-text"><code>' + esc(s.fingerabdruck) + '</code> '
                            + esc(s.typ) + (s.kommentar && s.kommentar !== 'no comment' ? ' · ' + esc(s.kommentar) : '') + '</span>'
                            + '<button type="button" class="sec-ssh-chip-weg" data-konto="' + esc(k.name) + '" data-schl-weg="'
                            + esc(s.fingerabdruck) + '" title="' + esc(weg) + '" aria-label="' + esc(weg) + ' ' + esc(s.fingerabdruck) + '">'
                            + (window.JarvisIcons ? window.JarvisIcons.trash() : '') + '</button></div>';
                    }).join('');
                    if (!keys) keys = '<div class="sec-ssh-key sec-ssh-leer">'
                        + esc(T('security.ssh_kein_schluessel', 'kein Schlüssel hinterlegt')) + '</div>';
                    var zaehlt = k.zaehlt
                        ? '<span class="sec-ssh-marke ok">' + esc(T('security.ssh_zaehlt', 'kommt nach der Umstellung herein')) + '</span>'
                        : '<span class="sec-ssh-marke">' + esc(k.art === 'root' && k.anzahl > 0
                            ? T('security.ssh_zaehlt_root', 'nur wenn root per Schlüssel erlaubt ist')
                            : T('security.ssh_zaehlt_nicht', 'kommt nach der Umstellung nicht herein')) + '</span>';
                    return '<div class="sec-ssh-konto"><div><b>' + esc(k.name) + '</b>' + art
                        + ' ' + zaehlt + '</div>' + keys + '</div>';
                }).join('');
            }
            box.innerHTML = html;
            // Kontowahl fuers Hinterlegen; eine getroffene Wahl bleibt beim Neuladen
            var wahl = $('sec-ssh-schl-konto');
            if (wahl) {
                var vorher = wahl.value;
                wahl.innerHTML = konten.map(function (k) {
                    return '<option value="' + esc(k.name) + '">' + esc(k.name) + '</option>';
                }).join('');
                var namen = konten.map(function (k) { return k.name; });
                var nichtRoot = namen.filter(function (n) { return n !== 'root'; });
                wahl.value = namen.indexOf(vorher) >= 0 ? vorher : (nichtRoot[0] || namen[0] || '');
                wahl.disabled = !konten.length;
            }
            var add = $('sec-ssh-schl-add');
            if (add) add.disabled = !konten.length;
            // Anleitung von selbst aufklappen, solange niemand mit Schluessel hereinkaeme
            var zm = d.zugang_moeglich || {};
            var anl = $('sec-ssh-anleitung');
            if (anl && !zm.nein && !zm.schluessel) anl.open = true;
        },

        // ── Maus-Helfer "Erlaubte Netze" ────────────────────────────────────
        netzHinzu: function (text) {
            var n = netzNormieren(text);
            if (!n) return false;
            if (this._netze.indexOf(n.text) < 0) this._netze.push(n.text);
            this._netzeGeaendert = true;
            this._netzeZeigen();
            return true;
        },

        netzWeg: function (text) {
            this._netze = this._netze.filter(function (x) { return x !== text; });
            this._netzeGeaendert = true;
            this._netzeZeigen();
        },

        netzEingabeHinzu: function () {
            var feld = $('sec-ssh-netz-neu'), umfang = ($('sec-ssh-netz-praefix') || {}).value;
            var fehler = $('sec-ssh-netz-fehler');
            var roh = (feld && feld.value || '').trim();
            var n = netzNormieren(roh, umfang);
            var meldung = '';
            if (!roh) meldung = '';
            else if (!n) meldung = T('security.ssh_netz_ungueltig', 'Keine gültige IPv4-Adresse: %s').replace('%s', roh);
            else if (this._netze.indexOf(n.text) >= 0) meldung = T('security.ssh_netz_doppelt', 'Schon enthalten: %s').replace('%s', n.text);
            if (fehler) { fehler.textContent = meldung; fehler.style.display = meldung ? '' : 'none'; }
            if (!n || meldung) return;
            this.netzHinzu(n.text);
            if (feld) feld.value = '';
        },

        _abgedeckt: function (netzOderIp) {
            var self = this;
            var n = netzNormieren(netzOderIp);
            return this._netze.some(function (x) {
                if (n && x === n.text) return true;
                var ip = String(netzOderIp).split('/')[0];
                var xn = netzNormieren(x);
                return n && xn && n.praefix >= xn.praefix && enthaelt(x, ip);
            });
        },

        _netzeZeigen: function () {
            var self = this, d = this._stand || {};
            var versteckt = $('sec-ssh-netze');
            if (versteckt) versteckt.value = this._netze.join(' ');
            var box = $('sec-ssh-netze-liste');
            if (box) {
                box.innerHTML = this._netze.length
                    ? this._netze.map(function (x) {
                        return '<span class="sec-ssh-chip"><code>' + esc(x) + '</code>'
                            + '<button type="button" class="sec-ssh-chip-weg" data-netz-weg="' + esc(x) + '" title="'
                            + esc(T('security.ssh_entfernen', 'Entfernen')) + '" aria-label="'
                            + esc(T('security.ssh_entfernen', 'Entfernen')) + ' ' + esc(x) + '">'
                            + (window.JarvisIcons ? window.JarvisIcons.trash() : '') + '</button></span>';
                    }).join('')
                    : '<span class="sec-ssh-leer">' + esc(T('security.ssh_netze_leer', 'Keine Einschränkung – SSH ist aus allen Netzen erreichbar.')) + '</span>';
            }
            // Vorschlaege: eigene Adresse, bisherige SSH-Anmeldungen, Tailscale, Netze des Servers
            var vs = d.vorschlaege || {}, items = [], gesehen = {};
            function dazu(netz, label, hinweis) {
                var n = netzNormieren(netz);
                if (!n) return;
                if (gesehen[n.text] !== undefined) { items[gesehen[n.text]].hinweise.push(hinweis); return; }
                gesehen[n.text] = items.length;
                items.push({ netz: n.text, label: label, hinweise: [hinweis] });
            }
            if (d.deine_adresse && ipZuZahl(d.deine_adresse)) {
                dazu(d.deine_adresse, d.deine_adresse, T('security.ssh_vs_deine', 'deine aktuelle Adresse (Weboberfläche)'));
            }
            (vs.anmeldungen || []).forEach(function (a) {
                var tag = '';
                try { tag = new Date(a.zuletzt).toLocaleDateString(({ en: 'en-GB', fr: 'fr-FR', nl: 'nl-NL' }[window._lang] || 'de-DE')); } catch (e) { tag = ''; }
                dazu(a.ip, a.ip, T('security.ssh_vs_anm', '%n× per SSH angemeldet (%k), zuletzt %d')
                    .replace('%n', a.anzahl).replace('%k', (a.konten || []).join(', ')).replace('%d', tag));
            });
            if (vs.tailscale) dazu('100.64.0.0/10', '100.64.0.0/10', T('security.ssh_vs_tailscale', 'Tailscale-Netz'));
            (vs.lokal || []).forEach(function (l) {
                dazu(l.netz, l.netz, T('security.ssh_vs_lokal', 'Netz des Servers (%s)').replace('%s', l.schnittstelle || ''));
            });
            var vbox = $('sec-ssh-netze-vorschlaege');
            if (vbox) {
                vbox.innerHTML = items.length ? items.map(function (it) {
                    var drin = self._abgedeckt(it.netz);
                    return '<button type="button" class="sec-ssh-vorschlag" data-netz-dazu="' + esc(it.netz) + '"'
                        + (drin ? ' disabled' : '') + '><span class="sec-ssh-vs-netz">' + (drin ? '' : '+ ') + esc(it.label) + '</span>'
                        + '<span class="sec-ssh-vs-hinweis">' + esc(it.hinweise.join(' · '))
                        + (drin ? ' · ' + esc(T('security.ssh_enthalten', 'enthalten')) : '') + '</span></button>';
                }).join('') : '<span class="sec-ssh-leer">' + esc(T('security.ssh_keine_vorschlaege', 'Keine Vorschläge verfügbar.')) + '</span>';
            }
            // Warnungen: wer sich bisher angemeldet hat, waere ausgesperrt?
            var warn = [];
            if (this._netze.length) {
                if (d.deine_adresse && ipZuZahl(d.deine_adresse) && !this._abgedeckt(d.deine_adresse)) {
                    warn.push(T('security.ssh_warn_deine',
                        'Deine aktuelle Adresse %s ist nicht enthalten. Meldest du dich von hier aus per SSH an, wäre das nach dem Übernehmen gesperrt.')
                        .replace('%s', d.deine_adresse));
                }
                // Die eigene Adresse nennt schon die Zeile darueber
                var fehlen = (vs.anmeldungen || []).filter(function (a) {
                    return a.ip !== d.deine_adresse && !self._abgedeckt(a.ip); })
                    .map(function (a) { return a.ip; });
                if (fehlen.length) {
                    warn.push(T('security.ssh_warn_anm',
                        'Nicht enthalten sind Adressen, von denen sich in den letzten 30 Tagen jemand per SSH angemeldet hat: %s')
                        .replace('%s', fehlen.join(', ')));
                }
            }
            var geaendert = this._netze.join(' ') !== String(d.netze || '').split(/\s+/).filter(Boolean).join(' ');
            if (geaendert) warn.push(T('security.ssh_ungespeichert', 'Noch nicht übernommen – zum Ausprobieren „Übernehmen (Test, 5 Min.)“ klicken.'));
            var wbox = $('sec-ssh-netze-warnung');
            if (wbox) {
                wbox.innerHTML = warn.map(function (t) { return '<div>' + esc(t) + '</div>'; }).join('');
                wbox.style.display = warn.length ? '' : 'none';
            }
        },

        _sichtbar: function (id, an) { var el = $(id); if (el) el.style.display = an ? '' : 'none'; },

        _knoepfe: function (d) {
            var t = (d && d.test) || {};
            var th = t.haertung || {}, tn = t.netze || {};
            var aktiv = !!(d && d.haertung === 'an');
            this._sichtbar('sec-ssh-h-test', d && !th.laeuft && !aktiv);
            this._sichtbar('sec-ssh-h-ok', d && th.laeuft);
            this._sichtbar('sec-ssh-h-weg', d && th.laeuft);
            this._sichtbar('sec-ssh-h-aus', d && aktiv && !th.laeuft);
            var wahl = $('sec-ssh-haertung-wahl');
            if (wahl) wahl.querySelectorAll('input').forEach(function (i) { i.disabled = !!(aktiv || th.laeuft); });
            this._sichtbar('sec-ssh-n-test', d && !tn.laeuft);
            this._sichtbar('sec-ssh-n-ok', d && tn.laeuft);
            this._sichtbar('sec-ssh-n-weg', d && tn.laeuft);
            var nTest = $('sec-ssh-n-test');
            if (nTest) nTest.disabled = !!(d && !d.firewall_eingerichtet);
            var nRes = $('sec-ssh-n-result');
            if (d && !d.firewall_eingerichtet) {
                this._ergebnis('sec-ssh-n-result', false, T('security.ssh_fw_fehlt',
                    'Der Paketfilter ist auf diesem Server noch nicht eingerichtet. Die Ersteinrichtung geschieht an der Konsole (deploy/security/firewall.sh --test, danach --anwenden).'));
                if (nRes) nRes.setAttribute('data-fw', '1');
            } else if (nRes && nRes.getAttribute('data-fw') === '1') {
                nRes.removeAttribute('data-fw');
                nRes.style.display = 'none';
            }
            var td = t.dienst || {};
            this._sichtbar('sec-dienst-test', d && !td.laeuft);
            this._sichtbar('sec-dienst-ok', d && td.laeuft);
            this._sichtbar('sec-dienst-weg', d && td.laeuft);
            var dTest = $('sec-dienst-test');
            if (dTest) dTest.disabled = !!(d && !d.firewall_eingerichtet);
            var jetzt = Date.now();
            this._fristBis.haertung = th.laeuft && th.rest_s != null ? jetzt + th.rest_s * 1000 : 0;
            this._fristBis.netze = tn.laeuft && tn.rest_s != null ? jetzt + tn.rest_s * 1000 : 0;
            this._fristBis.dienst = td.laeuft && td.rest_s != null ? jetzt + td.rest_s * 1000 : 0;
            this._uhrStellen();
        },

        _badge: function (d, kennwort) {
            var b = $('sec-ssh-badge');
            if (!b) return;
            if (!d) { b.style.display = 'none'; return; }
            var t = d.test || {};
            var txt, art;
            if ((t.haertung || {}).laeuft || (t.netze || {}).laeuft || (t.dienst || {}).laeuft) {
                txt = T('security.ssh_badge_test', 'Test läuft – bestätigen'); art = 'warn';
            } else if (kennwort) {
                txt = T('security.ssh_badge_kennwort', 'Kennwort erlaubt'); art = 'warn';
            } else {
                txt = T('security.ssh_badge_ok', 'nur Schlüssel'); art = 'ok';
            }
            b.textContent = txt;
            b.className = 'sec-ssh-badge ' + art;
            b.style.display = '';
        },

        // Restfrist sichtbar herunterzaehlen; bei Ablauf den Zustand neu holen
        // (der Server hat dann zurueckgestellt).
        _uhrStellen: function () {
            var self = this;
            if (this._uhr) { clearInterval(this._uhr); this._uhr = null; }
            function tick() {
                var jetzt = Date.now(), neuLaden = false;
                [['haertung', 'sec-ssh-h-frist'], ['netze', 'sec-ssh-n-frist'], ['dienst', 'sec-dienst-frist']].forEach(function (p) {
                    var el = $(p[1]);
                    var bis = self._fristBis[p[0]];
                    if (!el) return;
                    if (!bis) { el.textContent = ''; return; }
                    var rest = (bis - jetzt) / 1000;
                    if (rest <= 0) { el.textContent = ''; self._fristBis[p[0]] = 0; neuLaden = true; return; }
                    el.textContent = T('security.ssh_frist', 'Rücknahme in %s, wenn nicht bestätigt').replace('%s', mmss(rest));
                });
                if (neuLaden) setTimeout(function () { self.laden(); }, 3000);
                if (!self._fristBis.haertung && !self._fristBis.netze && !self._fristBis.dienst && self._uhr) {
                    clearInterval(self._uhr); self._uhr = null;
                }
            }
            tick();
            if (this._fristBis.haertung || this._fristBis.netze || this._fristBis.dienst) this._uhr = setInterval(tick, 1000);
        },

        // Ergebnis AM Knopf. Fehler bleiben stehen (man muss sie lesen/kopieren
        // koennen), Erfolge auch – sie werden vom naechsten Ergebnis ersetzt.
        _ergebnis: function (id, ok, text) {
            var el = $(id);
            if (!el) return;
            el.removeAttribute('data-fw');
            el.className = 'sec-ssh-result ' + (ok ? 'ok' : 'fehler');
            el.textContent = text || '';
            el.style.display = text ? '' : 'none';
        },

        // ── Freigabe-Code (wie Root-Freigaben; der BROKER prueft ihn) ──────────
        _code: function () {
            var c = window.prompt(T('security.broker_code_prompt',
                'Freigabe-Code (6 Ziffern aus der Authenticator-App für Root-Freigaben dieses Servers):'), '');
            if (c === null) return null;
            return String(c).replace(/\D/g, '');
        },

        _codeText: function (grund) {
            return {
                'nicht_eingerichtet': T('security.broker_code_setup',
                    'Auf diesem Server ist noch kein Freigabe-Code eingerichtet. Als root: jarvis-broker-admin totp-einrichten – oder die Freigabe dort direkt erteilen: jarvis-broker-admin erlauben <Eintrag>'),
                'nachweis_fehlt': T('security.broker_code_missing', 'Bitte den 6-stelligen Freigabe-Code eingeben.'),
                'nachweis_falsch': T('security.broker_code_wrong', 'Der Freigabe-Code ist falsch oder abgelaufen.'),
                'nachweis_verbraucht': T('security.broker_code_used', 'Dieser Freigabe-Code wurde schon verwendet – bitte den nächsten abwarten.')
            }[grund] || '';
        },

        // ``erfolgText(d)``: eigener Satz in der Oberflaechensprache statt der
        // (deutschen) Meldung des Brokers.
        _senden: function (url, body, ergebnisId, knopfId, beiErfolg, erfolgText) {
            var self = this;
            var knopf = $(knopfId);
            if (knopf) knopf.disabled = true;
            self._ergebnis(ergebnisId, true, T('security.ssh_laeuft', 'Wird ausgeführt …'));
            return fetch(url, {
                method: 'POST', headers: authHeaders({ 'Content-Type': 'application/json' }),
                body: JSON.stringify(body)
            }).then(function (r) { return r.json().catch(function () { return {}; }); })
              .then(function (d) {
                  var text;
                  if (d && d.grund) text = self._codeText(d.grund) || d.error;
                  else if (d && d.ok) text = (erfolgText && erfolgText(d)) || d.meldung || T('security.ssh_erledigt', 'Erledigt.');
                  else text = (d && (d.meldung || d.error)) || T('security.ssh_fehler', 'Fehlgeschlagen.');
                  if (d && d.ok && beiErfolg) beiErfolg();
                  self._ergebnis(ergebnisId, !!(d && d.ok), text);
              })
              .catch(function (e) { self._ergebnis(ergebnisId, false, String(e)); })
              .then(function () { if (knopf) knopf.disabled = false; return self.laden(); });
        },

        // ── Schluessel hinterlegen / entfernen ───────────────────────────────
        // Vorschau unter dem Feld: Typ + Fingerabdruck oder der Grund, warum es
        // kein oeffentlicher Schluessel ist. Gibt das Promise der Rechnung zurueck.
        schluesselVorschau: function () {
            var self = this;
            var box = $('sec-ssh-schl-vorschau');
            var k = schluesselLesen(($('sec-ssh-schl-text') || {}).value);
            this._schlFp = '';
            function zeige(text, warn) {
                if (!box) return;
                box.textContent = text || '';
                box.className = warn ? 'sec-ssh-hinweis' : 'kb-hint';
                box.style.display = text ? '' : 'none';
            }
            if (!k) { zeige(''); return Promise.resolve(); }
            if (k.fehler) {
                zeige({
                    privat: T('security.ssh_schl_privat', 'Das ist ein PRIVATER Schlüssel – er bleibt auf deinem Rechner. Hier gehört nur der Inhalt der Datei mit der Endung .pub hinein.'),
                    mehrere: T('security.ssh_schl_mehrere', 'Bitte genau einen Schlüssel (eine Zeile) einfügen.'),
                    format: T('security.ssh_schl_format', 'Kein unterstützter öffentlicher Schlüssel. Erwartet wird eine Zeile wie „ssh-ed25519 AAAA… name@rechner“.'),
                    kaputt: T('security.ssh_schl_kaputt', 'Der Schlüssel ist unvollständig oder beschädigt.')
                }[k.fehler], true);
                return Promise.resolve();
            }
            return fingerabdruck(k.blob).then(function (fp) {
                self._schlFp = fp;
                zeige(T('security.ssh_schl_vorschau', 'Fingerabdruck: %f (%t) – vergleiche ihn mit ssh-keygen -lf auf deinem Rechner.')
                    .replace('%f', fp || '?').replace('%t', k.typ));
            });
        },

        schluesselHinzu: function () {
            var self = this;
            var konto = ($('sec-ssh-schl-konto') || {}).value || '';
            var text = (($('sec-ssh-schl-text') || {}).value || '').trim();
            var k = schluesselLesen(text);
            if (!konto) return;
            if (!k || k.fehler) {
                if (!k) self._ergebnis('sec-ssh-schl-result', false, T('security.ssh_schl_leer', 'Bitte zuerst einen öffentlichen Schlüssel einfügen oder eine .pub-Datei wählen.'));
                return this.schluesselVorschau();
            }
            return this.schluesselVorschau().then(function () {
                if (!window.confirm(T('security.ssh_schl_confirm',
                    'Wer den zugehörigen privaten Schlüssel besitzt, kann sich danach per SSH als %k anmelden und Administrator werden.\n\nFingerabdruck: %f\n\nNur hinterlegen, wenn es dein eigener Schlüssel ist. Fortfahren?')
                    .replace('%k', konto).replace('%f', self._schlFp || '?'))) return;
                var c = self._code();
                if (c === null) return;
                return self._senden('/api/broker/ssh/schluessel',
                    { aktion: 'hinzufuegen', konto: konto, schluessel: text, nachweis: c },
                    'sec-ssh-schl-result', 'sec-ssh-schl-add', function () {
                        var feld = $('sec-ssh-schl-text');
                        if (feld) feld.value = '';
                        self.schluesselVorschau();
                    });
            });
        },

        schluesselEntfernen: function (konto, fp) {
            if (!konto || !fp) return;
            if (!window.confirm(T('security.ssh_schl_weg_confirm',
                'Schlüssel %f von %k entfernen? Wer sich damit anmeldet, kommt danach nicht mehr per SSH herein.')
                .replace('%f', fp).replace('%k', konto))) return;
            var c = this._code();
            if (c === null) return;
            return this._senden('/api/broker/ssh/schluessel',
                { aktion: 'entfernen', konto: konto, fingerabdruck: fp, nachweis: c },
                'sec-ssh-konten-result', null);
        },

        haertung: function (aktion) {
            var body = { aktion: aktion };
            if (aktion === 'test') {
                var w = document.querySelector('input[name="sec-ssh-root"]:checked');
                body.root_modus = w ? w.value : 'nein';
                if (!window.confirm(T('security.ssh_h_test_confirm',
                    'Die Anmeldung per Kennwort wird jetzt abgeschaltet.\n\nMelde dich danach in einem NEUEN Terminal per SSH mit Schlüssel an. Erst wenn das klappt, hier „Bestätigen“ klicken. Ohne Bestätigung wird die Änderung nach 5 Minuten von selbst zurückgenommen.\n\nFortfahren?'))) return;
            }
            if (aktion === 'aus' && !window.confirm(T('security.ssh_h_aus_confirm',
                'Die Anmeldung per Kennwort wird wieder erlaubt – Kennwörter lassen sich dann über SSH ohne Zwei-Faktor-Schutz durchprobieren. Wirklich?'))) return;
            if (aktion === 'bestaetigen' && !window.confirm(T('security.ssh_ok_confirm',
                'Hast du dich in einem NEUEN Terminal erfolgreich per SSH angemeldet? Nach der Bestätigung gibt es keine automatische Rücknahme mehr.'))) return;
            if (aktion !== 'verwerfen') {
                var c = this._code();
                if (c === null) return;
                body.nachweis = c;
            }
            var knopf = { test: 'sec-ssh-h-test', bestaetigen: 'sec-ssh-h-ok', verwerfen: 'sec-ssh-h-weg', aus: 'sec-ssh-h-aus' }[aktion];
            return this._senden('/api/broker/ssh/haertung', body, 'sec-ssh-h-result', knopf);
        },

        netze: function (aktion) {
            var body = { aktion: aktion };
            if (aktion === 'test') {
                body.netze = (($('sec-ssh-netze') || {}).value || '').trim();
                var frage = body.netze
                    ? T('security.ssh_n_test_confirm',
                        'SSH ist danach nur noch aus diesen Netzen erreichbar:\n%s\n\nPrüfe in einem NEUEN Terminal, ob du dich anmelden kannst, und bestätige dann. Ohne Bestätigung gilt nach 5 Minuten wieder der vorherige Stand.').replace('%s', body.netze)
                    : T('security.ssh_n_alle_confirm', 'SSH wird wieder aus allen Netzen erreichbar. Fortfahren?');
                if (!window.confirm(frage)) return;
            }
            if (aktion === 'bestaetigen' && !window.confirm(T('security.ssh_ok_confirm',
                'Hast du dich in einem NEUEN Terminal erfolgreich per SSH angemeldet? Nach der Bestätigung gibt es keine automatische Rücknahme mehr.'))) return;
            if (aktion !== 'verwerfen') {
                var c = this._code();
                if (c === null) return;
                body.nachweis = c;
            }
            var knopf = { test: 'sec-ssh-n-test', bestaetigen: 'sec-ssh-n-ok', verwerfen: 'sec-ssh-n-weg' }[aktion];
            var self = this;
            // Nach Erfolg zeigt die Liste wieder den Stand des Servers (normiert)
            return this._senden('/api/broker/ssh/netze', body, 'sec-ssh-n-result', knopf,
                                function () { self._netzeGeaendert = false; });
        },

        dienst: function (aktion) {
            var body = { aktion: aktion };
            if (aktion === 'test') {
                body.netze = this._dienstListe().join(' ');
                body.modus = (($('sec-dienst-modus') || {}).value) === 'sperren' ? 'sperren' : 'mitschreiben';
                body.sperren = this._dienstSperren.join(' ');
                var frage = !body.netze
                    ? T('security.dienst_alle_confirm', 'Die Weboberfläche wird wieder aus allen Netzen erreichbar, es wird nichts mehr mitgeschrieben. Fortfahren?')
                    : (body.modus === 'sperren'
                        ? T('security.dienst_sperren_confirm',
                            'Die Weboberfläche ist danach nur noch aus diesen Netzen und den SSH-Netzen erreichbar:\n%s\n\nPrüfe von einem anderen Arbeitsplatz aus, ob die Anmeldung noch geht, und bestätige dann. Ohne Bestätigung gilt nach 5 Minuten wieder der vorherige Stand.')
                        : T('security.dienst_mitschreiben_confirm',
                            'Es kommt weiter jeder herein. Zugriffe von außerhalb dieser Netze werden ab jetzt mitgeschrieben:\n%s\n\nFortfahren?')).replace('%s', body.netze);
                if (body.sperren) frage += '\n\n' + T('security.dienst_sperren_liste_confirm', 'Gesperrt (in jeder Wirkung): %s').replace('%s', body.sperren);
                if (!window.confirm(frage)) return;
            }
            if (aktion === 'bestaetigen' && !window.confirm(T('security.dienst_ok_confirm',
                'Ist die Weboberfläche von den vorgesehenen Arbeitsplätzen aus erreichbar? Nach der Bestätigung gibt es keine automatische Rücknahme mehr.'))) return;
            if (aktion !== 'verwerfen') {
                var c = this._code();
                if (c === null) return;
                body.nachweis = c;
            }
            var knopf = { test: 'sec-dienst-test', bestaetigen: 'sec-dienst-ok', verwerfen: 'sec-dienst-weg' }[aktion];
            var self = this;
            return this._senden('/api/broker/dienst/netze', body, 'sec-dienst-result', knopf,
                                function () { self._dienstGeaendert = false; });
        }
    };

    // ── RDP erlauben (KI & System -> Firewall, seit 2026-11-28) ──────────────────
    // Ein Schalter, Vorgabe AUS. Einschalten mit Freigabe-Code (der BROKER prueft
    // ihn), Ausschalten ohne. Der Schalter zeigt immer den Stand des SERVERS:
    // nach jedem Klick wird neu geladen, ein abgebrochener Klick springt zurueck.
    var Rdp = {
        _bound: false,
        _stand: null,

        onShow: function () { this._bind(); this._gezeigt = true; this.laden(); },

        _bind: function () {
            if (this._bound) return;
            this._bound = true;
            var self = this;
            var cb = $('rdp-erlaubt');
            // Nur auf 'change' hoeren – das <label> schaltet selbst um
            if (cb) cb.addEventListener('change', function () { self.schalten(cb.checked ? 'an' : 'aus'); });
            var zu = $('rdp-schliessen');
            if (zu) zu.addEventListener('click', function () { self.schalten('aus'); });
        },

        laden: function () {
            var self = this;
            return fetch('/api/broker/rdp/status', { headers: authHeaders() })
                .then(function (r) { return r.json().catch(function () { return null; }); })
                .then(function (d) { self.zeigen(d && d.ok ? d : null); })
                .catch(function () { self.zeigen(null); });
        },

        // Statuszeile aus dem Zustand – "unbekannt" (Filter nicht lesbar) wird
        // nicht zu "geschlossen" gemacht.
        statusText: function (d) {
            if (!d) return { text: T('rdp.st_fehler', 'Der Zustand ließ sich nicht abfragen.'), offenOhneErlaubnis: false };
            if (!d.installiert && !d.erlaubt) return { text: T('rdp.st_fehlt', 'Auf diesem Server ist kein Remote-Desktop-Dienst (xrdp) installiert.'), offenOhneErlaubnis: false };
            if (d.erlaubt) {
                if (!d.aktiv) return { text: T('rdp.st_an_gestoppt', 'Erlaubt, aber der Dienst läuft nicht – schalte RDP einmal aus und wieder ein.'), offenOhneErlaubnis: false };
                if (!d.firewall_eingerichtet) return { text: T('rdp.st_an_ohne_fw', 'Erlaubt – der Dienst läuft. Auf diesem Server ist keine Firewall eingerichtet.'), offenOhneErlaubnis: false };
                if (d.freigegeben == null) return { text: T('rdp.st_an_unbekannt', 'Erlaubt – der Dienst läuft. Ob die Firewall Port 3389 freigibt, ließ sich nicht prüfen.'), offenOhneErlaubnis: false };
                if (d.freigegeben === false) return { text: T('rdp.st_an_zu', 'Erlaubt und der Dienst läuft, aber die Firewall hält Port 3389 noch geschlossen – schalte RDP einmal aus und wieder ein.'), offenOhneErlaubnis: false };
                return { text: T('rdp.st_an', 'Erlaubt – der Dienst läuft, Port 3389 ist erreichbar.'), offenOhneErlaubnis: false };
            }
            if (d.aktiv || d.freigegeben === true) {
                return { text: T('rdp.st_aus_offen', 'Nicht erlaubt, aber noch erreichbar (Stand von vor dieser Einstellung). Mit „Jetzt schließen“ hältst du den Dienst an und schließt den Port.'), offenOhneErlaubnis: true };
            }
            return { text: T('rdp.st_aus', 'Nicht erlaubt – der Dienst ist angehalten, Port 3389 ist geschlossen.'), offenOhneErlaubnis: false };
        },

        zeigen: function (d) {
            this._stand = d;
            var cb = $('rdp-erlaubt');
            if (cb) {
                cb.checked = !!(d && d.erlaubt);
                // Ohne Zustand oder ohne xrdp gibt es nichts einzuschalten;
                // Ausschalten bleibt moeglich, solange es erlaubt ist.
                cb.disabled = !d || (!d.installiert && !d.erlaubt);
            }
            var st = this.statusText(d);
            var box = $('rdp-status');
            if (box) box.textContent = st.text;
            var zu = $('rdp-schliessen');
            if (zu) zu.style.display = st.offenOhneErlaubnis ? '' : 'none';
        },

        _ergebnis: function (ok, text) {
            var el = $('rdp-result');
            if (!el) return;
            el.className = 'sec-ssh-result ' + (ok ? 'ok' : 'fehler');
            el.textContent = text || '';
            el.style.display = text ? '' : 'none';
        },

        schalten: function (aktion) {
            var self = this;
            var frage = aktion === 'an'
                ? T('rdp.an_frage', 'RDP erlauben? Der Server-Desktop ist danach über Port 3389 mit einem Remote-Desktop-Programm erreichbar; angemeldet wird mit dem Benutzerkonto des Servers.')
                : T('rdp.aus_frage', 'RDP ausschalten? Eine laufende Remote-Desktop-Sitzung wird dabei getrennt.');
            if (!window.confirm(frage)) { self.zeigen(self._stand); return; }
            var body = { aktion: aktion };
            if (aktion === 'an') {
                var c = Fz._code();
                if (c === null) { self.zeigen(self._stand); return; }
                body.nachweis = c;
            }
            var cb = $('rdp-erlaubt');
            if (cb) cb.disabled = true;
            self._ergebnis(true, T('rdp.laeuft', 'Wird ausgeführt …'));
            return fetch('/api/broker/rdp', {
                method: 'POST', headers: authHeaders({ 'Content-Type': 'application/json' }),
                body: JSON.stringify(body)
            }).then(function (r) { return r.json().catch(function () { return {}; }); })
              .then(function (d) {
                  if (d && d.ok) {
                      self._ergebnis(true, aktion === 'an' ? T('rdp.ok_an', 'RDP ist erlaubt.') : T('rdp.ok_aus', 'RDP ist ausgeschaltet.'));
                  } else {
                      var text = (d && d.grund && Fz._codeText(d.grund)) || (d && (d.meldung || d.error)) || '';
                      self._ergebnis(false, T('rdp.fehler', 'Fehlgeschlagen') + (text ? ': ' + text : ''));
                  }
              })
              .catch(function (e) { self._ergebnis(false, T('rdp.fehler', 'Fehlgeschlagen') + ': ' + (e && e.message || e)); })
              .then(function () { return self.laden(); });
        }
    };
    window.RdpSchalter = Rdp;

    // Rechenhelfer fuer den Waechter (tests/test_fernzugang_ui.js)
    Fz._rechnen = { ipZuZahl: ipZuZahl, netzNormieren: netzNormieren, enthaelt: enthaelt,
                    schluesselLesen: schluesselLesen, fingerabdruck: fingerabdruck };
    window.Fernzugang = Fz;

    // Sprachwechsel ohne Neuladen: Konten, Netze und RDP-Zustand baut das Modul
    // aus t() – neu laden, was schon gezeigt war, und nur bei echtem Wechsel
    // (applyLang() feuert das Ereignis auch ohne).
    var sprache = window._lang;
    window.addEventListener('jarvis-lang-changed', function () {
        if (window._lang === sprache) return;
        sprache = window._lang;
        if (Fz._gezeigt) Fz.laden();
        if (Rdp._gezeigt) Rdp.laden();
    });
})();
