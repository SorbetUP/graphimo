local Button = require("@ds/button")
local Text = require("@ds/text")
local TextField = require("@ds/text_field")

type Props = {
	title: () -> string,
	on_save: (string, (boolean, string?) -> ()) -> (),
}

local TitleEditor = ui.component(function(props: Props): Node
	local editing = ui.use_state(false)
	local draft = ui.use_state(props.title())
	local saved = ui.use_state(props.title())
	local busy = ui.use_state(false)
	local generation = 0
	local last_attempt

	local function persist(value: string)
		local title = string.gsub(value, "^%s*(.-)%s*$", "%1")
		if busy:peek() then return end
		if title == saved:peek() then
			editing:set(false)
			return
		end
		last_attempt = title
		busy:set(true)
		props.on_save(title, function(ok: boolean, _message: string?)
			busy:set(false)
			if ok then
				saved:set(title)
				draft:set(title)
				editing:set(false)
			end
		end)
	end

	ui.effect(function()
		local is_editing = editing:get()
		local value = draft:get()
		local previous = saved:get()
		local saving = busy:get()
		generation += 1
		local mine = generation
		if not is_editing or saving or value == previous or value == last_attempt then return end
		ui.after(700, function()
			if mine ~= generation or not editing:peek() or busy:peek() then return end
			local latest = draft:peek()
			if latest == value and latest ~= saved:peek() then
				last_attempt = latest
				persist(latest)
			end
		end)
	end)

	ui.effect(function()
		if editing:get() then return end
		local latest = props.title()
		if draft:peek() ~= latest then
			draft:set(latest)
			saved:set(latest)
		end
	end)

	return ui.presence(function() return editing:get() end, function(is_editing)
		if is_editing then
			return TextField {
				value = draft,
				name = "Block title",
				placeholder = "Block title",
				size = "sm",
				quiet = true,
				w_full = true,
				pointer_events = "auto",
				autofocus = true,
				disabled = function() return busy:get() end,
				on_commit = function(value) persist(value) end,
			}
		end
		return Button {
			Text { function() return props.title() end, style = "body", weight = 600, truncate = true, selectable = true },
			tone = "ghost",
			size = "xs",
			h = 24,
			px = 0,
			w_full = true,
			min_w = 0,
			justify = "start",
			pointer_events = "auto",
			on_click = function()
				local current = props.title()
				draft:set(current)
				saved:set(current)
				editing:set(true)
			end,
		}
	end)
end)

return TitleEditor
