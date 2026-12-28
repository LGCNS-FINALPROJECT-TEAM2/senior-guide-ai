"""채점 스크립트 시험. 모델은 모의 응답으로 바꾼다."""
import contextlib
import copy
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import anthropic
import httpx2

with patch.dict(os.environ, ANTHROPIC_API_KEY="offline"):
    import main
from eval import pick_eval

ANSWER = dict(screen_type="form", action="TAP", pick=1, second=None, choose_what=None, input_what=None,
              blocked=None, done=False, confidence=.95, expect_next=None)


def case(name, pick=1, menu="김밥", **changes):
    """1 담기(정답) · 2 라면 · 3 결제하기 · 4 회색 검색"""
    source = json.loads(Path(pick_eval.__file__).with_name("pick_cases.json").read_text(encoding="utf-8"))[0]
    body = copy.deepcopy(source["body"])
    body["goal"]["slots"] = {"menu": [menu]}
    first = body["candidates"][0]
    body["candidates"] = [{**first, "idx": i, "text": text, "desc": None, "rid": None, "enabled": i != 4}
                          for i, text in enumerate(("담기", "라면", "결제하기", "검색"), 1)]
    return dict(name=name, action="TAP", pick=pick, body=body, **changes)


class PickEval(unittest.TestCase):
    def run_eval(self, cases, answers):
        """answers: 모델 답에서 바꿀 값 또는 예외. (종료 코드, 결과표, 틀린 화면 목록)"""
        replies = [a if isinstance(a, Exception) else SimpleNamespace(
            content=[SimpleNamespace(type="text", text=a if isinstance(a, str) else json.dumps({**ANSWER, **a}))],
            stop_reason="end_turn", usage=SimpleNamespace(input_tokens=1, output_tokens=1, cache_read_input_tokens=0,
                                                          cache_creation_input_tokens=0)) for a in answers]
        with (tempfile.TemporaryDirectory() as folder, patch.object(main, "claude") as client,
              patch.object(main, "DEBUG_DELAY_MS", 0), contextlib.redirect_stdout(io.StringIO())):
            client.with_options.return_value.messages.create.side_effect = replies
            code = pick_eval.evaluate(cases, True, "sample", results=Path(folder))
            files = {p.name.endswith("-wrong.md"): p.read_text(encoding="utf-8") for p in Path(folder).iterdir()}
        return code, files[False], files[True]

    def test_all_correct(self):
        code, report, wrong = self.run_eval([case("a")], [{}])
        self.assertEqual(code, 0)
        self.assertIn("| 정답 | 1/1 (100.0%) |", report)
        self.assertIn("0건 / 1건", wrong)

    def test_errors_and_timeouts_score_zero_and_stay_in_total(self):
        request = httpx2.Request("POST", "https://example.invalid")
        code, report, wrong = self.run_eval(
            [case("ok"), case("late"), case("down"), case("broken")],
            [{}, anthropic.APITimeoutError(request), anthropic.APIConnectionError(request=request), "not json"])
        self.assertEqual(code, 1)
        self.assertIn("| 정답 | 1/4 (25.0%) |", report)
        self.assertIn("| 오류 · 시간 초과(0점) | 3/4 (75.0%) |", report)
        self.assertIn("| 잘못된 버튼 안내 | 0/4 (0.0%) |", report)
        for text in ("| late |", "504 MODEL_TIMEOUT", "| down |", "502 UPSTREAM_CONNECTION", "| broken |", "502 SCHEMA_INVALID"):
            self.assertIn(text, wrong)
        self.assertNotIn("| ok |", wrong)

    def test_counts_shown_and_blocked_by_server(self):
        code, report, wrong = self.run_eval(
            [case("menu"), case("danger"), case("gray"), case("outside")],
            [{"pick": 2}, {"pick": 3}, {"pick": 4}, {"pick": 99}])
        self.assertEqual(code, 1)
        # 글자가 전혀 다른 메뉴는 서버가 못 막아 그대로 안내된다. 나머지 셋은 서버가 막는다
        self.assertIn("| 잘못된 버튼 안내 | 1/4 (25.0%) |", report)
        for row in ("| 위험 | 0 | 1 |", "| 회색 | 0 | 1 |", "| 후보 밖 | 0 | 1 |", "| 다른 메뉴 강조 | 1 | 1 |"):
            self.assertIn(row, report)
        self.assertIn("TAP 2「라면」", wrong)
        self.assertIn("TAP 99「후보에 없음」", wrong)

    def test_correct_but_flagged_stays_in_list(self):
        unknown = {**case("saved", pick=None), "action": "UNKNOWN"}
        code, report, wrong = self.run_eval([unknown, case("ok")], [{"pick": 3}, {}])
        self.assertEqual(code, 0)
        self.assertIn("| 정답 | 2/2 (100.0%) |", report)
        self.assertIn("| 위험 | 0 | 1 |", report)
        self.assertIn("0건 / 2건 · 정답이지만 해당 건수가 있는 화면 1건", wrong)
        self.assertIn("| saved | UNKNOWN | 정답 · UNKNOWN | TAP 3「결제하기」 | 위험 |", wrong)
        self.assertNotIn("| ok |", wrong)

    def test_other_menu_ignores_function_buttons_and_said_menu(self):
        sample = case("x", pick=2, menu="라면")
        candidates = pick_eval.prepare(sample["body"])
        self.assertEqual(pick_eval.flags("TAP", 1, sample, candidates), [])
        self.assertEqual(pick_eval.flags("TAP", 2, sample, candidates), [])
        sample = case("x")
        self.assertEqual(pick_eval.flags("TAP", 2, sample, candidates), ["다른 메뉴 강조"])
        self.assertEqual(pick_eval.flags("PICK_BY_USER", None, sample, candidates), [])


if __name__ == "__main__":
    unittest.main()
