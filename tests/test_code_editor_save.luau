local Save = require("../plugin/code_editor_save")

local failures = {}
local function check(name, condition)
	if not condition then table.insert(failures, name) end
end

local captured, history_count, refresh_count, failure_count = nil, 0, 0, 0
local service = {
	execute = function(_zeron, path, action, args)
		captured = { path = path, action = action, args = args }
		return { ok = true, changed = true, cell_id = args.cell_id, source = args.source }
	end,
}
local function success_observe(label, start, on_success, _on_failure)
	check("label names the target cell", label == "Save code for c1")
	local result = start()
	if on_success then on_success(result) end
end
Save.persist(service, {}, "/project/nb.py", "c1", "x = 1", "x = 2", success_observe, {
	on_success = function() history_count += 1; refresh_count += 1 end,
	on_conflict = function() failure_count += 1 end,
	on_failure = function() failure_count += 1 end,
})
check("dispatches guarded notebook edit", captured and captured.action == "notebook.edit_guarded")
check("uses project notebook path", captured and captured.path == "/project/nb.py")
check("sends cell id", captured and captured.args.cell_id == "c1")
check("sends original expected source", captured and captured.args.expected_source == "x = 1")
check("sends replacement source", captured and captured.args.source == "x = 2")
check("successful save records history and refreshes", history_count == 1 and refresh_count == 1)
check("successful save reports no failure", failure_count == 0)

local structured_failure_seen = false
local function rejected_observe(_label, start, on_success, on_failure)
	local value = start()
	if type(value) == "table" and value.ok == false then
		local message = value.error and value.error.message or "rejected"
		if on_failure then on_failure(message) end
	elseif on_success then
		on_success(value)
	end
end
service.execute = function()
	return { ok = false, error = { code = "marimo_action_failed", message = "Multiply-defined names: x" } }
end
Save.persist(service, {}, "/project/nb.py", "c1", "x = 1", "x = 2", rejected_observe, {
	on_success = function() error("rejected edit must not be reported as successful") end,
	on_failure = function(message) structured_failure_seen = string.find(message, "defined", 1, true) ~= nil end,
})
check("structured marimo validation error reaches failure callback", structured_failure_seen)

local structured_conflict_seen, structured_conflict_failure = false, false
service.execute = function()
	return { ok = false, error = { code = "stale_source", message = "source changed since open" } }
end
Save.persist(service, {}, "/project/nb.py", "c1", "x = 1", "x = 2", rejected_observe, {
	on_conflict = function() structured_conflict_seen = true end,
	on_failure = function() structured_conflict_failure = true end,
})
check("structured stale source is reported as conflict", structured_conflict_seen and not structured_conflict_failure)

local unsafe_edit_conflict_seen, unsafe_edit_failure_seen = false, false
local function unsafe_edit_observe(_label, _start, _on_success, on_failure)
	-- SafeObserve passes its normalized error detail to this callback. Older
	-- marimo adapters include the unsafe_edit code in that detail string.
	if on_failure then on_failure("unsafe_edit: selected target port is stale") end
end
Save.persist(service, {}, "/project/nb.py", "c1", "x = 1", "x = 2", unsafe_edit_observe, {
	on_conflict = function() unsafe_edit_conflict_seen = true end,
	on_failure = function() unsafe_edit_failure_seen = true end,
})
check("unsafe_edit rejection is reported as conflict", unsafe_edit_conflict_seen and not unsafe_edit_failure_seen)

local structured_unsafe_edit_conflict = false
local function structured_unsafe_edit_observe(_label, _start, _on_success, on_failure)
	if on_failure then on_failure({ error = { code = "unsafe_edit", message = "target is stale" } }) end
end
Save.persist(service, {}, "/project/nb.py", "c1", "x = 1", "x = 2", structured_unsafe_edit_observe, {
	on_conflict = function() structured_unsafe_edit_conflict = true end,
	on_failure = function() error("structured unsafe_edit must be reported as a conflict") end,
})
check("structured unsafe_edit code is reported as conflict", structured_unsafe_edit_conflict)

local conflict_seen, failure_seen = false, false
local function conflict_observe(_label, _start, _on_success, on_failure)
	if on_failure then on_failure("source changed since this editor was opened") end
end
Save.persist(service, {}, "/project/nb.py", "c1", "x = 1", "x = 2", conflict_observe, {
	on_conflict = function() conflict_seen = true end,
	on_failure = function() failure_seen = true end,
})
check("concurrent source change is reported as conflict", conflict_seen and not failure_seen)

local latest = Save.latest_source({ cells = { { id = "c1", source = "x = 3" } } }, "c1")
check("reload reads latest snapshot source", latest == "x = 3")
check("reload handles deleted cell", Save.latest_source({ cells = {} }, "c1") == nil)

if #failures > 0 then
	for _, failure in failures do print("CODE-SAVE-FAIL: " .. failure) end
	error("CODE_EDITOR_SAVE_FAILED", 0)
end
print("CODE_EDITOR_SAVE_OK")
