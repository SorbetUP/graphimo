local RunRefresh = require("../plugin/run_refresh")
local checks = 0
local function check(name, value)
	if not value then error("FAIL: " .. name, 0) end
	checks += 1
end

local snapshot = {
	cells = {
		{ id = "source", status = "idle", stale = false, errors = {} },
		{ id = "target", status = "running", stale = true, errors = {} },
		{ id = "child", status = "queued", stale = true, errors = {} },
		{ id = "other", status = "idle", stale = false, errors = {} },
	},
	edges = {
		{ source_cell_id = "source", target_cell_id = "target" },
		{ source_cell_id = "target", target_cell_id = "child" },
	},
}
local affected = RunRefresh.affected_cell_ids(snapshot, "target")
check("selected target is included", affected.target == true)
check("reactive descendant is included", affected.child == true)
check("unrelated cell is excluded", affected.other == nil)
check("queued run is not settled", RunRefresh.is_settled(snapshot, "target") == false)

snapshot.cells[2].status, snapshot.cells[2].stale = "idle", false
check("downstream still running prevents completion", RunRefresh.is_settled(snapshot, "target") == false)
snapshot.cells[3].status, snapshot.cells[3].stale = "idle", false
check("target and descendants settled", RunRefresh.is_settled(snapshot, "target") == true)

snapshot.cells[3].errors = { { message = "expected failure" } }
local settled, failed_id = RunRefresh.is_settled(snapshot, "target")
check("execution error is terminal", settled == true and failed_id == "child")
check("execution error has a readable detail", RunRefresh.error_message(snapshot, "child") == "expected failure")
check("missing target does not settle", RunRefresh.is_settled(snapshot, "missing") == false)

do
	local table_state = { cells = { { id = "a", graphimo_dependency_state = { code = "blocked", message = "upstream disabled" } } } }
	local string_state = { cells = { { id = "b", graphimo_dependency_state = "dependency unavailable" } } }
	check("dependency object detail", RunRefresh.error_message(table_state, "a") == "upstream disabled")
	check("dependency string detail", RunRefresh.error_message(string_state, "b") == "dependency unavailable")
end

-- The async watcher retries queued snapshots, then stops at the first settled
-- subgraph and returns the final snapshot to the canvas refresh callback.
do
	local queue, requests, completion = {}, 0, nil
	local ui = { after = function(_, callback) table.insert(queue, callback) end }
	local snapshots = {
		{ cells = { { id = "a", status = "running", stale = true } }, edges = {} },
		{ cells = { { id = "a", status = "idle", stale = false } }, edges = {} },
	}
	RunRefresh.watch(ui, function(success)
		requests += 1
		success(snapshots[requests])
		return true
	end, "a", { max_attempts = 3, interval = 0 }, function(result, done, failed, err, attempts)
		completion = { result = result, done = done, failed = failed, err = err, attempts = attempts }
	end)
	while #queue > 0 do table.remove(queue, 1)() end
	check("watch polls until completion", requests == 2)
	check("watch returns settled snapshot", completion ~= nil and completion.done == true)
	check("watch returns attempt count", completion.attempts == 2)
end

print("RUN_REFRESH_OK (" .. tostring(checks) .. " scenarios)")
