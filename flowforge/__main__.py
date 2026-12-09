"""CLI: flowforge run FLOW.json | flowforge validate FLOW.json"""

import argparse
import json
import sys
import urllib.request

from .engine import Engine
from .report import render_text
from .spec import SpecError, load_spec


def _post_webhook(url, payload):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            resp.read()
    except OSError as exc:
        print(f"warning: webhook delivery failed: {exc}", file=sys.stderr)


def _cmd_validate(args):
    try:
        spec = load_spec(args.spec)
    except (OSError, SpecError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"flow {spec.name!r}: {len(spec.tasks)} task(s), valid")
    return 0


def _cmd_run(args):
    try:
        spec = load_spec(args.spec)
    except (OSError, SpecError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    def on_event(event):
        if args.json:
            return
        label = event.task or event.detail
        print(f"[{event.kind}] {label} {event.detail}".rstrip(), flush=True)

    result = Engine(spec, workers=args.workers, dry_run=args.dry_run,
                    on_event=on_event).run()
    if args.webhook:
        _post_webhook(args.webhook, result.to_dict())
    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
    else:
        print(render_text(result), end="")
    return 0 if result.status in ("success", "dry-run") else 1


def build_parser():
    p = argparse.ArgumentParser(prog="flowforge", description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)

    r = sub.add_parser("run", help="run a flow file")
    r.add_argument("spec")
    r.add_argument("--workers", type=int, default=4)
    r.add_argument("--dry-run", action="store_true", help="list the plan without executing")
    r.add_argument("--json", action="store_true", help="print the result as JSON")
    r.add_argument("--webhook", default=None, help="POST the result JSON to this URL afterwards")
    r.set_defaults(func=_cmd_run)

    v = sub.add_parser("validate", help="check a flow file without running it")
    v.add_argument("spec")
    v.set_defaults(func=_cmd_validate)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
