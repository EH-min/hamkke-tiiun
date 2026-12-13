import { useRouter } from 'expo-router';
import { Image, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { AppBar } from '@/components/AppBar';
import { Icon } from '@/components/Icon';
import { ManagementGuide } from '@/components/ManagementGuide';
import { colors, fonts } from '@/config/theme';
import { useAuth } from '@/hooks/useAuth';
import { useCultivation, usePastCultivations } from '@/hooks/useCultivation';
import { usePhotoUrls } from '@/hooks/usePhotoUrls';
import { useSavedRecords } from '@/hooks/useSavedRecords';
import { useToday } from '@/hooks/useToday';
import { useUser } from '@/hooks/useUser';
import { displayStep, plantedDay, STEP_ORDER, stepGuide, stepNumber, stepTitle } from '@/services/cultivation';
import { formatMonthDay } from '@/services/kst';
import { expectedHarvestDate } from '@/services/situation';
import { recordStep, thumbPath } from '@/services/records';
import { stepImage } from '@/services/stepImages';
import type { CultivationDoc, ManagementScheduleItem } from '@/types/cultivation';
import type { PlantType, RoadmapStep } from '@/types/enums';
import type { RecordDoc } from '@/types/record';

// S5 성장 로드맵 (02-ux.md): 단계 5개 세로 목록. 지난 단계는 ✓와 달성일·사진, 현재 단계는 가이드 목록, 앞 단계는 "예정", ⑤는 예상 시기만.
// 현재 단계는 display_step 기준(심은 다음 날부터 ②)이다.
// TODO(docs): 가이드의 짧은 제목(시안의 "잎 세기"·"키 재기"·"솎아주기")은 템플릿(schedule)에 없어서 안내 문장을 그대로 보여 준다.
// TODO(docs): 기록 없이 지난 단계 문구는 문서의 "지나감 · 기록 없음"을 쓰되, 시안이 싹 기다리기만 "지난 기간"으로 둬서 같은 규칙으로 따랐다.
// 2026-12-13 개편(02-ux.md S5): 관리 일정은 바로 앞 생육 단계 아래 '다음에 할 일'·'지난 관리 안내'로, ⑤는 "M월 D일쯤 · 평균 성장기간 기준".
type State = 'achieved' | 'period' | 'skipped' | 'current' | 'future';

// 생육 단계마다 바로 뒤에 놓인 관리 일정(솎아주기 → 새싹 만나기, 지지대 → 잎이 자라요). 옛 재배는 schedule 순서 그대로 따른다.
function managementAfter(c: CultivationDoc): Partial<Record<RoadmapStep, ManagementScheduleItem[]>> {
  const out: Partial<Record<RoadmapStep, ManagementScheduleItem[]>> = {};
  let last: RoadmapStep | null = null;
  for (const item of c.schedule) {
    if (item.kind === 'growth') last = item.step;
    else if (last) (out[last] ??= []).push(item);
  }
  return out;
}

// ⑤ 수확 예상 시기: 열매 작물은 날짜 대신 익는 모습으로, 성장기간이 없으면 미정
function harvestHint(c: CultivationDoc): { line: string; note?: string } {
  if (c.plant_type === 'fruiting') return { line: '열매가 제 색으로 익으면 수확해요' };
  const date = expectedHarvestDate(c);
  return date ? { line: `${formatMonthDay(date)}쯤 · 평균 성장기간 기준`, note: '환경에 따라 달라질 수 있어요' } : { line: '예상 시기 미정' };
}

// 단계별 달성일 사진: 그 단계로 저장된 기록 중 달성일의 기록, 없으면 가장 이른 기록
function achievedPhoto(records: { id: string; data: RecordDoc }[], step: RoadmapStep, doneAt: string | undefined): string | undefined {
  const mine = records.filter((r) => recordStep(r.data) === step).sort((a, b) => a.data.record_date.localeCompare(b.data.record_date) || a.data.created_at.toMillis() - b.data.created_at.toMillis());
  const pick = mine.find((r) => r.data.record_date === doneAt) ?? mine[0];
  return pick ? thumbPath(pick.data) : undefined;
}

// 단계로 저장된 기록 중 가장 이른 기록 날짜. 달성일이 없는 ② 싹 기다리기에서 사진을 찍은 날로 보여 준다.
function earliestRecordDate(records: { id: string; data: RecordDoc }[], step: RoadmapStep): string | undefined {
  return records.filter((r) => recordStep(r.data) === step).map((r) => r.data.record_date).sort()[0];
}

export default function RoadmapScreen() {
  const router = useRouter();
  const { user } = useAuth();
  const { user: profile, loading: profileLoading } = useUser(user?.uid);
  const activeId = profile?.active_cultivation_id;
  const { loading: pastLoading, past } = usePastCultivations(user?.uid, !activeId);
  const cid = activeId ?? past[0]?.id; // 진행 중인 재배가 없으면 가장 최근에 끝난 재배를 보여 준다
  const { loading: cultivationLoading, cultivation } = useCultivation(user?.uid, cid);
  const loading = profileLoading || (!activeId && pastLoading) || cultivationLoading;
  const records = useSavedRecords(user?.uid, cid);
  const today = useToday();

  const paths = cultivation && records ? STEP_ORDER.map((s) => achievedPhoto(records, s, cultivation.step_done_at?.[s])).filter((p): p is string => !!p) : [];
  const urls = usePhotoUrls(paths);

  return (
    <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
      <AppBar title="성장 로드맵" variant="detail" onBack={() => (router.canGoBack() ? router.back() : router.replace('/'))} />
      {!cultivation ? (
        <Text style={[styles.sub, { paddingHorizontal: 24 }]}>{loading ? '재배 정보를 불러오는 중이에요.' : '재배 정보를 불러오지 못했어요. 뒤로 가서 다시 열어 주세요.'}</Text>
      ) : (
        <Body c={cultivation} today={today} records={records} urls={urls} />
      )}
    </SafeAreaView>
  );
}

function Body({ c, today, records, urls }: { c: CultivationDoc; today: string; records: { id: string; data: RecordDoc }[] | null; urls: Record<string, string> }) {
  const finished = c.status === 'done';
  // 수확 없이 끝낸 재배(ended): 경과일은 종료일에서 멈추고, 현재 단계 카드와 오늘의 가이드는 보이지 않는다. 다른 기기에서 종료해도 열어 둔 화면이 재배 중처럼 남지 않게 한다.
  const ended = c.status === 'ended';
  // 수확일·종료일이 모두 없는 옛 재배는 날짜를 알 수 없어서 오늘 기준으로 둔다
  const asOf = c.status === 'active' ? today : (c.harvested_at ?? c.ended_at ?? today);
  const current = displayStep(c, asOf);
  const currentIndex = finished ? STEP_ORDER.length : STEP_ORDER.indexOf(current);
  const todayGuide = stepGuide(c, current);
  const item = c.schedule.find((i) => i.kind === 'growth' && i.step === current);
  // guide_index가 가이드 수를 넘으면 stepGuide처럼 첫 가이드로 본다
  const guideIndex = current === 'leaf' && item?.guides[c.guide_index] !== undefined ? c.guide_index : 0;
  const management = managementAfter(c);
  const harvest = harvestHint(c);

  return (
    <ScrollView contentContainerStyle={styles.body}>
      <View style={styles.head}>
        <Text style={styles.name}>{c.plant_name}</Text>
        {!finished && !ended && (
          <View style={styles.chip}>
            <Text style={styles.chipText}>{`${stepNumber(current)}단계`}</Text>
          </View>
        )}
      </View>
      <Text style={styles.sub}>{`${formatMonthDay(c.planted_at)}에 심음 · ${plantedDay(c, asOf)}일째`}</Text>
      <View style={styles.divider} />

      <View style={styles.list}>
        <View style={styles.line} />
        {STEP_ORDER.map((step, i) => {
          const doneAt = c.step_done_at?.[step];
          // 싹이 나기 전에 재배를 끝냈다면(ended) 끝낸 시점의 단계 ②는 "예정"이 아니라 지난 기간이다. 진행 중인 ②는 그대로 "현재"다.
          // 끝낸 시점의 단계가 ②이거나, 끝낸 시점의 단계 계산이 ②보다 앞이어도(같은 날 심고 끝낸 경우 등) ②로 저장한 기록이 있으면 지난 기간이다.
          const endedDuringWait = ended && step === 'wait' && !doneAt && (i === currentIndex || (!!records && earliestRecordDate(records, step) !== undefined));
          const state: State = i < currentIndex ? (doneAt ? 'achieved' : step === 'wait' ? 'period' : 'skipped') : i === currentIndex && !ended ? 'current' : endedDuringWait ? 'period' : doneAt ? 'achieved' : 'future';
          const title = `${stepNumber(step)}. ${stepTitle(c, step) ?? step}`;
          // ② 싹 기다리기는 기간이라 달성일(step_done_at)이 없다. 그 기간에 저장한 기록이 있으면 가장 이른 기록의 사진을 붙인다.
          const photo = (state === 'achieved' || state === 'period') && records ? achievedPhoto(records, step, doneAt) : undefined;
          const periodDate = state === 'period' && records ? earliestRecordDate(records, step) : undefined;
          return (
            <View key={step}>
              <View style={styles.row}>
                <Marker step={step} ring={state === 'achieved' || state === 'current'} faded={state === 'skipped' || (state === 'future' && step === 'harvest')} plantType={c.plant_type} />
                {state === 'current' ? (
                  <View style={styles.card}>
                    <View style={styles.cardHead}>
                      <Text style={styles.cardTitle}>{title}</Text>
                      <View style={[styles.chip, { height: 28 }]}>
                        <Text style={styles.chipText}>현재</Text>
                      </View>
                    </View>
                    <CurrentGuide c={c} step={step} guideIndex={guideIndex} fallback={todayGuide} harvest={harvest} />
                  </View>
                ) : (
                  <View style={styles.content}>
                    <Text style={[styles.stepTitle, state === 'future' && styles.stepTitleOff]}>{title}</Text>
                    {state === 'achieved' && doneAt ? (
                      <View style={styles.doneRow}>
                        <Icon name="analysis-done" size={14} />
                        <Text style={styles.doneText}>{formatMonthDay(doneAt)}</Text>
                      </View>
                    ) : (
                      <Text style={styles.stepSub}>{state === 'period' ? (periodDate ? `${formatMonthDay(periodDate)} · 지난 기간` : '지난 기간') : state === 'skipped' ? '지나감 · 기록 없음' : step === 'harvest' ? harvest.line : '예정'}</Text>
                    )}
                    {state === 'future' && step === 'harvest' && !!harvest.note && <Text style={styles.stepSub}>{harvest.note}</Text>}
                  </View>
                )}
                {photo && urls[photo] ? <Image source={{ uri: urls[photo] }} style={styles.photo} accessibilityIgnoresInvertColors /> : null}
              </View>
              {(management[step] ?? []).map((m) => {
                // 붙은 생육 단계가 지났으면 '지난 관리 안내'(접힘), 지금·앞으로면 '다음에 할 일'. 했는지는 알 수 없어 완료 표시는 하지 않는다 (02-ux.md S5)
                const past = state === 'achieved' || state === 'period' || state === 'skipped';
                return (
                  <View key={m.management_type} style={[styles.mgmt, state === 'future' && { opacity: 0.6 }]}>
                    <Text style={styles.mgmtLabel}>{past ? '↳ 지난 관리 안내' : '↳ 다음에 할 일'}</Text>
                    <ManagementGuide item={m} />
                  </View>
                );
              })}
            </View>
          );
        })}
      </View>
    </ScrollView>
  );
}

// 현재 단계 카드 안: 가이드가 여럿이면 목록(오늘 것 강조), 하나면 "오늘의 가이드" + 질문 (시안 ①·②·③·④)
function CurrentGuide({ c, step, guideIndex, fallback, harvest }: { c: CultivationDoc; step: RoadmapStep; guideIndex: number; fallback: { guide: string; question: string } | null; harvest: { line: string; note?: string } }) {
  const item = c.schedule.find((i) => i.kind === 'growth' && i.step === step);
  const guides = item?.guides ?? [];
  const question = item?.questions[guideIndex] ?? item?.questions[0] ?? fallback?.question;

  // ⑤ 수확은 현재여도 예상 시기만 보여 준다 (02-ux.md S5)
  if (step === 'harvest')
    return (
      <View style={{ gap: 2 }}>
        <Text style={styles.stepSub}>{harvest.line}</Text>
        {!!harvest.note && <Text style={styles.stepSub}>{harvest.note}</Text>}
      </View>
    );

  if (guides.length <= 1) {
    return (
      <>
        <Text style={styles.todayLabel}>오늘의 가이드</Text>
        <Text style={styles.todayGuide}>{fallback?.guide ?? guides[0] ?? ''}</Text>
        {!!question && (
          <>
            <View style={styles.cardLine} />
            <Text style={styles.question}>{question}</Text>
          </>
        )}
      </>
    );
  }

  return (
    <>
      <View style={{ gap: 4 }}>
        {guides.map((g, i) =>
          i === guideIndex ? (
            <View key={g} style={styles.todayBox}>
              <View style={styles.todayBar} />
              <Text style={styles.todayText}>{g}</Text>
              <Text style={styles.todayTag}>오늘</Text>
            </View>
          ) : (
            <Dot key={g} text={g} />
          ),
        )}
      </View>
      {!!question && (
        <>
          <View style={styles.cardLine} />
          <Text style={styles.question}>{question}</Text>
        </>
      )}
    </>
  );
}

function Dot({ text }: { text: string }) {
  return (
    <View style={styles.dotRow}>
      <View style={styles.dot} />
      <Text style={styles.dotText}>{text}</Text>
    </View>
  );
}

// 42칸 원 + 안의 단계 그림. 달성·현재 단계는 초록 테두리, 기록 없이 지난 단계와 앞의 수확은 흐리게 (시안)
function Marker({ step, ring, faded, plantType }: { step: RoadmapStep; ring: boolean; faded: boolean; plantType: PlantType }) {
  return (
    <View style={[styles.marker, ring && styles.markerRing]}>
      <Image source={stepImage(step, plantType)} style={[styles.markerImage, { opacity: faded ? 0.43 : 1 }]} accessibilityIgnoresInvertColors />
    </View>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.raised },
  body: { paddingHorizontal: 24, paddingTop: 12, paddingBottom: 24 },
  head: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  name: { flex: 1, fontFamily: fonts.bold, fontSize: 27, lineHeight: 33, color: colors.text },
  chip: { minWidth: 43, height: 28, paddingHorizontal: 14, borderRadius: 14, backgroundColor: colors.surface, alignItems: 'center', justifyContent: 'center' },
  chipText: { fontFamily: fonts.bold, fontSize: 12, lineHeight: 18, color: colors.green800 },
  sub: { marginTop: 6, fontFamily: fonts.medium, fontSize: 14, lineHeight: 20, color: colors.textSub },
  divider: { marginTop: 14, height: 1, backgroundColor: colors.line },

  list: { marginTop: 16 },
  line: { position: 'absolute', left: 20, top: 26, bottom: 26, width: 1, backgroundColor: colors.line },
  row: { minHeight: 74, flexDirection: 'row', gap: 14 },
  marker: { width: 42, height: 42, marginTop: 8, borderRadius: 21, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.raised, alignItems: 'center', justifyContent: 'center' },
  markerRing: { borderWidth: 1.5, borderColor: colors.green800 },
  markerImage: { width: 28, height: 28 },
  content: { flex: 1, paddingTop: 10, gap: 1 },
  stepTitle: { fontFamily: fonts.semibold, fontSize: 17, lineHeight: 23, color: colors.text },
  stepTitleOff: { fontFamily: fonts.medium, color: colors.textSub },
  stepSub: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.textSub },
  doneRow: { flexDirection: 'row', alignItems: 'center', gap: 5, minHeight: 19 },
  doneText: { fontFamily: fonts.semibold, fontSize: 13, lineHeight: 19, color: colors.textSub },
  mgmt: { marginLeft: 56, marginTop: -4, marginBottom: 14, gap: 6 },
  mgmtLabel: { fontFamily: fonts.semibold, fontSize: 12, lineHeight: 18, color: colors.green800 },
  photo: { position: 'absolute', right: 0, top: 6, width: 58, height: 58, borderRadius: 8, backgroundColor: colors.surface },

  card: { flex: 1, marginLeft: -4, marginBottom: 12, padding: 13, borderRadius: 12, borderWidth: 1.1, borderColor: colors.green800, backgroundColor: colors.raised, gap: 10 },
  cardHead: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  cardTitle: { flex: 1, fontFamily: fonts.bold, fontSize: 18, lineHeight: 24, color: colors.text },
  cardLine: { height: 1, backgroundColor: colors.line },
  todayLabel: { fontFamily: fonts.bold, fontSize: 12, lineHeight: 18, color: colors.green800 },
  todayGuide: { fontFamily: fonts.bold, fontSize: 17, lineHeight: 25, color: colors.text },
  question: { fontFamily: fonts.medium, fontSize: 14, lineHeight: 21, color: colors.textSub },
  dotRow: { flexDirection: 'row', alignItems: 'center', gap: 7, minHeight: 29, paddingLeft: 3 },
  dot: { width: 4, height: 4, borderRadius: 2, backgroundColor: colors.gray500 },
  dotText: { flex: 1, fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.textSub },
  // 시안의 오늘 가이드 바탕(#f7f9f6)과 왼쪽 막대
  todayBox: { minHeight: 59, justifyContent: 'center', paddingVertical: 9, paddingLeft: 12, paddingRight: 44, borderRadius: 7, backgroundColor: '#f7f9f6' },
  todayBar: { position: 'absolute', left: 0, top: 11, bottom: 13, width: 3, borderRadius: 1.5, backgroundColor: colors.green800 },
  todayText: { fontFamily: fonts.bold, fontSize: 15, lineHeight: 21, color: colors.text },
  todayTag: { position: 'absolute', right: 8, top: 10, fontFamily: fonts.bold, fontSize: 12, lineHeight: 18, color: colors.green800 },
});
