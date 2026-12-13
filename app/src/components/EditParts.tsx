import { useState } from 'react';
import { Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import { colors, fonts } from '@/config/theme';
import { formatDateDay } from '@/services/kst';
import type { RoadmapStep } from '@/types/enums';
import { Chevron } from './Icon';
import { BottomSheet, SheetTitle } from './RecordParts';

// 일기를 쓰는 화면(S7 일기 쓰기)과 고치는 화면(S9 기록 수정)이 같은 틀을 쓰도록 공통으로 둔 부품이다 (Figma S7·S9 수정).
// 날짜 제목 → 사진(눌러서 대표 변경) → 성장 단계 카드 → 일기 본문 → [저장] 순서와 모양을 한 곳에서 정한다.

/** 큰 날짜 제목과 "사진 N장". right를 주면 "사진 N장" 자리에 그것을 둔다(S7의 단계 칩). */
export function EditDateHeader({ date, count, right }: { date: string; count: number; right?: React.ReactNode }) {
  return (
    <View style={styles.dateRow}>
      <Text style={styles.dateTitle}>{formatDateDay(date)}</Text>
      {right ?? <Text style={styles.count}>사진 {count}장</Text>}
    </View>
  );
}

/** S7 날짜 줄 오른쪽의 작은 단계 칩. 누르면 단계 시트가 열린다. free면 누를 수 없는 "✿ 자유 기록" (02-ux.md S7 배치) */
export function StepChip({ value, free, onPress, disabled }: { value?: string; free?: boolean; onPress: () => void; disabled?: boolean }) {
  if (free) return <Text style={styles.chipFree}>✿ 자유 기록</Text>;
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled}
      hitSlop={8}
      accessibilityRole="button"
      accessibilityLabel={`성장 단계 고르기, 지금은 ${value ?? '고르지 않음'}`}
      style={styles.chip}
    >
      <Text style={styles.chipText}>{value ?? '단계 고르기'}</Text>
      <Chevron size={16} />
    </Pressable>
  );
}

/** 사진을 눌러 대표를 바꿀 수 있다는 안내. 고를 사진이 둘 이상일 때만 보인다. */
export function CoverHint({ count }: { count: number }) {
  return count > 1 ? <Text style={styles.helper}>사진을 눌러 대표 사진을 바꿀 수 있어요.</Text> : null;
}

/** 성장 단계 한 줄 카드. 누르면 단계 시트가 열린다. reason은 "AI 판단 · …" 같은 보조 문구. */
export function StepCard({ value, reason, onPress, disabled }: { value?: string; reason?: string; onPress: () => void; disabled?: boolean }) {
  return (
    <Pressable onPress={onPress} disabled={disabled} accessibilityRole="button" accessibilityLabel={`성장 단계 고르기, 지금은 ${value ?? '고르지 않음'}`} style={styles.card}>
      <View style={styles.stepRow}>
        <Text style={styles.stepTitle}>성장 단계</Text>
        <View style={styles.stepValueRow}>
          <Text style={styles.stepValue}>{value ?? '단계 고르기'}</Text>
          <Chevron size={18} />
        </View>
      </View>
      {/* AI 판단 이유는 길면 두 줄로 넘어가 카드가 무거워진다: 한 줄로 두고 넘치면 말줄임(…)한다 */}
      {!!reason && (
        <Text style={styles.reason} numberOfLines={1} ellipsizeMode="tail">
          {reason}
        </Text>
      )}
    </Pressable>
  );
}

/** 자유 기록은 단계를 고르지 않아서 단계 카드 자리에 이 표시를 둔다. */
export function FreeRecordCard() {
  return (
    <View style={styles.card}>
      <Text style={styles.freeLabel}>✿ 자유 기록</Text>
    </View>
  );
}

