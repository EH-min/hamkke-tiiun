# 04 · API (FastAPI)

- 주소: `API_BASE_URL` (Cloud Run)
- 공개 API 인증: `Authorization: Bearer <Firebase ID 토큰>` → `firebase-admin`으로 확인
- 오류 형식: `{ "error": { "code": "STRING_CODE", "message": "설명" } }`
- **조회 API는 없다.** 앱은 Firestore를 직접 읽고 실시간 구독한다
- 모든 날짜 검증은 KST 기준
- FastAPI 자동 문서(`/docs`)를 앱·서버 합의 기준으로 쓴다

## 공개 API

| 메서드 · 경로 | 요청 | 응답 | 규칙 |
|---|---|---|---|
| `POST /cultivations` | `{ kit_id, planted_at }` | `201 { cultivation_id }` | 키트는 로드맵 템플릿에 등록된 `kit_id`만 허용. 진행 중인 재배가 있으면 `409 ACTIVE_EXISTS`. 사용자 문서가 없으면 `404 USER_NOT_FOUND`. `users/{uid}.active_cultivation_id` 설정 |
| `POST /cultivations/{cid}/complete` | `{}` | `202` (본문 없음) | 처음이면 `status=done`, KST `harvested_at`, 앨범 문서 `building` 생성, 새 `build_id`와 5분 dispatch lease 저장, 일치하는 `active_cultivation_id` 비움. 작업 등록 성공 시 `dispatch_status=dispatched`로 갱신한다. `building` 상태의 유효한 pending/dispatched lease가 있으면 no-op. 등록 실패는 pending으로 되돌리고 lease를 비워 재호출을 허용한다. lease 만료·failed·앨범 누락이면 새 `build_id`로 다시 등록한다. 오래된 build 작업은 새 build ID에 저장할 수 없다. 없는 재배는 `404 CULTIVATION_NOT_FOUND`, 잘못된 상태는 `409 INVALID_STATE`, 작업 등록 실패는 `503 TASK_ENQUEUE_FAILED` |
| `POST /records` | `{ record_id, record_date?, photos: [{ photo_id, path }] }` | `202 { record_id }` | Requires `users/{uid}.consent_at`; otherwise `403 CONSENT_REQUIRED`. Existing IDs are handled before Storage object validation: an analyzing record resumes its existing task after pending photo cleanup; a deleting record returns `409 RECORD_DELETING`; any other existing record returns `202`. New records validate 1-5 uploaded JPEG/PNG objects, active cultivation, and KST record date before creating an analyzing document with a fresh `record_instance_id`; the server stores each object's Storage generation for safe cleanup. |
| `PATCH /records/{rid}` | `{ final_text, cover_index, step? }` | `200` (empty body) | Accepts `draft`, `failed`, and `saved`. `cover_index` indexes usable photos; `step` sets `stage_source=parent` and is forbidden for free records. The transaction requires the initially read record incarnation, analysis run, and cultivation to still match. Legacy records without an incarnation return `409 RECORD_CHANGED`. It then saves the record and generation-qualified unusable-photo cleanup refs before Storage deletion. Cleanup failures return `503 PHOTO_CLEANUP_FAILED`; retries process pending refs. Recalculate saved roadmap progress; do not rebuild an existing album. |
| `POST /records/{rid}/retry` | `{ expected_run, photos? }` | `202` | Accepts `failed`, `needs_retake`, or stale `analyzing`. A request for an already accepted run returns `202` before replacement upload validation; the transaction rechecks the run and record incarnation before changing data. When replacing photos, commits generation-qualified old objects to `photo_cleanup_pending` with the new run, rejects reuse of a generation still pending cleanup, then cleans before dispatch. Stale `free`/`redraft` runs keep their operation mode and stored analysis; failed redrafts cannot replace photos. |
| `POST /records/{rid}/free` | `{ expected_run }` | `202` | `needs_retake` + `retake_reason=IRRELEVANT`에서만. `kind=free`, `mode=free` |
| `POST /records/{rid}/redraft` | `{ expected_run }` | `202` | roadmap/free `draft`이고 `redraft_count<3`일 때만. `mode=redraft`; 기록 종류에 맞춰 필드를 저장. 실패하면 `failed`가 아니라 이전 초안 그대로 `draft` + `error` (`03-data-model.md` 상태 전이) |
| `DELETE /records/{rid}` | query(선택): `expected_status`, `expected_run`, `expected_instance`, `confirmed_diary` | `204` | Claims deletion in Firestore first, which blocks saves, retries, and worker writes; `delete_claim` serializes concurrent DELETE calls and the final transaction verifies the same record incarnation. It deletes only the exact photo generations referenced by the record, then deletes the record and recalculates cultivation progress in one transaction. Claims expire after five minutes, so a later DELETE can recover an interrupted or unfinalized operation. 앨범이 `building`이면 무효화(`failed`)하고, `done`이면 지운 기록 ID와 그 사진 참조만 빼고 날짜·글은 유지한다. 표지 사진이 한 장만 지워지면 남은 사진을 단일 표지로 쓴다. 선택 query `expected_status`(허용하는 기록 상태. `analyzing`·`needs_retake`·`draft`·`saved`·`failed` 중에서 여러 번 줄 수 있고, 지금 상태가 이 안에 없으면 거절), `expected_run`(분석 회차), `expected_instance`(확인한 기록의 `record_instance_id`, 인스턴스 값이 없던 옛 기록은 빈 문자열. 같은 ID로 지우고 다시 만든 기록을 지우지 않기 위해서다), `confirmed_diary`(기본 `true`, `false`면 일기 글이 있는 기록은 거절)를 주면 삭제를 선점하는 같은 트랜잭션에서 현재 기록과 비교해 다르면 `409 RECORD_CHANGED`로 거절한다(앱이 확인을 받은 뒤 다른 기기에서 저장하거나 사진을 다시 올린 기록을 안내와 다르게 지우지 않기 위해서다). 삭제를 마치지 못해 다시 지우는 기록(`delete_pending`)은 `expected_instance`만 비교하고 나머지는 비교하지 않으며, 모두 생략하면 기존 동작과 같다. |
| `DELETE /me` | — | `202` (본문 없음) | 새 요청은 Firebase ID 토큰 폐기 검사를 통과해야 한다. 서버 전용 `account_deletions/{uid}` tombstone을 먼저 기록해 앱 읽기와 새 업로드를 차단한다. 8일 뒤 첫 정리 후 Auth 삭제 시각을 기록하고, 발급된 ID 토큰이 만료되도록 2시간 더 기다린 뒤 두 번째 정리를 마치고 tombstone을 제거한다. Auth 계정이 이미 없어졌다면 기존 tombstone을 확인한 재시도만 허용한다. 접수 전에 실패하면 `503 ACCOUNT_DELETION_STATE_UNKNOWN`; 이 응답은 삭제가 이미 접수됐을 수도 있다는 뜻이며 같은 요청으로 재확인한다. tombstone 기록 후 Cloud Tasks 제출이나 Auth 삭제의 일시 실패는 `202`로 접수하고 Cloud Scheduler 복구 작업이 이어받는다. |
| `POST /cultivations/{cid}/care-plan` | `{}` | `200 CarePlanResponse` | 2026-12-14 개편. 오늘의 관리 계획을 계산(입력이 같으면 저장된 것)해 `care_plans/current`에 저장하고 돌려준다. 아래 "관리 계획·관리 기록" |
| `POST /cultivations/{cid}/care-actions` | `CareActionRequest` | `200 CareActionResponse` | 2026-12-14 개편. 완료·미루기·되돌리기·질문 답. `request_id`로 중복 저장을 막고, 같은 요청 안에서 계획을 다시 계산한다 |
| `POST /cultivations/{cultivationId}/activity-recommendations` | 본문 없음 | `200` | Firebase ID 토큰 필수. 재배가 없으면 `404 NOT_FOUND`, 종료됐으면 `409 CULTIVATION_ENDED`, 보호자 동의가 없으면 `403 CONSENT_REQUIRED`. 추천 시 `suggested`와 활동을 반환하고, 아직 일정 전이면 `not_due`와 다음 추천일을 반환 |

