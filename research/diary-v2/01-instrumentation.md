# Phase 1 · 성능 계측과 기준선 준비

- 작성 2026-12-17 · 워크트리 `diary-v2` · 브랜치 `feat/diary-quality-v2` · 기준 커밋 `333506a`(운영 리비전 `00025-sof`와 같은 코드)
- 범위: 사진 등록부터 일기 초안 저장까지 서버 구간을 정확히 잴 수 있게 계측 코드와 집계 스크립트를 만든다. **품질과 속도는 바꾸지 않았다.** 프롬프트, 단계 판정, 검증 규칙, 재시도, 안전성 검사, 모델·파라미터, Firestore 필드, API 계약은 그대로다.
- 이번 단계에서 하지 않은 일: 실제 Gemini·Vision 호출, 운영 Firestore 접근, 배포, 환경 변수 변경, 앱 수정, 커밋.
- 이 문서의 숫자 중 **실측**은 로컬 단위 테스트와 마이크로 벤치마크 결과뿐이다. 모의 로그로 만든 집계 결과는 실제 성능이 아니다.

## 1. 요약

| 항목 | 상태 |
|---|---|
| 서버 계측 | `DIARY_TIMING_LOG=true`일 때만 켜진다. 기본은 꺼짐. 요청 하나(API 기록 생성 1건, 워커 분석 시도 1회)마다 JSON 한 줄을 stdout에 남긴다 |
| API ↔ 워커 연결 | 개인정보 없는 추적 id(`trace`)를 양쪽이 같은 규칙으로 각자 계산한다. API 계약·Firestore·Cloud Tasks 본문은 바꾸지 않았다 |
| 집계 | `eval/perf_report.py`. 내려받은 로컬 JSON/JSONL만 읽는다 |
| 테스트 | 서버 165개 실행 = 160 통과 + 5 skipped(변경 전 131개 실행 = 126 통과 + 5 skipped, 신규 34개 모두 통과). 평가 17개 실행·17 통과(기존 4 + 신규 13). 실패 0. 계측을 켠 채로 서버 전체를 돌려도 같은 결과. Phase 1.1 이후 수치는 `02-draft-quality.md` 1절 |
| 기존 동작 | 계측을 켜도 꺼도 저장 값이 같다(테스트). OpenAPI 스키마는 HEAD와 바이트 단위로 같다 |
| 오버헤드 | 꺼짐 0.29µs/구간, 켜짐 2.23µs/구간(로컬 마이크로 벤치마크). 워커 1회 약 45구간이라 0.1ms 수준 |
| 실측 준비 | 코드는 준비됐다. 운영에서 재려면 **계측 포함 리비전 배포 + 환경 변수 + 테스트 기록 생성**(운영 Firestore 쓰기, Gemini·Vision 유료 호출)이 필요하다. 모두 승인 대상이다(7절) |

## 2. 변경한 파일과 함수

| 파일 | 변경 | 동작 영향 |
|---|---|---|
| `server/app/services/timing.py` (새 파일) | `trace`, `span`, `annotate`, `annotate_lazy`, `set_attr`, `set_result`, `set_trace_id`, `increment`, `record_usage`, `trace_id_for`, `request_started` | 없음. 꺼져 있으면 ContextVar 조회 한 번 하고 끝난다 |
| `server/app/routers/records.py` | `create_record()`에 `started_ns` 의존성 추가 후 본문을 `_create_record()`로 옮김(로직 그대로). `consent`·`ensure_existing`·`validate_photos`·`create_tx`·`enqueue` 구간. `_validate_uploaded_photos()`에 사진별 `storage_metadata`. `_enqueue_record_analysis()`에서 추적 id 설정 | 응답·예외·상태 코드 같음. OpenAPI 같음 |
| `server/app/routers/tasks.py` | `analyze_record_task()`에 `started_ns` 의존성, 워커 trace 시작(재시도 횟수 포함) | 같음 |
| `server/app/services/analysis.py` | `process_analysis_job()`은 trace를 열고 기존 본문 `_process_analysis_job()`을 부른다. `graph` 구간, 결과 라벨(`failed`·`error_retryable`·`cancelled`) | 반환값·예외·실패 저장 같음 |
| `server/agent/graph.py` | 노드별 세부 구간(아래 3절), `draft_retry_reason()`(피드백 문구 → 짧은 코드), `_annotate_draft_check()`, 노드 래퍼 `_timed()`를 `add_node`에서만 적용 | 노드 함수 자체는 그대로라 노드를 직접 부르는 기존 테스트에 영향 없음. 래퍼는 반환 dict를 그대로 돌려준다 |
| `server/agent/vision.py` | `image_inspect`·`vision_safe_search`·`vision_face` 구간, Gemini 호출 뒤 `record_usage(response)`, 사진 수·바이트 기록 | 반환값·예외 같음. 모델·설정·프롬프트 같음 |
| `server/tests/test_timing.py` (새 파일) | 34개 테스트 | — |
| `eval/perf_report.py` (새 파일) | 집계 스크립트 | — |
| `eval/tests/test_perf_report.py` (새 파일) | 13개 테스트 | — |

`understand.txt`, `write_draft.txt`, 설정 JSON, `models.py`, 앱 코드는 바꾸지 않았다. 새 패키지는 없다.

