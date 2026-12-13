# 05 · AI 에이전트 (LangGraph)

## 다음 키트 추천 그래프

기존 기록 분석과 독립적인 그래프는 재배 이력 읽기 → 카탈로그 후보 선정 → Gemini 추천 순서로 실행한다. 수확한 재배와 수확 없이 종료한 재배를 각각 수확일·종료일 내림차순으로 최대 3건 조회한 뒤 합쳐 최신 3건을 선택한다. 현재 재배는 별도로 포함한다. 각 재배의 최신 저장 기록을 최대 20개 읽어 성장 단계와 활동 빈도를 집계하고, 삭제 대기 기록은 집계에서 제외한다. 종료 이유나 재배의 성패는 추정하지 않는다. Gemini에는 설문, 작물명, 재배 상태, 집계 요약과 후보 정보만 전달한다. 일기 본문, 사진, 이름, 사용자 ID는 포함하지 않는다.

지지대 관리 선호를 적용하고, 선택한 작물 종류, 해 보고 싶은 활동, 처음 키워 보는 작물 순으로 후보를 정렬한다. 색만 다른 같은 작물은 한 후보로 묶는다. 선택한 종류의 후보가 3개 미만이면 다른 종류로 채울 수 있다. Gemini는 최대 3개와 각 이유를 반환한다. 응답 검증이나 호출에 실패하면 정렬 순서의 상위 3개까지 기본 이유를 붙여 반환한다.

추천 이유는 보호자에게 말하는 해요체로 쓰고 주체 높임 어미 `-시-`는 쓰지 않는다. 설문 답변, 후보의 종류·솎아주기·지지대 정보, 확인된 재배 이력과 저장 기록 요약을 근거로 쓴다. 선택한 종류와 다른 후보의 이유에는 참고한 활동 답변을 명시한다. 지지대 없이 기르기를 선택했다면 “지지대가 필요 없어요”라고 설명한다. 재배 이력이 있으면 결과 중 한 이유 이상에 확인된 사실을 넣는다. 기본 이유의 을/를은 괄호 앞 작물명의 받침으로 판단한다.

원칙: **볼 수 있는 것은 AI, 정해진 것은 코드, 최종 결정은 부모.** 기본은 Gemini 1차 이해와 2차 글쓰기다. 일기 초안이 완전히 비었거나 호칭 치환 후 1,200자를 넘을 때만 2회까지 다시 생성한다.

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
| `redraft` | `load_context` 후 저장된 `analysis`로 `write_draft`부터. `redraft_count += 1`. `change`·`stage_reason`·`care_note`는 그대로 둔다 |

진행 표시: `load_context`·`check_quality` = `checking`, `understand_photos`·`stage_gate`·`match_roadmap` = `reading`, 나머지 = `writing`.

## 노드 규칙

