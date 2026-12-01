import { StyleSheet, View } from 'react-native';
import { colors } from '@/config/theme';
import { Icon } from './Icon';

// Figma 동의/체크박스: 24×24, 선택(초록 + 체크) / 미선택(테두리). 눌림은 감싸는 쪽에서 처리한다.
export function Checkbox({ checked }: { checked: boolean }) {
  return (
    <View style={[styles.box, checked ? styles.checked : styles.unchecked]}>{checked && <Icon name="check" size={18} />}</View>
  );
}

const styles = StyleSheet.create({
  box: { width: 24, height: 24, borderRadius: 6, alignItems: 'center', justifyContent: 'center' },
  checked: { backgroundColor: colors.green700 },
  unchecked: { backgroundColor: colors.raised, borderWidth: 1, borderColor: colors.gray500 },
});
