"""Editable reusable Python subgraphs. The module itself is ordinary Python."""
from __future__ import annotations
import ast
import json
import keyword
import re
import uuid
from dataclasses import asdict

from .source import (
    END,
    MARK,
    NODE_MARK,
    Definition,
    GraphError,
    Port,
    ProjectSource,
    contract,
    expression,
)

GROUP_MARK = '# graphimo:group'
GROUP_IN='group_inputs'
GROUP_OUT='group_outputs'
GROUP_OUTPUTS_PREFIX = "# graphimo:outputs "

def public_output_names(count, group_name, source=None):
    """Return persisted semantic names, falling back to legacy public names."""
    if source:
        marker = re.compile(
            rf"^{re.escape(GROUP_OUTPUTS_PREFIX)}([A-Za-z_]\w*) (.+)$"
        )
        matches = [
            match.group(2)
            for line in source.splitlines()
            if (match := marker.fullmatch(line.strip()))
            and match.group(1) == group_name
        ]
        if len(matches) > 1:
            raise GraphError(f'Multiple output-name declarations for Group {group_name!r}')
        if matches:
            try:
                names = json.loads(matches[0])
            except json.JSONDecodeError as exc:
                raise GraphError(f'Invalid output-name declaration for Group {group_name!r}') from exc
            if (
                not isinstance(names, list)
                or len(names) != count
                or any(not isinstance(name, str) or not name.isidentifier() or keyword.iskeyword(name) for name in names)
                or len(set(names)) != len(names)
            ):
                raise GraphError(f'Invalid output-name declaration for Group {group_name!r}')
            return names

    base = re.sub(r'(?<!^)(?=[A-Z])', '_', group_name).lower().strip('_') or 'group'
    if count == 1:
        if base.endswith("_research"):
            base = base.removesuffix("_research") or "research"
            return [f"{base}_bundle"]
        return [base]
    return [f'{base}_{i + 1}' for i in range(count)]

def group_function(source, name=None):
    lines=source.splitlines()
    for node in ast.parse(source).body:
        marker = lines[node.lineno - 2].strip() if node.lineno > 1 else ''
        if isinstance(node, ast.FunctionDef) and (name is None or node.name == name) and (marker == GROUP_MARK or marker.startswith(GROUP_MARK + ' ')):
            return node
    return None

def local_imports(source, root):
    """Only explicitly marked local imports become node definitions."""
    imports={}
    lines=source.splitlines()
    for item in ast.parse(source).body:
        if not (isinstance(item, ast.ImportFrom) and item.level == 0 and item.module and item.lineno > 1 and NODE_MARK.match(lines[item.lineno-2])):
            continue
        file=root.joinpath(*item.module.split('.')).with_suffix('.py').resolve()
        if not file.is_relative_to(root.resolve()) or not file.is_file():
            raise GraphError('Marked imports must refer to local Python modules.')
        s=file.read_text()
        module_lines = s.splitlines()
        sub=ast.parse(s)
        for alias in item.names:
            fn=next((x for x in sub.body if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)) and x.name == alias.name), None)
            if fn is None:
                raise GraphError(f'Cannot inspect {item.module}.{alias.name}')
            d=contract(s, fn)
            d.name=alias.asname or alias.name
            d.imported=True
            d.entry=alias.name
            d.source_path=str(file.relative_to(root))
            d.editable_copy=any(line.strip() == "# graphimo:editable-copy" for line in module_lines[:64])
            if group_function(s, alias.name):
                d.kind='group'
                d.scope=str(file.relative_to(root))
                d.entry=alias.name
                names = public_output_names(len(d.outputs), fn.name, s)
                d.outputs = [Port(name, port.annotation) for name, port in zip(names, d.outputs)]
            if fn.lineno > 1 and s.splitlines()[fn.lineno-2].strip().startswith('# graphimo:meta '):
                d.kind='meta'
                d.scope=s.splitlines()[fn.lineno-2].strip().split()[-1]
            imports[d.name]=d
    return imports

