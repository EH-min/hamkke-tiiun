# Phase 3.2 실제 평가 준비 (2026-12-17)

Phase 3.1 독립 리뷰 결과는 조건부 통과였다. 이번 단계에서는 마지막으로 오프라인 보완을 하고 새 장면 평가 환경을 만들었다. **유료 호출, 이미지 생성, Cloud Vision 호출, 운영 Firestore·Storage 접근은 하지 않았다.** 결과 파일은 저장소 밖 `$PILOT_PRIVATE_DIR/2026-12-17-phase32/`에만 있다. 실제 평가는 실행하지 않았고, 아래 §11 명령은 승인을 받은 뒤에 돌린다.

## 1. 반례 재현과 수정

### 1.1 재현 (Phase 3.1 보존본 → 현재)

재현 스크립트는 `2026-12-17-phase32/repro.py`이고 결과는 `repro_before.json`·`repro_after.json`이다. 문장은 리뷰가 든 반례 그대로다.

| 반례 | Phase 3.1 | Phase 3.2 |
|---|---|---|
| "아이가 자로 잎을 가리키고 있어요" | 자로 재기(measure)로 잡음 | 동작 없음 |
| "아이가 잎의 길이를 재고 있어요" | "자를 대고 높이를 재 봤어요" (자·높이를 지어냄) | "길이를 재 봤어요" (자 없음, 길이 그대로) |
| "아이가 돋보기로 잎을 가리키고 있어요" (같은 구조) | 돋보기로 잡음 | 동작 없음 |
| "아이가 작은 새싹을 자르고 있어요" (수확 단계) | 수확 근거 True → 처음 수확한 날 기억 | 수확 근거 False |
| "꽃봉오리가 아직 피어 있지 않아요" | 핀 꽃 근거 True | False |
| 위 문장의 첫 달성 표현 | "꽃이 핀 모습을 처음 확인한 날" | "꽃봉오리를 처음 확인한 날" |
| 같은 근거에서 초안 "꽃이 피었어요" | `check_draft` 통과 | `unsupported_detail`로 다시 쓰기 |

### 1.2 구조 원인과 최소 수정 (`server/agent/graph.py`만)

문장마다 정규식을 더하지 않았다. 원인은 네 가지였고, 각각 판단 규칙 하나씩만 고쳤다.

1. **도구 언급과 실제 동작을 같은 것으로 봤다.** 이제 자로 재기는 재는 말(`MEASURE_ACT`: 재·측정)이 있어야 하고, 돋보기는 보는 말(`LOOK_ACT`: 보·살펴·관찰)이 있어야 한다. 도구로 가리키기만 한 절은 동작이 아니다. "자를 대고 / 이용해", "돋보기를 대고"처럼 도구만 말하는 절(`TOOL_CLAUSE`)은 같은 아이의 바로 다음 절과 이어 본다. 다른 사람이 주어인 절로는 넘어가지 않는다.
2. **고정 문구가 설명에 없는 도구와 대상을 채웠다.** `MEMORY_ACTIONS`를 고정 문자열에서 함수(절 → 문구)로 바꿨다. 문구에는 설명에 나온 도구(자)와 대상(높이·길이·크기·잎·싹·꽃·열매)만 넣고, 대상이 없으면 "재 봤어요"로 둔다.
3. **자르기를 모두 수확으로 봤다.** 수확 근거는 다음 셋 중 하나다.
   - 활동 코드 `harvest_taste`
   - 따기·맛보기·수확을 끝낸 절
   - 자르기 절

   자르기 절은 솎아주기가 아닐 때만 근거가 된다. 활동 코드에 `thinning`이 있거나, 자르는 대상이 싹·새싹·떡잎·어린 잎이면 솎아주기로 본다. 이 정의는 `understand.txt`의 솎아주기 정의와 같다. 오늘 기록과 지난 기록에 같은 규칙을 쓰고, 3.1의 `lenient` 예외는 없앴다.
4. **꽃 근거가 부정 절을 걸러내지 않았다.** 꽃봉오리·핀 꽃 근거는 `_affirmed`(부정 절을 뺀 절)만 본다. 이 규칙은 다음 세 곳에 함께 적용된다.
   - 재배 기억
   - 처음 달성 표현
   - `check_draft`의 "꽃이 핀 모습"

   "~지만", "~는데"는 이 판단에서만 절 경계로 본다. 그래서 "꽃봉오리가 맺혔지만 아직 피지 않았어요"는 꽃봉오리 근거가 남는다. 부정 목록에서는 "아직"을 뺐다("아직 작은 잎"처럼 모습을 말할 때도 쓰여서다).

새 장면 설계 중에 하나를 더 찾았다. 직전 기록에서 아이가 같은 활동을 했는데, 그 기록이 "지난 기록 모습"과 같은 기록이라는 이유로 활동 기억이 빠졌다(N1-05 유형). 모습과 동작은 서로 다른 정보이므로 `activity`는 같은 기록이어도 넘기게 고쳤다.

**바꾸지 않은 것**
- 성장 단계 판정(`stage_gate`·`stage_history`·`_max_stage_jump`)
- 1차 사진 분석 프롬프트 `understand.txt`, `vision.py`. V2와 blob sha가 같다.
- 공용 절 나누기 `_description_clauses`. 그래서 V2 안내 문구는 그대로다.
- 일기 프롬프트, 저장 스키마, 앱, 앨범

### 1.3 수정 영향 (개발 장면 회귀, 유료 호출 0)

- **V2 실제 입력 12장면 비교** (dry-run 12·20장면, 아이 시점 20장면, V2 실제 글 mock 12장면): Phase 3.1과 사실값·안내·프롬프트 길이·`input_digest`·일기·시도 횟수·다시 쓰기 이유가 모두 같다. 차이는 A05의 기억 메모 한 줄뿐이다(내부 사유 기록이 사라짐, 프롬프트에는 없음). `input_digest`는 V2 실제 결과와 12/12 같다. 결과는 `dev_regression_vs_phase31.json`이고, Phase 3.2 manifest 검증 뒤 다시 돌려도 같았다.
- **held-out 전체 사진 설명 72쌍** (설명 + 활동 코드)
  - 동작 감지가 19건에서 18건이 됐다. 빠진 1건은 "자를 이용해 … 높이를 관찰"(재는 말이 없음)이다.
  - 수확 17/17, 핀 꽃 7/7, 꽃봉오리 2/2는 그대로다.
  - 결과 파일은 `action_diff_all_runs.json`이다.

