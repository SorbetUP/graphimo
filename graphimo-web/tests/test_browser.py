"""Real browser + HTTP + real IPykernel smoke test (not a mocked API)."""
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
import pytest
from playwright.sync_api import sync_playwright, expect, Error as PlaywrightError

ROOT=Path(__file__).parents[1]

def test_browser_workflow(tmp_path):
    p=tmp_path/'demo.py'
    shutil.copy(ROOT/'examples'/'demo.py', p)
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port=s.getsockname()[1]
    proc=subprocess.Popen([sys.executable, '-m', 'graphimo_web', str(p), '--port', str(port), '--no-browser'], cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url=f'http://127.0.0.1:{port}'
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(url, timeout=.5).close()
                break
            except OSError:
                time.sleep(.1)
        else:
            pytest.fail('Server did not start')
        with sync_playwright() as pw:
            binary=os.environ.get('CHROMIUM_PATH') or shutil.which('chromium')
            browser=pw.chromium.launch(executable_path=binary, headless=True, args=['--no-sandbox'] if binary else [])
            page=browser.new_page(viewport={'width': 1440, 'height': 900})
            errors=[]
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.on('console', lambda message: errors.append(f'console {message.type}: {message.text}') if message.type == 'error' else None)
            try:
                page.goto(url)
            except PlaywrightError as exc:
                if 'ERR_BLOCKED_BY_ADMINISTRATOR' in str(exc):
                    pytest.skip('Browser environment policy blocks localhost navigation; run on desktop.')
                raise
            expect(page.locator('.node')).to_have_count(4)
            page.wait_for_function("""() => {
                const path = document.querySelector('#edges path');
                return path && Number.isFinite(Number.parseFloat(getComputedStyle(path).strokeWidth));
            }""")
            wire_width = page.locator('#edges path').first.evaluate('(el) => getComputedStyle(el).strokeWidth')
            assert float(wire_width.removesuffix('px')) >= 2.3, wire_width
            page.locator('#more-btn').click()
            page.locator('#run-all').click()
            expect(page.locator('.node[data-status="valid"]')).to_have_count(4, timeout=45000)
            expect(page.locator('#node-4a2b3c4d img').first).to_be_visible(timeout=5000)
            table_sizes = page.evaluate("""async () => {
                const { renderTable } = await import('/assets/renderers.js');
                const table = { columns: ['value'], rows: Array.from({length: 80}, (_, i) => [i]), total_rows: 80 };
                const compact = { columns: ['model', 'score'], rows: [['MLP', .91], ['MAE', .16], ['Llama', .28], ['GAN', 1.58]], total_rows: 4 };
                return [...[renderTable(table, false), renderTable(table, true)], renderTable(compact, false)].map(view => ({
                    rows: view.querySelectorAll('tbody tr').length,
                    pager: view.querySelector('.table-count').textContent,
                }));
            }""")
            assert table_sizes[0]['rows'] == 2, table_sizes
            assert table_sizes[0]['pager'] == '80 / 80 rows · 1/40', table_sizes
            assert table_sizes[1]['rows'] == 30, table_sizes
            assert table_sizes[2]['rows'] == 4, table_sizes
            assert table_sizes[2]['pager'] == '4 / 4 rows · 1/1', table_sizes
            page.locator('#add-tool').click()
            page.locator('[data-category="artifacts"]').click()
            expect(page.locator('#components')).to_contain_text('python-checkpoint')
            expect(page.locator('#components')).to_contain_text('run-output')
            page.locator('#add-tool').click()
            expect(page.locator('#library')).to_be_hidden()
            page.locator('#node-2a2b3c4d').hover()
            zoom_before_code = page.locator('#zoom-label').inner_text()
            page.get_by_role('button', name='Open code for normalize', exact=True).click()
            expect(page.locator('#inspector')).to_be_visible()
            target_bounds = page.evaluate("""() => {
                const panel = document.querySelector('#inspector').getBoundingClientRect();
                const canvas = document.querySelector('#canvas').getBoundingClientRect();
                const r = document.querySelector('#node-2a2b3c4d').getBoundingClientRect();
                return {left:r.left, right:r.right, top:r.top, bottom:r.bottom,
                    canvasLeft:canvas.left, canvasTop:canvas.top, canvasBottom:canvas.bottom,
                    panelLeft:panel.left};
            }""")
            assert target_bounds['left'] >= target_bounds['canvasLeft']
            assert target_bounds['right'] <= target_bounds['panelLeft'] - 8, target_bounds
            assert target_bounds['top'] >= target_bounds['canvasTop']
            assert target_bounds['bottom'] <= target_bounds['canvasBottom'], target_bounds
            assert int(page.locator('#zoom-label').inner_text().removesuffix('%')) < int(zoom_before_code.removesuffix('%'))
            code=page.get_by_role('textbox', name='Python code for normalize')
            assert code.input_value().startswith('# graphimo:node')
            field=page.get_by_role('textbox', name='Inline scale')
            field.fill('2.0')
            field.press('Enter')
            expect(page.locator('#node-2a2b3c4d')).to_have_attribute('data-status', 'stale', timeout=8000)
            expect(page.locator('#node-1a2b3c4d')).to_have_attribute('data-status', 'valid')
            page.locator('#more-btn').click()
            page.locator('#run-all').click()
            expect(page.locator('.node[data-status="valid"]')).to_have_count(4, timeout=45000)
            page.locator('#code-run').click()
            expect(page.locator('#node-2a2b3c4d')).to_have_attribute('data-status', 'valid', timeout=45000)
            page.locator('#close-inspector').click()
            assert page.locator('#zoom-label').inner_text() == zoom_before_code
            page.locator('#add-tool').click()
            expect(page.locator('#library')).to_be_visible()
            page.locator('[data-category="nodes"]').click()
            page.locator('#components').get_by_role('button', name='Add normalize', exact=True).click()
            expect(page.locator('.node')).to_have_count(5)
            new=page.locator('.node').filter(has_text='normalize').last
            expect(new).to_have_attribute('data-status', 'blocked')
            ident=new.get_attribute('id').removeprefix('node-')
            page.locator('#more-btn').click()
            page.locator('#fit-menu').click()
            page.locator('#out-1a2b3c4d-0').click()
            page.locator(f'#in-{ident}-data').click()
            expect(page.locator(f'#node-{ident}')).not_to_have_attribute('data-status', 'blocked', timeout=8000)
            page.locator('#more-btn').click()
            page.locator('#source-btn').click()
            assert 'graphimo:node' in page.locator('#source-editor').input_value()
            page.locator('#close-source').click()
            page.locator('#more-btn').click()
            page.locator('#fit-menu').click()
            if os.environ.get('GRAPHIMO_SCREENSHOT'):
                page.screenshot(path=os.environ['GRAPHIMO_SCREENSHOT'])
            page.locator('#more-btn').click()
            page.locator('#grid-toggle').click()
            expect(page.locator('#canvas')).to_have_class('no-grid')
            page.locator('#pan-tool').click()
            expect(page.locator('#pan-tool')).to_have_attribute('aria-pressed', 'true')
            assert not errors, errors
            assert 'scale=2.0' in p.read_text()
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
