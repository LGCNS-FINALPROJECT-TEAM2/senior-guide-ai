# 팀 하네스 가드 테스트. 사용법: python3 guard_test.py <guard.mjs 경로>   (node 필요)
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
G = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / ".claude/hooks/guard.mjs"
F = "--" + "force"
cases = [
    (2, "Read", {"file_path": "/r/.env"}),
    (2, "Read", {"file_path": "/r/.env.local"}),
    (2, "Read", {"file_path": "/r/.env.spring"}),
    (0, "Read", {"file_path": "/r/.env.example"}),
    (0, "Read", {"file_path": "/r/.env.spring.example"}),
    (2, "Read", {"file_path": "/r/secrets/a.txt"}),
    (2, "Edit", {"file_path": "/r/k.pem"}),
    (2, "Bash", {"command": "cat .env"}),
    (2, "Bash", {"command": "cat .env.spring"}),
    (0, "Bash", {"command": "cat .env.example"}),
    (0, "Bash", {"command": "cat .env.spring.example"}),
    (2, "Bash", {"command": "cp .env.spring.example .env.spring"}),
    (2, "Bash", {"command": "git push " + F + " origin feat/1.2-x"}),
    (2, "Bash", {"command": "git push -" + "f"}),
    (2, "Bash", {"command": "git push origin " + "main"}),
    (2, "Bash", {"command": "git push origin HEAD:" + "main"}),
    (0, "Bash", {"command": "git push origin feat/2.3.1-refund-api"}),
    (2, "Bash", {"command": "git commit -m x --no-" + "verify"}),
    (0, "Bash", {"command": "./gradlew test"}),
    (2, "Grep", {"pattern": "KEY", "glob": ".env"}),
    (0, "Grep", {"pattern": "KEY", "glob": "*.java"}),
]

cases.extend([
    (0, "Bash", {"command": "git push origin test/3.7.1.3-android-check"}),
    (0, "Bash", {"command": "git push origin test/3.7.1.3-1-startup"}),
    (2, "Bash", {"command": "git push origin HEAD:refs/heads/main"}),
    (2, "Bash", {"command": "git push --" + "force-with-lease origin test/3.7.1.3-1-startup"}),
    (2, "Read", {"file_path": "/sample/release.jks"}),
    (2, "Read", {"file_path": "/sample/release.keystore"}),
    (2, "Edit", {"file_path": "/sample/release.p12"}),
    (2, "Write", {"file_path": "/sample/release.pfx"}),
    (2, "Read", {"file_path": "C:\\demo\\release.keystore"}),
    (2, "Glob", {"pattern": "**/*.jks"}),
    (2, "Grep", {"pattern": "fixture", "glob": "**/*.pfx"}),
    (0, "Glob", {"pattern": "**/*.kt"}),
    (0, "Read", {"file_path": "/r/.env.ai.example"}),
    (2, "PowerShell", {"command": "Get-Content release.jks"}),
    (0, "PowerShell", {"command": "git status"}),
    (0, "Bash", {"command": "git push origin feat/5.5-main-docs"}),
    (0, "Bash", {"command": "git push origin feat/5.5-master-docs"}),
])

cases.extend([
    (0, "Bash", {"command": "git branch feature-d"}),
    (2, "Bash", {"command": "git branch -D obsolete"}),
    (2, "Bash", {"command": "git push origin --delete obsolete"}),
    (0, "Bash", {"command": "node --version"}),
    (0, "Bash", {"command": "git status --short"}),
    (2, "apply_patch", {"command": "*** Begin Patch\n*** Add File: path/.env.test\n+placeholder\n*** End Patch"}),
    (2, "apply_patch", {"command": "*** Begin Patch\n*** Delete File: folder/secrets/a\n*** End Patch"}),
    (2, "apply_patch", {"command": "*** Update File: demo.txt\n*** Move to: demo.pem\n@@\n-x\n+y"}),
    (2, "apply_patch", {"command": "*** Add File: a.md\n+ok\n*** Update File: db.key\n@@\n-a\n+b"}),
    (0, "apply_patch", {"command": "*** Begin Patch\n*** Add File: dir/.env.test.example\n+placeholder\n*** End Patch"}),
    (0, "apply_patch", {"command": "*** Update File: README.md\n@@\n-old\n+Do not commit .env"}),
    (2, "apply_patch", {}),
])

failures = 0
for expected, tool, args in cases:
    run = subprocess.run(
        ["node", str(G)],
        input=json.dumps({"tool_name": tool, "tool_input": args}),
        capture_output=True,
        text=True,
        timeout=10,
    )
    if run.returncode != expected:
        failures += 1
        print(f"FAIL {tool} {args!r}, 기대 {expected}, 실제 {run.returncode}")

bad_event = subprocess.run(
    ["node", str(G)], input="invalid JSON", text=True, capture_output=True, timeout=10
)
if bad_event.returncode != 2:
    failures += 1
    print(f"FAIL 잘못된 훅 입력, 기대 2, 실제 {bad_event.returncode}")

total = len(cases) + 1
print(f"통과 {total - failures} / {total}")
sys.exit(1 if failures else 0)