| 노드 | 하는 일 |
|---|---|
| `load_context` | Load the record, cultivation, and template. Exit unless status is `analyzing`, `analysis_run`, `record_instance_id`, and `analysis_mode` match the task, and `delete_pending` is false. Historical diary text is not sent to Gemini because past profile names may differ from current names. |
| `check_quality` | 사진마다 EXIF 방향을 반영해 다시 인코딩하고 메타데이터를 제거한 뒤 선명도(라플라시안 분산 → 0~1)와 밝기(0~1)를 계산한다. 기준값은 `config/thresholds.json` → `BLURRY` / `TOO_DARK` / `TOO_BRIGHT`. Cloud Vision SafeSearch는 정리된 이미지에 **VERY_LIKELY일 때만** `UNSAFE`. 현재 사진 중 사용 가능한 사진이 있을 때만 비교 기록을 조회한다. **비교 사진 고르기**(`mode=full`, `kind=roadmap`일 때만, 코드): 같은 재배의 `saved` + `kind=roadmap` 기록 중 `record_date`가 이 기록보다 **이전**인 가장 늦은 기록 1개 → 그 기록에서 `usable=true`, `plant_closeup=true`, `subject=plant`인 첫 사진. 그런 사진이 없으면 비교하지 않으며 대표 사진으로 대체하지 않는다. 조회·다운로드·정리·SafeSearch 오류도 비교만 생략하고 현재 사진 분석을 계속한다. |
| `understand_photos` | Gemini 1차. Cloud Vision 검사를 통과한 동일한 정리 이미지 바이트를 보내 구조화 JSON을 받는다. 비교 사진이 있으면 같은 방식으로 정리·검사한 바이트를 "지난 기록(날짜)"이라고 표시해 **같은 요청에 1장 더** 넣고, 출력으로 `change`·`stage_reason`·`care_note`를 함께 받는다 (Gemini 호출 수는 그대로). 비교 사진을 포함한 요청이 안전 필터에 막히면 비교 사진 없이 현재 사진만으로 한 번 재시도한다. Cloud Vision 얼굴 감지로 `child_emotion` 보완(기쁨·놀람 가능성만, 신원 인식 없음). 결과를 `analysis`에 저장 |
| `stage_gate` | **기준 단계** = 이 기록의 `record_date`와 같거나 이전 날짜의 저장된 기록 중 가장 뒤 단계, 없으면 `plant` (지난 날짜 기록이 나중에 올라와도 그 날 기준으로 판단하기 위해서. 오늘 기록이면 사실상 `current_step`). 믿을 만함 = `stage_confidence ≥ STAGE_CONF_MIN`(기본 0.7) **그리고** 기준 단계보다 이전이 아님 **그리고** 기준 단계에서 두 단계 이상 점프가 아님. 칸 수를 셀 때 `wait`(② 싹 기다리기)는 빼고 센다: `plant → sprout`(첫 새싹)은 1칸이라 통과, `plant → leaf`는 2칸이라 보류. 보류하면 기록의 `step` = 기준 단계(그대로 유지)로 두고, 부모가 단계 칩으로 고칠 수 있다. 초안은 그대로 쓴다. 통과하면 1차 결과의 `stage_reason`을 기록에 저장하고, 보류하면 저장하지 않는다(보이는 단계와 이유가 어긋나므로) |
| `match_roadmap` | `GrowthStage → RoadmapStep`. `record_date == planted_at`이면 `plant`. 기록의 `step` 저장. 재배의 단계·달성일은 저장 시점(PATCH)의 재계산 함수가 확정 |
| `write_draft` | Gemini 2차. 1차 JSON + 현재 단계 이름 + 보호자 메모 + 말투로 3~4개 문장을 생성하고, 각 문장을 `lines` 배열의 별도 항목으로 받는다. 과거 일기 텍스트는 보내지 않는다. `activities`는 큰 분류이며, 사진 설명에 명시된 행동은 코드에 없더라도 쓸 수 있다. 분석·메모에 없는 사실은 추가하지 않는다. 표시 기준을 넘은 변화 문장이 있으면 사실로 써도 된다. `care_note`는 일기에 넣지 않는다. 아이는 `{아이}`로만, 바로 뒤 조사는 항상 가/는/를/와/랑 |
| `check_draft` | 비었거나 공백뿐인 초안, 또는 `{아이}`를 `call_name`으로 치환한 최종 문장 길이(줄바꿈 포함)가 1,200자를 넘는 초안만 다시 생성한다(최대 2회). 유효한 초안은 줄 수나 문장을 편집하지 않고 그대로 `draft_text`로 전달한다. 세 번째 결과도 유효하지 않으면 해당 분석을 `failed`(`AI_ERROR`)로 끝내며 대체 문구를 만들지 않는다 |
| `select_cover` | 점수 = 주인공(`config/cover_weights.json`: both 3 · plant 2 · child 1) + 좋은 표정 1 + 선명도. 동점이면 앞 순서 |
| `save_result` | `{아이}` → `call_name` 치환, `status=draft`. 비교 사진이 있었으면 `change` 저장: `prev_*`와 `photo_index`(이번 기록의 `plant_closeup` 첫 사진, 없으면 대표 사진)는 항상, `kind`·`text`·`confidence`는 `change.confidence ≥ CHANGE_CONF_MIN`(기본 0.7)일 때만. `kind=roadmap`이고 1차 결과의 `care_note.confidence ≥ CARE_NOTE_CONF_MIN`(기본 0.85)이면 `care_note` 저장, 아니면 두지 않음 |
| `request_retake` | `status=needs_retake`, `retake_reason`, `retake_tip` |

