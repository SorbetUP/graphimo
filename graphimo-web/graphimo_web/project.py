"""Graph source, execution orchestration and immutable result history."""
from __future__ import annotations
from dataclasses import asdict
import ast
import json
import threading
import time
import tempfile
import uuid
import os
import copy
import hashlib
import math
import re
from pathlib import Path
from .source import ProjectSource, GraphError
from .kernel import Kernel
from .artifact_store import LocalArtifactStore
from .outputs import OutputBuffer, Widgets, clean_json, decode_buffers, encode_buffers, with_buffers, MAX_WIDGET_BYTES


def atomic_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as f:
        temp=Path(f.name)
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)

def replace_module_function(module_source, name, source):
    """Replace one marked function span without importing or rewriting its module."""
    try:
        tree=ast.parse(module_source)
        replacement=ast.parse(source)
    except SyntaxError as exc:
        raise GraphError(f'Python syntax: {exc}') from exc
    functions=[item for item in replacement.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))]
    if len(replacement.body) != 1 or len(functions) != 1 or functions[0].name != name:
        raise GraphError(f'Block code must contain exactly one function named {name!r}')
    fn=functions[0]
    lines=source.splitlines(keepends=True)
    first=min([fn.lineno]+[item.lineno for item in fn.decorator_list])
    marked=first > 1 and lines[first-2].strip() == '# graphimo:node'
    decorated=any(isinstance(item, ast.Name) and item.id == 'node' or isinstance(item, ast.Attribute) and item.attr == 'node' for item in fn.decorator_list)
    if not marked and not decorated:
        raise GraphError('Block code must keep the # graphimo:node marker or @node decorator')
    current=next((item for item in tree.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == name), None)
    if current is None:
        raise GraphError('Editable copy no longer contains the expected function')
    current_first=min([current.lineno]+[item.lineno for item in current.decorator_list])
    start=current_first-1
    module_lines=module_source.splitlines(keepends=True)
    if start > 0 and module_lines[start-1].strip() == '# graphimo:node':
        start-=1
    return ''.join(module_lines[:start]+[source.rstrip('\n')+'\n']+module_lines[current.end_lineno:])

def position(x, y):
    """All canvas scopes use the same finite coordinate contract."""
    x, y = float(x), float(y)
    if not all(math.isfinite(v) and abs(v) < 1_000_000 for v in (x, y)):
        raise GraphError('Invalid coordinates')
    return x, y

def dimension(value, name, minimum, maximum):
    value=float(value)
    if not math.isfinite(value) or not minimum <= value <= maximum:
        raise GraphError(f'Invalid {name}')
    return value


