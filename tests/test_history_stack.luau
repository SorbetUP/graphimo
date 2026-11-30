-- Reactive state freezes its value tree; a popped history action must be
-- detached before undo/redo updates transient fields such as current_ids.
local HistoryStack = require("../plugin/history_stack")

local function check(label, condition)
	if not condition then error("HISTORY_STACK_FAIL: " .. label, 0) end
end

local stored = table.freeze({
	kind = "cells",
	current_ids = table.freeze({ "pasted-cell" }),
	before_records = table.freeze({}),
	after_records = table.freeze({ table.freeze({ id = "pasted-cell", source = "answer = 42", x = 10, y = 20 }) }),
})
local values = table.freeze({ stored })
local state = {}
function state:peek() return values end
function state:set(next_values) values = table.freeze(next_values) end

local action = HistoryStack.pop(state)
check("pop removes the item from its source stack", #state:peek() == 0)
check("pop returns a detached action", action ~= stored)
action.current_ids = {}
table.insert(action.current_ids, "restored-cell")
action.after_records[1].x = 50
check("transient fields are writable after pop", action.current_ids[1] == "restored-cell")
check("record metadata is detached", action.after_records[1].x == 50)
check("stored action stays immutable and unchanged", stored.current_ids[1] == "pasted-cell" and stored.after_records[1].x == 10)

HistoryStack.push(state, action)
local redone = HistoryStack.pop(state)
check("pushed action survives a second undo/redo cycle", redone.current_ids[1] == "restored-cell" and redone.after_records[1].x == 50)

print("HISTORY_STACK_OK")
