-- Pure interaction state machine for the Graphimo canvas.
--
-- No ui/ds/zeron dependencies: the host (plugin/interaction_host.luau)
-- translates pointer/key/wheel events plus a hit-test result into calls here,
-- then executes the returned effects. Every decision (tool switches, add/place
-- lifecycle, library coupling, drag classification, right-click vs right-drag,
-- marquee, wheel normalization) lives in this one place and is verified by
-- tests/test_interaction.luau + tests/test_interaction_host.luau.
--
-- state:
--   tool:    "select" | "pan" | "add"
--   armed:   nil | { kind = "component", component_id, callable }
--          | { kind = "control", control_kind }
--   space:   boolean                            -- space held (temporary pan)
--   drag:    nil | { kind = "pan" | "node" | "wire" | "marquee", button, ... }
--   right:   nil | { x, y }                     -- right button down; becomes a pan past the threshold
--   marquee: nil | { x0, y0, x1, y1 }           -- world-space marquee rect while dragging
--
-- Invariants:
--   tool ~= "add"        => armed == nil
--   library visibility is independent from the active tool and placement choice
--   armed placement      => wins over node/port hit-testing on press
--   right moved >= threshold => pan, never a context menu
--   right released unmoved   => context menu effect, never a pan
--   one pointer owns at most one gesture; other buttons are ignored
--   effects carry the data they need (a transition never reads state it just cleared)

local Interaction = {}

Interaction.RIGHT_DRAG_THRESHOLD = 4 -- screen px
Interaction.ZOOM_MIN, Interaction.ZOOM_MAX = 0.35, 2

type State = {
	tool: string,
	armed: ({ kind: string, component_id: string?, callable: string?, control_kind: string? }?)?,
	space: boolean,
	drag: ({ [string]: any }?)?,
	right: ({ x: number, y: number }?)?,
	marquee: ({ x0: number, y0: number, x1: number, y1: number }?)?,
}

function Interaction.new(): State
	return { tool = "select", armed = nil, space = false, drag = nil, right = nil, marquee = nil }
end

function Interaction.reset(st: State)
	st.tool, st.armed, st.space = "select", nil, false
	st.drag, st.right, st.marquee = nil, nil, nil
	return st, {}
end

local function fx(...)
	local out = {}
	for i = 1, select("#", ...) do
		table.insert(out, (select(i, ...)))
	end
	return out
end

-- Effect that abandons an active gesture, carrying rollback data for node drags.
local function cancel_effect(drag)
	if drag.kind == "node" then
		return { type = "cancel_node_drag", before_positions = drag.before_positions, origins = drag.origins }
	end
	return { type = "cancel_gesture" }
end

-- Normalise the pointer button. The runtime contract is not documented, so accept
-- DOM numbers (0 left, 1 middle, 2 right) and common names. Unknown values stay
-- unknown (ignored).
local BUTTON_NAMES = { left = 0, primary = 0, main = 0, middle = 1, auxiliary = 1, right = 2, secondary = 2, context = 2 }
function Interaction.button(e)
	local b = e.button
	if type(b) == "string" then b = BUTTON_NAMES[string.lower(b)] end
	if b == nil then return nil end
	return b
end

-- A press of a button whose gesture is still open means its release was lost
-- (pointer left the window, a native menu stole it...). Recover instead of
-- leaving the canvas deadlocked. Presses of OTHER buttons are still ignored.
local function recover_lost_release(st: State, button)
	if st.right ~= nil and button == 2 then
		st.right = nil
		return {}
	end
	local d = st.drag
	if d ~= nil and d.button == button then
		st.drag, st.marquee = nil, nil
		return { cancel_effect(d) }
	end
	return {}
end

-- SELECT_TOOL. Invariant: tool ~= "add" => armed == nil. An active gesture is
-- cancelled (with rollback data when it moved nodes).
function Interaction.tool_selected(st: State, tool: string)
	local effects = {}
	if st.drag then table.insert(effects, cancel_effect(st.drag)) end
	st.drag, st.right, st.marquee = nil, nil, nil
	st.tool = tool
	if tool ~= "add" then st.armed = nil end
	return st, effects
end

-- ADD_PRESSED (dock + button, B): activate persistent placement without
-- coupling the tool to the library panel. An unarmed Add click creates a plain
-- Python cell; choosing a library callable arms that type for repeated placement.
function Interaction.add_pressed(st: State)
	st.armed = nil
	st.tool = "add"
	return st, fx(
		{ type = "notice", text = "Add mode · click the canvas to create an empty Python block, or choose a block from the Library" }
	)