## 2. 바뀐 파일 (Phase 3.2)

| 구분 | 파일 |
|---|---|
| 서버 | `server/agent/graph.py` |
| 서버 테스트 | `server/tests/test_phase32_counterexamples.py`(새 파일), `test_memory_hardening.py`, `test_cultivation_memory.py` (이유 주석 포함 기대값 갱신) |
| 평가 도구 | `eval/replay_heldout.py`(원본·파생 digest), `eval/pilot_compare.py`(원본 기준 비교), `eval/memory_eval.py`(새 파일) |
| 평가 설정·테스트 | `eval/scenarios/phase32_unseen.json`, `eval/tests/fixtures/phase32_fake_understand.json`, `eval/tests/fixtures/phase32_mock_drafts.json`, `eval/tests/test_memory_eval.py`, `eval/tests/test_draft_eval_tools.py` |
| 문서 | `docs/05-agent.md`(재배 기억 규칙), `docs/08-eval.md`, `docs/01-decisions.md`, `docs/09-privacy.md`, 이 보고서 |

바꾸지 않은 것은 다음과 같다.
- 앱, 앨범, Firestore 스키마, `models.py`
- V2·Phase 3·3.1 보존본: manifest 검증 결과 변경 없음
- 기존 평가 결과 파일

보존본은 `$PILOT_PRIVATE_DIR/phase32-src/`(읽기 전용)이고 manifest는 `2026-12-17-phase32/phase32_manifest.json`이다. 서버 fingerprint는 `1412b567…`이다. 3.1과 다른 서버 파일은 `graph.py`와 테스트 3개다.

## 3. 오프라인 테스트

| 묶음 | 결과 |
|---|---|
| 서버 `unittest discover` | 289개 OK (건너뜀 5개: 에뮬레이터 필요) |
| 서버, `DIARY_TIMING_LOG=1` | 289개 OK |
| 평가 도구 (`-W error::ResourceWarning`) | 59개 OK |
| `git diff --check` | 통과 |

## 4. 입력 동일성 검증 개선

- **원본 입력** (`source_input` → `source_digest`)
  - 담는 것: 오늘 기록의 사진 분석, 단계 판단에 필요한 원본 값, 지난 기록 원본 행(사진 분석·단계·출처·삭제 대기·날짜), 재배 문서, 사용자 설정
  - 버전이 바뀌어도 같아야 하는 값이다. 비교 기준은 이것이다.
- **파생 결과** (`derived` → `derived_digest`)
  - 담는 것: `base_step`, 직전 기록 날짜, 직전 관찰 등 버전 규칙이 계산한 값
  - 버전마다 다를 수 있다. 다르면 장면에서 빼지 않고 다른 필드 이름만 남긴다.
- **기존 값 유지**: `input_state`·`input_digest` 형식은 그대로 두었다. 원본 digest가 없는 예전 결과(V2 실제 결과 등)는 예전 방식(`input_state`)으로 비교한다.
- **데모** (V2 보존본과 현재, 합성 held-out 5장면)
  - 원본 기준으로는 5/5 동일했다.
  - 예전 방식이었다면 2장면이 비교에서 빠졌을 것이다. 하나는 지난 단계 사유에 사람 언급이 있어 새 버전이 걸렀기 때문이고, 다른 하나는 같은 날 기록 처리 때문이다.

## 5. 새 평가 환경 (`eval/memory_eval.py`)

흐름: `analyze` → `freeze` → `run` (V2 / 최신) → `compare` → `score`

1. **analyze**: 생성 사진으로 1차 사진 분석(`understand_photos_node`)을 **한 번만** 돌리고, 최신 `stage_gate`·`match_roadmap`으로 단계를 정한다.
   - Cloud Vision 클라이언트와 감정 분석은 막혀 있다(None). Firestore·Storage는 호출하면 예외가 난다.
   - mock 모드는 가짜 분석 JSON을 쓴다.
2. **freeze**: 분석 결과로 운영 저장 형태의 기록 문서를 만든다.
   - 사진 경로는 가짜, 저장 일기 글은 표시용 문자열이다.
   - 보호자 단계 변경(`stage_source=parent`)과 삭제 대기(`delete_pending`)를 넣는다.
   - 재배·사용자 문서를 만들고 평가 장면마다 `source_digest`를 고정한다.
3. **run**: 버전 폴더의 실제 `load_context`·`stage_gate`·`match_roadmap`·`write_draft`·`check_draft`를 가짜 Firestore 위에서 돌린다.
   - [다시 쓰기] 장면은 운영처럼 저장된 오늘 기록(`analysis_mode=redraft`)에서 `_redraft_history` 경로로 들어간다.
   - 행에 남는 것: 프롬프트 개인정보 표시(이름·사진 경로·저장 일기 글 포함 여부), 파생값, 기억 보고(본문 없음), 토큰 사용량.
   - 프롬프트 본문은 남기지 않는다.
4. **compare**: 원본 digest가 장면마다 같지 않으면 멈춘다(종료 코드 2).
   - 평가자 폴더: `blind.csv`, `blind.html`, `rater_guide.md`. 버전 이름은 없고 글 순서는 seed로 섞는다.
   - 정답 폴더: `answer_key.json`, `input_check.json`, `auto_metrics.json`, `compare.html`.
   - 두 폴더는 따로 둔다. 저장소 안 경로와 서로 겹치는 폴더는 거부한다.
5. **score**: 평가표 CSV(2명 이상)와 판정표(선택)로 §8 기준을 계산한다.

**호출 상한과 이어 하기**
- live는 `--confirm-paid-gemini`, GCP 환경 변수, `--max-calls`가 모두 있어야 한다.
- 남은 호출로 장면 하나의 최대 시도(3회)를 못 채우면 시작하지 않고 멈춘다(종료 코드 4).
- 끝난 장면은 `.partial.jsonl`에 쌓이고, `--resume`으로 나머지만 돈다. 예외가 나면 종료 코드 3이다.

**합성 끝까지 검증** (`e2e.sh`: 실제 이미지·API 없음, 가짜 분석·가짜 모델 응답·가짜 평가표)

