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


def post(endpoint, body, headers=HEADERS):
    return urlopen(
        Request(f"http://127.0.0.1:8000/ai/v1/{endpoint}", body, headers),
        timeout=5,
    )


class ExampleReplayTest(unittest.TestCase):
    def test_matches_c2_examples(self):
        for endpoint, example in (
            ("intent", "ok01-intent-new"),
            ("pick", "ok02-pick-tap"),
        ):
            with self.subTest(endpoint=endpoint):
                body = (EXAMPLES / f"{example}.request.json").read_bytes()
                expected = (EXAMPLES / f"{example}.response.json").read_bytes()
                with post(endpoint, body) as response:
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.headers.get_content_type(), "application/json")
                    self.assertEqual(response.read(), expected)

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
