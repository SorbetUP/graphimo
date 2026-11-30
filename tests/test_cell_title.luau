local CellTitle = require("../plugin/cell_title")
local Canvas = require("../plugin/canvas")
local EditorPanelLifecycle = require("../plugin/editor_panel_lifecycle")

local function check(name, condition)
	if not condition then error("FAIL: " .. name, 2) end
end

-- Reproduce the renderer lookup after deleting the cell while the Code drawer
-- still holds its previous cell id: Canvas.node returns nil, but the title
-- renderer must remain safe until the drawer is closed/refreshed.
local deleted = Canvas.node({}, "deleted-cell")
check("deleted cell lookup returns a safe label", CellTitle.format(deleted, nil, 30) == "Deleted block")

check("node instance keeps its human title", CellTitle.format({ graphimo_instance = { node_name = "normalize" } }, "node_instance") == "normalize")
check("named cells keep their title", CellTitle.format({ name = "training_data" }, "python") == "training_data")
check("empty cells have a safe title", CellTitle.format({ source = "" }, "python") == "Empty cell")

check("deleting the code target closes its drawer", EditorPanelLifecycle.close_code_target_for_deleted_cell("code", "c2", "c2"))
check("deleting another cell keeps the code drawer", not EditorPanelLifecycle.close_code_target_for_deleted_cell("code", "c2", "c3"))
check("deleting a cell does not close the logs drawer", not EditorPanelLifecycle.close_code_target_for_deleted_cell("logs", "c2", "c2"))

print("CELL_TITLE_OK")
