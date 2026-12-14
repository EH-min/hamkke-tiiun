import { useRouter } from 'expo-router';
import { useEffect, useRef, useState } from 'react';
import { Image, Linking, Pressable, ScrollView, StyleSheet, Switch, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { AppBar } from '@/components/AppBar';
import { Button } from '@/components/Button';
import { DeleteAccountSheet } from '@/components/DeleteAccountSheet';
import { EndedCultivationCard } from '@/components/EndedCultivationCard';
import { Chevron } from '@/components/Icon';
import { BottomSheet, SheetTitle } from '@/components/RecordParts';
import { colors, fonts } from '@/config/theme';
import { useAuth } from '@/hooks/useAuth';
import { useAlbumState, usePastCultivations } from '@/hooks/useCultivation';
import { usePhotoUrls } from '@/hooks/usePhotoUrls';
import { useSavedRecordsState } from '@/hooks/useSavedRecords';
import { useUser } from '@/hooks/useUser';
import { signOut } from '@/services/auth';
import { getFirebaseAuth } from '@/services/firebase';
import { kitImage } from '@/services/kits';
import { formatMonthDay } from '@/services/kst';
import { clearLastPushToken, getLastPushToken, getPushToken, pausePushUpdates, queuePushUpdate, readLastPushToken, setLastPushToken, subscribeLastPushToken } from '@/services/push';
import { disablePush, enablePush, forgetPushToken, updateSettings } from '@/services/user';
import type { CultivationDoc } from '@/types/cultivation';
import type { Tone } from '@/types/enums';

// S12 마이 (02-ux.md): 아이 프로필(수정) · 지난 재배(→ 앨범) · 일기 말투 · 가이드 알림 · 개인정보 처리방침 · 로그아웃 · 계정과 데이터 삭제.
// 가이드 알림: 스위치를 켜면 알림 권한을 묻고 Expo 푸시 토큰을 push_token에 저장한다 (06-app.md 푸시). 알림을 눌렀을 때는 앱만 열린다.
// TODO(docs): 알림 권한을 언제 처음 묻는지(지금은 스위치를 켤 때만)와 알림을 눌렀을 때 이동할 화면은 정해지지 않았다.
// 계정 삭제 요청이 접수되면 서버가 Auth 계정을 바로 지우므로, 접수 안내("삭제 요청을 받았어요")는 로그아웃한 뒤 로그인 화면에서 보여 준다.
// TODO(docs): "지난 재배가 아직 없어요" 문구는 시안 확인이 더 필요하다.
// 지난 재배가 많아져도 마이가 길어지지 않게 최근 PAST_PREVIEW개만 먼저 보여 주고 나머지는 [더 보기]로 펼친다.
const PAST_PREVIEW = 3;
type Sheet = 'tone' | 'logout' | 'delete' | null;
const TONE: Record<Tone, string> = { parent: '부모 시점', child: '아이 시점' };

export default function MyScreen() {
  const router = useRouter();
  const { user } = useAuth();
  const { user: profile } = useUser(user?.uid);
  const { past } = usePastCultivations(user?.uid, true);
  const [pastOpen, setPastOpen] = useState(false);
  const [sheet, setSheet] = useState<Sheet>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const who = profile?.call_name ?? '아이';
  const tone: Tone = profile?.tone ?? 'parent';
  // 알림이 켜진 것으로 보이려면 설정이 켜져 있고 이 기기의 토큰이 저장돼 있어야 한다 (토큰이 없으면 서버가 보내지 못한다)
  // 토큰은 계정에 하나뿐이라, 저장된 토큰이 이 기기가 저장한 것일 때만 이 기기의 스위치를 켠 것으로 본다(다른 기기 토큰이면 꺼져 보이고, 켜면 이 기기로 옮긴다).
  const [mineToken, setMineToken] = useState<string | null>(null);
  const storedToken = profile?.push_token;
  useEffect(() => {
    if (!user) return;
    let alive = true;
    const load = () => void getLastPushToken(user.uid).then((t) => alive && setMineToken(t));
    load();
    // 자동 등록이 이 기기 기록을 바꾸면 서버 토큰이 먼저 도착해도 다시 읽는다
    const off = subscribeLastPushToken((id) => id === user.uid && load());
    return () => {
      alive = false;
      off();
    };
  }, [user, storedToken]);
  const pushOn = profile?.push_enabled === true && !!storedToken && storedToken === mineToken;
  const [pushBusy, setPushBusy] = useState(false);
  // 스위치는 누르는 즉시 바뀐다. 실제 값(pushOn)은 권한·토큰 발급·서버 저장이 끝나야 바뀌어서 그대로 쓰면 몇 초 동안 눌러도 반응이 없어 보인다.
  // 저장이 끝나 pushOn이 따라오면 이 값은 버리고, 실패하면 곧바로 원래 값으로 되돌린다.
  // 처리 중에는 스위치를 막는다(disabled). 처리 중에 눌린 반대 값은 pushBusy 가드에서 버려져서, 화면과 실제 값이 어긋나기 때문이다.
  const [optimisticOn, setOptimisticOn] = useState<boolean | null>(null);
  // 저장이 끝난 뒤 임시 값을 정리하는 타이머. 새로 누를 때 이전 것을 취소해야, 이전 조작의 타이머가 새 조작의 임시 값을 지우지 않는다.
  const resetTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(
    () => () => {
      if (resetTimer.current) clearTimeout(resetTimer.current);
    },
    [],
  );
  if (optimisticOn !== null && !pushBusy && pushOn === optimisticOn) setOptimisticOn(null);
  const switchOn = optimisticOn ?? pushOn;
  const [pushNotice, setPushNotice] = useState<{ text: string; settings?: boolean } | null>(null);

  // 설정은 바로 저장한다. 저장하지 못하면 화면 아래에 알려 준다.
  const save = (input: Parameters<typeof updateSettings>[1]) => {
    if (!user) return;
    setSaveError(null);
    updateSettings(user.uid, input).catch(() => setSaveError('설정을 저장하지 못했어요. 인터넷 연결을 확인해 주세요.'));
  };

  // 알림 스위치: 켤 때만 권한을 묻고 토큰을 받아 저장한다. 끄면 설정을 끄고 토큰도 지운다.
  async function togglePush(on: boolean) {
    if (!user || pushBusy) return;
    setPushBusy(true);
    setPushNotice(null);
    if (resetTimer.current) {
      clearTimeout(resetTimer.current);
      resetTimer.current = null;
    }
    setOptimisticOn(on);
    let applied = false;
    try {
      await queuePushUpdate(user.uid, async (isCurrent) => {
        if (!on) {
          // 화면에 그려진 값이 아니라 지금 기록을 읽는다(자동 갱신으로 토큰이 바뀌었을 수 있다). 읽지 못하면 던져서 실패 안내를 보여 준다.
          const mine = await readLastPushToken(user.uid);
          if (mine) await disablePush(user.uid, mine);
          await clearLastPushToken(user.uid);
          setMineToken(null);
          applied = true;
          return;
        }
        const r = await getPushToken({ ask: true });
        if (!isCurrent()) return;
        if (r.status === 'ok') {
          // 이 기기 기록을 먼저 남기고 서버에 쓴다. 서버 쓰기가 실패하면 기록을 되돌린다.
          const before = await readLastPushToken(user.uid); // 읽지 못하면 아무것도 바꾸기 전에 실패로 알린다
          await setLastPushToken(user.uid, r.token);
          try {
            await enablePush(user.uid, r.token);
          } catch (e) {
            await (before ? setLastPushToken(user.uid, before) : clearLastPushToken(user.uid)).catch(() => {});
            throw e;
          }
          setMineToken(r.token);
          applied = true;
        } else if (r.status === 'denied') setPushNotice({ text: '알림을 허용하지 않으셨어요. 스위치를 다시 켜서 허용해 주세요.' });
        else if (r.status === 'blocked') setPushNotice({ text: '알림이 꺼져 있어요. 기기 설정에서 알림을 허용해 주세요.', settings: true });
        else setPushNotice({ text: '알림을 켜지 못했어요. 인터넷 연결을 확인하고 다시 시도해 주세요.' });
      });
    } catch {
      setPushNotice({ text: '알림 설정을 저장하지 못했어요. 인터넷 연결을 확인해 주세요.' });
    } finally {
      setPushBusy(false);
      if (!applied) setOptimisticOn(null);
      // 저장은 끝났는데 다른 기기에서 값을 바꾸는 등으로 pushOn이 따라오지 않아도 임시 값에 오래 갇히지 않게 한다
      else
        resetTimer.current = setTimeout(() => {
          resetTimer.current = null;
          setOptimisticOn(null);
        }, 4000);
    }
  }

  // 로그아웃: 서버에 저장된 토큰이 이 기기 것이면 먼저 지운다(로그아웃 뒤에는 지울 권한이 없고, 같은 폰에서 다른 계정으로 로그인해도 이전 계정의 푸시가 오지 않게).
  // 다른 기기의 토큰이면 건드리지 않는다. 지우지 못하면(5초 안에 서버 응답이 없거나 오류) 로그아웃하지 않고 [다시 시도]/[그래도 로그아웃]을 보여 준다.
  const [loggingOut, setLoggingOut] = useState(false);
  const [logoutFailed, setLogoutFailed] = useState(false);
  const logoutInProgress = useRef(false);
  async function logout(force = false) {
    if (!user || logoutInProgress.current || getFirebaseAuth()?.currentUser !== user) return;
    logoutInProgress.current = true;
    setLoggingOut(true);
    setLogoutFailed(false);
    const { uid } = user;
    const push = pausePushUpdates(uid);
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    try {
      if (!force) {
        const forget = async () => {
          await push.pending;
          if (controller.signal.aborted) return;
          const token = await readLastPushToken(uid); // 읽기 실패는 던져서 [다시 시도]/[그래도 로그아웃]으로 보낸다
          if (token && !controller.signal.aborted) await forgetPushToken(uid, token, controller.signal);
        };
        const timeout = new Promise<never>((_, reject) => {
          timer = setTimeout(() => {
            controller.abort();
            reject(new Error('push-cleanup-timeout'));
          }, 5000);
        });
        await Promise.race([forget(), timeout]);
        clearTimeout(timer);
      }
      if (getFirebaseAuth()?.currentUser === user) {
        await clearLastPushToken(uid);
        if (getFirebaseAuth()?.currentUser === user) await signOut();
      }
    } catch {
      setLogoutFailed(true);
    } finally {
      clearTimeout(timer);
      push.resume();
      logoutInProgress.current = false;
      setLoggingOut(false);
    }
  }

  return (
    <SafeAreaView style={styles.safe} edges={['top']}>
      <AppBar title="마이" />
      <ScrollView style={styles.scroll} contentContainerStyle={styles.body}>
        <Text style={styles.section}>아이 프로필</Text>
        <View style={styles.profile}>
          <View style={styles.nameRow}>
            <Text style={styles.name}>{who}</Text>
            {!!profile?.child_age && <Text style={styles.age}>{`${profile.child_age}살`}</Text>}
          </View>
          <Pressable onPress={() => router.push('/profile-edit')} accessibilityRole="button" accessibilityLabel="아이 프로필 수정" style={styles.edit}>
            <Text style={styles.editText}>수정</Text>
          </Pressable>
        </View>
        <View style={styles.divider} />

        <Text style={styles.sub17}>지난 재배</Text>
        {past.length === 0 ? <Text style={styles.empty}>지난 재배가 아직 없어요.</Text> : (pastOpen ? past : past.slice(0, PAST_PREVIEW)).map((p) => (p.data.status === 'ended' ? <EndedPastCard key={p.id} uid={user?.uid} id={p.id} cultivation={p.data} /> : <PastCard key={p.id} uid={user?.uid} id={p.id} cultivation={p.data} />))}
        {past.length > PAST_PREVIEW && (
          <Pressable onPress={() => setPastOpen((v) => !v)} accessibilityRole="button" accessibilityState={{ expanded: pastOpen }} accessibilityLabel={pastOpen ? '지난 재배 접기' : `지난 재배 ${past.length - PAST_PREVIEW}개 더 보기`} style={styles.moreBtn}>
            <Text style={styles.moreText}>{pastOpen ? '접기' : `${past.length - PAST_PREVIEW}개 더 보기`}</Text>
          </Pressable>
        )}

        <Text style={[styles.section, { marginTop: 8 }]}>기록과 알림</Text>
        <Row label="일기 말투" value={TONE[tone]} onPress={() => setSheet('tone')} />
        <View style={styles.rowBox}>
          <View style={{ flex: 1, gap: 2 }}>
            <Text style={styles.rowLabel}>가이드 알림</Text>
            <Text style={styles.rowHint}>재배 가이드가 있을 때 알려드려요.</Text>
          </View>
          <Switch value={switchOn} disabled={pushBusy} onValueChange={togglePush} trackColor={{ false: colors.line, true: colors.green800 }} thumbColor={colors.raised} accessibilityLabel="가이드 알림" accessibilityState={{ busy: pushBusy }} />
        </View>
        {!!pushNotice && (
          <View style={{ gap: 4 }}>
            <Text style={styles.error}>{pushNotice.text}</Text>
            {pushNotice.settings && (
              <Pressable onPress={() => Linking.openSettings()} accessibilityRole="button" style={{ minHeight: 48, justifyContent: 'center' }}>
                <Text style={styles.editText}>설정 열기</Text>
              </Pressable>
            )}
          </View>
        )}
        {!!saveError && <Text style={styles.error}>{saveError}</Text>}

        <Text style={[styles.section, { marginTop: 8 }]}>계정</Text>
        <Row label="개인정보 처리방침" onPress={() => router.push('/policy')} />
        <Row label="로그아웃" onPress={() => setSheet('logout')} />
        <Row label="계정과 데이터 삭제" danger onPress={() => setSheet('delete')} />
      </ScrollView>

      <BottomSheet visible={sheet === 'tone'} onClose={() => setSheet(null)} bottom={24}>
        <SheetTitle title="일기 말투" onClose={() => setSheet(null)} />
        <Text style={styles.sheetSub}>다음에 만드는 일기 초안에 적용돼요.</Text>
        <ToneOption selected={tone === 'parent'} title="부모 시점" example={`${who}가 오늘 작은 새싹을 찾았어요.`} onPress={() => save({ tone: 'parent' })} />
        <ToneOption selected={tone === 'child'} title="아이 시점" example="나는 오늘 작은 새싹을 찾았어요." onPress={() => save({ tone: 'child' })} />
        <Button label="닫기" variant="secondary" onPress={() => setSheet(null)} />
      </BottomSheet>

      <BottomSheet visible={sheet === 'logout'} onClose={() => setSheet(null)} bottom={24}>
        <SheetTitle title="로그아웃할까요?" onClose={() => setSheet(null)} />
        <Text style={styles.sheetSub}>다시 로그인하면 내 기록을 이어서 볼 수 있어요.</Text>
        {logoutFailed && <Text style={styles.sheetSub}>알림 설정을 정리하지 못했어요. 그래도 로그아웃하면 이 기기로 알림이 계속 올 수 있어요.</Text>}
        <Button label={logoutFailed ? '다시 시도' : '로그아웃'} loading={loggingOut} onPress={() => logout()} />
        {logoutFailed && <Button label="그래도 로그아웃" variant="secondary" disabled={loggingOut} onPress={() => logout(true)} />}
        <Button label="취소" variant="secondary" disabled={loggingOut} onPress={() => { setLogoutFailed(false); setSheet(null); }} />
      </BottomSheet>

      <DeleteAccountSheet visible={sheet === 'delete'} uid={user?.uid} onClose={() => setSheet(null)} />
    </SafeAreaView>
  );
}

function Row({ label, value, danger, onPress }: { label: string; value?: string; danger?: boolean; onPress: () => void }) {
  return (
    <Pressable onPress={onPress} accessibilityRole="button" style={styles.rowBox}>
      <Text style={[styles.rowLabel, danger && { color: colors.tomatoText }, { flex: 1 }]}>{label}</Text>
      {!!value && <Text style={styles.rowValue}>{value}</Text>}
      <Chevron size={20} />
    </Pressable>
  );
}

function ToneOption({ selected, title, example, onPress }: { selected: boolean; title: string; example: string; onPress: () => void }) {
  return (
    <Pressable onPress={onPress} accessibilityRole="radio" accessibilityState={{ selected }} style={styles.tone}>
      <View style={[styles.radio, selected && { borderColor: colors.green800 }]}>{selected && <View style={styles.radioDot} />}</View>
      <View style={{ flex: 1, gap: 2 }}>
        <Text style={styles.toneTitle}>{title}</Text>
        <Text style={styles.toneExample}>{example}</Text>
      </View>
    </Pressable>
  );
}

// 수확 없이 끝낸 지난 재배 카드 (Figma "S12 마이 · 수확 없이 끝낸 지난 재배"): 앨범이 없어서 저장한 기록 목록(S8)으로 간다.
function EndedPastCard({ uid, id, cultivation }: { uid?: string; id: string; cultivation: CultivationDoc }) {
  const router = useRouter();
  const { records } = useSavedRecordsState(uid, id);
  return <EndedCultivationCard cultivation={cultivation} count={records?.length} onPress={() => router.push({ pathname: '/past/[cid]', params: { cid: id } })} />;
}

// 지난 재배 카드: 완성된 앨범은 그림책으로, 만드는 중·실패는 S10에서 이어 간다
function PastCard({ uid, id, cultivation }: { uid?: string; id: string; cultivation: CultivationDoc }) {
  const router = useRouter();
  const { loading, album } = useAlbumState(uid, id);
  const status = album?.status;
  const cover = status === 'done' ? (album?.cover_plant?.first ?? album?.cover_child?.first) : undefined;
  const urls = usePhotoUrls(cover ? [cover] : []);
  const source = cover && urls[cover] ? { uri: urls[cover] } : kitImage(cultivation.kit_id);
  const count = (album?.chapters ?? []).reduce((n, c) => n + c.record_ids.length, 0);
  const end = formatMonthDay(cultivation.harvested_at ?? cultivation.planted_at);
  // 앨범 문서가 없거나 아직 받지 못했으면 상태를 단정하지 않고 카드를 눌러도 이동하지 않는다
  const sub = loading || !status ? '' : { done: `${formatMonthDay(cultivation.planted_at)} – ${end} · 기록 ${count}개`, building: '앨범을 만들고 있어요', failed: '만들지 못했어요 · 다시 만들기' }[status];
  const open = () => {
    if (loading || !status) return;
    router.push(status === 'done' ? { pathname: '/album/[cid]', params: { cid: id } } : { pathname: '/harvest', params: { cid: id } });
  };
  return (
    <Pressable onPress={open} accessibilityRole="button" accessibilityLabel={`${cultivation.plant_name} 이야기, ${sub}`} style={styles.past}>
      {source ? <Image source={source} style={styles.pastPhoto} accessibilityIgnoresInvertColors /> : <View style={[styles.pastPhoto, { backgroundColor: colors.surface }]} />}
      <View style={{ flex: 1, gap: 4 }}>
        <Text style={styles.pastTitle} numberOfLines={1}>{`${cultivation.plant_name} 이야기`}</Text>
        <Text style={[styles.pastSub, status === 'failed' && { color: colors.sunText }]} numberOfLines={1}>
          {sub}
        </Text>
      </View>
      <Chevron size={20} />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.raised },
  scroll: { flex: 1, backgroundColor: colors.raised },
  // 아래 40은 촬영 버튼이 하단 바 위로 겹치는 자리다
  body: { paddingHorizontal: 24, paddingTop: 22, paddingBottom: 40, gap: 10 },
  section: { fontFamily: fonts.bold, fontSize: 16, lineHeight: 22, color: colors.text },
  sub17: { marginTop: 4, fontFamily: fonts.bold, fontSize: 17, lineHeight: 23, color: colors.text },
  divider: { height: 1, backgroundColor: colors.line, marginVertical: 6 },
  moreBtn: { minHeight: 48, alignItems: 'center', justifyContent: 'center' },
  moreText: { fontFamily: fonts.bold, fontSize: 14, lineHeight: 20, color: colors.green800 },
  empty: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.textSub },
  error: { fontFamily: fonts.regular, fontSize: 13, lineHeight: 19, color: colors.tomatoText },

  profile: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', minHeight: 48 },
  nameRow: { flexDirection: 'row', alignItems: 'baseline', gap: 10 },
  name: { fontFamily: fonts.bold, fontSize: 23, lineHeight: 29, color: colors.text },
  age: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.textSub },
  edit: { minWidth: 54, minHeight: 48, alignItems: 'center', justifyContent: 'center' },
  editText: { fontFamily: fonts.bold, fontSize: 13, lineHeight: 19, color: colors.green800 },

  past: { minHeight: 78, paddingVertical: 8, flexDirection: 'row', alignItems: 'center', gap: 13, paddingHorizontal: 12, borderRadius: 10, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.raised },
  pastPhoto: { width: 56, height: 56, borderRadius: 7 },
  pastTitle: { fontFamily: fonts.bold, fontSize: 17, lineHeight: 23, color: colors.text },
  pastSub: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.textSub },

  rowBox: { minHeight: 46, flexDirection: 'row', alignItems: 'center', gap: 8, borderBottomWidth: 1, borderBottomColor: colors.line, paddingVertical: 6 },
  rowLabel: { fontFamily: fonts.semibold, fontSize: 15, lineHeight: 21, color: colors.text },
  rowHint: { fontFamily: fonts.regular, fontSize: 12, lineHeight: 18, color: colors.textSub },
  rowValue: { fontFamily: fonts.medium, fontSize: 14, lineHeight: 20, color: colors.textSub },

  sheetSub: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 21, color: colors.textSub },
  warn: { fontFamily: fonts.semibold, fontSize: 13, lineHeight: 19, color: colors.tomatoText },
  tone: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 12, borderBottomWidth: 1, borderBottomColor: colors.line },
  radio: { width: 18, height: 18, borderRadius: 9, borderWidth: 1.5, borderColor: colors.line, alignItems: 'center', justifyContent: 'center' },
  radioDot: { width: 10, height: 10, borderRadius: 5, backgroundColor: colors.green800 },
  toneTitle: { fontFamily: fonts.bold, fontSize: 15, lineHeight: 21, color: colors.text },
  toneExample: { fontFamily: fonts.regular, fontSize: 13, lineHeight: 19, color: colors.textSub },
});
