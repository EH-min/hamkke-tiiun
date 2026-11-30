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

## 서버 로컬 실행 · 배포

`server/`가 만들어지면 추가한다.
