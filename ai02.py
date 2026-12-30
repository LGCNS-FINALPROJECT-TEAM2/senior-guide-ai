"""AI-02 요청 해석 v3.4: 프롬프트 · LLM 출력 스키마 · 보정 · 조립.

모델 호출은 main.py가 한다. 이 모듈은 네트워크를 쓰지 않는다.
기준: docs AI-02_입출력명세_LLM_v3.4 · AI-02_입출력명세_코드_v3.4, 노트북 AI-02_모델비교_v3.4의 finish · assemble.
v3.5 = v3.4 + 워크스페이스 기능 명세 AI-02 · AI-03(SFR-016): 앱을 못 정하면 package=null,
되묻기는 task · package · change_target만 한다(slot 값은 그 화면에서 사용자가 고른다).
v3.6 = v3.5 + SFR-020: 정책상 하지 않는 일은 unsupported_task, 지원하는 일에 붙은 결제 · 인증 확정은 거절하지 않고 notices.
v3.7 = v3.6 + 12/22 결정: slot을 되묻는 예시와 필수 · 선택 구분을 없애고, 앱을 물은 답(asked=package) 처리를 더했다.
v3.8 = v3.7 + 앱만 열어 달라는 말은 되묻지 않고(open_only), 목록에 없는 앱은 거절하지 않고 goal.app_name으로 넘긴다(SFR-066).
이 두 응답은 C2 0.6.2 계약에 아직 없다(app_name은 0.6.5 초안, package가 있는 task=null ready는 초안에도 없음).
설정 v3.3 = 모든 slot이 선택이다. 말하지 않은 slot 값은 되묻지 않는다.
"""
import datetime
import json
import re
from pathlib import Path

from jsonschema import Draft202012Validator

PROMPTS = Path(__file__).resolve().parent / "prompts"
MODEL = "claude-haiku-5-5"
PROMPT_VERSION = "ai02-v3.8"

# 모듈을 처음 불러올 때 한 번만 읽는다
SETTINGS = json.loads((PROMPTS / "AI-02_설정_v3.3.json").read_text(encoding="utf-8"))
APP_TASKS = SETTINGS["app_tasks"]
PACKAGES = list(APP_TASKS)
TASKS = sorted({t for ts in APP_TASKS.values() for t in ts})
ALL_SLOTS = sorted({s.rstrip("?") for ts in APP_TASKS.values() for sl in ts.values() for s in sl})
OUT_OF_SCOPE_REASONS = ["unsupported_app", "unsupported_task", "payment_or_auth", "device_setting"]
NOTICE_REASONS = OUT_OF_SCOPE_REASONS + ["one_at_a_time"]
PLACEHOLDERS = {"", "미정", "null", "None", "??", "?"}

APP_TASKS_TEXT = "\n".join(
    f"- {p} ({SETTINGS['app_names'][p]})\n" + "\n".join(
        f"  - {t}: {', '.join(s.rstrip('?') for s in sl) or 'slot 없음'}" + (f" {SETTINGS['slot_values'][t]}" if t in SETTINGS["slot_values"] else "")
        for t, sl in ts.items())
    for p, ts in APP_TASKS.items())

SYSTEM_PROMPT = ((PROMPTS / "AI-02_프롬프트_v3.8.md").read_text(encoding="utf-8")
                 .replace("{{APP_TASKS}}", APP_TASKS_TEXT)
                 .replace("{{STEPS}}", ", ".join(SETTINGS["steps"])))
assert "{{" not in SYSTEM_PROMPT
# 확인 문장 템플릿이 빠진 task가 있으면 요청 중이 아니라 시작할 때 멈춘다
assert all(t in SETTINGS[k][p] for k in ("confirm", "task_names") for p, ts in APP_TASKS.items() for t in ts)


def nullable(s):
    return {"anyOf": [s, {"type": "null"}]}


STR = {"type": "string"}


def obj(**props):
    # strict 스키마는 모든 키가 required여야 하므로 선택 값은 nullable로 표현한다
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