## 3. 측정 구간과 경계

### 3.1 원칙

- 시계: `time.perf_counter_ns()`(단조). 한 프로세스 안에서만 뺀다. 다른 프로세스 값끼리 빼지 않는다.
- `started_at_ms`(벽시계 epoch ms)는 API 로그와 워커 로그를 **대략** 맞춰 볼 때만 쓴다. 집계에서는 `approx_*`로 따로 표시한다.
- 잴 수 없는 구간은 0으로 쓰지 않는다. 구간 자체가 로그에 없고, 집계에서는 n에서 빠진다(`missing` 표에 센다).
- 상위 구간 = 하위 구간 합 + 나머지. 집계는 같은 깊이끼리만 더하고 나머지를 `unaccounted`로 따로 적는다.

### 3.2 FastAPI 의존성 경계 (`pre_route`)

FastAPI는 요청 본문을 읽은 뒤 의존성을 **선언 순서대로** 풀고, 그다음 본문 검증을 하고 라우트 함수를 부른다. 그래서 `request_started` 의존성을 인증 의존성 **앞에** 선언했다.

```
[Cloud Run 수신 → uvicorn → 본문 읽기]  ← 측정 안 됨
request_started()                         ← 시작 시각 기록 (async, 스레드 풀 안 씀)
require_user / require_task_caller        ┐
헤더·본문 검증                              ┘ pre_route
라우트 함수 진입 → trace 시작             ← 이후 구간
```

- `pre_route` = 인증(Firebase ID 토큰 검증 + 해지 확인 + 계정 삭제 확인 Firestore 읽기, 또는 워커 OIDC 검증) + 요청 검증. **인증만 따로 떼지 않았다.** 보안 코드를 건드리지 않기 위해서다. 요청 검증은 보통 1ms 미만이라 `pre_route`는 인증 시간의 상한으로 본다.
- 인증에 실패하면(401·403) 라우트에 들어가지 않으므로 **로그가 남지 않는다**. 보안 동작은 그대로다(테스트로 확인).
- 계측이 꺼져 있으면 `request_started()`는 `None`을 돌려주고 `pre_route`도 남지 않는다.

### 3.3 구간 표 (요청 항목 A~F 대응)

경로(`path`)는 부모 구간을 `/`로 이은 이름이다. 워커 쪽은 모두 `graph/` 아래에 있다.

| 요청 항목 | 구간 경로 | 비고 |
|---|---|---|
| **A. API** 기록 생성 전체 | trace `api_create_record`의 `duration_ms` | `pre_route` 포함, 응답 직렬화 이후는 제외 |
| 인증·보호자 동의 확인 | `pre_route`(인증), `consent`(`_require_consent` Firestore 읽기) | |
| 기존 기록 확인 | `ensure_existing` | 트랜잭션 |
| 사진 메타데이터 검증 | `validate_photos`, 사진별 `validate_photos/storage_metadata`(index) | 순차 |
| Firestore 기록 생성 | `create_tx` | 트랜잭션 재시도는 안에 포함 |
| Cloud Tasks enqueue | `enqueue` | 로컬 모드는 백그라운드 작업 생성 시간만 |
| **B. 워커** 요청 전체 | trace `worker_analysis`의 `duration_ms` | 시도(Cloud Tasks 재시도) 1회 = 1줄 |
| OIDC 검증 | `pre_route` | 위와 같은 이유로 본문 검증 포함 |
| 재시도 횟수 | `attrs.task_retry_count` (`X-CloudTasks-TaskRetryCount`) | |
| 그래프 전체 | `graph` | |
| 오류·실패 처리 | `result`, `attrs.error_code`, `attrs.error_type`(클래스 이름만) | 실패 저장(`_persist_failure`)은 `graph` 밖, 루트 나머지에 들어간다 |
| **C. Context Load** 사용자 조회 | `graph/load_context/user_get` | 앞에 `deletion_check`(계정 삭제 확인)도 있다 |
| 재배 정보 조회 | `graph/load_context/cultivation_get` | |
| 기존 기록 조회 | `graph/load_context/record_get`(이 기록), `graph/stage_gate/records_query`(같은 재배의 저장 기록, `records_count`) | |
| 비교 사진 후보 조회 | `graph/check_quality/comparison_query` | |
| 진행 상태 저장 | `…/progress_tx` (load_context·check_quality·understand_photos·write_draft 각각) | |
| **D. 사진 전처리** 사진별 다운로드 | `graph/check_quality/photo/photo_download` (`photo`에 index, `image_bytes`) | |
| 디코딩·정리 | `graph/check_quality/photo/image_sanitize` | |
| 밝기·선명도 | `graph/check_quality/photo/image_inspect` | |
| Vision 안전성 검사 | `graph/check_quality/photo/vision_safe_search` | |
| 이전 사진 다운로드 | `graph/check_quality/prev_photo/prev_photo_download` | |
| 이전 사진 안전성 검사 | `graph/check_quality/prev_photo/vision_safe_search` (+ `prev_photo/image_sanitize`) | |
| 전체 사진 검사 | `graph/check_quality` | `vision_client`(클라이언트 생성), `photos_tx`(검사 결과 저장) 포함 |
| **E. AI** 사진 분석 호출별 | `graph/understand_photos/gemini_understand` (`call`=`initial`·`safety_retry`, `image_count`, `image_bytes_total`, 토큰) | 프롬프트 파일 읽기·조립(1ms 미만)이 포함된다 |
| 사진 분석 재시도 | `gemini_understand` `call=safety_retry` 개수 + `task_retry_count` | SDK 내부 HTTP 재시도는 보이지 않는다 |
| 성장 단계 판단 | `graph/stage_gate` (`stage_trusted`) | 심은 날은 조회 없이 끝난다 |
| 로드맵 매칭 | `graph/match_roadmap` | 단계 보류 시 건너뛴다(구간 없음) |
| 일기 근거 구성 | `graph/write_draft/draft_request` | |
| 일기 작성 호출별 | `graph/write_draft/gemini_draft` (`call`, `attempt`, 토큰) | |
| 내부 재작성 횟수 | `attrs.auto_rewrites`, `attrs.draft_attempts` | |
| 재작성 사유 | `gemini_draft.retry_reason_code`(이번 호출을 부른 사유), `check_draft.retry_reason_code` | 코드 표는 4.3 |
| 검증·후처리 | `graph/check_draft` (`result`=`valid`·`retry`·`fail`) | |
| **F. 결과** 대표 사진 선정 | `graph/select_cover` | |
| 표정 분석 | `graph/understand_photos/vision_face` (아이 사진마다) | 앞의 `vision_client`는 두 번째 Vision 클라이언트 생성 |
| Firestore 결과 저장 | `graph/save_result/save_tx`, `graph/save_failed`, `graph/request_retake` | |
| 최종 그래프 시간 | `graph` | |
| 최종 상태 | `result` | 4.2 |

