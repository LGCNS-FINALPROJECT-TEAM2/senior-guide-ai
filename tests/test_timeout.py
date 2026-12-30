"""모델 호출 실패의 C2 오류 코드. 모델 API 대신 가짜 전송을 쓴다: python -m unittest tests.test_timeout"""
import json
import os
import time
import unittest
from unittest import mock

import anthropic
import httpx2

os.environ.setdefault("ANTHROPIC_API_KEY", "test-key")  # main은 키가 없으면 import에서 멈춘다
import main  # noqa: E402
from tests.test_ai02 import SCENARIOS, to_wire  # noqa: E402

SC = next(s for s in SCENARIOS if s["scored"] and s["input"]["phase"] == "idle")
HEADERS = main.C2Headers(x_trace_id="t", x_job_id="j", x_request_id="r", x_attempt=1, x_timeout_ms=100)


def call(handler):
    client = anthropic.Anthropic(api_key="test-key", max_retries=0,
                                 http_client=httpx2.Client(transport=httpx2.MockTransport(handler)))
    with mock.patch.object(main, "claude", client):
        r = main.answer(main.IntentInput(**SC["input"]), HEADERS)
    return r.status_code, json.loads(r.body)


def model_reply(_request):
    return httpx2.Response(200, json={
        "id": "msg_test", "type": "message", "role": "assistant", "model": "claude-haiku-5-5",
        "content": [{"type": "text", "text": to_wire(SC["expected"]["llm"])}],
        "stop_reason": "end_turn", "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 5}})


class ModelInputTest(unittest.TestCase):
    def test_slots_reach_model_in_settings_order(self):
        """안내 서버가 JSONB에 저장했다 보낸 목표(짧은 이름부터)도 모델에는 설정 순서로, 말하지 않은 값 없이 간다. 모르는 slot은 버리지 않는다"""
        for package, app_name, task, slots, want in (
            ("com.korail.talk", None, "book_ticket", {"date": "2026-12-31", "time": "14:00", "arrival": "대전", "departure": None, "passengers": 2},
             ["arrival", "date", "time", "passengers"]),
            (None, "버스앱", "book_ticket", {"date": "2026-12-31", "arrival": "대전", "departure": "수원"}, ["departure", "arrival", "date"]),
            ("com.kakao.talk", None, "send_message", {"etc": "값", "message": "갈게", "recipient": "딸"}, ["recipient", "message", "etc"]),
        ):
            sent = []

            def reply(request):
                sent.append(json.loads(json.loads(request.content)["messages"][0]["content"]))
                return model_reply(request)
            client = anthropic.Anthropic(api_key="test-key", max_retries=0,
                                         http_client=httpx2.Client(transport=httpx2.MockTransport(reply)))
            goal = {"package": package, "app_name": app_name, "version": None, "task": task, "slots": slots}
            body = main.IntentInput(text="부산으로 바꿔 줘", today="2026-12-29", phase="guiding", goal=goal, asked=None, step="other")
            with self.subTest(task=task, package=package), mock.patch.object(main, "claude", client):
                main.answer(body, HEADERS)
                self.assertEqual(list(sent[0]["goal"]["slots"]), want)
                self.assertEqual(sent[0]["goal"]["slots"], {k: v for k, v in slots.items() if v is not None})


class TimeoutTest(unittest.TestCase):
    def test_answer_in_time_is_200(self):
        self.assertEqual(call(model_reply)[0], 200)

    def test_late_answer_is_model_timeout(self):
        # 단계마다는 한도 안이라 SDK가 끊지 않았지만 합계가 X-Timeout-Ms(100)를 넘은 경우
        def slow(request):
            time.sleep(0.3)
            return model_reply(request)
        status, body = call(slow)
        self.assertEqual(status, 504)  # 고치기 전에는 200 ready였다
        self.assertEqual((status, body["error"]["code"], body["error"]["retryable"]), (504, "MODEL_TIMEOUT", False))
        self.assertGreater(body["meta"]["llm_latency_ms"], HEADERS.x_timeout_ms)

    def test_connect_timeout_is_upstream_connection(self):
        def no_connect(request):
            raise httpx2.ConnectTimeout("connect timed out", request=request)
        status, body = call(no_connect)
        self.assertEqual((status, body["error"]["code"], body["error"]["retryable"]), (502, "UPSTREAM_CONNECTION", True))

    def test_read_timeout_is_model_timeout(self):
        def no_answer(request):
            raise httpx2.ReadTimeout("read timed out", request=request)
        status, body = call(no_answer)
        self.assertEqual((status, body["error"]["code"], body["error"]["retryable"]), (504, "MODEL_TIMEOUT", False))


def pick(handler, timeout_ms=15000):
    client = anthropic.Anthropic(api_key="test-key", max_retries=0,
                                 http_client=httpx2.Client(transport=httpx2.MockTransport(handler)))
    body = json.loads((main.ROOT / "eval/pick_cases.json").read_text(encoding="utf-8"))[0]["body"]
    with mock.patch.object(main, "claude", client):
        r = main.pick_request(body, HEADERS.model_copy(update={"x_timeout_ms": timeout_ms}))
    return r.status_code, json.loads(r.body)


def raises(exc):
    def handler(request):
        raise exc("fake", request=request)
    return handler


def replies(text="{}", stop="end_turn"):
    return lambda _request: httpx2.Response(200, json={
        "id": "msg_test", "type": "message", "role": "assistant", "model": "claude-haiku-5-5",
        "content": [{"type": "text", "text": text}], "stop_reason": stop, "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 5}})


def rejects(status, headers=None, **err):
    return lambda _request: httpx2.Response(status, headers=headers, json={
        "type": "error", "error": {"type": "fake", "message": "fake", **err}})


class FailureCodeTest(unittest.TestCase):
    """C2 실패 코드표: 실패 종류마다 intent와 pick이 같은 코드를 낸다"""

    def test_failure_codes(self):
        spend = {"details": {"error_code": "enforced_spend_limit_reached"}}
        # (HTTP, code, retryable, retry_after_ms, upstream_status)
        for name, handler, expected in [
                ("read timeout", raises(httpx2.ReadTimeout), (504, "MODEL_TIMEOUT", False, None, None)),
                ("write timeout", raises(httpx2.WriteTimeout), (504, "MODEL_TIMEOUT", False, None, None)),
                ("connect timeout", raises(httpx2.ConnectTimeout), (502, "UPSTREAM_CONNECTION", True, None, None)),
                ("pool timeout", raises(httpx2.PoolTimeout), (503, "AI_BUSY", True, None, None)),
                ("invalid json", replies("not json"), (502, "SCHEMA_INVALID", True, None, None)),
                ("schema mismatch", replies("{}"), (502, "SCHEMA_INVALID", True, None, None)),
                ("rate limit", rejects(429, {"retry-after": "2"}), (502, "UPSTREAM_RATE_LIMITED", True, 2000, 429)),
                ("rate limit, no wait", rejects(429), (502, "UPSTREAM_RATE_LIMITED", True, None, 429)),
                ("spend limit", rejects(429, **spend), (502, "UPSTREAM_CONFIG", False, None, 429)),
                ("refusal", replies(stop="refusal"), (502, "MODEL_REFUSED", False, None, None))]:
            for api in (call, pick):
                with self.subTest(name=name, api=api.__name__):
                    status, body = api(handler)
                    e = body["error"]
                    self.assertEqual((status, e["code"], e["retryable"], e["retry_after_ms"], e["upstream_status"]), expected)

    def test_pool_timeout_uses_no_tokens(self):
        # C2 0.7.0: 모델을 부르기 전이라 사용량은 0, LLM 호출 시간은 null이다
        for api in (call, pick):
            with self.subTest(api=api.__name__):
                meta = api(raises(httpx2.PoolTimeout))[1]["meta"]
                self.assertEqual((meta["input_tokens"], meta["output_tokens"], meta["llm_latency_ms"]), (0, 0, None))

    def test_max_tokens_is_schema_invalid(self):
        # 글자는 형식에 맞아도 잘린 답이면 쓰지 않는다
        wait = json.dumps(dict(screen_type="form", action="WAIT", pick=None, second=None, choose_what=None,
                               input_what=None, blocked=None, done=False, confidence=.93, expect_next=None))
        for api, text in ((call, to_wire(SC["expected"]["llm"])), (pick, wait)):
            with self.subTest(api=api.__name__):
                self.assertEqual(api(replies(text))[0], 200)
                status, body = api(replies(text, "max_tokens"))
                self.assertEqual((status, body["error"]["code"], body["error"]["retryable"]), (502, "SCHEMA_INVALID", True))

    def test_pick_deadline_before_call_is_model_timeout(self):
        # 남은 시간이 없어 모델을 부르지 않은 경우도 C2 표대로 다시 하지 않는다
        def never(_request):
            self.fail("model was called")
        status, body = pick(never, timeout_ms=1)
        self.assertEqual((status, body["error"]["code"], body["error"]["retryable"]), (504, "MODEL_TIMEOUT", False))


class IntentOutputTest(unittest.TestCase):
    def test_invalid_assembled_response_returns_schema_error(self):
        original_respond = main.ai02.respond
        for invalid, message in (({"confirm": None}, "$.confirm: type"),
                                 ({"notices": [{"reason": "unsupported_task"}]}, "$.notices[0]: required")):
            with self.subTest(invalid=invalid):
                def respond(inp, llm, meta):
                    return {**original_respond(inp, llm, meta), **invalid}

                with mock.patch.object(main.ai02, "respond", side_effect=respond):
                    status, body = call(model_reply)
                self.assertEqual(status, 502)
                self.assertEqual((body["error"]["code"], body["error"]["retryable"]), ("SCHEMA_INVALID", True))
                self.assertEqual(body["error"]["message"], message)


class GoalInputTest(unittest.TestCase):
    def test_goal_app_name(self):
        # 목록에 없는 앱의 목표는 package=null로 다시 들어온다. package와 app_name이 둘 다 있으면 400이다
        goal = {"package": None, "app_name": "요기요", "version": None, "task": None, "slots": {}}
        body = {"text": "그만", "today": "2026-12-22", "phase": "guiding", "goal": goal, "asked": None, "step": "other"}
        self.assertEqual(main.IntentInput(**body).model_dump()["goal"], goal)
        for bad in ({"package": "com.korail.talk"}, {"app_name": None}, {"app_name": ""}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                main.IntentInput(**{**body, "goal": {**goal, **bad}})