### 관리 계획·관리 기록 (2026-12-14 개인화 재배 가이드 개편)

두 API 모두 Firebase 인증이 필요하다. 보호자 동의(`consent_at`)는 요구하지 않는다(외부 AI를 부르지 않음). 재배는 `users/{uid}/cultivations/{cid}`여야 한다. 응답의 계획 모양은 `care_plans/current` 문서와 같고, `computed_at`만 ISO 8601 문자열이다. 앱은 평소에는 Firestore 문서를 구독하고, 이 응답은 버튼을 누른 직후 화면을 바로 바꾸는 데 쓴다. Mock 응답: `app/src/mocks/care/`.

#### `POST /cultivations/{cid}/care-plan`

요청 `{}`. 오늘 KST 기준으로 계산한다. 저장된 계획의 `plan_date`가 오늘이고 입력이 같으면 다시 쓰지 않고 그대로 돌려준다. 그래프가 검사를 통과하지 못하면 `source: "rules_fallback"`인 관찰 계획을 저장하고 `200`으로 돌려준다.

```json
{ "plan": { "schema_version": 1, "plan_date": "2026-12-14", "source": "care_graph", "trigger": "home", "...": "CarePlanDoc 필드" } }
```

| 오류 | 뜻 | 앱 처리 |
|---|---|---|
| `404 CULTIVATION_NOT_FOUND` | 재배가 없다 | 홈을 갱신 |
| `409 CULTIVATION_ENDED` | 수확·종료된 재배 | 계획 카드를 숨긴다 |
| `503 CARE_PLAN_UNAVAILABLE` | 관리 기록이나 재배를 읽지 못했다(저장하지 않음) | 오늘 날짜의 저장된 계획이 있으면 그것, 없으면 3단계 대체(`06-app.md`) |

#### `POST /cultivations/{cid}/care-actions`

```json
{
  "request_id": "6f1c2a9e-3b7d-4e1a-9c55-2d8f0b7a1e44",
  "action": "done",
  "entry_key": "weekly_care-2026-12-08",
  "performed_date": "2026-12-14"
}
```

