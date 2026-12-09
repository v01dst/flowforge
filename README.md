# FlowForge

A DAG workflow engine in pure Python (stdlib only): declare tasks and their
dependencies in a JSON flow file, then run them with retries, timeouts,
bounded parallelism and failure propagation.

```json
{
  "name": "build-and-ship",
  "env": {"PYTHONUNBUFFERED": "1"},
  "tasks": [
    {"name": "compile", "run": ["python", "build.py"], "produces": ["dist/app.bin"]},
    {"name": "test", "depends_on": ["compile"], "run": "pytest -q",
     "retries": 1, "timeout": 300},
    {"name": "package", "depends_on": ["test"], "run": ["python", "pack.py"]},
    {"name": "publish", "depends_on": ["package"], "run": ["python", "ship.py"],
     "ignore_failure": false}
  ]
}
```

```bash
flowforge validate build.json
flowforge run build.json --workers 4
flowforge run build.json --dry-run
flowforge run build.json --json --webhook https://hooks.example.com/flowforge
```

## Semantics

- **Dependencies** (`depends_on`): a task runs only after its dependencies
  succeed (or fail with `ignore_failure: true`).
- **Failure propagation**: when a task fails, its dependents are *skipped*
  (transitively); independent branches keep running.
- **Retries**: `retries: N` re-runs a failed task up to N extra times with
  exponential backoff (`retry_delay` seconds, doubling each attempt).
- **Timeout**: `timeout` (seconds) kills a hung attempt and counts as a failure.
- **`produces`**: files that must exist after the task exits 0 — verified
  paths are relative to the flow working directory. Missing files fail the task.
- **Environment**: `os.environ` ← flow-level `env` ← task-level `env`.
- **Working directory**: the flow file's folder by default, or the spec's
  `cwd` (relative paths resolve against the spec file).
- **Commands**: a list runs directly (no shell); a string runs through a shell.
- **Parallelism**: independent ready tasks run concurrently up to `--workers`.
- **Events**: `flow_started`, `task_started`, `task_succeeded`, `task_failed`,
  `task_retried`, `task_skipped`, `flow_finished` — via the library
  `on_event` callback or CLI prints; `--webhook` POSTs the final result JSON.

Validation rejects duplicate names, unknown/self dependencies, missing `run`,
and dependency cycles (reported as `a -> b -> a`).

## Library

```python
from flowforge import load_spec, Engine, render_text

spec = load_spec("build.json")
result = Engine(spec, workers=4, on_event=lambda e: print(e.kind, e.task)).run()
print(render_text(result))
result.to_dict()   # JSON-serializable: per-task status, attempts, durations, output tails
```

Exit codes: `0` success/dry-run, `1` flow failed, `2` invalid spec or file error.

## Tests

```bash
python -m unittest discover -s tests -v
```

## License

MIT — see `LICENSE`.
