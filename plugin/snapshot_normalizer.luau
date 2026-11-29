-- Normalize notebook.inspect envelopes at the UI boundary. Some service
-- adapters return cells/edges without the notebook metadata envelope; active
-- UI session state remains the source of those missing values.
local Snapshot = {}

function Snapshot.normalize(value, active, session_id, url, graph_path)
	local normalized = if type(value) == "table" then table.clone(value) else {}
	local notebook = if type(normalized.notebook) == "table" then table.clone(normalized.notebook) else {}
	active = if type(active) == "table" then active else {}
	if type(notebook.path) ~= "string" or notebook.path == "" then
		notebook.path = if type(active.path) == "string" and active.path ~= "" then active.path else graph_path
	end
	if type(notebook.session_id) ~= "string" or notebook.session_id == "" then
		notebook.session_id = if type(session_id) == "string" and session_id ~= "" then session_id else active.session_id or ""
	end
	if type(notebook.url) ~= "string" or notebook.url == "" then
		notebook.url = if type(url) == "string" and url ~= "" then url else active.url or ""
	end
	normalized.notebook = notebook
	normalized.cells = if type(normalized.cells) == "table" then normalized.cells else {}
	normalized.edges = if type(normalized.edges) == "table" then normalized.edges else {}
	return normalized
end

return Snapshot