end

-- LIBRARY_ITEM_CHOSEN: arm a callable and close the panel. Add remains active
-- after placement so repeated clicks create repeated instances.
function Interaction.library_item_chosen(st: State, component_id: string, callable: string)
	st.armed = { kind = "component", component_id = component_id, callable = callable }
	st.tool = "add"
	return st, fx(
		{ type = "close_library" },
		{ type = "notice", text = "Click on the canvas to place “" .. tostring(callable) .. "” (Esc cancels)" }
	)
end

function Interaction.control_chosen(st: State, control_kind: string)
	st.armed = { kind = "control", control_kind = control_kind }
	st.tool = "add"
	return st, fx(
		{ type = "close_library" },
		{ type = "notice", text = "Click on the canvas to place this control; Add stays active" }
	)
end

-- Library visibility does not own or cancel the Add tool.
function Interaction.library_toggled(st: State, open: boolean)
	return st, {}
end

function Interaction.escape(st: State)
	local effects = {}
	if st.drag then table.insert(effects, cancel_effect(st.drag)) end
	st.drag, st.right, st.marquee = nil, nil, nil
	st.space = false
	local cancelled = st.armed ~= nil or st.tool == "add"
	st.armed, st.tool = nil, "select"
	table.insert(effects, { type = "close_library" })
	if cancelled then
		table.insert(effects, { type = "notice", text = "Placement cancelled" })
	end
	return st, effects
end

function Interaction.space(st: State, down: boolean)
	st.space = down == true
	return st, {}
end

-- PRESS. e: { button, shift, clicks, local_x, local_y, wx, wy }
-- hit: nil | { type = "node", id } | { type = "output_port", cell_id, port, variable, output_index }
--      | { type = "input_port", cell_id, port }
-- opts: { middle_pan, space_pan, session_active, in_metablock, pan_x, pan_y, selected }
local function press_inner(st: State, e, hit, opts)
	local button = Interaction.button(e)
	opts = opts or {}
	-- Unknown buttons are ignored entirely (never treated as a left click).
	if button ~= nil and button ~= 0 and button ~= 1 and button ~= 2 then return st, {} end
	-- One pointer owns at most one gesture: a second button press is ignored,
	-- whether the active gesture is a classified drag or a pending right click.
	if st.drag ~= nil or st.right ~= nil then return st, {} end
	if button == 2 then
		-- Right down is only a *pending* gesture: the menu-vs-pan decision is
		-- made on move (threshold) or release, never here.
		st.right = { x = e.local_x or 0, y = e.local_y or 0 }
		return st, {}
	end
	if button == 1 then
		-- Middle button: pan only if enabled, otherwise fully ignored (never
		-- falls into the left-button select/place branches).
		if opts.middle_pan ~= false then
			st.drag = { kind = "pan", button = 1, x = e.local_x or 0, y = e.local_y or 0, px = opts.pan_x or 0, py = opts.pan_y or 0 }
		end
		return st, {}
	end
	local pan_now = st.tool == "pan" or (st.space and opts.space_pan ~= false)
	if pan_now then
		st.drag = { kind = "pan", button = button, x = e.local_x or 0, y = e.local_y or 0, px = opts.pan_x or 0, py = opts.pan_y or 0 }
		return st, {}
	end
	-- Add is a persistent canvas tool and wins over every hit-test. If no
	-- callable has been chosen yet, create an empty ordinary Python cell.
	if st.tool == "add" then
		if opts.in_metablock then
			return st, fx({ type = "notice", text = "Leave the MetaBlock scope to add a notebook block" })
		end
		if not opts.session_active then
			return st, fx({ type = "reconnect_notebook", x = e.wx or 0, y = e.wy or 0 })
		end
		if st.armed then
			if st.armed.kind == "control" then
				return st, fx({ type = "place_control", control_kind = st.armed.control_kind, x = e.wx or 0, y = e.wy or 0 })
			end
			return st, fx({ type = "place_block", component_id = st.armed.component_id, callable = st.armed.callable, x = e.wx or 0, y = e.wy or 0 })
		end
		return st, fx({ type = "create_empty_block", x = e.wx or 0, y = e.wy or 0 })
	end
	if hit and hit.type == "output_port" then
		st.drag = { kind = "wire", button = button, cell_id = hit.cell_id, port = hit.port, variable = hit.variable, output_index = hit.output_index, cursor = { x = e.wx or 0, y = e.wy or 0 } }
		return st, fx(
			{ type = "select", id = hit.cell_id, additive = e.shift == true },
			{ type = "wire_cursor", cursor = { x = e.wx or 0, y = e.wy or 0 } }
		)
	end
	if hit and hit.type == "input_port" then
		return st, fx({ type = "select", id = hit.cell_id, additive = e.shift == true })
	end
	if hit and hit.type == "node" then
		-- A node press is only a *pending* gesture: the drag starts when the
		-- pointer moves past the threshold, so a plain click never drags,
		-- never saves, never creates history.
		st.drag = { kind = "pending_node", button = button, id = hit.id, sx = e.local_x or 0, sy = e.local_y or 0, wx = e.wx or 0, wy = e.wy or 0, shift = e.shift == true }
		local effects = {}
		-- Only (re)select when needed: an already-selected node keeps the
		-- multi-selection for the drag.
		local already = type(opts.selected) == "table" and opts.selected[hit.id] == true
		if e.shift == true or not already then
			table.insert(effects, { type = "select", id = hit.id, additive = e.shift == true })
		end
		if e.clicks == 2 then table.insert(effects, { type = "open_code" }) end
		return st, effects
	end
	-- Empty canvas.
	if st.tool == "add" then
		st.tool, st.armed = "select", nil
		return st, fx({ type = "close_library" })
	end
	if st.tool == "select" then
		-- Select + drag on the background is a marquee, not a pan: Select and
		-- Pan are genuinely different modes. Also pending until the threshold,
		-- so a zero-size marquee can never select by accident.
		st.drag = { kind = "pending_background", button = button, shift = e.shift == true, sx = e.local_x or 0, sy = e.local_y or 0, x0 = e.wx or 0, y0 = e.wy or 0, x1 = e.wx or 0, y1 = e.wy or 0 }
		st.marquee = nil
		-- Deselect immediately on a plain background click; the marquee
		-- itself only appears once the drag threshold is crossed.
		if e.shift ~= true then return st, fx({ type = "deselect" }) end
		return st, {}
	end
	return st, {}
