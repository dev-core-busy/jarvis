/* Anmeldung ueber das Firmenkonto (IdP) in den Office-Add-ins (Outlook, Excel).

   EINE Quelle fuer beide Aufgabenfenster: zwei Kopien desselben Ablaufs liefen
   beim naechsten Feinschliff auseinander (Register: Kopien laufen auseinander).

   ABLAUF (Vertrag mit backend/main.py, App-Anmeldung ueber den IdP):
     1. GET /api/login/oidc/status -> {aktiv, ad_modus}. Nur bei aktiv UND
        vorhandener Dialog-API (office.js, Office.context.ui.displayDialogAsync)
        und WebCrypto erscheint der Knopf; sonst bleibt die Maske exakt wie
        bisher (Kennwortanmeldung offen, kein Knopf).
     2. Klick: verifier (32 Zufallsbytes, base64url), challenge = SHA-256 davon,
        zustand (16 Zufallsbytes). Der Office-Dialog oeffnet
        /api/login/oidc/start?app=<app>&challenge=..&zustand=.. auf DIESEM
        Ursprung; der Server leitet zum IdP und am Ende auf
        /addin/idp-fertig.html, die das Ergebnis per messageParent meldet.
     3. Nachricht {code, zustand} bzw. {fehler, zustand}. Ein fremder zustand
        wird VERWORFEN – er gehoert nicht zu der Anmeldung, die dieses Fenster
        begonnen hat.
     4. POST /api/login/oidc/app-einloesen {code, verifier} -> Token. Der
        verifier verlaesst das Fenster erst hier: ein abgefangener Code allein
        ist wertlos (PKCE).

   KENNWORTANMELDUNG ALS NOTWEG: bei ad_modus "fallback" eingeklappt (Link
   darunter klappt auf) und von selbst offen, sobald die IdP-Anmeldung
   scheitert; bei "zusaetzlich" immer sichtbar. Dieselbe Regel wie im Portal
   (idp_anmeldung.js).

   AUTOSTART (nur mit opts.auto, Outlook seit 2026-12-01): scheitert die
   kennwortlose Exchange-Anmeldung, oeffnet das Fenster den Dialog SELBST,
   statt auf den Klick zu warten. Hat der Benutzer beim IdP schon eine Sitzung
   (oder meldet der IdP ihn ueber Windows an), schliesst sich der Dialog ohne
   Eingabe; sonst steht dort die Anmeldemaske des Firmenkontos. Grenzen:
     - hoechstens EINMAL je Fensterlauf, nie nach einer Abmeldung im Fenster
       (autoAus) – sonst meldete die Abmeldung sofort wieder an;
     - hat der Benutzer den automatisch geoeffneten Dialog selbst geschlossen
       oder abgelehnt, oder lehnt der Server dauerhaft ab (DAUERHAFT), merkt
       sich das Fenster das (localStorage) und wartet ab dann wieder auf den
       Klick. Eine erfolgreiche Firmenkonto-Anmeldung hebt das auf;
     - ohne Klick blockiert der Browser in Outlook im Web/neuem Outlook das
       Fenster. Dort fragt Office deshalb selbst nach (promptBeforeOpen),
       im klassischen Outlook (PC/Mac) oeffnet es sich direkt.

   opts.zusatz (optional): liefert weitere Felder fuer app-einloesen – Outlook
   schickt dort sein Exchange-Token mit, damit der Server das Postfach mit dem
   Konto verknuepft (ab dann kennwortlos, ganz ohne Dialog).

   Kein window.confirm/alert: in Office-Aufgabenfenstern (WebView2) unterdrueckt.
*/
(function () {
    'use strict';

    // Benutzer hat das Dialogfenster geschlossen (Office-Fehlercode).
    var DIALOG_GESCHLOSSEN = 12006;
    // Benutzer hat die Rueckfrage "Fenster anzeigen?" von Office abgelehnt.
    var DIALOG_ABGELEHNT = 12009;
    // Fehlerkennungen des Servers, bei denen ein erneuter AUTOMATISCHER Versuch
    // beim naechsten Oeffnen nur wieder scheitern wuerde.
    var DAUERHAFT = ['abgebrochen', 'zwei_faktor', 'keine_freigabe', 'gesperrt',
                     'lokal', 'bindung', 'lizenz', 'name'];

    function b64url(bytes) {
        var s = '';
        for (var i = 0; i < bytes.length; i++) s += String.fromCharCode(bytes[i]);
        return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
    }
    function zufall(n) {
        var a = new Uint8Array(n);
        window.crypto.getRandomValues(a);
        return b64url(a);
    }
    function challengeAus(verifier) {
        var roh = new TextEncoder().encode(verifier);
        return window.crypto.subtle.digest('SHA-256', roh).then(function (h) {
            return b64url(new Uint8Array(h));
        });
    }
    function kryptoDa() {
        try {
            return !!(window.crypto && window.crypto.getRandomValues && window.crypto.subtle &&
                typeof window.crypto.subtle.digest === 'function' &&
                typeof TextEncoder === 'function');
        } catch (e) { return false; }
    }
    // Klassisches Outlook/Excel (PC, Mac): der Dialog oeffnet sich auch ohne
    // Klick. Alles andere laeuft im Browser und braucht die Rueckfrage.
    function desktop() {
        try {
            var pf = String((window.Office && Office.context && Office.context.platform) || '');
            return pf === 'PC' || pf === 'Mac';
        } catch (e) { return false; }
    }
    function dialogDa() {
        try {
            return !!(window.Office && Office.context && Office.context.ui &&
                typeof Office.context.ui.displayDialogAsync === 'function');
        } catch (e) { return false; }
    }

    /* opts: {app, praefix, T, tokenSetzen, weiter}
       Erwartetes Markup (praefix "ad" bzw. "xl"):
         #<p>-idp            Block mit Knopf (Vorgabe hidden)
         #<p>-idp-btn        der Knopf
         #<p>-idp-status     Statuszeile unter dem Knopf
         #<p>-idp-kennwort   Link "Mit Benutzername und Kennwort anmelden"
         #<p>-kennwort       Kennwortmaske (Felder + Anmelden-Knopf) */
    function einrichten(opts) {
        var p = opts.praefix;
        var T = opts.T;
        var _status = null;      // Promise der Statusabfrage (einmal je Fenster)
        var _lage = null;        // {aktiv, ad_modus} nach der Abfrage
        var _laeuft = false;
        var _offen = false;      // Kennwortmaske ausdruecklich aufgeklappt
        var _autoVersucht = false; // Autostart in diesem Fensterlauf schon gelaufen
        var _autoGesperrt = false; // nach Abmeldung im Fenster: nur noch per Klick
        var _laufAuto = false;   // der laufende Dialog wurde automatisch geoeffnet
        var AUTO_AUS = 'jarvis_idp_auto_aus_' + String(opts.app || '');

        function $(id) { return document.getElementById(id); }

        function melde(text, art, kreis) {
            var e = $(p + '-idp-status');
            if (!e) return;
            e.textContent = '';
            if (kreis) {
                var k = document.createElement('span');
                k.className = 'jv-pkg-spin';
                k.setAttribute('aria-hidden', 'true');
                e.appendChild(k);
                e.appendChild(document.createTextNode(' '));
            }
            e.appendChild(document.createTextNode(text || ''));
            e.style.color = art === 'fehler' ? 'var(--danger)' : 'var(--text-muted)';
        }

        function verfuegbar() {
            return !!(_lage && _lage.aktiv && dialogDa() && kryptoDa());
        }

        // Sichtbarkeit von Knopf, Link und Kennwortmaske – EINE Stelle.
        function anwenden() {
            var block = $(p + '-idp'), link = $(p + '-idp-kennwort'),
                maske = $(p + '-kennwort');
            var an = verfuegbar();
            if (block) block.classList.toggle('hidden', !an);
            var zu = an && _lage.ad_modus !== 'zusaetzlich' && !_offen;
            if (maske) maske.classList.toggle('hidden', zu);
            if (link) link.classList.toggle('hidden', !zu);
        }

        function autoMerkerGesetzt() {
            try { return window.localStorage.getItem(AUTO_AUS) === '1'; } catch (e) { return false; }
        }
        function autoMerker(an) {
            try {
                if (an) window.localStorage.setItem(AUTO_AUS, '1');
                else window.localStorage.removeItem(AUTO_AUS);
            } catch (e) { }
        }
        function autoErlaubt() {
            return !!opts.auto && !_autoVersucht && !_autoGesperrt && !_laeuft &&
                !autoMerkerGesetzt() && verfuegbar();
        }

        function kennwortAufklappen() {
            _offen = true;
            anwenden();
            var u = $(p + '-user');
            if (u && !u.value) { try { u.focus(); } catch (e) { } }
        }

        function statusHolen() {
            if (!_status) {
                _status = fetch('/api/login/oidc/status')
                    .then(function (r) { return r.ok ? r.json() : {}; })
                    .catch(function () { return {}; })
                    .then(function (d) {
                        _lage = { aktiv: !!(d && d.aktiv === true),
                                  ad_modus: (d && d.ad_modus) || 'fallback' };
                        return _lage;
                    });
            }
            return _status;
        }

        // Aufruf aus zeigeLogin(): Status (einmal) holen und anwenden –
        // mit opts.auto danach einmal selbst starten (siehe Kopf).
        function anzeigen() {
            anwenden();
            return statusHolen().then(function () {
                anwenden();
                if (autoErlaubt()) {
                    _autoVersucht = true;
                    starten(true);
                }
            });
        }

        function fertig() {
            _laeuft = false;
            _laufAuto = false;
            var b = $(p + '-idp-btn');
            if (b) b.disabled = false;
        }

        function scheitern(text) {
            fertig();
            melde(text, 'fehler');
            kennwortAufklappen();
        }

        function fehlerText(kennung) {
            var allg = T('login.idp_err.allgemein', 'Die Anmeldung über das Firmenkonto ist fehlgeschlagen.');
            if (!kennung || !/^[a-z_]{1,40}$/.test(String(kennung))) return allg;
            return T('login.idp_err.' + kennung, allg);
        }

        function einloesen(code, verifier) {
            var rumpf = {};
            try {
                var z = typeof opts.zusatz === 'function' ? opts.zusatz() : null;
                if (z && typeof z === 'object') {
                    Object.keys(z).forEach(function (k) { rumpf[k] = z[k]; });
                }
            } catch (e) { }
            // code und verifier ZULETZT: ein Zusatzfeld darf sie nie ersetzen.
            rumpf.code = code;
            rumpf.verifier = verifier;
            return fetch('/api/login/oidc/app-einloesen', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(rumpf)
            }).then(function (r) {
                return r.json().catch(function () { return {}; })
                    .then(function (d) { return { ok: r.ok, d: d || {} }; });
            }).then(function (a) {
                if (!a.ok || !a.d.success || !a.d.token) {
                    scheitern(a.d.error || (a.d.abgelaufen ? fehlerText('abgelaufen')
                        : fehlerText('')));
                    return;
                }
                opts.tokenSetzen(a.d.token);
                autoMerker(false);
                fertig();
                melde('');
                opts.weiter();
            }).catch(function () {
                scheitern(T('login.server_error', 'Server nicht erreichbar'));
            });
        }

        // auto === true nur aus anzeigen(); der Klick liefert ein Event-Objekt.
        function starten(auto) {
            if (_laeuft || !verfuegbar()) return;
            _laeuft = true;
            _laufAuto = auto === true;
            var b = $(p + '-idp-btn');
            if (b) b.disabled = true;
            melde(T('login.idp_laeuft', 'Anmeldung über das Firmenkonto läuft …'), '', true);
            var verifier, zustand;
            try {
                verifier = zufall(32);
                zustand = zufall(16);
            } catch (e) {
                scheitern(fehlerText(''));
                return;
            }
            challengeAus(verifier).then(function (challenge) {
                var url = location.origin + '/api/login/oidc/start?app=' +
                    encodeURIComponent(opts.app) + '&challenge=' + encodeURIComponent(challenge) +
                    '&zustand=' + encodeURIComponent(zustand);
                // Nach einem Klick oeffnet der Dialog direkt. Ohne Klick (Autostart)
                // blockiert der Browser ein Fenster – ausser im klassischen
                // Outlook/Excel fragt Office deshalb selbst nach.
                var frage = _laufAuto && !desktop();
                Office.context.ui.displayDialogAsync(url,
                    { height: 60, width: 30, promptBeforeOpen: frage },
                    function (res) {
                        // Rueckfrage abgelehnt: kein Fehler, nur nicht automatisch.
                        if (_laufAuto && res && res.error && res.error.code === DIALOG_ABGELEHNT) {
                            autoMerker(true);
                            fertig();
                            melde('');
                            return;
                        }
                        if (!res || String(res.status).toLowerCase() !== 'succeeded' || !res.value) {
                            scheitern(T('login.idp_err.dialog',
                                'Das Anmeldefenster ließ sich nicht öffnen. Bitte mit Kennwort anmelden.'));
                            return;
                        }
                        var dialog = res.value;
                        var erledigt = false;
                        function zu() {
                            erledigt = true;
                            try { dialog.close(); } catch (e) { }
                        }
                        dialog.addEventHandler(Office.EventType.DialogMessageReceived, function (arg) {
                            if (erledigt) return;
                            var m = null;
                            try { m = JSON.parse(arg && arg.message); } catch (e) { m = null; }
                            zu();
                            // Fremder oder fehlender zustand: diese Antwort gehoert
                            // nicht zu der Anmeldung, die hier begonnen wurde.
                            if (!m || typeof m !== 'object' || m.zustand !== zustand) {
                                scheitern(T('login.idp_err.zustand',
                                    'Die Rückmeldung des Anmeldefensters gehört nicht zu dieser Anmeldung. Bitte erneut versuchen.'));
                                return;
                            }
                            if (m.fehler || !m.code) {
                                if (_laufAuto && DAUERHAFT.indexOf(String(m.fehler)) !== -1) {
                                    autoMerker(true);
                                }
                                scheitern(fehlerText(m.fehler));
                                return;
                            }
                            einloesen(String(m.code), verifier);
                        });
                        dialog.addEventHandler(Office.EventType.DialogEventReceived, function (arg) {
                            if (erledigt) return;
                            erledigt = true;
                            if (arg && arg.error === DIALOG_GESCHLOSSEN) {
                                // Selbst geschlossen: kein Fehler, nur zurueck.
                                // War der Dialog automatisch offen, will der
                                // Benutzer ihn offenbar nicht – ab jetzt per Klick.
                                if (_laufAuto) autoMerker(true);
                                fertig();
                                melde('');
                                return;
                            }
                            scheitern(T('login.idp_err.dialog',
                                'Das Anmeldefenster ließ sich nicht öffnen. Bitte mit Kennwort anmelden.'));
                        });
                    });
            }).catch(function () {
                scheitern(fehlerText(''));
            });
        }

        var b = $(p + '-idp-btn');
        if (b) b.addEventListener('click', starten);
        var l = $(p + '-idp-kennwort');
        if (l) l.addEventListener('click', function (ev) {
            if (ev && ev.preventDefault) ev.preventDefault();
            kennwortAufklappen();
        });

        // Nach einer Abmeldung im Fenster: kein Autostart mehr in diesem Lauf.
        function autoAus() { _autoGesperrt = true; }

        return { anzeigen: anzeigen, starten: starten, verfuegbar: verfuegbar,
                 autoAus: autoAus };
    }

    window.OfficeIdp = { einrichten: einrichten };
})();
