import { initialize, request, download } from './api.js';
import { renderMime, renderTable } from './renderers.js';
import { syncCustomWidgets, standardWidgets } from './custom-widgets.js';
import { icon, iconButton, roleIcon, routeWireAroundBoxes, sampleWireGeometry, edgePath, upstreamPreview, displayFunctionName } from './appearance.js';
import { openMeta } from './meta.js';
import { byId as $, element as el } from './dom.js';
let state = null, selected = null, selectedIds = new Set(), pending = null, positions = {}, nodeSizes = {}, serverLayoutKeys = {}, pan = { x: 250, y: 100 }, zoom = .95, gesture = null, updating = false, dragging = false, lastGraph = '', lastInspector = '', lastRev = -1, noticeTimer, parallel = false;
let codeTarget = null, codeSaved = '', codeSaveTimer = null, codeSaveGeneration = 0;
let scopes = [], resultId = null, customPending = 0;
let drawer = null, category = 'nodes', tool = 'select', grid = true, wirePoint = null, artifactExpanded = null;
let addonCatalog = null, addonCatalogLoading = false, presetCatalog = null, presetCatalogLoading = false, logMode = 'runs';
let artifactItems = [], artifactNext = null, artifactLoaded = false, artifactLoading = false, artifactRequest = 0;
let viewportKey = null, initialFitPending = false, fitWithDrawer = false, drawerCameraRestore = null, renderedLibraryCategory = null;
let wheelZoomBurst = { at: 0, total: 0, applied: 0 };
const CARD_WIDTH = 260;
const MIN_ZOOM = .12;
// Leave a little breathing room around the real node bounds. A value above
// 1 made Fit look fuller, but could tuck tall output cards under the dock.
const FIT_FILL = .96;
const isControl = d => /\b(?:ipywidgets|anywidget)\b/.test(d.source || '');
const visualKind = d => (!d.kind || d.kind === 'node') && isControl(d) ? 'control' : d.kind || 'node';

function showDrawer(name) {
    const previousDrawer = drawer;
    if (drawer === 'inspector' && name !== 'inspector' && codeSaveTimer) {
        clearTimeout(codeSaveTimer);
        codeSaveTimer = null;
        void saveBlockCode();
    }
    if (name && $('source-dialog').open) $('source-dialog').close();
    drawer = name;
    if (name) document.body.dataset.drawer = name;
    else delete document.body.dataset.drawer;
    for (const id of ['library', 'inspector', 'logs'])
        $(id).classList.toggle('hidden', id !== name);
    for (const id of ['panel-tab-code', 'logs-tab-code']) {
        const tab = $(id);
        tab?.setAttribute('aria-pressed', String(name === 'inspector'));
        if (tab) tab.disabled = !codeTarget;
    }
    for (const id of ['panel-tab-logs', 'logs-tab-logs'])
        $(id)?.setAttribute('aria-pressed', String(name === 'logs'));
    if (name && previousDrawer !== name) {
        if (!drawerCameraRestore)
            drawerCameraRestore = { pan: { ...pan }, zoom };
        fitWithDrawer = true;
        // Keep every card in the drawable canvas area. The saved camera is
        // restored when the drawer closes, so this temporary fit is not saved.
        requestAnimationFrame(() => {
            if (drawer === name && drawerCameraRestore)
                fit(true);
        });
    }
    if (!name && previousDrawer) {
        const restore = drawerCameraRestore;
        if (restore) {
            pan = restore.pan;
            zoom = restore.zoom;
            transform();
        }
        fitWithDrawer = false;
        drawerCameraRestore = null;
    }
}

function setTool(value) {
    tool = value;
    canvas.dataset.tool = value;
    for (const name of ['select', 'pan'])
        $(`${name}-tool`).setAttribute('aria-pressed', String(value === name));
}