end

function Interaction.press(st: State, e, hit, opts)
	local effects = recover_lost_release(st, Interaction.button(e))
	local _, rest = press_inner(st, e, hit, opts)
	for _, f in rest do table.insert(effects, f) end
	return st, effects
end

-- MOVE. e: { button, local_x, local_y, wx, wy }
-- opts: { pan_x, pan_y }
function Interaction.move(st: State, e, opts)
	local button = Interaction.button(e)
	opts = opts or {}
	if st.right and (button == nil or button == 2) then
		local rx, ry = st.right.x, st.right.y
		local dx, dy = (e.local_x or 0) - rx, (e.local_y or 0) - ry
		if dx * dx + dy * dy >= Interaction.RIGHT_DRAG_THRESHOLD * Interaction.RIGHT_DRAG_THRESHOLD then
			-- Threshold crossed: become a pan NOW, applying the current delta
			-- immediately so the first movement is not lost.
			st.right = nil
			st.drag = { kind = "pan", button = 2, x = rx, y = ry, px = opts.pan_x or 0, py = opts.pan_y or 0 }
			return st, fx({ type = "pan_to", x = (opts.pan_x or 0) + (e.local_x or 0) - rx, y = (opts.pan_y or 0) + (e.local_y or 0) - ry })
		end
		return st, {}
	end
	local d = st.drag
	if not d then return st, {} end
	-- A move from a button that does not own the gesture is ignored.
	if button ~= nil and button ~= d.button then return st, {} end
	if d.kind == "pending_node" then
		local dx, dy = (e.local_x or 0) - d.sx, (e.local_y or 0) - d.sy
		if dx * dx + dy * dy >= Interaction.RIGHT_DRAG_THRESHOLD * Interaction.RIGHT_DRAG_THRESHOLD then
			-- Threshold crossed: the pending click becomes a real node drag,
			-- and the current delta is applied immediately (not lost).
			st.drag = { kind = "node", button = d.button, id = d.id, x = e.wx or 0, y = e.wy or 0 }
			return st, fx(
				{ type = "start_node_drag", id = d.id, x = e.wx or 0, y = e.wy or 0 },
				{ type = "node_move", dx = (e.wx or 0) - d.wx, dy = (e.wy or 0) - d.wy }
			)
		end
		return st, {}
	end
	if d.kind == "pending_background" then
		local dx, dy = (e.local_x or 0) - d.sx, (e.local_y or 0) - d.sy
		if dx * dx + dy * dy >= Interaction.RIGHT_DRAG_THRESHOLD * Interaction.RIGHT_DRAG_THRESHOLD then
			st.drag = { kind = "marquee", button = d.button, shift = d.shift, x0 = d.x0, y0 = d.y0, x1 = e.wx or 0, y1 = e.wy or 0 }
			st.marquee = { x0 = st.drag.x0, y0 = st.drag.y0, x1 = st.drag.x1, y1 = st.drag.y1 }
			return st, fx({ type = "marquee", rect = st.marquee })
		end
		return st, {}
	end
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

