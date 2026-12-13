/*
 * Denktiefe im Chat (reasoning_effort) – Pulldown in der Kontextzeile neben
 * "Anonymisieren".
 *
 * Aufloesung fuer den aktiven Chat:
 *   1. Wahl im Pulldown DIESES Chats (gespeichert in meta.json der Sitzung,
 *      im sensiblen Chat nur im Speicher des Tabs)
 *   2. sonst die Vorgabe des Benutzers aus den Chat-Einstellungen (Zahnrad)
 *   3. sonst "Auto"
 * "Auto" ('' intern) heisst: das Feld `reasoning_effort` geht NICHT mit, und es
 * gelten KI-Profil, globale Einstellung und Anbieter (backend/agent.py
 * current_reasoning_effort). Der Server faellt bei fehlendem Feld bewusst NICHT
 * auf die Vorgaben dieses Moduls zurueck – sonst waere "Auto" nicht waehlbar,
 * sobald die Benutzervorgabe eine Stufe nennt.
 *
 * UNGESPEICHERTE WAHL (Vorfall ECHT 2026-12-13): eine Wahl gilt erst als
 * gespeichert, wenn der Server sie bestaetigt hat. Bis dahin steht sie in
 * `_offen` und ist NICHT durch den Stand des Servers ueberschreibbar – sonst
 * setzt der naechste Chatwechsel sie still auf die Vorgabe zurueck (so
 * geschehen: Seite mit neuem Stand, aber noch altes Backend waehrend des
 * Updates; das PUT lief ins 404, gemeldet nur in der Konsole). Gespeichert wird
 * je Chat der Reihe nach (keine zwei PUTs gleichzeitig, der letzte Wunsch
 * gewinnt), nachgespeichert bei jeder Rueckkehr in den Chat. Solange etwas
 * offen ist, sagt es die Zeile selbst („nicht gespeichert“) – ein Hinweis, der
 * von selbst verschwindet, waere fuer einen Fehler keine Meldung.
 *
 * Inhalte gehen nur per textContent ins DOM.
 */
