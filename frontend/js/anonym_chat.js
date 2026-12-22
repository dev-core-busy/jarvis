/*
 * Anonymisierer im Chat (backend/anonymisierer.py, Skill "anonymisierer").
 *
 * 1. Schalter "Anonymisieren" in der Kontextzeile ueber der Eingabe – gebaut wie
 *    "RDP erlauben" (toggle-switch). Stellung je Chat: eine Wahl des Benutzers
 *    gilt fuer DIESEN Chat, sonst die Vorgabe des Administrators (eigene Vorgabe
 *    fuer sensible Chats, ab Werk aus).
 *    Schreibt der Administrator die Anonymisierung vor, ist der Schalter an und
 *    GESPERRT – auch fuer Administratoren (Festlegung 2026-12-03). Das Backend
 *    erzwingt die Pflicht selbst; der Schalter zeigt sie nur.
 * 2. Bericht nach der Antwort ("anonym_bericht"): wieder eingesetzte Werte
 *    werden in der Antwortblase dezent markiert (Tooltip = Datenart), darunter
 *    steht, wie viele Angaben vor dem KI-Modell verborgen waren – und welche
 *    Erkennungsstufe ausgefallen ist (ehrlich statt still).
 *
 * Inhalte gehen nur per textContent/createTextNode ins DOM.
 */
