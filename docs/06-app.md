# 06 · 앱 (Expo) — 앱 개발자 담당

앱 개발자는 앱과 **Firebase 전부**(프로젝트 생성, 인증, 보안 규칙, 인덱스, 푸시 설정)를 맡는다.

## 라우트 (Expo Router)

```
app/app/
├─ _layout.tsx                  # 로그인·동의·프로필·재배 여부로 분기
├─ (onboarding)/login.tsx       # S1
├─ (onboarding)/consent.tsx     # S1-1
├─ (onboarding)/profile.tsx     # S2
├─ (onboarding)/start.tsx       # S3 (다음 재배 때도 사용)
├─ (tabs)/_layout.tsx           # 홈 · 달력 · (촬영 버튼) · 앨범 · 마이
├─ (tabs)/index.tsx             # S4 홈
├─ (tabs)/calendar.tsx          # S8 달력
├─ (tabs)/album.tsx             # S11 앨범
├─ (tabs)/my.tsx                # S12 마이
├─ capture.tsx                  # S6 촬영 (전체 화면 모달, ?date=YYYY-MM-DD)
├─ record/[id].tsx              # S7 기록 쓰기
├─ record/[id]/view.tsx         # S9 기록 상세
├─ roadmap.tsx                  # S5
├─ then-now.tsx                 # S13
└─ complete.tsx                 # S10
```

가운데 탭 버튼은 머무는 탭이 아니라 `capture`를 모달로 연다.

## 폴더

```
app/src/
├─ types/       # enums.ts, user.ts, cultivation.ts, record.ts, album.ts (03-data-model.md와 같음)
├─ hooks/       # useAuth, useUser, useCultivation, useRecord, useMonthRecords, useAlbum
├─ services/    # firebase.ts, api.ts, upload.ts, share.ts, push.ts, callName.ts
├─ components/  # PhotoStrip, StageChip, DraftBox, ProgressSteps, StuckBox, RetakeSheet, FailedBox, CaptureTabButton
└─ config/roadmapTemplates.json
```

## 라이브러리 (버전은 설치 때 확인)

| 용도 | 라이브러리 |
|---|---|
| 로그인 | `@react-native-google-signin/google-signin` → Firebase JS SDK `signInWithCredential`. Auth 영속은 AsyncStorage |
| Firebase | Firebase JS SDK (auth, firestore, storage) |
| 사진 | `expo-image-picker` (여러 장, 앱에서 5장 제한 직접 검사), 카메라는 `expo-camera` 또는 image-picker 카메라 |
| 축소·정보 제거 | `expo-image-manipulator` (회전 반영 → 긴 변 1600 → JPEG 0.8) |
| 이미지 공유 | `react-native-view-shot` + `expo-sharing` |
| 푸시 | `expo-notifications` (토큰을 `users/{uid}.push_token`에 저장). EAS에 FCM 인증 정보 등록 |
| 애니메이션 (앨범 등) | `react-native-reanimated` (앨범 UI 결정 후) |

## 호칭 (`services/callName.ts`)

```ts
// 마지막 글자가 한글이고 받침이 있으면 '이'를 붙인다
export function toCallName(name: string): string {
  const c = name.trim().charCodeAt(name.trim().length - 1);
  const hasBatchim = c >= 0xac00 && c <= 0xd7a3 && (c - 0xac00) % 28 !== 0;
  return hasBatchim ? name.trim() + '이' : name.trim();
}
```

S2 저장 시 `child_name`과 `call_name`을 함께 저장하고, 화면에 "하윤이로 부를게요"를 보여준다.

## 업로드 순서 (`services/upload.ts`)

1. `rid = doc(collection(db, 'users', uid, 'records')).id` (문서는 만들지 않음)
2. 사진마다 축소·다시 저장 → `photo_id` 무작위 생성 → JPEG 출력은 `users/{uid}/records/{rid}/{photo_id}.jpg`, PNG 출력은 `.png` 경로로 업로드한다. 파일 확장자와 `contentType`을 일치시킨다. **2~3장씩 동시에** 올린다 (한 장씩은 느리고, 5장 한꺼번에는 약한 네트워크에서 실패가 는다)
3. `POST /records { record_id: rid, record_date, photos }` (올라간 사진만)
4. `router.replace('/record/' + rid)` → S7이 `useRecord(rid)`로 구독