class Project:
    def __init__(self, path, snapshot_limit=64*1024*1024):
        self.path=Path(path).resolve()
        # A stable opaque identity lets browser-local camera state distinguish
        # two projects with the same filename/name without exposing the path.
        self.viewport_id=hashlib.sha256(str(self.path).encode()).hexdigest()[:20]
        self.root=self.path.parent
        self.meta=self.root/'.graphimo'/self.path.stem
        self.meta.mkdir(parents=True, exist_ok=True)
        self.store=LocalArtifactStore(self.meta/'artifacts')
        self.kernel=Kernel(self.root)
        self.lock=threading.RLock()
        self.busy=False
        self.cancelled=False
        self.worker=None
        self.loaded_hash=None
        self.snapshot_limit=snapshot_limit
        self.model=self.parse(self.path.read_text())
        self.disk_hash=self.hash(self.model.source)
        self.widgets=Widgets()
        self.kernel.unsolicited=self.unsolicited
        self.state={}
        self.history=self.read_json('history.json', {})
        self.layout=self.read_json('layout.json', {})
        self.logs=[]
        self.notice=''
        self.revision=0
        self.edit_undo=[]
        self.edit_redo=[]
        self.edit_history_limit=100
        for i in self.model.instances:
            self.state[i]={'status': 'stale' if self.history.get(i) else 'idle', 'ports': [], 'outputs': []}
    @staticmethod
    def hash(s):
        return hashlib.sha256(s.encode()).hexdigest()
    def read_json(self, name, default):
        try:
            return json.loads((self.meta/name).read_text())
        except FileNotFoundError:
            return default
    def persist(self, name, data):
        atomic_text(self.meta/name, json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))
    def parse(self, source):
        from .groups import local_imports
        return ProjectSource(source, local_imports(source, self.root))
    def imported_module_source(self, ident, scope=None):
        """Read an imported instance's full module without changing its source."""
        if scope:
            from .scopes import ScopeManager
            _, group = ScopeManager(self).get(scope)
            model = group.model
        else:
            model = self.model
        instance = model.instances.get(ident)
        definition = model.definitions.get(instance.function) if instance else None
        if not definition or not definition.imported or not definition.source_path:
            raise GraphError('This block does not come from an imported Python module')
        path = (self.root / definition.source_path).resolve()
        if not path.is_relative_to(self.root) or not path.is_file():
            raise GraphError('The imported module source is unavailable')
        return {
            'source': path.read_text(encoding='utf-8'),
            'source_path': str(path.relative_to(self.root)),
            'entry': definition.entry or definition.name,
        }
    def add_import(self, module, name):
        self.check_idle()
        self.check_disk()
        if name in self.model.definitions:
            raise GraphError('Function name already exists')
        before=self.graph_snapshot()
        lines=self.model.source.splitlines(keepends=True)
        at=self.model.guard.lineno-1
        lines.insert(at,f'# graphimo:node\nfrom {module} import {name}\n\n')
        self.commit(self.parse(''.join(lines)))
        self.record_edit(before)
        self.clear_kernel()
        self.invalidate(self.state)
    def unsolicited(self, event):
        with self.lock:
            self.widgets.event(event['kind'], event['content'], buffers=event.get('buffers', ()))
    def clear_kernel(self):
        self.kernel.close()
        self.widgets.clear()
        self.loaded_hash=None
    def reconcile_kernel(self):
        """A lost process invalidates every live result, never disk snapshots."""
        if self.loaded_hash is not None and (not self.kernel.client or not self.kernel.manager.is_alive()):
            self.clear_kernel()
            self.invalidate(self.state)

    def widget_action(self, ident, value=None, click=False, custom=None, buffer_paths=None, buffers=None):
        with self.lock:
            self.check_idle()
            self.check_disk()
            if ident not in self.widgets.models:
                raise GraphError('Widget session expired; rerun its node')
            owner=self.widgets.owners.get(ident)
            if not owner or self.state.get(owner, {}).get('status') != 'valid':
                raise GraphError('Widget output is stale; rerun its node')
            if ident not in self.widgets.visible_ids([v.get('outputs', []) for v in self.state.values() if v.get('status') == 'valid']):
                raise GraphError('Widget is no longer displayed; rerun its node')
            self.busy=True
        buffer=OutputBuffer()
        buffer.items=copy.deepcopy(self.state[owner].get('outputs', []))
        def event(e):
            with self.lock:
                kind, c=e['kind'], e['content']
                if self.widgets.event(kind, c, owner, e.get('buffers', ())):
                    return
                if kind == 'stream':
                    self.log(owner, c.get('text', ''))
                buffer.event(kind, c)
                self.state[owner]['outputs']=copy.deepcopy(buffer.items)
        try:
            raw=decode_buffers(buffers or [])
            paths=buffer_paths or []
            model=self.widgets.models[ident]
            is_custom=bool(model.get('_esm'))
            merged = None
            if custom is not None:
                if not is_custom or paths:
                    raise GraphError('Unsupported custom widget message')
                data={'method': 'custom', 'content': custom}
            elif click:
                data={'method': 'custom', 'content': {'event': 'click'}}
            else:
                if not isinstance(value, dict):
                    raise GraphError('Invalid widget state')
                allowed=set(model)-{'_esm', '_css', '_model_name', '_model_module', '_model_module_version', '_view_name', '_view_module', '_view_module_version'} if is_custom else {'value', 'index', 'indices'}
                keys=set(value)|{path[0] for path in paths if isinstance(path, list) and path}
                if keys-allowed or any(str(k).startswith('_graphimo_') for k in keys):
                    raise GraphError('Unsupported widget update')
                merged=with_buffers(clean_json(value), paths, encode_buffers(raw))
                data={'method': 'update', 'state': value, 'buffer_paths': paths}
            if len(json.dumps(data)) > MAX_WIDGET_BYTES:
                raise GraphError('Widget message too large')
            if merged is not None:
                self.widgets.models[ident].update(merged)
            self.kernel.widget_message(ident, data, event, raw)
            with self.lock:
                self.invalidate(self.model.descendants({owner})-{owner})
        finally:
            with self.lock:
                self.reconcile_kernel()
                self.busy=False
    def check_idle(self):
        if self.busy:
            raise GraphError('Wait for the current execution or interrupt it.')
    def check_disk(self):
        if self.hash(self.path.read_text()) != self.disk_hash:
            raise GraphError('File changed outside Graphimo. Reload from disk first.')
    def invalidate(self, ids):
        for i in ids:
            if i in self.state:
                self.state[i]['status']='stale'
    def commit(self, new, save=True):
        old=self.model
        # New source is parsed before any write, and source remains canonical.
        ids={i for i, n in new.instances.items() if old.instances.get(i) != n}
        if new.preamble != old.preamble or new.definitions != old.definitions:
            ids=set(new.instances)
            self.loaded_hash=None
        if save:
            atomic_text(self.path, new.source)
        self.model=new
        self.disk_hash=self.hash(new.source)
        self.revision += 1
        self.state={i: self.state.get(i, {'status': 'idle', 'ports': [], 'outputs': []}) for i in new.instances}
        self.invalidate(new.descendants(ids))
        self.notice=''
    def graph_snapshot(self):
        files={}
        from .groups import GroupSource
        pending=[self.model]
        visited=set()
        while pending:
            model=pending.pop()
            for definition in model.definitions.values():
                if not definition.source_path:
                    continue
                path=(self.root/definition.source_path).resolve()
                if not path.is_relative_to(self.root) or not path.is_file():
                    continue
                relative=str(path.relative_to(self.root))
                if definition.editable_copy:
                    files[relative]=path.read_text()
                elif definition.kind == 'group' and relative not in visited:
                    visited.add(relative)
                    source=path.read_text()
                    files[relative]=source
                    pending.append(GroupSource(source, self.root).model)
        return {'source': self.model.source, 'layout': copy.deepcopy(self.layout), 'files': files}
    def record_edit(self, before):
        if before == self.graph_snapshot():
            return
        self.edit_undo.append(before)
        del self.edit_undo[:-self.edit_history_limit]
        self.edit_redo.clear()
    def restore_graph_snapshot(self, snapshot):
        current_files=self.graph_snapshot().get('files', {})
        target_files=snapshot.get('files', {})
        files_changed=current_files != target_files
        for relative in current_files.keys()-target_files.keys():
            (self.root/relative).unlink(missing_ok=True)
        for relative, content in target_files.items():
            if current_files.get(relative) != content:
                atomic_text(self.root/relative, content)
        if snapshot['source'] != self.model.source or files_changed:
            self.commit(self.parse(snapshot['source']))
            if files_changed:
                # Imported Python modules stay in sys.modules until the kernel exits.
                self.clear_kernel()
        self.layout=copy.deepcopy(snapshot['layout'])
        self.persist('layout.json', self.layout)

    def copy_imported_instance(self, model, ident):
        """Create a project-local editable sibling module for one imported block."""
        instance=model.instances.get(ident)
        definition=model.definitions.get(instance.function) if instance else None
        if not definition or not definition.imported or definition.kind not in {'node', 'group'}:
            raise GraphError('Only an imported Python block or Group can be copied for editing')
        if not definition.source_path or not definition.entry:
            raise GraphError('The imported block source path is unavailable')
        original_path=(self.root/definition.source_path).resolve()
        if not original_path.is_relative_to(self.root) or not original_path.is_file():
            raise GraphError('The imported block source is outside this project')
        alias=f'{definition.entry}_copy_{ident[:6]}'
        suffix=2
        while alias in model.definitions:
            alias=f'{definition.entry}_copy_{ident[:6]}_{suffix}'
            suffix+=1
        clone_path=original_path.with_name(f'{original_path.stem}_graphimo_copy_{ident}_{uuid.uuid4().hex[:8]}.py')
        if clone_path.exists():
            raise GraphError('An editable copy already exists for this block')
        clone_source=original_path.read_text()
        try:
            tree=ast.parse(clone_source)
        except SyntaxError as exc:
            raise GraphError(f'Cannot copy invalid Python source: {exc}') from exc
        if not any(isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == definition.entry for item in tree.body):
            raise GraphError('The imported module no longer contains the expected function')
        lines=clone_source.splitlines(keepends=True)
        marker_at=0
        if lines and lines[0].startswith('#!'):
            marker_at=1
        if marker_at < len(lines) and re.match(r'^\s*#.*coding[:=]\s*[-\w.]+', lines[marker_at]):
            marker_at+=1
        for statement in tree.body:
            is_docstring=(statement is tree.body[0] and isinstance(statement, ast.Expr)
                and isinstance(statement.value, ast.Constant) and isinstance(statement.value.value, str))
            is_future=(isinstance(statement, ast.ImportFrom) and statement.module == '__future__')
            if is_docstring or is_future:
                marker_at=max(marker_at, statement.end_lineno)
        lines.insert(marker_at, '# graphimo:editable-copy\n')
        clone_source=''.join(lines)
        module='.'.join(clone_path.relative_to(self.root).with_suffix('').parts)
        lines=model.source.splitlines(keepends=True)
        lines.insert(model.guard.lineno-1, f'# graphimo:node\nfrom {module} import {definition.entry} as {alias}\n\n')
        atomic_text(clone_path, clone_source)
        try:
            updated=self.parse(''.join(lines))
            updated.instances[ident].function=alias
            updated=self.parse(updated.render())
        except Exception:
            clone_path.unlink(missing_ok=True)
            raise
        return updated, alias, str(clone_path.relative_to(self.root))

    def save_imported_copy(self, model, ident, source):
        instance=model.instances.get(ident)
        definition=model.definitions.get(instance.function) if instance else None
        if not definition or not definition.imported or not definition.editable_copy:
            raise GraphError('This imported block does not have an editable local copy yet')
        if not definition.source_path or not definition.entry:
            raise GraphError('Editable copy source path is unavailable')
        path=(self.root/definition.source_path).resolve()
        if not path.is_relative_to(self.root) or not path.is_file():
            raise GraphError('Editable copy source is outside this project')
        previous=path.read_text()
        updated=replace_module_function(previous, definition.entry, source)
        try:
            compile(updated, str(path), 'exec')
            atomic_text(path, updated)
            self.parse(self.model.source)
        except Exception:
            atomic_text(path, previous)
            raise
        return path
    def move_edit_history(self, direction):
        source=self.edit_undo if direction == 'undo' else self.edit_redo
        destination=self.edit_redo if direction == 'undo' else self.edit_undo
        if not source:
            return {'ok': False, 'can_undo': bool(self.edit_undo), 'can_redo': bool(self.edit_redo)}
        current=self.graph_snapshot()
        target=source.pop()
        destination.append(current)
        del destination[:-self.edit_history_limit]
        self.restore_graph_snapshot(target)
        return {'ok': True, 'can_undo': bool(self.edit_undo), 'can_redo': bool(self.edit_redo)}
    def edit(self, op, data):
        with self.lock:
            self.check_idle()
            self.check_disk()
            if op in ('undo', 'redo'):
                return self.move_edit_history(op)
            before=self.graph_snapshot()
            m=self.parse(self.model.source)
            if op == 'source':
                m=self.parse(data['source'])
                m=self.parse(m.render())
                self.commit(m)
                self.record_edit(before)
                return {}
            if op == 'function':
                name=data.get('name')
                definition=m.definitions.get(name)
                if definition and definition.imported:
                    ident=data.get('instance_id')
                    instance=m.instances.get(ident)
                    if not instance or instance.function != name:
                        raise GraphError('The selected block no longer matches this imported function')
                    if not definition.editable_copy:
                        raise GraphError('Create a project-local copy before editing this imported block')
                    self.save_imported_copy(m, ident, data.get('source'))
                else:
                    m=m.replace_function(name, data.get('source'))
                try:
                    self.commit(self.parse(m.render()))
                except Exception:
                    if definition and definition.imported:
                        self.restore_graph_snapshot(before)
                    raise
                if definition and definition.imported:
                    # The persistent kernel caches imported modules in sys.modules.
                    # Re-execute in a fresh process so the edited local copy is used.
                    self.clear_kernel()
                self.record_edit(before)
                return {'name': name}
            if op == 'fork':
                updated, name, source_path=self.copy_imported_instance(m, data.get('id'))
                try:
                    self.commit(self.parse(updated.render()))
                except Exception:
                    (self.root/source_path).unlink(missing_ok=True)
                    raise
                self.clear_kernel()
                self.invalidate(self.state)
                self.record_edit(before)
                return {'id': data['id'], 'function': name, 'source_path': source_path}
            if op == 'add':
                x, y = position(data.get('x', 80), data.get('y', 80))
            result = m.edit(op, data)
            self.commit(self.parse(m.render()))
            if op == 'add':
                self.set_layout(result['id'], x, y, record_history=False)
            elif op == 'delete':
                self.layout.pop(data['id'], None)
                self.persist('layout.json', self.layout)
            self.record_edit(before)
            return result
    def reload(self):
        with self.lock:
            self.check_idle()
            self.commit(self.parse(self.path.read_text()), save=False)
            self.edit_undo.clear()
            self.edit_redo.clear()
            self.loaded_hash=None
            self.invalidate(self.state)
            # Imported local group modules may be cached; reset rather than silently running old code.
            self.clear_kernel()
    def set_layout(self, ident, x, y, *, width=None, height=None, record_history=True):
        x, y = position(x, y)
        with self.lock:
            if ident not in self.model.instances:
                raise GraphError('Unknown instance')
            before=self.graph_snapshot() if record_history else None
            previous=self.layout.get(ident, {})
            item={'x': x, 'y': y}
            if width is not None:
                item['width']=dimension(width, 'width', 260, 1600)
            elif 'width' in previous:
                item['width']=previous['width']
            if height is not None:
                item['height']=dimension(height, 'height', 150, 1600)
            elif 'height' in previous:
                item['height']=previous['height']
            self.layout[ident]=item
            self.persist('layout.json', self.layout)
            if record_history:
                self.record_edit(before)
    def view(self):
        with self.lock:
            if not self.busy:
                self.reconcile_kernel()
                self.kernel.drain(self.unsolicited)
            blocked=self.model.blocked()
            instances=[]
            for i, n in self.model.instances.items():
                s=copy.deepcopy(self.state[i])
                d=self.model.definitions[n.function]
                if i in blocked:
                    s['status']='disabled' if n.disabled else 'blocked'
                    s['reason']=blocked[i]
                instances.append({**asdict(n), 'definition': asdict(d), 'runtime': s, 'position': self.layout.get(i), 'history': [{k: v for k, v in h.items() if k not in ('artifact', 'output_artifact')} for h in self.history.get(i, [])[-20:]]})
            return {'name': self.path.name, 'viewport_id': self.viewport_id, 'source': self.model.source, 'definitions': [asdict(d) for d in self.model.definitions.values()], 'instances': instances, 'edges': self.model.edges(), 'busy': self.busy, 'notice': self.notice, 'logs': self.logs[-300:], 'revision': self.revision, 'widgets': self.widgets.snapshot(), 'can_undo': bool(self.edit_undo), 'can_redo': bool(self.edit_redo)}
    def log(self, ident, text, *, run_id=None, kind='output'):
        with self.lock:
            self.logs.append({'node': ident, 'text': str(text)[-8000:], 'at': time.time(), 'run_id': run_id, 'kind': kind})
            self.logs=self.logs[-300:]
    def ensure_loaded(self):
        with self.lock:
            self.reconcile_kernel()
        digest=self.hash(self.model.preamble)
        if self.loaded_hash != digest or not self.kernel.client:
            self.kernel.load(self.model.preamble, self.path)
            self.loaded_hash=digest
    def run(self, target=None, force=False, parallel=False):
        with self.lock:
            self.check_idle()
            self.check_disk()
            if target and target not in self.model.instances:
                raise GraphError('Unknown node')
            self.busy=True
            self.cancelled=False
            self.notice=''
            run_id=uuid.uuid4().hex[:8]
            label=self.model.instances[target].function if target else 'graph'
            self.log('system', f'Run started · {label}', run_id=run_id, kind='run_start')
            self.worker=threading.Thread(target=self._run, args=(target, force, parallel, run_id), daemon=True)
            self.worker.start()
    def _run(self, target, force, parallel, run_id):
        run_error=None
        try:
            self.ensure_loaded()
            m=self.model
            deps=m.deps()
            blocked=m.blocked()
            selected=set(m.instances)
            if target:
                selected={target}
                frontier=[target]
                while frontier:
                    for p in deps[frontier.pop()]:
                        if p not in selected and (force or self.state[p]['status'] != 'valid'):
                            selected.add(p)
                            frontier.append(p)
                if target in blocked:
                    raise GraphError(blocked[target])
            todo=[i for i in m.order() if i in selected and i not in blocked]
            while todo and not self.cancelled:
                ready=[i for i in todo if not (deps[i]&set(todo))]
                if not ready:
                    break
                ready=ready[: 4] if parallel else ready[: 1]
                jobs=[]
                for i in ready:
                    todo.remove(i)
                    if any(self.state[p]['status'] != 'valid' for p in deps[i]):
                        continue
                    if not (force or i == target) and self.state[i]['status'] == 'valid':
                        continue
                    jobs.append(i)
                if jobs:
                    self.execute_nodes(jobs, run_id=run_id)
        except Exception as e:
            run_error=str(e)
            with self.lock:
                self.notice=run_error
                self.log('system', run_error, run_id=run_id, kind='run_error')
        finally:
            with self.lock:
                if self.cancelled:
                    self.log('system', 'Run interrupted', run_id=run_id, kind='run_end')
                elif run_error:
                    self.log('system', 'Run failed', run_id=run_id, kind='run_end')
                else:
                    self.log('system', 'Run completed', run_id=run_id, kind='run_end')
                self.busy=False
    def execute_nodes(self, ids, *, run_id=None):
        with tempfile.TemporaryDirectory(dir=self.meta) as temp:
            jobs=[]
            records={}
            for i in ids:
                n=self.model.instances[i]
                d=self.model.definitions[n.function]
                filename=Path(temp)/(i+'.pkl')
                context={'ports': [], 'buffer': OutputBuffer(), 'inner': {}, 'group_inputs': [], 'checkpoint': {}, 'started': time.time(), 'filename': filename}
                records[i]=context
                with self.lock:
                    self.invalidate(self.model.descendants({i}))
                    self.state[i]={'status': 'running', 'ports': [], 'outputs': [], 'inner': {}}
                    self.log(i, 'Started', run_id=run_id, kind='node_start')
                def event(e, i=i, ctx=context):
                    kind, c=e['kind'], e['content']
                    with self.lock:
                        if self.widgets.event(kind, c, i, e.get('buffers', ())):
                            return
                        if kind == 'stream':
                            self.log(i, c.get('text', ''), run_id=run_id, kind='stdout')
                        elif kind == 'error':
                            self.log(i, c.get('ename', '')+': '+c.get('evalue', ''), run_id=run_id, kind='stderr')
                        data=c.get('data', {})
                        custom=data.get('application/vnd.graphimo.result+json')
                        inner=data.get('application/vnd.graphimo.inner+json')
                        group_inputs=data.get('application/vnd.graphimo.group-inputs+json')
                        if group_inputs:
                            ctx['group_inputs']=group_inputs.get('ports', [])
                        elif custom:
                            ctx['ports']=custom.get('ports', [])
                            ctx['checkpoint']=custom.get('checkpoint', {})
                        elif inner:
                            scope=ctx['inner']
                            for part in inner['path'][: -1]:
                                scope=scope.setdefault(part, {'status': 'running'}).setdefault('inner', {})
                            scope.setdefault(inner['path'][-1], {}).update({k: v for k, v in inner.items() if k != 'path'})
                        else:
                            ctx['buffer'].event(kind, c)
                        self.state[i].update(ports=copy.deepcopy(ctx['ports']), outputs=copy.deepcopy(ctx['buffer'].items), inner=copy.deepcopy(ctx['inner']), group_inputs=copy.deepcopy(ctx['group_inputs']))
                code=f'__g_run(__g_ns, __g_results, {n.variable!r}, {n.function!r}, {n.bindings!r}, {len(d.outputs)}, {str(filename)!r}, {self.snapshot_limit})'
                jobs.append((i, code, event))
            outcomes=self.kernel.execute_batch(jobs)
            if not self.kernel.client:
                with self.lock:
                    self.clear_kernel()
                    self.invalidate(self.state)
            for i, _, _ in jobs:
                ctx=records[i]
                checkpoint=ctx['checkpoint']
                filename=ctx['filename']
                try:
                    if outcomes.get(i):
                        raise GraphError(outcomes[i])
                    if not self.kernel.client:
                        raise GraphError('Kernel lost')
                    if self.cancelled:
                        raise GraphError('Interrupted')
                    artifact=None
                    if checkpoint.get('saved') and filename.is_file():
                        artifact=self.store.put_file(filename, kind=checkpoint.get('kind', 'python-checkpoint'), metadata={'instance_id': i}).artifact_id
                    output_path=Path(temp)/(i+'.outputs.json')
                    output_path.write_text(json.dumps(ctx['buffer'].items, ensure_ascii=False, allow_nan=False))
                    output_artifact=self.store.put_file(output_path, kind='run-output', metadata={'instance_id': i}).artifact_id
                    record={'output_artifact': output_artifact, 'id': uuid.uuid4().hex, 'at': time.time(), 'seconds': time.time()-ctx['started'], 'artifact': artifact, 'restorable': bool(artifact), 'reason': checkpoint.get('reason'), 'ports': ctx['ports'], 'signature': self.signature(i), 'parents': {p: self.state[p].get('version') for p in self.model.deps()[i]}, 'arity': len(self.model.definitions[self.model.instances[i].function].outputs)}
                    with self.lock:
                        self.history.setdefault(i, []).append(record)
                        self.persist('history.json', self.history)
                        self.state[i].update(status='valid', version=record['id'], seconds=record['seconds'])
                        self.log(i, f"Completed in {record['seconds']:.2f}s", run_id=run_id, kind='node_end')
                except Exception as e:
                    with self.lock:
                        self.state[i].update(status='error', reason=str(e))
                        self.log(i, e, run_id=run_id, kind='node_error')
    def signature(self, i):
        return self.hash(self.model.preamble+repr(self.model.definitions[self.model.instances[i].function])+repr(self.model.instances[i]))
    def restore(self, i, version):
        with self.lock:
            self.check_idle()
            self.check_disk()
            rec=next((h for h in self.history.get(i, []) if h['id'] == version), None)
            if not rec or not rec['artifact']:
                raise GraphError('Snapshot unavailable')
            if rec.get('arity', len(rec.get('ports', []))) != len(self.model.definitions[self.model.instances[i].function].outputs):
                raise GraphError('Snapshot output arity differs from current node')
            if i in self.model.blocked():
                raise GraphError('Node is blocked')
            self.busy=True
        try:
            self.ensure_loaded()
            n=self.model.instances[i]
            with tempfile.TemporaryDirectory(dir=self.meta) as temp:
                p=Path(temp)/'result.pkl'
                self.store.materialize(self.store.get(rec['artifact']), p)
                self.kernel.execute(f'__g_restore(__g_results, {n.variable!r}, {str(p)!r})')
                outputs=[]
                if rec.get('output_artifact'):
                    op=Path(temp)/'outputs.json'
                    self.store.materialize(self.store.get(rec['output_artifact']), op)
                    outputs=json.loads(op.read_text())
                    for o in outputs:
                        if 'application/vnd.jupyter.widget-view+json' in o:
                            o.pop('application/vnd.jupyter.widget-view+json')
                            o['text/plain']='Historical widget — rerun the node to reconnect.'
            with self.lock:
                self.invalidate(self.model.descendants({i}))
                parents_match=all(self.state[p].get('status') == 'valid' and self.state[p].get('version') == v for p, v in rec.get('parents', {}).items())
                # Explicit restore selects historical output even if parent versions differ.
                self.state[i]={'status': 'valid', 'ports': rec['ports'], 'outputs': outputs, 'version': version, 'restored': True, 'historical': not parents_match or rec['signature'] != self.signature(i)}
        finally:
            with self.lock:
                self.busy=False
    def snapshot_preview(self, i, version):
        with self.lock:
            records = self.history.get(i, [])
            rec = next((h for h in records if h.get('id') == version), None)
            if not rec or not rec.get('output_artifact'):
                raise GraphError('Snapshot output unavailable')
            ref = self.store.get(rec['output_artifact'])
            if int(ref.manifest.get('size', 0)) > 4 * 1024 * 1024:
                raise GraphError('Snapshot preview exceeds 4 MiB; restore it to inspect the output')
            outputs = json.loads(self.store.read_bytes(ref))
            if not isinstance(outputs, list):
                raise GraphError('Snapshot output is malformed')
            return {
                'id': rec['id'],
                'at': rec.get('at'),
                'seconds': rec.get('seconds'),
                'restorable': bool(rec.get('restorable')),
                'ports': copy.deepcopy(rec.get('ports', [])),
                'outputs': outputs,
            }
    def interrupt(self):
        with self.lock:
            self.cancelled=True
        self.kernel.interrupt()
    def reset(self):
        with self.lock:
            self.check_idle()
            self.clear_kernel()
            self.invalidate(self.state)
    def close(self):
        if self.busy:
            self.interrupt()
        if self.worker:
            self.worker.join(timeout=3)
        self.kernel.close()