function setCategory(value) {
    category = value;
    document.querySelectorAll('[data-category]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.category === value)));
    $('new-function').classList.toggle('hidden', value !== 'nodes');
    $('new-group').classList.toggle('hidden', value !== 'presets');
    $('new-meta').classList.toggle('hidden', !['meta', 'presets'].includes(value));
    renderLibrary();
}

function openLibrary() {
    showDrawer('library');
    $('search').focus();
}
function toggleLibrary() {
    setCategory('nodes');
    if (drawer === 'library') showDrawer(null);
    else openLibrary();
}

async function customWidgetAction(payload) {
    customPending++;
    try {
        await request('widget', payload);
    }
    finally {
        customPending--;
        await refresh();
    }
}
const currentScope = () => scopes.at(-1);
const canvas = $('canvas'), world = $('world'), nodes = $('nodes'), svg = $('edges');
function toast(msg, error = false) {
    if (!msg)
        return;
    const t = $('notice');
    t.textContent = msg;
    t.className = 'toast' + (error ? ' error' : '');
    clearTimeout(noticeTimer);
    noticeTimer = setTimeout(() => t.classList.add('hidden'), 4500);
}
async function action(path, data = {}, opts = {}) {
    try {
        const scope = currentScope();
        if (scope) {
            if (path.startsWith('edit/')) {
                path = 'group/' + path;
                data = { ...data, scope: scope.path };
            }
            else if (path === 'layout') {
                path = 'group/layout';
                data = { ...data, scope: scope.path };
            }
            else if (path === 'run') {
                data = { ...data, id: scope.owner.split('/')[0], force: true };
            }
        }
        const result = await request(path, data);
        await refresh(true);
        return result;
    }
    catch (e) {
        if (!opts.quiet)
            toast(e.message, true);
        throw e;
    }
}
function safeAction(path, data) {
    return action(path, data).catch(() => {
    });
}
function transform() {
    world.style.transform = `translate(${pan.x}px,${pan.y}px) scale(${zoom})`;
    $('zoom-label').textContent = Math.round(zoom * 100) + '%';
    let step = 30 * zoom;
    while (step < 20) step *= 2;
    canvas.style.backgroundSize = `${step}px ${step}px`;
    canvas.style.backgroundPosition = `${pan.x}px ${pan.y}px`;
}
function saveViewport() {
    if (!viewportKey) return;
    try { localStorage.setItem(viewportKey, JSON.stringify({ pan, zoom })); } catch { /* viewport still works for this session */ }
}
function restoreViewport(key) {
    try {
        const saved = JSON.parse(localStorage.getItem(key) || 'null');
        if (!saved || !Number.isFinite(saved.pan?.x) || !Number.isFinite(saved.pan?.y) || !Number.isFinite(saved.zoom)) return false;
        pan = saved.pan;
        zoom = Math.min(2, Math.max(MIN_ZOOM, saved.zoom));
        transform();
        return true;
    } catch { return false; }
}
function local(x, y) {
    return { x: (x - pan.x) / zoom, y: (y - pan.y) / zoom };
}
function setZoom(next, x = innerWidth / 2, y = innerHeight / 2) {
    fitWithDrawer = false;
    drawerCameraRestore = null;
    next = Math.min(2, Math.max(MIN_ZOOM, next));
    const p = local(x, y);
    pan = { x: x - p.x * next, y: y - p.y * next };
    zoom = next;
    transform();
    saveViewport();
}
function fit(reserveDrawer = false) {
    if (!reserveDrawer)
        drawerCameraRestore = null;
    if (!state?.instances.length) {
        pan = { x: 32, y: 64 };
        zoom = 1;
        transform();
        fitWithDrawer = reserveDrawer && !!drawerCameraRestore;
        if (!reserveDrawer)
            saveViewport();
        return;
    }
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (const n of state.instances) {
        const p = positions[n.id], card = document.getElementById('node-' + n.id);
        // Prefer rendered dimensions. A resized card can grow beyond its
        // persisted size when rich output content sets a larger intrinsic
        // minimum; fitting only the saved rectangle strands that content.
        const width = Math.max(card?.offsetWidth || 0, nodeSizes[n.id]?.width || 0, CARD_WIDTH);
        const height = Math.max(card?.offsetHeight || 0, nodeSizes[n.id]?.height || 0, 200);
        minX = Math.min(minX, p.x);
        minY = Math.min(minY, p.y);
        maxX = Math.max(maxX, p.x + width);
        maxY = Math.max(maxY, p.y + height);
    }
    // Fit to the area not covered by floating chrome. Read the actual element
    // rectangles instead of assuming fixed toolbar/drawer dimensions so this
    // remains correct at narrow windows and with different drawer contents.
    const canvasRect = canvas.getBoundingClientRect();
    const visibleRect = selector => {
        const element = $(selector);
        return element && !element.classList.contains('hidden') && element.offsetWidth
            ? element.getBoundingClientRect() : null;
    };
    const projectRect = visibleRect('project-pill');
    const dockRect = document.querySelector('.dock')?.getBoundingClientRect() || null;
    const activeDrawerRect = reserveDrawer && drawer ? visibleRect(drawer) : null;
    const left = canvasRect.left + 32;
    const right = activeDrawerRect ? activeDrawerRect.left - 20 : canvasRect.right - 32;
    const top = Math.max(canvasRect.top + 24, (projectRect?.bottom || canvasRect.top + 40) + 16);
    const bottom = Math.min(canvasRect.bottom - 24, (dockRect?.top || canvasRect.bottom - 40) - 16);
    const w = Math.max(160, right - left), h = Math.max(120, bottom - top);
    const zoomLimit = reserveDrawer ? 1.0 : 1.1;
    const fill = reserveDrawer ? 1 : FIT_FILL;
    zoom = Math.min(zoomLimit, Math.max(MIN_ZOOM, Math.min(w / (maxX - minX + 60), h / (maxY - minY + 40)) * fill));
    pan = { x: left + (w - (maxX - minX) * zoom) / 2 - minX * zoom, y: top + (h - (maxY - minY) * zoom) / 2 - minY * zoom };
    transform();
    // Fit may follow an async layout hydration. Recompute connector routes
    // after the nodes have settled so obstacle bounds and routes share one
    // geometry snapshot.
    requestAnimationFrame(drawEdges);
    fitWithDrawer = reserveDrawer && !!drawerCameraRestore;
    if (!reserveDrawer)
        saveViewport();
}
function layoutDefaults() {
    const depths = {};
    const instances = new Map(state.instances.map(n => [n.id, n]));
    for (const n of state.instances) {
        // Group boundary inputs are already placed left of the internal graph.
        // Counting them as a graph depth shifted the first real node onto the
        // output boundary card, hiding the block users came into the Group to edit.
        const incoming = state.edges.filter(e => e.target === n.id
            && instances.get(e.source)?.definition?.kind !== 'boundary');
        depths[n.id] = incoming.length ? Math.max(...incoming.map(e => (depths[e.source] || 0) + 1)) : 0;
    }
    const rows = {};
    for (const n of state.instances) {
        const d = depths[n.id] || 0, row = rows[d] || 0;
        rows[d] = row + 1;
        const serverLayoutKey = JSON.stringify(n.position || null);
        if (!positions[n.id] || (!dragging && n.position))
            positions[n.id] = n.position || { x: d * 325, y: row * 275 };
        // Polling may return the same saved layout while a resize is in flight.
        // Only hydrate dimensions when the server's layout actually changes;
        // otherwise preserve the user's live drag until the save is acknowledged.
        if (serverLayoutKeys[n.id] !== serverLayoutKey && !(gesture?.kind === 'resize' && gesture.id === n.id)) {
            nodeSizes[n.id] = { width: n.position?.width || CARD_WIDTH, height: n.position?.height || null };
            serverLayoutKeys[n.id] = serverLayoutKey;
        }
    }
}
function connectTo(n, port) {
    if (!pending) {
        select(n.id);
        toast('Select an output port first.');
        return;
    }
    const p = pending;
    pending = null;
    safeAction('edit/connect', { source: p.id, target: n.id, input: port, output: p.index });
    renderNodes();
}
function makeHandle(n, kind, name, index) {
    const h = el('button', `handle ${kind}`);
    h.id = kind === 'in' ? `in-${n.id}-${name}` : `out-${n.id}-${index}`;
    h.setAttribute('aria-label', kind === 'in' ? `Connect input ${name}` : `Connect output ${index + 1}`);
    h.title = h.getAttribute('aria-label');
    if (kind === 'in' && n.bindings[name] != null && n.bindings[name] !== '') h.classList.add('bound');
    h.addEventListener('pointerdown', e => e.stopPropagation());
    h.addEventListener('click', e => {
        e.stopPropagation();
        if (kind === 'out') {
            pending = pending?.id === n.id && pending?.index === index ? null : { id: n.id, index };
            renderNodes();
            toast(pending ? 'Select an input port to connect.' : 'Connection cancelled.');
        }
        else
            connectTo(n, name);
    });
    if (kind === 'out' && pending?.id === n.id && pending.index === index)
        h.classList.add('pending');
    return h;
}
function drawEdges() {
    svg.replaceChildren();
    const wr = world.getBoundingClientRect();
    const blockers = (state?.instances || []).map(n => {
        const node = $(`node-${n.id}`);
        if (!node) return null;
        const rect = node.getBoundingClientRect();
        return {id: n.id, left: (rect.left - wr.left) / zoom, top: (rect.top - wr.top) / zoom,
            right: (rect.right - wr.left) / zoom, bottom: (rect.bottom - wr.top) / zoom};
    }).filter(Boolean);
    const usedLanes = [], usedPaths = [];
    for (const e of state?.edges || []) {
        const a = $(`out-${e.source}-${e.output}`), b = $(`in-${e.target}-${e.input}`);
        if (!a || !b)
            continue;
        const ar = a.getBoundingClientRect(), br = b.getBoundingClientRect();
        const ax = (ar.x + ar.width / 2 - wr.x) / zoom, ay = (ar.y + ar.height / 2 - wr.y) / zoom, bx = (br.x + br.width / 2 - wr.x) / zoom, by = (br.y + br.height / 2 - wr.y) / zoom;
        const obstacles = blockers.filter(box => box.id !== e.source && box.id !== e.target);
        const route = routeWireAroundBoxes(ax, ay, bx, by, obstacles, 6.5, usedLanes, usedPaths);
        const {curve, arrow} = route;
        const minX = Math.min(ax, bx), maxX = Math.max(ax, bx);
        if (route.lane !== null)
            usedLanes.push({lane: route.lane, left: minX, right: maxX});
        usedPaths.push(route.points || sampleWireGeometry(ax, ay, bx, by));
        const classes = [];
        if (selectedIds.has(e.source) || selectedIds.has(e.target)) classes.push('highlight');
        if (state.instances.find(n => n.id === e.source)?.runtime.status !== 'valid') classes.push('stale');
        const style = classes.join(' ');
        edgePath(svg, curve, 'edge-halo');
        edgePath(svg, curve, style);
        edgePath(svg, arrow, style);
    }
    if (pending && wirePoint) {
        const from = $(`out-${pending.id}-${pending.index}`);
        if (!from) return;
        const rect = from.getBoundingClientRect();
        const a = local(rect.x + rect.width / 2, rect.y + rect.height / 2);
        const b = local(wirePoint.x, wirePoint.y);
        const bend = Math.max(52, Math.abs(b.x - a.x) * .42);
        const path = document.createElementNS(svg.namespaceURI, 'path');
        path.setAttribute('d', `M ${a.x} ${a.y} C ${a.x+bend} ${a.y}, ${b.x-bend} ${b.y}, ${b.x} ${b.y}`);
        path.setAttribute('class', 'highlight pending-wire');
        svg.append(path);
    }
}
function renderOutputs(container, n, expanded = false) {
    const ctx = { widgets: state.widgets || {}, disabled: state.busy || n.runtime.status !== 'valid', expanded, historical: !!n.runtime.restored || !!n.runtime.historical, resize: drawEdges, isDisabled: () => state.instances.find(x => x.id === n.id)?.runtime.status !== 'valid', customWidget: customWidgetAction, widget: (id, value, click) => safeAction('widget', { id, state: value, click }) };
    const tables = n.runtime.ports?.filter(p => p.table) || [];
    for (const p of n.runtime.ports || []) {
        if (p.table) {
            container.append(renderTable(p.table, expanded));
        }
        else if (p.shape) {
            container.append(el('div', '', `${p.type} · ${p.shape.join(' × ')}${p.dtype ? ' · ' + p.dtype : ''}`));
        }
    }
    for (const o of n.runtime.outputs || []) {
        if (tables.length && o['text/html'] && !o._stream && String(o['text/html']).includes('<table'))
            continue;
        container.append(renderMime(o, ctx));
    }
    if (n.runtime.reason)
        container.append(el('div', 'notice', n.runtime.reason));
}
function renderResultDialog() {
    const n = state.instances.find(n => n.id === resultId);
    if (!n)
        return;
    const body = $('result-body');
    body.replaceChildren();
    const result = el('div', 'node-result');
    renderOutputs(result, n, true);
    body.append(result);
    $('result-title').textContent = displayFunctionName(n.function) + ' · Notebook outputs';
}
function openResult(n) {
    resultId = n.id;
    renderResultDialog();
    $('result-dialog').showModal();
}
async function openSnapshotPreview(n, snapshot) {
    try {
        const result = await request('snapshot', { id: n.id, version: snapshot.id });
        resultId = n.id;
        const body = $('result-body');
        body.replaceChildren();
        const previewNode = { ...n, runtime: { ...n.runtime, ports: result.ports || [], outputs: result.outputs || [], reason: '' } };
        const output = el('div', 'node-result');
        renderOutputs(output, previewNode, true);
        body.append(output);
        const time = result.at ? new Date(result.at * 1000).toLocaleString() : 'unknown time';
        const duration = Number.isFinite(result.seconds) ? ` · ${result.seconds.toFixed(2)}s` : '';
        const count = (result.ports || []).length;
        const outputs = ` · ${count} output${count === 1 ? '' : 's'}`;
        $('result-title').textContent = `${displayFunctionName(n.function)} · Snapshot · ${time}${duration}${outputs}`;
        $('result-dialog').showModal();
    }
    catch (e) {
        toast(e.message, true);
    }
}
$('result-close').onclick = () => $('result-dialog').close();
$('result-dialog').onclose = () => {
    resultId = null;
};
function inlineInput(n, p) {
    const linked = state.edges.find(e => e.target === n.id && e.input === p.name);
    if (linked) {
        const preview = upstreamPreview(state.instances, linked);
        const value = el('span', 'port-value', preview ? `(${preview})` : '');
        value.title = preview || 'Connected · no current value';
        return value;
    }
    if (n.definition.kind === 'boundary')
        return el('span', 'port-value', n.bindings[p.name] || '');
    let value = n.bindings[p.name] ?? p.default ?? '', type = p.annotation || '';
    const i = el('input', 'port-input-control');
    i.title = p.name + ' · Python expression';
    i.setAttribute('aria-label', 'Inline ' + p.name);
    i.disabled = state.busy;
    i.value = value;
    i.placeholder = 'unbound';
    if (type === 'bool' && ['True', 'False', ''].includes(value)) {
        i.type = 'checkbox';
        i.checked = value === 'True';
        i.onchange = () => safeAction('edit/binding', { id: n.id, input: p.name, expression: i.checked ? 'True' : 'False' });
    }
    else {
        i.onchange = () => safeAction('edit/binding', { id: n.id, input: p.name, expression: i.value });
        i.onkeydown = e => {
            if (e.key === 'Enter')
                i.blur();
        };
    }
    i.onpointerdown = e => e.stopPropagation();
    i.onclick = e => e.stopPropagation();
    return i;
}
async function openNested(n) {
    if (n.definition.kind === 'meta') {
        try {
            const scope = currentScope();
            const owner = scope ? {
                kind: 'nested',
                owner: scope.owner.split('/')[0],
                groups: scope.owner.split('/').slice(1),
                scope: scope.path,
                instance: n.id,
            } : n.id;
            await openMeta(n.definition.scope, owner, toast, () => refresh(true));
        }
        catch (e) {
            toast(e.message, true);
        }
        return;
    }
    if (n.definition.kind !== 'group')
        return;
    const old = currentScope();
    scopes.push({ path: n.definition.scope, owner: old ? old.owner + '/' + n.id : n.id });
    await switchScope();
}
async function switchScope() {
    positions = {};
    pending = null;
    selected = null;
    selectedIds = new Set();
    lastGraph = '';
    lastRev = -1;
    lastInspector = '';
    viewportKey = null;
    initialFitPending = false;
    showDrawer(null);
    await refresh(true);
    fit();
}
$('scope-back').onclick = async () => {
    scopes.pop();
    await switchScope();
};
function renderGroupInterface() {
    const box = $('group-interface');
    if (!state.group) {
        box.classList.add('hidden');
        return;
    }
    box.classList.remove('hidden');
    if (box.contains(document.activeElement))
        return;
    const key = JSON.stringify(state.group);
    if (box.dataset.key === key)
        return;
    box.dataset.key = key;
    box.replaceChildren(el('strong', '', 'Group interface'), el('small', '', 'Inputs: ' + state.group.inputs.map(p => p.name + (p.annotation ? ': ' + p.annotation : '')).join(', ')), el('label', '', 'Return expression'));
    const i = el('input');
    i.value = state.group.return;
    i.onchange = () => safeAction('edit/return', { expression: i.value });
    box.append(i, el('small', '', 'Use input names or node result variables in bindings and return.'));
}
$('new-group').onclick = async () => {
    const name = prompt('Group function name', 'preprocessing');
    if (!name)
        return;
    try {
        const r = await action('group/create', { name, parent: currentScope()?.path });
        select(r.instance);
    }
    catch {
    }
};
async function groupSelection() {
    if (selectedIds.size < 2 || currentScope()) return;
    const name = prompt('Group function name', 'research_pipeline');
    if (!name) return;
    try {
        const result = await action('group/from-selection', { name, ids: [...selectedIds] });
        select(result.instance);
        toast(`Created Group Block from ${result.grouped.length} blocks`);
    } catch { /* action already reports the diagnostic */ }
}
$('new-meta').onclick = async () => {
    await createMeta();
};
async function createMeta(dialectId = null) {
    try {
        const catalog = addonCatalog ?? await request('addons');
        addonCatalog = catalog;
        if (!catalog.length) {
            toast('No MetaBlock addon installed', true);
            return;
        }
        const dialect = dialectId ? catalog.find(d => d.id === dialectId) : catalog.length === 1 ? catalog[0] : catalog.find(d => d.id === prompt('Dialect: ' + catalog.map(x => x.id).join(', '), catalog[0].id));
        if (!dialect)
            return;
        const name = prompt('Model name (Python identifier)', 'Model');
        if (!name)
            return;
        const template = prompt('Template: ' + dialect.templates.join(', '), dialect.templates[0]);
        if (!template)
            return;
        const r = await action('meta/create', { dialect: dialect.id, name, options: { template }, parent: currentScope()?.path });
        select(r.instance);
        const scope = currentScope();
        const owner = scope ? {
            kind: 'nested',
            owner: scope.owner.split('/')[0],
            groups: scope.owner.split('/').slice(1),
            scope: scope.path,
            instance: r.instance,
        } : r.instance;
        await openMeta(r.id, owner, toast, () => refresh(true));
    }
    catch (e) {
        toast(e.message, true);
    }
}
function ensurePresetCatalog() {
    if (presetCatalog !== null || presetCatalogLoading) return;
    presetCatalogLoading = true;
    request('presets').then(value => {
        presetCatalog = value;
        if (category === 'presets') renderLibrary();
    }).catch(e => toast(e.message, true)).finally(() => { presetCatalogLoading = false; });
}
function ensureAddonCatalog() {
    if (addonCatalog !== null || addonCatalogLoading) return;
    addonCatalogLoading = true;
    request('addons').then(value => {
        addonCatalog = value;
        if (category === 'meta') renderLibrary();
    }).catch(e => toast(e.message, true)).finally(() => { addonCatalogLoading = false; });
}
async function loadArtifactPage(append = false) {
    if (artifactLoading) return;
    const requestId = ++artifactRequest;
    artifactLoading = true;
    try {
        const page = await request('artifacts', { limit: 64, ...(append && artifactNext ? { cursor: artifactNext } : {}) });
        if (requestId !== artifactRequest) return;
        artifactItems = append ? [...artifactItems, ...(page.items || [])] : (page.items || []);
        artifactNext = page.next_cursor || null;
        artifactLoaded = true;
    }
    catch (e) {
        if (requestId === artifactRequest) toast(e.message, true);
    }
    finally {
        if (requestId === artifactRequest) {
            artifactLoading = false;
            if (category === 'artifacts') renderLibrary();
        }
    }
}
function formatBytes(bytes) {
    const value = Number(bytes);
    if (!Number.isFinite(value) || value < 0) return 'size unavailable';
    if (value < 1024) return `${value} B`;
    const units = ['KiB', 'MiB', 'GiB', 'TiB'];
    let size = value / 1024, index = 0;
    while (size >= 1024 && index < units.length - 1) { size /= 1024; index++; }
    return `${size.toFixed(size < 10 ? 1 : 0)} ${units[index]}`;
}
function renderNodes() {
    if (!state || dragging)
        return;
    const previousCards = new Map([...nodes.children].map(c => [c.id, c]));
    layoutDefaults();
    for (const n of state.instances) {
        const p = positions[n.id], d = n.definition, r = n.runtime;
        const existing = previousCards.get('node-' + n.id);
        previousCards.delete('node-' + n.id);
        const incoming = state.edges.filter(e => e.target === n.id);
        const inputPreviews = incoming.map(e => upstreamPreview(state.instances, e));
        const cardKey = JSON.stringify([inputPreviews, currentScope()?.owner, n.position, n.definition, n.bindings, n.runtime, n.history.length, state.edges.filter(e => e.target === n.id), pending, standardWidgets(state.widgets), !n.runtime.outputs?.some(o => o['application/vnd.jupyter.widget-view+json'] && state.widgets?.[o['application/vnd.jupyter.widget-view+json'].model_id]?._esm) && state.busy]);
        if (existing?.dataset.renderKey === cardKey) {
            existing.classList.toggle('selected', selectedIds.has(n.id));
            existing.style.left = p.x + 'px';
            existing.style.top = p.y + 'px';
            existing.querySelectorAll('.node-run,.port-input-control').forEach(e => e.disabled = state.busy || (e.classList.contains('node-run') && ['blocked', 'disabled'].includes(r.status)));
            continue;
        }
        const card = el('article', 'node' + (selectedIds.has(n.id) ? ' selected' : ''));
        card.id = 'node-' + n.id;
        card.dataset.renderKey = cardKey;
        card.dataset.status = r.status;
        card.dataset.kind = visualKind(d);
        card.style.left = p.x + 'px';
        card.style.top = p.y + 'px';
        const size = nodeSizes[n.id] || { width: CARD_WIDTH, height: null };
        card.style.width = `${size.width}px`;
        if (size.height) { card.style.height = `${size.height}px`; card.classList.add('resized'); }
        const head = el('div', 'node-header');
        const mark = el('span', 'role-mark');
        mark.append(icon(roleIcon(visualKind(d))));
        const status = ['running', 'error', 'stale', 'blocked', 'disabled'].includes(r.status) || r.historical ? el('span', 'node-status') : null;
        if (status)
            status.append(el('span', 'status-dot ' + (r.historical ? 'historical' : r.status)), el('span', '', r.historical ? 'historical' : r.status));
        const heading = el('div', 'node-heading');
        const title = el('strong', '', displayFunctionName(n.function));
        title.title = n.function;
        heading.append(title);
        head.append(mark, heading);
        if (status) head.append(status);
        const quick = el('div', 'node-quick');
        const displayName = displayFunctionName(n.function);
        const run = iconButton(el('button', 'node-run'), 'play', 'Run ' + displayName);
        run.title = 'Run ' + displayName;
        run.disabled = state.busy || ['blocked', 'disabled'].includes(r.status);
        run.addEventListener('pointerdown', e => e.stopPropagation());
        run.addEventListener('click', e => {
            e.stopPropagation();
            safeAction('run', { id: n.id, parallel });
        });
        if (d.kind === 'group' || d.kind === 'meta') {
            const openLabel = d.kind === 'meta' ? 'Open model graph for ' + displayName : 'Open ' + d.kind;
            const open = iconButton(el('button', 'node-open'), d.kind === 'meta' ? 'metablock' : 'arrow', openLabel);
            open.title = openLabel;
            open.onclick = e => {
                e.stopPropagation();
                openNested(n);
            };
            quick.append(open);
        }
        if (d.kind !== 'boundary') quick.append(run);
        if (d.kind !== 'meta') {
            const inspect = iconButton(el('button'), 'code', 'Open code for ' + displayName);
            inspect.onclick = e => { e.stopPropagation(); openBlockCode(n.id); };
            quick.append(inspect);
        }
        if (d.kind !== 'boundary') {
            const remove = iconButton(el('button', 'danger'), 'trash', 'Delete ' + displayName);
            remove.disabled = state.busy;
            remove.onclick = e => { e.stopPropagation(); if (confirm('Delete this instance and disconnect its outgoing links?')) safeAction('edit/delete', {id: n.id}).then(() => select(null)); };
            quick.append(remove);
        }
        head.append(quick);
        card.append(head);
        head.addEventListener('pointerdown', e => {
            if (e.button !== 0 || e.target.closest('button') || tool === 'pan')
                return;
            e.stopPropagation();
            if (e.shiftKey) return;
            if (!selectedIds.has(n.id)) select(n.id, false);
            const ids = selectedIds.has(n.id) ? [...selectedIds] : [n.id];
            const origins = Object.fromEntries(ids.map(id => [id, { ...positions[id] }]));
            gesture = { kind: 'nodes', ids, x: e.clientX, y: e.clientY, origins, moved: false };
            dragging = true;
            head.setPointerCapture(e.pointerId);
        });
        card.addEventListener('click', e => {
            if (tool !== 'pan' && !e.target.closest('input,button,select,textarea,.node-result')) {
                if (e.shiftKey) select(n.id, true, true);
                else if (!selectedIds.has(n.id)) select(n.id);
            }
        });
        card.addEventListener('dblclick', e => {
            if (!e.target.closest('.node-header')) return;
            if (['group', 'meta'].includes(d.kind)) openNested(n);
            else openBlockCode(n.id);
        });
        const body = el('div', 'node-body');
        for (let index = 0; index < Math.max(1, d.inputs.length, d.outputs.length); index++) {
            const row = el('div', 'port-row');
            const input = d.inputs[index], output = d.outputs[index];
            const left = el('div', 'port input'), right = el('div', 'port output');
            if (input) {
                const inputName = el('span', 'port-name', input.name);
                inputName.title = input.name;
                inputName.setAttribute('aria-label', `Input ${input.name}`);
                left.append(makeHandle(n, 'in', input.name), inputName, inlineInput(n, input));
                const linked = incoming.find(e => e.input === input.name);
                const hint = linked ? upstreamPreview(state.instances, linked) || 'connected' : n.bindings[input.name] ?? input.default ?? 'unbound';
                left.title = `${input.name}: ${input.annotation || '?'} = ${hint}`;
            }
            if (output) {
                const value = r.ports?.[index];
                const type = value?.type || output.annotation || '?';
                const preview = value?.text;
                const shortType = String(type).split('.').pop();
                const table = value?.table;
                const summary = value?.shape
                    ? `${shortType}·${value.shape.join('×')}`
                    : table
                        ? `${shortType}·${table.total_rows ?? table.rows?.length ?? 0}×${table.columns?.length ?? 0}`
                        : null;
                const qualifiedType = typeof preview === 'string'
                    && /^(?:builtins|torch|numpy|pandas|graphimo_models)(?:\.[A-Za-z_]\w*)+$/.test(preview);
                // Prefer the live value in the canvas. Port names and backend
                // expressions remain available on hover for diagnostics.
                const hasValuePreview = Boolean(value?.summary || summary || (preview && preview !== type && !qualifiedType));
                const notRun = d.kind === 'group' && r.status === 'idle' && !hasValuePreview;
                const label = value?.summary || summary || (preview && preview !== type && !qualifiedType ? preview : notRun ? 'not run' : shortType || output.name);
                const valueLabel = el('span', 'port-value', label);
                const detail = notRun
                    ? `Run ${displayFunctionName(n.function)} to compute ${output.name}`
                    : String(value?.summary || preview || label);
                valueLabel.title = detail;
                valueLabel.dataset.tooltip = detail;
                valueLabel.setAttribute('aria-label', detail);
                right.append(valueLabel, makeHandle(n, 'out', output.name, index));
                right.title = `${type} · ${output.name}${preview ? ` = ${preview}` : ''}`;
            }
            row.append(left, right);
            body.append(row);
        }
        card.append(body);
        const hasGroupValue = Boolean(r.outputs?.length || r.ports?.some(port =>
            port?.summary || port?.shape || port?.table || (port?.text && !/^(?:builtins|torch|numpy|pandas|graphimo_models)(?:\.[A-Za-z_]\w*)+$/.test(port.text))));
        if (d.kind === 'group' && r.status === 'idle' && d.outputs?.length && !hasGroupValue) {
            const empty = el('div', 'group-empty-state');
            const mark = el('span', 'group-empty-icon');
            mark.append(icon('play'));
            const copy = el('div', 'group-empty-copy');
            copy.append(el('strong', '', 'Ready to run'), el('span', '', 'Run this Group to calculate its outputs.'));
            const count = el('small', '', `${d.inputs.length} input${d.inputs.length === 1 ? '' : 's'} · ${d.outputs.length} output${d.outputs.length === 1 ? '' : 's'}`);
            empty.append(mark, copy, count);
            card.append(empty);
        }
        if (r.outputs?.length || r.ports?.some(p => p.shape || p.table) || r.reason) {
            const outputWrap = el('div', 'node-output-wrap');
            const result = el('div', 'node-result');
            const expand = iconButton(el('button', 'node-expand'), 'fit', 'Open full output');
            expand.onclick = e => {
                e.stopPropagation();
                openResult(n);
            };
            renderOutputs(result, n);
            const cue = el('div', 'node-output-cue');
            cue.append(el('span', '', 'Scroll to explore'), expand);
            outputWrap.append(result, cue);
            card.append(outputWrap);
            // The preview has a fixed viewport. Show the scroll/expand cue only
            // when content actually extends beyond it; measure after insertion.
            requestAnimationFrame(() => {
                if (result.isConnected)
                    outputWrap.classList.toggle('has-overflow', result.scrollHeight > result.clientHeight + 2);
            });
        }
        const resize = el('button', 'node-resize');
        resize.type = 'button';
        resize.setAttribute('aria-label', `Resize ${displayName}`);
        resize.title = 'Resize block';
        resize.addEventListener('pointerdown', e => {
            if (e.button !== 0) return;
            e.preventDefault(); e.stopPropagation(); select(n.id, false);
            gesture = { kind: 'resize', id: n.id, x: e.clientX, y: e.clientY, origin: { width: size.width, height: size.height || card.offsetHeight }, moved: false };
            resize.setPointerCapture(e.pointerId);
        });
        card.append(resize);
        if (existing)
            existing.replaceWith(card);
        else
            nodes.append(card);
    }
    for (const c of previousCards.values())
        c.remove();
    requestAnimationFrame(drawEdges);
}
function updateGroupSelectionControl() {
    const control = $('group-selection');
    const hint = $('group-selection-hint');
    const nested = Boolean(currentScope());
    const enough = selectedIds.size >= 2;
    const busy = Boolean(state?.busy);
    control.disabled = !enough || nested || busy;
    hint.textContent = busy
        ? 'Wait for the current run to finish.'
        : nested
            ? 'Return to the root graph to create a Group from a selection.'
            : 'Select at least two blocks first.';
    hint.classList.toggle('hidden', enough && !nested && !busy);
}
function select(id, render = true, additive = false) {
    if (additive) {
        if (selectedIds.has(id)) selectedIds.delete(id);
        else if (id) selectedIds.add(id);
    } else {
        selectedIds = new Set(id ? [id] : []);
    }
    selected = selectedIds.values().next().value || null;
    updateGroupSelectionControl();
    if (!selected && drawer === 'inspector') showDrawer(null);
    lastInspector = '';
    if (render)
        renderNodes();
    else
        for (const c of nodes.children)
            c.classList.toggle('selected', selectedIds.has(c.id.slice(5)));
    if (drawer === 'inspector') renderInspector(true);
}
function button(text, handler, disabled = false, cls = '') {
    const b = el('button', cls, text);
    b.disabled = disabled;
    b.addEventListener('click', handler);
    return b;
}
function importedModuleSourceDetails(n) {
    const details = el('details', 'imported-module-details');
    const summary = el('summary', 'imported-module-summary', 'Show full module source');
    const source = el('pre', 'imported-code-source imported-module-source', 'Expand to load the module source.');
    source.setAttribute('aria-label', `Full Python module source for ${n.function}`);
    details.append(summary, source);
    let loading = false, loaded = false;
    details.addEventListener('toggle', async () => {
        if (!details.open || loading || loaded) return;
        loading = true;
        source.textContent = 'Loading module source…';
        try {
            const result = await request('source/module', {
                id: n.id,
                ...(currentScope() ? { scope: currentScope().path } : {}),
            });
            source.textContent = result.source;
            summary.textContent = `Full module · ${result.source_path}`;
            details.dataset.entry = result.entry;
            loaded = true;
        }
        catch (error) {
            source.textContent = error.message || 'Could not load module source.';
        }
        finally {
            loading = false;
        }
    });
    return details;
}
function renderInspector(force = false) {
    const n = state?.instances.find(x => x.id === (codeTarget || selected));
    if (drawer !== 'inspector') return;
    if (!n) { showDrawer(null); return; }
    if (!force && $('inspector-content').contains(document.activeElement) && document.activeElement.matches('textarea'))
        return;
    const key = JSON.stringify([n.id, n.function, n.definition.source, n.runtime.status, state.busy]);
    if (!force && key === lastInspector)
        return;
    lastInspector = key;
    $('inspector-title').textContent = 'Code';
    const c = $('inspector-content');
    c.replaceChildren();
    if (n.definition.kind === 'boundary') {
        c.append(el('p', 'hint code-message', 'Group boundary code is defined by the group interface.'));
        return;
    }
    if (n.definition.kind === 'meta') {
        c.append(el('p', 'hint code-message', 'This PyTorch block is authored as a layer graph. Edit its layers in the model graph; the Python module is generated from that graph.'));
        c.append(button('Open PyTorch layer graph', () => openNested(n), state.busy, 'primary'));
        return;
    }
    if (n.definition.imported) {
        if (n.definition.kind === 'group' && n.definition.source) {
            const copyMessage = n.definition.editable_copy
                ? `Project-local Group copy from ${n.definition.source_path || 'an imported module'}. The original module is unchanged.`
                : `This Group comes from ${n.definition.source_path || 'an imported module'}. Create a project-local copy to edit it without changing the original.`;
            c.append(el('p', 'hint code-message', copyMessage));
            const source = el('pre', 'imported-code-source', n.definition.source);
            source.setAttribute('aria-label', `Python source for ${n.function}`);
            c.append(source);
            c.append(importedModuleSourceDetails(n));
            if (!n.definition.editable_copy) {
                c.append(button('Create editable copy', async () => {
                    try {
                        codeTarget = n.id;
                        await action('edit/fork', { id: n.id });
                        renderInspector(true);
                    } catch { /* action already reports the diagnostic */ }
                }, state.busy, 'primary'));
            }
            c.append(button('Open group', () => openNested(n), false, 'primary'));
            return;
        }
        if (!n.definition.editable_copy) {
            c.append(el('p', 'hint code-message', `This block is defined in ${n.definition.source_path || 'an imported module'}. Create a project-local copy to edit it without changing the original.`));
            c.append(importedModuleSourceDetails(n));
            c.append(button('Create editable copy', async () => {
                try {
                    codeTarget = n.id;
                    await action('edit/fork', { id: n.id });
                    renderInspector(true);
                } catch { /* action already reports the diagnostic */ }
            }, state.busy, 'primary'));
            return;
        }
    }
    if (n.definition.imported)
        c.append(importedModuleSourceDetails(n));
    const source = n.definition.source.startsWith('# graphimo:node') ? n.definition.source : '# graphimo:node\n' + n.definition.source;
    const sourceFunctionName = n.definition.imported ? (n.definition.entry || n.function) : n.function;
    const functionLabel = el('div', 'code-function-label', displayFunctionName(n.function));
    functionLabel.title = sourceFunctionName;
    const wrapButton = el('button', 'code-wrap-toggle', 'Wrap');
    wrapButton.setAttribute('aria-pressed', 'true');
    functionLabel.append(wrapButton);
    const shell = el('div', 'code-editor-shell');
    shell.classList.add('wrapped');
    const gutter = el('div', 'code-line-numbers');
    const highlight = el('div', 'code-highlight');
    const editor = el('textarea', 'block-code-editor');
    const paintCode = () => {
        const source = editor.value;
        const context = document.createElement('canvas').getContext('2d');
        context.font = getComputedStyle(editor).font;
        const charWidth = Math.max(1, context.measureText('M').width);
        const columns = Math.max(1, Math.floor((editor.clientWidth - 28) / charWidth));
        const numbers = [];
        for (const [index, line] of source.split('\n').entries()) {
            const visualRows = shell.classList.contains('wrapped') ? Math.max(1, Math.ceil(line.length / columns)) : 1;
            numbers.push(String(index + 1));
            for (let row = 1; row < visualRows; row++) numbers.push('');
        }
        gutter.textContent = numbers.join('\n');
        highlight.innerHTML = highlightPython(source) + (source.endsWith('\n') ? ' ' : '');
    };
    const syncCodeScroll = () => {
        highlight.style.transform = `translate(${-editor.scrollLeft}px, ${-editor.scrollTop}px)`;
        gutter.scrollTop = editor.scrollTop;
    };
    editor.setAttribute('aria-label', 'Python code for ' + n.function);
    editor.spellcheck = false;
    editor.disabled = state.busy;
    editor.value = source;
    editor.wrap = 'soft';
    editor.addEventListener('scroll', syncCodeScroll, { passive: true });
    wrapButton.addEventListener('click', () => {
        const wrapped = shell.classList.toggle('wrapped');
        wrapButton.setAttribute('aria-pressed', String(wrapped));
        editor.wrap = wrapped ? 'soft' : 'off';
        paintCode();
        syncCodeScroll();
    });
    codeSaved = source;
    $('code-status').textContent = 'Saved';
    $('code-run').disabled = state.busy || ['blocked', 'disabled'].includes(n.runtime.status);
    editor.addEventListener('input', () => {
        paintCode();
        $('code-status').textContent = 'Unsaved';
        if (codeSaveTimer) clearTimeout(codeSaveTimer);
        codeSaveTimer = setTimeout(() => { codeSaveTimer = null; void saveBlockCode(); }, 600);
    });
    editor.addEventListener('blur', () => {
        if (codeSaveTimer) {
            clearTimeout(codeSaveTimer);
            codeSaveTimer = null;
            void saveBlockCode();
        }
    });
    editor.addEventListener('keydown', e => {
        if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') {
            e.preventDefault();
            if (codeSaveTimer) clearTimeout(codeSaveTimer);
            codeSaveTimer = null;
            void saveBlockCode();
        }
        if (e.key === 'Tab') {
            e.preventDefault();
            const start = editor.selectionStart, end = editor.selectionEnd;
            editor.setRangeText('    ', start, end, 'end');
            editor.dispatchEvent(new Event('input', { bubbles: true }));
        }
    });
    const status = el('div', 'code-editor-status', 'Ln 1, Col 1 · Python · 4 spaces');
    const updateCursorStatus = () => {
        const before = editor.value.slice(0, editor.selectionStart);
        const lines = before.split('\n');
        status.textContent = `Ln ${lines.length}, Col ${lines.at(-1).length + 1} · Python · 4 spaces`;
    };
    editor.addEventListener('keyup', updateCursorStatus);
    editor.addEventListener('click', updateCursorStatus);
    editor.addEventListener('input', updateCursorStatus);
    shell.append(gutter, highlight, editor);
    c.append(functionLabel, shell, status);
    paintCode();
    syncCodeScroll();
}

