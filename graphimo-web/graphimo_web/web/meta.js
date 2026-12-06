import { icon, iconButton, routeWireAroundBoxes, sampleWireGeometry, edgePath } from './appearance.js';
import { request } from './api.js';
import { byId as $, element as el } from './dom.js';
import { assignMetaPositions, inputPortSide, outputPortSide } from './meta_layout.js';
function button(text, fn, disabled = false) {
    const b = el('button', '', text);
    b.disabled = disabled;
    b.onclick = fn;
    return b;
}
let model = null, selected = null, pending = null, owner = null, positions = {}, gesture = null, cameraScale = 1, cameraX = 0, cameraY = 0, panGesture = null, drawerCameraRestore = null, cameraInteraction = 0, drawerGeneration = 0, focusIds = null, libraryTab = 'layers', onChange = () => {
}, refreshRoot = () => {
};
const META_TOP_INSET = 60;
function applyCamera() {
    const world = $('meta-world'), work = $('meta-work');
    world.style.transformOrigin = 'top left';
    world.style.transform = `translate(${cameraX}px, ${cameraY}px) scale(${cameraScale})`;
    $('meta-zoom-level').textContent = Math.round(cameraScale * 100) + '%';
    work.style.overflow = 'hidden';
    requestAnimationFrame(redrawEdges);
}
function clearLayerFocus() {
    focusIds = null;
    for (const card of document.querySelectorAll('.meta-layer.focus-hidden'))
        card.classList.remove('focus-hidden');
    updateFocusControl();
}
function updateFocusControl() {
    const control = document.getElementById('meta-focus-toggle');
    if (!control)
        return;
    control.hidden = !selected && !focusIds;
    control.textContent = focusIds ? 'Show full graph' : 'Focus layer';
    control.title = focusIds
        ? 'Restore the full MetaBlock graph'
        : 'Show only this layer and its directly connected layers';
    control.setAttribute('aria-label', focusIds ? 'Show full graph' : 'Focus selected layer');
    control.setAttribute('aria-pressed', String(!!focusIds));
    control.onclick = focusIds ? fitByUser : focusSelected;
}
function setCameraScale(nextScale) {
    cameraInteraction++;
    const work = $('meta-work');
    const next = Math.max(.03, Math.min(1.5, nextScale));
    const centerX = work.clientWidth / 2, centerY = work.clientHeight / 2;
    const worldX = (centerX - cameraX) / cameraScale;
    const worldY = (centerY - META_TOP_INSET - cameraY) / cameraScale;
    cameraScale = next;
    cameraX = centerX - worldX * next;
    cameraY = centerY - META_TOP_INSET - worldY * next;
    applyCamera();
}
function fitLayers() {
    if (!model) return;
    // Fit is the explicit return from a local layer focus to the full graph.
    clearLayerFocus();
    syncMetaWorldBounds();
    const work = $('meta-work'), world = $('meta-world');
    const width = Number.parseFloat(world.style.width) || 500;
    const height = Number.parseFloat(world.style.height) || 400;
    const horizontalInset = 16;
    const availableWidth = Math.max(1, work.clientWidth - horizontalInset * 2);
    const safeTop = META_TOP_INSET;
    const safeBottom = 60;
    const verticalInset = 16;
    const availableHeight = Math.max(1, work.clientHeight - safeTop - safeBottom - verticalInset * 2);
    const scale = Math.min(1, availableWidth / width, availableHeight / height);
    const renderedWidth = width * scale, renderedHeight = height * scale;
    const x = horizontalInset + (availableWidth - renderedWidth) / 2;
    // The world starts after the work area's 60 px top padding, so this
    // translation is relative to that already reserved toolbar space.
    const y = verticalInset + (availableHeight - renderedHeight) / 2;
    cameraScale = scale;
    cameraX = x;
    cameraY = y;
    work.scrollLeft = 0;
    work.scrollTop = 0;
    applyCamera();
    requestAnimationFrame(redrawEdges);
}
function centerLayerInWork(elementId) {
    const card = [...document.querySelectorAll('.meta-layer')]
        .find(item => item.dataset.element === elementId);
    if (!card) return false;
    const work = $('meta-work');
    const x = (Number.parseFloat(card.style.left) || 0) + card.offsetWidth / 2;
    const y = (Number.parseFloat(card.style.top) || 0) + card.offsetHeight / 2;
    cameraX = work.clientWidth / 2 - x * cameraScale;
    cameraY = work.clientHeight / 2 - META_TOP_INSET - y * cameraScale;
    applyCamera();
    return true;
}
function cameraNeedsFit() {
    const work = $('meta-work');
    const safe = work.getBoundingClientRect();
    const top = safe.top + META_TOP_INSET;
    const bottom = safe.bottom - 60;
    return [...document.querySelectorAll('.meta-layer:not(.focus-hidden)')].some(card => {
        const rect = card.getBoundingClientRect();
        return rect.left < safe.left + 8 || rect.right > safe.right - 8
            || rect.top < top || rect.bottom > bottom;
    });
}
function showMetaDrawer(name, preserveCamera = true) {
    const generation = ++drawerGeneration;
    const work = $('meta-work');
    const currentName = work.classList.contains('has-left-drawer')
        ? 'library'
        : work.classList.contains('has-right-drawer') ? 'inspector' : null;
    const centerX = (work.clientWidth / 2 - cameraX) / cameraScale;
    const centerY = (work.clientHeight / 2 - META_TOP_INSET - cameraY) / cameraScale;
    $('meta-work').classList.toggle('has-left-drawer', name === 'library');
    $('meta-work').classList.toggle('has-right-drawer', name === 'inspector');
    for (const [id, button, kind] of [['meta-left', 'meta-library', 'library'], ['meta-right', 'meta-inspector', 'inspector']]) {
        $(id).classList.toggle('hidden', name !== kind);
        $(button).setAttribute('aria-expanded', String(name === kind));
    }
    requestAnimationFrame(() => {
        if (generation !== drawerGeneration)
            return;
        const reflowed = reflowMetaLayout();
        if (!preserveCamera) {
            fitLayers();
            return;
        }
        if (currentName === name && !reflowed)
            return;
        if (name === 'inspector') {
            if (!currentName && !drawerCameraRestore) {
                drawerCameraRestore = {
                    scale: cameraScale,
                    x: cameraX,
                    y: cameraY,
                    interaction: cameraInteraction,
                };
            }
            if (!centerLayerInWork(selected)) {
                cameraX = work.clientWidth / 2 - centerX * cameraScale;
                cameraY = work.clientHeight / 2 - META_TOP_INSET - centerY * cameraScale;
                applyCamera();
            }
            return;
        }
        if (reflowed) {
            if (name) {
                if (!currentName && !drawerCameraRestore) {
                    drawerCameraRestore = {
                        scale: cameraScale,
                        x: cameraX,
                        y: cameraY,
                        interaction: cameraInteraction,
                    };
                }
                // A side panel should not shrink a deep model graph to a
                // thumbnail. Keep the current scale and bring the selected
                // layer into the usable canvas area; users can explicitly Fit
                // when they want the entire scope visible at once.
                if (!centerLayerInWork(selected)) {
                    cameraX = work.clientWidth / 2 - centerX * cameraScale;
                    cameraY = work.clientHeight / 2 - META_TOP_INSET - centerY * cameraScale;
                    applyCamera();
                }
                return;
            }
            if (drawerCameraRestore) {
                const restore = drawerCameraRestore;
                drawerCameraRestore = null;
                if (restore.interaction === cameraInteraction) {
                    cameraScale = restore.scale;
                    cameraX = restore.x;
                    cameraY = restore.y;
                    applyCamera();
                } else {
                    fitLayers();
                }
                return;
            }
            fitLayers();
            return;
        }
        // A drawer reduces the usable canvas. Keep the current camera when the
        // layers still fit; otherwise refit so opening the panel never strands
        // operators outside the visible work area.
        if (name && cameraNeedsFit()) {
            if (!currentName && !drawerCameraRestore) {
                drawerCameraRestore = {
                    scale: cameraScale,
                    x: cameraX,
                    y: cameraY,
                    interaction: cameraInteraction,
                };
            }
            // The reflow branch above handles coordinate changes. If the
            // existing layout is unchanged, still keep the reading zoom and
            // move the selected card out from under the drawer.
            if (!centerLayerInWork(selected)) {
                cameraX = work.clientWidth / 2 - centerX * cameraScale;
                cameraY = work.clientHeight / 2 - META_TOP_INSET - centerY * cameraScale;
                applyCamera();
            }
            return;
        }
        if (!name && drawerCameraRestore) {
            const restore = drawerCameraRestore;
            drawerCameraRestore = null;
            if (restore.interaction === cameraInteraction) {
                cameraScale = restore.scale;
                cameraX = restore.x;
                cameraY = restore.y;
                applyCamera();
                return;
            }
        }
        cameraX = work.clientWidth / 2 - centerX * cameraScale;
        cameraY = work.clientHeight / 2 - META_TOP_INSET - centerY * cameraScale;
        applyCamera();
    });
}
function focusSelected() {
    if (!selected || !model)
        return;
    // Focus is a canvas-reading mode. Close floating side panels first so the
    // neighborhood gets the full work area instead of competing with the
    // Inspector or Layer library for width.
    showMetaDrawer(null);
    requestAnimationFrame(applySelectedLayerFocus);
}
function applySelectedLayerFocus() {
    if (!selected || !model)
        return;
    const work = $('meta-work');
    const cards = new Map([...document.querySelectorAll('.meta-layer')].map(card => [card.dataset.element, card]));
    const nextFocusIds = new Set([selected]);
    for (const edge of model.edges || []) {
        if (edge.source.element_id === selected) nextFocusIds.add(edge.target.element_id);
        if (edge.target.element_id === selected) nextFocusIds.add(edge.source.element_id);
    }
    // Focus is a true local view: hide unrelated cards and their wires instead
    // of leaving partially clipped cards beneath the inspector or bottom dock.
    // Fit layers restores the complete scope.
    focusIds = nextFocusIds;
    for (const [id, card] of cards) {
        card.classList.toggle('focus-hidden', !nextFocusIds.has(id));
    }
    updateFocusControl();
    const focusCards = [...focusIds].map(id => cards.get(id)).filter(Boolean);
    if (!focusCards.length)
        return;
    cameraInteraction++;
    const bounds = focusCards.reduce((result, card) => {
        const x = Number.parseFloat(card.style.left) || 0, y = Number.parseFloat(card.style.top) || 0;
        return {
            left: Math.min(result.left, x), top: Math.min(result.top, y),
            right: Math.max(result.right, x + card.offsetWidth),
            bottom: Math.max(result.bottom, y + card.offsetHeight),
        };
    }, { left: Infinity, top: Infinity, right: -Infinity, bottom: -Infinity });
    const availableWidth = Math.max(1, work.clientWidth - 64);
    const availableHeight = Math.max(1, work.clientHeight - META_TOP_INSET - 60 - 64);
    cameraScale = Math.min(1, availableWidth / (bounds.right - bounds.left), availableHeight / (bounds.bottom - bounds.top));
    const centerX = (bounds.left + bounds.right) / 2, centerY = (bounds.top + bounds.bottom) / 2;
    cameraX = work.clientWidth / 2 - centerX * cameraScale;
    cameraY = work.clientHeight / 2 - META_TOP_INSET - centerY * cameraScale;
    applyCamera();
    redrawEdges();
}
function toggleMetaDrawer(name, id) {
    showMetaDrawer($(id).classList.contains('hidden') ? name : null);
}
function fitByUser() {
    cameraInteraction++;
    drawerCameraRestore = null;
    fitLayers();
}
function focusConnectionShortcut() {
    const shortcut = $('meta-skip-connections');
    if (!shortcut.hidden) {
        shortcut.classList.add('opening-focus');
        shortcut.focus({ preventScroll: true });
    }
}
export async function openMeta(id, instance, notify, refresh) {
    owner = instance;
    onChange = notify;
    refreshRoot = refresh;
    selected = null;
    pending = null;
    focusIds = null;
    updateFocusControl();
    model = await request('meta/view', { id });
    $('meta-inspect-live').classList.toggle('hidden', !owner || !!model.unavailable);
    $('meta-inspect-live').hidden = !owner || !!model.unavailable;
    cameraScale = 1;
    cameraX = 0;
    cameraY = 0;
    drawerCameraRestore = null;
    cameraInteraction = 0;
    drawerGeneration = 0;
    panGesture = null;
    $('meta-dialog').showModal();
    hideEdgeTooltip();
    showMetaDrawer(model.unavailable ? 'library' : null, false);
    render(true);
    focusConnectionShortcut();
}
async function edit(op, data = {}) {
    try {
        model = await request('meta/edit/' + op, { id: model.id, scope: model.scope, revision: model.revision, ...data });
        if (op === 'materialize')
            await refreshRoot();
        render();
    }
    catch (e) {
        $('meta-error').textContent = e.message;
        onChange(e.message, true);
    }
}
function intent(type, args = {}) {
    return edit('apply', { intent: { type, scope: model.scope, ...args } });
}
async function openScope(scope) {
    try {
        model = await request('meta/view', { id: model.id, scope });
        selected = null;
        pending = null;
        focusIds = null;
        updateFocusControl();
        render(true);
        focusConnectionShortcut();
    }
    catch (e) {
        onChange(e.message, true);
    }
}
function field(value, handler, kind = 'text', disabled = false) {
    const i = el('input');
    i.type = kind;
    i.value = kind === 'checkbox' ? '' : typeof value === 'string' ? value : JSON.stringify(value);
    if (kind === 'checkbox')
        i.checked = !!value;
    i.disabled = disabled;
    i.onchange = () => {
        try {
            handler(kind === 'checkbox' ? i.checked : kind === 'number' ? Number(i.value) : JSON.parse(i.value));
        }
        catch (e) {
            onChange('Invalid JSON parameter', true);
        }
    };
    return i;
}
function parameter(parent, label, value, handler, disabled = false) {
    const l = el('label', 'meta-small', label);
    const type = typeof value === 'boolean' ? 'checkbox' : typeof value === 'number' ? 'number' : 'text';
    const input = field(value, handler, type, disabled);
    if (type === 'text')
        input.value = JSON.stringify(value);
    l.append(input);
    parent.append(l);
}
function showCodeDocument(title, content, filename) {
    $('meta-code-title').textContent = title;
    $('meta-code').textContent = content;
    $('meta-code-download').dataset.filename = filename;
    $('meta-code-status').textContent = `${content.split('\n').length} lines`;
    $('meta-code-dialog').showModal();
}
function depthPositions() {
    const key = model.id + ':' + model.scope;
    const workWidth = $('meta-work').clientWidth || window.innerWidth;
    const result = assignMetaPositions(model, workWidth, model.layout || {});
    positions[key] = result.positions;
    return positions[key];
}
function syncMetaWorldBounds() {
    const world = $('meta-world'), nodes = $('meta-nodes');
    if (!world || !nodes)
        return false;
    let maxX = 500, maxY = 400;
    for (const card of nodes.children) {
        const x = Number.parseFloat(card.style.left) || 0;
        const y = Number.parseFloat(card.style.top) || 0;
        maxX = Math.max(maxX, x + card.offsetWidth);
        maxY = Math.max(maxY, y + card.offsetHeight);
    }
    const width = maxX + 'px', height = maxY + 'px';
    const changed = world.style.width !== width || world.style.height !== height;
    world.style.width = width;
    world.style.height = height;
    $('meta-edges').setAttribute('width', maxX);
    $('meta-edges').setAttribute('height', maxY);
    return changed;
}
function reflowMetaLayout() {
    if (!model)
        return false;
    const pos = depthPositions(), nodes = $('meta-nodes');
    let changed = false;
    for (const card of nodes.children) {
        const next = pos[card.dataset.element];
        if (!next)
            continue;
        const left = next.x + 'px', top = next.y + 'px';
        changed ||= card.style.left !== left || card.style.top !== top;
        card.style.left = left;
        card.style.top = top;
    }
    changed = syncMetaWorldBounds() || changed;
    if (changed)
        requestAnimationFrame(redrawEdges);
    return changed;
}
function portId(e, k, p) {
    return `meta-${e}-${k}-${p}`;
}
function portName(port, direction) {
    const label = el('span', 'port-name', port.name);
    label.title = port.name;
    label.setAttribute('aria-label', `${direction} ${port.name}`);
    return label;
}
function portHandle(e, kind, port) {
    const handle = el('button', 'handle ' + kind + (pending?.id === e.id && pending?.port === port.name ? ' pending' : ''));
    handle.id = portId(e.id, kind, port.name);
    handle.title = `${kind} ${port.name}`;
    handle.setAttribute('aria-label', handle.title);
    if (kind === 'in' && (model.edges || []).some(edge => edge.target.element_id === e.id && edge.target.port === port.name))
        handle.classList.add('bound');
    handle.onclick = event => {
        event.stopPropagation();
        if (kind === 'out') {
            pending = { id: e.id, port: port.name };
            render();
        }
        else if (pending) {
            const source = pending;
            pending = null;
            intent('connect', { source: { element_id: source.id, port: source.port }, target: { element_id: e.id, port: port.name } });
        }
        else
            onChange('Select an output first');
    };
    return handle;
}
function hideEdgeTooltip(edgeId = null) {
    const tooltip = $('meta-edge-tooltip');
    if (!tooltip || (edgeId && tooltip.dataset.edgeId !== edgeId))
        return;
    tooltip.hidden = true;
    tooltip.setAttribute('aria-hidden', 'true');
    delete tooltip.dataset.edgeId;
    $('meta-edges')?.classList.remove('has-hovered-edge');
}
function showEdgeTooltip(event, edgeId, description, avoidCards = false) {
    const tooltip = $('meta-edge-tooltip');
    if (!tooltip)
        return;
    tooltip.textContent = description;
    tooltip.dataset.edgeId = edgeId;
    tooltip.hidden = false;
    tooltip.setAttribute('aria-hidden', 'false');
    $('meta-edges')?.classList.add('has-hovered-edge');
    const rect = tooltip.getBoundingClientRect();
    const gap = 12, margin = 8;
    let left = Math.min(event.clientX + gap, window.innerWidth - rect.width - margin);
    let top = Math.min(event.clientY + gap, window.innerHeight - rect.height - margin);
    left = Math.max(margin, left);
    top = Math.max(margin, top);
    if (avoidCards) {
        const work = $('meta-work').getBoundingClientRect();
        const safe = {
            left: Math.max(margin, work.left + margin),
            right: Math.min(window.innerWidth - margin, work.right - margin),
            top: Math.max(margin, work.top + 64),
            bottom: Math.min(window.innerHeight - margin, work.bottom - 64),
        };
        const clamp = (x, y) => ({
            left: Math.max(safe.left, Math.min(x, safe.right - rect.width)),
            top: Math.max(safe.top, Math.min(y, safe.bottom - rect.height)),
        });
        const candidates = [
            clamp(event.clientX + gap, event.clientY + gap),
            clamp(event.clientX - rect.width - gap, event.clientY + gap),
            clamp(event.clientX + gap, event.clientY - rect.height - gap),
            clamp(event.clientX - rect.width - gap, event.clientY - rect.height - gap),
            clamp(safe.left, safe.top),
            clamp(safe.right - rect.width, safe.top),
            clamp(safe.left, safe.bottom - rect.height),
            clamp(safe.right - rect.width, safe.bottom - rect.height),
            clamp((safe.left + safe.right - rect.width) / 2, safe.top),
        ];
        const occupied = [...document.querySelectorAll('.meta-layer:not(.focus-hidden), .meta-dialog .dialog-head, .meta-dialog .meta-dock, .meta-left:not(.hidden), .meta-right:not(.hidden)')]
            .filter(element => !element.hidden)
            .map(element => element.getBoundingClientRect());
        const free = candidates.find(point => occupied.every(box =>
            point.left + rect.width <= box.left || point.left >= box.right
            || point.top + rect.height <= box.top || point.top >= box.bottom));
        if (free) ({left, top} = free);
    }
    tooltip.style.left = `${left}px`;
    tooltip.style.top = `${top}px`;
}
function showEdgeTooltipForTarget(target, edgeId, description) {
    const length = target.getTotalLength();
    const matrix = target.getScreenCTM();
    if (!matrix || !Number.isFinite(length))
        return;
    const midpoint = target.getPointAtLength(length / 2);
    const point = new DOMPoint(midpoint.x, midpoint.y).matrixTransform(matrix);
    showEdgeTooltip({clientX: point.x, clientY: point.y}, edgeId, description, true);
}
function redrawEdges() {
    const svg = $('meta-edges'), world = $('meta-world');
    if (!svg || !model)
        return;
    hideEdgeTooltip();
    svg.replaceChildren();
    const wr = world.getBoundingClientRect();
    const cards = [...document.querySelectorAll('.meta-layer:not(.focus-hidden)')].map(card => {
        const rect = card.getBoundingClientRect();
        return {
            id: card.dataset.element,
            left: (rect.left - wr.left) / cameraScale,
            right: (rect.right - wr.left) / cameraScale,
            top: (rect.top - wr.top) / cameraScale,
            bottom: (rect.bottom - wr.top) / cameraScale,
        };
    });
    const usedLanes = [];
    const usedPaths = [];
    const residualEdges = document.createElementNS(svg.namespaceURI, 'g');
    const mainEdges = document.createElementNS(svg.namespaceURI, 'g');
    for (const e of model.edges || []) {
        if (focusIds && (!focusIds.has(e.source.element_id) || !focusIds.has(e.target.element_id)))
            continue;
        const a = $(portId(e.source.element_id, 'out', e.source.port)), b = $(portId(e.target.element_id, 'in', e.target.port));
        if (!a || !b)
            continue;
        const ar = a.getBoundingClientRect(), br = b.getBoundingClientRect();
        const ax = (ar.x + ar.width / 2 - wr.x) / cameraScale, ay = (ar.y + ar.height / 2 - wr.y) / cameraScale;
        const bx = (br.x + br.width / 2 - wr.x) / cameraScale, by = (br.y + br.height / 2 - wr.y) / cameraScale;
        const obstacles = cards.filter(card => card.id !== e.source.element_id && card.id !== e.target.element_id);
        const route = routeWireAroundBoxes(ax, ay, bx, by, obstacles, 8 / cameraScale, usedLanes, usedPaths);
        const {curve: d, arrow, lane} = route;
        const relatedToSelection = selected === e.source.element_id || selected === e.target.element_id;
        const focusTone = selected ? (relatedToSelection ? ' related' : ' unrelated') : '';
        if (lane !== null && route.points?.length >= 4) {
            usedLanes.push({
                lane,
                left: Math.min(route.points[2][0], route.points[3][0]),
                right: Math.max(route.points[2][0], route.points[3][0]),
            });
        }
        usedPaths.push(route.points || sampleWireGeometry(ax, ay, bx, by));
        const distance = Math.hypot(bx - ax, by - ay);
        const residual = distance > 420 || (route.points?.length > 5);
        const fanOut = (model.edges || []).filter(edge =>
            edge.source.element_id === e.source.element_id && edge.source.port === e.source.port).length > 1;
        const quiet = residual || fanOut;
        const tone = residual ? 'residual' : fanOut ? 'fanout' : '';
        const edgeLayer = quiet ? residualEdges : mainEdges;
        const edgeDescription = `${e.source.element_id}.${e.source.port} → ${e.target.element_id}.${e.target.port}`;
        const halo = edgePath(edgeLayer, d, 'edge-halo' + (tone ? ` ${tone}` : '') + focusTone);
        halo.style.strokeWidth = `${(relatedToSelection ? 7 : fanOut ? 0.75 : residual ? 1.5 : 2.4) / cameraScale}px`;
        const wire = edgePath(edgeLayer, d, 'meta-wire' + (tone ? ` ${tone}` : '') + focusTone);
        wire.dataset.edgeId = e.id;
        wire.dataset.source = `${e.source.element_id}.${e.source.port}`;
        wire.dataset.target = `${e.target.element_id}.${e.target.port}`;
        wire.setAttribute('aria-label', edgeDescription);
        wire.style.strokeWidth = `${(relatedToSelection ? 3.1 : quiet ? 0.65 : 1.0) / cameraScale}px`;
        const head = edgePath(edgeLayer, arrow, 'meta-arrow' + (tone ? ` ${tone}` : '') + focusTone);
        head.style.strokeWidth = `${(relatedToSelection ? 2.8 : quiet ? 1.3 : 1.8) / cameraScale}px`;
        for (const hit of [false, true]) {
            const p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
            p.setAttribute('d', d);
            p.dataset.edgeId = e.id;
            p.dataset.source = wire.dataset.source;
            p.dataset.target = wire.dataset.target;
            if (hit) {
                p.classList.add('edge-hit');
                p.setAttribute('role', 'button');
                p.setAttribute('tabindex', '0');
                p.setAttribute('aria-label', edgeDescription);
                p.setAttribute('aria-description', 'Press Enter or Space to disconnect.');
                p.setAttribute('aria-describedby', 'meta-edge-tooltip');
                const title = document.createElementNS(svg.namespaceURI, 'title');
                title.textContent = edgeDescription;
                p.append(title);
                const reveal = event => {
                    halo.classList.add('hovered');
                    wire.classList.add('hovered');
                    head.classList.add('hovered');
                    if (Number.isFinite(event?.clientX) && Number.isFinite(event?.clientY))
                        showEdgeTooltip(event, e.id, edgeDescription);
                    else
                        showEdgeTooltipForTarget(p, e.id, edgeDescription);
                };
                const conceal = () => {
                    if (p.matches(':hover, :focus'))
                        return;
                    halo.classList.remove('hovered');
                    wire.classList.remove('hovered');
                    head.classList.remove('hovered');
                    hideEdgeTooltip(e.id);
                };
                p.onpointerenter = reveal;
                p.onpointermove = event => {
                    if ($('meta-edge-tooltip')?.dataset.edgeId === e.id)
                        showEdgeTooltip(event, e.id, edgeDescription);
                };
                p.onpointerleave = conceal;
                p.onfocus = () => reveal(null);
                p.onblur = conceal;
                p.onclick = () => {
                    if (confirm('Disconnect this edge?'))
                        intent('disconnect', { edge_id: e.id });
                };
                p.onkeydown = event => {
                    if (event.key !== 'Enter' && event.key !== ' ')
                        return;
                    event.preventDefault();
                    if (!event.repeat && confirm('Disconnect this edge?'))
                        intent('disconnect', { edge_id: e.id });
                };
            }
            edgeLayer.append(p);
        }
    }
    // Keep the forward path visually continuous above long skip/residual routes.
    svg.append(residualEdges, mainEdges);
}
function render(fit = false) {
    const left = $('meta-left'), right = $('meta-right'), world = $('meta-world'), nodes = $('meta-nodes');
    hideEdgeTooltip();
    left.replaceChildren();
    right.replaceChildren();
    nodes.replaceChildren();
    $('meta-skip-connections').hidden = !(model.edges || []).length;
    $('meta-group-shortcut').hidden = true;
    $('meta-group-shortcut').classList.add('hidden');
    $('meta-title').textContent = model.name + ' · ' + model.scope;
    $('meta-error').textContent = '';
    if (model.unavailable) {
        left.append(el('p', '', 'Addon unavailable. State retained.'));
        return;
    }
    $('meta-materialized').textContent = model.materialized ? 'Python synchronized' : 'Draft · materialize to update Python';
    $('meta-materialized').className = model.materialized ? 'meta-ok' : 'notice';
    $('meta-undo').disabled = !model.can_undo;
    $('meta-redo').disabled = !model.can_redo;
    $('meta-materialize').disabled = model.materialized || model.diagnostics?.some(d => d.severity === 'error');
    const scope = el('select');
    for (const m of model.method_tabs || []) {
        const option = el('option', '', 'Method: ' + m.name);
        option.value = 'method:' + m.name;
        option.selected = model.scope === option.value || model.scope === m.name;
        scope.append(option);
    }
    for (const g of model.groups || []) {
        const option = el('option', '', 'Group: ' + g.name);
        option.value = 'group:' + g.id;
        option.selected = model.scope === option.value;
        scope.append(option);
    }
    scope.onchange = () => openScope(scope.value);
    left.append(el('h4', '', 'Scope'), scope);
    const nestedGroups = new Map();
    for (const element of model.elements || []) {
        if (!element.group_id || nestedGroups.has(element.group_id))
            continue;
        const definition = (model.groups || []).find(group => group.id === element.group_id);
        nestedGroups.set(element.group_id, {
            name: element.name || definition?.name || 'group',
            groupName: definition?.name || element.name || 'group',
        });
    }
    if (nestedGroups.size && !String(model.scope || '').startsWith('group:')) {
        const [groupId, group] = nestedGroups.entries().next().value;
        const shortcut = $('meta-group-shortcut');
        shortcut.textContent = `View ${group.name} layers`;
        shortcut.setAttribute('aria-label', `Open layer graph · ${group.name}`);
        shortcut.title = `Inspect ${group.groupName} (${group.name}) layers`;
        shortcut.onclick = () => openScope('group:' + groupId);
        shortcut.hidden = false;
        shortcut.classList.remove('hidden');
    }
    const paletteCount = (model.palette || []).length + (model.group_templates || []).length;
    const tabs = el('div', 'meta-left-tabs');
    tabs.setAttribute('role', 'tablist');
    tabs.setAttribute('aria-label', 'MetaBlock library');
    const layerTab = button(`Layers · ${paletteCount}`, () => activateLibraryTab('layers'));
    layerTab.id = 'meta-tab-layers';
    layerTab.setAttribute('role', 'tab');
    layerTab.setAttribute('aria-controls', 'meta-panel-layers');
    const parameterTab = button(`Parameters · ${(model.external_parameters || []).length}`, () => activateLibraryTab('parameters'));
    parameterTab.id = 'meta-tab-parameters';
    parameterTab.setAttribute('role', 'tab');
    parameterTab.setAttribute('aria-controls', 'meta-panel-parameters');
    tabs.append(layerTab, parameterTab);
    const layerPanel = el('section', 'meta-left-panel');
    layerPanel.id = 'meta-panel-layers';
    layerPanel.setAttribute('role', 'tabpanel');
    layerPanel.setAttribute('aria-labelledby', layerTab.id);
    const parameterPanel = el('section', 'meta-left-panel');
    parameterPanel.id = 'meta-panel-parameters';
    parameterPanel.setAttribute('role', 'tabpanel');
    parameterPanel.setAttribute('aria-labelledby', parameterTab.id);
    function activateLibraryTab(tab) {
        libraryTab = tab;
        for (const [name, control, panel] of [
            ['layers', layerTab, layerPanel], ['parameters', parameterTab, parameterPanel],
        ]) {
            const active = name === tab;
            control.setAttribute('aria-selected', String(active));
            control.tabIndex = active ? 0 : -1;
            panel.hidden = !active;
        }
    }
    left.append(tabs, layerPanel, parameterPanel);
    layerPanel.append(el('h4', 'meta-palette-heading', 'Add a layer'));
    const search = el('input');
    search.placeholder = 'Filter layers';
    search.setAttribute('aria-label', 'Filter layers');
    layerPanel.append(search);
    const palette = el('div', 'meta-palette');
    function renderPalette() {
        palette.replaceChildren();
        const items = [];
        for (const item of model.palette || []) {
            if (!item.kind.toLowerCase().includes(search.value.toLowerCase()))
                continue;
            items.push(button(item.kind, () => intent('add_element', { kind: item.kind })));
        }
        for (const g of model.group_templates || []) {
            items.push(button('Group · ' + g.name, () => intent('add_group_instance', { group_id: g.id })));
        }
        for (let index = 0; index < items.length; index += 2) {
            const row = el('div', 'meta-palette-row');
            row.append(items[index]);
            if (items[index + 1]) row.append(items[index + 1]);
            palette.append(row);
        }
    }
    search.oninput = renderPalette;
    renderPalette();
    layerPanel.append(
        palette,
        el('div', 'meta-palette-hint', 'Scroll to explore every layer and group'),
    );
    parameterPanel.append(el('h4', 'meta-parameters-heading', 'Model parameters'),
        el('p', 'meta-small', 'Shared configuration used by linked layers and repeated groups.'));
    for (const p of model.external_parameters || [])
        parameter(parameterPanel, p.name, p.default, value => intent('set_model_parameter', { name: p.id, value }));
    activateLibraryTab(libraryTab);
    const pos = depthPositions();
    const elementById = new Map((model.elements || []).map(element => [element.id, element]));
    let maxX = 500, maxY = 400;
    for (const e of model.elements || []) {
        const p = pos[e.id], card = el('article', 'meta-layer' + (selected === e.id ? ' active' : ''));
        card.dataset.element = e.id;
        const inputSides = (e.inputs || []).map((_, index) => inputPortSide(model, pos, e, index));
        const sharesInputSide = inputSides.length > 1 && inputSides.every(side => side === inputSides[0]);
        const upstreamKinds = (model.edges || [])
            .filter(edge => edge.target.element_id === e.id)
            .map(edge => elementById.get(edge.source.element_id)?.kind);
        const joinsQueryAndKey = e.kind === 'matmul'
            && upstreamKinds.includes('scale') && upstreamKinds.includes('transpose');
        card.classList.toggle('multi-input', sharesInputSide && joinsQueryAndKey);
        card.classList.toggle('focus-hidden', !!focusIds && !focusIds.has(e.id));
        card.style.left = p.x + 'px';
        card.style.top = p.y + 'px';
        const head = el('div', 'layer-head');
        const mark = el('span', 'role-mark');
        mark.append(icon('metablock'));
        head.append(mark, el('span', '', e.name));
        head.title = e.kind;
        card.append(head);
        head.onpointerdown = ev => {
            if (ev.button !== 0)
                return;
            head.setPointerCapture(ev.pointerId);
            gesture = { id: e.id, x: ev.clientX, y: ev.clientY, origin: { ...p }, card };
        };
        head.onpointermove = ev => {
            if (gesture?.id !== e.id)
                return;
            const q = { x: Math.max(0, gesture.origin.x + (ev.clientX - gesture.x) / cameraScale), y: Math.max(0, gesture.origin.y + (ev.clientY - gesture.y) / cameraScale) };
            pos[e.id] = q;
            card.style.left = q.x + 'px';
            card.style.top = q.y + 'px';
            redrawEdges();
        };
        head.onpointerup = () => {
            gesture = null;
            model.layout = { ...(model.layout || {}), [e.id]: { ...pos[e.id] } };
            request('meta/layout', { id: model.id, scope: model.scope, element: e.id, ...pos[e.id] }).catch(err => onChange(err.message, true));
        };
        card.onclick = () => {
            clearLayerFocus();
            selected = e.id;
            updateFocusControl();
            for (const c of nodes.children)
                c.classList.toggle('active', c.dataset.element === selected);
            redrawEdges();
            renderInspector(right);
            showMetaDrawer('inspector');
        };
        const topInputs = [], bottomOutputs = [];
        for (let index = 0; index < Math.max(1, e.inputs.length, e.outputs.length); index++) {
            const inputPort = e.inputs[index], outputPort = e.outputs[index];
            // If a terminal input is fed from a branch on the right, put its
            // socket on the right edge too. This lets a value branch enter its
            // merge vertically without routing around the whole operator graph.
            const inputSide = inputPort ? inputPortSide(model, pos, e, index) : 'left';
            const inputFromRight = inputSide === 'right';
            const inputVisible = !!inputPort && inputSide !== 'top';
            const outputSide = outputPort ? outputPortSide(model, pos, e, index) : 'right';
            const outputAtBottom = !!outputPort && outputSide === 'bottom';
            const outputFromLeft = !!outputPort && outputSide === 'left';
            const outputVisible = !!outputPort && !outputAtBottom;
            if (inputPort && inputSide === 'top') topInputs.push({ port: inputPort });
            if (outputAtBottom) bottomOutputs.push({ port: outputPort });
            if (!inputVisible && !outputVisible) continue;
            const ports = el('div', 'port-row'
                + (inputFromRight ? ' incoming-right' : '')
                + (outputFromLeft ? ' outgoing-left' : ''));
            for (const k of ['in', 'out']) {
                const port = (k === 'in' ? e.inputs : e.outputs)[index];
                const visible = k === 'in' ? inputVisible : outputVisible;
                if (!port || !visible) {
                    // A left-facing output occupies the first grid track. Do
                    // not leave an empty input in that track and push its
                    // socket back toward the card center.
                    if (k === 'in' && outputFromLeft) continue;
                    if (!(inputFromRight && k === 'out')) ports.append(el('div', 'port'));
                    continue;
                }
                const row = el('div', 'port ' + (k === 'in' ? 'input' : 'output')
                    + (inputFromRight && k === 'in' ? ' incoming-right' : '')
                    + (outputFromLeft && k === 'out' ? ' outgoing-left' : '')
                );
                const h = portHandle(e, k, port);
                row.append(portName(port, k === 'in' ? 'Input' : 'Output'), h);
                ports.append(row);
            }
            card.append(ports);
        }
        for (const [slot, { port }] of topInputs.entries()) {
            const socket = el('div', 'meta-top-socket');
            socket.style.left = `calc(var(--card-width) * ${(slot + 1) / (topInputs.length + 1)})`;
            socket.append(portName(port, 'Input'), portHandle(e, 'in', port));
            card.append(socket);
        }
        for (const { port } of bottomOutputs) {
            const outlet = el('div', 'meta-bottom-socket');
            outlet.append(portName(port, 'Output'), portHandle(e, 'out', port));
            card.append(outlet);
        }
        if (bottomOutputs.length && e.output_shape)
            card.classList.add('has-bottom-socket');
        if (e.output_shape)
            card.append(el('div', 'layer-shape', shapeLabel(e.output_shape)));
        if (e.group_id)
            card.append(button(`Open ${e.name || 'group'} layers ↗`, ev => {
                ev?.stopPropagation?.();
                openScope('group:' + e.group_id);
            }));
        nodes.append(card);
        maxX = Math.max(maxX, p.x + card.offsetWidth);
        maxY = Math.max(maxY, p.y + card.offsetHeight);
    }
    world.style.width = maxX + 'px';
    world.style.height = maxY + 'px';
    $('meta-edges').setAttribute('width', maxX);
    $('meta-edges').setAttribute('height', maxY);
    requestAnimationFrame(fit ? fitLayers : redrawEdges);
    renderInspector(right);
}
function shapeLabel(value) {
    if (!value) return '';
    const shape = Array.isArray(value) ? value : value.shape;
    if (!Array.isArray(shape)) return String(value);
    const dimensions = shape.map(item => typeof item === 'object' && item !== null ? item.expr ?? '?' : item);
    const dtype = !Array.isArray(value) && value.dtype ? ` · ${String(value.dtype).replace(/^torch\./, '')}` : '';
    return `shape ${dimensions.join(' × ')}${dtype}`;
}
function defaultInspectInput(modelView) {
    const input = modelView.outer?.inputs?.[0] || {};
    const parameters = new Map((modelView.external_parameters || []).map(parameter => [
        parameter.id || parameter.name,
        parameter.default,
    ]));
    const shape = Array.isArray(input.shape) && input.shape.length
        ? input.shape.map((dimension, index) => {
            if (Number.isInteger(dimension) && dimension > 0) return dimension;
            if (dimension === 'batch') return 2;
            const configured = parameters.get(dimension);
            return Number.isInteger(configured) && configured > 0 ? configured : index === 0 ? 2 : 1;
        })
        : [2, 4];
    return { shape, dtype: input.dtype || 'float32' };
}
async function inspectLiveModel() {
    const suggested = defaultInspectInput(model);
    const shape = prompt('Input shape (JSON array)', JSON.stringify(suggested.shape));
    if (!shape)
        return;
    const dtype = prompt('Input dtype', suggested.dtype);
    if (!dtype)
        return;
    try {
        const result = await request('meta/inspect', { id: model.id, instance: owner, options: { shape: JSON.parse(shape), dtype, torchlens: confirm('Also attempt TorchLens tracing (optional package)?') } });
        showCodeDocument('Live model inspection', JSON.stringify(result, null, 2), 'graphimo-runtime-inspection.json');
    }
    catch (e) {
        onChange(e.message, true);
    }
}
function renderInspector(right) {
    right.replaceChildren();
    const e = model.elements?.find(x => x.id === selected);
    if (e) {
        right.append(el('h4', '', 'Layer'), el('strong', '', e.name), el('p', 'meta-small', e.kind));
        for (const p of e.parameters || []) {
            parameter(right, p.name + (p.binding ? ' → ' + p.binding : ''), p.value, value => e.group_id ? intent('set_group_repeat', { instance_id: e.id, repeat: value }) : intent('set_element_parameter', { element_id: e.id, parameter: p.name, value }), !!p.binding);
        }
        if (e.output_shape)
            right.append(el('h4', '', 'Inferred shape'), el('p', 'meta-small', shapeLabel(e.output_shape)));
        if (!e.group_id) {
            right.append(button('Rename', () => {
                const name = prompt('Layer name', e.name);
                if (name)
                    intent('rename_element', { element_id: e.id, name });
            }));
        }
        right.append(button('Delete layer', () => {
            if (confirm('Delete selected layer?')) {
                selected = null;
                updateFocusControl();
                intent(e.group_id ? 'delete_group_instance' : 'delete_element', e.group_id ? { instance_id: e.id } : { element_id: e.id });
            }
        }));
        if (!model.scope.startsWith('group:') && e.outputs?.length) {
            right.append(button('Use as model output', () => {
                const name = prompt('Output name', 'output');
                if (name)
                    intent('set_output', { name, element_id: e.id, port: e.outputs[0].name });
            }));
        }
    }
    else
        right.append(el('p', 'meta-small', 'Select a layer to edit its parameters. Connect output ports to input ports; click an edge to disconnect.'));
    right.append(el('h4', '', 'Model outputs'));
    for (const o of model.outer?.outputs || [])
        right.append(el('p', 'meta-small', `${o.name} ← ${o.endpoint?.element_id}.${o.endpoint?.port}`));
    right.append(el('h4', '', 'Validation'));
    if (!model.diagnostics?.length)
        right.append(el('p', 'meta-ok', 'Graph is valid.'));
    for (const d of model.diagnostics || [])
        right.append(el('div', 'meta-diagnostic', d.message));
    if (model.generated_source) {
        const b = button('View generated Python', () => {
            showCodeDocument('Generated PyTorch source', model.generated_source, 'graphimo-generated-model.py');
        });
        right.append(b);
    }
    if (owner) {
        right.append(el('h4', '', 'Runtime'), button('Run outer model block', async () => {
            try {
                const rootOwner = typeof owner === 'string' ? owner.split('/')[0] : owner.owner;
                await request('run', { id: rootOwner, force: true });
                $('meta-dialog').close();
                await refreshRoot();
            }
            catch (e) {
                onChange(e.message, true);
            }
        }), button('Inspect live model', inspectLiveModel));
    }
}
$('meta-close').onclick = () => $('meta-dialog').close();
$('meta-dialog').addEventListener('close', () => hideEdgeTooltip());
$('meta-undo').onclick = () => edit('undo');
$('meta-redo').onclick = () => edit('redo');
$('meta-materialize').onclick = () => edit('materialize');
$('meta-inspect-live').onclick = inspectLiveModel;
$('meta-skip-connections').onfocus = () => {
    const button = $('meta-skip-connections');
    if (!button.matches(':focus-visible') && !button.classList.contains('opening-focus'))
        return;
    requestAnimationFrame(() => {
        if (!button.isConnected || document.activeElement !== button)
            return;
        const shell = document.querySelector('.meta-shell');
        const bounds = shell.getBoundingClientRect();
        const width = button.offsetWidth, height = button.offsetHeight;
        const maxLeft = Math.max(8, bounds.width - width - 8);
        const maxTop = Math.max(8, bounds.height - height - 8);
        const occupied = [...document.querySelectorAll(
            '.meta-layer:not(.focus-hidden), .meta-dialog .dialog-head, .meta-dialog .meta-dock, .meta-left:not(.hidden), .meta-right:not(.hidden)'
        )].filter(element => !element.hidden).map(element => element.getBoundingClientRect());
        const clamp = (value, max) => Math.max(8, Math.min(value, max));
        const horizontal = new Set([8, maxLeft]);
        const vertical = new Set([8, maxTop]);
        for (const box of occupied) {
            horizontal.add(clamp(box.left - bounds.left - width - 8, maxLeft));
            horizontal.add(clamp(box.right - bounds.left + 8, maxLeft));
            vertical.add(clamp(box.top - bounds.top - height - 8, maxTop));
            vertical.add(clamp(box.bottom - bounds.top + 8, maxTop));
        }
        const overlapArea = point => occupied.reduce((area, box) => {
            const x = Math.max(0, Math.min(bounds.left + point.left + width, box.right)
                - Math.max(bounds.left + point.left, box.left));
            const y = Math.max(0, Math.min(bounds.top + point.top + height, box.bottom)
                - Math.max(bounds.top + point.top, box.top));
            return area + x * y;
        }, 0);
        const placements = [...vertical].sort((a, b) => a - b).flatMap(top =>
            [...horizontal].sort((a, b) => a - b).map(left => ({ left, top }))
        ).map(point => ({...point, overlap: overlapArea(point)}));
        const placement = placements.find(point => point.overlap === 0)
            || placements.reduce((best, point) => point.overlap < best.overlap ? point : best);
        button.style.left = `${placement.left}px`;
        button.style.top = `${placement.top}px`;
    });
};
$('meta-skip-connections').addEventListener('blur', event => event.currentTarget.classList.remove('opening-focus'));
$('meta-skip-connections').onclick = () => {
    const renderedEdges = [...$('meta-edges').querySelectorAll('.edge-hit')];
    // SVG paint order is intentionally grouped into residual and main paths,
    // so DOM order can change with the layout. Keyboard order follows the
    // graph's stable edge order instead of whichever group was appended first.
    const firstEdge = (model.edges || []).map(edge =>
        renderedEdges.find(rendered => rendered.dataset.edgeId === edge.id)
    ).find(Boolean);
    if (firstEdge)
        firstEdge.focus();
    else
        onChange('This MetaBlock has no connections yet.', false);
};
$('meta-fit').onclick = fitByUser;
$('meta-zoom-out').onclick = () => setCameraScale(cameraScale / 1.2);
$('meta-zoom-in').onclick = () => setCameraScale(cameraScale * 1.2);
    $('meta-code-wrap').onclick = () => {
        const code = $('meta-code');
        const wrap = !code.classList.contains('wrap-lines');
        code.classList.toggle('wrap-lines', wrap);
        $('meta-code-wrap').setAttribute('aria-pressed', String(wrap));
        $('meta-code-wrap').textContent = `Wrap lines: ${wrap ? 'on' : 'off'}`;
    };
    $('meta-code-copy').onclick = async () => {
        const content = $('meta-code').textContent;
        try {
            await navigator.clipboard.writeText(content);
            $('meta-code-status').textContent = 'Copied to clipboard';
        }
        catch {
            const fallback = document.createElement('textarea');
            fallback.value = content;
            fallback.style.position = 'fixed';
            fallback.style.opacity = '0';
            document.body.append(fallback);
            fallback.select();
            const copied = document.execCommand('copy');
            fallback.remove();
            $('meta-code-status').textContent = copied ? 'Copied to clipboard' : 'Clipboard unavailable';
        }
    };
    $('meta-code-download').onclick = () => {
        const content = $('meta-code').textContent;
        const file = $('meta-code-download').dataset.filename || 'graphimo-source.txt';
        const mime = file.endsWith('.json') ? 'application/json' : 'text/x-python';
        const url = URL.createObjectURL(new Blob([content], {type: `${mime};charset=utf-8`}));
        const link = el('a');
        link.href = url;
        link.download = file;
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        $('meta-code-status').textContent = `Downloaded ${file}`;
    };
    $('meta-code-close').onclick = () => $('meta-code-dialog').close();