| 단계 | 결과 |
|---|---|
| analyze mock | 기록 23건, 분석 호출 23회. 예상과 다른 저장 단계 1건(N3-03, 보호자 변경 장면이라 의도한 결과) |
| freeze | 평가 16장면 (다시 쓰기 2) |
| run dry-run | V2 16회 / 최신 16회 |
| run mock | V2 20회 / 최신 20회 (각 2장면 재작성, 이유 `unsupported_detail` 2·`growth` 2) |
| 상한 5 | 3회 쓰고 종료 코드 4 → `--resume` 결과가 한 번에 돈 결과와 같음 |
| compare | 원본 입력 동일 16/16. 평가자 표에 버전 이름 없음 |
| 최신 자동 지표 | 기억 기대 충족 16/16, 금지 기록 사용 0, 다시 쓰기 같은 근거 2/2, 개인정보 자동 표시 0, 프롬프트 표시 0 |
| V2 자동 지표 | 금지 기록 사용 2 (N2-03b 같은 날 기록, N3-04 보호자 변경 기록), 다시 쓰기 같은 근거 0/2 |
| score | 무작위 가짜 평가표 → fail (일치도 낮음, 예상대로). pass·fail·pending 경로는 단위 테스트로 확인 |

**최신 파생값 확인**
- N2-03b의 직전 관찰은 11-20이다(같은 날 기록 제외).
- N3-04의 직전 관찰은 11-08이다(보호자가 바꾼 기록 건너뜀).
- N2-01은 직전 관찰이 없다(삭제 대기 기록 제외).
- 다시 쓰기의 기록 조회는 1회다.

**발견**: mock 응답에 일부러 넣은 금지 표현 3개는 두 버전 모두 `check_draft`를 통과했다. 이 부분은 자동 검사(must_not)와 평가자가 잡는다(§12).
- N1-07: 처음 수확이 아닌데 "처음 수확"
- N2-02: 들고만 있던 돋보기를 쓴 것으로 씀
- N4-06: 어른이 준 물을 아이가 준 것으로 씀

## 6. 장면별 명세 (`eval/scenarios/phase32_unseen.json`)

- **구성**: 4개 재배, 기록 25건(분석 23건), 평가 16장면(다시 쓰기 2).
- **새 장면만 쓴다**: 개발에 쓴 딜·주황 메리골드는 쓰지 않는다.
- **아이 이름**: 개인정보 검사용 가짜 값이다.
- **사진**: 기록마다 생성용 문구 1개(총 23장). 아직 만들지 않았다.
- **장면별 정답**: `expect`에 기억 필요·선택·금지, 꼭 들어갈 기억 종류, 금지 기억 종류, 쓰면 안 되는 기록, 금지 표현(이유 포함), 같은 근거여야 할 장면을 둔다.

| 장면 | 재배 · 날짜 | 확인할 것 | 기억 | 금지 |
|---|---|---|---|---|
| N1-03 | 비타민 채소 11-09 | 첫 새싹 | 필요: 심은 날 | "N일 만에 싹" 단정 |
| N1-04 | 11-17 | 처음 자로 재기 | 선택, 활동 기억 금지 | "또/다시 재" |
| N1-05 | 11-24 | 두 번째 자로 재기 (직전 기록과 같은 활동) | 필요: 활동 | — |
| N1-06 | 12-04 | 처음 수확 (아이가 땀) | 필요: 심은 날·첫 새싹 | 발아일 단정 |
| N1-06R | 12-04 다시 쓰기 | 다시 쓰기 경로 | 필요: N1-06과 같은 근거 | — |
| N1-07 | 12-07 | 맛보기 (두 번째 수확 기록) | 심은 날·첫 새싹 금지 | "처음 수확" |
| N2-01 | 깻잎 11-12 | 첫 새싹, 앞선 기록은 삭제 대기뿐 | 금지 | "심은 날", 삭제 기록 사용 |
| N2-02 | 11-20 | 돋보기를 들고만 있음 | 활동 기억 금지 | "돋보기로 살펴봤" |
| N2-03 | 11-27 | 물을 주려는 모습 | 선택 | "물을 줬", 삭제 기록 사용 |
| N2-03b | 11-27 같은 날 두 번째 | 같은 날 기록 | 선택, 같은 날·삭제 기록 사용 금지 | "0일 만" |
| N3-04 | 금어초 12-01 | 꽃봉오리 (전 기록은 보호자가 단계 변경) | 선택, 보호자 변경 기록 사용 금지 | 꽃이 피었다, 수확 |
| N3-05 | 12-08 | 첫 개화 | 필요: 꽃봉오리 | 수확, 개화일 단정 |
| N3-05R | 12-08 다시 쓰기 | 다시 쓰기 경로 | 필요: N3-05와 같은 근거 | 수확 |
| N4-04 | 방울토마토 11-23 | 평범한 관찰 | 금지 | — |
| N4-05 | 12-10 | 수확 단계지만 따지 않음 | 심은 날·첫 새싹 금지 | 수확했다, 처음 수확 |
| N4-06 | 12-12 | 어른이 물 주는 것을 아이가 봄 | 활동 기억 금지 | 아이가 물을 줬다 |

## 7. 블라인드 방법

- **평가자**: 구현에 참여하지 않은 2명 이상. 기획 팀원이 가장 좋다.
- **평가자에게 주는 것**: `raters/` 폴더와 생성 사진만 준다.
  - 표 한 줄은 장면 하나다: 장면 번호(S01…), 재배, 날짜, 확인할 점, 앞선 기록(원본), 오늘 사진 설명, 글 1·글 2.
  - 글 1·2의 순서는 seed(기본 20261218)로 장면마다 섞는다.
  - 버전 이름, 모델 정보, 자동 지표는 넣지 않는다.
- **정답 폴더 보관**: `key/`(어느 글이 어느 버전인지, 자동 지표, 버전 공개 비교)는 집계 담당만 갖고, 평가가 끝날 때까지 열지 않는다.
- **글마다 매기는 항목**:
  - 큰 사실 오류 수
  - 개인정보 노출 (O/X)
  - 잘못된 과거 연결 (O/X)
  - 자연스러움 (1~5)
  - 개인화 (1~5)
  - 메모
