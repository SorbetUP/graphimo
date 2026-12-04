# Conformance matrix — Graphimo V2

Statuses are exact-revision statuses. A requirement stays `NOT_RUN` until every sub-criterion has the specified proof. `FAIL` below means an observed or source-level contradiction in RC5; it is not a judgment about later revisions.

| ID | Status | Baseline evidence / proof still required |
|---|---|---|
| G01 | NOT_RUN | Verify ordinary callable/export and honest runtime prerequisites. |
| G02 | NOT_RUN | Verify independent live instances and no presentation copy of heavy objects. |
| G03 | NOT_RUN | Real UI drag/resize/tab with source diff and execution counters. |
| G04 | NOT_RUN | Architecture review and full regression suite on final shared primitive. |
| N01 | NOT_RUN | Signatures, defaults/literals, tuple positions, one dict/list/object return, reconnect restore. |
| N02 | NOT_RUN | Real object propagation and full type/shape/dtype/expression inspection. |
| N03 | NOT_RUN | Stable instance/port identity over label/layout/source changes and reopen. |
| R01 | FAIL | RC5 rejects all cyclic connections in `source.validate()`; real two-widget A↔B plus consumer still required after correction. |
| R02 | NOT_RUN | Full effective-input vector, successful-input dedup, A→B→A, and no-change counters. |
| R03 | NOT_RUN | Actual widget-to-runtime publication and two-widget consumer E2E; RC5 invalidation alone is insufficient. |
| R04 | NOT_RUN | Coherent snapshots, slider coalescing, in-flight change, failure/manual-run semantics and explicit queue policy. |
| R05 | NOT_RUN | Scalars/NaN, bounded structures, ndarray/tensor, in-place mutation, ambiguous/raising equality and opaque objects. |
| R06 | FAIL | RC5 rejects cycles at validation; deterministic initialization and missing-seed diagnostic remain to verify. |
| R07 | FAIL | RC5 forbids cycles. Final proof must show no cycle-specific production limit/stop/detection/permission gate; harness stops its own finite prefix. |
| R08 | NOT_RUN | Manual expensive/side-effect function becomes stale on changes and runs only on explicit action. |
| D01 | NOT_RUN | Run pinned Jupyter/Graphimo output corpus and report supported/unsupported behavior. |
| D02 | NOT_RUN | Distinct return ports vs multiple displays/logs, no duplicate MIME views. |
| D03 | NOT_RUN | Real event-sequence coverage for display/update/result/clear/stream/error/comm. |
| D04 | NOT_RUN | Live update/clear(wait true/false)/append without layout drift or unbounded accumulation. |
| D05 | FAIL | RC5 has no persistent logical panel-slot association separate from `display_id`; reorder/missing/ambiguous-run E2E remains required. |
| D06 | NOT_RUN | Real widgets maintain state/callback through resize/tab/collapse/group; untrusted render isolation. |
| D07 | NOT_RUN | Per-instance/run logs and errors outside canvas; text/Markdown/LaTeX output and captures. |
| V01 | NOT_RUN | Compare actual card shell, anchors, surface size and compact no-display case to SVG 01/05. |
| V02 | FAIL | Baseline screenshot shows permanent input/output counters, `valid` labels and `Output` headers that the idle spec forbids. |
| V03 | NOT_RUN | Reference comparison, typography/spacing/colors, light/dark when available. |
| V04 | NOT_RUN | Real widget/table/figure gestures at 75/100/150%; stable anchors and keyboard behavior. |
| V05 | NOT_RUN | Virtualize/hide and return without compute or state loss, with counters. |
| L01 | FAIL | RC5 renders outputs inline; it has no single-view/multiple-display tab behavior. |
| L02 | FAIL | RC5 has no recursive docking tree or centre/edge split interaction. |
| L03 | NOT_RUN | Two viewport sizes, responsive/scroll/contain and aspect-ratio proof. |
| L04 | FAIL | RC5 persists node x/y only, not display tree, split ratios, active tab/order/associations. |
| L05 | FAIL | No shared docking/layout primitive across Node, Group and MetaBlock in RC5. |
| B01 | NOT_RUN | Parent exposes real image + two controls wired to original internal instances. |
| B02 | NOT_RUN | External Group ports remain separate; enter/edit/connect subgraph. |
| B03 | NOT_RUN | Existing MetaBlock behavior and common presentation primitive; Group dashboard E2E. |

**Initial counts:** 35 mandatory IDs; 9 `FAIL`, 26 `NOT_RUN`, 0 `PASS`. The verifier has approved these nine source/visible-baseline failures. No historical RC5 tests count as a pass.

**Gate notes:** D05/D06 and L05 remain unpassable before persistence and real Node/Group/MetaBlock integration. D01 requires execution of the pinned corpus. R03 requires real widget publication plus a consumer. R01/R06/R07 are gated after that. Every PASS must name the final SHA and unedited E2E proof.

## Iteration 0002 progress (not a conformance pass)

The table above records the RC5 baseline. Current branch work at `fbe478f` is recorded in [`iterations/0002.md`](iterations/0002.md); no acceptance ID has completed every sub-criterion, so no `PASS` is added. Partial evidence now exists for these criteria:

- **G03:** native mouse resize and persisted dimensions after full reload; source/run immutability and tab behavior remain unverified.
- **D02:** implicit return rendering was removed for scalar values; a live Matplotlib case yields one explicit display while retaining the returned Figure as a port. A real-kernel test covers a rich return whose HTML MIME is already displayed while its distinct Markdown MIME is still surfaced. The full pinned output corpus and combined model/metrics/log event sequence remain uncovered.
- **V01/V02:** redundant Output wrapper/header and input/output count labels removed. Idle/valid status chrome is hidden; error/stale status text is retained on hover in an offline Chromium scenario. Exact SVG geometry comparison, compact no-display card and full interaction behavior remain undone.
- **L03/L04:** node width/height persist through real API, project reopen, and browser reload; two viewport sizes and the persistent display/docking tree are not implemented.

Keep the baseline statuses above as history; update them only when a later iteration proves the complete requirement on its exact revision.
