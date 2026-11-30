-- Tracks duplicated cells that marimo has acknowledged but has not exposed in
-- notebook.inspect yet. The projection is temporary and is replaced by the
-- authoritative cell as soon as the live inspection confirms its ID.
local PendingPasteCells = {}

function PendingPasteCells.new()
	local cells_by_id = {}
	local ordered_ids = {}
	local retries = 0
	local retry_scheduled = false

	local function clear()
		cells_by_id = {}
		ordered_ids = {}
		retries = 0
		retry_scheduled = false
	end

	local function add(cell_id, cell)
		if type(cell_id) ~= "string" or cell_id == "" or type(cell) ~= "table" then return end
		if cells_by_id[cell_id] == nil then table.insert(ordered_ids, cell_id) end
		cells_by_id[cell_id] = cell
	end

	local function remove(cell_id)
		if cells_by_id[cell_id] == nil then return end
		cells_by_id[cell_id] = nil
		local remaining_ids = {}
		for _, pending_id in ordered_ids do
			if pending_id ~= cell_id and cells_by_id[pending_id] ~= nil then table.insert(remaining_ids, pending_id) end
		end
		ordered_ids = remaining_ids
		if #ordered_ids == 0 then retries = 0 end
	end

	local function merge(inspected_cells)
		if type(inspected_cells) ~= "table" then inspected_cells = {} end
		local inspected_ids = {}
		for _, cell in inspected_cells do
			if type(cell) == "table" and type(cell.id) == "string" then inspected_ids[cell.id] = true end
		end
		local remaining_ids = {}
		local has_unconfirmed = false
		for _, cell_id in ordered_ids do
			local pending_cell = cells_by_id[cell_id]
			if inspected_ids[cell_id] then
				cells_by_id[cell_id] = nil
			elseif pending_cell then
				table.insert(inspected_cells, pending_cell)
				table.insert(remaining_ids, cell_id)
				has_unconfirmed = true
			end
		end
		ordered_ids = remaining_ids
		if not has_unconfirmed then retries = 0 end
		return has_unconfirmed
	end

	local function should_retry()
		if #ordered_ids == 0 or retry_scheduled or retries >= 4 then return false end
		retries += 1
		retry_scheduled = true
		return true
	end

	return {
		add = add,
		clear = clear,
		merge = merge,
		remove = remove,
		has_pending = function() return #ordered_ids > 0 end,
		retry_finished = function() retry_scheduled = false end,
		should_retry = should_retry,
		reset_retries = function() retries = 0 end,
		exhausted = function() return #ordered_ids > 0 and retries >= 4 end,
	}
end

return PendingPasteCells
