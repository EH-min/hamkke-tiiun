# 함께틔운

<div align="center">
  <a href="https://www.figma.com/design/dTDQzqGjOhUgEic9tYvGzs/%EC%8B%A4%EC%A0%84%ED%94%84%EB%A1%9C%EC%A0%9D%ED%8A%B8?node-id=723-12082"><img src="./docs/images/poster.png" width="100%" alt="LG 틔운 미니를 지켜보는 아이와 함께틔운의 홈, 달력, 시작 화면, 일기 쓰기, 성장 비교 화면"></a>
  <h3>오늘의 돌봄부터 함께한 기억까지</h3>
  <p>아이와 함께 LG 틔운 미니로 식물을 키우는 가족을 위한 <b>식물 돌봄 일기</b></p>
  <p>
    <a href="#features">앱 화면</a> ·
    <a href="https://www.figma.com/design/dTDQzqGjOhUgEic9tYvGzs/%EC%8B%A4%EC%A0%84%ED%94%84%EB%A1%9C%EC%A0%9D%ED%8A%B8?node-id=0-1">Figma</a> ·
    <a href="#architecture">시스템 아키텍처</a> ·
    <a href="#stack">기술 스택</a> ·
    <a href="#run">실행 방법</a>
  </p>
</div>

## 🌱 서비스 소개

**함께틔운**은 4~7세 아이와 부모가 씨앗을 심은 날부터 수확한 날까지 함께 쓰는 **식물 돌봄 일기**입니다.

첫 싹이 돋은 날에는 아이와 떡잎을 들여다보고, 잎이 무성해지면 어떤 싹을 남길지 함께 고릅니다. 함께틔운은 식물이 자라는 단계에 맞춰 **오늘 할 일과 아이에게 건넬 질문**을 알려 줍니다.

사진을 올리면 AI가 지난 사진과 비교해 일기 초안을 씁니다. 여기에 그날 아이가 한 말이나 부모가 기억하고 싶은 순간을 보태 보세요. 수확할 때쯤이면 하루하루의 기록이 **한 권의 가족 앨범**이 됩니다.

## 🎯 프로젝트 목표

- **돌봄** · 작물별 재배 일정에 맞춰 영양제를 주거나 솎아줄 때를 알려 줍니다.
- **발견** · “새싹 잎은 무엇을 닮았어?”처럼 아이가 직접 보고 답할 수 있는 질문과 활동을 제안합니다.
- **기록** · 사진을 찍은 날에 일기를 쓰지 못해도 달력에서 지난 날짜를 골라 그날의 관찰을 남길 수 있습니다.

<a id="features"></a>

## 📱 주요 기능

이미지를 누르면 해당 Figma 화면이 열립니다. 일기와 앨범의 글은 서비스 소개를 위해 작성한 예시입니다.

<h3 align="center">🌿 재배 시작과 오늘의 돌봄</h3>

**17종의 씨앗 키트** 중 심은 키트를 고르고 날짜를 입력하면, 홈에서 오늘 할 일과 그 이유를 확인할 수 있습니다. 예를 들어 잎이 조명에 가까워질 때는 식물의 키를 재고 연장 막대를 끼우는 방법을 안내합니다. **성장 로드맵**에서는 지금까지 거친 단계와 다음에 준비할 일을 한눈에 볼 수 있습니다.

<div align="center">
  <table>
    <tr>
      <td align="center"><a href="https://www.figma.com/design/dTDQzqGjOhUgEic9tYvGzs/%EC%8B%A4%EC%A0%84%ED%94%84%EB%A1%9C%EC%A0%9D%ED%8A%B8?node-id=522-8640"><img src="./docs/images/kit.png" width="240" alt="잎채소와 허브, 꽃, 열매 중 씨앗 키트를 고르는 화면"></a></td>
      <td align="center"><a href="https://www.figma.com/design/dTDQzqGjOhUgEic9tYvGzs/%EC%8B%A4%EC%A0%84%ED%94%84%EB%A1%9C%EC%A0%9D%ED%8A%B8?node-id=665-11820"><img src="./docs/images/home.png" width="240" alt="비타민을 심은 지 23일째에 키를 재는 방법과 아이에게 건넬 질문"></a></td>
      <td align="center"><a href="https://www.figma.com/design/dTDQzqGjOhUgEic9tYvGzs/%EC%8B%A4%EC%A0%84%ED%94%84%EB%A1%9C%EC%A0%9D%ED%8A%B8?node-id=666-11596"><img src="./docs/images/roadmap.png" width="240" alt="첫 새싹을 만난 단계에서 그림으로 확인하는 솎아주기 방법"></a></td>
    </tr>
    <tr>
      <td align="center"><b>씨앗 키트 선택</b></td>
      <td align="center"><b>오늘의 재배 가이드</b></td>
      <td align="center"><b>성장 로드맵</b></td>
    </tr>
  </table>
