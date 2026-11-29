-- Behavioral tests for the pure interaction state machine (plugin/interaction.luau).
-- Run: luau tests/test_interaction.luau   (from the repo root)
-- Each scenario drives a sequence of events and asserts on the FINAL STATE
-- and the emitted effects — not on source text.

local Interaction = require("../plugin/interaction")

local failures = {}
local function check(name, cond, detail)
	if not cond then
		table.insert(failures, name .. (if detail then (": " .. tostring(detail)) else ""))
	end
end

local function effect_of(effects, kind)
	for _, e in effects or {} do
		if e.type == kind then return e end
	end
	return nil
end

local function has_effect(effects, kind)
	return effect_of(effects, kind) ~= nil
end

local PRESS_OPTS = { middle_pan = true, space_pan = true, session_active = true, in_metablock = false, pan_x = 0, pan_y = 0 }

-- 1. Add pressed, then click on empty grid without choosing: back to select, library closes.
do
	local st = Interaction.new()
	local _, fx1 = Interaction.add_pressed(st)
	check("add sets tool", st.tool == "add", st.tool)
	check("add opens library on nodes", effect_of(fx1, "open_library") and effect_of(fx1, "open_library").category == "nodes")
	local _, fx2 = Interaction.press(st, { button = 0, local_x = 100, local_y = 100, wx = 50, wy = 50 }, nil, PRESS_OPTS)
	check("empty click in add mode leaves add", st.tool == "select", st.tool)
	check("empty click in add mode closes library", has_effect(fx2, "close_library"))
	check("no drag started on empty add click", st.drag == nil)
end

-- 2. Full creation flow: add -> choose block -> click canvas -> placed, back to select.
do
	local st = Interaction.new()
	Interaction.add_pressed(st)
	local _, fx1 = Interaction.library_item_chosen(st, "stdlib.http", "fetch")
	check("choosing arms the block", st.armed ~= nil and st.armed.component_id == "stdlib.http" and st.armed.callable == "fetch")
	check("choosing keeps add tool", st.tool == "add")
	check("choosing closes the library", has_effect(fx1, "close_library"))
	local _, fx2 = Interaction.press(st, { button = 0, local_x = 400, local_y = 300, wx = 200, wy = 150 }, nil, PRESS_OPTS)
	local placed = effect_of(fx2, "place_block")
	check("canvas click places the block", placed ~= nil and placed.x == 200 and placed.y == 150 and placed.component_id == "stdlib.http")
	check("placement returns to select", st.tool == "select")
	check("placement clears armed", st.armed == nil)
end

-- 3. Invariant: switching tool clears any armed block.
do
	local st = Interaction.new()
	Interaction.add_pressed(st)
	Interaction.library_item_chosen(st, "a.b", "c")
	Interaction.tool_selected(st, "pan")
	check("tool pan clears armed", st.armed == nil and st.tool == "pan")
	Interaction.library_item_chosen(st, "a.b", "c")
	Interaction.tool_selected(st, "select")
	check("tool select clears armed", st.armed == nil)
end

-- 4. Closing the library (any way) cancels add mode.
do
	local st = Interaction.new()
	Interaction.add_pressed(st)
	Interaction.library_item_chosen(st, "a.b", "c")
	local _, fx = Interaction.library_toggled(st, false)
	check("library close cancels add", st.tool == "select" and st.armed == nil)
	check("library close notices", has_effect(fx, "notice"))
end

-- 5. Escape from armed placement.
do
	local st = Interaction.new()
	Interaction.add_pressed(st)
	Interaction.library_item_chosen(st, "a.b", "c")
	local _, fx = Interaction.escape(st)
	check("escape clears armed and tool", st.armed == nil and st.tool == "select")
	check("escape notices cancellation", has_effect(fx, "notice"))
end

-- 6. Select + drag on empty background = marquee, not pan.
do
	local st = Interaction.new()
	local _, fx1 = Interaction.press(st, { button = 0, local_x = 10, local_y = 10, wx = 5, wy = 5 }, nil, PRESS_OPTS)
	check("select empty press starts marquee", st.drag ~= nil and st.drag.kind == "marquee")
	check("select empty press deselects", has_effect(fx1, "deselect"))
	local _, fx2 = Interaction.move(st, { button = 0, local_x = 110, local_y = 90, wx = 55, wy = 45 })
	check("marquee tracks the pointer", st.marquee ~= nil and st.marquee.x1 == 55 and st.marquee.y1 == 45, st.marquee and st.marquee.x1)
	check("marquee effect emitted on move", has_effect(fx2, "marquee"))
	local _, fx3 = Interaction.release(st, { button = 0, wx = 55, wy = 45 })
	check("release emits select_marquee", has_effect(fx3, "select_marquee"))
	check("marquee cleared after release", st.drag == nil and st.marquee == nil)
end

-- 7. Pan tool + drag = pan.
do
	local st = Interaction.new()
	Interaction.tool_selected(st, "pan")
	Interaction.press(st, { button = 0, local_x = 10, local_y = 10, wx = 5, wy = 5 }, nil, { middle_pan = true, space_pan = true, session_active = true, in_metablock = false, pan_x = 100, pan_y = 50 })
	check("pan tool drag is pan", st.drag ~= nil and st.drag.kind == "pan")
	local _, fx = Interaction.move(st, { button = 0, local_x = 30, local_y = 25, wx = 15, wy = 12 })
	local p = effect_of(fx, "pan_to")
	check("pan move emits pan_to", p ~= nil and p.x == 120 and p.y == 65, p and (tostring(p.x) .. "," .. tostring(p.y)))
	Interaction.release(st, { button = 0 })
	check("pan release ends drag", st.drag == nil)
end

