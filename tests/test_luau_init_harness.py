"""Headless harness: run the real plugin/init.luau under the Luau CLI with a
stubbed Zeron runtime, build the page and fire every handler/tool.

The Luau CLI gives required modules a pristine global environment, so each
test gets a private fixture directory containing the real plugin modules with
a `local ui = require("../luau_harness_runtime").ui` prelude and @ds requires
rewritten to local shims.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DS_COMPONENTS = {
    "text",
    "button",
    "glass",
    "markdown",
    "search_field",
    "context_menu",
    "menu_at",
    "dialog",
    "text_field",
    "badge",
    "empty_state",
    "section_title",
    "icon_button",
    "icon",
    "code_editor",
}
UI_PRELUDE = 'local ui = require("../luau_harness_runtime").ui\n'
DS_REQUIRE = re.compile(r'require\("@ds/([^"]+)"\)')


def _plugin_source(path: Path) -> str:
    source = path.read_text(encoding="utf-8")
    missing_shims = set(DS_REQUIRE.findall(source)) - DS_COMPONENTS
    assert not missing_shims, f"{path.name}: missing DS harness shims for {sorted(missing_shims)}"
    return UI_PRELUDE + DS_REQUIRE.sub(r'require("./ds_\1")', source)


def _generate_harness(workspace: Path) -> Path:
    harness = workspace / ".harness"
    harness.mkdir()
    for path in (ROOT / "tests").glob("luau_harness_*.luau"):
        shutil.copyfile(path, workspace / path.name)
    driver = workspace / "luau_init_harness_driver.luau"
    shutil.copyfile(ROOT / "tests" / driver.name, driver)

    plugin = ROOT / "plugin"
    (harness / "init_entry.luau").write_text(
        _plugin_source(plugin / "init.luau") + "\nreturn true\n", encoding="utf-8"
    )
    (harness / "zeron.luau").write_text(
        'return require("../luau_harness_zeron")\n', encoding="utf-8"
    )
    for path in plugin.glob("*.luau"):
        if path.name not in {"init.luau", "zeron.luau"}:
            (harness / path.name).write_text(_plugin_source(path), encoding="utf-8")
    for component in DS_COMPONENTS:
        (harness / f"ds_{component}.luau").write_text(
            f'local f = require("../luau_harness_ds")\nreturn f("{component}")\n', encoding="utf-8"
        )
    return driver


# ds variant values that have crashed the real host before: Button tones are
# primary|secondary|ghost|accent|danger, IconButton tones are
# normal|quiet|bar|danger (there is no IconButton "secondary").
BUTTON_TONES = {"primary", "secondary", "ghost", "accent", "danger"}
ICON_BUTTON_TONES = {"normal", "quiet", "bar", "danger"}


def test_plugin_uses_only_valid_ds_button_tones() -> None:
    for path in sorted((ROOT / "plugin").glob("*.luau")):
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "IconButton" in line:
                for tone in BUTTON_TONES - ICON_BUTTON_TONES:
                    assert f'"{tone}"' not in line, (
                        f"{path.name}:{lineno}: IconButton has no tone {tone!r} "
                        f"(valid: {sorted(ICON_BUTTON_TONES)}) — this crashes the page build"
                    )
            elif "Button {" in line or "Button{" in line:
                for tone in ICON_BUTTON_TONES - BUTTON_TONES:
                    assert f'"{tone}"' not in line, (
                        f"{path.name}:{lineno}: Button has no tone {tone!r} "
                        f"(valid: {sorted(BUTTON_TONES)})"
                    )


def test_ui_logs_are_not_rehydrated_from_plugin_store() -> None:
    """Large legacy UI logs must not be decoded on every Graphimo startup."""
    init = (ROOT / "plugin" / "init.luau").read_text(encoding="utf-8")
    clear = init.index("saved_logs:set({})")
    page = init.index("zeron.page({")
    assert clear < page, "legacy persisted UI logs must be cleared before Page reads store state"
    assert "local log_entries = ui.use_state({})" in init
    log_start = init.index("local function log(message, level)")
    log_end = init.index("\n\tlocal function ", log_start + 1)
    log_body = init[log_start:log_end]
    assert "saved_logs:set(" not in log_body, (
        "new UI logs must stay in memory, not grow shared storage"
    )
    assert "while #entries > 200" in log_body


def test_canvas_context_menu_is_opened_only_by_interaction_host() -> None:
    source = (ROOT / "plugin" / "init.luau").read_text(encoding="utf-8")
    assert 'local MenuAt = require("@ds/menu_at")' in source
    assert "MenuAt.Host {}," in source
    assert "show_context_menu = show_canvas_menu" in source
    assert "MenuAt.show({ x = at.x, y = at.y" in source
    assert 'key == "contextmenu" or key == "menu"' in source
    assert "host.open_context_menu({" in source
    canvas_start = source.index("-- The canvas is the page;")
    canvas_end = source.index("ui.each(visible_cell_ids, card", canvas_start)
    canvas_surface = source[canvas_start:canvas_end]
    assert "on_press = host.on_press" in canvas_surface
    assert "on_release = host.on_release" in canvas_surface
    assert "ContextMenu {" not in canvas_surface


# The host ships its icon set in the app bundle; an unknown icon name renders
# as nothing and can collapse the IconButton hit area (clicks then fall
# through to whatever is underneath). Validate every literal against the ds.
DS_ICON_SVGS = Path("/Applications/Zeron.app/Contents/Resources/ui/ds/icon_svgs.luau")


def test_plugin_uses_only_valid_ds_icon_names() -> None:
    if not DS_ICON_SVGS.exists():
        pytest.skip("the Zeron app bundle is required to list ds icon names")
    known = set(re.findall(r'\["([^"]+)"\]\s*=', DS_ICON_SVGS.read_text(encoding="utf-8")))
    assert known, "no icon names parsed from the ds bundle"
    for path in sorted((ROOT / "plugin").glob("*.luau")):
        # Theme.categories stores Graphimo Logo.roles keys, not Design System
        # icon names. They are resolved by Logo.roles in the renderer.
        if path.name == "theme.luau":
            continue
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            # Only icon props passed to ds components; plain data tables (e.g.
            # Theme.categories) reference Logo.roles keys, not ds icons.
            if not re.search(r"\b(IconButton|EmptyState|Icon)\b", line) and not re.search(
                r"\bicon\s*=", line
            ):
                continue
            for name in re.findall(r'icon\s*=\s*"([^"]+)"', line):
                assert name in known, (
                    f"{path.name}:{lineno}: unknown ds icon {name!r} — the button "
                    f"renders no glyph and its hit area can collapse"
                )


def test_read_only_actions_match_service() -> None:
    """plugin read_only_actions must mirror graphimo/service/sessions.py
    _READ_ONLY_ACTIONS, or read-only actions (e.g. metablock.project) retrigger
    refreshes in a loop."""
    service = (ROOT / "graphimo" / "service" / "sessions.py").read_text(encoding="utf-8")
    block = re.search(r"_READ_ONLY_ACTIONS = \{(.*?)\}", service, re.S)
    assert block, "could not parse _READ_ONLY_ACTIONS from sessions.py"
    service_actions = set(re.findall(r'"([^"]+)"', block.group(1)))
    init = (ROOT / "plugin" / "init.luau").read_text(encoding="utf-8")
    plugin_block = re.search(r"local read_only_actions = \{(.*?)\n\t\}", init, re.S)
    assert plugin_block, "could not parse read_only_actions from init.luau"
    plugin_actions = set(re.findall(r'\["([^"]+)"\]', plugin_block.group(1)))
    # The service list is the source of truth; the plugin may mark additional
    # actions read-only (e.g. component.refresh_instances, which it handles
    # explicitly), but must never miss one — that causes refresh loops.
    missing = service_actions - plugin_actions
    assert not missing, f"read_only_actions missing vs service: {sorted(missing)}"


def test_card_geometry_scales_with_zoom() -> None:
    """The card container is zoom-scaled, so its structural rows must be too —
    otherwise port dots drawn from world-space Canvas.port diverge from the
    rendered rows at any zoom != 1."""
    init = (ROOT / "plugin" / "init.luau").read_text(encoding="utf-8")
    assert "Canvas.header_height * zoom" in init, "card header must scale with zoom"
    assert "Canvas.port_row * zoom" in init, "card port rows must scale with zoom"


def test_card_quick_actions_stay_compact_and_delete_remains_available() -> None:
    """Run, Open code and Delete stay directly visible on selected cards.

    At smaller zooms, the card toolbar is hidden; all actions remain available
    through the existing block context menu.
    """
    init = (ROOT / "plugin" / "init.luau").read_text(encoding="utf-8")
    card_start = init.index("local function card(id)")
    card_end = init.index("-- Port rows:", card_start)
    header = init[card_start:card_end]
    assert "zoom:get() >= 0.85" in header, (
        "native toolbar should only show when header can contain it"
    )
    assert 'IconButton { icon = "trash-bin-minimalistic", label = "Delete"' in header, (
        "Delete must stay directly visible inside the selected card's header"
    )
    assert 'IconButton { icon = "action-play", label = "Run"' in header
    assert 'IconButton { icon = "file-code", label = "Open code"' in header
    assert 'more-horizontal", label = "Block actions"' not in header

    # Installed DS tokens: sm buttons are 22pt; card/header scale with zoom.
    # At the 85% visibility threshold, the three visible 22pt actions fit beside
    # the logo and paddings.
    zoom = 0.85
    card_width = 260 * zoom
    header_height = 64 * zoom
    required_width = 3 + 2 * 12 + 28 + 3 * 8 + 3 * 22 + 2 * 4
    required_height = 2 * 12 + 22
    assert card_width >= required_width, "visible controls must fit inside the card width"
    assert header_height >= required_height, "visible controls must fit inside the header height"

    context_menu = (ROOT / "plugin" / "canvas_context_menu.luau").read_text(encoding="utf-8")
    assert (
        'label = "Delete", icon = "trash-bin-minimalistic", on_select = actions.delete'
        in context_menu
    ), "Delete must stay available from the block context menu at smaller zooms"


def test_code_panel_autosaves_and_exposes_run_without_save_button() -> None:
    init = (ROOT / "plugin" / "init.luau").read_text(encoding="utf-8")
    start = init.index("active_code_editor_commands.panel = function()")
    end = init.index(
        "\n\treturn ui.column { w_full = true, h_full = true, min_h = 0, gap = 0,", start
    )
    panel = init[start:end]
    assert 'return if code_dirty:get() then "Auto-saving…" else "Saved"' in panel
    assert 'icon = "action-play", label = "Run block"' in panel
    assert '"Save" end' not in panel, "autosave replaces the manual Save button"
    assert "local editor_commands = {}" in panel and "commands = editor_commands" in panel
    assert "local function run_open_code()" in panel
    assert "run_state.run_after_save:set(true)" in panel
    assert "run_selected(cell_id)" in panel
    assert (
        "code_saved:set(before)" in panel
        and "code_dirty:set(code_buffer:peek() ~= before)" in panel
    )
    assert 'ui.show(code_conflict, Button { "Reload latest"' in panel, (
        "a conflict must expose Reload latest and block a stale retry"
    )


def test_block_save_synchronizes_live_component_before_run() -> None:
    init = (ROOT / "plugin" / "init.luau").read_text(encoding="utf-8")
    save_start = init.index("local function save_code(source)")
    save_end = init.index("active_code_editor_commands.persist = save_code", save_start)
    save_body = init[save_start:save_end]
    run_start = init.index("run_selected = function(target_cell_id)")
    run_end = init.index("delete_selected = function(target_cell_id", run_start)
    run_body = init[run_start:run_end]

    assert "Service.save_component_function(zeron, path, args)" in save_body
    assert (
        'action = if rename then "component.function.rename" else "component.function.save"'
        in save_body
    )
    assert (
        "value.kernel_sync" in save_body
        and "run_state.component_sync_pending:set(true)" in save_body
    )
    assert "code_save_busy:peek()" in run_body
    assert '"component.refresh_instances"' in run_body
    assert "run_state.component_sync_pending:set(false)\n\t\t\t\tsubmit_run()" in run_body


def test_code_and_title_autosave_are_wired_to_the_core_layout() -> None:
    init = (ROOT / "plugin" / "init.luau").read_text(encoding="utf-8")
    auto_save = (ROOT / "plugin" / "auto_save.luau").read_text(encoding="utf-8")
    title_editor = (ROOT / "plugin" / "title_editor.luau").read_text(encoding="utf-8")
    assert "AutoSave.attach(ui, {" in init and "delay = 900" in init
    assert "options.save(latest)" in auto_save and "mine ~= generation" in auto_save
    assert "TitleEditor {" in init and "save_positions(function(ok, err)" in init
    assert (
        "ui.after(700" in title_editor
        and "on_commit = function(value) persist(value) end" in title_editor
    )
    assert "title" in (ROOT / "graphimo" / "metablocks.py").read_text(encoding="utf-8")


def test_run_panel_state_is_grouped_in_the_register_limited_page_scope() -> None:
    init = (ROOT / "plugin" / "init.luau").read_text(encoding="utf-8")
    assert "local run_state = {" in init
    assert "entries = ui.use_state({}), focus = ui.use_state(true)" in init
    assert (
        "run_after_save = ui.use_state(false), component_sync_pending = ui.use_state(false)" in init
    )
    for local_name in (
        "run_log_entries",
        "run_log_focus",
        "code_run_after_save",
        "component_sync_pending",
    ):
        assert f"local {local_name} =" not in init, (
            f"keep {local_name} grouped: the Zeron page scope is near its 200-register limit"
        )


def test_text_monospace_uses_the_supported_style_variant() -> None:
    init = (ROOT / "plugin" / "init.luau").read_text(encoding="utf-8")
    assert "mono = true" not in init, "Text accepts style='mono', not a mono boolean prop"
    assert init.count('style = "mono"') >= 2


def test_async_responses_have_generation_guards() -> None:
    """Stale async responses (old notebook poll, old refresh) must be dropped."""
    init = (ROOT / "plugin" / "init.luau").read_text(encoding="utf-8")
    assert "mine ~= refresh_generation" in init, "refresh callbacks must check the generation token"
    assert "generation ~= notebook_generation" in init, (
        "wait_for_notebook must check the notebook generation"
    )


def test_save_positions_captures_forward_declared_clone_helper() -> None:
    """Luau locals are lexical: a local declared later is not captured earlier."""
    init = (ROOT / "plugin" / "init.luau").read_text(encoding="utf-8")
    declaration = init.index("local clone_positions\n")
    save_function = init.index("local function save_positions(done)")
    helper_assignment = init.index("clone_positions = function(value)")
    helper_use = init.index("local layout = clone_positions(positions:peek())")
    assert declaration < save_function < helper_use < helper_assignment, (
        "save_positions must capture the forward-declared local clone_positions"
    )
    assert "local function clone_positions(value)" not in init, (
        "a later local function declaration would shadow the forward reference"
    )


def test_marimo_kernel_is_attached_before_notebook_inspection() -> None:
    """A displayed notebook path is not proof that Graphimo has a live port.

    Attaching through telemetry_config must precede notebook.inspect, and the
    reconnect callback must wait for refresh_graph to finish that attach path.
    """
    init = (ROOT / "plugin" / "init.luau").read_text(encoding="utf-8")
    refresh_start = init.index("refresh_graph = function(on_session_ready)")
    refresh_end = init.index("local function save_positions(done)", refresh_start)
    refresh = init[refresh_start:refresh_end]

    inspect_function = refresh.index("local function inspect_after_attach()")
    inspect_action = refresh.index('"notebook.inspect"', inspect_function)
    attach_call = refresh.index("Service.attach_live_kernel(zeron, graph_path")
    inspect_call = refresh.index("inspect_after_attach()", attach_call)
    assert inspect_function < inspect_action < attach_call < inspect_call, (
        "refresh_graph must define the inspection callback, attach the live port, "
        "then invoke inspection only from successful attachment"
    )
    assert inspect_call > attach_call, (
        "notebook.inspect must only run from the successful kernel-attach callback"
    )

    tool_start = init.index('zeron.tool({ name = "graphimo_inspect"')
    tool_end = init.index('zeron.tool({ name = "graphimo_execute"', tool_start)
    inspect_tool = init[tool_start:tool_end]
    tool_attach = inspect_tool.index("Service.attach_live_kernel(")
    tool_inspect = inspect_tool.index('"notebook.inspect"')
    assert tool_attach < tool_inspect, (
        "the agent-facing graphimo_inspect tool must attach before inspecting cells"
    )

    wait_start = init.index("local function wait_for_notebook(")
    start_start = init.index("start_notebook = function(", wait_start)
    wait_block = init[wait_start:start_start]
    start_end = init.index("\n\tlocal function choose_notebook()", start_start)
    notebook_start = init[start_start:start_end]
    assert "refresh_graph(on_session_ready)" in wait_block, (
        "finding the live marimo session must resume Add only after refresh_graph attaches it"
    )
    assert "attempt + 1, generation, on_session_ready" in wait_block, (
        "the reconnect callback must survive every session polling retry"
    )
    assert "Service.open_live_kernel(zeron, path, started.url" in notebook_start, (
        "a fresh headless marimo server needs a real session transport before Graphimo can inspect it"
    )
    assert (
        "session_id:set(attached.session_id)" in notebook_start
        and "refresh_graph(on_session_ready)" in notebook_start
    ), "the returned marimo session must be installed into UI state before the graph refresh"

    add_start = init.index("local function add_empty_block(")
    add_end = init.index("add_selected_component = function(", add_start)
    add_flow = init[add_start:add_end]
    assert "Service.attach_live_kernel(zeron, path" in add_flow and "perform_add" in add_flow, (
        "Add must attach the live port before notebook.add_cell when the path came from UI state"
    )


def test_hit_testing_uses_visible_cells_and_tool_invariants() -> None:
    init = (ROOT / "plugin" / "init.luau").read_text(encoding="utf-8")
    interaction = (ROOT / "plugin" / "interaction.luau").read_text(encoding="utf-8")
    host = (ROOT / "plugin" / "interaction_host.luau").read_text(encoding="utf-8")
    assert "local function interactive_cells()" in init
    assert "interactive_cells()" in host, "hit-testing must only see visible cells"
    assert 'if tool ~= "add" then st.armed = nil end' in interaction, (
        "the reducer must enforce tool ~= 'add' => armed == nil"
    )
    assert "InteractionHost.attach" in init, (
        "init.luau must route events through the interaction host"
    )
    draw_call = re.search(r"Canvas\.draw_edges\(c,[^\n]*", init)
    assert draw_call and "pending" in draw_call.group(0), "draw_edges must receive the pending wire"


def test_interaction_state_machine_scenarios() -> None:
    """Drive plugin/interaction.luau through sequential event scenarios and
    assert on final state + emitted effects (not on source text)."""
    luau = shutil.which("luau")
    if luau is None:
        pytest.skip("the Luau CLI is required for the interaction tests")
    result = subprocess.run(
        [luau, "tests/test_interaction.luau"],
        cwd=ROOT,
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0 and "INTERACTION_OK" in result.stdout, (
        f"interaction scenarios failed:\n{result.stdout}\n{result.stderr}"
    )


def test_history_stack_detaches_actions_from_frozen_reactive_state() -> None:
    """Undo/redo mutates transient action fields; reactive state values are frozen."""
    luau = shutil.which("luau")
    if luau is None:
        pytest.skip("the Luau CLI is required for history stack scenarios")
    result = subprocess.run(
        [luau, "tests/test_history_stack.luau"],
        cwd=ROOT,
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0 and "HISTORY_STACK_OK" in result.stdout, (
        f"history stack scenarios failed:\n{result.stdout}\n{result.stderr}"
    )


def test_block_clipboard_reads_and_validates_graphimo_envelopes() -> None:
    luau = shutil.which("luau")
    if luau is None:
        pytest.skip("the Luau CLI is required for clipboard envelope tests")
    result = subprocess.run(
        [luau, "tests/test_block_clipboard.luau"],
        cwd=ROOT,
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0 and "BLOCK_CLIPBOARD_OK" in result.stdout, (
        f"block clipboard scenarios failed:\n{result.stdout}\n{result.stderr}"
    )


def test_canvas_context_menu_scenarios() -> None:
    """Exercise the actual grid/block menu model and verify each entry wires
    to the action supplied by the Graphimo page."""
    luau = shutil.which("luau")
    if luau is None:
        pytest.skip("the Luau CLI is required for the context menu scenarios")
    result = subprocess.run(
        [luau, "tests/test_canvas_context_menu.luau"],
        cwd=ROOT,
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0 and "CANVAS_CONTEXT_MENU_OK" in result.stdout, (
        f"canvas context menu scenarios failed:\n{result.stdout}\n{result.stderr}"
    )


def test_snapshot_normalizer_scenarios() -> None:
    """Hydrate missing notebook envelope metadata without losing graph data."""
    luau = shutil.which("luau")
    if luau is None:
        pytest.skip("the Luau CLI is required for the snapshot scenarios")
    result = subprocess.run(
        [luau, "tests/test_snapshot_normalizer.luau"],
        cwd=ROOT,
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0 and "SNAPSHOT_NORMALIZER_OK" in result.stdout, (
        f"snapshot normalization scenarios failed:\n{result.stdout}\n{result.stderr}"
    )


def test_code_editor_save_scenarios() -> None:
    """Exercise guarded editor save, success callbacks and conflict reload."""
    luau = shutil.which("luau")
    if luau is None:
        pytest.skip("the Luau CLI is required for code editor scenarios")
    result = subprocess.run(
        [luau, "tests/test_code_editor_save.luau"],
        cwd=ROOT,
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0 and "CODE_EDITOR_SAVE_OK" in result.stdout, (
        f"code editor save scenarios failed:\n{result.stdout}\n{result.stderr}"
    )


def test_cell_title_handles_deleted_editor_target() -> None:
    """A code drawer can outlive a cell refresh; rendering its title must not crash."""
    luau = shutil.which("luau")
    if luau is None:
        pytest.skip("the Luau CLI is required for cell title scenarios")
    result = subprocess.run(
        [luau, "tests/test_cell_title.luau"],
        cwd=ROOT,
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0 and "CELL_TITLE_OK" in result.stdout, (
        f"cell title scenarios failed:\n{result.stdout}\n{result.stderr}"
    )


def test_output_view_rich_output_helpers() -> None:
    """Output kind priority, aligned table text and bounded JSON previews."""
    luau = shutil.which("luau")
    if luau is None:
        pytest.skip("the Luau CLI is required for output view scenarios")
    result = subprocess.run(
        [luau, "tests/test_output_view.luau"],
        cwd=ROOT,
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0 and "OUTPUT_VIEW_OK" in result.stdout, (
        f"output view scenarios failed:\n{result.stdout}\n{result.stderr}"
    )


def test_safe_action_contains_and_reports_ui_failures() -> None:
    luau = shutil.which("luau")
    if luau is None:
        pytest.skip("the Luau CLI is required for UI action guard tests")
    result = subprocess.run(
        [luau, "tests/test_safe_action.luau"],
        cwd=ROOT,
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0 and "SAFE_ACTION_OK" in result.stdout, (
        f"safe action scenarios failed:\n{result.stdout}\n{result.stderr}"
    )


def test_safe_observe_contains_async_transport_and_callback_failures() -> None:
    luau = shutil.which("luau")
    if luau is None:
        pytest.skip("the Luau CLI is required for async transport guard tests")
    result = subprocess.run(
        [luau, "tests/test_safe_observe.luau"],
        cwd=ROOT,
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0 and "SAFE_OBSERVE_OK" in result.stdout, (
        f"safe observe scenarios failed:\n{result.stdout}\n{result.stderr}"
    )


def test_scope_layout_scenarios() -> None:
    """Keep same-scope positions through refresh and clear them on transition."""
    luau = shutil.which("luau")
    if luau is None:
        pytest.skip("the Luau CLI is required for scope layout scenarios")
    result = subprocess.run(
        [luau, "tests/test_scope_layout.luau"],
        cwd=ROOT,
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0 and "SCOPE_LAYOUT_OK" in result.stdout, (
        f"scope layout scenarios failed:\n{result.stdout}\n{result.stderr}"
    )


def test_panel_drawer_scenarios() -> None:
    """Opening Library and Code/Logs switches one exclusive drawer slot."""
    luau = shutil.which("luau")
    if luau is None:
        pytest.skip("the Luau CLI is required for panel drawer scenarios")
    result = subprocess.run(
        [luau, "tests/test_panel_drawers.luau"],
        cwd=ROOT,
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0 and "PANEL_DRAWERS_OK" in result.stdout, (
        f"panel drawer scenarios failed:\n{result.stdout}\n{result.stderr}"
    )


def test_interaction_host_executes_effects() -> None:
    """Drive the real interaction host with a controlled ctx and assert the
    effects actually execute (add called once, history on drag, rollback on
    escape, right-click vs right-drag, marquee, wheel). Catches wiring bugs
    the pure reducer tests cannot see (e.g. nil deps at attach time)."""
    luau = shutil.which("luau")
    if luau is None:
        pytest.skip("the Luau CLI is required for the interaction host tests")
    result = subprocess.run(
        [luau, "tests/test_interaction_host.luau"],
        cwd=ROOT,
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0 and "INTERACTION_HOST_OK" in result.stdout, (
        f"interaction host tests failed:\n{result.stdout}\n{result.stderr}"
    )


def test_pending_paste_projection_lifecycle() -> None:
    """Pending paste survives stale inspect, reconciles, and cannot revive after delete."""
    luau = shutil.which("luau")
    if luau is None:
        pytest.skip("the Luau CLI is required for pending paste scenarios")
    result = subprocess.run(
        [luau, "tests/test_pending_paste_cells.luau"],
        cwd=ROOT,
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0 and "PENDING_PASTE_CELLS_OK" in result.stdout, (
        f"pending paste scenarios failed:\n{result.stdout}\n{result.stderr}"
    )


def test_luau_init_harness_builds_page_and_survives_handlers(tmp_path: Path) -> None:
    luau = shutil.which("luau")
    if luau is None:
        pytest.skip("the Luau CLI is required for the init harness")
    driver = _generate_harness(tmp_path)
    result = subprocess.run(
        [luau, driver.name],
        cwd=tmp_path,
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, f"init harness failed:\n{result.stdout}\n{result.stderr}"
    assert "INIT_HARNESS_OK" in result.stdout, result.stdout[-4000:]
