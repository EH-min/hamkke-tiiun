import { useRouter } from 'expo-router';
import { Image, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { AppBar } from '@/components/AppBar';
import { Button } from '@/components/Button';
import { Chevron } from '@/components/Icon';
import { colors, fonts } from '@/config/theme';
import { useAuth } from '@/hooks/useAuth';
import { useAlbumState, useCultivation, usePastCultivations } from '@/hooks/useCultivation';
import { usePhotoUrls } from '@/hooks/usePhotoUrls';
import { useSavedRecords } from '@/hooks/useSavedRecords';
import { useToday } from '@/hooks/useToday';
import { useUser } from '@/hooks/useUser';
import { displayStep, stepTitle } from '@/services/cultivation';
import { kitImage } from '@/services/kits';
import { formatDot } from '@/services/kst';
import type { CultivationDoc } from '@/types/cultivation';

// S11 앨범 탭 (02-ux.md): 재배 중이면 "재배가 끝나면 앨범이 만들어져요" + 지금 재배 카드 + [달력에서 기록 보기], 아래에 지난 앨범 목록.
// 진행 중인 재배가 없으면 지난 앨범 목록이 본문이다. 앨범 카드는 앨범 문서의 status를 따른다 (done → 그림책, building·failed → S10).
// TODO(docs): 앨범 카드 사진은 앨범이 done이면 표지 사진, 아니면 키트 사진이다.
export default function AlbumTab() {
  const router = useRouter();
  const { user } = useAuth();
  const { user: profile } = useUser(user?.uid);
  const activeId = profile?.active_cultivation_id;
  const { past: finished } = usePastCultivations(user?.uid, true);
  const past = finished.filter((p) => p.data.status === 'done'); // 수확 없이 끝낸 재배(ended)는 앨범이 없어서 마이의 지난 재배에서 본다
  const who = profile?.call_name ?? '아이';

  return (
    <SafeAreaView style={styles.safe} edges={['top']}>
      <AppBar title="앨범" />
      <ScrollView style={styles.scroll} contentContainerStyle={styles.body}>
        {activeId ? (
          <>
            <Text style={styles.title}>{'재배가 끝나면\n앨범이 만들어져요'}</Text>
            <Text style={styles.sub}>{`${who}와 남긴 기록을 모아\n우리만의 그림책으로 엮어요.`}</Text>
            <ActiveCard uid={user?.uid} cid={activeId} />
            <Button label="달력에서 기록 보기" variant="secondary" onPress={() => router.push('/calendar')} />
            <View style={styles.divider} />
            <Text style={styles.section}>지난 앨범</Text>
            {past.length === 0 ? <Text style={styles.sub}>지난 앨범이 아직 없어요.</Text> : <Rows uid={user?.uid} past={past} who={who} />}
          </>
        ) : (
          <>
            <Text style={[styles.title, { fontSize: 27, lineHeight: 37 }]}>{`${who}와 기른 이야기`}</Text>
            <Text style={styles.sub}>재배를 마칠 때 만든 그림책을 다시 볼 수 있어요.</Text>
            {past.length === 0 ? <Text style={styles.sub}>지난 앨범이 아직 없어요.</Text> : <Rows uid={user?.uid} past={past} who={who} />}
          </>
        )}
      </ScrollView>
    </SafeAreaView>
  );
}

function ActiveCard({ uid, cid }: { uid?: string; cid: string }) {
  const { cultivation } = useCultivation(uid, cid);
  const records = useSavedRecords(uid, cid);
  const today = useToday();
  if (!cultivation) return null;
  const photo = kitImage(cultivation.kit_id);
  const step = stepTitle(cultivation, displayStep(cultivation, today)) ?? '';
  return (
    <View style={styles.active}>
      {photo ? <Image source={photo} style={styles.activePhoto} accessibilityIgnoresInvertColors /> : <View style={[styles.activePhoto, { backgroundColor: colors.line }]} />}
      <View style={{ gap: 6, flex: 1 }}>
        <Text style={styles.cardTitle}>{cultivation.plant_name}</Text>
        <Text style={styles.cardSub}>{`${step} · 기록 ${records?.length ?? 0}개`}</Text>
      </View>
    </View>
  );
}

function Rows({ uid, past, who }: { uid?: string; past: { id: string; data: CultivationDoc }[]; who: string }) {
  return (
    <View style={{ gap: 12 }}>
      {past.map((p) => (
        <PastAlbum key={p.id} uid={uid} id={p.id} cultivation={p.data} who={who} />
      ))}
    </View>
  );
}

// 지난 재배 하나의 앨범 카드. 완성(done)은 그림책, 만드는 중·실패는 S10에서 이어 간다.
function PastAlbum({ uid, id, cultivation, who }: { uid?: string; id: string; cultivation: CultivationDoc; who: string }) {
  const router = useRouter();
  const { loading, album } = useAlbumState(uid, id);
  const status = album?.status ?? 'building';
  const cover = status === 'done' ? (album?.cover_plant?.first ?? album?.cover_child?.first) : undefined;
  const urls = usePhotoUrls(cover ? [cover] : []);
  const kit = kitImage(cultivation.kit_id);
  const source = cover && urls[cover] ? { uri: urls[cover] } : kit;
  const count = (album?.chapters ?? []).reduce((n, c) => n + c.record_ids.length, 0);
  // 앨범 문서를 받기 전에는 상태를 단정하지 않는다
  const sub = loading ? '' : {
    done: `${formatDot(cultivation.planted_at)} – ${formatDot(cultivation.harvested_at ?? cultivation.planted_at)} · 기록 ${count}개`,
    building: '앨범을 만들고 있어요',
    failed: '만들지 못했어요 · 다시 만들기',
  }[status];
  const open = () => loading || (status === 'done' ? router.push({ pathname: '/album/[cid]', params: { cid: id } }) : router.push({ pathname: '/harvest', params: { cid: id } }));

  return (
    <Pressable onPress={open} accessibilityRole="button" accessibilityLabel={`${who}의 ${cultivation.plant_name} 이야기, ${sub}`} style={styles.card}>
      {source ? <Image source={source} style={styles.cardPhoto} accessibilityIgnoresInvertColors /> : <View style={[styles.cardPhoto, { backgroundColor: colors.surface }]} />}
      <View style={{ flex: 1, gap: 4 }}>
        <Text style={styles.cardTitle} numberOfLines={1}>{`${who}의 ${cultivation.plant_name} 이야기`}</Text>
        <Text style={[styles.cardSub, status === 'failed' && { color: colors.sunText }]} numberOfLines={1}>
          {sub}
        </Text>
      </View>
      <Chevron />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.raised },
  scroll: { flex: 1, backgroundColor: colors.raised },
  // 아래 40은 촬영 버튼이 하단 바 위로 겹치는 자리다
  body: { paddingHorizontal: 24, paddingTop: 31, paddingBottom: 40, gap: 16 },
  title: { fontFamily: fonts.bold, fontSize: 28, lineHeight: 38, color: colors.text },
  sub: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 21, color: colors.textSub },
  divider: { height: 1, backgroundColor: colors.line },
  section: { fontFamily: fonts.bold, fontSize: 17, lineHeight: 24, color: colors.text },

  active: { flexDirection: 'row', alignItems: 'center', gap: 14, padding: 14, borderRadius: 12, backgroundColor: colors.surface },
  activePhoto: { width: 72, height: 60, borderRadius: 6 },
  card: { minHeight: 90, paddingVertical: 10, flexDirection: 'row', alignItems: 'center', gap: 14, paddingHorizontal: 14, borderRadius: 11, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.raised },
  cardPhoto: { width: 62, height: 62, borderRadius: 6 },
  cardTitle: { fontFamily: fonts.bold, fontSize: 15, lineHeight: 21, color: colors.text },
  cardSub: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 18, color: colors.textSub },
});
