# Graphimo capabilities showcase

`examples/capabilities_showcase.py` creates a disposable, runnable project that exercises the real Graphimo canvas, Group scopes, PyTorch MetaBlocks, runtime execution, and rich notebook output. It does not replace the LFW demo or the server on port 8765.

## Start the showcase

From `graphimo-web/`:

```bash
python -m examples.capabilities_showcase workspace/capabilities-showcase
python -m graphimo_web workspace/capabilities-showcase/capabilities_showcase.py --port 8768 --no-browser
```

Open `http://127.0.0.1:8768/`. The builder refuses to overwrite an existing project. To create another copy, pass a new folder.

## Canvas tour

- **VisionResearch** is a Group Block with a nested **DigitPreparation** group. The two connected branches train a three-head classifier / reconstructor with an FGSM robustness evaluation, and a self-attention masked-image reconstruction model. Each branch has a PyTorch MetaBlock, ordinary Python training code, and report plus Matplotlib visualization.
- **LanguageResearch** contains a real small two-layer, four-head Llama-style causal language MetaBlock and deterministic next-token training.
- **NotebookGallery** consumes the measured Vision/MAE/Language reports through visible input cables. Its table, Plotly robustness curve, slider lookup and JSON output come from those runs; it no longer fabricates standalone example metrics. It also exercises Markdown, HTML, LaTeX and ipywidgets.
- **compare_labs** consumes NotebookGallery’s comparison rows and builds a compact table, so its values share the same visible provenance path as the Gallery.

Double-click a Group to enter its scope. Open a MetaBlock to inspect or edit its model graph. The vision MLP exposes `logits`, `reconstruction`, and `embedding` heads; the language model contains a repeated decoder-layer Group with attention, RoPE, causal mask, and SwiGLU paths.

Run the Groups from the canvas in this order: `VisionResearch`, `LanguageResearch`, `NotebookGallery`, then `compare_labs`. The order makes each upstream report available to the comparator. All examples use local sklearn digits or deterministic synthetic tokens; they require no dataset download.

## Validation

`tests/test_capabilities_showcase.py` checks that the generated project retains its root Groups and wiring, the nested data Group, all three materialized PyTorch MetaBlocks, and the comparison inputs. The showcase was also exercised through Firefox on the running Graphimo Web UI, including real runs of the three Groups, the comparison node, the live slider, nested Group navigation, and the PyTorch MetaBlock graph.

## Iteration record

### Iteration 2 — measured Gallery data flow

- Changed `NotebookGallery` from a zero-input demonstration with hardcoded values into a Group consuming the Vision, MAE, and Language experiment reports. The table, robustness curve, slider lookup, and JSON report now derive from those actual run outputs.
- Ran the showcase Python source with ordinary Python outside Graphimo; it completed and emitted its table, plot and widget outputs.
- Ran VisionResearch, LanguageResearch, NotebookGallery, and `compare_labs` through the real browser UI. Verified the three visible Gallery input cables, the report rows, measured robustness values, slider updates, and downstream comparison table.
- Independent Firefox review scores: Python standalone **80/100** (up from 55); Gallery provenance **90/100** (up from 30); canvas presentation **71/100** (up from 68). Add/Library/selection/Group-from-selection **15/100**, imported-module editing **10/100**, and PyTorch MetaBlock depth **65/100** remain unchanged. The reviewer observed cable crossings and excess empty space in Library. These remaining gaps are still open; the scores are not represented as complete.
- Validation: showcase structural test passed; `ruff format` and `ruff check` passed; direct standalone execution and live browser run completed. Browser required a reload after its prior session token became stale during the local server restart.

### Iteration 3 — multi-select and Group from selection

