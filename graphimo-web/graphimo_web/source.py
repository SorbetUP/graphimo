"""Source-first graph representation. No user-code execution during parsing.

Supported graph DSL is ordinary Python: marked module functions, optional marked
imports, and explicit calls in a marked execution section under a main guard.
Edits replace only managed lines; unsupported structures are rejected, not lost.
"""
from __future__ import annotations
import ast
import re
import uuid
from dataclasses import dataclass, field
from graphlib import TopologicalSorter, CycleError

MARK = '# graphimo:run'
END = '# graphimo:end'
NODE_MARK = re.compile(r'^\s*#\s*(?:graphimo:node|[-]node|%%\s+tags=\["graphimo-node"\])\s*$', re.I)
CALL_MARK = re.compile(r'^\s*# graphimo:instance ([a-f0-9]{8})( disabled)?\s*$')

class GraphError(ValueError):
    pass

def expression(text):
    try:
        v = ast.parse(text, mode='eval').body
    except SyntaxError as e:
        raise GraphError(f'Invalid expression: {text}') from e
    return v

def segment(s, n):
    return ast.get_source_segment(s, n) or ast.unparse(n)

@dataclass
class Port:
    name: str
    annotation: str | None = None
    default: str | None = None

@dataclass
class Definition:
    name: str
    inputs: list[Port]
    outputs: list[Port]
    source: str
    diagnostic: str | None = None
    imported: bool = False
    kind: str = "node"
    scope: str | None = None
    entry: str | None = None
    source_path: str | None = None
    editable_copy: bool = False

class Returns(ast.NodeVisitor):
    def __init__(self):
        self.rows = []
    def visit_FunctionDef(self, node):
        pass
    visit_AsyncFunctionDef = visit_FunctionDef
    def visit_ClassDef(self, node):
        pass
    def visit_Return(self, node):
        if node.value is None or isinstance(node.value, ast.Constant) and node.value.value is None:
            self.rows.append([])
        elif isinstance(node.value, ast.Tuple):
            self.rows.append(node.value.elts)
        else:
            self.rows.append([node.value])

def contract(src, f):
    args = f.args
    positional = args.posonlyargs + args.args
    defaults = [None] * (len(positional) - len(args.defaults)) + args.defaults
    inputs = [Port(a.arg, segment(src, a.annotation) if a.annotation else None, segment(src, d) if d is not None else None) for a, d in zip(positional + args.kwonlyargs, defaults + args.kw_defaults)]
    r = Returns()
    for stmt in f.body:
        r.visit(stmt)
    counts = {len(row) for row in r.rows} or {0}
    diagnostic = 'Async functions are not supported as graph nodes yet.' if isinstance(f, ast.AsyncFunctionDef) else None
    if args.posonlyargs or args.vararg or args.kwarg:
        diagnostic = 'Positional-only and variadic parameters are not supported as graph ports yet.'
    if len(counts) != 1:
        diagnostic = 'Return branches have different arities.'
    outputs = []
    if len(counts) == 1:
        n = next(iter(counts))
        ann = segment(src, f.returns) if f.returns else None
        types = [ann] * n
        if n > 1:
            types = [None] * n
            if isinstance(f.returns, ast.Subscript) and isinstance(f.returns.slice, ast.Tuple) and len(f.returns.slice.elts) == n:
                types = [segment(src, e) for e in f.returns.slice.elts]
        for i in range(n):
            outputs.append(Port(' | '.join(dict.fromkeys(segment(src, row[i]) for row in r.rows)), types[i]))
    start = min([f.lineno]+[x.lineno for x in f.decorator_list])
    return Definition(f.name, inputs, outputs, '\n'.join(src.splitlines()[start-1: f.end_lineno]), diagnostic)

@dataclass
class Instance:
    id: str
    function: str
    variable: str
    bindings: dict[str, str] = field(default_factory=dict)
    disabled: bool = False

