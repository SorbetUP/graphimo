-- Headless harness for the real plugin/init.luau. The pytest wrapper
-- (tests/test_luau_init_harness.py) generates tests/.harness/ with a copy of
-- init.luau (plus ui-prelude shims for every plugin module and ds component),
-- then runs: luau tests/luau_init_harness_driver.luau
--
-- The driver loads the plugin, builds the page twice (empty state, then after
-- a canned "Open notebook" flow), and fires every event handler, draw callback
-- and registered tool. Any runtime error fails the driver.

local runtime = require("./luau_harness_runtime")
local zeron_factory = require("./luau_harness_zeron")
local Canvas = require("./.harness/canvas")
local after_queue = runtime.after_queue
local failures = runtime.failures

local function fail(msg)
	table.insert(failures, msg)
	print("HARNESS-FAIL: " .. msg)
end
local function guard(label, fn, ...)
	local ok, err = pcall(fn, ...)
	if not ok then fail(label .. ": " .. tostring(err)) end
end
local function has_component_state_value(expected)
	for _, states in runtime.component_state_sets do
		for _, state in states do
			if type(state) == "table" and state.v == expected then return true end
		end
	end
	return false
end
local function has_run_id(run_id)
	for _, states in runtime.component_state_sets do
		for _, state in states do
			local value = if type(state) == "table" then state.v else nil
			if type(value) == "table" then
				for _, item in value do
					if type(item) == "table" and item.run_id == run_id then return true end
				end
			end
		end
	end
	return false
end

------------------------------------------------------------ load plugin ---
guard("require plugin/init", function() require("./.harness/init_entry") end)
local registry = zeron_factory.registry
if #registry.pages == 0 then
	fail("no page registered")
	print("INIT_HARNESS_FAILED (no page)")
	error("INIT_HARNESS_FAILED", 0)
end

----------------------------------------------------------------- helpers ---
local function eval_cond(cond)
	if type(cond) == "function" then
		local ok, v = pcall(cond)
		if not ok then fail("ui.show condition: " .. tostring(v)); return nil end
		return v
	end
	if type(cond) == "table" and type(cond.get) == "function" then return cond:get() end
	return cond
end

local on_key_handler = nil
local canvas_key_ref = nil
local canvas_pointer_surface = nil
local function walk(node, visit)
	if type(node) ~= "table" then return end
	if node.__show then
		if eval_cond(node.cond) then walk(node.child, visit) end
		return
	end
	if node.__presence then
		local ok, watched = pcall(node.watch)
		if not ok then fail("presence watch: " .. tostring(watched)); return end
		local rok, rendered = pcall(node.render, watched)
		if rok then walk(rendered, visit) else fail("presence render: " .. tostring(rendered)) end
		return
	end
	if node.__each then
		local list = node.list
		if type(list) == "table" and type(list.get) == "function" then list = list:get() end
		if type(list) == "table" then
			for i, item in list do
				local ok, child = pcall(node.fn, item, i)
				if ok then walk(child, visit) else fail("each callback: " .. tostring(child)) end
			end
		end
		return
	end
	visit(node)
	for key, value in node.props or {} do
		local name = tostring(key)
		if type(value) == "function" and not string.match(name, "^on_")
			and name ~= "draw" and name ~= "block_view" and name ~= "key" and name ~= "ref" then
			guard("render getter " .. name .. " on " .. tostring(node.__kind or "?"), value)
		end
	end
	for _, child in node do if type(child) == "table" then walk(child, visit) end end
	for _, child in node.props or {} do walk(child, visit) end
end

local function fake_canvas()
	local mt
	mt = { __index = function(_t, key)
		if key == "measure_text" then return function(_self, _text) return { w = 10, h = 12 } end end
		return function(_self, ...) return nil end
	end }
	return setmetatable({}, mt)
end

local function fake_event(overrides)
	local e = { local_x = 10, local_y = 10, x = 10, y = 10, dx = 0, dy = 0, button = 0,
		key = "", cmd = false, meta = false, ctrl = false, shift = false, alt = false }
	for k, v in overrides or {} do e[k] = v end
	return e
end

local function click_canvas_cell(cell, point)
	if not canvas_pointer_surface then fail("canvas pointer event surface was not found"); return end
	local click = fake_event({ local_x = point.x, local_y = point.y, x = point.x, y = point.y, button = 0 })
	guard("canvas press " .. tostring(cell.id), canvas_pointer_surface.on_press, click)
	guard("canvas release " .. tostring(cell.id), canvas_pointer_surface.on_release, click)
end

