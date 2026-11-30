-- Reactive, bounded undo/redo stack operations shared by the canvas host.
local HistoryStack = {}

local function mutable_action(action)
	if type(action) ~= "table" then return action end
	local copy = table.clone(action)
	if type(copy.current_ids) == "table" then
		copy.current_ids = table.clone(copy.current_ids)
	end
	for _, key in { "before_records", "after_records" } do
		local records = copy[key]
		if type(records) == "table" then
			local cloned = {}
			for index, record in records do
				cloned[index] = if type(record) == "table" then table.clone(record) else record
			end
			copy[key] = cloned
		end
	end
	return copy
end

function HistoryStack.push(state, action, limit)
	local values = table.clone(state:peek())
	table.insert(values, action)
	if limit and #values > limit then table.remove(values, 1) end
	state:set(values)
end

function HistoryStack.pop(state)
	local values = table.clone(state:peek())
	local action = mutable_action(table.remove(values))
	state:set(values)
	return action
end

return HistoryStack
