import { useRouter } from 'expo-router';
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
import { useUser } from '@/hooks/useUser';
import { toCallName } from '@/services/callName';
import { AGE_MAX, AGE_MIN, parseAge, updateChild } from '@/services/user';

// S12 아이 프로필 수정 (Figma "아이 프로필"): 부르는 이름과 나이를 고친다. 호칭 미리보기는 S2와 같다.
// 이름을 바꿔도 이미 저장한 기록과 앨범의 글은 바뀌지 않는다. 다음에 만드는 초안부터 새 호칭이 들어간다.
export default function ProfileEditScreen() {
  const router = useRouter();
  const { user } = useAuth();
  const { loading, user: profile } = useUser(user?.uid);
  if (loading || !profile) return <Frame onBack={() => router.back()}><Text style={styles.sub}>불러오는 중이에요.</Text></Frame>;
  // 저장된 값으로 시작한다. profile이 바뀔 때마다 입력이 덮이지 않도록 폼은 따로 두고 처음 값만 넘긴다.
  return <Form uid={user!.uid} initialName={profile.child_name ?? ''} initialAge={profile.child_age ? String(profile.child_age) : ''} onDone={() => router.back()} onBack={() => router.back()} />;
}

function Form({ uid, initialName, initialAge, onDone, onBack }: { uid: string; initialName: string; initialAge: string; onDone: () => void; onBack: () => void }) {
  const [start] = useState({ name: initialName, age: initialAge });
  const [name, setName] = useState(initialName);
  const [ageText, setAgeText] = useState(initialAge);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // 키보드가 올라오면 제목을 줄여 이름·나이 칸이 함께 보이게 한다(높은 키보드에서 나이 칸이 잘렸다).
  const typing = useKeyboardVisible();
  const ageInput = useRef<ComponentRef<typeof TextInput>>(null);
  // 저장 중에 사용자가 이미 뒤로 갔다면 응답이 와도 한 번 더 뒤로 가지 않는다
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const trimmed = name.trim();
  const age = parseAge(ageText);
  const ageError = ageText.length > 0 && age === null ? `${AGE_MIN}~${AGE_MAX}살 사이로 적어 주세요` : undefined;
  // 바뀐 값은 화면을 연 시점의 값과 비교한다. 실시간 프로필(initial*)은 다른 기기에서 고치면 바뀌어서, 그걸 기준으로 하면 내가 건드리지 않은 값을 이전 값으로 다시 저장하게 된다.
  const nameChanged = trimmed !== start.name.trim();
  const ageChanged = age !== parseAge(start.age); // 숫자로 비교한다("6"과 "06"은 같은 나이)
  const canSave = trimmed.length > 0 && age !== null && (nameChanged || ageChanged);

  async function save() {
    if (!canSave || age === null || saving) return;
    setSaving(true);
    setError(null);
    try {
      await updateChild(uid, { ...(nameChanged ? { childName: trimmed } : {}), ...(ageChanged ? { childAge: age } : {}) });
      if (mounted.current) onDone();
    } catch (e) {
      // 로그에는 오류 코드만 남긴다. 아이 이름은 남기지 않는다 (AGENTS.md 7).
      if (__DEV__) console.warn('[profile-edit] save failed', (e as { code?: unknown } | null)?.code);
      if (!mounted.current) return;
      setError((e as { code?: unknown } | null)?.code === 'unavailable' ? '인터넷 연결을 확인하고 다시 시도해 주세요.' : '프로필을 저장하지 못했어요. 다시 시도해 주세요.');
      setSaving(false);
    }
  }

  return (
    <Frame
      onBack={onBack}
      compact={typing}
      footer={
        <>
          {!!error && <Text style={styles.error}>{error}</Text>}
          <Button label="저장" loading={saving} loadingLabel="저장 중…" disabled={!canSave} onPress={save} />
        </>
      }
    >
      <Text style={[styles.title, typing && styles.titleTyping]}>아이를 어떻게 부를까요?</Text>
      <TextField label="부르는 이름" placeholder="예: 하윤" helper="실명 대신 애칭도 괜찮아요" value={name} onChangeText={setName} disabled={saving} autoCorrect={false} returnKeyType="next" onSubmitEditing={() => ageInput.current?.focus()} />
      <View style={styles.ageRow}>
        <View style={{ width: 160 }}>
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
          <Text style={styles.previewBody}>일기 초안에 이 호칭이 들어가요.</Text>
        </View>
      )}
    </Frame>
  );
}

function Frame({ children, footer, onBack, compact }: { children: React.ReactNode; footer?: React.ReactNode; onBack: () => void; compact?: boolean }) {
  return (
    <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
      <KeyboardAvoid>
        <AppBar title="아이 프로필" variant="detail" onBack={onBack} />
        <ScrollView contentContainerStyle={[styles.body, compact && styles.bodyTyping]} keyboardShouldPersistTaps="handled">
          {children}
        </ScrollView>
        {footer && <View style={styles.footer}>{footer}</View>}
      </KeyboardAvoid>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.raised },
  body: { paddingHorizontal: 24, paddingTop: 24, paddingBottom: 16, gap: 24 },
  bodyTyping: { paddingTop: 8, gap: 14 },
  title: { fontFamily: fonts.bold, fontSize: 28, lineHeight: 36, color: colors.text },
  titleTyping: { fontSize: 22, lineHeight: 29 },
  sub: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.textSub },
  ageRow: { flexDirection: 'row', alignItems: 'flex-start', gap: 10 },
  ageUnit: { fontFamily: fonts.semibold, fontSize: 16, lineHeight: 22, color: colors.text, marginTop: 41 },
  preview: { gap: 4, padding: 16, borderRadius: 11, backgroundColor: colors.surface },
  previewTitle: { fontFamily: fonts.bold, fontSize: 16, lineHeight: 23, color: colors.green800 },
  previewBody: { fontFamily: fonts.regular, fontSize: 13, lineHeight: 19, color: colors.textSub },
  footer: { paddingHorizontal: 24, paddingVertical: 10, gap: 8 },
  error: { fontFamily: fonts.regular, fontSize: 13, lineHeight: 19, color: colors.tomatoText },
});
