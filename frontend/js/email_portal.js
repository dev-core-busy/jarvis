/* ═══════════════════════════════════════════════════════════════════
   E-Mail-Bereich (/email) – Benutzerseite
   ───────────────────────────────────────────────────────────────────
   Drei Dinge auf einer Seite:
     1. Eigenes Postfach hinterlegen (Adresse, Anmeldename, Kennwort)
     2. Regeln pflegen – jede mit frei editierbarem Prompt
     3. Protokoll der Laeufe

   Nicht zu verwechseln mit `email.js`: das ist der EINSTELLUNGS-Reiter, in
   dem ein Administrator die Serverdaten und die Werkzeug-Freigabe pflegt.
   Hier arbeitet der Benutzer nur an SEINEM Postfach und SEINEN Regeln.

   Berechtigung: jeder Endpunkt haengt serverseitig an
   `require_email_access`, und jeder filtert zusaetzlich auf den angemeldeten
   Benutzer. Die Pruefung hier ist reine Benutzerfuehrung – wer nicht
   freigegeben ist, soll aufs Portal zurueck statt auf einer Seite voller
   403-Meldungen zu landen.

   DAS KENNWORT WIRD NIE ANGEZEIGT. Der Server liefert nur
   `passwort_gesetzt`; ein leeres Feld heisst beim Speichern
   "unveraendert" (sonst wuerde jedes Speichern der uebrigen Felder das
   Kennwort loeschen).
   ═══════════════════════════════════════════════════════════════════ */
