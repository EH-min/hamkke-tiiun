# 05 · AI 에이전트 (LangGraph)

## 다음 키트 추천 그래프

기존 기록 분석과 독립적인 그래프는 재배 이력 읽기 → 카탈로그 후보 선정 → Gemini 추천 순서로 실행한다. 수확한 재배와 수확 없이 종료한 재배를 각각 수확일·종료일 내림차순으로 최대 3건 조회한 뒤 합쳐 최신 3건을 선택한다. 현재 재배는 별도로 포함한다. 각 재배의 최신 저장 기록을 최대 20개 읽어 성장 단계와 활동 빈도를 집계하고, 삭제 대기 기록은 집계에서 제외한다. 종료 이유나 재배의 성패는 추정하지 않는다. Gemini에는 설문, 작물명, 재배 상태, 집계 요약과 후보 정보만 전달한다. 일기 본문, 사진, 이름, 사용자 ID는 포함하지 않는다.

지지대 관리 선호를 적용하고, 선택한 작물 종류, 해 보고 싶은 활동, 처음 키워 보는 작물 순으로 후보를 정렬한다. 색만 다른 같은 작물은 한 후보로 묶는다. 선택한 종류의 후보가 3개 미만이면 다른 종류로 채울 수 있다. Gemini는 최대 3개와 각 이유를 반환한다. 응답 검증이나 호출에 실패하면 정렬 순서의 상위 3개까지 기본 이유를 붙여 반환한다.

추천 이유는 보호자에게 말하는 해요체로 쓰고 주체 높임 어미 `-시-`는 쓰지 않는다. 설문 답변, 후보의 종류·솎아주기·지지대 정보, 확인된 재배 이력과 저장 기록 요약을 근거로 쓴다. 선택한 종류와 다른 후보의 이유에는 참고한 활동 답변을 명시한다. 지지대 없이 기르기를 선택했다면 “지지대가 필요 없어요”라고 설명한다. 재배 이력이 있으면 결과 중 한 이유 이상에 확인된 사실을 넣는다. 기본 이유의 을/를은 괄호 앞 작물명의 받침으로 판단한다.

원칙: **볼 수 있는 것은 AI, 정해진 것은 코드, 최종 결정은 부모.** 기본은 Gemini 1차 이해와 2차 글쓰기다. 일기 초안이 완전히 비었거나 호칭 치환 후 1,200자를 넘거나, 금지 표현이 들어 있을 때만 2회까지 다시 생성한다(금지 표현 검사는 2026-12-13 개편, 구현 완료·서버 배포 완료·앱 APK 반영 전).

## 일기 그래프 (`server/agent/graph.py`)

```
load_context → check_quality ─(쓸 수 있는 사진 0장)─▶ request_retake → END
                    │1장 이상
                    ▼
             understand_photos ─(mode=full이고 관련 사진 0장)─▶ request_retake(IRRELEVANT) → END
                    │
                    ▼
               stage_gate ─(믿을 만함)─▶ match_roadmap ─┐
                    │(아니오 또는 mode=free)            │
                    └────────────────────────────────▶ write_draft ⇄ check_draft (빈 결과·1,200자 초과면 최대 2회 다시)
                                                         ▼
                                                   select_cover → save_result → END
```

| mode | 동작 |
|---|---|
| `full` | 전체 실행 |
| `free` | 관련성 분기, `stage_gate`, `match_roadmap`을 건너뜀. 품질 확인·초안·대표 사진은 함 |
| `redraft` | `load_context` 후 저장된 `analysis`로 `write_draft`부터. `load_context`가 같은 재배의 저장 기록을 한 번 읽어 지난 기록 날짜·모습과 재배 기억을 첫 초안과 같은 함수(`diary_history`)로 만든다(Phase 3, 3.1에서 같은 날 기록 처리까지 통일, 조회 실패 시 과거 근거 없이 씀. 2026-12-18 V2.1 보완: 조회 실패는 "앞선 기록 없음"이 아니라 "모름"이다. 상태 `memory_records`를 `None`으로 두어(빈 목록 `[]`은 읽었는데 없음) 처음 수확·첫 꽃 판단(`_first_harvest_today`·`_first_bloom_today`), 처음 수확 분량, '처음' 확인의 근거로 쓰지 않는다. 보호자 메모의 '처음'과 재배 문서 달성일(`step_done_at`)로 정한 처음 달성은 그대로 둔다. 다시 시도하지 않고 초안은 그대로 만든다). `redraft_count += 1`. `change`·`stage_reason`·`care_note`는 그대로 둔다. 실패(금지 표현 최종 실패, Gemini 오류 등)하면 `save_failed`가 `failed` 대신 `draft` + `error`로 되돌리고 `draft_text`는 건드리지 않는다(`redraft_count`도 +1) |

진행 표시: `load_context`·`check_quality` = `checking`, `understand_photos`·`stage_gate`·`match_roadmap` = `reading`, 나머지 = `writing`.

## 노드 규칙

| 노드 | 하는 일 |
|---|---|
| `load_context` | Load the record, cultivation, and template. Exit unless status is `analyzing`, `analysis_run`, `record_instance_id`, and `analysis_mode` match the task, and `delete_pending` is false. Historical diary text is not sent to Gemini because past profile names may differ from current names. |
| `check_quality` | 사진마다 EXIF 방향을 반영해 다시 인코딩하고 메타데이터를 제거한 뒤 선명도(라플라시안 분산 → 0~1)와 밝기(0~1)를 계산한다. 기준값은 `config/thresholds.json` → `BLURRY` / `TOO_DARK` / `TOO_BRIGHT`. Cloud Vision SafeSearch는 정리된 이미지에 **VERY_LIKELY일 때만** `UNSAFE`. 현재 사진 중 사용 가능한 사진이 있을 때만 비교 기록을 조회한다. **비교 사진 고르기**(`mode=full`, `kind=roadmap`일 때만, 코드): 같은 재배의 `saved` + `kind=roadmap` 기록 중 `record_date`가 이 기록보다 **이전**인 기록을 **최근 것부터 거슬러 올라가며**, 식물이 보이는 사진(`usable=true`, `relevant`가 false가 아님)이 있는 첫 기록과 비교한다. 후보는 `subject`가 `plant` 또는 `both`인 사진뿐이고, 그 안에서 `plant_closeup=true`+`subject=plant` → `plant_closeup=true` → `subject=plant` → `subject=both` 순으로 고른다. 아이만 나온 사진(`subject=child`)이나 `subject`가 없는 사진은 `plant_closeup=true`로 분류돼도 쓰지 않는다. 식물 단독 사진을 따로 찍지 않아도 비교가 되게 하기 위해서다(2026-12-12 측정: 클로즈업만 쓰면 시연 12단계에서 비교 0/12). `generation`이 없는 사진은 건너뛴다. 조회·다운로드·정리·SafeSearch 오류도 비교만 생략하고 현재 사진 분석을 계속한다. |
| `understand_photos` | Gemini 1차. Cloud Vision 검사를 통과한 동일한 정리 이미지 바이트를 보내 구조화 JSON을 받는다. 비교 사진이 있으면 같은 방식으로 정리·검사한 바이트를 "지난 기록(날짜)"이라고 표시해 **같은 요청에 1장 더** 넣고, 출력으로 `change`·`stage_reason`·`care_note`를 함께 받는다 (Gemini 호출 수는 그대로). 비교 사진을 포함한 요청이 안전 필터에 막히면 비교 사진 없이 현재 사진만으로 한 번 재시도한다. Cloud Vision 얼굴 감지로 `child_emotion` 보완(기쁨·놀람 가능성만, 신원 인식 없음). 결과를 `analysis`에 저장 |
| `stage_gate` | **기준 단계** = 이 기록의 `record_date`와 같거나 이전 날짜의 저장된 성장 기록(자유 기록·`delete_pending` 기록 제외) 중 가장 뒤 단계, 없으면 `plant` (지난 날짜 기록이 나중에 올라와도 그 날 기준으로 판단하기 위해서. 오늘 기록이면 사실상 `current_step`). 믿을 만함 = `stage_confidence ≥ STAGE_CONF_MIN`(기본 0.7) **그리고** 기준 단계보다 이전이 아님 **그리고** 한 번에 앞으로 가는 칸 수가 **허용 칸 수 이하**. 허용 칸 수 = 1 + (기준 단계를 정한 마지막 저장 기록일(`plant`·`wait`는 순위가 같아 둘 중 늦은 날)부터 이 기록일까지 일수 ÷ 7, 버림)이고, 저장 기록이 없으면 `planted_at`부터 센다. 오래 기록하지 않은 뒤의 사진은 여러 단계를 건너뛸 수 있어서다(예: 심은 날 기록 뒤 38일 만의 잎 사진 → 허용 6칸 → `leaf` 통과. 이틀 전 기록 뒤라면 허용 1칸 → 보류). 칸 수를 셀 때 `wait`(② 싹 기다리기)는 빼고 센다. 심은 날이 아닌 기록에서 기준 단계가 `plant`이면 `wait`으로 본다(보류해도 ① 씨앗 심기로 저장하지 않는다). 보류하면 기록의 `step` = 기준 단계로 두고, 부모가 단계 칩으로 고칠 수 있다. 초안은 그대로 쓴다. 통과하면 1차 결과의 `stage_reason`을 기록에 저장하고, 보류하면 저장하지 않는다(보이는 단계와 이유가 어긋나므로) |
| `match_roadmap` | `GrowthStage → RoadmapStep`. `record_date == planted_at`이면 `plant`. 기록의 `step` 저장. 재배의 단계·달성일은 저장 시점(PATCH)의 재계산 함수가 확정 |
| `write_draft` | Gemini 2차. 1차 JSON + 현재 단계 이름 + **코드가 계산한 사실값**(아래 "일기 초안 구조") + 보호자 메모 + 말투 + **장면별 작성 안내**(`graph.draft_guide`, 2026-12-17 Phase 2)로 근거만큼 1~4개 문장을 생성하고(아래 "장면별 작성"), 각 문장을 `lines` 배열의 별도 항목으로 받는다. 지난 일기 글은 보내지 않는다(`recent_diaries`는 항상 빈 배열). 저장된 일기는 부모가 고친 글(아이가 한 말 등)이나 지어낸 내용을 담을 수 있어 다음 일기로 옮겨 가고, 모델이 지난 글의 문장 틀을 따라 해 반복이 는다. 지난 기록과의 연결은 대신 사실값 "지난 기록 모습"(지난 기록의 `stage_reason`)으로 넘긴다(2026-12-16. Phase 4부터 처음 달성한 날에만, 쓰지 않아도 되는 선택 참고). `activities`는 큰 분류이며, 사진 설명에 명시된 행동은 코드에 없더라도 쓸 수 있다. 분석·메모·사실값에 없는 사실은 추가하지 않는다. `care_note`는 일기에 넘기지 않는다. `change`(변화 문장)도 넘기지 않았다. 대부분 "지난 기록보다 더 풍성해졌어요"처럼 어느 날에나 맞는 말이라 매 일기에 같은 문장이 됐다(2026-12-16). 2026-12-17 Phase 2부터는 사건형(`sprouted`·`flowered`·`more_leaves`)이고 초안에 `stage_reason`을 넘기는 날(단계를 믿는 날)에만 `kind`·`text`를 넘긴다(`grew`·`similar`는 계속 뺌). `change`는 기록에 그대로 저장하고 다른 곳(재배 상황 판단 등)에서 쓴다. 아이는 `{아이}`로만, 바로 뒤 조사는 항상 가/는/를/와/랑(아이 시점은 "나는/내가", 2026-12-17 Phase 2) |
| `check_draft` | (2026-12-17 Phase 2) 길이 검사를 통과한 초안은 먼저 **코드로 고치고**(줄 쪼개기 잇기, 등록 이름 → 일기용 이름과 조사, 심은 날의 "0일째·1일째". Phase 4.2부터 다른 날짜 말은 고치지 않고 다시 쓰게 하지도 않음), 사진에 없는 아이 행동·보기만 한 아이 줄을 뺀 **뒤에** 금지 표현을 본다. 어차피 빠질 줄에 든 금지 표현으로는 다시 생성하지 않는다. 분량이 적다는 이유로는 다시 생성하지 않는다(아래 "오류 세 종류"). 비었거나 공백뿐인 초안, `{아이}`를 `call_name`으로 치환한 최종 문장 길이(줄바꿈 포함)가 1,200자를 넘는 초안, **금지 표현이 들어 있는 초안**(아래 목록)을 다시 생성한다(최대 2회). 다시 요청할 때 걸린 표현을 알려 준다. 마지막 시도에도 금지 표현이 남으면 그 표현이 든 줄만 빼고 넘기고, 남는 줄이 없으면 `AI_ERROR`로 끝낸다. 유효한 초안도 아래 규칙으로만 고쳐서 `draft_text`로 전달한다(2026-12-16): ① 사진에 아이가 없는데(모든 사진 `subject`가 `plant`) 아이가 주어인 줄과, 아이가 보기만 한 줄은 뺀다. ② 사실값에 며칠째가 없는 날은 "심은 지 N일째," 첫머리를 지우고, 지울 수 없으면 다시 생성한다. ③ 며칠째가 없는 날은 "웃으며"를 지운다. ④ 초안에 넘긴 `stage_reason`이 없고 사진 설명에도 자란 모습이 없는데 자란 정도·변화를 쓰면 다시 생성하고, 마지막 시도에는 그 줄을 뺀다. 그 줄이 전부였으면 "오늘도 {식물 이름}의 모습을 사진에 담았어요."로 바꾼다. ⑤ 아이 문장만 있던 초안이 ①로 비면 다시 생성하고, 마지막 시도에도 비면 `AI_ERROR`. 세 번째 결과가 비었거나 길이를 넘으면 해당 분석을 `failed`(`AI_ERROR`)로 끝내며 대체 문구를 만들지 않는다. 세 번째 결과에 금지 표현만 남아 있으면 그 문장(줄)을 빼고, 남는 줄이 없으면 `failed`(`AI_ERROR`) |
| `select_cover` | 점수 = 주인공(`config/cover_weights.json`: both 3 · plant 2 · child 1) + 좋은 표정 1 + 선명도. 동점이면 앞 순서 |
| `save_result` | `{아이}` → `call_name` 치환, `status=draft`. 비교 사진이 있었으면 `change` 저장: `prev_*`와 `photo_index`(이번 기록에서 비교 사진 고르기와 같은 순서로 고른 사진, 없으면 대표 사진)는 항상, `kind`·`text`·`confidence`는 `change.confidence ≥ CHANGE_CONF_MIN`(기본 0.7)일 때만. `kind=roadmap`이고 1차 결과의 `care_note.confidence ≥ CARE_NOTE_CONF_MIN`(기본 0.85)이면 `care_note` 저장, 아니면 두지 않음 |
| `request_retake` | `status=needs_retake`, `retake_reason`, `retake_tip` |

**One guarded write path**: progress, final results, retake requests, and failure states use `services/firestore.py` `write_if_current(uid, rid, run, record_instance_id, mode, values)`. Its transaction requires the record to remain analyzing with the same incarnation, run, and mode, and not be pending deletion. Otherwise it returns `False` without writing.

**오류 처리**: Gemini 안전 필터가 응답을 막으면 재시도하지 않고 `status=failed`, `error=AI_BLOCKED`. 그 밖의 예외는 `500`을 돌려 Cloud Tasks가 다시 시도하게 하고(최대 3번 시도, 처음 포함), 마지막 시도(요청 헤더 `X-CloudTasks-TaskRetryCount`가 2)에서도 실패하면 `failed`, `error=AI_ERROR`(제한 시간 초과면 `TIMEOUT`).

품질 판정은 `UNSAFE` → `TOO_DARK` → `TOO_BRIGHT` → `BLURRY` 순으로 적용한다. 어두워서 선명도도 낮은 사진에는 먼저 조명 개선을 안내한다. 1차 개발 세트에서 확인한 기준은 밝기 하한 0.23, 상한 0.88, 선명도 하한 0.12다. 2026-12-16에 상한을 0.77로 낮춰 봤다가 되돌렸다: 팀 세트 B 과노출 8장은 모두 걸렀지만, 흰 키트를 밝게 찍은 실제 웹 사진 1장(밝기 0.852)을 재촬영으로 잘못 걸렀다. 평균 밝기와 하얗게 날아간 픽셀 비율 모두 이 사진과 과노출 사진을 가르지 못했다(`eval/results/2026-12-16-stage-eval/`). 실제 분석과 평가 스크립트는 같은 판정 함수를 사용한다.

## 단계 재계산 함수 (`server/app/services/stages.py`)

저장(`PATCH`), 기록 삭제, 부모의 단계 수정 때마다 호출한다.
1. 재배의 `saved` + `kind=roadmap` 기록을 `record_date` 순으로 읽는다
2. 기록마다 단계 = 부모가 고친 값(`stage_source=parent`) 또는 기록의 `step`
3. `plant`(① 씨앗 심기)는 기록이 없어도 **항상 `planted_at`에 달성**한 것으로 둔다 (재배 시작 = 심은 날). 나머지 단계별 달성일 = 그 단계 기록 중 가장 이른 `record_date`
4. `current_step` = 달성한 단계 중 가장 뒤 (앞으로만). 건너뛴 단계(예: ② 기록 없이 ③ 달성)는 달성일 없이 "지나감"으로 둔다 (S5 "지나감 · 기록 없음")
5. `leaf` 단계의 `guide_index`는 공식 근거가 있는 `guide_every_days`가 템플릿에 있을 때만 날짜로 계산한다. 주기가 없으면 `0`을 유지한다.

**화면에 보여줄 단계 `display_step(cultivation, today)`** (저장하지 않고 읽을 때 계산, 앱 홈·로드맵과 서버 푸시가 같은 규칙): `current_step == plant`이고 오늘이 `planted_at` 다음 날 이후면 `wait`(② 싹 기다리기), 아니면 `current_step`. ②는 사진으로 달성하는 단계가 아니라 기간이므로, 심은 다음 날부터 홈 가이드·질문이 ②로 바뀐다. `current_step`과 `step_done_at`에는 영향이 없다.

## 지금 상태 `growth_situation(cultivation, today, last_record_date)` — 오늘 할 일 + 다음에 올 일

> **구현 상태 (2026-12-13)**: 구현 완료·서버 배포 완료·앱 APK 반영 전. `app/src/services/situation.ts`와 `server/app/services/growth_situation.py`가 이 절의 규칙으로 돈다(서버 테스트 `tests/test_growth_state.py`, 앱·서버 같은 입력 5,000건 결과 일치 확인).

