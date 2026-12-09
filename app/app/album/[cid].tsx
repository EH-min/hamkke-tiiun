import { useLocalSearchParams, useRouter } from 'expo-router';
import { createContext, useContext, useEffect, useRef, useState } from 'react';
import { Animated, Easing, Image, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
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
import { usePhotoStatus } from '@/hooks/usePhotoUrls';
import { useSavedRecords } from '@/hooks/useSavedRecords';
import { useUser } from '@/hooks/useUser';
import { stepTitle } from '@/services/cultivation';
import { chapterPhotoList, type ViewerPhoto } from '@/services/albumPhotos';
import { pickPhoto } from '@/services/photoPick';
import { formatMonthDay } from '@/services/kst';
import type { AlbumChapter, AlbumDoc } from '@/types/album';
import type { CultivationDoc } from '@/types/cultivation';
import type { RecordDoc } from '@/types/record';

// S11 완성 앨범 "그림책" (02-ux.md): 표지 → 챕터(로드맵 단계)마다 한 페이지 → 마지막 장 첫날·수확 날 비교.
// 챕터 페이지는 책 옆 책갈피 탭으로 아이의 시선 / 식물의 성장 사진·글을 바꿔 본다.
// 시안(Figma "앨범 · 씨앗을 심던 날부터 수확까지")의 종이 카드·책갈피·하단 이동 링크를 따른다.
// 세 페이지(표지·본문·비교)는 같은 뼈대(BookFrame)를 쓴다: 위 책갈피 칸 → 종이 카드 → 아래 고정 이동 줄. 장을 넘길 때 요소 위치가 튀지 않는다.
// 장을 넘기면 종이가 옆에서 짧게 밀려 들어온다(PageMotion). 종이는 첫 프레임부터 보이고, 사진은 불러오는 대로 바로 보인다. 다음 장의 대표 사진은 미리 받아 둔다.
// [이미지로 공유]: 앱 바 오른쪽 "공유"로 지금 보는 종이 한 장(표지·챕터·비교)을 그림으로 만들어 공유창에 넘긴다. 사진 주소는 보내지 않는다.
// TODO(docs): 식물 클로즈업이 4장 이상일 때 표지가 플립북(사진이 빠르게 바뀜)으로 시작하는 연출은 다음 PR이다. 지금 표지는 정지 표지다.
// TODO(docs): [이미지로 공유] 버튼 위치(앱 바 오른쪽 글자 "공유")와 공유 그림의 모양(종이 한 장만, 문구·워터마크 없음)은 시안에 없어 임시로 정했다.
// TODO(docs): 이전·다음 장 버튼 이름(시안의 "수확 장", "성장 비교")과 번외 페이지의 "n / N" 대신 "번외" 표시는 정해진 규칙이 없어 "이전 장"/"다음 장"/"성장 비교"로 단순화했다.
const PAGE_PHOTO_H = 296; // 본문 사진 높이(탭을 없애고 키움)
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
  const records = useSavedRecords(user?.uid, cid); // 챕터의 사진 장수와 뷰어 사진 목록에 쓴다 (못 읽는 동안은 대표 사진만)
  const who = profile?.call_name ?? '아이';
  const [page, setPageRaw] = useState(-1); // -1 표지, 0.. 챕터, 마지막은 비교
  const [dir, setDir] = useState<1 | -1>(1); // 넘기는 방향: 앞으로(1) / 뒤로(-1). 종이가 들어오는 쪽을 정한다
  const go = (next: number) => {
    setDir(next >= page ? 1 : -1);
    setPageRaw(next);
  };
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

  // 다음 장의 대표 사진 한 장만 미리 받아 둔다(실패해도 장은 그대로 넘어간다)
  const nextChapter = album && page + 1 < album.chapters.length ? album.chapters[page + 1] : undefined;
  const nextUri = nextChapter ? pick(chapterPhotos(nextChapter), ph).uri : undefined;
  useEffect(() => {
    if (nextUri) Image.prefetch(nextUri).catch(() => {});
  }, [nextUri]);

  if (loading || cultivationLoading || unfinished) return <Frame title="앨범" onBack={back}><Text style={styles.sub}>앨범을 불러오는 중이에요.</Text></Frame>;
  if (!album || !cultivation) return <Frame title="앨범" onBack={back}><Text style={styles.sub}>앨범을 찾을 수 없어요.</Text></Frame>;

  const chapters = album.chapters;
  const count = chapters.reduce((n, c) => n + c.record_ids.length, 0);

  const parts: BookParts =
    page < 0
      ? coverParts({ cultivation, album, who, count, ph, onOpen: () => go(0), onCompare: () => go(chapters.length), onRecords: () => router.push({ pathname: '/past/[cid]', params: { cid } }) })
      : page >= chapters.length
        ? compareParts({ cultivation, album, ph, onPrev: () => go(page - 1), onHome: home })
        : chapterParts({ cultivation, chapter: chapters[page], records, ph, index: page, nextIsCompare: page === chapters.length - 1, onPrev: () => go(page - 1), onNext: () => go(page + 1) });
  return (
    <BookFrame onBack={back} dir={dir} pageKey={page} footer={parts.footer} footerH={parts.footerH} shot={parts.shot}>
      {parts.body}
    </BookFrame>
  );
}

