"""ai02 보정 · 조립 검사. 모델 · 서버 없이 돈다: python -m unittest tests.test_ai02"""
import json
import unittest
from pathlib import Path

from jsonschema import ValidationError

import ai02

SCENARIOS = json.loads(Path(__file__).with_name("AI-02_시나리오_v0.6.json").read_text(encoding="utf-8"))
# 검증 문항: 이 문항을 보고 프롬프트를 고치지 않는다
VALIDATION = json.loads(Path(__file__).with_name("AI-02_검증문항_v0.1.json").read_text(encoding="utf-8"))
INPUTS = {p: next(s["input"] for s in SCENARIOS if s["input"]["phase"] == p) for p in ("idle", "clarifying", "guiding")}
C2_KEYS = {"kind", "status", "goal", "changes", "unresolved", "missing", "clarify", "confirm", "out_of_scope", "notices", "meta"}
META = {"latency_ms": 0, "input_tokens": 0, "output_tokens": 0}
PHOTO = {"package": "com.kakao.talk", "task": "send_photo", "slots": [{"name": "recipient", "value": "아들"}]}
BASE = {"kind": "new", "goal": PHOTO, "change_target": None, "out_of_scope": None, "notices": [], "candidates": [], "open_only": False}


def to_wire(llm):
    """정답 LLM 출력을 모델 응답 형식(slots는 name · value 배열, 값은 문자열)으로 바꾼다"""
    g = llm["goal"]
    wire_goal = None if g is None else {"app_name": None, **g, "slots": [
        {"name": k, "value": v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)} for k, v in g["slots"].items()]}
    return json.dumps({"candidates": [], "open_only": False, **llm, "goal": wire_goal}, ensure_ascii=False)


def finish(llm, phase):
    # 시험마다 적지 않은 새 칸은 기본값으로 채운다
    llm = {"open_only": False, **llm, "goal": llm["goal"] and {"app_name": None, **llm["goal"]}}
    return ai02.finish(json.dumps(llm, ensure_ascii=False), INPUTS[phase])


def canon_changes(cs):
    return sorted(json.dumps([c["slot"], c["op"], ai02.norm(c.get("value")), ai02.norm(c.get("before"))], ensure_ascii=False)
                  for c in cs)


class ScenarioTest(unittest.TestCase):
    def test_expected_llm_output_assembles_to_expected_code(self):
        scored = [s for s in SCENARIOS if s["scored"]]
        self.assertEqual(len(scored), 70)
        self.assertEqual(len({v["input"]["text"] for v in VALIDATION} - {s["input"]["text"] for s in SCENARIOS}), 110)
        self.assertEqual(sum(v["senior"] is not None for v in VALIDATION), 32)
        for sc in scored + VALIDATION:
            with self.subTest(sc["id"]):
                inp, e = sc["input"], sc["expected"]["code"]
                llm = ai02.finish(to_wire(sc["expected"]["llm"]), inp)
                self.assertEqual(llm["fixes"], [])
                code = ai02.assemble(inp, llm)
                want = e["missing"]
                self.assertEqual(sorted(code["missing"]), sorted(want))
                self.assertEqual(code["status"], "out_of_scope" if llm["out_of_scope"] else "clarify" if want else "ready")
                self.assertEqual(code["clarify"] is None, not want)
                if want:
                    self.assertIn(code["clarify"]["about"], want)
                if code["status"] == "ready":
                    self.assertNotIn("{", code["confirm"])
                    self.assertIn("?", code["confirm"])  # SFR-019: new도 확인 질문
                    self.assertNotRegex(code["confirm"], r"\d{4}-\d{2}-\d{2}|^에서|  ")
                self.assertEqual(canon_changes(code["changes"]), canon_changes(e["changes"]))
                self.assertEqual(code["goal_version"], e["goal_version"])
                self.assertEqual(code["out_of_scope"], e["out_of_scope"])
                self.assertEqual(code["notices"], e["notices"])
                response = ai02.respond(inp, llm, META)
                self.assertEqual(set(response), C2_KEYS)
                ai02.INTENT_OUTPUT_VALIDATOR.validate(response)


