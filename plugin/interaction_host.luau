-- Host wiring for the interaction state machine (plugin/interaction.luau).
--
-- Translates Zeron pointer/key/wheel events into reducer calls and applies
-- effects to the app state in `ctx`. The reducer owns gesture classification;
-- the host keeps only a node-position baseline while a drag is active because
-- layout state belongs to the host, not the interaction reducer.
--
-- `ctx.ui` is passed explicitly so the module stays loadable/testable outside
-- the Zeron runtime.

local Interaction = require("./interaction")
local Canvas = require("./canvas")

local Host = {}

-- Flip to true to print the raw pointer events in the notice bar. Use it once on
-- the live Zeron host to see which button / coordinates the runtime really sends.
local DEBUG_POINTER = false
local function describe(e)
	return string.format("button=%s ctrl=%s x=%s y=%s lx=%s ly=%s", tostring(e.button), tostring(e.ctrl), tostring(e.x), tostring(e.y), tostring(e.local_x), tostring(e.local_y))
end

-- Dependencies that must be present at attach time: a missing one is a
-- programming error and must fail immediately, not on the first user click.
local REQUIRED_CTX = {
	"ui", "ui_settings", "session_id", "active_metablock", "project_root_path", "snapshot",
	"notice", "library_open", "library_category", "tool", "armed_place", "space_held",
	"zoom", "pan_x", "pan_y", "positions", "selected", "selected_many", "canvas",
	"canvas_keyboard", "wire_cursor", "select_cell", "selected_ids", "clone_positions",
	"interactive_cells", "open_code_panel", "components", "add_selected_component", "add_empty_block", "add_control",
	"push_history", "save_positions", "apply_metablock_intent", "refresh_graph",
	"observe", "Service", "zeron", "zoom_at", "show_context_menu", "reconnect_notebook",
}