홈 가이드(S4), 가족 활동 추천, 할 일이 있는 날 푸시가 **같은 상태**를 보게 하는 상황 판단. 저장하지 않고 읽을 때 계산한다. 앱 `app/src/services/situation.ts`와 서버 `server/app/services/growth_situation.py`가 같은 규칙이다(한쪽을 고치면 같은 커밋에서 다른 쪽도).

**정확성의 근거는 AI가 아니라 규칙과 LG 공식 데이터다.** AI는 사진으로 단계(`current_step`)만 정하고, 무엇을 언제 할지는 아래 규칙이 정한다. 발표에서는 이 정확성을 "공식 기준에 따라 정의한 가이드 규칙 일치율"로 말하고, 식물학적 판단 정확도와 구분한다.

### 입력 값

| 값 | 정의 |
|---|---|
| `step` | `display_step(cultivation, today)` |
| `d` | 경과일 = `today − planted_at` (일). 심은 날 0. 화면의 "N일째" = `d + 1` |
| `days_in_step` | `today − step_done_at[step]` (일). 달성일이 없으면 없음 |
| `plant_type` | 키트 템플릿 `plant_type` (`leafy`·`herb`·`flower`·`fruiting`) |
| `expected_days` | 키트 템플릿 `expected_days` = LG 상품 페이지 성장기간(주) × 7 |
| `germination_rate` | 키트 템플릿 `germination_rate` (LG 상품 페이지 발아율) |
| `has_thinning` | 재배 `schedule`에 `management_type=thinning`이 있음 |
| `harvest_from_days` | 템플릿 `common_template.harvest_from_days[plant_type]` = LG 수확 안내의 권장 수확기 (엽채류 28 · 허브류 42). `flower`·`fruiting`은 없음 |
| `expected_harvest_date` | `planted_at + expected_days`. "M월 D일쯤"으로만 표기 |

`last_record_date`(가장 최근 저장 기록 날짜, 자유 기록 포함, `delete_pending` 제외, 없으면 `planted_at`)는 상황 판단에 쓰지 않는다. 가족 활동과 일기에 사실값("지난 기록 뒤 N일")으로만 넘긴다. 개편 전의 `long_gap`("N일 만의 관찰이에요")은 **없앤다**: 기록 공백은 오늘 할 일이 아니고, 지난 날짜 기록을 몰아서 올리면 엉뚱한 숫자가 나왔다.

### 우선순위 (위에서부터 처음 맞는 하나)

| 순서 | 조건 | 상황 코드 | 근거 |
|---|---|---|---|
| 1 | `step=wait`, `d > 28` | `waiting_long` | LG: 발아 10~28일, 재배 보증 온도 17~27℃ |
| 2 | `step ≠ plant`, `d ≥ 7`, `d % 7 = 0` | `nutrient_day` | LG 씨앗키트 가이드: 처음엔 물만, 재배 2주 차부터 매주 영양제 A·B 1개씩. **7일 간격 날짜는 팀이 정한 해석**(2026-12-13) |
| 3 | `step=leaf`, `harvest_from_days`가 있고 `d ≥ harvest_from_days` | `harvest_check` | LG 수확 안내: 엽채류 4주 · 허브류 6주 이후 |
| 4 | `step=wait`, `d < 10` | `waiting_early` | LG: 발아 10~28일 |
| 5 | `step=wait`, `10 ≤ d ≤ 28` | `waiting` | 같음 |
| 6 | `step=sprout`, `days_in_step ≤ 3` (`JUST_SPROUTED_DAYS`) | `just_sprouted` | LG 상품 페이지 발아율 |
| 7 | `step=sprout`, `has_thinning` | `thinning_check` | LG: 새싹이 키트 위로 올라오면 가장 튼튼한 하나만 남기고 가위로 |
| 8 | `step=leaf` | `leaf_growing` | LG: 9cm 이상 또는 레벨 업 스티커까지 자란 뒤에만 연장 막대 |
| — | 그 밖(`plant`, `harvest`, 솎아주기 없는 키트의 `sprout`) | 없음 → 단계 가이드(`growth_steps`) | |

`SituationCode = 'waiting_early' | 'waiting' | 'waiting_long' | 'just_sprouted' | 'thinning_check' | 'nutrient_day' | 'leaf_growing' | 'harvest_check'`

### 문구 (템플릿 `common_template.situations.{code}`)

| 필드 | 뜻 |
|---|---|
| `headline` | 큰 제목 = 오늘 할 일 |
| `guide` | 무엇을 어떻게 (한두 문장) |
| `question` | 아이에게 물어볼 질문 한 줄 |
| `next` | 다음에 올 일 한 줄 |
| `next_alt` | 조건에 따라 `next` 대신 쓰는 문구 (아래 표) |
| `push` | 할 일이 있는 날 푸시 본문. 푸시 대상 코드에만 |
| `method_from` | 홈 [방법 보기]에 쓸 관리 일정 종류(`thinning`). 재배 `schedule`의 같은 항목 `method`를 연다 |
| `method_title` | 방법 버튼·시트 이름(예: "솎아주기 방법" → [솎아주기 방법 보기]). 방법이 있을 때만 |
| `method` | 관리 일정에 없는 방법(영양제·연장 막대). `ManagementGuideMethod`와 같은 모양 |
| `source_url` | 근거 공개 페이지 |

치환 값: `{plant_name}`, `{rate}`(발아율 %, 정수), `{harvest_date}`(`expected_harvest_date`, "12월 17일"), `{next_nutrient_date}`(`today + 7`, "12월 29일"), `{harvest_weeks}`(`harvest_from_days ÷ 7`).

| 코드 | headline | guide | question | next / next_alt | push |
|---|---|---|---|---|---|
| `waiting_early` | 칸마다 싹이 텄는지 들여다봐요 | 싹이 트는 데 10~28일쯤 걸려요. 아직 안 보여도 괜찮아요. | 어느 칸에서 제일 먼저 싹이 날 것 같아? | `has_thinning`: 새싹이 키트 위로 올라오면 솎아주기를 확인해요 / 아니면 `next_alt`: 새싹이 나오면 첫 모습을 사진으로 남겨요 | — |
| `waiting` | 싹이 트기를 기다리는 중이에요 | 아직 싹이 안 보여도 괜찮아요. 싹이 트는 데 10~28일쯤 걸리고, 방 온도가 17~27℃면 잘 자라요. | 싹이 처음 나오면 무슨 색일 것 같아? | `waiting_early`와 같음 | — |
| `waiting_long` | 물 높이와 조명, 온도를 확인해 봐요 | 28일이 지나도 싹이 안 보이면 물 높이와 조명, 방 온도(17~27℃)를 살펴보세요. 너무 덥거나 추우면 싹이 트지 않거나 곰팡이가 생길 수 있어요. | 씨앗이 싹을 틔우려면 뭐가 필요할까? | 그래도 싹이 안 나오면 LG전자 고객센터에 물어볼 수 있어요 | 싹이 아직 보이지 않나요? 물 높이와 조명, 방 온도를 확인해 보세요. |
| `nutrient_day` | 오늘은 영양제 넣는 날이에요 | 재배 2주 차부터 매주 영양제 A와 B를 1개씩 넣어요. 넣는 건 부모님이 해 주세요. | 영양제는 어디 있을까? | 다음 영양제 확인은 {next_nutrient_date}이에요 | 오늘은 영양제를 확인하는 날이에요. 아이와 A와 B를 찾아보고, 넣는 건 부모님이 해 주세요. |
| `just_sprouted` | 첫 새싹이 나왔어요 | 빈 칸이 있어도 괜찮아요. {plant_name} 씨앗 키트의 발아율은 약 {rate}%라 모든 칸에서 싹이 나지는 않아요. | 새싹 잎은 무엇을 닮았어? | `has_thinning`: 새싹이 키트 위로 올라오면 솎아주기를 확인해요 / `next_alt`: 잎이 늘어나는지 살펴봐요 | — |
| `thinning_check` | 한 칸에 새싹이 여러 개인지 봐요 | 한 구멍에 새싹이 여러 개라면 가장 튼튼한 새싹 하나만 남기고, 나머지는 부모님이 가위로 잘라 줘요. | 이 칸에서 어떤 새싹을 남길까? | 잎이 자라면 잎의 개수와 크기를 살펴봐요 | 새싹이 여러 개 자랐나요? 오늘은 솎아주기가 필요한지 확인해 보세요. |
| `leaf_growing` | 잎이 얼마나 자랐는지 재 봐요 | 식물이 9cm 이상 또는 레벨 업 스티커까지 자라면 연장 막대를 끼워요. 너무 일찍 끼우면 빛이 멀어져요. | 손가락 몇 개만큼 자랐을까? | 평균 성장기간으로 보면 {harvest_date}쯤 다 자라요 / `fruiting`이면 `next_alt`: 열매가 제 색으로 익으면 가위로 수확해요 | — |
| `harvest_check` | 이제 수확할 수 있어요 | 심은 지 {harvest_weeks}주가 지나 수확할 수 있어요. 잘 자란 잎부터 먼저 따도 되고, 가위는 부모님이 써 주세요. | 제일 먼저 딸 잎은 어떤 잎이야? | 수확하면 [수확했어요]를 눌러 앨범을 만들어요 | {plant_name}의 수확 시기가 가까워졌어요. 아이와 가장 큰 잎을 찾아보세요. |

방법(`method`):
- `thinning_check` → `method_from: "thinning"` (기존 솎아주기 방법·사진·출처)
- `nutrient_day` → 단계 ① 부모님이 영양제 A와 B를 1개씩 물탱크에 넣어요 ② 물을 채워요. `source_url` = `https://www.lge.co.kr/story/user-guide/lg-tiiun-seed-kit`
- `leaf_growing` → 단계 ① 자를 대고 식물 키를 재거나 레벨 업 스티커와 비교해요 ② 9cm 이상이거나 스티커까지 자랐으면 연장 막대를 끼워요. `source_url` = `https://www.lge.co.kr/support/solutions-20152666777834`

출처: 발아 기간·온도·솎아주기·연장 막대 = `https://www.lge.co.kr/support/solutions-20152666777834`(본문 "9cm" 검색), 영양제 = `https://www.lge.co.kr/story/user-guide/lg-tiiun-seed-kit`, 권장 수확기 = `https://www.lge.co.kr/support/solutions-20153722445753`, 재배 보증 온도 = 키트 상품 페이지 FAQ, 키트별 성장기간·발아율 = 키트 상품 페이지(`research/lg-official/`). 성장기간은 LG가 22℃·습도 60%에서 잰 평균이라 날짜는 항상 "쯤"으로 쓰고, 근거 표에 없는 날짜(새싹 날, 잎 단계 시작일)는 계산하지 않는다. **문구는 기획 팀 검토 전 초안이다.**

### 어디에 쓰나

- **홈 가이드(S4)**: 상황 문구가 있으면 `headline`·`guide`·`next`(또는 `next_alt`)·`question`과 [방법 보기](방법이 있을 때)를, 없으면 단계 가이드를 보여 준다. 단계 가이드일 때 다음에 올 일은 `schedule`에서 현재 단계 다음 항목의 `title`(예: "싹 기다리기")이다.
- **가족 활동 추천**: 아래 "가족 활동 추천" 절.
- **일기 초안**: 기록 날짜 기준으로 계산한 상황의 `next`를 사실값으로 넘긴다(아래 `write_draft`).
- **할 일이 있는 날 푸시**: `push`가 있는 코드만(`07-infra.md` 푸시).
- **2026-12-14 개인화 개편 뒤**: 홈 오늘의 재배 가이드와 재배 알림은 아래 "재배 관리 그래프"의 계획(`care_plans/current`)을 쓴다. 이 함수는 그래프 안에서 관찰 문구와 `situation` 값을 만들 때, 그리고 가족 활동·일기·앱 3단계 대체에서 계속 쓴다.

### 시연 시나리오별 기대 결과

비타민(`leafy`, `expected_days` 35, 발아율 70%, 솎아주기 있음), 심은 날 기준일 `T−40`(발표일 12/22 기준 2026-11-12), 예상 수확일 12/17쯤. 12장면 기록을 저장한 직후 그날 홈에 나와야 하는 상황:

| 장면 | 날짜 | N일째 (`d`) | 저장 단계 | 그날 홈 상황 |
|---|---|---|---|---|
| 01 | 11/12 | 1 (0) | 씨앗 심기 | 없음(① 가이드) |
| 02 | 11/17 | 6 (5) | 싹 기다리기 | `waiting_early` |
| 03 | 11/21 | 10 (9) | 싹 기다리기 | `waiting_early` |
| 04 | 11/25 | 14 (13) | 새싹 만나기 | `just_sprouted` |
| 05 | 11/28 | 17 (16) | 새싹 만나기 | `just_sprouted` (새싹 달성 3일째) |
| 06 | 12/01 | 20 (19) | 잎이 자라요 | `leaf_growing` |
| 07 | 12/04 | 23 (22) | 잎이 자라요 | `leaf_growing` |
| 08 | 12/07 | 26 (25) | 잎이 자라요 | `leaf_growing` |
| 09 | 12/11 | 30 (29) | 잎이 자라요 | `harvest_check` |
| 10 | 12/15 | 34 (33) | 잎이 자라요 | `harvest_check` |
| 11 | 12/19 | 38 (37) | 수확 | 없음(⑤ 가이드) |
| 12 | 12/22 | 41 (40) | 수확 | 없음(⑤ 가이드) |

영양제 날(`d` = 7·14·21·28·35 → 11/19·11/26·12/03·12/10·12/17)은 장면 날짜와 겹치지 않는다. 영양제·솎아주기·발아 초기 홈은 시연 계정 B·C·D로 보여 준다(`08-eval.md`).

## 재배 관리 그래프 (`server/agent/care_graph.py`) — 2026-12-14 개인화 재배 가이드 개편 (명세 확정, 구현 전)

> 같은 키트를 같은 날 심었어도 **가족이 실제로 한 일**과 **사진에서 본 모습**에 따라 오늘 할 일이 달라진다. 홈 "오늘의 재배 가이드"와 19시 재배 알림이 **이 그래프의 결과 하나**를 같이 쓴다. 알림 전용 판단 로직은 만들지 않는다.

### 원칙

- **결정은 규칙으로 한다.** 무엇을 언제 할지는 LG 공식 사실 표(`server/config/care_facts.json`)와 아래 규칙으로만 정한다. Gemini를 부르지 않는다(홈·알림·완료 기록 모두). 문구는 `server/config/care_tasks.json`의 문장에 값만 채운다
- LangGraph `interrupt()`와 영구 체크포인터는 쓰지 않는다. 사용자에게 묻는 일은 **질문 카드 + 답 저장 + 그래프 다시 실행**으로 한다(Cloud Run은 요청마다 상태가 없다)
- RAG·벡터 검색·자유 대화 상담은 하지 않는다. 사실 41개는 `fact_id`로 바로 찾는다
- 진단·처방은 하지 않는다(`01-decisions.md`). 점검 카드는 "확인해 볼 것" 목록만 준다
- 물 보충은 날짜로 정하지 않는다. LG 안내대로 **조명이 깜빡이거나 부표가 내려가면 물만** 채운다. [물 채웠어요] 기록은 선택이고 할 일을 바꾸지 않는다
- 날짜는 모두 KST. 개인정보(아이 이름·사진 경로·일기 본문)를 계획 문서·로그·알림에 넣지 않는다

### 입력

| 값 | 어디서 |
|---|---|
| 재배 | `users/{uid}/cultivations/{cid}` (`current_step`, `step_done_at`, `planted_at`, `schedule`, `kit_id`, `plant_type`, `status`) |
| 키트 값 | 로드맵 템플릿 (`expected_days`, `germination_rate`, `harvest_from_days`, `thinning_required`) |
| 관리 기록 | `users/{uid}/cultivations/{cid}/care_logs/*` 전부 (재배당 수십 개 이하) |
| 최근 사진 분석 | 이 재배의 `status=saved`, `kind=roadmap`, `delete_pending` 아닌 기록 중 `record_date`가 가장 늦은 2개의 `stage`, `activities`, `change.kind`, `care_note.sign`, `record_date` |
| 오늘 | KST 날짜 |

`d` = 오늘 − `planted_at`, `days_in_step` = 오늘 − `step_done_at[step]` (기존 "지금 상태"와 같음). 기존 `growth_situation()`은 그대로 두고 그래프 안에서 불러 `situation`(가족 활동·일기 호환용)과 관찰 문구에 쓴다.

### 노드

```
load_context → check_inputs ─(실패)→ safe_fallback → save_plan
                   │
                   ▼
             derive_state → detect_signals ─┬─(점검 신호)→ build_check ─┐
                                            ├─(확인 신호)→ build_question ┤
                                            └──────────────────────────┤
                                                                       ▼
                          collect_tasks → apply_logs → prioritize → compose → validate ─(실패)→ safe_fallback → save_plan
                                                                                        └─(통과)→ save_plan
```

| 노드 | 하는 일 | 방식 |
|---|---|---|
| `load_context` | 위 입력을 읽는다 | Firestore |
| `check_inputs` | 관리 기록이나 재배를 읽지 못했으면 `safe_fallback`으로 보낸다 | 규칙 |
| `derive_state` | 주간 관리 회차와 예정일, 솎아주기·연장 막대 상태, 발아·성장 지연 여부를 계산한다 | 규칙 |
| `detect_signals` | 사진과 날짜가 맞지 않는 신호(점검), 사진에서 본 관리 활동(확인 질문)을 찾는다. 둘 다 있을 수 있다 | 규칙 |
| `build_check` | 점검 카드(`check`)를 만든다. 관리 기록으로 항목 순서를 바꾼다 | 규칙 + 사실 표 |
| `build_question` | 확인 질문(`question`)을 하나 만든다 | 규칙 |
| `collect_tasks` | 할 일 후보를 모은다 | 규칙 + 사실 표 |
| `apply_logs` | 완료·미룸·취소 기록을 반영한다 | 규칙 |
| `prioritize` | 오늘 할 일 1개 + 다음 일정 최대 2개 + 상태 줄 최대 3개 | 규칙 |
| `compose` | `care_tasks.json` 문장에 값을 채운다 | 템플릿 |
| `validate` | 아래 "검사"를 통과해야 저장한다 | 규칙 |
| `safe_fallback` | 관리 행동 없이 관찰만 담은 계획을 만든다 | 규칙 |
| `save_plan` | `care_plans/current`에 저장한다. 지나온 노드 이름을 `path`에 남긴다(발표·디버그용) | Firestore |

