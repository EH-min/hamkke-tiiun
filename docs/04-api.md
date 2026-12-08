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
| `POST /cultivations` | `{ kit_id, planted_at }` | `201 { cultivation_id }` | 진행 중인 재배가 있으면 `409 ACTIVE_EXISTS`. `users/{uid}.active_cultivation_id` 설정 |
| `POST /cultivations/{cid}/complete` | `{}` | `202` | 이미 `done`이고 앨범이 `failed`면 앨범만 `building`으로 되돌려 `build-album`을 다시 등록(다시 만들기). 앨범이 `building`·`done`이면 아무것도 안 하고 `202`. 처음이면 `status=done`, `harvested_at`, 앨범 문서 `building` 생성, `build-album` 작업 등록, `active_cultivation_id` 비움 |
| `POST /records` | `{ record_id, record_date?, photos: [{ photo_id, path }] }` | `202 { record_id }` | **같은 `record_id`가 이미 있으면 그대로 `202`** (아래 "두 번 와도 안전하게"). 사진 1~5장, 경로가 `users/{uid}/records/{record_id}/` 아래인지 확인. `record_date`는 심은 날~오늘, 없으면 오늘. 문서 `analyzing` 생성 → `analyze-record`(`mode=full`) 등록 |
| `PATCH /records/{rid}` | `{ final_text, cover_index, step? }` | `200` | `draft`, `failed`, **`saved`** 에서. `step`이 오면 `stage_source=parent`. `draft`·`failed`면 `usable=false` 사진 삭제 후 `status=saved`. `saved`면 글·대표 사진·단계만 고친다(`saved_at`은 그대로). 어느 경우든 단계 재계산 함수 실행. 앨범이 이미 만들어진 재배면 앨범은 다시 만들지 않는다 |
| `POST /records/{rid}/retry` | `{ expected_run, photos? }` | `202` | `failed`, `needs_retake`, 또는 **멈춘 `analyzing`(`updated_at` 5분 넘게 그대로)** 에서만. 사진이 오면 교체하고 이전 사진 삭제. `mode=full` |
| `POST /records/{rid}/free` | `{ expected_run }` | `202` | `needs_retake` + `retake_reason=IRRELEVANT`에서만. `kind=free`, `mode=free` |
| `POST /records/{rid}/redraft` | `{ expected_run }` | `202` | `draft`이고 `redraft_count<3`일 때만. `mode=redraft` |
| `DELETE /records/{rid}` | — | `204` | 사진 포함 삭제. 저장된 기록이었으면 단계 재계산 |
| `DELETE /me` | — | `202` | 사진·기록·재배·앨범·사용자 문서 삭제, Firebase 계정 삭제 |
| `POST /cultivations/{cultivationId}/activity-recommendations` | 본문 없음 | `200` | Firebase ID 토큰 필수. 재배가 없으면 `404 NOT_FOUND`, 종료됐으면 `409 CULTIVATION_ENDED`. 추천 시 `suggested`와 활동을 반환하고, 아직 일정 전이면 `not_due`와 다음 추천일을 반환 |

### 가족 활동 추천

`POST /cultivations/{cultivationId}/activity-recommendations`는 부모와 아이가 집에서 함께할 선택형 활동을 추천한다. 인증 헤더 외 요청 본문은 없다. 현재 KST 날짜, 재배 단계, 아이 연령, 해당 재배의 저장된 기록에 포함된 활동과 이전 추천을 참고한다. Gemini는 식물 관리법을 만들지 않는다. 추천은 `docs/03-data-model.md`의 `activity_recommendations/{activityId}`에 회차별 한 번 저장한다.

심은 날부터 4일째까지 첫 회차(`slot-0`)를 요청할 수 있다. 5일째부터는 5일마다 새 회차가 시작된다. 첫 화면에서 자동으로 추천을 표시하려면 앱이 화면 진입 시 추천 API를 호출한다.

일정 목록에는 `scheduledDate`(KST)를 활동 날짜로, `title`을 가족 활동 제목으로 사용할 수 있다. 상세에 표시할 내용은 `description`과 `childQuestion`이다. 같은 재배의 같은 회차는 같은 `activityId`를 반환하므로, 목록의 중복은 재배 ID와 `activityId` 조합으로 구분한다. API는 현재 회차만 반환하며, 재배 문서의 `schedule`에는 추천을 추가하지 않는다.

