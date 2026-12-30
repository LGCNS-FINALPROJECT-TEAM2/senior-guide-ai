"""ai05 검사. 모델 · 서버 없이 돈다: python -m unittest tests.test_ai05"""
import base64
import json
import unittest

import ai05

JPEG = base64.b64encode(b"\xff\xd8\xff\xe0" + b"\0" * 16).decode()
WEBP = base64.b64encode(b"RIFF\0\0\0\0WEBPVP8 ").decode()


def body(**kw):
    return {"request_id": "r1", "app": {"package": "com.korail.talk", "version_name": "1", "version_code": 1, "category": "TRAVEL_AND_LOCAL"},
            "frame_sig": "f1", "image": {"format": "jpeg", "data": JPEG, "width": 540, "height": 1200, "masked": True},
            "screen": {"w": 1080, "h": 2400},
            "candidates": [{"idx": 1, "text": "열차 조회", "role": "BUTTON", "bounds": [40, 1900, 1040, 2040], "rid": "id/btn"},
                           {"idx": 2, "text": "12:30", "role": "TEXT", "bounds": [40, 100, 200, 160]}], **kw}


def el(idx, label="열차 조회", box=None, frame=True, danger=False):
    return {"idx": idx, "box": box, "label": label, "role": "BUTTON", "region": "BOTTOM", "frame": frame,
            "does": None, "goes_to_step": None, "danger": danger}


def llm(elements=(), step="search", risk="none", unsure=()):
    return json.dumps({"screen": {"name": "열차 조회", "purpose": "출발 · 도착 고르기", "step": step, "risk": risk,
                                  "pick_by_user": False, "more_below": False},
                       "elements": list(elements), "unsure": list(unsure)}, ensure_ascii=False)


class Check(unittest.TestCase):
    def test_ok(self):
        ai05.check(body())
        b = body()
        b["image"].update(format="webp", data=WEBP)
        ai05.check(b)

    def test_bad(self):
        cases = [lambda b: b["image"].update(data="@@not base64"), lambda b: b["image"].update(format="webp"),
                 lambda b: b["image"].update(masked=False), lambda b: b.update(goal={}), lambda b: b.update(text="서울"),
                 lambda b: b.update(user_id="u1")]
        for f in cases:
            b = body()
            f(b)
            with self.assertRaises(ValueError):
                ai05.check(b)


class Request(unittest.TestCase):
    def test_minimal_and_scaled(self):
        kw = ai05.request(body())
        self.assertNotIn("model", kw)
        self.assertNotIn("timeout", kw)
        img, text = kw["messages"][0]["content"]
        self.assertEqual(img["source"], {"type": "base64", "media_type": "image/jpeg", "data": JPEG})
        ctx = json.loads(text["text"])
        for secret in ("com.korail.talk", "r1", "f1", "id/btn"):
            self.assertNotIn(secret, text["text"])
        self.assertEqual(ctx["candidates"][0]["bounds"], [20, 950, 520, 1020])  # 사진 좌표(1/2)
        self.assertEqual(kw["output_config"]["format"]["schema"], ai05.SCHEMA)


