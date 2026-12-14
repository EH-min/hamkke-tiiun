# 개인화 재배 가이드 개편 · 교차 검토 요청 (Claude → Codex)

브랜치 `docs/personalized-care` (main `0a17071`에서 만듦). 기능 구현·재배포·APK는 이 검토 뒤에 한다.

## 1. 변경 파일

| 파일 | 내용 |
|---|---|
| `docs/01-decisions.md` | "2026-12-14 개인화 재배 가이드 개편" 절: 범위 P0·P1·P2·제외, 빼는 순서, 확인 질문을 뺄 때 연장 막대 대체, 판단 방식, 영양제 날 기준 변경, 알림 정책, 역할, 미결정 6개 |
| `docs/02-ux.md` | S4 개인화 블록(오늘 할 일·이유·버튼·스낵바·상태 줄·다음 일정·질문·점검, 사용자 A/B 예시), S5 솎아주기 완료 표시(여유 시), S12 알림 문구 |
| `docs/03-data-model.md` | `care_logs/{entry_key}`, `care_plans/current` 경로, Care 열거형 10개, 인터페이스 7개, 관리 기록 상태 전이, 색인·규칙 변경 없음 |
| `docs/04-api.md` | `POST /cultivations/{cid}/care-plan`, `POST /cultivations/{cid}/care-actions` 계약 |
| `docs/05-agent.md` | "재배 관리 그래프" 절 전체(노드, 할 일, 주간 주기, 우선순위, 질문, 점검, 검사, 대체, 재계산, 문구), 템플릿 예시의 심기 문구 |
| `docs/06-app.md` | "개인화 재배 가이드" 절: 새 파일, Mock 모드와 Mock 표, 계획 선택 3단계, 새로고침, `situation.ts` 화면별 사용, 버튼 흐름(재시도·되돌리기), 화면 상태, 알림 누르기, 구버전 호환 |
| `docs/07-infra.md` | 재배 알림 개인화(후보·중복·발송 직전 확인·skip 이유), Scheduler 상태, 알림 개편을 못 할 때의 안전한 대안 |
| `docs/08-eval.md` | 재배·알림 시나리오 평가 절 |
| `docs/10-plan.md` | 12/14~12/21 일정표(12/17 P0 핵심 구현, 12/18 통합 검증·시연용 APK, 12/19 리허설), 빼는 순서, 브랜치 기준, 동결 상태 갱신 |
| `server/config/roadmap_templates.json` · `app/src/config/roadmapTemplates.json` | 심기 가이드 오류 수정: "물과 영양제를 넣어 보세요" → "물탱크에 물만 채워요. 영양제는 일주일 뒤부터 넣어요." (두 파일 같은 내용 확인) |
| `app/src/types/enums.ts` · `app/src/types/care.ts`(새 파일) | 앱 타입 |
| `server/app/models.py` | 같은 필드의 서버 모델 (`CareLogDoc`, `CarePlan`(=`CarePlanDoc`), `CareTask` 등, `CareActionRequest` 검증 포함) |
| `server/config/care_facts.json` (새 파일) | LG 공식·농진청 사실 41개, 이번에 쓰는 22개 `use=true` |
| `server/config/care_tasks.json` (새 파일) | 할 일·질문·점검 문구 초안 (기획 검토 전) |
| `research/lg-official/care_facts_20261214.csv` | `care_facts.json`의 원본 표 (출처 URL 포함) |
| `app/src/mocks/care/*.json` (새 파일 20개) | 계획 12, 버튼 응답 7, 오류 1. 전부 서버 모델로 검증 |
| `eval/care_scenarios.json` (새 파일) | 재배 시나리오 33개 |
| `eval/push_scenarios.json` (새 파일) | 알림 시나리오 17개 (`care_scenario` 참조) |

검사: JSON 전부 파싱됨, 앱 `tsc --noEmit` 통과, 서버 테스트 56개 통과(기존 테스트에 바뀐 문구를 확인하는 것 없음). 새 동작 코드는 없다.

## 2. 주요 결정

0. **우선순위**: P0 = 관리 기록(완료·미루기·되돌리기), 재배 관리 그래프, 실제 완료일 기반 일정, 오늘 할 일·이유, 사진 결과 읽기, 대체, 홈 개편, 시나리오 20개+. P1 = 버튼형 확인 질문, 점검 카드, 공식 출처, 알림. 빼는 순서 ① 알림 ② 점검 카드 ③ 확인 질문. 확인 질문을 빼면 연장 막대 할 일도 없어지고 잎 단계는 기존 `leaf_growing` 안내로 돌아간다

