/* BSI Konformitaet: zentrale Checkliste der zuschaltbaren Haertung
   (Einstellungen -> Sicherheit -> "BSI Konformität", seit 2026-12-03).

   Die Liste SCHALTET NICHTS. Sie liest den Zustand jeder Option ueber
   denselben Status-Endpunkt, den das zustaendige Modul benutzt, und fuehrt
   per Klick dorthin, wo der Schalter steht (Reiter wechseln, Container
   aufklappen, hinspringen - settings_search.js). Geschaltet wird weiter nur
   dort, mit Rueckfrage und Freigabe-Code; eine zweite Schaltstelle waere eine
   zweite Stelle, an der diese Regeln stimmen muessen.

   Ein Punkt = ein Eintrag in PUNKTE:
     id      Kennung (auch Teil der i18n-Schluessel bsi.p_<id> / bsi.p_<id>_d)
     bezug   Kennung in der BSI-Liste bzw. der Haertungs-Checkliste
     url     Status-Endpunkt (GET, Admin). Gleiche Adressen werden je Lauf
             nur einmal abgefragt.
     ziel    Id des Elements, zu dem "Öffnen" springt
     werten  d -> {z: 'an'|'teil'|'aus'|'unbekannt', text?}. d ist null, wenn
             die Abfrage scheiterte. Die Regel ist DIESELBE wie im Modul des
             Schalters (Fundstelle steht je Punkt dabei) - weicht sie ab, zeigt
             die Liste etwas anderes als der Schalter.
     geplant Funktion fehlt noch; der Punkt steht als "in Vorbereitung" da
             und zaehlt nicht mit.

   Wer eine neue zuschaltbare Haertung baut, traegt sie hier ein. */
