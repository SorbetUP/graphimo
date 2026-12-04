/* Runs only inside the opaque-origin, sandboxed widget document. */
(() => {
    'use strict';
    const root = document.getElementById('widget-root');
    const controller = new AbortController();
    let channel = null, model = null, cleanup = [];
    const send = (type, props = {}) => parent.postMessage({ graphimoWidget: channel, type, ...props }, '*');
    function fromBase64(s) {
        const bytes = Uint8Array.from(atob(s), x => x.charCodeAt(0));
        return new DataView(bytes.buffer);
    }
    function toBase64(v) {
        const bytes = v instanceof ArrayBuffer ? new Uint8Array(v) : new Uint8Array(v.buffer, v.byteOffset, v.byteLength);
        let out = '';
        for (let i = 0; i < bytes.length; i += 8192)
            out += String.fromCharCode(...bytes.subarray(i, i + 8192));
        return btoa(out);
    }
    function decode(v) {
        if (v && typeof v === 'object') {
            if (Object.hasOwn(v, '_graphimo_binary'))
                return fromBase64(v._graphimo_binary);
            if (Array.isArray(v))
                return v.map(decode);
            return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, decode(x)]));
        }
        return v;
    }
    function encode(v, path, paths, buffers) {
        if (v instanceof ArrayBuffer || ArrayBuffer.isView(v)) {
            paths.push(path);
            buffers.push(toBase64(v));
            return null;
        }
        if (Array.isArray(v))
            return v.map((x, i) => encode(x, [...path, i], paths, buffers));
        if (v && typeof v === 'object')
            return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, encode(x, [...path, k], paths, buffers)]));
        return v;
    }
    const fingerprint = v => JSON.stringify(v, (_k, x) => x instanceof ArrayBuffer || ArrayBuffer.isView(x) ? { _graphimo_binary: toBase64(x) } : x);
    function makeModel(initial) {
        let state = decode(initial), pending = {}, events = new Map();
        function emit(name, ...args) {
            for (const [fn, ctx] of [...(events.get(name) || [])])
                try {
                    fn.apply(ctx ?? api, args);
                }
                catch (e) {
                    send('error', { message: String(e) });
                }
        }
        function update(values, local = false) {
            let changed = false;
            for (const [k, v] of Object.entries(values)) {
                if (fingerprint(state[k]) === fingerprint(v))
                    continue;
                state[k] = v;
                changed = true;
                if (local)
                    pending[k] = v;
                emit('change:' + k, api, v);
            }
            if (changed)
                emit('change', api);
        }
        const api = { get: k => state[k], set(k, v) {
                update(typeof k === 'string' ? { [k]: v } : k, true);
                return api;
            }, on(name, fn, ctx) {
                for (const n of name.split(/\s+/)) {
                    const a = events.get(n) || [];
                    a.push([fn, ctx]);
                    events.set(n, a);
                }
                return api;
            }, off(name, fn, ctx) {
                for (const n of name ? name.split(/\s+/) : [...events.keys()])
                    events.set(n, (events.get(n) || []).filter(([f, c]) => (fn && f !== fn) || (ctx && c !== ctx)));
                return api;
            }, save_changes() {
                const paths = [], buffers = [], state = encode(pending, [], paths, buffers);
                pending = {};
                if (Object.keys(state).length)
                    send('update', { state, buffer_paths: paths, buffers });
            }, send(content, callbacks, buffers = []) {
                send('custom', { content, buffers: Array.from(buffers, toBase64) });
            }, _receive(next) {
                const decoded = decode(next);
                for (const k of Object.keys(pending))
                    delete decoded[k];
                update(decoded);
            }, _custom(content, buffers) {
                emit('msg:custom', content, buffers.map(x => fromBase64(x).buffer));
            } };
        return api;
    }
    async function loadModule(code) {
        if (/^https:\/\/[^\s]+$/.test(code.trim()))
            return import(code.trim());
        const url = URL.createObjectURL(new Blob([code], { type: 'text/javascript' }));
        try {
            return await import(url);
        }
        finally {
            URL.revokeObjectURL(url);
        }
    }
    function css(code) {
        if (!code)
            return;
        if (/^https:\/\/[^\s]+$/.test(code.trim())) {
            const link = document.createElement('link');
            link.rel = 'stylesheet';
            link.href = code.trim();
            document.head.append(link);
        }
        else {
            const style = document.createElement('style');
            style.textContent = code;
            document.head.append(style);
        }
    }
    async function init(data) {
        if (data.mode === 'anywidget') {
            model = makeModel(data.state);
            css(data.state._css);
            const module = await loadModule(data.state._esm);
            let afm = module.default ?? module;
            if (typeof afm === 'function')
                afm = await afm();
            if (typeof afm.render !== 'function')
                throw Error('Widget module must export render or default {render}');
            const props = { model, signal: controller.signal };
            const initialized = await afm.initialize?.(props);
            if (typeof initialized === 'function')
                cleanup.push(initialized);
            const rendered = await afm.render({ ...props, el: root, exports: typeof initialized === 'object' ? initialized : undefined });
            if (typeof rendered === 'function')
                cleanup.push(rendered);
        }
        else if (data.mode === 'javascript') {
            // A native DOM element, not a JupyterLab/jQuery global. No parent access.
            globalThis.element = root;
            await loadModule(data.code);
        }
        else if (data.mode === 'html') {
            // HTML and scripts run only in the isolated document after explicit consent.
            const template = document.createElement('template');
            template.innerHTML = data.code;
            const scripts = [...template.content.querySelectorAll('script')].filter(s => !s.type || ['text/javascript', 'application/javascript', 'module'].includes(s.type));
            const specs = scripts.map(s => ({ src: s.getAttribute('src'), code: s.textContent, type: s.type }));
            scripts.forEach(s => s.remove());
            root.append(template.content);
            for (const spec of specs) {
                if (spec.type === 'module') {
                    await loadModule(spec.src || spec.code);
                    continue;
                }
                if (spec.src && !/^https:\/\//.test(spec.src))
                    throw Error('Only absolute HTTPS script URLs are supported');
                const url = spec.src || URL.createObjectURL(new Blob([spec.code], { type: 'text/javascript' }));
                try {
                    await new Promise((resolve, reject) => {
                        const s = document.createElement('script');
                        s.src = url;
                        s.onload = resolve;
                        s.onerror = () => reject(Error('Notebook script could not be loaded'));
                        root.append(s);
                    });
                }
                finally {
                    if (!spec.src)
                        URL.revokeObjectURL(url);
                }
            }
        }
        else
            throw Error('Unknown widget mode');
        send('mounted');
    }
    addEventListener('message', async (event) => {
        if (event.source !== parent || !event.data || typeof event.data.graphimoWidget !== 'string')
            return;
        const d = event.data;
        if (channel === null && d.type === 'init') {
            channel = d.graphimoWidget;
            try {
                await init(d);
            }
            catch (e) {
                root.textContent = 'Widget error: ' + e.message;
                send('error', { message: e.message });
            }
            return;
        }
        if (d.graphimoWidget !== channel)
            return;
        if (d.type === 'state' && model) {
            model._receive(d.state);
            for (const item of d.events || [])
                model._custom(item.content, item.buffers || []);
        }
        if (d.type === 'disabled') {
            root.inert = !!d.value;
        }
        if (d.type === 'error')
            root.setAttribute('data-error', d.message);
    });
    addEventListener('pagehide', () => {
        controller.abort();
        for (const fn of cleanup.reverse())
            try {
                fn();
            }
            catch {
            }
        ;
    });
    new ResizeObserver(() => {
        if (channel)
            send('resize', { height: Math.ceil(root.getBoundingClientRect().height + 12) });
    }).observe(root);
    addEventListener('error', e => {
        if (channel)
            send('error', { message: e.message || 'Widget script failed' });
    });
    addEventListener('unhandledrejection', e => {
        if (channel)
            send('error', { message: String(e.reason) });
    });
    // The initial about:blank document can fire iframe load before the real
    // sandboxed document is ready. A source-checked handshake prevents the
    // parent's init message from being sent to that transient document.
    parent.postMessage({ graphimoWidgetReady: true }, '*');
})();
