/* ═══════════════════════════════════════════════════════════════════════
   Outlook-Add-in – Spracheingabe an Freitextfeldern (2026-12-16)
   ───────────────────────────────────────────────────────────────────────
   EIN Baustein fuer alle Felder mit Mikrofon (Stichworte beim Verfassen,
   Hinweis bei „Antwort vorschlagen“, Frage im Reiter Suche), damit sich
   alle gleich verhalten:
   * stt.js nimmt auf, die Aufnahme geht an den EIGENEN Server (/api/stt).
     Erkannt wird dort mit dem eingebauten Whisper – oder, wenn in den
     Einstellungen ein Spracherkennungs-Dienst im Netzwerk eingerichtet ist,
     dort (backend/stt_fern.py; lokal nur noch als Ersatz). Dann verlaesst
     die Aufnahme den Server; bei Office-Diktat also nicht zwingend die
     Installation.
   * Der erkannte Text wird an den Feldinhalt ANGEHAENGT und loest NICHTS
     aus (kein Entwurf, keine Suche, kein Vorschlag).
   * Ende nach 800 ms Stille (SPRECHPAUSE_MS) oder per zweitem Klick.
   * Das Symbol schlaegt nur aus, wenn das Mikrofon wirklich Pegel liefert
     (onPegel, Klasse is-pegel + CSS-Variable --pegel) – rote Umrandung
     allein heisst „Aufnahme laeuft, aber es kommt nichts an“.
   * Der Knopf erscheint nur, wenn das Fenster aufnehmen KANN
     (JarvisSTT.verfuegbar); ob Outlook das Mikrofon freigibt, zeigt erst
     der erste Klick – dann mit einer Meldung, die Outlook nennt.
   * Kein Diktat geht verloren (2026-12-20): ist das Feld beim Eintreffen
     des Textes nicht mehr im DOM (Neuzeichnen, Feld wegen Vorschlag
     ausgeblendet), haengt der Text am SPIEGEL des Moduls an (dann steht er
     im Feld, sobald es wieder gezeichnet wird) und die Statuszeile sagt es;
     ohne Spiegel oder ohne Statuszeile erscheint ein Kasten mit dem Text
     (markierbar, Kopieren, verschwindet NICHT von selbst – kein alert, das
     WebView2 in Office unterdrueckt).
   * Ein Reiterwechsel bricht laufende Aufnahmen ab (`abbrechenAlle`, aus
     addin.js reiter()) – Mikrofon frei, Stream gestoppt.
   * Zustand je Feld in `_zustand`: die Reiter werden bei Statuslauf und
     Sprachwechsel neu gezeichnet, knopf() liest ihn dann wieder.

   API:  JarvisAddinMikro.init(api)
         JarvisAddinMikro.knopf(feldId, titelSchluessel, titelText) -> HTML ('' ohne Aufnahme)
         JarvisAddinMikro.binden(feldId, statusId, titelSchluessel, titelText, spiegel)
              spiegel (optional): { lesen() -> Text, schreiben(text) } – der
              Zustand des Moduls, aus dem das Feld beim Neuzeichnen gefuellt wird
         JarvisAddinMikro.abbrechenAlle()   bricht jede laufende Aufnahme ab
   Der Knopf traegt die Kennung `<feldId>-mic`.
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
    'use strict';

    var A = null;
    var _laeufe = {};     // feldId -> laufende Aufnahme ({ stoppen, abbrechen })
    var _zustand = {};    // feldId -> '' | 'aufnahme' | 'erkennen'
    var _statusVon = {};  // feldId -> Kennung der Statuszeile des laufenden Diktats
    var _spiegel = {};    // feldId -> { lesen, schreiben } (vom Modul in binden())
    var SPRECHPAUSE_MS = 800;   // Vorgabe des Betreibers 2026-12-16

    // Mikrofon wie im Chat (chat.html #btn-mic); Dekoration, die Bedeutung
    // traegt title/aria-label des Knopfes.
    var MIKRO = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" ' +
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' +
        '<path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/>' +
        '<path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="23"/>' +
        '<line x1="8" y1="23" x2="16" y2="23"/></svg>';
    var STT_MELDUNG = {
        kein_zugriff: ['addin.mic_no_access', 'Outlook gibt das Mikrofon nicht frei.'],
        kein_mikrofon: ['stt.no_mic', 'Kein Mikrofon gefunden.'],
        keine_sprache: ['stt.no_speech', 'Keine Sprache erkannt.'],
        nicht_unterstuetzt: ['common.stt_unsupported', 'Spracheingabe wird nicht unterstützt.'],
        server: ['stt.failed', 'Die Spracherkennung ist fehlgeschlagen.']
    };

    function T(k, f) { return A ? A.T(k, f) : f; }
    function $(id) { return document.getElementById(id); }
    function esc(s) {
        return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;')
            .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    function moeglich() {
        return !!(window.JarvisSTT && typeof window.JarvisSTT.verfuegbar === 'function' &&
                  window.JarvisSTT.verfuegbar());
    }
    function titel(z, k, f) { return z === 'aufnahme' ? T('addin.mic_stop', 'Aufnahme beenden') : T(k, f); }

    function knopf(feldId, k, f) {
        if (!moeglich()) return '';
        var z = _zustand[feldId] || '';
        var t = titel(z, k, f);
        return '<button type="button" class="ad-mic' + (z ? ' is-' + z : '') + '" id="' + esc(feldId) + '-mic"' +
            ' title="' + esc(t) + '" aria-label="' + esc(t) + '"' +
            ' aria-pressed="' + (z === 'aufnahme' ? 'true' : 'false') + '"' +
            (z === 'erkennen' ? ' disabled' : '') + '>' + MIKRO + '</button>';
    }

    // Zustand am Element UND in _zustand (ueberlebt das Neuzeichnen).
    function zeigen(feldId, z, k, f) {
        _zustand[feldId] = z;
        var b = $(feldId + '-mic');
        if (!b) return;
        b.classList.toggle('is-aufnahme', z === 'aufnahme');
        b.classList.toggle('is-erkennen', z === 'erkennen');
        if (z !== 'aufnahme') pegel(feldId, 0, false);
        b.disabled = z === 'erkennen';
        b.setAttribute('aria-pressed', z === 'aufnahme' ? 'true' : 'false');
        var t = titel(z, k, f);
        b.title = t;
        b.setAttribute('aria-label', t);
    }

    // Ausschlag des Symbols: nur ueber der Sprachschwelle, Staerke 0..1.
    function pegel(feldId, stufe, laut) {
        var b = $(feldId + '-mic');
        if (!b) return;
        b.classList.toggle('is-pegel', !!laut);
        b.style.setProperty('--pegel', laut ? String(Math.round(stufe * 100) / 100) : '0');
    }

    function verbinden(vorher, text) {
        vorher = String(vorher || '').replace(/\s+$/, '');
        return vorher ? vorher + (/[.,;:!?]$/.test(vorher) ? ' ' : ', ') + text : text;
    }

    // Anhaengen statt ersetzen: man diktiert in Stuecken und korrigiert
    // zwischendurch von Hand. `input` feuern – die Module spiegeln daran.
    // Rueckgabe: 'feld' | 'spiegel' | '' (Feld weg, kein Spiegel).
    function anhaengen(feldId, text) {
        var feld = $(feldId);
        if (feld) {
            feld.value = verbinden(feld.value, text);
            feld.dispatchEvent(new Event('input'));
            return 'feld';
        }
        var sp = _spiegel[feldId];
        if (sp) {
            try { sp.schreiben(verbinden(sp.lesen(), text)); return 'spiegel'; }
            catch (e) { /* faellt unten auf den Kasten */ }
        }
        return '';
    }

    /* Kasten fuer einen erkannten Text, den kein Feld mehr aufnimmt. Steht
       oben im Fensterinhalt, bleibt bis zum Schliessen; mehrere Diktate
       sammeln sich darin (je Zeile eines). Der Text bleibt textContent/value,
       nie Markup. */
    function restZeigen(text) {
        var box = $('ad-mic-rest');
        if (!box) {
            box = document.createElement('div');
            box.id = 'ad-mic-rest';
            box.className = 'ad-warn ad-sec';
            box.setAttribute('role', 'alert');
            var p = document.createElement('p');
            p.className = 'ad-mic-rest-text';
            p.style.margin = '0 0 6px';
            p.textContent = T('addin.mic_rest',
                'Das Feld für den erkannten Text ist nicht mehr zu sehen. Hier steht, was du gesagt hast – zum Markieren und Kopieren:');
            var ta = document.createElement('textarea');
            ta.className = 'ad-ausw';
            ta.id = 'ad-mic-rest-wert';
            ta.readOnly = true;
            ta.rows = 3;
            var zeile = document.createElement('div');
            zeile.className = 'ad-row';
            var kopieren = document.createElement('button');
            kopieren.type = 'button';
            kopieren.className = 'ad-btn';
            kopieren.id = 'ad-mic-rest-copy';
            kopieren.textContent = T('addin.eval_copy', 'Kopieren');
            var zu = document.createElement('button');
            zu.type = 'button';
            zu.className = 'ad-btn';
            zu.id = 'ad-mic-rest-zu';
            var zuText = T('addin.eval_close', 'Schließen');
            zu.title = zuText;
            zu.setAttribute('aria-label', zuText);
            zu.innerHTML = (window.JarvisIcons && window.JarvisIcons.close ? window.JarvisIcons.close() + ' ' : '') +
                esc(zuText);
            var st = document.createElement('span');
            st.className = 'ad-status';
            st.id = 'ad-mic-rest-status';
            zeile.appendChild(kopieren); zeile.appendChild(zu); zeile.appendChild(st);
            box.appendChild(p); box.appendChild(ta); box.appendChild(zeile);
            kopieren.addEventListener('click', function () {
                var ok = function () { if (A) A.melde('ad-mic-rest-status', T('addin.eval_copied', '✓ Kopiert.'), 'ok'); };
                var altweg = function () {
                    try {
                        ta.focus(); ta.select();
                        if (document.execCommand && document.execCommand('copy')) { ok(); return; }
                    } catch (e) { /* Hinweis unten */ }
                    if (A) A.melde('ad-mic-rest-status', T('addin.eval_copy_fail',
                        'Kopieren ist hier nicht möglich – markiere den Text und kopiere ihn von Hand.'), 'fehler');
                };
                if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(ta.value).then(ok, altweg);
                else altweg();
            });
            zu.addEventListener('click', function () { if (box.parentNode) box.parentNode.removeChild(box); });
            var ziel = document.querySelector('#ad-app .ad-body') || document.body;
            ziel.insertBefore(box, ziel.firstChild);
        }
        var wert = $('ad-mic-rest-wert');
        wert.value = wert.value ? wert.value + '\n' + text : text;
        try { window.scrollTo(0, 0); } catch (e) { /* jsdom/alte WebViews */ }
    }

    // Erkannter Text kommt an: ins Feld, sonst in den Spiegel (mit Hinweis in
    // der Statuszeile), sonst in den Kasten. Nie wortlos verwerfen.
    function textAnkunft(feldId, statusId, text) {
        text = String(text || '').trim();
        if (!text) return;
        var wo = anhaengen(feldId, text);
        var st = $(statusId);
        if (wo === 'feld') { if (st) A.melde(statusId, '', ''); return; }
        if (wo === 'spiegel' && st) {
            A.melde(statusId, T('addin.mic_saved',
                'Erkannter Text gespeichert: „{text}“ – er steht im Feld, sobald es wieder angezeigt wird.')
                .replace('{text}', text), 'ok');
            return;
        }
        restZeigen(text);
    }

    function sprechen(feldId, statusId, k, f) {
        // Zweiter Klick beendet die Aufnahme sofort (wie im Chat).
        if (_laeufe[feldId]) { _laeufe[feldId].stoppen(); return; }
        if (!moeglich() || !A || !A.token) return;
        var lang = window._lang === 'de' || window._lang === 'en' ? window._lang : '';
        var melde = function (text, art) { if ($(statusId)) A.melde(statusId, text, art); };
        zeigen(feldId, 'aufnahme', k, f);
        _statusVon[feldId] = statusId;
        _laeufe[feldId] = window.JarvisSTT.starten({
            token: A.token(),
            lang: lang,       // fr/nl: Whisper erkennt die Sprache selbst
            pauseMs: SPRECHPAUSE_MS,
            onStart: function () { melde(T('addin.mic_listening', 'Ich höre zu …'), ''); },
            onPegel: function (stufe, laut) { if (_zustand[feldId] === 'aufnahme') pegel(feldId, stufe, laut); },
            onVerarbeitung: function () {
                zeigen(feldId, 'erkennen', k, f);
                melde(T('stt.working', 'Sprache wird erkannt …'), 'laeuft');
            },
            onText: function (text) { textAnkunft(feldId, statusId, text); },
            onFehler: function (code) {
                var m = STT_MELDUNG[code] || STT_MELDUNG.server;
                melde(T(m[0], m[1]), code === 'keine_sprache' ? '' : 'fehler');
            },
            onEnde: function () {
                delete _laeufe[feldId];
                zeigen(feldId, '', k, f);
                var st = $(statusId);
                if (st && st.querySelector('.jv-pkg-spin')) melde('', '');
            }
        });
    }

    function binden(feldId, statusId, k, f, spiegel) {
        if (spiegel && typeof spiegel.lesen === 'function' && typeof spiegel.schreiben === 'function') {
            _spiegel[feldId] = spiegel;
        }
        var b = $(feldId + '-mic');
        if (b) b.addEventListener('click', function () { sprechen(feldId, statusId, k, f); });
    }

    window.JarvisAddinMikro = {
        init: function (api) { A = api; },
        moeglich: moeglich,
        knopf: knopf,
        binden: binden,
        // Reiterwechsel: jede laufende AUFNAHME abbrechen (Mikrofon frei,
        // Stream gestoppt), den Hinweis "Ich hoere zu" wegnehmen. onEnde raeumt _laeufe und
        // den Knopf selbst auf. Ein Lauf im Zustand 'erkennen' hat das
        // Mikrofon schon freigegeben – sein Text kommt noch an (textAnkunft).
        abbrechenAlle: function () {
            Object.keys(_laeufe).forEach(function (id) {
                if (_zustand[id] !== 'aufnahme') return;
                var l = _laeufe[id];
                try { if (l && typeof l.abbrechen === 'function') l.abbrechen(); } catch (e) { /* weiter mit den anderen */ }
                var sid = _statusVon[id];
                if (A && sid && $(sid)) A.melde(sid, '', '');
            });
        }
    };
})();
