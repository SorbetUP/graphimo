local Library = require("./component_library")
local Presets = require("./presets")
local Text = require("@ds/text")
local Button = require("@ds/button")
local SearchField = require("@ds/search_field")
local EmptyState = require("@ds/empty_state")
local SectionTitle = require("@ds/section_title")
local IconButton = require("@ds/icon_button").IconButton
local Icon = require("@ds/icon")
local Theme = require("./theme")

local function library_panel(state, actions)
	local components, query, library_category = state.components, state.query, state.category
	local expanded_component = state.expanded_component
	local controls, addon_dialects, metablocks = state.controls, state.dialects, state.metablocks
	local artifacts, runs, groups = state.artifacts, state.runs, state.groups
	local artifact_loading, artifact_has_more = state.artifact_loading, state.artifact_has_more
	local component_groups = ui.computed(function()
		return Library.project(components:get(), query:get())
	end)
	local function filtered(read, ...)
		local fields = { ... }
		return ui.computed(function()
			return Library.filter(read(), query:get(), fields)
		end)
	end

	local controls_filtered = filtered(function() return controls:get() end, "kind")
	local dialects_filtered = filtered(function() return addon_dialects:get() end, "label", "dialect_id")
	local saved_filtered = filtered(function() return metablocks:get() end, "metablock_id", "dialect_id")
	local pipelines_filtered = filtered(function() return Presets.pipelines end, "name", "description")
	local blocks_filtered = filtered(function() return Presets.blocks end, "name", "description")
	local artifacts_filtered = filtered(function() return artifacts:get() end, "artifact_id", "id", "kind")
	local runs_filtered = filtered(function() return runs:get() end, "run_id", "id", "status")

	local function category_button(category)
		return Button {
			function() return category.label end,
			tone = function() return if library_category:get() == category.id then "primary" else "ghost" end,
			size = "sm", grow = 1, min_w = 0,
			on_click = function()
				library_category:set(category.id)
				if category.id == "artifacts" then actions.refresh_artifacts() end
			end,
		}
	end

	local function category_tabs()
		-- Fixed pairs give each label a real layout row. The outer wrap used to
		-- wrap an opaque ui.each result as one child, allowing long labels to be
		-- clipped at narrow window widths.
		return ui.column { w_full = true, gap = "$space.1",
			ui.row { w_full = true, gap = "$space.1", category_button(Theme.categories[1]), category_button(Theme.categories[2]) },
			ui.row { w_full = true, gap = "$space.1", category_button(Theme.categories[3]), category_button(Theme.categories[4]) },
			ui.row { w_full = true, gap = "$space.1", category_button(Theme.categories[5]) },
		}
	end

	local function nodes_section()
		return ui.column { w_full = true, gap = "$space.1",
			ui.show(function() return #component_groups:get() == 0 end, EmptyState {
				icon = "file-code", size = "sm",
				title = function() return if #components:get() == 0 then "No components yet" else "No matches" end,
				body = function() return if #components:get() == 0 then "Add @node functions under components/ and they appear here" else "Try another search" end,
			}),
			ui.each(component_groups, function(group)
				return ui.column { w_full = true, gap = "$space.1",
					SectionTitle { function() return group.category end },
					ui.each(group.components, function(item)
						return ui.column { w_full = true, gap = "$space.1",
							Button {
								function() return (if expanded_component:get() == item.id then "▾ " else "▸ ") .. string.gsub(item.id, "/", " · ") end,
								tone = "secondary", size = "sm", w_full = true,
								on_click = function()
									expanded_component:set(if expanded_component:peek() == item.id then "" else item.id)
								end,
							},
							ui.show(function() return expanded_component:get() == item.id end, ui.column { w_full = true, gap = "$space.1",
								-- Choosing a callable arms persistent Add and closes the panel;
								-- subsequent canvas clicks place that callable until tool change/Esc.
								ui.each(item.callables or {}, function(callable)
									return Button {
										function() return "Place · " .. (callable.name or "") .. (callable.signature or "") end,
										tone = "ghost", size = "sm", w_full = true,
										disabled = function() return not state.can_place() end,
										on_click = function()
											actions.choose_item(item.id, callable.name)
										end,
									}
								end),
							}),
						}
					end),
				}
			end),
		}
	end

	local function controls_section()
		return ui.column { w_full = true, gap = "$space.1",
			ui.show(function() return #controls_filtered:get() == 0 end, Text {
				function() return if #controls:get() == 0 then "Controls appear here once a notebook is open" else "No matches" end,
				style = "caption", tone = "secondary", wrap = true,
			}),
			ui.each(controls_filtered, function(control)
				local labels = {
					slider = "Slider", range_slider = "Range Slider", number = "Number Input",
					dropdown = "Select", checkbox = "Checkbox", text = "Text Input", run_button = "Run Trigger",
				}
				return Button {
					"Place control · " .. (labels[control.kind] or control.kind),
					tone = "secondary", size = "sm", w_full = true,
					disabled = function() return not state.can_place() end,
					on_click = function() actions.choose_control(control.kind) end,
				}
			end),
		}
	end

	local function metablocks_section()
		return ui.column { w_full = true, gap = "$space.1",
			ui.show(function() return #addon_dialects:get() == 0 end, ui.column { w_full = true, gap = "$space.1",
					Text { "No addon installed yet", style = "caption", tone = "secondary" },
					Text { "Graphimo addons (PyTorch, SSH, …) register their building blocks here. Technical detail: Logs tab.", style = "caption", tone = "tertiary", wrap = true },
				}),
			ui.each(dialects_filtered, function(dialect)
				return Button {
					"Create " .. dialect.label,
					tone = "secondary", size = "sm", w_full = true,
					disabled = function() return not state.has_project() end,
					on_click = function() actions.create_metablock(dialect.dialect_id, dialect.label) end,
				}
			end),
			Button {
				"Import MetaBlock state",
				tone = "secondary", size = "sm", w_full = true,
				disabled = function() return not state.has_project() end,
				on_click = actions.import_metablock_state,
			},
			ui.show(function() return #metablocks:get() == 0 end, Text { "No saved MetaBlocks yet", style = "caption", tone = "secondary" }),
			ui.each(saved_filtered, function(item)
				return Button {
					(item.dialect_id or "MetaBlock") .. " · " .. item.metablock_id,
					tone = "secondary", size = "sm", w_full = true,
					on_click = function() actions.open_metablock(item.metablock_id, "root") end,
				}
			end),
		}
	end

	local function presets_section()
		return ui.column { w_full = true, gap = "$space.2",
			ui.each(pipelines_filtered, function(pipeline)
				return ui.column { w_full = true, gap = "$space.1",
					Button {
						"Insert pipeline · " .. pipeline.name,
						tone = "secondary", size = "sm", w_full = true,
						Icon { name = "bot", size = 13 },
						disabled = function() return not state.can_place() end,
						on_click = function() actions.insert_pipeline(pipeline) end,
					},
					Text { pipeline.description, style = "caption", tone = "secondary", wrap = true },
				}
			end),
			ui.each(blocks_filtered, function(block)
				return Button {
					"Create component · " .. block.name,
					tone = "secondary", size = "sm", w_full = true,
					Icon { name = "file-code", size = 13 },
					disabled = function() return not state.has_project() end,
					on_click = function() actions.insert_block_file(block) end,
				}
			end),
			ui.show(function() return #groups:get() > 0 end, ui.column { w_full = true, gap = "$space.1",
				Text { "Reusable Groups", style = "heading" },
				ui.each(groups, function(group)
					return Button {
						"Open · " .. tostring(group.name or group.group_id),
						tone = "secondary", size = "sm", w_full = true,
						disabled = function() return not state.has_session() end,
						on_click = function() actions.open_group(group) end,
					}
				end),
			}),
		}
	end

	local function artifacts_section()
		local function size_label(value)
			local bytes = tonumber(value) or 0
			if bytes < 1024 then return tostring(bytes) .. " B" end
			if bytes < 1024 * 1024 then return string.format("%.1f KB", bytes / 1024) end
			if bytes < 1024 * 1024 * 1024 then return string.format("%.1f MB", bytes / (1024 * 1024)) end
			return string.format("%.1f GB", bytes / (1024 * 1024 * 1024))
		end
		local function created_label(value)
			local timestamp = tonumber(value)
			if not timestamp then return "date unavailable" end
			local ok, formatted = pcall(os.date, "%Y-%m-%d %H:%M", timestamp)
			return if ok then formatted else "date unavailable"
		end
		return ui.column { w_full = true, gap = "$space.2",
			ui.row { w_full = true, items = "center", gap = "$space.1",
				Text { "Artifacts & runs", style = "label", grow = 1 },
				IconButton { icon = "refresh", label = "Refresh artifacts", tone = "quiet", size = "sm", disabled = function() return not state.has_project() end, on_click = actions.refresh_artifacts },
			},
			ui.show(function() return #artifacts_filtered:get() == 0 and #runs_filtered:get() == 0 end, EmptyState {
				icon = "file-code", size = "sm",
				title = "No artifacts yet",
				body = "Checkpoints, captured outputs and run manifests appear here.",
			}),
			ui.show(function() return #artifacts_filtered:get() > 0 end, ui.column { w_full = true, gap = "$space.1",
				SectionTitle { "Artifacts" },
				ui.each(artifacts_filtered, function(item)
					local artifact_id = tostring(item.artifact_id or item.id or "unknown artifact")
					local pins = if type(item.pins) == "table" then item.pins else {}
					return ui.column { w_full = true, gap = "$space.1", p = "$space.1", rounded = "$radius.sm", bg = "$background",
						Text { Theme.truncate(artifact_id, 32), style = "caption", tone = "secondary", wrap = true, selectable = true },
						Text { tostring(item.kind or "artifact") .. " · " .. size_label(item.size_bytes) .. (if #pins > 0 then " · pinned" else ""), style = "caption", tone = "secondary", wrap = true },
						Text { created_label(item.created_unix), style = "caption", tone = "tertiary", wrap = true },
					}
				end),
			}),
			ui.show(function() return artifact_has_more:get() end, Button {
				function() return if artifact_loading:get() then "Loading artifacts…" else "Load more artifacts" end,
				tone = "secondary", size = "sm", w_full = true, disabled = function() return artifact_loading:get() end,
				on_click = actions.load_more_artifacts,
			}),
			ui.show(function() return #runs_filtered:get() > 0 end, ui.column { w_full = true, gap = "$space.1",
				SectionTitle { "Runs" },
				ui.each(runs_filtered, function(item)
					return Text { function()
						return Theme.truncate(tostring(item.run_id or item.id or "?"), 30) .. (item.status and (" · " .. tostring(item.status)) or "")
					end, style = "caption", tone = "secondary", wrap = true, selectable = true }
				end),
			}),
		}
	end

	return ui.column { w_full = true, h_full = true, min_h = 0, gap = "$space.2",
		ui.row { w_full = true, items = "center", gap = "$space.2",
			SectionTitle { "Library" },
			ui.div { grow = 1 },
			IconButton { icon = "refresh", label = "Refresh library", tone = "quiet", size = "sm", disabled = function() return not state.has_session() end, on_click = actions.refresh_graph },
			IconButton { icon = "close-thin", label = "Close library", tone = "quiet", size = "sm", on_click = actions.close },
		},
		SearchField { value = query, placeholder = "Search the library", name = "Search the library", size = "sm", quiet = true, w_full = true },
		category_tabs(),
		ui.column { w_full = true, grow = 1, min_h = 0, overflow = "auto", gap = "$space.2",
			ui.show(function() return library_category:get() == "nodes" end, nodes_section()),
			ui.show(function() return library_category:get() == "controls" end, controls_section()),
			ui.show(function() return library_category:get() == "metablocks" end, metablocks_section()),
			ui.show(function() return library_category:get() == "presets" end, presets_section()),
			ui.show(function() return library_category:get() == "artifacts" end, artifacts_section()),
		},
	}
end

return library_panel
