# Zeron renderer smoke checklist

Automated tests cover the Luau projections and the Python service; they cannot
prove the real renderer. Run this checklist on a live Zeron host after any
change to `plugin/*.luau` or to `notebook.inspect`:

## Layout

- [ ] The right-side Library and Code/Logs drawer share one slot and the same
      responsive width (260–380 px). Opening one closes the other; closing it
      does not reveal a hidden panel underneath.
- [ ] The Library opens independently of Add in the right-side drawer, whose
      width adapts between 260 and 380 px. At narrow, normal, and wide window
      sizes, all five category labels remain visible; only the active category
      scrolls vertically. Presets labels
      distinguish inserted pipelines, created component files, and opened Groups.
- [ ] Selecting a block does not open an inspector. The selected block's trash
      icon remains inside its card at normal zoom; at smaller zoom, Delete stays
      available from that block's context menu.
- [ ] Open code opens an editable Python panel in the Library's right-side
      slot. Save uses guarded `notebook.edit_guarded`, updates marimo and
      refreshes Graphimo. Concurrent source changes show a conflict with a
      Reload latest action. The action does not navigate away from Graphimo;
      “Open marimo editor” remains a separate explicit action.
- [ ] Camera and block positions persist by notebook and scope across closing
      and reopening Graphimo. Switching notebook, Group, MetaBlock, or
      MetaBlock method restores that scope's layout without reusing positions
      from another scope with the same IDs.
- [ ] Add activates a persistent canvas tool without opening the Library. An
      unarmed click creates an empty Python cell at the pointer and keeps Add
      active. Choosing a node callable or Control in the separately opened
      Library arms it; repeated canvas clicks place repeated instances.
      Closing the Library preserves Add; selecting another tool or Esc exits it.
- [ ] Right-clicking empty grid shows Add block, Paste, Fit to canvas, Reset zoom
      and Canvas settings. Right-clicking a block shows Open code, Run,
      Copy, Duplicate and Delete; a selected multi-block group also offers
      Create Group Block.

## Canvas

- [ ] The Graphimo page shows the robot glyph (`bot`) in the
      sidebar and rail; the plugin tile in Settings → Plugins shows
      `graphimo.svg` (the robot mark).
- [ ] With no notebook open, the canvas shows the workspace empty state:
      "Start a Graphimo workspace", Open/New notebook buttons, and template
      cards from `plugin/presets.luau`.
- [ ] Cards show a role stripe + glyph, a friendly title (node name, variable
      name, metablock label — never a raw cell id), and a status pill
      (idle=success, running=info, stale=warning, error/blocked=danger,
      disabled=neutral).
- [ ] Input ports read as dots at the card's left edge (filled accent when
      bound, hollow when unbound/default); output ports as rings at the right
      edge. Edge arrowheads land exactly on the target dot.
- [ ] With no notebook open, the canvas shows the empty state with
      Open/New actions.
- [ ] Nodes render with formal input/output ports (not refs/defs positions) for
      Graphimo instances; ordinary Python cells keep refs/defs ports.
- [ ] A 3-output node shows three distinct output dots; each can be dragged to
      a different target and lands on the correct `output_index`.
- [ ] Port dots, edge endpoints and hitboxes coincide (single geometry in
      `Canvas.port` / `Canvas.draw_ports`).
- [ ] Library/technical cells are hidden by default and appear with
      "Show technical cells" in the Logs tab.
- [ ] Zoom, pan and multi-select still work; edges redraw without O(E×V) lag on
      a ~50-node graph.

## Code panel and notebook cells

- [ ] Add creates one real empty marimo cell at the pointer. Its ID appears
      once in `notebook.inspect`; marimo's transient scratchpad is not shown as
      a duplicate Graphimo block.
- [ ] Opening Code leaves graph IDs and positions unchanged. Saving valid code
      changes only that cell; a stale expected source is rejected without
      overwriting newer notebook code.
- [ ] A `notebook.inspect` response without a `notebook` metadata envelope
      still displays cells and restores the saved root layout from the active
      notebook/session context.

## Mutations

- [ ] Connect from an output port validates the target input name; a cycle is
      refused with a diagnostic and the canvas is unchanged.
- [ ] Undo/redo restores cells and edges after add component / connect /
      group creation.
- [ ] A failed action (e.g. `component_unavailable`) shows the error code and
      leaves the previous graph intact.

## MetaBlocks / PyTorch

- [ ] Creating a `pytorch.model` MetaBlock shows the projection and runtime
      selector; `checkpoint.restore` from the picker restores weights in the
      live kernel (verify through the PyTorch runtime panel).
- [ ] Events (telemetry) stream into the panel with bounded rates.

## Artifacts

- [ ] The artifact panel shows each `artifact.list` item's `artifact_id`, kind,
      `size_bytes`, `created_unix`, and pinned state derived from its `pins` list.
      Load more follows `next_cursor` without repeating entries; search matches
      artifact IDs and kinds. Switching notebooks clears the previous catalogue.

## Blocks library & keyboard

- [ ] The Library's Presets category shows pipeline presets
      ("Insert pipeline · …") and component files ("Create component · …") from
      `plugin/presets.luau`; the empty-canvas template cards insert the same
      block files once a notebook is open.
- [ ] "Insert · LFW face recognition (sklearn)" writes
      `components/ml/lfw_sklearn.py`, inserts the 4 node instances, wires all
      edges with the correct `output_index`, runs them in order, and lays the
      cards out left-to-right.
- [ ] Keyboard on the canvas: ⌘/Ctrl+Z / ⇧⌘Z / ⌘Y undo-redo, ⌘/Ctrl+C copy,
      ⌘/Ctrl+V paste (offset +40px), ⌘/Ctrl+A select all, ⌘/Ctrl+D duplicate,
      Delete/Backspace, Esc clears selection, R run, O open code, arrows nudge
      (⇧ = 1px, else 10px), +/− zoom, ⌘/Ctrl+0 fit (Fit button must not crash).
- [ ] Pointer: drag empty canvas or middle-button drag pans; mouse wheel and
      trackpad pinch (ctrl) zoom around the cursor; shift+wheel and horizontal
      trackpad scroll pan sideways; drag a node moves the selection; drag an
      output port onto an input port wires `notebook.connect` (with the right
      0-based `output_index` for multi-output nodes).
- [ ] Card titles, subtitles and previews are selectable text
      (⌘A / ⌘C inside a card).
- [ ] The agent tool `open_page` (permission `navigate`) opens this page in the
      Zeron window; without the permission it returns `navigate_denied` instead
      of crashing.