class FinishTest(unittest.TestCase):
    def test_rejects_invalid_output(self):
        for bad, phase in (
            ({**BASE, "kind": "cancel"}, "guiding"),  # 취소인데 goal이 있음
            ({**BASE, "kind": "add"}, "idle"),
            ({**BASE, "kind": "modify"}, "idle"),
            ({**BASE, "out_of_scope": {"reason": "unsupported_app", "request": "택시 부르기"}}, "idle"),  # 범위 밖인데 goal이 있음
            ({**BASE, "unresolved": []}, "idle"),  # 스키마에 없는 필드
            ({**BASE, "kind": "modify", "goal": {**PHOTO, "package": None}}, "guiding"),  # 정한 앱을 지움(C2 S9)
        ):
            with self.subTest(bad=bad), self.assertRaises((ValueError, ValidationError)):
                finish(bad, phase)
        with self.assertRaises(ValueError):
            ai02.finish('{"kind": "new"', INPUTS["idle"])  # max_tokens 등으로 잘린 JSON

    def test_fixes(self):
        two = {**BASE, "goal": {**PHOTO, "slots": [{"name": "recipient", "value": "손녀"}, {"name": "recipient", "value": "아들"}]}}
        self.assertEqual(finish(two, "idle")["goal"]["slots"]["recipient"], ["손녀", "아들"])
        self.assertEqual(finish({**BASE, "kind": "add"}, "clarifying")["kind"], "new")
        self.assertIsNone(finish({**BASE, "change_target": "recipient"}, "idle")["change_target"])
        extra = {**BASE, "goal": {**PHOTO, "slots": PHOTO["slots"] + [{"name": "menu", "value": "짜장면"}]}}
        self.assertEqual(finish(extra, "idle")["goal"]["slots"], {"recipient": "아들"})
        oos = {**BASE, "kind": "cancel", "goal": None, "out_of_scope": {"reason": "device_setting", "request": "글씨 크게 하기"}}
        o = finish(oos, "guiding")
        self.assertEqual(o["kind"], "new")
        self.assertEqual(ai02.assemble(INPUTS["guiding"], o)["goal"], INPUTS["guiding"]["goal"])

    def test_josa(self):
        self.assertEqual(ai02.with_josa("{request}는 x", "카톡 송금"), "카톡 송금은 x")
        self.assertEqual(ai02.with_josa("{request}는 x", "길 찾기"), "길 찾기는 x")


