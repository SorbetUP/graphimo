/* Parent side of the sandbox bridge. Never runs output code in the application. */
const frames = new Map(), approved = new Map();
let models = {}, busy = false;
const el = (tag, text) => {
    const a = document.createElement(tag);
    if (text !== undefined)
        a.textContent = text;
    return a;
};
const metadata = s => Object.fromEntries(Object.entries(s).filter(([k]) => !k.startsWith('_graphimo_')));
export const isCustomWidget = s => typeof s?._esm === 'string' && s._esm.trim().length > 0;
export const standardWidgets = s => Object.fromEntries(Object.entries(s || {}).filter(([, v]) => !isCustomWidget(v)));
function notify(f, type, props = {}) {
    f.iframe.contentWindow?.postMessage({ graphimoWidget: f.channel, type, ...props }, '*');
}
function refreshFrame(f) {
    if (!f.iframe.isConnected || !f.ready)
        return;
    if (f.mode === 'anywidget') {
        const s = models[f.id];
        if (!s || s._esm !== f.code || s._css !== f.css) {
            f.status.textContent = 'Widget changed or expired; rerender the output.';
            notify(f, 'disabled', { value: true });
            return;
        }
        const next = metadata(s), key = JSON.stringify(next), events = (s._graphimo_events || []).filter(e => e.seq > f.seq);
        if (key !== f.last || events.length) {
            notify(f, 'state', { state: next, events });
            f.last = key;
            if (events.length)
                f.seq = events.at(-1).seq;
        }
        if (s._graphimo_error)
            f.status.textContent = s._graphimo_error;
    }
    notify(f, 'disabled', { value: busy || f.isDisabled() });
}
export function syncCustomWidgets(next, disabled) {
    models = next || {};
    busy = disabled;
    for (const [channel, f] of frames) {
        if (!f.iframe.isConnected) {
            frames.delete(channel);
            continue;
        }
        refreshFrame(f);
    }
}
addEventListener('message', event => {
    const d = event.data;
    if (!d || event.origin !== 'null')
        return;
    if (d.graphimoWidgetReady === true) {
        const f = [...frames.values()].find(item => item.iframe.isConnected && item.iframe.contentWindow === event.source);
        if (!f || f.initSent)
            return;
        const current = modeState(f);
        if (f.mode === 'anywidget' && !current)
            return;
        f.seq = current?._graphimo_events?.at(-1)?.seq || 0;
        const initial = current ? metadata(current) : null;
        f.last = JSON.stringify(initial);
        f.initSent = true;
        notify(f, 'init', { mode: f.mode, state: initial, code: f.code });
        return;
    }
    if (typeof d.graphimoWidget !== 'string')
        return;
    const f = frames.get(d.graphimoWidget);
    if (!f || !f.iframe.isConnected || event.source !== f.iframe.contentWindow)
        return;
    if (d.type === 'mounted') {
        f.ready = true;
        f.status.textContent = '';
        refreshFrame(f);
        return;
    }
    if (d.type === 'resize') {
        f.iframe.style.height = Math.max(42, Math.min(f.expanded ? 1200 : 500, Number(d.height) || 70)) + 'px';
        f.resize?.();
        return;
    }
    if (d.type === 'error') {
        f.status.textContent = String(d.message).slice(0, 500);
        return;
    }
    if (f.mode !== 'anywidget' || !models[f.id] || models[f.id]._esm !== f.code || f.isDisabled())
        return;
    let payload;
    if (d.type === 'update')
        payload = { id: f.id, state: d.state, buffer_paths: d.buffer_paths, buffers: d.buffers };
    else if (d.type === 'custom')
        payload = { id: f.id, custom: d.content, buffers: d.buffers };
    else
        return;
    try {
        if (JSON.stringify(payload).length > 12 * 1024 * 1024)
            throw Error('Widget message exceeds transport limit');
    }
    catch (e) {
        f.status.textContent = e.message;
        return;
    }
    // Preserve order of updates from a view; never send arbitrary API paths.
    f.queue = f.queue.catch(() => {
    }).then(() => {
        if (!f.iframe.isConnected || f.isDisabled())
            throw Error('Widget session expired');
        return f.send(payload);
    }).catch(e => {
        f.status.textContent = e.message;
    });
});
export function customOutput({ id = null, state = null, code, ctx, mode }) {
    const box = el('div');
    box.className = 'custom-output';
    const status = el('small');
    status.className = 'custom-widget-status';
    const title = el('small', mode === 'anywidget' ? 'Custom AnyWidget' : mode === 'html' ? 'Interactive notebook HTML' : 'Notebook JavaScript');
    box.append(title, status);
    const key = JSON.stringify([mode, code, state?._css || '']);
    function mount(network) {
        const s = mode === 'anywidget' ? (models[id] || state) : null;
        if (mode === 'anywidget' && !s) {
            status.textContent = 'Widget session expired; rerun its node.';
            return;
        }
        const frame = el('iframe');
        frame.title = mode === 'anywidget' ? 'Custom AnyWidget' : 'JavaScript output';
        frame.setAttribute('sandbox', 'allow-scripts');
        frame.referrerPolicy = 'no-referrer';
        frame.style.height = '90px';
        const channel = crypto.randomUUID();
        const f = { channel, id, code, css: s?._css, mode, iframe: frame, status, ready: false, initSent: false, seq: 0, last: '', expanded: ctx.expanded, resize: ctx.resize, isDisabled: () => ctx.isDisabled?.() ?? ctx.disabled, send: ctx.customWidget, queue: Promise.resolve() };
        frames.set(channel, f);
        status.textContent = 'Loading widget…';
        box.replaceChildren(title, status, frame);
        frame.src = network ? '/widget-frame/network' : '/widget-frame/local';
    }
    const previous = approved.get(key);
    if (previous !== undefined && !ctx.historical) {
        mount(previous);
        return box;
    }
    const description = el('small', 'Executable output. Enable only if you trust this notebook or widget.');
    const local = el('button', 'Enable JS (offline)'), online = el('button', 'Enable JS + HTTPS');
    local.onclick = () => {
        approved.set(key, false);
        mount(false);
    };
    online.onclick = () => {
        if (confirm('Allow this widget to load external HTTPS modules and make HTTPS requests? Widget data may be transmitted to those services.')) {
            approved.set(key, true);
            mount(true);
        }
    };
    if (ctx.disabled && mode === 'anywidget') {
        box.append(el('small', 'Widget session unavailable or stale. Rerun its node.'));
    }
    else {
        box.append(description, local, online);
    }
    return box;
}

function modeState(f) {
    const current = f.mode === 'anywidget' ? (models[f.id] || null) : null;
    if (f.mode === 'anywidget' && (!current || current._esm !== f.code)) {
        f.status.textContent = 'Widget session expired; rerun its node.';
        return null;
    }
    return current;
}
