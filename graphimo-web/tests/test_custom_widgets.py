"""RC2: real kernel protocol, binary state/custom messages, sandbox and browser test."""
import base64, json, time
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from graphimo_web.project import Project
from graphimo_web.server import create_app
from graphimo_web.outputs import Widgets
from graphimo_web.source import GraphError
from graphimo_web.new import TEMPLATE

MODULE = """export default {render({model,el}) {const b=document.createElement('button'); const update=()=>b.textContent='Count '+model.get('count'); update(); model.on('change:count',update); b.onclick=()=>{model.set('count',model.get('count')+1);model.save_changes();};el.append(b);}};"""
SOURCE = '''# graphimo:node
def custom():
    from comm import create_comm
    from IPython.display import display, Javascript
    c = create_comm(target_name="jupyter.widget", data={"state":{"_model_name":"AnyModel","_esm":MODULE,"_css":"button {color: red}","count":0},"buffer_paths":[["binary"]]}, buffers=[b"abc"])
    def receive(msg):
        data=msg["content"]["data"]
        if data["method"]=="update":
            c.send(data={"method":"update","state":{"count":data["state"]["count"]+10},"buffer_paths":[["binary"]]},buffers=[bytes(msg["buffers"][0]) if msg["buffers"] else b"new"])
        else:
            c.send(data={"method":"custom","content":{"echo":data["content"]}},buffers=[bytes(msg["buffers"][0])])
    c.on_msg(receive)
    display({"application/vnd.jupyter.widget-view+json":{"model_id":c.comm_id,"version_major":2,"version_minor":0}},raw=True)
    display(Javascript("element.textContent = 'Raw JS works';"))
    return 3

'''.replace('MODULE', repr(MODULE)) + TEMPLATE

@pytest.fixture
def project(tmp_path):
    path=tmp_path/'demo.py'
    path.write_text(SOURCE)
    p=Project(path)
    i=p.edit('add', {'function': 'custom'})['id']
    yield p, i
    p.close()

def test_anywidget_protocol_roundtrip(project):
    p, i=project
    p.run(i)
    p.worker.join(45)
    assert p.state[i]['status'] == 'valid', p.state
    cid=next(k for k, v in p.widgets.models.items() if v.get('_esm'))
    s=p.widgets.models[cid]
    assert s['binary'] == {'_graphimo_binary': 'YWJj'}
    assert any('application/javascript' in o for o in p.state[i]['outputs'])
    with TestClient(create_app(p, token='test')) as c:
        h={'X-Graphimo-Token': 'test'}
        r=c.post('/api/widget', headers=h, json={'id': cid, 'state': {'count': 2}, 'buffer_paths': [['binary']], 'buffers': ['eHl6']})
        assert r.status_code == 200, r.text
        s=p.widgets.models[cid]
        assert s['count'] == 12
        assert s['binary'] == {'_graphimo_binary': 'eHl6'}
        r=c.post('/api/widget', headers=h, json={'id': cid, 'custom': {'hello': 1}, 'buffers': ['AQID']})
        assert r.status_code == 200, r.text
        event=p.widgets.models[cid]['_graphimo_events'][-1]
        assert event['content'] == {'echo': {'hello': 1}}
        assert event['buffers'] == ['AQID']
        assert c.post('/api/widget', headers=h, json={'id': cid, 'state': {'_esm': 'bad'}}).status_code == 400
        assert c.post('/api/widget', headers=h, json={'id': cid, 'state': {'unknown': 1}}).status_code == 400
        assert c.post('/api/widget', json={'id': cid, 'state': {'count': 1}}).status_code == 401
        p.run(i)
        p.worker.join(45)
        assert p.state[i]['status'] == 'valid'
        assert c.post('/api/widget', headers=h, json={'id': cid, 'state': {'count': 1}}).status_code == 400

def test_frame_csp(project):
    p, _=project
    with TestClient(create_app(p, token='test')) as c:
        main=c.get('/').headers['content-security-policy']
        assert "frame-src 'self'" in main
        assert "script-src 'self'" in main
        local=c.get('/widget-frame/local')
        policy=local.headers['content-security-policy']
        assert "sandbox allow-scripts" in policy and 'allow-same-origin' not in policy
        assert "connect-src 'none'" in policy
        assert 'https:' not in policy
        assert "script-src 'nonce-" in policy and 'nonce=' in local.text and 'widget-root' in local.text
        online=c.get('/widget-frame/network').headers['content-security-policy']
        assert 'connect-src https:' in online
        assert 'allow-same-origin' not in online
        assert c.get('/widget-frame/no').status_code == 404

