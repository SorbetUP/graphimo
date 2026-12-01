--!strict
-- Rich output preview UI: the card's output box and the expand dialog.
-- Kept out of init.luau so the page builder stays under the 200-local-register
-- limit. Pure helpers live in output_view.luau.

local Text = require("@ds/text")
local Markdown = require("@ds/markdown")
local Dialog = require("@ds/dialog").Dialog
local IconButton = require("@ds/icon_button").IconButton

local OutputView = require("./output_view")

export type PreviewDeps = {
	zoom: any, -- State<number>
	url: any, -- State<string>, marimo base URL ("" when unknown)
	open_url: (string) -> (),
	cell_title: (any, string) -> string,
	node_of: (string) -> any?, -- id -> cell (or nil)
}

export type PreviewController = {
	open: (string) -> (),
	card_section: (string, () -> any?) -> any,
	dialog: () -> any,
}

function OutputView.attach(deps: PreviewDeps): PreviewController
	local preview_id = ui.use_state("")
	local dialog_open = ui.use_state(false)

	local function open(id: string)
		preview_id:set(id)
		dialog_open:set(true)
	end

	local function output_of(cell: () -> any?)
		local v = cell()
		return if type(v) == "table" then v.output else nil
	end

	local function card_section(id: string, cell: () -> any?)
		return ui.show(function()
			return OutputView.kind(output_of(cell)) ~= "none"
		end, ui.div {
			mx = "$space.3",
			mt = "$space.1",
			mb = "$space.2",
			w_full = true,
			rounded = "$radius.md",
			bg = "$background",
			p = "$space.2",
			shrink = 0,
			pointer_events = "auto",
			ui.column { w_full = true, gap = "$space.1",
				ui.row { w_full = true, items = "center", justify = "between", gap = "$space.2",
					Text {
						function()
							local v = cell()
							local out = v and v.output
							if not out then return "" end
							local stale = v.graphimo_dependency_state and v.graphimo_dependency_state.state == "blocked"
							return (if stale then "stale · " else "") .. OutputView.summary(out)
						end,
						style = "caption",
						tone = "secondary",
						truncate = true,
						grow = 1,
						min_w = 0,
					},
					ui.row { items = "center", gap = "$space.1", shrink = 0,
						IconButton { icon = "expand-arrows", label = "Expand output", tone = "quiet", size = "sm", on_click = function() open(id) end },
						ui.show(function() return deps.url:peek() ~= "" end,
							IconButton {
								icon = "arrow-up-right",
								label = "Open in marimo",
								tone = "quiet",
								size = "sm",
								on_click = function()
									local target = deps.url:peek()
									if target ~= "" then deps.open_url(target) end
								end,
							}),
					},
				},
				ui.presence(function() return OutputView.kind(output_of(cell)) end, function(kind)
					if kind == "image" then
						return ui.image {
							src = function()
								local out = output_of(cell)
								return if type(out) == "table" then out.image_data_url or "" else ""
							end,
							w_full = true,
							h = function() return 64 * deps.zoom:get() end,
							fit = "contain",
						}
					elseif kind == "markdown" then
						return Markdown {
							text = function()
								local out = output_of(cell)
								return if type(out) == "table" then out.preview or "" else ""
							end,
						}
					elseif kind == "table" then
						return Text {
							function()
								local out = output_of(cell)
								return if type(out) == "table" then OutputView.table_text(out.table) else ""
							end,
							style = "mono",
							tone = "secondary",
							wrap = true,
							selectable = true,
						}
					elseif kind == "json" then
						return Text {
							function()
								local out = output_of(cell)
								return if type(out) == "table" then OutputView.json_preview(out) else ""
							end,
							style = "mono",
							tone = "secondary",
							wrap = true,
							selectable = true,
						}
					end
					return Text {
						function()
							local out = output_of(cell)
							return if type(out) == "table" then tostring(out.preview or "") else ""
						end,
						style = "caption",
						tone = "secondary",
						wrap = true,
						selectable = true,
					}
				end),
			},
		})
	end

	local function dialog()
		return Dialog {
			open = dialog_open,
			title = "Block output",
			size = "lg",
			confirm = { label = "Close", on_click = function() dialog_open:set(false) end },
			ui.column { w_full = true, gap = "$space.2",
				Text {
					function()
						local id = preview_id:get()
						local v = deps.node_of(id)
						return v and deps.cell_title(v, id) or ""
					end,
					style = "label",
				},
				ui.presence(function()
					local v = deps.node_of(preview_id:get())
					return OutputView.kind(v and v.output)
				end, function(kind)
					local v = deps.node_of(preview_id:get())
					local out = if type(v) == "table" then v.output else nil
					if kind == "image" then
						return ui.image { src = tostring(out and out.image_data_url or ""), w_full = true, h = 320, fit = "contain" }
					elseif kind == "markdown" then
						return Markdown { text = tostring(out and out.preview or "") }
					elseif kind == "table" then
						return Text { OutputView.table_text(out and out.table), style = "mono", tone = "secondary", wrap = true, selectable = true }
					elseif kind == "json" then
						return Text { tostring(out and out.json_text or ""), style = "mono", tone = "secondary", wrap = true, selectable = true }
					end
					return Text { tostring(out and out.preview or ""), wrap = true, selectable = true }
				end),
			},
		}
	end

	return { open = open, card_section = card_section, dialog = dialog }
end

return OutputView
