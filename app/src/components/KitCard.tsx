import { Image, Pressable, StyleSheet, Text, View } from 'react-native';
import { colors, fonts } from '@/config/theme';
import { kitImage, plantTypeLabel, type Kit } from '@/services/kits';
import { Checkbox } from './Checkbox';
import { Icon } from './Icon';

// S3 씨앗 키트 카드 (Figma planting): 사진 + 이름 + 종류 + 체크박스. 선택하면 연한 초록 배경.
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
  const photo = kitImage(kit.kit_id);
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled}
      accessibilityRole="radio"
      accessibilityLabel={`${kit.plant_name}, ${plantTypeLabel(kit.plant_type)}`}
      accessibilityState={{ selected, checked: selected, disabled }}
      style={[styles.card, { backgroundColor: selected ? colors.primarySoft : colors.raised }]}
    >
      {photo ? (
        <Image source={photo} style={styles.photo} resizeMode="cover" accessibilityIgnoresInvertColors />
      ) : (
        <View style={[styles.photo, styles.placeholder]}>
          <Icon name="sprout" size={32} />
        </View>
      )}
      <View style={styles.text}>
        <Text style={styles.name}>{kit.plant_name}</Text>
        <Text style={styles.type}>{plantTypeLabel(kit.plant_type)}</Text>
      </View>
      <Checkbox checked={selected} />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  card: {
    minHeight: 103,
    borderRadius: 20,
    borderWidth: 1,
    borderColor: colors.line,
    paddingVertical: 12,
    paddingLeft: 11,
    paddingRight: 19,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 13,
  },
  photo: { width: 75, height: 76, borderRadius: 12 },
  placeholder: { backgroundColor: colors.surface, alignItems: 'center', justifyContent: 'center' },
  text: { flex: 1, gap: 6 },
  name: { fontFamily: fonts.bold, fontSize: 18, lineHeight: 25, color: colors.text },
  type: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 19, color: colors.textSub },
});
