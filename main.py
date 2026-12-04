import json
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Header
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

app = FastAPI(title="Dotori AI scaffold")
EXAMPLES = Path(__file__).resolve().parent / "examples" / "korail-ai"


class C2Headers(BaseModel):
    x_trace_id: str
    x_job_id: str
    x_request_id: str
    x_attempt: int = Field(ge=1, le=5)
    x_timeout_ms: int = Field(ge=1, le=15000)


def bad_request() -> JSONResponse:
    return JSONResponse(
        status_code=400,
        content={
            "error": {
                "code": "BAD_REQUEST",
                "message": "Expected C2 headers and a supported Korail example request.",
                "retryable": False,
                "retry_after_ms": None,
                "upstream_status": None,
            },
            "meta": {"latency_ms": 0, "input_tokens": 0, "output_tokens": 0},
        },
    )


@app.exception_handler(RequestValidationError)
async def request_validation_error(_request, _exc):
    return bad_request()


def replay(example: str, body: dict) -> Response:
    expected = json.loads((EXAMPLES / f"{example}.request.json").read_bytes())
    # shortcut: replay only the paired request until real C2 decision logic is wired.
    if json.dumps(body, sort_keys=True) != json.dumps(expected, sort_keys=True):
        return bad_request()

    content = (EXAMPLES / f"{example}.response.json").read_bytes()
    return Response(content, media_type="application/json")


@app.post("/ai/v1/intent")
def intent(body: dict, _headers: Annotated[C2Headers, Header()]) -> Response:
    return replay("ok01-intent-new", body)


@app.post("/ai/v1/pick")
def pick(body: dict, _headers: Annotated[C2Headers, Header()]) -> Response:
    return replay("ok02-pick-tap", body)
