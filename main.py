import asyncio
import json
import os
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Header
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

app = FastAPI(title="Dotori AI scaffold")
EXAMPLES = Path(__file__).resolve().parent / "examples" / "korail-ai"
EXAMPLE_NAMES = ("ok01-intent-new", "ok02-pick-tap")

# Settings come from environment variables so the same image runs everywhere.
MAX_CONCURRENCY = int(os.environ.get("AI_MAX_CONCURRENCY", "2"))
if MAX_CONCURRENCY < 1:
    raise ValueError("AI_MAX_CONCURRENCY must be 1 or more")
MODEL_ID = os.environ.get("AI_MODEL_ID", "claude-haiku-5-5")
# Test only: pretend each call takes this long, to check the AI_BUSY limit.
DEBUG_DELAY_MS = int(os.environ.get("AI_DEBUG_DELAY_MS", "0"))

_active = 0


class C2Headers(BaseModel):
    x_trace_id: str
    x_job_id: str
    x_request_id: str
    x_attempt: int = Field(ge=1, le=5)
    x_timeout_ms: int = Field(ge=1, le=15000)


def error(status: int, code: str, message: str, retryable: bool) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={
            "error": {
                "code": code,
                "message": message,
                "retryable": retryable,
                "retry_after_ms": None,
                "upstream_status": None,
            },
            "meta": {"latency_ms": 0, "input_tokens": 0, "output_tokens": 0},
        },
    )


def bad_request() -> JSONResponse:
    return error(
        400, "BAD_REQUEST", "Expected C2 headers and a supported Korail example request.", False
    )


def busy() -> JSONResponse:
    return error(503, "AI_BUSY", "AI service is at its concurrency limit.", True)


@app.exception_handler(RequestValidationError)
async def request_validation_error(_request, _exc):
    return bad_request()


def load_examples() -> dict:
    loaded = {}
    for name in EXAMPLE_NAMES:
        response = (EXAMPLES / f"{name}.response.json").read_bytes()
        # Parse the response too, so a broken file makes /readyai return 503.
        json.loads(response)
        loaded[name] = {
            "request": json.loads((EXAMPLES / f"{name}.request.json").read_bytes()),
            "response": response,
        }
    return loaded


try:
    LOADED = load_examples()
except (OSError, ValueError):
    LOADED = None


async def replay(example: str, body: dict) -> Response:
    global _active
    if LOADED is None:
        return error(500, "INTERNAL_ERROR", "Example files could not be loaded.", False)
    pair = LOADED[example]
    # Check the body first: a malformed request is 400 even when the limit is full.
    # shortcut: replay only the paired request until real C2 decision logic is wired.
    if json.dumps(body, sort_keys=True) != json.dumps(pair["request"], sort_keys=True):
        return bad_request()
    # C2: refuse before calling the model when the limit is full.
    if _active >= MAX_CONCURRENCY:
        return busy()
    _active += 1
    try:
        if DEBUG_DELAY_MS:
            await asyncio.sleep(DEBUG_DELAY_MS / 1000)
        return Response(pair["response"], media_type="application/json")
    finally:
        _active -= 1


@app.get("/healthai")
async def healthai() -> dict:
    return {"status": "ok"}


@app.get("/readyai")
async def readyai() -> JSONResponse:
    if LOADED is None:
        return JSONResponse(status_code=503, content={"status": "not_ready"})
    return JSONResponse(
        content={"status": "ready", "model": MODEL_ID, "max_concurrency": MAX_CONCURRENCY}
    )


@app.post("/ai/v1/intent")
async def intent(body: dict, _headers: Annotated[C2Headers, Header()]) -> Response:
    return await replay("ok01-intent-new", body)


@app.post("/ai/v1/pick")
async def pick(body: dict, _headers: Annotated[C2Headers, Header()]) -> Response:
    return await replay("ok02-pick-tap", body)
