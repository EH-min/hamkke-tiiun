import type { CultivationDoc, ManagementGuideMethod } from '@/types/cultivation';
import type { PlantType, RoadmapStep } from '@/types/enums';
import templates from '../config/roadmapTemplates.json';
import { displayStep, managementMethod } from './cultivation';
import { KITS } from './kits';
import { daysBetween, formatMonthDay } from './kst';

// '지금 상태'(growth situation): 오늘 할 일과 다음에 올 일 (05-agent.md "지금 상태").
// 서버 server/app/services/growth_situation.py와 같은 규칙이다. 한쪽을 고치면 다른 쪽도 같은 커밋에서 고친다.
export type SituationCode =
  | 'waiting_early'
  | 'waiting'
  | 'waiting_long'
  | 'just_sprouted'
  | 'thinning_check'
  | 'nutrient_day'
  | 'leaf_growing'
  | 'harvest_check';

const WAIT_NORMAL_FROM_DAYS = 10; // LG 공식 안내: 틔운 미니는 싹이 트는 데 10~28일
const WAIT_NORMAL_UNTIL_DAYS = 28;
const JUST_SPROUTED_DAYS = 3;
const NUTRIENT_INTERVAL_DAYS = 7; // LG: 재배 2주 차부터 매주. 심은 날을 빼고 7일마다 (팀 해석, 2026-12-13)

type Input = Pick<CultivationDoc, 'current_step' | 'planted_at' | 'step_done_at' | 'schedule' | 'kit_id' | 'plant_name' | 'plant_type'>;

export interface Situation {
  code: SituationCode | null;
  step: RoadmapStep;
  today: string;
  daysGrown: number;
  daysSinceRecord: number;
  hasThinning: boolean;
  plantName: string;
  plantType: PlantType | undefined;
  germinationRate: number | null;
  harvestFromDays: number | null;
  expectedHarvestDate: string | null;
}

const common = templates.common_template as unknown as {
  harvest_from_days?: Partial<Record<PlantType, number>>;
  situations?: Record<string, SituationTemplate>;
};

function addDays(date: string, days: number): string {
  const [y, m, d] = date.split('-').map(Number);
  const t = new Date(Date.UTC(y, m - 1, d + days));
  return `${t.getUTCFullYear()}-${String(t.getUTCMonth() + 1).padStart(2, '0')}-${String(t.getUTCDate()).padStart(2, '0')}`;
}

/** 심은 날 + 키트 평균 성장기간. 화면에는 항상 'M월 D일쯤'으로 쓴다. */
export function expectedHarvestDate(c: Pick<CultivationDoc, 'kit_id' | 'planted_at'>): string | null {
  const kit = KITS.find((k) => k.kit_id === c.kit_id);
  return kit?.expected_days ? addDays(c.planted_at, kit.expected_days) : null;
}

/** lastRecordDate: 이 재배에서 가장 최근에 저장한 기록의 날짜. 상황을 정하는 데는 쓰지 않고 '지난 기록 뒤 N일'로만 쓴다. */
export function growthSituation(c: Input, today: string, lastRecordDate: string | null | undefined): Situation {
  const step = displayStep(c, today);
  const daysGrown = Math.max(0, daysBetween(c.planted_at, today));
  const doneAt = c.step_done_at?.[step];
  const daysInStep = doneAt ? daysBetween(doneAt, today) : null;
  const kit = KITS.find((k) => k.kit_id === c.kit_id);
  const plantType = c.plant_type;
  const harvestFromDays = (plantType && common.harvest_from_days?.[plantType]) || null;
  const hasThinning = c.schedule.some((i) => i.kind === 'management' && i.management_type === 'thinning');

  let code: SituationCode | null = null;
  if (step === 'wait' && daysGrown > WAIT_NORMAL_UNTIL_DAYS) code = 'waiting_long';
  else if (step !== 'plant' && daysGrown >= NUTRIENT_INTERVAL_DAYS && daysGrown % NUTRIENT_INTERVAL_DAYS === 0) code = 'nutrient_day';
  else if (step === 'leaf' && harvestFromDays && daysGrown >= harvestFromDays) code = 'harvest_check';
  else if (step === 'wait') code = daysGrown < WAIT_NORMAL_FROM_DAYS ? 'waiting_early' : 'waiting';
  else if (step === 'sprout' && daysInStep !== null && daysInStep <= JUST_SPROUTED_DAYS) code = 'just_sprouted';
  else if (step === 'sprout' && hasThinning) code = 'thinning_check';
  else if (step === 'leaf') code = 'leaf_growing';

  return {
    code,
    step,
    today,
    daysGrown,
    daysSinceRecord: daysBetween(lastRecordDate || c.planted_at, today),
    hasThinning,
    plantName: c.plant_name || '식물',
    plantType,
    germinationRate: kit?.germination_rate ?? null,
    harvestFromDays,
    expectedHarvestDate: expectedHarvestDate(c),
  };
}

interface SituationTemplate {
  headline: string;
  guide: string;
  question: string;
  next?: string;
  next_alt?: string;
  push?: string;
  method_title?: string;
  method_from?: 'thinning' | 'support';
  method?: ManagementGuideMethod;
  source_url?: string;
}

export interface SituationCopy {
  headline: string;
  guide: string;
  question: string;
  next?: string;
  push?: string;
  methodTitle?: string;
  method?: ManagementGuideMethod;
  source_url?: string;
}

function shouldUseNextAlt(s: Situation): boolean {
  if (s.code === 'waiting_early' || s.code === 'waiting' || s.code === 'just_sprouted') return !s.hasThinning;
  if (s.code === 'leaf_growing') return s.plantType === 'fruiting' || !s.expectedHarvestDate;
  return false;
}

/** 상황 문구(템플릿 common_template.situations)를 값으로 채운다. 상황이 없으면 null이라 단계 가이드를 그대로 쓴다. */
export function situationCopy(s: Situation, c?: Pick<CultivationDoc, 'schedule'>): SituationCopy | null {
  if (!s.code) return null;
  const entry = common.situations?.[s.code];
  if (!entry) return null;
  const values: Record<string, string> = {
    '{plant_name}': s.plantName,
    '{rate}': s.germinationRate ? String(s.germinationRate) : '',
    '{harvest_date}': s.expectedHarvestDate ? formatMonthDay(s.expectedHarvestDate) : '',
    '{next_nutrient_date}': formatMonthDay(addDays(s.today, NUTRIENT_INTERVAL_DAYS)),
    '{harvest_weeks}': s.harvestFromDays ? String(Math.floor(s.harvestFromDays / 7)) : '',
  };
  const fill = (v: string) => Object.entries(values).reduce((acc, [k, r]) => acc.split(k).join(r), v);
  const next = shouldUseNextAlt(s) && entry.next_alt ? entry.next_alt : entry.next;
  let method = entry.method;
  if (entry.method_from && c) {
    const item = c.schedule.find((i) => i.kind === 'management' && i.management_type === entry.method_from);
    if (item?.kind === 'management') method = managementMethod(item);
  }
  return {
    headline: fill(entry.headline),
    guide: fill(entry.guide),
    question: fill(entry.question),
    next: next ? fill(next) : undefined,
    push: entry.push ? fill(entry.push) : undefined,
    methodTitle: method ? entry.method_title : undefined,
    method: method ? { ...method, steps: method.steps.map(fill) } : undefined,
    source_url: entry.source_url,
  };
}
