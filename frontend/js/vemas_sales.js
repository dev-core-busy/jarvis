/* ═══════════════════════════════════════════════════════════════════
   Sales-Assistent im VEMAS-Bereich (/vemas, Container #vm-sect-sales)
   ───────────────────────────────────────────────────────────────────
   Sechs KI-Funktionen fuer den Vertrieb (Katalog und Auftraege in
   backend/vemas_sales.py, Endpunkte /api/vemas/sales[/katalog]).
   Der Server haelt die drei Zusagen: nur lesend, nur internes Modell,
   ein Lead wird nur angezeigt. Diese Datei zeigt nur an.

   Eigenes Modul statt einer Erweiterung von vemas_portal.js: mehrere
   Waechter schneiden Funktionen aus vemas_portal.js und bauen sich einen
   eigenen Prolog – neue Modulvariablen dort braechen sie (Register).
   ═══════════════════════════════════════════════════════════════════ */
(function () {
    'use strict';

    var TOKEN_KEYS = window.JarvisSitzung.tokenSchluessel();

    // Gleiche Reihenfolge wie LEAD_FELDER in backend/vemas_sales.py (Waechter
    // prueft den Gleichstand). "unsicher" ist keine Zeile, sondern Markierung.
    var LEAD_FELDER = ['kunde', 'kundennummer', 'ansprechpartner', 'funktion',
        'kontaktdaten', 'kontaktart', 'produkte', 'wert_eur', 'naechster_schritt',
        'faellig', 'in_vemas', 'unsicher'];

    var _katalog = null;     // {lang, uiLang, funktionen, ...}
    // Laufender Abruf je Sprache: schnelles Auf-/Zu-/Aufklappen, solange _katalog
    // noch null ist, startete sonst parallele Abrufe (Review 2026-12-18).
    var _katalogAbruf = null, _katalogAbrufLang = null;
    var _abort = null;
    var _letzt = { text: '', lead: null };

    function $(id) { return document.getElementById(id); }
    function T(key, fallback) { return (window.t ? window.t(key) : null) || fallback; }
    function token() {
        for (var i = 0; i < TOKEN_KEYS.length; i++) {
            var v = localStorage.getItem(TOKEN_KEYS[i]);
            if (v) return v;
        }
        return '';
    }
    function authHeaders(extra) {
        return Object.assign({ 'Authorization': 'Bearer ' + token() }, extra || {});
    }
    function esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
        });
    }
    function lang() {
        return ({ en: 'en', fr: 'fr', nl: 'nl' })[localStorage.getItem('jarvis_lang')] || 'de';
    }
    // Der Server kennt nur de/en (wie vemas_portal.js).
    function serverLang() { return lang() === 'de' ? 'de' : 'en'; }

    function note(msg, kind) {
        var el = $('vm-sales-note'); if (!el) return;
        el.textContent = msg || '';
        el.className = 'vm-note' + (kind === 'error' ? ' is-error' : kind === 'ok' ? ' is-ok' : '');
    }

    function busy(on) {
        $('vm-sales-run').disabled = !!on;
        $('vm-sales-cancel').classList.toggle('hidden', !on);
    }

    // ── Katalog ─────────────────────────────────────────────────────
    function ladeKatalog() {
        var lg = lang();
        if (_katalogAbruf && _katalogAbrufLang === lg) return _katalogAbruf;
        // Scheitert der Abruf, steht der Grund am Feld und das naechste Aufklappen
        // versucht es erneut (_katalog bleibt null) – ein still leeres Pulldown
        // sah aus wie "keine Funktionen" (ECHT 12.12.2026: Dienst noch auf altem
        // Stand, Katalog 404).
        function fehler(grund) {
            note(T('vemas.sales_katalog_fehler',
                   'Die Funktionen des Sales-Assistenten konnten nicht geladen werden ({grund}).')
                 .replace('{grund}', grund), 'error');
        }
        var abruf = fetch('/api/vemas/sales/katalog?lang=' + serverLang(), { headers: authHeaders() })
            .then(function (r) {
                if (r.ok) return r.json();
                return r.json().catch(function () { return {}; }).then(function (j) {
                    fehler((j && (j.error || (typeof j.detail === 'string' && j.detail))) || ('HTTP ' + r.status));
                    return null;
                });
            })
            .then(function (d) {
                if (!d) return;
                if (!d.funktionen || !d.funktionen.length) { fehler(T('vemas.sales_katalog_leer', 'leere Antwort')); return; }
                d.uiLang = lg;
                var vorher = $('vm-sales-fn').value;
                _katalog = d;
                var sel = $('vm-sales-fn');
                sel.innerHTML = '';
                d.funktionen.forEach(function (f) {
                    var o = document.createElement('option');
                    o.value = f.id; o.textContent = f.title;
                    sel.appendChild(o);
                });
                if (vorher && d.funktionen.some(function (f) { return f.id === vorher; })) sel.value = vorher;
                anwenden();
            })
            .catch(function (e) { fehler((e && e.message) || String(e)); })
            .then(function () {
                // Erfolg wie Fehler geben den Weg frei – nach einem Fehler versucht es
                // das naechste Aufklappen erneut.
                if (_katalogAbruf === abruf) { _katalogAbruf = null; _katalogAbrufLang = null; }
            });
        _katalogAbruf = abruf; _katalogAbrufLang = lg;
        return abruf;
    }

    function aktuelle() {
        if (!_katalog) return null;
        var id = $('vm-sales-fn').value;
        for (var i = 0; i < _katalog.funktionen.length; i++) {
            if (_katalog.funktionen[i].id === id) return _katalog.funktionen[i];
        }
        return null;
    }

    // Felder je Funktion zeigen/verbergen. Was die Funktion nicht nimmt, ist
    // GAR NICHT da – ein sichtbares Feld, dessen Inhalt der Server verwirft,
    // waere eine Zusage, die niemand haelt.
    function anwenden() {
        var f = aktuelle(); if (!f) return;
        $('vm-sales-desc').classList.remove('hidden');
        $('vm-sales-desc-title').textContent = f.title;
        $('vm-sales-desc-text').textContent = f.desc;
        $('vm-sales-kunde-feld').hidden = !f.kunde;
        $('vm-sales-kunde-opt').textContent = (f.kunde === 'optional' || f.eins_von)
            ? T('vemas.sales_optional', '(optional)') : '';
        var mitText = !!f.text;
        $('vm-sales-text').hidden = !mitText;
        $('vm-sales-text-label').hidden = !mitText;
        $('vm-sales-text-label').textContent = f.text_label || '';
        note('');
    }

    // ── Lauf ────────────────────────────────────────────────────────
    function fehltText(f, kunde, text) {
        if (f.eins_von && !kunde && !text) return T('vemas.sales_need_eins', 'Bitte einen Kunden oder einen Text angeben.');
        if (f.kunde === 'pflicht' && !kunde) return T('vemas.sales_need_kunde', 'Bitte einen Kunden angeben.');
        if (f.text === 'pflicht' && !text) return T('vemas.sales_need_text', 'Bitte einen Text eingeben.');
        return '';
    }

    function zeigeErgebnis(html, titel) {
        $('vm-sales-result').hidden = false;
        $('vm-sales-result-title').textContent = titel || '';
        $('vm-sales-body').innerHTML = html;
    }

    function ausfuehren() {
        var f = aktuelle(); if (!f) return;
        var kunde = f.kunde ? $('vm-sales-kunde').value.trim() : '';
        var text = f.text ? $('vm-sales-text').value.trim() : '';
        var fehlt = fehltText(f, kunde, text);
        if (fehlt) { note(fehlt, 'error'); return; }

        busy(true); note('');
        $('vm-sales-csv').hidden = true;
        _letzt = { text: '', lead: null };
        // Laufender Vorgang = drehender Kreis (.jv-pkg-spin aus theme.css).
        zeigeErgebnis('<div class="vm-sales-busy"><span class="jv-pkg-spin"></span><span>'
            + esc(T('vemas.sales_running', 'Der Assistent liest die Daten aus VEMAS – nur mit dem internen KI-Modell. Das kann einige Minuten dauern.'))
            + '</span></div>', f.title);

        _abort = new AbortController();
        fetch('/api/vemas/sales', {
            method: 'POST',
            headers: authHeaders({ 'Content-Type': 'application/json' }),
            body: JSON.stringify({ funktion: f.id, kunde: kunde, text: text, lang: serverLang() }),
            signal: _abort.signal
        })
            .then(function (r) {
                return r.json().catch(function () { return null; }).then(function (d) {
                    if (r.status === 423) throw new Error((d && d.message) || T('vemas.blocked', 'Konto gesperrt.'));
                    return d;
                });
            })
            .then(function (d) {
                if (!d) throw new Error(T('vemas.sales_failed', 'Der Sales-Assistent ist fehlgeschlagen.'));
                if (!d.ok) throw new Error(d.error || T('vemas.sales_failed', 'Der Sales-Assistent ist fehlgeschlagen.'));
                darstellen(f, d);
            })
            .catch(function (e) {
                if (e && e.name === 'AbortError') {
                    zeigeErgebnis('<div class="vm-empty">' + esc(T('vemas.sales_cancelled', 'Abgebrochen.')) + '</div>', f.title);
                    return;
                }
                // Ein Fehler bleibt stehen, bis der naechste Lauf beginnt (Register:
                // ein Fehler darf nicht von selbst verschwinden).
                zeigeErgebnis('<div class="vm-empty" style="color:var(--danger);">'
                    + esc((e && e.message) || T('vemas.sales_failed', 'Der Sales-Assistent ist fehlgeschlagen.'))
                    + '</div>', f.title);
            })
            .then(function () { busy(false); _abort = null; });
    }

    function abbrechen() {
        // Beide Seiten beenden – derselbe Agent wie bei "Abfrage".
        if (_abort) { try { _abort.abort(); } catch (e) {} }
        fetch('/api/vemas/stop', { method: 'POST', headers: authHeaders() }).catch(function () {});
    }

    // ── Darstellung ─────────────────────────────────────────────────
    function feldWert(name, v) {
        if (name === 'in_vemas') {
            return v === true ? T('vemas.sales_ja', 'ja') : v === false ? T('vemas.sales_nein', 'nein')
                : T('vemas.sales_unbekannt', 'unbekannt');
        }
        if (name === 'kontaktart') return v ? T('vemas.sales_art_' + v, v) : '';
        if (name === 'produkte') return (v || []).join(', ');
        if (name === 'wert_eur') {
            if (v === null || v === undefined || v === '') return '';
            var lc = ({ de: 'de-DE', en: 'en-GB', fr: 'fr-FR', nl: 'nl-NL' })[lang()];
            try { return Number(v).toLocaleString(lc, { maximumFractionDigits: 2 }); } catch (e) { return String(v); }
        }
        return v == null ? '' : String(v);
    }

    function leadTabelle(lead) {
        var unsicher = lead.unsicher || [];
        var html = '<table class="vm-sales-lead"><tbody>';
        LEAD_FELDER.forEach(function (n) {
            if (n === 'unsicher') return;
            var w = feldWert(n, lead[n]);
            html += '<tr><th scope="row">' + esc(T('vemas.sales_f_' + n, n)) + '</th>'
                + '<td' + (w ? '' : ' class="is-leer"') + '>' + (w ? esc(w) : '–')
                + (unsicher.indexOf(n) >= 0
                    ? '<span class="vm-sales-unsicher">' + esc(T('vemas.sales_unsicher', 'unsicher')) + '</span>' : '')
                + '</td></tr>';
        });
        return html + '</tbody></table>';
    }

    function markdown(text) {
        if (!text) return '';
        if (window.JarvisChatLib && window.JarvisChatLib.renderMarkdown) return window.JarvisChatLib.renderMarkdown(text);
        return '<pre>' + esc(text) + '</pre>';
    }

    function darstellen(f, d) {
        var html = '';
        if (d.quelle) {
            var eigen = (d.quelle === 'persoenlich');
            html += '<div class="vm-acc-note' + (d.hinweis ? ' is-on' : '') + '" style="'
                + (d.hinweis ? '' : 'display:block;border-color:var(--border);') + '">'
                + esc(eigen ? T('vemas.res_own', 'Gelesen mit deinem persönlichen VEMAS-Zugang.')
                            : T('vemas.res_shared', 'Gelesen mit dem gemeinsamen Zugang.'))
                + (d.hinweis ? ' ' + esc(d.hinweis) : '') + '</div>';
        }
        var titel = f.title;
        if (f.id === 'lead') {
            if (d.lead) {
                titel = T('vemas.sales_lead_titel', 'Erkannter Lead – bitte prüfen und selbst in VEMAS übernehmen');
                html += leadTabelle(d.lead);
                $('vm-sales-csv').hidden = false;
            } else {
                html += '<p class="vm-sect-hint">' + esc(T('vemas.sales_kein_lead',
                    'In der Antwort war kein strukturierter Lead erkennbar. Darunter steht die Antwort des Assistenten.')) + '</p>';
            }
        }
        html += markdown(d.answer || '');
        _letzt = { text: d.answer || '', lead: d.lead || null };
        zeigeErgebnis(html, titel);
        if (window.JarvisCharts && window.JarvisCharts.hydrate) {
            try { window.JarvisCharts.hydrate($('vm-sales-body')); } catch (e) {}
        }
    }

    // ── Kopieren / CSV ──────────────────────────────────────────────
    function leadZeilen(lead) {
        return LEAD_FELDER.filter(function (n) { return n !== 'unsicher'; }).map(function (n) {
            return [T('vemas.sales_f_' + n, n), feldWert(n, lead[n])];
        });
    }

    function kopierText() {
        var teile = [];
        if (_letzt.lead) {
            teile.push(leadZeilen(_letzt.lead).map(function (z) { return z[0] + ': ' + z[1]; }).join('\n'));
        }
        if (_letzt.text) teile.push(_letzt.text);
        return teile.join('\n\n');
    }

    // Formelschutz: ein Feld, das mit = + - @ oder einem Steuerzeichen
    // beginnt, fuehrt Excel sonst als Formel aus (der Text stammt aus einem
    // Modell, das fremde Notizen gelesen hat).
    function csvFeld(s) {
        s = String(s == null ? '' : s);
        if (/^[=+\-@\t\r]/.test(s)) s = "'" + s;
        return '"' + s.replace(/"/g, '""') + '"';
    }

    function csvText(lead) {
        var z = leadZeilen(lead);
        var kopf = z.map(function (x) { return csvFeld(x[0]); }).join(';');
        var zeile = z.map(function (x) { return csvFeld(x[1]); }).join(';');
        return '﻿' + kopf + '\r\n' + zeile + '\r\n';
    }

    function csvLaden() {
        if (!_letzt.lead) return;
        var blob = new Blob([csvText(_letzt.lead)], { type: 'text/csv;charset=utf-8' });
        var url = URL.createObjectURL(blob);
        var a = document.createElement('a');
        a.href = url; a.download = 'lead.csv';
        document.body.appendChild(a); a.click(); a.remove();
        setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
        note(T('vemas.sales_csv_ok', 'CSV-Datei erstellt.'), 'ok');
    }

    function kopieren() {
        var text = kopierText(); if (!text) return;
        var done = function () { note(T('vemas.copied', 'In die Zwischenablage kopiert.'), 'ok'); };
        if (window.JarvisChatLib && window.JarvisChatLib.copyTextToClipboard) {
            window.JarvisChatLib.copyTextToClipboard(text).then(done);
        } else if (navigator.clipboard) {
            navigator.clipboard.writeText(text).then(done);
        }
    }

    // ── Verdrahtung ─────────────────────────────────────────────────
    function start() {
        var sect = $('vm-sect-sales'); if (!sect) return;
        // Katalog erst beim ersten Aufklappen: der Container ist zugeklappt
        // vorbelegt, und ohne Freigabe leitet vemas_portal.js ohnehin weg.
        sect.addEventListener('toggle', function () { if (sect.open && !_katalog) ladeKatalog(); });
        if (sect.open) ladeKatalog();
        $('vm-sales-fn').addEventListener('change', anwenden);
        $('vm-sales-run').addEventListener('click', ausfuehren);
        $('vm-sales-cancel').addEventListener('click', abbrechen);
        $('vm-sales-copy').addEventListener('click', kopieren);
        $('vm-sales-csv').addEventListener('click', csvLaden);
        $('vm-sales-text').addEventListener('keydown', function (e) {
            if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); ausfuehren(); }
        });
        // Sprachwechsel: Katalog kommt uebersetzt vom Server. Vergleich mit der
        // geladenen Sprache, weil applyLang() das Ereignis auch beim Aufbau feuert.
        window.addEventListener('jarvis-lang-changed', function (e) {
            var lg = (e && e.detail && e.detail.lang) || lang();
            if (!_katalog || _katalog.uiLang === lg) return;
            ladeKatalog();
        });
    }

    window.VemasSales = { csvText: csvText, LEAD_FELDER: LEAD_FELDER };

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
    else start();
})();
