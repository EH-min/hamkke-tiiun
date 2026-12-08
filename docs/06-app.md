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
| S4 홈 | `users/{uid}`, 진행 중 재배, 최근 `saved` 기록 3개, `draft` 기록 수(초안 도착 배지) |
| S5 로드맵 | 재배 문서 + 템플릿 + 단계별 기록 |
| S8 달력 | `records where cultivation_id == X and record_date >= 월초 and <= 월말` |
| S11 앨범 | 재배 중이면 빈 화면 + `cultivations where status == done`의 앨범들, 완료면 `albums/{cid}` |
| S12 마이 | `users/{uid}`, 지난 재배 |
| S13 그때와 지금 | 첫 기록과 최신 기록의 식물 클로즈업(없으면 대표 사진), `step_done_at` |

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
