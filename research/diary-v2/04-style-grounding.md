# Phase 2.3 일기 문체·사실성 개선

기준일 2026-12-17 (KST) · 브랜치 `feat/diary-quality-v2` (커밋 안 함) · 실제 Gemini 호출 없음

Phase 2.2 파일럿(`03-pilot-evaluation.md`)의 독립 검토에서는 분량이 늘었지만 다음 문제가 남았다.

- 선호: 변경 전 6, 변경 후 5, 같음 1
- 남은 문제: 근거 없는 내용 추가, 같은 의미 반복, 내부 단계명 노출, 아이 호칭 자리 누락, 사진 설명체, 분량 우선, 입력 토큰 +20.8%

이번 단계는 **평균 문장 수를 늘리지 않고** 사실성과 자연스러움을 고친다. 이 문서에는 일기 원문, 사진 경로, 아이 이름을 쓰지 않는다. 원문 비교는 저장소 밖 비공개 폴더에만 있다.

결론부터:
- 코드로 막을 수 있는 오류는 막았고 테스트로 고정했다.
  - 단계 이름 노출
  - 아이 자리 누락
  - "다른 사람의 손이"
  - 근거 없는 태도 부사·보호자 감정
  - 설명에 없는 행동·자세·장소·가족 호칭·개화
  - 하려는 모습을 끝낸 일로 쓰기
  - 같은 문장 반복
- 같은 뜻을 다른 말로 되풀이하는 것과 사진 설명체는 프롬프트와 입력 표현에 맡겼다. 실제 효과는 다음 live 평가로만 알 수 있다.
- 모의 응답 결과로 실제 AI 품질이 좋아졌다고 결론 내리지 않는다.

---

## 1. Phase 2.2 문제별 개선 방법

| 문제 (해당 장면) | 원인 | 이번 처리 | 보장 |
|---|---|---|---|
| 내부 단계명 노출 (A01, B07) | 사실값 "다음에 올 일"과 프롬프트 `{step}`이 앱 단계 이름("싹 기다리기 단계", "수확")을 그대로 넘겼다. 꽃 키트의 harvest도 "수확"으로 넘어갔다 | **입력**: 값만 일기용 말로 바꿈(다음에 올 일 "싹이 트기를 기다리기", `{step}` "잎이 자라는 시기"(참고용, 쓰지 말라고 명시), 꽃 키트 harvest는 "꽃봉오리나 꽃이 보이는 시기"). **코드**: 단계 이름이 드러난 줄과 꽃 키트의 "수확" 줄을 뺀다 | 코드 + 입력 |
| 아이 호칭 자리 누락 (A08, A10) | 모델이 `{아이}` 대신 "아이가"를 썼고 코드가 고치지 않았다 | **코드**: 보호자 시점에서 낱말 첫머리의 "아이+조사"를 `{아이}`로 바꾼다. 다른 아이·일반 명사는 그대로 둔다. `{아이}` 뒤 받침 있는 조사는 받침 없는 조사로 고친다 | 코드 |
| 근거 없는 내용 추가 (A01 물 채움, A05 가져옴, A10 맛봄·식탁, B06 앉음, A02·B01 조심스럽게, B07 대견) | 사진 설명의 동작 단계를 넘어 앞뒤 일을 추론했고, 길이 목표가 그것을 부추겼다 | **코드**: 설명에 없는 행동·자세·장소·가족 호칭·개화는 다시 쓰게 하고 마지막엔 그 줄을 뺀다. 근거가 "~(으)려"뿐이면 하려는 모습으로 쓰라고 알린다. 근거 없는 태도 부사는 지운다. 메모에 없는 보호자 감정 줄은 뺀다. **프롬프트**: "사실 그대로" 절로 합침 | 정해 둔 낱말은 코드, 나머지는 프롬프트 |
| 같은 의미 반복 (A05, A06, A07, B06, B08) | 작성 안내가 stage_reason과 사진 설명의 식물 모습을 따로 세어 최대 3칸을 줬다. 그래서 같은 모습이 두세 문장이 됐다 | **입력**: 정보 칸을 다시 정의. 지금 식물 모습은 근거가 몇 개든 1칸, 칸이 하나면 1문장. **코드**: 완전히 같은 줄과 다른 줄에 그대로 들어 있는 줄만 뺀다. 바꿔 쓴 반복은 프롬프트("앞 문장의 모습을 다른 말로 다시 쓰지 마세요")가 맡는다 | 같은 문장은 코드, 바꿔 쓴 반복은 프롬프트 |
| 부자연스러운 사진 설명체 | 1차 분석 문구("다른 사람의 손이", "~하는 상태예요")를 옮겼다 | **코드**: "다른 사람(의 손)이" → "누군가". **프롬프트**: 설명·보고서 말투 목록("~하는 상태예요", "관찰돼요", "키트의 상당 부분을", "시간을 보냈어요"), 첫머리를 서로 다르게, 억지 마무리 금지 | 일부 코드, 대부분 프롬프트 |
| 분량 우선 | "90~130자" 목표와 근거 칸 과다 계산 | 정보 칸 기준으로 문장 수 상한을 낮췄다. 12장면 목표 평균 2.83~3.33 → **2.58~3.00**(Phase 2.2 실측 평균 2.83). "90~130자"는 3문장 이상 장면에만 두고 "근거가 모자라면 더 짧게"를 붙였다 | 입력 |
| 입력 토큰 +20.8% | 프롬프트에 장면 A~E 설명과 규칙이 겹쳐 있었다 | 프롬프트 4,985자 → **3,184자**. 장면 설명은 작성 안내 한 줄로 합쳤다. 렌더링된 평균 5,683자 → **3,945자**(4절) | 측정값 |
| 꽃봉오리·개화 혼동 (B07, B08) | 꽃 키트 첫 harvest 날 사실값이 "수확"이었다. B08(꽃이 핀 날)은 수확 단계의 보통 날이라 change(flowered)가 넘어가지 않았다 | 처음 달성한 단계 값을 근거로 나눔("꽃봉오리를 처음 확인한 날" / "꽃이 핀 모습을 처음 확인한 날"). 꽃 키트 수확 단계 보통 날에도 `flowered` change는 넘긴다. 근거 없는 "피었어요"·"첫 꽃"은 다시 쓰게 한다 | 코드 + 입력 |
| 지난 기록 변화 누락 (A03) | 문장 수만 주고 무엇을 꼭 쓸지는 주지 않았다 | 작성 안내에 "꼭 쓸 것"(지난 기록과 달라진 점, 오늘 처음 있었던 일)을 넣었다 | 프롬프트(입력으로 지시) |
| 수량 확대 (A03 "여러 구멍"/"구멍마다") | stage_reason과 change의 수량이 달랐다 | 프롬프트: 근거끼리 다르면 작은 쪽, "몇 칸"을 "모두"로 넓히지 않기 | 프롬프트 |
| 보기만 한 줄 통과 (A07 "관찰했어요") | 보기만 한 말 목록에 "관찰"이 없었다 | "관찰했·관찰하·관찰해"를 더했다. 돋보기·자·그림 등 동작이 있으면 남긴다 | 코드 |

