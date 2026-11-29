"""Headless harness: run the real plugin/init.luau under the Luau CLI with a
stubbed Zeron runtime, build the page and fire every handler/tool.

The Luau CLI gives required modules a pristine global environment, so the
wrapper generates tests/.harness/: a copy of plugin/init.luau with a
`local ui = require("../luau_harness_runtime").ui` prelude and @ds requires
rewritten to local shims, plus the same prelude for every plugin module.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HARNESS = ROOT / "tests" / ".harness"

PLUGIN_MODULES = [
    "marimo_bridge",
    "service_bridge",
    "layout",
    "canvas",
    "base_block",
    "component_library",
    "metablock_projection",
    "presets",
    "logo",
    "theme",
    "tool_adapter",
    "interaction",
    "interaction_host",
]
DS_COMPONENTS = [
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
]
UI_PRELUDE = 'local ui = require("../luau_harness_runtime").ui\n'


def _generate_harness() -> None:
    HARNESS.mkdir(parents=True, exist_ok=True)
    init_source = (ROOT / "plugin" / "init.luau").read_text(encoding="utf-8")
    # The CLI rejects "@ds/..." aliases; point them at local shim files.
    init_source = re.sub(r'require\("@ds/([^"]+)"\)', r'require("./ds_\1")', init_source)
    (HARNESS / "init_entry.luau").write_text(
        UI_PRELUDE + init_source + "\nreturn true\n", encoding="utf-8"
    )
    (HARNESS / "zeron.luau").write_text(
        'return require("../luau_harness_zeron")\n', encoding="utf-8"
    )
    for module in PLUGIN_MODULES:
        source = (ROOT / "plugin" / f"{module}.luau").read_text(encoding="utf-8")
        (HARNESS / f"{module}.luau").write_text(UI_PRELUDE + source, encoding="utf-8")
    for component in DS_COMPONENTS:
        (HARNESS / f"ds_{component}.luau").write_text(
            f'local f = require("../luau_harness_ds")\nreturn f("{component}")\n', encoding="utf-8"
        )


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
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            # Only icon props passed to ds components; plain data tables (e.g.
            # Theme.categories) reference Logo.roles keys, not ds icons.
            if not re.search(r"\b(IconButton|EmptyState|Icon)\b", line):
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


def test_async_responses_have_generation_guards() -> None:
    """Stale async responses (old notebook poll, old refresh) must be dropped."""
    init = (ROOT / "plugin" / "init.luau").read_text(encoding="utf-8")
    assert "mine ~= refresh_generation" in init, "refresh callbacks must check the generation token"
    assert "generation ~= notebook_generation" in init, (
        "wait_for_notebook must check the notebook generation"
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


def test_luau_init_harness_builds_page_and_survives_handlers() -> None:
    luau = shutil.which("luau")
    if luau is None:
        pytest.skip("the Luau CLI is required for the init harness")
    _generate_harness()
    try:
        result = subprocess.run(
            [luau, "tests/luau_init_harness_driver.luau"],
            cwd=ROOT,
            capture_output=True,
            check=False,
            text=True,
            timeout=30,
        )
    finally:
        shutil.rmtree(HARNESS, ignore_errors=True)
    assert result.returncode == 0, f"init harness failed:\n{result.stdout}\n{result.stderr}"
    assert "INIT_HARNESS_OK" in result.stdout, result.stdout[-4000:]
