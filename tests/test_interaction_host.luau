-- Host-level tests for plugin/interaction_host.luau: attach with a controlled
-- ctx, drive events through the REAL handlers, and assert the effects actually
-- executed (service/state calls), not just that effects were emitted.
-- This layer catches wiring bugs the pure reducer tests cannot see (e.g. a nil
-- dependency captured at attach time).
-- Run: luau tests/test_interaction_host.luau   (from the repo root)

local Host = require("../plugin/interaction_host")

local failures = {}
local function check(name, cond, detail)
	if not cond then
		table.insert(failures, name .. (if detail then (": " .. tostring(detail)) else ""))
	end
end

-- Minimal reactive-state stub (same contract as the harness runtime).
local function state(v)
	local s = { v = v }
	function s:get() return s.v end
	function s:peek() return s.v end
	function s:set(nv) s.v = nv end
	return s
end

local ui_stub = { use_state = function(v) return state(v) end }

local function make_ctx()
	local calls = { added = {}, empty_added = {}, reconnects = {}, connected = {}, controls = {}, notices = {}, selected = {}, histories = {}, menus = {}, saves = 0, library = state(false), panel = state(""), category = state("nodes") }
	local cells = {
		{ id = "c1", source = "x = 1", refs = { "y" }, defs = { "x" } },
	}
	local ctx = {
		ui = ui_stub,
		ui_settings = state({ middle_pan = true, space_pan = true, pinch_zoom = true, scroll_pan = true }),
		session_id = state("sess-1"),
		active_metablock = state(""),
		project_root_path = state("/tmp/nb"),
		snapshot = state({ notebook = { path = "/tmp/nb.py" }, cells = cells, edges = {} }),
		notice = state(""),
		library_open = calls.library,
		close_right_panel = function() calls.panel:set("") end,
		open_library_drawer = function() calls.panel:set(""); calls.library:set(true) end,
		close_library_drawer = function() calls.panel:set(""); calls.library:set(false) end,
		library_category = calls.category,
		tool = state("select"),
		armed_place = state(nil),
		space_held = state(false),
		zoom = state(1),
		pan_x = state(0),
		pan_y = state(0),
		positions = state({ c1 = { x = 100, y = 100 } }),
		selected = state(""),
		selected_many = state({}),
		canvas = { width = 800, height = 600 },
		canvas_keyboard = state(nil),
		wire_cursor = state(nil),
		select_cell = nil, -- assigned below (needs ctx)
		selected_ids = nil,
		clone_positions = function(ps)
			local c = {}
			for id, p in ps do c[id] = { x = p.x, y = p.y } end
			return c
		end,
		interactive_cells = function() return cells end,
		open_code_panel = function() calls.code_panel = (calls.code_panel or 0) + 1; calls.library:set(false); calls.panel:set("code") end,
		components = state({ { id = "stdlib.http", callables = { { name = "fetch", signature = "(url)" } } } }),
		add_selected_component = function(item, callable, point)
			table.insert(calls.added, { id = item.id, callable = callable.name, x = point.x, y = point.y })
		end,
		add_empty_block = function(point) table.insert(calls.empty_added, point) end,
		reconnect_notebook = function(point) table.insert(calls.reconnects, point) end,
		add_control = function(kind, point) table.insert(calls.controls, { kind = kind, point = point }) end,
		push_history = function(h) table.insert(calls.histories, h) end,
		save_positions = function() calls.saves += 1 end,
		apply_metablock_intent = function() end,
		refresh_graph = function() end,
		observe = function(_label, start, ok, _err) local v = start(); if ok then ok(v) end end,
		Service = { execute = function(_z, _p, action, args)
			if action == "notebook.connect" then table.insert(calls.connected, args) end
			return { action = action, args = args, source = "new_source" }
		end },
		zeron = {},
		zoom_at = function(z, _x, _y) ctx.zoom:set(z) end,
		show_context_menu = function(point) table.insert(calls.menus, point) end,
	}
	ctx.select_cell = function(id, additive)
		table.insert(calls.selected, { id = id, additive = additive })
		ctx.selected_many:set({ [id] = true })
		if not additive then ctx.selected:set(id) end
	end
	ctx.selected_ids = function()
		local out = {}
		for id in ctx.selected_many:peek() do table.insert(out, id) end
		return out
	end
	ctx._calls = calls
	return ctx
end

-- The Library and Code/Logs use one right-drawer slot. Opening either side
-- closes the other, and closing Library must not reveal an old panel.
do
	local ctx = make_ctx()
	local host = Host.attach(ctx)
	host.open_code_panel()
	check("opening Code closes Library", ctx.library_open:peek() == false and ctx._calls.panel:peek() == "code")
	host.toggle_library(true)
	check("opening Library closes Code", ctx.library_open:peek() == true and ctx._calls.panel:peek() == "")
	host.toggle_library(false)
	check("closing Library leaves no hidden Code drawer", ctx.library_open:peek() == false and ctx._calls.panel:peek() == "")
	host.open_code_panel()
	check("Code can reopen after Library closes", ctx.library_open:peek() == false and ctx._calls.panel:peek() == "code")
