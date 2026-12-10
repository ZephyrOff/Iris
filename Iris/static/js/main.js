// Interface Iris : tout passe par des écouteurs délégués, le HTML chargé ensuite n'a rien à brancher.
const $ = selector => document.querySelector(selector);
const content = $('#content-area');
const drawer = $('#drawer');
let currentPath = content ? content.dataset.initial : null;

function toast(message, type = 'info') {
    const box = document.createElement('div');
    box.className = `toast dot ${type === 'error' ? 'bad' : type === 'success' ? 'ok' : 'accent'}`;
    box.textContent = message;
    box.style.whiteSpace = 'normal';
    $('#toasts').append(box);
    setTimeout(() => box.remove(), 4500);
}

async function apiFetch(url, options = {}) {
    const headers = new Headers(options.headers || {});
    headers.set('X-Requested-With', 'XMLHttpRequest');
    headers.set('X-CSRF-Token', $('meta[name="csrf-token"]').content);
    const response = await fetch(url, { ...options, headers });
    const notifications = response.headers.get('X-Notifications');
    if (notifications) JSON.parse(notifications).forEach(n => toast(n.message, n.type));
    return response;
}

// Session expirée : le serveur redirige vers la page de connexion
function followRedirect(response) {
    if (response.redirected) window.location.href = response.url;
    return response.redirected;
}

/* ---------- contenu de l'administration ---------- */
async function load(path) {
    const active = document.activeElement;
    const focus = active && content.contains(active) && active.id ? { id: active.id, at: active.selectionStart } : null;
    try {
        const response = await apiFetch(path);
        if (followRedirect(response)) return;
        if (!response.ok) throw new Error(response.status);
        const samePage = path.split('?')[0] === currentPath.split('?')[0];
        const scroll = window.scrollY;
        content.innerHTML = await response.text();
        currentPath = path;
        window.scrollTo(0, samePage ? scroll : 0);
        markNav();
        if (focus) {
            const element = document.getElementById(focus.id);
            if (element) {
                element.focus();
                if (focus.at !== null && element.setSelectionRange && /text|search/.test(element.type)) {
                    element.setSelectionRange(focus.at, focus.at);
                }
            }
        }
    } catch (error) {
        console.error(error);
        toast('Impossible de charger la page.', 'error');
    }
}

function markNav() {
    document.querySelectorAll('.nav a[data-path]').forEach(link => {
        link.classList.toggle('on', currentPath.split('?')[0] === link.dataset.path);
    });
}

/* ---------- panneau latéral ---------- */
let opener = null;

function showDrawer(html) {
    opener = document.activeElement;
    drawer.innerHTML = html;
    $('#drawer-overlay').hidden = false;
    drawer.scrollTop = 0;
    drawer.querySelectorAll('[data-markdown]').forEach(el => {
        if (window.marked) el.innerHTML = marked.parse(el.textContent);
        else el.style.whiteSpace = 'pre-wrap';
    });
    updateCommand();
    const first = drawer.querySelector('form input:not([type=hidden]), form textarea') || drawer.querySelector('button');
    if (first) first.focus();
    watchBuild();
}

async function openDrawer(url) {
    try {
        const response = await apiFetch(url);
        if (followRedirect(response)) return;
        if (!response.ok) throw new Error(response.status);
        showDrawer(await response.text());
    } catch (error) {
        console.error(error);
        toast("Impossible d'ouvrir ce panneau.", 'error');
    }
}

function closeOverlays() {
    document.querySelectorAll('.overlay:not([hidden])').forEach(overlay => { overlay.hidden = true; });
    if (drawer) drawer.innerHTML = '';
    if (opener && opener.isConnected) opener.focus();
}

