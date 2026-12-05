"""The code panel should expose the Python source behind imported groups."""
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

from graphimo_web.groups import local_imports, new_group_source, public_output_names
from graphimo_web.source import GraphError


ROOT = Path(__file__).parents[1]


def test_imported_group_uses_public_value_output_name(tmp_path):
    assert public_output_names(1, 'VisionResearch') == ['vision_bundle']
    assert public_output_names(2, 'DigitPreparation') == ['digit_preparation_1', 'digit_preparation_2']
    (tmp_path / 'blocks.py').write_text('''# graphimo:node
def identity(value):
    return value

# graphimo:group
def preprocessing(value):
    # graphimo:run
    # graphimo:instance 1a2b3c4d
    g_identity = identity(value=value)
    pass
    # graphimo:end
    return g_identity
''')
    definitions = local_imports('''# graphimo:node
from blocks import preprocessing
''', tmp_path)
    assert definitions['preprocessing'].kind == 'group'
    assert [port.name for port in definitions['preprocessing'].outputs] == ['preprocessing']


def test_imported_group_uses_persisted_output_names_even_when_aliased(tmp_path):
    (tmp_path / 'blocks.py').write_text('''# graphimo:node
def identity(value):
    return value

# graphimo:group
def preprocessing(value):
    # graphimo:run
    # graphimo:instance 1a2b3c4d
    g_identity = identity(value=value)
    pass
    # graphimo:end
    return g_identity

# graphimo:outputs preprocessing ["features"]
''')
    definitions = local_imports('''# graphimo:node
from blocks import preprocessing as prepare
''', tmp_path)
    assert [port.name for port in definitions['prepare'].outputs] == ['features']


def test_imported_group_rejects_malformed_persisted_output_names():
    with pytest.raises(GraphError, match='Invalid output-name declaration'):
        public_output_names(
            2,
            'prepare',
            '# graphimo:outputs prepare ["only_one"]',
        )


def test_imported_group_open_code_displays_source(tmp_path):
    original_module = tmp_path / 'blocks.py'
    original_module.write_text(
        new_group_source('preprocessing')
        + '\n# graphimo:outputs preprocessing ["embedding"]\n'
    )
    original_source = original_module.read_text()
    project = tmp_path / 'demo.py'
    project.write_text('''# graphimo:node
from blocks import preprocessing

if __name__ == '__main__':
    # graphimo:run
    # graphimo:instance 1a2b3c4d
    g_preprocessing_1a2b3c4d = preprocessing(value=42)
    pass
    # graphimo:end
''')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    proc = subprocess.Popen(
        [sys.executable, '-m', 'graphimo_web', str(project), '--port', str(port), '--no-browser'],
        cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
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
            raise AssertionError('Graphimo Web server did not start')
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=['--no-sandbox'])
            page = browser.new_page(viewport={'width': 1280, 'height': 800})
            module_source_requests = []
            page.on(
                'request',
                lambda request: module_source_requests.append(request.url)
                if request.url.endswith('/api/source/module') else None,
            )
            page.goto(url)
            node = page.locator('#node-1a2b3c4d')
            expect(node).to_have_count(1)
            node.hover()
            page.get_by_role('button', name='Open code for preprocessing', exact=True).click()
            source = page.locator('.imported-code-source:not(.imported-module-source)')
            expect(source).to_be_visible()
            expect(source).to_contain_text('def preprocessing(value):')
            expect(source).to_contain_text('# graphimo:run')
            full_source = page.locator('.imported-module-source')
            expect(full_source).not_to_be_visible()
            page.locator('.imported-module-summary').click()
            expect(full_source).to_contain_text('# graphimo:outputs preprocessing ["embedding"]')
            expect(full_source).to_contain_text('def identity(value):')
            page.locator('.imported-module-summary').click()
            page.locator('.imported-module-summary').click()
            expect(full_source).to_contain_text('# graphimo:outputs preprocessing ["embedding"]')
            assert len(module_source_requests) == 1
            page.get_by_role('button', name='Create editable copy', exact=True).click()
            expect(page.locator('#inspector-content')).to_contain_text('Project-local Group copy')
            inspector = page.locator('#inspector-content')
            expect(inspector.get_by_role('button', name='Open group', exact=True)).to_be_visible()
            assert original_module.read_text() == original_source
            copied_modules = list(tmp_path.glob('blocks_graphimo_copy_*.py'))
            assert len(copied_modules) == 1
            copied_source = copied_modules[0].read_text()
            assert '# graphimo:editable-copy' in copied_source
            assert '# graphimo:outputs preprocessing ["embedding"]' in copied_source
            assert 'def preprocessing(value):' in copied_source
            inspector.get_by_role('button', name='Open group', exact=True).click()
            expect(page.locator('#scope-back')).to_be_visible()
            expect(page.locator('#nodes')).to_contain_text('identity')
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
