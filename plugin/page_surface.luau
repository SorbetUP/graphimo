-- Small renderer helpers kept outside the Graphimo page function. Besides
-- making the surfaces consistent, this keeps Page below Luau's 200-register
-- limit in Zeron's compiler.
local Glass = require("@ds/glass")
local Button = require("@ds/button")
local Text = require("@ds/text")

local Surface = {}

function Surface.pill(ui, children)
	local style = Glass.style({ p = "$space.1", rounded = "$radius.lg", bg = "$zeron.secondary.bg", pointer_events = "auto" }, "island")
	for _, child in children do table.insert(style, child) end
	return ui.div(style)
end

function Surface.drawer(ui, props, children)
	local style = Glass.style(props, "island")
	for _, child in children do table.insert(style, child) end
	return ui.div(style)
end

function Surface.settings_row(ui, ui_settings, update_setting, label, key, options)
	return ui.column { w_full = true, gap = "$space.1",
		Text { label, style = "label", tone = "secondary" },
		ui.row { w_full = true, gap = "$space.1", wrap = true,
			ui.each(options, function(opt)
				return Button {
					opt[2],
					tone = function() return if (ui_settings:get() or {})[key] == opt[1] then "primary" else "ghost" end,
					size = "sm",
					on_click = function() update_setting(key, opt[1]) end,
				}
			end),
		},
	}
end

function Surface.settings_toggle(ui_settings, update_setting, label, key, sync)
	return Button {
		function() return label .. ": " .. (if (ui_settings:get() or {})[key] == true then "on" else "off") end,
		tone = "secondary", size = "sm", w_full = true,
		on_click = function()
			local next_value = (ui_settings:get() or {})[key] ~= true
			update_setting(key, next_value)
			if sync then sync(next_value) end
		end,
	}
end

function Surface.more_menu(state, actions)
	local items = {}
	local notebook = state.active_notebook:peek()
	local path = notebook.path or state.snapshot:peek().notebook.path or ""
	table.insert(items, { label = if path ~= "" then state.basename(path) else "No notebook open", disabled = true })
	table.insert(items, { separator = true })
	table.insert(items, { label = "Open notebook", icon = "folder", on_select = actions.choose_notebook })
	table.insert(items, { label = "New notebook", icon = "document-add", on_select = actions.create_notebook })
	table.insert(items, { separator = true })
	table.insert(items, { label = "Open selected code", icon = "file-code", shortcut = "enter", disabled = if state.selected:peek() == "" and state.active_metablock:peek() == "" then "nothing selected" else nil, on_select = actions.open_code })
	table.insert(items, { label = "Logs", icon = "terminal", on_select = actions.open_logs })
	table.insert(items, { label = "Settings", icon = "settings", on_select = actions.open_settings })
	table.insert(items, { separator = true })
	table.insert(items, { label = "Fit content", shortcut = "shift+1", on_select = actions.fit })
	table.insert(items, { label = "Zoom 100%", shortcut = "shift+2", on_select = actions.zoom_reset })
	table.insert(items, { label = if state.grid:peek() then "Hide grid" else "Show grid", icon = "grip-horizontal", on_select = actions.toggle_grid })
	if state.url:peek() ~= "" then
		table.insert(items, { separator = true })
		table.insert(items, { label = "Open marimo editor", icon = "arrow-up-right", on_select = actions.open_marimo })
	end
	return items
end

return Surface
