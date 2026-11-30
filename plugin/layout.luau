-- Layout persistence is delegated to a local Python one-liner so the state
-- lives beside the marimo notebook, never in the executable notebook itself.
local Layout = {}

local function run(zeron, args, timeout, done)
	local ok, request = pcall(function()
		return zeron.run("python3", args, { timeout = timeout })
	end)
	if not ok then done(nil, tostring(request)); return end
	if request == nil then
		done(nil, "Zeron did not start python3. Check Graphimo's commands permission in Settings → Plugins.")
		return
	end
	request:after(function(result) done(result, nil) end, function(err) done(nil, tostring(err)) end)
end

function Layout.load(zeron, notebook_path, done)
	local code = table.concat({
		"import fcntl, json, pathlib, sys",
		"notebook = pathlib.Path(sys.argv[1]).expanduser()",
		"if not notebook.is_absolute() or notebook.suffix != '.py' or not notebook.is_file(): print('{}'); raise SystemExit(0)",
		"notebook = notebook.resolve(); path = notebook.parent / '.graphimo.json'",
		"lock = open(str(path) + '.lock', 'a'); fcntl.flock(lock.fileno(), fcntl.LOCK_SH)",
		"try:",
		" data = json.loads(path.read_text(encoding='utf-8'))",
		"except (OSError, ValueError): data = {}",
		"items = data.get('notebooks', {}).get(str(notebook), {}).get('cells', {})",
		"print(json.dumps(items if isinstance(items, dict) else {}))",
	}, "\n")
	run(zeron, { "-c", code, notebook_path }, 10, function(result, err)
		if err then done({}, err); return end
		local ok, value = pcall(ui.json.decode, result.stdout or "{}")
		done(if ok and type(value) == "table" then value else {}, nil)
	end)
end

function Layout.save(zeron, notebook_path, cells, done)
	local allowed = { x = true, y = true, collapsed = true, width = true, height = true, group = true, title = true }
	local clean = {}
	for cell_id, state in cells do
		local entry = {}
		for key, value in state do if allowed[key] then entry[key] = value end end
		clean[cell_id] = entry
	end
	local code = table.concat({
		"import json, os, pathlib, sys, tempfile",
		"notebook = pathlib.Path(sys.argv[1]).expanduser()",
		"if not notebook.is_absolute() or notebook.suffix != '.py' or not notebook.is_file(): raise SystemExit('Local notebook path unavailable; layout was not written')",
		"notebook = notebook.resolve(); path = notebook.parent / '.graphimo.json'; cells = json.loads(sys.argv[2])",
		"lock = open(str(path) + '.lock', 'a+b')",
		"if os.name == 'nt':",
		" import msvcrt; lock.seek(0, 2); lock.write(b'0') if lock.tell() == 0 else None; lock.flush(); lock.seek(0); msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)",
		"else:",
		" import fcntl; fcntl.flock(lock.fileno(), fcntl.LOCK_EX)",
		"try:",
		" data = json.loads(path.read_text(encoding='utf-8'))",
		" if data.get('version') != 1 or not isinstance(data.get('notebooks'), dict): data = {'version': 1, 'notebooks': {}}",
		"except (OSError, ValueError): data = {'version': 1, 'notebooks': {}}",
		"data['notebooks'][str(notebook)] = {'cells': cells}",
		"path.parent.mkdir(parents=True, exist_ok=True)",
		"fd, temp = tempfile.mkstemp(prefix='.' + path.name + '.', dir=path.parent, text=True)",
		"with os.fdopen(fd, 'w', encoding='utf-8') as stream: json.dump(data, stream, indent=2, sort_keys=True); stream.write('\\n')",
		"os.replace(temp, path)",
	}, "\n")
	run(zeron, { "-c", code, notebook_path, ui.json.encode(clean) }, 10, function(_, err)
		if done then done(err == nil, err) end
	end)
end

