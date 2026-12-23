"""깔린 앱 목록이 HTTP 입력에서 조립까지 닿고 모델에는 가지 않는지 본다. 모델 API 대신 가짜 전송: python -m unittest tests.test_installed_apps"""
import json
import os
import unittest
from unittest import mock

import anthropic
import httpx2
from pydantic import ValidationError

os.environ.setdefault("ANTHROPIC_API_KEY", "test-key")  # main은 키가 없으면 import에서 멈춘다
import main  # noqa: E402

HEADERS = main.C2Headers(x_trace_id="t", x_job_id="j", x_request_id="r", x_attempt=1, x_timeout_ms=5000)
IDLE = {"text": "주문 취소하고 싶어", "today": "2026-12-22", "phase": "idle", "goal": None, "asked": None, "step": None}
LLM = {"kind": "new", "goal": {"package": None, "task": "cancel_order", "slots": []}, "change_target": None,
       "out_of_scope": None, "notices": [], "candidates": []}


class InstalledAppsTest(unittest.TestCase):
    def test_filters_options_without_reaching_model(self):
        sent = []

        def reply(request):
            sent.append(request.content.decode())
            return httpx2.Response(200, json={
                "id": "msg_test", "type": "message", "role": "assistant", "model": "claude-haiku-5-5",
                "content": [{"type": "text", "text": json.dumps(LLM)}],
                "stop_reason": "end_turn", "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}})
        client = anthropic.Anthropic(api_key="test-key", max_retries=0,
                                     http_client=httpx2.Client(transport=httpx2.MockTransport(reply)))
        apps = [{"package": "com.korail.talk", "name": "코레일톡"}, {"package": "com.sampleapp", "name": "배달의민족"}]
        with mock.patch.object(main, "claude", client):
            r = main.answer(main.IntentInput(**IDLE, installed_apps=apps), HEADERS)
            old = main.answer(main.IntentInput(**IDLE), HEADERS)  # 칸을 모르는 옛 서버
            null = main.answer(main.IntentInput(**IDLE, installed_apps=None), HEADERS)
            none = main.answer(main.IntentInput(**IDLE, installed_apps=[]), HEADERS)
        self.assertEqual(json.loads(r.body)["confirm"], "배민 주문 취소, 맞으세요?")
        self.assertEqual(json.loads(old.body)["clarify"]["options"], ["배달의민족", "쿠팡"])
        self.assertEqual(json.loads(null.body)["clarify"]["options"], ["배달의민족", "쿠팡"])
        self.assertEqual(json.loads(none.body)["out_of_scope"]["reason"], "no_installed_app")
        self.assertNotIn("installed_apps", sent[0])
        self.assertEqual(set(sent), {sent[0]})

    def test_rejects_more_than_50_apps(self):
        with self.assertRaises(ValidationError):
            main.IntentInput(**IDLE, installed_apps=[{"package": "a.b", "name": "앱"}] * 51)


if __name__ == "__main__":
    unittest.main()
