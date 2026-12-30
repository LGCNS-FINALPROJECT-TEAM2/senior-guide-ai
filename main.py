import json
import logging
from collections import Counter
from contextlib import asynccontextmanager
import os
import re
import threading
import time
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

import anthropic
import httpx2
from dotenv import load_dotenv
from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from jsonschema import Draft202012Validator, ValidationError
from pydantic import BaseModel, Field, model_validator

import ai02
import ai04
import ai05

ROOT = Path(__file__).resolve().parent
# 이 사본은 원본 C2 0.6.4와 다르다. 0.7.0 초안의 Candidate.is_popup을 먼저 넣었다. 원본과 다시 맞출 때 지우지 않는다
C2 = json.loads((ROOT / "prompts/c2-0.6.4.json").read_text(encoding="utf-8"))
VALIDATORS = {k: Draft202012Validator({"$defs": C2, **C2[k]})
              for k in ("PickInput", "PickOutput", "AnalyzeInput", "AnalyzeOutput")}


# 키는 환경 변수 ANTHROPIC_API_KEY 하나로만 읽는다(홈서버 --env-file · k8s Secret 주입과 같은 코드).
# 로컬 개발만 저장소 루트 .env를 쓰며, 이미 있는 환경 변수는 덮어쓰지 않는다
load_dotenv(ROOT / ".env")
VISION_MODEL = os.environ.get("AI_VISION_MODEL")
API_KEY = os.environ.get("ANTHROPIC_API_KEY")
if not API_KEY:
    # 키 없이 떠서 요청마다 500을 내지 않고, 컨테이너 시작에서 바로 멈춘다
    raise RuntimeError("ANTHROPIC_API_KEY is not set")
# C2: AI 서비스는 다시 하지 않는다. 다시 할지는 서버 한 곳에서 정한다
claude = anthropic.Anthropic(api_key=API_KEY, max_retries=0)
# 프롬프트는 ai02를 불러올 때 한 번 만들고, 요청마다 같은 바이트를 보내 provider 캐시를 맞힌다
SYSTEM = [{"type": "text", "text": ai02.SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}]
OUTPUT_CONFIG = {"effort": "low", "format": {"type": "json_schema", "schema": ai02.SCHEMA}}
INPUT_KEYS = {"text", "today", "phase", "goal", "asked", "step"}

# 설정은 환경 변수로 받아 같은 이미지를 어디서나 쓴다
MAX_CONCURRENCY = int(os.environ.get("AI_MAX_CONCURRENCY", "2"))
if MAX_CONCURRENCY < 1:
    raise ValueError("AI_MAX_CONCURRENCY must be 1 or more")
# 시험 전용: 요청마다 이만큼 기다려 AI_BUSY 한도를 확인한다
DEBUG_DELAY_MS = int(os.environ.get("AI_DEBUG_DELAY_MS", "0"))
# 동기 엔드포인트는 스레드에서 돌아 전역 카운터 대신 세마포어로 센다
SLOTS = threading.BoundedSemaphore(MAX_CONCURRENCY)

log = logging.getLogger("uvicorn.error")
PICK_TRIAL_LOCK = threading.Lock()


@asynccontextmanager
async def lifespan(app: FastAPI):
    configured = os.environ.get("AI_PICK_TRIAL_FILE", "").strip()
    app.state.pick_trial_file = None
    if not configured:
        yield
        return

    try:
        path = Path(configured).resolve()
        if path.is_relative_to(ROOT):
            raise ValueError("AI_PICK_TRIAL_FILE must resolve outside the app directory")
        trial_file = path.open("a", encoding="utf-8")
    except (OSError, RuntimeError) as exc:
        raise RuntimeError(f"Cannot open AI_PICK_TRIAL_FILE ({type(exc).__name__})") from None

    app.state.pick_trial_file = trial_file
    try:
        yield
    finally:
        app.state.pick_trial_file = None
        try:
            trial_file.close()
        except OSError as exc:
            log.warning("AI_PICK_TRIAL_FILE close failed (%s)", type(exc).__name__)


app = FastAPI(title="Dotori AI", lifespan=lifespan)


