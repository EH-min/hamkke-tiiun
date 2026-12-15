import { Pressable, StyleSheet, Text, View } from 'react-native';
import { colors, type } from '@/config/theme';

// Figma 칩/선택 칩: 표시 높이 36, 눌리는 영역 48, 라벨에 맞춰 너비가 늘어난다.
// 선택 색: Figma는 role/primary(#28b14c)지만 흰 글자 대비가 2.81:1이라 기존 green700(#1a7f35, 5.08:1)을 쓴다 (WCAG 1.4.3 일반 글자 4.5:1).
export function Chip({
  label,
  selected,
  onPress,
  disabled,
}: {
  label: string;
  selected: boolean;
  onPress: () => void;
  disabled?: boolean;
}) {
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled}
      accessibilityRole="radio"
      accessibilityLabel={label}
      accessibilityState={{ selected, checked: selected, disabled }}
      style={styles.hit}
    >
      <View style={[styles.chip, selected ? styles.selected : styles.unselected]}>
        <Text style={[type.chipLabel, { color: selected ? colors.onPrimary : colors.text }]}>{label}</Text>
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  hit: { minWidth: 48, minHeight: 48, alignItems: 'center', justifyContent: 'center' },
  chip: { minHeight: 36, paddingVertical: 5, paddingHorizontal: 12, borderRadius: 18, alignItems: 'center', justifyContent: 'center' },
  selected: { backgroundColor: colors.green700 },
  unselected: { backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.line },
});