장면별 요구 사항:

| 장면 | 요구 | 처리 |
|---|---|---|
| A01 | 물통을 든 것을 물 채움으로 쓰지 않기, "싹 기다리기 단계" 노출 금지 | 물 채움·붓기는 설명에 근거 낱말이 없으면 다시 쓰기. 단계 이름 줄 빼기. 다음에 올 일은 "싹이 트기를 기다리기"로 넘김 |
| A02 | "조심스럽게" 같은 방식 추측 제한 | 설명·메모에 같은 말이 없으면 지움 |
| A03 | "빈 구멍 → 싹" 변화 유지, 여러/모든 구분, 수량 확대 금지 | "꼭 쓸 것"에 지난 기록과 달라진 점·처음 있었던 일. 수량은 프롬프트 |
| A05 | 같은 성장 특징 반복 금지, "자를 가져왔다" 추론 금지 | 식물 모습 1칸. "가져오기"는 근거 없으면 다시 쓰기 |
| A06 | 같은 특징 바꿔 쓰기 금지, 정보 하나면 한 문장 | 정보 칸 1개 → "1문장" |
| A07 | 향 맡기 추가 금지, 성장 반복 제한 | 향 맡기는 근거 없으면 다시 쓰기. "관찰했어요"만 있는 아이 줄은 뺌. 이 장면 1차 분석의 동작 누락은 Phase 4 과제로 남김 |
| A08 | 아이·다른 사람 주체 분리, "다른 사람의 손이"를 자연스럽게, 엄마·아빠 단정 금지, 수확 단계 판정 로직 유지 | "아이가" → `{아이}가`, "다른 사람의 손이" → "누군가", 엄마·아빠는 설명·메모에 없으면 다시 쓰기. 단계 판정 함수는 그대로(8절) |
| A10 | 먹으려 함 ≠ 먹음, 식탁·식당 같은 장소 추측 금지, 아이 자리 | 근거가 "먹으려"뿐이면 하려는 모습이라고 피드백. 장소는 근거 없으면 다시 쓰기. "아이가" → `{아이}가` |
| B01 | 상품명 변환 유지, 근거 없는 태도·감정 부사 제거 | 상품명 정규화 그대로. 태도 부사 지움 |
| B06 | 과거 기록 연결 유지, 성장 표현 반복 방지, 근거 없는 "앉았다" 금지 | "꼭 쓸 것"에 달라진 점. 문장 수 상한 3. "앉아"는 근거 없으면 다시 쓰기 |
| B07 | 꽃 키트 harvest를 "수확 단계"로 노출 금지, 꽃봉오리 ≠ 개화, 부모 감정 금지 | 처음 달성 "꽃봉오리를 처음 확인한 날", `{step}` "꽃봉오리나 꽃이 보이는 시기", 안내에 "꽃이 피었다는 말 금지". "수확"·단계 이름 줄 빼기. 메모에 없는 "대견" 줄 빼기 |
| B08 | 꽃이 피었다는 설명 활용, 첫 개화 시점 오판 금지, "무성한 잎" 채우기 금지 | `flowered` change를 넘기고 "꼭 쓸 것"으로 지정. "첫 꽃"은 flowered change나 개화로 처음 달성한 날에만 허용. 문장 수 상한 3(식물 모습·달라진 점·아이 행동) |