local function text_content(node, seen)
	if type(node) == "string" then return node end
	if type(node) ~= "table" then return "" end
	seen = seen or {}
	if seen[node] then return "" end
	seen[node] = true
	local parts = {}
	local props = node.props or {}
	for _, value in props do
		if type(value) == "string" then table.insert(parts, value)
		elseif type(value) == "function" then
			local ok, resolved = pcall(value)
			if ok and type(resolved) == "string" then table.insert(parts, resolved) end
		elseif type(value) == "table" then table.insert(parts, text_content(value, seen)) end
	end
	for _, value in node do
		if type(value) == "string" then table.insert(parts, value)
		elseif type(value) == "table" then table.insert(parts, text_content(value, seen)) end
	end
	return table.concat(parts, " ")
end

local function collect_buttons(tree)
	local buttons = {}
	walk(tree, function(node)
		local props = node.props or {}
		if type(props.on_click) == "function" then
			local label = props.label or props[1] or ""
			if type(label) == "function" then
				local ok, value = pcall(label)
				label = if ok then value else ""
			end
			if type(label) ~= "string" or label == "" then label = text_content(node) end
			table.insert(buttons, { label = tostring(label), fn = props.on_click, kind = node.__kind or "?", disabled = props.disabled })
		end
	end)
	return buttons
end

local function collect_text_values(tree)
	local values = {}
	walk(tree, function(node)
		if node.__kind ~= "text" then return end
		local value = (node.props or {})[1]
		if type(value) == "function" then
			local ok, result = pcall(value)
			if ok then value = result else fail("text getter: " .. tostring(result)) end
		end
		if type(value) == "string" then table.insert(values, value) end
	end)
	return values
end

local function exercise_tree(tree, label, skip_buttons)
	walk(tree, function(node)
		local props = node.props or {}
		local kind = node.__kind or "?"
		if type(props.draw) == "function" then
			guard(label .. " draw " .. kind, function() props.draw(fake_canvas(), 800, 600) end)
		end
		if type(props.on_mount) == "function" then
			local element = if props.ref and type(props.ref.peek) == "function" then props.ref:peek() else { focus = function() end }
			guard(label .. " on_mount " .. kind, function() props.on_mount(element) end)
		end
		if type(props.on_key) == "function" then
			on_key_handler = props.on_key
			canvas_key_ref = props.ref
		end
		if type(props.on_press) == "function" and type(props.on_release) == "function"
			and type(props.on_pointer_move) == "function" and props.pointer_events == "auto" then
			canvas_pointer_surface = props
		end
		if not skip_buttons and type(props.on_click) == "function" then
			guard(label .. " on_click " .. kind, function() props.on_click() end)
		end
		if type(props.on_press) == "function" then
			guard(label .. " on_press " .. kind, function() props.on_press(fake_event()) end)
			guard(label .. " on_press middle " .. kind, function() props.on_press(fake_event({ button = 1 })) end)
			guard(label .. " on_press shift " .. kind, function() props.on_press(fake_event({ shift = true })) end)
		end
		if type(props.on_release) == "function" then
			guard(label .. " on_release " .. kind, function() props.on_release(fake_event()) end)
		end
		if type(props.on_pointer_move) == "function" then
			guard(label .. " on_move " .. kind, function() props.on_pointer_move(fake_event({ dx = 3, dy = 4 })) end)
		end
		if type(props.on_wheel) == "function" then
			guard(label .. " on_wheel dy " .. kind, function() props.on_wheel(fake_event({ dy = -120 })) end)
			guard(label .. " on_wheel pinch " .. kind, function() props.on_wheel(fake_event({ dy = -60, ctrl = true })) end)
			guard(label .. " on_wheel dx " .. kind, function() props.on_wheel(fake_event({ dx = 30, dy = 0 })) end)
			guard(label .. " on_wheel shift " .. kind, function() props.on_wheel(fake_event({ dy = 40, shift = true })) end)
		end
		if type(props.on_change) == "function" then
			guard(label .. " on_change " .. kind, function() props.on_change("test") end)
		end
	end)
end

local function drain_after(cap)
	local n = 0
	while #after_queue > 0 and n < (cap or 300) do
		n += 1
		local fn = table.remove(after_queue, 1)
		guard("ui.after #" .. tostring(n), fn)
	end
end

local function dispatch_canvas_key(event, label)
	if not canvas_key_ref or runtime.focused_element ~= canvas_key_ref:peek() then
		fail((label or "canvas key") .. " was not delivered because the keyboard element lacked focus")
		return false
	end
	if not on_key_handler then
		fail((label or "canvas key") .. " has no handler")
		return false
	end
	local handled = on_key_handler(fake_event(event))
	if handled ~= true then fail((label or "canvas key") .. " was not handled") end
	return handled == true