새 추천 생성에는 배포 시 확정한 `GEMINI_LOCATION` 설정이 필요하다. 설정이 비어 있으면 Gemini에 요청을 전송하기 전에 생성이 실패하고 기존 `502 ACTIVITY_RECOMMENDATION_FAILED` 응답을 반환한다.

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
    "activityId": "slot-0",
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

### `POST /cultivations` (S3 재배 시작)

```json
{ "kit_id": "cheongchima_lettuce", "planted_at": "2026-12-01" }
```
→ `201`
```json
{ "cultivation_id": "cul_7Hq2LmZ9" }
```
진행 중인 재배가 있으면 → `409`
```json
{ "error": { "code": "ACTIVE_EXISTS", "message": "진행 중인 재배가 있어요" } }
```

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

### `PATCH /records/{rid}` (S7 [저장])

```json
{ "final_text": "하윤이가 오늘 틔운을 가만히 들여다봤어요. 잎이 어제보다 조금 커진 것 같다며 손가락을 대 봤어요. \"엄마, 내 손톱만 해!\" 내일은 잎이 몇 장인지 같이 세어 보기로 했어요.", "cover_index": 0 }
```
부모가 단계 칩을 고쳤을 때만 `"step": "sprout"`처럼 `step`을 더한다. → `200` (본문 없음). 문서는 `03-data-model.md` 예시 ⑤가 된다.

### `POST /records/{rid}/redraft` (S7 [다시 쓰기])

```json
{ "expected_run": 1 }
```
→ `202`. 문서가 `analyzing`(`progress: "writing"`), `analysis_run: 2`가 되고(`redraft_count`는 워커가 +1, `05-agent.md`) 작업 `rec-Xk3pQ9aB2cD4eF6g-2`가 등록된다. `retry`·`free`도 같은 모양(`retry`는 사진 교체 시 `photos`를 더함).

### 내부: `POST /tasks/analyze-record` (Cloud Tasks → 워커)

```json
{ "uid": "uid_demo01", "record_id": "Xk3pQ9aB2cD4eF6g", "mode": "full", "run": 1 }
```
작업 이름 `rec-Xk3pQ9aB2cD4eF6g-1`. 워커는 처리 결과와 관계없이 `200`을 돌려준다 (다시 시도할 오류만 `500`).

## 내부 API (`/tasks/*`, OIDC 토큰 필수)

| 경로 | 요청 | 호출자 | 하는 일 |
|---|---|---|---|
| `POST /tasks/analyze-record` | `{ uid, record_id, mode, run }` | Cloud Tasks | 일기 그래프 실행 (`05-agent.md`) |
| `POST /tasks/build-album` | `{ uid, cultivation_id }` | Cloud Tasks | 앨범 그래프 실행 |
| `POST /tasks/daily-push` | `{}` | Cloud Scheduler 19:00 KST | 가이드 푸시 (Expo Push API) |
| `POST /tasks/cleanup` | `{}` | Cloud Scheduler 03:00 KST | (여유 되면) 저장 안 된 7일 지난 기록 삭제 |

## 대기열 (`server/app/services/queue.py`)

```python
async def enqueue(task: str, payload: dict, name: str | None = None):
    if settings.LOCAL:            # 개발 PC에서만 True
        asyncio.create_task(run_task(task, payload))
    else:                         # 배포 환경은 항상 여기
        cloud_tasks.create_task(url=f"{WORKER_URL}/tasks/{task}", payload=payload, oidc=TASKS_SA_EMAIL,
                                name=name)  # analyze-record면 f"rec-{record_id}-{run}". ALREADY_EXISTS는 성공으로 처리
```

## 같은 작업이 두 번 와도 안전하게 (분석 회차)

