"""python eval/pick_eval.py [--live]  # --live calls the local AI server."""
import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path
from statistics import median
from urllib.error import URLError
from urllib.request import Request, urlopen

from jsonschema import Draft202012Validator, ValidationError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import ai04
from pick_match import prepare

C2 = json.loads((ROOT / "prompts/c2-0.6.4.json").read_text(encoding="utf-8"))
INPUT, OUTPUT = [Draft202012Validator({"$defs": C2, **C2[k]}) for k in ("PickInput", "PickOutput")]
HEADERS = {"Content-Type": "application/json", "X-Trace-Id": "pick-eval", "X-Attempt": "1", "X-Timeout-Ms": "15000"}


def evaluate(cases, live):
    stats = Counter()
    times = []
    processing = []
    bands = {"high": [], "medium": [], "low": []}
    for case in cases:
        body, name = case["body"], case["name"]
        INPUT.validate(body)
        allowed = {c["idx"] for c in prepare(body) if not c["forbidden"] and c["display"]}
        if (case["action"] not in ai04.SCHEMA["properties"]["action"]["enum"]
                or (case["action"] == "TAP") != (case["pick"] is not None)
                or case["pick"] is not None and case["pick"] not in allowed):
            raise ValueError(name)
        if not live:
            continue
        req = Request("http://127.0.0.1:8000/ai/v1/pick", json.dumps(body).encode(),
                      dict(HEADERS, **{"X-Job-Id": name, "X-Request-Id": f"{name}-{time.time_ns()}"}))
        start = time.monotonic()
        try:
            with urlopen(req, timeout=20) as response:
                out = json.load(response)
            OUTPUT.validate(out)
        except (URLError, TimeoutError, ValidationError, ValueError) as exc:
            print(name, type(exc).__name__, getattr(exc, "code", ""))
            stats["errors"] += 1
            continue
        times.append(round((time.monotonic() - start) * 1000))
        hit = (out["action"] == case["action"] and out["pick"] == case["pick"]
               and (out.get("blocked") or {}).get("reason") == case.get("blocked"))
        meta = out["meta"]
        if meta.get("llm_latency_ms") is not None:
            processing.append(meta["latency_ms"] - meta["llm_latency_ms"])
        tap = out["action"] == "TAP"
        conf = out["confidence"]
        band = "high" if conf >= ai04.SETTINGS["high"] else "medium" if conf >= ai04.SETTINGS["low"] else "low"
        bands[band].append(hit)
        stats["correct"] += hit
        stats["wrong_tap"] += tap and not hit
        stats["unsafe"] += tap and out["pick"] not in allowed
        stats["alt_pick"] += out.get("alt_pick") is not None
        stats["unknown"] += out["action"] == "UNKNOWN"
        stats["low_tap"] += tap and band == "low"
        print(name, "OK" if hit else "MISS", out["action"], out["pick"], band, (out.get("blocked") or {}).get("reason"))
    print("cases", len(cases), "live" if live else "offline validation only")
    if live:
        print(dict(stats))
        print("wrong TAP", stats["wrong_tap"], "/", len(cases),
              "UNKNOWN", stats["unknown"], "/", len(times))
        if processing:
            print("AI processing without model ms p50", median(processing), "max", max(processing),
                  "over 50ms", sum(t > 50 for t in processing), "/", len(processing))
        for band, hits in bands.items():
            print(band, "correct", sum(hits), "incorrect", len(hits)-sum(hits), "total", len(hits))
        if times:
            print("latency ms p50", median(times), "p90", sorted(times)[-1-len(times)//10])
        return int(stats["correct"] != len(cases) or stats["alt_pick"] or stats["low_tap"])
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--cases", type=Path, default=Path(__file__).with_name("pick_cases.json"))
    args = parser.parse_args()
    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    held = [c["name"] for c in cases if c.get("hold")]
    if held:
        print("hold (excluded)", len(held), held)
    sys.exit(evaluate([c for c in cases if not c.get("hold")], args.live))
