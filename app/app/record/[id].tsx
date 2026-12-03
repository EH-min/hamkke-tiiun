import { useLocalSearchParams, useRouter } from 'expo-router';
import { useEffect, useRef, useState, type ComponentRef } from 'react';
import { ActivityIndicator, Image, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { AppBar } from '@/components/AppBar';
import { Button } from '@/components/Button';
import { ActionButton, BottomSheet, CareCard, CompareCard, ExcludedBanner, PhotoStrip, ProgressSteps, SheetTitle } from '@/components/RecordParts';
import { colors, fonts } from '@/config/theme';
import { useAuth } from '@/hooks/useAuth';
import { usePhotoUrls } from '@/hooks/usePhotoUrls';
import { hasPendingCleanup } from '@/hooks/useOpenRecord';
import { useRecord } from '@/hooks/useRecord';
import { useUser } from '@/hooks/useUser';
import { ApiError, freeRecord, redraftRecord, retryRecord, saveRecord } from '@/services/api';
import { formatDateDay, formatMonthDay } from '@/services/kst';
import type { RetakeReason, RoadmapStep } from '@/types/enums';
import type { RecordDoc } from '@/types/record';

// S7 기록 쓰기 (02-ux.md, 06-app.md): record.status 하나로 화면을 나눈다. 분석 결과는 Firestore 구독으로 받는다.
// TODO(docs): 저장 뒤에는 S8 그날 / S13 미리보기로 가야 한다. 두 화면이 생기면 router.replace('/')를 바꾼다.
// TODO(docs): 단계 이름(수확·꽃)과 TOO_DARK/TOO_BRIGHT 재촬영 제목은 시안·문서에 한 곳으로 정해진 문구가 없어 임시로 둔다.
const STALE_MS = 5 * 60 * 1000; // 5분 넘게 진행이 없으면 "시간이 오래 걸리고 있어요" (02-ux.md)
const STEP_LABEL: Record<RoadmapStep, string> = { plant: '씨앗 심기', wait: '싹 기다리기', sprout: '새싹 만나기', leaf: '잎이 자라요', harvest: '수확·꽃' };
const STEPS = Object.keys(STEP_LABEL) as RoadmapStep[];
const RETAKE: Record<RetakeReason, { title: string; tip: string }> = {
  BLURRY: { title: '사진이 흔들렸어요', tip: '두 손으로 잡고 찍어 주세요.' },
  TOO_DARK: { title: '사진이 너무 어두워요', tip: '조명이 켜진 곳에서 식물이 밝게 보이도록 다시 찍어 주세요.' },
  TOO_BRIGHT: { title: '사진이 너무 밝아요', tip: '빛이 직접 닿지 않는 곳에서 다시 찍어 주세요.' },
  IRRELEVANT: { title: '틔운이 잘 보이지 않아요', tip: '화분이 화면 가운데 오게 찍어 주세요.' },
  UNSAFE: { title: '이 사진은 쓸 수 없어요', tip: '다른 사진으로 다시 찍어 주세요.' },
};
const SUBJECT: Record<string, string> = { child: '아이 사진', plant: '식물 사진', both: '함께 찍은 사진' };

function errorMessage(e: unknown): string {
  const code = e instanceof ApiError ? e.code : '';
  if (code === 'RECORD_NOT_SAVABLE') return '지금은 저장할 수 없는 기록이에요.';
  if (code === 'ALBUM_BUILDING') return '앨범을 만드는 중이에요. 잠시 뒤 다시 저장해 주세요.';
  if (code === 'NETWORK') return '인터넷 연결을 확인하고 다시 시도해 주세요.';
  if (e instanceof ApiError && e.status === 409) return '이미 처리 중이에요. 잠시 뒤 다시 확인해 주세요.';
  return '요청을 보내지 못했어요. 다시 시도해 주세요.';
}

function useRun() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const running = useRef(false); // 버튼을 아주 빠르게 두 번 눌러도 요청이 겹치지 않게 한다
  // 응답이 늦게 와서 그 사이 사용자가 이 화면을 나갔다면, 성공 뒤 이동(after)을 하지 않는다. 새로 연 화면을 덮어쓰지 않게 한다.
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  async function run(fn: () => Promise<unknown>, after?: () => void) {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    setError(null);
    try {
      await fn();
      if (mounted.current) after?.();
    } catch (e) {
      setError(errorMessage(e));
    }
    running.current = false;
    setBusy(false);
  }
  return { busy, error, run };
}

