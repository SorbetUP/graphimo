-- Behavioral tests for the pure interaction state machine (plugin/interaction.luau).
-- Run: luau tests/test_interaction.luau   (from the repo root)
-- Scenarios assert on FINAL STATE and emitted effects, not on source text.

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

local OPTS = { middle_pan = true, space_pan = true, session_active = true, in_metablock = false, pan_x = 0, pan_y = 0, selected = {} }

-- 1. Add is independent of Library. An unarmed click creates an empty Python block.
do
	local st = Interaction.new()
	local _, fx1 = Interaction.add_pressed(st)
	check("add sets tool", st.tool == "add", st.tool)
	check("add does not open library", not has_effect(fx1, "open_library"))
	local _, fx2 = Interaction.press(st, { button = 0, local_x = 100, local_y = 100, wx = 50, wy = 50 }, nil, OPTS)
	check("empty click creates ordinary block", effect_of(fx2, "create_empty_block") ~= nil)
	check("empty click keeps add active", st.tool == "add")
	check("library visibility is untouched", not has_effect(fx2, "close_library"))
	check("no drag on empty add click", st.gesture == nil)
end

-- Add recovers an expired marimo attachment before attempting a mutation.
do
	local st = Interaction.new()
	Interaction.add_pressed(st)
	local opts = table.clone(OPTS)
	opts.session_active = false
	local _, effects = Interaction.press(st, { button = 0, local_x = 120, local_y = 90, wx = 60, wy = 45 }, nil, opts)
	local reconnect = effect_of(effects, "reconnect_notebook")
	check("missing session requests reconnect at canvas world position", reconnect ~= nil and reconnect.x == 60 and reconnect.y == 45)
	check("missing session never creates directly", not has_effect(effects, "create_empty_block"))
	check("MetaBlock scope refuses before reconnect", has_effect(select(2, Interaction.press(st, { button = 0 }, nil, { session_active = false, in_metablock = true })), "notice"))
end

-- 2. Choosing a callable arms persistent Add; multiple canvas clicks place it.
do
	local st = Interaction.new()
	Interaction.add_pressed(st)
	local _, fx1 = Interaction.library_item_chosen(st, "stdlib.http", "fetch")
	check("choosing arms", st.armed ~= nil and st.armed.component_id == "stdlib.http")
	check("choosing keeps add", st.tool == "add")
	check("choosing closes library", has_effect(fx1, "close_library"))
	local _, fx2 = Interaction.press(st, { button = 0, local_x = 400, local_y = 300, wx = 200, wy = 150 }, nil, OPTS)
	local placed = effect_of(fx2, "place_block")
	check("canvas click places", placed ~= nil and placed.x == 200 and placed.y == 150)
	check("add remains armed after place", st.tool == "add" and st.armed ~= nil and st.armed.component_id == "stdlib.http")
	local _, fx3 = Interaction.press(st, { button = 0, local_x = 500, local_y = 350, wx = 250, wy = 175 }, nil, OPTS)
	check("second click places same callable", effect_of(fx3, "place_block") ~= nil and st.tool == "add")
end

-- 3. Invariant: tool switch clears armed.
do
	local st = Interaction.new()
	Interaction.add_pressed(st)
	Interaction.library_item_chosen(st, "a.b", "c")
	Interaction.tool_selected(st, "pan")
	check("pan clears armed", st.armed == nil and st.tool == "pan")
end

-- Controls use the same persistent canvas placement flow as node callables.
do
	local st = Interaction.new()
	local _, choose_fx = Interaction.control_chosen(st, "slider")
	check("control choice arms Add and closes Library", st.tool == "add" and st.armed.kind == "control" and has_effect(choose_fx, "close_library"))
	local _, place_fx = Interaction.press(st, { button = 0, wx = 120, wy = 80 }, nil, OPTS)
	local placed = effect_of(place_fx, "place_control")
	check("control click carries its kind and position", placed ~= nil and placed.control_kind == "slider" and placed.x == 120 and placed.y == 80)
	check("control placement keeps Add armed", st.tool == "add" and st.armed.kind == "control")
end

