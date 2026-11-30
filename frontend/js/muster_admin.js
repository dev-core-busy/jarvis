/* ═══════════════════════════════════════════════════════════════════════
   Einstellungen → Mustererkennung: Erklaerung und Uebersicht ALLER
   Analysen (nur Metadaten) mit Loeschen. Die Freigabe steht allein unter
   Sicherheit → Berechtigungen (Container „Zugang" hier entfernt 2026-11-30).
   Daten ueber /api/admin/muster/* (nur Admins, unabhaengig von der eigenen
   Freigabe – die Verwaltung muss auch ohne sie aufraeumen koennen).

   ⚠ DIE LISTE ZEICHNET AUS DER SERVER-ANTWORT. Nach jedem Loeschen wird neu
   geladen, statt die Zeile nur aus der Oberflaeche zu nehmen.
   ⚠ Inhalte fremder Analysen (Quellnamen, Befunde) zeigt der Reiter bewusst
   nicht – der Endpunkt liefert sie gar nicht erst.
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
    'use strict';

    function $(id) { return document.getElementById(id); }
    function kopf(extra) {
        return Object.assign({ 'Authorization': 'Bearer ' + window.JarvisSitzung.token() }, extra || {});
    }
    function esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
        });
    }
    function t(k, fb, w) {
        var v = fb;
        try { var x = window.t ? window.t(k) : ''; if (x && x !== k) v = x; } catch (e) { /* Rueckfall */ }
        if (w) Object.keys(w).forEach(function (n) { v = v.split('{' + n + '}').join(String(w[n])); });
        return v;
    }
    // Ein Fehler bleibt stehen (man muss ihn lesen koennen), ein Erfolg geht.
    function status(msg, art, id) {
        var el = $(id || 'muadm-status'); if (!el) return;
        el.textContent = msg || '';
        el.style.color = art === 'error' ? 'var(--danger)'
            : art === 'ok' ? 'var(--success)' : 'var(--text-secondary)';
        if (el._tm) clearTimeout(el._tm);
        if (art === 'ok') el._tm = setTimeout(function () { el.textContent = ''; }, 3500);
    }
    function antwort(r) {
        return r.json().catch(function () { return {}; }).then(function (d) {
            if (!r.ok || !d || d.ok === false) {
                throw new Error((d && (d.error || d.detail)) || ('HTTP ' + r.status));
            }
            return d;
        });
    }
    function groesse(b) {
        var n = Number(b) || 0;
        if (n < 1024) return n + ' B';
        if (n < 1024 * 1024) return (n / 1024).toFixed(0) + ' KB';
        if (n < 1024 * 1024 * 1024) return (n / 1024 / 1024).toFixed(1).replace('.', ',') + ' MB';
        return (n / 1024 / 1024 / 1024).toFixed(2).replace('.', ',') + ' GB';
    }
    function datum(ts) {
        if (!ts) return '–';
        try { return new Date(ts * 1000).toLocaleString(); } catch (e) { return '–'; }
    }

    var Admin = {
        _gebunden: false,
        _daten: null,

        onShow: function () { this._binden(); return this.laden(); },

        _binden: function () {
            if (this._gebunden) return;
            this._gebunden = true;
            var self = this;
            var rs = $('muadm-repo-save');
            if (rs) rs.addEventListener('click', function () { self.repoSpeichern(); });
            var neu = $('muadm-neu-laden');
            if (neu) neu.addEventListener('click', function () { self.laden(); });
            var box = $('muadm-liste');
            if (box) box.addEventListener('click', function (ev) {
                var b = ev.target.closest ? ev.target.closest('button[data-loeschen]') : null;
                if (b) self.loeschen(b.getAttribute('data-loeschen'), b.getAttribute('data-name') || '');
            });
            document.addEventListener('jarvis-lang-changed', function () {
                if (self._daten) self._zeichnen();
            });
        },

        laden: function () {
            var self = this;
            status(t('muadm.loading', 'Wird geladen …'));
            return fetch('/api/admin/muster/analysen', { headers: kopf() })
                .then(antwort)
                .then(function (d) { self._daten = d; self._zeichnen(); status(''); return true; })
                .catch(function (e) { status(e.message, 'error'); return false; });
        },

        _zeichnen: function () {
            var d = this._daten || {};
            var aus = $('muadm-skill-aus');
            if (aus) aus.style.display = d.skill_aktiv ? 'none' : '';
            // Das Feld nur fuellen, solange es nicht gerade bearbeitet wird.
            var rh = $('muadm-repo-hosts');
            if (rh && document.activeElement !== rh) rh.value = (d.repo_hosts || []).join('\n');

            var liste = d.analysen || [];
            var box = $('muadm-liste');
            if (!box) return;
            var summe = liste.reduce(function (s, a) { return s + (Number(a.groesse) || 0); }, 0);
            var sum = $('muadm-summe');
            if (sum) sum.textContent = liste.length
                ? t('muadm.sum', '{n} Analysen, zusammen {g}', { n: liste.length, g: groesse(summe) }) : '';
            if (!liste.length) {
                box.innerHTML = '<p class="kb-hint">' + esc(t('muadm.empty', 'Noch keine Analyse angelegt.')) + '</p>';
                return;
            }
            var zeilen = liste.map(function (a) {
                var l = a.lauf || {};
                var stand = l.laeuft
                    ? '<span class="jv-pkg-spin" aria-hidden="true"></span> ' + esc(t('muadm.running', 'läuft gerade'))
                    : l.ende ? esc(datum(l.ende)) + (l.fehler ? ' · ' + esc(t('muadm.failed', 'mit Fehler')) : '')
                    : esc(t('muadm.never', 'noch nie'));
                var loesch = l.laeuft ? '' :
                    '<button type="button" class="muadm-del" data-loeschen="' + esc(a.id) + '" data-name="' + esc(a.name)
                    + '" title="' + esc(t('common.delete', 'Löschen')) + '" aria-label="'
                    + esc(t('common.delete', 'Löschen')) + '">' + window.JarvisIcons.trash() + '</button>';
                return '<tr><td>' + esc(a.name) + '</td><td>' + esc(a.besitzer) + '</td>'
                    + '<td class="muadm-zahl">' + (a.quellen || 0) + '</td>'
                    + '<td class="muadm-zahl">' + (Number(a.dokumente) || 0).toLocaleString() + '</td>'
                    + '<td class="muadm-zahl">' + esc(groesse(a.groesse)) + '</td>'
                    + '<td>' + stand + '</td><td>' + esc(datum(a.geaendert)) + '</td>'
                    + '<td class="muadm-akt">' + loesch + '</td></tr>';
            }).join('');
            box.innerHTML = '<div class="muadm-tab-wrap"><table class="audit-table muadm-tab"><thead><tr>'
                + '<th>' + esc(t('muadm.c_name', 'Analyse')) + '</th>'
                + '<th>' + esc(t('muadm.c_owner', 'Ersteller')) + '</th>'
                + '<th>' + esc(t('muadm.c_sources', 'Quellen')) + '</th>'
                + '<th>' + esc(t('muadm.c_docs', 'Dokumente')) + '</th>'
                + '<th>' + esc(t('muadm.c_size', 'Platz')) + '</th>'
                + '<th>' + esc(t('muadm.c_run', 'Letzter Lauf')) + '</th>'
                + '<th>' + esc(t('muadm.c_changed', 'Geändert')) + '</th>'
                + '<th></th></tr></thead><tbody>' + zeilen + '</tbody></table></div>';
        },

        repoSpeichern: function () {
            var self = this;
            var rh = $('muadm-repo-hosts');
            status(t('muadm.saving', 'Wird gespeichert …'), '', 'muadm-repo-status');
            return fetch('/api/admin/muster/einstellungen', {
                method: 'PUT', headers: kopf({ 'Content-Type': 'application/json' }),
                body: JSON.stringify({ repo_hosts: rh ? rh.value : '' })
            }).then(antwort).then(function (d) {
                if (rh) rh.value = (d.repo_hosts || []).join('\n');
                if (self._daten) self._daten.repo_hosts = d.repo_hosts || [];
                status((d.repo_hosts || []).length ? t('muadm.saved', 'Gespeichert.')
                    : t('muadm.repo_off', 'Gespeichert – der Abruf von Repositories ist aus.'), 'ok', 'muadm-repo-status');
            }).catch(function (e) { status(e.message, 'error', 'muadm-repo-status'); });
        },

        loeschen: function (aid, name) {
            var self = this;
            if (!aid) return Promise.resolve();
            if (!window.confirm(t('muadm.confirm_del',
                'Analyse „{n}“ samt allen abgelegten Quellen und Befunden endgültig löschen?', { n: name }))) {
                return Promise.resolve();
            }
            status(t('muadm.deleting', 'Wird gelöscht …'));
            return fetch('/api/admin/muster/analysen/' + encodeURIComponent(aid),
                         { method: 'DELETE', headers: kopf() })
                .then(antwort)
                .then(function () { return self.laden(); })
                .then(function (ok) { if (ok) status(t('muadm.deleted', 'Gelöscht.'), 'ok'); })
                .catch(function (e) { status(e.message, 'error'); });
        },
    };

    window.MusterAdmin = Admin;
})();
