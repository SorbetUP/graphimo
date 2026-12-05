"""Helpers executed inside the actual IPython kernel, never in the web server."""
from __future__ import annotations
import json
from pathlib import Path
import cloudpickle
from IPython.display import display

class LimitedWriter:
    def __init__(self, stream, limit):
        self.stream, self.limit, self.size=stream, limit, 0
    def write(self, data):
        self.size += len(data)
        if self.size > self.limit:
            raise ValueError('Snapshot size limit exceeded')
        return self.stream.write(data)


def checkpoint_kind(value):
    """Return a user-facing checkpoint type without importing models in the service."""
    try:
        import torch
        if isinstance(value, torch.nn.Module):
            return 'pytorch-checkpoint'
    except (ImportError, TypeError):
        pass
    return 'python-checkpoint'


def describe(value):
    info={'type': type(value).__name__}
    if type(value) in (str, int, float, bool, type(None)):
        info['text']=str(value)[: 4000]
    else:
        info['text']=type(value).__module__+'.'+type(value).__name__
    if hasattr(value, 'shape'):
        try:
            info['shape']=[int(n) for n in value.shape]
        except Exception:
            pass
    if hasattr(value, 'dtype'):
        try:
            info['dtype']=str(value.dtype)
        except Exception:
            pass
    # Give generic container outputs a useful, bounded preview without calling
    # repr() on arbitrary user objects. This is especially helpful for Group
    # ports, whose values are often dictionaries containing named results.
    if type(value) is dict:
        keys=[]
        for key in value:
            if type(key) in (str, int, float, bool):
                keys.append(str(key)[:48])
            if len(keys) == 4:
                break
        summary=f"dict · {len(value)} keys"
        if keys:
            summary += " · " + ", ".join(keys)
            if len(value) > len(keys):
                summary += ", …"
        info['summary']=summary[:180]
    elif type(value) in (list, tuple, set, frozenset):
        info['summary']=f"{type(value).__name__} · {len(value)} items"
    try:
        import pandas as pd
        if isinstance(value, (pd.DataFrame, pd.Series)):
            frame=value.to_frame() if isinstance(value, pd.Series) else value
            total_rows, total_cols=frame.shape
            frame=frame.iloc[: 1000,: 100]
            info['table']={'columns': [str(c) for c in frame.columns], 'total_rows': total_rows, 'total_columns': total_cols, 'rows': json.loads(frame.to_json(orient='values', date_format='iso', default_handler=str))}
    except Exception:
        pass
    return info


def describe_port(value):
    """Return a small, JSON-safe port summary without serializing rich values."""
    info={'type': type(value).__name__}
    if type(value) in (str, int, float, bool, type(None)):
        info['text']=str(value)[: 4000]
    else:
        info['text']=type(value).__module__+'.'+type(value).__name__
    try:
        info['shape']=[int(size) for size in value.shape]
    except Exception:
        pass
    try:
        info['dtype']=str(value.dtype)
    except Exception:
        pass
    if type(value) is dict:
        keys=[]
        for key in value:
            if type(key) in (str, int, float, bool):
                keys.append(str(key)[:48])
            if len(keys) == 4:
                break
        info['summary']=f"dict · {len(value)} keys" + (" · "+", ".join(keys) if keys else "")
    elif type(value) in (list, tuple, set, frozenset):
        info['summary']=f"{type(value).__name__} · {len(value)} items"
    return info


