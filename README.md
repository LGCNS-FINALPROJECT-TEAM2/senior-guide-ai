# senior-guide-ai
시니어 화면 안내 도우미 · AI 판단. 사용자 목표·현재 단계·버튼 후보를 받아 다음 버튼 ID 또는 판단 보류를 반환합니다.

## FastAPI 연동 시험

Python 3.12로 실행합니다. 12/2에 정한 FastAPI에 HTTP로 접속할 수 있도록 Uvicorn으로 실행합니다. Windows PowerShell 기준 명령입니다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

macOS·Linux에서는 실행 파일 경로로 `.venv/bin/python`을 사용합니다.

| POST 경로 | `examples/korail-ai/`에 있는 요청·응답 예시 |
|---|---|
| `/ai/v1/intent` | `ok01-intent-new` |
| `/ai/v1/pick` | `ok02-pick-tap` |

호출할 때 `Content-Type: application/json`과 C2의 `X-Trace-Id`, `X-Job-Id`, `X-Request-Id`, `X-Attempt`, `X-Timeout-Ms` 헤더를 보냅니다. 짝이 맞는 예시 본문만 HTTP 200으로 응답 파일을 그대로 반환합니다. 헤더나 본문이 맞지 않으면 HTTP 400 `BAD_REQUEST`를 반환합니다. 합성 연동 시험용이며 응답의 `meta`도 예시 값입니다.

다른 터미널에서 실제 HTTP 응답을 검사합니다.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

예시 원본은 [백엔드 C2 검토 커밋](https://github.com/LGCNS-FINALPROJECT-TEAM2/senior-guide-backend/tree/22d83ff72fc4a4d6dbe7e97bb1e8ee26519f6fde/contracts/examples/korail-ai)입니다. 전체 스키마·의미 검사는 [AI PR #4](https://github.com/LGCNS-FINALPROJECT-TEAM2/senior-guide-ai/pull/4)의 `tools/check_c2.py` 안내를 따릅니다.

## Docker로 실행

저장소 루트의 `Dockerfile`로 이미지를 만듭니다. Python 3.12, 컨테이너 포트 8000, Uvicorn 워커 1개입니다. API 키는 이미지에 넣지 않습니다.

```bash
docker build -t senior-guide-ai:local .
docker run --rm -p 8000:8000 senior-guide-ai:local
```

| GET 경로 | 뜻 |
|---|---|
| `/healthai` | AI 프로세스가 살아 있으면 200 |
| `/readyai` | 요청 · 응답 예시 파일을 모두 JSON으로 읽었으면 200, 하나라도 없거나 깨졌으면 503 |

트래픽을 보낼지는 `/readyai`로 판단합니다. Docker 헬스 체크는 `/healthai`만 보므로, 예시 파일을 읽지 못해 모든 요청이 500을 받아도 `healthy`로 표시됩니다.

| 환경 변수 | 기본값 | 뜻 |
|---|---|---|
| `AI_MAX_CONCURRENCY` | `2` | 컨테이너 하나가 동시에 처리하는 요청 수. 넘으면 모델을 부르기 전에 503 `AI_BUSY`. 1 미만이면 시작하지 않음 |
| `AI_MODEL_ID` | `claude-haiku-5-5` | 실제 모델을 연결할 때 쓸 모델 ID. 지금은 `/readyai`에 보여 주기만 함 |
| `AI_DEBUG_DELAY_MS` | `0` | 시험용. 요청마다 이만큼 기다려 동시 처리 한도를 확인할 때만 씀 |

HTTP 테스트(`tests/`)는 서버를 먼저 띄워 둔 상태에서만 돌아가고, CI에서는 실행하지 않습니다.

동시 처리 한도 시험은 서버와 테스트에 같은 지연을 주고 돌립니다. 요청 3개가 지연 시간 안에 동시에 들어가야 통과하므로, 느린 환경에서 결과가 흔들리면 `AI_DEBUG_DELAY_MS`를 늘려(예: `3000`) 다시 돌립니다.

```bash
docker run --rm -p 8000:8000 -e AI_DEBUG_DELAY_MS=1000 senior-guide-ai:local
AI_DEBUG_DELAY_MS=1000 python -m unittest discover -s tests
```

이미지에는 `tests/`를 넣지 않습니다. 컨테이너 확인은 `/readyai`와 C2 예시 호출로 하고, HTTP 테스트는 소스 체크아웃에서 컨테이너를 대상으로 실행합니다.