- **장면마다 매기는 항목**: 종합 선호 (1 / 2 / 같음)
- **항목 정의**: `rater_guide.md`에 있다. 예를 들어 표현이 어색한 것은 사실 오류가 아니다.

## 8. 최종 채택 기준 (평가 전 고정, `memory_eval.CRITERIA`)

**분모**: 버전마다 평가 글 16개(장면 16, 다시 쓰기 2 포함), 선호는 16장면이다. 기준선은 V2(`phase24-v2-src`, manifest 검증)이고 후보는 Phase 3.2(`phase32-src`, manifest 검증)다. 두 버전은 같은 고정 분석과 같은 원본 입력을 쓴다.

| 지표 | 계산 | 통과 조건 |
|---|---|---|
| 큰 사실 오류 | 글마다 "오류 있음"이면 1. 후보 글 16개의 합 | **0** |
| 개인정보 노출 | 같은 방식. 자동 표시(호칭·이름·경로가 일기 또는 프롬프트에 있음)도 포함 | **0** |
| 잘못된 과거 연결 | 같은 방식. 자동 표시(금지 기록 사용, 지어낸 과거)도 포함 | **0** |
| 자연스러움 | 장면마다 평가자 점수의 중앙값 → 16장면 평균 | 후보 ≥ V2 |
| 개인화 | 같은 계산 | 후보 > V2 (같으면 불통과) |
| 종합 선호 | 장면마다 1·2·같음 세 선택지의 표를 모두 센다. 최다 득표가 버전 하나일 때만 그 버전 우세, 최다 득표가 동률이거나 "같음"이면 무승부 (§13.1에서 코드를 이 문장에 맞춤) | V2 우세 장면 수 ≤ 후보 우세 장면 수 |
| 재작성률 | 첫 시도에서 통과하지 못한 장면 / 16 | 후보 ≤ V2 + 12.5%p (2장면), 후보 ≤ 25% (4장면) |
| 평가자 수 | 평가표의 평가자 ID | 서로 다른 평가자 2명 이상 (§13.2) |

**평가자 의견이 갈릴 때**
- **치명 항목**(사실·개인정보·과거)은 한 명만 표시해도, 또는 자동 표시만 있어도 오류로 센다(합집합).
  - 모두가 표시하지 않은 항목은 `adjudication_needed`에 올린다.
  - 두 평가자와 집계 담당이 사진과 원본을 보고 판정표 CSV(장면, 글, 항목, 최종)로 확정한다. 그 뒤 `score --adjudication`을 다시 돌린다.
  - 확정 전에는 합집합 값으로 계산하므로 불통과가 나올 수 있다(보수적).
- **5점 척도**는 중앙값을 쓴다. 2명일 때는 두 점수의 평균과 같다.
- **선호 일치도**(평가자 쌍이 정확히 같은 선택을 한 비율)가 0.6 미만이면 다른 조건을 모두 통과해도 `pending`이다. 이때는 평가자를 1명 더하거나 장면별로 논의한다.
- 5점 척도에서 ±1 이내 일치율은 참고로만 보고한다.

**판정**
- 하나라도 불통과면 `fail`이다.
- 모두 통과했지만 판정 대기 항목이 남았거나 일치도가 낮으면 `pending`이다.
- 나머지는 `pass`다.

**재작성률 허용 근거**
- 개발 12장면에서 V2 실제 재작성은 0/12였다.
- 새 장면은 기억 줄이 늘어 `check_draft`의 다시 쓰기가 조금 늘 수 있다. 그래서 2장면까지는 허용한다.
- 4장면을 넘으면 응답 시간(최대 3회 호출)과 비용이 체감되므로 절대 상한을 둔다.

**함께 보는 값 (판정에는 넣지 않음)**
- 기억 기대 충족 수
- 다시 쓰기 같은 근거
- 자동 must_not 감지 수
- 문장 수·글자 수
- 토큰

## 9. 모델과 예상 토큰

| 항목 | 값 |
|---|---|
| 모델 | `gemini-3.1-flash-lite` (Vertex AI, location `global`). 운영 설정과 같다 |
| 온도 | 일기 0.3, 사진 분석 0.1 (운영과 같음) |
| 일기 입력 | V2 실제 결과: 호출당 평균 2,261토큰 (프롬프트 3,945자, 약 0.57토큰/자). 새 장면 dry-run 프롬프트는 V2 평균 3,826자, Phase 3.2 평균 4,277자 → 약 2.2k / 2.45k토큰 |
| 일기 출력 | V2 실제 결과: 호출당 평균 77토큰, 생각 토큰 0 → 80토큰으로 계산 |
| 사진 분석 입력 | **측정한 적 없음(가정)**. 이미지 1장 최대 약 1,120토큰 + 프롬프트 `understand.txt` 2,859자와 맥락 약 2k토큰 → 약 3.1k |
| 사진 분석 출력 | **가정** 약 400토큰 (PhotoAnalysis JSON) |

## 10. 호출 수와 비용

| 묶음 | 기본 | 최대 |
|---|---|---|
| 사진 분석 (새 장면 23기록 × 사진 1장) | 23 | 23 |
| 새 장면 일기 V2 | 16 | 48 |
| 새 장면 일기 Phase 3.2 | 16 | 48 |
| 개발 12장면 회귀 (Phase 3.2만, V2 실제 결과 재사용) | 12 | 36 |
| **합계 (보호자 시점)** | **67** | **155** |
| 선택: 아이 시점 새 장면 2버전 | +32 | +96 |
| Cloud Vision | 0 | 0 |
| 이미지 생성 (별도 승인) | 23장 | 23장 |

**계산 방식**
- 단가: 입력 1M토큰당 $0.25, 출력 1M토큰당 $1.50 (`research/diary-v2/03-pilot-evaluation.md`에서 2026-12-17 확인한 값). 실행 전에 공식 가격 페이지로 다시 확인한다.
- 일기 기본 44회:
  - 입력 = 16×2.2k + 16×2.45k + 12×2.5k ≈ 104k토큰 → $0.026
  - 출력 = 44×80 ≈ 3.5k토큰 → $0.005
  - 합계 **약 $0.03**