**Phase 2.2 실제 일기를 모의 응답으로 넣은 결과** (`--mock-source`, 같은 글을 새 후처리에만 통과시킴; 모델이 새 프롬프트로 무엇을 쓸지는 보여 주지 않음):

- 12편 중 9편이 바뀌었다.
- 다시 쓰기 요청(`unsupported_detail`)이 난 장면은 4곳이다: A01, A05, A10, B06.
  - 모의 응답은 같은 글을 세 번 돌려줘서 세 장면 모두 마지막 시도에 그 줄이 빠졌다.
  - A10은 두 줄이 모두 빠져 사실만 담은 한 줄로 바뀌었다.
  - 실제 모델은 피드백을 받고 다시 쓴다.
- 코드로 바로 고쳐진 장면:
  - A02·B01: 태도 부사
  - A07: 보기만 한 줄
  - A08: 아이 자리와 "누군가"
  - B07: 단계 이름 줄
- 바뀌지 않은 장면: A03, A06, B08
- 평균 문장 2.83 → 2.25, 글자 94.7 → 75.4. 줄이 빠진 결과이며 분량 목표의 근거로 쓰지 않는다.
- 333506a held-out 원래 일기를 모의 응답으로 넣었을 때는 A10 한 곳만 다시 쓰기가 났다(하려는 모습을 끝낸 일로 씀, 맞게 잡은 것). 나머지 11편은 오탐 없이 그대로 통과했다.

## 2. 코드가 확실하게 막는 오류

모두 `server/tests/test_style_grounding.py`에서 고정했다. 정해 둔 낱말·꼴만 잡는다. 같은 뜻의 다른 표현은 잡지 못한다(3절).

| 종류 | 처리 | 내용 |
|---|---|---|
| 1. 코드로 고침 | 다시 생성 안 함 | 보호자 시점 "아이가/는/를/와/랑/의/도/에게/한테/하고" → `{아이}`+조사(앞이 "다른·옆·옆집·친구·어떤·여러·모든·이웃·또래·어린·작은" 등이면, 또는 "아이들"·"어린아이"·"아이디어"면 그대로) · `{아이}은/을/과/이랑`, `{아이}이가` → 받침 없는 조사 · "다른 사람(의 손)이 " → "누군가 " · 설명·메모에 없는 태도 부사 11개 지움(조심스럽게·조심스레·조심조심·신중하게·정성스럽게·정성스레·열심히·신나게·즐겁게·행복하게·꼼꼼하게) |
| 2. 그 줄만 뺌 | 금지 표현 검사 뒤 | 앱 단계 이름 줄("씨앗 심기/싹 기다리기/새싹 만나기/잎이 자라요/수확/다음/새 단계", "단계에·로 도달·들어·넘어·진입·시작") · 꽃 키트에서 "수확"이 든 줄(설명·메모에 없을 때) · 메모에 없는 보호자 감정(대견·기특·흐뭇·감격·벅차·감동·행복해요·행복했어요·행복해했) · 같은 줄(띄어쓰기·문장부호만 다름)과 다른 줄에 그대로 들어 있는 8자 이상 줄. 모든 줄이 빠지면 원문을 둔다 |
| 3. 다시 생성 | 최대 2회 정책 그대로, 마지막엔 그 줄만 뺌 | 설명·단계 근거·change·메모에 근거 낱말이 없는 물 채우기·붓기, 먹기·맛보기, 자르기·따기, 향 맡기, 가져오기, 앉은 자세, 장소 10개, 가족 호칭 6개, 개화("피었·활짝" 등, "활짝 웃으며"는 제외), "첫 꽃". 근거가 "~(으)려" 꼴로만 있으면 하려는 모습이라고 알린다. 사진 설명이 하나도 없으면 판단하지 않는다. 마지막 시도에 모든 줄이 빠지면 "오늘도 {식물 이름}의 모습을 사진에 담았어요."(근거 없는 성장 줄과 같은 대체 문장)로 끝낸다 |