-- 4. Library visibility is host-owned and independent from placement state.
do
	local st = Interaction.new()
	Interaction.add_pressed(st)
	local _, choose_fx = Interaction.library_item_chosen(st, "a.b", "c")
	check("choosing a callable closes the panel", has_effect(choose_fx, "close_library"))
	check("library close preserves add", st.tool == "add" and st.armed ~= nil)
end

-- 5. Escape from armed placement: clears armed/tool, closes library, resets space.
do
	local st = Interaction.new()
	Interaction.add_pressed(st)
	Interaction.library_item_chosen(st, "a.b", "c")
	Interaction.space(st, true)
	local _, fx = Interaction.escape(st)
	check("escape clears state", st.armed == nil and st.tool == "select" and st.space == false)
	check("escape closes library when cancelling add", has_effect(fx, "close_library"))
end

-- 6. Select + drag background = marquee (after the threshold); plain click = deselect only.
do
	local st = Interaction.new()
	local _, fx1 = Interaction.press(st, { button = 0, shift = true, local_x = 10, local_y = 10, wx = 5, wy = 5 }, nil, OPTS)
	check("background press is pending", st.gesture ~= nil and st.gesture.kind == "pending_background")
	check("shift press keeps selection", not has_effect(fx1, "deselect"))
	local _, fx2 = Interaction.move(st, { button = 0, local_x = 110, local_y = 90, wx = 55, wy = 45 })
	check("threshold crossing starts marquee", st.gesture.kind == "marquee" and type(st.gesture.rect) == "table")
	local _, fx3 = Interaction.release(st, { button = 0, wx = 60, wy = 50 })
	local sm = effect_of(fx3, "select_marquee")
	check("select_marquee uses release coords", sm ~= nil and sm.rect.x1 == 60 and sm.rect.y1 == 50)
	check("select_marquee additive", sm ~= nil and sm.additive == true)
	check("marquee cleared", st.gesture == nil)
	-- zero-size background click: no marquee, no selection change beyond deselect
	local st2 = Interaction.new()
	local _, bg_click_fx = Interaction.press(st2, { button = 0, local_x = 10, local_y = 10, wx = 5, wy = 5 }, nil, OPTS)
	local _, fx4 = Interaction.release(st2, { button = 0, wx = 5, wy = 5 })
	check("zero-size background click deselects without marquee", has_effect(bg_click_fx, "deselect") and not has_effect(fx4, "select_marquee"))
end

-- 7. Pan tool drag = pan.
do
	local st = Interaction.new()
	Interaction.tool_selected(st, "pan")
	Interaction.press(st, { button = 0, local_x = 10, local_y = 10, wx = 5, wy = 5 }, nil, { middle_pan = true, space_pan = true, session_active = true, in_metablock = false, pan_x = 100, pan_y = 50, selected = {} })
	check("pan drag", st.gesture ~= nil and st.gesture.kind == "pan")
	local _, fx = Interaction.move(st, { button = 0, local_x = 30, local_y = 25, wx = 15, wy = 12 }, { pan_x = 100, pan_y = 50 })
	local p = effect_of(fx, "pan_to")
	check("pan_to", p ~= nil and p.x == 120 and p.y == 65)
	Interaction.release(st, { button = 0 })
	check("pan ends", st.gesture == nil)
end

-- 8a. Right click: NO menu on press, exactly one menu on release, never pan.
do
	local st = Interaction.new()
	local _, fx1 = Interaction.press(st, { button = 2, local_x = 50, local_y = 50 }, nil, OPTS)
	check("right press records pending only", st.gesture ~= nil and st.gesture.kind == "pending_right" and not has_effect(fx1, "context_menu"))
	Interaction.move(st, { button = 2, local_x = 51, local_y = 50 }, {})
	check("tiny right move stays pending", st.gesture ~= nil and st.gesture.kind == "pending_right")
	local _, fx2 = Interaction.release(st, { button = 2, x = 150, y = 250, local_x = 50, local_y = 50 })
	check("exactly one menu on release", has_effect(fx2, "context_menu"))
	local menu = effect_of(fx2, "context_menu")
	check("menu effect carries pointer coordinates", menu ~= nil and menu.x == 150 and menu.y == 250 and menu.local_x == 50 and menu.local_y == 50)
	check("right click never pans", st.gesture == nil)
end

