import { useCanGoBack, useLocalSearchParams, useRouter } from 'expo-router';
import { useEffect, useState } from 'react';
import { BackHandler, Image, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { AppBar } from '@/components/AppBar';
import { Button } from '@/components/Button';
import { Chip } from '@/components/Chip';
import { DeleteAccountSheet } from '@/components/DeleteAccountSheet';
import { KitCard } from '@/components/KitCard';
import { MonthCalendar } from '@/components/MonthCalendar';
import { KeyboardAvoid } from '@/components/KeyboardAvoid';
import { TextField } from '@/components/TextField';
import { colors, fonts } from '@/config/theme';
import { ApiError, startCultivation } from '@/services/api';
import { signOut } from '@/services/auth';
import { useAuth } from '@/hooks/useAuth';
import { useRefreshUser } from '@/hooks/useUser';
import { formatMonthDay, parseDate, todayKst, toDateString } from '@/services/kst';
import { KIT_GROUPS, KITS, kitImage, type KitGroup } from '@/services/kits';

// S3 재배 시작 (02-ux.md, 04-api.md, Figma 재배 시작): ① 씨앗 키트 고르기(종류 칩 + 사진 카드) → ② 심은 날(달력, 기본 오늘) → POST /cultivations.
// 성공하면 서버가 users/{uid}.active_cultivation_id를 채우고, users 문서 구독이 그걸 보고 루트 레이아웃이 홈으로 보낸다.
// TODO(docs): 수확 시기 안내는 키트의 expected_days가 모두 null이라 엽채류 문구("약 4주 뒤")만 종류로 보여 준다. 다른 종류 문구는 기획 확인 뒤 추가한다.
// TODO(docs): 새 시안의 "날짜 직접 입력" 화면과 02-ux.md S3 날짜 선택 설명을 맞춘다.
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
  const canGoBack = useCanGoBack();
  const today = todayKst();
  // 다음 키트 추천에서 [이 키트 선택]으로 오면 그 키트가 이미 골라진 채 심은 날 단계로 바로 간다 (Figma "S3 심은 날 · 추천 키트 선택됨").
  const { kit: kitParam } = useLocalSearchParams<{ kit?: string }>();
  const presetKit = KITS.some((k) => k.kit_id === kitParam) ? (kitParam ?? null) : null;
  const [kitId, setKitId] = useState<string | null>(presetKit); // Figma: 아무것도 고르지 않은 채 시작하고, 고르면 [다음]이 켜진다
  const [group, setGroup] = useState<KitGroup | 'all'>('all');
  const [plantedAt, setPlantedAt] = useState(today);
  const [mode, setMode] = useState<'kit' | 'calendar' | 'manual'>(presetKit ? 'calendar' : 'kit');
  const [ymd, setYmd] = useState({ y: '', m: '', d: '' });
  const refreshUser = useRefreshUser();
  const { user } = useAuth();
  const [deleting, setDeleting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<{ message: string; needsLogin: boolean } | null>(null);
  // 재배는 만들어졌는데(201) 사용자 문서 구독이 아직 갱신되지 않은 상태
  const [created, setCreated] = useState(false);
  const [waitingSync, setWaitingSync] = useState(false);
  const [checking, setChecking] = useState(false);
  // 요청을 보낸 뒤부터 홈으로 넘어갈 때까지는 화면의 선택(키트·날짜·뒤로 가기)과 서버에 저장되는 값이 달라지지 않게 잠근다. 저장이 실패하면 풀린다.
  const locked = saving || created;

  // 날짜 화면에서는 기기 뒤로 가기가 이 화면을 나가지 않고 한 단계 앞으로(직접 입력 → 달력 → 키트 선택) 돌아간다.
  useEffect(() => {
    if (mode === 'kit') return;
    const sub = BackHandler.addEventListener('hardwareBackPress', () => {
      if (!locked) setMode(mode === 'manual' ? 'calendar' : 'kit');
      return true; // 잠긴 동안에도 이 화면을 나가지 않는다
    });
    return () => sub.remove();
  }, [mode, locked]);

  // 201 이후 화면은 users 문서 구독이 active_cultivation_id를 보고 넘긴다. 늦어지면 안내와 [다시 확인]을 보여 준다.
  useEffect(() => {
    if (!created) return;
    const timer = setTimeout(() => setWaitingSync(true), SYNC_WAIT_MS);
    return () => clearTimeout(timer);
  }, [created]);

  async function onRecheck() {
    if (checking) return;
    setChecking(true);
    try {
      await refreshUser(); // 읽어 온 문서가 사용자 상태에 반영되면 루트 레이아웃이 홈으로 보낸다.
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

  const kit = KITS.find((k) => k.kit_id === kitId);

  if (mode === 'calendar') {
    const photo = kit && kitImage(kit.kit_id);
    return (
      <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
        <AppBar title="심은 날" variant="detail" onBack={() => !locked && setMode('kit')} />
        <ScrollView contentContainerStyle={[styles.content, { gap: 14 }]}>
          <View style={styles.intro}>
            <Text style={styles.titleSmall}>언제 심었나요?</Text>
            <Text style={styles.subtitle}>오늘이나 이전 날짜를 선택해 주세요.</Text>
          </View>
          {kit && (
            <View style={styles.pickedKit} accessibilityLabel={`선택한 키트 ${kit.plant_name}`}>
              {photo && <Image source={photo} resizeMode="contain" style={{ width: 40, height: 40 }} />}
              <View style={{ flex: 1 }}>
                <Text style={styles.pickedLabel}>선택한 키트</Text>
                <Text style={styles.pickedName}>{kit.plant_name}</Text>
              </View>
              <Pressable onPress={() => setMode('kit')} disabled={locked} accessibilityRole="button" accessibilityState={{ disabled: locked }} style={styles.changeKit}>
                <Text style={styles.manualLabel}>키트 바꾸기 ›</Text>
              </Pressable>
            </View>
          )}
          <View pointerEvents={locked ? 'none' : 'auto'} importantForAccessibility={locked ? 'no-hide-descendants' : 'auto'} style={locked && { opacity: 0.6 }}>
            <MonthCalendar
              selected={plantedAt}
              maxDate={today}
              onSelect={(d) => {
                if (!locked) setPlantedAt(d); // 접근성 입력(TalkBack)으로 들어오는 선택도 잠금 중에는 무시한다
              }}
            />
          </View>
          <View style={styles.dateFoot}>
            <Text style={styles.todayText}>{`오늘 · ${formatMonthDay(today)}`}</Text>
            <Pressable
              onPress={() => {
                const p = parseDate(plantedAt);
                setYmd({ y: String(p.year), m: String(p.month), d: String(p.day) });
                setMode('manual');
              }}
              disabled={locked}
              accessibilityRole="button"
              style={styles.manualLink}
            >
              <Text style={styles.manualLabel}>날짜 직접 입력 ›</Text>
            </Pressable>
          </View>
          {kit?.plant_type === 'leafy' && <Text style={styles.helper}>엽채류는 약 4주 뒤 수확해요.</Text>}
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
            <>
              <Button label="다시 확인" variant="secondary" loading={checking} loadingLabel="확인 중…" onPress={onRecheck} />
              {/* 앱 반영이 계속 실패해도 이 화면에 갇히지 않게 한다. 재배는 이미 만들어졌고 선택(키트·날짜)은 잠긴 채로 둔다.
                  돌아갈 화면이 있으면 이전 화면으로, 첫 가입이면 로그인(S1)으로 나간다(로그아웃). */}
              <Button label={canGoBack ? '나가기' : '로그인 화면으로'} variant="secondary" onPress={() => (router.canGoBack() ? router.back() : signOut())} />
            </>
          )}
          <Button label="재배 시작하기" loadingLabel="시작하는 중…" loading={saving} disabled={!kitId} onPress={onStart} />
        </View>
      </SafeAreaView>
    );
  }

  if (mode === 'manual') {
    const [y, m, d] = [Number(ymd.y), Number(ymd.m), Number(ymd.d)];
    const date = toDateString(y, m, d);
    // Date.UTC는 13월·0월·2월 30일을 다음 달·해로 넘기므로, 변환한 연·월·일이 입력과 모두 같아야 한다. 오늘 이후도 고를 수 없다.
    const dt = new Date(Date.UTC(y, m - 1, d));
    const complete = ymd.y.length === 4 && ymd.m.length > 0 && ymd.d.length > 0;
    const valid =
      complete && dt.getUTCFullYear() === y && dt.getUTCMonth() + 1 === m && dt.getUTCDate() === d && date <= today;
    const field = (label: string, key: 'y' | 'm' | 'd', max: number) => (
      <View style={{ flex: 1 }}>
        <TextField
          label={label}
          value={ymd[key]}
          onChangeText={(t) => setYmd((v) => ({ ...v, [key]: t.replace(/[^0-9]/g, '').slice(0, max) }))}
          keyboardType="number-pad"
          maxLength={max}
        />
      </View>
    );
    return (
      <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
        <KeyboardAvoid>
          <AppBar title="심은 날" variant="detail" onBack={() => setMode('calendar')} />
          <ScrollView contentContainerStyle={[styles.content, { gap: 14 }]} keyboardShouldPersistTaps="handled">
            <Text style={styles.titleSmall}>심은 날을 직접 입력해요</Text>
            <Text style={styles.subtitle}>연도, 월, 일을 숫자로 입력해 주세요.</Text>
            <View style={styles.ymd}>
              {field('연도', 'y', 4)}
              {field('월', 'm', 2)}
              {field('일', 'd', 2)}
            </View>
            {complete && !valid && (
              <Text style={styles.error} accessibilityRole="alert">
                오늘까지의 날짜를 입력해 주세요.
              </Text>
            )}
          </ScrollView>
          <View style={styles.footer}>
            <Button
              label="입력한 날짜로 선택"
              disabled={!valid}
              onPress={() => {
                setPlantedAt(date);
                setMode('calendar');
              }}
            />
          </View>
        </KeyboardAvoid>
      </SafeAreaView>
    );
  }

  const groups = KIT_GROUPS.filter((g) => group === 'all' || g.key === group).map((g) => ({ ...g, kits: KITS.filter((k) => g.types.includes(k.plant_type)) }));
  return (
    <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
      {/* 첫 재배라면 돌아갈 화면이 없어 로그인(S1)으로 나가고(로그아웃), 홈에서 새 재배를 시작할 때는 이전 화면으로 돌아간다. */}
      <AppBar title="재배 시작" variant="detail" onBack={() => (router.canGoBack() ? router.back() : signOut())} />
      <ScrollView contentContainerStyle={[styles.content, { gap: 14 }]}>
        <View style={styles.intro}>
          <Text style={styles.titleSmall}>어떤 씨앗 키트를 심었나요?</Text>
          <Text style={styles.subtitle}>키트 포장에 적힌 이름을 골라 주세요.</Text>
        </View>

        <View style={styles.chips} accessibilityRole="radiogroup">
          <Chip label="전체" selected={group === 'all'} onPress={() => setGroup('all')} />
          {KIT_GROUPS.map((g) => (
            <Chip key={g.key} label={g.label} selected={group === g.key} onPress={() => setGroup(g.key)} />
          ))}
        </View>

        {groups.map((g) => (
          <View key={g.key} style={styles.section}>
            <Text style={styles.label}>
              {g.title} <Text style={styles.count}>{g.kits.length}종</Text>
            </Text>
            <View style={styles.kits} accessibilityRole="radiogroup">
              {g.kits.map((k) => (
                <KitCard key={k.kit_id} kit={k} selected={kitId === k.kit_id} onPress={() => setKitId(k.kit_id)} />
              ))}
            </View>
          </View>
        ))}

        {/* 첫 재배를 시작하기 전에는 마이 탭에 들어갈 수 없어서, 여기서도 계정과 데이터를 삭제할 수 있게 한다.
            TODO(docs): 이 링크는 시안에 없다. 위치와 문구는 기획 확인이 필요하다. */}
        {!canGoBack && (
          <Pressable onPress={() => setDeleting(true)} disabled={locked} accessibilityRole="button" accessibilityState={{ disabled: locked }} style={styles.textButton}>
            <Text style={styles.deleteLabel}>계정과 데이터 삭제</Text>
          </Pressable>
        )}
      </ScrollView>
      <DeleteAccountSheet visible={deleting} uid={user?.uid} onClose={() => setDeleting(false)} />

      <View style={styles.footer}>
        <Text style={[styles.pickHint, kit && styles.pickHintOn]}>{kit ? kit.plant_name : '키트를 고르면 다음으로 넘어갈 수 있어요.'}</Text>
        <Button label="다음" disabled={!kit} onPress={() => setMode('calendar')} />
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.raised },
  content: { paddingHorizontal: 24, paddingTop: 16, paddingBottom: 24 },
  intro: { gap: 8 },
  title: { fontFamily: fonts.bold, fontSize: 24, lineHeight: 32, color: colors.text },
  titleSmall: { fontFamily: fonts.bold, fontSize: 21, lineHeight: 29, color: colors.text },
  subtitle: { fontFamily: fonts.regular, fontSize: 15, lineHeight: 22, color: colors.textSub },
  section: { gap: 7 },
  label: { fontFamily: fonts.semibold, fontSize: 15, lineHeight: 22, color: colors.text },
  kits: { flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'space-between', rowGap: 12 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 4, marginLeft: -4, marginTop: -6 },
  count: { fontFamily: fonts.regular, fontSize: 12, color: colors.textSub },
  pickedKit: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingLeft: 10, paddingRight: 6, minHeight: 50, borderRadius: 8, backgroundColor: colors.surface },
  changeKit: { minHeight: 48, paddingHorizontal: 8, justifyContent: 'center' },
  pickedLabel: { fontFamily: fonts.regular, fontSize: 12, lineHeight: 17, color: colors.textSub },
  pickedName: { fontFamily: fonts.bold, fontSize: 14, lineHeight: 20, color: colors.green800 },
  dateFoot: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', borderTopWidth: 1, borderTopColor: colors.line, paddingTop: 4 },
  todayText: { fontFamily: fonts.semibold, fontSize: 13, lineHeight: 19, color: colors.green800 },
  manualLink: { minHeight: 44, justifyContent: 'center' },
  manualLabel: { fontFamily: fonts.semibold, fontSize: 13, lineHeight: 19, color: colors.green800 },
  pickHint: { textAlign: 'center', fontFamily: fonts.regular, fontSize: 12, lineHeight: 17, color: colors.textSub },
  pickHintOn: { fontFamily: fonts.bold, color: colors.green800 },
  helper: { fontFamily: fonts.regular, fontSize: 13, lineHeight: 19, color: colors.textSub },
  dateRow: {
    minHeight: 52,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: colors.line,
    backgroundColor: colors.raised,
    paddingHorizontal: 14,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  dateText: { fontFamily: fonts.semibold, fontSize: 15, lineHeight: 22, color: colors.text },
  chevron: { fontFamily: fonts.semibold, fontSize: 22, lineHeight: 32, color: colors.green800 },
  textButton: { minHeight: 48, alignItems: 'center', justifyContent: 'center' },
  deleteLabel: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.tomatoText },
  textButtonLabel: { fontFamily: fonts.semibold, fontSize: 15, lineHeight: 22, color: colors.green800 },
  ymd: { flexDirection: 'row', gap: 12 },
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
