"""The web showcase stays compact and excludes notebook-only examples."""
from graphimo_web.showcase import create
from graphimo_web.project import Project


def test_showcase_is_compact_python_ml_graph_without_notebook_only_nodes(tmp_path):
    path = create(tmp_path)
    project = Project(path)
    try:
        functions = {instance.function for instance in project.model.instances.values()}
        assert len(functions) == 4
        assert functions == {'dataset', 'preprocessing', 'model_prediction'} | {name for name in functions if name.startswith('build_DemoMLP_')}
        assert len([name for name in functions if name.startswith('build_DemoMLP_')]) == 1
        assert not functions.intersection({'notebook_outputs', 'notebook_widgets', 'custom_widget', 'interactive_chart', 'hyperparameters'})
        assert len(project.model.edges()) == 2
        xs = [point['x'] for point in project.layout.values()]
        ys = [point['y'] for point in project.layout.values()]
        assert max(xs) - min(xs) <= 380
        assert max(ys) - min(ys) <= 400
    finally:
        project.close()