| 필드 | 필수 | 규칙 |
|---|---|---|
| `request_id` | 예 | 앱이 버튼을 한 번 누를 때마다 만드는 UUID(8~64자). **재시도는 같은 값**으로 보낸다 |
| `action` | 예 | `done` · `snooze` · `undo` · `answer` |
| `entry_key` | 예 | `done`·`snooze`·`undo`: `task_key`. `answer`: `question_key` |
| `performed_date` | 아니요 | `done`만. 없으면 오늘. `planted_at` ~ 오늘 |
| `snooze_until` | 아니요 | `snooze`만. 없으면 내일. 오늘+1 ~ 오늘+3 |
| `answer` | `answer`일 때 예 | `yes` · `no` · `unsure` |

허용하는 `entry_key`:
- `done`·`snooze`·`undo`: `weekly_care-{YYYY-MM-DD}`, `thinning`(그 키트의 `thinning_required=true`일 때), `extension_pole`, `water_refill-{YYYY-MM-DD}`(`done`·`undo`만)
- `answer`: `confirm_thinning-{record_id}`, `confirm_weekly_care-{record_id}`(그 기록이 이 재배의 저장된 기록이어야 함), `extension_height-{YYYY-MM-DD}`
- `answer=yes`인 `confirm_thinning`은 `thinning`을, `confirm_weekly_care`는 그 기록 날짜가 속한 회차의 `weekly_care`를 같은 트랜잭션에서 `done`(`source=photo_confirm`, `performed_date`=기록 날짜)으로 만든다

→ `200`

```json
{
  "entry": { "entry_key": "weekly_care-2026-12-08", "entry_type": "task", "log_type": "weekly_care", "state": "done", "performed_date": "2026-12-14", "source": "user" },
  "changed": true,
  "replayed": false,
  "plan": { "plan_date": "2026-12-14", "...": "다시 계산한 계획" }
}
```

- `replayed: true` = 같은 `request_id`가 그 기록에 이미 적용됐다(`care_logs.request_ids`, 최대 20개, `03-data-model.md`). 상태를 바꾸지 않고 **지금 상태**를 돌려준다. 완료 A → 되돌리기 B 뒤에 A가 늦게 다시 와도 `canceled`가 유지된다. `changed: false` = 새 요청이지만 이미 그 상태였다. 둘 다 오류가 아니다
- `undo`: `done`·`snoozed`이면 `canceled`(`previous_state` 저장). 이미 `canceled`이거나 기록이 없으면 `changed: false`
- `done`이 `canceled`·`snoozed` 위에 오면 `done`으로 바꾼다
- 기록은 저장했는데 계획 계산이 실패하면 `200`에 `plan`을 빼고 `"plan_error": "CARE_PLAN_UNAVAILABLE"`을 넣는다. 기록은 이미 바뀌었으므로 **같은 요청을 다시 보내지 않는다**. 저장된 계획은 이전 입력으로 만든 것이라 다음 `care-plan` 요청에서 입력 해시가 달라 다시 계산된다. 동작별 화면 처리는 `06-app.md` "`plan_error` 처리"

| 오류 | 뜻 | 앱 처리 |
|---|---|---|
| `422 INVALID_REQUEST` | 필드 형식·조합이 틀림 | 개발 오류. "잠시 뒤 다시 시도해 주세요" |
| `422 INVALID_ENTRY_KEY` | 형식이 틀리거나 이 키트·재배에 해당하지 않음(딜의 `thinning`, 다른 재배의 기록) | 계획을 다시 요청해 화면을 맞춘다 |
| `422 INVALID_CARE_DATE` | `performed_date`·`snooze_until`이 범위 밖 | 날짜 선택을 다시 보여 준다 |
| `404 CULTIVATION_NOT_FOUND` | 재배가 없다 | 홈을 갱신 |
| `409 CULTIVATION_ENDED` | 수확·종료된 재배 | 버튼을 숨긴다 |
| `503 CARE_LOG_UNAVAILABLE` | 기록을 저장하지 못했다(아무것도 바뀌지 않음) | 같은 `request_id`로 최대 2번 다시 보낸다. 그래도 실패하면 "저장하지 못했어요" 안내 후 버튼을 원래대로 |

인증 오류는 다른 공개 API와 같다(`401 UNAUTHENTICATED`, `401 INVALID_TOKEN`).

### 가족 활동 추천

`POST /cultivations/{cultivationId}/activity-recommendations`는 부모와 아이가 집에서 함께할 선택형 활동을 추천한다. 인증 헤더 외 요청 본문은 없다. 현재 KST 날짜, 재배 단계, 아이 연령, 해당 재배의 저장된 기록에 포함된 활동과 이전 추천을 참고한다. Gemini는 식물 관리법을 만들지 않는다. 2026-12-13 개편(구현 완료·서버 배포 완료): 지금 상태의 오늘 할 일과 연결하고 최근 추천 3개와 겹치지 않게 만든다(`05-agent.md` "가족 활동 추천"). 요청·응답 형식은 바뀌지 않는다. 2026-12-14 개편: 관리 기준은 오늘의 유효한 관리 계획(`care_plans/current`)을 따르고, 완료·미룬 관리는 활동으로 권하지 않는다(`05-agent.md` "관리 계획 연동"). 추천은 `docs/03-data-model.md`의 `activity_recommendations/{activityId}`에 회차별 한 번 저장한다.

심은 날부터 4일째까지 첫 회차(`slot-0`)를 요청할 수 있다. 5일째부터는 5일마다 새 회차가 시작된다. 첫 화면에서 자동으로 추천을 표시하려면 앱이 화면 진입 시 추천 API를 호출한다.

