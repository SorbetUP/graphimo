-- Decisions about whether an async cell change invalidates the open editor.
local EditorPanelLifecycle = {}

function EditorPanelLifecycle.close_code_target_for_deleted_cell(panel_mode, code_cell_id, deleted_cell_id)
	return panel_mode == "code"
		and type(code_cell_id) == "string"
		and code_cell_id ~= ""
		and code_cell_id == deleted_cell_id
end

return EditorPanelLifecycle