-- 8a. Right click without moving = context menu, never pan.
do
	local st = Interaction.new()
	local _, fx1 = Interaction.press(st, { button = 2, local_x = 50, local_y = 50 }, nil, PRESS_OPTS)
	check("right press records right-down", st.right ~= nil)
	check("right press emits context_menu", has_effect(fx1, "context_menu"))
	Interaction.move(st, { button = 2, local_x = 51, local_y = 50 })
	check("tiny right move stays a click", st.drag == nil and st.right ~= nil)
	local _, fx2 = Interaction.release(st, { button = 2 })
	check("right release emits context_menu", has_effect(fx2, "context_menu"))
	check("right click never pans", st.drag == nil)
end

-- 8b. Right drag past the threshold = pan, never a context menu.
do
	local st = Interaction.new()
	Interaction.press(st, { button = 2, local_x = 50, local_y = 50 }, nil, PRESS_OPTS)
	local _, fx1 = Interaction.move(st, { button = 2, local_x = 70, local_y = 60 })
	check("right drag past threshold starts pan", has_effect(fx1, "start_right_pan") and st.right == nil and st.drag ~= nil and st.drag.kind == "pan")
	local _, fx2 = Interaction.move(st, { button = 2, local_x = 80, local_y = 60 })
	check("right drag pans", has_effect(fx2, "pan_to"))
	local _, fx3 = Interaction.release(st, { button = 2 })
	check("right drag release is not a context menu", not has_effect(fx3, "context_menu"))
end

-- 9. Space + left drag pans, without changing the persistent tool.
do
	local st = Interaction.new()
	Interaction.space(st, true)
	Interaction.press(st, { button = 0, local_x = 10, local_y = 10, wx = 5, wy = 5 }, nil, PRESS_OPTS)
	check("space+left drag pans", st.drag ~= nil and st.drag.kind == "pan")
	check("space does not change tool", st.tool == "select")
	Interaction.space(st, false)
end

-- 10. Output port press starts a wire; release emits end_wire with the source.
do
	local st = Interaction.new()
	local hit = { type = "output_port", cell_id = "c1", port = "out", variable = "result", output_index = 1 }
	local _, fx1 = Interaction.press(st, { button = 0, local_x = 300, local_y = 80, wx = 260, wy = 40 }, hit, PRESS_OPTS)
	check("output port starts wire drag", st.drag ~= nil and st.drag.kind == "wire" and st.drag.cell_id == "c1")
	check("output port selects the cell", has_effect(fx1, "select"))
	local _, fx2 = Interaction.move(st, { button = 0, local_x = 320, local_y = 120, wx = 280, wy = 80 })
	check("wire move emits cursor", has_effect(fx2, "wire_cursor"))
	local _, fx3 = Interaction.release(st, { button = 0, wx = 280, wy = 80 })
	local w = effect_of(fx3, "end_wire")
	check("wire release emits end_wire", w ~= nil and w.from.cell_id == "c1" and w.from.port == "out" and w.x == 280)
end

-- 11. Double-click on a node opens the inspector.
do
	local st = Interaction.new()
	local _, fx = Interaction.press(st, { button = 0, clicks = 2, local_x = 100, local_y = 100, wx = 50, wy = 50 }, { type = "node", id = "c9" }, PRESS_OPTS)
	check("double click opens inspector", has_effect(fx, "open_inspector"))
	check("node press starts node drag", st.drag ~= nil and st.drag.kind == "node")
end

-- 12. Armed placement wins over a node hit.
do
	local st = Interaction.new()
	Interaction.add_pressed(st)
	Interaction.library_item_chosen(st, "a.b", "c")
	local _, fx = Interaction.press(st, { button = 0, local_x = 100, local_y = 100, wx = 50, wy = 50 }, { type = "node", id = "c9" }, PRESS_OPTS)
	check("armed placement beats node hit", has_effect(fx, "place_block") and st.drag == nil and st.tool == "select")
end

-- 13. Wheel normalization.
do
	local st = Interaction.new()
	local _, fx1 = Interaction.wheel(st, { cmd = true, dy = -120, local_x = 400, local_y = 300 }, { pinch_zoom = true, scroll_pan = true, zoom = 1, width = 800, height = 600 })
	check("cmd+wheel zooms", has_effect(fx1, "zoom_at") and not has_effect(fx1, "pan_by"))
	local _, fx2 = Interaction.wheel(st, { dy = -100 }, { pinch_zoom = true, scroll_pan = true, zoom = 1 })
	check("plain wheel pans when scroll_pan on", has_effect(fx2, "pan_by") and not has_effect(fx2, "zoom_at"))
	local _, fx3 = Interaction.wheel(st, { dy = -100 }, { pinch_zoom = false, scroll_pan = false, zoom = 1 })
	check("both off: wheel does nothing (no implicit zoom)", #fx3 == 0)
	local _, fx4 = Interaction.wheel(st, { dy = -100, shift = true }, { pinch_zoom = true, scroll_pan = true, zoom = 1 })
	local p = effect_of(fx4, "pan_by")
	check("shift+wheel pans horizontally only", p ~= nil and p.dx == -100 and p.dy == 0, p and (tostring(p.dx) .. "/" .. tostring(p.dy)))
	local _, fx5 = Interaction.wheel(st, { dx = 10, dy = -100, ctrl = true }, { pinch_zoom = true, scroll_pan = true, zoom = 1 })
	check("ctrl+trackpad applies zoom only, not pan too", has_effect(fx5, "zoom_at") and not has_effect(fx5, "pan_by"))
end

if #failures > 0 then
	error("INTERACTION TESTS FAILED:\n" .. table.concat(failures, "\n"), 0)
end
print("INTERACTION_OK (" .. 13 .. " scenarios)")
