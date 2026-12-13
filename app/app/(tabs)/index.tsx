import { useRouter } from 'expo-router';
import { useEffect, useState } from 'react';
import { Image, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { ActivityCard } from '@/components/ActivityCard';
import { AppBar } from '@/components/AppBar';
import { Button } from '@/components/Button';
import { EndCultivationSheet } from '@/components/EndCultivationSheet';
import { EndedCultivationCard } from '@/components/EndedCultivationCard';
import { MethodSheet } from '@/components/MethodSheet';
import { TodayCard } from '@/components/TodayCard';
import { Chevron } from '@/components/Icon';
import { ListRow } from '@/components/ListRow';
import { NextKitLink } from '@/components/NextKitLink';
import { colors, fonts } from '@/config/theme';
import { useAuth } from '@/hooks/useAuth';
import { useActivityRecommendation } from '@/hooks/useActivityRecommendation';
import { useAlbum, useCultivation, usePastCultivations } from '@/hooks/useCultivation';
import { useOpenRecord } from '@/hooks/useOpenRecord';
import { usePhotoUrls } from '@/hooks/usePhotoUrls';
import { useRecentRecords } from '@/hooks/useRecentRecords';
import { useSavedRecordsState } from '@/hooks/useSavedRecords';
import { useToday } from '@/hooks/useToday';
import { useUser } from '@/hooks/useUser';
import { displayStep, finishedAt, nextScheduleTitle, plantedDay, stepGuide, stepHeadline, stepNumber, stepTitle } from '@/services/cultivation';
import { kitImage } from '@/services/kits';
import { stepImage } from '@/services/stepImages';
import { formatMonthDay } from '@/services/kst';
import { coverPath } from '@/services/records';
import { rememberActivityQuestion } from '@/services/recordQuestion';
import { growthSituation, situationCopy } from '@/services/situation';
import type { CultivationDoc } from '@/types/cultivation';

// S4 홈 (02-ux.md). 재배 카드와 오늘의 가이드는 재배 문서에서 만든다.
// TODO(docs): 가이드가 "조금 더 기다려 봐요"로 바뀌는 기준(예상 시기)은 템플릿에 날짜가 없어 아직 적용하지 않는다.
// 가족 활동 추천(PR #5)은 재배 가이드와 문구·데이터를 따로 쓴다. 가이드는 템플릿 schedule의 guides/questions, 활동 카드는 서버가 만든 추천이다.
// 2026-12-13 개편(02-ux.md S4): ① 재배 정보 + 오늘의 재배 가이드(한 카드) → ② 오늘 아이와 함께 → ③ 최근 기록.
// TODO(docs): 초안 외 상태(분석 중·다시 찍기·실패)의 홈 줄 문구는 시안에 없어 "작성 중인 기록"으로 임시로 둔다.
// TODO(docs): 새 시안의 "첫 일기를 남겼어요"(씨앗 심은 날 첫 기록 뒤)와 "새 재배" 홈 상태는 기록 API·문서가 정해지면 만든다.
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
          past[0].data.status === 'ended' ? <EndedHome uid={user?.uid} id={past[0].id} cultivation={past[0].data} /> : <PostHarvest uid={user?.uid} id={past[0].id} cultivation={past[0].data} who={who} />
        ) : activeId && !loading ? (
          <Text style={styles.empty}>재배 정보를 불러오지 못했어요. 잠시 후 다시 열어 주세요.</Text>
        ) : null}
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
  const [menu, setMenu] = useState(false);
  const [methodOpen, setMethodOpen] = useState(false);
  // 지금 상태(05-agent.md): 최근 기록을 불러온 뒤에만 계산한다.
  const situation = records ? growthSituation(cultivation, today, records[0]?.data.record_date) : null;
  const copy = situation ? situationCopy(situation, cultivation) : null;
  // 상태가 바뀌면(단계·상황·마지막 기록일) 같은 날이라도 가족 활동을 다시 묻는다
  const stateKey = situation ? `${situation.step}.${situation.code ?? 'none'}.${records?.[0]?.data.record_date ?? '-'}` : result === 'failed' ? `${step}.unknown` : '';
  const activity = useActivityRecommendation(uid, cid, today, stateKey); // null이면 질문만 보여 준다(심은 날 전·종료·실패)
  const method = copy?.method;
  const methodTitle = copy?.methodTitle;
  const question = activity?.childQuestion || copy?.question || guide?.question || '';
  // S7 "오늘 아이와 나눈 질문"이 같은 재배·날짜·단계일 때만 다시 보여 줄 수 있게 이 기기에 기억해 둔다 (services/recordQuestion.ts)
  const childQuestion = activity?.childQuestion;
  const memoStep = situation?.step;
  useEffect(() => {
    if (uid && cid && memoStep && childQuestion) rememberActivityQuestion(uid, { cid, date: today, step: memoStep, question: childQuestion });
  }, [uid, cid, today, memoStep, childQuestion]);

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

      <TodayCard
        image={stepImage(step, cultivation.plant_type)}
        plantName={cultivation.plant_name}
        day={plantedDay(cultivation, today)}
        progress={stepNumber(step)}
        stepName={title}
        headline={copy?.headline ?? stepHeadline(step, title)}
        guide={copy?.guide ?? guide?.guide ?? ''}
        // 강조 버튼은 하나만: 방법이 있으면 [방법 보기], 없으면 [오늘의 모습 기록하기](촬영 버튼과 같음)
        buttonLabel={method && methodTitle ? `${methodTitle} 보기` : '오늘의 모습 기록하기'}
        onButton={method && methodTitle ? () => setMethodOpen(true) : () => router.push('/capture')}
        next={copy ? copy.next : nextScheduleTitle(cultivation, step)}
        onRoadmap={() => router.push('/roadmap')}
        onMenu={cid ? () => setMenu(true) : undefined}
      />
      {cid && <EndCultivationSheet visible={menu} cid={cid} onClose={() => setMenu(false)} />}
      {method && methodTitle && <MethodSheet visible={methodOpen} title={methodTitle} method={method} onClose={() => setMethodOpen(false)} />}

      {/* ② 오늘 아이와 함께: 추천이 있으면 활동, 없으면 지금 상태·단계의 질문만 */}
      {!!question && <ActivityCard title={activity?.title} description={activity?.description} question={question} />}

      {/* ④ 단계 이후 노출 (02-ux.md) */}
      {stepNumber(step) >= 4 && <Button label="수확했어요" variant="secondary" onPress={() => router.push({ pathname: '/harvest', params: { cid } })} />}

      <View style={styles.recent}>
        <View style={styles.recentHead}>
          <Text style={styles.sectionTitle}>최근 기록</Text>
          <Pressable onPress={() => router.push({ pathname: '/then-now', params: { cid } })} accessibilityRole="link" accessibilityLabel="그때와 지금" style={styles.recentLink}>
            <Text style={styles.recentLinkText}>그때와 지금</Text>
            <Chevron />
          </Pressable>
        </View>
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
                onPress={() => router.push({ pathname: '/record/detail/[id]', params: { id: r.id } })}
              />
            ))}
          </View>
        )}
      </View>

      {/* 재배 중에도 추천만 받아 볼 수 있다(새 재배는 이 재배를 마친 뒤). ⋮ 메뉴에서도 열 수 있지만 눈에 띄는 자리에 한 줄을 둔다.
          첫 화면에 최근 기록(최대 3개)이 먼저 보이도록 최근 기록 바로 아래에 둔다. TODO(docs): 시안에 없는 한 줄이다. */}
      <NextKitLink />
    </>
  );
}

