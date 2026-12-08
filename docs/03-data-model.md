# 03 · 데이터 모델

앱 `app/src/types/`와 서버 `server/app/models.py`는 이 문서와 **같은 필드, 같은 값**을 쓴다.

## Firestore 경로

| 경로 | 쓰기 | 내용 |
|---|---|---|
| `users/{uid}` | 앱(허용 필드) + 서버 | 아이 프로필, 설정, 진행 중인 재배 |
| `users/{uid}/cultivations/{cid}` | 서버 | 재배 1회 |
| `users/{uid}/cultivations/{cid}/activity_recommendations/{activityId}` | 서버 | 재배별 가족 활동 추천 (회차별 1개) |
| `users/{uid}/records/{rid}` | 서버 | 기록 1개 (사진 1~5장) |
| `users/{uid}/albums/{cid}` | 서버 | 재배 1회의 앨범 (문서 id = cultivation id) |

## 공통 값 (enums)

```ts
export type RecordStatus = 'analyzing' | 'needs_retake' | 'draft' | 'saved' | 'failed';
export type Progress = 'checking' | 'reading' | 'writing';
export type RecordKind = 'roadmap' | 'free';
export type GrowthStage = 'no_sprout' | 'sprout' | 'leaf_growth' | 'harvest_bloom';  // AI가 보는 모습
export type RoadmapStep = 'plant' | 'wait' | 'sprout' | 'leaf' | 'harvest';          // 로드맵 ①~⑤
export type Activity = 'plant' | 'water_nutrient' | 'thinning' | 'observe' | 'harvest_taste' | 'other';
export type RetakeReason = 'BLURRY' | 'TOO_DARK' | 'TOO_BRIGHT' | 'UNSAFE' | 'IRRELEVANT';
export type Subject = 'child' | 'plant' | 'both';
export type ChildEmotion = 'joy' | 'surprise' | 'neutral' | 'unknown';
export type PlantType = 'leafy' | 'herb' | 'flower';
export type Tone = 'parent' | 'child';
export type StageSource = 'ai' | 'parent' | 'date';
export type ErrorCode = 'AI_BLOCKED' | 'AI_ERROR' | 'TIMEOUT' | 'INTERNAL';
```

`GrowthStage` → `RoadmapStep`: `no_sprout`→`wait` (심은 날 기록은 `plant`) · `sprout`→`sprout` · `leaf_growth`→`leaf` · `harvest_bloom`→`harvest`

## 문서 필드

```ts
// users/{uid}
interface UserDoc {
  child_name: string;              // 입력한 이름 (애칭 가능). AI로 보내지 않는다
  call_name: string;               // 받침 없는 호칭. 받침 있으면 '이' 추가 (하윤 → 하윤이)
  child_age: 4 | 5 | 6 | 7;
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
  plant_name: string;
  plant_type: PlantType;
  planted_at: string;              // 'YYYY-MM-DD' KST
  status: 'active' | 'done';
  current_step: RoadmapStep;       // 저장된 기록에서 다시 계산
  step_done_at: Partial<Record<RoadmapStep, string>>;  // 달성일 = 그 단계 기록 중 가장 이른 record_date
  guide_index: number;             // ④ 안 가이드 순번
  harvested_at?: string;
  created_at: Timestamp;
}

// users/{uid}/cultivations/{cid}/activity_recommendations/{activityId}
interface ActivityRecommendationDoc {
  status: 'suggested';
  source: 'gemini';
  cadence_slot: number;             // 첫 추천 시 1, 이후 5일마다 증가. 지난 회차는 보충하지 않음
  scheduled_date: string;           // 'YYYY-MM-DD' KST
  activity_type: ActivityRecommendationType;
  title: string;
  description: string;
  child_question: string;
  created_at: Timestamp;
}

type ActivityRecommendationType = 'observe' | 'imagine' | 'draw' | 'talk' | 'decorate';

// users/{uid}/records/{rid}
interface RecordDoc {
  cultivation_id: string;
  kind: RecordKind;                // 기본 'roadmap'
  record_date: string;             // 'YYYY-MM-DD' KST
  status: RecordStatus;
  progress?: Progress;             // analyzing일 때만
  photos: Photo[];                 // 1~5장, 올린 순서
  cover_index?: number;
  draft_text?: string;             // 호칭이 들어간 초안
  final_text?: string;
  stage?: GrowthStage;
  stage_confidence?: number;       // 0~1
  stage_source?: StageSource;
  step?: RoadmapStep;              // free면 없음
  activities?: Activity[];
  mood?: string;
  retake_reason?: RetakeReason;
  retake_tip?: string;
  redraft_count: number;           // 0~3
  analysis_run: number;            // 분석 회차. 새 분석을 시작할 때마다 +1 (처음 1). 작업 이름·워커 저장 확인에 씀 (04-api.md)
  error?: ErrorCode;
  analysis?: object;               // 1차 분석 원본 JSON (다시 쓰기용, 앱은 읽지 않음)
  created_at: Timestamp; updated_at: Timestamp; saved_at?: Timestamp;
}

interface Photo {
  index: number;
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
  status: 'building' | 'done' | 'failed';   // 처음 생성은 { status: 'building', chapters: [], created_at }
  cover_child?: { first: string; last: string };   // 사진 path
  cover_plant?: { first: string; last: string };
  plant_sequence?: string[];       // 식물 클로즈업을 날짜순으로 (표지 효과·식물 보기용)
  chapters: {
    step: RoadmapStep | 'extra';   // extra = 수확 이후 자유 기록 번외 페이지
    record_ids: string[];
    child_photo?: string; child_text?: string;
    plant_photo?: string; plant_text?: string;
  }[];
  created_at: Timestamp; done_at?: Timestamp;
}
```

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

