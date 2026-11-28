# graphimo-stdlib

Standard-library MetaBlock addons for Graphimo. Three dialects, zero heavy
dependencies (Python stdlib only), each proving the MetaBlock SDK is generic —
none of them knows anything about PyTorch.

| Dialect | What it does | Materialized cell exposes |
|---|---|---|
| `stdlib.shell` | Runs a local shell command in the notebook kernel | `shell_result` (`returncode` / `stdout` / `stderr`) |
| `remote.ssh` | Runs a command on a remote host through the `ssh` CLI (BatchMode) | `ssh_result` (same shape) |
| `stdlib.http` | Performs an HTTP request via `urllib` | `http_result` (`status` / `body` / `headers`) |

Each dialect declares its parameters and actions as a declarative UI
(`projection.ui.panels`), so the Zeron plugin renders fields and buttons
without any dialect-specific code:

- **Save** (`fields.save`) persists the parameters into the MetaBlock sidecar.
- **Preview code** (`code.preview`) shows the exact Python cell that
  materialization will insert.
- Dialect actions: **Run now** (`shell.run`), **Test connection** (`ssh.ping`),
  **Fetch now** (`http.fetch`) — executed service-side with tight timeouts and
  bounded output, so the UI stays responsive.

Materializing a MetaBlock inserts (or replaces) one notebook cell whose source
is generated from the parameters; the cell assigns the dialect's `result_name`
so downstream cells can wire to it.

## Development

```sh
python3 -m pip install -e addons/stdlib --no-deps
python3 -m pytest addons/stdlib/tests -q
```