업로드는 S6 사진 확인 화면에서 [N장 올리기]를 누르면 시작한다. 업로드하는 동안 같은 화면의 **[N장 올리기] 자리에** "사진 올리는 중 2/5"를 보여주고, 버튼·사진 빼기·[사진 더 담기]를 막는다 (`02-ux.md` S6).

### 업로드 실패 처리

| 상황 | 처리 |
|---|---|
| 사진 한 장 업로드 실패 | 그 사진만 자동으로 2번 더 시도. **다시 시도할 때는 새 `photo_id`(새 경로)로 올린다** (Storage 규칙이 같은 경로 덮어쓰기를 막으므로. 실제로는 올라갔는데 응답만 실패한 경우에도 막히지 않음. 남은 사진은 서버가 `photos`에 없으니 쓰지 않음) |
| 그래도 일부만 성공 | "5장 중 3장만 올라갔어요" + [이대로 진행](올라간 사진으로 3단계) / [다시 시도](실패한 사진만) |
| 전부 실패 | "사진을 올리지 못했어요. 인터넷 연결을 확인해 주세요" + [다시 시도] |
| `POST /records` 실패 | 자동으로 2번 더 시도 → 그래도 실패하면 [다시 시도]. **같은 `rid`로 다시 보낸다** (서버가 중복을 막음, `04-api.md`) |
| 업로드 중 앱을 끔 | 그 기록은 버린다 (문서가 없으므로 화면에 안 보임). 남은 사진은 (여유 되면) 7일 정리 작업이 지운다 |

## 시연용 APK

빌드 프로필, 시연용 서명 SHA-1 등록, 일정은 `07-infra.md`의 "앱 빌드와 시연용 배포"를 따른다.

## S7 구현

`record.status` 하나로 가운데 영역만 바꾼다. 상세는 `02-ux.md`의 S7 표.

```tsx
const record = useRecord(id);
switch (record?.status) {
  case 'analyzing':    return isStale(record.updated_at, 5)   // 5분 넘게 진행 없음
                         ? <StuckBox onRetry={retry} />
                         : <ProgressSteps step={record.progress} />;
  case 'needs_retake': return <RetakeSheet reason={record.retake_reason} tip={record.retake_tip} />;
  case 'failed':       return <FailedBox error={record.error} onRetry={retry} onManual={writeMyself} />;
  case 'draft':        return <DraftBox initial={record.draft_text} />;
}
```

`retry`·`free`·`redraft`를 부를 때는 화면에 보이는 기록의 `analysis_run`을 `expected_run`으로 같이 보낸다. 버튼을 두 번 누르거나 네트워크 재시도가 일어나도 서버가 분석을 한 번만 새로 시작한다 (`04-api.md`).

## 화면별 데이터

| 화면 | 읽는 것 |
|---|---|
| S4 홈 | `users/{uid}`, 진행 중 재배, 최근 `saved` 기록 3개, `draft` 기록 수(초안 도착 배지), 2026-12-14 개편 뒤 `cultivations/{cid}/care_plans/current` |
| S5 로드맵 | 재배 문서 + 템플릿 + 단계별 기록 |
| S8 달력 | `records where cultivation_id == X and record_date >= 월초 and <= 월말` |
| S11 앨범 | 재배 중이면 빈 화면 + `cultivations where status == done`의 앨범들, 완료면 `albums/{cid}` |
| S12 마이 | `users/{uid}`, 지난 재배 |
| S13 그때와 지금 | 첫 기록과 최신 기록의 식물 클로즈업(없으면 대표 사진), `step_done_at` |

## 개인화 재배 가이드 (2026-12-14 개편, 명세 확정·구현 전)

