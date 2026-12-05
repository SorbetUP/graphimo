"""Integration tests for the new features; real IPykernel, no marimo."""
import json, shutil, sys, subprocess, time
from pathlib import Path
import pytest
from graphimo_web.project import Project
from graphimo_web.scopes import ScopeManager
from graphimo_web.extensions import ExtensionManager
from graphimo_web.outputs import OutputBuffer, Widgets
from graphimo_web.source import ProjectSource, GraphError
from graphimo_web.new import TEMPLATE
from graphimo_web.presets import catalog as preset_catalog, install as install_preset
from graphimo_web.server import create_app
from fastapi.testclient import TestClient

@pytest.fixture
def project(tmp_path):
    path=tmp_path/'experiment.py'
    path.write_text(TEMPLATE)
    p=Project(path)
    yield p
    p.close()

def run(p, target=None):
    p.run(target)
    p.worker.join(90)
    assert not p.worker.is_alive()
    assert not p.notice, p.notice
    assert all(v['status'] != 'error' for v in p.state.values()), p.state

def test_group_execution_and_edit(project):
    p=project
    sm=ScopeManager(p)
    result=sm.create('preprocess')
    ident=result['instance']
    scope=result['scope']
    p.edit('binding', {'id': ident, 'input': 'value', 'expression': '8'})
    run(p, ident)
    assert p.state[ident]['ports'][0]['text'] == '8'
    view=sm.view(scope, ident)
    group_inputs=next(x for x in view['instances'] if x['id'] == 'group_inputs')
    assert group_inputs['runtime']['status'] == 'valid'
    assert group_inputs['runtime']['ports'][0]['text'] == '8'
    inner=next(x for x in view['instances'] if x['function'] == 'identity')
    assert inner['runtime']['status'] == 'valid'
    assert inner['runtime']['ports'][0]['text'] == '8'
    sm.edit(scope, 'binding', {'id': inner['id'], 'input': 'value', 'expression': '12'})
    run(p, ident)
    assert p.state[ident]['ports'][0]['text'] == '12'
    # The group stays an importable Python function without Graphimo.
    out=subprocess.run([sys.executable, '-c', 'from '+scope[: -3].replace('/', '.')+' import preprocess; print(preprocess(1))'], cwd=p.root, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == '12'

def test_group_boundary_preview_includes_python_default(project):
    p=project
    sm=ScopeManager(p)
    result=sm.create('defaulted')
    path=p.root/result['scope']
    source=path.read_text().replace('def defaulted(value):', 'def defaulted(value: int = 42):')
    path.write_text(source)
    p.reload()
    run(p, result['instance'])
    view=sm.view(result['scope'], result['instance'])
    boundary=next(x for x in view['instances'] if x['id'] == 'group_inputs')
    assert boundary['runtime']['status'] == 'valid'
    assert boundary['runtime']['ports'][0]['text'] == '42'

def test_group_nested(project):
    p=project
    sm=ScopeManager(p)
    outer=sm.create('outer')
    inner=sm.create('inner', outer['scope'])
    iv=sm.view(outer['scope'])
    n=next(x for x in iv['instances'] if x['id'] == inner['instance'])
    sm.edit(outer['scope'], 'binding', {'id': n['id'], 'input': 'value', 'expression': 'value'})
    sm.edit(outer['scope'], 'return', {'expression': n['variable']})
    p.edit('binding', {'id': outer['instance'], 'input': 'value', 'expression': '33'})
    run(p, outer['instance'])
    assert p.state[outer['instance']]['ports'][0]['text'] == '33'
    nested=sm.view(inner['scope'], outer['instance']+'/'+inner['instance'])
    group_inputs=next(x for x in nested['instances'] if x['id'] == 'group_inputs')
    assert group_inputs['runtime']['status'] == 'valid'
    assert group_inputs['runtime']['ports'][0]['text'] == '33'
    assert nested['instances'][0]['runtime']['ports'][0]['text'] == '33'

def test_meta_generate_run_edit_and_inspect(project):
    pytest.importorskip('torch')
    p=project
    m=ExtensionManager(p)
    r=m.create('pytorch.model', 'Demo', {})
    i=r['instance']
    mid=r['id']
    v=m.view(mid)
    assert v['materialized'] and len(v['elements']) == 4
    run(p, i)
    result=m.inspect(mid, i, {'shape': [2, 4]})
    assert result['parameters'] > 0 and result['output']['output']['shape'] == [2, 1]
    assert len(result['layers']) >= 3
    v=m.edit(mid, 'apply', {'revision': v['revision'], 'intent': {'type': 'set_model_parameter', 'name': 'hidden_size', 'value': 16}})
    assert not v['materialized']
    v=m.edit(mid, 'undo', {'revision': v['revision']})
    assert v['materialized']
    v=m.edit(mid, 'redo', {'revision': v['revision']})
    assert not v['materialized']
    v=m.edit(mid, 'materialize', {'revision': v['revision']})
    assert v['materialized']
    run(p, i)
    assert m.inspect(mid, i, {'shape': [2, 4]})['parameters'] > result['parameters']
    assert 'graphimo_web' not in m.module_path(m.load(mid)).read_text()

def test_attention_metablock_inspects_its_declared_three_dimensional_input(project):
    pytest.importorskip('torch')
    m=ExtensionManager(project)
    created=m.create('pytorch.model', 'Attention', {'template':'self_attention'})
    view=m.view(created['id'])
    assert view['outer']['inputs'][0]['shape'] == ('batch', 'seq_len', 'd_model')
    run(project, created['instance'])
    result=m.inspect(created['id'], created['instance'], {'shape':[2, 8, 32], 'dtype':'float32'})
    assert result['input']['shape'] == [2, 8, 32]
    assert result['output']['output']['shape'] == [2, 8, 32]
    assert result['layers'], result

def test_notebook_outputs_and_restore(project):
    p=project
    s='''# graphimo:node\ndef rich():\n    from IPython.display import display, Markdown, HTML, Latex\n    display(Markdown("**bold**"))\n    display(HTML("<b>html</b>"))\n    display(Latex(r"$x^2$"))\n    h=display("before",display_id=True)\n    h.update("after")\n    print("log")\n    return 7\n\n'''+TEMPLATE
    # TEMPLATE starts with module docstring, not a future import.
    p.edit('source', {'source': s});i=p.edit('add', {'function': 'rich'})['id'];run(p, i);outputs=p.state[i]['outputs'];assert any('text/markdown' in o for o in outputs);assert any('text/html' in o for o in outputs);assert any('text/latex' in o for o in outputs);assert any('after' in o.get('text/plain', '') for o in outputs);assert not any('before' in o.get('text/plain', '') for o in outputs);v=p.state[i]['version'];p.reset();p.restore(i, v);assert p.state[i]['outputs'] == outputs

def test_plain_return_stays_a_port_without_rich_preview(project):
    p=project
    source = (
        '# graphimo:node\n'
        'def plain_value():\n'
        '    return 7\n\n'
        + TEMPLATE
    )
    p.edit('source', {'source': source})
    ident=p.edit('add', {'function': 'plain_value'})['id']
    run(p, ident)
    assert p.state[ident]['status'] == 'valid'
    assert p.state[ident]['outputs'] == []
    assert p.state[ident]['ports'][0]['text'] == '7'


def test_matplotlib_display_is_not_duplicated_by_backend_finalization(project):
    p=project
    source = (
        '# graphimo:node\n'
        'def one_figure():\n'
        '    import matplotlib.pyplot as plt\n'
        '    from IPython.display import display\n'
        '    fig, ax = plt.subplots()\n'
        '    ax.plot([1, 2], [1, 2])\n'
        '    display(fig)\n'
        '    plt.close(fig)\n'
        '    return fig\n\n'
        + TEMPLATE
    )
    p.edit('source', {'source': source})
    ident=p.edit('add', {'function': 'one_figure'})['id']
    run(p, ident)
    outputs=p.state[ident]['outputs']
    assert len(outputs) == 1
    assert 'image/png' in outputs[0]
    assert p.state[ident]['ports'][0]['type'].endswith('Figure')


def test_rich_return_publishes_only_mime_formats_not_already_displayed(project):
    p=project
    source = '''# graphimo:node
def rich_return():
    class Explicit:
        def _repr_mimebundle_(self, include=None, exclude=None):
            return {"text/html": "<p>shared</p>"}

    class Rich:
        def _repr_mimebundle_(self, include=None, exclude=None):
            return {"text/html": "<p>shared</p>", "text/markdown": "**return-only**"}

    from IPython.display import display
    display(Explicit())
    return Rich()

'''+TEMPLATE
    p.edit('source', {'source': source})
    ident=p.edit('add', {'function': 'rich_return'})['id']
    run(p, ident)
    outputs=p.state[ident]['outputs']
    html=[o for o in outputs if 'text/html' in o]
    custom=[o for o in outputs if 'text/markdown' in o]
    assert len(html) == 1
    assert len(custom) == 1, outputs
    assert custom[0]['text/markdown'] == '**return-only**'
    assert p.state[ident]['ports'][0]['type'] == 'Rich'


def test_real_comm_roundtrip(project):
    p=project
    s='''# graphimo:node\ndef widget():\n    from comm import create_comm\n    from IPython.display import display\n    c=create_comm(target_name="jupyter.widget",data={"state":{"_model_name":"FloatSliderModel","value":0.5,"min":0,"max":1,"step":0.1}})\n    def cb(msg):\n        value=msg["content"]["data"]["state"]["value"]\n        c.send(data={"method":"update","state":{"value":value,"description":"updated in Python"}})\n    c.on_msg(cb)\n    display({"application/vnd.jupyter.widget-view+json":{"model_id":c.comm_id,"version_major":2,"version_minor":0}},raw=True)\n    return 1\n\n'''+TEMPLATE
    p.edit('source', {'source': s})
    i=p.edit('add', {'function': 'widget'})['id']
    run(p, i)
    ids=[id for id, s in p.widgets.models.items() if s.get('_model_name') == 'FloatSliderModel']
    assert len(ids) == 1
    cid=ids[0]
    p.widget_action(cid, {'value': 0.8})
    assert p.widgets.models[cid]['value'] == 0.8
    assert p.widgets.models[cid]['description'] == 'updated in Python'

def test_api_addons_and_auth(project):
    with TestClient(create_app(project, token='test')) as c:
        assert c.get('/api/state').status_code == 401
        h={'X-Graphimo-Token': 'test'}
        assert c.get('/api/addons', headers=h).json()[0]['id'] == 'pytorch.model'
        r=c.post('/api/group/create', headers=h, json={'name': 'test_group'})
        assert r.status_code == 200, r.text
        v=c.post('/api/group/view', headers=h, json=r.json()).json()
        assert v['group']['inputs'][0]['name'] == 'value'

def test_api_artifact_catalog(project):
    ref=project.store.put_bytes(b'dataset', kind='dataset', metadata={'label': 'fixture'})
    with TestClient(create_app(project, token='test')) as c:
        response=c.post('/api/artifacts', headers={'X-Graphimo-Token': 'test'}, json={'limit': 10})
        assert response.status_code == 200, response.text
        page=response.json()
        item=next(item for item in page['items'] if item['artifact_id'] == ref.artifact_id)
        assert item['kind'] == 'dataset'
        assert item['size_bytes'] == len(b'dataset')
        assert item['metadata'] == {'label': 'fixture'}

def test_buffer_clear_and_update():
    b=OutputBuffer()
    b.event('display_data', {'data': {'text/plain': 'first'}, 'transient': {'display_id': 'a'}})
    b.event('update_display_data', {'data': {'text/plain': 'second'}, 'transient': {'display_id': 'a'}})
    assert len(b.items) == 1 and b.items[0]['text/plain'] == 'second'
    b.event('clear_output', {'wait': True})
    assert b.items
    b.event('stream', {'name': 'stdout', 'text': 'third'})
    assert len(b.items) == 1 and b.items[0]['text/plain'] == 'third'

def test_group_visual_boundary_connections(project):
    p=project
    sm=ScopeManager(p)
    result=sm.create('preprocess')
    scope=result['scope']
    v=sm.view(scope)
    inner=v['instances'][0]
    assert any(e['source'] == 'group_inputs' and e['target'] == inner['id'] for e in v['edges'])
    assert any(e['source'] == inner['id'] and e['target'] == 'group_outputs' for e in v['edges'])
    output = next(n for n in v['instances'] if n['id'] == 'group_outputs')
    assert output['definition']['inputs'][0]['name'] == 'preprocess'
    sm.edit(scope, 'connect', {'source': 'group_inputs', 'target': 'group_outputs', 'input': 'preprocess', 'output': 0})
    assert sm.view(scope)['group']['return'] == 'value'

def test_meta_inside_group(project):
    sm=ScopeManager(project)
    g=sm.create('group_a')
    m=ExtensionManager(project)
    r=m.create('pytorch.model', 'InnerMLP', {}, g['scope'])
    v=sm.view(g['scope'])
    assert any(n['id'] == r['instance'] and n['definition']['kind'] == 'meta' for n in v['instances'])
    assert m.view(r['id'])['materialized']

def test_plotly_mime(project):
    pytest.importorskip('plotly')
    p=project
    s='''# graphimo:node\ndef plot():\n    import plotly.graph_objects as go\n    return go.Figure(go.Scatter(x=[0,1],y=[1,2]))\n\n'''+TEMPLATE
    p.edit('source', {'source': s})
    i=p.edit('add', {'function': 'plot'})['id']
    run(p, i)
    assert any('application/vnd.plotly.v1+json' in o for o in p.state[i]['outputs'])

def test_ipywidgets_real_optional(project):
    pytest.importorskip('ipywidgets')
    p=project
    s='''# graphimo:node\ndef widget():\n    import ipywidgets as w\n    from IPython.display import display\n    slider=w.FloatSlider(value=0.5, min=0, max=1)\n    label=w.HTML(value="initial")\n    slider.observe(lambda change: setattr(label,"value",str(change["new"])),names="value")\n    display(w.VBox([slider,label]))\n    return slider\n\n'''+TEMPLATE
    p.edit('source', {'source': s})
    i=p.edit('add', {'function': 'widget'})['id']
    run(p, i)
    cid=next(k for k, v in p.widgets.models.items() if v.get('_model_name') == 'FloatSliderModel')
    p.widget_action(cid, {'value': 0.8})
    assert any(v.get('_model_name') == 'HTMLModel' and v.get('value') == '0.8' for v in p.widgets.models.values())


def test_preset_catalog_and_atomic_pipeline_install(project):
    catalog = preset_catalog()
    assert {item["id"] for item in catalog} == {"lfw_classifier", "digits_mlp", "text_stats"}
    result = install_preset(project, "lfw_classifier")
    assert result["functions"] == ["load_lfw", "reduce_pca", "train_classifier", "evaluate"]
    assert len(result["ids"]) == 4
    assert len(project.model.edges()) == 7
    assert [project.layout[i]["x"] for i in result["ids"]] == [120.0, 480.0, 840.0, 1200.0]
    assert project.edit("undo", {})["ok"]
    assert not any(name.startswith("load_lfw") for name in project.model.definitions)

def test_preset_install_avoids_existing_function_names(project):
    result = install_preset(project, "digits_mlp")
    assert result["functions"] == ["load_digits", "train_mlp", "evaluate_mlp"]
    second = install_preset(project, "digits_mlp")
    assert second["functions"] == ["load_digits_2", "train_mlp_2", "evaluate_mlp_2"]
    assert len(project.model.edges()) == 10

def test_preset_api_requires_auth_and_installs(project):
    with TestClient(create_app(project, token="test")) as client:
        assert client.get("/api/presets").status_code == 401
        headers = {"X-Graphimo-Token": "test"}
        assert len(client.get("/api/presets", headers=headers).json()) == 3
        response = client.post("/api/presets/install", headers=headers, json={"id": "digits_mlp"})
        assert response.status_code == 200, response.text
        assert len(response.json()["ids"]) == 3
