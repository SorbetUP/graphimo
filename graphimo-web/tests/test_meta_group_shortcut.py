"""Computer-driven browser regression for discovering nested PyTorch layers."""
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
            page = browser.new_page(viewport={'width': 1440, 'height': 900})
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

            shortcut = page.get_by_role('button', name='Open layer graph · attention')
            expect(shortcut).to_be_visible()
            expect(shortcut).to_contain_text('View attention layers')
            shortcut.click()
            expect(page.locator('#meta-title')).to_contain_text('group:self_attention')
            expect(page.locator('.meta-layer')).to_have_count(17)
            expect(page.locator('#meta-materialized')).to_have_text('Python synchronized')
            page.locator('#meta-fit').click()
            page.wait_for_function("() => new Set([...document.querySelectorAll('.meta-layer')].map(card => card.style.left)).size === 5")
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
            panel_layout = page.evaluate("""() => {
                const work = document.querySelector('#meta-work').getBoundingClientRect();
                const cards = [...document.querySelectorAll('.meta-layer')].map(card => card.getBoundingClientRect());
                return {zoom: Number(document.querySelector('#meta-zoom-level').textContent.replace('%','')),
                    cardsFit: cards.every(card => card.left >= work.left - 1 && card.right <= work.right + 1
                        && card.top >= work.top + 59 && card.bottom <= work.bottom - 55)};
            }""")
            assert panel_layout['zoom'] >= 50, panel_layout
            assert panel_layout['cardsFit'], panel_layout
            page.locator('#meta-library').click()
            page.wait_for_function("() => document.querySelector('#meta-left').classList.contains('hidden') && new Set([...document.querySelectorAll('.meta-layer')].map(card => card.style.left)).size === 5")
            expect(page.locator('#meta-group-shortcut')).to_be_hidden()
            assert not errors, errors
            browser.close()
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