일정 목록에는 `scheduledDate`(KST)를 활동 날짜로, `title`을 가족 활동 제목으로 사용할 수 있다. 상세에 표시할 내용은 `description`과 `childQuestion`이다. 같은 재배의 같은 회차·같은 지금 상태(`05-agent.md`)는 같은 `activityId`(`slot-{n}-{8자리}`)를 반환하고, 기록 저장 등으로 상태가 바뀌면 새 `activityId`를 반환하므로, 목록의 중복은 재배 ID와 `activityId` 조합으로 구분한다. API는 현재 회차만 반환하며, 재배 문서의 `schedule`에는 추천을 추가하지 않는다.

새 추천 생성에는 배포 시 확정한 `GEMINI_LOCATION`과 `GEMINI_MODEL` 설정이 필요하다. 설정이 비어 있으면 Gemini에 요청을 전송하기 전에 생성이 실패하고 `502 ACTIVITY_RECOMMENDATION_FAILED`를 반환한다.

심은 날짜가 미래일 때의 응답 (`200`):

```json
{
  "status": "not_due",
  "nextSuggestedDate": "2026-12-01"
}
```

추천 응답 (`200`):

```json
{
  "status": "suggested",
  "activity": {
    "activityId": "slot-0-1f3a9c2e",
    "activityType": "observe",
    "title": "잎 모양 탐험",
    "description": "함께 잎의 모양을 살펴보고 무엇을 닮았는지 이야기해 보세요.",
    "childQuestion": "이 잎은 무엇을 닮았어?",
    "scheduledDate": "2026-12-01"
  }
}
```

재배를 찾을 수 없으면 `404 { "error": { "code": "NOT_FOUND", "message": "재배 기록을 찾을 수 없습니다." } }`, 종료된 재배면 `409`와 `CULTIVATION_ENDED`, 생성 실패면 `502`와 `ACTIVITY_RECOMMENDATION_FAILED`를 반환한다. 오류 본문은 공통 오류 형식에 따른다.

## 요청 예시 (첫 흐름)

값은 `03-data-model.md` "문서 예시"와 같은 id를 쓴다. 모든 공개 API 요청에 `Authorization: Bearer <Firebase ID 토큰>`, `Content-Type: application/json`.

### `DELETE /records/{rid}` (S7 기록 삭제)

요청 본문은 생략한다. `analyzing`, `needs_retake`, `draft`, `failed` 상태에서 삭제를 지원한다. 선택 query `expected_status`(허용하는 상태, 여러 번 가능), `expected_run`, `expected_instance`(옛 기록은 빈 문자열), `confirmed_diary`(`false`면 일기 글이 있는 기록은 거절)로 사용자가 확인한 기록 내용을 보내면, 삭제를 선점하는 같은 트랜잭션에서 현재 기록과 비교해 다르면 `409 RECORD_CHANGED`로 거절한다. `expected_instance`는 삭제 재시도(`delete_pending`)에서도 비교한다. 재배 종료 정리는 이 query를 쓰지 않는다. 기록과 연결된 사진 정리를 완료하면 본문 없는 `204`를 반환한다. 이미 삭제된 기록의 분석 작업이 나중에 도착하면 작업 API는 기록을 만들지 않고 `200`으로 응답한다.

| 응답 | 화면 처리 |
|---|---|
| `409 RECORD_DELETE_IN_PROGRESS` | 다른 요청이 삭제 중이다. 목록을 갱신하고 기록이 남아 있으면 잠시 뒤 같은 ID로 다시 시도한다. 중단된 작업의 임대는 최대 5분 후 만료된다. |
| `409 PHOTO_CLEANUP_IN_PROGRESS` | 저장 또는 재분석의 사진 정리가 진행 중이다. 잠시 뒤 같은 ID로 다시 시도한다. 중단된 작업의 임대는 최대 5분 후 만료된다. |
| `409 RECORD_CHANGED` | 같은 ID의 기록이 바뀌었다. 화면을 갱신한 뒤 사용자가 현재 기록의 삭제를 다시 확인하면 요청한다. |
| `404 RECORD_NOT_FOUND` | 기록이 이미 없다. 삭제하려던 화면을 닫고 목록을 갱신한다. |
| `503 PHOTO_CLEANUP_FAILED` | 사진 정리가 중단됐다. 기록은 삭제 대기 상태로 유지된다. 같은 ID로 삭제를 다시 요청해 이어서 정리한다. |

### `POST /cultivations/{cid}/end`

Firebase 인증이 필요하다. 요청은 `{}`, 성공 응답은 본문 없는 `202`다. 어느 성장 단계에서든 활성 재배를 수확 없이 끝내며, `status=ended`, KST `ended_at`, `end_cleanup_pending=true`를 기록한다. 활성 포인터가 해당 ID일 때만 같은 트랜잭션에서 지운다. 이미 종료된 재배에 다시 요청하면 최초 종료일을 그대로 유지하며 `202`를 반환한다. 존재하지 않는 재배는 `404 CULTIVATION_NOT_FOUND`, 수확 완료 등 종료할 수 없는 상태는 `409 INVALID_STATE`다. 종료된 재배의 수확 요청도 `409 INVALID_STATE`다.

