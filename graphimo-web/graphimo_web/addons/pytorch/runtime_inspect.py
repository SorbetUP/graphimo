"""Inspection of the live model inside the shared IPykernel, not a second model."""
from IPython.display import display

def inspect_model(model, shape, dtype='float32', use_torchlens=False):
    import torch
    shape=tuple(shape)
    if not shape or len(shape) > 8 or any(type(n) is not int or n < 1 for n in shape):
        raise ValueError('Positive input dimensions required')
    import math
    if math.prod(shape) > 5_000_000:
        raise ValueError('Inspection input exceeds 5 million elements')
    param=next(model.parameters(), None)
    device=param.device if param is not None else torch.device('cpu')
    dt={'float32': torch.float32, 'float64': torch.float64, 'int64': torch.int64, 'float16': torch.float16, 'bfloat16': torch.bfloat16}.get(dtype)
    if dt is None:
        raise ValueError('Unsupported input dtype')
    if dt.is_floating_point and param is not None and param.dtype.is_floating_point:
        dt=param.dtype
    x=torch.zeros(shape, dtype=dt, device=device)
    def summary(v):
        if isinstance(v, torch.Tensor):
            return {'shape': list(v.shape), 'dtype': str(v.dtype), 'device': str(v.device), 'requires_grad': v.requires_grad}
        if isinstance(v, dict):
            return {str(k): summary(w) for k, w in v.items()}
        if isinstance(v, (tuple, list)):
            return [summary(w) for w in v]
        return {'type': type(v).__name__}
    rows=[]
    hooks=[]
    training=[(m, m.training) for m in model.modules()]
    def capture(name):
        def hook(m, args, value):
            if len(rows) < 1000:
                rows.append({'name': name, 'type': type(m).__name__, 'input': summary(args), 'output': summary(value)})
        return hook
    try:
        model.eval()
        for name, m in model.named_modules():
            if name and not list(m.children()):
                hooks.append(m.register_forward_hook(capture(name)))
        with torch.no_grad():
            output=model(x)
    finally:
        for hook in hooks:
            hook.remove()
        for m, flag in training:
            m.training=flag
    result={'engine': 'PyTorch forward hooks', 'parameters': sum(p.numel() for p in model.parameters()), 'trainable': sum(p.numel() for p in model.parameters() if p.requires_grad), 'input': summary(x), 'output': summary(output), 'layers': rows}
    if use_torchlens:
        try:
            import torchlens
            model.eval()
            with torch.no_grad():
                if hasattr(torchlens, 'trace'):
                    trace=torchlens.trace(model, (x,), None)
                elif hasattr(torchlens, 'log_forward_pass'):
                    trace=torchlens.log_forward_pass(model, x, layers_to_save='none')
                else:
                    raise RuntimeError('No supported TorchLens tracing API')
            result['torchlens']={'status': 'ok', 'summary': str(trace)[: 30000], 'version': getattr(torchlens, '__version__', 'unknown')}
        except Exception as e:
            result['torchlens']={'status': 'unavailable', 'reason': str(e)}
        finally:
            for m, flag in training:
                m.training=flag
    display({'application/vnd.graphimo.inspect+json': result}, raw=True)