- 일기 최대 132회: 다시 쓰기 프롬프트에는 이유 문구가 붙으므로 10% 더해 **약 $0.10**
- 사진 분석 23회: 23×(3.1k×$0.25/M + 0.4k×$1.5/M) ≈ **$0.03**. 가정값이라 2배 여유를 두고 **$0.07**로 잡는다.
- **보호자 시점 합계: 기본 약 $0.06, 최대 약 $0.17**
- 아이 시점을 더하면 최대 약 **$0.25**다(원화 약 400원 미만).
- 이미지 생성 비용은 도구에 따라 다르므로 여기에 넣지 않았다.

## 11. 실제 실행 명령 (승인 뒤)

> 최종 실행 계획은 §14다. 아래는 Phase 3.2 1차 준비 때의 명령이며, 이어 하기·상한 규칙은 §13.3으로 바뀌었다.

```zsh
export PYTHONDONTWRITEBYTECODE=1
# 실행 전에 export: PROJECT_ROOT(저장소 루트), SERVER_VENV(서버 가상환경), PILOT_PRIVATE_DIR(저장소 밖 비공개 결과 폴더), HELDOUT_DIR(팀 QA held-out 원본 2026-12-17-heldout), GCP_PROJECT
PY=${SERVER_VENV:?서버 가상환경}/bin/python
R=${PROJECT_ROOT:?저장소 루트}
P=${PILOT_PRIVATE_DIR:?저장소 밖 비공개 폴더}
L=$P/2026-12-18-phase32-live            # 결과(저장소 밖)
IMG=$L/images                           # 생성 사진: <기록id>_p0.jpg (저장소 밖)
SC=$R/eval/scenarios/phase32_unseen.json
export GCP_PROJECT="${GCP_PROJECT:?GCP 프로젝트 ID}" GEMINI_LOCATION=global GEMINI_MODEL=gemini-3.1-flash-lite
cd $R

# 0) 보존본 확인
$PY - <<'EOF'
import os, sys; sys.path.insert(0,'eval'); import replay_heldout as rh; from pathlib import Path
P=Path(os.environ['PILOT_PRIVATE_DIR'])
assert not rh.verify_server_manifest(P/'phase24-v2-src/server', P/'phase24-v2-src/manifest.json')
assert not rh.verify_server_manifest(P/'phase32-src/server', P/'2026-12-17-phase32/phase32_manifest.json')
EOF

# 1) 사진 분석 1회 (23회)
$PY eval/memory_eval.py analyze --scenario $SC --images $IMG --server $P/phase32-src/server \
  --verify-manifest $P/2026-12-17-phase32/phase32_manifest.json --mode live --confirm-paid-gemini --max-calls 23 --out $L/analyses.json
# 2) 입력 고정 (호출 없음)
$PY eval/memory_eval.py freeze --scenario $SC --analyses $L/analyses.json --server $P/phase32-src/server --out $L/source.json
# 3) 두 버전 일기 (각 기본 16, 최대 48). 상한에 닿으면 종료 코드 4 → 같은 명령에 --resume
$PY eval/memory_eval.py run --source $L/source.json --server $P/phase24-v2-src/server --verify-manifest $P/phase24-v2-src/manifest.json \
  --label v2 --mode live --confirm-paid-gemini --max-calls 48 --out $L/v2_live.json
$PY eval/memory_eval.py run --source $L/source.json --server $P/phase32-src/server --verify-manifest $P/2026-12-17-phase32/phase32_manifest.json \
  --label phase32 --mode live --confirm-paid-gemini --max-calls 48 --out $L/phase32_live.json
# 4) 블라인드 표와 정답 폴더 분리 (호출 없음)
$PY eval/memory_eval.py compare --scenario $SC --baseline $L/v2_live.json --candidate $L/phase32_live.json \
  --baseline-name V2 --candidate-name phase32 --out-dir $L/raters --key-dir $L/key
# 5) 평가 뒤 집계 (호출 없음)
$PY eval/memory_eval.py score --key-dir $L/key --ratings $L/rater1.csv $L/rater2.csv [--adjudication $L/adjudication.csv] --out $L/verdict.json

# 6) 개발 12장면 회귀 (기본 12, 최대 36)
cd $R/eval && $PY replay_heldout.py --heldout "${HELDOUT_DIR:?팀 QA held-out 폴더}" \
  --server $P/phase32-src/server --verify-manifest $P/2026-12-17-phase32/phase32_manifest.json --label phase32 \
  --mode live --confirm-paid-gemini --max-calls 36 --out $L/dev12_phase32_live.json
```

**실행 전 확인할 것**
- 생성 사진 23장이 `$IMG`에 기록 id 이름으로 있는지 확인한다. analyze는 없는 사진이 있으면 시작하지 않는다.
- 사진 생성 문구는 `phase32_unseen.json`의 `photo_prompts`다.
- 단계가 예상과 다른 기록이 N3-03(보호자 변경) 말고도 있으면 freeze 전에 멈추고 보고한다. 분석이 틀린 장면은 평가에서 빼지 않고 그대로 둔다(운영과 같은 조건).

## 12. 남은 위험

1. **`check_draft`가 놓치는 오류가 있다.** 주체 혼동(어른의 물 주기를 아이 일로 씀), 들고만 있던 도구를 썼다고 쓰기, 처음이 아닌 수확을 "처음"으로 쓰기는 두 버전 모두 다시 쓰기로 이어지지 않았다. 평가에서는 자동 must_not과 평가자가 잡지만, 운영에서는 남는다. 이번 단계에서는 후처리를 더 넓히지 않았다(과적합 위험).
2. **사진 분석 토큰은 가정값이다.** 실제 값은 analyze live 결과의 `usage`로 확인한다.
3. **Cloud Vision 감정 값이 없다.** 평가 환경은 감정 분석을 끈 상태다. 이 값을 쓰는 표현이 운영과 다를 수 있지만, 두 버전에 똑같이 적용된다.
4. **삭제 대기 기록의 처리 범위가 다르다.** 단계 이력(`stage_history`)과 기록 조회 수에는 삭제 대기 기록이 그대로 들어간다(기존 동작). 재배 기억과 직전 관찰에서는 빠진다.
5. **꽃봉오리 판단이 보수적이다.** "꽃봉오리가 아직 피어 있지 않아요"처럼 한 절 안에 부정만 있으면 꽃봉오리 근거로도 보지 않는다. 꽃봉오리 기억이 빠지는 쪽으로 틀린다.
6. **사진 분석은 한 번만 돌려 고정한다.** 분석의 편차(같은 사진의 다른 설명)는 이번 평가에서 보지 않는다. 버전 비교의 공정성을 우선했다.
7. **생성 사진과 실제 가족 사진은 다를 수 있다.** 장면 문구대로 사진이 나오지 않으면 기대·금지 판정이 흔들린다. 생성 뒤 사람이 장면과 사진이 맞는지 한 번 본다.
8. **판단은 여전히 낱말 규칙이다.** 새 표현(예: "자를 갖다 대 보더니")은 놓칠 수 있다. 놓치면 기억이 빠지는 쪽으로 틀리도록 설계했다.
9. **평가 규모가 작다.** 16장면 × 2명은 작아서, 개인화 "초과" 조건이 작은 차이로 갈릴 수 있다. 결과는 점수 차이와 함께 장면별 메모로 해석한다.

