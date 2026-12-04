import ast, subprocess, sys, shutil, time
from pathlib import Path
import pytest
from graphimo_web.source import ProjectSource, GraphError
from graphimo_web.project import Project
from graphimo_web.kernel import Kernel

DEMO=Path(__file__).parents[1]/'examples'/'demo.py'

def graph():
    return ProjectSource(DEMO.read_text())

def test_contract_and_edges():
    p=graph()
    assert [x.name for x in p.definitions['normalize'].inputs] == ['data', 'scale']
    assert [x.annotation for x in p.definitions['summarize'].outputs] == ['float', 'float']
    assert p.deps()['3a2b3c4d'] == {'2a2b3c4d'}
    assert len(p.edges()) == 3

def test_viewport_identity_distinguishes_projects_with_same_name(tmp_path):
    first = tmp_path / 'first' / 'capabilities_showcase.py'
    second = tmp_path / 'second' / 'capabilities_showcase.py'
    first.parent.mkdir()
    second.parent.mkdir()
    first.write_text(DEMO.read_text())
    second.write_text(DEMO.read_text())
    a, b = Project(first), Project(second)
    assert a.view()['name'] == b.view()['name']
    assert a.view()['viewport_id'] != b.view()['viewport_id']

def test_add_instances_independent():
    p=graph()
    i=p.add('normalize')
    assert i != '2a2b3c4d'
    assert p.blocked()[i] == 'missing required input'
    p.connect('1a2b3c4d', i, 'data', 0)
    assert i not in p.blocked()
    assert p.instances[i].variable != p.instances['2a2b3c4d'].variable
    assert ProjectSource(p.render()).instances == p.instances

def test_disable_keeps_edges_and_python_valid():
    p=graph()
    edges=p.edges()
    p.instances['2a2b3c4d'].disabled=True
    new=ProjectSource(p.render())
    assert new.edges() == edges
    assert new.blocked()['4a2b3c4d'] == 'upstream unavailable'
    assert '# g_plot_' in new.source
    assert ast.parse(new.source)
    new.instances['2a2b3c4d'].disabled=False
    assert not ProjectSource(new.render()).blocked()

def test_cycle_rejected():
    p=graph()
    with pytest.raises(GraphError, match='cycle'):
        p.connect('2a2b3c4d', '2a2b3c4d', 'data', 0)

def test_multioutput_connection():
    p=graph()
    i=p.add('normalize')
    p.connect('3a2b3c4d', i, 'data', 1)
    assert p.instances[i].bindings['data'] == 'g_summarize_3a2b3c4d[1]'
    assert ProjectSource(p.render()).edges()[-1]['output'] == 1

def test_delete_disconnects():
    p=graph()
    p.delete('2a2b3c4d')
    assert 'data' not in p.instances['3a2b3c4d'].bindings
    assert p.blocked()['3a2b3c4d'] == 'missing required input'

def test_source_preserves_unmanaged_code():
    p=graph()
    prefix=p.preamble
    p.instances['1a2b3c4d'].bindings['n']='5'
    assert ProjectSource(p.render()).preamble == prefix

def test_replace_one_function_preserves_instances_and_surrounding_source():
    p=graph()
    before_ids=set(p.instances)
    replacement='''# graphimo:node
def normalize(data: float, scale: float = 3.0) -> float:
    return data * scale
'''
    edited=p.replace_function('normalize', replacement)
    assert set(edited.instances) == before_ids
    assert "__name__ ==" in edited.source
    assert 'return data * scale' in edited.definitions['normalize'].source
    assert edited.instances['2a2b3c4d'].bindings['data'] == 'g_generate_1a2b3c4d'

@pytest.mark.parametrize('replacement', [
    'def renamed(value):\n    return value\n',
    '# graphimo:node\ndef normalize(value):\n    return value\n\nprint("unsafe top level")\n',
    'def normalize(value):\n    return value\n',
    '# graphimo:node\ndef normalize(value):\n    return (\n',
])
def test_replace_function_rejects_invalid_edits(replacement):
    with pytest.raises(GraphError):
        graph().replace_function('normalize', replacement)

def test_standalone_import_and_run(tmp_path):
    p=graph()
    p.instances['4a2b3c4d'].disabled=True
    path=tmp_path/'standalone.py'
    path.write_text(p.render())
    out=subprocess.run([sys.executable, '-I', str(path)], capture_output=True, text=True, check=True)
    assert 'Mean:' in out.stdout
    out=subprocess.run([sys.executable, '-I', '-c',f'import runpy;runpy.run_path({str(path)!r})'], capture_output=True, text=True, check=True)
    assert out.stdout == ''