end

--------------------------------------------------------------- scenario ----
local page = registry.pages[1]
local choose_notebook_action
local empty_tree
guard("page.build (empty)", function()
	empty_tree = page.build({})
	for _, button in collect_buttons(empty_tree) do
		if button.label == "Open notebook" then choose_notebook_action = button.fn end
	end
	walk(empty_tree, function(node)
		local items = node.props and node.props.items
		if type(items) == "function" then
			local ok, values = pcall(items)
			if ok and type(values) == "table" then
				for _, item in values do
					if item.label == "Open notebook" and type(item.on_select) == "function" then
						choose_notebook_action = item.on_select
					end
				end
			end
		end
	end)
	exercise_tree(empty_tree, "empty")
end)
drain_after(50)

-- open the canned notebook through the real "Open notebook" handler chain
local tree
guard("open notebook flow", function()
	tree = page.build({})
	walk(tree, function(node)
		local props = node.props or {}
		if type(props.on_click) == "function" and node.__kind == "button" then
			local raw_label = props.label or props[1] or ""
			if type(raw_label) == "function" then
				local ok, value = pcall(raw_label)
				raw_label = if ok then value else ""
			end
			local label = tostring(raw_label)
			if string.find(label, "Open notebook", 1, true) then
				choose_notebook_action = props.on_click
				props.on_click()
			end
		end
	end)
end)
drain_after(200)

-- Populated phase on ONE tree, so state mutations (library category tabs,
-- selection opening the inspector rail) are visible to later walks of the
-- same tree. Presets must be active before its Insert/Add block buttons are
-- collected.
tree = tree or page.build({})
-- The notebook.inspect fixture omits its notebook envelope; refresh runs above
-- exercise the UI boundary normalizer against the still-live cell/edge graph.

-- Capture the real page handlers, then select fixture cell c2 through the
-- canvas host at its default world-to-screen location before any pointer or
-- wheel smoke interactions alter the camera.
walk(tree, function(node)
	local props = node.props or {}
	if type(props.on_key) == "function" then on_key_handler = props.on_key; canvas_key_ref = props.ref end
	if type(props.on_press) == "function" and type(props.on_release) == "function"
		and type(props.on_pointer_move) == "function" and props.pointer_events == "auto" then
		canvas_pointer_surface = props
	end
end)

local clicked_cell
local c1, c2, point
if not canvas_pointer_surface then
	fail("canvas pointer event surface was not found")
