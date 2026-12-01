import { useRouter } from 'expo-router';
import { useEffect, useState } from 'react';
import { BackHandler, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { AppBar } from '@/components/AppBar';
import { Button } from '@/components/Button';
import { KitCard } from '@/components/KitCard';
import { MonthCalendar } from '@/components/MonthCalendar';
import { colors, fonts } from '@/config/theme';
import { ApiError, startCultivation } from '@/services/api';
import { signOut } from '@/services/auth';
import { useAuth } from '@/hooks/useAuth';
import { formatDate, todayKst } from '@/services/kst';
import { KITS } from '@/services/kits';
import { refreshUser } from '@/services/user';

// S3 재배 시작 (02-ux.md, 04-api.md): 씨앗 키트 선택 + 심은 날(기본 오늘) → POST /cultivations.
// 성공하면 서버가 users/{uid}.active_cultivation_id를 채우고, users 문서 구독이 그걸 보고 루트 레이아웃이 홈으로 보낸다.
// TODO(docs): 종류 안내("엽채류는 약 4주 뒤 수확해요")는 키트의 expected_days가 모두 null이라 아직 보여 주지 않는다.
// TODO(docs): 다음 재배 때도 이 화면을 쓴다(06-app.md). 그때는 제목이 "첫 재배"가 아니어야 하는지 기획 확인이 필요하다.
const SYNC_WAIT_MS = 6000;

function errorMessage(error: unknown): string {
  const code = error instanceof ApiError ? error.code : '';
  switch (code) {
    case 'ACTIVE_EXISTS':
      return '이미 진행 중인 재배가 있어요.';
    case 'INVALID_KIT':
      return '선택할 수 없는 키트예요. 다른 키트를 골라 주세요.';
    case 'USER_NOT_FOUND':
      return '사용자 정보를 찾을 수 없어요. 앱을 다시 시작해 주세요.';
    case 'UNAUTHENTICATED':
    case 'INVALID_TOKEN':
      return '로그인이 만료됐어요. 다시 로그인해 주세요.';
    case 'NETWORK':
      return '서버에 연결하지 못했어요. 인터넷 연결을 확인하고 다시 시도해 주세요.';
    case 'NOT_CONFIGURED':
      return '서버 주소가 비어 있어요. app/.env의 EXPO_PUBLIC_API_BASE_URL을 확인해 주세요.';
    default:
      return '재배를 시작하지 못했어요. 잠시 후 다시 시도해 주세요.';
  }
}

export default function StartScreen() {
  const router = useRouter();
  const today = todayKst();
  const [kitId, setKitId] = useState<string | null>(null);
  const [plantedAt, setPlantedAt] = useState(today);
  const [pickingDate, setPickingDate] = useState(false);
  const [draftDate, setDraftDate] = useState(today);
  const { user } = useAuth();
  const [saving, setSaving] = useState(false);
  const locked = saving; // 요청을 보낸 뒤에는 화면의 선택과 서버에 저장되는 값이 달라지지 않게 잠근다
  const [error, setError] = useState<{ message: string; needsLogin: boolean } | null>(null);
  // 재배는 만들어졌는데(201) 사용자 문서 구독이 아직 갱신되지 않은 상태
  const [created, setCreated] = useState(false);
  const [waitingSync, setWaitingSync] = useState(false);
  const [checking, setChecking] = useState(false);

  // 날짜 화면에서는 기기 뒤로 가기가 이 화면을 나가지 않고 키트 선택으로 돌아간다.
  useEffect(() => {
    if (!pickingDate) return;
    const sub = BackHandler.addEventListener('hardwareBackPress', () => {
      setPickingDate(false);
      return true;
    });
    return () => sub.remove();
  }, [pickingDate]);

  // 201 이후 화면은 users 문서 구독이 active_cultivation_id를 보고 넘긴다. 늦어지면 안내와 [다시 확인]을 보여 준다.
  useEffect(() => {
    if (!created) return;
    const timer = setTimeout(() => setWaitingSync(true), SYNC_WAIT_MS);
    return () => clearTimeout(timer);
  }, [created]);

  async function onRecheck() {
    if (!user || checking) return;
    setChecking(true);
    try {
      await refreshUser(user.uid);
    } catch {
      // 아직 연결이 안 되면 안내를 그대로 둔다. 다시 누를 수 있다.
    } finally {
      setChecking(false);
    }
  }

  async function onStart() {
    if (!kitId || saving) return;
    setSaving(true);
    setError(null);
    try {
      await startCultivation({ kit_id: kitId, planted_at: plantedAt });
      // 서버가 active_cultivation_id를 채우면 users 문서 구독이 화면을 넘긴다. 이 요청은 다시 보내지 않는다.
      setCreated(true);
    } catch (e) {
      // 로그에는 오류 코드만 남긴다 (AGENTS.md 7).
      if (__DEV__) console.warn('[start] failed', e instanceof ApiError ? `${e.status} ${e.code}` : 'unknown');
      const code = e instanceof ApiError ? e.code : '';
      setError({ message: errorMessage(e), needsLogin: code === 'UNAUTHENTICATED' || code === 'INVALID_TOKEN' });
      setSaving(false);
    }
  }

  if (pickingDate) {
    return (
      <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
        <AppBar title="심은 날" variant="detail" onBack={() => setPickingDate(false)} />
        <ScrollView contentContainerStyle={styles.content}>
          <View style={styles.intro}>
            <Text style={styles.title}>심은 날을 선택해요</Text>
            <Text style={styles.subtitle}>씨앗 키트를 심었던 날짜를 골라 주세요.</Text>
          </View>
          <View style={styles.calendar}>
            <MonthCalendar selected={draftDate} maxDate={today} onSelect={setDraftDate} />
          </View>
        </ScrollView>
        <View style={styles.footer}>
          <Button
            label="날짜 선택"
            onPress={() => {
              setPlantedAt(draftDate);
              setPickingDate(false);
            }}
          />
        </View>
      </SafeAreaView>
    );
  }

  return (
    <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
      {/* 첫 재배라면 돌아갈 화면이 없어 로그인(S1)으로 나가고(로그아웃), 홈에서 새 재배를 시작할 때는 이전 화면으로 돌아간다. */}
      <AppBar title="재배 시작" variant="detail" onBack={() => (router.canGoBack() ? router.back() : signOut())} />
      <ScrollView contentContainerStyle={styles.content}>
        <View style={styles.intro}>
          <Text style={styles.title}>첫 재배를 시작해요</Text>
          <Text style={styles.subtitle}>씨앗 키트와 심은 날을 선택해 주세요.</Text>
        </View>

        <Text style={styles.label}>씨앗 키트</Text>
        <View style={styles.kits} accessibilityRole="radiogroup">
          {KITS.map((kit) => (
            <KitCard
              key={kit.kit_id}
              kit={kit}
              selected={kitId === kit.kit_id}
              onPress={() => setKitId(kit.kit_id)}
              disabled={locked}
            />
          ))}
        </View>

        <Text style={[styles.label, styles.dateLabel]}>심은 날</Text>
        <Pressable
          onPress={() => {
            setDraftDate(plantedAt);
            setPickingDate(true);
          }}
          disabled={locked}
          accessibilityRole="button"
          accessibilityState={{ disabled: locked }}
          accessibilityLabel={`심은 날 ${formatDate(plantedAt)}, 눌러서 바꾸기`}
          style={styles.dateRow}
        >
          <Text style={styles.dateText}>{formatDate(plantedAt)}</Text>
          <Text style={styles.chevron}>›</Text>
        </Pressable>
      </ScrollView>

      <View style={styles.footer}>
        {created && waitingSync && (
          <Text style={styles.notice} accessibilityRole="alert" accessibilityLiveRegion="polite">
            재배를 만들었어요. 앱에 반영하는 중이에요. 연결이 불안정하면 잠시 뒤 다시 확인해 주세요.
          </Text>
        )}
        {error && (
          <Text style={styles.error} accessibilityRole="alert">
            {error.message}
          </Text>
        )}
        {error?.needsLogin && <Button label="다시 로그인" variant="secondary" onPress={() => signOut()} />}
        {created && waitingSync && (
          <Button label="다시 확인" variant="secondary" loading={checking} loadingLabel="확인 중…" onPress={onRecheck} />
        )}
        <Button label="재배 시작하기" loadingLabel="시작하는 중…" loading={saving} disabled={!kitId} onPress={onStart} />
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.bg },
  content: { paddingHorizontal: 24, paddingTop: 15, paddingBottom: 24 },
  intro: { gap: 8 },
  title: { fontFamily: fonts.bold, fontSize: 28, lineHeight: 38, color: colors.text },
  subtitle: { fontFamily: fonts.regular, fontSize: 15, lineHeight: 21, color: colors.textSub },
  label: { marginTop: 24, marginBottom: 5, fontFamily: fonts.semibold, fontSize: 15, lineHeight: 21, color: colors.text },
  dateLabel: { marginTop: 35 },
  kits: { gap: 12 },
  calendar: { marginTop: 28 },
  dateRow: {
    height: 56,
    borderRadius: 20,
    borderWidth: 1,
    borderColor: colors.line,
    backgroundColor: colors.raised,
    paddingLeft: 13,
    paddingRight: 17,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  dateText: { fontFamily: fonts.semibold, fontSize: 16, lineHeight: 22, color: colors.text },
  chevron: { fontFamily: fonts.semibold, fontSize: 22, lineHeight: 30, color: colors.green800 },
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
