/* ═══════════════════════════════════════════════════════════════════════
   Einstellungen → Anonymisierer (Skill "anonymisierer", backend/anonymisierer.py).

   - Einstellungen: GET/POST /api/skills/anonymisierer/config (nur Admins).
     JEDER SCHALTER SPEICHERT BEIM UMLEGEN SOFORT – nur sein eigenes Feld (der
     Endpunkt fuehrt Teilaenderungen zusammen). Vorher speicherte ein einziger
     Knopf alles gesammelt; auf ECHT wurde am 2026-12-03 die verstaerkte
     Namenserkennung umgelegt und nie gespeichert, weil jeder andere
     Kippschalter des Projekts ("RDP erlauben") sofort wirkt. Misslingt das
     Speichern, springt der Schalter zurueck und der Fehler bleibt an der Zeile
     stehen. Das gilt auch fuer die Datenarten (ebenfalls Kippschalter, sie
     speichern das ganze Feld `kategorien`). Der Knopf "Speichern" gilt nur noch
     fuer Auswahlliste und Textfeld (Geltung, Ausnahmeliste).
   - Erkennungsstufen: GET /api/anonymisierer/status.
   - Probe: POST /api/anonymisierer/probe – so saehe das Modell den Text.
   - Forensik: GET /api/anonymisierer/forensik (nur Metadaten), Aufdecken per
     POST …/forensik/<id>/aufdecken mit Freigabe-Code (prueft der Root-Broker).
     Die aufgedeckte Zuordnung steht nur in der Zeile, bis neu geladen wird.

   Inhalte gehen nur per textContent ins DOM.
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
    'use strict';

    function $(id) { return document.getElementById(id); }
    function kopf(extra) {
        return Object.assign({ 'Authorization': 'Bearer ' + window.JarvisSitzung.token() }, extra || {});
    }
    function t(k, fb, w) {
        var v = fb;
        try { var x = window.t ? window.t(k) : ''; if (x && x !== k) v = x; } catch (e) { /* Rueckfall */ }
        if (w) Object.keys(w).forEach(function (n) { v = v.split('{' + n + '}').join(String(w[n])); });
        return v;
    }
    // Ein Fehler bleibt stehen (man muss ihn lesen koennen), ein Erfolg geht.
    function status(id, msg, art) {
        var el = $(id); if (!el) return;
        el.textContent = msg || '';
        el.style.color = art === 'error' ? 'var(--danger)'
            : art === 'ok' ? 'var(--success)' : 'var(--text-secondary)';
        if (el._tm) clearTimeout(el._tm);
        if (art === 'ok') el._tm = setTimeout(function () { el.textContent = ''; }, 3500);
    }
    function antwort(r) {
        return r.json().catch(function () { return {}; }).then(function (d) {
            if (!r.ok || !d || d.ok === false) {
                var e = new Error((d && (d.error || d.detail)) || ('HTTP ' + r.status));
                e.daten = d;
                throw e;
            }
            return d;
        });
    }
    function wahr(w) {
        if (typeof w === 'boolean') return w;
        return ['1', 'true', 'ja', 'an', 'on', 'yes'].indexOf(String(w).trim().toLowerCase()) >= 0;
    }
    function datum(ts) {
        if (!ts) return '–';
        try { return new Date(ts * 1000).toLocaleString(); } catch (e) { return '–'; }
    }
    function artText(a) {
        return window.JarvisAnonymText ? window.JarvisAnonymText.artText(a) : a;
    }

    // Vorgaben wie backend/anonymisierer.VORGABEN – fehlt ein Feld in der
    // gespeicherten Konfiguration, gilt dieser Wert (die Schema-Vorgaben werden
    // nicht in die Konfiguration geschrieben).
    var VORGABEN = {
        pflicht: false, extern_immer: true, vorgabe_chat: false, vorgabe_sensibel: false, geltung: 'alle',
        kategorien: 'geheimnis,person,kontakt,finanz', ausnahmen: '', gliner: false,
        llm_nachpruefung: false, jira_rueckfrage: true, confluence_rueckfrage: true,
        email_rueckfrage: true, forensik: true
    };
    var SCHALTER = {
        'anadm-pflicht': 'pflicht', 'anadm-extern': 'extern_immer',
        'anadm-vorgabe-chat': 'vorgabe_chat',
        'anadm-vorgabe-sensibel': 'vorgabe_sensibel', 'anadm-gliner': 'gliner',
        'anadm-llm': 'llm_nachpruefung', 'anadm-jira': 'jira_rueckfrage',
        'anadm-confluence': 'confluence_rueckfrage', 'anadm-email': 'email_rueckfrage',
        'anadm-forensik': 'forensik'
    };

    var Admin = {
        _gebunden: false,

        onShow: function () {
            this._binden();
            return Promise.all([this.laden(), this.faehigkeiten()]);
        },

        _binden: function () {
            if (this._gebunden) return;
            this._gebunden = true;
            var self = this;
            var sp = $('anadm-speichern'); if (sp) sp.addEventListener('click', function () { self.speichern(); });
            var pr = $('anadm-probe-go'); if (pr) pr.addEventListener('click', function () { self.probe(); });
            var fl = $('anadm-forensik-laden'); if (fl) fl.addEventListener('click', function () { self.forensik(); });
            Object.keys(SCHALTER).forEach(function (id) {
                var el = $(id);
                // Nur auf `change` hoeren – das <label> schaltet selbst um.
                if (el) el.addEventListener('change', function () { self.schalterSpeichern(el); });
            });
            document.querySelectorAll('.anadm-kat').forEach(function (cb) {
                cb.addEventListener('change', function () { self.schalterSpeichern(cb); });
            });
        },

        _kategorien: function () {
            var kats = [];
            document.querySelectorAll('.anadm-kat').forEach(function (cb) { if (cb.checked) kats.push(cb.value); });
            return kats.join(',');
        },

        _zeilenStatus: function (el) {
            var zeile = el.closest('.jv-schalter-zeile') || el.parentNode;
            var st = zeile.querySelector('.anadm-schalter-status');
            if (!st) {
                st = document.createElement('span');
                st.className = 'anadm-schalter-status';
                st.setAttribute('role', 'status');
                st.style.fontSize = '0.8rem';
                zeile.appendChild(st);
            }
            return st;
        },

        /** Ein Schalter, ein Feld, sofort gespeichert (Ergebnis an der Zeile). */
        schalterSpeichern: function (el) {
            var self = this;
            var istKat = el.classList.contains('anadm-kat');
            var feld = istKat ? 'kategorien' : SCHALTER[el.id];
            var wert = !!el.checked;
            var st = this._zeilenStatus(el);
            if (st._tm) clearTimeout(st._tm);
            st.innerHTML = '<span class="jv-pkg-spin" aria-hidden="true"></span> ';
            st.appendChild(document.createTextNode(t('anadm.speichert', 'Wird gespeichert …')));
            st.style.color = 'var(--text-secondary)';
            el.disabled = true;
            var body = {};
            body[feld] = istKat ? this._kategorien() : wert;
            return fetch('/api/skills/anonymisierer/config', {
                method: 'POST', headers: kopf({ 'Content-Type': 'application/json' }),
                body: JSON.stringify(body)
            }).then(function (r) {
                return r.json().catch(function () { return {}; }).then(function (d) {
                    if (!r.ok || (d && d.success === false)) {
                        throw new Error((d && (d.error || d.detail)) || ('HTTP ' + r.status));
                    }
                });
            }).then(function () {
                el.disabled = false;
                st.textContent = t('anadm.gespeichert', 'Gespeichert.');
                st.style.color = 'var(--success)';
                st._tm = setTimeout(function () { st.textContent = ''; }, 3500);
                self._vorgabenSperren();
            }).catch(function (e) {
                // Zurueck auf den Stand des Servers; der Fehler bleibt stehen.
                el.checked = !wert;
                el.disabled = false;
                st.textContent = t('anadm.speichern_fehler', 'Speichern fehlgeschlagen: {e}', { e: e.message });
                st.style.color = 'var(--danger)';
                self._vorgabenSperren();
            });
        },

        _vorgabenSperren: function () {
            var an = !!($('anadm-pflicht') && $('anadm-pflicht').checked);
            ['anadm-vorgabe-chat', 'anadm-vorgabe-sensibel', 'anadm-extern'].forEach(function (id) {
                var el = $(id); if (el) el.disabled = an;
            });
        },

        laden: function () {
            var self = this;
            return Promise.all([
                fetch('/api/skills/anonymisierer/config', { headers: kopf() }).then(function (r) {
                    return r.json().catch(function () { return {}; });
                }),
                fetch('/api/skills', { headers: kopf() }).then(function (r) {
                    return r.json().catch(function () { return {}; });
                }).catch(function () { return {}; })
            ]).then(function (erg) {
                var cfg = Object.assign({}, VORGABEN, (erg[0] && erg[0].config) || {});
                Object.keys(SCHALTER).forEach(function (id) {
                    var el = $(id); if (el) el.checked = wahr(cfg[SCHALTER[id]]);
                });
                var ge = $('anadm-geltung'); if (ge) ge.value = cfg.geltung === 'extern' ? 'extern' : 'alle';
                var kats = String(cfg.kategorien || '').split(',').map(function (x) { return x.trim(); });
                document.querySelectorAll('.anadm-kat').forEach(function (cb) {
                    cb.checked = kats.indexOf(cb.value) >= 0;
                });
                var au = $('anadm-ausnahmen'); if (au) au.value = String(cfg.ausnahmen || '');
                self._vorgabenSperren();
                var liste = (erg[1] && (erg[1].skills || erg[1])) || [];
                var sk = Array.isArray(liste) ? liste.find(function (s) {
                    // Gleiche Kennung wie skillcfg.js::_find (Verzeichnisname).
                    return s && (s.dir_name || String(s.path || '').split('/').pop()) === 'anonymisierer';
                }) : null;
                var aus = $('anadm-skill-aus'); if (aus) aus.style.display = (sk && !sk.enabled) ? '' : 'none';
            }).catch(function (e) {
                status('anadm-status', t('anadm.laden_fehler', 'Einstellungen konnten nicht geladen werden: {e}', { e: e.message }), 'error');
            });
        },

        /** Nur die Felder des Knopfs "Speichern" – die Schalter speichern selbst. */
        sammeln: function () {
            var body = {};
            var ge = $('anadm-geltung'); body.geltung = ge && ge.value === 'extern' ? 'extern' : 'alle';
            var au = $('anadm-ausnahmen'); body.ausnahmen = au ? au.value : '';
            return body;
        },

        speichern: function () {
            var self = this;
            var body = this.sammeln();
            status('anadm-status', t('anadm.speichert', 'Wird gespeichert …'));
            return fetch('/api/skills/anonymisierer/config', {
                method: 'POST', headers: kopf({ 'Content-Type': 'application/json' }),
                body: JSON.stringify(body)
            }).then(function (r) {
                return r.json().catch(function () { return {}; }).then(function (d) {
                    if (!r.ok || (d && d.success === false)) {
                        throw new Error((d && (d.error || d.detail)) || ('HTTP ' + r.status));
                    }
                });
            }).then(function () {
                status('anadm-status', t('anadm.gespeichert', 'Gespeichert.'), 'ok');
                return self.laden();
            }).catch(function (e) {
                status('anadm-status', t('anadm.speichern_fehler', 'Speichern fehlgeschlagen: {e}', { e: e.message }), 'error');
            });
        },

        faehigkeiten: function () {
            var el = $('anadm-faehig'); if (!el) return Promise.resolve();
            el.innerHTML = '<span class="jv-pkg-spin" aria-hidden="true"></span> ';
            el.appendChild(document.createTextNode(t('anadm.faehig_laeuft', 'Erkennung wird geprüft …')));
            return fetch('/api/anonymisierer/status', { headers: kopf() }).then(antwort).then(function (d) {
                var teile = [];
                teile.push(d.presidio
                    ? t('anadm.faehig_namen_ok', 'Namenserkennung bereit.')
                    : t('anadm.faehig_namen_fehlt', 'Namenserkennung NICHT verfügbar – Namen werden nur über Anreden erkannt.'));
                teile.push(d.gliner_paket
                    ? t('anadm.faehig_gliner_ok', 'Verstärkte Namenserkennung installiert.')
                    : t('anadm.faehig_gliner_fehlt', 'Verstärkte Namenserkennung nicht installiert.'));
                el.textContent = teile.join(' ');
            }).catch(function (e) {
                el.textContent = t('anadm.faehig_fehler', 'Erkennung nicht prüfbar: {e}', { e: e.message });
            });
        },

        probe: function () {
            var txt = $('anadm-probe-text'), erg = $('anadm-probe-erg');
            var text = txt ? txt.value : '';
            if (!text.trim()) { status('anadm-probe-status', t('anadm.probe_leer', 'Bitte einen Probetext eingeben.'), 'error'); return Promise.resolve(); }
            var st = $('anadm-probe-status');
            if (st) {
                st.innerHTML = '<span class="jv-pkg-spin" aria-hidden="true"></span> ';
                st.appendChild(document.createTextNode(t('anadm.probe_laeuft', 'Wird geprüft …')));
                st.style.color = 'var(--text-secondary)';
            }
            return fetch('/api/anonymisierer/probe', {
                method: 'POST', headers: kopf({ 'Content-Type': 'application/json' }),
                body: JSON.stringify({ text: text })
            }).then(antwort).then(function (d) {
                status('anadm-probe-status', t('anadm.probe_fertig', '{n} Angaben erkannt.', { n: (d.treffer || []).length }), 'ok');
                if (!erg) return;
                var zeilen = [String(d.maskiert || ''), ''];
                (d.treffer || []).forEach(function (x) {
                    zeilen.push(x.platzhalter + ' = ' + x.wert + ' (' + artText(x.art) + ')');
                });
                (d.luecken || []).forEach(function (l) {
                    zeilen.push(t('anadm.probe_luecke', 'Nicht verfügbar: {l}', { l: l }));
                });
                erg.textContent = zeilen.join('\n');
                erg.style.display = '';
            }).catch(function (e) {
                status('anadm-probe-status', t('anadm.probe_fehler', 'Probe fehlgeschlagen: {e}', { e: e.message }), 'error');
            });
        },

        forensik: function () {
            var self = this;
            var box = $('anadm-forensik-liste');
            status('anadm-forensik-status', t('anadm.forensik_laeuft', 'Wird geladen …'));
            return fetch('/api/anonymisierer/forensik', { headers: kopf() }).then(antwort).then(function (d) {
                status('anadm-forensik-status', '');
                if (!box) return;
                box.textContent = '';
                var liste = d.eintraege || [];
                if (!liste.length) {
                    box.textContent = t('anadm.forensik_leer', 'Keine abgelegten Zuordnungen.');
                    return;
                }
                var tab = document.createElement('table');
                tab.className = 'kb-table';
                var kopfz = document.createElement('tr');
                [t('anadm.sp_zeit', 'Zeit'), t('anadm.sp_benutzer', 'Benutzer'), t('anadm.sp_kanal', 'Kanal'),
                 t('anadm.sp_arten', 'Angaben'), t('anadm.sp_herkunft', 'Herkunft'), ''].forEach(function (x) {
                    var th = document.createElement('th'); th.textContent = x; kopfz.appendChild(th);
                });
                tab.appendChild(kopfz);
                liste.forEach(function (e) {
                    var tr = document.createElement('tr');
                    var arten = Object.keys(e.arten || {}).sort().map(function (a) {
                        return e.arten[a] + '× ' + artText(a);
                    }).join(', ');
                    [datum(e.ts), e.benutzer || '–', e.kanal || '–', arten,
                     [e.ip, e.herkunft].filter(Boolean).join(' · ') || '–'].forEach(function (x) {
                        var td = document.createElement('td'); td.textContent = x; tr.appendChild(td);
                    });
                    var tdk = document.createElement('td');
                    var b = document.createElement('button');
                    b.type = 'button';
                    b.className = 'btn-secondary';
                    b.style.cssText = 'flex:0 0 auto;width:auto;padding:4px 10px;';
                    b.textContent = t('anadm.aufdecken', 'Aufdecken');
                    b.addEventListener('click', function () { self.aufdecken(e.id, tr, b); });
                    tdk.appendChild(b);
                    tr.appendChild(tdk);
                    tab.appendChild(tr);
                });
                box.appendChild(tab);
            }).catch(function (e) {
                status('anadm-forensik-status', t('anadm.forensik_fehler', 'Liste nicht ladbar: {e}', { e: e.message }), 'error');
            });
        },

        aufdecken: function (kennung, zeile, knopf) {
            var code = window.prompt(t('security.broker_code_prompt', 'Freigabe-Code (6 Ziffern aus der Authenticator-App):'), '');
            if (code === null) return Promise.resolve();
            code = String(code).replace(/\D/g, '');
            knopf.disabled = true;
            return fetch('/api/anonymisierer/forensik/' + encodeURIComponent(kennung) + '/aufdecken', {
                method: 'POST', headers: kopf({ 'Content-Type': 'application/json' }),
                body: JSON.stringify({ nachweis: code })
            }).then(antwort).then(function (d) {
                var tr = document.createElement('tr');
                var td = document.createElement('td');
                td.colSpan = 6;
                var pre = document.createElement('pre');
                pre.className = 'anon-hinweis';
                pre.style.whiteSpace = 'pre-wrap';
                pre.textContent = (d.zuordnung || []).map(function (x) {
                    // Geheimnisse legt die Forensik ohne Original ab (nur Laenge)
                    var wert = (x.art === 'GEHEIMNIS' && !x.wert)
                        ? t('anadm.geheimnis_ohne_original', '[nicht abgelegt, {n} Zeichen]', { n: x.laenge == null ? '?' : x.laenge })
                        : x.wert;
                    return x.platzhalter + ' = ' + wert + ' (' + artText(x.art) + ')';
                }).join('\n');
                td.appendChild(pre);
                tr.appendChild(td);
                zeile.parentNode.insertBefore(tr, zeile.nextSibling);
            }).catch(function (e) {
                knopf.disabled = false;
                status('anadm-forensik-status', t('anadm.aufdecken_fehler', 'Aufdecken abgewiesen: {e}', { e: e.message }), 'error');
            });
        }
    };

    window.AnonymAdmin = Admin;
})();
