/* Versions-/Update-Widget – gemeinsam fuer index.html und chat.html.
   Erwartet im DOM: #version-pill, #update-dropdown, #update-badge,
   #update-version, #upd-body, #upd-close. i18n via window.t.
   Token-Quelle: window.authToken oder einer der bekannten localStorage-Keys.
   API: window.JarvisUpdateWidget.init() – idempotent. */
(function () {
    'use strict';

    function token() {
        return window.authToken
            || window.JarvisSitzung.token()
            || window.JarvisSitzung.token()
            || window.JarvisSitzung.token()
            || '';
    }
    function auth() { return { 'Authorization': 'Bearer ' + token() }; }
    function T(key, repl) {
        var s = (window.t ? window.t(key) : key) || key;
        if (repl) Object.keys(repl).forEach(function (k) { s = s.replace('{' + k + '}', repl[k]); });
        return s;
    }
    function esc(s) {
        return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    }

    var widget, dropdown, badge, verEl, body;

    /* Fusszeile des Popups – wird bei Bedarf selbst erzeugt.
       BEWUSST nicht im Markup: dann wirkt der Fix auch auf einer Installation,
       deren portal.html noch nicht neu ausgerollt ist (die Pill ist eine
       Admin-Anzeige, ein halb aktualisierter Stand darf sie nicht brechen). */
    function foot() {
        if (!dropdown) return null;
        var f = document.getElementById('upd-foot');
        if (!f) {
            f = document.createElement('div');
            f.id = 'upd-foot';
            f.className = 'update-dropdown-foot';
            dropdown.appendChild(f);
        }
        return f;
    }
    var _open = false, _timer = null, _inited = false;
    // Nachfrage offener Seiten; der Dienst puffert, also kein git fetch je Tab.
    var NACHFRAGE_MS = 5 * 60 * 1000;
    // _zuletzt: Zeit der letzten Anfrage. _folge/_gezeichnet: eine Antwort,
    // die nach einer spaeter gestellten eintrifft, zeichnet nicht mehr –
    // sonst ueberschriebe ein langsamer Pufferabruf das frische Ergebnis.
    var _zuletzt = 0, _folge = 0, _gezeichnet = 0;
    // 'status' = Update-Zustand, 'verlauf' = Aenderungsverlauf. Die periodische
    // Pruefung darf den Verlauf nicht unter dem Leser wegziehen.
    var _ansicht = 'status', _verlaufLimit = 50;
    // _laeuft: ein Update wird gerade eingespielt. Seit 2026-12-07 ist das
    // Popup schon beim Laden der Seite gefuellt (gepufferter Stand), open()
    // fragt dann frisch nach (git fetch, Sekunden). Wer in dieser Zeit
    // "Update" klickte, startete es - und die eintreffende frische Antwort
    // zeichnete Fusszeile und Hinweis neu: Knopf wieder aktiv, Kreis und
    // "wird eingespielt" weg. Gemeldet als "muss 2x geklickt werden".
    var _laeuft = false;

    function init() {
        widget = document.getElementById('version-pill');
        dropdown = document.getElementById('update-dropdown');
        badge = document.getElementById('update-badge');
        verEl = document.getElementById('update-version');
        body = document.getElementById('upd-body');
        if (!widget || _inited) return;
        _inited = true;
        widget.addEventListener('click', toggle);
        var closeBtn = document.getElementById('upd-close');
        if (closeBtn) closeBtn.addEventListener('click', close);
        document.addEventListener('click', function (e) {
            if (_open && !widget.contains(e.target) && !(dropdown && dropdown.contains(e.target))) close();
        });
        // Die Pille steht seit 2026-11-16 auf JEDER Seite (kopfzeile.js).
        // Der gemerkte Stand wird sofort gezeichnet (kein Flackern), gefragt
        // wird TROTZDEM: bis 2026-12-07 galt ein Merker 15 min als Antwort und
        // offene Seiten fragten alle 30 min – nach Update, DEV-Reset oder Push
        // blieb die Pille so lange auf dem alten Stand (gemeldet: „wird nicht
        // mehr zuverlaessig gruen oder rot“). Den git-Server haelt jetzt der
        // Puffer im Dienst fern (update_manager.status_gepuffert).
        var g = gemerkt();
        if (g) pille(g);
        check(false);
        _timer = setInterval(function () { check(false); }, NACHFRAGE_MS);
        // Zurueck im Tab: ein Hintergrund-Tab drosselt Zeitgeber, der Stand
        // kann deutlich aelter sein als NACHFRAGE_MS.
        document.addEventListener('visibilitychange', function () {
            if (document.visibilityState === 'visible' && Date.now() - _zuletzt > 60 * 1000) check(false);
        });
    }

    // Gemerkter Stand fuer die Pille – null, wenn keiner oder zu alt.
    var FRISCH_MS = 15 * 60 * 1000;
    function gemerkt() {
        var g = window.JarvisKopf ? window.JarvisKopf.gemerkt('update') : null;
        if (!g || typeof g.zeit !== 'number') return null;
        var alter = Date.now() - g.zeit;
        return (alter >= 0 && alter < FRISCH_MS) ? g : null;
    }
    function merken(d) {
        if (!window.JarvisKopf) return;
        window.JarvisKopf.merke('update', {
            jarvis_version: d.jarvis_version, has_update: !!d.has_update,
            commits_behind: d.commits_behind, ok: !!d.ok,
            zeit: Date.now()
        });
        if (d.jarvis_version) window.JarvisKopf.merke('version', d.jarvis_version);
    }

    function toggle() { _open ? close() : open(); }
    function open() {
        _open = true; _ansicht = 'status';
        if (dropdown) dropdown.classList.remove('hidden');
        check(true);
    }
    function close() { _open = false; if (dropdown) dropdown.classList.add('hidden'); }

    // frisch=true: am Puffer vorbei (Popup offen, Knopf „Erneut pruefen“).
    function check(frisch) {
        var nr = ++_folge;
        _zuletzt = Date.now();
        fetch('/api/update/status' + (frisch ? '?frisch=1' : ''), { headers: auth() })
            .then(function (r) { return r.ok ? r.json() : null; })
            .then(function (d) {
                if (!d || nr < _gezeichnet) return;
                _gezeichnet = nr;
                render(d);
            })
            .catch(function () {});
    }

    function render(d) {
        pille(d);
        merken(d);
        if (!body || _ansicht === 'verlauf') return;
        fetch('/api/update/settings', { headers: auth() })
            .then(function (r) { return r.json(); })
            .then(function (s) { buildBody(d, s.auto_update_schedule || 'never'); })
            .catch(function () { buildBody(d, 'never'); });
    }

    // Nur die Pille (Version, Farbe, Badge) – ohne Popup-Inhalt.
    function pille(d) {
        if (verEl) verEl.textContent = 'v' + (d.jarvis_version || '?');
        if (badge) {
            badge.style.display = d.has_update ? 'inline' : 'none';
            badge.className = 'update-badge' + (d.has_update ? ' has-update' : '');
            badge.title = d.has_update ? T('update.badge_title', { n: d.commits_behind }) : '';
        }
        if (widget) {
            widget.classList.toggle('has-update', !!d.has_update);
            // gruen nur bei bestaetigtem 'aktuell' (ok + kein Update); bei Fehler neutral
            widget.classList.toggle('up-to-date', !d.has_update && !!d.ok);
            widget.title = d.has_update
                ? T('update.widget_title_avail', { n: d.commits_behind })
                : T('update.widget_title_ok');
        }
    }

    function buildBody(d, schedule) {
        if (!body || _laeuft) return;
        var statusDot = d.has_update ? 'pending' : (d.ok ? 'ok' : 'error');
        var statusText = d.has_update
            ? (d.commits_behind === 1
                ? T('update.commits_singular', { n: d.commits_behind })
                : T('update.commits_plural', { n: d.commits_behind }))
            : (d.ok ? T('update.status_ok') : T('update.status_error', { msg: d.error || '?' }));

        // Je Commit Betreff und ein Satz Beschreibung (aus "Kurz:" im
        // Commit-Text, sonst dessen erster Satz; leer = keine Zeile).
        var commitsHtml = '';
        if (d.recent_commits && d.recent_commits.length) {
            commitsHtml = '<div class="upd-commit-list">' + d.recent_commits.map(function (c) {
                var desc = c.beschreibung
                    ? '<span class="upd-commit-desc">' + esc(c.beschreibung) + '</span>' : '';
                return '<div class="upd-commit"><span class="upd-commit-hash">' + esc(c.hash) + '</span>'
                    + '<span class="upd-commit-text"><span class="upd-commit-msg">' + esc(c.message) + '</span>'
                    + desc + '</span>'
                    + '<span class="upd-commit-date">' + esc(c.date) + '</span></div>';
            }).join('')
                // Gekuerzte Liste beziffern - sonst sieht sie vollstaendig aus.
                + (d.commits_weitere > 0
                    ? '<div class="upd-commit-weitere">' + esc(T('update.weitere', { n: d.commits_weitere })) + '</div>'
                    : '')
                + '</div>';
        }

        var btnHtml = d.has_update
            ? '<button id="upd-apply-btn" class="kb-btn-action">' + T('update.apply_btn') + '</button>'
            : '<button id="upd-check-btn" class="kb-btn-secondary" style="font-size:.78rem;">' + T('update.check_btn') + '</button>';

        // NUR Zustand und Commit-Liste scrollen mit ...
        body.innerHTML =
            '<div class="upd-status-row"><span class="upd-dot ' + statusDot + '"></span>'
            + '<span style="font-size:.82rem;color:var(--text-primary);">' + esc(statusText) + '</span></div>'
            + '<div style="display:flex;justify-content:space-between;font-size:.75rem;color:var(--text-secondary);">'
            + '<span>' + T('update.current') + ' <code style="color:var(--accent);">' + esc(d.current_hash || '?') + '</code></span>'
            + '<span>' + T('update.branch') + ' <code style="color:var(--text-secondary);">' + esc(d.branch || 'master') + '</code></span></div>'
            + commitsHtml;

        // ... Aktion und Einstellung stehen FEST unten. Eine Liste kann beliebig
        // lang werden; der Knopf darf davon nicht weggeschoben werden.
        var f = foot();
        if (f) f.innerHTML = btnHtml
            + '<button id="upd-verlauf-btn" class="kb-btn-secondary" style="font-size:.78rem;">'
            + esc(T('update.verlauf_btn')) + '</button>'
            + '<div class="upd-auto-row"><span class="upd-auto-label">' + T('update.auto_label') + '</span>'
            + '<select id="upd-schedule" class="upd-schedule-select">'
            + '<option value="never"' + (schedule === 'never' ? ' selected' : '') + '>' + T('update.sched_never') + '</option>'
            + '<option value="daily"' + (schedule === 'daily' ? ' selected' : '') + '>' + T('update.sched_daily') + '</option>'
            + '<option value="weekly"' + (schedule === 'weekly' ? ' selected' : '') + '>' + T('update.sched_weekly') + '</option>'
            + '</select></div>';

        var applyBtn = document.getElementById('upd-apply-btn');
        if (applyBtn) applyBtn.addEventListener('click', applyUpdate);
        var checkBtn = document.getElementById('upd-check-btn');
        if (checkBtn) checkBtn.addEventListener('click', function () { check(true); });
        var sched = document.getElementById('upd-schedule');
        if (sched) sched.addEventListener('change', function (e) { saveSchedule(e.target.value); });
        var verlaufBtn = document.getElementById('upd-verlauf-btn');
        if (verlaufBtn) verlaufBtn.addEventListener('click', function (e) {
            // Die Ansicht ersetzt den Knopf sofort; ohne stopPropagation saehe der
            // Dokument-Klick ein abgehaengtes Ziel und schloesse das Popup.
            e.stopPropagation();
            _verlaufLimit = 50;
            zeigeVerlauf();
        });
    }

    /* Aenderungsverlauf: die letzten Commits, auch die schon eingespielten.
       Die Liste "ausstehend" oben ist auf einem aktuellen Server leer – ohne
       diese Ansicht waren die bisherigen Aenderungen nirgends einsehbar. */
    function zeigeVerlauf() {
        if (!body || _laeuft) return;
        _ansicht = 'verlauf';
        body.innerHTML = '<p class="kb-hint" style="margin:0;">' + esc(T('update.verlauf_laedt')) + '</p>';
        var f = foot();
        if (f) {
            f.innerHTML = '<button id="upd-zurueck-btn" class="kb-btn-secondary" style="font-size:.78rem;">'
                + esc(T('update.verlauf_zurueck')) + '</button>';
            document.getElementById('upd-zurueck-btn').addEventListener('click', function (e) {
                e.stopPropagation();
                _ansicht = 'status';
                if (body) body.innerHTML = '<p class="kb-hint" style="margin:0;">' + esc(T('update.verlauf_laedt')) + '</p>';
                check(false);
            });
        }
        fetch('/api/update/verlauf?limit=' + _verlaufLimit, { headers: auth() })
            .then(function (r) { return r.ok ? r.json() : { ok: false, error: 'HTTP ' + r.status }; })
            .then(function (d) { if (_ansicht === 'verlauf') renderVerlauf(d || {}); })
            .catch(function () {
                if (_ansicht === 'verlauf') renderVerlauf({ ok: false, error: T('update.unknown_error') });
            });
    }

    function renderVerlauf(d) {
        if (!body) return;
        if (!d.ok) {
            // Ein Fehler bleibt stehen und nennt den Grund.
            body.innerHTML = '<p class="kb-hint" style="margin:0;color:var(--danger);white-space:pre-wrap;">'
                + esc(T('update.verlauf_fehler', { msg: d.error || '?' })) + '</p>';
            return;
        }
        var commits = d.commits || [];
        var offen = commits.filter(function (c) { return !c.eingespielt; }).length;
        var kopf = offen
            ? T('update.verlauf_kopf_offen', { n: commits.length, m: offen })
            : T('update.verlauf_kopf', { n: commits.length });
        var web = d.web || '';
        var liste = commits.map(function (c) {
            // Hash als Link auf GitHub, wenn die Ablage dort liegt
            var hash = web
                ? '<a class="upd-commit-hash" href="' + esc(web + '/commit/' + c.hash_voll)
                    + '" target="_blank" rel="noopener noreferrer" title="' + esc(T('update.verlauf_github')) + '">'
                    + esc(c.hash) + '</a>'
                : '<span class="upd-commit-hash">' + esc(c.hash) + '</span>';
            var marke = c.eingespielt ? ''
                : ' <span class="upd-commit-offen">' + esc(T('update.verlauf_ausstehend')) + '</span>';
            var desc = c.beschreibung
                ? '<span class="upd-commit-desc">' + esc(c.beschreibung) + '</span>' : '';
            return '<div class="upd-commit' + (c.eingespielt ? '' : ' ist-offen') + '">' + hash
                + '<span class="upd-commit-text"><span class="upd-commit-msg">' + esc(c.message) + marke + '</span>'
                + desc + '</span>'
                + '<span class="upd-commit-date">' + esc(c.date) + '</span></div>';
        }).join('');
        var mehr = '';
        if (d.weitere > 0) {
            mehr = '<div class="upd-commit-weitere">' + esc(T('update.weitere', { n: d.weitere })) + '</div>'
                + (_verlaufLimit < 200
                    ? '<button id="upd-mehr-btn" class="kb-btn-secondary" style="font-size:.75rem;">'
                        + esc(T('update.verlauf_mehr')) + '</button>' : '');
        }
        body.innerHTML = '<div class="upd-status-row"><span style="font-size:.82rem;color:var(--text-primary);">'
            + esc(kopf) + '</span></div>'
            + (commits.length ? '<div class="upd-commit-list">' + liste + '</div>' : '')
            + mehr;
        var mehrBtn = document.getElementById('upd-mehr-btn');
        if (mehrBtn) mehrBtn.addEventListener('click', function (e) {
            e.stopPropagation();
            _verlaufLimit = Math.min(200, _verlaufLimit + 50);
            zeigeVerlauf();
        });
    }

    function applyUpdate() {
        // Der gemerkte Stand ist nach dem Update falsch (alte Version, rote
        // Pille) – verwerfen, damit die naechste Seite neu fragt.
        if (window.JarvisKopf) window.JarvisKopf.merke('update', null);
        if (_laeuft) return;
        _laeuft = true;
        var btn = document.getElementById('upd-apply-btn');
        if (btn) { btn.disabled = true; btn.textContent = T('update.applying'); }
        kreiselZeigen(btn);
        if (body) {
            var info = document.createElement('p');
            info.className = 'kb-hint';
            info.style.cssText = 'margin:0;color:var(--warning);';
            info.textContent = T('update.in_progress');
            body.prepend(info); body.scrollTop = 0;
        }
        fetch('/api/update/apply', { method: 'POST', headers: auth() })
            .then(function (r) { return r.json(); })
            .then(function (d) {
                if (d.ok) {
                    if (body) body.innerHTML = '<p style="color:var(--success);font-size:.85rem;">' + T('update.success') + '</p>';
                    // Fusszeile leeren: ein Knopf "Update anwenden" unter der
                    // Erfolgsmeldung waere eine Aufforderung ins Leere.
                    var _f = document.getElementById('upd-foot');
                    if (_f) _f.innerHTML = '';
                    // Nacharbeit (lokale Aenderungen nicht zurueckgespielt): der
                    // Hinweis muss stehen bleiben - also KEIN automatisches Neuladen.
                    var na = d.nacharbeit;
                    if (na && body) {
                        var w = document.createElement('p');
                        w.className = 'kb-hint';
                        w.style.cssText = 'color:var(--warning);white-space:pre-wrap;word-break:break-word;';
                        w.textContent = T('update.nacharbeit', { dateien: (na.dateien || []).join('\n') });
                        body.appendChild(w);
                    } else {
                        setTimeout(function () { window.location.reload(); }, 5000);
                    }
                } else {
                    if (body) {
                        var err = document.createElement('p');
                        err.className = 'kb-hint';
                        err.style.cssText = 'color:var(--danger);white-space:pre-wrap;word-break:break-word;';
                        err.textContent = T('update.error', { msg: d.error || d.detail || T('update.unknown_error') });
                        body.prepend(err); body.scrollTop = 0;
                    }
                    _laeuft = false;
                    kreiselEntfernen();
                    if (btn) { btn.disabled = false; btn.textContent = T('update.apply_btn'); }
                }
            })
            .catch(function () {
                _laeuft = false;
                kreiselEntfernen();
                if (btn) { btn.disabled = false; btn.textContent = T('update.apply_btn'); }
            });
    }

    /* Laufender Vorgang = drehender Kreis (Vereinbarung), hier rot und LINKS
       neben dem Knopf. Die Fusszeile stapelt senkrecht - deshalb kommen Kreis
       und Knopf gemeinsam in eine Zeile. */
    function kreiselZeigen(btn) {
        if (!btn || !btn.parentNode || document.getElementById('upd-apply-zeile')) return;
        var zeile = document.createElement('div');
        zeile.id = 'upd-apply-zeile';
        zeile.className = 'upd-apply-zeile';
        var kreis = document.createElement('span');
        kreis.className = 'jv-pkg-spin ist-rot';
        kreis.setAttribute('aria-hidden', 'true');
        btn.parentNode.insertBefore(zeile, btn);
        zeile.appendChild(kreis);
        zeile.appendChild(btn);
    }

    function kreiselEntfernen() {
        var zeile = document.getElementById('upd-apply-zeile');
        if (!zeile) return;
        var btn = document.getElementById('upd-apply-btn');
        if (btn) zeile.parentNode.insertBefore(btn, zeile);
        zeile.parentNode.removeChild(zeile);
    }

    function saveSchedule(val) {
        fetch('/api/update/settings', {
            method: 'POST',
            headers: Object.assign(auth(), { 'Content-Type': 'application/json' }),
            body: JSON.stringify({ auto_update_schedule: val })
        }).catch(function () {});
    }

    window.JarvisUpdateWidget = { init: init };
})();
