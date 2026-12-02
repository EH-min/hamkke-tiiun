import { useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { colors, fonts } from '@/config/theme';
import { parseDate, toDateString } from '@/services/kst';
import { Icon } from './Icon';

// S3 심은 날 달력 (Figma planting-date): 월 달력 한 장. maxDate보다 뒤 날짜는 고를 수 없다.
// TODO(docs): Figma 연월 옆 ▾(연월 직접 고르기)는 동작이 정해지지 않아 그리지 않았다.
const WEEKDAYS = ['일', '월', '화', '수', '목', '금', '토'];

type Props = { selected: string; maxDate: string; onSelect: (date: string) => void };

export function MonthCalendar({ selected, maxDate, onSelect }: Props) {
  const start = parseDate(selected);
  const [view, setView] = useState({ year: start.year, month: start.month });
  const max = parseDate(maxDate);

  const firstWeekday = new Date(Date.UTC(view.year, view.month - 1, 1)).getUTCDay();
  const daysInMonth = new Date(Date.UTC(view.year, view.month, 0)).getUTCDate();
  const cells: (number | null)[] = [
    ...Array<null>(firstWeekday).fill(null),
    ...Array.from({ length: daysInMonth }, (_, i) => i + 1),
  ];
  while (cells.length % 7 !== 0) cells.push(null);
  const rows = Array.from({ length: cells.length / 7 }, (_, r) => cells.slice(r * 7, r * 7 + 7));

  const canNext = view.year < max.year || (view.year === max.year && view.month < max.month);
  const move = (delta: number) =>
    setView(({ year, month }) => {
      const index = year * 12 + (month - 1) + delta;
      return { year: Math.floor(index / 12), month: (index % 12) + 1 };
    });

  return (
    <View style={styles.card}>
      <View style={styles.header}>
        <Pressable onPress={() => move(-1)} accessibilityRole="button" accessibilityLabel="이전 달" style={styles.nav}>
          <Icon name="back" size={20} />
        </Pressable>
        <Text style={styles.title} accessibilityRole="header">
          {view.year}년 {view.month}월
        </Text>
        <Pressable
          onPress={() => canNext && move(1)}
          disabled={!canNext}
          accessibilityRole="button"
          accessibilityLabel="다음 달"
          accessibilityState={{ disabled: !canNext }}
          style={[styles.nav, !canNext && styles.navDisabled]}
        >
          <View style={styles.flip}>
            <Icon name="back" size={20} />
          </View>
        </Pressable>
      </View>

      <View style={styles.row}>
        {WEEKDAYS.map((w) => (
          <Text key={w} style={styles.weekday}>
            {w}
          </Text>
        ))}
      </View>

      {rows.map((row, r) => (
        <View key={r} style={styles.row}>
          {row.map((day, c) => {
            if (day === null) return <View key={c} style={styles.cell} />;
            const date = toDateString(view.year, view.month, day);
            const isSelected = date === selected;
            const disabled = date > maxDate;
            return (
              <Pressable
                key={c}
                onPress={() => onSelect(date)}
                disabled={disabled}
                accessibilityRole="button"
                accessibilityLabel={`${view.month}월 ${day}일`}
                accessibilityState={{ selected: isSelected, disabled }}
                style={styles.cell}
              >
                <View style={[styles.dayBox, isSelected && styles.dayBoxSelected]}>
                  <Text style={[styles.day, isSelected && styles.daySelected, disabled && styles.dayDisabled]}>{day}</Text>
                </View>
              </Pressable>
            );
          })}
        </View>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  card: { borderRadius: 14, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.raised, padding: 10, gap: 2 },
  header: { height: 48, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  title: { fontFamily: fonts.bold, fontSize: 19, lineHeight: 27, color: colors.text },
  nav: { width: 46, height: 48, alignItems: 'center', justifyContent: 'center' },
  navDisabled: { opacity: 0.3 },
  flip: { transform: [{ rotate: '180deg' }] },
  row: { flexDirection: 'row', gap: 2, justifyContent: 'center' },
  weekday: { width: 40, height: 30, textAlign: 'center', textAlignVertical: 'center', fontFamily: fonts.medium, fontSize: 13, lineHeight: 30, color: colors.textSub },
  cell: { width: 40, height: 43 },
  dayBox: { flex: 1, borderRadius: 10, alignItems: 'center', justifyContent: 'center' },
  dayBoxSelected: { backgroundColor: colors.green700 },
  day: { fontFamily: fonts.medium, fontSize: 15, lineHeight: 22, color: colors.text },
  daySelected: { fontFamily: fonts.bold, color: colors.onPrimary },
  dayDisabled: { opacity: 0.35 },
});