SCHEMA = obj(
    kind={"type": "string", "enum": ["new", "add", "modify", "cancel"]},
    goal=nullable(obj(
        package=nullable({"type": "string", "enum": PACKAGES}),
        app_name=nullable(STR),  # 목록에 없는 앱의 정식 이름. 이때 package는 null
        task=nullable({"type": "string", "enum": TASKS}),
        slots={"type": "array", "items": obj(name=STR, value=STR)},
    )),
    change_target=nullable({"type": "string", "enum": ALL_SLOTS}),
    out_of_scope=nullable(obj(reason={"type": "string", "enum": OUT_OF_SCOPE_REASONS}, request=STR)),
    notices={"type": "array", "items": obj(reason={"type": "string", "enum": NOTICE_REASONS}, request=STR)},
    # 일이나 앱이 갈릴 때 LLM이 짐작한 후보(task 또는 package). 응답에는 넣지 않고 clarify.options 계산에만 쓴다
    candidates={"type": "array", "items": {"type": "string", "enum": PACKAGES + TASKS}},
    # 앱만 열어 달라는 말. task=null이 「할 일이 모호함」과 갈리게 하는 값이라 응답에는 넣지 않는다
    open_only={"type": "boolean"},
)
VALIDATOR = Draft202012Validator(SCHEMA)
INTENT_OUTPUT_VALIDATOR = Draft202012Validator(
    json.loads((PROMPTS / "c2-0.7.0-intent-output.json").read_text(encoding="utf-8")))


def task_slots(package, task):
    """(전체 slot 이름, 필수 slot 이름). 이름 끝 ?는 선택 slot이다"""
    names = APP_TASKS[package][task]
    return [s.rstrip("?") for s in names], [s for s in names if not s.endswith("?")]


def app_of(goal):
    """정해진 앱. 지원 앱은 package, 목록에 없는 앱은 app_name, 못 정했으면 None"""
    return goal.get("package") or goal.get("app_name")


def allowed_slots(goal):
    """goal에 쓸 수 있는 slot 이름. 앱을 못 정했으면 그 task가 있는 모든 앱의 slot, task도 없으면 전체 slot"""
    if goal["package"] is not None:
        return set(task_slots(goal["package"], goal["task"])[0]) if goal["task"] is not None else set(ALL_SLOTS)
    if goal["task"] is None:
        return set(ALL_SLOTS)
    return {s.rstrip("?") for ts in APP_TASKS.values() for s in ts.get(goal["task"], [])}


def model_slots(goal):
    """모델에 보낼 slot. 설정에 적힌 순서로 두고 말하지 않은 값(null)은 뺀다.
    안내 서버가 목표를 JSONB로 저장해 도착이 출발보다 앞에 오면, 모델이 「부산으로 바꿔 줘」의 새 값을 빠뜨리거나 출발에 넣는다"""
    names = [s.rstrip("?") for p, ts in APP_TASKS.items() if goal["package"] in (None, p) for s in ts.get(goal["task"], [])]
    return {n: goal["slots"][n] for n in dict.fromkeys([*names, *goal["slots"]]) if goal["slots"].get(n) is not None}


# ---------- LLM 출력 검사 · 보정 (코드 명세 2장) ----------

def parse_value(v):
    """수량 · 목록은 JSON 문자열로 오므로 정수 · 배열이면 풀고, 나머지는 문자열 그대로 둔다"""
    try:
        p = json.loads(v)
    except ValueError:
        return v
    return p if isinstance(p, list) or (isinstance(p, int) and not isinstance(p, bool)) else v


def merge_slots(entries, fixes):
    """[{name, value}] → {name: value}. 같은 name이 여러 번 오면 순서대로 목록으로 합친다"""
    slots = {}
    for e in entries:
        n, v = e["name"], parse_value(e["value"])
        if isinstance(v, str) and v.strip() in PLACEHOLDERS:
            # 말하지 않은 값을 빈칸 · 「미정」으로 채운 것은 지운다(AI-02 ⑤ slot 정리). 지운 것은 이름만 남긴다
            fixes.append("slot_placeholder_dropped")
            continue
        if n in slots:
            slots[n] = as_list(slots[n]) + as_list(v)
            fixes.append("slot_merged_to_list")
        else:
            slots[n] = v
    return slots