def test_widget_binary_and_event_journal():
    w=Widgets()
    w.event('comm_open', {'comm_id': 'x', 'target_name': 'jupyter.widget', 'data': {'state': {'a': [None]}, 'buffer_paths': [['a', 0]]}}, 'owner', [b'hi'])
    assert w.models['x']['a'][0]['_graphimo_binary'] == 'aGk='
    for i in range(40):
        w.event('comm_msg', {'comm_id': 'x', 'data': {'method': 'custom', 'content': i}})
    assert len(w.models['x']['_graphimo_events']) == 32
    assert w.models['x']['_graphimo_events'][-1]['content'] == 39
    w.discard_owner('owner')
    assert not w.models

def test_actual_anywidget_optional(tmp_path):
    pytest.importorskip('anywidget')
    pytest.importorskip('ipywidgets')
    source='''# graphimo:node
def custom():
    import anywidget, traitlets
    from IPython.display import display
    class Counter(anywidget.AnyWidget):
        _esm = MODULE
        count = traitlets.Int(0).tag(sync=True)
    counter=Counter();display(counter)
    return 1

'''.replace('MODULE', repr(MODULE))+TEMPLATE
    f=tmp_path/'actual.py'
    f.write_text(source)
    p=Project(f)
    try:
        i=p.edit('add', {'function': 'custom'})['id']
        p.run(i)
        p.worker.join(45)
        assert p.state[i]['status'] == 'valid', p.state
        cid=next(k for k, v in p.widgets.models.items() if v.get('_esm'))
        p.widget_action(cid, {'count': 5})
        assert p.widgets.models[cid]['count'] == 5
    finally:
        p.close()

def test_custom_browser(tmp_path):
    """The actual browser must execute the module and receive Python's correction."""
    import os, shutil, socket, subprocess, sys, urllib.request
    from playwright.sync_api import sync_playwright, expect, Error as PlaywrightError
    path=tmp_path/'browser.py'
    path.write_text(SOURCE)
    p=Project(path)
    i=p.edit('add', {'function': 'custom'})['id']
    p.close()
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port=sock.getsockname()[1]
    proc=subprocess.Popen([sys.executable, '-m', 'graphimo_web', str(path), '--port', str(port), '--no-browser'], cwd=Path(__file__).parents[1], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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
            browser_errors=[]
            page.on('pageerror', lambda error: browser_errors.append(str(error)))
            page.on('console', lambda message: browser_errors.append(f'{message.type}: {message.text}') if message.type in ('error', 'debug') else None)
            page.on('requestfailed', lambda request: browser_errors.append(f'request failed: {request.url} · {request.failure}'))
            try:
                page.goto(url)
            except PlaywrightError as exc:
                if 'ERR_BLOCKED_BY_ADMINISTRATOR' in str(exc):
                    pytest.skip('Browser environment policy blocks localhost navigation; run on desktop.')
                raise
            node=page.locator('#node-'+i)
            expect(node).to_be_visible()
            node.hover()
            node.locator('.node-run').click()
            expect(node).to_have_attribute('data-status', 'valid', timeout=45000)
            node.get_by_role('button', name='Enable JS (offline)', exact=True).first.click()
            frame=node.frame_locator('iframe[title="Custom AnyWidget"]')
            button=frame.get_by_role('button', name='Count 0')
            try:
                expect(button).to_be_visible(timeout=10000)
            except AssertionError as exc:
                body=frame.locator('body').inner_text(timeout=3000)
                frame_info=[{'url': item.url, 'state': item.evaluate('document.readyState'), 'html': item.locator('html').inner_html()[:600]} for item in page.frames]
                raise AssertionError(f'{exc}\nwidget frame body={body!r}\nframes={frame_info!r}\nbrowser errors={browser_errors!r}') from exc
            button.click()
            expect(frame.get_by_role('button', name='Count 11')).to_be_visible(timeout=30000)
            frame.get_by_role('button', name='Count 11').click()
            expect(frame.get_by_role('button', name='Count 22')).to_be_visible(timeout=30000)
            node.get_by_role('button', name='Enable JS (offline)', exact=True).first.click()
            expect(node.frame_locator('iframe[title="JavaScript output"]').get_by_text('Raw JS works')).to_be_visible(timeout=10000)
            assert page.locator('iframe[sandbox="allow-scripts"]').count() >= 2
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
