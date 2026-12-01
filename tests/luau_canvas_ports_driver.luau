-- Formal @node ports drive the canvas for Graphimo instances; ordinary marimo
-- cells keep lexical refs/defs as ports. Port geometry is shared by the edge
-- endpoints, the drawn dots and hit-testing through Canvas.port.
local function path_mock()
	local p = { points = {} }
	function p:move(x, y) table.insert(p.points, { x = x, y = y }); return self end
	function p:line(x, y) table.insert(p.points, { x = x, y = y }); return self end
	function p:cubic(x1, y1, x2, y2, x, y) table.insert(p.points, { x = x, y = y }); return self end
	return p
end
ui = { path = path_mock }

local Canvas = require("../plugin/canvas")
getfenv(Canvas.draw_edges).ui = ui
getfenv(Canvas.draw_ports).ui = ui

local instance_cell = {
	id = "inst",
	y = 10,
	refs = { "__graphimo_c_ab12cd34_split", "data" },
	defs = { "g_split_aabbccdd" },
	graphimo_instance = {
		instance_id = "aabbccdd",
		node = "split",
		component_id = "images/split.py",
		result_var = "g_split_aabbccdd",
		inputs = {
			{ name = "value", binding = { kind = "variable", expression = "data" } },
			{ name = "ratio", binding = { kind = "default", expression = nil, default = 0.5 } },
			{ name = "seed", binding = { kind = "unbound", expression = nil } },
		},
		outputs = {
			{ index = 0, name = "left" },
			{ index = 1, name = "right", expressions = { "value + 1" }, available = true, runtime_preview = { preview = "3" } },
			{ index = 2, name = "output_3" },
		},
	},
}

