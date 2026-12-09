"""The flow engine: DAG scheduling with retries, timeouts and parallelism."""

import os
import subprocess
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

from .models import Event, FlowResult, TaskResult

TERMINAL = ("success", "failed", "skipped", "dry-run")


class Engine:
    def __init__(self, spec, workers=4, dry_run=False, on_event=None, cwd=None,
                 output_tail=2000):
        self.spec = spec
        self.workers = max(1, int(workers))
        self.dry_run = dry_run
        self.on_event = on_event
        self.cwd = Path(cwd) if cwd else (Path(spec.cwd) if spec.cwd else Path.cwd())
        self.output_tail = output_tail

    def _emit(self, event):
        if self.on_event:
            self.on_event(event)

    # -- scheduling ---------------------------------------------------------

    def run(self):
        started = time.monotonic()
        self._emit(Event("flow_started", detail=self.spec.name))
        by_name = self.spec.task_by_name()
        results = {}   # name -> TaskResult (terminal only)
        if self.dry_run:
            for task in self.spec.tasks:
                results[task.name] = TaskResult(task.name, "dry-run")
                self._emit(Event("task_skipped", task.name, "dry-run"))
            return self._finish(results, started, "dry-run")

        def satisfied(dep):
            r = results.get(dep)
            return r is not None and (r.status == "success" or
                                      (r.status == "failed" and by_name[dep].ignore_failure))

        def blocked(task):
            for dep in task.depends_on:
                r = results.get(dep)
                if r is not None and (r.status == "skipped" or
                                      (r.status == "failed" and not by_name[dep].ignore_failure)):
                    return True
            return False

        pending = {t.name for t in self.spec.tasks}
        running = {}   # future -> Task
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            while pending or running:
                # 1. propagate skips to a fixpoint
                changed = True
                while changed:
                    changed = False
                    for name in list(pending):
                        if blocked(by_name[name]):
                            results[name] = TaskResult(name, "skipped", error="dependency failed")
                            self._emit(Event("task_skipped", name, "dependency failed"))
                            pending.discard(name)
                            changed = True
                # 2. submit every ready task
                for name in sorted(pending):
                    task = by_name[name]
                    if all(satisfied(d) for d in task.depends_on):
                        pending.discard(name)
                        running[pool.submit(self._execute, task)] = task
                # 3. wait for at least one completion
                if running:
                    done, _ = wait(running.keys(), return_when=FIRST_COMPLETED)
                    for future in done:
                        task = running.pop(future)
                        results[task.name] = future.result()
                elif pending:
                    # Nothing running but tasks remain: unreachable after
                    # validation; skip them instead of hanging.
                    for name in list(pending):
                        results[name] = TaskResult(name, "skipped", error="unreachable")
                        self._emit(Event("task_skipped", name, "unreachable"))
                    pending.clear()
        return self._finish(results, started, self._flow_status(results))

    def _flow_status(self, results):
        for name, result in results.items():
            if result.status == "failed":
                task = self.spec.task_by_name()[name]
                if not task.ignore_failure:
                    return "failed"
            if result.status == "skipped":
                return "failed"
        return "success"

    def _finish(self, results, started, status):
        ordered = [results[t.name] for t in self.spec.tasks]
        duration = time.monotonic() - started
        self._emit(Event("flow_finished", detail=f"{status} in {duration:.1f}s"))
        return FlowResult(self.spec.name, status, ordered, duration)

    # -- execution ------------------------------------------------------------

    def _execute(self, task):
        result = TaskResult(task.name, "failed")
        max_attempts = task.retries + 1
        for attempt in range(1, max_attempts + 1):
            result.attempts = attempt
            self._emit(Event("task_started", task.name, f"attempt {attempt}", attempt))
            attempt_start = time.monotonic()
            exit_code, output, error = self._run_once(task)
            result.duration += time.monotonic() - attempt_start
            result.exit_code = exit_code
            result.output_tail = (output or "")[-self.output_tail:]
            if error is None and exit_code == 0:
                task_cwd = self._task_cwd(task)
                missing = [p for p in task.produces if not (task_cwd / p).exists()]
                if missing:
                    error = "missing produced file(s): " + ", ".join(missing)
                else:
                    result.status = "success"
                    result.error = None
                    self._emit(Event("task_succeeded", task.name,
                                     f"attempt {attempt}", attempt))
                    return result
            result.error = error or f"exit code {exit_code}"
            if attempt < max_attempts:
                delay = task.retry_delay * (2 ** (attempt - 1))
                self._emit(Event("task_retried", task.name,
                                 f"{result.error}; retry in {delay:g}s", attempt))
                if delay > 0:
                    time.sleep(delay)
            else:
                self._emit(Event("task_failed", task.name, result.error, attempt))
        return result

    def _task_cwd(self, task):
        if not task.cwd:
            return self.cwd
        path = Path(task.cwd)
        return path if path.is_absolute() else self.cwd / path

    def _run_once(self, task):
        task_cwd = self._task_cwd(task)
        env = dict(os.environ)
        env.update(self.spec.env)
        env.update(task.env)
        try:
            if isinstance(task.run, str):
                proc = subprocess.run(task.run, shell=True, cwd=str(task_cwd), env=env,
                                      capture_output=True, text=True, errors="replace",
                                      timeout=task.timeout)
            else:
                proc = subprocess.run(task.run, cwd=str(task_cwd), env=env,
                                      capture_output=True, text=True, errors="replace",
                                      timeout=task.timeout)
            return proc.returncode, (proc.stdout or "") + (proc.stderr or ""), None
        except subprocess.TimeoutExpired as exc:
            output = exc.output or ""
            if isinstance(output, bytes):
                output = output.decode("utf-8", errors="replace")
            return None, output, f"timed out after {task.timeout:g}s"
        except OSError as exc:
            return None, "", f"could not start process: {exc}"


def run_flow(spec, **kwargs):
    return Engine(spec, **kwargs).run()