def run_call(ns, results, ident, function, bindings, output_count, snapshot_path, limit):
    import inspect
    from IPython import get_ipython
    # Keep previous successful result until a new result is fully validated.
    args={k: eval(compile(v, '<graphimo input>', 'eval'), ns, results) for k, v in bindings.items()}
    shell=get_ipython()
    publisher=shell.display_pub if shell is not None else None
    published=[]
    original_publish=getattr(publisher, 'publish', None)
    if original_publish:
        def capture_publish(*publish_args, **publish_kwargs):
            data=publish_kwargs.get('data', publish_args[0] if publish_args else None)
            if isinstance(data, dict):
                published.append(dict(data))
            return original_publish(*publish_args, **publish_kwargs)
        publisher.publish=capture_publish
    try:
        fn=ns[function]
        if getattr(fn, '__graphimo_output_count__', None) is not None:
            # Group boundary previews must include Python defaults as well as
            # explicit Graphimo bindings. The function call itself already
            # applies these defaults; mirror that resolved call at the UI
            # boundary without changing the execution arguments.
            bound=inspect.signature(fn).bind_partial(**args)
            bound.apply_defaults()
            display({'application/vnd.graphimo.group-inputs+json': {
                'ports': [
                    {'name': name, **describe_port(value)}
                    for name, value in bound.arguments.items()
                ],
            }}, raw=True)
        is_group=bool(getattr(fn, '__graphimo_is_group__', False))
        owner_token=None
        if is_group:
            # A Group rerun invalidates every runtime object captured from its
            # previous execution. These values remain inside the live kernel;
            # the service only ever receives the path used to look one up.
            _purge_nested_results(ident)
            owner_token=_runtime_owner.set(ident)
        try:
            value=fn(**args)
        except BaseException:
            if is_group:
                _purge_nested_results(ident)
            raise
        finally:
            if is_group:
                _runtime_owner.reset(owner_token)
    finally:
        if original_publish:
            publisher.publish=original_publish
    if inspect.isawaitable(value):
        # IPykernel already owns an asyncio loop. Async nodes require a separate
        # supported async execution path; fail explicitly in this alpha.
        if inspect.iscoroutine(value): value.close()
        raise TypeError('Async nodes are not supported in this runtime yet')
    if output_count > 1 and (not isinstance(value, tuple) or len(value) != output_count):
        raise ValueError(f'Expected tuple with {output_count} outputs')
    if output_count == 0 and value is not None:
        raise ValueError('Expected no returned output')
    # A rich return may be useful as an implicit preview (e.g. a Plotly
    # Figure returned from a node). Keep it separate from the port value and
    # suppress only an identical rich MIME representation already published
    # explicitly during this call.
    if value is not None and shell is not None:
        try:
            rich_bundle, rich_metadata=shell.display_formatter.format(value)
            rich_bundle={k: v for k, v in rich_bundle.items() if k != 'text/plain'}
            missing_bundle={}
            missing_metadata={}
            for mime, data in rich_bundle.items():
                is_duplicate=False
                for bundle in published:
                    if mime not in bundle:
                        continue
                    try:
                        equal=bundle[mime] == data
                        if isinstance(equal, bool) and equal:
                            is_duplicate=True
                            break
                    except Exception:
                        continue
                if not is_duplicate:
                    missing_bundle[mime]=data
                    if mime in rich_metadata:
                        missing_metadata[mime]=rich_metadata[mime]
            # Keep each rich representation once while preserving formats
            # not present in the explicit display emitted by the node.
            if missing_bundle:
                display(missing_bundle, raw=True, metadata=missing_metadata)
        except Exception:
            # Preview formatting must never turn a successful node call into
            # an execution failure; the value remains available through ports.
            pass
    info=[describe(v) for v in (value if output_count > 1 else [value] if output_count else [])]
    # snapshot before subsequent nodes can modify the result in place
    checkpoint={'saved': False, 'reason': 'disabled'}
    if limit:
        try:
            with open(snapshot_path, 'wb') as f:
                cloudpickle.dump(value, LimitedWriter(f, limit))
            checkpoint={'saved': True, 'kind': checkpoint_kind(value)}
        except Exception as e:
            Path(snapshot_path).unlink(missing_ok=True)
            checkpoint={'saved': False, 'reason': str(e)[: 500]}
    results[ident]=value
    display({'application/vnd.graphimo.result+json': {'ports': info, 'checkpoint': checkpoint}}, raw=True)



def restore(results, variable, filename):
    with open(filename, 'rb') as f:
        results[variable]=cloudpickle.load(f)

# Runtime-only instrumentation. The on-disk group functions remain standard Python.
from contextvars import ContextVar
_group_path=ContextVar('graphimo_group_path', default=())
_runtime_owner=ContextVar('graphimo_runtime_owner', default=None)
_NESTED_RESULT_PREFIX='__graphimo_nested__:'
_MAX_NESTED_PATH=32
_MAX_NESTED_RESULTS_PER_OWNER=2048
_MAX_NESTED_RESULTS_TOTAL=8192
_nested_results={}

def nested_result_key(path):
    """Return a non-Python-identifier key for a bounded nested runtime path."""
    if not isinstance(path, tuple) or not path or len(path) > _MAX_NESTED_PATH:
        return None
    if any(not isinstance(part, str) or not part or '/' in part for part in path):
        return None
    return _NESTED_RESULT_PREFIX + '/'.join(path)

def _purge_nested_results(owner):
    prefix=_NESTED_RESULT_PREFIX + owner + '/'
    for key in tuple(_nested_results):
        if key.startswith(prefix):
            del _nested_results[key]