-- Camera state shares the project+scope key used by Graphimo Core's layout
-- table, but is kept in its own top-level object so legacy notebook layout
-- writes cannot overwrite it.
function Layout.load_camera(zeron, notebook_path, scope_id, done)
	local code = table.concat({
		"import hashlib, json, math, os, pathlib, sys",
		"notebook = pathlib.Path(sys.argv[1]).expanduser()",
		"if not notebook.is_absolute() or notebook.suffix != '.py' or not notebook.is_file(): print('null'); raise SystemExit(0)",
		"notebook = notebook.resolve(); path = notebook.parent / '.graphimo.json'",
		"lock = open(str(path) + '.lock', 'a+b')",
		"if os.name == 'nt':",
		" import msvcrt; lock.seek(0, 2); lock.write(b'0') if lock.tell() == 0 else None; lock.flush(); lock.seek(0); msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)",
		"else:",
		" import fcntl; fcntl.flock(lock.fileno(), fcntl.LOCK_SH)",
		"scope_id = sys.argv[2]",
		"if not scope_id or len(scope_id) > 128 or any(ch not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for ch in scope_id): print('null'); raise SystemExit(0)",
		"project_key = 'project_' + hashlib.sha256(str(notebook).encode('utf-8')).hexdigest()[:20] + '_' + scope_id",
		"try: data = json.loads(path.read_text(encoding='utf-8'))",
		"except (OSError, ValueError): data = {}",
		"camera = data.get('camera', {}).get(project_key) if isinstance(data, dict) and isinstance(data.get('camera', {}), dict) else None",
		"valid = isinstance(camera, dict) and all(type(camera.get(key)) in (int, float) and math.isfinite(camera[key]) for key in ('x', 'y', 'zoom')) and 0.35 <= camera['zoom'] <= 2",
		"print(json.dumps({key: camera[key] for key in ('x', 'y', 'zoom')} if valid else None))",
	}, "\n")
	run(zeron, { "-c", code, notebook_path, scope_id }, 10, function(result, err)
		if err then done(nil, err); return end
		local ok, value = pcall(ui.json.decode, result.stdout or "null")
		if not ok or type(value) ~= "table" then done(nil, nil); return end
		done(value, nil)
	end)
end

function Layout.save_camera(zeron, notebook_path, scope_id, camera, done)
	if type(camera) ~= "table" then
		if done then done(false, "camera must be an object") end
		return
	end
	local x, y, zoom = tonumber(camera.x), tonumber(camera.y), tonumber(camera.zoom)
	if not x or not y or not zoom or x ~= x or y ~= y or zoom ~= zoom or math.abs(x) == math.huge or math.abs(y) == math.huge or zoom == math.huge or zoom < 0.35 or zoom > 2 then
		if done then done(false, "camera requires finite x/y and zoom between 0.35 and 2") end
		return
	end
	local clean = { x = x, y = y, zoom = zoom }
	local code = table.concat({
		"import hashlib, json, math, os, pathlib, sys, tempfile",
		"notebook = pathlib.Path(sys.argv[1]).expanduser()",
		"if not notebook.is_absolute() or notebook.suffix != '.py' or not notebook.is_file(): raise SystemExit('Local notebook path unavailable; camera was not written')",
		"notebook = notebook.resolve(); path = notebook.parent / '.graphimo.json'; scope_id = sys.argv[2]; camera = json.loads(sys.argv[3])",
		"lock = open(str(path) + '.lock', 'a+b')",
		"if os.name == 'nt':",
		" import msvcrt; lock.seek(0, 2); lock.write(b'0') if lock.tell() == 0 else None; lock.flush(); lock.seek(0); msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)",
		"else:",
		" import fcntl; fcntl.flock(lock.fileno(), fcntl.LOCK_EX)",
		"if not scope_id or len(scope_id) > 128 or any(ch not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for ch in scope_id): raise SystemExit('Invalid layout scope ID')",
		"if not isinstance(camera, dict) or any(type(camera.get(key)) not in (int, float) or not math.isfinite(camera[key]) for key in ('x', 'y', 'zoom')) or not 0.35 <= camera['zoom'] <= 2: raise SystemExit('Invalid camera state')",
		"try:",
		" data = json.loads(path.read_text(encoding='utf-8'))",
		" if not isinstance(data, dict): data = {}",
		"except (OSError, ValueError): data = {}",
		"camera_root = data.get('camera', {})",
		"if not isinstance(camera_root, dict): camera_root = {}",
		"project_key = 'project_' + hashlib.sha256(str(notebook).encode('utf-8')).hexdigest()[:20] + '_' + scope_id",
		"camera_root[project_key] = {key: camera[key] for key in ('x', 'y', 'zoom')}",
		"data['camera'] = camera_root; data.setdefault('format', 1); data.setdefault('version', 1)",
		"path.parent.mkdir(parents=True, exist_ok=True)",
		"fd, temp = tempfile.mkstemp(prefix='.' + path.name + '.', dir=path.parent, text=True)",
		"with os.fdopen(fd, 'w', encoding='utf-8') as stream: json.dump(data, stream, indent=2, sort_keys=True); stream.write('\\n')",
		"os.replace(temp, path)",
	}, "\n")
	run(zeron, { "-c", code, notebook_path, scope_id, ui.json.encode(clean) }, 10, function(_, err)
		if done then done(err == nil, err) end
	end)
end

return Layout
