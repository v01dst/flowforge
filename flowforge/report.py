"""Human-readable rendering of a FlowResult."""

_SYMBOLS = {"success": "ok  ", "failed": "FAIL", "skipped": "SKIP", "dry-run": "DRY "}


def render_text(result):
    lines = []
    for task in result.tasks:
        symbol = _SYMBOLS.get(task.status, "?   ")
        extra = ""
        if task.attempts > 1:
            extra += f" attempts={task.attempts}"
        if task.error:
            extra += f" ({task.error})"
        lines.append(f"[{symbol}] {task.name}  {task.duration:.1f}s{extra}")
    ok = sum(1 for t in result.tasks if t.status == "success")
    lines.append(
        f"flow {result.flow!r}: {result.status} "
        f"({ok}/{len(result.tasks)} succeeded, {result.duration:.1f}s)")
    return "\n".join(lines) + "\n"