### 3.4 Gemini 호출 구분

| `call` | 뜻 |
|---|---|
| `gemini_understand` `initial` | 사진 분석 첫 호출 |
| `gemini_understand` `safety_retry` | 비교 사진 때문에 안전 차단됐을 때 비교 없이 다시 부른 호출 |
| `gemini_draft` `initial` | 일기 첫 호출(`full`·`free`) |
| `gemini_draft` `auto_rewrite` | `check_draft`가 돌려보낸 내부 재작성(2·3번째 시도) |
| `gemini_draft` `user_redraft` | 사용자가 [다시 쓰기]를 눌러 시작한 실행(`mode=redraft`)의 첫 호출. 그 뒤 내부 재작성은 `auto_rewrite` |

토큰은 `response.usage_metadata`가 있을 때만 `prompt_token_count`→`input_tokens`, `candidates_token_count`→`output_tokens`, `thoughts_token_count`→`thought_tokens`, `total_token_count`→`total_tokens`로 남긴다. 값이 하나도 없으면 `usage_missing: true`. 응답 본문은 남기지 않는다.

## 4. 로그 스키마 (`schema: 1`)

### 4.1 한 줄 예 (로컬 모의 실행, 일부 생략)

```json
{"severity":"INFO","message":"diary_timing","event":"diary_timing","schema":1,
 "kind":"worker_analysis","trace":"3f97eb7a90ad9e08","started_at_ms":1797486532220,
 "duration_ms":21.793,"result":"draft",
 "attrs":{"process_age_s":0,"mode":"full","task_retry_count":0,"photo_count":2,"comparison":false,
          "draft_attempts":2,"auto_rewrites":1},
 "spans":[{"stage":"record_get","path":"graph/load_context/record_get","depth":3,
           "start_ms":1.427,"duration_ms":0.013,"ok":true}, "..."],
 "spans_dropped":0,"attrs_dropped":0}
```

워커 1회(사진 2장, 재작성 1회) 약 6.2KB·44구간. 구간은 **끝난 순서**로 쌓인다(자식이 부모보다 먼저).

| 필드 | 뜻 |
|---|---|
| `kind` | `api_create_record` 또는 `worker_analysis` |
| `trace` | 추적 id(16자리 16진수). 기록을 만들지 않은 API 요청(오류, 이미 있음)은 `null` |
| `started_at_ms` | 시작 벽시계(epoch ms). `pre_route`가 있으면 그 시작 |
| `duration_ms` | trace 전체(단조 시계) |
| `result` | 4.2 |
| `attrs` | 허용 키만. 값은 숫자, 불리언, `^[A-Za-z0-9_.:-]{1,64}$` 문자열만 |
| `spans[]` | `stage`, `path`, `depth`, `start_ms`(trace 시작 기준), `duration_ms`, `ok`, 실패 시 `error_type`, 구간 속성 |
| `spans_dropped` | 200구간을 넘거나, trace가 이미 끝난 뒤 들어온 구간 수 |
| `attrs_dropped` | 허용하지 않은 키·값이라 버린 수. 0이 아니면 계측 코드를 점검한다 |

허용 키: `mode, attempt, call, photo_count, image_count, image_bytes, image_bytes_total, index, input_tokens, output_tokens, thought_tokens, total_tokens, usage_missing, result, retry_reason_code, error_code, error_type, retake_reason, task_retry_count, draft_attempts, auto_rewrites, stage_trusted, records_count, comparison, usable, outcome, http_status, process_age_s`.

