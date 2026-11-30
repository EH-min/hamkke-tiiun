# AGENTS.md · 틔운 관찰 일기

이 저장소에서 일하는 **사람과 AI 도구가 가장 먼저 읽는 파일**이다.
기준일 2026-11-30 · 제출 2026-12-14 · 최종 발표 2026-12-22

## 기준이 되는 문서

`docs/` 폴더의 md 파일이 **유일한 기준**이다. FigJam 보드는 회의와 그림 참고용이며, 보드와 md가 다르면 **md가 맞다**. 결정이 바뀌면 md를 고치고, 필요하면 보드에 메모만 남긴다.

| 파일 | 내용 |
|---|---|
| `docs/00-overview.md` | 서비스 요약, 고객, 문제와 해결, 차별점 |
| `docs/01-decisions.md` | 확정된 결정 전부 + 아직 열려 있는 값 |
| `docs/02-ux.md` | IA, 유저 플로우, 화면별 명세 (S1~S13) |
| `docs/03-data-model.md` | Firestore·Storage 구조, 상태 값, 상태 전이, 보안 규칙 |
| `docs/04-api.md` | FastAPI 엔드포인트 |
| `docs/05-agent.md` | LangGraph 에이전트, 판단 규칙, 프롬프트, 로드맵 템플릿 |
| `docs/06-app.md` | Expo 앱 구조, 라이브러리, 업로드·공유·푸시 구현 |
| `docs/07-infra.md` | GCP·Firebase 설정, 환경 변수, 배포 |
| `docs/08-eval.md` | 테스트 데이터, 평가 지표, 출시 기준 |
| `docs/09-privacy.md` | 아이 사진 보호, 법적 확인 사항 |
| `docs/10-plan.md` | 역할, 구현 순서와 완료 기준, 첫 이틀 확인 목록, 위험 |
| `docs/11-planning-brief.md` | 기획 팀용: 산출물과 평가 항목 대응 |

## 누가 무엇을 읽나

| 역할 | 먼저 읽기 | 작업할 때 참고 |
|---|---|---|
| 앱 개발자 | 00, 01, 10 | 02, 03, 06, 07(Firebase 부분), 09 |
| 백엔드 개발자 | 00, 01, 10 | 03, 04, 05, 07, 08, 09 |
| 기획 팀원 | 00, 01, 11 | 02, 05(로드맵 문구·프롬프트), 08, 09 |

## AI 도구 작업 규칙

1. 문서에 없는 필드, 상태 값, API, 화면을 **새로 만들지 않는다**. 필요하면 코드에 `TODO(docs):`를 남기고 사람에게 묻는다.
2. 이름은 문서의 **영문 값을 그대로** 쓴다 (예: `needs_retake`, `leaf_growth`).
3. 앱 타입(`app/src/types/`)과 서버 모델(`server/app/models.py`)은 같은 필드를 유지한다. 한쪽을 바꾸면 다른 쪽과 `docs/03-data-model.md`도 같이 바꾼다.
4. 비밀 값(키, 토큰, 서비스 계정 JSON)은 코드나 저장소에 넣지 않는다.
5. 라이브러리 버전은 설치 시점의 공식 문서로 확인한다. 문서는 "무엇을 쓰는지"만 정한다.
6. 날짜·시간 계산은 항상 한국 시간(KST, Asia/Seoul) 기준이다.
7. 로그에 사진 경로, 일기 본문, 아이 이름을 남기지 않는다.

## 저장소 구조

```
/
├─ AGENTS.md · CLAUDE.md
├─ README.md        # 실행 방법 몇 줄 (앱 실행, 서버 로컬 실행, 배포)
├─ .gitignore
├─ docs/            # 기준 문서
├─ firebase/        # firebase.json, firestore.rules, storage.rules, firestore.indexes.json (앱 개발자, 03-data-model.md)
├─ app/             # Expo 앱 (앱 개발자, 세부 구조는 06-app.md)
├─ server/          # FastAPI + LangGraph (백엔드 개발자, 세부 구조는 07-infra.md)
└─ eval/            # labels.csv, run_eval.py, results/ (백엔드 + 기획, 08-eval.md)
```

- 저장소는 **비공개(private)**. `main` + 기능별 브랜치, 합칠 때 서로 한 번 보기
- **같은 내용을 두 곳에 두는 파일**: `app/src/types/` ↔ `server/app/models.py` (필드), `app/src/config/roadmapTemplates.json` ↔ `server/config/roadmap_templates.json` (내용). 한쪽을 고치면 다른 쪽도 같은 커밋에서 고친다
- **테스트 사진(`eval/images/`)은 저장소에 올리지 않는다.** 웹 사진은 내부 평가용이라 재배포 금지(`09-privacy.md`)이고 용량이 크다. 팀 공유 드라이브에 두고 `labels.csv`의 파일 이름으로 연결한다

`.gitignore`에 최소한 아래를 넣는다:

```
.env
.env.*
!.env.example
*.json.key
service-account*.json
node_modules/
.expo/
__pycache__/
.venv/
eval/images/
```
