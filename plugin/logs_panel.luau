-- Logs drawer renderer extracted from init.luau to keep the Zeron page
-- constructor below Luau's per-function local-register limit.
local LogsPanel = {}

function LogsPanel.build(ui, Text, Button, state)
	return ui.column { w_full = true, grow = 1, min_h = 0, overflow = "auto", gap = "$space.2",
		ui.row { w_full = true, items = "center", gap = "$space.1",
			Text { function() return tostring(#state.problem_entries:get()) .. " problems · " .. tostring(#state.log_entries:get()) .. " events" end, style = "caption", tone = "secondary", grow = 1 },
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
				local recent = state.log_entries:get()
				local problems = state.problem_entries:get()
				local first = math.max(1, #recent - 30)
				local view = {}
				for index = first, #recent do table.insert(view, recent[index]) end
				if #problems > 0 then table.insert(view, "--- Saved problems ---") end
				for index = math.max(1, #problems - 20), #problems do table.insert(view, problems[index]) end
				if state.problem_log_text:get() ~= "" then table.insert(view, "--- Persistent problem log file ---"); table.insert(view, state.problem_log_text:get()) end
				if state.server_log_text:get() ~= "" then table.insert(view, "--- Marimo process log ---"); table.insert(view, state.server_log_text:get()) end
				return if #view == 0 then "No log events yet" else table.concat(view, "\n")
			end, style = "caption", tone = "secondary", wrap = true, selectable = true },
		},
	}
end

return LogsPanel