`process_age_s`: 이 프로세스가 계측 모듈을 불러온 뒤 지난 초. 바뀌지 않는 모듈 상수와의 차이라 요청 상태를 전역에 두지 않는다. 작으면 인스턴스가 막 뜬 직후 요청이다(5.4).

### 4.2 `result` 값

| kind | 값 | 뜻 |
|---|---|---|
| API | `accepted` | 202 응답. `attrs.outcome`: `created`, `resume`, `already_exists`, `enqueue_existing` 등 |
| API | `error` | 예외. `error_code`(예: `CONSENT_REQUIRED`), `http_status` |
| 워커 | `draft` | 초안 저장 성공 |
| 워커 | `needs_retake` | 재촬영 요청 저장. `retake_reason` |
| 워커 | `failed` | 실패 저장. `error_code`: `AI_ERROR`·`TIMEOUT`·`AI_BLOCKED`·`CONSENT_REQUIRED`·`INTERNAL` |
| 워커 | `error_retryable` | 예외로 Cloud Tasks가 다시 보낼 시도(재시도 횟수 2 미만) |
| 워커 | `cancelled` | 기록이 바뀌었거나(다른 실행, 삭제, 재배 종료) 저장 조건이 맞지 않아 아무것도 쓰지 않음 |

### 4.3 재작성 사유 코드

`check_draft`가 돌려준 피드백 문구를 문구 원문 없이 코드로 바꾼다(`graph.draft_retry_reason`).

| 코드 | 피드백 |
|---|---|
| `empty` | 초안이 비어 있음 |
| `too_long` | 1,200자 초과 |
| `banned` | 금지 표현 |
| `day_count` | 근거 없는 며칠째 표현 (`DAY_COUNT_FEEDBACK`) |
| `growth` | 근거 없는 성장 표현 (`GROWTH_FEEDBACK`) |
| `absent_child` | 사진에 없는 아이 문장만 남음 |
| `other` | 위에 없는 새 문구(코드 표를 갱신해야 한다는 신호) |

### 4.4 남기지 않는 값

uid, record_id, record_instance_id 원문, 아이·가족 이름, 사진 경로·URL, 일기 본문, 보호자 메모, 프롬프트, Gemini 요청·응답, 예외 메시지(클래스 이름만), 토큰, 서비스 계정 정보. 허용 목록 방식이라 새 계측 코드가 실수로 넘겨도 버려진다. 테스트로 확인했다(`test_full_run_records_every_stage_without_private_values`, `test_disallowed_keys_and_unsafe_values_are_dropped`, API 테스트).

**Phase 1.1에서 고침:** 기존 `analysis.py`(분석 실패, 실패 저장 실패)와 `queue.py`(로컬 분석 작업 실패)의 오류 로그가 `record_id` 원문을 남기던 것을 4.5의 추적 id로 바꿨다(예: `Record analysis failed (trace 3f97eb7a90ad9e08, run 1, RuntimeError)`). 앨범 로컬 작업 로그의 `cultivation_id`는 분석 경로가 아니라 그대로 두었다.

### 4.5 추적 id

```
trace = sha256("diary-timing\0" + record_instance_id + "\0" + run + "\0" + mode)[:16]
```

- API는 `_enqueue_record_analysis()`에서, 워커는 작업 본문(`AnalyzeRecordTask`)에서 같은 값을 각자 계산한다. Cloud Tasks 본문·헤더·Firestore를 바꾸지 않는다.
- `record_instance_id`는 기록마다 새로 만드는 임의 값(uuid4)이라 id만으로 사용자를 알 수 없다. Firestore 접근 권한이 있는 사람은 역으로 맞춰 볼 수 있다(디버깅에 필요한 성질).
- 같은 실행의 Cloud Tasks 재시도는 같은 trace를 쓴다. 집계는 `started_at_ms` 순으로 시도를 묶는다.
- 사용자 [다시 쓰기]·[다시 시도]·[자유 기록] API는 이번에 계측하지 않았다(워커만). 그 워커 실행도 각자 trace를 가진다.

### 4.6 동시 요청 분리

- 요청 상태는 `ContextVar` 두 개(현재 trace, 현재 구간)에만 둔다. asyncio 작업마다 문맥이 따로이고, `asyncio.to_thread`와 LangGraph 노드 실행은 문맥을 복사해 넘긴다(LangGraph 1.2.25에서 노드가 같은 문맥을 보는 것을 확인).
- 같은 trace에 여러 스레드가 구간을 넣을 때를 대비해 trace마다 잠금을 둔다.
- 로컬 모드(`LOCAL=true`)는 API 요청 안에서 만든 백그라운드 작업이 API 문맥을 물려받는다. 종류가 다르면 새 trace를 열고 부모 구간을 비워서 섞이지 않는다(테스트).

## 5. 활성화·집계·실측 절차

### 5.1 켜고 끄기

- 켜기: 환경 변수 `DIARY_TIMING_LOG=true`(또는 `1`). 끄기: 변수를 지우거나 다른 값. 기본은 꺼짐.
- trace를 시작할 때마다 읽으므로 로컬에서는 프로세스를 다시 띄울 필요가 없다. Cloud Run은 환경 변수를 바꾸면 새 리비전이 된다.
- **운영 `.env`·Cloud Run 설정은 이번에 바꾸지 않았다.** 운영에서 켜는 명령은 승인 뒤에만 쓴다(참고용, 실행하지 않음):

