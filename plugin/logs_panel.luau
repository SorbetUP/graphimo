-- Logs drawer renderer extracted from init.luau to keep the Zeron page
-- constructor below Luau's per-function local-register limit.
local LogsPanel = {}

function LogsPanel.build(ui, Text, Button, state)
	return ui.column { w_full = true, grow = 1, min_h = 0, overflow = "auto", gap = "$space.2",
		ui.row { w_full = true, items = "center", gap = "$space.1",
			Text { function()
				if state.run_focus:get() then return tostring(#state.run_entries:get()) .. " run entries" end
				return tostring(#state.problem_entries:get()) .. " problems · " .. tostring(#state.log_entries:get()) .. " events"
			end, style = "caption", tone = "secondary", grow = 1 },
			Button { "Runs", tone = function() return if state.run_focus:get() then "primary" else "ghost" end, size = "sm", on_click = function() state.run_focus:set(true) end },
			Button { "All", tone = function() return if state.run_focus:get() then "ghost" else "primary" end, size = "sm", on_click = function() state.run_focus:set(false) end },
			Button { "Read marimo log", tone = "ghost", size = "sm", on_click = state.refresh_marimo_log },
			Button { "Read events", tone = "ghost", size = "sm", on_click = state.read_service_events },
			Button { "Export", tone = "ghost", size = "sm", on_click = state.export_logs },
		},
		Button {
			function()
				if state.show_technical:get() then return "Hide technical cells" end
				return "Show technical cells"
			end,
			tone = "secondary", size = "sm", w_full = true,
			on_click = function()
				state.show_technical:set(not state.show_technical:peek())
				if state.session_id:peek() ~= "" then state.refresh_graph() end
			end,
		},
		ui.div { w_full = true, p = "$space.2", rounded = "$radius.md", bg = "$zeron.secondary.bg",
			Text { function()
				local view = {}
				if state.run_focus:get() then
					local recent_runs = state.run_entries:get()
					for index = math.max(1, #recent_runs - 80), #recent_runs do table.insert(view, recent_runs[index]) end
				else
					local recent = state.log_entries:get()
					local problems = state.problem_entries:get()
					for index = math.max(1, #recent - 30), #recent do table.insert(view, recent[index]) end
					if #problems > 0 then table.insert(view, "--- Saved problems ---") end
					for index = math.max(1, #problems - 20), #problems do table.insert(view, problems[index]) end
					if state.problem_log_text:get() ~= "" then table.insert(view, "--- Persistent problem log file ---"); table.insert(view, state.problem_log_text:get()) end
					if state.server_log_text:get() ~= "" then table.insert(view, "--- Marimo process log ---"); table.insert(view, state.server_log_text:get()) end
				end
				return if #view == 0 then "No log events yet" else table.concat(view, "\n")
			end, style = "caption", tone = "secondary", wrap = true, selectable = true },
		},
	}
end

return LogsPanel