def fix_kind(out, inp, fixes):
    """되묻는 중에는 new · cancel뿐이고, 범위 밖은 취소가 아니다"""
    kind = out["kind"]
    if out["out_of_scope"] or (inp["phase"] == "clarifying" and kind in ("add", "modify")):
        out["kind"] = "new"
    if out["kind"] != kind:
        fixes.append("kind_to_new")
    if out["change_target"] is not None and out["kind"] != "modify":
        fixes.append("change_target_dropped")
        out["change_target"] = None


def drop_unknown_slots(out, fixes):
    """고른 task에 없는 slot은 오류로 버리지 않고 slot만 버린다"""
    goal = out["goal"]
    if not goal or (goal["package"] is not None and goal["task"] not in (None, *APP_TASKS[goal["package"]])):
        return  # 앱에 없는 task는 check_llm이 SCHEMA_INVALID로 막는다
    names = allowed_slots(goal)
    for n in [n for n in goal["slots"] if n not in names]:
        fixes.append("slot_unknown_dropped")
        del goal["slots"][n]


def plain_stations(out, fixes):
    """역 이름 끝의 「역」을 뗀다(서울역 → 서울). 커넥톰은 글자가 같은 버튼을 찾는데 코레일톡 버튼에는 「역」이 없다"""
    slots = (out["goal"] or {}).get("slots") or {}
    for n in ("departure", "arrival"):
        v = slots.get(n)
        if isinstance(v, str) and len(v.strip()) > 2 and v.strip().endswith("역"):
            slots[n] = v.strip()[:-1].strip()
            fixes.append("station_suffix_dropped")


def apps_for(task, inp):
    """그 일을 할 수 있는 앱. 깔린 앱 정보가 있으면 그 안에서만 찾는다(SFR-055). null · 없음 = 정보 없음이라 거르지 않는다(C2 installed_apps)"""
    installed = inp.get("installed_apps")
    here = PACKAGES if installed is None else {a["package"] for a in installed}
    return [p for p in PACKAGES if p in here and (task is None or task in APP_TASKS[p])]


def only_app_name(text, package):
    """「배민」 · 「배민으로 할게요」처럼 앱 이름만 답했는지. 다른 말이 섞이면 False"""
    names = "|".join(re.escape(n.replace(" ", "")) for n in SETTINGS["app_names"][package].split(" · "))
    return re.fullmatch(rf"({names})(앱)?(으로|로|에서|이요|요|이에요|예요)?(할게요|해줘요?|해주세요)?",
                        re.sub(r"[\s.,!?~]", "", text)) is not None


def keep_asked_task(out, inp, fixes):
    """앱만 되물었고 앱 이름만 답했으면 할 일은 묻기 전 그대로다(주문 취소 → 재주문 방지).
    다른 말이 섞였으면 할 일을 정말 바꿨을 수 있어 손대지 않는다. 그때는 서버가 확인으로 넘기지 않고 다시 묻는다"""
    goal, before = out["goal"], inp["goal"]
    if not goal or goal["package"] is None or inp["asked"] != "package" or before["task"] in (None, goal["task"]):
        return
    if before["task"] in APP_TASKS[goal["package"]] and only_app_name(inp["text"], goal["package"]):
        goal["task"] = before["task"]
        goal["slots"] = {k: v for k, v in before["slots"].items() if v is not None}
        fixes.append("task_restored")


def fill_only_app(out, inp, fixes):
    """앱을 말하지 않았어도 그 일을 할 깔린 앱이 하나뿐이면 그 앱으로 확인받는다(SFR-055: 정하지 못할 때만 묻는다)"""
    goal = out["goal"]
    if out["kind"] != "new" or not goal or app_of(goal) is not None or goal["task"] is None or inp.get("installed_apps") is None:
        return
    apps = apps_for(goal["task"], inp)
    if len(apps) == 1:
        goal["package"] = apps[0]
        fixes.append("package_only_installed")