```bash
# 승인 뒤에만. 계측 코드가 들어간 이미지가 먼저 배포돼 있어야 의미가 있다.
gcloud run services update <service> --region <region> --update-env-vars DIARY_TIMING_LOG=true
gcloud run services update <service> --region <region> --remove-env-vars DIARY_TIMING_LOG
```

### 5.2 로그 내려받기 (승인 뒤, 읽기 전용)

```bash
gcloud logging read 'jsonPayload.event="diary_timing" AND timestamp>="2026-12-18T00:00:00Z"' \
  --project <project> --format=json --limit 5000 > perf-raw.json
```

받은 파일에는 개인정보가 없지만, 같은 명령에 다른 필터를 쓰면 다른 로그(기존 오류 로그의 record_id 등)가 섞일 수 있다. 위 필터를 그대로 쓰고, 파일은 저장소에 올리지 않는다.

### 5.3 로컬 집계

```bash
python eval/perf_report.py perf-raw.json [more.jsonl ...] [--json eval/results/perf-20261218.json]
```

- 입력: diary_timing 한 줄 그대로, Cloud Logging 항목(`jsonPayload` 안), JSON 목록·객체 하나·JSONL 모두 된다. 다른 로그는 세고 건너뛴다. 깨진 줄, 스키마가 다른 줄, 중복 줄은 각각 센다.
- 백분위수: **nearest-rank**. 정렬 뒤 `ceil(p/100 × n)`번째(1부터). 보간하지 않는다. Phase 0의 QA 16회 P90 16.79초와 같은 방식이다(테스트로 확인).
- 출력:
  - API: 결과·outcome별 건수, 전체와 accepted 분포, 깊이 1 구간 표, `unaccounted`
  - 워커 시도: 결과별 건수와 분포(실패·재촬영·재시도 대기도 따로), 사진 수별(1·2·3+), 이전 기록 유무별(`records_count`), 비교 사진 유무별, 프로세스 나이별, mode별, 노드 표(`graph/` 바로 아래), 전체 경로 표, `graph`·루트 `unaccounted`
  - 재작성: 재작성 있는 시도/전체 draft 시도 비율, 있음·없음 시간 비교, 사유 분포
  - Gemini: 호출 라벨별 횟수·실패·시간·토큰 합과 평균·`usage_missing`, 시도당 호출 수
  - 요청 단위: 최종 상태 분포와 분류별 비율(분모 명시), 로그 범위(API만·워커만·둘 다·trace 없음), 완료 뒤 중복 시도 수, 상태별 워커 합계 시간, **근사** API 시작→워커 끝, **근사** API 끝→워커 시작(음수 건수 따로). 상태 규칙은 `02-draft-quality.md` 1.1절
  - 누락된 측정: 워커 로그 없는 API, API 로그 없는 워커(`full`), `pre_route`·`graph`·`gemini_*` 구간 없는 시도, 결과 없는 시도, 구간·속성 버림
- 실패와 미완료를 성공 통계에서 빼서 숨기지 않는다. 결과별로 따로 보이고, 건수와 비율이 같이 나온다.
- `--json`은 `result_files.write_result_keeping_existing`을 써서 있는 파일을 덮어쓰지 않는다.

### 5.4 큐 대기와 콜드 스타트

- Cloud Tasks가 작업을 만든 시각은 워커가 알 수 없다. `X-CloudTasks-TaskETA`는 **예약 시각**이지 생성 시각이 아니므로 쓰지 않았다. 그래서 큐 대기 시간은 보고하지 않는다. 대신 `API 끝(started_at_ms + duration_ms) → 첫 워커 started_at_ms`의 벽시계 차이를 `approx_api_end_to_worker_start_ms`로 내고, **큐 대기 시간이 아니라고** 표시한다. 인스턴스 간 시계 차이와 워커 `pre_route` 이전 수신 시간이 섞여 음수가 나올 수 있다. 음수는 0으로 바꾸지 않고 건수를 따로 세며, 0 이상 값만의 분포와 음수 포함 전체 분포를 나눠 낸다.
- 콜드 스타트: 최소 인스턴스 1이라 드물다. `process_age_s < 60`이면 `near_cold_start`로 따로 센다(기준은 `COLD_AGE_S`). 컨테이너 시작·앱 import 시간 자체는 앱 로그로 잴 수 없다. 필요하면 Cloud Run 요청 로그(`httpRequest.latency`)와 시작 로그를 같은 시간대로 같이 본다.

## 6. 테스트 결과

명령(작업 트리 `diary-v2`, 메인 폴더 가상환경 Python 3.12.14):

```bash
cd server && env -u GOOGLE_APPLICATION_CREDENTIALS PYTHONPATH=. GCP_PROJECT= GEMINI_LOCATION= GEMINI_MODEL= \
  <venv>/bin/python -m unittest discover -s tests -p "test_*.py"
<venv>/bin/python -m unittest discover -s eval/tests
```

