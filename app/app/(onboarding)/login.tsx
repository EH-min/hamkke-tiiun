import { useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { signInWithGoogle } from '@/services/auth';
import { isFirebaseConfigured, missingConfigKeys } from '@/services/firebase';

// S1 로그인 (02-ux.md). 성공하면 루트 레이아웃이 로그인 상태를 보고 다음 화면으로 보낸다.
// TODO(docs): 시연용 이메일 로그인(D10)은 Google 로그인이 막혔을 때만 연다. 지금은 만들지 않는다.
export default function LoginScreen() {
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
      <View style={styles.hero}>
        <Text style={styles.title}>함께틔운</Text>
        <Text style={styles.tagline}>아이와 함께 키운 식물이 하루하루 일기가 돼요</Text>
      </View>

      <View style={styles.actions}>
        {!isFirebaseConfigured && (
          <Text style={[styles.notice, styles.error]} accessibilityRole="alert">
            Firebase 설정이 비어 있어요. app/.env에 {missingConfigKeys.join(', ')} 값을 넣고 다시 빌드해 주세요.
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
        <Pressable
          onPress={onPress}
          disabled={busy || !isFirebaseConfigured}
          accessibilityRole="button"
          accessibilityLabel="Google로 계속하기"
          accessibilityState={{ disabled: busy || !isFirebaseConfigured, busy }}
          style={({ pressed }) => [
            styles.button,
            (busy || !isFirebaseConfigured) && styles.buttonDisabled,
            pressed && styles.buttonPressed,
          ]}
        >
          {busy ? <ActivityIndicator color="#ffffff" /> : <Text style={styles.buttonText}>Google로 계속하기</Text>}
        </Pressable>
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: '#f7faf5', paddingHorizontal: 24 },
  hero: { flex: 1, justifyContent: 'center', gap: 12 },
  title: { fontSize: 36, fontWeight: '700', color: '#1f3a28' },
  tagline: { fontSize: 16, lineHeight: 24, color: '#5f6f63' },
  actions: { paddingBottom: 24, gap: 12 },
  notice: { fontSize: 14, lineHeight: 20, padding: 12, borderRadius: 12 },
  info: { backgroundColor: '#eaf2e6', color: '#1f3a28' },
  error: { backgroundColor: '#fdecea', color: '#8a1c13' },
  button: {
    minHeight: 52,
    borderRadius: 14,
    backgroundColor: '#2f7d4f',
    alignItems: 'center',
    justifyContent: 'center',
  },
  buttonDisabled: { backgroundColor: '#9db8a6' },
  buttonPressed: { opacity: 0.85 },
  buttonText: { fontSize: 16, fontWeight: '600', color: '#ffffff' },
});