class C2Headers(BaseModel):
    x_trace_id: str
    x_job_id: str
    x_request_id: str
    x_attempt: int = Field(ge=1, le=5)
    x_timeout_ms: int = Field(ge=1, le=15000)


class Goal(BaseModel):
    package: str | None  # C2 0.6.0: 앱을 되묻는 중(asked=package)에는 null
    app_name: str | None = Field(None, min_length=1, max_length=50)  # 목록에 없는 앱의 이름(C2 0.6.5 초안)
    version: str | None
    task: str | None
    slots: dict


class InstalledApp(BaseModel):
    package: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=50)


class IntentInput(BaseModel):
    # 필드 순서 = 모델에 보내는 JSON 키 순서(v3.4 시험과 같게)
    text: str = Field(min_length=1, max_length=500)
    today: date
    phase: Literal["idle", "clarifying", "guiding"]
    goal: Goal | None
    asked: str | None
    step: Literal["search", "cart", "consent", "payment", "done", "other"] | None
    external_ai: bool = True
    installed_apps: list[InstalledApp] | None = Field(default=None, max_length=50)  # null · 없음 = 정보 없음(거르지 않음)

    @model_validator(mode="after")
    def phase_fields(self):
        # C2 IntentInput: idle은 goal · asked · step이 없고, clarifying은 goal · asked, guiding은 goal · step이 있다
        has = (self.goal is not None, self.asked is not None, self.step is not None)
        expected = {"idle": (False, False, False), "clarifying": (True, True, False), "guiding": (True, False, True)}
        if has != expected[self.phase]:
            raise ValueError("phase does not match goal, asked and step")
        if self.goal is not None and self.goal.package is not None and self.goal.app_name is not None:
            raise ValueError("goal has both package and app_name")
        if self.goal is not None and self.goal.package is None and self.goal.app_name is None and (self.phase, self.asked) != ("clarifying", "package"):
            # C2 0.6.0 S9: 입력 package=null은 앱을 되묻는 중에만 온다
            raise ValueError("goal.package is null outside clarifying asked=package")
        return self


def error(status: int, code: str, message: str, retryable: bool, meta: dict | None = None,
          retry_after_ms: int | None = None, upstream_status: int | None = None) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={
            "error": {
                "code": code,
                "message": message,
                "retryable": retryable,
                "retry_after_ms": retry_after_ms,
                "upstream_status": upstream_status,
            },
            "meta": meta or {"latency_ms": 0, "input_tokens": 0, "output_tokens": 0},
        },
    )


def bad_request() -> JSONResponse:
    return error(400, "BAD_REQUEST", "Expected C2 headers and a valid request body.", False)


def busy() -> JSONResponse:
    return error(503, "AI_BUSY", "AI service is at its concurrency limit.", True)


def run_limited(work):
    """C2: 한도가 차면 모델을 부르기 전에 거절한다. 형식 검사(400)는 이보다 먼저 끝낸다"""
    if not SLOTS.acquire(blocking=False):
        return busy()
    try:
        if DEBUG_DELAY_MS:
            time.sleep(DEBUG_DELAY_MS / 1000)
        return work()
    finally:
        SLOTS.release()


@app.exception_handler(RequestValidationError)
async def request_validation_error(_request, _exc):
    return bad_request()


@app.exception_handler(Exception)
async def internal_error(_request, _exc):
    return error(500, "INTERNAL_ERROR", "Unexpected error in the AI service.", False,
                 {"latency_ms": 0, "input_tokens": None, "output_tokens": None})


def timeout(meta: dict) -> JSONResponse:
    return error(504, "MODEL_TIMEOUT", "Model did not answer within X-Timeout-Ms.", False, meta)


