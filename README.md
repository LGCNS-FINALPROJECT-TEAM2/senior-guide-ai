# senior-guide-ai
시니어 화면 안내 도우미 · AI 판단. 사용자 목표·현재 단계·버튼 후보를 받아 다음 버튼 ID 또는 판단 보류를 반환합니다.

## PR 전 C2 계약 검사

백엔드 저장소의 C2 계약과 예시를 가져와 Python 3.12로 검사합니다. 합성 예시만 사용하며 모델 API 키나 서비스 실행은 필요 없습니다. AI-02의 해석 규칙은 AI 저장소의 `docs/AI-02_요청해석_입출력명세_v1.3.md`에서 관리합니다.

현재 확인 기준은 백엔드 PR #9의 검토 커밋 `22d83ff72fc4a4d6dbe7e97bb1e8ee26519f6fde`입니다. PR #9 승인 후 승인된 버전·커밋으로 아래 기준을 갱신합니다. 계약·예시·검사 스크립트는 같은 커밋에서 가져옵니다.

AI 저장소 루트에서 실행합니다. 아래는 PowerShell 예시이며, 백엔드 복제본이 있으면 clone을 생략하고 경로를 맞춥니다.

```powershell
git clone https://github.com/LGCNS-FINALPROJECT-TEAM2/senior-guide-backend.git ../senior-guide-backend
git -C ../senior-guide-backend fetch origin refs/pull/9/head
git -C ../senior-guide-backend switch --detach 22d83ff72fc4a4d6dbe7e97bb1e8ee26519f6fde

python -m venv .venv
.\.venv\Scripts\python.exe -m pip install pyyaml jsonschema
.\.venv\Scripts\python.exe tools/check_c2.py ../senior-guide-backend
```

macOS·Linux에서는 가상 환경의 Python 경로로 `.venv/bin/python`을 사용합니다. 검사가 실패하면 스크립트가 0이 아닌 종료 코드를 반환합니다. 먼저 실패한 예시 파일명과 스키마 또는 의미 검사 메시지를 확인합니다.

| 검사 | 기대 결과 |
|---|---|
| C2 스키마와 코레일·목록 예시 | 정상·실패 응답이 지정된 형태를 따르고, 의도적으로 틀린 예시는 거절됨 |
| 요청·응답의 의미 검사 | 화면 후보에 없는 버튼 번호와 잘못된 slot 변경은 거절되고, 정상적인 항목별 추가·삭제는 통과 |
| 의미 검사 단위 테스트 | 목록 전체 교체와 모순된 중복 변경을 거절 |

## AI 서비스 구현 후 추가할 검사

서비스에 모의 모델을 연결해 아래 동작을 검증합니다. 사용할 테스트 실행 명령은 서비스와 함께 README에 추가합니다.

| 입력과 조건 | 기대 결과 |
|---|---|
| 필수 헤더 누락 또는 단계와 맞지 않는 입력 | HTTP 400 `BAD_REQUEST`, 모델 호출 0회 |
| 모의 모델이 `ready`에서 `confirm`을 누락 | HTTP 502 `SCHEMA_INVALID`, 모델 호출 1회 |
| 정상 응답, 모델 호출 전 과부하, 사용량 미확인 | 호출별 `meta` 반환. 토큰 미사용은 0, 미확인은 `null` |
| 모델 시간 초과 또는 AI 서비스 내부 예외 | 각각 HTTP 504 `MODEL_TIMEOUT`, HTTP 500 `INTERNAL_ERROR` |

Spring과 모의 AI를 연결하는 시험은 백엔드에서 진행합니다. 정상 즉시 응답, 8초에 WAIT를 반환하고 15초 전에 완료되는 응답, 15초까지 미완료인 응답, 즉시 `AI_BUSY`를 각각 확인합니다. `fail01-pick-timeout`과 `fail06-pick-busy`는 실패 응답의 기준으로 사용합니다. 지연 중 재조회에서는 AI 호출 횟수와 늦은 응답의 폐기 여부도 확인합니다.

실제 모델 정확도와 지연은 별도 평가에서 확인합니다. PR에 기준 계약 커밋, 실행 명령과 결과, 실제 모델이나 Spring에서 확인할 항목을 남깁니다. 현재 공통 CI의 필수 검사는 저장소의 하네스 설정을 따릅니다.