export default function RecordScreen() {
  const router = useRouter();
  const { id } = useLocalSearchParams<{ id: string }>();
  const { user } = useAuth();
  const { user: profile } = useUser(user?.uid);
  const { loading, record } = useRecord(user?.uid, id);
  const [manual, setManual] = useState(false);
  // 이 화면에서 저장을 시작했으면 true. 서버가 saved를 쓴 뒤 사진 정리에서 실패(503)해도 입력과 [저장]을 유지해 같은 요청을 다시 보낼 수 있게 한다.
  const [saving, setSaving] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const status = record?.status;

  // 5분 경과 확인용으로 분석 중에만 30초마다 현재 시각을 갱신한다
  useEffect(() => {
    if (status !== 'analyzing') return;
    const t = setInterval(() => setNow(Date.now()), 30_000);
    return () => clearInterval(t);
  }, [status]);
  // 이미 저장된 기록은 상세(S9)에서 본다
  useEffect(() => {
    if (record && status === 'saved' && !saving && !hasPendingCleanup(record)) router.replace('/');
  }, [record, status, saving, router]);

  const who = profile?.call_name ?? '아이';
  if (loading) {
    return (
      <Screen title="일기 쓰기">
        <ActivityIndicator color={colors.text} style={{ marginTop: 40 }} />
      </Screen>
    );
  }
  if (!record) {
    return (
      <Screen title="일기 쓰기">
        <Text style={styles.sub}>기록을 찾을 수 없어요.</Text>
      </Screen>
    );
  }

  const stale = record.status === 'analyzing' && now - (record.updated_at?.toMillis?.() ?? now) > STALE_MS;
  if (manual && (record.status === 'failed' || saving)) return <Editor key="manual" rid={id} record={record} who={who} manual onSave={() => setSaving(true)} />;
  switch (record.status) {
    case 'analyzing':
      return stale ? <Failed rid={id} record={record} stuck onManual={() => {}} /> : <Analyzing record={record} />;
    case 'needs_retake':
      return <Retake rid={id} record={record} />;
    case 'failed':
      return <Failed rid={id} record={record} onManual={() => setManual(true)} />;
    case 'draft':
      return <Editor key={record.analysis_run} rid={id} record={record} who={who} onSave={() => setSaving(true)} />;
    case 'saved':
      return saving || hasPendingCleanup(record) ? <Editor key={record.analysis_run} rid={id} record={record} who={who} onSave={() => {}} /> : null;
    default:
      return null;
  }
}

function Screen({ title, children, footer, onBack }: { title: string; children: React.ReactNode; footer?: React.ReactNode; onBack?: () => void }) {
  const router = useRouter();
  return (
    <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
      <AppBar title={title} variant="detail" onBack={onBack ?? (() => router.back())} />
      <ScrollView contentContainerStyle={styles.body} keyboardShouldPersistTaps="handled">
        {children}
      </ScrollView>
      {footer && <View style={styles.footer}>{footer}</View>}
    </SafeAreaView>
  );
}

function Heading({ date, count, title }: { date: string; count?: number; title: string }) {
  return (
    <View style={{ gap: 4 }}>
      <View style={styles.dateRow}>
        <Text style={styles.date}>{formatDateDay(date)}</Text>
        {count !== undefined && <Text style={styles.count}>사진 {count}장</Text>}
      </View>
      <Text style={styles.title}>{title}</Text>
    </View>
  );
}

// A. 분석 중
function Analyzing({ record }: { record: RecordDoc }) {
  const urls = usePhotoUrls(record.photos.map((p) => p.path));
  return (
    <Screen title="일기 쓰기" footer={<Button label="저장" disabled />}>
      <Heading date={record.record_date} count={record.photos.length} title="일기 초안을 만들고 있어요" />
      <PhotoStrip photos={record.photos} urls={urls} height={86} />
      <ProgressSteps progress={record.progress ?? 'checking'} free={record.kind === 'free'} />
      <Text style={styles.sub}>{'다른 화면에 가도 괜찮아요.\n초안이 준비되면 홈에 표시돼요.'}</Text>
    </Screen>
  );
}