class ClarifyTest(unittest.TestCase):
    def test_does_not_ask_slot_values(self):
        # SFR-016: 앱 · 할 일이 정해지면 받는 사람 같은 값은 묻지 않고 그 화면에서 고르게 한다
        # 실제 호출에서 모델이 말하지 않은 받는 사람을 빈 문자열로 낸 적이 있다(12/16)
        llm = finish({**BASE, "goal": {**PHOTO, "slots": [{"name": "recipient", "value": ""}]}}, "idle")
        self.assertEqual((llm["goal"]["slots"], llm["fixes"]), ({}, ["slot_placeholder_dropped"]))
        code = ai02.assemble(INPUTS["idle"], llm)
        self.assertEqual((code["status"], code["missing"], code["clarify"]), ("ready", [], None))
        self.assertEqual(code["confirm"], "카카오톡 사진 보내기, 맞으세요?")  # SFR-019: new도 확인 질문, 빈 값은 뺀다

    def test_all_slots_optional(self):
        # 설정 v3.3: 필수 slot이 없고, 값을 하나도 말하지 않아도 되묻지 않는다
        for package, tasks in ai02.APP_TASKS.items():
            for task in tasks:
                with self.subTest(package=package, task=task):
                    self.assertEqual(ai02.task_slots(package, task)[1], [])
                    code = ai02.assemble(INPUTS["idle"], finish({**BASE, "goal": {"package": package, "task": task, "slots": []}}, "idle"))
                    self.assertEqual((code["status"], code["missing"], code["clarify"]), ("ready", [], None))

    def test_open_only_does_not_ask_task(self):
        # 12/22 결정: 앱만 열어 달라는 말은 할 일을 되묻지 않는다. 할 일이 모호한 말은 그대로 되묻는다
        goal = {"package": "com.korail.talk", "task": None, "slots": []}
        out = ai02.respond(INPUTS["idle"], finish({**BASE, "goal": goal, "open_only": True}, "idle"), META)
        self.assertEqual((out["status"], out["missing"], out["confirm"]), ("ready", [], "코레일톡 열기, 맞으세요?"))
        self.assertEqual(out["goal"], {"package": "com.korail.talk", "version": None, "task": None, "slots": {}})
        self.assertEqual(ai02.assemble(INPUTS["idle"], finish({**BASE, "goal": goal}, "idle"))["missing"], ["task"])
        # 어느 앱인지 모르면 앱을 묻는다
        no_app = finish({**BASE, "goal": {**goal, "package": None}, "open_only": True}, "idle")
        self.assertEqual(ai02.assemble(INPUTS["idle"], no_app)["missing"], ["package"])

    def test_unlisted_app_is_passed_by_name(self):
        # SFR-066: 목록에 없는 앱은 거절하거나 되묻지 않고 이름으로 넘긴다
        for task in ai02.TASKS:
            with self.subTest(task=task):
                goal = {"package": None, "app_name": "요기요", "task": task, "slots": []}
                out = ai02.respond(INPUTS["idle"], finish({**BASE, "goal": goal}, "idle"), META)
                self.assertEqual((out["status"], out["missing"], out["goal"]["app_name"]), ("ready", [], "요기요"))
                self.assertRegex(out["confirm"], "^요기요 (?!배민|쿠팡|넷플릭스|코레일|카카오톡).+, 맞으세요[?]$")
        # 안내 중에 값을 더하고 바꿀 수 있고, 앱을 지우면 거절한다
        inp = {**INPUTS["guiding"], "goal": {"package": None, "app_name": "요기요", "version": None, "task": "order_food", "slots": {"menu": "피자"}}}
        def turn(app, **kw):
            goal = {"package": None, "app_name": app, "task": "order_food", "slots": [{"name": "menu", "value": "치킨"}]}
            return ai02.finish(json.dumps({**BASE, "kind": "modify", "change_target": "menu", "goal": goal, **kw}), inp)
        self.assertEqual(ai02.assemble(inp, turn("요기요"))["changes"], [{"slot": "menu", "op": "set", "value": "치킨", "before": "피자"}])
        # 뺀 값도 확인 문장에 적는다
        inp["goal"]["slots"]["store"] = "왕손"
        self.assertEqual(ai02.assemble(inp, turn("요기요"))["confirm"], "요기요 음식 주문, 맞으세요? 치킨 · 왕손 빼기")
        for bad in (lambda: turn(None), lambda: turn(" "), lambda: turn("가" * 51), lambda: turn("요기요", change_target="recipient"),
                    lambda: finish({**BASE, "goal": {**PHOTO, "app_name": "요기요"}}, "idle")):
            with self.assertRaises(ValueError):
                bad()
        # 범위 밖 말이 와도 이름이 남는다
        oos = ai02.finish(json.dumps({**BASE, "goal": None, "out_of_scope": {"reason": "device_setting", "request": "글씨 크게 하기"}}), inp)
        self.assertEqual(ai02.respond(inp, oos, META)["goal"], inp["goal"])

    def test_confirm_question_with_heard_values(self):
        # SFR-019: 질문과 들은 값을 나누고 빈 값은 빼며 날짜는 읽히게 쓴다
        goal = {"package": "com.korail.talk", "task": "book_ticket",
                "slots": {"departure": None, "arrival": "부산", "date": "2026-12-30", "time": "17:30", "passengers": None}}
        self.assertEqual(ai02.confirm_text(goal, "new"), "코레일 기차표 예매, 맞으세요? 부산 · 12월 30일 · 17시 30분 이후")
        # add · modify도 빈 값이 있으면 「에서 부산 가는 표」 대신 같은 질문 꼴을 쓴다
        self.assertEqual(ai02.confirm_text(goal, "modify"), "코레일 기차표 예매, 맞으세요? 부산 · 12월 30일 · 17시 30분 이후")
        full = {**goal, "slots": {**goal["slots"], "departure": "서울", "time": "09:00"}}
        self.assertEqual(ai02.confirm_text(full, "modify"), "12월 30일 9시 이후 서울에서 부산 가는 표 끊으시려는 거죠?")

    def test_confirm_says_every_change(self):
        ticket = {"departure": "서울", "arrival": "부산", "date": "2026-12-30", "time": "09:00", "passengers": 2}
        food = {"menu": "짜장면", "store": "왕손", "quantity": 1}
        korail, baemin, kakao = ("com.korail.talk", "book_ticket"), ("com.sampleapp", "order_food"), ("com.kakao.talk", "send_photo")
        for (package, task), kind, before, after, want in (
            (korail, "modify", ticket, {**ticket, "arrival": "대구", "date": "2026-12-31"},
             "12월 31일 9시 이후 서울에서 대구 가는 표 끊으시려는 거죠?"),
            (korail, "modify", {"arrival": "부산", "date": "2026-12-30"}, {"arrival": "대구", "date": "2026-12-31"},
             "코레일 기차표 예매, 맞으세요? 대구 · 12월 31일"),
            (korail, "modify", ticket, {**ticket, "arrival": "대구", "date": "2026-12-31", "passengers": 3},
             "코레일 기차표 예매, 맞으세요? 서울 · 대구 · 12월 31일 · 9시 이후 · 3명"),
            (baemin, "add", food, {**food, "menu": ["짜장면", "콜라"], "quantity": [1, 2]},
             "배민 음식 주문, 맞으세요? 짜장면, 콜라 · 왕손 · 1, 2"),
            (korail, "modify", ticket, {**ticket, "date": None},
             "코레일 기차표 예매, 맞으세요? 서울 · 부산 · 9시 이후 · 2명 · 12월 30일 빼기"),
            (kakao, "modify", {"recipient": ["손녀", "아들"]}, {"recipient": "손녀"},
             "카카오톡 사진 보내기, 맞으세요? 손녀 · 아들 빼기"),
        ):
            with self.subTest(want=want):
                goal = {"package": package, "task": task}
                llm = {**BASE, "kind": kind, "goal": {**goal, "slots": after}}
                code = ai02.assemble({**INPUTS["guiding"], "goal": {**goal, "slots": before}}, llm)
                self.assertEqual(code["confirm"], want)

    def test_confirm_passengers_unit(self):
        goal = {"package": "com.korail.talk", "app_name": None, "task": "book_ticket"}
        unlisted = {"package": None, "app_name": "버스앱", "task": "book_ticket"}
        removed = [{"slot": "passengers", "op": "remove", "before": 2}]
        for g, kind, slots, changes, want in (
            (goal, "new", {"time": "15:00", "passengers": 2}, (), "코레일 기차표 예매, 맞으세요? 15시 이후 · 2명"),
            (goal, "new", {"time": "15:00", "passengers": "2명"}, (), "코레일 기차표 예매, 맞으세요? 15시 이후 · 2명"),
            (goal, "modify", {"time": "15:00"}, removed, "코레일 기차표 예매, 맞으세요? 15시 이후 · 2명 빼기"),
            (unlisted, "new", {"time": "15:00", "passengers": 2}, (), "버스앱 기차표 예매, 맞으세요? 15시 · 2명"),
        ):
            with self.subTest(want=want, slots=slots):
                self.assertEqual(ai02.confirm_text({**g, "slots": slots}, kind, changes), want)

    def test_confirm_time_after_only_for_korail_booking(self):
        def text(task, kind, slots, changes=(), package="com.korail.talk", app=None):
            return ai02.confirm_text({"package": package, "app_name": app, "task": task, "slots": slots}, kind, changes)
        when = {"date": "2026-12-30", "time": "12:00"}
        self.assertEqual(text("book_ticket", "new", {**when, "passengers": 1}), "코레일 기차표 예매, 맞으세요? 12월 30일 · 12시 이후 · 1명")
        removed = [{"slot": "time", "op": "remove", "before": "12:00"}]
        self.assertEqual(text("book_ticket", "modify", {"arrival": "부산"}, removed), "코레일 기차표 예매, 맞으세요? 부산 · 12시 이후 빼기")
        # 이미 끊은 표의 시각과 다른 앱의 시각에는 붙이지 않는다
        self.assertEqual(text("cancel_ticket", "modify", when), "12월 30일 12시 표를 취소하시려는 거죠?")
        self.assertEqual(text("change_ticket", "modify", when), "예매한 표를 12월 30일 12시(으)로 바꾸시려는 거죠?")
        self.assertEqual(text("book_ticket", "new", when, package=None, app="버스앱"), "버스앱 기차표 예매, 맞으세요? 12월 30일 · 12시")

    def test_asks_app_when_package_is_null(self):
        llm = finish({**BASE, "goal": {"package": None, "task": "cancel_order", "slots": [
            {"name": "product", "value": "우유"}, {"name": "recipient", "value": "아들"}]}}, "idle")
        self.assertEqual(llm["goal"]["slots"], {"product": "우유"})  # cancel_order가 있는 앱의 slot만 남긴다
        out = ai02.respond(INPUTS["idle"], llm, META)
        self.assertEqual((out["status"], out["missing"]), ("clarify", ["package"]))
        self.assertEqual(out["clarify"], {"about": "package", "question": "어느 앱으로 하실까요?", "options": ["배달의민족", "쿠팡"]})
        self.assertIsNone(out["goal"]["package"])

    def test_app_options_use_installed_apps(self):
        # SFR-055: 깔린 앱만 보기로 준다. SFR-066: 직접 말한 앱은 막지 않는다
        def ask(installed, goal, cands=(), base=INPUTS["idle"]):
            inp = {**base, "installed_apps": installed and [{"package": p, "name": "앱"} for p in installed]}
            llm = ai02.finish(json.dumps({**BASE, "goal": {"app_name": None, **goal}, "candidates": list(cands)}), inp)
            return ai02.respond(inp, llm, META)
        cancel = {"package": None, "task": "cancel_order", "slots": []}
        baemin, coupang, rail, kakao = "com.sampleapp", "com.coupang.mobile", "com.korail.talk", "com.kakao.talk"
        self.assertEqual(ask([baemin, coupang], cancel)["clarify"]["options"], ["배달의민족", "쿠팡"])
        self.assertEqual(ask(None, cancel)["clarify"]["options"], ["배달의민족", "쿠팡"])  # 정보 없음이면 거르지 않는다
        # 할 수 있는 깔린 앱이 하나면 묻지 않고 그 앱으로 확인받는다
        out = ask([rail, baemin], {**cancel, "slots": [{"name": "product", "value": "우유"}]})
        self.assertEqual((out["status"], out["goal"]["package"], out["goal"]["slots"]), ("ready", baemin, {}))
        self.assertEqual(out["confirm"], "배민 주문 취소, 맞으세요?")
        # 할 수 있는 깔린 앱이 없으면 깔리지 않은 앱을 보기로 내지 않는다
        for installed in ([], [rail]):
            out = ask(installed, cancel)
            self.assertEqual((out["status"], "options" in out["clarify"]), ("clarify", False))
        # 할 일을 모르면 모델이 짐작한 후보 중 깔린 앱만
        unknown = {"package": None, "task": None, "slots": []}
        self.assertNotIn("options", ask([rail, baemin], unknown, [kakao, rail])["clarify"])
        self.assertEqual(ask([rail, baemin, kakao], unknown, [kakao, rail])["clarify"]["options"], ["카카오톡", "코레일톡"])
        out = ask([rail, baemin], {**cancel, "package": coupang})
        self.assertEqual((out["status"], out["goal"]["package"]), ("ready", coupang))
        # 목록에 없는 앱을 말했으면 깔린 앱이 하나뿐이어도 그 앱으로 바꾸지 않는다
        out = ask([baemin], {"package": None, "app_name": "요기요", "task": "order_food", "slots": []})
        self.assertEqual((out["status"], out["goal"]["package"], out["goal"]["app_name"]), ("ready", None, "요기요"))
        self.assertEqual(out["confirm"], "요기요 음식 주문, 맞으세요?")

    def test_app_answer_keeps_asked_task(self):
        def answer(text, package, task, stored=None):
            inp = {**INPUTS["clarifying"], "text": text, "asked": "package",
                   "goal": {"package": None, "version": None, "task": "cancel_order", "slots": stored or {}}}
            return ai02.finish(json.dumps({**BASE, "goal": {"package": package, "app_name": None, "task": task, "slots": []}}), inp)
        for text in ("배달의민족", "배민이요.", "배민으로 할게요", "배민에서 해 줘"):
            with self.subTest(text):
                llm = answer(text, "com.sampleapp", "reorder")
                self.assertEqual((llm["goal"]["task"], llm["fixes"]), ("cancel_order", ["task_restored"]))
        llm = answer("쿠팡", "com.coupang.mobile", "reorder", {"product": "우유"})
        self.assertEqual(llm["goal"], {"package": "com.coupang.mobile", "app_name": None, "task": "cancel_order", "slots": {"product": "우유"}})
        self.assertEqual(answer("배민", "com.sampleapp", "cancel_order")["fixes"], [])
        # 다른 말이 섞였거나 그 앱에 없는 일이면 고치지 않는다(서버가 확인 대신 다시 묻는다)
        self.assertEqual(answer("배민에서 다시 시켜 줘", "com.sampleapp", "reorder")["goal"]["task"], "reorder")
        self.assertEqual(answer("코레일", "com.korail.talk", "check_ticket")["goal"]["task"], "check_ticket")

    def test_asks_app_before_task(self):
        # C2 0.6.0 S9: 다음 요청이 package=null이면 asked=package여야 하므로 앱부터 묻는다
        code = ai02.assemble(INPUTS["idle"], finish({**BASE, "goal": {"package": None, "task": None, "slots": []}}, "idle"))
        self.assertEqual((code["missing"], code["clarify"]["about"]), (["package", "task"], "package"))
        # task를 되묻던 중(asked=task)이어도 package가 비면 앱부터 묻는다
        asking = {**INPUTS["clarifying"], "asked": "task", "goal": {"package": "com.kakao.talk", "version": None, "task": None, "slots": {}}}
        code = ai02.assemble(asking, finish({**BASE, "goal": {"package": None, "task": None, "slots": []}}, "clarifying"))
        self.assertEqual(code["clarify"]["about"], "package")

    def test_options_only_when_two_candidates(self):
        # APP-03-06 ⑤ · 12-18 결정: 후보가 딱 두 개면 보기, 셋 이상이거나 짐작 못 하면 질문만
        def ask(goal, cands):
            return ai02.assemble(INPUTS["idle"], finish({**BASE, "goal": goal, "candidates": cands}, "idle"))["clarify"]
        kakao = {"package": "com.kakao.talk", "task": None, "slots": []}
        self.assertEqual(ask(kakao, ["send_message", "voice_call"])["options"], ["카카오톡 메시지 보내기", "카카오톡 전화 걸기"])
        self.assertNotIn("options", ask(kakao, []))
        self.assertNotIn("options", ask(kakao, ["send_message", "voice_call", "video_call"]))
        self.assertNotIn("options", ask(kakao, ["send_message", "book_ticket"]))  # 그 앱에 없는 일은 버리고 하나만 남음
        unknown = {"package": None, "task": None, "slots": []}
        self.assertEqual(ask(unknown, ["com.kakao.talk", "com.korail.talk"])["options"], ["카카오톡", "코레일톡"])
        self.assertNotIn("options", ask(unknown, []))  # 앱 5개 전부를 보기로 주지 않는다

    def test_asks_again_after_one_ask(self):
        # SFR-016: 한 번 물은 뒤에도 일이 안 정해지면 다시 묻는다(12-21 결정)
        asking = {**INPUTS["clarifying"], "asked": "task", "goal": {"package": "com.kakao.talk", "version": None, "task": None, "slots": {}}}
        kakao = {"package": "com.kakao.talk", "task": None, "slots": [{"name": "recipient", "value": "누나"}]}
        code = ai02.assemble(asking, finish({**BASE, "goal": kakao, "candidates": ["voice_call", "send_message"]}, "clarifying"))
        self.assertEqual((code["status"], code["goal"]["task"], code["clarify"]["about"]), ("clarify", None, "task"))
        self.assertEqual(code["clarify"]["options"], ["카카오톡 전화 걸기", "카카오톡 메시지 보내기"])

    def test_unreceived_slots_are_null(self):
        ticket = {**BASE, "goal": {"package": "com.korail.talk", "task": "book_ticket", "slots": [{"name": "arrival", "value": "부산"}]}}
        out = ai02.respond(INPUTS["idle"], finish(ticket, "idle"), META)
        self.assertEqual(out["goal"]["slots"], {"departure": None, "arrival": "부산", "date": None, "time": None, "passengers": None})

    def test_book_ticket_values(self):
        def ticket(*slots):
            return {**BASE, "goal": {"package": "com.korail.talk", "task": "book_ticket",
                                     "slots": [{"name": n, "value": v} for n, v in slots]}}
        self.assertEqual(finish(ticket(), "idle")["goal"]["slots"], {})  # 말하지 않은 값은 비워도 된다
        finish(ticket(("date", "2026-03-01"), ("time", "09:30"), ("passengers", "2"), ("arrival", "부산")), "idle")
        for bad in (("passengers", "0"),), (("date", "2026-02-30"),), (("arrival", "부산"), ("arrival", "대구")):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "^S6 "):
                finish(ticket(*bad), "idle")