const metaWork = $('meta-work');
metaWork.addEventListener('pointerdown', event => {
    if (event.button !== 0 || event.target.closest('.meta-layer, #meta-edges, .meta-left, .meta-right, .meta-toolbar, .meta-dock, .meta-skip-connections, .dialog-head'))
        return;
    panGesture = { pointerId: event.pointerId, x: event.clientX, y: event.clientY, cameraX, cameraY };
    cameraInteraction++;
    metaWork.setPointerCapture(event.pointerId);
    metaWork.classList.add('panning');
    event.preventDefault();
});
metaWork.addEventListener('pointermove', event => {
    if (panGesture?.pointerId !== event.pointerId)
        return;
    cameraX = panGesture.cameraX + event.clientX - panGesture.x;
    cameraY = panGesture.cameraY + event.clientY - panGesture.y;
    applyCamera();
});
function finishMetaPan(event) {
    if (panGesture?.pointerId !== event.pointerId)
        return;
    panGesture = null;
    metaWork.classList.remove('panning');
}
metaWork.addEventListener('pointerup', finishMetaPan);
metaWork.addEventListener('pointercancel', finishMetaPan);

window.addEventListener('resize', () => requestAnimationFrame(() => {
    reflowMetaLayout();
    fitLayers();
}));

$('meta-library').onclick = () => toggleMetaDrawer('library', 'meta-left');
$('meta-inspector').onclick = () => toggleMetaDrawer('inspector', 'meta-right');
iconButton($('meta-library'), 'panel', 'Layer library');
iconButton($('meta-inspector'), 'settings', 'Layer inspector');
