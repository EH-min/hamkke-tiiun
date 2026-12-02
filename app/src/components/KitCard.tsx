import { Pressable, StyleSheet, Text, View } from 'react-native';
import { colors, fonts } from '@/config/theme';
import { plantTypeLabel, type Kit } from '@/services/kits';

// S3 씨앗 키트 행 (Figma 씨앗 키트): 이름 + 종류 + 오른쪽 선택 표식. 선택하면 초록 테두리.
export function KitCard({
  kit,
  selected,
  onPress,
  disabled,
}: {
  kit: Kit;
  selected: boolean;
  onPress: () => void;
  disabled?: boolean;
}) {
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled}
      accessibilityRole="radio"
      accessibilityLabel={`${kit.plant_name}, ${plantTypeLabel(kit.plant_type)}`}
      accessibilityState={{ selected, checked: selected, disabled }}
      style={[styles.card, { borderColor: selected ? colors.green700 : colors.line }]}
    >
      <View style={styles.text}>
        <Text style={styles.name}>{kit.plant_name}</Text>
        <Text style={styles.type}>{plantTypeLabel(kit.plant_type)}</Text>
      </View>
      <View style={[styles.radio, { backgroundColor: selected ? colors.green700 : colors.raised }]} />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  card: {
    minHeight: 58,
    borderRadius: 12,
    borderWidth: 1,
    backgroundColor: colors.raised,
    paddingVertical: 8,
    paddingHorizontal: 12,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
  },
  text: { flex: 1 },
  name: { fontFamily: fonts.semibold, fontSize: 16, lineHeight: 23, color: colors.text },
  type: { fontFamily: fonts.regular, fontSize: 13, lineHeight: 19, color: colors.textSub },
  radio: { width: 18, height: 18, borderRadius: 9, borderWidth: 1, borderColor: colors.textSub },
});
