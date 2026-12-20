"""AI-04 화면 판단. 모델 출력과 C2 응답은 별도로 검사한다."""
import json
import math
import re

from jsonschema import Draft202012Validator

from ai02 import PROMPTS
from pick_match import prepare

PROMPT_VERSION = "ai04-v0.1"
ROOT = PROMPTS / "pick"
SETTINGS = json.loads((ROOT / "settings.json").read_text(encoding="utf-8"))
END = {task: ending for ending, tasks in SETTINGS["endings"].items() for task in tasks}
SYSTEM = [{"type": "text", "text": (ROOT / "v0.1.md").read_text(encoding="utf-8"),
           "cache_control": {"type": "ephemeral"}}]
SCHEMA = json.loads((ROOT / "output.json").read_text(encoding="utf-8"))
VALIDATOR = Draft202012Validator(SCHEMA)
UNSAFE = re.compile(r"무조건|반드시|절대|100%|실패하면|큰일|비밀번호|인증번호|송금|결제|로그인")
TEXT = {"label", "text", "desc", "rid", "cls", "does", "display"}


def unknown(confidence=0):
    return dict(action="UNKNOWN", pick=None, scroll=None, say=None, confidence=confidence, alt_pick=None)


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
    return {"max_tokens": 300, "thinking": {"type": "disabled"}, "system": SYSTEM,
            "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            "messages": [{"role": "user", "content": content}]}, candidates


BLOCKED = {"sold_out": "지금은 품절이에요", "closed": "지금은 영업이 끝났어요", "condition_unmet": "주문 조건이 맞지 않아요",
           "out_of_area": "배달할 수 없는 곳이에요", "payment_failed": "결제가 되지 않았어요", "unknown": "지금은 진행할 수 없어요"}


def obj(word):
    """을/를. 한글 끝 글자의 받침으로 고르고, 한글이 아니면 「을(를)」"""
    last = word.strip()[-1:]
    if not "가" <= last <= "힣":
        return "을(를)"
    return "을" if (ord(last) - 0xAC00) % 28 else "를"


def say(action, c=None, out=None):
    """안내 문장은 모델이 아니라 코드 템플릿으로 만든다(설계 v0.1 8절). 모델이 쓰는 것은 choose_what · input_what 낱말뿐"""
    out = out or {}
    if action == "TAP":
        if c.get("named"):
            return "표시한 곳을 눌러 주세요"
        if (c.get("editable") or c.get("role") == "INPUT") and out.get("input_what"):
            text = f"여기에 {out['input_what']}{obj(out['input_what'])} 입력해 주세요"
        else:
            text = f"'{c['display']}'{obj(c['display'])} 눌러 주세요"
    elif action == "PICK_BY_USER":
        what = out.get("choose_what") or "항목"
        text = f"원하시는 {what}{obj(what)} 골라 주세요"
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
        if type(idx) is not int or not c or not c.get("enabled", True):
            raise ValueError("pick")
        if c["forbidden"] or c["repeated"] or not c["display"]:
            return unknown()
        if (re.search(r"\d{1,2}:\d{2}.*\d{1,2}:\d{2}", c["display"])
                or re.search(r"일반실|특실|자유석|좌석 선택", c["display"])):
            return dict(unknown(), action="PICK_BY_USER", say=say("PICK_BY_USER"))
        if any(k in c["matches"] for k in ("menu", "quantity", "recipient", "passengers", "option")):
            return dict(unknown(), action="PICK_BY_USER", say=say("PICK_BY_USER"))
        if sum(other["display"] == c["display"] for other in candidates) > 1:
            return unknown()
    if action == "PICK_BY_USER" and len(candidates) > 1 and len({c["display"] for c in candidates}) == 1:
        return unknown(confidence)
    if action == "SCROLL" and [h["picked"] for h in body.get("history", [])][-2:] == ["SCROLL"] * 2:
        return unknown()
    # second가 있으면 둘로 좁혀도 후보를 알리지 않는다(SFR-034)
    if out["second"] is not None:
        return unknown(confidence)
    # 0.6 이상 0.9 미만(중간)도 TAP한다(12/19 확정). 12/23~29 채점에서 중간 구간 정답률이 90% 미만이면
    # settings.json "low"를 0.9로 올려 높음만 TAP하게 되돌린다(설계 v0.1 8절 · 12절)
    if (action != "UNKNOWN" or blocked) and confidence < SETTINGS["low"]:
        return unknown(confidence)
    # shortcut: 서버가 「다 되셨어요?」 ASK를 처리하기 전까지 애매한 끝(0.9 미만)은 UNKNOWN. 플랫폼 준비 뒤 ASK로 바꾼다
    if action == "DONE" and (body["goal"]["task"] not in END or confidence < SETTINGS["high"]):
        return unknown(confidence)
    if blocked:
        return dict(unknown(confidence), blocked={"reason": blocked["reason"], "message": BLOCKED[blocked["reason"]]})
    return dict(action=action, pick=idx, scroll={"dir": "NEXT"} if action == "SCROLL" else None,
                say=say(action, c, out), confidence=confidence, expect_next=out["expect_next"], alt_pick=None)
