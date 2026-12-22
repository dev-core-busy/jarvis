/* ============================================================
 * syspackages.js – installierte Pakete, ⓘ in der Titelleiste (shared)
 *
 * NUR FUER ADMINISTRATOREN, und die Frage entscheidet `/api/me` – nicht die
 * Seite. Genau dieselbe Lehre wie beim Einstellungs-Zahnrad (settings_btn.js):
 * drei Seiten hingen ihre Sichtbarkeit an den Abruf ihres BEREICHS, und der
 * scheitert fuer einen Administrator ohne Bereichs-Freigabe – der Knopf blieb
 * dann weg, obwohl `/api/me` `is_admin: true` liefert.
 *
 * ⚠ SICHTBARKEIT IST KEINE BERECHTIGUNG. Der Knopf wird nur Admins gezeigt,
 * die Schranke sitzt aber am Endpunkt (`require_local_auth`). Ein Nicht-Admin,
 * der die URL kennt, bekommt 403 – nicht die Liste.
 *
 * WO ER SITZT: rechts neben der CPU-Anzeige, also in der LINKEN Gruppe der
 * Titelleiste (Vorgabe des Nutzers). Bewusst NICHT in der Symbolgruppe rechts:
 * deren Reihenfolge ist seit 2026-08-22 festgeschrieben und ueber alle Seiten
 * hinweg gleich (`tests/test_topbar_symbole_ui.js`) – ein zusaetzliches Symbol
 * dort haette sie auf jeder Seite verschoben.
 *
 * WARUM EIN GEMEINSAMES MODUL statt Markup je Seite: die CPU-Anzeige lag bis
 * 2026-08-22 in VIER eigenen Fassungen vor und fehlte deshalb auf sechs
 * Unterseiten. Hier gibt es EINE Fassung; eine neue Bereichsseite bindet das
 * Skript ein und hat den Knopf.
 *
 * DER BERICHT WIRD BEI JEDEM OEFFNEN NEU GEHOLT und nirgends zwischengelagert:
 * ein Paketstand ist eine Aussage ueber den Server im Moment der Frage. Ein
 * gemerkter Stand waere genau nach einem `apt upgrade` falsch – also dann, wenn
 * man nachsieht.
 * ============================================================ */
