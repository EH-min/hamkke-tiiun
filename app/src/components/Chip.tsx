import { Pressable, StyleSheet, Text, View } from 'react-native';
import { colors, type } from '@/config/theme';

// Figma 칩/선택 칩: 표시 높이 36, 눌리는 영역 48, 라벨에 맞춰 너비가 늘어난다.
export function Chip({ label, selected, onPress }: { label: string; selected: boolean; onPress: () => void }) {
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="radio"
      accessibilityLabel={label}
      accessibilityState={{ selected, checked: selected }}
      style={styles.hit}
    >
      <View style={[styles.chip, selected ? styles.selected : styles.unselected]}>
        <Text style={[type.chipLabel, { color: selected ? colors.onPrimary : colors.text }]}>{label}</Text>
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  hit: { minWidth: 48, height: 48, alignItems: 'center', justifyContent: 'center' },
  chip: { height: 36, paddingHorizontal: 16, borderRadius: 18, alignItems: 'center', justifyContent: 'center' },
  selected: { backgroundColor: colors.primary },
  unselected: { backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.line },
});