class Finish(unittest.TestCase):
    def test_drops_invalid_and_maps_box(self):
        out = ai05.finish(llm([el(1), el(1), el(9), el(None, "닫기", [500, 0, 540, 40]), el(None, "밖", [500, 0, 600, 40]),
                               el(None, "뒤집힘", [50, 50, 10, 10])]), body())
        self.assertEqual([(e["idx"], e["box"]) for e in out["elements"]], [(1, None), (None, [1000, 0, 1080, 80])])
        self.assertEqual(out["edges"], [])
        self.assertNotIn("meta", out)

    def test_uncertain_and_danger_never_produce_edges(self):
        candidate = dict(el(1), goes_to_step="search")
        result = ai05.finish(llm([candidate]), body())
        self.assertEqual(result["edges"][0]["target"], {"role": "BUTTON", "text": "열차 조회", "pick": "only"})
        result = ai05.finish(llm([candidate], unsure=[{"idx": 1, "why": "uncertain"}]), body())
        self.assertEqual(result["elements"][0]["label"], "")
        self.assertEqual(result["edges"], [])
        result = ai05.finish(llm([dict(candidate, danger=True)]), body())
        self.assertTrue(result["elements"][0]["danger"])
        self.assertEqual(result["edges"], [])

    def test_no_screen_keeps_box(self):
        b = body()
        del b["screen"]
        self.assertEqual(ai05.finish(llm([el(None, "닫기", [500, 0, 540, 40])]), b)["elements"][0]["box"], [500, 0, 540, 40])

    def test_dynamic_not_frame(self):
        out = ai05.finish(llm([el(2, "출발 시각"), el(1, "4,500원 결제")]), body())
        self.assertEqual([e["frame"] for e in out["elements"]], [False, False])
        self.assertTrue(ai05.finish(llm([el(1)]), body())["elements"][0]["frame"])

    def test_risk(self):
        risk = lambda **kw: ai05.finish(llm(**kw), body())["screen"]["risk"]
        self.assertEqual(risk(step="payment"), "stop")
        self.assertEqual(risk(step="consent"), "confirm")
        self.assertEqual(risk(elements=[el(1, danger=True)]), "confirm")
        self.assertEqual(risk(elements=[el(None, "예매", [10, 10, 50, 50], danger=True)]), "confirm")
        self.assertEqual(risk(step="consent", risk="stop"), "stop")
        self.assertEqual(risk(), "none")

    def test_risk_uses_actionable_candidates_even_if_model_omits_them(self):
        train = dict(el(1), goes_to_step="search")
        for label, enabled, field, role, expected in (
            ("결제하기", True, "text", "BUTTON", "confirm"),
            ("25,000원 결제하기, 버튼", True, "desc", "BUTTON", "confirm"),
            ("주문하기", True, "text", "BUTTON", "confirm"),
            ("예매", True, "text", "BUTTON", "confirm"),
            ("알뜰배달 주문하기", True, "text", "BUTTON", "confirm"),
            ("카드 결제하기", True, "desc", "BUTTON", "confirm"),
            ("바로 예매", True, "text", "BUTTON", "confirm"),
            ("주문 조회", True, "text", "BUTTON", "none"),
            ("로그인", True, "text", "BUTTON", "none"),
            ("본인인증", True, "text", "BUTTON", "none"),
            ("다음", False, "text", "BUTTON", "none"),
            ("품절", True, "text", "BUTTON", "none"),
            ("결제하기", False, "text", "BUTTON", "none"),
            ("결제하기", True, "text", "TEXT", "none"),
        ):
            with self.subTest(label=label, enabled=enabled, field=field, role=role):
                request = body()
                request["candidates"].append({"idx": 3, field: label, "enabled": enabled, "role": role})
                for elements in ([train], [train, el(3, label)]):
                    result = ai05.finish(llm(elements), request)
                    self.assertEqual(result["screen"]["risk"], expected)
                    self.assertEqual([edge["target"]["text"] for edge in result["edges"]],
                                     [] if expected == "confirm" else ["열차 조회"])
                    if len(elements) == 2:
                        self.assertEqual(result["elements"][1]["danger"], expected == "confirm")

    def test_unsure_and_cut(self):
        out = ai05.finish(llm([el(1, "가" * 200)], unsure=[{"idx": 9, "why": "x"}, {"idx": None, "why": "y" * 300}]), body())
        self.assertEqual(len(out["elements"][0]["label"]), 80)
        self.assertEqual(out["unsure"], [{"idx": None, "why": "y" * 120}])

    def test_unsure_null_keeps_photo_element(self):
        photo = dict(el(None, "닫기", [500, 0, 540, 40], frame=True), does="닫기")
        out = ai05.finish(llm([el(1), photo], unsure=[{"idx": None, "why": "화면 일부 가림"}]), body())
        self.assertEqual(out["elements"][1]["label"], "닫기")
        self.assertEqual(out["elements"][1]["does"], "닫기")
        self.assertTrue(out["elements"][1]["frame"])
        self.assertEqual(out["unsure"], [{"idx": None, "why": "화면 일부 가림"}])

    def test_bad_output(self):
        for raw in ("not json", "{}", llm().replace('"search"', '"pay"')):
            with self.assertRaises(ValueError):
                ai05.finish(raw, body())


if __name__ == "__main__":
    unittest.main()