local inputs = Canvas.input_ports(instance_cell)
assert(#inputs == 3 and inputs[1] == "value" and inputs[3] == "seed", "formal inputs must come from graphimo_instance, not refs")
local outputs = Canvas.output_ports(instance_cell)
assert(#outputs == 3 and outputs[1] == "0" and outputs[3] == "2", "formal outputs must be zero-based index keys")
assert(Canvas.port(instance_cell, "2", true) == Canvas.port(instance_cell, "seed", false), "third output and third input share the same stacked offset")
local first_anchor = 10 + Canvas.header_height + Canvas.port_row / 2
assert(Canvas.port(instance_cell, "value", false) == first_anchor, "first input port anchor must be stable")
assert(Canvas.port(instance_cell, "0", true) == first_anchor, "first output port anchor must be stable")
assert(Canvas.input_label(instance_cell, "ratio") == "ratio (default)", "default binding label missing")
assert(Canvas.input_label(instance_cell, "seed") == "seed (unbound)", "unbound binding label missing")
assert(Canvas.input_label(instance_cell, "value") == "value", "variable binding must not add a marker")
assert(Canvas.input_hint(instance_cell, "value") == "", "marimo-generated binding identifiers must not be shown beside the input port")
assert(Canvas.output_label(instance_cell, "1") == "value + 1 (3)", "fresh output preview should accompany the source expression")
assert(Canvas.output_label(instance_cell, "2") == "output_3", "outputs without an expression should keep their projected label")
assert(Canvas.input_label(instance_cell, "value") == "value", "function parameter must remain the input label")
assert(Canvas.input_bound(instance_cell, "value") == true and Canvas.input_bound(instance_cell, "seed") == false, "bound vs unbound ports")
assert(Canvas.height(instance_cell) >= Canvas.header_height + 3 * Canvas.port_row, "card height must count formal ports")

local upstream = {
	id = "upstream",
	graphimo_instance = { outputs = {
		{ index = 0, available = true, runtime_preview = { preview = "2" } },
	} },
}
local connected = { source_cell_id = "upstream", target_cell_id = "inst", input_ref = "value", output_index = 0 }
assert(Canvas.input_value(instance_cell, "value", { upstream, instance_cell }, { connected }) == "2", "connected input should show the upstream fresh value, never its backend variable")
upstream.graphimo_instance.outputs[1].available = false
assert(Canvas.input_value(instance_cell, "value", { upstream, instance_cell }, { connected }) == nil, "stale upstream values must not be presented as current")

local value_seed = {
	id = "value-seed",
	graphimo_instance = { outputs = {
		{ index = 0, name = "value", available = true, runtime_preview = { preview = "45" } },
	} },
}
local value_increment = {
	id = "value-increment",
	graphimo_instance = {
		inputs = { { name = "value", binding = { kind = "variable", expression = "g_seed_abcd1234" } } },
		outputs = { { index = 0, expressions = { "value + 1" }, available = true, runtime_preview = { preview = "46" } } },
	},
}
local value_edge = { source_cell_id = "value-seed", target_cell_id = "value-increment", input_ref = "value", output_index = 0 }
local value_cells = { value_seed, value_increment }
assert(Canvas.input_value(value_increment, "value", value_cells, { value_edge }) == "45", "input should display the current upstream value before a run")
assert(Canvas.output_label(value_increment, "0") == "value + 1 (46)", "output should display the previous result before a run")
value_seed.graphimo_instance.outputs[1].runtime_preview.preview = "36"
value_increment.graphimo_instance.outputs[1].runtime_preview.preview = "37"
assert(Canvas.input_value(value_increment, "value", value_cells, { value_edge }) == "36", "input should update to the new upstream value after a run")
assert(Canvas.output_label(value_increment, "0") == "value + 1 (37)", "output should update to the new result after a run")
-- UI rows retain their keys across inspect snapshots, so their render
-- callbacks must read the latest cell objects instead of a captured old row.
local live_source = value_seed
local live_target = value_increment
local live_cells = { live_source, live_target }
local function live_snapshot() return { cells = live_cells, edges = { value_edge } } end
local function live_target_cell() return live_target end
assert(Canvas.live_input_label(live_target_cell, "value", live_snapshot) == "value (36)", "live input label should read the current snapshot value")
assert(Canvas.live_output_label(live_target_cell, "0") == "value + 1 (37)", "live output label should read the current cell preview")
live_source = {
	id = "value-seed",
	graphimo_instance = { outputs = {
		{ index = 0, name = "value", available = true, runtime_preview = { preview = "50" } },
	} },
}
live_target = {
	id = "value-increment",
	graphimo_instance = {
		inputs = { { name = "value", binding = { kind = "variable", expression = "g_seed_abcd1234" } } },
		outputs = { { index = 0, expressions = { "value + 1" }, available = true, runtime_preview = { preview = "51" } } },
	},
}
live_cells = { live_source, live_target }
assert(Canvas.live_input_label(live_target_cell, "value", live_snapshot) == "value (50)", "same-key input row must refresh after replacement snapshot")
assert(Canvas.live_output_label(live_target_cell, "0") == "value + 1 (51)", "same-key output row must refresh after replacement snapshot")
value_seed.graphimo_instance.outputs[1].available = false
assert(Canvas.input_value(value_increment, "value", value_cells, { value_edge }) == nil, "input must hide an old value after its source becomes unavailable")
value_increment.graphimo_instance.outputs[1].available = false
assert(Canvas.output_label(value_increment, "0") == "value + 1", "output must hide an old result after its block becomes stale")

local plain = { id = "plain", y = 0, refs = { "data" }, defs = { "out" } }
assert(#Canvas.input_ports(plain) == 1 and Canvas.input_ports(plain)[1] == "data", "plain cells keep refs as input ports")
assert(#Canvas.output_ports(plain) == 1 and Canvas.output_ports(plain)[1] == "out", "plain cells keep defs as output ports")
assert(Canvas.port(plain, "out", true) == Canvas.header_height + Canvas.port_row / 2 and Canvas.port(plain, "data", false) == Canvas.header_height + Canvas.port_row / 2, "plain cell anchors follow the card header")

-- Edges annotate the source output index and the target input name; each edge
-- ends in an arrowhead whose tip is exactly the target port anchor.
local edges = {
	{ source_cell_id = "inst", target_cell_id = "plain", variable = "g_split_aabbccdd", output_index = 2, input_ref = "data" },
	{ source_cell_id = "plain", target_cell_id = "inst", variable = "data" },
}
local strokes = {}
local c = {
	stroke = function(_, path) table.insert(strokes, path) end,
	circle = function() end,
}
local cells = { instance_cell, plain }
-- Unknown ports are never drawn at the wrong anchor: port() returns nil and
-- the edge is skipped with a diagnostic instead.
assert(Canvas.port(instance_cell, "data", false) == nil, "unknown input port must return nil, not the first port")
assert(Canvas.port(instance_cell, "nope", true) == nil, "unknown output port must return nil")
Canvas.draw_edges(c, cells, edges, 1, 0, 0, "", nil)
-- edge 1 (valid ports): halo + line + arrowhead = 3 strokes; edge 2 targets a
-- nonexistent input port on inst and must be skipped entirely
assert(#strokes == 3, "only the edge with valid ports draws (halo + line + arrowhead), got " .. #strokes)
local arrow1 = strokes[3]
local tip1 = arrow1.points[2]
assert(tip1.x == 0 and tip1.y == Canvas.port(plain, "data", false), "edge 1 arrow tip must be the annotated input_ref port on the target left edge")
print("CANVAS_PORTS_OK")

-- Port dots must share the exact Canvas.port geometry used by edges and
-- hit-testing (single geometry source).
local dots = {}
local pc = { circle = function(_, x, y) table.insert(dots, { x = x, y = y }) end }
Canvas.draw_ports(pc, cells, 2, 10, 20)
local inst_dot = nil
for _, dot in dots do
	if dot.y == 20 + Canvas.port(instance_cell, "0", true) * 2 and dot.x == 10 + Canvas.width * 2 then
		inst_dot = dot
	end
end
assert(inst_dot ~= nil, "output port dot must sit at screen(Canvas.width, Canvas.port(...))")
print("CANVAS_PORTS_GEOMETRY_OK")
