# Validation — Graphimo Web

## RC1 (historical record)

Environment: Linux x86_64, Python 3.13.5, IPykernel 7.2.0, Jupyter Client 8.8.0, CPU PyTorch. No macOS or Apple GPU validation.

## Executed tests

Separate test runs (unique tests, not duplicate reruns):

| Suite | Passed | Skipped |
|---|---:|---:|
| Alpha regression tests | 19 | 0 |
| V1 integration tests and browser test | 7 | 1 |
| Additional boundary, nested MetaBlock and Plotly tests | 3 | 1 |
| Total | 29 | 2 |

Regression coverage: static ports, multiple instances and outputs, cycles, disabled nodes, source preservation, standalone Python, transactional edits, external source edits, selective execution/cache, actual Matplotlib PNG, snapshots and restoration after kernel restart, restoration following in-place mutation, notebook export, real concurrent subshells sharing object identity, log routing and HTTP API access checks.

V1 coverage: editable group scopes and nested groups, group boundary connections, Python generation, PyTorch MetaBlock generation/execution/inspection, MetaBlock in group, rich output collection and restoration, real kernel widget comm round trip, and actual Plotly MIME output. The ipywidgets package itself was unavailable; the test using that package was skipped. The widget comm protocol test uses a real IPykernel.

JavaScript syntax checks (`node --check`), shell syntax (`bash -n launch.command`) and Python compilation passed. These checks do not establish graphical correctness.

## Blockers and limits

Playwright Chromium navigation to localhost was blocked by the construction environment (`ERR_BLOCKED_BY_ADMINISTRATOR`), so browser end-to-end testing was skipped. No claim of successful frontend rendering or Mac launch. npm registry unavailable; frontend uses static HTML/CSS/JS and SVG, not React Flow or Perspective. TorchLens and vl-convert integrations are not validated here. Arbitrary custom widgets, AnyWidget, GPU execution, general alias restoration, complete original add-on parity and individual execution/snapshots of internal group nodes are not certified.

## Reproduction on macOS

```bash
./launch.command
.venv/bin/python -m pip install -e '.[full,test]'
.venv/bin/python -m playwright install chromium
.venv/bin/python -m pytest -q
```

See README for functional acceptance scenarios. Browser and Mac acceptance remain required before production deployment.


## RC2 — custom JavaScript outputs

- A real IPykernel comm round-trip using a synthetic AnyWidget-protocol model was exercised, including Python-side corrections, binary state and custom messages; the standard widget comm regression and API authentication checks also passed. CSP endpoint and bounded event-journal tests passed.
- The complete core suite was split after the 45-second command timeout (15 tests had emitted pass markers; the remaining four passed in a separate invocation). The full V1 suite was not completed in this environment; three tests emitted pass markers before the command timeout, and targeted standard widget/API tests passed separately.
- The actual `anywidget` and `ipywidgets` packages were unavailable in the build environment; installing from the configured package index failed. `test_actual_anywidget_optional` is included but skipped here.
- The new end-to-end browser test (`test_custom_browser`) attempts to mount a custom JavaScript view, click twice, verify the Python-side corrections, and render an IPython JavaScript MIME output. It was skipped because local navigation is blocked by the browser administrator policy. No actual browser/widget rendering or Mac launch is certified.
- Node.js module syntax checks, Python compilation and shell syntax checks are included in validation. The AFM host is deliberately not a full JupyterLab widget manager: arbitrary legacy AMD/RequireJS extensions, nested AFM composition and experimental RPC are not certified. Network access requires explicit consent; arbitrary notebook Python remains trusted code.

## RC3 — refactorisation

Tests exécutés en invocations ciblées (pas de suite complète unique) : tests statiques et API du Core, exécution/cache/snapshots, subshells et partage d'objets, groupes imbriqués et frontières, MetaBlocks PyTorch, sorties notebook et protocole comm, ainsi que tests de maintenance. Les tests AnyWidget et ipywidgets réels sont encore conditionnés à leurs dépendances ; le navigateur de construction reste soumis à sa politique de navigation locale. Deux suites ont atteint la limite de durée de la commande et ne sont pas comptées comme validations complètes. Un test de concurrence avec exception a initialement bloqué ; la création des subshells avant les exécutions a permis de réussir le test ciblé et les régressions de concurrence, sans établir l'absence de tous les risques de concurrence.

## RC4 — portage visuel

- 13 tests ciblés Core/API/maintenance : réussis (10 autres tests désélectionnés).
- 2 tests statiques frontend (identifiants HTML, assets SVG et dimensions de référence) : réussis.
- Vérification syntaxique de tous les modules JS et du lanceur Bash : réussie.
- `test_browser.py` : ignoré, navigation locale bloquée par la politique Chromium.
- Pas de modification des modules Python de fonctionnement, vérifiés byte à byte avec RC3 avant le bump de version. Pas de nouvelle validation macOS ni validation visuelle.
- Les limitations fonctionnelles RC3 demeurent. Détails et correspondances : `APPEARANCE.md`.

## RC5 — reprise du portage visuel

- Suite complète RC4 exécutée sur l'arbre RC5 : 38 réussites, 4 ignorés, 0 échec (139,59 s). Les ignorés concernent les parcours navigateur soumis à la politique Chromium et les dépendances optionnelles absentes.
- Contrats frontend RC5 : 4 réussites (dont 2 nouveaux tests), couvrant notamment les valeurs des ports, leur invalidation, la géométrie des fils et le périmètre du sélecteur SVG MetaBlock. Les quatre tests ont été rejoués après les derniers changements de présentation.
- Nouveau parcours visuel Chromium à API simulée (`tests/test_visual_browser.py`) : ignoré, navigation bloquée par la politique Chromium. Pas de capture validée.
- Syntaxe de tous les modules JS et du lanceur Bash vérifiée. Le runtime Python (hors numéro de version), les API et les trois modules `renderers.js`, `custom-widgets.js`, `widget-frame.js` sont identiques octet pour octet à RC4.
- Aucune nouvelle dépendance. Pas de validation macOS, de comparaison pixel à pixel avec Zeron ni de certification de l'interactivité navigateur. Les limitations RC4 restent applicables.

Pour lancer le contrôle visuel sur une machine autorisant Chromium :

```bash
mkdir -p screenshots
GRAPHIMO_VISUAL_SCREENSHOTS="$PWD/screenshots" python -m pytest -q tests/test_visual_browser.py
```
