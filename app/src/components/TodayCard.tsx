import { Image, Pressable, StyleSheet, Text, View, type ImageSourcePropType } from 'react-native';
import { colors, fonts } from '@/config/theme';
import { Button } from './Button';
import { Chevron } from './Icon';

// S4 홈 ① 재배 정보 + 오늘의 재배 가이드 (한 카드, 02-ux.md S4, 피그마 11-01 최종 개선안).
// 윗줄: 단계 그림 · 식물 이름 · N일째 · ⋮ / 아랫줄: 단계 이름 · 진행 점 5개 · [로드맵 보기 ›]
// 가이드: 큰 제목 + 본문 + 강조 버튼 하나 + "다음에 할 일".
type Props = {
  image: ImageSourcePropType;
  plantName: string;
  day: number; // 심은 날이 1일째
  progress: number; // 1~5
  stepName: string;
  headline: string;
  guide: string;
  buttonLabel: string;
  onButton: () => void;
  next?: string;
  onRoadmap: () => void;
  onMenu?: () => void;
};

export function TodayCard({ image, plantName, day, progress, stepName, headline, guide, buttonLabel, onButton, next, onRoadmap, onMenu }: Props) {
  return (
    <View style={styles.card}>
      <View style={styles.head}>
        <View style={styles.iconBox}>
          <Image source={image} style={styles.iconImage} accessibilityIgnoresInvertColors />
        </View>
        <Text style={styles.name} numberOfLines={1}>
          {plantName}
        </Text>
        <Text style={styles.day}>{`${day}일째`}</Text>
        <View style={{ flex: 1 }} />
        {onMenu && (
          <Pressable onPress={onMenu} accessibilityRole="button" accessibilityLabel="재배 옵션" style={styles.menu}>
            <View style={styles.dot} />
            <View style={styles.dot} />
            <View style={styles.dot} />
          </Pressable>
        )}
      </View>

      <View style={styles.stepRow}>
        <Text style={styles.stepName}>{stepName}</Text>
        <View style={styles.dots} accessible accessibilityLabel={`진행 ${progress}/5`}>
          {[1, 2, 3, 4, 5].map((n) => (
            <View key={n} style={[styles.progressDot, n < progress && styles.dotDone, n === progress && styles.dotNow]} />
          ))}
        </View>
        <View style={{ flex: 1 }} />
        <Pressable onPress={onRoadmap} accessibilityRole="link" accessibilityLabel="로드맵 보기" style={styles.link}>
          <Text style={styles.linkText}>로드맵 보기</Text>
          <Chevron />
        </Pressable>
      </View>

      <Text style={styles.headline} accessibilityRole="header">
        {headline}
      </Text>
      {!!guide && <Text style={styles.guide}>{guide}</Text>}
      <View style={styles.button}>
        <Button label={buttonLabel} onPress={onButton} />
      </View>
      {!!next && (
        <View style={styles.next} accessible accessibilityLabel={`다음에 할 일, ${next}`}>
          <Text style={styles.nextLabel}>다음에 할 일</Text>
          <Text style={styles.nextText}>{next}</Text>
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  card: { backgroundColor: colors.raised, borderRadius: 12, borderWidth: 1, borderColor: colors.line, paddingTop: 12, paddingHorizontal: 14, paddingBottom: 12 },
  head: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  iconBox: { width: 36, height: 36, borderRadius: 18, backgroundColor: colors.warm, alignItems: 'center', justifyContent: 'center' },
  iconImage: { width: 26, height: 26 },
  name: { flexShrink: 1, fontFamily: fonts.bold, fontSize: 18, lineHeight: 24, color: colors.text },
  day: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.green800 },
  menu: { width: 36, height: 36, marginRight: -8, alignItems: 'center', justifyContent: 'center', gap: 3 },
  dot: { width: 3.5, height: 3.5, borderRadius: 2, backgroundColor: colors.text },
  stepRow: { marginTop: 8, flexDirection: 'row', alignItems: 'center', gap: 10 },
  stepName: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.text },
  dots: { flexDirection: 'row', alignItems: 'center', gap: 7 },
  progressDot: { width: 7, height: 7, borderRadius: 3.5, borderWidth: 1, borderColor: colors.gray500 },
  dotDone: { backgroundColor: colors.green800, borderColor: colors.green800 },
  dotNow: { width: 10, height: 10, borderRadius: 5, backgroundColor: colors.green800, borderColor: colors.green800 },
  link: { minHeight: 36, flexDirection: 'row', alignItems: 'center', gap: 2 },
  linkText: { fontFamily: fonts.semibold, fontSize: 13, lineHeight: 19, color: colors.green800 },
  headline: { marginTop: 10, fontFamily: fonts.bold, fontSize: 20, lineHeight: 28, color: colors.text },
  guide: { marginTop: 6, fontFamily: fonts.regular, fontSize: 14, lineHeight: 21, color: colors.text },
  button: { marginTop: 14 },
  next: { marginTop: 10, paddingTop: 10, borderTopWidth: 1, borderTopColor: colors.line, flexDirection: 'row', gap: 12 },
  nextLabel: { fontFamily: fonts.medium, fontSize: 12, lineHeight: 18, color: colors.textSub },
  nextText: { flex: 1, fontFamily: fonts.medium, fontSize: 12, lineHeight: 18, color: colors.green800 },
});
