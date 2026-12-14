import type { CarePlan } from '@/types/care';
import type { RoadmapStep } from '@/types/enums';
import type { SituationCode } from './situation';

export const safeGuide = (code: SituationCode | null) => code !== 'nutrient_day' && code !== 'thinning_check' && code !== 'leaf_growing';

const situations = {
  weekly_care: 'nutrient_day',
  thinning: 'thinning_check',
  extension_pole: 'leaf_growing',
  germination_check: 'waiting_long',
  harvest_check: 'harvest_check',
};
export function activityKey(step: RoadmapStep, last: string | undefined, plan: CarePlan | undefined, fallback: SituationCode | null) {
  const task = plan?.source === 'care_graph' ? plan.today : undefined;
  const code = task ? plan?.situation : fallback;
  const observation = code === 'nutrient_day' || code === 'thinning_check' ? 'none' : (code ?? 'none');
  const situation = task && task.task_type !== 'observe' ? situations[task.task_type] : observation;
  const basis = task?.task_type === 'observe' ? 'observe' : (task?.task_key ?? 'fallback');
  return [step, situation, last ?? '-', basis].join('.');
}
