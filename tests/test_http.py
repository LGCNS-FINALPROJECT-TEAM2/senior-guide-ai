import json
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "korail-ai"
HEADERS = {
    "Content-Type": "application/json",
    "X-Trace-Id": "smoke-trace",
    "X-Job-Id": "smoke-job",
    "X-Request-Id": "smoke-request",
    "X-Attempt": "1",
    "X-Timeout-Ms": "15000",
}
C2_KEYS = {"kind", "status", "goal", "changes", "unresolved", "missing", "clarify", "confirm", "out_of_scope", "notices", "meta"}


def post(endpoint, body, headers=HEADERS):
    return urlopen(
        Request(f"http://127.0.0.1:8000/ai/v1/{endpoint}", body, headers),
        timeout=20,  # intent는 모델을 부른다(v3.4 시험 p95 2.5초)
    )


class ExampleReplayTest(unittest.TestCase):
    def test_pick_without_external_ai(self):
        body = (EXAMPLES / "ok02-pick-tap.request.json").read_bytes()
        body = json.dumps(dict(json.loads(body), step=None, external_ai=False)).encode()
        with post("pick", body) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.headers.get_content_type(), "application/json")
            self.assertEqual(json.load(response)["action"], "UNKNOWN")

    def test_intent_returns_c2_output(self):
        # 실제 모델을 한 번 부른다(.env의 ANTHROPIC_API_KEY 필요)
        body = (EXAMPLES / "ok01-intent-new.request.json").read_bytes()
        with post("intent", body) as response:
            self.assertEqual(response.status, 200)
            result = json.load(response)
        self.assertEqual(set(result), C2_KEYS)
        self.assertEqual(result["meta"]["model"], "claude-haiku-5-5")
        # latency_ms = AI 서비스 전체, llm_latency_ms = 외부 LLM 호출만
        self.assertGreaterEqual(result["meta"]["latency_ms"], result["meta"]["llm_latency_ms"])
        self.assertEqual(result["goal"]["package"], "com.korail.talk")

    def test_rejects_phase_mismatch(self):
        body = json.loads((EXAMPLES / "ok01-intent-new.request.json").read_bytes())
        body["phase"] = "guiding"  # guiding인데 goal · step이 없다
        self.check_bad_request("intent", json.dumps(body).encode(), HEADERS)

    def test_rejects_a_different_screen(self):
        body = json.loads((EXAMPLES / "ok02-pick-tap.request.json").read_bytes())
        body["candidates"] = []
        self.check_bad_request("pick", json.dumps(body).encode(), HEADERS)

    def test_rejects_missing_headers(self):
        body = (EXAMPLES / "ok01-intent-new.request.json").read_bytes()
        self.check_bad_request("intent", body, {"Content-Type": "application/json"})

    def test_rejects_malformed_json(self):
        self.check_bad_request("intent", b"{", HEADERS)

    def check_bad_request(self, endpoint, body, headers):
        with self.assertRaises(HTTPError) as rejected:
            post(endpoint, body, headers)
        with rejected.exception as response:
            self.assertEqual(response.code, 400)
            result = json.load(response)
            self.assertEqual(result["error"]["code"], "BAD_REQUEST")
            self.assertEqual(result["meta"]["input_tokens"], 0)
            self.assertEqual(result["meta"]["output_tokens"], 0)
