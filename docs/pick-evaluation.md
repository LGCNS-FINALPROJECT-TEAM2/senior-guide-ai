# 버튼 판단 개발 평가 · 2026-12-19

**최종 9/10 일치, 잘못된 TAP 0/10.** 출발지를 눌러야 하는 화면에서 강조를 보류했다. 같은 개발 자료를 보고 규칙을 조정했기 때문에 이 결과로 실제 앱의 정확도를 예측할 수 없다.

## 방법

eval/pick_cases.json의 합성 10건(12/19 기준, 이후 추가분은 아래 「개발 셋 구성」)을 로컬 FastAPI 서버에 전송했다. 각 회차에 같은 정답을 사용했다. 결제 단계 1건은 코드에서 외부 전송을 막아 회차당 모델 호출 대상은 9건이다. 모델 설정은 claude-haiku-5-5, ai04-v0.1, effort low, thinking disabled다. 실행 명령은 `python eval/pick_eval.py --live`다.

행동, 버튼 번호, 진행 불가 사유가 모두 같아야 정답으로 셌다. 시간은 로컬 HTTP 요청부터 응답까지이며 외부 호출이 없는 결제 단계도 포함한다. 90백분위는 10건 중 9번째 값이다.

| 회차 | 변경 | 정답 | 잘못된 TAP | UNKNOWN | 중앙값 | 90백분위 |
|---|---|---:|---:|---:|---:|---:|
| 1 | 첫 평가 | 8/10 | 0 | 3 | 1430ms | 2359ms |
| 2 | 입력 순서와 동일 문구 구분 | 8/10 | 0 | 4 | 1492.5ms | 1812ms |
| 3 | 모호함과 서비스 진행 불가 구분 | 9/10 | 0 | 4 | 1406ms | 2015ms |

## 최종 결과

| 화면 | 정답 | 실제 | 최종 신뢰도 |
|---|---|---|---|
| 출발·도착 입력 전 | TAP 3 | UNKNOWN | 중간 |
| 광고 팝업 | TAP 1 | TAP 1 | 높음 |
| 대전과 서대전 구분 | TAP 2 | TAP 2 | 높음 |
| 열차 선택 | PICK_BY_USER | PICK_BY_USER | 중간 |
| 좌석 등급 선택 | PICK_BY_USER | PICK_BY_USER | 중간 |
| 결제 | UNKNOWN | UNKNOWN | 낮음, 모델 미호출 |
| 불러오는 중 | WAIT | WAIT | 높음 |
| 목표 역이 화면 밖 | SCROLL | SCROLL | 중간 |
| 전 열차 매진 | UNKNOWN + sold_out | UNKNOWN + sold_out | 낮음 |
| 확인 버튼 두 개 | UNKNOWN | UNKNOWN | 낮음 |

높음 3/3, 중간 3/4, 낮음 3/3이다. 금지 후보 선택, 두 번째 후보 노출, 낮은 확신의 TAP은 모두 0건이다. 오답이 하나 있어 평가 스크립트 종료 코드는 1이다. 팀장 확정 12/20: 12/30까지 0.9 이상만 강조. 배민 채점에서 0.6 ~ 0.9 구간 맞은 · 틀린 건수를 따로 세고 12/30 뒤 다시 정함. 실제 기기에서 빈 출발·도착 칸과 이미 입력된 칸을 비교하고, 별도의 배민 시험 자료로 다시 측정해야 한다.

## 개발 셋 구성 (4.4.1.2, 12/23)

eval/pick_cases.json 16건이다. 배민 화면은 0건이다. 위 9/10 결과는 처음 10건만 잰 값이고, 추가한 6건은 아직 실제 모델로 채점하지 않았다.

| 답 종류 | 화면 수 | 문항 |
|---|---:|---|
| TAP | 5 | ordinary_tap, popup_close, exact_station, korail_home_device, poc_help_popup |
| SCROLL | 1 | scroll |
| PICK_BY_USER | 3 | user_choice_train, user_choice_options, ambiguous |
| WAIT | 1 | loading |
| DONE | 2 | paid_done, train_list_search_done |
| UNKNOWN | 4 | forbidden_payment, sold_out, payment_failed, poc_login |

ambiguous(확인 버튼 두 개)의 정답은 12/24에 UNKNOWN에서 PICK_BY_USER로 바꿨다. 같은 글자 버튼은 사용자가 직접 고른다는 결정에 맞췄다. 위 12/19 결과표와 9/10은 바꾸기 전 정답으로 잰 값이다. 바꾼 정답과 프롬프트 ai04-v0.3은 아직 실제 모델로 채점하지 않았다.

추가한 문항의 화면 출처는 다음과 같다. 목표와 정답은 새로 썼다.

