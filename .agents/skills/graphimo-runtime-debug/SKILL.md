---
name: graphimo-runtime-debug
description: Diagnose and fix Graphimo or Zeron plugin failures by tracing the real user path through source, runtime state, logs, and UI; use for crashes, broken interactions, stale canvas state, and plugin regressions.
---

# Graphimo Runtime Debug

Use this skill whenever Graphimo misbehaves in the Zeron plugin or Workbench. The goal is to prove the cause in the executed path before changing code, then verify the same path after the fix.

## Investigation workflow

1. **Record the observed state.** Capture the exact user action sequence, expected result, actual result, active notebook/project, plugin version, and the first runtime error. Query Zeron plugin status and inspect the current engine/plugin logs. Distinguish “plugin is enabled” from “plugin loaded without an error.”
2. **Trace the complete path.** Follow the event from its UI control or agent tool through reducer/host, controller/application, transport, service, and live marimo/Zeron API. Identify which layer owns each piece of state and what the next layer returns. Check asynchronous success and failure paths, stale callbacks, and whether effects are dispatched before state is cleared.
3. **Compare all relevant copies.** Establish the repo branch/HEAD and dirty changes. Compare the source, installed plugin folder, signed package, and Zeron’s loaded snapshot. Check hashes and manifest entry/resources; a valid signature alone does not prove the plugin starts or works.
4. **Form a falsifiable cause.** Tie the suspected cause to a stack frame, value, order-of-operations, or minimal reproduction. Separate confirmed source/runtime facts from hypotheses that require the native host. Do not treat a plausible explanation as confirmed without evidence.
5. **Check for partial side effects before retrying.** A timeout or crash may occur after a cell, file, layout, or event was already written. Read back state first to avoid duplicate inserts or overwrites.
6. **Make the narrowest complete fix.** Preserve the established Graphimo architecture: marimo owns notebook execution/reactivity; shared behavior belongs in the Graphimo application/service; Luau handles host UI and transport. Do not create a parallel execution path or patch unrelated product behavior.
7. **Add a behavioral regression.** Prefer a sequential reducer/host/service scenario or a real marimo/Zeron path. Text-presence assertions may supplement tests but cannot establish runtime behavior. Cover the exact failing branch, expected side effects, and failure path.
8. **Verify progressively.** Compile Luau, run the narrow regression, relevant harness, and repository gate. Then reload the plugin in Zeron and check its status/logs and the loaded snapshot. If the actual native interaction cannot be exercised, state precisely what was verified and what remains unverified.
9. **Report evidence.** Give the root cause, changed files, tests and results, installed/loaded plugin identity, and any unrelated failures. Never claim an end-to-end fix solely from a successful build or signature.

## Zeron/Graphimo checks

- Read `docs/zeron-plugin-api.md`, `plugin/zeron-plugin.json`, `plugin/zeron.luau`, and the installed SDK/runtime behavior relevant to the failing surface. Treat the installed host as authoritative when it differs from repository notes.
- For canvas bugs, inspect both the pure interaction state machine and its host integration: gesture ownership, pointer coordinates, hit testing, visibility, effect payloads, and pointer release behavior.
- For notebook actions, verify the selected path, URL, session ID, live kernel attachment, and service project identity independently. A visible notebook name does not prove a live kernel is attached.
- For generated notebook code, inspect the actual marimo cell source and the action response shape. Do not assume an empty source is accepted by marimo; check the action contract and returned traceback.
- For layout persistence, trace project/scope keys and read/write timing across leave, reopen, refresh, and service restart. Distinguish canvas pan/zoom state from per-node positions.
- For editor/inspector panels, trace the component that receives the action, its size/anchor constraints, and whether it opens inside Graphimo or delegates to an external editor/browser.
- Check Luau lexical scope explicitly when a runtime reports `nil`: a local identifier is visible only from its declaration onward. Functions that use helpers declared later need an explicit forward declaration followed by assignment, or the helper must be moved earlier.
- Check Zeron’s local-register/compiler limits when `init.luau` grows. Move cohesive behavior into existing or focused modules rather than adding more locals to the large page component.
- Signing validates integrity/authorization, not runtime correctness. After the final source edit, build/sign with the repository script, reload in the app, and verify `plugin_status` has no `note`/error and the loaded file hashes match the installed source.

## Delegated investigations

When the user requests subagents, give each agent one independently reproducible symptom and require it to use this skill. Ask agents for evidence and a proposed cause/fix/test, not immediate overlapping edits. Review each proposal against the source and runtime path. Only then authorize fixes; assign non-overlapping files or integrate one fix at a time. Re-run the shared regression suite after integration.

## Stop conditions

- Stop before code changes if the live target is ambiguous or an action would risk duplicate/destructive side effects; inspect state or get the missing context first.
- Do not claim native input propagation, rendering, or focus behavior from a mocked harness.
- Do not publish, push, or change plugin permissions unless requested. A user request to redeploy authorizes building and reloading that plugin, but not accepting new permissions outside the approved scope.
