import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { fonts } from '@/config/theme';
import { useAuth } from '@/hooks/useAuth';
import { signOut } from '@/services/auth';

// S4 홈 (02-ux.md). 지금은 데이터 연결 전의 빈 골격이다.
// TODO(docs): 재배 카드·오늘의 가이드·최근 기록·초안 도착 배지는 users/cultivations/records 구독(useUser, useCultivation) 연결 때 채운다.
export default function HomeScreen() {
  const { user } = useAuth();
  return (
    <SafeAreaView style={styles.safe} edges={['top']}>
      <ScrollView contentContainerStyle={styles.content}>
        <Text style={styles.title}>함께틔운</Text>

        {/* TODO(docs): 로그아웃은 S12 마이로 옮긴다. S1 로그인 확인용 임시 표시. 이메일·이름은 화면에 쓰지 않는다. */}
        <View style={styles.card} accessibilityLabel="로그인 상태">
          <Text style={styles.cardTitle}>로그인됨</Text>
          <Text style={styles.muted}>uid {user?.uid.slice(0, 6)}…</Text>
          <Pressable onPress={() => signOut()} accessibilityRole="button" accessibilityLabel="로그아웃">
            <Text style={styles.link}>로그아웃</Text>
          </Pressable>
        </View>

        <View style={styles.card} accessibilityLabel="재배 카드">
          <Text style={styles.cardTitle}>재배 카드</Text>
          <Text style={styles.muted}>진행 중인 재배가 없어요</Text>
        </View>

        <View style={styles.card} accessibilityLabel="오늘의 가이드">
          <Text style={styles.cardTitle}>오늘의 가이드</Text>
          <Text style={styles.muted}>재배를 시작하면 오늘 볼 것을 알려드려요</Text>
        </View>

        <View style={styles.card} accessibilityLabel="최근 기록">
          <Text style={styles.cardTitle}>최근 기록</Text>
          <Text style={styles.muted}>아직 기록이 없어요</Text>
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: '#f7faf5' },
  content: { padding: 20, gap: 16 },
  title: { fontFamily: fonts.bold, fontSize: 24, color: '#1f3a28' },
  card: {
    backgroundColor: '#ffffff',
    borderRadius: 16,
    padding: 16,
    gap: 6,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: '#d9e4d6',
  },
  cardTitle: { fontFamily: fonts.semibold, fontSize: 16, color: '#1f3a28' },
  link: { fontFamily: fonts.semibold, fontSize: 14, color: '#2f7d4f', paddingVertical: 6 },
  muted: { fontFamily: fonts.regular, fontSize: 14, color: '#5f6f63' },
});
