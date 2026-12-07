import { useLocalSearchParams, useRouter } from 'expo-router';
import { useState } from 'react';
import { ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { AppBar } from '@/components/AppBar';
import { Button } from '@/components/Button';
import { ListRow } from '@/components/ListRow';
import { RecordCalendar, type DayMark } from '@/components/RecordCalendar';
import { RETAKE } from '@/config/retake';
import { colors, fonts } from '@/config/theme';
import { useAuth } from '@/hooks/useAuth';
import { useCultivation, usePastCultivations } from '@/hooks/useCultivation';
import { useMonthRecords, type MonthRecord } from '@/hooks/useMonthRecords';
import { hasPendingCleanup } from '@/hooks/useOpenRecord';
import { usePhotoUrls } from '@/hooks/usePhotoUrls';
import { useToday } from '@/hooks/useToday';
import { useUser } from '@/hooks/useUser';
import { circledStep, STEP_ORDER, stepTitle } from '@/services/cultivation';
import { formatDateDay, parseDate, toDateString } from '@/services/kst';
import { thumbPath } from '@/services/records';

// S8 달력 (02-ux.md): 월 달력(기록한 날은 썸네일 + 개수) · 날짜를 누르면 그날 기록 목록 · [이 날 기록 추가].
// TODO(docs): 다음 단계 예상 구간 띠는 키트의 expected_days가 모두 null이라 그리지 않았다 (start.tsx 참고).
// TODO(docs): 실패(failed) 기록만 있는 날의 달력 표시는 시안에 없어 숫자만 둔다. 목록 행은 문서 표대로 보인다.
// TODO(docs): 시안(Figma)의 saved 행은 단계 이름이 첫 줄, 일기 요약이 둘째 줄인데 02-ux.md 표는 반대다. 문서(일기 첫 줄 → 단계 이름)를 따랐다.
// TODO(docs): 선택한 날에 기록이 없을 때의 문구는 시안에 없어 임시로 둔다.
const clamp = (date: string, from: string, to: string) => (date < from ? from : date > to ? to : date);

export default function CalendarScreen() {
  const router = useRouter();
  // at은 저장하고 돌아올 때마다 바뀌는 값이다. 날짜가 같아도 다시 그 날짜를 고르게 한다.
  const { date: dateParam, at } = useLocalSearchParams<{ date?: string; at?: string }>();
  const { user } = useAuth();
  const { user: profile } = useUser(user?.uid);
  const activeId = profile?.active_cultivation_id;
  const { past } = usePastCultivations(user?.uid, !activeId);
  const cid = activeId ?? past[0]?.id; // 진행 중인 재배가 없으면 가장 최근에 끝난 재배를 보여 준다
  const { cultivation } = useCultivation(user?.uid, cid);
  const today = useToday();

  const from = cultivation?.planted_at ?? today;
  // 수확일·종료일이 모두 없는 옛 재배는 마지막 날을 알 수 없어서 오늘까지 열어 둔다
  const to = activeId ? today : (cultivation?.harvested_at ?? cultivation?.ended_at ?? today);
  const [selected, setSelected] = useState(dateParam ?? today);
  const [view, setView] = useState(() => {
    const { year, month } = parseDate(dateParam ?? today);
    return { year, month };
  });
  // 다른 화면(S7 저장 뒤 등)에서 날짜를 넘겨 열면 그날로 이동한다
  const paramKey = dateParam ? `${dateParam}|${at ?? ''}` : '';
  const [appliedParam, setAppliedParam] = useState(paramKey);
  if (dateParam && paramKey !== appliedParam) {
    const { year, month } = parseDate(dateParam);
    setAppliedParam(paramKey);
    setSelected(dateParam);
    setView({ year, month });
  }

  const sel = clamp(selected, from, to);
  // 재배 정보가 늦게 오거나 범위가 바뀌어도 보이는 달은 항상 심은 달~마지막 달 안에 둔다
  const fromYM = parseDate(from);
  const toYM = parseDate(to);
  const shownIndex = Math.min(toYM.year * 12 + toYM.month - 1, Math.max(fromYM.year * 12 + fromYM.month - 1, view.year * 12 + view.month - 1));
  const shown = { year: Math.floor(shownIndex / 12), month: (shownIndex % 12) + 1 };
  const result = useMonthRecords(user?.uid, cid, shown.year, shown.month);
  // 종료한 재배는 서버가 저장하지 않은 기록(초안·분석 실패·재촬영)을 곧 지우고 저장도 막는다. 정리 전에도 저장한 기록만 보여 준다.
  // 삭제를 마치지 못한 기록(delete_pending)은 종료 전에 실패한 삭제를 다시 시도할 수 있게 남긴다.
  const records = (Array.isArray(result) ? result : []).filter((r) => cultivation?.status !== 'ended' || (r.data.status === 'saved' || !!r.data.delete_pending));
  const byDate = new Map<string, MonthRecord[]>();
  for (const r of records) byDate.set(r.data.record_date, [...(byDate.get(r.data.record_date) ?? []), r]);
  const dayRecords = byDate.get(sel) ?? [];

  const thumbOf = (list: MonthRecord[]) => list.map((r) => thumbPath(r.data)).find((p): p is string => !!p);
  const urls = usePhotoUrls([...new Set([...[...byDate.values()].map(thumbOf), ...dayRecords.map((r) => thumbPath(r.data))].filter((p): p is string => !!p))]);
  const image = (path?: string) => (path && urls[path] ? { uri: urls[path] } : null);

  // 단계 달성일 → ①~⑤ (기록과 같은 날 숫자 옆)
  const achieved: Record<string, string> = {};
  for (const step of STEP_ORDER) {
    const date = cultivation?.step_done_at?.[step];
    if (date) achieved[date] = circledStep(step); // 같은 날 여러 단계면 더 뒤 단계가 남는다
  }

  const marks: Record<string, DayMark> = {};
  for (const [date, list] of byDate) {
    marks[date] = {
      count: list.length,
      shown: list.some((r) => r.data.status === 'saved' || r.data.status === 'draft'),
      thumb: image(thumbOf(list)),
      badge: `${achieved[date] ?? ''}${list.some((r) => r.data.kind === 'free') ? '✿' : ''}` || undefined,
      note: list.some((r) => r.data.status === 'needs_retake') ? { text: '재촬영', tone: 'sun' } : list.some((r) => r.data.status === 'analyzing') ? { text: '분석 중', tone: 'sub' } : undefined,
    };
  }
  for (const [date, badge] of Object.entries(achieved)) if (!marks[date]) marks[date] = { count: 0, shown: false, badge };

  const moveMonth = (delta: number) => {
    const index = shownIndex + delta;
    const next = { year: Math.floor(index / 12), month: (index % 12) + 1 };
    setView(next);
    setSelected(clamp(next.year === parseDate(today).year && next.month === parseDate(today).month ? today : toDateString(next.year, next.month, 1), from, to));
  };

  // 삭제가 끝나지 않은 기록은 S9에서 삭제를 다시 시도한다. 재배 상태를 모르거나(아직 읽는 중·읽기 실패) 종료한 재배면 기록 종류와 상관없이 S9가 판단한다:
  // S9가 읽기 전용으로 열거나, 상태를 확인한 뒤에만 S7로 보낸다(S7에서는 종료한 재배의 기록을 저장할 수 없다).
  // 진행 중이거나 수확한 재배의 사진 정리가 남은 저장 기록은 S7에서 이어 간다.
  const open = (r: MonthRecord) =>
    r.data.delete_pending || !cultivation || cultivation.status === 'ended' || (r.data.status === 'saved' && !hasPendingCleanup(r.data))
      ? router.push({ pathname: '/record/detail/[id]', params: { id: r.id } })
      : router.push({ pathname: '/record/[id]', params: { id: r.id } });

  return (
    <SafeAreaView style={styles.safe} edges={['top']}>
      <AppBar title="달력" />
      <ScrollView style={styles.scroll} contentContainerStyle={styles.body}>
        <RecordCalendar year={shown.year} month={shown.month} selected={sel} from={from} to={to} marks={marks} onSelect={setSelected} onMonth={moveMonth} />
        <View style={styles.divider} />

        <View style={{ gap: 8 }}>
          <View style={styles.dayHead}>
            <Text style={styles.dayTitle}>{formatDateDay(sel)}</Text>
            <Text style={styles.dayCount}>{`기록 ${dayRecords.length}개`}</Text>
          </View>
          {result === 'failed' ? (
            <Text style={styles.sub}>기록을 불러오지 못했어요.</Text>
          ) : dayRecords.length === 0 && result ? (
            <Text style={styles.sub}>이 날은 아직 남긴 기록이 없어요.</Text>
          ) : (
            dayRecords.map((r) => <DayRow key={r.id} record={r} stepName={r.data.step ? stepTitle(cultivation ?? { schedule: [] }, r.data.step) : undefined} image={image(thumbPath(r.data))} onPress={() => open(r)} />)
          )}
        </View>
      </ScrollView>
      <View style={styles.footer}>
        <Button label="이 날 기록 추가" disabled={!activeId || sel < from || sel > to} onPress={() => router.push({ pathname: '/capture', params: { date: sel } })} />
      </View>
    </SafeAreaView>
  );
}

// 02-ux.md S8 행 표: 상태마다 첫 줄·둘째 줄이 다르다
function DayRow({ record, stepName, image, onPress }: { record: MonthRecord; stepName?: string; image: { uri: string } | null; onPress: () => void }) {
  const r = record.data;
  const line = (() => {
    if (r.delete_pending) return { title: r.final_text?.trim() || '일기', sub: '삭제를 마치지 못했어요', color: colors.tomatoText };
    switch (r.status) {
      case 'saved':
        return { title: r.final_text?.trim() || '일기', sub: r.kind === 'free' ? '✿ 자유 기록' : (stepName ?? ''), color: undefined };
      case 'draft':
        return { title: '초안이 도착했어요', sub: '확인하고 저장해 주세요', color: undefined };
      case 'analyzing':
        return { title: '일기를 쓰고 있어요', sub: '분석 중', color: undefined };
      case 'needs_retake':
        return { title: RETAKE[r.retake_reason ?? 'BLURRY'].title, sub: '다시 찍기 필요', color: colors.sunText };
      default:
        return { title: '일기를 쓰지 못했어요', sub: '다시 시도', color: colors.tomatoText };
    }
  })();
  return <ListRow title={line.title} subtitle={line.sub} subtitleColor={line.color} image={image} onPress={onPress} />;
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.raised },
  scroll: { flex: 1, backgroundColor: colors.raised },
  body: { paddingHorizontal: 24, paddingTop: 8, paddingBottom: 16, gap: 11 },
  divider: { height: 1, backgroundColor: colors.line },
  dayHead: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  dayTitle: { fontFamily: fonts.bold, fontSize: 17, lineHeight: 24, color: colors.text },
  dayCount: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.textSub },
  sub: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.textSub },
  // 아래 30은 하단 바 위로 겹치는 촬영 버튼 자리다
  footer: { paddingHorizontal: 24, paddingTop: 8, paddingBottom: 38 },
});