서버 계약은 `04-api.md` "관리 계획·관리 기록", 판단 규칙은 `05-agent.md` "재배 관리 그래프", 화면은 `02-ux.md` S4. 앱은 **관리 행동을 직접 판단하지 않는다.** 서버 계획을 보여 주고, 버튼 결과를 서버로 보낸다.

### 새 파일 (앱 담당이 만든다)

```
app/src/types/care.ts                 # 타입 (이번 명세 PR에 포함, 03-data-model.md와 같음)
app/src/mocks/care/*.json             # 상황별 Mock 응답 (이번 명세 PR에 포함)
app/src/hooks/useCarePlan.ts          # care_plans/current 구독 + 필요할 때 다시 계산 요청 + 대체 단계 결정
app/src/services/careApi.ts           # care-plan, care-actions 호출 (request_id 재사용, 재시도)
app/src/components/CareTaskCard.tsx   # 오늘 할 일 카드 (S4)
app/src/components/CareQuestionCard.tsx, CareCheckCard.tsx, CareStatusList.tsx
```

2026-12-15 관리 영역 B안(`02-ux.md` S4): `CareStatusList.tsx`가 다음 관리 일정 줄, [관리 기록 보기] 줄, 관리 기록 시트를 그린다. 줄·요약·시트 행은 `services/careRecords.ts`의 순수 함수(`statusLines`, `scheduleLabel`, `historyRows`, `historySummary`, `waterState`)가 만든다. 오늘 물 채움은 시트가 열려 있을 때만 `hooks/useWaterLog.ts`가 `users/{uid}/cultivations/{cid}/care_logs/water_refill-{KST 오늘}` 문서 하나를 `onSnapshot`으로 구독한다(기존 규칙 `users/{uid}/{collection}/{doc}/**` 본인 읽기, 쓰기는 `care-actions`만). 캐시에서 온 스냅숏(`metadata.fromCache`)은 최신 기록으로 보지 않고, 오류이거나 10초 안에 서버 스냅숏이 없으면 실패로 본다. 실패면 [다시 불러오기]가 구독을 새로 연다. 계정·재배·날짜가 바뀌거나 시트를 닫으면 이전 값을 버리고, 아직 받지 못한 동안 버튼을 막고, 실패와 기록 없음을 나눈다. 한글 줄바꿈은 `keepWords`(낱말 안에 U+2060)로 띄어쓰기에서만 넘긴다. 같은 키의 덮개(`overlays`)가 있으면 문서보다 먼저 쓴다(Mock·`plan_error`). 전체 `care_logs`는 읽지 않는다.

`EXPO_PUBLIC_CARE_MOCK=true`이면 `careApi`가 `app/src/mocks/care/`의 응답을 돌려준다(서버 구현 전 개발용, 시연 APK에서는 끈다).

| Mock 파일 | 화면 상태 |
|---|---|
| `plan_user_a_thinning_due` · `plan_user_b_waiting` | 같은 키트·같은 날 두 사용자 (시연 비교 장면) |
| `plan_weekly_due` · `plan_weekly_overdue` | 주간 관리 예정일 / 지난 일 |
| `plan_question_extension_height` · `plan_extension_pole_due` | 높이 질문 / [네] 뒤 연장 막대 |
| `plan_question_confirm_thinning` | 사진에서 본 솎아주기 확인 질문 |
| `plan_check_growth_stall` · `plan_germination_delay` | 점검 카드 (완료 항목 표시 포함) / 발아 지연 |
| `plan_harvest_check` | 수확 확인 |
| `plan_rules_fallback` | 서버 대체 계획 (버튼 없음) |
| `plan_user_a_after_done` | 완료 뒤 상태 줄과 [되돌리기] |
| `action_done` · `action_snooze` · `action_undo` · `action_replayed` | 버튼 응답 (중복 재전송은 `replayed=true`) |
| `action_answer_extension_yes` · `action_answer_confirm_thinning_yes` | 질문 답 응답 |
| `action_plan_error` · `action_plan_error_snooze` · `action_plan_error_undo` · `action_plan_error_answer` | 기록은 저장됐지만 계획을 못 만든 경우 (동작별, 아래 "`plan_error` 처리") |
| `action_replayed_after_undo` | 되돌린 뒤 늦게 도착한 완료 재전송: `replayed=true`, 상태는 `canceled` 유지 |
| `errors.json` | 404·409·422·503 오류 본문 |

