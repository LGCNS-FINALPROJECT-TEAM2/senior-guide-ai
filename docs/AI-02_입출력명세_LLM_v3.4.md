# AI-02 요청 해석 · LLM 사용 부분 입출력 명세 v3.4

- 범위: AI 서비스가 모델(LLM)에 보내는 입력과 모델이 만드는 출력. 나머지 C2 필드는 [AI-02_입출력명세_코드_v3.4.md](AI-02_입출력명세_코드_v3.4.md)가 이 출력으로 만든다.
- 기준: `AI-02_요청해석_입출력명세_v1.31.md` 2장 · 3장. 규칙 번호는 v1.31 3장 규칙이다.
- 확정: 12/16 v3.4 시험으로 확정했다. 프롬프트 [AI-02_프롬프트_v3.4.md](AI-02_프롬프트_v3.4.md), 설정 `AI-02_설정_v3.0.json`, 시나리오 `AI-02_시나리오_v0.5.json`.
- v1.31과 다른 점: `unresolved`는 구현 보류로 뺐다. `change_target` · `out_of_scope.request` · `notices[].request`를 새로 둔다.

## 1. 입력

모델에는 시스템 프롬프트와 사용자 메시지 하나를 보낸다.

| 구분 | 내용 |
|---|---|
| 시스템 프롬프트 | `AI-02_프롬프트_v3.4.md`. `{{APP_TASKS}}` · `{{STEPS}}`는 PLT-12 설정으로 채운다(1.1) |
| 사용자 메시지 | 요청 입력 6개 키(`text` · `today` · `phase` · `goal` · `asked` · `step`)를 JSON 문자열 그대로 보낸다 |

- `retry_hint`와 요청 헤더(`X-Trace-Id` 등)는 모델에 보내지 않는다. `retry_hint` 전달 방식은 v3.4에서 시험하지 않았다.
- 입력 `goal.slots`는 객체(`{"menu": "김밥"}`) 그대로 보낸다. 출력 slots 형식(배열)과 다르다.

```json
{"text": "카톡으로 사진 보내 줘", "today": "2026-11-28", "phase": "idle", "goal": null, "asked": null, "step": null}
```

### 1.1 프롬프트 자리 채우기

| 자리 | 채우는 값 |
|---|---|
| `{{APP_TASKS}}` | 앱마다 `- 패키지 (별명)` 한 줄, 그 아래 할 일마다 `  - task: slot, slot?` 한 줄. slot이 없으면 `slot 없음`. `slot_values`에 설명이 있는 task는 줄 끝에 붙인다 |
| `{{STEPS}}` | `steps`를 `, `로 이은 값(`search, cart, consent, payment, done, other`) |

```text
- com.kakao.talk (카카오톡 · 카톡 · 노란 거)
  - send_message: recipient, message
  - send_photo: recipient
  ...
```

## 2. 출력

### 2.1 예시

모델 응답(구조화 출력) 그대로의 형식이다.

```json
{
  "kind": "new",
  "goal": {
    "package": "com.kakao.talk",
    "task": "send_photo",
    "slots": []
  },
  "change_target": null,
  "out_of_scope": null,
  "notices": []
}
```

slot이 있으면 `name` · `value` 배열로 오고, 목록 · 수량은 JSON 문자열이다.

```json
"slots": [{"name": "menu", "value": "[\"김밥\", \"떡볶이\"]"}, {"name": "quantity", "value": "[1, 2]"}]
```