### 할 일 종류 (`CareTaskType`)

| 종류 | 언제 할 일이 되나 | 완료 기록 | `task_key` |
|---|---|---|---|
| `weekly_care` (물탱크 청소 + 양액 교체 + 영양제 A·B 1개씩) | 회차 예정일부터. 첫 회차 = `planted_at + 7`. 다음 회차 = 직전 회차 **실제 완료일** + 7 | [했어요] | `weekly_care-{예정일}` |
| `thinning` (솎아주기) | `thinning_required` 키트, `step=sprout`, `days_in_step > 3` | [했어요] | `thinning` (재배당 1개) |
| `extension_pole` (연장 막대) | `step=leaf`이고 "레벨 업 스티커까지 자랐나요?"에 [네]라고 답한 뒤 | [했어요] | `extension_pole` (재배당 1개) |
| `germination_check` (발아 지연 확인) | `step=wait`, `d > 28` | 없음 (새싹 기록이 저장되면 사라짐) | `germination_check` |
| `harvest_check` (수확 확인) | `step=leaf`, `harvest_from_days`가 있고 `d ≥ harvest_from_days` | 없음 (기존 [수확했어요]) | `harvest_check` |
| `observe` (관찰) | 위에 해당하는 할 일이 없을 때 | 없음 | `observe-{오늘}` |

물 보충(`water_refill`)은 할 일이 아니다. [물 채웠어요]를 누르면 `water_refill-{날짜}` 기록만 남기고 상태 줄에 "물 보충 · 12월 14일"로 보인다(정기 관리가 아니라서 "완료"를 붙이지 않는다, 2026-12-15).

**주간 관리 회차 규칙**
- 예정일 당일 = `due`, 지난 뒤 = `overdue`(헤드라인이 "아직 기록하지 않았어요"로 바뀐다). 미루면 `snooze_until`까지 빠지고 그날 다시 판단한다
- 완료 기록 없이 **다음 예정일(지난 예정일 + 7)이 되면** 지난 회차는 `missed`로 보고(저장하지 않고 계산만) 새 회차가 `due`가 된다. 그래서 `overdue`는 예정일 다음 날부터 6일 동안만 보인다. 버튼을 누르지 않는 가족에게 지난 일을 계속 띄우지 않기 위해서다(기록이 없으면 기존 7일 간격과 같아진다). 미룬 회차는 `snooze_until`이 다음 예정일보다 늦어도 다음 예정일에 넘어간다
- 예정일보다 일찍 [했어요]를 누르면 그 회차를 완료로 보고 다음 예정일 = 완료일 + 7
- `step=plant`(심은 날)에는 주간 관리를 계산하지 않는다

**솎아주기**: `step=sprout`이고 새싹 기록 뒤 3일 동안은 `just_sprouted` 관찰을 보여 주고, 4일째부터 할 일이 된다(기존 `thinning_check`와 같은 시점). 완료하면 이 재배에서 다시 나오지 않는다. `step`이 `leaf`로 넘어가면 할 일에서 빠진다(상태 줄에 "솎아주기 · 기록 없음"만 남는다).

### 오늘 할 일 우선순위 (위에서부터 처음 맞는 하나)

| 순서 | 할 일 | 조건 |
|---|---|---|
| 1 | `germination_check` | `step=wait`, `d > 28` |
| 2 | `weekly_care` | 이번 회차가 `due` 또는 `overdue`, 미룸 아님 |
| 3 | `thinning` | 위 솎아주기 조건, 완료·미룸 아님 |
| 4 | `extension_pole` | [네] 답 이후, 완료·미룸 아님 |
| 5 | `harvest_check` | 위 조건 |
| 6 | `observe` | 그 밖. 문구는 기존 지금 상태 코드(`waiting_early`·`waiting`·`just_sprouted`·`leaf_growing`) 또는 단계 가이드. `leaf_growing` 문구(연장 막대 안내)는 연장 막대를 완료했으면 쓰지 않고 단계 가이드로 바꾼다 |

**다음 일정(`upcoming`, 최대 2개, 날짜순)**: 다음 주간 관리 예정일, 미룬 할 일(`snooze_until`), 솎아주기(`step=wait`이면 날짜 없이 "새싹이 나오면", `sprout`이면 `step_done_at.sprout + 4`), 수확 확인 시작일(`planted_at + harvest_from_days`, `step=leaf`일 때). 오늘 할 일과 같은 `task_key`는 넣지 않는다. **오늘보다 지난 날짜는 넣지 않는다**(예: 발아 확인에 밀린 지난 주간 관리 회차. 그 회차는 후보·상태 줄에 그대로 있고, 우선순위가 돌아오면 오늘 할 일이 된다). 날짜 없는 `when_text` 일정은 그대로. 미룬 일(`snoozed`)이 2개 제한에 잘리면 [되돌리기]를 할 수 없으므로, 가장 가까운 일정은 첫째로 두고 둘째 자리를 미룬 일로 바꾼다(2026-12-15).

**상태 줄(`status_lines`, 최대 3개)**: 주간 관리(`d ≥ 7`부터. "물탱크 청소·영양제 · 12월 13일 완료" / "아직 기록 없음"), 솎아주기(`thinning_required` 키트, `step`이 `sprout` 이후), 연장 막대(`step=leaf` 이후), 물 보충(기록이 있을 때만) 중 앞의 3개. 완료 기록이 있는 줄은 그 기록의 `entry_key`(주간 관리는 완료한 회차의 `weekly_care-{due_date}`)를 담는다. 앱의 [되돌리기]는 화면 문구나 종류가 아니라 이 `entry_key`로 `undo`를 보낸다(2026-12-14 교차 검토).

### 확인 질문 (`question`, 한 번에 하나)

| 질문 종류 | 언제 | 문구 | 답에 따른 처리 |
|---|---|---|---|
| `confirm_thinning` | 최근 3일 안 저장 기록의 `activities`에 `thinning`이 있고 솎아주기 완료 기록이 없으며, 이 기록에 답한 적 없음 | 사진에서 솎아주기를 한 것 같아요. 솎아주기를 했나요? | [네, 했어요] → `thinning` 완료(`performed_date` = 기록 날짜). [아직이에요] → 답만 저장 |
| `confirm_weekly_care` | 최근 3일 안 저장 기록의 `activities`에 `water_nutrient`가 있고, 이번 회차가 완료되지 않았고, 기록 날짜 ≥ 예정일 − 2 | 사진에서 물이나 영양제를 챙긴 것 같아요. 이번 주 물탱크 청소와 영양제를 했나요? | [네, 했어요] → 이번 회차 완료(`performed_date` = 기록 날짜). [아직이에요] → 답만 저장 |
| `extension_height` | `step=leaf`, 연장 막대 완료·[네] 답 없음, (`days_in_step ≥ 5` 또는 최근 기록 `change.kind`가 `grew`·`more_leaves`), 마지막 [아니요]·[모르겠어요] 답에서 3일 지남 | 식물이 레벨 업 스티커 높이까지 자랐나요? (판단 기준을 담은 이 문구를 `question.text`로 유지한다. 기존 APK는 이 문구만 보여 준다. 새 앱은 "조명을 높여 줄 때가 됐을까요?" 제목과 보조 설명을 따로 그린다, 2026-12-15) | [네] → 오늘 할 일이 `extension_pole`. [아직이에요] → 3일 뒤 다시 묻는다. [잘 모르겠어요] → 비교 방법(스티커와 키 재기)을 보여 주고 3일 뒤 다시 묻는다 |

질문은 P1이다(`01-decisions.md`). 일정 때문에 질문을 빼면 `build_question` 노드를 건너뛰고(`path`에 없음) `extension_pole` 할 일도 생기지 않는다. 그때 잎 단계(연장 막대 완료 기록 없음)의 `observe`는 상황 `leaf_growing` 문구·방법을 그대로 쓴다(개편 전 안내와 같음). 연장 막대 완료 기록이 있으면 단계 가이드로 `observe`. 점검 카드를 빼면 `build_check`를 건너뛴다. `germination_check` 할 일은 점검 카드 없이도 나온다.

**수확 확인 날 (2026-12-15 확정)**: 오늘 할 일이 `harvest_check`이면 `extension_height` 질문을 계획에 넣지 않는다(질문 조건은 그대로 계산하고 `compose`에서 뺀다). 수확 시기 전체가 아니라 **그날 오늘 할 일이 `harvest_check`일 때만** 뺀다. 그래서 수확 시기라도 주간 관리 등 다른 할 일이 앞서는 날은 높이 질문이 그대로 나올 수 있다. 이미 [네]라고 답했으면 질문은 원래 나오지 않고 오늘 할 일은 기존 우선순위대로 `extension_pole`이다(답한 실제 상태를 존중). `confirm_*` 사진 확인 질문은 수확 확인 날에도 그대로 나온다. 할 일 우선순위는 바뀌지 않는다.

우선순위는 `confirm_*` → `extension_height`. 질문 키는 `confirm_thinning-{record_id}`, `confirm_weekly_care-{record_id}`, `extension_height-{물은 날짜}`.

### 점검 카드 (`check`, 사진과 날짜가 맞지 않을 때)

| 점검 종류 | 신호 | 항목 (위에서부터, 사실 표 `fact_id`) |
|---|---|---|
| `germination_delay` | `step=wait`, `d > 28` (오늘 할 일 `germination_check`와 같이 나온다). 최근 3일 안 기록의 `stage=no_sprout`면 이유에 "최근 사진에서도 새싹이 보이지 않았어요"를 붙인다 | 물 높이 부표(`water_refill_signal`) → 방 온도 17~27℃·온도 표시등(`temp_led`) → 조명 14시간(`light_cycle`) → 구멍에 물 붓지 않기(`empty_hole_no_water`) → 빈 구멍 세기, 싹이 전혀 없으면 고객센터(`germination_guarantee`) |
| `growth_stall` | `step`이 `sprout`·`leaf`, 최근 저장 기록 2개의 `change.kind`가 모두 `similar`이고 두 기록이 5일 이상 떨어짐, 수확 확인 전 | `slow_growth_checklist` 순서에 관리 기록을 반영: 솎아주기 기록 없음(해당 키트) → 주간 관리 `overdue`·기록 없음 → 물 높이 → 영양제를 더 넣지 않았는지(`nutrient_dose`) → 연장 막대를 일찍 끼우지 않았는지(`extension_pole`). 기록으로 이미 한 항목은 `state=done`("12월 13일에 했어요")으로 아래로 내린다 |
| `care_sign` | 최근 3일 안 기록에 `care_note`가 있음 | 물 높이 부표(`water_refill_signal`) → 마지막 주간 관리 날짜(`weekly_tank_change`, 기록 없음이면 "아직 기록 없음") → 잎이 노랗거나 연해 보여도 영양제는 1개씩만(`rda_nutrient_sign`). 원인·병명은 말하지 않는다 |

여러 신호가 있으면 `germination_delay` → `growth_stall` → `care_sign` 하나만. 제목·이유·항목 문구는 `care_tasks.json`의 `checks`.

| 점검 종류 | 이유 (`checks.{종류}.reason`, 값 치환) |
|---|---|
| `germination_delay` | 싹이 트는 데 보통 10~28일 걸려요. |
| `growth_stall` | 최근 두 기록({first}, {second})에서 큰 변화가 보이지 않았어요. |
| `care_sign` | 최근 사진({date})에서 잎 모습이 평소와 달라 보였어요. (보이는 모습만 말하고 원인·병명은 말하지 않는다) |

### 검사 (`validate`)

1. 모든 할 일·점검 항목의 `fact_ids`가 `care_facts.json`에 있고 `use=true`
2. 문구에 들어간 숫자는 참조한 사실의 숫자와 치환 값(날짜·일수·발아율·주)뿐이다
3. `weekly_care`·`thinning`·`extension_pole` 문구에 "부모님"이 들어 있다(가위·영양제·전원은 부모님 몫. 2026-12-21 사용자 요청으로 "보호자"→"부모님", 활동 추천·일기와 같은 말)
4. 금지 표현 없음: 구멍에 물을 붓라는 안내, "영양제를 더", 병명·진단·처방 표현, 치환 안 된 `{`
5. 오늘 할 일의 `task_key`가 완료 기록에 없고, 미룸 기간 안이 아니다
6. 알림 문구는 60자 이하이고 아이 이름이 없다

하나라도 실패하면 `safe_fallback`을 쓰고 `source=rules_fallback`으로 저장한다.

### 안전한 대체 계획 (`safe_fallback`)

관리 기록을 모르면 **이미 한 관리 행동을 다시 시키지 않는다.** 기존 `growth_situation()` 결과에서 안전한 코드만 쓴다.

| 지금 상태 코드 | 대체 계획 |
|---|---|
| `waiting_early`, `waiting`, `just_sprouted`, `waiting_long`, `harvest_check` | 그 코드 문구 그대로 (`observe` 또는 `germination_check`·`harvest_check`) |
| `nutrient_day`, `thinning_check`, `leaf_growing`, 없음 | 단계 가이드로 `observe`: `headline` = 단계 `title`("새싹 만나기"), `guide` = `guides[i]`, `child_question` = `questions[i]` |

앱의 3단계 대체(아래 "다시 계산하는 때"와 `06-app.md`)도 같은 표를 쓴다. 대체 계획에는 [했어요]·[미루기] 버튼, `question`, `check`, `upcoming`이 없다.

### 다시 계산하는 때

| 계기 | 누가 | 방식 |
|---|---|---|
| 재배 시작 | 서버 `POST /cultivations` 성공 뒤 | 최선 노력(실패해도 재배 시작은 성공) |
| 관리 기록 변경(완료·미루기·되돌리기·답) | `POST /cultivations/{cid}/care-actions` | 같은 요청 안에서 다시 계산해 응답에 담는다 |
| 사진 분석 결과 저장 | 서버 `PATCH /records/{rid}`(저장), `DELETE /records/{rid}` 뒤 | 최선 노력 |
| 홈 진입 | 앱이 `care_plans/current`가 없거나 `plan_date`가 오늘(KST)이 아니면 `POST /cultivations/{cid}/care-plan` | 앱 화면 포커스당 한 번 |
| 19:00 재배 알림 | `/tasks/daily-push`가 알림 대상 사용자마다 같은 함수 실행 | 앱을 열지 않은 사용자도 오늘 계획이 생긴다 |

KST 날짜가 바뀌는 자정에는 따로 실행하지 않는다(위 두 계기로 충분). 계산은 입력을 읽는 Firestore 트랜잭션 안에서 하고, 입력 해시(`input_hash` = 오늘, `current_step`, `step_done_at`, 관리 기록, 최근 기록 2개의 ID·`analysis_run`, 문구·규칙 버전 `COPY_VERSION`. 문구나 판단 규칙을 바꾸면 이 값을 올려 같은 날 저장된 계획도 다시 계산되게 한다)가 저장된 값과 같고 `plan_date`가 오늘이면 쓰지 않고 저장된 계획을 돌려준다.

### 재배 알림과의 연결

`07-infra.md` "푸시"의 개편 정책을 따른다. 알림 대상은 오늘 계획의 `today`가 `weekly_care`(`due`, 예정일 당일), `thinning`(처음 할 일이 된 날), `germination_check`, `harvest_check`이거나 `question`이 `extension_height`일 때다. `overdue`, `observe`, 미룬 할 일, 물 보충, 기록 공백은 보내지 않는다.

### 문구 (`server/config/care_tasks.json`, 기획 팀 검토 전 초안)

| 할 일 | headline | guide | reason (값 치환) | push |
|---|---|---|---|---|
| `weekly_care` `due` | 오늘은 물탱크 청소와 영양제 날이에요 | 남은 물을 버리고 물탱크를 씻은 뒤, 새 물과 영양제 A·B를 1개씩 넣어요. 씻고 넣는 건 부모님이 해 주세요. | 첫 회차: 심은 지 일주일이 지나 첫 주간 관리를 할 때예요. / 그 뒤: 지난 관리({last_date}) 뒤 일주일이 지났어요. | 오늘은 물탱크를 씻고 영양제를 넣는 날이에요. 넣는 건 부모님이 해 주세요. |
| `weekly_care` `overdue` | 물탱크 청소와 영양제를 챙겼나요? | (위와 같음) | {due_date}에 할 일이었어요. 이미 했다면 [했어요]를 눌러 주세요. | — |
| `thinning` | 한 칸에 새싹이 여러 개인지 봐요 | 한 구멍에 새싹이 여러 개라면 가장 튼튼한 새싹 하나만 남기고, 나머지는 부모님이 가위로 잘라 줘요. | 새싹이 나온 지 {days}일이 지났어요. (기록 여부는 아래 상태 줄 "솎아주기 · 아직 기록 없음"이 보여 준다) | 새싹이 자랐어요. 한 구멍에 새싹이 여러 개인지 확인해 보세요. |
| `extension_pole` | 오늘은 연장 막대를 끼워요 | 부모님이 전원을 끄고 연장 막대를 끼워 주세요. 너무 일찍 끼우면 빛이 멀어져요. (이미 [네]라고 답한 뒤라 높이 조건은 반복하지 않는다, 2026-12-15) | {answered_date}에 레벨 업 스티커 높이까지 자란 걸 확인했어요. | — (질문 `extension_height` 알림: 식물이 레벨 업 스티커 높이까지 자랐는지 아이와 확인해 보세요.) |
| `germination_check` | (기존 `waiting_long` headline) | (기존 `waiting_long` guide) | 심은 지 {d}일이 지났어요. / 최근 사진이 있으면: 심은 지 {d}일이 지났는데, 최근 사진({record_date})에서도 싹이 보이지 않았어요. | (기존 `waiting_long` push) |
| `harvest_check` | (기존 `harvest_check`) | (기존) | 없음 (2026-12-20: 심은 주 수가 guide 첫 문장과 겹쳐 뺐다) | (기존 `harvest_check` push) |
| `observe` | 지금 상태 코드 문구 또는 단계 가이드 | | 없음 | — |

방법(`method`): `weekly_care` = `tank_clean_steps`를 5단계로 줄인 것(물탱크·키트 빼기 → 커버 분리하고 남은 물 버리기 → 흐르는 물로 씻기 → 조립하고 본체에 끝까지 밀어 넣기 → 영양제 A·B 1개씩 + 부표가 커버와 맞을 때까지 물), `thinning` = 재배 `schedule`의 솎아주기 방법, `extension_pole` = `extension_pole_steps`. 출처는 각 사실의 `source_url`.