1. **판단은 규칙 + 사실 표.** 홈·알림·관리 기록에서 Gemini를 부르지 않는다. LangGraph는 결정 과정을 노드로 나누고 `path`를 남기기 위해 쓴다. `interrupt()`·영구 체크포인터 없음(답을 저장한 뒤 다시 실행)
2. **영양제 날 = 실제 완료일 + 7.** 기록이 없으면 심은 날 + 7. 예정일 다음 날부터 6일은 `overdue`, 기록 없이 다음 예정일이 되면 새 회차 `due`
3. **사진 연결은 기존 AI 출력만**(`stage`, `activities`, `change.kind`, `care_note`). 사진만으로 완료 처리하지 않고 확인 질문을 띄운다
4. **완료한 관리는 다시 권하지 않는다.** 서버 `validate` + 앱 대체 3단계 모두에서 지킨다. 대체 계획에서는 관리 행동(영양제·솎아주기)을 내지 않는다
5. **중복 방지**: 할 일 하나에 문서 하나(`entry_key`) + 적용한 요청 id 목록(`request_ids`, 최대 20개). 목록에 있는 `request_id`는 `replayed=true`로 상태를 바꾸지 않는다(아래 5절)
6. **기록은 지우지 않는다**: 되돌리기는 `canceled`. 끝난 재배는 기록 유지(API는 409), 탈퇴 때는 기존 재귀 삭제로 같이 지워진다
7. **보안 규칙 변경 없음**: 새 경로가 기존 "본인 읽기, 서버만 쓰기"에 들어간다. 앱은 API로만 쓴다
8. **알림**: 하루 1통, 실제 관리가 필요한 날만(발아 지연·주간 관리 예정일·솎아주기·높이 질문·수확). 3일 무기록 알림 삭제. 같은 할 일은 재배당 한 번(주간 관리는 회차마다)
9. **구버전 호환**: 관리 기록이 없는 기존 재배와 구버전 APK는 지금처럼 동작한다

## 3. API 계약 (자세한 내용은 `04-api.md`)

```
POST /cultivations/{cid}/care-plan   {}  → 200 { plan }
  404 CULTIVATION_NOT_FOUND · 409 CULTIVATION_ENDED · 503 CARE_PLAN_UNAVAILABLE

POST /cultivations/{cid}/care-actions
  { request_id(8~64), action: done|snooze|undo|answer, entry_key,
    performed_date?(심은 날~오늘, done만), snooze_until?(내일~3일 뒤, snooze만), answer?(answer만) }
  → 200 { entry, changed, replayed, plan? , plan_error?: "CARE_PLAN_UNAVAILABLE" }
  422 INVALID_REQUEST · 422 INVALID_ENTRY_KEY · 422 INVALID_CARE_DATE
  404 CULTIVATION_NOT_FOUND · 409 CULTIVATION_ENDED · 503 CARE_LOG_UNAVAILABLE(같은 request_id로 2번까지 재시도)
```

앱은 평소 `care_plans/current`를 Firestore로 구독하고, 버튼 응답의 `plan`은 누른 직후 화면을 바로 바꾸는 데만 쓴다. 응답의 `computed_at`은 ISO 문자열, 문서에서는 Timestamp.

## 4. 미결정 · 검토 때 봐 줬으면 하는 것

1. 가족 활동 추천과 일기 초안은 아직 `nutrient_day`(경과일 7의 배수)를 쓴다. 영양제를 넣은 날에도 활동이 "영양제 찾기"를 말할 수 있다. 바꿀지 결정 필요
2. `care_tasks.json` 문구는 초안이다 (기획 검토)
3. 발아율: 상품 페이지 70·60·50% vs 고객지원 보증 80·70·70%. 지금은 상품 페이지 값
4. `overdue`를 6일 동안 보여 주는 것이 적당한지
5. 알림 개편 구현 여부 (12/18 판단). 못 하면 3일 무기록 조건만 지워 12/19에 재배포
6. 재배포 전까지 `daily-push` Scheduler를 멈출지 (태민 승인 사항)
7. (Codex 확인 요청) 앱 쪽: 계획 선택 3단계와 `situation.ts` 유지 범위가 지금 홈 코드 구조에 맞는지, 5초 되돌리기 스낵바가 버튼 비활성·재시도와 겹치지 않는지, 알림 누르기 리스너가 지금 앱에 없어 새로 넣어야 하는 점
8. (Codex 확인 요청) Mock의 문구·필드가 화면 명세(S4)와 어긋나는 곳

## 5. 교차 검토 반영 (2026-12-14 후속 커밋)

| 검토 의견 | 반영 |
|---|---|
| 상태 줄에서 되돌릴 기록을 정확히 알 수 없음 | `CareStatusLine.entry_key` 추가(완료 줄·`can_undo`면 필수, 주간 관리는 완료한 회차 키). 앱은 문구·종류로 추측하지 않고 이 값으로 `undo` (`03`·`05`·`06`, 타입·모델·Mock) |
| 완료 A → 취소 B → 늦게 온 A가 취소를 덮어씀 | `last_request_id` 대신 기록마다 `request_ids`(적용한 id, 최대 20개). 목록에 있으면 replay라 `canceled` 유지. 확인 질문 [네]로 만든 완료도 답 기록의 목록으로 막는다 (`03`·`04`, 시나리오 A02·A07·A08) |
| `plan_error` 때 동작별 화면이 불분명 | `06-app.md` "`plan_error` 처리": done·snooze·undo·answer별 표시와 하지 않는 것, 임시 덮개, 재계산(3초 뒤 1회 → 포커스·복귀 때) (Mock 4종, 시나리오 A10~A13) |
| 가족 활동과 관리 계획 충돌 | `05-agent.md` "관리 계획 연동": 유효한 계획의 오늘 할 일 → `activity_situation`, 완료·미룬 관리 재추천 없음, `state_key`에 `care_basis`를 더해 할 일이 바뀌면 새 추천, 사진 분석 파이프라인 그대로 (재배 시나리오 13개에 기대값) |

시나리오 파일이 하나 늘었다: `eval/care_action_scenarios.json`(14개).
