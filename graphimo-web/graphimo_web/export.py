"""Export the graph to an ordinary Jupyter notebook without executing code."""
from __future__ import annotations
import argparse, json, uuid
from pathlib import Path
from .project import Project, atomic_text


def export_notebook(model):
    def cell(source):
        return {'cell_type': 'code', 'id': uuid.uuid4().hex[: 8], 'metadata': {}, 'execution_count': None, 'outputs': [], 'source': source.splitlines(keepends=True)}
    cells=[cell(model.preamble.rstrip()+'\n')]
    blocked=model.blocked()
    for i in model.order():
        n=model.instances[i]
        code=f'{n.variable} = {n.function}('+', '.join(f'{k}={v}' for k, v in n.bindings.items())+')'
        if i in blocked:
            code='# '+code+'  # '+blocked[i]
        elif model.definitions[n.function].outputs:
            code += '\n'+n.variable
        cells.append(cell(code+'\n'))
    return {'cells': cells, 'metadata': {'kernelspec': {'display_name': 'Python 3', 'language': 'python', 'name': 'python3'}, 'language_info': {'name': 'python'}}, 'nbformat': 4, 'nbformat_minor': 5}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    args=parser.parse_args()
    if args.output.exists():
        parser.error('Output already exists; choose a different path.')
    p=Project(args.source)
    try:
        atomic_text(args.output, json.dumps(export_notebook(p.model), ensure_ascii=False, indent=2)+'\n')
    finally:
        p.close()

if __name__ == '__main__':
    main()