### 2.2 필드

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `kind` | enum | O | `new` · `add` · `modify` · `cancel`. `add` · `modify`는 `phase=guiding`일 때만, `cancel`은 `clarifying` · `guiding`일 때만 쓴다(규칙 4). 범위 밖 요청은 `new`다 |
| `goal` | object \| null | O | 입력 `goal`과 이번 말을 합친 목표 전체. `kind=cancel`이거나 범위 밖이면 `null`. 진행 중 범위 밖이면 코드가 입력 `goal`을 되살린다 |
| `goal.package` | enum | O | 지원 앱 패키지 이름(PLT-12 `app_tasks`의 키) |
| `goal.task` | enum \| null | O | 할 일 ID. 앱은 알지만 할 일이 모호하면 `null`(코드가 `missing`에 `"task"`를 넣는다) |
| `goal.slots` | object[] | O | `{ "name", "value" }` 배열. 슬롯이 없으면 `[]` |
| `goal.slots[].name` | string | O | 고른 task의 slot 이름만 쓴다. 같은 name은 한 번만 쓴다 |
| `goal.slots[].value` | string | O | 모든 값은 문자열. 날짜는 `today` 기준 YYYY-MM-DD, 시간은 24시간 HH:MM, 수량 · 회차 · 별점 · 인원은 정수 문자열, 여러 메뉴 · 수량 · 받는 사람은 JSON 배열 문자열. `message` · `review`는 사용자 표현을 보존한다 |
| `change_target` | enum \| null | O | `kind=modify`에서 바꾸거나 빼려는 slot 이름. 새 값을 말했어도 넣는다(「시간 바꿔 줘」 · 「5시로 바꿔 줘」 → `"time"`). 그 밖에는 `null`. 값이 그대로면 코드가 되묻는다(규칙 12) |
| `out_of_scope` | object \| null | O | 지원하는 일이 하나도 없으면 `{ "reason", "request" }`, 범위 안이면 `null` |
| `out_of_scope.reason` | enum | O | 아래 2.3 |
| `out_of_scope.request` | string | O | 도울 수 없는 일의 짧은 명사구 요약(예: `"택시 부르기"`). 코드가 문구 템플릿에 넣는다. 원문 전체를 옮기지 않는다(규칙 6) |
| `notices` | object[] | O | 한 말에 일이 여럿일 때 처리하지 않은 나머지 일(규칙 13). 없으면 `[]` |
| `notices[].reason` | enum | O | 나머지가 지원하는 일이면 `one_at_a_time`, 아니면 2.3의 사유 |
| `notices[].request` | string | O | 처리하지 않은 일의 짧은 명사구 요약. 원문 전체를 옮기지 않는다 |

### 2.3 범위 밖 사유

겹치면 위에서부터 앞의 것을 고른다.

| reason | 조건 | 예 |
|---|---|---|
| `payment_or_auth` | 결제 · 송금 · 인증처럼 돈이나 본인 확인이 걸린 일을 해 달라는 요청. 결제 화면까지 가는 것 자체는 아니다 | 카톡 송금 |
| `device_setting` | 폰 설정 변경 | 화면 밝게, 글씨 크게 |
| `unsupported_app` | 지원하지 않는 앱을 말했거나, 앱 이름은 없어도 보통 특정 앱으로 하는 서비스(호출 · 동영상 등) | 택시 부르기, 유튜브 틀기 |
| `unsupported_task` | 지원 앱의 목록에 없는 일, 앱 조작이 아닌 정보 질문 | 날씨 묻기 |

- 길 찾기(S50)는 정답이 `unsupported_task`이지만 세 모델이 `unsupported_app`으로 내는 경우가 많다. 택시 기준과 겹치는 문제로 남겨 둔다(4장).

### 2.4 값 규칙

- 말하지 않았거나 입력 `goal`에 없는 값은 지어내지 않는다. 「미정」 · 「null」 같은 자리 채움 값도 넣지 않는다.
- 「그거」 · 「아까 그 사진」처럼 말에서 정할 수 없는 지시어는 slot에 넣지 않는다. 빠진 값으로 보고 코드가 되묻는다.
- 받는 사람 · 물건 · 품목처럼 말에 나온 값은 선택 slot이어도 넣는다.
- 맞는 slot이 없는 값은 다른 task의 slot을 빌려 쓰지 않고 넣지 않는다.
- 수량 · 단위는 물건 이름에 붙이지 않는다. `send_photo`의 사진 자체는 slot이 아니다.
- 덧붙이는 말은 기존 task를 유지하고 값을 더한다. `asked=task`이면 답으로 task를 정하고 slots에 `task`를 넣지 않는다.
- 앱 안에서 예매 · 주문을 취소해 달라는 요청은 `cancel`이 아니라 그 앱의 task다.

## 3. 구조화 출력 스키마

모든 키를 required로 두고 선택 값은 `null`을 허용하는 strict 스키마다. strict 모드는 키가 정해지지 않은 객체를 받지 않으므로 `slots`를 배열로 받는다. enum 목록은 PLT-12 설정에서 만든다.

