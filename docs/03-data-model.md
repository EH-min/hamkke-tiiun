# 03 · 데이터 모델

앱 `app/src/types/`와 서버 `server/app/models.py`는 이 문서와 **같은 필드, 같은 값**을 쓴다.

## Firestore 경로

| 경로 | 쓰기 | 내용 |
|---|---|---|
| `users/{uid}` | 앱(허용 필드) + 서버 | 아이 프로필, 설정, 진행 중인 재배 |
| `users/{uid}/cultivations/{cid}` | 서버 | 재배 1회 |
| `users/{uid}/cultivations/{cid}/activity_recommendations/{activityId}` | 서버 | 재배별 가족 활동 추천 (회차별 1개) |
| `users/{uid}/cultivations/{cid}/care_logs/{entry_key}` | 서버 | 관리 완료·미룸·취소와 확인 질문 답 (2026-12-14 개편. 할 일·질문 하나에 문서 하나) |
| `users/{uid}/cultivations/{cid}/care_plans/current` | 서버 | 오늘의 관리 계획 (재배 관리 그래프 결과, `05-agent.md`) |
| `users/{uid}/records/{rid}` | 서버 | 기록 1개 (사진 1~5장) |
| `users/{uid}/albums/{cid}` | 서버 | 재배 1회의 앨범 (문서 id = cultivation id) |
| `users/{uid}/daily_push_state/current` | 서버 | 최근 가이드 변경 비교 기준. 2026-12-14 개편 뒤에는 이미 보낸 알림 키(`pushed_keys`) |
| `users/{uid}/daily_push_deliveries/{YYYY-MM-DD}` | 서버 | 해당 KST 날짜의 가이드 푸시·Expo 영수증·중복 방지 상태 |

## 공통 값 (enums)

```ts
export type RecordStatus = 'analyzing' | 'needs_retake' | 'draft' | 'saved' | 'failed';
export type Progress = 'checking' | 'reading' | 'writing';
export type RecordKind = 'roadmap' | 'free';
export type GrowthStage = 'no_sprout' | 'sprout' | 'leaf_growth' | 'harvest_bloom';  // AI가 보는 모습
export type RoadmapStep = 'plant' | 'wait' | 'sprout' | 'leaf' | 'harvest';          // 로드맵 ①~⑤
export type ManagementScheduleType = 'thinning' | 'support';                       // 생육 단계와 별도인 관리 일정
export type Activity = 'plant' | 'water_nutrient' | 'thinning' | 'observe' | 'harvest_taste' | 'other';
export type RetakeReason = 'BLURRY' | 'TOO_DARK' | 'TOO_BRIGHT' | 'UNSAFE' | 'IRRELEVANT';
export type Subject = 'child' | 'plant' | 'both';
export type ChildEmotion = 'joy' | 'surprise' | 'neutral' | 'unknown';
export type PlantType = 'leafy' | 'herb' | 'flower' | 'fruiting';
export type Tone = 'parent' | 'child';
export type StageSource = 'ai' | 'parent' | 'date';
export type ErrorCode = 'AI_BLOCKED' | 'AI_ERROR' | 'TIMEOUT' | 'INTERNAL' | 'CONSENT_REQUIRED';
export type ChangeKind = 'sprouted' | 'more_leaves' | 'grew' | 'flowered' | 'similar';  // 지난 기록 대비 변화
export type CareSign = 'brown_tips' | 'yellowing' | 'drooping' | 'white_spots';  // 관찰 메모 신호
// 2026-12-14 개인화 재배 가이드 개편 (05-agent.md "재배 관리 그래프")
export type CareTaskType = 'weekly_care' | 'thinning' | 'extension_pole' | 'germination_check' | 'harvest_check' | 'observe';
export type CareLogType = 'weekly_care' | 'thinning' | 'extension_pole' | 'water_refill';   // 완료를 기록할 수 있는 것
export type CareLogState = 'done' | 'snoozed' | 'canceled';
export type CareTaskState = 'due' | 'overdue' | 'observe';
export type CareQuestionType = 'confirm_thinning' | 'confirm_weekly_care' | 'extension_height';
export type CareAnswer = 'yes' | 'no' | 'unsure';
export type CareCheckType = 'germination_delay' | 'growth_stall' | 'care_sign';
export type CarePlanSource = 'care_graph' | 'rules_fallback';
export type CarePlanTrigger = 'cultivation_created' | 'home' | 'care_action' | 'record_saved' | 'record_deleted' | 'daily_push';
export type CareAction = 'done' | 'snooze' | 'undo' | 'answer';
```

`GrowthStage` → `RoadmapStep`: `no_sprout`→`wait` (심은 날 기록은 `plant`) · `sprout`→`sprout` · `leaf_growth`→`leaf` · `harvest_bloom`→`harvest`

## 문서 필드

