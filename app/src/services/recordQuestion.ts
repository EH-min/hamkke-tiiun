import AsyncStorage from '@react-native-async-storage/async-storage';
import { displayStep, stepGuide } from '@/services/cultivation';
import { growthSituation, situationCopy } from '@/services/situation';
import type { CultivationDoc } from '@/types/cultivation';
import type { RoadmapStep } from '@/types/enums';

// S7 "오늘 아이와 나눈 질문" (02-ux.md S7). 새 필드·API·보안 규칙 없이, 홈에서 받은 가족 활동 질문을 이 기기에 한 건만 기억해 둔다.
// 앱은 활동 추천 문서를 직접 읽지 못하고, S7에서 추천 API를 다시 부르면 저장 뒤 바뀐 상태로 새 추천(Gemini)이 만들어질 수 있어서다.
// 기억하는 값: 재배 ID, 날짜(KST), 그 추천을 만든 단계, 질문. 아이 이름·일기·사진은 넣지 않는다.

export interface ActivityQuestionMemo {
  cid: string;
  date: string;
  step: RoadmapStep;
  question: string;
}

const key = (uid: string) => `activity_question:${uid}`;

export function rememberActivityQuestion(uid: string, memo: ActivityQuestionMemo): void {
  AsyncStorage.setItem(key(uid), JSON.stringify(memo)).catch(() => {});
}

export async function readActivityQuestion(uid: string): Promise<ActivityQuestionMemo | null> {
  try {
    const raw = await AsyncStorage.getItem(key(uid));
    const v = raw ? (JSON.parse(raw) as Partial<ActivityQuestionMemo>) : null;
    return v && typeof v.cid === 'string' && typeof v.date === 'string' && typeof v.step === 'string' && typeof v.question === 'string' && v.question ? (v as ActivityQuestionMemo) : null;
  } catch {
    return null;
  }
}

/**
 * 질문 고르기 (우선순위):
 * 1) 기록 날짜가 오늘이고, 같은 재배·같은 날짜·같은 단계로 홈에서 받아 둔 가족 활동 질문
 *    (지난 날짜 기록, 다른 재배, 분석·부모 수정으로 단계가 바뀐 기록에는 쓰지 않는다)
 * 2) 기록 날짜 기준 지금 상태의 question (단계는 이 기록의 단계)
 * 3) 단계 questions[i]
 * Gemini를 부르지 않는다.
 */
export function pickRecordQuestion(args: {
  memo: ActivityQuestionMemo | null;
  cid: string;
  recordDate: string;
  today: string;
  step: RoadmapStep | undefined;
  cultivation: CultivationDoc | null;
}): string {
  const { memo, cid, recordDate, today, cultivation } = args;
  const step = args.step ?? (cultivation ? displayStep(cultivation, recordDate) : undefined);
  if (memo && recordDate === today && memo.cid === cid && memo.date === recordDate && memo.step === step) return memo.question;
  if (!cultivation || !step) return '';
  // 지금 상태는 재배 문서의 현재 단계가 아니라 이 기록의 단계로 계산한다(지난 날짜 기록도 그날 단계 기준). 지난 기록 뒤 일수는 질문에 쓰지 않는다.
  // 서버 일기 초안(graph.draft_facts)과 같게, 이 단계의 달성일이 아직 없거나 기록 날짜보다 뒤면 기록 날짜를 임시 달성일로 쓴다.
  // 그래야 처음 새싹이 난 초안에 솎아주기 질문이 붙지 않는다. 재배 문서는 바꾸지 않는다(복사본만 고친다).
  const provisional = provisionalStepDoneAt(cultivation.step_done_at, step, recordDate);
  const situation = growthSituation({ ...cultivation, current_step: step, step_done_at: provisional }, recordDate, null);
  return situationCopy(situation, cultivation)?.question || stepGuide(cultivation, situation.step)?.question || '';
}

/** 기록 날짜 기준 임시 단계 달성일 (서버 graph.draft_facts와 같은 규칙). 원본 객체는 바꾸지 않는다. */
export function provisionalStepDoneAt(
  stepDoneAt: CultivationDoc['step_done_at'] | undefined,
  step: RoadmapStep,
  recordDate: string,
): CultivationDoc['step_done_at'] {
  const done = { ...(stepDoneAt ?? {}) };
  if (step === 'sprout' || step === 'leaf' || step === 'harvest') {
    const saved = done[step];
    if (!saved || saved > recordDate) done[step] = recordDate;
  }
  return done;
}