- 피드백 문구에는 초안·설명 원문을 넣지 않는다(이름 목록만).
- 계측 이유 코드는 `unsupported_detail`을 새로 쓴다.
- 금지 표현("정성껏", "뿌듯한 마음" 등)과 문맥 제한 표현의 동작은 그대로다.
- `draft_banned_phrases.json`은 이번 단계에서 바꾸지 않았다. 문자열 금지 목록은 늘리지 않았다.

정상 문장을 지울 위험은 이렇게 다뤘다:
- 규칙마다 남겨야 하는 문장도 테스트했다.
  - 근거가 있는 "앉아"·"식탁"·"엄마"
  - 하고 있는 동작("붓고 있어요" → "부었어요")
  - 다듬기 → "잘랐어요"
  - "다른 아이"·"아이들"
  - 낱말만 비슷한 서로 다른 문장
  - 8자보다 짧은 줄
- 행동 검사는 다시 쓰게 하는 쪽이다. 줄을 바로 지우는 것은 마지막 시도뿐이다.

## 3. 아직 프롬프트에 의존하는 오류

| 오류 | 이유 |
|---|---|
| 같은 식물 특징을 다른 말로 되풀이(A05·B06·B08 유형) | 뜻이 같은지 코드로 알 수 없다. 낱말 유사도로 지우면 다른 정보 문장까지 지운다(요청의 금지 사항). 정보 칸 수를 줄인 것과 "다른 말로 다시 쓰지 마세요" 규칙이 맡는다 |
| 사진 설명체·보고서 말투("~하는 상태예요", "시간을 보냈어요", "키트의 상당 부분을") | 정상 문장에도 나오는 꼴이라 문자열로 막으면 오탐이 크다. 프롬프트 문체 절이 맡는다 |
| 수량 확대("여러" → "모든·마다") | 근거끼리도 다르게 쓴 경우가 있다. 프롬프트의 "작은 쪽" 규칙 |
| 주체 혼동(다른 사람이 한 일을 아이가 했다고 씀) | 행동 낱말의 근거는 찾지만 주어까지 맞추지는 않는다(설명의 "아이와 엄마가 함께" 같은 꼴 때문). 기존 절 단위 주어 판정과 프롬프트가 맡는다 |
| 목록에 없는 동작·장소·감정(예: 목록 밖 동사) | 코드 검사는 정한 낱말만 본다 |
| 근거 없는 수확 판단("다 자랐어요"), 질병 진단, 흙 표현 | 기존처럼 프롬프트 사실 규칙 |
| "꼭 쓸 것"을 실제로 쓰는지, 1문장 장면에서 억지로 늘리지 않는지 | 분량이 적다고 다시 쓰게 하지 않는다(기존 정책) |
| 첫 문장의 특색, 문장 길이 섞기, 억지 마무리 없음 | 문체 판단이라 사람 검토로 본다 |

## 4. 프롬프트 길이 (기존 vs 변경)

| 항목 | 333506a | Phase 2.2 | Phase 2.3 |
|---|---|---|---|
| 템플릿 `write_draft.txt` 글자 수 | — | 4,985 | **3,184** (−36%) |
| 12장면 렌더링 평균(dry-run) | 5,057 | 5,683 | **3,945** (−30.6%, 최소 3,780·최대 4,136) |
| 입력 토큰(12장면 기본 호출) | 34,484(실측) | 약 38,321(첫 호출 기준 실측 비례) | 약 **26,600**(추정) |

- 토큰 추정은 Phase 2.2 live의 실측 비율(입력 토큰 41,652 / 프롬프트 74,118자 = 0.562 토큰/자)을 곱한 값이다. 실측은 다음 live에서 한다.
- 다시 쓰기(재호출)가 늘면 전체 토큰은 더 커진다(9절).
- 요청 목표는 평균 약 5,000자였다. 사실 규칙을 줄이지 않고 겹친 지시만 합쳐 그보다 짧아졌다.
- 처음 합칠 때 빠졌던 규칙 6개를 대조해 되살렸다.
  - 놓여 있기만 한 물건 ≠ 사용
  - 주어 불분명
  - 수확 판단 예시
  - 안내 말투·메타 문구
  - 첫머리 다양화
  - 며칠째 위치
