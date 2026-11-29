-- Per-scope canvas positions must never leak when two notebooks reuse cell IDs.
local ScopeLayout = {}

function ScopeLayout.positions_for_scope(previous_scope, next_scope, positions)
	if previous_scope ~= next_scope then return {} end
	return positions or {}
end

return ScopeLayout