def test_invalid_source_not_silently_discarded():
    p=graph()
    with pytest.raises(GraphError):
        ProjectSource(p.source.replace('generate(n=12)', 'generate(n=12); print(123)'))

@pytest.fixture
def project(tmp_path):
    p=tmp_path/'test.py'
    shutil.copy(DEMO, p)
    a=Project(p)
    yield a
    a.close()

def run(p, *args, **kwargs):
    p.run(*args, **kwargs)
    p.worker.join(45)
    assert not p.worker.is_alive()
    assert not p.notice, p.notice

def test_execution_cache_mime_and_history(project):
    p=project
    run(p)
    assert all(x['status'] == 'valid' for x in p.state.values()), p.state
    assert p.state['3a2b3c4d']['ports'][1]['text'] == '1.0'
    assert any('image/png' in o for o in p.state['4a2b3c4d']['outputs']), p.state['4a2b3c4d']['outputs']
    assert any(l['node'] == '3a2b3c4d' and 'Mean:' in l['text'] for l in p.logs)
    old=p.state['2a2b3c4d']['version']
    preview=p.snapshot_preview('2a2b3c4d', old)
    assert preview['id'] == old and preview['ports']
    assert isinstance(preview['outputs'], list)
    record = p.history['2a2b3c4d'][-1]
    assert p.store.describe(record['artifact'])['kind'] == 'python-checkpoint'
    assert p.store.describe(record['output_artifact'])['kind'] == 'run-output'
    counts={i: len(h) for i, h in p.history.items()}
    run(p, '3a2b3c4d')
    assert len(p.history['1a2b3c4d']) == counts['1a2b3c4d']
    assert len(p.history['3a2b3c4d']) == counts['3a2b3c4d']+1
    p.edit('binding', {'id': '2a2b3c4d', 'input': 'scale', 'expression': '2.0'})
    assert p.state['1a2b3c4d']['status'] == 'valid'
    assert p.state['3a2b3c4d']['status'] == 'stale'
    run(p, '3a2b3c4d')
    assert p.state['3a2b3c4d']['ports'][1]['text'] == '2.0'
    p.restore('2a2b3c4d', old)
    assert p.state['2a2b3c4d']['historical']
    assert p.state['3a2b3c4d']['status'] == 'stale'
    run(p, '3a2b3c4d')
    assert p.state['3a2b3c4d']['ports'][1]['text'] == '1.0'
    p.reset()
    assert p.state['2a2b3c4d']['status'] == 'stale'
    p.restore('2a2b3c4d', old)
    assert p.state['2a2b3c4d']['status'] == 'valid'

def test_edit_undo_redo_restores_source_layout_and_instances(project):
    p=project
    original_source=p.path.read_text()
    original_layout=dict(p.layout)
    added=p.edit('add', {'function': 'normalize', 'x': 412, 'y': 287})['id']
    assert added in p.model.instances
    assert p.layout[added] == {'x': 412.0, 'y': 287.0}
    assert p.view()['can_undo'] and not p.view()['can_redo']

    undone=p.edit('undo', {})
    assert undone == {'ok': True, 'can_undo': False, 'can_redo': True}
    assert p.path.read_text() == original_source
    assert p.layout == original_layout
    assert added not in p.model.instances

    redone=p.edit('redo', {})
    assert redone == {'ok': True, 'can_undo': True, 'can_redo': False}
    assert added in p.model.instances
    assert p.layout[added] == {'x': 412.0, 'y': 287.0}


def test_layout_undo_redo_restores_exact_position(project):
    p=project
    ident='2a2b3c4d'
    p.set_layout(ident, 120, 240)
    assert p.layout[ident] == {'x': 120.0, 'y': 240.0}
    p.edit('undo', {})
    assert ident not in p.layout
    p.edit('redo', {})
    assert p.layout[ident] == {'x': 120.0, 'y': 240.0}


def test_node_layout_size_persists_and_is_undoable(project):
    p=project
    ident='2a2b3c4d'
    p.set_layout(ident, 120, 240, width=680, height=420)
    assert p.layout[ident] == {'x': 120.0, 'y': 240.0, 'width': 680.0, 'height': 420.0}
    p.edit('undo', {})
    assert ident not in p.layout
    p.edit('redo', {})
    assert p.layout[ident] == {'x': 120.0, 'y': 240.0, 'width': 680.0, 'height': 420.0}


