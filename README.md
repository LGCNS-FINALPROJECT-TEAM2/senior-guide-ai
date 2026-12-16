# senior-guide-ai
시니어 화면 안내 도우미 · AI 판단. 사용자 목표·현재 단계·버튼 후보를 받아 다음 버튼 ID 또는 판단 보류를 반환합니다.

## FastAPI 연동 시험

Python 3.12.7(python.org 배포판)로 실행합니다. 12/2에 정한 FastAPI에 HTTP로 접속할 수 있도록 Uvicorn으로 실행합니다. Windows PowerShell 기준 명령입니다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

macOS·Linux에서는 실행 파일 경로로 `.venv/bin/python`을 사용합니다.

API 키는 환경 변수 `ANTHROPIC_API_KEY` 하나로만 읽습니다. 키가 없으면 서버가 시작하지 않습니다.

| 환경 | 키를 넣는 방법 |
|---|---|
| 로컬 개발 | 저장소 루트 `.env`에 `ANTHROPIC_API_KEY=키 값` 한 줄. `.gitignore`에 있어 올라가지 않습니다 |
| 홈서버 | 서버의 AI 전용 env 파일을 컨테이너 환경 변수로 주입(`docker run --env-file`) |
| AWS | Kubernetes Secret을 AI 파드 환경 변수 `ANTHROPIC_API_KEY`로 주입 |

환경 변수가 이미 있으면 `.env`는 덮어쓰지 않습니다. 이미지에는 `.env`를 넣지 않습니다.

| POST 경로 | 동작 |
|---|---|
| `/ai/v1/intent` | AI-02 요청 해석. `claude-haiku-5-5`를 부르고, 모델 출력을 보정한 뒤 코드가 만든 필드와 합쳐 C2 응답으로 돌려줍니다. 되묻기는 일 · 앱 · 새 값 없는 바꾸기만 합니다(SFR-016) |
| `/ai/v1/pick` | `examples/korail-ai/ok02-pick-tap` 예시 본문만 응답 파일을 그대로 돌려줍니다 |

호출할 때 `Content-Type: application/json`과 C2의 `X-Trace-Id`, `X-Job-Id`, `X-Request-Id`, `X-Attempt`, `X-Timeout-Ms` 헤더를 보냅니다. 헤더나 본문이 맞지 않으면 HTTP 400 `BAD_REQUEST`, 모델 API 오류와 모델 출력 오류는 C2 실패 코드표의 502 · 504를 돌려줍니다.

| 파일 | 내용 |
|---|---|
| `ai02.py` | 프롬프트 · 출력 스키마 · 보정 · 조립. 서버가 처음 뜰 때 `prompts/`를 한 번 읽습니다 |
| `main.py` | HTTP · 모델 호출 · 오류 코드. 시스템 프롬프트에 provider 캐시를 켭니다 |
| `prompts/AI-02_프롬프트_v3.5.md` · `prompts/AI-02_설정_v3.1.json` | 프롬프트와 PLT-12 설정 가안. v3.4 · v3.0에 앱을 못 정하면 `package=null` 규칙, 앱 되묻기 질문, 빈 slot 시작 문장을 더했습니다. 바꾸면 `ai02.PROMPT_VERSION`도 바꿉니다 |

모델 설정은 v3.4 시험과 같습니다(`effort="low"`, `max_tokens=2048`, `output_config.format` json_schema). 다른 점은 C2에 맞춘 두 가지입니다. SDK 재시도를 끄고(`max_retries=0`), 모델 호출 시간 한도를 `X-Timeout-Ms`로 둡니다.

`meta.latency_ms`는 AI 서비스 전체 처리 시간, `meta.llm_latency_ms`는 외부 LLM 호출 시간입니다.

모델과 서버 없이 보정 · 조립을 검사합니다. 채점 시나리오 65개의 정답 LLM 출력을 넣어 코드 출력이 맞는지 봅니다. 시나리오 v0.5 정답의 `missing`은 필수 slot도 되묻던 규칙이라, 일 · 앱 · `change_target`만 남겨 비교합니다.

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_ai02
```

서버를 띄운 뒤 다른 터미널에서 실제 HTTP 응답을 검사합니다. `/ai/v1/intent` 시험은 모델을 한 번 부릅니다.

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_http
```

예시 원본은 [백엔드 C2 검토 커밋](https://github.com/LGCNS-FINALPROJECT-TEAM2/senior-guide-backend/tree/22d83ff72fc4a4d6dbe7e97bb1e8ee26519f6fde/contracts/examples/korail-ai)입니다. 전체 스키마·의미 검사는 [AI PR #4](https://github.com/LGCNS-FINALPROJECT-TEAM2/senior-guide-ai/pull/4)의 `tools/check_c2.py` 안내를 따릅니다.