class SpecExampleTest(unittest.TestCase):
    """명세에 적힌 예시의 status · missing · clarify 대조. 「코드 v3.4」 = AI-02_입출력명세_코드_v3.4 3.1절, 「v1.31」 = AI-02_요청해석_입출력명세_v1.31 5절.
    다른 시험이 이미 보는 예시는 뺐다: 코드 v3.4 예시 1 · v1.31 5.10(값 없음) = test_all_slots_optional, 코드 v3.4 예시 2(5시로) = S34,
    v1.31 5.1 = S01, 5.2 = S21, 5.3 = S37, 5.5 = S47, 5.8 = S43, 5.10(값 있음) = S07.
    예시 1의 기대값 clarify(recipient)는 PR #11(SFR-016)에서 ready로 바뀌었다."""

    def test_status_missing_clarify(self):
        def goal(package, task, **slots):
            return {"package": package, "version": None, "task": task, "slots": slots}
        def oos(request):
            return {"kind": "new", "goal": None, "out_of_scope": {"reason": "device_setting", "request": request}}
        ticket = goal("com.korail.talk", "book_ticket", departure="서울", arrival="부산", date="2026-11-29", time="09:00")
        milk = goal("com.coupang.mobile", "buy_product", product="우유")
        food = goal("com.sampleapp", "order_food", menu="짜장면")
        rejected = ("out_of_scope", [], None)
        for name, phase, asked, before, llm, want in (
            ("코드 v3.4 예시 2 「시간 바꿔 줘」", "guiding", None, ticket, {"kind": "modify", "goal": ticket, "change_target": "time"},
             ("clarify", ["time"], {"about": "time", "question": "몇 시로 바꾸실까요?"})),
            ("코드 v3.4 예시 3 「화면 좀 밝게 해 줘」", "guiding", None, milk, oos("화면 밝기 바꾸기"), rejected),
            ("v1.31 5.4 「폰 글씨 크게 해 줘」", "idle", None, None, oos("글씨 크게 하기"), rejected),
            ("v1.31 5.6 「음료 하나 더 담고 싶어」", "guiding", None, goal("com.sampleapp", "order_food", menu=["짜장면"], quantity=[2]),
             {"kind": "add", "goal": goal("com.sampleapp", "order_food", menu=["짜장면", "음료"], quantity=[2, 1])}, ("ready", [], None)),
            # 질문은 설정 v3.0(코드 v3.4 명세의 기준)부터 공통 문장이고, 보기는 PR #17부터 할 일 ID 대신 이름이다
            ("v1.31 5.7 「엄마한테 연락하고 싶어」", "idle", None, None,
             {"kind": "new", "goal": goal("com.kakao.talk", None, recipient="엄마"), "candidates": ["send_message", "voice_call"]},
             ("clarify", ["task"], {"about": "task", "question": "어떤 걸 도와드릴까요?", "options": ["카카오톡 메시지 보내기", "카카오톡 전화 걸기"]})),
            ("v1.31 5.9 「다른 메뉴로 바꾸고 싶어」", "guiding", None, food, {"kind": "modify", "goal": food, "change_target": "menu"},
             ("clarify", ["menu"], {"about": "menu", "question": "어떤 메뉴로 바꾸실까요?"})),
            ("v1.31 5.11 「와이파이 켜 줘」", "clarifying", "recipient", goal("com.kakao.talk", "send_photo"), oos("와이파이 켜기"), rejected),
        ):
            with self.subTest(name):
                inp = {"phase": phase, "goal": before, "asked": asked}
                wire = json.loads(to_wire({"change_target": None, "out_of_scope": None, "notices": [], **llm}))
                if wire["goal"]:
                    del wire["goal"]["version"]  # 모델 출력에는 없는 칸
                out = ai02.respond(inp, ai02.finish(json.dumps(wire), inp), META)
                self.assertEqual((out["status"], out["missing"], out["clarify"]), want)


