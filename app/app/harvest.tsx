import { useLocalSearchParams, useRouter } from 'expo-router';
import { useEffect, useState } from 'react';
import { ActivityIndicator, Image, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { AppBar } from '@/components/AppBar';
import { Button } from '@/components/Button';
import { Icon } from '@/components/Icon';
import { colors, fonts } from '@/config/theme';
import { useAuth } from '@/hooks/useAuth';
import { useAlbumState, useCultivation } from '@/hooks/useCultivation';
import { useRun } from '@/hooks/useRun';
import { useToday } from '@/hooks/useToday';
import { useUser } from '@/hooks/useUser';
import { completeCultivation } from '@/services/api';
import { kitImage } from '@/services/kits';
import { formatMonthDay } from '@/services/kst';
import type { CultivationDoc } from '@/types/cultivation';

// S10 재배 완료 (02-ux.md): 수확 확인 → "앨범을 만들고 있어요" → (실패면 "앨범을 만들지 못했어요").
// 화면은 재배 문서와 앨범 문서의 status만 따른다. 앨범이 done이면 S11 완성 앨범이다.
// TODO(docs): 앨범 문서에 만드는 단계(사진 고르기·챕터 글·표지)를 알려 주는 필드가 없어, 시안(챕터 글 쓰는 중)의 모양을 고정으로 보여 준다.
// TODO(docs): "시간이 오래 걸리고 있어요" 화면의 문구는 시안에 없어 실패 화면의 안내 문구를 그대로 쓴다.
export default function HarvestScreen() {
  const router = useRouter();
  const { cid: cidParam } = useLocalSearchParams<{ cid?: string }>();
  const { user } = useAuth();
  const { user: profile } = useUser(user?.uid);
  // 수확하면 서버가 active_cultivation_id를 비운다. 화면을 연 재배는 화면이 열려 있는 동안 계속 따라간다.
  const active = profile?.active_cultivation_id;
  const [kept, setKept] = useState<string | undefined>();
  if (!cidParam && active && !kept) setKept(active);
  const cid = cidParam ?? kept ?? active;
  const { cultivation } = useCultivation(user?.uid, cid);
  const { loading: albumLoading, album, failed: albumReadFailed, reload: reloadAlbum } = useAlbumState(user?.uid, cid);
  const today = useToday();
  const [now, setNow] = useState(() => Date.now());
  const build = useRun();

  const status = album?.status;
  // 끝난 재배인데 앨범 문서가 없으면 서버가 다시 만들어 준다 (04-api.md). 두 문서가 거의 동시에 바뀌는 순간을 넘기려고 잠시 기다린 뒤에 복구 화면을 보인다.
  const missing = cultivation?.status === 'done' && !albumLoading && !album && !albumReadFailed;
  const [confirmed, setConfirmed] = useState(false);
  useEffect(() => {
    if (!missing) return;
    const t = setTimeout(() => setConfirmed(true), 3000);
    return () => {
      clearTimeout(t);
      setConfirmed(false);
    };
  }, [missing]);
  // 만드는 중(building)인데 작업 기한이 없거나 지났으면 멈춘 것으로 본다 (02-ux.md S10)
  useEffect(() => {
    if (status !== 'building') return;
    const t = setInterval(() => setNow(Date.now()), 30_000);
    return () => clearInterval(t);
  }, [status]);
  useEffect(() => {
    if (status === 'done' && cid) router.replace({ pathname: '/album/[cid]', params: { cid } });
  }, [status, cid, router]);

  const home = () => router.replace('/');
  const back = () => (router.canGoBack() ? router.back() : home());
  const start = () => cid && build.run(() => completeCultivation(cid));

  if (!cultivation || !cid) {
    return (
      <Frame onBack={back}>
        <Text style={styles.sub}>재배 정보를 불러오는 중이에요.</Text>
      </Frame>
    );
  }

  // 아직 끝내지 않은 재배: 수확 확인
  if (cultivation.status === 'active') {
    return (
      <Frame onBack={back}>
        <Text style={styles.title}>{`${cultivation.plant_name} 재배를\n마칠까요?`}</Text>
        <Text style={[styles.sub, { marginTop: 16, fontSize: 16, lineHeight: 26 }]}>{'수확을 완료하면 지금까지 남긴 사진과 일기로\n앨범을 만들어요.'}</Text>
        <Summary cultivation={cultivation} end={today} />
        <View style={{ flex: 1 }} />
        {!!build.error && <Text style={styles.error}>{build.error}</Text>}
        <Button label="수확하고 앨범 만들기" loading={build.busy} loadingLabel="시작하는 중…" onPress={start} />
        <Button label="아직 더 기를래요" variant="secondary" disabled={build.busy} onPress={back} />
      </Frame>
    );
  }

  // 앨범 문서를 읽지 못한 것은 문서가 없는 것과 다르다: 다시 만들기 대신 다시 불러온다.
  // TODO(docs): 이 화면의 문구는 시안에 없어 임시로 둔다.
  if (cultivation.status === 'done' && albumReadFailed) {
    return (
      <Frame onBack={back}>
        <Text style={[styles.title, { fontSize: 27, lineHeight: 39 }]}>앨범 정보를 불러오지 못했어요</Text>
        <Text style={[styles.sub, { marginTop: 20, lineHeight: 24 }]}>{'인터넷 연결을 확인하고\n다시 불러와 주세요.'}</Text>
        <View style={{ flex: 1 }} />
        <Button label="다시 불러오기" onPress={reloadAlbum} />
        <Button label="홈으로" variant="secondary" onPress={home} />
      </Frame>
    );
  }

  // 끝난 재배: 앨범 문서의 status를 따른다. 문서가 아직 없거나 만드는 중이면 진행 화면이다.
  const stuck = status === 'building' && (!album?.dispatch_lease_until || album.dispatch_lease_until.toMillis() < now);
  if (status === 'failed' || stuck || (missing && confirmed)) {
    return (
      <Frame onBack={back}>
        {!stuck && <Icon name="status-caution" size={27} />}
        <Text style={[styles.title, { fontSize: 27, lineHeight: 39, marginTop: stuck ? 0 : 16 }]}>{stuck ? '시간이 오래 걸리고 있어요' : '앨범을 만들지 못했어요'}</Text>
        <Text style={[styles.sub, { marginTop: 20, lineHeight: 24 }]}>{'저장한 사진과 일기는 그대로 있어요.\n잠시 후 다시 만들어 주세요.'}</Text>
        <View style={{ flex: 1 }} />
        {!!build.error && <Text style={styles.error}>{build.error}</Text>}
        <Button label="다시 만들기" loading={build.busy} loadingLabel="요청하는 중…" onPress={start} />
        <Button label={stuck ? '홈으로' : '앨범으로'} variant="secondary" disabled={build.busy} onPress={stuck ? home : () => router.replace('/album')} />
      </Frame>
    );
  }

  return (
    <Frame onBack={back}>
      <Text style={[styles.title, { fontSize: 27, lineHeight: 39 }]}>앨범을 만들고 있어요</Text>
      <Text style={[styles.sub, { marginTop: 22 }]}>{'1분 정도 걸려요. 다른 화면에 가도\n완성되면 앨범 탭에 보여요.'}</Text>
      <View style={styles.steps}>
        <Step label="단계별 사진 고르기" state="done" />
        <Step label="챕터 글 쓰는 중" state="doing" />
        <Step label="표지 만들기" state="wait" />
      </View>
      <View style={{ flex: 1 }} />
      <Button label="홈으로" variant="secondary" onPress={home} />
    </Frame>
  );
}

function Frame({ children, onBack }: { children: React.ReactNode; onBack: () => void }) {
  return (
    <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
      <AppBar title="재배 완료" variant="detail" onBack={onBack} />
      <View style={styles.body}>{children}</View>
    </SafeAreaView>
  );
}

function Summary({ cultivation, end }: { cultivation: CultivationDoc; end: string }) {
  const photo = kitImage(cultivation.kit_id);
  return (
    <View style={styles.card}>
      {photo ? <Image source={photo} style={styles.cardPhoto} accessibilityIgnoresInvertColors /> : <View style={[styles.cardPhoto, { backgroundColor: colors.line }]} />}
      <View style={{ gap: 6 }}>
        <Text style={styles.cardName}>{cultivation.plant_name}</Text>
        <Text style={styles.cardDates}>{`${formatMonthDay(cultivation.planted_at)} ~ ${formatMonthDay(end)}`}</Text>
      </View>
    </View>
  );
}

// 앨범 만드는 단계 한 줄 (Figma 로딩/분석 단계): 완료 ✓, 진행 중 스피너, 대기 점
function Step({ label, state }: { label: string; state: 'done' | 'doing' | 'wait' }) {
  return (
    <View style={styles.step}>
      <View style={styles.stepMark}>
        {state === 'done' ? (
          <View style={styles.doneMark}>
            <Icon name="analysis-done" size={16} />
          </View>
        ) : state === 'doing' ? (
          <ActivityIndicator size="small" color={colors.text} />
        ) : (
          <View style={styles.dot} />
        )}
      </View>
      <Text style={[styles.stepLabel, state === 'doing' && styles.stepLabelOn]}>{label}</Text>
      <Text style={[styles.stepState, state === 'doing' && { color: colors.green700 }]}>{state === 'done' ? '완료' : state === 'doing' ? '진행 중' : '대기'}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.raised },
  body: { flex: 1, paddingHorizontal: 24, paddingTop: 60, paddingBottom: 24, gap: 8 },
  title: { fontFamily: fonts.bold, fontSize: 31, lineHeight: 42, color: colors.text },
  sub: { fontFamily: fonts.regular, fontSize: 15, lineHeight: 23, color: colors.textSub },
  error: { fontFamily: fonts.regular, fontSize: 13, lineHeight: 19, color: colors.tomatoText },

  card: { marginTop: 36, height: 104, flexDirection: 'row', alignItems: 'center', gap: 16, paddingHorizontal: 16, borderRadius: 11, backgroundColor: colors.surface },
  cardPhoto: { width: 72, height: 72, borderRadius: 8 },
  cardName: { fontFamily: fonts.bold, fontSize: 18, lineHeight: 25, color: colors.text },
  cardDates: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 18, color: colors.textSub },

  steps: { marginTop: 36, paddingHorizontal: 12, paddingVertical: 10, gap: 7, borderRadius: 11, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.raised },
  step: { height: 34, flexDirection: 'row', alignItems: 'center', gap: 8 },
  stepMark: { width: 20, height: 20, alignItems: 'center', justifyContent: 'center' },
  doneMark: { width: 20, height: 20, borderRadius: 10, backgroundColor: colors.primarySoft, alignItems: 'center', justifyContent: 'center' },
  dot: { width: 8, height: 8, borderRadius: 4, backgroundColor: colors.gray500 },
  stepLabel: { flex: 1, fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.text },
  stepLabelOn: { fontFamily: fonts.semibold, color: colors.green700 },
  stepState: { fontFamily: fonts.medium, fontSize: 12, lineHeight: 16, color: colors.textSub },
});
