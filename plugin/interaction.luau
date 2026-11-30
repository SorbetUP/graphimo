-- Pure interaction state machine for the Graphimo canvas.
--
-- No ui/ds/zeron dependencies: the host (plugin/interaction_host.luau)
-- translates pointer/key/wheel events and executes the returned effects.
-- Only this module mutates the interaction state. The host owns the layout
-- changes made by a node drag, including its undo or rollback.
--
-- state:
--   tool:    "select" | "pan" | "add"
--   armed:   nil | { kind = "component", component_id, callable }
--          | { kind = "control", control_kind }
--   space:   boolean                            -- space held (temporary pan)
--   gesture: nil | { kind, button, ... } -- includes presses awaiting classification
--
-- Invariants:
--   tool ~= "add"        => armed == nil
--   library visibility is independent from the active tool and placement choice
--   armed placement      => wins over node/port hit-testing on press
--   right moved >= threshold => pan, never a context menu
--   right released unmoved   => context menu effect, never a pan
--   one pointer owns at most one gesture; other buttons are ignored
--   pointer ownership is checked before moving or ending a gesture

local Interaction = {}

local DRAG_THRESHOLD = 4 -- screen px
Interaction.ZOOM_MIN, Interaction.ZOOM_MAX = 0.35, 2

type State = {
	tool: string,
	armed: ({ kind: string, component_id: string?, callable: string?, control_kind: string? }?)?,
	space: boolean,
	gesture: ({ [string]: any }?)?,
}

function Interaction.new(): State
	return { tool = "select", armed = nil, space = false, gesture = nil }
end

local function fx(...)
	local out = {}
	for i = 1, select("#", ...) do
		table.insert(out, (select(i, ...)))
	end
	return out
end

local function cancel_gesture(st: State)
	local gesture = st.gesture
	st.gesture = nil
	if gesture and gesture.kind == "node" then
		return { { type = "cancel_node_drag" } }
	end
	return {}
end

function Interaction.reset(st: State)
	st.tool, st.armed, st.space = "select", nil, false
	return st, cancel_gesture(st)
end

-- Normalise the pointer button. The runtime contract is not documented, so accept
-- DOM numbers (0 left, 1 middle, 2 right) and common names. Unknown values stay
-- unknown (ignored).
local BUTTON_NAMES = { left = 0, primary = 0, main = 0, middle = 1, auxiliary = 1, right = 2, secondary = 2, context = 2 }
function Interaction.button(e)
	local button = e.button
	if type(button) == "string" then return BUTTON_NAMES[string.lower(button)] or button end
	return button
end

-- SELECT_TOOL. Invariant: tool ~= "add" => armed == nil. An active gesture is
-- cancelled (with rollback data when it moved nodes).
function Interaction.tool_selected(st: State, tool: string)
	st.tool = tool
	if tool ~= "add" then st.armed = nil end
	return st, cancel_gesture(st)
end

-- ADD_PRESSED (dock + button, B): activate persistent placement without
-- coupling the tool to the library panel. An unarmed Add click creates a plain
-- Python cell; choosing a library callable arms that type for repeated placement.
function Interaction.add_pressed(st: State)
	local effects = cancel_gesture(st)
	st.armed = nil
	st.tool = "add"
	table.insert(effects, { type = "notice", text = "Add mode · click the canvas to create an empty Python block, or choose a block from the Library" })
	return st, effects
end

local function arm_placement(st: State, placement, notice)
	local effects = cancel_gesture(st)
	st.armed = placement
	st.tool = "add"
	table.insert(effects, { type = "close_library" })
	table.insert(effects, { type = "notice", text = notice })
	return st, effects
end

-- Add remains active after placement so repeated clicks create instances.
function Interaction.library_item_chosen(st: State, component_id: string, callable: string)
	return arm_placement(
		st,
		{ kind = "component", component_id = component_id, callable = callable },
		"Click on the canvas to place “" .. callable .. "” (Esc cancels)"
	)