(function () {
    'use strict';

    // window.t kennt nur den Schluessel; fehlt er, kommt der Schluessel zurueck.
    function T(k, d) {
        var v = (typeof window.t === 'function') ? window.t(k) : '';
        return (v && v !== k) ? v : d;
    }

    var _zustand = null;          // {aktiv, pflicht, vorgabe_chat, vorgabe_sensibel}
    var _wahl = new Map();        // Chat-Kennung -> true/false (Wahl des Benutzers)
    var _umg = null;              // {token(), aktiveSid(), sensibel(sid)}

    // Die Tabelle der Datenarten steht EINMAL in anonym_rueckfrage.js.
    function artText(art) {
        return window.JarvisAnonymText ? window.JarvisAnonymText.artText(art) : String(art || '');
    }

    function _sid() { return _umg ? _umg.aktiveSid() : null; }
    function _sens(sid) { return !!(_umg && _umg.sensibel(sid)); }

    /** Wirksame Stellung fuer den aktiven Chat; null = Skill aus (nichts senden). */
    function wert() {
        if (!_zustand || !_zustand.aktiv) return null;
        if (_zustand.pflicht) return true;
        var sid = _sid();
        if (sid && _wahl.has(sid)) return _wahl.get(sid);
        return _sens(sid) ? !!_zustand.vorgabe_sensibel : !!_zustand.vorgabe_chat;
    }

    function zeigen() {
        var box = document.getElementById('anon-schalter');
        var cb = document.getElementById('anon-an');
        if (!box || !cb) return;
        if (!_zustand || !_zustand.aktiv) { box.hidden = true; return; }
        box.hidden = false;
        cb.checked = !!wert();
        cb.disabled = !!_zustand.pflicht;
        box.title = _zustand.pflicht
            ? T('anon.schalter_pflicht', 'Vom Administrator vorgeschrieben: Namen, Kontaktdaten, Kennnummern und Geheimnisse werden vor dem KI-Modell verborgen.')
            : (cb.checked
                ? T('anon.schalter_an', 'Anonymisierung an: Namen, Kontaktdaten, Kennnummern und Geheimnisse werden vor dem KI-Modell verborgen und in der Antwort wieder eingesetzt.')
                : (_zustand.extern_immer
                    ? T('anon.schalter_aus_extern', 'Anonymisierung aus: Interne KI-Modelle, E-Mails und Dateien enthalten die Angaben im Klartext. Externe KI-Modelle bekommen weiter nur Platzhalter.')
                    : T('anon.schalter_aus', 'Anonymisierung aus: KI-Modelle, E-Mails und Dateien enthalten die Angaben im Klartext.')));
    }

    async function laden() {
        if (!_umg) return;
        try {
            var r = await fetch('/api/anonymisierer/zustand',
                { headers: { 'Authorization': 'Bearer ' + _umg.token() } });
            _zustand = r.ok ? await r.json() : null;
        } catch (e) { _zustand = null; }
        zeigen();
    }

    function init(umgebung) {
        _umg = umgebung;
        var cb = document.getElementById('anon-an');
        if (cb && !cb._wired) {
            cb._wired = true;
            // Nur auf `change` hoeren – das <label> schaltet selbst um.
            cb.addEventListener('change', function () {
                if (_zustand && _zustand.pflicht) { zeigen(); return; }
                var sid = _sid();
                if (sid) _wahl.set(sid, cb.checked);
                else _zustand.vorgabe_chat = cb.checked;
                zeigen();
            });
        }
        return laden();
    }

    function _markierenIn(wurzel, werte) {
        // Laengste zuerst: "Anna Schulz" vor "Schulz".
        var liste = werte.filter(function (w) { return w && w.wert && w.wert.length >= 2; })
            .sort(function (a, b) { return b.wert.length - a.wert.length; });
        if (!liste.length) return 0;
        var n = 0;
        var walker = document.createTreeWalker(wurzel, NodeFilter.SHOW_TEXT, null);
        var knoten = [];
        while (walker.nextNode()) knoten.push(walker.currentNode);
        knoten.forEach(function (tn) {
            if (tn.parentNode && tn.parentNode.closest && tn.parentNode.closest('.anon-wert, code, pre')) return;
            var text = tn.nodeValue;
            var treffer = [];
            liste.forEach(function (w) {
                var pos = text.indexOf(w.wert);
                while (pos >= 0) {
                    var ende = pos + w.wert.length;
                    var frei = !treffer.some(function (t) { return pos < t.ende && t.start < ende; });
                    if (frei) treffer.push({ start: pos, ende: ende, art: w.art, wert: w.wert });
                    pos = text.indexOf(w.wert, ende);
                }
            });
            if (!treffer.length) return;
            treffer.sort(function (a, b) { return a.start - b.start; });
            var frag = document.createDocumentFragment();
            var p = 0;
            treffer.forEach(function (t) {
                if (t.start > p) frag.appendChild(document.createTextNode(text.slice(p, t.start)));
                var sp = document.createElement('span');
                sp.className = 'anon-wert';
                sp.textContent = t.wert;
                sp.title = T('anon.wert_titel', 'Vor dem KI-Modell verborgen: {art}').replace('{art}', artText(t.art));
                frag.appendChild(sp);
                p = t.ende;
                n++;
            });
            if (p < text.length) frag.appendChild(document.createTextNode(text.slice(p)));
            tn.parentNode.replaceChild(frag, tn);
        });
        return n;
    }

    var LUECKEN = {
        anhang: ['anon.luecke_anhang', 'Ein Anhang wurde nicht an das KI-Modell übermittelt, weil er sich nicht anonymisieren lässt.'],
        namen: ['anon.luecke_namen', 'Namenserkennung nicht verfügbar – nur Regeln und Anreden wurden geprüft.'],
        gliner: ['anon.luecke_gliner', 'Verstärkte Namenserkennung nicht verfügbar.'],
        llm: ['anon.luecke_llm', 'Nachprüfung durch das interne KI-Modell fehlgeschlagen.'],
        llm_kein_internes: ['anon.luecke_llm_intern', 'Kein internes KI-Modell für die Nachprüfung eingerichtet.'],
        llm_antwort: ['anon.luecke_llm', 'Nachprüfung durch das interne KI-Modell fehlgeschlagen.']
    };

    /** Antwortblase markieren und Fusszeile setzen. ``spalte`` = .msg-col. */
    function markieren(blase, spalte, bericht) {
        if (!bericht || !bericht.an) return;
        if (blase) _markierenIn(blase, bericht.werte || []);
        var ziel = spalte || (blase && blase.parentElement);
        if (!ziel) return;
        var alt = ziel.querySelector(':scope > .anon-fuss');
        if (alt) alt.remove();
        var n = Number(bericht.verborgen || 0);
        // Schalter aus, nur fuer das externe Modell maskiert, nichts gefunden: keine Fusszeile.
        if (bericht.nur_extern && !n && !(bericht.luecken || []).length) return;
        var fuss = document.createElement('div');
        fuss.className = 'anon-fuss';
        var ico = document.createElement('span');
        ico.className = 'anon-fuss-ico';
        ico.setAttribute('aria-hidden', 'true');
        if (window.JarvisIcons && window.JarvisIcons.lock) ico.innerHTML = window.JarvisIcons.lock();
        fuss.appendChild(ico);
        var txt = document.createElement('span');
        txt.textContent = n
            ? T('anon.fuss', '{n} Angaben vor dem KI-Modell verborgen').replace('{n}', String(n))
            : T('anon.fuss_keine', 'Anonymisierung an – keine Angaben erkannt');
        fuss.appendChild(txt);
        (bericht.luecken || []).forEach(function (l) {
            var e = LUECKEN[l];
            if (!e) return;
            var w = document.createElement('span');
            w.className = 'anon-fuss-luecke';
            w.textContent = T(e[0], e[1]);
            fuss.appendChild(w);
        });
        ziel.appendChild(fuss);
    }

    window.JarvisAnonym = { init: init, laden: laden, wert: wert, zeigen: zeigen,
                            markieren: markieren, artText: artText };
})();
