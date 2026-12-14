import { careMock } from '@/services/careApi';
import { useState } from 'react';
import { ActivityIndicator, Image, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Button } from '@/components/Button';
import { BottomSheet, SheetTitle } from '@/components/RecordParts';
import { colors, fonts, type } from '@/config/theme';
import { setAccountNotice, useAccountNotice } from '@/services/accountNotice';
import { signInWithGoogle } from '@/services/auth';
import { isFirebaseConfigured } from '@/services/firebase';

// S1 로그인 (02-ux.md). 성공하면 루트 레이아웃이 로그인 상태를 보고 다음 화면으로 보낸다.
// TODO(docs): 시연용 이메일 로그인(D10)은 Google 로그인이 막혔을 때만 연다. 지금은 만들지 않는다.
function LoginScreen() {
  const accountNotice = useAccountNotice();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ kind: 'info' | 'error'; text: string } | null>(null);

  async function onPress() {
    if (busy) return;
    setBusy(true);
    setNotice(null);
    const result = await signInWithGoogle();
    setBusy(false);
    if (result.status === 'cancelled') {
      setNotice({ kind: 'info', text: '로그인을 취소했어요. 준비되면 다시 눌러 주세요.' });
    } else if (result.status === 'error') {
      setNotice({ kind: 'error', text: result.message });
    }
    // success: onAuthStateChanged가 화면을 바꾼다.
  }

  return (
    <SafeAreaView style={styles.safe}>
      <ScrollView contentContainerStyle={styles.content} bounces={false}>
        <View style={styles.hero}>
          <View style={styles.brand}>
            <View style={styles.symbol}>
              <Image source={require('../../assets/images/hamkke-android-icon-512.png')} style={styles.logo} accessible={false} accessibilityIgnoresInvertColors />
            </View>
            <Text style={styles.name}>함께틔운</Text>
          </View>
          <Text style={styles.slogan}>{'아이와 함께 키운 식물이\n하루하루 일기가 돼요'}</Text>
        </View>

        <View style={styles.actions}>
          {!isFirebaseConfigured && (
            <Text style={[styles.notice, styles.error]} accessibilityRole="alert">
              로그인 설정을 불러오지 못했어요. 앱 설정을 확인해 주세요.
            </Text>
          )}
          {notice && (
            <Text
              style={[styles.notice, notice.kind === 'error' ? styles.error : styles.info]}
              accessibilityRole="alert"
              accessibilityLiveRegion="polite"
            >
              {notice.text}
            </Text>
          )}
          {/* Figma: 흰 알약 버튼 + Google 공식 G. 공통 버튼(주·보조·삭제)에 없는 모양이라 여기서만 그린다. */}
          <Pressable
            onPress={onPress}
            disabled={busy || !isFirebaseConfigured}
            accessibilityRole="button"
            accessibilityLabel="Google로 계속하기"
            accessibilityState={{ disabled: busy || !isFirebaseConfigured, busy }}
            style={({ pressed }) => [styles.google, (pressed || busy || !isFirebaseConfigured) && { backgroundColor: colors.surface }]}
          >
            {busy ? (
              <ActivityIndicator size="small" color={colors.text} />
            ) : (
              <Image source={require('../../assets/images/google-g.png')} style={styles.g} accessibilityIgnoresInvertColors />
            )}
            <Text style={[type.buttonLabel, { color: colors.text, flexShrink: 1, textAlign: 'center' }]}>{busy ? '로그인 중…' : 'Google로 계속하기'}</Text>
          </Pressable>
        </View>
      </ScrollView>
      {/* 계정 삭제를 요청한 직후에는 로그아웃된 이 화면에서 접수 안내를 보여 준다 (S12 계정 삭제 요청 접수) */}
      <BottomSheet visible={accountNotice === 'deletion-requested'} onClose={() => {}} bottom={24}>
        <SheetTitle title="삭제 요청을 받았어요" />
        <Text style={{ fontFamily: fonts.regular, fontSize: 14, lineHeight: 21, color: colors.textSub }}>계정과 함께 저장된 기록의 삭제를 진행해요.</Text>
        <Button label="확인" onPress={() => setAccountNotice(null)} />
      </BottomSheet>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.raised },
  content: { flexGrow: 1, paddingHorizontal: 24, paddingTop: 24 },
  hero: { flex: 1, justifyContent: 'center', alignItems: 'center', gap: 12 },
  brand: { alignItems: 'center', gap: 14 },
  symbol: { width: 134, height: 88, alignItems: 'center', justifyContent: 'center', overflow: 'hidden' },
  logo: { width: 176, height: 176 },
  name: { fontFamily: fonts.bold, fontSize: 32, lineHeight: 40, color: colors.green800 },
  slogan: { fontFamily: fonts.regular, fontSize: 16, lineHeight: 24, color: colors.textSub, textAlign: 'center' },
  actions: { paddingTop: 18, paddingBottom: 24, gap: 12 },
  google: {
    minHeight: 52, paddingVertical: 12, paddingHorizontal: 12,
    borderRadius: 26,
    borderWidth: 1,
    borderColor: colors.gray300,
    backgroundColor: colors.raised,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 11,
  },
  g: { width: 20, height: 20 },
  notice: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, padding: 12, borderRadius: 12 },
  info: { backgroundColor: colors.surface, color: colors.text },
  error: { backgroundColor: colors.surface, color: colors.tomatoText, borderWidth: 1, borderColor: colors.tomatoDot },
});

// eslint-disable-next-line @typescript-eslint/no-require-imports -- 개발 미리보기에서만 로드
export default __DEV__ && careMock ? require('@/components/CarePreview').CarePreview : LoginScreen;
