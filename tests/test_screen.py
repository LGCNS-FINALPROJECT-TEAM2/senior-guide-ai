"""Local model doubles. No API calls."""
import json
import os
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

with patch.dict(os.environ, ANTHROPIC_API_KEY="offline"):
    import main

from tests.test_ai05 import body, el, llm

ROOT = Path(__file__).resolve().parents[1]
HEADERS = main.C2Headers(x_trace_id="t", x_job_id="j", x_request_id="r", x_attempt=1, x_timeout_ms=15000)


class Screen(unittest.TestCase):
    def setUp(self):
        self.cases = json.loads((ROOT / "eval/pick_cases.json").read_text(encoding="utf-8"))
        self.body = self.cases[0]["body"]
        self.out = dict(screen_type="form", action="TAP", pick=3, second=None, choose_what=None, input_what=None,
                        blocked=None, done=False, confidence=.93, expect_next=None)
        client = patch.object(main, "claude").start()
        patch.object(main, "DEBUG_DELAY_MS", 0).start()
        self.addCleanup(patch.stopall)
        self.create = client.with_options.return_value.messages.create

    def run_case(self, code=200, raw=None, stop="end_turn", kind="Pick"):
        self.create.return_value = SimpleNamespace(
            content=[SimpleNamespace(type="text", text=raw or json.dumps(self.out))], stop_reason=stop,
            usage=SimpleNamespace(input_tokens=12, output_tokens=5, cache_read_input_tokens=3,
                                  cache_creation_input_tokens=None))
        response = main.screen_request(self.body, HEADERS, kind)
        self.assertEqual(response.status_code, code, response.body)
        return json.loads(response.body)

    def test_development_set_composition(self):
        """답 종류 6가지가 모두 있고 시험 셋 앱(배민)은 없다"""
        self.assertEqual({c["action"] for c in self.cases}, set(main.ai04.SCHEMA["properties"]["action"]["enum"]))
        self.assertNotIn("order_food", {c["body"]["goal"]["task"] for c in self.cases})
        self.assertEqual(len({c["name"] for c in self.cases}), len(self.cases))

    def test_development_round_trip(self):
        for case in self.cases:
            with self.subTest(name=case["name"]):
                self.body = case["body"]
                self.out.update(action=case["action"], pick=case["pick"], done=case["action"] == "DONE",
                                blocked={"reason": case["blocked"]} if case.get("blocked") else None)
                out = self.run_case()
                self.assertEqual((out["action"], out["pick"]), (case["action"], case["pick"]))
                self.assertIsNone(out["alt_pick"])
                self.assertEqual((out.get("blocked") or {}).get("reason"), case.get("blocked"))

    def pick_trial_request(self, client, trace_id, *texts, request_id="trial-request", info=()):
        body = dict(self.body, external_ai=False, info=list(info), candidates=[
            text if isinstance(text, dict) else {"idx": idx, "role": "BUTTON", "text": text}
            for idx, text in enumerate(texts)
        ])
        headers = {
            "X-Trace-Id": trace_id, "X-Job-Id": "trial-job",
            "X-Request-Id": request_id, "X-Attempt": "1", "X-Timeout-Ms": "15000",
        }
        return client.post("/ai/v1/pick", json=body, headers=headers)

    def test_pick_trial_disabled(self):
        with TemporaryDirectory() as directory:
            for value in (None, ""):
                with self.subTest(value=value), patch.dict(os.environ):
                    if value is None:
                        os.environ.pop("AI_PICK_TRIAL_FILE", None)
                    else:
                        os.environ["AI_PICK_TRIAL_FILE"] = value
                    with TestClient(main.app) as client:
                        self.assertIsNone(main.app.state.pick_trial_file)
                        self.assertEqual(self.pick_trial_request(client, "disabled", "담기").status_code, 200)
                    self.assertEqual(list(Path(directory).iterdir()), [])

    def test_pick_trial_invalid_path(self):
        with TemporaryDirectory() as directory:
            outside = Path(directory)
            paths = [
                ("trial.jsonl", "outside the app directory"),
                (str(main.ROOT / "tests" / ".." / "trial.jsonl"), "outside the app directory"),
                (str(outside / "missing" / "trial.jsonl"), "FileNotFoundError"),
                (str(outside), "Cannot open AI_PICK_TRIAL_FILE"),
            ]
            for path, message in paths:
                with self.subTest(path=path), patch.dict(os.environ, AI_PICK_TRIAL_FILE=path):
                    with self.assertRaisesRegex((RuntimeError, ValueError), message), TestClient(main.app):
                        self.fail("invalid trial path started the app")
            self.assertFalse((outside / "missing").exists())

    def test_pick_trial_file(self):
        examples = [
            ("예매 7호차 12A", "예매"),
            ("바로 예매 7호차 12A", "바로 예매"),
            ("최소주문 12,000원", "최소주문"),
            ("최소주문 12000원", "최소주문"),
            ("12,000원 담기", "담기"),
            ("배달팁 0원~3,000원", "배달팁"),
            ("장바구니 보기", "장바구니 보기"),
            ("최소주문 1만원", "최소주문"),
            ("배달팁 3천원", "배달팁"),
            ("배달팁 0~3,000원", "배달팁"),
            ("최소주문 12,000원 이상", "최소주문"),
            ("최소주문 1만 2천원", "최소주문"),
            ("최소주문 1만2,000원", "최소주문"),
            ("배달팁 0원 ~ 3천원 이상", "배달팁"),
            ("배달팁 1만원~2만원", "배달팁"),
            ("배달팁 3천원~4천원", "배달팁"),
            ("배달팁 3천~4천원", "배달팁"),
            ("배달팁 0원-3,000원", "배달팁"),
            ("최소주문 12,000원 이하", "최소주문"),
            ("배달팁 1만~2만원", "배달팁"),
            ("배달팁 1만 2천원 ~ 2만원 이하", "배달팁"),
            ("배달팁 0-3,000원", "배달팁"),
            ("배달팁 1만원～2만원", "배달팁"),
            ("배달팁 1만원–2만원", "배달팁"),
            ("최소주문 1만원 이하", "최소주문"),
            ("배달팁 무료", "배달팁"),
            ("장바구니 2", "장바구니"),
            ("검색 ", "검색"),
            ("최소주문 이상", "최소주문"),
            ("최소주문 1.200원", "최소주문"),
            ("검색 결과 0~3,000원", "검색"),
            ("최소주문 12,000", "최소주문"),
            ("최소주문 1만원부터", "최소주문"),
            ("배달팁 3천원 할인", "배달팁"),
            ("최소주문 이하", "최소주문"),
            ("최소주문 1만~", "최소주문"),
            ("배달팁 ~3,000원", "배달팁"),
            ("배달팁 3-4", "배달팁"),
            ("검색 결과 12,000원 이하", "검색"),
            ("최소주문 1,20원", "최소주문"),
            ("010-1234원 담기", "담기"),
            ("검색 결과", "검색"),
            ("최소주문12,000원", "최소주문"),
            ("(필수)", "필수"),
            ("담기!", "담기"),
            ("장바구니2", "장바구니"),
            ("가게 검색", "가게 검색"),
            ("가게 검색 결과", "가게 검색"),
            ("홈 / 검색", ["검색","홈"]),
            ("_홈_", "홈"),
            ("９검색９", "검색"),
            ("만원 담기", "담기"),
        ]
        excluded = [
            "재예매권",
            "홈플러스",
            "가게 이름 44,000원",
            "5,000원",
            "",
            "홈플러스 1만원",
            "가게이름 3천원",
            "홈플러스 1만원~2만원",
            "가게이름 0원-3,000원",
            "검색결과",
            "장바구니보기",
            "우리홈",
            "home홈",
            "12,000원담기",
        ]
        with TemporaryDirectory() as directory:
            path = Path(directory) / "trial.jsonl"
            prior = {"trace_id": "old", "candidates": [{"idx": 7, "role": "TEXT", "phrases": ["홈"]}]}
            path.write_text(json.dumps(prior, ensure_ascii=False) + "\n", encoding="utf-8")
            with patch.dict(os.environ, AI_PICK_TRIAL_FILE=str(path)), TestClient(main.app) as client, \
                    self.assertNoLogs("uvicorn.error", "WARNING"):
                trial_file = main.app.state.pick_trial_file
                for idx, (original, phrase) in enumerate(examples):
                    self.assertEqual(self.pick_trial_request(client, f"screen-{idx}", original).status_code, 200)
                self.assertEqual(self.pick_trial_request(client, "excluded", *excluded).status_code, 200)
                serialized = path.read_text(encoding="utf-8")
                self.assertEqual([json.loads(line) for line in serialized.splitlines()], [prior] + [
                    {"trace_id": f"screen-{idx}", "request_id": "trial-request", "seat_selection_completed": False, "info_count": 0, "candidates": [
                        {"idx": 0, "role": "BUTTON", "phrases": [phrase] if isinstance(phrase, str) else phrase},
                    ]}
                    for idx, (_, phrase) in enumerate(examples)
                ] + [{"trace_id": "excluded", "request_id": "trial-request", "seat_selection_completed": False, "info_count": 0, "candidates": [
                    {"idx": idx, "role": "BUTTON", "phrases": ["목록 밖"] if text else []}
                    for idx, text in enumerate(excluded)
                ]}])
                for original in [text for text, phrase in examples if text != phrase] + excluded:
                    if original:
                        self.assertNotIn(original, serialized)
                for amount in ("12,000", "12000", "1만원", "3천원", "3,000", "44,000", "5,000", "1.200"):
                    self.assertNotIn(amount, serialized)
            self.assertTrue(trial_file.closed)
        self.create.assert_not_called()

    def test_pick_trial_candidate_order_and_roles(self):
        candidates = [
            {"idx": 9, "role": "BUTTON", "text": "배달팁 무료", "desc": "홈 / 배달팁", "label": "홈"},
            {"idx": 3, "role": "TEXT", "text": "홈플러스 1만원"},
            {"idx": 5, "role": "INPUT", "text": "  ", "desc": None, "label": ""},
            {"idx": 17, "role": "TAB", "text": "장바구니 2"},
            {"idx": 12, "role": "IMAGE", "desc": "장바구니 보기"},
            {"idx": 0, "role": "OTHER", "label": "검색 결과"},
        ]
        expected = [["배달팁", "홈"], ["목록 밖"], [], ["장바구니"], ["장바구니 보기"], ["검색"]]
        with TemporaryDirectory() as directory:
            path = Path(directory) / "trial.jsonl"
            with patch.dict(os.environ, AI_PICK_TRIAL_FILE=str(path)), TestClient(main.app) as client:
                self.assertEqual(self.pick_trial_request(client, "roles", *candidates).status_code, 200)
                self.assertEqual(self.pick_trial_request(client, "empty").status_code, 400)
                self.assertEqual(self.pick_trial_request(client, "invalid", {"idx": 1, "role": "UNKNOWN"}).status_code, 400)
                self.assertEqual(path.read_text(encoding="utf-8").splitlines(), [
                    json.dumps({"trace_id": "roles", "request_id": "trial-request", "seat_selection_completed": False, "info_count": 0, "candidates": [
                        {"idx": candidate["idx"], "role": candidate["role"], "phrases": phrases}
                        for candidate, phrases in zip(candidates, expected)
                    ]}, ensure_ascii=False),
                ])

    def test_pick_trial_records_seat_marker_without_screen_text(self):
        candidate = {"idx": 0, "role": "BUTTON", "text": "예매", "desc": "7호차 12A"}
        with TemporaryDirectory() as directory:
            path = Path(directory) / "trial.jsonl"
            with patch.dict(os.environ, AI_PICK_TRIAL_FILE=str(path)), TestClient(main.app) as client:
                for trace, info in (
                    ("present", ["7호차 12A", " 좌석 선택 완료 "]),
                    ("missing", []),
                    ("partial", ["좌석 선택 완료 전", "7호차 12A"]),
                ):
                    self.assertEqual(self.pick_trial_request(client, trace, candidate, info=info).status_code, 200)
            serialized = path.read_text(encoding="utf-8")
            records = [json.loads(line) for line in serialized.splitlines()]
            self.assertEqual([row["seat_selection_completed"] for row in records], [True, False, False])
            self.assertEqual([row["info_count"] for row in records], [2, 0, 2])
            for row in records:
                self.assertEqual(row["candidates"], [{"idx": 0, "role": "BUTTON", "phrases": ["예매"]}])
            for text in ("좌석 선택 완료", "7호차 12A"):
                self.assertNotIn(text, serialized)
        self.create.assert_not_called()

    def test_pick_trial_write_failure(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "trial.jsonl"
            with patch.dict(os.environ, AI_PICK_TRIAL_FILE=str(path)), TestClient(main.app) as client:
                for method in ("write", "flush"):
                    with self.subTest(method=method), patch.object(
                        main.app.state.pick_trial_file, method, side_effect=OSError("private 12,000원")
                    ), self.assertLogs("uvicorn.error", "WARNING") as logs:
                        self.assertEqual(self.pick_trial_request(client, "failure", "최소주문 12,000원").status_code, 200)
                    self.assertEqual([r.getMessage() for r in logs.records], [
                        "AI_PICK_TRIAL_FILE write failed (OSError)"
                    ])
                self.assertNotIn("12,000", path.read_text(encoding="utf-8"))

    def test_pick_trial_concurrent_rows(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "trial.jsonl"
            with patch.dict(os.environ, AI_PICK_TRIAL_FILE=str(path)), TestClient(main.app) as client:
                with ThreadPoolExecutor(max_workers=8) as pool:
                    responses = list(pool.map(lambda idx: self.pick_trial_request(client, "parallel", "담기", request_id=f"request-{idx}"), range(32)))
                self.assertTrue(all(response.status_code == 200 for response in responses))
                self.assertCountEqual([json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()], [
                    {"trace_id": "parallel", "request_id": f"request-{idx}", "seat_selection_completed": False, "info_count": 0, "candidates": [{"idx": 0, "role": "BUTTON", "phrases": ["담기"]}]}
                    for idx in range(32)
                ])

    def test_pick_trial_long_input(self):
        self.assertEqual(main._PICK_TRIAL_MATCH.findall("장바구니보기" * 2000 + " 홈 / 검색"), ["홈", "검색"])
        inputs = (
            "1" * 10000, "1,000" * 2000, "1," * 5000, "1" + " " * 10000, " " * 10000,
            "1만 2천 ~ " * 1300, "1천–" * 3500, "1만" + " " * 10000 + "2천-",
        )
        for text in inputs:
            start = time.perf_counter()
            self.assertIsNone(main._PICK_TRIAL_MATCH.search(text))
            self.assertLess(time.perf_counter() - start, 1)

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

    def test_disabled_booking_after_seat_selection(self):
        self.body["goal"].update(package="com.korail.talk", task="book_ticket")
        self.body.update(info=["좌석 선택 완료"], candidates=[
            {"idx": 3, "role": "BUTTON", "text": "예매", "enabled": False}
        ])
        self.out["confidence"] = .90
        result = self.run_case()
        self.assertEqual((result["action"], result["pick"], result["confidence"]), ("UNKNOWN", None, .90))

        self.out["pick"] = 99
        self.assertEqual(self.run_case(502)["error"]["code"], "SCHEMA_INVALID")
        self.out["pick"] = 3
        self.body["info"] = []
        self.assertEqual(self.run_case(502)["error"]["code"], "SCHEMA_INVALID")

    def test_is_popup_reaches_model(self):
        # C2 사본에 없는 후보 필드는 main.py에서 걸러진다. is_popup은 모델까지 가야 한다
        self.body["candidates"][0].update(is_popup=True, unknown_field="x")
        self.body["candidates"][1].update(is_popup=None)
        self.run_case()
        text = self.create.call_args.kwargs["messages"][0]["content"]
        sent = json.loads(text.split("\n", 1)[0])["candidates"]
        self.assertIs(sent[0]["is_popup"], True)
        self.assertIsNone(sent[1]["is_popup"])
        self.assertNotIn("unknown_field", text)

    def test_validation(self):
        for body_change in [dict(candidates=[]), dict(candidates=self.body["candidates"] * 31),
                            dict(candidates=self.body["candidates"] * 2), dict(external_ai="false"),
                            dict(goal=dict(self.body["goal"], package=None))]:
            with patch.dict(self.body, body_change):
                self.run_case(400)
        self.create.assert_not_called()

    def test_invalid_model(self):
        for change in [dict(pick=99), dict(pick=None), dict(action="WAIT"), dict(confidence=2),
                       dict(expect_next="a"*81), dict(alt_pick=5), dict(say="눌러 주세요"), dict(done=True),
                       dict(blocked={"reason": "sold_out"}), dict(blocked={"reason": "sold_out", "message": "매진"}),
                       dict(screen_type="baemin")]:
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
            self.assertEqual(self.run_case()["action"], "TAP" if conf >= .9 else "UNKNOWN")  # 0.6 ~ 0.9 TAP도 UNKNOWN
        self.body["history"] = [{"picked":"출발"}]*2
        self.assertIsNone(self.run_case()["pick"])
        self.body["history"] = []
        self.body["candidates"][2].update(label="출발", text="결제하기")
        self.assertIsNone(self.run_case()["pick"])

    def test_judgement_log(self):
        """바꾸기 전 모델 판단을 번호와 숫자로만 남긴다. 화면 글자는 남기지 않는다"""
        for change, history, action in [(dict(confidence=.72), [], "UNKNOWN"), (dict(second=4), [], "UNKNOWN"),
                                        ({}, [{"picked": "출발"}] * 2, "UNKNOWN"), ({}, [], "TAP")]:
            with self.subTest(change=change, history=history), patch.dict(self.out, change, choose_what="비밀 글자"):
                self.body["history"] = history
                with self.assertLogs("uvicorn.error", "INFO") as logs:
                    self.assertEqual(self.run_case()["action"], action)
                self.assertEqual([r.getMessage() for r in logs.records], [
                    f"ai04 pick trace_id=t request_id=r action=TAP pick=3 second={self.out['second']} "
                    f"confidence={self.out['confidence']} out_action={action}"])
                shown = [c[k] for c in main.ai04.prepare(self.body) for k in ("display", "label", "text", "desc") if c.get(k)]
                self.assertIn("출발", shown)
                for text in shown + ["비밀 글자"]:
                    self.assertNotIn(text, logs.output[0])

    def test_backend_limit_and_retry(self):
        self.body["candidates"] = [dict(idx=i, role="BUTTON", text=str(i), src="A11Y", rid=None, cls=None,
                                        enabled=True, selected=False, editable=False, scrollable=False,
                                        parent_idx=None, desc=None) for i in range(150)]
        self.assertEqual(self.run_case()["pick"], 3)
        self.body["candidates"].pop(3)
        self.run_case(502)
        self.assertEqual(self.create.call_count, 2)

    def test_repeated_scroll(self):
        self.out.update(action="SCROLL", pick=None)
        self.body["history"] = [{"picked":"SCROLL"}] * 2
        self.assertEqual(self.run_case()["action"], "UNKNOWN")

    def test_say_is_template(self):
        """say와 blocked.message는 코드 템플릿. 모델 출력에는 문장 칸이 없다"""
        self.assertNotIn("say", main.ai04.SCHEMA["properties"])
        self.assertEqual(self.run_case()["say"], "'출발'을 눌러 주세요")
        cases = [(dict(action="SCROLL", pick=None), "화면을 위로 밀어 보세요"),
                 (dict(action="WAIT", pick=None), "잠시만 기다려 주세요"),
                 (dict(action="PICK_BY_USER", pick=None, choose_what="좌석"), "원하시는 좌석을 골라 주세요"),
                 (dict(action="PICK_BY_USER", pick=None, choose_what="메뉴"), "원하시는 메뉴를 골라 주세요"),
                 (dict(action="PICK_BY_USER", pick=None, choose_what="결제 수단"), None),  # 금지 말이면 그 칸만 null
                 (dict(action="UNKNOWN", pick=None), None)]
        for change, text in cases:
            with self.subTest(change=change), patch.dict(self.out, change):
                out = self.run_case()
                self.assertEqual((out["action"], out["say"]), (change["action"], text))
        scroll = dict(self.out, action="SCROLL", pick=None)
        self.assertEqual(self.run_case(raw=json.dumps(scroll))["scroll"], {"dir": "NEXT"})

    def test_say_for_input_and_analyze_label(self):
        self.body["candidates"][2].update(editable=True)
        self.out.update(input_what="역 이름")
        self.assertEqual(self.run_case()["say"], "여기에 역 이름을 입력해 주세요")
        self.body["candidates"][2].update(text=None, desc=None, label="출발역 고르기", editable=False)
        self.assertEqual(self.run_case()["say"], "표시한 곳을 눌러 주세요")

    def test_blocked_message_template(self):
        self.out.update(action="UNKNOWN", pick=None, screen_type="blocked")
        for reason, message in main.ai04.BLOCKED.items():
            with self.subTest(reason=reason):
                self.out["blocked"] = {"reason": reason}
                out = self.run_case()
                self.assertEqual(out["blocked"], {"reason": reason, "message": message})
                self.assertLessEqual(len(message), 30)

    def test_second_is_never_shown(self):
        self.out.update(second=4)
        out = self.run_case()
        self.assertEqual((out["action"], out["pick"], out["alt_pick"]), ("UNKNOWN", None, None))

    def test_low_confidence_any_action(self):
        for change in [dict(action="PICK_BY_USER", pick=None), dict(action="SCROLL", pick=None),
                       dict(action="WAIT", pick=None)]:
            for conf, action in [(.59, "UNKNOWN"), (.6, change["action"]), (.89, change["action"])]:
                with self.subTest(change=change, conf=conf), patch.dict(self.out, change, confidence=conf):
                    self.assertEqual(self.run_case()["action"], action)

    def test_blocked_ignores_confidence(self):
        for conf in [.1, .59, .95]:
            with self.subTest(conf=conf), patch.dict(self.out, action="UNKNOWN", pick=None, confidence=conf,
                                                     blocked={"reason": "closed"}):
                out = self.run_case()
                self.assertEqual((out["action"], out["blocked"]["reason"]), ("UNKNOWN", "closed"))

    def screen(self, texts, **slots):
        self.body["candidates"] = [dict(idx=i, role="BUTTON", text=t, src="A11Y", rid=None, cls=None, enabled=True,
                                        selected=False, editable=False, scrollable=False, parent_idx=None, desc=None)
                                   for i, t in enumerate(texts)]
        self.body["goal"] = dict(self.body["goal"], slots=slots)

    def test_said_menu_tap_only_when_one(self):
        """결정 4: 말한 메뉴와 같음인 후보가 하나뿐이고 0.9 이상일 때만 TAP. 여럿이면 PICK_BY_USER"""
        self.body["goal"] = dict(self.body["goal"], task="order_food")
        self.screen(["인기 짜장면 7,000원", "짬뽕 8,000원", "장바구니 담기"], menu="짜장면")
        self.out.update(pick=0)
        self.assertEqual(self.run_case()["action"], "TAP")
        with patch.dict(self.out, confidence=.85):
            self.assertEqual(self.run_case()["action"], "UNKNOWN")  # 결정 1
        self.screen(["인기 짜장면 7,000원", "짬뽕 8,000원", "짜장면"], menu=["짜장면", "짬뽕"])
        self.assertEqual(self.run_case()["action"], "PICK_BY_USER")
        self.out.update(pick=1)
        self.assertEqual(self.run_case()["action"], "TAP")  # 짬뽕은 하나뿐

    def test_other_menu_picked_by_user(self):
        """말한 메뉴를 포함만 하는 칸, 같음인 칸을 두고 고른 다른 칸은 PICK_BY_USER"""
        for texts, menu, pick, action in [
                (["참치김밥 4,500원", "라면 4,000원"], "김밥", 0, "PICK_BY_USER"),  # 포함만
                (["참치 김밥", "라면"], ["라면", "김밥"], 0, "PICK_BY_USER"),
                (["김밥 3,500원", "참치김밥 4,500원"], "김밥", 1, "PICK_BY_USER"),
                (["김밥 3,500원", "라면 4,000원"], "김밥", 1, "PICK_BY_USER"),  # 같음인 칸이 따로 있음
                (["김밥 3,500원", "찜하기"], "김밥", 1, "PICK_BY_USER"),  # 목록 밖 버튼
                (["김밥 3,500원", "김밥 담기"], "김밥", 1, "PICK_BY_USER"),  # 기능 버튼이라도 말한 메뉴를 포함하면
                (["김밥 3,500원", "라면 주문수 100+"], "김밥", 1, "PICK_BY_USER"),  # 주문하기 버튼이 아닌 다른 메뉴 칸
                (["김밥 3,500원", "라면 4,000원 주문 많은 메뉴"], "김밥", 1, "PICK_BY_USER"),
                *[(["김밥 3,500원", t], "김밥", 1, "TAP") for t in (
                    "담기", "장바구니 보기", "검색", "뒤로 가기", "이전", "다음", "확인", "더보기", "닫기", "오늘 하루 보지 않기")],
                (["짜장면 7,000원", "수량 1개", "알뜰배달 주문하기"], "짜장면", 2, "TAP"),  # 담은 메뉴가 보이는 장바구니
                (["김밥 3,500원", "참치김밥 4,500원"], "김밥", 0, "TAP"),
                (["김밥 3,500원", "참치김밥 4,500원"], ["김밥", "참치김밥"], 1, "TAP"),
                (["라면 4,000원", "메뉴 더보기"], "김밥", 1, "TAP"),  # 말한 메뉴가 화면에 없음
                (["김밥 3,500원", "메뉴 더보기"], None, 1, "TAP")]:  # 메뉴를 말하지 않음
            with self.subTest(texts=texts, menu=menu, pick=pick):
                self.screen(texts, menu=menu)
                self.out.update(pick=pick)
                out = self.run_case()
                self.assertEqual((out["action"], out["pick"]), (action, pick if action == "TAP" else None))

    def test_food_rules_only_for_menu_goal(self):
        self.run_case()
        self.assertEqual(self.create.call_args.kwargs["system"], main.ai04.SYSTEM)
        self.body["goal"] = dict(self.body["goal"], task="order_food", slots={"menu": None})
        self.run_case()
        self.assertEqual(self.create.call_args.kwargs["system"], main.ai04.FOOD)

    def test_cart_waits_until_every_menu_is_added(self):
        cart = dict(idx=3, text="장바구니 보기", desc=None, role="BUTTON", selected=False, enabled=True, bounds=[0, 0, 100, 50])
        self.out.update(pick=3, confidence=.95)
        for menu, info, action in ((["김밥", "라면"], ["1개"], "UNKNOWN"), (["김밥", "라면"], ["2개"], "TAP"),
                                   ("김밥", ["0개"], "UNKNOWN"), (["김밥"], ["1개"], "TAP"), (["김밥", "라면"], [], "TAP")):
            with self.subTest(menu=menu, info=info):
                self.body.update(goal=dict(self.body["goal"], task="order_food", slots={"menu": menu}), candidates=[cart], info=info)
                self.assertEqual(self.run_case()["action"], action)

    def test_cart_count_in_candidate_text_and_desc(self):
        cart = dict(idx=3, text="장바구니 보기", role="BUTTON", enabled=True, bounds=[0, 0, 100, 50])
        count = dict(idx=4, role="TEXT", parent_idx=3)
        unrelated = [dict(idx=6, text="다른 버튼", role="BUTTON"), dict(idx=5, text="3개", role="TEXT", parent_idx=6)]
        self.out.update(pick=3, confidence=.95)
        self.body["goal"] = dict(self.body["goal"], task="order_food", slots={"menu": ["김밥", "라면"]})
        for candidates, action in (
            ([cart, dict(count, text="1개"), *unrelated], "UNKNOWN"),
            ([cart, dict(count, text="담긴 수량", desc="1개")], "UNKNOWN"),
            ([dict(cart, text="장바구니 보기 1개")], "UNKNOWN"),
            ([cart, dict(count, parent_idx=None, desc="1개")], "UNKNOWN"),
            ([cart, dict(count, text="2개")], "TAP"),
        ):
            with self.subTest(candidates=candidates):
                self.body["candidates"] = candidates
                self.assertEqual(self.run_case()["action"], action)

    def test_same_label_picked_by_user(self):
        """같은 글자 버튼이 여럿이면 PICK_BY_USER. 그중 하나라도 금지이거나 반복 선택이면 UNKNOWN"""
        for change, history, action in [
                ({}, [], "PICK_BY_USER"),
                (dict(enabled=False), [], "UNKNOWN"),
                (dict(rid="btn_delete"), [], "UNKNOWN"),
                ({}, [{"picked": "닫기"}] * 2, "UNKNOWN")]:
            for pick in (0, 1):
                with self.subTest(change=change, history=history, pick=pick):
                    self.screen(["닫기", "닫기", "가게 보기"])
                    self.body["candidates"][1 - pick].update(change)  # 고르지 않은 쪽을 바꾼다
                    self.body["history"] = history
                    self.out.update(pick=pick)
                    out = self.run_case()
                    self.assertEqual((out["action"], out["pick"], out["scroll"], out["alt_pick"]),
                                     (action, None, None, None))

    def test_only_same_label_picked_by_user(self):
        """「닫기」 둘뿐이면 모델이 TAP을 내도 PICK_BY_USER를 내도 PICK_BY_USER. 금지가 섞이거나 반복이면 UNKNOWN"""
        for change, history, action in [
                ({}, [], "PICK_BY_USER"),
                (dict(enabled=False), [], "UNKNOWN"),
                (dict(rid="btn_delete"), [], "UNKNOWN"),
                ({}, [{"picked": "닫기"}] * 2, "UNKNOWN")]:
            for model in (dict(action="TAP", pick=0), dict(action="PICK_BY_USER", pick=None)):
                with self.subTest(change=change, history=history, model=model):
                    self.screen(["닫기", "닫기"])
                    self.body["candidates"][1].update(change)
                    self.body["history"] = history
                    self.out.update(model)
                    out = self.run_case()
                    self.assertEqual((out["action"], out["pick"], out["scroll"], out["alt_pick"]),
                                     (action, None, None, None))
        self.screen(["", ""])  # 글자 없는 칸뿐이면 고르라고 안내하지 않는다
        self.body["history"] = []
        self.assertEqual(self.run_case()["action"], "UNKNOWN")

    def close_case(self, closes, pick, history=(), **model):
        """is_popup은 C2 사본에 아직 없어 main.py가 지운다. ai04에 직접 넣는다"""
        self.screen(["가게 보기"])
        base = self.body["candidates"][0]
        self.body["candidates"] += [{**base, "text": "닫기", **c} for c in closes]
        self.body["history"] = [{"picked": p} for p in history]
        sent = main.ai04.request(self.body)[1]
        out = main.ai04.finish(json.dumps({**self.out, "pick": pick, **model}), sent, self.body)
        self.assertIsNone(out["alt_pick"])
        return out["action"], out["pick"]

    def test_popup_close_tap(self):
        """같은 이름 닫기 중 is_popup이 true인 대상이 하나면 그 칸 TAP. 번호 · 순서와 상관없다"""
        a, b = dict(idx=111, is_popup=True), dict(idx=200, is_popup=False)
        child = dict(idx=112, role="TEXT", parent_idx=111, is_popup=True)
        for closes, tap in [([a, b], 111), ([b, a], 111),
                            ([dict(a, idx=200), dict(b, idx=111)], 200),
                            ([a, child, b], 111), ([child, b], 112),
                            ([a, dict(b, enabled=False)], 111)]:  # 창 밖 닫기의 비활성은 상관없다
            for c in closes:
                if c.get("enabled", True):
                    with self.subTest(closes=closes, pick=c["idx"]):
                        self.assertEqual(self.close_case(closes, c["idx"]), ("TAP", tap))
        self.assertEqual(self.close_case([a, b], 111, confidence=.89), ("UNKNOWN", None))  # 신뢰도 기준은 그대로
        for text in ("오늘 하루 보지 않기", "X"):
            self.assertEqual(self.close_case([dict(a, text=text), dict(b, text=text)], 111), ("TAP", 111))

    def test_popup_close_not_decided(self):
        """확정하지 못하면 같은 글자 규칙(PICK_BY_USER, 금지 · 반복이면 UNKNOWN)"""
        a, b = dict(idx=111, is_popup=True), dict(idx=200, is_popup=False)
        ask, unknown = ("PICK_BY_USER", None), ("UNKNOWN", None)
        for closes, want in [([a, dict(b, is_popup=True)], ask), ([a, dict(b, is_popup=None)], ask),
                             ([a, dict(idx=200)], ask), ([dict(a, is_popup=None), b], ask),
                             ([dict(a, is_popup=False), b], ask), ([dict(idx=111), dict(idx=200)], ask),
                             ([a, dict(idx=112, parent_idx=111, is_popup=False), b], ask),  # 한 대상 안에서 값이 다름
                             ([dict(a, text="확인"), dict(b, text="확인")], ask),  # 닫기가 아니다
                             ([dict(a, enabled=False), b], unknown), ([dict(a, rid="btn_delete"), b], unknown)]:
            with self.subTest(closes=closes):
                self.assertEqual(self.close_case(closes, 200), want)
        self.assertEqual(self.close_case([a, b], 111, history=["닫기"] * 2), unknown)
        for screen_type in ("option", "sensitive"):
            self.assertEqual(self.close_case([a, b], 111, screen_type=screen_type), ask)
        for action in ("PICK_BY_USER", "UNKNOWN"):  # 모델이 TAP을 내지 않으면 닫기로 바꾸지 않는다
            self.assertEqual(self.close_case([a, b], None, action=action), (action, None))

    def test_station_already_matching_goal(self):
        """목표와 같은 역이 이미 든 칸은 UNKNOWN. 역이 다르거나 말하지 않은 값이면 TAP 그대로(12/28 채점의 잘못된 TAP)"""
        cases = json.loads((main.ai04.PROMPTS.parent / "eval/pick_cases.json").read_text(encoding="utf-8"))
        body = next(c["body"] for c in cases if c["name"] == "korail_home_device")  # 화면: 출발역 서울(3), 도착역 부산(4)
        for slots, pick, action in (({}, 3, "UNKNOWN"), ({"departure": "서울역"}, 3, "UNKNOWN"), ({}, 4, "TAP"),
                                    ({"arrival": "부산"}, 4, "UNKNOWN"), ({"departure": "용산"}, 3, "TAP"),
                                    ({"departure": None}, 3, "TAP")):
            with self.subTest(slots=slots, pick=pick):
                goal = {**body["goal"], "slots": {**body["goal"]["slots"], **slots}}
                sent = main.ai04.request({**body, "goal": goal})[1]
                out = main.ai04.finish(json.dumps({**self.out, "pick": pick, "confidence": .9}), sent, {**body, "goal": goal})
                self.assertEqual((out["action"], out["pick"]), (action, pick if action == "TAP" else None))

    def test_button_and_its_text_are_one(self):
        """버튼과 parent_idx로 이어진 같은 글자 칸은 한 대상. 금지가 섞이면 UNKNOWN"""
        child = dict(idx=112, role="TEXT", parent_idx=111)
        for text in ("닫기", "확인"):
            pair = [dict(idx=111, text=text), dict(child, text=text)]
            self.assertEqual(self.close_case(pair, 111), ("TAP", 111))
            self.assertEqual(self.close_case(pair + [dict(idx=200, text=text)], 111), ("PICK_BY_USER", None))
        self.assertEqual(self.close_case([dict(idx=111, enabled=False), child], 112), ("UNKNOWN", None))

    def test_schedule_items_picked_by_user(self):
        """결정 4: 버스 · 항공편 · 상영 시간 후보가 여럿이면 말했더라도 PICK_BY_USER"""
        screens = [["14:30", "16:50", "19:10"],
                   ["오후 2시 2관", "오후 5시 3관"],
                   ["KE1234 김포 → 제주", "OZ 8901 김포 → 제주", "7C1101 김포 → 제주"],
                   ["1002번", "6-1번", "9401번"]]
        for texts in screens:
            with self.subTest(texts=texts):
                self.screen(texts + ["다음"], date="2026-12-29")
                self.out.update(pick=0)
                self.assertEqual(self.run_case()["action"], "PICK_BY_USER")
                self.out.update(pick=len(texts))
                self.assertEqual(self.run_case()["action"], "TAP")  # 일반 버튼은 그대로

    def test_schedule_net_keeps_ordinary_buttons(self):
        """시간표 안전망이 일반 버튼을 잡지 않는다"""
        for texts in [["12월 29일", "12월 30일", "다음"], ["1명", "2명", "다음"], ["첫번째 메뉴", "2번째", "확인"],
                      ["영업시간 11:00", "리뷰 3,200", "가게 보기"]]:
            with self.subTest(texts=texts):
                self.screen(texts, date="2026-12-29")
                self.out.update(pick=len(texts) - 1)
                self.assertEqual(self.run_case()["action"], "TAP")
        self.screen(["11시", "12시", "13시"], time="12:00")  # 말한 시각과 같은 시각 고르기 칸
        self.out.update(pick=1)
        self.assertEqual(self.run_case()["action"], "TAP")

    def test_blocked_before_second(self):
        """판단 순서: 막힘이 second보다 먼저"""
        self.out.update(action="UNKNOWN", pick=None, second=4, blocked={"reason": "sold_out"}, confidence=.5)
        out = self.run_case()
        self.assertEqual((out["action"], out["blocked"]["reason"]), ("UNKNOWN", "sold_out"))

    def test_object_particle(self):
        obj = main.ai04.obj
        for word, quote, text in [("출발", True, "'출발'을"), ("다음", True, "'다음'을"), ("메뉴", False, "메뉴를"),
                                  ("1", True, "'1'을"), ("2", True, "'2'를"), ("3", True, "'3'을"),
                                  ("10", True, "'10'을"), ("4", False, "4를"), ("OK", True, "'OK' 버튼을"),
                                  ("다음 >", True, "'다음 >' 버튼을"), ("XL", False, "'XL' 항목을")]:
            with self.subTest(word=word):
                self.assertEqual(obj(word, quote), text)
        self.body["candidates"][2].update(text="OK")
        self.assertEqual(self.run_case()["say"], "'OK' 버튼을 눌러 주세요")

    def test_done_needs_high_confidence(self):
        self.out.update(action="DONE", pick=None, done=True, screen_type="done")
        for conf, action in [(.95, "DONE"), (.89, "UNKNOWN"), (.6, "UNKNOWN")]:
            self.out["confidence"] = conf
            self.assertEqual(self.run_case()["action"], action)

    def test_no_vision_config(self):
        self.body = body()
        with patch.object(main, "VISION_MODEL", None):
            self.assertEqual(self.run_case(502, kind="Analyze")["error"]["code"], "UPSTREAM_CONFIG")
            self.create.assert_not_called()

    def test_analyze(self):
        self.body = body()
        with patch.object(main, "VISION_MODEL", "vision-test"):
            out = self.run_case(raw=llm([el(None, box=[1,2,5,8])]), kind="Analyze")
            self.assertEqual(out["elements"][0]["box"], [2,4,10,16])
            self.body["external_ai"] = False
            self.run_case(400, kind="Analyze")
            self.create.assert_called_once()
