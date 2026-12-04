"""Bounded notebook output model. MIME bundles keep their standard representations."""
from __future__ import annotations
import json, copy

MIME_TYPES={'text/plain', 'text/html', 'text/markdown', 'text/latex', 'image/png', 'image/jpeg', 'image/gif', 'image/svg+xml', 'application/json', 'application/vnd.plotly.v1+json', 'application/vnd.vega.v5+json', 'application/vnd.vegalite.v4+json', 'application/vnd.vegalite.v5+json', 'application/vnd.jupyter.widget-view+json', 'application/vnd.graphimo.table+json', 'application/javascript', 'text/javascript', 'application/pdf', 'audio/wav', 'audio/mpeg', 'video/mp4'}
MAX_BUNDLE=8*1024*1024
MAX_OUTPUTS=100

def clean_json(v):
    # json standard: non-finite float values are represented as null.
    if isinstance(v, float):
        import math
        if not math.isfinite(v):
            return None
    if isinstance(v, dict):
        return {str(k): clean_json(x) for k, x in v.items()}
    if isinstance(v, (tuple, list)):
        return [clean_json(x) for x in v]
    if v is None or isinstance(v, (str, bool, int, float)):
        return v
    return str(v)

class OutputBuffer:
    def __init__(self):
        self.items=[]
        self.wait_clear=False
    def _before(self):
        if self.wait_clear:
            self.items.clear()
            self.wait_clear=False
    def event(self, kind, c):
        if kind == 'clear_output':
            if c.get('wait'):
                self.wait_clear=True
            else:
                self.items.clear()
                self.wait_clear=False
            return
        self._before()
        if kind == 'stream':
            name=c.get('name', 'stdout')
            text=str(c.get('text', ''))
            if self.items and self.items[-1].get('_stream') == name:
                self.items[-1]['text/plain']=(self.items[-1]['text/plain']+text)[-24000:]
                return
            item={'text/plain': text[-24000:], '_stream': name}
        elif kind == 'error':
            item={'text/plain': '\n'.join(c.get('traceback', []))[-32000:] or c.get('evalue', ''), '_error': True}
        elif kind in ('display_data', 'execute_result', 'update_display_data'):
            data=c.get('data', {})
            item={k: clean_json(v) for k, v in data.items() if k in MIME_TYPES}
            if not item:
                item={'text/plain': 'Unsupported MIME types: '+', '.join(data)}
            if 'text/markdown' in item and len(item['text/markdown']) < 256000:
                try:
                    from markdown_it import MarkdownIt
                    item['_markdown_html']=MarkdownIt('commonmark', {'html': False}).enable('table').render(item['text/markdown'])
                except Exception:
                    pass
            if 'text/latex' in item and 'image/png' not in item and len(item['text/latex']) < 2000:
                try:
                    from matplotlib.mathtext import math_to_image
                    from io import BytesIO
                    from base64 import b64encode
                    latex=item['text/latex'].strip().replace('$$', '$')
                    stream=BytesIO()
                    math_to_image(latex if latex.startswith('$') else '$'+latex+'$', stream, format='png', dpi=150)
                    item['image/png']=b64encode(stream.getvalue()).decode()
                except Exception:
                    pass
            if not any(k.startswith('image/') for k in item):
                for key in ('application/vnd.vega.v5+json', 'application/vnd.vegalite.v4+json', 'application/vnd.vegalite.v5+json'):
                    if key in item:
                        try:
                            import vl_convert as vlc
                            from base64 import b64encode
                            image=vlc.vega_to_png(item[key]) if 'vega.v' in key else vlc.vegalite_to_png(item[key])
                            item['image/png']=b64encode(image).decode()
                        except Exception:
                            pass
                        break
            did=c.get('transient', {}).get('display_id')
            if did:
                item['_display_id']=did
            if kind == 'update_display_data' and did:
                for i, old in enumerate(self.items):
                    if old.get('_display_id') == did:
                        self.items[i]=item
                self.bound()
                return
        else:
            return
        self.items.append(item)
        self.bound()
    def bound(self):
        # A large payload is explicit; never silently drop every subsequent output.
        for i, item in enumerate(self.items):
            if len(json.dumps(item, ensure_ascii=False)) > MAX_BUNDLE:
                self.items[i]={'text/plain': 'Notebook output exceeds 8 MiB rendering limit.', '_truncated': True, **({'_display_id': item['_display_id']} if '_display_id' in item else {})}
        if len(self.items) > MAX_OUTPUTS:
            self.items[:]=self.items[-MAX_OUTPUTS:]
        while len(self.items) > 1 and sum(len(json.dumps(x, ensure_ascii=False)) for x in self.items) > MAX_BUNDLE:
            self.items.pop(0)

