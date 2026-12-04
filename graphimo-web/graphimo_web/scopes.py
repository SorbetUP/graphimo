from __future__ import annotations
import uuid
from pathlib import Path
from .groups import GroupSource, new_group_source, GROUP_IN, GROUP_OUT
from .source import GraphError
from .project import atomic_text, position, dimension

class ScopeManager:
    def __init__(self, project):
        self.p=project
    def get(self, scope):
        path=(self.p.root/scope).resolve()
        if not path.is_relative_to(self.p.root) or path.suffix != '.py' or not path.is_file():
            raise GraphError('Invalid group scope')
        return path, GroupSource(path.read_text(), self.p.root)
    def create(self, name, parent=None):
        p=self.p
        p.check_idle()
        p.check_disk()
        if not name.isidentifier() or name.startswith('_'):
            raise GraphError('Invalid group name')
        folder=p.root/'groups'
        folder.mkdir(exist_ok=True)
        (folder/'__init__.py').touch(exist_ok=True)
        stem=f'{name}_{uuid.uuid4().hex[:6]}'
        path=folder/(stem+'.py')
        atomic_text(path, new_group_source(name))
        if parent:
            parent_path, g=self.get(parent)
            prefix=f'# graphimo:node\nfrom groups.{stem} import {name}\n\n'
            lines=g.source.splitlines(keepends=True)
            at=g.fn.lineno-2
            lines.insert(at, prefix)
            new=GroupSource(''.join(lines), p.root)
            ident=new.model.add(name)
            self.save(parent_path, new)
        else:
            p.add_import('groups.'+stem, name)
            ident=p.edit('add', {'function': name})['id']
        return {'scope': str(path.relative_to(p.root)), 'instance': ident}
    def save(self, path, g):
        source=g.render()
        GroupSource(source, self.p.root)
        previous=path.read_text()
        atomic_text(path, source)
        try:
            self.p.reload()
        except Exception:
            atomic_text(path, previous)
            self.p.reload()
            raise
    def view(self, scope, owner=None):
        path, g=self.get(scope)
        layouts=self.p.read_json('group_layout.json', {})
        root=self.p.view()
        # Owner is the outer root instance. Nested groups are addressed by call-site path.
        owner_parts=(owner or '').split('/'); runtime=self.p.state.get(owner_parts[0], {}).get('inner', {})
        for part in owner_parts[1:]:
            runtime=runtime.get(part, {}).get('inner', {})
        return {**g.view(layouts.get(scope, {}), runtime), 'scope': scope, 'owner': owner, 'busy': root['busy'], 'notice': root['notice'], 'logs': root['logs'], 'revision': root['revision'], 'widgets': root.get('widgets', {})}
    def edit(self, scope, op, data):
        p=self.p
        p.check_idle()
        p.check_disk()
        path, g=self.get(scope)
        if op == 'add':
            x, y = position(data.get('x', 80), data.get('y', 80))
        new=g.edit(op, data)
        self.save(path, new)
        result=getattr(new, 'result', {})
        if op == 'add':
            self.layout(scope, result['id'], x, y)
        return result
    def layout(self, scope, ident, x, y, width=None, height=None):
        _, g=self.get(scope)
        if ident not in g.model.instances and ident not in (GROUP_IN, GROUP_OUT):
            raise GraphError('Invalid group position')
        x, y = position(x, y)
        values=self.p.read_json('group_layout.json', {})
        previous=values.setdefault(scope, {}).get(ident, {})
        item={'x': x, 'y': y}
        if width is not None: item['width']=dimension(width, 'width', 260, 1600)
        elif 'width' in previous: item['width']=previous['width']
        if height is not None: item['height']=dimension(height, 'height', 150, 1600)
        elif 'height' in previous: item['height']=previous['height']
        values[scope][ident]=item
        self.p.persist('group_layout.json', values)