```json
{
  "type": "object", "additionalProperties": false,
  "required": ["kind", "goal", "change_target", "out_of_scope", "notices"],
  "properties": {
    "kind": {"type": "string", "enum": ["new", "add", "modify", "cancel"]},
    "goal": {"anyOf": [{
      "type": "object", "additionalProperties": false,
      "required": ["package", "task", "slots"],
      "properties": {
        "package": {"type": "string", "enum": ["<app_tasks의 키>"]},
        "task": {"anyOf": [{"type": "string", "enum": ["<모든 task>"]}, {"type": "null"}]},
        "slots": {"type": "array", "items": {
          "type": "object", "additionalProperties": false, "required": ["name", "value"],
          "properties": {"name": {"type": "string"}, "value": {"type": "string"}}}}
      }}, {"type": "null"}]},
    "change_target": {"anyOf": [{"type": "string", "enum": ["<모든 slot>"]}, {"type": "null"}]},
    "out_of_scope": {"anyOf": [{
      "type": "object", "additionalProperties": false, "required": ["reason", "request"],
      "properties": {
        "reason": {"type": "string", "enum": ["unsupported_app", "unsupported_task", "payment_or_auth", "device_setting"]},
        "request": {"type": "string"}}}, {"type": "null"}]},
    "notices": {"type": "array", "items": {
      "type": "object", "additionalProperties": false, "required": ["reason", "request"],
      "properties": {
        "reason": {"type": "string", "enum": ["unsupported_app", "unsupported_task", "payment_or_auth", "device_setting", "one_at_a_time"]},
        "request": {"type": "string"}}}}
  }
}
```

- 설정 v3.0 기준 task 27개: `add_to_cart` · `add_to_list` · `book_ticket` · `buy_product` · `cancel_order` · `cancel_ticket` · `change_subtitle` · `change_ticket` · `check_ticket` · `order_food` · `play_content` · `read_messages` · `reorder` · `resume_watching` · `return_product` · `search_content` · `search_product` · `search_train` · `send_gift` · `send_message` · `send_photo` · `switch_profile` · `track_delivery` · `track_order` · `video_call` · `voice_call` · `write_review`
- 설정 v3.0 기준 slot 21개: `arrival` · `caption_or_dub` · `date` · `departure` · `episode` · `item` · `language` · `menu` · `message` · `on_or_off` · `passengers` · `product` · `profile` · `quantity` · `rating` · `recipient` · `review` · `sender` · `store` · `time` · `title`
- 스키마로 막을 수 없는 조건(task별 slot, `kind`와 `phase`, 취소 · 범위 밖의 `goal`)은 코드가 보정 · 검사한다(코드 명세 2장).

### 3.1 모델별 호출 설정

| 모델 | 구조화 출력 | 설정 |
|---|---|---|
| `claude-haiku-5-5` | `output_config.format` json_schema | `effort="low"`, `max_tokens=2048`. `stop_reason`이 `refusal` · `max_tokens`면 오류 |
| `gpt-6-luna` | Responses API `text.format` json_schema, `strict=true` | `reasoning.effort="none"` |
| `gemini-3.5-flash-lite` | `response_json_schema`, `response_mime_type="application/json"` | `temperature=0` |

## 4. 시험 결과 (12/16, 시나리오 70개 중 채점 65개 × 3회)

- 통과 기준: `kind` · `package` · `task` · `slots` · `change_target` · `out_of_scope.reason` · `notices[].reason` 7개가 모두 정답과 같으면 통과.

| 모델 | 통과율 | 조립 일치 | 형식 오류 | 지연 p50 / p95 (ms) | 토큰 입력 / 출력 |
|---|---|---|---|---|---|
| haiku-5.5 (재측정) | 95.4% | 97.4% | 0% | 877 / 2,454 | 5,100 / 150 |
| gpt-6-luna | 93.8% | 96.4% | 0% | 1,482 / 1,931 | 2,644 / 62 |
| gemini-3.5-flash-lite | 89.7% | 94.4% | 0% | 795 / 1,021 | 2,339 / 103 |

- 결과 파일: `AI-02_모델비교_v3.4_20261216_111011.xlsx`, `AI-02_모델비교_v3.4_haiku재측정_20261216_123809.xlsx`
- 남은 문제
  - S50 길 찾기 사유: 정답 `unsupported_task`와 프롬프트의 택시 기준(`unsupported_app`)이 겹친다. 정답 기준을 정해야 한다.
  - 프롬프트 예시 3 · 4가 S05 · S15와 구조가 같아 두 문항 점수는 할인해서 본다.
  - gemini는 S19에서 `task=null`을 내는 경우가 있다.
