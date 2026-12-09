import sys
import tempfile
import unittest
from pathlib import Path

from flowforge import Engine, SpecError, parse_spec, render_text

PY = sys.executable


def script(code):
    return [PY, "-c", code]


class TestEngine(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def run_spec(self, data, **kwargs):
        spec = parse_spec(data, base_dir=self.dir)
        return Engine(spec, cwd=self.dir, **kwargs).run()

    def test_linear_chain_order_and_files(self):
        result = self.run_spec({"name": "chain", "tasks": [
            {"name": "one", "run": script("open('a.txt','w').write('A')")},
            {"name": "two", "depends_on": ["one"],
             "run": script("open('b.txt','w').write(open('a.txt').read() + 'B')")},
        ]})
        self.assertEqual(result.status, "success")
        self.assertEqual((self.dir / "b.txt").read_text(), "AB")

    def test_diamond_all_run(self):
        result = self.run_spec({"name": "diamond", "tasks": [
            {"name": "a", "run": script("open('a','w').write('a')")},
            {"name": "b", "depends_on": ["a"], "run": script("open('b','w').write('b')")},
            {"name": "c", "depends_on": ["a"], "run": script("open('c','w').write('c')")},
            {"name": "d", "depends_on": ["b", "c"], "run": script("open('d','w').write('d')")},
        ]})
        self.assertEqual(result.status, "success")
        self.assertTrue((self.dir / "d").exists())

    def test_failure_skips_dependents_but_not_independents(self):
        result = self.run_spec({"name": "boom", "tasks": [
            {"name": "bad", "run": script("import sys; sys.exit(3)")},
            {"name": "child", "depends_on": ["bad"], "run": script("open('child','w')")},
            {"name": "free", "run": script("open('free','w')")},
        ]})
        by = result.by_name()
        self.assertEqual(result.status, "failed")
        self.assertEqual(by["bad"].status, "failed")
        self.assertEqual(by["bad"].exit_code, 3)
        self.assertEqual(by["child"].status, "skipped")
        self.assertEqual(by["free"].status, "success")
        self.assertFalse((self.dir / "child").exists())

    def test_ignore_failure_lets_dependents_run_and_flow_succeeds(self):
        result = self.run_spec({"name": "soft", "tasks": [
            {"name": "bad", "run": script("import sys; sys.exit(1)"), "ignore_failure": True},
            {"name": "child", "depends_on": ["bad"], "run": script("open('child','w')")},
        ]})
        self.assertEqual(result.status, "success")
        self.assertEqual(result.by_name()["child"].status, "success")

    def test_retries_until_success(self):
        counter = self.dir / "count.txt"
        counter.write_text("0")
        code = (
            "p='count.txt'; n=int(open(p).read())+1; open(p,'w').write(str(n));"
            "import sys; sys.exit(0 if n>=3 else 1)"
        )
        result = self.run_spec({"name": "flaky", "tasks": [
            {"name": "flaky", "run": script(code), "retries": 5, "retry_delay": 0},
        ]})
        task = result.by_name()["flaky"]
        self.assertEqual(task.status, "success")
        self.assertEqual(task.attempts, 3)

    def test_timeout_fails_fast(self):
        result = self.run_spec({"name": "slow", "tasks": [
            {"name": "slow", "run": script("import time; time.sleep(10)"), "timeout": 0.2},
        ]})
        task = result.by_name()["slow"]
        self.assertEqual(task.status, "failed")
        self.assertIn("timed out", task.error)
        self.assertLess(result.duration, 5)

    def test_produces_missing_fails_with_retries(self):
        result = self.run_spec({"name": "liar", "tasks": [
            {"name": "liar", "run": script("pass"), "produces": ["nope.txt"],
             "retries": 1, "retry_delay": 0},
        ]})
        task = result.by_name()["liar"]
        self.assertEqual(task.status, "failed")
        self.assertEqual(task.attempts, 2)
        self.assertIn("nope.txt", task.error)

    def test_per_task_cwd(self):
        (self.dir / "sub").mkdir()
        result = self.run_spec({"name": "cwdtest", "tasks": [
            {"name": "inner", "cwd": "sub", "produces": ["inner.txt"],
             "run": script("open('inner.txt','w').write('deep')")},
        ]})
        self.assertEqual(result.status, "success")
        self.assertEqual((self.dir / "sub" / "inner.txt").read_text(), "deep")

    def test_env_layering(self):
        result = self.run_spec({"name": "envy", "env": {"WHO": "flow"}, "tasks": [
            {"name": "show", "env": {"WHO": "task"},
             "run": script("import os; open('who.txt','w').write(os.environ['WHO'])")},
        ]})
        self.assertEqual(result.status, "success")
        self.assertEqual((self.dir / "who.txt").read_text(), "task")

    def test_events_emitted(self):
        kinds = []
        spec = parse_spec({"name": "ev", "tasks": [
            {"name": "a", "run": script("pass")}]}, base_dir=self.dir)
        Engine(spec, cwd=self.dir, on_event=lambda e: kinds.append(e.kind)).run()
        self.assertIn("flow_started", kinds)
        self.assertIn("task_succeeded", kinds)
        self.assertIn("flow_finished", kinds)

    def test_dry_run_executes_nothing(self):
        result = self.run_spec({"name": "dry", "tasks": [
            {"name": "a", "run": script("open('made','w')")},
        ]}, dry_run=True)
        self.assertEqual(result.status, "dry-run")
        self.assertFalse((self.dir / "made").exists())

    def test_render_text(self):
        result = self.run_spec({"name": "r", "tasks": [
            {"name": "a", "run": script("pass")}]})
        text = render_text(result)
        self.assertIn("[ok  ] a", text)
        self.assertIn("flow 'r': success", text)


class TestValidation(unittest.TestCase):
    def test_cycle_rejected(self):
        with self.assertRaises(SpecError):
            parse_spec({"tasks": [
                {"name": "a", "run": "x", "depends_on": ["b"]},
                {"name": "b", "run": "x", "depends_on": ["a"]},
            ]})

    def test_unknown_dependency_rejected(self):
        with self.assertRaises(SpecError):
            parse_spec({"tasks": [{"name": "a", "run": "x", "depends_on": ["ghost"]}]})

    def test_duplicate_names_rejected(self):
        with self.assertRaises(SpecError):
            parse_spec({"tasks": [{"name": "a", "run": "x"}, {"name": "a", "run": "y"}]})

    def test_missing_run_rejected(self):
        with self.assertRaises(SpecError):
            parse_spec({"tasks": [{"name": "a"}]})

    def test_self_dependency_rejected(self):
        with self.assertRaises(SpecError):
            parse_spec({"tasks": [{"name": "a", "run": "x", "depends_on": ["a"]}]})

    def test_empty_tasks_rejected(self):
        with self.assertRaises(SpecError):
            parse_spec({"tasks": []})


if __name__ == "__main__":
    unittest.main()
