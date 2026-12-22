"""Run the actual names job with example GitHub event fields (no network)."""
import subprocess
import unittest
from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[1] / "workflows/harness.yml"
SCRIPT = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["names"]["steps"][0]["run"]
BRANCH = "feat/3.7.1-android-bootstrap"
TITLE = "[3.7.1] Android 앱 골격"


class HarnessNamesTest(unittest.TestCase):
    def check(self, expected, branch=BRANCH, title=TITLE, body="Closes #3"):
        result = subprocess.run(
            ["bash", "-eo", "pipefail", "-c", SCRIPT],
            env={"BRANCH": branch, "TITLE": title, "BODY": body},
            capture_output=True, text=True, timeout=5,
        )
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        if expected:
            self.assertIn("::error::", result.stdout)
        return result.stdout

    def test_legacy_and_task_numbers(self):
        for number in ("5.3", "3.7.1", "2.3.1-2", "3.7.1.3", "3.7.1.3-1", "12.11.203.6-12"):
            with self.subTest(number=number):
                self.check(0, f"test/{number}-android-check", f"[{number}] 화면 확인")

    def test_invalid_number_on_either_side(self):
        for number in ("3", "3..1", "3x7x1x3", "3.7.1.3.1", "3.7.1.3-0", "3.7.1.3-1-2"):
            with self.subTest(number=number):
                self.check(1, branch=f"test/{number}-android-check")
                self.check(1, title=f"[{number}] 화면 확인")

    def test_format(self):
        for branch in ("feature/3.7.1.3-boot", "test/3.7.1.3-1", "test/3.7.1.3-Check"):
            self.check(1, branch=branch)
        for title in ("[3.7.1.3]제목", "3.7.1.3 제목", "[3.7.1.3]  "):
            self.check(1, title=title)

    def test_issue_link_is_advisory(self):
        self.assertNotIn("::warning::", self.check(0))
        self.assertIn("::warning::", self.check(0, body=""))

    def test_dependabot(self):
        self.check(0, branch="dependabot/npm_and_yarn/library", title="Bump library", body="")


if __name__ == "__main__":
    unittest.main()
