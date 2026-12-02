/**
 * Jarvis Knowledge Manager – Frontend-Steuerung für Wissen-Tab
 */

class JarvisKnowledgeManager {
    constructor() {
        this._pollInterval = null;

        // Buttons verbinden
        const btnReindex = document.getElementById('btn-kb-reindex');
        const btnCreateFolder = document.getElementById('btn-kb-create-folder');

        // Ein Knopf, zwei Funktionen: solange die Indizierung laeuft, bricht er ab.
        if (btnReindex) btnReindex.addEventListener('click', () => {
            if (this._indexRunning) this.cancelReindex();
            else this.reindex();
        });
        if (btnCreateFolder) btnCreateFolder.addEventListener('click', () => this.createFolder());

        // ⚠ DELEGIERT, nicht je Knopf: der Knopf "Wissensabgleich anlegen"
        // entsteht erst beim Zeichnen der Statistik-Kachel und verschwindet
        // bei jedem Neuzeichnen. Direkt gebunden waere der Handler danach weg -
        // und der Knopf saehe funktionsfaehig aus, ohne zu wirken.
        document.addEventListener('click', (e) => {
            const b = e.target && e.target.closest
                ? e.target.closest('#kb-autoindex-restore') : null;
            if (b) { e.preventDefault(); this.restoreAutoIndex(); }
        });

        // Enter-Taste im Eingabefeld
        const folderInput = document.getElementById('kb-folder-input');
        if (folderInput) {
            folderInput.addEventListener('keydown', (e) => {
                if (e.key === 'Enter') this.createFolder();
            });
        }
    }

    // ─── Init (wird beim Tab-Wechsel aufgerufen) ──────────────────────

    async init() {
        // ZUERST: laeuft gerade eine Indizierung? Der Endpunkt antwortet in
        // Millisekunden, waehrend Stats/Mounts (Netzfreigaben!) Sekunden brauchen
        // koennen – stand die Pruefung am Ende, sah der Tab sekundenlang so aus,
        // als passiere nichts. Nicht awaiten: die Anzeige kommt, sobald sie da ist.
        this._checkRunningIndex();
        this._startStatusHeartbeat();
        // Der Rest ist voneinander unabhaengig und laeuft parallel.
        await Promise.all([
            this.fetchStats(),
            this.initGroups(),
            this.initWebDAV(),
            this.initMounts(),
        ]);
    }

    /** Erkennt einen Reindex, der von einem ANDEREN Rechner/Browser gestartet
     *  wurde. Ohne das zeigt ein Client, der den Tab schon vorher offen hatte,
     *  dauerhaft seinen eingefrorenen Stand (z.B. 16453 Chunks, waehrend der
     *  laufende Neuaufbau real erst bei 9715 ist). */
    _startStatusHeartbeat() {
        if (this._heartbeatTimer) return;
        this._heartbeatTimer = setInterval(() => this._heartbeatTick(), 8000);
    }