def _store_nested_result(path, value):
    key=nested_result_key(path)
    if key is None:
        return False
    owner_prefix=_NESTED_RESULT_PREFIX + path[0] + '/'
    count=sum(1 for item in _nested_results if item.startswith(owner_prefix))
    if count >= _MAX_NESTED_RESULTS_PER_OWNER or (key not in _nested_results and len(_nested_results) >= _MAX_NESTED_RESULTS_TOTAL):
        return False
    _nested_results[key]=value
    return True

def nested_runtime_object(key):
    """Resolve an opaque runtime key inside the kernel, never in the service."""
    if not isinstance(key, str) or not key.startswith(_NESTED_RESULT_PREFIX) or len(key) > 512:
        raise KeyError('Invalid nested runtime reference')
    try:
        return _nested_results[key]
    except KeyError as exc:
        raise KeyError('Nested runtime reference expired; rerun its containing Group') from exc

def group_call(ident, fn, **kwargs):
    path=_group_path.get()+(ident,)
    token=_group_path.set(path)
    inputs=[{'name': name, **describe_port(value)} for name, value in kwargs.items()]
    display({'application/vnd.graphimo.inner+json': {'path': list(path), 'status': 'running', 'input_ports': inputs}}, raw=True)
    try:
        value=fn(**kwargs)
        # Keep the actual Python object in this kernel process. A bounded path
        # is the only handle exposed to the service; the object is never copied
        # or serialized to the HTTP server.
        owner=_runtime_owner.get()
        if owner and getattr(fn, '__graphimo_meta_scope__', None):
            _store_nested_result((owner, *path), value)
        # preserve the declared port count, including single tuple-valued outputs
        count=getattr(fn, '__graphimo_output_count__', None)
        parts=list(value) if count and count > 1 and isinstance(value, tuple) else [value] if value is not None else []
        display({'application/vnd.graphimo.inner+json': {'path': list(path), 'status': 'valid', 'ports': [describe(x) for x in parts]}}, raw=True)
        return value
    except BaseException as e:
        display({'application/vnd.graphimo.inner+json': {'path': list(path), 'status': 'error', 'reason': str(e)}}, raw=True)
        raise
    finally:
        _group_path.reset(token)

def instrument_groups(ns, root):
    import ast, sys, types
    from .groups import group_function, GroupSource
    from .source import contract
    root=Path(root).resolve()
    for module in list(sys.modules.values()):
        file=getattr(module, '__file__', None)
        if not file:
            continue
        try:
            path=Path(file).resolve()
        except Exception:
            continue
        if not path.is_relative_to(root) or path.suffix != '.py':
            continue
        try:
            text=path.read_text()
            fn=group_function(text)
        except (OSError, ValueError, SyntaxError, UnicodeError):
            continue
        if not fn:
            continue
        model=GroupSource(text, root).model
        by_var={n.variable: i for i, n in model.instances.items()}
        # Tag definitions for correct tuple port semantics.
        for name, d in model.definitions.items():
            obj=getattr(module, name, None)
            if callable(obj):
                try:
                    obj.__graphimo_output_count__=len(d.outputs)
                    if d.kind == 'meta' and isinstance(d.scope, str):
                        obj.__graphimo_meta_scope__=d.scope
                except Exception:
                    pass
        for stmt in fn.body:
            if isinstance(stmt, ast.Assign) and isinstance(stmt.targets[0], ast.Name) and stmt.targets[0].id in by_var and isinstance(stmt.value, ast.Call):
                call=stmt.value
                stmt.value=ast.copy_location(ast.Call(func=ast.Name(id='__graphimo_group_call', ctx=ast.Load()), args=[ast.Constant(by_var[stmt.targets[0].id]), call.func], keywords=call.keywords), call)
        module.__dict__['__graphimo_group_call']=group_call
        old=getattr(module, fn.name)
        exec(compile(ast.fix_missing_locations(ast.Module(body=[fn], type_ignores=[])), str(path), 'exec'), module.__dict__)
        new=getattr(module, fn.name)
        new.__graphimo_output_count__=len(contract(text, fn).outputs)
        new.__graphimo_is_group__=True
        # Update existing aliases in other local modules and the project namespace.
        for space in [ns]+[m.__dict__ for m in list(sys.modules.values()) if isinstance(m, types.ModuleType) and getattr(m, '__file__', None) and str(getattr(m, '__file__', '')).startswith(str(root))]:
            for k, v in list(space.items()):
                if v is old:
                    space[k]=new