// 수확 없이 끝낸 재배가 가장 최근일 때 (Figma "S4 홈 · 수확 없이 재배를 마쳤어요"): 앨범 없이 [새 재배 시작]과 저장한 기록 목록으로 가는 카드를 보여 준다.
// 저장한 기록이 하나도 없으면 카드 대신 "아직 남긴 기록이 없어요."를 둔다.
function EndedHome({ uid, id, cultivation }: { uid?: string; id: string; cultivation: CultivationDoc }) {
  const router = useRouter();
  const { records } = useSavedRecordsState(uid, id);
  const count = records?.length;
  return (
    <View style={styles.ended}>
      <Text style={styles.endedLine}>{`${cultivation.plant_name} · ${formatMonthDay(finishedAt(cultivation))} 종료`}</Text>
      <Text style={styles.endedTitle}>이번 재배를 마쳤어요</Text>
      <Text style={styles.endedSub}>{count ? '저장한 사진과 일기는 지난 재배에 남아 있어요.' : '원할 때 새 재배를 시작할 수 있어요.'}</Text>
      <View style={{ marginTop: 10 }}>
        <Button label="새 재배 시작" onPress={() => router.push('/start')} />
      </View>
      <NextKitLink />
      <View style={styles.endedDivider} />
      <Text style={styles.endedSection}>지난 재배</Text>
      {count === 0 ? <Text style={styles.empty}>아직 남긴 기록이 없어요.</Text> : <EndedCultivationCard cultivation={cultivation} count={count} onPress={() => router.push({ pathname: '/past/[cid]', params: { cid: id } })} />}
    </View>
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

      <Pressable onPress={() => router.push(status === 'done' ? { pathname: '/album/[cid]', params: { cid: id } } : { pathname: '/harvest', params: { cid: id } })} accessibilityRole="button" accessibilityLabel={`${who}의 ${cultivation.plant_name} 이야기, ${text.sub}`} style={styles.album}>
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
        <NextKitLink />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  ended: { gap: 8 },
  endedLine: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.textSub },
  endedTitle: { fontFamily: fonts.bold, fontSize: 28, lineHeight: 36, color: colors.text },
  endedSub: { fontFamily: fonts.regular, fontSize: 15, lineHeight: 22, color: colors.textSub },
  endedDivider: { height: 1, marginTop: 10, backgroundColor: colors.line },
  endedSection: { marginTop: 4, fontFamily: fonts.bold, fontSize: 17, lineHeight: 26, color: colors.text },
  safe: { flex: 1, backgroundColor: colors.raised },
  scroll: { flex: 1, backgroundColor: colors.raised },
  // 아래 40은 촬영 버튼이 하단 바 위로 겹치는 자리(30)와 여백이다.
  content: { paddingTop: 16, paddingHorizontal: 24, paddingBottom: 40, gap: 15 },
  empty: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.textSub },

  draft: { height: 49, borderRadius: 8, backgroundColor: colors.surface, flexDirection: 'row', alignItems: 'center', paddingLeft: 10, paddingRight: 8, gap: 11 },
  draftBar: { width: 3, height: 28, borderRadius: 1.5, backgroundColor: colors.green800 },
  draftTexts: { flex: 1 },
  draftTitle: { fontFamily: fonts.bold, fontSize: 15, lineHeight: 21, color: colors.green800 },
  draftSub: { fontFamily: fonts.medium, fontSize: 11, lineHeight: 17, color: colors.textSub },

  recent: { gap: 8 },
  recentHead: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  recentLink: { minHeight: 36, flexDirection: 'row', alignItems: 'center', gap: 2 },
  recentLinkText: { fontFamily: fonts.semibold, fontSize: 13, lineHeight: 19, color: colors.green800 },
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