else
	if canvas_pointer_surface.on_key ~= on_key_handler then
		fail("canvas keyboard handler must share the focusable pointer surface")
	end
	if canvas_pointer_surface.focusable ~= true or canvas_pointer_surface.ref ~= canvas_key_ref then
		fail("canvas pointer surface must own the focusable keyboard ref")
	end
	-- Fit with the actual canvas shortcut so the known fixture cell lies in the
	-- viewport, then click its computed center through the host.
	if canvas_key_ref then canvas_key_ref:peek().focus() end
	dispatch_canvas_key({ key = "0", cmd = true }, "Cmd+0 before clipboard")
	for _, candidate in registry.inspect_payload.cells do
		if candidate.id == "c1" then c1 = candidate elseif candidate.id == "c2" then c2 = candidate end
	end
	if c1 and c2 then
		local left, top = 400, 80
		local right = 720 + Canvas.width
		local bottom = math.max(top + Canvas.height(c1), top + Canvas.height(c2))
		local scale = math.clamp(math.min((800 - 64) / (right - left), (600 - 64) / (bottom - top), 1.3), 0.35, 1.3)
		local pan_x = (800 - (right - left) * scale) / 2 - left * scale
		local pan_y = (600 - (bottom - top) * scale) / 2 - top * scale
		point = { x = pan_x + (720 + Canvas.width / 2) * scale, y = pan_y + (80 + Canvas.height(c2) / 2) * scale }
	end
	if not point then
		fail("c2 fixture block was unavailable for canvas selection")
	else
		click_canvas_cell(c2, point)
		if not canvas_key_ref or runtime.focused_element ~= canvas_key_ref:peek() then
			fail("canvas host selection did not focus the keyboard element")
		else
			local writes_before = #runtime.clipboard_writes
			dispatch_canvas_key({ key = "c", cmd = true }, "Cmd+C")
			if #runtime.clipboard_writes ~= writes_before + 1 then
				fail("Cmd+C did not write exactly one system clipboard value")
			else
				local ok, payload = pcall(runtime.json.decode, runtime.clipboard_text)
				if not ok or type(payload) ~= "table" or payload.app ~= "graphimo" or type(payload.cells) ~= "table" then
					fail("Cmd+C clipboard value is not the Graphimo cells envelope")
				else
					local record = payload.cells[1]
					-- Clipboard data deliberately excludes marimo cell IDs: a paste may
					-- target another notebook and must create fresh cells there.
					if #payload.cells ~= 1 or type(record) ~= "table" or record.id ~= nil
						or record.source ~= c2.source or record.x ~= 720 or record.y ~= 80 then
						fail("Cmd+C clipboard mismatch: count=" .. tostring(#payload.cells)
							.. " id=" .. tostring(type(record) == "table" and record.id)
							.. " source_matches=" .. tostring(type(record) == "table" and record.source == c2.source)
							.. " x=" .. tostring(type(record) == "table" and record.x)
							.. " y=" .. tostring(type(record) == "table" and record.y))
					else
						clicked_cell = table.clone(record)
					end
				end
			end
		end
	end
end

-- Cutting uses the same verified clipboard snapshot as copy, then deletes only
-- the selected notebook cell through the existing undoable delete path.
if clicked_cell and c2 then
	local deletes_before, clipboard_before = 0, runtime.clipboard_text
	for _, request in registry.service_requests do
		if request.action == "notebook.delete" then deletes_before += 1 end
	end
	if dispatch_canvas_key({ key = "x", cmd = true }, "Cmd+X") then
		drain_after(100)
		local cut_delete
		local deletes_after = 0
		for _, request in registry.service_requests do
			if request.action == "notebook.delete" then
				deletes_after += 1
				if request.args and request.args.cell_id == c2.id then cut_delete = request end
			end
		end
		if deletes_after ~= deletes_before + 1 or not cut_delete then
			fail("Cmd+X did not delete exactly the selected cell")
		end
		if runtime.clipboard_text ~= clipboard_before then
			fail("Cmd+X changed the copied Graphimo clipboard payload")
		end
		if not has_component_state_value("Cut 1 block(s) to the clipboard") then
			fail("Cmd+X did not report successful cut after the selected cell was deleted")
		end
	else
		fail("Cmd+X was not handled")
	end
	registry.test_controls.reject_action = "notebook.delete"
	click_canvas_cell(c2, point)
	if dispatch_canvas_key({ key = "x", cmd = true }, "Cmd+X rejected delete") then
		drain_after(100)
		if not has_component_state_value("Could not delete every selected cell: injected harness rejection") then
			fail("failed Cmd+X did not replace the pending cut notice with the delete error")
		end
		if has_component_state_value("Cut 1 block(s) to the clipboard") then
			fail("failed Cmd+X reported a completed cut")
		end
	else
		fail("Cmd+X failure path was not handled")
	end
end

-- Reproduce the user path: select a real @node instance, click its visible
-- Open code action, resolve component.function.read, then build/traverse the
-- code drawer. This previously was not covered by the harness.
if c1 and point then
	local left, top = 400, 80
	local right = 720 + Canvas.width
	local bottom = math.max(top + Canvas.height(c1), top + Canvas.height(c2))
	local scale = math.clamp(math.min((800 - 64) / (right - left), (600 - 64) / (bottom - top), 1.3), 0.35, 1.3)
	local pan_x = (800 - (right - left) * scale) / 2 - left * scale
	local pan_y = (600 - (bottom - top) * scale) / 2 - top * scale
	local p1 = { x = pan_x + (400 + Canvas.width / 2) * scale, y = pan_y + (80 + Canvas.height(c1) / 2) * scale }
	click_canvas_cell(c1, p1)
	dispatch_canvas_key({ key = "2", shift = true }, "Shift+2 before Open code")
	tree = page.build({})
	local open_code
	for _, button in collect_buttons(tree) do
		if button.label == "Open code" then open_code = button.fn end
	end
	if not open_code then
		-- The canvas shortcut is the same production callback and keeps this
		-- scenario independent of whether the host renders card quick-actions.
		guard("Open code keyboard action", function()
			on_key_handler(fake_event({ key = "o" }))
		end)
	else
		guard("Open code @node action", open_code)
	end
	drain_after(100)
	local code_tree
	guard("build code drawer after Open code", function() code_tree = page.build({}) end)
	if code_tree then walk(code_tree, function(node)
		if node.__kind == "code_editor" then
			local props = node.props or {}
			if props.language ~= "python" then fail("@node code editor did not use Python language") end
			if type(props.readonly) ~= "boolean" then fail("@node code editor readonly prop must be boolean") end
			if type(props.value) ~= "table" or type(props.value.peek) ~= "function" then
				fail("@node code editor value is not a readable state")
			elseif props.value:peek() ~= "import math\n\nfrom graphimo import node\n\n\ndef prepare_digits():\n    return math.sqrt(4)\n\n\n@node\ndef load_digits() -> tuple:\n    return 1, 2\n" then
				fail("complete block source was not loaded into the code editor")
			end
		end
	end) end
	local read_requested = false
	for _, request in registry.service_requests do
		if request.action == "component.function.read" then read_requested = true end
	end
	if not read_requested then fail("Open code did not request the selected @node source") end
end

-- A per-card Run action must target that card even when several cards are
-- selected and another one is the primary selection.
if c1 and c2 and canvas_pointer_surface then
	local ui_settings = registry.states["ui-settings-v1"]
	if ui_settings then
		local next_settings = table.clone(ui_settings:peek() or {})
		next_settings.quick_actions = "selection"
		ui_settings:set(next_settings)
	end
	dispatch_canvas_key({ key = "2", shift = true }, "Shift+2 before card Run")
	dispatch_canvas_key({ key = "a", cmd = true }, "Cmd+A before card Run")
	local run_count = #registry.service_requests
	dispatch_canvas_key({ key = "r" }, "R before card Run")
	drain_after(100)
	local primary_run
	for index = run_count + 1, #registry.service_requests do
		local request = registry.service_requests[index]
		if request.action == "notebook.run" then primary_run = request end
	end
	tree = page.build({})
	local quick_runs = {}
	for _, button in collect_buttons(tree) do if button.label == "Run" then table.insert(quick_runs, button.fn) end end
	if #quick_runs < 2 or not primary_run then
		fail("multi-selection did not render per-card Run actions (count=" .. tostring(#quick_runs) .. ", primary=" .. tostring(primary_run and primary_run.args and primary_run.args.cell_id) .. ")")
	else
		local card_targeted_different_cell = false
		for index = 2, #quick_runs do
			run_count = #registry.service_requests
			guard("run selected card action " .. tostring(index), quick_runs[index])
			drain_after(100)
			for request_index = run_count + 1, #registry.service_requests do
				local request = registry.service_requests[request_index]
				if request.action == "notebook.run" and request.args and request.args.cell_id ~= primary_run.args.cell_id then
					card_targeted_different_cell = true
				end
			end
		end
		if not card_targeted_different_cell then
			fail("every card Run action targeted the primary selection")
		end
	end
end

if not clicked_cell then fail("host click plus Cmd+C did not serialize a selected fixture block") end

local restore_count_before = 0
for _, request in registry.service_requests do
		if request.action == "notebook.duplicate_cells" then restore_count_before += 1 end
end
	local stale_inspections_before = registry.test_controls.stale_inspections
	registry.test_controls.delay_duplicate_visibility = true
if dispatch_canvas_key({ key = "v", ctrl = true }, "Ctrl+V with stale inspect") then
	drain_after(100)
	if registry.test_controls.stale_inspections ~= stale_inspections_before + 1 then
		fail("paste regression did not actually receive the delayed notebook.inspect response")
	end
	local restore_count_after, restore_request = 0, nil
	for _, request in registry.service_requests do
		if request.action == "notebook.duplicate_cells" then restore_count_after += 1; restore_request = request end
	end
	if restore_count_after ~= restore_count_before + 1 or type(restore_request) ~= "table" then
		fail("Ctrl+V did not issue exactly one notebook.duplicate_cells request")
	else
		local records = restore_request.args and restore_request.args.records or {}
		if #records ~= 1 or not clicked_cell or records[1].source ~= clicked_cell.source
			or records[1].x ~= clicked_cell.x or records[1].y ~= clicked_cell.y then
			fail("notebook.duplicate_cells did not receive the copied source and position")
		end
		local new_id = registry.restored_ids[#registry.restored_ids]
		local saved_layout
		for _, request in registry.service_requests do
			if request.action == "layout.set" and request.args and request.args.layout and new_id and request.args.layout[new_id] then
				saved_layout = request.args.layout[new_id]
			end
		end
		if not new_id or not saved_layout or saved_layout.x ~= clicked_cell.x + 40 or saved_layout.y ~= clicked_cell.y + 40 then
			fail("paste did not save the returned cell ID at the copied position offset by +40,+40")
		end
		local nudge_before = #registry.service_requests
		if dispatch_canvas_key({ key = "arrowright" }, "ArrowRight after paste") then
			drain_after(100)
			local nudged_layout
			for index = nudge_before + 1, #registry.service_requests do
				local request = registry.service_requests[index]
				if request.action == "layout.set" and request.args and request.args.layout and new_id then
					nudged_layout = request.args.layout[new_id]
				end
			end
			if not nudged_layout or nudged_layout.x ~= clicked_cell.x + 50 then
				fail("paste did not select the new cell for immediate keyboard movement")
			end
		end
		tree = page.build({})
		local undo_button, redo_button
		for _, button in collect_buttons(tree) do
			if button.label == "Undo" then undo_button = button end
			if button.label == "Redo" then redo_button = button end
		end
		local undo_disabled = if not undo_button then true elseif type(undo_button.disabled) == "function" then undo_button.disabled() else undo_button.disabled == true
		if undo_disabled then fail("Undo stayed disabled after pasting a block") end
		if undo_button then guard("undo pasted-block movement", undo_button.fn); drain_after(100) end
		local reverted_layout
		for index = nudge_before + 1, #registry.service_requests do
			local request = registry.service_requests[index]
			if request.action == "layout.set" and request.args and request.args.layout and new_id then
				reverted_layout = request.args.layout[new_id]
			end
		end
		if not reverted_layout or reverted_layout.x ~= clicked_cell.x + 40 then
			fail("undo did not restore the pasted cell's original clipboard offset")
		end
		tree = page.build({})
		undo_button = nil
		for _, button in collect_buttons(tree) do if button.label == "Undo" then undo_button = button end end
		if not undo_button then fail("Undo button disappeared after undoing pasted-block movement") end
		if undo_button then guard("undo pasted block", undo_button.fn); drain_after(100) end
		local deleted_paste = false
		for _, request in registry.service_requests do
			if request.action == "notebook.delete" and request.args and request.args.cell_id == new_id then deleted_paste = true end
		end
		if not deleted_paste then fail("Undo did not delete the pasted marimo cell") end
		tree = page.build({})
		for _, button in collect_buttons(tree) do
			if button.label == "Redo" then redo_button = button end
		end
		local redo_disabled = if not redo_button then true elseif type(redo_button.disabled) == "function" then redo_button.disabled() else redo_button.disabled == true
		if redo_disabled then fail("Redo stayed disabled after undoing the pasted block") end
		if redo_button then guard("redo pasted block", redo_button.fn); drain_after(100) end
	end
end

guard("page.build (populated) library toggle", function()
	for _, button in collect_buttons(tree) do
		if button.label == "Library" then guard("library toggle on_click", button.fn) end
	end
end)
guard("page.build (populated) presets tab", function()
	for _, button in collect_buttons(tree) do
		if button.label == "Presets" then guard("tab presets on_click", button.fn) end
	end
end)
drain_after(50)
guard("page.build (populated) blocks first", function()
	for _, button in collect_buttons(tree) do
		if string.find(button.label, "Insert", 1, true) or string.find(button.label, "Add block", 1, true) then
			guard("blocks on_click " .. button.label, button.fn)
		end
	end
end)
drain_after(200)
guard("page.build (populated)", function()
	exercise_tree(tree, "full", true)
	-- still click the remaining (non-Blocks) buttons
	for _, button in collect_buttons(tree) do
		if not (string.find(button.label, "Insert", 1, true) or string.find(button.label, "Add block", 1, true)) then
			guard("full on_click " .. button.label, button.fn)
		end
	end
end)
drain_after(200)
-- if a library "Add" click opened the inspector rail, switch it to the Logs
-- tab and cover the logs panel handlers too
for _, button in collect_buttons(tree) do
	if button.label == "Logs" then guard("tab logs on_click", button.fn) end
end
for _, button in collect_buttons(tree) do
	local label = button.label
	if string.find(label, "Read marimo log", 1, true) or string.find(label, "Read events", 1, true)
		or string.find(label, "Export", 1, true) or string.find(label, "technical cells", 1, true) then
		guard("logs on_click " .. label, button.fn)
	end
end
exercise_tree(tree, "logs", true)
drain_after(200)

-- Remaining keyboard shortcuts are smoke-tested separately; C/V are covered
-- above by the behavioral scenario with selected state and side-effect checks.
if on_key_handler then
	local keys = {
		{ key = "z", cmd = true }, { key = "z", cmd = true, shift = true }, { key = "y", ctrl = true },
		{ key = "a", cmd = true }, { key = "c", cmd = true }, { key = "x", ctrl = true }, { key = "d", cmd = true },
		{ key = "delete" }, { key = "backspace" }, { key = "escape" }, { key = "r" }, { key = "o" },
		{ key = "arrowleft" }, { key = "arrowright", shift = true }, { key = "arrowup" }, { key = "arrowdown" },
		{ key = "+" }, { key = "-" }, { key = "0", cmd = true }, { key = "enter" },
		{ key = "1", shift = true }, { key = "2", shift = true }, { key = "+", cmd = true }, { key = "-", cmd = true }, { key = " " },
		{ key = "v" }, { key = "h" }, { key = "1" }, { key = "2" }, { key = "a" }, { key = "b" }, { key = "3" },
	}
	for _, k in keys do
		guard("on_key " .. k.key, function() on_key_handler(fake_event(k)) end)
	end
else
	fail("no on_key handler found on the canvas")
end

-- registered tools must all run without crashing
for _, tool in registry.tools do
	guard("tool " .. tostring(tool.name), function()
		local result = tool.run({})
		if type(result) == "table" and type(result.after) == "function" then result:after(function() end, function() end) end
	end)
end

local code_tool, returned_code
for _, tool in registry.tools do if tool.name == "open_code" then code_tool = tool end end
if not code_tool then fail("open_code tool missing") else
	guard("open_code returns selected source", function()
		local result = code_tool.run({ path = "/tmp/lfw-demo/nb.py", cell_id = "c2" })
		if type(result) == "table" and type(result.after) == "function" then
			result:after(function(value) returned_code = value end, function(err) fail("open_code failed: " .. tostring(err)) end)
		end
	end)
	if type(returned_code) ~= "table" or returned_code.source ~= "x = 1\nprint(x)" then
		fail("open_code did not return the requested cell source")
	end
	if #registry.opened_urls > 0 then fail("open_code tool navigated to an external URL") end
end

drain_after(100)

-- A run.list response for notebook A must not overwrite notebook B after a
-- delayed service response. This drives the real Library category callback,
-- notebook picker, start_notebook reset, and the original response callback.
do
	local active_state = registry.states["active-notebook-v1"]
	local path_a = type(active_state) == "table" and active_state:peek().path or ""
	local path_b = "/tmp/lfw-demo/nb-b.py"
	if path_a == "" or not choose_notebook_action then
		fail("run.list stale-response scenario could not capture notebook A or Open notebook")
	else
		local function button_named(current_tree, wanted)
			for _, button in collect_buttons(current_tree) do
				if button.label == wanted then return button end
			end
			return nil
		end
		tree = page.build({})
		local artifacts_button = button_named(tree, "Artifacts")
		if not artifacts_button then
			local library_button = button_named(tree, "Library (A)")
			if library_button then guard("open Library for run.list scenario", library_button.fn) end
			tree = page.build({})
			artifacts_button = button_named(tree, "Artifacts")
		end
		if not artifacts_button then
			fail("run.list stale-response scenario could not open the Library Artifacts category")
		else
			registry.test_controls.defer_action = "run.list"
			registry.test_controls.resume_deferred = nil
			guard("request notebook A runs", artifacts_button.fn)
			local resume_a = registry.test_controls.resume_deferred
			if type(resume_a) ~= "function" then
				fail("run.list stale-response scenario did not defer notebook A response")
			else
				local a_request
				for index = #registry.service_requests, 1, -1 do
					local request = registry.service_requests[index]
					if request.action == "run.list" then a_request = request; break end
				end
				if not a_request or a_request.path ~= path_a then
					fail("deferred run.list did not belong to notebook A")
				else
					runtime.open_files_path = path_b
					guard("open notebook B before notebook A run.list resolves", choose_notebook_action)
					drain_after(100)
					local switched_state = registry.states["active-notebook-v1"]
					if type(switched_state) ~= "table" or switched_state:peek().path ~= path_b then
						fail("run.list stale-response scenario did not finish opening notebook B")
					else
						tree = page.build({})
						artifacts_button = button_named(tree, "Artifacts")
						if not artifacts_button then
							local library_button = button_named(tree, "Library (A)")
							if library_button then guard("reopen Library for notebook B", library_button.fn) end
							tree = page.build({})
							artifacts_button = button_named(tree, "Artifacts")
						end
						if not artifacts_button then
							fail("run.list stale-response scenario could not reopen notebook B's Library")
						else
							guard("request notebook B runs", artifacts_button.fn)
							local b_request
							for index = #registry.service_requests, 1, -1 do
								local request = registry.service_requests[index]
								if request.action == "run.list" then b_request = request; break end
							end
							if not b_request or b_request.path ~= path_b then
								fail("second run.list did not belong to notebook B")
							else
								local run_b = "run-for-" .. path_b
								if not has_run_id(run_b) then fail("notebook B run list was not applied before resolving A") end
								guard("resolve stale notebook A run.list", resume_a)
								if has_run_id("run-for-" .. path_a) then
									fail("late notebook A run.list repopulated B's catalog")
								end
								if not has_run_id(run_b) then
									fail("late notebook A run.list erased notebook B's catalog")
								end
							end
						end
					end
				end
			end
		end
	end
local active_after_catalog_test = registry.states["active-notebook-v1"]
if type(active_after_catalog_test) == "table" and active_after_catalog_test:peek().path ~= path_a then
	runtime.open_files_path = path_a
	guard("restore notebook A after run.list stale-response scenario", choose_notebook_action)
	drain_after(100)
end
end

-- A delete begun in notebook A must keep using A's immutable project context
-- if the user opens notebook B before marimo answers the first delete.
do
	local current_key_handler, current_key_ref = on_key_handler, canvas_key_ref
	if not choose_notebook_action then fail("notebook-switch regression could not capture Open notebook callback") end
	if not current_key_handler then fail("notebook-switch regression could not capture canvas keyboard handler") end
	if not current_key_ref then fail("notebook-switch regression could not capture canvas keyboard ref") end
	if not choose_notebook_action or not current_key_handler or not current_key_ref then
	else
		local active_before = registry.states["active-notebook-v1"]
		local path_a = type(active_before) == "table" and active_before:peek().path or ""
		current_key_ref:peek().focus()
		local function send_key(event, label)
			local ok, handled = pcall(current_key_handler, fake_event(event))
			if not ok or handled ~= true then fail(label .. " was not handled: " .. tostring(handled)) end
		end
		send_key({ key = "a", cmd = true }, "Cmd+A before notebook-switch delete")
		local request_start = #registry.service_requests + 1
		registry.test_controls.defer_action = "notebook.delete"
		registry.test_controls.resume_deferred = nil
		registry.test_controls.reject_action = "notebook.delete"
		registry.test_controls.reject_action_skip = 0
		send_key({ key = "delete" }, "Delete before notebook switch")
		local resume_delete = registry.test_controls.resume_deferred
		if type(resume_delete) ~= "function" then
			fail("notebook-switch regression did not defer the first notebook.delete response")
		else
			runtime.open_files_path = "/tmp/lfw-demo/nb-b.py"
			guard("open notebook B during pending delete", choose_notebook_action)
			drain_after(8)
			local active = registry.states["active-notebook-v1"]
			if type(active) ~= "table" or type(active.peek) ~= "function" or active:peek().path ~= "/tmp/lfw-demo/nb-b.py" then
				fail("notebook-switch regression did not actually enter notebook B")
			end
			local after_open_b = #registry.service_requests
			guard("resume notebook A delete after switch", resume_delete)
			drain_after(8)
			local observed_delete_count = 0
			for index = request_start, #registry.service_requests do
				local request = registry.service_requests[index]
				if request.action == "notebook.delete" then
					observed_delete_count += 1
					if request.path ~= path_a then
						fail("a recursive delete from notebook A was sent to " .. tostring(request.path))
						break
					end
				end
			end
			if observed_delete_count ~= 2 then fail("notebook-switch regression did not stop after the injected second-delete failure") end
			for index = after_open_b + 1, #registry.service_requests do
				local request = registry.service_requests[index]
				if request.action == "layout.set" and request.path == "/tmp/lfw-demo/nb-b.py" then
					fail("late notebook A delete wrote notebook B's layout")
				end
			end
		end
	end
end

-- behavioural assertions: the canned "open notebook" flow must have driven the
-- service batch (groups/addons/…), and clicking the Blocks buttons must have
-- inserted + wired + run a pipeline through component.add/notebook.connect.
local run_log = table.concat(registry.run_log, "\n")
local function ran(fragment)
	return string.find(run_log, fragment, 1, true) ~= nil
end
if not ran('"operation":"batch"') then fail("service batch (Load Graphimo project) never ran — is_local_url gate broken?") end
if not ran('"action":"component.write"') then fail("Blocks 'Add block' never wrote a component file") end
if not ran('"action":"component.add"') then fail("pipeline insert never called component.add") end
if not ran('"action":"notebook.connect"') then fail("pipeline insert never wired edges with notebook.connect") end
if not ran('"action":"notebook.run"') then fail("pipeline insert never ran its steps") end

if #failures > 0 then
	print("INIT_HARNESS_FAILED (" .. #failures .. " failures)")
	error("INIT_HARNESS_FAILED", 0)
end
print("INIT_HARNESS_OK tools=" .. tostring(#registry.tools) .. " route=" .. (registry.opened_route and "opened" or "none"))