- Removed the separate Library dock button. **Add block** is now the sole Library entry point and toggles the drawer; `A` uses the same action.
- Added Shift-click multi-selection, Select-tool marquee selection, group movement, and a **Create Group from selection** command in More actions. A selection of two or more root blocks is replaced with one Group; external edges are converted to its interface inputs/outputs and internal calls remain inside its ordinary Python module. Port names use the selected block's public input name (for example `value`), without exposing the implementation function name.
- Independent Firefox interaction review on the real app confirmed selection, command availability, Group creation, scope boundary ports, and a real run (`source = 3` → Group `8` → sink `7`). It also confirmed Add opens and closes Library and there is no duplicate Library dock button. Independent ratings: Python **80/100**, Gallery provenance **90/100**, Add/selection/Group **78/100**, imported module editing **10/100**, canvas **58/100** (the reviewer still saw the old scratch layout/Library whitespace), PyTorch MetaBlocks **65/100**.
- Follow-up native test on a freshly created project showed the Group positioned between its upstream and downstream blocks, with no overlap. Its input displayed `value (3)`; after running the Group its output displayed `int · g_double = 8`, and after running the downstream block the chain displayed `value (8)` → `value - 1 = 7`. The earlier scratch project retained an old saved layout and is not evidence against the default-placement fix. The independent reviewer revised the canvas score to **68/100** after this fresh-layout check: the blocks are distinct and the wires readable, but at the observed 49% zoom they remain small within a large empty canvas.
- The first full-suite run exposed two stale browser-test selectors that still targeted the removed `#library-btn`. Updated those interactions to use the sole `#add-tool` entry point; the targeted real-browser tests then passed (**3 passed**).
- Limits still open: creating a Group from a nested Group scope is rejected; local node functions are copied into the generated module, but cross-function globals/helpers are not yet captured automatically. Group-from-selection is not scored as complete.
- Validation: 4 Group-selection regressions (including invalid selections and ordinary-Python execution), the showcase test, Ruff format/check, and `node --check` passed. A live Graphimo Web run showed `source = 3`, Group `= 8`, downstream `sink = 7`.

### Iteration 4 — imported blocks as project-local Python copies

- Imported ordinary Python blocks now offer **Create editable copy**. Graphimo copies the source module beside the original, preserves its imports/helpers and module docstring/`__future__` imports, marks the local copy, and rewrites only the selected instance to use it. The original module remains untouched; the result remains directly importable and runnable with normal Python.
- Auto-save edits only the marked function span. The source module is parsed/compiled without importing it during the write. After a save, Graphimo resets the persistent kernel so Python's `sys.modules` cache cannot silently keep running the pre-edit function.
- Imported blocks inside Groups follow the same copy/edit/run route. Group module contents and local copies are now part of project edit snapshots; Group-scope undo/redo uses the same project history and kernel reset path.
- Real Firefox review first exposed two integration bugs despite passing isolated copy tests: the warmed kernel kept the imported function cached, and an imported Group copy omitted its local import from the rendered Group module. Both were corrected. A later real-browser pass forked and edited `twice` inside a Group, auto-saved `return value * 2 + 5`, and observed the edited block and Group output become **11**, while the original module remained unchanged.
- The same browser review found the Group's inner node overlapped its output boundary. Root cause: layout depth counted the synthetic Group-input boundary as a normal graph layer, placing the first internal node at x=325 against the output boundary at x=340. The browser now excludes boundary inputs when calculating inner graph depth. A Playwright regression checks actual node rectangles and confirms the input → inner node → output cards do not overlap and the inner node stays inside the canvas. A fresh Firefox review confirmed the three-card layout and both cables visually.
- Independent iteration scorecard after the browser recheck: Python interoperability **85/100**, Gallery provenance **90/100** (carried from prior review, not retested), Add/selection/Groups **82/100**, imported-block editing **92/100**, canvas **84/100**, PyTorch MetaBlock visibility **65/100** (not retested). These are progress scores, not completion claims. The reviewer observed Group undo/redo unavailable inside the scope; this was then wired to project history and covered by tests, but still needs a fresh manual toolbar check. The complete showcase at multiple viewport sizes and layer-level PyTorch inspection also remain open.
- Validation on the integrated implementation: full pytest suite **81 passed**, one upstream Starlette deprecation warning; imported-copy/browser regressions **7 passed**; Ruff on the new regression module clean. The independent manual check exercised Group copy/edit/run; ordinary-Python execution is independently asserted in subprocess tests.

### Iteration 8 — deterministic Python results and usable deep MetaBlocks

