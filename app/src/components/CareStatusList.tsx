import { useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View, type TextStyle } from 'react-native';
import { SvgXml } from 'react-native-svg';
import { colors, fonts } from '@/config/theme';
import type { CareView } from '@/hooks/useCarePlan';
import { useWaterLog } from '@/hooks/useWaterLog';
import { CARE_NAMES, historyRows, historySummary, scheduleLabel, waterState } from '@/services/careRecords';
import { formatMonthDay } from '@/services/kst';
import { Chevron, Icon } from './Icon';
import { iconXml } from './iconXml';
import { BottomSheet, SheetTitle } from './RecordParts';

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

// 기록 아이콘. 하단 바 달력 아이콘(calendar-line)과 같은 선 굵기·색으로 그렸다.
// TODO(docs): Figma 아이콘 세트에 넣으면 iconXml.ts로 옮긴다.
const LOG_ICON =
  '<svg viewBox="0 0 24 24" fill="none" stroke="#657269" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="4.5" y="4" width="15" height="16.5" rx="2.5"/><path d="M8.5 9.5l1.6 1.6 3-3.1M8.5 15.5h7"/></svg>';

// S4 홈 관리 영역 B안 (02-ux.md 2026-12-15): 다음 관리 일정 + [관리 기록 보기] 한 줄. 상태·되돌리기·물 보충은 시트에서.
// 안드로이드는 한글을 글자 단위로 줄바꿈해 "차례예/요"처럼 끊긴다. " · " 마디별로 묶어 마디째 넘긴다.
function Phrases({ text, style }: { text: string; style: TextStyle }) {
  const parts = text.split(' · ');
  if (parts.length < 2) return <Text style={style}>{text}</Text>;
  return (
    <View accessible accessibilityLabel={text} style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 4 }}>
      {parts.map((part, i) => (
        <Text key={i} style={style}>
          {(i ? '· ' : '') + part}
        </Text>
      ))}
    </View>
  );
}

export function CareStatusList({ care }: { care: CareView }) {
  const [open, setOpen] = useState(false);
  const [sheet, setSheet] = useState(false);
  const upcoming = care.plan?.upcoming ?? [];
  const more = upcoming.length > 1;
  const summary = historySummary(care);
  const items = upcoming.map((item) => ({ item, when: scheduleLabel(item, care.today) }));
  const schedule = (
    <>
      <View style={styles.icon}>
        <Icon name="calendar-line" size={20} />
      </View>
      <View style={styles.body}>
        <Text style={styles.label}>다음 관리 일정</Text>
        {(open ? items : items.slice(0, 1)).map(({ item, when }) => (
          <View key={item.task_key} style={styles.item}>
            <Text style={[styles.date, when.past && styles.past]}>{when.text}</Text>
            <Text style={styles.name}>{item.title}</Text>
            {item.snoozed && <Text style={styles.muted}>미룬 일</Text>}
          </View>
        ))}
      </View>
      {more && (
        <View style={styles.side}>
          {!open && <Text style={styles.sideText}>{`외 ${upcoming.length - 1}개`}</Text>}
          <SvgXml xml={iconXml[open ? 'fold' : 'unfold']} width={13.65} height={7.65} />
        </View>
      )}
    </>
  );
  return (
    <View style={styles.section}>
      {more ? (
        <Pressable
          onPress={() => setOpen((v) => !v)}
          accessibilityRole="button"
          accessibilityState={{ expanded: open }}
          accessibilityLabel={'다음 관리 일정, ' + items.map(({ item, when }) => `${when.text} ${item.title}`).join(', ')}
          style={({ pressed }) => [styles.row, pressed && styles.pressed]}
        >
          {schedule}
        </Pressable>
      ) : (
        !!upcoming.length && <View style={styles.row}>{schedule}</View>
      )}
      <Pressable
        onPress={() => setSheet(true)}
        accessibilityRole="button"
        accessibilityLabel={`관리 기록 보기, ${summary.text}`}
        style={({ pressed }) => [styles.row, !!upcoming.length && styles.divider, pressed && styles.pressed]}
      >
        <View style={styles.icon}>
          <SvgXml xml={LOG_ICON} width={20} height={20} />
        </View>
        <View style={styles.body}>
          <Text style={styles.title}>관리 기록 보기</Text>
          <Phrases style={summary.done ? styles.done : styles.muted} text={summary.text} />
        </View>
        <View style={styles.side}>
          <Chevron size={18} />
        </View>
      </Pressable>
      <CareHistorySheet care={care} visible={sheet} onClose={() => setSheet(false)} />
    </View>
  );
}