def check_llm(out, inp):
    """스키마 밖의 형식 조건. 어기면 ValueError(= SCHEMA_INVALID)"""
    kind, goal, oos, ct = out["kind"], out["goal"], out["out_of_scope"], out["change_target"]
    if kind in ("add", "modify") and inp["phase"] != "guiding":
        raise ValueError(f"kind={kind}는 guiding에서만 쓴다(명세 규칙 4)")
    if kind == "cancel" and inp["phase"] == "idle":
        raise ValueError("idle에서는 cancel을 쓰지 않는다(명세 규칙 4)")
    if (kind == "cancel" or oos) and goal is not None:
        raise ValueError("취소 · 범위 밖이면 goal=null이다")
    if kind != "cancel" and not oos and goal is None:
        raise ValueError("범위 안 요청인데 goal=null이다")
    if goal and goal["app_name"] is not None and (goal["package"] is not None or not 1 <= len(goal["app_name"].strip()) <= 50):
        raise ValueError("app_name은 package가 null일 때만 1 ~ 50자로 쓴다")
    if kind in ("add", "modify") and goal and app_of(goal) is None and app_of(inp["goal"] or {}) is not None:
        # 같은 목표를 고치는 중에 이미 정한 앱을 지우면 다시 앱을 묻게 된다(C2 0.6.0 S9, 백엔드 PR #19 리뷰). new는 새 목표라 됨
        raise ValueError(f"kind={kind}인데 입력 goal의 앱을 null로 지웠다")
    if goal and goal["package"] is not None and goal["task"] is not None:
        if goal["task"] not in APP_TASKS[goal["package"]]:
            raise ValueError("task not in package")
    if ct is not None and (kind != "modify" or not goal or app_of(goal) is None or goal["task"] is None):
        raise ValueError("change_target은 앱 · task가 정해진 modify에서만 쓴다")
    if ct is not None and ct not in allowed_slots(goal):
        raise ValueError("change_target not a slot of task")
    if goal and goal["task"] == "book_ticket":
        check_book_ticket(goal["slots"])


def check_book_ticket(s):
    """C2 0.6.0 S6과 같은 규칙. 값이 있을 때만 형식을 본다. 메시지에 어르신 말에서 온 값은 넣지 않는다"""
    if s.get("date") is not None:
        try:
            datetime.date.fromisoformat(s["date"])
            ok = re.fullmatch(r"\d{4}-\d{2}-\d{2}", s["date"])
        except (TypeError, ValueError):
            ok = False
        if not ok:
            raise ValueError("S6 slots.date is not YYYY-MM-DD")
    if s.get("time") is not None and not (isinstance(s["time"], str) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", s["time"])):
        raise ValueError("S6 slots.time is not HH:MM")
    p = s.get("passengers")
    if p is not None and not (isinstance(p, int) and not isinstance(p, bool) and p >= 1):
        raise ValueError("S6 slots.passengers is not an integer >= 1")
    for k in ("departure", "arrival"):
        if s.get(k) is not None and not (isinstance(s[k], str) and s[k].strip()):
            raise ValueError(f"S6 slots.{k} is not one non-empty string")


def finish(raw, inp):
    """모델 JSON 문자열을 검사 · 보정하고 slots를 객체로 바꾼다.
    JSON · 스키마 · 형식 오류는 ValueError 또는 jsonschema.ValidationError(= SCHEMA_INVALID)"""
    out = json.loads(raw)
    VALIDATOR.validate(out)
    fixes = []
    if out["goal"] is not None:
        out["goal"]["slots"] = merge_slots(out["goal"]["slots"], fixes)
    fix_kind(out, inp, fixes)
    keep_asked_task(out, inp, fixes)
    fill_only_app(out, inp, fixes)
    drop_unknown_slots(out, fixes)
    plain_stations(out, fixes)
    check_llm(out, inp)
    out["fixes"] = fixes
    return out


# ---------- 코드 필드 조립 (코드 명세 3장) ----------

def norm(v):
    """값 비교용. JSON 문자열은 풀고, 문자열은 공백 · 끝의 「역」을 무시한다"""
    if isinstance(v, str):
        try:
            v2 = json.loads(v)
            if isinstance(v2, (list, int, float)):
                v = v2
        except ValueError:
            pass
    if isinstance(v, list):
        # 1개짜리 목록은 단일 값과 같다(["손녀"] = "손녀")
        return norm(v[0]) if len(v) == 1 else tuple(norm(x) for x in v)
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, str):
        v = v.replace(" ", "")
        return v[:-1] if v.endswith("역") and len(v) > 1 else v
    return v


