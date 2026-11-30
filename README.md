# 함께틔운

기준 문서는 `docs/`, 작업 규칙은 `AGENTS.md`. 자세한 내용은 `docs/06-app.md`, `docs/07-infra.md`.

## 앱 실행 (안드로이드 개발용 빌드)

필요: Node 22.13+ (Expo SDK 58), JDK 17+, Android Studio SDK (compileSdk 37), 에뮬레이터 또는 USB 디버깅을 켠 폰.

```bash
cd app
npm install
npx expo run:android      # 처음 한 번: 네이티브 빌드 후 기기에 설치 (android/ 폴더는 자동 생성, 저장소에는 올리지 않음)
npx expo start --dev-client   # 이후 매일: Metro만 켜면 설치된 앱이 연결됨
```

## 서버 로컬 실행

필요: Python 3.12+, Google Cloud CLI. Firebase Admin SDK와 Vertex AI Gemini는 Google Cloud ADC를 사용한다. 로컬 인증은 `docs/07-infra.md`의 인증 규칙에 따라 실행한다.

```powershell
gcloud auth application-default login
cd server
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e .
```

현재 `server/.env.example`은 없고 서버도 `.env` 파일을 자동으로 읽지 않는다. 실행하는 PowerShell 세션에서 필요한 환경 변수를 지정한다. `GCP_PROJECT`는 Gemini 클라이언트에 필요하며, `GEMINI_LOCATION`과 `GEMINI_MODEL`은 `docs/07-infra.md`에서 프로젝트 설정을 확정한 값을 사용한다. 버킷 설정이 필요한 경우에만 `STORAGE_BUCKET`을 지정한다.

```powershell
$env:GCP_PROJECT = "<GCP 프로젝트 ID>"
$env:GEMINI_LOCATION = "<확정한 Gemini 리전>"
$env:GEMINI_MODEL = "<확정한 Gemini 모델>"
# 필요한 경우에만 설정
$env:STORAGE_BUCKET = "<Storage 버킷 이름>"
```

환경 변수와 ADC가 설정된 같은 세션에서 서버를 실행한다.

```powershell
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

서버 확인: `http://127.0.0.1:8000/health`, API 문서: `http://127.0.0.1:8000/docs`. 현재 저장소에는 배포용 Dockerfile이나 배포 스크립트가 없어 로컬 실행만 안내한다.