class ContractRuleTest(unittest.TestCase):
    def test_ready_add_without_change_is_schema_invalid(self):
        guiding = INPUTS["guiding"]
        same = {"kind": "add", "goal": {"package": guiding["goal"]["package"], "task": guiding["goal"]["task"], "slots": [
            {"name": k, "value": v if isinstance(v, str) else json.dumps(v)} for k, v in guiding["goal"]["slots"].items()]},
                "change_target": None, "out_of_scope": None, "notices": [], "candidates": []}
        with self.assertRaises(ValueError):
            ai02.respond(guiding, finish(same, "guiding"), META)

    def test_out_of_scope_while_asking_app_keeps_goal(self):
        asking = {**INPUTS["clarifying"], "asked": "package",
                  "goal": {"package": None, "version": None, "task": "cancel_order", "slots": {}}}
        llm = finish({**BASE, "goal": None, "out_of_scope": {"reason": "device_setting", "request": "글씨 크게 하기"}},
                     "clarifying")
        out = ai02.respond(asking, llm, META)
        self.assertEqual(out["status"], "out_of_scope")
        self.assertEqual(out["goal"], asking["goal"])  # C2 0.6.0 예외 · 예시 ok07

    def test_station_suffix_dropped(self):
        """「서울역」 · 「서울」 어느 쪽으로 말해도 같은 값을 내보낸다"""
        def run(slots):
            goal = {"package": "com.korail.talk", "task": "book_ticket", "slots": [{"name": k, "value": v} for k, v in slots.items()]}
            return finish({**BASE, "goal": goal}, "idle")

        for dep, arr in (("서울역", "대전역"), ("서울 역", " 대전역 "), ("서울", "대전")):
            with self.subTest(dep=dep, arr=arr):
                out = run({"departure": dep, "arrival": arr})
                self.assertEqual(out["goal"]["slots"], {"departure": "서울", "arrival": "대전"})
        self.assertEqual(run({"arrival": "대전역"})["fixes"], ["station_suffix_dropped"])
        self.assertEqual(run({"arrival": "대전"})["fixes"], [])
        # 역 이름이 아닌 slot은 그대로 둔다
        out = finish({**BASE, "goal": {**PHOTO, "slots": [{"name": "recipient", "value": "김서역"}]}}, "idle")
        self.assertEqual(out["goal"]["slots"], {"recipient": "김서역"})

    def test_station_change_reports_plain_name(self):
        """안내 중 도착역을 「부산역」으로 바꿔도 목표 · 바뀐 값 · 확인 문장에 「부산」이 나간다"""
        inp = {"text": "부산역으로 바꿔 줘", "today": "2026-12-24", "phase": "guiding", "asked": None, "step": "search",
               "goal": {"package": "com.korail.talk", "version": None, "task": "book_ticket",
                        "slots": {"departure": "서울", "arrival": "대전"}}}
        goal = {"package": "com.korail.talk", "app_name": None, "task": "book_ticket",
                "slots": [{"name": "departure", "value": "서울역"}, {"name": "arrival", "value": "부산역"}]}
        llm = ai02.finish(json.dumps({**BASE, "kind": "modify", "change_target": "arrival", "goal": goal}, ensure_ascii=False), inp)
        out = ai02.respond(inp, llm, META)
        self.assertEqual((out["goal"]["slots"]["departure"], out["goal"]["slots"]["arrival"]), ("서울", "부산"))
        self.assertEqual(out["changes"], [{"slot": "arrival", "op": "set", "value": "부산", "before": "대전"}])
        self.assertNotIn("역", out["confirm"])

    def test_changes_while_clarifying(self):
        """앞의 두 건은 백엔드 PR #41의 contracts/examples/v070-ai ok10 · ok11과 같다. ok10의 changes가 비면 bad13이다"""
        korail, baemin = "com.korail.talk", "com.sampleapp"
        ask_app = {"phase": "clarifying", "asked": "package", "step": None,
                   "goal": {"package": None, "version": None, "task": "book_ticket", "slots": {"arrival": "대전"}}}
        ask_task = {**ask_app, "asked": "task", "goal": {**ask_app["goal"], "package": korail, "task": None}}
        guiding = {**ask_app, "phase": "guiding", "asked": None, "step": "search", "goal": {**ask_app["goal"], "package": korail}}
        removed = {"slot": "arrival", "op": "remove", "before": "대전"}
        menu = {"slot": "menu", "op": "add", "value": "짜장면"}

        def turn(inp, text, package, task, slots, kind="new"):
            goal = {"package": package, "app_name": None, "task": task, "slots": [{"name": k, "value": v} for k, v in slots.items()]}
            inp = {**inp, "text": text, "today": "2026-12-03"}
            return ai02.respond(inp, ai02.finish(json.dumps({**BASE, "kind": kind, "goal": goal}, ensure_ascii=False), inp), META)

        for name, args, status, changes in (
            ("ok10 앱을 답하며 값을 바꿈", (ask_app, "코레일톡으로 부산", korail, "book_ticket", {"arrival": "부산"}), "ready",
             [{"slot": "arrival", "op": "set", "value": "부산", "before": "대전"}]),
            ("ok11 다른 앱의 일로 바꿈", (ask_task, "아니 배민에서 짜장면 시켜 줘", baemin, "order_food", {"menu": "짜장면"}), "ready",
             [removed, menu]),
            ("앱만 답함", (ask_app, "코레일톡", korail, "book_ticket", {"arrival": "대전"}), "ready", []),
            ("앱이 바뀌고 할 일을 다시 물음", (ask_task, "아니 카톡으로 아들한테", "com.kakao.talk", None, {"recipient": "아들"}), "clarify",
             [removed, {"slot": "recipient", "op": "add", "value": "아들"}]),
            ("안내 중 완전히 새 일", (guiding, "배민에서 짜장면 시켜 줘", baemin, "order_food", {"menu": "짜장면"}), "ready", []),
        ):
            with self.subTest(name):
                out = turn(*args)
                self.assertEqual((out["status"], out["changes"]), (status, changes))
        with self.assertRaises(ValueError):  # 안내 중 바꾸기인데 앱이 바뀐 답은 지금처럼 거절한다
            turn(guiding, "배민에서 짜장면으로 바꿔 줘", baemin, "order_food", {"menu": "짜장면"}, kind="modify")

    def test_remove_counts_same_quantity(self):
        """수량이 같은 메뉴를 하나 빼도 menu · quantity remove가 모두 나온다. 서버 GoalChanges가 개수까지 비교한다(4.5.2.1 D-3)"""
        def turn(before, after, kind="modify"):
            inp = {**INPUTS["guiding"], "text": "콜라 빼 줘", "step": "cart",
                   "goal": {"package": "com.sampleapp", "version": None, "task": "order_food", "slots": before}}
            llm = {**BASE, "kind": kind, "goal": {"package": "com.sampleapp", "task": "order_food", "slots": after}}
            out = ai02.respond(inp, ai02.finish(to_wire(llm), inp), META)
            return out["changes"], out["confirm"]

        def gone(slot, value):
            return {"slot": slot, "op": "remove", "before": value}

        two = {"menu": ["치킨", "콜라"], "quantity": [1, 1]}
        for name, before, after, changes, confirm in (
            ("값 하나", two, {"menu": "치킨", "quantity": 1}, [gone("menu", "콜라"), gone("quantity", 1)], "치킨 · 1 · 콜라 빼기"),
            ("하나짜리 목록", two, {"menu": ["치킨"], "quantity": [1]}, [gone("menu", "콜라"), gone("quantity", 1)], "치킨 · 1 · 콜라 빼기"),
            ("수량이 다름", {**two, "quantity": [1, 2]}, {"menu": "치킨", "quantity": 1},
             [gone("menu", "콜라"), gone("quantity", 2)], "치킨 · 1 · 콜라 빼기"),
            ("셋 중 둘", {"menu": ["치킨", "콜라", "피자"], "quantity": [1, 1, 1]}, {"menu": "피자", "quantity": 1},
             [gone("menu", "치킨"), gone("menu", "콜라"), gone("quantity", 1), gone("quantity", 1)], "피자 · 1 · 치킨 빼기 · 콜라 빼기"),
            ("수량만 줄임", {**two, "quantity": [2, 2]}, {**two, "quantity": [2, 1]},
             [{"slot": "quantity", "op": "add", "value": 1}, gone("quantity", 2)], "치킨, 콜라 · 2, 1"),
        ):
            with self.subTest(name):
                self.assertEqual(turn(before, after), (changes, f"배민 음식 주문, 맞으세요? {confirm}"))


