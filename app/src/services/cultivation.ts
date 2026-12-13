import type { CultivationDoc, ManagementGuideMethod, ManagementScheduleItem } from '@/types/cultivation';
import type { ManagementScheduleType, RoadmapStep } from '@/types/enums';
import templates from '../config/roadmapTemplates.json';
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

/** 상황 문구가 없을 때 홈 "다음에 할 일": schedule에서 현재 단계 다음 항목 이름(관리 항목은 짧은 이름). 마지막 단계면 없음 (05-agent.md). */
export function nextScheduleTitle(c: Pick<CultivationDoc, 'schedule'>, step: RoadmapStep): string | undefined {
  const i = c.schedule.findIndex((item) => item.kind === 'growth' && item.step === step);
  const next = i >= 0 ? c.schedule[i + 1] : undefined;
  if (!next) return undefined;
  return next.kind === 'management' ? MANAGEMENT_LABEL[next.management_type] ?? next.title : next.title;
}

// TODO(docs): 오늘의 가이드 큰 제목은 새 시안(S4)에만 있고 템플릿(schedule)에는 없다. 문구가 정해지면 템플릿으로 옮긴다.
const HEADLINE: Partial<Record<RoadmapStep, string>> = {
  plant: '오늘은 씨앗을 심어요',
  wait: '오늘은 싹이 나왔을까요?',
  sprout: '오늘은 새싹을 살펴봐요',
  leaf: '오늘은 잎을 세어 봐요',
};
export const stepHeadline = (step: RoadmapStep, title: string) => HEADLINE[step] ?? `오늘은 ${title}`;

// TODO(docs): 관리 안내 줄의 짧은 이름(시안의 "솎아주기"·"지지대 살펴보기")은 문서에 없다. 재배 문서의 title은 식물 이름이 붙은 "{plant_name} 솎아주기"라 시안보다 길어서, 관리 종류별로 짧은 이름을 둔다.
export const MANAGEMENT_LABEL: Record<ManagementScheduleType, string> = { thinning: '솎아주기', support: '지지대 살펴보기' };

/**
 * 관리 항목의 작업 방법. 재배 문서에 `method`가 있으면 그것을, 없으면(이 필드가 생기기 전에 만든 재배) 같은 관리 종류의 공통 템플릿 안내를 쓴다 (03-data-model.md).
 * 둘 다 없으면 undefined라서 호출하는 쪽이 제목만 보여 준다.
 */
export function managementMethod(item: Pick<ManagementScheduleItem, 'management_type' | 'method'>): ManagementGuideMethod | undefined {
  if (item.method?.steps?.length) return item.method;
  const common = (templates.common_template.management_schedules as Record<string, { method?: ManagementGuideMethod }>)[item.management_type];
  return common?.method;
}
