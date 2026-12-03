"""Run the backend-owned C2 checks from a prepared backend checkout."""

import argparse
from pathlib import Path
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backend", type=Path, help="path to the backend checkout")
    args = parser.parse_args()
    backend = args.backend.resolve()
    contracts = backend / "contracts"
    if not (contracts / "tools" / "test_check_semantics.py").is_file():
        parser.error("C2 check files are missing. See the pinned backend commit in README.md.")

    for example_dir in ("korail-ai", "kakao-list-ai"):
        examples = f"contracts/examples/{example_dir}"
        for command in (
            [
                "contracts/tools/check_examples.py",
                "contracts/c2-server-ai.openapi.yaml",
                examples,
            ],
            ["contracts/tools/check_semantics.py", examples],
        ):
            result = subprocess.run([sys.executable, *command], cwd=backend)
            if result.returncode:
                return result.returncode

    return subprocess.run(
        [sys.executable, "contracts/tools/test_check_semantics.py"], cwd=backend
    ).returncode


if __name__ == "__main__":
    sys.exit(main())