-- Keyboard menu invocation uses the same explicit, self-contained effect.
do
	local st = Interaction.new()
	local _, effects = Interaction.context_menu(st, { x = 310, y = 420, local_x = 20, local_y = 30 })
	local menu = effect_of(effects, "context_menu")
	check("keyboard context menu carries anchor coordinates", menu ~= nil and menu.x == 310 and menu.y == 420 and menu.local_x == 20 and menu.local_y == 30)
end

-- 8b. Right drag past threshold = pan immediately (first delta applied), no menu on release.
do
	local st = Interaction.new()
	Interaction.press(st, { button = 2, local_x = 50, local_y = 50 }, nil, OPTS)
	local _, fx1 = Interaction.move(st, { button = 2, local_x = 70, local_y = 60 }, { pan_x = 0, pan_y = 0 })
	check("threshold crossing starts pan with immediate delta", st.gesture ~= nil and st.gesture.kind == "pan")
	local p = effect_of(fx1, "pan_to")
	check("first right-drag delta applied", p ~= nil and p.x == 20 and p.y == 10, p and (tostring(p.x) .. "," .. tostring(p.y)))
	local _, fx2 = Interaction.release(st, { button = 2 })
	check("right drag release: no menu", not has_effect(fx2, "context_menu"))
end

-- 9. Space + left drag pans without changing the persistent tool.
do
	local st = Interaction.new()
	Interaction.space(st, true)
	Interaction.press(st, { button = 0, local_x = 10, local_y = 10, wx = 5, wy = 5 }, nil, OPTS)
	check("space+left pans", st.gesture ~= nil and st.gesture.kind == "pan")
	check("tool unchanged", st.tool == "select")
end

