from __future__ import annotations
import ast
import json
import keyword
import re
import uuid
from pathlib import Path
from .groups import (
    GROUP_IN,
    GROUP_OUT,
    GROUP_OUTPUTS_PREFIX,
    GroupSource,
    new_group_source,
)
from .source import GraphError
from .project import atomic_text, position, dimension


class ScopeManager:
    def __init__(self, project):
        self.p = project

    def get(self, scope):
        path = (self.p.root / scope).resolve()
        if not path.is_relative_to(self.p.root) or path.suffix != ".py" or not path.is_file():
            raise GraphError("Invalid group scope")
        return path, GroupSource(path.read_text(), self.p.root)

    def create(self, name, parent=None):
        p = self.p
        p.check_idle()
        p.check_disk()
        if not name.isidentifier() or name.startswith("_"):
            raise GraphError("Invalid group name")
        folder = p.root / "groups"
        folder.mkdir(exist_ok=True)
        (folder / "__init__.py").touch(exist_ok=True)
        stem = f"{name}_{uuid.uuid4().hex[:6]}"
        path = folder / (stem + ".py")
        atomic_text(path, new_group_source(name))
        if parent:
            parent_path, g = self.get(parent)
            prefix = f"# graphimo:node\nfrom groups.{stem} import {name}\n\n"
            lines = g.source.splitlines(keepends=True)
            at = g.fn.lineno - 2
            lines.insert(at, prefix)
            new = GroupSource("".join(lines), p.root)
            ident = new.model.add(name)
            self.save(parent_path, new)
        else:
            p.add_import("groups." + stem, name)
            ident = p.edit("add", {"function": name})["id"]
        return {"scope": str(path.relative_to(p.root)), "instance": ident}

    def create_from_selection(self, name, ids, parent=None):
        """Replace selected root instances with one reusable, ordinary-Python Group.

        The generated Group imports the same marked local functions as the project,
        preserves internal calls, exposes only crossing inputs/outputs, and replaces
        external graph edges with connections to the new Group instance.
        """
        p = self.p
        p.check_idle()
        p.check_disk()
        if parent:
            raise GraphError("Create a Group from a selection in the root scope first.")
        if not isinstance(name, str) or not name.isidentifier() or name.startswith("_"):
            raise GraphError("Invalid group name")
        if not isinstance(ids, list) or len(set(ids)) < 2:
            raise GraphError("Select at least two blocks to create a Group")
        model = p.parse(p.model.source)
        selected = set(ids)
        if not selected <= set(model.instances):
            raise GraphError("The selection contains a block that is no longer in this scope")
        ordered = [ident for ident in model.order() if ident in selected]
        edges = model.edges()
        incoming = [e for e in edges if e["source"] not in selected and e["target"] in selected]
        outgoing = [e for e in edges if e["source"] in selected and e["target"] not in selected]

        # Find the exact marked imports already used by the project. Local node
        # functions are copied into the Group module, so the resulting file is
        # still readable Python and does not depend on Graphimo at runtime.
        tree = ast.parse(model.source)
        source_lines = model.source.splitlines(keepends=True)
        import_lines = {}
        for item in tree.body:
            if not isinstance(item, ast.ImportFrom) or not item.module:
                continue
            first = item.lineno
            marked = first > 1 and source_lines[first - 2].strip().startswith("# graphimo:node")
            if not marked:
                continue
            line = source_lines[first - 2].rstrip("\n") + "\n" + source_lines[first - 1]
            for alias in item.names:
                import_lines[alias.asname or alias.name] = (alias.name, line)
        selected_functions = list(dict.fromkeys(model.instances[i].function for i in ordered))
        definitions = []
        imports = []
        copied = set()
        for function in selected_functions:
            definition = model.definitions[function]
            imported = import_lines.get(function)
            if imported:
                original_name, line = imported
                if definition.kind == "group" and definition.scope:
                    module = ".".join(Path(definition.scope).with_suffix("").parts)
                    line = f"# graphimo:node\nfrom {module} import {definition.entry or original_name}\n"
                imports.append(line.rstrip() + "\n")
            elif definition.imported:
                raise GraphError(f"Cannot preserve the imported source for {function!r}")
            elif function not in copied:
                # Import statements within the function are copied in its source;
                # top-level names remain ordinary Python and are validated by run.
                definitions.append("# graphimo:node\n" + definition.source.rstrip() + "\n")
                copied.add(function)

        unique_imports = list(dict.fromkeys(imports))
        used_names = {p.name for p in model.definitions.values()}
        input_parameters = []
        input_for_edge = {}
        for edge in incoming:
            target = model.instances[edge["target"]]
            port = next(
                (v for v in model.definitions[target.function].inputs if v.name == edge["input"]),
                None,
            )
            base = re.sub(r"\W+", "_", edge["input"]).strip("_") or "input"
            candidate = base
            suffix = 2
            while candidate in used_names or candidate in {x[0] for x in input_parameters}:
                candidate = f"{base}_{suffix}"
                suffix += 1
            input_parameters.append((candidate, port.annotation if port else None))
            input_for_edge[(edge["target"], edge["input"])] = candidate
        output_keys = []
        for edge in outgoing:
            key = (edge["source"], edge["output"])
            if key not in output_keys:
                output_keys.append(key)

        # A Group's public output names describe what the downstream graph
        # consumes. Persist them as a Python comment so the module stays
        # executable and the names survive reloads and project imports.
        output_names = []
        for key in output_keys:
            consumer = next(
                edge for edge in outgoing
                if (edge["source"], edge["output"]) == key
            )
            requested = consumer["input"]
            output_name = re.sub(r"\W+", "_", requested).strip("_") or "value"
            if output_name[0].isdigit():
                output_name = "value_" + output_name
            if keyword.iskeyword(output_name):
                output_name += "_value"
            base = output_name
            suffix = 2
            while output_name in output_names:
                output_name = f"{base}_{suffix}"
                suffix += 1
            output_names.append(output_name)

        stem = f"{name}_{uuid.uuid4().hex[:6]}"
        folder = p.root / "groups"
        folder.mkdir(exist_ok=True)
        (folder / "__init__.py").touch(exist_ok=True)
        group_path = folder / (stem + ".py")
        group_fn = name
        params = ", ".join(
            param + (f": {annotation}" if annotation else "")
            for param, annotation in input_parameters
        )
        body = []
        for ident in ordered:
            node = model.instances[ident]
            bindings = dict(node.bindings)
            for edge in incoming:
                if edge["target"] == ident:
                    bindings[edge["input"]] = input_for_edge[(ident, edge["input"])]
            call = (
                f"{node.variable} = {node.function}("
                + ", ".join(f"{key}={value}" for key, value in bindings.items())
                + ")"
            )
            body.extend([f"    # graphimo:instance {ident}\n", f"    {call}\n"])
        body.append("    pass\n")
        if output_keys:
            returned = []
            for ident, output_index in output_keys:
                returned.append(model.output_expression(ident, output_index))
            return_expr = returned[0] if len(returned) == 1 else "(" + ", ".join(returned) + ")"
        else:
            return_expr = "None"
        group_source = (
            "from __future__ import annotations\n\n"
            + "".join(unique_imports)
            + "".join(definitions)
            + f"\n# graphimo:group\ndef {group_fn}({params}):\n    # graphimo:run\n"
            + "".join(body)
            + "    # graphimo:end\n"
            + f"    return {return_expr}\n"
            + f"\n{GROUP_OUTPUTS_PREFIX}{group_fn} {json.dumps(output_names)}\n"
        )
        GroupSource(group_source, p.root)

        before = p.graph_snapshot()
        # Match the browser's deterministic default layout when users have not
        # manually saved positions yet. Otherwise grouping fresh blocks would
        # incorrectly place the new card at the generic (80, 80) fallback.
        default_positions = {}
        depths = {}
        rows = {}
        dependencies = model.deps()
        for ident in model.order():
            depth = max((depths[source] + 1 for source in dependencies[ident]), default=0)
            row = rows.get(depth, 0)
            rows[depth] = row + 1
            depths[ident] = depth
            default_positions[ident] = {"x": depth * 325, "y": row * 275}
        old_layout = {
            ident: p.layout.get(ident) or default_positions.get(ident, {"x": 80, "y": 80})
            for ident in selected
        }
        x = min(item["x"] for item in old_layout.values())
        y = min(item["y"] for item in old_layout.values())
        try:
            atomic_text(group_path, group_source)
            lines = model.source.splitlines(keepends=True)
            insert_at = model.guard.lineno - 1
            lines.insert(insert_at, f"# graphimo:node\nfrom groups.{stem} import {group_fn}\n\n")
            updated = p.parse("".join(lines))
            new_id = updated.add(group_fn)
            # Existing edge inputs become the new Group's explicit input bindings.
            for edge in incoming:
                updated.instances[new_id].bindings[
                    input_for_edge[(edge["target"], edge["input"])]
                ] = updated.output_expression(edge["source"], edge["output"])
            # External consumers now read the matching Group output.
            output_index = {key: index for index, key in enumerate(output_keys)}
            for edge in outgoing:
                expr = updated.output_expression(
                    new_id, output_index[(edge["source"], edge["output"])]
                )
                updated.instances[edge["target"]].bindings[edge["input"]] = expr
            for ident in selected:
                updated.delete(ident)
            updated.validate()
            p.commit(p.parse(updated.render()))
            for ident in selected:
                p.layout.pop(ident, None)
            p.layout[new_id] = {"x": x, "y": y}
            p.persist("layout.json", p.layout)
            p.record_edit(before)
        except Exception:
            group_path.unlink(missing_ok=True)
            p.reload()
            raise
        return {
            "scope": str(group_path.relative_to(p.root)),
            "instance": new_id,
            "grouped": ordered,
            "inputs": [v[0] for v in input_parameters],
            "outputs": len(output_keys),
        }

    def save(self, path, g):
        source = g.render()
        GroupSource(source, self.p.root)
        previous = path.read_text()
        atomic_text(path, source)
        try:
            self.p.commit(self.p.parse(self.p.path.read_text()), save=False)
            self.p.clear_kernel()
            self.p.invalidate(self.p.state)
        except Exception:
            atomic_text(path, previous)
            self.p.commit(self.p.parse(self.p.path.read_text()), save=False)
            self.p.clear_kernel()
            raise

    def view(self, scope, owner=None):
        path, g = self.get(scope)
        layouts = self.p.read_json("group_layout.json", {})
        root = self.p.view()
        # Owner is the outer root instance. Nested groups are addressed by call-site path.
        owner_parts = (owner or "").split("/")
        runtime = self.p.state.get(owner_parts[0], {}).get("inner", {})
        group_inputs = self.p.state.get(owner_parts[0], {}).get("group_inputs", [])
        for index, part in enumerate(owner_parts[1:], start=1):
            group_runtime = runtime.get(part, {})
            if index == len(owner_parts) - 1:
                group_inputs = group_runtime.get("input_ports", [])
            runtime = group_runtime.get("inner", {})
        return {
            **g.view(layouts.get(scope, {}), runtime, group_inputs),
            "scope": scope,
            "owner": owner,
            "viewport_id": root.get("viewport_id"),
            "busy": root["busy"],
            "notice": root["notice"],
            "logs": root["logs"],
            "revision": root["revision"],
            "widgets": root.get("widgets", {}),
            "can_undo": bool(self.p.edit_undo),
            "can_redo": bool(self.p.edit_redo),
        }

    def edit(self, scope, op, data):
        p = self.p
        p.check_idle()
        p.check_disk()
        if op in ("undo", "redo"):
            return p.move_edit_history(op)
        before = p.graph_snapshot()
        path, g = self.get(scope)
        if op == "fork":
            instance = g.model.instances.get(data.get("id"))
            definition = g.model.definitions.get(instance.function) if instance else None
            updated, function, source_path = p.copy_imported_instance(g.model, data.get("id"))
            g.model = updated
            prefix = g.prefix.splitlines(keepends=True)
            group_marker = next(
                (index for index, line in enumerate(prefix) if line.strip() == "# graphimo:group"),
                None,
            )
            if group_marker is None:
                (p.root / source_path).unlink(missing_ok=True)
                raise GraphError("Could not preserve the Group entry marker while copying this block")
            prefix[group_marker:group_marker] = [
                "# graphimo:node\n",
                f"from {'.'.join(Path(source_path).with_suffix('').parts)} import {definition.entry} as {function}\n",
                "\n",
            ]
            g.prefix = "".join(prefix)
            try:
                self.save(path, g)
            except Exception:
                (p.root / source_path).unlink(missing_ok=True)
                raise
            p.record_edit(before)
            return {"id": data["id"], "function": function, "source_path": source_path}
        if op == "function":
            name = data.get("name")
            definition = g.model.definitions.get(name)
            if definition and definition.imported:
                ident = data.get("instance_id")
                instance = g.model.instances.get(ident)
                if not instance or instance.function != name:
                    raise GraphError("The selected block no longer matches this imported function")
                if not definition.editable_copy:
                    raise GraphError("Create a project-local copy before editing this imported block")
                try:
                    p.save_imported_copy(g.model, ident, data.get("source"))
                    self.save(path, g)
                except Exception:
                    p.restore_graph_snapshot(before)
                    raise
                p.record_edit(before)
                return {"name": name}
        if op == "add":
            x, y = position(data.get("x", 80), data.get("y", 80))
        new = g.edit(op, data)
        self.save(path, new)
        result = getattr(new, "result", {})
        if op == "add":
            self.layout(scope, result["id"], x, y)
        p.record_edit(before)
        return result

    def layout(self, scope, ident, x, y, width=None, height=None):
        _, g = self.get(scope)
        if ident not in g.model.instances and ident not in (GROUP_IN, GROUP_OUT):
            raise GraphError("Invalid group position")
        x, y = position(x, y)
        values = self.p.read_json("group_layout.json", {})
        previous = values.setdefault(scope, {}).get(ident, {})
        item = {"x": x, "y": y}
        if width is not None:
            item["width"] = dimension(width, "width", 260, 1600)
        elif "width" in previous:
            item["width"] = previous["width"]
        if height is not None:
            item["height"] = dimension(height, "height", 150, 1600)
        elif "height" in previous:
            item["height"] = previous["height"]
        values[scope][ident] = item
        self.p.persist("group_layout.json", values)
