-- Shared guarded write contract for the code editor. The service compares
-- expected_source against the live marimo cell before it applies the update.
local CodeEditorSave = {}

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
	end, callbacks.on_success, function(err)
		local detail = tostring(err)
		if string.find(string.lower(detail), "source changed", 1, true) or string.find(detail, "unsafe_edit", 1, true) then
			if callbacks.on_conflict then callbacks.on_conflict(err) end
		elseif callbacks.on_failure then
			callbacks.on_failure(err)
		end
	end)
end

function CodeEditorSave.latest_source(snapshot, cell_id)
	for _, cell in (type(snapshot) == "table" and snapshot.cells or {}) do
		if cell.id == cell_id then return cell.source or "" end
	end
	return nil
end

return CodeEditorSave
