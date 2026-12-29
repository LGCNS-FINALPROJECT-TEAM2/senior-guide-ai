# /analyze 입출력과 C2 차이 목록 (WBS 4.3.1.1)

**남은 차이 10건** (2026-12-29 기준)

- AI 코드를 계약에 맞출 것 3건: 1 · 2 · 3번
- 플랫폼과 정할 것 7건: 4 ~ 10번. 모두 미정
- 12/28 목록의 7건은 그대로 남아 있고, 이번에 3건(8 · 9 · 10번)을 새로 찾았다

| 기준 | 버전 | 커밋 |
|---|---|---|
| 계약 C2 | 0.7.0 | 백엔드 `main` [`a9d8e86`](https://github.com/LGCNS-FINALPROJECT-TEAM2/senior-guide-backend/blob/a9d8e86/contracts/c2-server-ai.openapi.yaml). C2는 PR #41 병합 커밋 `70fcab9`에서 마지막으로 바뀌었다 |
| 구현 | AI PR #16 | [`343cb63`](https://github.com/LGCNS-FINALPROJECT-TEAM2/senior-guide-ai/tree/343cb63) |

아래에서 `C2:줄`은 `contracts/c2-server-ai.openapi.yaml`, `C3:줄`은 `contracts/c3-connectome.schema.json`, `C4:줄`은 `contracts/c4-common.yaml`이다. `스키마 사본`은 AI 저장소의 `prompts/c2-0.6.4.json`이다. 줄 번호는 위 커밋 기준이다.

C2의 주인은 플랫폼(김우석)과 AI(박준우) 공동이고 승인은 박준우다(C2:9). 「정할 사람」은 이 줄을 따랐다.

## 1. AI 코드를 계약에 맞출 것 (3건)

계약이 분명해서 플랫폼과 새로 정할 내용은 없다. 코드 수정은 제안이며 이 PR에서는 하지 않는다.

### 1번. `frame_sig` 형식 검사가 없음

- 계약: 소문자 16진수 64자 `^[0-9a-f]{64}$` (C2:670, C4:36)
- 구현: 최대 64자만 검사한다 (스키마 사본:303-306)
- 확인: 63자, 대문자 64자, 16진수가 아닌 64자가 모두 200이고 모델을 1번 불렀다. 65자는 400이다
- 영향: 틀린 서명으로 온 요청에 모델 비용을 쓰고, 서버의 학습 캐시 키 오류를 AI가 걸러 내지 못한다
- 고칠 쪽: AI. 스키마 사본에 `pattern`을 넣는다. `tests/test_ai05.py:14`의 시험값 `f1`도 64자로 바꿔야 한다
- 정할 사람: 박준우 (고치는 시점 미정)

### 2번. `image` 안의 모르는 칸을 받음

- 계약: `additionalProperties: false`. 개인정보 칸이라 모르는 칸은 400 (C2:675, C4:20)
- 구현: `image` 객체에 이 제한이 없다 (스키마 사본:307-331)
- 확인: `image.extra`를 넣은 요청이 200이고 모델을 1번 불렀다
- 영향: 모르는 칸은 모델에 보내지 않는다(`ai05.py:90-91`). 서버가 개인정보를 잘못 실어도 400으로 알리지 못한다
- 고칠 쪽: AI. 스키마 사본에 `additionalProperties: false`를 넣는다
- 정할 사람: 박준우 (고치는 시점 미정)

### 3번. 연결 자리가 없을 때(`PoolTimeout`) 오류 코드가 다름

- 계약: 503 `AI_BUSY`, `retryable: true`, 토큰 0, `upstream_status: null` (C2:71, C2:74, C4:195)
- 구현: 504 `MODEL_TIMEOUT`, `retryable: false`, 토큰 `null` (`main.py:193-194`, `main.py:370-372`)
- 확인: 모의 `PoolTimeout`에서 위 값이 나왔다
- 영향: 서버가 자리를 다시 잡지 않고 최종 실패로 처리한다
- 고칠 쪽: AI. [AI PR #49](https://github.com/LGCNS-FINALPROJECT-TEAM2/senior-guide-ai/pull/49)(`398fadf`, 열림)에 수정이 있다. #16과 임시로 합치니 충돌이 없었고 `/analyze`도 503 `AI_BUSY`, 토큰 0이 나왔다
- 정할 사람: 박준우 (#49 리뷰와 병합 시점 미정)

## 2. 플랫폼과 정할 것 (7건)

### 4번. `external_ai: false`를 받았을 때의 응답

- 계약: 서버는 `false`를 보내지 않는다. 받으면 모델 없이 `UNKNOWN`을 준다 (C2:23). `AnalyzeInput`에는 이 칸이 없고(C2:656-705), `AnalyzeOutput`에는 `UNKNOWN`을 담을 곳이 없다(C2:706-761)
- 구현: `true`가 아니면 400 `BAD_REQUEST` (`main.py:319-320`)
- 확인: `false`는 400이고 모델을 부르지 않았다. `true`는 200이다
- 영향: 정상 경로에서는 오지 않는다. 서버 오류로 왔을 때의 응답이 계약과 다르다
- 고칠 쪽: 플랫폼(계약 설명). 제안은 「`/analyze`는 400」을 C2:23에 적는 것이다
- 정할 사람: 김우석 · 박준우. 미정

### 5번. `SCHEMA_INVALID` 뒤 다시 할 때의 `retry_hint`

- 계약: 다시 할 때 `retry_hint`를 넣고(C2:48, C2:67, C4:191), `/analyze`의 다시 하기 규칙은 `/pick`과 같다(C2:163). `AnalyzeInput`에는 칸이 없다(C2:656-705). `PickInput`에는 있다(C2:552)
- 구현: 받아도 무시하고 모델에 보내지 않는다 (`ai05.py:76-93`). 오류 글에도 틀린 경로를 적지 않는다 (`main.py:396-397`)
- 확인: `retry_hint`를 넣으면 200이고, 모델 요청에는 들어가지 않았다
- 영향: 다시 해도 모델은 첫 호출과 같은 입력을 받는다
- 고칠 쪽: 쓰기로 하면 플랫폼(칸 추가)과 AI(모델 전달, 오류 글에 경로). 안 쓰기로 하면 플랫폼(C2:163 설명)
- 정할 사람: 김우석 · 박준우. 미정

### 6번. `edges[]`의 `source` · `to`를 채울 쪽

- 계약: 설명은 「`to` 비움, `source: ai`」다(C2:164, C2:745). 같은 응답의 칸 목록에는 `action` · `target` · `label`만 있다(C2:748-752). C3 Edge는 `to`와 `source`가 필수다(C3:121)
- 구현: `action`과 `target`만 보낸다 (`ai05.py:166`)
- 영향: 서버가 AI 응답에서 `source`를 읽으려 하면 값이 없다. 스키마 검사는 통과한다
- 고칠 쪽: 플랫폼(계약 설명과 저장 코드). 제안은 서버가 C3로 바꿀 때 `source: ai`를 붙이고, 도착 화면을 확인한 뒤 `to`를 채우는 것이다
- 정할 사람: 김우석 · 박준우. 미정

### 7번. `AI_VISION_MODEL`이 비어 있을 때의 오류

- 계약: `UPSTREAM_CONFIG`의 뜻은 모델 API 400 · 401 · 403 · 404와 비용 한도다 (C2:69)
- 구현: 모델을 부르기 전에 502 `UPSTREAM_CONFIG`, `upstream_status: null`, `meta.model: "none"`을 준다 (`main.py:352-353`)
- 확인: 위 값이 나왔고 토큰은 0이다
- 영향: 「다시 안 함, 운영 경보」라는 서버 처리는 맞다. 경보에서 모델 API 거절과 AI 설정 누락을 `upstream_status`로만 구분한다
- 고칠 쪽: 플랫폼(계약 설명). 제안은 C2:69에 「AI 서비스의 모델 설정 누락, `upstream_status: null`」을 더하는 것이다
- 정할 사람: 김우석 · 박준우. 미정

### 8번. 계약 예시의 `edges[].target`이 C3 선택자와 다름 (새로 찾음)

- 계약: `target`은 C3 선택자 모양이다(C2:751). 예시 [`v040-ai/ok01-analyze.response.json`](https://github.com/LGCNS-FINALPROJECT-TEAM2/senior-guide-backend/blob/a9d8e86/contracts/examples/v040-ai/ok01-analyze.response.json)은 `{"rid": "com.korail.talk:id/btn_done"}`을 쓴다. C3 선택자에는 `rid`가 없고 모르는 칸을 막는다(C3:104-118)
- 구현: `{"role", "text", "pick": "only"}`를 보낸다 (`ai05.py:166`)
- 확인: 예시의 `target`은 C3 `Selector` 검사에서 실패하고, 구현의 `target`은 통과한다
- 영향: 서버를 예시에 맞춰 만들면 AI가 주는 값을 읽지 못하고, 예시 모양은 C3로 발행하지 못한다
- 함께 볼 것: 이 예시는 `pick_by_user: true`인데 `edges`가 1개다. 구현은 `pick_by_user: true`면 `edges`를 비운다(`ai05.py:155`). 계약에 이 경우의 규칙은 없다
- 고칠 쪽: 플랫폼(예시). `rid`를 꼭 써야 하면 C3부터 바꿔야 한다
- 정할 사람: 김우석 · 박준우. 미정

### 9번. 계약 스키마는 통과하지만 AI가 400으로 거절하는 요청 (새로 찾음)

- 계약: 모르는 칸은 무시한다(C2:18). 사용자 말 · 목표 · 사용자 번호는 넣지 않는다(C2:161). 넣었을 때의 응답은 본문에 없고, 예시 `bad02-analyze-with-goal`을 엄격 모드에서만 틀린 것으로 둔다. 아래 나머지 두 경우의 규칙도 없다
- 구현과 확인: 세 경우 모두 400이고 모델을 부르지 않았다
  - 최상위 칸 이름이 `text`, `goal`, `user_id`, `user`, `phone`, `account`, `device`, `history`, `slots` 중 하나 (`ai05.py:19`, `ai05.py:55-57`)
  - `candidates[].idx`가 겹침 (`main.py:314-315`)
  - `image.data`가 base64가 아니거나 파일 머리글이 `format`과 다름 (`ai05.py:61-67`)
- 영향: 서버가 `device` 같은 칸을 나중에 더하면 무시되지 않고 400이 된다
- 고칠 쪽: 플랫폼(계약 설명). 제안은 개인정보를 막는 현재 동작을 유지하고 세 경우를 400으로 적는 것이다
- 정할 사람: 김우석 · 박준우. 미정

### 10번. `screen`이 없을 때 `elements[].box`의 좌표 (새로 찾음)

- 계약: `screen`은 선택이고 C1에 값이 없으면 뺀다(C2:684). `box`는 늘 화면 좌표이고 사진 좌표가 아니다(C2:729)
- 구현: `screen`이 없으면 사진 좌표를 그대로 돌려준다 (`ai05.py:70-73`, `tests/test_ai05.py:82-85`)
- 확인: `screen`을 뺀 요청에서 `[500, 0, 540, 40]`이 그대로 나왔다
- 영향: 사진을 줄여 보냈다면 사진에서만 보이는 칸의 위치가 어긋난다. 모델에 주는 후보 `bounds`도 사진과 맞지 않는다. 사진을 줄이지 않았다면 두 좌표가 같다
- 고칠 쪽: 미정. 제안은 줄인 사진을 보낼 때 `screen`을 필수로 하는 것이다(플랫폼 계약)
- 정할 사람: 김우석 · 박준우. 미정. 앱이 화면 크기를 늘 보내는지는 송석주 확인 필요

## 3. 해소된 것

| 항목 | 해소된 곳 |
|---|---|
| `screen.w/h` 입력 칸과 `box`의 화면 좌표 환산 | 계약에 들어갔다(C2:682-688, C2:729). `screen`이 있을 때 구현과 같다. 없을 때는 10번 |
| 이름을 모르는 최상위 칸을 모두 400으로 거절 | AI `f104321`. 이름을 정해 둔 9개는 9번 |
| 호출 전 시간 부족의 `retryable` | AI `f104321`. 504, `false` |
| 모델 답이 `X-Timeout-Ms`를 넘긴 경우 | AI `f104321`. 504 |
| 옛 형식 `{id, name, role}` + 판단 보류 | PR #16에서 C2 형식으로 바꿨다 |

12/28 목록의 7건 가운데 해소된 것은 없다. 백엔드 PR #41이 병합되면서 1 · 2 · 3번은 초안과의 차이에서 현행 계약과의 차이로 바뀌었다.

## 4. 같은 것으로 확인한 범위

- `AnalyzeInput`, `AnalyzeOutput`, `Candidate`, `Meta`의 필수 칸, 타입, `null` 허용, 값 목록, 길이와 개수 제한을 스크립트로 칸마다 비교했다. 설명 글을 빼면 다른 곳은 1 · 2번의 두 칸뿐이다
- 계약 0.7.0에서 더한 `Candidate.is_popup`은 스키마 사본에도 있다. 구현은 이 값을 모델에 보내지 않는다(`ai05.py:20`). 계약은 보내라고 요구하지 않아 차이로 세지 않았다
- 계약 예시 `ok01-analyze.request.json`을 넣은 모의 호출은 200이고, 응답은 `AnalyzeOutput`을 통과했다
- 헤더 5개의 필수 여부와 `X-Attempt` 1 ~ 5, `X-Timeout-Ms` 1 ~ 15000은 같다(C2:189-219, `main.py:91-96`)
- 오류 코드 11개의 HTTP 숫자와 `retryable`을 대조했다. 다른 것은 3번이고, 뜻이 넓은 것은 7번이다(C2:60-72, `main.py:138-209`)

## 5. 확인하지 못한 것

- **플랫폼 사진 분석 계약 초안(12/28)**: 찾지 못했다. 미확인으로 둔다
  - 12/22 디스코드 플랫폼 채널에서 김우진이 「12/28에는 사진 분석 계약 초안 준비만 유지」라고 적었다. 그 뒤 초안을 올린 글은 찾지 못했다
  - 백엔드: 12/20 이후 PR 목록, `analyze` · 「사진 분석」 PR 검색, PR #41 댓글, 원격 브랜치의 C2 변경
  - 워크스페이스: 「사진 분석」 · 「analyze」 · 「계약 초안」 검색, PLT-44, 5.10 아래 업무, 회의록 목록. API 명세(D-05)의 `/analyze`는 C2 0.6.2 기준이다
  - 디스코드: 플랫폼 · AI 채널 최근 100개, 앱 60개, 필기방 15개
  - 관련 플랫폼 업무 5.10.1.1(1/5)과 5.10.2.1(1/12)은 할 일 상태다
- 백엔드 `main`의 Java 코드에는 `/analyze`를 부르는 곳이 없다. 서버가 실제로 보내는 값은 [4.7.3.4](https://team-workspace-phi.vercel.app/issues/TEAM-1056)(1/13)에서 확인한다
- 실제 비전 모델은 부르지 않았다. [4.7.3.1](https://team-workspace-phi.vercel.app/issues/TEAM-1053)(1/11)에서 확인한다

## 6. 확인 방법

- `343cb63`과 백엔드 `a9d8e86`을 새 폴더에 받고 `requirements.txt` 버전으로 실행했다. 모델 응답은 모두 가짜다
- 단위 시험: `tests.test_ai05` 12건, `tests.test_timeout` 8건, `tests.test_screen` 42건 통과
- 각 항목의 「확인」은 계약 예시 요청을 한 칸씩 바꿔 `main.screen_request`에 넣은 결과다. 6번은 코드와 계약을 읽어 확인했다
- 12/22와 12/28 대조 기록은 [`0b17538`의 이 파일](https://github.com/LGCNS-FINALPROJECT-TEAM2/senior-guide-ai/blob/0b17538/docs/analyze-c2-diff.md)에 있다
