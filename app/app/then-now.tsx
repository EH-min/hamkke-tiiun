import { useLocalSearchParams, useRouter } from 'expo-router';
import { useState } from 'react';
import { Image, type ImageLoadEvent, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { AppBar } from '@/components/AppBar';
import { Button } from '@/components/Button';
import { Icon } from '@/components/Icon';
import { colors, fonts } from '@/config/theme';
import { useAuth } from '@/hooks/useAuth';
import { useCultivation, usePastCultivations } from '@/hooks/useCultivation';
import { useShareImage } from '@/hooks/useShareImage';
import { usePhotoStatus } from '@/hooks/usePhotoUrls';
import { useSavedRecordsState } from '@/hooks/useSavedRecords';
import { useToday } from '@/hooks/useToday';
import { useUser } from '@/hooks/useUser';
import { stepTitle, STEP_ORDER, stepNumber } from '@/services/cultivation';
import { daysBetween, formatMonthDay } from '@/services/kst';
import { pickPhoto } from '@/services/photoPick';
import { coverPath } from '@/services/records';
import { stepImage } from '@/services/stepImages';
import type { PlantType, RoadmapStep } from '@/types/enums';
import type { RecordDoc } from '@/types/record';

// S13 그때와 지금 (02-ux.md, 아이용): 첫 기록과 최신 기록의 식물 사진(클로즈업 우선, 없으면 대표 사진)을 나란히, "N일 동안 이만큼 자랐어요!", 모은 단계 스티커 ①~⑤.
// 기록이 하나뿐이면 "첫 사진을 남겼어요!", 하나도 없으면 "첫 사진을 남겨 볼까요?"다.
// [이미지로 공유]: 이름·제목·사진·스티커 부분만 그림으로 캡처해 공유창에 넘긴다(버튼은 담지 않는다). 사진 주소는 보내지 않는다. 사진이 있는 두 상태(첫 사진만, 첫날과 최근)에서 보인다.
// TODO(docs): [이미지로 공유]의 위치([홈으로] 바로 위, 보조 버튼)와 공유 그림의 모양(문구·워터마크 없음)은 시안에 없어 임시로 정했다.
// TODO(docs): 같은 날 기록만 있어 N이 0일 때의 제목, 가장 최근 기록이 오늘이 아닐 때의 "오늘" 라벨 문구는 시안에 없어 임시로 두었다.
// TODO(docs): 저장 직후 "첫 새싹이 난 날" S13 미리보기로 보내는 규칙은 아직 정해지지 않아 연결하지 않았다 (02-ux.md F2).

type Shot = { date: string; paths: string[] };

// 기록의 식물 사진 후보: 클로즈업이 있으면 그것, 그다음 대표 사진 (06-app.md). 앞의 사진을 열지 못하면 뒤의 사진을 쓴다.
function plantPaths(r: RecordDoc): string[] {
  const close = r.photos.find((p) => p.usable !== false && p.plant_closeup)?.path;
  const cover = coverPath(r);
  return [close, cover].filter((p, i, all): p is string => !!p && all.indexOf(p) === i);
}

export default function ThenNowScreen() {
  const router = useRouter();
  const { cid: cidParam } = useLocalSearchParams<{ cid?: string }>();
  const { user } = useAuth();
  const { user: profile, loading: profileLoading } = useUser(user?.uid);
  const activeId = profile?.active_cultivation_id;
  const { loading: pastLoading, past } = usePastCultivations(user?.uid, !activeId);
  const cid = cidParam ?? activeId ?? past[0]?.id;
  const { loading: cultivationLoading, cultivation, failed: cultivationFailed, reload: reloadCultivation } = useCultivation(user?.uid, cid);
  const { records, failed, reload } = useSavedRecordsState(user?.uid, cid);
  const [broken, setBroken] = useState<Record<string, true>>({});
  const today = useToday();
  const who = profile?.call_name ?? '아이';
  const [loaded, setLoaded] = useState<Record<string, true>>({}); // 이미지가 실제로 뜬 주소
  // 사진 칸 높이 (02-ux.md S13 사진 비율): 사진마다 원본 비율(가로/세로)을 읽어 잘리지 않게 보여 주고,
  // 두 칸 높이는 더 긴 쪽에 맞춘다(칸 폭 × 1.5까지). 비율을 읽기 전에는 이전 높이(195)를 쓴다.
  const [ratios, setRatios] = useState<Record<string, number>>({}); // 주소 → 가로/세로
  const [colWidth, setColWidth] = useState(0);

  // 사진이 있는 저장 기록을 오래된 순으로. 첫 기록과 최신 기록을 고른다.
  const shots: Shot[] = (records ?? [])
    .slice()
    .sort((a, b) => a.data.record_date.localeCompare(b.data.record_date) || a.data.created_at.toMillis() - b.data.created_at.toMillis())
    .map((r) => ({ date: r.data.record_date, paths: plantPaths(r.data) }))
    .filter((s) => s.paths.length > 0);
  const first = shots[0];
  const latest = shots.length > 1 ? shots[shots.length - 1] : undefined;
  const status = usePhotoStatus([...(first?.paths ?? []), ...(latest?.paths ?? [])]);
  const ph = { urls: status.urls, failed: { ...status.failed, ...broken } };
  const onBroken = (path?: string) => path && setBroken((b) => ({ ...b, [path]: true }));
  const firstPick = first ? pickPhoto(first.paths, ph) : undefined;
  const latestPick = latest ? pickPhoto(latest.paths, ph) : undefined;
  // 공유는 화면에 놓일 사진(첫 사진 화면은 한 장, 비교 화면은 두 장)이 모두 뜬 뒤에만 연다.
  // 주소를 받는 중이거나 끝내 못 불러온 사진이 하나라도 있으면(빈칸이 생긴다) 막는다.
  const showingPhotos = !failed && !cultivationFailed && !!cultivation && !!first;
  // 사진이 내려가거나(오류 화면) 사진 칸 수가 바뀌면(한 장 ↔ 두 장) 이전 Image의 로딩 완료 기록을 비운다. 키는 "자리|주소"다.
  const photoSlots = showingPhotos ? (latest ? 2 : 1) : 0;
  const [loadedSlots, setLoadedSlots] = useState(photoSlots);
  if (loadedSlots !== photoSlots) {
    setLoadedSlots(photoSlots);
    setLoaded({});
  }
  const loadedPick = (slot: string, p?: { uri?: string }) => !!p?.uri && !!loaded[`${slot}|${p.uri}`];
  const shotReady = showingPhotos && loadedPick('first', firstPick) && (!latest || loadedPick('latest', latestPick));
  const { ref: shotRef, share, busy } = useShareImage('그때와 지금 공유', shotReady);
  const onLoaded = (slot: string, uri?: string, e?: ImageLoadEvent) => {
    if (!uri) return;
    const { width, height } = e?.nativeEvent.source ?? { width: 0, height: 0 };
    if (width > 0 && height > 0) setRatios((r) => (r[uri] === width / height ? r : { ...r, [uri]: width / height }));
    setLoaded((l) => (l[`${slot}|${uri}`] ? l : { ...l, [`${slot}|${uri}`]: true }));
  };
  const shownRatios = [firstPick?.uri, latest ? latestPick?.uri : undefined].map((u) => (u ? ratios[u] : undefined)).filter((r): r is number => !!r);
  const photoHeight = colWidth > 0 && shownRatios.length > 0 ? Math.min(colWidth * 1.5, Math.max(...shownRatios.map((r) => colWidth / r))) : PHOTO_FALLBACK_HEIGHT;
  const onColLayout = (w: number) => setColWidth((c) => (Math.abs(c - w) < 1 ? c : w));
  const back = () => (router.canGoBack() ? router.back() : router.replace('/'));
  const home = () => router.replace('/');

  // 읽기에 실패한 것은 없는 것과 다르다: 다시 불러올 수 있게 한다
  if (failed || cultivationFailed) {
    return (
      <Frame onBack={back}>
        <Text style={styles.sub}>{failed ? '기록을 불러오지 못했어요. 인터넷 연결을 확인하고 다시 불러와 주세요.' : '재배 정보를 불러오지 못했어요. 인터넷 연결을 확인하고 다시 불러와 주세요.'}</Text>
        <Button
          label="다시 불러오기"
          onPress={() => {
            if (failed) reload();
            if (cultivationFailed) reloadCultivation();
          }}
        />
      </Frame>
    );
  }
  if (!cultivation || !records) {
    return (
      <Frame onBack={back}>
        <Text style={styles.sub}>{profileLoading || pastLoading || cultivationLoading || !!(cid && records === null && cultivation) ? '불러오는 중이에요.' : '재배 정보를 찾을 수 없어요.'}</Text>
      </Frame>
    );
  }

  const done = cultivation.step_done_at ?? {};
  const plantType = cultivation.plant_type;
  const name = `${who}의 ${cultivation.plant_name}`;
  const stickers = (
    <>
      <View style={styles.divider} />
      <Text style={styles.section}>성장 스티커</Text>
      <View style={styles.stickers}>
        {STEP_ORDER.map((step) => (
          <Sticker key={step} step={step} plantType={plantType} title={stepTitle(cultivation, step) ?? step} collected={!!done[step]} />
        ))}
      </View>
    </>
  );

  // 기록이 하나도 없을 때
  if (!first) {
    return (
      <Frame onBack={back}>
        <Text style={[styles.headline, { marginTop: 60 }]}>첫 사진을 남겨 볼까요?</Text>
        <Text style={styles.sub}>{'오늘 모습을 남겨두면, 다음 사진과 나란히 보면서\n얼마나 자랐는지 알 수 있어요.'}</Text>
        <View style={styles.row}>
          <View style={[styles.tile, { backgroundColor: colors.surface }]}>
            <Image source={stepImage('plant', plantType)} style={styles.tileImage} accessibilityIgnoresInvertColors />
            <Text style={styles.tileText}>첫날</Text>
          </View>
          <View style={[styles.tile, { borderWidth: 1, borderColor: colors.line, backgroundColor: '#f7f9f6' }]}>
            <Image source={stepImage('leaf', plantType)} style={[styles.tileImage, { opacity: 0.4 }]} accessibilityIgnoresInvertColors />
            <Text style={[styles.tileText, { color: colors.textSub, fontFamily: fonts.medium }]}>다음 기록</Text>
          </View>
        </View>
        {/* 시안(사진 없음)에는 스티커가 없지만, 씨앗을 심은 단계는 사진 없이도 모은 것이라 보여 준다 (02-ux.md S13) */}
        {stickers}
        <View style={{ flex: 1, minHeight: 24 }} />
        {/* 촬영 화면은 진행 중인 재배에만 기록을 더한다. 지난 재배를 보고 있을 때는 이 버튼을 두지 않는다. */}
        {cid === activeId && <Button label="첫 사진 찍기" onPress={() => router.push('/capture')} />}
        <Button label="홈으로" variant="secondary" onPress={home} />
      </Frame>
    );
  }

  // 기록이 하나일 때: 첫 사진만
  if (!latest) {
    return (
      <Frame onBack={back}>
        <View ref={shotRef} collapsable={false} style={styles.shot}>
          <Text style={styles.name}>{name}</Text>
          <Text style={styles.headline}>첫 사진을 남겼어요!</Text>
          <Text style={styles.sub}>다음에 찍은 사진과 이 사진을 함께 볼 수 있어요.</Text>
          <View style={styles.row}>
            <Column label="첫날" uri={firstPick?.uri} height={photoHeight} onWidth={onColLayout} onLoaded={(e) => onLoaded('first', firstPick?.uri, e)} onBroken={() => onBroken(firstPick?.path)} date={formatMonthDay(first.date)} />
            <View style={{ flex: 1, gap: 8 }}>
              <Text style={styles.colLabel}>다음 사진</Text>
              <View style={[styles.photo, { height: photoHeight, backgroundColor: colors.surface, alignItems: 'center', justifyContent: 'center' }]}>
                <Text style={styles.waiting}>{'다음 기록에서\n비교할 수 있어요'}</Text>
              </View>
            </View>
          </View>
          {stickers}
        </View>
        <Button label="이미지로 공유" variant="secondary" loading={busy} disabled={!shotReady} loadingLabel="그림 만드는 중…" onPress={share} />
        <Button label="홈으로" variant="secondary" onPress={home} />
      </Frame>
    );
  }

  // 첫 기록과 최신 기록을 나란히
  const days = daysBetween(first.date, latest.date);
  return (
    <Frame onBack={back}>
      <View ref={shotRef} collapsable={false} style={styles.shot}>
        <Text style={styles.name}>{name}</Text>
        <Text style={styles.headline}>{days > 0 ? `${days}일 동안\n이만큼 자랐어요!` : '이만큼 자랐어요!'}</Text>
        <View style={styles.row}>
          <Column label="첫날" uri={firstPick?.uri} height={photoHeight} onWidth={onColLayout} onLoaded={(e) => onLoaded('first', firstPick?.uri, e)} onBroken={() => onBroken(firstPick?.path)} date={formatMonthDay(first.date)} />
          <Column label={latest.date === today ? '오늘' : '최근'} uri={latestPick?.uri} height={photoHeight} onLoaded={(e) => onLoaded('latest', latestPick?.uri, e)} onBroken={() => onBroken(latestPick?.path)} date={formatMonthDay(latest.date)} />
        </View>
        {stickers}
      </View>
      <Button label="이미지로 공유" variant="secondary" loading={busy} disabled={!shotReady} loadingLabel="그림 만드는 중…" onPress={share} />
      <Button label="홈으로" variant="secondary" onPress={home} />
    </Frame>
  );
}

function Frame({ children, onBack }: { children: React.ReactNode; onBack: () => void }) {
  return (
    <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
      <AppBar title="그때와 지금" variant="detail" onBack={onBack} />
      <ScrollView contentContainerStyle={styles.body} showsVerticalScrollIndicator={false}>
        {children}
      </ScrollView>
    </SafeAreaView>
  );
}

const PHOTO_FALLBACK_HEIGHT = 195;

function Column({ label, uri, date, height, onWidth, onBroken, onLoaded }: { label: string; uri?: string; date: string; height: number; onWidth?: (w: number) => void; onBroken?: () => void; onLoaded?: (e: ImageLoadEvent) => void }) {
  return (
    <View style={{ flex: 1, gap: 8 }}>
      <Text style={styles.colLabel}>{label}</Text>
      {/* 잘라 채우지 않고(contain) 원본 비율 그대로 담는다. 남는 자리는 기존 배경색 */}
      <View onLayout={onWidth ? (e) => onWidth(e.nativeEvent.layout.width) : undefined} style={[styles.photo, { height, backgroundColor: colors.surface, overflow: 'hidden' }]}>{uri ? <Image source={{ uri }} fadeDuration={0} resizeMode="contain" onLoad={onLoaded} onError={onBroken} style={StyleSheet.absoluteFill} accessibilityIgnoresInvertColors /> : null}</View>
      <Text style={styles.date}>{date}</Text>
    </View>
  );
}

// 단계 스티커: 모은 단계(달성일이 있는 단계)는 초록 번호·✓, 못 모은 단계는 흐리게. 싹 기다리기는 기간이라 모으는 단계가 아니어서 그림은 그대로 둔다.
function Sticker({ step, plantType, title, collected }: { step: RoadmapStep; plantType: PlantType; title: string; collected: boolean }) {
  const faded = !collected && step !== 'wait';
  return (
    <View style={styles.sticker} accessible accessibilityLabel={`${stepNumber(step)}단계 ${title} ${collected ? '모았어요' : '아직 못 모았어요'}`}>
      <View style={[styles.stickerBase, collected && { backgroundColor: colors.primarySoft }]}>
        <Image source={stepImage(step, plantType)} style={[styles.stickerImage, { opacity: faded ? 0.34 : 1 }]} accessibilityIgnoresInvertColors />
        {collected && (
          <View style={styles.stickerCheck}>
            <Icon name="analysis-done" size={14} />
          </View>
        )}
      </View>
      <Text style={[styles.stickerNum, collected && { color: colors.green800 }]}>{stepNumber(step)}</Text>
      <Text style={[styles.stickerTitle, !collected && { color: colors.textSub }]} numberOfLines={1}>
        {title}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.raised },
  body: { flexGrow: 1, paddingHorizontal: 24, paddingTop: 20, paddingBottom: 16, gap: 12 },
  // 공유 그림에 여백이 생기도록 안쪽 여백을 주고, 같은 만큼 바깥 여백을 빼서 화면 배치는 그대로 둔다
  shot: { gap: 12, margin: -16, padding: 16, backgroundColor: colors.raised },
  name: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.textSub },
  headline: { fontFamily: fonts.bold, fontSize: 31, lineHeight: 41, color: colors.text },
  sub: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 21, color: colors.textSub },

  row: { flexDirection: 'row', gap: 12, marginTop: 6 },
  tileImage: { width: 36, height: 36 },
  stickerImage: { width: 34, height: 34 },
  colLabel: { fontFamily: fonts.bold, fontSize: 15, lineHeight: 21, color: colors.text },
  photo: { borderRadius: 8 },
  date: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.textSub },
  waiting: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.textSub, textAlign: 'center' },
  tile: { flex: 1, height: 132, borderRadius: 8, alignItems: 'center', justifyContent: 'center', gap: 12 },
  tileText: { fontFamily: fonts.semibold, fontSize: 13, lineHeight: 19, color: colors.text },

  divider: { height: 1, backgroundColor: colors.line, marginTop: 4 },
  section: { fontFamily: fonts.bold, fontSize: 18, lineHeight: 24, color: colors.text },
  stickers: { flexDirection: 'row', justifyContent: 'space-between', marginBottom: 6 },
  sticker: { width: 56, alignItems: 'center', gap: 4 },
  stickerBase: { width: 48, height: 48, borderRadius: 24, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.surface, alignItems: 'center', justifyContent: 'center' },
  stickerCheck: { position: 'absolute', right: -4, bottom: -2, width: 17, height: 17, borderRadius: 9, backgroundColor: colors.raised, alignItems: 'center', justifyContent: 'center' },
  stickerNum: { fontFamily: fonts.bold, fontSize: 11, lineHeight: 17, color: colors.textSub },
  stickerTitle: { fontFamily: fonts.semibold, fontSize: 11, lineHeight: 17, color: colors.text, textAlign: 'center' },
});
