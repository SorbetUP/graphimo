# Technical decisions

## 2026-12-04 — Target and isolation

**Decision:** Implement the Web RC5 target requested immediately before the V2 specification, not the native Zeron/marimo plugin checkout. Keep the existing Python/HTTP/IPykernel architecture where it can satisfy the specification; do not migrate frameworks by default.

**Reason:** The visible live app at `127.0.0.1:8765` is Graphimo Web RC5. The active `sb/graphimo-new` worktree is the separate Zeron/marimo plugin and does not contain that web application. CODEX_PROMPT explicitly says to inspect the actual current runtime and not assume marimo remains the executor.

**Isolation:** RC5 was copied to `graphimo-web/` in a new branch/worktree. The user's external extracted snapshot and its parent repository are not edited. User `workspace/` and `.graphimo` state are excluded; test server/kernel use a new temporary home, project, and port.

**Independent review:** `/root/spec_independent_reviewer` approved the target/isolation choice with the conditions recorded in `baseline.md`; its static review confirms RC5 explicitly rejects cycles and lacks the specified docking tree.

## 2026-12-04 — Cycle execution

R07 is normative: production Graphimo will not receive a cycle-specific propagation limit, oscillation detector, automatic stop, timeout, or permission gate. A test may observe a finite prefix and stop it using the general harness/kernel interruption path. Identical successful effective input snapshots remain deduplicated.

## 2026-12-04 — State identity boundaries

Implementation will keep distinct IDs for function definition, node instance, execution/run, display event, logical presentation slot, Jupyter `display_id`, and layout state. Updating content or changing layout must not change the others or execute Python. This is a contract to test, not permission to collapse these concepts into a renderer-specific ID.

## Pending decisions

None so far. Where the specification leaves an implementation choice open, prefer the existing Core/application API and the smallest reusable model compatible with all 35 acceptance IDs.
