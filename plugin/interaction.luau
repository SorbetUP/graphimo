-- Pure interaction state machine for the Graphimo canvas.
--
-- No ui/ds/zeron dependencies: init.luau translates pointer/key/wheel events
-- plus a hit-test result into calls here, then executes the returned effects.
-- Every decision (tool switches, add/place lifecycle, library coupling, drag
-- classification, right-click vs right-drag, marquee, wheel normalization)
-- lives in this one place and is verified by tests/test_interaction.luau.
--
-- state:
--   tool:    "select" | "pan" | "add"
--   armed:   nil | { component_id, callable }  -- block picked in the library, waiting for a canvas click
--   space:   boolean                            -- space held (temporary pan)
--   drag:    nil | { kind = "pan" | "node" | "wire" | "marquee", ... }
--   right:   nil | { x, y }                     -- right button down; becomes a pan past the threshold
--   marquee: nil | { x0, y0, x1, y1 }           -- world-space marquee rect while dragging
--
-- Invariants:
--   tool ~= "add"        => armed == nil
--   library closed by the user => add mode cancelled
--   armed placement      => wins over node/port hit-testing on press
--   right moved >= threshold => pan, never a context menu
--   right released unmoved   => context menu, never a pan

local Interaction = {}

Interaction.RIGHT_DRAG_THRESHOLD = 4 -- screen px
Interaction.ZOOM_MIN, Interaction.ZOOM_MAX = 0.35, 2

type State = {
	tool: string,
	armed: ({ component_id: string, callable: string }?)?,
	space: boolean,
	drag: ({ [string]: any }?)?,
	right: ({ x: number, y: number }?)?,
	marquee: ({ x0: number, y0: number, x1: number, y1: number }?)?,
}

function Interaction.new(): State
	return { tool = "select", armed = nil, space = false, drag = nil, right = nil, marquee = nil }
end

local function fx(...)
	local out = {}
	for i = 1, select("#", ...) do
		table.insert(out, (select(i, ...)))
	end
	return out
end

-- Invariant: tool ~= "add" => armed == nil. Every tool switch goes through here.
function Interaction.tool_selected(st: State, tool: string)
	st.tool = tool
	if tool ~= "add" then st.armed = nil end
	return st, {}
end

-- ADD_PRESSED (dock + button, B): open the library on Nodes, nothing armed yet.
function Interaction.add_pressed(st: State)
	st.armed = nil
	st.tool = "add"
	return st, fx(
		{ type = "open_library", category = "nodes" },
		{ type = "notice", text = "Pick a block in the library, then click the canvas to place it" }
	)
end

-- LIBRARY_ITEM_CHOSEN: one click on a block arms it and closes the library —
-- a single creation flow, no separate "add now" / "place later" semantics.
function Interaction.library_item_chosen(st: State, component_id: string, callable: string)
	st.armed = { component_id = component_id, callable = callable }
	st.tool = "add"
	return st, fx(
		{ type = "close_library" },
		{ type = "notice", text = "Click on the canvas to place “" .. tostring(callable) .. "” (Esc cancels)" }
	)
end

-- LIBRARY_TOGGLED by the user (toggle button, A, X). Closing the panel cancels
-- add mode, whichever control closed it.
function Interaction.library_toggled(st: State, open: boolean)
	if not open and st.tool == "add" then
		st.tool, st.armed = "select", nil
		return st, fx({ type = "notice", text = "Add cancelled" })
	end
	return st, {}
end

function Interaction.escape(st: State)
	local cancelled = st.armed ~= nil or st.tool == "add"
	st.armed, st.tool, st.drag, st.right, st.marquee = nil, "select", nil, nil, nil
	if cancelled then
		return st, fx({ type = "notice", text = "Placement cancelled" })
	end
	return st, {}
end

function Interaction.space(st: State, down: boolean)
	st.space = down == true
	return st, {}
end

-- PRESS. e: { button, shift, clicks, local_x, local_y, wx, wy }
-- hit: nil | { type = "node", id } | { type = "output_port", cell_id, port, variable, output_index }
--      | { type = "input_port", cell_id, port }
-- opts: { middle_pan, space_pan, session_active, in_metablock, pan_x, pan_y }
function Interaction.press(st: State, e, hit, opts)
	opts = opts or {}
	if e.button == 2 then
		st.right = { x = e.local_x or 0, y = e.local_y or 0 }
		return st, fx({ type = "context_menu" })
	end
	local pan_now = (e.button == 1 and opts.middle_pan ~= false) or st.tool == "pan" or (st.space and opts.space_pan ~= false)
	if pan_now then
		st.drag = { kind = "pan", x = e.local_x or 0, y = e.local_y or 0, px = opts.pan_x or 0, py = opts.pan_y or 0 }
		return st, {}
	end
	-- Armed placement wins over everything, even over an existing node.
	if st.armed and opts.session_active and not opts.in_metablock then
		local armed = st.armed
		st.armed, st.tool = nil, "select"
		return st, fx({ type = "place_block", component_id = armed.component_id, callable = armed.callable, x = e.wx or 0, y = e.wy or 0 })
	end
	if hit and hit.type == "output_port" then
		st.drag = { kind = "wire", cell_id = hit.cell_id, port = hit.port, variable = hit.variable, output_index = hit.output_index, cursor = { x = e.wx or 0, y = e.wy or 0 } }
		return st, fx(
			{ type = "select", id = hit.cell_id, additive = e.shift == true },
			{ type = "wire_cursor", cursor = { x = e.wx or 0, y = e.wy or 0 } }
		)
	end
	if hit and hit.type == "input_port" then
		return st, fx({ type = "select", id = hit.cell_id, additive = e.shift == true })
	end
	if hit and hit.type == "node" then
		st.drag = { kind = "node", x = e.wx or 0, y = e.wy or 0, id = hit.id }
		local effects = fx({ type = "select", id = hit.id, additive = e.shift == true }, { type = "start_node_drag", id = hit.id, x = e.wx or 0, y = e.wy or 0 })
		if e.clicks == 2 then table.insert(effects, { type = "open_inspector" }) end
		return st, effects
	end
	-- Empty canvas.
	if st.tool == "add" then
		st.tool, st.armed = "select", nil
		return st, fx({ type = "close_library" })
	end
	if st.tool == "select" then
		-- Select + drag on the background is a marquee, not a pan: Select and
		-- Pan are genuinely different modes.
		st.drag = { kind = "marquee", x0 = e.wx or 0, y0 = e.wy or 0, x1 = e.wx or 0, y1 = e.wy or 0 }
		st.marquee = { x0 = st.drag.x0, y0 = st.drag.y0, x1 = st.drag.x1, y1 = st.drag.y1 }
		local effects = fx({ type = "marquee", rect = st.marquee })
		if e.shift ~= true then table.insert(effects, { type = "deselect" }) end
		return st, effects
	end
	return st, {}