</div>

<h3 align="center">📸 사진으로 쓰는 관찰 일기</h3>

사진을 **한 번에 최대 5장** 올리면 AI가 지난 사진과 비교해 달라진 점을 찾고 일기 초안을 씁니다. 부모는 대표 사진과 성장 단계를 바꾸고, 아이가 실제로 한 말을 직접 적어 저장합니다.

<div align="center">
  <table>
    <tr>
      <td align="center"><a href="https://www.figma.com/design/dTDQzqGjOhUgEic9tYvGzs/%EC%8B%A4%EC%A0%84%ED%94%84%EB%A1%9C%EC%A0%9D%ED%8A%B8?node-id=667-11645"><img src="./docs/images/camera.png" width="240" alt="식물 전체가 선명하게 보이도록 안내하는 카메라"></a></td>
      <td align="center"><a href="https://www.figma.com/design/dTDQzqGjOhUgEic9tYvGzs/%EC%8B%A4%EC%A0%84%ED%94%84%EB%A1%9C%EC%A0%9D%ED%8A%B8?node-id=667-11747"><img src="./docs/images/diary.png" width="240" alt="새싹을 발견한 날의 대표 사진과 아이에게 건넬 질문, AI 일기 초안"></a></td>
      <td align="center"><a href="https://www.figma.com/design/dTDQzqGjOhUgEic9tYvGzs/%EC%8B%A4%EC%A0%84%ED%94%84%EB%A1%9C%EC%A0%9D%ED%8A%B8?node-id=667-11818"><img src="./docs/images/edit.png" width="240" alt="같은 씨앗 키트에 청치마상추 떡잎이 돋기 전과 후의 사진을 비교하는 일기"></a></td>
    </tr>
    <tr>
      <td align="center"><b>사진 촬영</b></td>
      <td align="center"><b>AI 일기 초안</b></td>
      <td align="center"><b>지난 기록과 비교</b></td>
    </tr>
  </table>
</div>

<h3 align="center">🗓️ 첫날부터 수확까지</h3>

달력에서 날짜별 사진과 일기를 다시 읽고, **그때와 지금**에서 첫날과 최근 사진을 나란히 비교합니다. 수확을 마치면 그동안 모은 기록으로 앨범을 만듭니다.

<div align="center">
  <table>
    <tr>
      <td align="center"><a href="https://www.figma.com/design/dTDQzqGjOhUgEic9tYvGzs/%EC%8B%A4%EC%A0%84%ED%94%84%EB%A1%9C%EC%A0%9D%ED%8A%B8?node-id=328-4280"><img src="./docs/images/calendar.png" width="240" alt="사진이 있는 날과 선택한 날짜의 일기를 보여 주는 달력"></a></td>
      <td align="center"><a href="https://www.figma.com/design/dTDQzqGjOhUgEic9tYvGzs/%EC%8B%A4%EC%A0%84%ED%94%84%EB%A1%9C%EC%A0%9D%ED%8A%B8?node-id=668-12093"><img src="./docs/images/compare.png" width="240" alt="첫날과 40일 뒤의 비타민 사진을 비교하는 화면과 성장 스티커"></a></td>
      <td align="center"><a href="https://www.figma.com/design/dTDQzqGjOhUgEic9tYvGzs/%EC%8B%A4%EC%A0%84%ED%94%84%EB%A1%9C%EC%A0%9D%ED%8A%B8?node-id=522-10237"><img src="./docs/images/finish.png" width="240" alt="청치마상추 수확을 확인하고 앨범 만들기를 시작하는 화면"></a></td>
    </tr>
    <tr>
      <td align="center"><b>날짜별 관찰 기록</b></td>
      <td align="center"><b>그때와 지금</b></td>
      <td align="center"><b>수확과 앨범 만들기</b></td>
    </tr>
  </table>
</div>

<h3 align="center">📖 가족 앨범과 다음 재배</h3>

앨범을 펼치면 **성장 단계별로 모은 사진과 이야기**를 읽을 수 있습니다. 잎이 자라던 시기에 찍은 사진을 모아 보거나, 마음에 드는 한 장을 가족에게 공유해 보세요. 다음에 키울 작물이 고민된다면 지난 재배 기록과 세 가지 질문에 대한 답을 바탕으로 키트를 추천받을 수 있습니다.

