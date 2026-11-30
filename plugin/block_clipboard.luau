-- Clipboard envelope for copying Graphimo blocks between plugin instances.
-- The notebook remains the source of truth; the clipboard carries only source
-- and canvas coordinates, never runtime values or execution state.
local Clipboard = {}

local MAX_CELLS = 128
local MAX_SOURCE_BYTES = 4 * 1024 * 1024

local function valid_records(records)
	if type(records) ~= "table" or #records < 1 or #records > MAX_CELLS then return nil end
	local total = 0
	local result = {}
	for _, record in records do
		if type(record) ~= "table" or type(record.source) ~= "string" then return nil end
		total += #record.source
		if total > MAX_SOURCE_BYTES then return nil end
		local x = tonumber(record.x) or 80
		local y = tonumber(record.y) or 80
		if x ~= x or y ~= y or math.abs(x) == math.huge or math.abs(y) == math.huge then return nil end
		table.insert(result, { source = record.source, x = x, y = y })
	end
	return result
end

function Clipboard.write(ui, records)
	local valid = valid_records(records)
	if not valid then return false end
	local ok, text = pcall(ui.json.encode, { app = "graphimo", version = 1, cells = valid })
	if not ok or type(text) ~= "string" then return false end
	return pcall(ui.clipboard.write, text)
end

function Clipboard.read(ui, fallback)
	local ok, text = pcall(ui.clipboard.read)
	if ok and type(text) == "string" then
		local decoded_ok, payload = pcall(ui.json.decode, text)
		if decoded_ok and type(payload) == "table" and payload.app == "graphimo" and payload.version == 1 then
			local records = valid_records(payload.cells)
			if records then return records, "system" end
		end
	end
	local records = valid_records(fallback)
	if records then return records, "memory" end
	return nil, "empty"
end

return Clipboard
