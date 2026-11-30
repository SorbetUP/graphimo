local Clipboard = require("../plugin/block_clipboard")

local system_text = nil
local encoded_payload = nil
local clipboard_ui = {
	json = {
		encode = function(value)
			encoded_payload = value
			return "graphimo-envelope"
		end,
		decode = function(value)
			if value ~= "graphimo-envelope" then error("invalid json") end
			return encoded_payload
		end,
	},
	clipboard = {
		write = function(value) system_text = value end,
		read = function() return system_text end,
	},
}

local source_records = { { id = "a", source = "value = 1", x = 10, y = 20 } }
assert(Clipboard.write(clipboard_ui, source_records))
assert(encoded_payload.app == "graphimo" and encoded_payload.version == 1)
assert(system_text == "graphimo-envelope")

local copied, origin = Clipboard.read(clipboard_ui, nil)
assert(origin == "system" and #copied == 1)
assert(copied[1].source == "value = 1" and copied[1].x == 10 and copied[1].y == 20)

-- System clipboard is authoritative when it contains a Graphimo envelope.
encoded_payload.cells = { { source = "external = True", x = 30, y = 40 } }
copied, origin = Clipboard.read(clipboard_ui, source_records)
assert(origin == "system" and copied[1].source == "external = True")

-- Unrelated clipboard content falls back to this page's last copied selection.
system_text = "plain text"
copied, origin = Clipboard.read(clipboard_ui, source_records)
assert(origin == "memory" and copied[1].source == "value = 1")

-- Invalid envelopes never reach notebook.restore_cells.
encoded_payload.app = "other-app"
system_text = "graphimo-envelope"
copied, origin = Clipboard.read(clipboard_ui, nil)
assert(copied == nil and origin == "empty")

print("BLOCK_CLIPBOARD_OK")
