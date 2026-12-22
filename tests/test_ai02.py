"""ai02 보정 · 조립 검사. 모델 · 서버 없이 돈다: python -m unittest tests.test_ai02"""
import json
import unittest
from pathlib import Path

from jsonschema import ValidationError

import ai02

SCENARIOS = json.loads(Path(__file__).with_name("AI-02_시나리오_v0.5.json").read_text(encoding="utf-8"))
INPUTS = {p: next(s["input"] for s in SCENARIOS if s["input"]["phase"] == p) for p in ("idle", "clarifying", "guiding")}
C2_KEYS = {"kind", "status", "goal", "changes", "unresolved", "missing", "clarify", "confirm", "out_of_scope", "notices", "meta"}
META = {"latency_ms": 0, "input_tokens": 0, "output_tokens": 0}
PHOTO = {"package": "com.kakao.talk", "task": "send_photo", "slots": [{"name": "recipient", "value": "아들"}]}
BASE = {"kind": "new", "goal": PHOTO, "change_target": None, "out_of_scope": None, "notices": [], "candidates": []}


def to_wire(llm):
    """정답 LLM 출력을 모델 응답 형식(slots는 name · value 배열, 값은 문자열)으로 바꾼다"""
    g = llm["goal"]
    wire_goal = None if g is None else {**g, "slots": [
        {"name": k, "value": v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)} for k, v in g["slots"].items()]}
    return json.dumps({"candidates": [], **llm, "goal": wire_goal}, ensure_ascii=False)


def finish(llm, phase):
    return ai02.finish(json.dumps(llm, ensure_ascii=False), INPUTS[phase])


def with_apps(inp, installed):
    return {**inp, "installed_apps": None if installed is None else [{"package": p, "name": "앱"} for p in installed]}


def canon_changes(cs):
    return sorted(json.dumps([c["slot"], c["op"], ai02.norm(c.get("value")), ai02.norm(c.get("before"))], ensure_ascii=False)
                  for c in cs)


