"""Small scriptable client for the same API as the browser.

Example: with Graphimo running locally, GraphimoClient().state().
The client executes no code in a separate Python environment.
"""
from __future__ import annotations
import json, time
from urllib.request import Request, urlopen

class GraphimoClient:
    def __init__(self, base='http://127.0.0.1:8765'):
        self.base=base.rstrip('/')
        self.token=self._request('bootstrap')['token']
    def _request(self, path, data=None):
        headers={'Accept': 'application/json'}
        if hasattr(self, 'token'):
            headers['X-Graphimo-Token']=self.token
        raw=None if data is None else json.dumps(data).encode()
        if raw is not None:
            headers['Content-Type']='application/json'
        with urlopen(Request(self.base+'/api/'+path, data=raw, headers=headers), timeout=120) as r:
            return json.load(r)
    def state(self):
        return self._request('state')
    def edit(self, op, **args):
        return self._request('edit/'+op, args)
    def run(self, ident=None, force=False, parallel=False):
        return self._request('run', {'id': ident, 'force': force, 'parallel': parallel})
    def wait(self, timeout=600):
        deadline=time.monotonic()+timeout
        while time.monotonic() < deadline:
            state=self.state()
            if not state['busy']:
                return state
            time.sleep(.25)
        raise TimeoutError('Graphimo is still busy')
    def restore(self, ident, version):
        return self._request('restore', {'id': ident, 'version': version})
    def interrupt(self):
        return self._request('interrupt', {})
