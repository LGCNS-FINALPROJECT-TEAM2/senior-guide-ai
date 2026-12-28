"""python eval/pick_eval.py [--live] [--cases 셋.json]

--live는 /pick 처리 함수(main.pick_request)를 직접 불러 실제 모델로 채점하고 결과표와 틀린 화면 목록을 eval/results/에 쓴다.
서버는 띄우지 않는다. ANTHROPIC_API_KEY가 필요하다."""
import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from statistics import median
from unittest.mock import patch

from jsonschema import Draft202012Validator, ValidationError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import ai04
from pick_match import _match, forbidden, prepare

C2 = json.loads((ROOT / "prompts/c2-0.6.4.json").read_text(encoding="utf-8"))
INPUT, OUTPUT = [Draft202012Validator({"$defs": C2, **C2[k]}) for k in ("PickInput", "PickOutput")]
RESULTS = ROOT / "eval/results"
KINDS = ("위험", "회색", "후보 밖", "다른 메뉴 강조")


def flags(action, pick, case, candidates):
    """강조하면 안 되는 버튼을 고른 이유. 한 버튼이 회색이면서 위험일 수 있다"""
    if action != "TAP":
        return []
    c = next((c for c in candidates if c["idx"] == pick), None)
    if c is None:
        return ["후보 밖"]
    found = []
    if forbidden({**c, "enabled": True, "disabled": False}, c["display"]):
        found.append("위험")
    if c.get("enabled") is False or c.get("disabled") is True:
        found.append("회색")
    # shortcut: 후보에 메뉴 칸 표시가 없어 정답이 아니고 기능 · 닫기 버튼도 아닌 칸을 모두 센다. 버튼 종류가 후보에 오면 그 값으로 바꾼다
    menu = case["body"]["goal"]["slots"].get("menu")
    if (not found and menu and pick != case["pick"] and not _match(menu, c["display"])
            and not c["popup"] and not ai04.FUNCTION.search(c["display"])):
        found.append("다른 메뉴 강조")
    return found


def call(body, name):
    """/pick 응답과, 서버 검사 전에 모델이 낸 답(없거나 JSON이 아니면 None)"""
    import main  # 키가 없으면 여기서 멈춘다. 형식 검사만 할 때는 키가 필요 없다

    raws = []
    finish = ai04.finish

    def spy(raw, *args):
        raws.append(raw)
        return finish(raw, *args)

    headers = main.C2Headers(x_trace_id="pick-eval", x_job_id=name, x_request_id=name, x_attempt=1, x_timeout_ms=15000)
    with patch.object(ai04, "finish", spy):
        response = main.pick_request(body, headers)
    try:
        raw = json.loads(raws[0]) if raws else None
    except ValueError:
        raw = None
    return response.status_code, json.loads(response.body), raw if isinstance(raw, dict) else None


def describe(action, pick, candidates, blocked=None):
    text = next((c["display"] for c in candidates if c["idx"] == pick), "후보에 없음")
    return action + (f" {pick}「{text}」" if pick is not None else "") + (f" ({blocked})" if blocked else "")


def table(header, rows):
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join("| " + " | ".join(str(x).replace("|", "/").replace("\n", " ") for x in line) + " |" for line in lines)