### 기존 함수·화면과의 관계

- `growth_situation()`(서버)·`situation.ts`(앱)는 지우지 않는다. 가족 활동 추천의 `state_key`, 일기 초안의 `next`, 앱 3단계 대체, 로드맵 예상 수확일이 계속 쓴다
- 가족 활동 추천은 관리 계획을 따른다(아래 "가족 활동 추천" → "관리 계획 연동"). 일기 초안(`graph.py`)은 관리 계획도 지금 상태도 읽지 않는다. 2026-12-16부터 할 일·관리 안내를 일기에 넘기지 않는다("일기 초안 구조")
- `PUSH_SITUATIONS` 상수는 알림 개편을 구현할 때 지운다

## 가족 활동 추천

> **구현 상태 (2026-12-13)**: 구현 완료·서버 배포 완료. `server/agent/activity_graph.py`·`prompts/activity_recommendation.txt`. 아래 입력 사실·상황별 활동 예·역할 나누기를 프롬프트에 넣고, `state_key`가 바뀌면 새 추천을 만든다. 반복 막기는 개편 전 코드(최근 4개 유형 중 하나라도 겹치면 재요청)를 이 문서 기준으로 바꿨다. 활동 유형이 5가지라 최근 4개를 모두 피하면 고를 유형이 하나만 남아 오늘 할 일과 잇기 어렵다. 테스트 `tests/test_activity_recommendations.py`.

`POST /cultivations/{id}/activity-recommendations`(`04-api.md`). 기존 규칙(5일 회차, `state_key`가 바뀌면 새 추천, 아직 없는 싹·잎·꽃을 보게 하는 활동 금지, 수경재배 표현 규칙)에 아래를 더한다.

- **입력 사실**: 단계 이름과 단계 사실, 지금 상태의 `headline`·`guide`·`next`, 가장 최근 저장 기록의 `change.text`, 지난 기록 뒤 일수, 아이 나이, 최근 추천 3개의 `activity_type`·`title`.
- **오늘 할 일과 연결**: 상황이 있으면 활동은 그 할 일에 아이가 손을 보태는 형태로 만든다. 가위·영양제 넣기 같은 작업은 보호자가 하고, 아이는 고르기·찾기·세기·재기·비교하기를 맡는다.

  | 상황 | 활동 예 |
  |---|---|
  | `waiting_early`·`waiting` | 칸마다 들여다보고 먼저 싹이 날 칸 맞혀 보기 |
  | `waiting_long` | 물 높이와 조명이 켜져 있는지 같이 확인하기 (질문: 물이 어디까지 찼는지) |
  | `nutrient_day` | 영양제 A와 B를 찾아 부모님에게 건네기, 부모님이 물탱크에 넣기 (질문: 영양제가 어디 있는지, A·B는 질문에 쓰지 않음. 넣는 순서·무게·생김새는 묻지 않음) |
  | `just_sprouted` | 새싹이 난 칸과 빈 칸 세어 보기 (질문: 몇 칸에 싹이 났는지) |
  | `thinning_check` | 남길 새싹 골라 보기, 나머지는 부모님이 자르기 (질문: 어떤 새싹을 남길지) |
  | `leaf_growing` | 레벨 업 스티커 옆에서 손가락으로 잎 길이 재 보기 (질문: 손가락 몇 개만큼인지) |
  | `harvest_check` | 먼저 딸 잎 골라 보기, 부모님이 자르기 (질문: 어느 잎을 먼저 딸지) |

- **반복 막기**: 최근 추천 3개와 같은 `activity_type`·비슷한 제목은 피하라고 프롬프트에 넣는다. 결과가 바로 앞 추천과 `activity_type`이 같고 상황도 같으면 한 번 다시 요청한다(최대 1회, 다시 겹쳐도 그대로 저장). 2·3번째 추천과 겹치는 것은 다시 요청하지 않는다.
- **문구 규칙** (2026-12-20 사용자 요청, 품질 개선): 제목은 "~하기/~보기"로 끝나는 구체 행동 약 12자. 방법(`description`)은 보호자에게 하는 한 문장(마침표 하나) 50자 이내, 아이는 "아이"로 부르고, 아이가 손가락·자·스티커로 어떻게 참여하는지와 부모님이 하는 일을 쓰고, 어른은 "부모님"으로만 부른다(엄마·아빠·어른·보호자 쓰지 않음, '께서'·'~세요' 높임 없이 "부모님이 확인해요"). 2026-12-21 사용자 요청으로 "보호자"→"부모님"(일기와 같은 말). 규칙을 바꿀 때 `ACTIVITY_COPY_VERSION`을 올려 예전 규칙으로 저장한 추천을 다시 쓰지 않는다(바꾼 뒤 첫 조회에서 재배마다 Gemini 1회). 질문(`child_question`)은 부모가 아이에게 하는 반말 한 문장 약 15~25자("~까?", "~야?", "~것 같아?"), 활동과 같은 대상에 대해 한 가지만 묻고, 예/아니오가 아닌 열린 답(자리·개수·색·모양·비교·짐작·느낌)이 나오게 한다. 존댓말("~요?")·과학 퀴즈·설명서를 봐야 답할 수 있는 질문은 쓰지 않는다. 질문에 "부모님"·"보호자"·"어른"을 쓰지 않는다(말하는 사람이 부모). 제목은 질문이 아닌 행동으로 쓰고, 질문은 지금 눈앞에서 보거나 만질 수 있는 것만 묻는다(무게·냄새·맛 금지). 틔운 미니에는 열 뚜껑이 없으므로(뚜껑·덮개라고 쓰지 않음). 연장 막대는 오늘 할 일에 나오더라도 활동의 어느 칸에도 쓰지 않는다(설치 판단은 오늘 할 일 카드가 맡음) 기기 부품·버튼·단계를 지어내지 않고, 영양제·키트의 색·모양·포장을 묘사하지 않는다. 프롬프트 끝에 각 칸을 규칙에 맞춰 스스로 점검하게 한다. Gemini 표본(청치마상추 8상황 × 2회, 영양제·잎 자람 각 4회 추가)에서 존댓말 질문 0건, 두 가지를 묻는 질문 0건, 뚜껑·무게 질문 0건, 연장 막대 금지를 넣은 뒤 잎 자람·상황 없음 12회에서 연장 막대 언급 0건이었다.
- `childQuestion`은 S7 기록 쓰기에서 "오늘 아이와 나눌 질문"으로 다시 보여 준다(`02-ux.md`). AI는 아이가 한 말을 일기에 자동으로 넣지 않는다.

### 관리 계획 연동 (2026-12-14 개편, 명세 확정·구현 전)

가족 활동 추천과 재배 관리 그래프가 관리 행동을 서로 다르게 말하지 않게 한다. 새 API·새 화면·추가 Gemini 호출은 없다(추천을 만들 때의 기존 호출 하나뿐). 사진 분석 파이프라인(`graph.py`)은 바꾸지 않는다.

1. **관리 기준 = 유효한 관리 계획.** `activity_graph.load_context`는 `care_plans/current`를 읽는다. 유효 조건: 문서가 있고 `plan_date`가 오늘(KST), `source=care_graph`. 활동 그래프는 재배 관리 그래프를 직접 실행하지 않는다(읽기만)
2. **활동 상황(`activity_situation`)** 은 위 "상황별 활동 예" 표의 코드 중 하나 또는 `none`:

   | 계획의 `today` | `activity_situation` |
   |---|---|
   | `weekly_care` (`due`·`overdue`) | `nutrient_day` |
   | `thinning` | `thinning_check` |
   | `extension_pole` | `leaf_growing` |
   | `germination_check` | `waiting_long` |
   | `harvest_check` | `harvest_check` |
   | `observe` | 계획의 `situation`. 단 `nutrient_day`·`thinning_check`면 `none` |
   | 유효한 계획 없음 | `growth_situation()` 결과에 안전 코드 표를 적용: `nutrient_day`·`thinning_check`는 `none`, 나머지는 그대로 |

   `none`이면 관리 행동과 잇지 않고 단계 사실만으로 활동을 만든다(기존 동작)
3. **완료한 관리는 다시 권하지 않는다.** 계획의 `today`에는 완료·미룬 할 일이 없으므로 2의 표만으로 지켜진다. 계획이 없을 때도 관리 행동 상황(`nutrient_day`·`thinning_check`)은 쓰지 않는다. 프롬프트의 `headline`·`guide`·`next`도 `activity_situation`의 상황 문구로 넣는다(`none`이면 비운다)
4. **추천 캐시 갱신.** `state_key = '{display_step}.{activity_situation}.{마지막 기록일|-}.{care_basis}'`. `care_basis`는 유효한 계획이면 `today.task_type`이 `observe`일 때 `observe`, 아니면 `today.task_key`(예: `weekly_care-2026-12-14`, `thinning`), 유효한 계획이 없으면 `fallback`. 따라서 할 일을 완료·미루기·되돌리기해 오늘 할 일이 바뀌거나 주간 관리 회차가 바뀌면 같은 회차 안에서도 새 추천을 만든다. 관찰만 있는 날은 날짜가 바뀌어도 키가 같아 Gemini를 다시 부르지 않는다
5. **호환.** 개편 전 문서의 `state_key`는 새 형식과 달라 배포 뒤 첫 요청에서 한 번 새 추천이 생긴다. 활동 문서·응답 형식은 그대로다
6. **앱.** 홈의 가족 활동 `stateKey`도 같은 규칙으로 만든다(`06-app.md`). 계획 1·2단계를 확인한 뒤(또는 3초 대체 뒤) 추천을 요청해, 계획이 늦게 와서 같은 날 추천이 두 번 생기는 일을 줄인다

## 1차 분석 출력 스키마

```json
{
  "relevant_any": true,
  "growth_stage": "leaf_growth",
  "stage_confidence": 0.82,
  "stage_reason": "본잎이 늘었어요",
  "care_note": null,
  "activities": ["observe", "thinning"],
  "mood": "즐거움, 집중",
  "change": { "kind": "grew", "text": "지난번보다 잎이 넓어졌어요", "confidence": 0.78 },
  "photos": [
    { "index": 0, "relevant": true, "subject": "both", "plant_closeup": false,
      "description": "아이 손이 솎은 싹을 들고 있는 장면" }
  ]
}
```

**`prompts/understand.txt` 원칙**: 사진에 보이는 것만 · 틔운 기기, 씨앗 키트, 식물, 식물을 관찰하는 아이 중 하나라도 있으면 `relevant=true` · 초반 단계는 씨앗 키트나 키트만 보이는 게 정상 · 틔운 미니는 흙을 사용하지 않는 수경재배이므로 흙·배양토·상토라고 표현하지 않고, 재배 구성품은 씨앗 키트 또는 키트라고만 부른다 · 배지·그로단·스펀지·심지·거름망의 명칭과 구조를 언급하지 않는다 · 틔운 조명 때문에 색이 달라 보일 수 있음 · 모르면 확신도를 낮춘다 · 아이가 누구인지 판단하지 않는다.

**`change` 원칙** (같은 `prompts/understand.txt`): 지난 사진과 이번 사진의 **식물만** 비교 · `sprouted`(씨앗 키트만 보임 → 싹) / `more_leaves`(잎이 늘어 보임) / `grew`(잎이 커지거나 키가 큼) / `flowered`(꽃·꽃봉오리) / `similar`(뚜렷한 차이 없음) · 문장은 한 줄 50자 이내, "~어요", 두 사진에서 함께 보이는 근거로 무엇이 어떻게 달라졌는지 구체적으로(예: "빈 칸이던 자리에 떡잎이 올라왔어요") · **정확한 숫자(잎 몇 장, 몇 cm)와 아이 언급 금지**, "몇 칸"·"절반쯤" 같은 대략적 표현은 쓴다 · 각도·거리·조명이 달라 판단이 어려우면 확신도를 낮춘다 · `similar`면 "지난번과 비슷해요. 천천히 자라는 중이에요"처럼 실망스럽지 않게. 비교 사진이 없으면 `change`를 내지 않는다.

**`stage_reason` 원칙** (같은 `prompts/understand.txt`): `growth_stage`를 고른 근거를 사진에 보이는 식물의 특징 1~2가지로 한 줄 · 40자 이내, "~어요" (예: "떡잎 옆으로 톱니 모양 본잎이 올라왔어요") · `harvest_bloom`이면 수확할 만큼 자랐다고 본 근거를 쓴다 · **정확한 숫자와 아이 언급 금지**, 대략적 표현은 쓴다 · 일부 칸만 해당하면 "몇 칸"으로 쓰고 "칸마다"·"모두"로 넓히지 않는다 · 화면에는 "AI 판단 · {stage_reason}"으로 붙어서 나온다. 별도 Gemini 호출 없음.

**사실성 원칙** (`prompts/understand.txt`·`write_draft.txt`, 2026-12-12 측정으로 바꿈): 숫자·길이를 막는 규칙만으로는 지어내기가 줄지 않고 결과만 비었다(`eval/results/2026-12-12-prompt-compare/`). 대신 실제로 나온 오류 유형을 직접 막는다. ① 일부 칸만 보이면 "몇 칸"·"일부"로 쓰고 "칸마다"·"모두"로 넓히지 않는다 ② 영양제·물병·가위·자 같은 물건이 놓여 있는 것만으로 사용했다고 쓰지 않는다. 넣기·붓기·자르기·대기 동작이 보일 때만 행동으로 쓰고, 보이면 빠뜨리지 않는다 ③ 일기의 성장 변화는 `change`·`stage_reason`에 있는 내용만 쓴다 ④ 일기 첫 문장은 식물의 지금 모습, 최근 일기 표현 반복과 상투적 표현("무럭무럭", "설레는 마음" 등) 금지. 확인 방법: `eval/run_demo_sequence.py`로 시연 사진을 돌리고 문장마다 사진과 대조한다. **2026-12-13 추가**: ⑤ 행동마다 주체를 구분한다. 아이 몸에 이어진 손의 동작만 아이 행동이고, 화면 밖 손은 "다른 사람의 손이"로 쓴다. 일기는 주체가 불확실하면 그 동작을 쓰지 않는다 ⑥ 결과물(그릇에 담긴 잎 등)만 보고 앞선 동작(따기·담기)을 추론하지 않는다 ⑦ 활동 코드 뜻을 프롬프트에 둔다(작은 새싹을 자르면 `thinning`). `graph.draft_request`는 기록 단계가 수확이 아닌데 활동에 `harvest_taste`가 있으면 일기 입력에서 뺀다(저장된 분석은 그대로) ⑧ `stage_reason`과 일기에 "수확할 만큼" 같은 수확 시기 판단을 쓰지 않는다. `stage_reason`에는 사람 행동을 쓰지 않는다. 결과: `eval/results/2026-12-13-eval-round2/report.md`.

**`care_note` 원칙** (같은 `prompts/understand.txt`, 예방용 관찰 메모): **식물에 보이는 모습만** 한 줄 · 신호는 `brown_tips`(잎 끝이 갈색) / `yellowing`(잎이 노랗게 보임) / `drooping`(잎·줄기가 처져 보임) / `white_spots`(하얀 솜 같은 것이 보임) 4가지뿐 · 출력은 `{ "sign", "text", "confidence" }` 또는 `null` · **원인 추정, 병 이름, 처방, 숫자, 아이 언급 금지** (예: "잎 끝이 조금 갈색으로 보여요") · **틔운 LED 때문에 보라·분홍빛으로 보이는 색은 신호로 보지 않는다** · 떡잎이 시들어 떨어지는 것처럼 자라면서 생기는 정상 변화는 신호가 아니다 · 조금이라도 애매하면 `null`. 문제없어 보이면 `null`이 정상이다.

**`prompts/write_draft.txt` 원칙**: 장면별 작성 안내에 따른 1~4개의 줄바꿈된 한국어 문장(아래 "장면별 작성", 2026-12-17 Phase 2. 그 전에는 2~3개) · 아이는 `{아이}`로만, 바로 뒤에 문맥에 맞는 조사 가/는/를/와/랑 사용 · 사진 설명, 사실값, 보호자 메모에 없는 사실 금지 · `activities`는 큰 분류이므로 사진 설명에 명시된 행동을 제한하지 않음 · 감정은 `mood` 범위 안에서 · 짧고 따뜻한 육아 일기 · 말투 `parent`(보호자가 쓰는 일기) / `child`(아이가 쓰는 일기) · `kind=free`면 로드맵 언급 없이 사진 속 활동 중심(사실값의 '다음에 올 일'도 쓰지 않음). 생성된 초안이 비어 있거나 `{아이}`를 `call_name`으로 치환한 최종 문장 길이(줄바꿈 포함)가 1,200자를 초과하면 최대 2회 재생성하고, 3회차에도 유효하지 않으면 해당 분석을 `failed`(`AI_ERROR`)로 종료한다.

### 일기 초안 구조 (2026-12-13 개편, 구현 완료·서버 배포 완료)

목표: **부모가 고치지 않고 저장할 만한 초안.** 2026-12-12 시연 12장면(v3)에서 남은 문제는 사진 설명을 옮긴 듯한 2~3번째 문장("{아이}가 식물을 살펴보고 있어요"), 감정 상투어 3건, 누구 손인지 모르는데 아이가 잘랐다고 쓴 1건이었다(`eval/results/2026-12-12-prompt-compare/README.md`).

**코드가 계산해 넘기는 사실값** (기록의 `record_date` 기준, `kind=roadmap`일 때만):

