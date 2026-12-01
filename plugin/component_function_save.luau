-- Compatibility adapter for the composed block-source save action.
-- Older persistent Graphimo service processes may not yet expose
-- component.function.save. In that case, keep the same semantic sequence by
-- using the older file-save action followed by the normal library refresh.
local Save = {}

local function is_unregistered_save(result)
	if type(result) ~= "table" or type(result.error) ~= "table" then return false end
	return result.error.message == "unknown Graphimo action: component.function.save"
end

local function failure_message(value)
	if type(value) == "table" and type(value.error) == "table" then
		return tostring(value.error.message or "component source save failed")
	end
	return tostring(value or "component source save failed")
end

function Save.run(execute, args)
	return execute("component.function.save", args):after(function(result)
		if not is_unregistered_save(result) then return result end
		return execute("component.function.write", args):after(function(saved)
			if type(saved) ~= "table" or saved.valid ~= true then return saved end
			return execute("component.refresh_instances", {}):after(function(sync)
				if type(sync) == "table" and sync.ok == true then
					local merged = table.clone(saved)
					merged.kernel_sync = sync
					merged.compatibility_fallback = true
					return merged
				end
				local merged = table.clone(saved)
				merged.kernel_sync = { ok = false, error = failure_message(sync) }
				merged.compatibility_fallback = true
				return merged
			end, function(err)
				local merged = table.clone(saved)
				merged.kernel_sync = { ok = false, error = failure_message(err) }
				merged.compatibility_fallback = true
				return merged
			end)
		end)
	end)
end

return Save