저장된 사진과 일기는 보존하고 앨범은 생성하지 않는다. 종료 뒤 해당 재배의 미저장 기록은 저장하거나 새로 분석할 수 없다. 정리 전에 이런 요청을 보내면 `409 CULTIVATION_ENDED`를 반환하며, 이미 삭제 중이거나 정리된 기록에는 기존 삭제 오류가 적용될 수 있다. 종료 전에 진행 확인을 통과한 외부 분석 단계는 계속될 수 있으며, 늦은 결과의 기록 쓰기는 거부한다.

연결된 사진을 먼저 지우고 기록을 정리한다. 종료 요청 재호출이나 `/tasks/cleanup-ended-cultivations`으로 정리를 재시도할 수 있고 새 재배 시작은 정리 완료를 기다리지 않는다. 정리 대상은 등록된 기록에 연결된 사진이다. 등록 전 업로드의 재배 ID 연결과 실패 시 정리는 별도 앱·서버 계약 작업으로 남긴다.

`CULTIVATION_END_ENABLED=true`로 활성화하기 전 새 종료 요청은 `503 CULTIVATION_END_UNAVAILABLE`을 반환한다. 이전에 종료된 재배의 재호출과 정리는 계속 지원한다.

### `POST /kit-recommendations`

Firebase 인증, 기존 `consent_at`, 현재 추천 안내 버전의 별도 확인이 필요하다. 요청 값은 모두 필수다.

추천 이력은 현재 재배와, 수확·종료한 재배를 수확일·종료일 기준으로 합쳐 고른 최신 3건을 포함한다. 재배별 최신 저장 기록을 최대 20개 참고하며, 종료 이유나 재배의 성패는 추정하지 않는다.

- `plant_type` · `leafy`, `herb`, `flower`, `fruiting`, `any`
- `activity` · `taste`, `smell`, `photograph`
- `support` · `simple`, `flexible`

`200 { recommendations: [{ kit_id, reason }] }`을 반환한다. 기존 카탈로그의 키트를 중복 없이 최대 3개 반환하며, 이유는 키트마다 최대 160자다. 기본 동의가 없으면 `403 CONSENT_REQUIRED`, 현재 추천 안내를 확인하지 않았으면 `403 KIT_RECOMMENDATION_ACK_REQUIRED`를 반환한다. 계정별 KST 하루 10회까지 허용하며, 초과 시 `429 KIT_RECOMMENDATION_LIMIT_REACHED`와 다음 KST 자정까지의 초를 `Retry-After`로 반환한다. 확인과 한도 차감은 이력 조회 전에 수행한다. 차감 뒤 기본 추천을 반환하거나 작업이 실패해도 1회를 사용한다. 재배를 만들거나 추천을 저장하지 않는다.

### `POST /kit-recommendations/acknowledgment`

Firebase 인증과 기본 `consent_at`이 필요하다. 앱에서 아래 안내를 보여 주고 보호자가 확인한 뒤 `{ "notice_version": "1" }`을 보낸다. 서버는 버전과 서버 확인 시각을 저장하고 `204`를 반환한다. 같은 버전 재요청은 처음 확인 시각과 사용량을 유지한다. 기본 동의가 없으면 `403 CONSENT_REQUIRED`, 요청 버전이 현재 버전과 다르면 `409 KIT_RECOMMENDATION_NOTICE_CHANGED`를 반환한다.

> 답변, 후보 키트 정보, 재배 기록의 성장 단계·활동 요약을 Vertex AI에 보내 다음 키트를 추천해요. 사진, 일기 본문, 이름은 보내지 않아요.

### `POST /cultivations` (S3 재배 시작)

```json
{ "kit_id": "cheongchima_lettuce", "planted_at": "2026-12-01" }
```
→ `201`
```json
{ "cultivation_id": "cul_7Hq2LmZ9" }
```
서버는 `docs/05-agent.md`와 같은 공통 로드맵 템플릿을 키트에 맞게 조립하고 `{plant_name}`을 치환한다. 생육 단계와 별도로 `thinning_required` 또는 `support_required`가 정확히 `true`인 관리 일정만 재배 문서의 `schedule`에 저장한다. 앱은 `users/{uid}/cultivations/{cultivation_id}` 문서를 읽어 일정 전체를 표시한다. `false`와 미확인은 제외하며, 공식 날짜 근거가 없으므로 솎아주기·지지대 일정은 날짜 없이 저장한다. 응답 형식은 기존 `cultivation_id`만 반환한다.

`kit_id`는 아래 17개 작물만 허용한다. 청치마상추의 기존 API ID `cheongchima_lettuce`는 유지하고 `crop_id`를 원본 `red_leaf_lettuce`에 연결한다. 나머지 `kit_id`는 원본 작물 ID와 같다. LPM/LPE 제품 코드는 API `kit_id`가 아니며, 템플릿의 `product_mappings`에서 별도로 조회한다. LPE03은 아래 17개 전체를 선택할 수 있는 미니용 키트다.