// E. 실패 / 5분 넘게 진행 없음
function Failed({ rid, record, stuck, onManual }: { rid: string; record: RecordDoc; stuck?: boolean; onManual: () => void }) {
  const { busy, error, run } = useRun();
  const urls = usePhotoUrls(stuck ? record.photos.map((p) => p.path) : []);
  const blocked = record.error === 'AI_BLOCKED';
  const title = stuck ? '시간이 오래 걸리고 있어요' : blocked ? '이 사진은 분석할 수 없어요' : '일기를 쓰지 못했어요';
  const sub = stuck
    ? '사진과 기록 날짜는 남아 있어요. 다시 시도할 수 있어요.'
    : blocked
      ? 'AI 분석 없이 사진을 보며 직접 일기를 쓸 수 있어요.'
      : '다시 시도하거나 사진을 보면서 직접 일기를 쓸 수 있어요.';
  return (
    <Screen
      title="일기 쓰기"
      footer={
        <>
          {!!error && <Text style={styles.error}>{error}</Text>}
          <Button label="다시 시도" loading={busy} loadingLabel="요청하는 중…" onPress={() => run(() => retryRecord(rid, record.analysis_run))} />
          {!stuck && <Button label="직접 쓰기" variant="secondary" disabled={busy} onPress={onManual} />}
        </>
      }
    >
      <Heading date={record.record_date} count={stuck ? record.photos.length : undefined} title={title} />
      <Text style={styles.sub}>{sub}</Text>
      {stuck && <PhotoStrip photos={record.photos} urls={urls} height={86} />}
    </Screen>
  );
}

// D. 재촬영 필요
function Retake({ rid, record }: { rid: string; record: RecordDoc }) {
  const router = useRouter();
  const { busy, error, run } = useRun();
  const info = RETAKE[record.retake_reason ?? 'BLURRY'];
  const later = () => router.replace('/');
  return (
    <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
      <View style={styles.retakeBack}>
        <Text style={styles.date}>{formatDateDay(record.record_date)}</Text>
        <Text style={[styles.title, { fontSize: 26, lineHeight: 33 }]}>사진을 확인했어요</Text>
      </View>
      <BottomSheet visible onClose={later} dim={0.34} bottom={15}>
        <Text style={styles.sheetHeading}>{info.title}</Text>
        <Text style={styles.sheetTip}>{record.retake_tip ?? info.tip}</Text>
        <View style={{ gap: 8 }}>
          {!!error && <Text style={styles.error}>{error}</Text>}
          <Button label="다시 찍기" onPress={() => router.replace({ pathname: '/capture', params: { date: record.record_date, rid, run: String(record.analysis_run) } })} />
          {record.retake_reason === 'IRRELEVANT' && (
            <Button label="자유 기록으로 저장" variant="secondary" loading={busy} loadingLabel="요청하는 중…" onPress={() => run(() => freeRecord(rid, record.analysis_run))} />
          )}
          <Pressable onPress={later} accessibilityRole="button" style={styles.later}>
            <Text style={styles.laterText}>나중에 할게요</Text>
          </Pressable>
        </View>
      </BottomSheet>
    </SafeAreaView>
  );
}

