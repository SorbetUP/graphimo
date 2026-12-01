--!strict
-- Unit tests for plugin/output_view.luau (rich output view-model).

local OutputView = require("../plugin/output_view")

local function check(name: string, cond: boolean)
	if not cond then
		error("FAILED: " .. name, 2)
	end
	print("ok - " .. name)
end

check("kind none for nil", OutputView.kind(nil) == "none")
check("kind image wins over json", OutputView.kind({
	mimetype = "application/vnd.marimo+mimebundle",
	image_data_url = "data:image/png;base64,x",
	json_text = "{}",
	preview = "Rich output (image/png)",
}) == "image")
check("kind markdown", OutputView.kind({ mimetype = "text/markdown", preview = "# hi" }) == "markdown")
check("kind table", OutputView.kind({
	mimetype = "text/html",
	table = { columns = { "a" }, rows = { { "1" } } },
	preview = "<table>",
}) == "table")
check("kind json", OutputView.kind({
	mimetype = "application/vnd.marimo+mimebundle",
	json_text = "{\"a\":1}",
	preview = "Rich output (application/json)",
}) == "json")
check("kind text fallback", OutputView.kind({ mimetype = "text/plain", preview = "hello" }) == "text")
check("kind none when preview empty", OutputView.kind({ mimetype = "text/plain", preview = "" }) == "none")

local text = OutputView.table_text({
	columns = { "name", "score" },
	rows = { { "alice", "0.91" }, { "bob", "0.7" } },
})
local lines = {}
for line in string.gmatch(text .. "\n", "(.-)\n") do
	table.insert(lines, line)
end
check("table line count", #lines == 4)
check("table header aligned", lines[1] == "name   score")
check("table separator", lines[2] == "-----  -----")
check("table row 1", lines[3] == "alice  0.91")
check("table row 2", lines[4] == "bob    0.7")
check("table nil -> empty", OutputView.table_text(nil) == "")
check("table no columns -> empty", OutputView.table_text({ columns = {}, rows = {} }) == "")
local clipped = OutputView.table_text({ columns = { "c" }, rows = { { string.rep("x", 40) } } })
check("table cell clipped", string.find(clipped, string.rep("x", 21) .. "...", 1, true) ~= nil)

check("summary image", OutputView.summary({
	mimetype = "application/vnd.marimo+mimebundle",
	image_mime = "image/png",
	bytes = 1234,
}) == "image/png | 1234 B")
check("summary table shape", OutputView.summary({
	mimetype = "text/html",
	bytes = 500,
	table = { shape = { 1288, 5 }, rows = { { "x" } }, truncated_rows = true, columns = { "a" } },
}) == "text/html | 500 B | 1288x5 | first 1 rows")
check("summary fallback", OutputView.summary(nil) == "output")

check("json preview truncated", #OutputView.json_preview({ json_text = string.rep("a", 3000) }) == 1500 + 4)
check("json preview passthrough", OutputView.json_preview({ json_text = "{}" }) == "{}")
check("json preview missing", OutputView.json_preview({}) == "")

print("OUTPUT_VIEW_OK")