**One guarded write path**: progress, final results, retake requests, and failure states use `services/firestore.py` `write_if_current(uid, rid, run, record_instance_id, mode, values)`. Its transaction requires the record to remain analyzing with the same incarnation, run, and mode, and not be pending deletion. Otherwise it returns `False` without writing.

**오류 처리**: Gemini 안전 필터가 응답을 막으면 재시도하지 않고 `status=failed`, `error=AI_BLOCKED`. 그 밖의 예외는 `500`을 돌려 Cloud Tasks가 다시 시도하게 하고(최대 3번 시도, 처음 포함), 마지막 시도(요청 헤더 `X-CloudTasks-TaskRetryCount`가 2)에서도 실패하면 `failed`, `error=AI_ERROR`(제한 시간 초과면 `TIMEOUT`).

품질 판정은 `UNSAFE` → `TOO_DARK` → `TOO_BRIGHT` → `BLURRY` 순으로 적용한다. 어두워서 선명도도 낮은 사진에는 먼저 조명 개선을 안내한다. 1차 개발 세트에서 확인한 기준은 밝기 하한 0.23, 상한 0.88, 선명도 하한 0.12다. 실제 분석과 평가 스크립트는 같은 판정 함수를 사용한다.

## 단계 재계산 함수 (`server/app/services/stages.py`)

저장(`PATCH`), 기록 삭제, 부모의 단계 수정 때마다 호출한다.
1. 재배의 `saved` + `kind=roadmap` 기록을 `record_date` 순으로 읽는다
2. 기록마다 단계 = 부모가 고친 값(`stage_source=parent`) 또는 기록의 `step`
3. `plant`(① 씨앗 심기)는 기록이 없어도 **항상 `planted_at`에 달성**한 것으로 둔다 (재배 시작 = 심은 날). 나머지 단계별 달성일 = 그 단계 기록 중 가장 이른 `record_date`
4. `current_step` = 달성한 단계 중 가장 뒤 (앞으로만). 건너뛴 단계(예: ② 기록 없이 ③ 달성)는 달성일 없이 "지나감"으로 둔다 (S5 "지나감 · 기록 없음")
5. `leaf` 단계의 `guide_index`는 공식 근거가 있는 `guide_every_days`가 템플릿에 있을 때만 날짜로 계산한다. 주기가 없으면 `0`을 유지한다.

**화면에 보여줄 단계 `display_step(cultivation, today)`** (저장하지 않고 읽을 때 계산, 앱 홈·로드맵과 서버 푸시가 같은 규칙): `current_step == plant`이고 오늘이 `planted_at` 다음 날 이후면 `wait`(② 싹 기다리기), 아니면 `current_step`. ②는 사진으로 달성하는 단계가 아니라 기간이므로, 심은 다음 날부터 홈 가이드·질문이 ②로 바뀐다. `current_step`과 `step_done_at`에는 영향이 없다.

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

**`change` 원칙** (같은 `prompts/understand.txt`): 지난 사진과 이번 사진의 **식물만** 비교 · `sprouted`(씨앗 키트만 보임 → 싹) / `more_leaves`(잎이 늘어 보임) / `grew`(잎이 커지거나 키가 큼) / `flowered`(꽃·꽃봉오리) / `similar`(뚜렷한 차이 없음) · 문장은 한 줄 25자 안팎, "~어요" · **숫자(잎 몇 장, 몇 cm)와 아이 언급 금지** · 각도·거리·조명이 달라 판단이 어려우면 확신도를 낮춘다 · `similar`면 "지난번과 비슷해요. 천천히 자라는 중이에요"처럼 실망스럽지 않게. 비교 사진이 없으면 `change`를 내지 않는다.

**`stage_reason` 원칙** (같은 `prompts/understand.txt`): `growth_stage`를 고른 근거를 사진에 보이는 것으로 한 줄 · 15자 안팎, "~어요" (예: "떡잎이 올라왔어요", "본잎이 늘었어요", "씨앗 키트만 보여요") · **숫자와 아이 언급 금지** · 화면에는 "AI 판단 · {stage_reason}"으로 붙어서 나온다. 별도 Gemini 호출 없음.

