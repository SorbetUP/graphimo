-- Completion checks for a marimo run. `notebook.run` acknowledges enqueueing;
-- this module decides when a later inspect snapshot contains settled outputs.
local RunRefresh = {}

local function cell_map(snapshot)
	local by_id = {}
	for _, cell in snapshot and snapshot.cells or {} do
		if type(cell) == "table" and type(cell.id) == "string" then by_id[cell.id] = cell end
	end
	return by_id
end

function RunRefresh.affected_cell_ids(snapshot, target_id)
	local by_id = cell_map(snapshot)
	if type(target_id) ~= "string" or by_id[target_id] == nil then return {} end
	local children = {}
	for _, edge in snapshot.edges or {} do
		if type(edge) == "table" and type(edge.source_cell_id) == "string"
			and type(edge.target_cell_id) == "string" then
			local list = children[edge.source_cell_id] or {}
			children[edge.source_cell_id] = list
			table.insert(list, edge.target_cell_id)
		end
	end
	local affected, queue = { [target_id] = true }, { target_id }
	local index = 1
	while index <= #queue do
		local current = queue[index]
		index += 1
		for _, child in children[current] or {} do
			if not affected[child] then
				affected[child] = true
				table.insert(queue, child)
			end
		end
	end
	return affected
end

-- Returns (settled, error_cell_id). Errors are terminal for this run, while
-- stale, queued, running, or unknown states require another inspect.
function RunRefresh.is_settled(snapshot, target_id)
	local by_id = cell_map(snapshot)
	local affected = RunRefresh.affected_cell_ids(snapshot, target_id)
	if not affected[target_id] then return false, nil end
	for id in affected do
		local cell = by_id[id]
		if not cell then return false, nil end
		if type(cell.errors) == "table" and #cell.errors > 0 then return true, id end
		if cell.graphimo_dependency_state ~= nil then return true, id end
		local status = string.lower(tostring(cell.status or "unknown"))
		if status ~= "idle" and status ~= "disabled" and status ~= "completed" then return false, nil end
		if cell.stale == true then return false, nil end
	end
	return true, nil
end

-- Poll an injected asynchronous inspector until the reactive subgraph settles.
-- The adapter owns transport and logging; this helper owns only timing/state.
function RunRefresh.watch(ui, inspect, target_id, options, on_complete)
	options = options or {}
	local attempt = 0
	local max_attempts = options.max_attempts or 120
	local interval = options.interval or 250
	local function poll()
		attempt += 1
		local registered = inspect(function(snapshot)
			local settled, failed_id = RunRefresh.is_settled(snapshot, target_id)
			if settled or attempt >= max_attempts then
				on_complete(snapshot, settled, failed_id, nil, attempt)
			else
				ui.after(interval, poll)
			end
		end, function(err)
			on_complete(nil, false, nil, err, attempt)
		end)
		if registered == false then
			-- A rejected observer may report synchronously; do not schedule a
			-- second callback or turn a transport failure into a silent timeout.
			return
		end
	end
	poll()
end

function RunRefresh.error_message(snapshot, cell_id)
	for _, cell in snapshot and snapshot.cells or {} do
		if type(cell) == "table" and cell.id == cell_id then
			if type(cell.errors) == "table" and type(cell.errors[1]) == "table" then
				return tostring(cell.errors[1].message or cell.errors[1].kind or "cell execution failed")
			end
			local dependency = cell.graphimo_dependency_state
			if type(dependency) == "string" and dependency ~= "" then return dependency end
			if type(dependency) == "table" then
				return tostring(dependency.message or dependency.code or "dependency unavailable")
			end
		end
	end
	return nil
end

return RunRefresh