-- 10. Middle button: pan when enabled, fully ignored when disabled.
do
	local st = Interaction.new()
	Interaction.press(st, { button = 1, local_x = 10, local_y = 10, wx = 5, wy = 5 }, nil, OPTS)
	check("middle pans when enabled", st.gesture ~= nil and st.gesture.kind == "pan")
	local st2 = Interaction.new()
	local _, fx = Interaction.press(st2, { button = 1, local_x = 10, local_y = 10, wx = 5, wy = 5 }, { type = "node", id = "c1" }, { middle_pan = false, space_pan = true, session_active = true, in_metablock = false, pan_x = 0, pan_y = 0, selected = {} })
	check("middle ignored when disabled (no select/place/drag)", st2.gesture == nil and #fx == 0)
end

-- 11. Wire: output port press -> wire drag -> release carries source.
do
	local st = Interaction.new()
	local hit = { type = "output_port", cell_id = "c1", port = "out", variable = "result", output_index = 1 }
	local _, fx1 = Interaction.press(st, { button = 0, local_x = 300, local_y = 80, wx = 260, wy = 40 }, hit, OPTS)
	check("wire drag starts", st.gesture ~= nil and st.gesture.kind == "wire")
	check("port press selects", has_effect(fx1, "select"))
	local _, fx3 = Interaction.release(st, { button = 0, wx = 280, wy = 80 })
	local w = effect_of(fx3, "end_wire")
	check("end_wire carries source", w ~= nil and w.from.cell_id == "c1" and w.from.port == "out")
end

-- 12. Double-click node opens code; node press on unselected node selects, on selected keeps multi.
do
	local st = Interaction.new()
	local _, fx = Interaction.press(st, { button = 0, clicks = 2, local_x = 100, local_y = 100, wx = 50, wy = 50 }, { type = "node", id = "c9" }, OPTS)
	check("double click opens code", has_effect(fx, "open_code"))
	check("node press is pending, not yet a drag", st.gesture ~= nil and st.gesture.kind == "pending_node")
	local _, fxm = Interaction.move(st, { button = 0, local_x = 130, local_y = 130, wx = 80, wy = 80 })
	check("threshold crossing starts the node drag", st.gesture.kind == "node" and has_effect(fxm, "start_node_drag"))
	local _, fxr = Interaction.release(st, { button = 0, wx = 80, wy = 80 })
	check("node drag release emits end intent", effect_of(fxr, "end_node_drag") ~= nil)
	local st2 = Interaction.new()
	local opts2 = { middle_pan = true, space_pan = true, session_active = true, in_metablock = false, pan_x = 0, pan_y = 0, selected = { c9 = true, c8 = true } }
	local _, fx2 = Interaction.press(st2, { button = 0, local_x = 100, local_y = 100, wx = 50, wy = 50 }, { type = "node", id = "c9" }, opts2)
	check("already-selected node keeps multi-selection (no select effect)", not has_effect(fx2, "select") and st2.gesture ~= nil)
end

-- 13. Armed placement wins over a node hit.
do
	local st = Interaction.new()
	Interaction.add_pressed(st)
	Interaction.library_item_chosen(st, "a.b", "c")
	local _, fx = Interaction.press(st, { button = 0, local_x = 100, local_y = 100, wx = 50, wy = 50 }, { type = "node", id = "c9" }, OPTS)
	check("placement beats node hit and keeps Add active", has_effect(fx, "place_block") and st.gesture == nil and st.tool == "add")
end

-- 14. Gesture ownership: second press ignored (even while a right click is pending);
-- wrong-button release ignored; unknown buttons ignored entirely.
do
	local st = Interaction.new()
	Interaction.press(st, { button = 0, local_x = 10, local_y = 10, wx = 5, wy = 5 }, { type = "node", id = "c1" }, OPTS)
	local drag_before = st.gesture
	Interaction.press(st, { button = 1, local_x = 99, local_y = 99, wx = 1, wy = 1 }, nil, OPTS)
	check("second button press ignored", st.gesture == drag_before)
	Interaction.release(st, { button = 1, wx = 1, wy = 1 })
	check("wrong-button release keeps gesture", st.gesture == drag_before)
	Interaction.release(st, { button = 0, wx = 5, wy = 5 })
	check("owner release ends gesture", st.gesture == nil)
	-- right pending blocks a left press
	local st2 = Interaction.new()
	Interaction.press(st2, { button = 2, local_x = 50, local_y = 50 }, nil, OPTS)
	Interaction.press(st2, { button = 0, local_x = 60, local_y = 60, wx = 30, wy = 30 }, { type = "node", id = "c1" }, OPTS)
	check("left press ignored while right pending", st2.gesture ~= nil and st2.gesture.kind == "pending_right")
	Interaction.release(st2, { button = 0, wx = 30, wy = 30 })
	check("left release does not cancel right pending", st2.gesture ~= nil and st2.gesture.kind == "pending_right")
	local _, fx = Interaction.release(st2, { button = 2 })
	check("right release then emits the menu", has_effect(fx, "context_menu"))
	-- unknown button
	local st3 = Interaction.new()
	local _, fx3 = Interaction.press(st3, { button = 7, local_x = 1, local_y = 1, wx = 1, wy = 1 }, { type = "node", id = "c1" }, OPTS)
	check("unknown button ignored", st3.gesture == nil and #fx3 == 0)
end

-- 15. Escape during a real node drag (after threshold) emits rollback data; a plain pending click just clears.
do
	local st = Interaction.new()
	Interaction.press(st, { button = 0, local_x = 10, local_y = 10, wx = 5, wy = 5 }, { type = "node", id = "c1" }, OPTS)
	Interaction.move(st, { button = 0, local_x = 30, local_y = 30, wx = 25, wy = 25 }) -- past threshold -> node drag
	check("drag started", st.gesture.kind == "node")
		local _, fx = Interaction.escape(st)
	local c = effect_of(fx, "cancel_node_drag")
	check("escape during node drag emits rollback intent", c ~= nil)
	check("escape clears drag", st.gesture == nil)
	local st2 = Interaction.new()
	Interaction.press(st2, { button = 0, local_x = 10, local_y = 10, wx = 5, wy = 5 }, { type = "node", id = "c1" }, OPTS)
	local _, fx2 = Interaction.escape(st2)
	check("escape on pending click: no rollback", not has_effect(fx2, "cancel_node_drag") and st2.gesture == nil)
end

-- 16. Tool switch during a real node drag cancels with rollback.
do
	local st = Interaction.new()
	Interaction.press(st, { button = 0, local_x = 10, local_y = 10, wx = 5, wy = 5 }, { type = "node", id = "c1" }, OPTS)
	Interaction.move(st, { button = 0, local_x = 30, local_y = 30, wx = 25, wy = 25 })
	st.gesture.before_positions = { c1 = { x = 5, y = 5 } }
	local _, fx = Interaction.tool_selected(st, "pan")
	check("tool switch cancels drag with rollback", has_effect(fx, "cancel_node_drag") and st.gesture == nil and st.tool == "pan")
end

-- 17. Wheel normalization + sign convention (dy>0 scrolls content up => pan_y - dy).
do
	local st = Interaction.new()
	local _, fx1 = Interaction.wheel(st, { cmd = true, dy = -120, local_x = 400, local_y = 300 }, { pinch_zoom = true, scroll_pan = true, zoom = 1, width = 800, height = 600 })
	check("cmd+wheel zooms only", has_effect(fx1, "zoom_at") and not has_effect(fx1, "pan_by"))
	local _, fx2 = Interaction.wheel(st, { dy = 100 }, { pinch_zoom = true, scroll_pan = true, zoom = 1 })
	local p = effect_of(fx2, "pan_by")
	check("plain wheel pans, dy sign normalized", p ~= nil and p.dy == -100 and p.dx == 0, p and (tostring(p.dx) .. "/" .. tostring(p.dy)))
	local _, fx3 = Interaction.wheel(st, { dy = -100 }, { pinch_zoom = false, scroll_pan = false, zoom = 1 })
	check("both off: no effect", #fx3 == 0)
	local _, fx4 = Interaction.wheel(st, { dy = 100, shift = true }, { pinch_zoom = true, scroll_pan = true, zoom = 1 })
	local p4 = effect_of(fx4, "pan_by")
	check("shift+wheel horizontal only", p4 ~= nil and p4.dx == -100 and p4.dy == 0)
	local _, fx5 = Interaction.wheel(st, { dx = 10, dy = -100, meta = true }, { pinch_zoom = true, scroll_pan = true, zoom = 1 })
	check("meta+wheel zooms, no double pan", has_effect(fx5, "zoom_at") and not has_effect(fx5, "pan_by"))
end

-- 18. reset clears everything (notebook/scope switch).
do
	local st = Interaction.new()
	Interaction.add_pressed(st)
	Interaction.library_item_chosen(st, "a.b", "c")
	Interaction.press(st, { button = 0, local_x = 10, local_y = 10, wx = 5, wy = 5 }, { type = "node", id = "c1" }, OPTS)
	Interaction.reset(st)
	check("reset clears all", st.tool == "select" and st.armed == nil and st.gesture == nil and st.space == false)
end

-- 19. Button normalization and lost-release recovery (right click must never deadlock the canvas).
do
	check("string buttons normalized", Interaction.button({ button = "right" }) == 2 and Interaction.button({ button = "left" }) == 0 and Interaction.button({ button = "middle" }) == 1)
	check("unknown button stays unknown", Interaction.button({ button = 7 }) == 7)
	local st = Interaction.new()
	Interaction.press(st, { button = "right", local_x = 50, local_y = 50 }, nil, OPTS)
	check("named right button is pending", st.gesture ~= nil and st.gesture.kind == "pending_right")
	-- release lost, then the user right-clicks again: must recover and open the menu.
	Interaction.press(st, { button = 2, local_x = 60, local_y = 60 }, nil, OPTS)
	check("second right press recovers the lost release", st.gesture ~= nil and st.gesture.kind == "pending_right")
	local _, fx = Interaction.release(st, { button = 2, x = 5, y = 6, local_x = 60, local_y = 60 })
	check("menu opens after recovery", has_effect(fx, "context_menu"))
	-- a stale node drag of the same button is rolled back, then the new press proceeds.
	local st2 = Interaction.new()
	Interaction.press(st2, { button = 0, local_x = 10, local_y = 10, wx = 5, wy = 5 }, { type = "node", id = "c1" }, OPTS)
	Interaction.move(st2, { button = 0, local_x = 30, local_y = 30, wx = 25, wy = 25 })
	local _, fx2 = Interaction.press(st2, { button = 0, local_x = 90, local_y = 90, wx = 45, wy = 45 }, nil, OPTS)
	check("stale same-button drag is cancelled", has_effect(fx2, "cancel_gesture") or has_effect(fx2, "cancel_node_drag"))
end

if #failures > 0 then
	error("INTERACTION TESTS FAILED:\n" .. table.concat(failures, "\n"), 0)
end
print("INTERACTION_OK (" .. 20 .. " scenarios)")
