import { Pressable, StyleSheet, Text, View } from 'react-native';
import { SvgXml } from 'react-native-svg';
import { colors, fonts } from '@/config/theme';
import { Chevron } from './Icon';
import { iconXml, type IconName } from './iconXml';

// Figma S4 "내 재배 카드": 단계 그림 + 식물 이름 + "11월 24일에 심음 · 9일째" + 진행 알약 + 단계 이름 + 로드맵·그때와 지금.
type Props = {
  icon: IconName; // 단계 그림 (step-*)
  plantName: string;
  subtitle: string;
  progress: number; // 1~5
  stepName: string;
  onRoadmap: () => void;
  onCompare: () => void;
};

// 시안은 40칸 그림을 34칸에 줄여 넣는다(0.85배). SVG 원본 크기에 같은 비율을 곱해 그린다.
function StepIcon({ name }: { name: IconName }) {
  const xml = iconXml[name];
  const [w, h] = /width="([\d.]+)" height="([\d.]+)"/.exec(xml)!.slice(1).map((n) => Number(n) * 0.85);
  return (
    <View style={styles.iconBox}>
      <SvgXml xml={xml} width={w} height={h} />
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

export function CultivationCard({ icon, plantName, subtitle, progress, stepName, onRoadmap, onCompare }: Props) {
  return (
    <View style={styles.card} accessibilityLabel="내 재배 카드">
      <View style={styles.head}>
        <StepIcon name={icon} />
        <View style={styles.texts}>
          <Text style={styles.name} numberOfLines={1}>
            {plantName}
          </Text>
          <Text style={styles.sub}>{subtitle}</Text>
        </View>
        <View style={styles.pill} accessibilityLabel={`진행 ${progress}/5`}>
          <Text style={styles.pillText}>{progress} / 5</Text>
        </View>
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
  iconBox: { width: 34, height: 34, marginTop: 3, alignItems: 'center', justifyContent: 'center' },
  texts: { flex: 1 },
  name: { fontFamily: fonts.bold, fontSize: 18, lineHeight: 24, color: colors.text },
  sub: { marginTop: 4, fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.textSub },
  pill: { height: 25, minWidth: 49, borderRadius: 12.5, backgroundColor: colors.surface, alignItems: 'center', justifyContent: 'center', marginTop: 3 },
  pillText: { fontFamily: fonts.bold, fontSize: 11, lineHeight: 17, color: colors.green800 },
  step: { marginTop: 7, marginLeft: 14, fontFamily: fonts.bold, fontSize: 14, lineHeight: 20, color: colors.green800 },
  divider: { height: 1, marginTop: 3, marginHorizontal: 14, backgroundColor: colors.line },
  links: { flexDirection: 'row', paddingHorizontal: 9, gap: 7 },
  link: { flex: 1, height: 36, paddingHorizontal: 5, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  linkText: { fontFamily: fonts.semibold, fontSize: 13, lineHeight: 19, color: colors.text },
});