class ProjectSource:
    def __init__(self, source: str, imports: dict[str, Definition] | None = None):
        self.source = source
        self.lines = source.splitlines(keepends=True)
        try:
            self.tree = ast.parse(source)
        except SyntaxError as e:
            raise GraphError(f'Python syntax: {e}') from e
        self.definitions = dict(imports or {})
        for item in self.tree.body:
            if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            first = min([item.lineno]+[d.lineno for d in item.decorator_list])
            marked = first > 1 and NODE_MARK.match(self.lines[first-2].strip())
            decorated = any(isinstance(d, ast.Name) and d.id == 'node' or isinstance(d, ast.Attribute) and d.attr == 'node' for d in item.decorator_list)
            if marked or decorated:
                if item.name in self.definitions:
                    raise GraphError(f'Duplicate node definition {item.name}')
                self.definitions[item.name]=contract(source, item)
        starts=[i for i, l in enumerate(self.lines) if l.strip() == MARK]
        ends=[i for i, l in enumerate(self.lines) if l.strip() == END]
        if len(starts) != 1 or len(ends) != 1 or starts[0] >= ends[0]:
            raise GraphError('Exactly one # graphimo:run / # graphimo:end section required.')
        self.start, self.end=starts[0], ends[0]
        self.indent = self.lines[self.start][: len(self.lines[self.start])-len(self.lines[self.start].lstrip())]
        if not self.indent:
            raise GraphError('Managed section must be in if __name__ == "__main__": guard.')
        guards=[n for n in self.tree.body if isinstance(n, ast.If) and ast.unparse(n.test) in ("__name__ == '__main__'", '__name__ == "__main__"') and n.lineno <= self.start+1 and n.end_lineno >= self.end]
        # AST excludes trailing comments; pass at end of section guarantees guard.
        if not guards: raise GraphError('Managed section must be within main guard and end with pass.')
        self.guard=guards[0]
        if self.guard.orelse or any(n.lineno <= self.start+1 or n.end_lineno > self.end for n in self.guard.body):
            raise GraphError('The main guard must contain only the managed execution section.')
        self.instances={}
        i=self.start+1
        while i < self.end:
            raw=self.lines[i].strip()
            if not raw or raw == 'pass':
                i += 1
                continue
            m=CALL_MARK.fullmatch(raw)
            if not m or i+1 >= self.end:
                raise GraphError(f'Unsupported managed line {i+1}: {raw}')
            ident, disabled=m.groups()
            i += 1
            chunks=[]
            while i < self.end:
                line=self.lines[i].strip()
                if CALL_MARK.fullmatch(line) or line == 'pass':
                    break
                if line.startswith('# '):
                    line=line[2:]
                chunks.append(line)
                i += 1
                try:
                    stmts=ast.parse('\n'.join(chunks)).body
                    if len(stmts) == 1:
                        break
                except SyntaxError:
                    continue
            callline='\n'.join(chunks)
            try:
                stmts=ast.parse(callline).body
                if len(stmts) != 1:
                    raise GraphError('An instance must contain exactly one statement')
                stmt=stmts[0]
            except (SyntaxError, IndexError) as e:
                raise GraphError(f'Invalid instance {ident}') from e
            if not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1 or not isinstance(stmt.targets[0], ast.Name) or not isinstance(stmt.value, ast.Call) or not isinstance(stmt.value.func, ast.Name) or stmt.value.args or any(k.arg is None for k in stmt.value.keywords):
                raise GraphError(f'Instance {ident} must be a direct keyword call assigned to a name.')
            if len({k.arg for k in stmt.value.keywords}) != len(stmt.value.keywords):
                raise GraphError('Duplicate keyword argument')
            if ident in self.instances:
                raise GraphError('Duplicate instance ID')
            self.instances[ident]=Instance(ident, stmt.value.func.id, stmt.targets[0].id, {k.arg: segment(callline, k.value) for k in stmt.value.keywords}, bool(disabled))
        if len({n.variable for n in self.instances.values()}) != len(self.instances):
            raise GraphError('Duplicate result variable')
        if any(n.variable in self.definitions for n in self.instances.values()):
            raise GraphError('Result name collides with function name')
        self.validate()
    @property
    def preamble(self):
        # Keep module code except the main guard. All actual execution is explicit.
        return ''.join(self.lines[: self.guard.lineno-1]+self.lines[self.guard.end_lineno:])
    def edges(self):
        variables={n.variable: i for i, n in self.instances.items()}
        edges=[]
        for i, n in self.instances.items():
            for k, v in n.bindings.items():
                e=expression(v)
                # Bindings are literal / independent expression or direct reference.
                names={x.id for x in ast.walk(e) if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load)}
                refs=names & variables.keys()
                if len(refs) > 1:
                    raise GraphError('A graph input may reference only one upstream result; use a node for combined expressions.')
                for name in refs:
                    index=0
                    if isinstance(e, ast.Name) and e.id == name:
                        upstream=self.definitions[self.instances[variables[name]].function]
                        if len(upstream.outputs) != 1:
                            raise GraphError('Multi-output reference must specify an output index.')
                    elif isinstance(e, ast.Subscript) and isinstance(e.value, ast.Name) and e.value.id == name and isinstance(e.slice, ast.Constant) and type(e.slice.value) == int:
                        index=e.slice.value
                        if not 0 <= index < len(self.definitions[self.instances[variables[name]].function].outputs):
                            raise GraphError('Invalid output port index.')
                    else:
                        raise GraphError('Use a direct upstream port or literal; calculations belong in nodes.')
                    edges.append({'source': variables[name], 'target': i, 'input': k, 'output': index})
        return edges
    def deps(self):
        d={i: set() for i in self.instances}
        for e in self.edges():
            d[e['target']].add(e['source'])
        return d
    def order(self, dependencies=None):
        try:
            return list(TopologicalSorter(self.deps() if dependencies is None else dependencies).static_order())
        except CycleError as e:
            raise GraphError('Connection creates a cycle.') from e
    def validate(self):
        for n in self.instances.values():
            if n.function not in self.definitions:
                raise GraphError(f'Unknown marked function {n.function}')
            d=self.definitions[n.function]
            if set(n.bindings)-{p.name for p in d.inputs}:
                raise GraphError(f'Unknown argument on {n.function}')
        self.order()
    def blocked(self):
        blocked={}
        dependencies = self.deps()
        for i in self.order(dependencies):
            n=self.instances[i]
            d=self.definitions[n.function]
            if n.disabled:
                blocked[i]='disabled'
            elif d.diagnostic:
                blocked[i]=d.diagnostic
            elif any(p.default is None and p.name not in n.bindings for p in d.inputs):
                blocked[i]='missing required input'
            elif any(x in blocked for x in dependencies[i]):
                blocked[i]='upstream unavailable'
        return blocked
    def render(self):
        blocked=self.blocked()
        lines=[]
        for i in self.order():
            n=self.instances[i]
            lines.append(f'{self.indent}# graphimo:instance {i}'+(' disabled' if n.disabled else '')+'\n')
            call=f'{n.variable} = {n.function}('+', '.join(f'{k}={v}' for k, v in n.bindings.items())+')'
            lines.append(self.indent+('# ' if i in blocked else '')+call+'\n')
        lines.append(self.indent+'pass\n')
        return ''.join(self.lines[: self.start+1]+lines+self.lines[self.end:])
    def add(self, name):
        if name not in self.definitions:
            raise GraphError('Unknown function')
        i=uuid.uuid4().hex[: 8]
        self.instances[i]=Instance(i, name,f'g_{name}_{i}')
        return i
    def output_expression(self, source, index):
        """The one representation of a connection in generated Python."""
        n = self.instances[source]
        count = len(self.definitions[n.function].outputs)
        if not 0 <= index < count:
            raise GraphError('Invalid output port')
        return n.variable if count == 1 else f'{n.variable}[{index}]'

    def set_binding(self, ident, port, value):
        bindings = self.instances[ident].bindings
        if value.strip():
            bindings[port] = value.strip()
        else:
            bindings.pop(port, None)

    def replace_function(self, name, source):
        """Replace one marked function while preserving surrounding project source."""
        if not isinstance(name, str) or not name.isidentifier():
            raise GraphError('Invalid function name')
        if not isinstance(source, str) or not source.strip():
            raise GraphError('Function source must be non-empty text')
        definition = self.definitions.get(name)
        if definition is None:
            raise GraphError('Unknown function')
        if definition.imported:
            raise GraphError('This function is imported; edit its source module instead')
        try:
            replacement_tree = ast.parse(source)
        except SyntaxError as exc:
            raise GraphError(f'Python syntax: {exc}') from exc
        if len(replacement_tree.body) != 1 or not isinstance(replacement_tree.body[0], (ast.FunctionDef, ast.AsyncFunctionDef)):
            raise GraphError('Block code must contain exactly one function')
        replacement_fn = replacement_tree.body[0]
        if replacement_fn.name != name:
            raise GraphError(f'Function name must remain {name!r}')
        replacement_lines = source.splitlines(keepends=True)
        first = min([replacement_fn.lineno] + [item.lineno for item in replacement_fn.decorator_list])
        marked = first > 1 and NODE_MARK.match(replacement_lines[first - 2].strip())
        decorated = any(
            isinstance(item, ast.Name) and item.id == 'node'
            or isinstance(item, ast.Attribute) and item.attr == 'node'
            for item in replacement_fn.decorator_list
        )
        if not marked and not decorated:
            raise GraphError('Block code must keep the # graphimo:node marker or @node decorator')

        current = next((item for item in self.tree.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == name), None)
        if current is None:
            raise GraphError('Function source is not editable in this project file')
        first = min([current.lineno] + [item.lineno for item in current.decorator_list])
        start = first - 1
        if first > 1 and NODE_MARK.match(self.lines[first - 2].strip()):
            start -= 1
        end = current.end_lineno
        replacement = source.rstrip('\n') + '\n'
        lines = self.lines[:start] + replacement.splitlines(keepends=True) + self.lines[end:]
        return ProjectSource(''.join(lines))

    def connect(self, source, target, port, index):
        bindings = self.instances[target].bindings
        previous = bindings.copy()
        bindings[port] = self.output_expression(source, index)
        try:
            self.validate()
        except GraphError:
            # Even callers editing a model directly get an atomic connection.
            self.instances[target].bindings = previous
            raise

    def edit(self, op, data):
        """Common mutations for root and nested graph scopes."""
        result = {}
        if op == 'add':
            result['id'] = self.add(data['function'])
        elif op == 'connect':
            self.connect(data['source'], data['target'], data['input'], int(data.get('output', 0)))
        elif op == 'binding':
            self.set_binding(data['id'], data['input'], data.get('expression', ''))
        elif op == 'disable':
            self.instances[data['id']].disabled = bool(data['disabled'])
        elif op == 'delete':
            self.delete(data['id'])
        else:
            raise GraphError('Unknown graph edit')
        self.validate()
        return result

    def delete(self, i):
        for e in self.edges():
            if e['source'] == i:
                self.instances[e['target']].bindings.pop(e['input'], None)
        del self.instances[i]
    def descendants(self, ids):
        found=set(ids)
        dependencies = self.deps()
        for i in self.order(dependencies):
            if dependencies[i]&found:
                found.add(i)
        return found
