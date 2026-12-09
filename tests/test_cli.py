import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from flowforge import __main__ as cli

PY = sys.executable


class TestCLI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write_flow(self, data, name="flow.json"):
        path = self.dir / name
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def run_cli(self, argv):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = cli.main(argv)
        return rc, out.getvalue()

    def ok_flow(self):
        return {"name": "demo", "tasks": [
            {"name": "make", "run": [PY, "-c", "open('made.txt','w').write('hi')"]}]}

    def test_validate_ok_and_bad(self):
        good = self.write_flow(self.ok_flow())
        rc, out = self.run_cli(["validate", str(good)])
        self.assertEqual(rc, 0)
        self.assertIn("valid", out)
        bad = self.write_flow({"tasks": [{"name": "a", "run": "x", "depends_on": ["b"]},
                                          {"name": "b", "run": "x", "depends_on": ["a"]}]},
                              "bad.json")
        rc, _ = self.run_cli(["validate", str(bad)])
        self.assertEqual(rc, 2)

    def test_run_success(self):
        flow = self.write_flow(self.ok_flow())
        rc, out = self.run_cli(["run", str(flow)])
        self.assertEqual(rc, 0)
        self.assertIn("success", out)
        self.assertTrue((self.dir / "made.txt").exists())

    def test_run_json_output(self):
        flow = self.write_flow(self.ok_flow())
        rc, out = self.run_cli(["run", str(flow), "--json"])
        self.assertEqual(rc, 0)
        payload = json.loads(out)
        self.assertEqual(payload["status"], "success")
        self.assertEqual(payload["tasks"][0]["name"], "make")

    def test_run_failure_exit_1(self):
        flow = self.write_flow({"name": "nope", "tasks": [
            {"name": "boom", "run": [PY, "-c", "import sys; sys.exit(2)"]}]})
        rc, out = self.run_cli(["run", str(flow)])
        self.assertEqual(rc, 1)
        self.assertIn("failed", out)

    def test_run_dry_run(self):
        flow = self.write_flow(self.ok_flow())
        rc, out = self.run_cli(["run", str(flow), "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertIn("dry-run", out)
        self.assertFalse((self.dir / "made.txt").exists())

    def test_missing_file_exit_2(self):
        rc, _ = self.run_cli(["validate", str(self.dir / "nope.json")])
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