def test_node_layout_size_survives_project_reopen(tmp_path):
    path = tmp_path / 'layout-reopen.py'
    shutil.copy(DEMO, path)
    first = Project(path)
    ident = next(iter(first.model.instances))
    first.set_layout(ident, 120, 240, width=680, height=420)
    first.close()
    reopened = Project(path)
    try:
        assert reopened.layout[ident] == {
            'x': 120.0, 'y': 240.0, 'width': 680.0, 'height': 420.0,
        }
    finally:
        reopened.close()
def test_node_layout_rejects_nonfinite_or_out_of_range_size(project):
    import pytest
    from graphimo_web.source import GraphError
    for value in (float('nan'), float('inf'), 259, 1601):
        with pytest.raises(GraphError):
            project.set_layout('2a2b3c4d', 0, 0, width=value)

def test_delete_undo_restores_connections_and_block(project):
    p=project
    before_edges=p.model.edges()
    p.edit('delete', {'id': '2a2b3c4d'})
    assert all(e['source'] != '2a2b3c4d' and e['target'] != '2a2b3c4d' for e in p.model.edges())
    p.edit('undo', {})
    assert '2a2b3c4d' in p.model.instances
    assert p.model.edges() == before_edges


def test_target_run_logs_scoped_lifecycle_with_timestamps(project):
    p=project
    run(p, '1a2b3c4d')
    entries=p.view()['logs']
    run_entries=[entry for entry in entries if entry.get('run_id')]
    assert run_entries
    run_ids={entry['run_id'] for entry in run_entries}
    assert len(run_ids) == 1
    assert [entry['kind'] for entry in run_entries if entry['node'] == 'system'] == ['run_start', 'run_end']
    assert any(entry['node'] == '1a2b3c4d' and entry['kind'] == 'node_start' for entry in run_entries)
    assert any(entry['node'] == '1a2b3c4d' and entry['kind'] == 'node_end' for entry in run_entries)
    assert all(isinstance(entry['at'], (int, float)) for entry in run_entries)
    assert not any(entry['node'] == '2a2b3c4d' for entry in run_entries)


def test_rejected_edit_is_transactional(project):
    p=project
    old=p.path.read_text()
    with pytest.raises(GraphError):
        p.edit('connect', {'source': '2a2b3c4d', 'target': '2a2b3c4d', 'input': 'data', 'output': 0})
    assert p.path.read_text() == old
    assert p.model.source == old
    p.path.write_text(old+'\n# external edit\n')
    with pytest.raises(GraphError, match='outside'):
        p.edit('add', {'function': 'generate'})
    p.reload()
    assert '# external edit' in p.model.source

def test_disabled_downstream_keeps_connections(project):
    p=project
    old=p.model.edges()
    p.edit('disable', {'id': '2a2b3c4d', 'disabled': True})
    run(p)
    assert p.model.edges() == old
    assert p.state['1a2b3c4d']['status'] == 'valid'
    view={n['id']: n for n in p.view()['instances']}
    assert view['3a2b3c4d']['runtime']['status'] == 'blocked'
    p.edit('disable', {'id': '2a2b3c4d', 'disabled': False})
    run(p, '3a2b3c4d')
    assert p.state['3a2b3c4d']['status'] == 'valid'

def test_parallel_shared_objects_and_attributed_messages(tmp_path):
    k=Kernel(tmp_path)
    try:
        k.start()
        k.execute('import time\nshared = []')
        events={'a': [], 'b': []}
        t=time.monotonic()
        result=k.execute_batch([(i,f'import time\nprint("{i}", id(shared))\ntime.sleep(1.0)\nshared.append("{i}")', events[i].append) for i in ['a', 'b']])
        elapsed=time.monotonic()-t
        assert result == {'a': None, 'b': None}
        assert elapsed < 1.9, elapsed
        streams={i: [e['content']['text'] for e in es if e['kind'] == 'stream'] for i, es in events.items()}
        assert streams['a'][0].startswith('a ')
        assert streams['b'][0].startswith('b ')
        assert streams['a'][0].split()[1] == streams['b'][0].split()[1]
        e=k.execute('print(sorted(shared))')
        assert "['a', 'b']" in str(e)
    finally:
        k.close()

def test_actual_parallel_graph(project):
    run(project, parallel=True)
    assert all(x['status'] == 'valid' for x in project.state.values()), project.state