- 사실성 때문에 다시 늘려야 했던 부분은 없다.

| 바뀐 구조 | 내용 |
|---|---|
| 없앤 것 | 장면 A~E 설명 절(작성 안내의 "쓰는 순서" 한 줄로 합침), 작성 안내 사용법 절 |
| 합친 것 | 식물 모습·아이 행동·사실 규칙을 "1 근거와 분량 · 2 사실 그대로 · 3 사람 · 4 이름·날짜·단계 · 5 문체"로 |
| 더한 것 | 행동 단계(하려는/하고 있는/한), 결과물·놓인 물건 ≠ 행동, 자세·장소·감정·말 금지, 근거 수량은 작은 쪽, 꽃봉오리 ≠ 개화, "다른 사람의 손이"를 옮기지 않기, 단계 이름 금지, `{아이}` 대신 "아이가" 금지 |

작성 안내 변경(`draft_guide`):
- 키 이름이 "쓸 수 있는 근거"에서 "쓸 수 있는 정보"로 바뀌었다.
- "꼭 쓸 것"이 생겼다.
- 꽃 키트 수확 단계에는 "'수확'이라는 말"과 "꽃이 피었다는 말"(개화 근거가 없을 때)을 "쓰지 않을 것"으로 넘긴다.

## 5. 테스트 결과

(2026-12-17 Phase 2.3 독립 리뷰 지적으로 표기를 고침: 실행 수와 통과 수를 나눠 쓴다. 리뷰 수정 뒤 결과는 `05-pilot-evaluation-v2.md`)

| 묶음 | 결과 |
|---|---|
| 서버 전체 `DIARY_TIMING_LOG=false` | 241개 실행: 236개 통과, 5개 건너뜀(skipped) |
| 서버 전체 `DIARY_TIMING_LOG=true` | 241개 실행: 236개 통과, 5개 건너뜀(skipped) |
| 그중 새 `test_style_grounding.py` | 32개 |
| 평가 도구 `eval/tests` | 47개 통과(새 2개: manifest 확인, mock-source) |
| `git diff --check` | 문제 없음 |

요청한 테스트와 위치(모두 모의 응답이며 코드 보장만 확인):

| 요청 | 테스트 |
|---|---|
| 준비·완료 구분 | `ActionStageTests` (먹으려 ≠ 맛봄, 물통 듦 ≠ 부음·채움, 붓고 있음 → 부음 허용, 자 댐 ≠ 가져옴, 가위 듦·결과물 ≠ 자름, 다듬기 → 자름 허용, 웃음 ≠ 행복, 엄마·아빠, 주체 분리) |
| 아이 자리·조사, 일반 명사 "아이" | `ChildPlaceholderTests` (조사 7종, 받침 조사 고침, 다른 아이·아이들·어린아이·아이디어 유지, 마스킹·복원, 아이 시점 미변경) |
| 꽃 키트 수확 표현, 꽃봉오리 ≠ 개화 | `FlowerKitTests` |
| 상품명 변환 유지 | `StageNameAndLabelTests.test_product_name_conversion_kept` + 기존 `ProductNameTests`·`KitNameTests` |
| 기존 날짜 회귀 | 기존 `ZeroDayTests`·`DayNumberTests`·`DayCountOpeningTests` 그대로 통과 |
| 기존 아이 말투 회귀 | 기존 `ChildToneFirstPersonTests`·`ToneTests` + `test_child_tone_is_not_rewritten` |
| 같은 문장 처리, 다른 문장 보존 | `DuplicateSentenceTests` |
| 사진 분석·단계 판정 불변 | `test_internal_step_and_stored_values_unchanged` + 8절 함수 단위 대조 |
| 개인정보 | `test_masking_still_applies_and_names_are_restored`, `test_feedback_has_no_draft_or_description_text`, 기존 `PrivacyTests` |
| 계측 | `InstrumentationTests` (`unsupported_detail` 코드, 원문 없음) + 기존 `test_timing.py` |
| API·저장 호환 | 기존 `StorageCompatibilityTests`(결과 키·`draft_text` 모양·요청 키) 그대로 통과 |

의도해서 바꾼 기존 기대값은 아래와 같다. 모두 이번 결정에서 나온 것이다.

