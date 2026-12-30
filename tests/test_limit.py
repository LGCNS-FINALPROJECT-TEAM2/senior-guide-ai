"""기능별 동시 처리 한도와 AI_BUSY. 서버 없이 스레드와 가짜 모델을 쓴다: python -m unittest tests.test_limit"""
import copy
import json
import os
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("ANTHROPIC_API_KEY", "test-key")  # main은 키가 없으면 import에서 멈춘다
import main  # noqa: E402
from tests.test_timeout import SC, to_wire  # noqa: E402

LIMIT, EXTRA, WAIT = main.MAX_CONCURRENCY, 20, 10
HEADERS = main.C2Headers(x_trace_id="t", x_job_id="j", x_request_id="r", x_attempt=1, x_timeout_ms=15000)
PICK = json.loads((Path(__file__).resolve().parents[1] / "examples/korail-ai/ok02-pick-tap.request.json").read_bytes())
CALLS = {"intent": lambda: main.intent(main.IntentInput(**SC["input"]), HEADERS),
         "pick": lambda: main.pick(copy.deepcopy(PICK), HEADERS)}
REPLY = {"intent": to_wire(SC["expected"]["llm"]),
         "pick": json.dumps(dict(screen_type="form", action="WAIT", pick=None, second=None, choose_what=None,
                                 input_what=None, blocked=None, done=False, confidence=0.9, expect_next=None))}


class LimitTest(unittest.TestCase):
    def setUp(self):
        self.entered = threading.Semaphore(0)
        self.gate = threading.Event()  # 열 때까지 모델이 답하지 않는다
        client = mock.MagicMock()
        self.create = client.with_options.return_value.messages.create
        self.create.side_effect = self.model
        for patch in (mock.patch.object(main, "claude", client), mock.patch.object(main, "DEBUG_DELAY_MS", 0)):
            patch.start()
            self.addCleanup(patch.stop)
        self.pool = ThreadPoolExecutor(max_workers=2 * LIMIT + EXTRA)
        self.addCleanup(self.pool.shutdown)
        self.addCleanup(self.gate.set)  # 시험이 도중에 실패해도 스레드를 푼다(pool 종료보다 먼저 실행된다)

    def model(self, **kwargs):
        self.entered.release()  # 모델에 닿은 요청 하나마다 1
        if not self.gate.wait(WAIT):
            raise RuntimeError("gate was not opened")
        name = "intent" if kwargs["system"] is main.SYSTEM else "pick"
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=REPLY[name])],
                               usage=SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=0,
                                                     cache_creation_input_tokens=0))

    def fill(self, name):
        self.entered = threading.Semaphore(0)  # 앞에서 끝난 요청의 신호는 세지 않는다
        futures = [self.pool.submit(CALLS[name]) for _ in range(LIMIT)]
        for _ in futures:
            self.assertTrue(self.entered.acquire(timeout=WAIT))
        return futures

    def assert_done(self, futures):
        self.gate.set()
        self.assertEqual([f.result(WAIT).status_code for f in futures], [200] * len(futures))

    def test_full_feature_rejects_all_without_model(self):
        for name in CALLS:
            with self.subTest(name=name):
                self.gate.clear()
                self.create.reset_mock()
                held = self.fill(name)
                barrier = threading.Barrier(EXTRA)

                def extra():
                    barrier.wait(WAIT)
                    return CALLS[name]()

                # 자리를 잡은 요청이 아직 안 끝났는데 모두 답이 오면 기다리지 않고 거절한 것이다
                extras = [self.pool.submit(extra) for _ in range(EXTRA)]
                self.assertFalse(wait(extras, WAIT).not_done)
                for r in (f.result() for f in extras):
                    body = json.loads(r.body)
                    self.assertEqual((r.status_code, body["error"]["code"], body["error"]["retryable"]), (503, "AI_BUSY", True))
                    self.assertEqual((body["meta"]["input_tokens"], body["meta"]["output_tokens"]), (0, 0))
                self.assertEqual(self.create.call_count, LIMIT)  # 넘친 요청은 모델을 부르지 않았다
                self.assert_done(held)
                self.assertEqual(CALLS[name]().status_code, 200)  # 끝나면 다시 받는다

    def test_full_feature_does_not_block_the_other(self):
        for full, other in (("intent", "pick"), ("pick", "intent")):
            with self.subTest(full=full):
                self.gate.clear()
                held = self.fill(full)
                held += self.fill(other)  # full이 꽉 찬 채로 other도 제 자리를 다 쓴다
                self.assert_done(held)

    def test_slot_returns_after_error(self):
        self.gate.set()
        for name in CALLS:
            with self.subTest(name=name):
                self.create.side_effect = RuntimeError("boom")
                for _ in range(LIMIT + 1):  # 돌려주지 않으면 마지막 요청이 AI_BUSY가 된다
                    with self.assertRaises(RuntimeError):
                        CALLS[name]()
                self.create.side_effect = self.model
                self.assertEqual(CALLS[name]().status_code, 200)


if __name__ == "__main__":
    unittest.main()