| API `kit_id` | 원본 `crop_id` | 개별 제품 코드 |
|---|---|---|
| `cheongchima_lettuce` | `red_leaf_lettuce` | LPM41 |
| `vitamin_greens` | `vitamin_greens` | LPM42 |
| `dill` | `dill` | LPM43 |
| `kale` | `kale` | LPM44 |
| `romaine` | `romaine` | LPM45 |
| `perilla` | `perilla` | LPM46 |
| `butterhead_lettuce` | `butterhead_lettuce` | LPM47 |
| `marigold_orange` | `marigold_orange` | LPM52 |
| `marigold_yellow` | `marigold_yellow` | LPM53 |
| `gazania_red` | `gazania_red` | LPM54 |
| `snapdragon_pink` | `snapdragon_pink` | LPM55 |
| `impatiens_white` | `impatiens_white` | LPM56 |
| `osteospermum_white` | `osteospermum_white` | LPM57 |
| `french_marigold_mix` | `french_marigold_mix` | LPM59 |
| `cherry_tomato` | `cherry_tomato` | LPM60 |
| `yellow_cherry_tomato` | `yellow_cherry_tomato` | LPM61 |
| `sunflower` | `sunflower` | LPM62 |

진행 중인 재배가 있으면 → `409`
```json
{ "error": { "code": "ACTIVE_EXISTS", "message": "진행 중인 재배가 있어요" } }
```
요청 형식이나 날짜가 잘못되면 `422 INVALID_REQUEST`, 템플릿에 없는 `kit_id`면 `422 INVALID_KIT`, 로그인한 사용자의 Firestore 문서가 없으면 `404 USER_NOT_FOUND`를 반환한다. 인증 누락은 `401 UNAUTHENTICATED`, 유효하지 않은 ID 토큰은 `401 INVALID_TOKEN`이다.

`schedule`의 관리 항목에 선택 필드 `method`가 있으면 작업 단계와 출처를 보여줄 수 있다. 솎아주기는 사진과 대체 텍스트를 함께 제공한다. 지지대는 작업 단계와 출처를 제공한다. 앱은 재배 문서에서 이 데이터를 읽는다.

### `POST /records` (S6 [다음], 사진 업로드가 끝난 뒤)

```json
{
  "record_id": "Xk3pQ9aB2cD4eF6g",
  "record_date": "2026-12-03",
  "photos": [
    { "photo_id": "p_7f3a91", "path": "users/uid_demo01/records/Xk3pQ9aB2cD4eF6g/p_7f3a91.jpg" }
  ]
}
```
→ `202` (처음이든 같은 요청의 재시도든 같음)
```json
{ "record_id": "Xk3pQ9aB2cD4eF6g" }
```
- 가운데 촬영 버튼으로 연 오늘 기록이면 `record_date`를 빼도 된다 (서버가 오늘 KST로 채움)
- 응답에 결과는 없다. 앱은 `router.replace('/record/Xk3pQ9aB2cD4eF6g')` 후 Firestore 문서를 구독해 `analyzing` → `draft`를 본다
- 활성 재배가 없으면 `409 { "error": { "code": "NO_ACTIVE_CULTIVATION", ... } }`. 날짜가 심은 날~오늘 범위를 벗어나면 `422 INVALID_RECORD_DATE`, 사진 경로가 로그인 UID·기록 ID·사진 ID와 맞지 않으면 `422 INVALID_PHOTO_PATH`다.
- 사용자 문서가 없으면 `404 USER_NOT_FOUND`, 작업 등록이 실패하면 `503 TASK_ENQUEUE_FAILED`다. 같은 ID가 이미 `analyzing`이면 같은 회차 작업만 다시 등록하고, 다른 상태면 추가 작업 없이 `202`를 반환한다.
- Storage 객체가 없으면 `422 PHOTO_NOT_UPLOADED`, Storage 조회 서비스 장애면 `503 STORAGE_UNAVAILABLE`을 반환한다.
- 사용자 문서의 `consent_at`이 없으면 `403 CONSENT_REQUIRED`를 반환하고, 워커도 외부 AI 호출 전에 동의를 확인한다.
`PATCH /records/{rid}` commits the saved record and generation-qualified `photo_cleanup_pending` objects together before deleting Storage objects. A cleanup failure returns `503 PHOTO_CLEANUP_FAILED`; retrying the save retries pending objects. An active `photo_cleanup_claim` blocks a competing save, retry, or deletion until cleanup finishes; the five-minute lease allows recovery after a process interruption.

### `PATCH /records/{rid}` (S7 [저장])

```json
{ "final_text": "하윤이가 오늘 틔운을 가만히 들여다봤어요. 잎이 어제보다 조금 커진 것 같다며 손가락을 대 봤어요. \"엄마, 내 손톱만 해!\" 내일은 잎이 몇 장인지 같이 세어 보기로 했어요.", "cover_index": 0 }
```
부모가 단계 칩을 고쳤을 때만 `"step": "sprout"`처럼 `step`을 더한다. 대표 사진 인덱스는 `usable != false` 사진만 남긴 배열을 기준으로 한다. 저장할 수 없는 상태는 `409 RECORD_NOT_SAVABLE`, 수확 후 앨범이 `building`이고 작업 기한(`dispatch_lease_until`)이 남아 있을 때 저장된 기록을 수정하면 `409 ALBUM_BUILDING`, 앨범이 `building`인데 작업 기한이 없거나 지났으면 수정을 허용하고 같은 트랜잭션에서 앨범을 `failed`로 바꿔 기존 작업을 무효화한다(사용자는 [다시 만들기]), 없는 기록·재배는 `404`, 범위를 벗어난 대표 사진은 `422 INVALID_COVER_INDEX`, unusable 사진 정리 실패는 `503 PHOTO_CLEANUP_FAILED`다. → `200` (본문 없음). 문서는 `03-data-model.md` 예시 ⑤가 된다.

