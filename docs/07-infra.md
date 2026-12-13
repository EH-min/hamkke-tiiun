# 07 · 인프라 (GCP · Firebase · 배포)

**담당**: 1~2일차에 앱·백엔드 개발자가 **같이** 이 체크리스트대로 세팅한다. 이후 배포는 스크립트 하나로 누구든 할 수 있게 한다. Firebase 콘솔 설정은 앱 개발자(`06-app.md`), 서버 쪽 설정은 백엔드가 주도한다.

## 시작 전 준비물 (1일차 아침)

| # | 준비물 | 담당 |
|---|---|---|
| 1 | GCP 결제 계정 연결 + **예산 알림**(예: 5만 원, 50%·90%·100%에서 메일) | 백엔드 |
| 2 | 두 개발자에게 GCP·Firebase 프로젝트 권한 (편집자) | 백엔드 |
| 3 | GitHub 저장소 생성, `docs/`·`AGENTS.md`·`CLAUDE.md` 올리기, 두 개발자 초대 | 백엔드 |
| 4 | Expo 계정 팀(조직) 만들기, 두 개발자 초대, EAS 프로젝트 연결 | 앱 |
| 5 | 시연 폰 개발자 모드·USB 디버깅 켜기 | 앱 |
| 6 | 각자 개발 PC: Node LTS, Python 3.11+, gcloud CLI, Firebase CLI, EAS CLI (앱 개발자는 Android Studio·SDK 추가) | 각자 |
| 7 | 각자 `gcloud auth application-default login`으로 로컬 인증 (아래 "인증 규칙") | 각자 |

기획 팀원은 계정이나 권한이 필요 없다. 보드와 `docs/`만 본다.

## 인증 규칙 (키 파일 없음)

- **서비스 계정 JSON 키를 내려받지 않는다.** 저장소에 키 파일이 올라가는 사고를 아예 막기 위해서다
- 로컬 개발: 각자 자기 Google 계정으로 `gcloud auth application-default login` → 서버 코드는 기본 인증(ADC)을 그대로 쓴다
- 배포된 Cloud Run: 실행 서비스 계정 ①의 권한으로 동작 (코드에서 키를 읽지 않음)
- 비밀 값(Expo 푸시 토큰 등)은 Secret Manager → Cloud Run 환경 변수로 연결
- 로컬 분석·앨범 작업은 Cloud Tasks를 쓰지 않으므로(`LOCAL=true`) 로컬 OIDC 설정이 필요 없다. 단, `DELETE /me`는 8일 뒤 정리 작업이 필요하므로 로컬에서도 `TASKS_QUEUE`, `TASKS_SA_EMAIL`, `WORKER_URL`, GCP 프로젝트 설정과 Cloud Tasks 접근이 있어야 한다. 설정이 없으면 tombstone을 만들기 전에 `503`으로 거부한다.

## 세팅 체크리스트

- [ ] GCP 프로젝트 생성 + Firebase 연결 (같은 프로젝트)
- [ ] **Firestore를 서울 `asia-northeast3`로 생성** (⚠ 나중에 못 바꿈)
- [ ] API 사용 설정: Cloud Run, Cloud Build, Artifact Registry, Cloud Tasks, Cloud Scheduler, Vertex AI, Cloud Vision, Secret Manager
- [ ] Vertex AI에서 서울 리전 Gemini(Flash 계열) 사용 가능 여부 확인 → `GEMINI_LOCATION`, `GEMINI_MODEL` 확정. 서울이 아니면 `09-privacy.md`의 국외 이전 고지 반영
- [ ] 서비스 계정 ① **Cloud Run 실행용**: Firestore, Storage, Vertex AI, Cloud Vision, Cloud Tasks 작업 생성, Secret 읽기 권한
- [ ] 서비스 계정 ② **Cloud Tasks 호출용**: Cloud Run 호출(Invoker) 권한
- [ ] 서비스 계정 ③ **일일 푸시 Scheduler 전용**: Cloud Run 호출(Invoker) 권한. 서비스 계정 ②와 분리하고 `DAILY_PUSH_SA_EMAIL`에 설정. 이 계정의 토큰 발급 권한은 Cloud Scheduler 서비스 에이전트에만 부여
- [ ] Vertex AI가 Storage 사진(`gs://`)을 읽을 수 있는지 확인
- [ ] Cloud Tasks 큐 `analyze` (서울, 기록 분석, 최대 시도 3 = 처음 포함 3번)
- [ ] Cloud Tasks 큐 `album` (서울, 앨범 생성 전용, 최대 시도 3 = 처음 포함 3번)
- [ ] Cloud Run 서비스: 서울, 요청 제한 시간 120초 이상, **최소 인스턴스 1**, 실행 서비스 계정 ①
- [ ] Cloud Scheduler: 계정 삭제 복구용 `cleanup` 매일 03:00 KST는 필수, OIDC = 서비스 계정 ②. `daily-push` 매일 19:00 KST와 `push-receipts` 매시 20분 KST (`20 * * * *`, `Asia/Seoul`)는 OIDC = 서비스 계정 ③, 각 OIDC audience = `WORKER_URL` (경로·끝 `/` 제외)
- [ ] Secret Manager: Expo 푸시 액세스 토큰 등 비밀 값
- [ ] 배포 스크립트 `server/deploy.sh` (빌드 → Cloud Run 배포 한 번에)

