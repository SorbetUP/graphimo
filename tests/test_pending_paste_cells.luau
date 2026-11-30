local PendingPasteCells = require("../plugin/pending_paste_cells")

local pending = PendingPasteCells.new()
local stale = { { id = "original", source = "x = 1" } }
pending.add("paste-1", { id = "paste-1", source = "y = 2", status = "idle", refs = {}, defs = {} })
assert(pending.merge(stale) == true, "stale inspect should preserve an unconfirmed paste")
assert(#stale == 2 and stale[2].id == "paste-1", "pending cell should be projected into the snapshot")

local authoritative = {
	{ id = "original", source = "x = 1" },
	{ id = "paste-1", source = "y = 2", status = "idle", refs = {}, defs = {} },
}
assert(pending.merge(authoritative) == false, "authoritative inspect should reconcile the pending cell")
assert(#authoritative == 2, "reconciliation must not duplicate the cell")
assert(pending.has_pending() == false, "confirmed cell should no longer be pending")

pending.add("paste-2", { id = "paste-2", source = "z = 3" })
pending.remove("paste-2") -- undo/delete before inspect confirms the duplicate
local after_delete = { { id = "original", source = "x = 1" } }
assert(pending.merge(after_delete) == false, "deleted pending cell must not be resurrected")
assert(#after_delete == 1 and pending.has_pending() == false, "delete should clear its optimistic projection")

pending.add("paste-3", { id = "paste-3", source = "w = 4" })
assert(pending.should_retry() == true, "unconfirmed paste should schedule a retry")
pending.retry_finished()
for _ = 1, 3 do
	assert(pending.should_retry() == true, "retry budget should allow four attempts")
	pending.retry_finished()
end
assert(pending.should_retry() == false and pending.exhausted(), "retry loop must be bounded")
pending.clear()
assert(not pending.has_pending() and not pending.exhausted(), "scope reset must clear pending cells and retries")

print("PENDING_PASTE_CELLS_OK")