/** 일기 본문 제목 줄(오른쪽에 "다시 쓰기" 같은 동작을 둘 수 있다), 입력칸, 보조 문구. */
export function DiaryField({
  label,
  right,
  value,
  onChangeText,
  editable = true,
  helper,
  top,
}: {
  label: string;
  right?: React.ReactNode;
  value: string;
  onChangeText: (text: string) => void;
  editable?: boolean;
  helper?: string;
  /** 제목 줄과 입력칸 사이에 둘 것(S7의 질문 상자). 주면 helper는 그 안에서 쓰고 입력칸 아래엔 두지 않는다. */
  top?: React.ReactNode;
}) {
  const [focused, setFocused] = useState(false);
  return (
    <View style={{ gap: 6 }}>
      <View style={styles.labelRow}>
        <Text style={styles.label}>{label}</Text>
        {right}
      </View>
      {top}
      <TextInput
        value={value}
        onChangeText={onChangeText}
        onFocus={() => setFocused(true)}
        onBlur={() => setFocused(false)}
        multiline
        editable={editable}
        maxLength={1200}
        placeholder="사진 속 순간을 기억나는 대로 적어 보세요."
        placeholderTextColor={colors.textSub}
        accessibilityLabel="일기 본문"
        style={[styles.input, focused && styles.inputFocused]}
      />
      {!!helper && !top && <Text style={styles.helper}>{helper}</Text>}
    </View>
  );
}

/** 성장 단계를 고르는 시트 */
export function StepPickerSheet({
  visible,
  steps,
  labelOf,
  selected,
  onSelect,
  onClose,
}: {
  visible: boolean;
  steps: readonly RoadmapStep[];
  labelOf: (step: RoadmapStep) => string;
  selected?: RoadmapStep;
  onSelect: (step: RoadmapStep) => void;
  onClose: () => void;
}) {
  return (
    <BottomSheet visible={visible} onClose={onClose}>
      <SheetTitle title="단계 고르기" onClose={onClose} />
      <View style={{ gap: 6 }}>
        {steps.map((s) => (
          <Pressable key={s} onPress={() => onSelect(s)} accessibilityRole="button" accessibilityState={{ selected: s === selected }} style={styles.option}>
            <Text style={styles.optionText}>{labelOf(s)}</Text>
            {s === selected && <Text style={styles.check}>✓</Text>}
          </Pressable>
        ))}
      </View>
    </BottomSheet>
  );
}

const styles = StyleSheet.create({
  dateRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  dateTitle: { fontFamily: fonts.bold, fontSize: 24, lineHeight: 32, color: colors.text },
  count: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.textSub },
  chip: { flexDirection: 'row', alignItems: 'center', gap: 2, paddingLeft: 12, paddingRight: 8, height: 32, borderRadius: 16, borderWidth: 1, borderColor: colors.line },
  chipText: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.text },
  chipFree: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.textSub },
  helper: { fontFamily: fonts.regular, fontSize: 13, lineHeight: 19, color: colors.textSub },

  card: { gap: 6, paddingHorizontal: 14, paddingVertical: 12, borderRadius: 12, borderWidth: 1, borderColor: colors.line },
  stepRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  stepTitle: { fontFamily: fonts.medium, fontSize: 14, lineHeight: 20, color: colors.textSub },
  stepValueRow: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  stepValue: { fontFamily: fonts.bold, fontSize: 15, lineHeight: 21, color: colors.text },
  reason: { fontFamily: fonts.regular, fontSize: 12, lineHeight: 16, color: colors.textSub },
  freeLabel: { fontFamily: fonts.bold, fontSize: 14, lineHeight: 20, color: colors.green800 },

  labelRow: { height: 44, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  label: { fontFamily: fonts.bold, fontSize: 16, lineHeight: 23, color: colors.text },
  input: { minHeight: 132, borderRadius: 12, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.raised, paddingHorizontal: 14, paddingVertical: 13, fontFamily: fonts.regular, fontSize: 16, lineHeight: 23, color: colors.text, textAlignVertical: 'top' },
  inputFocused: { borderWidth: 1.5, borderColor: colors.green700 },

  option: { height: 46, borderRadius: 8, backgroundColor: colors.surface, paddingHorizontal: 10, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  optionText: { fontFamily: fonts.medium, fontSize: 15, lineHeight: 21, color: colors.text },
  check: { fontFamily: fonts.bold, fontSize: 16, lineHeight: 23, color: colors.green700 },
});