**`care_note` 원칙** (같은 `prompts/understand.txt`, 예방용 관찰 메모): **식물에 보이는 모습만** 한 줄 · 신호는 `brown_tips`(잎 끝이 갈색) / `yellowing`(잎이 노랗게 보임) / `drooping`(잎·줄기가 처져 보임) / `white_spots`(하얀 솜 같은 것이 보임) 4가지뿐 · 출력은 `{ "sign", "text", "confidence" }` 또는 `null` · **원인 추정, 병 이름, 처방, 숫자, 아이 언급 금지** (예: "잎 끝이 조금 갈색으로 보여요") · **틔운 LED 때문에 보라·분홍빛으로 보이는 색은 신호로 보지 않는다** · 떡잎이 시들어 떨어지는 것처럼 자라면서 생기는 정상 변화는 신호가 아니다 · 조금이라도 애매하면 `null`. 문제없어 보이면 `null`이 정상이다.

**`prompts/write_draft.txt` 원칙**: 3~4개의 줄바꿈된 한국어 문장 · 아이는 `{아이}`로만, 바로 뒤에 문맥에 맞는 조사 가/는/를/와/랑 사용 · 사진 설명과 보호자 메모에 없는 사실 금지 · `activities`는 큰 분류이므로 사진 설명에 명시된 행동을 제한하지 않음 · 감정은 `mood` 범위 안에서 · 짧고 따뜻한 육아 일기 · 말투 `parent`(보호자가 쓰는 일기) / `child`(아이가 쓰는 일기) · `kind=free`면 로드맵 언급 없이 사진 속 활동 중심. 생성된 초안이 비어 있거나 `{아이}`를 `call_name`으로 치환한 최종 문장 길이(줄바꿈 포함)가 1,200자를 초과하면 최대 2회 재생성하고, 3회차에도 유효하지 않으면 해당 분석을 `failed`(`AI_ERROR`)로 종료한다.

## 앨범 그래프 (`server/agent/album_graph.py`)

