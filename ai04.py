"""AI-04 화면 판단. 모델 출력과 C2 응답은 별도로 검사한다."""
import json
import math
import re

from jsonschema import Draft202012Validator

from ai02 import PROMPTS
from pick_match import _match, _plain, _time, popup_close, prepare, target

PROMPT_VERSION = "ai04-v0.7"
ROOT = PROMPTS / "pick"
SETTINGS = json.loads((ROOT / "settings.json").read_text(encoding="utf-8"))
END = {task: ending for ending, tasks in SETTINGS["endings"].items() for task in tasks}
SYSTEM = [{"type": "text", "text": (ROOT / "v0.5.md").read_text(encoding="utf-8"),
           "cache_control": {"type": "ephemeral"}}]
# 메뉴가 있는 할 일에만 고르는 규칙 가운데에 넣는다(끝에 붙이면 신뢰도가 낮게 나왔다). 코레일 등 다른 할 일의 프롬프트는 그대로 둔다
FOOD_AFTER = "- 요청하지 않은 상품을 더 담는 버튼은 고르지 않는다. 넘기는 버튼을 고른다.\n"
assert FOOD_AFTER in SYSTEM[0]["text"]
FOOD = [{**SYSTEM[0], "text": SYSTEM[0]["text"].replace(
    FOOD_AFTER, FOOD_AFTER + (ROOT / "food.md").read_text(encoding="utf-8"))}]
SEAT_SELECTION_COMPLETED = "좌석 선택 완료"
KORAIL_SEAT = [*SYSTEM, {"type": "text", "text": (
    "info는 누를 수 없는 화면 글자다. ‘좌석 선택 완료’는 사용자가 좌석을 이미 골랐다는 뜻이다. "
    "좌석 선택을 다시 요구하지 않는다. 다음으로 넘기는 활성 예매 버튼이 하나뿐이면 "
    "그 번호를 TAP하고 confidence는 0.90 이상으로 쓴다. "
    "비활성 예매나 ‘좌석 다시 선택’은 다음으로 넘기는 버튼이 아니다. "
    "이 버튼만 있으면 UNKNOWN을 낸다."
)}]
SCHEMA = json.loads((ROOT / "output.json").read_text(encoding="utf-8"))
VALIDATOR = Draft202012Validator(SCHEMA)
UNSAFE = re.compile(r"무조건|반드시|절대|100%|실패하면|큰일|비밀번호|인증번호|송금|결제|로그인")
TEXT = {"label", "text", "desc", "rid", "cls", "does", "display"}
# 시간표 항목(열차 · 버스 · 항공편 · 상영 시간) 표시: 시각, 항공 편명(KE1234 · OZ 8901 · 7C1101), 버스 노선 번호(1002번 · 6-1번)
SCHEDULE = re.compile(r"\d{1,2}:\d{2}|(?:오전|오후)\s*\d{1,2}\s*시|(?<![A-Za-z0-9])(?:[A-Z]{2}|[A-Z]\d|\d[A-Z])\s?\d{2,4}(?!\d)"
                      r"|(?<!\d)\d{1,4}(?:-\d{1,2})?번(?!째)")

# 말한 메뉴가 화면에 있어도 TAP으로 두는 기능 버튼(소유자 결정 12/22). 닫기 등은 pick_match.POPUP으로 본다
# shortcut: 글자로만 가려서 「라면 담기」처럼 다른 메뉴 이름이 붙은 버튼도 통과한다. 버튼 종류가 후보에 오면 그 값으로 바꾼다
FUNCTION = re.compile(r"담기|장바구니|주문하기|검색|뒤로|이전|다음|확인|더보기")


def unknown(confidence=0):
    return dict(action="UNKNOWN", pick=None, scroll=None, say=None, confidence=confidence, alt_pick=None)


