# 재배 관리 백엔드 통합 인수인계 (2026-12-14)

브랜치 `feat/care-agent` (care-backend 워크트리). push·main 병합·배포는 하지 않았다.

## 1. 이번 정합성 보완에서 바뀐 것

| 항목 | 내용 | 근거 |
|---|---|---|
| C02 기대값 | `today.situation` = `nutrient_day`, `activity_situation` = `none`. `care_basis=observe`·오늘 할 일 `observe`·다음 주간 관리 `2026-12-15`는 그대로 | 05-agent.md: 계획 `situation` = `growth_situation()`, `observe`의 `nutrient_day`는 `none`. C11·C12와 같은 규칙. PM 결정(Codex 교차 검토) |
| Mock `situation` | 7의 배수 날(d=7·14) Mock 9개: `thinning_check`·`waiting`·`waiting_early` → `nutrient_day` | 위와 같음 |
| 사용자 B 관찰 문구 | "아직 싹을 기다리는 중이에요" → 단계 가이드 "싹 기다리기 / 싹이 나오는지 살펴봐요.", `fact_ids` 없음 | 05-agent.md 관찰 문구 표(`nutrient_day` → 단계 가이드). 02-ux.md 예시도 고침 |
| 상태 줄 주간 관리 `entry_key` | Mock 8개: 완료일 키 → 완료한 회차 키 `weekly_care-{예정일}` (예: 12/11 완료 → `weekly_care-2026-12-04`) | 05-agent.md 상태 줄. 값은 대응 시나리오 C15·C17·C18·C21·C22·C26·C28의 기록 |
| 발아 지연 Mock | 다음 일정에 솎아주기 "새싹이 나오면" 추가 | 05-agent.md 다음 일정 |
| 성장 정체 Mock | 높이 질문(`extension_height`)과 `build_question` 경로 추가 (잎 단계 6일째) | 05-agent.md 확인 질문 |
| A08 | 질문 근거 기록 `rT1`을 시나리오 `input.records`에 명시. 관리 기록 시나리오 14개 모두 `current_step`·`step_done_at`·`records`를 적고, 테스트는 시나리오에 없는 값을 채우지 않는다 | 04-api.md (`confirm_*`는 이 재배의 저장된 기록) |
| 점검 카드 이유·`when_text` | 코드 상수 → `server/config/care_tasks.json` (`checks.{종류}.reason`, `tasks.thinning.when_text`). 문구는 그대로, 05-agent.md에 표 추가 | 05-agent.md "문구는 care_tasks.json" |
| 트랜잭션 재시도 | care 서비스 트랜잭션만 `max_attempts` 5 → 10 | 에뮬레이터 실측 (아래 4) |

## 2. 앱(Codex) 쪽에서 알아 둘 계약

- **null을 보내지도 받지도 않는다.** 응답의 선택 필드는 값이 없으면 빠진다(null 아님). 요청에 `performed_date: null`처럼 null을 넣으면 `422 INVALID_REQUEST`. 값이 없으면 필드를 빼서 보낸다
- 날짜 필드(`*_date`, `snooze_until`)는 `YYYY-MM-DD`. `computed_at`은 UTC ISO 8601(예: `2026-12-14T08:25:53.424725Z`). Mock은 `+09:00`이지만 둘 다 시간대가 있는 ISO라 `new Date()`로 같게 읽힌다. 화면 날짜는 `plan_date`를 쓴다
- 오류 본문 `{ "error": { "code", "message" } }`. care 오류 8종은 `errors.json`과 문구까지 같다. `INVALID_REQUEST` 문구만 공통 검증 처리기 문구("요청 형식이나 값을 확인해 주세요.")라 Mock과 다르다. **분기는 `code`로 한다**
- 관리 기록 응답은 `plan` 또는 `plan_error` 둘 중 하나만 있다
- 상태 줄 `entry_key`는 실제 `care_logs` 문서 id(주간 관리는 회차 키). [되돌리기]는 이 값을 그대로 보낸다
- `503 CARE_LOG_UNAVAILABLE`이면 아무것도 저장되지 않았다. **같은 `request_id`로** 다시 보내면 중복 없이 반영된다
- 활동 추천 `state_key` = `{display_step}.{activity_situation}.{마지막 기록일|-}.{care_basis}`

## 3. 검증 결과 (2026-12-14, macOS arm64, Python 3.12.14)

| 대상 | 결과 |
|---|---|
| 서버 전체 `pytest` (에뮬레이터 없이) | 88 통과, 5 건너뜀(에뮬레이터 전용), 실패 0 |
| 서버 전체 `pytest` (에뮬레이터 켬) | 93 통과, 실패 0 |
| 재배 시나리오 | 33/33 |
| 관리 기록 시나리오 | 14/14 (트랜잭션 재실행 모드로 한 번 더 14/14) |
| 실제 API 경로로 재배 시나리오 31개 (끝난 재배·읽기 실패 제외) | 그래프 결과와 같음, null 0, 날짜 형식 위반 0 |
| Mock 10쌍 값 비교 | 일치 (기록 문서 id만 제외) |
| 재배 생성·기록 저장·삭제 → 계획 갱신 | 6개 통과. 갱신 호출을 지우면 테스트가 실패하는 것도 확인 |
| `eval/tests` | 4 통과 |
| 알림 시나리오 17개 | **실행 안 함** (알림 구현 보류) |
| 모바일 테스트 | 이 워크트리에는 앱 구현이 없어 **실행 안 함**. 바뀐 Mock으로 Codex 쪽에서 다시 돌려야 한다 |

## 4. 동시성 (Firestore 에뮬레이터 v1.22.0, 로컬 전용 프로젝트 id)

같은 관리 기록에 동시 요청을 보낸 실측 (실패 수 / 요청 수):

| 재시도 한도 | 동시 3건 | 동시 8건 |
|---|---|---|
| 5 (SDK 기본) | 1/9 | 16/24 |
| 10 (적용) | 0/9 | 9/24 |
| 20 | 0/9 | 0/24 |

- 실패는 모두 `503 CARE_LOG_UNAVAILABLE`이고 아무것도 쓰지 않는다. 성공한 요청의 `request_ids`는 하나도 빠지지 않는다
- 두 기기 동시 요청, 같은 요청 동시 4번, 되돌리기 뒤 늦은 완료, 동시 계획 계산 6건 모두 통과
- 운영 Firestore는 재시도 순번을 지키므로 에뮬레이터보다 나을 것으로 보지만 **운영에서는 확인하지 않았다**
- 다시 돌리기: `java -jar ~/.cache/firebase/emulators/cloud-firestore-emulator-v1.22.0.jar --host=127.0.0.1 --port=8765` 뒤 `FIRESTORE_EMULATOR_HOST=127.0.0.1:8765 python -m pytest tests/test_care_emulator.py`

## 5. 남은 일

1. 바뀐 Mock 17개로 모바일 테스트 재실행 (Codex)
2. `care_tasks.json` 문구 기획 검토. 특히 `care_sign` 이유 "최근 사진({date})에서 잎 모습이 평소와 달라 보였어요."는 Mock에 없던 문구
3. 알림(Phase 7)은 승인 뒤. 연결 위치: `daily_push.py`의 3일 무기록 조건, `send_daily_guides()`에서 `refresh_plan(trigger="daily_push")`
4. 서버 배포는 태민 승인 뒤
