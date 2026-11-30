local SafeAction = require("../plugin/safe_action")

local reported = {}
local add = SafeAction.wrap("Open code", function(id, mode)
	return id .. ":" .. mode
end, function(label, err)
	table.insert(reported, label .. ":" .. tostring(err))
end)
assert(add("cell-1", "@node") == "cell-1:@node", "successful result/args must pass through")

local failing = SafeAction.wrap("Open code", function()
	error("simulated render callback failure")
end, function(label, err)
	table.insert(reported, label .. ":" .. tostring(err))
end)
assert(failing() == nil, "a synchronous UI failure must be contained")
assert(#reported == 1 and string.find(reported[1], "simulated render callback failure", 1, true), "failure must be reported")

local reporter_fails = SafeAction.wrap("Code drawer", function()
	error("render failure")
end, function()
	error("reporting failure")
end)
assert(reporter_fails() == nil, "a failing error reporter must not escape")

print("SAFE_ACTION_OK")
