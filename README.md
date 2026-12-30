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
| `/ai/v1/pick` | `examples/korail-ai/ok02-pick-tap` 형식의 C2 화면을 판단합니다. 외부 전송 거부 시 모델 호출 없이 UNKNOWN을 반환합니다 |

호출할 때 `Content-Type: application/json`과 C2의 `X-Trace-Id`, `X-Job-Id`, `X-Request-Id`, `X-Attempt`, `X-Timeout-Ms` 헤더를 보냅니다. 헤더나 본문이 맞지 않으면 HTTP 400 `BAD_REQUEST`, 모델 API 오류와 모델 출력 오류는 C2 실패 코드표의 502 · 504를 돌려줍니다.

| 파일 | 내용 |
|---|---|
| `ai02.py` | 프롬프트 · 출력 스키마 · 보정 · 조립. 서버가 처음 뜰 때 `prompts/`를 한 번 읽습니다 |
| `main.py` | HTTP · 모델 호출 · 오류 코드. 시스템 프롬프트에 provider 캐시를 켭니다 |
| `prompts/AI-02_프롬프트_v3.8.md` · `prompts/AI-02_설정_v3.3.json` | 프롬프트와 PLT-12 설정 가안. v3.4 · v3.0에 앱을 못 정하면 `package=null` 규칙, 앱 되묻기 질문, 확인 질문용 할 일 이름(`task_names`)을 더했습니다. v3.6에서 정책상 하지 않는 일(정보 검색 · 대신 결정 · 주식 · 코인 · 도박 · 성인 · 폰 밖 기기)은 `unsupported_task`로, 지원하는 일에 붙은 결제 · 인증 확정은 거절하지 않고 `notices`의 `payment_or_auth`로 냅니다(SFR-020). 일이나 앱이 갈리면 LLM이 낸 `candidates`로 후보가 딱 두 개일 때만 `clarify.options`를 채우고, 셋 이상이거나 짐작할 수 없으면 질문만 보냅니다(APP-03-06 ⑤). 요청에 `installed_apps`가 있으면 앱 보기는 깔린 앱만 남기고, 할 수 있는 앱이 하나뿐이면 묻지 않고 그 앱으로 확인받습니다(SFR-055). 직접 말한 앱은 거르지 않습니다. 앱을 되물은 뒤 앱 이름만 답하면 할 일은 묻기 전 값을 씁니다. v3.8에서 앱만 열어 달라는 말은 할 일을 되묻지 않고 `task=null`로 `ready`를 내고, 목록에 없는 앱은 거절하지 않고 `package=null`과 `goal.app_name`으로 넘깁니다(SFR-066). 두 응답 모두 C2에 칸이 정해진 뒤 배포합니다. 설정 v3.3에서 모든 slot을 선택(`?`)으로 바꿨습니다. 바꾸면 `ai02.PROMPT_VERSION`도 바꿉니다 |

의도 파악 모델 설정은 v3.4 시험과 같습니다(`effort="low"`, `max_tokens=2048`, `output_config.format` json_schema). 다른 점은 C2에 맞춘 두 가지입니다. SDK 재시도를 끄고(`max_retries=0`), 모델 호출 시간 한도를 `X-Timeout-Ms`로 둡니다.

`meta.latency_ms`는 AI 서비스 전체 처리 시간, `meta.llm_latency_ms`는 외부 LLM 호출 시간입니다.

모델과 서버 없이 보정 · 조립을 검사합니다. 채점 시나리오 70개와 검증 문항 110개의 정답 LLM 출력을 넣어 코드 출력이 맞는지 봅니다. 검증 문항(`tests/AI-02_검증문항_v0.1.json`)은 정확도를 잴 때만 쓰고, 이 문항을 보고 프롬프트를 고치지 않습니다. 시나리오 v0.6 정답은 slot 값을 되묻지 않는 규칙(SFR-016)이라 `missing`을 그대로 비교합니다.

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_ai02
```

서버를 띄운 뒤 다른 터미널에서 실제 HTTP 응답을 검사합니다. `/ai/v1/intent` 시험은 모델을 한 번 부릅니다.

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_http
```

