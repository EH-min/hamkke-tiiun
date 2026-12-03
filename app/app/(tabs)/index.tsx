import { useRouter } from 'expo-router';
import { Image, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { AppBar } from '@/components/AppBar';
import { Button } from '@/components/Button';
import { CultivationCard } from '@/components/CultivationCard';
import { GuideCard } from '@/components/GuideCard';
import { Chevron } from '@/components/Icon';
import { ListRow } from '@/components/ListRow';
import { colors, fonts } from '@/config/theme';
import { useAuth } from '@/hooks/useAuth';
import { useAlbum, useCultivation, usePastCultivations } from '@/hooks/useCultivation';
import { useOpenRecord } from '@/hooks/useOpenRecord';
import { usePhotoUrls } from '@/hooks/usePhotoUrls';
import { useRecentRecords } from '@/hooks/useRecentRecords';
import { useToday } from '@/hooks/useToday';
import { useUser } from '@/hooks/useUser';
import { signOut } from '@/services/auth';
import { displayStep, plantedDay, stepGuide, stepHeadline, stepIcon, stepNumber, stepTitle } from '@/services/cultivation';
import { kitImage } from '@/services/kits';
import { formatMonthDay } from '@/services/kst';
import type { CultivationDoc } from '@/types/cultivation';
import type { RecordDoc } from '@/types/record';

// S4 홈 (02-ux.md). 재배 카드와 오늘의 가이드는 재배 문서에서 만든다.
// TODO(docs): 이동 대상 화면(S5 로드맵, S13 그때와 지금, S9 기록 상세, S10 재배 완료, S11 앨범)이 생기면 onPress를 연결한다.
// TODO(docs): 가이드가 "조금 더 기다려 봐요"로 바뀌는 기준(예상 시기)은 템플릿에 날짜가 없어 아직 적용하지 않는다.
// TODO(docs): 백엔드 PR #5(가족 활동 추천)와 가이드의 관계가 정해지면 가이드 출처를 바꾼다. 지금은 템플릿 schedule의 guides/questions다.
// TODO(docs): 초안 외 상태(분석 중·다시 찍기·실패)의 홈 줄 문구는 시안에 없어 "작성 중인 기록"으로 임시로 둔다.
// TODO(docs): 새 시안의 "첫 일기를 남겼어요"(씨앗 심은 날 첫 기록 뒤)와 "새 재배" 홈 상태는 기록 API·문서가 정해지면 만든다.
const todo = () => {};

// 대표 사진 = usable 사진만 남긴 배열의 cover_index번째 (04-api.md)
const coverPath = (r: RecordDoc): string | undefined => r.photos.filter((p) => p.usable !== false)[r.cover_index ?? 0]?.path;

export default function HomeScreen() {
  const { user } = useAuth();
  const { user: profile } = useUser(user?.uid);
  const activeId = profile?.active_cultivation_id;
  const { loading, cultivation } = useCultivation(user?.uid, activeId);
  const { past } = usePastCultivations(user?.uid, !activeId);
  const who = profile?.call_name ?? '아이';

  return (
    <SafeAreaView style={styles.safe} edges={['top']}>
      <AppBar title="함께틔운" />
      <ScrollView style={styles.scroll} contentContainerStyle={styles.content}>
        {cultivation ? (
          <ActiveHome uid={user?.uid} cid={activeId} cultivation={cultivation} />
        ) : !activeId && past[0] ? (
          <PostHarvest uid={user?.uid} id={past[0].id} cultivation={past[0].data} who={who} />
        ) : activeId && !loading ? (
          <Text style={styles.empty}>재배 정보를 불러오지 못했어요. 잠시 후 다시 열어 주세요.</Text>
        ) : null}

        {/* TODO(docs): 로그아웃은 S12 마이로 옮기고 이 링크는 지운다. 마이가 생기기 전까지 세션을 끝낼 방법으로 모든 빌드에 둔다. */}
        <Pressable onPress={() => signOut()} accessibilityRole="button" accessibilityLabel="로그아웃">
          <Text style={styles.devLink}>로그아웃</Text>
        </Pressable>
      </ScrollView>
    </SafeAreaView>
  );
}

function ActiveHome({ uid, cid, cultivation }: { uid?: string; cid?: string; cultivation: CultivationDoc }) {
  const router = useRouter();
  const today = useToday();
  const step = displayStep(cultivation, today);
  const guide = stepGuide(cultivation, step);
  const open = useOpenRecord(uid, cid); // 저장하지 않은 기록이 있으면 S7로 돌아갈 수 있다
  const result = useRecentRecords(uid, cid); // null이면 불러오는 중
  const records = Array.isArray(result) ? result : null;
  const photos = records?.map((r) => coverPath(r.data)) ?? [];
  const urls = usePhotoUrls(photos.filter((p): p is string => !!p));
  const title = stepTitle(cultivation, step) ?? '';

  return (
    <>
      {(open ?? []).map((o) => (
        <Pressable
          key={o.id}
          onPress={() => router.push({ pathname: '/record/[id]', params: { id: o.id } })}
          accessibilityRole="button"
          accessibilityLabel={`${formatMonthDay(o.data.record_date)} ${o.data.status === 'draft' ? '초안 도착, 일기 이어 쓰기' : '작성 중인 기록, 이어서 확인하기'}`}
          style={styles.draft}
        >
          <View style={styles.draftBar} />
          <View style={styles.draftTexts}>
            <Text style={styles.draftTitle}>{o.data.status === 'draft' ? '초안 도착' : '작성 중인 기록'}</Text>
            <Text style={styles.draftSub}>{`${formatMonthDay(o.data.record_date)} · ${o.data.status === 'draft' ? '일기 이어 쓰기' : '이어서 확인하기'}`}</Text>
          </View>
          <Chevron />
        </Pressable>
      ))}

      {guide && (
        <GuideCard
          headline={stepHeadline(step, title)}
          guide={guide.guide}
          question={guide.question}
          // 저장한 기록도, 이어 쓸 기록도 없다는 것을 두 조회가 모두 성공해서 알았을 때만 "첫 사진 찍기". 불러오는 중이거나 실패했으면 "지금 찍기"로 둔다.
          buttonLabel={records?.length === 0 && open?.length === 0 ? '첫 사진 찍기' : '지금 찍기'}
          onCapture={() => router.push('/capture')}
        />
      )}

      <CultivationCard
        icon={stepIcon(step)}
        plantName={cultivation.plant_name}
        subtitle={`${formatMonthDay(cultivation.planted_at)}에 심음 · ${plantedDay(cultivation, today)}일째`}
        progress={stepNumber(step)}
        stepName={title}
        onRoadmap={todo}
        onCompare={todo}
      />

      {/* ④ 단계 이후 노출 (02-ux.md) */}
      {stepNumber(step) >= 4 && <Button label="수확했어요" variant="secondary" onPress={todo} />}

      <View style={styles.recent}>
        <Text style={styles.sectionTitle}>최근 기록</Text>
        {result === 'failed' ? (
          <Text style={styles.empty}>최근 기록을 불러오지 못했어요.</Text>
        ) : records && records.length === 0 ? (
          <Text style={styles.empty}>아직 남긴 기록이 없어요.</Text>
        ) : (
          <View style={styles.rows}>
            {(records ?? []).map((r, i) => (
              <ListRow
                key={r.id}
                title={r.data.final_text?.trim() || '일기'}
                subtitle={[formatMonthDay(r.data.record_date), r.data.kind === 'free' ? '✿ 자유 기록' : r.data.step && stepTitle(cultivation, r.data.step)].filter(Boolean).join(' · ')}
                image={photos[i] && urls[photos[i]] ? { uri: urls[photos[i]] } : null}
              />
            ))}
            {/* TODO(docs): S9 기록 상세가 생기면 행에 onPress를 연결한다. 그 전에는 눌러도 동작하지 않는 행이라 화살표를 보이지 않는다. */}
          </View>
        )}
      </View>
    </>
  );
}

// 진행 중인 재배가 없고 지난 재배가 있을 때(수확 직후 포함): 가장 최근에 수확한 재배의 앨범 상태 + 새 재배 시작.
// 둘 다 없을 때는 루트 레이아웃이 S3으로 보낸다.
// TODO(docs): 앨범이 없거나 building인데 작업 기한(dispatch_lease_until)이 지난 경우("시간이 오래 걸리고 있어요")는 이 화면에서 아직 나누지 않는다.
function PostHarvest({ uid, id, cultivation, who }: { uid?: string; id: string; cultivation: CultivationDoc; who: string }) {
  const router = useRouter();
  const status = useAlbum(uid, id)?.status ?? 'building';
  const end = formatMonthDay(cultivation.harvested_at ?? cultivation.planted_at);
  const photo = kitImage(cultivation.kit_id); // TODO(docs): 앨범 표지 사진(Storage) 연결 전까지 키트 사진을 쓴다
  const text = {
    building: { headline: '앨범을 만들고 있어요', sub: '사진과 일기를 모으고 있어요', helper: '완성되면 여기에서 펼쳐 볼 수 있어요.' },
    done: { headline: '그림책 앨범이 완성됐어요', sub: `${formatMonthDay(cultivation.planted_at)} – ${end}`, helper: '' },
    failed: { headline: '앨범을 만들지 못했어요', sub: '다시 만들 수 있어요', helper: '저장한 사진과 일기는 계속 볼 수 있어요.' },
  }[status];

  return (
    <View>
      <Text style={styles.harvestLine}>{`${cultivation.plant_name} · ${end} 수확`}</Text>
      <Text style={styles.harvestHeadline}>{text.headline}</Text>

      <Pressable onPress={todo} accessibilityRole="button" accessibilityLabel={`${who}의 ${cultivation.plant_name} 이야기, ${text.sub}`} style={styles.album}>
        {photo ? (
          <Image source={photo} style={styles.albumPhoto} accessibilityIgnoresInvertColors />
        ) : (
          <View style={[styles.albumPhoto, { backgroundColor: colors.surface }]} />
        )}
        <View style={styles.albumTexts}>
          <Text style={styles.albumTitle}>{`${who}의 ${cultivation.plant_name} 이야기`}</Text>
          <Text style={[styles.albumSub, status === 'failed' && { color: colors.tomatoText }]}>{text.sub}</Text>
        </View>
        <Chevron />
      </Pressable>
      {!!text.helper && <Text style={styles.helper}>{text.helper}</Text>}

      <View style={styles.next}>
        <Text style={styles.nextTitle}>다음 재배</Text>
        <Button label="새 재배 시작" variant="secondary" onPress={() => router.push('/start')} />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.raised },
  scroll: { flex: 1, backgroundColor: colors.raised },
  // 아래 40은 촬영 버튼이 하단 바 위로 겹치는 자리(30)와 여백이다.
  content: { paddingTop: 16, paddingHorizontal: 24, paddingBottom: 40, gap: 15 },
  empty: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.textSub },
  devLink: { fontFamily: fonts.regular, fontSize: 12, color: colors.textSub, paddingVertical: 12, textAlign: 'center' },

  draft: { height: 49, borderRadius: 8, backgroundColor: colors.surface, flexDirection: 'row', alignItems: 'center', paddingLeft: 10, paddingRight: 8, gap: 11 },
  draftBar: { width: 3, height: 28, borderRadius: 1.5, backgroundColor: colors.green800 },
  draftTexts: { flex: 1 },
  draftTitle: { fontFamily: fonts.bold, fontSize: 15, lineHeight: 21, color: colors.green800 },
  draftSub: { fontFamily: fonts.medium, fontSize: 11, lineHeight: 17, color: colors.textSub },

  recent: { gap: 8 },
  sectionTitle: { fontFamily: fonts.bold, fontSize: 18, lineHeight: 24, color: colors.text },
  rows: { gap: 5 },

  harvestLine: { marginTop: 3, fontFamily: fonts.semibold, fontSize: 13, lineHeight: 19, color: colors.textSub },
  harvestHeadline: { marginTop: 5, fontFamily: fonts.bold, fontSize: 27, lineHeight: 38, color: colors.text },
  album: { marginTop: 26, height: 103, borderRadius: 10, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.raised, flexDirection: 'row', alignItems: 'center', paddingLeft: 11, paddingRight: 12, gap: 11 },
  albumPhoto: { width: 76, height: 76, borderRadius: 8 },
  albumTexts: { flex: 1, gap: 10 },
  albumTitle: { fontFamily: fonts.bold, fontSize: 16, lineHeight: 22, color: colors.text },
  albumSub: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.textSub },
  helper: { marginTop: 17, fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.textSub },
  next: { marginTop: 36, paddingTop: 21, borderTopWidth: 1, borderTopColor: colors.line, gap: 13 },
  nextTitle: { fontFamily: fonts.bold, fontSize: 17, lineHeight: 23, color: colors.text },
});
