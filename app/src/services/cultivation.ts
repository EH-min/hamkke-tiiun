import type { CultivationDoc } from '@/types/cultivation';
import type { RoadmapStep } from '@/types/enums';
import { daysBetween } from './kst';

// 재배 문서에서 화면용 값을 계산한다. 저장하지 않고 읽을 때 계산한다 (05-agent.md).
export const STEP_ORDER: RoadmapStep[] = ['plant', 'wait', 'sprout', 'leaf', 'harvest'];
const CIRCLED = ['①', '②', '③', '④', '⑤'];

/** 화면에 보여줄 단계. 심은 다음 날부터 ① 대신 ② 싹 기다리기로 보인다 (05-agent.md `display_step`). */
export function displayStep(c: Pick<CultivationDoc, 'current_step' | 'planted_at'>, today: string): RoadmapStep {
  return c.current_step === 'plant' && today > c.planted_at ? 'wait' : c.current_step;
}

/** 심은 날이 1일째. */
export function plantedDay(c: Pick<CultivationDoc, 'planted_at'>, today: string): number {
  return Math.max(1, daysBetween(c.planted_at, today) + 1);
}

/** 재배가 끝난 날(수확일 또는 수확 없이 종료한 날). 끝나지 않았으면 심은 날. */
export const finishedAt = (c: Pick<CultivationDoc, 'harvested_at' | 'ended_at' | 'planted_at'>): string => c.harvested_at ?? c.ended_at ?? c.planted_at;

/** 1~5 */
export const stepNumber = (step: RoadmapStep) => STEP_ORDER.indexOf(step) + 1;
export const circledStep = (step: RoadmapStep) => CIRCLED[stepNumber(step) - 1];

export function stepTitle(c: Pick<CultivationDoc, 'schedule'>, step: RoadmapStep): string | undefined {
  return c.schedule.find((i) => i.kind === 'growth' && i.step === step)?.title;
}

/** 홈 가이드: 템플릿의 guides[i]와 questions[i]. leaf만 i = guide_index, 나머지는 0 (05-agent.md). */
export function stepGuide(c: Pick<CultivationDoc, 'schedule' | 'guide_index'>, step: RoadmapStep): { guide: string; question: string } | null {
  const item = c.schedule.find((i) => i.kind === 'growth' && i.step === step);
  if (!item) return null;
  const i = step === 'leaf' ? c.guide_index : 0;
  const guide = item.guides[i] ?? item.guides[0];
  const question = item.questions[i] ?? item.questions[0];
  return guide ? { guide, question: question ?? '' } : null;
}

// TODO(docs): 오늘의 가이드 큰 제목은 새 시안(S4)에만 있고 템플릿(schedule)에는 없다. 문구가 정해지면 템플릿으로 옮긴다.
const HEADLINE: Partial<Record<RoadmapStep, string>> = {
  plant: '오늘은 씨앗을 심어요',
  wait: '오늘은 싹이 나왔을까요?',
  sprout: '오늘은 새싹을 살펴봐요',
  leaf: '오늘은 잎을 세어 봐요',
};
export const stepHeadline = (step: RoadmapStep, title: string) => HEADLINE[step] ?? `오늘은 ${title}`;
