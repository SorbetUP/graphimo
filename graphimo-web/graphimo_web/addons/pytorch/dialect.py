"""Domain-specific addon; core treats its state and projections as opaque."""
from dataclasses import replace
from types import SimpleNamespace
from .intents import _create_state, _apply_graph_intent, _set_model_parameter
from .schema import state_from_dict, state_to_dict, MethodGraph, MethodOutput, Endpoint, graph_revision
from .workbench_projection import project_model
from .compiler import _generate_source, _resolved_values, _class_name
from .shapes import infer_model_shapes
import uuid

class Dialect:
    id='pytorch.model'
    title='PyTorch model'
    templates=['multihead_mlp', 'self_attention', 'llama_decoder_layer', 'llama_causal_lm_small']
    def create(self, ident, name, options):
        return _create_state({**options, 'name': name}, SimpleNamespace(current_metablock_id=ident))
    def project(self, state, scope):
        return project_model(state_from_dict(state), scope)
    def apply(self, state, intent):
        s=state_from_dict(state)
        t=intent.get('type')
        if t == 'set_model_parameter':
            return _set_model_parameter(s, intent)
        if t == 'set_output':
            name=intent.get('scope', 'forward').removeprefix('method:')
            methods=[]
            for m in s.entrypoints:
                if m.name == name:
                    outs=[o for o in m.outputs if o.name != intent['name']]
                    outs.append(MethodOutput(intent['name'], Endpoint(intent['element_id'], intent['port'])))
                    m=replace(m, outputs=tuple(outs))
                methods.append(m)
            return state_to_dict(replace(s, entrypoints=tuple(methods)))
        return state_to_dict(_apply_graph_intent(s, intent))
    def inspection_code(self, variable, options, state):
        shape=options.get('shape', [2, 4])
        dtype=options.get('dtype', 'float32')
        use=bool(options.get('torchlens'))
        return f'from graphimo_web.addons.pytorch.runtime_inspect import inspect_model as __g_inspect\n__g_inspect(__g_results[{variable!r}], {shape!r}, {dtype!r}, {use!r})'
    def materialize(self, state, fn):
        s=state_from_dict(state)
        # Do not import PyTorch in the HTTP server. Only the actual runtime imports it.
        values, _=_resolved_values(s, None); result=infer_model_shapes(s, values)
        errors=[d.message for d in result.diagnostics if d.severity == 'error']
        if errors:
            raise ValueError('; '.join(errors))
        rev=graph_revision(s)
        text, _=_generate_source(s, values, rev, rev)
        cls=str(s.metadata.get('generated_class_name') or _class_name(s.name, 'GraphimoModel'))
        return text+f'\n# graphimo:meta {s.metablock_id}\ndef {fn}():\n    return {cls}()\n'

registration=Dialect()