end

function Interaction.control_chosen(st: State, control_kind: string)
	return arm_placement(st, { kind = "control", control_kind = control_kind }, "Click on the canvas to place this control; Add stays active")
end

function Interaction.escape(st: State)
	local effects = cancel_gesture(st)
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
local function begin_press(st: State, button, e, hit, opts)
	if button == 1 and opts.middle_pan == false then return {} end
	if button ~= 0 or st.tool == "pan" or (st.space and opts.space_pan ~= false) then
		st.gesture = {
			kind = if button == 2 then "pending_right" else "pan",
			button = button,
			sx = e.local_x or 0,
			sy = e.local_y or 0,
			px = opts.pan_x or 0,
			py = opts.pan_y or 0,
		}
		return {}
	end
	-- Add is a persistent canvas tool and wins over every hit-test. If no
	-- callable has been chosen yet, create an empty ordinary Python cell.
	if st.tool == "add" then
		if opts.in_metablock then
			return fx({ type = "notice", text = "Leave the MetaBlock scope to add a notebook block" })
		end
		if not opts.session_active then
			return fx({ type = "reconnect_notebook", x = e.wx or 0, y = e.wy or 0 })
		end
		if st.armed then
			if st.armed.kind == "control" then
				return fx({ type = "place_control", control_kind = st.armed.control_kind, x = e.wx or 0, y = e.wy or 0 })
			end
			return fx({ type = "place_block", component_id = st.armed.component_id, callable = st.armed.callable, x = e.wx or 0, y = e.wy or 0 })
		end
		return fx({ type = "create_empty_block", x = e.wx or 0, y = e.wy or 0 })
	end
	if hit and hit.type == "output_port" then
		st.gesture = {
			kind = "wire",
			button = button,
			from = { cell_id = hit.cell_id, port = hit.port, variable = hit.variable, output_index = hit.output_index },
			cursor = { x = e.wx or 0, y = e.wy or 0, from_cell_id = hit.cell_id, port = hit.port },
		}
		return fx({ type = "select", id = hit.cell_id, additive = e.shift == true })
	end
	if hit and hit.type == "input_port" then
		return fx({ type = "select", id = hit.cell_id, additive = e.shift == true })
	end
	if hit and hit.type == "node" then
		-- A node press is only a *pending* gesture: the drag starts when the
		-- pointer moves past the threshold, so a plain click never drags,
		-- never saves, never creates history.
		st.gesture = { kind = "pending_node", button = button, id = hit.id, sx = e.local_x or 0, sy = e.local_y or 0, wx = e.wx or 0, wy = e.wy or 0 }
		local effects = {}
		-- Only (re)select when needed: an already-selected node keeps the
		-- multi-selection for the drag.
		local already = type(opts.selected) == "table" and opts.selected[hit.id] == true
		if e.shift == true or not already then
			table.insert(effects, { type = "select", id = hit.id, additive = e.shift == true })
		end
		if e.clicks == 2 then table.insert(effects, { type = "open_code", id = hit.id }) end
		return effects
	end
	if st.tool == "select" then
		-- Select + drag on the background is a marquee, not a pan: Select and
		-- Pan are genuinely different modes. Also pending until the threshold,
		-- so a zero-size marquee can never select by accident.
		st.gesture = { kind = "pending_background", button = button, shift = e.shift == true, sx = e.local_x or 0, sy = e.local_y or 0, wx = e.wx or 0, wy = e.wy or 0 }
		-- Deselect immediately on a plain background click; the marquee
		-- itself only appears once the drag threshold is crossed.
		if e.shift ~= true then return fx({ type = "deselect" }) end
	end
	return {}
end