| 사실값 | 계산 | 예 |
|---|---|---|
| 심은 지 며칠째 | `record_date − planted_at + 1`. **심은 날에만 "심은 날"로** (2026-12-18 Phase 4. 그 전에는 처음 달성한 날에도 "N일째"를 넘겨 "심은 지 15일째가 되니"가 반복됐다. 2026-12-16 전에는 매 기록) | 심은 날 |
| 지난 기록 뒤 일수 | **Phase 4부터 넘기지 않는다.** 기록한 간격을 자란 시간으로 써서("3일 만에 싹이 났어요") 날짜 반복과 사실 오류가 됐다. 지난 기록 날짜는 단계 판정(`stage_history`)에만 쓴다 | (없음) |
| 처음 달성한 단계 | `stage_gate`를 통과했고 기준 단계보다 뒤인 단계. 값은 "처음 눈에 띈 것"이다(처음 생긴 날이 아니다, Phase 4. Phase 4.2에서 "기록에 처음 보인"을 바꿈: "기록을 보니"처럼 기록 이야기로 옮겨졌다). 아니면 없음 | 처음 눈에 띈 싹 |
| 지난 기록 모습 | 이 기록보다 **앞선 날**(같은 날 기록은 앞뒤를 알 수 없어 뺀다, Phase 3.1) 믿을 수 있는 식물 모습이 있는 가장 최근 성장 기록(`kind=roadmap`, 삭제 중 제외)의 근거. **Phase 4: 날 수를 붙이지 않고("N일 전 기록:" 없음), 오늘 `stage_reason`이 있고 처음 달성한 단계가 있는 날에만 넘긴다.** 아래 2026-12-16 설명의 "7일 이상 지난 기록"은 Phase 4에서 없앴다. 식물 모습은 재배 기억과 같은 `past_look`으로 고른다(아래 "재배 기억"의 넘기는 값 (1)). 화면용 값이 40자를 넘어 저장되지 않았으면 `analysis.stage_reason`을 쓴다. **오늘 `stage_reason`이 있고(단계를 믿는 날), 처음 달성한 단계가 있거나 그 기록에서 7일 이상 지난 기록에만** (2026-12-16). 오늘 근거가 없으면 견줄 지금 모습이 없어 "더 자라 풍성해졌어요"처럼 변화를 지어냈다. 매 기록에 넘기면 모든 일기가 "지난번엔 ~였는데"로 시작하는 새 반복이 된다. `stage_reason`은 단계를 믿을 때만 저장되므로 사진에서 확인한 사실만 담는다. [다시 쓰기]는 `stage_gate`를 거치지 않지만 Phase 3부터 `load_context`가 저장 기록을 읽어 같은 값을 만든다. 첫 새싹·처음 수확한 날 재배 기억이 있으면 이 값은 넘기지 않는다(아래 "재배 기억") | 키트 구멍이 모두 비어 있어요 |
| 재배 기억 | **Phase 3(2026-12-17), Phase 4에서 줄임(구현·오프라인 검증만)**. 첫 새싹·첫 잎(직전 관찰이 없을 때)·첫 꽃·처음 수확한 날, 그리고 단계를 처음 달성한 날에 자리가 남으면 같은 동작을 한 앞선 기록. "지난 기록 모습"을 포함해 하나까지. "이름표: 내용"을 " / "로 잇는다. 날 수는 넣지 않는다. 이름표에 "기록"을 넣지 않는다(Phase 4.2. 전: "심은 날 기록", "싹을 처음 확인한 기록", "꽃봉오리가 보였던 기록", "처음 남긴 기록", "싹이 나기 전 기록", "앞선 기록에서 아이가 같은 일을 한 날" → 지금: "심은 날", "싹이 처음 보였을 때", "꽃봉오리가 보였을 때", "맨 처음 모습", "싹이 나기 전", "아이가 예전에 같은 일을 한 날"). 자세한 규칙은 아래 "재배 기억" | 심은 날: 씨앗 키트의 구멍이 모두 비어 있어요 |
| 다음에 올 일 | **심은 날 기록(`step=plant`)에만**: 단계 가이드의 다음 항목 이름. 다른 기록은 없음 | 싹 기다리기 단계 |
| 식물 이름 | `plant_name`의 **일기용 이름**(2026-12-17 Phase 2): 괄호 안 색을 앞으로 옮긴다(`메리골드(주황색)` → `주황색 메리골드`, `천수국(혼합색)` → `여러 색 천수국`). 괄호 없는 9종은 그대로. 저장된 `plant_name`·`kit_id`·`understand.txt` 입력은 바꾸지 않는다 | 주황색 메리골드 |

**할 일·관리 안내를 넘기지 않는다** (2026-12-16 팀 QA·시연 사진 점검으로 바꿈)
- 문제: 일기 33개 중 27개가 영양제·솎아주기·수확 예정일 문장으로 끝났다(`research/team-qa-20261216/diary-quality.md`). `nutrient_day`는 경과일 7의 배수라는 달력 값이라 실제 관리 기록과도 어긋났다.
- 같은 단계의 첫 기록에만 넘기도록 줄여 봤지만, 시연 사진 점검에서 남은 안내 문장("다음에는 새싹이 올라오면 솎아주기를 확인해요", "평균 성장기간으로 보면 12월 17일쯤…")도 부모가 지울 문장이었다. 할 일(`headline`)만 넘겨도 "이제 잎이 얼마나 자랐는지 같이 확인해 봐요" 같은 계획 문장을 지어냈다.
- 그래서 지금 상태의 할 일(`headline`)·다음 안내(`next`)는 일기에 넘기지 않는다. 관리 안내는 홈 가이드(S4)가 맡는다. 심은 날 기록만 "싹 기다리기"를 마지막 문장으로 쓴다.
- 결과: `eval/results/2026-12-16-diary-repetition/`

**문장 구조** (2026-12-13. 2026-12-17 Phase 2 브랜치에서 아래 "장면별 작성"으로 바뀜. 각 항목의 사실 규칙은 그대로 쓴다):
1. 그날 사진에서만 보이는 식물 모습 하나. 사실값(며칠째, 처음 달성한 단계, 지난 기록 모습)과 `stage_reason`·사진 설명 안에서만 쓴다. "지난 기록 모습"이 있으면 그때와 지금을 견주어 쓸 수 있다(Phase 4부터 선택, 날 수 없이 한 문장까지. 예: "지난번엔 빈 구멍뿐이었는데, 이제 몇 칸에서 떡잎이 고개를 내밀었어요"). 없으면 "지난번엔", "지난 기록보다"처럼 지난 모습을 쓰지 않는다. "더 커지고 풍성해졌어요"처럼 어느 날에나 맞는 말 대신 `stage_reason`의 구체적인 특징(잎 모양·색, 조명·키트에 견준 높이, 몇 칸)을 쓴다(2026-12-16). 예: "비타민 잎이 조명에 닿을 만큼 올라왔어요." `stage_reason`이 없는 날(단계를 믿지 못한 날)은 자란 정도를 판단할 근거가 없으므로 "자랐어요"·"풍성해졌어요"·"커졌어요" 같은 변화를 쓰지 않고 사진 설명에 보이는 모습만 쓴다(예: "그릇에 비타민 잎이 담겨 있었어요."). 사진 설명에 없는 양("가득", "수북이")도 붙이지 않는다.
2. 사진에 **보이는** 아이의 구체적 행동. 동작이 보일 때만 쓰고, 보이지 않으면 이 문장을 빼고 2줄로 끝낸다. "살펴봤어요"·"바라봤어요"처럼 보기만 한 문장도 뺀다. 손가락으로 가리키기·잎 만지기는 동작이라 쓴다. 사진 설명의 "~고 있어요"를 옮기지 않고 "물을 부었어요"처럼 지나간 일로 쓴다. 사진 설명에 "웃으며"가 있으면(1차 분석이 웃는 표정이 분명할 때만 적는다) 심은 날·단계를 처음 달성한 날에만 "웃으면서"를 붙인다. 다른 날에 붙으면 `check_draft`가 지운다(시연 사진은 거의 다 웃고 있어 매 일기에 붙으면 새 반복이 된다). 아이가 보기만 한 줄(살펴봤어요·바라봤어요만 있고 다른 동작이 없는 줄)도 `check_draft`가 뺀다. 1차 분석의 사진 `subject`가 모두 `plant`(아이가 없음)인데 `{아이}가`·`{아이}는`으로 시작하는 줄이 있으면 `check_draft`가 그 줄을 뺀다(남는 줄이 없으면 다시 쓰기). 사진 설명에 손의 주인이 아이라고 나오지 않으면 아이가 했다고 쓰지 않는다("가위로 새싹을 정리했어요"처럼 주어 없이 쓴다). 아이가 한 말은 AI가 지어내지 않는다(부모가 S7에서 직접 더한다).
3. 다음에 올 일(심은 날만). 사실값의 '다음에 올 일'을 아이와 함께할 계획처럼 쓴다. 예: "이제 싹이 나오기를 같이 기다려 봐요." 사실값에 없으면 이 문장을 빼고, 관리 일정·수확 날짜나 "같이 살펴봐요" 같은 계획 문장을 스스로 덧붙이지 않는다. 그래서 심은 날 뒤 일기는 1~2줄이다.

**날짜** (2026-12-18 Phase 4.2): 날짜와 경과 일수는 앱 화면이 보여 준다. 일기에는 **입력에서 날짜를 빼고**(사실값의 날 수는 심은 날의 "심은 날"뿐, 지난 기록 모습·재배 기억·참고 줄에 날 수·"기록" 이름표 없음), 프롬프트와 작성 안내("쓰지 않을 것"에 모든 날 "날짜와 기간 … 기록 이야기")가 "N일 전·N일 만에·심은 지 N일째"와 "지난 기록과 비교하면·이전 기록에서는"을 쓰지 말라고 한다. 보호자 메모의 날짜·기간은 그대로 쓸 수 있다. **초안의 날짜 말은 코드가 고치거나 지우지 않고, 날짜 말이 있다는 이유로 Gemini를 다시 부르지 않는다.** 남은 후처리는 Phase 2.1부터 있던 둘뿐이다: 심은 날의 "(심은 지) 0일째·1일째(예요)" → "심은 날(이에요)"(뒤에 말이 붙으면 그대로), 그 밖의 "0일째"(있을 수 없는 날)가 든 줄 빼기. Phase 4의 "N일 전 → 지난번" 바꾸기·간격 지우기·며칠째 다시 쓰기와 Phase 4.1의 날짜 확인(`_normalize_dates`: 재배 일차·기록 간격 계산, 일이 일어난 때를 단정하는 부사어 지우기)은 없앴다. 앞의 것은 "3일 동안의 변화가 보여요" → "의 변화가 보여요"처럼 문장을 깼고, 뒤의 것은 반례마다 규칙이 늘었다(근거: `research/diary-v2/11-prompt-first-dates.md`). 날짜가 실제로 줄어드는지는 실제 생성으로만 확인할 수 있다

**며칠째 검사** (Phase 4 기록, Phase 4.1에서 없앰. 아래는 기록으로만 둔다) (`check_draft`): 사실값에 며칠째가 없는데(Phase 4부터 심은 날이 아닌 모든 날) 초안에 "심은 지"나 "N일째"가 있으면 다시 쓰게 한다. Phase 4: 쉼표 없이 이어지는 첫머리("○○을 심은 지 N일째가 되니 / 되는 / 가 된 / 인 오늘", "심은 지 N일째 되는 날 …")도 다시 쓰지 않고 지우고, 날 수만 말하는 줄("오늘은 ○○을 심은 지 N일째 되는 날이에요.")은 그 줄을 뺀다(다른 줄이 있을 때). 모델이 지난 기록 뒤 일수를 "심은 지 3일 만에"로 바꾸거나 "심은 지 5일째"(실제 6일째)처럼 날을 지어냈다. "○○을 심은 지 5일 만인데,"처럼 쉼표로 끝나는 첫머리 절은 다시 쓰지 않고 바로 지운다. 쉼표가 없으면 어디까지 지울지 알 수 없어 다시 쓰게 하고, 세 번째에도 남으면 그 줄을 뺀다.

**겹치지 않게 넘기는 참고** (`draft_request`, 2026-12-16): 지난 일기 본문은 예전 이름이 섞일 수 있어 넘기지 않는다. 대신 "지난 기록 모습"을 사실값으로 넘기지 않는 날에는 같은 값을 "최근 식물 모습: …"(Phase 4.2 전: "지난 기록의 식물 모습: …")으로 `recent_diaries`에 넣어, 그 특징을 다시 쓰지 말고 사진 설명의 다른 특징을 고르게 한다(Phase 4: 프롬프트에 "견주는 근거가 아님"을 적었다). 또 **수확 단계의 보통 날**(처음 수확한 날이 아닌 날)에는 `stage_reason`을 초안에 넘기지 않는다. 수확 뒤에는 식물 크기가 거의 그대로라 근거가 매번 "키트를 덮을 만큼 풍성"이 되어 첫 줄이 앞 일기와 같았다(시연 장면 11·12, 5회 중 4~5회). 이날 첫 줄은 사진 설명(수확·맛보기 장면)으로 쓴다. 이날은 "지난 기록 모습"도 넘기지 않는다(견줄 지금 모습이 없다). 처음 수확한 날인지는 첫 초안은 단계 판단으로, [다시 쓰기]는 기록의 `stage_source="ai"`이고 `step_done_at.harvest`가 없거나 이 기록보다 뒤면 처음 수확한 날로 본다. [다시 쓰기]는 저장 전 기록에만 되므로 이 기록은 아직 달성일에 들어가 있지 않다.

**근거 없는 성장 검사** (`check_draft`): 초안에 넘긴 `stage_reason`이 없는 날 초안에 "자랐"·"더 자라"·"풍성해"·"무성해"·"커졌" 같은 표현이 있으면 다시 쓰게 하고, 세 번째에도 남으면 그 줄을 뺀다. 사진 설명에 그런 표현이 있으면 근거가 있는 것으로 보고 검사하지 않는다. 시연 장면 12(맛보기)는 AI가 단계를 잎 자람으로 봐서 근거가 빠졌고, 5회 중 3회 "3일 만에 더 자라 풍성해졌어요"·"그릇에 가득 담길 만큼 자랐어요"를 지어냈다(2026-12-16).

### 장면별 작성 (2026-12-17 Phase 2, 구현 완료·서버 미배포·실제 Gemini 평가 전)

문제(held-out 100편, 333506a): 평균 1.64문장, 한 문장 44%, 평균 약 56자, 90~130자 2%, 문장 끝 37%가 "~있어요", 재작성 16%, 등록 이름 "메리골드(주황색)" 31편, "심은 지 0일째" 3편(`research/diary-v2/00-audit-and-plan.md`, `02-draft-quality.md`).

**작성 안내** (`graph.draft_guide`, 프롬프트 `{guide}`): 새 필드·상태 없이 이미 있는 값(단계, 사실값, 활동 코드, 사진 `subject`·설명, 보호자 메모)으로 코드가 장면을 고르고 시작 칸·문장 수·쓸 수 있는 근거·쓰지 않을 것을 넘긴다. 저장하지 않는다.

| 장면 | 고르는 조건(위에서부터) | 시작 칸 | 문장 수 목표 |
|---|---|---|---|
| E 수확 회상형 | 수확 단계에서 오늘 사진에 수확·맛보기 근거(`harvest_taste`, 따기·맛보기·자르기 절. 솎아주기 제외)가 있음. 꽃 키트는 맛보기가 있을 때만. **Phase 4: 수확 단계를 처음 달성했어도 수확 근거가 없으면(초록 열매) E가 아니다** | 수확·맛본 순간 | **V2.1: 처음 수확 4, 그 밖 3** (V2와 같음. Phase 4~4.2: 3~4, 2~3). V2.1은 조건이 수확 근거(`harvest_done` = `_harvest_evidence`, 꽃 키트 제외)뿐이라 **꽃 키트는 맛보기(`harvest_taste`)가 있어도 E가 아니다**(아래 장면으로 감. 꽃이 아닌 키트의 `harvest_taste`는 전처럼 E) |
| (심은 날) D/B/A | 사실값 "심은 날" | 다른 사람 행동이 있으면 D, 아이 행동이 있으면 B, 아니면 A | **V2.1: 3~4** (Phase 4~4.2: 2~3) |
| (처음 달성) B/A | 처음 달성한 단계가 있음(첫 새싹·첫 잎 자람·꽃 키트의 첫 꽃 같은 주요 성장 단계) | 아이 행동이 있으면 B, 아니면 A | **V2.1: 3~4** (Phase 4~4.2: 2~3) |
| D 가족 활동형 | 사진 설명에 아이와 다른 사람(어른·화면 밖 손)의 행동이 함께 있음 | 누가 무엇을 했는지 | **V2.1: 3~4** (Phase 4~4.2: 2~3) |
| B 아이 중심형 | 사진 설명에서 주어가 아이인 동작이 있음 | 아이 행동 | **V2.1: 3~4** (Phase 4~4.2: 2~3) |
| ~~C 식물 비교형~~ | **Phase 4에서 없앴다.** 비교로 시작하는 일기가 "N일 전에는 ~"의 반복이 됐다. 지난 기록은 아래 선택 칸으로만 쓴다 | | |
| A 성장 발견형 | 나머지(식물 단독 사진, 아이가 보기만 한 사진, 변화가 적은 날) | 눈에 띄는 식물 모습 | **V2.1: 2, 선택 칸(지난 기록)이 있으면 2~3** (Phase 4~4.2: 1~2) |

- 근거 칸을 세어 **문장 수는 칸 수를 넘지 않는다**(칸 목록은 아래 "문체·사실성"의 정보 칸, Phase 4에서 바꿈). Phase 4: 지난 기록 칸은 선택 칸이라 최소 문장 수에 세지 않고 상한에만 하나 더한다. 길이: **V2.1은 최소 문장 수가 3 이상인 장면에 "90~130자 안팎(근거가 모자라면 더 짧게)"**, 그 밖은 "근거만큼 짧게(길이를 채우려고 늘이지 않음)"(Phase 4~4.2는 모든 장면이 "근거만큼 짧게"). 칸 수 제한은 그대로라 근거가 적으면 문장 수가 줄어든다. 앱·API 저장 길이 제한(1,200자)은 그대로다. 길이를 채우려고 지어내거나 같은 뜻을 되풀이하지 않는다.
- **분량 정책** (2026-12-18 **V2.1 최종 후보**): V2 분량으로 되돌렸다(위 표). 비교(선택 칸)는 최소 문장 수에 세지 않는다. 아래 Phase 4 정책은 기록으로 남긴다. (2026-12-18 Phase 4): 보통 2~3문장, 단순한 장면 1~2문장, 처음 수확 같은 특별한 장면 3~4문장. 근거가 적으면 더 짧게. 아래 Phase 2.1 정책은 기록으로 남긴다. (2026-12-17 Phase 2.1): 장면별 목표는 아이 활동 3~4, 첫 재배·주요 성장 단계 3~4, 식물 단독이어도 비교 근거가 뚜렷하면 3, 식물 단독에 근거가 적으면 1~2, 첫 수확은 근거가 충분할 때 4다. **전체 평균 3문장은 도전 목표**이고 코드 검사나 배포 차단 조건으로 쓰지 않는다(held-out 100장면의 장면별 목표 평균은 하한 2.55·상한 2.98). 평균을 올리려고 프롬프트를 바꾸지 않는다.
- 사진 설명의 주어는 절마다 찾는다("다른 사람의 손이 …고 아이가 …"). 다른 사람이 한 동작은 아이 행동으로 세지 않는다.
- 날짜·지난 기록으로 시작하지 않는다(Phase 4). 문장 끝이 모두 "~있어요"가 되지 않게 한다.
- 아이 시점(`tone=child`)은 아이를 "나는/내가"로 쓴다. `check_draft`는 "내가·제가·저는"과 대명사 "나는"을 아이가 주어인 말로 본다(문장 어디에 있어도, 2026-12-17 Phase 2.1). "잎이 나는 모습"·"새싹이 나는 중"처럼 앞이 식물 주어·"새로" 등이거나 뒤가 "모습·중·곳·것" 등인 "나는"은 동사 "나다"로 보고 건너뛴다. 문법상 가리지 못하는 경우는 `research/diary-v2/02-draft-quality.md` 13절.