function albumPaths(a: AlbumDoc): string[] {
  const set = new Set<string>();
  for (const c of [a.cover_child, a.cover_plant]) if (c) [c.first, c.last].forEach((p) => set.add(p));
  for (const ch of a.chapters) [ch.child_photo, ch.plant_photo].forEach((p) => p && set.add(p));
  return [...set];
}

// urls·failed는 사진 주소 조회 결과, broken은 주소를 받았는데 이미지가 열리지 않을 때 알린다, edge는 사진이 없는 앨범의 대체 경로
type Ph = { urls: Record<string, string>; failed: Record<string, true>; broken: (path: string) => void; edge: { first?: string; last?: string; pending?: boolean } };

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

// 표지·본문·비교 세 페이지의 공통 뼈대. 앱바·스크롤·하단 줄은 페이지를 넘겨도 다시 만들지 않고, 종이(PageMotion)만 pageKey가 바뀔 때 새로 들어온다.
// 책갈피 칸의 높이와 아래 이동 줄의 높이가 고정이라 종이 카드 위치가 페이지마다 같다.
// shot: 공유 그림에 들어갈 사진. uris는 화면에 놓인 사진, waiting은 아직 주소를 받는 중이라 곧 바뀔 수 있는 사진이 있다는 뜻이다. 사진이 원래 없는 장은 uris가 비어 글만 공유한다.
type BookParts = { footer: React.ReactNode; footerH: number; body: React.ReactNode; shot: { uris: string[]; waiting: boolean } };

// 종이 안의 사진이 뜰 때마다(onLoad) 알린다. 키는 "자리|주소"라서 비교 장에서 양쪽에 같은 사진을 써도 자리마다 따로 센다.
const LoadedCtx = createContext<(uri: string) => void>(() => {});

function BookFrame({ onBack, footer, footerH, dir, pageKey, shot, children }: { onBack: () => void; footer: React.ReactNode; footerH: number; dir: 1 | -1; pageKey: number; shot: BookParts['shot']; children: React.ReactNode }) {
  const scroll = useRef<React.ComponentRef<typeof ScrollView>>(null);
  // 지금 열린 장에서 뜬 사진만 센다. 장을 넘기는 순간(렌더 중)에 비워서, 새 장의 onLoad가 오기 전에는 이전 방문의 기록이 남지 않는다.
  const [loaded, setLoaded] = useState<Record<string, true>>({});
  const [loadedPage, setLoadedPage] = useState(pageKey);
  if (loadedPage !== pageKey) {
    setLoadedPage(pageKey);
    setLoaded({});
  }
  const ready = !shot.waiting && shot.uris.every((u) => loaded[u]);
  const { ref: shotRef, share, disabled } = useShareImage('앨범 공유', ready);
  useEffect(() => {
    scroll.current?.scrollTo({ y: 0, animated: false });
  }, [pageKey]);
  return (
    <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
      <AppBar title="앨범" variant="detail" onBack={onBack} rightAction={{ label: '이미지로 공유', icon: <Text style={styles.shareText}>공유</Text>, onPress: share, disabled }} />
      <View style={styles.bookBody}>
        <ScrollView ref={scroll} showsVerticalScrollIndicator={false} contentContainerStyle={{ paddingBottom: 4 }}>
          <PageMotion key={pageKey} dir={dir}>
            {/* 공유로 캡처하는 부분: 종이 한 장 */}
            <LoadedCtx.Provider value={(uri) => setLoaded((l) => (l[uri] ? l : { ...l, [uri]: true }))}>
              <View ref={shotRef} collapsable={false} style={styles.shot}>
                {children}
              </View>
            </LoadedCtx.Provider>
          </PageMotion>
        </ScrollView>
        <View style={[styles.footer, { height: footerH }]}>{footer}</View>
      </View>
    </SafeAreaView>
  );
}

