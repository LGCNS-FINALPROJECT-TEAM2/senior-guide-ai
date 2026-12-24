"""python eval/connectome_check.py 커넥톰.json [...]

커넥톰 명세서 v1.13의 필수 칸 · 값 · 화면 연결을 검사한다. 잘못된 곳을 한 줄씩 모두 쓰고, 있으면 종료 코드 1을 반환한다.
모양은 백엔드 계약 사본(eval/c3-connectome.schema.json, 커밋 990bd50)으로, M1 ~ M9는 명세가 가리키는 check_map.py와 같은 번호로 검사한다."""
import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

FORMATS = FormatChecker(formats=())
SCHEMA = Draft202012Validator(
    json.loads(Path(__file__).with_name("c3-connectome.schema.json").read_text(encoding="utf-8")), format_checker=FORMATS)
SLOT = re.compile(r"\{([^{}]*)\}")
# 명세 「지도 반영 내역」 검사 예외: 안내 순간 엔진이 만드는 값. 날짜 값은 slots에 date가 있을 때만 만들 수 있다
DATE_VALUES = {"date_home", "date_ym", "date_d", "date_say"}
RESERVED = {"button_text", "home_departure", "home_passengers", "home_seat"}


@FORMATS.checks("date-time", raises=ValueError)
def zoned(value):
    return not isinstance(value, str) or datetime.fromisoformat(value).tzinfo is not None


def rows(data, key):
    """(위치, 항목). 모양이 틀린 항목은 스키마 검사가 알리므로 건너뛴다"""
    items = data.get(key)
    return [(f"{key}[{i}]", x) for i, x in enumerate(items) if isinstance(x, dict)] if isinstance(items, list) else []


def text(item, key):
    value = item.get(key)
    return value if isinstance(value, str) else None


def texts(value):
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        value = list(value.values())
    return [t for v in value for t in texts(v)] if isinstance(value, list) else []


def shape(data):
    for e in SCHEMA.iter_errors(data):
        where = "".join(f"[{p}]" if isinstance(p, int) else f".{p}" for p in e.absolute_path).lstrip(".") or "(맨 위)"
        message = e.message
        # 이 두 규칙의 기본 문구는 항목 전체를 찍어 무엇이 틀렸는지 보이지 않는다
        if e.validator == "anyOf":
            message = "하나 이상 필요: " + " | ".join(" + ".join(s["required"]) for s in e.validator_value)
        elif e.validator == "not":
            message = "쓸 수 없는 칸: " + ", ".join(e.validator_value["required"])
        yield where, f"모양 {message}"


def meaning(data):
    screens, edges, features = (rows(data, k) for k in ("screens", "edges", "features"))
    for items, key in ((screens, "key"), (edges, "id"), (features, "key")):
        seen = Counter()
        for at, x in items:
            name = text(x, key)
            seen[name] += 1
            if name is not None and seen[name] > 1:
                yield f"{at}.{key}", f"M1 {name} 겹침"

    by_key = {text(s, "key"): s for _, s in screens}
    slots = {text(f, "key"): set(texts(f.get("slots"))) for _, f in features}

    def unknown(at, item, key):
        name = text(item, key)
        if name is not None and name not in by_key:
            yield f"{at}.{key}", f"M2 {name} 없는 화면"

    for at, e in edges:
        yield from unknown(at, e, "from")
        yield from unknown(at, e, "to")
        action, feature = text(e, "action"), text(e, "feature")
        if feature is not None and feature not in slots:
            yield f"{at}.feature", f"M2 {feature} 없는 업무"
        source, target = by_key.get(text(e, "from"), {}), by_key.get(text(e, "to"), {})
        if source.get("risk") in ("STOP", "WAIT") and action in ("TAP", "SCROLL", "PICK_BY_USER"):
            yield f"{at}.action", f"M3 {source['risk']} 화면 {e['from']}에서 {action}"
        allowed = slots[feature] if feature in slots else set().union(*slots.values())
        allowed = allowed | RESERVED | (DATE_VALUES if "date" in allowed else set())
        for key in ("selector", "repeat_until", "say"):
            for slot in SLOT.findall("\n".join(texts(e.get(key)))):
                if slot not in allowed:
                    yield f"{at}.{key}", f"M4 자리표시자 {{{slot}}}가 업무 slots에 없음"
        if action == "TAP" and e.get("confirm") is not True:
            if source.get("risk") == "CONFIRM":
                yield f"{at}.confirm", f"M7 CONFIRM 화면 {e['from']}에서 나가는 TAP은 true 필요"
            if target.get("risk") == "WAIT" and target.get("sensitive_kind") in ("PAYMENT", "TRANSFER"):
                yield f"{at}.confirm", f"M8 결제 · 송금 화면 {e['to']}로 들어가는 TAP은 true 필요"
        if e.get("confirm") is True and e.get("important") is False:
            yield f"{at}.important", "M9 confirm: true와 false를 함께 쓸 수 없음"
        selector = e.get("selector")
        if isinstance(selector, dict) and selector.get("pick") == "nearest_to_text" and "near_text" not in selector:
            yield f"{at}.selector.near_text", "선택자 pick이 nearest_to_text면 필요"

    for at, f in features:
        route = f.get("route") if isinstance(f.get("route"), list) else []
        for i, name in enumerate(route):
            if isinstance(name, str) and name not in by_key:
                yield f"{at}.route[{i}]", f"M2 {name} 없는 화면"
        # 다른 업무 전용 이동으로는 이 업무의 경로를 이을 수 없다
        links = [(text(e, "from"), text(e, "to")) for _, e in edges if e.get("feature") in (None, f.get("key"))]
        for i, (a, b) in enumerate(zip(route, route[1:]), 1):
            if not all(isinstance(x, str) and x in by_key for x in (a, b)) or by_key[a].get("risk") == "STOP":
                continue  # STOP 화면은 짚지 않고 사용자가 직접 지나간다
            reached, size = {a}, 0
            while len(reached) > size:
                size = len(reached)
                reached |= {y for x, y in links if x in reached}
            if b not in reached:
                yield f"{at}.route[{i}]", f"M5 {a}에서 {b}로 가는 이동이 없음"
        done = f.get("done")
        if isinstance(done, dict):
            yield from unknown(f"{at}.done", done, "screen")
            yield from unknown(f"{at}.done", done, "after")
            after, screen = done.get("after"), done.get("screen")
            if after in route and screen in route and route.index(after) >= route.index(screen):
                yield f"{at}.done.after", f"M6 {after}가 완료 화면 {screen}보다 앞이 아님"


def check(data):
    found = list(shape(data))
    return found + list(meaning(data)) if isinstance(data, dict) else found


def main(paths):
    if not paths:
        print(__doc__)
        return 2
    failed = False
    for path in paths:
        try:
            found = check(json.loads(Path(path).read_text(encoding="utf-8")))
        except (OSError, ValueError) as error:
            found = [("(파일)", f"읽지 못함 {error}")]
        for where, message in found:
            print(f"{path}: {where}: {message}")
        print(f"{path}: " + (f"문제 {len(found)}건" if found else "통과"))
        failed |= bool(found)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
