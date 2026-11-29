local ScopeLayout = require("../plugin/scope_layout")

local failures = {}
local function check(name, condition)
	if not condition then table.insert(failures, name) end
end

local original = { reused_cell = { x = 800, y = 450 } }
local same_scope = ScopeLayout.positions_for_scope("method:train", "method:train", original)
check("refresh in same scope preserves node position", same_scope.reused_cell == original.reused_cell)

local switched_scope = ScopeLayout.positions_for_scope("method:train", "method:evaluate", original)
check("different method scope clears reused IDs", next(switched_scope) == nil)
local other_group = ScopeLayout.positions_for_scope("group:a", "group:b", original)
check("different group scope clears reused IDs", next(other_group) == nil)

if #failures > 0 then
	for _, failure in failures do print("SCOPE-LAYOUT-FAIL: " .. failure) end
	error("SCOPE_LAYOUT_FAILED", 0)
end
print("SCOPE_LAYOUT_OK")