end

-- MOVE. e: { button, local_x, local_y, wx, wy }
-- (move/release events may not carry a button; while the right button is down
-- we treat button == nil as still-held)
function Interaction.move(st: State, e)
	if st.right and (e.button == nil or e.button == 2) then
		local rx, ry = st.right.x, st.right.y
		local dx, dy = (e.local_x or 0) - rx, (e.local_y or 0) - ry
		if dx * dx + dy * dy >= Interaction.RIGHT_DRAG_THRESHOLD * Interaction.RIGHT_DRAG_THRESHOLD then
			st.right = nil
			st.drag = { kind = "pan", x = rx, y = ry, px = nil, py = nil }
			return st, fx({ type = "start_right_pan", x = rx, y = ry })
		end
		return st, {}
	end
	local d = st.drag
	if not d then return st, {} end
	if d.kind == "pan" then
		return st, fx({ type = "pan_to", x = (d.px or 0) + (e.local_x or 0) - d.x, y = (d.py or 0) + (e.local_y or 0) - d.y })
	end
	if d.kind == "node" then
		d.dx, d.dy = (e.wx or 0) - d.x, (e.wy or 0) - d.y
		return st, fx({ type = "node_move", dx = d.dx, dy = d.dy })
	end
	if d.kind == "wire" then
		d.cursor = { x = e.wx or 0, y = e.wy or 0 }
		return st, fx({ type = "wire_cursor", cursor = d.cursor })
	end
	if d.kind == "marquee" then
		d.x1, d.y1 = e.wx or 0, e.wy or 0
		st.marquee = { x0 = d.x0, y0 = d.y0, x1 = d.x1, y1 = d.y1 }
		return st, fx({ type = "marquee", rect = st.marquee })
	end
	return st, {}
end

-- RELEASE. e: { button, local_x, local_y, wx, wy }
function Interaction.release(st: State, e)
	if st.right then
		st.right = nil
		if e.button == nil or e.button == 2 then
			return st, fx({ type = "context_menu" }) -- plain right click: menu only, never a pan
		end
		return st, {}
	end
	local d = st.drag
	if not d then return st, {} end
	st.drag = nil
	if d.kind == "marquee" then
		st.marquee = nil
		return st, fx({ type = "select_marquee", rect = { x0 = d.x0, y0 = d.y0, x1 = d.x1, y1 = d.y1 } })
	end
	if d.kind == "node" then
		return st, fx({ type = "end_node_drag" })
	end
	if d.kind == "wire" then
		return st, fx({ type = "end_wire", x = e.wx or 0, y = e.wy or 0, from = { cell_id = d.cell_id, port = d.port, variable = d.variable, output_index = d.output_index } })
	end
	return st, {} -- pan: nothing to finalize
end

-- WHEEL, normalized: exactly one gesture is applied per event, and with both
-- scroll-pan and pinch-zoom disabled a wheel does nothing (no implicit zoom).
-- e: { dx, dy, shift, cmd, ctrl, local_x, local_y }
-- opts: { pinch_zoom, scroll_pan, zoom, width, height }
function Interaction.wheel(st: State, e, opts)
	opts = opts or {}
	local cx = e.local_x or (opts.width or 0) / 2
	local cy = e.local_y or (opts.height or 0) / 2
	if (e.cmd == true or e.ctrl == true) and opts.pinch_zoom ~= false and e.dy and e.dy ~= 0 then
		local z = math.clamp((opts.zoom or 1) * math.exp(-math.clamp(e.dy, -120, 120) * 0.002), Interaction.ZOOM_MIN, Interaction.ZOOM_MAX)
		return st, fx({ type = "zoom_at", zoom = z, x = cx, y = cy })
	end
	if opts.scroll_pan ~= false then
		local dx = (e.dx or 0) + (if e.shift then (e.dy or 0) else 0)
		local dy = if e.shift then 0 else (e.dy or 0)
		if dx ~= 0 or dy ~= 0 then
			return st, fx({ type = "pan_by", dx = dx, dy = dy })
		end
	end
	return st, {}
end

return Interaction
