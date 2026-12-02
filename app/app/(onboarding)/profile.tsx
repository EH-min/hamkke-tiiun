import { useEffect, useState } from 'react';
import { ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { AppBar } from '@/components/AppBar';
import { Button } from '@/components/Button';
import { Icon } from '@/components/Icon';
import { TextField } from '@/components/TextField';
import { colors, fonts } from '@/config/theme';
import { useAuth } from '@/hooks/useAuth';
import { signOut } from '@/services/auth';
import { toCallName } from '@/services/callName';
import { saveProfile } from '@/services/user';
import type { UserDoc } from '@/types/user';

// S2 아이 프로필 (02-ux.md, 06-app.md): 부르는 이름(애칭 가능) + 나이 숫자 입력(1~13살), 호칭 미리보기.
// TODO(docs): 저장 뒤에는 S3 재배 시작으로 가야 한다. S3를 만들면 루트 레이아웃에 분기를 추가한다.
const AGE_MIN = 1;
const AGE_MAX = 13;

// 숫자만 남긴 입력값을 나이로 바꾼다. 비었거나 범위 밖이면 null (01-decisions.md "아이 나이").
function parseAge(text: string): number | null {
  if (!/^[0-9]{1,2}$/.test(text)) return null;
  const n = Number(text);
  return n >= AGE_MIN && n <= AGE_MAX ? n : null;
}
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
      {/* 동의는 되돌릴 수 없어서 뒤로 가기는 로그인(S1)으로 나가는 것(로그아웃)으로 둔다. */}
      <AppBar title="아이 프로필" variant="detail" onBack={() => signOut()} />
      <ScrollView contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
        <View style={styles.intro}>
          <Text style={styles.title}>아이를 어떻게 부를까요?</Text>
          <Text style={styles.subtitle}>일기에서 사용할 이름과 나이를 알려 주세요.</Text>
        </View>

        <View style={styles.field}>
          <TextField
            label="부르는 이름"
            placeholder="예: 하윤"
            helper="실명 대신 애칭도 괜찮아요"
            value={name}
            onChangeText={setName}
            disabled={saving}
            autoCorrect={false}
            returnKeyType="done"
          />
        </View>

        <View style={styles.ageBlock}>
          <View style={styles.ageRow}>
            <View style={styles.ageInput}>
              <TextField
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
        </View>

        {trimmed.length > 0 && (
          <View style={styles.preview}>
            <Icon name="sprout" size={32} />
            <View style={styles.previewText}>
              <Text style={styles.previewTitle}>{toCallName(trimmed)}로 부를게요</Text>
              <Text style={styles.previewBody}>일기에 이 호칭으로 적혀요.</Text>
            </View>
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
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.bg },
  content: { paddingHorizontal: 24, paddingTop: 15, paddingBottom: 16 },
  intro: { gap: 8 },
  title: { fontFamily: fonts.bold, fontSize: 28, lineHeight: 38, color: colors.text },
  subtitle: { fontFamily: fonts.regular, fontSize: 15, lineHeight: 21, color: colors.textSub },
  field: { marginTop: 32 },
  ageBlock: { marginTop: 28 },
  ageRow: { flexDirection: 'row', alignItems: 'flex-start', gap: 10 },
  ageInput: { width: 160 },
  ageUnit: { fontFamily: fonts.semibold, fontSize: 16, lineHeight: 22, color: colors.text, marginTop: 41 }, // 라벨 20 + 간격 6 + (입력칸 52 - 글자 22) / 2
  preview: {
    marginTop: 34,
    minHeight: 82,
    borderRadius: 20,
    backgroundColor: colors.primarySoft,
    paddingVertical: 17,
    paddingLeft: 13,
    paddingRight: 12,
    flexDirection: 'row',
    gap: 11,
    alignItems: 'flex-start',
  },
  previewText: { flex: 1, paddingTop: 0, gap: 4 },
  previewTitle: { fontFamily: fonts.bold, fontSize: 16, lineHeight: 22, color: colors.green800 },
  previewBody: { fontFamily: fonts.regular, fontSize: 13, lineHeight: 18, color: colors.textSub },
  footer: { paddingHorizontal: 24, paddingBottom: 16, gap: 14 },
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