# Binary Jupyter buffers stay outside JSON on the wire, and use base64 only
# at the local HTTP boundary. The reserved metadata keys never reach Python traits.
import base64
MAX_WIDGET_BYTES = 8 * 1024 * 1024

def decode_buffers(values):
    if not isinstance(values, list) or len(values) > 128:
        raise ValueError('Invalid widget buffers')
    if any(not isinstance(v, str) for v in values) or sum(map(len, values)) > MAX_WIDGET_BYTES*4//3+512:
        raise ValueError('Widget buffers too large')
    result=[base64.b64decode(v, validate=True) for v in values]
    if sum(map(len, result)) > MAX_WIDGET_BYTES:
        raise ValueError('Widget buffers too large')
    return result

def encode_buffers(values):
    if sum(len(v) for v in values) > MAX_WIDGET_BYTES:
        raise ValueError('Widget buffers too large')
    return [base64.b64encode(bytes(v)).decode('ascii') for v in values]

def with_buffers(state, paths, buffers):
    if not isinstance(paths, list) or len(paths) != len(buffers):
        raise ValueError('Invalid widget buffer paths')
    result=copy.deepcopy(state)
    for path, buf in zip(paths, buffers):
        if not isinstance(path, list) or not path or len(path) > 32:
            raise ValueError('Invalid widget buffer path')
        target=result
        for key in path[: -1]:
            target=target[key]
        if not isinstance(target, (dict, list)):
            raise ValueError('Invalid widget buffer target')
        target[path[-1]]={'_graphimo_binary': buf}
    return result

class Widgets:
    """Standard Jupyter comm state and bounded custom-message event journal."""
    def __init__(self):
        self.models={}
        self.owners={}
        self.sequence=0
    def clear(self):
        self.models.clear()
        self.owners.clear()
    def discard_owner(self, owner):
        for cid in list(self.owners):
            if self.owners[cid] == owner:
                self.owners.pop(cid)
                self.models.pop(cid, None)
    def event(self, kind, content, owner=None, buffers=()):
        cid=content.get('comm_id')
        data=content.get('data', {})
        if not cid:
            return False
        if kind == 'comm_open' and content.get('target_name') == 'jupyter.widget':
            if len(self.models) >= 500:
                return True
            self.models[cid]={}
            self.owners[cid]=owner
        elif cid not in self.models:
            return False
        if kind == 'comm_close':
            self.models.pop(cid, None)
            self.owners.pop(cid, None)
            return True
        try:
            if kind == 'comm_open' or (kind == 'comm_msg' and data.get('method') in ('update', 'echo_update')):
                state=with_buffers(clean_json(data.get('state', {})), data.get('buffer_paths', []), encode_buffers(buffers))
                state={k: v for k, v in state.items() if not k.startswith('_graphimo_')}
                merged={**self.models[cid], **state}
                if len(json.dumps(merged)) > MAX_WIDGET_BYTES:
                    raise ValueError('Widget state exceeds 8 MiB')
                self.models[cid]=merged
            elif kind == 'comm_msg' and data.get('method') == 'custom':
                self.sequence += 1
                events=self.models[cid].setdefault('_graphimo_events', [])
                event={'seq': self.sequence, 'content': clean_json(data.get('content', {})), 'buffers': encode_buffers(buffers)}
                if len(json.dumps(event)) > MAX_WIDGET_BYTES:
                    raise ValueError('Widget message exceeds 8 MiB')
                events.append(event)
                while len(events) > 32 or len(json.dumps(events)) > MAX_WIDGET_BYTES:
                    events.pop(0)
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            self.models[cid]['_graphimo_error']=str(exc)
        return True
    def visible_ids(self, outputs):
        """Follow widget-view MIME bundles and model references, including nested views."""
        seen=set()
        queue=[outputs]
        while queue:
            value=queue.pop()
            if isinstance(value, dict):
                view=value.get('application/vnd.jupyter.widget-view+json')
                if isinstance(view, dict):
                    queue.append('IPY_MODEL_'+str(view.get('model_id', '')))
                queue.extend(v for k, v in value.items() if not k.startswith('_graphimo_'))
            elif isinstance(value, list):
                queue.extend(value)
            elif isinstance(value, str) and value.startswith('IPY_MODEL_'):
                cid=value[10:]
                if cid in self.models and cid not in seen:
                    seen.add(cid)
                    queue.append(self.models[cid])
        return seen
    def snapshot(self):
        return copy.deepcopy(self.models)
