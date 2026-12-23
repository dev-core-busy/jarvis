/* ═══════════════════════════════════════════════════════════════════
   Branding / White-Label
   ───────────────────────────────────────────────────────────────────
   Wendet ein optionales Firmen-Branding (Name, Farben, Logo) zur
   Laufzeit an – ohne die HTML/CSS-Dateien zu verändern. Ist der
   Branding-Skill deaktiviert, liefert /api/branding {active:false} und
   das Standard-Jarvis-Design bleibt unangetastet.

   Eingebunden in index.html, chat.html und userchat.html.
   Der Admin-Teil (Einstellungs-Tab) initialisiert sich nur dort, wo
   das Tab-Markup vorhanden ist (index.html).
   ═══════════════════════════════════════════════════════════════════ */
(function () {
    'use strict';

    var CACHE_KEY = 'jarvis_branding_cache';

    // Zuletzt angewendetes Branding (fuer Theme-Wechsel + dynamische Avatare)
    var _current = null;

    // Aktueller Modus: Hell, wenn body.light gesetzt ist
    function currentIsLight() {
        return !!(document.body && document.body.classList.contains('light'));
    }

    // Theme-aufgeloeste Farben: Akzent markenweit (aus Dark), bg/text je Modus
    // mit Fallback auf die Dunkel-Werte.
    function effectiveColors(b, isLight) {
        var d = b.colors || {};
        if (!isLight) return d;
        var l = b.colors_light || {};
        return {
            accent: d.accent,
            accent_hover: d.accent_hover,
            bg_primary: l.bg_primary || d.bg_primary,
            bg_secondary: l.bg_secondary || d.bg_secondary,
            text_primary: l.text_primary || d.text_primary
        };
    }

    // Theme-aufgeloeste Logo-URL (Hell faellt auf Dunkel zurueck)
    function effectiveLogoUrl(b, isLight) {
        if (isLight) return b.logo_url_light || b.logo_url || '';
        return b.logo_url || '';
    }

    // Theme-aufgeloeste Namens-/Schriftzug-Logo-URL (ersetzt den Marken-Namen
    // durch ein Bild; Hell faellt auf Dunkel zurueck).
    function effectiveNameLogoUrl(b, isLight) {
        if (isLight) return b.name_logo_url_light || b.name_logo_url || '';
        return b.name_logo_url || '';
    }

    // ── Favicon (Browser-Tab-Icon) markensensitiv ──────────────────
    // Original-Favicon (Standard-Jarvis) wird gemerkt, damit resetBranding()
    // es exakt wiederherstellen kann.
    var _origFavicon = null;

    function faviconEl() {
        var el = document.querySelector('link[rel~="icon"]');
        if (!el) {
            el = document.createElement('link');
            el.rel = 'icon';
            document.head.appendChild(el);
        }
        return el;
    }

    // Erzeugt im Buchstaben-Modus ein Favicon (runder Akzent-Kreis + Initiale)
    function letterFavicon(letter, accent) {
        try {
            var size = 64;
            var cv = document.createElement('canvas');
            cv.width = size; cv.height = size;
            var ctx = cv.getContext('2d');
            ctx.fillStyle = accent || '#6366f1';
            ctx.beginPath();
            ctx.arc(size / 2, size / 2, size / 2, 0, Math.PI * 2);
            ctx.fill();
            ctx.fillStyle = '#ffffff';
            ctx.font = 'bold 38px system-ui, Arial, sans-serif';
            ctx.textAlign = 'center';
            ctx.textBaseline = 'middle';
            ctx.fillText((letter || 'J').slice(0, 1).toUpperCase(), size / 2, size / 2 + 2);
            return cv.toDataURL('image/png');
        } catch (e) { return null; }
    }

    // Setzt das Favicon passend zum Branding (Bild-Logo bzw. Buchstaben-Icon).
    // Dedup ueber einen billigen Schluessel ZUERST – das teure Canvas/toDataURL
    // im Buchstaben-Modus wird nur bei tatsaechlicher Aenderung erzeugt
    // (applyBranding laeuft mehrfach: Cache, Fetch, setTimeout, load, themechange).
    function applyFavicon(b, logoUrl) {
        var key, type = 'image/png';
        if (b.logo_mode === 'image' && logoUrl) {
            key = 'img:' + logoUrl;
            if (/\.svg($|\?)/i.test(logoUrl)) type = 'image/svg+xml';
        } else if (b.core_letter) {
            key = 'ltr:' + b.core_letter + ':' + ((b.colors || {}).accent || '');
        } else {
            return;
        }
        var el = faviconEl();
        if (_origFavicon === null) _origFavicon = el.getAttribute('href') || '';
        if (el._brandKey === key) return; // unveraendert – kein Neu-Rendern
        var href = (b.logo_mode === 'image') ? logoUrl
            : letterFavicon(b.core_letter, (b.colors || {}).accent);
        if (!href) return;
        el._brandKey = key;
        el.setAttribute('type', type);
        el.setAttribute('href', href);
    }

    // Stellt das Standard-Jarvis-Favicon wieder her
    function resetFavicon() {
        if (_origFavicon === null) return;
        var el = faviconEl();
        el.setAttribute('type', 'image/png');
        if (_origFavicon) el.setAttribute('href', _origFavicon);
        else el.removeAttribute('href'); // es gab original kein Favicon
        el._brandKey = '';
        _origFavicon = null;
    }

    // ── Hilfsfunktionen ─────────────────────────────────────────────
    function hexToRgba(hex, alpha) {
        if (!hex) return null;
        var m = /^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(hex.trim());
        if (!m) return null;
        var r = parseInt(m[1], 16), g = parseInt(m[2], 16), b = parseInt(m[3], 16);
        return 'rgba(' + r + ', ' + g + ', ' + b + ', ' + alpha + ')';
    }

    // Liefert {r,g,b} aus einem Hex-Wert (oder null).
    function hexToRgb(hex) {
        if (!hex) return null;
        var m = /^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(hex.trim());
        if (!m) return null;
        return { r: parseInt(m[1], 16), g: parseInt(m[2], 16), b: parseInt(m[3], 16) };
    }

    // Konfig-Schlüssel → CSS-Variable(n)
    function applyColors(colors) {
        if (!colors) return;
        // Auf <body> setzen (nicht <html>), damit Branding-Farben auch das
        // body.light-Theme ueberschreiben (Inline gewinnt gegen Klassen-Regel).
        var root = (document.body || document.documentElement).style;
        if (colors.accent) {
            root.setProperty('--accent', colors.accent);
            var glow = hexToRgba(colors.accent, 0.4);
            var light = hexToRgba(colors.accent, 0.1);
            if (glow) root.setProperty('--accent-glow', glow);
            if (light) root.setProperty('--accent-light', light);
            // RGB-Tripel + abgeleitete Varianten, damit auch Toenungen
            // (Bubbles, Hover, Verlaeufe) der Markenfarbe folgen.
            var c = hexToRgb(colors.accent);
            if (c) {
                root.setProperty('--accent-rgb', c.r + ', ' + c.g + ', ' + c.b);
                var dark = function (v) { return Math.round(v * 0.78); };
                root.setProperty('--accent-dark', 'rgb(' + dark(c.r) + ', ' + dark(c.g) + ', ' + dark(c.b) + ')');
                if (!colors.accent_hover) {
                    var lite = function (v) { return Math.min(255, Math.round(v + (255 - v) * 0.25)); };
                    root.setProperty('--accent-hover', 'rgb(' + lite(c.r) + ', ' + lite(c.g) + ', ' + lite(c.b) + ')');
                }
            }
        }
        if (colors.accent_hover) root.setProperty('--accent-hover', colors.accent_hover);
        if (colors.bg_primary) root.setProperty('--bg-primary', colors.bg_primary);
        if (colors.bg_secondary) root.setProperty('--bg-secondary', colors.bg_secondary);
        if (colors.text_primary) root.setProperty('--text-primary', colors.text_primary);
    }

    // Setzt den Text reiner Marken-Labels (nicht über i18n gesteuert).
    // Originaltexte werden in data-brand-orig gemerkt, damit resetBranding()
    // beim Deaktivieren des Skills exakt den Ausgangszustand wiederherstellt.
    // skipVisualName: true, wenn ein Namens-Logo (Bild) die sichtbaren
    // Marken-Namen ersetzt – dann hier NICHT den Text setzen (das uebernimmt
    // applyNameLogo). Seitentitel/Placeholder/Begruessung nutzen weiter den Text.
    function setBrandLabels(name, skipVisualName) {
        if (!name) return;
        if (!skipVisualName) {
            // .topbar-title bewusst NICHT branden: dort steht der Seitenname
            // (Chat / Benutzerchat). Marke bleibt via Avatar-Logo, Farben und
            // Login-/Header-Titel erhalten.
            ['.login-title', '.header-title'].forEach(function (sel) {
                document.querySelectorAll(sel).forEach(function (el) {
                    if (el.dataset.brandOrig === undefined) el.dataset.brandOrig = el.textContent;
                    el.textContent = name;
                });
            });
        }
        // Seitentitel + Begrüßungs-/Hinweistexte: 'Jarvis' → Firmenname
        if (document.title) {
            if (window.__brandOrigTitle === undefined) window.__brandOrigTitle = document.title;
            document.title = document.title.replace(/jarvis/ig, name);
        }
        document.querySelectorAll('[placeholder]').forEach(function (el) {
            if (/jarvis/i.test(el.placeholder)) {
                if (el.dataset.brandOrigPh === undefined) el.dataset.brandOrigPh = el.placeholder;
                // tabfill: nein – schreibt einen VORHANDENEN Platzhalter um, setzt keinen neuen
                el.placeholder = el.placeholder.replace(/jarvis/ig, name);
            }
        });
        // Begrüßungszeilen werden NICHT hier (Firmenname) gebrandet, sondern in
        // applyAssistantName() mit dem separaten Assistenten-Namen.
        // Produkt-/Seitenname (z.B. /support, /portal): 'Jarvis' → Firmenname
        if (!skipVisualName) {
            document.querySelectorAll('.brand-app-name').forEach(function (el) {
                if (/jarvis/i.test(el.textContent)) {
                    if (el.dataset.brandOrig === undefined) el.dataset.brandOrig = el.textContent;
                    el.textContent = el.textContent.replace(/jarvis/ig, name);
                }
            });
        }
    }

    // Marken-Namen (Topbar/Header/Login/Seitenname) durch ein Schriftzug-Logo
    // (Bild) ersetzen. Ohne URL bleibt der Text-Name (via setBrandLabels).
    var NAME_LABEL_SELECTOR = '.login-title, .header-title, .brand-app-name';
    function applyNameLogo(b, url) {
        if (!url) return;
        document.querySelectorAll(NAME_LABEL_SELECTOR).forEach(function (el) {
            // Sub-Zeile auf /portal ('Wähle einen Bereich') nicht ersetzen
            if (el.classList.contains('brand-app-name-sub')) return;
            var existing = el.querySelector('img.brand-name-logo');
            if (existing && existing.getAttribute('src') === url) return;
            if (el.dataset.brandOrig === undefined) el.dataset.brandOrig = el.textContent;
            el.innerHTML = '';
            var img = document.createElement('img');
            img.src = url;
            img.alt = b.company_name || '';
            img.className = 'brand-name-logo';
            img.style.height = '1.4em';
            img.style.width = 'auto';
            img.style.maxWidth = '240px';
            img.style.objectFit = 'contain';
            img.style.verticalAlign = 'middle';
            img.style.display = 'inline-block';
            el.appendChild(img);
        });
    }

    // Macht jegliches angewandte Branding rueckgaengig → Standard-Jarvis-Design.
    // Wird bei /api/branding active:false und beim Deaktivieren des Skills gerufen.
    function resetBranding() {
        _current = null;
        window.brandAssistantName = '';   // TTS-Vorschau nutzt wieder 'Jarvis'
        // 1) Inline-CSS-Variablen entfernen (Themes/Defaults greifen wieder)
        var root = (document.body || document.documentElement).style;
        ['--accent', '--accent-glow', '--accent-light', '--accent-rgb',
         '--accent-dark', '--accent-hover', '--bg-primary', '--bg-secondary',
         '--text-primary'].forEach(function (p) { root.removeProperty(p); });
        // 2) Marken-Labels wiederherstellen
        document.querySelectorAll('[data-brand-orig]').forEach(function (el) {
            el.textContent = el.dataset.brandOrig;
            delete el.dataset.brandOrig;
        });
        document.querySelectorAll('[data-brand-orig-ph]').forEach(function (el) {
            // tabfill: nein – stellt den vorgefundenen Platzhalter wieder her
            el.placeholder = el.dataset.brandOrigPh;
            delete el.dataset.brandOrigPh;
        });
        if (window.__brandOrigTitle !== undefined) {
            document.title = window.__brandOrigTitle;
            window.__brandOrigTitle = undefined;
        }
        // 3) Logos/Avatare auf das Standard-'J' zuruecksetzen
        document.querySelectorAll(AVATAR_SELECTOR).forEach(function (core) {
            core.classList.remove('branding-logo-img');
            core._brandedUrl = '';
            core.style.background = '';
            core.textContent = 'J';
        });
        // 4) Favicon auf Standard-Jarvis zuruecksetzen
        resetFavicon();
        // 5) Portal-Animation ausblenden/entfernen
        var animWrap = document.getElementById('brand-portal-anim');
        if (animWrap) {
            var av = document.getElementById('brand-portal-video');
            if (av) { av.removeAttribute('src'); av._brandedSrc = ''; try { av.load(); } catch (e) {} }
            animWrap.style.display = 'none';
        }
        // 6) Kontakt-/Infozeile auf die eingebauten Defaults zuruecksetzen
        applyPortalContact(null);
    }

    // Alle runden „J"-Logo-/Avatar-Elemente, die gebrandet werden sollen
    // (Header-Ringe, Login-/Topbar-Avatare, User-Chat-Avatare und die
    // dynamischen Chat-Bubble-Avatare des Agent-Logs).
    // Nur „Jarvis/Marken"-Kreise branden – NICHT die per-Benutzer-Avatare
    // (.uc-avatar in /userchat zeigen User-Initialen, kein Firmenlogo).
    var AVATAR_SELECTOR = '.logo-core, .logo-mini-ring, .jv-bubble-avatar, ' +
                          '.msg-avatar, .topbar-avatar, .login-avatar';

    // Brandet ein einzelnes Kreis-Element (Bild oder Buchstabe)
    function brandOne(core, b, logoUrl) {
        if (b.logo_mode === 'image' && logoUrl) {
            if (core._brandedUrl === logoUrl) return; // schon gesetzt
            core._brandedUrl = logoUrl;
            // Neutraler (weisser) Hintergrund statt Akzent-Gradient – sonst
            // verschwindet ein Logo in Markenfarbe (z.B. rotes Logo auf rotem
            // Avatar). Markenlogos sind auf Weiss ausgelegt. NUR fuer die flachen
            // Avatar-Kreise – die Header-Ring-Kerne haben ihr eigenes Design.
            var isRingCore = core.classList.contains('logo-core') ||
                             core.classList.contains('logo-mini-core');
            var img = document.createElement('img');
            img.alt = b.company_name || 'Logo';
            img.style.width = '100%';
            img.style.height = '100%';
            img.style.objectFit = 'contain';
            img.style.borderRadius = '50%';
            // Bild erst NACH erfolgreichem Laden einwechseln – sonst ist der
            // Kreis fuer die Ladedauer leer (z.B. wenn der Server gerade eine
            // laengere Anfrage abarbeitet) bzw. bleibt bei veraltetem
            // localStorage-Cache/404 dauerhaft ohne Logo.
            img.onload = function () {
                if (core._brandedUrl !== logoUrl) return; // inzwischen gewechselt/zurueckgesetzt
                core.innerHTML = '';
                core.classList.add('branding-logo-img');
                if (!isRingCore) core.style.background = '#fff';
                core.appendChild(img);
            };
            img.onerror = function () {
                if (core._brandedUrl === logoUrl) core._brandedUrl = ''; // Retry beim naechsten apply
            };
            img.src = logoUrl;
        } else if (b.core_letter) {
            core.classList.remove('branding-logo-img');
            core._brandedUrl = '';
            core.style.background = '';   // Gradient/Standard wiederherstellen
            core.textContent = b.core_letter.slice(0, 2);
        }
    }

    // Ersetzt alle runden Logo-/Avatar-Elemente (Buchstabe oder Bild)
    function applyLogo(b, logoUrl) {
        document.querySelectorAll(AVATAR_SELECTOR).forEach(function (core) {
            brandOne(core, b, logoUrl);
        });
    }

    // Brandet ein einzelnes, dynamisch erzeugtes Avatar-Element.
    // Wird aus app.js beim Erstellen eines Chat-Bubble-Avatars aufgerufen.
    function brandAvatar(el) {
        if (!el || !_current || !_current.active) return;
        brandOne(el, _current, effectiveLogoUrl(_current, currentIsLight()));
    }

    // Portal-Animation (nur auf Seiten mit #brand-portal-anim, z.B. /portal):
    // Setzt die Videoquelle und blendet den Container ein, wenn ein Branding-
    // Video hinterlegt ist – sonst bleibt er ausgeblendet.
    function applyPortalVideo(b) {
        var wrap = document.getElementById('brand-portal-anim');
        if (!wrap) return;
        var vid = document.getElementById('brand-portal-video');
        var url = (b && b.active && b.portal_video_url) ? b.portal_video_url : '';
        if (url && vid) {
            if (vid._brandedSrc !== url) {
                vid._brandedSrc = url;
                vid.src = url;
                try { vid.play(); } catch (e) { /* Autoplay ggf. blockiert */ }
            }
            wrap.style.display = '';
        } else {
            if (vid) { vid.removeAttribute('src'); vid._brandedSrc = ''; try { vid.load(); } catch (e) {} }
            wrap.style.display = 'none';
        }
    }

    // ── Kontakt-/Infozeile (#pt-contact): Portal und alle Kachel-Seiten ──
    // Das Markup baut fusszeile.js (muss VOR diesem Skript eingebunden sein).
    // Ohne aktives Branding gelten die eingebauten Defaults (Info-Text via
    // i18n, Telefon leer, E-Mail dev-core@web.de). Bei aktivem Branding
    // zaehlen ausschliesslich die gepflegten Werte – leere Felder werden
    // ausgeblendet (White-Label ohne Kontaktangabe).
    var CONTACT_DEFAULT_EMAIL = 'dev-core@web.de';

    // Info-Text setzen: Ein eigener Branding-Text verliert sein data-i18n
    // (sonst wuerde der naechste Sprachwechsel ihn mit dem Default-Text
    // ueberschreiben); beim Zuruecksetzen wird das Attribut wiederhergestellt
    // und der uebersetzte Default erneut angewendet.
    function setContactInfo(el, text) {
        if (text) {
            if (el.dataset.i18n) { el.dataset.brandI18n = el.dataset.i18n; el.removeAttribute('data-i18n'); }
            el.textContent = text;
        } else {
            if (el.dataset.brandI18n) { el.setAttribute('data-i18n', el.dataset.brandI18n); delete el.dataset.brandI18n; }
            if (el.dataset.i18n && window.t) el.textContent = window.t(el.dataset.i18n);
        }
    }

    function applyPortalContact(b) {
        var wrap = document.getElementById('pt-contact');
        if (!wrap) return; // Seite ohne Kontaktzeile
        var active = !!(b && b.active);
        var info = active ? (b.contact_info || '') : '';   // '' = i18n-Default
        var phone = active ? (b.contact_phone || '') : '';
        var email = active ? (b.contact_email || '') : CONTACT_DEFAULT_EMAIL;

        var infoEl = document.getElementById('pt-contact-info');
        var infoShown = false;
        if (infoEl) {
            setContactInfo(infoEl, info);
            // Bei aktivem Branding ohne Info-Text die Zeile nicht mit dem
            // Jarvis-Default fuellen, sondern den Info-Teil ausblenden.
            infoShown = !active || !!info;
            infoEl.classList.toggle('hidden', !infoShown);
        }
        var pEl = document.getElementById('pt-contact-phone');
        var pLink = document.getElementById('pt-contact-phone-link');
        if (pEl && pLink) {
            if (phone) { pLink.textContent = phone; pLink.href = 'tel:' + phone.replace(/[^+\d]/g, ''); }
            pEl.classList.toggle('hidden', !phone);
        }
        var eEl = document.getElementById('pt-contact-email');
        var eLink = document.getElementById('pt-contact-email-link');
        if (eEl && eLink) {
            if (email) { eLink.textContent = email; eLink.href = 'mailto:' + email; }
            eEl.classList.toggle('hidden', !email);
        }
        // Benutzerhandbuch-Link hinter der E-Mail (nur bei aktivem Branding
        // mit gepflegter URL; Link-Text kommt aus i18n)
        var manual = active ? (b.manual_url || '') : '';
        var mEl = document.getElementById('pt-contact-manual');
        var mLink = document.getElementById('pt-contact-manual-link');
        if (mEl && mLink) {
            if (manual) mLink.href = manual;
            mEl.classList.toggle('hidden', !manual);
        }
        // Trennpunkte nur zwischen sichtbaren Teilen anzeigen
        var pSep = document.getElementById('pt-contact-phone-sep');
        if (pSep) pSep.classList.toggle('hidden', !(phone && infoShown));
        var eSep = document.getElementById('pt-contact-email-sep');
        if (eSep) eSep.classList.toggle('hidden', !(email && (infoShown || phone)));
        var mSep = document.getElementById('pt-contact-manual-sep');
        if (mSep) mSep.classList.toggle('hidden', !(manual && (infoShown || phone || email)));
    }

    // Adresse eines Absatzes im Benutzerhandbuch. Confluence bildet die
    // Sprungmarke aus Seitentitel (ohne Leerzeichen) und Ueberschrift; der Titel
    // steht am Ende der Seitenadresse. Fuehrt der Link woanders hin (etwa auf ein
    // PDF), bleibt die Marke wirkungslos und das Handbuch oeffnet am Anfang.
    // Nur http(s): der Wert ist eine freie Eingabe im Branding.
    function handbuchAdresse(roh, abschnitt) {
        var u;
        try { u = new URL(String(roh || '').trim()); } catch (e) { return ''; }
        if (u.protocol !== 'https:' && u.protocol !== 'http:') return '';
        var titel = u.pathname.replace(/\/+$/, '').split('/').pop() || '';
        try { titel = decodeURIComponent(titel); } catch (e) { /* roh lassen */ }
        if (abschnitt) u.hash = titel.replace(/[+\s]/g, '') + '-' + abschnitt.replace(/\s/g, '');
        return u.href;
    }

    // "Hilfe"-Knoepfe (`data-handbuch="<Ueberschrift>"`): sichtbar nur, wenn ein
    // Handbuch hinterlegt ist – sonst fuehrten sie ins Leere. Unabhaengig davon,
    // ob das Branding eingeschaltet ist.
    function applyHandbuchHilfe(b) {
        var roh = (b && b.manual_url) || '';
        document.querySelectorAll('a[data-handbuch]').forEach(function (a) {
            var ziel = handbuchAdresse(roh, a.getAttribute('data-handbuch'));
            if (ziel) a.href = ziel; else a.removeAttribute('href');
            a.classList.toggle('hidden', !ziel);
        });
    }

    // Assistenten-Name fuer die Begruessungen. Dieselbe Regel wie markeName():
    // eingetragener Name, sonst "Jarvis" – KEIN Rueckfall auf den Firmennamen
    // (Vorgabe des Nutzers 2026-11-02). Leer heisst hier "nichts ersetzen",
    // denn die Begruessung traegt "Jarvis" bereits.
    function assistantNameOf(b) {
        return ((b && b.assistant_name) || '').trim();
    }

    // Ersetzt 'Jarvis' in den sichtbaren Begruessungszeilen durch den
    // Assistenten-Namen (nicht den Firmennamen). Best-effort: applyLang setzt
    // die data-i18n-Zeile bei Sprachwechsel ggf. neu -> applyBranding laeuft
    // erneut (setTimeout/load/themechange).
    function applyAssistantName(b) {
        var name = assistantNameOf(b);
        if (!name) return;
        ['.log-welcome p', '[data-i18n="chat.greeting"]'].forEach(function (sel) {
            document.querySelectorAll(sel).forEach(function (el) {
                if (/jarvis/i.test(el.textContent)) {
                    if (el.dataset.brandOrig === undefined) el.dataset.brandOrig = el.textContent;
                    el.textContent = el.textContent.replace(/jarvis/ig, name);
                }
            });
        });
    }

    // ── Marken-Platzhalter {marke} in Fliesstext ────────────────────────────
    // WARUM ES DAS BRAUCHT: setBrandLabels() ersetzt "Jarvis" nur in
    // `.brand-app-name`, im Seitentitel und in Platzhalter-Attributen. Text, den
    // `applyLang()` aus i18n.js per textContent/innerHTML setzt, erreicht es
    // NICHT – dort bliebe "Jarvis" stehen und ein White-Label-System verriete
    // das Produkt dahinter. Die Loesung fuer Begruessungen (applyAssistantName)
    // haengt an festen Selektoren und skaliert nicht.
    //
    // Deshalb: i18n-Texte schreiben `{marke}`, und dieser Durchlauf setzt den
    // Namen ein – zentral, damit es nicht jede Seite einzeln loesen muss.
    //
    // Reihenfolge wie im Backend (`mail_accounts.kategorie_name`):
    // Assistenten-Name → Firmenname → "Jarvis".
    // AUSSCHLIESSLICH der Assistenten-Name aus dem Branding (Vorgabe des
    // Nutzers). KEIN Rueckfall auf den Firmennamen: das Feld heisst "Name des
    // Assistenten" und ist genau dafuer da – der Firmenname ist das Unternehmen,
    // nicht der Assistent.
    function markeName() {
        var b = _current;
        if (b && b.active) {
            var n = (b.assistant_name || '').trim();
            if (n) return n;
        }
        return 'Jarvis';
    }

    // Slug-Form der Marke fuer Dateinamen, Umgebungsvariablen und
    // Schluessel-Praefixe: "Contoso AG" -> "contoso" bzw. "CONTOSO". Ein Leerzeichen
    // oder Umlaut im Dateinamen waere unbrauchbar, deshalb nur a-z0-9 und nur
    // das erste Wort.
    function markeSlug(gross) {
        var s = markeName().toLowerCase()
            .replace(/ä/g, 'ae').replace(/ö/g, 'oe').replace(/ü/g, 'ue').replace(/ß/g, 'ss')
            .replace(/[^a-z0-9]+/g, ' ').trim().split(' ')[0] || 'jarvis';
        return gross ? s.toUpperCase() : s;
    }

    // ⚠ DER ROHTEXT MUSS GEMERKT WERDEN. Der erste Durchlauf laeuft, BEVOR
    // /api/branding geantwortet hat – ohne Marke ersetzt er {marke} durch
    // "Jarvis", und danach gibt es keinen Platzhalter mehr, den der spaetere
    // Durchlauf korrigieren koennte. Das Ergebnis waere ein gebrandetes System,
    // in dem trotzdem "Jarvis" steht (vom Test gefunden, nicht vom Lesen).
    // Deshalb: Fundstellen samt Rohtext merken und bei JEDEM Durchlauf neu aus
    // dem Rohtext setzen.
    var _markeText = [];   // [{ k: Textknoten, roh: string }]
    var _markeAttr = [];   // [{ el, attr, roh }]

    function markeEinsetzen() {
        var name = markeName();
        // Drei Platzhalter: {marke} = Anzeigename, {marke_slug} = klein und
        // dateinamentauglich, {MARKE} = gross (Umgebungsvariablen).
        // {adresse} = die ECHTE Adresse DIESER Installation. Gehoert streng
        // genommen nicht zum Branding, aber in denselben Durchlauf: es ist
        // dieselbe Klasse "installationsabhaengiger Text", und ein zweiter
        // TreeWalker mit eigenem Rohtext-Gedaechtnis waere Doppelarbeit.
        // Ein Beispiel wie "https://dein-server.firma.de" waere Arbeit, die der
        // Benutzer heraussuchen muss – der Browser kennt die Adresse laengst.
        // location.origin ist im Normalfall "https://host" – aber NICHT immer:
        // bei einer lokalen Datei steht dort "file://", in einem abgeschotteten
        // iframe "null". Beides als Adresse hinzuschreiben waere Unsinn.
        function eigeneAdresse() {
            var o = (location.origin || '');
            if (/^https?:\/\/.+/.test(o)) return o;
            if (location.hostname) return 'https://' + location.hostname;
            return '<Adresse dieser Installation>';
        }

        function fuellen(s) {
            return s.split('{marke_slug}').join(markeSlug(false))
                    .split('{MARKE}').join(markeSlug(true))
                    .split('{marke}').join(name)
                    .split('{adresse}').join(eigeneAdresse());
        }
        // 1. Bekannte Fundstellen neu setzen (korrigiert einen zu fruehen Lauf).
        _markeText = _markeText.filter(function (e) {
            if (!e.k || !e.k.parentNode) return false;      // Knoten ist weg
            e.k.nodeValue = fuellen(e.roh);
            return true;
        });
        _markeAttr = _markeAttr.filter(function (e) {
            if (!e.el || !e.el.isConnected) return false;
            e.el.setAttribute(e.attr, fuellen(e.roh));
            return true;
        });
        // 2. Neue Fundstellen aufnehmen (i18n rendert Texte spaeter nach).
        var lauf;
        try {
            lauf = document.createTreeWalker(document.body, 4 /* SHOW_TEXT */, null);
        } catch (e) { return; }
        var neu = [];
        var k;
        while ((k = lauf.nextNode())) {
            if (k.nodeValue && /\{marke(_slug)?\}|\{MARKE\}|\{adresse\}/.test(k.nodeValue)) neu.push(k);
        }
        neu.forEach(function (k) {
            _markeText.push({ k: k, roh: k.nodeValue });
            k.nodeValue = fuellen(k.nodeValue);
        });
        ['title', 'aria-label', 'placeholder'].forEach(function (attr) {
            document.querySelectorAll('[' + attr + '*="{marke}"]').forEach(function (el) {
                var roh = el.getAttribute(attr);
                _markeAttr.push({ el: el, attr: attr, roh: roh });
                el.setAttribute(attr, fuellen(roh));
            });
        });
    }

    function applyBranding(b) {
        if (!b || !b.active) return;
        _current = b;
        var isLight = currentIsLight();
        applyColors(effectiveColors(b, isLight));
        var nlu = effectiveNameLogoUrl(b, isLight);
        setBrandLabels(b.company_name, !!nlu);
        applyAssistantName(b);
        // Fuer nicht-DOM-Texte (z.B. TTS-Vorschau in chat.js/app.js) bereitstellen
        window.brandAssistantName = assistantNameOf(b);
        markeEinsetzen();
        var lu = effectiveLogoUrl(b, isLight);
        applyLogo(b, lu);
        applyNameLogo(b, nlu);
        applyFavicon(b, lu);
        applyPortalVideo(b);
        applyPortalContact(b);
    }

    // ── Laufzeit: Branding laden & anwenden ─────────────────────────
    // 1) Cache sofort anwenden (vermeidet Aufblitzen des Standard-Designs)
    try {
        var cached = JSON.parse(localStorage.getItem(CACHE_KEY) || 'null');
        if (cached && cached.active) {
            _current = cached;
            var _il = currentIsLight();
            applyColors(effectiveColors(cached, _il));
            var _lu = effectiveLogoUrl(cached, _il);
            applyLogo(cached, _lu);
            applyFavicon(cached, _lu);
        }
    } catch (e) { /* ignorieren */ }

    function refreshBranding() {
        fetch('/api/branding')
            .then(function (r) { return r.json(); })
            .then(function (b) {
                try { localStorage.setItem(CACHE_KEY, JSON.stringify(b)); } catch (e) {}
                applyHandbuchHilfe(b);
                if (!b || !b.active) {
                    // Skill deaktiviert → Cache leeren UND angewandtes Branding
                    // vollstaendig zuruecksetzen (Standard-Jarvis-Design).
                    try { localStorage.removeItem(CACHE_KEY); } catch (e) {}
                    resetBranding();
                    return;
                }
                applyBranding(b);
                // Nach i18n-/Spät-Renderern erneut anwenden
                setTimeout(function () { applyBranding(b); }, 400);
                window.addEventListener('load', function () { applyBranding(b); });
            })
            .catch(function () { /* offline o.ä. – Standard belassen */ });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', refreshBranding);
    } else {
        refreshBranding();
    }

    // {marke} MUSS auch ohne Branding aufgeloest werden – refreshBranding()
    // bricht bei inaktivem Skill vorzeitig ab, und ein roher Platzhalter in der
    // Oberflaeche waere schlimmer als "Jarvis".
    function markeStart() { try { markeEinsetzen(); } catch (e) { /* egal */ } }
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', markeStart);
    } else {
        markeStart();
    }
    // applyLang() setzt data-i18n-Texte NEU und bringt den Platzhalter damit
    // zurueck – nach jedem Sprachlauf erneut einsetzen. (Das Ereignis feuert bei
    // JEDEM applyLang-Aufruf, nicht nur bei einem echten Wechsel; der Durchlauf
    // ist idempotent und ohne Treffer praktisch kostenlos.)
    window.addEventListener('jarvis-lang-changed', markeStart);

    // ── Und bei JEDER DOM-Aenderung (2026-08-31) ────────────────────────────
    // WARUM DAS NOETIG IST: die beiden Ausloeser oben decken nur Text ab, der
    // beim Laden oder bei einem Sprachlauf im DOM steht. Ein Hinweis, den ein
    // Modul SPAETER rendert (Meldung, nachgeladene Karte, aufgeklappter
    // Abschnitt), traegt den Platzhalter dann WOERTLICH – "{marke}" mitten im
    // Text, und niemand sieht warum.
    //
    // Damit hing es an einer Frage, die man je Text einzeln nachsehen musste:
    // "steht der im Markup oder rendert ihn JS?" Genau das ist der Grund, warum
    // 30 i18n-Texte weiter hart "Jarvis" schrieben, statt den Platzhalter zu
    // benutzen. Mit dem Beobachter ist die Frage weg: {marke} wirkt im DOM,
    // unabhaengig davon, WANN der Text dort landet.
    //
    // Gedrosselt ueber requestAnimationFrame: markeEinsetzen() laeuft sonst je
    // eingefuegtem Knoten, und das sind beim Zeichnen einer Liste hunderte.
    // Der Durchlauf ist idempotent und ohne Treffer praktisch kostenlos (ein
    // TreeWalker ueber den Body), aber nicht kostenlos genug fuer jeden Knoten.
    (function markeBeobachten() {
        if (typeof MutationObserver !== 'function') return;   // sehr alte Browser
        var PLATZ = /\{marke(_slug)?\}|\{MARKE\}|\{adresse\}/;
        var geplant = false;

        // ⚠ OHNE DIESEN FILTER LAEUFT DAS ENDLOS. markeEinsetzen() SCHREIBT
        // Textknoten (es setzt die bekannten Fundstellen bei jedem Durchlauf neu
        // aus dem Rohtext) – jede dieser Zuweisungen ist selbst eine
        // characterData-Aenderung und wuerde den naechsten Durchlauf ausloesen.
        // Ein Zaehler oder ein „ich war das"-Flag hilft nicht: der Rueckruf
        // kommt als Mikrotask, also NACH dem synchronen Lauf, das Flag steht
        // dann wieder auf false.
        //
        // Der Filter loest das an der Sache: eigene Schreibvorgaenge ERSETZEN
        // Platzhalter, sie erzeugen keine. Geplant wird nur, wenn in der
        // Aenderung wirklich ein Platzhalter steckt.
        function betrifftUns(saetze) {
            for (var i = 0; i < saetze.length; i++) {
                var r = saetze[i];
                if (r.type === 'characterData') {
                    if (r.target && PLATZ.test(r.target.nodeValue || '')) return true;
                    continue;
                }
                for (var j = 0; j < r.addedNodes.length; j++) {
                    var n = r.addedNodes[j];
                    var t = (n.nodeType === 3 ? n.nodeValue : n.textContent) || '';
                    if (PLATZ.test(t)) return true;
                }
            }
            return false;
        }

        function spaeter(saetze) {
            if (geplant || !betrifftUns(saetze)) return;
            geplant = true;
            var lauf = function () { geplant = false; markeStart(); };
            if (typeof requestAnimationFrame === 'function') requestAnimationFrame(lauf);
            else setTimeout(lauf, 16);
        }
        function start() {
            if (!document.body) return;
            // Nur Struktur und Textinhalte – Attribute lassen wir aus: der
            // Durchlauf setzt selbst title/aria-label/placeholder und wuerde
            // sich sonst beobachten.
            new MutationObserver(spaeter).observe(document.body, {
                childList: true, subtree: true, characterData: true
            });
        }
        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', start);
        } else {
            start();
        }
    })();

    window.refreshBranding = refreshBranding;
    // Marken-Name fuer Nicht-DOM-Texte (Meldungen, die JS selbst zusammenbaut).
    window.jarvisMarke = markeName;
    // Branding auf DYNAMISCH neu gerenderte Inhalte erneut anwenden (z.B. neue
    // Chat-Begruessung bei "Neuer Chat"), ohne erneuten Netz-Abruf.
    window.applyBrandingNow = function () {
        if (_current && _current.active) applyBranding(_current);
    };
    window.resetBranding = resetBranding;
    window.brandAvatar = brandAvatar;

    // Bei Hell/Dunkel-Wechsel das passende Farb-/Logo-Set neu anwenden
    document.addEventListener('jarvis:themechange', function () {
        if (_current && _current.active) applyBranding(_current);
    });

    // ═══════════════════════════════════════════════════════════════
    //  Admin-Teil: Einstellungs-Tab (nur auf index.html vorhanden)
    // ═══════════════════════════════════════════════════════════════
    function token() { return window.JarvisSitzung.token(); }

    var DEFAULTS = {
        accent: '#6366f1', accent_hover: '#818cf8',
        bg_primary: '#0a0e17', bg_secondary: '#111827',
        text_primary: '#f8fafc',
        // Hell-Modus-Defaults (entsprechen body.light in style.css)
        bg_primary_light: '#f4f5f7', bg_secondary_light: '#ffffff',
        text_primary_light: '#1a2233'
    };

    var BrandingAdmin = {
        _logoUrl: '',
        _logoUrlLight: '',
        init: function () {
            var tab = document.getElementById('settings-tab-branding');
            if (!tab || tab._brInit) return;
            tab._brInit = true;
            var saveBtn = document.getElementById('br-save');
            if (saveBtn) saveBtn.addEventListener('click', this.save.bind(this));
            var logoInput = document.getElementById('br-logo-file');
            if (logoInput) logoInput.addEventListener('change', function (ev) { BrandingAdmin.uploadLogo(ev, 'dark', 'compact'); });
            var logoDel = document.getElementById('br-logo-del');
            if (logoDel) logoDel.addEventListener('click', function () { BrandingAdmin.deleteLogo('dark', 'compact'); });
            var logoInputL = document.getElementById('br-logo-file-light');
            if (logoInputL) logoInputL.addEventListener('change', function (ev) { BrandingAdmin.uploadLogo(ev, 'light', 'compact'); });
            var logoDelL = document.getElementById('br-logo-del-light');
            if (logoDelL) logoDelL.addEventListener('click', function () { BrandingAdmin.deleteLogo('light', 'compact'); });
            // Namens-/Schriftzug-Logo (ersetzt den Firmennamen-Text durch ein Bild)
            var nameInput = document.getElementById('br-name-logo-file');
            if (nameInput) nameInput.addEventListener('change', function (ev) { BrandingAdmin.uploadLogo(ev, 'dark', 'name'); });
            var nameDel = document.getElementById('br-name-logo-del');
            if (nameDel) nameDel.addEventListener('click', function () { BrandingAdmin.deleteLogo('dark', 'name'); });
            var nameInputL = document.getElementById('br-name-logo-file-light');
            if (nameInputL) nameInputL.addEventListener('change', function (ev) { BrandingAdmin.uploadLogo(ev, 'light', 'name'); });
            var nameDelL = document.getElementById('br-name-logo-del-light');
            if (nameDelL) nameDelL.addEventListener('click', function () { BrandingAdmin.deleteLogo('light', 'name'); });
            var vidInput = document.getElementById('br-portal-video-file');
            if (vidInput) vidInput.addEventListener('change', function (ev) { BrandingAdmin.uploadPortalVideo(ev); });
            var vidDel = document.getElementById('br-portal-video-del');
            if (vidDel) vidDel.addEventListener('click', function () { BrandingAdmin.deletePortalVideo(); });
            var tplInput = document.getElementById('br-pptx-file');
            if (tplInput) tplInput.addEventListener('change', function (ev) { BrandingAdmin.uploadPptxTemplate(ev); });
            var tplRegen = document.getElementById('br-pptx-regen');
            if (tplRegen) tplRegen.addEventListener('click', function () { BrandingAdmin.regeneratePptxTemplate(); });
            var docInput = document.getElementById('br-docx-file');
            if (docInput) docInput.addEventListener('change', function (ev) { BrandingAdmin.uploadTemplate('docx', ev); });
            var docRegen = document.getElementById('br-docx-regen');
            if (docRegen) docRegen.addEventListener('click', function () { BrandingAdmin.regenerateTemplate('docx'); });
            var fontInput = document.getElementById('br-font-file');
            if (fontInput) fontInput.addEventListener('change', function (ev) { BrandingAdmin.uploadFont(ev); });
            // Live-Vorschau bei Farb-/Text-/Logo-Änderung
            ['br-accent', 'br-accent-hover', 'br-bg-primary', 'br-bg-secondary', 'br-text-primary',
             'br-bg-primary-light', 'br-bg-secondary-light', 'br-text-primary-light',
             'br-name', 'br-assistant-name', 'br-letter',
             'br-contact-info', 'br-contact-phone', 'br-contact-email', 'br-manual-url']
                .forEach(function (id) {
                    var el = document.getElementById(id);
                    if (el) el.addEventListener('input', function () { BrandingAdmin.preview(); });
                });
            document.querySelectorAll('input[name="br-logo-mode"]').forEach(function (r) {
                r.addEventListener('change', function () { BrandingAdmin.preview(); });
            });
            this.load();
        },
        _val: function (id, def) {
            var el = document.getElementById(id);
            return (el && el.value) ? el.value : (def || '');
        },
        _set: function (id, v) { var el = document.getElementById(id); if (el) el.value = v; },
        load: function () {
            fetch('/api/skills/branding/config', { headers: { 'Authorization': 'Bearer ' + token() } })
                .then(function (r) { return r.json(); })
                .then(function (d) {
                    var c = (d && d.config) || {};
                    var col = c.colors || {};
                    var colL = c.colors_light || {};
                    BrandingAdmin._set('br-name', c.company_name || '');
                    BrandingAdmin._set('br-assistant-name', c.assistant_name || '');
                    BrandingAdmin._set('br-letter', c.core_letter || '');
                    BrandingAdmin._set('br-contact-info', c.contact_info || '');
                    BrandingAdmin._set('br-contact-phone', c.contact_phone || '');
                    BrandingAdmin._set('br-contact-email', c.contact_email || '');
                    BrandingAdmin._set('br-manual-url', c.manual_url || '');
                    BrandingAdmin._set('br-accent', col.accent || DEFAULTS.accent);
                    BrandingAdmin._set('br-accent-hover', col.accent_hover || DEFAULTS.accent_hover);
                    BrandingAdmin._set('br-bg-primary', col.bg_primary || DEFAULTS.bg_primary);
                    BrandingAdmin._set('br-bg-secondary', col.bg_secondary || DEFAULTS.bg_secondary);
                    BrandingAdmin._set('br-text-primary', col.text_primary || DEFAULTS.text_primary);
                    BrandingAdmin._set('br-bg-primary-light', colL.bg_primary || DEFAULTS.bg_primary_light);
                    BrandingAdmin._set('br-bg-secondary-light', colL.bg_secondary || DEFAULTS.bg_secondary_light);
                    BrandingAdmin._set('br-text-primary-light', colL.text_primary || DEFAULTS.text_primary_light);
                    var mode = c.logo_mode || 'letter';
                    var radio = document.querySelector('input[name="br-logo-mode"][value="' + mode + '"]');
                    if (radio) radio.checked = true;
                    BrandingAdmin.refreshLogoPreview();
                })
                .catch(function () {});
            // Vorlagen kommen aus einem anderen Endpunkt (sie liegen nicht in
            // der Skill-Config) – unabhaengig laden, damit ein Fehler dort die
            // Farbfelder nicht leer laesst.
            this.loadPptxTemplates();
            this.loadTemplates('docx');
            this.loadFonts();
        },
        refreshLogoPreview: function () {
            fetch('/api/branding')
                .then(function (r) { return r.json(); })
                .then(function (b) {
                    b = b || {};
                    var img = document.getElementById('br-logo-preview');
                    if (img) {
                        if (b.logo_url) { img.src = b.logo_url; img.style.display = ''; BrandingAdmin._logoUrl = b.logo_url; }
                        else { img.style.display = 'none'; BrandingAdmin._logoUrl = ''; }
                    }
                    var imgL = document.getElementById('br-logo-preview-light');
                    if (imgL) {
                        if (b.logo_url_light) { imgL.src = b.logo_url_light; imgL.style.display = ''; BrandingAdmin._logoUrlLight = b.logo_url_light; }
                        else { imgL.style.display = 'none'; BrandingAdmin._logoUrlLight = ''; }
                    }
                    var nimg = document.getElementById('br-name-logo-preview');
                    if (nimg) {
                        if (b.name_logo_url) { nimg.src = b.name_logo_url; nimg.style.display = ''; }
                        else { nimg.removeAttribute('src'); nimg.style.display = 'none'; }
                    }
                    var nimgL = document.getElementById('br-name-logo-preview-light');
                    if (nimgL) {
                        if (b.name_logo_url_light) { nimgL.src = b.name_logo_url_light; nimgL.style.display = ''; }
                        else { nimgL.removeAttribute('src'); nimgL.style.display = 'none'; }
                    }
                    var vid = document.getElementById('br-portal-video-preview');
                    if (vid) {
                        if (b.portal_video_url) { vid.src = b.portal_video_url; vid.style.display = ''; try { vid.play(); } catch (e) {} }
                        else { vid.removeAttribute('src'); vid.style.display = 'none'; }
                    }
                }).catch(function () {});
        },
        _mode: function () {
            var r = document.querySelector('input[name="br-logo-mode"]:checked');
            return r ? r.value : 'letter';
        },
        // Baut das komplette Branding-Objekt aus den Formularfeldern
        _buildBranding: function () {
            return {
                active: true,
                company_name: this._val('br-name', ''),
                assistant_name: this._val('br-assistant-name', ''),
                core_letter: this._val('br-letter', ''),
                contact_info: this._val('br-contact-info', ''),
                contact_phone: this._val('br-contact-phone', ''),
                contact_email: this._val('br-contact-email', ''),
                manual_url: this._val('br-manual-url', ''),
                logo_mode: this._mode(),
                logo_url: this._logoUrl,
                logo_url_light: this._logoUrlLight,
                colors: {
                    accent: this._val('br-accent', DEFAULTS.accent),
                    accent_hover: this._val('br-accent-hover', DEFAULTS.accent_hover),
                    bg_primary: this._val('br-bg-primary', DEFAULTS.bg_primary),
                    bg_secondary: this._val('br-bg-secondary', DEFAULTS.bg_secondary),
                    text_primary: this._val('br-text-primary', DEFAULTS.text_primary)
                },
                colors_light: {
                    bg_primary: this._val('br-bg-primary-light', DEFAULTS.bg_primary_light),
                    bg_secondary: this._val('br-bg-secondary-light', DEFAULTS.bg_secondary_light),
                    text_primary: this._val('br-text-primary-light', DEFAULTS.text_primary_light)
                }
            };
        },
        preview: function () {
            // Vorschau wendet das fuer den aktuellen Modus passende Set an
            applyBranding(this._buildBranding());
        },
        save: function () {
            var b = this._buildBranding();
            var body = {
                company_name: b.company_name,
                assistant_name: b.assistant_name,
                core_letter: b.core_letter,
                contact_info: b.contact_info,
                contact_phone: b.contact_phone,
                contact_email: b.contact_email,
                manual_url: b.manual_url,
                logo_mode: b.logo_mode,
                colors: b.colors,
                colors_light: b.colors_light
            };
            fetch('/api/skills/branding/config', {
                method: 'POST',
                headers: { 'Authorization': 'Bearer ' + token(), 'Content-Type': 'application/json' },
                body: JSON.stringify(body)
            }).then(function (r) { return r.json(); })
              .then(function () {
                  try { localStorage.removeItem(CACHE_KEY); } catch (e) {}
                  refreshBranding();
                  var st = document.getElementById('br-status');
                  if (st) { st.textContent = '✓ Gespeichert'; setTimeout(function () { st.textContent = ''; }, 2500); }
              }).catch(function () {
                  var st = document.getElementById('br-status');
                  if (st) st.textContent = window.t('branding.save_error');
              });
        },
        uploadLogo: function (ev, variant, kind) {
            var f = ev.target.files && ev.target.files[0];
            if (!f) return;
            kind = kind === 'name' ? 'name' : 'compact';
            var fd = new FormData();
            fd.append('file', f);
            fd.append('variant', variant === 'light' ? 'light' : 'dark');
            fd.append('kind', kind);
            fetch('/api/branding/logo', {
                method: 'POST',
                headers: { 'Authorization': 'Bearer ' + token() },
                body: fd
            }).then(function (r) { return r.json(); })
              .then(function (d) {
                  if (d && d.success) {
                      BrandingAdmin.refreshLogoPreview();
                      // Nur fuer das runde Kompakt-Logo automatisch den Bild-Modus aktivieren
                      if (kind === 'compact') {
                          var modeImg = document.querySelector('input[name="br-logo-mode"][value="image"]');
                          if (modeImg) modeImg.checked = true;
                      }
                      var st = document.getElementById('br-status');
                      if (st) { st.textContent = '✓ Logo hochgeladen'; setTimeout(function () { st.textContent = ''; }, 2500); }
                  } else {
                      var st2 = document.getElementById('br-status');
                      if (st2) st2.textContent = '✗ ' + ((d && d.error) || 'Upload fehlgeschlagen');
                  }
              }).catch(function () {});
        },
        deleteLogo: function (variant, kind) {
            variant = variant === 'light' ? 'light' : 'dark';
            kind = kind === 'name' ? 'name' : 'compact';
            fetch('/api/branding/logo?variant=' + variant + '&kind=' + kind, {
                method: 'DELETE',
                headers: { 'Authorization': 'Bearer ' + token() }
            }).then(function () {
                BrandingAdmin.refreshLogoPreview();
            }).catch(function () {});
        },
        uploadPortalVideo: function (ev) {
            var f = ev.target.files && ev.target.files[0];
            if (!f) return;
            var st = document.getElementById('br-status');
            if (st) st.textContent = window.t('branding.uploading_animation');
            var fd = new FormData();
            fd.append('file', f);
            fetch('/api/branding/portal-video', {
                method: 'POST',
                headers: { 'Authorization': 'Bearer ' + token() },
                body: fd
            }).then(function (r) { return r.json(); })
              .then(function (d) {
                  if (d && d.success) {
                      BrandingAdmin.refreshLogoPreview();
                      if (st) { st.textContent = '✓ Animation hochgeladen'; setTimeout(function () { st.textContent = ''; }, 2500); }
                  } else if (st) {
                      st.textContent = '✗ ' + ((d && d.error) || 'Upload fehlgeschlagen');
                  }
              }).catch(function () { if (st) st.textContent = '✗ Upload fehlgeschlagen'; });
        },
        deletePortalVideo: function () {
            fetch('/api/branding/portal-video', {
                method: 'DELETE',
                headers: { 'Authorization': 'Bearer ' + token() }
            }).then(function () {
                BrandingAdmin.refreshLogoPreview();
            }).catch(function () {});
        },

        /* ── Office-Vorlagen (PowerPoint + Word) ─────────────────────
         * Die Dateien landen in data/vorlagen (dort sucht sie der
         * Office-Skill), nicht in data/branding. Der Reiter ist nur der
         * bequemste Ort dafuer: Farben, Logo und Vorlage gehoeren fuer den
         * Administrator zusammen.
         * Beide Formate laufen durch DIESELBEN Funktionen – nur Endpunkte,
         * Element-IDs, Texte und die Erfolgszeile unterscheiden sich. Zwei
         * Kopien waeren beim naechsten Fix auseinandergelaufen. */
        _tplArten: {
            pptx: {
                liste: '/api/branding/pptx-templates',
                ep: '/api/branding/pptx-template',
                box: 'br-pptx-list', chk: 'br-pptx-default',
                fb: {
                    none: 'Noch keine Vorlage hinterlegt – sie wird beim ersten Präsentations-Auftrag automatisch erzeugt.',
                    del_default_confirm: 'Hausvorlage entfernen? Sie wird beim nächsten Präsentations-Auftrag aus den Branding-Farben neu erzeugt.',
                    regen_confirm: 'Hausvorlage aus den aktuellen Branding-Farben neu erzeugen? Eine hochgeladene Firmenvorlage wird dabei überschrieben.'
                },
                // Rueckmeldung mit Zahlen: eine Vorlage sieht man nicht,
                // Format und Layout-Anzahl sagen sofort, ob sie taugt.
                erfolg: function (d) {
                    return (d.layout_count || 0) + ' Layouts' + (d.ratio ? ', ' + d.ratio : '');
                }
            },
            docx: {
                liste: '/api/branding/docx-templates',
                ep: '/api/branding/docx-template',
                box: 'br-docx-list', chk: 'br-docx-default',
                fb: {
                    none: 'Noch keine Vorlage hinterlegt – sie wird beim ersten Word-Auftrag automatisch erzeugt.',
                    del_default_confirm: 'Hausvorlage entfernen? Sie wird beim nächsten Word-Auftrag aus dem Branding neu erzeugt.',
                    regen_confirm: 'Word-Hausvorlage aus dem aktuellen Branding neu erzeugen? Eine hochgeladene Firmenvorlage wird dabei überschrieben.'
                },
                erfolg: function (d) {
                    return (d.style_count || 0) + ' Formatvorlagen' + (d.format ? ', ' + d.format : '');
                }
            }
        },
        _tplT: function (art, key, fallback) {
            var k = 'branding.' + art + '_' + key;
            var v = window.t ? window.t(k) : '';
            return (v && v !== k) ? v : fallback;
        },
        loadTemplates: function (art) {
            var a = this._tplArten[art];
            var box = document.getElementById(a.box);
            if (!box) return;
            fetch(a.liste, {
                headers: { 'Authorization': 'Bearer ' + token() }
            }).then(function (r) { return r.json(); })
              .then(function (d) { BrandingAdmin.renderTemplates(art, d || {}); })
              .catch(function () {
                  box.textContent = BrandingAdmin._tplT(art, 'load_err', 'Vorlagen konnten nicht geladen werden.');
              });
        },
        renderTemplates: function (art, d) {
            var a = this._tplArten[art];
            var box = document.getElementById(a.box);
            if (!box) return;
            box.textContent = '';
            var liste = (d && d.templates) || [];
            if (!liste.length) {
                var leer = document.createElement('p');
                leer.className = 'kb-hint';
                leer.style.margin = '0';
                leer.textContent = BrandingAdmin._tplT(art, 'none', a.fb.none);
                box.appendChild(leer);
                return;
            }
            liste.forEach(function (t) {
                var row = document.createElement('div');
                row.style.cssText = 'display:flex;align-items:center;gap:10px;padding:6px 0;'
                    + 'border-bottom:1px solid var(--border);';
                var name = document.createElement('span');
                name.style.cssText = 'font-size:0.88rem;color:var(--text-primary);';
                // textContent, nicht innerHTML: der Name kommt aus einem
                // Datei-Upload und ist damit Fremdinhalt.
                name.textContent = t.name;
                row.appendChild(name);
                if (t.is_default) {
                    var b = document.createElement('span');
                    b.style.cssText = 'font-size:0.72rem;font-weight:600;padding:2px 8px;'
                        + 'border-radius:10px;background:rgba(var(--accent-rgb),.18);color:var(--accent);';
                    b.textContent = BrandingAdmin._tplT(art, 'badge_default', 'Hausvorlage');
                    row.appendChild(b);
                }
                var meta = document.createElement('span');
                meta.style.cssText = 'font-size:0.76rem;color:var(--text-muted);margin-left:auto;';
                var kb = Math.max(1, Math.round((t.size || 0) / 1024));
                var datum = t.mtime ? new Date(t.mtime * 1000).toLocaleDateString() : '';
                meta.textContent = kb + ' KB' + (datum ? ' · ' + datum : '');
                row.appendChild(meta);
                var del = document.createElement('button');
                del.type = 'button';
                del.className = 'btn-secondary';
                // flex:0 0 auto ist Pflicht: .btn-secondary hat width:100% und
                // streckt sich im Flex-Container sonst ueber die ganze Zeile
                // (im Screenshot gesehen) – die Meta-Angabe wird dann an das
                // Abzeichen gedrueckt statt rechts zu stehen.
                del.style.cssText = 'padding:3px 10px;font-size:0.78rem;flex:0 0 auto;width:auto;';
                del.textContent = (window.t ? window.t('branding.remove') : 'Entfernen');
                del.addEventListener('click', function () {
                    BrandingAdmin.deleteTemplate(art, t.name, !!t.is_default);
                });
                row.appendChild(del);
                box.appendChild(row);
            });
        },
        uploadTemplate: function (art, ev) {
            var a = this._tplArten[art];
            var f = ev.target.files && ev.target.files[0];
            if (!f) return;
            var st = document.getElementById('br-status');
            var chk = document.getElementById(a.chk);
            if (st) st.textContent = BrandingAdmin._tplT(art, 'uploading', 'Vorlage wird geprüft …');
            var fd = new FormData();
            fd.append('file', f);
            fd.append('as_default', (chk && chk.checked) ? 'true' : 'false');
            fetch(a.ep, {
                method: 'POST',
                headers: { 'Authorization': 'Bearer ' + token() },
                body: fd
            }).then(function (r) { return r.json(); })
              .then(function (d) {
                  if (d && d.success) {
                      var t1 = '✓ ' + d.name + ' – ' + a.erfolg(d);
                      if (d.hints && d.hints.length) t1 += ' · ' + d.hints.join(' ');
                      if (st) st.textContent = t1;
                      BrandingAdmin.loadTemplates(art);
                  } else if (st) {
                      st.textContent = '✗ ' + ((d && d.error) || 'Upload fehlgeschlagen');
                  }
              }).catch(function () {
                  if (st) st.textContent = '✗ Upload fehlgeschlagen';
              })
              .then(function () { try { ev.target.value = ''; } catch (e) {} });
        },
        deleteTemplate: function (art, name, istStandard) {
            var a = this._tplArten[art];
            var frage = istStandard
                ? BrandingAdmin._tplT(art, 'del_default_confirm', a.fb.del_default_confirm)
                : BrandingAdmin._tplT(art, 'del_confirm', 'Vorlage entfernen?');
            if (!window.confirm(frage)) return;
            var st = document.getElementById('br-status');
            fetch(a.ep + '?name=' + encodeURIComponent(name), {
                method: 'DELETE',
                headers: { 'Authorization': 'Bearer ' + token() }
            }).then(function (r) { return r.json(); })
              .then(function (d) {
                  if (st) {
                      st.textContent = (d && d.success)
                          ? '✓ ' + name + ' entfernt'
                          : '✗ ' + ((d && d.error) || 'Entfernen fehlgeschlagen');
                  }
                  BrandingAdmin.loadTemplates(art);
              }).catch(function () { if (st) st.textContent = '✗ Entfernen fehlgeschlagen'; });
        },
        regenerateTemplate: function (art) {
            var a = this._tplArten[art];
            var st = document.getElementById('br-status');
            if (!window.confirm(BrandingAdmin._tplT(art, 'regen_confirm', a.fb.regen_confirm))) return;
            if (st) st.textContent = BrandingAdmin._tplT(art, 'regenerating', 'Hausvorlage wird erzeugt …');
            fetch(a.ep + '/regenerate', {
                method: 'POST',
                headers: { 'Authorization': 'Bearer ' + token() }
            }).then(function (r) { return r.json(); })
              .then(function (d) {
                  if (st) {
                      st.textContent = (d && d.success)
                          ? '✓ ' + d.name + (d.accent ? ' (Akzent #' + d.accent + ')' : '')
                          : '✗ ' + ((d && d.error) || 'Erzeugen fehlgeschlagen');
                  }
                  BrandingAdmin.loadTemplates(art);
              }).catch(function () { if (st) st.textContent = '✗ Erzeugen fehlgeschlagen'; });
        },
        /* Schriften: Dateien fuer den PDF-Export der Vorlagen. Neben der
         * Dateiliste steht, welche Schrift die Vorlagen TATSAECHLICH bekommen
         * (fc-match auf dem Server) – "hochgeladen" allein sagt nicht, ob der
         * Familienname zu dem passt, den die Vorlage verlangt. */
        _fontT: function (key, fallback) {
            var k = 'branding.font_' + key;
            var v = window.t ? window.t(k) : '';
            return (v && v !== k) ? v : fallback;
        },
        loadFonts: function () {
            var box = document.getElementById('br-font-list');
            if (!box) return;
            fetch('/api/branding/fonts', {
                headers: { 'Authorization': 'Bearer ' + token() }
            }).then(function (r) { return r.json(); })
              .then(function (d) { BrandingAdmin.renderFonts(d || {}); })
              .catch(function () {
                  box.textContent = BrandingAdmin._fontT('load_err', 'Schriften konnten nicht geladen werden.');
              });
        },
        _fontZeile: function () {
            var row = document.createElement('div');
            row.style.cssText = 'display:flex;align-items:center;gap:10px;padding:6px 0;'
                + 'border-bottom:1px solid var(--border);';
            return row;
        },
        _fontText: function (text, css) {
            var el = document.createElement('span');
            el.style.cssText = css;
            // textContent: Datei- und Familiennamen stammen aus einem Upload.
            el.textContent = text;
            return el;
        },
        renderFonts: function (d) {
            var st = document.getElementById('br-font-status');
            var box = document.getElementById('br-font-list');
            if (st) {
                st.textContent = '';
                (d.vorlagen || []).forEach(function (v) {
                    var row = BrandingAdmin._fontZeile();
                    row.appendChild(BrandingAdmin._fontText(v.name,
                        'font-size:0.88rem;color:var(--text-primary);'));
                    var text, farbe;
                    if (!v.gemessen) {
                        text = BrandingAdmin._fontT('unmeasured', 'nicht prüfbar (Schriftverwaltung des Servers fehlt)');
                        farbe = 'var(--text-muted)';
                    } else if (v.gefunden) {
                        text = '✓ ' + BrandingAdmin._fontT('found', 'vorhanden') + (v.datei ? ' · ' + v.datei : '');
                        farbe = 'var(--success)';
                    } else {
                        text = '✗ ' + BrandingAdmin._fontT('missing', 'fehlt – Ersatz:') + ' ' + (v.ersatz || '?');
                        farbe = 'var(--warning)';
                    }
                    row.appendChild(BrandingAdmin._fontText(text,
                        'font-size:0.8rem;margin-left:auto;color:' + farbe + ';'));
                    st.appendChild(row);
                });
            }
            if (!box) return;
            box.textContent = '';
            var liste = d.fonts || [];
            if (!liste.length) {
                var leer = document.createElement('p');
                leer.className = 'kb-hint';
                leer.style.margin = '0';
                leer.textContent = BrandingAdmin._fontT('none', 'Noch keine Schrift hochgeladen.');
                box.appendChild(leer);
                return;
            }
            liste.forEach(function (f) {
                var row = BrandingAdmin._fontZeile();
                row.appendChild(BrandingAdmin._fontText(f.name,
                    'font-size:0.88rem;color:var(--text-primary);'));
                var schnitte = (f.schnitte || []).map(function (s) {
                    return s.name || ((s.familien || [])[0] || '') + (s.stil ? ' ' + s.stil : '');
                }).filter(Boolean);
                if (schnitte.length) {
                    row.appendChild(BrandingAdmin._fontText(schnitte.join(', '),
                        'font-size:0.78rem;color:var(--text-secondary);'));
                }
                var kb = Math.max(1, Math.round((f.size || 0) / 1024));
                row.appendChild(BrandingAdmin._fontText(kb + ' KB',
                    'font-size:0.76rem;color:var(--text-muted);margin-left:auto;'));
                var del = document.createElement('button');
                del.type = 'button';
                del.className = 'btn-secondary';
                // flex:0 0 auto: .btn-secondary hat width:100% (siehe Vorlagenliste).
                del.style.cssText = 'padding:3px 10px;font-size:0.78rem;flex:0 0 auto;width:auto;';
                del.textContent = (window.t ? window.t('branding.remove') : 'Entfernen');
                del.addEventListener('click', function () { BrandingAdmin.deleteFont(f.name); });
                row.appendChild(del);
                box.appendChild(row);
            });
        },
        uploadFont: function (ev) {
            var f = ev.target.files && ev.target.files[0];
            if (!f) return;
            var st = document.getElementById('br-status');
            if (st) st.textContent = BrandingAdmin._fontT('uploading', '… Schrift wird geprüft');
            var fd = new FormData();
            fd.append('file', f);
            fetch('/api/branding/font', {
                method: 'POST',
                headers: { 'Authorization': 'Bearer ' + token() },
                body: fd
            }).then(function (r) { return r.json(); })
              .then(function (d) {
                  if (d && d.success) {
                      var namen = (d.schnitte || []).map(function (s) { return s.name; }).filter(Boolean);
                      if (st) st.textContent = '✓ ' + d.name + (namen.length ? ' – ' + namen.join(', ') : '');
                  } else if (st) {
                      st.textContent = '✗ ' + ((d && d.error) || 'Upload fehlgeschlagen');
                  }
                  BrandingAdmin.loadFonts();
              }).catch(function () {
                  if (st) st.textContent = '✗ Upload fehlgeschlagen';
              })
              .then(function () { try { ev.target.value = ''; } catch (e) {} });
        },
        deleteFont: function (name) {
            if (!window.confirm(BrandingAdmin._fontT('del_confirm', 'Schrift entfernen? Dokumente nutzen danach wieder die Ersatzschrift.'))) return;
            var st = document.getElementById('br-status');
            fetch('/api/branding/font?name=' + encodeURIComponent(name), {
                method: 'DELETE',
                headers: { 'Authorization': 'Bearer ' + token() }
            }).then(function (r) { return r.json(); })
              .then(function (d) {
                  if (st) {
                      st.textContent = (d && d.success)
                          ? '✓ ' + name + ' entfernt'
                          : '✗ ' + ((d && d.error) || 'Entfernen fehlgeschlagen');
                  }
                  BrandingAdmin.loadFonts();
              }).catch(function () { if (st) st.textContent = '✗ Entfernen fehlgeschlagen'; });
        },
        // Bisherige Namen (PowerPoint) – Aufrufer und Pruefstaende benutzen sie.
        loadPptxTemplates: function () { this.loadTemplates('pptx'); },
        renderPptxTemplates: function (d) { this.renderTemplates('pptx', d); },
        uploadPptxTemplate: function (ev) { this.uploadTemplate('pptx', ev); },
        deletePptxTemplate: function (name, istStandard) { this.deleteTemplate('pptx', name, istStandard); },
        regeneratePptxTemplate: function () { this.regenerateTemplate('pptx'); }
    };

    window.brandingAdmin = BrandingAdmin;
})();
