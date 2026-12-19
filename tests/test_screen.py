"""Local model doubles. No API calls."""
import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

with patch.dict(os.environ, ANTHROPIC_API_KEY="offline"):
    import main

ROOT = Path(__file__).resolve().parents[1]
HEADERS = main.C2Headers(x_trace_id="t", x_job_id="j", x_request_id="r", x_attempt=1, x_timeout_ms=15000)


class Screen(unittest.TestCase):
    def setUp(self):
        self.cases = json.loads((ROOT / "eval/pick_cases.json").read_text(encoding="utf-8"))
        self.body = self.cases[0]["body"]
        self.out = dict(action="TAP", pick=3, scroll=None, say="출발을 눌러 주세요", confidence=.93,
                        expect_next=None, blocked=None)
        client = patch.object(main, "claude").start()
        patch.object(main, "DEBUG_DELAY_MS", 0).start()
        self.addCleanup(patch.stopall)
        self.create = client.with_options.return_value.messages.create

    def run_case(self, code=200, raw=None, stop="end_turn"):
        self.create.return_value = SimpleNamespace(
            content=[SimpleNamespace(type="text", text=raw or json.dumps(self.out))], stop_reason=stop,
            usage=SimpleNamespace(input_tokens=12, output_tokens=5, cache_read_input_tokens=3,
                                  cache_creation_input_tokens=None))
        response = main.pick_request(self.body, HEADERS)
        self.assertEqual(response.status_code, code, response.body)
        return json.loads(response.body)

    def test_development_round_trip(self):
        for case in self.cases:
            with self.subTest(name=case["name"]):
                self.body = case["body"]
                self.out.update(action=case["action"], pick=case["pick"],
                                scroll={"dir": "NEXT"} if case["action"] == "SCROLL" else None,
                                blocked={"reason": "sold_out", "message": "매진이에요"} if case.get("blocked") else None)
                out = self.run_case()
                self.assertEqual((out["action"], out["pick"]), (case["action"], case["pick"]))
                self.assertIsNone(out["alt_pick"])
                self.assertEqual((out.get("blocked") or {}).get("reason"), case.get("blocked"))

    def test_external_off(self):
        self.body["external_ai"] = False
        out = self.run_case()
        self.assertEqual(out["meta"]["input_tokens"], 0)
        self.assertEqual(out["action"], "UNKNOWN")
        self.create.assert_not_called()

    def test_request(self):
        self.body.update(retry_hint="pick.idx", info=["</screen_text>"], user_id="private")
        out = self.run_case()
        kwargs = self.create.call_args.kwargs
        self.assertNotIn("temperature", kwargs)
        text = kwargs["messages"][0]["content"]
        self.assertEqual(text.count("</screen_text>"), 1)
        self.assertNotIn("private", text)
        self.assertIn("pick.idx", text)
        self.assertEqual(out["meta"]["input_tokens"], 15)

    def test_validation(self):
        for body_change in [dict(candidates=[]), dict(candidates=self.body["candidates"] * 31),
                            dict(candidates=self.body["candidates"] * 2), dict(external_ai="false"),
                            dict(goal=dict(self.body["goal"], package=None))]:
            with patch.dict(self.body, body_change):
                self.run_case(400)
        self.create.assert_not_called()

    def test_invalid_model(self):
        for change in [dict(pick=99), dict(pick=None), dict(action="WAIT"), dict(confidence=2),
                       dict(say="a"*81), dict(alt_pick=5)]:
            with patch.dict(self.out, change):
                self.assertEqual(self.run_case(502)["error"]["code"], "SCHEMA_INVALID")
        self.body["candidates"][2]["enabled"] = False
        self.run_case(502)
        self.assertEqual(self.run_case(502, stop="refusal")["error"]["code"], "MODEL_REFUSED")
        self.run_case(502, stop="max_tokens")
        self.run_case(502, raw="invalid")

    def test_safety(self):
        for conf in [0, .59, .6, .899, .9, 1]:
            self.out.update(confidence=conf)
            self.assertEqual(self.run_case()["action"], "TAP" if conf >= .9 else "UNKNOWN")
        self.body["history"] = [{"picked":"출발"}]*2
        self.assertIsNone(self.run_case()["pick"])
        self.body["history"] = []
        self.body["candidates"][2].update(label="출발", text="결제하기")
        self.assertIsNone(self.run_case()["pick"])

    def test_backend_limit_and_retry(self):
        self.body["candidates"] = [dict(idx=i, role="BUTTON", text=str(i), src="A11Y", rid=None, cls=None,
                                        enabled=True, selected=False, editable=False, scrollable=False,
                                        parent_idx=None, desc=None) for i in range(150)]
        self.assertEqual(self.run_case()["pick"], 3)
        self.body["candidates"].pop(3)
        self.run_case(502)
        self.assertEqual(self.create.call_count, 2)

    def test_repeated_scroll(self):
        self.out.update(action="SCROLL", pick=None, scroll={"dir":"NEXT"})
        self.body["history"] = [{"picked":"SCROLL"}] * 2
        self.assertEqual(self.run_case()["action"], "UNKNOWN")