def upstream_error(e: anthropic.APIError, meta: dict) -> JSONResponse:
    """C2 실패 코드표. 모델 API의 HTTP 숫자는 upstream_status에 적는다"""
    # APIConnectionError의 하위 클래스라 먼저 본다. 연결 시간 초과는 C2 표대로 UPSTREAM_CONNECTION이다
    if isinstance(e, anthropic.APITimeoutError) and not isinstance(e.__cause__, httpx2.ConnectTimeout):
        return timeout(meta)
    if isinstance(e, anthropic.APIConnectionError):
        return error(502, "UPSTREAM_CONNECTION", "Could not reach the model API.", True, meta)
    status = getattr(e, "status_code", None)
    if isinstance(e, anthropic.RateLimitError) and not isinstance(e, anthropic.EnforcedSpendLimitReachedError):
        try:
            wait = round(float(e.response.headers["retry-after"]) * 1000)
        except (KeyError, ValueError):
            wait = None
        return error(502, "UPSTREAM_RATE_LIMITED", "Model API rate limit.", True, meta, wait, status)
    if isinstance(e, anthropic.OverloadedError):  # InternalServerError의 하위 클래스라 먼저 본다
        return error(502, "UPSTREAM_OVERLOADED", "Model API overloaded.", True, meta, None, status)
    if isinstance(e, anthropic.InternalServerError):
        return error(502, "UPSTREAM_ERROR", "Model API server error.", True, meta, None, status)
    # 400 · 401 · 403 · 404와 비용 한도(429 enforced_spend_limit_reached)
    return error(502, "UPSTREAM_CONFIG", f"Model API rejected the request ({status}).", False, meta, None, status)


@app.get("/healthai")
def healthai() -> dict:
    return {"status": "ok"}


@app.get("/readyai")
def readyai() -> JSONResponse:
    return JSONResponse(content={"pick_version": ai04.PROMPT_VERSION,
                                 "status": "ready", "model": ai02.MODEL, "prompt_version": ai02.PROMPT_VERSION,
                                 "max_concurrency": MAX_CONCURRENCY})


@app.post("/ai/v1/intent")
def intent(body: IntentInput, headers: Annotated[C2Headers, Header()]) -> Response:
    return run_limited(lambda: answer(body, headers))


def answer(body: IntentInput, headers: C2Headers) -> Response:
    t_req = time.perf_counter()
    if not body.external_ai:
        # shortcut: 외부 AI 동의가 없을 때의 응답 모양이 C2에서 미정이라 모델을 부르지 않고 거절한다. 모양이 정해지면 바꾼다
        return error(400, "BAD_REQUEST", "external_ai=false is not supported yet.", False)
    # 모델에는 요청 입력 6개 키만 보낸다. retry_hint · 헤더는 보내지 않는다(LLM 명세 1장)
    inp = body.model_dump(mode="json", include=INPUT_KEYS)
    # 깔린 앱은 모델에 보내지 않고 코드가 앱 보기를 거를 때만 쓴다
    known = {**inp, "installed_apps": body.model_dump(include={"installed_apps"})["installed_apps"]}
    if inp["goal"]:
        inp["goal"] = {**inp["goal"], "slots": ai02.model_slots(inp["goal"])}
    # latency_ms = AI 서비스 전체 처리 시간, llm_latency_ms = 외부 LLM 호출 시간(인프라 병목 분석용)
    meta = {"latency_ms": 0, "llm_latency_ms": None, "input_tokens": None, "output_tokens": None,
            "model": ai02.MODEL, "prompt_version": ai02.PROMPT_VERSION}

    def stamp():
        # 응답을 직렬화하기 직전에 전체 처리 시간을 적는다
        meta["latency_ms"] = round((time.perf_counter() - t_req) * 1000)
        # 앱 · 안내 서버 로그에는 meta가 없어 플랫폼이 요청 시각 · X-Trace-Id로 대조할 수 있게 남긴다
        log.info("ai02 meta trace_id=%s request_id=%s latency_ms=%s llm_latency_ms=%s input_tokens=%s output_tokens=%s",
                 headers.x_trace_id, headers.x_request_id, meta["latency_ms"], meta["llm_latency_ms"],
                 meta["input_tokens"], meta["output_tokens"])
        return meta

    t0 = time.perf_counter()
    try:
        r = claude.with_options(timeout=headers.x_timeout_ms / 1000).messages.create(
            model=ai02.MODEL,
            max_tokens=2048,
            system=SYSTEM,
            output_config=OUTPUT_CONFIG,
            messages=[{"role": "user", "content": json.dumps(inp, ensure_ascii=False)}],
        )
    except anthropic.APIError as e:
        meta["llm_latency_ms"] = round((time.perf_counter() - t0) * 1000)
        return upstream_error(e, stamp())
    u = r.usage
    meta.update(
        llm_latency_ms=round((time.perf_counter() - t0) * 1000),
        # 캐시로 읽은 토큰도 더해 v3.4 시험(캐시 없음)의 입력 토큰과 같은 뜻으로 둔다
        input_tokens=u.input_tokens + (u.cache_read_input_tokens or 0) + (u.cache_creation_input_tokens or 0),
        output_tokens=u.output_tokens,
    )
    # SDK 시간 한도는 연결 · 읽기 단계마다 따로 걸려 합계가 X-Timeout-Ms를 넘을 수 있다. 늦은 답은 쓰지 않는다
    if meta["llm_latency_ms"] > headers.x_timeout_ms:
        return timeout(stamp())
    if r.stop_reason == "refusal":
        return error(502, "MODEL_REFUSED", "Model refused the request.", False, stamp())
    try:
        if r.stop_reason == "max_tokens":
            raise ValueError("stop_reason=max_tokens")
        llm = ai02.finish("".join(b.text for b in r.content if b.type == "text"), known)
        out = ai02.respond(known, llm, meta)
    except ValidationError as e:
        # 메시지에는 어르신 말에서 온 값을 넣지 않고 경로 · 규칙만 적는다
        return error(502, "SCHEMA_INVALID", f"{e.json_path}: {e.validator}", True, stamp())
    except ValueError as e:
        return error(502, "SCHEMA_INVALID", str(e), True, stamp())
    if llm["fixes"]:
        # 고정 사유 코드와 건수만 남긴다. 모델이 낸 이름 · 값은 로그에 넣지 않는다
        log.info("ai02 fixes trace_id=%s %s", headers.x_trace_id, dict(Counter(llm["fixes"])))
    stamp()  # out["meta"]는 meta와 같은 객체라 조립 시간까지 들어간다
    try:
        ai02.INTENT_OUTPUT_VALIDATOR.validate(out)
    except ValidationError as e:
        return error(502, "SCHEMA_INVALID", f"{e.json_path}: {e.validator}", True, meta)
    return JSONResponse(out)


