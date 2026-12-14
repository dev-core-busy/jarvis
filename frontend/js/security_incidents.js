/* Sicherheitsschicht – Einstellungen (Sicherheitsvorfälle) + Sperr-Bildschirm
   - Verwaltung im Tab Einstellungen → Sicherheit: Schicht/Heuristik/LLM schalten,
     gesperrte Konten anzeigen, Protokoll einsehen, freischalten (nur lokal).
   - Sperr-Bildschirm für betroffene Nutzer nach dem Login (Hinweis + Protokoll).
   i18n via window.t(), Branding über CSS-Variablen (keine harten Farben). */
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
    // Statuspunkt statt farbiger Kreis-Emojis (Code-Review 2026-10-07: sie
    // rendern je System farbig oder als grauer Kasten und folgen keinem Thema).
    function _P(art) {
        return '<span class="jv-punkt jv-punkt-' + art + '" aria-hidden="true"></span> ';
    }
    // Drehender Kreis vor JEDEM "laeuft gerade"/"wird ..." – die Vereinbarung fuer
    // laufende Vorgaenge (gemeldet 2026-11-25: "Die Prüfung läuft gerade" stand mit
    // einem Warn-Punkt da). Dieselbe Gestalt wie im Paketfenster (.jv-pkg-spin in
    // theme.css, auf jeder Seite geladen). Ein Punkt sagt "Zustand", der Kreis "es
    // passiert gerade etwas".
    function _kreisel() {
        return '<span class="jv-pkg-spin" aria-hidden="true"></span>';
    }

    function T(key, def) {
        var v = (window.t && window.t(key) !== key ? window.t(key) : null) || def;
        // {marke} wie in bestaetigung.js einsetzen – sonst stuende der
        // Platzhalter woertlich im Text. Nur bei Zeichenketten: ein fehlender
        // Text bleibt, was er war (undefined), statt zu "undefined" zu werden.
        if (typeof v !== 'string' || v.indexOf('{marke}') < 0) return v;
        var marke = 'Jarvis';
        try { if (window.jarvisMarke) marke = window.jarvisMarke() || marke; }
        catch (e) { /* Rueckfall bleibt */ }
        return v.split('{marke}').join(marke);
    }
    function fmtTs(ts) {
        try { return new Date((ts || 0) * 1000).toLocaleString(({ en: 'en-GB', fr: 'fr-FR', nl: 'nl-NL' }[window._lang] || 'de-DE')); }
        catch (e) { return '' + ts; }
    }
    function chanLabel(ch) {
        return T('security.ch_' + ch, ch === 'chat' ? 'Chat' : ch === 'support' ? 'Support'
            : ch === 'whatsapp' ? 'WhatsApp' : (ch || '–'));
    }

    // Automatische/interne Wartungs- & Status-Ops (UI-Polls, Bildschirm-Entsperrung,
    // VNC-Neustart) – ohne forensischen Wert, aus Liste UND Audit-Anzeige ausblenden
    // (blendet auch bereits protokollierte Alt-Einträge aus).
    var HIDE_OPS = { 'sandbox_status': 1, 'egress_status': 1, 'unlock_screen': 1, 'vnc_restart': 1 };

    var Mgr = {
        _bound: false,
        _auditCache: null,   // zwischengespeicherte Audit-Einträge (pro loadBroker geleert)

        // ── Einstellungen ───────────────────────────────────────────────
        onShow: function () { this._bind(); this._gezeigt = true; this.load(); },
        // Nur der Teil, der im Reiter "KI & System" gebraucht wird (der
        // Update-Schalter liegt dort). _bind() ist idempotent (this._bound).
        onShowUnattended: function () { this._bind(); this._unattGezeigt = true; this.loadUnattended(false); this.loadCve(); this.loadUpdates(); },
        // Internet-Sperre (Egress) – liegt seit 2026-11-28 unter KI & System ->
        // Firewall, nicht mehr im Sicherheits-Reiter. Status ohne Live-Test (schnell).
        onShowFirewall: function () { this._bind(); this._fwGezeigt = true; this.loadEgress(false); },

        _bind: function () {
            if (this._bound) return;
            this._bound = true;
            // Sprachwechsel ohne Neuladen: alle Zustaende hier baut das Modul
            // aus t() zusammen, data-i18n erreicht sie nicht (gemeldet
            // 2026-11-26: bei FR blieben Sandbox-, Firewall- und Broker-Status
            // deutsch). Neu geladen wird nur, was schon einmal gezeigt war, ohne
            // Live-Test – und nur bei echtem Wechsel: applyLang() feuert das
            // Ereignis auch ohne.
            var sprache = window._lang;
            window.addEventListener('jarvis-lang-changed', function () {
                if (window._lang === sprache) return;
                sprache = window._lang;
                if (Mgr._gezeigt) Mgr.load();
                if (Mgr._unattGezeigt) { Mgr.loadUnattended(false); Mgr.loadCve(); Mgr.loadUpdates(); }
                if (Mgr._fwGezeigt) Mgr.loadEgress(false);
            });
            ['sec-guard-enabled', 'sec-guard-heuristic', 'sec-guard-llm'].forEach(function (id) {
                var el = $(id);
                if (el) el.addEventListener('change', function () { Mgr.saveConfig(); });
            });
            // Funktionsbeschreibungs-Popup (❓) + PDF-Druck
            var docBtn = $('sec-secdoc-btn');
            if (docBtn) docBtn.addEventListener('click', function () { Mgr._showDoc(true); });
            var docClose = $('sec-secdoc-close');
            if (docClose) docClose.addEventListener('click', function () { Mgr._showDoc(false); });
            var docModal = $('sec-secdoc-modal');
            var docPdf = $('sec-secdoc-pdf');
            if (docPdf) docPdf.addEventListener('click', function () {
                document.body.classList.add('printing-secdoc');
                var cleanup = function () {
                    document.body.classList.remove('printing-secdoc');
                    window.removeEventListener('afterprint', cleanup);
                };
                window.addEventListener('afterprint', cleanup);
                try { window.print(); } catch (e) { cleanup(); }
            });
            document.addEventListener('keydown', function (e) {
                if (e.key === 'Escape' && docModal && docModal.classList.contains('open')) Mgr._showDoc(false);
            });
            // Firewall-Funktionsanalyse-Popup (❓)
            var fwBtn = $('sec-fwdoc-btn');
            if (fwBtn) fwBtn.addEventListener('click', function () { Mgr._showFwDoc(true); });
            var fwClose = $('sec-fwdoc-close');
            if (fwClose) fwClose.addEventListener('click', function () { Mgr._showFwDoc(false); });
            var fwModal = $('sec-fwdoc-modal');
            var fwPdf = $('sec-fwdoc-pdf');
            if (fwPdf) fwPdf.addEventListener('click', function () {
                document.body.classList.add('printing-fwdoc');
                var cleanup = function () {
                    document.body.classList.remove('printing-fwdoc');
                    window.removeEventListener('afterprint', cleanup);
                };
                window.addEventListener('afterprint', cleanup);
                try { window.print(); } catch (e) { cleanup(); }
            });
            document.addEventListener('keydown', function (e) {
                if (e.key === 'Escape' && fwModal && fwModal.classList.contains('open')) Mgr._showFwDoc(false);
            });

            // Internet-Egress-Sperre: Schalter (an/aus), Reparieren, Live-Pruefung
            Mgr._schalterBinden('sec-egress-an', function (an) { Mgr.schaltenEgress(an); });
            var egSetup = $('sec-egress-setup');
            if (egSetup) egSetup.addEventListener('click', function () { Mgr.setupEgress(); });
            var egVerify = $('sec-egress-verify');
            if (egVerify) egVerify.addEventListener('click', function () { Mgr.loadEgress(true); });
            // OS-Sandbox: Aktivieren / Isolation testen. Ein "Deaktivieren" gibt
            // es seit BSI H10 nicht mehr – die Sandbox ist Pflicht.
            var sbSetup = $('sec-sandbox-setup');
            if (sbSetup) sbSetup.addEventListener('click', function () { Mgr.setupSandbox(); });
            var sbVerify = $('sec-sandbox-verify');
            if (sbVerify) sbVerify.addEventListener('click', function () { Mgr.loadSandbox(true); });
            var sbAdm = $('sec-sandbox-admins');
            if (sbAdm) sbAdm.addEventListener('change', function () {
                Mgr.saveSandboxCfg({ auch_admins: !!sbAdm.checked });
            });
            var sbSave = $('sec-sandbox-save');
            if (sbSave) sbSave.addEventListener('click', function () {
                Mgr.saveSandboxCfg({
                    speicher_mb: parseInt(($('sec-sandbox-mem') || {}).value, 10),
                    prozesse: parseInt(($('sec-sandbox-tasks') || {}).value, 10),
                    cpu_prozent: parseInt(($('sec-sandbox-cpu') || {}).value, 10)
                });
            });
            // Automatische Sicherheitsupdates: Schalter (an/aus), Reparieren, Trockenlauf
            Mgr._schalterBinden('sec-unatt-an', function (an) { Mgr.schaltenUnattended(an); });
            var uuSetup = $('sec-unatt-setup');
            if (uuSetup) uuSetup.addEventListener('click', function () { Mgr.setupUnattended(); });
            var uuVerify = $('sec-unatt-verify');
            if (uuVerify) uuVerify.addEventListener('click', function () { Mgr.loadUnattended(true); });
            // Manueller Lauf (Dreieck): spielt die Sicherheitsupdates sofort ein
            var uuJetzt = $('sec-unatt-jetzt');
            if (uuJetzt) {
                if (window.JarvisIcons) uuJetzt.innerHTML = JarvisIcons.play();
                uuJetzt.addEventListener('click', function () { Mgr.jetztUnattended(); });
            }
            // Offene Paket-Updates und AIDE-Abgleich
            var updEin = $('sec-upd-einspielen');
            if (updEin) updEin.addEventListener('click', function () { Mgr.einspielenUpdates(); });
            var updNeu = $('sec-upd-neu');
            if (updNeu) updNeu.addEventListener('click', function () { Mgr.loadUpdates(); });
            var updNs = $('sec-upd-neustart');
            if (updNs) updNs.addEventListener('click', function (e) {
                var b = e.target.closest ? e.target.closest('button[data-dienst]') : null;
                if (b) Mgr.neustartDienst(b.getAttribute('data-dienst'));
            });
            var aidePr = $('sec-aide-pruefen');
            if (aidePr) aidePr.addEventListener('click', function () { Mgr.aidePruefen(); });
            var aideUe = $('sec-aide-uebernehmen');
            if (aideUe) aideUe.addEventListener('click', function () { Mgr.aideUebernehmen(); });
            // Nur auf 'change' hoeren – das <label> schaltet selbst um
            var aideAn = $('sec-aide-an');
            if (aideAn) aideAn.addEventListener('change', function () { Mgr.aideSchalten(aideAn.checked); });
            // Einzeluebernahme: die Zeilen entstehen bei jedem Laden neu, also am Behaelter
            var aideListe = $('sec-aide-liste');
            if (aideListe) aideListe.addEventListener('click', function (ev) {
                var b = ev.target && ev.target.closest ? ev.target.closest('button[data-aide-eintrag]') : null;
                if (b && !b.disabled) Mgr.aideEintragUebernehmen(b.getAttribute('data-aide-eintrag'), b);
            });
            // Sicherheitsluecken-Pruefung: Vorgaben speichern
            var cveSave = $('cve-speichern');
            if (cveSave) cveSave.addEventListener('click', function () { Mgr.saveCve(); });
            // Erinnerungs-Freigaben (Messenger): speichern / neu laden
            var remSave = $('sec-rem-save');
            if (remSave) remSave.addEventListener('click', function () { Mgr.saveReminders(); });
            var remRef = $('sec-rem-refresh');
            if (remRef) remRef.addEventListener('click', function () { Mgr.loadReminders(); });
            // Root-Broker: Freigabeliste aktualisieren / Audit-Log
            var brRefresh = $('sec-broker-refresh');
            if (brRefresh) brRefresh.addEventListener('click', function () { Mgr.loadBroker(); });
            // Root-Broker: Betriebsart per Schalter umschalten (getrennt <-> Alt-Betrieb)
            Mgr._schalterBinden('sec-broker-an', function (an) {
                if (an) Mgr.setupBrokerMode(); else Mgr.teardownBrokerMode();
            });
            var brAudit = $('sec-broker-audit-btn');
            if (brAudit) brAudit.addEventListener('click', function () { Mgr.toggleBrokerAudit(); });
            // Root-Broker-Funktionsanalyse-Popup (❓) + PDF-Druck
            var brkBtn = $('sec-brkdoc-btn');
            if (brkBtn) brkBtn.addEventListener('click', function () { Mgr._showBrkDoc(true); });
            var brkClose = $('sec-brkdoc-close');
            if (brkClose) brkClose.addEventListener('click', function () { Mgr._showBrkDoc(false); });
            var brkModal = $('sec-brkdoc-modal');
            var brkPdf = $('sec-brkdoc-pdf');
            if (brkPdf) brkPdf.addEventListener('click', function () {
                document.body.classList.add('printing-brkdoc');
                var cleanup = function () {
                    document.body.classList.remove('printing-brkdoc');
                    window.removeEventListener('afterprint', cleanup);
                };
                window.addEventListener('afterprint', cleanup);
                try { window.print(); } catch (e) { cleanup(); }
            });
            document.addEventListener('keydown', function (e) {
                if (e.key === 'Escape' && brkModal && brkModal.classList.contains('open')) Mgr._showBrkDoc(false);
            });
        },

        _showBrkDoc: function (show) {
            var m = $('sec-brkdoc-modal');
            if (m) m.classList.toggle('open', !!show);
        },

        _showDoc: function (show) {
            var m = $('sec-secdoc-modal');
            if (m) m.classList.toggle('open', !!show);
        },

        _showFwDoc: function (show) {
            var m = $('sec-fwdoc-modal');
            if (m) m.classList.toggle('open', !!show);
        },

        load: function () {
            fetch('/api/security/incidents', { headers: authHeaders() })
                .then(function (r) { return r.ok ? r.json() : null; })
                .then(function (d) {
                    if (!d || !d.ok) return;
                    if ($('sec-guard-enabled')) $('sec-guard-enabled').checked = !!d.enabled;
                    if ($('sec-guard-heuristic')) $('sec-guard-heuristic').checked = !!d.heuristic;
                    if ($('sec-guard-llm')) $('sec-guard-llm').checked = !!d.llm;
                    Mgr.renderBlocked(d.blocked || []);
                })
                .catch(function () {});
            // OS-Sandbox-Status
            Mgr.loadSandbox(false);
            // Ohne live=1: nur Zustand lesen, kein Trockenlauf (der dauert)
            Mgr.loadUnattended(false);
            // Letzte Zugriffs-Verstöße
            Mgr.loadViolations();
            // Die Internet-Egress-Sperre laedt seit 2026-11-28 onShowFirewall
            // (KI & System -> Firewall).
            // Root-Broker (Rechte-Trennung + Freigabeliste)
            Mgr.loadBroker();
            // Erinnerungs-Freigaben (Messenger-Absender)
            Mgr.loadReminders();
        },

        // ── Erinnerungs-Freigaben (Messenger) ───────────────────────────
        // Freigegebene Absender dürfen sich EINMALIGE Erinnerungen setzen –
        // reiner Nachrichtenversand, kein Agentenlauf (backend/reminders.py).
        loadReminders: function () {
            var ta = $('sec-rem-list'), st = $('sec-rem-status');
            if (!ta) return;
            // Abschnitt ist ausgeblendet, wenn kein Messenger-Skill aktiv ist
            // (app.js::updateReminderSectionVisibility) – dann auch nicht abfragen.
            // Wird ein Kanal eingeschaltet, ruft jene Funktion loadReminders() nach.
            var box = $('sec-sect-rem-box');
            if (box && box.style.display === 'none') return;
            fetch('/api/reminders/senders', { headers: authHeaders() })
                .then(function (r) { return r.ok ? r.json() : null; })
                .then(function (d) {
                    if (!d) { if (st) st.textContent = ''; return; }
                    // Ein gerade getippter Text darf nicht überschrieben werden.
                    if (document.activeElement !== ta) ta.value = (d.senders || []).join('\n');
                    if (st) {
                        var n = (d.senders || []).length;
                        st.textContent = n
                            ? (n + ' ' + T('security.reminders_count', 'freigegeben')
                               + ' · ' + T('security.reminders_limits', 'max.') + ' ' + d.max_open
                               + ' ' + T('security.reminders_open', 'offene Erinnerungen je Absender'))
                            : T('security.reminders_none', 'Keine Freigaben – niemand kann Erinnerungen setzen.');
                    }
                })
                .catch(function () {});
        },

        saveReminders: function () {
            var ta = $('sec-rem-list'), box = $('sec-rem-result'), btn = $('sec-rem-save');
            if (!ta) return;
            if (btn) btn.disabled = true;
            fetch('/api/reminders/senders', {
                method: 'POST',
                headers: authHeaders({ 'Content-Type': 'application/json' }),
                body: JSON.stringify({ senders: ta.value.split('\n') })
            })
                .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
                .then(function (res) {
                    var d = res.d || {};
                    var ok = res.ok && d.ok;
                    if (ok) ta.value = (d.senders || []).join('\n');
                    if (box) {
                        var msg = ok
                            ? '✓ ' + (d.senders || []).length + ' ' + T('security.reminders_saved', 'Absender freigegeben.')
                              + (d.dropped ? ' ' + d.dropped + ' ' + T('security.reminders_dropped', 'ungültige Zeile(n) verworfen.') : '')
                            : '✗ ' + esc(d.detail || d.error || T('security.reminders_failed', 'Speichern fehlgeschlagen.'));
                        box.style.display = 'block';
                        box.style.borderColor = ok ? 'rgba(var(--success-rgb),0.5)' : 'rgba(var(--danger-rgb),0.5)';
                        box.style.background = ok ? 'rgba(var(--success-rgb),0.10)' : 'rgba(var(--danger-rgb),0.10)';
                        box.innerHTML = msg;
                    }
                    Mgr.loadReminders();
                })
                .catch(function (e) {
                    if (box) {
                        box.style.display = 'block';
                        box.style.borderColor = 'rgba(var(--danger-rgb),0.5)';
                        box.style.background = 'rgba(var(--danger-rgb),0.10)';
                        box.innerHTML = '✗ ' + esc(String(e));
                    }
                })
                .finally(function () { if (btn) btn.disabled = false; });
        },

        // ── Root-Broker: Freigabeliste + Audit ──────────────────────────
        loadBroker: function () {
            this._auditCache = null;   // Audit neu laden, sobald wieder benötigt
            fetch('/api/broker/status', { headers: authHeaders() })
                .then(function (r) { return r.ok ? r.json() : null; })
                .then(function (d) { Mgr.renderBrokerStatus(d); })
                .catch(function () {});
            fetch('/api/broker/ops', { headers: authHeaders() })
                .then(function (r) { return r.ok ? r.json() : null; })
                .then(function (d) { Mgr.renderBrokerOps(d && d.ops ? d.ops : null); })
                .catch(function () { Mgr.renderBrokerOps(null); });
        },

        renderBrokerStatus: function (d) {
            var box = $('sec-broker-status');
            if (!box) return;
            if (!d || !d.ok) { box.innerHTML = ''; Mgr._schalterZeigen('sec-broker-an', false, false); return; }
            var head;
            if (d.mode === 'broker' && d.separated) {
                head = _P('ok') + '<b>' + esc(T('security.broker_separated', 'Getrennter Betrieb aktiv')) + '</b> – '
                    + esc(T('security.broker_separated_hint', 'Oberfläche läuft unprivilegiert als')) + ' <code>' + esc(d.backend_user || '') + '</code>, '
                    + esc(T('security.broker_via', 'Root-Operationen laufen über den Broker')) + '.';
            } else if (d.mode === 'local-root') {
                head = _P('warn') + '<b>' + esc(T('security.broker_legacy', 'Alt-Betrieb (Backend läuft als root)')) + '</b> – '
                    + esc(T('security.broker_legacy_hint', 'Freigabeliste + Audit sind aktiv, aber ohne Prozess-Trennung. Empfehlung: getrennten Betrieb einschalten (Schalter oben).'));
            } else if (d.mode === 'broker') {
                head = _P('warn') + '<b>' + esc(T('security.broker_root_still', 'Broker erreichbar, Backend läuft aber noch als root.')) + '</b>';
            } else {
                head = _P('err') + '<b>' + esc(T('security.broker_none', 'Root-Broker nicht erreichbar')) + '</b> – '
                    + esc(T('security.broker_none_hint', 'Root-Operationen schlagen fehl (jarvis-broker.service prüfen).'));
            }
            box.innerHTML = '<div style="margin-bottom:4px;">' + head + '</div>';
            var badge = $('sec-broker-pending-badge');
            if (badge) {
                if (d.pending > 0) {
                    badge.style.display = '';
                    badge.textContent = d.pending + ' ' + T('security.broker_pending_badge', 'offen');
                } else {
                    badge.style.display = 'none';
                }
            }
            // KEIN Aufruf einer Zahnrad-Badge von hier: die sitzt seit 2026-08-23
            // in settings_btn.js und damit auf den BEREICHSSEITEN – /settings
            // selbst hat kein Zahnrad (man ist ja drin). Bis dahin stand hier
            // `window._setBrokerBadge(...)`, dessen Gegenstueck seit 2026-07-15
            // (bc41701) nicht mehr existierte: ein toter Haken, den das
            // vorgeschaltete `if` stillschweigend verschluckt hat. Nach dem
            // Entscheiden einer Freigabe ist die Badge beim naechsten Aufbau der
            // Bereichsseite aktuell, spaetestens nach ihrem 60-Sekunden-Takt.
            // Schalter "Getrennten Betrieb einschalten": an = getrennt, alles andere
            // (Alt-Betrieb, halb umgestellt, Broker fehlt) ist aus – Einschalten
            // ist dort zugleich die Reparatur.
            Mgr._schalterZeigen('sec-broker-an', d.mode === 'broker' && !!d.separated, true);
        },

        // ── Betriebsart umschalten (Ein-Klick, analog Sandbox/Egress-Panel) ──
        setupBrokerMode: function () {
            if (!window.confirm(T('security.broker_setup_confirm',
                'Getrennten Betrieb jetzt aktivieren?\n\n'
                + 'Das Backend wird auf einen unprivilegierten Dienst-Benutzer umgestellt, '
                + 'Root-Operationen laufen danach über den Root-Broker. '
                + 'jarvis.service und jarvis-broker.service starten dabei NEU – die '
                + 'Oberfläche ist für einige Sekunden nicht erreichbar.'))) { Mgr._schalterZurueck('sec-broker-an'); return; }
            Mgr._brokerModeAction('/api/broker/setup', 'sec-broker-an', 'broker',
                T('security.broker_mode_ok_sep', 'Getrennter Betrieb aktiv – Oberfläche läuft unprivilegiert.'));
        },

        teardownBrokerMode: function () {
            if (!window.confirm(T('security.broker_teardown_confirm',
                'Wirklich in den Alt-Betrieb zurückschalten?\n\n'
                + 'Das Backend läuft danach wieder MIT root-Rechten (keine Prozess-Trennung); '
                + 'der Broker-Dienst wird deaktiviert. Freigabeliste + Audit bleiben aktiv. '
                + 'jarvis.service startet dabei NEU – die Oberfläche ist kurz nicht erreichbar.'))) { Mgr._schalterZurueck('sec-broker-an'); return; }
            Mgr._brokerModeAction('/api/broker/teardown', 'sec-broker-an', 'local-root',
                T('security.broker_mode_ok_legacy', 'Alt-Betrieb wiederhergestellt (Backend läuft als root).'));
        },

        // Startet die Umstellung und pollt den Status, bis der Ziel-Modus
        // erreicht ist (die Dienste starten waehrenddessen neu).
        _brokerModeAction: function (url, btnId, expectMode, okMsg) {
            // btnId ist seit 2026-11-29 der Schalter: belegt bis zum Ende der
            // Umstellung, danach zeigt loadBroker den Stand des Servers.
            var out = $('sec-broker-mode-result');
            var finish = function () { Mgr._schalterFrei(btnId); Mgr.loadBroker(); };
            var show = function (html, good) {
                if (!out) return;
                out.style.display = 'block';
                out.style.borderColor = good === false ? 'rgba(var(--danger-rgb),0.5)'
                    : (good ? 'rgba(var(--success-rgb),0.5)' : 'rgba(var(--fg-rgb),0.3)');
                out.style.background = good === false ? 'rgba(var(--danger-rgb),0.1)'
                    : (good ? 'rgba(var(--success-rgb),0.1)' : 'rgba(var(--fg-rgb),0.06)');
                out.innerHTML = html;
            };
            Mgr._schalterBelegt(btnId);
            fetch(url, { method: 'POST', headers: authHeaders() })
                .then(function (r) { return r.json(); })
                .then(function (d) {
                    d = d || {};
                    if (!d.ok) {
                        show('✗ ' + esc(d.error || T('security.start_failed', 'Start fehlgeschlagen')), false);
                        finish();
                        return;
                    }
                    show(esc(T('security.broker_mode_started',
                        'Umstellung gestartet – Dienste starten neu, Status wird überwacht…'))
                        + (d.message ? '<br><span style="color:var(--text-muted);">' + esc(d.message) + '</span>' : ''), null);
                    var tries = 0;
                    var iv = setInterval(function () {
                        tries++;
                        fetch('/api/broker/status', { headers: authHeaders() })
                            .then(function (r) { return r.ok ? r.json() : null; })
                            .then(function (s) {
                                if (s && s.ok && s.mode === expectMode
                                    && (expectMode !== 'broker' || s.separated)) {
                                    clearInterval(iv); finish();
                                    show('✓ ' + esc(okMsg), true);
                                } else if (tries >= 30) {   // ~2 Minuten
                                    clearInterval(iv); finish();
                                    show('⚠ ' + esc(T('security.broker_mode_timeout',
                                        'Zeitüberschreitung – Status bitte über „Aktualisieren“ prüfen; Details: journalctl -u jarvis-broker-migrate bzw. -u jarvis-broker-restore.')), false);
                                }
                            })
                            .catch(function () { /* Dienst startet gerade neu – weiter pollen */ });
                    }, 4000);
                })
                .catch(function () { show('✗ ' + esc(T('portal.conn_error', 'Verbindungsfehler')), false); finish(); });
        },

        renderBrokerOps: function (ops) {
            var box = $('sec-broker-list');
            if (!box) return;
            if (ops === null) {
                box.innerHTML = '<p class="kb-hint">' + esc(T('security.broker_unavailable', 'Freigabeliste nicht verfügbar (Broker nicht erreichbar).')) + '</p>';
                return;
            }
            ops = ops.filter(function (e) { return !HIDE_OPS[e.key]; });   // Status-Polls nicht listen
            if (!ops.length) {
                box.innerHTML = '<p class="kb-hint">' + esc(T('security.broker_empty', 'Noch keine Root-Operationen registriert – Einträge erscheinen hier automatisch beim ersten Auftauchen.')) + '</p>';
                return;
            }
            function badge(dec) {
                if (dec === 'pending') return '<span style="padding:1px 8px;border-radius:999px;font-size:0.72rem;font-weight:700;background:rgba(var(--warning-rgb),0.18);border:1px solid rgba(var(--warning-rgb),0.5);">' + esc(T('security.broker_st_pending', 'wartet auf Freigabe')) + '</span>';
                if (dec === 'deny') return '<span style="padding:1px 8px;border-radius:999px;font-size:0.72rem;font-weight:700;background:rgba(var(--danger-rgb),0.15);border:1px solid rgba(var(--danger-rgb),0.5);">✗ ' + esc(T('security.broker_st_deny', 'abgelehnt')) + '</span>';
                return '<span style="padding:1px 8px;border-radius:999px;font-size:0.72rem;font-weight:700;background:rgba(var(--success-rgb),0.15);border:1px solid rgba(var(--success-rgb),0.5);">✓ ' + esc(T('security.broker_st_allow', 'erlaubt')) + '</span>';
            }
            box.innerHTML = ops.map(function (e) {
                var meta = [];
                if (e.auto) meta.push(T('security.broker_auto', 'Systemoperation (automatisch erlaubt)'));
                if (e.requested_by) meta.push(T('security.broker_by', 'angefordert von') + ' ' + e.requested_by);
                if (e.count) meta.push(e.count + '×');
                if (e.last_used) meta.push(T('security.broker_last', 'zuletzt') + ' ' + fmtTs(e.last_used));
                if (e.decided_by && !e.auto) meta.push(T('security.broker_decided', 'entschieden von') + ' ' + e.decided_by);
                var isPending = e.decision === 'pending';
                var html = '<div class="sec-broker-row" data-key="' + esc(e.key) + '" '
                    + 'style="border:1px solid ' + (isPending ? 'rgba(var(--warning-rgb),0.5)' : 'var(--border)') + ';border-radius:8px;padding:8px 12px;margin-bottom:6px;'
                    + (isPending ? 'background:rgba(var(--warning-rgb),0.06);' : '') + '">'
                    + '<div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">'
                    + badge(e.decision)
                    + '<code style="font-size:0.78rem;word-break:break-all;flex:1;min-width:180px;">' + esc(e.description || e.key) + '</code>'
                    + '</div>'
                    + '<div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-top:4px;">'
                    + '<span style="font-size:0.72rem;color:var(--text-muted);flex:1;">' + esc(meta.join(' · ')) + '</span>';
                html += '<button type="button" class="sec-btn small sec-brk-history" title="' + esc(T('security.broker_history_title', 'Letzte Ausführungen/Entscheidungen zu diesem Eintrag')) + '">' + esc(T('security.broker_history', 'Beispiele')) + '</button>';
                if (e.decision !== 'allow') html += '<button type="button" class="sec-btn small primary sec-brk-allow">' + esc(T('security.broker_allow', 'Erlauben')) + '</button>';
                if (e.decision !== 'deny') html += '<button type="button" class="sec-btn small sec-brk-deny">' + esc(T('security.broker_deny', 'Ablehnen')) + '</button>';
                html += '<button type="button" class="sec-btn small danger sec-brk-remove" title="' + esc(T('security.broker_remove_title', 'Eintrag löschen – erscheint beim nächsten Auftauchen erneut')) + '">' + JarvisIcons.trash() + '</button>'
                    + '</div>'
                    + '<div class="sec-brk-history-box" style="display:none;margin-top:6px;"></div>'
                    + '</div>';
                return html;
            }).join('');
            box.querySelectorAll('.sec-brk-history').forEach(function (btn) {
                btn.addEventListener('click', function () {
                    var row = btn.closest('.sec-broker-row');
                    Mgr.toggleOpHistory(row.getAttribute('data-key'), row.querySelector('.sec-brk-history-box'));
                });
            });
            box.querySelectorAll('.sec-brk-allow').forEach(function (btn) {
                btn.addEventListener('click', function () {
                    Mgr.decideBroker(btn.closest('.sec-broker-row').getAttribute('data-key'), 'allow');
                });
            });
            box.querySelectorAll('.sec-brk-deny').forEach(function (btn) {
                btn.addEventListener('click', function () {
                    Mgr.decideBroker(btn.closest('.sec-broker-row').getAttribute('data-key'), 'deny');
                });
            });
            box.querySelectorAll('.sec-brk-remove').forEach(function (btn) {
                btn.addEventListener('click', function () {
                    Mgr.removeBrokerOp(btn.closest('.sec-broker-row').getAttribute('data-key'));
                });
            });
        },

        // Freigabe-Code fuer Erlauben/Loeschen (Befund K2, 2026-09-29): der Broker
        // prueft ihn selbst, das Backend reicht ihn nur durch. null = abgebrochen.
        _freigabeCode: function () {
            var code = window.prompt(T('security.broker_code_prompt',
                'Freigabe-Code (6 Ziffern aus der Authenticator-App für Root-Freigaben dieses Servers):'), '');
            if (code === null) return null;
            return String(code).replace(/\D/g, '');
        },

        // Antwort des Brokers auswerten: eine abgewiesene Freigabe MUSS der Admin
        // sehen – sonst sieht der Klick wirkungslos aus.
        _brokerAntwort: function (r) {
            return r.json().then(function (d) {
                if (d && d.ok === false && d.grund) {
                    window.alert(Mgr._codeGrund(d));
                }
                Mgr.loadBroker();
            });
        },

        // Abgewiesener Freigabe-Code in Worten (Feld "grund" der Broker-Antwort)
        _codeGrund: function (d) {
            return {
                'nicht_eingerichtet': T('security.broker_code_setup',
                    'Auf diesem Server ist noch kein Freigabe-Code eingerichtet. Als root: jarvis-broker-admin totp-einrichten – oder die Freigabe dort direkt erteilen: jarvis-broker-admin erlauben <Eintrag>'),
                'nachweis_fehlt': T('security.broker_code_missing', 'Bitte den 6-stelligen Freigabe-Code eingeben.'),
                'nachweis_falsch': T('security.broker_code_wrong', 'Der Freigabe-Code ist falsch oder abgelaufen.'),
                'nachweis_verbraucht': T('security.broker_code_used', 'Dieser Freigabe-Code wurde schon verwendet – bitte den nächsten abwarten.')
            }[d.grund] || d.error || '';
        },

        decideBroker: function (key, decision) {
            if (!key) return;
            if (decision === 'allow' && key.indexOf('shell_root:') === 0
                && !window.confirm(T('security.broker_allow_confirm',
                    'Diesen Befehl mit ROOT-Rechten erlauben?\n\n%s\n\nEr darf danach jederzeit erneut ausgeführt werden.')
                    .replace('%s', key.substring(11)))) return;
            var body = { key: key, decision: decision };
            if (decision === 'allow') {
                var code = Mgr._freigabeCode();
                if (code === null) return;
                body.nachweis = code;
            }
            fetch('/api/broker/ops/decide', {
                method: 'POST', headers: authHeaders({ 'Content-Type': 'application/json' }),
                body: JSON.stringify(body)
            }).then(Mgr._brokerAntwort)
              .catch(function () {});
        },

        removeBrokerOp: function (key) {
            if (!key) return;
            if (!window.confirm(T('security.broker_remove_confirm', 'Eintrag wirklich löschen?'))) return;
            var code = Mgr._freigabeCode();
            if (code === null) return;
            fetch('/api/broker/ops/remove', {
                method: 'POST', headers: authHeaders({ 'Content-Type': 'application/json' }),
                body: JSON.stringify({ key: key, nachweis: code })
            }).then(Mgr._brokerAntwort)
              .catch(function () {});
        },

        // Rendert eine einzelne Audit-Zeile (wiederverwendet: Gesamt-Log + Pro-Eintrag-Beispiele).
        // showKey=true zeigt zusätzlich den Befehl/Key (Gesamt-Log); pro Eintrag ist er redundant.
        _auditLineHtml: function (a, showKey) {
            var mark = a.decision === 'executed' ? (a.rc === 0 || a.rc == null ? '✓' : '⚠')
                : (a.decision === 'denied' ? '✗' : (a.decision === 'pending' ? '…' : '•'));
            var head = mark + ' ' + esc(fmtTs(a.ts)) + ' · <b>' + esc(a.user || '–') + '</b> · ' + esc(a.decision);
            if (a.rc != null && a.decision === 'executed') head += ' (rc=' + a.rc + (a.duration_ms != null ? ', ' + a.duration_ms + ' ms' : '') + ')';
            var parts = ['<div>' + head + '</div>'];
            if (showKey && (a.key || a.op)) {
                parts.push('<div style="margin-top:2px;"><code style="font-size:0.74rem;word-break:break-all;">' + esc(a.key || a.op) + '</code></div>');
            }
            // Konkrete (maskierte) Argumente dieser Ausfuehrung (Audit-Feld 'info',
            // z.B. "action=restart unit=jarvis.service" oder "command=…") – erst
            // damit sagt eine 'executed'-Zeile aus, WAS genau ausgefuehrt wurde.
            if (a.info) {
                parts.push('<div style="margin-top:2px;"><code style="font-size:0.74rem;word-break:break-all;color:var(--text-secondary);">' + esc(a.info) + '</code></div>');
            }
            if (a.context) {
                parts.push('<div style="margin-top:2px;color:var(--text-secondary);font-size:0.74rem;">↳ '
                    + esc(T('security.broker_trigger', 'Auslöser')) + ': ' + esc(a.context) + '</div>');
            }
            if (a.detail) {
                parts.push('<div style="margin-top:2px;color:var(--text-muted);font-size:0.72rem;white-space:pre-wrap;word-break:break-word;font-family:monospace;">' + esc(a.detail) + '</div>');
            }
            return '<div style="padding:6px 0;border-bottom:1px solid rgba(var(--fg-rgb),.06);">' + parts.join('') + '</div>';
        },

        // Holt das Audit-Log (max. n) und legt es in _auditCache ab; force erzwingt Neuladen.
        _fetchAuditOnce: function (force) {
            if (this._auditCache && !force) return Promise.resolve(this._auditCache);
            var self = this;
            return fetch('/api/broker/audit?n=1000', { headers: authHeaders() })
                .then(function (r) { return r.json(); })
                .then(function (d) {
                    self._auditCache = ((d && d.entries) || []).filter(function (a) {
                        return !HIDE_OPS[a.op] && !HIDE_OPS[a.key];   // reine Status-Polls ausblenden
                    });
                    return self._auditCache;
                });
        },

        /* Scrollt einen gerade geoeffneten Kasten so weit sichtbar wie noetig.
         *
         * Bewusst NICHT `scrollIntoView`: das springt den Kasten mittig/oben ins Bild
         * und reisst damit den Knopf aus dem Sichtfeld, auf den gerade geklickt
         * wurde. Gescrollt wird deshalb nur die Differenz – und NIE ueber die
         * Oberkante des Kastens hinaus (sonst beginnt man bei einem hohen Kasten
         * mitten im Inhalt). Gleiches Muster wie beim Faehigkeiten-Panel der
         * LLM-Profile; der Scroll-Container wird GESUCHT, weil der Dialog im
         * Vollbild-Modus `overflow: visible` setzt und dann das Fenster scrollt. */
        _sichtbarScrollen: function (el) {
            if (!el) return;
            var eltern = el.parentElement, scroller = null;
            while (eltern && eltern !== document.body) {
                var ov = getComputedStyle(eltern).overflowY;
                if ((ov === 'auto' || ov === 'scroll') && eltern.scrollHeight > eltern.clientHeight) {
                    scroller = eltern; break;
                }
                eltern = eltern.parentElement;
            }
            requestAnimationFrame(function () {
                var r = el.getBoundingClientRect();
                var oben, unten;
                if (scroller) {
                    var sr = scroller.getBoundingClientRect();
                    oben = sr.top; unten = sr.bottom;
                } else {
                    oben = 0; unten = window.innerHeight || 0;
                }
                var delta = Math.min(r.bottom - unten, r.top - oben);   // nie ueber die Oberkante
                if (delta <= 0) return;                                  // schon sichtbar
                if (scroller) scroller.scrollBy({ top: delta, behavior: 'smooth' });
                else window.scrollBy({ top: delta, behavior: 'smooth' });
            });
        },

        /* Beschriftung des Knopfes folgt dem Zustand: ein Umschalter, dessen Text
         * immer gleich bleibt, sieht beim Zuklappen wie ein wirkungsloser Klick aus. */
        _auditBtnText: function (offen) {
            var b = $('sec-broker-audit-btn');
            if (!b) return;
            b.textContent = offen ? T('security.broker_audit_hide', 'Audit-Log ausblenden')
                                  : T('security.broker_audit', 'Audit-Log anzeigen');
        },

        toggleBrokerAudit: function () {
            var box = $('sec-broker-audit');
            if (!box) return;
            if (box.style.display !== 'none') {
                box.style.display = 'none';
                this._auditBtnText(false);
                return;
            }
            box.style.display = '';
            this._auditBtnText(true);
            box.innerHTML = '<p class="kb-hint">' + esc(T('common.loading', 'Lade…')) + '</p>';
            this._sichtbarScrollen(box);
            this._fetchAuditOnce(true)
                .then(function (entries) {
                    if (!entries.length) {
                        box.innerHTML = '<p class="kb-hint">' + esc(T('security.broker_audit_empty', 'Noch keine Audit-Einträge.')) + '</p>';
                        return;
                    }
                    box.innerHTML = '<div style="max-height:260px;overflow-y:auto;border:1px solid var(--border);border-radius:8px;padding:6px 10px;">'
                        + entries.slice().reverse().map(function (a) { return Mgr._auditLineHtml(a, true); }).join('')
                        + '</div>';
                    Mgr._sichtbarScrollen(box);      // fertiger Kasten ist hoeher als der Ladehinweis
                })
                .catch(function () { box.innerHTML = '<p class="kb-hint">✗</p>'; });
        },

        // Zeigt die letzten Audit-Beispiele für genau einen Freigabe-Eintrag (nach key gefiltert)
        toggleOpHistory: function (key, el) {
            if (!el) return;
            if (el.style.display !== 'none') { el.style.display = 'none'; return; }
            el.style.display = '';
            el.innerHTML = '<p class="kb-hint">' + esc(T('common.loading', 'Lade…')) + '</p>';
            this._fetchAuditOnce()
                .then(function (entries) {
                    var mine = entries.filter(function (a) { return (a.key || a.op) === key; });
                    if (!mine.length) {
                        el.innerHTML = '<p class="kb-hint">' + esc(T('security.broker_history_empty', 'Noch keine Beispiele zu diesem Eintrag.')) + '</p>';
                        return;
                    }
                    el.innerHTML = '<div style="max-height:180px;overflow-y:auto;border:1px solid var(--border);border-radius:8px;padding:6px 10px;background:rgba(var(--fg-rgb),.03);">'
                        + mine.slice(-8).reverse().map(function (a) { return Mgr._auditLineHtml(a, false); }).join('')
                        + '</div>';
                })
                .catch(function () { el.innerHTML = '<p class="kb-hint">✗</p>'; });
        },

        loadEgress: function (live) {
            var box = $('sec-egress-status');
            if (box && live) box.innerHTML = _kreisel() + esc(T('security.live_test_running', 'Live-Test läuft…'));
            fetch('/api/security/egress' + (live ? '?live=1' : ''), { headers: authHeaders() })
                .then(function (r) { return r.ok ? r.json() : null; })
                .then(function (d) { Mgr.renderEgress(d); })
                .catch(function () {});
        },

        renderEgress: function (d) {
            var box = $('sec-egress-status');
            if (!box) return;
            if (!d) {
                box.innerHTML = '<span style="color:var(--text-muted);">' + esc(T('security.status_na', 'Status nicht verfügbar.')) + '</span>';
                Mgr._schalterZeigen('sec-egress-an', false, false);
                Mgr._reparierKnopf('sec-egress-setup', false);
                return;
            }
            function row(ok, label) {
                var mark = ok === true ? '✓' : (ok === false ? '✗' : '?');
                return '<div>' + mark + ' ' + esc(label) + '</div>';
            }
            // ⚠ EINE VERALTETE KETTE IST KEIN NEBENBEFUND: ein 'drop' ohne
            // Benutzerbindung trifft auch die Kernel-Sockets von CIFS/NFS -
            // damit scheitert JEDE Netzwerk-Freigabe, waehrend jeder
            // Userspace-Test gelingt. Die Sperre selbst funktioniert dabei,
            // deshalb steht sie ganz oben und nicht als weitere Zeile unten.
            var veraltet = (d.kernel_drop === true);
            var head = veraltet
                ? _P('warn') + '<b>' + esc(T('security.eg_veraltet', 'Aktiv – aber die Regel ist veraltet')) + '</b>'
                : (d.ok
                    ? (d.egress_blocked === false
                        ? _P('warn') + '<b>' + esc(T('security.eg_offen', 'Eingerichtet – aber Live-Test: Internet noch erreichbar!')) + '</b>'
                        : _P('ok') + '<b>' + esc(d.egress_blocked === true
                            ? T('security.aktiv_live', 'Aktiv & live verifiziert') : T('common.active', 'Aktiv')) + '</b>')
                    : _P('err') + '<b>' + esc(T('security.eg_nicht', 'Nicht (vollständig) eingerichtet')) + '</b>');
            var rows = ''
                + row(d.configured, T('security.eg_row_conf', 'Einstellung gesetzt (No-Internet-Sandbox-Benutzer)'))
                + row(d.user_exists, T('security.eg_row_user', 'Gesperrter OS-Benutzer: {user}').replace('{user}', d.user || '') + Mgr._uidText(d))
                + row(d.nft_active, T('security.eg_row_nft', 'Firewall-Regel aktiv (nftables)'))
                + row(d.service_enabled, T('security.eg_row_service', 'Autostart nach Reboot (systemd)'));
            if (d.egress_blocked === true || d.egress_blocked === false) {
                rows += row(d.egress_blocked, d.egress_blocked
                    ? T('security.eg_live_ok', 'Live-Test: öffentliches Internet geblockt')
                    : T('security.eg_live_offen', 'Live-Test: öffentliches Internet ERREICHBAR ⚠'));
            }
            if (veraltet) {
                rows += '<div style="margin-top:6px;padding:8px 10px;border-radius:6px;'
                     + 'border-left:3px solid var(--danger,#c0392b);background:var(--bg-glass);">'
                     // Wert mit Markup (<b>, <code>) aus dem Woerterbuch – Quelle ist i18n.js, kein Servertext
                     + T('security.eg_kernel_drop', '<b>Netzwerk-Freigaben sind damit nicht einbindbar.</b> '
                       + 'Die Regel enthält ein <code>drop</code> ohne Benutzerbindung; '
                       + 'CIFS- und NFS-Verbindungen baut der Kernel auf und sie tragen '
                       + 'keine Benutzerkennung – sie fallen deshalb hinein. '
                       + '„Reparieren“ zieht die Regel nach; '
                       + 'an der Sperre selbst ändert sich dadurch nichts.')
                     + (d.kernel_drop_zeilen
                        ? '<div style="color:var(--text-muted);font-size:0.75rem;margin-top:4px;">'
                          + esc(d.kernel_drop_zeilen) + '</div>' : '')
                     + '</div>';
            }
            var res = (d.resolvers && d.resolvers.length)
                ? '<div style="color:var(--text-muted);font-size:0.75rem;margin-top:4px;">' + esc(T('security.eg_resolver', 'Erlaubte DNS-Resolver')) + ': ' + esc(d.resolvers.join(', ')) + '</div>' : '';
            box.innerHTML = '<div style="margin-bottom:6px;">' + head + '</div>' + rows + res;
            // Schalter wie "RDP erlauben": an, sobald eingerichtet ODER die Regel
            // greift (ein halber Zustand ist "an, reparieren"), nicht "aus".
            var an = !!(d.configured || d.nft_active);
            Mgr._schalterZeigen('sec-egress-an', an, true);
            Mgr._reparierKnopf('sec-egress-setup', an);
        },

        // Schalter Internet-Sperre: Einschalten = Einrichten, Ausschalten = Abbau.
        // Danach immer den Stand des Servers laden (ein freigabepflichtiges
        // Ausschalten springt so sichtbar zurueck).
        schaltenEgress: function (an) {
            var frage = an
                ? T('security.eg_an_frage', 'Internet-Sperre einschalten? Shell-Befehle von Benutzern ohne Internet-Freigabe erreichen danach nur noch das interne Netz.')
                : T('security.eg_teardown_confirm', 'Harte Egress-Sperre wirklich deaktivieren?\n\n'
                    + 'Benutzer ohne Internet-Freigabe können danach per Shell (curl, rohe Sockets) '
                    + 'wieder ins öffentliche Internet. Die Tool-Sperre (Bildersuche, Browser, Google) '
                    + 'bleibt aktiv.');
            if (!window.confirm(frage)) { Mgr._schalterZurueck('sec-egress-an'); return; }
            Mgr._schalterBelegt('sec-egress-an');
            return (an ? Mgr.setupEgress(true) : Mgr.teardownEgress())
                .then(function () { Mgr._schalterFrei('sec-egress-an'); Mgr.loadEgress(false); });
        },

        // vomSchalter: der Reparieren-Knopf ist dann ausgeblendet – "laeuft"
        // steht im Ergebniskasten statt auf dem Knopf.
        setupEgress: function (vomSchalter) {
            var btn = vomSchalter ? null : $('sec-egress-setup');
            var out = $('sec-egress-result');
            var orig = btn ? btn.textContent : '';
            if (btn) { btn.disabled = true; btn.textContent = T('security.busy_setup', 'Wird eingerichtet…'); }
            if (vomSchalter && out) {
                out.style.display = 'block';
                out.style.borderColor = 'var(--border)';
                out.style.background = 'transparent';
                out.innerHTML = _kreisel() + esc(T('security.busy_setup', 'Wird eingerichtet…'));
            }
            return fetch('/api/security/egress/setup', { method: 'POST', headers: authHeaders() })
                .then(function (r) { return r.json().then(function (j) { return j; }); })
                .then(function (d) {
                    d = d || {};
                    if (out) {
                        out.style.display = 'block';
                        var good = !!d.ok;
                        out.style.borderColor = good ? 'rgba(var(--success-rgb),0.5)' : 'rgba(var(--danger-rgb),0.5)';
                        out.style.background = good ? 'rgba(var(--success-rgb),0.1)' : 'rgba(var(--danger-rgb),0.1)';
                        var lines = (d.steps || []).map(function (s) {
                            return (s.ok ? '✓' : '✗') + ' ' + esc(s.name) + (s.detail && !s.ok ? ' – ' + esc(s.detail) : '');
                        }).join('<br>');
                        out.innerHTML = '<div style="font-weight:600;margin-bottom:4px;">'
                            + esc(good ? T('security.eg_setup_ok', 'Einrichtung erfolgreich & verifiziert.')
                                : T('security.setup_partial', 'Einrichtung unvollständig – Details:'))
                            + '</div>' + lines;
                    }
                    Mgr.renderEgress(d.status);
                })
                .catch(function () {
                    if (out) { out.style.display = 'block'; out.innerHTML = esc(T('security.setup_error', 'Fehler bei der Einrichtung.')); }
                })
                .then(function () {
                    if (btn) { btn.disabled = false; btn.textContent = btn.getAttribute('data-label') || orig || T('security.egress_setup', 'Einrichten / Reparieren'); }
                });
        },

        // Rueckfrage stellt der Schalter (schaltenEgress)
        teardownEgress: function () {
            var out = $('sec-egress-result');
            if (out) {
                out.style.display = 'block';
                out.style.borderColor = 'var(--border)';
                out.style.background = 'transparent';
                out.innerHTML = _kreisel() + esc(T('security.busy_teardown', 'Wird deaktiviert…'));
            }
            return fetch('/api/security/egress/teardown', { method: 'POST', headers: authHeaders() })
                .then(function (r) { return r.json(); })
                .then(function (d) {
                    d = d || {};
                    if (out) {
                        out.style.display = 'block';
                        var good = !!d.ok;
                        out.style.borderColor = good ? 'rgba(var(--fg-rgb),0.3)' : 'rgba(var(--danger-rgb),0.5)';
                        out.style.background = good ? 'rgba(var(--fg-rgb),0.06)' : 'rgba(var(--danger-rgb),0.1)';
                        var lines = (d.steps || []).map(function (s) {
                            return (s.ok ? '✓' : '✗') + ' ' + esc(s.name) + (s.detail && !s.ok ? ' – ' + esc(s.detail) : '');
                        }).join('<br>');
                        // Seit 2026-10-18 freigabepflichtig: ohne Schritte steht der Grund in d.error
                        if (!lines && d.error) lines = esc(d.error);
                        out.innerHTML = '<div style="font-weight:600;margin-bottom:4px;">'
                            + esc(good ? T('security.eg_teardown_ok', 'Egress-Sperre deaktiviert.')
                                : (d.pending ? T('security.freigabe_noetig', 'Root-Freigabe erforderlich')
                                    : T('security.teardown_partial', 'Deaktivierung unvollständig – Details:')))
                            + '</div>' + lines;
                    }
                    if (d.status) Mgr.renderEgress(d.status);
                })
                .catch(function () {
                    if (out) { out.style.display = 'block'; out.innerHTML = esc(T('security.teardown_error', 'Fehler bei der Deaktivierung.')); }
                });
        },

        loadSandbox: function (live) {
            var box = $('sec-sandbox-status');
            if (box && live) box.innerHTML = _kreisel() + esc(T('security.sb_test_running', 'Isolationstest läuft…'));
            fetch('/api/security/sandbox' + (live ? '?live=1' : ''), { headers: authHeaders() })
                .then(function (r) { return r.ok ? r.json() : null; })
                .then(function (d) { Mgr.renderSandbox(d); })
                .catch(function () {});
        },

        renderSandbox: function (d) {
            var box = $('sec-sandbox-status');
            if (!box) return;
            if (!d) { box.innerHTML = ''; return; }
            function row(ok, label) {
                var mark = ok === true ? '✓' : (ok === false ? '✗' : '?');
                return '<div>' + mark + ' ' + esc(label) + '</div>';
            }
            var iso = d.isolation || null;
            var head;
            if (d.ok) {
                head = (iso && iso.secret_readable)
                    ? _P('warn') + '<b>' + esc(T('security.sb_secret_offen', 'Aktiv – aber Secrets für den Sandbox-Benutzer noch lesbar!')) + '</b>'
                    : _P('ok') + '<b>' + esc(iso ? T('security.aktiv_live', 'Aktiv & live verifiziert') : T('common.active', 'Aktiv')) + '</b>';
            } else if (d.active && !d.user_exists) {
                head = _P('warn') + '<b>' + esc(T('security.sb_ohne_user', 'Konfiguriert, aber OS-Benutzer fehlt')) + '</b>';
            } else if (d.active && !d.secrets_locked) {
                head = _P('warn') + '<b>' + esc(T('security.sb_rechte_offen', 'Aktiv, aber Secret-Dateirechte offen')) + '</b>';
            } else if (!d.active) {
                // Seit BSI H10 heisst "kein Sandbox-Benutzer": Domain-Benutzer
                // bekommen KEINE Shell (fail-closed), nicht "nur Code-Haertung".
                head = _P('err') + '<b>' + esc(T('security.sandbox_none',
                    'Nicht eingerichtet – Netzwerk-Benutzer können keine Shell-Befehle ausführen')) + '</b>';
            } else {
                head = _P('err') + '<b>' + esc(T('security.sb_teilweise', 'Nicht vollständig eingerichtet')) + '</b>';
            }
            var h = d.h10 || {};
            var rows = ''
                + row(d.active, T('security.sb_row_active', 'OS-Sandbox aktiviert (Einstellung sandbox_shell_user)'))
                + row(d.user_exists, T('security.sb_row_user', 'Unprivilegierter OS-Benutzer: {user}').replace('{user}', d.user || '') + Mgr._uidText(d))
                + row(d.secrets_locked, T('security.sb_row_secrets', 'Secret-Dateien gesperrt (nur root lesbar)'))
                + row(h.bwrap === true && h.isolation_gewuenscht === true,
                      T('security.sandbox_row_iso', 'Eigener Arbeitsbereich und eigene Prozesssicht je Benutzer'))
                + row(h.systemd_run === true,
                      T('security.sandbox_row_limits', 'Obergrenzen für Speicher, Prozesse und Rechenzeit'))
                // null = nicht messbar (Anzeige "unbekannt"), nicht "nein"
                + row(h.lo_sperre === true ? true : (h.lo_sperre === false ? false : null),
                      T('security.sandbox_row_lo', 'Lokale Dienste dieses Servers aus der Sandbox gesperrt'));
            if (iso) {
                rows += row(iso.secret_readable === false, iso.secret_readable
                    ? T('security.sb_live_secret_offen', 'Live-Test: Secrets für Sandbox-Benutzer LESBAR ⚠')
                    : T('security.sb_live_secret_ok', 'Live-Test: Secrets für Sandbox-Benutzer nicht lesbar'));
                rows += row(iso.tmp_writable === true, T('security.sb_live_tmp', 'Live-Test: Arbeitsbereich /tmp schreibbar'));
                if ('loopback_offen' in iso) rows += row(iso.loopback_offen === false,
                    T('security.sandbox_live_lo', 'Live-Test: {marke} selbst aus der Sandbox nicht erreichbar'));
                if ('grenzen_anwendbar' in iso) rows += row(iso.grenzen_anwendbar === true,
                    T('security.sandbox_live_limits', 'Live-Test: Obergrenzen lassen sich anwenden'));
            }
            Mgr.renderSandboxCfg(h);
            Mgr._setupKnopf('sec-sandbox-setup', !!d.active, 'security.sandbox_aktivieren', 'Aktivieren');
            box.innerHTML = '<div style="margin-bottom:6px;">' + head + '</div>'
                + '<div style="line-height:1.75;">' + rows + '</div>';
        },

        // Angabe hinter dem OS-Benutzer: "(uid 996)" oder "— fehlt" (Egress und Sandbox).
        _uidText: function (d) {
            return d.uid != null ? ' (uid ' + d.uid + ')' : ' ' + T('security.row_uid_fehlt', '— fehlt');
        },

        // ── Ein/Aus-Schalter (2026-11-29, Einheitlichkeit mit "RDP erlauben") ──
        // Jede abschaltbare Funktion hat EINEN Schalter (.toggle-switch), der den
        // Stand des SERVERS zeigt: Klick -> Rueckfrage -> Aktion -> neu laden;
        // ein abgebrochener Klick springt zurueck. data-an merkt den letzten
        // Server-Stand, data-belegt sperrt den Schalter waehrend einer Aktion
        // (ein Neuladen dazwischen gibt ihn sonst zu frueh frei).
        // Nur auf 'change' hoeren – das <label> schaltet selbst um.
        _schalterBinden: function (id, fn) {
            var cb = $(id);
            if (cb) cb.addEventListener('change', function () { fn(!!cb.checked); });
        },
        _schalterZeigen: function (id, an, bedienbar) {
            var cb = $(id);
            if (!cb) return;
            cb.setAttribute('data-an', an ? '1' : '0');
            cb.checked = !!an;
            cb.disabled = !bedienbar || cb.getAttribute('data-belegt') === '1';
        },
        _schalterZurueck: function (id) {
            var cb = $(id);
            if (cb) cb.checked = cb.getAttribute('data-an') === '1';
        },
        _schalterBelegt: function (id) {
            var cb = $(id);
            if (cb) { cb.setAttribute('data-belegt', '1'); cb.disabled = true; }
        },
        _schalterFrei: function (id) {
            var cb = $(id);
            if (cb) { cb.removeAttribute('data-belegt'); cb.disabled = false; }
        },
        // "Reparieren" gibt es nur, solange die Funktion eingeschaltet ist –
        // Einschalten ist Sache des Schalters.
        _reparierKnopf: function (id, an) {
            var btn = $(id);
            if (btn) btn.style.display = an ? '' : 'none';
        },

        // Einrichtungs-Knopf nach Zustand beschriften: "Einschalten" o. ae., solange
        // die Funktion aus ist, "Reparieren", sobald sie eingeschaltet ist. Der
        // i18n-Schluessel wandert mit, damit ein Sprachwechsel die richtige
        // Beschriftung setzt; data-label merkt sie fuer das Ende einer Aktion
        // (sonst stellte _runAction den Text vom Klickzeitpunkt wieder her).
        _setupKnopf: function (id, eingeschaltet, keyAus, fbAus) {
            var btn = $(id);
            if (!btn) return;
            var key = eingeschaltet ? 'security.setup_repair' : keyAus;
            var text = eingeschaltet ? T('security.setup_repair', 'Reparieren') : T(keyAus, fbAus);
            btn.setAttribute('data-i18n', key);
            btn.setAttribute('data-label', text);
            if (!btn.disabled) btn.textContent = text;
        },

        // Generischer POST-Aktions-Helfer (Einrichten/Deaktivieren) mit Schritt-Ausgabe
        _runAction: function (o) {
            if (o.confirm && !window.confirm(o.confirm)) return;
            var btn = $(o.btn), out = $(o.result), orig = btn ? btn.textContent : '';
            // Symbol-Knoepfe (o.symbol) behalten ihr Symbol; der Hinweis "laeuft"
            // steht dann im Ergebniskasten, weil ein Text das Symbol ersetzen wuerde.
            var origHtml = btn ? btn.innerHTML : '';
            if (btn) {
                btn.disabled = true;
                if (!o.symbol) btn.innerHTML = _kreisel() + esc(o.busy);
            }
            if (o.symbol && out) {
                out.style.display = 'block';
                out.style.borderColor = 'var(--border)';
                out.style.background = 'transparent';
                out.innerHTML = _kreisel() + esc(o.busy);
            }
            return fetch(o.url, { method: 'POST', headers: authHeaders() })
                .then(function (r) { return r.json(); })
                .then(function (d) {
                    d = d || {};
                    if (out) {
                        out.style.display = 'block';
                        var good = !!d.ok;
                        out.style.borderColor = good ? 'rgba(var(--success-rgb),0.5)' : 'rgba(var(--danger-rgb),0.5)';
                        out.style.background = good ? 'rgba(var(--success-rgb),0.1)' : 'rgba(var(--danger-rgb),0.1)';
                        var lines = (d.steps || []).map(function (s) {
                            return (s.ok ? '✓' : '✗') + ' ' + esc(s.name) + (s.detail && !s.ok ? ' – ' + esc(s.detail) : '');
                        }).join('<br>');
                        // Freigabepflichtige Ops (2026-10-18): ohne Schritte steht der Grund in d.error
                        if (!lines && d.error) lines = esc(d.error);
                        out.innerHTML = '<div style="font-weight:600;margin-bottom:4px;">'
                            + esc(good ? o.okMsg : (d.pending ? T('security.freigabe_noetig', 'Root-Freigabe erforderlich')
                                : o.failMsg)) + '</div>' + lines;
                    }
                    if (o.render && d.status) o.render(d.status);
                })
                .catch(function () { if (out) { out.style.display = 'block'; out.innerHTML = esc(T('security.action_error', 'Fehler bei der Ausführung.')); } })
                .then(function () {
                    if (!btn) return;
                    btn.disabled = false;
                    if (o.symbol) btn.innerHTML = origHtml;
                    else btn.textContent = btn.getAttribute('data-label') || orig || o.busy;
                });
        },

        setupSandbox: function () {
            Mgr._runAction({
                url: '/api/security/sandbox/setup', btn: 'sec-sandbox-setup', result: 'sec-sandbox-result',
                busy: T('security.busy_setup', 'Wird eingerichtet…'), okMsg: T('security.sb_setup_ok', 'OS-Sandbox aktiv & verifiziert.'),
                failMsg: T('security.setup_partial', 'Einrichtung unvollständig – Details:'),
                render: function (s) { Mgr.renderSandbox(s); }
            });
        },

        // BSI H10: Schalter "auch fuer Administratoren" und Grenzen. Die Felder
        // zeigen die WIRKSAMEN Werte (vom Server geklemmt), nicht die Eingabe.
        renderSandboxCfg: function (h) {
            h = h || {};
            var adm = $('sec-sandbox-admins');
            if (adm) adm.checked = h.auch_admins === true;
            var g = h.grenzen || {};
            if ($('sec-sandbox-mem') && g.speicher_mb != null) $('sec-sandbox-mem').value = g.speicher_mb;
            if ($('sec-sandbox-tasks') && g.prozesse != null) $('sec-sandbox-tasks').value = g.prozesse;
            if ($('sec-sandbox-cpu') && g.cpu_prozent != null) $('sec-sandbox-cpu').value = g.cpu_prozent;
        },

        saveSandboxCfg: function (body) {
            var st = $('sec-sandbox-cfg-status');
            if (st) st.textContent = T('common.saving', 'Speichere…');
            // Code-Review 2026-10-07: scheitert das Speichern, darf das Kaestchen
            // keinen Zustand zeigen, den der Server nicht hat (wie totp_admin.js).
            var adm = $('sec-sandbox-admins');
            function zurueck() {
                if (adm && body && typeof body.auch_admins === 'boolean') adm.checked = !body.auch_admins;
            }
            fetch('/api/security/sandbox/config', {
                method: 'POST', headers: authHeaders({ 'Content-Type': 'application/json' }),
                body: JSON.stringify(body)
            }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d || {} }; }); })
              .then(function (x) {
                  if (!x.ok || !x.d.ok) {
                      // Ein Fehler bleibt stehen (man muss ihn lesen koennen).
                      if (st) st.textContent = '✗ ' + (x.d.error || T('security.sandbox_save_fail', 'Speichern fehlgeschlagen'));
                      zurueck();
                      return;
                  }
                  Mgr.renderSandboxCfg({ auch_admins: x.d.auch_admins, grenzen: x.d.grenzen });
                  if (st) {
                      // Nur DIESE Erfolgsmeldung wieder abraeumen – ein spaeterer
                      // Fehler darf vom Zeitgeber eines frueheren Erfolgs nicht
                      // geloescht werden (im Waechter so gemessen).
                      var gut = '✓ ' + T('common.saved', 'Gespeichert');
                      st.textContent = gut;
                      setTimeout(function () { if (st.textContent === gut) st.textContent = ''; }, 2500);
                  }
              }).catch(function () {
                  if (st) st.textContent = '✗ ' + T('security.sandbox_save_fail', 'Speichern fehlgeschlagen');
                  zurueck();
              });
        },

        // ── Sicherheitsluecken-Pruefung (backend/cve_pruefung.py) ────────
        loadCve: function () {
            if (!$('cve-einstellungen')) return;
            fetch('/api/system/cve', { headers: authHeaders() })
                .then(function (r) { return r.ok ? r.json() : null; })
                .then(function (d) {
                    if (!d) return;
                    var e = d.einstellungen || {};
                    if ($('cve-schwelle')) $('cve-schwelle').value = e.schwelle || 'ab_niedrig';
                    if ($('cve-regulaer')) $('cve-regulaer').checked = e.regulaere_quelle === true;
                    Mgr.renderCvePlan(d.auftraege);
                    var st = $('cve-stand');
                    if (!st) return;
                    var erg = d.ergebnis;
                    if (!erg) { st.textContent = T('cve.nie', 'Noch nicht geprüft.'); return; }
                    var z = erg.zaehler || {};
                    st.textContent = T('cve.letzte', 'Letzte Prüfung') + ': '
                        + new Date(erg.erzeugt_am).toLocaleString() + ' · '
                        + (z.behebbar || 0) + ' ' + T('pkg.cve_k_behebbar', 'Update verfügbar') + ' · '
                        + (z.offen || 0) + ' ' + T('pkg.cve_k_offen', 'noch keine Behebung von Debian');
                })
                .catch(function () {});
        },

        /* Zeitplan der Pruefauftraege (Art "Sicherheitslücken prüfen"):
         * je Auftrag Rhythmus, ob er behebt, letzter und naechster Lauf.
         * ``null`` = Auftragsliste nicht lesbar -> "unbekannt", NICHT "keiner
         * eingerichtet" (eine Anzeige behauptet keinen Zustand, den sie nicht
         * kennt). Der naechste Lauf kommt vom Scheduler selbst. */
        renderCvePlan: function (liste) {
            var box = $('cve-plan');
            if (!box) return;
            function zeit(s) {
                return (typeof s === 'number' && s > 0) ? new Date(s * 1000).toLocaleString() : '—';
            }
            if (liste === null || liste === undefined) {
                box.textContent = T('cve.plan_unbekannt', 'Geplante Prüfungen: nicht ermittelbar.');
                return;
            }
            if (!liste.length) {
                box.textContent = T('cve.plan_keiner', 'Keine regelmäßige Prüfung geplant – einrichten unter „Cron-Aufgaben“ mit der Art „Sicherheitslücken prüfen“.');
                return;
            }
            var cm = window.cronManager;
            var html = '<div style="font-weight:600;color:var(--text-primary);">'
                + esc(T('cve.plan_titel', 'Geplante Prüfungen')) + '</div>';
            liste.forEach(function (a) {
                var rhythmus = '';
                try { if (cm && cm._cronToText) rhythmus = cm._cronToText(a.cron) || ''; } catch (e) { /* Rohform bleibt */ }
                var teile = [
                    (a.beheben ? T('cve.plan_mit_beheben', 'prüft und spielt Updates ein')
                               : T('cve.plan_nur_pruefen', 'prüft nur')),
                    T('cve.plan_letzter', 'zuletzt') + ': ' + zeit(a.letzter),
                    a.aktiv
                        ? T('cve.plan_naechster', 'nächster Lauf') + ': '
                          + (a.naechster ? zeit(a.naechster) : T('cve.plan_nicht_geplant', 'nicht geplant'))
                        : T('cve.plan_pausiert', 'pausiert')
                ];
                html += '<div>• <b>' + esc(a.label || '') + '</b> ('
                    + '<span title="' + esc(a.cron || '') + '">' + esc(rhythmus || a.cron || '') + '</span>'
                    + (a.einmalig ? ', ' + esc(T('cve.plan_einmalig', 'einmalig')) : '')
                    + ') · ' + esc(teile.join(' · ')) + '</div>';
            });
            box.innerHTML = html;
        },

        saveCve: function () {
            var st = $('cve-status');
            var daten = { schwelle: ($('cve-schwelle') || {}).value,
                          regulaere_quelle: !!($('cve-regulaer') || {}).checked };
            fetch('/api/system/cve/einstellungen', {
                method: 'PUT', headers: authHeaders({ 'Content-Type': 'application/json' }),
                body: JSON.stringify(daten)
            }).then(function (r) {
                return r.json().catch(function () { return {}; })
                    .then(function (d) { return { ok: r.ok, d: d }; });
            }).then(function (a) {
                if (!st) return;
                if (a.ok) {
                    var gut = '✓ ' + T('common.saved', 'Gespeichert');
                    st.textContent = gut;
                    setTimeout(function () { if (st.textContent === gut) st.textContent = ''; }, 2500);
                } else {
                    // Ein Fehler bleibt stehen (Register).
                    st.textContent = '✗ ' + ((a.d && a.d.detail) || T('security.sandbox_save_fail', 'Speichern fehlgeschlagen'));
                }
            }).catch(function () {
                if (st) st.textContent = '✗ ' + T('security.sandbox_save_fail', 'Speichern fehlgeschlagen');
            });
        },

        // ── Automatische Sicherheitsupdates (unattended-upgrades) ────────
        loadUnattended: function (live) {
            var box = $('sec-unatt-status');
            var btn = $('sec-unatt-verify');
            // Der Trockenlauf simuliert die komplette Installation und darf bis zu
            // 90 s brauchen (Deckel im Backend). Deshalb ansagen, wie lange es
            // dauern kann, und den Knopf sperren – sonst klickt man nach.
            if (live) {
                if (box) box.innerHTML = _kreisel() + esc(T('security.unatt_dryrun_wait',
                    'Trockenlauf läuft – das kann bis zu 45 Sekunden dauern…'));
                if (btn) btn.disabled = true;
            }
            fetch('/api/security/unattended' + (live ? '?live=1' : ''), { headers: authHeaders() })
                .then(function (r) { return r.ok ? r.json() : null; })
                .then(function (d) { Mgr.renderUnattended(d); })
                .catch(function () {})
                .then(function () { if (btn) btn.disabled = false; });
        },

        renderUnattended: function (d) {
            var box = $('sec-unatt-status');
            if (!box) return;
            if (!d) {
                box.innerHTML = '<span style="color:var(--text-muted);">' + esc(T('security.status_na', 'Status nicht verfügbar.')) + '</span>';
                Mgr._schalterZeigen('sec-unatt-an', false, false);
                Mgr._reparierKnopf('sec-unatt-setup', false);
                return;
            }
            function row(ok, label) {
                var mark = ok === true ? '✓' : (ok === false ? '✗' : '?');
                return '<div>' + mark + ' ' + esc(label) + '</div>';
            }
            var head;
            if (d.ok) head = _P('ok') + '<b>' + esc(T('security.unatt_on', 'Aktiv – Sicherheitspatches werden automatisch eingespielt')) + '</b>';
            else if (d.enabled) head = _P('warn') + '<b>' + esc(T('security.unatt_partial', 'Eingeschaltet, aber nicht vollständig eingerichtet')) + '</b>';
            else head = _P('aus') + '<b>' + esc(T('security.unatt_off', 'Aus – Sicherheitspatches müssen von Hand eingespielt werden')) + '</b>';
            Mgr._schalterZeigen('sec-unatt-an', !!d.enabled, true);
            Mgr._reparierKnopf('sec-unatt-setup', !!d.enabled);
            var timers = d.timers || {};
            var rows = ''
                + row(d.package_installed, T('security.ua_row_pkg', 'Paket unattended-upgrades installiert'))
                + row(d.unattended === '1', T('security.ua_row_auto', 'Automatik eingeschaltet (APT::Periodic::Unattended-Upgrade)'))
                + row(d.update_lists === '1', T('security.ua_row_lists', 'Paketindex wird täglich aktualisiert'))
                + row(d.limits_ok, T('security.ua_row_limits', 'Begrenzungen gesetzt: nur Sicherheits-Quelle, kein Neustart, kein Aufräumen'))
                + row(timers['apt-daily.timer'], T('security.ua_row_timer', '{timer} aktiv').replace('{timer}', 'apt-daily.timer'))
                + row(timers['apt-daily-upgrade.timer'], T('security.ua_row_timer', '{timer} aktiv').replace('{timer}', 'apt-daily-upgrade.timer'));
            if (d.security_only === true || d.security_only === false) {
                rows += row(d.security_only, d.security_only
                    ? T('security.ua_dry_ok', 'Trockenlauf: nur Debian-Security-Quelle')
                    : T('security.ua_dry_unklar', 'Trockenlauf: Quelle nicht erkannt – Ausgabe prüfen'));
            }
            var extra = '';
            if (d.origins && d.origins.length) {
                // Der eigentliche Nachweis: was apt WIRKLICH anwendet. apt ergaenzt
                // Listen, deshalb ist die Datei allein keine Aussage.
                extra += '<div style="color:var(--text-muted);font-size:0.75rem;margin-top:4px;">'
                    + esc(T('security.unatt_origins', 'Wirksame Paketquellen')) + ': '
                    + esc(d.origins.join(' · ')) + '</div>';
            }
            if (d.last_run) {
                extra += '<div style="color:var(--text-muted);font-size:0.75rem;margin-top:4px;">'
                    + esc(T('security.unatt_last', 'Letzter Lauf')) + ': ' + esc(d.last_run) + '</div>';
            }
            // Naechster Lauf des Einspiel-Timers (apt_upgrades.zeitplan, Zeit vom
            // systemd selbst). ``null`` heisst UNBEKANNT, nicht "nie" – nur bei
            // ausgeschalteter Automatik ist "keiner geplant" eine belegte Aussage.
            var zp = d.zeitplan || {};
            var naechst;
            if (typeof zp.naechster === 'number' && zp.naechster > 0) {
                naechst = new Date(zp.naechster * 1000).toLocaleString();
            } else if (d.enabled === false) {
                naechst = T('security.unatt_next_aus', 'keiner – die Automatik ist ausgeschaltet');
            } else {
                naechst = T('security.unatt_next_unbekannt', 'nicht ermittelbar');
            }
            extra += '<div style="color:var(--text-muted);font-size:0.75rem;margin-top:4px;">'
                + esc(T('security.unatt_next', 'Nächster geplanter Lauf')) + ': ' + esc(naechst) + '</div>';
            if (d.dry_run) {
                extra += '<pre style="max-height:150px;overflow:auto;background:rgba(var(--fg-rgb),.04);'
                    + 'border-radius:8px;padding:8px;font-size:0.72rem;white-space:pre-wrap;'
                    + 'word-break:break-word;margin-top:6px;">' + esc(d.dry_run) + '</pre>';
            }
            box.innerHTML = '<div style="margin-bottom:6px;">' + head + '</div>'
                + '<div style="line-height:1.75;">' + rows + '</div>' + extra;
        },

        // Schalter wie "RDP erlauben": Rueckfrage, Aktion, danach Stand des Servers
        schaltenUnattended: function (an) {
            var frage = an
                ? T('security.ua_an_frage', 'Automatische Sicherheitsupdates einschalten? Debian-Sicherheitspatches werden danach täglich automatisch eingespielt – ohne Neustart und ohne Aufräumen von Paketen.')
                : T('security.ua_teardown_confirm', 'Automatische Sicherheitsupdates wirklich ausschalten?\n\n'
                    + 'Debian-Sicherheitspatches müssen danach von Hand eingespielt werden. '
                    + 'Die tägliche Aktualisierung des Paketindex bleibt aktiv.');
            if (!window.confirm(frage)) { Mgr._schalterZurueck('sec-unatt-an'); return; }
            Mgr._schalterBelegt('sec-unatt-an');
            return Promise.resolve(an ? Mgr.setupUnattended(true) : Mgr.teardownUnattended())
                .then(function () { Mgr._schalterFrei('sec-unatt-an'); Mgr.loadUnattended(false); });
        },

        // vomSchalter: Knopf ausgeblendet -> "laeuft" im Ergebniskasten (symbol)
        setupUnattended: function (vomSchalter) {
            return Mgr._runAction({
                url: '/api/security/unattended/setup', btn: vomSchalter ? null : 'sec-unatt-setup',
                symbol: !!vomSchalter, result: 'sec-unatt-result',
                busy: T('security.busy_setup', 'Wird eingerichtet…'),
                okMsg: T('security.ua_setup_ok', 'Automatische Sicherheitsupdates aktiv & geprüft.'),
                failMsg: T('security.setup_partial', 'Einrichtung unvollständig – Details:'),
                render: function (s) { Mgr.renderUnattended(s); }
            });
        },

        // Manueller Lauf: laeuft auch bei ausgeschalteter Automatik, mit denselben
        // Begrenzungen (das Backend lehnt ohne sie ab).
        jetztUnattended: function () {
            Mgr._runAction({
                url: '/api/security/unattended/jetzt', btn: 'sec-unatt-jetzt', result: 'sec-unatt-result',
                symbol: true,
                busy: T('security.busy_jetzt', 'Sicherheitsupdates werden eingespielt – das kann mehrere Minuten dauern…'),
                okMsg: T('security.jetzt_ok', 'Manueller Lauf abgeschlossen.'),
                failMsg: T('security.jetzt_fail', 'Manueller Lauf fehlgeschlagen – Details:'),
                render: function (s) { Mgr.renderUnattended(s); },
                confirm: T('security.jetzt_confirm', 'Sicherheitsupdates jetzt einspielen?\n\n'
                    + 'Nur die Debian-Sicherheitsquelle, kein Neustart, kein Aufräumen von Paketen. '
                    + 'Dienste, deren Pakete aktualisiert werden, können kurz neu starten.')
            });
        },

        // Rueckfrage stellt der Schalter (schaltenUnattended); ohne Knopf steht
        // "laeuft" im Ergebniskasten (symbol: true).
        teardownUnattended: function () {
            return Mgr._runAction({
                url: '/api/security/unattended/teardown', result: 'sec-unatt-result', symbol: true,
                busy: T('security.busy_teardown', 'Wird ausgeschaltet…'),
                okMsg: T('security.ua_teardown_ok', 'Automatische Sicherheitsupdates ausgeschaltet.'),
                failMsg: T('security.ua_teardown_partial', 'Ausschalten unvollständig – Details:'),
                render: function (s) { Mgr.renderUnattended(s); }
            });
        },

        // ── Offene Paket-Updates und AIDE-Abgleich ──────────────────────
        // Backend: backend/paket_updates.py + backend/aide_abgleich.py ueber
        // GET /api/security/updates (aendert nichts).
        _updStand: null,
        _aideWecker: null,

        loadUpdates: function () {
            var box = $('sec-upd-status');
            if (box) box.textContent = T('security.upd_laedt', 'Wird geladen…');
            fetch('/api/security/updates', { headers: authHeaders() })
                .then(function (r) { return r.ok ? r.json() : null; })
                .then(function (d) {
                    Mgr.renderUpdates(d);
                    // Jeder Knopf dieses Abschnitts (aktualisieren, uebernehmen,
                    // pruefen, einspielen) endet hier. Der Server hat die
                    // Ueberwachung bei Bedarf schon nachgezogen – die Zahnrad-Badge
                    // soll das sofort zeigen, nicht erst beim naechsten 60-s-Takt.
                    if (d && window.JarvisSettingsBtn && window.JarvisSettingsBtn.aktualisiere) {
                        window.JarvisSettingsBtn.aktualisiere();
                    }
                })
                .catch(function () { Mgr.renderUpdates(null); });
        },

        renderUpdates: function (d) {
            var box = $('sec-upd-status'), liste = $('sec-upd-liste'), ns = $('sec-upd-neustart');
            if (!box) return;
            Mgr._updStand = d;
            var ein = $('sec-upd-einspielen');
            if (!d || d.ok === false) {
                box.textContent = T('security.upd_fehler', 'Offene Updates nicht ermittelbar') + (d && d.fehler ? ': ' + d.fehler : '.');
                if (liste) liste.innerHTML = '';
                if (ein) ein.disabled = true;
                Mgr.renderAide(d && d.aide);
                return;
            }
            var pakete = d.pakete || [];
            var sich = pakete.filter(function (p) { return p.sicherheit; }).length;
            var kopf;
            if (!pakete.length) kopf = _P('ok') + '<b>' + esc(T('security.upd_keine', 'Keine offenen Updates')) + '</b>';
            else kopf = _P('warn') + '<b>' + esc(T('security.upd_anzahl', '{n} offene Updates').replace('{n}', pakete.length)) + '</b>'
                + (sich ? ' · ' + esc(T('security.upd_davon_sich', 'davon {n} aus der Sicherheitsquelle').replace('{n}', sich)) : '');
            if (d.index_alter) {
                kopf += '<div style="color:var(--text-muted);font-size:0.75rem;margin-top:4px;">'
                    + esc(T('security.upd_index', 'Paketliste vom')) + ' ' + esc(fmtTs(d.index_alter)) + '</div>';
            }
            box.innerHTML = kopf;
            if (ein) ein.disabled = !pakete.length;
            if (liste) {
                var h = '';
                if (pakete.length) {
                    h += '<div class="sec-scrollbox" style="max-height:220px;font-size:0.76rem;line-height:1.6;margin-top:6px;">';
                    pakete.forEach(function (p) {
                        h += '<div><b>' + esc(p.name) + '</b> <span style="color:var(--text-muted);">'
                            + esc(p.von || '–') + ' → ' + esc(p.nach) + ' · ' + esc(p.quelle || '') + '</span>'
                            + (p.sicherheit ? ' <b>' + esc(T('security.upd_sicherheit', 'Sicherheit')) + '</b>' : '') + '</div>';
                    });
                    h += '</div>';
                }
                if ((d.zurueckgehalten || []).length) {
                    h += '<div style="color:var(--text-muted);font-size:0.75rem;margin-top:4px;">'
                        + esc(T('security.upd_zurueck', 'Zurückgehalten (brauchen neue oder entfernte Pakete, werden nicht eingespielt)'))
                        + ': ' + esc(d.zurueckgehalten.join(', ')) + '</div>';
                }
                liste.innerHTML = h;
            }
            if (ns) {
                var n = d.neustart || {}, dienste = n.dienste || [], t = '';
                if (n.kernel_neustart || d.server_neustart) {
                    t += '<div>' + _P('warn') + esc(T('security.upd_server_neustart',
                        'Ein neuer Kernel oder eine Systembibliothek ist installiert – wirksam erst nach einem Neustart des Servers.'))
                        + (n.kernel_neu ? ' (' + esc(n.kernel_aktuell || '?') + ' → ' + esc(n.kernel_neu) + ')' : '') + '</div>';
                }
                if (dienste.length) {
                    t += '<div style="margin-top:4px;">' + esc(T('security.upd_dienste',
                        'Diese Dienste laufen noch mit dem alten Programmstand:')) + '</div>'
                        + '<div style="line-height:2;">';
                    dienste.forEach(function (x) {
                        t += '<div><code>' + esc(x.name) + '</code> ';
                        if (x.neustartbar) {
                            t += '<button type="button" class="sec-btn small" data-dienst="' + esc(x.name) + '">'
                                + esc(T('security.upd_neustart_btn', 'Neu starten')) + '</button>';
                        } else {
                            t += '<span style="color:var(--text-muted);">' + esc(T('security.upd_nur_server', 'nur mit einem Neustart des Servers')) + '</span>';
                        }
                        t += '</div>';
                    });
                    t += '</div>';
                } else if (n.verfuegbar === false) {
                    t += '<div style="color:var(--text-muted);">' + esc(T('security.upd_kein_needrestart',
                        'Ob Dienste neu starten müssen, ist auf diesem Server nicht ermittelbar.')) + '</div>';
                }
                ns.innerHTML = t;
            }
            Mgr.renderAide(d.aide);
        },

        renderAide: function (a) {
            var box = $('sec-aide-status'), liste = $('sec-aide-liste'), ue = $('sec-aide-uebernehmen');
            if (!box) return;
            if (ue) ue.style.display = 'none';
            if (liste) liste.innerHTML = '';
            // Die Ueberschrift steht seit 2026-11-24 als eigene Gruppe im Markup
            // (security.section_aide) – hier nur noch der Zustand.
            if (!a || a.fehler) {
                box.innerHTML = esc(T('security.aide_unbekannt', 'Zustand nicht ermittelbar')) + (a && a.fehler ? ': ' + esc(a.fehler) : '');
                return;
            }
            var z = a.zustand || {}, h = '';
            // Schalter: fehlt das Feld (aelterer Broker), gilt die Pruefung als an
            var aktiv = a.aktiv !== false;
            var schalter = $('sec-aide-an');
            if (schalter) {
                schalter.checked = aktiv;
                schalter.disabled = !a.eingerichtet;
            }
            if (!aktiv) {
                var pk = $('sec-aide-pruefen');
                if (pk) pk.style.display = 'none';
                box.innerHTML = _P('aus') + esc(T('security.aide_ausgeschaltet',
                    'Ausgeschaltet – der Server wird nicht mehr auf veränderte Dateien geprüft, und es kommen keine Meldungen dazu.'))
                    + (a.aus_von ? ' (' + esc(T('security.aide_von', 'von')) + ' ' + esc(a.aus_von) + ')' : '');
                return;
            }
            var pk2 = $('sec-aide-pruefen');
            if (pk2) pk2.style.display = '';
            // "start --no-block" kehrt zurueck, BEVOR systemd die Unit aktiviert –
            // das Nachladen direkt danach sah "inactive" und zeigte den alten
            // Bericht ohne Kreis (ECHT 2026-11-25). Deshalb gilt ein frisch
            // ausgeloester Start bis AIDE_START_FRIST als laufend.
            var frisch = !!Mgr._aideStart && (Date.now() - Mgr._aideStart) < Mgr.AIDE_START_FRIST;
            if (a.laeuft) Mgr._aideStart = 0;
            var laeuft = !!a.eingerichtet && (!!a.laeuft || frisch);
            var knopf = $('sec-aide-pruefen');
            if (knopf) knopf.disabled = laeuft;
            var meld = $('sec-aide-result');
            if (meld && meld.getAttribute('data-aide-start')) {
                if (laeuft) {
                    meld.innerHTML = _kreisel() + '<b>' + esc(T('security.aide_gestartet',
                        'Prüfung gestartet – das Ergebnis erscheint hier nach einigen Minuten.')) + '</b>';
                } else {
                    // Pruefung beendet: das Ergebnis steht jetzt im Zustand darueber.
                    meld.removeAttribute('data-aide-start');
                    meld.style.display = 'none';
                    meld.innerHTML = '';
                }
            }
            if (!a.eingerichtet) {
                h += _P('aus') + esc(T('security.aide_nicht_eingerichtet',
                    'Der automatische Abgleich ist auf diesem Server nicht eingerichtet (Härtung B7).'));
            } else if (laeuft) {
                h += _kreisel() + esc(T('security.aide_laeuft', 'Die Prüfung läuft gerade – das dauert einige Minuten.'));
                // Nachladen, solange sie laeuft – nur ein Wecker zugleich, und nur
                // solange der Abschnitt im Dokument steht. Solange systemd den
                // Start noch nicht meldet, kurz nachfragen.
                if (!Mgr._aideWecker) {
                    Mgr._aideWecker = setTimeout(function () {
                        Mgr._aideWecker = null;
                        if ($('sec-aide-status')) Mgr.loadUpdates();
                    }, a.laeuft ? 60000 : 5000);
                }
            } else if (!z.zustand) {
                h += _P('aus') + esc(T('security.aide_noch_nie', 'Noch kein Abgleich gelaufen.'));
            } else if (z.zustand === 'uebernommen') {
                h += _P('ok') + esc(T('security.aide_uebernommen', 'Alle Änderungen erklärt, neuer Vergleichsstand übernommen'))
                    + (z.uebernommen_von && z.uebernommen_von !== 'automatisch'
                        ? ' (' + esc(T('security.aide_von', 'von')) + ' ' + esc(z.uebernommen_von) + ')' : '');
            } else if (z.zustand === 'unveraendert') {
                h += _P('ok') + esc(T('security.aide_unveraendert', 'Keine Änderungen seit dem letzten Stand'));
            } else if (z.zustand === 'offen' && (z.ki || {}).stand === 'wartet') {
                // Erst sieht die KI-Pruefung durch (backend/aide_ki.py) – bis dahin gibt es nichts zu tun.
                h += _kreisel() + esc(T('security.aide_ki_laeuft', 'Die KI-Prüfung sieht {n} Änderungen durch – bis dahin ist nichts zu tun.')
                    .replace('{n}', z.ki.n || z.offen_anzahl || 0));
            } else if (z.zustand === 'offen') {
                h += _P('warn') + '<b>' + esc(T('security.aide_offen', '{n} Änderungen nicht erklärt – bitte durchsehen')
                    .replace('{n}', z.offen_anzahl || 0)) + '</b>';
                if (z.grund) h += '<br>' + esc(z.grund);
                if (ue) { ue.style.display = ''; ue.setAttribute('data-kennung', z.kennung || ''); }
            } else {
                h += _P('err') + esc(T('security.aide_fehler', 'Abgleich gescheitert')) + (z.grund ? ': ' + esc(z.grund) : '');
            }
            var zeilen = [];
            if (typeof z.zeit === 'number') zeilen.push(T('security.aide_letzter', 'Letzter Abgleich') + ': ' + fmtTs(z.zeit));
            if (typeof a.naechste_pruefung === 'number') zeilen.push(T('security.aide_naechste', 'Nächste Prüfung') + ': ' + fmtTs(a.naechste_pruefung));
            var erk = z.erklaert || {}, erkTxt = Object.keys(erk).map(function (k) { return k + ' ' + erk[k]; }).join(' · ');
            if (erkTxt) zeilen.push(T('security.aide_erklaert', 'Erklärt') + ': ' + erkTxt);
            if (z.quelle) zeilen.push(T('security.aide_quelle', 'Signierter Stand der Anwendung') + ': ' + z.quelle);
            zeilen.forEach(function (t) {
                h += '<div style="color:var(--text-muted);font-size:0.75rem;margin-top:2px;">' + esc(t) + '</div>';
            });
            if ((z.ki || {}).stand === 'fehler') {
                h += '<div style="color:var(--text-muted);font-size:0.75rem;margin-top:2px;">' + esc(T('security.aide_ki_fehler',
                    'Ohne Einschätzung der KI-Prüfung')) + (z.ki.grund ? ': ' + esc(z.ki.grund) : '') + '</div>';
            }
            box.innerHTML = h;
            if (liste && z.zustand === 'offen' && (z.offen || []).length && (z.ki || {}).stand !== 'wartet') {
                liste.innerHTML = Mgr._aideTabelle(z);
            }
            if (liste) liste.innerHTML += Mgr._aideErledigt(z);
        },

        // Offene Eintraege als Tabelle: Datei | Aenderung | Einschaetzung der KI,
        // je Zeile ein Knopf fuer die Einzeluebernahme (2026-12-08; vorher eine
        // Fliesstextliste, in der Pfad, Grund und KI-Text ineinanderliefen).
        _aideTabelle: function (z) {
            var art = { neu: T('security.aide_art_neu', 'neu'), entfernt: T('security.aide_art_entfernt', 'entfernt'),
                geaendert: T('security.aide_art_geaendert', 'geändert') };
            var h = '<div class="sec-scrollbox sec-aide-box"><table class="audit-table sec-aide-tab"><thead><tr>'
                + '<th>' + esc(T('security.aide_sp_datei', 'Datei')) + '</th>'
                + '<th>' + esc(T('security.aide_sp_aenderung', 'Änderung')) + '</th>'
                + '<th>' + esc(T('security.aide_sp_ki', 'Einschätzung der KI')) + '</th>'
                + '</tr></thead><tbody>';
            z.offen.forEach(function (e) {
                h += '<tr><td class="sec-aide-pfad"><code>' + esc(e.pfad) + '</code></td>'
                    + '<td><span class="sec-aide-art">' + esc(art[e.art] || e.art) + '</span>'
                    + (e.warum ? '<div class="sec-aide-warum">' + esc(e.warum) + '</div>' : '') + '</td>'
                    + '<td><div class="sec-aide-ki-zelle"><span class="sec-aide-ki">'
                    + (e.ki ? esc(e.ki) : '<span class="sec-aide-leer">' + esc(T('security.aide_ki_keine', 'keine Einschätzung')) + '</span>')
                    + '</span>'
                    + (e.id ? '<button type="button" class="sec-btn small" data-aide-eintrag="' + esc(e.id) + '" title="'
                        + esc(T('security.aide_einzeln_tip', 'Nur diese Änderung als erklärt übernehmen')) + '">'
                        + esc(T('security.aide_einzeln', 'Übernehmen')) + '</button>' : '')
                    + '</div></td></tr>';
            });
            h += '</tbody></table></div>';
            if ((z.offen_anzahl || 0) > z.offen.length) {
                h += '<div style="color:var(--text-muted);font-size:0.74rem;">' + esc(T('security.aide_weitere', '… und {n} weitere')
                    .replace('{n}', z.offen_anzahl - z.offen.length)) + '</div>';
            }
            return h;
        },

        aideEintragUebernehmen: function (eintrag, knopf) {
            var z = (((Mgr._updStand || {}).aide || {}).zustand) || {};
            var e = (z.offen || []).filter(function (x) { return x && x.id === eintrag; })[0];
            if (!e) return;
            var letzte = (z.offen_anzahl || 0) <= 1;
            var frage = T('security.aide_einzeln_confirm', 'Diese Änderung als erklärt übernehmen?\n\n{pfad}\n\n'
                + 'Sie gilt danach als erklärt, solange die Datei unverändert bleibt. Ihr Name steht im Sicherheitsprotokoll.')
                .replace('{pfad}', e.pfad || '')
                + (letzte ? '\n\n' + T('security.aide_einzeln_letzte',
                    'Das ist die letzte offene Änderung: danach wird der neue Vergleichsstand übernommen.') : '');
            if (!window.confirm(frage)) return;
            // Freigabe-Code: der Broker prueft ihn (Befund Q6) – null = abgebrochen
            var code = Mgr._freigabeCode();
            if (code === null) return;
            if (knopf) knopf.disabled = true;
            Mgr._postJson('/api/security/aide/eintrag-uebernehmen', { kennung: z.kennung || '', eintrag: eintrag, nachweis: code }, 'sec-aide-result',
                T('security.aide_einzeln_ok', 'Änderung übernommen.'), T('security.aide_ue_fail', 'Nicht übernommen'),
                function () { Mgr.loadUpdates(); });
        },

        // Was ohne Zutun erledigt ist: vermerkte Eingriffe und Freigaben der
        // KI-Pruefung. Eingeklappt – zum Nachschlagen, nicht zum Durchsehen.
        _aideErledigt: function (z) {
            var block = function (titel, zeilen) {
                return zeilen.length ? '<details style="margin-top:6px;font-size:0.75rem;"><summary style="cursor:pointer;color:var(--text-muted);">'
                    + esc(titel) + '</summary><div class="sec-scrollbox" style="max-height:220px;line-height:1.6;margin-top:4px;">'
                    + zeilen.join('') + '</div></details>' : '';
            };
            var vermerkt = (z.vermerkt || []).map(function (g) {
                var pfade = (g.heikle_pfade || []).concat(g.pfade || []);
                return '<div><b>' + esc(g.grund || '') + '</b> <span style="color:var(--text-muted);">' + esc(fmtTs(g.zeit)) + ' · '
                    + esc(g.wer || '') + '</span><div style="padding-left:12px;"><code>' + pfade.slice(0, 20).map(esc).join('</code>, <code>') + '</code>'
                    + (g.n > Math.min(pfade.length, 20) ? ' ' + esc(T('security.aide_weitere', '… und {n} weitere').replace('{n}', g.n - Math.min(pfade.length, 20))) : '')
                    + '</div></div>';
            });
            var frei = (z.ki_frei || []).map(function (e) {
                return '<div><code>' + esc(e.pfad) + '</code> <span style="color:var(--text-muted);">' + esc(e.ki || '') + '</span></div>';
            });
            var einzeln = (z.angenommen || []).map(function (e) {
                return '<div><code>' + esc(e.pfad) + '</code> <span style="color:var(--text-muted);">' + esc(e.wer || '')
                    + (typeof e.zeit === 'number' ? ' · ' + esc(fmtTs(e.zeit)) : '') + '</span></div>';
            });
            return block(T('security.aide_vermerkt', 'Vermerkte Eingriffe ({n}) – erledigt').replace('{n}', vermerkt.length), vermerkt)
                + block(T('security.aide_ki_frei', 'Von der KI-Prüfung erledigt ({n})').replace('{n}', frei.length), frei)
                + block(T('security.aide_einzeln_erledigt', 'Einzeln übernommen ({n})').replace('{n}', einzeln.length), einzeln);
        },

        // Ergebnis eines Aufrufs mit JSON-Rumpf direkt unter seinem Knopf
        _postJson: function (url, rumpf, resultId, okMsg, failMsg, nachher) {
            var out = $(resultId);
            fetch(url, { method: 'POST', headers: authHeaders({ 'Content-Type': 'application/json' }),
                body: JSON.stringify(rumpf || {}) })
                .then(function (r) { return r.json().catch(function () { return {}; }); })
                .then(function (d) {
                    d = d || {};
                    if (out) {
                        out.style.display = 'block';
                        out.style.borderColor = d.ok ? 'rgba(var(--success-rgb),0.5)' : 'rgba(var(--danger-rgb),0.5)';
                        out.style.background = d.ok ? 'rgba(var(--success-rgb),0.1)' : 'rgba(var(--danger-rgb),0.1)';
                        var grund = !d.ok && d.grund ? Mgr._codeGrund(d) : (d.fehler || d.error);
                        out.innerHTML = '<b>' + esc(d.ok ? okMsg : failMsg) + '</b>'
                            + (!d.ok && grund ? '<br>' + esc(grund) : '');
                    }
                    if (nachher) nachher(d);
                })
                .catch(function () {
                    if (out) { out.style.display = 'block'; out.textContent = T('security.upd_netz', 'Keine Antwort vom Server.'); }
                    // Auch ohne Antwort den Folgeschritt rufen – sonst bleibt z. B. ein gesperrter Knopf gesperrt.
                    if (nachher) nachher({ ok: false });
                });
        },

        einspielenUpdates: function () {
            var n = ((Mgr._updStand || {}).pakete || []).length;
            Mgr._runAction({
                url: '/api/security/updates/einspielen', btn: 'sec-upd-einspielen', result: 'sec-upd-result',
                busy: T('security.upd_busy', 'Updates werden eingespielt – das kann mehrere Minuten dauern…'),
                okMsg: T('security.upd_ok', 'Updates eingespielt.'),
                failMsg: T('security.upd_fail', 'Einspielen unvollständig – Details:'),
                render: function () { Mgr.loadUpdates(); },
                confirm: T('security.upd_confirm', '{n} Updates jetzt einspielen?\n\n'
                    + 'Nur vorhandene Pakete werden gehoben, nichts wird entfernt, kein Dienst wird neu gestartet. '
                    + 'Danach startet die Integritätsprüfung.').replace('{n}', n)
            });
        },

        neustartDienst: function (dienst) {
            if (!dienst) return;
            var selbst = dienst === 'jarvis.service' || dienst === 'jarvis-broker.service';
            var frage = T('security.upd_neustart_confirm', '{dienst} jetzt neu starten?').replace('{dienst}', dienst)
                + (selbst ? '\n\n' + T('security.upd_neustart_selbst',
                    'Das ist diese Anwendung selbst: sie ist danach einige Sekunden nicht erreichbar.') : '');
            if (!window.confirm(frage)) return;
            Mgr._postJson('/api/security/updates/neustart', { dienst: dienst }, 'sec-upd-result',
                T('security.upd_neustart_ok', 'Neustart ausgelöst.'), T('security.upd_neustart_fail', 'Neustart nicht möglich'),
                function (d) { if (d.ok && !d.verzoegert) Mgr.loadUpdates(); });
        },

        // So lange gilt ein ausgeloester Start als laufend, auch wenn systemd die
        // Unit noch nicht als aktiv meldet (Speicherpruefung, Startverzoegerung).
        AIDE_START_FRIST: 120000,

        aidePruefen: function () {
            var knopf = $('sec-aide-pruefen'), out = $('sec-aide-result');
            if (knopf) knopf.disabled = true;
            // Laufender Vorgang = drehender Kreis – schon waehrend der Anfrage.
            if (out) {
                out.removeAttribute('data-aide-start');
                out.style.display = 'block';
                out.style.borderColor = 'var(--border)';
                out.style.background = 'transparent';
                out.innerHTML = _kreisel() + esc(T('security.aide_startet', 'Prüfung wird gestartet…'));
            }
            Mgr._postJson('/api/security/aide/pruefen', {}, 'sec-aide-result',
                T('security.aide_gestartet', 'Prüfung gestartet – das Ergebnis erscheint hier nach einigen Minuten.'),
                T('security.aide_start_fail', 'Prüfung nicht gestartet'),
                function (d) {
                    if (d && d.ok) {
                        Mgr._aideStart = Date.now();
                        if (out) {
                            out.setAttribute('data-aide-start', '1');
                            out.innerHTML = _kreisel() + '<b>' + esc(T('security.aide_gestartet',
                                'Prüfung gestartet – das Ergebnis erscheint hier nach einigen Minuten.')) + '</b>';
                        }
                    } else if (knopf) {
                        knopf.disabled = false;
                    }
                    Mgr.loadUpdates();
                });
        },

        // Integritaetspruefung ein-/ausschalten. Ausschalten lockert die Ueberwachung:
        // Rueckfrage + Freigabe-Code (prueft der Broker). Abbruch stellt den Schalter zurueck.
        aideSchalten: function (an) {
            var schalter = $('sec-aide-an');
            function zurueck() { if (schalter) schalter.checked = !an; }
            var frage = an
                ? T('security.aide_an_confirm', 'Integritätsprüfung wieder einschalten? Die nächste Prüfung zeigt alle Änderungen seit dem letzten Vergleichsstand.')
                : T('security.aide_aus_confirm', 'Integritätsprüfung ausschalten?\n\nDer Server wird dann nicht mehr auf veränderte Dateien geprüft – auch nicht auf Änderungen an Zugängen oder Programmen. Das Ausschalten wird per E-Mail gemeldet.');
            if (!window.confirm(frage)) { zurueck(); return; }
            var rumpf = { an: !!an };
            if (!an) {
                var code = Mgr._freigabeCode();
                if (code === null) { zurueck(); return; }
                rumpf.nachweis = code;
            }
            if (schalter) schalter.disabled = true;
            Mgr._postJson('/api/security/aide/schalten', rumpf, 'sec-aide-result',
                an ? T('security.aide_an_ok', 'Integritätsprüfung eingeschaltet.') : T('security.aide_aus_ok', 'Integritätsprüfung ausgeschaltet.'),
                T('security.aide_schalten_fail', 'Nicht umgeschaltet'),
                function () { Mgr.loadUpdates(); });
        },

        aideUebernehmen: function () {
            var z = (((Mgr._updStand || {}).aide || {}).zustand) || {};
            var b = $('sec-aide-uebernehmen');
            var kennung = (b && b.getAttribute('data-kennung')) || '';
            if (!window.confirm(T('security.aide_confirm', '{n} nicht erklärte Änderungen als neuen Vergleichsstand übernehmen?\n\n'
                    + 'Bestätigen Sie nur, wenn Sie jede Änderung zuordnen können. Ihr Name steht danach im Sicherheitsprotokoll.')
                    .replace('{n}', z.offen_anzahl || 0))) return;
            var code = Mgr._freigabeCode();
            if (code === null) return;
            Mgr._postJson('/api/security/aide/uebernehmen', { kennung: kennung, nachweis: code }, 'sec-aide-result',
                T('security.aide_ue_ok', 'Neuer Vergleichsstand übernommen.'), T('security.aide_ue_fail', 'Nicht übernommen'),
                function () { Mgr.loadUpdates(); });
        },

        // Sichtbare Laenge der Verstossliste; der Rest ist per Scrollbalken erreichbar.
        VIOL_VISIBLE: 50,

        /* Begrenzt die Liste auf VIOL_VISIBLE Eintraege.
         *
         * Gemessen statt per fester CSS-Hoehe: ein Eintrag ist je nach Detail-
         * und Anfrage-Zeile ein bis drei Zeilen hoch, eine feste Hoehe wuerde also
         * je nach Inhalt mitten in einen Eintrag schneiden oder zu viel Luft lassen. */
        applyViolLimit: function () {
            var box = $('sec-viol-list');
            if (!box) return;
            var rows = box.querySelectorAll('.sec-viol-row');
            if (rows.length <= Mgr.VIOL_VISIBLE) {
                box.style.maxHeight = '';
                box.classList.remove('sec-scrollbox');
                return;
            }
            var h = 0;
            for (var i = 0; i < Mgr.VIOL_VISIBLE; i++) h += rows[i].offsetHeight;
            // Im EINGEKLAPPTEN Abschnitt sind alle Hoehen 0. Dann nichts setzen –
            // maxHeight:0 haette die Liste beim Aufklappen unsichtbar gemacht.
            // Nachgemessen wird beim Aufklappen (bindViolRemeasure).
            if (h <= 0) return;
            box.style.maxHeight = h + 'px';
            box.classList.add('sec-scrollbox');
        },

        /* Nachmessen, sobald die Liste sichtbar wird. ZWEI Ebenen koennen sie
         * verbergen, beide muessen gebunden werden:
         *   1. der Abschnitt "Angriffspraevention" (Klick auf die Kopfzeile;
         *      app.js hat dort einen eigenen Handler, unser setTimeout wartet auf
         *      dessen display-Umschaltung)
         *   2. der Unter-Container "Letzte Zugriffs-Verstoesse" (<details>, das
         *      'toggle'-Ereignis)
         * Ohne (2) bliebe die Liste nach dem Aufklappen unbegrenzt lang, weil beim
         * Rendern im geschlossenen Zustand nichts messbar war. */
        bindViolRemeasure: function () {
            var hdr = $('sec-sect-incidents-hdr');
            if (hdr && !hdr._violBound) {
                hdr._violBound = true;
                hdr.addEventListener('click', function () {
                    setTimeout(Mgr.applyViolLimit, 0);
                });
            }
            var sub = $('sec-sub-viol');
            if (sub && !sub._violBound) {
                sub._violBound = true;
                sub.addEventListener('toggle', function () {
                    if (sub.open) Mgr.applyViolLimit();
                });
            }
        },

        /* Warum ein Eintrag als GRENZE eingestuft ist – die Begruendung, die der
         * Administrator braucht, um ihn zu uebergehen.
         *
         * Reihenfolge ist Absicht: zuerst der im Eintrag GESPEICHERTE Grund
         * (Altbestand aus deploy/security/reclassify_violations.py und die
         * nur protokollierten Fremdtext-Vorfaelle aus `logonly` tragen ihn),
         * sonst aus dem Muster abgeleitet. Ein abgeleiteter Text ist
         * uebersetzbar, ein gespeicherter nicht – deshalb wird der abgeleitete
         * bevorzugt, wo es einen gibt, und der gespeicherte ist der Rueckfall
         * fuer alles, was diese Zuordnung nicht kennt.
         * Ohne Zuordnung UND ohne gespeicherten Grund bleibt eine allgemeine,
         * aber wahre Aussage – nie eine leere Zeile: ein Abzeichen ohne
         * Erklaerung ist eine Zumutung. */
        SOFT_GRUENDE: {
            'blocked-tool': ['security.soft_tool',
                'Werkzeugwahl des Modells – vom Benutzer weder angefordert noch vermeidbar'],
            'fs-deny': ['security.soft_fs',
                'geratener Pfad außerhalb der Arbeitsbereiche – kein Secret-/System-Ziel'],
            'shell-write': ['security.soft_write',
                'Schreibziel außerhalb /tmp, aber kein System-/Secret-Bereich'],
            'injektion-erkannt': ['security.soft_fremdtext',
                'nur protokolliert – der Text stammt von einem Fremden, dieser Eintrag sperrt nichts']
        },
        softGrund: function (v) {
            var m = Mgr.SOFT_GRUENDE[v.pattern] || Mgr.SOFT_GRUENDE[v.kind];
            if (m) return T(m[0], m[1]);
            if (v.soft_reason) return String(v.soft_reason);
            return T('security.soft_generic', 'Sandbox-Grenze – zählt nicht zur Sperre');
        },
        /* '3 Verstöße · 41 Grenzen' statt einer Gesamtzahl. Eine Summe aus beidem
         * sagt nichts: die eine Haelfte sperrt Konten, die andere ist per
         * Definition harmlos. */
        violCount: function (hart, weich) {
            var teile = [];
            function n(z, sg, pl, dsg, dpl) {
                return z + ' ' + (z === 1 ? T(sg, dsg) : T(pl, dpl));
            }
            if (hart) teile.push(n(hart, 'security.viol_sg_hard', 'security.viol_pl_hard', 'Verstoß', 'Verstöße'));
            if (weich) teile.push(n(weich, 'security.viol_sg_soft', 'security.viol_pl_soft', 'Grenze', 'Grenzen'));
            return teile.length ? '(' + teile.join(' · ') + ')' : '';
        },

        /* Filter "nur Verstoesse". GEMERKT, nicht pro Aufruf neu: einen Filter,
         * den man nach jedem Laden erneut setzen muss, benutzt niemand.
         * Das ist nur vertretbar, WEIL der Zaehler in der Kopfzeile weiterhin
         * beide Gesamtzahlen nennt und die Liste ausdruecklich sagt, wie viele
         * Eintraege sie ausblendet – sonst haelt ein Administrator eine
         * gefilterte Liste fuer den ganzen Bestand (dieselbe Regel wie bei
         * cron_list, das die ANZAHL ausgeblendeter Auftraege nennt). */
        VIOL_FILTER_KEY: 'jarvis_sec_viol_nur_hart',
        _violAlle: null,
        /* Zahlen OHNE jeden Filter – der Zaehler in der Kopfzeile nennt sie
         * auch dann, wenn die Liste gefiltert ist. */
        _violGesamt: null,
        /* Der gerade angewandte Benutzer-Filter. GELESEN wird immer dieser
         * Wert, nie das Pulldown: waehrend eines laufenden Abrufs kann dort
         * schon etwas anderes stehen, und die Zeile ueber der Liste soll den
         * Filter benennen, zu dem die Liste WIRKLICH gehoert. */
        _violUser: '',
        nurHart: function () {
            try { return localStorage.getItem(Mgr.VIOL_FILTER_KEY) === '1'; }
            catch (e) { return false; }
        },
        bindViolFilter: function () {
            var cb = $('sec-viol-onlyhard');
            if (!cb || cb._violBound) return;
            cb._violBound = true;
            cb.checked = Mgr.nurHart();
            cb.addEventListener('change', function () {
                try { localStorage.setItem(Mgr.VIOL_FILTER_KEY, cb.checked ? '1' : '0'); }
                catch (e) { /* privater Modus: der Filter gilt dann nur fuer diese Sitzung */ }
                // Neu zeichnen aus dem GEMERKTEN Vollbestand, nicht aus dem DOM:
                // die gefilterte Liste kennt die ausgeblendeten Eintraege nicht mehr.
                Mgr.renderViolations(Mgr._violAlle || []);
            });
        },

        /* Holt die Vorfaelle – mit dem gewaehlten Benutzer als SERVER-seitigem
         * Filter.
         *
         * ⚠ WARUM NICHT IM CLIENT GEFILTERT: der Endpunkt gibt die neuesten 150
         * ueber ALLE Benutzer heraus, gespeichert sind aber bis zu 100 JE
         * BENUTZER. Wer die 150 holt und dann filtert, zeigt nicht "die letzten
         * N von X", sondern "Xs Anteil an den letzten 150". Gemessen an einem
         * Bestand mit drei Benutzern: **0 statt 40** Eintraege – der Filter
         * haette dem Administrator eine leere Liste gezeigt, obwohl es 40 gibt.
         * Dieselbe Lehre wie beim Wissensgruppen-Filter, der deshalb IN die
         * Suche gehoert und nicht dahinter. */
        loadViolations: function () {
            var url = '/api/security/violations';
            var sel = $('sec-viol-user');
            var u = sel ? sel.value : '';
            if (u) url += '?user=' + encodeURIComponent(u);
            return fetch(url, { headers: authHeaders() })
                .then(function (r) { return r.ok ? r.json() : null; })
                .then(function (d) {
                    if (!d) return;
                    Mgr._violUser = u;
                    Mgr._violGesamt = d.gesamt || null;
                    Mgr.fuelleViolUser(d.users || []);
                    Mgr.renderViolations(d.violations || []);
                })
                .catch(function () {});
        },

        /* Baut das Benutzer-Pulldown. Die Liste kommt aus dem GANZEN Speicher
         * (nicht aus den angezeigten 150) – sonst fehlte im Pulldown genau der
         * Benutzer, dessen Eintraege alle aelter sind, und man haette keinen
         * Weg zu Daten, die es gibt.
         *
         * Die getroffene Wahl bleibt beim Neuaufbau stehen; ein Benutzer, der
         * inzwischen aus dem Speicher gefallen ist, wird ausdruecklich
         * beibehalten – sonst spraenge die Auswahl beim naechsten Laden
         * wortlos auf "Alle" zurueck und die Liste zeigte etwas anderes, als
         * das Pulldown behauptet. */
        fuelleViolUser: function (users) {
            var sel = $('sec-viol-user');
            if (!sel) return;
            if (!sel._violBound) {
                sel._violBound = true;
                sel.addEventListener('change', function () { Mgr.loadViolations(); });
            }
            var cur = sel.value;
            var alle = (users || []).slice();
            if (cur && alle.indexOf(cur) === -1) alle.push(cur);
            sel.innerHTML = '';
            var o0 = document.createElement('option');
            o0.value = '';
            o0.textContent = T('security.viol_all_users', 'Alle Benutzer');
            sel.appendChild(o0);
            alle.forEach(function (u) {
                var o = document.createElement('option');
                // textContent, nicht innerHTML: der Name kommt aus dem
                // Anmeldefeld eines Fremden und landet in der Admin-Flaeche.
                o.value = u; o.textContent = u;
                if (u === cur) o.selected = true;
                sel.appendChild(o);
            });
            // Ein Pulldown ohne Auswahl ist Rauschen – aber nur verbergen, wenn
            // es wirklich nichts zu waehlen gibt (und nie, solange ein Filter
            // aktiv ist: sonst verschwaende der Weg zurueck zu "Alle").
            var row = $('sec-viol-filterrow');
            if (row) row.hidden = !alle.length && !cur;
        },

        renderViolations: function (list) {
            var box = $('sec-viol-list');
            if (!box) return;
            Mgr._violAlle = list;
            Mgr.bindViolRemeasure();
            Mgr.bindViolFilter();
            // Anzahl in die Kopfzeile des Unter-Containers: der startet zu, ohne die
            // Zahl waere nicht erkennbar, ob sich das Aufklappen lohnt.
            var hart = 0, weich = 0;
            list.forEach(function (v) { if (v.soft) weich++; else hart++; });
            // Der Zaehler nennt IMMER den Gesamtbestand – auch bei aktivem Filter.
            // Er ist die Aussage darueber, was passiert ist; der Filter bestimmt
            // nur, was gerade auf dem Bildschirm steht. Beim Benutzer-Filter ist
            // dieser Bestand NICHT mehr aus `list` ableitbar (der Server hat schon
            // gefiltert) – deshalb liefert der Endpunkt `gesamt` mit. Ohne das
            // Feld (aelteres Backend) gilt die Liste selbst, also das Verhalten
            // von vorher.
            var uf = Mgr._violUser || '';
            var g = Mgr._violGesamt
                || { hart: hart, weich: weich, anzahl: list.length };
            var cnt = $('sec-viol-count');
            if (cnt) cnt.textContent = g.anzahl ? Mgr.violCount(g.hart, g.weich) : '';
            var filter = Mgr.nurHart();
            var box2 = $('sec-viol-onlyhard-box');
            // Ein Filter ohne etwas zu filtern ist Rauschen – aber nur ausblenden,
            // wenn es GAR NICHTS gibt: waere er bei "0 Grenzen" weg, verschwaende
            // ein Bedienelement, dessen Zustand gemerkt ist (und der Benutzer
            // wuesste nicht, warum spaeter wieder etwas fehlt). Massgeblich ist
            // der Gesamtbestand, nicht die gefilterte Liste – sonst verschwindet
            // das Kaestchen, sobald ein Benutzer ohne Treffer gewaehlt ist.
            if (box2) box2.hidden = !g.anzahl;
            var zeige = filter ? list.filter(function (v) { return !v.soft; }) : list;
            if (!zeige.length) {
                box.style.maxHeight = '';
                box.classList.remove('sec-scrollbox');
                // Die Leermeldung darf NICHT behaupten, es sei nichts passiert,
                // wenn nur ein Filter alles ausblendet – und bei gewaehltem
                // Benutzer erst recht nicht: der Bestand hat dann `g.anzahl`
                // Eintraege, sie gehoeren nur anderen.
                var leer;
                if (filter && weich) {
                    leer = uf
                        ? T('security.viol_only_soft_user',
                            'Keine Verstöße für {u} – {n} Grenzen sind ausgeblendet.')
                            .replace('{u}', uf).replace('{n}', weich)
                        : T('security.viol_only_soft', 'Keine Verstöße – {n} Grenzen sind ausgeblendet.')
                            .replace('{n}', weich);
                } else if (uf) {
                    leer = T('security.viol_none_user', 'Keine Einträge für {u} ({m} insgesamt).')
                        .replace('{u}', uf).replace('{m}', g.anzahl);
                } else {
                    leer = T('security.no_violations', 'Keine Verstöße protokolliert.');
                }
                box.innerHTML = '<p class="kb-hint">' + esc(leer) + '</p>';
                return;
            }
            var versteckt = list.length - zeige.length;
            // Zwei Hinweiszeilen, jede fuer ihren Filter: die Liste sagt
            // ausdruecklich, was sie verschweigt.
            var hinweis = '';
            if (uf) {
                hinweis += '<p class="kb-hint sec-viol-hidden">'
                    + esc(T('security.viol_user_active', 'Gefiltert nach {u}: {n} von {m} Einträgen.')
                        .replace('{u}', uf).replace('{n}', list.length).replace('{m}', g.anzahl))
                    + '</p>';
            }
            if (versteckt) {
                hinweis += '<p class="kb-hint sec-viol-hidden">'
                    + esc(T('security.viol_hidden', '{n} Grenzen ausgeblendet.').replace('{n}', versteckt))
                    + '</p>';
            }
            box.innerHTML = hinweis + zeige.map(function (v) {
                // Das Abzeichen traegt die Aussage als WORT, nicht nur als Farbe
                // (dieselbe Regel wie bei den Anwesenheits-Pillen): wer die Liste
                // in Graustufen ausdruckt oder Farben nicht unterscheidet, muss
                // 'Verstoß' und 'Grenze' trotzdem auseinanderhalten koennen.
                var soft = !!v.soft;
                var badge = '<span class="sec-viol-badge ' + (soft ? 'is-soft' : 'is-hard') + '">'
                    + esc(soft ? T('security.viol_sg_soft', 'Grenze') : T('security.viol_sg_hard', 'Verstoß'))
                    + '</span>';
                var meta = esc(fmtTs(v.ts)) + ' · <strong style="color:var(--text-primary);">' + esc(v.user) + '</strong> · '
                    + esc(chanLabel(v.channel)) + ' · ' + esc(v.pattern || '');
                if (v.tool) meta += ' · ' + esc(v.tool);
                if (v.ip) meta += ' · IP ' + esc(v.ip);
                var html = '<div class="sec-viol-row' + (soft ? ' is-soft' : ' is-hard') + '">'
                    + '<div class="sec-viol-meta">' + badge + meta + '</div>';
                if (v.detail) html += '<div class="sec-viol-detail">' + esc(v.detail) + '</div>';
                if (soft) html += '<div class="sec-viol-reason">' + esc(Mgr.softGrund(v)) + '</div>';
                if (v.task) html += '<div class="sec-viol-task">'
                    + esc(T('security.f_request', 'Anfrage')) + ': ' + esc(v.task) + '</div>';
                return html + '</div>';
            }).join('');
            Mgr.applyViolLimit();
        },

        saveConfig: function () {
            var body = {
                enabled: $('sec-guard-enabled') ? $('sec-guard-enabled').checked : true,
                heuristic: $('sec-guard-heuristic') ? $('sec-guard-heuristic').checked : true,
                llm: $('sec-guard-llm') ? $('sec-guard-llm').checked : true
            };
            var st = $('sec-guard-status');
            if (st) st.textContent = T('common.saving', 'Speichere…');
            fetch('/api/security/incidents/config', {
                method: 'POST', headers: authHeaders({ 'Content-Type': 'application/json' }),
                body: JSON.stringify(body)
            }).then(function (r) { return r.json(); })
              .then(function () {
                  if (st) { st.textContent = '✓ ' + T('common.saved', 'Gespeichert'); setTimeout(function () { st.textContent = ''; }, 2000); }
              }).catch(function () { if (st) st.textContent = '✗'; });
        },

        renderBlocked: function (list) {
            var box = $('sec-blocked-list');
            if (!box) return;
            if (!list.length) {
                box.innerHTML = '<p class="kb-hint">' + esc(T('security.no_blocked', 'Keine gesperrten Konten.')) + '</p>';
                return;
            }
            box.innerHTML = list.map(function (b) {
                return '<div class="sec-blk-row" data-user="' + esc(b.user) + '" '
                    + 'style="border:1px solid var(--border);border-radius:8px;padding:10px 12px;margin-bottom:8px;">'
                    + '<div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">'
                    + '<strong style="color:var(--text-primary);">' + esc(b.user) + '</strong>'
                    + '<span style="font-size:0.78rem;color:var(--text-muted);">' + esc(fmtTs(b.at)) + '</span>'
                    + '<span style="font-size:0.78rem;color:var(--danger);">' + esc(b.reason || '') + '</span>'
                    + '<span style="font-size:0.74rem;color:var(--text-muted);">[' + esc(chanLabel(b.channel)) + ' · ' + esc(b.method || '') + ' · ' + (b.incident_count || 0) + ']</span>'
                    + '<span style="flex:1;"></span>'
                    + '<button type="button" class="sec-btn small sec-blk-log">' + esc(T('security.view_log', 'Log ansehen')) + '</button>'
                    + '<button type="button" class="sec-btn small primary sec-blk-unblock">' + esc(T('security.unblock', 'Freischalten')) + '</button>'
                    + '</div>'
                    + '<div class="sec-blk-detail" style="display:none;margin-top:10px;"></div>'
                    + '</div>';
            }).join('');
            box.querySelectorAll('.sec-blk-log').forEach(function (btn) {
                btn.addEventListener('click', function () {
                    var row = btn.closest('.sec-blk-row');
                    Mgr.toggleLog(row.getAttribute('data-user'), row.querySelector('.sec-blk-detail'));
                });
            });
            box.querySelectorAll('.sec-blk-unblock').forEach(function (btn) {
                btn.addEventListener('click', function () {
                    var row = btn.closest('.sec-blk-row');
                    Mgr.unblock(row.getAttribute('data-user'));
                });
            });
        },

        toggleLog: function (user, detailEl) {
            if (!detailEl) return;
            if (detailEl.style.display !== 'none') { detailEl.style.display = 'none'; return; }
            detailEl.style.display = '';
            detailEl.innerHTML = '<p class="kb-hint">' + esc(T('common.loading', 'Lade…')) + '</p>';
            fetch('/api/security/incidents/log?target=' + encodeURIComponent(user), { headers: authHeaders() })
                .then(function (r) { return r.json(); })
                .then(function (d) { Mgr.renderIncidents(detailEl, (d && d.incidents) || []); })
                .catch(function () { detailEl.innerHTML = '<p class="kb-hint">✗</p>'; });
        },

        unblock: function (user) {
            if (!window.confirm(T('security.unblock_confirm', 'Konto „%s" wirklich freischalten?').replace('%s', user))) return;
            fetch('/api/security/incidents/unblock', {
                method: 'POST', headers: authHeaders({ 'Content-Type': 'application/json' }),
                body: JSON.stringify({ user: user })
            }).then(function (r) {
                // 403 heisst seit 2026-07-31 nicht mehr "kein lokaler Benutzer",
                // sondern schlicht "kein Administrator": Sperren und Freischalten
                // stehen allen Administratoren offen (lokal wie AD).
                if (r.status === 403) { window.alert(T('security.only_local', 'Keine Berechtigung – nur Administratoren dürfen Konten sperren oder freischalten.')); return null; }
                return r.json();
            }).then(function (d) { if (d && d.ok) Mgr.load(); })
              .catch(function () {});
        },

        // Rendert eine Vorfallsliste (Settings-Detail ODER Sperr-Bildschirm)
        renderIncidents: function (el, incidents) {
            if (!el) return;
            if (!incidents.length) {
                el.innerHTML = '<p class="kb-hint">' + esc(T('security.no_incidents', 'Keine Vorfälle protokolliert.')) + '</p>';
                return;
            }
            el.innerHTML = incidents.slice().reverse().map(function (it) {
                var meta = esc(fmtTs(it.ts)) + ' · ' + esc(chanLabel(it.channel))
                    + ' · ' + esc(it.method || '') + ' · ' + esc(it.pattern || '');
                if (it.tool) meta += ' · ' + esc(T('security.f_tool', 'Tool')) + ': ' + esc(it.tool);
                if (it.ip) meta += ' · IP ' + esc(it.ip);
                var html = '<div style="padding:8px 0;border-bottom:1px solid rgba(var(--fg-rgb),.08);">'
                    + '<div style="font-size:0.78rem;color:var(--text-muted);">' + meta + '</div>';
                if (it.detail) html += '<div style="font-size:0.85rem;color:var(--text-primary);margin-top:2px;">' + esc(it.detail) + '</div>';
                if (it.task) html += '<div style="font-size:0.8rem;color:var(--text-secondary);margin-top:2px;">'
                    + esc(T('security.f_request', 'Anfrage')) + ': ' + esc(it.task) + '</div>';
                if (it.snippet && it.snippet !== it.task) html += '<div style="font-size:0.76rem;color:var(--text-muted);'
                    + 'white-space:pre-wrap;word-break:break-word;margin-top:2px;font-family:monospace;">' + esc(it.snippet) + '</div>';
                return html + '</div>';
            }).join('');
        },

        // ── Sperr-Bildschirm für betroffene Nutzer ───────────────────────
        showBlockedScreen: function (reason, incidents) {
            var m = $('blocked-screen');
            if (!m) return;
            var rEl = $('blocked-reason');
            if (rEl) rEl.textContent = reason ? (T('security.blocked_reason_label', 'Grund: ') + reason) : '';
            Mgr.renderIncidents($('blocked-incidents'), incidents || []);
            // CSS-unabhaengig anzeigen (funktioniert auf allen Seiten, auch ohne
            // .modal-Styles wie portal.html).
            m.style.display = 'flex';
            m.classList.add('open');
            if (window.applyLang) window.applyLang();
        },

        // Holt die eigene Sperr-Info (z.B. nach WS-Event) und zeigt den Bildschirm
        fetchAndShowBlocked: function () {
            fetch('/api/security/my-block', { headers: authHeaders() })
                .then(function (r) { return r.json(); })
                .then(function (d) { if (d && d.blocked) Mgr.showBlockedScreen(d.reason, d.incidents); })
                .catch(function () {});
        }
    };

    document.addEventListener('DOMContentLoaded', function () {
        var lo = $('blocked-logout');
        if (lo) lo.addEventListener('click', function () {
            var _abmeldung = window.JarvisSession ? window.JarvisSession.logout() : Promise.resolve();
            localStorage.removeItem('jarvis_token');
            localStorage.removeItem('jarvis_user');
            // Zentrale Anmeldung "/" statt Neuladen: auf /chat, /userchat oder
            // /support kaeme sonst deren eigene Maske ohne Firmenanmeldung.
            Promise.resolve(_abmeldung).catch(function () {})
                .then(function () { window.location.replace('/'); });
        });
    });

    window.SecurityIncidents = Mgr;
})();