| 묶음 | 결과 |
|---|---|
| 서버 전체 (변경 전) | 131 실행: 126 통과, 5 skipped, 실패 0 |
| 서버 전체 (변경 후) | **165 실행: 160 통과, 5 skipped, 실패 0** (신규 34개 모두 통과. skipped 5는 기존 테스트, 계측과 무관) |
| 서버 전체, `DIARY_TIMING_LOG=true`로 실행 | 165 실행: 160 통과, 5 skipped, 실패 0 |
| 평가 (변경 전) | 4 실행: 4 통과 |
| 평가 (변경 후) | **17 실행: 17 통과** (신규 13) |
| OpenAPI 스키마 | HEAD와 바이트 단위로 같음 (31,017 bytes) |

필수 테스트 대응 (외부 API 호출 없음. 그래프 테스트는 실제 `diary_graph`를 FakeStore·가짜 Storage·가짜 Vision·가짜 Gemini로 돈다):

| # | 항목 | 테스트 |
|---|---|---|
| 1 | 성공 시 시간 기록 | `TimingCoreTests.test_success_records_trace_and_span_durations`, `GraphInstrumentationTests.test_full_run_records_every_stage_without_private_values` |
| 2 | 예외 시 시간 기록 | `test_exception_is_timed_and_reraised_unchanged`, `ProcessFailureTests.*` |
| 3 | 원래 예외·반환값 보존 | `test_exception_is_timed_and_reraised_unchanged`(같은 예외 객체), `test_return_value_passes_through`, API·워커 응답 코드 테스트 |
| 4 | 비활성화 시 기존 동작 | `DisabledTests.test_disabled_keeps_behaviour_and_writes_nothing`, `test_same_updates_with_and_without_timing`, 계측 켠 채 서버 165개 실행(160 통과, 5 skipped) |
| 5 | 개인정보 미노출 | `test_full_run_records_every_stage_without_private_values`, `test_disallowed_keys_and_unsafe_values_are_dropped`, `test_create_record_spans_and_pre_route_auth` |
| 6 | 사진 여러 장 | `test_multiple_photos_are_timed_per_photo` |
| 7 | usage_metadata 누락 | `UsageMetadataTests.*`, `test_missing_usage_metadata_does_not_change_result` |
| 8 | 내부 재작성 횟수 | `test_internal_rewrites_are_counted_with_reason` |
| 9 | 사용자 다시 쓰기 vs 자동 재작성 | `test_user_redraft_is_separate_from_auto_rewrite`, 평가 `test_user_redraft_counted_separately` |
| 10 | 재촬영·실패 경로 | `test_retake_path`, `test_draft_failure_after_three_attempts`, `ProcessFailureTests.*`, `test_worker_retryable_response_unchanged` |
| 11 | 동시 요청 분리 | `ConcurrencyTests.test_threads_do_not_mix_traces`, `test_async_tasks_with_to_thread_do_not_mix`, `test_trace_of_other_kind_starts_fresh_without_inherited_parent` |
| 12 | JSON·JSONL 집계 | 평가 `LoadTests.*`, `MainTests` |
| 13 | 평균·중앙값·P90·P95 | 평가 `PercentileTests.*` |
| 14 | 누락 로그·불완전 요청 | 평가 `test_failures_and_incomplete_are_counted_not_dropped`, `test_missing_measurements` |
| 15 | 기존 서버 회귀 | 기존 131개 실행 중 126 통과, 5 skipped(변경 전과 같음) |
| 16 | 기존 평가 테스트 | 기존 4개 실행·4 통과 |

그 밖에: 계측 코드 오류(출력 실패, 정리 함수 예외)가 작업을 깨지 않음, 구간 200개 상한, 같은 종류 trace 재사용(한 줄만 출력), 인증 없는 요청은 여전히 401이고 로그 없음, 워커 라우트가 trace를 열고 `process_analysis_job`이 이어 쓰는지, `pre_route`가 인증 의존성 시간을 포함하는지(인증을 30ms 늦춘 가짜로 확인).

## 7. 실제 성능 측정 계획 (이번 단계에서는 실행하지 않음)

### 7.1 무엇이 필요한가

현재 운영(`00025-sof`)에는 계측 코드가 없다. 서버 구간을 실측하려면 아래 중 하나가 필요하고, 모두 **운영 변경이라 승인 대상**이다.

| 방법 | 필요한 것 | 장단점 |
|---|---|---|
| ① 계측 리비전 배포 | 이 브랜치의 계측 코드만 담은 이미지 배포 + `DIARY_TIMING_LOG=true` | 가장 정확. 코드 동결 예외 결정 필요. 롤백은 `00025-sof`로 트래픽 이동 |
| ② 계측 없이 앱 화면 녹화만 | 발표 폰 화면 녹화 + 기록 문서의 `created_at`·`updated_at` | 운영 코드 변경 없음. 서버 구간을 나눌 수 없다. Phase 0 방식과 같다 |

권장: **② 먼저(기준선, 코드 변경 없음) → 동결 예외가 승인되면 ①로 구간 분해.** 둘 다 운영 Firestore에 테스트 기록을 만들고 Gemini·Vision을 부르므로 실행 자체를 승인받는다. 시연 계정·시연 재배는 쓰지 않는다(재배 종료 금지 메모). 측정용 테스트 계정과 측정용 재배를 따로 쓴다.