1. `load_context`: 앨범이 현재 `building`이고 작업의 `build_id`가 앨범 문서와 일치하며 재배가 완료 상태인지 확인한다. 해당 재배의 `status=saved`이고 삭제 대기 중이 아닌 기록만 읽는다. 저장 기록이 없으면 현재 build의 앨범을 `failed`로 끝낸다.
2. `collect_records`: 저장된 기록에서 번외(`extra`)와 본편을 먼저 나눈다. 수확일(`harvested_at`) 이후 날짜이거나 수확 확인(`album.created_at`) 뒤 처음 저장(`saved_at`)된 기록은 종류와 상관없이 모두 `extra`(번외 페이지)에 두고, 본편 기록만 단계 매칭 기준에 쓴다. 기록 없는 단계는 빼고, 각 챕터에 그 단계 기록의 가장 이른 `record_date`인 `first_date`와 가장 늦은 `last_date`를 저장한다. 본편의 `free`·단계 없는(`step` 없음) 기록은 그 날짜에 해당하는 본편의 가장 최근 단계 챕터에 둔다. 앨범을 다시 만들면 그 시점의 기록 값을 쓴다. 묶인 기록이 없으면 현재 build의 앨범을 `failed`로 끝낸다.
3. `write_chapters` (Gemini): 프로필 변경 전 이름이 남을 수 있는 저장 일기 텍스트와 원본 사진 바이트는 보내지 않는다. 날짜·단계, 사진 분석 집계, 저장 기록의 활동 코드와 성장 변화 유형을 입력으로 사용한다. 서버는 저장 일기 본문에서 명시적으로 완료를 적은 그림 그리기, 그림·사진 비교, 샌드위치·샐러드 만들기, 수확 재료 요리만 제한된 규칙으로 찾아 고정 활동 코드로 바꾼다. 부정이나 계획 표현이 있는 문장은 제외한다. 일기에서 활동을 찾은 기록을 우선 골라 챕터마다 날짜순 관찰 최대 12건을 Gemini에 전달한다. 관찰에는 실제 기록 ID 대신 챕터 안에서만 쓰는 근거 ID를 붙인다. 각 본문 문장은 참조한 근거 ID를 반환한다. 서버는 번호가 해당 챕터에 있는지, 감지한 활동과 날짜를 참조 기록이 뒷받침하는지 확인하고, 통과한 문장만 합쳐 앨범에 저장한다. 근거 ID는 앱 응답이나 앨범 문서에 저장하지 않는다. 가족이 함께한 분위기는 표현할 수 있으며, 기록에 없는 새 활동, 구체적인 재료와 섭취 사실은 덧붙이지 않는다. 주요 활동과 관찰의 기록 날짜를 구분해 전달하며, 성장 변화를 인용한 관찰의 날짜는 그 변화가 기록된 날로 본다. 저장 일기에서 코드로 추출한 활동은 세부 날짜를 확인할 수 없으므로 활동을 기록한 문서의 날짜를 실제 활동일로 사용하지 않는다. 수확한 재료를 썼다는 문장은 해당 요리 근거를 직접 인용해야 하고, 수확 행동과 날짜는 별도의 수확 기록을 인용해야 한다. 날짜 표기는 생략할 수 있다. 정해진 표현으로 감지한 활동이 서로 다른 날인데 같은 순간에 한 것처럼 서술하거나, 명시한 날짜가 기록과 다르거나, 확인되지 않은 수확 재료를 적은 응답은 기존 재시도 절차로 보낸다. 일기 원문, 일치한 문장, 이름, 비교 사진 경로는 전달하지 않는다. 아이 보기와 식물 보기 모두 부모가 가족 앨범에 남기는 해요체로 쓴다. 아이 보기는 함께한 활동과 관찰, 식물 보기는 부모가 확인한 성장 변화를 중심으로 쓴다. 본문은 부모가 앨범을 보며 돌아보는 짧은 문단으로 쓴다. 날짜와 활동을 차례대로 나열하지 않고, 기록에서 눈에 들어오는 대목 하나에 관련 활동이나 변화를 자연스럽게 엮는다. 근거가 충분하면 2~3문장, 근거가 적으면 한 문장으로 쓴다. 기록에 없는 시각이나 같은 날의 활동 순서, 아이의 반응이나 당시 감정은 추정하지 않는다. 각 보기마다 부모가 기록을 돌아보는 짧은 여운 문장을 별도로 받아 빈 줄 하나를 두고 기존 `child_text`·`plant_text`에 각각 붙인다. 이름, 대화, 감정, 날씨나 사건을 지어내지 않는다. 끝 문장에 활동이나 날짜가 들어가거나, 명시한 날짜 하나라도 근거와 어긋나거나, 앞 문장이 인용한 기록과 다른 날의 활동을 ‘그날’로 잇는 응답은 거부한다. 근거 오류나 챕터 누락·중복이 있으면 앨범이 같은 build의 `building` 상태인지 확인한다. 단계 이름은 기록을 묶는 기준이며, 활동이나 성장 변화의 근거로 쓰지 않는다. 현재 작업일 때만 Gemini에 한 번 다시 요청한다. 문장 검증에 실패한 경우 실패한 챕터만 다시 요청하면서 어느 본문과 여운 문장이 검증에 실패했는지 알려 준다. 이미 통과한 본문과 여운 문장은 각각 유지하고, 다시 요청한 응답에 이미 통과한 챕터가 같이 와도 무시한다. 다시 요청한 챕터가 빠지거나 중복되거나 앨범에 없는 단계가 오면 검증 오류다. 다시 생성한 응답의 구조는 정상인데 문구 검증이 또 실패하면, 실패한 필드만 서버 기본 문구로 채워 앨범을 완성한다. 여운 문장만 실패하면 검증된 본문은 그대로 쓴다. 본문이 실패하면 기록을 돌아보는 짧은 문구를 넣으며, 확인할 수 없는 발아·수확·시식·날짜는 쓰지 않는다. 기본 문구도 같은 검증을 거치고, 교체한 필드는 고정 코드(`FALLBACK_USED`와 처음 걸린 규칙 코드)만 로그에 남긴다. Gemini 호출이 실패하거나 응답 구조가 잘못된 경우에는 기존 앨범 작업 재시도 절차를 따른다.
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
      { "kind": "management", "key": "support" }, { "kind": "growth", "key": "leaf" },
      { "kind": "growth", "key": "harvest" }
    ],
    "growth_steps": {
      "plant": { "title": "씨앗 심기", "guides": ["{plant_name} 키트를 심고 물과 영양제를 넣어 보세요."], "questions": ["씨앗은 어떤 모양이야?"] },
      "wait": { "title": "싹 기다리기", "guides": ["싹이 나오는지 살펴봐요."], "questions": ["싹이 나오면 무슨 색일까?"] },
      "sprout": { "title": "새싹 만나기", "guides": ["새싹의 모양과 색을 살펴봐요."], "questions": ["처음 나온 잎은 어떤 모양이야?"] },
      "leaf": { "title": "잎이 자라요", "guides": ["잎이 몇 장인지 세어 봐요.", "자를 대고 키를 재 봐요."], "questions": ["잎이 몇 장일까?", "어제보다 얼마나 자랐을까?"] },
      "harvest": { "title": "수확", "guides": ["수확 시기를 확인해요."], "questions": ["직접 키운 {plant_name}은 어떤 모습이야?"] }
    },
    "management_schedules": {
      "thinning": {
        "title": "{plant_name} 솎아주기",
        "guides": ["솎아주기 안내가 필요한 작물이에요."],
        "questions": ["새싹의 변화를 살펴볼까?"],
        "method": {
          "steps": [
            "씨앗 키트의 한 구멍에 새싹이 여러 개라면 가장 튼튼해 보이는 하나를 골라요.",
            "보호자가 남길 새싹을 피해 나머지 새싹 줄기를 가위로 잘라요."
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
            "노란 꽃이 피면 보호자가 줄기 아래쪽의 오래된 잎을 정리해요.",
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
      "expected_days": null,
      "thinning_required": true,
      "support_required": false
    }
  ]
}
```

- **`questions`** = 아이에게 그대로 물어볼 질문 한 줄. `guides`와 같은 길이로 두고, 홈에는 `guides[i]`와 `questions[i]`를 같이 보여준다 (`leaf`는 `i = guide_index`, 나머지는 0). 단계는 저장 후 재계산된 `current_step`을 따르며, 조건부 단계를 제외한 순서로 표시한다. 문구는 기획 팀원이 다듬는다 (4~7세가 바로 답할 수 있는 짧은 질문)
- `growth_steps`는 생육 단계이고 `management_schedules`는 별도 관리 일정이다. 서버는 `schedule_order` 순서대로 공통 템플릿을 조립하고 `{plant_name}`을 실제 작물명으로 치환한다. `conditional_management`에 연결된 키트 필드가 정확히 `true`일 때만 관리 일정을 저장한다. `false`와 `null`(미확인)은 저장하지 않는다. 앱은 재배 문서의 `schedule`을 읽는다.
- 틔운 미니 지원 키트는 딜만 `thinning_required: false`이고 나머지는 `true`; 방울토마토류만 `support_required: true`이고 나머지는 `false`다. 이 기준은 틔운 공식카페 관리 기준을 따른다. 날짜와 구체적인 조치 방법은 공식 근거가 확인된 경우에만 공통 템플릿에 기록한다. 현재 관리 일정에는 날짜를 두지 않는다.
- `kits`는 판매 중이며 틔운 미니 호환이 확인된 원본 카탈로그의 17개 작물이다. 기존 API ID `cheongchima_lettuce`만 `crop_id: red_leaf_lettuce`로 연결하고, 나머지 `kit_id`는 원본 crop ID 그대로 사용한다. `expected_days`가 확인되지 않은 작물은 `null`로 둔다. LPM/LPE 제품 코드는 작물 ID와 분리한 `product_mappings`에 둔다. LPM 코드는 개별 키트, LPE03은 17개 작물 선택 옵션을 가리킨다.
