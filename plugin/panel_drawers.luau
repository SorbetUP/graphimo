-- The Library drawer and right-side panels occupy one shared canvas region.
local PanelDrawers = {}

function PanelDrawers.open_library()
	return { library_open = true, panel_mode = "" }
end

function PanelDrawers.open_panel(panel_mode)
	return { library_open = false, panel_mode = panel_mode }
end

function PanelDrawers.close_panel(library_open)
	return { library_open = library_open == true, panel_mode = "" }
end

function PanelDrawers.close_library()
	return { library_open = false, panel_mode = "" }
end

return PanelDrawers
