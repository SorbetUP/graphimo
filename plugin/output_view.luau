--!strict
-- Pure view-model helpers for rich cell outputs (image / table / JSON / text).
-- Kept free of Zeron globals so the Luau harness can unit-test it directly.

local OutputView = {}

export type RichOutput = {
	mimetype: string?,
	preview: string?,
	truncated: boolean?,
	bytes: number?,
	image_data_url: string?,
	image_mime: string?,
	table: {
		columns: { string }?,
		rows: { { string } }?,
		shape: { number }?,
		truncated_rows: boolean?,
		truncated_cols: boolean?,
	}?,
	json_text: string?,
}

-- Display priority: a real image beats everything, then markdown, then a
-- structured table, then a JSON payload, then the plain text fallback.
function OutputView.kind(out: RichOutput?): string
	if type(out) ~= "table" then
		return "none"
	end
	if type(out.image_data_url) == "string" and out.image_data_url ~= "" then
		return "image"
	end
	if out.mimetype == "text/markdown" then
		return "markdown"
	end
	if type(out.table) == "table" then
		return "table"
	end
	if type(out.json_text) == "string" and out.json_text ~= "" then
		return "json"
	end
	if type(out.preview) == "string" and out.preview ~= "" then
		return "text"
	end
	return "none"
end

local MAX_CELL_CHARS = 24

local function clip(text: string): string
	if #text > MAX_CELL_CHARS then
		return string.sub(text, 1, MAX_CELL_CHARS - 3) .. "..."
	end
	return text
end

-- Render a structured table as aligned monospace text (ASCII only, so byte
-- length and display width stay in sync).
function OutputView.table_text(t: { columns: { string }?, rows: { { string } }? }?): string
	if type(t) ~= "table" then
		return ""
	end
	local columns = t.columns or {}
	local rows = t.rows or {}
	local n = #columns
	if n == 0 then
		return ""
	end
	local widths = {}
	local function measure(index: number, value: string)
		local w = #clip(value)
		if (widths[index] or 0) < w then
			widths[index] = w
		end
	end
	for i, column in columns do
		measure(i, tostring(column))
	end
	for _, row in rows do
		for i = 1, n do
			measure(i, tostring(row[i] or ""))
		end
	end
	local function pad(value: string, index: number): string
		local clipped = clip(value)
		if index == n then
			return clipped
		end
		return clipped .. string.rep(" ", (widths[index] or 0) - #clipped)
	end
	local header, separator = {}, {}
	for i = 1, n do
		header[i] = pad(tostring(columns[i]), i)
		separator[i] = string.rep("-", widths[i] or 0)
	end
	local lines = { table.concat(header, "  "), table.concat(separator, "  ") }
	for _, row in rows do
		local cells = {}
		for i = 1, n do
			cells[i] = pad(tostring(row[i] or ""), i)
		end
		table.insert(lines, table.concat(cells, "  "))
	end
	return table.concat(lines, "\n")
end

-- One-line caption for the output box header: mime, size, table shape.
function OutputView.summary(out: RichOutput?): string
	if type(out) ~= "table" then
		return "output"
	end
	local parts = { tostring(out.image_mime or out.mimetype or "output") }
	if type(out.bytes) == "number" then
		table.insert(parts, tostring(out.bytes) .. " B")
	end
	if type(out.table) == "table" and type(out.table.shape) == "table" then
		local shape = out.table.shape
		table.insert(parts, tostring(shape[1] or "?") .. "x" .. tostring(shape[2] or "?"))
		if out.table.truncated_rows == true then
			table.insert(parts, "first " .. tostring(#(out.table.rows or {})) .. " rows")
		end
		if out.table.truncated_cols == true then
			table.insert(parts, "first " .. tostring(#(out.table.columns or {})) .. " cols")
		end
	end
	if type(out.json_mime) == "string" then
		table.insert(parts, out.json_mime)
	end
	return table.concat(parts, " | ")
end

-- Bound the JSON payload actually rendered on a card (the full text stays
-- available in the expand dialog).
function OutputView.json_preview(out: RichOutput?, max_chars: number?): string
	local limit = max_chars or 1500
	if type(out) ~= "table" or type(out.json_text) ~= "string" then
		return ""
	end
	local text = out.json_text
	if #text > limit then
		return string.sub(text, 1, limit) .. "\n..."
	end
	return text
end

return OutputView