| 테스트 | 바꾼 것 | 이유 |
|---|---|---|
| `test_growth_state.py` 5곳 | 처음 달성한 단계·다음에 올 일 값 | 앱 단계 이름 대신 일기용 말(키 이름은 그대로) |
| `test_growth_state.py` `test_growth_claim_allowed_with_reason_or_description` | 사진 설명에 맛보는 동작 추가 | 설명에 없는 "맛봤어요"는 이제 지어낸 행동 |
| `test_draft_quality.py` `LengthPolicyTests` 2개, `AbsentChildTests.test_plant_only_guide`, `NoRetryForLengthTests.test_one_sentence_on_major_scene_is_accepted` | 문장 수 3~4 → 3, 3 → 2, 2 → 1, 1~2 → 1 등 | 식물 모습을 한 칸으로 셈 |
| `test_draft_quality.py` `SubjectTests` | 키 이름 "쓸 수 있는 정보" | 안내 구조 변경 |
| `test_timing.py` `CLEAN_DRAFT` | "앞에 앉아" → "옆에" | 설명에 없는 자세는 이제 다시 쓰기 대상(계측 테스트 목적과 무관) |

`server/tests/fixtures/heldout_name_day_regressions.json`의 옛 사실값("싹 기다리기 단계" 등)은 333506a 실측 기록이라 그대로 뒀다.

## 6. 기존 평가 입력과의 동일성 (12/12)

- Phase 2.2 소스 보존:
  - 작업 트리의 `server/`(미추적 파일 포함, 67개)와 평가 도구를 저장소 밖 비공개 폴더 `phase22-src/`에 복사했다.
  - 파일별 git blob sha를 `manifest.json`에 남기고 읽기 전용으로 잠갔다. 333506a 대비 패치와 미추적 목록도 함께 남겼다.
  - `write_draft.txt`는 이번 단계에서 먼저 고쳐져 있었다. 그래서 편집 전 세션 기록의 원문 출력(글자 수 4,985 일치)으로 복원했다.
  - 서버 지문(파일 sha 목록의 sha256)이 Phase 2.2 live 결과 행의 `server_fingerprint`(`2049d286…`)와 **같음**을 확인했다. 즉 Phase 2.2 결과를 만든 코드와 파일 단위로 같다.
  - 같은 스냅샷 dry-run의 프롬프트 평균도 Phase 2.2 실측과 같은 5,683자다.
- 입력 대조(`input_digest`, 23개 필드):

| 대조 | 결과 |
|---|---|
| Phase 2.3 dry-run ↔ Phase 2.2 스냅샷 dry-run | 12/12 같음 (`pilot_compare.py`도 "입력 동일 12/12") |
| Phase 2.3 dry-run ↔ Phase 2.2 after live(재사용할 변경 전) | 12/12 같음 |
| Phase 2.3 dry-run ↔ Phase 2.2 before live(333506a) | 12/12 같음 |

- Phase 2.2 결과 파일은 읽기만 했다. 수정 시각은 그대로다.
- 이번 결과는 새 폴더 `2026-12-17-phase23/`에만 썼다. 저장소 밖 비공개 폴더이며, 내용은 dry-run·mock 6개 파일, manifest, 입력 대조표다.

## 7. 다음 live 평가 준비 상태

준비 완료. 실행하지 않았다. 승인 뒤 아래 순서로 한다.

- 변경 전은 다시 돌리지 않고 Phase 2.2 after live(`2026-12-17-phase22/after_live.json`)를 재사용한다. 입력 12/12 같음.
- Phase 2.3만 12장면 × 1회: **기본 12회, 최대 36회**(재작성 포함, `--max-calls 36`). 같은 모델(`gemini-3.1-flash-lite`), 위치(`global`), 온도 0.3, 같은 1차 분석. 사진 분석·사진 생성·Vision·운영 Firestore/Storage 없음.
- 코드 확인: Phase 2.3 서버 manifest(68개 파일, 지문 `d3e7c980…`)를 비공개 폴더에 만들었다. live 전에 `--verify-manifest`로 실행 코드가 이 문서의 코드와 같은지 확인한다. 코드가 바뀌면 manifest를 다시 만든다.
- 비교: `pilot_compare.py --before <2.2 after_live> --after <2.3 live>`. 모드가 섞이면 멈춘다(확인함). live끼리는 입력 대조와 블라인드 표 생성까지 모의 데이터로 확인했다.