모든 Mock은 서버 모델(`CarePlanResponse`, `CareActionResponse`)로 검증해 만들었다. 로딩·빈 상태(계획 문서 없음)는 Mock 없이 훅 상태로 만든다.

### 계획을 고르는 순서 (서버 장애 대비)

| 단계 | 조건 | 보여 줄 것 |
|---|---|---|
| 1 | `care_plans/current`가 있고 `plan_date` = 오늘(KST) | 그 계획. 버튼 직후에는 `care-actions` 응답의 `plan`을 먼저 보여 주고, Firestore 구독이 같은 계획을 받으면 그대로 둔다 |
| 2 | 다시 계산 요청이 실패(`503`, 네트워크)했지만 1의 문서가 있다 | 그 계획(Firestore 오프라인 캐시 포함). 이번 세션에 앱이 완료·미루기한 `entry_key`는 숨긴다 |
| 3 | 오늘 날짜 계획이 없고 요청도 실패 | `situation.ts`로 계산한 **안전한 관찰 가이드**(`05-agent.md` "안전한 대체 계획" 표). `nutrient_day`·`thinning_check`·`leaf_growing`은 단계 가이드로 바꾼다. 버튼·질문·점검·다음 일정·상태 줄 없음. 카드 아래 회색 한 줄 "관리 기록을 불러오지 못해 기본 안내를 보여 드려요" |

어제 날짜의 계획은 보여 주지 않는다(완료한 관리가 다시 나올 수 있다).

### 다시 계산을 요청하는 때

- 홈 화면이 포커스를 받을 때 `care_plans/current`가 없거나 `plan_date`가 오늘이 아니면 `POST /cultivations/{cid}/care-plan`을 **한 번** 부른다(포커스마다 한 번, 진행 중이면 다시 부르지 않음)
- 앱이 백그라운드에서 돌아왔는데 KST 날짜가 바뀌었으면 위와 같이 한 번
- 기록 저장·삭제 뒤에는 서버가 다시 계산하므로 앱은 부르지 않는다(구독으로 받음)

### `situation.ts`를 쓰는 곳

| 곳 | 개편 뒤 |
|---|---|
| 홈 오늘의 재배 가이드 (`(tabs)/index.tsx`) | 계획 1·2단계면 계획을 쓴다. 3단계에서만 `growthSituation` + 안전 코드 표 |
| 홈 가족 활동 `stateKey` (`(tabs)/index.tsx`) | 서버와 같은 규칙(`05-agent.md` "관리 계획 연동")으로 만든다: 계획 1·2단계면 `today`에서 `activity_situation`·`care_basis`, 3단계면 `growthSituation` + 안전 코드 표 + `fallback`. 계획이 정해진 뒤(또는 3초 대체 뒤) 추천을 요청한다 |
| 기록 질문 (`services/recordQuestion.ts`) | 기록 날짜가 오늘이고 1·2단계 계획이 있으면 `plan.today.child_question`. 아니면 지금처럼 기록 날짜로 계산하되 안전 코드 표를 적용(지난 날짜 기록에 영양제 질문을 내지 않음) |
| 로드맵 (`roadmap.tsx`) | `expectedHarvestDate`만 쓰므로 바꾸지 않는다. 솎아주기 카드의 완료 표시는 `02-ux.md` S5(여유 시) |

### 버튼 처리 (완료·미루기·되돌리기·답)

