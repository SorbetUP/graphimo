-- Compact, run-scoped history for the Logs drawer. System activity remains in
-- the All view; this view contains only the user's execution lifecycle.
local RunLog = {}
local MAX_ENTRIES = 160

local function timestamp()
	local ok, value = pcall(os.date, "%H:%M:%S")
	return if ok and type(value) == "string" then value else tostring(os.time())
end

function RunLog.begin(entries, label)
	local next_entries = table.clone(entries or {})
	table.insert(next_entries, "\n── " .. tostring(label or "Run") .. " · " .. timestamp() .. " ──")
	while #next_entries > MAX_ENTRIES do table.remove(next_entries, 1) end
	return next_entries
end

function RunLog.append(entries, message, level)
	local next_entries = table.clone(entries or {})
	table.insert(next_entries, timestamp() .. " [" .. string.upper(level or "info") .. "] " .. tostring(message))
	while #next_entries > MAX_ENTRIES do table.remove(next_entries, 1) end
	return next_entries
end

return RunLog