**오류 세 종류** (`check_draft`):

| 종류 | 처리 | 예 |
|---|---|---|
| 1. 코드로 고치는 단순 오류 | 바로 고친다(다시 생성 안 함) | 한 문장을 여러 줄로 쪼갬 → 잇기, 등록 이름 → 일기용 이름(+조사), 심은 날의 "심은 지 0일째·1일째" → "심은 날", 날 수 세 종류를 따로 고침(2026-12-17 Phase 2.1): 재배 일차 "N일째" → 사실값 "심은 지 며칠째", 재배 경과일 "심은 지 N일 만·이 지나" → 일차−1(일차와 같으면 그대로), 이전 기록 경과일은 Phase 4부터 아래 "기록 간격"으로 다룬다. 공백·띄어쓰기("심은 지  13일", "심은지")가 달라도 같은 종류로 본다. **Phase 4.2 날짜**(위 "날짜"): 날짜·기간은 고치지 않는다. 심은 날의 "0일째·1일째" → "심은 날", 그 밖의 "0일째" 줄 빼기만 남겼다(Phase 4·4.1의 날짜 보정·삭제는 없앰). **Phase 4.2 '처음'**: 부사 "처음(으로)"·관형사 "첫"(첫 번째 제외)은 그 문장이 오늘 근거가 있는 처음 일을 말할 때만 둔다. 근거와 낱말은 표 하나(`FIRST_TOPICS`)로 정한다: 처음 달성한 단계의 값(싹·잎·꽃봉오리·핀 꽃·수확, 수확 근거 없는 수확 단계는 열매만), 처음 수확한 날(수확·따기·맛보기), 첫 꽃 날(꽃봉오리가 아닌 꽃), 심은 날(심기·씨앗). 아니면 그 낱말만 지운다. 보호자 메모에 '처음·첫'이 있으면 둔다. Phase 4.1은 심은 날의 모든 '처음'과 수확 근거 없는 수확 단계의 "처음으로 맛봤어요"를 남겼다 |
| 2. 그 문장만 빼는 오류 | 그 줄만 뺀다 | 사진에 아이가 없는데 아이가 주어인 줄, 아이가 보기만 한 줄(가리키기·만지기·향 맡기·돋보기·자 대기·그림 그리기 같은 동작이 있으면 남긴다), 고칠 수 없는 "0일째", 조건이 맞지 않는 문맥 제한 표현, 보통 날의 "웃으며", 마지막 시도의 금지 표현·근거 없는 성장 줄 |
| 3. 다시 생성하는 중대 오류 | 최대 2회 다시 생성(정책 그대로) | 빈 초안, 1,200자 초과, 남는 줄의 금지 표현, 근거 없는 성장·변화(사진 설명에도 없음), ~~지울 수 없는 "심은 지"~~(Phase 4.1에서 없앰. Phase 4.2부터 날짜 말은 고치지도 않는다), 아이 줄만 있어 비게 된 초안, "0일째" 줄만 있어 비게 된 초안(2026-12-17 Phase 2.1. 자유 기록 포함, 마지막 시도에도 비면 `AI_ERROR`) |

분량이 적다는 이유로는 다시 생성하지 않는다. 기본 Gemini 호출은 1회 그대로다. "자라 있어요"처럼 지금 모습을 말하는 상태 표현은 성장 주장으로 보지 않는다. 사진 분류가 모두 `plant`여도 설명에 아이가 적혀 있으면(분류와 설명이 어긋남) 아이 줄을 지우지 않는다.

**문맥 제한 표현** (`draft_banned_phrases.json`의 `context_limited`, 그 줄만 뺌): "기다려 봐요"는 사실값에 다음에 올 일이 있을 때만, "소중한 추억"·"행복한 시간"·"앞으로가 기대"는 심은 날·처음 달성한 날에만, "신기해"는 아이 표정 `surprise`나 설명에 놀람이 있을 때만. 이런 표현은 한 초안에 한 번까지. "무럭무럭"은 금지 표현 그대로 두고, "풍성해졌어요"는 근거 없는 성장 검사가 맡는다.

### 문체·사실성 (2026-12-17 Phase 2.3, 구현 완료·서버 미배포·실제 Gemini 평가 전)

Phase 2.2 파일럿(12장면, `research/diary-v2/03-pilot-evaluation.md`)에서 분량은 늘었지만 지어낸 내용, 같은 뜻 반복, 앱 단계 이름 노출, `{아이}` 대신 "아이가", 사진 설명체가 남았다. 평균 문장 수는 더 늘리지 않는다. 자세한 근거는 `research/diary-v2/04-style-grounding.md`.

- **정보 칸** (`draft_guide`, Phase 4 순서): 아이 행동(최대 2), 다른 사람 행동, 오늘 식물 모습(stage_reason·사진 설명을 합쳐 **한 칸**, 처음 달성한 날이면 그 모습), 맛보기, 보호자 메모, 심은 날, 다음에 올 일, **선택: 지난 기록 하나**(지난 기록 모습·재배 기억·change 중 하나, 날 수 없이 한 문장까지). 문장 수는 칸 수를 넘지 않고, 칸이 하나면 **1문장**. **"꼭 쓸 것"은 Phase 4에서 없앴고, V2.1에서 처음 달성한 날에만 한 줄로 되살렸다**: "오늘 눈에 띈 모습이나 경험({처음 달성한 단계}). 시점은 단정하지 않습니다." 날 수·지난 기록·재배 기억은 꼭 쓸 것에 넣지 않는다(Phase 4 전: 달라진 점·재배 기억·처음 보인 모습을 꼭 쓰게 함). 같은 날 정보 칸에 "처음 눈에 띈 모습이나 경험({값}). 오늘 모습과 겹치면 한 문장에 합칩니다."가 더해진다. 안내 키는 장면·쓰는 순서·문장 수·길이·(처음 달성한 날만) 꼭 쓸 것·쓸 수 있는 정보·쓰지 않을 것이다
- **단계 표현**: 사실값의 키 이름은 그대로, 값만 일기에 쓸 말로 넘긴다. 다음에 올 일 "싹이 트기를 기다리기"(전: "싹 기다리기 단계"), 처음 달성한 단계 "처음 눈에 띈 싹"·"처음 눈에 띈 자란 잎"·수확 단계는 오늘 수확 근거가 있으면 "처음 사진에 남긴 수확", 없으면 "처음 눈에 띈 지금 모습(수확한 일은 아님)"(Phase 4.2. Phase 4는 "기록에 처음 보인 …"·"기록에 처음 남은 수확". Phase 4 전: 전: "싹이 처음 보인 날"·"잎이 자라는 모습을 처음 확인한 날"·"수확 시기를 처음 맞은 날". "~날" 값이 "처음 확인한 날이에요"로 그대로 옮겨졌다), 프롬프트 `{step}`은 "잎이 자라는 시기" 같은 재배 시기(참고용). **꽃 키트**의 harvest는 "꽃봉오리나 꽃이 보이는 시기", 처음 달성한 날은 근거에 따라 "처음 눈에 띈 꽃봉오리"/"처음 눈에 띈 핀 꽃"(Phase 4, 값은 Phase 4.2). 저장 값(`step`·`current_step`·`step_done_at`), 앱 화면의 단계 이름(`STEP_TITLES`), 단계 판정은 바꾸지 않는다
- **꽃이 핀 날의 change**: 꽃 키트 수확 단계의 보통 날에도 `change.kind=flowered`는 일기에 넘긴다(그 밖의 성장 변화는 지금처럼 넘기지 않음)
- 오류 세 종류에 더한 것:

| 종류 | 더한 것 |
|---|---|
| 1. 코드로 고침 | 보호자 시점의 낱말 첫머리 "아이+조사" → `{아이}`+조사("다른·옆집·친구·어린 아이", "아이들", "어린아이"는 그대로, 아이 시점은 바꾸지 않음) · `{아이}` 뒤 받침 있는 조사(은·을·과·이랑, "이가") → 받침 없는 조사(`call_name`은 받침 없는 호칭) · "다른 사람(의 손)이" → "누군가" · 사진 설명·메모에 없는 태도 부사(조심스럽게·열심히·신나게·즐겁게·행복하게 등) 지우기. 금지 표현에 든 말("정성껏")은 지우지 않고 지금처럼 다시 생성 |
| 2. 그 줄만 뺌 (금지 표현 검사 뒤) | 앱 단계 이름이 드러난 줄("○○ 단계", "단계에 도달·들어서·넘어가"), 꽃 키트에서 "수확"이 든 줄(설명·메모에 없을 때), 보호자 메모에 없는 보호자 감정(대견·기특·흐뭇·행복해요 등), 띄어쓰기·문장부호만 다른 같은 줄과 다른 줄에 그대로 들어 있는 8자 이상 줄. 모든 줄이 빠지면 원문을 둔다 |
| 3. 다시 생성 (최대 2회 정책 그대로, 이유 코드 `unsupported_detail`) | 사진 설명·단계 근거·change·메모에 없는 행동(물 주기·붓기: 초안은 "물을 … 줬·부었·뿌렸·채웠"과 "부었"만 보고, 물뿌리개·물통 같은 도구나 "주려고"는 근거로 치지 않음, 먹기·맛보기, 자르기·따기, 향 맡기, 가져오기), 자세(앉아), 장소(식탁·거실 등), 가족 호칭(엄마·아빠 등), 꽃이 피었다는 말(근거에 개화가 없을 때), "첫 꽃"(change `flowered`나 처음 확인한 개화가 없을 때). 근거가 "~(으)려"로만 있으면 하려는 모습이라고 알려 준다(먹으려 한다 ≠ 먹었다). 사진 설명이 하나도 없으면 판단하지 않는다. 마지막 시도에는 그 줄을 빼고, 모두 빠지면 "오늘도 {식물 이름}의 모습을 사진에 담았어요." |

- 아이가 보기만 한 줄에 "관찰했어요"를 더했다(다른 동작이 있으면 남김)
- 같은 뜻을 다른 말로 되풀이한 문장, 사진 설명체("~하는 상태예요"), 근거끼리 다른 수량("여러 구멍"/"구멍마다")은 코드로 가리지 않고 프롬프트가 맡는다. 낱말 유사도로 다른 뜻의 문장을 지우지 않는다

### 재배 기억 (2026-12-17 Phase 3, 구현·오프라인 검증만·실제 Gemini 평가 전)

Phase 2.4 실제 비교(`research/diary-v2/05-pilot-evaluation-v2.md`)에서 V2를 기준으로 채택했고, 남은 과제는 사진 설명체와 과거 기록 활용 부족이었다. 자세한 근거와 장면별 결과는 `research/diary-v2/06-cultivation-memory.md`.

- **어디서 읽나**: `stage_gate`가 이미 읽은 같은 재배의 `saved` 기록(`memory_candidates`)을 다시 쓴다. 보통 분석의 Firestore 조회는 늘지 않는다. [다시 쓰기]만 `load_context`에서 같은 조회를 한 번 한다. 상태 `memory_records`는 저장하지 않는다(다시 쓰기 조회가 실패하면 `None`=모름, 위 `redraft` 행)
- **후보**: 같은 `cultivation_id`, `status=saved`, `delete_pending`이 아님, `kind=roadmap`, **이 기록보다 앞선 날**(같은 날 기록은 앞뒤를 알 수 없어 뺀다), 단계 값이 있는 기록
- **넘기는 값 두 가지뿐**: (1) 단계를 믿은 기록의 식물 모습 한 줄(`past_look`: `stage_reason`, 없으면 `analysis.stage_reason`). 믿는 기록은 `stage_source=ai`, 심은 날(`date`+`plant`), 보호자가 고른 단계가 AI가 본 단계와 같은 기록(`parent`), 단계 출처가 없는 예전 기록은 화면용 값이 있을 때만. 사람(아이·손·어른·엄마·아빠·보호자·가족·사람)·이름 자리표시(`{`)·경로가 나오는 줄은 쓰지 않는다. "지난 기록 모습"과 "최근 식물 모습"(Phase 4.2 전 이름: "지난 기록의 식물 모습") 참고 줄도 같은 함수로 고른다(Phase 3.1에서 통일). 프롬프트에 넣기 직전에 등록된 이름·호칭(`child_name`·`call_name`)이 있는지 한 번 더 보고, 있으면 가리지 않고 그 줄을 뺀다. (2) 사진 설명에서 아이 혼자 주어인 **끝낸** 동작을 고정 문구로 바꾼 것(씨앗 키트 넣기·씨앗 심기·물 주기·자로 재기·돋보기·그림·향 맡기·맛보기). 물건을 들고 있다는 말("돋보기를 들고", "자를 들고")은 동작이 아니다. 자로 재기는 재는 말("재", "측정")이, 돋보기는 보는 말("보", "살펴", "관찰")이 있어야 하고, 도구로 가리키기만 한 절("자로 잎을 가리키고")은 동작이 아니다(Phase 3.2). 고정 문구에는 설명에 나온 도구와 대상만 넣는다("잎의 길이를 재고"는 "길이를 재 봤어요", 자가 없으면 자를 넣지 않고 높이로 바꾸지 않음). "자를 대고·이용해", "돋보기를 대고"처럼 도구만 말하는 절은 같은 아이의 바로 다음 절과 이어 본다. 부정·미완료·하려는 모습·바람·준비("않", "~려고", "~고 싶어", "~기 전")가 있는 절, 다른 사람의 동작을 보는 절("~하는 모습을 보고"), 다른 사람이 함께 나오는 절은 넣지 않는다("아직"만으로는 빼지 않는다. "아직 작은 잎"처럼 모습을 말할 때도 쓰여서다). 근거가 모자라면 기억을 빼는 쪽을 고른다(Phase 3.1). 처음 수확한 날·앞선 수확 기록은 오늘과 지난 기록 모두 같은 기준으로 (a) 활동 코드 `harvest_taste`, (b) 따기·맛보기·수확을 **한** 절("따서", "맛보", "수확한"), (c) 자르기 절("자른", "자르고", "잘린") 중 하나가 있을 때만 근거로 본다. (c)는 솎아주기가 아닐 때만이다: 활동 코드 `thinning`이 있거나 자르는 대상이 싹·새싹·떡잎·어린 잎이면 수확이 아니다(`understand.txt`의 솎아주기 정의와 같음, Phase 3.2). "수확할 만큼", "먹음직", "아직 수확하지 않았어요"는 근거가 아니다. 꽃봉오리·핀 꽃 근거(꽃 키트의 기억, "꽃이 핀 모습을 처음 확인한 날", `check_draft`의 "꽃이 피었다" 근거 확인)도 부정 절("아직 피지 않았어요", "피어 있지 않아요")은 빼고 본다. "~지만", "~는데"는 이 부정 판단에서만 절을 나누는 자리로 본다("꽃봉오리가 맺혔지만 아직 피지 않았어요"는 꽃봉오리 근거가 남음, Phase 3.2). **핀 꽃 근거는 Phase 4.1부터 한 함수(`_bloom_seen`)로 본다**: 기억의 핀 꽃·첫 꽃 날, 처음 달성한 단계 이름("핀 꽃"/"꽃봉오리"), 안내의 "꽃이 피었다는 말 금지", `check_draft`의 근거 확인이 모두 같은 판단을 쓴다. 근거로 보는 말: 피었·폈·피어 있·피어났·피운·피웠·피기 시작했·핀(뒤가 띄어쓰기·끝)·개화했·꽃잎이 펼쳐져·벌어져·열려(Phase 4.2: 낱말 첫머리나 "꽃" 바로 뒤에서만 본다. "살폈어요"·"살피었다"의 "폈·피었"을 핀 꽃으로 봤다). 근거가 아닌 말: 꽃봉오리만, 아직 피지 않았어요(부정), 곧 피어날 것 같아요·개화 직전·피기를 기다려요(앞으로의 일·짐작), 활짝 웃고 있어요(사람 표정). 확실하지 않으면 핀 꽃으로 보지 않는다. 근거 글은 초안에 실제로 보내는 분석(`_writer_analysis`, 첫 초안과 [다시 쓰기]가 같은 함수)·change·메모다. 초안에 보내지 않는 `stage_reason`의 "꽃"은 근거로 쓰지 않는다. 지난 기록의 꽃봉오리만으로 오늘 핀 꽃을 허용하지 않고, 언제 피었는지(날 수)는 쓰지 않는다(Phase 4는 "피운 상태" 분석에 기억은 꽃봉오리, 안내는 "핀 꽃 금지"를 함께 넣었다). 지난 일기 글(`draft_text`·`final_text`), 사진 설명 원문, 사진 경로는 넘기지 않는다
- **고르는 규칙** (`cultivation_memory`, "지난 기록 모습" 포함 **하나까지**(Phase 4, `MEMORY_MAX=1`. 전: 최대 2개, 처음 수확한 날 3개), 같은 날 기록은 하나로):