def korail_seat_completed(body):
    goal = body["goal"]
    return (goal.get("package") == "com.korail.talk" and goal["task"] == "book_ticket"
            and any(text.strip() == SEAT_SELECTION_COMPLETED for text in body.get("info", [])))


def request(body):
    history = [h["picked"] for h in body.get("history", [])]
    candidates = prepare(body)
    for c in candidates:
        c["repeated"] = bool(c["display"] and history[-2:] == [c["display"]] * 2)
    goal = body["goal"]
    structure = [{k: v for k, v in c.items() if k not in TEXT} for c in candidates]
    data = {"goal": {"task": goal["task"], "slots": goal["slots"]}, "history": history,
            "info": body.get("info", []), "retry_hint": body.get("retry_hint"),
            "candidates": [{k: v for k, v in c.items() if k in TEXT or k == "idx"} for c in candidates]}
    context = {"step": body["step"], "ending": END.get(goal["task"], "완료 판단 보류"), "candidates": structure}
    screen = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e")
    content = json.dumps(context, ensure_ascii=False) + "\n<screen_text>" + screen + "</screen_text>"
    system = FOOD if "menu" in goal["slots"] else SYSTEM
    if korail_seat_completed(body):
        system = KORAIL_SEAT
    return {"max_tokens": 300, "thinking": {"type": "disabled"}, "system": system,
            "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            "messages": [{"role": "user", "content": content}]}, candidates


BLOCKED = {"sold_out": "지금은 품절이에요", "closed": "지금은 영업이 끝났어요", "condition_unmet": "주문 조건이 맞지 않아요",
           "out_of_area": "배달할 수 없는 곳이에요", "payment_failed": "결제가 되지 않았어요", "unknown": "지금은 진행할 수 없어요"}


def obj(word, quote=False):
    """앞말 받침으로 을/를을 고른다. 숫자는 읽는 소리(0 영 · 1 일 · 2 이 …), 영어 · 기호로 끝나면 「'글자' 버튼을」"""
    word = word.strip()
    last = word[-1:]
    shown = f"'{word}'" if quote else word
    if "가" <= last <= "힣":
        return shown + ("을" if (ord(last) - 0xAC00) % 28 else "를")
    if last.isdecimal():
        return shown + ("를" if last in "2459" else "을")  # 이 · 사 · 오 · 구만 받침 없음. 0(영) · 10(십) · 100(백)은 받침
    return f"'{word}' 버튼을" if quote else f"'{word}' 항목을"


def say(action, c=None, out=None):
    """안내 문장은 모델이 아니라 코드 템플릿으로 만든다(설계 v0.1 8절). 모델이 쓰는 것은 choose_what · input_what 낱말뿐"""
    out = out or {}
    if action == "TAP":
        if c.get("named"):
            return "표시한 곳을 눌러 주세요"
        if (c.get("editable") or c.get("role") == "INPUT") and out.get("input_what"):
            text = f"여기에 {obj(out['input_what'])} 입력해 주세요"
        else:
            text = f"{obj(c['display'], quote=True)} 눌러 주세요"
    elif action == "PICK_BY_USER":
        what = out.get("choose_what") or "항목"
        text = f"원하시는 {obj(what)} 골라 주세요"
    else:
        text = {"SCROLL": "화면을 위로 밀어 보세요", "WAIT": "잠시만 기다려 주세요"}.get(action)
    return None if text is None or UNSAFE.search(text) or len(text) > 80 else text


def finish(raw, candidates, body):
    out = json.loads(raw)
    VALIDATOR.validate(out)
    action, idx, confidence, blocked = out["action"], out["pick"], out["confidence"], out["blocked"]
    if not math.isfinite(confidence) or not 0 <= confidence <= 1 or any(
            len(out[k] or "") > 80 for k in ("choose_what", "input_what", "expect_next")):
        raise ValueError("range")
    if ((action == "TAP") != (idx is not None) or out["done"] != (action == "DONE")
            or blocked and action != "UNKNOWN"):
        raise ValueError("action")
    c = None
    if action == "TAP":
        c = next((c for c in candidates if c["idx"] == idx), None)
        if type(idx) is not int or not c:
            raise ValueError("pick")
        if c.get("enabled") is False:
            if (len(candidates) == 1 and c["role"] == "BUTTON"
                    and c["display"] in ("예매", "바로 예매") and korail_seat_completed(body)):
                return unknown(confidence)
            raise ValueError("pick")
        if c["forbidden"] or c["repeated"] or not c["display"]:
            return unknown()
        # 이미 목표와 같은 역이 든 칸은 강조하지 않는다. shortcut: 「출발역 서울 선택됨」 모양만 거른다. 칸의 현재 값이 후보에 따로 오면 그 값으로 바꾼다
        m = re.fullmatch(r"(출발|도착)역?\s+(.+?)\s*선택됨", c["display"])
        if m and _match(body["goal"]["slots"].get({"출발": "departure", "도착": "arrival"}[m[1]]), m[2]):
            return unknown()
        if (re.search(r"\d{1,2}:\d{2}.*\d{1,2}:\d{2}", c["display"])
                or re.search(r"일반실|특실|자유석|좌석 선택", c["display"])):
            return dict(unknown(), action="PICK_BY_USER", say=say("PICK_BY_USER"))
        # 결정 4(12/20): 버스 · 항공편 · 상영 시간은 말했더라도 사용자가 고른다. 시간표 같은 후보가 둘 이상이면 PICK_BY_USER
        # shortcut: 글자가 시각뿐이고 말한 시각과 같은 칸(시각 고르기 칸, 설계 v0.1 6절)은 TAP으로 둔다. 시각만 적힌 상영 시간 버튼도 여기서는 못 가린다
        if (SCHEDULE.search(c["display"]) and sum(bool(SCHEDULE.search(o["display"])) for o in candidates) > 1
                and not ("time" in c["matches"] and _time(c["display"]))):
            return dict(unknown(), action="PICK_BY_USER", say=say("PICK_BY_USER"))
        if any(k in c["matches"] for k in ("quantity", "recipient", "passengers", "option")):
            return dict(unknown(), action="PICK_BY_USER", say=say("PICK_BY_USER"))
        # 결정 4(12/20) 말한 메뉴 강조: 말한 메뉴와 같음(가격 · 배지를 뗀 글자, pick_match._plain)인 후보가 하나뿐일 때만 TAP.
        # 여럿이면 PICK_BY_USER(12/19 통합안 2절 ①, 설계 v0.1 6절 규칙 6). 0.9 미만이면 아래 신뢰도 검사에서 UNKNOWN(결정 1)
        menu = body["goal"]["slots"].get("menu")
        menus = menu if isinstance(menu, list) else [menu]
        if menu and "장바구니 보기" in c["display"]:
            # 버튼과 자식의 개수가 우선이다. shortcut: 연결 정보가 없으면 「N개」만 적힌 화면 글자를 쓴다.
            cart = target(c)
            counts = [int(m[1]) for item in candidates if target(item) == cart
                      for text in (item.get("text"), item.get("desc"))
                      if (m := re.fullmatch(r"(?:장바구니 보기\s*)?(\d+)\s*개", (text or "").strip()))]
            if not counts:
                labels = list(body.get("info") or [])
                labels.extend(text for item in candidates if item.get("parent_idx") is None
                              for text in (item.get("text"), item.get("desc")) if text)
                counts = [int(m[1]) for text in labels if (m := re.fullmatch(r"(\d+)\s*개", text.strip()))]
            if counts and max(counts) < len(menus):
                return unknown(confidence)
        if "menu" in c["matches"]:
            value = next(v for v in menus if _match(v, c["display"]))
            if sum(_match(value, o["display"]) for o in candidates) > 1:
                return dict(unknown(), action="PICK_BY_USER", say=say("PICK_BY_USER"))
        # 말한 메뉴와 같음인 칸을 두고 기능 버튼이 아닌 다른 칸을 골랐거나, 고른 칸이 말한 메뉴를 포함만 하면(김밥 → 참치김밥) 사용자가 고른다
        elif (not (c["popup"] or FUNCTION.search(c["display"])) and any("menu" in o["matches"] for o in candidates)
              or any(isinstance(v, str) and _plain(v) and _plain(v) in _plain(c["display"]) for v in menus)):
            return dict(unknown(), action="PICK_BY_USER", say=say("PICK_BY_USER"))
        # 같은 이름 닫기가 여럿이면 폰이 덮는 창 안이라고 알려 준 하나로 정한다. 모델이 창 밖 닫기를 골라도 그 칸으로 바꾼다
        # shortcut: 옵션 창 · 결제 · 로그인은 모델이 답한 screen_type으로만 거른다. 창 종류가 후보에 오면 그 값으로 바꾼다
        same = [o for o in candidates if o["display"] == c["display"]]
        close = None if out["screen_type"] in ("option", "sensitive") else popup_close(same)
        if close:
            c, idx = close, close["idx"]
        # 같은 글자 버튼이 여럿이면 사용자가 고른다. 그중 하나라도 금지면 고르라고 안내하지 않는다
        elif len(same) > 1:
            if any(o["forbidden"] for o in same):
                return unknown()
            if len({target(o) for o in same}) > 1:
                return dict(unknown(), action="PICK_BY_USER", say=say("PICK_BY_USER"))
    # 후보 글자가 모두 같아도 사용자가 고른다. 글자가 없거나, 금지가 섞였거나, 반복이면 고르라고 안내하지 않는다
    if (action == "PICK_BY_USER" and len(candidates) > 1 and len({c["display"] for c in candidates}) == 1
            and any(not c["display"] or c["forbidden"] or c["repeated"] for c in candidates)):
        return unknown(confidence)
    if action == "SCROLL" and [h["picked"] for h in body.get("history", [])][-2:] == ["SCROLL"] * 2:
        return unknown()
    # 판단 순서(결정 4, 12/20 · 설계 v0.1 8절): 금지 · 반복 · 시간표 · 메뉴 등 강조할 수 있는 칸인지 → 막힘 → second → 신뢰도 → 끝
    # 막힘은 신뢰도 · second와 상관없이 낸다. 뒤에 두면 막힌 화면이 막힘 안내 없이 「모르겠어요」로 끝난다
    if blocked:
        return dict(unknown(confidence), blocked={"reason": blocked["reason"], "message": BLOCKED[blocked["reason"]]})
    # second가 있으면 둘로 좁혀도 후보를 알리지 않는다(SFR-034)
    if out["second"] is not None:
        return unknown(confidence)
    # 팀장 확정 12/20: TAP은 0.9 이상만 강조. SCROLL · WAIT · PICK_BY_USER는 0.6 미만이면 UNKNOWN
    # 12/30 배민 채점에서 0.6 ~ 0.9 구간 정답률이 90% 이상이면 TAP 기준을 0.6으로 내리는 것을 검토
    if action != "UNKNOWN" and confidence < SETTINGS["high" if action == "TAP" else "low"]:
        return unknown(confidence)
    # shortcut: 서버가 「다 되셨어요?」 ASK를 처리하기 전까지 애매한 끝(0.9 미만)은 UNKNOWN. 플랫폼 준비 뒤 ASK로 바꾼다
    if action == "DONE" and (body["goal"]["task"] not in END or confidence < SETTINGS["high"]):
        return unknown(confidence)
    return dict(action=action, pick=idx, scroll={"dir": "NEXT"} if action == "SCROLL" else None,
                say=say(action, c, out), confidence=confidence, expect_next=out["expect_next"], alt_pick=None)
