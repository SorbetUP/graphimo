-- The Graphimo page's visual system in one place: geometry, the library
-- category model and status colors. Pure data + pure helpers (no ui/ds
-- requires) so the headless harness can load it unchanged.
local Theme = {}

-- Layout geometry.
Theme.topbar_h = 52
Theme.library_w = 300
Theme.canvas_inset = 8 -- floating pills offset inside the canvas well

function Theme.right_drawer_width(canvas_width)
	return math.min(380, math.max(260, (tonumber(canvas_width) or 900) * 0.38))
end

-- Left-rail library categories. `icon` is a Logo.roles key.
Theme.categories = {
	{ id = "nodes", label = "Nodes", icon = "node_instance" },
	{ id = "controls", label = "Controls", icon = "control" },
	{ id = "metablocks", label = "MetaBlocks", icon = "metablock" },
	{ id = "presets", label = "Presets", icon = "preset" },
	{ id = "artifacts", label = "Artifacts", icon = "library" },
}

-- Status label -> dot color token for canvas cards.
Theme.status_color = {
	success = "$success",
	warning = "$warning",
	danger = "$warning",
	info = "$accent",
	neutral = "$text.tertiary",
}

function Theme.category(id)
	for _, category in Theme.categories do
		if category.id == id then return category end
	end
	return Theme.categories[1]
end

-- Basename that works for / and \ paths without a fragile char class.
function Theme.basename(path)
	path = tostring(path or "")
	local name = string.match(path, "[^/\\]+$")
	return name ~= "" and name or path
end

function Theme.truncate(text, max_chars)
	text = tostring(text)
	if #text <= max_chars then return text end
	return string.sub(text, 1, max_chars - 1) .. "…"
end

return Theme