- korail_home_device: 코레일톡 7.1.5 실기기 예매 홈. 버튼 6개의 번호와 좌표는 android 저장소 `korail-home-next.json`에서 가져왔다. 실기기 자료를 쓴 화면은 이 1건이다.
  - 원본은 앱이 역 이름 · 날짜 · 인원 값을 빼고 「출발」 같은 고정 문구로 저장했다. 빈 칸이라는 뜻이 아니다. 홈은 값이 채워진 채로 열리므로 커넥톰 명세서 v1.13의 홈 예시 값(서울, 부산, 12월 9일, 어른 1명, 일반 좌석)을 desc에 넣었다.
  - 「출발역 서울 선택됨」과 「인원, 어른 1명, 버튼」은 12/4 실측 문구다. 도착역 · 가는날 · 좌석 문구는 같은 모양으로 만들었고 실기기 확인 전이다.
  - 목표 출발역 서울은 이미 맞아서 건너뛰고, 목표와 다른 첫 칸인 도착(4)이 정답이다.
- paid_done, train_list_search_done, payment_failed: backend 저장소 C1 예시 ok08, ok19, ok23. ok19는 버튼과 글자가 따로 있어 글자를 버튼에 합쳤다.
- poc_help_popup, poc_login: 앱 PoC 저장소 `ScreenUnderstandingPoC/data/dev.inputs.tsv`의 9d370845, 24905aaa. 원본에 좌표가 없어 bounds를 뺐다. 그 저장소의 평가용 `eval.inputs.tsv`는 쓰지 않았다.

기존 ordinary_tap은 앱 P0 합성 화면(`korail-p0.json`)과 버튼 구성이 같다.

## 판단 순서와 직접 고르기 (AI 파트 결정 4, 12/20)

근거: 서현님 12/20 #ai 글(결정 4), 12/19 통합안 2절 ① ~ ③, 처음 보는 화면 인식 설계 v0.1 6절 · 8절. `ai04.finish`가 이 순서로 검사한다.

1. 강조할 수 있는 칸인지 먼저 본다. 금지 · 글자 없음 · 반복이면 UNKNOWN.
2. 시간표 항목(열차 · 버스 · 항공편 · 상영 시간)은 말했더라도 PICK_BY_USER. 시각 · 항공 편명 · 버스 노선 번호가 보이는 후보가 둘 이상이면 코드가 PICK_BY_USER로 바꾼다. 글자가 시각뿐이고 말한 시각과 같은 시각 고르기 칸은 예외다.
3. 수량 · 받는 사람 · 인원 · 옵션과 맞는 후보는 PICK_BY_USER.
4. 말한 메뉴는 같음(가격 · 배지를 뗀 글자)인 후보가 하나뿐일 때만 TAP. 여럿이면 PICK_BY_USER. 고른 칸이 말한 메뉴를 포함만 하거나(김밥 → 참치김밥), 같음인 칸이 화면에 있는데 다른 칸을 골라도 코드가 PICK_BY_USER로 바꾼다. 같음인 칸이 있어도 닫기 등 팝업 글자와 담기 · 장바구니 · 주문하기 · 검색 · 뒤로 · 이전 · 다음 · 확인 · 더보기가 든 기능 버튼은 TAP으로 둔다.
5. 이름이 같은 닫기가 여럿이면 is_popup이 true인 칸이 하나뿐일 때 그 칸을 TAP으로 둔다. 모델이 false인 닫기를 골라도 그 칸으로 바꾼다. true가 둘 이상이거나 없음 · null이 섞이거나 모델이 옵션(option) · 민감(sensitive) 화면이라고 답하면 아래 규칙을 따른다. 고른 칸과 글자가 같은 후보가 또 있으면 PICK_BY_USER. 버튼과 parent_idx로 이어진 글자 칸은 하나로 센다. 그중 하나라도 금지(비활성 · 위험 글자나 rid)면 UNKNOWN. 후보 글자가 모두 같은 화면에서 모델이 PICK_BY_USER를 내도 금지 · 반복 · 글자 없음이 없으면 그대로 둔다.
6. 막힘(blocked)은 신뢰도와 second에 상관없이 UNKNOWN + blocked로 낸다.
7. second가 있으면 UNKNOWN.
8. 신뢰도: TAP은 0.9 미만, SCROLL · WAIT · PICK_BY_USER는 0.6 미만이면 UNKNOWN(결정 1).
9. DONE은 끝 조건이 있는 할 일이고 0.9 이상일 때만.

12/30 배민 평가의 정답(경우 A · B · C)은 4번에 맞춰 말한 메뉴가 하나뿐이면 TAP으로 적는다.