### ② `users/uid_demo01/cultivations/cul_7Hq2LmZ9` (`POST /cultivations` 직후)

```json
{
  "kit_id": "cheongchima_lettuce",
  "plant_name": "청치마상추",
  "plant_type": "leafy",
  "planted_at": "2026-12-01",
  "status": "active",
  "current_step": "plant",
  "step_done_at": { "plant": "2026-12-01" },
  "guide_index": 0,
  "created_at": "<Timestamp>"
}
```

### ②-1 `users/uid_demo01/cultivations/cul_7Hq2LmZ9/activity_recommendations/slot-0`

```json
{
  "status": "suggested",
  "source": "gemini",
  "cadence_slot": 0,
  "scheduled_date": "2026-12-01",
  "activity_type": "observe",
  "title": "잎 모양 탐험",
  "description": "함께 잎의 모양을 살펴보고 무엇을 닮았는지 이야기해 보세요.",
  "child_question": "이 잎은 무엇을 닮았어?",
  "created_at": "<Timestamp>"
}
```
활동 추천은 심은 날부터 4일째까지 첫 회차를 제공하고, 5일째부터 5일마다 새 회차로 넘어간다. 현재 회차는 `(오늘 - planted_at) 일수 // 5`이며, 날짜는 KST 기준이다. 지난 회차를 놓쳤더라도 밀린 추천을 만들지 않고 현재 회차 하나만 제안한다. 문서 id는 `slot-{cadence_slot}`이며 트랜잭션으로 한 번만 생성한다. 저장 기록의 `activities`는 추천을 만드는 맥락으로만 사용한다. 반복 방지는 해당 재배의 최근 가족 활동 추천 최대 4건의 `activity_type`을 기준으로 하며, 기록 활동 종류와 추천 유형을 직접 비교하지 않는다. 추천 생성은 식물 관리 지시를 만들지 않는다.

### ③ `users/uid_demo01/records/Xk3pQ9aB2cD4eF6g` — `analyzing` (`POST /records` 직후)

```json
{
  "cultivation_id": "cul_7Hq2LmZ9",
  "kind": "roadmap",
  "record_date": "2026-12-03",
  "status": "analyzing",
  "progress": "checking",
  "photos": [
    { "index": 0, "photo_id": "p_7f3a91", "path": "users/uid_demo01/records/Xk3pQ9aB2cD4eF6g/p_7f3a91.jpg" }
  ],
  "redraft_count": 0,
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
  "activities": ["observe"],
  "mood": "즐거움, 집중",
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
draft ─(다시 쓰기, 최대 3번)─▶ analyzing(progress=writing) ─▶ draft
saved ─(S9 수정: PATCH)─▶ saved                (글·대표 사진·단계만, 단계 재계산)
analyzing ─(updated_at 5분 넘게 그대로 → 다시 시도: POST /records/{id}/retry)─▶ analyzing
```

`▶ analyzing`으로 들어가는 모든 전이(처음 생성 제외)는 `analysis_run += 1`을 같은 쓰기에서 한다. 처음 생성은 `analysis_run = 1`.

## Storage

- 경로: `users/{uid}/records/{rid}/{photo_id}.jpg` (`photo_id`는 앱이 만드는 무작위 id, 덮어쓰기 없음)
- `rid`는 앱이 Firestore 자동 id로 먼저 만든다 → 업로드 → `POST /records`
- 재촬영으로 교체된 사진, 저장 시 `usable=false` 사진, 삭제된 기록의 사진은 서버가 삭제
- 앱 안에서는 다운로드 URL로 표시하되 **외부로 내보내지 않는다**

## 인덱스

- `records`: (`cultivation_id` ASC, `record_date` ASC) — 달력 월 단위
- `records`: (`cultivation_id` ASC, `status` ASC, `record_date` ASC) — 홈 "초안 도착", 단계 재계산
- (여유 되면) 컬렉션 그룹 `records`: (`status` ASC, `created_at` ASC) — 7일 정리

## 보안 규칙 (앱 개발자 관리, 배포 전 에뮬레이터로 확인)

```
// firestore.rules
rules_version = '2';
service cloud.firestore {
  match /databases/{db}/documents {
    match /users/{uid} {
      allow read: if request.auth.uid == uid;
      allow create: if request.auth.uid == uid
        && request.resource.data.keys().hasOnly(
          ['child_name','call_name','child_age','tone','push_enabled','push_token','consent_at','created_at']);
      allow update: if request.auth.uid == uid
        && request.resource.data.diff(resource.data).affectedKeys().hasOnly(
          ['child_name','call_name','child_age','tone','push_enabled','push_token']);
      match /{sub=**} {
        allow read: if request.auth.uid == uid;
        allow write: if false;   // 서버(Admin SDK)만
      }
    }
  }
}

// storage.rules
rules_version = '2';
service firebase.storage {
  match /b/{bucket}/o {
    match /users/{uid}/records/{rid}/{file} {
      allow read: if request.auth.uid == uid;
      allow create: if request.auth.uid == uid
        && request.resource.size < 5 * 1024 * 1024
        && request.resource.contentType == 'image/jpeg';
      allow update, delete: if false;
    }
  }
}
```
