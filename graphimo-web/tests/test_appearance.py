"""Static frontend contract; visual and interaction checks live in test_browser.py."""
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
import re
import xml.etree.ElementTree as ET

WEB = Path(__file__).parents[1] / 'graphimo_web' / 'web'


class Elements(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = Counter()
        self.assets = []
        self.attrs = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if 'id' in attrs:
            self.ids[attrs['id']] += 1
            self.attrs[attrs['id']] = attrs
        for key in ('href', 'src'):
            if attrs.get(key, '').startswith('/assets/'):
                self.assets.append(attrs[key].split('#')[0].removeprefix('/assets/'))


def test_ui_ids_and_assets():
    document = Elements()
    document.feed((WEB / 'index.html').read_text())
    assert all(count == 1 for count in document.ids.values())
    for module in ('app.js', 'meta.js'):
        code = (WEB / module).read_text()
        for id_ in re.findall(r"\$\('([\w-]+)'\)", code):
            assert id_ in document.ids, (module, id_)
    assert all((WEB / name).is_file() for name in document.assets)
    for id_ in ('library', 'inspector', 'logs', 'more-menu'):
        assert 'hidden' in document.attrs[id_]['class'].split()


def test_role_icons_and_card_dimensions():
    sprite = ET.parse(WEB / 'icons.svg').getroot()
    ids = {symbol.attrib['id'] for symbol in sprite}
    assert {'graphimo', 'node_instance', 'group', 'control', 'metablock', 'ordinary_python'} <= ids
    css = (WEB / 'style.css').read_text()
    for token in ('--card-width: 260px', '--header-height: 64px', '--port-row: 22px'):
        assert token in css
    assert '@import url(\'./outputs.css\')' in css


def test_no_global_svg_rule_in_metablock():
    css = (WEB / 'outputs.css').read_text()
    assert '.meta-world svg' not in css
    assert '#meta-edges {' in css


def test_upstream_preview_and_edge_geometry():
    """Execute presentation helpers in Node, without a DOM or a running kernel."""
    import shutil
    import subprocess
    import pytest
    node = shutil.which('node')
    if not node:
        pytest.skip('Node.js unavailable')
    script = (WEB / 'appearance.js').read_text() + r'''
import assert from 'node:assert/strict';
const edge = {source: 'a', target: 'b', output: 1};
const instances = [{id: 'a', runtime: {status: 'valid', ports: [{text: 'first'}, {text: '0'}]}}];
assert.equal(upstreamPreview(instances, edge), '0');
instances[0].runtime.status = 'stale';
assert.equal(upstreamPreview(instances, edge), '');
instances[0].runtime.status = 'valid';
assert.equal(upstreamPreview(instances, {...edge, output: 2}), '');
assert.equal(upstreamPreview(instances, {...edge, source: 'missing'}), '');
instances[0].runtime.ports = [{type: 'list', text: 'builtins.list'}];
instances[0].runtime.outputs = [{'application/json': [1, 2, 3]}];
assert.equal(upstreamPreview(instances, {...edge, output: 0}), 'list');
instances[0].runtime.ports[0] = {type: 'Tensor', text: 'torch.Tensor', shape: [2, 4]};
assert.equal(upstreamPreview(instances, {...edge, output: 0}), 'Tensor·2×4');
instances[0].runtime.ports[0] = {type: 'dict', text: 'builtins.dict', summary: 'dict · 3 keys · vision, mae, language'};
assert.equal(upstreamPreview(instances, {...edge, output: 0}), 'dict · 3 keys · vision, mae, language');
assert.equal(displayFunctionName('build_DemoMLP_db35f5'), 'build_DemoMLP');
assert.equal(displayFunctionName('model_prediction'), 'model_prediction');
assert.equal(wireGeometry(0, 0, 100, 30).curve, 'M 0 0 C 52 0, 48 30, 100 30');
const reverseWire = wireGeometry(100, 0, 0, 0);
assert.equal(reverseWire.curve, 'M 100 0 C 48 0, 52 0, 0 0');
assert.ok(Number(reverseWire.arrow.match(/^M ([\d.-]+)/)[1]) > 0, 'reverse edge arrow points back toward its source');
const verticalWire = wireGeometry(10, 0, 10, 200, 12);
assert.equal(verticalWire.curve, 'M 10 0 C 10 52, 10 148, 10 200');
assert.ok(Number(verticalWire.arrow.match(/^M [\d.-]+ ([\d.-]+)/)[1]) < 200, 'down edge arrow points toward its target');
const obstacle = {left: 100, right: 200, top: -30, bottom: 30};
const routed = routeWireAroundBoxes(0, 0, 300, 0, [obstacle]);
assert.notEqual(routed.lane, null, 'a skip edge with an intervening layer uses a routed lane');
assert.equal(routed.points.length, 6);
function crossesBox(a, b, box) {
    if (a[1] === b[1]) return a[1] >= box.top && a[1] <= box.bottom && Math.max(Math.min(a[0], b[0]), box.left) < Math.min(Math.max(a[0], b[0]), box.right);
    return a[0] >= box.left && a[0] <= box.right && Math.max(Math.min(a[1], b[1]), box.top) < Math.min(Math.max(a[1], b[1]), box.bottom);
}
for (let i = 1; i < routed.points.length; i++) assert.equal(crossesBox(routed.points[i-1], routed.points[i], obstacle), false, 'routed skip edge avoids the intermediate layer');
assert.equal(routeWireAroundBoxes(0, 0, 40, 0, []).lane, null, 'adjacent edges retain the smooth shared wire');
const reverseSkip = routeWireAroundBoxes(300, 0, 0, 0, [obstacle]);
assert.notEqual(reverseSkip.lane, null, 'a reverse-direction residual uses the obstacle-aware route');
assert.ok(reverseSkip.points[1][0] < reverseSkip.points[0][0], 'the source lead follows the reverse edge direction');
assert.ok(reverseSkip.points[3][0] < reverseSkip.points[2][0], 'the routed horizontal segment never loops back');
for (let i = 1; i < reverseSkip.points.length; i++) assert.ok(reverseSkip.points[i][0] <= reverseSkip.points[i-1][0], 'reverse route is x-monotone');
const rowGapRoute = routeWireAroundBoxes(0, 0, 300, 175, [
    {left: 100, right: 200, top: -20, bottom: 40},
    {left: 100, right: 200, top: 120, bottom: 180},
]);
assert.ok(rowGapRoute.lane >= 40 && rowGapRoute.lane <= 120, 'a long edge prefers a nearby row gap over a distant perimeter detour');
const longDetour = routeWireAroundBoxes(0, 0, 400, 100, [
    {left: 150, right: 250, top: -500, bottom: 500},
]);
assert.notEqual(longDetour.lane, null, 'a collision-free perimeter route remains routed even when much longer than the direct cable');
for (let i = 1; i < longDetour.points.length; i++) assert.equal(crossesBox(longDetour.points[i-1], longDetour.points[i], {left: 150, right: 250, top: -500, bottom: 500}), false, 'long route stays outside every intervening layer');
const blockedLeads = [
  {left: 40, right: 60, top: -50, bottom: 50},
  {left: 240, right: 260, top: -50, bottom: 50},
];
const detouredLeads = routeWireAroundBoxes(0, 0, 300, 0, blockedLeads);
assert.ok(detouredLeads.points?.length >= 4, 'blocked entry leads use an orthogonal obstacle-avoiding route instead of a hidden direct cable');
for (let i = 1; i < detouredLeads.points.length; i++) for (const box of blockedLeads) {
  assert.equal(crossesBox(detouredLeads.points[i-1], detouredLeads.points[i], box), false,
    'detour stays outside cards that block the source and target leads');
}
const splitBranchCards = [
  {left: 588, right: 848, top: 189, bottom: 324},
  {left: 588, right: 848, top: 352, bottom: 488},
];
const splitToRope = routeWireAroundBoxes(716, 160.5, 717, 558, splitBranchCards, 8 / 0.66);
assert.ok(splitToRope.points?.length >= 5, 'tight Q/K/V sibling rows route around both intervening split cards');
for (let i = 1; i < splitToRope.points.length; i++) for (const box of splitBranchCards) {
  assert.equal(crossesBox(splitToRope.points[i-1], splitToRope.points[i], box), false,
    'split-to-RoPE cable remains outside sibling card bodies at narrow fit scale');
}
const splitToRopeSibling = routeWireAroundBoxes(720, 164.5, 721, 554, splitBranchCards, 8 / 0.66, [], [splitToRope.points]);
const verticalRuns = path => path.slice(1).flatMap((point, index) => {
  const previous = path[index];
  return previous[0] === point[0] && Math.abs(point[1] - previous[1]) > 30
    ? [{x: point[0], top: Math.min(previous[1], point[1]), bottom: Math.max(previous[1], point[1])}] : [];
});
const firstRuns = verticalRuns(splitToRope.points), siblingRuns = verticalRuns(splitToRopeSibling.points);
const sharedRail = firstRuns.reduce((total, a) => total + siblingRuns.reduce((sum, b) => {
  const shared = Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));
  return sum + (Math.abs(a.x - b.x) < 1 ? shared : 0);
}, 0), 0);
assert.ok(splitToRopeSibling.points?.length >= 5, 'a sibling Q/K/V branch receives a complete obstacle-avoiding route');
assert.ok(sharedRail < 60, `sibling branches use separate vertical rails instead of sharing ${sharedRail}px of cable`);
const separateLane = routeWireAroundBoxes(0, 8, 300, 8, [obstacle], 6.5, [{lane: routed.lane, left: 80, right: 220}]);
assert.notEqual(separateLane.lane, routed.lane, 'overlapping edges prefer a different nearby lane');
const firstCrossingPath = sampleWireGeometry(0, 0, 300, 100);
const secondDirect = sampleWireGeometry(300, 0, 0, 80);
function properCrossing(a, b) {
  const orient = (p, q, r) => (q[0]-p[0])*(r[1]-p[1])-(q[1]-p[1])*(r[0]-p[0]);
  for (let i=1;i<a.length;i++) for (let j=1;j<b.length;j++) {
    const a0=a[i-1], a1=a[i], b0=b[j-1], b1=b[j];
        if (orient(a0,a1,b0)*orient(a0,a1,b1)<0 && orient(b0,b1,a0)*orient(b0,b1,a1)<0) {
          const dxA=a1[0]-a0[0], dyA=a1[1]-a0[1], dxB=b1[0]-b0[0], dyB=b1[1]-b0[1];
          const denominator=dxA*dyB-dyA*dxB;
          const t=((b0[0]-a0[0])*dyB-(b0[1]-a0[1])*dxB)/denominator;
          const point=[a0[0]+t*dxA,a0[1]+t*dyA];
          const endpoints=[a[0],a.at(-1),b[0],b.at(-1)];
          if (!endpoints.some(end=>Math.hypot(point[0]-end[0],point[1]-end[1])<30)) return true;
        }
  }
  return false;
}
assert.equal(properCrossing(firstCrossingPath, secondDirect), true, 'fixture contains a real cable crossing');
const crossingAvoided = routeWireAroundBoxes(300, 0, 0, 100, [], 6.5, [], [firstCrossingPath]);
assert.notEqual(crossingAvoided.lane, null, 'a direct cable crossing an existing cable is routed through a spare lane');
assert.equal(properCrossing(crossingAvoided.points, firstCrossingPath), false, 'the rerouted cable no longer crosses the existing cable');
'''
    subprocess.run([node, '--input-type=module'], input=script, text=True, check=True)


def test_meta_layout_keeps_deep_attention_branches_forward_and_aligned():
    """Deep attention branches wrap compactly without collisions at common widths."""
    import shutil
    import subprocess
    import pytest

    node = shutil.which('node')
    if not node:
        pytest.skip('Node.js unavailable')
    script = (WEB / 'meta_layout.js').read_text() + r'''
import assert from 'node:assert/strict';
const names = [
  'input', 'norm', 'q_proj', 'k_proj', 'v_proj', 'q_proj_split', 'k_proj_split', 'v_proj_split',
  'q_rope', 'k_rope', 'q_scale', 'k_transpose', 'qk_matmul', 'causal_mask', 'softmax',
  'attention_value', 'merge_heads', 'o_proj', 'attention_residual',
];
const elements = names.map(id => ({id}));
const edges = [];
const connect = (source, target) => edges.push({source: {element_id: source}, target: {element_id: target}});
connect('input', 'norm');
for (const name of ['q_proj', 'k_proj', 'v_proj']) connect('norm', name);
for (const name of ['q', 'k', 'v']) connect(`${name}_proj`, `${name}_proj_split`);
connect('q_proj_split', 'q_rope'); connect('k_proj_split', 'k_rope');
connect('q_rope', 'q_scale'); connect('k_rope', 'k_transpose');
connect('q_scale', 'qk_matmul'); connect('k_transpose', 'qk_matmul');
connect('qk_matmul', 'causal_mask'); connect('causal_mask', 'softmax');
connect('softmax', 'attention_value'); connect('v_proj_split', 'attention_value');
connect('attention_value', 'merge_heads'); connect('merge_heads', 'o_proj');
connect('input', 'attention_residual'); connect('o_proj', 'attention_residual');
const graph = {elements: elements.map((element, index) => {
  if (element.id === 'qk_matmul') return {...element,
    inputs: [{name: 'left'}, {name: 'right'}], outputs: [{name: 'output'}]};
  if (element.id === 'attention_value') return {...element,
    inputs: [{name: 'weights'}, {name: 'value'}], outputs: [{name: 'context'}]};
  if (element.id === 'v_proj_split') return {...element, inputs: [{name: 'input'}], outputs: [{name: 'value'}]};
  if (element.id === 'softmax') return {...element, inputs: [{name: 'scores'}], outputs: [{name: 'weights'}]};
  return {...element, inputs: [{name: 'input'}], outputs: [{name: 'output'}]};
}), edges, layout: {}};
graph.edges = graph.edges.map(edge => edge.source.element_id === 'softmax'
  ? {...edge, source: {...edge.source, port: 'weights'}, target: {...edge.target, port: 'weights'}}
  : edge.source.element_id === 'norm'
    ? {...edge, source: {...edge.source, port: 'output'}, target: {...edge.target, port: 'input'}}
  : edge.source.element_id === 'v_proj_split'
    ? {...edge, source: {...edge.source, port: 'value'}, target: {...edge.target, port: 'value'}}
    : edge.source.element_id === 'q_scale'
      ? {...edge, source: {...edge.source, port: 'output'}, target: {...edge.target, port: 'left'}}
      : edge.source.element_id === 'k_transpose'
        ? {...edge, source: {...edge.source, port: 'output'}, target: {...edge.target, port: 'right'}}
        : edge.source.element_id === 'qk_matmul'
          ? {...edge, source: {...edge.source, port: 'output'}, target: {...edge.target, port: 'input'}}
          : edge.source.element_id === 'attention_value'
            ? {...edge, source: {...edge.source, port: 'context'}, target: {...edge.target, port: 'input'}}
    : edge);
const layout = assignMetaPositions(graph, 1440, {});
assert.equal(layout.verticalFlow, false);
assert.equal(layout.compactBranchedFlow, true);
assert.equal(layout.wrapColumns, 5, 'deep attention stages fold into five-column snake bands');
const p = layout.positions;
assert.equal(p.q_proj.x, p.k_proj.x);
assert.equal(p.k_proj.x, p.v_proj.x);
assert.ok(p.q_proj.y < p.k_proj.y && p.k_proj.y < p.v_proj.y, 'Q/K/V sibling order remains stable in the folded stage');
assert.equal(p.k_proj.y - p.q_proj.y, 164, 'parallel operator cards retain safe vertical clearance');
assert.equal(p.v_proj.y - p.k_proj.y, 164, 'the third branch remains separated from K');
assert.equal(p.q_proj_split.x, p.k_proj_split.x);
assert.equal(p.k_proj_split.x, p.v_proj_split.x);
assert.equal(p.q_proj_split.y, p.q_proj.y, 'projection and split preserve the Q lane');
assert.equal(p.k_proj_split.y, p.k_proj.y, 'projection and split preserve the K lane');
assert.equal(p.v_proj_split.y, p.v_proj.y, 'projection and split preserve the V lane');
assert.notEqual(p.q_proj_split.x, p.q_proj.x, 'operators advance across the folded stage');
assert.equal(p.q_proj_split.x - p.q_proj.x, 320, 'wide attention layouts reserve an extra port-and-cable gutter');
assert.equal(p.q_scale.x, p.k_transpose.x, 'Q and K transforms share the next stage column');
assert.ok(p.q_scale.y < p.k_transpose.y, 'Q/K transform order remains stable');
const qk = graph.elements.find(element => element.id === 'qk_matmul');
assert.equal(inputPortSide(graph, p, qk, 0), 'right', 'Q reaches qk_matmul from the physical side of its source');
assert.equal(inputPortSide(graph, p, qk, 1), 'right', 'K shares the source-facing side when both operands arrive from the right');
assert.equal(outputPortSide(graph, p, qk, 0), 'left', 'the score tensor leaves qk_matmul toward the left-side mask');
const mask = graph.elements.find(element => element.id === 'causal_mask');
assert.equal(inputPortSide(graph, p, mask, 0), 'right', 'causal_mask receives the score tensor from the right');
const attention = graph.elements.find(element => element.id === 'attention_value');
assert.equal(inputPortSide(graph, p, attention, 0), 'right', 'attention weights use their actual incoming side');
assert.equal(inputPortSide(graph, p, attention, 1), 'right', 'V uses the same side as the weights in the folded graph');
assert.equal(outputPortSide(graph, p, attention, 0), 'bottom', 'the attention context exits downward to merge_heads');
assert.equal(edges.length, 21, 'the full attention DAG remains represented by every dependency');
assert.ok(edges.every(edge => p[edge.target.element_id].x !== p[edge.source.element_id].x
  || p[edge.target.element_id].y !== p[edge.source.element_id].y), 'connected operators never collapse onto one coordinate');
const cards = elements.map(({id}) => ({id, ...p[id]}));
for (let i = 0; i < cards.length; i++) for (let j = i + 1; j < cards.length; j++) {
  const a = cards[i], b = cards[j];
  assert.ok(a.x + 260 <= b.x || b.x + 260 <= a.x || a.y + 150 <= b.y || b.y + 150 <= a.y,
    `${a.id} and ${b.id} stay separated at the compact layout pitch`);
}
const narrow = assignMetaPositions(graph, 800, {});
assert.equal(narrow.compactBranchedFlow, true);
assert.equal(narrow.wrapColumns, 3, 'tablet and narrow canvases use three-column bands');
const narrowCards = elements.map(({id}) => ({id, ...narrow.positions[id]}));
for (let i = 0; i < narrowCards.length; i++) for (let j = i + 1; j < narrowCards.length; j++) {
  const a = narrowCards[i], b = narrowCards[j];
  assert.ok(a.x + 260 <= b.x || b.x + 260 <= a.x || a.y + 150 <= b.y || b.y + 150 <= a.y,
    `narrow layout keeps ${a.id} and ${b.id} separated`);
}
const narrowBounds = {
  width: Math.max(...narrowCards.map(card => card.x + 260)) - Math.min(...narrowCards.map(card => card.x)),
  height: Math.max(...narrowCards.map(card => card.y + 150)) - Math.min(...narrowCards.map(card => card.y)),
};
assert.ok(narrowBounds.width <= 850, 'narrow layout bounds stay close to the viewport width');
assert.ok(narrowBounds.height < 1800, 'folded attention graph remains a finite, fit-able canvas');
const sidePanel = assignMetaPositions(graph, 500, {});
assert.equal(sidePanel.wrapColumns, 3, 'a desktop canvas narrowed by a side panel keeps three columns to avoid excess graph height');
const phone = assignMetaPositions(graph, 420, {});
assert.equal(phone.wrapColumns, 2, 'very narrow canvases still use two-column bands');
const medium = assignMetaPositions(graph, 1100, {});
assert.equal(medium.wrapColumns, 4, 'a side-panel-width canvas folds into four columns');
const mediumCards = elements.map(({id}) => ({id, ...medium.positions[id]}));
for (let i = 0; i < mediumCards.length; i++) for (let j = i + 1; j < mediumCards.length; j++) {
  const a = mediumCards[i], b = mediumCards[j];
  assert.ok(a.x + 260 <= b.x || b.x + 260 <= a.x || a.y + 150 <= b.y || b.y + 150 <= a.y,
    `four-column layout keeps ${a.id} and ${b.id} separated`);
}
const mediumBounds = {
  width: Math.max(...mediumCards.map(card => card.x + 260)) - Math.min(...mediumCards.map(card => card.x)),
  height: Math.max(...mediumCards.map(card => card.y + 150)) - Math.min(...mediumCards.map(card => card.y)),
};
assert.ok(mediumBounds.width < 1200 && mediumBounds.height < 1600, 'drawer layout balances total canvas width and height');
const movedMedium = assignMetaPositions(graph, 1100, {q_proj: {x: 1200, y: 1100}});
assert.deepEqual(movedMedium.positions.q_proj, {x: 1200, y: 1100}, 'responsive layout preserves explicitly saved card positions');

const chain = Array.from({length: 30}, (_, i) => ({id: `chain-${i}`}));
const chainEdges = chain.slice(1).map((element, i) => ({
  source: {element_id: chain[i].id}, target: {element_id: element.id},
}));
const chainLayout = assignMetaPositions({elements: chain, edges: chainEdges}, 1440, {});
assert.equal(chainLayout.verticalFlow, false);
assert.equal(chainLayout.wrapColumns, 5, 'deep simple chains retain compact multi-band layout');
'''
    subprocess.run([node, '--input-type=module'], input=script, text=True, check=True)
