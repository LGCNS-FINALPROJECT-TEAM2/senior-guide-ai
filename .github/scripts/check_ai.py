"""Run the existing suites once, with no model credentials or live server."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import unittest
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def run_suite(module, minimum):
    suite = unittest.defaultTestLoader.loadTestsFromName("tests." + module)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return result.wasSuccessful() and not result.skipped and result.testsRun >= minimum


def check(group):
    # Run all modules even when the first reports a failure.
    results = [run_suite(module, minimum) for module, minimum in group]
    if not all(results):
        raise SystemExit("시험 실패, 누락 또는 건너뜀")


def check_http():
    # Never send the fixtures to a server already running on this machine.
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 8000))
    os.environ.update(AI_DEBUG_DELAY_MS="1000", AI_MAX_CONCURRENCY="2",
                      NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
    server = subprocess.Popen([sys.executable, "-B", str(Path(__file__).with_name("serve_ci.py"))])
    try:
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            if server.poll() is not None:
                raise SystemExit("모의 서버 조기 종료")
            try:
                with urlopen("http://127.0.0.1:8000/readyai", timeout=2) as reply:
                    if reply.status == 200 and json.load(reply).get("status") == "ready":
                        break
            except (URLError, TimeoutError):
                pass
            time.sleep(0.25)
        else:
            raise SystemExit("모의 서버 준비 시간 초과")
        check([("test_http", 6), ("test_ops", 4)])
        if server.poll() is not None:
            raise SystemExit("시험 도중 모의 서버 종료")
    finally:
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("group", choices=("unit", "http"))
    args = parser.parse_args()
    os.chdir(ROOT)
    os.environ.update(PYTHON_DOTENV_DISABLED="1", ANTHROPIC_API_KEY="offline-test-only")
    if args.group == "unit":
        check([("test_ai02", 17), ("test_timeout", 4),
               ("test_pick_match", 11), ("test_screen", 20), ("test_pick_eval", 5),
               ("test_intent_eval", 3)])
    else:
        check_http()
