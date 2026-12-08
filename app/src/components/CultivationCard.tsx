import { Image, Pressable, StyleSheet, Text, View, type ImageSourcePropType } from 'react-native';
import { colors, fonts } from '@/config/theme';
import { Chevron } from './Icon';

// Figma S4 "내 재배 카드": 단계 그림 + 식물 이름 + "11월 24일에 심음 · 9일째" + 진행 알약 + 단계 이름 + 로드맵·그때와 지금.
type Props = {
  image: ImageSourcePropType; // 단계 그림 (stepImage)
  plantName: string;
  subtitle: string;
  progress: number; // 1~5
  stepName: string;
  onRoadmap: () => void;
  onCompare: () => void;
  onMenu?: () => void; // 재배 옵션(⋮) 열기. 없으면 ⋮를 그리지 않는다
};

function StepIcon({ source }: { source: ImageSourcePropType }) {
  return (
    <View style={styles.iconBox}>
      <Image source={source} style={styles.iconImage} accessibilityIgnoresInvertColors />
    </View>
  );
}

function LinkButton({ label, onPress }: { label: string; onPress: () => void }) {
  return (
    <Pressable onPress={onPress} accessibilityRole="link" accessibilityLabel={label} style={styles.link}>
      <Text style={styles.linkText}>{label}</Text>
      <Chevron />
    </Pressable>
  );
}

export function CultivationCard({ image, plantName, subtitle, progress, stepName, onRoadmap, onCompare, onMenu }: Props) {
  return (
    <View style={styles.card} accessibilityLabel="내 재배 카드">
      <View style={styles.head}>
        <StepIcon source={image} />
        <View style={styles.texts}>
          <Text style={styles.name} numberOfLines={1}>
            {plantName}
          </Text>
          <Text style={styles.sub}>{subtitle}</Text>
        </View>
        <View style={styles.pill} accessibilityLabel={`진행 ${progress}/5`}>
          <Text style={styles.pillText}>{progress} / 5</Text>
        </View>
        {onMenu && (
          <Pressable onPress={onMenu} accessibilityRole="button" accessibilityLabel="재배 옵션" style={styles.menu}>
            <View style={styles.dot} />
            <View style={styles.dot} />
            <View style={styles.dot} />
          </Pressable>
        )}
      </View>
      <Text style={styles.step}>{stepName}</Text>
      <View style={styles.divider} />
      <View style={styles.links}>
        <LinkButton label="로드맵 보기" onPress={onRoadmap} />
        <LinkButton label="그때와 지금" onPress={onCompare} />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  card: { backgroundColor: colors.raised, borderRadius: 11, borderWidth: 1, borderColor: colors.line, height: 126, overflow: 'hidden' },
  head: { flexDirection: 'row', paddingTop: 11, paddingLeft: 11, paddingRight: 14, gap: 10 },
  iconBox: { width: 40, height: 40, borderRadius: 20, backgroundColor: colors.warm, alignItems: 'center', justifyContent: 'center' },
  iconImage: { width: 28, height: 28 },
  texts: { flex: 1 },
  name: { fontFamily: fonts.bold, fontSize: 18, lineHeight: 24, color: colors.text },
  sub: { marginTop: 4, fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.textSub },
  pill: { height: 25, minWidth: 49, borderRadius: 12.5, backgroundColor: colors.surface, alignItems: 'center', justifyContent: 'center', marginTop: 3 },
  menu: { width: 36, height: 36, marginTop: -3, marginRight: -8, alignItems: 'center', justifyContent: 'center', gap: 3 },
  dot: { width: 3.5, height: 3.5, borderRadius: 2, backgroundColor: colors.text },
  pillText: { fontFamily: fonts.bold, fontSize: 11, lineHeight: 17, color: colors.green800 },
  step: { marginTop: 7, marginLeft: 14, fontFamily: fonts.bold, fontSize: 14, lineHeight: 20, color: colors.green800 },
  divider: { height: 1, marginTop: 3, marginHorizontal: 14, backgroundColor: colors.line },
  links: { flexDirection: 'row', paddingHorizontal: 9, gap: 7 },
  link: { flex: 1, height: 36, paddingHorizontal: 5, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  linkText: { fontFamily: fonts.semibold, fontSize: 13, lineHeight: 19, color: colors.text },
});
