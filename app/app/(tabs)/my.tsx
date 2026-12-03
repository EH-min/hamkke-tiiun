import { useRouter } from 'expo-router';
import { useState } from 'react';
import { Image, Pressable, ScrollView, StyleSheet, Switch, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { AppBar } from '@/components/AppBar';
import { Button } from '@/components/Button';
import { Chevron } from '@/components/Icon';
import { BottomSheet, SheetTitle } from '@/components/RecordParts';
import { colors, fonts } from '@/config/theme';
import { useAuth } from '@/hooks/useAuth';
import { useAlbumState, usePastCultivations } from '@/hooks/useCultivation';
import { usePhotoUrls } from '@/hooks/usePhotoUrls';
import { useRun } from '@/hooks/useRun';
import { useUser } from '@/hooks/useUser';
import { deleteAccount } from '@/services/api';
import { setAccountNotice } from '@/services/accountNotice';
import { signOut } from '@/services/auth';
import { getFirebaseAuth } from '@/services/firebase';
import { kitImage } from '@/services/kits';
import { formatMonthDay } from '@/services/kst';
import { updateSettings } from '@/services/user';
import type { CultivationDoc } from '@/types/cultivation';
import type { Tone } from '@/types/enums';

// S12 마이 (02-ux.md): 아이 프로필(수정) · 지난 재배(→ 앨범) · 일기 말투 · 가이드 알림 · 개인정보 처리방침 · 로그아웃 · 계정과 데이터 삭제.
// TODO(docs): 가이드 알림 스위치는 push_enabled만 저장한다. 푸시를 받는 기능(토큰 저장·수신)은 아직 없다.
// 계정 삭제 요청이 접수되면 서버가 Auth 계정을 바로 지우므로, 접수 안내("삭제 요청을 받았어요")는 로그아웃한 뒤 로그인 화면에서 보여 준다.
// TODO(docs): "지난 재배가 아직 없어요" 문구는 시안 확인이 더 필요하다.
type Sheet = 'tone' | 'logout' | 'delete' | null;
const TONE: Record<Tone, string> = { parent: '부모 시점', child: '아이 시점' };

export default function MyScreen() {
  const router = useRouter();
  const { user } = useAuth();
  const { user: profile } = useUser(user?.uid);
  const { past } = usePastCultivations(user?.uid, true);
  const [sheet, setSheet] = useState<Sheet>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const del = useRun();
  const who = profile?.call_name ?? '아이';
  const tone: Tone = profile?.tone ?? 'parent';
  const pushOn = profile?.push_enabled ?? true;

  // 설정은 바로 저장한다. 저장하지 못하면 화면 아래에 알려 준다.
  const save = (input: Parameters<typeof updateSettings>[1]) => {
    if (!user) return;
    setSaveError(null);
    updateSettings(user.uid, input).catch(() => setSaveError('설정을 저장하지 못했어요. 인터넷 연결을 확인해 주세요.'));
  };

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
        {past.length === 0 ? <Text style={styles.empty}>지난 재배가 아직 없어요.</Text> : past.map((p) => <PastCard key={p.id} uid={user?.uid} id={p.id} cultivation={p.data} />)}

        <Text style={[styles.section, { marginTop: 8 }]}>기록과 알림</Text>
        <Row label="일기 말투" value={TONE[tone]} onPress={() => setSheet('tone')} />
        <View style={styles.rowBox}>
          <View style={{ flex: 1, gap: 2 }}>
            <Text style={styles.rowLabel}>가이드 알림</Text>
            <Text style={styles.rowHint}>재배 가이드가 있을 때 알려드려요.</Text>
          </View>
          <Switch value={pushOn} onValueChange={(v) => save({ push_enabled: v })} trackColor={{ false: colors.line, true: colors.green800 }} thumbColor={colors.raised} accessibilityLabel="가이드 알림" />
        </View>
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
        <Button label="로그아웃" onPress={() => signOut()} />
        <Button label="취소" variant="secondary" onPress={() => setSheet(null)} />
      </BottomSheet>

      <BottomSheet visible={sheet === 'delete'} onClose={() => !del.busy && setSheet(null)} bottom={24}>
        <SheetTitle title={'계정과 데이터를\n삭제할까요?'} onClose={del.busy ? undefined : () => setSheet(null)} />
        <Text style={styles.sheetSub}>{'계정과 함께 아이 사진, 일기, 재배 기록,\n앨범이 삭제돼요.'}</Text>
        <Text style={styles.warn}>삭제한 기록은 복구할 수 없어요.</Text>
        {!!del.error && <Text style={styles.error}>{del.error}</Text>}
        <Button label="계정과 데이터 삭제" variant="danger" loading={del.busy} loadingLabel="요청하는 중…" onPress={() =>
            del.run(async () => {
              const requestedBy = user?.uid;
              await deleteAccount();
              // 응답을 기다리는 사이 다른 계정으로 로그인했다면 그 계정의 안내·세션은 건드리지 않는다.
              // (서버가 이미 계정을 지워 로그아웃된 상태(currentUser 없음)나 같은 계정일 때만 정리한다.)
              const current = getFirebaseAuth()?.currentUser?.uid;
              if (current && current !== requestedBy) return;
              // 접수 뒤의 정리(안내 기록, 로그아웃)는 화면이 이미 닫혔어도 실행돼야 해서 mounted를 따지는 after가 아니라 요청 안에서 한다.
              setAccountNotice('deletion-requested');
              await signOut().catch(() => {}); // 서버가 이미 계정을 지웠으니 로그아웃 실패는 접수 실패가 아니다
            })
          }
        />
        <Button label="취소" variant="secondary" disabled={del.busy} onPress={() => setSheet(null)} />
      </BottomSheet>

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

// 지난 재배 카드: 완성된 앨범은 그림책으로, 만드는 중·실패는 S10에서 이어 간다
function PastCard({ uid, id, cultivation }: { uid?: string; id: string; cultivation: CultivationDoc }) {
  const router = useRouter();
  const { loading, album } = useAlbumState(uid, id);
  const status = album?.status ?? 'building';
  const cover = status === 'done' ? (album?.cover_plant?.first ?? album?.cover_child?.first) : undefined;
  const urls = usePhotoUrls(cover ? [cover] : []);
  const source = cover && urls[cover] ? { uri: urls[cover] } : kitImage(cultivation.kit_id);
  const count = (album?.chapters ?? []).reduce((n, c) => n + c.record_ids.length, 0);
  const end = formatMonthDay(cultivation.harvested_at ?? cultivation.planted_at);
  const sub = loading ? '' : { done: `${formatMonthDay(cultivation.planted_at)} – ${end} · 기록 ${count}개`, building: '앨범을 만들고 있어요', failed: '만들지 못했어요 · 다시 만들기' }[status];
  const open = () => {
    if (loading) return;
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
  empty: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.textSub },
  error: { fontFamily: fonts.regular, fontSize: 13, lineHeight: 19, color: colors.tomatoText },

  profile: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', minHeight: 48 },
  nameRow: { flexDirection: 'row', alignItems: 'baseline', gap: 10 },
  name: { fontFamily: fonts.bold, fontSize: 23, lineHeight: 29, color: colors.text },
  age: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.textSub },
  edit: { minWidth: 54, height: 44, alignItems: 'center', justifyContent: 'center' },
  editText: { fontFamily: fonts.bold, fontSize: 13, lineHeight: 19, color: colors.green800 },

  past: { height: 78, flexDirection: 'row', alignItems: 'center', gap: 13, paddingHorizontal: 12, borderRadius: 10, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.raised },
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