class RespondTest(unittest.TestCase):
    def test_merges_llm_reason_into_code_fields(self):
        guiding = INPUTS["guiding"]
        llm = {"kind": "new", "goal": None, "change_target": None,
               "out_of_scope": {"reason": "device_setting", "request": "화면 밝기 바꾸기"},
               "notices": [{"reason": "one_at_a_time", "request": "아들한테 카톡 보내기"}], "candidates": []}
        out = ai02.respond(guiding, finish(llm, "guiding"), META)
        self.assertEqual(out["status"], "out_of_scope")
        self.assertEqual(out["goal"], guiding["goal"])  # 진행 중 범위 밖이면 입력 goal을 되살린다
        self.assertEqual(out["out_of_scope"], {
            "reason": "device_setting", "message": "화면 밝기 바꾸기는 폰 설정에서 하셔야 해요.", "alternative": None})
        self.assertEqual(out["notices"], [{
            "reason": "one_at_a_time", "message": "아들한테 카톡 보내기는 지금 일을 마친 뒤에 도와드릴게요.", "alternative": None}])
        self.assertEqual(out["unresolved"], [])
        self.assertIs(out["meta"], META)

    def test_prompt_examples_are_valid_outputs(self):
        lines = ai02.SYSTEM_PROMPT.splitlines()
        pairs = [(json.loads(a[4:]), b[4:]) for a, b in zip(lines, lines[1:]) if a.startswith("입력: ") and b.startswith("출력: ")]
        self.assertEqual(len(pairs), 8)
        statuses = []
        for inp, raw in pairs:
            with self.subTest(text=inp["text"]):
                llm = ai02.finish(raw, inp)
                self.assertEqual(llm["fixes"], [])
                out = ai02.respond(inp, llm, META)
                statuses.append(out["status"])
        self.assertEqual(statuses, ["ready", "ready", "clarify", "ready", "out_of_scope", "ready", "ready", "ready"])
        out = ai02.respond(pairs[5][0], ai02.finish(pairs[5][1], pairs[5][0]), META)
        # 예시 6(SFR-020): 결제 확정이 붙은 주문은 거절하지 않고 안내를 시작하며, 결제는 직접 하라고 알린다
        self.assertEqual((out["status"], out["out_of_scope"]), ("ready", None))
        self.assertEqual(out["notices"], [{"reason": "payment_or_auth", "message": "결제는 대신 해 드릴 수 없어요.", "alternative": None}])

    def test_goal_carries_input_version(self):
        inp = {**INPUTS["guiding"], "goal": {**INPUTS["guiding"]["goal"], "version": "6.1.0"}}
        llm = finish({**BASE, "goal": {**PHOTO, "package": inp["goal"]["package"], "task": inp["goal"]["task"], "slots": []}},
                     "guiding")
        self.assertEqual(ai02.respond(inp, llm, META)["goal"]["version"], "6.1.0")


if __name__ == "__main__":
    unittest.main()