function Interaction.press(st: State, e, hit, opts)
	local button = Interaction.button(e)
	if button == nil then button = 0 end
	if button ~= 0 and button ~= 1 and button ~= 2 then return st, {} end
	if not st.gesture then return st, begin_press(st, button, e, hit, opts or {}) end
	if st.gesture.button ~= button then return st, {} end
	-- A second press of the owner means its previous release was lost.
	-- Roll back that gesture and process the new press normally.
	local effects = cancel_gesture(st)
	for _, effect in begin_press(st, button, e, hit, opts or {}) do
		table.insert(effects, effect)
	end
	return st, effects
end

local function owned_gesture(st: State, e)
	local gesture = st.gesture
	if not gesture then return nil end
	local button = Interaction.button(e)
	if button == nil or button == gesture.button then return gesture end
	return nil
end

local function crossed_threshold(gesture, e)
	if e.local_x == nil or e.local_y == nil then return false end
	local dx, dy = e.local_x - gesture.sx, e.local_y - gesture.sy
	return dx * dx + dy * dy >= DRAG_THRESHOLD * DRAG_THRESHOLD
end

local function pan_to(gesture, e)
	return { type = "pan_to", x = gesture.px + e.local_x - gesture.sx, y = gesture.py + e.local_y - gesture.sy }
end

local function node_move(gesture, e)
	return { type = "node_move", dx = e.wx - gesture.wx, dy = e.wy - gesture.wy }
end

local function marquee_rect(gesture, e)
	local last = gesture.rect
	return {
		x0 = gesture.wx, y0 = gesture.wy,
		x1 = e.wx or (last and last.x1) or gesture.wx,
		y1 = e.wy or (last and last.y1) or gesture.wy,
	}
end

-- MOVE. e: { button, local_x, local_y, wx, wy }
function Interaction.move(st: State, e)
	local gesture = owned_gesture(st, e)
	if not gesture or e.local_x == nil or e.local_y == nil then return st, {} end
	if gesture.kind == "pending_right" then
		if not crossed_threshold(gesture, e) then return st, {} end
		gesture.kind = "pan"
	end
	if gesture.kind == "pan" then return st, fx(pan_to(gesture, e)) end
	if e.wx == nil or e.wy == nil then return st, {} end
	if gesture.kind == "pending_node" then
		if not crossed_threshold(gesture, e) then return st, {} end
		gesture.kind = "node"
		return st, fx({ type = "start_node_drag" }, node_move(gesture, e))
	end
	if gesture.kind == "node" then return st, fx(node_move(gesture, e)) end
	if gesture.kind == "wire" then
		gesture.cursor = { x = e.wx, y = e.wy, from_cell_id = gesture.from.cell_id, port = gesture.from.port }
	elseif gesture.kind == "pending_background" or gesture.kind == "marquee" then
		if gesture.kind == "pending_background" and not crossed_threshold(gesture, e) then return st, {} end
		gesture.kind = "marquee"
		gesture.rect = marquee_rect(gesture, e)
	end
	return st, {}
end

-- RELEASE. e: { button, x, y, local_x, local_y, wx, wy }
function Interaction.release(st: State, e)
	local gesture = owned_gesture(st, e)
	if not gesture then return st, {} end
	st.gesture = nil
	if gesture.kind == "pending_right" then
		-- A release may be the first event with the final pointer position.
		if crossed_threshold(gesture, e) then return st, fx(pan_to(gesture, e)) end
		return Interaction.context_menu(st, e)
	end
	if gesture.kind == "marquee" then
		-- Finalize with the release coordinates, not the last move.
		return st, fx({ type = "select_marquee", rect = marquee_rect(gesture, e), additive = gesture.shift })
	end
	if gesture.kind == "node" then
		local finish = { type = "end_node_drag" }
		if e.wx ~= nil and e.wy ~= nil then return st, fx(node_move(gesture, e), finish) end
		return st, fx(finish)
	end
	if gesture.kind == "wire" and e.wx ~= nil and e.wy ~= nil then
		return st, fx({ type = "end_wire", x = e.wx, y = e.wy, from = gesture.from })
	end
	return st, {}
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
