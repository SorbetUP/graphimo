"""Generic addon registry, opaque revisioned sidecars, materialized Python modules."""
from __future__ import annotations
import importlib, importlib.metadata, json, re, uuid, copy
from pathlib import Path
from .source import GraphError
from .project import atomic_text, position

class ExtensionManager:
    def __init__(self, project):
        self.project=project
        self.dir=project.meta/'metablocks'
        self.dir.mkdir(exist_ok=True)
        self.plugins={}
        self.history={}
        self.errors={}
        for ep in importlib.metadata.entry_points(group='graphimo_web.metablocks'):
            try:
                d=ep.load()
                self.plugins[d.id]=d
            except Exception as e:
                self.errors[ep.name]=str(e)
        # Source checkouts can discover bundled addon manifests too, without domain-specific core code.
        for manifest in (Path(__file__).parent/'addons').glob('*/manifest.json'):
            try:
                info=json.loads(manifest.read_text())
                module, attr=info['entrypoint'].split(':')
                d=getattr(importlib.import_module(module), attr)
                self.plugins.setdefault(d.id, d)
            except Exception as e:
                self.errors[manifest.parent.name]=str(e)
    def catalog(self):
        return [{'id': d.id, 'title': d.title, 'templates': d.templates} for d in self.plugins.values()]
    def path(self, ident):
        if not re.fullmatch('[a-f0-9]{12}', ident):
            raise GraphError('Invalid MetaBlock ID')
        return self.dir/(ident+'.json')
    def load(self, ident):
        try:
            return json.loads(self.path(ident).read_text())
        except FileNotFoundError:
            raise GraphError('Unknown MetaBlock')
    def save(self, r):
        data=json.dumps(r, allow_nan=False, indent=2)
        if len(data.encode()) > 8*1024*1024:
            raise GraphError('MetaBlock state exceeds 8 MiB')
        atomic_text(self.path(r['id']), data)
    def revision(self, state):
        return self.project.hash(json.dumps(state, sort_keys=True, allow_nan=False))
    def plugin(self, r):
        if r['dialect'] not in self.plugins:
            raise GraphError('Addon unavailable; original state preserved')
        return self.plugins[r['dialect']]
    def module_path(self, r):
        return self.project.root/'graphimo_models'/(r['function']+'.py')
    def materialize(self, r):
        text=self.plugin(r).materialize(r['state'], r['function'])
        compile(text, str(self.module_path(r)), 'exec')
        folder=self.module_path(r).parent
        folder.mkdir(exist_ok=True)
        (folder/'__init__.py').touch(exist_ok=True)
        atomic_text(self.module_path(r), text)
        r['materialized']=self.revision(r['state'])
        self.save(r)
    def create(self, dialect, name, options, parent=None):
        p=self.project
        p.check_idle()
        p.check_disk()
        if dialect not in self.plugins:
            raise GraphError('Unknown addon')
        if not name.isidentifier() or name.startswith('_'):
            raise GraphError('Use a valid Python identifier for the model name')
        ident=uuid.uuid4().hex[: 12]
        fn=f'build_{name}_{ident[:6]}'
        state=self.plugins[dialect].create(ident, name, options)
        r={'id': ident, 'dialect': dialect, 'name': name, 'function': fn, 'state': state, 'materialized': None}
        self.materialize(r)
        if parent:
            from .scopes import ScopeManager
            from .groups import GroupSource
            sm=ScopeManager(p)
            path, g=sm.get(parent)
            lines=g.source.splitlines(keepends=True)
            lines.insert(g.fn.lineno-2,f'# graphimo:node\nfrom graphimo_models.{fn} import {fn}\n\n')
            new=GroupSource(''.join(lines), p.root)
            instance=new.model.add(fn)
            sm.save(path, new)
        else:
            p.add_import(f'graphimo_models.{fn}', fn)
            instance=p.edit('add', {'function': fn, 'x': 80, 'y': 80})['id']
        return {'id': ident, 'instance': instance}
    def view(self, ident, scope='forward'):
        r=self.load(ident)
        revision=self.revision(r['state'])
        if r['dialect'] not in self.plugins:
            return {'id': ident, 'unavailable': True, 'name': r['name'], 'state': r['state'], 'revision': revision}
        view=self.plugin(r).project(r['state'], scope)
        return {**view, 'id': ident, 'revision': revision, 'materialized': r['materialized'] == revision, 'function': r['function'], 'can_undo': bool(self.history.get(ident, {}).get('undo')), 'can_redo': bool(self.history.get(ident, {}).get('redo')), 'layout': self.project.read_json('meta_layout.json', {}).get(ident, {}).get(scope, {})}
    def edit(self, ident, action, data):
        p=self.project
        p.check_idle()
        p.check_disk()
        r=self.load(ident)
        plugin=self.plugin(r)
        if data.get('revision') and data['revision'] != self.revision(r['state']):
            raise GraphError('MetaBlock changed; reopen before editing')
        history=self.history.setdefault(ident, {'undo': [], 'redo': []})
        if action == 'apply':
            next_state=plugin.apply(copy.deepcopy(r['state']), data['intent'])
            history['undo'].append(r['state'])
            history['undo']=history['undo'][-50:]
            history['redo'].clear()
            r['state']=next_state
            self.save(r)
        elif action in ('undo', 'redo'):
            if not history[action]:
                raise GraphError('Nothing to '+action)
            other='redo' if action == 'undo' else 'undo'
            history[other].append(r['state'])
            r['state']=history[action].pop()
            self.save(r)
        elif action == 'materialize':
            self.materialize(r)
            p.reload()
        else:
            raise GraphError('Unknown MetaBlock action')
        return self.view(ident, data.get('scope', 'forward'))

    def layout(self, ident, scope, element, x, y):
        self.load(ident)
        x, y = position(x, y)
        values=self.project.read_json('meta_layout.json', {})
        values.setdefault(ident, {}).setdefault(scope, {})[element]={'x': x, 'y': y}
        self.project.persist('meta_layout.json', values)

    def _nested_inspection_target(self, ident, reference):
        """Validate a nested MetaBlock path and return its kernel-only result key."""
        p=self.project
        if not isinstance(reference, dict) or reference.get('kind') != 'nested':
            raise GraphError('Invalid nested runtime reference')
        owner=reference.get('owner')
        groups=reference.get('groups')
        instance=reference.get('instance')
        scope=reference.get('scope')
        if (not isinstance(owner, str) or '/' in owner or not isinstance(groups, list)
                or len(groups) > 30 or any(not isinstance(x, str) or not x or '/' in x for x in groups)
                or not isinstance(instance, str) or not instance or '/' in instance
                or not isinstance(scope, str)):
            raise GraphError('Invalid nested runtime reference')

        root_node=p.model.instances.get(owner)
        root_definition=p.model.definitions.get(root_node.function) if root_node else None
        if not root_definition or root_definition.kind != 'group' or not root_definition.scope:
            raise GraphError('Nested inspection must start at a root Group instance')
        root_state=p.state.get(owner, {})
        if root_state.get('status') != 'valid':
            raise GraphError('Run the containing Group before inspecting its MetaBlock')

        from .scopes import ScopeManager
        scopes=ScopeManager(p)
        current_scope=root_definition.scope
        runtime=root_state.get('inner', {})
        for group_id in groups:
            _, parent_group=scopes.get(current_scope)
            nested_node=parent_group.model.instances.get(group_id)
            nested_definition=parent_group.model.definitions.get(nested_node.function) if nested_node else None
            if not nested_definition or nested_definition.kind != 'group' or not nested_definition.scope:
                raise GraphError('Nested runtime path does not traverse a Group instance')
            runtime_group=runtime.get(group_id, {})
            if runtime_group.get('status') != 'valid':
                raise GraphError('Nested Group runtime is stale; rerun its owner')
            runtime=runtime_group.get('inner', {})
            current_scope=nested_definition.scope

        requested_path, current_group=scopes.get(scope)
        expected_path=(p.root/current_scope).resolve()
        if requested_path != expected_path:
            raise GraphError('Nested runtime scope does not match the Group path')
        meta_node=current_group.model.instances.get(instance)
        meta_definition=current_group.model.definitions.get(meta_node.function) if meta_node else None
        if not meta_definition or meta_definition.kind != 'meta' or meta_definition.scope != ident:
            raise GraphError('Nested instance is not this MetaBlock')
        if runtime.get(instance, {}).get('status') != 'valid':
            raise GraphError('MetaBlock runtime is stale; rerun its containing Group')

        # run_call receives the generated Python variable name as its ident;
        # map the validated root cell ID to that runtime-only owner component.
        path_parts=[root_node.variable, *groups, instance]
        if len(path_parts) > 32 or any(not isinstance(part, str) or not part or '/' in part for part in path_parts):
            raise GraphError('Nested runtime path exceeds the supported limit')
        key='__graphimo_nested__:' + '/'.join(path_parts)
        if len(key) > 512:
            raise GraphError('Nested runtime path exceeds the supported limit')
        return key

    def inspect(self, ident, instance, options):
        p=self.project
        with p.lock:
            p.reconcile_kernel()
            p.check_idle()
            p.check_disk()
            r=self.load(ident)
            plugin=self.plugin(r)
            nested_key=None
            if isinstance(instance, str):
                if instance not in p.model.instances or p.model.definitions[p.model.instances[instance].function].scope != ident:
                    raise GraphError('Select a root instance of this MetaBlock')
                if p.state[instance]['status'] != 'valid':
                    raise GraphError('Run the model block first')
                variable=p.model.instances[instance].variable
            else:
                nested_key=self._nested_inspection_target(ident, instance)
                variable='__graphimo_nested_inspect__:' + uuid.uuid4().hex
            if r.get('materialized') != self.revision(r['state']):
                raise GraphError('MetaBlock source is stale; materialize and rerun it before inspection')
            if not hasattr(plugin, 'inspection_code'):
                raise GraphError('This addon does not provide runtime inspection')
            code=plugin.inspection_code(variable, options, r['state'])
            if nested_key is not None:
                indented='\n'.join('    '+line for line in code.splitlines())
                code=(
                    'from graphimo_web.kernel_support import nested_runtime_object as __g_nested_runtime_object\n'
                    'try:\n'
                    f'    __g_results[{variable!r}] = __g_nested_runtime_object({nested_key!r})\n'
                    f'{indented}\n'
                    'finally:\n'
                    f'    __g_results.pop({variable!r}, None)\n'
                )
            p.busy=True
        try:
            events=p.kernel.execute(code, timeout=120)
            for e in events:
                result=e['content'].get('data', {}).get('application/vnd.graphimo.inspect+json')
                if result is not None:
                    return result
            raise GraphError('Addon returned no inspection result')
        finally:
            with p.lock:
                p.busy=False
