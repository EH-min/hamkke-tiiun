import { StyleSheet, Text, View } from 'react-native';
import { colors, fonts } from '@/config/theme';
import { Button } from './Button';

// Figma S4 "오늘의 가이드" 카드: 가이드 한 줄 + 아이와 해볼 질문 한 줄 + [지금 찍기] (02-ux.md).
export function GuideCard({ guide, question, onCapture }: { guide: string; question: string; onCapture: () => void }) {
  return (
    <View style={styles.card} accessibilityLabel="오늘의 가이드">
      <Text style={styles.header}>오늘의 가이드</Text>
      <Text style={styles.guide}>{guide}</Text>
      {!!question && <Text style={styles.question}>{question}</Text>}
      <View style={styles.button}>
        <Button label="지금 찍기" onPress={onCapture} />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  card: { backgroundColor: colors.primarySoft, borderRadius: 20, paddingTop: 13, paddingHorizontal: 17, paddingBottom: 17 },
  header: { fontFamily: fonts.bold, fontSize: 13, lineHeight: 18, color: colors.green800 },
  guide: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 19, color: colors.text, marginTop: 7 },
  question: { fontFamily: fonts.bold, fontSize: 16, lineHeight: 22, color: colors.green800, marginTop: 10 },
  button: { marginTop: 25 },
});