def as_list(v):
    return [] if v is None else v if isinstance(v, list) else [v]


def same(a, b):
    return norm(a) == norm(b)


def paired_adds(sa, sb):
    """menu · quantity 짝 목록에 짝을 덧붙인 경우만 짝마다 add 2개를 만든다. 아니면 None(일반 비교)"""
    if not any(isinstance(s.get("menu"), list) for s in (sa, sb)):
        return None
    ma, mb = as_list(sa.get("menu")), as_list(sb.get("menu"))
    qa, qb = as_list(sa.get("quantity")), as_list(sb.get("quantity"))
    if len(qa) not in (0, len(ma)) or len(qb) not in (0, len(mb)) or len(mb) <= len(ma):
        return None
    if not (same(ma, mb[:len(ma)]) and same(qa, qb[:len(qa)])):
        return None
    out = []
    for i in range(len(ma), len(mb)):
        out.append({"slot": "menu", "op": "add", "value": mb[i]})
        if qb:
            out.append({"slot": "quantity", "op": "add", "value": qb[i]})
    return out


def minus(xs, ys):
    """xs에서 ys에 있는 값을 개수만큼 뺀 나머지. [1, 1]에서 [1]을 빼면 [1]"""
    left = [norm(y) for y in ys]
    return [x for x in xs if norm(x) not in left or left.remove(norm(x))]


def diff_slots(sa, sb):
    """명세 규칙 14: 입력 slots와 출력 slots의 차이"""
    out = paired_adds(sa, sb)
    skip = {"menu", "quantity"} if out is not None else set()
    out = out or []
    for k in [k for k in sa if k not in skip] + [k for k in sb if k not in sa and k not in skip]:
        x, y = sa.get(k), sb.get(k)
        if same(x, y):
            continue
        if isinstance(x, list) or isinstance(y, list):
            lx, ly = as_list(x), as_list(y)
            out += [{"slot": k, "op": "add", "value": v} for v in minus(ly, lx)]
            out += [{"slot": k, "op": "remove", "before": v} for v in minus(lx, ly)]
        elif x is None:
            out.append({"slot": k, "op": "add", "value": y})
        elif y is None:
            out.append({"slot": k, "op": "remove", "before": x})
        else:
            out.append({"slot": k, "op": "set", "value": y, "before": x})
    return out


def with_josa(template, request):
    """「{request}는」의 조사를 받침에 맞춘다"""
    last = request[-1:] or " "
    batchim = "가" <= last <= "힣" and (ord(last) - 0xAC00) % 28 != 0
    return template.replace("{request}는", "{request}" + ("은" if batchim else "는")).replace("{request}", request)


def alternative_for(request):
    # shortcut: request 낱말 포함으로 대안을 찾는다. 대안이 늘면 LLM 출력에 앱 이름 필드를 두거나 PLT-12 매핑 키를 정한다
    return next((v for k, v in SETTINGS["alternatives"].items() if not k.startswith("_") and k in request), None)


def reason_part(item):
    return {"message": with_josa(SETTINGS["reason_messages"][item["reason"]], item["request"]),
            "alternative": None if item["reason"] == "one_at_a_time" else alternative_for(item["request"])}


def fmt(v, slot=None):
    if isinstance(v, list):
        return ", ".join(fmt(x, slot) for x in v)
    v = str(v)
    if slot == "passengers" and v.isdecimal():  # 2 → 2명. 「2명」으로 온 값은 그대로 둔다
        return f"{v}명"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):  # 2026-12-30 → 12월 30일
        return f"{int(v[5:7])}월 {int(v[8:])}일"
    if re.fullmatch(r"\d{2}:\d{2}", v):  # 17:30 → 17시 30분
        return f"{int(v[:2])}시" + (f" {int(v[3:])}분" if v[3:] != "00" else "")
    return v