<div align="center">
  <table>
    <tr>
      <td align="center"><a href="https://www.figma.com/design/dTDQzqGjOhUgEic9tYvGzs/%EC%8B%A4%EC%A0%84%ED%94%84%EB%A1%9C%EC%A0%9D%ED%8A%B8?node-id=522-10470"><img src="./docs/images/album.png" width="240" alt="씨앗을 심은 날부터 수확한 날까지 사진과 일기를 모은 청치마상추 앨범"></a></td>
      <td align="center"><a href="https://www.figma.com/design/dTDQzqGjOhUgEic9tYvGzs/%EC%8B%A4%EC%A0%84%ED%94%84%EB%A1%9C%EC%A0%9D%ED%8A%B8?node-id=522-10597"><img src="./docs/images/harvest.png" width="240" alt="상추 잎이 무성해진 사이 혼자서도 물을 채우게 된 지성이의 모습을 담은 앨범 본문"></a></td>
      <td align="center"><a href="https://www.figma.com/design/dTDQzqGjOhUgEic9tYvGzs/%EC%8B%A4%EC%A0%84%ED%94%84%EB%A1%9C%EC%A0%9D%ED%8A%B8?node-id=522-10942"><img src="./docs/images/recommend.png" width="240" alt="방울토마토, 버터헤드상추, 깻잎을 추천하는 이유와 키트 선택 버튼"></a></td>
    </tr>
    <tr>
      <td align="center"><b>성장 앨범 표지</b></td>
      <td align="center"><b>잎이 자라요</b></td>
      <td align="center"><b>다음 키트 추천</b></td>
    </tr>
  </table>
</div>

## 🎨 UI 설계

<p align="center">
  <a href="https://www.figma.com/design/dTDQzqGjOhUgEic9tYvGzs/%EC%8B%A4%EC%A0%84%ED%94%84%EB%A1%9C%EC%A0%9D%ED%8A%B8?node-id=96-1107"><img src="./docs/images/map.png" width="100%" alt="홈, 달력, 촬영, 앨범, 마이 탭과 기록 상세 화면의 연결 구조"></a>
</p>

<p align="center">
  <a href="https://www.figma.com/design/dTDQzqGjOhUgEic9tYvGzs/%EC%8B%A4%EC%A0%84%ED%94%84%EB%A1%9C%EC%A0%9D%ED%8A%B8?node-id=0-1"><b>Figma 전체 보기</b></a> ·
  <a href="https://www.figma.com/design/dTDQzqGjOhUgEic9tYvGzs/%EC%8B%A4%EC%A0%84%ED%94%84%EB%A1%9C%EC%A0%9D%ED%8A%B8?node-id=497-8308">화면 길잡이</a> ·
  <a href="https://www.figma.com/design/dTDQzqGjOhUgEic9tYvGzs/%EC%8B%A4%EC%A0%84%ED%94%84%EB%A1%9C%EC%A0%9D%ED%8A%B8?node-id=522-8496">첫 일기부터 앨범까지</a>
</p>

<a id="architecture"></a>

## 🏗️ 시스템 아키텍처

<p align="center">
  <img src="./docs/images/architecture.png" width="100%" alt="함께틔운 시스템 아키텍처. 앱은 Firebase Auth로 사용자를 인증하고 Firestore와 Cloud Storage에 연결합니다. Cloud Run의 FastAPI가 Cloud Tasks에 작업을 등록하면 LangGraph가 Gemini와 Vision으로 사진을 분석하고 결과를 저장합니다.">
</p>

### 사진 한 장이 일기가 되기까지

1. **업로드** · 앱이 사진을 Cloud Storage에 올리고 FastAPI에 기록 생성을 요청합니다.
2. **사진 검사** · Cloud Tasks가 분석 작업을 전달합니다. 서버에서 밝기와 선명도를 확인하고 Cloud Vision SafeSearch로 사진을 검사합니다. 쓸 수 있는 사진이 없으면 재촬영을 안내합니다.
3. **비교와 초안 작성** · LangGraph가 분석 순서를 제어합니다. Gemini는 식물의 성장 단계와 사진 속 활동을 파악하고, 비교할 이전 사진이 있으면 달라진 점을 찾아 일기 초안에 반영합니다.
4. **확인과 저장** · 부모가 초안을 검토하고 저장하면 달력에 기록이 남습니다. 재배 가이드는 성장 단계와 키트별 재배 기준, 관리 이력을 함께 반영합니다.

<details>
<summary><b>🗂️ Firestore 데이터 구조</b></summary>

각 사용자 문서 `users/{uid}` 아래에 재배, 기록, 앨범을 나누어 저장합니다.

| 하위 경로 | 저장하는 내용 |
| --- | --- |
| `cultivations/{cid}` | 한 번의 재배에 사용한 키트, 심은 날, 성장 단계 |
| `cultivations/{cid}/care_plans/current` | 오늘의 관리 계획 |
| `cultivations/{cid}/care_logs/{entry_key}` | 관리 완료, 미루기, 확인 질문에 대한 답 |
| `records/{rid}` | 날짜별 사진 정보와 관찰 일기 |
| `albums/{cid}` | 같은 재배 ID로 연결한 성장 앨범 |

