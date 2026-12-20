/* ═══════════════════════════════════════════════════════════════════════
   Outlook-Add-in – Hilfe beim Verfassen (2026-12-03)
   ───────────────────────────────────────────────────────────────────────
   Erscheint, wenn das Aufgabenfenster in einer Nachricht im VERFASSEN-Modus
   geoeffnet wird (neue Mail, Antwort, Weiterleitung). Alles mit Mailbox 1.3:
   `subject.getAsync/setAsync`, `to.getAsync`, `body.getAsync`,
   `body.getTypeAsync`, `body.setSelectedDataAsync`, `getSelectedDataAsync`.

   * Aus Stichworten entwerfen, markierten Text umformulieren / kuerzen /
     freundlicher / foermlicher / uebersetzen, Betreff vorschlagen.
   * Der Text erscheint zuerst als VORSCHAU (bearbeitbar) und wird erst auf
     Klick eingefuegt – an der Schreibmarke bzw. anstelle der Markierung.
   * Keine Signatur: die setzt Outlook selbst. Gesendet wird nur in Outlook.
   * Der Server-Lauf hat keine Werkzeuge (`mail_postfach.entwurf`).
   * Stichworte lassen sich sprechen (2026-12-16, mikro.js): der erkannte
     Text wird ANGEHAENGT, nie automatisch abgeschickt.
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
    'use strict';

    var A = null;
    var _f = { stichworte: '', stil: '', laenge: '', sprache: '', ziel: 'en', kontext: true };
    var _vorschlag = null;     // { text, html, modus, stil, stil_quelle, stil_hinweis }
    var _laeuft = false;
    function T(k, f) { return A ? A.T(k, f) : f; }
    function esc(s) { return A.esc(s); }
    function $(id) { return document.getElementById(id); }

    /* Ist das Element eine Nachricht im Verfassen-Modus? Im Lesemodus ist
       `subject` eine Zeichenkette, beim Verfassen ein Objekt mit getAsync. */
    function istVerfassen(item) {
        return !!(item && item.subject && typeof item.subject === 'object' &&
                  typeof item.subject.getAsync === 'function' && item.body &&
                  typeof item.body.setSelectedDataAsync === 'function');
    }

    function asyncWert(fn) {
        return new Promise(function (ok) {
            try {
                fn(function (erg) { ok(erg && erg.status === 'succeeded' ? erg.value : null); });
            } catch (e) { ok(null); }
        });
    }
    function coercion(art) {
        var c = (typeof Office !== 'undefined' && Office.CoercionType) || {};
        return art === 'html' ? (c.Html || 'html') : (c.Text || 'text');
    }

    function betreffLesen() { var it = A.item(); return asyncWert(function (cb) { it.subject.getAsync(cb); }); }
    function empfaengerLesen() {
        var it = A.item();
        if (!it.to || typeof it.to.getAsync !== 'function') return Promise.resolve([]);
        return asyncWert(function (cb) { it.to.getAsync(cb); }).then(function (l) {
            return (l || []).map(function (a) { return (a && (a.displayName || a.emailAddress)) || ''; })
                .filter(Boolean).slice(0, 10);
        });
    }
    function inhaltLesen() {
        var it = A.item();
        return asyncWert(function (cb) { it.body.getAsync(coercion('text'), cb); })
            .then(function (t) { return String(t || '').slice(0, 20000); });
    }
    function auswahlLesen() {
        var it = A.item();
        if (typeof it.getSelectedDataAsync !== 'function') return Promise.resolve('');
        return asyncWert(function (cb) { it.getSelectedDataAsync(coercion('text'), cb); })
            .then(function (v) { return String((v && (v.data != null ? v.data : v)) || '').trim(); });
    }

    /* ── Anzeige ──────────────────────────────────────────────────────── */
    function opt(w, t, g) {
        return '<option value="' + esc(w) + '"' + (String(w) === String(g) ? ' selected' : '') + '>' + esc(t) + '</option>';
    }
    function html() {
        var t = [];
        t.push('<div class="ad-h">' + esc(T('addin.vf_head', 'Text entwerfen')) + '</div>');
        t.push('<p class="ad-hint" style="margin-bottom:8px;">' + esc(T('addin.vf_hint',
            'Schreib in Stichworten, was in der Nachricht stehen soll. Du siehst den Text zuerst und fügst ihn dann per Klick ein. Die Signatur setzt Outlook selbst; gesendet wird nur von dir.')) + '</p>');
        var mic = window.JarvisAddinMikro ? window.JarvisAddinMikro.knopf('ad-vf-stichworte', 'addin.mic', 'Stichworte sprechen') : '';
        t.push('<div class="ad-field"><div class="ad-label-zeile"><label for="ad-vf-stichworte">' +
            esc(T('addin.vf_keys', 'Stichworte')) + '</label>' + mic + '</div>' +
            '<textarea id="ad-vf-stichworte" rows="5" data-tabfill-nein="Beispiel, kein Wert" placeholder="' +
            esc(T('addin.vf_keys_ph', 'z. B. Termin Donnerstag 10 Uhr bestätigen, Unterlagen bis Freitag nachreichen')) + '"></textarea></div>');
        t.push('<div class="ad-grid2"><div class="ad-field"><label>' + esc(T('mail.style_pick', 'Stil')) + '</label>' +
            '<select id="ad-vf-stil">' + A.stilOptionen(_f.stil) + '</select></div>' +
            '<div class="ad-field"><label>' + esc(T('addin.vf_len', 'Länge')) + '</label><select id="ad-vf-laenge">' +
            opt('', T('addin.vf_len_auto', 'passend'), _f.laenge) + opt('kurz', T('addin.vf_len_short', 'kurz'), _f.laenge) +
            opt('mittel', T('addin.vf_len_mid', 'mittel'), _f.laenge) +
            opt('ausfuehrlich', T('addin.vf_len_long', 'ausführlich'), _f.laenge) + '</select></div></div>');
        t.push('<div class="ad-field"><label>' + esc(T('addin.vf_lang', 'Sprache')) + '</label><select id="ad-vf-sprache">' +
            opt('', T('addin.vf_lang_auto', 'wie die Stichworte'), _f.sprache) + opt('de', 'Deutsch', _f.sprache) +
            opt('en', 'English', _f.sprache) + opt('fr', 'Français', _f.sprache) + opt('nl', 'Nederlands', _f.sprache) +
            '</select></div>');
        t.push('<label class="ad-check"><input type="checkbox" id="ad-vf-kontext"' + (_f.kontext ? ' checked' : '') +
            '> <span>' + esc(T('addin.vf_ctx', 'Bisherigen Inhalt der Nachricht (z. B. das Zitat bei einer Antwort) berücksichtigen')) + '</span></label>');
        t.push('<button class="ad-btn ad-btn-primary ad-btn-block" id="ad-vf-run">' +
            esc(T('addin.vf_run', 'Entwurf erstellen')) + '</button>');

        t.push('<div class="ad-sep"></div><div class="ad-h">' + esc(T('addin.vf_sel_head', 'Markierten Text bearbeiten')) + '</div>');
        t.push('<p class="ad-hint" style="margin-bottom:8px;">' + esc(T('addin.vf_sel_hint', 'Markiere in der Nachricht einen Abschnitt und wähle, was damit geschehen soll.')) + '</p>');
        t.push('<div class="ad-row">' +
            '<button class="ad-btn" data-vf-modus="umformulieren">' + esc(T('addin.vf_m_rephrase', 'Umformulieren')) + '</button>' +
            '<button class="ad-btn" data-vf-modus="kuerzen">' + esc(T('addin.vf_m_shorten', 'Kürzen')) + '</button>' +
            '<button class="ad-btn" data-vf-modus="freundlicher">' + esc(T('addin.vf_m_friendly', 'Freundlicher')) + '</button>' +
            '<button class="ad-btn" data-vf-modus="foermlicher">' + esc(T('addin.vf_m_formal', 'Förmlicher')) + '</button></div>');
        t.push('<div style="height:8px;"></div>');
        t.push('<div class="ad-grid2"><div class="ad-field"><label>' + esc(T('addin.vf_target', 'Übersetzen nach')) + '</label>' +
            '<select id="ad-vf-ziel">' + opt('en', 'English', _f.ziel) + opt('de', 'Deutsch', _f.ziel) +
            opt('fr', 'Français', _f.ziel) + opt('nl', 'Nederlands', _f.ziel) + '</select></div>' +
            '<div class="ad-field"><label>&nbsp;</label><button class="ad-btn" data-vf-modus="uebersetzen">' +
            esc(T('addin.vf_m_translate', 'Übersetzen')) + '</button></div></div>');
        t.push('<button class="ad-btn ad-btn-block" data-vf-modus="betreff">' + esc(T('addin.vf_m_subject', 'Betreff vorschlagen')) + '</button>');
        t.push('<p class="ad-status" id="ad-vf-status" style="margin-top:8px;"></p>');

        if (_vorschlag) {
            t.push('<div class="ad-sep"></div><div class="ad-h">' + esc(T('addin.vf_prev', 'Vorschau')) + '</div>');
            if (_vorschlag.stil) {
                t.push('<p class="ad-hint">' + esc(T('mail.style_used', 'Stil')) + ': ' + esc(_vorschlag.stil) +
                    (_vorschlag.stil_quelle === 'auto' ? ' (' + esc(T('mail.style_auto_mark', 'automatisch')) + ')' : '') + '</p>');
            }
            if (_vorschlag.stil_hinweis) t.push('<div class="ad-warn">' + esc(_vorschlag.stil_hinweis) + '</div>');
            var istBetreff = _vorschlag.modus === 'betreff';
            // Im .ad-field: nur dort gilt width:100% - sonst zeichnet der
            // Browser die Standardbreite (cols=20) statt der Fensterbreite.
            t.push('<div class="ad-field">' + (istBetreff ? '<input type="text" id="ad-vf-text">'
                : '<textarea id="ad-vf-text" rows="10"></textarea>') + '</div>');
            t.push('<div class="ad-row" style="margin-top:6px;">' +
                '<button class="ad-btn ad-btn-primary" id="ad-vf-insert">' + esc(istBetreff
                    ? T('addin.vf_set_subject', 'Als Betreff übernehmen')
                    : (_vorschlag.ersetzt ? T('addin.vf_replace', 'Markierung ersetzen') : T('addin.vf_insert', 'Einfügen'))) +
                '</button><button class="ad-btn" id="ad-vf-drop">' + esc(T('addin.reply_drop', 'Verwerfen')) + '</button></div>');
            if (!istBetreff) {
                t.push('<p class="ad-hint">' + esc(_vorschlag.ersetzt
                    ? T('addin.vf_insert_hint_sel', 'Ersetzt die Stelle, die in der Nachricht gerade markiert ist.')
                    : T('addin.vf_insert_hint', 'Wird an der Schreibmarke eingefügt.')) + '</p>');
            }
        }
        return t.join('');
    }

    function formLesen() {
        if (!$('ad-vf-stichworte')) return;
        _f.stichworte = $('ad-vf-stichworte').value;
        _f.stil = $('ad-vf-stil').value;
        _f.laenge = $('ad-vf-laenge').value;
        _f.sprache = $('ad-vf-sprache').value;
        _f.ziel = $('ad-vf-ziel').value;
        _f.kontext = $('ad-vf-kontext').checked;
    }

    function binden() {
        if ($('ad-vf-stichworte')) {
            $('ad-vf-stichworte').value = _f.stichworte;
            $('ad-vf-stichworte').addEventListener('input', function () { _f.stichworte = this.value; });
        }
        ['ad-vf-stil', 'ad-vf-laenge', 'ad-vf-sprache', 'ad-vf-ziel', 'ad-vf-kontext'].forEach(function (id) {
            var e = $(id);
            if (e) e.addEventListener('change', formLesen);
        });
        if ($('ad-vf-run')) $('ad-vf-run').addEventListener('click', function () { anfordern('entwurf'); });
        // Spiegel _f.stichworte (wie oben am `input`): ein Diktat ohne Feld
        // geht nicht verloren (2026-12-20).
        if (window.JarvisAddinMikro) window.JarvisAddinMikro.binden('ad-vf-stichworte', 'ad-vf-status', 'addin.mic', 'Stichworte sprechen',
            { lesen: function () { return _f.stichworte; }, schreiben: function (v) { _f.stichworte = v; } });
        document.querySelectorAll('[data-vf-modus]').forEach(function (b) {
            b.addEventListener('click', function () { anfordern(b.getAttribute('data-vf-modus')); });
        });
        var ta = $('ad-vf-text');
        if (ta && _vorschlag) {
            ta.value = _vorschlag.text || '';
            // Bearbeitung SOFORT spiegeln: das Fenster wird bei Statuslauf und
            // Sprachwechsel neu gezeichnet (Lehre aus der Antwort-Vorschau).
            ta.addEventListener('input', function () { if (_vorschlag) _vorschlag.text = ta.value; });
        }
        if ($('ad-vf-insert')) $('ad-vf-insert').addEventListener('click', einfuegen);
        if ($('ad-vf-drop')) $('ad-vf-drop').addEventListener('click', function () { _vorschlag = null; A.neuZeichnen(); });
    }

    function anfordern(modus) {
        if (_laeuft) return;
        formLesen();
        _laeuft = true;
        A.melde('ad-vf-status', T('addin.vf_working', 'Formuliere…'), 'laeuft');
        var mitAuswahl = ['umformulieren', 'kuerzen', 'freundlicher', 'foermlicher', 'uebersetzen'].indexOf(modus) >= 0;
        Promise.all([
            betreffLesen(), empfaengerLesen(),
            (modus === 'entwurf' && _f.kontext) || modus === 'betreff' ? inhaltLesen() : Promise.resolve(''),
            mitAuswahl ? auswahlLesen() : Promise.resolve('')
        ]).then(function (r) {
            if (mitAuswahl && !r[3]) {
                throw new Error(T('addin.vf_no_sel', 'Markiere zuerst den Text, der bearbeitet werden soll.'));
            }
            return A.sende('/api/email/entwurf', 'POST', {
                modus: modus, stichworte: _f.stichworte, betreff: r[0] || '', empfaenger: r[1],
                zitat: r[2], auswahl: r[3], stil: _f.stil, laenge: _f.laenge, sprache: _f.sprache,
                ziel: _f.ziel, postfach: A.postfachAdresse()
            }).then(function (d) { d.ersetzt = mitAuswahl; return d; });
        }).then(function (d) {
            _laeuft = false;
            _vorschlag = d;
            A.neuZeichnen();
        }).catch(function (e) {
            _laeuft = false;
            if (String(e.message) !== '401') A.melde('ad-vf-status', e.message, 'fehler');
        });
    }

    function textZuHtml(s) {
        // Wie mail_body.text_zu_html: nur Absaetze und Umbrueche – kein Markdown.
        return String(s || '').split(/\n{2,}/).map(function (abs) {
            return '<p>' + esc(abs).replace(/\n/g, '<br>') + '</p>';
        }).join('');
    }

    function einfuegen() {
        if (!_vorschlag) return;
        var it = A.item();
        var text = (($('ad-vf-text') || {}).value || _vorschlag.text || '').trim();
        if (!text) return;
        if (_vorschlag.modus === 'betreff') {
            it.subject.setAsync(text, function (erg) {
                if (erg && erg.status === 'succeeded') {
                    _vorschlag = null; A.neuZeichnen();
                    A.melde('ad-vf-status', T('addin.vf_subject_set', '✓ Betreff übernommen.'), 'ok');
                } else A.melde('ad-vf-status', T('addin.vf_insert_fail', 'Outlook hat den Text nicht übernommen.'), 'fehler');
            });
            return;
        }
        // Format der Nachricht beachten: in eine Nur-Text-Mail kein HTML.
        var weiter = function (art) {
            var istHtml = String(art || '').toLowerCase() === 'html';
            it.body.setSelectedDataAsync(istHtml ? textZuHtml(text) : text,
                { coercionType: coercion(istHtml ? 'html' : 'text') }, function (erg) {
                    if (erg && erg.status === 'succeeded') {
                        _vorschlag = null; A.neuZeichnen();
                        A.melde('ad-vf-status', T('addin.vf_inserted', '✓ Eingefügt.'), 'ok');
                    } else A.melde('ad-vf-status', T('addin.vf_insert_fail', 'Outlook hat den Text nicht übernommen.'), 'fehler');
                });
        };
        if (typeof it.body.getTypeAsync === 'function') {
            asyncWert(function (cb) { it.body.getTypeAsync(cb); }).then(weiter);
        } else weiter('text');
    }

    window.JarvisAddinVerfassen = {
        init: function (api) { A = api; },
        istVerfassen: istVerfassen,
        html: html,
        binden: binden,
        _textZuHtml: textZuHtml
    };
})();