function highlightPython(source) {
    const escape = value => value.replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
    const token = /(#.*$|"""[\s\S]*?"""|'''[\s\S]*?'''|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|@[A-Za-z_]\w*|\b(?:async|await|and|as|assert|break|class|continue|def|del|elif|else|except|finally|for|from|global|if|import|in|is|lambda|nonlocal|not|or|pass|raise|return|try|while|with|yield|True|False|None)\b|\b\d+(?:\.\d+)?\b)/gm;
    let html = '', last = 0, match;
    while ((match = token.exec(source))) {
        html += escape(source.slice(last, match.index));
        const value = match[0];
        const kind = value.startsWith('#') ? 'comment' : value.startsWith('"') || value.startsWith("'") ? 'string' : value.startsWith('@') ? 'decorator' : /^\d/.test(value) ? 'number' : 'keyword';
        html += `<span class="syntax-${kind}">${escape(value)}</span>`;
        last = token.lastIndex;
    }
    return html + escape(source.slice(last));
}

async function saveBlockCode() {
    const editor = $('inspector-content').querySelector('.block-code-editor');
    const n = state?.instances.find(x => x.id === codeTarget);
    if (!editor || !n || editor.value === codeSaved) return;
    const generation = ++codeSaveGeneration;
    const source = editor.value;
    $('code-status').textContent = 'Saving…';
    try {
        await action('edit/function', { name: n.function, instance_id: n.id, source });
        if (generation !== codeSaveGeneration) return;
        codeSaved = source;
        $('code-status').textContent = 'Saved';
    }
    catch (error) {
        if (generation === codeSaveGeneration) {
            $('code-status').textContent = 'Error';
            toast('Could not save block code: ' + error.message, true);
        }
    }
}

async function openBlockCode(id) {
    const n = state?.instances.find(x => x.id === id);
    if (!n) return;
    if (n.definition.kind === 'meta') {
        await openNested(n);
        return;
    }
    selected = id;
    selectedIds = new Set([id]);
    codeTarget = id;
    lastInspector = '';
    showDrawer('inspector');

    // Opening source is an explicit request to edit this block. Imported
    // Python nodes get a project-local copy first; their package/module source
    // remains untouched and the copied function is immediately editable.
    if (n.definition.imported && n.definition.kind === 'node' && !n.definition.editable_copy) {
        $('inspector-content').replaceChildren(el('p', 'hint code-message', 'Preparing a local editable copy…'));
        try {
            await action('edit/fork', { id });
        } catch {
            return;
        }
    }

    renderNodes();
    renderInspector(true);
    const editor = $('inspector-content').querySelector('.block-code-editor');
    if (editor) {
        editor.focus();
        requestAnimationFrame(() => {
            editor.scrollLeft = 0;
            editor.scrollTop = 0;
            editor.dispatchEvent(new Event('scroll'));
        });
    }
}
async function placeControl(label, expression) {
    if (!state || state.busy) return;
    const slug = label.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '');
    const name = `${slug}_${Date.now().toString(36)}`;
    const block = `# graphimo:node\ndef ${name}():\n    import ipywidgets as w\n    return ${expression}\n\n\n`;
    const source = state.source || '';
    const marker = currentScope() ? source.indexOf('# graphimo:group') : source.search(/^if __name__\s*==/m);
    if (marker < 0) {
        toast('Cannot place a control in this scope.', true);
        return;
    }
    const point = local((innerWidth - (drawer ? $(drawer).offsetWidth : 0)) / 2, innerHeight / 2);
    showDrawer(null);
    try {
        await action('edit/source', { source: source.slice(0, marker) + block + source.slice(marker) });
        const result = await action('edit/add', { function: name, x: point.x, y: point.y });
        select(result.id);
    }
    catch {
        // action() already reports the service error to the user.
    }
}
function renderLibrary() {
    const q = $('search').value.toLowerCase(), list = $('components');
    if (renderedLibraryCategory !== category) {
        list.scrollTop = 0;
        renderedLibraryCategory = category;
    }
    list.replaceChildren();
    if (category === 'artifacts') {
        if (!artifactLoaded && !artifactLoading) void loadArtifactPage();
        list.append(el('div', 'artifact-section-title', 'Artifacts'));
        const refreshArtifacts = button(artifactLoading ? 'Loading…' : 'Refresh artifacts', () => loadArtifactPage(false), artifactLoading, 'artifact-refresh');
        list.append(refreshArtifacts);
        const matchingArtifacts = artifactItems.filter(item => `${item.artifact_id} ${item.kind}`.toLowerCase().includes(q));
        for (const artifact of matchingArtifacts) {
            const card = el('div', 'artifact-record');
            const fullId = artifact.artifact_id || 'Unknown artifact';
            const visibleId = fullId.length > 24 ? `${fullId.slice(0, 12)}…${fullId.slice(-8)}` : fullId;
            const id = el('div', 'artifact-id', visibleId);
            id.title = fullId;
            id.setAttribute('aria-label', `Artifact ID ${fullId}`);
            id.tabIndex = 0;
            const pins = Array.isArray(artifact.pins) && artifact.pins.length ? ' · pinned' : '';
            const detail = el('small', '', `${artifact.kind || 'artifact'} · ${formatBytes(artifact.size_bytes)}${pins}`);
            const created = artifact.created_unix ? new Date(artifact.created_unix * 1000).toLocaleString() : 'Date unavailable';
            card.append(id, detail, el('small', '', created));
            list.append(card);
        }
        if (artifactLoading && !artifactItems.length) list.append(el('p', 'hint', 'Loading artifacts…'));
        else if (!matchingArtifacts.length) list.append(el('p', 'hint', q ? 'No matching artifacts' : 'No stored artifacts yet.'));
        if (artifactNext) list.append(button(artifactLoading ? 'Loading…' : 'Load more artifacts', () => loadArtifactPage(true), artifactLoading, 'artifact-more'));
        list.append(el('div', 'artifact-section-title', 'Run snapshots'));
        const items = (state?.instances || []).filter(n => n.history.length && `${n.function} ${displayFunctionName(n.function)}`.toLowerCase().includes(q));
        for (const n of items) {
            const entry = el('div', 'artifact-entry');
            const expanded = artifactExpanded === n.id;
            const displayName = displayFunctionName(n.function);
            const b = button(`${displayName} · ${n.history.length} snapshots`, () => {
                artifactExpanded = expanded ? null : n.id;
                renderLibrary();
            }, false, 'component');
            b.setAttribute('aria-expanded', String(expanded));
            b.prepend(icon('history'));
            entry.append(b);
            if (expanded) {
                for (const snapshot of [...n.history].reverse()) {
                    const when = snapshot.at ? new Date(snapshot.at * 1000).toLocaleString() : 'Unknown time';
                    const duration = Number.isFinite(snapshot.seconds) ? ` · ${snapshot.seconds.toFixed(2)}s` : '';
                    const count = (snapshot.ports || []).length;
                    const outputs = ` · ${count} output${count === 1 ? '' : 's'}`;
                    const restore = snapshot.restorable ? '' : ' · preview only';
                    const run = snapshot.id ? `Run ${snapshot.id.slice(0, 8)} · ` : '';
                    const item = button(`${run}${when}${outputs}${duration}${restore}`, () => openSnapshotPreview(n, snapshot), false, 'artifact-snapshot');
                    item.setAttribute('aria-label', `Open snapshot ${displayName} ${when}`);
                    item.title = `${snapshot.id || 'Snapshot'} · ${snapshot.reason || `${displayName} · ${when}`}`;
                    entry.append(item);
                }
            }
            list.append(entry);
        }
        if (!items.length) list.append(el('p', 'hint', 'Run a block to create result snapshots.'));
        return;
    }
    if (category === 'presets') {
        ensurePresetCatalog();
        list.append(el('p', 'hint', 'Reusable groups and ready-to-run example pipelines.'));
        for (const preset of presetCatalog || []) {
            if (!(preset.name + ' ' + preset.description + ' ' + preset.requirements).toLowerCase().includes(q)) continue;
            const card = el('div', 'preset-card');
            card.append(el('strong', '', preset.name), el('small', 'preset-description', preset.description), el('small', 'preset-requirements', preset.requirements));
            const add = button('Insert pipeline', async () => {
                add.disabled = true;
                try {
                    const result = await request('presets/install', { id: preset.id });
                    await refresh(true);
                    showDrawer(null);
                    if (result.ids?.[0]) select(result.ids[0]);
                    toast(`${preset.name} added to the canvas`);
                } catch (e) { toast(e.message, true); }
                finally { add.disabled = false; }
            }, state?.busy || !!currentScope(), 'preset-install');
            if (currentScope()) add.title = 'Example pipelines can be inserted from the project root.';
            add.prepend(icon('plus'));
            card.append(add);
            list.append(card);
        }
        if (presetCatalogLoading && !presetCatalog?.length) list.append(el('p', 'hint', 'Loading presets…'));
        for (const d of state?.definitions || []) {
            if (d.kind !== 'group' || !d.name.toLowerCase().includes(q)) continue;
            const b = el('button', 'component');
            b.append(icon(roleIcon(visualKind(d))), el('span', '', d.name), icon('plus', 'component-add'));
            b.setAttribute('aria-label', `Add ${d.name}`);
            b.title = d.diagnostic || d.source;
            b.disabled = state.busy;
            b.addEventListener('click', async () => {
                const p = local((innerWidth - (drawer ? $(drawer).offsetWidth : 0)) / 2, innerHeight / 2);
                showDrawer(null);
                try {
                    const r = await action('edit/add', { function: d.name, x: p.x, y: p.y });
                    select(r.id);
                }
                catch {
                }
            });
            list.append(b);
        }
        return;
    }
    if (category === 'controls') {
        for (const [label, expression] of Object.entries({
            Slider: 'w.FloatSlider(value=0.5, min=0, max=1)',
            'Range Slider': 'w.IntRangeSlider(value=(25, 75), min=0, max=100, description="Range")',
            'Number Input': 'w.IntText(value=0, description="Number")',
            Select: 'w.Dropdown(options=["A", "B"])',
            Checkbox: 'w.Checkbox(value=True)',
            'Text Input': 'w.Text(value="")',
            'Run Trigger': 'w.Button(description="Run", button_style="primary")',
        })) {
            if (!label.toLowerCase().includes(q)) continue;
            const b = button(label, () => placeControl(label, expression), state?.busy, 'component');
            b.setAttribute('aria-label', `Place control · ${label}`);
            b.title = `Place ${label} control`;
            b.prepend(icon('control'));
            list.append(b);
        }
    }
    if (category === 'meta') {
        ensureAddonCatalog();
        for (const dialect of addonCatalog || []) {
            if (!dialect.title.toLowerCase().includes(q) && !dialect.id.toLowerCase().includes(q)) continue;
            const b = button(`Create ${dialect.title}`, () => createMeta(dialect.id), state?.busy, 'component');
            b.prepend(icon('metablock'));
            b.title = `${dialect.id} · ${dialect.templates.join(', ')}`;
            list.append(b);
        }
        if ((addonCatalog || []).some(d => d.id === 'pytorch.model') && 'import state'.includes(q)) {
            const importState = button('Import MetaBlock state', async () => {
                const input = document.createElement('input');
                input.type = 'file'; input.accept = '.json,application/json';
                input.onchange = async () => {
                    const file = input.files?.[0]; if (!file) return;
                    if (file.size > 1024 * 1024) { toast('MetaBlock state must be at most 1 MiB', true); return; }
                    try {
                        const text = await file.text();
                        const data = JSON.parse(text);
                        const rawName = data?.state?.metadata?.name || data?.metadata?.name || file.name.replace(/\.json$/i, '');
                        const name = String(rawName).normalize('NFKD').replace(/[^a-zA-Z0-9_]+/g, '_').replace(/^\d/, '_$&').slice(0, 60) || 'ImportedModel';
                        const created = await request('meta/create', { dialect: 'pytorch.model', name, options: { semantic_state_json: text }, parent: currentScope()?.path });
                        await refresh(true); showDrawer(null); if (created.instance) select(created.instance);
                        toast('MetaBlock state imported');
                    } catch (e) { toast(e.message, true); }
                };
                input.click();
            }, state?.busy, 'component');
            importState.prepend(icon('import'));
            list.append(importState);
        }
    }
    for (const d of state?.definitions || []) {
        const kind = d.kind === 'group' ? 'presets' : d.kind === 'meta' ? 'meta' : isControl(d) ? 'controls' : 'nodes';
        if (kind !== category) continue;
        if (!d.name.toLowerCase().includes(q))
            continue;
        const b = el('button', 'component');
        b.append(icon(roleIcon(visualKind(d))), el('span', '', d.name), icon('plus', 'component-add'));
        b.setAttribute('aria-label', `Add ${d.name}`);
        b.title = d.diagnostic || d.source;
        b.disabled = state.busy;
        b.addEventListener('click', async () => {
            const p = local((innerWidth - (drawer ? $(drawer).offsetWidth : 0)) / 2, innerHeight / 2);
            showDrawer(null);
            try {
                const r = await action('edit/add', { function: d.name, x: p.x, y: p.y });
                select(r.id);
            }
            catch {
            }
        });
        list.append(b);
    }
    if (!list.childElementCount) list.append(el('p', 'hint', q ? 'No matching components' : 'No components in this category yet.'));
}
async function refresh(force = false) {
    if (updating) {
        if (!force)
            return;
        while (updating)
            await new Promise(r => setTimeout(r, 25));
    }
    updating = true;
    try {
        const prev = state, scope = currentScope();
        state = scope ? await request('group/view', { scope: scope.path, owner: scope.owner }) : await request('state');
        const nextViewportKey = 'graphimo-viewport:' + JSON.stringify([state.viewport_id || state.name, scope?.path || 'root']);
        if (viewportKey !== nextViewportKey) {
            viewportKey = nextViewportKey;
            initialFitPending = !restoreViewport(viewportKey);
        }
        $('project-name').textContent = state.name;
        $('undo').disabled = state.busy || !state.can_undo;
        $('redo').disabled = state.busy || !state.can_redo;
        $('project-menu-label').textContent = state.name;
        $('project-pill').classList.toggle('hidden', !scope);
        $('scope-back').classList.toggle('hidden', !scope);
        $('new-meta').disabled = state.busy;
        $('new-group').disabled = state.busy;
        $('run-all').replaceChildren(icon('play'), document.createTextNode(scope ? 'Run group' : 'Run graph'));
        renderGroupInterface();
        $('run-all').disabled = state.busy;
        $('stop').disabled = !state.busy;
        $('source-btn').disabled = state.busy;
        $('reload').disabled = state.busy;
        $('new-function').disabled = state.busy;
        $('reset').disabled = state.busy;
        if (state.notice && state.notice !== prev?.notice)
            toast(state.notice, true);
        const activeIds = new Set(state.instances.map(n => n.id));
        selectedIds = new Set([...selectedIds].filter(id => activeIds.has(id)));
        if (!activeIds.has(selected)) {
            selected = selectedIds.values().next().value || null;
            if (drawer === 'inspector') showDrawer(null);
        }
        updateGroupSelectionControl();
        const key = JSON.stringify([scope?.path, state.revision, state.busy, state.instances.map(n => [n.id, n.runtime, n.position, n.history.length]), state.edges, standardWidgets(state.widgets)]);
        syncCustomWidgets(state.widgets, state.busy);
        if (customPending)
            return;
        if ((force || key !== lastGraph) && !dragging && gesture?.kind !== 'resize' && !(!force && document.activeElement?.matches('input,textarea,select') && document.activeElement?.closest('.node-result,.port-input-control,#group-interface,.result-dialog'))) {
            lastGraph = key;
            renderNodes();
            if (initialFitPending) {
                initialFitPending = false;
                const fitKey = viewportKey;
                requestAnimationFrame(() => {
                    if (fitKey !== viewportKey) return;
                    fit();
                    saveViewport();
                });
            }
            renderInspector();
            if (resultId && $('result-dialog').open)
                renderResultDialog();
        }
        if (force || state.revision !== lastRev || state.busy !== prev?.busy) {
            lastRev = state.revision;
            renderLibrary();
        }
        renderLogs();
    }
    catch (e) {
        toast(e.message, true);
    }
    finally {
        updating = false;
    }
}
function renderLogs() {
    const allLogs = state?.logs || [];
    const runKinds = new Set(['run_start', 'run_end', 'run_error', 'node_start', 'node_end', 'node_error']);
    const visibleLogs = logMode === 'runs' ? allLogs.filter(l => runKinds.has(l.kind)) : allLogs;
    if (logMode === 'events') {
        const eventLabels = {
            run_start: 'Run started', run_end: 'Run completed', run_error: 'Run failed',
            node_start: 'Block started', node_end: 'Block completed', node_error: 'Block failed',
            stdout: 'stdout', stderr: 'stderr', 'application.action.completed': 'Action completed',
        };
        const eventText = visibleLogs.length ? visibleLogs.map(item => {
            const time = item.at ? new Date(item.at * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '';
            const actorName = state.instances.find(n => n.id === item.node)?.function;
            const actor = actorName ? displayFunctionName(actorName) : item.node === 'system' ? 'Graphimo' : item.node || 'Runtime';
            const kind = String(item.kind || item.type || 'event');
            const label = eventLabels[kind] || kind.replace(/[._-]+/g, ' ');
            let detail = item.action || item.text || item.message || item.error || '';
            if (typeof detail === 'string' && detail.toLowerCase().startsWith(label.toLowerCase()))
                detail = detail.slice(label.length).replace(/^[\s·:—-]+/, '');
            if (kind === 'node_start' && String(detail).trim().toLowerCase() === 'started')
                detail = '';
            const run = item.run_id && ['run_start', 'run_end', 'run_error'].includes(kind) ? ` · ${String(item.run_id).slice(0, 8)}` : '';
            return `${time ? `${time}  ` : ''}[${actor}] ${label}${detail ? ` · ${detail}` : ''}${run}`;
        }).join('\n') : 'No events recorded yet.';
        if ($('log-text').textContent !== eventText) {
            $('log-text').textContent = eventText;
            $('log-text').scrollTop = $('log-text').scrollHeight;
        }
        $('logs-filter-runs').setAttribute('aria-pressed', 'false');
        $('logs-filter-all').setAttribute('aria-pressed', 'false');
        $('logs-filter-events').setAttribute('aria-pressed', 'true');
        return;
    }
    const logs = visibleLogs.map(l => {
        const time = l.at ? new Date(l.at * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '';
        const stamp = time ? `${time}  ` : '';
        if (l.kind === 'run_start' || l.kind === 'run_end') return `\n──────── ${stamp}${l.text} · ${l.run_id || ''} ────────`;
        const functionName = state.instances.find(n => n.id === l.node)?.function;
        const name = functionName ? displayFunctionName(functionName) : l.node === 'system' ? 'Graphimo' : l.node;
        return `${stamp}[${name}] ${l.text}`;
    }).join('\n').trim();
    const logText = logs || (allLogs.length && logMode === 'runs' ? 'No run summary events yet. Choose All to inspect every event.' : 'No runs yet. Run a block or the graph to see execution logs here.');
    if ($('log-text').textContent !== logText) {
        $('log-text').textContent = logText;
        $('log-text').scrollTop = $('log-text').scrollHeight;
    }
    $('logs-filter-runs').setAttribute('aria-pressed', String(logMode === 'runs'));
    $('logs-filter-all').setAttribute('aria-pressed', String(logMode === 'all'));
    $('logs-filter-events').setAttribute('aria-pressed', 'false');
}
canvas.addEventListener('pointerdown', e => {
    if (e.target.closest('.node, .drawer, .popup-menu, button, input, textarea, select, dialog') || (e.button !== 0 && e.button !== 1)) return;
    e.preventDefault();
    if (tool === 'select' && e.button === 0) {
        const box = el('div', 'selection-marquee');
        document.body.append(box);
        gesture = { kind: 'marquee', x: e.clientX, y: e.clientY, additive: e.shiftKey, box, moved: false };
    } else {
        gesture = { kind: 'pan', x: e.clientX, y: e.clientY, origin: { ...pan }, moved: false };
        canvas.classList.add('panning');
    }
    canvas.setPointerCapture(e.pointerId);
});
window.addEventListener('pointermove', e => {
    if (pending) { wirePoint = { x: e.clientX, y: e.clientY }; drawEdges(); }
    if (!gesture)
        return;
    const dx = e.clientX - gesture.x, dy = e.clientY - gesture.y;
    if (Math.abs(dx) + Math.abs(dy) > 4)
        gesture.moved = true;
    if (gesture.kind === 'pan') {
        pan = { x: gesture.origin.x + dx, y: gesture.origin.y + dy };
        transform();
    }
    else if (gesture.kind === 'nodes') {
        for (const id of gesture.ids) {
            const origin = gesture.origins[id];
            const p = { x: origin.x + dx / zoom, y: origin.y + dy / zoom };
            positions[id] = p;
            const card = $('node-' + id);
            if (card) { card.style.left = p.x + 'px'; card.style.top = p.y + 'px'; }
        }
        drawEdges();
    }
    else if (gesture.kind === 'marquee') {
        const left = Math.min(gesture.x, e.clientX), top = Math.min(gesture.y, e.clientY);
        const width = Math.abs(e.clientX - gesture.x), height = Math.abs(e.clientY - gesture.y);
        Object.assign(gesture.box.style, { left: `${left}px`, top: `${top}px`, width: `${width}px`, height: `${height}px` });
    }
    else if (gesture.kind === 'resize') {
        const size = { width: Math.max(260, Math.min(1600, gesture.origin.width + dx / zoom)), height: Math.max(150, Math.min(1600, gesture.origin.height + dy / zoom)) };
        nodeSizes[gesture.id] = size;
        const card = $('node-' + gesture.id);
        if (card) {
            card.style.width = `${size.width}px`;
            card.style.height = `${size.height}px`;
            card.classList.add('resized');
            const outputWrap = card.querySelector('.node-output-wrap');
            const result = outputWrap?.querySelector('.node-result');
            if (outputWrap && result)
                outputWrap.classList.toggle('has-overflow', result.scrollHeight > result.clientHeight + 2);
            drawEdges();
        }
    }
});
window.addEventListener('pointerup', e => {
    if (!gesture)
        return;
    const g = gesture;
    gesture = null;
    canvas.classList.remove('panning');
    if (g.kind === 'nodes') {
        dragging = false;
        if (g.moved) {
            fitWithDrawer = false;
            void (async () => { for (const id of g.ids) await action('layout', { id, ...positions[id] }); })();
        }
        else
            renderNodes();
    }
    else if (g.kind === 'marquee') {
        g.box.remove();
        const rect = { left: Math.min(g.x, e.clientX), right: Math.max(g.x, e.clientX), top: Math.min(g.y, e.clientY), bottom: Math.max(g.y, e.clientY) };
        const next = g.additive ? new Set(selectedIds) : new Set();
        if (g.moved) for (const card of nodes.children) {
            const r = card.getBoundingClientRect();
            if (r.right >= rect.left && r.left <= rect.right && r.bottom >= rect.top && r.top <= rect.bottom) next.add(card.id.slice(5));
        }
        selectedIds = next;
        selected = selectedIds.values().next().value || null;
        updateGroupSelectionControl();
        renderNodes();
    }
    else if (g.kind === 'resize') {
        if (g.moved) {
            fitWithDrawer = false;
            safeAction('layout', { id: g.id, ...positions[g.id], ...nodeSizes[g.id] });
        } else renderNodes();
    }
    else if (!g.moved) {
        pending = null;
        select(null);
    }
    if (g.kind === 'pan' && g.moved) { fitWithDrawer = false; drawerCameraRestore = null; saveViewport(); }
});
window.addEventListener('pointercancel', () => {
    gesture?.box?.remove();
    gesture = null;
    dragging = false;
    canvas.classList.remove('panning');
});
canvas.addEventListener('wheel', e => {
    // Drawers are mounted inside #canvas. Let their lists/editors scroll
    // normally instead of treating those wheel events as canvas zoom.
    if (e.target.closest('.drawer, .popup-menu, .node-result, button, input, textarea, select'))
        return;
    e.preventDefault();
    const unit = e.deltaMode === WheelEvent.DOM_DELTA_LINE ? 16
        : e.deltaMode === WheelEvent.DOM_DELTA_PAGE ? innerHeight : 1;
    const delta = Math.max(-120, Math.min(120, e.deltaY * unit));
    const now = performance.now();
    if (now - wheelZoomBurst.at > 180)
        wheelZoomBurst = { at: now, total: 0, applied: 0 };
    wheelZoomBurst.at = now;
    wheelZoomBurst.total = Math.max(-.18, Math.min(.18, wheelZoomBurst.total - delta * .0007));
    const step = wheelZoomBurst.total - wheelZoomBurst.applied;
    wheelZoomBurst.applied = wheelZoomBurst.total;
    if (step) setZoom(zoom * Math.exp(step), e.clientX, e.clientY);
}, { passive: false });
window.addEventListener('resize', drawEdges);
$('search').addEventListener('input', renderLibrary);
$('refresh-library').onclick = () => refresh(true);
$('collapse-library').onclick = () => showDrawer(null);
$('select-tool').onclick = () => setTool('select');
$('pan-tool').onclick = () => setTool('pan');
$('add-tool').onclick = toggleLibrary;
$('close-inspector').onclick = () => showDrawer(null);
document.querySelectorAll('[data-category]').forEach(b => b.onclick = () => setCategory(b.dataset.category));
function showMenu(open) {
    $('more-menu').classList.toggle('hidden', !open);
    $('more-btn').setAttribute('aria-expanded', String(open));
}
$('more-btn').onclick = () => showMenu($('more-menu').classList.contains('hidden'));
document.addEventListener('pointerdown', e => {
    if (!e.target.closest('#more-menu,#more-btn')) showMenu(false);
});
$('more-menu').addEventListener('click', e => { if (e.target.closest('button')) showMenu(false); });
$('group-selection').onclick = () => void groupSelection();
canvas.addEventListener('contextmenu', e => {
    if (selectedIds.size >= 2 && !currentScope()) {
        e.preventDefault();
        updateGroupSelectionControl();
        showMenu(true);
    }
});
$('grid-toggle').onclick = () => {
    grid = !grid;
    canvas.classList.toggle('no-grid', !grid);
    $('grid-toggle').textContent = grid ? 'Hide grid' : 'Show grid';
    $('grid-toggle').setAttribute('aria-pressed', String(grid));
};
$('zoom-reset').onclick = () => setZoom(1);
$('undo').onclick = () => safeAction('edit/undo', {});
$('redo').onclick = () => safeAction('edit/redo', {});
const categoryIcons = {nodes: 'node_instance', controls: 'control', meta: 'metablock', presets: 'preset', artifacts: 'library'};
for (const tab of document.querySelectorAll('[data-category]')) tab.prepend(icon(categoryIcons[tab.dataset.category]));
const themes = ['system', 'light', 'dark'];
let theme = 'system';
try { theme = localStorage.getItem('graphimo-theme') || 'system'; } catch { /* browser storage may be disabled */ }
if (!themes.includes(theme)) theme = 'system';
function applyTheme() {
    document.documentElement.dataset.theme = theme;
    $('theme-toggle').textContent = 'Theme: ' + theme;
}
applyTheme();
$('theme-toggle').onclick = () => {
    theme = themes[(themes.indexOf(theme) + 1) % themes.length];
    try { localStorage.setItem('graphimo-theme', theme); } catch { /* theme still applies for this session */ }
    applyTheme();
};
for (const [id, glyph, label] of [
    ['select-tool','select','Select (V)'], ['pan-tool','hand','Pan (H)'], ['add-tool','plus','Add block (B)'],
    ['refresh-library','reload','Refresh library'], ['more-btn','more','More actions'],
    ['logs-btn','terminal','Logs'],
    ['run-all','play','Run graph'], ['stop','stop','Interrupt kernel'], ['collapse-library','close','Close library'], ['close-inspector','close','Close code'], ['code-run','play','Run block'],
    ['close-logs','close','Close logs'], ['close-source','close','Close code'], ['close-settings','close','Close settings'],
    ['result-close','close','Close output'], ['meta-close','close','Close MetaBlock'], ['meta-code-close','close','Close generated code']
]) iconButton($(id), glyph, label);
$('run-all').onclick = () => safeAction('run', { parallel });
$('stop').onclick = () => safeAction('interrupt', {});
$('reload').onclick = () => safeAction('reload', {});
 $('fit-menu').onclick = () => { showMenu(false); fit(!!drawer); };
$('logs-btn').onclick = () => showDrawer(drawer === 'logs' ? null : 'logs');
$('logs-filter-runs').onclick = () => { logMode = 'runs'; renderLogs(); };
$('logs-filter-all').onclick = () => { logMode = 'all'; renderLogs(); };
$('logs-filter-events').onclick = () => { logMode = 'events'; renderLogs(); };
$('logs-export').onclick = () => {
    const payload = { project: state?.name || 'Graphimo', exported_at: new Date().toISOString(), events: state?.logs || [] };
    const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = 'graphimo-logs.json';
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 0);
};
$('source-btn').onclick = () => openSource();
$('export-python').onclick = async () => {
    showMenu(false);
    try {
        await download('export/python', 'graphimo-python-project.zip');
        toast('Portable Python project downloaded.');
    }
    catch (e) { toast(e.message, true); }
};
$('code-run').onclick = () => codeTarget && safeAction('run', { id: codeTarget, parallel });
$('close-source').onclick = () => $('source-dialog').close();
$('panel-tab-code').onclick = $('logs-tab-code').onclick = () => {
    if (codeTarget) showDrawer('inspector');
};
$('panel-tab-logs').onclick = $('logs-tab-logs').onclick = () => showDrawer('logs');
$('close-inspector').onclick = $('close-logs').onclick = () => showDrawer(null);
$('save-source').onclick = async () => {
    try {
        await action('edit/source', { source: $('source-editor').value });
        $('source-dialog').close();
    }
    catch (e) {
        $('source-error').textContent = e.message;
    }
};
function openSource(newFn = false, template = null) {
    if (!state || $('source-dialog').open) return;
    let s = state.source;
    if (newFn) {
        const name = 'node_' + Date.now().toString(36);
        const block = template || `# graphimo:node\ndef ${name}(value: float = 1.0) -> float:\n    return value * 2\n\n\n`;
        const i = currentScope() ? s.indexOf('# graphimo:group') : s.search(/^if __name__\s*==/m);
        if (i < 0) { toast('Cannot locate the graph entry point.', true); return; }
        s = s.slice(0, i) + block + s.slice(i);
    }
    $('source-editor').value = s;
    $('source-error').textContent = '';
    showDrawer(null);
    $('source-dialog').show();
    $('source-editor').focus();
}
$('new-function').onclick = () => openSource(true);
$('settings').onclick = () => $('settings-dialog').showModal();
$('close-settings').onclick = () => $('settings-dialog').close();
$('parallel').onchange = e => {
    parallel = e.target.checked;
};
$('reset').onclick = () => {
    if (confirm('Reset the Python kernel?'))
        safeAction('reset', {});
    $('settings-dialog').close();
};
$('run-force').onclick = () => {
    safeAction('run', { force: true, parallel });
    $('settings-dialog').close();
};
window.addEventListener('keydown', e => {
    if (e.key === 'Escape') {
        if ($('source-dialog').open) { $('source-dialog').close(); return; }
        if (document.querySelector('dialog[open]')) return;
        pending = null;
        wirePoint = null;
        showMenu(false);
        showDrawer(null);
        select(null);
        return;
    }
    const editing = e.target.closest('input,textarea,select,[contenteditable]');
    if ((e.metaKey || e.ctrlKey) && !editing && !document.querySelector('dialog[open]')) {
        const key = e.key.toLowerCase();
        if (key === 'z') { e.preventDefault(); safeAction(e.shiftKey ? 'edit/redo' : 'edit/undo', {}); }
        else if (key === 'y') { e.preventDefault(); safeAction('edit/redo', {}); }
        return;
    }
    if (editing || document.querySelector('dialog[open]') || e.metaKey || e.ctrlKey || e.altKey) return;
    const key = e.key.toLowerCase();
    if (key === 'v') { e.preventDefault(); setTool('select'); }
    if (key === 'h') { e.preventDefault(); setTool('pan'); }
    if (key === 'a') { e.preventDefault(); toggleLibrary(); }
    if (key === 'b') { e.preventDefault(); toggleLibrary(); }
    if (key === 'enter' && selected && !e.target.closest('button,a,[role="button"],[role="link"]')) {
        e.preventDefault();
        const selectedNode = state?.instances.find(node => node.id === selected);
        if (selectedNode && ['group', 'meta'].includes(selectedNode.definition.kind))
            openNested(selectedNode);
        else
            openBlockCode(selected);
    }
    if (e.shiftKey && e.code === 'Digit1') fit(!!drawer);
    if (e.shiftKey && e.code === 'Digit2') setZoom(1);
});
try {
    setTool('select');
    await initialize();
    await refresh(true);
    setInterval(() => refresh(), 650);
}
catch (e) {
    toast(e.message, true);
}