1. 누르는 순간 `request_id = uuid()`를 만들고 버튼을 비활성화(진행 표시)
2. `care-actions` 호출. 네트워크 오류·`503 CARE_LOG_UNAVAILABLE`이면 **같은 `request_id`로** 1초, 3초 뒤 최대 2번 다시 보낸다
3. `200`이면 응답의 `plan`으로 화면을 바꾼다. `plan_error`가 있으면 아래 "`plan_error` 처리"
4. 완료 직후 하단 스낵바 "기록했어요 · 되돌리기"(5초). [되돌리기] = 응답 `entry.entry_key`로 `undo` (새 `request_id`). 오늘 완료한 항목은 상태 줄에서도 [되돌리기]가 되며, 상태 줄의 `entry_key`로 보낸다(`can_undo`). 문구나 `log_type`으로 키를 추측하지 않는다
5. 최종 실패면 버튼을 원래대로 돌리고 "저장하지 못했어요. 잠시 뒤 다시 눌러 주세요"
6. `409 CULTIVATION_ENDED`면 카드를 숨기고 홈을 갱신, `422 INVALID_ENTRY_KEY`면 `care-plan`을 다시 불러 화면을 맞춘다

같은 버튼을 빠르게 두 번 눌러도 1의 비활성화로 한 번만 보낸다. 서버도 같은 할 일을 문서 하나로 저장하고, 그 기록에 적용한 요청 id를 기억하므로(`request_ids`) 늦게 도착한 재전송이 되돌리기를 덮어쓰지 않는다.

### `plan_error` 처리 (2026-12-14 교차 검토 보완)

`plan_error`는 **기록은 저장됐고 계획만 못 만든** 경우다. 같은 요청을 다시 보내지 않는다. 앱은 응답의 `entry`로 지금 보고 있는 계획 위에 **임시 덮개**(메모리에만, `entry_key` 기준)를 씌운다. 덮개는 `computed_at`이 그 버튼을 누른 시각보다 늦은 계획이 오면(응답·Firestore 구독 모두) 지운다.

| 동작 | 화면 표시 | 하지 않는 것 |
|---|---|---|
| `done` | 그 할 일 카드에 "기록했어요" 체크, 버튼 없음. 상태 줄의 그 종류를 "{오늘} 완료"로 바꾸고 [되돌리기] 유지(`entry.entry_key`). 스낵바 "기록했어요 · 되돌리기" | 다음 할 일을 앱이 추측해 보여 주지 않는다 |
| `snooze` | 그 할 일 카드에 "내일 다시 알려 드릴게요", 버튼 없음. 스낵바 같은 문구 | 다음 일정 목록을 고치지 않는다 |
| `undo` | 그 `entry_key`의 상태 줄에서 완료 날짜와 [되돌리기]를 빼고 "되돌렸어요"로 보인다. 스낵바 "되돌렸어요" | 되돌린 할 일을 오늘 할 일로 다시 띄우지 않는다(다시 할 날인지는 계획이 정한다) |
| `answer` | 질문 카드를 닫고 스낵바 "답을 저장했어요" | [네]여도 연장 막대·완료 표시를 앱이 만들지 않는다 |

재계산: 네 동작 모두 3초 뒤 `care-plan`을 한 번 부른다. 그래도 실패하면 덮개를 둔 채 다음 화면 포커스·앱 복귀 때 다시 부른다(계획 문서가 없거나 날짜가 지났을 때의 기존 새로고침 규칙과 같이). 덮개가 있는 동안 그 `entry_key`에 대한 버튼은 상태 줄의 [되돌리기]만 남긴다. 날짜가 바뀌면 덮개를 버리고 새 계획을 요청한다.

### 화면 상태

| 상태 | 처리 |
|---|---|
| 로딩 (계획 문서도 없고 요청 중) | 카드 자리에 스켈레톤. 3초 넘으면 3단계 대체를 보여 주고 응답이 오면 바꾼다 |
| 정상 | `02-ux.md` S4 |
| 빈 상태 (재배 없음) | 기존 홈 그대로. 계획 요청 안 함 |
| 재배 종료·수확 | 계획 카드 없음. 기존 화면 |
| 오류 | 위 2·3단계 |
| 대체 계획 (`source=rules_fallback`) | 버튼 없는 관찰 카드. 회색 안내 한 줄은 3단계와 같음 |

