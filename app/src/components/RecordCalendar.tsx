import { Image, Pressable, StyleSheet, Text, View, type ImageSourcePropType } from 'react-native';
import { colors, fonts } from '@/config/theme';
import { parseDate, toDateString } from '@/services/kst';
import { Icon } from './Icon';

// S8 월 달력 (Figma 달력과 날짜별 기록): 날짜마다 숫자 + 첫 기록 썸네일(개수 배지). 기록 가능한 기간(심은 날~오늘) 밖은 흐리게 두고 누를 수 없다.
const WEEKDAYS = ['일', '월', '화', '수', '목', '금', '토'];

export type DayMark = {
  /** 그날 기록 전체 수 */
  count: number;
  /** true면 썸네일과 개수 배지를 그린다. false면 note(분석 중·재촬영)만 보인다 */
  shown: boolean;
  /** 썸네일 주소. 없으면 회색 자리 표시 */
  thumb?: ImageSourcePropType | null;
  /** 날짜 숫자 옆 표시 (자유 기록 ✿, 단계 달성 ①~⑤) */
  badge?: string;
  /** 숫자 아래 작은 글자 (분석 중, 재촬영) */
  note?: { text: string; tone: 'sub' | 'sun' };
};

type Props = {
  year: number;
  month: number;
  selected: string;
  from: string;
  to: string;
  marks: Record<string, DayMark>;
  onSelect: (date: string) => void;
  onMonth: (delta: number) => void;
};

export function RecordCalendar({ year, month, selected, from, to, marks, onSelect, onMonth }: Props) {
  const firstWeekday = new Date(Date.UTC(year, month - 1, 1)).getUTCDay();
  const daysInMonth = new Date(Date.UTC(year, month, 0)).getUTCDate();
  const cells: (number | null)[] = [...Array<null>(firstWeekday).fill(null), ...Array.from({ length: daysInMonth }, (_, i) => i + 1)];
  while (cells.length % 7 !== 0) cells.push(null);
  const rows = Array.from({ length: cells.length / 7 }, (_, r) => cells.slice(r * 7, r * 7 + 7));

  const a = parseDate(from);
  const b = parseDate(to);
  const canPrev = year * 12 + month > a.year * 12 + a.month;
  const canNext = year * 12 + month < b.year * 12 + b.month;

  return (
    <View style={{ gap: 4 }}>
      <View style={styles.header}>
        <Pressable onPress={() => canPrev && onMonth(-1)} disabled={!canPrev} accessibilityRole="button" accessibilityLabel="이전 달" style={[styles.nav, !canPrev && styles.navOff]}>
          <Icon name="back" size={22} />
        </Pressable>
        <Text style={styles.title} accessibilityRole="header">{`${year}년 ${month}월`}</Text>
        <Pressable onPress={() => canNext && onMonth(1)} disabled={!canNext} accessibilityRole="button" accessibilityLabel="다음 달" style={[styles.nav, !canNext && styles.navOff]}>
          <View style={styles.flip}>
            <Icon name="back" size={22} />
          </View>
        </Pressable>
      </View>

      <View style={styles.week}>
        {WEEKDAYS.map((w) => (
          <View key={w} style={styles.weekday}>
            <Text style={styles.weekdayText}>{w}</Text>
          </View>
        ))}
      </View>

      {rows.map((row, r) => (
        <View key={r} style={styles.week}>
          {row.map((day, c) => {
            if (!day) return <View key={c} style={styles.cell} />;
            const date = toDateString(year, month, day);
            const enabled = date >= from && date <= to;
            const mark = marks[date];
            const on = date === selected;
            return (
              <Pressable
                key={c}
                onPress={() => onSelect(date)}
                disabled={!enabled}
                accessibilityRole="button"
                accessibilityLabel={`${month}월 ${day}일${mark && mark.count > 0 ? `, 기록 ${mark.count}개` : ''}`}
                accessibilityState={{ selected: on, disabled: !enabled }}
                style={[styles.cell, !enabled && styles.cellOff]}
              >
                <View style={styles.dayRow}>
                  <View style={styles.num}>
                    <Text style={[styles.numText, !enabled && { color: colors.textSub }]}>{day}</Text>
                    {on && <View style={styles.underline} />}
                  </View>
                  {!!mark?.badge && <Text style={styles.badge}>{mark.badge}</Text>}
                </View>
                {mark?.shown ? (
                  <View style={styles.thumb}>
                    {mark.thumb ? <Image source={mark.thumb} style={StyleSheet.absoluteFill} accessibilityIgnoresInvertColors /> : <View style={[StyleSheet.absoluteFill, { backgroundColor: colors.surface }]} />}
                    <View style={styles.count}>
                      <Text style={styles.countText}>{mark.count}</Text>
                    </View>
                  </View>
                ) : (
                  !!mark?.note && (
                    <View style={styles.noteRow}>
                      <Text style={[styles.note, mark.note.tone === 'sun' && { color: colors.sunText }]} numberOfLines={1}>
                        {mark.note.text}
                      </Text>
                      {/* 분석 중·재촬영 기록만 있는 날도 그날 기록 전체 수를 보여 준다 */}
                      <View style={styles.countSmall}>
                        <Text style={styles.countSmallText}>{mark.count}</Text>
                      </View>
                    </View>
                  )
                )}
              </Pressable>
            );
          })}
        </View>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  nav: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  navOff: { opacity: 0.35 },
  flip: { transform: [{ scaleX: -1 }] },
  title: { fontFamily: fonts.bold, fontSize: 23, lineHeight: 33, color: colors.text },
  week: { flexDirection: 'row', gap: 3 },
  weekday: { flex: 1, height: 23, alignItems: 'center', justifyContent: 'center' },
  weekdayText: { fontFamily: fonts.semibold, fontSize: 12, lineHeight: 17, color: colors.textSub },
  cell: { flex: 1, height: 52, alignItems: 'center', gap: 1 },
  cellOff: { opacity: 0.45 },
  dayRow: { height: 23, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 2 },
  num: { height: 23, minWidth: 22, alignItems: 'center' },
  numText: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.text },
  underline: { width: 12, height: 2, borderRadius: 1, backgroundColor: colors.green700 },
  badge: { fontFamily: fonts.bold, fontSize: 9, lineHeight: 13, color: colors.green800 },
  thumb: { width: '90%', height: 22, borderRadius: 4, overflow: 'hidden' },
  count: { position: 'absolute', right: 0, bottom: 0, width: 15, height: 15, borderRadius: 4, backgroundColor: colors.text, alignItems: 'center', justifyContent: 'center' },
  countText: { fontFamily: fonts.bold, fontSize: 9, lineHeight: 13, color: colors.raised },
  note: { flexShrink: 1, fontFamily: fonts.semibold, fontSize: 9, lineHeight: 13, color: colors.textSub },
  noteRow: { flexDirection: 'row', alignItems: 'center', gap: 2 },
  countSmall: { width: 13, height: 13, borderRadius: 4, backgroundColor: colors.text, alignItems: 'center', justifyContent: 'center' },
  countSmallText: { fontFamily: fonts.bold, fontSize: 8, lineHeight: 11, color: colors.raised },
});
