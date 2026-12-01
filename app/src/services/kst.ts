// AGENTS.md 6: 날짜·시간 계산은 항상 한국 시간(KST, Asia/Seoul). 한국은 서머타임이 없어 UTC+9 고정이다.
const KST_OFFSET_MS = 9 * 60 * 60 * 1000;

const pad = (n: number) => String(n).padStart(2, '0');

/** 오늘 날짜 'YYYY-MM-DD' (KST). 기기 시간대와 상관없다. */
export function todayKst(): string {
  const d = new Date(Date.now() + KST_OFFSET_MS);
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}`;
}

/** 'YYYY-MM-DD' → { year, month(1~12), day } */
export function parseDate(date: string): { year: number; month: number; day: number } {
  const [year, month, day] = date.split('-').map(Number);
  return { year, month, day };
}

export function toDateString(year: number, month: number, day: number): string {
  return `${year}-${pad(month)}-${pad(day)}`;
}

/** 화면 표시용 '2026.11.30' (오늘이면 ' · 오늘'을 붙인다) */
export function formatDate(date: string): string {
  const { year, month, day } = parseDate(date);
  const text = `${year}.${pad(month)}.${pad(day)}`;
  return date === todayKst() ? `${text} · 오늘` : text;
}
