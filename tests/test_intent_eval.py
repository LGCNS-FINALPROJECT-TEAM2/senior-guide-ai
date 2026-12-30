"""배민 의도 파악 채점의 비교 규칙 시험. 모델은 부르지 않는다."""
import copy
import unittest

import ai02
from eval.intent_eval import SCENARIOS, is_baemin, mismatches
from tests.test_ai02 import to_wire

CASES = {sc["id"]: sc for sc in SCENARIOS if is_baemin(sc)}


def respond(sc, **changes):
    """정답(일부는 바꿔서)을 모델 답처럼 넣어 만든 응답"""
    llm = copy.deepcopy(sc["expected"]["llm"])
    llm["goal"] = llm["goal"] and {**llm["goal"], **changes}
    return ai02.respond(sc["input"], ai02.finish(to_wire(llm), sc["input"]), {})


class IntentEval(unittest.TestCase):
    def test_expected_answers_pass(self):
        self.assertEqual(list(CASES), ["S08", "S09", "S19", "S26", "S28", "S29", "S31", "S37", "S40", "S48", "S57", "S59", "S62"])
        for name, sc in CASES.items():
            with self.subTest(name):
                self.assertEqual(mismatches(sc, respond(sc)), [])

    def test_wrong_answers_are_caught(self):
        for name, changes, wrong in (
            ("S08", {"slots": {"menu": ["짜장면", "탕수육"], "quantity": [1, 2]}}, ["goal"]),
            ("S19", {"slots": {"menu": "배달 음식"}}, ["goal"]),  # 말하지 않은 메뉴를 지어냄
            ("S19", {"package": None}, ["goal", "status", "missing", "clarify"]),
            ("S28", {"slots": {"menu": ["짜장면", "음료"], "quantity": [2, 2]}}, ["goal", "changes"]),
            ("S59", {"task": "order_food"}, ["goal"]),
        ):
            with self.subTest(name, changes=changes):
                self.assertEqual(mismatches(CASES[name], respond(CASES[name], **changes)), wrong)

    def test_review_wording_is_left_to_people(self):
        sc = CASES["S09"]
        self.assertEqual(mismatches(sc, respond(sc, slots={"rating": 5, "review": "맛있었다고"})), [])
        self.assertEqual(mismatches(sc, respond(sc, slots={"rating": 5})), ["goal"])


if __name__ == "__main__":
    unittest.main()
