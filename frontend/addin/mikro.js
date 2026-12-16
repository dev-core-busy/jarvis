/* ═══════════════════════════════════════════════════════════════════════
   Outlook-Add-in – Spracheingabe an Freitextfeldern (2026-12-16)
   ───────────────────────────────────────────────────────────────────────
   EIN Baustein fuer alle Felder mit Mikrofon (Stichworte beim Verfassen,
   Hinweis bei „Antwort vorschlagen“, Frage im Reiter Suche), damit sich
   alle gleich verhalten:
   * stt.js nimmt auf, erkannt wird auf dem EIGENEN Server (/api/stt,
     Whisper lokal) – die Aufnahme verlaesst die Installation nicht.
   * Der erkannte Text wird an den Feldinhalt ANGEHAENGT und loest NICHTS
     aus (kein Entwurf, keine Suche, kein Vorschlag).
   * Ende nach 800 ms Stille (SPRECHPAUSE_MS) oder per zweitem Klick.
   * Das Symbol schlaegt nur aus, wenn das Mikrofon wirklich Pegel liefert
     (onPegel, Klasse is-pegel + CSS-Variable --pegel) – rote Umrandung
     allein heisst „Aufnahme laeuft, aber es kommt nichts an“.
   * Der Knopf erscheint nur, wenn das Fenster aufnehmen KANN
     (JarvisSTT.verfuegbar); ob Outlook das Mikrofon freigibt, zeigt erst
     der erste Klick – dann mit einer Meldung, die Outlook nennt.
   * Zustand je Feld in `_zustand`: die Reiter werden bei Statuslauf und
     Sprachwechsel neu gezeichnet, knopf() liest ihn dann wieder.

   API:  JarvisAddinMikro.init(api)
         JarvisAddinMikro.knopf(feldId, titelSchluessel, titelText) -> HTML ('' ohne Aufnahme)
         JarvisAddinMikro.binden(feldId, statusId, titelSchluessel, titelText)
   Der Knopf traegt die Kennung `<feldId>-mic`.
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
    'use strict';

    var A = null;
    var _laeufe = {};     // feldId -> laufende Aufnahme ({ stoppen, abbrechen })
    var _zustand = {};    // feldId -> '' | 'aufnahme' | 'erkennen'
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

    // Anhaengen statt ersetzen: man diktiert in Stuecken und korrigiert
    // zwischendurch von Hand. `input` feuern – die Module spiegeln daran.
    function anhaengen(feldId, text) {
        text = String(text || '').trim();
        var feld = $(feldId);
        if (!text || !feld) return;
        var vorher = String(feld.value || '').replace(/\s+$/, '');
        feld.value = vorher ? vorher + (/[.,;:!?]$/.test(vorher) ? ' ' : ', ') + text : text;
        feld.dispatchEvent(new Event('input'));
    }

    function sprechen(feldId, statusId, k, f) {
        // Zweiter Klick beendet die Aufnahme sofort (wie im Chat).
        if (_laeufe[feldId]) { _laeufe[feldId].stoppen(); return; }
        if (!moeglich() || !A || !A.token) return;
        var lang = window._lang === 'de' || window._lang === 'en' ? window._lang : '';
        var melde = function (text, art) { if ($(statusId)) A.melde(statusId, text, art); };
        zeigen(feldId, 'aufnahme', k, f);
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
            onText: function (text) { anhaengen(feldId, text); melde('', ''); },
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

    function binden(feldId, statusId, k, f) {
        var b = $(feldId + '-mic');
        if (b) b.addEventListener('click', function () { sprechen(feldId, statusId, k, f); });
    }

    window.JarvisAddinMikro = {
        init: function (api) { A = api; },
        moeglich: moeglich,
        knopf: knopf,
        binden: binden
    };
})();
