"""Offline visual smoke test: intercepted HTTP, real Chromium, no kernel calls.

The real backend-to-browser workflow remains in test_browser.py.
"""
import json
import mimetypes
import os
import shutil
from pathlib import Path

import pytest
from playwright.sync_api import Error as PlaywrightError, expect, sync_playwright
from graphimo_web.project import Project
from graphimo_web.extensions import ExtensionManager

ROOT = Path(__file__).parents[1]
WEB = ROOT / 'graphimo_web' / 'web'


def test_visual_browser(tmp_path):
    file = tmp_path / 'demo.py'
    shutil.copy(ROOT / 'examples' / 'demo.py', file)
    project = Project(file)
    try:
        extension = ExtensionManager(project)
        created = extension.create(
            'pytorch.model',
            'Demo',
            {
                'template': 'multihead_mlp',
                'model_spec': {
                    'input_size': 64,
                    'hidden_size': 48,
                    'head_sizes': {'logits': 10, 'reconstruction': 64, 'embedding': 16},
                },
            },
        )
        model = extension.view(created['id'])
        # A deep deterministic graph exercises fit and zoom at a realistic scale.
        previous = {'element_id': model['elements'][-1]['id'], 'port': model['elements'][-1]['outputs'][0]['name']}
        for index in range(30):
            element_id = f'long-layer-{index}'
            model['elements'].append({
                'id': element_id, 'name': f'decoder_{index}', 'kind': 'linear',
                'inputs': [{'name': 'input'}], 'outputs': [{'name': 'output'}],
                'parameters': [], 'output_shape': {'shape': ['batch', 48], 'dtype': 'torch.float32'},
            })
            model['edges'].append({
                'id': f'long-edge-{index}', 'source': previous,
                'target': {'element_id': element_id, 'port': 'input'},
            })
            previous = {'element_id': element_id, 'port': 'output'}
        model['edges'].append({
            'id': 'long-residual-edge',
            'source': {'element_id': model['elements'][0]['id'], 'port': model['elements'][0]['outputs'][0]['name']},
            'target': {'element_id': previous['element_id'], 'port': 'input'},
        })
        # A real two-input operator exercises semantic input separation and
        # the Q/K cable approach in the browser, independent of Python runs.
        model['elements'].extend([
            {
                'id': 'fixture-q-scale', 'name': 'q_scale', 'kind': 'scale',
                'inputs': [{'name': 'input'}], 'outputs': [{'name': 'output'}],
                'parameters': [], 'output_shape': {'shape': ['batch', 4, 8, 8], 'dtype': 'torch.float32'},
            },
            {
                'id': 'fixture-k-transpose', 'name': 'k_transpose', 'kind': 'transpose',
                'inputs': [{'name': 'input'}], 'outputs': [{'name': 'output'}],
                'parameters': [], 'output_shape': {'shape': ['batch', 4, 8, 8], 'dtype': 'torch.float32'},
            },
            {
                'id': 'fixture-qk-matmul', 'name': 'qk_matmul', 'kind': 'matmul',
                'inputs': [{'name': 'left'}, {'name': 'right'}], 'outputs': [{'name': 'output'}],
                'parameters': [], 'output_shape': {'shape': ['batch', 4, 8, 8], 'dtype': 'torch.float32'},
            },
        ])
        model['edges'].extend([
            {
                'id': 'fixture-q-to-qk',
                'source': {'element_id': 'fixture-q-scale', 'port': 'output'},
                'target': {'element_id': 'fixture-qk-matmul', 'port': 'left'},
            },
            {
                'id': 'fixture-k-to-qk',
                'source': {'element_id': 'fixture-k-transpose', 'port': 'output'},
                'target': {'element_id': 'fixture-qk-matmul', 'port': 'right'},
            },
        ])
        state = project.view()
    finally:
        project.close()
    # Deterministic UI-only fixtures. This does not claim successful kernel execution.
    source = next(n for n in state['instances'] if n['function'] == 'generate')
    source['runtime'] = {
        'status': 'valid',
        'ports': [{'type': 'list', 'text': 'builtins.list'}],
        'outputs': [{'application/vnd.graphimo.table+json': {
            'columns': ['Model', 'Metrics'],
            'rows': [['Tiny Llama', 'Tok 0.2813 · PPL 7.7']],
            'total_rows': 1,
        }}, {'image/svg+xml': '<svg xmlns="http://www.w3.org/2000/svg" width="500" height="800"><rect width="500" height="800" fill="#78a"/></svg>'}],
    }
    source['history'] = [{'id': 'snapshot-12345678', 'at': 1796000000, 'seconds': 1.25, 'restorable': True, 'ports': source['runtime']['ports']}]
    target = next(n for n in state['instances'] if n['function'] == 'normalize')
    target['definition']['kind'] = 'group'
    target['runtime'] = {'status': 'idle', 'ports': [{'type': 'list', 'text': 'builtins.list'}], 'outputs': []}
    error_node = next(n for n in state['instances'] if n['function'] == 'summarize')
    error_node['runtime'] = {'status': 'error', 'ports': [], 'outputs': []}
    error_node['position'] = {'x': 700, 'y': 250}
    stale_node = next(n for n in state['instances'] if n['function'] == 'plot')
    stale_node['runtime'] = {'status': 'stale', 'ports': [], 'outputs': []}
    stale_node['position'] = {'x': 700, 'y': 500}
    # Put an unrelated card between a connected source and target. The root
    # cable must take a clear lane around it instead of drawing over its UI.
    target['position'] = {'x': 1000, 'y': 0}
    blocker = {**source, 'id': 'blocker-node', 'function': 'intermediate', 'variable': 'g_intermediate',
               'position': {'x': 520, 'y': 0, 'width': 260, 'height': 220},
               'runtime': {'status': 'idle', 'ports': [], 'outputs': []}}
    state['instances'].append(blocker)
    state['logs'] = [
        {'node': 'system', 'text': 'Run started · generate', 'run_id': 'run-1234', 'kind': 'run_start', 'at': 1796000000},
        {'node': source['id'], 'text': 'Started', 'run_id': 'run-1234', 'kind': 'node_start', 'at': 1796000001},
        {'node': source['id'], 'text': 'Verbose stream output', 'run_id': 'run-1234', 'kind': 'stdout', 'at': 1796000002},
        {'node': source['id'], 'text': 'Completed in 1.25s', 'run_id': 'run-1234', 'kind': 'node_end', 'at': 1796000003},
        {'node': 'system', 'text': 'Run completed', 'run_id': 'run-1234', 'kind': 'run_end', 'at': 1796000004},
    ]
    edit_actions = []
    layout_actions = []
    meta_layout_actions = []

    def route_request(route):
        path = route.request.url.split('graphimo.invalid', 1)[-1].split('?', 1)[0]
        if path == '/api/snapshot':
            route.fulfill(json={'id': 'snapshot-1', 'at': 1796000000, 'seconds': 1.25, 'restorable': True, 'ports': source['runtime']['ports'], 'outputs': [{'application/json': {'snapshot': True}}]})
        elif path in ('/api/edit/source', '/api/edit/add'):
            edit_actions.append((path, json.loads(route.request.post_data)))
            route.fulfill(json={'id': 'placed-control'} if path.endswith('/add') else {'ok': True})
        elif path == '/api/layout':
            payload = json.loads(route.request.post_data)
            layout_actions.append(payload)
            node = next(n for n in state['instances'] if n['id'] == payload['id'])
            node['position'] = {k: payload[k] for k in ('x', 'y', 'width', 'height') if k in payload}
            route.fulfill(json={'ok': True})
        elif path == '/api/meta/layout':
            meta_layout_actions.append(json.loads(route.request.post_data))
            route.fulfill(json={'ok': True})
        elif path == '/api/addons':
            route.fulfill(json=[{'id': 'pytorch.model', 'title': 'PyTorch model', 'templates': ['multihead_mlp', 'self_attention']}])
        elif path == '/api/presets':
            route.fulfill(json=[
                {'id': 'lfw_classifier', 'name': 'LFW face recognition · sklearn', 'description': 'PCA + logistic regression', 'requirements': 'scikit-learn · downloads LFW'},
                {'id': 'digits_mlp', 'name': 'Digits MLP · PyTorch', 'description': 'Offline digit classifier', 'requirements': 'scikit-learn · PyTorch'},
                {'id': 'text_stats', 'name': 'Text stats · Python', 'description': 'Tokenize and count text', 'requirements': 'Python standard library'},
            ])
        elif path == '/api/presets/install':
            route.fulfill(json={'preset': 'digits_mlp', 'ids': ['preset000'], 'functions': ['load_digits']})
        elif path == '/api/export/python':
            route.fulfill(body=b'PK\x03\x04demo', headers={
                'Content-Type': 'application/zip',
                'Content-Disposition': 'attachment; filename="graphimo-python-project.zip"',
            })
        elif path == '/api/artifacts':
            route.fulfill(json={'items': [{'artifact_id': 'a' * 64, 'kind': 'dataset', 'size_bytes': 1536, 'created_unix': 1796000000, 'pins': ['demo']}], 'next_cursor': None})
        elif path in ('/api/bootstrap', '/api/state', '/api/meta/view'):
            data = {'/api/bootstrap': {'token': 'fixture'}, '/api/state': state, '/api/meta/view': model}[path]
            route.fulfill(json=data)
        elif path == '/' or path.startswith('/assets/'):
            asset = WEB / ('index.html' if path == '/' else path.removeprefix('/assets/'))
            if asset.is_file():
                route.fulfill(body=asset.read_bytes(), content_type=mimetypes.guess_type(str(asset))[0] or 'application/octet-stream')
            else:
                route.fulfill(status=404, body='Not found')
        else:
            route.abort()

    with sync_playwright() as pw:
        binary = os.environ.get('CHROMIUM_PATH') or shutil.which('chromium')
        browser = pw.chromium.launch(executable_path=binary, headless=True, args=['--no-sandbox'] if binary else [])
        try:
            page = browser.new_page(viewport={'width': 1440, 'height': 900}, color_scheme='light')
            errors = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.route('**/*', route_request)
            try:
                page.goto('https://graphimo.invalid/')
            except PlaywrightError as exc:
                if 'ERR_BLOCKED_BY_ADMINISTRATOR' in str(exc):
                    pytest.skip('Browser environment policy blocks offline navigation too.')
                raise
            expect(page.locator('.node')).to_have_count(len(state['instances']))
            page.locator('#more-btn').click()
            page.locator('#fit-menu').click()
            fit_metrics = page.evaluate("""() => {
                const canvas = document.querySelector('#canvas').getBoundingClientRect();
                const nodes = [...document.querySelectorAll('.node')].map(node => node.getBoundingClientRect());
                const left = Math.min(...nodes.map(rect => rect.left));
                const right = Math.max(...nodes.map(rect => rect.right));
                return {
                    contained: nodes.every(rect => rect.left >= canvas.left - 1 && rect.right <= canvas.right + 1
                        && rect.top >= canvas.top - 1 && rect.bottom <= canvas.bottom + 1),
                    widthFill: (right - left) / canvas.width,
                };
            }""")
            assert fit_metrics['contained'], fit_metrics
            assert .80 <= fit_metrics['widthFill'] <= .99, fit_metrics
            edge_index = next(i for i, edge in enumerate(state['edges']) if edge['source'] == source['id'] and edge['target'] == target['id'])
            routed_wire = page.evaluate("""index => {
                const path = document.querySelectorAll('#edges .edge-halo')[index];
                const blocker = document.querySelector('#node-blocker-node').getBoundingClientRect();
                const length = path.getTotalLength();
                const samples = Array.from({length: 101}, (_, index) => {
                    const point = path.getPointAtLength(length * index / 100);
                    const matrix = path.getScreenCTM();
                    return new DOMPoint(point.x, point.y).matrixTransform(matrix);
                });
                const hits = samples.filter(point => point.x > blocker.left + 2 && point.x < blocker.right - 2
                    && point.y > blocker.top + 2 && point.y < blocker.bottom - 2).length;
                return {hits, route: path.getAttribute('d'), blocker: blocker.toJSON()};
            }""", edge_index)
            assert routed_wire['hits'] == 0, routed_wire
            assert ' L ' in routed_wire['route'], routed_wire
            # Explicit Fit uses the canvas area left of an already-open drawer,
            # just like the automatic fit triggered when opening the drawer.
            page.locator('#add-tool').click()
            drawer = page.locator('#library')
            expect(drawer).to_be_visible()
            page.locator('#more-btn').click()
            page.locator('#fit-menu').click()
            drawer_fit = page.evaluate("""() => {
                const canvas = document.querySelector('#canvas').getBoundingClientRect();
                const drawer = document.querySelector('#library').getBoundingClientRect();
                const nodes = [...document.querySelectorAll('.node')].map(node => node.getBoundingClientRect());
                const badNodes = [...document.querySelectorAll('.node')].map(node => {
                    const rect = node.getBoundingClientRect();
                    return {id: node.id, left: rect.left, right: rect.right, top: rect.top, bottom: rect.bottom};
                }).filter(rect => rect.left < canvas.left - 1 || rect.right > drawer.left - 8
                    || rect.top < canvas.top - 1 || rect.bottom > canvas.bottom + 1);
                return {
                    contained: badNodes.length === 0,
                    drawerVisible: drawer.width > 0 && drawer.left < innerWidth,
                    zoom: document.querySelector('#zoom-label').textContent,
                    worldTransform: document.querySelector('#world').style.transform,
                    activeDrawer: document.body.dataset.drawer,
                    canvas: {left: canvas.left, right: canvas.right, top: canvas.top, bottom: canvas.bottom},
                    drawer: {left: drawer.left, right: drawer.right},
                    badNodes,
                };
            }""")
            assert drawer_fit['drawerVisible'] and drawer_fit['contained'], (
                drawer_fit['activeDrawer'], drawer_fit['zoom'], drawer_fit['worldTransform'], drawer_fit['badNodes']
            )
            page.locator('#collapse-library').click()
            preview_image = page.locator('#node-' + source['id'] + ' .node-result img')
            expect(preview_image).to_be_visible()
            assert page.evaluate("""() => {
                const image = document.querySelector('.node-result img');
                return Number.parseFloat(getComputedStyle(image).maxHeight) <= 240;
            }""")
            output_wrap = page.locator('#node-' + source['id'] + ' .node-output-wrap')
            expect(output_wrap.locator('.node-output-cue')).to_be_visible()
            expect(output_wrap.locator('.node-output-cue')).to_contain_text('Scroll to explore')
            assert output_wrap.locator('.node-result').evaluate('el => el.scrollHeight > el.clientHeight')
            page.locator('#node-' + source['id'] + ' .node-expand').click()
            expect(page.locator('#result-dialog')).to_be_visible()
            result_geometry = page.locator('#result-dialog').evaluate("el => ({dialog: el.getBoundingClientRect().toJSON(), body: el.querySelector('#result-body').getBoundingClientRect().toJSON(), bodyScroll: el.querySelector('#result-body').scrollHeight})")
            assert result_geometry['dialog']['width'] >= page.evaluate('innerWidth') * .94, result_geometry
            assert 240 <= result_geometry['dialog']['height'] <= page.evaluate('innerHeight') * .94 + 1, result_geometry
            assert result_geometry['body']['height'] > 0 and result_geometry['dialog']['bottom'] - result_geometry['body']['bottom'] <= 2, result_geometry
            assert page.locator('#result-dialog .node-result').evaluate(
                "el => getComputedStyle(el).gridTemplateColumns.split(' ').length === 2"
            )
            assert page.locator('#result-dialog .node-result img').evaluate(
                "el => Number.parseFloat(getComputedStyle(el).maxHeight) <= innerHeight * .7 + 1"
            )
            page.locator('#result-close').click()
            page.set_viewport_size({'width': 701, 'height': 912})
            page.locator('#node-' + source['id'] + ' .node-expand').click()
            expect(page.locator('#result-dialog')).to_be_visible()
            assert page.locator('#result-dialog .node-result').evaluate(
                "el => getComputedStyle(el).display !== 'grid'"
            )
            page.locator('#result-close').click()
            page.set_viewport_size({'width': 1440, 'height': 900})
            node = page.locator('#node-' + target['id'])
            expect(node.locator('.port.output .port-value')).to_have_text('not run')
            assert node.locator('.port.output .port-value').get_attribute('title').startswith('Run normalize to compute ')
            expect(node.locator('.group-empty-state')).to_be_visible()
            expect(node.locator('.group-empty-state')).to_contain_text('Ready to run')
            expect(node.locator('.group-empty-state')).to_contain_text('2 inputs · 1 output')
            target['runtime'] = {'status': 'valid', 'ports': [{'type': 'list', 'summary': '3 values', 'text': 'builtins.list'}], 'outputs': []}
            page.reload(wait_until='domcontentloaded')
            node = page.locator('#node-' + target['id'])
            expect(node.locator('.group-empty-state')).to_have_count(0)
            expect(node.locator('.port.output .port-value')).to_have_text('3 values')
            target['runtime'] = {'status': 'idle', 'ports': [{'type': 'list', 'text': 'builtins.list'}], 'outputs': []}
            page.reload(wait_until='domcontentloaded')
            node = page.locator('#node-' + target['id'])
            expect(node.locator('.node-heading small')).to_have_count(0)
            expect(node.locator('.node-status')).to_have_count(0)
            expect(page.locator('#node-' + source['id'] + ' .node-status')).to_have_count(0)
            error_card = page.locator('#node-' + error_node['id'])
            expect(error_card.locator('.node-status')).to_have_text('error')
            error_card.hover()
            expect(error_card.locator('.node-status')).to_be_visible()
            expect(error_card.locator('.node-status')).to_have_text('error')
            stale_card = page.locator('#node-' + stale_node['id'])
            stale_card.hover()
            expect(stale_card.locator('.node-status')).to_be_visible()
            expect(stale_card.locator('.node-status')).to_have_text('stale')
            expect(node.locator('.port.input .port-value')).to_have_text('(list)')
            expect(node.locator('.port.input .port-name').first).to_have_text('data')
            assert node.locator('.port.input .port-name').first.evaluate('(el) => el.scrollWidth <= el.clientWidth + 1')
            expect(page.locator('#node-' + source['id'] + ' .port.output .port-value')).to_have_text('list')
            value_label = page.locator('#node-' + source['id'] + ' .port.output .port-value').first
            assert value_label.get_attribute('title') == 'builtins.list'
            assert value_label.get_attribute('aria-label') == 'builtins.list'
            value_label.hover()
            assert value_label.evaluate("el => getComputedStyle(el, '::after').visibility") == 'visible'
            result_preview = page.locator('#node-' + source['id'] + ' .node-result')
            expect(result_preview).to_be_visible()
            assert page.locator('#node-' + source['id'] + ' .node-output-wrap').evaluate("el => getComputedStyle(el).maxHeight") == '200px'
            metric_cell = result_preview.locator('.table-view tbody td').nth(1)
            expect(metric_cell).to_have_text('Tok 0.2813 · PPL 7.7')
            assert metric_cell.evaluate("el => getComputedStyle(el).whiteSpace") == 'normal'
            assert metric_cell.get_attribute('title') == 'Tok 0.2813 · PPL 7.7'
            assert metric_cell.get_attribute('aria-label') == 'Tok 0.2813 · PPL 7.7'
            expect(result_preview.locator('.node-output-tools')).to_have_count(0)
            expect(result_preview.get_by_text('Output', exact=True)).to_have_count(0)
            expect(node.locator('.node-resize')).to_have_count(1)
            port_columns = page.locator('.node').first.locator('.port-row').first.evaluate("el => getComputedStyle(el).gridTemplateColumns.split(' ').map(parseFloat)")
            assert len(port_columns) == 2 and abs(port_columns[1] - port_columns[0]) <= 1, port_columns
            expect(page.locator('#edges .edge-halo')).to_have_count(len(state['edges']))
            page.keyboard.press('a')
            expect(page.locator('#library')).to_be_visible()
            expect(page.locator('#search')).to_have_value('')
            page.locator('#collapse-library').click()
            canvas_box = page.locator('#canvas').bounding_box()
            page.mouse.move(canvas_box['x'] + 24, canvas_box['y'] + 24)
            zoom_before_wheel = float(page.locator('#zoom-label').inner_text().removesuffix('%'))
            page.mouse.wheel(0, 1200)
            zoom_after_wheel = float(page.locator('#zoom-label').inner_text().removesuffix('%'))
            assert .8 <= zoom_after_wheel / zoom_before_wheel <= 1.2, (zoom_before_wheel, zoom_after_wheel)
            page.locator('#zoom-reset').evaluate('(el) => el.click()')
            zoom_before_drawer = page.locator('#zoom-label').inner_text()
            viewport_before_drawer = page.evaluate("Object.entries(localStorage).filter(([key]) => key.startsWith('graphimo-viewport:')).sort()")
            assert page.locator('.history-pill').is_visible()
            assert page.locator('.view-pill').count() == 0
            page.locator('#add-tool').click()
            expect(page.locator('#library')).to_be_visible()
            box = page.locator('#library').bounding_box()
            assert box['width'] == 340
            assert box['y'] == 8 and box['height'] == 884
            assert box['x'] + box['width'] == 1432
            page.wait_for_function("value => document.querySelector('#zoom-label').textContent !== value", arg=zoom_before_drawer)
            assert int(page.locator('#zoom-label').inner_text().removesuffix('%')) < int(zoom_before_drawer.removesuffix('%'))
            library_bounds = page.locator('.node').evaluate_all("nodes => nodes.map(n => { const r=n.getBoundingClientRect(); return {left:r.left,right:r.right,top:r.top,bottom:r.bottom}; })")
            assert all(b['left'] >= 0 and b['right'] <= box['x'] - 8 and b['top'] >= 0 and b['bottom'] <= 900 for b in library_bounds), library_bounds
            assert page.evaluate("Object.entries(localStorage).filter(([key]) => key.startsWith('graphimo-viewport:')).sort()") == viewport_before_drawer
            page.locator('#collapse-library').click()
            assert page.locator('#zoom-label').inner_text() == zoom_before_drawer
            assert page.evaluate("Object.entries(localStorage).filter(([key]) => key.startsWith('graphimo-viewport:')).sort()") == viewport_before_drawer
            page.locator('#add-tool').click()
            page.locator('[data-category="artifacts"]').click()
            expect(page.locator('.artifact-record')).to_contain_text('dataset')
            expect(page.locator('.artifact-record')).to_contain_text('1.5 KiB')
            expect(page.locator('.artifact-record .artifact-id')).to_have_text('a' * 12 + '…' + 'a' * 8)
            expect(page.locator('.artifact-record .artifact-id')).to_have_attribute('aria-label', 'Artifact ID ' + 'a' * 64)
            page.get_by_role('button', name='generate · 1 snapshots').click()
            page.get_by_role('button', name='Open snapshot generate').click()
            expect(page.locator('#result-dialog')).to_be_visible()
            expect(page.locator('#result-title')).to_contain_text('Snapshot')
            expect(page.locator('#result-title')).to_contain_text('1 output')
            expect(page.locator('#result-body')).to_contain_text('snapshot')
            snapshot_geometry = page.locator('#result-dialog').evaluate("el => ({height: el.getBoundingClientRect().height, body: el.querySelector('#result-body').getBoundingClientRect().height})")
            assert snapshot_geometry['height'] < 500 and snapshot_geometry['body'] > 0, snapshot_geometry
            expect(page.locator('.artifact-snapshot')).to_contain_text('Run snapshot')
            page.locator('#result-close').click()
            page.locator('#collapse-library').click()
            assert page.locator('#zoom-label').inner_text() == zoom_before_drawer
            page.locator('#logs-btn').click()
            expect(page.locator('#logs')).to_be_visible()
            page.wait_for_function("value => document.querySelector('#zoom-label').textContent !== value", arg=zoom_before_drawer)
            assert int(page.locator('#zoom-label').inner_text().removesuffix('%')) < int(zoom_before_drawer.removesuffix('%'))
            logs_box = page.locator('#logs').bounding_box()
            assert logs_box['width'] == 340
            expect(page.locator('#log-text')).to_contain_text('Run started')
            expect(page.locator('#log-text')).not_to_contain_text('Verbose stream output')
            page.locator('#logs-filter-all').click()
            expect(page.locator('#log-text')).to_contain_text('Verbose stream output')
            page.locator('#logs-filter-events').click()
            expect(page.locator('#log-text')).to_contain_text('stdout')
            expect(page.locator('#log-text')).not_to_contain_text('"kind"')
            expect(page.locator('#log-text')).to_contain_text('[generate] Block started')
            expect(page.locator('#log-text')).not_to_contain_text('Block started · Started')
            with page.expect_download() as download:
                page.locator('#logs-export').click()
            assert download.value.suggested_filename == 'graphimo-logs.json'
            page.locator('#close-logs').click()
            assert page.locator('#zoom-label').inner_text() == zoom_before_drawer
            node.hover()
            zoom_before_code = page.locator('#zoom-label').inner_text()
            viewport_before_code = page.evaluate("Object.entries(localStorage).filter(([key]) => key.startsWith('graphimo-viewport:')).sort()")
            page.get_by_role('button', name='Open code for normalize').click()
            expect(page.locator('#inspector')).to_be_visible()
            page.wait_for_function("value => document.querySelector('#zoom-label').textContent !== value", arg=zoom_before_code)
            assert page.locator('.code-editor-shell.wrapped').count() == 1
            expect(page.locator('.code-wrap-toggle')).to_have_attribute('aria-pressed', 'true')
            page.locator('.code-wrap-toggle').click()
            expect(page.locator('.code-editor-shell.wrapped')).to_have_count(0)
            page.locator('.code-wrap-toggle').click()
            assert page.locator('.code-editor-shell.wrapped').count() == 1
            drawer_box = page.locator('#inspector').bounding_box()
            assert drawer_box['width'] == 340
            assert int(page.locator('#zoom-label').inner_text().removesuffix('%')) < int(zoom_before_code.removesuffix('%'))
            assert page.evaluate("Object.entries(localStorage).filter(([key]) => key.startsWith('graphimo-viewport:')).sort()") == viewport_before_code
            page.locator('#close-inspector').click()
            assert page.locator('#zoom-label').inner_text() == zoom_before_code
            assert page.evaluate("Object.entries(localStorage).filter(([key]) => key.startsWith('graphimo-viewport:')).sort()") == viewport_before_code
            page.locator('#add-tool').click()
            page.locator('[data-category="controls"]').click()
            controls_buttons = page.locator('#components .component')
            assert controls_buttons.count() >= 1
            assert controls_buttons.evaluate_all("items => items.every(item => item.scrollWidth <= item.clientWidth + 1)")
            slider = page.get_by_role('button', name='Place control · Slider')
            expect(slider).to_have_text('Slider')
            slider.click()
            expect(page.locator('#source-dialog')).not_to_be_visible()
            page.wait_for_timeout(250)
            assert [path for path, _ in edit_actions] == ['/api/edit/source', '/api/edit/add'], f'actions={edit_actions!r}, notice={page.locator("#notice").inner_text()!r}'
            assert 'def slider_' in edit_actions[0][1]['source']
            assert edit_actions[1][1]['function'].startswith('slider_')
            page.locator('#add-tool').click()
            page.locator('[data-category="meta"]').click()
            expect(page.get_by_role('button', name='Create PyTorch model')).to_be_visible()
            expect(page.get_by_role('button', name='Import MetaBlock state')).to_be_visible()
            page.locator('[data-category="presets"]').click()
            expect(page.locator('#components')).to_have_js_property('scrollTop', 0)
            expect(page.locator('.preset-card')).to_have_count(3)
            expect(page.locator('.preset-card').first).to_contain_text('LFW face recognition')
            expect(page.locator('.preset-card').first).to_contain_text('downloads LFW')
            expect(page.locator('.preset-card').nth(2)).to_contain_text('Text stats')
            drawer_zoom = page.locator('#zoom-label').inner_text()
            component_list = page.locator('#components')
            component_list.evaluate("el => { el.style.height = '100px'; el.style.flex = 'none'; }")
            assert component_list.evaluate('el => el.scrollHeight > el.clientHeight')
            bounds = component_list.bounding_box()
            page.mouse.move(bounds['x'] + bounds['width'] / 2, bounds['y'] + bounds['height'] / 2)
            page.mouse.wheel(0, 120)
            page.wait_for_timeout(80)
            assert component_list.evaluate('(el) => el.scrollTop') > 0, 'Library wheel should scroll its list'
            assert page.locator('#zoom-label').inner_text() == drawer_zoom, 'Library scrolling must not zoom the canvas'
            page.locator('#components').evaluate("el => { el.style.height = '60px'; el.style.flex = 'none'; el.scrollTop = 45; }")
            assert page.locator('#components').evaluate('(el) => el.scrollTop') > 0
            page.locator('[data-category="meta"]').click()
            expect(page.locator('#components')).to_have_js_property('scrollTop', 0)
            page.locator('[data-category="presets"]').click()
            expect(page.locator('#components')).to_have_js_property('scrollTop', 0)
            expect(page.locator('#components')).to_contain_text('Reusable groups and ready-to-run example pipelines.')
            preset_bounds = page.locator('#components').evaluate("""el => {
                el.scrollTop = el.scrollHeight;
                const last = el.lastElementChild.getBoundingClientRect();
                const footer = document.querySelector('#new-meta').getBoundingClientRect();
                return {lastBottom: last.bottom, footerTop: footer.top};
            }""")
            assert preset_bounds['lastBottom'] <= preset_bounds['footerTop'] + 1, preset_bounds
            screenshot_dir = os.environ.get('GRAPHIMO_VISUAL_SCREENSHOTS')
            if screenshot_dir:
                page.screenshot(path=str(Path(screenshot_dir) / 'graphimo-rc5-light.png'))
            page.locator('#more-btn').click()
            page.locator('#theme-toggle').click()  # system -> light
            page.locator('#more-btn').click()
            page.locator('#theme-toggle').click()  # light -> dark
            expect(page.locator('html')).to_have_attribute('data-theme', 'dark')
            page.locator('#more-btn').click()
            with page.expect_download() as exported:
                page.locator('#export-python').click()
            assert exported.value.suggested_filename == 'graphimo-python-project.zip'
            if screenshot_dir:
                page.screenshot(path=str(Path(screenshot_dir) / 'graphimo-rc5-dark.png'))
            meta = page.locator('.node[data-kind="meta"]')
            page.set_viewport_size({'width': 768, 'height': 1024})
            meta.locator('.node-header strong').dblclick()
            expect(page.locator('#meta-dialog')).to_be_visible()
            expect(page.locator('.meta-layer')).to_have_count(len(model['elements']))
            expect(page.locator('#meta-focus-toggle')).to_be_hidden()
            assert len(model['elements']) >= 36
            left_output_geometry = page.evaluate("""() => {
                const ports = [...document.querySelectorAll('.meta-layer .port.output.outgoing-left')];
                return ports.map(port => {
                    const card = port.closest('.meta-layer').getBoundingClientRect();
                    const handle = port.querySelector('.handle.out').getBoundingClientRect();
                    return {element: port.closest('.meta-layer').dataset.element,
                        offset: (handle.left + handle.width / 2 - card.left) / card.width};
                });
            }""")
            assert left_output_geometry, 'the folded graph includes left-facing outputs'
            assert all(port['offset'] <= .1 for port in left_output_geometry), left_output_geometry
            aligned_ports = page.evaluate("""model => {
                for (const edge of model.edges || []) {
                    const source = document.querySelector(`.meta-layer[data-element="${edge.source.element_id}"]`);
                    const target = document.querySelector(`.meta-layer[data-element="${edge.target.element_id}"]`);
                    if (!source || !target) continue;
                    const dx = Math.abs(parseFloat(source.style.left) - parseFloat(target.style.left));
                    const dy = parseFloat(target.style.top) - parseFloat(source.style.top);
                    if (dx >= 40 || dy <= 0) continue;
                    const output = document.getElementById(`meta-${edge.source.element_id}-out-${edge.source.port}`);
                    const input = document.getElementById(`meta-${edge.target.element_id}-in-${edge.target.port}`);
                    const inputSocket = input?.closest('.meta-top-socket');
                    const inputLabelElement = inputSocket?.querySelector('.port-name');
                    const inputLabel = inputLabelElement?.textContent;
                    const inputLabelCenter = inputLabelElement?.getBoundingClientRect().left + inputLabelElement?.getBoundingClientRect().width / 2;
                    const inputHandleCenter = input?.getBoundingClientRect().left + input.getBoundingClientRect().width / 2;
                    const outputSocket = output?.closest('.meta-bottom-socket');
                    const outputLabelElement = outputSocket?.querySelector('.port-name');
                    const outputLabelCenter = outputLabelElement?.getBoundingClientRect().left + outputLabelElement?.getBoundingClientRect().width / 2;
                    const outputHandleCenter = output?.getBoundingClientRect().left + output.getBoundingClientRect().width / 2;
                    if (output?.closest('.meta-bottom-socket') && inputSocket && inputLabel === edge.target.port)
                        return {sourceBottom: true, sourceSocketHeight: outputSocket.getBoundingClientRect().height,
                            labelDelta: Math.abs(inputLabelCenter - inputHandleCenter), outputLabel: outputLabelElement?.textContent,
                            outputLabelDelta: Math.abs(outputLabelCenter - outputHandleCenter), outputPort: edge.source.port,
                            inputLabel, target: edge.target.port,
                            source: edge.source.element_id, targetId: edge.target.element_id};
                }
                return null;
            }""", model)
            assert aligned_ports and aligned_ports['sourceBottom'], aligned_ports
            assert aligned_ports['sourceSocketHeight'] == 0, aligned_ports
            assert aligned_ports['labelDelta'] <= 1, aligned_ports
            assert aligned_ports['outputLabel'] == aligned_ports['outputPort'], aligned_ports
            assert aligned_ports['outputLabelDelta'] <= 1, aligned_ports
            bottom_shape_clearance = page.evaluate("""() => [...document.querySelectorAll('.meta-layer.has-bottom-socket')].map(card => {
                const shape = card.querySelector('.layer-shape')?.getBoundingClientRect();
                const label = card.querySelector('.meta-bottom-socket .port-name')?.getBoundingClientRect();
                return {element: card.dataset.element, shapeBottom: shape?.bottom, labelTop: label?.top,
                    separated: !shape || !label || shape.bottom <= label.top + 1};
            })""")
            assert bottom_shape_clearance, 'the visual fixture exercises bottom sockets with tensor metadata'
            assert all(item['separated'] for item in bottom_shape_clearance), bottom_shape_clearance
            meta_overlaps = page.evaluate("""() => {
                const cards = [...document.querySelectorAll('.meta-layer')].map(el => ({
                    id: el.dataset.element, x: parseFloat(el.style.left), y: parseFloat(el.style.top),
                    width: el.offsetWidth, height: el.offsetHeight,
                }));
                const overlaps = [];
                for (let i = 0; i < cards.length; i++) for (let j = i + 1; j < cards.length; j++) {
                    const a = cards[i], b = cards[j];
                    const width = Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x);
                    const height = Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y);
                    if (width > 1 && height > 1) overlaps.push([a.id, b.id, width, height]);
                }
                return overlaps;
            }""")
            assert not meta_overlaps, meta_overlaps
            vertical_socket_gaps = page.evaluate("""model => (model.edges || []).flatMap(edge => {
                const source = document.querySelector(`.meta-layer[data-element="${edge.source.element_id}"]`);
                const target = document.querySelector(`.meta-layer[data-element="${edge.target.element_id}"]`);
                if (!source || !target || Math.abs(parseFloat(source.style.left) - parseFloat(target.style.left)) >= 40)
                    return [];
                const gap = parseFloat(target.style.top) - parseFloat(source.style.top) - source.offsetHeight;
                return [gap];
            })""", model)
            assert vertical_socket_gaps and min(vertical_socket_gaps) >= 16, vertical_socket_gaps
            fitted_zoom = float(page.locator('#meta-zoom-level').inner_text().removesuffix('%'))
            assert 25 < fitted_zoom < 70, fitted_zoom
            deep_positions = page.locator('.meta-layer[data-element^="long-layer-"]').evaluate_all(
                "els => els.map(el => ({x: parseFloat(el.style.left), y: parseFloat(el.style.top)}))"
            )
            assert any(
                abs(deep_positions[index + 1]['y'] - deep_positions[index]['y']) > 100
                and deep_positions[index + 1]['x'] <= deep_positions[index]['x']
                for index in range(len(deep_positions) - 1)
            ), deep_positions
            layer_bounds = page.evaluate("""() => {
                const work = document.querySelector('.meta-work').getBoundingClientRect();
                return [...document.querySelectorAll('.meta-layer')].map(el => {
                    const r = el.getBoundingClientRect();
                    return r.left >= work.left - 1 && r.right <= work.right + 1
                        && r.top >= work.top - 1 && r.bottom <= work.bottom + 1;
                });
            }""")
            assert all(layer_bounds), layer_bounds
            assert page.locator('.meta-layer .layer-shape').first.inner_text().startswith('shape ')
            qk = page.locator('.meta-layer[data-element="fixture-qk-matmul"]')
            assert qk.evaluate("el => el.classList.contains('multi-input')")
            qk_port_gap = qk.locator('.port.input').evaluate_all("""ports => {
                const zoom = Number.parseFloat(document.querySelector('#meta-zoom-level').textContent) / 100;
                const centers = ports.map(port => {
                    const box = port.getBoundingClientRect();
                    return (box.top + box.height / 2) / zoom;
                }).sort((a, b) => a - b);
                return centers.length === 2 ? centers[1] - centers[0] : null;
            }""")
            assert qk_port_gap and qk_port_gap >= 30, qk_port_gap
            page.locator('.meta-layer[data-element="long-layer-15"]').click()
            expect(page.locator('#meta-focus-toggle')).to_be_visible()
            assert page.locator('#meta-focus-toggle').evaluate("el => el.parentElement.classList.contains('meta-toolbar')")
            expect(page.locator('#meta-right')).to_contain_text('Inferred shape')
            expect(page.locator('#meta-right')).to_contain_text('shape batch × 48 · float32')
            expect(page.locator('#meta-right')).to_be_visible()
            panel_zoom = float(page.locator('#meta-zoom-level').inner_text().removesuffix('%'))
            assert panel_zoom >= fitted_zoom - 1, (fitted_zoom, panel_zoom)
            selected_layer_fits = page.evaluate("""() => {
                const work = document.querySelector('#meta-work').getBoundingClientRect();
                const selected = document.querySelector('.meta-layer.active');
                const r = selected.getBoundingClientRect();
                return r.left >= work.left - 1 && r.right <= work.right + 1
                    && r.top >= work.top + 59 && r.bottom <= work.bottom - 55
                    && document.querySelectorAll('.meta-layer').length > 30;
            }""")
            assert selected_layer_fits
            page.locator('#meta-fit').click()
            page.wait_for_function("""() => [...document.querySelectorAll('.meta-layer')].every(el => {
                const work = document.querySelector('#meta-work').getBoundingClientRect();
                const r = el.getBoundingClientRect();
                return r.left >= work.left - 1 && r.right <= work.right + 1
                    && r.top >= work.top + 59 && r.bottom <= work.bottom - 55;
            })""")
            panel_layer_bounds = page.evaluate("""() => {
                const work = document.querySelector('.meta-work').getBoundingClientRect();
                const r = document.querySelector('.meta-layer.active').getBoundingClientRect();
                return r.left >= work.left - 1 && r.right <= work.right + 1
                    && r.top >= work.top - 1 && r.bottom <= work.bottom + 1;
            }""")
            assert panel_layer_bounds, panel_layer_bounds
            reserved = page.evaluate("""() => {
                const work = document.querySelector('#meta-work').getBoundingClientRect();
                const inspector = document.querySelector('#meta-right').getBoundingClientRect();
                return {workRight: work.right, inspectorLeft: inspector.left};
            }""")
            assert reserved['workRight'] <= reserved['inspectorLeft'], reserved
            page.locator('#meta-focus-toggle').click()
            expect(page.locator('#meta-right')).to_be_hidden()
            expect(page.locator('#meta-inspector')).to_have_attribute('aria-expanded', 'false')
            expect(page.locator('#meta-focus-toggle')).to_have_attribute('aria-pressed', 'true')
            focused_zoom = float(page.locator('#meta-zoom-level').inner_text().removesuffix('%'))
            assert focused_zoom > fitted_zoom, (focused_zoom, fitted_zoom)
            focused_context = page.evaluate("""model => {
                const work = document.querySelector('#meta-work').getBoundingClientRect();
                const selected = document.querySelector('.meta-layer.active');
                const ids = new Set([selected.dataset.element]);
                for (const edge of model.edges || []) {
                    if (edge.source.element_id === selected.dataset.element) ids.add(edge.target.element_id);
                    if (edge.target.element_id === selected.dataset.element) ids.add(edge.source.element_id);
                }
                const bounds = [...ids].map(id => document.querySelector(`.meta-layer[data-element="${id}"]`))
                    .filter(Boolean).map(el => el.getBoundingClientRect());
                const visible = [...document.querySelectorAll('.meta-layer:not(.focus-hidden)')];
                const hidden = [...document.querySelectorAll('.meta-layer.focus-hidden')];
                const visibleEdges = [...document.querySelectorAll('#meta-edges .meta-wire')];
                return bounds.every(r => r.left >= work.left - 1 && r.right <= work.right + 1
                    && r.top >= work.top + 59 && r.bottom <= work.bottom - 55)
                    && visible.length === ids.size
                    && hidden.length === model.elements.length - ids.size
                    && visibleEdges.length === model.edges.filter(edge =>
                        ids.has(edge.source.element_id) && ids.has(edge.target.element_id)).length;
            }""", model)
            assert focused_context, 'Focus should show only the selected layer and direct neighbors, with the full neighborhood in the safe work area'
            page.locator('#meta-inspector').click()
            expect(page.locator('#meta-right')).to_be_visible()
            page.get_by_role('button', name='View generated Python').click()
            expect(page.locator('#meta-code-dialog')).to_be_visible()
            code_dialog_width = page.evaluate("""() => ({dialog: document.querySelector('#meta-code-dialog').clientWidth, viewport: innerWidth})""")
            assert code_dialog_width['dialog'] >= code_dialog_width['viewport'] * .9, code_dialog_width
            wrapped = page.locator('#meta-code').evaluate("el => ({scrollWidth: el.scrollWidth, clientWidth: el.clientWidth, whiteSpace: getComputedStyle(el).whiteSpace, overflowWrap: getComputedStyle(el).overflowWrap})")
            assert wrapped['scrollWidth'] <= wrapped['clientWidth'] + 1, wrapped
            assert wrapped['whiteSpace'] == 'pre-wrap' and wrapped['overflowWrap'] == 'anywhere', wrapped
            page.locator('#meta-code-wrap').click()
            code_fit = page.locator('#meta-code').evaluate("el => { el.scrollLeft = el.scrollWidth; return {scrollWidth: el.scrollWidth, clientWidth: el.clientWidth, scrollLeft: el.scrollLeft, whiteSpace: getComputedStyle(el).whiteSpace, overflowX: getComputedStyle(el).overflowX}; }")
            assert code_fit['scrollWidth'] > code_fit['clientWidth'], code_fit
            assert code_fit['scrollLeft'] > 0, code_fit
            assert code_fit['whiteSpace'] == 'pre' and code_fit['overflowX'] == 'auto', code_fit
            page.locator('#meta-code-close').click()
            expect(page.locator('#meta-focus-toggle')).to_have_text('Show full graph')
            page.locator('#meta-focus-toggle').click()
            expect(page.locator('.meta-layer.focus-hidden')).to_have_count(0)
            expect(page.locator('#meta-edges .meta-wire')).to_have_count(len(model['edges']))
            expect(page.locator('#meta-focus-toggle')).to_have_text('Focus layer')
            page.locator('#meta-focus-toggle').click()
            page.wait_for_function("document.querySelectorAll('.meta-layer.focus-hidden').length > 0")
            focused_zoom = float(page.locator('#meta-zoom-level').inner_text().removesuffix('%'))
            toolbar_tops = page.locator('.meta-toolbar button:not([hidden])').evaluate_all(
                "els => els.map(el => el.getBoundingClientRect().top)"
            )
            assert max(toolbar_tops) - min(toolbar_tops) < 3, toolbar_tops
            focused_bounds = page.evaluate("""model => {
                const work = document.querySelector('#meta-work').getBoundingClientRect();
                const card = document.querySelector('.meta-layer.active').getBoundingClientRect();
                const x = card.left + card.width / 2, y = card.top + card.height / 2;
                const selected = document.querySelector('.meta-layer.active');
                const ids = new Set([selected.dataset.element]);
                for (const edge of model.edges || []) {
                    if (edge.source.element_id === selected.dataset.element) ids.add(edge.target.element_id);
                    if (edge.target.element_id === selected.dataset.element) ids.add(edge.source.element_id);
                }
                const bounds = [...ids].map(id => document.querySelector(`.meta-layer[data-element="${id}"]`))
                    .filter(Boolean).map(el => el.getBoundingClientRect());
                const neighborhood = {
                    left: Math.min(...bounds.map(rect => rect.left)),
                    right: Math.max(...bounds.map(rect => rect.right)),
                    top: Math.min(...bounds.map(rect => rect.top)),
                    bottom: Math.max(...bounds.map(rect => rect.bottom)),
                };
                return {inside: x >= work.left && x <= work.right && y >= work.top && y <= work.bottom,
                    x, y, neighborhood,
                    neighborhoodCenter: {x: (neighborhood.left + neighborhood.right) / 2, y: (neighborhood.top + neighborhood.bottom) / 2},
                    work: {left: work.left, right: work.right, top: work.top, bottom: work.bottom}};
            }""", model)
            assert focused_bounds['inside'], focused_bounds
            assert abs(focused_bounds['neighborhoodCenter']['x'] - (focused_bounds['work']['left'] + focused_bounds['work']['right']) / 2) <= 2, focused_bounds
            assert abs(focused_bounds['neighborhoodCenter']['y'] - (focused_bounds['work']['top'] + focused_bounds['work']['bottom']) / 2) <= 2, focused_bounds
            page.locator('#meta-inspector').click()
            assert float(page.locator('#meta-zoom-level').inner_text().removesuffix('%')) == focused_zoom
            pan_before = page.locator('#meta-world').get_attribute('style')
            work_box = page.locator('#meta-work').bounding_box()
            page.mouse.move(work_box['x'] + 12, work_box['y'] + 130)
            page.mouse.down()
            page.mouse.move(work_box['x'] + 62, work_box['y'] + 160, steps=3)
            page.mouse.up()
            assert page.locator('#meta-world').get_attribute('style') != pan_before
            page.locator('#meta-fit').click()
            page.locator('#meta-zoom-out').click()
            expect(page.locator('.meta-layer.focus-hidden')).to_have_count(0)
            expect(page.locator('#meta-edges .meta-wire')).to_have_count(len(model['edges']))
            zoomed_out = float(page.locator('#meta-zoom-level').inner_text().removesuffix('%'))
            assert zoomed_out < fitted_zoom, (fitted_zoom, zoomed_out)
            page.locator('#meta-zoom-in').click()
            assert float(page.locator('#meta-zoom-level').inner_text().removesuffix('%')) > zoomed_out
            page.locator('#meta-fit').click()
            refit_zoom = float(page.locator('#meta-zoom-level').inner_text().removesuffix('%'))
            assert refit_zoom >= panel_zoom, (panel_zoom, refit_zoom)
            refit_bounds = page.evaluate("""() => {
                const work = document.querySelector('#meta-work').getBoundingClientRect();
                const world = document.querySelector('#meta-world');
                const bad = [...document.querySelectorAll('.meta-layer')].map(card => {
                    const r = card.getBoundingClientRect();
                    return {id: card.dataset.element, left:r.left, right:r.right, top:r.top, bottom:r.bottom,
                        workBottom: work.bottom, worldHeight: world.style.height, transform: world.style.transform,
                        localTop: card.style.top, localHeight: card.offsetHeight,
                        fit:r.left >= work.left - 1 && r.right <= work.right + 1
                            && r.top >= work.top + 59 && r.bottom <= work.bottom - 55};
                }).filter(card => !card.fit);
                return {bad, workTop: work.top, workBottom: work.bottom, workHeight: document.querySelector('#meta-work').clientHeight,
                    worldTop: world.offsetTop, worldHeight: world.style.height, worldTransform: world.style.transform};
            }""")
            assert not refit_bounds['bad'], json.dumps(refit_bounds)
            glyph = page.locator('.meta-layer .role-mark .icon').first
            assert glyph.evaluate('(el) => getComputedStyle(el).position') != 'absolute'
            assert glyph.evaluate('(el) => getComputedStyle(el).width') == '16px'
            zoom_before_library = float(page.locator('#meta-zoom-level').inner_text().removesuffix('%'))
            page.locator('#meta-library').click()
            expect(page.locator('#meta-left')).to_be_visible()
            # Opening the drawer preserves the reading scale and centers the
            # selected layer. Full-scope framing stays an explicit Fit action.
            page.wait_for_function("""() => {
                const work = document.querySelector('#meta-work').getBoundingClientRect();
                const selected = document.querySelector('.meta-layer.active');
                if (!selected) return true;
                const r = selected.getBoundingClientRect();
                return r.left >= work.left - 1 && r.right <= work.right + 1
                    && r.top >= work.top + 59 && r.bottom <= work.bottom - 55;
            }""")
            zoom_with_library = float(page.locator('#meta-zoom-level').inner_text().removesuffix('%'))
            library_bounds = page.evaluate("""() => ({
                libraryRight: document.querySelector('#meta-left').getBoundingClientRect().right,
                workLeft: document.querySelector('#meta-work').getBoundingClientRect().left,
                work: document.querySelector('#meta-work').getBoundingClientRect().toJSON(),
                cards: [...document.querySelectorAll('.meta-layer')].map(card => card.getBoundingClientRect().toJSON()),
                })""")
            assert library_bounds['libraryRight'] <= library_bounds['workLeft'], library_bounds
            work = library_bounds['work']
            assert abs(zoom_with_library - zoom_before_library) < 0.1, (zoom_before_library, zoom_with_library)
            selected_bounds = page.locator('.meta-layer.active').bounding_box()
            assert selected_bounds['x'] >= work['x'] - 1 and selected_bounds['x'] + selected_bounds['width'] <= work['right'] + 1, library_bounds
            assert selected_bounds['y'] >= work['y'] + 59 and selected_bounds['y'] + selected_bounds['height'] <= work['bottom'] - 55, library_bounds
            assert page.locator('#meta-edges path.meta-wire.residual').count() >= 1
            fanout_style = page.locator('#meta-edges path.meta-wire.fanout:not(.related)').evaluate_all("els => els.map(el => Number(getComputedStyle(el).opacity))")
            assert fanout_style and max(fanout_style) < .5, fanout_style
            edge_layers = page.locator('#meta-edges').evaluate("el => [...el.children].map(group => ({residual: !!group.querySelector('.meta-wire.residual'), fanout: !!group.querySelector('.meta-wire.fanout'), primary: !!group.querySelector('.meta-wire:not(.residual):not(.fanout)')}))")
            assert edge_layers == [
                {'residual': True, 'fanout': True, 'primary': False},
                {'residual': False, 'fanout': False, 'primary': True},
            ], edge_layers
            page.locator('#meta-fit').click()
            page.wait_for_function("""() => [...document.querySelectorAll('.meta-layer:not(.focus-hidden)')].every(card => {
                const work = document.querySelector('#meta-work').getBoundingClientRect();
                const rect = card.getBoundingClientRect();
                return rect.left >= work.left - 1 && rect.right <= work.right + 1
                    && rect.top >= work.top + 59 && rect.bottom <= work.bottom - 55;
            })""")
            palette_layout = page.locator('#meta-left .meta-palette').evaluate("""async el => {
                    el.scrollTop = Math.min(155, el.scrollHeight - el.clientHeight - 80);
                    await new Promise(resolve => setTimeout(resolve, 400));
                el.scrollTop = el.scrollHeight;
                    await new Promise(resolve => setTimeout(resolve, 400));
                    const lastRow = el.lastElementChild.getBoundingClientRect(), palette = el.getBoundingClientRect();
                return ({
                display: getComputedStyle(el).display,
                columns: getComputedStyle(el.querySelector('.meta-palette-row')).gridTemplateColumns.split(' ').length,
                scrollSnapType: getComputedStyle(el).scrollSnapType,
                buttonHeight: el.querySelector('button')?.getBoundingClientRect().height ?? 0,
                maxHeight: el.getBoundingClientRect().height,
                overflowX: getComputedStyle(el).overflowX,
                horizontalOverflow: el.scrollWidth > el.clientWidth + 1,
                scrollHeight: el.scrollHeight,
                clientHeight: el.clientHeight,
                paletteBottom: el.getBoundingClientRect().bottom,
                lastButtonBottomAfterScroll: el.lastElementChild.lastElementChild.getBoundingClientRect().bottom,
                    lastRowTopAfterScroll: lastRow.top,
                    lastRowBottomAfterScroll: lastRow.bottom,
                paletteTopAfterScroll: el.getBoundingClientRect().top,
                paletteBottomAfterScroll: el.getBoundingClientRect().bottom,
                })}""")
            assert palette_layout['display'] == 'flex', palette_layout
            assert palette_layout['columns'] >= 2, palette_layout
            assert palette_layout['scrollSnapType'].startswith('y'), palette_layout
            assert palette_layout['buttonHeight'] <= 40, palette_layout
            assert palette_layout['maxHeight'] <= 480, palette_layout
            assert palette_layout['overflowX'] == 'hidden', palette_layout
            assert not palette_layout['horizontalOverflow'], palette_layout
            assert palette_layout['scrollHeight'] > palette_layout['clientHeight'], palette_layout
            assert palette_layout['lastButtonBottomAfterScroll'] <= palette_layout['paletteBottomAfterScroll'] + 1, palette_layout
            assert palette_layout['lastButtonBottomAfterScroll'] >= palette_layout['paletteTopAfterScroll'], palette_layout
            assert palette_layout['lastRowTopAfterScroll'] >= palette_layout['paletteTopAfterScroll'] - 1, palette_layout
            assert palette_layout['lastRowBottomAfterScroll'] <= palette_layout['paletteBottomAfterScroll'] + 1, palette_layout
            expect(page.locator('#meta-left .meta-palette-hint')).to_have_text('Scroll to explore every layer and group')
            page.locator('#meta-tab-parameters').click()
            expect(page.locator('#meta-tab-parameters')).to_have_attribute('aria-selected', 'true')
            expect(page.locator('#meta-panel-parameters')).to_be_visible()
            expect(page.locator('#meta-panel-parameters .meta-parameters-heading')).to_have_text('Model parameters')
            expect(page.locator('#meta-panel-layers')).to_be_hidden()
            page.locator('#meta-tab-layers').click()
            expect(page.locator('#meta-tab-layers')).to_have_attribute('aria-selected', 'true')
            expect(page.locator('#meta-panel-layers .meta-palette')).to_be_visible()
            page.locator('#meta-library').click()
            page.wait_for_function("""expected => {
                const zoom = Number(document.querySelector('#meta-zoom-level').textContent.replace('%', ''));
                return document.querySelector('#meta-left').classList.contains('hidden')
                    && Math.abs(zoom - expected) < 0.1;
            }""", arg=zoom_before_library)
            restored_zoom = float(page.locator('#meta-zoom-level').inner_text().removesuffix('%'))
            assert abs(restored_zoom - zoom_before_library) < 0.1, (zoom_before_library, restored_zoom)
            # At this width the automatic layer layout keeps the same two
            # columns before and after the drawer opens. This exercises the
            # no-reflow path where cameraNeedsFit used to force a tiny zoom.
            page.set_viewport_size({'width': 800, 'height': 900})
            page.wait_for_timeout(100)
            for _ in range(3):
                page.locator('#meta-zoom-in').click()
            narrow_zoom = float(page.locator('#meta-zoom-level').inner_text().removesuffix('%'))
            page.locator('#meta-library').click()
            expect(page.locator('#meta-left')).to_be_visible()
            page.wait_for_function("""() => {
                const work = document.querySelector('#meta-work').getBoundingClientRect();
                const selected = document.querySelector('.meta-layer.active');
                if (!selected) return false;
                const rect = selected.getBoundingClientRect();
                return rect.left >= work.left - 1 && rect.right <= work.right + 1
                    && rect.top >= work.top + 59 && rect.bottom <= work.bottom - 55;
            }""")
            narrow_zoom_with_library = float(page.locator('#meta-zoom-level').inner_text().removesuffix('%'))
            assert abs(narrow_zoom_with_library - narrow_zoom) < 0.1, (narrow_zoom, narrow_zoom_with_library)
            page.locator('#meta-fit').click()
            page.wait_for_function("""() => [...document.querySelectorAll('.meta-layer:not(.focus-hidden)')].every(card => {
                const work = document.querySelector('#meta-work').getBoundingClientRect();
                const rect = card.getBoundingClientRect();
                return rect.left >= work.left - 1 && rect.right <= work.right + 1
                    && rect.top >= work.top + 59 && rect.bottom <= work.bottom - 55;
            })""")
            page.locator('#meta-library').click()
            page.wait_for_function("""() => document.querySelector('#meta-left').classList.contains('hidden')""")
            page.set_viewport_size({'width': 1440, 'height': 900})
            if screenshot_dir:
                page.screenshot(path=str(Path(screenshot_dir) / 'graphimo-rc5-metablock.png'))
            page.locator('#meta-close').click()
            page.set_viewport_size({'width': 1440, 'height': 900})
            size_before = node.bounding_box()
            handle = node.locator('.node-resize')
            handle_box = handle.bounding_box()
            page.mouse.move(handle_box['x'] + handle_box['width']/2, handle_box['y'] + handle_box['height']/2)
            page.mouse.down()
            page.mouse.move(handle_box['x'] + handle_box['width']/2 + 24, handle_box['y'] + handle_box['height']/2 + 18, steps=2)
            live_size = node.evaluate("el => ({width: parseFloat(el.style.width), height: parseFloat(el.style.height)})")
            # Simulate the 650 ms state poll returning a changed server snapshot
            # while the pointer is still held. The active resize must retain its
            # local dimensions and pointer ownership until release.
            target['position']['width'] = size_before['width'] + 8
            target['position']['height'] = size_before['height'] + 8
            state['revision'] = state.get('revision', 0) + 1
            page.wait_for_timeout(800)
            after_poll = node.evaluate("el => ({width: parseFloat(el.style.width), height: parseFloat(el.style.height)})")
            assert abs(after_poll['width'] - live_size['width']) < 0.1, (live_size, after_poll)
            assert abs(after_poll['height'] - live_size['height']) < 0.1, (live_size, after_poll)
            page.mouse.move(handle_box['x'] + handle_box['width']/2 + 90, handle_box['y'] + handle_box['height']/2 + 65, steps=4)
            page.mouse.up()
            page.wait_for_timeout(150)
            assert len(layout_actions) == 1, layout_actions
            assert layout_actions[0]['width'] > size_before['width'] + 8
            assert layout_actions[0]['height'] > size_before['height'] + 8
            assert 'source' not in layout_actions[0]
            assert not errors, errors
        finally:
            browser.close()


