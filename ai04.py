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


def finish(raw, candidates, body):
    out = json.loads(raw)
    VALIDATOR.validate(out)
    action, idx, confidence = out["action"], out["pick"], out["confidence"]
    blocked = out.pop("blocked")
    if not math.isfinite(confidence) or not 0 <= confidence <= 1 or len(out["say"] or "") > 80:
        raise ValueError("range")
    if (action == "TAP") != (idx is not None) or (action == "SCROLL") != (out["scroll"] is not None):
        raise ValueError("action")
    if blocked:
        if action != "UNKNOWN" or not 1 <= len(blocked["message"]) <= 30:
            raise ValueError("blocked")
        if UNSAFE.search(blocked["message"]):
            blocked["message"] = "진행이 어려워요"
        out["blocked"] = blocked
    if action == "TAP":
        c = next((c for c in candidates if c["idx"] == idx), None)
        if type(idx) is not int or not c or not c.get("enabled", True):
            raise ValueError("pick")
        if c["forbidden"] or c["repeated"] or not c["display"]:
            return unknown()
        if (re.search(r"\d{1,2}:\d{2}.*\d{1,2}:\d{2}", c["display"])
                or re.search(r"일반실|특실|자유석|좌석 선택", c["display"])):
            return dict(unknown(), action="PICK_BY_USER")
        if any(k in c["matches"] for k in ("menu", "quantity", "recipient", "passengers", "option")):
            return dict(unknown(), action="PICK_BY_USER")
        if sum(other["display"] == c["display"] for other in candidates) > 1:
            return unknown()
    if action == "PICK_BY_USER" and len(candidates) > 1 and len({c["display"] for c in candidates}) == 1:
        return unknown(confidence)
    if action == "DONE" and body["goal"]["task"] not in END:
        return unknown()
    # shortcut: 서버의 중간 신뢰도 차단 전까지 AI도 강조와 완료를 보류한다. 플랫폼 합의 뒤 일원화한다
    if action in ("TAP", "DONE") and confidence < SETTINGS["high"]:
        return unknown(confidence)
    if action == "SCROLL" and [h["picked"] for h in body.get("history", [])][-2:] == ["SCROLL"] * 2:
        return unknown()
    if action in ("UNKNOWN", "WAIT", "DONE") or UNSAFE.search(out["say"] or ""):
        out["say"] = None
    return dict(out, alt_pick=None)
