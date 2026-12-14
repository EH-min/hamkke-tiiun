import { Image, Pressable, StyleSheet, Text, View } from 'react-native';
import { colors, fonts } from '@/config/theme';
import { kitImage, kitLabel, type Kit } from '@/services/kits';

// S3 씨앗 키트 카드 (Figma 재배 시작): 위에 키트 사진, 아래에 이름과 색. 선택하면 초록 테두리와 오른쪽 위 ✓.
export function KitCard({ kit, selected, onPress, disabled }: { kit: Kit; selected: boolean; onPress: () => void; disabled?: boolean }) {
  const photo = kitImage(kit.kit_id);
  const { name, detail } = kitLabel(kit);
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled}
      accessibilityRole="radio"
      accessibilityLabel={kit.plant_name}
      accessibilityState={{ selected, checked: selected, disabled }}
      style={[styles.card, { borderColor: selected ? colors.green700 : colors.line, borderWidth: selected ? 1.5 : 1 }]}
    >
      <View style={styles.photoBox}>{photo ? <Image source={photo} style={styles.photo} resizeMode="cover" accessibilityIgnoresInvertColors /> : null}</View>
      <View style={styles.text}>
        <Text style={styles.name} numberOfLines={1}>
          {name}
        </Text>
        {!!detail && (
          <Text style={styles.detail} numberOfLines={1}>
            {detail}
          </Text>
        )}
      </View>
      {selected && (
        <View style={styles.check}>
          <Text style={styles.checkMark}>✓</Text>
        </View>
      )}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  card: { width: '48.5%', borderRadius: 12, backgroundColor: colors.raised, overflow: 'hidden' },
  photoBox: { aspectRatio: 1.05, backgroundColor: colors.warm },
  photo: { width: '100%', height: '100%' },
  text: { paddingHorizontal: 10, paddingTop: 8, paddingBottom: 10, minHeight: 56 },
  name: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.text },
  detail: { fontFamily: fonts.regular, fontSize: 12, lineHeight: 17, color: colors.textSub },
  check: { position: 'absolute', top: 8, right: 8, width: 22, height: 22, borderRadius: 11, backgroundColor: colors.green700, alignItems: 'center', justifyContent: 'center' },
  checkMark: { fontFamily: fonts.bold, fontSize: 13, lineHeight: 17, color: colors.onPrimary },
});
