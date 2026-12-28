# /analyze 입출력과 C2 차이 목록 (WBS 4.3.1.1)

## 12/28 재대조

PR #28의 구현 기준은 AI PR #16 `f104321`이다. **현재 백엔드 `main`의 C2 0.6.8과 차이는 4건**이다. 백엔드 PR #41의 **C2 0.7.0 미병합 초안에는 변경 3건이 더 있어 총 7건**이다. 아래 1~6절은 12/22 검토 당시 기록이다.

- [AI PR #28 · 문서 기준 `08b8e9e`](https://github.com/LGCNS-FINALPROJECT-TEAM2/senior-guide-ai/pull/28)
- [백엔드 `main` · C2 0.6.8 `7601052`](https://github.com/LGCNS-FINALPROJECT-TEAM2/senior-guide-backend/blob/7601052/contracts/c2-server-ai.openapi.yaml)
- [백엔드 PR #41 · C2 0.7.0 초안 `f10b707`](https://github.com/LGCNS-FINALPROJECT-TEAM2/senior-guide-backend/blob/f10b70731c58e6b6aa357c61da3581df33014f13/contracts/c2-server-ai.openapi.yaml) · [PR #41](https://github.com/LGCNS-FINALPROJECT-TEAM2/senior-guide-backend/pull/41)

### C2 0.6.8에 남은 차이 4건

`screen.w/h`와 `elements[].box` 좌표 기준은 현행 계약에 들어갔다. 구현은 `screen`이 있으면 사진 좌표에서 화면 좌표로 환산한다. `screen`이 생략될 때는 사진 좌표를 그대로 쓴다. 플랫폼이 사진을 축소했다면 화면 크기를 함께 넘기는지 연결 시험에서 확인한다.

| 항목 | PR #16 구현과 계약의 차이 | 플랫폼과 맞출 내용 |
|---|---|---|
| `external_ai` | `AnalyzeInput`에 필드가 없다. 공통 설명은 `false`를 받으면 `UNKNOWN`을 반환한다고 쓰지만 `AnalyzeOutput`에 `UNKNOWN`이 없다. 구현은 `false`에 400 `BAD_REQUEST`를 반환한다. | 동의 없이는 C2 호출을 막고 필드를 생략한다. 잘못 들어온 `false`는 모델 호출 없이 400으로 처리한다는 예외를 `/analyze` 설명에 명시하는 안을 제안한다. |
| `retry_hint` | `/analyze`는 `/pick`과 같은 재시도 규칙을 쓰지만 `AnalyzeInput`에 필드가 없고, 구현은 전달받아도 모델에 전달하지 않는다. | `SCHEMA_INVALID` 재시도에 힌트를 쓰면 요청 스키마와 AI 전달 경로에 함께 추가한다. 힌트에는 검증 경로와 기대 형식만 담는다. |
| `edges[].source` · `to` | C2 설명은 `source: ai`, `to` 비움이라고 쓰지만 응답 스키마와 구현에는 두 필드가 없다. | AI는 후보 `action` · `target`을 보내고 서버는 C3 Edge로 변환할 때 `source: ai`를 채우는 안을 제안한다. 도착 화면이 확인되면 `to`에 화면 키를 넣는다. |
| `AI_VISION_MODEL` 미설정 | 구현은 모델 호출 없이 `502 UPSTREAM_CONFIG`와 `upstream_status: null`을 반환한다. 계약 오류표에 내부 환경 변수 누락 사례가 빠져 있다. | 재시도 없이 운영 경보를 내는 현 동작과 `upstream_status: null`을 계약에 명시할지 확인한다. |

백엔드 `main`의 [C3 스키마](https://github.com/LGCNS-FINALPROJECT-TEAM2/senior-guide-backend/blob/7601052/contracts/c3-connectome.schema.json)도 확인했다. AI가 만드는 `target`의 `role` · `text` · `pick: only`는 `Selector`에서 허용한다. 발행하는 C3 Edge의 TAP에는 `selector`가 필요하고, `source`와 `to`도 필수다. `to`에는 화면 키가 들어가므로 도착 화면을 모르는 후보는 발행 전에 보류해야 한다.

### C2 0.7.0 초안에서 추가된 차이 3건

| 항목 | 초안과 PR #16 구현의 차이 | 반영 시 확인 기준 |
|---|---|---|
| `frame_sig` | 초안은 소문자 16진수 정확히 64자를 요구한다. AI 요청 스키마에는 최대 64자만 있다. | `a` 64자는 통과하고 63자, 대문자 또는 비16진수는 모델 호출 전에 400. |
| `image`의 추가 필드 | 초안은 `image` 객체를 `additionalProperties: false`로 닫는다. AI 요청 스키마는 객체 안의 추가 필드를 허용한다. | 가상 추가 필드가 들어오면 모델 호출 전에 400. 정상 JPEG·WebP 요청은 기존대로 처리. |
| `httpx.PoolTimeout` | 초안은 연결 풀에서 자리를 얻지 못하면 `503 AI_BUSY`를 요구한다. PR #16 오류 분기는 Anthropic `APITimeoutError`의 원인이 `PoolTimeout`일 때 `504 MODEL_TIMEOUT`으로 처리한다. | `503 AI_BUSY`, `retryable: true`, `upstream_status: null`, 사용 토큰 0. 서버는 모델 재시도 횟수에 세지 않음. |

12/28 별도 사진 분석 계약 초안은 확인되지 않았다. 현재 확인한 플랫폼 자료는 백엔드 PR #41이다. 별도 초안이 공유되면 사진 전달 및 결과 저장 경계와 위 항목을 다시 대조한다. 실제 비전 모델 비교는 [4.7.3.1](https://team-workspace-phi.vercel.app/issues/TEAM-1053), 백엔드 연결 검증은 [4.7.3.4](https://team-workspace-phi.vercel.app/issues/TEAM-1056)에서 진행한다.

## 1. 12/22 대조 결론

main(C2 0.6.2)과 남은 차이는 5건이고, backend PR #30(C2 0.6.7, 미머지)과 남은 차이는 4건이다.
처음 대조한 PR #16 커밋 9fe5ae0에서는 각각 8건과 7건이었다. 커밋 f104321에서 2 · 5 · 8번을 고쳤다.
PR #30이 머지되면 1번이 해소되고, 3 · 4 · 6 · 7번은 플랫폼과 정해야 한다.

기준 파일은 아래와 같다.
1. 구현(PR #16): `ai05.py`, `main.py`, `prompts/c2-0.6.4.json`, `tests/test_ai05.py`
2. 계약 main: `tmp/ref/c2-main-0.6.2.yaml`
3. 계약 초안(PR #30, 미머지): `tmp/ref/c2-pr30-0.6.7.yaml`
4. 설계 참고: `tmp/ref/screen-design-v0.2.md` 9절

## 2. 다른 곳 목록

### 1. `screen.w/h` 입력 칸과 `box` 좌표 기준
1. 구분: 입력, 출력
2. 구현이 하는 것: `AnalyzeInput.screen`(`w`, `h`, 선택)을 받는다(`prompts/c2-0.6.4.json:332-345`). `screen`이 있으면 후보 `bounds`를 사진 픽셀로 바꿔 모델에 보내고(`ai05.py:67-70`, `ai05.py:75-81`), 모델 출력 `box`를 화면 좌표로 되돌린다(`ai05.py:93-99`). `screen`이 없으면 사진 좌표를 그대로 쓴다(`ai05.py:70`, `tests/test_ai05.py:82-85`). 모의 실행으로 `screen` 제거 시 `[500, 0, 540, 40]` 유지 확인.
3. C2 0.6.2: `AnalyzeInput`에 `screen` 칸이 없다(`c2-main-0.6.2.yaml:575-616`). `AnalyzeOutput.elements[].box`에 사진 좌표인지 화면 좌표인지 적혀 있지 않다(`c2-main-0.6.2.yaml:638-643`).
4. C2 0.6.7: `AnalyzeInput.screen` 칸이 있다(`c2-pr30-0.6.7.yaml:611-617`). `AnalyzeOutput.elements[].box`는 `candidates[].bounds`와 같은 화면 좌표라고 적혀 있다(`c2-pr30-0.6.7.yaml:656-661`).
5. PR #30 머지 시 해소: 해소됨.
6. AI 쪽 의견: 계약 유지(PR #30 머지). 코드 수정 불필요.
7. 플랫폼에 물을 것: 없음. PR #30 머지 일정만 확인.

### 2. 모르는 최상위 칸을 400 `BAD_REQUEST`로 거절 (f104321에서 해소)
1. 구분: 입력, 오류
2. 구현이 하는 것: 9fe5ae0은 모르는 최상위 칸이 하나라도 있으면 400 `BAD_REQUEST`를 돌려줬다. f104321부터 무시하고 모델에도 보내지 않는다(`tests/test_timeout.py`의 `test_analyze_ignores_unknown_top_level_fields`). 목표 · 사용자 정보 같은 금지 키 9개(`ai05.py:19`)는 계속 400이다.
3. C2 0.6.2: 공통 규칙에 `모르는 칸`은 `받는 쪽은 모르는 칸을 무시해요`라고 되어 있다(`c2-main-0.6.2.yaml:18`).
4. C2 0.6.7: 같다(`c2-pr30-0.6.7.yaml:18`).
5. PR #30 머지 시 해소: 해소 안 됨.
6. AI 쪽 의견: 코드를 공통 규칙에 맞췄다.
7. 플랫폼에 물을 것: 없음.

### 3. `external_ai` 처리
1. 구분: 입력, 오류
2. 구현이 하는 것: `prompts/c2-0.6.4.json:273-377`에는 `external_ai`가 없다. `main.py:263-264`는 값이 `true`가 아니면(`false` 등) 400 `BAD_REQUEST`를 돌려준다. 모의 실행으로 `true`는 200, `false`는 400 확인.
3. C2 0.6.2: `AnalyzeInput`에 `external_ai`가 없다(`c2-main-0.6.2.yaml:575-616`). 공통 규칙에는 `/analyze는 사진이 없어 이때 오지 않음`이라고 되어 있다(`c2-main-0.6.2.yaml:23`).
4. C2 0.6.7: `AnalyzeInput`에 `external_ai`가 없다(`c2-pr30-0.6.7.yaml:586-634`). 공통 규칙에는 `서버는 false를 보내지 않음` 및 `false를 받으면 지금처럼 모델 없이 UNKNOWN(모양 그대로)`라고 되어 있다(`c2-pr30-0.6.7.yaml:23`). `AnalyzeOutput`에는 `UNKNOWN`이 없다(`c2-pr30-0.6.7.yaml:635-690`).
5. PR #30 머지 시 해소: 해소 안 됨.
6. AI 쪽 의견: 계약 수정. `/analyze`는 `external_ai: false`일 때 400 `BAD_REQUEST`로 고정하고, `AnalyzeInput` 스키마에 칸 포함 여부를 맞춘다.
7. 플랫폼에 물을 것: 서버가 `/analyze`에 `external_ai` 칸을 보내는지, `false`가 오면 400으로 볼지.

### 4. `retry_hint` 처리
1. 구분: 입력, 오류
2. 구현이 하는 것: `prompts/c2-0.6.4.json:273-377`에 `retry_hint`가 없다. 9fe5ae0은 `retry_hint`를 보내면 400으로 거절했고, f104321부터 무시한다. `ai05.py:73-90`은 `retry_hint`를 모델에 넘기지 않는다.
3. C2 0.6.2: 설명에 `SCHEMA_INVALID 뒤 다시 할 때만 retry_hint를 넣어요`라고 되어 있고(`c2-main-0.6.2.yaml:47`), `/analyze` 재시도 규칙은 `/pick`과 같다고 되어 있다(`c2-main-0.6.2.yaml:161`). 그러나 `AnalyzeInput` 스키마에는 `retry_hint`가 없다(`c2-main-0.6.2.yaml:575-616`). `IntentInput`(`c2-main-0.6.2.yaml:359`)과 `PickInput`(`c2-main-0.6.2.yaml:493`)에는 있다.
4. C2 0.6.7: 같다(`c2-pr30-0.6.7.yaml:47`, `c2-pr30-0.6.7.yaml:161`, `c2-pr30-0.6.7.yaml:586-634`).
5. PR #30 머지 시 해소: 해소 안 됨.
6. AI 쪽 의견: 계약과 코드 둘 다 맞춤. `AnalyzeInput`에도 `retry_hint`를 넣을지 정하고, 안 넣으면 설명을 고친다. 400 거절은 2번 수정으로 없어졌다. `retry_hint`를 쓰기로 하면 `ai05.py:73-90`에 전달을 더한다.
7. 플랫폼에 물을 것: 서버가 `/analyze`의 `SCHEMA_INVALID` 재시도 때 `retry_hint`를 보내는지.

### 5. 호출 전 시간 부족 시 504 `MODEL_TIMEOUT`의 `retryable` 값 (f104321에서 해소)
1. 구분: 오류
2. 구현이 하는 것: 9fe5ae0은 `remaining <= 0`이면 504를 `retryable: true`로 돌려줬다. f104321부터 `retryable: false`다(`main.py:291-293`, `tests/test_timeout.py`의 `test_screen_pre_call_timeout_not_retryable`). `/pick`과 `/analyze` 둘 다 `screen_request`를 써서 같은 동작이다(`main.py:248-252`, `main.py:320-327`).
3. C2 0.6.2: 실패 코드표에 504 `MODEL_TIMEOUT`의 `retryable`은 `false`다(`c2-main-0.6.2.yaml:61`).
4. C2 0.6.7: 같다(`c2-pr30-0.6.7.yaml:61`).
5. PR #30 머지 시 해소: 해소 안 됨.
6. AI 쪽 의견: 코드를 계약에 맞췄다.
7. 플랫폼에 물을 것: 없음.

### 6. `edges`의 `source` 칸(`to` 포함)
1. 구분: 출력
2. 구현이 하는 것: `edges` 항목에 `action`과 `target`만 넣는다(`ai05.py:154`). `source`, `to`, `label`은 넣지 않는다.
3. C2 0.6.2: 설명은 `to 비움, source ai`라고 적혀 있다(`c2-main-0.6.2.yaml:162`, `c2-main-0.6.2.yaml:656`). 스키마 `properties`에는 `action`, `target`, `label`만 있고 `source`와 `to`는 없다(`c2-main-0.6.2.yaml:658-663`).
4. C2 0.6.7: 같다(`c2-pr30-0.6.7.yaml:162`, `c2-pr30-0.6.7.yaml:674`, `c2-pr30-0.6.7.yaml:676-681`).
5. PR #30 머지 시 해소: 해소 안 됨.
6. AI 쪽 의견: 계약 설명 수정. 구현은 스키마를 따른다. `source: "ai"`와 `to: null`은 서버가 학습 캐시나 C3로 옮길 때 붙이는 것이 맞다.
7. 플랫폼에 물을 것: `AnalyzeOutput.edges[]`에 `source`와 `to`를 AI가 넣어야 하는지, 서버가 붙이는지.

### 7. `AI_VISION_MODEL` 미설정 시 502 `UPSTREAM_CONFIG`
1. 구분: 오류
2. 구현이 하는 것: 환경 변수 `AI_VISION_MODEL`이 비어 있으면 `502 UPSTREAM_CONFIG`(`retryable: false`, `upstream_status: null`, `meta.model: "none"`)를 돌려준다(`main.py:278-279`). 모의 실행으로 확인.
3. C2 0.6.2: `UPSTREAM_CONFIG` 뜻은 `모델 API 400 · 401 · 403 · 404 · 비용 한도`다(`c2-main-0.6.2.yaml:68`).
4. C2 0.6.7: 같다(`c2-pr30-0.6.7.yaml:68`).
5. PR #30 머지 시 해소: 해소 안 됨.
6. AI 쪽 의견: 계약 설명 수정 또는 유지. 내부 설정 누락도 재시도 불가 운영 경보라는 뜻은 같다.
7. 플랫폼에 물을 것: `upstream_status: null`인 `UPSTREAM_CONFIG`를 서버 경보 처리가 정상으로 받는지.

### 8. 호출 후 시간 초과 검사 없음 (f104321에서 해소)
1. 구분: 오류
2. 구현이 하는 것: 9fe5ae0의 `screen_request`에는 모델 호출이 끝난 뒤의 시간 검사가 없었다. f104321부터 요청을 받은 뒤 전체 시간이 `X-Timeout-Ms`를 넘으면 504를 돌려준다(`main.py:302-303`, `tests/test_timeout.py`의 `test_screen_late_answer_is_model_timeout`). `/pick`에도 적용된다.
3. C2 0.6.2: `X-Timeout-Ms`를 넘으면 504 `MODEL_TIMEOUT`이다(`c2-main-0.6.2.yaml:35`, `c2-main-0.6.2.yaml:216`).
4. C2 0.6.7: 같다(`c2-pr30-0.6.7.yaml:35`, `c2-pr30-0.6.7.yaml:216`).
5. PR #30 머지 시 해소: 해소 안 됨.
6. AI 쪽 의견: 코드를 계약에 맞췄다.
7. 플랫폼에 물을 것: 없음.

## 3. 후보 중 계약 차이가 아닌 항목과 설계 차이

1. `edges`의 `rid` 선택자: C2 0.6.2(`c2-main-0.6.2.yaml:662`)와 C2 0.6.7(`c2-pr30-0.6.7.yaml:680`) 모두 `target`을 `C3 선택자 모양`으로만 열어 두었고 `rid` 사용을 요구하지 않는다. 설계도 `rid`를 넣지 않는다고 적었고(`screen-design-v0.2.md:401`), 구현도 넣지 않는다(`ai05.py:154`). C3 선택자 원본 파일이 참고 폴더에 없어 C3와의 일치는 확인 못 함.
2. `edges`의 직접 고르는 화면(`pick_by_user: true`): C2 0.6.2와 C2 0.6.7에는 금지 범위가 없다. 구현은 `pick_by_user`가 `true`면 고정 틀 버튼까지 포함한 모든 `edges`를 비운다(`ai05.py:144`). 모의 실행으로 `[]` 확인. 설계는 내용 칸만 버린다고 적었다(`screen-design-v0.2.md:403`). 계약 차이는 아니나 설계보다 엄격하다.
3. 후보에 없는 `idx` 처리: C2에는 규칙이 없다. 구현은 조용히 버린다(`ai05.py:122-123`). 설계는 버리고 `unsure`에 남긴다고 적었다(`screen-design-v0.2.md:396`).
4. `unsure`의 `idx: null` 부작용(f104321에서 고침): 9fe5ae0은 `unsure`에 `idx: null`이 하나라도 있으면 `None in uncertain`이 참이 되어 사진 전용 요소(`idx: null`)의 `label`이 `""`, `does`가 `None`, `frame`이 `False`로 지워졌다. 지금은 번호가 있는 `unsure`만 그 요소를 지운다(`ai05.py:118`).

## 4. WBS 옛 형식 차이 확인

WBS가 말한 옛 형식(`{id, name, role}` + 판단 보류)은 PR #16에서 C2 형식(`label`, `does`, `risk`, `unsure`)으로 맞춰졌다.
1. `ai05.py:25-34` 모델 스키마는 `screen.risk`, `elements[].{idx, box, label, role, region, frame, does, goes_to_step, danger}`, `unsure[].{idx, why}`를 쓴다.
2. `prompts/c2-0.6.4.json:379-527` `AnalyzeOutput`도 같은 C2 형식이다.
3. `tests/test_ai05.py:20-28` 시험 입력도 같은 C2 형식이다.
4. `{id, name, role}` 형식은 구현과 시험 어디에도 쓰이지 않는다(`screen-design-v0.2.md:386`).

## 5. 확인하지 못한 것

1. 플랫폼 12/28 사진 분석 계약 초안: 아직 없다.
2. 실제 비전 모델 시험: 아직 하지 않았다(1/11 4.7.3.1 예정).
3. C3 선택자 원본 스키마: `tmp/ref` 폴더에 없어 `edges[].target`의 세부 형식(`rid`, `source`, `to`)은 확인 못 함.
4. `tmp/venv`에 PyYAML이 없어 YAML 파일은 텍스트 읽기와 줄 대조로 확인함.

## 6. 확인 방법 구분

1. 9fe5ae0에서 직접 실행해 확인한 것(`..\tmp\venv\Scripts\python`, 모델 흉내, 실제 호출 없음): `tests.test_ai05` 10건 통과, `main.screen_request` 모의 호출(모르는 키 `extra`, `retry_hint`, `external_ai: false/true`, 호출 전 504 `MODEL_TIMEOUT`, `AI_VISION_MODEL` 미설정 502 `UPSTREAM_CONFIG`), `ai05.finish` 모의 호출(`pick_by_user: true`의 `edges`, `unsure` `idx: null` 부작용, `screen` 없을 때 `box` 유지).
2. 읽기만 한 것: `c2-main-0.6.2.yaml`, `c2-pr30-0.6.7.yaml`, `screen-design-v0.2.md` 9절, `prompts/c2-0.6.4.json`, `ai02.py:1-65`, `main.py`의 `/intent` 및 오류 함수.
