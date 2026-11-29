local Snapshot = require("../plugin/snapshot_normalizer")

local failures = {}
local function check(name, condition)
	if not condition then table.insert(failures, name) end
end

local cells = { { id = "c1", source = "x = 1" }, { id = "c2", source = "y = x" } }
local edges = { { source_cell_id = "c1", target_cell_id = "c2" } }
local normalized = Snapshot.normalize(
	{ cells = cells, edges = edges },
	{ path = "/project/nb.py", session_id = "active-session", url = "http://127.0.0.1:2721" },
	"",
	"",
	"/fallback/nb.py"
)
check("hydrates path from active notebook", normalized.notebook.path == "/project/nb.py")
check("hydrates session from active notebook", normalized.notebook.session_id == "active-session")
check("hydrates URL from active notebook", normalized.notebook.url == "http://127.0.0.1:2721")
check("preserves all cells", #normalized.cells == 2 and normalized.cells[1].id == "c1" and normalized.cells[2].id == "c2")
check("preserves edges", #normalized.edges == 1 and normalized.edges[1].source_cell_id == "c1")

local partial = Snapshot.normalize(
	{ notebook = { session_id = "from-snapshot" }, cells = cells },
	{ path = "", session_id = "", url = "" },
	"live-session",
	"http://127.0.0.1:9999",
	"/project/fallback.py"
)
check("fills partial envelope path from request", partial.notebook.path == "/project/fallback.py")
check("preserves present metadata", partial.notebook.session_id == "from-snapshot")
check("fills missing URL from live state", partial.notebook.url == "http://127.0.0.1:9999")

if #failures > 0 then
	for _, failure in failures do print("SNAPSHOT-FAIL: " .. failure) end
	error("SNAPSHOT_NORMALIZER_FAILED", 0)
end

print("SNAPSHOT_NORMALIZER_OK")
