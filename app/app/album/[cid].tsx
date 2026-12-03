import { useLocalSearchParams, useRouter } from 'expo-router';
import { useEffect, useState } from 'react';
import { Image, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { AppBar } from '@/components/AppBar';
import { Button } from '@/components/Button';
import { Icon } from '@/components/Icon';
import { colors, fonts } from '@/config/theme';
import { useAuth } from '@/hooks/useAuth';
import { useAlbumState, useCultivation } from '@/hooks/useCultivation';
import { useAlbumEdgePhotos } from '@/hooks/useAlbumEdgePhotos';
import { usePhotoStatus } from '@/hooks/usePhotoUrls';
import { useUser } from '@/hooks/useUser';
import { stepTitle } from '@/services/cultivation';
import { formatMonthDay } from '@/services/kst';
import type { AlbumChapter, AlbumDoc } from '@/types/album';
import type { CultivationDoc } from '@/types/cultivation';

// S11 완성 앨범 "그림책" (02-ux.md): 표지 → 챕터(로드맵 단계)마다 한 페이지 → 마지막 장 첫날·수확 날 비교.
// 챕터 페이지는 책 옆 책갈피 탭으로 아이의 시선 / 식물의 성장 사진·글을 바꿔 본다.
// TODO(docs): 식물 클로즈업이 4장 이상일 때 표지가 플립북(사진이 빠르게 바뀜)으로 시작하는 연출과 [이미지로 공유]는 다음 PR이다. 지금 표지는 정지 표지다.
// TODO(docs): 이전·다음 장 버튼 이름(시안의 "수확 장", "성장 비교")과 번외 페이지의 "n / N" 대신 "번외" 표시는 정해진 규칙이 없어 "이전 장"/"다음 장"/"성장 비교"로 단순화했다.
type Mode = 'child' | 'plant';
const PAPER = '#fbf9f4'; // 책 표지 종이색
const PAPER_LINE = '#e0dbd1';

export default function AlbumScreen() {
  const router = useRouter();
  const { cid } = useLocalSearchParams<{ cid: string }>();
  const { user } = useAuth();
  const { user: profile } = useUser(user?.uid);
  const { loading: cultivationLoading, cultivation } = useCultivation(user?.uid, cid);
  const { loading, album } = useAlbumState(user?.uid, cid);
  const who = profile?.call_name ?? '아이';
  const [page, setPage] = useState(-1); // -1 표지, 0.. 챕터, 마지막은 비교
  const [mode, setMode] = useState<Mode>('child');
  const home = () => router.replace('/');
  const back = () => (router.canGoBack() ? router.back() : home());

  // 아직 만드는 중이거나 실패한 앨범은 S10에서 본다
  const unfinished = !!album && album.status !== 'done';
  useEffect(() => {
    if (unfinished) router.replace({ pathname: '/harvest', params: { cid } });
  }, [unfinished, cid, router]);

  const baseStatus = usePhotoStatus(album ? albumPaths(album) : []);
  const [broken, setBroken] = useState<Record<string, true>>({});
  // 표지·챕터 사진 후보가 없거나, 있어도 모두 못 불러왔으면 담긴 기록의 첫·마지막 대표 사진으로 대신한다
  const base = album ? coverCandidates(album) : null;
  const failedBase = { ...baseStatus.failed, ...broken };
  const exhausted = (list: (string | undefined)[]) => !list.some((p) => p && !failedBase[p]);
  const needEdge = !!base && (exhausted(base.first) || exhausted(base.last));
  const edge = useAlbumEdgePhotos(user?.uid, album, needEdge);
  const edgeStatus = usePhotoStatus([edge.first, edge.last].filter((p): p is string => !!p));
  const ph: Ph = { urls: { ...baseStatus.urls, ...edgeStatus.urls }, failed: { ...failedBase, ...edgeStatus.failed }, edge, broken: (p) => setBroken((b) => ({ ...b, [p]: true })) };

  if (loading || cultivationLoading || unfinished) return <Frame title="앨범" onBack={back}><Text style={styles.sub}>앨범을 불러오는 중이에요.</Text></Frame>;
  if (!album || !cultivation) return <Frame title="앨범" onBack={back}><Text style={styles.sub}>앨범을 찾을 수 없어요.</Text></Frame>;

  const chapters = album.chapters;
  const total = chapters.length + 1; // 챕터 + 마지막 비교
  const count = chapters.reduce((n, c) => n + c.record_ids.length, 0);

  if (page < 0) return <Cover cultivation={cultivation} album={album} who={who} count={count} ph={ph} onBack={back} onOpen={() => setPage(0)} />;
  if (page >= chapters.length) {
    return <Compare cultivation={cultivation} album={album} ph={ph} index={page} total={total} canNew={!profile?.active_cultivation_id} onBack={back} onPrev={() => setPage(page - 1)} onNew={() => router.push('/start')} />;
  }
  return (
    <ChapterPage
      cultivation={cultivation}
      chapter={chapters[page]}
      mode={mode}
      onMode={setMode}
      ph={ph}
      index={page}
      total={total}
      nextIsCompare={page === chapters.length - 1}
      onBack={back}
      onPrev={() => setPage(page - 1)}
      onNext={() => setPage(page + 1)}
    />
  );
}

function albumPaths(a: AlbumDoc): string[] {
  const set = new Set<string>();
  for (const c of [a.cover_child, a.cover_plant]) if (c) [c.first, c.last].forEach((p) => set.add(p));
  for (const ch of a.chapters) [ch.child_photo, ch.plant_photo].forEach((p) => p && set.add(p));
  return [...set];
}

// urls·failed는 사진 주소 조회 결과, broken은 주소를 받았는데 이미지가 열리지 않을 때 알린다, edge는 사진이 없는 앨범의 대체 경로
type Ph = { urls: Record<string, string>; failed: Record<string, true>; broken: (path: string) => void; edge: { first?: string; last?: string } };

// 후보 경로 중 실제로 불러온 첫 사진. 앞선 후보가 아직 불러오는 중이면 기다리고(wait), 모두 못 불러왔으면 둘 다 없다.
function pick(candidates: (string | undefined)[], { urls, failed }: Ph): { uri?: string; path?: string; wait: boolean } {
  for (const p of candidates) {
    if (!p || failed[p]) continue;
    if (urls[p]) return { uri: urls[p], path: p, wait: false };
    return { wait: true };
  }
  return { wait: false };
}

// 표지·성장 비교의 첫날/마지막 날 사진 후보. 식물 클로즈업 → 아이 사진 → 첫·마지막 챕터의 사진 순이다.
// 서버는 클로즈업도 아이도 없으면 cover 필드 없이 done을 저장한다.
function coverCandidates(a: AlbumDoc, edge: { first?: string; last?: string } = {}): { first: (string | undefined)[]; last: (string | undefined)[] } {
  const shots = a.chapters.map((c) => c.child_photo ?? c.plant_photo).filter((p): p is string => !!p);
  return { first: [a.cover_plant?.first, a.cover_child?.first, shots[0], edge.first], last: [a.cover_plant?.last, a.cover_child?.last, shots[shots.length - 1], edge.last] };
}

function Frame({ title, children, onBack, right }: { title: string; children: React.ReactNode; onBack: () => void; right?: React.ReactNode }) {
  return (
    <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
      <AppBar title={title} variant="detail" onBack={onBack} />
      {right}
      <View style={styles.frame}>{children}</View>
    </SafeAreaView>
  );
}

// 표지: 식물 사진(없으면 아이 사진)의 첫날·마지막 날을 나란히 둔 정지 표지. 첫날과 마지막 날이 같으면 한 장짜리다.
function Cover({ cultivation, album, who, count, ph, onBack, onOpen }: { cultivation: CultivationDoc; album: AlbumDoc; who: string; count: number; ph: Ph; onBack: () => void; onOpen: () => void }) {
  const cand = coverCandidates(album, ph.edge);
  const first = pick(cand.first, ph);
  const last = pick(cand.last, ph);
  const single = !!first.uri && first.uri === last.uri;
  const end = cultivation.harvested_at ?? cultivation.planted_at;
  return (
    <Frame title="앨범" onBack={onBack}>
      <ScrollView showsVerticalScrollIndicator={false} contentContainerStyle={{ paddingBottom: 12 }}>
      <View style={styles.cover}>
        <View style={styles.binding} />
        <View style={styles.fold} />
        <View style={styles.coverPhotos}>
          <View style={{ flex: 1, gap: 6 }}>
            <Photo uri={first.uri} onBroken={() => first.path && ph.broken(first.path)} style={styles.coverPhoto} />
            <Text style={styles.coverLabel}>{single ? '' : '첫날'}</Text>
          </View>
          {!single && (
            <View style={{ flex: 1, gap: 6 }}>
              <Photo uri={last.uri} onBroken={() => last.path && ph.broken(last.path)} style={styles.coverPhoto} />
              <Text style={styles.coverLabel}>수확 날</Text>
            </View>
          )}
        </View>
        <View style={styles.coverTexts}>
          <Text style={styles.coverTitle}>{`${who}의\n${cultivation.plant_name} 이야기`}</Text>
          <Text style={styles.coverMeta}>{`${formatMonthDay(cultivation.planted_at)} – ${formatMonthDay(end)} · 기록 ${count}개`}</Text>
        </View>
      </View>
      </ScrollView>
      <Button label="펼쳐 보기" onPress={onOpen} />
    </Frame>
  );
}

function Photo({ uri, style, onBroken }: { uri?: string; style: object; onBroken?: () => void }) {
  return <View style={[style, { backgroundColor: colors.surface, overflow: 'hidden' }]}>{uri ? <Image source={{ uri }} onError={onBroken} style={StyleSheet.absoluteFill} accessibilityIgnoresInvertColors /> : null}</View>;
}

const dateText = (c: AlbumChapter) => (c.first_date === c.last_date ? formatMonthDay(c.first_date) : `${formatMonthDay(c.first_date)} ~ ${formatMonthDay(c.last_date)}`);

function ChapterPage({ cultivation, chapter, mode, onMode, ph, index, total, nextIsCompare, onBack, onPrev, onNext }: { cultivation: CultivationDoc; chapter: AlbumChapter; mode: Mode; onMode: (m: Mode) => void; ph: Ph; index: number; total: number; nextIsCompare: boolean; onBack: () => void; onPrev: () => void; onNext: () => void }) {
  // 식물 사진이 없는 챕터는 그 챕터 대표 사진(아이)으로, 둘 다 없으면 사진 자리 없이 글만 보여 준다 (02-ux.md)
  // 사진은 실제로 불러온 것을 기준으로 고른다: 고른 보기의 사진을 못 받으면 다른 보기의 사진으로, 둘 다 못 받으면 사진 자리를 지운다.
  const sel = pick(mode === 'plant' ? [chapter.plant_photo, chapter.child_photo] : [chapter.child_photo, chapter.plant_photo], ph);
  const photo = sel.uri || sel.wait;
  const text = mode === 'plant' ? (chapter.plant_text ?? chapter.child_text) : (chapter.child_text ?? chapter.plant_text);
  const title = chapter.step === 'extra' ? '번외 · 자유 기록' : (stepTitle(cultivation, chapter.step) ?? chapter.step);
  const uri = sel.uri;

  return (
    <Frame title="그림책" onBack={onBack}>
      <View style={styles.tabs}>
        {(['child', 'plant'] as const).map((m) => (
          <Pressable key={m} onPress={() => onMode(m)} accessibilityRole="tab" accessibilityState={{ selected: mode === m }} style={[styles.tab, mode === m && styles.tabOn]}>
            <Text style={[styles.tabText, mode === m && { color: colors.raised }]}>{m === 'child' ? '아이의 시선' : '식물의 성장'}</Text>
          </Pressable>
        ))}
      </View>
      <ScrollView showsVerticalScrollIndicator={false} contentContainerStyle={{ paddingBottom: 12 }}>
        {!!photo && (
          <View>
            <Photo uri={uri} onBroken={() => sel.path && ph.broken(sel.path)} style={styles.pagePhoto} />
            <View style={styles.flipZones}>
              <Pressable style={{ flex: 1 }} onPress={onPrev} disabled={index === 0} accessibilityLabel="이전 장" />
              <Pressable style={{ flex: 1 }} onPress={onNext} accessibilityLabel="다음 장" />
            </View>
          </View>
        )}
        <Text style={styles.pageDate}>{dateText(chapter)}</Text>
        <Text style={styles.pageTitle}>{title}</Text>
        {!!text && <Text style={styles.pageText}>{text}</Text>}
      </ScrollView>
      <Pager index={index} total={total} extra={chapter.step === 'extra'} prevOff={index === 0} onPrev={onPrev} nextLabel={nextIsCompare ? '성장 비교' : '다음 장'} onNext={onNext} />
    </Frame>
  );
}

function Pager({ index, total, extra, prevOff, onPrev, nextLabel, onNext }: { index: number; total: number; extra?: boolean; prevOff?: boolean; onPrev: () => void; nextLabel?: string; onNext?: () => void }) {
  return (
    <View>
      <View style={styles.rule} />
      <View style={styles.pager}>
        <Pressable onPress={onPrev} disabled={prevOff} accessibilityRole="button" style={[styles.pageBtn, prevOff && { opacity: 0.35 }]}>
          <Icon name="back" size={20} />
          <Text style={styles.prevText}>이전 장</Text>
        </Pressable>
        <Text style={styles.counter}>{extra ? '번외' : `${index + 1} / ${total}`}</Text>
        {onNext ? (
          <Pressable onPress={onNext} accessibilityRole="button" style={[styles.pageBtn, styles.nextBtn]}>
            <Text style={styles.nextText}>{nextLabel}</Text>
            <View style={{ transform: [{ scaleX: -1 }] }}>
              <Icon name="back" size={20} />
            </View>
          </Pressable>
        ) : (
          <View style={{ width: 96 }} />
        )}
      </View>
    </View>
  );
}

// 마지막 장: 첫날·수확 날 사진을 손잡이로 밀어 비교한다 (식물 클로즈업 우선, 없으면 아이 사진)
function Compare({ cultivation, album, ph, index, total, canNew, onBack, onPrev, onNew }: { cultivation: CultivationDoc; album: AlbumDoc; ph: Ph; index: number; total: number; canNew: boolean; onBack: () => void; onPrev: () => void; onNew: () => void }) {
  const [width, setWidth] = useState(0);
  const [pos, setPos] = useState(0.5);
  const end = cultivation.harvested_at ?? cultivation.planted_at;
  const set = (x: number) => width > 0 && setPos(Math.min(0.95, Math.max(0.05, x / width)));
  const cand = coverCandidates(album, ph.edge);
  const firstPick = pick(cand.first, ph);
  const lastPick = pick(cand.last, ph);
  const first = firstPick.uri;
  const last = lastPick.uri;

  return (
    <Frame title="그림책" onBack={onBack}>
      <ScrollView showsVerticalScrollIndicator={false} contentContainerStyle={{ gap: 10, paddingBottom: 12 }}>
        <Text style={styles.compareTitle}>이만큼 자랐어요</Text>
        <Text style={styles.compareSub}>손잡이를 밀거나 아래 버튼으로 비교해요.</Text>
        <View style={styles.compareLabels}>
          <Text style={styles.compareLabel}>{`첫날 · ${formatMonthDay(cultivation.planted_at)}`}</Text>
          <Text style={styles.compareLabel}>{`수확 날 · ${formatMonthDay(end)}`}</Text>
        </View>
        <View
          style={styles.slider}
          onLayout={(e) => setWidth(e.nativeEvent.layout.width)}
          onStartShouldSetResponder={() => true}
          onMoveShouldSetResponder={() => true}
          onResponderGrant={(e) => set(e.nativeEvent.locationX)}
          onResponderMove={(e) => set(e.nativeEvent.locationX)}
          accessibilityLabel="첫날과 수확 날 사진 비교 슬라이더"
        >
          <View pointerEvents="none" style={StyleSheet.absoluteFill}>
            {first ? <Image source={{ uri: first }} onError={() => firstPick.path && ph.broken(firstPick.path)} style={StyleSheet.absoluteFill} accessibilityIgnoresInvertColors /> : null}
            <View style={{ position: 'absolute', top: 0, bottom: 0, left: width * pos, right: 0, overflow: 'hidden' }}>
              {last ? <Image source={{ uri: last }} onError={() => lastPick.path && ph.broken(lastPick.path)} style={{ position: 'absolute', top: 0, bottom: 0, left: -width * pos, width }} accessibilityIgnoresInvertColors /> : null}
            </View>
            <View style={[styles.handleLine, { left: width * pos - 1 }]} />
            <View style={[styles.handle, { left: width * pos - 16 }]}>
              <Text style={styles.handleText}>‹ ›</Text>
            </View>
          </View>
        </View>
        <View style={styles.compareButtons}>
          <Pressable onPress={() => setPos(0.95)} accessibilityRole="button" style={styles.compareBtn}>
            <Text style={styles.compareBtnText}>첫날 더 보기</Text>
          </Pressable>
          <Pressable onPress={() => setPos(0.05)} accessibilityRole="button" style={styles.compareBtn}>
            <Text style={styles.compareBtnText}>수확 날 더 보기</Text>
          </Pressable>
        </View>
      </ScrollView>
      <Pager index={index} total={total} prevOff={false} onPrev={onPrev} />
      {canNew && <Button label="새 재배 시작" onPress={onNew} />}
    </Frame>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.raised },
  frame: { flex: 1, paddingHorizontal: 24, paddingTop: 8, paddingBottom: 12, gap: 12 },
  sub: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.textSub },

  cover: { minHeight: 475, borderRadius: 8, backgroundColor: PAPER, borderWidth: 1, borderColor: PAPER_LINE, overflow: 'hidden', shadowColor: '#2e2617', shadowOpacity: 0.12, shadowOffset: { width: 0, height: 7 }, shadowRadius: 10, elevation: 4 },
  binding: { position: 'absolute', left: -1, top: -1, bottom: -1, width: 4, backgroundColor: PAPER_LINE },
  fold: { position: 'absolute', left: 7, top: -1, bottom: -1, width: 1, backgroundColor: PAPER_LINE },
  coverPhotos: { flexDirection: 'row', gap: 6, marginTop: 14, marginLeft: 13, marginRight: 13 },
  coverPhoto: { height: 285, borderRadius: 5 },
  coverLabel: { fontFamily: fonts.semibold, fontSize: 12, lineHeight: 15, color: colors.textSub },
  // 제목이 길어 줄이 늘어도 기간 줄이 겹치지 않게 위아래로 쌓는다
  coverTexts: { marginTop: 12, marginHorizontal: 21, marginBottom: 28, gap: 21 },
  coverTitle: { fontFamily: fonts.bold, fontSize: 27, lineHeight: 37, color: colors.text },
  coverMeta: { fontFamily: fonts.medium, fontSize: 14, lineHeight: 20, color: colors.textSub },

  tabs: { flexDirection: 'row', justifyContent: 'flex-end', gap: 5 },
  tab: { width: 86, height: 44, borderRadius: 6, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.raised, alignItems: 'center', justifyContent: 'center' },
  tabOn: { backgroundColor: colors.green800, borderColor: colors.green800 },
  tabText: { fontFamily: fonts.bold, fontSize: 13, lineHeight: 18, color: colors.textSub },
  pagePhoto: { height: 278, borderRadius: 9 },
  flipZones: { position: 'absolute', left: 0, right: 0, top: 0, height: 278, flexDirection: 'row' },
  pageDate: { marginTop: 25, fontFamily: fonts.semibold, fontSize: 13, lineHeight: 20, color: colors.green800 },
  pageTitle: { marginTop: 6, fontFamily: fonts.bold, fontSize: 27, lineHeight: 38, color: colors.text },
  pageText: { marginTop: 13, fontFamily: fonts.regular, fontSize: 16, lineHeight: 27, color: colors.text },

  rule: { height: 1, backgroundColor: colors.line },
  pager: { height: 60, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  pageBtn: { width: 96, height: 44, borderRadius: 7, flexDirection: 'row', alignItems: 'center', gap: 2 },
  nextBtn: { backgroundColor: colors.surface, justifyContent: 'center', gap: 6 },
  prevText: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 19, color: colors.textSub },
  nextText: { fontFamily: fonts.bold, fontSize: 14, lineHeight: 19, color: colors.green800 },
  counter: { fontFamily: fonts.semibold, fontSize: 13, lineHeight: 18, color: colors.textSub },

  compareTitle: { marginTop: 12, fontFamily: fonts.bold, fontSize: 27, lineHeight: 38, color: colors.text },
  compareSub: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.textSub },
  compareLabels: { flexDirection: 'row', justifyContent: 'space-between' },
  compareLabel: { fontFamily: fonts.bold, fontSize: 13, lineHeight: 18, color: colors.green800 },
  slider: { height: 290, borderRadius: 9, backgroundColor: colors.surface, overflow: 'hidden' },
  handleLine: { position: 'absolute', top: 0, bottom: 0, width: 2, backgroundColor: colors.raised },
  handle: { position: 'absolute', top: 129, width: 32, height: 32, borderRadius: 16, backgroundColor: colors.raised, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: colors.line },
  handleText: { fontFamily: fonts.bold, fontSize: 12, color: colors.text },
  compareButtons: { flexDirection: 'row', gap: 8 },
  compareBtn: { flex: 1, height: 40, borderRadius: 8, borderWidth: 1, borderColor: colors.line, alignItems: 'center', justifyContent: 'center' },
  compareBtnText: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.text },
});