(function () {
    'use strict';

    function $(id) { return document.getElementById(id); }

    // Wie security_incidents.js: {marke} einsetzen, Rueckfall "Jarvis"
    function T(key, def) {
        var v = (window.t && window.t(key) !== key ? window.t(key) : null) || def;
        if (typeof v !== 'string' || v.indexOf('{marke}') < 0) return v;
        var marke = 'Jarvis';
        try { if (window.jarvisMarke) marke = window.jarvisMarke() || marke; }
        catch (e) { /* Rueckfall bleibt */ }
        return v.split('{marke}').join(marke);
    }

    function esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
        });
    }

    function authHeaders() {
        return { 'Authorization': 'Bearer ' + window.JarvisSitzung.token() };
    }

    var GRUPPEN = [
        { id: 'zugang', key: 'bsi.g_zugang', def: 'Zugang und Netz' },
        { id: 'system', key: 'bsi.g_system', def: 'System und Integrität' },
        { id: 'anwendung', key: 'bsi.g_anwendung', def: 'Anwendung und Meldungen' }
    ];

    var PUNKTE = [
        // ── Zugang und Netz ─────────────────────────────────────────────
        {   // fernzugang.js: Kennwort erlaubt, wenn password- ODER kbdinteractive = yes
            id: 'ssh_schluessel', gruppe: 'zugang', bezug: 'BSI M7 · B9',
            titel: 'SSH nur mit Schlüssel', url: '/api/broker/ssh/status', ziel: 'sec-sect-ssh-hdr',
            werten: function (d) {
                var s = d && d.ok ? (d.sshd || {}) : null;
                if (!s || !s.passwordauthentication) return { z: 'unbekannt' };
                var kennwort = s.passwordauthentication === 'yes' || s.kbdinteractiveauthentication === 'yes';
                return kennwort ? { z: 'aus', text: T('bsi.t_kennwort_erlaubt', 'Anmeldung per Kennwort erlaubt') } : { z: 'an' };
            }
        },
        {   // fernzugang.js: d.netze leer = "aus allen Netzen"
            id: 'ssh_netze', gruppe: 'zugang', bezug: 'BSI M7 · B9',
            titel: 'SSH nur aus den Netzen der Administration', url: '/api/broker/ssh/status', ziel: 'sec-sect-ssh-hdr',
            werten: function (d) {
                if (!d || !d.ok) return { z: 'unbekannt' };
                return d.netze ? { z: 'an' } : { z: 'aus', text: T('bsi.t_alle_netze', 'aus allen Netzen erreichbar') };
            }
        },
        {   // fernzugang.js (RDP): Schalter = d.erlaubt; gehaertet ist "nicht erlaubt"
            id: 'rdp', gruppe: 'zugang', bezug: 'BSI M7 · Ports',
            titel: 'Remote-Desktop (RDP) geschlossen', url: '/api/broker/rdp/status', ziel: 'rdp-schalter',
            werten: function (d) {
                if (!d || !d.ok) return { z: 'unbekannt' };
                return d.erlaubt ? { z: 'aus', text: T('bsi.t_rdp_offen', 'RDP ist erlaubt') } : { z: 'an' };
            }
        },
        {   // security_incidents.js renderEgress: an = configured || nft_active
            id: 'egress', gruppe: 'zugang', bezug: 'BSI H10',
            titel: 'Internet-Sperre für Benutzer ohne Freigabe', url: '/api/security/egress', ziel: 'fw-egress',
            werten: function (d) {
                if (!d || d.error) return { z: 'unbekannt' };
                var an = !!(d.configured || d.nft_active);
                if (!an) return { z: 'aus' };
                return d.ok ? { z: 'an' } : { z: 'teil', text: T('bsi.t_reparieren', 'eingeschaltet, aber unvollständig – „Reparieren“') };
            }
        },
        {   // ausgangsfilter.js: an = geladen === true; Sperrmodus = policy "drop"
            id: 'ausgang', gruppe: 'zugang', bezug: 'Härtung D1',
            titel: 'Ausgangsfilter', url: '/api/broker/ausgang/status', ziel: 'ausgangsfilter',
            werten: function (d) {
                if (!d || d.ok === false) return { z: 'unbekannt' };
                if (!d.skript) return { z: 'aus', text: T('bsi.t_ohne_programm', 'auf diesem Stand noch nicht vorhanden') };
                if (d.geladen === null) return { z: 'unbekannt' };
                if (d.geladen !== true) return { z: 'aus' };
                return d.policy === 'drop' ? { z: 'an' }
                    : { z: 'teil', text: T('bsi.t_nur_aufzeichnen', 'nur aufzeichnen, sperrt noch nicht') };
            }
        },
        {   // security_incidents.js renderBroker: an = mode 'broker' && separated
            id: 'broker', gruppe: 'zugang', bezug: 'BSI K1',
            titel: 'Getrennter Betrieb (Root-Broker)', url: '/api/broker/status', ziel: 'sec-sect-broker-hdr',
            werten: function (d) {
                if (!d || !d.ok) return { z: 'unbekannt' };
                return (d.mode === 'broker' && d.separated) ? { z: 'an' } : { z: 'aus' };
            }
        },

        // ── System und Integritaet ──────────────────────────────────────
        {   // security_incidents.js renderUnattended: Schalter = enabled, vollstaendig = ok
            id: 'unattended', gruppe: 'system', bezug: 'BSI M6 · B2',
            titel: 'Automatische Sicherheitsupdates', url: '/api/security/unattended', ziel: 'prof-sub-unatt-hdr',
            werten: function (d) {
                if (!d || d.error) return { z: 'unbekannt' };
                if (!d.enabled) return { z: 'aus' };
                return d.ok ? { z: 'an' } : { z: 'teil', text: T('bsi.t_unvollstaendig', 'eingeschaltet, aber nicht vollständig eingerichtet') };
            }
        },
        {   // security_incidents.js renderAide: eingerichtet, Schalter ``aktiv``, zustand 'offen' = nicht erklaerte Aenderungen
            id: 'aide', gruppe: 'system', bezug: 'Härtung B7',
            titel: 'Integritätsprüfung (AIDE)', url: '/api/security/updates', ziel: 'sec-aide',
            werten: function (d) {
                var a = d && d.aide;
                if (!a || a.fehler) return { z: 'unbekannt' };
                if (!a.eingerichtet) return { z: 'aus' };
                // Schalter "Integritaetspruefung aktiv" (AIDE_PRUEFUNG=aus): bis
                // 2026-12-21 hier nicht gelesen – ECHT stand ausgeschaltet und die
                // Zeile meldete "an". Lesart wie renderAide: fehlt das Feld
                // (aelterer Broker), gilt die Pruefung als an.
                if (a.aktiv === false) return { z: 'aus' };
                var z = a.zustand || {};
                if (z.zustand === 'offen') {
                    return { z: 'teil', text: T('bsi.t_aide_offen', '{n} Änderungen nicht erklärt').replace('{n}', z.offen_anzahl || 0) };
                }
                return { z: 'an' };
            }
        },
        {   // grub_schutz.js: Schalter = d.eingerichtet
            id: 'grub', gruppe: 'system', bezug: 'Härtung D6',
            titel: 'Startmenü-Schutz (GRUB)', url: '/api/broker/grub/status', ziel: 'prof-sub-grub-hdr',
            werten: function (d) {
                if (!d || d.ok === false) return { z: 'unbekannt' };
                return d.eingerichtet ? { z: 'an' } : { z: 'aus' };
            }
        },
        {   // code_schutz.js statusText: geschuetzt = an && wirksam
            id: 'code', gruppe: 'system', bezug: 'Härtung D3',
            titel: 'Code-Schutz', url: '/api/broker/code/status', ziel: 'prof-sub-code-hdr',
            werten: function (d) {
                if (!d || d.ok === false) return { z: 'unbekannt' };
                if (!d.an) return { z: 'aus' };
                return d.wirksam ? { z: 'an' } : { z: 'teil', text: T('bsi.t_nicht_wirksam', 'eingeschaltet, aber nicht wirksam') };
            }
        },
        {   // platten_schutz.js: verschluesselt = an, ohne angefangene Umstellung
            id: 'platte', gruppe: 'system', bezug: 'Härtung D4',
            titel: 'Festplattenverschlüsselung', url: '/api/broker/platte/status', ziel: 'prof-sub-platte-hdr',
            werten: function (d) {
                if (!d || d.ok === false) return { z: 'unbekannt' };
                if (!d.platte) return { z: 'aus', text: T('bsi.t_keine_platte', 'keine eigene Datenplatte') };
                if (d.umstellung) return { z: 'teil', text: T('bsi.t_platte_laeuft', 'Umstellung noch nicht abgeschlossen') };
                if (!d.an) return { z: 'aus' };
                return d.modus === 'tpm' ? { z: 'an' }
                    : { z: 'an', text: T('bsi.t_platte_hand', 'aktiv, nach jedem Neustart von Hand zu entsperren') };
            }
        },

        // ── Anwendung und Meldungen ─────────────────────────────────────
        {   // security_incidents.js renderSandbox: ok = vollstaendig, active = eingeschaltet
            id: 'sandbox', gruppe: 'anwendung', bezug: 'BSI H10',
            titel: 'Geschützte Umgebung für Shell-Befehle', url: '/api/security/sandbox', ziel: 'sec-sandbox-status',
            werten: function (d) {
                if (!d || d.error) return { z: 'unbekannt' };
                if (d.ok) return { z: 'an' };
                return d.active ? { z: 'teil', text: T('bsi.t_unvollstaendig', 'eingeschaltet, aber nicht vollständig eingerichtet') } : { z: 'aus' };
            }
        },
        {   // security_incidents.js renderSandboxCfg: Schalter = h10.auch_admins === true
            id: 'sandbox_admins', gruppe: 'anwendung', bezug: 'BSI H10',
            titel: 'Geschützte Umgebung auch für Administratoren', url: '/api/security/sandbox', ziel: 'sec-sandbox-admins-zeile',
            werten: function (d) {
                if (!d || d.error || !d.h10) return { z: 'unbekannt' };
                return d.h10.auch_admins === true ? { z: 'an' } : { z: 'aus' };
            }
        },
        {   // security_incidents.js load: Hauptschalter enabled, Pruefarten heuristic/llm
            id: 'guard', gruppe: 'anwendung', bezug: 'BSI H8',
            titel: 'Erkennung von Jailbreak- und Injection-Versuchen', url: '/api/security/incidents', ziel: 'sec-sect-incidents-hdr',
            werten: function (d) {
                if (!d || !d.ok) return { z: 'unbekannt' };
                if (!d.enabled) return { z: 'aus' };
                return (d.heuristic || d.llm) ? { z: 'an' } : { z: 'teil', text: T('bsi.t_keine_pruefart', 'eingeschaltet, aber keine Prüfart gewählt') };
            }
        },
        {   // mailversand.js: Schalter = installiert && versand_an !== false; quellen fehlt = alle
            id: 'mail', gruppe: 'anwendung', bezug: 'Härtung B13',
            titel: 'E-Mail bei Sicherheitsereignissen', url: '/api/broker/mailversand/status', ziel: 'prof-sect-mail-hdr',
            werten: function (d) {
                if (!d || d.ok === false) return { z: 'unbekannt' };
                if (!d.installiert || d.versand_an === false) return { z: 'aus' };
                if (Array.isArray(d.quellen) && d.quellen.indexOf('sicherheit') < 0) {
                    return { z: 'teil', text: T('bsi.t_ohne_sicherheit', 'Sicherheitsmeldungen sind abgewählt') };
                }
                return { z: 'an' };
            }
        },
        {   // anonymisierer.entscheiden: Skill aus = nichts wird ausgeblendet; pflicht = fuer alle an
            // und gesperrt; sonst entscheidet der Chat-Schalter (Vorgabe vorgabe_chat).
            // nur_extern (Geltung "extern"): interne Modelle sehen Klartext -> nur teilweise
            id: 'anonym', gruppe: 'anwendung', bezug: 'Datenschutz',
            titel: 'Anonymisierung vorgeschrieben', url: '/api/anonymisierer/zustand', ziel: 'anadm-pflicht',
            werten: function (d) {
                if (!d || typeof d.aktiv !== 'boolean') return { z: 'unbekannt' };
                if (!d.aktiv) return { z: 'aus', text: T('bsi.t_anon_skill_aus', 'Anonymisierer ist ausgeschaltet') };
                if (d.pflicht) {
                    return d.nur_extern
                        ? { z: 'teil', text: T('bsi.t_anon_nur_extern', 'vorgeschrieben, aber nur für externe KI-Modelle') }
                        : { z: 'an' };
                }
                if (d.vorgabe_chat) return { z: 'teil', text: T('bsi.t_anon_vorgabe', 'nur als Vorgabe, im Chat abschaltbar') };
                return d.extern_immer
                    ? { z: 'teil', text: T('bsi.t_anon_extern', 'fest nur vor externen KI-Modellen') }
                    : { z: 'aus' };
            }
        }
    ];

    var ZUSTAND = {
        an: { punkt: 'ok', key: 'bsi.z_an', def: 'aktiv' },
        teil: { punkt: 'warn', key: 'bsi.z_teil', def: 'teilweise' },
        aus: { punkt: 'aus', key: 'bsi.z_aus', def: 'aus' },
        unbekannt: { punkt: 'err', key: 'bsi.z_unbekannt', def: 'nicht abrufbar' },
        geplant: { punkt: 'aus', key: 'bsi.z_geplant', def: 'in Vorbereitung' }
    };

    var Bsi = {
        PUNKTE: PUNKTE,
        _erg: {},          // id -> {z, text}; fehlt = wird gerade geprueft
        _lauf: 0,          // verwirft Antworten eines ueberholten Laufs
        _zuletzt: 0,

        init: function () {
            var self = this;
            if (!$('bsi-liste') || this._gebunden) return;
            this._gebunden = true;
            var neu = $('bsi-neu');
            if (neu) neu.addEventListener('click', function () { self.laden(); });
            $('bsi-liste').addEventListener('click', function (e) {
                var b = e.target && e.target.closest ? e.target.closest('[data-bsi-ziel]') : null;
                if (b) self.oeffnen(b.getAttribute('data-bsi-ziel'));
            });
            // Erst laden, wenn der Container wirklich zu sehen ist: beim Wechsel
            // in den Reiter und beim Aufklappen. Nicht bei jedem Oeffnen der
            // Einstellungen - die Liste fragt rund ein Dutzend Root-Abfragen an.
            function vielleicht() { setTimeout(function () { self.wennSichtbar(); }, 0); }
            var hdr = $('sec-sect-bsi-hdr');
            if (hdr) hdr.addEventListener('click', vielleicht);
            var reiter = document.querySelector('.settings-tab-btn[data-settings-tab="security"]');
            if (reiter) reiter.addEventListener('click', vielleicht);
            this.zeichnen();
        },

        wennSichtbar: function () {
            var body = $('sec-sect-bsi-body'), tab = $('settings-tab-security');
            if (!body || body.style.display === 'none') return;
            if (tab && tab.style.display === 'none') return;
            // Ein Hin- und Herklappen innerhalb einer halben Minute fragt nicht
            // erneut; "Aktualisieren" tut es immer.
            if (Date.now() - this._zuletzt < 30000) return;
            this.laden();
        },

        laden: function () {
            var self = this, lauf = ++this._lauf, abrufe = {};
            this._zuletzt = Date.now();
            this._erg = {};
            this.zeichnen();
            PUNKTE.forEach(function (p) {
                if (p.geplant) return;
                if (!abrufe[p.url]) {
                    abrufe[p.url] = fetch(p.url, { headers: authHeaders() })
                        .then(function (r) { return r.json().catch(function () { return null; }); })
                        .catch(function () { return null; });
                }
                abrufe[p.url].then(function (d) {
                    if (lauf !== self._lauf) return;
                    var e;
                    try { e = p.werten(d); } catch (x) { e = null; }
                    self._erg[p.id] = e && ZUSTAND[e.z] ? e : { z: 'unbekannt' };
                    self.zeichnen();
                });
            });
        },

        // Zum Schalter: Reiter, Container und Unter-Container wie bei der Suche.
        oeffnen: function (zielId) {
            var el = $(zielId);
            if (!el) return;
            var such = window.SettingsSearch;
            if (such && typeof such.zumElement === 'function') { such.zumElement(el); return; }
            try { el.scrollIntoView({ block: 'center', behavior: 'smooth' }); } catch (x) { /* ohne Sprung */ }
        },

        zaehlen: function () {
            var n = 0, aktiv = 0, offen = 0, self = this;
            PUNKTE.forEach(function (p) {
                if (p.geplant) return;
                n++;
                var e = self._erg[p.id];
                if (!e) offen++;
                else if (e.z === 'an') aktiv++;
            });
            return { n: n, aktiv: aktiv, offen: offen };
        },

        zeichnen: function () {
            var box = $('bsi-liste');
            if (!box) return;
            var self = this, h = '';
            GRUPPEN.forEach(function (g) {
                var zeilen = PUNKTE.filter(function (p) { return p.gruppe === g.id; });
                if (!zeilen.length) return;
                h += '<div class="bsi-gruppe">' + esc(T(g.key, g.def)) + '</div>';
                zeilen.forEach(function (p) { h += self._zeile(p); });
            });
            box.innerHTML = h;

            var c = this.zaehlen();
            var summe = $('bsi-summe'), badge = $('bsi-badge');
            var text = T('bsi.summe', '{a} von {n} aktiv').replace('{a}', c.aktiv).replace('{n}', c.n);
            if (summe) {
                summe.innerHTML = c.offen
                    ? '<span class="jv-pkg-spin" aria-hidden="true"></span>' + esc(T('bsi.prueft', 'Wird geprüft …'))
                    : esc(text);
            }
            if (badge) {
                badge.style.display = c.offen ? 'none' : '';
                badge.textContent = c.aktiv + ' / ' + c.n;
                badge.className = 'sec-ssh-badge ' + (c.aktiv === c.n ? 'ok' : 'warn');
            }
        },

        _zeile: function (p) {
            var e = p.geplant ? { z: 'geplant' } : this._erg[p.id];
            var zst;
            if (!e) {
                // Laufender Vorgang = drehender Kreis, kein Statuspunkt
                zst = '<span class="jv-pkg-spin" aria-hidden="true"></span>'
                    + '<span class="bsi-zustand">' + esc(T('bsi.prueft', 'Wird geprüft …')) + '</span>';
            } else {
                var z = ZUSTAND[e.z];
                zst = '<span class="jv-punkt jv-punkt-' + z.punkt + '" aria-hidden="true"></span>'
                    + '<span class="bsi-zustand">' + esc(e.text || T(z.key, z.def)) + '</span>';
            }
            var link = p.ziel
                ? '<button type="button" class="sec-btn bsi-link" data-bsi-ziel="' + esc(p.ziel) + '">'
                    + esc(T('bsi.oeffnen', 'Öffnen')) + ' →</button>'
                : '<span class="bsi-link bsi-link-leer">—</span>';
            return '<div class="bsi-zeile" data-bsi-id="' + esc(p.id) + '" data-bsi-z="' + esc(e ? e.z : 'laeuft') + '">'
                + '<div class="bsi-status">' + zst + '</div>'
                + '<div class="bsi-text"><div class="bsi-titel">' + esc(T('bsi.p_' + p.id, p.titel)) + '</div>'
                + '<div class="bsi-bezug">' + esc(p.bezug) + '</div></div>'
                + link
                + '</div>';
        }
    };

    window.BsiCheckliste = Bsi;
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', function () { Bsi.init(); });
    } else {
        Bsi.init();
    }
})();
