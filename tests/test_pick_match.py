"""pick_match 검사. 모델 · 서버 없이 돈다: python -m unittest tests.test_pick_match"""
import pathlib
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
        self.assertEqual(set(out[0]) - set(c), {"display", "named", "forbidden", "matches", "popup", "overlay", "position"})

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

    def test_overlay(self):
        # 60% 경계: 전체 [0,0,1000,1000], 넓이 600*1000=60% 포함, 599*1000=59.9% 제외
        close_in = cand(2, "닫기", bounds=[400, 100, 500, 200])
        full = cand(3, "배경", bounds=[0, 0, 1000, 1000])
        exact = run([cand(1, "창", bounds=[0, 0, 600, 1000]), close_in, full])
        self.assertTrue(next(x for x in exact if x["idx"] == 1)["overlay"])
        under = run([cand(1, "창", bounds=[0, 0, 599, 1000]), close_in, full])
        self.assertFalse(next(x for x in under if x["idx"] == 1)["overlay"])
        # 닫기 계열 글자 없음
        no_close = run([cand(1, "창", bounds=[0, 0, 800, 1000]), cand(2, "메뉴", bounds=[100, 100, 200, 200]), full])
        self.assertFalse(next(x for x in no_close if x["idx"] == 1)["overlay"])
        # 닫기 글자가 밖에 있음
        close_out = run([cand(1, "창", bounds=[0, 0, 600, 1000]), cand(2, "닫기", bounds=[700, 100, 800, 200]), full])
        self.assertFalse(next(x for x in close_out if x["idx"] == 1)["overlay"])
        # cls에 Dialog · BottomSheet · Popup
        for cls in ("android.app.Dialog", "com.example.BottomSheet", "android.widget.PopupWindow"):
            self.assertTrue(one(cand(1, "창", cls=cls))["overlay"], cls)
        self.assertFalse(one(cand(1, "버튼", cls="android.widget.Button", bounds=[0, 0, 100, 100]))["overlay"])
        # bounds 없음 · 넓이 0
        self.assertFalse(one(cand(1, "닫기"))["overlay"])
        self.assertFalse(one(cand(1, "닫기", bounds=[100, 100, 100, 200]))["overlay"])
        # v0.2 닫기 계열 글자 목록에서 「확인」 · 「취소」를 뺀 것
        for t in ("닫기", "X", "다음에", "나중에", "괜찮아요", "오늘 하루 보지 않기"):
            out = run([cand(1, "창", bounds=[0, 0, 800, 1000]), cand(2, t, bounds=[100, 100, 200, 200]), full])
            self.assertTrue(next(x for x in out if x["idx"] == 1)["overlay"], t)

    def test_overlay_ignores_confirm_cancel(self):
        for t in ("확인", "취소"):
            screen = [cand(1, "뒤로", bounds=[0, 0, 120, 120]), cand(2, "좌석 목록", bounds=[0, 300, 1080, 2100]),
                      cand(3, t, bounds=[40, 1950, 1040, 2080])]
            self.assertFalse(any(x["overlay"] for x in run(screen)), t)
            # 닫기가 같이 있거나 cls가 Dialog이면 그대로 덮는 창이다
            self.assertTrue(run(screen + [cand(4, "닫기", bounds=[900, 320, 1000, 420])])[1]["overlay"], t)
            screen[1]["cls"] = "android.app.Dialog"
            self.assertTrue(run(screen)[1]["overlay"], t)

    def test_overlay_is_popup(self):
        """폰이 준 is_popup이 추정보다 먼저다. 창 밖 닫기는 덮는 창의 근거가 아니다. popup 값은 그대로 둔다"""
        full, close = cand(1, "목록", bounds=[0, 0, 1000, 1000]), cand(2, "닫기", bounds=[800, 800, 900, 900])
        for value, overlay in [(None, [True, False]), (False, [False, False]), (True, [True, True])]:
            with self.subTest(value=value):
                self.assertEqual([x["overlay"] for x in run([full, {**close, "is_popup": value}])], overlay)
        self.assertFalse(one(cand(1, "창", cls="android.app.Dialog", is_popup=False))["overlay"])
        self.assertEqual([one(cand(1, t, is_popup=v))["popup"] for t, v in (("닫기", False), ("짬뽕", True))], [True, False])

    def test_v02_match_examples(self):
        self.assertEqual(one(cand(1, "12월 24일(목)"), date="2026-12-24")["matches"], ["date"])
        self.assertEqual(one(cand(1, "오후 5시"), time="17:00")["matches"], ["time"])
        self.assertEqual(one(cand(1, "어른 1명"), passengers=1)["matches"], ["passengers"])

    def test_no_app_names(self):
        root = pathlib.Path(__file__).resolve().parent.parent
        banned = ("코레일", "배민", "배달의민족", "요기요", "쿠팡", "korail", "baemin", "yogiyo", "coupang")
        for rel in ("prompts/pick/v0.4.md", "prompts/pick/v0.5.md", "prompts/pick/food.md", "prompts/pick/settings.json", "pick_match.py"):
            text = (root / rel).read_text(encoding="utf-8").lower()
            for word in banned:
                self.assertNotIn(word, text, f"{rel}에 앱 이름 {word}")

    def test_no_slots_or_empty(self):
        self.assertEqual(prepare({"candidates": [cand(1, "출발")]})[0]["matches"], [])
        self.assertEqual(one(cand(1), arrival="")["matches"], [])
        self.assertEqual(prepare({}), [])


if __name__ == "__main__":
    unittest.main()