예시 원본은 [백엔드 C2 검토 커밋](https://github.com/LGCNS-FINALPROJECT-TEAM2/senior-guide-backend/tree/22d83ff72fc4a4d6dbe7e97bb1e8ee26519f6fde/contracts/examples/korail-ai)입니다. 전체 스키마·의미 검사는 [AI PR #4](https://github.com/LGCNS-FINALPROJECT-TEAM2/senior-guide-ai/pull/4)의 `tools/check_c2.py` 안내를 따릅니다.

## 모델을 부르지 않는 CI

저장소 루트에서 Docker와 Bash로 실행합니다. 이미지 빌드 때 의존성을 내려받습니다. 시험은 외부 네트워크가 차단된 컨테이너에서 실행합니다. 실제 키나 환경 파일은 필요 없습니다.

```bash
docker build --tag dotori-ai:ci .
bash .github/scripts/run_ci.sh unit
bash .github/scripts/run_ci.sh http
```

Python 환경에 `requirements.txt`가 설치돼 있으면 아래 두 명령으로 같은 시험을 실행합니다. HTTP 시험은 비어 있는 로컬 8000번 포트에서 모의 서버를 열고 종료합니다.

```bash
python -B .github/scripts/check_ai.py unit
python -B .github/scripts/check_ai.py http
```

- 단위 시험은 의도 해석 17건, 시간 초과 4건, 버튼 후보 11건, 화면 판단 20건, 채점 스크립트 5건을 확인합니다. 코레일 예시와 화면 판단 입력은 시험 컨테이너에서만 읽기 전용으로 연결합니다.
- HTTP 시험은 SDK 응답을 고정하고 `/readyai`가 준비된 뒤 C2 예시 6건과 운영 시험 4건을 실행합니다. 서버와 시험 양쪽에 1초 지연과 동시 처리 한도 2개를 적용합니다.
- 로컬 명령은 실패, 건너뜀, 모듈별 최소 건수 미달 시 오류로 종료합니다. PR의 `ai-checks`는 해당 단계를 경고로 기록합니다. 모델 품질과 전체 C2 스키마 대조는 별도 검증 대상입니다.

## Docker로 실행

저장소 루트의 `Dockerfile`로 이미지를 만듭니다. Python 3.12.7, 컨테이너 포트 8000, Uvicorn 워커 1개입니다. API 키는 이미지에 넣지 않고 실행할 때 환경 변수 `ANTHROPIC_API_KEY`로 넣습니다. 키가 없으면 컨테이너가 바로 멈춥니다.

```bash
docker build -t senior-guide-ai:local .
docker run --rm -p 8000:8000 --env-file .env senior-guide-ai:local
```

| GET 경로 | 뜻 |
|---|---|
| `/healthai` | AI 프로세스가 살아 있으면 200 |
| `/readyai` | 시작 시 읽은 프롬프트 버전과 동시 처리 한도를 표시합니다 |

트래픽을 보낼지는 `/readyai`로 판단합니다. Docker 헬스 체크는 `/healthai`만 확인합니다. 두 경로 모두 외부 모델의 실제 응답은 확인하지 않습니다.

| 환경 변수 | 기본값 | 뜻 |
|---|---|---|
| `AI_MAX_CONCURRENCY` | `2` | 컨테이너 하나가 동시에 처리하는 요청 수. 넘으면 모델을 부르기 전에 503 `AI_BUSY`. 1 미만이면 시작하지 않음 |
| `AI_DEBUG_DELAY_MS` | `0` | 시험용. 요청마다 이만큼 기다려 동시 처리 한도를 확인할 때만 씀 |
| `AI_PICK_TRIAL_FILE` | 빈 값 | 시험 환경에서만 앱 폴더 밖의 쓰기 가능한 경로를 지정합니다. 부모 폴더는 미리 만듭니다. UTF-8 JSONL에 `trace_id` · `request_id` · 후보 번호와 역할을 남깁니다. 후보 글자는 허용 목록의 고정 문구로만 남깁니다. `seat_selection_completed`는 `info`에 고정 문구 「좌석 선택 완료」가 있는지만 나타냅니다. `info_count`는 화면 글자 항목 수입니다. |

시험 계정의 기록에만 사용합니다. 1/13에 4.6.3.2 결과를 확인한 뒤 당일 기록 원본과 사본을 삭제합니다. 삭제 담당자는 junwoo-qkr입니다.

HTTP 시험을 직접 실행하는 경우 대상 서버를 먼저 띄웁니다. 실제 모델 호출에는 비용이 발생합니다. 자동 검사에서는 [모의 서버](#모델을-부르지-않는-ci)를 시작하고 종료합니다.

동시 처리 한도 시험(`tests/test_ops.py`)은 `external_ai=false`인 `/ai/v1/pick`으로, 서버와 테스트에 같은 지연을 주고 돌립니다. 요청 3개가 지연 시간 안에 동시에 들어가야 통과하므로, 느린 환경에서 결과가 흔들리면 `AI_DEBUG_DELAY_MS`를 늘려(예: `3000`) 다시 돌립니다.

```bash
docker run --rm -p 8000:8000 --env-file .env -e AI_DEBUG_DELAY_MS=1000 senior-guide-ai:local
AI_DEBUG_DELAY_MS=1000 python -m unittest tests.test_ops
```

이미지에는 `tests/`를 넣지 않습니다. 컨테이너 확인은 `/readyai`와 C2 예시 호출로 하고, HTTP 테스트는 소스 체크아웃에서 컨테이너를 대상으로 실행합니다.


## 화면 판단 검증

[버튼 판단 개발 평가](docs/pick-evaluation.md)을 확인합니다. Python 3.12 가상환경에서 다음 명령을 실행합니다.

```powershell
python -m unittest discover -s tests -p 'test_ai*.py'
python -m unittest discover -s tests -p 'test_pick*.py'
python -m unittest discover -s tests -p test_screen.py
python eval/pick_eval.py
```

마지막 명령은 개발 셋 16건의 계약과 정답 형식만 검사합니다. `python eval/pick_eval.py --live`는 서버를 띄우지 않고 `/pick` 처리 함수를 직접 불러 실제 모델로 채점합니다. 환경 변수 `ANTHROPIC_API_KEY`가 필요하고 모델 호출 비용이 발생합니다. 시험 셋은 `--cases eval/test_food.json`을 붙입니다. 결과표와 틀린 화면 목록(`-wrong.md`)은 `eval/results/`에 저장하고 커밋하지 않습니다. 오답이나 오류가 있으면 종료 코드 1을 반환합니다.

## 커넥톰 검사

```powershell
python eval/connectome_check.py docs/ok01-korail-map_v6.json
python -m unittest tests.test_connectome_check
```

커넥톰 JSON의 필수 칸, `action` 등 정해진 값, 화면 연결을 [명세](docs/커넥톰_명세서_v1.13_1222.md) 기준으로 검사합니다. 파일을 여러 개 받아 잘못된 곳을 위치와 함께 한 줄씩 모두 출력하고, 문제가 있으면 종료 코드 1을 반환합니다. `eval/c3-connectome.schema.json`은 백엔드 계약(커밋 `990bd50`)의 사본이므로 계약이 바뀌면 함께 바꿉니다.
