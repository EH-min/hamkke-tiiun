import { Pressable, StyleSheet, Text, View } from 'react-native';
import { colors, fonts } from '@/config/theme';
import { Icon } from './Icon';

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
      <View style={[styles.box, checked ? styles.boxChecked : styles.boxUnchecked]}>{checked && <Icon name="check" size={18} />}</View>
      <Text style={styles.label}>{label}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  row: {
    minHeight: 72, // 시스템 글자 크기가 커져 문구가 더 줄바꿈돼도 행이 같이 커지게 한다
    paddingVertical: 14,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: colors.line,
    paddingLeft: 14,
    paddingRight: 14,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 16,
  },
  box: { width: 24, height: 24, borderRadius: 6, alignItems: 'center', justifyContent: 'center' },
  boxChecked: { backgroundColor: colors.green700 },
  boxUnchecked: { backgroundColor: colors.raised, borderWidth: 1, borderColor: colors.gray500 },
  label: { flex: 1, fontFamily: fonts.semibold, fontSize: 15, lineHeight: 21, color: colors.text },
});