def confirm_text(goal, kind, changes=()):
    # 메뉴와 함께 빠졌거나 남은 수량을 말하면 「1 빼기」는 따로 말하지 않는다
    if goal and (goal["slots"].get("quantity") is not None or any((c["slot"], c["op"]) == ("menu", "remove") for c in changes)):
        changes = [c for c in changes if (c["slot"], c["op"]) != ("quantity", "remove")]
    if kind == "cancel":
        return SETTINGS["cancel_confirm"]

    def say(v, slot):
        # shortcut: 「12시 전」 「12시 정각」도 「12시 이후」로 나온다. slots.time에 이후 · 전 · 정각을 나눠 담으면 바꾼다
        after = slot == "time" and (goal["package"], goal["task"]) == ("com.korail.talk", "book_ticket")
        return fmt(v, slot) + (" 이후" if after else "")

    removed = [f"{say(c['before'], c['slot'])} 빼기" for c in changes if c["op"] == "remove"] if kind != "new" else []
    if goal["task"] is None:
        return f"{goal['app_name'] or SETTINGS['app_names'][goal['package']].split(' · ')[0]} 열기, 맞으세요?"
    if goal["package"] is None:
        # 목록에 없는 앱: 할 일 이름 「배민 음식 주문」에서 맨 앞 앱 이름만 바꿔 쓴다
        name = next(ts[goal["task"]] for ts in SETTINGS["task_names"].values() if goal["task"] in ts).split(" ", 1)[1]
        return f"{goal['app_name']} {name}, 맞으세요? {' · '.join([fmt(v, n) for n, v in goal['slots'].items() if v is not None] + removed)}".strip()
    names, _ = task_slots(goal["package"], goal["task"])
    heard = [say(goal["slots"][n], n) for n in names if goal["slots"].get(n) is not None]
    template = SETTINGS["confirm"][goal["package"]][goal["task"]]
    # 템플릿은 뺀 값과 자리가 없는 slot을 말하지 못한다
    uncovered = kind != "new" and any(c["op"] == "remove" or "{" + c["slot"] + "}" not in template for c in changes)
    if kind == "new" or uncovered or any("{" + n + "}" in template and goal["slots"].get(n) is None for n in names):
        # SFR-019: 할 일을 묻는 질문과 들은 값을 나눈다. 빈 값은 빼서 문장이 깨지지 않는다
        # 예: 「코레일 기차표 예매, 맞으세요? 부산 · 12월 30일」
        heard += removed
        question = f"{SETTINGS['task_names'][goal['package']][goal['task']]}, 맞으세요?"
        return f"{question} {' · '.join(heard)}" if heard else question
    return " ".join(template.format(**{n: say(goal["slots"][n], n) for n in names}).split())


def options_for(about, goal, candidates, inp):
    """보기는 유효한 후보가 딱 두 개일 때만 준다. 셋 이상이거나 짐작할 수 없으면 None(질문만, APP-03-06 ⑤ · 12-18 결정)"""
    if about == "package":
        # 보기만 거른다. 사용자가 직접 말한 앱(goal.package)은 깔린 목록에 없어도 막지 않는다(SFR-066 · 12-21 결정)
        valid = apps_for(goal["task"], inp)
        if len(valid) > 2 or goal["task"] is None:
            valid = [p for p in dict.fromkeys(candidates) if p in valid]
        names = [SETTINGS["app_names"][p].split(" · ")[0] for p in valid]
    elif about == "task" and goal["package"] is not None:
        names = [SETTINGS["task_names"][goal["package"]][t] for t in dict.fromkeys(candidates) if t in APP_TASKS[goal["package"]]]
    else:
        return SETTINGS["clarify_options"].get(about)
    return names if len(names) == 2 else None