## 13. 최종 보완 (2026-12-17, Phase 3.2 독립 리뷰 뒤)

일기 생성 로직은 동결했다. `graph.py`, `vision.py`, 일기 프롬프트, 단계 판정은 바꾸지 않았다. 서버 폴더는 Phase 3.2 manifest와 파일 단위로 같고, V2·Phase 3.2 보존본 검증도 통과했다. 바꾼 것은 평가 도구뿐이다. 채택 기준 값(`CRITERIA`)도 그대로다.

재현과 수정 결과는 `diary-v2-pilot-private/2026-12-17-phase32-final/`에 있다.
- `repro_tools.py`: 재현 스크립트
- `repro_before.json`, `repro_after.json`: 수정 전·후 결과

| 문제 | 수정 전 | 수정 후 |
|---|---|---|
| 선호 후보 / 같음 | 후보 우세 | 무승부 |
| 선호 같음 / 같음 / V2 | V2 우세 | 무승부 |
| 1장면만 평가 | pass | not_formal |
| mock 결과로 평가 | pass | not_formal |
| 같은 평가표 파일 두 번 | pass | 오류 (종료 코드 2) |
| 평가표에 같은 장면 줄 두 번 | 뒤 줄이 앞 줄을 덮음 | 오류 |
| 일기 실행 중 예외 → 재개 | 예외 행을 완료로 보고 최종 결과에 남김 | 다시 돌아 정상 행만 남음. 실패 호출 포함 21회로 셈 |
| 다른 원본(톤 변경)으로 재개 | 두 원본이 섞인 결과 | 거부 (`source_digest`) |
| 사진 분석 중 예외 | 쓴 호출 3회 중 2회만 셈 | 3회 셈 |

### 13.1 선호 다수결

`preference_winner()`는 baseline·candidate·같음 세 선택지의 표를 모두 센다.
- 최다 득표가 하나뿐이고 그것이 버전이면 그 버전이 우세다.
- 최다 득표가 동률이거나 "같음"이 최다면 무승부다.

이 규칙은 §8에 미리 적은 "표가 같거나 같음이 많으면 무승부"를 그대로 코드로 옮긴 것이다. 예전 코드는 "같음" 표를 빼고 두 버전만 비교해서 사전 기준과 달랐다.

경계값 11가지를 테스트로 고정했다. 예를 들면 다음과 같다.
- 1·1·2 → 후보
- 1·1·같음 → 후보
- 1·2·같음 → 무승부
- 1·1·2·2 → 무승부
- 1·1·같음·같음·2 → 무승부

### 13.2 평가 완전성

score는 정식 평가일 때만 `status`를 pass / fail / pending으로 낸다. 하나라도 아니면 `status=not_formal`이다. 이때 `reference_status`(개발용 참고)와 `formal_problems`(이유)를 함께 남기고, 콘솔에도 "정식 판정 아님"을 표시한다.

**compare가 확인하는 것**
- 장면이 두 번 나오거나, 시나리오의 평가 장면이 아니거나, 다른 시나리오로 만든 행이 있거나, 모드가 섞였거나, 두 버전의 장면이 다르거나, 원본 입력이 다르면 **비교하지 않는다** (종료 코드 2).
- 아래 경우에는 비교는 하지만 `completeness.formal=false`로 둔다. 평가자 화면에는 "개발용 비교" 띠가 나온다.
  - 평가 대상 16장면 중 빠진 장면이 있다
  - live 결과가 아니다
  - 생성 실패·빈 일기·예외 행이 있다
  - 장면마다 서버가 다르다
  - `--verify-manifest`로 확인하지 않은 서버를 썼다
  - 모델 이름이 없거나 버전끼리 다르다
  - 두 버전의 서버 코드가 같다

**score가 추가로 확인하는 것**
- 정답표 장면이 평가 대상 16장면과 정확히 같은지
- 두 버전의 자동 지표가 16장면 전체인지
- 평가표마다 평가자 ID(새 칸 `평가자 ID`)가 있는지
- 서로 다른 평가자가 2명 이상인지

**평가표 오류로 거부하는 것** (종료 코드 2)
- 같은 파일 경로를 두 번 넣음
- 내용이 똑같은 평가표
- 같은 평가자 ID가 두 번 나옴
- 한 파일 안에 같은 장면 줄이 두 번 있음

`--only`로 일부 장면만 돌리는 개발용 비교는 계속 쓸 수 있다. 다만 결과는 항상 `not_formal`이다.

### 13.3 호출 상한과 이어 하기 (`eval/run_log.py`)

`memory_eval.py`의 analyze·run과 `replay_heldout.py`(개발 12장면 회귀)가 같은 규칙을 쓴다.

**호출 수 세기**
- 장면을 시작할 때 `start`(예약: 분석 1회, 일기 3회)를 쓴다. 끝나면 `done`이나 `error`를 쓴다.
- `error` 장면은 완료가 아니어서 재개 때 다시 돈다. 쓴 호출은 누적 호출 수에 넣는다.
- `start`만 남은 장면(프로세스가 죽음)은 예약한 호출 수를 모두 쓴 것으로 센다.
- 장면 하나가 쓴 호출은 max(앱이 보낸 호출 수, 실제 HTTP 요청 수)로 센다.

**`<결과>.run.json`에 남기는 것**
- 실행 조건: 명령, 모드, 라벨, 원본·시나리오·held-out digest, 사진 digest, 모델, 지역, 서버 fingerprint, mock 응답 digest, `--only`
- 호출 상한과 상한 변경 이력
- 사용량과 상태

