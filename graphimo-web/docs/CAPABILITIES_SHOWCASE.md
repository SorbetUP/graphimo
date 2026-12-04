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
- **NotebookGallery** consumes the measured Vision/MAE/Language reports through three visible input cables. Its table, Plotly robustness curve, slider lookup and JSON output come from those runs; it no longer fabricates standalone example metrics. It also exercises Markdown, HTML, LaTeX and ipywidgets.
- **compare_labs** receives outputs from all three Groups and the gallery through visible graph connections, then builds a compact comparison table.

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
