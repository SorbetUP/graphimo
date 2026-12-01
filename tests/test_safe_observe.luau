local SafeObserve = require("../plugin/safe_observe")

local passed = 0
local function check(label, condition)
	if not condition then error("FAIL: " .. label, 0) end
	passed += 1
end

local function harness()
	local h = { logs = {}, failures = {}, values = {} }
	h.log = function(message, level) table.insert(h.logs, { message, level }) end
	h.failure = function(err) table.insert(h.failures, err) end
	h.success = function(value) table.insert(h.values, value) end
	return h
end

-- Run-progress inspections are quiet on success but still report failures.
do
	local h = harness()
	local promise = { after = function(self, success) success({ cells = {} }) end }
	SafeObserve.run("run progress", function() return promise end, h.success, h.failure, h.log, { quiet = true })
	check("quiet success delivered", #h.values == 1)
	check("quiet lifecycle suppressed", #h.logs == 0)
	check("quiet success no failure", #h.failures == 0)
end

-- A healthy request preserves the value and reports start/completion.
do
	local h = harness()
	local promise = { after = function(self, success) success({ answer = 42 }) end }
	check("healthy request registered", SafeObserve.run("read", function() return promise end, h.success, h.failure, h.log))
	check("healthy response delivered", #h.values == 1 and h.values[1].answer == 42)
	check("healthy lifecycle logged", #h.logs == 2 and h.logs[1][1] == "read started" and h.logs[2][1] == "read completed")
	check("healthy request no failure", #h.failures == 0)
end

-- Synchronous transport setup failures are delivered to the same error path.
do
	local h = harness()
	check("start exception returned", SafeObserve.run("read", function() error("offline") end, h.success, h.failure, h.log) == false)
	check("start exception reported", #h.failures == 1 and string.find(h.failures[1], "offline", 1, true) ~= nil)
end

-- Invalid request handles and broken callback registration are contained.
do
	local h = harness()
	check("missing promise returned", SafeObserve.run("read", function() return {} end, h.success, h.failure, h.log) == false)
	check("missing promise reported", #h.failures == 1 and string.find(h.failures[1], "no request promise", 1, true) ~= nil)
end
do
	local h = harness()
	local promise = { after = function() error("registration failed") end }
	check("registration exception returned", SafeObserve.run("read", function() return promise end, h.success, h.failure, h.log) == false)
	check("registration exception reported", #h.failures == 1 and string.find(h.failures[1], "registration failed", 1, true) ~= nil)
end

-- Async rejections, structured service errors, and broken callbacks do not escape.
do
	local h = harness()
	local promise = { after = function(self, _, failure) failure({ error = { message = "kernel unavailable" } }) end }
	check("rejected request registered", SafeObserve.run("read", function() return promise end, h.success, h.failure, h.log))
	check("rejection detail reported", #h.failures == 1 and h.failures[1] == "kernel unavailable")
end
do
	local h = harness()
	local promise = { after = function(self, success) success({ ok = false, error = { code = "blocked" } }) end }
	SafeObserve.run("read", function() return promise end, h.success, h.failure, h.log)
	check("structured failure reported", #h.failures == 1 and h.failures[1] == "blocked")
end
do
	local h = harness()
	local promise = { after = function(self, success) success("value") end }
	local registered = SafeObserve.run("read", function() return promise end, function() error("render callback failed") end, h.failure, h.log)
	check("success callback failure contained", registered and #h.failures == 1 and string.find(h.failures[1], "render callback failed", 1, true) ~= nil)
end

-- Even reporting failures are contained; no UI callback escapes the boundary.
do
	local h = harness()
	local promise = { after = function(self, _, failure) failure("transport failed") end }
	SafeObserve.run("read", function() return promise end, h.success, function() error("failure renderer failed") end, function() error("logger failed") end)
	check("reporting failure does not escape", true)
end

print("SAFE_OBSERVE_OK (" .. tostring(passed) .. " scenarios)")
