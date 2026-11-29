local CanvasContextMenu = require("../plugin/canvas_context_menu")

local calls = {}
local actions = setmetatable({}, { __index = function(_, key)
	return function() table.insert(calls, key) end
end })

local function labels(items)
	local result = {}
	for _, item in items do
		if item.label then table.insert(result, item.label) end
	end
	return table.concat(result, "|")
end

local grid = CanvasContextMenu.build("grid", { session_active = true }, actions)
assert(labels(grid) == "Add block|Paste|Fit to canvas|Reset zoom|Canvas settings…", labels(grid))
grid[1].on_select()
grid[2].on_select()
assert(calls[1] == "add" and calls[2] == "paste", "grid items must call the supplied actions")

local block = CanvasContextMenu.build("block", { single = true, session_active = true }, actions)
assert(labels(block) == "Open code|Run|Copy|Duplicate|Delete", labels(block))
local in_scope = CanvasContextMenu.build("block", { single = true, session_active = true, in_metablock = true }, actions)
assert(labels(in_scope) == "Open code|Copy|Duplicate|Delete", labels(in_scope))

local group = CanvasContextMenu.build("block", { multi = true, session_active = true }, actions)
assert(labels(group) == "Copy|Duplicate|Delete|Create Group Block…", labels(group))

local disconnected = CanvasContextMenu.build("grid", { session_active = false }, actions)
assert(disconnected[1].disabled ~= nil and disconnected[2].disabled ~= nil, "editing actions must be disabled without a notebook")

print("CANVAS_CONTEXT_MENU_OK")