```
HO=<held-out 폴더(읽기 전용)>; P=<비공개 폴더>
export GCP_PROJECT=<프로젝트> GEMINI_LOCATION=global GEMINI_MODEL=gemini-3.1-flash-lite
python eval/replay_heldout.py --heldout $HO --server server \
  --verify-manifest $P/2026-12-17-phase23/phase23_manifest.json \
  --label phase23 --mode live --confirm-paid-gemini --max-calls 36 \
  --out $P/<날짜>-phase23-live/phase23_live.json
python eval/pilot_compare.py --before $P/2026-12-17-phase22/after_live.json \
  --after $P/<날짜>-phase23-live/phase23_live.json --out-dir $P/<날짜>-phase23-live/review --seed <기록>
```

- 볼 것:
  - 블라인드 선호(Phase 2.2 after 대비)
  - 지어낸 내용 수, 같은 뜻 반복 수
  - 단계 이름 노출 0, `{아이}` 누락 0
  - 평균 문장 수가 2.83을 넘지 않는지
  - 재작성 비율(`unsupported_detail`)
  - 입력 토큰
- 이 12장면은 개발용이다. 규칙을 이 장면들을 보고 만들었으므로 여기서 좋아져도 일반화의 근거가 아니다. 최종 판단은 새 장면(보지 않은 장면)으로 한다.

## 8. 수정한 파일과 함수 (Phase 2.2 스냅샷 대비)

| 파일 | 변경 |
|---|---|
| `server/agent/graph.py` (+337 −42) | 상수 `DIARY_STEP_PERIODS`, `FLOWER_HARVEST_PERIOD`, `FIRST_REACHED_LABELS`, `NEXT_EVENT_LABELS`, `BLOOM_EVIDENCE`, `BLOOM_CLAIM`, `CHILD_NOUN`, `OTHER_CHILD_BEFORE`, `PLACEHOLDER_PARTICLE`, `OTHER_HAND`, `MANNER_WORDS`, `STAGE_NAME_LINE`, `PARENT_FEELING`, `DETAIL_CHECKS`, `WORD_CHECKS`, `INTENT_AFTER`, `FIRST_BLOOM_CLAIM`, `DETAIL_FEEDBACK`, `DUPLICATE_MIN_CHARS`. `SCENE_STRATEGIES` 문구 줄임. `LOOK_ONLY`에 "관찰" |
| | 바꾼 함수: `draft_facts`(값), `normalize_draft`(3단계 추가), `draft_guide`(정보 칸·꼭 쓸 것·꽃 키트), `draft_request`(`{step}` 말, flowered change), `_final_cleanup`, `draft_retry_reason`(`unsupported_detail`), `check_draft`(줄 빼기·다시 쓰기 단계 추가) |
| | 새 함수: `_is_flower`, `_bloom_evidence_text`, `_first_reached_label`, `_diary_step_period`, `_next_event_label`(`_next_schedule_title` 대체), `_normalize_child_placeholder`, `_description_text`, `_drop_unsupported_manner`, `_drop_lines`, `_sentence_key`, `_drop_duplicate_lines`, `_drop_style_lines`, `_detail_evidence`, `_detail_problems`, `_unsupported_details`, `_detail_feedback`, `_drop_detail_lines` |
| `server/agent/prompts/write_draft.txt` (+42 −65) | 다시 짬(4절) |
| `server/tests/test_style_grounding.py` | 새 파일, 32개 |
| `server/tests/test_draft_quality.py`, `test_growth_state.py`, `test_timing.py` | 기대값(5절) |
| `eval/replay_heldout.py` (+39) | `--verify-manifest`, `--mock-source`, `verify_server_manifest`, `mock_source_drafts`, 행에 `server_verified_manifest`·`mock_source` |
| `eval/tests/test_draft_eval_tools.py` (+49) | `SnapshotAndMockSourceTests` |
| `docs/05-agent.md` | "문체·사실성" 절 |
| `docs/08-eval.md` | Phase 2.3 상태 |
| `docs/01-decisions.md` | 일기 행에 한 문장 |

바꾸지 않은 것(함수 단위로 스냅샷과 대조):
- `stage_gate`, `stage_history`, `previous_observation`, `_newly_reached`, `_sends_stage_reason`, `_max_stage_jump`, `understand_photos_node`, `match_roadmap`, `select_cover`, `save_result`, `STAGE_TO_STEP`, `STEP_RANK`, `STEP_TITLES`
- `understand.txt`(HEAD·스냅샷과 같음), `vision.py`, `draft_banned_phrases.json`, `models.py`, 앱(`app/`), `firebase/`, 저장 필드·상태 값

## 9. 예상 위험

