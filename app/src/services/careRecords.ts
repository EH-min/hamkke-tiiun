import { formatMonthDay } from './kst';
import type { CareLogView, CarePlan, CareStatusLine, CareUpcoming } from '@/types/care';
import type { CareLogState, CareLogType } from '@/types/enums';

// S4 홈 관리 영역 B안(02-ux.md 2026-12-15): 다음 관리 일정, [관리 기록 보기] 요약, 관리 기록 시트 행.
// 화면 문구는 서버 status_lines.text를 그대로 쓰지 않고 done_date·can_undo·entry_key·snoozed 필드로 만든다.
type View = { plan?: CarePlan; overlays: CareLogView[]; today: string };

export const CARE_NAMES: Record<CareLogType, string> = {
  weekly_care: '물탱크 청소·영양제',
  thinning: '솎아주기',
  extension_pole: '연장 막대',
  water_refill: '물 보충',
};

// 안드로이드는 한글을 글자마다 줄바꿈해 "확인해/요"처럼 끊는다. 낱말 안에 WORD JOINER(U+2060)를 넣어 띄어쓰기에서만 넘긴다(보이는 글자는 그대로).
export const keepWords = (text: string) => text.replace(/(\S)(?=\S)/g, '$1\u2060');

// 서버 상태 줄 + 저장했지만 새 계획을 못 받은 기록(plan_error 덮개)
export function statusLines({ plan, overlays, today }: View) {
  const rows = [...(plan?.status_lines ?? [])];
  for (const { entry_key, state, log_type } of overlays) {
    if (!log_type || state === 'snoozed') continue;
    const done = state === 'done';
    const line: CareStatusLine = {
      log_type,
      entry_key,
      can_undo: done,
      done_date: done ? today : undefined,
      text: CARE_NAMES[log_type] + ' · ' + (done ? formatMonthDay(today) + (log_type === 'water_refill' ? '' : ' 완료') : '되돌렸어요'), // 서버 문구와 같게(물 보충은 "완료" 없음)
    };
    const i = rows.findIndex((r) => r.entry_key === entry_key || (r.log_type === log_type && (done || !r.entry_key)));
    if (i >= 0) rows[i] = line;
    else rows.unshift(line);
  }
  return rows;
}

// 다음 관리 일정. 미루기를 되돌렸는데 새 계획을 못 받았으면(덮개가 snoozed가 아님) 지난 계획의 미룬 일을 뺀다.
export function upcomingItems({ plan, overlays }: View) {
  return (plan?.upcoming ?? []).filter((u) => !u.snoozed || !overlays.some((e) => e.entry_key === u.task_key && e.state !== 'snoozed'));
}

// 다음 관리 일정의 날짜 자리. 지난 날짜는 미래 일정처럼 보이지 않게 "지남"을 붙이고 회색으로 그린다.
export function scheduleLabel(item: CareUpcoming, today: string) {
  if (!item.due_date) return { text: item.when_text ?? '', past: false };
  if (item.due_date === today) return { text: '오늘', past: false };
  if (item.due_date < today) return { text: formatMonthDay(item.due_date) + ' 지남', past: true };
  return { text: formatMonthDay(item.due_date), past: false };
}

// 오늘 물 채움 기록 문서(care_logs/water_refill-{오늘}) 구독 결과. 시트를 열었을 때만 받는다.
export type WaterLog = { status: 'loading' | 'failed' | 'ready'; state?: CareLogState };

// 저장 성공한 임시 결과가 우선이다. 문서를 구독하지 않는 홈 요약에서만 상태 줄로 오늘 기록을 판단한다.
export function waterState(care: View, log?: WaterLog) {
  const key = 'water_refill-' + care.today;
  const overlay = care.overlays.find((e) => e.entry_key === key);
  const line = care.plan?.status_lines.find((l) => l.log_type === 'water_refill' && l.done_date);
  const last = line && line.done_date !== care.today ? line.done_date : undefined;
  const status: 'loading' | 'failed' | 'done' | 'none' = overlay
    ? overlay.state === 'done' ? 'done' : 'none'
    : !log
      ? line?.entry_key === key ? 'done' : 'loading'
      : log.status === 'ready'
        ? log.state === 'done' ? 'done' : 'none'
        : log.status;
  return { key, status, last };
}

const TYPES = ['weekly_care', 'thinning', 'extension_pole'] as const;
export type HistoryRow = { type: CareLogType; name: string; text: string; tone: 'done' | 'plain' | 'muted'; undo?: string };

// 시트의 관리 행. 상태 줄이나 미룬 일정에 있는 종류만 보여 준다. 기록이 없으면 "아직 기록이 없어요"(미완료라고 쓰지 않는다).
export function historyRows(care: View): HistoryRow[] {
  const lines = statusLines(care);
  return TYPES.flatMap((type): HistoryRow[] => {
    const name = CARE_NAMES[type];
    // 계획 재계산 전에는 저장된 미루기만 기록에 반영하고 다음 일정은 그대로 둔다.
    const saved = care.overlays.find((e) => e.log_type === type && e.state === 'snoozed');
    const snoozed = saved
      ? { task_key: saved.entry_key, due_date: saved.snooze_until }
      : upcomingItems(care).find((u) => u.snoozed && u.task_type === type);
    const line = lines.find((l) => l.log_type === type);
    if (snoozed)
      return [{ type, name, tone: 'plain', undo: snoozed.task_key, text: snoozed.due_date ? formatMonthDay(snoozed.due_date) + '로 미뤘어요' : '미뤘어요' }];
    if (!line) return [];
    if (line.done_date) {
      const today = line.done_date === care.today;
      return [{ type, name, tone: today ? 'done' : 'plain', text: today ? '오늘 완료' : formatMonthDay(line.done_date) + ' 완료', undo: line.can_undo ? line.entry_key : undefined }];
    }
    if (line.text.endsWith('되돌렸어요')) return [{ type, name, tone: 'muted', text: '되돌렸어요' }];
    return [{ type, name, tone: 'muted', text: '아직 기록이 없어요' + (care.plan?.today.task_type === type ? ' · 오늘 할 차례예요' : '') }];
  });
}

const object = (word: string) => {
  const code = word.charCodeAt(word.length - 1) - 0xac00;
  return word + (code >= 0 && code <= 11171 && code % 28 ? '을' : '를');
};

// 홈의 [관리 기록 보기] 아래 한 줄. 시트를 열기 전이라 물 채움은 덮개·상태 줄로만 안다.
export function historySummary(care: View): { text: string; done: boolean } {
  const rows = historyRows(care);
  const water = waterState(care);
  const today = rows.filter((r) => r.tone === 'done').map((r) => r.name);
  if (water.status === 'done') today.push(CARE_NAMES.water_refill);
  if (today.length) return { text: `오늘 ${object(today.join(', '))} 기록했어요`, done: true };
  const snoozed = rows.filter((r) => r.text.endsWith('미뤘어요')).map((r) => r.name);
  if (snoozed.length) return { text: `${object(snoozed.join(', '))} 미뤘어요`, done: false };
  const latest = statusLines(care).filter((l) => l.done_date).sort((a, b) => b.done_date!.localeCompare(a.done_date!))[0];
  if (latest) return { text: `최근 ${CARE_NAMES[latest.log_type]} · ${formatMonthDay(latest.done_date!)} 완료`, done: false };
  return { text: '물 보충도 여기에서 기록할 수 있어요', done: false };
}