/* ---------- envoi des formulaires ---------- */
async function send(form) {
    const buttons = form.querySelectorAll('button[type=submit]');
    buttons.forEach(b => { b.disabled = true; });
    try {
        const response = await apiFetch(form.action, { method: 'POST', body: new FormData(form) });
        if (followRedirect(response)) return;
        const type = response.headers.get('Content-Type') || '';
        if (!type.includes('json')) throw new Error(await response.text());
        const result = await response.json();
        if (!result.success) {
            toast(result.message || "L'action a échoué.", 'error');
            return;
        }
        if (result.message && !response.headers.get('X-Notifications')) toast(result.message, 'success');
        if (drawer.contains(form)) closeOverlays();
        await load(currentPath);
    } catch (error) {
        console.error(error);
        toast("Une erreur est survenue. Rechargez la page si elle persiste.", 'error');
    } finally {
        buttons.forEach(b => { b.disabled = false; });
    }
}

let pendingForm = null;

function askConfirmation(form) {
    pendingForm = form;
    const word = form.dataset.confirmWord;
    $('#confirm-message').textContent = form.dataset.confirm;
    $('#confirm-word').textContent = word || '';
    $('#confirm-word-field').hidden = !word;
    $('#confirm-input').value = '';
    $('#confirm-ok').disabled = Boolean(word);
    $('#confirm-overlay').hidden = false;
    (word ? $('#confirm-input') : $('#confirm-ok')).focus();
}

async function changePassword(form) {
    const data = new FormData(form);
    if (data.get('new_password') !== data.get('confirm_password')) {
        toast('Les nouveaux mots de passe ne correspondent pas.', 'error');
        return;
    }
    const response = await apiFetch(form.dataset.url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ current_password: data.get('current_password'), new_password: data.get('new_password') }),
    });
    if (followRedirect(response)) return;
    const result = await response.json();
    toast(result.message, response.ok ? 'success' : 'error');
    if (response.ok) closeOverlays();
}

/* ---------- essai d'une API ---------- */
function tryUrl(form) {
    const params = new URLSearchParams();
    form.querySelectorAll('[data-param]').forEach(input => { if (input.value) params.set(input.name, input.value); });
    const query = params.toString();
    // Même schéma et même hôte que la page : évite un lien en http derrière un proxy HTTPS
    const address = new URL(form.dataset.url, window.location.href).href;
    return address + (query ? `?${query}` : '');
}

function updateCommand() {
    const form = $('#try-form');
    if (!form) return;
    const command = $('#try-command');
    $('#api-address').textContent = new URL(form.dataset.url, window.location.href).href;
    const auth = command.dataset.private ? '-H "Authorization: Bearer $TOKEN" ' : '';
    command.textContent = `curl ${auth}"${tryUrl(form)}"`;
}

async function tryApi(form) {
    const token = $('#try-token');
    const headers = token && token.value ? { Authorization: `Bearer ${token.value.trim()}` } : {};
    const started = performance.now();
    let status = 'Échec', body;
    try {
        const response = await fetch(tryUrl(form), { headers });
        status = `${response.status} · ${Math.round(performance.now() - started)} ms`;
        body = await response.text();
        try { body = JSON.stringify(JSON.parse(body), null, 2); } catch { /* texte brut */ }
        $('#try-status').className = `dot ${response.ok ? 'ok' : 'bad'}`;
    } catch (error) {
        body = String(error);
        $('#try-status').className = 'dot bad';
    }
    $('#try-status').textContent = status;
    $('#try-response').textContent = body;
    $('#try-result').hidden = false;
}

/* ---------- atelier : environnement d'une API ---------- */
let buildTimer;

function offerPackage(box, name) {
    box.replaceChildren();
    box.hidden = !name;
    if (!name) return;
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn btn-line';
    button.dataset.addPackage = name;
    button.textContent = `Ajouter ${name} à la liste`;
    box.append(button);
}

function addPackage(line) {
    const area = $('#requirements');
    const lines = area.value.split('\n').map(l => l.trim()).filter(Boolean);
    if (!lines.includes(line)) lines.push(line);
    area.value = lines.join('\n');
    area.scrollIntoView({ block: 'center' });
}

