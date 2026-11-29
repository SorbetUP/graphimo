-- Debounced autosave for a state-backed editor. The caller owns persistence;
-- this helper only observes edits and avoids saving stale timer callbacks.
local AutoSave = {}

function AutoSave.attach(ui, options)
	local generation = 0
	local last_attempt
	ui.effect(function()
		local enabled = options.enabled:get()
		local value = options.value:get()
		local saved = options.saved:get()
		local dirty = options.dirty:get()
		local busy = options.busy:get()
		local conflicted = options.conflicted:get()
		generation += 1
		local mine = generation
		if not enabled or not dirty or value == saved or busy or conflicted or value == last_attempt then return end
		ui.after(options.delay or 850, function()
			if mine ~= generation then return end
			if not options.enabled:peek() or not options.dirty:peek() then return end
			if options.busy:peek() or options.conflicted:peek() then return end
			local latest = options.value:peek()
			if latest ~= value or latest == options.saved:peek() then return end
			last_attempt = latest
			options.save(latest)
		end)
	end)
end

return AutoSave