class GroupSource:
    def __init__(self, source, root):
        self.source=source
        self.root=root
        self.lines=source.splitlines(keepends=True)
        self.fn=group_function(source)
        if not self.fn:
            raise GraphError('No marked group entry function')
        self.definition=contract(source, self.fn)
        names = public_output_names(len(self.definition.outputs), self.fn.name, source)
        self.definition.outputs = [Port(name, port.annotation) for name, port in zip(names, self.definition.outputs)]
        self.start = next((i for i, line in enumerate(self.lines) if line.strip() == MARK), -1)
        self.end = next((i for i, line in enumerate(self.lines) if line.strip() == END), -1)
        if not self.fn.lineno <= self.start < self.end < self.fn.end_lineno:
            raise GraphError('Group requires a managed section and return after it')
        if self.fn.lineno != self.start or self.fn.decorator_list:
            raise GraphError('Group entry must have a one-line signature followed by the managed section')
        ret=self.fn.body[-1]
        if not isinstance(ret, ast.Return) or ret.lineno != self.end+2 or ret.end_lineno != self.fn.end_lineno:
            raise GraphError('Group must end with one return line after # graphimo:end')
        self.return_expr=ast.unparse(ret.value) if ret.value else 'None'
        self.indent=' '*4
        self.prefix=''.join(self.lines[: self.fn.lineno-1])
        self.suffix=''.join(self.lines[self.fn.end_lineno:])
        self.header=self.lines[self.fn.lineno-1]
        virtual=self.prefix+"if __name__ == '__main__':\n"+''.join(self.lines[self.start: self.end+1])+self.suffix
        self.model=ProjectSource(virtual, local_imports(source, root))
        self.validate_return()
    def validate_return(self):
        e=expression(self.return_expr)
        allowed={p.name for p in self.definition.inputs}|{n.variable for n in self.model.instances.values()}
        if any(isinstance(n, ast.Name) and n.id not in allowed for n in ast.walk(e)):
            raise GraphError('Group output must reference an input or a node result')
    def render(self):
        self.validate_return()
        rendered=self.model.render()
        lines=rendered.splitlines(keepends=True)
        a = next(i for i, line in enumerate(lines) if line.strip() == MARK)
        b = next(i for i, line in enumerate(lines) if line.strip() == END)
        out=self.prefix+self.header+''.join(lines[a: b+1])+f'    return {self.return_expr}\n'+self.suffix
        ast.parse(out)
        return out
    def edit(self, op, data):
        m=self.model
        if op == 'source':
            return GroupSource(data['source'], self.root)
        if op == 'function':
            m.replace_function(data.get('name'), data.get('source'))
            self.result = {}
            return self
        if op == 'connect':
            source, target, port = data['source'], data['target'], data['input']
            index = int(data.get('output', 0))
            if source == GROUP_IN:
                if not 0 <= index < len(self.definition.inputs):
                    raise GraphError('Invalid group input')
                expr = self.definition.inputs[index].name
            else:
                expr = m.output_expression(source, index)
            if target == GROUP_OUT:
                values = self.output_expressions()
                # Accept old result_N callers while exposing value/value_N in the UI.
                names = public_output_names(len(values), self.fn.name, self.source)
                ix = names.index(port) if port in names else int(port.removeprefix('result_'))
                if not 0 <= ix < len(values):
                    raise GraphError('Invalid group output')
                values[ix] = expr
                self.return_expr = values[0] if len(values) == 1 else '(' + ', '.join(values) + ')'
            elif source == GROUP_IN:
                m.set_binding(target, port, expr)
            else:
                m.edit(op, data)
        elif op == 'return':
            self.return_expr = data['expression']
        else:
            if op == 'delete':
                n = m.instances[data['id']]
                names = {x.id for x in ast.walk(expression(self.return_expr)) if isinstance(x, ast.Name)}
                if n.variable in names:
                    self.return_expr = 'None'
            self.result = m.edit(op, data)
        m.validate()
        return self
    def output_expressions(self):
        e=expression(self.return_expr)
        return [ast.unparse(x) for x in e.elts] if isinstance(e, ast.Tuple) and e.elts else [ast.unparse(e)]
    def view(self, layout=None, runtime=None, group_inputs=None):
        m=self.model
        blocked=m.blocked()
        runtime=runtime or {}
        layout=layout or {}
        group_inputs={item['name']: {k: v for k, v in item.items() if k != 'name'} for item in (group_inputs or []) if isinstance(item, dict) and isinstance(item.get('name'), str)}
        instances=[{**asdict(n), 'definition': asdict(m.definitions[n.function]), 'position': layout.get(i), 'runtime': runtime.get(i, {'status': 'disabled' if n.disabled else 'blocked' if i in blocked else 'idle', 'ports': [], 'outputs': [], 'reason': blocked.get(i)}), 'history': []} for i, n in m.instances.items()]
        # The boundary blocks are projections, not extra Python operations.
        values = self.output_expressions()
        input_names = [p.name for p in self.definition.inputs]
        def boundary(ident, label, ins, outs, bindings, position):
            boundary_ports=[group_inputs.get(name, {}) for name in input_names] if ident == GROUP_IN else []
            boundary_status='valid' if ident == GROUP_IN and group_inputs else 'idle'
            return {'id': ident, 'function': label, 'variable': ident, 'bindings': bindings, 'disabled': False, 'definition': asdict(Definition(label, ins, outs, 'Group interface', kind='boundary')), 'runtime': {'status': boundary_status, 'ports': boundary_ports, 'outputs': []}, 'history': [], 'position': layout.get(ident, position)}
        instances.append(boundary(GROUP_IN, 'Group inputs', [], self.definition.inputs, {}, {'x': -320, 'y': 0}))
        output_names = public_output_names(len(values), self.fn.name, self.source)
        instances.append(boundary(GROUP_OUT, 'Group outputs', [Port(name) for name in output_names], [], {name: v for name, v in zip(output_names, values)}, {'x': max(340, len(m.instances)*325), 'y': 0}))
        edges=m.edges()
        result_names={n.variable: (i, len(m.definitions[n.function].outputs)) for i, n in m.instances.items()}
        def source_for(expr):
            e=expression(expr)
            if isinstance(e, ast.Name):
                if e.id in input_names:
                    return GROUP_IN, input_names.index(e.id)
                if e.id in result_names and result_names[e.id][1] == 1:
                    return result_names[e.id][0], 0
            if isinstance(e, ast.Subscript) and isinstance(e.value, ast.Name) and e.value.id in result_names and isinstance(e.slice, ast.Constant) and isinstance(e.slice.value, int) and not isinstance(e.slice.value, bool):
                ident, count=result_names[e.value.id]
                if isinstance(e.slice.value, int) and not isinstance(e.slice.value, bool) and 0 <= e.slice.value < count:
                    return ident, e.slice.value
            return None
        for i, n in m.instances.items():
            for k, v in n.bindings.items():
                ref=source_for(v)
                if ref and ref[0] == GROUP_IN:
                    edges.append({'source': ref[0], 'target': i, 'input': k, 'output': ref[1]})
        for i, v in enumerate(values):
            ref=source_for(v)
            if ref:
                edges.append({'source': ref[0], 'target': GROUP_OUT, 'input': output_names[i], 'output': ref[1]})
        return {'name': self.fn.name, 'source': self.source, 'definitions': [asdict(d) for d in m.definitions.values()], 'instances': instances, 'edges': edges, 'group': {'inputs': [asdict(p) for p in self.definition.inputs], 'return': self.return_expr}}

def new_group_source(name):
    if not name.isidentifier() or name.startswith('_'):
        raise GraphError('Invalid group name')
    return f'''# graphimo:node\ndef identity(value):\n    return value\n\n\n# graphimo:group\ndef {name}(value):\n    # graphimo:run\n    # graphimo:instance {uuid.uuid4().hex[:8]}\n    g_identity = identity(value=value)\n    pass\n    # graphimo:end\n    return g_identity\n'''