PICK_TRIAL_PHRASES = frozenset({
    "뒤로가기", "검색", "장바구니", "가게 검색", "전체",
    "최소주문", "알뜰배달", "배달팁", "홈", "닫기",
    "담기", "수량", "필수", "장바구니 보기", "옵션 변경",
    "주문하기", "예매", "바로 예매",
})

# Unicode word characters other than decimal digits and underscores block a match.
_PICK_TRIAL_ALTERNATIVES = "|".join(map(re.escape, sorted(PICK_TRIAL_PHRASES, key=len, reverse=True)))
_PICK_TRIAL_MATCH = re.compile(rf"(?<![^\W\d_])(?:{_PICK_TRIAL_ALTERNATIVES})(?![^\W\d_])")


def pick_request(body, headers, *, trial_file=None):
    return screen_request(body, headers, "Pick", trial_file=trial_file)


def screen_request(body, headers, kind, *, trial_file=None):
    start = time.perf_counter()
    vision = kind == "Analyze"
    try:
        VALIDATORS[kind + "Input"].validate(body)
        candidates = body["candidates"]
        if any(type(c["idx"]) is not int for c in candidates) or len({c["idx"] for c in candidates}) != len(candidates):
            return bad_request()
        if not vision and any(type(c[k]) is not bool for c in candidates for k in ("danger", "unsure") if k in c):
            return bad_request()
        if vision:
            if body.get("external_ai", True) is not True:
                return bad_request()
            ai05.check(body)
    except (ValidationError, ValueError):
        return bad_request()

    if trial_file is not None:
        recorded_candidates = []
        for candidate in candidates:
            texts = [candidate.get(field) for field in ("text", "desc", "label")]
            texts = [text for text in texts if isinstance(text, str) and text.strip()]
            phrases = sorted({phrase for text in texts for phrase in _PICK_TRIAL_MATCH.findall(text)})
            # PickInput validates role against the C2 Candidate enum before recording.
            recorded_candidates.append({
                "idx": candidate["idx"], "role": candidate["role"],
                "phrases": phrases or (["목록 밖"] if texts else []),
            })
        info = body.get("info", [])
        record = {
            "trace_id": headers.x_trace_id,
            "request_id": headers.x_request_id,
            "seat_selection_completed": any(text.strip() == "좌석 선택 완료" for text in info),
            "info_count": len(info),
            "candidates": recorded_candidates,
        }
        try:
            with PICK_TRIAL_LOCK:
                trial_file.write(json.dumps(record, ensure_ascii=False) + "\n")
                trial_file.flush()
        except (OSError, ValueError) as exc:
            log.warning("AI_PICK_TRIAL_FILE write failed (%s)", type(exc).__name__)

    def run():
        model = VISION_MODEL if vision else ai02.MODEL
        meta = dict(model=model or "none", prompt_version=ai05.PROMPT_VERSION if vision else ai04.PROMPT_VERSION,
                    latency_ms=0, llm_latency_ms=None, input_tokens=0, output_tokens=0)

        def stamp():
            meta["latency_ms"] = round((time.perf_counter() - start) * 1000)
            return meta

        if vision and not model:
            return error(502, "UPSTREAM_CONFIG", "Vision model not configured.", False, stamp())
        if not vision and (not body.get("external_ai", True) or body["step"] == "payment"):
            meta["model"] = "none"
            return JSONResponse(dict(ai04.unknown(), meta=stamp()))
        if vision:
            kwargs = ai05.request(body)
        else:
            # 모르는 후보 필드는 외부로 전달하지 않는다
            body["candidates"] = [{k: v for k, v in c.items() if k in C2["Candidate"]["properties"] or k in ("danger", "unsure")}
                                  for c in candidates]
            kwargs, sent = ai04.request(body)
        t0 = time.perf_counter()
        remaining = headers.x_timeout_ms / 1000 - (t0 - start) - 0.05
        if remaining <= 0:
            return timeout(stamp())
        try:
            result = claude.with_options(timeout=remaining).messages.create(model=model, **kwargs)
        except anthropic.APIError as exc:
            meta.update(input_tokens=None, output_tokens=None, llm_latency_ms=round((time.perf_counter()-t0)*1000))
            return upstream_error(exc, stamp())
        u = result.usage
        meta.update(input_tokens=u.input_tokens + (u.cache_read_input_tokens or 0) + (u.cache_creation_input_tokens or 0),
                    output_tokens=u.output_tokens, llm_latency_ms=round((time.perf_counter()-t0)*1000))
        if (time.perf_counter() - start) * 1000 > headers.x_timeout_ms:
            return timeout(stamp())
        if result.stop_reason == "refusal":
            return error(502, "MODEL_REFUSED", "Model refused the request.", False, stamp())
        try:
            if result.stop_reason == "max_tokens":
                raise ValueError("truncated")
            raw = "".join(b.text for b in result.content if b.type == "text")
            if vision:
                out = ai05.finish(raw, body)
            else:
                out = ai04.finish(raw, sent, body)
                # finish가 TAP을 UNKNOWN 등으로 바꾸면 응답에서 번호가 사라져 바꾸기 전 판단을 남긴다. 화면 글자는 넣지 않는다
                judged = json.loads(raw)
                log.info("ai04 pick trace_id=%s request_id=%s action=%s pick=%s second=%s confidence=%s out_action=%s",
                         headers.x_trace_id, headers.x_request_id, judged["action"], judged["pick"], judged["second"],
                         judged["confidence"], out["action"])
            out["meta"] = stamp()
            VALIDATORS[kind + "Output"].validate(out)
            return JSONResponse(out)
        except (ValueError, ValidationError, OverflowError):
            return error(502, "SCHEMA_INVALID", "Invalid model output for " + kind, True, stamp())

    return run_limited(run)


@app.post("/ai/v1/pick")
def pick(body: dict, headers: Annotated[C2Headers, Header()], request: Request) -> Response:
    return pick_request(body, headers, trial_file=getattr(request.app.state, "pick_trial_file", None))


@app.post("/ai/v1/analyze")
def analyze(body: dict, headers: Annotated[C2Headers, Header()]) -> Response:
    return screen_request(body, headers, "Analyze")