class ScenarioTest(unittest.TestCase):
    def test_expected_llm_output_assembles_to_expected_code(self):
        scored = [s for s in SCENARIOS if s["scored"]]
        self.assertEqual(len(scored), 65)
        for sc in scored:
            with self.subTest(sc["id"]):
                inp, e = sc["input"], sc["expected"]["code"]
                llm = ai02.finish(to_wire(sc["expected"]["llm"]), inp)
                self.assertEqual(llm["fixes"], [])
                code = ai02.assemble(inp, llm)
                # 시나리오 v0.5 정답은 필수 slot도 되물었다. SFR-016부터는 일 · 앱 · change_target만 남는다
                want = [m for m in e["missing"] if m in ("task", "package", llm["change_target"])]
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
                self.assertEqual(set(ai02.respond(inp, llm, META)), C2_KEYS)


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

    def test_confirm_question_with_heard_values(self):
        # SFR-019: 질문과 들은 값을 나누고 빈 값은 빼며 날짜는 읽히게 쓴다
        goal = {"package": "com.korail.talk", "task": "book_ticket",
                "slots": {"departure": None, "arrival": "부산", "date": "2026-12-30", "time": "17:30", "passengers": None}}
        self.assertEqual(ai02.confirm_text(goal, "new"), "코레일 기차표 예매, 맞으세요? 부산 · 12월 30일 · 17시 30분")
        # add · modify도 빈 값이 있으면 「에서 부산 가는 표」 대신 같은 질문 꼴을 쓴다
        self.assertEqual(ai02.confirm_text(goal, "modify"), "코레일 기차표 예매, 맞으세요? 부산 · 12월 30일 · 17시 30분")
        full = {**goal, "slots": {**goal["slots"], "departure": "서울", "time": "09:00"}}
        self.assertEqual(ai02.confirm_text(full, "modify"), "12월 30일 9시 서울에서 부산 가는 표 끊으시려는 거죠?")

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
            inp = with_apps(base, installed)
            llm = ai02.finish(json.dumps({**BASE, "goal": goal, "candidates": list(cands)}), inp)
            return ai02.respond(inp, llm, META)
        cancel = {"package": None, "task": "cancel_order", "slots": []}
        baemin, coupang, rail, kakao = "com.sampleapp", "com.coupang.mobile", "com.korail.talk", "com.kakao.talk"
        self.assertEqual(ask([baemin, coupang], cancel)["clarify"]["options"], ["배달의민족", "쿠팡"])
        self.assertEqual(ask(None, cancel)["clarify"]["options"], ["배달의민족", "쿠팡"])  # 정보 없음이면 거르지 않는다
        # 할 수 있는 깔린 앱이 하나면 묻지 않고 그 앱으로 확인받는다
        out = ask([rail, baemin], {**cancel, "slots": [{"name": "product", "value": "우유"}]})
        self.assertEqual((out["status"], out["goal"]["package"], out["goal"]["slots"]), ("ready", baemin, {}))
        self.assertEqual(out["confirm"], "배민 주문 취소, 맞으세요?")
        # 할 일을 모르면 모델이 짐작한 후보 중 깔린 앱만
        unknown = {"package": None, "task": None, "slots": []}
        self.assertNotIn("options", ask([rail, baemin], unknown, [kakao, rail])["clarify"])
        self.assertEqual(ask([rail, baemin, kakao], unknown, [kakao, rail])["clarify"]["options"], ["카카오톡", "코레일톡"])
        out = ask([rail, baemin], {**cancel, "package": coupang})
        self.assertEqual((out["status"], out["goal"]["package"]), ("ready", coupang))

    def test_no_installed_app_stops_instead_of_asking(self):
        # SFR-055: 정보가 왔고 할 앱이 0개면 알리고 끝낸다. 되묻는 중 · 안내 중에는 입력 goal을 그대로 돌려준다(C2 S3)
        rail, coupang = "com.korail.talk", "com.coupang.mobile"
        asking = {**INPUTS["clarifying"], "asked": "package",
                  "goal": {"package": None, "version": None, "task": "cancel_order", "slots": {}}}
        cancel = {"package": None, "task": "cancel_order", "slots": []}

        def run(inp, goal=cancel, **over):
            llm = ai02.finish(json.dumps({**BASE, "goal": goal, **over}), inp)
            return llm, ai02.respond(inp, llm, META)
        for name, base in (("idle", INPUTS["idle"]), ("clarifying", asking), ("guiding", INPUTS["guiding"])):
            for installed in ([], [rail]):
                with self.subTest(name, installed=installed):
                    llm, out = run(with_apps(base, installed))
                    self.assertEqual((out["kind"], out["status"], out["missing"], out["changes"]), ("new", "out_of_scope", [], []))
                    self.assertEqual((out["clarify"], out["confirm"]), (None, None))
                    self.assertEqual(out["out_of_scope"], {
                        "reason": "no_installed_app", "message": "지금 폰에 그 일을 할 앱이 없어 안내가 어려워요", "alternative": None})
                    self.assertEqual(out["goal"], base["goal"] and {"version": None, **base["goal"]})
                    self.assertEqual(llm["fixes"], ["no_installed_app"])
            with self.subTest(name, installed="null · 없음"):
                for inp in (with_apps(base, None), base):
                    self.assertEqual(run(inp)[1]["clarify"]["about"], "package")
            with self.subTest(name, installed="직접 말한 앱"):
                out = run(with_apps(base, []), {**cancel, "package": coupang})[1]
                self.assertEqual((out["status"], out["goal"]["package"]), ("ready", coupang))
        # 할 일을 몰라도 깔린 앱이 있으면 묻고, 하나도 없으면 끝낸다
        unknown = {"package": None, "task": None, "slots": []}
        self.assertEqual(run(with_apps(INPUTS["idle"], [rail]), unknown)[1]["status"], "clarify")
        self.assertEqual(run(with_apps(INPUTS["idle"], []), unknown)[1]["out_of_scope"]["reason"], "no_installed_app")
        # 그만두기와 모델이 정한 범위 밖 이유는 바꾸지 않는다
        self.assertEqual(run(with_apps(asking, []), None, kind="cancel")[1]["status"], "ready")
        oos = {"reason": "device_setting", "request": "글씨 크게 하기"}
        self.assertEqual(run(with_apps(INPUTS["idle"], []), None, out_of_scope=oos)[1]["out_of_scope"]["reason"], "device_setting")

    def test_model_cannot_answer_no_installed_app(self):
        # 모델은 깔린 앱을 모른다. 이 이유는 코드만 정한다
        self.assertNotIn("no_installed_app", json.dumps(ai02.SCHEMA) + ai02.SYSTEM_PROMPT)

    def test_app_answer_keeps_asked_task(self):
        def answer(text, package, task, stored=None):
            inp = {**INPUTS["clarifying"], "text": text, "asked": "package",
                   "goal": {"package": None, "version": None, "task": "cancel_order", "slots": stored or {}}}
            return ai02.finish(json.dumps({**BASE, "goal": {"package": package, "task": task, "slots": []}}), inp)
        for text in ("배달의민족", "배민이요.", "배민으로 할게요", "배민에서 해 줘"):
            with self.subTest(text):
                llm = answer(text, "com.sampleapp", "reorder")
                self.assertEqual((llm["goal"]["task"], llm["fixes"]), ("cancel_order", ["task_restored"]))
        llm = answer("쿠팡", "com.coupang.mobile", "reorder", {"product": "우유"})
        self.assertEqual(llm["goal"], {"package": "com.coupang.mobile", "task": "cancel_order", "slots": {"product": "우유"}})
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
        self.assertEqual(len(pairs), 6)
        for inp, raw in pairs:
            with self.subTest(text=inp["text"]):
                llm = ai02.finish(raw, inp)
                self.assertEqual(llm["fixes"], [])
                out = ai02.respond(inp, llm, META)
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