### `POST /records/{rid}/redraft` (S7 [다시 쓰기])

```json
{ "expected_run": 1 }
```
→ `202`. 문서가 `analyzing`(`progress: "writing"`), `analysis_run: 2`가 되고(`redraft_count`는 워커가 +1, `05-agent.md`) 작업 `rec-{sha256(uid, "Xk3pQ9aB2cD4eF6g", record_instance_id, 2, redraft)[:40]}`가 등록된다. `retry`·`free`도 같은 모양(`retry`는 사진 교체 시 `photos`를 더함).

### 내부: `POST /tasks/analyze-record` (Cloud Tasks → 워커)

```json
{ "uid": "uid_demo01", "record_id": "Xk3pQ9aB2cD4eF6g", "record_instance_id": "<record_instance_id>", "mode": "full", "run": 1 }
```
작업 이름 `rec-{sha256(uid, "Xk3pQ9aB2cD4eF6g", record_instance_id, 1, full)[:40]}`. 워커는 처리 결과와 관계없이 `200`을 돌려준다 (다시 시도할 오류만 `500`).

## 내부 API (`/tasks/*`, OIDC 토큰 필수)

| 경로 | 요청 | 호출자 | 하는 일 |
|---|---|---|---|
| `POST /tasks/analyze-record` | `{ uid, record_id, record_instance_id, mode, run }` | Cloud Tasks | 일기 그래프 실행 (`05-agent.md`) |
| `POST /tasks/build-album` | `{ uid, cultivation_id, build_id }` | Cloud Tasks | 현재 `build_id`의 `building` 앨범만 처리·저장. named task로 중복 등록을 막고 오래된 작업 결과는 폐기 |
| `POST /tasks/daily-push` | `{}` | 전용 Cloud Scheduler 서비스 계정, 19:00 KST | 개편 전(현재 구현): 활성 재배의 가이드가 전날과 달라졌거나 마지막 저장 기록(roadmap/free)이 3일 이상 지난 사용자에게 템플릿 가이드 푸시. **2026-12-14 개인화 개편(명세 확정, 12/18까지 핵심 기능이 안정되면 구현)**: 사용자마다 재배 관리 그래프로 오늘 계획을 만들고, 알림 대상 할 일이 있을 때만 그 `push` 문구를 보낸다. 3일 무기록 조건은 없앤다(`07-infra.md`). 요청·응답 형식은 같다. 성공 티켓 기록 후 재호출 시 중복 발송하지 않음 |
| `POST /tasks/push-receipts` | `{}` | 전용 Cloud Scheduler 서비스 계정, 매시 20분 KST | 발송 15분 이상 지난 Expo 티켓의 영수증을 조회하고, `DeviceNotRegistered`면 발송 당시 토큰이 현재 토큰과 같을 때만 제거. 이번 호출에서 미확인 영수증을 만료 처리하면 기존 `500 PUSH_RECEIPTS_RETRYABLE` 응답으로 알림 |
| `POST /tasks/delete-account` | `{ uid, deletion_id }` | Cloud Tasks (삭제 요청 8일 뒤 예약) | 동일한 tombstone 세대만 정리. Storage 세션 만료 후 Storage 및 Firestore 데이터 삭제, Firebase Auth 삭제를 재확인하고 마지막에 tombstone 제거. 실패 시 Cloud Tasks 재시도 |
| `POST /tasks/cleanup` | `{}` | Cloud Scheduler 03:00 KST | 만료된 계정 삭제 tombstone을 재처리한다. |
| `POST /tasks/cleanup-ended-cultivations` | `{}` | Cloud Scheduler 03:10 KST | 재배 종료 후 미저장 기록·사진 정리를 재시도한다. 실행당 최대 5개 재배, 재배당 최대 25개 기록을 정리한다. 정리 실패, 실행당 한도 도달 또는 순회가 끝났는데 대기 재배가 남은 경우에는 `500 CULTIVATION_CLEANUP_RETRYABLE`을 반환한다. 다음 호출은 저장된 조회 위치에서 이어가며, 순회 끝에서 위치를 초기화했으면 처음부터 조회한다. 활성 재배의 7일 미저장 기록 정리는 아직 구현하지 않았다. |

## 대기열 (`server/app/services/queue.py`)

```python
async def enqueue(task: str, payload: dict, name: str | None = None):
    if settings.LOCAL:            # 개발 PC에서만 True
        asyncio.create_task(run_task(task, payload))
    else:                         # 배포 환경은 항상 여기
        cloud_tasks.create_task(url=f"{WORKER_URL}/tasks/{task}", payload=payload, oidc=TASKS_SA_EMAIL,
                                name=name)  # analyze-record면 analysis_task_name(uid, record_id, record_instance_id, run, mode). ALREADY_EXISTS는 성공으로 처리
```

기록 분석은 로컬(`LOCAL=true`)에서 LangGraph 워커를 백그라운드로 실행한다. 실제 분석을 끄고 예시 결과를 쓰려면 로컬에서만 `LOCAL_FAKE_ANALYSIS=true`로 설정한다. 배포 환경(`LOCAL=false`)은 Cloud Tasks의 `analyze` 큐에 작업을 등록하며, Cloud Run의 `/tasks/analyze-record`는 OIDC 토큰의 발급 서비스 계정과 audience를 확인한다. Cloud Tasks 재시도 횟수를 분석 워커에 전달하고, 마지막 실패는 `failed`로 저장한다. 분석 등록 실패는 `503 TASK_ENQUEUE_FAILED`; 동일 회차 작업이 이미 있으면 성공으로 취급한다.

