# Implementation plan

This plan follows the reviewed order and does not change the acceptance contract. Lots are sequential where there is a runtime dependency; independent tasks may proceed after the preceding gate is verified. No ID becomes `PASS` merely because an earlier primitive or unit test exists.

| Lot | Scope / IDs | Main source areas | Gate |
|---|---|---|---|
| 0 — Baseline and isolation | All IDs: baseline only | `graphimo-web/`, conformance docs | Hash the RC5 snapshot, preserve source ZIP/spec, run original suite and open isolated app/project on a port other than 8765. Capture real UI and test state. |
| 1 — Python graph contracts | G01–G04, N01–N03; comparison primitives that R05 needs | `graphimo_web/source.py`, `project.py`, `kernel_support.py`, `client.py`, core tests | Ordinary callable source, signatures/ports/defaults/tuple/dict behavior, stable instance binding, real object values, no compute from layout/presentation. Preserve export and side-effect boundaries. |
| 2 — Jupyter display/event model | D02–D04, D07 and comm transport prerequisites | `graphimo_web/outputs.py`, `kernel.py`, `kernel_support.py`, event tests | Real IPykernel event sequences, distinct return/display/log channels, MIME bundle cardinality, update/clear/stream/error semantics. Do not pass D01 corpus until it is actually run. |
| 3 — Live widget publication and reactive snapshots | R02–R05, R08, partial D06/B01 prerequisites | `graphimo_web/project.py`, `kernel_support.py`, widget transport/API/frontend | Real widget comm controls publish outputs without calling the node function again; full successful input vectors, safe equality, stale/manual behavior, coalescing/flow policy. R03 stays NOT_RUN until the full two-control consumer E2E. |
| 4 — Ordinary data cycles | R01, R06, R07 | `source.py`, `project.py`, `kernel.py`, cycle integration tests | A↔B through two real widget instances and consumer; convergence/seed diagnostics; non-convergent finite test prefix. No production cycle guard. Test cycle connect, save, reload, run and inspect. |
| 5 — Shared presentation and docking | V01–V05, L01–L03; D05/D06 only partial | `web/app.js`, `style.css`, shared layout/presentation module, renderers | Same envelope for Node/Group/MetaBlock; shell/ports/content, one-display no tabs, multiple-display tabs, centre/four-edge split, nested splits/resize/cancel, resizable content, pointer ownership and responsive behavior. Compare real captures against all SVG/PNG references at 75/100/150% and two viewports. |
| 6 — Persistence and scope integration | D05, D06, L04–L05, B01–B03 | `project.py`, `groups.py`, `scopes.py`, `extensions.py`, UI layout adapter | Persist slot identity, display association, tree/ratios/tabs through rerun/save/reopen; ambiguity never remaps silently. Use the same layout primitive in Node, Group and MetaBlock and verify original widget identities. |
| 7 — Final cross-path verification | All 35 IDs | all relevant areas, tests, validation docs | Re-run exact final build in real UI and IPykernel; replay cycle, docking, run/update, widget, group and MetaBlock paths; execute pinned D01 corpus; compare captures; independent verifier reports every ID with exact SHA and evidence. |

## Shared constraints

- Jupyter/IPykernel remains the real Python execution environment. Do not introduce a second scheduler or a mock runtime as the product path.
- Separate node instance, call/run, display event, logical presentation slot, Jupyter `display_id`, and layout state.
- Presentation edits never rewrite Python or trigger execution. Content refresh never moves/restructures its panel.
- No user workspace state, credentials, or `.graphimo` metadata are copied into test fixtures.
- The independent reviewer receives each exact revision and its E2E evidence; one agent owns a file scope at a time.
