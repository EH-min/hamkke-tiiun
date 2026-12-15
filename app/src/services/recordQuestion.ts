import { safeGuide } from './careGuide';
import { displayStep, stepGuide } from '@/services/cultivation';
import { growthSituation, situationCopy } from '@/services/situation';
import type { CultivationDoc } from '@/types/cultivation';
import type { RoadmapStep } from '@/types/enums';

export function pickRecordQuestion(args: {
  childQuestion?: string;
  recordDate: string;
  today: string;
  step: RoadmapStep | undefined;
  cultivation: CultivationDoc | null;
}): string {
  const { recordDate, today, cultivation } = args;
  const step = args.step ?? (cultivation ? displayStep(cultivation, recordDate) : undefined);
  if (recordDate === today && args.childQuestion) return args.childQuestion;
  if (!cultivation || !step) return '';
  // 지금 상태는 재배 문서의 현재 단계가 아니라 이 기록의 단계로 계산한다(지난 날짜 기록도 그날 단계 기준). 지난 기록 뒤 일수는 질문에 쓰지 않는다.
  // 서버 일기 초안(graph.draft_facts)과 같게, 이 단계의 달성일이 아직 없거나 기록 날짜보다 뒤면 기록 날짜를 임시 달성일로 쓴다.
  // 그래야 처음 새싹이 난 초안에 솎아주기 질문이 붙지 않는다. 재배 문서는 바꾸지 않는다(복사본만 고친다).
  const provisional = provisionalStepDoneAt(cultivation.step_done_at, step, recordDate);
  const situation = growthSituation({ ...cultivation, current_step: step, step_done_at: provisional }, recordDate, null);
  return (safeGuide(situation.code) && situationCopy(situation, cultivation)?.question) || stepGuide(cultivation, situation.step)?.question || '';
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
