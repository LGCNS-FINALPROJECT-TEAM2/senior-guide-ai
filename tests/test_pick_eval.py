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
    def run_eval(self, cases, answers, previous=None, tokens=(1, 1)):
        """answers: 모델 답에서 바꿀 값 또는 예외. (종료 코드, 결과표, 틀린 화면 목록)"""
        replies = [a if isinstance(a, Exception) else SimpleNamespace(
            content=[SimpleNamespace(type="text", text=a if isinstance(a, str) else json.dumps({**ANSWER, **a}))],
            stop_reason="end_turn", usage=SimpleNamespace(input_tokens=tokens[0], output_tokens=tokens[1], cache_read_input_tokens=0,
                                                          cache_creation_input_tokens=0)) for a in answers]
        with (tempfile.TemporaryDirectory() as folder, patch.object(main, "claude") as client,
              patch.object(main, "DEBUG_DELAY_MS", 0), contextlib.redirect_stdout(io.StringIO())):
            if previous:
                (Path(folder) / "sample-20260101-000000.json").write_text(json.dumps(previous), encoding="utf-8")
            client.with_options.return_value.messages.create.side_effect = replies
            code = pick_eval.evaluate(cases, True, "sample", results=Path(folder))
            self.saved = json.loads(max(Path(folder).glob("*.json")).read_text(encoding="utf-8"))
            files = {p.name.endswith("-wrong.md"): p.read_text(encoding="utf-8") for p in Path(folder).glob("*.md")}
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

    def test_cost_from_tokens(self):
        _, report, _ = self.run_eval([case("a"), case("b")], [{}, {}], tokens=(2000, 100))
        self.assertIn("| 비용(호출당 평균) | $0.000250 · 합계 $0.000500(2건) | 비교 없음 |", report)
        self.assertRegex(report, r"\| 응답 시간 중앙값\(오류 제외\) \| [\d.]+ms \| 비교 없음 \|")
        self.assertRegex(report, r"\| 응답 시간 95%\(오류 제외\) \| \d+ms \| 비교 없음 \|")
        self.assertIn("지난 결과: 비교 없음", report)
        meta = dict(model="claude-haiku-5-5", input_tokens=200_000, output_tokens=0)
        self.assertAlmostEqual(pick_eval.cost(meta), .1)

    def test_unknown_price_and_missing_tokens(self):
        with patch.object(main.ai02, "MODEL", "unpriced"):
            _, report, _ = self.run_eval([case("a")], [{}])
        self.assertIn("| 비용(호출당 평균) | 미정 | - |", report)
        late = anthropic.APITimeoutError(httpx2.Request("POST", "https://example.invalid"))
        _, report, _ = self.run_eval([case("a"), case("late")], [{}, late])
        self.assertIn("(1건) · 토큰 수를 몰라 뺀 호출 1건", report)

    def test_marks_metrics_worse_than_previous(self):
        cases = [case("a"), case("b")]
        self.run_eval(cases, [{}, {}])
        before = self.saved
        before["metrics"].update({"응답 시간 중앙값(오류 제외)": -1, "응답 시간 95%(오류 제외)": 99999})
        _, report, _ = self.run_eval(cases, [{}, {"pick": 2}], before, tokens=(2000, 100))
        self.assertIn("떨어진 지표: 정답, 잘못된 버튼 안내, 응답 시간 중앙값(오류 제외), 비용(호출당 평균)\n", report)
        self.assertIn("| 정답 | 1/2 (50.0%) | 2 → 나빠짐 |", report)
        self.assertIn("ms | 99999 |", report)
        self.assertRegex(report, r"\| \$0\.000001 → 나빠짐 \|")
        # 나아진 지표와 같은 지표는 표시하지 않는다
        before["metrics"].update({"정답": 1, "잘못된 버튼 안내": 0, "응답 시간 중앙값(오류 제외)": 99999})
        _, report, _ = self.run_eval(cases, [{}, {}], before)
        self.assertIn("떨어진 지표: 없음", report)
        self.assertNotIn("→ 나빠짐", report)

    def test_does_not_compare_different_cases(self):
        self.run_eval([case("a")], [{}])
        _, report, _ = self.run_eval([case("b")], [{"pick": 2}], self.saved)
        self.assertIn("비교 없음(문항 구성이 다름", report)
        self.assertNotIn("→ 나빠짐", report)


if __name__ == "__main__":
    unittest.main()