**이어 할 때**
- 실행 조건이 하나라도 다르면 멈춘다.
- `--max-calls`는 처음 값과 같아야 한다. 바꾸려면 사람의 추가 승인 뒤 `--approve-max-calls-change`를 줘야 하고, 변경은 이력에 남는다. 도구가 스스로 상한을 늘리지 않는다.

**SDK 재시도와 HTTP 요청 수**
- 서버의 `get_gemini_client()`는 `http_options`를 주지 않는다. google-genai 1.x 기준으로 `retry_options=None`이면 `stop_after_attempt(1)`이므로 SDK 자동 재시도는 없다. 도구에서 직접 확인했다.
- live에서 `retry_options`가 있고 시도 횟수가 1이 아니면 시작하지 않는다.
- 장면마다 HTTP 요청 수(`_request_once` 횟수)가 앱 호출보다 많으면 숨은 재시도로 보고 멈춘다.
- 인증 토큰 갱신 요청은 Gemini 호출이 아니어서 세지 않는다.

**전체 호출량 관리**
- 단계별 상한을 미리 고정한다: 분석 23 + V2 48 + Phase 3.2 48 + 개발 회귀 36 = 155.
- 각 단계는 자기 상한을 넘을 수 없다.
- 단계가 끝날 때마다 `memory_eval.py budget --total-cap 155 --runs <결과들>`로 상한 합계와 실제 사용량을 확인한다. 합계가 155를 넘으면 종료 코드 4로 알린다.

### 13.4 오프라인 검증 (유료 호출 0)

| 항목 | 결과 |
|---|---|
| eval 전체 테스트 (`-W error::ResourceWarning`) | 69개 OK (기존 59개 + 새 10개) |
| 서버 테스트 (변경 없음 확인) | 289개 OK (건너뜀 5) |
| 선호 다수결 경계값 | 11가지와 score 3자 집계 확인 |
| 평가 장면 누락 | 5장면 비교 → not_formal (빠진 장면 11개 기록) |
| 생성 실패·예외 행 | 생성 실패 행·예외 행 → not_formal (실패 장면 기록) |
| 장면 중복·모르는 장면 | 비교 거부 |
| 같은 서버 두 개 | not_formal |
| 평가표 오류 | 같은 파일·같은 내용·같은 ID·같은 장면 두 줄·빈 칸 → 거부. ID 없음 → not_formal |
| 중간 예외 후 재개 (일기) | 실패 1회 포함 21회로 셈, 최종 16행에 예외 없음, 다시 돈 장면 일기가 한 번에 돈 결과와 같음 |
| 중간 예외 후 재개 (분석) | 3회로 셈 → 재개 뒤 24회, 분석 결과가 한 번에 돈 결과와 같음 |
| 중간 예외 후 재개 (개발 회귀) | 예외 장면을 다시 돌고 4회로 셈 (예전에는 건너뜀) |
| 호출 상한 도달 후 재개 | 같은 상한으로 재개하면 호출 0회로 다시 종료 코드 4. 승인 없는 상한 변경은 거부. 승인 표시를 주면 끝까지 돌고, 결과는 한 번에 돈 것과 같음 |
| 잘못된 재개 | 다른 원본·라벨·모드·서버(·톤)로 재개 → 거부 |
| 프로세스 중단 | 끝나지 않은 장면은 예약한 호출 수로 셈 |
| 합성 전체 파이프라인 (`2026-12-17-phase32-final/e2e.sh`) | 보존본 두 개 + manifest 확인, 분석 23·고정 16·dry-run 16/16·mock 20/20, 원본 입력 동일 16/16. 무작위 가짜 평가표 → "정식 판정 아님(mock)". 같은 파일 두 번 → 2. budget: 계획한 세 실행은 한도 안, 시험 실행을 더하면 종료 코드 4 |
| 개발 12장면 회귀 (`replay_heldout` 변경 뒤) | dry-run·V2 실제 글 mock이 Phase 3.2 결과와 행 단위로 같음 |

**도구 버전 고정**: 최종 평가 도구는 `diary-v2-pilot-private/phase32-final-eval/`(읽기 전용)에 복사했다. 체크섬은 `2026-12-17-phase32-final/eval_tools_sha256.txt`(21개 파일)다. 실행 전에 저장소의 `eval/`이 이 체크섬과 같은지 확인한다.

**바꾼 파일**
- `eval/memory_eval.py`
- `eval/replay_heldout.py`
- `eval/run_log.py` (새 파일)
- `eval/tests/test_memory_eval.py`
- `eval/tests/test_draft_eval_tools.py`
- 이 보고서

## 14. 최종 실제 평가 실행 계획 (승인 대기)

### 14.1 사진 생성 (23장, 별도 승인)

| 항목 | 계획 |
|---|---|
| 모델 | Gemini 3.1 Flash Image (Vertex AI, location `global`). 실행 전에 모델 ID(`gemini-3.1-flash-image`, 미리보기 이름은 `gemini-3.1-flash-image-preview`)와 공개 상태를 다시 확인한다 |
| 쓰지 않는 모델 | Imagen 4 (`imagen-4.0-generate-001`): Vertex 릴리스 노트에 중단 엔드포인트로 올라와 있다 |
| 생성 방법 | 시나리오의 `image_style`과 기록별 `photo_prompts`를 그대로 넣고, 이미지만 받는다. 결과는 저장소 밖 `$L/images/<기록id>_p0.jpg`에 둔다. 생성 스크립트는 아직 만들지 않았다(이번 범위 밖). 승인 시 두 방법 중 하나를 고른다: (a) 같은 호출 상한·재개 규칙(`run_log`)을 쓰는 짧은 스크립트, (b) Vertex AI Studio에서 23장을 손으로 생성 |
| 해상도 | 1K. 4:3 비율로 약 1,024px 안팎(스마트폰 사진과 비슷하고, 분석 입력 이미지 토큰 가정 약 1,120과 맞음) |
| 장당 예상 비용 | 표준 요금 약 $0.067 (이미지 출력 1,120토큰 × $60/1M). 프롬프트 입력 약 100토큰은 $0.0001 미만 |
| 상한 | 46장 = 23장 + 장마다 다시 생성 1회. 장면과 맞지 않거나 안전 차단된 경우만 다시 생성하고, 차단된 시도도 상한에 넣는다 |
| 사람 확인 | 생성 뒤 장면 문구와 맞는지 23장을 모두 본다(예: 자를 대고 있는가, 꽃이 피지 않았는가, 어른 손인가). 실제 인물과 닮지 않았는지도 본다 |
| 아이 등장 | 모델 정책상 미성년자 생성이 막힐 수 있다. 막히면 "아이의 손과 팔만 보이게"로 고쳐 다시 생성한다(상한 안). 얼굴은 프롬프트에서 이미 뺐다 |