### 7.2 버튼 → 초안 표시 (앱 수정 없음)

- 발표용 실제 기기에서 화면 녹화(60fps 권장, 최소 30fps). 시작 = [등록] 버튼이 눌린 표시가 처음 보이는 프레임, 끝 = 초안 본문이 처음 보이는 프레임. 프레임 번호 차이 ÷ fps.
- 같은 시각에 서버 로그(①이면)와 기록 문서 시각을 함께 남겨, 앱 구간(사진 축소·업로드·POST) = 전체 − 서버 구간으로 추정한다. 앱 구간은 **추정**이라고 적는다.
- 네트워크: 발표장과 비슷한 조건(같은 Wi-Fi 또는 LTE)을 기록해 둔다. 조건을 섞지 않는다.

### 7.3 조건과 실행 횟수

| 조건 | 구분 방법 | 최소 | 권장 |
|---|---|---|---|
| 사진 1장, 이전 기록 있음 (시연 주 장면) | `photo_count=1`, `records_count>0` | 20 | 30 |
| 사진 2장 이상, 이전 기록 있음 | `photo_count≥2` | 10 | 20 |
| 사진 1장, 첫 기록(심은 날 다음 첫 기록) | `records_count=0` | 10 | 15 |
| [다시 쓰기] | `mode=redraft` | 10 | 15 |
| 콜드 스타트 근처 | `process_age_s<60` | 관찰만 | 일부러 만들지 않는다(최소 인스턴스 설정 변경 필요) |

- nearest-rank P90은 n=20에서 18번째, n=10에서 9번째 값이다. 목표 판정(P90 ≤ 15초)은 n≥20인 조건으로만 한다. n=10 조건은 참고값.
- 같은 사진 묶음을 반복하면 Gemini 결과가 비슷해져 재작성률이 치우친다. 시연 시나리오 사진(생성 이미지)과 held-out 생성 이미지를 돌려 쓰되 **실제 가족 사진은 쓰지 않는다.**
- 요청 사이 간격 20초 이상(같은 인스턴스 동시 처리 영향을 줄인다). 동시성 테스트는 이번 목표가 아니다.

### 7.4 예상 외부 호출 수 (요청 1건, 사진 N장, 아이 사진 K장, 일기 시도 R회, 비교 사진 있음)

Phase 0 4.1절 그대로다: Gemini `1 + R`, Cloud Vision `N + 1 + K`(SafeSearch N + 이전 사진 1 + 얼굴 K), Storage 다운로드 `N + 1`, Firestore 단건 읽기 4 + 조회 2 + 트랜잭션 `5 + R`. [다시 쓰기]는 Gemini `R`만(사진 검사·분석 없음).

R은 held-out에서 재작성 16%(Phase 0 [실측])이므로 평균 약 1.16~1.2회로 예상한다 [추론]. 실측은 `gemini.calls_per_attempt`로 확인한다.

### 7.5 비용 산정에 필요한 입력

| 입력 | 어디서 |
|---|---|
| Gemini 입력·출력·생각 토큰(호출 라벨별 합) | `perf_report` `gemini.by_call.*.input_tokens/output_tokens/thought_tokens` |
| Gemini 호출 수 | 같은 표 `calls` |
| Vision 단위 수 | `vision_safe_search`·`vision_face` 구간 개수(`worker.paths`) |
| Cloud Run 처리 시간 | 워커 `duration_ms` 합 + API `duration_ms` 합 |
| 단가 | `gemini-3.1-flash-lite`·Cloud Vision·Cloud Run의 **측정 시점 공식 가격표**(이 문서는 가격을 적지 않는다) |
| 실행 계획 | 7.3 권장 합계 약 80건 + 재시도 |

### 7.6 기존 평가 데이터 재사용

- `eval/run_demo_sequence.py`, held-out 묶음은 생성 이미지라 측정 입력으로 다시 쓸 수 있다. 다만 이 스크립트는 그래프를 돌지 않고 `understand_photos`·`draft_diary`를 직접 부르므로 **지금은 계측 로그가 나오지 않는다**(trace가 없으면 아무것도 하지 않는다). 로컬에서 Gemini 구간만 재려면 스크립트가 각 장면을 `timing.trace`로 감싸야 한다. Phase 2 이후 승인받고 붙인다(유료 호출).
- Phase 0의 로컬 Gemini 1차 호출 785건(중앙 1.79 · P90 6.47 · P95 9.96초)은 개발 PC → Gemini 경로라 Cloud Run 경로와 다르다. 비교 기준이 아니라 참고값으로만 쓴다.

### 7.7 로컬 평가와 실제 환경의 차이

| 항목 | 로컬 평가 | 실제 |
|---|---|---|
| 네트워크 | 개발 PC → Vertex | Cloud Run → Vertex·Firestore·Storage(같은 클라우드) |
| Firestore·Storage | 없음(모의) | 트랜잭션·다운로드 실제 지연 |
| Cloud Tasks | 없음 | 큐 대기, 재시도 |
| 인증 | 없음 | Firebase ID 토큰 해지 확인, OIDC 공개키 조회 |
| 앱 | 없음 | 사진 축소, 업로드(Phase 0 운영 1건에서 3.7초), 실시간 구독 |
| 동시성 | 1건씩 | concurrency 80, CPU 1 |

