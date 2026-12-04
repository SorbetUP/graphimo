"""Regression tests for the RC3 shared graph/transport contracts."""
from pathlib import Path
import shutil

import pytest

from graphimo_web.kernel import Kernel, KernelError
from graphimo_web.project import Project
from graphimo_web.scopes import ScopeManager
from graphimo_web.source import GraphError, ProjectSource

DEMO = Path(__file__).parents[1] / 'examples' / 'demo.py'


def test_invalid_connection_does_not_mutate_graph():
    graph = ProjectSource(DEMO.read_text())
    before = graph.render()
    with pytest.raises(GraphError, match='cycle'):
        graph.connect('2a2b3c4d', '2a2b3c4d', 'data', 0)
    assert graph.render() == before


def test_invalid_group_position_does_not_write_source(tmp_path):
    path = tmp_path / 'demo.py'
    shutil.copy(DEMO, path)
    project = Project(path)
    try:
        scopes = ScopeManager(project)
        result = scopes.create('preprocess')
        scope = result['scope']
        group_path = tmp_path / scope
        before = group_path.read_text()
        with pytest.raises(GraphError, match='coordinates'):
            scopes.edit(scope, 'add', {'function': 'identity', 'x': float('nan')})
        assert group_path.read_text() == before
    finally:
        project.close()


def test_parallel_error_does_not_destroy_successful_sibling(tmp_path):
    kernel = Kernel(tmp_path)
    try:
        good_events = []
        bad_events = []
        results = kernel.execute_batch([
            ('good', 'answer = 42\nprint(answer)', good_events.append),
            ('bad', 'raise ValueError("bad branch")', bad_events.append),
        ], timeout=12)
        assert results['good'] is None
        assert 'bad branch' in results['bad']
        assert any('42' in event['content'].get('text', '') for event in good_events)
        assert any(event['kind'] == 'error' for event in bad_events)
        assert '42' in str(kernel.execute('print(answer)'))
    finally:
        kernel.close()


def test_timeout_invalidates_live_results_but_keeps_snapshots(tmp_path):
    path = tmp_path / 'demo.py'
    shutil.copy(DEMO, path)
    project = Project(path)
    try:
        project.run('1a2b3c4d')
        project.worker.join(30)
        assert project.state['1a2b3c4d']['status'] == 'valid'
        version = project.state['1a2b3c4d']['version']
        with pytest.raises(KernelError, match='timed out'):
            project.kernel.execute('import time; time.sleep(10)', timeout=.25)
        assert project.kernel.client is None
        view = project.view()
        assert next(n for n in view['instances'] if n['id'] == '1a2b3c4d')['runtime']['status'] == 'stale'
        project.restore('1a2b3c4d', version)
        assert project.state['1a2b3c4d']['status'] == 'valid'
    finally:
        project.close()
