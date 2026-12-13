/* Jarvis – Knopf "Wissensquellen" in der Eingabeleiste von /chat.
 *
 * Fasst seit 2026-12-13 die zwei frueheren Knoepfe "Wissensgruppen" und
 * "SQL-Schema" zusammen (Vorgabe des Betreibers): EIN Knopf, EIN Fenster mit
 * zwei Abschnitten. Die Listen selbst bleiben in ihren Modulen
 * (kbgroupfilter.js, sqlschemafilter.js, jeweils `eingebettet: true`) – deren
 * Semantik (Abwahl- gegen Auswahlliste, Freigabe-Schranke des SQL-Assistenten)
 * bleibt damit an EINER Stelle. Dieses Modul baut nur Knopf, Fenster und das
 * gemeinsame Abzeichen.
 *
 * Der SQL-Abschnitt erscheint nur, wenn der Benutzer fuer den SQL-Assistenten
 * freigegeben ist (zusammenfassung().sichtbar).
 *
 * mount(opts) -> { el, kb, sql }
 *   opts.anchor     Zielcontainer
 *   opts.direction  'up' | 'down'
 *   opts.key        Speicher-Schluessel des Wissensgruppen-Filters
 *   kb / sql sind die eingebetteten Filter mit ihrer bisherigen Schnittstelle
 *   (getSelection, setSelection, onChange, refresh).
 */
window.Wissensquellen = (function () {
    'use strict';

    function t(k, d) { return (window.t && window.t(k)) || d; }
    function esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
        });
    }

    var _neuzeichnen = [];
    try {
        window.addEventListener('jarvis-lang-changed', function () {
            _neuzeichnen.forEach(function (fn) { try { fn(); } catch (e) {} });
        });
    } catch (e) { /* aeltere Umgebung ohne Ereignis */ }

    function mount(opts) {
        opts = opts || {};
        var anchor = opts.anchor;
        var direction = opts.direction || 'down';

        var wrap = document.createElement('div');
        wrap.className = 'wq-wrap';
        var btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'wq-btn';
        btn.setAttribute('aria-expanded', 'false');
        btn.setAttribute('aria-haspopup', 'true');
        btn.setAttribute('data-i18n-title', 'wq.btn_title');
        btn.title = t('wq.btn_title', 'Woraus die Antworten in diesem Chat schöpfen dürfen');
        // data-i18n am Text-Span: applyLang() erreicht sonst nur den Titel.
        btn.innerHTML = '<span class="wq-label" data-i18n="wq.btn">' + esc(t('wq.btn', 'Wissensquellen')) +
            '</span><span class="wq-badge"></span><span class="wq-caret">▾</span>';

        var panel = document.createElement('div');
        panel.className = 'wq-panel ' + (direction === 'up' ? 'wq-up' : 'wq-down');
        panel.hidden = true;
        panel.innerHTML =
            '<section class="wq-sect" data-wq="kb">' +
                '<h3 class="wq-sect-title" data-i18n="wq.kb">' + esc(t('wq.kb', 'Wissensgruppen')) + '</h3>' +
                '<div class="wq-sect-body"></div>' +
            '</section>' +
            '<section class="wq-sect" data-wq="sql" hidden>' +
                '<h3 class="wq-sect-title" data-i18n="wq.sql">' + esc(t('wq.sql', 'SQL-Schemata')) + '</h3>' +
                '<div class="wq-sect-body"></div>' +
            '</section>';
        wrap.appendChild(btn);
        wrap.appendChild(panel);
        if (anchor) anchor.appendChild(wrap);

        var kbBody = panel.querySelector('[data-wq="kb"] .wq-sect-body');
        var sqlSect = panel.querySelector('[data-wq="sql"]');
        var sqlBody = sqlSect.querySelector('.wq-sect-body');

        var kb = window.KbGroupFilter
            ? window.KbGroupFilter.mount({ anchor: kbBody, eingebettet: true, key: opts.key || 'chat' })
            : null;
        var sql = window.SqlSchemaFilter
            ? window.SqlSchemaFilter.mount({ anchor: sqlBody, eingebettet: true })
            : null;

        // Abzeichen: der Zustand als TEXT. Wissensgruppen "alle" bzw. "n/m",
        // dazu die Zahl gewaehlter SQL-Schemata, sobald eins gewaehlt ist –
        // ein Chat MIT Datenbankzugriff soll man dem Knopf ansehen.
        function renderBadge() {
            var badge = btn.querySelector('.wq-badge');
            var teile = [];
            var teilweise = false;
            if (kb && kb.zusammenfassung) {
                var k = kb.zusammenfassung();
                if (k.alle) teile.push(t('kbfilter.all', 'alle'));
                else { teile.push(k.an + '/' + k.gesamt); teilweise = true; }
            }
            var sqlSichtbar = false;
            if (sql && sql.zusammenfassung) {
                var s = sql.zusammenfassung();
                sqlSichtbar = !!s.sichtbar;
                if (s.sichtbar && s.an > 0) {
                    teile.push(t('wq.sql_badge', '{n} SQL').replace('{n}', String(s.an)));
                }
            }
            sqlSect.hidden = !sqlSichtbar;
            badge.textContent = teile.join(' · ');
            btn.classList.toggle('wq-teilweise', teilweise);
        }
        if (kb && kb.onZustand) kb.onZustand(renderBadge);
        if (sql && sql.onZustand) sql.onZustand(renderBadge);
        _neuzeichnen.push(renderBadge);
        renderBadge();

        function openP() { panel.hidden = false; btn.setAttribute('aria-expanded', 'true'); }
        function closeP() { panel.hidden = true; btn.setAttribute('aria-expanded', 'false'); }
        btn.addEventListener('click', function (e) {
            e.stopPropagation();
            if (panel.hidden) openP(); else closeP();
        });
        // ⚠ "Alle"/"Keine" zeichnen die Liste neu – das angeklickte Element ist
        // danach nicht mehr im Dokument, und `wrap.contains(e.target)` waere
        // falsch: das Fenster ginge bei jedem dieser Klicks zu. Der Pfad des
        // Ereignisses wird beim Ausloesen festgehalten und kennt den Knopf noch.
        document.addEventListener('click', function (e) {
            var pfad = (e.composedPath && e.composedPath()) || [];
            if (pfad.indexOf(wrap) >= 0 || wrap.contains(e.target)) return;
            closeP();
        });
        document.addEventListener('keydown', function (e) {
            if (e.key === 'Escape' && !panel.hidden) { closeP(); btn.focus(); }
        });

        return { el: wrap, kb: kb, sql: sql };
    }

    return { mount: mount };
})();
