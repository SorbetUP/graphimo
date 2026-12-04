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
export function wireGeometry(ax, ay, bx, by, arrowSize = 6.5) {
    const vertical = Math.abs(bx - ax) < 80 && Math.abs(by - ay) >= 80;
    const direction = bx < ax ? -1 : 1;
    const verticalDirection = by < ay ? -1 : 1;
    const bend = Math.max(52, Math.abs(bx - ax) * .42);
    const controlX = vertical ? bx : bx - direction * bend;
    const controlY = vertical ? by - verticalDirection * bend : by;
    const startControlX = vertical ? ax : ax + direction * bend;
    const startControlY = vertical ? ay + verticalDirection * bend : ay;
    const angle = Math.atan2(by - controlY, bx - controlX);
    const wing = (side) => `${bx - arrowSize * Math.cos(angle + side * .5)} ${by - arrowSize * Math.sin(angle + side * .5)}`;
    return {
        curve: `M ${ax} ${ay} C ${startControlX} ${startControlY}, ${controlX} ${controlY}, ${bx} ${by}`,
        arrow: `M ${wing(-1)} L ${bx} ${by} L ${wing(1)}`,
    };
}

// Route skip/residual connections through the clearest horizontal channel,
// instead of letting a long Bézier pass through intermediate layer cards.
export function routeWireAroundBoxes(ax, ay, bx, by, boxes = [], arrowSize = 6.5, usedLanes = []) {
    const minX = Math.min(ax, bx), maxX = Math.max(ax, bx);
    const minY = Math.min(ay, by), maxY = Math.max(ay, by);
    const blockers = boxes.filter(box => box.right > minX + 12 && box.left < maxX - 12 && box.bottom > minY - 40 && box.top < maxY + 40);
    if (!blockers.length) return { ...wireGeometry(ax, ay, bx, by, arrowSize), lane: null };

    const direction = bx < ax ? -1 : 1;
    const startX = ax + direction * 22, endX = bx - direction * 22;
    const bounds = blockers;
    const top = Math.min(...bounds.map(box => box.top)), bottom = Math.max(...bounds.map(box => box.bottom));
    const candidates = new Set([top - 18, bottom + 18, (ay + by) / 2]);
    for (const box of blockers) {
        candidates.add(box.top - 14);
        candidates.add(box.bottom + 14);
    }
    const intervals = blockers.map(box => [box.top, box.bottom]).sort((a, b) => a[0] - b[0]);
    const merged = [];
    for (const interval of intervals) {
        const previous = merged.at(-1);
        if (previous && interval[0] <= previous[1]) previous[1] = Math.max(previous[1], interval[1]);
        else merged.push([...interval]);
    }
    for (let i = 1; i < merged.length; i++) {
        const gap = merged[i][0] - merged[i - 1][1];
        if (gap >= 10) candidates.add((merged[i][0] + merged[i - 1][1]) / 2);
    }
    const pointsFor = lane => [[ax, ay], [startX, ay], [startX, lane], [endX, lane], [endX, by], [bx, by]];
    const intersects = (a, b, box) => {
        if (a[1] === b[1]) return a[1] >= box.top && a[1] <= box.bottom && Math.max(Math.min(a[0], b[0]), box.left) < Math.min(Math.max(a[0], b[0]), box.right);
        return a[0] >= box.left && a[0] <= box.right && Math.max(Math.min(a[1], b[1]), box.top) < Math.min(Math.max(a[1], b[1]), box.bottom);
    };
    let best = null;
    for (const lane of candidates) {
        const points = pointsFor(lane);
        let collisions = 0, length = 0;
        for (let i = 1; i < points.length; i++) {
            length += Math.abs(points[i][0] - points[i - 1][0]) + Math.abs(points[i][1] - points[i - 1][1]);
            for (const box of boxes) if (intersects(points[i - 1], points[i], box)) collisions++;
        }
        const overlap = usedLanes.reduce((penalty, entry) => {
            const priorLane = typeof entry === 'number' ? entry : entry.lane;
            const priorLeft = typeof entry === 'number' ? -Infinity : entry.left;
            const priorRight = typeof entry === 'number' ? Infinity : entry.right;
            const sharedWidth = Math.max(0, Math.min(maxX, priorRight) - Math.max(minX, priorLeft));
            return penalty + (Math.abs(priorLane - lane) < 14 && sharedWidth > 20 ? 250 + sharedWidth * 2 : 0);
        }, 0);
        const score = collisions * 100000 + length + overlap;
        if (!best || score < best.score) best = { lane, points, score };
    }
    const points = best.points;
    const routeLength = points.slice(1).reduce((total, point, index) => total + Math.abs(point[0] - points[index][0]) + Math.abs(point[1] - points[index][1]), 0);
    const straightLength = Math.hypot(bx - ax, by - ay);
    if (best.score >= 100000 || routeLength > straightLength * 1.65) {
        return { ...wireGeometry(ax, ay, bx, by, arrowSize), lane: null, points: null };
    }
    const curve = 'M ' + points.map(point => point.join(' ')).join(' L ');
    const previous = points[points.length - 2];
    const angle = Math.atan2(by - previous[1], bx - previous[0]);
    const wing = side => `${bx - arrowSize * Math.cos(angle + side * .5)} ${by - arrowSize * Math.sin(angle + side * .5)}`;
    return { curve, arrow: `M ${wing(-1)} L ${bx} ${by} L ${wing(1)}`, lane: best.lane, points };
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
    if (port.summary) return String(port.summary).slice(0, 120);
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
