import { Image, Pressable, StyleSheet, Text, View, type ImageSourcePropType } from 'react-native';
import { colors, fonts } from '@/config/theme';

// Figma S4 "진행 중 재배" 카드. 기본형은 진행 막대와 구분선이 있고, 초안 도착 카드와 함께 나올 때는 줄인 형태(compact)다.
type Props = {
  dayText: string; // 심은 지 N일째
  plantName: string;
  stepText: string; // 1단계 · 씨앗 심기 / ② 싹 기다리기
  image: ImageSourcePropType | null;
  /** 1~5. compact에서는 쓰지 않는다. */
  progress: number;
  compact?: boolean;
  onRoadmap: () => void;
  onCompare: () => void;
};

function LinkButton({ label, onPress, flex }: { label: string; onPress: () => void; flex?: number }) {
  return (
    <Pressable onPress={onPress} accessibilityRole="link" accessibilityLabel={label} style={[styles.link, flex ? { flex } : null]}>
      <Text style={styles.linkText}>{label} ›</Text>
    </Pressable>
  );
}

export function CultivationCard({ dayText, plantName, stepText, image, progress, compact, onRoadmap, onCompare }: Props) {
  const photoStyle = compact ? styles.photoCompact : styles.photo;
  return (
    <View style={[styles.card, compact && styles.cardCompact]} accessibilityLabel="진행 중 재배">
      <View style={styles.top}>
        <View style={styles.texts}>
          <Text style={styles.day}>{dayText}</Text>
          <Text style={[styles.name, compact && styles.nameCompact]} numberOfLines={1}>
            {plantName}
          </Text>
          <Text style={[styles.step, compact && styles.stepCompact]} numberOfLines={1}>
            {stepText}
          </Text>
        </View>
        {image ? <Image source={image} style={photoStyle} accessibilityIgnoresInvertColors /> : <View style={[photoStyle, styles.photoEmpty]} />}
      </View>

      {!compact && (
        <>
          <View style={styles.progressRow} accessibilityLabel={`진행 ${progress}/5`}>
            <View style={styles.bars}>
              {[1, 2, 3, 4, 5].map((n) => (
                <View key={n} style={[styles.bar, { backgroundColor: n <= progress ? colors.primaryButtonFill : colors.line }]} />
              ))}
            </View>
            <Text style={styles.progressText}>{progress}/5</Text>
          </View>
          <View style={styles.divider} />
        </>
      )}

      <View style={[styles.links, compact && styles.linksCompact]}>
        <LinkButton label="로드맵 보기" onPress={onRoadmap} flex={144} />
        <LinkButton label="그때와 지금" onPress={onCompare} flex={128} />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    backgroundColor: colors.raised,
    borderRadius: 20,
    borderWidth: 1,
    borderColor: colors.line,
    paddingTop: 16,
    paddingHorizontal: 16,
    paddingBottom: 24,
  },
  cardCompact: { paddingTop: 15, paddingBottom: 14 },
  top: { flexDirection: 'row', alignItems: 'flex-start', gap: 8 },
  texts: { flex: 1 },
  day: { fontFamily: fonts.semibold, fontSize: 13, lineHeight: 18, color: colors.green800 },
  name: { fontFamily: fonts.bold, fontSize: 25, lineHeight: 34, color: colors.text, marginTop: 7 },
  nameCompact: { fontSize: 23, lineHeight: 32, marginTop: 10 },
  step: { fontFamily: fonts.semibold, fontSize: 15, lineHeight: 21, color: colors.text, marginTop: 6 },
  stepCompact: { marginTop: 9 },
  photo: { width: 89, height: 96, borderRadius: 15, marginTop: 2, marginRight: 4 },
  photoCompact: { width: 100, height: 100, borderRadius: 13, marginTop: 0, marginRight: 4 },
  photoEmpty: { backgroundColor: colors.surface },
  progressRow: { flexDirection: 'row', alignItems: 'center', gap: 7, marginTop: 4 },
  bars: { flexDirection: 'row', gap: 4 },
  bar: { width: 24, height: 4, borderRadius: 2 },
  progressText: { fontFamily: fonts.medium, fontSize: 12, lineHeight: 16, color: colors.textSub },
  divider: { height: 1, backgroundColor: colors.line, marginTop: 23 },
  links: { flexDirection: 'row', marginTop: 17 },
  linksCompact: { marginTop: 12 },
  link: { height: 38, justifyContent: 'center' },
  linkText: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 19, color: colors.green800 },
});