function watchBuild() {
    clearTimeout(buildTimer);
    const workshop = $('#workshop');
    if (!workshop || !workshop.dataset.building) return;
    buildTimer = setTimeout(async () => {
        if (!workshop.isConnected) return;
        const response = await apiFetch(workshop.dataset.status);
        if (followRedirect(response) || !response.ok || !workshop.isConnected) return;
        const build = await response.json();
        const log = $('#build-log');
        $('#build-panel').hidden = false;
        log.textContent = build.log;
        log.scrollTop = log.scrollHeight;
        if (build.state === 'building') return watchBuild();
        workshop.dataset.building = '';
        if (build.state === 'ok') {
            toast('Environnement en service', 'success');
            await openDrawer(workshop.dataset.reload);
            await load(currentPath);
        } else {
            // La liste saisie reste affichée pour être corrigée
            toast('La construction a échoué.', 'error');
            $('#build-title').textContent = 'Échec de la construction';
            offerPackage($('#build-missing'), build.missing);
            drawer.querySelector('#build-form button[type=submit]').disabled = false;
        }
    }, 800);
}

async function startBuild(form) {
    const button = form.querySelector('button[type=submit]');
    button.disabled = true;
    const response = await apiFetch(form.dataset.url, { method: 'POST', body: new FormData(form) });
    if (followRedirect(response)) return;
    const result = await response.json();
    if (!result.success) {
        button.disabled = false;
        return toast(result.message, 'error');
    }
    $('#build-panel').hidden = false;
    $('#build-title').textContent = 'Construction en cours...';
    $('#build-log').textContent = '';
    $('#build-missing').hidden = true;
    $('#workshop').dataset.building = '1';
    watchBuild();
}

async function disableIsolation(url) {
    const response = await apiFetch(url, { method: 'POST' });
    if (followRedirect(response)) return;
    const result = await response.json();
    toast(result.message, result.success ? 'success' : 'error');
    if (!result.success) return;
    await openDrawer($('#workshop').dataset.reload);
    await load(currentPath);
}

async function testScript(form) {
    const button = form.querySelector('button[type=submit]');
    button.disabled = true;
    $('#test-result').hidden = false;
    $('#test-status').className = 'dot accent';
    $('#test-status').textContent = 'Exécution...';
    ['#test-body', '#test-output-block', '#test-missing'].forEach(id => { $(id).hidden = true; });
    try {
        const response = await apiFetch(form.dataset.url, { method: 'POST', body: new FormData(form) });
        if (followRedirect(response)) return;
        const result = await response.json();
        if (!form.isConnected) return;
        const time = result.duration_ms === null ? '' : ` · ${result.duration_ms} ms`;
        $('#test-status').className = `dot ${result.success ? 'ok' : 'bad'}`;
        $('#test-status').textContent = (result.success ? 'Réussi' : result.error) + time;
        $('#test-status').style.whiteSpace = 'normal';
        const body = result.success ? result.body : result.traceback;
        $('#test-body').textContent = body || '';
        $('#test-body').hidden = !body;
        $('#test-output').textContent = result.output;
        $('#test-output-block').hidden = !result.output;
        offerPackage($('#test-missing'), result.missing);
        $('#test-result').scrollIntoView({ block: 'nearest' });
    } catch (error) {
        console.error(error);
        $('#test-status').className = 'dot bad';
        $('#test-status').textContent = "L'essai n'a pas abouti.";
    } finally {
        button.disabled = false;
    }
}

/* ---------- filtres ---------- */
function applyListFilter(scope) {
    const kind = scope.querySelector('[data-show].on')?.dataset.show || '';
    const text = (scope.querySelector('[data-text-filter]')?.value || '').toLowerCase();
    scope.querySelectorAll('[data-kind]').forEach(item => {
        const matches = (!kind || item.dataset.kind.split(' ').includes(kind))
            && (!text || (item.dataset.search || '').includes(text));
        item.hidden = !matches;
    });
}

