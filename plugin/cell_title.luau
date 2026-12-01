-- Safe human-readable titles for canvas cells and editor targets.
local CellTitle = {}

local function truncate(text, max_chars)
	text = tostring(text)
	if #text <= max_chars then return text end
	return string.sub(text, 1, max_chars - 1) .. "…"
end

function CellTitle.format(value, role, max_chars)
	max_chars = max_chars or 30
	if type(value) ~= "table" then return "Deleted block" end
	if role == "node_instance" and type(value.graphimo_instance) == "table" then
		return tostring(value.graphimo_instance.node_name or value.name or "Unnamed block")
	end
	if role == "library" then return "Library" end
	if role == "control" then return "Control" end
	if role == "group" then return "Group" end
	if type(value.name) == "string" and value.name ~= "" then return value.name end
	local source = type(value.source) == "string" and value.source or ""
	local var = string.match(source, "^%s*([%a_][%w_]*)%s*=")
	if var then return var end
	local first = string.match(source, "^[^\n]*") or ""
	return if first ~= "" then truncate(first, max_chars) else "Empty cell"
end

return CellTitle
