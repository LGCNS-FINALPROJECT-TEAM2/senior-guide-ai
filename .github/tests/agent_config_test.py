"""Run only known hook entry points with synthetic requests, never real tool commands."""
import json
import re
import subprocess
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ".claude/hooks/guard.mjs"
CODEX = tomllib.loads((ROOT / ".codex/config.toml").read_text(encoding="utf-8"))
CLAUDE = json.loads((ROOT / ".claude/settings.json").read_text(encoding="utf-8"))
CMD = f'node "$(git rev-parse --show-toplevel)/{SCRIPT}"'


class AgentChecks(unittest.TestCase):
    def test_instructions(self):
        self.assertTrue((ROOT / "AGENTS.md").read_text(encoding="utf-8").strip())
        self.assertEqual((ROOT / "CLAUDE.md").read_text(encoding="utf-8").splitlines()[0], "@AGENTS.md")

    def test_codex(self):
        self.assertEqual(CODEX["sandbox_mode"], "workspace-write")
        self.assertEqual(CODEX["approval_policy"], "on-request")
        binding, = CODEX["hooks"]["PreToolUse"]
        hook, = binding["hooks"]
        self.assertEqual(hook["type"], "command")
        self.assertEqual(hook["command"], CMD)
        for tool in ("Bash", "apply_patch"):
            self.assertRegex(tool, binding["matcher"])
        self.check_hook(["bash", "-c", CMD], "Bash", {"command": "git status"}, 0)
        self.check_hook(["bash", "-c", CMD], "Bash", {"command": "git push origin main"}, 2)
        self.check_hook(["bash", "-c", CMD], "apply_patch", {"command": "*** Add File: x/.env\n+dummy"}, 2)

    def test_claude(self):
        binding, = CLAUDE["hooks"]["PreToolUse"]
        hook, = binding["hooks"]
        self.assertEqual(hook["type"], "command")
        self.assertEqual(hook["command"], "node")
        self.assertEqual(hook["args"], ["${CLAUDE_PROJECT_DIR}/" + SCRIPT])
        self.assertEqual(hook["onFailure"], "block")
        for tool in ("Read", "Edit", "Write", "Bash", "PowerShell"):
            self.assertIsNotNone(re.fullmatch(binding["matcher"], tool))
        argv = ["node", str(ROOT / SCRIPT)]
        self.check_hook(argv, "Read", {"file_path": "demo/.env.local"}, 2)
        self.check_hook(argv, "Bash", {"command": "git push origin main"}, 2)
        self.check_hook(argv, "Bash", {"command": "git status"}, 0)

    def check_hook(self, argv, name, args, expected):
        payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": name, "tool_input": args})
        result = subprocess.run(argv, input=payload, cwd=ROOT / ".github/tests",
                                text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, expected, result.stderr)
        if expected:
            self.assertIn("팀 하네스", result.stderr)


if __name__ == "__main__":
    unittest.main()