기록마다 **분석 회차 `analysis_run`** 을 둔다 (`03-data-model.md`). 새 분석을 시작할 때만 +1 하고, 분석 작업 이름은 항상 **`rec-{record_id}-{analysis_run}`** 이다.
- 같은 요청이 네트워크 문제로 다시 오면 → 회차가 그대로 → **같은 이름** → Cloud Tasks가 "이미 있음"으로 막는다 (서버는 이를 성공으로 본다)
- 재촬영·자유 기록·다시 쓰기·멈춤 복구는 새 분석 → 회차 +1 → **새 이름** → 막히지 않는다

Cloud Tasks는 완료·삭제된 작업 이름도 한동안 기억하므로, 이름에 회차를 넣지 않으면 두 번째 분석 등록이 거절된다. 회차는 Firestore 자동 id 뒤에 붙으므로 이름이 고르게 퍼진다.

### 요청별 규칙

| 요청 | 회차 | 처리 |
|---|---|---|
| `POST /records` (처음) | 1 | 트랜잭션으로 문서가 **없을 때만** `analyzing` + `analysis_run=1` 생성 → `rec-{rid}-1` 등록 |
| `POST /records` (같은 `record_id` 다시) | 그대로 | 문서가 `analyzing`이면 같은 이름 `rec-{rid}-{run}`으로 **등록만 다시 시도**. 다른 상태면 아무것도 안 함. 둘 다 `202 { record_id }` (결과는 앱이 Firestore 구독으로 받음) |
| `retry` · `free` · `redraft` | 조건 맞으면 +1 | 요청에 앱이 본 회차 `expected_run`을 담는다. `analysis_run == expected_run`이고 상태 조건이 맞으면 트랜잭션으로 `analyzing` + 회차 +1 → 새 이름 등록. **`analysis_run > expected_run`이면 이미 처리된 같은 요청**: 지금 `analyzing`이면 현재 회차 이름으로 등록만 다시 시도, 아니면 아무것도 안 함. 둘 다 `202` |

### 꼭 확인할 두 경우

| 경우 | 흐름 | 작업 이름 |
|---|---|---|
| ① 작업 등록이 실패한 뒤 같은 요청이 다시 옴 | `POST /records` → 문서 생성 성공, 등록 실패 → 앱이 같은 `record_id`로 재시도 → 문서가 `analyzing`이므로 등록만 다시 | **같은 이름** `rec-{rid}-1` (처음 시도가 사실 성공했어도 중복 없음) |
| ② 분석이 끝난 뒤 [다시 쓰기] | `draft`(회차 1) → `redraft { expected_run: 1 }` → 회차 2, `analyzing` | **새 이름** `rec-{rid}-2` (이름 충돌 없음). 이 요청이 네트워크로 한 번 더 와도 `expected_run=1 < 2`라 새 회차를 만들지 않음 |

### 멈춘 기록 복구

앱이 재시도 전에 꺼져 작업이 끝내 등록되지 않을 수도 있다. `analyzing`인데 `updated_at`이 5분 넘게 그대로면 S7이 "시간이 오래 걸리고 있어요" + [다시 시도]를 보여주고, `POST /records/{rid}/retry`가 이 경우도 받아 회차 +1로 새 작업을 등록한다. 늦게 살아난 이전 회차 작업의 결과는 아래 워커 규칙으로 버려진다.

### 워커: 지금 회차의 결과만 한 번 저장

Cloud Tasks는 드물게 같은 작업을 두 번 보낸다. 작업 요청에는 `run`이 들어 있다.
1. 시작할 때 기록이 `analyzing`이고 `analysis_run == run`인지 확인. 아니면 아무것도 하지 않고 `200`
2. 진행 표시(`progress`)와 최종 결과(`draft`, `needs_retake`, `failed`) 쓰기는 **트랜잭션 안에서 같은 조건을 다시 확인**한 뒤에만 한다. 조건이 깨졌으면(이미 다른 실행이 저장했거나 새 회차가 시작됨) 버리고 `200`
3. 마지막 시도(`X-CloudTasks-TaskRetryCount` = 2)에서도 실패하면 같은 조건으로 `status=failed`와 `error`를 기록한다

앨범 작업(`build-album`)은 재배당 하나라 이름 없이 등록하고, 워커는 앨범이 `building`일 때만 실행하며 `done` 저장도 같은 조건을 트랜잭션으로 확인한다.