def test_imported_group(tmp_path):
    (tmp_path/'group.py').write_text('def twice(x: int):\n    return x * 2\n')
    path=tmp_path/'main.py';path.write_text('''# graphimo:node
from group import twice

if __name__ == '__main__':
    # graphimo:run
    # graphimo:instance 12345678
    g_twice_12345678 = twice(x=7)
    pass
    # graphimo:end
''')
    p=Project(path)
    try:
        run(p)
        assert p.state['12345678']['ports'][0]['text'] == '14'
        assert p.model.definitions['twice'].imported
    finally:
        p.close()

def test_snapshot_of_mutated_object(tmp_path):
    path=tmp_path/'mut.py';path.write_text('''# graphimo:node
def make():
    return [1]
# graphimo:node
def mutate(x):
    x.append(2)
    return x
# graphimo:node
def length(x):
    return len(x)
if __name__ == '__main__':
    # graphimo:run
    # graphimo:instance 11111111
    g_make_11111111 = make()
    # graphimo:instance 22222222
    g_mutate_22222222 = mutate(x=g_make_11111111)
    # graphimo:instance 33333333
    g_length_33333333 = length(x=g_mutate_22222222)
    pass
    # graphimo:end
''')
    p=Project(path)
    try:
        run(p)
        assert p.state['33333333']['ports'][0]['text'] == '2'
        old=p.state['11111111']['version']
        p.restore('11111111', old)
        e=p.kernel.execute('print(__g_results["g_make_11111111"])')
        assert '[1]' in str(e)
    finally:
        p.close()

def test_artifact_roles_recover_checkpoint_and_output_labels():
    from graphimo_web.server import artifact_roles

    roles = artifact_roles({
        'cell-a': [{'artifact': 'checkpoint-id', 'output_artifact': 'output-id'}],
        'cell-b': [{'artifact': 'checkpoint-id'}],
    })
    assert roles == {'checkpoint-id': 'checkpoint', 'output-id': 'run-output'}


def test_auth_and_api(tmp_path):
    from fastapi.testclient import TestClient
    from graphimo_web.server import create_app
    p=tmp_path/'demo.py'
    shutil.copy(DEMO, p)
    with TestClient(create_app(Project(p), token='secret')) as client:
        assert client.get('/').status_code == 200
        assert client.get('/api/state').status_code == 401
        headers={'X-Graphimo-Token': 'secret'}
        assert client.get('/api/state', headers=headers).status_code == 200
        assert client.post('/api/edit/add', json={'function': 'generate'}, headers={**headers, 'Origin': 'https://example.com'}).status_code == 403
        r=client.post('/api/edit/add', json={'function': 'generate'}, headers=headers)
        assert r.status_code == 200, r.text
        assert any(n['id'] == r.json()['id'] for n in client.get('/api/state', headers=headers).json()['instances'])
        r=client.post('/api/edit/function', json={'name': 'normalize', 'source': '# graphimo:node\ndef normalize(data, scale=4):\n    return data * scale\n'}, headers=headers)
        assert r.status_code == 200, r.text
        assert 'return data * scale' in client.get('/api/state', headers=headers).json()['source']
        assert client.get('/api/bootstrap', headers={'Host': 'evil.test'}).status_code == 403

def test_notebook_export():
    from graphimo_web.export import export_notebook
    p=graph()
    p.instances['4a2b3c4d'].disabled=True
    nb=export_notebook(p)
    assert nb['nbformat'] == 4 and len(nb['cells']) == 5
    assert '# g_plot_' in ''.join(nb['cells'][-1]['source'])
    for cell in nb['cells']:
        ast.parse(''.join(cell['source']))

def test_restore_after_reset_reuses_selected_snapshot(project):
    p=project
    run(p)
    old=p.state['2a2b3c4d']['version']
    count=len(p.history['1a2b3c4d'])
    p.reset()
    p.restore('2a2b3c4d', old)
    run(p, '3a2b3c4d')
    assert p.state['3a2b3c4d']['ports'][1]['text'] == '1.0'
    assert len(p.history['1a2b3c4d']) == count


def test_checkpoint_artifact_kinds_are_semantic():
    from graphimo_web.kernel_support import checkpoint_kind, describe

    assert checkpoint_kind({"answer": 42}) == "python-checkpoint"
    assert describe({"vision": 1, "mae": 2, "language": 3})["summary"] == (
        "dict · 3 keys · vision, mae, language"
    )
    assert describe([object(), object()])["summary"] == "list · 2 items"
    torch = pytest.importorskip("torch")
    assert checkpoint_kind(torch.nn.Linear(2, 1)) == "pytorch-checkpoint"