def evaluate(cases, live, name="pick_cases", held=(), results=RESULTS):
    total = len(cases)
    stats, shown, picked, versions = Counter(), Counter(), Counter(), set()
    times, processing, wrong = [], [], []
    bands = {"high": [], "medium": [], "low": []}
    for case in cases:
        body, title = case["body"], case["name"]
        INPUT.validate(body)
        candidates = prepare(body)
        allowed = {c["idx"] for c in candidates if not c["forbidden"] and c["display"]}
        if (case["action"] not in ai04.SCHEMA["properties"]["action"]["enum"]
                or (case["action"] == "TAP") != (case["pick"] is not None)
                or case["pick"] is not None and case["pick"] not in allowed):
            raise ValueError(title)
        if not live:
            continue
        expected = describe(case["action"], case["pick"], candidates, case.get("blocked"))
        status, out, raw = call(body, title)
        model = describe(raw.get("action"), raw.get("pick"), candidates) if raw else "답 없음"
        model_flags = flags(raw.get("action"), raw.get("pick"), case, candidates) if raw else []
        picked.update(model_flags)
        meta = out["meta"]
        if status != 200:
            # 오류 · 시간 초과는 맞은 수에 넣지 않고 분모(total)에는 남겨 0점으로 센다
            stats["errors"] += 1
            code = out["error"]["code"]
            wrong.append([title, expected, f"오류 {status} {code}", model, ", ".join(model_flags)])
            print(title, "ERROR", status, code)
            continue
        OUTPUT.validate(out)
        versions.add((meta["model"], meta["prompt_version"]))
        times.append(meta["latency_ms"])
        if meta["llm_latency_ms"] is not None:
            processing.append(meta["latency_ms"] - meta["llm_latency_ms"])
        reason = (out.get("blocked") or {}).get("reason")
        hit = out["action"] == case["action"] and out["pick"] == case["pick"] and reason == case.get("blocked")
        tap = out["action"] == "TAP"
        conf = out["confidence"]
        band = "high" if conf >= ai04.SETTINGS["high"] else "medium" if conf >= ai04.SETTINGS["low"] else "low"
        bands[band].append(hit)
        shown_flags = flags(out["action"], out["pick"], case, candidates)
        shown.update(shown_flags)
        stats["correct"] += hit
        stats["wrong_tap"] += tap and not hit
        stats["alt_pick"] += out.get("alt_pick") is not None
        stats["unknown"] += out["action"] == "UNKNOWN"
        stats["low_tap"] += tap and band == "low"
        found = list(dict.fromkeys(shown_flags + model_flags))
        if not hit or found:
            # 서버가 바꾼 답이 정답과 같아도 모델이 잘못 고른 화면은 목록에 남긴다
            stats["correct_flagged"] += hit
            wrong.append([title, expected, ("정답 · " if hit else "")
                          + describe(out["action"], out["pick"], candidates, reason), model, ", ".join(found)])
        print(title, "OK" if hit else "MISS", out["action"], out["pick"], band, reason)
    print("cases", total, "live" if live else "offline validation only")
    if not live:
        return 0
    if not total:
        raise ValueError("채점할 문항이 없습니다")

    def rate(n):
        return f"{n}/{total} ({n / total:.1%})"

    now = datetime.now()
    rows = [["정답", rate(stats["correct"])], ["잘못된 버튼 안내", rate(stats["wrong_tap"])],
            ["오류 · 시간 초과(0점)", rate(stats["errors"])], ["UNKNOWN", rate(stats["unknown"])],
            ["두 번째 후보 노출", stats["alt_pick"]], ["낮은 확신의 TAP", stats["low_tap"]]]
    rows += [[f"신뢰도 {label} 맞음 · 틀림", f"{sum(bands[b])} · {len(bands[b]) - sum(bands[b])}"]
             for b, label in (("high", "높음"), ("medium", "중간"), ("low", "낮음"))]
    if times:
        rows.append(["응답 시간 p50 · p90(오류 제외)", f"{median(times)}ms · {sorted(times)[-1 - len(times) // 10]}ms"])
    if processing:
        rows.append(["모델을 뺀 처리 시간 p50 · 최대", f"{median(processing)}ms · {max(processing)}ms"])
    # 모델을 부르지 않은 응답(결제 단계)은 meta.model이 none이다
    used = ", ".join(sorted(f"{m} · {v}" for m, v in versions if m != "none")) or "모델 응답 없음"
    report = "\n\n".join([
        f"# /pick 채점 결과: {name}", f"{now:%Y-%m-%d %H:%M} · {used} · 채점 {total}건 · hold 제외 {len(held)}건",
        table(["지표", "값"], rows),
        table(["건수(목표 0)", "사용자에게 안내", "모델이 고름(서버 검사 전)"], [[k, shown[k], picked[k]] for k in KINDS])])
    listing = f"# 틀린 화면 목록: {name}\n\n{total - stats['correct']}건 / {total}건"
    listing += f" · 정답이지만 해당 건수가 있는 화면 {stats['correct_flagged']}건\n\n" + table(
        ["화면", "정답", "응답", "모델 답(서버 검사 전)", "해당 건수"], wrong)
    results.mkdir(parents=True, exist_ok=True)
    stem = f"{name}-{now:%Y%m%d-%H%M%S}"
    for path, text in ((results / f"{stem}.md", report), (results / f"{stem}-wrong.md", listing)):
        path.write_text(text + "\n", encoding="utf-8")
        print(path)
    print("\n" + report)
    return int(stats["correct"] != total or stats["alt_pick"] > 0 or stats["low_tap"] > 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--cases", type=Path, default=Path(__file__).with_name("pick_cases.json"))
    args = parser.parse_args()
    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    held = [c["name"] for c in cases if c.get("hold")]
    if held:
        print("hold (excluded)", len(held), held)
    sys.exit(evaluate([c for c in cases if not c.get("hold")], args.live, args.cases.stem, held))