Cloud Run 런타임 서비스 계정(기본 이름 `tiiun-api-runner`)에는 Firebase Auth의 `firebaseauth.users.get`과 `firebaseauth.users.delete` 권한이 필요하다. 둘 다 포함하는 `roles/firebaseauth.admin`을 부여하거나, 최소 권한을 원하면 두 권한을 포함하는 커스텀 역할을 만들어 해당 계정에 부여한다. [Firebase Auth 역할 및 권한](https://docs.cloud.google.com/iam/docs/roles-permissions/firebaseauth)

계정 삭제 API가 노출되기 전에 `bash firebase/deploy_rules.sh <GCP_PROJECT_ID>`를 먼저 실행해 tombstone을 검사하는 Firestore·Storage Rules를 배포한다. 삭제 tombstone이 남아 있는 동안 기존 규칙으로 되돌리지 않는다. 이 스크립트 밖에서 수동 배포할 때도 Storage 서비스 에이전트의 Firestore Rules 권한을 먼저 부여해야 한다. 권한 연동 없이 규칙만 배포하면 해당 Firebase 프로젝트의 Storage 읽기와 업로드가 차단될 수 있다.

## 앱 빌드와 시연용 배포 (앱 개발자)

| 빌드 | EAS 프로필 | 용도 | 설치 |
|---|---|---|---|
| 개발용 빌드 | `development` | 매일 개발. 코드 바꾸면 바로 반영 (개발 PC의 Metro 서버에 연결) | APK 한 번 설치 |
| 시연용 APK | `preview` | 시연·리허설·평가. **배포 서버**에 연결, 개발 PC 없이 동작 | EAS 링크 또는 QR로 설치 |

- `eas.json`에 두 프로필을 두고, `preview`는 `android.buildType: "apk"`
- **⚠ 시연용 APK의 서명 키 SHA-1을 Firebase에 등록한다.** 개발용 빌드와 서명 키가 달라서, 등록하지 않으면 시연용 APK에서만 Google 로그인이 실패한다 (`eas credentials`로 SHA-1 확인)
- **`google-services.json`은 저장소에 없다(`.gitignore`).** EAS 클라우드 빌드는 EAS에 파일 환경 변수 `GOOGLE_SERVICES_JSON`으로 올려 둔 파일을 쓴다(`app/app.config.js`가 `android.googleServicesFile`로 연결, 없으면 `./google-services.json`). 로컬 빌드는 `app/google-services.json`을 둔다
- **OTA 업데이트(EAS Update)는 쓰지 않는다.** 시연 직전에 바뀌는 위험을 없애기 위해서다
- **EAS 대기열 대안**: 무료 플랜은 대기가 몇 시간이 될 수 있다. 1주차 안에 `eas build --local`(개발 PC에서 APK 만들기)을 한 번 성공시켜 둔다. 평소엔 EAS 클라우드, 급할 때만 로컬
- 일정

| 날짜 | 할 일 |
|---|---|
| 1주차 | 개발용 빌드 설치, `eas build --local` 한 번 성공 |
| 12/4 | **첫 시연용 APK** (세로 한 줄 흐름 확인) |
| 12/12 | **최종 시연용 APK 고정**. 이후는 막히는 버그만 고치고 다시 빌드 |
| 발표 전날 | 재설치·재빌드 금지. 시연 계정으로 한 번 돌려 보기만 |

## 서버 `.env.example`

```
GCP_PROJECT=
GCP_REGION=asia-northeast3
GEMINI_LOCATION=
GEMINI_MODEL=
STORAGE_BUCKET=

`STORAGE_BUCKET` is required for record photo upload, read, and cleanup. Set the actual Firebase Storage bucket name in deployment and `server/.env`; the code does not guess a default.
TASKS_QUEUE=analyze
TASKS_ALBUM_QUEUE=album
TASKS_SA_EMAIL=
DAILY_PUSH_SA_EMAIL=
WORKER_URL=
STAGE_CONF_MIN=0.7
LOCAL=false          # 개발 PC에서만 true
LOCAL_FAKE_ANALYSIS=false  # LOCAL=true인 개발 확인에서만 사용
TZ=Asia/Seoul
```

`GEMINI_LOCATION`과 `GEMINI_MODEL`은 실제 분석에 사용할 수 있는 값으로 명시해야 한다. 서울 리전 사용을 우선 검토하되, 해당 모델의 리전 지원 여부를 확인한 뒤 설정한다. 서버는 두 값이 빠진 경우 기본 모델·리전을 추측하지 않고 분석 실패로 처리한다.

계정 삭제는 `TASKS_QUEUE`에 named task로 등록되며, Cloud Tasks는 요청 시각에서 8일 뒤 `POST /tasks/delete-account`를 호출한다. 이 대기 시간은 이미 승인된 Cloud Storage resumable upload가 최대 1주일 동안 완료될 수 있기 때문이다. 첫 정리 뒤 Firebase Auth ID 토큰 만료를 위해 2시간 더 tombstone을 유지한 뒤 두 번째 정리에서 제거한다. Storage Rules의 연동 권한 누락이 전 사용자 업로드·읽기를 막지 않도록 규칙 배포는 `bash firebase/deploy_rules.sh <GCP_PROJECT_ID>`를 사용한다. 이 스크립트는 Firebase Rules 서비스 계정과 Storage 서비스 계정에 필요한 Firestore Rules 권한을 부여한 다음 규칙을 배포한다. Cloud Tasks 재시도 한도 후 복구할 수 있도록 Cloud Scheduler의 일일 작업도 필수이며, Cloud Run 배포 후 `bash server/deploy_cleanup_scheduler.sh`로 생성·갱신한다. 서비스 계정 ②에 Cloud Run Invoker 역할이 있어야 한다.

## 재배 종료 배포

종료 기능은 기본적으로 꺼져 있다.

1. API와 기록 분석 워커 트래픽을 모두 `ended` 상태의 쓰기를 차단하는 호환 리비전으로 옮긴다. 구버전으로 직접 들어오는 경로도 닫고, 구버전에서 이미 실행 중이던 요청과 분석 작업이 모두 끝났는지 확인한다.
2. Firestore 인덱스를 배포하고 준비 상태를 확인한다. `bash server/deploy_cleanup_scheduler.sh`로 계정 삭제(03:00 KST, 120초)와 재배 종료 정리(03:10 KST, 300초) 작업을 서로 다른 이름으로 설정한다. 종료 정리 호출은 실행당 최대 5개 재배를 처리하고, 재배마다 미저장 기록을 최대 25개 정리한다.
3. 종료 정리 작업이 인덱스를 사용해 호환 리비전에서 성공했는지 확인한 뒤 `CULTIVATION_END_ENABLED=true`로 새 종료를 활성화한다.

롤백이 필요하면 먼저 새 종료를 비활성화한다. 이미 종료된 재배와 정리 대기 건이 있으므로 기록 API·분석 워커에는 `ended` 쓰기 차단이 있는 리비전만 사용하고, 종료 정리 작업도 호환 리비전에 유지한다.

## 서버 폴더

```
server/
├─ app/
│  ├─ main.py · auth.py · models.py · settings.py
│  ├─ routers/      # cultivations.py, records.py, users.py, tasks.py
│  └─ services/     # firestore.py, storage.py, queue.py, push.py, vision.py, gemini.py, stages.py
├─ agent/
│  ├─ state.py · graph.py · album_graph.py · fake.py · privacy.py
│  ├─ nodes/        # 노드 하나 = 파일 하나
│  └─ prompts/      # understand.txt, write_draft.txt, chapter.txt
├─ config/          # roadmap_templates.json, thresholds.json, cover_weights.json
├─ Dockerfile · pyproject.toml · deploy.sh · .env.example
```

## 푸시 (`/tasks/daily-push`)

일일 푸시 Scheduler를 활성화하기 전에 `daily_push_state`와 `daily_push_deliveries`의 앱 접근을 차단하는 Firestore Rules를 배포한다. 푸시 기록이 남아 있는 동안에도 이 차단 규칙을 유지한다. 실기기에서 최신 앱이 Android 알림 채널 `guide`를 만들고 토큰을 등록하는지 확인한 뒤 Scheduler를 켠다. 서버 푸시는 이 채널을 지정한다.

19:00 KST, `push_enabled=true`이고 `push_token`이 있는 사용자의 활성 재배를 확인한다. 오늘 가이드(`display_step` 또는 ④의 `guide_index`)가 전날과 달라졌거나, 해당 재배의 마지막 `status=saved` 기록(roadmap/free)이 3일 이상 전이면 템플릿의 현재 `guides` 문구를 Expo Push API로 한 통 보낸다. 저장 기록이 없으면 `planted_at`을 기준 날짜로 쓴다. 발송 직전에 `push_enabled`와 현재 `push_token`을 다시 확인한다. 티켓이 Firestore에 기록된 뒤 같은 날짜의 Scheduler 재호출은 중복 발송하지 않는다. 다만 Expo가 접수한 뒤 응답을 잃은 경우에는 재시도 과정에서 중복 접수될 수 있다(Expo 요청과 Firestore 기록은 하나의 트랜잭션이 아님). 공통 Expo 인증 오류(HTTP 401/403)는 작업 실패로 반환한다. 일시 오류나 진행 중 임대가 있는 사용자를 기록하고 나머지 대상 발송을 계속한 뒤, 미처리 대상이 있으면 Scheduler 재시도를 요청한다. 오늘 가이드 상태는 `daily_push_state/current`에 기록한다. 각 날짜별 결과는 `daily_push_deliveries/{YYYY-MM-DD}`에 둔다. 메시지에는 가이드 문구만 사용하며 아이 이름, 사진, 관찰 메모는 보내지 않는다. 분석 완료 푸시는 없다. `EXPO_ACCESS_TOKEN`은 Expo Push Security를 켠 경우에만 Secret Manager에서 설정한다.

**할 일이 있는 날만 보내기 (2026-12-13 개편, 우선순위 P2, 12/13 기능 동결로 제출 뒤 판단)**: 위 발송 조건(가이드 변경·3일 무기록)을 아래로 바꾼다. 나머지(대상 사용자, 토큰 확인, 중복 방지, 채널 `guide`, 영수증)는 그대로다.
- 오늘(KST) 활성 재배의 지금 상태(`05-agent.md`)를 계산한다. 푸시 대상 코드는 `push` 문구가 있는 `nutrient_day`, `thinning_check`, `harvest_check`, `waiting_long`뿐이다. 그 밖이거나 상황이 없으면 보내지 않는다(`skipped`).
- 같은 할 일이 매일 반복되지 않게 한다. `nutrient_day`는 날짜 조건 자체가 7일에 한 번이라 그날 보낸다. `thinning_check`, `harvest_check`, `waiting_long`은 이 재배에서 그 코드로 **처음 들어선 날 한 번만** 보낸다(`daily_push_state/current.pushed_situations`에 날짜가 있으면 다시 보내지 않는다).
- 제목은 "함께틔운", 본문은 그 코드의 `push` 문구(`{plant_name}` 치환). 아이 이름, 사진, 관찰 메모는 넣지 않는다.
- 하루 한 통을 넘기지 않는다.

매시 20분 KST에 `/tasks/push-receipts`를 호출해 15분 이상 지난 Expo 티켓의 영수증을 조회한다. 영수증 조회 전 날짜만으로 대기 티켓을 삭제하지 않는다. 24시간이 지나 조회할 수 없게 된 경우에만 `expired`로 표시하고, 처리된 결과와 티켓 없이 임대가 만료되거나 해제된 발송 기록은 발송일 이틀 뒤부터 정리한다. Expo가 `DeviceNotRegistered`를 반환하면 저장한 발송 토큰이 현재 사용자 토큰과 일치할 때만 삭제한다. ① 서비스 계정은 데이터·외부 API 접근, ② Cloud Tasks 서비스 계정은 기록·앨범 작업 호출, ③ 전용 Scheduler 서비스 계정은 일일 푸시 및 영수증 경로 호출만 담당한다. `/tasks/daily-push`와 `/tasks/push-receipts`는 `DAILY_PUSH_SA_EMAIL` 일치도 확인하므로 Cloud Tasks 호출 계정만으로는 호출할 수 없다. 임대가 이미 처리 중인 대상이나 Expo 일시 오류가 있으면 다른 대상 발송을 계속하고, 작업 끝에 재시도 응답을 반환한다. Cloud Scheduler의 재시도 정책은 5분 임대 만료 이후 다시 시도하도록 설정한다.

## 비용 메모

Gemini·Vision은 기록당 소액, Cloud Run 최소 인스턴스 1개가 고정 비용의 대부분. 기록당 AI 비용은 `08-eval.md`에서 측정만 한다.
