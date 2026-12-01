-- Contain failures across the complete async request lifecycle. Zeron callbacks
-- run on the UI event loop, so neither transport nor renderer callbacks may
-- throw through the plugin page.
local SafeObserve = {}

local function error_detail(err)
	if type(err) == "table" and type(err.error) == "table" then
		return err.error.message or err.error.code or "Marimo operation failed"
	end
	return err
end

function SafeObserve.run(label: string, start: () -> any, on_success, on_failure, log, options)
	options = options or {}
	local function safe_log(message, level)
		local ok, err = pcall(log, message, level)
		if not ok then pcall(print, "[Graphimo] log handler failed: " .. tostring(err)) end
	end

	local function report_failure(err)
		local detail = error_detail(err)
		safe_log(label .. " failed: " .. tostring(detail), "error")
		if on_failure then
			local ok, handler_err = pcall(on_failure, detail)
			if not ok then safe_log(label .. " failure handler failed: " .. tostring(handler_err), "error") end
		end
	end

	local ok, promise = pcall(start)
	if not ok then
		report_failure(promise)
		return false
	end

	local valid, after = pcall(function() return promise and promise.after end)
	if not valid or type(after) ~= "function" then
		report_failure("Zeron returned no request promise; check Graphimo's curl/python3 permissions")
		return false
	end

	if options.quiet ~= true then safe_log(label .. " started", "info") end
	local function complete(value)
		if type(value) == "table" and value.ok == false then
			report_failure(value)
			return
		end
		if options.quiet ~= true then safe_log(label .. " completed", "info") end
		if on_success then
			local success, err = pcall(on_success, value)
			if not success then report_failure(err) end
		end
	end

	local registered, registration_error = pcall(function()
		after(promise, complete, report_failure)
	end)
	if not registered then
		report_failure(registration_error)
		return false
	end
	return true
end

return SafeObserve
