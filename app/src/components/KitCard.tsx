import { Image, type ImageSourcePropType, Pressable, StyleSheet, Text, View } from 'react-native';
import { colors, fonts } from '@/config/theme';
import { kitImage, kitLabel, type Kit } from '@/services/kits';

// Figma 재배 시작(522:8640)의 키트별 그림. 청치마상추는 공통 초록 상추 이미지를 쓴다.
const startImages: Record<string, ImageSourcePropType> = {
  vitamin_greens: require('../../assets/images/kits/start/vitamin_greens.png'),
  dill: require('../../assets/images/kits/start/dill.png'),
  kale: require('../../assets/images/kits/start/kale.png'),
  romaine: require('../../assets/images/kits/start/romaine.png'),
  perilla: require('../../assets/images/kits/start/perilla.png'),
  butterhead_lettuce: require('../../assets/images/kits/start/butterhead_lettuce.png'),
  cherry_tomato: require('../../assets/images/kits/start/cherry_tomato.png'),
  yellow_cherry_tomato: require('../../assets/images/kits/start/yellow_cherry_tomato.png'),
  marigold_orange: require('../../assets/images/kits/start/marigold_orange.png'),
  marigold_yellow: require('../../assets/images/kits/start/marigold_yellow.png'),
  gazania_red: require('../../assets/images/kits/start/gazania_red.png'),
  snapdragon_pink: require('../../assets/images/kits/start/snapdragon_pink.png'),
  impatiens_white: require('../../assets/images/kits/start/impatiens_white.png'),
  osteospermum_white: require('../../assets/images/kits/start/osteospermum_white.png'),
  french_marigold_mix: require('../../assets/images/kits/start/french_marigold_mix.png'),
  sunflower: require('../../assets/images/kits/start/sunflower.png'),
};

// S3 씨앗 키트 카드 (Figma 재배 시작): 위에 키트 사진, 아래에 이름과 색. 선택하면 초록 테두리와 오른쪽 위 ✓.
export function KitCard({ kit, selected, onPress, disabled }: { kit: Kit; selected: boolean; onPress: () => void; disabled?: boolean }) {
  const photo = startImages[kit.kit_id] ?? kitImage(kit.kit_id);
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