    async _heartbeatTick() {
        // Nur arbeiten, wenn der Wissen-Tab wirklich sichtbar ist.
        const tab = document.getElementById('settings-tab-knowledge');
        if (!tab || tab.style.display === 'none') return;
        // Laeuft bereits das feine Fortschritts-Polling? Dann macht das die Arbeit.
        if (this._progressTimer) return;
        try {
            const resp = await fetch('/api/knowledge/index_progress', {
                headers: { 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) }
            });
            if (!resp.ok) return;
            const p = await resp.json();
            if (p.running) {
                this._ensureStatsSectionOpen();
                this._showProgressBar();
                this._updateProgressBar(p);
                this._setIndexRunning(true);
                this._startProgressPolling();
            } else if (this._sawRunning) {
                // Lauf ist (anderswo) zu Ende gegangen -> Kacheln angleichen.
                this._sawRunning = false;
                await this.fetchStats();
            }
            if (p.running) this._sawRunning = true;
        } catch (_) {}
    }

    // ─── Wissensgruppen (logische Tags) ───────────────────────────────

    async initGroups() {
        if (!window.KbGroups) return;
        await window.KbGroups.load();
        this._renderGroupsOverview();
        // Gruppen-Auswahl fuer "Ordner neu anlegen" (Speicherordner-Zuordnung)
        window.KbGroups.renderCheckboxes(document.getElementById('kb-folder-groups'), []);
        // Die Massenzuordnungs-Tabelle (▦) wurde nach /wissen -> "Massenzuordnung"
        // verschoben (nur fuer globale Wissens-Editoren).
    }

    _renderGroupsOverview() {
        const el = document.getElementById('kb-groups-overview');
        if (!el || !window.KbGroups) return;
        const KG = window.KbGroups;
        const T = (k, d) => (window.t && window.t(k)) || d;
        const rows = KG.all().map(g => {
            const ed = this._editorsSummary(g) + this._foldersSummary(g);
            return `
            <div class="kb-grp-manage-row" data-gid="${KG.esc(g.id)}" draggable="true">
                <span class="kb-grp-drag" title="${T('kbgroups.drag_title', 'Ziehen zum Sortieren')}">⋮⋮</span>
                <input type="color" class="kb-grp-color-input" value="${KG.esc(g.color)}" title="${T('kbgroups.color', 'Farbe ändern')}">
                <span class="kb-grp-manage-name" title="${T('kbgroups.show_files', 'Dokumente anzeigen')}">${KG.esc(g.name)}${ed}</span>
                <span class="kb-grp-count">${g.count}</span>
                <span class="kb-grp-manage-spacer"></span>
                <button class="kb-grp-manage-btn kb-grp-perms" title="${T('kbgroups.perms', 'Berechtigungen verwalten')}">🔐</button>
                <button class="kb-grp-manage-btn kb-grp-rename" title="${T('kbgroups.rename', 'Umbenennen')}">${JarvisIcons.pencil()}</button>
                <button class="kb-grp-manage-btn kb-grp-delete" title="${T('kbgroups.delete', 'Löschen')}">${JarvisIcons.trash()}</button>
            </div>`;
        }).join('');
        const ung = KG.ungroupedCount();
        const ungRow = (ung != null) ? `
            <div class="kb-grp-manage-row kb-grp-row-ung">
                <span class="kb-grp-dot" style="background:var(--text-secondary);"></span>
                <span class="kb-grp-manage-name" title="${T('kbgroups.show_files', 'Dokumente anzeigen')}">${T('kbgroups.ungrouped', 'ungruppiert')}</span>
                <span class="kb-grp-count">${ung}</span>
            </div>` : '';
        // Der Dateikasten kann gerade IN der Liste stehen (unter seiner Zeile) –
        // vor dem Neuaufbau heimholen, sonst loescht innerHTML ihn mit.
        const filesBox = document.getElementById('kb-groups-files');
        if (filesBox && el.contains(filesBox)) el.after(filesBox);
        el.innerHTML = `
            <div class="kb-grp-manage">
                <div class="kb-grp-add-row">
                    <input data-tabfill-nein="Beschreibung dessen, was hineingehoert – kein Wert" type="text" id="kb-grp-new-name" class="kb-input" placeholder="${T('kbgroups.new_ph', 'Neue Gruppe…')}">
                    <input type="color" id="kb-grp-new-color" class="kb-grp-color-input" value="#3b82f6" title="${T('kbgroups.color', 'Farbe')}">
                    <button id="kb-grp-add-btn" class="kb-btn-action">${T('kbgroups.add', '+ Hinzufügen')}</button>
                </div>
                <div class="kb-grp-manage-list">${rows}${ungRow}</div>
            </div>`;

        const addBtn = document.getElementById('kb-grp-add-btn');
        if (addBtn) addBtn.onclick = () => this._addGroup();
        const nameInp = document.getElementById('kb-grp-new-name');
        if (nameInp) nameInp.addEventListener('keydown', e => { if (e.key === 'Enter') this._addGroup(); });

        el.querySelectorAll('.kb-grp-manage-row[data-gid]').forEach(row => {
            const gid = row.dataset.gid;
            row.querySelector('.kb-grp-manage-name').onclick = () => this._toggleGroupFiles(gid);
            row.querySelector('.kb-grp-color-input').onchange = (e) => this._setGroupColor(gid, e.target.value);
            row.querySelector('.kb-grp-perms').onclick = () => this._editGroupPermissions(gid);
            row.querySelector('.kb-grp-rename').onclick = () => this._renameGroup(gid);
            row.querySelector('.kb-grp-delete').onclick = () => this._deleteGroup(gid);
        });

        // "ungruppiert"-Zeile: Klick zeigt die Dateien ohne Gruppen-Zuordnung
        const ungName = el.querySelector('.kb-grp-row-ung .kb-grp-manage-name');
        if (ungName) ungName.onclick = () => this._toggleGroupFiles(this._UNG_KEY);

        this._initGroupReorder(el.querySelector('.kb-grp-manage-list'));
        // War ein Dateikasten offen, sitzt er nach dem Neuaufbau wieder unter seiner Zeile.
        if (this._grpFilesKey) this._placeGroupFiles(this._grpFilesKey);
    }

    // ── Dateikasten direkt unter der angeklickten Gruppenzeile ───────────
    // Es gibt nur EIN #kb-groups-files; es wandert unter die Zeile, deren Dateien
    // es zeigt (Muster wie die Entwurfs-Vorschau in wissen.js). Heimatplatz ist
    // direkt hinter #kb-groups-overview.
    get _UNG_KEY() { return '\u0000ungrouped'; }

    _groupRowFor(key) {
        const el = document.getElementById('kb-groups-overview');
        if (!el) return null;
        if (key === this._UNG_KEY) return el.querySelector('.kb-grp-row-ung');
        return [...el.querySelectorAll('.kb-grp-manage-row[data-gid]')]
            .find(r => r.dataset.gid === key) || null;
    }

    // Setzt den Kasten unter die Zeile von `key`. Gibt es die Zeile nicht mehr
    // (Gruppe geloescht), wird der Kasten geschlossen statt am Listenende zu stehen.
    _placeGroupFiles(key) {
        const box = document.getElementById('kb-groups-files');
        const el = document.getElementById('kb-groups-overview');
        if (!box || !el) return null;
        const row = this._groupRowFor(key);
        if (!row) {
            el.after(box);
            box.style.display = 'none';
            this._grpFilesKey = null;
            return null;
        }
        row.after(box);
        this._grpFilesKey = key;
        return box;
    }

    _toggleGroupFiles(key) {
        const box = document.getElementById('kb-groups-files');
        if (box && this._grpFilesKey === key && box.style.display !== 'none') {
            box.style.display = 'none';
            this._grpFilesKey = null;
            return;
        }
        if (key === this._UNG_KEY) this._showUngroupedFiles();
        else this._showGroupFiles(key);
    }

    // ── Drag & Drop Sortierung der Wissensgruppen ─────────────────────────
    // Zeile am ⋮⋮-Griff (oder frei) ziehen; beim Ablegen wird die neue
    // Reihenfolge als order-Feld (0..n) via PATCH persistiert.
    _initGroupReorder(list) {
        if (!list) return;
        let dragRow = null;

        list.querySelectorAll('.kb-grp-manage-row[data-gid]').forEach(row => {
            row.addEventListener('dragstart', (e) => {
                // Nicht aus Eingabefeldern/Buttons heraus ziehen (Farbwähler etc.)
                if (e.target.closest && e.target.closest('input, button')) { e.preventDefault(); return; }
                dragRow = row;
                row.classList.add('kb-grp-dragging');
                // Der offene Dateikasten steht zwischen den Zeilen und wuerde beim
                // Umsortieren von seiner Zeile getrennt – waehrend des Ziehens weg.
                const fb = document.getElementById('kb-groups-files');
                if (fb && list.contains(fb)) fb.style.display = 'none';
                e.dataTransfer.effectAllowed = 'move';
                try { e.dataTransfer.setData('text/plain', row.dataset.gid); } catch (_) { /* IE */ }
            });
            row.addEventListener('dragend', () => {
                row.classList.remove('kb-grp-dragging');
                list.querySelectorAll('.kb-grp-dropover').forEach(r => r.classList.remove('kb-grp-dropover'));
                if (this._grpFilesKey && this._placeGroupFiles(this._grpFilesKey)) {
                    document.getElementById('kb-groups-files').style.display = 'block';
                }
                if (dragRow) { dragRow = null; this._saveGroupOrder(list); }
            });
            row.addEventListener('dragover', (e) => {
                if (!dragRow || dragRow === row) return;
                e.preventDefault();
                e.dataTransfer.dropEffect = 'move';
                row.classList.add('kb-grp-dropover');
                // Ober-/Unterhalb der Zeilenmitte einsortieren
                const rect = row.getBoundingClientRect();
                const before = (e.clientY - rect.top) < rect.height / 2;
                row.parentNode.insertBefore(dragRow, before ? row : row.nextSibling);
            });
            row.addEventListener('dragleave', () => row.classList.remove('kb-grp-dropover'));
            row.addEventListener('drop', (e) => e.preventDefault());
        });
    }

    async _saveGroupOrder(list) {
        const KG = window.KbGroups;
        const ids = [...list.querySelectorAll('.kb-grp-manage-row[data-gid]')].map(r => r.dataset.gid);
        // Nur Gruppen patchen, deren Position sich geaendert hat
        const changed = ids.filter((gid, i) => {
            const g = KG.byId(gid);
            return g && g.order !== i;
        });
        if (!changed.length) return;
        try {
            await Promise.all(ids.map((gid, i) => {
                const g = KG.byId(gid);
                return (g && g.order !== i) ? KG.updateGroup(gid, { order: i }) : null;
            }));
            await this._refreshGroups();
            this._showNotification(window.t('kbgroups.order_saved') || 'Reihenfolge gespeichert', 'success');
        } catch (e) {
            this._showNotification(window.t('common.error') + ': ' + e.message, 'error');
            await this._refreshGroups();
        }
    }

    // Fasst die zusätzlichen Editoren einer Gruppe für die Anzeige in Klammern
    // hinter dem Gruppennamen zusammen (AD-Benutzer + Kurz-CN der AD-Gruppen).
    _editorsSummary(g) {
        const KG = window.KbGroups;
        const cn = (dn) => { const m = /^CN=([^,]+)/i.exec((dn || '').trim()); return m ? m[1] : (dn || '').trim(); };
        const users = (g.editors_users || '').split(',').map(s => s.trim()).filter(Boolean);
        const groups = (g.editors_group || '').split('\n').map(cn).filter(Boolean);
        const all = users.concat(groups);
        if (!all.length) return '';
        return ` <span class="kb-grp-editors" title="${KG.esc(all.join(', '))}">(${KG.esc(all.join(', '))})</span>`;
    }

    // Zeigt die der Gruppe zugeordneten Speicherordner (/wissen) hinter dem Namen.
    _foldersSummary(g) {
        const KG = window.KbGroups;
        const fl = g.folders || [];
        if (!fl.length) return '';
        return ` <span class="kb-grp-editors" title="${KG.esc(fl.join(', '))}">📁 ${KG.esc(fl.map(p => p.replace(/^data\//, '')).join(', '))}</span>`;
    }

    // ── Pro-Gruppe Berechtigungen (zusaetzliche AD-Editoren + Speicherordner) ──
    async _editGroupPermissions(gid) {
        const KG = window.KbGroups;
        const g = KG && KG.byId(gid);
        if (!g) return;
        const T = (k, d) => (window.t && window.t(k)) || d;
        const esc = KG.esc;

        // Konfigurierte Knowledge-Ordner fuer die Speicherordner-Auswahl laden
        let kbFolders = [];
        try {
            const resp = await fetch('/api/knowledge/stats', {
                headers: { 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) }
            });
            kbFolders = ((await resp.json()).folders || []).map(f => f.path);
        } catch (e) { /* Sektion zeigt dann nur den Hinweis */ }
        const assigned = new Set(g.folders || []);
        // ⚠ AUCH DIE ZUGEORDNETEN ORDNER ZEIGEN, DIE KEINE WURZEL SIND. Die Liste
        // aus /api/knowledge/stats kennt nur Wurzelordner (ohne Freigaben); ein
        // Unterordner als Speicherordner (2026-10-21) oder eine Freigabe stand
        // dadurch zwar in der Gruppe, war hier aber unsichtbar (gemeldet am
        // selben Tag). Sie stehen direkt unter ihrem Wurzelordner, die uebrigen
        // (Freigaben) am Ende.
        const ohneSlash = p => String(p || '').replace(/^\/+/, '');
        const wurzeln = new Set(kbFolders.map(ohneSlash));
        const extra = (g.folders || []).filter(f => !wurzeln.has(ohneSlash(f)));
        const angezeigt = [];
        kbFolders.forEach(p => {
            angezeigt.push({ p, unter: false });
            extra.filter(f => ohneSlash(f).startsWith(ohneSlash(p) + '/')).sort()
                .forEach(f => angezeigt.push({ p: f, unter: true }));
        });
        extra.filter(f => !angezeigt.some(a => a.p === f)).sort()
            .forEach(f => angezeigt.push({ p: f, unter: false }));
        const folderRows = angezeigt.length
            ? angezeigt.map(({ p, unter }) => `
                <label class="kb-grp-check" style="--grp:${esc(g.color)};${unter ? 'margin-left:22px;' : ''}">
                    <input type="checkbox" class="kbgrp-perm-folder" value="${esc(p)}"${assigned.has(p) ? ' checked' : ''}>
                    <span>${unter ? '↳ ' : ''}📁 ${esc(unter ? this._anzeigePfad(p) : p)}</span>
                </label>`).join('')
            : `<span class="kb-hint" style="margin:0;">${T('knowledge.no_folders', 'Keine Ordner konfiguriert')}</span>`;

        // Bestehendes Modal entfernen (frischer State pro Aufruf)
        const old = document.getElementById('kbgrp-perm-modal');
        if (old) old.remove();

        const m = document.createElement('div');
        m.id = 'kbgrp-perm-modal';
        m.className = 'modal';
        m.style.zIndex = '10001';
        m.innerHTML = `
            <div class="modal-content glass" style="max-width:620px;">
                <div class="modal-header">
                    <h2>${T('kbgroups.perms_title', 'Berechtigungen')} – ${esc(g.name)}</h2>
                    <div style="display:flex;align-items:center;gap:8px;">
                        <button class="btn-icon" id="kbgrp-perm-close" aria-label="Schließen">
                            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg>
                        </button>
                    </div>
                </div>
                <div class="modal-body" style="overflow-y:auto;">
                    <p class="kb-hint" style="margin-top:0;">${T('kbgroups.perms_hint', '')}</p>
                    <label class="kb-grp-check" style="--grp:${esc(g.color)};margin:12px 0 4px;">
                        <input type="checkbox" id="kbgrp-perm-r-alle"${g.readers_alle === true ? ' checked' : ''}>
                        <span>${T('kbgroups.perms_r_alle', 'Lesen: alle angemeldeten Benutzer')}</span>
                    </label>
                    <p class="kb-hint" style="margin:0 0 4px;">${T('kbgroups.perms_r_alle_hint', '')}</p>
                    <div id="kbgrp-perm-r-felder">
                    <label class="kb-form-label" style="display:block;margin:12px 0 4px;">${T('kbgroups.perms_r_users', 'Nur lesen – AD-Benutzer')}</label>
                    <input type="text" id="kbgrp-perm-r-users" class="kb-input" style="width:100%;box-sizing:border-box;">
                    <label class="kb-form-label" style="display:block;margin:16px 0 4px;">${T('kbgroups.perms_r_groups', 'Nur lesen – AD-Gruppen')}</label>
                    <textarea id="kbgrp-perm-r-groups" class="kb-input" rows="2" style="width:100%;box-sizing:border-box;"></textarea>
                    </div>
                    <label class="kb-form-label" style="display:block;margin:16px 0 4px;">${T('kbgroups.perms_users', 'Lesen und Schreiben – AD-Benutzer')}</label>
                    <input type="text" id="kbgrp-perm-users" class="kb-input" style="width:100%;box-sizing:border-box;">
                    <label class="kb-form-label" style="display:block;margin:16px 0 4px;">${T('kbgroups.perms_groups', 'Lesen und Schreiben – AD-Gruppen')}</label>
                    <textarea id="kbgrp-perm-groups" class="kb-input" rows="2" style="width:100%;box-sizing:border-box;"></textarea>
                    <label class="kb-form-label" style="display:block;margin:16px 0 4px;">${T('kbgroups.folders_label', 'Speicherordner (/wissen)')}</label>
                    <p class="kb-hint" style="margin:0 0 6px;">${T('kbgroups.folders_hint',
                        'Nutzern dieser Gruppe werden auf der /wissen-Seite nur diese Ordner als Speicherziel angeboten. Ohne Auswahl hat die Gruppe dort kein Speicherziel.')}</p>
                    <div id="kbgrp-perm-folders" class="kb-grp-checks">${folderRows}</div>
                    <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:18px;">
                        <button type="button" id="kbgrp-perm-cancel" class="kb-btn-action">${T('common.cancel', 'Abbrechen')}</button>
                        <button type="button" id="kbgrp-perm-save" class="kb-btn-action kb-btn-primary">${T('common.save', 'Speichern')}</button>
                    </div>
                </div>
            </div>`;
        document.body.appendChild(m);

        const usersInp = m.querySelector('#kbgrp-perm-users');
        const groupsInp = m.querySelector('#kbgrp-perm-groups');
        const rUsersInp = m.querySelector('#kbgrp-perm-r-users');
        const rGroupsInp = m.querySelector('#kbgrp-perm-r-groups');
        const rAlleBox = m.querySelector('#kbgrp-perm-r-alle');
        // Werte VOR dem Attach setzen, damit die Chip-Liste sie sofort rendert.
        usersInp.value = g.editors_users || '';
        groupsInp.value = g.editors_group || '';
        rUsersInp.value = g.readers_users || '';
        rGroupsInp.value = g.readers_group || '';
        if (window.LdapPicker) {
            window.LdapPicker.attachField(usersInp, { kind: 'users', sep: ',' });
            window.LdapPicker.attachField(groupsInp, { kind: 'groups', sep: '\n' });
            window.LdapPicker.attachField(rUsersInp, { kind: 'users', sep: ',' });
            window.LdapPicker.attachField(rGroupsInp, { kind: 'groups', sep: '\n' });
        }

        // "Lesen: alle angemeldeten Benutzer" macht die beiden Nur-lesen-Felder
        // wirkungslos -> ausgegraut und nicht bedienbar (inert erfasst auch die
        // Chips und den Durchsuchen-Knopf des LdapPicker, die im selben Block
        // stehen). Die Eintraege bleiben erhalten und werden weiter gespeichert:
        // wer den Haken wieder entfernt, hat seine Liste zurueck.
        const rFelder = m.querySelector('#kbgrp-perm-r-felder');
        const lesenFelderSperren = () => {
            const aus = !!rAlleBox.checked;
            rFelder.inert = aus;
            rFelder.toggleAttribute('inert', aus);
            rFelder.setAttribute('aria-disabled', aus ? 'true' : 'false');
            rFelder.style.opacity = aus ? '0.45' : '';
        };
        rAlleBox.addEventListener('change', lesenFelderSperren);
        lesenFelderSperren();

        const close = () => m.remove();
        m.querySelector('#kbgrp-perm-close').onclick = close;
        m.querySelector('#kbgrp-perm-cancel').onclick = close;
        m.querySelector('#kbgrp-perm-save').onclick = async () => {
            const patch = {
                editors_users: (usersInp.value || '').trim(),
                editors_group: (groupsInp.value || '').trim(),
                readers_users: (rUsersInp.value || '').trim(),
                readers_group: (rGroupsInp.value || '').trim(),
                readers_alle: !!rAlleBox.checked,
            };
            // Speicherordner nur mitsenden, wenn geaendert (das Feld duerfen nur
            // globale Wissens-Editoren aendern – sonst lehnt der Server ab)
            // ⚠ DIE HAKEN SIND DIE GANZE WAHRHEIT – weil der Dialog jeden
            // zugeordneten Ordner zeigt (`angezeigt`, oben). Bis 2026-10-21 zeigte
            // er nur Wurzeln, und jedes Speichern nahm eine Freigabe-Verknuepfung
            // still wieder heraus; ein Nachtrag "nicht angebotene behalten" hielt
            // sie fest, blieb aber unsichtbar. Wer hier wieder filtert, muss die
            // Anzeige mitziehen, sonst geht beim Speichern verloren, was man
            // nicht sieht.
            const pickedFolders = [...m.querySelectorAll('.kbgrp-perm-folder:checked')].map(c => c.value);
            const before = (g.folders || []).slice().sort().join(',');
            if (pickedFolders.slice().sort().join(',') !== before) patch.folders = pickedFolders;
            const res = await KG.updateGroup(gid, patch);
            if (res && res.ok) {
                await this._refreshGroups();
                this._showNotification(T('kbgroups.perms_saved', 'Berechtigungen gespeichert'), 'success');
                close();
            } else {
                this._showNotification((res && res.error) || T('kbgroups.perms_err', 'Fehler beim Speichern'), 'error');
            }
        };
        requestAnimationFrame(() => m.classList.add('open'));
    }

    async _refreshGroups() {
        await window.KbGroups.load();
        this._renderGroupsOverview();
        window.KbGroups.renderCheckboxes(document.getElementById('kb-folder-groups'), []);
        // Bis 2026-12-01 meldete diese Stelle 'jarvis-kbgroups-geaendert' an
        // /wissen (Verwaltung auf derselben Seite). Seit sie wieder in den
        // Einstellungen steht, holt /wissen den Bereich beim Zurueckkehren in
        // den Tab neu (visibilitychange in wissen.js) – das Ereignis hatte
        // keinen Empfaenger mehr und ist entfallen.
    }

    async _addGroup() {
        const nameEl = document.getElementById('kb-grp-new-name');
        const colorEl = document.getElementById('kb-grp-new-color');
        const name = (nameEl && nameEl.value || '').trim();
        if (!name) return;
        const res = await window.KbGroups.createGroup(name, colorEl ? colorEl.value : '#64748b');
        if (res && res.ok) {
            await this._refreshGroups();
            this._showNotification(window.t('kbgroups.added') || 'Gruppe angelegt', 'success');
        } else {
            this._showNotification((res && res.error) || window.t('knowledge.err_create'), 'error');
        }
    }

    async _renameGroup(gid) {
        const g = window.KbGroups.byId(gid);
        const cur = g ? g.name : '';
        const name = prompt(window.t('kbgroups.rename_prompt') || 'Neuer Name:', cur);
        if (name == null) return;
        const trimmed = name.trim();
        if (!trimmed || trimmed === cur) return;
        const res = await window.KbGroups.updateGroup(gid, { name: trimmed });
        if (res && res.ok) await this._refreshGroups();
        else this._showNotification((res && res.error) || window.t('common.error'), 'error');
    }

    async _setGroupColor(gid, color) {
        const res = await window.KbGroups.updateGroup(gid, { color });
        if (res && res.ok) await this._refreshGroups();
    }

    async _deleteGroup(gid) {
        const g = window.KbGroups.byId(gid);
        const nm = g ? g.name : gid;
        const msg = (window.t('kbgroups.delete_confirm')
            || 'Gruppe „{name}" löschen? Die Zuordnungen zu dieser Gruppe gehen verloren (die Dokumente bleiben erhalten).').replace('{name}', nm);
        if (!confirm(msg)) return;
        const ok = await window.KbGroups.deleteGroup(gid);
        if (ok) {
            const box = document.getElementById('kb-groups-files');
            if (box) box.style.display = 'none';
            this._grpFilesKey = null;
            await this._refreshGroups();
            this._showNotification(window.t('kbgroups.deleted') || 'Gruppe gelöscht', 'success');
        } else {
            this._showNotification(window.t('knowledge.err_delete'), 'error');
        }
    }

    // Loescht EINE Wissensdatei physisch (nicht nur die Gruppenzuordnung) – mit
    // demselben Bestaetigungsdialog wie in der Ungruppiert-/Ordner-Ansicht. Das
    // Backend raeumt dabei TF-IDF-Index, FAISS UND Gruppen-Zuordnung mit auf,
    // damit die Zaehler danach stimmen. onDone() frischt die jeweilige Ansicht auf.
    async _confirmDeleteKbFile(path, onDone) {
        const KG = window.KbGroups;
        if (!confirm((window.t('knowledge.file_delete_confirm') || 'Datei „{name}" wirklich löschen?')
                .replace('{name}', KG.baseName(path)))) return false;
        try {
            const r = await fetch('/api/knowledge/files', {
                method: 'DELETE',
                headers: { 'Content-Type': 'application/json',
                           'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) },
                body: JSON.stringify({ path })
            });
            if (!r.ok) { const e = await r.json().catch(() => ({})); throw new Error(e.error || ('HTTP ' + r.status)); }
            this._showNotification(window.t('knowledge.file_deleted') || 'Datei gelöscht', 'success');
            if (onDone) await onDone();
            this.fetchStats && this.fetchStats();
            return true;
        } catch (e) {
            this._showNotification((window.t('common.error') || 'Fehler') + ': ' + e.message, 'error');
            return false;
        }
    }

    async _showGroupFiles(gid) {
        if (!window.KbGroups || !this._placeGroupFiles(gid)) return;
        const box = document.getElementById('kb-groups-files');
        const KG = window.KbGroups;
        box.style.display = 'block';
        box.innerHTML = `<div class="kb-files-loading">${window.t('knowledge.loading') || 'Lädt…'}</div>`;
        const map = await KG.getMap();
        const files = Object.keys(map).filter(p => (map[p] || []).includes(gid));
        const title = `<div class="kb-grp-files-head">${KG.pillHtml(gid)}
            <span class="kb-hint" style="margin:0;">${files.length} ${window.t('kbgroups.docs') || 'Dokument(e)'}</span></div>`;
        if (!files.length) {
            box.innerHTML = title + `<div class="kb-files-empty">${window.t('kbgroups.no_docs') || 'Keine Dokumente in dieser Gruppe.'}</div>`;
            return;
        }
        // Mehrfachauswahl bietet BEIDE Aktionen an: Dateien loeschen ODER nur die
        // Gruppenzuordnung loesen (Datei bleibt).
        const barBulk = `<div class="kb-bulk-bar hidden">
                <button class="btn-secondary kb-bulk-del" type="button">${window.t('knowledge.bulk_delete') || 'Auswahl löschen'} (<span class="kb-bulk-count">0</span>)</button>
                <button class="btn-secondary kb-bulk-remove" type="button">${window.t('knowledge.bulk_remove') || 'Aus Gruppe entfernen'} (<span class="kb-bulk-count">0</span>)</button>
                <button class="btn-secondary kb-bulk-clear" type="button">${window.t('knowledge.bulk_clear') || 'Auswahl aufheben'}</button>
                <span class="kb-bulk-hint">${window.t('knowledge.bulk_hint') || 'Mehrfachauswahl: Klick oder mit der Maus aufziehen'}</span>
            </div>`;
        box.innerHTML = title + barBulk + `<div class="kb-grp-file-list">` + files.map(p => `
            <div class="kb-grp-file-row" data-path="${KG.esc(p)}">
                <span class="kb-file-icon">${this._fileIcon(p)}</span>
                <span class="kb-file-name" title="${KG.esc(p)}">${KG.esc(KG.baseName(p))}</span>
                <button class="kb-btn-view-file kb-grp-tag" data-path="${KG.esc(p)}" title="${window.t('kbgroups.perms') || 'Berechtigungen verwalten'}">🔐</button>
                <button class="kb-btn-remove kb-grp-del" data-path="${KG.esc(p)}" title="${window.t('knowledge.file_delete_title') || 'Datei löschen'}">${JarvisIcons.trash()}</button>
            </div>`).join('') + `</div>`;
        // Wissensgruppen des Eintrags bearbeiten (Popover) – danach Liste auffrischen
        box.querySelectorAll('.kb-grp-tag').forEach(btn => {
            btn.onclick = () => {
                if (!window.KbGroups) return;
                window.KbGroups.openTagPopover(btn, btn.dataset.path, async () => {
                    await KG.load();
                    this._renderGroupsOverview();
                    this._showGroupFiles(gid);
                });
            };
        });
        // Der Muelleimer LOESCHT die Datei physisch (mit Bestaetigungsdialog). Die reine
        // Gruppenzuordnung loest man weiterhin pro Datei ueber das 🔐-Popover.
        box.querySelectorAll('.kb-grp-del').forEach(btn => {
            btn.onclick = () => this._confirmDeleteKbFile(btn.dataset.path, async () => {
                await this._refreshGroups();
                this._showGroupFiles(gid);
            });
        });
        // Mehrfachauswahl (Drag/Klick): Sammel-Loeschen ODER Sammel-Entfernen aus der Gruppe.
        this._setupRowSelection(box, '.kb-grp-file-row', (paths) =>
            this._bulkDeleteFiles(paths, () => { this._refreshGroups(); return this._showGroupFiles(gid); }));
        const rmBtn = box.querySelector('.kb-bulk-remove');
        if (rmBtn) rmBtn.onclick = () => {
            const paths = [...box.querySelectorAll('.kb-grp-file-row.selected')]
                .map(r => r.getAttribute('data-path')).filter(Boolean);
            if (paths.length) this._bulkRemoveFromGroup(paths, gid);
        };
        this._bindFilePreview(box);
    }

    async _showUngroupedFiles() {
        if (!window.KbGroups || !this._placeGroupFiles(this._UNG_KEY)) return;
        const box = document.getElementById('kb-groups-files');
        const KG = window.KbGroups;
        const T = (k, d) => (window.t && window.t(k)) || d;
        box.style.display = 'block';
        box.innerHTML = `<div class="kb-files-loading">${window.t('knowledge.loading') || 'Lädt…'}</div>`;
        let files = [];
        try {
            const resp = await fetch('/api/knowledge/groups/ungrouped', {
                headers: { 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) }
            });
            const d = await resp.json();
            if (!resp.ok || !d.ok) throw new Error(d.error || ('HTTP ' + resp.status));
            files = d.files || [];
        } catch (e) {
            box.innerHTML = `<div class="kb-files-empty">${KG.esc(e.message)}</div>`;
            return;
        }
        const title = `<div class="kb-grp-files-head">
            <span class="kb-grp-dot" style="background:var(--text-secondary);"></span>
            <b>${T('kbgroups.ungrouped', 'ungruppiert')}</b>
            <span class="kb-hint" style="margin:0;">${files.length} ${window.t('kbgroups.docs') || 'Dokument(e)'}</span></div>`;
        if (!files.length) {
            box.innerHTML = title + `<div class="kb-files-empty">${T('kbgroups.no_ungrouped', 'Keine ungruppierten Dokumente – alles ist zugeordnet.')}</div>`;
            return;
        }
        // Ungruppierte Dateien sind keiner Gruppe zugeordnet -> der Muelleimer LOESCHT die
        // Datei ganz (in der Gruppen-Ansicht entfernt es dagegen nur die Zuordnung).
        const barBulk = `<div class="kb-bulk-bar hidden">
                <button class="btn-secondary kb-bulk-del" type="button">${window.t('knowledge.bulk_delete') || 'Auswahl löschen'} (<span class="kb-bulk-count">0</span>)</button>
                <button class="btn-secondary kb-bulk-clear" type="button">${window.t('knowledge.bulk_clear') || 'Auswahl aufheben'}</button>
                <span class="kb-bulk-hint">${window.t('knowledge.bulk_hint') || 'Mehrfachauswahl: Klick oder mit der Maus aufziehen'}</span>
            </div>`;
        box.innerHTML = title + barBulk + files.map(p => `
            <div class="kb-grp-file-row" data-path="${KG.esc(p)}">
                <span class="kb-file-icon">${this._fileIcon(p)}</span>
                <span class="kb-file-name" title="${KG.esc(p)}">${KG.esc(KG.baseName(p))}</span>
                <button class="kb-btn-view-file kb-grp-tag" data-path="${KG.esc(p)}" title="${window.t('kbgroups.perms') || 'Berechtigungen verwalten'}">🔐</button>
                <button class="kb-btn-remove kb-ung-del" data-path="${KG.esc(p)}" title="${T('knowledge.file_delete_title', 'Datei löschen')}">${JarvisIcons.trash()}</button>
            </div>`).join('');
        this._setupRowSelection(box, '.kb-grp-file-row', (paths) =>
            this._bulkDeleteFiles(paths, () => { this._renderGroupsOverview(); return this._showUngroupedFiles(); }));
        // Wissensgruppen zuweisen (Popover) – danach Ansicht auffrischen
        box.querySelectorAll('.kb-grp-tag').forEach(btn => {
            btn.onclick = () => {
                if (!window.KbGroups) return;
                window.KbGroups.openTagPopover(btn, btn.dataset.path, async () => {
                    await KG.load();
                    this._renderGroupsOverview();
                    this._showUngroupedFiles();
                });
            };
        });
        box.querySelectorAll('.kb-ung-del').forEach(btn => {
            btn.onclick = () => this._confirmDeleteKbFile(btn.dataset.path, async () => {
                await this._refreshGroups();
                this._showUngroupedFiles();
            });
        });
        this._bindFilePreview(box);
    }

    // Maus-über-Vorschau fuer Datei-Zeilen in der Gruppen-/Ungruppiert-Ansicht:
    // Bilder/GIF/SVG -> <img>, PDF -> <iframe>, Text/JSON/MD/… -> Textvorschau
    // (wie in der Wissenstabelle). Inhalte werden lazy geladen und gecacht.
    // Dateisymbol nach Endung (PDF eigenes Symbol; Bild/Office/Medien passend).
    _fileIcon(path) {
        const ext = String(path || '').split('.').pop().toLowerCase();
        if (ext === 'pdf') return '📕';
        if (['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp', 'svg', 'ico', 'tif', 'tiff'].includes(ext)) return '🖼️';
        if (['doc', 'docx', 'odt', 'rtf'].includes(ext)) return '📝';
        if (['xls', 'xlsx', 'ods', 'csv'].includes(ext)) return '📊';
        if (['ppt', 'pptx', 'odp'].includes(ext)) return '📽️';
        if (['mp3', 'wav', 'ogg', 'm4a', 'flac'].includes(ext)) return '🎵';
        if (['mp4', 'mov', 'mkv', 'avi', 'webm'].includes(ext)) return '🎬';
        if (['zip', 'tar', 'gz', '7z', 'rar'].includes(ext)) return '🗜️';
        return '📄';
    }

    /* Abruf-Schluessel GENAU DIESER Adresse in ?token= (frontend/js/dlkey.js,
       Pentest F-20). Kein Rueckfall auf das Sitzungstoken – der Server weist es ab.
       ⚠ ALS METHODE, nicht als lokale Funktion in _bindFilePreview: viewFile
       braucht sie seit 2026-10-21 ebenfalls, und eine zweite Fassung liefe beim
       naechsten Feinschliff auseinander. Eine Funktion, die nur in einer
       anderen Funktion steht, ist fuer jeden Aufrufer ausserhalb ein
       ReferenceError – im catch verschluckt also eine leere Anzeige ohne
       Meldung (Register, zweimal bezahlt). */
    _dlUrl(u) {
        return window.JarvisDL ? window.JarvisDL.url(u) : u;
    }

    _bindFilePreview(box) {
        if (!box) return;
        const token = () => window.JarvisSitzung.token();
        const _dlUrl = (u) => this._dlUrl(u);

        const T = (k, d) => (window.t && window.t(k)) || d;
        if (!this._filePreviewCache) this._filePreviewCache = {};
        const cache = this._filePreviewCache;

        // Wiederverwendbaren Tooltip nur einmal erzeugen.
        let tip = this._filePreviewTip;
        if (!tip) {
            tip = document.createElement('div');
            tip.className = 'kb-file-tip';
            tip.style.display = 'none';
            document.body.appendChild(tip);
            this._filePreviewTip = tip;
            let ht = null;
            tip._cancelHide   = () => clearTimeout(ht);
            tip._scheduleHide = () => { clearTimeout(ht); ht = setTimeout(() => { tip.style.display = 'none'; tip._path = null; }, 250); };
            tip.addEventListener('mouseenter', () => tip._cancelHide());
            tip.addEventListener('mouseleave', () => tip._scheduleHide());
            // ESC schliesst die Vorschau sofort (unabhaengig von der Maus-Position).
            document.addEventListener('keydown', (e) => {
                if (e.key === 'Escape' && tip.style.display !== 'none') {
                    tip._cancelHide();
                    tip.style.display = 'none';
                    tip._path = null;
                }
            });
        }

        const IMG = ['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp', 'svg', 'ico'];
        // disp=inline: neue URL, damit alte im Browser gecachte attachment-Antwort
        // (die den PDF-Download ausloeste) nicht wiederverwendet wird.
        const rawUrl = (p) => _dlUrl('/api/knowledge/file_raw?path=' + encodeURIComponent(p)
            + '&disp=inline');

        const place = (anchor) => {
            const r = anchor.getBoundingClientRect();
            const w = Math.min(560, window.innerWidth - 24);
            tip.style.width = w + 'px';
            tip.style.left = Math.max(12, Math.min(window.innerWidth - w - 12, r.left)) + 'px';
            tip._anchorBottom = r.bottom + 6;
            tip.style.top = tip._anchorBottom + 'px';
        };
        const reclamp = () => {
            const h = tip.offsetHeight;
            let top = tip._anchorBottom || 12;
            if (top + h > window.innerHeight - 12) top = Math.max(12, window.innerHeight - h - 12);
            tip.style.top = top + 'px';
        };
        const setText = (entry) => {
            tip.classList.remove('kb-file-tip-media');
            tip.classList.toggle('kb-file-tip-json', !!entry.json);
            tip.textContent = entry.text;
            reclamp();
        };
        const setMedia = (html) => {
            tip.classList.remove('kb-file-tip-json');
            tip.classList.add('kb-file-tip-media');
            tip.innerHTML = html;
            reclamp();
        };
        const prettyMaybeJson = (txt) => {
            const s = (txt || '').trim();
            if (s && (s[0] === '{' || s[0] === '[')) {
                try { return { text: JSON.stringify(JSON.parse(s), null, 2), json: true }; } catch (e) {}
            }
            return { text: txt, json: false };
        };

        const show = (anchor) => {
            tip._cancelHide();
            const row = anchor.closest('[data-path]');
            if (!row) return;
            const path = row.dataset.path;
            tip._path = path;
            const ext = (path.split('.').pop() || '').toLowerCase();
            place(anchor);
            tip.style.display = 'block';

            if (IMG.includes(ext)) {
                setMedia('<img src="' + rawUrl(path) + '" alt="" '
                    + 'style="max-width:100%;max-height:60vh;display:block;border-radius:6px;">');
                const img = tip.querySelector('img');
                if (img) { img.onload = reclamp; img.onerror = () => setText({ text: T('kbmatrix.no_content', '(Vorschau nicht verfügbar)'), json: false }); }
                return;
            }
            if (ext === 'pdf') {
                setMedia('<iframe src="' + rawUrl(path) + '#toolbar=0" '
                    + 'style="width:100%;height:60vh;border:0;border-radius:6px;background:#fff;"></iframe>');
                return;
            }
            // Text/JSON/MD/… -> file_read (mit JSON-Verschönerung wie in der Wissenstabelle)
            if (cache[path] !== undefined) { setText(cache[path]); return; }
            setText({ text: T('kbmatrix.loading', 'lädt…'), json: false });
            fetch('/api/knowledge/file_read?path=' + encodeURIComponent(path),
                  { headers: { 'Authorization': 'Bearer ' + token() } })
                .then(r => r.json()).then(d => {
                    let raw = (d && d.ok && d.content != null && d.content !== '')
                        ? String(d.content) : T('kbmatrix.no_content', '(Inhalt nicht als Text lesbar)');
                    raw = raw.replace(/\s+$/, '');
                    const entry = prettyMaybeJson(raw);
                    if (entry.text.length > 8000) entry.text = entry.text.slice(0, 8000) + '\n…';
                    cache[path] = entry;
                    if (tip.style.display !== 'none' && tip._path === path) setText(entry);
                }).catch(() => {
                    cache[path] = { text: T('kbmatrix.no_content', '(Inhalt nicht lesbar)'), json: false };
                    if (tip._path === path) setText(cache[path]);
                });
        };

        // Listener nur einmal pro Box-Element anhaengen (innerHTML-Neuaufbau entfernt sie nicht).
        if (box._filePreviewBound) return;
        box._filePreviewBound = true;
        // Vorschau wird ueber das Datei-SYMBOL ausgeloest (nicht ueber den
        // Dateinamen) – so bleibt der Name frei fuer Auswahl/Klick.
        box.addEventListener('mouseover', e => {
            const anchor = e.target.closest('.kb-file-icon');
            if (anchor && box.contains(anchor)) show(anchor);
        });
        box.addEventListener('mouseout', e => {
            const anchor = e.target.closest('.kb-file-icon');
            if (!anchor) return;
            if (e.relatedTarget && (tip === e.relatedTarget || tip.contains(e.relatedTarget))) return;
            tip._scheduleHide();
        });
    }

    async _checkRunningIndex() {
        try {
            const resp = await fetch('/api/knowledge/index_progress', {
                headers: { 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) }
            });
            if (!resp.ok) return;
            const p = await resp.json();
            if (p.running) {
                this._ensureStatsSectionOpen();
                this._showProgressBar();
                this._updateProgressBar(p);
                this._setIndexRunning(true);
                this._startProgressPolling();
            }
        } catch (_) {}
    }


    // ─── Stats laden ──────────────────────────────────────────────────

    async fetchStats() {
        const container = document.getElementById('kb-stats-container');

        try {
            const [statsResp, learnedResp, compactResp] = await Promise.all([
                fetch('/api/knowledge/stats', {
                    headers: { 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) }
                }),
                fetch('/api/knowledge/learned_stats', {
                    headers: { 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) }
                }).catch(() => null),
                fetch('/api/knowledge/compact_status', {
                    headers: { 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) }
                }).catch(() => null),
            ]);
            if (!statsResp.ok) throw new Error('HTTP ' + statsResp.status);
            const stats = await statsResp.json();
            const learnedStats = learnedResp && learnedResp.ok ? await learnedResp.json() : null;
            const compactStatus = compactResp && compactResp.ok ? await compactResp.json() : null;

            this._renderStats(stats, learnedStats, compactStatus);
            // Ordner SOFORT zeichnen und die Freigabe-Marken danach nachtragen.
            //
            // Die erste Fassung holte die Freigaben VOR dem Zeichnen (`await`) –
            // mit dem Argument, zwei Durchlaeufe wuerden springen. Das war die
            // falsche Abwaegung und hat die Liste auf DEV komplett lahmgelegt:
            // der Wissen-Reiter feuert beim Oeffnen mehrere Anfragen, und
            // /api/knowledge/mounts brauchte dort 20 s (totes Netz-Mount). Die
            // zusaetzliche Anfrage stand dahinter in der Warteschlange, also
            // blieb die Ordnerliste auf „Lädt…" stehen.
            // Merkregel: eine Liste darf NIE auf eine zusaetzliche, nur
            // schmueckende Anfrage warten. Ein Symbol, das 200 ms spaeter
            // erscheint, sieht niemand – eine Liste, die nie erscheint, jeder.
            this._renderFolders(stats.folders);
            this._loadShared().then(() => this._markShared());
        } catch (e) {
            if (container) container.innerHTML = `<div class="kb-error">${window.t('knowledge.load_error').replace('{msg}', e.message)}</div>`;
        }
    }

    /** Traegt die Freigabe- und Spiegel-Marken in die BEREITS gezeichnete Liste nach.
     *
     * Per DOM statt Neuzeichnen: ein zweiter `innerHTML`-Durchlauf wuerde
     * aufgeklappte Dateilisten und den Ladezustand von Unterordnern verwerfen.
     * Idempotent – laeuft auch nach dem Schliessen des Freigabe-Dialogs. */
    _markShared() {
        const T = (k, d) => (window.t && window.t(k)) || d;
        const titel = T('kbsync.share_mark_title',
            'Für andere Standorte freigegeben – dieser Ordner wird nach außen gelesen');
        const offen = T('kbsync.share_open_title', 'Freigabe für andere Standorte – aktiv');
        const neu = T('kbsync.share_title', 'Ordner für andere Standorte freigeben');
        document.querySelectorAll('#kb-folder-list .kb-folder-item[data-path]').forEach(row => {
            const pfad = row.querySelector(':scope > .kb-folder-header .kb-folder-path');
            if (!pfad) return;
            const kopf = row.querySelector(':scope > .kb-folder-header');
            const geteilt = this._sharedFolders && this._sharedFolders.has(row.dataset.path);
            const btn = kopf && kopf.querySelector(':scope > .kb-btn-share');
            if (btn) {
                btn.classList.toggle('is-shared', !!geteilt);
                btn.title = geteilt ? offen : neu;
            }
            // Spiegel ZUERST: die Reihenfolge der Marken muss unabhaengig davon
            // sein, welche zuerst nachgetragen wurde – sonst stehen sie je nach
            // Ladereihenfolge verschieden, und dasselbe System sieht auf zwei
            // Rechnern anders aus.
            const istSpiegel = this._mirrorFolders && this._mirrorFolders.has(row.dataset.path);
            this._setzeMarke(row, pfad, 'kb-mirror-mark', '⇥', istSpiegel,
                             this._spiegelTitel(row.dataset.path));
            this._setzeMarke(row, pfad, 'kb-share-mark', '⇄', !!geteilt, titel);
        });
    }

    /** Titel der Spiegel-Marke – nennt den Standort, aus dem die Kopie stammt. */
    _spiegelTitel(path) {
        const T = (k, d) => (window.t && window.t(k)) || d;
        const ort = (this._mirrorFolders && this._mirrorFolders.get(path)) || '';
        if (ort) {
            return T('kbsync.mirror_mark_title_named',
                'Kopie von „{s}" – schreibgeschützt, wird bei jeder Synchronisation überschrieben')
                .replace('{s}', ort);
        }
        return T('kbsync.mirror_mark_title',
            'Kopie eines anderen Standorts – schreibgeschützt, wird bei jeder Synchronisation überschrieben');
    }

    /** Eine Marke hinter dem Ordnernamen setzen, auffrischen oder entfernen.
     *
     * Der Name traegt `flex:1` – eine Marke braucht deshalb den Namensbereich,
     * sonst landet sie am rechten Rand neben dem Aufklapp-Pfeil (siehe
     * `_folderNodeHtml`). Die Reihenfolge im Namensbereich ist fest: Spiegel vor
     * Freigabe. Kommt die Spiegel-Marke NACH einer bestehenden Freigabe-Marke
     * hinzu, wird sie deshalb davor einsortiert statt angehaengt. */
    _setzeMarke(row, pfad, klasse, zeichen, an, titel) {
        const vorhanden = row.querySelector(`:scope > .kb-folder-header .${klasse}`);
        if (!an) {
            if (vorhanden) vorhanden.remove();
            return;
        }
        if (vorhanden) { vorhanden.title = titel; return; }   // Titel kann sich aendern
        let wrap = pfad.parentElement;
        if (!wrap.classList.contains('kb-folder-nameflex')) {
            wrap = document.createElement('span');
            wrap.className = 'kb-folder-nameflex';
            pfad.parentElement.insertBefore(wrap, pfad);
            wrap.appendChild(pfad);
        }
        const mark = document.createElement('span');
        mark.className = klasse;
        mark.title = titel;
        mark.textContent = zeichen;
        const nachfolger = klasse === 'kb-mirror-mark' ? wrap.querySelector('.kb-share-mark') : null;
        if (nachfolger) wrap.insertBefore(mark, nachfolger);
        else wrap.appendChild(mark);
    }

    /** Freigaben neu holen und die Marken auffrischen (nach dem Freigabe-Dialog). */
    async refreshShareMarks() {
        await this._loadShared();
        this._markShared();
    }

    /** Freigegebene Ordner UND Spiegel-Ordner merken.
     *
     * Beides in EINEM Aufruf, damit `fetchStats()` nur ein `.then()` braucht und
     * die Ordnerliste weiter sofort steht (siehe die Merkregel dort). Die zwei
     * Anfragen laufen parallel und werden EINZELN abgesichert: faellt eine aus,
     * soll die andere Marke trotzdem erscheinen.
     *
     * Fehlt eine Antwort, bleibt die Menge leer – kein Symbol-Zustand ist besser
     * als ein falscher (ein Ordner, der grundlos als Spiegel gilt, sieht wie ein
     * schreibgeschuetzter aus, obwohl man dort arbeiten darf). */
    async _loadShared() {
        const KS = window.KnowledgeSync;
        if (!KS) return;
        const [geteilt, spiegel] = await Promise.all([
            Promise.resolve().then(() => KS.sharedFolders()).catch(() => null),
            Promise.resolve().then(() => KS.mirrorFolders && KS.mirrorFolders()).catch(() => null),
        ]);
        this._sharedFolders = new Set(geteilt || []);
        // Map statt Set: der Standortname gehoert in den Titel der Marke.
        this._mirrorFolders = new Map(
            (spiegel || []).filter(m => m && m.folder).map(m => [m.folder, m.site || '']));
    }

    _renderStats(stats, learnedStats, compactStatus) {
        const el = document.getElementById('kb-stats-container');
        if (!el) return;

        const sizeMb = (stats.total_size_bytes / (1024 * 1024)).toFixed(1);
        const pdfIcon = stats.pdf_support ? '✅' : '⚠️';
        const docxIcon = stats.docx_support ? '✅' : '⚠️';
        const xlsxIcon = stats.xlsx_support ? '✅' : '⚠️';
        const pptxIcon = stats.pptx_support ? '✅' : '⚠️';
        const pdfTitle = stats.pdf_support ? window.t('knowledge.support_pdf_ok') : window.t('knowledge.support_pdf_missing');
        const docxTitle = stats.docx_support ? window.t('knowledge.support_word_ok') : window.t('knowledge.support_word_missing');
        const xlsxTitle = stats.xlsx_support ? window.t('knowledge.support_excel_ok') : window.t('knowledge.support_excel_missing');
        const pptxTitle = stats.pptx_support ? window.t('knowledge.support_ppt_ok') : window.t('knowledge.support_ppt_missing');
        const videoIcon = stats.video_support ? '✅' : '⚠️';
        const videoTitle = stats.video_support ? window.t('knowledge.support_video_ok') : window.t('knowledge.support_video_missing');
        const imageIcon = stats.image_support ? '✅' : '⚠️';
        const imageTitle = stats.image_support ? window.t('knowledge.support_image_ok') : window.t('knowledge.support_image_missing');
        // OneNote: die Plakette ist der EINZIGE Ort, an dem ein Administrator
        // sieht, ob Java und Tika liegen. Ohne sie bleibt "meine .one-Dateien
        // werden nicht indiziert" eine Suche im Journal.
        const oneIcon = stats.onenote_support ? '✅' : '⚠️';
        const oneTitle = stats.onenote_support ? window.t('knowledge.support_onenote_ok') : window.t('knowledge.support_onenote_missing');
        const vectorAvail = stats.vector_db_available;
        // Drei Zustaende des Vektorspeichers unterscheiden (siehe
        // knowledge.vector_store_status): "noch nie gebraucht" ist KEINE Stoerung.
        const vsState = (stats.vector_store_state || {}).state || '';
        const vectorIcon = vectorAvail ? '✅'
            : (stats.indexing ? '🔄' : (vsState === 'fehler' ? '⛔' : '⚠️'));
        const vectorDbLabel = stats.vector_db_name
            ? `${stats.vector_db_name}${stats.vector_db_version ? ' ' + stats.vector_db_version : ''}`
            : 'Vektor-DB';
        const vectorTitle = vectorAvail
            ? (stats.vector_search
                ? `${vectorDbLabel} · ${stats.vector_model || ''}\nIndex: ${stats.vector_files} ${window.t('knowledge.stat.files')}, ${stats.vector_chunks} Chunks`
                : (stats.indexing
                    ? `${vectorDbLabel} · ${stats.vector_model || ''}\n${window.t('knowledge.indexing_building')}`
                    : `${vectorDbLabel} · ${stats.vector_model || ''}\n${window.t('knowledge.no_index')}`))
            : window.t('knowledge.support_vector_missing');

        // Aktueller Suchmodus
        const mode = stats.search_mode || 'auto';

        // Statuszeile: gelb während Indizierung, grün wenn fertig
        const phase = stats.index_phase || '';
        const isVectorPhase = phase.toLowerCase().includes('vektor');
        const GREEN = 'var(--success)', YELLOW = 'var(--warning)', GREY = 'var(--text-secondary)';

        function activeLabel(label, color) {
            return `<span style="color:${color};font-weight:600;">${label}</span>`;
        }

        let activeText;
        if (stats.indexing) {
            activeText = isVectorPhase
                ? activeLabel(window.t('knowledge.vektor_db'), YELLOW) + ` <span style="color:${GREY}">(${window.t('knowledge.indexing_progress')})</span>`
                : activeLabel(window.t('knowledge.file_content'), YELLOW) + ` <span style="color:${GREY}">(${window.t('knowledge.indexing_progress')})</span>`;
        } else if (mode === 'auto') {
            activeText = stats.vector_search
                ? activeLabel(window.t('knowledge.vektor_db'), GREEN)
                : (stats.total_chunks > 0
                    ? activeLabel(window.t('knowledge.file_content'), GREEN)
                    : activeLabel(window.t('knowledge.none_label'), YELLOW));
        } else if (mode === 'vector') {
            activeText = stats.vector_search
                ? activeLabel(window.t('knowledge.vektor_db'), GREEN)
                : activeLabel(window.t('knowledge.none_label'), YELLOW);
        } else {
            activeText = stats.total_chunks > 0
                ? activeLabel(window.t('knowledge.file_content'), GREEN)
                : activeLabel(window.t('knowledge.none_label'), YELLOW);
        }

        // Datenbank-Button nur deaktivieren wenn FAISS nicht installiert
        const dbBtnDisabled = !stats.vector_db_available;
        const dbBtnTitle = stats.vector_db_available
            ? (stats.vector_search ? window.t('knowledge.search_auto_title') : window.t('knowledge.search_vector_no_index'))
            : window.t('knowledge.support_faiss_missing');

        el.innerHTML = `
            <div class="kb-stat-grid">
                <div class="kb-stat">
                    <span class="kb-stat-value">${stats.total_files}</span>
                    <span class="kb-stat-label">${window.t('knowledge.stat.files')}</span>
                </div>
                <div class="kb-stat kb-stat-help" data-i18n-title="knowledge.stat.indexed_help"
                     title="${window.t('knowledge.stat.indexed_help')}">
                    <span class="kb-stat-value">${stats.indexed_files}</span>
                    <span class="kb-stat-label">${window.t('knowledge.stat.indexed')}</span>
                </div>
                <div class="kb-stat kb-stat-help" data-i18n-title="knowledge.stat.chunks_help"
                     title="${window.t('knowledge.stat.chunks_help')}">
                    <span class="kb-stat-value">${stats.total_chunks}</span>
                    <span class="kb-stat-label">${window.t('knowledge.stat.chunks')}</span>
                </div>
                <div class="kb-stat">
                    <span class="kb-stat-value">${sizeMb} MB</span>
                    <span class="kb-stat-label">${window.t('knowledge.stat.size')}</span>
                </div>
            </div>
            ${this._lastRunLine(stats.last_index_run)}
            ${this._autoIndexLine(stats.rag_autoindex)}
            <div class="kb-search-mode" style="display:flex;align-items:center;flex-wrap:wrap;gap:8px;">
                <span class="kb-search-mode-label">${window.t('knowledge.search_active_label')}</span>
                <span id="kb-active-label" style="font-size:0.75rem;">${activeText}</span>
            </div>
            <div class="kb-formats">
                <span class="kb-format-badge" title="${window.t('knowledge.format_text_title')}">✅ Text/Markdown</span>
                <span class="kb-format-badge" title="${pdfTitle}">${pdfIcon} PDF</span>
                <span class="kb-format-badge" title="${docxTitle}">${docxIcon} Word</span>
                <span class="kb-format-badge" title="${xlsxTitle}">${xlsxIcon} Excel</span>
                <span class="kb-format-badge" title="${pptxTitle}">${pptxIcon} PowerPoint</span>
                <span class="kb-format-badge" title="${imageTitle}">${imageIcon} Bilder/OCR</span>
                <span class="kb-format-badge" title="${videoTitle}">${videoIcon} Video/Audio</span>
                <span class="kb-format-badge" title="${oneTitle}">${oneIcon} OneNote</span>
                <span class="kb-format-badge" title="${vectorTitle}">${vectorIcon} ${window.t('knowledge.vektor_db')}</span>
            </div>
        `;

        // Gelerntes Wissen – Statistik-Panel + Öffnen-Button
        if (learnedStats !== null && learnedStats !== undefined) {
            const lf = learnedStats.total_files || 0;
            const lkb = learnedStats.total_size_kb || 0;
            const lmonths = (learnedStats.months || []).join(', ') || '–';
            const convLabel = lf === 1
                ? `1 ${window.t('knowledge.stat.indexed')}`
                : `${lf} ${window.t('knowledge.stat.files')}`;
            el.innerHTML += `
            <div class="kb-learned-panel" title="${window.t('knowledge.learned.title')}">
                <span class="kb-learned-icon">🧠</span>
                <span class="kb-learned-title">${window.t('knowledge.learned.title')}</span>
                <span class="kb-learned-stat">${lf} ${lf !== 1 ? window.t('knowledge.stat.files') : window.t('knowledge.stat.indexed')}</span>
                <span class="kb-learned-sep">·</span>
                <span class="kb-learned-stat">${lkb} KB</span>
                ${lf > 0 ? `<span class="kb-learned-sep">·</span><span class="kb-learned-months">${lmonths}</span>` : ''}
                <button class="kb-learned-open-btn" data-kb-aktion="toggleLearnedList">
                    ${lf > 0 ? window.t('knowledge.learned.show') : window.t('knowledge.learned.list_btn')}
                </button>
                <button class="kb-learned-open-btn" data-kb-aktion="downloadLearnedJson" title="${window.t('knowledge.learned.export_title')}">
                    ${window.t('knowledge.learned.export_btn')}
                </button>
                <button class="kb-learned-open-btn" data-kb-aktion="downloadLearnedJsonSplit" title="${window.t('knowledge.learned.export_split_title')}">
                    ${window.t('knowledge.learned.export_split_btn')}
                </button>
                <label class="kb-learned-embed-opt" title="${window.t('knowledge.learned.llm_title')}" style="display:inline-flex;align-items:center;gap:5px;font-size:0.78rem;color:var(--text-muted);margin-left:8px;cursor:pointer;">
                    <input type="checkbox" id="kb-export-llm" style="margin:0;cursor:pointer;">
                    ${window.t('knowledge.learned.llm_label')}
                </label>
                <label class="kb-learned-embed-opt" title="${window.t('knowledge.learned.embeddings_title')}" style="display:inline-flex;align-items:center;gap:5px;font-size:0.78rem;color:var(--text-muted);margin-left:8px;cursor:pointer;">
                    <input type="checkbox" id="kb-export-embeddings" style="margin:0;cursor:pointer;">
                    ${window.t('knowledge.learned.embeddings_label')}
                </label>
            </div>`;
            // Wissens-Verdichtung: Verdichten-Button + ❓-Erklärung + Auto-Schalter
            const cs = compactStatus || {};
            const pending = cs.pending_files || 0;
            const lastRun = cs.last_run ? `${window.t('knowledge.compact.last_run')} ${cs.last_run}` : '';
            el.innerHTML += `
            <div class="kb-learned-panel" title="${window.t('knowledge.compact.title')}">
                <span class="kb-learned-icon">🗜️</span>
                <span class="kb-learned-title">${window.t('knowledge.compact.title')}</span>
                <button class="kb-learned-open-btn" id="kb-compact-btn" data-kb-aktion="compactLearned"
                        title="${window.t('knowledge.compact.btn_title')}" ${cs.running ? 'disabled' : ''}>
                    ${cs.running ? '<span class="jv-pkg-spin" aria-hidden="true"></span>' + window.t('knowledge.compact.running') : window.t('knowledge.compact.btn')}
                </button>
                <button class="kb-learned-open-btn" data-kb-aktion="showCompactInfo"
                        title="${window.t('knowledge.compact.info_title')}" style="font-weight:700;">❓</button>
                <label class="kb-learned-embed-opt" title="${window.t('knowledge.compact.auto_title')}" style="display:inline-flex;align-items:center;gap:5px;font-size:0.78rem;color:var(--text-muted);margin-left:8px;cursor:pointer;">
                    <input type="checkbox" id="kb-compact-auto" style="margin:0;cursor:pointer;" ${cs.auto ? 'checked' : ''}
                           data-kb-wechsel="setCompactAuto">
                    ${window.t('knowledge.compact.auto_label')}
                </label>
                <span class="kb-learned-sep">·</span>
                <span class="kb-learned-stat">${pending} ${window.t('knowledge.compact.pending')}</span>
                ${lastRun ? `<span class="kb-learned-sep">·</span><span class="kb-learned-months">${lastRun}</span>` : ''}
            </div>
            <div id="kb-compact-status" style="display:none;font-size:0.8rem;margin-top:8px;"></div>
            <div id="kb-export-status" style="display:none;font-size:0.8rem;margin-top:8px;"></div>
            <div id="kb-learned-list" style="display:none;"></div>`;
        }
    }


    // ─── Wissen aufräumen (Dopplungen, Widersprüche, Prompt-Straffung) ────
    //
    // ⚠ ES WIRD NIE OHNE BESTÄTIGUNG GESCHRIEBEN. Der Lauf liefert Vorschläge;
    // übernommen wird der Text, den ein Mensch im Vergleich gesehen und
    // gegebenenfalls bearbeitet hat. Diese Dateien steuern jeden künftigen
    // Lauf des Agenten – ein stiller Automatismus wäre hier fahrlässig.

    async cleanupOeffnen() {
        const modal = document.getElementById('kb-cleanup-modal');
        if (!modal) return;
        // ⚠ UEBER DIE KLASSE, NIEMALS ueber style.display: .modal traegt
        // opacity: 0, sichtbar macht erst .open (mit !important). Ein
        // display:flex allein oeffnet das Fenster UNSICHTBAR - und weil es
        // inset:0 und z-index 10001 hat, liegt es danach als durchsichtige
        // Schicht ueber der Seite und schluckt jeden weiteren Klick. Genau so
        // gemeldet: "ein Klick darauf macht genau NICHTS" (2026-09-05).
        modal.classList.add('open');
        this._cleanupVorschlaege = null;
        const box = document.getElementById('kb-cleanup-body');
        box.innerHTML = `<p class="kb-hint">${window.t('knowledge.cleanup.loading')}</p>`;
        document.getElementById('kb-cleanup-apply').style.display = 'none';
        try {
            const resp = await fetch('/api/knowledge/cleanup/scan', {
                headers: { 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) }
            });
            if (!resp.ok) throw new Error(await this._fehlertext(resp));
            const d = await resp.json();
            this._cleanupDateien = d.dateien || [];
            this._cleanupListe();
            // Die Bilanz wird NACHGETRAGEN, nicht abgewartet: eine Liste darf
            // nie auf eine zusaetzliche, nur erklaerende Anfrage warten
            // (Register).
            this.cleanupBilanz(null).then(b => {
                const ziel = document.getElementById('kb-cl-bilanz-platz');
                if (ziel && b) ziel.innerHTML = this._bilanzHtml(b, false);
            });
        } catch (e) {
            box.innerHTML = `<p class="kb-hint" style="color:var(--danger);">${this._escHtml(e.message)}</p>`;
        }
    }


    /**
     * Bilanz: was bei EINER Anfrage tatsächlich an das Modell geht.
     *
     * ⚠ Ohne diese Zahl ist „−483 Zeichen bei tools.md" keine Aussage. Erst
     * hier wird sichtbar, dass die Anweisungsdateien nur ein Drittel dessen
     * ausmachen, was rausgeht – der Rest steht im Programmcode.
     */
    async cleanupBilanz(neu) {
        try {
            const resp = await fetch('/api/knowledge/cleanup/prompt', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json',
                           'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) },
                body: JSON.stringify({ neu: neu || {} })
            });
            if (!resp.ok) return null;
            const b = await resp.json();
            return b && b.ok ? b : null;
        } catch (e) { return null; }
    }

    _bilanzHtml(b, mitVergleich) {
        if (!b) return '';
        // Tausendertrenner nach der OBERFLAECHEN-Sprache, nicht nach der des
        // Systems: ohne Angabe zeigte ein englischer Browser "47,110" in einer
        // deutschen Oberflaeche (gefunden von der Sicherheits-CI, Locale C).
        const z = (n) => (n || 0).toLocaleString(({ en: 'en-GB', fr: 'fr-FR', nl: 'nl-NL' }[window._lang] || 'de-DE'));
        const spar = (b.summe || 0) - (b.summe_neu || 0);
        const sparTok = (b.token_summe || 0) - (b.token_summe_neu || 0);
        const wz = (b.werkzeuge || []).slice(0, 8).map(w =>
            `<tr><td>${this._escHtml(w.name)}</td><td class="kb-cl-zahl">${z(w.bytes)}</td></tr>`).join('');
        // ⚠ DIE KOPFZEILE IST DIE EINZIGE, DIE MAN IMMER SIEHT - das <details>
        // ist ohne Vergleich ZU. Bei aktivem Zuschnitt ist `summe` deshalb
        // ausdruecklich als OBERGRENZE zu beschriften und die gemessene Spanne
        // gehoert DANEBEN, nicht in die Fussnote darunter: mit dem alten Titel
        // ("Was bei einer Anfrage an das Modell geht: 84.785") war die Zeile
        // eine Falschaussage, und die Korrektur lag im zugeklappten Teil
        // (gemeldet 2026-09-06).
        const zu = !!b.zuschnitt_aktiv;
        const titel = window.t(zu ? 'knowledge.cleanup.bilanz_titel_zu'
                                  : 'knowledge.cleanup.bilanz_titel');
        // Fail-open: ohne gerechnete Spanne (aelteres Backend, Fehler beim
        // Rechnen) bleibt die kurze Fassung - sie sagt DASS zugeschnitten wird,
        // ohne eine Zahl zu behaupten.
        let spanne = '';
        if (zu) {
            spanne = (b.zuschnitt_min && b.zuschnitt_max)
                ? window.t('knowledge.cleanup.bilanz_spanne')
                      .replace('{min}', z(b.zuschnitt_min)).replace('{max}', z(b.zuschnitt_max))
                      .replace('{tmin}', z(b.zuschnitt_token_min))
                      .replace('{tmax}', z(b.zuschnitt_token_max))
                : window.t('knowledge.cleanup.bilanz_spanne_kurz');
        }
        return `<details class="kb-cl-bilanz"${mitVergleich ? ' open' : ''}>
          <summary>${this._escHtml(titel)}
            <b>${z(b.summe)}</b> ${this._escHtml(window.t('knowledge.cleanup.chars'))}
            (~${z(b.token_summe)} Token)${mitVergleich && spar > 0
              ? ` → <b class="kb-cl-spar">${z(b.summe_neu)}</b> (−${z(spar)} / −${z(sparTok)} Token)` : ''}
            ${spanne ? `<span class="kb-cl-spanne">${this._escHtml(spanne)}</span>` : ''}
          </summary>
          <table class="kb-cl-bilanz-tab"><tbody>
            <tr><td>${this._escHtml(window.t('knowledge.cleanup.b_basis'))}</td>
                <td class="kb-cl-zahl">${z(b.basis)}</td><td class="kb-cl-meta">${this._escHtml(window.t(
                    b.zuschnitt_aktiv ? 'knowledge.cleanup.b_basis_note_zu'
                                      : 'knowledge.cleanup.b_basis_note'))}</td></tr>
            <tr><td>${this._escHtml(window.t('knowledge.cleanup.b_anw'))}</td>
                <td class="kb-cl-zahl">${z(b.anweisungen)}${mitVergleich && spar > 0 ? ` → ${z(b.anweisungen_neu)}` : ''}</td>
                <td class="kb-cl-meta">${this._escHtml(window.t('knowledge.cleanup.b_anw_note'))}</td></tr>
            <tr><td>${this._escHtml(window.t('knowledge.cleanup.b_wz'))} (${b.werkzeuge_anzahl})</td>
                <td class="kb-cl-zahl">${z(b.werkzeuge_bytes)}</td><td class="kb-cl-meta">${this._escHtml(window.t(
                    b.zuschnitt_aktiv ? 'knowledge.cleanup.b_wz_note_zu'
                                      : 'knowledge.cleanup.b_wz_note'))}</td></tr>
          </tbody></table>
          ${b.hinweis ? `<p class="kb-hint">${this._escHtml(b.hinweis)}</p>` : ''}
          ${wz ? `<p class="kb-cl-gruppe-titel">${this._escHtml(window.t('knowledge.cleanup.b_wz_top'))}</p>
                  <table class="kb-cl-bilanz-tab"><tbody>${wz}</tbody></table>` : ''}
          <p class="kb-hint">${this._escHtml(window.t('knowledge.cleanup.b_token_note'))}</p>
          ${b.zuschnitt_aktiv ? `<p class="kb-hint kb-cl-zuschnitt">${
              this._escHtml(window.t('knowledge.cleanup.b_zuschnitt'))}</p>` : ''}
        </details>`;
    }

    /**
     * Gesamtprüfung: Widersprüche ZWISCHEN den Quellen.
     *
     * ⚠ Die Einzelprüfung sieht so etwas strukturell nie – sie liest jede Datei
     * für sich. Genau deshalb gibt es diesen zweiten Knopf.
     */
    async cleanupKonflikte() {
        const knopf = document.getElementById('kb-cl-konflikte');
        if (knopf) knopf.disabled = true;
        // ⚠ IN ZWEI STUFEN UND IN HAEPPCHEN: der ganze Abgleich dauert live
        // ueber zehn Minuten - in einem einzigen Request laeuft das in den
        // ersten Proxy-Timeout, und der Benutzer saehe nur einen Abbruch.
        const kopf = { 'Content-Type': 'application/json',
                       'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) };
        try {
            const qr = await fetch('/api/knowledge/cleanup/quellen', { headers: kopf });
            if (!qr.ok) throw new Error(await this._fehlertext(qr));
            const quellen = (await qr.json()).quellen || [];
            const zeilen = [];
            // ⚠ EINE Quelle je Aufruf. Live gemessen: zwei Quellen zusammen
            // brauchten 212 s (BASIS + agents.md) – zu nah an jedem
            // Proxy-Timeout. Einzeln ist der längste Aufruf halb so lang, und
            // der Fortschritt ist feiner.
            for (let i = 0; i < quellen.length; i += 1) {
                const teil = quellen.slice(i, i + 1).map(q => q.name);
                this._clStatus(window.t('knowledge.cleanup.k_progress')
                    .replace('{i}', Math.min(i + teil.length, quellen.length))
                    .replace('{n}', quellen.length), true);
                const rr = await fetch('/api/knowledge/cleanup/regeln', {
                    method: 'POST', headers: kopf, body: JSON.stringify({ quellen: teil }) });
                if (!rr.ok) throw new Error(await this._fehlertext(rr));
                zeilen.push(...((await rr.json()).zeilen || []));
            }
            this._clStatus(window.t('knowledge.cleanup.k_running'), true);
            const resp = await fetch('/api/knowledge/cleanup/abgleich', {
                method: 'POST', headers: kopf, body: JSON.stringify({ zeilen }) });
            if (!resp.ok) throw new Error(await this._fehlertext(resp));
            const d = await resp.json();
            d.quellen = quellen.length;
            const box = document.getElementById('kb-cleanup-body');
            const k = d.konflikte || [];
            const aehnlich = d.aehnlich || [];
            const farbe = { widerspruch: 'ist-warn', uebersteuerung: 'ist-warn', dopplung: '' };
            box.innerHTML = `<p class="kb-hint">${this._escHtml(
                    window.t('knowledge.cleanup.k_head')
                        .replace('{q}', d.quellen || 0).replace('{r}', d.regeln || 0))}</p>`
              + (k.length ? k.map(c => `
                  <div class="kb-cl-karte ${farbe[c.art] || ''}">
                    <div class="kb-cl-kopf">
                      <span class="kb-cl-art">${this._escHtml(window.t('knowledge.cleanup.k_' + (c.art || '')) )}</span>
                      <span class="kb-cl-meta">${this._escHtml((c.quellen || []).join(' + '))}</span>
                    </div>
                    <p class="kb-cl-grund"><b>A</b> ${this._escHtml(c.regel_a || '')}</p>
                    <p class="kb-cl-grund"><b>B</b> ${this._escHtml(c.regel_b || '')}</p>
                    ${c.was_tun ? `<p class="kb-cl-grund kb-cl-tun">→ ${this._escHtml(c.was_tun)}</p>` : ''}
                  </div>`).join('')
                 : `<p class="kb-hint">${this._escHtml(window.t('knowledge.cleanup.k_none'))}</p>`)
              // ⚠ GEMESSEN, nicht beurteilt - eigene Gruppe. Das Modell
              // antwortete auf dieselben 190 Regeln dreimal hintereinander
              // 3 / 0 / 3; diese Paare stehen bei jedem Lauf gleich da.
              + (aehnlich.length ? `<p class="kb-hint kb-cl-mess">${this._escHtml(
                    window.t('knowledge.cleanup.k_mess').replace('{n}', aehnlich.length))}</p>`
                  + aehnlich.map(c => `
                  <div class="kb-cl-karte kb-cl-gemessen">
                    <div class="kb-cl-kopf">
                      <span class="kb-cl-art">${this._escHtml(window.t('knowledge.cleanup.k_aehnlich'))}</span>
                      <span class="kb-cl-meta">${this._escHtml((c.quellen || []).join(' + '))}</span>
                    </div>
                    <p class="kb-cl-grund"><b>A</b> ${this._escHtml(c.regel_a || '')}</p>
                    <p class="kb-cl-grund"><b>B</b> ${this._escHtml(c.regel_b || '')}</p>
                  </div>`).join('') : '')
              + `<p class="kb-hint">${this._escHtml(d.hinweis || '')}</p>`
              + `<div class="kb-cl-aktion" id="kb-cl-k-aktion"><button class="btn-secondary"
                    data-kb-aktion="cleanupOeffnen">${
                    this._escHtml(window.t('knowledge.cleanup.k_back'))}</button></div>`;
            document.getElementById('kb-cleanup-apply').style.display = 'none';
            // ⚠ Die Funde werden GEMERKT: bis 2026-09-07 endete die
            // Gesamtpruefung hier – eine Analyse ohne jede Moeglichkeit, etwas
            // zu aendern (gemeldet). Der Knopf unten macht daraus einen
            // gezielten Aufraeum-Lauf ueber den VORHANDENEN Weg.
            this._clKonflikte = k;
            await this._clBehebenKnopf(k);
        } catch (e) {
            this._clStatus(window.t('common.error') + ': ' + e.message, false);
        } finally {
            if (knopf) knopf.disabled = false;
        }
    }

    /**
     * Baut den Knopf "Diese Konflikte beheben" – und sagt, was NICHT geht.
     *
     * ⚠ Welche Dateien anfassbar sind, entscheidet das BACKEND (es kennt die
     * Liste der Anweisungsdateien). `BASIS` steht im Programmcode: ein
     * Konflikt, an dem nur BASIS beteiligt ist, laesst sich hier nicht
     * beheben – das wird BENANNT, statt einen Knopf anzubieten, der nichts tut.
     */
    async _clBehebenKnopf(konflikte) {
        const leiste = document.getElementById('kb-cl-k-aktion');
        if (!leiste || !(konflikte || []).length) return;
        let d;
        try {
            const r = await fetch('/api/knowledge/cleanup/behebbar', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json',
                           'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) },
                body: JSON.stringify({ konflikte })
            });
            if (!r.ok) return;                       // ohne Auskunft kein Knopf
            d = await r.json();
        } catch (e) { return; }
        const namen = d.namen || [];
        const offen = d.offen || [];
        let html = '';
        if (namen.length) {
            html += `<button class="btn-primary" id="kb-cl-k-fix"
                        data-kb-aktion="cleanupKonflikteBeheben"
                        title="${this._escHtml(window.t('knowledge.cleanup.k_fix_title'))}"
                        >${this._escHtml(window.t('knowledge.cleanup.k_fix')
                            .replace('{n}', namen.length))}</button>`;
        }
        // Was liegen bleibt, steht DABEI – sonst haelt der Leser den Knopf
        // fuer die Loesung aller angezeigten Funde.
        let hinweis = '';
        if (namen.length) {
            hinweis += `<p class="kb-hint kb-cl-fixhint">${this._escHtml(
                window.t('knowledge.cleanup.k_fix_hint').replace('{d}', namen.join(', ')))}</p>`;
        }
        if (offen.length) {
            hinweis += `<p class="kb-hint kb-cl-fixhint">${this._escHtml(
                window.t('knowledge.cleanup.k_fix_offen').replace('{n}', offen.length))}</p>`;
        }
        leiste.insertAdjacentHTML('afterbegin', html);
        if (hinweis) leiste.insertAdjacentHTML('beforebegin', hinweis);
    }

    /**
     * Die gemeldeten Konflikte beheben – ueber den VORHANDENEN Aufraeum-Weg.
     *
     * Kein zweiter Schreibpfad: es laeuft `/analyse` (nur mit den Konflikten
     * als Hinweis) und danach derselbe Vergleich mit Vorher/Nachher, Stift, und
     * "Übernehmen". Damit gelten dieselben Zusagen wie sonst – Sicherung je
     * Datei, geschrieben wird der Text, den ein MENSCH gesehen hat.
     */
    async cleanupKonflikteBeheben() {
        const knopf = document.getElementById('kb-cl-k-fix');
        if (knopf) knopf.disabled = true;
        const konflikte = this._clKonflikte || [];
        const kopf = { 'Content-Type': 'application/json',
                       'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) };
        try {
            const br = await fetch('/api/knowledge/cleanup/behebbar', {
                method: 'POST', headers: kopf, body: JSON.stringify({ konflikte }) });
            if (!br.ok) throw new Error(await this._fehlertext(br));
            const dateien = (await br.json()).dateien || [];
            if (!dateien.length) {
                this._clStatus(window.t('knowledge.cleanup.k_fix_keine'), false);
                if (knopf) knopf.disabled = false;
                return;
            }
            // Haeppchenweise wie die Einzelpruefung: ein Lauf kostet je Datei
            // einige Sekunden, alles in einem Request laeuft in den ersten
            // Proxy-Timeout.
            const BLOCK = 3;
            this._cleanupVorschlaege = [];
            let modell = '';
            for (let i = 0; i < dateien.length; i += BLOCK) {
                const teil = dateien.slice(i, i + BLOCK);
                this._clStatus(window.t('knowledge.cleanup.progress')
                    .replace('{i}', Math.min(i + teil.length, dateien.length))
                    .replace('{n}', dateien.length), true);
                const resp = await fetch('/api/knowledge/cleanup/analyse', {
                    method: 'POST', headers: kopf,
                    body: JSON.stringify({ dateien: teil, konflikte }) });
                if (!resp.ok) throw new Error(await this._fehlertext(resp));
                const d = await resp.json();
                modell = d.modell || modell;
                this._cleanupVorschlaege.push(...(d.ergebnisse || []));
            }
            this._cleanupVergleich(modell);
        } catch (e) {
            this._clStatus(window.t('common.error') + ': ' + e.message, false);
            if (knopf) knopf.disabled = false;
        }
    }

    cleanupSchliessen() {
        const m = document.getElementById('kb-cleanup-modal');
        if (m) m.classList.remove('open');   // Gegenstueck zu classList.add('open')
    }

    _cleanupListe() {
        const box = document.getElementById('kb-cleanup-body');
        const d = this._cleanupDateien || [];
        if (!d.length) {
            box.innerHTML = `<p class="kb-hint">${window.t('knowledge.cleanup.nothing')}</p>`;
            return;
        }
        const gruppen = { anweisung: [], gedaechtnis: [], lernnotiz: [] };
        d.forEach(f => (gruppen[f.art] || (gruppen[f.art] = [])).push(f));
        let html = `<p class="kb-hint">${window.t('knowledge.cleanup.intro')}</p>`
                 + `<div id="kb-cl-bilanz-platz"></div>`;
        Object.keys(gruppen).forEach(art => {
            if (!gruppen[art].length) return;
            // ⚠ SAMMEL-KAESTCHEN JE BEREICH. Gemeldet: "da ansonsten zuviel
            // geklickt werden muss" - auf DEV sind es 15 Eintraege in drei
            // Bereichen, wer nur die Anweisungen pruefen will, klickt 13
            // Haekchen weg. Es sitzt IM Titel, nicht daneben: die Zahl
            // (n/m) macht den Zustand lesbar, ohne dass jemand Kaestchen
            // zaehlt - Farbe bzw. Haken allein ist keine Information.
            html += `<div class="kb-cl-gruppe" data-art="${this._escHtml(art)}">`
                 + `<label class="kb-cl-gruppe-titel">`
                 + `<input type="checkbox" class="kb-cl-alle" data-art="${this._escHtml(art)}">`
                 + `<span>${this._escHtml(window.t('knowledge.cleanup.art_' + art))}</span>`
                 + `<span class="kb-cl-gruppe-zahl" data-art="${this._escHtml(art)}"></span>`
                 + `</label>`;
            gruppen[art].forEach(f => {
                const kb = (f.bytes / 1024).toFixed(1);
                html += `<label class="kb-cl-zeile${f.zu_gross ? ' ist-gross' : ''}">
                    <input type="checkbox" class="kb-cl-sel" value="${this._escHtml(f.schluessel)}"
                           ${f.zu_gross ? 'disabled' : 'checked'}>
                    <span class="kb-cl-name">${this._escHtml(f.name)}</span>
                    <span class="kb-cl-meta">${kb} KB · ${this._escHtml(f.herkunft)}</span>
                    ${f.zu_gross ? `<span class="kb-cl-warn">${window.t('knowledge.cleanup.too_big')}</span>` : ''}
                </label>`;
            });
            html += `</div>`;
        });
        html += `<div class="kb-cl-aktion">
            <button class="btn-primary" data-kb-aktion="cleanupAnalysieren"
                    id="kb-cl-start">${window.t('knowledge.cleanup.start')}</button>
            <button class="btn-secondary" data-kb-aktion="cleanupKonflikte"
                    id="kb-cl-konflikte" title="${window.t('knowledge.cleanup.k_btn_title')}">
                ${window.t('knowledge.cleanup.k_btn')}</button>
            <span class="kb-hint" style="margin:0;">${window.t('knowledge.cleanup.start_hint')}</span>
        </div>
        <div class="kb-cl-anw">
            <label class="kb-cl-anw-titel" for="kb-cl-anw-text">${
                this._escHtml(window.t('knowledge.cleanup.anw_titel'))}</label>
            <p class="kb-hint" style="margin:.2rem 0 .5rem;">${
                this._escHtml(window.t('knowledge.cleanup.anw_hint'))}</p>
            <div class="kb-cl-anw-vorl-zeile">
                <label class="kb-cl-anw-vorl-label" for="kb-cl-anw-vorlage">${
                    this._escHtml(window.t('knowledge.cleanup.anw_vorl_label'))}</label>
                <select id="kb-cl-anw-vorlage" class="input-field kb-cl-anw-vorl"
                        title="${this._escHtml(window.t('knowledge.cleanup.anw_vorl_title'))}">
                    <option value="">${
                        this._escHtml(window.t('knowledge.cleanup.anw_vorl_leer'))}</option>
                    ${this._anwVorlagen().map(k =>
                        `<option value="${this._escHtml(k)}">${this._escHtml(
                            window.t('knowledge.cleanup.anw_v_' + k))}</option>`).join('')}
                </select>
            </div>
            <textarea data-tabfill-nein="Aufzaehlung mehrerer Beispiele – als Feldinhalt Unsinn" id="kb-cl-anw-text" class="kb-cl-anw-text" rows="3" spellcheck="false"
                      placeholder="${this._escHtml(window.t('knowledge.cleanup.anw_ph'))}"></textarea>
            <div class="kb-cl-aktion">
                <button class="btn-secondary" id="kb-cl-anw-start" disabled
                        data-kb-aktion="cleanupMitAnweisung"
                        title="${this._escHtml(window.t('knowledge.cleanup.anw_btn_leer'))}">${
                    this._escHtml(window.t('knowledge.cleanup.anw_btn'))}</button>
                <span class="kb-hint" style="margin:0;">${
                    this._escHtml(window.t('knowledge.cleanup.anw_note'))}</span>
            </div>
        </div>
        <div id="kb-cl-status" class="kb-hint"></div>`;
        box.innerHTML = html;
        this._cleanupAuswahlVerdrahten();
        this._cleanupAnweisungVerdrahten();
    }

    /**
     * Sammel-Kaestchen je Bereich ("alle markieren / alle entfernen").
     *
     * ⚠ NUR auf `change` hoeren und NIE selbst umschalten: das Kaestchen sitzt
     * in einem `<label>`, der Browser schaltet es bereits um - ein
     * zusaetzliches `cb.checked = !cb.checked` hebt sich auf und der Klick tut
     * unterm Strich gar nichts (im Projekt beim AD-Picker bezahlt).
     *
     * ⚠ GESPERRTE Zeilen (`zu_gross`) bleiben unangetastet - sie sind aus
     * einem Grund gesperrt. Sie zaehlen deshalb auch nicht in die Bilanz (n/m),
     * sonst behauptete "3/5" eine Auswahl, die gar nicht erreichbar ist.
     */
    _cleanupAuswahlVerdrahten() {
        const box = document.getElementById('kb-cleanup-body');
        if (!box) return;
        const waehlbar = (art) => [...box.querySelectorAll(
            `.kb-cl-gruppe[data-art="${art}"] .kb-cl-sel:not(:disabled)`)];

        const stand = (art) => {
            const w = waehlbar(art);
            const n = w.filter(c => c.checked).length;
            const master = box.querySelector(`.kb-cl-alle[data-art="${art}"]`);
            const zahl = box.querySelector(`.kb-cl-gruppe-zahl[data-art="${art}"]`);
            if (master) {
                master.checked = w.length > 0 && n === w.length;
                // Teilauswahl sichtbar machen - sonst sieht "einige gewaehlt"
                // aus wie "keine gewaehlt".
                master.indeterminate = n > 0 && n < w.length;
                master.disabled = w.length === 0;
                master.title = window.t(n === w.length
                    ? 'knowledge.cleanup.none_title' : 'knowledge.cleanup.all_title');
            }
            if (zahl) zahl.textContent = w.length ? `(${n}/${w.length})` : '';
        };

        box.querySelectorAll('.kb-cl-alle').forEach(master => {
            master.addEventListener('change', () => {
                const art = master.dataset.art;
                // `indeterminate` heisst: es gibt eine Teilauswahl. Ein Klick
                // darauf soll ALLES waehlen, nicht alles abwaehlen.
                const ziel = master.checked;
                waehlbar(art).forEach(c => { c.checked = ziel; });
                stand(art);
            });
        });
        box.querySelectorAll('.kb-cl-sel').forEach(c => {
            c.addEventListener('change', () => stand(c.closest('.kb-cl-gruppe')?.dataset.art));
        });
        box.querySelectorAll('.kb-cl-alle').forEach(m => stand(m.dataset.art));
    }

    /**
     * Das Anweisungsfeld: der Knopf bleibt gesperrt, solange nichts drinsteht.
     *
     * ⚠ GESPERRT MIT BEGRUENDUNG, NICHT VERBORGEN (Projektregel). Ein Knopf,
     * der je nach Feldinhalt auftaucht und wieder verschwindet, ist von einem
     * fehlenden nicht zu unterscheiden; der `title` sagt in beiden Zustaenden,
     * was gilt. Ein klickbarer Knopf, der dann "bitte erst etwas eingeben"
     * meldet, waere der schlechtere Weg - er laeuft ins Leere.
     */
    /**
     * Vorformulierte Anweisungen fuer "Prompt optimieren" → Eigene Anweisung.
     *
     * Je Kennung ZWEI i18n-Schluessel: `anw_v_<k>` ist die kurze Beschriftung
     * im Pulldown, `anw_vt_<k>` der Auftragstext, der ins Feld gesetzt wird.
     * Getrennt, weil ein 300-Zeichen-Auftrag als Eintrag eines Auswahlmenues
     * unlesbar waere - und weil die Beschriftung sagen soll, WAS passiert,
     * nicht WIE der Auftrag formuliert ist.
     *
     * ⚠ EINE METHODE, KEINE MODUL- ODER KLASSEN-KONSTANTE. Solche Konstanten
     * fallen aus jedem Funktions-Schnitt heraus, und der Waechter schneidet
     * genau so - er braeuchte sonst eine eigene, driftende Zweitliste. So liest
     * er die ECHTE Liste und leitet daraus ab, welche Schluessel in BEIDEN
     * Sprachen vorliegen muessen: eine fuenfte Vorlage faellt von selbst auf.
     *
     * ⚠ DIE TEXTE STEHEN IN i18n, nicht hier - sonst gibt es sie nur auf
     * Deutsch, und die englische Oberflaeche setzt einen deutschen Auftrag ins
     * Feld.
     */
    _anwVorlagen() {
        return ['sicherheit', 'veraltet', 'straffen', 'regeln'];
    }

    _cleanupAnweisungVerdrahten() {
        const feld = document.getElementById('kb-cl-anw-text');
        const knopf = document.getElementById('kb-cl-anw-start');
        if (!feld || !knopf) return;
        const stand = () => {
            const leer = !feld.value.trim();
            knopf.disabled = leer;
            knopf.title = window.t(leer ? 'knowledge.cleanup.anw_btn_leer'
                                        : 'knowledge.cleanup.anw_btn_title');
        };
        const sel = document.getElementById('kb-cl-anw-vorlage');
        // Der zuletzt EINGESETZTE Vorlagentext. Daran haengen beide Richtungen:
        // ob ein Wechsel etwas ueberschreibt, das der Anwender selbst getippt
        // hat - und ob das Pulldown noch benennt, was im Feld steht.
        this._anwVorlText = '';

        feld.addEventListener('input', () => {
            stand();
            // ⚠ EINE ANZEIGE DARF KEINEN ZUSTAND BEHAUPTEN, DEN SIE NICHT KENNT.
            // Sobald der Anwender den eingesetzten Text bearbeitet, ist es nicht
            // mehr "die Vorlage" - das Pulldown faellt dann auf "eigene
            // Anweisung" zurueck, statt weiter einen Namen zu nennen, der nicht
            // mehr zum Feldinhalt passt.
            if (sel && sel.value && feld.value !== this._anwVorlText) sel.value = '';
        });

        if (sel) sel.addEventListener('change', () => {
            const k = sel.value;
            if (!k) return;                    // "eigene Anweisung" - Feld in Ruhe lassen
            const txt = window.t('knowledge.cleanup.anw_vt_' + k);
            const da = feld.value.trim();
            // ⚠ GETIPPTEN TEXT NICHT UNGEFRAGT WEGWERFEN. Eine Vorlage, die
            // bereits eingesetzt und seither nicht angefasst wurde, darf eine
            // andere ersetzen (dann ist nichts verloren); alles andere ist
            // Arbeit des Anwenders und wird nur nach Rueckfrage ueberschrieben.
            if (da && feld.value !== this._anwVorlText
                && !window.confirm(window.t('knowledge.cleanup.anw_vorl_ersetzen'))) {
                sel.value = '';                // die Wahl hat nicht stattgefunden
                return;
            }
            // ⚠ REIHENFOLGE IST SEMANTIK: der Merker steht VOR dem Ereignis.
            // Der `input`-Zweig oben stellt das Pulldown zurueck, sobald Feld
            // und Merker auseinanderlaufen - waere er noch der alte, loeschte
            // die eigene Meldung die gerade getroffene Wahl wieder.
            feld.value = txt;
            this._anwVorlText = txt;
            // Das Ereignis ist Pflicht, nicht Kosmetik: am `input` haengt die
            // Freigabe des Knopfes. Ohne es steht der Text da und "Anweisung
            // ausfuehren" bleibt gesperrt - der Klick sieht dann wirkungslos aus.
            feld.dispatchEvent(new Event('input', { bubbles: true }));
            // ⚠ AN DEN ANFANG, NICHT ANS ENDE. `focus()` setzt den Cursor hinter
            // den Text und scrollt dorthin - bei einem mehrzeiligen Auftrag sieht
            // der Anwender dann dessen SCHLUSS und muss erst zurueckscrollen, um
            // zu lesen, was er gleich ausfuehrt (im Screenshot gesehen, die
            // Messung war gruen). Wer weiterschreiben will, klickt ohnehin hinein.
            feld.focus();
            try { feld.setSelectionRange(0, 0); } catch (e) { /* alte Browser */ }
            feld.scrollTop = 0;
        });

        stand();
    }

    /**
     * Der Lauf mit eigener Anweisung - liest das Feld und uebergibt den Text.
     *
     * ⚠ Der Text wird NICHT gemerkt und NICHT vorbelegt: er gilt fuer genau
     * diesen Lauf. Eine wiederverwendete Anweisung aus einer frueheren Sitzung
     * waere eine Vorgabe, an die sich niemand mehr erinnert - und sie
     * ueberschriebe am Ende Dateien, die in jeden System-Prompt eingehen.
     */
    cleanupMitAnweisung() {
        const feld = document.getElementById('kb-cl-anw-text');
        const text = (feld ? feld.value : '').trim();
        if (!text) { this._clStatus(window.t('knowledge.cleanup.anw_leer'), false); return; }
        this.cleanupAnalysieren(text);
    }

    /**
     * Statuszeile des Aufraeum-Dialogs - EINE Stelle fuer beide Laeufe
     * (Analysieren und Gesamtpruefung).
     *
     * ⚠ `laeuft` ist nicht Kosmetik: beide Laeufe brauchen je Datei rund 20-30
     * Sekunden, und zwischen zwei Fortschrittsmeldungen steht derselbe Text
     * minutenlang unveraendert da. Ohne den drehenden Ring ist "es arbeitet
     * noch" von "es haengt" nicht zu unterscheiden - dieselbe Bauart wie
     * `.kb-files-loading` beim Aufklappen eines Ordners.
     *
     * Der Ring haengt an einer KLASSE (`::before`), nicht an eingefuegtem
     * Markup: die Zeile wird ueber `textContent` gesetzt, ein Element darin
     * waere beim naechsten Fortschrittsschritt wieder weg.
     */
    _clStatus(text, laeuft) {
        const st = document.getElementById('kb-cl-status');
        if (!st) return;
        st.textContent = text;
        st.classList.toggle('kb-cl-laeuft', !!laeuft);
    }

    /**
     * Der Analyselauf ueber die markierten Dateien.
     *
     * @param {string} anweisung  Leer = der uebliche Aufraeum-Lauf. Sonst die
     *   frei formulierte Vorgabe des Anwenders; sie tritt an die Stelle des
     *   Aufraeum-Auftrags (Begruendung im Backend bei `_VORSPANN_ANWEISUNG`).
     *
     * ⚠ EINE FUNKTION, ABER EIN AUSDRUECKLICHER PARAMETER. Das Feld hier selbst
     * auszulesen waere bequemer und falsch: der Knopf "Analysieren" taete dann
     * je nach Feldinhalt etwas anderes, ohne dass es an ihm steht - und wer
     * eine Anweisung getippt und dann den falschen Knopf gedrueckt hat, bekaeme
     * ein Ergebnis, das er nicht bestellt hat. Die zwei Knoepfe bleiben
     * unterscheidbar.
     */
    async cleanupAnalysieren(anweisung = '') {
        const sel = [...document.querySelectorAll('.kb-cl-sel:checked')].map(c => c.value);
        const knopf = document.getElementById('kb-cl-start');
        const knopf2 = document.getElementById('kb-cl-anw-start');
        if (!sel.length) { this._clStatus(window.t('knowledge.cleanup.none_selected'), false); return; }
        // BEIDE Knoepfe sperren - sonst startet ein zweiter Lauf in den
        // laufenden hinein und die Vorschlagsliste wuerde ueberschrieben.
        if (knopf) { knopf.disabled = true; }
        if (knopf2) { knopf2.disabled = true; }
        // Der Lauf dauert je Datei einige Sekunden – ohne diese Zeile sieht der
        // Klick wie ein Nichts aus.
        // ⚠ IN HAEPPCHEN, NICHT ALLES IN EINEM REQUEST. Live gemessen: ein Lauf
        // kostet rund 23 s je Datei – bei 40 Dateien wären das eine Viertelstunde
        // in einer einzigen Anfrage, und der erste Proxy dazwischen bricht sie ab.
        // Nebengewinn: der Fortschritt ist sichtbar, statt dass minutenlang
        // nichts passiert.
        const BLOCK = 3;
        this._cleanupVorschlaege = [];
        let modell = '';
        try {
            for (let i = 0; i < sel.length; i += BLOCK) {
                const teil = sel.slice(i, i + BLOCK);
                this._clStatus(window.t('knowledge.cleanup.progress')
                    .replace('{i}', Math.min(i + teil.length, sel.length))
                    .replace('{n}', sel.length), true);
                const resp = await fetch('/api/knowledge/cleanup/analyse', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json',
                               'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) },
                    body: JSON.stringify({ dateien: teil, anweisung })
                });
                if (!resp.ok) throw new Error(await this._fehlertext(resp));
                const d = await resp.json();
                modell = d.modell || modell;
                this._cleanupVorschlaege.push(...(d.ergebnisse || []));
            }
            this._cleanupVergleich(modell, anweisung);
        } catch (e) {
            this._clStatus(window.t('common.error') + ': ' + e.message, false);
            if (knopf) knopf.disabled = false;
            if (knopf2) knopf2.disabled = false;
        }
    }

    /** Zeilenweiser Vergleich (LCS). Zeigt, WAS sich ändert – nicht nur, DASS. */
    _diffZeilen(alt, neu) {
        const a = String(alt).split('\n'), b = String(neu).split('\n');
        const n = a.length, m = b.length;
        // Deckel: bei sehr großen Dateien wird nur die Bilanz gezeigt, statt
        // den Browser mit einer Millionen-Zellen-Matrix zu belegen.
        if (n * m > 4000000) return null;
        const L = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
        for (let i = n - 1; i >= 0; i--)
            for (let j = m - 1; j >= 0; j--)
                L[i][j] = a[i] === b[j] ? L[i + 1][j + 1] + 1
                                        : Math.max(L[i + 1][j], L[i][j + 1]);
        const out = [];
        let i = 0, j = 0;
        while (i < n && j < m) {
            if (a[i] === b[j]) { out.push(['gleich', a[i]]); i++; j++; }
            else if (L[i + 1][j] >= L[i][j + 1]) { out.push(['weg', a[i]]); i++; }
            else { out.push(['neu', b[j]]); j++; }
        }
        while (i < n) out.push(['weg', a[i++]]);
        while (j < m) out.push(['neu', b[j++]]);
        return out;
    }

    /**
     * @param {string} anweisung  War der Lauf eine eigene Vorgabe? Dann steht
     *   sie ueber dem Ergebnis.
     *
     * ⚠ DIE ANWEISUNG GEHOERT UEBER DAS ERGEBNIS. Wer zwei oder drei Laeufe
     * hintereinander faehrt, kann sonst nicht mehr zuordnen, welcher Vorschlag
     * zu welcher Vorgabe gehoert - und bestaetigt am Ende eine Aenderung,
     * deren Grund er nicht mehr kennt.
     */
    _cleanupVergleich(modell, anweisung = '') {
        const box = document.getElementById('kb-cleanup-body');
        const v = this._cleanupVorschlaege || [];
        let html = `<p class="kb-hint">${window.t(anweisung
                        ? 'knowledge.cleanup.result_hint_anw'
                        : 'knowledge.cleanup.result_hint')
                    .replace('{modell}', this._escHtml(modell || '?'))}</p>`;
        if (anweisung) {
            html += `<div class="kb-cl-anw-echo"><span class="kb-cl-anw-echo-titel">${
                this._escHtml(window.t('knowledge.cleanup.anw_echo'))}</span>`
                 + `<span>${this._escHtml(anweisung)}</span></div>`;
        }
        v.forEach((r, idx) => {
            if (!r.ok) {
                html += `<div class="kb-cl-karte ist-fehler"><div class="kb-cl-kopf">
                    <span class="kb-cl-name">${this._escHtml(r.schluessel)}</span>
                    <span class="kb-cl-warn">${this._escHtml(r.fehler || '')}</span></div></div>`;
                return;
            }
            if (!r.geaendert) {
                // ⚠ BEGRUENDUNG UND FUNDE GEHOEREN AUCH HIERHIN. Bisher wurden
                // sie bei "nichts zu aendern" verworfen - im Anweisungs-Modus
                // ist das aber die ANTWORT: "pruefe, welche Merksaetze sich auf
                // SAP beziehen" aendert nichts und liefert trotzdem ein
                // Ergebnis. Auch im Aufraeum-Modus ist "nichts zu aendern,
                // weil ..." mehr wert als "nichts zu aendern".
                const fundeU = (r.funde || []).map(f =>
                    `<li><b>${this._escHtml(f.art || '')}</b>: ${this._escHtml(f.text || '')}</li>`).join('');
                html += `<div class="kb-cl-karte"><div class="kb-cl-kopf">
                    <span class="kb-cl-name">${this._escHtml(r.schluessel)}</span>
                    <span class="kb-cl-meta">${window.t('knowledge.cleanup.unchanged')}</span>
                    ${r.fehler ? `<span class="kb-cl-warn">${this._escHtml(r.fehler)}</span>` : ''}
                    </div>
                    ${r.begruendung ? `<p class="kb-cl-grund">${this._escHtml(r.begruendung)}</p>` : ''}
                    ${fundeU ? `<ul class="kb-cl-funde">${fundeU}</ul>` : ''}
                    </div>`;
                return;
            }
            const d = this._diffZeilen(r.alt, r.neu);
            const delta = r.bytes_neu - r.bytes_alt;
            let diffHtml;
            if (!d) {
                diffHtml = `<p class="kb-hint">${window.t('knowledge.cleanup.diff_too_big')}</p>`;
            } else {
                diffHtml = '<pre class="kb-cl-diff">' + d.map(([art, zeile]) => {
                    const t = this._escHtml(zeile) || '&nbsp;';
                    if (art === 'gleich') return `<span class="dg">  ${t}</span>`;
                    if (art === 'weg') return `<span class="dw">− ${t}</span>`;
                    return `<span class="dn">+ ${t}</span>`;
                }).join('\n') + '</pre>';
            }
            const funde = (r.funde || []).map(f =>
                `<li><b>${this._escHtml(f.art || '')}</b>: ${this._escHtml(f.text || '')}</li>`).join('');
            html += `<div class="kb-cl-karte" id="kb-cl-karte-${idx}">
                <div class="kb-cl-kopf">
                    <label class="kb-cl-uebernehmen">
                        <input type="checkbox" class="kb-cl-take" data-idx="${idx}" checked>
                        ${window.t('knowledge.cleanup.take')}
                    </label>
                    <span class="kb-cl-name">${this._escHtml(r.schluessel)}</span>
                    <span class="kb-cl-meta">${r.bytes_alt} → ${r.bytes_neu} ${window.t('knowledge.cleanup.chars')}
                        (${delta > 0 ? '+' : ''}${delta})</span>
                    <button class="kb-hdr-btn" data-kb-aktion="cleanupBearbeiten" data-kb-idx="${idx}"
                            title="${window.t('knowledge.cleanup.edit_title')}">${JarvisIcons.pencil()}</button>
                    <button class="kb-hdr-btn kb-cl-save" data-idx="${idx}"
                            data-kb-aktion="cleanupEinzelSpeichern"
                            title="${window.t('knowledge.cleanup.save_one_title')}"
                            >${window.t('knowledge.cleanup.save_one')}</button>
                </div>
                <div class="kb-cl-karte-status" id="kb-cl-stat-${idx}" hidden></div>
                ${r.begruendung ? `<p class="kb-cl-grund">${this._escHtml(r.begruendung)}</p>` : ''}
                ${funde ? `<ul class="kb-cl-funde">${funde}</ul>` : ''}
                ${diffHtml}
                <textarea class="kb-cl-edit" id="kb-cl-edit-${idx}" hidden
                          spellcheck="false">${this._escHtml(r.neu)}</textarea>
            </div>`;
        });
        // ⚠ OHNE RUECKWEG IST JEDER LAUF EINE EINBAHNSTRASSE. Bis hierher war
        // der einzige Weg zurueck zur Auswahl das Schliessen und Neuoeffnen des
        // Dialogs - hinnehmbar, solange es genau einen Lauf gab. Mit einer
        // eigenen Anweisung ist "nochmal, anders formuliert" der Regelfall.
        // Der Titel sagt, was dabei verloren geht; die Vorschlaege sind keine
        // Daten, sie werden nur nicht uebernommen.
        html += `<div class="kb-cl-aktion">
            <button class="btn-secondary" id="kb-cl-zurueck"
                    data-kb-aktion="cleanupOeffnen"
                    title="${this._escHtml(window.t('knowledge.cleanup.back_title'))}">${
                this._escHtml(window.t('knowledge.cleanup.k_back'))}</button>
        </div>`;
        box.innerHTML = html;
        // Vorher/Nachher der GESAMTSUMME - erst hier wird aus "-483 Zeichen"
        // eine Aussage darueber, was das je Anfrage bedeutet.
        const neuJeDatei = {};
        v.forEach(r => { if (r.ok && r.geaendert) neuJeDatei[r.schluessel] = r.neu; });
        this.cleanupBilanz(neuJeDatei).then(b => {
            if (!b) return;
            const platz = document.createElement('div');
            platz.innerHTML = this._bilanzHtml(b, true);
            box.insertBefore(platz, box.firstChild ? box.firstChild.nextSibling : null);
        });
        // ⚠ DER ZAEHLER WIRD AUS DEM DOM ABGELEITET, NICHT MITGEFUEHRT.
        // Er sinkt damit sowohl beim Einzelspeichern (das Kaestchen verschwindet
        // mit der erledigten Karte) als auch beim Abwaehlen - eine mitgefuehrte
        // Variable liefe bei jedem neuen Weg auseinander, und der Knopf
        // behauptete eine Zahl, die er nicht mehr einloest.
        box.querySelectorAll('.kb-cl-take').forEach(
            c => c.addEventListener('change', () => this._cleanupZaehler()));
        this._cleanupZaehler();
    }

    /** Beschriftet den Sammel-Knopf mit dem, was er WIRKLICH tun wuerde. */
    _cleanupZaehler() {
        const apply = document.getElementById('kb-cleanup-apply');
        if (!apply) return 0;
        const n = document.querySelectorAll('.kb-cl-take:checked').length;
        apply.style.display = n ? '' : 'none';
        apply.textContent = window.t('knowledge.cleanup.apply').replace('{n}', n);
        return n;
    }

    cleanupBearbeiten(idx) {
        const t = document.getElementById(`kb-cl-edit-${idx}`);
        if (t) t.hidden = !t.hidden;
    }

    /**
     * EINE Datei sofort schreiben - der Knopf neben dem Stift.
     *
     * ⚠ HIER GIBT ES BEWUSST KEINE RUECKFRAGE, und das ist kein Bruch der
     * Zusage "es wird nie ohne Bestaetigung geschrieben": der Klick auf diesen
     * Knopf IST die Bestaetigung, und er betrifft GENAU DIE Datei, deren
     * Vergleich der Mensch gerade vor sich hat. Der Sammel-Knopf unten fragt
     * weiter zurueck - dort stehen N Dateien auf einmal an, und die ueberblickt
     * man im Moment des Klicks nicht. Gesichert wird serverseitig in beiden
     * Faellen (.bak je Ziel), der Vorgang ist also umkehrbar.
     *
     * Geschrieben wird der BEARBEITETE Text, wenn es einen gibt - dieselbe
     * Regel wie im Sammelweg: das Modell hat an dieser Stelle keine Stimme mehr.
     */
    async cleanupEinzelSpeichern(idx, btn) {
        const r = (this._cleanupVorschlaege || [])[idx];
        if (!r) return;
        const feld = document.getElementById(`kb-cl-edit-${idx}`);
        const text = feld ? feld.value : r.neu;
        const stat = document.getElementById(`kb-cl-stat-${idx}`);
        if (btn) { btn.disabled = true; }
        try {
            const resp = await fetch('/api/knowledge/cleanup/apply', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json',
                           'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) },
                body: JSON.stringify({ aenderungen: [{ schluessel: r.schluessel, neu: text }] })
            });
            if (!resp.ok) throw new Error(await this._fehlertext(resp));
            const d = await resp.json();
            const f = (d.fehler || [])[0];
            if (f) throw new Error(f.fehler || '');
            const e = (d.erledigt || [])[0] || {};
            r.gespeichert = true;
            // Die Karte wird ERLEDIGT: Kaestchen und beide Knoepfe verschwinden,
            // der Vergleich bleibt lesbar. Ohne das Entfernen des Kaestchens
            // liefe dieselbe Datei ueber den Sammel-Knopf ein zweites Mal.
            const karte = document.getElementById(`kb-cl-karte-${idx}`);
            if (karte) {
                karte.classList.add('ist-fertig');
                karte.querySelectorAll('.kb-cl-uebernehmen, .kb-cl-save').forEach(x => x.remove());
            }
            if (feld) { feld.readOnly = true; }
            if (stat) {
                stat.hidden = false;
                stat.className = 'kb-cl-karte-status ist-gut';
                stat.textContent = window.t('knowledge.cleanup.saved')
                    + (e.sicherung ? ' · ' + window.t('knowledge.cleanup.backup')
                                     + ': ' + e.sicherung : '')
                    + (d.hinweis ? ' — ' + d.hinweis : '');
            }
        } catch (err) {
            if (stat) {
                stat.hidden = false;
                stat.className = 'kb-cl-karte-status ist-schlecht';
                stat.textContent = window.t('common.error') + ': ' + err.message;
            }
            if (btn) btn.disabled = false;
        }
        this._cleanupZaehler();
    }

    async cleanupUebernehmen() {
        const v = this._cleanupVorschlaege || [];
        const aend = [];
        document.querySelectorAll('.kb-cl-take:checked').forEach(c => {
            const idx = parseInt(c.dataset.idx, 10);
            const r = v[idx];
            if (!r) return;
            // Der bearbeitete Text gewinnt – der Mensch hat das letzte Wort.
            const feld = document.getElementById(`kb-cl-edit-${idx}`);
            aend.push({ schluessel: r.schluessel, neu: feld ? feld.value : r.neu });
        });
        if (!aend.length) return;
        if (!confirm(window.t('knowledge.cleanup.confirm').replace('{n}', aend.length))) return;
        const apply = document.getElementById('kb-cleanup-apply');
        apply.disabled = true;
        try {
            const resp = await fetch('/api/knowledge/cleanup/apply', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json',
                           'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) },
                body: JSON.stringify({ aenderungen: aend })
            });
            if (!resp.ok) throw new Error(await this._fehlertext(resp));
            const d = await resp.json();
            const box = document.getElementById('kb-cleanup-body');
            const fehler = (d.fehler || []).map(f =>
                `<li style="color:var(--danger);">${this._escHtml(f.schluessel)}: ${this._escHtml(f.fehler)}</li>`).join('');
            box.innerHTML = `<p class="kb-hint">${window.t('knowledge.cleanup.done')
                    .replace('{n}', (d.erledigt || []).length)}</p>`
                + ((d.erledigt || []).length
                    ? `<ul class="kb-cl-funde">${d.erledigt.map(e =>
                        `<li>${this._escHtml(e.schluessel)} · ${window.t('knowledge.cleanup.backup')}: `
                        + `<code>${this._escHtml(e.sicherung)}</code></li>`).join('')}</ul>` : '')
                + (fehler ? `<ul class="kb-cl-funde">${fehler}</ul>` : '')
                + (d.hinweis ? `<p class="kb-hint"><b>${this._escHtml(d.hinweis)}</b></p>` : '');
            apply.style.display = 'none';
        } catch (e) {
            this._showNotification(window.t('common.error') + ': ' + e.message, 'error', 'kb-cleanup-body');
        } finally {
            apply.disabled = false;
        }
    }

    // ─── Wissens-Verdichtung ──────────────────────────────────────────

    // laeuft: Laufender Vorgang = drehender Kreis (.jv-pkg-spin, theme.css) – Vereinbarung, eingefordert 2026-11-25
    _compactStatusLine(msg, color, laeuft) {
        const st = document.getElementById('kb-compact-status');
        if (!st) return;
        st.style.display = 'block';
        st.style.color = color || 'var(--text-muted)';
        st.textContent = msg;
        if (laeuft) {
            const k = document.createElement('span');
            k.className = 'jv-pkg-spin';
            k.setAttribute('aria-hidden', 'true');
            st.insertBefore(k, st.firstChild);
        }
    }

    async compactLearned(btn) {
        if (btn) {
            btn.disabled = true;
            btn.textContent = window.t('knowledge.compact.running');
            const k = document.createElement('span');
            k.className = 'jv-pkg-spin';
            k.setAttribute('aria-hidden', 'true');
            btn.insertBefore(k, btn.firstChild);
        }
        this._compactStatusLine(window.t('knowledge.compact.status_running'), 'var(--text-muted)', true);
        try {
            const resp = await fetch('/api/knowledge/compact', {
                method: 'POST',
                headers: { 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) }
            });
            const data = await resp.json().catch(() => ({}));
            if (!resp.ok || data.error) throw new Error(data.error || ('HTTP ' + resp.status));
            if (data.skipped) {
                this._compactStatusLine(window.t('knowledge.compact.nothing'), 'var(--text-muted)');
            } else {
                this._compactStatusLine(
                    window.t('knowledge.compact.done')
                        .replace('{in}', data.files_in)
                        .replace('{out}', data.files_out)
                        .replace('{topics}', (data.topics || []).join(', ')),
                    'var(--success)');
            }
            setTimeout(() => this.fetchStats(), 2500);
        } catch (e) {
            this._compactStatusLine(window.t('knowledge.compact.fail').replace('{msg}', e.message), 'var(--danger)');
            if (btn) { btn.disabled = false; btn.textContent = window.t('knowledge.compact.btn'); }
        }
    }

    async setCompactAuto(cb) {
        try {
            const resp = await fetch('/api/knowledge/compact_config', {
                method: 'POST',
                headers: {
                    'Authorization': 'Bearer ' + (window.JarvisSitzung.token()),
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({ auto: !!cb.checked })
            });
            if (!resp.ok) throw new Error('HTTP ' + resp.status);
            this._compactStatusLine(cb.checked
                ? window.t('knowledge.compact.auto_on')
                : window.t('knowledge.compact.auto_off'), 'var(--success)');
        } catch (e) {
            cb.checked = !cb.checked;
            this._compactStatusLine(window.t('knowledge.compact.fail').replace('{msg}', e.message), 'var(--danger)');
        }
    }

    showCompactInfo(show) {
        const m = document.getElementById('kb-compact-modal');
        if (m) m.classList.toggle('open', !!show);
    }

    async downloadLearnedJson(btn, split) {
        const orig = btn ? btn.textContent : '';
        const st = document.getElementById('kb-export-status');
        const setStatus = (msg, color) => {
            if (!st) return;
            st.style.display = 'block';
            st.style.color = color || 'var(--text-muted)';
            st.textContent = msg;
        };
        const withEmb = document.getElementById('kb-export-embeddings')?.checked;
        const withLlm = document.getElementById('kb-export-llm')?.checked;
        if (btn) { btn.disabled = true; btn.textContent = window.t('knowledge.learned.exporting'); }
        setStatus(withLlm ? window.t('knowledge.learned.export_running_llm')
                          : window.t('knowledge.learned.export_running'), 'var(--warning)');
        try {
            const params = [];
            if (withEmb) params.push('embeddings=1');
            if (withLlm) params.push('llm=1');
            if (split)   params.push('split=1');
            const resp = await fetch('/api/knowledge/export' + (params.length ? '?' + params.join('&') : ''), {
                headers: { 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) }
            });
            if (!resp.ok) {
                let detail = 'HTTP ' + resp.status;
                if (resp.status === 404) detail += ' – Echt-System evtl. nicht aktuell (Update nötig)';
                throw new Error(detail);
            }
            const blob = await resp.blob();
            // Dateinamen aus Content-Disposition lesen, sonst Fallback
            let fname = 'jarvis_gelerntes_wissen.zip';
            const cd = resp.headers.get('Content-Disposition') || '';
            const m = cd.match(/filename="?([^"]+)"?/);
            if (m) fname = m[1];
            const sizeKb = Math.max(1, Math.round(blob.size / 1024));
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url; a.download = fname;
            document.body.appendChild(a); a.click(); a.remove();
            setTimeout(() => URL.revokeObjectURL(url), 2000);
            setStatus(`✓ ${fname} (${sizeKb} KB)`, 'var(--success)');
            setTimeout(() => { if (st) st.style.display = 'none'; }, 6000);
        } catch (e) {
            setStatus('✗ ' + (window.t('knowledge.learned.export_fail') || 'Export fehlgeschlagen') + ': ' + e.message, 'var(--danger)');
        } finally {
            if (btn) { btn.disabled = false; btn.textContent = orig; }
        }
    }

    async toggleLearnedList() {
        const el = document.getElementById('kb-learned-list');
        if (!el) return;
        if (el.style.display !== 'none') { el.style.display = 'none'; return; }
        el.innerHTML = `<div class="kb-files-loading">${window.t('knowledge.loading')}</div>`;
        el.style.display = 'block';
        try {
            const resp = await fetch('/api/knowledge/learned', {
                headers: { 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) }
            });
            if (!resp.ok) throw new Error('HTTP ' + resp.status);
            const files = await resp.json();
            if (!files.length) {
                el.innerHTML = `<div class="kb-files-empty" style="padding:10px 0;">${window.t('knowledge.learned.no_entries')}</div>`;
                return;
            }
            el.innerHTML = files.map((f, i) => {
                const d = new Date(f.mtime * 1000);
                const dateStr = d.toLocaleDateString('de-DE', {day:'2-digit',month:'2-digit',year:'numeric'}) +
                                ' ' + d.toLocaleTimeString('de-DE', {hour:'2-digit',minute:'2-digit'});
                const safeId = 'lf_' + i;
                return `
                <div class="kb-learned-item" id="${safeId}">
                    <div class="kb-learned-item-header">
                        <span class="kb-learned-item-title" title="${this._escHtml(f.path)}">${this._escHtml(f.title)}</span>
                        <span class="kb-learned-item-date">${dateStr} · ${f.size_kb} KB · ${this._escHtml(f.herkunft ? window.t('knowledge.learned.herkunft').replace('{wer}', f.herkunft) : window.t('knowledge.learned.herkunft_unbekannt'))}</span>
                        <div class="kb-learned-item-actions">
                            <button class="kb-btn-sm" data-kb-aktion="toggleLearnedEdit" data-kb-item="${safeId}" data-kb-pfad="${this._escHtml(f.path)}">${JarvisIcons.pencil()}</button>
                            <button class="kb-btn-sm kb-btn-del" data-kb-aktion="deleteLearnedFile" data-kb-pfad="${this._escHtml(f.path)}" title="${window.t('common.delete')}">${JarvisIcons.trash()}</button>
                        </div>
                    </div>
                    <div class="kb-learned-item-editor" id="${safeId}_editor" style="display:none;"></div>
                </div>`;
            }).join('');
        } catch (e) {
            el.innerHTML = `<div class="kb-files-error">${window.t('common.error')}: ${e.message}</div>`;
        }
    }

    async toggleLearnedEdit(itemId, filePath) {
        const editorEl = document.getElementById(itemId + '_editor');
        if (!editorEl) return;
        if (editorEl.style.display !== 'none') { editorEl.style.display = 'none'; return; }
        editorEl.innerHTML = `<div class="kb-files-loading">${window.t('knowledge.loading')}</div>`;
        editorEl.style.display = 'block';
        try {
            const resp = await fetch('/api/knowledge/file_read?path=' + encodeURIComponent(filePath), {
                headers: { 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) }
            });
            if (!resp.ok) throw new Error('HTTP ' + resp.status);
            const data = await resp.json();
            // Inhalt NICHT ins Markup: eine Lernnotiz kann Fremdtext tragen, ein
            // "</textarea><img onerror=…>" darin waere ausfuehrbar (BSI H4-Rest).
            editorEl.innerHTML = `
                <textarea class="kb-learned-textarea" id="${this._escHtml(itemId)}_ta"></textarea>
                <div class="kb-learned-editor-btns">
                    <button class="kb-btn-sm kb-btn-save" data-kb-aktion="saveLearnedFile" data-kb-pfad="${this._escHtml(filePath)}" data-kb-item="${this._escHtml(itemId)}">${window.t('knowledge.learned.save_btn')}</button>
                    <button class="kb-btn-sm" data-kb-aktion="ausblenden" data-kb-ziel="${this._escHtml(itemId)}_editor">${window.t('common.cancel')}</button>
                </div>`;
            editorEl.querySelector('.kb-learned-textarea').value = data.content || '';
        } catch (e) {
            editorEl.innerHTML = `<div class="kb-files-error">${window.t('common.error')}: ${e.message}</div>`;
        }
    }

    async saveLearnedFile(filePath, itemId) {
        const ta = document.getElementById(itemId + '_ta');
        if (!ta) return;
        try {
            const resp = await fetch('/api/knowledge/file_write', {
                method: 'PUT',
                headers: {
                    'Content-Type': 'application/json',
                    'Authorization': 'Bearer ' + (window.JarvisSitzung.token())
                },
                body: JSON.stringify({ path: filePath, content: ta.value })
            });
            if (!resp.ok) throw new Error('HTTP ' + resp.status);
            this._showNotification(window.t('knowledge.learned.saved'), 'success');
            document.getElementById(itemId + '_editor').style.display = 'none';
        } catch (e) {
            this._showNotification(window.t('common.error') + ': ' + e.message, 'error');
        }
    }

    async deleteLearnedFile(filePath) {
        if (!confirm(window.t('knowledge.learned.delete_confirm'))) return;
        try {
            // Eigener Endpunkt (BSI M9): /api/knowledge/files laesst nur Dateien
            // in Wissensordnern zu – Lernnotizen liegen ausserhalb, jeder Klick
            // endete dort mit 403.
            const resp = await fetch('/api/knowledge/learned', {
                method: 'DELETE',
                headers: {
                    'Content-Type': 'application/json',
                    'Authorization': 'Bearer ' + (window.JarvisSitzung.token())
                },
                body: JSON.stringify({ path: filePath })
            });
            if (!resp.ok) { const err = await resp.json(); throw new Error(err.error || 'HTTP ' + resp.status); }
            this._showNotification(window.t('knowledge.learned.deleted'), 'success');
            // Liste und Stats neu laden
            const listEl = document.getElementById('kb-learned-list');
            if (listEl) listEl.style.display = 'none';
            await this.fetchStats();
            await this.toggleLearnedList();
        } catch (e) {
            this._showNotification(window.t('common.error') + ': ' + e.message, 'error');
        }
    }

    async setSearchMode(mode) {
        try {
            const resp = await fetch('/api/skills/knowledge/config', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'Authorization': 'Bearer ' + (window.JarvisSitzung.token())
                },
                body: JSON.stringify({ search_mode: mode })
            });
            if (!resp.ok) throw new Error('HTTP ' + resp.status);

            // Toggle-Buttons aktualisieren
            document.querySelectorAll('.kb-toggle-btn').forEach(btn => {
                btn.classList.toggle('active', btn.dataset.mode === mode);
            });
        } catch (e) {
            console.error('Suchmodus setzen fehlgeschlagen:', e);
        }
    }

    // Eindeutige, DOM-taugliche ID aus einem (beliebig tiefen) Ordnerpfad.
    _pathId(path) {
        return 'kbn-' + btoa(unescape(encodeURIComponent(path))).replace(/[^a-zA-Z0-9]/g, '');
    }

    _escHtml(s) {
        return String(s == null ? '' : s).replace(/[&<>"]/g,
            c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
    }

    // HTML eines Ordner-Knotens. Wurzeln behalten Bearbeiten/Entfernen; Unterordner
    // bekommen Löschen. Beide erhalten "Unterordner erstellen" (➕).
    // Der Pfad, wie ein Mensch ihn liest: ohne den Praefix `data/rag/` bzw.
    // `/mnt/rag/`, der in JEDER Zeile derselbe ist (Vorgabe 2026-09-13).
    //
    // ⚠ DAS IST DER RUECKFALL, nicht der Regelweg: die Endpunkte liefern
    // `display` mit, berechnet von `backend/rag_pfad.anzeige()`. Dieser Helfer
    // greift nur, wenn das Feld fehlt (aelteres Backend, halb ausgerollter
    // Stand) – ohne ihn stuende dort der rohe Pfad, und der Umbau saehe wie ein
    // Fehler aus. Ein Test haelt beide Fassungen deckungsgleich.
    _anzeigePfad(path) {
        const s = String(path == null ? '' : path).replace(/\\/g, '/').trim().replace(/\/+$/, '');
        if (!s) return '';
        for (const basis of ['data/rag', '/mnt/rag', '/mnt/jarvis-kb']) {
            if (s.startsWith(basis + '/')) return s.slice(basis.length + 1).replace(/^\/+|\/+$/g, '') || s;
        }
        return s;
    }

    _folderNodeHtml(path, exists, isRoot, hasChildren, display) {
        const id = this._pathId(path);
        // Pfad als HTML-maskiertes data-Attribut (BSI H4: kein Inline-Handler
        // mehr, der Delegations-Listener liest ihn aus dataset zurueck).
        const sp = this._escHtml(path);
        // Wurzelordner: der ganze Weg ohne Praefix. Unterordner: nur ihr eigener
        // Name – sie stehen eingerueckt unter ihrer Wurzel, der Rest waere Rauschen.
        const name = isRoot ? (display || this._anzeigePfad(path)) : path.split('/').pop();
        // Symbol richtet sich danach, ob der Ordner Unterordner enthält:
        // 🗂️ = mit Unterordnern, 📁 = ohne, ⚠️ = existiert nicht.
        const icon = exists === false ? '⚠️' : (hasChildren ? '🗂️' : '📁');
        const T = (k, d) => (window.t && window.t(k)) || d;
        const addSub = `<button class="kb-btn-remove kb-btn-addsub" title="${T('knowledge.subfolder_create_title', 'Unterordner erstellen')}"
                data-kb-aktion="createSubfolder" data-kb-pfad="${sp}">➕</button>`;
        // Ein freigegebener Ordner traegt ZUSAETZLICH eine Marke (⇄) direkt hinter
        // dem Namen: der Blick geht beim Durchsehen einer langen Liste nach links
        // auf Symbol und Name, nicht in die Knopfspalte am rechten Rand. Das
        // Ordner-Symbol selbst bleibt unangetastet – es traegt schon eine Aussage
        // (existiert / hat Unterordner) und wuerde die verlieren.
        // ⇄ statt eines Emojis: monochrom, folgt dem Theme und ist dasselbe
        // Zeichen wie im Kopf der Funktionsbeschreibung.
        //
        // Fuenftes Symbol: Freigabe fuer andere Jarvis-Standorte (Pull-Sync).
        // Steht an WURZEL- UND Unterordnern – eine Freigabe umfasst immer den
        // ganzen Unterbaum, wer nur einen Teilbereich abgeben will, gibt eben
        // den Unterordner frei. Ist der Ordner bereits freigegeben, sagt es der
        // Zustand am Symbol (`is-shared`), sonst waere nicht erkennbar, dass
        // Wissen dieses Ordners nach draussen geht.
        const geteilt = this._sharedFolders && this._sharedFolders.has(path);
        const share = `<button class="kb-btn-remove kb-btn-share${geteilt ? ' is-shared' : ''}"
                title="${geteilt ? T('kbsync.share_open_title', 'Freigabe für andere Standorte – aktiv')
                                 : T('kbsync.share_title', 'Ordner für andere Standorte freigeben')}"
                data-kb-aktion="openShare" data-kb-pfad="${sp}">🔗</button>`;
        // Die GEGENRICHTUNG zur Freigabe: ein Spiegel-Ordner ist die Kopie eines
        // fremden Standorts. Eigenes Zeichen ⇥ – bewusst aus derselben
        // Zeichenfamilie wie ⇄ (monochrom, folgt dem Theme), aber unverwechselbar:
        // EIN Pfeil, der auf einen Balken laeuft = Einbahnstrasse, kommt herein
        // und endet hier. Dazu eine eigene Farbe (siehe style.css) – Farbe allein
        // waere keine Information, zwei gleiche Zeichen in zwei Farben aber auch
        // nicht unterscheidbar, wenn man nur eines davon sieht.
        //
        // Warum das ueberhaupt sichtbar sein MUSS: der Ordner ist
        // schreibgeschuetzt (Upload, Umbenennen und Loeschen antworten mit 409)
        // und sein Inhalt wird bei jeder Synchronisation ueberschrieben. Ohne
        // Marke ist er von einem normalen Wissensordner nicht zu unterscheiden –
        // man erfaehrt es erst, wenn ein Upload abgewiesen wird.
        const spiegel = this._mirrorFolders && this._mirrorFolders.has(path);
        const spiegelMark = spiegel
            ? `<span class="kb-mirror-mark" title="${this._escHtml(this._spiegelTitel(path))}">⇥</span>`
            : '';
        // Der Name traegt `flex:1` und schiebt alles Folgende an den rechten Rand –
        // die Marke landete dadurch neben dem Aufklapp-Pfeil statt hinter dem
        // Namen (im Screenshot gesehen). Bei einem markierten Ordner uebernimmt
        // deshalb ein Namensbereich das flex:1, der Name selbst waechst darin nur
        // so weit wie noetig. Unmarkierte Zeilen bleiben unveraendert.
        // Reihenfolge wie in `_setzeMarke`: Spiegel vor Freigabe.
        const pfadSpan = `<span class="kb-folder-path" title="${this._escHtml(path)}">${this._escHtml(name)}</span>`;
        const shareMark = geteilt
            ? `<span class="kb-share-mark" title="${T('kbsync.share_mark_title',
                        'Für andere Standorte freigegeben – dieser Ordner wird nach außen gelesen')}">⇄</span>`
            : '';
        const nameTeil = (spiegel || geteilt)
            ? `<span class="kb-folder-nameflex">${pfadSpan}${spiegelMark}${shareMark}</span>`
            : pfadSpan;
        // Unterordner als EIGENER Speicherordner einer Wissensgruppe (2026-10-21):
        // zwei Gruppen teilen sich einen Wurzelordner, jede bekommt ihren
        // Unterordner. Derselbe Dialog wie beim Wurzelordner (`editFolder`) –
        // dort ohne Umbenennen, das hat der Unterordner als eigenen Knopf.
        const gruppen = `<button class="kb-btn-remove kb-btn-groups" title="${T('knowledge.subfolder_groups_title', 'Wissensgruppen zuordnen – Unterordner als eigener Speicherordner')}"
                data-kb-aktion="editFolder" data-kb-pfad="${sp}">${JarvisIcons.tag()}</button>`;
        // Wurzelordner wie Unterordner: Bleistift = UMBENENNEN, Etikett =
        // Wissensgruppen (Vorgabe 2026-10-21; vorher oeffnete der Bleistift einen
        // gemeinsamen Dialog fuer beides). Umbenennen geht nur fuer einen
        // Wurzelordner direkt unter data/rag – ein anderer bekommt keinen Bleistift
        // statt eines Knopfes, der beim Klick abgewiesen wird.
        const RAG = 'data/rag/';
        const umbenennbar = path.startsWith(RAG) && !path.slice(RAG.length).includes('/');
        const stift = umbenennbar
            ? `<button class="kb-btn-remove kb-btn-rename" title="${T('knowledge.folder_rename_title', 'Ordner umbenennen')}"
                    data-kb-aktion="renameFolder" data-kb-pfad="${sp}">${JarvisIcons.pencil()}</button>`
            : '';
        const wurzelGruppen = `<button class="kb-btn-remove kb-btn-groups" title="${T('knowledge.share_groups_title', 'Wissensgruppen zuordnen')}"
                data-kb-aktion="editFolder" data-kb-pfad="${sp}">${JarvisIcons.tag()}</button>`;
        // Wurzel verschieben (2026-10-21): sie wird Unterordner des Ziels und
        // verlaesst die Ordnerliste. Nur wo auch umbenannt werden kann – der
        // Server nimmt ausschliesslich Wurzeln direkt unter data/rag an.
        const wurzelSchieben = umbenennbar
            ? `<button class="kb-btn-remove kb-btn-movesub" title="${T('knowledge.folder_move_title', 'Ordner verschieben – wird Unterordner des Ziels')}"
                    data-kb-aktion="moveSubfolder" data-kb-pfad="${sp}">📂</button>`
            : '';
        const actions = isRoot
            ? `${stift}${addSub}${share}${wurzelGruppen}${wurzelSchieben}<button class="kb-btn-remove" title="${T('knowledge.folder_remove_title', 'Ordner entfernen')}"
                    data-kb-aktion="removeFolder" data-kb-pfad="${sp}">${JarvisIcons.trash()}</button>`
            : `<button class="kb-btn-remove kb-btn-rename" title="${T('knowledge.subfolder_rename_title', 'Unterordner umbenennen')}"
                    data-kb-aktion="renameSubfolder" data-kb-pfad="${sp}">${JarvisIcons.pencil()}</button>${addSub}${share}${gruppen}<button class="kb-btn-remove kb-btn-movesub" title="${T('knowledge.subfolder_move_title', 'Unterordner verschieben')}"
                    data-kb-aktion="moveSubfolder" data-kb-pfad="${sp}">📂</button><button class="kb-btn-remove" title="${T('knowledge.subfolder_remove_title', 'Unterordner löschen')}"
                    data-kb-aktion="deleteSubfolder" data-kb-pfad="${sp}">${JarvisIcons.trash()}</button>`;
        return `
            <div class="kb-folder-item${isRoot ? '' : ' kb-subfolder-item'}" data-path="${this._escHtml(path)}">
                <div class="kb-folder-header">
                    <button class="kb-folder-toggle" title="${T('knowledge.folder_files_title', 'Dateien anzeigen')}"
                        data-kb-aktion="toggleDir" data-kb-pfad="${sp}" data-kb-id="${id}">
                        <span class="kb-folder-icon">${icon}</span>
                        ${nameTeil}
                        <span class="kb-folder-arrow" id="${id}-arr">▶</span>
                    </button>
                    ${actions}
                </div>
                <div class="kb-folder-files" id="${id}-body" style="display:none;"></div>
            </div>`;
    }

    _renderFolders(folders) {
        const el = document.getElementById('kb-folder-list');
        if (!el) return;
        if (!folders || folders.length === 0) {
            el.innerHTML = `<div class="kb-empty">${window.t('knowledge.no_folders')}</div>`;
            return;
        }
        el.innerHTML = folders.map(f => this._folderNodeHtml(f.path, f.exists, true, f.has_children, f.display)).join('');
    }

    // Ordner auf-/zuklappen; lädt Unterordner + Dateien per /api/knowledge/browse.
    async toggleDir(path, id) {
        const body = document.getElementById(`${id}-body`);
        const arrow = document.getElementById(`${id}-arr`);
        if (!body) return;
        if (body.style.display !== 'none') {
            body.style.display = 'none';
            if (arrow) arrow.textContent = '▶';
            return;
        }
        body.style.display = 'block';
        if (arrow) arrow.textContent = '▼';
        body.innerHTML = `<div class="kb-files-loading">${window.t('knowledge.loading')}</div>`;
        await this._loadDir(path, id, body);
    }

    // Inhalt eines Ordner-Knotens laden/rendern (Unterordner-Knoten + eigene Dateien).
    async _loadDir(path, id, body) {
        try {
            const resp = await fetch('/api/knowledge/browse?path=' + encodeURIComponent(path), {
                headers: { 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) }
            });
            if (!resp.ok) {
                const e = await resp.json().catch(() => ({}));
                throw new Error(e.error || 'HTTP ' + resp.status);
            }
            const data = await resp.json();
            const subs = (data.subfolders || []).map(sf =>
                this._folderNodeHtml(sf.path, true, false, sf.has_children)).join('');
            const files = data.files || [];
            const bar = files.length ? `<div class="kb-bulk-bar hidden" id="${id}-bulk">
                    <button class="btn-secondary kb-bulk-move" type="button">${window.t('knowledge.bulk_move') || 'Auswahl verschieben'} (<span class="kb-bulk-count">0</span>)</button>
                    <button class="btn-secondary kb-bulk-del" type="button">${window.t('knowledge.bulk_delete') || 'Auswahl löschen'} (<span class="kb-bulk-count">0</span>)</button>
                    <button class="btn-secondary kb-bulk-clear" type="button">${window.t('knowledge.bulk_clear') || 'Auswahl aufheben'}</button>
                    <span class="kb-bulk-hint">${window.t('knowledge.bulk_hint') || 'Mehrfachauswahl: Klick oder mit der Maus aufziehen'}</span>
                </div>` : '';
            const rows = files.map(f => this._fileRowHtml(f, path)).join('');
            let inner = '';
            if (subs) inner += `<div class="kb-subfolders">${subs}</div>`;
            if (files.length) inner += `<div class="kb-node-files">${bar}${rows}</div>`;
            if (!inner) inner = `<div class="kb-files-empty">${window.t('knowledge.no_files')}</div>`;
            body.innerHTML = inner;
            // Kopf-Symbol dieses Knotens an die tatsächlichen Unterordner angleichen
            // (deckt Anlegen/Löschen von Unterordnern ab, ohne Voll-Refresh).
            const hdrIcon = body.previousElementSibling
                && body.previousElementSibling.querySelector('.kb-folder-icon');
            if (hdrIcon && hdrIcon.textContent !== '⚠️') {
                hdrIcon.textContent = (data.subfolders && data.subfolders.length) ? '🗂️' : '📁';
            }
            // Auswahl/Vorschau NUR auf die direkten Dateien dieses Knotens binden
            // (verschachtelte Unterordner-Dateien haben eigene Container).
            const nodeFiles = body.querySelector(':scope > .kb-node-files');
            if (nodeFiles) {
                this._setupRowSelection(nodeFiles, '.kb-file-item', (paths) =>
                    this._bulkDeleteFiles(paths, () => this._loadDir(path, id, body)),
                    (paths) => this.moveFiles(paths, path));
                this._bindFilePreview(nodeFiles);
            }
        } catch (e) {
            body.innerHTML = `<div class="kb-files-error">${window.t('common.error')}: ${e.message}</div>`;
        }
    }

    // HTML einer Datei-Zeile innerhalb eines Ordner-Knotens.
    _fileRowHtml(f, dirPath) {
        const esc = (s) => this._escHtml(s);
        // HTML-maskiert fuer data-Attribute (BSI H4, siehe _kbAktionen unten)
        const safePath = esc(f.path);
        const dp = esc(dirPath);
        return `
                <div class="kb-file-item" data-path="${esc(f.path)}" id="kb-file-${btoa(unescape(encodeURIComponent(f.path))).replace(/[^a-zA-Z0-9]/g, '')}">
                    <span class="kb-file-icon">${this._fileIcon(f.path)}</span>
                    <span class="kb-file-name" title="${esc(f.path)}">${esc(f.name)}</span>
                    <span class="kb-file-size">${esc(f.size)}</span>
                    <button class="kb-btn-view-file kb-btn-move-file" title="${window.t('knowledge.file_move_title') || 'In anderen Ordner verschieben'}"
                        data-kb-aktion="moveFile" data-kb-pfad="${safePath}" data-kb-dir="${dp}">📂</button>
                    <button class="kb-btn-delete-file" title="${window.t('knowledge.file_delete_title')}"
                        data-kb-aktion="deleteFile" data-kb-pfad="${safePath}" data-kb-dir="${dp}">${JarvisIcons.trash()}</button>
                </div>`;
    }

    // ─── Dateien verschieben (ohne Neu-Embedding) ────────────────────
    // Beim Verschieben aendert sich nur die Adresse eines Dokuments, nicht sein
    // Inhalt. Das Backend schreibt daher lediglich die Index-Metadaten um – die
    // Vektoren bleiben, ein Neu-Indizieren ist nicht noetig.
    async moveFiles(paths, srcDirPath) {
        if (!paths || !paths.length) return;
        const T = (k, d) => window.t(k) || d;

        let folders = [];
        try {
            const resp = await fetch('/api/knowledge/folder_tree', {
                headers: { 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) }
            });
            const data = await resp.json().catch(() => ({}));
            if (!resp.ok) throw new Error(data.error || 'HTTP ' + resp.status);
            folders = data.folders || [];
        } catch (e) {
            this._showNotification(T('common.error', 'Fehler') + ': ' + e.message, 'error');
            return;
        }
        // Quellordner ist kein sinnvolles Ziel
        const options = folders.filter(f => f.path !== srcDirPath);
        if (!options.length) {
            this._showNotification(T('knowledge.move_no_target', 'Kein anderer Wissens-Ordner vorhanden'), 'error');
            return;
        }

        const target = await this._pickFolder(options, paths.length);
        if (!target) return;

        try {
            const resp = await fetch('/api/knowledge/files/move', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'Authorization': 'Bearer ' + (window.JarvisSitzung.token())
                },
                body: JSON.stringify({ paths, target })
            });
            const r = await resp.json().catch(() => ({}));
            if (!resp.ok) throw new Error(r.error || 'HTTP ' + resp.status);

            const moved = (r.moved || []).length;
            const errs = r.errors || [];
            if (moved) {
                const chunks = (r.moved || []).reduce((a, m) => a + (m.chunks || 0), 0);
                this._showNotification(
                    T('knowledge.move_done', '{n} Datei(en) verschoben, {c} Chunks übernommen')
                        .replace('{n}', moved).replace('{c}', chunks), 'success');
            }
            if (errs.length) {
                this._showNotification(errs.map(e => `${e.path.split('/').pop()}: ${e.error}`).join(' · '), 'error');
            }
            // Quell- und Zielordner neu laden, damit beide Seiten stimmen
            await this._refreshDir(srcDirPath);
            await this._refreshDir(target);
            await this.fetchStats();
        } catch (e) {
            this._showNotification(T('common.error', 'Fehler') + ': ' + e.message, 'error');
        }
    }

    // Laedt einen bereits aufgeklappten Ordner-Knoten neu (no-op wenn zugeklappt).
    async _refreshDir(dirPath) {
        const id = this._pathId(dirPath);
        const bodyEl = document.getElementById(`${id}-body`);
        if (bodyEl && bodyEl.style.display !== 'none') await this._loadDir(dirPath, id, bodyEl);
    }

    // Modal zur Zielordner-Auswahl. Loest mit dem Pfad auf oder mit null (Abbruch).
    // ``label`` steht in der Kopfzeile (Anzahl Dateien bzw. Ordnername).
    _pickFolder(options, label) {
        const T = (k, d) => window.t(k) || d;
        const esc = (s) => this._escHtml(s);
        return new Promise((resolve) => {
            document.getElementById('kb-move-modal')?.remove();
            const modal = document.createElement('div');
            modal.id = 'kb-move-modal';
            modal.style.cssText = 'position:fixed;inset:0;z-index:9999;display:flex;align-items:center;justify-content:center;background:rgba(0,0,0,0.6);backdrop-filter:blur(4px);';
            const rows = options.map(f => `
                <button class="kb-move-opt" data-path="${esc(f.path)}" type="button"
                    style="display:block;width:100%;text-align:left;background:none;border:none;border-radius:6px;cursor:pointer;padding:7px 10px;color:var(--text-primary);font-size:0.85rem;padding-left:${10 + f.depth * 16}px;">
                    ${f.is_root ? '📁' : '↳'} ${esc(f.name)}
                    <span style="color:var(--text-muted);font-size:0.75rem;">${esc(f.display || this._anzeigePfad(f.path))}</span>
                </button>`).join('');
            modal.innerHTML = `
                <div style="background:var(--bg-glass);border:1px solid var(--border);border-radius:12px;max-width:560px;width:90vw;max-height:75vh;display:flex;flex-direction:column;box-shadow:0 20px 60px rgba(0,0,0,0.5);">
                    <div style="display:flex;align-items:center;justify-content:space-between;padding:14px 16px;border-bottom:1px solid var(--border);">
                        <span style="font-weight:600;font-size:0.9rem;color:var(--text-primary);">
                            ${T('knowledge.move_title', 'Zielordner wählen')} (${esc(String(label))})
                        </span>
                        <button id="kb-move-close" style="background:none;border:none;color:var(--text-secondary);font-size:1.2rem;cursor:pointer;padding:2px 6px;border-radius:4px;" title="${T('common.close', 'Schließen')}">✕</button>
                    </div>
                    <div style="padding:8px;overflow:auto;flex:1;">${rows}</div>
                    <div style="padding:10px 16px;border-top:1px solid var(--border);color:var(--text-muted);font-size:0.75rem;">
                        ${T('knowledge.move_hint', 'Die Vektor-Einträge ziehen mit um – kein Neu-Indizieren nötig.')}
                    </div>
                </div>`;
            document.body.appendChild(modal);
            const done = (val) => { modal.remove(); resolve(val); };
            modal.querySelector('#kb-move-close').addEventListener('click', () => done(null));
            modal.querySelectorAll('.kb-move-opt').forEach(btn => {
                btn.addEventListener('mouseenter', () => { btn.style.background = 'var(--bg-hover, rgba(255,255,255,0.06))'; });
                btn.addEventListener('mouseleave', () => { btn.style.background = 'none'; });
                btn.addEventListener('click', () => done(btn.getAttribute('data-path')));
            });
        });
    }

    // Unterordner anlegen (physisch, erbt Gruppen der Wurzel – Modell A).
    async createSubfolder(parentPath) {
        const name = (window.prompt(window.t('knowledge.subfolder_prompt') || 'Name des neuen Unterordners:') || '').trim();
        if (!name) return;
        try {
            const resp = await fetch('/api/knowledge/subfolders', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) },
                body: JSON.stringify({ parent: parentPath, name })
            });
            const r = await resp.json().catch(() => ({}));
            if (!resp.ok) throw new Error(r.error || 'HTTP ' + resp.status);
            this._showNotification(window.t('knowledge.subfolder_created') || 'Unterordner erstellt', 'success');
            const id = this._pathId(parentPath);
            const bodyEl = document.getElementById(`${id}-body`);
            if (bodyEl && bodyEl.style.display !== 'none') await this._loadDir(parentPath, id, bodyEl);
            else await this.toggleDir(parentPath, id);   // aufklappen + laden
        } catch (e) {
            this._showNotification(window.t('common.error') + ': ' + e.message, 'error');
        }
    }

    // Unterordner löschen (Index/Gruppen immer, Dateien optional).
    async deleteSubfolder(path) {
        const name = path.split('/').pop();
        if (!confirm((window.t('knowledge.subfolder_delete_confirm') || 'Unterordner „{name}" entfernen? Das darin indizierte Wissen wird entfernt.').replace('{name}', name))) return;
        const withFiles = confirm(window.t('knowledge.subfolder_delete_files') || 'Auch die Dateien auf der Platte löschen?\n\nOK = Ordner + Dateien löschen · Abbrechen = nur aus dem Index entfernen');
        try {
            const resp = await fetch('/api/knowledge/subfolders', {
                method: 'DELETE',
                headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) },
                body: JSON.stringify({ path, delete_files: withFiles })
            });
            const r = await resp.json().catch(() => ({}));
            if (!resp.ok) throw new Error(r.error || 'HTTP ' + resp.status);
            this._showNotification(window.t('knowledge.subfolder_removed') || 'Unterordner entfernt', 'success');
            const parent = path.split('/').slice(0, -1).join('/');
            const pid = this._pathId(parent);
            const bodyEl = document.getElementById(`${pid}-body`);
            if (bodyEl && bodyEl.style.display !== 'none') await this._loadDir(parent, pid, bodyEl);
            if (window.KbGroups) await this._refreshGroups();
        } catch (e) {
            this._showNotification(window.t('common.error') + ': ' + e.message, 'error');
        }
    }

    // Unterordner umbenennen. Gruppen werden weiter von der Wurzel geerbt (Modell A),
    // daher nur Umbenennen – kein Gruppen-Dialog wie bei Wurzelordnern.
    // Wurzelordner unter data/rag umbenennen – das indizierte Wissen und die
    // Gruppen-Zuordnungen zieht der Server mit (PUT /api/knowledge/folders).
    // Bis 2026-10-21 ein Feld im Gruppen-Dialog, jetzt ein eigener Knopf wie
    // beim Unterordner.
    async renameFolder(folder) {
        const RAG = 'data/rag/';
        if (!folder.startsWith(RAG) || folder.slice(RAG.length).includes('/')) return;
        const cur = folder.slice(RAG.length);
        const frage = (window.t('knowledge.folder_rename_prompt') || 'Neuer Name für "{folder}":')
            .replace('{folder}', cur);
        const name = (window.prompt(frage, cur) || '').trim();
        if (!name || name === cur) return;
        try {
            const resp = await fetch('/api/knowledge/folders', {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) },
                body: JSON.stringify({ path: folder, new_name: name })
            });
            const r = await resp.json().catch(() => ({}));
            if (!resp.ok) throw new Error(r.error || 'HTTP ' + resp.status);
            this._showNotification(window.t('knowledge.folder_renamed') || 'Ordner umbenannt', 'success');
            await this.fetchStats();
            if (window.KbGroups) await this._refreshGroups();
        } catch (e) {
            this._showNotification(window.t('common.error') + ': ' + e.message, 'error');
        }
    }

    async renameSubfolder(path) {
        const cur = path.split('/').pop();
        const name = (window.prompt(window.t('knowledge.subfolder_rename_prompt') || 'Neuer Name des Unterordners:', cur) || '').trim();
        if (!name || name === cur) return;
        try {
            const resp = await fetch('/api/knowledge/subfolders', {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) },
                body: JSON.stringify({ path, new_name: name })
            });
            const r = await resp.json().catch(() => ({}));
            if (!resp.ok) throw new Error(r.error || 'HTTP ' + resp.status);
            this._showNotification(window.t('knowledge.subfolder_renamed') || 'Unterordner umbenannt', 'success');
            const parent = path.split('/').slice(0, -1).join('/');
            const pid = this._pathId(parent);
            const bodyEl = document.getElementById(`${pid}-body`);
            if (bodyEl && bodyEl.style.display !== 'none') await this._loadDir(parent, pid, bodyEl);
            if (window.KbGroups) await this._refreshGroups();
        } catch (e) {
            this._showNotification(window.t('common.error') + ': ' + e.message, 'error');
        }
    }

    // Unterordner unter einen anderen Ordner haengen (ohne Neu-Embedding).
    async moveSubfolder(path) {
        const T = (k, d) => window.t(k) || d;
        let folders = [];
        try {
            const resp = await fetch('/api/knowledge/folder_tree', {
                headers: { 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) }
            });
            const data = await resp.json().catch(() => ({}));
            if (!resp.ok) throw new Error(data.error || 'HTTP ' + resp.status);
            folders = data.folders || [];
        } catch (e) {
            this._showNotification(T('common.error', 'Fehler') + ': ' + e.message, 'error');
            return;
        }
        const parent = path.split('/').slice(0, -1).join('/');
        // Weder der Ordner selbst, noch seine eigenen Unterordner (Schleife),
        // noch der aktuelle Elternordner sind sinnvolle Ziele.
        const options = folders.filter(f =>
            f.path !== path && !f.path.startsWith(path + '/') && f.path !== parent);
        // Oberste Ebene (2026-10-21): ein Unterordner unter data/rag kann wieder
        // eigener Wissensordner werden – die Gegenrichtung zu "Wurzel
        // verschieben". data/rag steht in keiner Ordnerliste, deshalb hier von
        // Hand und ganz oben. Fuer eine Wurzel waere es kein Ziel (liegt dort).
        const RAG = 'data/rag';
        if (path.startsWith(RAG + '/') && parent !== RAG) {
            options.unshift({ path: RAG, depth: 0, is_root: true,
                name: T('knowledge.move_top_level', 'Wissensordner (oberste Ebene)'),
                display: T('knowledge.move_top_level_hint', 'wird eigener Wissensordner') });
        }
        if (!options.length) {
            this._showNotification(T('knowledge.move_no_target', 'Kein anderer Zielordner vorhanden'), 'error');
            return;
        }
        const target = await this._pickFolder(options, path.split('/').pop());
        if (!target) return;

        try {
            const resp = await fetch('/api/knowledge/subfolders/move', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) },
                body: JSON.stringify({ path, target })
            });
            const r = await resp.json().catch(() => ({}));
            if (!resp.ok) throw new Error(r.error || 'HTTP ' + resp.status);
            const chunks = (r.moved && r.moved.vector_chunks) || 0;
            // Eine verschobene WURZEL verschwindet aus der Ordnerliste – das muss
            // die Meldung sagen, sonst sieht es aus, als sei der Ordner weg.
            const meldung = r.was_root
                ? T('knowledge.folder_moved', 'Ordner verschoben – jetzt Unterordner von {ziel}, {c} Chunks übernommen')
                    .replace('{ziel}', this._anzeigePfad(target))
                : r.now_root
                    ? T('knowledge.folder_now_root', 'Ordner verschoben – jetzt eigener Wissensordner, {c} Chunks übernommen')
                    : T('knowledge.subfolder_moved', 'Unterordner verschoben, {c} Chunks übernommen');
            this._showNotification(meldung.replace('{c}', chunks), 'success');
            await this._refreshDir(parent);
            await this._refreshDir(target);
            await this.fetchStats();
            if (window.KbGroups) await this._refreshGroups();
        } catch (e) {
            this._showNotification(T('common.error', 'Fehler') + ': ' + e.message, 'error');
        }
    }

    // ─── Mehrfachauswahl (Klick + Maus-Drag/Rubber-Band) – generisch ────
    // container: Listen-Element (position:relative); rowSel: Zeilen-Selektor;
    // onBulk(paths): Aktion fuer die ausgewaehlten data-path-Werte.
    _setupRowSelection(container, rowSel, onBulk, onBulkMove) {
        if (!container) return;
        // Bezugspunkt fuer das absolut positionierte Auswahl-Rechteck
        try { if (getComputedStyle(container).position === 'static') container.style.position = 'relative'; } catch (e) {}
        const self = this;
        const items = () => Array.prototype.slice.call(container.querySelectorAll(rowSel));
        const selected = () => Array.prototype.slice.call(container.querySelectorAll(rowSel + '.selected'));
        const bar = container.querySelector('.kb-bulk-bar');
        const updateBar = () => {
            if (!bar) return;
            const n = selected().length;
            bar.classList.toggle('hidden', n === 0);
            // Es kann mehrere Aktions-Buttons mit eigenem Zaehler geben (z.B. in der
            // Gruppen-Ansicht "Löschen" + "Aus Gruppe entfernen").
            bar.querySelectorAll('.kb-bulk-count').forEach(c => { c.textContent = String(n); });
        };
        // Einzelklick schaltet Auswahl um (nicht auf Buttons/Links)
        container.addEventListener('click', (e) => {
            if (e.target.closest('button, a, input')) return;
            const row = e.target.closest(rowSel);
            if (!row || !container.contains(row)) return;
            if (self._dragMoved) return;
            row.classList.toggle('selected');
            updateBar();
        });
        if (bar) {
            const del = bar.querySelector('.kb-bulk-del');
            const clr = bar.querySelector('.kb-bulk-clear');
            if (del) del.addEventListener('click', () => {
                const paths = selected().map(it => it.getAttribute('data-path')).filter(Boolean);
                if (paths.length) onBulk(paths);
            });
            const mv = bar.querySelector('.kb-bulk-move');
            if (mv && onBulkMove) mv.addEventListener('click', () => {
                const paths = selected().map(it => it.getAttribute('data-path')).filter(Boolean);
                if (paths.length) onBulkMove(paths);
            });
            if (clr) clr.addEventListener('click', () => {
                items().forEach(it => it.classList.remove('selected')); updateBar();
            });
        }
        // Maus-Drag: Auswahl-Rechteck. Start nur auf leerer Flaeche (nicht Buttons).
        let sx = 0, sy = 0, rubber = null, additive = false;
        const onDown = (e) => {
            if (e.button !== 0 || e.target.closest('button, a, input')) return;
            self._dragMoved = false;
            additive = e.ctrlKey || e.metaKey || e.shiftKey;
            const r = container.getBoundingClientRect();
            sx = e.clientX - r.left + container.scrollLeft;
            sy = e.clientY - r.top + container.scrollTop;
            document.addEventListener('mousemove', onMove);
            document.addEventListener('mouseup', onUp);
        };
        const onMove = (e) => {
            const r = container.getBoundingClientRect();
            const cx = e.clientX - r.left + container.scrollLeft;
            const cy = e.clientY - r.top + container.scrollTop;
            if (!rubber) {
                if (Math.abs(cx - sx) < 4 && Math.abs(cy - sy) < 4) return;
                self._dragMoved = true;
                container.classList.add('kb-selecting');
                rubber = document.createElement('div'); rubber.className = 'kb-rubber';
                container.appendChild(rubber);
                if (!additive) items().forEach(it => it.classList.remove('selected'));
            }
            const x = Math.min(sx, cx), y = Math.min(sy, cy), w = Math.abs(cx - sx), h = Math.abs(cy - sy);
            rubber.style.left = x + 'px'; rubber.style.top = y + 'px';
            rubber.style.width = w + 'px'; rubber.style.height = h + 'px';
            const cr = container.getBoundingClientRect();
            items().forEach(it => {
                const b = it.getBoundingClientRect();
                const iy1 = b.top - cr.top + container.scrollTop, iy2 = iy1 + b.height;
                const ix1 = b.left - cr.left + container.scrollLeft, ix2 = ix1 + b.width;
                const hit = !(iy2 < y || iy1 > y + h || ix2 < x || ix1 > x + w);
                if (hit) it.classList.add('selected');
                else if (!additive) it.classList.remove('selected');
            });
            updateBar();
        };
        const onUp = () => {
            document.removeEventListener('mousemove', onMove);
            document.removeEventListener('mouseup', onUp);
            if (rubber) { rubber.remove(); rubber = null; }
            container.classList.remove('kb-selecting');
            updateBar();
            setTimeout(() => { self._dragMoved = false; }, 0);
        };
        container.addEventListener('mousedown', onDown);
        updateBar();
    }

    // Sammel-Löschen von Dateien (per Pfad); refresh() lädt die Liste neu.
    async _bulkDeleteFiles(paths, refresh) {
        if (!paths || !paths.length) return;
        const msg = (window.t('knowledge.bulk_delete_confirm') || '{n} Dateien wirklich löschen?').replace('{n}', paths.length);
        if (!confirm(msg)) return;
        const token = window.JarvisSitzung.token();
        let ok = 0, fail = 0;
        for (const p of paths) {
            try {
                const r = await fetch('/api/knowledge/files', {
                    method: 'DELETE',
                    headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token },
                    body: JSON.stringify({ path: p })
                });
                if (r.ok) ok++; else fail++;
            } catch (e) { fail++; }
        }
        this._showNotification(
            (window.t('knowledge.bulk_deleted') || '{n} gelöscht').replace('{n}', ok)
            + (fail ? ' · ' + fail + ' ' + (window.t('knowledge.bulk_failed') || 'fehlgeschlagen') : ''),
            fail ? 'error' : 'success');
        if (refresh) await refresh();
        await this.fetchStats();
    }

    // Sammel-Entfernen aus einer Gruppe (Zuordnung lösen, Datei bleibt bestehen).
    async _bulkRemoveFromGroup(paths, gid) {
        if (!paths || !paths.length || !window.KbGroups) return;
        const msg = (window.t('knowledge.bulk_remove_confirm') || '{n} Dokumente aus der Gruppe entfernen?').replace('{n}', paths.length);
        if (!confirm(msg)) return;
        const KG = window.KbGroups;
        let ok = 0;
        for (const p of paths) {
            try {
                const cur = await KG.getAssignment(p);
                await KG.setAssignment(p, cur.filter(x => x !== gid));
                ok++;
            } catch (e) { /* weiter */ }
        }
        this._showNotification((window.t('knowledge.bulk_removed') || '{n} aus Gruppe entfernt').replace('{n}', ok), 'success');
        await this._refreshGroups();
        this._showGroupFiles(gid);
    }

    // ─── Datei löschen ──────────────────────────────────────────────

    async deleteFile(filePath, dirPath) {
        if (!confirm(window.t('knowledge.file_delete_confirm').replace('{name}', filePath.split('/').pop()))) return;

        try {
            const resp = await fetch('/api/knowledge/files', {
                method: 'DELETE',
                headers: {
                    'Content-Type': 'application/json',
                    'Authorization': 'Bearer ' + (window.JarvisSitzung.token())
                },
                body: JSON.stringify({ path: filePath })
            });
            if (!resp.ok) {
                const err = await resp.json();
                throw new Error(err.error || 'HTTP ' + resp.status);
            }
            this._showNotification(window.t('knowledge.file_deleted'), 'success');
            // Knoten-Inhalt neu laden (dirPath = Ordner, in dem die Datei lag)
            const id = this._pathId(dirPath);
            const bodyEl = document.getElementById(`${id}-body`);
            if (bodyEl && bodyEl.style.display !== 'none') await this._loadDir(dirPath, id, bodyEl);
            await this.fetchStats();
        } catch (e) {
            this._showNotification(window.t('common.error') + ': ' + e.message, 'error');
        }
    }

    // ─── Datei anzeigen ──────────────────────────────────────────────

    async viewFile(filePath, fileName) {
        // Vorherigen Modal entfernen
        document.getElementById('kb-file-view-modal')?.remove();

        const modal = document.createElement('div');
        modal.id = 'kb-file-view-modal';
        modal.style.cssText = 'position:fixed;inset:0;z-index:9999;display:flex;align-items:center;justify-content:center;background:rgba(0,0,0,0.6);backdrop-filter:blur(4px);';
        modal.innerHTML = `
            <div style="background:var(--bg-glass);border:1px solid var(--border);border-radius:12px;max-width:800px;width:90vw;max-height:80vh;display:flex;flex-direction:column;box-shadow:0 20px 60px rgba(0,0,0,0.5);">
                <div style="display:flex;align-items:center;justify-content:space-between;padding:14px 16px;border-bottom:1px solid var(--border);">
                    <span style="font-weight:600;font-size:0.9rem;color:var(--text-primary);">📄 ${this._escHtml(fileName)}</span>
                    <button id="kb-file-view-close" style="background:none;border:none;color:var(--text-secondary);font-size:1.2rem;cursor:pointer;padding:2px 6px;border-radius:4px;" title="${window.t('common.close') || 'Schließen'}">✕</button>
                </div>
                <div id="kb-file-view-body" style="padding:16px;overflow:auto;flex:1;font-family:monospace;font-size:0.8rem;line-height:1.5;color:var(--text-primary);white-space:pre-wrap;word-break:break-word;">
                    <div style="text-align:center;padding:20px;color:var(--text-muted);">${window.t('common.loading')}</div>
                </div>
                <div style="padding:10px 16px;border-top:1px solid var(--border);display:flex;justify-content:flex-end;">
                    <button id="kb-file-view-close2" style="padding:6px 16px;border-radius:6px;border:1px solid var(--border);background:var(--bg-glass);color:var(--text-primary);cursor:pointer;font-size:0.85rem;">${window.t('common.close') || 'Schließen'}</button>
                </div>
            </div>`;
        document.body.appendChild(modal);

        const close = () => modal.remove();
        modal.querySelector('#kb-file-view-close').onclick  = close;
        modal.querySelector('#kb-file-view-close2').onclick = close;
        document.addEventListener('keydown', function esc(e) {
            if (e.key === 'Escape') { close(); document.removeEventListener('keydown', esc); }
        });

        try {
            const resp = await fetch(`/api/knowledge/file_read?path=${encodeURIComponent(filePath)}`, {
                headers: { 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) }
            });
            const data = await resp.json();
            const body = modal.querySelector('#kb-file-view-body');
            if (data.ok) {
                body.textContent = data.content;
            } else if (data.binary) {
                // ⚠ KEIN FEHLER, SONDERN EIN ANDERES FORMAT. Hier stand bis
                // 2026-10-21 die Fehlerzeile des Servers – und weil
                // Wissensordner ueberwiegend PDFs und Office-Dateien
                // enthalten, war das der NORMALFALL: das Auge in der
                // Wissensgruppen-Tabelle fuehrte praktisch immer zu
                // "'utf-8' codec can't decode byte 0xb2 in position 10".
                // Die Datei kommt jetzt ueber /api/knowledge/file_raw, also
                // ueber den Endpunkt, der genau dafuer gebaut ist.
                this._zeigeNichtText(body, filePath, data.mime || '');
            } else {
                body.style.color = 'var(--error, #f87171)';
                body.textContent = data.error || window.t('knowledge.load_failed');
            }
        } catch (e) {
            const body = modal.querySelector('#kb-file-view-body');
            body.style.color = 'var(--error, #f87171)';
            body.textContent = window.t('common.error') + ': ' + e.message;
        }
    }

    /* Vorschau fuer alles, was kein UTF-8-Text ist.
       ⚠ ENTSCHIEDEN WIRD AM MIME-TYP AUS DER ANTWORT, nicht an einer
       Endungsliste im Frontend: eine Liste ist an dem Tag unvollstaendig, an
       dem eine neue Endung dazukommt, und die fehlende Zeile meldet sich
       nicht. Den Typ kennt der Server ohnehin – file_raw setzt ihn selbst. */
    _zeigeNichtText(body, filePath, mime) {
        const url = this._dlUrl('/api/knowledge/file_raw?path=' + encodeURIComponent(filePath)
            + '&disp=inline');
        body.style.color = '';
        body.style.whiteSpace = 'normal';
        if (mime.indexOf('image/') === 0) {
            body.innerHTML = '<img alt="" style="max-width:100%;max-height:60vh;'
                + 'display:block;border-radius:6px;">';
            body.querySelector('img').src = url;
            return;
        }
        if (mime === 'application/pdf') {
            body.innerHTML = '<iframe style="width:100%;height:60vh;border:0;'
                + 'border-radius:6px;background:#fff;"></iframe>';
            body.querySelector('iframe').src = url + '#toolbar=0';
            return;
        }
        // Weder Bild noch PDF: ein Download ist der einzige ehrliche Weg –
        // eine leere Flaeche waere von einem Fehler nicht zu unterscheiden.
        const hin = document.createElement('p');
        hin.style.cssText = 'margin:0 0 12px;color:var(--text-secondary);';
        hin.textContent = window.t('knowledge.view_binary').replace('{typ}', mime || '?');
        const a = document.createElement('a');
        a.className = 'kb-btn-action';
        a.href = url.replace('&disp=inline', '');
        a.setAttribute('download', '');
        a.textContent = window.t('knowledge.view_download');
        body.innerHTML = '';
        body.appendChild(hin);
        body.appendChild(a);
    }

    // ─── Ordner neu anlegen (data/rag/<name>, physisch + in der Liste) ────

    async createFolder() {
        const input = document.getElementById('kb-folder-input');
        if (!input) return;

        const name = input.value.trim();
        if (!name) return;

        // Gewaehlte Wissensgruppen: der neue Ordner wird dort direkt als
        // Speicherordner (/wissen-Upload-Ziel) eingetragen
        const groupsEl = document.getElementById('kb-folder-groups');
        const groups = window.KbGroups ? window.KbGroups.readChecked(groupsEl) : [];

        try {
            const resp = await fetch('/api/knowledge/folders', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'Authorization': 'Bearer ' + (window.JarvisSitzung.token())
                },
                body: JSON.stringify({ name, groups })
            });
            const result = await resp.json();
            if (!resp.ok) throw new Error(result.error || 'HTTP ' + resp.status);

            input.value = '';
            const msg = result.groups_assigned
                ? window.t('knowledge.folder_created_assigned').replace('{n}', result.groups_assigned)
                : window.t('knowledge.folder_created');
            this._showNotification(result.warning ? result.warning : msg,
                result.warning ? 'error' : 'success');
            await this.fetchStats();
            // Gruppen-Uebersicht + Checkboxen aktualisieren (Zuordnung sichtbar, Auswahl leeren)
            if (window.KbGroups) await this._refreshGroups();
        } catch (e) {
            this._showNotification(window.t('common.error') + ': ' + e.message, 'error');
        }
    }

    // ─── Ordner: Wissensgruppen zuordnen ─────────────────────────────
    // Geht fuer JEDEN Ordner – Wurzel, Unterordner, Freigabe. Umbenennen hat
    // seit 2026-10-21 einen eigenen Knopf (`renameFolder` / `renameSubfolder`);
    // stuende es hier zusaetzlich, gaebe es zwei Wege fuer dieselbe Handlung.

    async editFolder(folder) {
        const KG = window.KbGroups;
        if (KG) await KG.load();
        const T = (k, d) => (window.t && window.t(k)) || d;
        const esc = KG ? KG.esc : (s => String(s == null ? '' : s).replace(/[&<>"]/g, c =>
            ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])));

        // Aktuelle Zuordnung: Gruppen, die diesen Ordner als Speicherordner fuehren.
        // ⚠ VERGLICHEN WIRD OHNE FUEHRENDEN SCHRAEGSTRICH: eine Freigabe kommt
        // hier als '/mnt/rag/share_2' an, das Manifest speichert sie ueber
        // knowledge_groups._rel() als 'mnt/rag/share_2'. Mit dem rohen Vergleich
        // stand bei einer Freigabe nie ein Haken – und wer speicherte, nahm die
        // Verknuepfung damit still wieder heraus (gefunden 2026-10-21).
        const ohneSlash = p => String(p || '').replace(/^\/+/, '');
        const assigned = new Set();
        const groups = KG ? KG.all() : [];
        groups.forEach(g => {
            if ((g.folders || []).some(f => ohneSlash(f) === ohneSlash(folder))) assigned.add(g.id);
        });
        const istFreigabe = folder.startsWith('/');
        const groupRows = groups.length
            ? groups.map(g => `
                <label class="kb-grp-check" style="--grp:${esc(g.color)};">
                    <input type="checkbox" class="kbfld-grp" value="${esc(g.id)}"${assigned.has(g.id) ? ' checked' : ''}>
                    <span>${esc(g.name)}</span>
                </label>`).join('')
            : `<span class="kb-hint" style="margin:0;">${T('kbgroups.none', 'Keine Gruppen angelegt.')}</span>`;


        document.getElementById('kbfld-edit-modal')?.remove();
        const m = document.createElement('div');
        m.id = 'kbfld-edit-modal';
        m.className = 'modal';
        m.style.zIndex = '10001';
        m.innerHTML = `
            <div class="modal-content glass" style="max-width:560px;">
                <div class="modal-header">
                    <h2>${T('knowledge.share_groups_title', 'Wissensgruppen zuordnen')} – ${esc(this._anzeigePfad(folder))}</h2>
                    <button class="btn-icon" id="kbfld-close" aria-label="Schließen">
                        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg>
                    </button>
                </div>
                <div class="modal-body" style="overflow-y:auto;">
                    <label class="kb-form-label" style="display:block;margin:16px 0 4px;">${istFreigabe
                        ? T('knowledge.share_groups_label', 'Wissensgruppen dieser Freigabe')
                        : T('kbgroups.folders_label', 'Speicherordner (/wissen)')}</label>
                    <p class="kb-hint" style="margin:0 0 6px;">${istFreigabe
                        ? T('knowledge.share_groups_hint',
                            'Neue Dateien auf dieser Freigabe werden den gewählten Wissensgruppen automatisch zugeordnet. Dateien, die schon einmal zugeordnet oder ausgetragen wurden, bleiben, wie sie sind.')
                        : T('knowledge.folder_groups_hint',
                            'Wissensgruppen, denen dieser Ordner als Speicherziel angeboten wird. Neue Dateien darin werden ihnen automatisch zugeordnet. Abwählen entfernt die Zuordnung.')}</p>
                    <div class="kb-grp-checks">${groupRows}</div>
                    <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:18px;">
                        <button type="button" id="kbfld-cancel" class="kb-btn-action">${T('common.cancel', 'Abbrechen')}</button>
                        <button type="button" id="kbfld-save" class="kb-btn-action kb-btn-primary">${T('common.save', 'Speichern')}</button>
                    </div>
                </div>
            </div>`;
        document.body.appendChild(m);

        const close = () => m.remove();
        m.querySelector('#kbfld-close').onclick = close;
        m.querySelector('#kbfld-cancel').onclick = close;

        m.querySelector('#kbfld-save').onclick = async () => {
            const auth = {
                'Content-Type': 'application/json',
                'Authorization': 'Bearer ' + (window.JarvisSitzung.token())
            };
            try {
                // Gruppen-Zuordnung setzen (zuordnen UND entfernen)
                if (KG) {
                    const ids = [...m.querySelectorAll('.kbfld-grp:checked')].map(c => c.value);
                    const resp = await fetch('/api/knowledge/folders/groups', {
                        method: 'POST', headers: auth,
                        body: JSON.stringify({ path: folder, groups: ids })
                    });
                    const r = await resp.json();
                    if (!resp.ok) throw new Error(r.error || 'HTTP ' + resp.status);
                }
                this._showNotification(T('knowledge.folder_saved', 'Ordner gespeichert'), 'success');
                close();
                await this.fetchStats();
                if (KG) await this._refreshGroups();
            } catch (e) {
                this._showNotification(window.t('common.error') + ': ' + e.message, 'error');
            }
        };
        requestAnimationFrame(() => m.classList.add('open'));
    }

    async removeFolder(folder) {
        // In der Rueckfrage steht der Name, den der Benutzer in der Liste sieht –
        // der technische Pfad geht an den Server, nicht an den Menschen.
        const gezeigt = this._anzeigePfad(folder);
        if (!confirm(window.t('knowledge.folder_remove_confirm').replace('{folder}', gezeigt))) return;

        // Wurzelordner unter data/rag (genau eine Ebene tief): nachfragen, ob die
        // Dateien mit von der Platte sollen. Bei einer Netzwerk-Freigabe waere die
        // Frage falsch – dort liegen fremde Daten, geloescht wird nur der Eintrag.
        const RAG = 'data/rag/';
        let deleteFiles = false;
        if (folder.startsWith(RAG) && !folder.slice(RAG.length).includes('/')) {
            deleteFiles = confirm(window.t('knowledge.folder_delete_files_confirm').replace('{folder}', gezeigt));
        }

        try {
            const resp = await fetch('/api/knowledge/folders', {
                method: 'DELETE',
                headers: {
                    'Content-Type': 'application/json',
                    'Authorization': 'Bearer ' + (window.JarvisSitzung.token())
                },
                body: JSON.stringify({ path: folder, delete_files: deleteFiles })
            });
            if (!resp.ok) {
                const err = await resp.json();
                throw new Error(err.error || 'HTTP ' + resp.status);
            }
            this._showNotification(window.t('knowledge.folder_removed'), 'success');
            await this.fetchStats();
        } catch (e) {
            this._showNotification(window.t('common.error') + ': ' + e.message, 'error');
        }
    }

    // ─── Reindex ─────────────────────────────────────────────────────

    async reindex() {
        try {
            const resp = await fetch('/api/knowledge/reindex', {
                method: 'POST',
                headers: { 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) }
            });
            if (!resp.ok) throw new Error('HTTP ' + resp.status);
            const result = await resp.json();
            if (result.started === false) {
                this._showNotification(result.message || window.t('knowledge.already_running'), 'info');
                this._startProgressPolling();
            } else {
                this._showNotification(window.t('knowledge.indexing_started'), 'success');
                this._setIndexRunning(true);
                this._startProgressPolling();
            }
        } catch (e) {
            this._showNotification(window.t('common.error') + ': ' + e.message, 'error');
        }
    }

    async cancelReindex() {
        if (!confirm(window.t('knowledge.cancel_confirm'))) return;
        const btn = document.getElementById('btn-kb-reindex');
        if (btn) btn.disabled = true;   // Doppelklick waehrend des Abbruchs verhindern
        try {
            const resp = await fetch('/api/knowledge/reindex/cancel', {
                method: 'POST',
                headers: { 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) }
            });
            if (!resp.ok) throw new Error('HTTP ' + resp.status);
            const result = await resp.json();
            this._showNotification(
                result.cancelled ? window.t('knowledge.cancel_requested') : window.t('knowledge.cancel_not_running'),
                result.cancelled ? 'info' : 'info');
            if (btn) btn.textContent = window.t('knowledge.reindex_cancelling');
        } catch (e) {
            if (btn) btn.disabled = false;
            this._showNotification(window.t('common.error') + ': ' + e.message, 'error');
        }
    }

    /** Schaltet den Knopf zwischen "Index neu aufbauen" und "Abbrechen" um. */
    _setIndexRunning(running) {
        this._indexRunning = running;
        const btn = document.getElementById('btn-kb-reindex');
        if (!btn) return;
        btn.disabled = false;
        btn.classList.toggle('kb-btn-cancel', !!running);
        btn.textContent = running ? window.t('knowledge.reindex_cancel_btn')
                                  : window.t('knowledge.reindex_btn');
        btn.title = running ? window.t('knowledge.reindex_cancel_title') : '';
        // data-i18n wuerde beim Sprachwechsel den Abbrechen-Text ueberschreiben
        if (running) btn.removeAttribute('data-i18n');
        else btn.setAttribute('data-i18n', 'knowledge.reindex_btn');
    }

    /** Abbruch angefordert: Knopf gesperrt, bis der Lauf tatsaechlich endet. */
    _setIndexCancelling() {
        this._indexRunning = true;
        const btn = document.getElementById('btn-kb-reindex');
        if (!btn) return;
        btn.disabled = true;
        btn.removeAttribute('data-i18n');
        btn.textContent = window.t('knowledge.reindex_cancelling');
    }

    // ─── Fortschritts-Polling ─────────────────────────────────────────

    _startProgressPolling() {
        if (this._progressTimer) return; // bereits aktiv
        this._showProgressBar();
        this._progressTimer = setInterval(() => this._pollProgress(), 800);
    }

    _stopProgressPolling() {
        if (this._progressTimer) {
            clearInterval(this._progressTimer);
            this._progressTimer = null;
        }
    }

    async _pollProgress() {
        try {
            const resp = await fetch('/api/knowledge/index_progress', {
                headers: { 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) }
            });
            if (!resp.ok) return;
            const p = await resp.json();
            this._updateProgressBar(p);
            if (p.running && p.phase === 'Wird abgebrochen…') this._setIndexCancelling();
            else this._setIndexRunning(!!p.running);

            // "Aktiv:"-Label direkt aktualisieren (kein fetchStats → kein Flackern)
            if (p.running) this._updateActiveLabel(p.phase || '');

            if (!p.running) {
                this._stopProgressPolling();
                this._setIndexRunning(false);
                // Bei "Fehler" bleibt der Balken stehen – sonst verschwindet die
                // einzige Stelle, an der die Fehlermeldung steht.
                if (p.phase === 'Fertig' || p.phase === 'Abgebrochen') {
                    setTimeout(() => this._hideProgressBar(), 4000);
                }
                await this.fetchStats();
            }
        } catch (_) {}
    }

    _showProgressBar() {
        const bar = document.getElementById('kb-index-progress-wrap');
        if (bar) bar.style.display = 'flex';
    }

    /** Klappt "Statistiken" auf, damit der Fortschritt ueberhaupt sichtbar ist.
     *  Bewusst OHNE localStorage – der gemerkte Zustand des Benutzers bleibt. */
    _ensureStatsSectionOpen() {
        const body = document.getElementById('kb-sect-stats-body');
        if (!body || body.style.display !== 'none') return;
        body.style.display = '';
        const tog = document.getElementById('kb-sect-stats-tog');
        const hdr = document.getElementById('kb-sect-stats-hdr');
        if (tog) tog.textContent = '▼';
        if (hdr) hdr.classList.remove('is-collapsed');
    }

    /** Kurzanzeige im Abschnitts-Kopf – sichtbar auch bei zugeklapptem Abschnitt. */
    _setStatsBadge(text) {
        const hdr = document.getElementById('kb-sect-stats-hdr');
        if (!hdr) return;
        let badge = hdr.querySelector('.kb-sect-badge');
        if (!text) { if (badge) badge.remove(); return; }
        if (!badge) {
            badge = document.createElement('span');
            badge.className = 'kb-sect-badge';
            const h3 = hdr.querySelector('h3');
            if (h3) h3.insertAdjacentElement('afterend', badge);
            else hdr.prepend(badge);
        }
        badge.textContent = text;
    }

    _hideProgressBar() {
        const bar = document.getElementById('kb-index-progress-wrap');
        if (bar) bar.style.display = 'none';
    }

    _updateProgressBar(p) {
        const label   = document.getElementById('kb-progress-label');
        const pct     = document.getElementById('kb-progress-pct');
        const bar     = document.getElementById('kb-progress-bar');
        const phase   = document.getElementById('kb-progress-phase');
        const count   = document.getElementById('kb-progress-count');
        const started = document.getElementById('kb-progress-started');
        if (!bar) return;

        // Start-Zeitpunkt + Laufdauer (Serverzeit als Unix-Zeitstempel)
        if (started) {
            if (p.started_at) {
                const end = p.finished_at || (Date.now() / 1000);
                started.textContent = `${window.t('knowledge.index_started')}: ${this._fmtDateTime(p.started_at)}`
                                    + ` · ${window.t('knowledge.index_duration')}: ${this._fmtDuration(end - p.started_at)}`;
            } else {
                started.textContent = '';
            }
        }

        // Gesamt-Fortschritt: TF-IDF + Vektor zusammen. vector_base = bereits vor
        // diesem Anlauf indizierte Dateien (Wiederaufnahme nach Absturz) – sonst
        // sähe eine Fortsetzung ab 604/893 wie ein Neustart bei 0 aus.
        const base   = p.vector_base || 0;
        const tTotal = p.total || 0;
        const tDone  = p.done  || 0;
        const vTotal = p.vector_total || 0;
        const vDone  = p.vector_done  || 0;
        const grand  = tTotal + vTotal + base;
        const done   = tDone  + vDone  + base;
        // Defensiv auf 0–100% klemmen: bei (eigentlich verhinderten) inkonsistenten
        // Zaehlerstaenden niemals >100% / >grand anzeigen.
        const pctRaw = grand > 0 ? Math.round((done / grand) * 100) : (p.phase === 'Fertig' ? 100 : 0);
        const pctVal = Math.min(100, Math.max(0, pctRaw));
        const doneClamped = Math.min(done, grand);

        bar.style.width = pctVal + '%';
        if (pct)   pct.textContent   = pctVal + '%';
        this._setStatsBadge(p.running ? `⏳ ${pctVal}%` : '');
        // Phase-Zeile: bei laufender Indizierung die aktuelle Datei zeigen.
        if (phase) phase.textContent = p.current_file ? ('▸ ' + p.current_file) : (p.phase || '');
        if (p.error && count) count.textContent = '⚠ ' + p.error.slice(0, 60);
        else if (count) count.textContent = grand > 0 ? `${doneClamped} / ${grand}` : '';

        if (label) {
            if (p.phase === 'Fertig')           label.textContent = window.t('knowledge.indexing_done');
            else if (p.phase === 'Abgebrochen') label.textContent = window.t('knowledge.indexing_cancelled');
            else if (p.phase === 'Fehler')      label.textContent = window.t('knowledge.indexing_error_label');
            else if (p.phase === 'Wird abgebrochen…') label.textContent = window.t('knowledge.reindex_cancelling');
            else if (p.running && p.resumed > 0) label.textContent = window.t('knowledge.indexing_resuming')
                                                     .replace('{n}', p.resumed);
            else if (p.running && p.attempt > 1) label.textContent = window.t('knowledge.indexing_retry')
                                                     .replace('{n}', p.attempt).replace('{m}', p.max_attempts);
            else if (p.running)                 label.textContent = window.t('knowledge.indexing_running');
            else                                label.textContent = window.t('knowledge.indexing_ready');
        }

        // "Indiziert"-Kachel live mitzaehlen. Die Kachel "Dateien" bleibt
        // unangetastet – sie zeigt den Bestand in den Ordnern, nicht den
        // Fortschritt (frueher stand dort waehrend eines Laufs die Anzahl der
        // noch zu verarbeitenden Dateien, z.B. "10" bei 700 Dokumenten).
        if (p.running) {
            const statEls = document.querySelectorAll('#kb-stats-container .kb-stat-value');
            const liveDone = (p.vector_base || 0) + (p.vector_done || p.done || 0);
            if (statEls.length >= 2) statEls[1].textContent = liveDone;
            // Chunks live mitfuehren: waehrend eines Neuaufbaus faellt die Zahl
            // erst auf 0 und waechst wieder. Ohne Live-Wert zeigt ein Browser den
            // Stand VOR dem Lauf, ein anderer den aktuellen – zwei Rechner,
            // zwei Zahlen zum selben Zeitpunkt.
            if (statEls.length >= 3 && typeof p.chunks === 'number') {
                statEls[2].textContent = p.chunks;
            }
        }
    }

    /** Zeile zum Zustand der Index-Automatik (Vorgabe 2026-09-21).
     *
     * ⚠ SIE IST DER EINZIGE BELEG, dass die Automatik laeuft. Der Takt ist im
     * Regelfall still (er meldet nur, was er wirklich getan hat) - ohne diese
     * Zeile waere "sie ist tot" von "es hat sich nichts geaendert" nicht zu
     * unterscheiden, und genau daran ist im Projekt schon mehrfach eine
     * Automatik unbemerkt ausgefallen.
     *
     * Fehlt das Feld (aelteres Backend, halber Deploy), wird NICHTS behauptet -
     * eine Anzeige darf keinen Zustand nennen, den sie nicht kennt.
     */
    _autoIndexLine(a) {
        if (!a || typeof a !== 'object') return '';
        const parts = [];
        let warnung = false;

        if (!a.auftrag_da) {
            // Einbahnstrasse vermeiden: der Auftrag wird nur EINMALIG gesaet,
            // ein geloeschter kommt nicht von selbst zurueck - also gehoert
            // der Weg zurueck genau hierhin, wo der Zustand steht.
            parts.push(window.t('knowledge.autoindex_missing'));
            warnung = true;
        } else if (a.notaus) {
            parts.push(window.t('knowledge.autoindex_notaus'));
            warnung = true;
        } else if (!a.auftrag_an) {
            parts.push(window.t('knowledge.autoindex_disabled'));
            warnung = true;
        } else {
            parts.push(window.t('knowledge.autoindex_on')
                .replace('{cron}', this._escHtml(a.cron || '')));
            if (a.letzte_aenderung) {
                parts.push(`${window.t('knowledge.autoindex_last')}: `
                         + `${this._fmtDateTime(a.letzte_aenderung)}`
                         + (a.letzter_grund ? ` (${this._escHtml(a.letzter_grund)})` : ''));
            } else if (a.letzte_pruefung) {
                parts.push(`${window.t('knowledge.autoindex_checked')}: `
                         + this._fmtDateTime(a.letzte_pruefung));
            }
        }
        // Ein Fehlschlag wird GENANNT, nicht verschluckt.
        const fehler = a.letzter_fehler ? String(a.letzter_fehler) : '';
        if (fehler) { parts.push('⚠ ' + this._escHtml(fehler.slice(0, 80))); warnung = true; }

        const color = warnung ? 'var(--warning)' : 'var(--text-secondary)';
        const knopf = !a.auftrag_da
            ? ` <button id="kb-autoindex-restore" class="kb-btn-icon" style="font-size:.72rem;">`
              + `${this._escHtml(window.t('knowledge.autoindex_restore'))}</button>` : '';
        return `<div class="kb-autoindex" style="font-size:0.75rem;color:${color};`
             + `margin:2px 0 6px;">${parts.join(' · ')}${knopf}</div>`;
    }

    /** Den Cron-Auftrag "Wissensabgleich" neu anlegen (Rueckweg).
     *
     * ⚠ Delegiert gebunden, NICHT je Knopf: die Statistik-Kachel wird bei jeder
     * Aktualisierung neu gezeichnet, ein direkt gebundener Handler waere danach
     * weg - und der Knopf saehe funktionsfaehig aus, ohne zu wirken.
     */
    async restoreAutoIndex() {
        try {
            const r = await fetch('/api/knowledge/autoindex/restore', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json',
                           'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) },
            });
            const d = await r.json().catch(() => ({}));
            if (!r.ok || !d.ok) throw new Error(d.error || `HTTP ${r.status}`);
            this._showNotification(window.t('knowledge.autoindex_restored'), 'success');
            this.fetchStats();
        } catch (e) {
            this._showNotification(String(e.message || e), 'error');
        }
    }

    /** Zeile "Letzter Indexlauf: <Datum/Uhrzeit> · Dauer · Ergebnis" (leer wenn nie gelaufen). */
    _lastRunLine(run) {
        if (!run || !run.started_at) return '';
        const parts = [`${window.t('knowledge.last_index_run')}: ${this._fmtDateTime(run.started_at)}`];
        if (run.finished_at) {
            parts.push(`${window.t('knowledge.index_duration')}: ${this._fmtDuration(run.finished_at - run.started_at)}`);
        }
        if (run.status === 'cancelled')        parts.push(window.t('knowledge.index_status_cancelled'));
        else if (run.status === 'error')       parts.push(window.t('knowledge.index_status_error'));
        else if (run.status === 'interrupted') {
            // Prozess mittendrin gestorben (Absturz/Neustart/OOM) – hier gehoert
            // die vom Nutzer vermisste Diagnose hin: wie weit, welche Datei, warum.
            let txt = window.t('knowledge.index_status_interrupted');
            if (run.total)        txt += ` (${run.indexed_files || 0}/${run.total || '?'})`;
            else if (run.indexed_files) txt += ` (${run.indexed_files} ${window.t('knowledge.stat.files')})`;
            parts.push(txt);
            if (run.current_file) parts.push(`${window.t('knowledge.index_last_file')}: ${run.current_file}`);
            parts.push(window.t('knowledge.index_interrupt_hint'));
            if (run.resumed) parts.push(window.t('knowledge.index_resumed_n').replace('{n}', run.resumed));
        }
        else if (run.status === 'running')     parts.push(window.t('knowledge.index_status_running'));
        else parts.push(`${run.indexed_files || 0} ${window.t('knowledge.stat.files')}, ${run.total_chunks || 0} Chunks`);
        if (run.error && run.status === 'error') parts.push('⚠ ' + String(run.error).slice(0, 80));
        // Fehlgeschlagene Dateien sichtbar machen: der Reindex faengt Fehler PRO
        // DATEI ab, ein Lauf mit 200 unlesbaren Dateien sah bisher aus wie ein
        // sauberer Erfolg ("ok, 693 Dateien") – die fehlenden fielen niemandem auf.
        const failed = run.failed_files || 0;
        if (failed) parts.push('⚠ ' + window.t('knowledge.index_failed_n').replace('{n}', failed));
        const color = (run.status === 'ok' && !failed) ? 'var(--text-secondary)' : 'var(--warning)';
        let html = `<div class="kb-last-run" style="font-size:0.75rem;color:${color};margin:6px 0 2px;">${parts.join(' · ')}</div>`;
        // WELCHE Dateien – direkt darunter, aufklappbar.
        // Vorher stand hier nur "siehe Journal". Das war doppelt unbrauchbar:
        // an das Journal kommt man ueber die Weboberflaeche gar nicht heran,
        // UND die Namen standen dort nicht einmal drin (der haeufigste Zweig
        // protokollierte mit _log.info, und ohne Logging-Konfiguration verwirft
        // Python alles unterhalb von WARNING). Ein Verweis auf eine Quelle, die
        // der Leser nicht erreicht und die die Information nicht enthaelt, ist
        // schlimmer als gar keiner – er kostet die Zeit der Suche.
        const liste = Array.isArray(run.failed_list) ? run.failed_list : [];
        if (failed && liste.length) {
            const zeilen = liste.map((f) => {
                const name = this._esc(f.file || '?');
                const grund = this._esc(f.reason || '');
                return `<li style="margin:2px 0;"><code style="font-size:.72rem;">${name}</code>`
                     + (grund ? `<br><span style="opacity:.8;">${grund}</span>` : '') + '</li>';
            }).join('');
            const mehr = failed > liste.length
                ? `<li style="opacity:.7;">${window.t('knowledge.index_failed_more').replace('{n}', failed - liste.length)}</li>`
                : '';
            html += `<details class="kb-failed" style="margin:0 0 8px;font-size:.75rem;">`
                  + `<summary style="cursor:pointer;color:var(--warning);">`
                  + `${window.t('knowledge.index_failed_show')}</summary>`
                  + `<ul style="margin:6px 0 0 1.1rem;padding:0;line-height:1.35;">${zeilen}${mehr}</ul>`
                  + `</details>`;
        }
        return html;
    }

    /** Minimales Escaping – Dateinamen kommen aus dem Dateisystem, nicht aus Code. */
    _esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"]/g, (c) => (
            { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
    }

    /** Unix-Zeitstempel → lokale Datums-/Uhrzeit-Anzeige. */
    _fmtDateTime(ts) {
        try {
            return new Date(ts * 1000).toLocaleString(({ en: 'en-GB', fr: 'fr-FR', nl: 'nl-NL' }[window._lang] || 'de-DE'),
                { day: '2-digit', month: '2-digit', year: 'numeric',
                  hour: '2-digit', minute: '2-digit', second: '2-digit' });
        } catch (_) { return ''; }
    }

    /** Sekunden → "1:23" bzw. "1:02:03". */
    _fmtDuration(sec) {
        sec = Math.max(0, Math.round(sec));
        const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
        const pad = (n) => String(n).padStart(2, '0');
        return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
    }

    _updateActiveLabel(phase) {
        const el = document.getElementById('kb-active-label');
        if (!el) return;
        const GREEN = 'var(--success)', YELLOW = 'var(--warning)', GREY = 'var(--text-secondary)';
        const isVector = phase.toLowerCase().includes('vektor');
        const label = isVector ? window.t('knowledge.vektor_db') : window.t('knowledge.file_content');
        el.innerHTML = `<span style="color:${YELLOW};font-weight:600;">${label}</span>`
                     + ` <span style="color:${GREY}">(${window.t('knowledge.indexing_progress')})</span>`;
    }

    // ─── WebDAV ───────────────────────────────────────────────────────

    async initWebDAV() {
        const toggle = document.getElementById('kb-webdav-toggle');
        const details = document.getElementById('kb-webdav-details');
        if (!toggle) return;

        toggle.addEventListener('change', () => this.toggleWebDAV(toggle.checked));

        try {
            const resp = await fetch('/api/knowledge/webdav/status', {
                headers: { 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) }
            });
            const data = await resp.json();
            toggle.checked = data.enabled;
            if (details) details.style.display = data.enabled ? '' : 'none';
            if (data.enabled) {
                const urlEl = document.getElementById('kb-webdav-url');
                const userEl = document.getElementById('kb-webdav-user');
                const sharesEl = document.getElementById('kb-webdav-shares');
                if (urlEl) {
                    const urls = data.urls && data.urls.length ? data.urls : (data.url ? [data.url] : []);
                    urlEl.innerHTML = urls.map(u => `<a href="${u}" target="_blank" style="color:inherit">${u}</a>`).join('<br>');
                }
                if (userEl) userEl.textContent = data.username || 'jarvis';
                // BSI M5: das Kennwort kommt nicht mehr mit dem Status – Sterne,
                // und das Auge holt es nach erneuter Anmeldung.
                const passEl = document.getElementById('kb-webdav-pass');
                const augeEl = document.getElementById('kb-webdav-pass-eye');
                // Ohne gesetztes Kennwort KEINE Sterne: sie behaupteten eines
                // (Code-Review 2026-10-07) – und das Auge haette nichts zu zeigen.
                const gesetzt = data.password_gesetzt !== false;
                if (passEl) {
                    passEl.textContent = gesetzt ? '••••••••' : window.t('knowledge.webdav_no_pass');
                    passEl.dataset.offen = '';
                }
                if (augeEl) augeEl.style.display = gesetzt ? '' : 'none';
                this._webdavAugeVerdrahten();
                if (sharesEl) sharesEl.textContent = window.t('knowledge.webdav_local_folder') + (data.shares || []).join(', ');
            }
        } catch (e) {}
    }

    _webdavAugeVerdrahten() {
        const knopf = document.getElementById('kb-webdav-pass-eye');
        const passEl = document.getElementById('kb-webdav-pass');
        if (!knopf || !passEl || knopf.dataset.verdrahtet) return;
        knopf.dataset.verdrahtet = '1';
        const symbol = (offen) => {
            knopf.innerHTML = window.JarvisIcons ? (offen ? JarvisIcons.eyeOff() : JarvisIcons.eye()) : '';
            const titel = offen ? window.t('common.pw_hide') : window.t('common.pw_show_stored');
            knopf.title = titel;
            knopf.setAttribute('aria-label', titel);
        };
        symbol(false);
        knopf.addEventListener('click', async () => {
            if (passEl.dataset.offen) {
                passEl.textContent = '••••••••';
                passEl.dataset.offen = '';
                symbol(false);
                return;
            }
            if (!window.JarvisPwEye || !window.JarvisPwEye.abruf) return;
            const e = await window.JarvisPwEye.abruf('/api/secret/reveal', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ bereich: 'webdav', kennung: '' })
            });
            if (e.ok && e.d && typeof e.d.wert === 'string' && e.d.wert) {
                passEl.textContent = e.d.wert;
                passEl.dataset.offen = '1';
                symbol(true);
            } else if (e.d && (e.d.error || e.d.detail) && !e.d.reauth) {
                this._showNotification(String(e.d.error || e.d.detail), 'error');
            }
        });
    }

    async saveWebdavCredentials() {
        const user = document.getElementById('kb-webdav-new-user')?.value.trim();
        const pass = document.getElementById('kb-webdav-new-pass')?.value;
        if (!user && !pass) { this._showNotification(window.t('knowledge.webdav_fill_error'), 'error'); return; }
        try {
            const body = { enabled: true };
            if (user) body.username = user;
            if (pass) body.password = pass;
            const r = await fetch('/api/knowledge/webdav/config', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) },
                body: JSON.stringify(body)
            });
            // Abgelehnt: KEIN Neustart und kein "Gespeichert"
            if (!r.ok) {
                const d = await r.json().catch(() => ({}));
                this._showNotification(d.code === 'kennwort_fehlt'
                    ? window.t('knowledge.webdav_need_pass')
                    : window.t('knowledge.webdav_error').replace('{msg}', d.error || ('HTTP ' + r.status)), 'error');
                return;
            }
            // Jarvis-Server neu starten damit WebDAV neue Credentials übernimmt
            await fetch('/api/system/restart', {
                method: 'POST',
                headers: { 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) }
            });
            this._showNotification(window.t('knowledge.webdav_saved'), 'success');
            document.getElementById('kb-webdav-new-user').value = '';
            document.getElementById('kb-webdav-new-pass').value = '';
        } catch (e) {
            this._showNotification(window.t('common.error') + ': ' + e.message, 'error');
        }
    }

    async toggleWebDAV(enabled) {
        const details = document.getElementById('kb-webdav-details');
        try {
            const r = await fetch('/api/knowledge/webdav/config', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'Authorization': 'Bearer ' + (window.JarvisSitzung.token())
                },
                body: JSON.stringify({ enabled })
            });
            if (!r.ok) {
                const d = await r.json().catch(() => ({}));
                // Schalter zurueck: der Server hat NICHT eingeschaltet. Die
                // Details bleiben offen, damit das Kennwort gesetzt werden kann.
                const sw = document.getElementById('kb-webdav-toggle');
                if (sw) sw.checked = !enabled;
                if (details && d.code === 'kennwort_fehlt') details.style.display = '';
                this._showNotification(d.code === 'kennwort_fehlt'
                    ? window.t('knowledge.webdav_need_pass')
                    : window.t('knowledge.webdav_error').replace('{msg}', d.error || ('HTTP ' + r.status)), 'error');
                return;
            }
            if (details) details.style.display = enabled ? '' : 'none';
            this._showNotification(
                enabled ? window.t('knowledge.webdav_enabled_msg') : window.t('knowledge.webdav_disabled_msg'),
                'success'
            );
            if (enabled) await this.initWebDAV();
        } catch (e) {
            this._showNotification(window.t('knowledge.webdav_error').replace('{msg}', e.message), 'error');
        }
    }

    // ─── Netzwerk-Freigaben ──────────────────────────────────────────

    async initMounts() {
        const addBtn = document.getElementById('btn-kb-add-mount');
        if (addBtn) {
            addBtn.addEventListener('click', () => {
                const form = document.getElementById('kb-mount-form');
                if (form) form.style.display = form.style.display === 'none' ? '' : 'none';
            });
        }
        // Der Platzhalter zeigt das Beispiel des GEWAEHLTEN Typs. Ein fester
        // Text ("//server/freigabe oder server:/pfad") laesst den Benutzer
        // raten, welche Haelfte fuer ihn gilt – und genau daraus entstehen die
        // Eingaben, die der Server ablehnen muss.
        const typEl = document.getElementById('kb-mount-type');
        if (typEl) {
            const setzePlatzhalter = () => {
                const q = document.getElementById('kb-mount-source');
                const b = JarvisKnowledgeManager.MOUNT_BEISPIEL[typEl.value];
                // tabfill: nein – Formbeispiel des Quellpfads (//server/freigabe), kein Wert
                if (q && b) q.placeholder = b;
            };
            typEl.addEventListener('change', setzePlatzhalter);
            setzePlatzhalter();
        }
        await this.fetchMounts();
    }

    async fetchMounts() {
        const list = document.getElementById('kb-mount-list');
        if (!list) return;
        try {
            const resp = await fetch('/api/knowledge/mounts', {
                headers: { 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) }
            });
            const mounts = await resp.json();
            this._renderMounts(mounts);
        } catch (e) {
            list.innerHTML = '';
        }
    }

    _renderMounts(mounts) {
        const list = document.getElementById('kb-mount-list');
        if (!list) return;
        if (!mounts || mounts.length === 0) {
            list.innerHTML = `<div class="kb-hint" style="margin:0;">${window.t('knowledge.no_shares')}</div>`;
            return;
        }
        list.innerHTML = mounts.map((m, i) => `
            <div class="kb-mount-item-wrap">
                <div class="kb-mount-item">
                    <span class="kb-mount-status ${m.unknown ? 'unknown' : (m.active ? 'active' : 'inactive')}" title="${
                        m.unknown ? window.t('knowledge.share_unknown_title')
                                  : (m.active ? window.t('knowledge.share_connected_title')
                                              : window.t('knowledge.share_disconnected_title'))}"></span>
                    <span class="kb-mount-type">${m.type}</span>
                    <span class="kb-mount-source" title="${this._escHtml(m.source||'')}">${this._escHtml(m.source||'')}</span>
                    <button class="btn-icon btn-small" title="${m.active ? window.t('knowledge.share_disconnect_title') : window.t('knowledge.share_connect_title')}"
                        data-kb-aktion="toggleMount" data-kb-idx="${i}" data-kb-aktiv="${!m.active}">
                        ${m.active ? '⏏' : '▶'}
                    </button>
                    <button class="btn-icon btn-small" title="${window.t('knowledge.share_diag_title')}"
                        data-kb-aktion="diagnoseMount" data-kb-idx="${i}">${JarvisIcons.lupe()}</button>
                    <button class="btn-icon btn-small" title="${window.t('knowledge.share_groups_title')}"
                        data-kb-aktion="editFolder" data-kb-pfad="${this._escHtml(m.mountpoint || '')}">${JarvisIcons.tag()}</button>
                    <button class="btn-icon btn-small" title="${window.t('knowledge.share_edit_title')}"
                        data-kb-aktion="showEditMount" data-kb-idx="${i}">${JarvisIcons.pencil()}</button>
                    <button class="btn-icon btn-small" title="${window.t('knowledge.share_remove_title')}"
                        data-kb-aktion="removeMount" data-kb-idx="${i}">${JarvisIcons.trash()}</button>
                </div>
                <div class="kb-mount-diag" id="kb-mount-diag-${i}" hidden></div>
                <div class="kb-mount-edit-form" id="kb-mount-edit-${i}" style="display:none;">
                    <select class="kb-input kb-mount-edit-type" data-kb-wechsel="mountBeispielNachziehen">
                        <option value="smb" ${m.type==='smb'?'selected':''}>SMB/CIFS (Windows-Freigabe)</option>
                        <option value="nfs" ${m.type==='nfs'?'selected':''}>NFS</option>
                        <option value="webdav" ${m.type==='webdav'?'selected':''}>WebDAV</option>
                    </select>
                    <input data-tabfill type="text" class="kb-input kb-mount-edit-source" value="${this._escHtml(m.source||'')}" placeholder="${JarvisKnowledgeManager.MOUNT_BEISPIEL[m.type] || JarvisKnowledgeManager.MOUNT_BEISPIEL.smb}" />
                    <input data-tabfill-nein="Beschreibung dessen, was hineingehoert – kein Wert" type="text" class="kb-input kb-mount-edit-user" value="${this._escHtml(m.username||'')}" placeholder="${window.t('knowledge.share_user_ph')}" />
                    <input type="password" class="kb-input kb-mount-edit-pass" data-pw-gesetzt="${m.has_password ? '1' : '0'}" data-pw-quelle="mount" data-pw-kennung="${i}" placeholder="${m.has_password ? window.t('knowledge.share_pass_unchanged_ph') : window.t('knowledge.share_pass_ph')}" />
                    <div class="kb-mount-actions">
                        <button class="kb-btn-action" data-kb-aktion="saveEditMount" data-kb-idx="${i}">${window.t('knowledge.share_save_btn')}</button>
                        <button class="kb-btn-secondary" data-kb-aktion="ausblenden" data-kb-ziel="kb-mount-edit-${i}">${window.t('common.cancel')}</button>
                    </div>
                </div>
            </div>
        `).join('');
    }

    showEditMount(idx) {
        const form = document.getElementById(`kb-mount-edit-${idx}`);
        if (!form) return;
        form.style.display = form.style.display === 'none' ? '' : 'none';
    }

    async saveEditMount(idx) {
        const form = document.getElementById(`kb-mount-edit-${idx}`);
        if (!form) return;
        const type    = form.querySelector('.kb-mount-edit-type').value;
        const source  = form.querySelector('.kb-mount-edit-source').value.trim();
        const username = form.querySelector('.kb-mount-edit-user').value.trim();
        const passEl  = form.querySelector('.kb-mount-edit-pass');
        const password = passEl.value; // leer = wird im Backend nicht geändert wenn wir das so implementieren
        if (!source) { this._showNotification(window.t('knowledge.share_source_empty'), 'error'); return; }
        try {
            const resp = await fetch(`/api/knowledge/mounts/${idx}`, {
                method: 'PUT',
                headers: {
                    'Content-Type': 'application/json',
                    'Authorization': 'Bearer ' + (window.JarvisSitzung.token())
                },
                body: JSON.stringify({ type, source, username, password })
            });
            if (!resp.ok) {
                const err = await resp.json();
                throw new Error(err.error || 'Fehler');
            }
            this._showNotification(window.t('knowledge.share_updated'), 'success', 'kb-mount-list');
            await this.fetchMounts();
        } catch (e) {
            this._showNotification(window.t('common.error') + ': ' + e.message,
                                   'error', 'kb-mount-list');
        }
    }

    async saveMount() {
        const type = document.getElementById('kb-mount-type')?.value;
        const source = document.getElementById('kb-mount-source')?.value?.trim();
        const username = document.getElementById('kb-mount-user')?.value?.trim();
        const password = document.getElementById('kb-mount-pass')?.value;

        if (!source) {
            this._showNotification(window.t('knowledge.share_source_required'), 'error');
            return;
        }

        try {
            const resp = await fetch('/api/knowledge/mounts', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'Authorization': 'Bearer ' + (window.JarvisSitzung.token())
                },
                body: JSON.stringify({ type, source, username, password })
            });
            if (!resp.ok) throw new Error(await this._fehlertext(resp));
            document.getElementById('kb-mount-form').style.display = 'none';
            document.getElementById('kb-mount-source').value = '';
            document.getElementById('kb-mount-user').value = '';
            document.getElementById('kb-mount-pass').value = '';
            this._showNotification(window.t('knowledge.share_added'), 'success', 'kb-mount-list');
            await this.fetchMounts();
            await this.fetchStats();
        } catch (e) {
            this._showNotification(window.t('common.error') + ': ' + e.message,
                                   'error', 'kb-mount-list');
        }
    }

    /** Platzhalter des Quellfelds an den gewaehlten Typ anpassen. */
    mountBeispielNachziehen(selectEl) {
        const form = selectEl && selectEl.closest('.kb-mount-edit-form');
        const q = form && form.querySelector('.kb-mount-edit-source');
        const b = JarvisKnowledgeManager.MOUNT_BEISPIEL[selectEl.value];
        // tabfill: nein – Formbeispiel des Quellpfads (//server/freigabe), kein Wert
        if (q && b) q.placeholder = b;
    }

    async toggleMount(idx, mount) {
        // Verbinden kann Sekunden dauern (SMB-Handshake, totes Ziel bis zum
        // Timeout). Ohne Rueckmeldung sieht der Klick wie ein Nichts aus –
        // deshalb sagt die Zeile SOFORT, dass gearbeitet wird.
        this._showNotification(
            window.t(mount ? 'knowledge.share_mounting' : 'knowledge.share_unmounting'),
            'info', 'kb-mount-list');
        try {
            const action = mount ? 'mount' : 'unmount';
            const resp = await fetch(`/api/knowledge/mounts/${idx}/${action}`, {
                method: 'POST',
                headers: { 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) }
            });
            if (!resp.ok) throw new Error(await this._fehlertext(resp));
            let text = mount ? window.t('knowledge.share_mounted') : window.t('knowledge.share_unmounted');
            if (!mount) {
                // Das Trennen nimmt die Dateien aus der Wissenssuche. Ohne diese
                // Zahl sucht der Administrator spaeter den Grund dafuer, dass
                // Treffer fehlen - die Handlung und ihre Folge gehoeren zusammen.
                let bereinigt = null;
                try { bereinigt = (await resp.json()).index_bereinigt; } catch (_e) { /* aeltere Fassung */ }
                const chunks = bereinigt && bereinigt.vector_chunks;
                if (chunks) text += ' – ' + window.t('knowledge.share_index_purged').replace('{n}', chunks);
            }
            this._showNotification(text, 'success', 'kb-mount-list');
            await this.fetchMounts();
            await this.fetchStats();
        } catch (e) {
            this._showNotification(window.t('common.error') + ': ' + e.message,
                                   'error', 'kb-mount-list');
        }
    }

    /**
     * Freigabe untersuchen – MESSEN statt raten.
     *
     * ⚠ DER ANLASS (gemeldet 2026-09-05): "Fehlermeldung bei SMB/CIFS nicht
     * ausreichend". Der Benutzer las "Der Server ist nicht erreichbar
     * (ausgeschaltet, falscher Name, kein Netzweg)", waehrend derselbe Server
     * auf Ping in 7,9 ms und auf Port 445 in 10 ms antwortete – er wies
     * lediglich den SMB-Aufbau ab. Eine Meldung kann WAHR und trotzdem
     * nutzlos sein; hier war sie nicht einmal wahr.
     *
     * Der Bericht steht AM ORT DER FREIGABE und BLEIBT stehen – man muss ihn
     * lesen und oft kopieren koennen. Ein zweiter Klick schliesst ihn.
     */
    async diagnoseMount(idx) {
        const box = document.getElementById(`kb-mount-diag-${idx}`);
        if (!box) return;
        if (!box.hidden && box.dataset.fertig === '1') {   // zweiter Klick = zu
            box.hidden = true; box.innerHTML = ''; box.dataset.fertig = '';
            return;
        }
        box.hidden = false; box.dataset.fertig = '';
        box.textContent = window.t('knowledge.share_diag_running');
        try {
            const resp = await fetch(`/api/knowledge/mounts/${idx}/diagnose`, {
                method: 'POST',
                headers: { 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) }
            });
            if (!resp.ok) throw new Error(await this._fehlertext(resp));
            const d = await resp.json();
            box.innerHTML = this._diagBericht(d);
            box.dataset.fertig = '1';
        } catch (e) {
            box.textContent = window.t('common.error') + ': ' + e.message;
            box.dataset.fertig = '1';
        }
    }

    /** Bericht aufbauen. Fremdtext ausschliesslich maskiert – die Schritte
     *  enthalten Servernamen und rohe Systemmeldungen. */
    _diagBericht(d) {
        const e = (t) => this._escHtml(String(t == null ? '' : t));
        const urteil = (d.urteil || []).map(u =>
            `<p class="kb-diag-urteil">${e(u)}</p>`).join('');
        const zeilen = (d.schritte || []).map(s =>
            `<tr class="${s.ok ? 'ok' : 'bad'}">`
            + `<td class="kb-diag-mark">${s.ok ? '✓' : '✕'}</td>`
            + `<td class="kb-diag-name">${e(s.schritt)}</td>`
            + `<td class="kb-diag-text">${e(s.text)}</td></tr>`).join('');
        return `<div class="kb-diag-kopf">${e(window.t('knowledge.share_diag_head'))}`
            + ` <code>${e(d.quelle || '')}</code></div>`
            + urteil
            + `<table class="kb-diag-tab"><tbody>${zeilen}</tbody></table>`;
    }

    async removeMount(idx) {
        if (!confirm(window.t('knowledge.share_remove_confirm'))) return;
        try {
            const resp = await fetch(`/api/knowledge/mounts/${idx}`, {
                method: 'DELETE',
                headers: { 'Authorization': 'Bearer ' + (window.JarvisSitzung.token()) }
            });
            // Ohne diese Pruefung meldete der Aufruf auch bei 403/500 "entfernt"
            // – und die Freigabe stand danach unveraendert in der Liste.
            if (!resp.ok) throw new Error(await this._fehlertext(resp));
            this._showNotification(window.t('knowledge.share_removed'), 'success', 'kb-mount-list');
            await this.fetchMounts();
        } catch (e) {
            this._showNotification(window.t('common.error') + ': ' + e.message,
                                   'error', 'kb-mount-list');
        }
    }

    // ─── Hilfsmethoden ────────────────────────────────────────────────

    /**
     * Meldung anzeigen – AM ORT DER AKTION und, bei einem Fehler, dauerhaft.
     *
     * ⚠ GEMELDET AM 2026-09-04: "Klick auf 'verbinden' liefert keine
     * Information, wenn etwas nicht klappt." Die Meldung gab es – sie stand
     * nur rund 190 Markup-Zeilen ueber der Freigabenliste (settings.html:
     * #kb-notification bei 2076, die Liste bei 2270), also ausserhalb des
     * Sichtfensters, und war nach 3,5 s wieder weg. Aus Sicht des Benutzers
     * passiert damit NICHTS. Dieselbe Fehlerklasse wie der Ansichts-Umschalter,
     * der aus dem 600-px-Fenster gedrueckt wurde.
     *
     * Zwei Aenderungen, jede fuer sich noetig:
     *  - Die Meldung WANDERT an den Container der Aktion (ein einziges
     *    Element, das verschoben wird – zwei Meldungselemente liefen beim
     *    naechsten Feinschliff auseinander). Heimatplatz wird nur beim ERSTEN
     *    Verschieben gemerkt, sonst gilt die verschobene Position als Heimat.
     *  - Ein FEHLER bleibt stehen, bis er weggeklickt oder von der naechsten
     *    Meldung ersetzt wird. Einen Erfolg kann man verpassen, eine
     *    Fehlerursache muss man lesen (und oft kopieren) koennen.
     */
    _showNotification(msg, type = 'info', anker = null) {
        const el = document.getElementById('kb-notification');
        if (!el) return;
        if (!this._notifHeim) {
            this._notifHeim = { eltern: el.parentNode, danach: el.nextSibling };
        }
        const ziel = (typeof anker === 'string') ? document.getElementById(anker) : anker;
        if (ziel && ziel.parentNode) {
            ziel.parentNode.insertBefore(el, ziel.nextSibling);
        } else if (this._notifHeim.eltern) {
            this._notifHeim.eltern.insertBefore(el, this._notifHeim.danach);
        }
        if (this._notifTimer) { clearTimeout(this._notifTimer); this._notifTimer = null; }

        el.replaceChildren(document.createTextNode(msg));
        el.className = 'kb-notification kb-notification-' + type;
        el.style.display = 'block';
        if (type === 'error') {
            // × = schliessen (Symbol-Semantik). Kein Muelleimer: es wird nichts
            // geloescht, nur eine Meldung weggeraeumt.
            const zu = document.createElement('button');
            zu.className = 'kb-notif-close';
            zu.type = 'button';
            zu.title = (window.t ? window.t('common.close') : 'Schließen');
            zu.setAttribute('aria-label', zu.title);
            zu.innerHTML = (window.JarvisIcons ? window.JarvisIcons.close() : '&#10005;');
            zu.onclick = () => { el.style.display = 'none'; };
            el.appendChild(zu);
            return;   // Fehler bleiben stehen – sie sind der Grund des Klicks
        }
        this._notifTimer = setTimeout(() => { el.style.display = 'none'; }, 3500);
    }

    /**
     * Fehlertext aus einer Antwort holen – robust.
     *
     * `err.error` allein genuegt nicht: FastAPI meldet 401/403/422 in `detail`,
     * und eine Antwort ohne JSON (Proxy-Fehlerseite, 502) laesst `resp.json()`
     * werfen – daraus wurde bisher "Fehler: Unexpected token <", also erneut
     * eine Meldung, aus der niemand etwas ableiten kann.
     */
    async _fehlertext(resp) {
        let txt = '';
        try {
            const d = await resp.clone().json();
            txt = d.error || d.detail || d.message || '';
            if (txt && typeof txt !== 'string') txt = JSON.stringify(txt);
        } catch (e) { /* keine JSON-Antwort */ }
        if (!txt) {
            try { txt = (await resp.text()).slice(0, 300); } catch (e) { /* egal */ }
        }
        return (txt || '').trim() || `HTTP ${resp.status}`;
    }
}