```ts
// users/{uid}
interface UserDoc {
  child_name: string;              // 입력한 이름 (애칭 가능). AI로 보내지 않는다
  call_name: string;               // 받침 없는 호칭. 받침 있으면 '이' 추가 (하윤 → 하윤이)
  child_age: number;               // 정수 1~13 (01-decisions.md "아이 나이")
  tone: Tone;                      // 기본 'parent'
  push_enabled: boolean;           // 기본 true
  push_token?: string;             // Expo 푸시 토큰
  consent_at: Timestamp;
  active_cultivation_id?: string;  // 서버만 씀
  created_at: Timestamp;
}

// users/{uid}/cultivations/{cid}
interface CultivationDoc {
  kit_id: string;                  // roadmap_templates.json
  crop_id: string;                 // 원본 작물 ID. API 호환 kit_id와 별도
  plant_name: string;
  plant_type: PlantType;
  planted_at: string;              // 'YYYY-MM-DD' KST
  status: 'active' | 'done' | 'ended';
  current_step: RoadmapStep;       // 저장된 기록에서 다시 계산
  step_done_at: Partial<Record<RoadmapStep, string>>;  // 달성일 = 그 단계 기록 중 가장 이른 record_date
  guide_index: number;             // ④ 안 가이드 순번
  schedule: CultivationScheduleItem[]; // POST /cultivations에서 조립해 저장, 앱이 이 문서에서 읽음
  harvested_at?: string;
  ended_at?: string; // 수확 없이 종료한 KST 날짜(YYYY-MM-DD)
  end_cleanup_pending?: boolean; // 서버가 미저장 기록을 정리하는 동안 true
  created_at: Timestamp;
}

interface GrowthScheduleItem {
  kind: 'growth';
  step: RoadmapStep;
  title: string;
  guides: string[];
  questions: string[];
}

interface ManagementScheduleItem {
  kind: 'management';
  management_type: ManagementScheduleType;
  title: string;
  guides: string[];
  questions: string[];
  method?: ManagementGuideMethod;
}

interface ManagementGuideMethod {
  steps: string[];        // 순서대로 보여 줄 작업 방법
  image_url?: string;     // 방법을 보여 주는 공개 HTTPS 사진이 있을 때
  image_alt?: string;     // 사진이 있을 때 함께 제공하는 대체 텍스트
  source_url: string;     // 안내를 확인할 수 있는 공개 HTTPS 원문
}

type CultivationScheduleItem = GrowthScheduleItem | ManagementScheduleItem;

// users/{uid}/cultivations/{cid}/activity_recommendations/{activityId}
interface ActivityRecommendationDoc {
  status: 'suggested';
  source: 'gemini';
  cadence_slot: number;             // 0부터 시작해 5일마다 증가. 지난 회차는 보충하지 않음
  state_key?: string;               // 만들 때의 지금 상태 '{display_step}.{activity_situation}.{마지막 기록일|-}.{care_basis}' (05-agent.md "관리 계획 연동", 2026-12-14). 개편 전 문서는 '{display_step}.{situation|none}.{마지막 기록일|-}'
  situation?: SituationCode;        // 만들 때의 상황 코드. 해당 상황이 없으면 없음
  scheduled_date: string;           // 'YYYY-MM-DD' KST
  activity_type: ActivityRecommendationType;
  title: string;
  description: string;
  child_question: string;
  created_at: Timestamp;
}

type ActivityRecommendationType = 'observe' | 'imagine' | 'draw' | 'talk' | 'decorate';
// 2026-12-13 개편 (구현 완료·서버 배포 완료): long_gap을 없애고 nutrient_day·leaf_growing·harvest_check를 더한다 (05-agent.md "지금 상태").
// 개편 전에 저장된 추천 문서의 situation에는 'long_gap'이 남아 있을 수 있다. 읽을 때는 모르는 값으로 보고 무시한다.
type SituationCode = 'waiting_early' | 'waiting' | 'waiting_long' | 'just_sprouted' | 'thinning_check'
  | 'nutrient_day' | 'leaf_growing' | 'harvest_check';

// users/{uid}/cultivations/{cid}/care_logs/{entry_key}  — 2026-12-14 개편
// 문서 id = entry_key. 같은 할 일·질문은 문서 하나를 고쳐 쓴다(두 번 눌러도 하나).
interface CareLogDoc {
  entry_key: string;               // task_key(할 일) 또는 question_key(질문). 형식은 05-agent.md
  entry_type: 'task' | 'answer';
  log_type?: CareLogType;          // entry_type=task일 때만
  state?: CareLogState;            // entry_type=task일 때만
  performed_date?: string;         // state=done. 'YYYY-MM-DD' KST, planted_at ~ 오늘
  snooze_until?: string;           // state=snoozed. 오늘+1 ~ 오늘+3
  previous_state?: 'done' | 'snoozed';  // state=canceled일 때 취소 직전 상태
  question_type?: CareQuestionType;  // entry_type=answer일 때만
  answer?: CareAnswer;             // entry_type=answer일 때만
  answered_date?: string;          // entry_type=answer. KST
  source: 'user' | 'photo_confirm';  // photo_confirm = 사진 분석 확인 질문에 [네]로 완료
  record_id?: string;              // source=photo_confirm이거나 confirm_* 답일 때 근거 기록
  request_ids: string[];           // 이 기록에 적용한 요청 id(앱이 누를 때마다 만든 UUID), 오래된 것부터 최대 20개. 여기 있는 id가 다시 오면 바꾸지 않는다 (2026-12-14 교차 검토)
  created_at: Timestamp; updated_at: Timestamp;
}

// users/{uid}/cultivations/{cid}/care_plans/current  — 2026-12-14 개편, 재배 관리 그래프 결과
interface CarePlanDoc {
  schema_version: 1;
  plan_date: string;               // 계산한 KST 날짜. 오늘이 아니면 앱은 다시 계산을 요청한다
  source: CarePlanSource;          // rules_fallback = 관리 행동 없이 관찰만
  trigger: CarePlanTrigger;
  input_hash: string;              // 같은 입력이면 다시 쓰지 않는다
  step: RoadmapStep;               // display_step
  days_grown: number;              // d
  situation?: SituationCode;       // 기존 지금 상태 코드(가족 활동·일기 호환). 없으면 없음
  today: CareTask;                 // 항상 하나 (관찰 포함)
  upcoming: CareUpcoming[];        // 최대 2, 날짜순
  status_lines: CareStatusLine[];  // 최대 3
  question?: CareQuestion;
  check?: CareCheck;
  path: string[];                  // 지나온 그래프 노드 이름 (발표·디버그용, 개인정보 없음)
  computed_at: Timestamp;
}

interface CareTask {
  task_key: string;                // weekly_care-2026-12-08 · thinning · extension_pole · germination_check · harvest_check · observe-2026-12-14
  task_type: CareTaskType;
  state: CareTaskState;
  due_date?: string;               // weekly_care·thinning·extension_pole
  headline: string;
  guide: string;
  reason?: string;                 // 왜 오늘인지 한 줄 (observe에는 없음)
  child_question: string;
  method_title?: string;
  method?: ManagementGuideMethod;
  can_complete: boolean;           // [했어요]·[내일 할게요] 버튼을 보여 줄지 (weekly_care·thinning·extension_pole)
  push?: string;                   // 알림 대상일 때 본문
  fact_ids: string[];              // server/config/care_facts.json
  source_url: string;
}

interface CareUpcoming {
  task_key: string;
  task_type: CareTaskType;
  title: string;                   // "물탱크 청소·영양제", "솎아주기", "수확 확인"
  due_date?: string;               // 없으면 when_text
  when_text?: string;              // "새싹이 나오면"
  snoozed?: boolean;
}

interface CareStatusLine {
  log_type: CareLogType;
  text: string;                    // "물탱크 청소·영양제 · 12월 13일 완료" / "솎아주기 · 아직 기록 없음"
  done_date?: string;
  entry_key?: string;              // 이 줄이 가리키는 관리 기록(`care_logs` 문서 id). done_date나 can_undo가 있으면 필수. [되돌리기]는 이 값으로 `undo`를 보낸다
  can_undo: boolean;               // 오늘(KST) 만들거나 바꾼 완료 기록이면 true. 사진 확인으로 지난 날짜에 완료한 기록도 오늘 만들었으면 true
}

interface CareQuestion {
  question_key: string;            // confirm_thinning-{record_id} · confirm_weekly_care-{record_id} · extension_height-{날짜}
  question_type: CareQuestionType;
  text: string;
  options: { answer: CareAnswer; label: string }[];
  record_id?: string;              // confirm_*의 근거 기록
}

interface CareCheck {
  check_type: CareCheckType;
  title: string;
  reason: string;
  items: { text: string; fact_id: string; state: 'check' | 'done'; done_date?: string }[];
  source_url: string;
}

// users/{uid}/records/{rid}
interface RecordDoc {
  record_instance_id?: string; // Stable identity for this record incarnation
  cultivation_id: string;
  kind: RecordKind;                // 기본 'roadmap'
  record_date: string;             // 'YYYY-MM-DD' KST
  status: RecordStatus;
  analysis_mode?: "full" | "free" | "redraft";
  delete_pending?: boolean; // Blocks saves, retries, and worker writes during deletion
  delete_claim?: string; // Internal token serializing deletion attempts
  delete_claim_until?: Timestamp; // Expiring claim lease; an expired operation can be resumed
  progress?: Progress;             // analyzing일 때만
  photos: Photo[]; // 1-5 photos in upload order
  photo_cleanup_pending?: { path: string; generation: string }[]; // Exact Storage object versions scheduled for deletion
  photo_cleanup_claim?: string; // Internal cleanup claim; blocks retries, saves, and deletion while paths are removed
  photo_cleanup_claim_until?: Timestamp; // Expiring claim lease; stale cleanup can be resumed
  cover_index?: number;
  draft_text?: string;             // 호칭이 들어간 초안
  final_text?: string;
  stage?: GrowthStage;
  stage_confidence?: number;       // 0~1
  stage_reason?: string;           // AI가 단계를 그렇게 본 이유 한 줄 (05-agent.md). stage_gate가 보류하면 없음
  stage_source?: StageSource;
  step?: RoadmapStep;              // free면 없음
  activities?: Activity[];
  mood?: string;
  retake_reason?: RetakeReason;
  retake_tip?: string;
  change?: RecordChange;           // 지난 기록과 비교. kind=roadmap이고 비교할 지난 사진이 있을 때만 (05-agent.md)
  care_note?: CareNote;            // 관찰 메모. kind=roadmap이고 확신도가 CARE_NOTE_CONF_MIN 이상일 때만 (05-agent.md)
  redraft_count: number;           // 0~3
  analysis_run: number;            // 분석 회차. 새 분석을 시작할 때마다 +1 (처음 1). 작업 이름·워커 저장 확인에 씀 (04-api.md)
  error?: ErrorCode;
  analysis?: object;               // 1차 분석 원본 JSON (다시 쓰기용, 앱은 읽지 않음)
  created_at: Timestamp; updated_at: Timestamp; saved_at?: Timestamp;
}

interface RecordChange {
  prev_record_id: string;          // 비교한 지난 기록
  prev_record_date: string;        // 'YYYY-MM-DD' KST
  prev_photo_path: string;         // 비교에 쓴 지난 사진 Storage 경로
  photo_index: number;             // 이번 기록에서 비교에 쓴 사진
  kind?: ChangeKind;               // kind·text·confidence는 셋 다 있거나 셋 다 없다
  text?: string;                   // 한 줄, {아이} 없이. 확신도가 CHANGE_CONF_MIN 이상일 때만
  confidence?: number;             // 0~1
}

interface CareNote {
  sign: CareSign;                  // 보인 신호
  text: string;                    // 한 줄, 보이는 모습만. 원인·처방·숫자·{아이} 없음
  confidence: number;              // 0~1
}

interface Photo {
  index: number;
  generation?: string; // Storage object generation captured before analysis; cleanup must match it
  photo_id: string;
  path: string;                    // Storage 경로
  usable?: boolean;
  reason?: RetakeReason;
  relevant?: boolean;
  subject?: Subject;
  child_emotion?: ChildEmotion;
  plant_closeup?: boolean;
  sharpness?: number;              // 0~1
  brightness?: number;             // 0~1
  description?: string;
}

// users/{uid}/albums/{cid}
interface AlbumDoc {
  status: 'building' | 'done' | 'failed';   // 처음 생성은 building + build_id + dispatch 상태 + 빈 chapters + created_at
  build_id: string;                         // 앨범 생성 세대; 오래된 작업의 저장을 차단
  dispatch_status?: 'pending' | 'dispatched';
  dispatch_lease_until?: Timestamp;         // 5분 만료. 만료 후 complete 재호출로 작업 복구
  cover_child?: { first: string; last: string };   // 사진 path
  cover_plant?: { first: string; last: string };
  plant_sequence?: string[];       // 식물 클로즈업을 날짜순으로 (표지 효과·식물 보기용)
  chapters: {
    step: RoadmapStep | 'extra';   // extra = 수확 이후 자유 기록 번외 페이지
    record_ids: string[];
    first_date: string;            // 'YYYY-MM-DD' KST. 이 챕터 기록 중 가장 이른 record_date (앨범 만들 때 저장, 이후 기록을 지워도 그대로)
    last_date: string;             // 가장 늦은 record_date. 하루뿐이면 first_date와 같다
    child_photo?: string; child_text?: string;
    plant_photo?: string; plant_text?: string;
  }[];
  created_at: Timestamp; done_at?: Timestamp;
}
```

