"""Computer-driven browser regression for discovering nested PyTorch layers."""
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import Error as PlaywrightError, expect, sync_playwright

from graphimo_web.extensions import ExtensionManager
from graphimo_web.project import Project


ROOT = Path(__file__).parents[1]


def test_meta_block_exposes_direct_shortcut_to_grouped_layers(tmp_path):
    notebook = tmp_path / 'meta-shortcut.py'
    shutil.copy(ROOT / 'examples' / 'demo.py', notebook)
    project = Project(notebook)
    try:
        ExtensionManager(project).create('pytorch.model', 'ShortcutAttention', {'template': 'self_attention'})
    finally:
        project.close()

    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, '-m', 'graphimo_web', str(notebook), '--port', str(port), '--no-browser'],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f'http://127.0.0.1:{port}'
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(url, timeout=.5).close()
                break
            except OSError:
                time.sleep(.1)
        else:
            pytest.fail('Graphimo Web server did not start')

        with sync_playwright() as playwright:
            binary = os.environ.get('CHROMIUM_PATH') or shutil.which('chromium')
            browser = playwright.chromium.launch(
                executable_path=binary,
                headless=True,
                args=['--no-sandbox'] if binary else [],
            )
            page = browser.new_page(viewport={'width': 1512, 'height': 1800})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            try:
                page.goto(url)
            except PlaywrightError as exc:
                if 'ERR_BLOCKED_BY_ADMINISTRATOR' in str(exc):
                    pytest.skip('Browser environment policy blocks localhost navigation; run on desktop.')
                raise

            meta = page.locator('.node[data-kind="meta"]')
            expect(meta).to_have_count(1)
            expect(meta.get_by_role('button', name='Open code for build_ShortcutAttention')).to_have_count(0)
            meta.hover()
            expect(meta.locator('.node-open')).to_have_attribute('aria-label', 'Open model graph for build_ShortcutAttention')
            meta.locator('.node-open').click()
            expect(page.locator('#meta-dialog')).to_be_visible()
            page.locator('#meta-inspector').click()
            page.get_by_role('button', name='View generated Python').click()
            expect(page.locator('#meta-code-title')).to_have_text('Generated PyTorch source')
            expect(page.locator('#meta-code-status')).to_contain_text('lines')
            page.context.grant_permissions(['clipboard-read', 'clipboard-write'])
            page.locator('#meta-code-copy').click()
            expect(page.locator('#meta-code-status')).to_have_text('Copied to clipboard')
            with page.expect_download() as downloaded:
                page.locator('#meta-code-download').click()
            assert downloaded.value.suggested_filename == 'graphimo-generated-model.py'
            page.locator('#meta-code-close').click()
            inspect_requests = []

            def inspect_route(route):
                payload = json.loads(route.request.post_data)
                inspect_requests.append(payload)
                route.fulfill(json={
                    'engine': 'PyTorch forward hooks',
                    'input': {'shape': payload['options']['shape'], 'dtype': payload['options']['dtype']},
                    'layers': [{'name': 'attention'}],
                })

            page.route('**/api/meta/inspect', inspect_route)
            prompt_defaults = []

            def accept_inspection_dialog(dialog):
                if dialog.type == 'prompt':
                    prompt_defaults.append(dialog.default_value)
                    dialog.accept(dialog.default_value)
                else:
                    dialog.dismiss()

            page.on('dialog', accept_inspection_dialog)
            page.locator('#meta-inspect-live').click()
            assert prompt_defaults == ['[2,8,32]', 'float32'], (
                prompt_defaults,
                page.locator('#meta-error').inner_text(),
            )
            page.wait_for_function("""() =>
                document.querySelector('#meta-code-title').textContent === 'Live model inspection'
                || document.querySelector('#meta-error').textContent.trim()
            """, timeout=15000)
            assert page.locator('#meta-code-title').inner_text() == 'Live model inspection', {
                'error': page.locator('#meta-error').inner_text(),
                'dialogOpen': page.locator('#meta-code-dialog').evaluate('(el) => el.open'),
            }
            expect(page.locator('#meta-code-title')).to_have_text('Live model inspection')
            inspection = json.loads(page.locator('#meta-code').inner_text())
            assert inspection['input']['shape'] == [2, 8, 32], inspection
            assert inspection['layers'], inspection
            assert inspect_requests[0]['options'] == {'shape': [2, 8, 32], 'dtype': 'float32', 'torchlens': False}
            page.locator('#meta-code-close').click()
            page.remove_listener('dialog', accept_inspection_dialog)
            page.unroute('**/api/meta/inspect', inspect_route)
            page.locator('#meta-inspector').click()

            shortcut = page.get_by_role('button', name='Open layer graph · attention')
            expect(shortcut).to_be_visible()
            expect(shortcut).to_contain_text('View attention layers')
            shortcut.focus()
            shortcut.press('Enter')
            expect(page.locator('#meta-title')).to_contain_text('group:self_attention')
            expect(page.locator('.meta-layer')).to_have_count(17)
            expect(page.locator('#meta-materialized')).to_have_text('Python synchronized')
            skip_connections = page.locator('#meta-skip-connections')
            page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
            expect(skip_connections).to_be_focused()
            assert skip_connections.evaluate("el => el.matches(':focus-visible')"), 'Keyboard-opened scope should reveal the skip control immediately.'
            skip_overlap = page.evaluate("""() => {
                const shortcut = document.querySelector('#meta-skip-connections').getBoundingClientRect();
                return [...document.querySelectorAll('.meta-layer:not(.focus-hidden), .meta-dialog .dialog-head, .meta-dialog .meta-dock, .meta-left:not(.hidden), .meta-right:not(.hidden)')]
                    .filter(element => !element.hidden)
                    .map(element => {
                        const box = element.getBoundingClientRect();
                        const width = Math.max(0, Math.min(shortcut.right, box.right) - Math.max(shortcut.left, box.left));
                        const height = Math.max(0, Math.min(shortcut.bottom, box.bottom) - Math.max(shortcut.top, box.top));
                        return {name: element.className || element.id, area: width * height};
                    })
                    .filter(overlap => overlap.area > 0);
            }""")
            assert not skip_overlap, f"Focused Skip to connections obscures scope content: {skip_overlap}"
            expected_first_connection = page.locator(
                '#meta-edges .edge-hit[aria-label="x_alias.output → q_proj.input"]'
            )
            expect(expected_first_connection).to_have_count(1)
            skip_connections.press('Enter')
            expect(expected_first_connection).to_be_focused()
            expect(page.locator('#meta-edge-tooltip')).to_have_text('x_alias.output → q_proj.input')
            expect(page.locator('.meta-layer .port-name[title="left"]').first).to_have_attribute('aria-label', 'Input left')
            page.locator('#meta-fit').click()
            page.wait_for_function("() => new Set([...document.querySelectorAll('.meta-layer')].map(card => card.style.left)).size === 5")
            attention_wire_crossings = page.evaluate("""() => {
                const paths = [...document.querySelectorAll('#meta-edges .meta-wire')];
                const wires = paths.map(path => {
                    const length = path.getTotalLength(), matrix = path.getScreenCTM();
                    const points = Array.from({length: 257}, (_, index) => {
                        const point = path.getPointAtLength(length * index / 256);
                        const screen = new DOMPoint(point.x, point.y).matrixTransform(matrix);
                        return [screen.x, screen.y];
                    });
                    return {source: path.dataset.source, target: path.dataset.target, points};
                });
                const orient = (p, q, r) => (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]);
                const crossings = [];
                for (let first = 0; first < wires.length; first++) for (let second = first + 1; second < wires.length; second++) {
                    const a = wires[first], b = wires[second];
                    for (let i = 1; i < a.points.length; i++) for (let j = 1; j < b.points.length; j++) {
                        const a0 = a.points[i - 1], a1 = a.points[i], b0 = b.points[j - 1], b1 = b.points[j];
                        if (orient(a0, a1, b0) * orient(a0, a1, b1) >= 0
                            || orient(b0, b1, a0) * orient(b0, b1, a1) >= 0) continue;
                        const endpoints = [a.points[0], a.points.at(-1), b.points[0], b.points.at(-1)];
                        const den = (a1[0] - a0[0]) * (b1[1] - b0[1]) - (a1[1] - a0[1]) * (b1[0] - b0[0]);
                        const t = ((b0[0] - a0[0]) * (b1[1] - b0[1]) - (b0[1] - a0[1]) * (b1[0] - b0[0])) / den;
                        const point = [a0[0] + t * (a1[0] - a0[0]), a0[1] + t * (a1[1] - a0[1])];
                        if (!endpoints.some(end => Math.hypot(end[0] - point[0], end[1] - point[1]) < 22))
                            crossings.push({a: `${a.source} → ${a.target}`, b: `${b.source} → ${b.target}`, point});
                    }
                }
                return crossings;
            }""")
            assert not attention_wire_crossings, f"Attention graph has crossing wires after Fit: {attention_wire_crossings}"
            initial_zoom = page.evaluate("() => Number(document.querySelector('#meta-zoom-level').textContent.replace('%',''))")
            page.locator('.meta-layer').first.click()
            expect(page.locator('#meta-right')).to_be_visible()
            edge_focus = page.evaluate("""() => {
                const selected = document.querySelector('.meta-layer.active')?.dataset.element;
                const wires = [...document.querySelectorAll('#meta-edges .meta-wire')];
                const related = wires.filter(path => path.classList.contains('related')
                    && (path.dataset.source.startsWith(selected + '.') || path.dataset.target.startsWith(selected + '.')));
                const unrelated = wires.filter(path => path.classList.contains('unrelated'));
                return {
                    related: related.length,
                    unrelated: unrelated.length,
                    relatedOpacity: getComputedStyle(related[0]).opacity,
                    unrelatedOpacity: getComputedStyle(unrelated[0]).opacity,
                    relatedWidth: getComputedStyle(related[0]).strokeWidth,
                    unrelatedWidth: getComputedStyle(unrelated[0]).strokeWidth,
                };
            }""")
            assert edge_focus['related'] > 0 and edge_focus['unrelated'] > 0, edge_focus
            assert float(edge_focus['relatedOpacity']) > float(edge_focus['unrelatedOpacity']), edge_focus
            assert float(edge_focus['relatedWidth'].removesuffix('px')) > float(edge_focus['unrelatedWidth'].removesuffix('px')), edge_focus
            layer_visibility = page.evaluate("""() => {
                const work = document.querySelector('#meta-work').getBoundingClientRect();
                const selected = document.querySelector('.meta-layer.active').getBoundingClientRect();
                return {
                    zoom: Number(document.querySelector('#meta-zoom-level').textContent.replace('%','')),
                    selectedFits: selected.left >= work.left - 1 && selected.right <= work.right + 1
                        && selected.top >= work.top + 59 && selected.bottom <= work.bottom - 55,
                    count: document.querySelectorAll('.meta-layer').length,
                };
            }""")
            assert layer_visibility['zoom'] >= initial_zoom - 1, layer_visibility
            assert layer_visibility['selectedFits'] and layer_visibility['count'] == 17, layer_visibility
            page.locator('#meta-fit').click()
            page.wait_for_function("""() => [...document.querySelectorAll('.meta-layer')].every(card => {
                const work = document.querySelector('#meta-work').getBoundingClientRect();
                const rect = card.getBoundingClientRect();
                return rect.left >= work.left - 1 && rect.right <= work.right + 1
                    && rect.top >= work.top + 59 && rect.bottom <= work.bottom - 55;
            })""")
            page.locator('#meta-inspector').click()
            page.locator('#meta-library').click()
            expect(page.locator('#meta-left')).to_be_visible()
            page.wait_for_function("() => new Set([...document.querySelectorAll('.meta-layer')].map(card => card.style.left)).size === 4")
            shape_label_collisions = page.evaluate("""() => {
                const collisions = [];
                for (const card of document.querySelectorAll('.meta-layer:not(.focus-hidden)')) {
                    const shape = card.querySelector('.layer-shape');
                    if (!shape) continue;
                    const a = shape.getBoundingClientRect();
                    for (const label of card.querySelectorAll('.port-name')) {
                        const b = label.getBoundingClientRect();
                        const overlapX = Math.min(a.right, b.right) - Math.max(a.left, b.left);
                        const overlapY = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
                        if (overlapX > 1 && overlapY > 1)
                            collisions.push({element: card.dataset.element, port: label.textContent,
                                overlap: `${overlapX.toFixed(1)}x${overlapY.toFixed(1)}`});
                    }
                }
                return collisions;
            }""")
            assert not shape_label_collisions, f"Layer shape overlaps its own port label(s): {shape_label_collisions}"
            page.wait_for_function("""() => {
                const error = path => {
                    const start = path.getPointAtLength(0), end = path.getPointAtLength(path.getTotalLength());
                    const matrix = path.getScreenCTM();
                    const screen = point => new DOMPoint(point.x, point.y).matrixTransform(matrix);
                    const source = document.getElementById('meta-' + path.dataset.source.replace('.', '-out-'));
                    const target = document.getElementById('meta-' + path.dataset.target.replace('.', '-in-'));
                    if (!source || !target) return Infinity;
                    const a = source.getBoundingClientRect(), b = target.getBoundingClientRect();
                    const p = screen(start), q = screen(end);
                    return Math.max(Math.hypot(p.x-a.x-a.width/2,p.y-a.y-a.height/2),
                        Math.hypot(q.x-b.x-b.width/2,q.y-b.y-b.height/2));
                };
                const wires = [...document.querySelectorAll('#meta-edges path.meta-wire')];
                return wires.length && Math.max(...wires.map(error)) < 3;
            }""")
            input_spacing = page.evaluate("""() => ({
                query_key: document.querySelector('.meta-layer[data-element="qk_matmul"]')?.classList.contains('multi-input'),
                value_matmul: document.querySelector('.meta-layer[data-element="attention_value"]')?.classList.contains('multi-input'),
            })""")
            assert input_spacing == {'query_key': True, 'value_matmul': False}, input_spacing
            edge_tooltips = page.evaluate("""() => {
                const left = document.querySelector('#meta-edges .edge-hit[data-source="q_scale.output"][data-target="qk_matmul.left"]');
                const right = document.querySelector('#meta-edges .edge-hit[data-source="k_transpose.output"][data-target="qk_matmul.right"]');
                return {
                    left: left?.getAttribute('aria-label'),
                    leftTitle: left?.querySelector('title')?.textContent,
                    right: right?.getAttribute('aria-label'),
                    rightTitle: right?.querySelector('title')?.textContent,
                };
            }""")
            assert edge_tooltips['left'] == 'q_scale.output → qk_matmul.left', edge_tooltips
            assert edge_tooltips['leftTitle'] == edge_tooltips['left'], edge_tooltips
            assert edge_tooltips['right'] == 'k_transpose.output → qk_matmul.right', edge_tooltips
            assert edge_tooltips['rightTitle'] == edge_tooltips['right'], edge_tooltips
            hover_point = page.evaluate("""() => {
                const tops = new Map();
                for (const path of document.querySelectorAll('#meta-edges .edge-hit')) {
                    const length = path.getTotalLength();
                    for (let index = 1; index < 100; index++) {
                        const fraction = index / 100;
                        const point = path.getPointAtLength(length * fraction);
                        const screen = new DOMPoint(point.x, point.y).matrixTransform(path.getScreenCTM());
                        if (screen.x <= 2 || screen.x >= innerWidth - 2 || screen.y <= 2 || screen.y >= innerHeight - 2)
                            continue;
                        const top = document.elementFromPoint(screen.x, screen.y);
                        if (top === path)
                            return {x: screen.x, y: screen.y, source: path.dataset.source, target: path.dataset.target};
                        const key = top ? `${top.tagName}.${top.getAttribute('class')}` : 'none';
                        tops.set(key, (tops.get(key) || 0) + 1);
                    }
                }
                return {tops: [...tops.entries()].sort((a,b) => b[1]-a[1]).slice(0,5)};
            }""")
            assert hover_point and hover_point.get('x'), f'No edge hit target is pointer-accessible: {hover_point}'
            page.mouse.move(hover_point['x'], hover_point['y'])
            hovered_selector = (
                f'#meta-edges .meta-wire[data-source="{hover_point["source"]}"]'
                f'[data-target="{hover_point["target"]}"]'
            )
            page.wait_for_function(
                f"() => document.querySelector('{hovered_selector}')?.classList.contains('hovered')"
            )
            expect(page.locator('#meta-edges .edge-halo.hovered')).to_have_count(1)
            edge_tooltip = page.locator('#meta-edge-tooltip')
            expect(edge_tooltip).to_be_visible()
            expect(edge_tooltip).to_have_text(f'{hover_point["source"]} → {hover_point["target"]}')
            hover_opacity = page.locator(hovered_selector).evaluate('(path) => getComputedStyle(path).opacity')
            assert hover_opacity == '1', f'Hovered edge should be visually promoted, got opacity={hover_opacity}'
            hover_context = page.evaluate("""() => {
                const svg = document.querySelector('#meta-edges');
                const wire = svg.querySelector('.meta-wire.hovered');
                const other = svg.querySelector('.meta-wire:not(.hovered)');
                return {active: svg.classList.contains('has-hovered-edge'),
                    hovered: getComputedStyle(wire).opacity,
                    other: getComputedStyle(other).opacity,
                    cursor: getComputedStyle(svg.querySelector('.edge-hit')).cursor};
            }""")
            assert hover_context['active'] and float(hover_context['other']) < float(hover_context['hovered']), hover_context
            assert hover_context['cursor'] == 'help', hover_context
            page.mouse.move(20, 20)
            page.wait_for_function(f"() => !document.querySelector('{hovered_selector}')?.classList.contains('hovered')")
            expect(edge_tooltip).to_be_hidden()
            expect(page.locator('#meta-edges')).not_to_have_class('has-hovered-edge')
            skip_connections = page.locator('#meta-skip-connections')
            expect(skip_connections).to_be_attached()
            first_edge = page.locator(
                '#meta-edges .edge-hit[aria-label="x_alias.output → q_proj.input"]'
            )
            expect(first_edge).to_have_count(1)
            skip_connections.focus()
            page.keyboard.press('Tab')
            page.keyboard.press('Shift+Tab')
            expect(skip_connections).to_be_focused()
            expect(skip_connections).to_be_visible()
            page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
            clearance = page.evaluate("""() => {
                const button = document.querySelector('#meta-skip-connections').getBoundingClientRect();
                const shell = document.querySelector('.meta-shell').getBoundingClientRect();
                const blockers = [...document.querySelectorAll(
                    '.meta-layer:not(.focus-hidden), .meta-dialog .dialog-head, .meta-dialog .meta-dock, .meta-left:not(.hidden), .meta-right:not(.hidden)'
                )].filter(element => !element.hidden).map(element => {
                    const box = element.getBoundingClientRect();
                    const x = Math.max(0, Math.min(button.right, box.right) - Math.max(button.left, box.left));
                    const y = Math.max(0, Math.min(button.bottom, box.bottom) - Math.max(button.top, box.top));
                    return {name: element.className || element.id, area: x * y};
                });
                return {inside: button.left >= shell.left && button.right <= shell.right
                    && button.top >= shell.top && button.bottom <= shell.bottom,
                    clip: getComputedStyle(document.querySelector('#meta-skip-connections')).clipPath,
                    blockers};
            }""")
            assert clearance['inside'], clearance
            assert clearance['clip'] == 'none', clearance
            assert not [item for item in clearance['blockers'] if item['area'] > 0], clearance
            skip_connections.press('Enter')
            expect(first_edge).to_be_focused()
            expect(edge_tooltip).to_be_visible()
            assert page.evaluate("document.activeElement.getAttribute('aria-label')") == first_edge.get_attribute('aria-label')
            keyboard_edge = page.locator(
                '#meta-edges .edge-hit[data-source="q_scale.output"][data-target="qk_matmul.left"]'
            )
            expect(keyboard_edge).to_have_attribute('role', 'button')
            expect(keyboard_edge).to_have_attribute('tabindex', '0')
            expect(keyboard_edge).to_have_attribute('aria-label', 'q_scale.output → qk_matmul.left')
            expect(keyboard_edge).to_have_attribute('aria-description', 'Press Enter or Space to disconnect.')
            keyboard_edge.focus()
            expect(edge_tooltip).to_be_visible()
            expect(edge_tooltip).to_have_text('q_scale.output → qk_matmul.left')
            expect(page.locator('#meta-edges')).to_have_class('has-hovered-edge')
            tooltip_clearance = page.evaluate("""() => {
                const tip = document.querySelector('#meta-edge-tooltip').getBoundingClientRect();
                return [...document.querySelectorAll('.meta-layer:not(.focus-hidden)')].map(card => {
                    const box = card.getBoundingClientRect();
                    return {name: card.dataset.element,
                        overlaps: tip.left < box.right && tip.right > box.left
                            && tip.top < box.bottom && tip.bottom > box.top};
                });
            }""")
            assert not any(card['overlaps'] for card in tooltip_clearance), tooltip_clearance
            page.wait_for_function("""() => {
                const edge = document.querySelector('#meta-edges .edge-hit:focus');
                const other = document.querySelector('#meta-edges .meta-wire:not(.hovered)');
                const wire = document.querySelector('#meta-edges .meta-wire.hovered');
                return edge && other && Number(getComputedStyle(edge).opacity) > 0.1
                    && wire && Number(getComputedStyle(other).opacity) < 0.1
                    && Number(getComputedStyle(wire).opacity) > 0.999;
            }""")
            focused_context = keyboard_edge.evaluate("""el => ({
                edge: getComputedStyle(el).opacity,
                wire: getComputedStyle(document.querySelector('.meta-wire.hovered')).opacity,
                other: getComputedStyle(document.querySelector('.meta-wire:not(.hovered)')).opacity,
            })""")
            assert float(focused_context['edge']) > 0.1, focused_context
            assert float(focused_context['wire']) > 0.99 and float(focused_context['other']) < 0.1, focused_context
            page.evaluate("""() => {
                window.__edgeConfirmCalls = 0;
                window.confirm = () => { window.__edgeConfirmCalls++; return false; };
            }""")
            keyboard_edge.press('Enter')
            assert page.evaluate('window.__edgeConfirmCalls') == 1
            keyboard_edge.press('Space')
            assert page.evaluate('window.__edgeConfirmCalls') == 2
            keyboard_edge.evaluate('(el) => el.blur()')
            expect(edge_tooltip).to_be_hidden()
            expect(page.locator('#meta-edges')).not_to_have_class('has-hovered-edge')
            wire_crossings = page.evaluate("""() => {
                const wires = [...document.querySelectorAll('#meta-edges path.meta-wire')];
                const edges = wires.map(path => ({
                    id: path.dataset.edgeId,
                    source: path.dataset.source,
                    target: path.dataset.target,
                }));
                const points = wires.map(path => {
                    const length = path.getTotalLength(), matrix = path.getScreenCTM();
                    return Array.from({length: 65}, (_, index) => {
                        const point = path.getPointAtLength(length * index / 64);
                        const screen = new DOMPoint(point.x, point.y).matrixTransform(matrix);
                        return [screen.x, screen.y];
                    });
                });
                const cross = (a, b) => a[0] * b[1] - a[1] * b[0];
                const crossings = [];
                for (let first = 0; first < points.length; first++)
                    for (let second = first + 1; second < points.length; second++)
                        for (let i = 1; i < points[first].length; i++)
                            for (let j = 1; j < points[second].length; j++) {
                                const a = points[first][i - 1], b = points[first][i];
                                const c = points[second][j - 1], d = points[second][j];
                                const r = [b[0] - a[0], b[1] - a[1]], s = [d[0] - c[0], d[1] - c[1]];
                                const den = cross(r, s);
                                if (Math.abs(den) < 1e-6) continue;
                                const q = [c[0] - a[0], c[1] - a[1]];
                                const t = cross(q, s) / den, u = cross(q, r) / den;
                                if (t > .04 && t < .96 && u > .04 && u < .96) {
                                    const at = [a[0] + t*r[0], a[1] + t*r[1]];
                                    const endpoints = [points[first][0], points[first].at(-1),
                                        points[second][0], points[second].at(-1)];
                                    if (endpoints.every(point => Math.hypot(at[0]-point[0], at[1]-point[1]) >= 12))
                                        crossings.push({first, second, at});
                                }
                            }
                const unique = new Map();
                for (const crossing of crossings) {
                    const key = `${crossing.first}:${crossing.second}`;
                    if (!unique.has(key)) unique.set(key, crossing);
                }
                return {wires: wires.length, crossings: [...unique.values()].map(item => ({
                    edges: [edges[item.first], edges[item.second]], at: item.at,
                }))};
            }""")
            assert wire_crossings['wires'] == 18, wire_crossings
            assert not wire_crossings['crossings'], f"Self-attention graph has crossing cables: {wire_crossings['crossings']}"
            page.locator('.meta-layer').first.click()
            page.locator('#meta-library').click()
            expect(page.locator('#meta-left')).to_be_visible()
            panel_layout = page.evaluate("""() => {
                const work = document.querySelector('#meta-work').getBoundingClientRect();
                const selected = document.querySelector('.meta-layer.active')?.getBoundingClientRect();
                return {zoom: Number(document.querySelector('#meta-zoom-level').textContent.replace('%','')),
                    selectedFits: !!selected && selected.left >= work.left - 1 && selected.right <= work.right + 1
                        && selected.top >= work.top + 59 && selected.bottom <= work.bottom - 55};
            }""")
            assert panel_layout['zoom'] >= 50, panel_layout
            assert panel_layout['selectedFits'], panel_layout
            drawer_open_wire_collisions = page.evaluate("""() => {
                const cards = [...document.querySelectorAll('.meta-layer:not(.focus-hidden)')].map(card => ({
                    id: card.dataset.element,
                    rect: card.getBoundingClientRect().toJSON(),
                }));
                const collisions = [];
                for (const path of document.querySelectorAll('#meta-edges .meta-wire')) {
                    const source = path.dataset.source.slice(0, path.dataset.source.lastIndexOf('.'));
                    const target = path.dataset.target.slice(0, path.dataset.target.lastIndexOf('.'));
                    const length = path.getTotalLength(), matrix = path.getScreenCTM();
                    for (let index = 1; index < 256; index++) {
                        const point = path.getPointAtLength(length * index / 256);
                        const screen = new DOMPoint(point.x, point.y).matrixTransform(matrix);
                        const card = cards.find(item => item.id !== source && item.id !== target
                            && screen.x > item.rect.left + 2 && screen.x < item.rect.right - 2
                            && screen.y > item.rect.top + 2 && screen.y < item.rect.bottom - 2);
                        if (card) {
                            collisions.push({edge: path.dataset.edgeId, source, target, card: card.id});
                            break;
                        }
                    }
                }
                return collisions;
            }""")
            assert not drawer_open_wire_collisions, f"Layer cables cross cards with Library open: {drawer_open_wire_collisions}"
            page.locator('#meta-fit').click()
            page.wait_for_function("""() => [...document.querySelectorAll('.meta-layer:not(.focus-hidden)')].every(card => {
                const work = document.querySelector('#meta-work').getBoundingClientRect();
                const rect = card.getBoundingClientRect();
                return rect.left >= work.left - 1 && rect.right <= work.right + 1
                    && rect.top >= work.top + 59 && rect.bottom <= work.bottom - 55;
            })""")
            drawer_wire_collisions = page.evaluate("""() => {
                const cards = [...document.querySelectorAll('.meta-layer:not(.focus-hidden)')].map(card => ({
                    id: card.dataset.element,
                    rect: card.getBoundingClientRect().toJSON(),
                }));
                const collisions = [];
                for (const path of document.querySelectorAll('#meta-edges .meta-wire')) {
                    const source = path.dataset.source.slice(0, path.dataset.source.lastIndexOf('.'));
                    const target = path.dataset.target.slice(0, path.dataset.target.lastIndexOf('.'));
                    const length = path.getTotalLength(), matrix = path.getScreenCTM();
                    for (let index = 1; index < 256; index++) {
                        const point = path.getPointAtLength(length * index / 256);
                        const screen = new DOMPoint(point.x, point.y).matrixTransform(matrix);
                        const card = cards.find(item => item.id !== source && item.id !== target
                            && screen.x > item.rect.left + 2 && screen.x < item.rect.right - 2
                            && screen.y > item.rect.top + 2 && screen.y < item.rect.bottom - 2);
                        if (card) {
                            collisions.push({edge: path.dataset.edgeId, source, target, card: card.id});
                            break;
                        }
                    }
                }
                return collisions;
            }""")
            assert not drawer_wire_collisions, f"Layer cables cross cards with Library open: {drawer_wire_collisions}"
            screenshot_dir = os.environ.get('GRAPHIMO_META_SCREENSHOTS')
            if screenshot_dir:
                Path(screenshot_dir).mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(Path(screenshot_dir) / 'attention-library-fit.png'))
            expect(page.get_by_role('tab', name='Layers · 25')).to_have_attribute('aria-selected', 'true')
            page.get_by_role('tab', name='Parameters · 9').click()
            expect(page.get_by_role('tabpanel', name='Parameters · 9')).to_be_visible()
            expect(page.get_by_text('Shared configuration used by linked layers and repeated groups.')).to_be_visible()
            expect(page.locator('#meta-panel-parameters').get_by_text('d_model')).to_be_visible()
            expect(page.get_by_role('tab', name='Parameters · 9')).to_have_attribute('aria-selected', 'true')
            d_model = page.locator('#meta-panel-parameters label').filter(has_text='d_model').locator('input')
            box = d_model.bounding_box()
            page.mouse.click(box['x'] + box['width'] - 10, box['y'] + box['height'] * .28)
            d_model.press('Tab')
            expect(d_model).to_have_value('33')
            expect(page.locator('#meta-materialized')).to_contain_text('Draft')
            expect(page.locator('.meta-layer .layer-shape').filter(has_text='33').first).to_be_visible()
            page.locator('#meta-undo').click()
            expect(page.locator('#meta-panel-parameters label').filter(has_text='d_model').locator('input')).to_have_value('32')
            expect(page.locator('#meta-materialized')).to_have_text('Python synchronized')
            expect(page.locator('.meta-layer .layer-shape').filter(has_text='32').first).to_be_visible()
            page.get_by_role('tab', name='Layers · 25').click()
            expect(page.get_by_role('tabpanel', name='Layers · 25')).to_be_visible()
            page.locator('#meta-library').click()
            page.wait_for_function("() => document.querySelector('#meta-left').classList.contains('hidden') && new Set([...document.querySelectorAll('.meta-layer')].map(card => card.style.left)).size === 5")
            expect(page.locator('#meta-group-shortcut')).to_be_hidden()
            pan_point = page.evaluate("""() => {
                const work = document.querySelector('#meta-work').getBoundingClientRect();
                for (let y = work.top + 16; y < work.bottom - 16; y += 24)
                    for (let x = work.left + 16; x < work.right - 16; x += 24) {
                        const target = document.elementFromPoint(x, y);
                        if (target === document.querySelector('#meta-work')
                            || target === document.querySelector('#meta-world'))
                            return {x, y};
                    }
                return null;
            }""")
            assert pan_point, 'The meta canvas has no unobstructed background point for panning'
            transform_before_pan = page.locator('#meta-world').evaluate('(world) => world.style.transform')
            page.mouse.move(pan_point['x'], pan_point['y'])
            page.mouse.down()
            page.mouse.move(pan_point['x'] + 32, pan_point['y'] + 18, steps=3)
            page.mouse.up()
            page.wait_for_function(
                "(before) => document.querySelector('#meta-world').style.transform !== before",
                arg=transform_before_pan,
            )
            assert not errors, errors
            browser.close()
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def test_nested_meta_runtime_actions_keep_the_root_group_owner(tmp_path):
    """Nested MetaBlocks inspect their inner instance but run their root Group."""
    from graphimo_web.scopes import ScopeManager

    notebook = tmp_path / 'nested-meta-owner.py'
    shutil.copy(ROOT / 'examples' / 'demo.py', notebook)
    project = Project(notebook)
    try:
        group = ScopeManager(project).create('NestedRuntimeOwner')
        model = ExtensionManager(project).create(
            'pytorch.model',
            'NestedRuntimeAttention',
            {'template': 'self_attention'},
            parent=group['scope'],
        )
        project.edit('binding', {
            'id': group['instance'],
            'input': 'value',
            'expression': '1',
        })
    finally:
        project.close()

    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, '-m', 'graphimo_web', str(notebook), '--port', str(port), '--no-browser'],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f'http://127.0.0.1:{port}'
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(url, timeout=.5).close()
                break
            except OSError:
                time.sleep(.1)
        else:
            pytest.fail('Graphimo Web server did not start')

        with sync_playwright() as playwright:
            binary = os.environ.get('CHROMIUM_PATH') or shutil.which('chromium')
            browser = playwright.chromium.launch(
                executable_path=binary,
                headless=True,
                args=['--no-sandbox'] if binary else [],
            )
            page = browser.new_page(viewport={'width': 1440, 'height': 900})
            try:
                page.goto(url)
            except PlaywrightError as exc:
                if 'ERR_BLOCKED_BY_ADMINISTRATOR' in str(exc):
                    pytest.skip('Browser environment policy blocks localhost navigation; run on desktop.')
                raise

            outer_run_requests = []
            inspections = []
            page.route('**/api/run', lambda route: (
                outer_run_requests.append(json.loads(route.request.post_data)),
                route.fulfill(json={'ok': True}),
            ))

            def inspect_route(route):
                inspections.append(json.loads(route.request.post_data))
                route.fulfill(json={'engine': 'fake response for UI routing test', 'layers': []})

            page.route('**/api/meta/inspect', inspect_route)
            group_node = page.locator(f'#node-{group["instance"]}')
            expect(group_node).to_be_visible()
            group_node.locator('.node-header').dblclick()
            meta_node = page.locator(f'#node-{model["instance"]}')
            expect(meta_node).to_be_visible()
            meta_node.hover()
            meta_node.locator('.node-open').click()

            prompts = []

            def accept_prompts(dialog):
                if dialog.type == 'prompt':
                    prompts.append(dialog.default_value)
                    dialog.accept(dialog.default_value)
                else:
                    dialog.dismiss()

            page.on('dialog', accept_prompts)
            expect(page.locator('#meta-right')).to_be_hidden()
            expect(page.locator('#meta-inspect-live')).to_be_visible()
            page.locator('#meta-inspect-live').click()
            expect(page.locator('#meta-code-title')).to_have_text('Live model inspection')
            assert inspections[0]['id'] == model['id'], inspections
            assert inspections[0]['instance'] == {
                'kind': 'nested',
                'owner': group['instance'],
                'groups': [],
                'scope': group['scope'],
                'instance': model['instance'],
            }, inspections
            page.locator('#meta-code-close').click()
            page.locator('#meta-inspector').click()
            page.get_by_role('button', name='Run outer model block').click()
            assert outer_run_requests == [{'id': group['instance'], 'force': True}], outer_run_requests
            page.evaluate("""async id => {
                const { openMeta } = await import('/assets/meta.js');
                await openMeta(id, null, () => {}, () => {});
            }""", model['id'])
            expect(page.locator('#meta-inspect-live')).to_be_hidden()
            browser.close()
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
