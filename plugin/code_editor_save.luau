-- Shared guarded write contract for the code editor. The service compares
-- expected_source against the live marimo cell before it applies the update.
local CodeEditorSave = {}

local function rejection_detail(value)
	if type(value) == "table" and type(value.error) == "table" then
		return value.error.message or value.error.code or "marimo rejected the edit"
	end
	return value
end

local function reject(value, callbacks)
	local detail = rejection_detail(value)
	local code = type(value) == "table" and type(value.error) == "table" and value.error.code
	local message = string.lower(tostring(detail))
	local source_changed = string.find(message, "source changed", 1, true) ~= nil
	local unsafe_edit = code == "unsafe_edit" or string.find(message, "unsafe_edit", 1, true) ~= nil
	if source_changed or code == "stale_source" or unsafe_edit then
		if callbacks.on_conflict then callbacks.on_conflict(detail)
		elseif callbacks.on_failure then callbacks.on_failure(detail) end
	elseif callbacks.on_failure then
		callbacks.on_failure(detail)
	end
end

function CodeEditorSave.request(Service, zeron, path, cell_id, expected_source, source)
	return Service.execute(zeron, path, "notebook.edit_guarded", {
		cell_id = cell_id,
		expected_source = expected_source,
		source = source,
	})
end

function CodeEditorSave.persist(Service, zeron, path, cell_id, expected_source, source, observe, callbacks)
	callbacks = callbacks or {}
	return observe("Save code for " .. cell_id, function()
		return CodeEditorSave.request(Service, zeron, path, cell_id, expected_source, source)
	end, function(value)
		if type(value) ~= "table" or value.ok ~= true or value.cell_id ~= cell_id or value.source ~= source then
			reject(if type(value) == "table" and value.ok == false then value else "marimo returned an invalid edit result", callbacks)
			return
		end
		if callbacks.on_success then callbacks.on_success(value) end
	end, function(err)
		reject(err, callbacks)
	end)
end

function CodeEditorSave.latest_source(snapshot, cell_id)
	for _, cell in (type(snapshot) == "table" and snapshot.cells or {}) do
		if cell.id == cell_id then return cell.source or "" end
	end
	return nil
end

return CodeEditorSave