-- RELEASE. e: { button, x, y, local_x, local_y, wx, wy }
function Interaction.release(st: State, e)
	local button = Interaction.button(e)
	-- A release from a button that does not own the gesture changes nothing —
	-- check ownership BEFORE clearing anything.
	if st.drag and button ~= nil and button ~= st.drag.button then
		return st, {}
	end
	if st.right then
		if button ~= nil and button ~= 2 then
			return st, {} -- the right button is still held; keep the pending gesture
		end
		st.right = nil
		-- Plain right click: exactly one menu request, never a pan. Carry both
		-- window and canvas coordinates so the host can open the menu at the
		-- pointer and build entries for the canvas target.
		return st, fx({
			type = "context_menu",
			x = e.x or 0,
			y = e.y or 0,
			local_x = e.local_x or 0,
			local_y = e.local_y or 0,
		})
	end
	local d = st.drag
	if not d then return st, {} end
	st.drag = nil
	if d.kind == "pending_node" then
		-- A click, not a drag: no history, no save, nothing but the selection.
		return st, {}
	end
	if d.kind == "pending_background" then
		-- Below-threshold background press: plain click (deselect unless shift).
		if d.shift ~= true then return st, fx({ type = "deselect" }) end
		return st, {}
	end
	if d.kind == "marquee" then
		st.marquee = nil
		-- Finalize with the release coordinates, not the last move.
		local rect = { x0 = d.x0, y0 = d.y0, x1 = e.wx or d.x1, y1 = e.wy or d.y1 }
		return st, fx({ type = "select_marquee", rect = rect, additive = d.shift == true })
	end
	if d.kind == "node" then
		-- The effect carries the transaction data: reading st.drag here would
		-- read the nil we just assigned.
		return st, fx({ type = "end_node_drag", before_positions = d.before_positions, origins = d.origins })
	end
	if d.kind == "wire" then
		return st, fx({ type = "end_wire", x = e.wx or 0, y = e.wy or 0, from = { cell_id = d.cell_id, port = d.port, variable = d.variable, output_index = d.output_index } })
	end
	return st, {} -- pan: nothing to finalize
end

-- Explicit keyboard invocation (Menu key / Shift+F10) follows the same
-- effect path as a right-click release, without fabricating a pointer gesture.
function Interaction.context_menu(st: State, e)
	return st, fx({
		type = "context_menu",
		x = e.x or 0,
		y = e.y or 0,
		local_x = e.local_x or 0,
		local_y = e.local_y or 0,
	})
end

-- WHEEL, normalized: exactly one gesture per event; with both scroll-pan and
-- pinch-zoom off, a wheel does nothing (no implicit zoom).
-- e: { dx, dy, shift, cmd, ctrl, meta, local_x, local_y }
-- opts: { pinch_zoom, scroll_pan, zoom, width, height }
function Interaction.wheel(st: State, e, opts)
	opts = opts or {}
	local cx = e.local_x or (opts.width or 0) / 2
	local cy = e.local_y or (opts.height or 0) / 2
	if (e.cmd == true or e.ctrl == true or e.meta == true) and opts.pinch_zoom ~= false and e.dy and e.dy ~= 0 then
		local z = math.clamp((opts.zoom or 1) * math.exp(-math.clamp(e.dy, -120, 120) * 0.002), Interaction.ZOOM_MIN, Interaction.ZOOM_MAX)
		return st, fx({ type = "zoom_at", zoom = z, x = cx, y = cy })
	end
	if opts.scroll_pan ~= false then
		-- Convention: dy > 0 (scroll down) moves the content up => pan_y - dy.
		-- Shift converts vertical scroll to a single horizontal pan.
		local dx = (e.dx or 0) + (if e.shift then -(e.dy or 0) else 0)
		local dy = if e.shift then 0 else -(e.dy or 0)
		if dx ~= 0 or dy ~= 0 then
			return st, fx({ type = "pan_by", dx = dx, dy = dy })
		end
	end
	return st, {}
end

return Interaction