// B·C. 초안 확인·수정 / 직접 쓰기. key가 바뀌면(다시 쓰기 회차가 바뀌면) 입력값이 새 초안으로 다시 시작한다.
function Editor({ rid, record, who, manual, onSave }: { rid: string; record: RecordDoc; who: string; manual?: boolean; onSave: () => void }) {
  const router = useRouter();
  const { busy, error, run } = useRun();
  const free = record.kind === 'free';
  const usable = record.photos.filter((p) => p.usable !== false);
  const [text, setText] = useState(manual ? '' : (record.final_text ?? record.draft_text ?? ''));
  const [focused, setFocused] = useState(false);
  const input = useRef<ComponentRef<typeof TextInput>>(null);
  const [step, setStep] = useState<RoadmapStep | undefined>(manual ? undefined : record.step);
  const [stepChanged, setStepChanged] = useState(false);
  const [cover, setCover] = useState(manual ? 0 : (record.cover_index ?? 0));
  const [coverChanged, setCoverChanged] = useState(false);
  const [sheet, setSheet] = useState<'cover' | 'step' | null>(null);

  const change = !manual && !free ? record.change : undefined;
  const care = !manual && !free ? record.care_note : undefined;
  const urls = usePhotoUrls([...record.photos.map((p) => p.path), ...(change ? [change.prev_photo_path] : [])]);
  const compact = usable.length < record.photos.length || !!care;
  const left = 3 - record.redraft_count;
  const edited = !manual && text !== (record.final_text ?? record.draft_text);
  const canSave = text.trim().length > 0;

  const save = () => {
    onSave();
    return run(
      () => saveRecord(rid, { final_text: text.trim(), cover_index: cover, ...((manual || stepChanged) && step ? { step } : {}) }),
      () => router.replace('/'),
    );
  };

  return (
    <Screen
      title={manual ? '직접 쓰기' : '일기 확인'}
      footer={
        <>
          {!!error && <Text style={styles.error}>{error}</Text>}
          <Button label="저장" loading={busy} loadingLabel="저장 중…" disabled={!canSave} onPress={save} />
        </>
      }
    >
      <Heading date={record.record_date} count={record.photos.length} title={`${who}의 관찰 일기`} />
      <PhotoStrip photos={record.photos} urls={urls} height={compact ? 86 : 116} cover={cover} coverLabel={manual || coverChanged ? '대표' : '대표 · AI 추천'} />
      <ExcludedBanner photos={record.photos} />
      {change && urls[change.prev_photo_path] && (
        <CompareCard
          prevUrl={urls[change.prev_photo_path]}
          thisUrl={urls[record.photos[change.photo_index]?.path]}
          label={`지난번(${formatMonthDay(change.prev_record_date)})과 비교`}
          text={change.text ?? '지난번 모습과 나란히 봐요'}
        />
      )}
      {care && <CareCard text={care.text} />}

      <View style={{ gap: 6 }}>
        <View style={styles.labelRow}>
          <Text style={styles.label}>{manual ? '일기 본문' : edited ? '수정한 일기' : 'AI가 쓴 초안'}</Text>
          {!manual && (
            <Pressable onPress={() => input.current?.focus()} disabled={busy} accessibilityRole="button" accessibilityLabel="글 고치기" style={styles.fix}>
              <Text style={styles.fixText}>글 고치기</Text>
            </Pressable>
          )}
        </View>
        <TextInput
          ref={input}
          value={text}
          onChangeText={setText}
          onFocus={() => setFocused(true)}
          onBlur={() => setFocused(false)}
          multiline
          editable={!busy}
          maxLength={1200}
          placeholder="사진 속 순간을 기억나는 대로 적어 보세요."
          placeholderTextColor={colors.textSub}
          accessibilityLabel="일기 본문"
          style={[styles.input, focused && styles.inputFocused]}
        />
        <Text style={styles.helper}>아이가 한 말이 있으면 한 줄 더해 보세요.</Text>
      </View>

      <View style={styles.divider} />
      <View style={{ gap: 3, paddingTop: 6 }}>
        <View style={styles.stepRow}>
          {free ? (
            <Text style={styles.freeLabel}>✿ 자유 기록</Text>
          ) : (
            <>
              <View style={{ gap: 2, flex: 1 }}>
                <Text style={styles.stepTitle}>성장 단계</Text>
                {!manual && !stepChanged && record.stage_source === 'ai' && !!record.stage_reason && <Text style={styles.reason}>AI 판단 · {record.stage_reason}</Text>}
              </View>
              <Pressable onPress={() => setSheet('step')} disabled={busy} accessibilityRole="button" accessibilityLabel="성장 단계 고르기" style={styles.stepButton}>
                <Text style={styles.stepButtonText}>{step ? STEP_LABEL[step] : '단계 고르기'}</Text>
                <Text style={styles.chevron}>⌄</Text>
              </Pressable>
            </>
          )}
        </View>
        <View style={styles.actions}>
          {!manual && record.status === 'draft' && <ActionButton label="AI로 다시 쓰기" disabled={left <= 0 || busy} onPress={() => run(() => redraftRecord(rid, record.analysis_run))} />}
          <ActionButton label="대표 사진 바꾸기" disabled={busy} onPress={() => setSheet('cover')} />
        </View>
        {!manual && record.status === 'draft' && <Text style={styles.helper}>{left > 0 ? `다시 쓰기는 ${left}번 더 할 수 있어요.` : '다시 쓰기 3번을 모두 썼어요.'}</Text>}
      </View>

      <BottomSheet visible={sheet === 'cover'} onClose={() => setSheet(null)}>
        <SheetTitle title="대표 사진 바꾸기" onClose={() => setSheet(null)} />
        <View style={styles.candidates}>
          {usable.map((p, i) => (
            <Pressable
              key={p.photo_id}
              onPress={() => {
                setCover(i);
                setCoverChanged(true);
                setSheet(null);
              }}
              accessibilityRole="button"
              accessibilityState={{ selected: i === cover }}
              style={{ width: 150, gap: 4 }}
            >
              <View style={styles.candidate}>{urls[p.path] ? <Image source={{ uri: urls[p.path] }} style={styles.candidate} accessibilityIgnoresInvertColors /> : null}</View>
              <View style={styles.candidateRow}>
                <Text style={styles.candidateLabel}>{!manual && i === (record.cover_index ?? 0) ? 'AI 추천' : (SUBJECT[p.subject ?? ''] ?? `사진 ${i + 1}`)}</Text>
                {i === cover && <Text style={styles.check}>✓</Text>}
              </View>
            </Pressable>
          ))}
        </View>
      </BottomSheet>

      <BottomSheet visible={sheet === 'step'} onClose={() => setSheet(null)}>
        <SheetTitle title="단계 고르기" onClose={() => setSheet(null)} />
        <View style={{ gap: 6 }}>
          {STEPS.map((s) => (
            <Pressable
              key={s}
              onPress={() => {
                setStep(s);
                setStepChanged(true);
                setSheet(null);
              }}
              accessibilityRole="button"
              accessibilityState={{ selected: s === step }}
              style={styles.stepOption}
            >
              <Text style={styles.stepOptionText}>{STEP_LABEL[s]}</Text>
              {s === step && <Text style={styles.check}>✓</Text>}
            </Pressable>
          ))}
        </View>
      </BottomSheet>
    </Screen>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.raised },
  body: { paddingHorizontal: 24, paddingVertical: 12, gap: 11 },
  footer: { paddingHorizontal: 24, paddingVertical: 10, gap: 8 },
  error: { fontFamily: fonts.regular, fontSize: 13, lineHeight: 19, color: colors.tomatoText },
  dateRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  date: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.textSub },
  count: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.textSub },
  title: { fontFamily: fonts.bold, fontSize: 27, lineHeight: 34, color: colors.text },
  sub: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.textSub },

  retakeBack: { padding: 24, gap: 8 },
  sheetHeading: { fontFamily: fonts.bold, fontSize: 23, lineHeight: 33, color: colors.text },
  sheetTip: { fontFamily: fonts.regular, fontSize: 15, lineHeight: 21, color: colors.textSub },
  later: { height: 44, alignItems: 'center', justifyContent: 'center' },
  laterText: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.green800 },

  labelRow: { height: 44, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  label: { fontFamily: fonts.bold, fontSize: 16, lineHeight: 23, color: colors.text },
  fix: { height: 44, justifyContent: 'center' },
  fixText: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.green800 },
  input: { minHeight: 132, borderRadius: 12, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.raised, paddingHorizontal: 14, paddingVertical: 13, fontFamily: fonts.regular, fontSize: 16, lineHeight: 23, color: colors.text, textAlignVertical: 'top' },
  inputFocused: { borderWidth: 1.5, borderColor: colors.green700 },
  helper: { fontFamily: fonts.regular, fontSize: 13, lineHeight: 19, color: colors.textSub },
  divider: { height: 1, backgroundColor: colors.line },

  stepRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  stepTitle: { fontFamily: fonts.medium, fontSize: 14, lineHeight: 20, color: colors.textSub },
  reason: { fontFamily: fonts.regular, fontSize: 12, lineHeight: 16, color: colors.textSub },
  freeLabel: { fontFamily: fonts.bold, fontSize: 14, lineHeight: 20, color: colors.green800 },
  stepButton: { height: 44, flexDirection: 'row', alignItems: 'center', gap: 9, paddingHorizontal: 12, borderRadius: 10, borderWidth: 1, borderColor: colors.line },
  stepButtonText: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.text },
  chevron: { fontFamily: fonts.medium, fontSize: 15, color: colors.textSub },
  actions: { flexDirection: 'row', gap: 8 },

  candidates: { flexDirection: 'row', flexWrap: 'wrap', gap: 12 },
  candidate: { width: 150, height: 108, borderRadius: 12, backgroundColor: colors.surface },
  candidateRow: { height: 32, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  candidateLabel: { fontFamily: fonts.semibold, fontSize: 13, lineHeight: 19, color: colors.textSub },
  check: { fontFamily: fonts.bold, fontSize: 16, lineHeight: 23, color: colors.green700 },
  stepOption: { height: 46, borderRadius: 8, backgroundColor: colors.surface, paddingHorizontal: 10, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  stepOptionText: { fontFamily: fonts.medium, fontSize: 15, lineHeight: 21, color: colors.text },
});