`account_deletions/{uid}`는 서버 전용 삭제 tombstone이며 필드는 다음과 같다.

```ts
interface AccountDeletionDoc {
  deletion_id: string; // 예약 작업 세대
  created_at: Timestamp;
  cleanup_after: Timestamp; // 삭제 요청 8일 후
  auth_deleted_at?: Timestamp; // Auth 삭제 후 발급 ID 토큰의 만료 대기 시작
}
```

`DELETE /me`는 tombstone을 먼저 기록해 Firestore·Storage 규칙에서 해당 UID의 앱 읽기와 새 업로드를 차단한 뒤, `cleanup_after` 시각의 named Cloud Task를 등록하고 Firebase Auth 계정을 삭제한다. 이미 시작된 Cloud Storage resumable upload는 최대 1주일 뒤 만료되므로 첫 Storage pass는 8일 뒤 실행한다. 워커는 Storage와 `users/{uid}` 문서 트리를 재귀 정리하고 Auth 삭제를 재확인한 다음 `auth_deleted_at`과 새 `cleanup_after`를 기록한다. Firebase ID 토큰은 Auth 삭제 후에도 최대 1시간 유효하므로 2시간 대기한 뒤 두 번째 Storage·Firestore pass를 수행하고 tombstone을 지운다. [Firebase ID 토큰은 1시간 유효](https://firebase.google.com/docs/auth/admin/manage-sessions?hl=en). BulkWriter의 일시 오류는 재시도하고 최종 삭제 오류는 작업 실패로 처리한다. Cloud Tasks가 재시도 한도를 소진한 경우를 위해 매일 실행되는 `POST /tasks/cleanup`도 만료 tombstone을 재처리한다. 정리가 끝날 때까지 tombstone을 유지해 앱 접근과 UID 재생성을 차단한다.

## 문서 예시 (첫 흐름: 로그인 → 재배 시작 → 사진 1장 → 분석 중 → 초안 → 저장)

앱·서버·AI 코딩 도구는 **이 값 그대로** 만든다. 바꿀 일이 생기면 이 예시를 먼저 고친다. 요청 예시는 `04-api.md` "요청 예시".

**표기 규칙**
- `"<Timestamp>"` = Firestore Timestamp 값 (문자열이 아님). 날짜만 필요한 `planted_at`·`record_date`·`step_done_at`은 `"YYYY-MM-DD"` KST 문자열
- 값이 없으면 **필드를 아예 두지 않는다** (`null`을 쓰지 않음). 상태가 바뀌어 필요 없어진 필드(예: `progress`)는 서버가 지운다 (Python `firestore.DELETE_FIELD`). 앱 타입의 `?` 필드와 같은 뜻
- 예시 id: `uid = "uid_demo01"`, `cid = "cul_7Hq2LmZ9"`, `rid = "Xk3pQ9aB2cD4eF6g"`, `photo_id = "p_7f3a91"`

### ① `users/uid_demo01` (S1-1·S2에서 앱이 저장)

```json
{
  "child_name": "하윤",
  "call_name": "하윤이",
  "child_age": 6,
  "tone": "parent",
  "push_enabled": true,
  "consent_at": "<Timestamp>",
  "created_at": "<Timestamp>"
}
```
`active_cultivation_id`는 `POST /cultivations` 뒤 서버가 `"cul_7Hq2LmZ9"`로 넣는다. `push_token`은 알림 권한을 받은 뒤 앱이 넣는다.

수확 없이 종료하면 재배는 `active → ended`로 전이한다. 최초 `ended_at`을 유지하고, 해당 재배가 여전히 활성 포인터일 때만 같은 트랜잭션에서 포인터를 지운다. `done`과 `ended` 사이의 전이는 없다. `ended`는 지난 재배이며 저장된 기록을 유지하고 앨범을 만들지 않는다. 미저장 기록은 저장·재분석을 차단한 상태에서 기존 기록 삭제 절차로 정리한다. 정리가 끝나면 `end_cleanup_pending`을 지운다.

서버 전용 `maintenance/ended_cultivation_cleanup`의 `last_path`는 정리를 시도할 재배의 전체 Firestore 경로다. 스케줄러는 대기 재배를 고르고 이 위치를 같은 트랜잭션에서 저장한 뒤 정리를 시작한다. 끝까지 조회하면 위치를 지워 다음 실행에서 처음부터 다시 확인한다. 실패한 재배는 기존 `end_cleanup_pending`으로 남는다.

다음 키트 추천은 기존 사용자·재배·기록 문서를 읽어 계산한다. 설문 답변과 추천 결과는 Firestore에 저장하지 않는다.

`users/{uid}/kit_recommendation_settings/current`에는 `notice_version`(문자열), `acknowledged_at`(서버 timestamp), `budget_date`(KST `YYYY-MM-DD`, 최초 요청 전 생략), `request_count`(정수, 최초 요청 전 생략)를 저장한다. 서버만 쓸 수 있고 계정 삭제 시 사용자 문서 트리와 함께 삭제한다. 현재 날짜의 요청 수만 보관한다.

일일 푸시 상태 문서는 서버 전용이다. `daily_push_state/current`에는 `observed_date`, `cultivation_id`, `display_step`, `guide_index`, `guide_hash`, `guide_changed`, `observed_at`을 기록하고, 전날 관측값과 비교해 오늘 가이드가 바뀌었는지 판단한다. **2026-12-13 개편(개발 예정)**: 할 일이 있는 날만 보내도록 `situation`(오늘 지금 상태 코드, 없으면 비움)과 `pushed_situations`(`{ [SituationCode]: 'YYYY-MM-DD' }`, 이 재배에서 그 코드로 마지막에 보낸 KST 날짜)를 더한다. `cultivation_id`가 바뀌면 `pushed_situations`를 비운다. 발송 조건은 `07-infra.md` 푸시. 개편 후 `guide_hash`·`guide_changed`는 발송 판단에 쓰지 않는다. `daily_push_deliveries/{YYYY-MM-DD}`에는 `delivery_date`, `status`(`sending`, `sent`, `skipped`, `rejected`), 발송 중 `claim_id`·`lease_until`, Expo가 접수한 경우 `ticket_id`·`attempted_token`·`receipt_status`(`pending`, `ok`, `error`, `expired`) 및 처리 결과 `step`·시각을 기록한다. 전송 직전 사용자 문서의 `push_enabled`와 현재 `push_token`을 다시 확인한다. Expo가 티켓이나 영수증에서 `DeviceNotRegistered`를 반환하면 `reason=device_not_registered`와 함께 해당 `push_token`을 지운다. 삭제 전 현재 토큰과 발송 당시 토큰이 같은지 확인한다. 같은 날짜에 티켓 성공이 기록된 후 재호출하면 발송하지 않는다. Expo 접수 후 응답을 잃으면 성공 기록 전 재시도에서 중복 접수될 수 있다. 영수증은 15분 후 조회하고, 24시간이 지난 미확인 건은 `expired`로 처리한다. 확인 대기 중인 영수증은 날짜만으로 지우지 않는다. 처리된 결과와 티켓 없이 임대가 만료되거나 해제된 발송 문서는 발송일 이틀 뒤부터 영수증 조회 과정에서 제거한다.

### ② `users/uid_demo01/cultivations/cul_7Hq2LmZ9` (`POST /cultivations` 직후)

```json
{
  "kit_id": "cheongchima_lettuce",
  "crop_id": "red_leaf_lettuce",
  "plant_name": "청치마상추",
  "plant_type": "leafy",
  "planted_at": "2026-12-01",
  "status": "active",
  "current_step": "plant",
  "step_done_at": { "plant": "2026-12-01" },
  "guide_index": 0,
  "schedule": [
    { "kind": "growth", "step": "plant", "title": "씨앗 심기", "guides": ["청치마상추 키트를 심고 물과 영양제를 넣어 보세요."], "questions": ["씨앗 키트에 구멍이 몇 개 있을까?"] },
    { "kind": "growth", "step": "wait", "title": "싹 기다리기", "guides": ["싹이 나오는지 살펴봐요."], "questions": ["싹이 처음 나오면 무슨 색일 것 같아?"] },
    { "kind": "growth", "step": "sprout", "title": "새싹 만나기", "guides": ["새싹의 모양과 색을 살펴봐요."], "questions": ["새싹 잎은 무엇을 닮았어?"] },
    { "kind": "management", "management_type": "thinning", "title": "청치마상추 솎아주기", "guides": ["솎아주기 안내가 필요한 작물이에요."], "questions": ["새싹의 변화를 살펴볼까?"] },
    { "kind": "growth", "step": "leaf", "title": "잎이 자라요", "guides": ["잎이 몇 장인지 세어 봐요.", "자를 대고 키를 재 봐요."], "questions": ["잎이 몇 장일까?", "지난번보다 얼마나 자랐을까?"] },
    { "kind": "growth", "step": "harvest", "title": "수확", "guides": ["수확 시기를 확인해요."], "questions": ["직접 키운 청치마상추는 어떤 모습이야?"] }
  ],
  "created_at": "<Timestamp>"
}
```

`schedule`은 템플릿에서 조립한 앱 표시용 일정이다. `kind=growth` 항목만 `RoadmapStep` 진행·달성일 계산에 사용한다. `kind=management` 항목은 생육 단계나 `current_step`으로 취급하지 않는다. 관리 일정은 해당 `*_required` 값이 정확히 `true`인 경우에만 저장하며, `false` 또는 미확인은 제외한다. 공식 날짜 근거가 없어 현재 일정 항목에는 날짜를 저장하지 않는다.

`current_step`과 `step_done_at`은 `status=saved`인 `kind=roadmap` 기록만으로 다시 계산한다. 각 단계의 달성일은 그 단계로 저장된 기록 중 가장 이른 `record_date`이며, 자유 기록은 생육 단계 계산에서 제외한다.

솎아주기와 지지대 항목은 `method`에 단계별 안내와 출처를 담는다. 솎아주기는 사진을 함께 제공하고, 지지대는 글로 안내한다. 이 필드는 새 재배를 만들 때 템플릿에서 복사한다. 기존 재배의 관리 항목에 `method`가 없으면 같은 `management_type`의 공통 템플릿 안내를 사용할 수 있다.

**키트 템플릿 값** (`server/config/roadmap_templates.json` = `app/src/config/roadmapTemplates.json`, Firestore에 저장하지 않음, 2026-12-13 개편 구현 완료·서버 배포 완료·앱 APK 반영 전):

```ts
interface KitTemplate {
  kit_id: string;
  crop_id: string;
  plant_name: string;
  plant_type: PlantType;
  expected_days: number | null;   // LG 상품 페이지 성장기간(평균) 주 × 7. 17종 모두 채움
  germination_rate: number | null; // 신규. LG 상품 페이지 발아율 %(정수, 50·60·70)
  spec_source_url: string | null;  // 신규. 위 두 값의 출처 상품 페이지
  thinning_required: boolean | null;
  support_required: boolean | null;
}
// common_template.harvest_from_days: Partial<Record<PlantType, number>>  // 신규. { leafy: 28, herb: 42 }
// common_template.harvest_source_url: string                          // 신규. 권장 수확기 출처
// common_template.situations.{SituationCode}: headline, guide, question, next?, next_alt?, push?, method_title?, method_from?, method?, source_url?  (05-agent.md)
```

예상 수확일(`planted_at + expected_days`)과 지금 상태는 읽을 때 계산하고 재배 문서에 저장하지 않는다. 앱 타입과 서버 모델에 같은 필드를 같은 커밋에서 더한다.

### ②-1 `users/uid_demo01/cultivations/cul_7Hq2LmZ9/activity_recommendations/slot-0-1f3a9c2e`

```json
{
  "status": "suggested",
  "source": "gemini",
  "cadence_slot": 0,
  "state_key": "wait.waiting_early.2026-11-30",
  "situation": "waiting_early",
  "scheduled_date": "2026-12-01",
  "activity_type": "observe",
  "title": "잎 모양 탐험",
  "description": "함께 잎의 모양을 살펴보고 무엇을 닮았는지 이야기해 보세요.",
  "child_question": "이 잎은 무엇을 닮았어?",
  "created_at": "<Timestamp>"
}
```
활동 추천은 심은 날부터 4일째까지 첫 회차를 제공하고, 5일째부터 5일마다 새 회차로 넘어간다. 현재 회차는 `(오늘 - planted_at) 일수 // 5`이며, 날짜는 KST 기준이다. 지난 회차를 놓쳤더라도 밀린 추천을 만들지 않고 현재 회차 하나만 제안한다. 문서 id는 `slot-{cadence_slot}-{state_key의 sha1 앞 8자리}`이며(`state_key`는 05-agent.md '지금 상태'), 같은 id는 트랜잭션으로 한 번만 생성한다. 같은 회차라도 기록을 저장하거나 상황이 바뀌어 `state_key`가 달라지면 새 문서를 만든다. 이 필드가 생기기 전 문서(`slot-{n}`)는 그대로 두고 읽지 않는다. 반복 방지의 '최근 3건'은 `cadence_slot`, `created_at` 순으로 최근 것이다. 저장 기록의 `activities`는 추천을 만드는 맥락으로만 사용한다. 반복 방지는 해당 재배의 최근 가족 활동 추천 최대 3건의 `activity_type`·제목을 프롬프트에 넣어 피하게 하며, 기록 활동 종류와 추천 유형을 직접 비교하지 않는다. 삭제 중인(`delete_pending`) 일기의 활동은 추천 맥락에서 제외한다. 생성된 추천이 바로 앞 추천과 `activity_type`도 같고 상황(`situation`)도 같을 때만 저장 전에 한 번 다시 생성하고, 다시 겹쳐도 그대로 저장한다(2·3번째 추천과 겹치는 것은 다시 생성하지 않는다, `05-agent.md` "반복 막기"). 다시 생성하는 요청이 실패하거나 응답이 비면 이미 받은 첫 추천을 저장한다. 추천 생성은 식물 관리 지시를 만들지 않는다.

### ③ `users/uid_demo01/records/Xk3pQ9aB2cD4eF6g` — `analyzing` (`POST /records` 직후)

```json
{
  "cultivation_id": "cul_7Hq2LmZ9",
  "kind": "roadmap",
  "record_date": "2026-12-03",
  "status": "analyzing",
  "progress": "checking",
  "photos": [
    { "index": 0, "photo_id": "p_7f3a91", "path": "users/uid_demo01/records/Xk3pQ9aB2cD4eF6g/p_7f3a91.jpg", "generation": "<Storage generation>" }
  ],
  "redraft_count": 0,
  "record_instance_id": "a1b2c3d4e5f6478899aabbccddeeff00",
  "analysis_mode": "full",
  "delete_pending": false,
  "analysis_run": 1,
  "created_at": "<Timestamp>",
  "updated_at": "<Timestamp>"
}
```
진행 중에는 `progress`만 `"checking"` → `"reading"` → `"writing"`으로 바뀌고 `updated_at`이 갱신된다.

### ④ 같은 문서 — `draft` (가짜 워커가 끝낸 뒤)

③에서 **바뀌는 필드만**. 나머지는 그대로.
```json
{
  "status": "draft",
  "progress": "<지움>",
  "draft_text": "하윤이가 오늘 틔운을 가만히 들여다봤어요. 잎이 어제보다 조금 커진 것 같다며 손가락을 대 봤어요. 내일은 잎이 몇 장인지 같이 세어 보기로 했어요.",
  "cover_index": 0,
  "stage": "leaf_growth",
  "step": "leaf",
  "stage_source": "ai",
  "updated_at": "<Timestamp>"
}
```
- `draft_text`에는 이미 `call_name`이 들어가 있다 (`{아이}` → "하윤이" 치환 후 저장)
- 가짜 워커는 `photos`를 건드리지 않는다

### ④-2 같은 문서 — `draft` (진짜 워커, 3단계부터)

④에 더해 아래 필드가 생긴다. `analysis`는 1차 분석 원본(`05-agent.md` 스키마)이라 앱은 읽지 않는다.
```json
{
  "stage_confidence": 0.82,
  "stage_reason": "본잎이 늘었어요",
  "activities": ["observe"],
  "mood": "즐거움, 집중",
  "change": {
    "prev_record_id": "Pq8rS1tU3vW5xY7z", "prev_record_date": "2026-12-01",
    "prev_photo_path": "users/uid_demo01/records/Pq8rS1tU3vW5xY7z/p_2b8c40.jpg",
    "photo_index": 0, "kind": "grew", "text": "지난번보다 잎이 넓어졌어요", "confidence": 0.78
  },
  "photos": [
    {
      "index": 0, "photo_id": "p_7f3a91",
      "path": "users/uid_demo01/records/Xk3pQ9aB2cD4eF6g/p_7f3a91.jpg",
      "usable": true, "relevant": true, "subject": "both",
      "child_emotion": "joy", "plant_closeup": false,
      "sharpness": 0.71, "brightness": 0.55,
      "description": "아이가 손가락을 잎 옆에 대고 크기를 비교하는 장면"
    }
  ],
  "analysis": { "...": "05-agent.md 1차 분석 출력 그대로" }
}
```

### ⑤ 같은 문서 — `saved` (`PATCH` 뒤)

④에서 **바뀌는 필드만**.
```json
{
  "status": "saved",
  "final_text": "하윤이가 오늘 틔운을 가만히 들여다봤어요. 잎이 어제보다 조금 커진 것 같다며 손가락을 대 봤어요. \"엄마, 내 손톱만 해!\" 내일은 잎이 몇 장인지 같이 세어 보기로 했어요.",
  "saved_at": "<Timestamp>",
  "updated_at": "<Timestamp>"
}
```
저장 뒤 단계 재계산으로 재배 문서 ②가 바뀐다 (이 예시에선 `"current_step": "leaf"`, `"step_done_at": { "plant": "2026-12-01", "leaf": "2026-12-03" }`). 달력(S8)은 `record_date = "2026-12-03"`에 이 기록을 보여준다.

## 기록 상태 전이

```
POST /records ─▶ analyzing ─┬▶ draft ──(PATCH 저장)──▶ saved
                            ├▶ needs_retake ─┬─ 다시 찍기: 새 사진 업로드 → POST /records/{id}/retry ─▶ analyzing
                            │                └─ [자유 기록으로 저장] (IRRELEVANT만): POST /records/{id}/free ─▶ analyzing (kind=free)
                            └▶ failed ─┬─ 다시 시도: POST /records/{id}/retry ─▶ analyzing
                                       └─ 직접 쓰기: PATCH 저장 (AI 없이) ─▶ saved
draft ─(다시 쓰기, 최대 3번)─▶ analyzing(progress=writing) ─┬▶ draft (새 초안)
                                                         └▶ draft (실패: 이전 draft_text 그대로, error 기록, redraft_count +1)
saved ─(S9 수정: PATCH)─▶ saved                (글·대표 사진·단계만, 단계 재계산)
analyzing ─(updated_at 5분 넘게 그대로 → 다시 시도: POST /records/{id}/retry)─▶ analyzing
```

다시 쓰기(`analysis_mode=redraft`)가 실패하면(금지 표현 최종 실패, Gemini 호출 실패·시간 초과, 안전 차단) `failed`로 보내지 않고 `draft`로 되돌린다. 다시 쓰기는 진행 중에도 `draft_text`를 지우지 않으므로 이전 초안을 그대로 편집·저장할 수 있다. `error`에 실패 코드를 남기고(앱은 "다시 쓰기에 실패해서 이전 초안을 그대로 두었어요" 한 줄을 보여 준다), 시도한 횟수는 `redraft_count`에 센다. 저장(PATCH)이나 다음 다시 쓰기 요청이 `error`를 지운다. 처음 분석(`full`·`free`)의 실패는 그대로 `failed`다.

`▶ analyzing`으로 들어가는 모든 전이(처음 생성 제외)는 `analysis_run += 1`을 같은 쓰기에서 한다. 처음 생성은 `analysis_run = 1`.

## 관리 기록 상태 전이 (2026-12-14 개편)

```
(없음) ─[했어요]──▶ done ─[되돌리기]──▶ canceled(previous_state=done) ─[했어요]──▶ done
(없음) ─[내일 할게요]─▶ snoozed ─[했어요]──▶ done
                       └─[되돌리기]─▶ canceled(previous_state=snoozed)
snoozed ─(snooze_until 도착)─▶ 그날 그래프가 다시 판단 (문서는 그대로)
답: (없음) ─[네/아직/모르겠어요]─▶ answer 저장 (다시 답하면 덮어씀. 되돌리기 없음)
```

- **중복·지연 요청 (2026-12-14 교차 검토 보완)**: 요청 id는 마지막 하나가 아니라 그 기록에 적용한 id 목록(`request_ids`, 최대 20개)과 비교한다. 목록에 있으면 상태를 바꾸지 않고 현재 기록을 `replayed: true`로 돌려준다. 그래서 **완료 A → 되돌리기 B → 늦게 도착한 완료 A 재전송**이면 A가 목록에 있으므로 `canceled`가 유지된다. 새 id는 상태를 바꾸든 안 바꾸든 목록 끝에 더하고, 20개를 넘으면 오래된 것부터 버린다(앱 재시도는 몇 초 안에 끝나므로 충분하다)
- 확인 질문에 [네]로 만든 완료(`source=photo_confirm`)는 답 기록(`confirm_*-{record_id}`)의 `request_ids`로 막는다. 답을 늦게 다시 보내도 replay라 이미 되돌린 완료가 다시 생기지 않는다
- 다른 `request_id`라도 결과가 같으면(이미 `done`인데 [했어요]) 상태는 바꾸지 않고 `changed: false`
- 읽기·판단·쓰기는 한 트랜잭션 안에서 한다. 같은 기록에 두 요청이 겹치면 트랜잭션 재시도로 순서대로 처리된다
- 관리 기록은 지우지 않는다. 취소도 `canceled`로 남긴다
- **재배가 끝나면**(`done`·`ended`) 관리 기록과 계획은 재배 문서 아래에 그대로 남고 더 쓰지 않는다(API가 `409 CULTIVATION_ENDED`). 재배 종료 정리 작업(`/tasks/cleanup-ended-cultivations`)은 관리 기록을 지우지 않는다
- **계정을 삭제하면** `users/{uid}` 재귀 정리(`DELETE /me`)에 함께 지워진다. 별도 처리가 필요 없다
- 개편 전에 만든 재배에는 관리 기록이 없다. 그래프는 "기록 없음"으로 계산한다(첫 주간 관리 예정일 = `planted_at + 7`, 기록 없이 7일이 지나면 다음 회차로 넘어감)

## Storage

- 경로: `users/{uid}/records/{rid}/{photo_id}.jpg` 또는 `.png` (`photo_id`는 앱이 만드는 무작위 id, 덮어쓰기 없음). 경로 확장자와 Storage `contentType`을 일치시킨다.
- `rid`는 앱이 Firestore 자동 id로 먼저 만든다 → 업로드 → `POST /records`
- 재촬영으로 교체된 사진, 저장 시 `usable=false` 사진, 삭제된 기록의 사진은 서버가 삭제
- 앱 안에서는 다운로드 URL로 표시하되 **외부로 내보내지 않는다**

## 인덱스

- `records`: (`cultivation_id` ASC, `record_date` ASC) — 달력 월 단위
- `records`: (`cultivation_id` ASC, `status` ASC, `record_date` ASC) — 홈 "초안 도착", 단계 재계산
- `records`: (`cultivation_id` ASC, `status` ASC, `record_date` DESC, `created_at` DESC) — 홈 "최근 기록"(저장된 기록 최근 3개, 같은 날짜는 나중에 올린 기록이 먼저). 내림차순 정렬 쿼리는 오름차순 인덱스로 처리되지 않는다
- (여유 되면) 컬렉션 그룹 `records`: (`status` ASC, `created_at` ASC) — 7일 정리
- `care_logs`, `care_plans`: 재배 문서 아래에서 전부 읽거나 문서 id로 읽으므로 새 인덱스가 필요 없다 (2026-12-14)

## 보안 규칙 (앱 개발자 관리, 배포 전 에뮬레이터로 확인)

```
// firestore.rules
rules_version = '2';
service cloud.firestore {
  match /databases/{db}/documents {
    function accountIsActive(uid) {
      return !exists(/databases/$(db)/documents/account_deletions/$(uid));
    }

    // 푸시 토큰은 Expo 푸시 토큰 형식만 저장한다. 없으면(삭제하면) 통과한다.
    function validPushToken(data) {
      return !('push_token' in data)
        || (data.push_token is string && data.push_token.size() <= 200
            && data.push_token.matches('Expo(nent)?PushToken\\[[^\\]]+\\]'));
    }

    match /users/{uid} {
      allow read: if request.auth != null && request.auth.uid == uid && accountIsActive(uid);
      allow create: if request.auth != null && request.auth.uid == uid && accountIsActive(uid)
        && request.resource.data.keys().hasOnly(
          ['child_name','call_name','child_age','tone','push_enabled','push_token','consent_at','created_at'])
        && validPushToken(request.resource.data);
      allow update: if request.auth != null && request.auth.uid == uid && accountIsActive(uid)
        && request.resource.data.diff(resource.data).affectedKeys().hasOnly(
          ['child_name','call_name','child_age','tone','push_enabled','push_token'])
        && validPushToken(request.resource.data);
      match /{collection}/{document}/{sub=**} {
        allow read: if collection != 'daily_push_state' && collection != 'daily_push_deliveries'
          && request.auth != null && request.auth.uid == uid && accountIsActive(uid);
        allow write: if false;   // 서버(Admin SDK)만
      }
    }
    match /account_deletions/{uid} { allow read, write: if false; }
  }
}

// storage.rules
rules_version = '2';
service firebase.storage {
  match /b/{bucket}/o {
    function accountIsActive(uid) {
      return request.auth != null
        && request.auth.uid == uid
        && !firestore.exists(/databases/(default)/documents/account_deletions/$(uid));
    }
    match /users/{uid}/records/{rid}/{file} {
      allow read: if accountIsActive(uid);
      allow create: if accountIsActive(uid)
        && request.resource.size < 5 * 1024 * 1024
        && (request.resource.contentType == 'image/jpeg'
          || request.resource.contentType == 'image/png');
      allow update, delete: if false;
    }
  }
}
```

**2026-12-14 개편 확인**: 새 경로 `care_logs`, `care_plans`는 `users/{uid}/{collection}/{document}/{sub=**}` 규칙에 들어간다. 본인 읽기만 되고 쓰기는 서버만 하므로 **Firestore Rules를 바꾸지 않는다.** 관리 기록은 앱이 직접 쓰지 않고 `POST /cultivations/{cid}/care-actions`로만 바꾼다. 알림 중복 방지 키(`pushed_keys`)는 앱이 읽을 수 없는 `daily_push_state`에 둔다.

Storage Rules가 `firestore.exists()`를 사용하므로 최초 배포는 IAM 권한을 설정한 뒤 Rules를 배포하는 `bash firebase/deploy_rules.sh <GCP_PROJECT_ID>`를 사용한다. 계정 삭제 복구용 Scheduler는 `bash server/deploy_cleanup_scheduler.sh`로 생성·갱신한다.
