"""pick_match 검사. 모델 · 서버 없이 돈다: python -m unittest tests.test_pick_match"""
import unittest

from pick_match import prepare


def cand(idx, text=None, desc=None, bounds=None, **kw):
    return {"idx": idx, "text": text, "desc": desc, "role": "BUTTON", "bounds": bounds, **kw}


def run(cands, **slots):
    return prepare({"goal": {"slots": slots}, "candidates": cands})


def one(c, **slots):
    return run([c], **slots)[0]


class PickMatch(unittest.TestCase):
    def test_sort_and_copy(self):
        a, b, c = cand(1, "아래", bounds=[0, 900, 100, 1000]), cand(2, "위", bounds=[500, 0, 600, 100]), cand(3, "왼위", bounds=[0, 0, 100, 100])
        out = run([a, b, c])
        self.assertEqual([x["idx"] for x in out], [3, 2, 1])
        self.assertEqual(out[2]["role"], "BUTTON")
        self.assertNotIn("display", a)  # 입력은 바꾸지 않는다
        self.assertEqual(set(out[0]) - set(c), {"display", "named", "forbidden", "matches", "popup", "position"})

    def test_display(self):
        self.assertEqual(one(cand(1, "  출발 ", "설명", label="항목"))["display"], "출발")  # text > desc > label
        self.assertEqual(one(cand(1, None, "설명", label="항목"))["display"], "설명")
        self.assertEqual(one(cand(1, label="장바구니 아이콘"))["display"], "장바구니 아이콘")
        self.assertEqual([one(c)["named"] for c in (cand(1, label="담기"), cand(1, "담기", label="담기"))], [True, False])
        self.assertEqual(one(cand(1, "출발", "설명"))["display"], "출발")
        self.assertEqual(one(cand(1, " ", "뒤로 가기"))["display"], "뒤로 가기")
        self.assertEqual(one(cand(1, rid="com.korail.talk:id/btn"))["display"], "")

    def test_position(self):
        out = run([cand(1, "a", bounds=[0, 0, 100, 100]), cand(2, "b", bounds=[450, 900, 550, 1000]),
                   cand(3, "c", bounds=[900, 1900, 1000, 2000]), cand(4, "d")])
        self.assertEqual([x["position"] for x in out], ["위 왼쪽", "가운데", "아래 오른쪽", ""])

    def test_forbidden(self):
        for c in (cand(1, "결제하기"), cand(1, "로그인"), cand(1, "카드 삭제"), cand(1, "Pay now"),
                  cand(1, "다음", enabled=False), cand(1, "다음", disabled=True)):
            self.assertTrue(one(c)["forbidden"], c)
        self.assertFalse(one(cand(1, "열차 조회"))["forbidden"])

    def test_popup(self):
        for t in ("닫기", "오늘 하루 보지 않기", "X", "다시 보지 않기"):
            self.assertTrue(one(cand(1, t))["popup"], t)
        self.assertFalse(one(cand(1, "편도"))["popup"])

    def test_station_exact(self):
        self.assertEqual(one(cand(1, "대전역"), arrival="대전")["matches"], ["arrival"])
        self.assertEqual(one(cand(1, "서대전"), arrival="대전")["matches"], [])
        self.assertEqual(one(cand(1, "대전 → 서울"), arrival="대전")["matches"], [])

    def test_date(self):
        for t in ("12월 5일", "12월 5일(토)", "2026.12.05", "12/5", "2026년 12월 5일 토요일"):
            self.assertEqual(one(cand(1, t), date="2026-12-05")["matches"], ["date"], t)
        for t in ("12월 15일", "2025.12.05", "12월 5일 출발 열차"):
            self.assertEqual(one(cand(1, t), date="2026-12-05")["matches"], [], t)

    def test_time(self):
        for t in ("14:30", "오후 2시 30분", "오후 2시 반"):
            self.assertEqual(one(cand(1, t), time="14:30")["matches"], ["time"], t)
        self.assertEqual(one(cand(1, "2시 30분"), time="14:30")["matches"], [])

    def test_quantity(self):
        for t in ("2", "2명", "어른 2명"):
            self.assertEqual(one(cand(1, t), passengers=2)["matches"], ["passengers"], t)
        self.assertEqual(one(cand(1, "12명"), passengers=2)["matches"], [])
        self.assertEqual(one(cand(1, "2명"), passengers="2")["matches"], ["passengers"])

    def test_menu_price_badge(self):
        for t in ("아메리카노 4,500원", "[BEST] 아메리카노", "아메리카노 NEW", "아메리카노 ₩4500"):
            self.assertEqual(one(cand(1, t), menu="아메리카노")["matches"], ["menu"], t)
        self.assertEqual(one(cand(1, "아이스 아메리카노 4,500원"), menu="아메리카노")["matches"], [])
        self.assertEqual(one(cand(1, "아이스 아메리카노"), menu=["라떼", "아이스아메리카노"])["matches"], ["menu"])

    def test_no_slots_or_empty(self):
        self.assertEqual(prepare({"candidates": [cand(1, "출발")]})[0]["matches"], [])
        self.assertEqual(one(cand(1), arrival="")["matches"], [])
        self.assertEqual(prepare({}), [])


if __name__ == "__main__":
    unittest.main()