function Host.attach(ctx)
	for _, key in REQUIRED_CTX do
		assert(ctx[key] ~= nil, "InteractionHost.attach: missing required ctx." .. key)
	end
	local ui = ctx.ui
	local ix = Interaction.new()
	local marquee_view = ui.use_state(nil)

	-- The reducer owns gesture decisions. The host keeps only the immutable
	-- baseline needed to turn node_move deltas into layout/history operations.
	local active_node_drag = nil
	local function sync()
		ctx.tool:set(ix.tool)
		ctx.armed_place:set(ix.armed)
		ctx.space_held:set(ix.space)
		local gesture = ix.gesture
		marquee_view:set(if gesture and gesture.kind == "marquee" then gesture.rect else nil)
		local cursor = if gesture and gesture.kind == "wire" then gesture.cursor else nil
		ctx.wire_cursor:set(cursor and { x = cursor.x, y = cursor.y } or nil)
	end

	local function press_opts()
		local cfg = ctx.ui_settings:get() or {}
		return {
			middle_pan = cfg.middle_pan,
			space_pan = cfg.space_pan,
			session_active = ctx.session_id:peek() ~= "",
			in_metablock = ctx.active_metablock:peek() ~= "",
			pan_x = ctx.pan_x:peek(),
			pan_y = ctx.pan_y:peek(),
			selected = ctx.selected_many:peek(),
		}
	end

	-- What is under the world point (x, y): output port, input port, node, or
	-- nil. Only visible cells are ever hit.
	local function hit_test(x, y)
		local cells = ctx.interactive_cells()
		local ps = ctx.positions:peek()
		for index = #cells, 1, -1 do
			local cell = cells[index]
			local pos = ps[cell.id] or { x = 0, y = 0 }
			for _, key in Canvas.output_ports(cell) do
				local py = Canvas.port(cell, key, true)
				if py ~= nil and Canvas.near(x, y, pos.x + Canvas.width, pos.y + py, 12 / ctx.zoom:peek()) then
					local instance = if type(cell.graphimo_instance) == "table" then cell.graphimo_instance else nil
					return { type = "output_port", cell_id = cell.id, port = key, variable = if instance then instance.result_var else key, output_index = if instance then tonumber(key) else nil }
				end
			end
			for _, name in Canvas.input_ports(cell) do
				local py = Canvas.port(cell, name, false)
				if py ~= nil and Canvas.near(x, y, pos.x, pos.y + py, 12 / ctx.zoom:peek()) then
					return { type = "input_port", cell_id = cell.id, port = name }
				end
			end
			if x >= pos.x and x <= pos.x + Canvas.width and y >= pos.y and y <= pos.y + Canvas.height(cell) then
				return { type = "node", id = cell.id }
			end
		end
		return nil
	end

	-- Connect a finished wire drag to the input port under (x, y), if any.
	local function wire_connect(x, y, from)
		for _, cell in ctx.interactive_cells() do
			local pos = ctx.positions:peek()[cell.id] or { x = 0, y = 0 }
			for _, name in Canvas.input_ports(cell) do
				local py = Canvas.port(cell, name, false)
				if cell.id ~= from.cell_id and py ~= nil and Canvas.near(x, y, pos.x, pos.y + py, 14 / ctx.zoom:peek()) then
					if ctx.active_metablock:peek() ~= "" then
						ctx.apply_metablock_intent({
							type = "connect",
							source = { element_id = from.cell_id, port = from.port },
							target = { element_id = cell.id, port = name },
						})
					else
						ctx.observe("Connect " .. tostring(from.variable) .. " to " .. name, function()
							local project_path = ctx.project_root_path:peek() ~= "" and ctx.project_root_path:peek() or (ctx.snapshot:peek().notebook.path or "")
							return ctx.Service.execute(ctx.zeron, project_path, "notebook.connect", {
								from_cell_id = from.cell_id, variable = from.variable, output_index = from.output_index, to_cell_id = cell.id, input_ref = name,
							})
						end, function(value)
							if type(cell.source) == "string" and type(value.source) == "string" and cell.source ~= value.source then
								ctx.push_history({ kind = "edit", cell_id = cell.id, before = cell.source, after = value.source })
							end
							ctx.notice:set("Python source updated; marimo owns the new dependency")
							ctx.refresh_graph()
						end, function(err) ctx.notice:set("Connection refused: " .. tostring(err) .. " · Open code to edit it") end)
					end
					return
				end
			end
		end
		ctx.notice:set("Drop an output port onto an input port")
	end

	-- Execute the effects emitted by the state machine. Effects are
	-- self-contained: they never read gesture state the transition cleared.
	local function fx(effects)
		for _, e in effects or {} do
			if e.type == "open_library" then
				ctx.library_category:set(e.category or "nodes")
				if ctx.open_library_drawer then ctx.open_library_drawer()
				else
					if ctx.close_right_panel then ctx.close_right_panel() end
					ctx.library_open:set(true)
				end
			elseif e.type == "close_library" then
				ctx.library_open:set(false)
			elseif e.type == "notice" then
				ctx.notice:set(e.text or "")
			elseif e.type == "select" then
				ctx.select_cell(e.id, e.additive == true)
			elseif e.type == "deselect" then
				ctx.selected_many:set({}); ctx.selected:set("")
			elseif e.type == "open_code" then
				ctx.open_code_panel()
			elseif e.type == "place_block" then
				local found = false
				for _, candidate in ctx.components:peek() do
					if candidate.id == e.component_id then
						for _, entry in candidate.callables or {} do
							if entry.name == e.callable then
								found = true
								ctx.add_selected_component(candidate, entry, { x = e.x, y = e.y })
							end
						end
					end
				end
				if not found then ctx.notice:set("That block is no longer in the library — reopen Add and pick again") end
			elseif e.type == "create_empty_block" then
				ctx.add_empty_block({ x = e.x, y = e.y })
			elseif e.type == "reconnect_notebook" then
				ctx.reconnect_notebook({ x = e.x, y = e.y })
			elseif e.type == "place_control" then
				ctx.add_control(e.control_kind, { x = e.x, y = e.y })
			elseif e.type == "pan_to" then
				ctx.pan_x:set(e.x); ctx.pan_y:set(e.y)
			elseif e.type == "marquee" then
				marquee_view:set(e.rect)
			elseif e.type == "start_node_drag" then
				local ps = ctx.positions:peek()
				local origins = {}
				for _, moving_id in ctx.selected_ids() do
					local origin = ps[moving_id]
					if origin then origins[moving_id] = { x = origin.x or 0, y = origin.y or 0 } end
				end
				-- Force-include the pressed node only if it is still selected:
				-- a Shift-click may have just toggled it off, and it must not drag.
				local gesture = ix.gesture
				local pressed_id = gesture and gesture.id
				if pressed_id and not origins[pressed_id] and ctx.selected_many:peek()[pressed_id] == true then
					local pos = ps[pressed_id] or { x = 0, y = 0 }
					origins[pressed_id] = { x = pos.x or 0, y = pos.y or 0 }
				end
				active_node_drag = {
					origins = origins,
					before_positions = ctx.clone_positions(ps),
				}
			elseif e.type == "node_move" then
				if not active_node_drag then continue end
				local next = table.clone(ctx.positions:peek())
				for id, origin in active_node_drag.origins do
					local position = table.clone(next[id] or {})
					position.x, position.y = origin.x + (e.dx or 0), origin.y + (e.dy or 0)
					next[id] = position
				end
				ctx.positions:set(next)
			elseif e.type == "end_node_drag" then
				local drag = active_node_drag
				active_node_drag = nil
				local before = drag and drag.before_positions or {}
				local after = ctx.clone_positions(ctx.positions:peek())
				local changed = false
				for id, point in after do
					local old = before[id]
					if not old or old.x ~= point.x or old.y ~= point.y then changed = true; break end
				end
				-- A plain click (no movement) must not save or create history.
				if changed then
					ctx.push_history({ kind = "layout", before = before, after = after })
					ctx.save_positions()
				end
			elseif e.type == "cancel_node_drag" then
				-- Roll back a node drag abandoned mid-gesture (Escape/tool switch).
				local drag = active_node_drag
				active_node_drag = nil
				if drag then ctx.positions:set(ctx.clone_positions(drag.before_positions)) end
			elseif e.type == "cancel_gesture" then
				-- wire/marquee/pan: nothing to commit
			elseif e.type == "select_marquee" then
				local r = e.rect
				local x0, x1 = math.min(r.x0, r.x1), math.max(r.x0, r.x1)
				local y0, y1 = math.min(r.y0, r.y1), math.max(r.y0, r.y1)
				local ps = ctx.positions:peek()
				local many = if e.additive then table.clone(ctx.selected_many:peek()) else {}
				local first = ctx.selected:peek()
				for _, cell in ctx.interactive_cells() do
					local p = ps[cell.id] or { x = 0, y = 0 }
					if p.x < x1 and p.x + Canvas.width > x0 and p.y < y1 and p.y + Canvas.height(cell) > y0 then
						many[cell.id] = true
						if first == "" then first = cell.id end
					end
				end
				ctx.selected_many:set(many)
				ctx.selected:set(first)
			elseif e.type == "end_wire" then
				ctx.wire_cursor:set(nil)
				wire_connect(e.x, e.y, e.from)
			elseif e.type == "context_menu" then
				ctx.show_context_menu({
					x = e.x, y = e.y, local_x = e.local_x, local_y = e.local_y,
				})
			end
		end
	end

	local function dispatch(effects)
		sync()
		fx(effects)
	end

	local function on_press(e)
		if DEBUG_POINTER then ctx.notice:set("press " .. describe(e)) end
		local keyboard_target = ctx.canvas_keyboard:peek()
		if keyboard_target then keyboard_target:focus() end
		local x, y = Canvas.point(e, ctx.zoom:peek(), ctx.pan_x:peek(), ctx.pan_y:peek())
		local hit = if Interaction.button(e) == 2 then nil else hit_test(x, y)
		local _, effects = Interaction.press(ix, {
			button = e.button, ctrl = e.ctrl, shift = e.shift == true, clicks = e.clicks,
			local_x = e.local_x or 0, local_y = e.local_y or 0, wx = x, wy = y,
		}, hit, press_opts())
		dispatch(effects)
	end

	local function on_move(e)
		local x, y = Canvas.point(e, ctx.zoom:peek(), ctx.pan_x:peek(), ctx.pan_y:peek())
		local _, effects = Interaction.move(ix, { button = e.button, ctrl = e.ctrl, local_x = e.local_x or 0, local_y = e.local_y or 0, wx = x, wy = y }, { pan_x = ctx.pan_x:peek(), pan_y = ctx.pan_y:peek() })
		dispatch(effects)
	end

	local function on_release(e)
		if DEBUG_POINTER then ctx.notice:set("release " .. describe(e)) end
		local x, y = Canvas.point(e, ctx.zoom:peek(), ctx.pan_x:peek(), ctx.pan_y:peek())
		local _, effects = Interaction.release(ix, {
			button = e.button, ctrl = e.ctrl,
			-- Fall back to canvas origin + local point when the runtime omits window coords.
			x = e.x or ((ctx.canvas.x or 0) + (e.local_x or 0)), y = e.y or ((ctx.canvas.y or 0) + (e.local_y or 0)),
			local_x = e.local_x or 0, local_y = e.local_y or 0, wx = x, wy = y,
		})
		dispatch(effects)
	end

	local function on_wheel(e)
		-- One normalized gesture per wheel event: zoom xor pan, never both,
		-- never an implicit zoom when both settings are off.
		local cfg = ctx.ui_settings:get() or {}
		local _, effects = Interaction.wheel(ix, e, {
			pinch_zoom = cfg.pinch_zoom, scroll_pan = cfg.scroll_pan,
			zoom = ctx.zoom:peek(), width = ctx.canvas.width, height = ctx.canvas.height,
		})
		for _, f in effects do
			if f.type == "zoom_at" then
				ctx.zoom_at(f.zoom, f.x, f.y)
			elseif f.type == "pan_by" then
				ctx.pan_x:set(ctx.pan_x:peek() + f.dx); ctx.pan_y:set(ctx.pan_y:peek() + f.dy)
			end
		end
		return #effects > 0
	end

	return {
		ix = ix,
		marquee_view = marquee_view,
		reset = function()
			dispatch(select(2, Interaction.reset(ix)))
		end,
		arm_add = function()
			dispatch(select(2, Interaction.add_pressed(ix)))
		end,
		set_tool = function(next)
			dispatch(select(2, Interaction.tool_selected(ix, next)))
		end,
		toggle_library = function(open)
			if open and ctx.open_library_drawer then ctx.open_library_drawer()
			elseif not open and ctx.close_library_drawer then ctx.close_library_drawer()
			else
				if open and ctx.close_right_panel then ctx.close_right_panel() end
				ctx.library_open:set(open)
			end
		end,
		open_code_panel = function() ctx.open_code_panel() end,
		choose_item = function(component_id, callable)
			dispatch(select(2, Interaction.library_item_chosen(ix, component_id, callable)))
		end,
		choose_control = function(control_kind)
			dispatch(select(2, Interaction.control_chosen(ix, control_kind)))
		end,
		escape = function()
			dispatch(select(2, Interaction.escape(ix)))
		end,
		space = function(down)
			Interaction.space(ix, down)
			sync()
		end,
		open_context_menu = function(point)
			dispatch(select(2, Interaction.context_menu(ix, point)))
		end,
		on_press = on_press,
		on_move = on_move,
		on_release = on_release,
		on_wheel = on_wheel,
		-- Pending wire for the canvas draw overlay, or nil.
		pending_wire = function()
			local gesture = ix.gesture
			if gesture and gesture.kind == "wire" then
				local from, cursor = gesture.from or {}, gesture.cursor or {}
				return {
					from_cell_id = from.cell_id,
					port = from.port,
					x = cursor.x or 0,
					y = cursor.y or 0,
				}
			end
			return nil
		end,
	}
end

return Host
