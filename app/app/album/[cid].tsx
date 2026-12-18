import { useLocalSearchParams, useRouter } from 'expo-router';
import { createContext, useContext, useMemo, useLayoutEffect, useEffect, useRef, useState } from 'react';
import { Animated, Easing, PanResponder, useWindowDimensions, Image, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { AppBar } from '@/components/AppBar';
import { Button } from '@/components/Button';
import { AlbumPhotoViewer } from '@/components/AlbumPhotoViewer';
import { Icon } from '@/components/Icon';
import { colors, fonts } from '@/config/theme';
import { useAuth } from '@/hooks/useAuth';
import { useAlbumState, useCultivation } from '@/hooks/useCultivation';
import { useAlbumEdgePhotos } from '@/hooks/useAlbumEdgePhotos';
import { useShareImage } from '@/hooks/useShareImage';
import { useAlbumUrls } from '@/hooks/useAlbumUrls';
import { horizontalTurn, turnTarget } from '@/services/albumPager';
import { useSavedRecordsState } from '@/hooks/useSavedRecords';
import { useUser } from '@/hooks/useUser';
import { stepTitle } from '@/services/cultivation';
import { chapterPhotoList, chapterSelection, type ViewerPhoto } from '@/services/albumPhotos';
import { pickPhoto } from '@/services/photoPick';
import { formatMonthDay } from '@/services/kst';
import type { AlbumChapter, AlbumDoc } from '@/types/album';
import type { CultivationDoc } from '@/types/cultivation';
// S11 완성 앨범 "그림책" (02-ux.md): 표지 → 챕터(로드맵 단계)마다 한 페이지 → 마지막 장 첫날·수확 날 비교.
// 현재 장과 양옆 장의 종이만 움직이고 앱 바와 이동 줄은 고정한다.
// [이미지로 공유]: 앱 바 오른쪽 "공유"로 지금 보는 종이 한 장(표지·챕터·비교)을 그림으로 만들어 공유창에 넘긴다. 사진 주소는 보내지 않는다.
// TODO(docs): 식물 클로즈업이 4장 이상일 때 표지가 플립북(사진이 빠르게 바뀜)으로 시작하는 연출은 다음 PR이다. 지금 표지는 정지 표지다.
// TODO(docs): [이미지로 공유] 버튼 위치(앱 바 오른쪽 글자 "공유")와 공유 그림의 모양(종이 한 장만, 문구·워터마크 없음)은 시안에 없어 임시로 정했다.
// TODO(docs): 이전·다음 장 버튼 이름(시안의 "수확 장", "성장 비교")과 번외 페이지의 "n / N" 대신 "번외" 표시는 정해진 규칙이 없어 "이전 장"/"다음 장"/"성장 비교"로 단순화했다.
const PAPER = '#fcfbf6'; // 본문 종이색
const COVER_PAPER = '#f3f5ec'; // 표지 종이색(연한 초록빛)
const PAPER_BACK = '#f0eee6'; // 뒤에 비치는 종이
const PAPER_LINE = '#e0dbd1';
const SPINE = '#d5dec9'; // 표지 제본선
const COVER_FOOTER_H = 108; // 표지 아래 줄 높이([앨범 펼치기] + 링크 한 줄)
const PAGER_H = 56; // 본문·비교 아래 이동 줄 높이. 본문과 비교는 같은 위치에 둔다.

export default function AlbumScreen() {
  const router = useRouter();
  const { cid } = useLocalSearchParams<{ cid: string }>();
  const { user } = useAuth();
  const { user: profile } = useUser(user?.uid);
  const { loading: cultivationLoading, cultivation } = useCultivation(user?.uid, cid);
  const { loading, album } = useAlbumState(user?.uid, cid);
  const who = profile?.call_name ?? '아이';
  const home = () => router.replace('/');
  const back = () => (router.canGoBack() ? router.back() : home());

  // 아직 만드는 중이거나 실패한 앨범은 S10에서 본다
  const unfinished = !!album && album.status !== 'done';
  useEffect(() => {
    if (unfinished) router.replace({ pathname: '/harvest', params: { cid } });
  }, [unfinished, cid, router]);

  if (loading || cultivationLoading || unfinished) return <Frame title="앨범" onBack={back}><Text style={styles.sub}>앨범을 불러오는 중이에요.</Text></Frame>;
  if (!album || !cultivation) return <Frame title="앨범" onBack={back}><Text style={styles.sub}>앨범을 찾을 수 없어요.</Text></Frame>;

  return <AlbumBook key={JSON.stringify([user?.uid, cid, album.build_id])} uid={user?.uid} cid={cid} album={album} cultivation={cultivation} who={who} back={back} home={home} />;
}

function AlbumBook({ uid, cid, album, cultivation, who, back, home }: {
  uid?: string; cid: string; album: AlbumDoc; cultivation: CultivationDoc; who: string; back: () => void; home: () => void;
}) {
  const router = useRouter();
  // 저장 기록을 못 읽으면 안전 필터를 확인할 수 없어 본문 사진을 띄우지 않고 [다시 불러오기]만 둔다. 글과 페이지 이동은 그대로다.
  const { records, loading, failed: recordsFailed, reload } = useSavedRecordsState(uid, cid);
  const [page, setPage] = useState(-1); // -1 표지, 0..n-1 본문, n 비교
  const photos = useAlbumUrls();
  const { chapters } = album;
  const last = chapters.length;
  const count = chapters.reduce((n, c) => n + c.record_ids.length, 0);
  const base = coverCandidates(album);
  const exhausted = (list: (string | undefined)[]) => !list.some((p) => p && !photos.failed[p]);
  const edge = useAlbumEdgePhotos(uid, album, exhausted(base.first) || exhausted(base.last));
  const ph = { ...photos, edge };
  const pages = [page - 1, page, page + 1].filter((i) => i >= -1 && i <= last);
  const paths = [...base.first, ...base.last, edge.first, edge.last];
  const entries = new Map<number, ReturnType<typeof chapterSelection>>();
  for (const index of pages) {
    const chapter = chapters[index];
    if (!chapter) continue;
    const items = chapterPhotoList(records ?? [], chapter);
    const selection = chapterSelection(chapter, items, ph);
    paths.push(selection.candidate);
    entries.set(index, selection);
  }
  // 표지·비교 후보와 각 장에서 아직 실패하지 않은 첫 후보만 조회한다.
  useEffect(() => { photos.request(paths); });

  const render = (index: number, go: (next: number) => void): BookParts => {
    if (index === -1) return coverParts({ cultivation, album, who, count, ph, onOpen: () => go(0), onCompare: () => go(last), onRecords: () => router.push({ pathname: '/past/[cid]', params: { cid } }) });
    if (index === last) return compareParts({ cultivation, album, ph, onPrev: () => go(index - 1), onHome: home });
    const { list, selected, stalled } = entries.get(index)!;
    // fail: 저장 기록 조회 실패(records) 또는 볼 사진이 모두 일시 실패(photos). 사진이 원래 없으면 둘 다 아니다.
    const fail = loading ? undefined : recordsFailed ? 'records' : stalled ? 'photos' : undefined;
    return chapterParts({ cultivation, chapter: chapters[index], list, sel: loading ? { wait: true } : selected, fail, onReload: reload, ph, index, nextIsCompare: index === last - 1, onPrev: () => go(index - 1), onNext: () => go(index + 1) });
  };
  return <BookFrame onBack={back} pages={pages} page={page} last={last} setPage={setPage} render={render} />;
}

// urls·failed는 사진 주소 조회 결과, broken은 주소를 받았는데 이미지가 열리지 않을 때 알린다, edge는 사진이 없는 앨범의 대체 경로
type Ph = ReturnType<typeof useAlbumUrls> & { edge: { first?: string; last?: string; pending?: boolean } };

const pick = pickPhoto;

// 표지·성장 비교의 첫날/마지막 날 사진 후보. 식물 클로즈업 → 아이 사진 → 첫·마지막 챕터의 사진 순이다.
// 서버는 클로즈업도 아이도 없으면 cover 필드 없이 done을 저장한다.
function coverCandidates(a: AlbumDoc, edge: { first?: string; last?: string } = {}): { first: (string | undefined)[]; last: (string | undefined)[] } {
  const shots = a.chapters.map((c) => c.child_photo ?? c.plant_photo).filter((p): p is string => !!p);
  const [a1, a2] = [a.cover_plant, a.cover_child];
  return { first: [a1?.first, a2?.first, shots[0], edge.first], last: [a1?.last, a2?.last, shots[shots.length - 1], edge.last] };
}

// 불러오는 중·찾을 수 없음 같은 단순 화면
function Frame({ title, children, onBack }: { title: string; children: React.ReactNode; onBack: () => void }) {
  return (
    <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
      <AppBar title={title} variant="detail" onBack={onBack} />
      <View style={styles.frame}>{children}</View>
    </SafeAreaView>
  );
}

// shot: 공유 그림에 들어갈 사진. uris는 화면에 놓인 사진, waiting은 아직 주소를 받는 중이라 곧 바뀔 수 있는 사진이 있다는 뜻이다. 사진이 원래 없는 장은 uris가 비어 글만 공유한다.
type BookParts = { footer: React.ReactNode; footerH: number; body: React.ReactNode; shot: { uris: string[]; waiting: boolean } };

// 종이 안의 사진이 뜰 때마다(onLoad) 알린다. 키는 "자리|주소"라서 비교 장에서 양쪽에 같은 사진을 써도 자리마다 따로 센다.
const LoadedCtx = createContext<(uri: string) => void>(() => {});

// 슬라이더와 전체 화면 뷰어에서 시작한 터치는 책장이 가로채지 않는다.
const GestureCtx = createContext(() => {});

function createTurnHandler(page: number, last: number, width: number, position: Animated.Value,
  busy: boolean, setPage: (n: number) => void, setMoving: (moving: boolean) => void, setJump: (jump: boolean) => void) {
  let locked = false;
  let ignore = false;
  let startX = 0;
  const go = (next: number) => {
    if (locked || busy || next < -1 || next > last) return;
    locked = true;
    setMoving(true);
    // 표지의 비교 바로가기는 중간 장을 모두 마운트하지 않는다.
    if (Math.abs(next - page) > 1) setJump(true);
    Animated.timing(position, { toValue: next, duration: 230, easing: Easing.out(Easing.cubic), useNativeDriver: true })
      .start(({ finished }) => {
        if (finished) setPage(next);
        else position.setValue(page);
        setJump(false);
        locked = false;
        setMoving(false);
      });
  };
  const pan = PanResponder.create({
    onStartShouldSetPanResponderCapture: (event) => {
      startX = event.nativeEvent.pageX;
      ignore = locked || busy;
      return false;
    },
    onMoveShouldSetPanResponderCapture: (_, g) => {
      if (Math.abs(g.dy) > 10 && Math.abs(g.dy) >= Math.abs(g.dx)) ignore = true;
      return !ignore && !locked && g.numberActiveTouches === 1 && horizontalTurn(g.dx, g.dy, startX, width);
    },
    onPanResponderGrant: () => setMoving(true),
    onPanResponderMove: (_, g) => position.setValue(Math.max(-1, Math.min(last, page - Math.max(-1, Math.min(1, g.dx / width))))),
    onPanResponderRelease: (_, g) => go(turnTarget(page, last, g.dx, g.vx, width)),
    onPanResponderTerminate: () => go(page),
  });
  return { go, pan, block: () => { ignore = true; } };
}

function BookFrame({ onBack, pages, page, last, setPage, render }: {
  onBack: () => void; pages: number[]; page: number; last: number; setPage: (page: number) => void;
  render: (index: number, go: (next: number) => void) => BookParts;
}) {
  const { width } = useWindowDimensions();
  const [position] = useState(() => new Animated.Value(page));
  const [jump, setJump] = useState(false);
  const [moving, setMoving] = useState(false);
  const [readyPage, setReadyPage] = useState<number>();
  const { ref: shotRef, share, busy, disabled } = useShareImage('앨범 공유', readyPage === page && !moving);

  const { go, pan, block } = useMemo(
    () => createTurnHandler(page, last, width, position, busy, setPage, setMoving, setJump),
    [busy, last, page, position, setPage, width],
  );
  const sheets = (jump ? [-1, last] : pages).map((index) => ({ index, parts: render(index, go) }));
  const current = sheets.find((sheet) => sheet.index === page)!.parts;
  return (
    <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
      <AppBar title="앨범" variant="detail" onBack={onBack} rightAction={{ label: '이미지로 공유', icon: <Text style={styles.shareText}>공유</Text>, onPress: share, disabled: disabled || current.shot.waiting }} />
      <View style={styles.bookBody}>
        <GestureCtx.Provider value={block}>
          <View style={{ flex: 1, overflow: 'hidden' }} {...pan.panHandlers}>
            {sheets.map(({ index, parts }) => {
              const active = index === page;
              const translateX = position.interpolate({ inputRange: [index, index + (jump ? last + 1 : 1)], outputRange: [0, -width] });
              return (
                <Animated.View key={index} style={[StyleSheet.absoluteFill, { transform: [{ translateX }] }]}
                  pointerEvents={active ? 'auto' : 'none'} accessibilityElementsHidden={!active}
                  importantForAccessibility={active ? 'auto' : 'no-hide-descendants'}>
                  <Sheet parts={parts} active={active} shotRef={active ? shotRef : undefined} index={index} setReadyPage={setReadyPage} />
                </Animated.View>
              );
            })}
          </View>
        </GestureCtx.Provider>
        <View pointerEvents={moving ? 'none' : 'auto'} style={[styles.footer, { minHeight: current.footerH }]}>{current.footer}</View>
      </View>
    </SafeAreaView>
  );
}

function Sheet({ parts, active, shotRef, index, setReadyPage }: {
  parts: BookParts; active: boolean; shotRef?: React.RefObject<React.ComponentRef<typeof View> | null>; index: number; setReadyPage: (index?: number) => void;
}) {
  const scroll = useRef<React.ComponentRef<typeof ScrollView>>(null);
  const [loaded, setLoaded] = useState<Record<string, true>>({});
  const ready = !parts.shot.waiting && parts.shot.uris.every((uri) => loaded[uri]);
  useLayoutEffect(() => {
    if (active) setReadyPage(ready ? index : undefined);
  }, [active, ready, index, setReadyPage]);
  useLayoutEffect(() => {
    if (!active) scroll.current?.scrollTo({ y: 0, animated: false });
  }, [active]);
  return (
    <ScrollView ref={scroll} showsVerticalScrollIndicator={false} contentContainerStyle={{ paddingHorizontal: 24, paddingBottom: 4 }}>
      <LoadedCtx.Provider value={(uri) => setLoaded((l) => (l[uri] ? l : { ...l, [uri]: true }))}>
        <View ref={shotRef} collapsable={false} style={styles.shot}>{parts.body}</View>
      </LoadedCtx.Provider>
    </ScrollView>
  );
}

// 하단 링크 한 개: 글자 + 꺾쇠. next이면 오른쪽 꺾쇠, 아니면 왼쪽 꺾쇠.
function FooterLink({ label, onPress, next, strong }: { label: string; onPress: () => void; next?: boolean; strong?: boolean }) {
  const chevron = next ? (
    <View style={{ transform: [{ scaleX: -1 }] }}>
      <Icon name="back" size={18} />
    </View>
  ) : (
    <Icon name="back" size={18} />
  );
  return (
    <Pressable onPress={onPress} accessibilityRole="button" accessibilityLabel={label} style={[styles.pageBtn, next && { justifyContent: 'flex-end' }]}>
      {!next && chevron}
      <Text style={strong ? styles.nextText : styles.prevText}>{label}</Text>
      {next && chevron}
    </Pressable>
  );
}

// 하단 이동: 왼쪽 "‹ 표지/이전 장", 오른쪽 "다음 장 ›" (시안). 쪽 번호는 종이 안에 있다.
function Pager({ prevLabel, onPrev, nextLabel, onNext }: { prevLabel: string; onPrev: () => void; nextLabel: string; onNext: () => void }) {
  return (
    <View style={styles.pager}>
      <FooterLink label={prevLabel} onPress={onPrev} />
      <FooterLink label={nextLabel} onPress={onNext} next strong />
    </View>
  );
}

// 표지: 수확 날 사진(없으면 첫날 사진) 한 장. 아래에 [앨범 펼치기]와 링크 두 개(첫날과 수확 날 보기, 기록 보기).
function coverParts({ cultivation, album, who, count, ph, onOpen, onCompare, onRecords }: { cultivation: CultivationDoc; album: AlbumDoc; who: string; count: number; ph: Ph; onOpen: () => void; onCompare: () => void; onRecords: () => void }): BookParts {
  const cand = coverCandidates(album, ph.edge);
  const last = pick(cand.last, ph);
  const first = pick(cand.first, ph);
  const shown = last.uri ? last : first;
  const end = cultivation.harvested_at ?? cultivation.planted_at;
  return {
    shot: { uris: shown.uri ? [`cover|${shown.uri}`] : [], waiting: !!ph.edge.pending || last.wait || (!last.uri && first.wait) },
    footerH: COVER_FOOTER_H,
    footer: (
        <View style={{ gap: 4 }}>
          <Button label="앨범 펼치기" onPress={onOpen} />
          <View style={styles.coverLinks}>
            <FooterLink label="첫날과 수확 날 보기" onPress={onCompare} next strong />
            <FooterLink label="기록 보기" onPress={onRecords} next strong />
          </View>
        </View>
    ),
    body: (
      <View style={styles.stack}>
        <View style={styles.pageBack} />
        <View style={[styles.sheet, styles.coverSheet]}>
          <View style={styles.binding} />
          <Text style={styles.coverTitle}>{`${who}의\n${cultivation.plant_name} 이야기`}</Text>
          <Text style={styles.coverMeta}>{`${formatMonthDay(cultivation.planted_at)} – ${formatMonthDay(end)}`}</Text>
          <Photo uri={shown.uri} slot="cover" onBroken={() => shown.path && ph.broken(shown.path)} style={styles.coverPhoto} />
          <View style={styles.coverRule} />
          <Text style={styles.coverCount}>{`기록 ${count}개`}</Text>
        </View>
      </View>
    ),
  };
}

// 사진은 불러오는 대로 바로 보인다(페이드 없음). 종이는 첫 프레임부터 보이고, 사진 자리는 연한 바탕이다.
// 사진은 칸을 꽉 채운다(cover). 본문 칸은 4:3 가로라 가로 사진은 거의 그대로, 세로 사진은 위아래가 잘린다.
function BookImage({ uri, slot, onBroken }: { uri: string; slot: string; onBroken?: () => void }) {
  const onLoaded = useContext(LoadedCtx);
  return <Image source={{ uri }} resizeMode="cover" fadeDuration={0} onLoad={() => onLoaded(`${slot}|${uri}`)} onError={onBroken} style={StyleSheet.absoluteFill} accessibilityIgnoresInvertColors />;
}

function Photo({ uri, slot, style, onBroken }: { uri?: string; slot: string; style: object; onBroken?: () => void }) {
  return <View style={[style, { backgroundColor: colors.surface, overflow: 'hidden' }]}>{uri ? <BookImage key={uri} uri={uri} slot={slot} onBroken={onBroken} /> : null}</View>;
}

const dateText = (c: AlbumChapter) => (c.first_date === c.last_date ? formatMonthDay(c.first_date) : `${formatMonthDay(c.first_date)} ~ ${formatMonthDay(c.last_date)}`);

type PhotoFail = 'records' | 'photos' | undefined;

function chapterParts({ cultivation, chapter, list, sel, fail, onReload, ph, index, nextIsCompare, onPrev, onNext }: { cultivation: CultivationDoc; chapter: AlbumChapter; list: ViewerPhoto[]; sel: ReturnType<typeof pick>; fail: PhotoFail; onReload: () => void; ph: Ph; index: number; nextIsCompare: boolean; onPrev: () => void; onNext: () => void }): BookParts {
  const text = chapter.child_text ?? chapter.plant_text;
  const title = chapter.step === 'extra' ? '번외 · 자유 기록' : (stepTitle(cultivation, chapter.step) ?? chapter.step);
  return {
    // 실패 안내가 종이에 있는 동안은 공유 그림에 들어가지 않게 공유를 잠시 막는다
    shot: { uris: sel.uri ? [`photo|${sel.uri}`] : [], waiting: sel.wait || (!sel.uri && !!fail) },
    footerH: PAGER_H,
    footer: <Pager prevLabel={index === 0 ? '표지' : '이전 장'} onPrev={onPrev} nextLabel={nextIsCompare ? '첫날과 수확 날' : '다음 장'} onNext={onNext} />,
    body: <ChapterBody chapter={chapter} title={title} text={text} index={index} sel={sel} list={list} fail={fail} onReload={onReload} ph={ph} />,
  };
}

// 본문 한 장. 사진을 누르면 이 단계의 사진 전체를 전체 화면으로 넘겨 본다.
function ChapterBody({ chapter, title, text, index, sel, list, fail, onReload, ph }: { chapter: AlbumChapter; title: string; text?: string; index: number; sel: { uri?: string; path?: string; wait: boolean }; list: ViewerPhoto[]; fail: PhotoFail; onReload: () => void; ph: Ph }) {
  const [open, setOpen] = useState(false);
  const photo = sel.uri || sel.wait;
  const block = useContext(GestureCtx);
  return (
    <View style={styles.stack}>
      <View style={styles.pageBack} />
      <View style={[styles.sheet, styles.pageSheet]}>
        <Text style={styles.pageDate}>{dateText(chapter)}</Text>
        <Text style={styles.pageTitle}>{title}</Text>
        {!!photo && (
          <Pressable onPress={() => setOpen(true)} disabled={!sel.uri} accessibilityRole="button" accessibilityLabel={list.length > 1 ? `사진 ${list.length}장 크게 보기` : '사진 크게 보기'}>
            <Photo uri={sel.uri} slot="photo" onBroken={() => sel.path && ph.broken(sel.path)} style={styles.pagePhoto} />
            {list.length > 1 ? (
              <View pointerEvents="none" style={styles.photoCount}>
                <Text style={styles.photoCountText}>{`사진 ${list.length}장`}</Text>
              </View>
            ) : null}
          </Pressable>
        )}
        {/* 저장 기록을 못 읽었으면 기록부터 다시 구독하고, 사진이 모두 일시 실패했으면 그 사진들을 다시 조회하며 뷰어로 연다(결과는 본문에도 반영) */}
        {!photo && fail === 'records' && (
          <View style={styles.photoFail}>
            <Text style={styles.photoFailText}>사진을 불러오지 못했어요</Text>
            <Pressable onPress={onReload} accessibilityRole="button" accessibilityLabel="사진 다시 불러오기" style={styles.openPhotos}>
              <Text style={styles.openPhotosText}>다시 불러오기</Text>
            </Pressable>
          </View>
        )}
        {!photo && fail === 'photos' && (
          <View style={styles.photoFail}>
            <Text style={styles.photoFailText}>사진을 불러오지 못했어요</Text>
            <Pressable onPress={() => { ph.retry(list.map((p) => p.path)); setOpen(true); }} accessibilityRole="button" accessibilityLabel={`사진 ${list.length}장 다시 불러와 보기`} style={styles.openPhotos}>
              <Text style={styles.openPhotosText}>{`사진 ${list.length}장 보기`}</Text>
            </Pressable>
          </View>
        )}
        {!!text && <Text style={styles.pageText}>{text}</Text>}
        <Text style={styles.pageNumber}>{chapter.step === 'extra' ? '번외' : `${index + 1}`}</Text>
      </View>
      {open ? <AlbumPhotoViewer photos={list} startPath={sel.path} albumUrls={ph} onTouchStart={block} onClose={() => setOpen(false)} /> : null}
    </View>
  );
}

// 마지막 장: 첫날·수확 날 사진을 손잡이로 밀어 비교한다. 본문과 같은 종이 카드·책갈피·하단 이동 줄을 쓴다.
function compareParts({ cultivation, album, ph, onPrev, onHome }: { cultivation: CultivationDoc; album: AlbumDoc; ph: Ph; onPrev: () => void; onHome: () => void }): BookParts {
  const cand = coverCandidates(album, ph.edge);
  const [first, last] = [pick(cand.first, ph), pick(cand.last, ph)];
  return {
    shot: { uris: [first.uri && `first|${first.uri}`, last.uri && `last|${last.uri}`].filter((k): k is string => !!k), waiting: !!ph.edge.pending || first.wait || last.wait },
    footerH: PAGER_H,
    footer: <Pager prevLabel="이전 장" onPrev={onPrev} nextLabel="홈으로" onNext={onHome} />,
    body: <CompareBody cultivation={cultivation} album={album} ph={ph} />,
  };
}

function CompareBody({ cultivation, album, ph }: { cultivation: CultivationDoc; album: AlbumDoc; ph: Ph }) {
  const onLoaded = useContext(LoadedCtx);
  const block = useContext(GestureCtx);
  const [width, setWidth] = useState(0);
  const [pos, setPos] = useState(0.5);
  const end = cultivation.harvested_at ?? cultivation.planted_at;
  const set = (x: number) => width > 0 && setPos(Math.min(0.95, Math.max(0.05, x / width)));
  // 아이 / 식물 보기를 고르면 그 보기의 첫날·수확 날 사진을 먼저 쓴다 (없으면 다른 보기로 대신)
  const cand = coverCandidates(album, ph.edge);
  const firstPick = pick(cand.first, ph);
  const lastPick = pick(cand.last, ph);
  const first = firstPick.uri;
  const last = lastPick.uri;

  return (
    <View style={styles.stack}>
        <View style={styles.pageBack} />
        <View style={[styles.sheet, styles.pageSheet]}>
          <Text style={styles.compareHead}>{`${formatMonthDay(cultivation.planted_at)} ~ ${formatMonthDay(end)}`}</Text>
          <Text style={styles.pageTitle}>첫날과 수확 날</Text>
          <View style={styles.compareLabels}>
            <Text style={styles.compareLabel}>{`첫날 · ${formatMonthDay(cultivation.planted_at)}`}</Text>
            <Text style={styles.compareLabel}>{`수확 날 · ${formatMonthDay(end)}`}</Text>
          </View>
          <View
            style={styles.slider}
            onTouchStart={block}
            onLayout={(e) => setWidth(e.nativeEvent.layout.width)}
            onStartShouldSetResponder={() => true}
            onMoveShouldSetResponder={() => true}
            onResponderGrant={(e) => set(e.nativeEvent.locationX)}
            onResponderMove={(e) => set(e.nativeEvent.locationX)}
            accessibilityLabel="첫날과 수확 날 사진 비교 슬라이더"
          >
            <View pointerEvents="none" style={StyleSheet.absoluteFill}>
              {first ? <Image source={{ uri: first }} fadeDuration={0} onLoad={() => onLoaded(`first|${first}`)} onError={() => firstPick.path && ph.broken(firstPick.path)} style={StyleSheet.absoluteFill} accessibilityIgnoresInvertColors /> : null}
              <View style={{ position: 'absolute', top: 0, bottom: 0, left: width * pos, right: 0, overflow: 'hidden' }}>
                {last ? <Image source={{ uri: last }} fadeDuration={0} onLoad={() => onLoaded(`last|${last}`)} onError={() => lastPick.path && ph.broken(lastPick.path)} style={{ position: 'absolute', top: 0, bottom: 0, left: -width * pos, width }} accessibilityIgnoresInvertColors /> : null}
              </View>
              <View style={[styles.handleLine, { left: width * pos - 1 }]} />
              <View style={[styles.handle, { left: width * pos - 16 }]}>
                <Text style={styles.handleText}>‹ ›</Text>
              </View>
            </View>
          </View>
          <Text style={styles.compareSub}>손잡이를 밀어 비교해요</Text>
          <View style={styles.compareButtons}>
            <Pressable onPress={() => setPos(0.95)} accessibilityRole="button" style={styles.compareBtn}>
              <Text style={styles.compareBtnText}>첫날 더 보기</Text>
            </Pressable>
            <Pressable onPress={() => setPos(0.05)} accessibilityRole="button" style={styles.compareBtn}>
              <Text style={styles.compareBtnText}>수확 날 더 보기</Text>
            </Pressable>
          </View>
        </View>
    </View>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.raised },
  frame: { flex: 1, paddingHorizontal: 24, paddingTop: 8, paddingBottom: 12, gap: 12 },
  sub: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.textSub },

  // 세 페이지 공통 뼈대: 종이 카드 → 아래 고정 줄(표지 COVER_FOOTER_H, 본문·비교 PAGER_H)
  bookBody: { flex: 1, paddingTop: 8, paddingBottom: 8 },
  footer: { paddingHorizontal: 24, paddingTop: 4, justifyContent: 'flex-start' },
  coverLinks: { flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'space-between' },

  // 종이 한 장(표지·본문 공통): 뒤에 한 장이 살짝 비치는 책 느낌 (Figma "앨범 · 밝은 사진책")
  stack: { marginRight: 5, marginBottom: 5 },
  shot: { backgroundColor: colors.raised },
  shareText: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.green800 },
  pageBack: { position: 'absolute', left: 5, top: 5, right: -5, bottom: -5, borderRadius: 6, backgroundColor: PAPER_BACK, borderWidth: 1, borderColor: PAPER_LINE },
  sheet: { borderRadius: 6, borderWidth: 1, borderColor: PAPER_LINE, overflow: 'hidden', shadowColor: '#2e2617', shadowOpacity: 0.1, shadowOffset: { width: 0, height: 4 }, shadowRadius: 8, elevation: 3 },
  coverSheet: { backgroundColor: COVER_PAPER, paddingTop: 22, paddingBottom: 14, paddingLeft: 26, paddingRight: 20 },
  binding: { position: 'absolute', left: 0, top: 0, bottom: 0, width: 6, backgroundColor: SPINE },
  coverTitle: { fontFamily: fonts.bold, fontSize: 28, lineHeight: 36, color: colors.green800 },
  coverMeta: { marginTop: 12, marginBottom: 16, fontFamily: fonts.semibold, fontSize: 13, lineHeight: 19, color: colors.textSub },
  coverPhoto: { height: 316, borderRadius: 4 },
  coverRule: { height: 1, marginTop: 14, backgroundColor: PAPER_LINE },
  coverCount: { marginTop: 10, fontFamily: fonts.medium, fontSize: 12, lineHeight: 18, color: colors.textSub },

  pageSheet: { backgroundColor: PAPER, paddingTop: 20, paddingHorizontal: 20, paddingBottom: 10 },
  pagePhoto: { aspectRatio: 4 / 3, borderRadius: 4 }, // 모든 장이 같은 크기인 4:3 가로 칸(종이 크기가 장마다 바뀌지 않게)
  openPhotos: { height: 44, borderRadius: 22, borderWidth: 1, borderColor: PAPER_LINE, alignItems: 'center', justifyContent: 'center' },
  openPhotosText: { fontFamily: fonts.bold, fontSize: 14, lineHeight: 20, color: colors.green800 },
  photoFail: { gap: 8 },
  photoFailText: { textAlign: 'center', fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.textSub },
  photoCount: { position: 'absolute', right: 10, bottom: 10, height: 28, paddingHorizontal: 12, borderRadius: 14, backgroundColor: 'rgba(20,31,26,0.62)', alignItems: 'center', justifyContent: 'center' },
  photoCountText: { fontFamily: fonts.semibold, fontSize: 12, lineHeight: 18, color: '#ffffff' },
  pageDate: { fontFamily: fonts.semibold, fontSize: 13, lineHeight: 19, color: colors.textSub },
  pageTitle: { marginTop: 4, marginBottom: 16, fontFamily: fonts.bold, fontSize: 28, lineHeight: 36, color: colors.text },
  pageText: { marginTop: 18, fontFamily: fonts.regular, fontSize: 15, lineHeight: 25, color: colors.text },
  pageNumber: { marginTop: 12, textAlign: 'center', fontFamily: fonts.medium, fontSize: 12, lineHeight: 18, color: colors.textSub },

  pager: { minHeight: 52, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  pageBtn: { minWidth: 96, minHeight: 44, flexShrink: 1, flexDirection: 'row', alignItems: 'center', gap: 4 },
  prevText: { flexShrink: 1, fontFamily: fonts.semibold, fontSize: 13, lineHeight: 19, color: colors.textSub },
  nextText: { flexShrink: 1, fontFamily: fonts.bold, fontSize: 13, lineHeight: 19, color: colors.green800 },

  compareSub: { marginTop: 8, marginBottom: 10, textAlign: 'center', fontFamily: fonts.regular, fontSize: 12, lineHeight: 18, color: colors.textSub },
  compareHead: { fontFamily: fonts.semibold, fontSize: 13, lineHeight: 19, color: colors.textSub },
  compareLabels: { flexDirection: 'row', flexWrap: 'wrap', columnGap: 8, justifyContent: 'space-between', marginBottom: 8 },
  compareLabel: { fontFamily: fonts.bold, fontSize: 13, lineHeight: 18, color: colors.green800 },
  slider: { height: 292, borderRadius: 9, backgroundColor: colors.surface, overflow: 'hidden' },
  handleLine: { position: 'absolute', top: 0, bottom: 0, width: 2, backgroundColor: colors.raised },
  handle: { position: 'absolute', top: 112, width: 32, height: 32, borderRadius: 16, backgroundColor: colors.raised, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: colors.line },
  handleText: { fontFamily: fonts.bold, fontSize: 12, color: colors.text },
  compareButtons: { flexDirection: 'row', gap: 8 },
  compareBtn: { flex: 1, minHeight: 40, paddingVertical: 6, borderRadius: 8, borderWidth: 1, borderColor: colors.line, alignItems: 'center', justifyContent: 'center' },
  compareBtnText: { textAlign: 'center', fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.text },
});