function CareHistorySheet({ care, visible, onClose }: { care: CareView; visible: boolean; onClose: () => void }) {
  const water = waterState(care, useWaterLog(care.uid, care.cid, care.today, visible));
  const rows = historyRows(care);
  const busy = !!care.pending;
  const undo = (entry_key: string) => <CareLink label="되돌리기" disabled={busy} onPress={() => care.act({ action: 'undo', entry_key })} />;
  const waterText = {
    done: '오늘 완료',
    failed: '오늘 기록을 확인하지 못했어요',
    loading: '오늘 기록을 확인하고 있어요',
    none: water.last ? `마지막 기록 ${formatMonthDay(water.last)}` : '채운 날만 기록하면 돼요',
  }[water.status];
  return (
    <BottomSheet visible={visible} onClose={onClose} bottom={24}>
      <SheetTitle title="관리 기록" onClose={onClose} />
      <View>
        {rows.map((r, i) => (
          <View key={r.type} style={[styles.sheetRow, i > 0 && styles.divider]}>
            <View style={styles.body}>
              <Text style={styles.sheetName}>{r.name}</Text>
              <Phrases style={r.tone === 'done' ? styles.done : r.tone === 'muted' ? styles.muted : styles.plain} text={r.text} />
            </View>
            {r.undo && undo(r.undo)}
          </View>
        ))}
        <View style={[styles.sheetRow, rows.length > 0 && styles.divider]}>
          <View style={styles.body}>
            <Text style={styles.sheetName}>{CARE_NAMES.water_refill}</Text>
            <Text style={water.status === 'done' ? styles.done : water.status === 'none' && !water.last ? styles.muted : styles.plain}>{waterText}</Text>
          </View>
          {water.status === 'done' ? (
            undo(water.key)
          ) : (
            <Pressable
              onPress={() => care.act({ action: 'done', entry_key: water.key })}
              disabled={busy || water.status === 'loading'}
              accessibilityRole="button"
              accessibilityState={{ disabled: busy || water.status === 'loading', busy: care.pending?.entry_key === water.key }}
              hitSlop={4}
              style={({ pressed }) => [styles.small, pressed && styles.pressed, (busy || water.status === 'loading') && { opacity: 0.5 }]}
            >
              {care.pending?.entry_key === water.key ? <ActivityIndicator size="small" color={colors.text} /> : <Text style={styles.smallText}>물 채웠어요</Text>}
            </Pressable>
          )}
        </View>
      </View>
      <Text style={styles.foot}>앱에서 기록한 관리만 보여 드려요.</Text>
    </BottomSheet>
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
  section: { marginTop: 6 },
  link: { minHeight: 44, minWidth: 44, justifyContent: 'center', alignSelf: 'flex-start' },
  text: { flex: 1, fontFamily: fonts.medium, fontSize: 14, lineHeight: 21, color: colors.gray700 },
  // 카드 안의 카드 없이 흰 바탕 위 구분선 줄. 왼쪽 20 아이콘 칸에 맞춘다
  row: { flexDirection: 'row', alignItems: 'flex-start', gap: 12, paddingVertical: 12, minHeight: 48 },
  divider: { borderTopWidth: 1, borderTopColor: colors.line },
  pressed: { backgroundColor: colors.surface },
  icon: { width: 20, height: 20 },
  body: { flex: 1, gap: 3 },
  label: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.gray700 },
  title: { fontFamily: fonts.semibold, fontSize: 15, lineHeight: 22, color: colors.text },
  item: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'baseline', columnGap: 10 },
  date: { fontFamily: fonts.semibold, fontSize: 15, lineHeight: 22, color: colors.green800 },
  past: { color: colors.textSub },
  name: { fontFamily: fonts.medium, fontSize: 15, lineHeight: 22, color: colors.text },
  muted: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 21, color: colors.textSub },
  plain: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 21, color: colors.gray700 },
  done: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 21, color: colors.green800 },
  side: { alignSelf: 'center', flexDirection: 'row', alignItems: 'center', gap: 4 },
  sideText: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.textSub },
  sheetRow: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 14, minHeight: 64 },
  sheetName: { fontFamily: fonts.semibold, fontSize: 16, lineHeight: 23, color: colors.text },
  // 작은 테두리 버튼: 보조 버튼(Button secondary)의 테두리·글꼴을 줄였다. 보이는 높이 36, hitSlop으로 44
  small: { minHeight: 36, paddingHorizontal: 14, borderWidth: 1, borderColor: colors.gray500, borderRadius: 10, backgroundColor: colors.raised, alignItems: 'center', justifyContent: 'center' },
  smallText: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.text },
  foot: { marginTop: 4, fontFamily: fonts.regular, fontSize: 13, lineHeight: 19, color: colors.textSub },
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