(function () {
    'use strict';

    // Dieselben Stufen wie backend/chat_sessions.DENKTIEFE_STUFEN, '' = Auto.
    var STUFEN = ['', 'off', 'low', 'medium', 'high', 'max'];
    var TEXTE = {
        '': ['dt.auto', 'Auto'],
        off: ['dt.off', 'Aus'],
        low: ['dt.low', 'Niedrig'],
        medium: ['dt.medium', 'Mittel'],
        high: ['dt.high', 'Hoch'],
        max: ['dt.max', 'Maximal']
    };

    function T(k, d) {
        var v = (typeof window.t === 'function') ? window.t(k) : '';
        return (v && v !== k) ? v : d;
    }

    var _vorgabe = '';            // Vorgabe des Benutzers
    var _chat = new Map();        // Chat-Kennung -> gewaehlte Stufe
    var _ohneSid = null;          // Wahl, bevor ein Chat aktiv ist
    var _offen = new Map();       // Chat-Kennung -> Wahl, die der Server noch nicht bestaetigt hat
    var _kette = new Map();       // Chat-Kennung -> laufende Speicherkette (Promise)
    var _umg = null;              // {token(), aktiveSid(), sensibel(sid), hinweis(text)?}

    function gueltig(w) { return STUFEN.indexOf(w) >= 0; }
    function stufenText(w) { var e = TEXTE[w] || TEXTE['']; return T(e[0], e[1]); }
    function _sid() { return _umg ? _umg.aktiveSid() : null; }
    function _sens(sid) { return !!(_umg && _umg.sensibel(sid)); }

    /** Wirksame Stufe fuer den aktiven Chat ('' = Auto). */
    function wert() {
        var sid = _sid();
        if (!sid) return _ohneSid !== null ? _ohneSid : _vorgabe;
        return _chat.has(sid) ? _chat.get(sid) : _vorgabe;
    }

    /** true, wenn die Stufe im aktiven Chat selbst gewaehlt ist. */
    function eigeneWahl() {
        var sid = _sid();
        return sid ? _chat.has(sid) : _ohneSid !== null;
    }

    /** Optionen in den Pulldown schreiben (Text in der aktuellen Sprache). */
    function optionenFuellen(sel) {
        if (!sel) return;
        var alt = sel.value;
        while (sel.firstChild) sel.removeChild(sel.firstChild);
        STUFEN.forEach(function (w) {
            var o = document.createElement('option');
            o.value = w;
            o.textContent = stufenText(w);
            sel.appendChild(o);
        });
        sel.value = gueltig(alt) ? alt : '';
    }

    function zeigen() {
        var sel = document.getElementById('dt-wahl');
        if (!sel) return;
        if (sel.options.length !== STUFEN.length) optionenFuellen(sel);
        var w = wert();
        sel.value = w;
        var vorlage = eigeneWahl()
            ? T('dt.titel_chat', 'Denktiefe dieses Chats: {stufe}. Höhere Stufen antworten gründlicher, aber langsamer und verbrauchen mehr. „Auto“ überlässt die Wahl dem KI-Profil.')
            : T('dt.titel_vorgabe', 'Denktiefe: {stufe} (Vorgabe aus den Chat-Einstellungen). Höhere Stufen antworten gründlicher, aber langsamer und verbrauchen mehr. „Auto“ überlässt die Wahl dem KI-Profil.');
        var titel = vorlage.replace('{stufe}', stufenText(w));
        var sid = _sid();
        var offen = !!(sid && _offen.has(sid));
        if (offen) titel += ' ' + T('dt.ungespeichert_titel', 'Noch nicht gespeichert – wird beim nächsten Wechsel in diesen Chat erneut versucht.');
        sel.title = titel;
        var box = document.getElementById('dt-wahl-box');
        if (box) {
            box.title = titel;
            box.classList.toggle('ist-ungespeichert', offen);
        }
        var hw = document.getElementById('dt-wahl-hinweis');
        if (hw) hw.hidden = !offen;
    }

    /** Stufe an einen Auftrag haengen – nur, wenn nicht Auto. */
    function auftrag(msg) {
        var w = wert();
        if (w) msg.reasoning_effort = w;
        return msg;
    }

    /** Stand einer frisch geladenen Sitzung uebernehmen (Antwort von GET
     *  /api/chat/sessions/<sid>; im sensiblen Chat ohne Serverdaten). */
    function sitzung(sid, sdata) {
        if (!sid) { zeigen(); return; }
        if (!_sens(sid)) {
            if (_offen.has(sid)) {
                // Unbestaetigte Wahl gewinnt gegen den Server – ausser er fuehrt
                // sie inzwischen (dann war nur die Antwort verloren gegangen).
                var mein = _offen.get(sid);
                _chat.set(sid, mein);
                if (sdata && sdata.denktiefe_set && (sdata.denktiefe || '') === mein) _offen.delete(sid);
                else if (sdata) _speichern(sid);
            } else if (sdata && sdata.denktiefe_set && gueltig(sdata.denktiefe || '')) {
                _chat.set(sid, sdata.denktiefe || '');
            } else if (sdata) {
                _chat.delete(sid);
            }
        }
        // Wahl von vor der ersten Sitzung: dem jetzt aktiven Chat zuschlagen.
        if (_ohneSid !== null && !_chat.has(sid)) {
            var w = _ohneSid;
            _ohneSid = null;
            _setzen(sid, w);
            return;
        }
        _ohneSid = null;
        zeigen();
    }

    function _setzen(sid, w) {
        if (!gueltig(w)) w = '';
        if (!sid) { _ohneSid = w; zeigen(); return; }
        _chat.set(sid, w);
        // Sensibel: nichts an den Server, die Wahl lebt nur im Tab.
        if (_sens(sid) || !_umg) { zeigen(); return; }
        _offen.set(sid, w);
        zeigen();
        _speichern(sid);
    }

    /** Offene Wahl eines Chats an den Server – je Chat der Reihe nach.
     *  Jedes Glied schickt den Wunsch, der bei SEINEM Start offen ist: zwei
     *  schnelle Wahlen koennen so nicht in vertauschter Reihenfolge ankommen.
     *  Rueckgabe: Promise, erfuellt mit true = nichts mehr offen. */
    function _speichern(sid) {
        var vorher = _kette.get(sid) || Promise.resolve();
        var glied = vorher.then(function () {
            if (!_offen.has(sid) || !_umg) return !_offen.has(sid);
            var w = _offen.get(sid);
            return fetch('/api/chat/sessions/' + encodeURIComponent(sid) + '/denktiefe', {
                method: 'PUT',
                headers: { 'Authorization': 'Bearer ' + _umg.token(), 'Content-Type': 'application/json' },
                body: JSON.stringify({ wert: w })
            }).then(function (r) {
                if (!r.ok) throw new Error('HTTP ' + r.status);
                return r.json();
            }).then(function (d) {
                if (!d || !d.ok) throw new Error((d && d.error) || 'keine Bestaetigung');
                // Nur abhaken, wenn inzwischen nichts Neueres gewaehlt wurde.
                if (_offen.get(sid) === w) _offen.delete(sid);
                if (_sid() === sid) zeigen();
                return !_offen.has(sid);
            }).catch(function (e) {
                console.warn('[Denktiefe] nicht gespeichert:', e);
                if (_sid() === sid) {
                    zeigen();
                    if (_umg && typeof _umg.hinweis === 'function') {
                        _umg.hinweis(T('dt.ungespeichert', 'Denktiefe nicht gespeichert – sie gilt vorerst nur in diesem Fenster und wird beim nächsten Wechsel in diesen Chat erneut gespeichert.'));
                    }
                }
                return false;
            });
        });
        _kette.set(sid, glied);
        glied.then(function () { if (_kette.get(sid) === glied) _kette.delete(sid); });
        return glied;
    }

    /** true, wenn die Wahl des Chats noch nicht vom Server bestaetigt ist. */
    function offen(sid) { return _offen.has(sid === undefined ? _sid() : sid); }

    /** Vorgabe des Benutzers setzen (nach dem Speichern der Chat-Einstellungen). */
    function vorgabeSetzen(w) {
        _vorgabe = gueltig(w) ? w : '';
        zeigen();
    }

    function vorgabe() { return _vorgabe; }

    async function laden() {
        if (!_umg) return;
        try {
            var r = await fetch('/api/chat/denktiefe',
                { headers: { 'Authorization': 'Bearer ' + _umg.token() } });
            var d = r.ok ? await r.json() : null;
            if (d && d.ok && gueltig(d.wert || '')) _vorgabe = d.wert || '';
        } catch (e) { /* ohne Vorgabe gilt Auto */ }
        zeigen();
    }

    function init(umgebung) {
        _umg = umgebung;
        var sel = document.getElementById('dt-wahl');
        if (sel && !sel._wired) {
            sel._wired = true;
            optionenFuellen(sel);
            sel.addEventListener('change', function () { _setzen(_sid(), sel.value); });
            try {
                window.addEventListener('jarvis-lang-changed', function () {
                    optionenFuellen(sel);
                    var c = document.getElementById('chs-dt');
                    if (c) optionenFuellen(c);
                    zeigen();
                });
            } catch (e) { /* aeltere Umgebung */ }
        }
        return laden();
    }

    window.JarvisDenktiefe = {
        init: init, laden: laden, wert: wert, zeigen: zeigen, auftrag: auftrag,
        sitzung: sitzung, vorgabe: vorgabe, vorgabeSetzen: vorgabeSetzen, offen: offen,
        optionenFuellen: optionenFuellen, gueltig: gueltig, STUFEN: STUFEN.slice()
    };
})();
