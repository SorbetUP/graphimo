# Baseline — Graphimo Web RC5

- Date: 2026-12-04 (Europe/Paris)
- Normative input: `spec-v2/Graphimo_SPEC_Codex_v2.zip`, SHA-256 `2fc424aa4b85f6b32dc9fc95e7ec31bdb283b9053b0434cf25469bdde379dbbd`.
- Product target: Graphimo Web `1.0.0rc5`, the app requested immediately before this specification.
- Original source: `/Users/sorbet/Desktop/Dev/graphimo/web-rc5/graphimo-web-v1`. This is an extracted snapshot outside the active Git worktree; it has no independent Git revision. The desktop parent repository contains unrelated user modifications. It was inspected read-only and not edited.
- Active clean source worktree at start: branch `sb/graphimo-new`, HEAD `93c2eb7`. Implementation work is isolated in branch/worktree `sb/graphimo-spec-v2` at `/Users/sorbet/.zeron/worktrees/graphimo/spec-v2`.
- RC5 source copied to `graphimo-web/` without `workspace/`, `.graphimo/`, `.venv/`, Python caches, pytest/ruff caches, or generated egg metadata. Copy inventory: 67 files; ordered path+content SHA-256 `1d4118dfd6ed022d02dbf4443c408fc4d4441b17002c1b123e5c544454f7f728`.
- The exact specification archive and its extracted, unmodified `Graphimo_SPEC/` documents and figures are retained beside this journal.
- Local environment: macOS, Python 3.13 (system Miniconda). Existing app server: PID 66585, cwd `/Users/sorbet/Desktop/Dev/graphimo/web-rc5/graphimo-web-v1`, command `python3 -m graphimo_web workspace/clean-demo-v2/showcase.py --port 8765 --no-browser`, listening only on `127.0.0.1:8765`.
- Baseline UI: opened with native Firefox/Computer Use. The live LFW graph showed five nodes at 45% zoom, dense near the lower half of a large canvas, inline inputs/outputs, duplicate image previews, permanent `in/out` counters and `valid` labels. This differs from the reference’s generous content-first cards and docked single/multiple displays. The native capture is preserved in the Computer Use transcript; baseline screenshot-file export is not yet available.
- Baseline command, from the original RC5 source directory: `python3 -m pytest -q` → **63 passed, 0 failed, 1 warning, 131.97 s**. This is only the RC5 regression baseline; it does not pass any new specification ID.
- Existing validation docs (`graphimo-web/docs/VALIDATION.md`) report no certified Mac visual pass and no completed browser acceptance at RC5. Our live Firefox observation adds a real UI observation but does not substitute for the later E2E gates.
- Initial target architecture: `source.py` uses `TopologicalSorter.static_order()` and rejects cycles; `project.py` runs a topological batch; `outputs.py` stores Jupyter event bundles; `project.py` persists node `x/y`; `web/app.js` renders node outputs inline. The independent reviewer confirmed that the cycle and docking requirements are not implemented in the RC5 source.

## Baseline limitations and protection

The current `:8765` process and its `workspace/clean-demo-v2` project are user state and remain untouched. Implementation and future manual tests use a separate worktree, isolated workspace/home, separate IPykernel and a different loopback port. No old test or mock result is counted as conformance.
