/* Bestaetigungsseite der App-Anmeldung (/idp-bestaetigen) – Befund Mythos 5.2, N5.

   Nach der IdP-Anmeldung aus AI-Maus oder Browser-Erweiterung steht hier,
   welcher Client sich als welches Konto anmelden will. Erst "Anmelden" laesst
   den Server den Einmal-Code ausstellen (POST /api/login/oidc/app-bestaetigen);
   die Antwort nennt die Rueckkehradresse des Clients, die Seite geht dorthin.
   Den Schluessel der offenen Bestaetigung kennt nur das Cookie dieses
   Browsers – die Seite selbst traegt nichts in der Adresse.

   Das Konto kommt per textContent auf die Seite, nie als Markup. */
(function () {
    'use strict';
    function el(id) { return document.getElementById(id); }
    function zeige(id) {
        ['ib-laedt', 'ib-frage', 'ib-weiter', 'ib-abgelaufen', 'ib-fehler'].forEach(function (x) {
            var e = el(x);
            if (e) e.classList.toggle('hidden', x !== id);
        });
    }
    function antwort(r) {
        return r.json().catch(function () { return {}; }).then(function (d) {
            return { status: r.status, daten: d || {} };
        });
    }
    function fehlerAnzeigen(a) {
        zeige(a && a.status === 401 ? 'ib-abgelaufen' : 'ib-fehler');
    }

    function entscheiden(ja) {
        // Gegen den Doppelklick: ein gesperrter Knopf loest kein click mehr aus.
        el('ib-ja').disabled = true;
        el('ib-nein').disabled = true;
        zeige('ib-weiter');
        fetch('/api/login/oidc/app-bestaetigen', {
            method: 'POST',
            credentials: 'same-origin',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ bestaetigt: ja === true })
        }).then(antwort).then(function (a) {
            var ziel = a.daten && a.daten.ziel;
            if (a.status === 200 && typeof ziel === 'string' && ziel) {
                location.replace(ziel);
            } else {
                fehlerAnzeigen(a);
            }
        }).catch(function () { fehlerAnzeigen(null); });
    }

    function start() {
        el('ib-ja').addEventListener('click', function () { entscheiden(true); });
        el('ib-nein').addEventListener('click', function () { entscheiden(false); });
        fetch('/api/login/oidc/app-bestaetigung', { credentials: 'same-origin' })
            .then(antwort).then(function (a) {
                var d = a.daten;
                if (a.status !== 200 || !d.success) { fehlerAnzeigen(a); return; }
                var c = el(d.art === 'browser' ? 'ib-client-browser'
                           : d.art === 'ai-maus' ? 'ib-client-ai-maus' : '');
                if (!c) { fehlerAnzeigen(null); return; }
                c.classList.remove('hidden');
                el('ib-konto').textContent = String(d.konto || '');
                zeige('ib-frage');
            }).catch(function () { fehlerAnzeigen(null); });
    }
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', start);
    } else {
        start();
    }
})();
