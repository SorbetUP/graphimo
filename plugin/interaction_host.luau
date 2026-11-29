-- Host wiring for the interaction state machine (plugin/interaction.luau).
--
-- Owns the live gesture state (ix, drag, marquee view) and translates Zeron
-- pointer/key/wheel events into reducer calls, then executes the emitted
-- effects against the app state passed in `ctx`. Keeping this out of
-- init.luau keeps the main chunk under the Luau register limit and makes the
-- whole interaction layer one module.

local Interaction = require("./interaction")
local Canvas = require("./canvas")

local Host = {}

function Host.attach(ctx)
	local ix = Interaction.new()
	local drag
	local marquee_view = ui.use_state(nil)

	-- The reducer owns the decisions; tool/armed_place/space_held are the
	-- reactive view of it, re-synced after each event.
	local function sync()
		ctx.tool:set(ix.tool)
		ctx.armed_place:set(ix.armed)
		ctx.space_held:set(ix.space)
		drag = ix.drag
		marquee_view:set(ix.marquee)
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
				if Canvas.near(x, y, pos.x + Canvas.width, pos.y + Canvas.port(cell, key, true), 12 / ctx.zoom:peek()) then
					local instance = if type(cell.graphimo_instance) == "table" then cell.graphimo_instance else nil
					return { type = "output_port", cell_id = cell.id, port = key, variable = if instance then instance.result_var else key, output_index = if instance then tonumber(key) else nil }
				end
			end
			for _, name in Canvas.input_ports(cell) do
				if Canvas.near(x, y, pos.x, pos.y + Canvas.port(cell, name, false), 12 / ctx.zoom:peek()) then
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
				if cell.id ~= from.cell_id and Canvas.near(x, y, pos.x, pos.y + Canvas.port(cell, name, false), 14 / ctx.zoom:peek()) then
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

	-- Execute the effects emitted by the state machine.
	local function fx(effects)
		for _, e in effects or {} do
			if e.type == "open_library" then
				ctx.library_category:set(e.category or "nodes")
				ctx.library_open:set(true)
			elseif e.type == "close_library" then
				ctx.library_open:set(false)
			elseif e.type == "notice" then
				ctx.notice:set(e.text or "")
			elseif e.type == "select" then
				ctx.select_cell(e.id, e.additive == true)
			elseif e.type == "deselect" then
				ctx.selected_many:set({}); ctx.selected:set("")
			elseif e.type == "open_inspector" then
				ctx.open_inspector()
			elseif e.type == "place_block" then
				for _, candidate in ctx.components:peek() do
					if candidate.id == e.component_id then
						for _, entry in candidate.callables or {} do
							if entry.name == e.callable then ctx.add_selected_component(candidate, entry, { x = e.x, y = e.y }) end
						end
					end
				end
			elseif e.type == "pan_to" then
				ctx.pan_x:set(e.x); ctx.pan_y:set(e.y)
			elseif e.type == "start_right_pan" then
				ix.drag = { kind = "pan", x = e.x, y = e.y, px = ctx.pan_x:peek(), py = ctx.pan_y:peek() }
				drag = ix.drag
			elseif e.type == "wire_cursor" then
				ctx.wire_cursor:set(e.cursor)
			elseif e.type == "marquee" then
				marquee_view:set(e.rect)
			elseif e.type == "start_node_drag" then
				local ps = ctx.positions:peek()
				local origins = {}
				for _, moving_id in ctx.selected_ids() do
					local origin = ps[moving_id]
					if origin then origins[moving_id] = { x = origin.x or 0, y = origin.y or 0 } end
				end
				local pos = ps[e.id] or { x = 0, y = 0 }
				if not origins[e.id] then origins[e.id] = { x = pos.x or 0, y = pos.y or 0 } end
				ix.drag.origins = origins
				ix.drag.before_positions = ctx.clone_positions(ps)
				drag = ix.drag
			elseif e.type == "node_move" then
				local next = table.clone(ctx.positions:peek())
				for id, origin in (drag and drag.origins) or {} do
					local position = table.clone(next[id] or {})
					position.x, position.y = origin.x + (e.dx or 0), origin.y + (e.dy or 0)
					next[id] = position
				end
				ctx.positions:set(next)
			elseif e.type == "end_node_drag" then
				local before = (drag and drag.before_positions) or {}
				local after = ctx.clone_positions(ctx.positions:peek())
				local changed = false
				for id, point in after do
					local old = before[id]
					if not old or old.x ~= point.x or old.y ~= point.y then changed = true; break end
				end
				if changed then ctx.push_history({ kind = "layout", before = before, after = after }) end
				ctx.save_positions()
			elseif e.type == "select_marquee" then
				local r = e.rect
				local x0, x1 = math.min(r.x0, r.x1), math.max(r.x0, r.x1)
				local y0, y1 = math.min(r.y0, r.y1), math.max(r.y0, r.y1)
				local ps = ctx.positions:peek()
				local many, first = {}, ""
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
				-- host-owned: the ds ContextMenu claims the plain right click
			end
		end
	end

	local function dispatch(result)
		sync()
		fx(result)
	end

	local function on_press(e)
		local keyboard_target = ctx.canvas_keyboard:peek()
		if keyboard_target then keyboard_target:focus() end
		local x, y = Canvas.point(e, ctx.zoom:peek(), ctx.pan_x:peek(), ctx.pan_y:peek())
		local hit = if e.button == 2 then nil else hit_test(x, y)
		local _, effects = Interaction.press(ix, {
			button = e.button, shift = e.shift == true, clicks = e.clicks,
			local_x = e.local_x or 0, local_y = e.local_y or 0, wx = x, wy = y,
		}, hit, press_opts())
		dispatch(effects)
	end

	local function on_move(e)
		local x, y = Canvas.point(e, ctx.zoom:peek(), ctx.pan_x:peek(), ctx.pan_y:peek())
		local _, effects = Interaction.move(ix, { button = e.button, local_x = e.local_x or 0, local_y = e.local_y or 0, wx = x, wy = y })
		dispatch(effects)
	end

	local function on_release(e)
		local x, y = Canvas.point(e, ctx.zoom:peek(), ctx.pan_x:peek(), ctx.pan_y:peek())
		local _, effects = Interaction.release(ix, { button = e.button, local_x = e.local_x or 0, local_y = e.local_y or 0, wx = x, wy = y })
		dispatch(effects)
		if ix.drag == nil then ctx.wire_cursor:set(nil) end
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
		return true
	end

	return {
		ix = ix,
		marquee_view = marquee_view,
		arm_add = function()
			dispatch(select(2, Interaction.add_pressed(ix)))
		end,
		set_tool = function(next)
			dispatch(select(2, Interaction.tool_selected(ix, next)))
		end,
		toggle_library = function(open)
			ctx.library_open:set(open)
			dispatch(select(2, Interaction.library_toggled(ix, open)))
		end,
		choose_item = function(component_id, callable)
			dispatch(select(2, Interaction.library_item_chosen(ix, component_id, callable)))
		end,
		escape = function()
			dispatch(select(2, Interaction.escape(ix)))
		end,
		space = function(down)
			Interaction.space(ix, down)
			sync()
		end,
		on_press = on_press,
		on_move = on_move,
		on_release = on_release,
		on_wheel = on_wheel,
		-- Pending wire for the canvas draw overlay, or nil.
		pending_wire = function()
			if drag and drag.kind == "wire" then
				local p = ctx.wire_cursor:peek() or { x = 0, y = 0 }
				return { from_cell_id = drag.cell_id, port = drag.port, x = p.x or 0, y = p.y or 0 }
			end
			return nil
		end,
	}
end

return Host
