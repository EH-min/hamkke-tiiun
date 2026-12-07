import { useRouter } from 'expo-router';
import { Pressable, StyleSheet, Text } from 'react-native';
import { colors, fonts } from '@/config/theme';
import { Chevron } from './Icon';

// 홈의 "다음 키트 추천받기 ›" 링크. 수확 후·수확 없이 끝낸 홈에서는 [새 재배 시작] 아래(Figma "S4 홈 · 수확 후 · 다음 키트 추천"),
// 재배 중 홈에서는 재배 카드 아래에 둔다(추천만 받을 수 있고 새 재배는 시작하지 못한다).
export function NextKitLink() {
  const router = useRouter();
  return (
    <Pressable onPress={() => router.push('/kit-recommendation')} accessibilityRole="link" accessibilityLabel="다음 키트 추천받기" style={styles.link}>
      <Text style={styles.text}>다음 키트 추천받기</Text>
      <Chevron size={16} />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  link: { minHeight: 44, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 2 },
  text: { fontFamily: fonts.semibold, fontSize: 13, lineHeight: 19, color: colors.green800 },
});