[데이터 모델](https://github.com/EH-min/hamkke-tiiun/blob/main/docs/03-data-model.md) · [API 명세](https://github.com/EH-min/hamkke-tiiun/blob/main/docs/04-api.md) · [AI 에이전트 설계](https://github.com/EH-min/hamkke-tiiun/blob/main/docs/05-agent.md)

</details>

<a id="stack"></a>

## 🛠️ 기술 스택

### Android 앱

<p>
  <img src="./docs/images/stack/react-native.svg" alt="React Native">
  <img src="./docs/images/stack/typescript.svg" alt="TypeScript">
  <img src="./docs/images/stack/expo-sdk-58.svg" alt="Expo SDK 58">
  <img src="./docs/images/stack/expo-router.svg" alt="Expo Router">
</p>

### 백엔드

<p>
  <img src="./docs/images/stack/python.svg" alt="Python">
  <img src="./docs/images/stack/fastapi.svg" alt="FastAPI">
  <img src="./docs/images/stack/pydantic.svg" alt="Pydantic">
  <img src="./docs/images/stack/uvicorn.svg" alt="Uvicorn">
</p>

### AI

<p>
  <img src="./docs/images/stack/langgraph.svg" alt="LangGraph">
  <img src="./docs/images/stack/gemini.svg" alt="Gemini">
  <img src="./docs/images/stack/vertex-ai.svg" alt="Vertex AI">
  <img src="./docs/images/stack/cloud-vision-api.svg" alt="Cloud Vision API">
</p>

### 인증 및 저장소

<p>
  <img src="./docs/images/stack/firebase-authentication.svg" alt="Firebase Authentication">
  <img src="./docs/images/stack/cloud-firestore.svg" alt="Cloud Firestore">
  <img src="./docs/images/stack/cloud-storage.svg" alt="Cloud Storage">
</p>

### 배포 및 작업 처리

<p>
  <img src="./docs/images/stack/docker.svg" alt="Docker">
  <img src="./docs/images/stack/cloud-run.svg" alt="Cloud Run">
  <img src="./docs/images/stack/cloud-tasks.svg" alt="Cloud Tasks">
  <img src="./docs/images/stack/eas-build.svg" alt="EAS Build">
</p>

### 설계 및 협업

<p>
  <img src="./docs/images/stack/figma.svg" alt="Figma">
  <img src="./docs/images/stack/github.svg" alt="GitHub">
</p>

## 🗓️ 프로젝트 기간 및 팀

**LG AX 실전프로젝트** · 홈가드닝 식물 케어 코치<br>
2026년 11월 ~ 12월 · 총 6명

| 담당 | 주요 작업 |
| --- | --- |
| 앱 · [@EH-min](https://github.com/EH-min) | Android 앱, Firebase 연동, 재배 가이드와 가족 활동, 빌드 및 배포 |
| 백엔드 · [@didd1e](https://github.com/didd1e) | FastAPI, LangGraph 사진 분석, 성장 앨범, 키트 추천 및 AI 평가 |
| 서비스 기획 · 4명 | 사용자 시나리오, 재배 안내 문구, 테스트 사진 수집과 분류, 일기 초안 평가 |

<a id="run"></a>

## 🚀 실행 방법

<details>
<summary><b>Android 개발용 빌드</b></summary>

Node.js 22.13 이상, JDK 17 이상, Android SDK 37과 에뮬레이터 또는 USB 디버깅을 켠 Android 기기가 필요합니다.

1. `app/.env.example`을 참고해 `app/.env`에 API 주소와 Firebase 및 Google 로그인 설정을 입력합니다.
2. Firebase에서 받은 `google-services.json`을 `app/`에 둡니다.
3. 저장소 루트에서 다음 명령으로 개발용 앱을 설치합니다.

```bash
cd app
npm install
npx expo run:android
```

설치 후에는 `app/`에서 `npx expo start --dev-client`로 개발 서버를 실행합니다.

[앱 설정 문서](https://github.com/EH-min/hamkke-tiiun/blob/main/docs/06-app.md)

</details>

<details>
<summary><b>FastAPI 로컬 서버</b></summary>

Python 3.11 이상과 Google Cloud CLI가 필요합니다. `server/.env.example`을 참고해 `server/.env`에 Google Cloud 프로젝트, Storage 버킷, Gemini 모델과 리전을 설정하고 로컬 분석용으로 `LOCAL=true`를 지정합니다.

```bash
cd server
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
gcloud auth application-default login
set -a
source .env
set +a
python -m uvicorn app.main:app --reload --port 8080
```

로컬에서도 Firebase 및 Google Cloud 리소스에 접근할 권한이 필요합니다. 배포 설정은 [인프라 문서](https://github.com/EH-min/hamkke-tiiun/blob/main/docs/07-infra.md)를 참고하세요.

</details>