(function () {
    'use strict';

    if (window.JarvisSysPackages) return;   // doppeltes Laden vermeiden

    // Gleiche Kette wie cpubar.js/settings_btn.js: app.js, chat.js, userchat.js
    var TOKEN_KEYS = window.JarvisSitzung.tokenSchluessel();
    // Dieselben Wirte wie die CPU-Anzeige – der Knopf steht direkt daneben.
    var ANKER = ['.topbar-left', '.wi-topbar', '.pt-topbar', '.ad-top', '.sa-topbar'];

    // Deckel fuer die gezeichnete Tabelle. 2825 Zeilen sind zwar zeichenbar,
    // aber niemand liest sie am Stueck – und die Suche darueber ist der Weg zum
    // gesuchten Paket. WICHTIG: die Restzahl steht in der Fusszeile; eine
    // stillschweigend gekuerzte Liste haelt der Leser fuer vollstaendig
    // (Projektregel, dieselbe wie beim Badge-Panel und bei `cron_list`).
    var ZEILEN_MAX = 400;

    /* DIE EINZEILER, mit denen ein Administrator die Liste selbst nachrechnen
     * kann. Sie stehen hier als KONSTANTEN und nicht in i18n: ein Befehl ist
     * kein Text, den man uebersetzt – und uebersetzt wuerde er frueher oder
     * spaeter angefasst und damit falsch.
     *
     * ⚠ SIE MUESSEN ZUM BACKEND PASSEN. Das Abfrageformat ist woertlich
     * `_FORMAT` aus `backend/system_packages.py`, der `awk`-Filter ist dessen
     * Statuspruefung (`status[1] != 'i'` -> uebersprungen). Laufen die beiden
     * auseinander, zeigt die Oberflaeche einen Befehl, der ETWAS ANDERES
     * liefert als die Liste darueber – und der Anwender haelt genau diesen
     * Unterschied fuer einen Fehler. `tests/test_system_packages.py` haelt sie
     * deshalb als Drift-Schranke zusammen.
     *
     * Gemessen auf DEV: beide Wege liefern 2825 Pakete und 11036400 KiB; ohne
     * den Filter waeren es 2844 – die 19 `rc`-Eintraege sind der Unterschied,
     * den der Filter macht. */
    var BEFEHLE = {
        liste: "dpkg-query -W -f='${db:Status-Abbrev}|${Package}|${Version}"
             + "|${Architecture}|${Installed-Size}|${binary:Summary}\\n'"
             + " | awk -F'|' 'substr($1,2,1)==\"i\"'",
        stand: "stat -c '%y  %n' /var/lib/dpkg/info/bash.list"
    };

    // Der Aufklapp-Zustand wird GEMERKT: `zeichnen()` baut den Kasten bei jedem
    // Tastendruck in der Suche neu auf – ohne diesen Merker klappte die
    // Erklaerung beim Tippen jedes Mal wieder zu.
    var _wieOffen = false;

    var _admin = false;
    var _bericht = null;      // letzter geholter Stand (nur solange offen)
    var _kasten = null;
    var _sortSpalte = 'package';
    var _sortAb = false;
    var _laeuft = false;

    /* SICHERHEITSLUECKEN (CVE, backend/cve_pruefung.py). Der Stand kommt aus
     * einem EIGENEN Abruf (`/api/system/cve`) und wird NICHT abgewartet: die
     * Paketliste erscheint sofort, die Markierungen kommen dazu, sobald sie da
     * sind (Register: eine Liste wartet nie auf eine zweite Anfrage).
     * Markiert wird je BINAERPAKET, obwohl Debian die Luecke am Quellpaket
     * fuehrt – der Befund nennt die betroffenen Binaerpakete selbst. */
    var _cve = null;          // Antwort von /api/system/cve
    var _cvePoll = null;
    var _nurLuecken = false;  // Filter "nur betroffene Pakete"
    var _nurUngesehen = false; // Filter "nur noch nicht gesehene"
    var _cveOffen = {};       // ausdruecklich auf-/zugeklappte Detailzeilen je Paket
    var _suche = '';          // Suchtext (klein), gesetzt in zeichnen(), gelesen von cveBlock()
    var _cveMeldung = '';     // Ergebnis/Fehler am Knopf (bleibt stehen)
    var _kennung = {};        // Kennung -> {laedt}|{d}|{fehler} (Auskunft zur Suche)
    var _kennungTimer = null; // {k, t}: Anfrage, die noch auf die Tipp-Pause wartet
    /* BADGE AM ⓘ-KNOPF (Vorgabe 2026-10-29: nicht am Zahnrad). Die Zahl kommt
     * aus `/api/me` (`cve_badge`, nur fuer Admins) – derselbe Abruf, der den
     * Knopf ueberhaupt einblendet. Gezaehlt werden PAKETE mit Handlungsbedarf
     * oder ungesehenen Luecken (backend/cve_pruefung.badge). */
    var _cveBadge = null;
    var _badgeTimer = null;
    var BADGE_MS = 60000;
    // Rangfolge der Markierung: die dringlichste Klasse eines Pakets zeigt sich.
    var CVE_RANG = { behebbar: 0, neustart: 1, nicht_im_index: 2,
                     zurueckgehalten: 3, lock: 4, nicht_in_lock: 5, offen: 6,
                     ausgenommen: 7 };
    /* Anzeige-Reihenfolge der Klassen – EINE Quelle fuer den Badge-Hinweis, die
     * Statuszeile und die Frage "gibt es ueberhaupt Befunde?". Die drei Listen
     * standen ausgeschrieben an drei Stellen; die dritte war eine Negation und
     * haette bei einer neuen Klasse "keine bekannten Luecken" behauptet,
     * waehrend daneben ein Befund steht (2026-11-06, Klasse nicht_in_lock).
     * "ausgenommen" ist bewertet und gehoert nicht in diese Reihe. */
    var CVE_KLASSEN = Object.keys(CVE_RANG)
        .filter(function (k) { return k !== 'ausgenommen'; })
        .sort(function (a, b) { return CVE_RANG[a] - CVE_RANG[b]; });

    function T(key, fallback) {
        try { if (window.t) return window.t(key) || fallback; } catch (e) {}
        return fallback;
    }

    function token() {
        for (var i = 0; i < TOKEN_KEYS.length; i++) {
            try {
                var t = localStorage.getItem(TOKEN_KEYS[i]);
                if (t) return t;
            } catch (e) { /* Speicher gesperrt (privates Fenster, iframe) */ }
        }
        return '';
    }

    function esc(s) {
        return String(s == null ? '' : s)
            .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    /** KiB in eine lesbare Groesse. dpkg rechnet in KiB, nicht in KB. */
    function groesse(kb) {
        var n = Number(kb) || 0;
        if (n >= 1048576) return (n / 1048576).toFixed(2) + ' GiB';
        if (n >= 1024) return (n / 1024).toFixed(1) + ' MiB';
        return n + ' KiB';
    }

    /* ── Der Knopf ─────────────────────────────────────────────────────── */

    function knopf() { return document.getElementById('jv-pkg-btn'); }

    /* Klick genau einmal anhaengen. Der Knopf kann aus kopfzeile.js stammen
     * (vorgebaut, damit er beim Seitenwechsel nicht nachrutscht) – dann ist er
     * hier noch nicht verdrahtet. */
    function verdrahten(b) {
        if (b.dataset.jvPkgVerdrahtet) return b;
        b.dataset.jvPkgVerdrahtet = '1';
        b.addEventListener('click', oeffnen);
        return b;
    }

    function aufbauen() {
        var b = knopf();
        if (b) return verdrahten(b);
        var wirt = null;
        for (var i = 0; i < ANKER.length && !wirt; i++) wirt = document.querySelector(ANKER[i]);
        if (!wirt) return null;                 // Seite ohne Titelleiste
        b = document.createElement('button');
        b.type = 'button';
        b.id = 'jv-pkg-btn';
        b.className = 'jv-pkg-btn';
        b.setAttribute('data-i18n-title', 'pkg.btn');
        b.setAttribute('data-i18n-aria', 'pkg.btn');
        b.title = T('pkg.btn', 'Installierte Pakete');
        b.setAttribute('aria-label', b.title);
        // Inline-SVG, kein Emoji: ein Emoji wird je System farbig gerendert und
        // folgt keinem Theme (Projektregel). Ein Info-Kreis ist die uebliche
        // Form fuer "Auskunft ueber dieses System".
        b.innerHTML = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none"'
            + ' stroke="currentColor" stroke-width="2" stroke-linecap="round"'
            + ' stroke-linejoin="round" aria-hidden="true">'
            + '<circle cx="12" cy="12" r="10"/>'
            + '<line x1="12" y1="16" x2="12" y2="11"/>'
            + '<line x1="12" y1="8" x2="12.01" y2="8"/></svg>';
        verdrahten(b);
        // DIREKT hinter die CPU-Anzeige (Vorgabe). Fehlt sie – etwa weil das
        // Token noch nicht da war –, dann vor den Abstandhalter, damit der
        // Knopf nicht in der rechten Symbolgruppe landet.
        var cpu = document.getElementById('cpu-bar');
        if (cpu && cpu.parentNode === wirt) {
            wirt.insertBefore(b, cpu.nextSibling);
        } else {
            var luecke = wirt.querySelector('.pt-spacer, .wi-spacer, .ad-spacer, .sa-spacer');
            if (luecke) wirt.insertBefore(b, luecke); else wirt.appendChild(b);
        }
        return b;
    }

    function zeige(an) {
        var b = an ? aufbauen() : knopf();
        if (!b) return;
        // ZWEI Versteck-Mechanismen wie beim Zahnrad: /wissen benutzt die Klasse
        // `hidden` (dort `display: none !important`), ein blosses
        // `style.display = ''` verliert dagegen.
        b.style.display = an ? '' : 'none';
        if (an) b.classList.remove('hidden'); else b.classList.add('hidden');
    }

    /* ── Der Kasten ────────────────────────────────────────────────────── */

    function kastenEl() {
        if (_kasten) return _kasten;
        _kasten = document.createElement('div');
        _kasten.className = 'jv-pkg-overlay';
        _kasten.setAttribute('role', 'dialog');
        _kasten.setAttribute('aria-modal', 'true');
        _kasten.setAttribute('aria-label', T('pkg.title', 'Installierte Pakete'));
        document.body.appendChild(_kasten);
        return _kasten;
    }

    function offen() { return !!(_kasten && _kasten.classList.contains('an')); }

    function schliessen() {
        if (_kasten) _kasten.classList.remove('an');
        // Der Bericht wird NICHT behalten: beim naechsten Oeffnen soll ein
        // frischer Stand geholt werden, nicht der von vorhin.
        _bericht = null;
        _cve = null;
        _cveOffen = {};
        _cveMeldung = '';
        _kennung = {};
        if (_kennungTimer) { clearTimeout(_kennungTimer.t); _kennungTimer = null; }
        if (_cvePoll) { clearTimeout(_cvePoll); _cvePoll = null; }
        document.removeEventListener('keydown', beiTaste);
        var b = knopf();
        if (b) b.focus();
    }

    function beiTaste(e) {
        if (e.key === 'Escape') { e.stopPropagation(); schliessen(); }
    }

    function rahmen(inhalt) {
        var el = kastenEl();
        el.innerHTML = '<div class="jv-pkg-box">' + inhalt + '</div>';
        el.classList.add('an');
        var zu = el.querySelector('.jv-pkg-close');
        if (zu) zu.addEventListener('click', schliessen);
        document.addEventListener('keydown', beiTaste);
    }

    function kopfzeile(rechts) {
        // × = schliessen (Symbol-Semantik des Projekts). Aus icons.js, wenn
        // vorhanden – sonst das Zeichen, damit der Kasten auch auf einer Seite
        // ohne icons.js schliessbar bleibt.
        var kreuz = '&times;';
        try { if (window.JarvisIcons) kreuz = window.JarvisIcons.close(); } catch (e) {}
        return '<div class="jv-pkg-head">'
            + '<div class="jv-pkg-h">' + esc(T('pkg.title', 'Installierte Pakete')) + '</div>'
            + (rechts || '')
            + '<button type="button" class="jv-pkg-close" title="'
            + esc(T('common.close', 'Schließen')) + '" aria-label="'
            + esc(T('common.close', 'Schließen')) + '">' + kreuz + '</button>'
            + '</div>';
    }

    function oeffnen(opt) {
        if (_laeuft) return;
        if (offen()) { schliessen(); return; }
        // Aus der Zahnrad-Badge: gleich auf die betroffenen Pakete gefiltert.
        // (Ein Klick-Ereignis als Argument ist KEIN Wunsch nach dem Filter.)
        _nurLuecken = !!(opt && opt.nurLuecken === true);
        _nurUngesehen = false;
        _laeuft = true;
        cveLaden();
        rahmen(kopfzeile('') + '<div class="jv-pkg-lade">'
            + esc(T('pkg.loading', 'Paketbestand wird ermittelt …')) + '</div>');
        var t = token();
        fetch('/api/system/packages', { headers: { 'Authorization': 'Bearer ' + t } })
            .then(function (r) {
                return r.json().catch(function () { return null; })
                    .then(function (d) { return { ok: r.ok, status: r.status, d: d }; });
            })
            .then(function (a) {
                if (!a.ok || !a.d || !a.d.pakete) {
                    // Der GRUND steht in der Antwort (503 = dpkg antwortet
                    // nicht, 403 = kein Administrator). Ihn zu verschlucken
                    // hiesse, den Leser im Journal suchen zu lassen.
                    fehlerZeigen((a.d && a.d.error) || (a.status === 403
                        ? T('pkg.err_admin', 'Nur für Administratoren.')
                        : T('pkg.err', 'Der Paketbestand konnte nicht gelesen werden.')));
                    return;
                }
                _bericht = a.d;
                zeichnen();
            })
            .catch(function () {
                fehlerZeigen(T('pkg.err_net', 'Der Server war nicht erreichbar.'));
            })
            .then(function () { _laeuft = false; });
    }

    function fehlerZeigen(text) {
        rahmen(kopfzeile('') + '<div class="jv-pkg-fehler">' + esc(text) + '</div>');
    }

    /** Sortiert eine Kopie – die Reihenfolge im Bericht bleibt unangetastet,
     *  weil der Download genau das ausliefern soll, was die API geliefert hat. */
    function sortiert(liste) {
        var s = _sortSpalte, ab = _sortAb;
        var kopie = liste.slice();
        kopie.sort(function (a, b) {
            var x = a[s], y = b[s];
            var r;
            if (s === 'size_kb' || s === 'cve') r = (Number(x) || 0) - (Number(y) || 0);
            else r = String(x || '').localeCompare(String(y || ''), undefined,
                                                   { numeric: true, sensitivity: 'base' });
            // Gleichstand nach Namen: sonst springt die Anzeige bei jedem
            // Neuzeichnen, weil `sort` nur stabil ist, solange die Eingabe es ist.
            if (r === 0 && s !== 'package') {
                r = String(a.package).localeCompare(String(b.package));
            }
            return ab ? -r : r;
        });
        return kopie;
    }

    /** Eine Befehlszeile mit Kopier-Knopf.
     *
     * Der Befehl steht im Klartext DA und wird zusaetzlich zum Kopieren
     * angeboten: wer einen `awk`-Ausdruck abtippen muss, vollzieht nichts nach.
     * Der Knopf traegt nur den SCHLUESSEL, nie den Befehl selbst – so kann aus
     * einem Attributwert nie ein anderer Befehl werden als der angezeigte. */
    function cmdZeile(schluessel) {
        return '<div class="jv-pkg-cmdrow">'
            + '<code class="jv-pkg-cmd">' + esc(BEFEHLE[schluessel]) + '</code>'
            + '<button type="button" class="jv-pkg-copy" data-cmd="' + esc(schluessel)
            + '">' + esc(T('pkg.copy', 'Kopieren')) + '</button></div>';
    }

    /* Kopieren MIT Rueckmeldung. Ohne sie waere ein Fehlschlag unsichtbar – in
     * der Zwischenablage sieht man nichts, und `navigator.clipboard` fehlt in
     * unsicheren Kontexten ganz. Die Meldung nennt dann den Ausweg (markieren),
     * statt den Benutzer glauben zu lassen, es haette geklappt. */
    function kopiere(k, text) {
        var fertig = function (gut) {
            // Beim ERSTEN Klick den Ruhetext sichern - sonst wird beim zweiten
            // Klick "Kopiert" als Ruhetext gemerkt und bleibt fuer immer stehen.
            if (!k.getAttribute('data-ruhe')) k.setAttribute('data-ruhe', k.textContent);
            k.textContent = gut ? T('pkg.copied', 'Kopiert')
                                : T('pkg.copy_fail', 'Nicht möglich – bitte markieren');
            if (gut) k.classList.remove('ist-fehler'); else k.classList.add('ist-fehler');
            setTimeout(function () {
                k.textContent = k.getAttribute('data-ruhe') || '';
                k.classList.remove('ist-fehler');
            }, gut ? 1600 : 3500);
        };
        try {
            if (navigator.clipboard && navigator.clipboard.writeText) {
                navigator.clipboard.writeText(text).then(function () { fertig(true); },
                                                         function () { fertig(false); });
                return;
            }
        } catch (e) { /* faellt unten durch */ }
        fertig(false);
    }

    /** „Wie diese Liste entsteht" – zugeklappt per Vorgabe.
     *
     * Der Anlass ist eine Frage des Nutzers: eine Zahl ohne Herkunft ist eine
     * Behauptung. Hier steht, WORAUS sie entsteht – und mit den Einzeilern kann
     * ein Administrator sie auf dem Server selbst nachrechnen, statt sie mir zu
     * glauben. Zugeklappt, weil die Tabelle der Zweck des Kastens ist; der
     * Zustand ueberlebt das Neuzeichnen (`_wieOffen`).
     */
    function wieBlock() {
        return '<details class="jv-pkg-wie"' + (_wieOffen ? ' open' : '') + '>'
            + '<summary>' + esc(T('pkg.how_title', 'Wie diese Liste entsteht'))
            + '</summary><div class="jv-pkg-wie-in">'
            + '<p>' + esc(T('pkg.how_src', '')) + '</p>'
            + '<p>' + esc(T('pkg.how_filter', '')) + '</p>'
            + '<p>' + esc(T('pkg.how_fields', '')) + '</p>'
            + '<p>' + esc(T('pkg.how_cmd1', '')) + '</p>'
            + cmdZeile('liste')
            + '<p>' + esc(T('pkg.how_cmd2', '')) + '</p>'
            + cmdZeile('stand')
            + '</div></details>';
    }

    function zeichnen() {
        if (!_bericht) return;
        var suchfeld = document.getElementById('jv-pkg-suche');
        var q = (suchfeld ? suchfeld.value : '').trim().toLowerCase();
        _suche = q;
        var jePaket = cveJePaket();
        var alle = (_bericht.pakete || []).map(function (p) {
            // Sortierschluessel fuer die Spalte „Lücken" (Kopie, der Bericht bleibt roh).
            var i = jePaket[p.package];
            return Object.assign({}, p, { cve: i ? i.rang : 99 });
        });
        alle = alle.filter(function (p) { return paketGezeigt(jePaket[p.package]); });
        // Pakete, die NUR ueber eine Kennung gefunden wurden, zeigen ihre
        // Detailzeile gleich offen – sonst stuende der Treffer zugeklappt da,
        // und man saehe nicht, welche Luecke gemeint ist.
        var ueberKennung = {};
        var treffer = alle.filter(function (p) {
            var art = paketTreffer(p, jePaket[p.package], q);
            if (art === 'kennung') ueberKennung[p.package] = true;
            return !!art;
        });
        // Ein Klick auf den Chip gilt vor dem Suchtreffer (auch zum Zuklappen).
        var offen = function (n) {
            return Object.prototype.hasOwnProperty.call(_cveOffen, n) ? !!_cveOffen[n] : !!ueberKennung[n];
        };
        // Vollstaendige Kennung ohne sichtbaren Befund: der Server sagt, warum.
        var kennung = kennungAusSuche(q);
        var kennHtml = kennung && !Object.keys(ueberKennung).length
            && !andereGezeigt(cveBefunde().filter(function (b) { return !inPaketliste(b); }))
                .some(function (b) { return befundTrifft(b, q); })
            ? kennungBlock(kennung) : '';
        var zeigen = sortiert(treffer).slice(0, ZEILEN_MAX);
        var rest = treffer.length - zeigen.length;

        var pfeil = function (sp) {
            return _sortSpalte === sp ? (_sortAb ? ' ▾' : ' ▴') : '';
        };
        var th = function (sp, txt, klasse) {
            return '<th class="' + (klasse || '') + '" data-sort="' + sp + '" tabindex="0" role="button">'
                + esc(txt) + pfeil(sp) + '</th>';
        };

        var zeilen = zeigen.map(function (p) {
            // Alles maskiert: Namen und Zusammenfassungen stammen aus der
            // Paketdatenbank, also aus fremden Quellen.
            return '<tr><td class="jv-pkg-n">' + esc(p.package)
                + (p.status && p.status.charAt(0) === 'h'
                    ? ' <span class="jv-pkg-hold" title="'
                      + esc(T('pkg.hold', 'auf „hold“ – wird nicht aktualisiert'))
                      + '">hold</span>' : '')
                + '</td>'
                + '<td class="jv-pkg-v">' + esc(p.version) + '</td>'
                + '<td class="jv-pkg-r">' + esc(groesse(p.size_kb)) + '</td>'
                + '<td class="jv-pkg-d">' + esc((p.update_date || '').slice(0, 10)) + '</td>'
                + '<td class="jv-pkg-l">' + cveChip(p.package, jePaket[p.package]) + '</td>'
                + '<td class="jv-pkg-s">' + esc(p.summary) + '</td></tr>'
                + (offen(p.package) && jePaket[p.package]
                    ? '<tr class="jv-pkg-cve-zeile"><td colspan="6"><ul class="jv-pkg-cve-liste">'
                      + befundZeilen(jePaket[p.package].befunde, q) + '</ul>'
                      + einzelKnopf(jePaket[p.package].befunde)
                      + (quittierbareIds(jePaket[p.package].befunde).length
                          ? '<button type="button" class="jv-pkg-cve-btn" data-cve-aktion="gesehen" data-cve-paket="'
                            + esc(p.package) + '">' + esc(T('pkg.cve_gesehen_btn', 'Als gesehen markieren')) + '</button>'
                          : '')
                      + '</td></tr>'
                    : '');
        }).join('');

        var meta = esc(T('pkg.count', '{n} Pakete').replace('{n}', String(_bericht.anzahl)))
            + ' · ' + esc(groesse(_bericht.groesse_kb_gesamt))
            + (_bericht.host ? ' · ' + esc(_bericht.host) : '')
            + ' · ' + esc(zeitpunkt(_bericht.erzeugt_am));

        rahmen(
            kopfzeile('<button type="button" class="jv-pkg-dl">'
                + esc(T('pkg.download', 'JSON herunterladen')) + '</button>')
            + '<div class="jv-pkg-meta">' + meta + '</div>'
            + cveBlock()
            + '<input data-tabfill-nein="Suchfeld – der Platzhalter beschreibt, wonach gesucht wird" type="search" id="jv-pkg-suche" class="jv-pkg-suche" autocomplete="off"'
            + ' placeholder="' + esc(T('pkg.search', 'Paket, Version, Beschreibung oder CVE suchen …'))
            + '" value="' + esc(q) + '">'
            + quellenLinks()
            + kennHtml
            + '<div class="jv-pkg-scroll"><table class="jv-pkg-tab"><thead><tr>'
            + th('package', T('pkg.col_name', 'Paket'))
            + th('version', T('pkg.col_version', 'Version'))
            + th('size_kb', T('pkg.col_size', 'Größe'), 'jv-pkg-r')
            + th('update_date', T('pkg.col_date', 'Stand'))
            + th('cve', T('pkg.col_cve', 'Lücken'))
            + th('summary', T('pkg.col_summary', 'Beschreibung'))
            + '</tr></thead><tbody>' + zeilen + '</tbody></table></div>'
            // ⚠ DIE RESTZAHL MUSS DASTEHEN – ohne sie haelt der Leser die
            // gekuerzte Liste fuer den ganzen Bestand.
            + '<div class="jv-pkg-fuss">'
            + (rest > 0
                ? esc(T('pkg.more', '… und {n} weitere – suchen oder JSON herunterladen')
                        .replace('{n}', String(rest)))
                : esc(T('pkg.shown', '{n} angezeigt').replace('{n}', String(zeigen.length))))
            + ' · ' + esc(T('pkg.date_hint',
                'Der Stand ist der Zeitpunkt, zu dem dpkg die Dateiliste zuletzt geschrieben '
                + 'hat (Installation oder Aktualisierung) – dpkg führt kein Installationsdatum.'))
            + wieBlock()
            + '</div>');

        var box = _kasten.querySelector('.jv-pkg-box');
        var s2 = document.getElementById('jv-pkg-suche');
        if (s2) {
            s2.addEventListener('input', zeichnen);
            // Escape im Suchfeld leert erst, schliesst nicht: sonst ist eine
            // Tippkorrektur nicht von "Kasten zu" zu unterscheiden.
            s2.addEventListener('keydown', function (e) {
                if (e.key === 'Escape' && s2.value) { e.stopPropagation(); s2.value = ''; zeichnen(); }
            });
            if (q) { s2.focus(); s2.setSelectionRange(q.length, q.length); }
        }
        Array.prototype.forEach.call(box.querySelectorAll('th[data-sort]'), function (h) {
            var um = function () {
                var sp = h.getAttribute('data-sort');
                // Groesse und Datum fangen absteigend an – "das groesste" und
                // "das neueste" ist die Frage, die man dort stellt.
                if (_sortSpalte === sp) _sortAb = !_sortAb;
                else { _sortSpalte = sp; _sortAb = (sp === 'size_kb' || sp === 'update_date'); }
                zeichnen();
            };
            h.addEventListener('click', um);
            h.addEventListener('keydown', function (e) {
                if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); um(); }
            });
        });
        var wie = box.querySelector('.jv-pkg-wie');
        if (wie) wie.addEventListener('toggle', function () { _wieOffen = wie.open; });
        Array.prototype.forEach.call(box.querySelectorAll('.jv-pkg-copy'), function (k) {
            k.addEventListener('click', function () {
                kopiere(k, BEFEHLE[k.getAttribute('data-cmd')] || '');
            });
        });
        var dl = box.querySelector('.jv-pkg-dl');
        if (dl) dl.addEventListener('click', herunterladen);
        var nl = document.getElementById('jv-pkg-nurluecken');
        if (nl) nl.addEventListener('change', function () { _nurLuecken = nl.checked; zeichnen(); });
        var nu = document.getElementById('jv-pkg-nurungesehen');
        if (nu) nu.addEventListener('change', function () { _nurUngesehen = nu.checked; zeichnen(); });
        Array.prototype.forEach.call(box.querySelectorAll('button.jv-pkg-cve[data-cve-paket]'), function (c) {
            c.addEventListener('click', function () {
                var n = c.getAttribute('data-cve-paket');
                _cveOffen[n] = !offen(n);
                zeichnen();
            });
        });
        Array.prototype.forEach.call(box.querySelectorAll('[data-cve-aktion]'), function (k) {
            k.addEventListener('click', function () {
                cveAktion(k.getAttribute('data-cve-aktion'), k.getAttribute('data-cve-paket'),
                          k.getAttribute('data-cve-quelle'));
            });
        });
    }

    /* ── Sicherheitsluecken ──────────────────────────────────────────── */

    /* Malt die Badge in den Knopf (bzw. entfernt sie). Die Aufschluesselung
     * steht als `title` an der Badge: das Fenster dahinter zeigt alles
     * Weitere, ein Klick auf die Badge oeffnet es gefiltert. */
    function badgeMalen() {
        var b = knopf();
        if (!b) return;
        var el = b.querySelector('.jv-pkg-badge');
        var n = (_admin && _cveBadge && _cveBadge.anzahl) || 0;
        if (!n) {
            if (el) el.parentNode.removeChild(el);
            return;
        }
        if (!el) {
            el = document.createElement('span');
            el.className = 'jv-pkg-badge';
            // Eigener Klick: die Badge fuehrt direkt zu den betroffenen
            // Paketen, der Knopf darunter oeffnet die ganze Liste.
            el.addEventListener('click', function (e) {
                e.stopPropagation();
                window.JarvisSysPackages.oeffnenLuecken();
            });
            b.appendChild(el);
        }
        var posten = _cveBadge.posten || [];
        var dringend = posten.some(function (p) {
            var z = p.zaehler || {};
            return z.behebbar || z.neustart;
        });
        el.textContent = n > 99 ? '99+' : String(n);
        el.classList.toggle('is-danger', dringend);
        var zeilen = posten.map(function (p) {
            var z = p.zaehler || {};
            var teile = CVE_KLASSEN
                .filter(function (k) { return z[k]; })
                .map(function (k) { return z[k] + ' ' + klasseText(k); });
            return (p.bereich && p.bereich !== 'debian' ? bereichText(p.bereich) + ' ' : '')
                + p.titel + ': ' + teile.join(', ');
        });
        if (n > posten.length) {
            zeilen.push(T('pkg.cve_badge_mehr', '… und {n} weitere').replace('{n}', String(n - posten.length)));
        }
        var kopf = T('pkg.cve_badge', 'Pakete mit Sicherheitslücken: {n}').replace('{n}', String(n));
        el.title = kopf + '\n' + zeilen.join('\n');
        el.setAttribute('aria-label', kopf);
    }

    function badgeHolen() {
        var t = token();
        if (!t || !_admin) return;
        fetch('/api/me', { headers: { 'Authorization': 'Bearer ' + t } })
            .then(function (r) { return r.ok ? r.json() : null; })
            .then(function (d) {
                if (!d) return;
                _cveBadge = d.cve_badge || null;
                badgeMalen();
            })
            .catch(function () { /* letzter Stand bleibt stehen */ });
    }

    function cveLaden() {
        var t = token();
        return fetch('/api/system/cve', { headers: { 'Authorization': 'Bearer ' + t } })
            .then(function (r) { return r.ok ? r.json() : null; })
            .then(function (d) {
                if (!offen()) return;
                // Neues Pruefergebnis: gemerkte Auskuenfte beschreiben den alten Stand.
                var tsAlt = _cve && _cve.ergebnis && _cve.ergebnis.ts;
                if (d && d.ergebnis && d.ergebnis.ts !== tsAlt) _kennung = {};
                _cve = d;
                if (_bericht) zeichnen();
                // Laeuft gerade eine Pruefung, nachfragen, bis sie fertig ist.
                if (d && d.laeuft) {
                    if (_cvePoll) clearTimeout(_cvePoll);
                    _cvePoll = setTimeout(cveLaden, 3000);
                } else {
                    // Nach Lauf oder Quittung: die Badge dem neuen Stand folgen lassen.
                    badgeHolen();
                }
            })
            .catch(function () { /* Liste bleibt stehen, nur ohne Markierung */ });
    }

    function cveBefunde() { return (_cve && _cve.ergebnis && _cve.ergebnis.befunde) || []; }

    function cveGesehen() {
        var m = {};
        ((_cve && _cve.quittiert) || []).forEach(function (k) { m[k] = true; });
        return m;
    }

    /* Befunde mit einer Zeile in der Paketliste: Debian, und Node.js, wenn es
     * als Paket installiert ist (NodeSource) – dann stehen die Luecken an der
     * nodejs-Zeile samt Einzel-Update, nicht in einer Sammelliste daneben. */
    function inPaketliste(b) {
        return b.bereich === 'debian' || (b.bereich === 'node' && (b.pakete || []).length > 0);
    }

    /* SUCHE UEBER KENNUNGEN. Gemeldet wird eine Luecke als Kennung
     * (CVE-2026-…, GHSA-…), nicht als Paketname – die Suche muss sie also
     * finden. Verglichen werden die Kennung und ihre Aliase (ein Python-Befund
     * kann unter GHSA laufen und die CVE nur als Alias tragen). */
    function befundTrifft(b, q) {
        if (!q) return true;
        return [b.cve].concat(b.aliase || []).some(function (k) {
            return String(k || '').toLowerCase().indexOf(q) >= 0;
        });
    }

    /** Paketzeile gegen den Suchtext: 'paket' (Name, Version, Beschreibung),
     *  'kennung' (nur ueber eine Luecke des Pakets) oder '' (kein Treffer). */
    function paketTreffer(p, info, q) {
        if (!q) return 'paket';
        var eigen = [p.package, p.summary, p.version].some(function (t) {
            return String(t || '').toLowerCase().indexOf(q) >= 0;
        });
        if (eigen) return 'paket';
        if (info && (info.befunde || []).some(function (b) { return befundTrifft(b, q); })) return 'kennung';
        return '';
    }

    /** Befund ohne Paketzeile (Python, npm, Node.js) gegen den Suchtext:
     *  Kennung/Aliase oder der Name des betroffenen Pakets. */
    function andereTrifft(b, q) {
        if (!q) return true;
        return befundTrifft(b, q) || String(b.quelle || '').toLowerCase().indexOf(q) >= 0;
    }

    /* AUSKUNFT ZU EINER KENNUNG. Die Suche oben findet nur BEFUNDE – eine
     * Kennung, die behoben ist, nie zutraf oder lokal noch fehlt, ergab eine
     * leere Liste, und die sah aus wie „unbekannt" (gemeldet 2026-11-16,
     * CVE-2026-99270 auf ECHT). Ist die Suche eine VOLLSTAENDIGE Kennung und
     * zeigt die Liste keinen Befund dazu, fragt der Kasten den Server
     * (`/api/system/cve/kennung`): Pruefergebnis, lokaler Debian-Tracker und,
     * wenn beide schweigen, OSV online. Die Antwort steht als EIN Satz da. */
    var KENNUNG_RE = /^(cve-\d{4}-\d{4,}|ghsa(-[23456789cfghjmpqrvwx]{4}){3})$/;

    /** Suchtext -> vereinheitlichte Kennung, '' = keine vollstaendige Kennung. */
    function kennungAusSuche(q) {
        var s = String(q || '').trim().toLowerCase();
        if (!KENNUNG_RE.test(s)) return '';
        return s.indexOf('cve-') === 0 ? s.toUpperCase() : 'GHSA-' + s.slice(5);
    }

    /** Anfrage mit kurzer Wartezeit: waehrend des Tippens ist „CVE-2026-9927"
     *  schon eine gueltige Kennung – erst wer kurz innehaelt, meint sie. */
    function kennungAnfragen(k) {
        if (_kennungTimer) {
            clearTimeout(_kennungTimer.t);
            var alt = _kennung[_kennungTimer.k];
            // Nie gesendete Anfrage abraeumen, sonst stuende sie beim
            // Zuruecktippen dauerhaft auf „wird nachgesehen".
            if (alt && alt.laedt && !alt.gesendet) delete _kennung[_kennungTimer.k];
        }
        _kennung[k] = { laedt: true };
        _kennungTimer = { k: k, t: setTimeout(function () {
            _kennungTimer = null;
            if (!_kennung[k]) return;
            _kennung[k].gesendet = true;
            fetch('/api/system/cve/kennung?k=' + encodeURIComponent(k),
                  { headers: { 'Authorization': 'Bearer ' + token() } })
                .then(function (r) {
                    return r.json().catch(function () { return null; })
                        .then(function (d) {
                            _kennung[k] = r.ok && d && d.ok ? { d: d }
                                : { fehler: (d && (d.fehler || d.detail)) || ('HTTP ' + r.status) };
                        });
                })
                .catch(function () { _kennung[k] = { fehler: T('pkg.err_net', 'Der Server war nicht erreichbar.') }; })
                .then(function () { if (_bericht && offen()) zeichnen(); });
        }, 500) };
    }

    function kennZustandText(z) {
        switch (z.zustand) {
            case 'update': return T('pkg.kenn_z_update', 'Update nötig');
            case 'neustart': return T('pkg.kenn_z_neustart', 'Behebung installiert, Neustart nötig');
            case 'offen': return T('pkg.cve_k_offen', 'noch keine Behebung von Debian');
            case 'behoben': return T('pkg.kenn_z_behoben', 'behoben');
            case 'nie_betroffen': return T('pkg.kenn_z_nie', 'laut Debian nie betroffen');
            case 'nicht_installiert': return T('pkg.kenn_z_nicht_inst', 'nicht installiert');
            case 'nicht_im_release': return T('pkg.kenn_z_release', 'in dieser Debian-Version nicht geführt');
        }
        return T('pkg.kenn_z_unklar', 'Stand unklar') + (z.tracker_status ? ' (' + z.tracker_status + ')' : '');
    }

    /** true/false/null aus dem Online-Abgleich als Wort. */
    function kennBetroffenText(e) {
        if (!e.installiert && e.betroffen === false) return T('pkg.kenn_z_nicht_inst', 'nicht installiert');
        // Ohne installierte Version und ohne Urteil: dieses Oekosystem (Go, Maven …)
        // prueft der Server gar nicht – „nicht entscheidbar" klaenge nach einem Versuch.
        if (!e.installiert && e.betroffen == null) return T('pkg.kenn_on_ungeprueft', 'hier nicht geprüft');
        var hier = e.installiert ? T('pkg.kenn_hier', 'hier') + ' ' + e.installiert + ': ' : '';
        if (e.betroffen === true) return hier + T('pkg.kenn_on_ja', 'betroffen');
        if (e.betroffen === false) return hier + T('pkg.kenn_on_nein', 'nicht betroffen');
        return hier + T('pkg.kenn_on_unklar', 'nicht entscheidbar');
    }

    /** Link in einem neuen Tab – Ziel fest, Text maskiert. */
    function neuerTab(url, text) {
        return '<a href="' + esc(url) + '" target="_blank" rel="noopener noreferrer">' + esc(text) + '</a>';
    }

    /* DIE DREI QUELLEN IMMER (gemeldet 2026-12-22): vorher standen die Links
     * nur im Kasten einer gesuchten Kennung – wer selbst nachsehen wollte,
     * musste erst eine CVE eintippen. Hier die Startseiten; der Kasten
     * darunter fuehrt weiter direkt zur gesuchten Kennung (`kennLinks`). */
    function quellenLinks() {
        return '<div class="jv-pkg-quellen">' + esc(T('pkg.quellen', 'Quellen:')) + ' '
            + [neuerTab('https://security-tracker.debian.org/tracker/', T('pkg.kenn_l_debian', 'Debian-Tracker')),
               neuerTab('https://nvd.nist.gov/', 'NVD'),
               neuerTab('https://osv.dev/', 'OSV')].join(' · ')
            + '</div>';
    }

    function kennLinks(k) {
        var l = [];
        // Eigener Helfer statt `neuerTab`: Waechter schneiden diese Funktion
        // einzeln (test_cve_kennung_ui.js).
        var a = function (url, text) {
            return '<a href="' + esc(url) + '" target="_blank" rel="noopener noreferrer">' + esc(text) + '</a>';
        };
        if (/^CVE-/.test(k)) {
            l.push(a('https://security-tracker.debian.org/tracker/' + k, T('pkg.kenn_l_debian', 'Debian-Tracker')));
            l.push(a('https://nvd.nist.gov/vuln/detail/' + k, 'NVD'));
        }
        l.push(a('https://osv.dev/vulnerability/' + k, 'OSV'));
        return '<div class="jv-pkg-kenn-links">' + l.join(' · ') + '</div>';
    }

    /** Der Kasten unter dem Suchfeld. `k` ist eine vollstaendige Kennung. */
    function kennungBlock(k) {
        var st = _kennung[k];
        if (!st) { kennungAnfragen(k); st = _kennung[k]; }
        var rahmen2 = function (art, inhalt) {
            return '<div class="jv-pkg-kenn ist-' + art + '" data-kennung="' + esc(k) + '">' + inhalt + '</div>';
        };
        var satz = function (key, fallback, f) {
            return '<div class="jv-pkg-kenn-urteil">'
                + esc(T(key, fallback).replace('{k}', k).replace('{f}', f || '')) + '</div>';
        };
        if (st.laedt) {
            return rahmen2('laedt', '<span class="jv-pkg-spin" aria-hidden="true"></span> '
                + esc(T('pkg.kenn_laedt', '{k}: Stand wird nachgesehen …').replace('{k}', k)));
        }
        if (st.fehler) {
            return rahmen2('fehler', satz('pkg.kenn_fehler', 'Die Auskunft zu {k} konnte nicht geholt werden: {f}', st.fehler));
        }
        var d = st.d, zeilen = [];
        (d.befunde || []).forEach(function (b) {
            zeilen.push(bereichText(b.bereich) + ' ' + b.quelle + ': ' + klasseText(b.klasse)
                + (b.fix ? ' · ' + T('pkg.cve_fix', 'behoben in') + ' ' + b.fix : ''));
        });
        (d.lokal || []).forEach(function (z) {
            var t = z.quelle + ': ' + kennZustandText(z);
            if (z.fix) t += ' · ' + T('pkg.cve_fix', 'behoben in') + ' ' + z.fix;
            if (z.laufend) {
                t += ' · ' + T('pkg.kenn_laeuft', 'laufender Kernel') + ' ' + z.laufend;
            } else if ((z.installiert || []).length) {
                var inst = z.installiert.map(function (p) { return p.paket + ' ' + p.version; });
                t += ' · ' + T('pkg.kenn_inst', 'installiert') + ' '
                    + inst.slice(0, 3).join(', ') + (inst.length > 3 ? ' … (+' + (inst.length - 3) + ')' : '');
            }
            var aw = z.zustand === 'offen' ? anderswoText(z.anderswo) : '';
            if (aw) t += ' · ' + aw;
            zeilen.push(t);
        });
        var on = d.online;
        if (on && on.ok && on.gefunden) {
            zeilen.push(T('pkg.kenn_online', 'Online (OSV)')
                + (on.veroeffentlicht ? ', ' + T('pkg.cve_veroeff', 'veröffentlicht') + ' ' + on.veroeffentlicht : '')
                + (on.titel ? ': ' + on.titel : ''));
            (on.debian || []).forEach(function (e) {
                zeilen.push('Debian · ' + e.paket + (e.fix ? ' · ' + T('pkg.cve_fix', 'behoben in') + ' ' + e.fix : '')
                    + ' · ' + kennBetroffenText(e));
            });
            (on.andere || []).forEach(function (e) {
                zeilen.push(e.oekosystem + ' · ' + e.paket + ' · ' + kennBetroffenText(e));
            });
        }
        // Bedrohungslage aus den gespeicherten Dateien (ohne Abruf je Kennung).
        var bd = d.bedrohung;
        if (bd && kevAktiv(bd)) zeilen.push(kevText(bd.kev));
        if (bd && epssHat(bd)) {
            zeilen.push(epssKurz(bd) + ' – ' + epssTitel(bd));
        }
        var u = d.urteil, art = 'ok', kopf;
        var gefiltert = (d.befunde || []).length && u === 'betroffen';
        if (u === 'betroffen') {
            art = 'betroffen';
            kopf = satz('pkg.kenn_betroffen', '{k} betrifft dieses System.');
        } else if (u === 'nicht_betroffen') {
            kopf = satz('pkg.kenn_nicht_betroffen', '{k} ist bekannt und betrifft dieses System nicht (mehr).');
        } else if (u === 'bewertet') {
            kopf = satz('pkg.kenn_bewertet', '{k} ist bewertet und als Ausnahme eingetragen.');
        } else if (u === 'lokal_fehlt') {
            art = 'fehlt';
            kopf = satz('pkg.kenn_lokal_fehlt', '{k} fehlt im lokalen Datenbestand, ist online aber bekannt.');
        } else if (u === 'unbekannt') {
            art = 'fehlt';
            kopf = satz('pkg.kenn_unbekannt', '{k} ist weder lokal noch online (OSV) bekannt – bitte die Schreibweise prüfen.');
        } else {
            art = 'fehler';
            kopf = satz('pkg.kenn_online_fehler', '{k} steht nicht im lokalen Datenbestand, und die Online-Abfrage ist gescheitert: {f}',
                        (on && on.fehler) || '');
        }
        var hinweise = [];
        if (gefiltert) hinweise.push(T('pkg.kenn_gefiltert', 'Der Befund ist durch einen Filter oben ausgeblendet.'));
        // Betroffen laut Tracker, aber kein Befund: die letzte Pruefung ist aelter.
        var neu = u === 'betroffen' && !(d.befunde || []).length;
        if (neu) {
            hinweise.push(T('pkg.kenn_neu', 'Die letzte Prüfung ({t}) hat das noch nicht erfasst.')
                .replace('{t}', d.ergebnis_stand ? zeitpunkt(d.ergebnis_stand) : '–'));
        }
        if (u === 'lokal_fehlt') {
            hinweise.push(T('pkg.kenn_stand', 'Lokaler Stand des Debian-Trackers: {t}. Die nächste Prüfung holt einen neuen Stand.')
                .replace('{t}', d.tracker_stand || '–'));
        }
        var knopf = (neu || u === 'lokal_fehlt') && !(_cve && _cve.laeuft)
            ? '<button type="button" class="jv-pkg-cve-btn" data-cve-aktion="pruefen">'
              + esc(T('pkg.kenn_pruefen', 'Jetzt prüfen')) + '</button>'
            : '';
        return rahmen2(art, kopf
            + (zeilen.length ? '<ul class="jv-pkg-kenn-liste">' + zeilen.map(function (z) {
                return '<li>' + esc(z) + '</li>';
            }).join('') + '</ul>' : '')
            + (hinweise.length ? '<div class="jv-pkg-kenn-hinweis">' + esc(hinweise.join(' ')) + '</div>' : '')
            + knopf + kennLinks(d.kennung || k));
    }

    /** Binaerpaket -> {rang, klasse, befunde[]} (Debian und Node.js als Paket). */
    function cveJePaket() {
        var m = {};
        cveBefunde().forEach(function (b) {
            if (!inPaketliste(b)) return;
            (b.pakete || []).forEach(function (n) {
                var e = m[n] || (m[n] = { rang: 99, klasse: '', befunde: [] });
                e.befunde.push(b);
                var r = CVE_RANG[b.klasse] != null ? CVE_RANG[b.klasse] : 9;
                if (r < e.rang) { e.rang = r; e.klasse = b.klasse; }
            });
        });
        return m;
    }

    /* Woertliche Schluessel statt zusammengesetzter: der Waechter
     * (test_system_packages.py) prueft, dass jeder benutzte Schluessel in
     * i18n.js existiert – ein `'pkg.cve_k_' + k` kann er nicht nachsehen. */
    function klasseText(k) {
        switch (k) {
            case 'behebbar': return T('pkg.cve_k_behebbar', 'Update verfügbar');
            case 'neustart': return T('pkg.cve_k_neustart', 'Neustart nötig');
            case 'nicht_im_index': return T('pkg.cve_k_nicht_im_index', 'Update noch nicht im Paketindex');
            case 'zurueckgehalten': return T('pkg.cve_k_zurueckgehalten', 'zurückgehalten');
            case 'lock': return T('pkg.cve_k_lock', 'Update nur über die Lock-Datei');
            case 'nicht_in_lock': return T('pkg.cve_k_nicht_in_lock', 'Update nur von Hand');
            case 'offen': return T('pkg.cve_k_offen', 'noch keine Behebung von Debian');
            case 'ausgenommen': return T('pkg.cve_k_ausgenommen', 'bewertet');
        }
        return String(k || '');
    }

    /* Tooltip am Zaehler im Kopfblock: WELCHE Pakete hinter der Zahl stehen.
     * "Update nur ueber die Lock-Datei: 1" allein sagt nicht, was zu tun ist –
     * ein Python-Befund hat keine Zeile in der Paketliste, man muesste ihn im
     * zugeklappten Block darunter suchen. Gedeckelt, weil "offen" auf einem
     * Debian-System leicht vierstellig wird; der Rest wird beziffert. */
    var TITEL_MAX_PAKETE = 12;
    function klassePaketeTitel(k) {
        var je = {}, folge = [];
        cveBefunde().forEach(function (b) {
            if (b.klasse !== k) return;
            var name = b.quelle || (b.pakete || [])[0] || '';
            var s = name + ' ' + (b.version || '');
            var e = je[s];
            if (!e) {
                e = je[s] = { name: name, version: b.version || '', fix: '', kennungen: [] };
                folge.push(s);
            }
            if (b.fix && !e.fix) e.fix = b.fix;
            if (b.cve) e.kennungen.push(b.cve);
        });
        if (!folge.length) return '';
        var zeilen = folge.slice(0, TITEL_MAX_PAKETE).map(function (s) {
            var e = je[s];
            return e.name + (e.version ? ' ' + e.version : '')
                + (e.fix ? ' → ' + e.fix : '')
                + ' (' + e.kennungen.join(', ') + ')';
        });
        if (folge.length > TITEL_MAX_PAKETE) {
            zeilen.push(T('pkg.cve_titel_weitere', '… und {n} weitere Pakete')
                .replace('{n}', String(folge.length - TITEL_MAX_PAKETE)));
        }
        return ' title="' + esc(T('pkg.cve_titel_pakete', 'Betroffene Pakete') + ':\n'
            + zeilen.join('\n')) + '"';
    }

    function einstufungText(e) {
        switch (e) {
            case 'unimportant': return T('pkg.cve_e_unimportant', 'unwichtig');
            case 'low': return T('pkg.cve_e_low', 'niedrig');
            case 'medium': return T('pkg.cve_e_medium', 'mittel');
            case 'high': return T('pkg.cve_e_high', 'hoch');
            case 'critical': return T('pkg.cve_e_critical', 'kritisch');
        }
        return T('pkg.cve_e_keine', 'nicht eingestuft');
    }

    /* Bedrohungslage (backend/cve_pruefung, Abschnitt "Bedrohungslage"):
     * b.kev ist ein Objekt (gelistet), false (nicht gelistet) oder null
     * (Katalog nicht verfuegbar). Nur das Objekt zaehlt als "aktiv
     * ausgenutzt" – null ist unbekannt, nicht Entwarnung. */
    function kevAktiv(b) {
        return !!(b && b.kev && typeof b.kev === 'object');
    }

    /** 0.1234 -> "12 %", 0.0123 -> "1,2 %", 0.00043 -> "0,04 %". */
    function prozentText(w) {
        var p = Number(w) * 100;
        if (!isFinite(p)) return '';
        var st = p >= 10 ? 0 : (p >= 1 ? 1 : 2);
        try {
            return p.toLocaleString(undefined, { maximumFractionDigits: st, minimumFractionDigits: 0 }) + ' %';
        } catch (e) { return p.toFixed(st) + ' %'; }
    }

    function epssHat(b) {
        return !!b && typeof b.epss === 'number' && isFinite(b.epss);
    }

    /* EPSS ist eine WELTWEITE Zahl: ob irgendwo Angriffsversuche auf die
     * Kennung beobachtet werden – nicht, ob dieser Server angreifbar ist.
     * Neben "laut Debian unwichtig" las sich "zu 90 %" wie ein Widerspruch
     * (ECHT 2026-12-02, OpenSSH-Luecke nur unter musl ohne PAM). Deshalb
     * nennt der Text "weltweit", und der Tooltip sagt, was der Wert NICHT
     * aussagt. */
    function epssKurz(b) {
        return T('pkg.cve_epss', 'weltweit ausgenutzt: {p} (EPSS)').replace('{p}', prozentText(b.epss));
    }

    /* Debian stuft die Luecke fuer seine Pakete als unwichtig ein – der
     * weltweite Wert sagt dann ueber diesen Server besonders wenig und wird
     * ausgegraut. Gilt nur fuer Debian-Befunde (Einstufung vom Tracker). */
    function epssGedaempft(b) {
        return !!b && b.bereich === 'debian' && b.einstufung === 'unimportant';
    }

    function epssTitel(b) {
        var t = T('pkg.cve_epss_titel', 'Wie wahrscheinlich ist es, dass in den nächsten 30 Tagen irgendwo auf der Welt Angriffsversuche auf diese Lücke beobachtet werden (EPSS)? Ob gerade dieser Server angreifbar ist, sagt der Wert nicht – das hängt davon ab, ob die Voraussetzungen der Lücke hier erfüllt sind (Bauart, Einstellungen, erreichbarer Dienst).');
        if (typeof b.epss_perzentil === 'number' && isFinite(b.epss_perzentil)) {
            // Abgerundet auf eine Stelle: aufgerundet stuende bei 0,996 "hoeher
            // als bei 100 %" da – eine Aussage, die nie stimmen kann.
            var p = Math.floor(b.epss_perzentil * 1000) / 10, pt;
            try { pt = p.toLocaleString(undefined, { maximumFractionDigits: 1 }); } catch (e) { pt = String(p); }
            t += ' ' + T('pkg.cve_epss_perz', 'Der Wert ist höher als bei {p} aller bekannten Lücken.')
                .replace('{p}', pt + ' %');
        }
        if (epssGedaempft(b)) {
            t += ' ' + T('pkg.cve_epss_debian_unwichtig', 'Debian stuft die Lücke für seine Pakete als unwichtig ein – meist, weil die Ausnutzung eine Bauart oder Einstellung voraussetzt, die Debian nicht verwendet. Für diesen Server hat der weltweite Wert deshalb kaum Aussagekraft.');
        }
        return t;
    }

    /* Betroffenheit HIER (backend/betroffenheit.py): was die Luecke auf
     * DIESEM Server erreicht – laufende Programme, Ports, Firewall. Ein
     * Befund ohne Feld (Ergebnis aus einer Pruefung davor) zeigt nichts;
     * "unbekannt" steht nur da, wenn die Pruefung es so gemeldet hat. */
    var HIER_VORGABE = {
        extern: 'Hier: von außen erreichbar – {prog} nimmt Verbindungen an ({ports}), und die Firewall lässt sie von überall zu.',
        netz: 'Hier: im Netz erreichbar – {prog} lauscht auf {ports}; ob die Firewall das zulässt, ließ sich nicht feststellen.',
        eingeschraenkt: 'Hier: nur aus bestimmten Netzen erreichbar – {prog} lauscht auf {ports}, die Firewall lässt nur ausgewählte Absender oder Schnittstellen zu.',
        gesperrt: 'Hier: von außen gesperrt – {prog} lauscht auf {ports}, die Firewall lässt dorthin von außen nichts durch.',
        lokal: 'Hier: in Betrieb, aber nicht über das Netz erreichbar – genutzt von {prog}.',
        ruht: 'Hier: derzeit nicht in Gebrauch – kein laufendes Programm nutzt dieses Paket.',
        kernel: 'Hier: betrifft den laufenden Kernel.',
        unbekannt: 'Hier: nicht ermittelt – die Lage des Servers ließ sich bei der Prüfung nicht lesen.'
    };

    function hierText(b) {
        var h = b && b.hier;
        if (!h || typeof h !== 'object' || !HIER_VORGABE[h.stufe]) return '';
        var progs = (Array.isArray(h.programme) ? h.programme : []).join(', ');
        var t = T('pkg.cve_hier_' + h.stufe, HIER_VORGABE[h.stufe])
            .replace('{prog}', progs || '–')
            .replace('{ports}', (Array.isArray(h.ports) ? h.ports : []).join(', ') || '–');
        // Nur eine mitgeladene Bibliothek des Quellpakets: das ist ein anderer
        // Weg zur Luecke als ein laufendes Programm des Pakets – sagen, nicht verschweigen.
        if (hierUeberBibliothek(h)) {
            t += ' ' + T('pkg.cve_hier_bibliothek', 'Genutzt wird dabei nur eine mitgeladene Datei aus diesem Paket (meist eine Bibliothek desselben Quellpakets) – ob die Lücke dort steckt, steht in ihrer Beschreibung.');
        }
        // Die Zahl als eigener Satz: "sshd (und 30 weitere) nimmt Verbindungen
        // an" las sich, als lauschten alle 31 – die weiteren NUTZEN das Paket nur.
        if (h.weitere > 0 && ['ruht', 'kernel', 'unbekannt'].indexOf(h.stufe) < 0) {
            t += ' ' + T('pkg.cve_hier_weitere', 'Weitere Programme, die das Paket nutzen: {n}.').replace('{n}', String(h.weitere));
        }
        return t;
    }

    function hierUeberBibliothek(h) {
        return h.ueber === 'bibliothek' && ['ruht', 'kernel', 'unbekannt'].indexOf(h.stufe) < 0;
    }

    function hierZeile(b) {
        var t = hierText(b);
        if (!t) return '';
        return '<div class="jv-pkg-cve-hier ist-' + esc(b.hier.stufe)
            + (hierUeberBibliothek(b.hier) ? ' ist-bibliothek' : '') + '" title="'
            + esc(T('pkg.cve_hier_titel', 'Momentaufnahme zum Zeitpunkt der Prüfung: welche laufenden Programme Dateien dieses Pakets nutzen, ob sie auf Netzwerk-Ports lauschen und ob die Firewall diese Ports von außen zulässt. Ob die Voraussetzungen der Lücke (Bauart, Einstellungen) hier erfüllt sind, prüft sie nicht. Programme, die nur kurz laufen (Befehle, zeitgesteuerte Aufgaben), erfasst sie nicht.'))
            + '">' + esc(t) + '</div>';
    }

    /** Ausfuehrliche Zeile zum KEV-Eintrag (Aufnahme, Frist, Ransomware). */
    function kevText(kev) {
        var t = T('pkg.cve_kev_lang', 'Laut CISA wird diese Lücke aktiv ausgenutzt');
        if (kev.seit) t += ' · ' + T('pkg.cve_kev_seit', 'gelistet seit') + ' ' + kev.seit;
        if (kev.frist) t += ' · ' + T('pkg.cve_kev_frist', 'Frist für US-Behörden') + ' ' + kev.frist;
        if (kev.ransomware) t += ' · ' + T('pkg.cve_kev_ransom', 'bei Ransomware-Angriffen genutzt');
        return t;
    }

    /* KEV-Eintrag, den Debian fuer seine Pakete als "unimportant" einstuft.
     * Typischer Fall (ECHT, 2026-11-24): eine OpenSSH-Luecke, die nur unter
     * musl libc ohne PAM greift – CISA listet sie, Debian baut mit glibc und
     * PAM. Ohne Zusatz stand dort dieselbe Alarmmarke wie bei einer Luecke,
     * die den Server wirklich trifft. Die Einstufung stammt nur fuer
     * Debian-Befunde vom Tracker; bei Python/npm/Node gibt es sie nicht. */
    function kevDebianUnwichtig(b) {
        return kevAktiv(b) && b.bereich === 'debian' && b.einstufung === 'unimportant';
    }

    /** Markierung "aktiv ausgenutzt" fuer die uebergebenen KEV-Befunde. Den
     * Zusatz "laut Debian unwichtig" traegt sie nur, wenn ihn ALLE tragen –
     * ein einziger echter Treffer behaelt die volle Marke. */
    function kevChip(befunde) {
        var kev = (befunde || []).filter(kevAktiv);
        var leise = kev.length > 0 && kev.every(kevDebianUnwichtig);
        if (leise) {
            return '<span class="jv-pkg-cve jv-pkg-cve-kev ist-debian-unwichtig ist-klein" title="'
                + esc(T('pkg.cve_kev_debian_unwichtig_titel', 'Steht im Katalog nachweislich ausgenutzter Lücken der US-Behörde CISA (KEV). Debian stuft die Lücke für seine Pakete aber als unwichtig ein – meist, weil die Ausnutzung eine Bauart oder Einstellung voraussetzt, die Debian nicht verwendet. Welche, steht in der Beschreibung der Lücke.'))
                + '">' + esc(T('pkg.cve_kev', 'aktiv ausgenutzt')) + ' · '
                + esc(T('pkg.cve_kev_debian_unwichtig', 'laut Debian unwichtig')) + '</span>';
        }
        return '<span class="jv-pkg-cve jv-pkg-cve-kev ist-klein" title="'
            + esc(T('pkg.cve_kev_titel', 'Steht im Katalog nachweislich ausgenutzter Lücken der US-Behörde CISA (KEV). Für Debian-Pakete gilt bei der automatischen Behebung dann keine Schwelle.'))
            + '">' + esc(T('pkg.cve_kev', 'aktiv ausgenutzt')) + '</span>';
    }

    /* Tooltip an der KEV-Angabe der Kopfzeile: WELCHE Pakete betroffen sind.
     * Je Paket+Version eine Zeile mit den Kennungen; eine laut Debian
     * unwichtige Kennung traegt den Zusatz, damit die davon-Zahl zuzuordnen
     * ist. Gedeckelt wie klassePaketeTitel, der Rest wird beziffert. */
    function kevPaketeTitel(kev) {
        var je = {}, folge = [];
        kev.forEach(function (b) {
            var name = b.quelle || (b.pakete || [])[0] || '';
            var s = name + ' ' + (b.version || '');
            var e = je[s];
            if (!e) {
                e = je[s] = { name: name, version: b.version || '', kennungen: [] };
                folge.push(s);
            }
            if (b.cve) {
                e.kennungen.push(b.cve + (kevDebianUnwichtig(b)
                    ? ' – ' + T('pkg.cve_kev_debian_unwichtig', 'laut Debian unwichtig') : ''));
            }
        });
        var zeilen = folge.slice(0, TITEL_MAX_PAKETE).map(function (s) {
            var e = je[s];
            return e.name + (e.version ? ' ' + e.version : '')
                + (e.kennungen.length ? ' (' + e.kennungen.join(', ') + ')' : '');
        });
        if (folge.length > TITEL_MAX_PAKETE) {
            zeilen.push(T('pkg.cve_titel_weitere', '… und {n} weitere Pakete')
                .replace('{n}', String(folge.length - TITEL_MAX_PAKETE)));
        }
        return T('pkg.cve_titel_pakete', 'Betroffene Pakete') + ':\n' + zeilen.join('\n');
    }

    /** Kopfzeile: Anzahl aktiv ausgenutzter Befunde, davon laut Debian unwichtig. */
    function kevKopf(befunde) {
        var kev = (befunde || []).filter(function (b) {
            return kevAktiv(b) && b.klasse !== 'ausgenommen';
        });
        if (!kev.length) return '';
        var nUnw = kev.filter(kevDebianUnwichtig).length;
        return '<span class="jv-pkg-cve jv-pkg-cve-kev ist-klein'
            + (nUnw === kev.length ? ' ist-debian-unwichtig' : '') + '" title="'
            + esc(kevPaketeTitel(kev)) + '">'
            + esc(T('pkg.cve_kev', 'aktiv ausgenutzt')) + ': ' + kev.length
            + (nUnw ? ' (' + esc(T('pkg.cve_kev_davon_unwichtig', 'davon laut Debian unwichtig: {n}')
                .replace('{n}', String(nUnw))) + ')' : '')
            + '</span>';
    }

    function bereichText(b) {
        switch (b) {
            case 'debian': return T('pkg.cve_ber_debian', 'Debian');
            case 'python': return T('pkg.cve_ber_python', 'Python');
            case 'npm': return T('pkg.cve_ber_npm', 'WhatsApp-Bridge');
            case 'node': return T('pkg.cve_ber_node', 'Node.js');
        }
        return String(b || '');
    }

    /** Markierung in der Spalte „Lücken": dringlichste Klasse + Anzahl. */
    function cveChip(name, info) {
        if (!info) return '';
        var gesehen = cveGesehen();
        var alleGesehen = info.befunde.every(function (b) { return gesehen[b.id]; });
        var nurUnwichtig = info.klasse === 'offen' && info.befunde.every(function (b) {
            return b.einstufung === 'unimportant';
        });
        var stufe = nurUnwichtig || (alleGesehen && info.klasse === 'offen')
            ? 'leise' : info.klasse;
        return '<button type="button" class="jv-pkg-cve jv-pkg-cve-' + esc(stufe)
            + '" data-cve-paket="' + esc(name) + '" title="'
            // Der Tooltip traegt die ausfuehrliche Fassung; die Kurzform passt in die Spalte.
            + esc((info.klasse === 'offen'
                ? T('pkg.cve_k_offen_lang', 'Debian hat für diese Version noch keine Behebung veröffentlicht')
                : klasseText(info.klasse)) + ' – ' + T('pkg.cve_details', 'Details anzeigen'))
            + '">' + esc(klasseText(info.klasse)) + ' · ' + info.befunde.length + '</button>'
            // Eine aktiv ausgenutzte Luecke darf in der Spalte nicht hinter der
            // Klasse verschwinden – auch nicht, wenn alles "gesehen" ist.
            + (info.befunde.some(kevAktiv) ? ' ' + kevChip(info.befunde) : '');
    }

    function trackerLink(cve) {
        // Nur CVE-Kennungen verlinken – eine OSV-/GHSA-Kennung kennt der Tracker nicht.
        if (!/^CVE-\d{4}-\d+$/.test(cve || '')) return esc(cve);
        return '<a href="https://security-tracker.debian.org/tracker/' + esc(cve)
            + '" target="_blank" rel="noopener noreferrer">' + esc(cve) + '</a>';
    }

    /* Node.js-Luecken fuehrt der Debian-Tracker fuer DIESES Paket nicht (er
     * kennt nur Debians nodejs) – verlinkt wird die Meldung von Node.js. */
    function befundLink(b) {
        if (b.bereich === 'node') {
            if (!/^https:\/\/nodejs\.org\//.test(b.ref || '')) return esc(b.cve);
            return '<a href="' + esc(b.ref) + '" target="_blank" rel="noopener noreferrer">' + esc(b.cve) + '</a>';
        }
        return trackerLink(b.cve);
    }

    /* Art der Nicht-Meldung (nodsa_grund) + Begruendung (nodsa). Ein frueher
     * gespeichertes Ergebnis trug die Art IM Textfeld – das wird erkannt,
     * bis die naechste Pruefung es neu schreibt. */
    function nodsaText(b) {
        var text = String(b.nodsa || '');
        var grund = String(b.nodsa_grund || '');
        if (!grund && (text === 'ignored' || text === 'postponed')) { grund = text; text = ''; }
        var art;
        if (grund === 'ignored') art = T('pkg.cve_nodsa_ignored', 'Debian behebt das in dieser Version nicht');
        else if (grund === 'postponed') art = T('pkg.cve_nodsa_postponed', 'Debian hat die Behebung verschoben');
        else if (text) art = T('pkg.cve_nodsa', 'Debian behebt ohne Sicherheitsmeldung');
        else return '';
        return text ? art + ': ' + text : art;
    }

    /** [{version, releases}] -> „in anderen Debian-Versionen behoben: forky, sid 26.01 · …". */
    function anderswoText(liste) {
        if (!Array.isArray(liste) || !liste.length) return '';
        return T('pkg.cve_anderswo', 'in anderen Debian-Versionen behoben') + ': '
            + liste.map(function (g) {
                return (g.releases || []).join(', ') + ' ' + g.version;
            }).join(' · ');
    }

    function befundZeilen(befunde, q) {
        var gesehen = cveGesehen();
        var rang = function (b) { return CVE_RANG[b.klasse] != null ? CVE_RANG[b.klasse] : 9; };
        // Innerhalb einer Klasse: aktiv ausgenutzt zuerst, dann nach EPSS –
        // die Klasse sagt, WAS zu tun ist, die Bedrohungslage, was ZUERST.
        var dring = function (b) { return (kevAktiv(b) ? 2 : 0) + (epssHat(b) ? b.epss : 0); };
        return befunde.slice().sort(function (a, b) {
            return rang(a) - rang(b) || dring(b) - dring(a)
                || String(a.cve).localeCompare(String(b.cve));
        }).map(function (b) {
            var zusatz = [];
            if (kevAktiv(b)) zusatz.push(kevText(b.kev));
            if (b.fix) zusatz.push(T('pkg.cve_fix', 'behoben in') + ' ' + b.fix);
            if (b.kandidat && b.klasse !== 'offen') zusatz.push(T('pkg.cve_kand', 'verfügbar') + ' ' + b.kandidat);
            if (b.klasse === 'behebbar' && b.bereich === 'debian') {
                zusatz.push(b.aus_sicherheitsquelle ? T('pkg.cve_q_sich', 'aus der Sicherheitsquelle')
                                                    : T('pkg.cve_q_reg', 'nur in der regulären Quelle'));
            }
            if (b.klasse === 'behebbar' && b.aus_fremdquelle) {
                zusatz.push(T('pkg.cve_q_fremd', 'aus einer Paketquelle außerhalb von Debian – nur über „Jetzt aktualisieren“'));
            }
            if (b.fix_andere) {
                zusatz.push(T('pkg.cve_fix_andere', 'behoben in anderen Hauptversionen') + ': ' + b.fix_andere);
            }
            if (b.klasse === 'lock') {
                zusatz.push(T('pkg.cve_lock_hinweis', 'Dieser Server folgt der Lock-Datei des Repositorys und hebt Python-Pakete nicht selbst – behoben wird über eine neue Lock-Datei.'));
            }
            // Der Lock-Weg erreicht dieses Paket NICHT – es steht nicht in der
            // Lock-Datei. Den Unterschied muss die Zeile nennen, sonst schickt
            // sie den Administrator auf einen Weg, der nichts aendert.
            // Die Klasse heisst "in KEINER Lock" – weder Kern- noch
            // Skill-Lock (abhaengigkeiten.lock_fuehrt mit_skills=True). Beide
            // Wege sind echte Wege, seit der Skill-Nachzieher auch veraltete
            // Lock-Pakete hebt (lock_offen, 2026-11-06); vorher waere "nimm es
            // in eine Lock auf" ein Rat gewesen, der sich erledigt anfuehlt und
            // nichts behebt.
            if (b.klasse === 'nicht_in_lock') {
                zusatz.push(T('pkg.cve_nicht_in_lock_hinweis', 'Dieses Paket steht in keiner Lock-Datei – es kommt als Abhängigkeit eines Skills herein, der keine eigene Lock-Datei hat. Dieser Server bewegt es deshalb nicht von selbst: es muss von Hand aktualisiert werden, oder der Skill bekommt eine Lock-Datei.'));
            }
            if (b.zwischenrelease) zusatz.push(T('pkg.cve_spu', 'Behebung fürs nächste Debian-Zwischenrelease eingeplant'));
            var nd = nodsaText(b);
            if (nd) zusatz.push(nd);
            var aw = anderswoText(b.anderswo);
            if (aw) zusatz.push(aw);
            var kl = (gesehen[b.id] ? ['ist-gesehen'] : [])
                .concat(q && befundTrifft(b, q) ? ['ist-treffer'] : []);
            return '<li class="' + kl.join(' ') + '">'
                + '<span class="jv-pkg-cve-id">' + befundLink(b) + '</span> '
                + '<span class="jv-pkg-cve jv-pkg-cve-' + esc(b.klasse) + ' ist-klein">'
                + esc(klasseText(b.klasse)) + '</span> '
                + (kevAktiv(b) ? kevChip([b]) + ' ' : '')
                + '<span class="jv-pkg-cve-e">' + esc(einstufungText(b.einstufung)) + '</span>'
                + (epssHat(b) ? ' <span class="jv-pkg-cve-e jv-pkg-cve-epss' + (epssGedaempft(b) ? ' ist-gedaempft' : '')
                    + '" title="' + esc(epssTitel(b)) + '">· ' + esc(epssKurz(b)) + '</span>' : '')
                + (b.veroeffentlicht ? ' <span class="jv-pkg-cve-e">· '
                    + esc(T('pkg.cve_veroeff', 'veröffentlicht') + ' ' + b.veroeffentlicht) + '</span>' : '')
                + (gesehen[b.id] ? ' <span class="jv-pkg-cve-e">· ' + esc(T('pkg.cve_gesehen', 'gesehen')) + '</span>' : '')
                + hierZeile(b)
                + (zusatz.length ? '<div class="jv-pkg-cve-z">' + esc(zusatz.join(' · ')) + '</div>' : '')
                + (b.text ? '<div class="jv-pkg-cve-t">' + esc(b.text) + '</div>' : '')
                + '</li>';
        }).join('');
    }

    /* Filter der Paketliste – EINE Stelle fuer beide Haekchen. „Noch nicht
     * gesehen" heisst dasselbe wie im Zaehler darueber (quittierbareIds):
     * ein Befund, den man als gesehen markieren kann und noch nicht hat. */
    function paketGezeigt(info) {
        if (_nurLuecken && !info) return false;
        if (_nurUngesehen && !(info && quittierbareIds(info.befunde).length)) return false;
        return true;
    }

    /** Befunde ohne Paketzeile (Python, npm, Node.js ohne Paket) unter denselben Filtern. */
    function andereGezeigt(befunde) {
        if (!_nurUngesehen) return befunde;
        var ids = {};
        quittierbareIds(befunde).forEach(function (id) { ids[id] = true; });
        return befunde.filter(function (b) { return ids[b.id]; });
    }

    function quittierbareIds(befunde) {
        var gesehen = cveGesehen();
        return befunde.filter(function (b) { return b.quittierbar && !gesehen[b.id]; })
                      .map(function (b) { return b.id; });
    }

    /** Kopfblock: Stand der Pruefung, Zaehler, Knoepfe. */
    function cveBlock() {
        if (!_cve) {
            return '<div class="jv-pkg-cvebar"><span class="jv-pkg-cve-st">'
                + '<span class="jv-pkg-spin" aria-hidden="true"></span>'
                + esc(T('pkg.cve_laedt', 'Sicherheitslücken werden geladen …')) + '</span></div>';
        }
        var erg = _cve.ergebnis;
        var plan = _cve.plan || {};
        var teile = [];
        if (_cve.laeuft) {
            teile.push('<span class="jv-pkg-spin" aria-hidden="true"></span>'
                + esc(T('pkg.cve_laeuft', 'Prüfung läuft …'))
                + (_cve.schritt === 'beheben' ? ' (' + esc(T('pkg.cve_schritt_beheben', 'Pakete werden aktualisiert')) + ')' : ''));
        } else if (!erg) {
            teile.push(esc(T('pkg.cve_nie', 'Noch nicht auf Sicherheitslücken geprüft.')));
        } else if (erg.ok === false) {
            teile.push('<span class="jv-pkg-cve-fehler">' + esc(erg.fehler || '') + '</span>');
        } else {
            var z = erg.zaehler || {};
            var unges = quittierbareIds(cveBefunde()).length;
            teile.push(esc(T('pkg.cve_stand', 'Geprüft {zeit}').replace('{zeit}', zeitpunkt(erg.erzeugt_am))));
            CVE_KLASSEN.forEach(function (k) {
                if (z[k]) teile.push('<span class="jv-pkg-cve jv-pkg-cve-' + k + ' ist-klein"'
                    + klassePaketeTitel(k) + '>'
                    + esc(klasseText(k)) + ': ' + z[k] + '</span>');
            });
            if (!CVE_KLASSEN.some(function (k) { return z[k]; })) {
                teile.push(esc(T('pkg.cve_keine', 'keine bekannten Lücken')));
            }
            var kopfKev = kevKopf(cveBefunde());
            if (kopfKev) teile.push(kopfKev);
            if (unges) teile.push(esc(T('pkg.cve_neu', '{n} noch nicht gesehen').replace('{n}', String(unges))));
            // Was NICHT geprueft wurde, steht da – sonst saehe es wie "keine Luecken" aus.
            var ber = erg.bereiche || {};
            ['debian', 'python', 'npm', 'node'].forEach(function (k) {
                var b = ber[k];
                if (b && !b.geprueft) {
                    teile.push(esc(bereichText(k) + ': '
                        + T('pkg.cve_nicht', 'nicht geprüft') + (b.grund ? ' (' + b.grund + ')' : '')));
                } else if (b && b.hinweis) {
                    // Geprueft, aber mit Einschraenkung (gespeicherter Stand,
                    // nicht auswertbare Eintraege, Release-Plan fehlt).
                    teile.push(esc(bereichText(k) + ': ' + b.hinweis));
                }
            });
            if (ber.debian && ber.debian.tracker_hinweis) teile.push(esc(ber.debian.tracker_hinweis));
            // Bedrohungslage: fehlt eine Quelle, steht es da – ohne KEV hiesse
            // "keine Markierung" sonst "nicht ausgenutzt". Ein aelteres
            // Ergebnis ohne das Feld sagt nichts (es wurde nie eingeordnet).
            var bed = erg.bedrohung;
            if (bed) {
                [['kev', T('pkg.cve_q_kev', 'CISA KEV')], ['epss', T('pkg.cve_q_epss', 'EPSS')]].forEach(function (q) {
                    var i = bed[q[0]] || {};
                    if (i.ok === false) {
                        teile.push(esc(q[1] + ': ' + T('pkg.cve_q_fehlt', 'nicht verfügbar – Befunde ohne diese Einordnung')
                            + (i.hinweis ? ' (' + i.hinweis + ')' : '')));
                    } else if (i.hinweis) {
                        teile.push(esc(q[1] + ': ' + i.hinweis));
                    }
                });
            }
            // Pakete aus Fremdquellen (z. B. NodeSource) kennt der Debian-Tracker
            // nicht – sie werden genannt, damit "keine Markierung" nicht wie
            // "keine Luecken" aussieht.
            if (ber.debian && ber.debian.fremd && ber.debian.fremd.length) {
                teile.push(esc(T('pkg.cve_fremd', 'Nicht über Debian prüfbar (andere Paketquelle)')
                    + ': ' + ber.debian.fremd.join(', ')));
            }
            // Ergebnis einer Behebung bleibt stehen, bis die naechste Pruefung
            // laeuft – ein Fehler darf nicht von selbst verschwinden (Register).
            var beh = erg.behebung;
            if (beh) {
                var inst = [], fehl = [];
                (beh.debian || []).forEach(function (r) {
                    (r.installiert || []).forEach(function (i) { inst.push(i.paket + ' ' + i.auf); });
                    if (r.fehler) fehl.push(r.fehler);
                    Object.keys(r.uebersprungen || {}).forEach(function (n) {
                        fehl.push(n + ': ' + r.uebersprungen[n]);
                    });
                });
                var py = (beh.python && beh.python.geaendert) || [];
                if (beh.python && beh.python.fehler) fehl.push('Python: ' + beh.python.fehler);
                teile.push('<span class="jv-pkg-cve-beh">' + esc(
                    T('pkg.cve_behoben', 'Aktualisiert: {n} Debian- und {p} Python-Pakete')
                        .replace('{n}', String(inst.length)).replace('{p}', String(py.length)))
                    + (inst.length ? ' (' + esc(inst.join(', ')) + ')' : '') + '</span>');
                if (fehl.length) teile.push('<span class="jv-pkg-cve-fehler">' + esc(fehl.join(' · ')) + '</span>');
            }
            if (ber.debian && ber.debian.neustart_noetig) {
                teile.push(esc(T('pkg.cve_reboot', 'Das System meldet: Neustart erforderlich')));
            }
        }
        var knoepfe = '<button type="button" class="jv-pkg-cve-btn" data-cve-aktion="pruefen"'
            + (_cve.laeuft ? ' disabled' : '') + '>' + esc(T('pkg.cve_pruefen', 'Auf Sicherheitslücken prüfen')) + '</button>';
        var nDeb = (plan.debian || []).length;
        if (!_cve.laeuft && (nDeb || plan.python || plan.index)) {
            knoepfe += '<button type="button" class="jv-pkg-cve-btn ist-haupt" data-cve-aktion="beheben">'
                + esc(T('pkg.cve_beheben', 'Behebbare jetzt beheben')
                      + (nDeb ? ' (' + nDeb + ')' : '')) + '</button>';
        }
        if (!_cve.laeuft && erg && quittierbareIds(cveBefunde()).length) {
            knoepfe += '<button type="button" class="jv-pkg-cve-btn" data-cve-aktion="alle_gesehen">'
                + esc(T('pkg.cve_alle_gesehen', 'Alle ohne Abhilfe als gesehen markieren')) + '</button>';
        }
        var filter = '<label class="jv-pkg-cve-filter"><input type="checkbox" id="jv-pkg-nurluecken"'
            + (_nurLuecken ? ' checked' : '') + '> ' + esc(T('pkg.cve_filter', 'Nur betroffene Pakete')) + '</label>';
        // Nur anbieten, wenn es etwas zu filtern gibt – ein gesetztes Haekchen
        // bleibt aber stehen, sonst liesse es sich nach dem Markieren nicht
        // mehr abwaehlen.
        if (erg && (quittierbareIds(cveBefunde()).length || _nurUngesehen)) {
            filter += '<label class="jv-pkg-cve-filter"><input type="checkbox" id="jv-pkg-nurungesehen"'
                + (_nurUngesehen ? ' checked' : '') + '> '
                + esc(T('pkg.cve_filter_neu', 'Nur noch nicht gesehene')) + '</label>';
        }
        // Python-, npm- und Node.js-Befunde ohne Paket haben keine Zeile in der Liste.
        var andere = andereGezeigt(cveBefunde().filter(function (b) { return !inPaketliste(b); }))
            .filter(function (b) { return andereTrifft(b, _suche); });
        // Bewertete Funde (pip_audit_ausnahmen.txt) gesondert nennen – sonst
        // sieht eine abgeschlossene Bewertung aus wie ein offener Alarm.
        var bewertet = andere.filter(function (b) { return b.klasse === 'ausgenommen'; }).length;
        var andereBlock = andere.length
            // Unter dem Filter und waehrend einer Suche aufgeklappt: sonst saehe man eine leere
            // Tabelle, waehrend die Treffer zugeklappt darunter liegen.
            ? '<details class="jv-pkg-cve-andere"' + (_nurUngesehen || _suche ? ' open' : '') + '><summary>'
              + esc(T('pkg.cve_andere', 'Python, npm und Node.js: {n} Lücken').replace('{n}', String(andere.length))
                    + (bewertet ? ' ' + T('pkg.cve_andere_bew', '(davon {b} bewertet)').replace('{b}', String(bewertet)) : ''))
              + '</summary><ul class="jv-pkg-cve-liste">' + andere.map(function (b) {
                  return befundZeilen([b], _suche).replace('<li', '<li data-quelle="' + esc(b.bereich + ':' + b.quelle) + '"')
                      .replace('<span class="jv-pkg-cve-id">', '<span class="jv-pkg-cve-id">'
                               + esc(bereichText(b.bereich) + ' ' + b.quelle + ' ' + b.version) + ' – ');
              }).join('') + '</ul></details>'
            : '';
        return '<div class="jv-pkg-cvebar"><div class="jv-pkg-cve-st">' + teile.join(' · ') + '</div>'
            + '<div class="jv-pkg-cve-knoepfe">' + knoepfe + filter + '</div>'
            + (_cveMeldung ? '<div class="jv-pkg-cve-meldung">' + esc(_cveMeldung) + '</div>' : '')
            + andereBlock + '</div>';
    }

    function cvePost(pfad, daten) {
        return fetch(pfad, { method: 'POST',
            headers: { 'Authorization': 'Bearer ' + token(), 'Content-Type': 'application/json' },
            body: JSON.stringify(daten || {}) })
            .then(function (r) {
                return r.json().catch(function () { return {}; })
                    .then(function (d) { return { ok: r.ok, d: d }; });
            });
    }

    /* „Jetzt aktualisieren" je Quellpaket (Detailzeile). Nur, wenn das letzte
     * Ergebnis fuer dieses Quellpaket ein Update fuehrt – dieselbe Auswahl
     * trifft der Server (cve_pruefung.einzeln_pakete) noch einmal selbst. */
    function einzelBefunde(quelle) {
        return cveBefunde().filter(function (b) {
            return inPaketliste(b) && b.quelle === quelle && b.klasse === 'behebbar';
        });
    }

    function einzelKnopf(befunde) {
        if (_cve && _cve.laeuft) return '';
        var quellen = {};
        befunde.forEach(function (b) {
            if (inPaketliste(b) && b.klasse === 'behebbar' && (b.beheben_mit || []).length) quellen[b.quelle] = true;
        });
        return Object.keys(quellen).map(function (q) {
            return '<button type="button" class="jv-pkg-cve-btn ist-haupt" data-cve-aktion="einzeln"'
                + ' data-cve-quelle="' + esc(q) + '">'
                + esc(T('pkg.cve_einzeln', 'Jetzt aktualisieren') + (Object.keys(quellen).length > 1 ? ' (' + q + ')' : ''))
                + '</button> ';
        }).join('');
    }

    function cveEinzeln(quelle) {
        var bef = einzelBefunde(quelle);
        var pakete = {}, regulaer = false, fremd = false;
        bef.forEach(function (b) {
            (b.beheben_mit || []).forEach(function (n) { pakete[n] = true; });
            if (b.aus_fremdquelle) fremd = true;
            else if (!b.aus_sicherheitsquelle) regulaer = true;
        });
        var namen = Object.keys(pakete).sort();
        if (!namen.length) return;
        var text = T('pkg.cve_einzeln_frage', '{quelle} jetzt aktualisieren?').replace('{quelle}', quelle)
            + '\n\n' + namen.join(', ')
            + '\n' + T('pkg.cve_kand', 'verfügbar') + ': ' + (bef[0] && bef[0].kandidat || '')
            + '\n' + (fremd ? T('pkg.cve_q_fremd_kurz', 'aus einer Paketquelle außerhalb von Debian')
                       : regulaer ? T('pkg.cve_q_reg', 'nur in der regulären Quelle')
                                  : T('pkg.cve_q_sich', 'aus der Sicherheitsquelle'))
            + '\n\n' + T('pkg.cve_frage_grenzen', 'Es werden keine Pakete entfernt und der Server startet nicht neu.')
            + (bef.some(function (b) { return b.bereich === 'node'; })
                ? '\n' + T('pkg.cve_node_neustart', 'Laufende Node.js-Dienste (etwa die WhatsApp-Bridge) nutzen die neue Fassung erst nach ihrem Neustart.')
                : '');
        if (!window.confirm(text)) return;
        _cveMeldung = '';
        cvePost('/api/system/cve/einzeln', { quelle: quelle }).then(function (a) {
            if (!a.ok) _cveMeldung = (a.d && (a.d.error || a.d.detail)) || T('pkg.cve_err', 'Die Prüfung konnte nicht gestartet werden.');
            cveLaden();
        }).catch(function () {
            _cveMeldung = T('pkg.err_net', 'Der Server war nicht erreichbar.');
            if (_bericht) zeichnen();
        });
    }

    function cveAktion(art, paket, quelle) {
        if (art === 'einzeln') { cveEinzeln(quelle); return; }
        if (art === 'pruefen' || art === 'beheben') {
            if (art === 'beheben') {
                var plan = (_cve && _cve.plan) || {};
                var text = T('pkg.cve_frage', 'Diese Pakete jetzt aktualisieren?') + '\n\n'
                    + (plan.debian || []).join(', ')
                    + (plan.python ? '\n' + T('pkg.cve_frage_py', 'Dazu Python-Pakete mit bekannter Behebung (der Dienst startet danach neu).') : '')
                    + (plan.index ? '\n' + T('pkg.cve_frage_idx', 'Vorher wird der Paketindex aktualisiert.') : '')
                    + '\n\n' + T('pkg.cve_frage_grenzen', 'Es werden keine Pakete entfernt und der Server startet nicht neu.');
                if (!window.confirm(text)) return;
            }
            _cveMeldung = '';
            cvePost('/api/system/cve/pruefen', { beheben: art === 'beheben' }).then(function (a) {
                if (!a.ok) _cveMeldung = (a.d && a.d.error) || T('pkg.cve_err', 'Die Prüfung konnte nicht gestartet werden.');
                cveLaden();
            }).catch(function () {
                _cveMeldung = T('pkg.err_net', 'Der Server war nicht erreichbar.');
                if (_bericht) zeichnen();
            });
            return;
        }
        var ids = art === 'alle_gesehen' ? null
            : quittierbareIds((cveJePaket()[paket] || { befunde: [] }).befunde);
        cvePost('/api/system/cve/quittieren', ids ? { ids: ids } : { alle: true }).then(function (a) {
            if (!a.ok) _cveMeldung = (a.d && a.d.detail) || T('pkg.cve_err_q', 'Markieren fehlgeschlagen.');
            cveLaden();
        });
    }

    function zeitpunkt(iso) {
        try {
            return new Date(iso).toLocaleString(undefined,
                { day: '2-digit', month: '2-digit', year: 'numeric',
                  hour: '2-digit', minute: '2-digit' });
        } catch (e) { return String(iso || ''); }
    }

    /* Download aus dem BEREITS GELADENEN Bericht (Blob), nicht ueber einen
     * zweiten Abruf.
     *
     * Der Grund ist nicht Sparsamkeit: ein `<a href>` kann keinen
     * Authorization-Header setzen, der Link braeuchte also `?token=` – und
     * damit stuende das Sitzungstoken in der Adresszeile, im Verlauf und in
     * jedem Proxy-Log. Der Blob umgeht das vollstaendig. Ausgeliefert wird
     * exakt das, was die API geliefert hat. */
    function herunterladen() {
        if (!_bericht) return;
        var name = 'pakete_' + (_bericht.host || 'host').replace(/[^A-Za-z0-9_-]/g, '')
            + '_' + new Date().toISOString().slice(0, 19).replace(/[-:]/g, '').replace('T', '_')
            + '.json';
        var url = '';
        try {
            var blob = new Blob([JSON.stringify(_bericht, null, 2)],
                                { type: 'application/json' });
            url = URL.createObjectURL(blob);
            var a = document.createElement('a');
            a.href = url; a.download = name;
            document.body.appendChild(a);
            a.click();
            a.parentNode.removeChild(a);
        } catch (e) { /* kein Download moeglich - der Kasten bleibt stehen */ }
        // Erst nach dem Klick freigeben, sonst ist der Blob schon weg.
        if (url) setTimeout(function () { URL.revokeObjectURL(url); }, 30000);
    }

    /* ── Start ─────────────────────────────────────────────────────────── */

    var _lauf = null;

    function pruefe() {
        if (_lauf) return _lauf.then(function (an) { zeige(an); return an; });
        var t = token();
        if (!t) { zeige(false); return Promise.resolve(false); }
        _lauf = fetch('/api/me', { headers: { 'Authorization': 'Bearer ' + t } })
            .then(function (r) { return r.ok ? r.json() : null; })
            .then(function (d) {
                _admin = !!(d && d.is_admin);
                zeige(_admin);
                _cveBadge = (d && d.cve_badge) || null;
                badgeMalen();
                if (_admin && !_badgeTimer) _badgeTimer = setInterval(badgeHolen, BADGE_MS);
                return _admin;
            })
            // Kein Zustandswechsel bei Netzfehler: ohne belegten Admin-Status
            // entsteht der Knopf gar nicht erst.
            .catch(function () { return false; });
        return _lauf;
    }

    window.JarvisSysPackages = { pruefe: pruefe, oeffnen: oeffnen,
                                 schliessen: schliessen,
                                 klasseText: klasseText, bereichText: bereichText,
                                 // Zahnrad-Badge: direkt auf die betroffenen Pakete
                                 oeffnenLuecken: function () {
                                     if (offen()) schliessen();
                                     oeffnen({ nurLuecken: true });
                                 } };

    // Ein vorgebauter Knopf (kopfzeile.js, gemerkter Admin-Stand) ist schon
    // sichtbar, bevor /api/me antwortet – er muss SOFORT klickbar sein, auch
    // wenn der Abruf danach scheitert (dort wird `zeige` nie gerufen).
    function start() {
        var b = knopf();
        if (b) verdrahten(b);
        pruefe();
    }
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', start);
    } else {
        start();
    }

    // Der Kasten wird gerendert und steht nicht im Markup – `applyLang()`
    // erreicht ihn nicht. Neu zeichnen, NICHT neu abrufen.
    window.addEventListener('jarvis-lang-changed', function () {
        var b = knopf();
        if (b) {
            b.title = T('pkg.btn', 'Installierte Pakete');
            b.setAttribute('aria-label', b.title);
        }
        if (offen() && _bericht) zeichnen();
        badgeMalen();
    });
})();
