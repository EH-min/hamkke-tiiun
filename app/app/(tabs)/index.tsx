import { doc, getDoc } from 'firebase/firestore';
import { useRouter } from 'expo-router';
import { useEffect, useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { AppBar } from '@/components/AppBar';
import { Button } from '@/components/Button';
import { CultivationCard } from '@/components/CultivationCard';
import { GuideCard } from '@/components/GuideCard';
import { Icon } from '@/components/Icon';
import { ListRow } from '@/components/ListRow';
import { colors, fonts } from '@/config/theme';
import { useAuth } from '@/hooks/useAuth';
import { useCultivation, usePastCultivations } from '@/hooks/useCultivation';
import { useUser } from '@/hooks/useUser';
import { signOut } from '@/services/auth';
import { circledStep, displayStep, plantedDay, stepGuide, stepNumber, stepTitle } from '@/services/cultivation';
import { DUMMY_DRAFT_ARRIVED, dummyRecentRecords } from '@/services/dummyRecords';
import { getFirebaseDb } from '@/services/firebase';
import { kitImage } from '@/services/kits';
import { formatMonthDay, todayKst } from '@/services/kst';
import type { AlbumDoc } from '@/types/album';
import type { CultivationDoc } from '@/types/cultivation';

// S4 홈 (02-ux.md). 재배 카드와 오늘의 가이드는 재배 문서에서 만든다.
// TODO(docs): 이동 대상 화면(S5 로드맵, S13 그때와 지금, S6 촬영, S7 초안, S9 기록 상세, S10 재배 완료, S11 앨범)이 생기면 onPress를 연결한다.
// TODO(docs): 오늘의 가이드가 "늦으면 조금 더 기다려 봐요"로 바뀌는 기준(예상 시기)은 템플릿에 날짜가 없어 아직 적용하지 않는다.
// TODO(docs): 백엔드 PR #5(가족 활동 추천)와 가이드의 관계가 정해지면 가이드 출처를 바꾼다. 지금은 템플릿 schedule의 guides/questions다.
const todo = () => {};

export default function HomeScreen() {
  const { user } = useAuth();
  const { user: profile } = useUser(user?.uid);
  const activeId = profile?.active_cultivation_id;
  const { loading, cultivation } = useCultivation(user?.uid, activeId);
  const { past } = usePastCultivations(user?.uid, !activeId);

  return (
    <SafeAreaView style={styles.safe} edges={['top']}>
      <AppBar title="함께틔운" />
      <ScrollView style={styles.scroll} contentContainerStyle={styles.content}>
        {cultivation ? (
          <ActiveHome cultivation={cultivation} />
        ) : !activeId ? (
          <PastHome callName={profile?.call_name} past={past} uid={user?.uid} />
        ) : loading ? null : (
          <Text style={styles.empty}>재배 정보를 불러오지 못했어요. 잠시 후 다시 열어 주세요.</Text>
        )}

        {/* TODO(docs): 로그아웃은 S12 마이로 옮긴다. 마이가 생기기 전까지 개발 빌드에서만 보인다. */}
        {__DEV__ && (
          <Pressable onPress={() => signOut()} accessibilityRole="button" accessibilityLabel="로그아웃">
            <Text style={styles.devLink}>로그아웃 (개발용)</Text>
          </Pressable>
        )}
      </ScrollView>
    </SafeAreaView>
  );
}

function ActiveHome({ cultivation }: { cultivation: CultivationDoc }) {
  const today = todayKst();
  const step = displayStep(cultivation, today);
  const guide = stepGuide(cultivation, step);
  const records = dummyRecentRecords(cultivation, step);
  const draft = DUMMY_DRAFT_ARRIVED; // TODO(docs): 저장 안 된 draft 기록이 있을 때 (records 구독)
  const image = kitImage(cultivation.kit_id);
  const title = stepTitle(cultivation, step) ?? '';

  return (
    <>
      {draft && (
        <Pressable onPress={todo} accessibilityRole="button" accessibilityLabel="오늘의 일기 초안이 도착했어요. 초안 확인하기" style={styles.draftCard}>
          <View style={styles.badge}>
            <Text style={styles.badgeText}>초안 도착</Text>
          </View>
          <Text style={styles.draftTitle}>오늘의 일기 초안이 도착했어요</Text>
          <Text style={styles.draftLink}>초안 확인하기 ›</Text>
        </Pressable>
      )}

      <CultivationCard
        dayText={`심은 지 ${plantedDay(cultivation, today)}일째`}
        plantName={cultivation.plant_name}
        stepText={draft ? `${circledStep(step)} ${title}` : `${stepNumber(step)}단계 · ${title}`}
        image={image}
        progress={stepNumber(step)}
        compact={draft}
        onRoadmap={todo}
        onCompare={todo}
      />

      {guide && <GuideCard guide={guide.guide} question={guide.question} onCapture={todo} />}

      {/* ④ 단계 이후 노출 (02-ux.md) */}
      {stepNumber(step) >= 4 && <Button label="수확했어요" variant="secondary" onPress={todo} />}

      <View style={styles.section}>
        <Text style={styles.sectionTitle}>최근 기록</Text>
        {records.length === 0 ? (
          <Text style={styles.empty}>사진을 찍어 첫 기록을 남겨 보세요.</Text>
        ) : (
          <View style={styles.list}>
            {records.map((r) => (
              <ListRow key={r.id} title={r.title} subtitle={r.subtitle} image={r.image} onPress={todo} />
            ))}
          </View>
        )}
      </View>
    </>
  );
}

// 진행 중인 재배가 없을 때. 지난 재배가 있으면 이 화면이 보이고, 없으면 루트 레이아웃이 S3으로 보낸다.
function PastHome({ callName, past, uid }: { callName?: string; past: { id: string; data: CultivationDoc }[]; uid?: string }) {
  const router = useRouter();
  return (
    <>
      <View style={styles.newCard}>
        <Icon name="sprout-large" size={46} />
        <Text style={styles.newTitle}>새 재배를 시작해 볼까요?</Text>
        <View style={styles.newButton}>
          <Button label="새 재배 시작" onPress={() => router.push('/start')} />
        </View>
      </View>
      {past.length > 0 && (
        <View style={styles.section}>
          <Text style={[styles.sectionTitle, styles.sectionTitleLarge]}>지난 앨범</Text>
          <View style={styles.list}>
            {past.map((p) => (
              <PastAlbumRow key={p.id} uid={uid} id={p.id} cultivation={p.data} callName={callName} />
            ))}
          </View>
        </View>
      )}
    </>
  );
}

function PastAlbumRow({ uid, id, cultivation, callName }: { uid?: string; id: string; cultivation: CultivationDoc; callName?: string }) {
  // 기록 개수는 앨범 문서(users/{uid}/albums/{cid})의 챕터에서 센다. 앨범이 없거나 읽지 못하면 개수 없이 보여 준다.
  const [count, setCount] = useState<number | null>(null);
  useEffect(() => {
    const db = uid ? getFirebaseDb() : null;
    if (!uid || !db) return;
    let alive = true;
    getDoc(doc(db, 'users', uid, 'albums', id))
      .then((s) => {
        if (alive && s.exists()) setCount((s.data() as AlbumDoc).chapters.reduce((n, c) => n + c.record_ids.length, 0));
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [uid, id]);

  const end = cultivation.harvested_at ?? cultivation.planted_at;
  const period = `${formatMonthDay(cultivation.planted_at)} – ${formatMonthDay(end)}`;
  return (
    <ListRow
      title={`${callName ?? '아이'}의 ${cultivation.plant_name} 이야기`}
      subtitle={count === null ? period : `${period} · 기록 ${count}개`}
      image={kitImage(cultivation.kit_id)}
      onPress={todo}
    />
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.raised },
  scroll: { flex: 1, backgroundColor: colors.bg },
  // 아래 40은 촬영 버튼이 하단 바 위로 겹치는 자리(30)와 여백이다.
  content: { paddingTop: 9, paddingHorizontal: 24, paddingBottom: 40, gap: 15 },
  empty: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 19, color: colors.textSub },
  devLink: { fontFamily: fonts.regular, fontSize: 12, color: colors.textSub, paddingVertical: 12, textAlign: 'center' },

  draftCard: { backgroundColor: colors.raised, borderRadius: 20, borderWidth: 1, borderColor: colors.line, padding: 14, paddingBottom: 3 },
  badge: { alignSelf: 'flex-start', height: 27, paddingHorizontal: 14, borderRadius: 20, backgroundColor: colors.primarySoft, justifyContent: 'center' },
  badgeText: { fontFamily: fonts.semibold, fontSize: 12, lineHeight: 16, color: colors.green800 },
  draftTitle: { fontFamily: fonts.bold, fontSize: 17, lineHeight: 23, color: colors.text, marginTop: 7 },
  draftLink: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 19, color: colors.green800, paddingVertical: 8 },

  section: { marginTop: 11, gap: 10 },
  sectionTitle: { fontFamily: fonts.bold, fontSize: 19, lineHeight: 26, color: colors.text },
  sectionTitleLarge: { fontSize: 20, lineHeight: 27 },
  list: { gap: 8 },

  newCard: { backgroundColor: colors.primarySoft, borderRadius: 20, padding: 20, paddingBottom: 31, marginTop: 5 },
  newTitle: { fontFamily: fonts.bold, fontSize: 24, lineHeight: 33, color: colors.text, marginTop: 18 },
  newButton: { marginTop: 45 },
});