| 그날 | 쓰는 기억 |
|---|---|
| 심은 날·자유 기록 | 없음 |
| 첫 새싹(처음 달성 `sprout`) | 싹이 나기 전 가장 이른 기록의 모습. 그 기록이 심은 날이면 "심은 날", 심은 날보다 늦으면 "맨 처음 모습"(심은 날로 부르지 않음, 이름표는 Phase 4.2). 이날은 "지난 기록 모습"을 넘기지 않는다(같은 '비어 있음'을 두 번 넘기지 않음) |
| 첫 잎(처음 달성 `leaf`) | "지난 기록 모습"(직전 관찰). 그것이 없을 때만 싹을 처음 확인한 기록(가장 이른 `sprout` 기록, 단계를 믿은 경우만) |
| 꽃 키트 | 오늘 꽃이 피어 있고 앞선 기록에 핀 꽃이 없으면 꽃봉오리가 보였던 가장 최근 기록. 꽃봉오리 날은 "지난 기록 모습"으로 충분하다. 핀 날짜는 넘기지 않는다 |
| 처음 수확한 날(꽃이 아닌 키트) | 수확 단계이고 오늘 사진에 수확·맛보기 근거(`harvest_taste` 또는 자르기·따기·잘린 잎·맛보기 설명)가 있고 앞선 수확 기록이 없을 때. 가장 이른 기록 모습(오늘 아이가 사진에 있고 그날 아이가 한 일이 있으면 함께), 그것이 없을 때만 싹을 처음 확인한 기록. 이날은 "지난 기록 모습"을 넘기지 않는다(Phase 4) |
| 가족 활동 | **Phase 4: 단계를 처음 달성했거나 처음 수확한 날(의미 있는 변화가 있는 날)에 자리가 남을 때만**, 오늘 아이가 한 동작과 같은 동작을 한 가장 최근 기록 하나. 물 주기·자로 재기 같은 반복 활동만으로는 잇지 않는다(전: 같은 동작이 있으면 늘 넘김). 오늘 사진에 아이가 없으면 과거 행동은 넘기지 않는다. 그 기록이 "지난 기록 모습"과 같은 기록이라는 이유로 빼지 않는다(Phase 3.2) |
| 그 밖의 날(보통 관찰·관리·맛보기) | 잇지 않는다 |

- **사실값과 안내**: 사실값 "재배 기억"(위 표). `draft_guide`는 재배 기억을 선택 칸("선택: 지난 모습 하나…")에만 넣고(Phase 4. 전: 정보 칸 최대 2칸과 "꼭 쓸 것"), 지난 기록과의 비교를 막지 않는다. 쓰지 않았다고 다시 쓰게 하지 않는다. 재배 기억이 있는 날은 "지난 기록의 식물 모습" 참고 줄을 넣지 않는다
- **검사**: 사진 설명에 없는 행동(유형 3)은 지금처럼 오늘 근거로 본다. 줄에 때를 밝히는 말("심은 날", "그날", "지난", "전에", "처음" 등)이 있을 때만 재배 기억도 근거로 본다. 과거 행동을 오늘 한 일처럼 쓴 줄은 다시 쓰게 된다
- **문체(프롬프트)**: 사람의 동작은 보호자가 돌아보는 과거형("재 봤어요", "가리켰어요"), "~고 있어요"는 식물의 지금 모습에만. "먹으려 한다"는 "먹으려고 숟가락을 들었어요"까지만(든 근거가 있을 때). 손만 보이면 "누군가의 손"으로 옮기지 않고 주어 없이 따로 쓰거나 뺀다(안내 칸 문구도 바꿈. 코드의 "다른 사람(의 손)이"→"누군가" 정규화는 마지막 안전장치로 그대로). "처음 달성한 단계" 값은 그대로 옮기지 않는다. "씨앗 키트가 놓여 있다"를 씨앗이 보인다로 바꾸지 않는다
- 단계 판정(`stage_gate`·`stage_history`·`_max_stage_jump`), 저장 필드, 앨범 그래프, `understand.txt`는 바꾸지 않았다

### 경험 중심 일기 (2026-12-18 Phase 4 → 4.2 → V2.1 최종 후보, 독립 블라인드 평가 전)

목표: 오늘 아이와 식물을 키우며 함께한 순간을 보호자가 자연스럽게 적은 짧은 일기. V2·P3.2 실제 결과에서 "N일 전에는", "심은 지 N일째가 되니", "지난 기록과 달리", "처음 확인한 날이에요"가 반복돼 AI 보고서처럼 읽혔다. 원인은 코드가 날 수·비교·꼭 쓸 것을 넘기고 프롬프트가 잇기를 시킨 것이다. 앱에는 "그때와 지금" 비교가 따로 있다. 자세한 근거는 `research/diary-v2/09-experience-first-diary.md`.

- **우선순위**(프롬프트·정보 칸 순서): 오늘 사진 속 아이의 구체적 행동 → 오늘 식물의 눈에 띄는 모습 → 오늘 실제로 본 특별한 경험 → (필요할 때만) 지난 기록 하나 → (심은 날만) 날짜. 모두 쓰게 하지 않는다
- **과거 기록은 선택 참고**: 한 일기에 하나까지, 날 수 없이. 날짜 비교가 기본값이 아니다. 비교가 없다고 다시 쓰게 하지 않는다. 근거가 약하면 넘기지 않는다
- **장면별**: 씨앗 심기 생략 · 물/영양제/돋보기/자 측정/일반 관찰 생략 · 반복 가족 활동은 의미 있는 변화가 있는 날만 · 첫 새싹·눈에 띄는 성장 변화(처음 달성한 날)·꽃봉오리 선택 · 첫 개화는 꽃봉오리 기록이 있을 때 선택 · 첫 수확은 이른 기록이 있을 때 선택 · 맛보기 생략 · 자유 기록은 오늘 사진·사실만
- **날짜**: 사실값의 날 수는 "심은 날"뿐이다. 기록 간격은 자란 시간이 아니다("7일 만에 꽃이 피었어요" ✗, "지난번에 보았던 꽃봉오리가 오늘은 분홍색 꽃으로 피어 있네요" ○). '처음'은 기록 근거(처음 달성한 단계·처음 수확·첫 꽃·심은 날·메모)가 있을 때 그 일에만(Phase 4.2, 위 유형 1)
- **수확 단계 ≠ 수확한 일**: 수확 근거(`_harvest_evidence`)가 없는 수확 단계 날은 E가 아니고, 안내 "쓰지 않을 것"에 수확했다·땄다·맛봤다는 말과 수확 권유를 넣고, `check_draft`가 "수확"이 든 줄을 뺀다(유형 2, 메모에 "수확"이 있으면 둠, 꽃 키트는 전과 같음)
- **분량·길이**: 위 장면 표(V2.1부터 V2 분량). 저장 길이 제한(1,200자) 그대로
- **바꾸지 않은 것**: 단계 판정, `understand.txt`, 1차 분석, 저장 필드·상태·API, 앱·앨범, 다시 쓰기 상한(3회), Gemini 호출 수, Firestore 조회 수, 과거 글 개인정보 필터(`past_look`·`_safe_past_text`), 삭제 중·같은 날·다른 재배 기록 제외, 보호자가 고친 단계 기준, 부정·미완료·준비·바람 구분, 도구를 든 것과 쓴 것, 다른 사람과 아이 구분, 솎아주기와 수확, 꽃봉오리와 개화, 첫 초안과 [다시 쓰기]의 같은 근거
- **프롬프트**: `write_draft.txt` 3,587자 → 3,163자. "꼭 쓸 것", "재배 기억을 한 문장으로 잇습니다", "지난 기록 뒤 일수"·"며칠째" 규칙을 빼고 우선순위·선택 참고·날짜 규칙을 넣었다. Phase 4.1: 3,207자. 예시를 "꽃봉오리였던 자리에 분홍색 꽃이 피어 있네요"로 바꾸고 "\"지난번\"을 매번 붙이지 마세요", "핀 꽃이 있을 때만 지금 모습으로 쓰고 언제 피었는지는 쓰지 마세요"를 넣었다. Phase 4.2: 3,222자. "매번 성장 변화나 지난 모습과의 비교를 넣지 않아도 됩니다", "날짜와 경과 기간은 앱이 따로 보여 줍니다", "'지난 기록과 비교하면', '이전 기록에서는'처럼 기록을 말하지 말고 그때 모습을 그대로", "보호자 메모에 적힌 날짜·기간은 그대로", "'처음'·'첫'은 이 값의 모습(심은 날이면 심기)과 보호자 메모에만"
- **Phase 4.1 보완** (2026-12-18, 구현·오프라인 검증만): 날짜는 지우지 않고 확인만 한다(위 "날짜 확인"), '처음으로'는 문장이 기록 근거가 있는 일을 말할 때만 둔다, 핀 꽃 근거를 한 함수로 통일했다(위 "재배 기억"의 넘기는 값), 며칠째 다시 쓰기를 없앴다. 경험 중심 방향·과거 근거 하나·단계 판정은 그대로다. 근거: `research/diary-v2/10-experience-first-hardening.md`
- **Phase 4.2 프롬프트 우선 날짜** (2026-12-18, 구현·오프라인 검증만): 날짜는 입력과 프롬프트에서 막고 후처리로 고치지 않는다(위 "날짜"). Phase 4.1의 날짜 확인(`_normalize_dates`·`_past_gaps` 등)을 없애 `graph.py`가 2,666줄 → 2,490줄, 정규식 83 → 73개가 됐다. 사실값·재배 기억·참고 줄의 이름표에서 "기록"을 뺐다. '처음'은 근거 표 하나로 본다(위 유형 1). 꽃이 핀 말은 낱말 첫머리(또는 "꽃" 바로 뒤)에서만 보고("살폈어요"·"살피었다"는 개화가 아님), "살폈"은 보기만 한 말로 본다. 재배 기억 고르기·과거 근거 하나·단계 판정·사실성·개인정보 검사는 그대로다. 근거: `research/diary-v2/11-prompt-first-dates.md`
- **보조 지표**: `eval/phase4_metrics.py`(채택 기준과 따로, `08-eval.md`)
- **V2.1 최종 후보** (2026-12-18, 사용자 선택 · **독립 블라인드 평가 전**): Phase 4.2 위에 `draft_guide`와 `write_draft.txt`만 바꿨다. (1) 분량을 V2로 되돌림(위 장면 표, E는 수확한 근거가 있을 때만), (2) 최소 3문장 장면에 "90~130자 안팎" 길이 안내, (3) 처음 달성한 날에만 "꼭 쓸 것" 한 줄과 정보 칸 한 줄(위 정보 칸). 프롬프트 3,222자 → 3,084자: "1. 근거와 분량"(꼭 쓸 것은 빠뜨리지 않음, 정보가 하나면 한 문장, 비교는 선택), "5. 문체"를 다시 썼다. 날짜 규칙("날짜와 경과 기간은 앱이 따로 보여 줍니다…")과 '처음' 규칙은 그대로이고, "'지난 기록과 비교하면', '이전 기록에서는'" 예는 프롬프트 본문에서 빠지고 작성 안내 "쓰지 않을 것"에만 남는다. 사람 동작을 과거형으로 쓰라는 문장("재고 있어요"→"재 봤어요")은 프롬프트에서 빠졌다. 사실값·재배 기억 고르기·후처리(`check_draft`)·다시 쓰기 상한(3회)·Gemini 호출 수·Firestore 조회 수·개인정보 검사·저장 필드·API·앱은 Phase 4.2와 같다. 근거: `research/diary-v2/13-v21-final-candidate.md`


### V2.2 최종 채택과 재배 시작 장면 (2026-12-19, 사용자 결정 · 운영 미배포)

V2.1 위에서 `draft_guide`와 `write_draft.txt`만 바꿨다. 날짜 규칙, '처음' 규칙, 사실값, 성장 단계 판정, `understand.txt`, `vision.py`, 저장 필드, API, 앱, Gemini 호출 수(첫 초안 1회 + 다시 쓰기 `draft_attempt < 3`), Firestore 조회 수는 V2.1과 같다. 근거: `research/diary-v2/14-v22-diary-style.md`, `19-v22-kit-start-scene.md`, `20-final-summary.md`.

- **V2.2 문체** (일반 일기)
  - 프롬프트: 아이 행동은 "무엇을 어떤 도구로" 구체적으로, 사람 행동은 과거형, 식물의 지금 모습은 현재형. `stage_reason`은 앱에 AI 판단으로 보이니 그대로 옮기지 않는다. 안내에 "마무리"가 있을 때만 보호자의 가벼운 궁금함·기대 한 문장(아이의 마음·하지 않은 대화·관리 조언·성장 짐작은 쓰지 않음).
  - 작성 안내: 아이가 보기만 한 날의 보는 모습 칸, 근거가 있을 때만 아이 표정 칸(`_child_expression`: 사진 설명·메모에서 아이가 주어인 절의 웃음·놀람 낱말, 또는 사진 설명에 다른 사람이 없을 때의 `child_emotion`), 다른 부위의 식물 모습·마무리는 선택 칸. **2026-12-20(사용자 결정)**: 마무리 칸은 단계를 처음 달성한 날과 첫 수확 날에만 둔다(보통 날까지 두면 시연 재배 합성 재현 10편 중 6편이 "…궁금해요"로 끝났다. 지난 일기 글은 넘기지 않으므로 날로만 가른다).
  - 후처리: 근거 없는 웃음 표현만 지운다(`_drop_unsupported_smile`). **2026-12-20(사용자 결정)**: 일기에서 다른 사람은 '어른'이든 손만 보이든 '부모님'으로 쓰고, 보호자가 자기 일을 쓰는 일기라 높이지 않는다(남은 '께서'·'~셨'은 '부모님'이 든 줄에서만 고침, `_plain_parent`)(예전 V2.2: 근거에 '어른'이 없으면 "누군가"·"함께"). 프롬프트·작성 안내가 먼저 '부모님'으로 쓰게 하고, 남은 '어른'은 '부모님'으로(받침이 같아 조사 그대로), '부모'는 '부모님'으로 조사를 맞춰(`_adult_to_parent`, "부모가"→"부모님이", "부모와"→"부모님과"), "다른 사람의 손이"는 "부모님이"로 바꾼다. 엄마·아빠는 지금처럼 근거가 있을 때만 쓴다. 재배 시작 안내는 그대로 누구와 함께인지 쓰지 않는다.
  - **2026-12-20 내용 보완(사용자 요청)**: (1) 사진 두 장의 같은 동작(물 붓기 두 번)은 아이 행동 칸 하나로 센다(`_action_key`: 고정 동작 코드 또는 마지막 동사, 같은 사진에 다른 동작이 있으면 '들고'는 세지 않음). (2) 아이 표정 칸은 행동 문장에 붙이는 말이라 문장 수 상한에 넣지 않는다(남는 칸에 같은 보기·물 붓기를 한 번 더 썼다). (3) 보호자의 '신기해요'는 심은 날·처음 달성한 날에 한 번 남기고, 아이가 신기해했다는 말('신기해하'·'신기해했')은 지금처럼 놀란 표정 근거가 있을 때만(`draft_banned_phrases.json`). (4) 보호자가 아이 사진을 찍고 쓰는 일기라 구경하는 말투 "~네요"는 쓰지 않는다(프롬프트). 남은 것 가운데 뜻이 같은 끝만 고친다(`_diary_endings`: 받침 ㅆ 글자+네요 → 어요, 하네요 → 해요, 보네요 → 봐요. "크네요" 같은 그 밖의 끝은 그대로).
  - **2026-12-20 함께 한 일(사용자 요청)**: 사진 설명에서 아이와 다른 사람이 '함께'·'같이' 한 동작("아이가 어른과 함께 키트를 넣고", "어른이 아이와 함께 …")은 아이 행동 칸·다른 사람 칸으로 나누지 않고 "아이와 부모님이 함께 한 일" 칸 하나로 둔다(`scene_evidence`의 `joint_action`, 장면은 가족 활동형). 나누면 "{아이}가 부모님과 함께 키트를 넣었어요. / 부모님도 {아이}와 함께 키트를 끼워 넣었어요."처럼 같은 일을 주어만 바꿔 두 번 썼다(에뮬레이터 심기 사진). 다른 사진의 같은 아이 동작도 이 칸에 합친다. 따로 한 동작("아이가 물을 붓고, 어른이 키트를 잡고")은 지금처럼 칸이 둘이다. 재배 시작 안내는 그대로다.
- **재배 시작 장면** (`_kit_start`, `_kit_start_guide`): 아래가 모두 맞을 때만 작성 안내를 바꾼다. 하나라도 어긋나면 V2.2 안내 그대로다.
  - 보호자 시점, 자유 기록 아님, 단계 `plant`·`wait`.
  - 사진 설명에서 아이가 씨앗 키트 자체를 기기에 넣은 끝낸 절이 있다. 아이 혼자 또는 아이가 다른 사람과 '함께'만 인정한다. 다른 사람만 넣었거나 아이가 지켜본 절, 키트 구멍에 씨앗을 넣는 절, 교체·다시 넣기 근거(사진 설명 또는 키트를 말한 보호자 메모)가 있으면 제외.
  - 심은 날(사실값 "심은 날")이거나, 과거 기록을 확인했고 앞선 기록이 없는 첫 기록. 과거 기록을 모르면 제외.
  - 안내: 3문장(보호자 메모가 있으면 3~4), 60~110자 안팎. "재배 시작('오늘부터'는 심은 날에만) → 아이가 한 일(공동이면 '함께', 물 붓기는 아이가 부었을 때만) → 보호자의 가벼운 기대('다음에 올 일'이 있으면 이 문장에 합침, 싹이 이미 보이면 새싹 기다림을 쓰지 않음)". 다른 식물(바질)로 쓴 예시 한 줄. 빈 구멍·싹 없음·놓인 키트·'어른과 함께'·날짜 예측 등은 "쓰지 않을 것"으로만 안내하고, 단계 판정과 사실 확인에는 그대로 쓴다. 새 후처리·금지어는 없다.

**금지 표현** (`check_draft`가 문자열로 검사, 설정 파일 `server/config/draft_banned_phrases.json`): 즐거운 시간을 보냈어요 · 뿌듯한 마음 · 기특한 마음 · 꼼꼼히 살펴보 · 꼼꼼히 살펴봤 · 호기심 어린 눈 · 설레는 마음 · 무럭무럭 · 정성껏 · 확인할 수 있어요 · 식물을 살펴봤어요 · 식물을 바라봤어요(2026-12-16 추가). 목록은 시연 결과를 보고 기획 팀과 늘린다.

## 앨범 그래프 (`server/agent/album_graph.py`)

