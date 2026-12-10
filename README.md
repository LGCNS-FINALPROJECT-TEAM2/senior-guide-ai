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