앨범 생성은 로컬에서 같은 백그라운드 실행 경로를, 배포 환경에서 별도 `album` 큐(`TASKS_ALBUM_QUEUE`)를 사용한다. 작업 이름은 `album-{build_id}`다. 마지막 재시도 실패나 처리할 저장 기록이 없는 경우 현재 build만 `failed`로 바꾼다. 완료 API는 5분 dispatch lease가 만료되면 새 build ID로 재등록하며, 기존 worker의 쓰기는 세대 검사에서 거부한다.

## 같은 작업이 두 번 와도 안전하게 (분석 회차)

기록마다 **분석 회차 `analysis_run`** 을 둔다 (`03-data-model.md`). 새 분석을 시작할 때만 +1 하고, 분석 작업 이름은 항상 **`rec-{sha256(uid, record_id, record_instance_id, analysis_run, mode)[:40]}`** 이다.
- 같은 요청이 네트워크 문제로 다시 오면 → 회차가 그대로 → **같은 이름** → Cloud Tasks가 "이미 있음"으로 막는다 (서버는 이를 성공으로 본다)
- 재촬영·자유 기록·다시 쓰기·멈춤 복구는 새 분석 → 회차 +1 → **새 이름** → 막히지 않는다

Cloud Tasks는 완료·삭제된 작업 이름도 한동안 기억하므로, 이름에 회차를 넣지 않으면 두 번째 분석 등록이 거절된다. 회차는 Firestore 자동 id 뒤에 붙으므로 이름이 고르게 퍼진다.

### 요청별 규칙

| 요청 | 회차 | 처리 |
|---|---|---|
| `POST /records` (처음) | 1 | 트랜잭션으로 문서가 **없을 때만** `analyzing` + `analysis_run=1` 생성 → `rec-{sha256(uid, rid, instance_id, 1, full)[:40]}` 등록 |
| `POST /records` (같은 `record_id` 다시) | 그대로 | 문서가 `analyzing`이면 같은 이름 `rec-{sha256(uid, rid, instance_id, run, mode)[:40]}`으로 **등록만 다시 시도**. 다른 상태면 아무것도 안 함. 둘 다 `202 { record_id }` (결과는 앱이 Firestore 구독으로 받음) |
| `retry` · `free` · `redraft` | 조건 맞으면 +1 | 요청에 앱이 본 회차 `expected_run`을 담는다. `analysis_run == expected_run`이고 상태 조건이 맞으면 트랜잭션으로 `analyzing` + 회차 +1 → 새 이름 등록. **`analysis_run > expected_run`이면 이미 처리된 같은 요청**: 지금 `analyzing`이면 현재 회차 이름으로 등록만 다시 시도, 아니면 아무것도 안 함. 둘 다 `202` |

### 꼭 확인할 두 경우

| 경우 | 흐름 | 작업 이름 |
|---|---|---|
| ① 작업 등록이 실패한 뒤 같은 요청이 다시 옴 | `POST /records` → 문서 생성 성공, 등록 실패 → 앱이 같은 `record_id`로 재시도 → 문서가 `analyzing`이므로 등록만 다시 | **같은 이름** `rec-{sha256(uid, rid, instance_id, 1, full)[:40]}` (처음 시도가 사실 성공했어도 중복 없음) |
| ② 분석이 끝난 뒤 [다시 쓰기] | `draft`(회차 1) → `redraft { expected_run: 1 }` → 회차 2, `analyzing` | **새 이름** `rec-{sha256(uid, rid, record_instance_id, 2, redraft)[:40]}` (이름 충돌 없음). 이 요청이 네트워크로 한 번 더 와도 `expected_run=1 < 2`라 새 회차를 만들지 않음 |

### 멈춘 기록 복구

앱이 재시도 전에 꺼져 작업이 끝내 등록되지 않을 수도 있다. `analyzing`인데 `updated_at`이 5분 넘게 그대로면 S7이 "시간이 오래 걸리고 있어요" + [다시 시도]를 보여주고, `POST /records/{rid}/retry`가 이 경우도 받아 회차 +1로 새 작업을 등록한다. 늦게 살아난 이전 회차 작업의 결과는 아래 워커 규칙으로 버려진다.

### 워커: 지금 회차의 결과만 한 번 저장

Cloud Tasks는 드물게 같은 작업을 두 번 보낸다. 작업 요청에는 `run`이 들어 있다.
1. At start, verify `status == analyzing`, `analysis_run == run`, `record_instance_id` and `analysis_mode` match the task, and `delete_pending` is false. Otherwise do nothing and return `200`.
2. Before every progress or result write, the Firestore transaction repeats those checks. If they no longer match, discard the result and return `200`.
3. On the final retry (`X-CloudTasks-TaskRetryCount` = 2), save `status=failed` and `error` only if the same record incarnation, mode, and run are still active.

앨범 작업(`build-album`)은 재배당 하나라 이름 없이 등록하고, 워커는 앨범이 `building`일 때만 실행하며 `done` 저장도 같은 조건을 트랜잭션으로 확인한다.