// 장이 넘어올 때 종이가 옆에서 살짝 밀려 들어오며 나타난다(넘기는 방향 쪽에서). 페이지가 새로 만들어질 때 한 번만 움직인다.
function PageMotion({ dir, children }: { dir: 1 | -1; children: React.ReactNode }) {
  const [progress] = useState(() => new Animated.Value(0));
  useEffect(() => {
    Animated.timing(progress, { toValue: 1, duration: 180, easing: Easing.out(Easing.cubic), useNativeDriver: true }).start();
  }, [progress]);
  const translateX = progress.interpolate({ inputRange: [0, 1], outputRange: [dir * 12, 0] });
  return <Animated.View style={{ transform: [{ translateX }] }}>{children}</Animated.View>;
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
function BookImage({ uri, slot, onBroken }: { uri: string; slot: string; onBroken?: () => void }) {
  const onLoaded = useContext(LoadedCtx);
  return <Image source={{ uri }} fadeDuration={0} onLoad={() => onLoaded(`${slot}|${uri}`)} onError={onBroken} style={StyleSheet.absoluteFill} accessibilityIgnoresInvertColors />;
}

function Photo({ uri, slot, style, onBroken }: { uri?: string; slot: string; style: object; onBroken?: () => void }) {
  return <View style={[style, { backgroundColor: colors.surface, overflow: 'hidden' }]}>{uri ? <BookImage key={uri} uri={uri} slot={slot} onBroken={onBroken} /> : null}</View>;
}

// 본문 사진 후보: 아이 사진 → 식물 사진 순 (탭을 없애고 하나로 합쳤다)
const chapterPhotos = (c: AlbumChapter) => [c.child_photo, c.plant_photo];

const dateText = (c: AlbumChapter) => (c.first_date === c.last_date ? formatMonthDay(c.first_date) : `${formatMonthDay(c.first_date)} ~ ${formatMonthDay(c.last_date)}`);

function chapterParts({ cultivation, chapter, records, ph, index, nextIsCompare, onPrev, onNext }: { cultivation: CultivationDoc; chapter: AlbumChapter; records: { id: string; data: RecordDoc }[] | null; ph: Ph; index: number; nextIsCompare: boolean; onPrev: () => void; onNext: () => void }): BookParts {
  // 식물 사진이 없는 챕터는 그 챕터 대표 사진(아이)으로, 둘 다 없으면 사진 자리 없이 글만 보여 준다 (02-ux.md)
  // 사진은 실제로 불러온 것을 기준으로 고른다: 고른 보기의 사진을 못 받으면 다른 보기의 사진으로, 둘 다 못 받으면 사진 자리를 지운다.
  const sel = pick(chapterPhotos(chapter), ph);
  const text = chapter.child_text ?? chapter.plant_text;
  const title = chapter.step === 'extra' ? '번외 · 자유 기록' : (stepTitle(cultivation, chapter.step) ?? chapter.step);
  const list = chapterPhotoList(records, chapter, sel.path);

  return {
    shot: { uris: sel.uri ? [`photo|${sel.uri}`] : [], waiting: sel.wait },
    footerH: PAGER_H,
    footer: <Pager prevLabel={index === 0 ? '표지' : '이전 장'} onPrev={onPrev} nextLabel={nextIsCompare ? '첫날과 수확 날' : '다음 장'} onNext={onNext} />,
    body: <ChapterBody chapter={chapter} title={title} text={text} index={index} sel={sel} list={list} ph={ph} />,
  };
}

// 본문 한 장. 사진을 누르면 이 단계의 사진 전체를 전체 화면으로 넘겨 본다. 책장은 아래 [이전 장]·[다음 장]으로만 넘긴다.
function ChapterBody({ chapter, title, text, index, sel, list, ph }: { chapter: AlbumChapter; title: string; text?: string; index: number; sel: { uri?: string; path?: string; wait: boolean }; list: ViewerPhoto[]; ph: Ph }) {
  const [open, setOpen] = useState(false);
  const photo = sel.uri || sel.wait;
  // 뷰어 시작 위치: 대표 사진이 정해졌으면 그것, 아직 받는 중이면 조회에 실패하지 않았고 뷰어 목록에도 있는 첫 대표 후보. 둘 다 없으면 뷰어가 목록의 첫 사진에서 시작한다.
  const startPath = sel.path ?? chapterPhotos(chapter).find((p) => !!p && !ph.failed[p] && list.some((x) => x.path === p));
  return (
    <View style={styles.stack}>
      <View style={styles.pageBack} />
      <View style={[styles.sheet, styles.pageSheet]}>
        <Text style={styles.pageDate}>{dateText(chapter)}</Text>
        <Text style={styles.pageTitle}>{title}</Text>
        {!!photo && (
          // 대표 사진 주소를 아직 받는 중이어도, 볼 사진 목록이 준비됐으면 뷰어를 열 수 있다(뷰어가 주소를 직접 불러온다)
          <Pressable onPress={() => setOpen(true)} disabled={list.length === 0} accessibilityRole="button" accessibilityLabel={list.length > 1 ? `사진 ${list.length}장 크게 보기` : '사진 크게 보기'}>
            <Photo uri={sel.uri} slot="photo" onBroken={() => sel.path && ph.broken(sel.path)} style={styles.pagePhoto} />
            {list.length > 1 ? (
              <View pointerEvents="none" style={styles.photoCount}>
                <Text style={styles.photoCountText}>{`사진 ${list.length}장`}</Text>
              </View>
            ) : null}
          </Pressable>
        )}
        {/* 대표 사진을 못 불러왔거나 없어도, 볼 수 있는 저장 사진이 있으면 뷰어로 연다 */}
        {!photo && list.length > 0 && (
          <Pressable onPress={() => setOpen(true)} accessibilityRole="button" accessibilityLabel={`사진 ${list.length}장 보기`} style={styles.openPhotos}>
            <Text style={styles.openPhotosText}>{`사진 ${list.length}장 보기`}</Text>
          </Pressable>
        )}
        {!!text && <Text style={styles.pageText}>{text}</Text>}
        <Text style={styles.pageNumber}>{chapter.step === 'extra' ? '번외' : `${index + 1}`}</Text>
      </View>
      {open ? <AlbumPhotoViewer photos={list} startPath={startPath} knownUrls={sel.path && sel.uri ? { [sel.path]: sel.uri } : undefined} onClose={() => setOpen(false)} /> : null}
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
  bookBody: { flex: 1, paddingHorizontal: 24, paddingTop: 8, paddingBottom: 8 },
  footer: { paddingTop: 4, justifyContent: 'flex-start' },
  coverLinks: { flexDirection: 'row', justifyContent: 'space-between' },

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
  pagePhoto: { height: PAGE_PHOTO_H, borderRadius: 4 },
  openPhotos: { height: 44, borderRadius: 22, borderWidth: 1, borderColor: PAPER_LINE, alignItems: 'center', justifyContent: 'center' },
  openPhotosText: { fontFamily: fonts.bold, fontSize: 14, lineHeight: 20, color: colors.green800 },
  photoCount: { position: 'absolute', right: 10, bottom: 10, height: 28, paddingHorizontal: 12, borderRadius: 14, backgroundColor: 'rgba(20,31,26,0.62)', alignItems: 'center', justifyContent: 'center' },
  photoCountText: { fontFamily: fonts.semibold, fontSize: 12, lineHeight: 18, color: '#ffffff' },
  pageDate: { fontFamily: fonts.semibold, fontSize: 13, lineHeight: 19, color: colors.textSub },
  pageTitle: { marginTop: 4, marginBottom: 16, fontFamily: fonts.bold, fontSize: 28, lineHeight: 36, color: colors.text },
  pageText: { marginTop: 18, fontFamily: fonts.regular, fontSize: 15, lineHeight: 25, color: colors.text },
  pageNumber: { marginTop: 12, textAlign: 'center', fontFamily: fonts.medium, fontSize: 12, lineHeight: 18, color: colors.textSub },

  pager: { minHeight: 52, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  pageBtn: { minWidth: 96, height: 44, flexDirection: 'row', alignItems: 'center', gap: 4 },
  prevText: { fontFamily: fonts.semibold, fontSize: 13, lineHeight: 19, color: colors.textSub },
  nextText: { fontFamily: fonts.bold, fontSize: 13, lineHeight: 19, color: colors.green800 },

  compareSub: { marginTop: 8, marginBottom: 10, textAlign: 'center', fontFamily: fonts.regular, fontSize: 12, lineHeight: 18, color: colors.textSub },
  compareHead: { fontFamily: fonts.semibold, fontSize: 13, lineHeight: 19, color: colors.textSub },
  compareLabels: { flexDirection: 'row', justifyContent: 'space-between', marginBottom: 8 },
  compareLabel: { fontFamily: fonts.bold, fontSize: 13, lineHeight: 18, color: colors.green800 },
  slider: { height: 292, borderRadius: 9, backgroundColor: colors.surface, overflow: 'hidden' },
  handleLine: { position: 'absolute', top: 0, bottom: 0, width: 2, backgroundColor: colors.raised },
  handle: { position: 'absolute', top: 112, width: 32, height: 32, borderRadius: 16, backgroundColor: colors.raised, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: colors.line },
  handleText: { fontFamily: fonts.bold, fontSize: 12, color: colors.text },
  compareButtons: { flexDirection: 'row', gap: 8 },
  compareBtn: { flex: 1, height: 40, borderRadius: 8, borderWidth: 1, borderColor: colors.line, alignItems: 'center', justifyContent: 'center' },
  compareBtnText: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.text },
});
