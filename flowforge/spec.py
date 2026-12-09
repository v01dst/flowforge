"""Flow specification: parsing and validation of JSON flow files."""

import json
from dataclasses import dataclass, field
from pathlib import Path


class SpecError(ValueError):
    pass


@dataclass
class Task:
    name: str
    run: object                       # str (shell) or list[str] (exec)
    depends_on: list = field(default_factory=list)
    retries: int = 0
    retry_delay: float = 1.0
    timeout: object = None            # seconds or None
    env: dict = field(default_factory=dict)
    ignore_failure: bool = False
    produces: list = field(default_factory=list)
    cwd: object = None                # per-task working directory or None


@dataclass
class FlowSpec:
    name: str
    tasks: list
    env: dict = field(default_factory=dict)
    cwd: object = None                # resolved absolute Path or None
    source: object = None             # Path the spec was loaded from, if any

    def task_by_name(self):
        return {t.name: t for t in self.tasks}


def _as_str_list(value, field_name, task_name):
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return list(value)
    raise SpecError(f"task {task_name!r}: {field_name} must be a string or list of strings")


def _parse_task(raw, index):
    if not isinstance(raw, dict):
        raise SpecError(f"task #{index + 1} must be an object")
    name = raw.get("name")
    if not name or not isinstance(name, str):
        raise SpecError(f"task #{index + 1} is missing a string 'name'")
    run = raw.get("run")
    if run is None or run == "" or run == []:
        raise SpecError(f"task {name!r} is missing 'run'")
    if not isinstance(run, str) and not (
            isinstance(run, list) and run and all(isinstance(v, str) for v in run)):
        raise SpecError(f"task {name!r}: 'run' must be a string or a non-empty list of strings")
    retries = raw.get("retries", 0)
    if not isinstance(retries, int) or isinstance(retries, bool) or retries < 0:
        raise SpecError(f"task {name!r}: 'retries' must be a non-negative integer")
    timeout = raw.get("timeout")
    if timeout is not None and (not isinstance(timeout, (int, float)) or timeout <= 0):
        raise SpecError(f"task {name!r}: 'timeout' must be a positive number of seconds")
    env = raw.get("env") or {}
    if not isinstance(env, dict):
        raise SpecError(f"task {name!r}: 'env' must be an object")
    return Task(
        name=name, run=run,
        depends_on=_as_str_list(raw.get("depends_on"), "depends_on", name),
        retries=retries, retry_delay=float(raw.get("retry_delay", 1.0)),
        timeout=timeout, env={str(k): str(v) for k, v in env.items()},
        ignore_failure=bool(raw.get("ignore_failure", False)),
        produces=_as_str_list(raw.get("produces"), "produces", name),
        cwd=raw.get("cwd"),
    )


def validate(spec):
    """Raise SpecError on any structural problem; return spec unchanged."""
    names = [t.name for t in spec.tasks]
    seen, dupes = set(), set()
    for n in names:
        (dupes if n in seen else seen).add(n)
    if dupes:
        raise SpecError(f"duplicate task name(s): {sorted(dupes)}")
    known = set(names)
    for task in spec.tasks:
        for dep in task.depends_on:
            if dep == task.name:
                raise SpecError(f"task {task.name!r} depends on itself")
            if dep not in known:
                raise SpecError(f"task {task.name!r} depends on unknown task {dep!r}")
    cycle = _find_cycle(spec)
    if cycle:
        raise SpecError("dependency cycle detected: " + " -> ".join(cycle))
    return spec


def _find_cycle(spec):
    by_name = spec.task_by_name()
    WHITE, GREY, BLACK = 0, 1, 2
    color = {name: WHITE for name in by_name}
    path = []

    def visit(name):
        color[name] = GREY
        path.append(name)
        for dep in by_name[name].depends_on:
            if dep not in color:
                continue
            if color[dep] == GREY:
                return path[path.index(dep):] + [dep]
            if color[dep] == WHITE:
                found = visit(dep)
                if found:
                    return found
        path.pop()
        color[name] = BLACK
        return None

    for name in by_name:
        if color[name] == WHITE:
            found = visit(name)
            if found:
                return found
    return None


def parse_spec(data, base_dir=None, source=None):
    if not isinstance(data, dict):
        raise SpecError("flow spec must be a JSON object")
    name = data.get("name") or "flow"
    raw_tasks = data.get("tasks")
    if not isinstance(raw_tasks, list) or not raw_tasks:
        raise SpecError("flow spec needs a non-empty 'tasks' list")
    env = data.get("env") or {}
    if not isinstance(env, dict):
        raise SpecError("'env' must be an object")
    cwd = data.get("cwd")
    resolved_cwd = None
    if cwd:
        cwd_path = Path(cwd)
        resolved_cwd = cwd_path if cwd_path.is_absolute() else (
            (Path(base_dir) / cwd_path) if base_dir else cwd_path)
    elif base_dir:
        resolved_cwd = Path(base_dir)
    spec = FlowSpec(
        name=str(name),
        tasks=[_parse_task(raw, i) for i, raw in enumerate(raw_tasks)],
        env={str(k): str(v) for k, v in env.items()},
        cwd=resolved_cwd, source=source)
    return validate(spec)


def load_spec(source):
    """Load a spec from a path (JSON file)."""
    path = Path(source)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SpecError(f"{path}: invalid JSON: {exc}") from exc
    return parse_spec(data, base_dir=path.resolve().parent, source=path)