end

-- 1. attach rejects a missing dependency immediately (the nil-dependency bug class).
do
	local ctx = make_ctx()
	ctx.add_selected_component = nil
	local ok, err = pcall(function() Host.attach(ctx) end)
	check("attach fails fast on missing dep", not ok and string.find(tostring(err), "add_selected_component") ~= nil, tostring(err))
end

-- 2. Add stays persistent, creates an empty block by default, and can place a
-- chosen library callable repeatedly without opening the Library itself.
do
	local ctx = make_ctx()
	local host = Host.attach(ctx)
	host.arm_add()
	check("arm_add is independent of library", ctx.tool:peek() == "add" and ctx.library_open:peek() == false)
	host.on_press({ button = 0, local_x = 400, local_y = 300 })
	check("unarmed Add creates empty Python block", #ctx._calls.empty_added == 1 and ctx._calls.empty_added[1].x == 400 and ctx._calls.empty_added[1].y == 300)
	check("empty block keeps Add active", ctx.tool:peek() == "add")
	host.toggle_library(true)
	check("opening Library preserves Add", ctx.tool:peek() == "add" and ctx.library_open:peek() == true)
	host.choose_item("stdlib.http", "fetch")
	check("choose closes library and arms", ctx.library_open:peek() == false and ctx.armed_place:peek() ~= nil)
	-- canvas click on empty space at world (200,150) => local (200,150) at zoom 1 pan 0
	host.on_press({ button = 0, local_x = 200, local_y = 150 })
	check("place_block executed", #ctx._calls.added == 1 and ctx._calls.added[1].id == "stdlib.http" and ctx._calls.added[1].x == 200 and ctx._calls.added[1].y == 150, #ctx._calls.added)
	check("tool and callable remain armed", ctx.tool:peek() == "add" and ctx.armed_place:peek() ~= nil)
	host.on_press({ button = 0, local_x = 250, local_y = 180 })
	check("second placement reuses callable", #ctx._calls.added == 2 and ctx._calls.added[2].id == "stdlib.http")
end

-- Add's shared warning is raised before add_empty_block for either missing
-- active session or an active MetaBlock scope.
do
	local no_session = make_ctx()
	no_session.session_id:set("")
	local host_no_session = Host.attach(no_session)
	host_no_session.arm_add()
	host_no_session.on_press({ button = 0, local_x = 100, local_y = 110 })
	check("empty session requests reconnect at clicked position", #no_session._calls.empty_added == 0 and #no_session._calls.reconnects == 1 and no_session._calls.reconnects[1].x == 100 and no_session._calls.reconnects[1].y == 110)

	local in_metablock = make_ctx()
	in_metablock.active_metablock:set("model-scope")
	local host_metablock = Host.attach(in_metablock)
	host_metablock.arm_add()
	host_metablock.on_press({ button = 0, local_x = 100, local_y = 110 })
	check("MetaBlock scope refuses notebook block creation", #in_metablock._calls.empty_added == 0 and #in_metablock._calls.reconnects == 0 and in_metablock.notice:peek() == "Leave the MetaBlock scope to add a notebook block")
end

-- 3. Controls use the same choose-then-place flow as node callables.
do
	local ctx = make_ctx()
	local host = Host.attach(ctx)
	host.toggle_library(true)
	host.choose_control("slider")
	check("control choice closes Library and arms Add", ctx.library_open:peek() == false and ctx.tool:peek() == "add" and ctx.armed_place:peek().kind == "control")
	host.on_press({ button = 0, local_x = 450, local_y = 320 })
	check("canvas click places selected control", #ctx._calls.controls == 1 and ctx._calls.controls[1].kind == "slider" and ctx._calls.controls[1].point.x == 450 and ctx._calls.controls[1].point.y == 320)
	check("control placement keeps Add active", ctx.tool:peek() == "add" and ctx.armed_place:peek().kind == "control")
end

-- 3. Node drag: end carries before_positions; history only when positions changed.
do
	local ctx = make_ctx()
	local host = Host.attach(ctx)
	-- press on node body: cell c1 at (100,100), width 260; press is only pending
	host.on_press({ button = 0, local_x = 150, local_y = 120 })
	check("node press selects c1", #ctx._calls.selected == 1 and ctx._calls.selected[1].id == "c1")
	check("press alone does not move or save", ctx.positions:peek().c1.x == 100 and ctx._calls.saves == 0 and #ctx._calls.histories == 0)
	host.on_move({ button = 0, local_x = 180, local_y = 150 }) -- past threshold -> real drag, delta +30,+30
	check("positions moved", ctx.positions:peek().c1.x == 130 and ctx.positions:peek().c1.y == 130)
	host.on_move({ button = 0, local_x = 200, local_y = 160 }) -- delta is from original press, not previous move
	check("multi-move drag stays relative to press origin", ctx.positions:peek().c1.x == 150 and ctx.positions:peek().c1.y == 140)
	host.on_release({ button = 0, local_x = 220, local_y = 180 }) -- release position is the final delta (+70,+60)
	check("exactly one history entry", #ctx._calls.histories == 1 and ctx._calls.histories[1].kind == "layout")
	check("history preserves original and release positions", ctx._calls.histories[1].before.c1.x == 100 and ctx._calls.histories[1].before.c1.y == 100 and ctx._calls.histories[1].after.c1.x == 170 and ctx._calls.histories[1].after.c1.y == 160)
	check("positions saved once on drag", ctx._calls.saves == 1)
	-- The host's undo payload is complete and restores the layout exactly.
	local undo = ctx._calls.histories[1].before
	ctx.positions:set(ctx.clone_positions(undo))
	check("undo payload restores original position", ctx.positions:peek().c1.x == 100 and ctx.positions:peek().c1.y == 100)
	-- plain click without move: no history AND no save
	host.on_press({ button = 0, local_x = 150, local_y = 120 })
	host.on_release({ button = 0, local_x = 150, local_y = 120 })
	check("plain click: no history, no save", #ctx._calls.histories == 1 and ctx._calls.saves == 1)
end

-- 4. Escape during node drag rolls positions back.
do
	local ctx = make_ctx()
	local host = Host.attach(ctx)
	host.on_press({ button = 0, local_x = 150, local_y = 120 })
	host.on_move({ button = 0, local_x = 180, local_y = 150 }) -- past threshold: real drag
	host.escape()
	check("escape rolls back positions", ctx.positions:peek().c1.x == 100 and ctx.positions:peek().c1.y == 100)
	check("escape leaves select tool", ctx.tool:peek() == "select")
	check("escape clears owned gesture and drag baseline", host.ix.gesture == nil and host.pending_wire() == nil and #ctx._calls.histories == 0 and ctx._calls.saves == 0)
end

-- 5. Right click vs right drag through the handlers.
do
	local ctx = make_ctx()
	local host = Host.attach(ctx)
	host.open_context_menu({ x = 310, y = 420, local_x = 20, local_y = 30 })
	check("explicit menu request reaches renderer", #ctx._calls.menus == 1 and ctx._calls.menus[1].x == 310 and ctx._calls.menus[1].y == 420)
	check("keyboard menu request is not a gesture", host.ix.gesture == nil)
	ctx._calls.menus = {}
	host.on_press({ button = 2, local_x = 50, local_y = 50 })
	check("right press does not open menu", #ctx._calls.menus == 0)
	host.on_release({ button = 0, x = 150, y = 250, local_x = 50, local_y = 50 })
	check("wrong-button release leaves right click pending", #ctx._calls.menus == 0 and host.ix.gesture ~= nil and host.ix.gesture.kind == "pending_right")
	host.on_release({ button = 2, x = 150, y = 250, local_x = 50, local_y = 50 })
	check("right click: no pan", ctx.pan_x:peek() == 0 and ctx.pan_y:peek() == 0)
	check("right release opens menu once at pointer", #ctx._calls.menus == 1 and ctx._calls.menus[1].x == 150 and ctx._calls.menus[1].y == 250 and ctx._calls.menus[1].local_x == 50 and ctx._calls.menus[1].local_y == 50)
	host.on_press({ button = 2, local_x = 50, local_y = 50 })
	host.on_move({ button = 2, local_x = 90, local_y = 80 })
	check("right drag pans immediately", ctx.pan_x:peek() == 40 and ctx.pan_y:peek() == 30, ctx.pan_x:peek() .. "," .. ctx.pan_y:peek())
	host.on_release({ button = 2, local_x = 90, local_y = 80 })
	check("right drag release keeps pan", ctx.pan_x:peek() == 40)
	check("right drag does not open menu", #ctx._calls.menus == 1)
end

-- 6. Marquee through handlers selects intersecting cell; shift preserves.
do
	local ctx = make_ctx()
	local host = Host.attach(ctx)
	ctx.selected_many:set({ other = true }); ctx.selected:set("other")
	host.on_press({ button = 0, shift = true, local_x = 0, local_y = 0 })
	host.on_move({ button = 0, local_x = 500, local_y = 500 }) -- past threshold: marquee starts
	local marquee = host.marquee_view:get()
	check("marquee preview follows reducer gesture", marquee ~= nil and marquee.x0 == 0 and marquee.y0 == 0 and marquee.x1 == 500 and marquee.y1 == 500)
	host.on_release({ button = 0, local_x = 500, local_y = 500 })
	local many = ctx.selected_many:peek()
	check("shift marquee adds c1 and keeps other", many.c1 == true and many.other == true)
	check("marquee preview clears on release", host.marquee_view:get() == nil)
end

-- 9. Runtime button aliases and missing window coordinates survive host wiring.
do
	local ctx = make_ctx()
	ctx.canvas.x, ctx.canvas.y = 30, 40
	local host = Host.attach(ctx)
	host.on_press({ button = "right", local_x = 10, local_y = 20 })
	host.on_release({ button = "right", local_x = 10, local_y = 20 })
	check("named right button opens menu", #ctx._calls.menus == 1)
	check("menu coordinates fall back to canvas origin", ctx._calls.menus[1].x == 40 and ctx._calls.menus[1].y == 60)
	host.arm_add()
	host.on_press({ button = "left", local_x = 100, local_y = 110 })
	check("named left button reaches Add placement", #ctx._calls.empty_added == 1 and ctx._calls.empty_added[1].x == 100 and ctx._calls.empty_added[1].y == 110)
end

-- 10. A complete wire gesture hits rendered port geometry and executes one
-- Graphimo connection without moving either node.
do
	local ctx = make_ctx()
	local source = { id = "source", source = "def seed(): return 1", refs = {}, defs = { "value" } }
	local target = { id = "target", source = "def increment(value): return value + 1", refs = { "value" }, defs = { "result" } }
	ctx.snapshot:peek().cells = { source, target }
	ctx.interactive_cells = function() return { source, target } end
	ctx.positions:set({ source = { x = 100, y = 100 }, target = { x = 500, y = 100 } })
	local host = Host.attach(ctx)
	-- Canvas geometry: output x=100+260, target input x=500; first row y=100+64+11.
	host.on_press({ button = 0, local_x = 360, local_y = 175 })
	check("output dot starts a wire gesture", host.ix.gesture ~= nil and host.ix.gesture.kind == "wire")
	local pending = host.pending_wire()
	check("pending wire starts at the source output", pending ~= nil and pending.from_cell_id == "source" and pending.port == "value" and pending.x == 360 and pending.y == 175)
	host.on_move({ button = 0, local_x = 500, local_y = 175 })
	pending = host.pending_wire()
	check("pending wire follows the pointer", pending ~= nil and pending.x == 500 and pending.y == 175)
	host.on_release({ button = 0, local_x = 500, local_y = 175 })
	check("pending wire clears after release", host.pending_wire() == nil and ctx.wire_cursor:peek() == nil)
	check("wire calls notebook.connect once", #ctx._calls.connected == 1, #ctx._calls.connected)
	if ctx._calls.connected[1] then
		check("wire uses source variable and target input", ctx._calls.connected[1].from_cell_id == "source" and ctx._calls.connected[1].variable == "value" and ctx._calls.connected[1].to_cell_id == "target" and ctx._calls.connected[1].input_ref == "value")
	end
	check("wire adds one source edit to history", #ctx._calls.histories == 1 and ctx._calls.histories[1].kind == "edit", #ctx._calls.histories)
	check("wire gesture does not move nodes", ctx.positions:peek().source.x == 100 and ctx.positions:peek().target.x == 500)
end

-- 7. Wheel: consumed only when an effect is produced.
do
	local ctx = make_ctx()
	local host = Host.attach(ctx)
	local consumed = host.on_wheel({ dy = 100, local_x = 400, local_y = 300 })
	check("plain wheel pans and is consumed", consumed == true and ctx.pan_y:peek() == -100, tostring(ctx.pan_y:peek()))
	ctx.ui_settings:set({ middle_pan = true, space_pan = true, pinch_zoom = false, scroll_pan = false })
	local consumed2 = host.on_wheel({ dy = 100 })
	check("wheel off: not consumed, no movement", consumed2 == false and ctx.pan_y:peek() == -100)
end

-- 8. reset() clears gestures (notebook switch).
do
	local ctx = make_ctx()
	local host = Host.attach(ctx)
	host.arm_add()
	host.on_press({ button = 0, local_x = 150, local_y = 120 }) -- node drag
	host.reset()
	check("reset clears gesture and tool", ctx.tool:peek() == "select" and host.ix.gesture == nil and host.ix.armed == nil)
end

if #failures > 0 then
	error("INTERACTION HOST TESTS FAILED:\n" .. table.concat(failures, "\n"), 0)
end
print("INTERACTION_HOST_OK (13 scenarios)")
