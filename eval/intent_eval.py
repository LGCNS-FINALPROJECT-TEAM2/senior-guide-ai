"""python eval/intent_eval.py [--live]

배민 시나리오(tests/AI-02_시나리오_v0.6.json)를 /intent 처리 함수(main.intent)로 문장마다 3회 채점하고 결과표를 eval/results/에 쓴다.
서버는 띄우지 않는다. --live는 실제 모델을 부르고 ANTHROPIC_API_KEY가 필요하다. 없으면 문항 번호만 보여 준다."""
import json
import sys
from datetime import datetime
from pathlib import Path
from statistics import median
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import ai02
from eval.pick_eval import RESULTS, table

SCENARIOS = json.loads((ROOT / "tests/AI-02_시나리오_v0.6.json").read_text(encoding="utf-8"))
BAEMIN = "com.sampleapp"
REPEAT = 3
RAW_SLOTS = {"message", "review"}  # 사용자 말을 옮긴 값은 v3.6 모델 비교 때처럼 있는지만 보고 표현은 사람이 본다


def is_baemin(sc):
    """정답이 있고, 입력이나 정답의 목표가 배민이거나 음식 주문인 문항"""
    goals = [sc["input"]["goal"], sc["expected"]["llm"]["goal"]] if sc["scored"] else []
    return any(g and (g["package"] == BAEMIN or g["task"] == "order_food") for g in goals)


def goal_key(goal):
    return goal and (goal["package"], goal.get("app_name"), goal["task"],
                     {k: k in RAW_SLOTS or ai02.norm(v) for k, v in goal["slots"].items() if v is not None})


def canon_changes(changes):
    return sorted(json.dumps([c["slot"], c["op"], ai02.norm(c.get("value")), ai02.norm(c.get("before"))],
                             ensure_ascii=False) for c in changes)


def mismatches(sc, out):
    """정답과 다른 칸 이름. 비교하는 칸은 tests/test_ai02.py와 같고, 모델이 정하는 kind · goal · 사유를 더 본다"""
    llm, code = sc["expected"]["llm"], sc["expected"]["code"]
    want_goal = sc["input"]["goal"] if llm["out_of_scope"] else llm["goal"]
    pairs = {
        "kind": (llm["kind"], out["kind"]),
        "goal": (goal_key(want_goal), goal_key(out["goal"])),
        "status": (code["status"], out["status"]),
        "missing": (sorted(code["missing"]), sorted(out["missing"])),
        "clarify": (code["clarify"] and code["clarify"]["about"], out["clarify"] and out["clarify"]["about"]),
        "changes": (canon_changes(code["changes"]), canon_changes(out["changes"])),
        "out_of_scope": (llm["out_of_scope"] and llm["out_of_scope"]["reason"],
                         out["out_of_scope"] and out["out_of_scope"]["reason"]),
        "notices": ([n["reason"] for n in llm["notices"]], [n["reason"] for n in out["notices"]]),
    }
    return [k for k, (want, got) in pairs.items() if want != got]


def evaluate(cases):
    import main  # 키가 없으면 여기서 멈춘다

    rows, times, passed = [], [], {sc["id"]: 0 for sc in cases}
    errors = 0
    raws = []  # 서버 검사 전에 모델이 낸 답
    finish = ai02.finish

    def spy(raw, inp):
        raws.append(raw)
        return finish(raw, inp)

    for n in range(1, REPEAT + 1):
        for sc in cases:
            headers = main.C2Headers(x_trace_id="intent-eval", x_job_id=sc["id"], x_request_id=f"{sc['id']}-{n}",
                                     x_attempt=1, x_timeout_ms=15000)
            raws.clear()
            with patch.object(ai02, "finish", spy):
                response = main.intent(main.IntentInput(**sc["input"]), headers)
            out = json.loads(response.body)
            meta = out["meta"]
            if response.status_code != 200:
                # 오류 · 시간 초과는 0점이고 분모에 남긴다
                errors += 1
                wrong = [f"오류 {response.status_code} {out['error']['code']} {out['error']['message']}"]
                answer = "모델 답(서버 검사 전): " + (raws[0] if raws else "없음")
            else:
                times.append(meta["latency_ms"])
                wrong = mismatches(sc, out)
                answer = json.dumps({k: out[k] for k in ("kind", "status", "goal", "missing", "confirm", "notices")}, ensure_ascii=False)
            passed[sc["id"]] += not wrong
            rows.append([sc["id"], n, sc["input"]["text"], "통과" if not wrong else "틀림: " + ", ".join(wrong),
                         meta["latency_ms"], answer])
            print(*rows[-1][:5])
    total = len(rows)
    summary = [["통과(호출 기준)", f"{sum(passed.values())}/{total} ({sum(passed.values()) / total:.1%})"],
               [f"{REPEAT}회 모두 통과한 문항", f"{sum(v == REPEAT for v in passed.values())}/{len(cases)}"],
               ["오류 · 시간 초과(0점)", f"{errors}/{total}"]]
    if times:
        summary.append(["응답 시간 p50 · p90 · 최대(오류 제외)",
                        f"{median(times)}ms · {sorted(times)[-1 - len(times) // 10]}ms · {max(times)}ms"])
    now = datetime.now()
    report = "\n\n".join([
        "# /intent 채점 결과: 배민", f"{now:%Y-%m-%d %H:%M} · {ai02.MODEL} · {ai02.PROMPT_VERSION} · {len(cases)}문항 × {REPEAT}회",
        table(["지표", "값"], summary),
        table(["문항", "말", "통과 횟수"], [[sc["id"], sc["input"]["text"], f"{passed[sc['id']]}/{REPEAT}"] for sc in cases]),
        table(["문항", "회차", "말", "결과", "응답 시간(ms)", "응답"], rows)])
    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / f"intent-baemin-{now:%Y%m%d-%H%M%S}.md"
    path.write_text(report + "\n", encoding="utf-8")
    print(path)
    return int(sum(passed.values()) != total)


if __name__ == "__main__":
    selected = [sc for sc in SCENARIOS if is_baemin(sc)]
    print("cases", len(selected), *[sc["id"] for sc in selected])
    if "--live" in sys.argv[1:]:
        sys.exit(evaluate(selected))