// Beispiel je Freigabetyp – dieselben Werte wie in
// backend/mount_quelle.py::BEISPIEL. Laufen sie auseinander, zeigt das
// Formular ein Muster, das der Server ablehnt (Drift-Schranke im Test).
JarvisKnowledgeManager.MOUNT_BEISPIEL = {
    smb: '//server/freigabe',
    nfs: 'server:/export',
    webdav: 'https://server/pfad',
};

// ─── Delegierte Knopf-Aktionen (BSI H4, 2026-10-04) ──────────────────
// Eine CSP mit script-src 'self' OHNE 'unsafe-inline' blockiert jedes
// onclick=/onchange= im per innerHTML gebauten Markup. Die Knoepfe tragen
// deshalb nur noch data-kb-aktion / data-kb-wechsel (+ Argumente als
// HTML-maskierte data-Attribute), verteilt wird HIER ueber eine FESTE
// Zuordnung. Bewusst KEIN generischer Aufruf "Name aus dem Attribut ->
// window[...]": das waere ein Script-Gadget, das die CSP wieder aushebelt.
// Unbekannte Namen tun nichts.
//
// ⚠ CAPTURE-Phase am document: die Aktion laeuft damit VOR allen
// Bubble-Listenern der Vorfahren - wie vorher der Inline-Handler am Knopf.
// Die Ordner-Knoepfe riefen event.stopPropagation(); das geschieht jetzt
// hier (KB_STOP) und haelt das Ereignis vor jedem Vorfahren-Listener an.
// Ein Bubble-Listener am document liefe dagegen NACH denen der Eltern.
(() => {
const KB_STOP = new Set(['createSubfolder', 'openShare', 'editFolder', 'removeFolder',
    'renameFolder', 'renameSubfolder', 'moveSubfolder', 'deleteSubfolder']);
const KB_AKTIONEN = {
    toggleLearnedList:       (km) => km.toggleLearnedList(),
    downloadLearnedJson:     (km, el) => km.downloadLearnedJson(el),
    downloadLearnedJsonSplit:(km, el) => km.downloadLearnedJson(el, true),
    compactLearned:          (km, el) => km.compactLearned(el),
    showCompactInfo:         (km) => km.showCompactInfo(true),
    cleanupOeffnen:          (km) => km.cleanupOeffnen(),
    cleanupKonflikteBeheben: (km) => km.cleanupKonflikteBeheben(),
    cleanupAnalysieren:      (km) => km.cleanupAnalysieren(),
    cleanupKonflikte:        (km) => km.cleanupKonflikte(),
    cleanupMitAnweisung:     (km) => km.cleanupMitAnweisung(),
    cleanupBearbeiten:       (km, el, d) => km.cleanupBearbeiten(Number(d.kbIdx)),
    cleanupEinzelSpeichern:  (km, el, d) => km.cleanupEinzelSpeichern(Number(d.idx), el),
    toggleLearnedEdit:       (km, el, d) => km.toggleLearnedEdit(d.kbItem, d.kbPfad),
    deleteLearnedFile:       (km, el, d) => km.deleteLearnedFile(d.kbPfad),
    saveLearnedFile:         (km, el, d) => km.saveLearnedFile(d.kbPfad, d.kbItem),
    createSubfolder:         (km, el, d) => km.createSubfolder(d.kbPfad),
    openShare:               (km, el, d) => window.KnowledgeSync && window.KnowledgeSync.openShare(d.kbPfad),
    editFolder:              (km, el, d) => km.editFolder(d.kbPfad),
    removeFolder:            (km, el, d) => km.removeFolder(d.kbPfad),
    renameFolder:            (km, el, d) => km.renameFolder(d.kbPfad),
    renameSubfolder:         (km, el, d) => km.renameSubfolder(d.kbPfad),
    moveSubfolder:           (km, el, d) => km.moveSubfolder(d.kbPfad),
    deleteSubfolder:         (km, el, d) => km.deleteSubfolder(d.kbPfad),
    toggleDir:               (km, el, d) => km.toggleDir(d.kbPfad, d.kbId),
    moveFile:                (km, el, d) => km.moveFiles([d.kbPfad], d.kbDir),
    deleteFile:              (km, el, d) => km.deleteFile(d.kbPfad, d.kbDir),
    toggleMount:             (km, el, d) => km.toggleMount(Number(d.kbIdx), d.kbAktiv === 'true'),
    diagnoseMount:           (km, el, d) => km.diagnoseMount(Number(d.kbIdx)),
    showEditMount:           (km, el, d) => km.showEditMount(Number(d.kbIdx)),
    removeMount:             (km, el, d) => km.removeMount(Number(d.kbIdx)),
    saveEditMount:           (km, el, d) => km.saveEditMount(Number(d.kbIdx)),
    // Abbrechen-Knoepfe: nur Editoren dieses Moduls, keine beliebige ID.
    ausblenden: (km, el, d) => {
        const z = d.kbZiel || '';
        if (!/^(lf_\d+_editor|kb-mount-edit-\d+)$/.test(z)) return;
        const t = document.getElementById(z);
        if (t) t.style.display = 'none';
    },
};
const KB_WECHSEL = {
    setCompactAuto:          (km, el) => km.setCompactAuto(el),
    mountBeispielNachziehen: (km, el) => km.mountBeispielNachziehen(el),
};
if (!window._kbAktionenGebunden) {
    window._kbAktionenGebunden = true;
    const verteile = (tabelle, attr, e) => {
        const el = e.target && e.target.closest ? e.target.closest('[' + attr + ']') : null;
        if (!el) return;
        const name = el.getAttribute(attr);
        if (!Object.prototype.hasOwnProperty.call(tabelle, name)) return;
        if (KB_STOP.has(name)) e.stopPropagation();
        const km = window.knowledgeManager;
        if (!km) return;
        tabelle[name](km, el, el.dataset);
    };
    document.addEventListener('click', (e) => verteile(KB_AKTIONEN, 'data-kb-aktion', e), true);
    document.addEventListener('change', (e) => verteile(KB_WECHSEL, 'data-kb-wechsel', e), true);
}
})();

// Globale Instanz
window.knowledgeManager = new JarvisKnowledgeManager();
window._saveWebdavCredentials = () => window.knowledgeManager.saveWebdavCredentials();