function filterCatalog(value) {
    const text = value.trim().toLowerCase();
    let visible = 0;
    document.querySelectorAll('[data-group]').forEach(group => {
        let inGroup = 0;
        group.querySelectorAll('[data-search]').forEach(card => {
            card.hidden = Boolean(text) && !card.dataset.search.includes(text);
            if (!card.hidden) inGroup++;
        });
        group.hidden = !inGroup;
        visible += inGroup;
    });
    $('#catalog-empty').hidden = visible > 0;
}

let filterTimer;

function reloadLogs(delay) {
    clearTimeout(filterTimer);
    filterTimer = setTimeout(() => {
        const filters = $('#log-filters');
        if (!filters) return;
        const params = new URLSearchParams({ log_type: filters.dataset.logType });
        content.querySelectorAll('[data-filter]').forEach(input => {
            if (input.value) params.set(input.name, input.value);
        });
        load(`${filters.dataset.url}?${params}`);
    }, delay);
}

/* ---------- recherche rapide (Ctrl K) ---------- */
let paletteItems = [];

async function openPalette() {
    const response = await apiFetch($('#palette-list').dataset.url);
    if (followRedirect(response) || !response.ok) return;
    paletteItems = await response.json();
    opener = document.activeElement;
    $('#palette-overlay').hidden = false;
    $('#palette-input').value = '';
    renderPalette('');
    $('#palette-input').focus();
}

function renderPalette(text) {
    const needle = text.trim().toLowerCase();
    const list = $('#palette-list');
    list.replaceChildren();
    paletteItems.filter(i => i.label.toLowerCase().includes(needle)).slice(0, 10).forEach((item, index) => {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = `palette-item${index === 0 ? ' on' : ''}`;
        const label = document.createElement('span');
        label.textContent = item.label;
        const kind = document.createElement('span');
        kind.className = 'muted small';
        kind.textContent = item.kind;
        button.append(label, kind);
        button.addEventListener('click', () => {
            closeOverlays();
            if (item.page) load(item.url);
            else openDrawer(item.url);
        });
        list.append(button);
    });
    if (!list.children.length) list.textContent = 'Aucun résultat.';
}

function movePalette(step) {
    const items = [...document.querySelectorAll('.palette-item')];
    if (!items.length) return;
    const current = items.findIndex(i => i.classList.contains('on'));
    items[current]?.classList.remove('on');
    const next = items[(current + step + items.length) % items.length];
    next.classList.add('on');
    next.scrollIntoView({ block: 'nearest' });
}

/* ---------- utilitaires ---------- */
async function copy(text) {
    try {
        await navigator.clipboard.writeText(text);
    } catch {
        // navigator.clipboard n'existe qu'en HTTPS ou sur localhost
        const area = document.createElement('textarea');
        area.value = text;
        document.body.append(area);
        area.select();
        document.execCommand('copy');
        area.remove();
    }
    toast('Copié', 'success');
}

function randomPassword(length = 14) {
    const charset = 'abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789!@#$%*-_';
    const values = crypto.getRandomValues(new Uint32Array(length));
    return Array.from(values, v => charset[v % charset.length]).join('');
}