### 재배 알림 (마이·알림 누르기)

- S12 마이: 이름 "재배 알림", 설명 "영양제, 솎아주기 등 확인할 일이 있는 날 오후 7시에 알려드려요." ON/OFF만(`push_enabled`). 시간·요일 설정은 없다
- 알림을 누르면 `data.type == "care_task"`일 때 홈 탭으로 이동하고 `care-plan`을 한 번 요청한다(앱이 꺼져 있었으면 시작 후 같은 처리). `data`가 없는 개편 전 알림은 지금처럼 앱만 연다
- 알림 채널 `guide`, 토큰 등록(`services/push.ts`)은 바꾸지 않는다

### 구버전 앱 호환

서버는 재배 문서·기록 문서의 기존 필드를 바꾸지 않는다. 구버전 APK는 새 컬렉션을 읽지 않고 지금처럼 `situation.ts`로 홈을 그린다(영양제 안내가 완료 기록과 무관하게 나온다). 알림 본문만 새 문구로 받는다.

## 사진 표시와 공유

- 사진은 `getDownloadURL`로 받아 앱 안에서만 표시. URL을 공유하거나 로그에 남기지 않는다
- 공유는 화면을 `react-native-view-shot`으로 캡처해 `expo-sharing`으로

## 앨범 화면 (A안 "그림책", 상세는 `02-ux.md` S11)

서버 데이터: `chapters`(단계별 아이·식물 사진과 글, `first_date`~`last_date`), `cover_child`·`cover_plant`, `plant_sequence`(식물 클로즈업 날짜순).

| 부분 | 구현 | 대체 규칙 |
|---|---|---|
| 플립북 표지 | `plant_sequence` 이미지를 미리 불러온 뒤 0.15~0.2초 간격으로 교차 전환(Reanimated 투명도) | 4장 미만이면 첫날·마지막 날 정지 표지 |
| 본문 페이지 | 가로 페이저(챕터마다 한 페이지) | — |
| 책갈피 탭 | 아이 / 식물 전환, 같은 페이지 위치 유지 | 식물 사진 없는 챕터는 `child_photo` 또는 대표 사진 |
| 비교 슬라이더 | 두 이미지를 겹치고 드래그로 경계선 이동 | 클로즈업 없으면 첫날·마지막 날 대표 사진 |
| 공유 | 페이지·표지를 `react-native-view-shot`으로 캡처 | — |
| 3D 넘김 (여유 되면) | 페이저 위에 왼쪽 모서리 축 회전 효과만 덧입힘 | 안 되면 가로 넘김 그대로 |

순서: 가로 페이저 → 책갈피 탭 → 정지 표지 → 비교 슬라이더 → 플립북 → (3D 넘김). 앞 단계만으로도 앨범이 완성된 상태가 되게 만든다.

## Firebase 설정 (앱 개발자)

- [ ] Firebase 프로젝트 = GCP 프로젝트 (백엔드와 같이 생성). **Firestore 위치는 서울 `asia-northeast3`**
- [ ] 안드로이드 앱 등록, Google 로그인 사용 설정, **SHA-1 등록: 디버그 키 + 개발용 빌드 키 + 시연용 APK 키** (`eas credentials`로 확인)
- [ ] `firestore.rules`, `storage.rules`, `firestore.indexes.json` 작성·배포, 에뮬레이터로 확인
- [ ] EAS에 FCM 인증 정보 등록 (푸시)
- [ ] (막히면) 시연용 이메일 로그인 사용 설정

## 앱 `.env.example`

```
EXPO_PUBLIC_API_BASE_URL=
EXPO_PUBLIC_FIREBASE_API_KEY=
EXPO_PUBLIC_FIREBASE_AUTH_DOMAIN=
EXPO_PUBLIC_FIREBASE_PROJECT_ID=
EXPO_PUBLIC_FIREBASE_STORAGE_BUCKET=
EXPO_PUBLIC_FIREBASE_APP_ID=
EXPO_PUBLIC_GOOGLE_WEB_CLIENT_ID=
```
