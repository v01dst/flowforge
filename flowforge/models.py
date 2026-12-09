"""Data types shared across FlowForge: events and results."""

from dataclasses import dataclass, field
from datetime import datetime, timezone


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Event:
    kind: str        # flow_started|task_started|task_succeeded|task_failed|task_retried|task_skipped|flow_finished
    task: str = ""
    detail: str = ""
    attempt: int = 0
    ts: str = field(default_factory=now_iso)


@dataclass
class TaskResult:
    name: str
    status: str                 # success | failed | skipped | dry-run
    exit_code: object = None    # int or None
    attempts: int = 0
    duration: float = 0.0
    output_tail: str = ""
    error: object = None        # str or None

    def to_dict(self):
        return {
            "name": self.name, "status": self.status, "exit_code": self.exit_code,
            "attempts": self.attempts, "duration": round(self.duration, 3),
            "output_tail": self.output_tail, "error": self.error,
        }


@dataclass
class FlowResult:
    flow: str
    status: str                 # success | failed | dry-run
    tasks: list = field(default_factory=list)   # list[TaskResult], spec order
    duration: float = 0.0

    def by_name(self):
        return {t.name: t for t in self.tasks}

    def to_dict(self):
        return {
            "flow": self.flow, "status": self.status,
            "duration": round(self.duration, 3),
            "tasks": [t.to_dict() for t in self.tasks],
        }