def test_logs_show_helpful_empty_state(tmp_path):
    file = tmp_path / 'demo.py'
    shutil.copy(ROOT / 'examples' / 'demo.py', file)
    project = Project(file)
    try:
        state = project.view()
    finally:
        project.close()
    state['logs'] = []

    def route_request(route):
        path = route.request.url.split('graphimo.invalid', 1)[-1].split('?', 1)[0]
        if path in ('/api/bootstrap', '/api/state'):
            data = {'/api/bootstrap': {'token': 'fixture'}, '/api/state': state}[path]
            route.fulfill(json=data)
        elif path == '/' or path.startswith('/assets/'):
            asset = WEB / ('index.html' if path == '/' else path.removeprefix('/assets/'))
            if asset.is_file():
                route.fulfill(body=asset.read_bytes(), content_type=mimetypes.guess_type(str(asset))[0] or 'application/octet-stream')
            else:
                route.fulfill(status=404, body='Not found')
        else:
            route.abort()

    with sync_playwright() as pw:
        binary = os.environ.get('CHROMIUM_PATH') or shutil.which('chromium')
        browser = pw.chromium.launch(executable_path=binary, headless=True, args=['--no-sandbox'] if binary else [])
        try:
            page = browser.new_page(viewport={'width': 1440, 'height': 900})
            page.route('**/*', route_request)
            try:
                page.goto('https://graphimo.invalid/')
            except PlaywrightError as exc:
                if 'ERR_BLOCKED_BY_ADMINISTRATOR' in str(exc):
                    pytest.skip('Browser environment policy blocks offline navigation too.')
                raise
            page.locator('#logs-btn').click()
            expect(page.locator('#log-text')).to_have_text('No runs yet. Run a block or the graph to see execution logs here.')
        finally:
            browser.close()
