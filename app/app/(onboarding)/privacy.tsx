import { useRouter } from 'expo-router';
import { ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { AppBar } from '@/components/AppBar';
import { Button } from '@/components/Button';
import { colors, fonts } from '@/config/theme';

// 개인정보 처리방침 (S1-1에서 링크, 09-privacy.md). 문구는 Figma 초안이다.
// TODO(docs): 국외 이전·데이터 학습 정책은 확인이 끝나면 이 문구에 반영한다 (09-privacy.md "확인 필요").
const SECTIONS = [
  { title: '사진과 일기 기록', body: '올린 사진은 AI로 분석해 일기 초안을 만드는 데 사용해요. 사진과 기록은 내 계정에서 볼 수 있어요.' },
  { title: '업로드와 공유', body: '사진은 크기를 줄이고 위치 등 사진 정보를 지운 뒤 올려요. 공유할 때는 선택한 화면을 이미지로 내보내요.' },
  { title: '삭제', body: '기록을 삭제하면 사진도 지워져요. 계정을 삭제하면 계정과 함께 저장된 사진, 기록, 재배, 앨범도 삭제돼요.' },
];

export default function PrivacyScreen() {
  const router = useRouter();
  return (
    <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
      <AppBar title="개인정보 처리방침" variant="detail" onBack={() => router.back()} />
      <ScrollView contentContainerStyle={styles.content}>
        <Text style={styles.title}>사진과 기록의 이용 안내</Text>
        <View style={styles.sections}>
          {SECTIONS.map((s) => (
            <View key={s.title} style={styles.section}>
              <Text style={styles.sectionTitle}>{s.title}</Text>
              <Text style={styles.sectionBody}>{s.body}</Text>
            </View>
          ))}
        </View>
      </ScrollView>
      <View style={styles.footer}>
        <Button label="돌아가기" variant="secondary" onPress={() => router.back()} />
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.raised },
  content: { paddingHorizontal: 24, paddingTop: 16, paddingBottom: 16 },
  title: { fontFamily: fonts.bold, fontSize: 28, lineHeight: 34, color: colors.text },
  sections: { marginTop: 24, gap: 24 },
  section: { gap: 7, paddingBottom: 14 },
  sectionTitle: { fontFamily: fonts.bold, fontSize: 17, lineHeight: 25, color: colors.text },
  sectionBody: { fontFamily: fonts.regular, fontSize: 15, lineHeight: 22, color: colors.textSub },
  footer: { paddingHorizontal: 24, paddingTop: 10, paddingBottom: 10 },
});