- Simplified the root wiring: VisionResearch and LanguageResearch feed NotebookGallery, and `compare_labs` reads the rows produced by Gallery. This removes three parallel report wires and makes Gallery’s visible input connections explain where its displayed comparisons come from.
- Made each training function accept a seed and reset the model parameters before training. The seed is now a connected Group input for both Vision branches and the Language branch. Running the generated project twice with ordinary Python produced byte-identical metric output; the browser reviewer also ran it through Graphimo and confirmed the same reported values.
- The independent Firefox walkthrough ran both research Groups, NotebookGallery and `compare_labs`, verified the measured Plotly curve and slider, then selected both Groups, created and ran `research_pipeline`, and ran the downstream Gallery/comparator again. Scores: ordinary Python interoperability **91/100**, Gallery provenance **99/100**, visible/connected seed **95/100**, Add/multiselect/Group **96/100**, root canvas **89/100**. The reviewer found the More action awkward to target via its accessibility index, and Gallery/comparator must be explicitly rerun after upstream Group execution because outputs correctly become stale.
- Expanded the real Chromium browser regression around the PyTorch MetaBlock: it now exercises a 36-layer graph, fit-to-view at a narrow viewport, layer bounds, concise inferred shapes, inspector, background pan, zoom out/in, and returning to Fit. The MetaBlock camera supports pan and zoom independently of the underlying layer positions.
- Independent Firefox review of the 27-layer Tiny Llama MetaBlock confirmed layer/port/wire visibility, parameter inspection, palette insertion with Undo, Fit/zoom, and pan. Scores: layer visibility **82/100**, MetaBlock usability **84/100**, visual cleanliness **78/100**. At Fit, all layers fit but text is tiny; at readable zoom the graph is clipped at the sides, and the inspector covers part of the dense canvas. Training, persistence after changing a parameter, and Materialize were not tested in that scope.
- Validation: full pytest suite **82 passed** (one Starlette deprecation warning); Ruff on the changed test modules clean. The generated showcase ran outside Graphimo twice with identical output. The visual MetaBlock gaps remain open, so the overall showcase is not a 100/100 completion.

### Iteration 9 — MetaBlock panels and selected-layer focus

- The MetaBlock Library and Inspector now occupy separate left/right columns. The usable canvas contracts around the active panel, so neither drawer covers layer cards or wires. The former shared `right: 8px` placement for both panels was corrected.
- Added **Focus layer** to the selected layer’s Inspector. It centers the selected card at a useful local zoom without moving or editing the layer. The browser test checks the panel/canvas bounds, focus centering, and zoom level.
- Independent Firefox review verified the `layers` Group still exposes all 27 Tiny Llama layers, ports and shapes; Library/Inspector no longer overlap the graph; pan and zoom work; Focus moved `mlp_residual` from 7% to 45% and centered it in the remaining canvas. Scores: PyTorch visibility **88/100**, MetaBlock usability **90/100**, MetaBlock visual cleanliness **85/100**. The all-layers Fit still falls to 7% with a side panel open, and the header wraps at high zoom; both remain open.
- A separate root-canvas review verified measured Gallery values and the Plotly curve, slider, comparison table, and the three visible root connections. Scores: Gallery provenance **90/100** (values persisted, but the complete run chain was not repeated this iteration), Add/multiselect/Group **82/100**, canvas **87/100**, panel separation **86/100**. The reviewer could select two blocks and open “Create Group from selection,” but the computer-use click on that menu item returned `aborted before dispatch`; a second Group was therefore not claimed as created.
- Validation: full pytest **82 passed** (one dependency deprecation warning), Ruff and JavaScript syntax checks clean. The real-browser test covers a deep graph, drawer reservations, focus, pan and zoom. This iteration improved exploration but still does not meet the 100/100 goal.

### Iteration 10 — compact deep-layer layout

