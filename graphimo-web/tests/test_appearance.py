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
const separateLane = routeWireAroundBoxes(0, 8, 300, 8, [obstacle], 6.5, [{lane: routed.lane, left: 80, right: 220}]);
assert.notEqual(separateLane.lane, routed.lane, 'overlapping edges prefer a different nearby lane');
'''
    subprocess.run([node, '--input-type=module'], input=script, text=True, check=True)


def test_meta_layout_keeps_deep_attention_branches_forward_and_aligned():
    """Deep branchy DAGs use vertical stages; simple chains retain wrapped layout."""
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
  if (element.id === 'attention_value') return {...element,
    inputs: [{name: 'weights'}, {name: 'value'}], outputs: [{name: 'context'}]};
  if (element.id === 'v_proj_split') return {...element, inputs: [{name: 'input'}], outputs: [{name: 'value'}]};
  if (element.id === 'softmax') return {...element, inputs: [{name: 'scores'}], outputs: [{name: 'weights'}]};
  return {...element, inputs: [{name: 'input'}], outputs: [{name: 'output'}]};
}), edges, layout: {}};
graph.edges = graph.edges.map(edge => edge.source.element_id === 'softmax'
  ? {...edge, source: {...edge.source, port: 'weights'}, target: {...edge.target, port: 'weights'}}
  : edge.source.element_id === 'v_proj_split'
    ? {...edge, source: {...edge.source, port: 'value'}, target: {...edge.target, port: 'value'}}
    : edge);
const layout = assignMetaPositions(graph, 1440, {});
assert.equal(layout.verticalFlow, true);
const p = layout.positions;
assert.ok(p.q_proj.x < p.k_proj.x && p.k_proj.x < p.v_proj.x, 'Q/K/V siblings keep stable side-by-side lanes');
assert.equal(p.q_proj.y, p.k_proj.y);
assert.equal(p.k_proj.y, p.v_proj.y);
assert.equal(p.q_proj.x, p.q_proj_split.x);
assert.equal(p.k_proj.x, p.k_proj_split.x);
assert.equal(p.qk_matmul.x, p.k_transpose.x, 'Q/K merge is aligned with the K lane and receives Q from the side');
assert.equal(p.attention_value.x, p.v_proj_split.x, 'attention/value merge is aligned with V and receives weights from the side');
assert.equal(inputPortSide(graph, p, graph.elements.find(element => element.id === 'attention_value'), 0), 'left', 'the softmax branch enters its left socket');
assert.equal(inputPortSide(graph, p, graph.elements.find(element => element.id === 'attention_value'), 1), 'right', 'the value branch enters a right-side socket aligned with its source lane');
assert.ok(edges.every(edge => p[edge.target.element_id].y > p[edge.source.element_id].y), 'every dependency advances downward');

const chain = Array.from({length: 30}, (_, i) => ({id: `chain-${i}`}));
const chainEdges = chain.slice(1).map((element, i) => ({
  source: {element_id: chain[i].id}, target: {element_id: element.id},
}));
const chainLayout = assignMetaPositions({elements: chain, edges: chainEdges}, 1440, {});
assert.equal(chainLayout.verticalFlow, false);
assert.equal(chainLayout.wrapColumns, 5, 'deep simple chains retain compact multi-band layout');
'''
    subprocess.run([node, '--input-type=module'], input=script, text=True, check=True)
