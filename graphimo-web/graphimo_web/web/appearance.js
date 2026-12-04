// Presentation-only helpers shared by graph and MetaBlock surfaces.
export function icon(name, className = '') {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('class', `icon ${className}`);
    svg.setAttribute('aria-hidden', 'true');
    const use = document.createElementNS(svg.namespaceURI, 'use');
    use.setAttribute('href', `/assets/icons.svg#${name}`);
    svg.append(use);
    return svg;
}

export function iconButton(button, name, label) {
    button.replaceChildren(icon(name));
    button.classList.add('icon-button');
    button.title = label;
    button.setAttribute('aria-label', label);
    return button;
}

export function roleIcon(kind) {
    return ({ group: 'group', meta: 'metablock', boundary: 'control', control: 'control' })[kind] || 'node_instance';
}

export function displayFunctionName(name) {
    return String(name).replace(/_[0-9a-f]{6}$/i, '');
}


// Shared wire geometry for root and nested graphs.
export function wireGeometry(ax, ay, bx, by) {
    const direction = bx < ax ? -1 : 1;
    const bend = Math.max(52, Math.abs(bx - ax) * .42);
    const controlX = bx - direction * bend;
    const angle = Math.atan2(by - ay, bx - controlX);
    const wing = (side) => `${bx - 6.5 * Math.cos(angle + side * .5)} ${by - 6.5 * Math.sin(angle + side * .5)}`;
    return {
        curve: `M ${ax} ${ay} C ${ax + direction * bend} ${ay}, ${controlX} ${by}, ${bx} ${by}`,
        arrow: `M ${wing(-1)} L ${bx} ${by} L ${wing(1)}`,
    };
}
export function edgePath(svg, d, className = '') {
    const path = document.createElementNS(svg.namespaceURI, 'path');
    path.setAttribute('d', d);
    if (className) path.setAttribute('class', className);
    svg.append(path);
    return path;
}
// Do not expose generated Python identifiers as connection values.
export function upstreamPreview(instances, edge) {
    const runtime = instances.find(n => n.id === edge.source)?.runtime;
    if (!runtime || runtime.status !== 'valid') return '';
    const port = runtime.ports?.[edge.output];
    if (!port) return '';
    if (port.shape) {
        const type = String(port.type || 'array').split('.').pop();
        const label = type === 'DataFrame' ? 'DF' : type;
        return `${label}·${port.shape.join('×')}`;
    }
    if (port.text !== undefined && port.text !== null && String(port.text) !== '') {
        const text = String(port.text);
        if (/^(?:builtins|torch|numpy|pandas|graphimo_models)(?:\.[A-Za-z_]\w*)+$/.test(text))
            return text.split('.').pop();
        return text.length > 120 ? text.slice(0, 117) + '…' : text;
    }
    return String(port.type || '').split('.').pop();
}
