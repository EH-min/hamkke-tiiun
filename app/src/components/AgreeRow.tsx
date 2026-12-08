import { Pressable, StyleSheet, Text } from 'react-native';
import { colors, fonts } from '@/config/theme';
import { Checkbox } from './Checkbox';

// Figma 동의/체크박스: 24×24 선택·미선택 + 안내 문구 행.
export function AgreeRow({ checked, onToggle, label }: { checked: boolean; onToggle: () => void; label: string }) {
  return (
    <Pressable
      onPress={onToggle}
      accessibilityRole="checkbox"
      accessibilityLabel={label.replace('\n', ' ')}
      accessibilityState={{ checked }}
      style={[styles.row, { backgroundColor: checked ? colors.primarySoft : colors.raised }]}
    >
      <Checkbox checked={checked} />
      <Text style={styles.label}>{label}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  row: {
    minHeight: 72, // 시스템 글자 크기가 커져 문구가 더 줄바꿈돼도 행이 같이 커지게 한다
    paddingVertical: 12,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: colors.gray300,
    paddingLeft: 14,
    paddingRight: 14,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
  },
  label: { flex: 1, fontFamily: fonts.semibold, fontSize: 16, lineHeight: 23, color: colors.text },
});
