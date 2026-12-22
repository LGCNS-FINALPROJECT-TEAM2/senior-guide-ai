import json
import os
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BASE = "http://127.0.0.1:8000"
EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "korail-ai"
HEADERS = {
    "Content-Type": "application/json",
    "X-Trace-Id": "ops-trace",
    "X-Job-Id": "ops-job",
    "X-Request-Id": "ops-request",
    "X-Attempt": "1",
    "X-Timeout-Ms": "15000",
}


class HealthTest(unittest.TestCase):
    def test_healthai(self):
        with urlopen(f"{BASE}/healthai", timeout=5) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(json.load(response)["status"], "ok")

    def test_readyai(self):
        with urlopen(f"{BASE}/readyai", timeout=5) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(json.load(response)["status"], "ready")


# Runs only when the server was started with AI_DEBUG_DELAY_MS (for example 1000),
# so that three requests are in flight at the same time.
@unittest.skipUnless(os.environ.get("AI_DEBUG_DELAY_MS"), "set AI_DEBUG_DELAY_MS to test AI_BUSY")
class BusyTest(unittest.TestCase):
    # 모델을 부르지 않는 /pick으로 한도를 시험한다(intent와 같은 run_limited를 쓴다)
    def test_third_concurrent_request_is_busy(self):
        body = json.dumps(dict(json.loads((EXAMPLES / "ok02-pick-tap.request.json").read_bytes()), external_ai=False)).encode()

        def call(_):
            try:
                with urlopen(Request(f"{BASE}/ai/v1/pick", body, HEADERS), timeout=10) as r:
                    return r.status, None
            except HTTPError as e:
                with e:
                    return e.code, json.load(e)["error"]

        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(call, range(3)))

        statuses = sorted(status for status, _ in results)
        self.assertEqual(statuses, [200, 200, 503])
        busy = next(err for status, err in results if status == 503)
        self.assertEqual(busy["code"], "AI_BUSY")
        self.assertTrue(busy["retryable"])

    def test_malformed_request_is_400_when_limit_is_full(self):
        good = json.dumps(dict(json.loads((EXAMPLES / "ok02-pick-tap.request.json").read_bytes()), external_ai=False)).encode()
        bad = json.loads(good)
        bad["candidates"] = []

        def call(body):
            try:
                with urlopen(Request(f"{BASE}/ai/v1/pick", body, HEADERS), timeout=10) as r:
                    return r.status
            except HTTPError as e:
                with e:
                    return e.code

        with ThreadPoolExecutor(max_workers=3) as pool:
            fill = [pool.submit(call, good) for _ in range(2)]
            time.sleep(0.2)
            self.assertEqual(call(json.dumps(bad).encode()), 400)
            self.assertEqual([f.result() for f in fill], [200, 200])