/* ---------- écouteurs ---------- */
document.addEventListener('click', event => {
    const target = event.target;
    // Un seul menu ouvert à la fois
    document.querySelectorAll('details.menu[open]').forEach(menu => {
        if (!menu.contains(target) || target.closest('.menu-list button, .menu-list a')) menu.open = false;
    });

    if (target.classList.contains('overlay') || target.closest('[data-close]')) return closeOverlays();

    const hit = selector => target.closest(selector);
    let el;
    if ((el = hit('[data-path]'))) {
        event.preventDefault();
        load(el.dataset.path);
    } else if ((el = hit('[data-drawer]'))) {
        openDrawer(el.dataset.drawer);
    } else if ((el = hit('[data-template]'))) {
        showDrawer(document.getElementById(el.dataset.template).innerHTML);
    } else if ((el = hit('[data-show]'))) {
        el.parentElement.querySelectorAll('[data-show]').forEach(b => b.classList.toggle('on', b === el));
        applyListFilter(el.closest('[data-filter-scope]'));
    } else if ((el = hit('[data-secret]'))) {
        el.textContent = el.textContent.startsWith('•') ? el.dataset.secret : '••••••••';
    } else if ((el = hit('[data-copy-value]'))) {
        copy(el.dataset.copyValue);
    } else if ((el = hit('[data-copy]'))) {
        copy($(el.dataset.copy).textContent);
    } else if ((el = hit('[data-generate]'))) {
        $(el.dataset.generate).value = randomPassword();
    } else if (hit('[data-add-row]')) {
        $('#env-rows').append($('#env-row').content.cloneNode(true));
    } else if ((el = hit('[data-remove-row]'))) {
        const row = el.closest('.env-row');
        if ($('#env-rows').children.length > 1) row.remove();
        else row.querySelectorAll('input').forEach(input => { input.value = ''; });
    } else if ((el = hit('[data-add-package]'))) {
        addPackage(el.dataset.addPackage);
        el.remove();
    } else if ((el = hit('[data-disable]'))) {
        disableIsolation(el.dataset.disable);
    } else if (hit('#palette-open')) {
        openPalette();
    }
});

document.addEventListener('submit', event => {
    const form = event.target;
    if (form.matches('[data-ajax]')) {
        event.preventDefault();
        if (form.dataset.confirm) askConfirmation(form);
        else send(form);
    } else if (form.id === 'confirm-form') {
        event.preventDefault();
        const target = pendingForm;
        closeOverlays();
        if (target) send(target);
    } else if (form.id === 'change-password-form') {
        event.preventDefault();
        changePassword(form);
    } else if (form.id === 'build-form') {
        event.preventDefault();
        startBuild(form);
    } else if (form.id === 'test-form') {
        event.preventDefault();
        testScript(form);
    } else if (form.id === 'try-form') {
        event.preventDefault();
        tryApi(form);
    }
});

document.addEventListener('input', event => {
    const el = event.target;
    if (el.id === 'catalog-search') filterCatalog(el.value);
    else if (el.id === 'palette-input') renderPalette(el.value);
    else if (el.id === 'confirm-input') $('#confirm-ok').disabled = el.value !== $('#confirm-word').textContent;
    else if (el.matches('[data-text-filter]')) applyListFilter(el.closest('[data-filter-scope]'));
    else if (el.matches('[data-filter]') && el.tagName !== 'SELECT') reloadLogs(500);
    else if (el.matches('[data-param]')) updateCommand();
});

document.addEventListener('change', event => {
    const el = event.target;
    if (el.matches('select[data-filter]')) reloadLogs(0);
    else if (el.matches('[data-show-apis]')) $('#api-selection').hidden = !el.dataset.showApis;
    else if (el.matches('[data-role-user]')) $('#user-access').hidden = !el.dataset.roleUser;
    else if (el.matches('[data-all-apis]')) $('#api-selection').hidden = el.checked;
    else if (el.matches('[data-show-values]')) {
        document.querySelectorAll('[data-reveal]').forEach(input => { input.type = el.checked ? 'text' : 'password'; });
    }
});

document.addEventListener('keydown', event => {
    if (event.key === 'Escape') {
        document.querySelectorAll('details.menu[open]').forEach(menu => { menu.open = false; });
        closeOverlays();
    } else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k' && $('#palette-overlay')) {
        event.preventDefault();
        openPalette();
    } else if ($('#palette-overlay') && !$('#palette-overlay').hidden) {
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault();
            movePalette(event.key === 'ArrowDown' ? 1 : -1);
        } else if (event.key === 'Enter') {
            event.preventDefault();
            $('.palette-item.on')?.click();
        }
    }
});

if (content) load(currentPath);
