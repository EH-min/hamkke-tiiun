import { Pressable, StyleSheet, Text, View } from 'react-native';
import { colors, fonts } from '@/config/theme';
import { Chevron } from './Icon';

// Figma S4 "오늘의 가이드": 머리글("오늘의 재배 가이드") + 큰 제목 + 가이드 한 줄 + 아이와 해볼 질문(왼쪽 막대) + 글자 링크 [첫 사진 찍기 / 지금 찍기 ›] (02-ux.md).
type Props = { headline: string; guide: string; question: string; buttonLabel: string; onCapture: () => void };

export function GuideCard({ headline, guide, question, buttonLabel, onCapture }: Props) {
  return (
    <View style={styles.card} accessibilityLabel="오늘의 가이드">
      <Text style={styles.header}>오늘의 재배 가이드</Text>
      <Text style={styles.headline}>{headline}</Text>
      <Text style={styles.guide}>{guide}</Text>
      {!!question && (
        <View style={styles.question}>
          <View style={styles.bar} />
          <Text style={styles.questionText}>{`“${question}”`}</Text>
        </View>
      )}
      <Pressable onPress={onCapture} accessibilityRole="button" accessibilityLabel={buttonLabel} style={styles.link}>
        <Text style={styles.linkText}>{buttonLabel}</Text>
        <Chevron />
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  card: { backgroundColor: colors.warm, borderRadius: 12, paddingTop: 12, paddingHorizontal: 15, paddingBottom: 8 },
  header: { fontFamily: fonts.bold, fontSize: 13, lineHeight: 19, color: colors.green800 },
  headline: { marginTop: 4, fontFamily: fonts.bold, fontSize: 25, lineHeight: 34, color: colors.text },
  guide: { marginTop: 6, fontFamily: fonts.regular, fontSize: 14, lineHeight: 22, color: colors.textSub },
  question: { marginTop: 16, height: 36, justifyContent: 'center' },
  bar: { position: 'absolute', left: 0, top: 7, width: 2, height: 21, borderRadius: 1, backgroundColor: colors.green800 },
  questionText: { marginLeft: 10, fontFamily: fonts.medium, fontSize: 14, lineHeight: 20, color: colors.textSub },
  link: { marginTop: 6, minHeight: 44, flexDirection: 'row', alignItems: 'center', gap: 4 },
  linkText: { fontFamily: fonts.bold, fontSize: 15, lineHeight: 21, color: colors.green800 },
});
