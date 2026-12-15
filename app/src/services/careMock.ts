import type { CareActionRequest, CareActionResponse, CarePlanResponse } from '@/types/care';

export const mockPlans: Record<string, CarePlanResponse> = {
  check_growth_stall: require('../mocks/care/plan_check_growth_stall.json'),
  extension_pole_due: require('../mocks/care/plan_extension_pole_due.json'),
  germination_delay: require('../mocks/care/plan_germination_delay.json'),
  harvest_check: require('../mocks/care/plan_harvest_check.json'),
  question_confirm_thinning: require('../mocks/care/plan_question_confirm_thinning.json'),
  question_extension_height: require('../mocks/care/plan_question_extension_height.json'),
  rules_fallback: require('../mocks/care/plan_rules_fallback.json'),
  user_a_after_done: require('../mocks/care/plan_user_a_after_done.json'),
  user_a_thinning_due: require('../mocks/care/plan_user_a_thinning_due.json'),
  user_b_waiting: require('../mocks/care/plan_user_b_waiting.json'),
  weekly_due: require('../mocks/care/plan_weekly_due.json'),
  weekly_overdue: require('../mocks/care/plan_weekly_overdue.json'),
};
const actions: Record<string, CareActionResponse> = {
  answer_confirm_thinning_yes: require('../mocks/care/action_answer_confirm_thinning_yes.json'),
  answer_extension_yes: require('../mocks/care/action_answer_extension_yes.json'),
  done: require('../mocks/care/action_done.json'),
  plan_error: require('../mocks/care/action_plan_error.json'),
  plan_error_answer: require('../mocks/care/action_plan_error_answer.json'),
  plan_error_snooze: require('../mocks/care/action_plan_error_snooze.json'),
  plan_error_undo: require('../mocks/care/action_plan_error_undo.json'),
  replayed: require('../mocks/care/action_replayed.json'),
  replayed_after_undo: require('../mocks/care/action_replayed_after_undo.json'),
  snooze: require('../mocks/care/action_snooze.json'),
  undo: require('../mocks/care/action_undo.json'),
};

// 고정 날짜 시나리오. 응답이 없는 조합은 다음 계획을 만들어 내지 않는다.
export function mockAction(input: CareActionRequest, failPlan: boolean): CareActionResponse {
  const { action, entry_key, answer } = input;
  const name = failPlan
    ? 'plan_error' + (action === 'done' ? '' : '_' + action)
    : action === 'answer'
      ? entry_key.startsWith('extension_height')
        ? 'answer_extension_yes'
        : 'answer_confirm_thinning_yes'
      : action;
  const response = actions[name];
  if (response.entry.entry_key === entry_key && response.entry.answer === answer) return response;
  const base = { changed: true, replayed: false, plan_error: 'CARE_PLAN_UNAVAILABLE' } as const;
  if (action === 'answer') return { ...base, entry: { entry_key, entry_type: 'answer', answer, source: 'user' } };
  const log_type = entry_key.startsWith('weekly_care-')
    ? 'weekly_care'
    : entry_key.startsWith('water_refill-')
      ? 'water_refill'
      : entry_key === 'extension_pole'
        ? 'extension_pole'
        : 'thinning';
  return {
    ...base,
    entry: {
      entry_key,
      entry_type: 'task',
      log_type,
      state: action === 'undo' ? 'canceled' : action === 'done' ? 'done' : 'snoozed',
      source: 'user',
    },
  };
}
