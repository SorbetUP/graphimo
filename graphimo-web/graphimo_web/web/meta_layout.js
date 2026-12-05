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

    // Deep branched DAGs read better as downward topological stages with
    // parallel branches side by side. This preserves one flow direction
    // through sibling branches and their merge nodes. Deep simple chains use
    // the compact wrapped layout below.
    const verticalFlow = maxDepth >= 10 && maxDepth <= 18 && widestStage >= 3;
    if (verticalFlow) {
        const laneX = {};
        const laneStep = 282;
        // Keep enough room between vertically connected operator cards for
        // the input/output badges and sockets to remain visually distinct.
        const stageStep = 184;
        for (let depth = 0; depth <= maxDepth; depth++) {
            const stage = byDepth[depth] || [];
            const ordered = stage.map((element, index) => {
                const parents = edges
                    .filter(edge => edge.target.element_id === element.id)
                    .map(edge => laneX[edge.source.element_id])
                    .filter(Number.isFinite);
                return {
                    element,
                    index,
                    parents,
                    barycenter: parents.length ? parents.reduce((sum, x) => sum + x, 0) / parents.length : 0,
                };
            }).sort((a, b) => a.barycenter - b.barycenter || a.index - b.index);
            ordered.forEach(({ element, parents, barycenter }, rank) => {
                const current = position(element, {
                    // A merge sits in the lane of its rightmost input. The
                    // other branch enters from the side; this keeps the V
                    // branch straight into attention_value instead of making
                    // both Q and V travel diagonally toward an averaged point.
                    x: stage.length === 1
                        ? (parents.length ? Math.max(...parents) : 22)
                        : 22 + rank * laneStep,
                    y: 25 + depth * stageStep,
                });
                laneX[element.id] = current.x;
            });
        }
        return { positions, maxDepth, widestStage, verticalFlow, wrapColumns: 0 };
    }

    const wrapColumns = maxDepth >= 10 ? (viewportWidth < 900 ? 3 : 5) : 0;
    const bandRows = {}, bandTop = {};
    if (wrapColumns) {
        for (const [depth, count] of Object.entries(counts)) {
            const band = Math.floor(Number(depth) / wrapColumns);
            bandRows[band] = Math.max(bandRows[band] || 0, count);
        }
        const rowStep = wrapColumns === 3 ? 132 : 160;
        const bandGap = wrapColumns === 3 ? 28 : 40;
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
        const rowStep = wrapColumns === 3 ? 132 : 160;
        let automatic = { x: 22 + depth * 282, y: 25 + row * rowStep };
        if (wrapColumns) {
            const band = Math.floor(depth / wrapColumns), slot = depth % wrapColumns;
            const column = band % 2 ? wrapColumns - 1 - slot : slot;
            automatic = { x: 22 + column * 282, y: bandTop[band] + row * rowStep };
        }
        position(element, automatic);
    }
    return { positions, maxDepth, widestStage, verticalFlow, wrapColumns };
}

export function inputPortSide(model, positions, element, inputIndex) {
    const input = element.inputs?.[inputIndex];
    if (!input) return 'left';
    const edge = (model.edges || []).find(item =>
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
    if (element.outputs?.[inputIndex]) return 'left';
    return source && target && source.x >= target.x ? 'right' : 'left';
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
    return outgoing.length === 1 && target && target.y > source.y && Math.abs(target.x - source.x) < 40 ? 'bottom' : 'right';
}
