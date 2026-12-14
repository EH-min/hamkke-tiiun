import { useEffect, useRef, useState, type ComponentRef } from 'react';
import { ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { AppBar } from '@/components/AppBar';
import { Button } from '@/components/Button';
import { KeyboardAvoid } from '@/components/KeyboardAvoid';
import { TextField } from '@/components/TextField';
import { colors, fonts } from '@/config/theme';
import { useAuth } from '@/hooks/useAuth';
import { useKeyboardVisible } from '@/hooks/useKeyboardVisible';
import { signOut } from '@/services/auth';
import { toCallName } from '@/services/callName';
import { AGE_MAX, AGE_MIN, parseAge, saveProfile } from '@/services/user';
import type { UserDoc } from '@/types/user';

// S2 아이 프로필 (02-ux.md, 06-app.md): 부르는 이름(애칭 가능) + 나이 숫자 입력(1~13살), 호칭 미리보기.
// TODO(docs): 저장 뒤에는 S3 재배 시작으로 가야 한다. S3를 만들면 루트 레이아웃에 분기를 추가한다.
const SLOW_SAVE_MS = 6000;

function saveErrorMessage(error: unknown): string {
  const code = (error as { code?: unknown } | null)?.code;
  if (code === 'permission-denied') return '저장할 권한이 없어요. Firestore 보안 규칙이 배포됐는지 확인해 주세요.';
  if (code === 'unavailable') return '인터넷 연결을 확인하고 다시 시도해 주세요.';
  return '프로필을 저장하지 못했어요. 다시 시도해 주세요.';
}

export default function ProfileScreen() {
  const { user } = useAuth();
  const [name, setName] = useState('');
  const [ageText, setAgeText] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [slow, setSlow] = useState(false);
  // 키보드가 올라오면 위쪽 안내를 줄여 이름·나이 칸이 함께 보이게 한다(높은 키보드에서 나이 칸이 잘렸다).
  const typing = useKeyboardVisible();
  const ageInput = useRef<ComponentRef<typeof TextInput>>(null);

  // Firestore updateDoc는 연결이 끊기면 실패하지 않고 서버 응답을 기다린다. 저장이 길어지면 안내를 보여 준다.
  // 대기 중인 쓰기는 연결이 돌아오면 반영될 수 있어서 saving은 유지하고(중복 제출 차단) 서버가 받아 준 뒤에만 이동한다.
  useEffect(() => {
    if (!saving) return;
    const timer = setTimeout(() => setSlow(true), SLOW_SAVE_MS);
    return () => {
      clearTimeout(timer);
      setSlow(false);
    };
  }, [saving]);

  const trimmed = name.trim();
  const age: UserDoc['child_age'] | null = parseAge(ageText);
  const ageError = ageText.length > 0 && age === null ? `${AGE_MIN}~${AGE_MAX}살 사이로 적어 주세요` : undefined;
  const canSubmit = trimmed.length > 0 && age !== null;

  async function onNext() {
    if (!user || !canSubmit || age === null || saving) return;
    setSaving(true);
    setError(null);
    try {
      await saveProfile(user.uid, { childName: trimmed, childAge: age });
      // users 문서 구독이 child_name을 보고 루트 레이아웃이 다음 화면으로 보낸다.
    } catch (e) {
      // 로그에는 오류 코드만 남긴다. 아이 이름은 남기지 않는다 (AGENTS.md 7).
      if (__DEV__) console.warn('[profile] save failed', (e as { code?: unknown } | null)?.code);
      setError(saveErrorMessage(e));
      setSaving(false);
    }
  }

  return (
    <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
      <KeyboardAvoid>
        {/* 동의는 되돌릴 수 없어서 뒤로 가기는 로그인(S1)으로 나가는 것(로그아웃)으로 둔다. */}
        <AppBar variant="detail" step={2} onBack={() => signOut()} />
        <ScrollView contentContainerStyle={[styles.content, typing && styles.contentTyping]} keyboardShouldPersistTaps="handled">
          <View style={styles.intro}>
            <Text style={[styles.title, typing && styles.titleTyping]}>아이를 어떻게 부를까요?</Text>
            {!typing && <Text style={styles.subtitle}>일기에서 사용할 이름과 나이를 알려 주세요.</Text>}
          </View>

          <TextField
            label="부르는 이름"
            placeholder="예: 하윤"
            helper="실명 대신 애칭도 괜찮아요"
            value={name}
            onChangeText={setName}
            disabled={saving}
            autoCorrect={false}
            returnKeyType="next"
            onSubmitEditing={() => ageInput.current?.focus()}
          />

          <View style={styles.ageRow}>
            <View style={styles.ageInput}>
              <TextField
                inputRef={ageInput}
                label="나이"
                placeholder="예: 6"
                value={ageText}
                onChangeText={(t) => setAgeText(t.replace(/[^0-9]/g, '').slice(0, 2))}
                error={ageError}
                disabled={saving}
                keyboardType="number-pad"
                maxLength={2}
                returnKeyType="done"
                accessibilityHint="1부터 13 사이의 숫자로 적어 주세요"
              />
            </View>
            <Text style={styles.ageUnit}>살</Text>
          </View>

          {trimmed.length > 0 && (
            <View style={styles.preview}>
              <Text style={styles.previewTitle}>{toCallName(trimmed)}로 부를게요</Text>
              <Text style={styles.previewBody}>일기에 이 호칭으로 적혀요.</Text>
            </View>
          )}
        </ScrollView>

        <View style={styles.footer}>
          {saving && slow && (
            <Text style={styles.notice} accessibilityRole="alert" accessibilityLiveRegion="polite">
              연결되면 저장을 계속해요. 인터넷 연결을 확인해 주세요.
            </Text>
          )}
          {error && (
            <Text style={styles.error} accessibilityRole="alert">
              {error}
            </Text>
          )}
          <Button label="다음" loadingLabel="저장 중…" loading={saving} disabled={!canSubmit} onPress={onNext} />
        </View>
      </KeyboardAvoid>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.raised },
  content: { paddingHorizontal: 24, paddingTop: 24, paddingBottom: 16, gap: 26 },
  contentTyping: { paddingTop: 8, gap: 16 },
  intro: { gap: 9 },
  title: { fontFamily: fonts.bold, fontSize: 24, lineHeight: 32, color: colors.text },
  titleTyping: { fontSize: 20, lineHeight: 28 },
  subtitle: { fontFamily: fonts.regular, fontSize: 15, lineHeight: 22, color: colors.textSub },
  ageRow: { flexDirection: 'row', alignItems: 'flex-start', gap: 10 },
  ageInput: { width: 160 },
  ageUnit: { fontFamily: fonts.semibold, fontSize: 16, lineHeight: 22, color: colors.text, marginTop: 41 }, // 라벨 20 + 간격 6 + (입력칸 52 - 글자 22) / 2
  preview: { gap: 6, paddingTop: 10, paddingBottom: 8 },
  previewTitle: { fontFamily: fonts.bold, fontSize: 17, lineHeight: 25, color: colors.text },
  previewBody: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.textSub },
  footer: { paddingHorizontal: 24, paddingTop: 10, paddingBottom: 10, gap: 14 },
  notice: {
    fontFamily: fonts.regular,
    fontSize: 13,
    lineHeight: 19,
    padding: 12,
    borderRadius: 12,
    backgroundColor: colors.surface,
    color: colors.text,
  },
  error: { fontFamily: fonts.regular, fontSize: 13, lineHeight: 19, color: colors.tomatoText },
});
