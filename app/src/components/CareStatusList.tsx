import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';
import { colors, fonts } from '@/config/theme';
import type { CareView } from '@/hooks/useCarePlan';
import { formatMonthDay } from '@/services/kst';
import type { CareStatusLine } from '@/types/care';

export function CareLink({
  label,
  onPress,
  disabled = false,
  inverse = false,
}: {
  label: string;
  onPress: () => void;
  disabled?: boolean;
  inverse?: boolean;
}) {
  return (
    <Pressable accessibilityRole="button" accessibilityState={{ disabled }} disabled={disabled} onPress={onPress} style={({ pressed }) => [styles.link, pressed && { opacity: 0.65 }]}>
      <Text
        style={{ fontFamily: fonts.semibold, fontSize: 14, color: inverse ? colors.onPrimary : colors.green800, opacity: disabled ? 0.5 : 1 }}
      >
        {label}
      </Text>
    </Pressable>
  );
}
const names = { weekly_care: '물탱크 청소·영양제', thinning: '솎아주기', extension_pole: '연장 막대', water_refill: '물 채움' };
export function statusLines({ plan, overlays, today }: CareView) {
  const rows = [...(plan?.status_lines ?? [])];
  for (const { entry_key, state, log_type } of overlays) {
    if (!log_type || state === 'snoozed') continue;
    const done = state === 'done';
    const line: CareStatusLine = {
      log_type,
      entry_key,
      can_undo: done,
      text: names[log_type] + ' · ' + (done ? formatMonthDay(today) + ' 완료' : '되돌렸어요'),
    };
    const i = rows.findIndex((r) => r.entry_key === entry_key || (r.log_type === log_type && (done || !r.entry_key)));
    if (i >= 0) rows[i] = line;
    else rows.unshift(line);
  }
  return rows.slice(0, 3);
}
export function CareStatusList({ care }: { care: CareView }) {
  const rows = statusLines(care);
  const water = 'water_refill-' + care.today;
  return (
    <View style={styles.section}>
      {rows.map(({ text, entry_key, can_undo, log_type }) => (
        <View style={styles.row} key={entry_key ?? log_type}>
          <Text style={styles.text}>{text}</Text>
          {can_undo && entry_key && (
            <CareLink label="되돌리기" disabled={!!care.pending} onPress={() => care.act({ action: 'undo', entry_key })} />
          )}
        </View>
      ))}
      {!care.overlays.some((e) => e.entry_key === water) &&
        !rows.some((r) => r.entry_key === water && (r.can_undo || r.done_date === care.today)) && (
          <CareLink label="물 채웠어요" disabled={!!care.pending} onPress={() => care.act({ action: 'done', entry_key: water })} />
        )}
      {!!care.plan?.upcoming.length && (
        <View style={[styles.row, styles.schedule]}>
          <Text style={styles.label}>다음에 할 일</Text>
          <View style={{ flex: 1, gap: 4 }}>
            {care.plan.upcoming.slice(0, 2).map((item) => (
              <Text style={styles.next} key={item.task_key}>
                {[item.due_date ? formatMonthDay(item.due_date) : item.when_text, item.title].filter(Boolean).join(' · ')}
              </Text>
            ))}
          </View>
        </View>
      )}
    </View>
  );
}
export function CareSnackbar({ care }: { care: CareView }) {
  const undo = care.snack?.undo;
  if (!care.snack && !care.pending) return null;
  return (
    <View style={styles.snack} accessibilityLiveRegion="polite">
      {care.pending && <ActivityIndicator color={colors.onPrimary} />}
      <Text style={[styles.text, { color: colors.onPrimary }]}>{care.pending ? '저장 중…' : care.snack?.text}</Text>
      {undo && <CareLink inverse label="되돌리기" onPress={() => care.act({ action: 'undo', entry_key: undo })} />}
    </View>
  );
}
const styles = StyleSheet.create({
  section: { marginTop: 14, gap: 6 },
  row: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  link: { minHeight: 44, minWidth: 44, justifyContent: 'center', alignSelf: 'flex-start' },
  text: { flex: 1, fontFamily: fonts.medium, fontSize: 14, lineHeight: 21, color: colors.gray700 },
  schedule: { borderTopWidth: 1, borderColor: colors.line, paddingTop: 12, alignItems: 'flex-start' },
  label: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.gray700 },
  next: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.green800 },
  snack: {
    position: 'absolute',
    left: 20,
    right: 20,
    bottom: 38,
    borderRadius: 10,
    backgroundColor: colors.text,
    paddingHorizontal: 16,
    minHeight: 48,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
  },
});
