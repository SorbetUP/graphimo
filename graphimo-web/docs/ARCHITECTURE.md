# Architecture

```text
Browser (web/index.html + app.js + api.js + style.css)
                        |
                     HTTP JSON
                        |
                    server.py
                        |
                  project.py -------------- artifact_store.py
                   |      |                         |
              source.py  kernel.py              content-addressed blobs
                   |      |
              Python .py  Jupyter messages
                          |
                    IPykernel 7 process
                     kernel_support.py
                     result registry (live objects)
```

## Separation of responsibilities

- `source.py`: static AST analysis, explicit node contracts, calls, references, directed acyclic graph, port mapping, topological order, disabled and blocked states. Only the marked call region is regenerated. No source evaluation during graph inspection. The parser rejects unsupported constructs instead of trying to infer arbitrary Python execution.
- `project.py`: source edits, atomic file writes, conflict detection, cache state, run plans, status invalidation, shared kernel session, snapshots, persistent layout/history, API projection. All edits and executions are serialized by the project-level execution policy.
- `kernel.py`: start IPykernel in the selected Python environment, send execution messages, correlate IOPub/shell output by parent message ID. Optional bounded parallel batches (max 4) using JEP 91 subshells in one process. No blanket promise of compute speedup or individual interruption.
- `kernel_support.py`: invokes real Python functions with resolved values, captures output contracts, returns metadata, serializes snapshots and displays rich representations via IPython. Live objects remain in the kernel.
- `artifact_store.py`: reused from Graphimo 0.3.35 (`graphimo/artifacts/store.py`, MIT), content-addressed local blobs, manifests, atomic writes, checksums, deduplication and materialization. No copy of marimo-dependent code.
- `server.py`: loopback HTTP API, request origin and host checks, token, static files. All Python calculations happen in the kernel, not the HTTP worker.
- `client.py`: script client for agents and automation. `export.py`: unexecuted notebook projection. `new.py`: create source template.

## Graph/runtime invariants

An instance is identified by its 8-character ID and a result variable. A definition can have multiple instances. A call binding can be a Python literal/independent expression or a direct reference to a single upstream output. `graphlib.TopologicalSorter` detects cycles and orders runs. Run on a selected node traverses stale/unavailable ancestors; a valid selected historical output can be used without rerunning its ancestors. Run graph recalculates stale nodes, force-run recalculates all available nodes. Upstream execution invalidates downstream states. A disabled upstream blocks descendants, not their links.

A live reference is not an immutable snapshot. On completion, a serialized copy of the result is written before the next dependent node executes; a bounded writer stops snapshots beyond 64 MiB by default. This is a conservative size limit, not a global memory limit. Snapshot saving can be disabled with `--snapshot-mib 0`. A snapshot can be restored after kernel reset or parameter edits if output arity matches; an incompatible provenance is explicitly marked historical. Restoring invalidates descendants. It does not roll back external side effects or restore a whole kernel. Historical results selected by the user may differ from the current source.

No generic analysis can guarantee that arbitrary Python functions have no side effects. The current scheduler relies on explicit dependencies and the user's function contract; mutation of a shared input can make cached ancestor/sibling values logically stale without detection. Snapshots can restore a previously serialized result, but not preserve all alias relationships across separate saved outputs. Concurrent execution is opt-in and should only be used for independent thread-safe functions. Interrupt acts at kernel level, not per function. If a batch transport fails, the kernel is closed rather than retrying potentially side-effecting calls. For large tensors and GPU models, dedicated checkpoint adapters and cross-device loading still need work. Snapshot data is trusted local pickle data.

## Frontend

The API returns graph projections with positions, ports, instance bindings, statuses, bounded previews and history. Edges and cards are displayed on an HTML/SVG canvas. Code can be edited in a source dialog; changes go through the same backend actions. Port-to-port connection is a two-click interaction. Source changes are revalidated before writing. There is no second graph file; layout does not determine execution semantics. Rich widget manager, Plotly interaction, full Perspective viewer and a React Flow renderer are potential later adapters, not dependencies of the core. The first release intentionally avoids a build step because the npm registry could not be reached in the construction environment.

## API example

```python
from graphimo_web.client import GraphimoClient

client = GraphimoClient()
state = client.state()
new = client.edit('add', function='normalize', x=100, y=100)['id']
client.edit('connect', source='1a2b3c4d', target=new, input='data', output=0)
client.edit('binding', id=new, input='scale', expression='2.0')
client.run(new)
state = client.wait()
```

Actions are sequential and individually validated; a script is not an atomic multi-action transaction. No MCP transport is included yet.

## Next gates

1. Validate real UI on Mac (Playwright and manual). Add drag-to-connect and resizing; choose React Flow once npm is accessible. Integrate Perspective only when table exploration is useful.
2. Add proper editable nested Group scopes; port existing MetaBlock host contracts and PyTorch/SSH add-ons rather than copying the marimo-specific execution path.
3. Add per-definition dependency tracking (current source preamble changes invalidate all), explicit mutation contracts, version/alias tests and durable checkpoint adapters; establish resource budgets for concurrent execution.
4. Add widgets with a Jupyter-compatible comm manager, and a Zeron WebView adapter. Integrate agents over MCP on the same core service.
5. Migrate original projects with an explicit conversion tool; no automatic conversion from Graphimo 0.3.35 in this alpha.

## Extension RC1 (remplace les anciennes étapes 2 et 4 ci-dessus)

- `groups.py`/`scopes.py` : projection d'une fonction de groupe en instances et ports frontière, éditions de la section gérée et reconstruction du source ordinaire ; navigation par chemin de module + chemin d'instances. `kernel_support.instrument_groups` instrumente les appels internes uniquement dans le noyau, sans modifier les fichiers publiables.
- `extensions.py` : découverte des dialectes par entry points/manifest, état opaque, matérialisation de modules Python, historique d'édition et placement. Le dialecte PyTorch dans `addons/pytorch` reprend le compilateur et les contrats de la 0.3.35. La génération n'instancie pas de modèle dans le serveur. Les modèles sont créés dans IPykernel. Le SDK reste un contrat de cette RC, pas encore une API stable.
- `outputs.py` : messages `display_data`, `execute_result`, `stream`, `error`, `clear_output`, `update_display_data`, stockage des bundles MIME et gestion d'un sous-ensemble des comms Jupyter. Les sorties sont conservées via l'ArtifactStore ; limite de 8 MiB par buffer, avec aperçu de DataFrame borné.
- `web/renderers.js` : affichages MIME, tableaux, JSON, graphiques et contrôles standard. HTML filtré par défaut ; RC2 ajoute `custom-widgets.js` et `widget-frame.js`, un pont AFM et des frames à origine opaque avec activation explicite des scripts ; Plotly est servi localement depuis son paquet Python. `web/meta.js` : workbench des dialectes à partir de leur projection JSON.
- Les modules Python générés dans `graphimo_models/` sont publiables avec le script principal. Conserver `.graphimo/.../metablocks/` si l'on souhaite continuer l'édition graphique du modèle. La suppression des sidecars conserve le code matérialisé, mais perd la représentation éditable.

Le contrôle des dépendances entre modules importés et les mutations en place demeure conservateur. Un changement de groupe ou de modèle recharge le noyau. Les sous-blocs ne sont pas encore des unités de snapshot autonomes. Les limites décrites dans le README sont les limites normatives de cette RC.
