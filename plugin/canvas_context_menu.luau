-- Pure menu model for right-clicking the canvas. The renderer receives these
-- entries from the same model the Luau scenarios exercise.
local CanvasContextMenu = {}

function CanvasContextMenu.build(target, options, actions)
	options = options or {}
	actions = actions or {}
	local items = {}
	if target == "block" then
		if options.single then
			table.insert(items, { label = "Open code", icon = "file-code", on_select = actions.open_code })
			if options.session_active and not options.in_metablock then
				table.insert(items, { label = "Run", icon = "action-play", on_select = actions.run })
			end
		end
		table.insert(items, { label = "Copy", icon = "copy", on_select = actions.copy })
		table.insert(items, { label = "Duplicate", on_select = actions.duplicate })
		table.insert(items, { label = "Delete", icon = "trash-bin-minimalistic", on_select = actions.delete })
		if options.multi then
			table.insert(items, { separator = true })
			table.insert(items, { label = "Create Group Block…", on_select = actions.create_group })
		end
		return items
	end

	local can_edit_notebook = options.session_active and not options.in_metablock
	table.insert(items, {
		label = "Add block", icon = "plus",
		disabled = if can_edit_notebook then nil else "open a notebook in the project scope",
		on_select = actions.add,
	})
	table.insert(items, {
		label = "Paste",
		disabled = if can_edit_notebook then nil else "open a notebook in the project scope",
		on_select = actions.paste,
	})
	table.insert(items, { separator = true })
	table.insert(items, { label = "Fit to canvas", on_select = actions.fit })
	table.insert(items, { label = "Reset zoom", icon = "refresh", on_select = actions.reset_zoom })
	table.insert(items, { label = "Canvas settings…", icon = "settings", on_select = actions.settings })
	return items
end

return CanvasContextMenu