| 위험 | 내용 | 대응 |
|---|---|---|
| 재작성 증가 → 호출·지연·토큰 증가 | 설명에 없는 행동을 다시 쓰게 해서 Phase 2.2(13회/12장면)보다 재호출이 늘 수 있다. 모의에서는 같은 글이 반복돼 최악의 경우(12장면 20회)가 나왔다 | 최대 2회 정책은 그대로. live에서 `unsupported_detail` 비율과 지연을 본다. 높으면 자세·장소처럼 가벼운 항목은 줄 빼기(유형 2)로 낮출 수 있다 |
| 정보가 줄어든 일기 | 마지막 시도에 행동 줄이 빠지면 아이 행동이 일기에서 사라질 수 있다 | 다시 쓰기를 먼저 한다. live에서 아이 행동 포함률을 본다 |
| 오탐(정상 문장 다시 쓰기) | 목록 낱말이 다른 뜻으로 쓰인 경우(예: 비유의 "앉아", 설명의 다른 꼴 동사). 근거는 낱말 포함으로만 본다 | 남겨야 하는 문장 테스트. held-out 원래 일기 12편에서 오탐 0. 새 장면에서 더 본다 |
| 미탐 | 목록 밖 동작·장소·감정, 바꿔 쓴 반복, 주체 혼동 | 프롬프트 의존(3절). 사람 검토 |
| 짧아진 프롬프트를 덜 따름 | 예시와 장면 설명을 줄였다 | live로 확인. 규칙 대조로 빠진 것은 되살렸다 |
| 문장 수 감소 | 목표 평균이 2.58~3.00으로 낮아졌다. 1문장 장면이 생긴다(A06) | 요청대로 평균을 늘리지 않는다. 보호자 검토에서 "너무 짧다"가 많으면 다시 정한다 |
| 개발 세트 과적합 | 규칙을 12장면을 보고 만들었다 | 낱말은 장면별이 아니라 일반 원칙(준비·진행·완료, 결과 ≠ 행위)으로 묶었다. 새 장면으로 최종 확인한다 |
| 꽃 키트 change 범위 | 꽃 키트 수확 단계 보통 날에 `flowered`만 넘긴다. 1차 분석이 잘못 flowered로 판단하면 개화가 들어간다 | 기존 `CHANGE_CONF_MIN`(0.7) 이상만 넘어온다. 성장형 change는 여전히 넘기지 않는다 |
| 아이 자리 바꾸기 | "아이+조사"가 다른 아이를 가리키는데 앞 낱말 목록에 없는 경우 | 아이 시점에는 적용하지 않는다. 앞 낱말 목록·테스트로 막은 것 외에는 위험으로 남긴다 |

## 10. git diff --stat / git status

`git diff --stat`은 333506a 기준이라 Phase 1~2.3 변경이 함께 보인다(Phase 2.3만의 변경은 8절).

```
 docs/01-decisions.md                    |   4 +-
 docs/05-agent.md                        |  61 +-
 docs/08-eval.md                         |  14 +
 server/agent/graph.py                   | 995 ++++++++++++++++++++++++++++----
 server/agent/prompts/write_draft.txt    |  94 +--
 server/agent/vision.py                  |  19 +-
 server/app/routers/records.py           |  56 +-
 server/app/routers/tasks.py             |  26 +-
 server/app/services/analysis.py         |  53 +-
 server/app/services/queue.py            |   9 +-
 server/config/draft_banned_phrases.json |  11 +-
 server/tests/test_growth_state.py       |  13 +-
 12 files changed, 1147 insertions(+), 208 deletions(-)
```

```
 M docs/01-decisions.md
 M docs/05-agent.md
 M docs/08-eval.md
 M server/agent/graph.py
 M server/agent/prompts/write_draft.txt
 M server/agent/vision.py
 M server/app/routers/records.py
 M server/app/routers/tasks.py
 M server/app/services/analysis.py
 M server/app/services/queue.py
 M server/config/draft_banned_phrases.json
 M server/tests/test_growth_state.py
?? eval/draft_metrics.py
?? eval/perf_report.py
?? eval/pilot_compare.py
?? eval/replay_heldout.py
?? eval/tests/test_draft_eval_tools.py
?? eval/tests/test_perf_report.py
?? research/diary-v2/
?? server/app/services/timing.py
?? server/tests/fixtures/
?? server/tests/test_draft_quality.py
?? server/tests/test_style_grounding.py
?? server/tests/test_timing.py
```

커밋·푸시·병합·배포는 하지 않았다. 실제 유료 호출, 운영 서비스 접근, 모바일 앱 변경, 새 DB 필드, 새 모델·패키지, 기존 평가 결과 덮어쓰기, Phase 3 작업은 없었다.
