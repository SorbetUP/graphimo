local Save = require("../plugin/component_function_save")

local checks = 0
local function check(label, condition)
	checks += 1
	if not condition then error("FAIL: " .. label, 0) end
end

local function resolved(value)
	local future = { value = value }
	function future:after(success, _failure)
		local next_value = success(self.value)
		if type(next_value) == "table" and type(next_value.after) == "function" then
			return next_value
		end
		return resolved(next_value)
	end
	return future
end

local function run_result(responses)
	local calls = {}
	local result = Save.run(function(action, args)
		table.insert(calls, { action = action, args = args })
		local response = responses[action]
		if type(response) == "function" then response = response(args) end
		return resolved(response)
	end, { path = "components/demo.py", callable = "demo", source = "@node\ndef demo():\n    return 1\n" })
	return result.value, calls
end

do
	local saved = { valid = true, callable = "demo", function_sha256 = "f1" }
	local result, calls = run_result({ ["component.function.save"] = saved })
	check("modern save is returned unchanged", result == saved)
	check("modern server receives exactly one action", #calls == 1 and calls[1].action == "component.function.save")
end

do
	local legacy_saved = { valid = true, callable = "demo", function_sha256 = "f2", source_sha256 = "s2" }
	local sync = { ok = true, changed_cells = { "library-demo" } }
	local result, calls = run_result({
		["component.function.save"] = { ok = false, error = { message = "unknown Graphimo action: component.function.save" } },
		["component.function.write"] = legacy_saved,
		["component.refresh_instances"] = sync,
	})
	check("legacy save persists source", result.valid == true and result.function_sha256 == "f2")
	check("legacy save then refreshes live library", result.kernel_sync == sync)
	check("legacy path is observable", result.compatibility_fallback == true)
	check("legacy path uses only known actions", #calls == 3 and calls[2].action == "component.function.write" and calls[3].action == "component.refresh_instances")
end

do
	local result, calls = run_result({
		["component.function.save"] = { ok = false, error = { message = "unknown Graphimo action: component.function.save" } },
		["component.function.write"] = { valid = false, diagnostics = { { message = "invalid @node" } } },
	})
	check("legacy validation failure is preserved", result.valid == false and result.diagnostics[1].message == "invalid @node")
	check("invalid source is not followed by refresh", #calls == 2)
end

do
	local saved = { valid = true, function_sha256 = "f3" }
	local result, calls = run_result({
		["component.function.save"] = { ok = false, error = { message = "unknown Graphimo action: component.function.save" } },
		["component.function.write"] = saved,
		["component.refresh_instances"] = { ok = false, error = { message = "kernel disconnected" } },
	})
	check("refresh failure keeps persisted source result", result.valid == true and result.function_sha256 == "f3")
	check("refresh failure is reported as unsynchronized", result.kernel_sync.ok == false and string.find(result.kernel_sync.error, "kernel disconnected", 1, true) ~= nil)
	check("refresh failure remains marked as fallback", result.compatibility_fallback == true and #calls == 3)
end

print("COMPONENT_FUNCTION_SAVE_OK (" .. tostring(checks) .. " scenarios)")