## 8. 측정하지 못하는 구간

| 구간 | 이유 | 대안 |
|---|---|---|
| 앱: 버튼, 사진 축소, Storage 업로드, POST 왕복, 구독 도착, 화면 그리기 | 앱 수정 금지 | 화면 녹화(7.2) |
| Cloud Run 수신 → 의존성 시작(본문 읽기 포함), 응답 직렬화 이후 | 앱 코드 밖 | Cloud Run 요청 로그 `httpRequest.latency`와 비교 |
| Cloud Tasks 큐 대기 실측 | 작업 생성 시각을 워커가 모름. TaskETA는 예약 시각 | 보고하지 않음. API 끝→워커 시작 벽시계 차이(`approx_api_end_to_worker_start_ms`)만 참고로 낸다 |
| 인증만의 시간 | 보안 코드 미변경. `pre_route`에 본문 검증이 섞임 | 상한으로 해석 |
| 인증 실패 요청 | 라우트에 들어가지 않음 | Cloud Run 요청 로그 |
| Gemini SDK·Vision 클라이언트·Firestore 트랜잭션 내부 재시도 | 라이브러리 내부 | 구간 시간에 포함되어 꼬리(P95)로 나타난다 |
| 실패 저장 `_persist_failure` | `graph` 밖이라 이름 붙은 구간 없음 | 루트 `unaccounted`에 들어간다 |
| [다시 쓰기]·[다시 시도]·[자유 기록] API 구간 | 이번 범위는 기록 생성 API만 | 워커 구간은 잰다 |
| 프롬프트 읽기·조립 | `gemini_*` 구간에 포함 | 1ms 미만 [추론] |
| 같은 인스턴스 동시 요청의 CPU·GIL 대기 | 구간은 벽시계라 대기가 섞인다 | 측정 간격을 둔다(7.3) |

## 9. 기존 동작에 영향을 줄 수 있는 위험

| 위험 | 평가 | 대응 |
|---|---|---|
| 라우트 시그니처에 의존성 추가 | 매개변수 없는 의존성이라 OpenAPI 변화 없음(확인). 라우트를 직접 부르는 기존 테스트 없음 | — |
| `create_record` 본문을 `_create_record`로 옮김 | 줄 내용 같음. 예외는 trace를 그대로 통과 | API 테스트(202·403·401) |
| `process_analysis_job` 감싸기 | 반환값·예외 같음. 기존 테스트가 `analysis.diary_graph`·`write_if_current`를 패치하는 방식 그대로 동작 | 기존 테스트 통과 |
| 노드 래퍼 | `functools.wraps`로 시그니처 유지. LangGraph 입력 스키마 추론 같음 | 그래프 전체 테스트 |
| 계측이 꺼져도 도는 코드 | `draft_retry_reason()` 문자열 비교(문자열이 아니면 `none`), `timing.*` 호출의 ContextVar 조회 | 0.29µs/구간 |
| 계측 코드 예외 | 모든 계측 내부를 `try/except`로 감싼다. 원래 코드 예외는 다시 올린다 | 테스트 |
| 로그량 | 켰을 때 워커 1회 약 6KB(모의 실행 실측), API 1KB 안팎 [추론]. 계측은 측정 기간에만 켠다 | 끄면 0 |
| stdout 쓰기 | 한 줄 쓰고 flush. 실패해도 삼킨다 | 테스트 |
| 요청이 끊긴 뒤 스레드가 계속 돌 때 | trace는 이미 출력되고, 늦게 끝난 구간은 `spans_dropped`로 센다 | — |

## 10. 롤백

1. **운영에 반영했다면:** 환경 변수 `DIARY_TIMING_LOG`를 지우면 즉시 꺼진다(코드는 남지만 동작 없음). 코드까지 빼려면 Cloud Run 트래픽을 `00025-sof`로 되돌린다.
2. **코드 되돌리기(커밋 전):** `git checkout -- server/agent/graph.py server/agent/vision.py server/app/routers/records.py server/app/routers/tasks.py server/app/services/analysis.py` 후 새 파일 `server/app/services/timing.py`, `server/tests/test_timing.py`, `eval/perf_report.py`, `eval/tests/test_perf_report.py`를 지운다.
3. Firestore 필드·API 계약을 바꾸지 않았으므로 데이터 되돌리기는 필요 없다.

## 11. 다음 단계 (승인 필요, 비용 발생)

| 작업 | 비용·영향 |
|---|---|
| 측정용 테스트 계정·재배로 운영에서 기록 생성(방법 ②) | 운영 Firestore 쓰기, Gemini·Vision 유료 호출(요청당 Gemini 2~3회, Vision N+1+K) |
| 코드 동결 예외 승인 후 계측 리비전 배포 + 환경 변수(방법 ①) | 운영 배포, Cloud Logging 수집량 증가 |
| Cloud Logging에서 diary_timing 내려받기 | 읽기 전용, 비용 미미 |
| 평가 스크립트에 trace를 붙여 로컬 Gemini 구간 재기 | Gemini 유료 호출 |

Phase 2는 별도 검토 뒤 진행한다.