1. `load_context`: 앨범이 현재 `building`이고 작업의 `build_id`가 앨범 문서와 일치하며 재배가 완료 상태인지 확인한다. 해당 재배의 `status=saved`이고 삭제 대기 중이 아닌 기록만 읽는다. 저장 기록이 없으면 현재 build의 앨범을 `failed`로 끝낸다.
2. `collect_records`: 저장된 기록에서 번외(`extra`)와 본편을 먼저 나눈다. 수확일(`harvested_at`) 이후 날짜이거나 수확 확인(`album.created_at`) 뒤 처음 저장(`saved_at`)된 기록은 종류와 상관없이 모두 `extra`(번외 페이지)에 두고, 본편 기록만 단계 매칭 기준에 쓴다. 기록 없는 단계는 빼고, 각 챕터에 그 단계 기록의 가장 이른 `record_date`인 `first_date`와 가장 늦은 `last_date`를 저장한다. 본편의 `free`·단계 없는(`step` 없음) 기록은 그 날짜에 해당하는 본편의 가장 최근 단계 챕터에 둔다. 앨범을 다시 만들면 그 시점의 기록 값을 쓴다. 묶인 기록이 없으면 현재 build의 앨범을 `failed`로 끝낸다.
3. `write_chapters` (Gemini): 프로필 변경 전 이름이 남을 수 있는 저장 일기 텍스트와 원본 사진 바이트는 보내지 않는다. 날짜·단계, 사진 분석 집계, 저장 기록의 활동 코드와 성장 변화 유형을 입력으로 사용한다. 2026-12-20부터 성장 기록마다 식물 모습 한 줄(`plant_look`: 단계를 믿은 기록의 AI 판단 한 줄, 일기 재배 기억과 같은 값)과 지난 기록과의 변화 한 줄(`plant_change`: `change.text`)도 보낸다. 두 줄 모두 사람·이름 자리표시·경로가 나오거나(`PAST_LOOK_UNSAFE`) 등록된 이름·호칭이 들어 있으면 그 줄을 빼고, 120자가 넘어도 뺀다. 식물 보기는 이 두 줄의 구체적인 모습을 부모의 회상 말투로 다시 쓰고(그대로 옮기지 않음, 비슷한 줄은 처음과 나중의 차이로 묶음), 두 줄에 없는 모습은 덧붙이지 않는다. 사진 분석의 아이 표정 집계(`child_emotions`)에 joy·surprise가 있으면 아이 보기에 사진에 보이는 표정만 쓸 수 있다(이유·마음·말은 짓지 않음, overview 근거). 본문은 근거가 있으면 2~3문장을 채우고, '한 장씩 넘기다 보니', '차곡차곡', '성장의 기록', '소중한 추억' 같은 어느 챕터에나 붙는 표현과 그대로 따라 쓰던 예시 문장은 쓰지 않는다. 마지막 줄은 부모 자신의 마음만 쓰고(아이의 눈빛·손길·표정 금지) '~니다'로 끝내지 않는다(2026-12-20 사용자 요청, 앨범 멘트 풍성하게). 근거가 두 개 이상이거나 모습 줄이 있으면 두 보기 모두 두세 문장(중심 장면 → 보이는 모습 → 처음과 나중의 차이나 다른 활동)으로 쓰고, '아이와 함께'는 한 챕터에 한 번만 쓴다. 변화 유형이 없으면 '싹이 텄다·돋았다'가 아니라 사진에 보인 모습('작은 싹이 올라와 있었어요')으로 쓴다. **2026-12-21(사용자 결정)**: 앨범 문구만 `ALBUM_GEMINI_MODEL=gemini-3.1-pro-preview`를 쓴다. 같은 입력·프롬프트로 시연 앨범을 비교했을 때 Flash-Lite는 장마다 1~2문장에 막은 표현·기록에 없는 마지막 줄이 남았고, Pro는 두세 문장에 처음과 나중의 차이를 담았다. 생각 단계를 낮추면(LOW·MEDIUM) 빨라지지만 예시 문장을 그대로 쓰거나 흙을 묘사해 기본값을 쓴다. 서버는 저장 일기 본문에서 명시적으로 완료를 적은 그림 그리기, 그림·사진 비교, 샌드위치·샐러드 만들기, 수확 재료 요리만 제한된 규칙으로 찾아 고정 활동 코드로 바꾼다. 부정이나 계획 표현이 있는 문장은 제외한다. 일기에서 활동을 찾은 기록을 우선 골라 챕터마다 날짜순 관찰 최대 12건을 Gemini에 전달한다. 관찰에는 실제 기록 ID 대신 챕터 안에서만 쓰는 근거 ID를 붙인다. 각 본문 문장은 참조한 근거 ID를 반환한다. 서버는 번호가 해당 챕터에 있는지, 감지한 활동과 날짜를 참조 기록이 뒷받침하는지 확인하고, 통과한 문장만 합쳐 앨범에 저장한다. 근거 ID는 앱 응답이나 앨범 문서에 저장하지 않는다. 가족이 함께한 분위기는 표현할 수 있으며, 기록에 없는 새 활동, 구체적인 재료와 섭취 사실은 덧붙이지 않는다. 주요 활동과 관찰의 기록 날짜를 구분해 전달하며, 성장 변화를 인용한 관찰의 날짜는 그 변화가 기록된 날로 본다. 저장 일기에서 코드로 추출한 활동은 세부 날짜를 확인할 수 없으므로 활동을 기록한 문서의 날짜를 실제 활동일로 사용하지 않는다. 수확한 재료를 썼다는 문장은 해당 요리 근거를 직접 인용해야 하고, 수확 행동과 날짜는 별도의 수확 기록을 인용해야 한다. 날짜 표기는 생략할 수 있다. 정해진 표현으로 감지한 활동이 서로 다른 날인데 같은 순간에 한 것처럼 서술하거나, 명시한 날짜가 기록과 다르거나, 확인되지 않은 수확 재료를 적은 응답은 기존 재시도 절차로 보낸다. 일기 원문, 일치한 문장, 이름, 비교 사진 경로는 전달하지 않는다. 아이 보기와 식물 보기 모두 부모가 가족 앨범에 남기는 해요체로 쓴다. 아이 보기는 함께한 활동과 관찰, 식물 보기는 부모가 확인한 성장 변화를 중심으로 쓴다. 본문은 부모가 앨범을 보며 돌아보는 짧은 문단으로 쓴다. 날짜와 활동을 차례대로 나열하지 않고, 기록에서 눈에 들어오는 대목 하나에 관련 활동이나 변화를 자연스럽게 엮는다. 근거가 충분하면 2~3문장, 근거가 하나뿐이고 모습 줄도 없으면 한 문장으로 쓴다. 기록에 없는 시각이나 같은 날의 활동 순서, 아이의 반응이나 당시 감정은 추정하지 않는다. 각 보기마다 부모가 기록을 돌아보는 짧은 여운 문장을 별도로 받아 빈 줄 하나를 두고 기존 `child_text`·`plant_text`에 각각 붙인다. 이름, 대화, 감정, 날씨나 사건을 지어내지 않는다. 끝 문장에 활동이나 날짜가 들어가거나, 명시한 날짜 하나라도 근거와 어긋나거나, 앞 문장이 인용한 기록과 다른 날의 활동을 ‘그날’로 잇는 응답은 거부한다. 근거 오류나 챕터 누락·중복이 있으면 앨범이 같은 build의 `building` 상태인지 확인한다. 단계 이름은 기록을 묶는 기준이며, 활동이나 성장 변화의 근거로 쓰지 않는다. 현재 작업일 때만 Gemini에 한 번 다시 요청한다. 문장 검증에 실패한 경우 실패한 챕터만 다시 요청하면서 어느 본문과 여운 문장이 검증에 실패했는지 알려 준다. 이미 통과한 본문과 여운 문장은 각각 유지하고, 다시 요청한 응답에 이미 통과한 챕터가 같이 와도 무시한다. 다시 요청한 챕터가 빠지거나 중복되거나 앨범에 없는 단계가 오면 검증 오류다. 다시 생성한 응답의 구조는 정상인데 문구 검증이 또 실패하면, 실패한 필드만 서버 기본 문구로 채워 앨범을 완성한다. 여운 문장만 실패하면 검증된 본문은 그대로 쓴다. 본문이 실패하면 기록을 돌아보는 짧은 문구를 넣으며, 확인할 수 없는 발아·수확·시식·날짜는 쓰지 않는다. 기본 문구도 같은 검증을 거치고, 교체한 필드는 고정 코드(`FALLBACK_USED`와 처음 걸린 규칙 코드)만 로그에 남긴다. Gemini 호출이 실패하거나 응답 구조가 잘못된 경우에는 기존 앨범 작업 재시도 절차를 따른다.
4. 사진·표지 선택 (코드): 아이 사진은 식물만 나온 사진을 제외하고 표정·선명도가 좋은 사진을 고른다. 식물 사진은 클로즈업 중 선명도가 좋은 사진을 고르고, `plant_sequence`는 클로즈업을 날짜순으로 둔다. 표지는 첫날·마지막 날의 아이 사진과 식물 클로즈업으로 만든다.
5. `save_album`: 앨범이 여전히 `building`이고 작업 `build_id`가 현재 문서와 일치할 때만 챕터·날짜 범위·사진 참조와 `status=done`을 저장한다. 기록 삭제는 만드는 중(`building`)인 앨범만 무효화하고, 완성된(`done`) 앨범에서는 해당 기록 ID와 삭제된 사진 참조만 뺀다.

**`mask_child_name(text, call_name, child_name)`** (`server/agent/privacy.py`): 현재 이름들의 겹치는 구간을 함께 `{아이}`로 바꾸고, 이미 있는 `{아이}` 표기는 보존한다. 보호자 메모와 현재 생성한 초안에 적용한다. 프로필 변경 전 이름이 남아 있을 수 있는 저장 일기 텍스트는 Gemini에 보내지 않는다.

## 가짜 워커 (`server/app/services/fake_worker.py`, 로컬 확인용)

진짜 워커와 같은 회차 확인(`write_if_current`)을 쓴다. `LOCAL=true`에서 실제 Gemini·Vision 호출을 생략하려면 `LOCAL_FAKE_ANALYSIS=true`를 설정한다. `draft_text`에 고정 문장, `cover_index=0`, `stage="leaf_growth"`, `step="leaf"`, `stage_source="ai"`, `status=draft`를 저장한다. 이 결과는 사진 분석이 아니므로 실제 재배 진행으로 사용하지 않는다.

## 로드맵 템플릿 (`server/config/roadmap_templates.json` = `app/src/config/roadmapTemplates.json`)

```json
{
  "common_template": {
    "schedule_order": [
      { "kind": "growth", "key": "plant" }, { "kind": "growth", "key": "wait" },
      { "kind": "growth", "key": "sprout" }, { "kind": "management", "key": "thinning" },
      { "kind": "growth", "key": "leaf" }, { "kind": "management", "key": "support" },
      { "kind": "growth", "key": "harvest" }
    ],
    "growth_steps": {
      "plant": { "title": "씨앗 심기", "guides": ["{plant_name} 키트를 심고 물탱크에 물만 채워요. 영양제는 일주일 뒤부터 넣어요."], "questions": ["씨앗 키트에 구멍이 몇 개 있을까?"] },
      "wait": { "title": "싹 기다리기", "guides": ["싹이 나오는지 살펴봐요."], "questions": ["싹이 처음 나오면 무슨 색일 것 같아?"] },
      "sprout": { "title": "새싹 만나기", "guides": ["새싹의 모양과 색을 살펴봐요."], "questions": ["새싹 잎은 무엇을 닮았어?"] },
      "leaf": { "title": "잎이 자라요", "guides": ["잎이 몇 장인지 세어 봐요.", "자를 대고 키를 재 봐요."], "questions": ["잎이 몇 장일까?", "지난번보다 얼마나 자랐을까?"] },
      "harvest": { "title": "수확", "guides": ["수확 시기를 확인해요."], "questions": ["직접 키운 {plant_name}은 어떤 모습이야?"] }
    },
    "harvest_from_days": { "leafy": 28, "herb": 42 },
    "situations": {
      "waiting": { "headline": "싹이 트기를 기다리는 중이에요", "guide": "아직 싹이 안 보여도 괜찮아요. 싹이 트는 데 10~28일쯤 걸리고, 방 온도가 17~27℃면 잘 자라요.", "question": "싹이 처음 나오면 무슨 색일 것 같아?", "source_url": "https://www.lge.co.kr/support/solutions-20152666777834" },
      "thinning_check": { "headline": "한 칸에 새싹이 여러 개인지 봐요", "guide": "한 구멍에 새싹이 여러 개라면 가장 튼튼한 새싹 하나만 남기고, 나머지는 부모님이 가위로 잘라 줘요.", "question": "이 칸에서 어떤 새싹을 남길까?", "next": "잎이 자라면 잎의 개수와 크기를 살펴봐요", "push": "새싹이 여러 개 자랐나요? 오늘은 솎아주기가 필요한지 확인해 보세요.", "method_from": "thinning", "source_url": "https://www.lge.co.kr/support/solutions-20152666777834" }
      // … 나머지 코드는 위 "지금 상태" 문구 표 (전체는 템플릿 파일)
    },
    "management_schedules": {
      "thinning": {
        "title": "{plant_name} 솎아주기",
        "guides": ["솎아주기 안내가 필요한 작물이에요."],
        "questions": ["새싹의 변화를 살펴볼까?"],
        "method": {
          "steps": [
            "씨앗 키트의 한 구멍에 새싹이 여러 개라면 가장 튼튼해 보이는 하나를 골라요.",
            "부모님이 남길 새싹을 피해 나머지 새싹 줄기를 가위로 잘라요."
          ],
          "image_url": "https://gscs.lge.com/gscs/support/fileupload/downloadFile.do?fileId=ITkOPxUDMy1dtFJytzkPg&portalId=P1",
          "image_alt": "씨앗 키트에서 새싹 줄기를 가위로 솎아주는 모습",
          "source_url": "https://www.lge.co.kr/support/solutions-20152666777834"
        }
      },
      "support": {
        "title": "{plant_name} 지지대 살펴보기",
        "guides": ["지지대 안내가 필요한 작물이에요."],
        "questions": ["줄기가 잘 자라고 있는지 살펴볼까?"],
        "method": {
          "steps": [
            "노란 꽃이 피면 부모님이 줄기 아래쪽의 오래된 잎을 정리해요.",
            "줄기를 받칠 수 있는 원예용 철사를 약 10cm 길이로 준비해요.",
            "철사를 줄기 옆 배지에 키트 바닥까지 꽂고, 줄기와 철사를 벨크로 끈 등으로 느슨하게 묶어요."
          ],
          "source_url": "https://www.lge.co.kr/story/user-guide/lg-tiiun-seed-kit"
        }
      }
    },
    "conditional_management": { "thinning": "thinning_required", "support": "support_required" }
  },
  "kits": [
    {
      "kit_id": "cheongchima_lettuce",
      "crop_id": "red_leaf_lettuce",
      "plant_name": "청치마상추",
      "plant_type": "leafy",
      "expected_days": 35,
      "germination_rate": 70,
      "spec_source_url": "https://www.lge.co.kr/product/lg-tiiun/lpm11",
      "thinning_required": true,
      "support_required": false
    }
  ]
}
```

- **`questions`** = 아이에게 그대로 물어볼 질문 한 줄. `guides`와 같은 길이로 두고, 홈에는 `guides[i]`와 `questions[i]`를 같이 보여준다 (`leaf`는 `i = guide_index`, 나머지는 0). 단계는 저장 후 재계산된 `current_step`을 따르며, 조건부 단계를 제외한 순서로 표시한다. 문구는 기획 팀원이 다듬는다 (4~7세가 바로 답할 수 있는 짧은 질문)
- `growth_steps`는 생육 단계이고 `management_schedules`는 별도 관리 일정이다. 서버는 `schedule_order` 순서대로 공통 템플릿을 조립하고 `{plant_name}`을 실제 작물명으로 치환한다. `conditional_management`에 연결된 키트 필드가 정확히 `true`일 때만 관리 일정을 저장한다. `false`와 `null`(미확인)은 저장하지 않는다. 앱은 재배 문서의 `schedule`을 읽는다.
- 틔운 미니 지원 키트는 딜만 `thinning_required: false`이고 나머지는 `true`; 방울토마토류만 `support_required: true`이고 나머지는 `false`다. 이 기준은 틔운 공식카페 관리 기준을 따른다. 날짜와 구체적인 조치 방법은 공식 근거가 확인된 경우에만 공통 템플릿에 기록한다. 현재 관리 일정에는 날짜를 두지 않는다.
- **2026-12-13 개편 (구현 완료·서버 배포 완료·앱 APK 반영 전)**: `schedule_order`에서 `support`를 `leaf` 뒤로 옮긴다(방울토마토 지지대는 노란 꽃이 핀 뒤라서). 기존 재배 문서의 `schedule`은 그대로 두고 새 재배부터 적용한다. 로드맵·홈에서 관리 일정은 **바로 앞 생육 단계 아래 '다음에 할 일'**로 보여 준다(솎아주기 → ③ 새싹 만나기 아래, 지지대 → ④ 잎이 자라요 아래). 할 일이 지나간 뒤 다음 단계 카드에 나오지 않게 하기 위해서다.
- **키트 값 (2026-12-13, 구현 완료·서버 배포 완료·앱 APK 반영 전)**: `expected_days` = LG 상품 페이지 "성장기간(평균)" 주 × 7(17종 모두 채움). `germination_rate` = 같은 페이지 발아율(%, 정수, 50·60·70). `spec_source_url` = 그 상품 페이지. 원본 표: `research/lg-official/seed_kit_specs_20261213.csv`. 딜은 미니용(LPM14) 값(5주, 50%). `harvest_from_days`는 LG 수확 안내의 권장 수확기로 `leafy` 28, `herb` 42만 둔다. 출처는 `common_template.harvest_source_url`. 딜은 성장기간(35일)이 허브 권장 수확기(42일)보다 짧다: 홈은 42일부터 수확 확인, 로드맵 예상일은 35일 기준. TODO(docs): 기획 팀이 딜 키트 설명서로 확인.
- `kits`는 판매 중이며 틔운 미니 호환이 확인된 원본 카탈로그의 17개 작물이다. 기존 API ID `cheongchima_lettuce`만 `crop_id: red_leaf_lettuce`로 연결하고, 나머지 `kit_id`는 원본 crop ID 그대로 사용한다. `expected_days`가 확인되지 않은 작물은 `null`로 둔다(2026-12-13 기준 17종 모두 확인됨). LPM/LPE 제품 코드는 작물 ID와 분리한 `product_mappings`에 둔다. LPM 코드는 개별 키트, LPE03은 17개 작물 선택 옵션을 가리킨다.
