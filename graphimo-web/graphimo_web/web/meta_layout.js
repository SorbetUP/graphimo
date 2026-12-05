// Deterministic presentation-only layout for MetaBlock operator graphs.
// Persisted user positions and current-session drag positions always win.
export function assignMetaPositions(model, viewportWidth, cache = {}) {
    const elements = model.elements || [], edges = model.edges || [], depths = {};
    for (const element of elements)
        depths[element.id] = 0;
    for (let i = 0; i < elements.length; i++) {
        let updated = false;
        for (const edge of edges) {
            const source = edge.source.element_id, target = edge.target.element_id;
            if (source in depths && target in depths && depths[target] < depths[source] + 1 && depths[source] < elements.length - 1) {
                depths[target] = depths[source] + 1;
                updated = true;
            }
        }
        if (!updated)
            break;
    }
    const byDepth = {}, counts = {};
    for (const element of elements) {
        (byDepth[depths[element.id]] ??= []).push(element);
        counts[depths[element.id]] = (counts[depths[element.id]] || 0) + 1;
    }
    const maxDepth = Math.max(0, ...Object.values(depths));
    const widestStage = Math.max(0, ...Object.values(counts));
    const positions = { ...cache };
    const saved = model.layout || {};
    const position = (element, automatic) => {
        positions[element.id] ??= saved[element.id] || automatic;
        return positions[element.id];
    };

    // Long branchy MetaBlocks used to occupy one tall column of stages. Fold
    // those stages into the same snake bands as deep chains so Fit shows the
    // complete operator graph at a useful scale. Sibling branches retain
    // their stable order inside each stage; only their screen orientation
    // changes. The edge renderer handles the row turns and residual routes.
    const compactBranchedFlow = maxDepth >= 10 && maxDepth <= 18 && widestStage >= 3;
    const verticalFlow = false;
    const wrapColumns = maxDepth >= 10
        ? viewportWidth < 480 ? 2 : viewportWidth < 900 ? 3 : viewportWidth < 1240 ? 4 : 5
        : 0;
    const columnStep = wrapColumns >= 5 ? 320 : 282;
    const bandRows = {}, bandTop = {};
    if (wrapColumns) {
        for (const [depth, count] of Object.entries(counts)) {
            const band = Math.floor(Number(depth) / wrapColumns);
            bandRows[band] = Math.max(bandRows[band] || 0, count);
        }
        const rowStep = compactBranchedFlow ? 164 : wrapColumns === 3 ? 132 : 160;
        const bandGap = compactBranchedFlow ? 40 : wrapColumns === 3 ? 28 : 40;
        let y = 25;
        for (let band = 0; band <= Math.floor(maxDepth / wrapColumns); band++) {
            bandTop[band] = y;
            y += (bandRows[band] || 1) * rowStep + bandGap;
        }
    }
    const rows = {};
    for (const element of elements) {
        const depth = depths[element.id], row = rows[depth] || 0;
        rows[depth] = row + 1;
        const rowStep = compactBranchedFlow ? 164 : wrapColumns === 3 ? 132 : 160;
        let automatic = { x: 22 + depth * columnStep, y: 25 + row * rowStep };
        if (wrapColumns) {
            const band = Math.floor(depth / wrapColumns), slot = depth % wrapColumns;
            const column = band % 2 ? wrapColumns - 1 - slot : slot;
            automatic = { x: 22 + column * columnStep, y: bandTop[band] + row * rowStep };
        }
        position(element, automatic);
    }
    return { positions, maxDepth, widestStage, verticalFlow, compactBranchedFlow, wrapColumns };
}

export function inputPortSide(model, positions, element, inputIndex) {
    const input = element.inputs?.[inputIndex];
    if (!input) return 'left';
    const incoming = (model.edges || []).filter(item => item.target.element_id === element.id);
    const edge = incoming.find(item =>
        item.target.element_id === element.id && item.target.port === input.name);
    const source = edge && positions[edge.source.element_id];
    const target = positions[element.id];
    const siblings = edge && (model.edges || []).filter(item =>
        item.source.element_id === edge.source.element_id && item.source.port === edge.source.port);
    const siblingTargets = siblings?.map(item => positions[item.target.element_id]).filter(Boolean) || [];
    const alignedFanout = siblingTargets.length > 1
        && Math.max(...siblingTargets.map(position => position.y)) - Math.min(...siblingTargets.map(position => position.y)) < 40;
    if (source && target && source.y < target.y && (Math.abs(source.x - target.x) < 40 || alignedFanout))
        return 'top';
    const connectedSources = incoming.map(item => positions[item.source.element_id]).filter(Boolean);
    if (element.inputs?.length > 1 && connectedSources.length > 1) {
        const fromRight = connectedSources.every(position => position.x > target.x);
        const fromLeft = connectedSources.every(position => position.x < target.x);
        // A folded graph can place both operands of a merge on the same side.
        // Keep their named ports (left/right) intact, but put both sockets on
        // the side their wires actually approach from instead of making one
        // cable loop around the whole operator card.
        if (fromRight) return 'right';
        if (fromLeft) return 'left';
        return inputIndex === 0 ? 'left' : 'right';
    }
    if (source && target)
        return source.x > target.x ? 'right' : 'left';
    return element.outputs?.[inputIndex] ? 'left' : 'right';
}

export function outputPortSide(model, positions, element, outputIndex) {
    const output = element.outputs?.[outputIndex];
    const source = positions[element.id];
    if (!output || !source)
        return 'right';
    const outgoing = (model.edges || []).filter(edge =>
        edge.source.element_id === element.id && edge.source.port === output.name);
    if (!outgoing.length)
        return 'right';
    const targets = outgoing.map(edge => positions[edge.target.element_id]).filter(Boolean);
    const alignedFanout = targets.length > 1
        && Math.max(...targets.map(position => position.y)) - Math.min(...targets.map(position => position.y)) < 40;
    if (alignedFanout && targets.every(target => target.y > source.y))
        return 'bottom';
    const target = targets[0];
    if (outgoing.length === 1 && target && target.y > source.y && Math.abs(target.x - source.x) < 40)
        return 'bottom';
    if (target && target.x < source.x)
        return 'left';
    return 'right';
}