(function () {
    'use strict';

    // Gleiche Schluesselkette wie sap_portal.js/support.js – wer ueber /chat
    // angemeldet ist, soll sich hier nicht erneut anmelden muessen.
    var TOKEN_KEYS = window.JarvisSitzung.tokenSchluessel();

    var _status = null;      // /api/email/status
    var _addinPfad = '';     // Netzwerkordner der Add-in-Bereitstellung ('' = keiner)
    // Letzter Kontostand. Gebraucht wird davon nur `antwort_format` fuer die
    // Beschriftung "Vorgabe (Nur Text)" im Format-Pulldown; `zeigeKonto` fuellt
    // sonst nur Felder und behielt bisher nichts.
    var _konto = null;
    var _regeln = [];
    var _bereiche = [];
    var _bereicheLang = '';  // in welcher Sprache der Katalog geholt wurde
    var _ordner = null;      // erst auf Bedarf geladen
    var _editId = null;      // welche Regel ist offen ('neu' = neue Regel)
    var _editHeim = null;    // Heimatplatz des wandernden Formulars
    var _stile = [];         // benannte Antwort-Stile des Postfachs
    var _stilEdit = null;    // welcher Stil ist offen ('neu' = neuer Stil)
    var _signaturen = [];    // benannte Signaturen des Postfachs
    var _sigEdit = null;     // welche Signatur ist offen ('neu' = neue)
    var _antworten = [];     // haeufige Antworten (gewaehlt im Add-in)
    var _antwortEdit = null; // welche Antwort ist offen ('neu' = neue)
    // Auswertungs-Vorlagen des Outlook-Add-ins (/api/email/vorlagen): gemeinsame
    // (nur Admins aendern) + eigene, dazu der persoenliche Standard (Stern).
    var _vorl = { global: [], eigene: [], darf_global: false, standard: '' };
    var _vorlEdit = null;    // welche Vorlage ist offen ('neu' = neue)
    var _vorlHeim = null;    // Heimatplatz des wandernden Formulars

    function $(id) { return document.getElementById(id); }
    function T(key, fallback) {
        var s = window.t ? window.t(key) : null;
        return (s && s !== key) ? s : fallback;
    }
    // UI-Sprache (de/en/fr) – fuer die Wechselerkennung und die Anzeige.
    function sprache() { return ({ en: 'en', fr: 'fr', nl: 'nl' })[window._lang] || 'de'; }
    // Sprache fuer den Server: er kennt nur de/en, Franzoesisch bekommt Englisch.
    function serverSprache() { return sprache() === 'de' ? 'de' : 'en'; }
    function token() {
        for (var i = 0; i < TOKEN_KEYS.length; i++) {
            var v = localStorage.getItem(TOKEN_KEYS[i]);
            if (v) return v;
        }
        return '';
    }
    function kopf(extra) {
        return Object.assign({ 'Authorization': 'Bearer ' + token() }, extra || {});
    }
    function esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
        });
    }
    function toPortal() { window.location.replace('/portal'); }
    function melde(id, text, art) {
        var e = $(id);
        if (!e) return;
        e.textContent = text || '';
        e.style.color = art === 'ok' ? 'var(--success)'
            : art === 'fehler' ? 'var(--danger)' : 'var(--text-muted)';
    }
    function zeit(ts) {
        if (!ts) return '–';
        try { return new Date(ts * 1000).toLocaleString(); } catch (e) { return '–'; }
    }
    function hole(url, opt) {
        return fetch(url, Object.assign({ headers: kopf() }, opt || {}))
            .then(function (r) {
                return r.json().catch(function () { return {}; })
                    .then(function (d) {
                        if (!r.ok || d.ok === false) {
                            var f = new Error(d.error || ('HTTP ' + r.status));
                            // Status mitgeben: wer auf eine Rueckfrage umschalten
                            // will (409 = wuerde etwas ueberschreiben), duerfte
                            // das sonst nur am Meldungstext erkennen.
                            f.status = r.status;
                            throw f;
                        }
                        return d;
                    });
            });
    }
    function sende(url, methode, daten) {
        return hole(url, {
            method: methode,
            headers: kopf({ 'Content-Type': 'application/json' }),
            body: daten === undefined ? undefined : JSON.stringify(daten)
        });
    }

    /* ── Start ─────────────────────────────────────────────────────────── */
    function init() {
        if (!token()) { window.location.replace('/'); return; }
        fetch('/api/me', { headers: kopf() })
            .then(function (r) {
                if (r.status === 401) { window.location.replace('/'); return null; }
                return r.ok ? r.json() : null;
            })
            .then(function (me) {
                if (!me) { toPortal(); return; }
                // Fail-closed: fehlt das Feld (aelteres Backend), gilt "nicht
                // freigegeben" – lieber zurueck aufs Portal als eine Seite, auf
                // der jeder Knopf 403 liefert.
                if (!(me.permissions && me.permissions.email)) { toPortal(); return; }
                zeigeApp();
            })
            .catch(function () { toPortal(); });
    }

    // Das Einstellungs-Zahnrad blendet `settings_btn.js` zentral aus
    // `/api/me` ein (EINE Stelle fuer alle Bereichsseiten).

    function zeigeApp() {
        $('em-app').classList.remove('hidden');
        binde();
        ladeStatus();
        ladeRegeln();
        ladeLog();
        ladeVorlagen();
        if (window.refreshBranding) { try { window.refreshBranding(); } catch (e) {} }
    }

    /* ── Postfach ──────────────────────────────────────────────────────── */
    function ladeStatus() {
        return hole('/api/email/status?lang=' + serverSprache())
            .then(function (d) {
                _status = d;
                _bereiche = d.bereiche || [];
                _bereicheLang = sprache();
                zeigeKonto(d.konto || {});
                zeigeServerHinweis(d);
                zeigeAddinPfad(d);
            })
            .catch(function (e) {
                melde('em-acct-status', e.message, 'fehler');
            });
    }

    /* Hat die Administration einen Ordner hinterlegt, ist der Download der
       FALSCHE Weg: der Benutzer holte sich eine zweite Kopie, die niemand
       aktualisiert, und installierte womoeglich einen aelteren Stand als alle
       anderen. Deshalb wird der Knopf nicht ergaenzt, sondern ERSETZT - gleiche
       Entscheidung wie in /excel.

       Der Pfad kommt aus `/api/email/status`, also hinter der E-Mail-Freigabe:
       ein UNC-Pfad nennt Servernamen und Freigabe des Hauses. Das ist keine
       Zugangsdatenpreisgabe, aber auch nichts, was jeder erfahren muss, der den
       Server erreicht.

       FAIL-OPEN in die harmlose Richtung: ohne Feld (aelteres Backend, halber
       Deploy) bleibt der Download-Knopf stehen. Ein fehlender Pfad kostet einen
       Download, ein falsch behaupteter schickt den Benutzer in einen leeren
       Ordner. */
    function zeigeAddinPfad(d) {
        var pfad = String((d && d.addin_ordner) || '').trim();
        var dlrow = $('em-addin-dlrow'), pfadrow = $('em-addin-pfadrow');
        var sdl = $('em-addin-steps-dl'), spf = $('em-addin-steps-pfad');
        var note = $('em-addin-pfad-note');
        _addinPfad = pfad;
        if (dlrow) dlrow.hidden = !!pfad;
        if (pfadrow) pfadrow.hidden = !pfad;
        if (sdl) sdl.hidden = !!pfad;
        if (spf) spf.hidden = !pfad;
        if (note) note.hidden = !pfad;
        if (pfad) {
            var kasten = $('em-addin-pfad');
            // textContent, NICHT innerHTML: der Pfad ist Freitext aus dem
            // Einstellungs-Reiter und landete sonst ungeprueft in der Seite.
            if (kasten) kasten.textContent = pfad;
        }
    }

    /* Kopieren MELDET Erfolg UND Fehlschlag: in der Zwischenablage sieht man
       nichts, und `navigator.clipboard` fehlt in unsicheren Kontexten ganz -
       die Absage nennt deshalb den Ausweg (markieren), statt den Benutzer
       glauben zu lassen, es haette geklappt. */
    function kopiereAddinPfad() {
        var s = $('em-addin-copy-status');
        var setz = function (t, art) {
            if (!s) return;
            s.textContent = t || '';
            s.style.color = art === 'fehler' ? 'var(--danger)' : 'var(--success, #2ecc71)';
            if (t) setTimeout(function () { if (s.textContent === t) s.textContent = ''; }, 5000);
        };
        var schief = function () {
            setz(T('mail.addin_pfad_copyfail',
                'Kopieren nicht möglich – Pfad markieren und mit Strg+C kopieren.'), 'fehler');
        };
        if (!_addinPfad) { schief(); return; }
        try {
            if (navigator.clipboard && navigator.clipboard.writeText) {
                navigator.clipboard.writeText(_addinPfad).then(function () {
                    setz(T('mail.addin_pfad_copied', 'Kopiert.'));
                }, schief);
            } else { schief(); }
        } catch (e) { schief(); }
    }

    function zeigeKonto(k) {
        var setz = function (id, wert) { var e = $(id); if (e) e.value = wert == null ? '' : wert; };
        setz('em-adresse', k.adresse);
        setz('em-benutzer', k.benutzer);
        setz('em-kanal-user', k.kanal || '');
        setz('em-ord-eingang', k.ordner_eingang);
        setz('em-ord-entwuerfe', k.ordner_entwuerfe);
        setz('em-ord-gesendet', k.ordner_gesendet);
        // Das frueher hier stehende Einzelfeld ist seit 2026-08-18 eine
        // LISTE benannter Stile mit eigenen Endpunkten (siehe zeichneStile).
        _konto = k || {};
        _stile = k.stile || [];
        zeichneStile();
        _signaturen = k.signaturen || [];
        zeichneSignaturen();
        _antworten = k.antworten || [];
        zeichneAntworten();
        var fmt = $('em-format');
        // Leer in der Datei heisst "keine Vorgabe" - und die ist seit
        // 2026-08-26 HTML. Das Pulldown kennt keinen leeren Eintrag: hier wird
        // eine Vorgabe GESETZT, nicht von einer geerbt. Geprueft wird auf
        // 'text', sonst zeigte ein unberuehrtes Postfach "Nur Text" an,
        // waehrend der Server HTML sendet.
        if (fmt) fmt.value = (k.antwort_format === 'text') ? 'text' : 'html';
        var akt = $('em-aktiv');
        // NICHT auf Falsyness pruefen: ein gespeichertes `false` muss als false
        // erscheinen, ein FEHLENDES Feld dagegen als Vorgabe true.
        if (akt) akt.checked = (k.aktiv === undefined ? true : !!k.aktiv);
        var pw = $('em-passwort');
        if (pw) pw.value = '';   // Kennwort wird nie vorbelegt
        melde('em-pw-hint', k.passwort_gesetzt
            ? T('mail.pw_set', '✓ Kennwort gespeichert (leer lassen = unverändert)')
            : T('mail.pw_unset', 'Noch kein Kennwort gespeichert.'));

        var pill = $('em-acct-pill');
        if (pill) {
            if (!k.vorhanden) {
                pill.textContent = T('mail.pill_none', 'kein Postfach');
                pill.className = 'em-pill is-off';
            } else if (!k.aktiv) {
                pill.textContent = T('mail.pill_off', 'inaktiv');
                pill.className = 'em-pill is-off';
            } else if (k.ausgesetzt) {
                // Eigene Stufe zwischen "inaktiv" und "Fehler": nicht der
                // Benutzer hat abgeschaltet, und es ist auch nicht irgendein
                // Fehler - die Automatik haelt sich bewusst zurueck.
                pill.textContent = T('mail.pill_paused', 'ausgesetzt');
                pill.className = 'em-pill is-off';
            } else if (k.letzter_fehler) {
                pill.textContent = T('mail.pill_error', 'Fehler');
                pill.className = 'em-pill is-off';
            } else {
                pill.textContent = k.adresse || T('mail.pill_ok', 'verbunden');
                pill.className = 'em-pill is-ok';
            }
        }
        var box = $('em-acct-result');
        if (box) {
            var h = '';
            // Der Aussetzer steht GANZ OBEN und nennt den Weg zurueck. Ein
            // Zustand, den der Benutzer nicht selbst gesetzt hat, muss erklaert
            // werden - sonst sucht er den Fehler in seiner Regel.
            if (k.ausgesetzt) {
                h += '<div class="em-paused"><b>'
                    + T('mail.paused_head', 'Automatik ausgesetzt') + '</b><br>'
                    + T('mail.paused_text',
                        'Die Anmeldung am Postfach ist mehrfach hintereinander '
                        + 'fehlgeschlagen. Damit dein Domänenkonto nicht gesperrt wird, '
                        + 'melden sich die Regeln nicht mehr an. Trag dein Kennwort neu '
                        + 'ein, prüfe es mit „Verbindung testen“ und speichere – danach '
                        + 'läuft alles von selbst weiter.')
                    + '</div>';
            }
            if (k.letzter_erfolg) {
                h += '<div class="em-hint">' + T('mail.last_ok', 'Zuletzt erfolgreich:')
                    + ' ' + esc(zeit(k.letzter_erfolg)) + '</div>';
            }
            if (k.letzter_fehler) {
                h += '<div class="em-hint" style="color:var(--danger);">'
                    + T('mail.last_err', 'Letzter Fehler:') + ' ' + esc(k.letzter_fehler) + '</div>';
            }
            box.innerHTML = h;
        }
    }

    function zeigeServerHinweis(d) {
        // Punkt e: Serverzugriff auf das Postfach nur fuer ausgewaehlte Benutzer.
        var ohne = $('em-noserver');
        if (ohne) ohne.classList.toggle('hidden', !!((d.konto || {}).server_zugriff));
        var s = d.server || {};
        var wege = [];
        if (s.ews) wege.push('EWS');
        if (s.imap) wege.push('IMAP');
        if (s.smtp) wege.push('SMTP');
        if (!wege.length) {
            melde('em-acct-status', T('mail.no_server',
                'Es ist noch kein Mailserver hinterlegt – bitte an den Administrator wenden.'),
                'fehler');
        }
    }

    function speichereKonto() {
        var daten = {
            adresse: (($('em-adresse') || {}).value || '').trim(),
            benutzer: (($('em-benutzer') || {}).value || '').trim(),
            kanal: ($('em-kanal-user') || {}).value || '',
            aktiv: !!(($('em-aktiv') || {}).checked),
            ordner_eingang: (($('em-ord-eingang') || {}).value || '').trim(),
            ordner_entwuerfe: (($('em-ord-entwuerfe') || {}).value || '').trim(),
            ordner_gesendet: (($('em-ord-gesendet') || {}).value || '').trim(),
            // `antwort_format` ist ein EINZELNER Wert und darf mit - anders als
            // die Listen `stile`/`signaturen`, die ein Formular als Ganzes
            // senden wuerde.
            antwort_format: ((($('em-format') || {}).value === 'html') ? 'html' : 'text')
            // KEIN `antwort_vorgabe` mehr: die Stile haengen an eigenen
            // Endpunkten. Wuerde dieses Formular das Feld mitsenden, schriebe
            // ein Klick auf "Speichern" den Text des Standardstils mit dem
            // Formularstand - genau die Vermischung, die bei den SAP-Sicht-
            // barkeiten und den Rollen-Agenten schon Aerger gemacht hat.
        };
        var pw = (($('em-passwort') || {}).value || '');
        // Nur senden, wenn wirklich etwas eingegeben wurde – ein leeres Feld
        // bedeutet "unveraendert", nicht "loeschen".
        if (pw.trim()) daten.passwort = pw;
        melde('em-acct-status', T('common.saving', 'Speichere…'));
        return sende('/api/email/account', 'POST', daten)
            .then(function (d) {
                melde('em-acct-status', T('mail.acct_saved', '✓ Postfach gespeichert.'), 'ok');
                zeigeKonto(d.konto || {});
                _ordner = null;    // Ordnerliste kann sich geaendert haben
            })
            .catch(function (e) { melde('em-acct-status', e.message, 'fehler'); });
    }

    /* Der Test nimmt die GERADE im Formular stehenden Werte, nicht die
       gespeicherten - sonst prueft der Knopf nach einer Aenderung den alten
       Stand und meldet "Verbindung steht" fuer Daten, die so nicht mehr im
       Formular stehen. Leeres Kennwortfeld = das gespeicherte (wie beim
       Speichern). Nichts davon wird gespeichert. */
    function testeKonto() {
        var b = $('em-test-acct');
        if (b) b.disabled = true;
        var daten = {
            adresse: (($('em-adresse') || {}).value || '').trim(),
            benutzer: (($('em-benutzer') || {}).value || '').trim(),
            kanal: ($('em-kanal-user') || {}).value || '',
            aktiv: !!(($('em-aktiv') || {}).checked),
            ordner_eingang: (($('em-ord-eingang') || {}).value || '').trim(),
            ordner_entwuerfe: (($('em-ord-entwuerfe') || {}).value || '').trim(),
            ordner_gesendet: (($('em-ord-gesendet') || {}).value || '').trim()
        };
        var pw = (($('em-passwort') || {}).value || '');
        if (pw.trim()) daten.passwort = pw;
        melde('em-acct-status', T('mail.testing', 'Verbinde… (kann bis zu einer halben Minute dauern)'));
        return sende('/api/email/test', 'POST', daten)
            .then(function (d) {
                var r = d.ergebnis || {};
                melde('em-acct-status', T('mail.test_ok', '✓ Verbindung steht') + ' ('
                    + esc(r.kanal || '?') + ')'
                    + (d.ungespeichert ? ' – ' + T('mail.test_unsaved',
                        'mit den Angaben im Formular, noch nicht gespeichert.') : ''), 'ok');
                var box = $('em-acct-result');
                if (box) {
                    var h = '<div class="em-hint"><b>' + esc(r.postfach || '') + '</b>';
                    if (r.server_version) h += ' · ' + esc(r.server_version);
                    if (r.eingang_gesamt >= 0) {
                        h += '<br>' + T('mail.inbox_count', 'Posteingang:') + ' '
                            + r.eingang_gesamt + ' / ' + r.eingang_ungelesen + ' '
                            + T('mail.unread', 'ungelesen');
                    }
                    box.innerHTML = h + '</div>';
                }
                // Nach einem Test mit ungespeicherten Angaben NICHT neu laden:
                // zeigeKonto() ueberschriebe die getippten Werte (und leerte das
                // Kennwortfeld) – gespeichert werden soll ja genau das.
                if (!d.ungespeichert) ladeStatus();
            })
            .catch(function (e) { melde('em-acct-status', e.message, 'fehler'); })
            .finally(function () { if (b) b.disabled = false; });
    }

    function loescheKonto() {
        if (!window.confirm(T('mail.acct_del_confirm',
            'Zugangsdaten wirklich entfernen? Deine Regeln bleiben erhalten, laufen aber nicht mehr.'))) {
            return Promise.resolve();
        }
        return sende('/api/email/account', 'DELETE')
            .then(function () {
                melde('em-acct-status', T('mail.acct_deleted', 'Zugangsdaten entfernt.'), 'ok');
                ladeStatus();
            })
            .catch(function (e) { melde('em-acct-status', e.message, 'fehler'); });
    }

    /* Muster-Stiltext, den TAB in ein leeres Feld uebernimmt. Der PLATZHALTER
       taugt dafuer nicht – er zaehlt auf, was hineingehoert ("Signatur,
       Anrede-Form, …") und waere als Feldinhalt Unsinn. */
    var STIL_MUSTER = 'Antworte in der Sie-Form, sachlich und in h\u00f6chstens f\u00fcnf S\u00e4tzen.\n'
        + 'Best\u00e4tige zuerst kurz das Anliegen.\n'
        + 'Sage keine Preise, Rabatte oder Liefertermine zu.\n'
        + 'Schlie\u00dfe mit:\nMit freundlichen Gr\u00fc\u00dfen\n<Name>\n<Abteilung>';

    /* ── Stile fuer Antworten ──────────────────────────────────────────── */
    /* Eigene Endpunkte (/api/email/styles), NICHT das Postfach-Formular: die
       Liste wird Eintrag fuer Eintrag gepflegt, und ein Formular, das sie als
       Ganzes sendet, wuerde bei zwei offenen Fenstern den jeweils anderen
       Stand ueberschreiben. Deshalb speichert jeder Knopf hier sofort. */
    function zeichneStile() {
        var box = $('em-stile-list');
        if (!box) return;
        // Ein offenes Formular wuerde beim Neuaufbau mitgeloescht - erst
        // heimholen (gleiches Muster wie beim Regel-Formular).
        stilFormularHeim();
        if (!_stile.length) {
            box.innerHTML = '<div class="em-empty">' + esc(T('mail.styles_none',
                'Noch kein Stil angelegt. Ohne Stil wird neutral geantwortet.')) + '</div>';
            return;
        }
        box.innerHTML = _stile.map(function (e) {
            var vorschau = (e.text || '').replace(/\s+/g, ' ').slice(0, 110);
            return '<div class="em-stil-card' + (e.standard ? ' is-std' : '') +
                '" data-stil="' + esc(e.id) + '">' +
                '<div class="em-stil-row"><div class="em-stil-main">' +
                '<div class="em-stil-name">' + esc(e.name) +
                (e.standard ? '<span class="em-stil-badge">\u25CF ' +
                    esc(T('mail.style_default', 'Standard')) + '</span>' : '') + '</div>' +
                '<div class="em-stil-meta">' + (vorschau ? esc(vorschau) :
                    esc(T('mail.style_empty', '(kein Text hinterlegt)'))) + '</div>' +
                '</div><div class="em-stil-acts">' +
                (e.standard ? '' : '<button class="em-icon-btn" data-act="std" title="' +
                    esc(T('mail.style_make_default', 'Als Standard setzen')) + '">\u25CB</button>') +
                '<button class="em-icon-btn" data-act="edit" title="' +
                esc(T('common.edit', 'Bearbeiten')) + '">' + JarvisIcons.pencil() + '</button>' +
                '<button class="em-icon-btn is-danger" data-act="del" title="' +
                esc(T('common.delete', 'Löschen')) + '">' + JarvisIcons.trash() + '</button>' +
                '</div></div></div>';
        }).join('');
        box.querySelectorAll('.em-icon-btn').forEach(function (b) {
            b.addEventListener('click', function () {
                var karte = b.closest('.em-stil-card');
                var id = karte.getAttribute('data-stil');
                var act = b.getAttribute('data-act');
                if (act === 'edit') oeffneStilFormular(id, karte);
                else if (act === 'del') loescheStil(id);
                else if (act === 'std') setzeStandard(id);
            });
        });
        if (_stilEdit && _stilEdit !== 'neu') {
            var k = box.querySelector('.em-stil-card[data-stil="' + _stilEdit + '"]');
            if (k) k.appendChild($('em-stil-edit'));
        }
    }

    var _stilHeim = null;
    function stilFormularHeim() {
        var f = $('em-stil-edit');
        if (!f) return;
        if (!_stilHeim) _stilHeim = f.parentNode;
        if (f.parentNode !== _stilHeim) _stilHeim.appendChild(f);
    }

    function schliesseStilFormular() {
        _stilEdit = null;
        var f = $('em-stil-edit');
        if (!f) return;
        stilFormularHeim();
        f.innerHTML = '';
        f.className = 'hidden';
    }

    function oeffneStilFormular(id, karte) {
        var f = $('em-stil-edit');
        if (!f) return;
        // Zweiter Klick auf denselben Eintrag schliesst wieder.
        if (_stilEdit === (id || 'neu')) { schliesseStilFormular(); return; }
        if (!_stilHeim) _stilHeim = f.parentNode;
        _stilEdit = id || 'neu';
        var e = id ? (_stile.filter(function (x) { return x.id === id; })[0] || {}) : {};
        var g = (_status && _status.grenzen) || {};
        f.className = id ? 'em-stil-edit' : '';
        f.innerHTML =
            '<div class="em-field" style="margin-top:12px;"><label>'
            + T('mail.style_name', 'Name des Stils') + '</label>'
            + '<input data-tabfill type="text" id="em-s-name" maxlength="' + (g.stil_name_max || 60)
            + '" placeholder="' + esc(T('mail.style_name_ph', 'z. B. Förmlich')) + '"></div>'
            + '<div class="em-field" style="margin-top:10px;"><label>'
            + T('mail.style_text', 'Stil und Signatur') + '</label>'
            + '<textarea id="em-s-text" rows="9" maxlength="' + (g.stil_text_max || 6000)
            + '" data-tabfill="' + esc(T('mail.style_text_suggest', STIL_MUSTER))
            + '" placeholder="' + esc(T('mail.acct_guide_ph',
                'z. B. Signatur, Anrede-Form, was nie zugesagt werden darf')) + '"></textarea>'
            + '<span class="em-hint">' + T('mail.acct_guide_hint',
                'Bestimmt nur den Ton – löst NIE eine Aktion aus.')
            + ' <span id="em-s-count"></span></span></div>'
            + '<div class="em-field" style="margin-top:10px;"><label>'
            + '<input type="checkbox" id="em-s-std" style="width:auto;margin-right:8px;">'
            + T('mail.style_is_default', 'Als Standard verwenden, wenn nichts gewählt ist')
            + '</label></div>'
            + '<div class="em-row"><button class="em-btn em-btn-primary" id="em-s-save">'
            + (id ? T('common.save', 'Speichern') : T('mail.style_create', 'Stil anlegen'))
            + '</button><button class="em-btn" id="em-s-cancel">'
            + T('common.cancel', 'Abbrechen') + '</button>'
            + '<span class="em-status" id="em-s-status"></span></div>';
        $('em-s-name').value = e.name || '';
        $('em-s-text').value = e.text || '';
        $('em-s-std').checked = !!e.standard || (!id && !_stile.length);
        zaehlerBinden($('em-s-text'), $('em-s-count'), (g.stil_text_max || 6000));
        $('em-s-save').addEventListener('click', function () { speichereStil(id); });
        $('em-s-cancel').addEventListener('click', schliesseStilFormular);
        if (karte) karte.appendChild(f); else stilFormularHeim();
        $('em-s-name').focus();
    }

    /* Zeichenzaehler, der sich erst ab 70%% meldet. Grund: `maxlength` schneidet
       im Browser STILL ab - wer eine lange Signatur einfuegt, merkt nur, dass
       das Ende fehlt. Dauerhaft sichtbar waere er dagegen Rauschen. */
    function zaehlerBinden(feld, anzeige, grenze) {
        if (!feld || !anzeige) return;
        var mal = function () {
            var n = (feld.value || '').length;
            if (n < grenze * 0.7) { anzeige.textContent = ''; return; }
            anzeige.textContent = '· ' + n + ' / ' + grenze;
            anzeige.style.color = (n >= grenze) ? 'var(--danger)' : '';
        };
        feld.addEventListener('input', mal);
        mal();
    }

    function speichereStil(id) {
        var daten = {
            name: (($('em-s-name') || {}).value || '').trim(),
            text: (($('em-s-text') || {}).value || ''),
            standard: !!(($('em-s-std') || {}).checked)
        };
        melde('em-s-status', T('common.saving', 'Speichere…'));
        var p = id ? sende('/api/email/styles/' + encodeURIComponent(id), 'PUT', daten)
            : sende('/api/email/styles', 'POST', daten);
        return p.then(function (d) {
            _stile = d.stile || [];
            schliesseStilFormular();
            zeichneStile();
            melde('em-stil-status', T('mail.style_saved', '✓ Stil gespeichert.'), 'ok');
            // Ein offenes Regel-Formular zeigt die Stilauswahl - sie muss den
            // neuen Namen kennen, sonst waehlt der Benutzer ins Leere.
            fuelleStilWahl();
        }).catch(function (e) { melde('em-s-status', e.message, 'fehler'); });
    }

    function setzeStandard(id) {
        return sende('/api/email/styles/' + encodeURIComponent(id), 'PUT', { standard: true })
            .then(function (d) {
                _stile = d.stile || [];
                zeichneStile();
                fuelleStilWahl();
            })
            .catch(function (e) { melde('em-stil-status', e.message, 'fehler'); });
    }

    function loescheStil(id) {
        var e = _stile.filter(function (x) { return x.id === id; })[0] || {};
        // Der Hinweis auf die Regeln ist wichtig: sie fallen danach auf den
        // Standard zurueck, und das soll niemanden ueberraschen.
        if (!window.confirm(T('mail.style_del_confirm',
            'Diesen Stil wirklich löschen? Regeln, die ihn benutzen, antworten danach im Standard-Stil.')
            + '\n\n' + (e.name || ''))) return Promise.resolve();
        return sende('/api/email/styles/' + encodeURIComponent(id), 'DELETE')
            .then(function (d) {
                _stile = d.stile || [];
                if (_stilEdit === id) schliesseStilFormular();
                zeichneStile();
                fuelleStilWahl();
                melde('em-stil-status', T('mail.style_deleted', 'Stil entfernt.'), 'ok');
            })
            .catch(function (e2) { melde('em-stil-status', e2.message, 'fehler'); });
    }

    /* ── Haeufige Antworten (2026-12-15) ─────────────────────────────── */
    /* Nachbau der Stil-Verwaltung mit eigenen Endpunkten (/api/email/answers),
       dieselbe Liste wie im Add-in-Reiter "Vorlagen". Gewaehlt wird eine
       Antwort nur im Add-in; der Server holt dort den Text selbst aus dieser
       Liste (die Kennung reist, nie der Text). Anders als beim ersten Stil wird
       die erste Antwort NICHT von selbst Standard - der Standard ist nur die
       Vorauswahl im Pulldown, und die soll niemand ungefragt bekommen. */
    function zeichneAntworten() {
        var box = $('em-antworten-list');
        if (!box) return;
        antwortFormularHeim();
        if (!_antworten.length) {
            box.innerHTML = '<div class="em-empty">' + esc(T('mail.answers_none',
                'Noch keine Antwort angelegt.')) + '</div>';
            return;
        }
        box.innerHTML = _antworten.map(function (e) {
            var vorschau = (e.text || '').replace(/\s+/g, ' ').slice(0, 110);
            return '<div class="em-stil-card' + (e.standard ? ' is-std' : '') +
                '" data-antwort="' + esc(e.id) + '">' +
                '<div class="em-stil-row"><div class="em-stil-main">' +
                '<div class="em-stil-name">' + esc(e.name) +
                (e.standard ? '<span class="em-stil-badge">\u25CF ' +
                    esc(T('mail.style_default', 'Standard')) + '</span>' : '') + '</div>' +
                '<div class="em-stil-meta">' + (vorschau ? esc(vorschau) :
                    esc(T('mail.style_empty', '(kein Text hinterlegt)'))) + '</div>' +
                '</div><div class="em-stil-acts">' +
                (e.standard ? '' : '<button class="em-icon-btn" data-act="std" title="' +
                    esc(T('mail.style_make_default', 'Als Standard setzen')) + '">\u25CB</button>') +
                '<button class="em-icon-btn" data-act="edit" title="' +
                esc(T('common.edit', 'Bearbeiten')) + '">' + JarvisIcons.pencil() + '</button>' +
                '<button class="em-icon-btn is-danger" data-act="del" title="' +
                esc(T('common.delete', 'Löschen')) + '">' + JarvisIcons.trash() + '</button>' +
                '</div></div></div>';
        }).join('');
        box.querySelectorAll('.em-icon-btn').forEach(function (b) {
            b.addEventListener('click', function () {
                var karte = b.closest('.em-stil-card');
                var id = karte.getAttribute('data-antwort');
                var act = b.getAttribute('data-act');
                if (act === 'edit') oeffneAntwortFormular(id, karte);
                else if (act === 'del') loescheAntwort(id);
                else if (act === 'std') antwortStandard(id);
            });
        });
        if (_antwortEdit && _antwortEdit !== 'neu') {
            var k = box.querySelector('.em-stil-card[data-antwort="' + _antwortEdit + '"]');
            if (k) k.appendChild($('em-antwort-edit'));
        }
    }

    var _antwortHeim = null;
    function antwortFormularHeim() {
        var f = $('em-antwort-edit');
        if (!f) return;
        if (!_antwortHeim) _antwortHeim = f.parentNode;
        if (f.parentNode !== _antwortHeim) _antwortHeim.appendChild(f);
    }

    function schliesseAntwortFormular() {
        _antwortEdit = null;
        var f = $('em-antwort-edit');
        if (!f) return;
        antwortFormularHeim();
        f.innerHTML = '';
        f.className = 'hidden';
    }

    function oeffneAntwortFormular(id, karte) {
        var f = $('em-antwort-edit');
        if (!f) return;
        if (_antwortEdit === (id || 'neu')) { schliesseAntwortFormular(); return; }
        if (!_antwortHeim) _antwortHeim = f.parentNode;
        _antwortEdit = id || 'neu';
        var e = id ? (_antworten.filter(function (x) { return x.id === id; })[0] || {}) : {};
        var g = (_status && _status.grenzen) || {};
        var textMax = g.antwort_text_max || g.stil_text_max || 6000;
        f.className = id ? 'em-stil-edit' : '';
        f.innerHTML =
            '<div class="em-field" style="margin-top:12px;"><label>'
            + T('mail.answer_name', 'Name der Antwort') + '</label>'
            + '<input data-tabfill type="text" id="em-a-name" maxlength="' + (g.stil_name_max || 60)
            + '" placeholder="' + esc(T('mail.answer_name_ph', 'z. B. Rückruf zugesagt')) + '"></div>'
            + '<div class="em-field" style="margin-top:10px;"><label>'
            + T('mail.answer_text', 'Antworttext') + '</label>'
            + '<textarea id="em-a-text" rows="8" maxlength="' + textMax
            + '" data-tabfill-nein="beschreibt, was hineingehoert – kein Wert" placeholder="'
            + esc(T('mail.answer_text_ph', 'Was die Antwort inhaltlich sagen soll')) + '"></textarea>'
            + '<span class="em-hint"><span id="em-a-count"></span></span></div>'
            + '<div class="em-field" style="margin-top:10px;"><label>'
            + '<input type="checkbox" id="em-a-std" style="width:auto;margin-right:8px;">'
            + T('mail.answer_is_default', 'Im Pulldown vorauswählen')
            + '</label></div>'
            + '<div class="em-row"><button class="em-btn em-btn-primary" id="em-a-save">'
            + (id ? T('common.save', 'Speichern') : T('mail.answer_create', 'Antwort anlegen'))
            + '</button><button class="em-btn" id="em-a-cancel">'
            + T('common.cancel', 'Abbrechen') + '</button>'
            + '<span class="em-status" id="em-a-status"></span></div>';
        $('em-a-name').value = e.name || '';
        $('em-a-text').value = e.text || '';
        $('em-a-std').checked = !!e.standard;
        zaehlerBinden($('em-a-text'), $('em-a-count'), textMax);
        $('em-a-save').addEventListener('click', function () { speichereAntwort(id); });
        $('em-a-cancel').addEventListener('click', schliesseAntwortFormular);
        if (karte) karte.appendChild(f); else antwortFormularHeim();
        $('em-a-name').focus();
    }

    function speichereAntwort(id) {
        var daten = {
            name: (($('em-a-name') || {}).value || '').trim(),
            text: (($('em-a-text') || {}).value || ''),
            standard: !!(($('em-a-std') || {}).checked)
        };
        melde('em-a-status', T('common.saving', 'Speichere…'));
        var p = id ? sende('/api/email/answers/' + encodeURIComponent(id), 'PUT', daten)
            : sende('/api/email/answers', 'POST', daten);
        return p.then(function (d) {
            _antworten = d.antworten || [];
            schliesseAntwortFormular();
            zeichneAntworten();
            melde('em-antwort-status', '✓ ' + T('mail.answer_saved', 'Antwort gespeichert.'), 'ok');
        }).catch(function (e) { melde('em-a-status', e.message, 'fehler'); });
    }

    function antwortStandard(id) {
        return sende('/api/email/answers/' + encodeURIComponent(id), 'PUT', { standard: true })
            .then(function (d) { _antworten = d.antworten || []; zeichneAntworten(); })
            .catch(function (e) { melde('em-antwort-status', e.message, 'fehler'); });
    }

    function loescheAntwort(id) {
        var e = _antworten.filter(function (x) { return x.id === id; })[0] || {};
        if (!window.confirm(T('mail.answer_del_confirm', 'Diese Antwort wirklich löschen?')
            + '\n\n' + (e.name || ''))) return Promise.resolve();
        return sende('/api/email/answers/' + encodeURIComponent(id), 'DELETE')
            .then(function (d) {
                _antworten = d.antworten || [];
                if (_antwortEdit === id) schliesseAntwortFormular();
                zeichneAntworten();
                melde('em-antwort-status', T('mail.answer_deleted', 'Antwort entfernt.'), 'ok');
            })
            .catch(function (e2) { melde('em-antwort-status', e2.message, 'fehler'); });
    }

    /* ── Signaturen ───────────────────────────────────────────────────── */
    /* Eigene Endpunkte (/api/email/signatures), gespiegelt an den Stilen.
       Der Unterschied liegt in der WIRKUNG, nicht in der Bedienung: ein Stil
       geht als Anweisung in den Auftrag, eine Signatur wird nach dem Lauf
       woertlich angehaengt. Deshalb hat sie zwei Felder (Text und optional
       HTML) und KEIN "automatisch waehlen" - was fest angehaengt wird, soll
       kein Modell aussuchen. */
    function zeichneSignaturen() {
        var box = $('em-sigs-list');
        if (!box) return;
        sigFormularHeim();
        if (!_signaturen.length) {
            box.innerHTML = '<div class="em-empty">' + esc(T('mail.sigs_none',
                'Noch keine Signatur angelegt. Antworten gehen dann ohne Signatur hinaus.')) +
                '</div>';
            return;
        }
        box.innerHTML = _signaturen.map(function (e) {
            var vorschau = (e.text || '').replace(/\s+/g, ' ').slice(0, 110);
            if (!vorschau && e.html) vorschau = T('mail.sig_html_only', '(nur HTML-Fassung)');
            return '<div class="em-stil-card' + (e.standard ? ' is-std' : '') +
                '" data-sig="' + esc(e.id) + '">' +
                '<div class="em-stil-row"><div class="em-stil-main">' +
                '<div class="em-stil-name">' + esc(e.name) +
                (e.standard ? '<span class="em-stil-badge">\u25CF ' +
                    esc(T('mail.style_default', 'Standard')) + '</span>' : '') +
                (e.html ? '<span class="em-stil-badge">HTML</span>' : '') + '</div>' +
                '<div class="em-stil-meta">' + (vorschau ? esc(vorschau) :
                    esc(T('mail.sig_empty', '(kein Text hinterlegt)'))) + '</div>' +
                '</div><div class="em-stil-acts">' +
                (e.standard ? '' : '<button class="em-icon-btn" data-act="std" title="' +
                    esc(T('mail.sig_make_default', 'Als Standard setzen')) + '">\u25CB</button>') +
                '<button class="em-icon-btn" data-act="edit" title="' +
                esc(T('common.edit', 'Bearbeiten')) + '">' + JarvisIcons.pencil() + '</button>' +
                '<button class="em-icon-btn is-danger" data-act="del" title="' +
                esc(T('common.delete', 'Löschen')) + '">' + JarvisIcons.trash() + '</button>' +
                '</div></div></div>';
        }).join('');
        box.querySelectorAll('.em-icon-btn').forEach(function (b) {
            b.addEventListener('click', function () {
                var karte = b.closest('.em-stil-card');
                if (!karte) return;
                var id = karte.getAttribute('data-sig');
                var act = b.getAttribute('data-act');
                if (act === 'edit') oeffneSigFormular(id, karte);
                else if (act === 'del') loescheSig(id);
                else if (act === 'std') setzeSigStandard(id);
            });
        });
        if (_sigEdit && _sigEdit !== 'neu') {
            var k = box.querySelector('.em-stil-card[data-sig="' + _sigEdit + '"]');
            if (k) k.appendChild($('em-sig-edit'));
        }
    }

    var _sigHeim = null;
    function sigFormularHeim() {
        var f = $('em-sig-edit');
        if (!f) return;
        if (!_sigHeim) _sigHeim = f.parentNode;
        if (f.parentNode !== _sigHeim) _sigHeim.appendChild(f);
    }

    function schliesseSigFormular() {
        _sigEdit = null;
        var f = $('em-sig-edit');
        if (!f) return;
        sigFormularHeim();
        f.innerHTML = '';
        f.className = 'hidden';
    }

    function oeffneSigFormular(id, karte) {
        var f = $('em-sig-edit');
        if (!f) return;
        if (_sigEdit === (id || 'neu')) { schliesseSigFormular(); return; }
        if (!_sigHeim) _sigHeim = f.parentNode;
        _sigEdit = id || 'neu';
        var e = id ? (_signaturen.filter(function (x) { return x.id === id; })[0] || {}) : {};
        var g = (_status && _status.grenzen) || {};
        var tmax = g.sig_text_max || 4000;
        var hmax = g.sig_html_max || 60000;
        f.className = id ? 'em-stil-edit' : '';
        f.innerHTML =
            '<div class="em-field" style="margin-top:12px;"><label>'
            + T('mail.sig_name', 'Name der Signatur') + '</label>'
            + '<input data-tabfill-nein="Aufzaehlung mehrerer Beispiele – als Feldinhalt Unsinn" type="text" id="em-g-name" maxlength="' + (g.sig_name_max || 60)
            + '" placeholder="' + esc(T('mail.sig_name_ph', 'z. B. Standard, Kurz, Englisch'))
            + '"></div>'
            + '<div class="em-field" style="margin-top:10px;"><label>'
            + T('mail.sig_text', 'Signatur (Text)') + '</label>'
            + '<textarea id="em-g-text" rows="7" maxlength="' + tmax + '"></textarea>'
            + '<span class="em-hint">' + T('mail.sig_text_hint',
                'Wird wörtlich angehängt – die KI ändert daran nichts.')
            + ' <span id="em-g-count"></span></span></div>'
            + '<div class="em-field" style="margin-top:10px;"><label>'
            + T('mail.sig_html', 'HTML-Fassung (optional)') + '</label>'
            + '<textarea id="em-g-html" rows="6" maxlength="' + hmax + '"></textarea>'
            + '<span class="em-hint">' + T('mail.sig_html_hint',
                'Wirkt nur bei HTML-Antworten. Skripte werden entfernt.')
            + ' <span id="em-g-hcount"></span></span></div>'
            + '<div class="em-field" style="margin-top:10px;"><label>'
            + '<input type="checkbox" id="em-g-std" style="width:auto;margin-right:8px;">'
            + T('mail.sig_is_default', 'Als Standard verwenden, wenn nichts gewählt ist')
            + '</label></div>'
            + '<div class="em-row"><button class="em-btn em-btn-primary" id="em-g-save">'
            + (id ? T('common.save', 'Speichern') : T('mail.sig_create', 'Signatur anlegen'))
            + '</button><button class="em-btn" id="em-g-cancel">'
            + T('common.cancel', 'Abbrechen') + '</button>'
            + '<span class="em-status" id="em-g-status"></span></div>';
        // Werte per `.value` setzen, NICHT in den HTML-String: ein `</textarea>`
        // im gespeicherten HTML wuerde den Block sonst vorzeitig schliessen -
        // und genau dieses Feld enthaelt bestimmungsgemaess Markup.
        $('em-g-name').value = e.name || '';
        $('em-g-text').value = e.text || '';
        $('em-g-html').value = e.html || '';
        $('em-g-std').checked = !!e.standard || (!id && !_signaturen.length);
        zaehlerBinden($('em-g-text'), $('em-g-count'), tmax);
        zaehlerBinden($('em-g-html'), $('em-g-hcount'), hmax);
        $('em-g-save').addEventListener('click', function () { speichereSig(id); });
        $('em-g-cancel').addEventListener('click', schliesseSigFormular);
        if (karte) karte.appendChild(f); else sigFormularHeim();
        $('em-g-name').focus();
    }

    function speichereSig(id) {
        var daten = {
            name: (($('em-g-name') || {}).value || '').trim(),
            text: (($('em-g-text') || {}).value || ''),
            html: (($('em-g-html') || {}).value || ''),
            standard: !!(($('em-g-std') || {}).checked)
        };
        melde('em-g-status', T('common.saving', 'Speichere…'));
        var p = id ? sende('/api/email/signatures/' + encodeURIComponent(id), 'PUT', daten)
            : sende('/api/email/signatures', 'POST', daten);
        return p.then(function (d) {
            _signaturen = d.signaturen || [];
            schliesseSigFormular();
            zeichneSignaturen();
            melde('em-sig-status', T('mail.sig_saved', '✓ Signatur gespeichert.'), 'ok');
            fuelleSigWahl();
        }).catch(function (e) { melde('em-g-status', e.message, 'fehler'); });
    }

    /* Signatur aus dem Postfach uebernehmen (Exchange/OWA).

       Bei 409 ("gibt es schon") wird gefragt statt ueberschrieben - der
       vorhandene Eintrag kann von Hand nachbearbeitet worden sein. Hier ist
       `confirm` in Ordnung: das ist eine normale Seite, kein Aufgabenfenster. */
    function uebernehmeSig(ersetzen) {
        var knopf = $('em-sig-import');
        if (knopf) knopf.disabled = true;
        melde('em-sig-status', T('mail.sig_import_run', 'Lese Signatur aus dem Postfach…'));
        return sende('/api/email/signatures/import', 'POST', { ersetzen: !!ersetzen })
            .then(function (d) {
                _signaturen = d.signaturen || [];
                zeichneSignaturen();
                fuelleSigWahl();
                // Verlorene Bilder werden GENANNT: eine in Outlook gebaute
                // Signatur verweist ihr Logo auf einen Pfad des eigenen
                // Rechners (file:///C:/Users/...), den der Server nicht
                // aufloesen kann. Ohne den Satz fehlt das Logo unerklaert.
                var txt = d.art === 'aktualisiert'
                    ? T('mail.sig_import_upd', '✓ Signatur aus dem Postfach aufgefrischt.')
                    : T('mail.sig_import_new', '✓ Signatur aus dem Postfach übernommen.');
                if (d.bilder_weg > 0) {
                    txt += ' ' + T('mail.sig_import_imgs',
                        'Bilder wurden nicht übernommen (%n) – sie liegen in Outlook '
                        + 'auf deinem Rechner und sind vom Server aus nicht erreichbar.')
                        .replace('%n', d.bilder_weg);
                }
                melde('em-sig-status', txt, 'ok');
            })
            .catch(function (e) {
                if (e.status === 409 && !ersetzen) {
                    melde('em-sig-status', '');
                    if (window.confirm(T('mail.sig_import_ask',
                        'Es gibt bereits eine übernommene Signatur. Soll sie durch den '
                        + 'aktuellen Stand aus dem Postfach ersetzt werden? Eigene '
                        + 'Änderungen daran gehen dabei verloren.'))) {
                        return uebernehmeSig(true);
                    }
                    return null;
                }
                melde('em-sig-status', e.message, 'fehler');
                return null;
            })
            .then(function (x) {
                if (knopf) knopf.disabled = false;
                return x;
            });
    }

    function setzeSigStandard(id) {
        return sende('/api/email/signatures/' + encodeURIComponent(id), 'PUT',
                     { standard: true })
            .then(function (d) {
                _signaturen = d.signaturen || [];
                zeichneSignaturen();
                fuelleSigWahl();
            })
            .catch(function (e) { melde('em-sig-status', e.message, 'fehler'); });
    }

    function loescheSig(id) {
        var e = _signaturen.filter(function (x) { return x.id === id; })[0] || {};
        if (!window.confirm(T('mail.sig_del_confirm',
            'Diese Signatur wirklich löschen? Antworten ohne eigene Auswahl nehmen danach die Standard-Signatur.')
            + '\n\n' + (e.name || ''))) return Promise.resolve();
        return sende('/api/email/signatures/' + encodeURIComponent(id), 'DELETE')
            .then(function (d) {
                _signaturen = d.signaturen || [];
                if (_sigEdit === id) schliesseSigFormular();
                zeichneSignaturen();
                fuelleSigWahl();
                melde('em-sig-status', T('mail.sig_deleted', 'Signatur entfernt.'), 'ok');
            })
            .catch(function (e2) { melde('em-sig-status', e2.message, 'fehler'); });
    }

    /* Auswahlfeld im Regel-Formular neu befuellen (falls es offen steht). */
    /* ── Auswertungs-Vorlagen des Outlook-Add-ins ─────────────────────── */
    /* Gegenstueck zu den Jira-Vorlagen. Was jemand AENDERN darf, entscheidet
       der Server (mail_vorlagen.speichern/loeschen); hier wird es nur
       ANGEZEIGT: Stift und Muelleimer erscheinen an gemeinsamen Vorlagen nur
       fuer Administratoren. Den Stern darf jeder an jede Vorlage setzen - er
       markiert die eigene Wahl, nicht die Vorlage. */
    function ladeVorlagen() {
        return hole('/api/email/vorlagen')
            .then(function (d) {
                _vorl = {
                    global: d.global || [], eigene: d.eigene || [],
                    darf_global: !!d.darf_global, standard: d.standard || '',
                    text_max: d.text_max || 2000, name_max: d.name_max || 60
                };
                zeichneVorlagen();
            })
            .catch(function (e) { melde('em-vorl-status', e.message, 'fehler'); });
    }

    function vorlageFinden(id) {
        var alle = _vorl.eigene.map(function (v) { return { v: v, global: false }; })
            .concat(_vorl.global.map(function (v) { return { v: v, global: true }; }));
        return alle.filter(function (e) { return e.v.id === id; })[0] || null;
    }

    function zeichneVorlagen() {
        var box = $('em-vorl-list');
        if (!box) return;
        vorlFormularHeim();
        var alle = _vorl.eigene.map(function (v) { return { v: v, global: false }; })
            .concat(_vorl.global.map(function (v) { return { v: v, global: true }; }));
        if (!alle.length) {
            box.innerHTML = '<div class="em-empty">' + esc(T('mvorl.none',
                'Noch keine Vorlage angelegt.')) + '</div>';
            return;
        }
        box.innerHTML = alle.map(function (e) {
            var ist = _vorl.standard === e.v.id;
            var darf = !e.global || _vorl.darf_global;
            var vorschau = (e.v.text || '').replace(/\s+/g, ' ').slice(0, 110);
            return '<div class="em-stil-card' + (ist ? ' is-std' : '') +
                '" data-vorl="' + esc(e.v.id) + '">' +
                '<div class="em-stil-row"><div class="em-stil-main">' +
                '<div class="em-stil-name">' + esc(e.v.name) +
                (e.global ? '<span class="em-badge">' + esc(T('mvorl.shared', 'gemeinsam')) + '</span>' : '') +
                '</div>' +
                '<div class="em-stil-meta">' + esc(vorschau) + '</div>' +
                '</div><div class="em-stil-acts">' +
                '<button class="em-icon-btn" data-act="std" aria-pressed="' + (ist ? 'true' : 'false') +
                '" title="' + esc(ist ? T('mvorl.star_unset', 'Vorauswahl aufheben')
                    : T('mvorl.star_set', 'Als meine Vorauswahl im Add-in markieren')) + '">' +
                JarvisIcons.star(ist) + '</button>' +
                (darf ? '<button class="em-icon-btn" data-act="edit" title="' +
                    esc(T('common.edit', 'Bearbeiten')) + '">' + JarvisIcons.pencil() + '</button>' +
                    '<button class="em-icon-btn is-danger" data-act="del" title="' +
                    esc(T('common.delete', 'Löschen')) + '">' + JarvisIcons.trash() + '</button>' : '') +
                '</div></div></div>';
        }).join('');
        box.querySelectorAll('.em-icon-btn').forEach(function (knopf) {
            knopf.addEventListener('click', function () {
                var karte = knopf.closest('.em-stil-card');
                var id = karte.getAttribute('data-vorl');
                var act = knopf.getAttribute('data-act');
                if (act === 'edit') oeffneVorlFormular(id, karte);
                else if (act === 'del') loescheVorlage(id);
                else if (act === 'std') setzeVorlStandard(_vorl.standard === id ? '' : id);
            });
        });
        if (_vorlEdit && _vorlEdit !== 'neu') {
            var k = box.querySelector('.em-stil-card[data-vorl="' + _vorlEdit + '"]');
            if (k) k.appendChild($('em-vorl-edit'));
        }
    }

    function vorlFormularHeim() {
        var f = $('em-vorl-edit');
        if (!f) return;
        if (!_vorlHeim) _vorlHeim = f.parentNode;
        if (f.parentNode !== _vorlHeim) _vorlHeim.appendChild(f);
    }

    function schliesseVorlFormular() {
        _vorlEdit = null;
        var f = $('em-vorl-edit');
        if (!f) return;
        vorlFormularHeim();
        f.innerHTML = '';
        f.className = 'hidden';
    }

    function oeffneVorlFormular(id, karte) {
        var f = $('em-vorl-edit');
        if (!f) return;
        // Zweiter Klick auf denselben Eintrag schliesst wieder.
        if (_vorlEdit === (id || 'neu')) { schliesseVorlFormular(); return; }
        if (!_vorlHeim) _vorlHeim = f.parentNode;
        _vorlEdit = id || 'neu';
        var e = id ? vorlageFinden(id) : null;
        var v = e ? e.v : {};
        f.className = id ? 'em-stil-edit' : '';
        f.innerHTML =
            '<div class="em-field" style="margin-top:12px;"><label>'
            + esc(T('mvorl.name', 'Name')) + '</label>'
            + '<input data-tabfill type="text" id="em-v-name" maxlength="' + (_vorl.name_max || 60)
            + '" placeholder="' + esc(T('mvorl.name_ph', 'z. B. Kurz (Team-Leitung)')) + '"></div>'
            + '<div class="em-field" style="margin-top:10px;"><label>'
            + esc(T('mvorl.text', 'Anweisung')) + '</label>'
            + '<textarea data-tabfill-nein="Beschreibung dessen, was hineingehoert – kein Wert" id="em-v-text" rows="5" maxlength="'
            + (_vorl.text_max || 2000) + '" placeholder="'
            + esc(T('mvorl.text_ph', 'Worauf soll die Auswertung hinauslaufen?')) + '"></textarea>'
            + '<span class="em-hint">' + esc(T('mvorl.text_hint',
                'Bestimmt nur, was aus der E-Mail herausgezogen wird – sie löst nie eine Aktion aus.'))
            + ' <span id="em-v-count"></span></span></div>'
            + (_vorl.darf_global ? '<div class="em-field" style="margin-top:10px;"><label>'
                + '<input type="checkbox" id="em-v-global" style="width:auto;margin-right:8px;">'
                + esc(T('mvorl.global', 'Für alle Benutzer (gemeinsame Vorlage)'))
                + '</label></div>' : '')
            + '<div class="em-row"><button class="em-btn em-btn-primary" id="em-v-save">'
            + esc(id ? T('common.save', 'Speichern') : T('mvorl.create', 'Vorlage anlegen'))
            + '</button><button class="em-btn" id="em-v-cancel">'
            + esc(T('common.cancel', 'Abbrechen')) + '</button>'
            + '<span class="em-status" id="em-v-status"></span></div>';
        $('em-v-name').value = v.name || '';
        $('em-v-text').value = v.text || '';
        if ($('em-v-global')) $('em-v-global').checked = !!(e && e.global);
        zaehlerBinden($('em-v-text'), $('em-v-count'), (_vorl.text_max || 2000));
        $('em-v-save').addEventListener('click', function () { speichereVorlage(id); });
        $('em-v-cancel').addEventListener('click', schliesseVorlFormular);
        if (karte) karte.appendChild(f); else vorlFormularHeim();
        $('em-v-name').focus();
    }

    function speichereVorlage(id) {
        var daten = {
            id: id || '',
            name: (($('em-v-name') || {}).value || '').trim(),
            text: (($('em-v-text') || {}).value || ''),
            global: !!(($('em-v-global') || {}).checked)
        };
        // Ohne Haken (Nicht-Admin) bleibt eine gemeinsame Vorlage gemeinsam -
        // der Benutzer darf sie ohnehin nicht aendern, der Server weist es ab.
        melde('em-v-status', T('common.saving', 'Speichere…'));
        return sende('/api/email/vorlagen', 'POST', daten)
            .then(function () {
                schliesseVorlFormular();
                melde('em-vorl-status', T('mvorl.saved', '✓ Vorlage gespeichert.'), 'ok');
                return ladeVorlagen();
            })
            .catch(function (e) { melde('em-v-status', e.message, 'fehler'); });
    }

    function setzeVorlStandard(id) {
        return sende('/api/email/vorlagen/standard', 'POST', { id: id })
            .then(function (d) {
                _vorl.standard = (d && d.standard) || '';
                zeichneVorlagen();
            })
            .catch(function (e) { melde('em-vorl-status', e.message, 'fehler'); });
    }

    function loescheVorlage(id) {
        var e = vorlageFinden(id);
        if (!e) return Promise.resolve();
        var frage = e.global
            ? T('mvorl.del_confirm_global', 'Diese gemeinsame Vorlage wirklich löschen? Sie verschwindet für alle Benutzer.')
            : T('mvorl.del_confirm', 'Diese Vorlage wirklich löschen?');
        if (!window.confirm(frage + '\n\n' + (e.v.name || ''))) return Promise.resolve();
        return sende('/api/email/vorlagen/' + encodeURIComponent(id), 'DELETE')
            .then(function () {
                if (_vorlEdit === id) schliesseVorlFormular();
                melde('em-vorl-status', T('mvorl.deleted', 'Vorlage entfernt.'), 'ok');
                return ladeVorlagen();
            })
            .catch(function (e2) { melde('em-vorl-status', e2.message, 'fehler'); });
    }

    function fuelleSigWahl() {
        var sel = $('em-f-sig');
        if (!sel) return;
        var alt = sel.value;
        sel.innerHTML = sigOptionen(alt);
    }

    function sigOptionen(gewaehlt) {
        var std = _signaturen.filter(function (e) { return e.standard; })[0];
        var h = '<option value=""' + (gewaehlt ? '' : ' selected') + '>' + (std
            ? esc(std.name) + ' *'
            : esc(T('mail.sig_opt_none', 'keine Signatur'))) + '</option>';
        h += _signaturen.filter(function (e) { return !e.standard; }).map(function (e) {
            return '<option value="' + esc(e.id) + '"' +
                (gewaehlt === e.id ? ' selected' : '') + '>' + esc(e.name) + '</option>';
        }).join('');
        if (!_signaturen.length) return h;
        return h + '<option value="-"' + (gewaehlt === '-' ? ' selected' : '') + '>' +
            esc(T('mail.sig_opt_off', '– ohne Signatur –')) + '</option>';
    }

    /* Format-Pulldown. Rich-Text steht drin und ist ABGESCHALTET: Exchange kann
       ueber EWS nur HTML oder Text als BodyType setzen, und was Outlook
       "Rich-Text" nennt, ist TNEF (winmail.dat). Weglassen liesse die Frage
       "warum fehlt das?" unbeantwortet; waehlbar machen und HTML daraus machen
       waere eine Behauptung. */
    function formatOptionen(gewaehlt) {
        // Auf 'text' pruefen, nicht auf 'html': LEER heisst "keine Vorgabe" und
        // ist seit 2026-08-26 HTML. Andersherum stuende an einem unberuehrten
        // Postfach "Nur Text", waehrend der Server HTML sendet.
        var vorgabe = ((_konto || {}).antwort_format === 'text')
            ? T('mail.fmt_text', 'Nur Text') : 'HTML';
        return '<option value=""' + (gewaehlt ? '' : ' selected') + '>' +
            esc(T('mail.fmt_default', 'Vorgabe') + ' (' + vorgabe + ')') + '</option>' +
            '<option value="html"' + (gewaehlt === 'html' ? ' selected' : '') + '>HTML</option>' +
            '<option value="text"' + (gewaehlt === 'text' ? ' selected' : '') + '>' +
            esc(T('mail.fmt_text', 'Nur Text')) + '</option>' +
            '<option value="richtext" disabled title="' +
            esc(T('mail.fmt_rtf_why',
                  'Exchange kann über EWS nur HTML oder Text setzen – Rich-Text (winmail.dat) ist nicht möglich.')) +
            '">' + esc(T('mail.fmt_rtf', 'Rich-Text (nicht möglich)')) + '</option>';
    }

    /* Auswahlfeld im Regel-Formular neu befuellen (falls es offen steht). */
    function fuelleStilWahl() {
        var sel = $('em-f-stil');
        if (!sel) return;
        var alt = sel.value;
        sel.innerHTML = stilOptionen(alt);
    }

    function stilOptionen(gewaehlt) {
        var std = _stile.filter(function (e) { return e.standard; })[0];
        // DER STANDARD STEHT ALS ERSTER EINTRAG – mit `*` und mit dem WERT "".
        //
        // Das ist keine Kosmetik: "" heisst "nichts ausdruecklich gewaehlt", und
        // nur dann greift in einer Regel ein im Prompt genannter Stil. Wuerde
        // hier die KENNUNG des Standardstils stehen, waere das Feld immer
        // gesetzt und die sprachliche Nennung damit tot.
        //
        // Frueher stand an dieser Stelle "Standard – <Name>"; bei einem Stil
        // namens "Standard" kam "Standard – Standard" heraus (gemeldet
        // 2026-08-18). Der Name allein plus `*` sagt dasselbe kuerzer.
        var h = '<option value=""' + (gewaehlt ? '' : ' selected') + '>' + (std
            ? esc(std.name) + ' *'
            : esc(T('mail.style_opt_none', 'kein Stil'))) + '</option>';
        // „automatisch Stil waehlen": das Modell bekommt alle Stile und sucht
        // sich einen aus. Steht auch hier im Regel-Formular zur Verfuegung
        // (Vorgabe des Nutzers, 2026-08-19).
        h += '<option value="auto"' + (gewaehlt === 'auto' ? ' selected' : '') +
            '>' + esc(T('mail.style_opt_auto', 'automatisch Stil wählen')) + '</option>';
        // Der Standard wird NICHT zusaetzlich mit eigener Kennung gelistet – er
        // waere sonst zweimal in der Liste, und genau das war das Problem.
        h += _stile.filter(function (e) { return !e.standard; }).map(function (e) {
            return '<option value="' + esc(e.id) + '"' +
                (gewaehlt === e.id ? ' selected' : '') + '>' + esc(e.name) + '</option>';
        }).join('');
        // "-" ist die ausdrueckliche Wahl "ohne Stil" – unterscheidbar von
        // "nichts gewaehlt" (leer). Ohne Stile waere sie sinnlos.
        if (_stile.length) {
            h += '<option value="-"' + (gewaehlt === '-' ? ' selected' : '') + '>' +
                esc(T('mail.style_opt_off', '– ohne Stil –')) + '</option>';
        }
        return h;
    }

    /* ── Regeln ────────────────────────────────────────────────────────── */
    function ladeRegeln() {
        return hole('/api/email/rules?lang=' + serverSprache())
            .then(function (d) {
                _regeln = d.regeln || [];
                if (d.bereiche) { _bereiche = d.bereiche; _bereicheLang = sprache(); }
                zeichneRegeln();
            })
            .catch(function (e) { melde('em-rules-status', e.message, 'fehler'); });
    }

    function heimHolen() {
        // FALLSTRICK: liegt das Formular in der Liste, wuerde innerHTML='' es
        // MITLOESCHEN (danach liefert getElementById null). Deshalb VOR dem
        // Neuaufbau heimholen – gleiches Muster wie bei der Extraktions-Vorschau
        // in /wissen und dem Rollen-Formular.
        var box = $('em-rule-edit');
        if (!box) return;
        if (!_editHeim) return;          // noch nie verschoben
        if (box.parentNode !== _editHeim) _editHeim.appendChild(box);
    }

    function zeichneRegeln() {
        heimHolen();
        var box = $('em-rules');
        if (!box) return;
        if (!_regeln.length) {
            box.innerHTML = '<div class="em-empty">'
                + T('mail.rules_empty', 'Noch keine Regel. Mit „+ Neue Regel" anfangen – '
                    + 'zum Beispiel: „Wenn eine Rechnung eingeht, verschiebe sie in den Ordner '
                    + 'Buchhaltung und antworte dem Absender mit einer kurzen Bestätigung."')
                + '</div>';
            if (_editId === 'neu') oeffneFormular(null, null);
            return;
        }
        var h = '';
        _regeln.forEach(function (r) {
            var bereiche = (r.bereiche || []).map(function (b) {
                var t = _bereiche.filter(function (x) { return x.id === b; })[0];
                return t ? t.name : b;
            }).join(', ');
            h += '<div class="em-rule-card' + (r.enabled ? '' : ' is-off') + '" data-rid="'
                + esc(r.id) + '">'
                + '<div class="em-rule-row">'
                + '<div class="em-rule-main">'
                + '<div class="em-rule-name">' + esc(r.name)
                + (r.enabled ? '' : '<span class="em-badge">' + T('mail.disabled', 'aus') + '</span>')
                + '</div>'
                + '<div class="em-rule-meta">' + esc(r.ordner || 'INBOX') + ' · '
                + T('mail.every', 'alle') + ' ' + (r.intervall_min || 5) + ' min · '
                + esc(bereiche)
                + (r.letzter_lauf ? ' · ' + T('mail.last_run', 'zuletzt') + ' '
                    + esc(zeit(r.letzter_lauf)) : '')
                + '</div></div>'
                + '<div class="em-rule-acts">'
                + '<button class="em-icon-btn" data-act="toggle" title="'
                + (r.enabled ? T('mail.pause', 'Regel anhalten') : T('mail.resume', 'Regel aktivieren'))
                + '">' + (r.enabled ? '⏸' : '▶') + '</button>'
                // Monochrome TEXTZEICHEN, keine Emojis: 🗑/⚡ werden je nach System
                // farbig gerendert und folgen keinem Theme (dieselbe Regel wie bei
                // .kb-hdr-btn und dem ⧉-Fund im Medien-Kontextmenue).
                + '<button class="em-icon-btn" data-act="run" title="'
                + T('mail.testrun', 'Jetzt testen (neueste passende Nachricht)') + '">⟳</button>'
                + '<button class="em-icon-btn" data-act="edit" title="'
                + T('common.edit', 'Bearbeiten') + '">' + JarvisIcons.pencil() + '</button>'
                + '<button class="em-icon-btn is-danger" data-act="del" title="'
                + T('common.delete', 'Löschen') + '">' + JarvisIcons.trash() + '</button>'
                + '</div></div></div>';
        });
        box.innerHTML = h;

        box.querySelectorAll('.em-icon-btn').forEach(function (b) {
            b.addEventListener('click', function () {
                var karte = b.closest('.em-rule-card');
                var rid = karte && karte.dataset.rid;
                var r = _regeln.filter(function (x) { return x.id === rid; })[0];
                if (!r) return;
                var act = b.dataset.act;
                if (act === 'toggle') return schalte(r);
                if (act === 'run') return testlauf(r, b);
                if (act === 'edit') return (_editId === r.id)
                    ? schliesseFormular() : oeffneFormular(r, karte);
                if (act === 'del') return loescheRegel(r);
            });
        });

        // Ein offenes Formular wieder unter seine Zeile setzen
        if (_editId && _editId !== 'neu') {
            var karte = box.querySelector('.em-rule-card[data-rid="' + _editId + '"]');
            var r = _regeln.filter(function (x) { return x.id === _editId; })[0];
            if (karte && r) oeffneFormular(r, karte);
        } else if (_editId === 'neu') {
            oeffneFormular(null, null);
        }
    }

    function schalte(r) {
        // Sendet AUSSCHLIESSLICH `enabled` – sonst schriebe der Schalter den
        // Formularstand mit (der Merge laeuft ueber die Feld-Whitelist).
        return sende('/api/email/rules/' + encodeURIComponent(r.id), 'PUT',
            { enabled: !r.enabled })
            .then(ladeRegeln)
            .catch(function (e) { melde('em-rules-status', e.message, 'fehler'); });
    }

    function loescheRegel(r) {
        if (!window.confirm(T('mail.rule_del_confirm', 'Regel „%s" wirklich löschen?')
            .replace('%s', r.name))) return Promise.resolve();
        return sende('/api/email/rules/' + encodeURIComponent(r.id), 'DELETE')
            .then(function () {
                if (_editId === r.id) { _editId = null; }
                melde('em-rules-status', T('mail.rule_deleted', 'Regel gelöscht.'), 'ok');
                return ladeRegeln();
            })
            .catch(function (e) { melde('em-rules-status', e.message, 'fehler'); });
    }

    function testlauf(r, knopf) {
        if (knopf) knopf.disabled = true;
        melde('em-rules-status', T('mail.testrun_wait',
            'Testlauf läuft – das Modell arbeitet wirklich (kann Minuten dauern).'));
        return sende('/api/email/rules/' + encodeURIComponent(r.id) + '/run', 'POST')
            .then(function (d) {
                var b = d.bericht || {};
                if (b.fehler) {
                    melde('em-rules-status', b.fehler, 'fehler');
                } else if (!b.verarbeitet) {
                    melde('em-rules-status', T('mail.testrun_none',
                        'Keine passende, noch unverarbeitete Nachricht gefunden.'));
                } else {
                    var a = (b.aktionen || [])[0] || {};
                    melde('em-rules-status', '✓ ' + (a.ergebnis || T('mail.testrun_ok', 'Lauf beendet.')), 'ok');
                }
                return ladeLog();
            })
            .catch(function (e) { melde('em-rules-status', e.message, 'fehler'); })
            .finally(function () { if (knopf) knopf.disabled = false; });
    }

    /* ── Regel-Formular (wandert, aber es gibt nur EINES) ──────────────── */
    function oeffneFormular(r, karte) {
        var box = $('em-rule-edit');
        if (!box) return;
        // Heimatplatz NUR beim ersten Verschieben merken – ein erneutes Auslesen
        // wuerde die verschobene Position als "Heimat" festschreiben.
        if (!_editHeim) _editHeim = box.parentNode;
        _editId = r ? r.id : 'neu';

        var neu = !r;
        r = r || { name: '', prompt: '', ordner: 'INBOX', bereiche: ['mail'],
                   intervall_min: 5, max_je_lauf: 3, nur_ungelesen: true,
                   markiere_gelesen: false, von_filter: '', betreff_filter: '',
                   enabled: true };

        var g = (_status && _status.grenzen) || {};
        box.className = 'em-edit-box';
        box.innerHTML =
            '<div class="em-grid" style="margin-top:14px;">'
            + '<div class="em-field"><label>' + T('mail.f_name', 'Name der Regel') + '</label>'
            + '<input type="text" id="em-f-name" maxlength="120"></div>'
            + '<div class="em-field"><label>' + T('mail.f_folder', 'Ordner') + '</label>'
            + '<input data-tabfill type="text" id="em-f-ordner" list="em-ordner-liste" placeholder="INBOX">'
            + '<datalist id="em-ordner-liste"></datalist></div>'
            + '</div>'
            + '<div class="em-field" style="margin-top:12px;">'
            + '<label>' + T('mail.f_prompt', 'Prompt – was soll mit der Nachricht geschehen?') + '</label>'
            + '<textarea id="em-f-prompt" data-tabfill maxlength="' + (g.prompt_max || 8000) + '" placeholder="'
            + esc(T('mail.f_prompt_ph',
                'Beispiel: Prüfe, ob es sich um eine Rechnung handelt. Wenn ja, verschiebe die '
                + 'Nachricht in den Ordner Buchhaltung und antworte dem Absender mit einer kurzen '
                + 'Eingangsbestätigung. Wenn Angaben fehlen, speichere stattdessen einen Entwurf.'))
            + '"></textarea>'
            + '<span class="em-hint">' + T('mail.f_prompt_hint',
                'Das Modell wählt die Aktion selbst. Schreib klar, was zutreffen muss und was dann '
                + 'passieren soll – und was im Zweifel NICHT passieren darf.') + '</span></div>'
            + '<div class="em-field" style="margin-top:12px;">'
            + '<label>' + T('mail.f_style', 'Stil für Antworten dieser Regel') + '</label>'
            + '<select id="em-f-stil">' + stilOptionen(r.stil || '') + '</select>'
            + '<span class="em-hint">' + T('mail.f_style_hint',
                'Bestimmt nur den Ton. Ohne Auswahl gilt der Standard-Stil – oder der Stil, '
                + 'den du im Prompt beim Namen nennst („Antworte im Stil ‚Förmlich‘“). '
                + 'Eine Auswahl hier gewinnt gegen die Nennung im Prompt.') + '</span></div>'
            // Format und Signatur DIESER Regel. Sie wirken auf jede Antwort,
            // die die Regel automatisch schreibt - also dort, wo niemand
            // gegenliest. Deshalb Felder und keine Prompt-Formulierung: das
            // Modell sieht keins von beiden und kann sie nicht umstellen.
            + '<div class="em-field" style="margin-top:12px;">'
            + '<label>' + T('mail.fmt_pick', 'Format') + '</label>'
            + '<select id="em-f-fmt">' + formatOptionen(r.format || '') + '</select></div>'
            + '<div class="em-field" style="margin-top:10px;">'
            + '<label>' + T('mail.sig_pick', 'Signatur') + '</label>'
            + '<select id="em-f-sig">' + sigOptionen(r.signatur || '') + '</select>'
            + '<span class="em-hint">' + T('mail.sig_rule_hint',
                'Wird wörtlich an jede Antwort dieser Regel gehängt. Ohne Auswahl gilt die '
                + 'Standard-Signatur.') + '</span></div>'
            + '<div class="em-field" style="margin-top:12px;">'
            + '<label>' + T('mail.f_areas', 'Werkzeuge, die diese Regel benutzen darf') + '</label>'
            + '<div class="em-tools" id="em-f-areas"></div></div>'
            + '<div class="em-grid em-grid-3" style="margin-top:12px;">'
            + '<div class="em-field"><label>' + T('mail.f_interval', 'Prüfen alle … Minuten') + '</label>'
            + '<input type="number" id="em-f-intervall" min="' + (g.min_intervall || 1)
            + '" max="' + (g.max_intervall || 1440) + '"></div>'
            + '<div class="em-field"><label>' + T('mail.f_max', 'Nachrichten je Durchgang') + '</label>'
            + '<input type="number" id="em-f-max" min="1" max="' + (g.max_je_lauf || 10) + '"></div>'
            + '<div class="em-field"><label>' + T('mail.f_from', 'Nur von diesen Absendern') + '</label>'
            + '<input data-tabfill-nein="Filtermuster – die Beispiele zeigen nur die Schreibweise" type="text" id="em-f-von" placeholder="rechnung@, @lieferant.de, name@*"></div>'
            + '</div>'
            // Der Hinweis ist nicht Kosmetik: am 2026-08-17 stand eine
            // Absender-Bedingung NUR im Prompt, das Feld war leer - die Regel
            // hat daraufhin zwei fremde Empfaenger angeschrieben.
            + '<span class="em-hint">' + T('mail.f_from_hint',
                'WICHTIG: Wenn die Regel nur bei bestimmten Absendern gelten soll, gehört das '
                + 'hier hinein – nicht ins Prompt. Nur dieses Feld wird geprüft, bevor ein '
                + 'Sprachmodell die Nachricht überhaupt sieht; im Prompt ist eine Bedingung nur '
                + 'eine Bitte, die falsch bewertet werden kann. Mehrere durch Komma, '
                + '* als Platzhalter. Leer = alle Absender.') + '</span>'
            + '<div class="em-grid" style="margin-top:12px;">'
            + '<div class="em-field"><label>' + T('mail.f_subject', 'Nur Betreff enthält (optional)') + '</label>'
            + '<input data-tabfill-nein="Filtermuster – die Beispiele zeigen nur die Schreibweise" type="text" id="em-f-betreff" placeholder="Rechnung, Invoice, AW:*"></div>'
            + '<div class="em-field" style="justify-content:flex-end;gap:8px;">'
            + '<label><input type="checkbox" id="em-f-unread" style="width:auto;margin-right:8px;">'
            + T('mail.f_unread', 'nur ungelesene Nachrichten') + '</label>'
            + '<label><input type="checkbox" id="em-f-read" style="width:auto;margin-right:8px;">'
            + T('mail.f_read', 'nach Bearbeitung als gelesen markieren') + '</label>'
            + '</div></div>'
            // BSI H8/H9-Rest: Senden/Antworten/Weiterleiten/Loeschen nur mit Freigabe.
            + '<label style="display:block;margin-top:10px;"><input type="checkbox" id="em-f-aussen" style="width:auto;margin-right:8px;">'
            + T('mail.f_aussen', 'Darf senden, antworten, weiterleiten und löschen') + '</label>'
            + '<span class="em-hint">' + T('mail.f_aussen_hint', 'Ohne Häkchen liest und sortiert die Regel nur; Senden, Antworten, Weiterleiten und Löschen werden abgewiesen und im Protokoll genannt.') + '</span>'
            + '<div class="em-row">'
            + '<button class="em-btn em-btn-primary" id="em-f-save">'
            + (neu ? T('mail.f_create', 'Regel anlegen') : T('common.save', 'Speichern')) + '</button>'
            + '<button class="em-btn" id="em-f-cancel">' + T('common.cancel', 'Abbrechen') + '</button>'
            + '<span class="em-status" id="em-f-status"></span>'
            + '</div>';
        box.classList.remove('hidden');

        // Werte setzen (nach dem Aufbau, damit die Felder existieren)
        $('em-f-name').value = r.name || '';
        $('em-f-ordner').value = r.ordner || 'INBOX';
        $('em-f-prompt').value = r.prompt || '';
        $('em-f-intervall').value = r.intervall_min || 5;
        $('em-f-max').value = r.max_je_lauf || 3;
        $('em-f-von').value = r.von_filter || '';
        $('em-f-betreff').value = r.betreff_filter || '';
        if ($('em-f-stil')) $('em-f-stil').value = r.stil || '';
        if ($('em-f-fmt')) $('em-f-fmt').value = r.format || '';
        if ($('em-f-sig')) $('em-f-sig').value = r.signatur || '';
        $('em-f-unread').checked = (r.nur_ungelesen === undefined ? true : !!r.nur_ungelesen);
        $('em-f-read').checked = !!r.markiere_gelesen;
        $('em-f-aussen').checked = r.aussenwirkung === true;
        zeichneBereichsWahl(r.bereiche || ['mail']);
        fuelleOrdner();

        $('em-f-save').addEventListener('click', function () { speichereRegel(neu ? null : _editId); });
        $('em-f-cancel').addEventListener('click', schliesseFormular);

        // Formular wird KIND der Karte – zwei Elemente, die wie eines aussehen
        // sollen, muessen ineinander liegen (sonst bleibt ein Spalt sichtbar).
        if (karte) karte.appendChild(box);
        else if (_editHeim) _editHeim.appendChild(box);
    }

    function zeichneBereichsWahl(gewaehlt) {
        var box = $('em-f-areas');
        if (!box) return;
        box.innerHTML = '';
        var frei = _bereiche.filter(function (b) { return b.freigegeben; });
        if (!frei.length) {
            box.innerHTML = '<span class="em-hint">' + T('mail.no_areas',
                'Der Administrator hat noch keine Werkzeuge freigegeben.') + '</span>';
            return;
        }
        frei.forEach(function (b) {
            var lab = document.createElement('label');
            if (b.pflicht) lab.className = 'is-locked';
            var cb = document.createElement('input');
            cb.type = 'checkbox';
            cb.value = b.id;
            cb.checked = b.pflicht || gewaehlt.indexOf(b.id) >= 0;
            if (b.pflicht) cb.disabled = true;
            lab.appendChild(cb);
            var t = document.createElement('span');
            t.innerHTML = '<b>' + esc(b.name) + (b.id === 'voll' ? ' ⚠' : '') + '</b><br>'
                + '<span class="em-hint">' + esc(b.hinweis || '') + '</span>';
            lab.appendChild(t);
            box.appendChild(lab);
        });
    }

    function fuelleOrdner() {
        var dl = $('em-ordner-liste');
        if (!dl) return;
        var mal = function () {
            dl.innerHTML = '';
            (_ordner || []).forEach(function (o) {
                var op = document.createElement('option');
                op.value = o.pfad || o.name;
                dl.appendChild(op);
            });
        };
        if (_ordner) { mal(); return; }
        // Nur EINMAL laden, und die Liste ist reine Bequemlichkeit: das Formular
        // steht auch ohne sie (Freitextfeld). Eine Maske, die auf eine
        // schmueckende Abfrage wartet, ist der Fehler vom 2026-08-11.
        hole('/api/email/folders')
            .then(function (d) { _ordner = d.ordner || []; mal(); })
            .catch(function () { _ordner = []; });
    }

    function speichereRegel(id) {
        var bereiche = [];
        document.querySelectorAll('#em-f-areas input[type="checkbox"]').forEach(function (cb) {
            if (cb.checked) bereiche.push(cb.value);
        });
        var daten = {
            name: ($('em-f-name') || {}).value || '',
            ordner: (($('em-f-ordner') || {}).value || '').trim() || 'INBOX',
            prompt: ($('em-f-prompt') || {}).value || '',
            bereiche: bereiche,
            intervall_min: parseInt(($('em-f-intervall') || {}).value, 10),
            max_je_lauf: parseInt(($('em-f-max') || {}).value, 10),
            von_filter: (($('em-f-von') || {}).value || '').trim(),
            betreff_filter: (($('em-f-betreff') || {}).value || '').trim(),
            stil: (($('em-f-stil') || {}).value || ''),
            format: (($('em-f-fmt') || {}).value || ''),
            signatur: (($('em-f-sig') || {}).value || ''),
            nur_ungelesen: !!(($('em-f-unread') || {}).checked),
            markiere_gelesen: !!(($('em-f-read') || {}).checked),
            aussenwirkung: !!(($('em-f-aussen') || {}).checked)
        };
        if (isNaN(daten.intervall_min)) delete daten.intervall_min;
        if (isNaN(daten.max_je_lauf)) delete daten.max_je_lauf;

        melde('em-f-status', T('common.saving', 'Speichere…'));
        var p = id
            ? sende('/api/email/rules/' + encodeURIComponent(id), 'PUT', daten)
            : sende('/api/email/rules', 'POST', daten);
        return p.then(function (d) {
            // Formular AUFRAEUMEN, nicht nur die Kennung vergessen: `ladeRegeln`
            // holt den Container zwar heim, leert ihn aber nicht – ohne
            // schliesseFormular() blieb das gefuellte Formular unter der Liste
            // stehen (vom UI-Test gefunden).
            schliesseFormular();
            melde('em-rules-status', T('mail.rule_saved', '✓ Regel gespeichert.'), 'ok');
            return ladeRegeln();
        }).catch(function (e) { melde('em-f-status', e.message, 'fehler'); });
    }

    // Der Sprachwechsel baut das Formular neu auf (die Beschriftungen entstehen
    // beim Oeffnen aus T()). Ohne diese beiden Helfer waere ein Klick auf DE/EN
    // mitten im Tippen Datenverlust – deshalb Stand sichern und zuruecklegen.
    var FORM_FELDER = ['em-f-name', 'em-f-ordner', 'em-f-prompt', 'em-f-intervall',
                       'em-f-max', 'em-f-von', 'em-f-betreff', 'em-f-stil',
                       'em-f-fmt', 'em-f-sig'];
    function formularStand() {
        if (!_editId || !$('em-f-name')) return null;
        var s = { id: _editId, werte: {}, haken: {}, bereiche: [] };
        FORM_FELDER.forEach(function (f) { s.werte[f] = ($(f) || {}).value || ''; });
        ['em-f-unread', 'em-f-read'].forEach(function (f) {
            s.haken[f] = !!(($(f) || {}).checked);
        });
        document.querySelectorAll('#em-f-areas input[type="checkbox"]').forEach(function (cb) {
            if (cb.checked) s.bereiche.push(cb.value);
        });
        return s;
    }
    function formularStandSetzen(s) {
        if (!s || _editId !== s.id || !$('em-f-name')) return;
        FORM_FELDER.forEach(function (f) { if ($(f)) $(f).value = s.werte[f]; });
        Object.keys(s.haken).forEach(function (f) { if ($(f)) $(f).checked = s.haken[f]; });
        zeichneBereichsWahl(s.bereiche);
    }

    function schliesseFormular() {
        _editId = null;
        var box = $('em-rule-edit');
        if (!box) return;
        heimHolen();
        box.innerHTML = '';
        box.className = 'hidden';
    }

    /* ── Protokoll ─────────────────────────────────────────────────────── */
    function ladeLog() {
        return hole('/api/email/log?limit=60')
            .then(function (d) { zeichneLog(d.eintraege || []); })
            .catch(function (e) { melde('em-log-status', e.message, 'fehler'); });
    }

    function zeichneLog(eintraege) {
        var box = $('em-log');
        if (!box) return;
        melde('em-log-status', eintraege.length
            ? (eintraege.length + ' ' + T('mail.log_entries', 'Einträge'))
            : '');
        if (!eintraege.length) {
            box.innerHTML = '<div class="em-empty">'
                + T('mail.log_empty', 'Noch keine Läufe. Sobald eine Regel eine Nachricht '
                    + 'bearbeitet, steht hier, was sie getan hat.') + '</div>';
            return;
        }
        var h = '<div class="em-scroll">';
        eintraege.forEach(function (e) {
            h += '<div class="em-log-row' + (e.ok === false ? ' is-bad' : '') + '">'
                + '<div class="em-log-head">'
                + '<b>' + esc(e.regel || '?') + '</b>'
                + (e.testlauf ? '<span class="em-badge">' + T('mail.test', 'Test') + '</span>' : '')
                + '<span class="em-log-time">' + esc(zeit(e.ts)) + '</span>'
                + '</div>';
            if (e.mail_betreff || e.mail_von) {
                h += '<div class="em-log-time">' + esc(e.mail_von || '?') + ' — '
                    + esc(e.mail_betreff || T('mail.log_nosubject', '(kein Betreff)')) + '</div>';
            }
            h += '<div class="em-log-res">' + esc(e.ergebnis || '') + '</div></div>';
        });
        box.innerHTML = h + '</div>';
    }

    /* ── Einklappbare Karten ───────────────────────────────────────────── */
    var KLAPP_KEY = 'jarvis_email_zu';   // Liste der ZUGEKLAPPTEN Karten

    function klappZustand() {
        try {
            var v = JSON.parse(localStorage.getItem(KLAPP_KEY) || '[]');
            return Array.isArray(v) ? v : [];
        } catch (e) { return []; }
    }
    function klappMerken(liste) {
        try { localStorage.setItem(KLAPP_KEY, JSON.stringify(liste)); } catch (e) { }
    }
    function klappInit() {
        // Gespeichert werden die ZUGEKLAPPTEN – so ist die Vorgabe fuer einen
        // neuen Benutzer "alles offen" (verhaltensgleich zu vorher), und eine
        // spaeter ergaenzte Karte ist automatisch offen statt still versteckt.
        var zu = klappZustand();
        document.querySelectorAll('.em-card[data-klapp]').forEach(function (karte) {
            var id = karte.getAttribute('data-klapp');
            var kopf = karte.querySelector('.em-card-head');
            if (!kopf) return;
            setzeKlapp(karte, zu.indexOf(id) >= 0);
            kopf.addEventListener('click', function (ev) {
                // OHNE DIESE AUSNAHME klappt jeder Knopf in der Kopfzeile die
                // Karte zu. Heute steht dort nichts ausser dem Titel – wer
                // spaeter einen Knopf ergaenzt (z.B. "Aktualisieren"), waere
                // sonst ratlos. Gleiche Regel wie in lm.js::klappInit.
                if (ev.target.closest('button, input, label, a, select, textarea')) return;
                umschalten(karte);
            });
            // Mit der Tastatur bedienbar: das Element ist ein role="button",
            // also muessen Enter und Leertaste wirken.
            kopf.addEventListener('keydown', function (ev) {
                if (ev.key === 'Enter' || ev.key === ' ' || ev.key === 'Spacebar') {
                    ev.preventDefault();
                    umschalten(karte);
                }
            });
        });
    }
    function setzeKlapp(karte, zu) {
        karte.classList.toggle('is-zu', !!zu);
        var kopf = karte.querySelector('.em-card-head');
        if (kopf) kopf.setAttribute('aria-expanded', zu ? 'false' : 'true');
    }
    function umschalten(karte) {
        var id = karte.getAttribute('data-klapp');
        var zu = !karte.classList.contains('is-zu');
        setzeKlapp(karte, zu);
        var liste = klappZustand().filter(function (x) { return x !== id; });
        if (zu) liste.push(id);
        klappMerken(liste);
    }

    /* ── Bindung ───────────────────────────────────────────────────────── */
    /* Feld-Erklaerungen (ⓘ). EIN delegierter Listener am Dokument statt einer
       Bindung je Knopf: so wirkt jedes spaeter ergaenzte ⓘ automatisch, auch in
       Bereichen, die erst nachtraeglich gezeichnet werden. Der Knopf traegt
       `data-help` mit der Id des Erklaerkastens. */
    function infoInit() {
        if (document._emInfoBound) return;
        document._emInfoBound = true;
        document.addEventListener('click', function (e) {
            var knopf = e.target && e.target.closest && e.target.closest('.em-info');
            if (!knopf) return;
            e.preventDefault();
            var kasten = document.getElementById(knopf.getAttribute('data-help') || '');
            if (!kasten) return;
            var offen = kasten.classList.toggle('is-open');
            knopf.setAttribute('aria-expanded', offen ? 'true' : 'false');
        });
    }

    function binde() {
        var b;
        klappInit();
        infoInit();
        if ((b = $('em-save-acct'))) b.addEventListener('click', speichereKonto);
        if ((b = $('em-test-acct'))) b.addEventListener('click', testeKonto);
        if ((b = $('em-del-acct'))) b.addEventListener('click', loescheKonto);
        if ((b = $('em-log-reload'))) b.addEventListener('click', ladeLog);
        // Anleitung zum Outlook-Add-in auf-/zuklappen. Die Beschriftung folgt
        // dem Zustand – ein Umschalter mit unveraenderlichem Text sieht beim
        // Zuklappen wie ein wirkungsloser Klick aus (Lehre vom Audit-Log-Knopf).
        //
        // ACHTUNG, hier lag ein Fehler: `var b` wird in dieser Funktion
        // MEHRFACH zugewiesen. Eine Closure ueber `b` sieht beim Klick den
        // ZULETZT zugewiesenen Wert – der Handler beschriftete dadurch den
        // Abmelde-Knopf oben rechts mit "Anleitung ausblenden" (im DOM-Abzug
        // gefunden, im Markup unsichtbar). Die uebrigen Bindungen hier
        // uebergeben benannte Funktionen und benutzen `b` nicht; wer eine
        // Inline-Funktion ergaenzt, braucht eine EIGENE Variable.
        // ZWEI Knoepfe fuer EINE Box: je nach Bereitstellung ist der eine
        // sichtbar und der andere versteckt (Download-Zeile bzw. Pfad-Zeile).
        // Beide muessen umschalten UND beide ihre Beschriftung mitziehen -
        // sonst steht am versteckten Knopf beim Umschalten der falsche Text,
        // und der wird sichtbar, sobald die Administration den Pfad aendert.
        var hilfeKnoepfe = ['em-addin-help', 'em-addin-help2'].map($)
                                .filter(function (e) { return !!e; });
        hilfeKnoepfe.forEach(function (kn) {
            kn.addEventListener('click', function () {
                var box = $('em-addin-steps');
                if (!box) return;
                var zu = box.classList.toggle('hidden');
                hilfeKnoepfe.forEach(function (k2) {
                    k2.textContent = zu ? T('mail.addin_howto', 'Anleitung anzeigen')
                        : T('mail.addin_howto_hide', 'Anleitung ausblenden');
                    // Damit der Knopf nach einem Sprachwechsel den richtigen
                    // Text bekommt, merkt sich das Element seinen Zustand statt
                    // ihn aus der Beschriftung zurueckzulesen.
                    k2.dataset.i18n = zu ? 'mail.addin_howto' : 'mail.addin_howto_hide';
                });
            });
        });
        var pfadKopie = $('em-addin-copy');
        if (pfadKopie) pfadKopie.addEventListener('click', kopiereAddinPfad);
        var stilNeu = $('em-stil-neu');
        if (stilNeu) stilNeu.addEventListener('click', function () {
            oeffneStilFormular(null, null);
        });
        // Eigene Variable (Register: geteilte `var` in Closures).
        var antwortNeu = $('em-antwort-neu');
        if (antwortNeu) antwortNeu.addEventListener('click', function () {
            oeffneAntwortFormular(null, null);
        });
        // Eigene Variable, nicht `stilNeu` weiterverwenden: eine geteilte `var`
        // sieht beim Klick den zuletzt zugewiesenen Wert (Register).
        var sigNeu = $('em-sig-neu');
        if (sigNeu) sigNeu.addEventListener('click', function () {
            oeffneSigFormular(null, null);
        });
        // Eigene Variable (Register: geteilte `var` in Closures).
        var vorlNeu = $('em-vorl-neu');
        if (vorlNeu) vorlNeu.addEventListener('click', function () {
            oeffneVorlFormular(null, null);
        });
        // Die Liste setzt ihre Texte per T() zusammen - applyLang() erreicht
        // sie nicht. Neu zeichnen genuegt, die Daten sind sprachunabhaengig.
        window.addEventListener('jarvis-lang-changed', function () { zeichneVorlagen(); });
        var sigImp = $('em-sig-import');
        if (sigImp) sigImp.addEventListener('click', function () {
            uebernehmeSig(false);
        });
        if ((b = $('em-new-rule'))) b.addEventListener('click', function () {
            if (_editId === 'neu') { schliesseFormular(); return; }
            _editId = 'neu';
            oeffneFormular(null, null);
        });
        if ((b = $('em-portal-btn'))) b.addEventListener('click', function () {
            window.location.href = '/portal';
        });
        // Sprachwechsel: Bereichsnamen und -hinweise kommen UEBERSETZT vom
        // Server (sie stehen dort neben der Werkzeugliste, damit Text und
        // Wirkung nicht auseinanderlaufen) – applyLang() erreicht sie deshalb
        // nicht, ebenso wenig die per T() zusammengesetzten Zeilen der Liste.
        // Der Vergleich mit `_bereicheLang` verhindert einen zweiten Abruf beim
        // Seitenaufbau, wo applyLang() dasselbe Ereignis feuert (Muster aus
        // sap_portal.js).
        window.addEventListener('jarvis-lang-changed', function () {
            if (_bereicheLang === sprache()) return;
            var offen = formularStand();
            ladeStatus();
            ladeRegeln().then(function () { formularStandSetzen(offen); });
            ladeLog();
        });
        if ((b = $('em-logout-btn'))) b.addEventListener('click', function () {
            // Signal MUSS raus, bevor der Token verworfen wird (sonst ist die
            // Abmeldung nicht mehr authentifizierbar); keepalive, weil die Seite
            // unmittelbar danach wegnavigiert.
            var p = (window.JarvisSession ? window.JarvisSession.logout() : Promise.resolve());
            TOKEN_KEYS.forEach(function (k) { localStorage.removeItem(k); });
            p.catch(function () {}).then(function () { window.location.replace('/'); });
        });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();
