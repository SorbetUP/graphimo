// A notebook MIME renderer with explicit trust boundaries.
import { customOutput, isCustomWidget } from './custom-widgets.js';
import { element as make } from './dom.js';
const MIME_WIDGET = 'application/vnd.jupyter.widget-view+json';
const allowed = new Set('A ABBR B BLOCKQUOTE BR CAPTION CODE COL COLGROUP DD DEL DETAILS DIV DL DT EM H1 H2 H3 H4 H5 H6 HR I IMG KBD LI MARK OL P PRE S SAMP SMALL SPAN STRONG SUB SUMMARY SUP TABLE TBODY TD TH THEAD TFOOT TR U UL VAR'.split(' '));
function cleanHtml(html) {
    const doc = new DOMParser().parseFromString(String(html), 'text/html'), out = document.createDocumentFragment();
    function copy(n, parent) {
        if (n.nodeType === 3) {
            parent.append(document.createTextNode(n.textContent));
            return;
        }
        if (n.nodeType !== 1)
            return;
        if (['SCRIPT', 'STYLE', 'IFRAME', 'OBJECT', 'EMBED', 'FORM', 'INPUT', 'BUTTON', 'LINK', 'META', 'BASE', 'SVG', 'MATH'].includes(n.tagName))
            return;
        if (!allowed.has(n.tagName)) {
            for (const ch of n.childNodes)
                copy(ch, parent);
            return;
        }
        const e = make(n.tagName.toLowerCase());
        for (const k of ['title', 'alt', 'colspan', 'rowspan', 'scope'])
            if (n.hasAttribute(k))
                e.setAttribute(k, n.getAttribute(k));
        if (n.tagName === 'IMG') {
            const src = n.getAttribute('src') || '';
            if (/^data:image\/(png|jpeg|gif|webp);base64,[A-Za-z0-9+/=\s]+$/.test(src)) {
                e.src = src;
            }
            else
                return;
        }
        if (n.tagName === 'A') {
            const href = n.getAttribute('href') || '';
            if (/^https?:\/\//i.test(href)) {
                e.href = href;
                e.target = '_blank';
                e.rel = 'noopener noreferrer';
            }
        } // keep only harmless visual style properties, never URLs or positioning
        for (const k of ['color', 'backgroundColor', 'fontWeight', 'fontStyle', 'textAlign', 'whiteSpace', 'borderColor', 'borderWidth', 'borderStyle', 'padding', 'margin', 'fontSize']) {
            const v = n.style?.[k];
            if (v && !/url\(|expression\(/i.test(v))
                e.style[k] = v;
        }
        for (const ch of n.childNodes)
            copy(ch, e);
        parent.append(e);
    }
    for (const n of doc.body.childNodes)
        copy(n, out);
    return out;
}
export function renderTable(table, expanded = false) {
    const box = make('div', 'table-view');
    const toolbar = make('div', 'table-toolbar'), filter = make('input');
    filter.type = 'search';
    filter.placeholder = 'Filter rows…';
    filter.setAttribute('aria-label', 'Filter table');
    const pager = make('span', 'table-count');
    const prev = make('button', '', '‹'), next = make('button', '', '›'), csv = make('button', '', 'CSV');
    const tableBox = make('div', 'table-scroll');
    const t = make('table');
    tableBox.append(t);
    // Keep card previews compact enough that result-heavy blocks do not
    // collide with the next canvas row. The expanded result dialog still
    // exposes a larger page and CSV export retains the complete table.
    const columns = table.columns || [], rows = table.rows || [];
    // Keep larger results compact in a canvas card, but show a small result
    // (such as the four model comparison rows) in one glance without paging.
    const pageSize = expanded ? 30 : rows.length <= 4 ? Math.max(1, rows.length) : 2;
    let page = 0, sort = -1, desc = false;
    const values = () => {
        let data = rows.filter(row => row.some(v => String(v ?? '').toLowerCase().includes(filter.value.toLowerCase())));
        if (sort >= 0)
            data = [...data].sort((a, b) => {
                const x = a[sort], y = b[sort], r = typeof x === 'number' && typeof y === 'number' ? x - y : String(x ?? '').localeCompare(String(y ?? ''));
                return desc ? -r : r;
            });
        return data;
    };
    function redraw() {
        const data = values(), pages = Math.max(1, Math.ceil(data.length / pageSize));
        page = Math.min(page, pages - 1);
        t.replaceChildren();
        const head = make('thead'), hr = make('tr');
        columns.forEach((name, i) => {
            const th = make('th', '', String(name) + (i === sort ? (desc ? ' ↓' : ' ↑') : ''));
            th.tabIndex = 0;
            th.onclick = () => {
                if (sort === i)
                    desc = !desc;
                else {
                    sort = i;
                    desc = false;
                }
                page = 0;
                redraw();
            };
            th.onkeydown = e => {
                if (e.key === 'Enter')
                    th.click();
            };
            hr.append(th);
        });
        head.append(hr);
        t.append(head);
        const body = make('tbody');
        for (const row of data.slice(page * pageSize, (page + 1) * pageSize)) {
            const tr = make('tr');
            for (const v of row) {
                const text = v === null ? '—' : typeof v === 'object' ? JSON.stringify(v) : String(v);
                const cell = make('td', '', text);
                cell.title = text;
                cell.setAttribute('aria-label', text);
                tr.append(cell);
            }
            body.append(tr);
        }
        t.append(body);
        pager.textContent = `${data.length} / ${table.total_rows ?? rows.length} rows · ${page + 1}/${pages}`;
        prev.disabled = page === 0;
        next.disabled = page + 1 === pages;
    }
    ;
    filter.oninput = () => {
        page = 0;
        redraw();
    };
    prev.onclick = () => {
        page--;
        redraw();
    };
    next.onclick = () => {
        page++;
        redraw();
    };
    csv.onclick = () => {
        const esc = v => '"' + String(v ?? '').replace(/"/g, '""') + '"';
        const blob = new Blob([[columns, ...values()].map(row => row.map(esc).join(',')).join('\n')], { type: 'text/csv' });
        const url = URL.createObjectURL(blob), a = make('a');
        a.href = url;
        a.download = 'graphimo-preview.csv';
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 2000);
    };
    toolbar.append(filter, csv);
    const foot = make('div', 'table-toolbar');
    foot.append(prev, pager, next);
    box.append(toolbar, tableBox, foot);
    redraw();
    return box;
}
function jsonTree(value, label = '') {
    if (value === null || typeof value !== 'object')
        return make('span', 'json-leaf', `${label ? label + ': ' : ''}${JSON.stringify(value)}`);
    const d = make('details', 'json-tree'), entries = Object.entries(value);
    d.open = !label;
    d.append(make('summary', '', `${label ? label + ' ' : ''}${Array.isArray(value) ? 'Array' : 'Object'} (${entries.length})`));
    const inner = make('div', 'json-children');
    for (const [k, v] of entries.slice(0, 200)) {
        inner.append(jsonTree(v, k));
    }
    if (entries.length > 200)
        inner.append(make('small', '', 'Preview limited to 200 entries per level'));
    d.append(inner);
    return d;
}
let plotlyPromise;
function plotly() {
    if (window.Plotly)
        return Promise.resolve(window.Plotly);
    if (!plotlyPromise)
        plotlyPromise = new Promise((resolve, reject) => {
            const s = make('script');
            s.src = '/vendor/plotly.js';
            s.onload = () => resolve(window.Plotly);
            s.onerror = () => reject(Error('Plotly unavailable — install the plotly package'));
            document.head.append(s);
        });
    return plotlyPromise;
}
function widget(modelId, ctx, depth = 0) {
    const s = ctx.widgets?.[modelId], box = make('div', 'widget');
    if (!s || depth > 8) {
        box.append(make('small', '', 'Widget is unavailable. Rerun its node.'));
        return box;
    }
    if (isCustomWidget(s))
        return customOutput({ id: modelId, state: s, code: s._esm, ctx, mode: 'anywidget' });
    const model = s._model_name || '', label = s.description || '', disabled = !!s.disabled || ctx.disabled;
    const send = state => ctx.widget(modelId, state, false);
    const action = () => ctx.widget(modelId, null, true);
    if (label)
        box.append(make('label', 'widget-label', label));
    let control;
    const linked = v => typeof v === 'string' && v.startsWith('IPY_MODEL_') ? v.slice(10) : null;
    const change = (key, fn = x => x) => {
        control.onchange = () => send({ [key]: fn(control.value) });
    };
    if (['IntSliderModel', 'FloatSliderModel', 'IntRangeSliderModel', 'FloatRangeSliderModel', 'FloatLogSliderModel'].includes(model)) {
        const range = Array.isArray(s.value);
        const values = range ? s.value : [s.value];
        for (let i = 0; i < values.length; i++) {
            const row = make('div', 'slider-row'), input = make('input');
            input.type = 'range';
            input.min = s.min ?? 0;
            input.max = s.max ?? 100;
            input.step = s.step ?? 1;
            input.value = model === 'FloatLogSliderModel' ? Math.log(Number(values[i])) / Math.log(s.base || 10) : values[i];
            input.disabled = disabled;
            const number = make('span', 'slider-value', String(values[i]));
            const actual = () => model === 'FloatLogSliderModel' ? (s.base || 10) ** Number(input.value) : Number(input.value);
            input.oninput = () => number.textContent = String(Number(actual().toPrecision(6)));
            input.onchange = () => {
                if (range) {
                    const v = [...values];
                    v[i] = actual();
                    send({ value: v.sort((a, b) => a - b) });
                }
                else
                    send({ value: actual() });
            };
            row.append(input, number);
            box.append(row);
        }
        return box;
    }
    if (['TextModel', 'TextareaModel', 'PasswordModel', 'ComboboxModel'].includes(model)) {
        control = make(model === 'TextareaModel' ? 'textarea' : 'input');
        if (model === 'PasswordModel')
            control.type = 'password';
        control.value = s.value ?? '';
        control.placeholder = s.placeholder || '';
        change('value');
        control.onkeydown = e => {
            if (e.key === 'Enter' && model !== 'TextareaModel')
                control.blur();
        };
    }
    else if (['IntTextModel', 'FloatTextModel', 'BoundedIntTextModel', 'BoundedFloatTextModel'].includes(model)) {
        control = make('input');
        control.type = 'number';
        control.step = model.includes('Int') ? '1' : 'any';
        if (s.min !== undefined)
            control.min = s.min;
        if (s.max !== undefined)
            control.max = s.max;
        control.value = s.value ?? 0;
        change('value', Number);
    }
    else if (['CheckboxModel', 'ToggleButtonModel', 'ValidModel'].includes(model)) {
        control = make('input');
        control.type = 'checkbox';
        control.checked = !!s.value;
        control.onchange = () => send({ value: control.checked });
        if (model === 'ValidModel')
            control.disabled = true;
    }
    else if (['DropdownModel', 'SelectModel', 'RadioButtonsModel', 'ToggleButtonsModel', 'SelectionSliderModel', 'SelectMultipleModel'].includes(model)) {
        const labels = s._options_labels || [];
        control = make('select');
        control.multiple = model === 'SelectMultipleModel';
        labels.forEach((x, i) => {
            const o = make('option', '', x);
            o.value = String(i);
            o.selected = Array.isArray(s.index) ? s.index.includes(i) : s.index === i;
            control.append(o);
        });
        control.onchange = () => send({ index: control.multiple ? [...control.selectedOptions].map(x => Number(x.value)) : Number(control.value) });
    }
    else if (model === 'ButtonModel') {
        control = make('button', '', s.description || 'Run');
        control.onclick = action;
        box.replaceChildren();
    }
    else if (model === 'ColorPickerModel') {
        control = make('input');
        control.type = 'color';
        control.value = s.value || '#000000';
        change('value');
    }
    else if (model === 'DatePickerModel') {
        control = make('input');
        control.type = 'date';
        if (s.value)
            control.value = `${s.value.year}-${String(s.value.month + 1).padStart(2, '0')}-${String(s.value.date).padStart(2, '0')}`;
        control.onchange = () => {
            const [year, month, date] = control.value.split('-').map(Number);
            send({ value: control.value ? { year, month: month - 1, date } : null });
        };
    }
    else if (['IntProgressModel', 'FloatProgressModel'].includes(model)) {
        control = make('progress');
        control.max = (s.max ?? 100) - (s.min ?? 0);
        control.value = (s.value ?? 0) - (s.min ?? 0);
        box.append(control, make('span', '', String(s.value)));
        return box;
    }
    else if (['HTMLModel', 'HTMLMathModel', 'LabelModel'].includes(model)) {
        if (model === 'LabelModel')
            box.append(make('span', '', s.value));
        else
            box.append(cleanHtml(s.value || ''));
        return box;
    }
    else if (model === 'ImageModel') {
        box.append(make('small', '', 'Binary widget image not supported; use IPython.display.Image or return a PIL image.'));
        return box;
    }
    else if (['VBoxModel', 'HBoxModel', 'BoxModel', 'GridBoxModel', 'TabModel', 'AccordionModel', 'StackModel'].includes(model)) {
        const children = (s.children || []).map(linked).filter(Boolean);
        if (['TabModel', 'AccordionModel', 'StackModel'].includes(model)) {
            const tabs = make('div', 'widget-tabs');
            const body = make('div');
            let ix = s.selected_index ?? 0;
            function show(i) {
                ix = i;
                body.replaceChildren(widget(children[i], ctx, depth + 1));
            }
            children.forEach((id, i) => {
                const b = make('button', '', s.titles?.[i] || `Tab ${i + 1}`);
                b.onclick = () => show(i);
                tabs.append(b);
            });
            box.append(tabs, body);
            if (children.length)
                show(Math.max(0, Math.min(ix, children.length - 1)));
        }
        else {
            const body = make('div', model === 'HBoxModel' ? 'widget-horizontal' : 'widget-vertical');
            children.forEach(id => body.append(widget(id, ctx, depth + 1)));
            box.append(body);
        }
        return box;
    }
    else if (model === 'OutputModel') {
        for (const o of s.outputs || []) {
            const data = o.data || { 'text/plain': o.text || o.traceback?.join('\n') || '' };
            box.append(renderMime(data, ctx));
        }
        return box;
    }
    else {
        box.append(make('small', '', `Unsupported widget model: ${model || 'custom JavaScript'}. Use the standard notebook or a supported widget.`));
        return box;
    }
    if (control) {
        control.disabled = control.disabled || disabled;
        control.setAttribute('aria-label', label || model);
        box.append(control);
    }
    return box;
}
export function renderMime(o, ctx = {}) {
    const box = make('div', 'mime-output');
    if (o[MIME_WIDGET]) {
        box.append(widget(o[MIME_WIDGET].model_id, ctx));
        return box;
    }
    if (o['application/vnd.plotly.v1+json']) {
        const graph = make('div', 'plotly-output');
        graph.style.height = ctx.expanded ? '340px' : '190px';
        box.append(graph);
        const spec = o['application/vnd.plotly.v1+json'];
        plotly().then(P => {
            if (!graph.isConnected)
                return;
            const layout = { ...(spec.layout || {}), autosize: true, height: ctx.expanded ? 340 : 190, width: undefined, margin: { l: 40, r: 12, t: 30, b: 35 }, paper_bgcolor: 'transparent', plot_bgcolor: 'transparent', font: { color: getComputedStyle(document.body).color, size: 10 } };
            return P.newPlot(graph, spec.data || [], layout, { responsive: true, displaylogo: false, scrollZoom: false });
        }).catch(e => {
            graph.textContent = e.message;
            box.append(jsonTree(spec));
        });
        return box;
    }
    if (o['application/vnd.graphimo.table+json']) {
        box.append(renderTable(o['application/vnd.graphimo.table+json'], ctx.expanded));
        return box;
    }
    for (const type of ['image/png', 'image/jpeg', 'image/gif', 'image/svg+xml'])
        if (o[type]) {
            const im = make('img');
            im.alt = 'Notebook image';
            im.src = type === 'image/svg+xml' ? 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(o[type]) : `data:${type};base64,${o[type]}`;
            im.onload = () => ctx.resize?.();
            box.append(im);
            return box;
        }
    if (o['application/javascript'] || o['text/javascript']) {
        box.append(customOutput({ code: o['application/javascript'] || o['text/javascript'], ctx, mode: 'javascript' }));
        return box;
    }
    if (o._markdown_html) {
        box.classList.add('notebook-html');
        box.append(cleanHtml(o._markdown_html));
        return box;
    }
    if (o['text/html']) {
        box.classList.add('notebook-html');
        box.append(cleanHtml(o['text/html']));
        if (/<script\b/i.test(o['text/html']))
            box.append(customOutput({ code: o['text/html'], ctx, mode: 'html' }));
        return box;
    }
    if (o['text/latex']) {
        box.append(make('div', 'math-output', o['text/latex']));
        return box;
    }
    if (o['text/markdown']) {
        box.append(make('pre', 'markdown-fallback', o['text/markdown']));
        return box;
    }
    if (o['application/json'] !== undefined) {
        box.append(jsonTree(o['application/json']));
        return box;
    }
    for (const type of ['application/vnd.vega.v5+json', 'application/vnd.vegalite.v4+json', 'application/vnd.vegalite.v5+json'])
        if (o[type]) {
            box.append(make('small', '', 'Vega specification (install vl-convert-python for rendered preview)'), jsonTree(o[type]));
            return box;
        }
    for (const type of ['audio/wav', 'audio/mpeg', 'video/mp4'])
        if (o[type]) {
            const media = make(type.startsWith('audio') ? 'audio' : 'video');
            media.controls = true;
            media.src = `data:${type};base64,${o[type]}`;
            box.append(media);
            return box;
        }
    if (o['application/pdf']) {
        const b = make('button', '', 'Open PDF output');
        b.onclick = () => {
            const a = make('a');
            a.href = 'data:application/pdf;base64,' + o['application/pdf'];
            a.download = 'output.pdf';
            a.click();
        };
        box.append(b);
        return box;
    }
    if (o['text/plain'] !== undefined) {
        const pre = make('pre', o._error ? 'error-output' : o._stream === 'stderr' ? 'stderr-output' : '', String(o['text/plain']).replace(/\x1b\[[0-9;]*m/g, ''));
        box.append(pre);
    }
    return box;
}
