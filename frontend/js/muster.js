/* ═══════════════════════════════════════════════════════════════════
   Mustererkennung (/muster) – Benutzerseite
   ───────────────────────────────────────────────────────────────────
   Analyse waehlen/anlegen · Quellen als Drop-Zonen (ZIP/Dateien ablegen
   oder Wissensgruppen waehlen) · Lauf starten/abbrechen · Befunde mit
   Belegen.

   BERECHTIGUNG: jeder Endpunkt haengt serverseitig an der Freigabe und am
   Besitz der Analyse. Die Pruefung hier ist reine Benutzerfuehrung – ohne
   Freigabe geht es zurueck ins Portal.

   ALLES, WAS VOM SERVER KOMMT, WIRD MASKIERT (esc): Titel, Begriffe und
   Texte stammen aus fremden Tickets, Commits und Dateien bzw. aus einer
   Modellantwort.

   Laufender Lauf = drehender Kreis (.jv-pkg-spin), abgefragt alle 3 s,
   solange er laeuft.
   ═══════════════════════════════════════════════════════════════════ */
(function () {
    'use strict';

    var TOKEN_KEYS = window.JarvisSitzung.tokenSchluessel();
    var MERK_KEY = 'jarvis_muster_analyse';
    var _analysen = [];
    var _meta = null;
    var _gruppen = null;
    var _ergebnis = null;
    var _poll = null;
    var _zielQuelle = null;
    var _offeneGruppen = null;   // Quelle, deren Gruppenauswahl offen ist
    var _laedtHoch = {};         // qid -> true, solange ein Upload laeuft
    var _repoHosts = [];         // freigegebene Repository-Server (leer = Abruf aus)
    var _offenesRepo = null;     // Quelle, deren Repository-Feld offen ist
    var _holtRepo = {};          // qid -> true, solange ein Repository-Abruf laeuft

    function $(id) { return document.getElementById(id); }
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
    function T(k, fb, werte) {
        var v = '';
        try { v = window.t ? window.t(k) : ''; } catch (e) { v = ''; }
        if (!v || v === k) v = fb;
        if (werte) Object.keys(werte).forEach(function (n) { v = v.split('{' + n + '}').join(String(werte[n])); });
        return v;
    }
    function toPortal() { window.location.replace('/portal'); }
    // Ein Fehler bleibt stehen (man muss ihn lesen koennen), ein Erfolg geht.
    function melde(id, text, art) {
        var e = $(id);
        if (!e) return;
        e.textContent = text || '';
        e.classList.toggle('is-fehler', art === 'fehler');
        e.classList.toggle('is-ok', art === 'ok');
        if (art === 'ok') {
            setTimeout(function () { if (e.textContent === text) { e.textContent = ''; e.classList.remove('is-ok'); } }, 4000);
        }
    }
    function icon(name) {
        return (window.JarvisIcons && window.JarvisIcons[name]) ? window.JarvisIcons[name]() : '';
    }

    function api(methode, pfad, rumpf) {
        var opt = { method: methode, headers: kopf() };
        if (rumpf instanceof FormData) {
            opt.body = rumpf;
        } else if (rumpf !== undefined) {
            opt.headers = kopf({ 'Content-Type': 'application/json' });
            opt.body = JSON.stringify(rumpf);
        }
        return fetch(pfad, opt).then(function (r) {
            return r.json().catch(function () { return {}; }).then(function (d) {
                if (!r.ok) {
                    var f = new Error(d.error || d.detail || ('HTTP ' + r.status));
                    f.status = r.status;
                    f.daten = d;
                    throw f;
                }
                return d;
            });
        });
    }

    function merken(aid) { try { localStorage.setItem(MERK_KEY, aid || ''); } catch (e) { } }
    function gemerkt() { try { return localStorage.getItem(MERK_KEY) || ''; } catch (e) { return ''; } }

    // ── Analysen ────────────────────────────────────────────────────────
    function ladeListe(waehle) {
        return api('GET', '/api/muster/analysen').then(function (d) {
            _analysen = d.analysen || [];
            _repoHosts = d.repo_hosts || [];
            var sel = $('mu-analyse');
            sel.innerHTML = _analysen.map(function (m) {
                return '<option value="' + esc(m.id) + '">' + esc(m.name) + '</option>';
            }).join('');
            var leer = !_analysen.length;
            $('mu-keine').classList.toggle('hidden', !leer);
            ['mu-analyse', 'mu-umbenennen', 'mu-loeschen'].forEach(function (id) { $(id).classList.toggle('hidden', leer); });
            if (leer) { _meta = null; zeichneAlles(); return; }
            var ziel = waehle || gemerkt();
            if (!_analysen.some(function (m) { return m.id === ziel; })) ziel = _analysen[0].id;
            sel.value = ziel;
            return ladeAnalyse(ziel);
        }).catch(function (e) {
            if (e.status === 403 || e.status === 404) { toPortal(); return; }
            melde('mu-analyse-status', e.message, 'fehler');
        });
    }

    function ladeAnalyse(aid) {
        merken(aid);
        return api('GET', '/api/muster/analysen/' + encodeURIComponent(aid)).then(function (d) {
            var vorher = _meta && _meta.id;
            _meta = d.analyse;
            if (vorher !== aid) _ergebnis = null;
            zeichneAlles();
            if (!_ergebnis) ladeErgebnis();
            pollen();
        }).catch(function (e) { melde('mu-analyse-status', e.message, 'fehler'); });
    }

    function neueAnalyse() {
        var name = $('mu-neu-name').value.trim();
        if (!name) { melde('mu-analyse-status', T('mu.name_missing', 'Bitte einen Namen eingeben.'), 'fehler'); return; }
        api('POST', '/api/muster/analysen', { name: name }).then(function (d) {
            $('mu-neu-name').value = '';
            melde('mu-analyse-status', T('mu.created', 'Analyse angelegt.'), 'ok');
            // Eine neue Analyse ohne Quelle ist eine leere Seite: die erste
            // Drop-Zone gleich mit anlegen.
            return api('POST', '/api/muster/analysen/' + d.analyse.id + '/quellen',
                       { name: T('mu.source_default', 'Quelle 1') })
                .catch(function () { }).then(function () { return ladeListe(d.analyse.id); });
        }).catch(function (e) { melde('mu-analyse-status', e.message, 'fehler'); });
    }

    function umbenennen() {
        if (!_meta) return;
        var neu = window.prompt(T('mu.rename_prompt', 'Neuer Name der Analyse:'), _meta.name);
        if (neu == null || !neu.trim() || neu.trim() === _meta.name) return;
        api('PATCH', '/api/muster/analysen/' + _meta.id, { name: neu.trim() })
            .then(function () { return ladeListe(_meta.id); })
            .catch(function (e) { melde('mu-analyse-status', e.message, 'fehler'); });
    }

    function loeschen() {
        if (!_meta) return;
        if (!window.confirm(T('mu.delete_confirm', 'Analyse „{name}“ mit allen abgelegten Quellen und Befunden löschen?', { name: _meta.name }))) return;
        api('DELETE', '/api/muster/analysen/' + _meta.id).then(function () {
            _meta = null; _ergebnis = null; merken('');
            melde('mu-analyse-status', T('mu.deleted', 'Analyse gelöscht.'), 'ok');
            return ladeListe();
        }).catch(function (e) { melde('mu-analyse-status', e.message, 'fehler'); });
    }

    // ── Quellen / Drop-Zonen ────────────────────────────────────────────
    function ladeGruppen() {
        if (_gruppen) return Promise.resolve(_gruppen);
        return api('GET', '/api/muster/gruppen').then(function (d) { _gruppen = d.gruppen || []; return _gruppen; })
            .catch(function () { _gruppen = []; return _gruppen; });
    }
    function gruppenName(id) {
        var g = (_gruppen || []).filter(function (x) { return x.id === id; })[0];
        return g ? g.name : id;
    }

    function zeichneZonen() {
        var box = $('mu-zonen');
        if (!_meta) { box.innerHTML = ''; return; }
        var laeuft = !!(_meta.lauf && _meta.lauf.laeuft);
        var html = (_meta.quellen || []).map(function (q) {
            var inh = (q.inhalte || []).slice(-4).map(function (x) {
                return '<div>' + esc(x.name) + ' · ' + esc(T('mu.docs_n', '{n} Dokumente', { n: x.dokumente })) + '</div>';
            }).join('');
            var chips = (q.gruppen || []).map(function (g) {
                return '<span class="mu-chip" title="' + esc(T('mu.group', 'Wissensgruppe')) + '">' + icon('tag') + esc(gruppenName(g)) + '</span>';
            }).join('');
            var gruppenAuswahl = '';
            if (_offeneGruppen === q.id) {
                gruppenAuswahl = '<div class="mu-gruppen" data-gruppen-fuer="' + esc(q.id) + '">' +
                    ((_gruppen || []).length ? _gruppen.map(function (g) {
                        var an = (q.gruppen || []).indexOf(g.id) >= 0;
                        return '<label><input type="checkbox" value="' + esc(g.id) + '"' + (an ? ' checked' : '') + '> ' +
                            esc(g.name) + ' <span class="mu-zone-zahl">(' + esc(g.anzahl) + ')</span></label>';
                    }).join('') : '<div class="mu-leer">' + esc(T('mu.no_groups', 'Es gibt keine Wissensgruppen.')) + '</div>') +
                    '</div><div class="mu-row" style="margin-top:4px">' +
                    '<button class="mu-btn" type="button" data-aktion="gruppen-speichern" data-q="' + esc(q.id) + '">' + esc(T('mu.apply', 'Übernehmen')) + '</button></div>';
            }
            // Repository abrufen: nur wenn ein Administrator Server freigegeben hat.
            var repoTeil = '';
            if (_repoHosts.length) {
                var holt = !!_holtRepo[q.id];
                if (_offenesRepo === q.id || holt) {
                    repoTeil = '<div class="mu-repo" data-repo-fuer="' + esc(q.id) + '">' +
                        '<input class="mu-input" type="url" data-repo-adresse="' + esc(q.id) + '" maxlength="500" autocomplete="off"' +
                            ' data-tabfill-nein="Adresse eines oeffentlichen Repositories – der Platzhalter ist ein Beispiel"' +
                            ' placeholder="https://' + esc(_repoHosts[0]) + '/firma/projekt"' + (holt ? ' disabled' : '') + '>' +
                        '<div class="mu-row" style="margin-top:4px">' +
                            (holt ? '<span class="mu-zone-zahl"><span class="jv-pkg-spin" aria-hidden="true"></span> ' + esc(T('mu.repo_fetching', 'Historie wird geholt …')) + '</span>'
                                  : '<button class="mu-btn" type="button" data-aktion="repo-holen" data-q="' + esc(q.id) + '"' + (laeuft ? ' disabled' : '') + '>' + esc(T('mu.repo_fetch', 'Historie holen')) + '</button>') +
                        '</div>' +
                        '<div class="mu-zone-zahl">' + esc(T('mu.repo_hint', 'Nur öffentliche Repositories, nur von: {h}', { h: _repoHosts.join(', ') })) + '</div>' +
                    '</div>';
                } else {
                    repoTeil = '<button class="mu-beleg mu-repo-link" type="button" data-aktion="repo" data-q="' + esc(q.id) + '">' + esc(T('mu.repo_open', 'Repository abrufen …')) + '</button>';
                }
            }
            var laedt = !!_laedtHoch[q.id];
            return '<div class="mu-zone" data-zone="' + esc(q.id) + '">' +
                '<div class="mu-zone-kopf">' +
                    '<span class="mu-zone-name" title="' + esc(q.name) + '">' + esc(q.name) + '</span>' +
                    '<button class="mu-ico" type="button" data-aktion="q-umbenennen" data-q="' + esc(q.id) + '" title="' + esc(T('mu.rename', 'Umbenennen')) + '">' + icon('pencil') + '</button>' +
                    '<button class="mu-ico" type="button" data-aktion="gruppen" data-q="' + esc(q.id) + '" title="' + esc(T('mu.choose_groups', 'Wissensgruppen wählen')) + '">' + icon('tag') + '</button>' +
                    '<button class="mu-ico is-loeschen" type="button" data-aktion="q-loeschen" data-q="' + esc(q.id) + '" title="' + esc(T('mu.delete_source', 'Quelle löschen')) + '"' + (laeuft ? ' disabled' : '') + '>' + icon('trash') + '</button>' +
                '</div>' +
                '<div class="mu-zone-zahl">' + esc(T('mu.docs_n', '{n} Dokumente', { n: q.dokumente || 0 })) +
                    ((q.dokumente || 0) ? ' · <button class="mu-beleg" style="display:inline;padding:0 2px" type="button" data-aktion="leeren" data-q="' + esc(q.id) + '">' + esc(T('mu.clear', 'Dateien entfernen')) + '</button>' : '') + '</div>' +
                (chips ? '<div class="mu-chips">' + chips + '</div>' : '') +
                (inh ? '<div class="mu-inhalt">' + inh + '</div>' : '') +
                gruppenAuswahl +
                repoTeil +
                '<div class="mu-zone-ziel" role="button" tabindex="0" data-aktion="waehlen" data-q="' + esc(q.id) + '">' +
                    (laedt ? '<span class="jv-pkg-spin" aria-hidden="true"></span><span>' + esc(T('mu.reading', 'Wird gelesen …')) + '</span>'
                           : '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>' +
                             '<span>' + esc(T('mu.drop', 'ZIP oder Dateien hierher ziehen oder klicken')) + '</span>') +
                '</div>' +
            '</div>';
        }).join('');
        var anz = (_meta.quellen || []).length;
        if (anz < 8) {
            html += '<div class="mu-zone mu-zone-neu">' +
                '<input data-tabfill-nein="Name einer neuen Quelle – der Platzhalter ist ein Beispiel" class="mu-input" id="mu-q-neu-name" maxlength="80" autocomplete="off" placeholder="' + esc(T('mu.source_ph', 'z. B. Jira-Tickets oder Code-Änderungen')) + '">' +
                '<button class="mu-btn" type="button" data-aktion="q-neu">' + esc(T('mu.add_source', 'Quelle hinzufügen')) + '</button>' +
                '<button class="mu-beleg mu-formate-link" type="button" data-aktion="formate" aria-controls="mu-formate">' + esc(T('mu.formats_head', 'Welche Quellen werden angenommen?')) + '</button>' +
            '</div>';
        }
        box.innerHTML = html;
    }

    function quelleNeu() {
        var f = $('mu-q-neu-name');
        var name = f ? f.value.trim() : '';
        if (!name) name = T('mu.source_n', 'Quelle {n}', { n: ((_meta.quellen || []).length + 1) });
        api('POST', '/api/muster/analysen/' + _meta.id + '/quellen', { name: name })
            .then(function () { return ladeAnalyse(_meta.id); })
            .catch(function (e) { melde('mu-quellen-status', e.message, 'fehler'); });
    }

    function quelleUmbenennen(qid) {
        var q = (_meta.quellen || []).filter(function (x) { return x.id === qid; })[0];
        if (!q) return;
        var neu = window.prompt(T('mu.rename_source_prompt', 'Neuer Name der Quelle:'), q.name);
        if (neu == null || !neu.trim() || neu.trim() === q.name) return;
        api('PATCH', '/api/muster/analysen/' + _meta.id + '/quellen/' + qid, { name: neu.trim() })
            .then(function () { return ladeAnalyse(_meta.id); })
            .catch(function (e) { melde('mu-quellen-status', e.message, 'fehler'); });
    }

    function quelleLoeschen(qid) {
        var q = (_meta.quellen || []).filter(function (x) { return x.id === qid; })[0];
        if (!q || !window.confirm(T('mu.delete_source_confirm', 'Quelle „{name}“ mit allen abgelegten Dokumenten löschen?', { name: q.name }))) return;
        api('DELETE', '/api/muster/analysen/' + _meta.id + '/quellen/' + qid)
            .then(function () { return ladeAnalyse(_meta.id); })
            .catch(function (e) { melde('mu-quellen-status', e.message, 'fehler'); });
    }

    function quelleLeeren(qid) {
        if (!window.confirm(T('mu.clear_confirm', 'Alle abgelegten Dokumente dieser Quelle entfernen? Gewählte Wissensgruppen bleiben.'))) return;
        api('DELETE', '/api/muster/analysen/' + _meta.id + '/quellen/' + qid + '/dateien')
            .then(function () { return ladeAnalyse(_meta.id); })
            .catch(function (e) { melde('mu-quellen-status', e.message, 'fehler'); });
    }

    function gruppenSpeichern(qid) {
        var box = document.querySelector('[data-gruppen-fuer="' + qid + '"]');
        if (!box) return;
        var ids = Array.prototype.map.call(box.querySelectorAll('input:checked'), function (c) { return c.value; });
        api('PATCH', '/api/muster/analysen/' + _meta.id + '/quellen/' + qid, { gruppen: ids })
            .then(function () { _offeneGruppen = null; return ladeAnalyse(_meta.id); })
            .catch(function (e) { melde('mu-quellen-status', e.message, 'fehler'); });
    }

    function repoHolen(qid) {
        if (!_meta || _holtRepo[qid]) return;
        var feld = document.querySelector('[data-repo-adresse="' + qid + '"]');
        var adresse = feld ? feld.value.trim() : '';
        if (!adresse) { melde('mu-quellen-status', T('mu.repo_empty', 'Bitte die Adresse des Repositories angeben.'), 'fehler'); return; }
        _holtRepo[qid] = true;
        zeichneZonen();
        // Der Wert ueberlebt das Neuzeichnen nicht von selbst.
        var neu = document.querySelector('[data-repo-adresse="' + qid + '"]');
        if (neu) neu.value = adresse;
        melde('mu-quellen-status', '');
        api('POST', '/api/muster/analysen/' + _meta.id + '/quellen/' + qid + '/repo', { adresse: adresse }).then(function (d) {
            var r = d.repo || {};
            var text = T('mu.repo_ok', '{name}: {neu} Commits aufgenommen, {ers} ersetzt.', { name: r.name || adresse, neu: r.neu || 0, ers: r.ersetzt || 0 });
            if (r.gekappt) text += ' ' + T('mu.upload_capped', '{n} wegen der Obergrenze der Quelle nicht aufgenommen.', { n: r.gekappt });
            melde('mu-quellen-status', text, r.gekappt ? '' : 'ok');
            _meta = d.analyse || _meta;
            _offenesRepo = null;
        }).catch(function (e) {
            melde('mu-quellen-status', e.message, 'fehler');
        }).then(function () {
            delete _holtRepo[qid];
            zeichneAlles();
            // Nach einem Fehler steht das Feld wieder mit der Adresse da.
            var f = document.querySelector('[data-repo-adresse="' + qid + '"]');
            if (f && !f.value) f.value = adresse;
        });
    }

    function hochladen(qid, dateien) {
        if (!dateien || !dateien.length || !_meta) return;
        var fd = new FormData();
        Array.prototype.forEach.call(dateien, function (f) { fd.append('files', f, f.name); });
        _laedtHoch[qid] = true;
        zeichneZonen();
        melde('mu-quellen-status', '');
        api('POST', '/api/muster/analysen/' + _meta.id + '/quellen/' + qid + '/dateien', fd).then(function (d) {
            var neu = (d.dateien || []).reduce(function (s, x) { return s + (x.neu || 0); }, 0);
            var ers = (d.dateien || []).reduce(function (s, x) { return s + (x.ersetzt || 0); }, 0);
            var kap = (d.dateien || []).reduce(function (s, x) { return s + (x.gekappt || 0); }, 0);
            var text = T('mu.upload_ok', '{neu} Dokumente aufgenommen, {ers} ersetzt.', { neu: neu, ers: ers });
            if (kap) text += ' ' + T('mu.upload_capped', '{n} wegen der Obergrenze der Quelle nicht aufgenommen.', { n: kap });
            if (d.abgelehnt_gesamt) {
                text += ' ' + T('mu.upload_rejected', '{n} übersprungen:', { n: d.abgelehnt_gesamt }) + ' ' +
                    (d.abgelehnt || []).slice(0, 5).map(function (a) { return a.name + ' (' + a.grund + ')'; }).join('; ');
            }
            melde('mu-quellen-status', text, d.abgelehnt_gesamt || kap ? '' : 'ok');
            _meta = d.analyse || _meta;
        }).catch(function (e) {
            melde('mu-quellen-status', e.message, 'fehler');
        }).then(function () {
            delete _laedtHoch[qid];
            zeichneAlles();
        });
    }

    // ── Lauf ────────────────────────────────────────────────────────────
    var PHASEN = {
        lesen: ['mu.ph_read', 'Quellen werden gelesen …'],
        begriffe: ['mu.ph_terms', 'Begriffe werden verglichen …'],
        zeit: ['mu.ph_time', 'Zeitliche Häufungen werden geprüft …'],
        cluster: ['mu.ph_cluster', 'Themen-Cluster werden gebildet …'],
        deutung: ['mu.ph_ai', 'Die KI deutet die Befunde …'],
        graph: ['mu.ph_graph', 'Graph wird gespeichert …']
    };

    function zeichneLauf() {
        if (!_meta) return;
        var st = _meta.einstellungen || {};
        [['mu-fenster', 'fenster_tage'], ['mu-min-treffer', 'min_treffer'], ['mu-min-cluster', 'min_cluster']].forEach(function (p) {
            var f = $(p[0]);
            if (document.activeElement !== f) f.value = st[p[1]] != null ? st[p[1]] : '';
        });
        var lauf = _meta.lauf || {};
        var laeuft = !!lauf.laeuft;
        $('mu-start').disabled = laeuft;
        $('mu-abbrechen').classList.toggle('hidden', !laeuft);
        $('mu-spin').classList.toggle('hidden', !laeuft);
        var text = '', art = '';
        if (laeuft) {
            var p = PHASEN[lauf.phase] || PHASEN.lesen;
            text = T(p[0], p[1]);
        } else if (lauf.phase === 'fehler') {
            text = T('mu.run_failed', 'Lauf fehlgeschlagen: {f}', { f: lauf.fehler || '' }); art = 'fehler';
        } else if (lauf.phase === 'abgebrochen') {
            text = T('mu.run_aborted', 'Lauf abgebrochen.');
        } else if (lauf.phase === 'fertig' && lauf.ende) {
            text = T('mu.run_done', 'Letzter Lauf: {zeit}', { zeit: new Date(lauf.ende * 1000).toLocaleString() });
        }
        var e = $('mu-lauf-status');
        e.textContent = text;
        e.classList.toggle('is-fehler', art === 'fehler');
    }

    function einstellungenSpeichern() {
        var st = {};
        [['mu-fenster', 'fenster_tage'], ['mu-min-treffer', 'min_treffer'], ['mu-min-cluster', 'min_cluster']].forEach(function (p) {
            var v = parseInt($(p[0]).value, 10);
            if (!isNaN(v)) st[p[1]] = v;
        });
        return api('PATCH', '/api/muster/analysen/' + _meta.id, { einstellungen: st })
            .then(function (d) { _meta = d.analyse; });
    }

    function starten() {
        if (!_meta) return;
        einstellungenSpeichern().then(function () {
            return api('POST', '/api/muster/analysen/' + _meta.id + '/lauf', { sprache: window._lang === 'de' ? 'de' : 'en' });
        }).then(function () { return ladeAnalyse(_meta.id); })
          .catch(function (e) {
              var s = $('mu-lauf-status');
              s.textContent = e.message; s.classList.add('is-fehler');
          });
    }

    function abbrechen() {
        if (!_meta) return;
        api('DELETE', '/api/muster/analysen/' + _meta.id + '/lauf')
            .then(function () { return ladeAnalyse(_meta.id); })
            .catch(function (e) { melde('mu-lauf-status', e.message, 'fehler'); });
    }

    function pollen() {
        if (_poll) { clearTimeout(_poll); _poll = null; }
        if (!_meta || !(_meta.lauf && _meta.lauf.laeuft)) return;
        var aid = _meta.id;
        _poll = setTimeout(function () {
            api('GET', '/api/muster/analysen/' + encodeURIComponent(aid)).then(function (d) {
                if (!_meta || _meta.id !== aid) return;
                var lief = _meta.lauf && _meta.lauf.laeuft;
                _meta = d.analyse;
                zeichneLauf(); zeichneZonen();
                if (lief && !(_meta.lauf && _meta.lauf.laeuft)) ladeErgebnis();
                pollen();
            }).catch(function () { pollen(); });
        }, 3000);
    }

    // ── Ergebnis ────────────────────────────────────────────────────────
    function ladeErgebnis() {
        if (!_meta) return;
        var aid = _meta.id;
        api('GET', '/api/muster/analysen/' + aid + '/ergebnis').then(function (d) {
            if (!_meta || _meta.id !== aid) return;
            _ergebnis = d.ergebnis || null;
            zeichneErgebnis();
        }).catch(function () { });
    }

    function qName(qid) {
        var q = ((_meta && _meta.quellen) || []).filter(function (x) { return x.id === qid; })[0];
        return q ? q.name : qid;
    }

    function belegeHtml(belege) {
        if (!belege || !belege.length) return '';
        return '<div class="mu-belege">' + belege.map(function (b) {
            return '<button class="mu-beleg" type="button" data-aktion="beleg" data-q="' + esc(b.q) + '" data-d="' + esc(b.d) + '" title="' + esc(b.titel) + '">' +
                '<span class="mu-beleg-datum">' + esc(b.datum || '–') + '</span>' + esc(qName(b.q)) + ': ' + esc(b.titel) + '</button>';
        }).join('') + '</div>';
    }

    // Wochenbalken; `marke` = Index der Woche des Ereignisses (oder -1).
    function reiheHtml(reihe, marke) {
        if (!reihe || !reihe.wochen || !reihe.wochen.length) return '';
        var w = reihe.wochen, n = w.length, max = Math.max.apply(null, w.concat([1]));
        var b = 100 / n, h = 40;
        var balken = w.map(function (v, i) {
            var hh = Math.round(v / max * h);
            return '<rect class="is-balken" x="' + (i * b + b * 0.1).toFixed(2) + '" y="' + (h - hh + 3) + '" width="' + (b * 0.8).toFixed(2) + '" height="' + hh + '"><title>' +
                esc(T('mu.week', 'Woche ab {d}: {n}', { d: wocheAb(reihe.start, i), n: v })) + '</title></rect>';
        }).join('');
        var m = marke >= 0 ? '<line class="is-marke" x1="' + (marke * b).toFixed(2) + '" x2="' + (marke * b).toFixed(2) + '" y1="0" y2="46"/>' : '';
        return '<div class="mu-reihe"><svg viewBox="0 0 100 46" preserveAspectRatio="none" role="img" aria-label="' +
            esc(T('mu.chart', 'Verlauf je Woche')) + '">' + balken + m + '</svg></div>';
    }
    function wocheAb(start, i) {
        var d = new Date(start + 'T00:00:00');
        d.setDate(d.getDate() + i * 7);
        return d.toLocaleDateString();
    }

    function befund(kennung, titel, text, zusatz) {
        return '<div class="mu-befund"><div class="mu-befund-kopf"><span class="mu-kennung">' + esc(kennung) + '</span>' +
            '<span class="mu-befund-titel">' + titel + '</span></div>' +
            (text ? '<div class="mu-befund-text">' + text + '</div>' : '') + (zusatz || '') + '</div>';
    }
    function leer(t) { return '<div class="mu-leer">' + esc(t) + '</div>'; }
    function p(x) { return x < 0.001 ? x.toExponential(1) : x.toFixed(3); }

    function zeichneErgebnis() {
        var karte = $('mu-ergebnis-karte');
        if (!_meta || !_ergebnis) { karte.classList.add('hidden'); return; }
        karte.classList.remove('hidden');
        var e = _ergebnis, bef = e.befunde || {};
        $('mu-statistik').innerHTML = (e.statistik || []).map(function (s) {
            return '<div class="mu-stat"><strong>' + esc(s.name) + '</strong>' +
                esc(T('mu.stat', '{n} Dokumente, {d} mit Datum', { n: s.dokumente, d: s.datiert })) +
                (s.von ? '<br>' + esc(s.von) + ' – ' + esc(s.bis) : '') + '</div>';
        }).join('');
        $('mu-hinweise').innerHTML = (e.hinweise || []).map(function (h) { return '<li>' + esc(h) + '</li>'; }).join('');

        var hyp = (e.deutung && e.deutung.hypothesen) || [];
        $('mu-hypothesen').innerHTML = hyp.length ? hyp.map(function (h, i) {
            var sich = { hoch: T('mu.conf_high', 'hohe Sicherheit'), mittel: T('mu.conf_mid', 'mittlere Sicherheit'), niedrig: T('mu.conf_low', 'niedrige Sicherheit') }[h.sicherheit] || h.sicherheit;
            return '<div class="mu-befund"><div class="mu-befund-kopf"><span class="mu-kennung">H' + (i + 1) + '</span>' +
                '<span class="mu-befund-titel">' + esc(h.titel) + '</span>' +
                '<span class="mu-sicherheit is-' + esc(h.sicherheit) + '">' + esc(sich) + '</span></div>' +
                '<div class="mu-befund-text">' + esc(h.aussage) + '</div>' +
                (h.pruefen ? '<div class="mu-befund-text"><strong>' + esc(T('mu.check', 'Prüfen:')) + '</strong> ' + esc(h.pruefen) + '</div>' : '') +
                '<div class="mu-befund-text">' + esc(T('mu.based_on', 'Gestützt auf:')) + ' ' + h.befunde.map(esc).join(', ') + '</div></div>';
        }).join('') : leer(T('mu.no_hyp', 'Keine Hypothesen (zu wenige Befunde oder kein Modell verfügbar).'));

        $('mu-zeit').innerHTML = (bef.zeit || []).length ? bef.zeit.map(function (f, i) {
            var titel = '„' + esc(f.begriff) + '“ ' + esc(T('mu.in', 'in')) + ' ' + esc(qName(f.wirkung.q)) + ' ' +
                esc(T('mu.after', 'nach')) + ' ' + esc(qName(f.ereignis.q)) + ' ' + esc(T('mu.on', 'am')) + ' ' + esc(f.ereignis.datum);
            var text = esc(T('mu.zeit_text', '{v} Dokumente in den {w} Tagen davor, {n} danach (Faktor {f} gegenüber dem Gesamtvolumen, p = {p}).',
                { v: f.wirkung.vorher, w: f.fenster, n: f.wirkung.nachher, f: f.faktor, p: p(f.p) })) +
                (f.gleich && f.gleich.length ? '<br>' + esc(T('mu.same', 'Gleichbedeutend:')) + ' ' + f.gleich.map(esc).join(', ') : '');
            var marke = Math.floor(4 * f.fenster / 7);
            return befund('z' + (i + 1), titel, text,
                reiheHtml(f.reihe, marke) +
                '<div class="mu-befund-text">' + esc(T('mu.event', 'Ereignis:')) + '</div>' + belegeHtml(f.ereignis.belege) +
                '<div class="mu-befund-text">' + esc(T('mu.afterwards', 'Danach:')) + '</div>' + belegeHtml(f.wirkung.belege));
        }).join('') : leer(T('mu.no_zeit', 'Keine zeitliche Häufung gefunden.'));

        var clusterNach = {};
        (bef.cluster || []).forEach(function (c) { clusterNach[c.nr] = c; });
        $('mu-welle').innerHTML = (bef.welle || []).length ? bef.welle.map(function (w, i) {
            var c = clusterNach[w.cluster] || {};
            var titel = esc(c.name || (c.begriffe || []).slice(0, 3).join(', ')) + ' (' + esc(qName(w.q)) + ')';
            var text = esc(T('mu.welle_text', 'Ab {d}: {n} Dokumente in {w} Tagen, davor {v} (p = {p}).',
                { d: w.start, n: w.nachher, w: w.fenster, v: w.vorher, p: p(w.p) }));
            var ausl = (w.ausloeser || []).length
                ? '<div class="mu-befund-text">' + esc(T('mu.triggers', 'Mögliche Auslöser davor (gemeinsame Begriffe):')) + '</div>' +
                  '<div class="mu-belege">' + w.ausloeser.map(function (a) {
                      return '<button class="mu-beleg" type="button" data-aktion="beleg" data-q="' + esc(a.q) + '" data-d="' + esc(a.d) + '" title="' + esc(a.titel) + '">' +
                          '<span class="mu-beleg-datum">' + esc(a.datum || '–') + '</span>' + esc(qName(a.q)) + ': ' + esc(a.titel) +
                          ' <span class="mu-beleg-datum">[' + (a.gemeinsam || []).map(esc).join(', ') + ']</span></button>';
                  }).join('') + '</div>'
                : '<div class="mu-befund-text">' + esc(T('mu.no_triggers', 'Kein Dokument einer anderen Quelle davor teilt Begriffe mit diesem Cluster.')) + '</div>';
            return befund('w' + (i + 1) + ' · c' + w.cluster, titel, text, reiheHtml(c.reihe, -1) + ausl);
        }).join('') : leer(T('mu.no_welle', 'Keine plötzliche Welle gefunden.'));

        $('mu-quer').innerHTML = (bef.quer || []).length ? bef.quer.map(function (f, i) {
            var text = f.quellen.map(function (x) {
                return esc(qName(x.q)) + ': ' + esc(T('mu.n_of', '{n} von {m}', { n: x.anzahl, m: x.von }));
            }).join(' · ') + (f.gleich && f.gleich.length ? '<br>' + esc(T('mu.same', 'Gleichbedeutend:')) + ' ' + f.gleich.map(esc).join(', ') : '');
            var belege = [];
            f.quellen.forEach(function (x) { belege = belege.concat(x.belege.slice(0, 3)); });
            return befund('q' + (i + 1), '„' + esc(f.begriff) + '“', text, belegeHtml(belege));
        }).join('') : leer(T('mu.no_quer', 'Keine Begriffe, die in mehreren Quellen vorkommen (erst ab zwei Quellen).'));

        $('mu-cluster').innerHTML = (bef.cluster || []).length ? bef.cluster.map(function (c) {
            var titel = esc(c.name || c.begriffe.slice(0, 3).join(', ')) + ' (' + esc(qName(c.q)) + ')';
            var text = esc(T('mu.cluster_text', '{n} Dokumente', { n: c.groesse })) + (c.von ? ' · ' + esc(c.von) + ' – ' + esc(c.bis) : '') +
                '<br>' + esc(T('mu.terms', 'Begriffe:')) + ' ' + c.begriffe.map(esc).join(', ');
            return befund('c' + c.nr, titel, text, reiheHtml(c.reihe, -1) + belegeHtml(c.belege.slice(0, 6)));
        }).join('') : leer(T('mu.no_cluster', 'Keine Themen-Cluster gefunden.'));
    }

    // ── Beleg im Volltext ───────────────────────────────────────────────
    function belegOeffnen(qid, did) {
        api('GET', '/api/muster/analysen/' + _meta.id + '/dokument?q=' + encodeURIComponent(qid) + '&d=' + encodeURIComponent(did))
            .then(function (d) {
                var dok = d.dokument || {};
                $('mu-dialog-titel').textContent = dok.titel || did;
                $('mu-dialog-meta').textContent = [qName(qid), dok.datum ? dok.datum + (dok.datum_quelle ? ' (' + dok.datum_quelle + ')' : '') : T('mu.no_date', 'ohne Datum'), dok.herkunft || ''].filter(Boolean).join(' · ');
                $('mu-dialog-text').textContent = dok.text || '';
                $('mu-dialog').classList.remove('hidden');
                $('mu-dialog-zu').focus();
            }).catch(function (e) { melde('mu-analyse-status', e.message, 'fehler'); });
    }
    function dialogZu() { $('mu-dialog').classList.add('hidden'); }

    // ── Zeichnen + Bindung ──────────────────────────────────────────────
    function zeichneAlles() {
        var da = !!_meta;
        ['mu-quellen-karte', 'mu-lauf-karte'].forEach(function (id) { $(id).classList.toggle('hidden', !da); });
        if (!da) { $('mu-ergebnis-karte').classList.add('hidden'); return; }
        zeichneZonen(); zeichneLauf(); zeichneErgebnis();
    }

    function binde() {
        $('mu-umbenennen').innerHTML = icon('pencil');
        $('mu-loeschen').innerHTML = icon('trash');
        $('mu-dialog-zu').innerHTML = icon('close');
        $('mu-analyse').addEventListener('change', function () { ladeAnalyse(this.value); });
        $('mu-neu').addEventListener('click', neueAnalyse);
        $('mu-neu-name').addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); neueAnalyse(); } });
        $('mu-umbenennen').addEventListener('click', umbenennen);
        $('mu-loeschen').addEventListener('click', loeschen);
        $('mu-start').addEventListener('click', starten);
        $('mu-abbrechen').addEventListener('click', abbrechen);
        $('mu-dialog-zu').addEventListener('click', dialogZu);
        document.addEventListener('keydown', function (e) { if (e.key === 'Escape') dialogZu(); });
        $('mu-datei').addEventListener('change', function () {
            if (_zielQuelle) hochladen(_zielQuelle, this.files);
            this.value = '';
        });

        // Klapp-Karten (Kopfzeile ohne Bedienelemente – Ausnahme trotzdem gesetzt)
        Array.prototype.forEach.call(document.querySelectorAll('.mu-card-head'), function (h) {
            function klapp(e) {
                if (e.target.closest('button, input, label, a, select')) return;
                var k = h.parentNode;
                k.classList.toggle('is-zu');
                h.setAttribute('aria-expanded', k.classList.contains('is-zu') ? 'false' : 'true');
            }
            h.addEventListener('click', klapp);
            h.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); klapp(e); } });
        });

        // Delegiert: Zonen und Belege entstehen erst beim Zeichnen.
        document.addEventListener('click', function (e) {
            var z = e.target.closest ? e.target.closest('[data-aktion]') : null;
            if (!z) return;
            var a = z.getAttribute('data-aktion'), q = z.getAttribute('data-q');
            if (a === 'waehlen') { _zielQuelle = q; $('mu-datei').click(); }
            else if (a === 'q-neu') quelleNeu();
            else if (a === 'q-umbenennen') quelleUmbenennen(q);
            else if (a === 'q-loeschen') quelleLoeschen(q);
            else if (a === 'leeren') quelleLeeren(q);
            else if (a === 'gruppen') {
                _offeneGruppen = _offeneGruppen === q ? null : q;
                ladeGruppen().then(zeichneZonen);
            }
            else if (a === 'gruppen-speichern') gruppenSpeichern(q);
            else if (a === 'repo') {
                _offenesRepo = _offenesRepo === q ? null : q;
                zeichneZonen();
                var rf = document.querySelector('[data-repo-adresse="' + q + '"]');
                if (rf) rf.focus();
            }
            else if (a === 'repo-holen') repoHolen(q);
            else if (a === 'beleg') belegOeffnen(q, z.getAttribute('data-d'));
            else if (a === 'formate') {
                // Die Liste steht direkt unter den Zonen; oeffnen und den Fokus auf
                // ihre Kopfzeile setzen (kein scrollIntoView – Register).
                var f = $('mu-formate');
                if (f) { f.open = true; var s = f.querySelector('summary'); if (s) s.focus({ preventScroll: true }); }
            }
        });
        document.addEventListener('keydown', function (e) {
            if (e.key !== 'Enter' && e.key !== ' ') return;
            var z = e.target.closest ? e.target.closest('[data-aktion="waehlen"]') : null;
            if (z) { e.preventDefault(); _zielQuelle = z.getAttribute('data-q'); $('mu-datei').click(); }
            if (e.key === 'Enter' && e.target.id === 'mu-q-neu-name') { e.preventDefault(); quelleNeu(); }
            if (e.key === 'Enter' && e.target.getAttribute && e.target.getAttribute('data-repo-adresse')) {
                e.preventDefault(); repoHolen(e.target.getAttribute('data-repo-adresse'));
            }
        });
        var zonen = $('mu-zonen');
        ['dragenter', 'dragover'].forEach(function (typ) {
            zonen.addEventListener(typ, function (e) {
                var z = e.target.closest('[data-zone]');
                if (!z) return;
                e.preventDefault();
                z.classList.add('is-ueber');
            });
        });
        zonen.addEventListener('dragleave', function (e) {
            var z = e.target.closest('[data-zone]');
            if (z && !z.contains(e.relatedTarget)) z.classList.remove('is-ueber');
        });
        zonen.addEventListener('drop', function (e) {
            var z = e.target.closest('[data-zone]');
            if (!z) return;
            e.preventDefault();
            z.classList.remove('is-ueber');
            hochladen(z.getAttribute('data-zone'), e.dataTransfer && e.dataTransfer.files);
        });

        $('mu-portal-btn').addEventListener('click', toPortal);
        $('mu-logout-btn').addEventListener('click', function () {
            if (window.jarvisLogout) { window.jarvisLogout(); return; }
            var _abmeldung = window.JarvisSession ? window.JarvisSession.logout() : Promise.resolve();
            TOKEN_KEYS.forEach(function (k) { try { localStorage.removeItem(k); } catch (e) { } });
            Promise.resolve(_abmeldung).catch(function () {})
                .then(function () { window.location.replace('/'); });
        });
        // Sprachwechsel: Zonen und Befunde sind JS-Texte. Vergleich, weil das
        // Ereignis bei JEDEM applyLang() feuert (Endlosschleifen-Lehre /tracks).
        var lang = window._lang;
        window.addEventListener('jarvis-lang-changed', function () {
            if (window._lang === lang) return;
            lang = window._lang;
            if (_meta) zeichneAlles();
        });
    }

    function start() {
        if (!token()) { toPortal(); return; }
        fetch('/api/me', { headers: kopf() })
            .then(function (r) { return r.ok ? r.json() : null; })
            .then(function (d) {
                if (!d) { toPortal(); return; }
                // Fail-closed: fehlt `permissions`, gilt "nicht freigegeben".
                if (!d.permissions || !d.permissions.muster) { toPortal(); return; }
                $('mu-app').classList.remove('hidden');
                binde();
                ladeGruppen();
                return ladeListe();
            })
            .catch(function () { toPortal(); });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', start);
    } else {
        start();
    }

    // Fuer Tests und die Konsole
    window.jarvisMuster = {
        ladeListe: ladeListe, ladeAnalyse: ladeAnalyse, hochladen: hochladen, starten: starten,
        zeichneErgebnis: zeichneErgebnis, _setzen: function (m, e) { _meta = m; _ergebnis = e; zeichneAlles(); }
    };
})();