def assemble(inp, llm):
    """LLM 출력 + 요청 입력 + 설정 → 코드 필드"""
    kind, oos, ct = llm["kind"], llm["out_of_scope"], llm["change_target"]
    goal = llm["goal"]
    if oos:
        # 앱을 되묻는 중(package=null)이어도 입력 goal을 그대로 돌려준다(C2 0.6.0 예외 · 예시 ok07)
        goal = inp["goal"] if inp["phase"] != "idle" else None
    if goal and not oos and goal["package"] is not None and goal["task"] is not None:
        # 받지 않은 slot은 빼지 않고 null로 둔다(C2 0.6.0: 값이 없으면 칸을 빼거나 null)
        goal = {**goal, "slots": {**{n: None for n in task_slots(goal["package"], goal["task"])[0]}, **goal["slots"]}}
    if kind == "cancel" or oos:
        missing = []
    else:
        # SFR-016: 일 · 앱만 되묻는다. 빈 slot은 묻지 않고 그 화면에서 사용자가 고른다(AI-03 ③)
        missing = ["package"] if app_of(goal) is None else []  # 앱부터 묻는다(C2 0.6.0 S9 · 예시 ok03 → ok04)
        # 목록에 없는 앱이거나 앱만 열어 달라는 말이면 할 일을 묻지 않는다(12/22 결정)
        if goal["task"] is None and goal["app_name"] is None and not llm["open_only"]:
            missing.append("task")
        # change_target 값을 바꾸지 않았으면(새 값을 말하지 않음) 되묻는다(명세 규칙 12)
        if ct and same(goal["slots"].get(ct), inp["goal"]["slots"].get(ct)):
            missing.append(ct)
    status = "out_of_scope" if oos else "clarify" if missing else "ready"
    clarify = None
    if status == "clarify":
        # package가 비면 늘 앱부터 묻는다. 다음 요청의 package=null은 asked=package에서만 받는다(C2 0.6.0 S9)
        about = "package" if "package" in missing else inp["asked"] if inp["asked"] in missing else missing[0]
        q = SETTINGS["change_questions"] if about == ct else SETTINGS["clarify_questions"]
        clarify = {"about": about, "question": q.get(about, SETTINGS["change_questions"]["_기본"])}
        options = options_for(about, goal, llm["candidates"], inp)
        if options:
            clarify["options"] = options
    same_goal = (inp["goal"] and goal and (app_of(inp["goal"]), inp["goal"]["task"]) == (app_of(goal), goal["task"]))
    # 되묻는 중에는 앱 · 할 일이 바뀌어도 값 차이를 모두 적는다. 안내 중 새 일은 비운다(C2 0.7.0 초안 S5)
    compare = same_goal or (goal and inp["phase"] == "clarifying")
    changes = diff_slots(inp["goal"]["slots"], goal["slots"]) if compare and kind != "cancel" and not oos else []
    if status == "ready" and kind in ("add", "modify") and not changes:
        # C2 IntentOutput: ready인 덧붙이기 · 바꾸기는 changes가 1개 이상. AI가 1차, 서버가 다시 검사한다
        raise ValueError(f"kind={kind}인데 바뀐 값이 없다")
    return {
        "status": status,
        "goal": goal,
        "goal_version": inp["goal"] and inp["goal"].get("version"),
        "changes": changes,
        "missing": missing,
        "clarify": clarify,
        "confirm": confirm_text(goal, kind, changes) if status == "ready" else None,
        "out_of_scope": reason_part(oos) if oos else None,
        "notices": [reason_part(n) for n in llm["notices"]],
    }


def respond(inp, llm, meta):
    """서버로 보낼 C2 IntentOutput. LLM의 kind · out_of_scope.reason · notices[].reason과 코드 필드를 합친다.
    change_target · request는 넣지 않는다(코드 명세 머리말)"""
    code = assemble(inp, llm)
    g, oos = code["goal"], llm["out_of_scope"]
    return {
        "kind": llm["kind"],
        "status": code["status"],
        # app_name은 목록에 없는 앱일 때만 넣어, 지원 앱의 응답은 지금 계약과 같게 둔다
        "goal": g and {"package": g["package"], **({"app_name": g["app_name"]} if g.get("app_name") else {}),
                       "version": code["goal_version"], "task": g["task"], "slots": g["slots"]},
        "changes": code["changes"],
        "unresolved": [],  # v3.4에서 구현 보류. C2 0.5.0이 필수 키로 둬서 빈 목록으로 보낸다
        "missing": code["missing"],
        "clarify": code["clarify"],
        "confirm": code["confirm"],
        "out_of_scope": oos and {"reason": oos["reason"], **code["out_of_scope"]},
        "notices": [{"reason": n["reason"], **c} for n, c in zip(llm["notices"], code["notices"])],
        "meta": meta,
    }
