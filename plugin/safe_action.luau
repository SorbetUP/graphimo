-- Catch synchronous UI action failures at the interaction boundary so one
-- callback cannot take down the whole Graphimo page. The reporter itself is
-- protected too; error reporting must never become a second crash.
local SafeAction = {}

-- NOTE: the variadic type pack `(...any) -> ...any` is valid Luau but not
-- parseable by the pinned axiom linter, so the parameter is annotated `any`.
function SafeAction.wrap(label: string, action: any, report: (string, any) -> ())
	return function(...)
		local args = table.pack(...)
		local result = table.pack(pcall(action, table.unpack(args, 1, args.n)))
		if not result[1] then
			pcall(report, label, result[2])
			return nil
		end
		return table.unpack(result, 2, result.n)
	end
end

return SafeAction