- Deep PyTorch scopes (maximum graph depth ≥ 10) now auto-arrange in six-column serpentine bands, while shallow graphs keep the original left-to-right layout and saved user positions remain preferred. This reduces a long 27-layer chain from a very wide strip to a compact, navigable grid. The shared cable geometry now places arrowheads in the direction of the actual edge, including right-to-left segments.
- The MetaBlock toolbar no longer wraps its controls into multiple rows on narrow windows; it keeps one row and permits horizontal scrolling if necessary.
- Independent Firefox run on a fresh instance: VisionResearch and LanguageResearch ran from the UI; NotebookGallery displayed their actual measurements and FGSM plot/slider; `compare_labs` was explicitly rerun and showed the expected 3×4 DataFrame. Root scores: Gallery provenance **98/100**, root canvas **88/100**, Python interoperability **91/100** (carried from the prior ordinary-Python proof, not rerun this iteration). Group creation and Add/multiselect were not repeated in this pass.
- Independent MetaBlock review found all 27 Tiny Llama layers visible with shapes and ports, no card overlaps, and Fit at **35%** without a panel / **22%** with Inspector. Focus centered `q_proj` and raised zoom to **45%**. Scores: visibility **88/100**, usability **83/100**, canvas cleanliness **82/100**. Remaining issues: long inter-row cables cross parts of the graph and arrowheads were too subtle to visually confirm; panel changes also reflow zoom. Pan and isolated zoom controls were not completed in this review.
- Validation: full pytest suite **82 passed** (one Starlette deprecation warning); targeted browser/appearance tests **6 passed**; Ruff, JavaScript syntax checks, and `git diff --check` clean. The deep browser test verifies the serpentine row transition and Fit bounds. These scores remain below the requested 100/100, so further iteration is needed.

### Iteration 11 — stable MetaBlock camera and readable cable directions

- Corrected the MetaBlock camera’s vertical origin so Fit, zoom and Focus all account for the canvas top inset. Opening/closing Library or Inspector now preserves the same zoom and world center; editing or changing scope no longer forces an accidental global Fit.
- The shared cable router now uses vertical Bézier paths for near-vertical links. MetaBlock wires and arrowheads compensate for camera scale so their strokes stay visible at overview zoom; arrowheads use the accent color.
- Two independent Firefox reviews confirmed the root Gallery and comparison outputs still match the measured runs. One reviewer scored root/Gallery/comparator **96/100**. The second reviewer tested the real 27-layer Tiny Llama scope: visibility **89/100**, usability **87/100**, canvas cleanliness **84/100**. Arrowheads were now visible and correctly directed. The remaining issue is that opening a drawer at 35% preserves zoom but can clip the outermost layers; pressing Fit with the drawer open recalculates to 22%, shows the complete graph, and closing the drawer retains that readable view. Iteration 12 will make that fit happen automatically when a panel first opens.
- Validation: full pytest **82 passed** (one dependency deprecation warning); targeted browser/appearance tests **6 passed**; Ruff, JS syntax checks and `git diff --check` clean. Manual pan was not exercised in this iteration.

### Iteration 12 — fit the graph when a side panel opens

- Opening the first MetaBlock side panel now fits the graph into the newly reduced canvas. Switching between Library and Inspector keeps that scale; closing a panel preserves and recenters the current view. Scope changes and explicit Fit continue to recompute the full view. The deep browser regression verifies all layer cards remain inside the work area after Inspector opens, while Focus stays centered.
- Independent Firefox MetaBlock review on a fresh instance: 27 layers visible; Inspector opening fit the graph from **35% to 22%**, with all cards in the remaining canvas; Fit kept 22%; Library retained that view; Focus `q_proj` zoomed to **45%** and centered it. Scores: visibility **89/100**, usability **86/100**, visual cleanliness **85/100**. The long diagonal/vertical wires still cross rows, though they do not cover cards. Pan and Inspector close were not tested in this review.
- Separate fresh-instance root review ran VisionResearch and LanguageResearch. Their dictionary/figure outputs were visible and connected to Gallery. Root canvas score **70/100**, Python interoperability **78/100** (the reviewer inspected the Group wrapper but did not run it outside Graphimo), Gallery provenance **62/100** because it remained stale and was not rerun in that session; Add/Group was not retested. The earlier iteration 10 live run remains the last complete manual Gallery→comparator validation.
- Validation: full pytest **82 passed** (one Starlette deprecation warning); targeted browser/appearance tests **6 passed**; Ruff, JavaScript syntax checks and diff checks clean. This reduced the drawer clipping risk but did not reach 100/100.