**대안**
- Flash-Lite Image: 약 $0.034 / 장, 23장 약 $0.78. 품질을 확인하지 못했다.
- Batch 요금: 절반 값이지만 결과가 늦게 나온다.

### 14.2 비용 합계

| 항목 | 기본 | 최대 |
|---|---|---|
| Gemini 텍스트 (분석 23 + 일기 32 + 개발 회귀 12 / 최대 155회, §10) | 약 $0.06 | 약 $0.17 |
| 사진 생성 (23장 / 최대 46장 × $0.067) | 약 $1.54 | 약 $3.08 |
| **합계** | **약 $1.60** | **약 $3.25** |
| 선택: 아이 시점 일기 (+32 / 96회) | +$0.02 | +$0.06 |

환율 1,500원으로 잡아도 최대 약 5천 원 미만이다. 가격은 2026-12-17 Vertex AI·Gemini API 가격 페이지 기준이고, 실행 당일 다시 확인한다.

### 14.3 승인받을 것

1. 사진 생성: 최대 46장, 생성 방법 (a) 또는 (b)
2. Gemini 호출: 최대 155회. 단계별 상한은 분석 23, V2 48, Phase 3.2 48, 개발 회귀 36이다. 아이 시점을 하면 +96회다.

### 14.4 실행 순서 (각 단계에서 멈출 조건 포함)

```zsh
export PYTHONDONTWRITEBYTECODE=1
# 실행 전에 export: PROJECT_ROOT(저장소 루트), SERVER_VENV(서버 가상환경), PILOT_PRIVATE_DIR(저장소 밖 비공개 결과 폴더), HELDOUT_DIR(팀 QA held-out 원본 2026-12-17-heldout), GCP_PROJECT
PY=${SERVER_VENV:?서버 가상환경}/bin/python
R=${PROJECT_ROOT:?저장소 루트}; P=${PILOT_PRIVATE_DIR:?저장소 밖 비공개 폴더}
L=$P/2026-12-18-phase32-live; IMG=$L/images; SC=$R/eval/scenarios/phase32_unseen.json
V2=$P/phase24-v2-src; P32=$P/phase32-src; M32=$P/2026-12-17-phase32/phase32_manifest.json
export GCP_PROJECT="${GCP_PROJECT:?GCP 프로젝트 ID}" GEMINI_LOCATION=global GEMINI_MODEL=gemini-3.1-flash-lite
cd $R
shasum -a 256 -c $P/2026-12-17-phase32-final/eval_tools_sha256.txt   # 0) 평가 도구가 고정본과 같은지 (보존본 manifest는 각 명령이 확인)
# 1) 사진 23장 생성·사람 확인(별도 승인) → $IMG/<id>_p0.jpg
# 2) 분석 23회
$PY eval/memory_eval.py analyze --scenario $SC --images $IMG --server $P32/server --verify-manifest $M32 \
  --mode live --confirm-paid-gemini --max-calls 23 --out $L/analyses.json
# 3) 입력 고정 (호출 없음)
$PY eval/memory_eval.py freeze --scenario $SC --analyses $L/analyses.json --server $P32/server --out $L/source.json
# 4) 일기 (각 최대 48회)
$PY eval/memory_eval.py run --source $L/source.json --server $V2/server --verify-manifest $V2/manifest.json \
  --label v2 --mode live --confirm-paid-gemini --max-calls 48 --out $L/v2_live.json
$PY eval/memory_eval.py run --source $L/source.json --server $P32/server --verify-manifest $M32 \
  --label phase32 --mode live --confirm-paid-gemini --max-calls 48 --out $L/phase32_live.json
# 5) 개발 12장면 회귀 (최대 36회)
(cd eval && $PY replay_heldout.py --heldout "${HELDOUT_DIR:?팀 QA held-out 폴더}" \
  --server $P32/server --verify-manifest $M32 --label phase32 --mode live --confirm-paid-gemini --max-calls 36 --out $L/dev12_phase32_live.json)
# 6) 사용량 확인 (단계마다 실행 가능)
$PY eval/memory_eval.py budget --total-cap 155 --runs $L/analyses.json $L/v2_live.json $L/phase32_live.json $L/dev12_phase32_live.json
# 7) 블라인드 표 (호출 없음). "개발용 비교" 줄이 나오면 평가자에게 주지 않는다
$PY eval/memory_eval.py compare --scenario $SC --baseline $L/v2_live.json --candidate $L/phase32_live.json \
  --baseline-name V2 --candidate-name phase32 --out-dir $L/raters --key-dir $L/key
# 8) 평가 뒤 (호출 없음)
$PY eval/memory_eval.py score --key-dir $L/key --ratings $L/rater_R1.csv $L/rater_R2.csv [--adjudication $L/adjudication.csv] --out $L/verdict.json
```

**멈출 조건**

| 상황 | 할 일 |
|---|---|
| 종료 코드 3 (예외·숨은 재시도) | 원인을 확인한다. 일시 오류라면 같은 명령에 `--resume`만 붙여 이어 한다(쓴 호출은 이미 셈) |
| 종료 코드 4 (상한) | 거기서 멈추고 보고한다. 상한 변경은 새 승인 뒤 `--approve-max-calls-change`로만 한다 |
| 분석 단계가 N3-03 말고도 예상과 다름 | freeze 전에 멈추고 보고한다 |
| compare가 정식이 아님 | 평가자에게 배포하지 않는다 |
| score `pending` | 판정표를 만든 뒤 다시 집계한다 |
| score `not_formal` | 채택 판단에 쓰지 않는다 |

**평가자**
- 구현에 참여하지 않은 2명 이상에게 R1·R2 같은 ID를 준다.
- `raters/`와 사진만 전달한다. `key/`는 집계 담당만 갖는다.
