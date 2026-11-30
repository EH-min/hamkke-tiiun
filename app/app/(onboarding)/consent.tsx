import { useRouter } from 'expo-router';
import { useState } from 'react';
import { ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { AgreeRow } from '@/components/AgreeRow';
import { AppBar } from '@/components/AppBar';
import { Button } from '@/components/Button';
import { Icon } from '@/components/Icon';
import { colors, fonts } from '@/config/theme';
import { useAuth } from '@/hooks/useAuth';
import { signOut } from '@/services/auth';
import { saveConsent } from '@/services/user';

// S1-1 보호자 동의 (02-ux.md, 09-privacy.md). 문구는 09-privacy.md "동의 화면 문구"와 같다.
// TODO(docs): Gemini 리전이 서울이 아니면 국외 이전 안내 한 줄을 추가한다 (리전 확정 전, 07-infra.md).
// TODO(docs): 4번 문구는 데이터 학습 정책 확인 뒤 확정 문구로 바꾼다 (01-decisions.md D11).
const ITEMS = [
  { title: 'AI 일기 초안', body: '사진은 AI가 분석해 일기 초안을 만들 때 쓰여요' },
  { title: '내 계정에 저장', body: '사진과 기록은 내 계정에만 저장돼요' },
  { title: '언제든 삭제', body: '언제든 사진과 기록을 지울 수 있어요' },
  { title: 'AI 학습 설정', body: 'AI 학습에 쓰지 않도록 설정해요' },
];

function saveErrorMessage(error: unknown): string {
  const code = (error as { code?: unknown } | null)?.code;
  if (code === 'permission-denied') return '저장할 권한이 없어요. Firestore 보안 규칙이 배포됐는지 확인해 주세요.';
  if (code === 'unavailable') return '인터넷 연결을 확인하고 다시 시도해 주세요.';
  return '동의를 저장하지 못했어요. 다시 시도해 주세요.';
}

export default function ConsentScreen() {
  const router = useRouter();
  const { user } = useAuth();
  const [checked, setChecked] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onContinue() {
    if (!user || !checked || saving) return;
    setSaving(true);
    setError(null);
    try {
      await saveConsent(user.uid);
      // users 문서 구독이 consent_at을 보고 루트 레이아웃이 다음 화면으로 보낸다.
    } catch (e) {
      // 로그에는 오류 코드만 남긴다 (AGENTS.md 7).
      if (__DEV__) console.warn('[consent] save failed', (e as { code?: unknown } | null)?.code);
      setError(saveErrorMessage(e));
      setSaving(false);
    }
  }

  return (
    <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
      {/* 뒤로 가기는 Figma대로 로그인(S1)으로 돌아간다. 로그인 상태에서는 로그아웃이 곧 S1이다. */}
      <AppBar title="보호자 동의" variant="detail" onBack={() => signOut()} />
      <ScrollView contentContainerStyle={styles.content}>
        <Text style={styles.title}>보호자 동의가 필요해요</Text>

        <View style={styles.card}>
          {ITEMS.map((item, i) => (
            <View key={item.title}>
              {i > 0 && <View style={styles.divider} />}
              <View style={styles.item}>
                <View style={styles.bullet}>
                  <Icon name="bullet" size={7} />
                </View>
                <Text style={styles.itemTitle}>{item.title}</Text>
                <Text style={styles.itemBody}>{item.body}</Text>
              </View>
            </View>
          ))}
        </View>

        <Text style={styles.link} accessibilityRole="link" onPress={() => router.push('/privacy')}>
          개인정보 처리방침 보기 ›
        </Text>
      </ScrollView>

      <View style={styles.footer}>
        <AgreeRow checked={checked} onToggle={() => setChecked((v) => !v)} label={'위 내용을 확인했고,\n보호자로서 동의해요'} />
        {error && (
          <Text style={styles.error} accessibilityRole="alert">
            {error}
          </Text>
        )}
        <Button label="동의하고 계속" loadingLabel="저장 중…" loading={saving} disabled={!checked} onPress={onContinue} />
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.bg },
  content: { paddingHorizontal: 24, paddingTop: 16, paddingBottom: 8 },
  title: { fontFamily: fonts.bold, fontSize: 27, lineHeight: 37, color: colors.text },
  card: {
    marginTop: 23,
    backgroundColor: colors.raised,
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: 20,
    paddingVertical: 2,
  },
  item: { paddingTop: 14, paddingBottom: 16, paddingLeft: 32, paddingRight: 16, gap: 3 },
  bullet: { position: 'absolute', left: 15, top: 21 },
  itemTitle: { fontFamily: fonts.bold, fontSize: 15, lineHeight: 21, color: colors.text },
  itemBody: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 19, color: colors.textSub },
  divider: { height: 1, marginHorizontal: 16, backgroundColor: colors.line },
  link: {
    marginTop: 12,
    paddingVertical: 8,
    fontFamily: fonts.semibold,
    fontSize: 14,
    lineHeight: 19,
    color: colors.green800,
  },
  footer: { paddingHorizontal: 24, paddingTop: 8, paddingBottom: 16, gap: 14 },
  error: { fontFamily: fonts.regular, fontSize: 13, lineHeight: 19, color: colors.tomatoText },
});
