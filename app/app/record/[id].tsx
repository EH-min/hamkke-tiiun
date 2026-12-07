import { useLocalSearchParams, useRouter } from 'expo-router';
import { useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { AppBar } from '@/components/AppBar';
import { Button } from '@/components/Button';
import { DELETE_TEXT, DeleteRecordSheet } from '@/components/DeleteRecordSheet';
import { Chevron } from '@/components/Icon';
import { KeyboardAvoid } from '@/components/KeyboardAvoid';
import { BottomSheet, CareCard, CompareCard, ExcludedBanner, PhotoStrip, ProgressSteps, SheetTitle } from '@/components/RecordParts';
import { RETAKE } from '@/config/retake';
import { colors, fonts } from '@/config/theme';
import { useAuth } from '@/hooks/useAuth';
import { usePhotoUrls } from '@/hooks/usePhotoUrls';
import { hasPendingCleanup } from '@/hooks/useOpenRecord';
import { useRecord } from '@/hooks/useRecord';
import { useRun } from '@/hooks/useRun';
import { TrashIcon } from '@/components/TrashIcon';
import { useUser } from '@/hooks/useUser';
import { freeRecord, redraftRecord, retryRecord, saveRecord } from '@/services/api';
import { formatDateDay, formatMonthDay } from '@/services/kst';
import type { RecordStatus, RoadmapStep } from '@/types/enums';
import type { RecordDoc } from '@/types/record';

// S7 기록 쓰기 (02-ux.md, 06-app.md): record.status 하나로 화면을 나눈다. 분석 결과는 Firestore 구독으로 받는다.
// 저장 뒤에는 S8 그날로 간다. TODO(docs): S13 미리보기(첫 기록 뒤)가 생기면 그 분기를 더한다 (02-ux.md F2).
// TODO(docs): 기록 삭제(상단 휴지통·재촬영·분석 실패)와 새 편집 화면(사진을 눌러 대표 사진 변경, 성장 단계 한 줄, 다시 쓰기를 초안 제목 줄에)은 Figma 최신 시안에는 있지만 docs/02-ux.md S7에는 아직 없다. 문서 반영이 필요하다.
// TODO(docs): 단계 이름(수확·꽃)과 TOO_DARK/TOO_BRIGHT 재촬영 제목은 시안·문서에 한 곳으로 정해진 문구가 없어 임시로 둔다.
// 삭제 확인 시트의 문구가 맞는 기록 상태. 서버의 최신 상태가 이 밖이면(다른 기기에서 저장 등) 지우지 않는다.
const NO_DIARY: readonly RecordStatus[] = ['analyzing', 'needs_retake', 'failed'];
const WITH_DIARY: readonly RecordStatus[] = ['draft', 'failed'];
// 재촬영·분석 실패 화면의 삭제 문구. 사진만 있는 기록은 "올린 사진"만, 다시 쓰기에 실패한 기록처럼 이전 초안이 남은 기록은 일기도 함께 지워지므로 그에 맞게 알린다.
const deleteMessage = (r: RecordDoc) => (r.draft_text || r.final_text ? DELETE_TEXT.withDiary : DELETE_TEXT.photosOnly);
const STALE_MS = 5 * 60 * 1000; // 5분 넘게 진행이 없으면 "시간이 오래 걸리고 있어요" (02-ux.md)
const STEP_LABEL: Record<RoadmapStep, string> = { plant: '씨앗 심기', wait: '싹 기다리기', sprout: '새싹 만나기', leaf: '잎이 자라요', harvest: '수확·꽃' };
const STEPS = Object.keys(STEP_LABEL) as RoadmapStep[];

export default function RecordScreen() {
  const router = useRouter();
  const { id } = useLocalSearchParams<{ id: string }>();
  const { user } = useAuth();
  const { user: profile } = useUser(user?.uid);
  const { loading, record, failed } = useRecord(user?.uid, id);
  const [manual, setManual] = useState(false);
  // 이 화면에서 저장을 시작했으면 true. 서버가 saved를 쓴 뒤 사진 정리에서 실패(503)해도 입력과 [저장]을 유지해 같은 요청을 다시 보낼 수 있게 한다.
  const [saving, setSaving] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const status = record?.status;
  // 삭제를 마치면 기록이 사라지는데, 삭제 시트가 이 화면에 달려 있어서 응답보다 사라짐이 먼저 오면 시트의 이동이 실행되지 않는다. 있던 기록이 사라지면 홈으로 간다.
  const [seen, setSeen] = useState(false);
  if (record && !seen) setSeen(true);
  // 읽기 오류(권한·연결)는 삭제가 아니므로 홈으로 보내지 않는다.
  useEffect(() => {
    if (seen && !loading && !record && !failed) router.replace('/');
  }, [seen, loading, record, failed, router]);
  // 사진 정리 실패 등으로 삭제를 마치지 못한 기록(delete_pending)은 이어서 지우는 화면(S9)으로 보낸다. 지금 진행 중인 삭제(유효한 claim)는 그대로 둔다.
  const claimUntil = record?.delete_pending ? (record.delete_claim_until?.toMillis?.() ?? 0) : 0;
  const stalledDelete = !!record?.delete_pending && !(claimUntil > now);
  // 다른 기기가 삭제를 선점한 채로 이 화면을 열어 두면, 선점이 만료되는 때(5분)에 다시 판단한다.
  useEffect(() => {
    if (!claimUntil) return;
    const t = setTimeout(() => setNow(Date.now()), Math.max(claimUntil - Date.now(), 0) + 500);
    return () => clearTimeout(t);
  }, [claimUntil]);
  useEffect(() => {
    if (stalledDelete) router.replace({ pathname: '/record/detail/[id]', params: { id } });
  }, [stalledDelete, id, router]);

  // 5분 경과 확인용으로 분석 중에만 30초마다 현재 시각을 갱신한다
  useEffect(() => {
    if (status !== 'analyzing') return;
    const t = setInterval(() => setNow(Date.now()), 30_000);
    return () => clearInterval(t);
  }, [status]);
  // 이미 저장된 기록은 상세(S9)에서 본다
  useEffect(() => {
    if (record && status === 'saved' && !saving && !hasPendingCleanup(record)) router.replace({ pathname: '/record/detail/[id]', params: { id } });
  }, [record, status, saving, id, router]);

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

  if (stalledDelete) return null;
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

// onDelete가 있으면 상단바 오른쪽에 휴지통을 둔다. 기록을 쓰는 화면(초안·직접 쓰기)의 삭제 진입점이다. 복구 화면(재촬영·분석 실패)은 주 버튼 아래 텍스트로 둔다.
function Screen({
  title,
  children,
  footer,
  onBack,
  onDelete,
  deleteDisabled,
}: {
  title: string;
  children: React.ReactNode;
  footer?: React.ReactNode;
  onBack?: () => void;
  onDelete?: () => void;
  deleteDisabled?: boolean;
}) {
  const router = useRouter();
  return (
    <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
      <KeyboardAvoid>
        <AppBar
          title={title}
          variant="detail"
          onBack={onBack ?? (() => router.back())}
          rightAction={onDelete ? { label: '기록 삭제', icon: <TrashIcon />, onPress: onDelete, disabled: deleteDisabled } : undefined}
        />
        <ScrollView contentContainerStyle={styles.body} keyboardShouldPersistTaps="handled">
          {children}
        </ScrollView>
        {footer && <View style={styles.footer}>{footer}</View>}
      </KeyboardAvoid>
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
  const router = useRouter();
  const { busy, error, run } = useRun();
  const [confirmDelete, setConfirmDelete] = useState(false);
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
          <Pressable onPress={() => setConfirmDelete(true)} disabled={busy} accessibilityRole="button" style={styles.deleteLink}>
            <Text style={styles.deleteLinkText}>기록 삭제</Text>
          </Pressable>
        </>
      }
    >
      <Heading date={record.record_date} count={stuck ? record.photos.length : undefined} title={title} />
      <Text style={styles.sub}>{sub}</Text>
      {stuck && <PhotoStrip photos={record.photos} urls={urls} height={86} />}
      <DeleteRecordSheet visible={confirmDelete} rid={rid} message={deleteMessage(record)} allowed={NO_DIARY} onClose={() => setConfirmDelete(false)} onDeleted={() => router.replace('/')} />
    </Screen>
  );
}

// D. 재촬영 필요
function Retake({ rid, record }: { rid: string; record: RecordDoc }) {
  const router = useRouter();
  const { busy, error, run } = useRun();
  const [confirmDelete, setConfirmDelete] = useState(false);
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
          <View style={styles.laterRow}>
            <Pressable onPress={later} accessibilityRole="button" style={styles.later}>
              <Text style={styles.laterText}>나중에 할게요</Text>
            </Pressable>
            <Pressable onPress={() => setConfirmDelete(true)} disabled={busy} accessibilityRole="button" style={styles.later}>
              <Text style={styles.deleteLinkText}>기록 삭제</Text>
            </Pressable>
          </View>
        </View>
      </BottomSheet>
      <DeleteRecordSheet visible={confirmDelete} rid={rid} message={deleteMessage(record)} allowed={NO_DIARY} onClose={() => setConfirmDelete(false)} onDeleted={() => router.replace('/')} />
    </SafeAreaView>
  );
}

// B·C. 초안 확인·수정 / 직접 쓰기. key가 바뀌면(다시 쓰기 회차가 바뀌면) 입력값이 새 초안으로 다시 시작한다.
// 시안(Figma S7)대로: 사진을 눌러 대표 사진을 바꾸고, 성장 단계는 한 줄을 눌러 고르고, 다시 쓰기는 초안 제목 줄에 둔다. 하단에는 [저장]만 남긴다.
// 삭제는 상단바 휴지통에서 확인 시트를 거친다.
function Editor({ rid, record, who, manual, onSave }: { rid: string; record: RecordDoc; who: string; manual?: boolean; onSave: () => void }) {
  const router = useRouter();
  const { busy, error, run } = useRun();
  const free = record.kind === 'free';
  const usable = record.photos.filter((p) => p.usable !== false);
  const [text, setText] = useState(manual ? '' : (record.final_text ?? record.draft_text ?? ''));
  const [focused, setFocused] = useState(false);
  const [step, setStep] = useState<RoadmapStep | undefined>(manual ? undefined : record.step);
  const [stepChanged, setStepChanged] = useState(false);
  const [cover, setCover] = useState(manual ? 0 : (record.cover_index ?? 0));
  const [coverChanged, setCoverChanged] = useState(false);
  const [sheet, setSheet] = useState<'step' | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);

  const change = !manual && !free ? record.change : undefined;
  const care = !manual && !free ? record.care_note : undefined;
  const urls = usePhotoUrls([...record.photos.map((p) => p.path), ...(change ? [change.prev_photo_path] : [])]);
  const compact = usable.length < record.photos.length || !!care;
  const left = 3 - record.redraft_count;
  const edited = !manual && text !== (record.final_text ?? record.draft_text);
  const canSave = text.trim().length > 0;
  const redraftable = !manual && record.status === 'draft';

  const save = () => {
    onSave();
    return run(
      () => saveRecord(rid, { final_text: text.trim(), cover_index: cover, ...((manual || stepChanged) && step ? { step } : {}) }),
      () => router.replace({ pathname: '/calendar', params: { date: record.record_date, at: String(Date.now()) } }),
    );
  };

  return (
    <Screen
      title="일기 쓰기"
      onDelete={record.status === 'saved' ? undefined : () => setConfirmDelete(true)}
      deleteDisabled={busy}
      footer={
        <>
          {!!error && <Text style={styles.error}>{error}</Text>}
          <Button label="저장" loading={busy} loadingLabel="저장 중…" disabled={!canSave} onPress={save} />
        </>
      }
    >
      <View style={styles.dateRow}>
        <Text style={styles.dateTitle}>{formatDateDay(record.record_date)}</Text>
        <Text style={styles.count}>사진 {record.photos.length}장</Text>
      </View>
      <PhotoStrip
        photos={record.photos}
        urls={urls}
        height={compact ? 86 : 116}
        cover={cover}
        coverLabel={manual || coverChanged ? '대표' : '대표 · AI 추천'}
        onSelect={
          busy
            ? undefined
            : (i) => {
                setCover(i);
                setCoverChanged(true);
              }
        }
      />
      {usable.length > 1 && <Text style={styles.helper}>사진을 눌러 대표 사진을 바꿀 수 있어요.</Text>}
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

      {free ? (
        <Text style={styles.freeLabel}>✿ 자유 기록</Text>
      ) : (
        <Pressable onPress={() => setSheet('step')} disabled={busy} accessibilityRole="button" accessibilityLabel={`성장 단계 고르기, 지금은 ${step ? STEP_LABEL[step] : '고르지 않음'}`} style={styles.stepCard}>
          <View style={styles.stepRow}>
            <Text style={styles.stepTitle}>성장 단계</Text>
            <View style={styles.stepValueRow}>
              <Text style={styles.stepValue}>{step ? STEP_LABEL[step] : '단계 고르기'}</Text>
              <Chevron size={18} />
            </View>
          </View>
          {!manual && !stepChanged && record.stage_source === 'ai' && !!record.stage_reason && <Text style={styles.reason}>AI 판단 · {record.stage_reason}</Text>}
        </Pressable>
      )}

      <View style={{ gap: 6 }}>
        <View style={styles.labelRow}>
          <Text style={styles.label}>{manual ? '일기 본문' : edited ? '수정한 일기' : 'AI가 쓴 초안'}</Text>
          {redraftable && (
            <Pressable
              onPress={() => run(() => redraftRecord(rid, record.analysis_run))}
              disabled={left <= 0 || busy}
              accessibilityRole="button"
              accessibilityLabel={left > 0 ? `AI로 다시 쓰기, ${left}번 남음` : 'AI로 다시 쓰기, 모두 사용'}
              accessibilityState={{ disabled: left <= 0 || busy }}
              style={styles.redraft}
            >
              <Text style={[styles.redraftText, (left <= 0 || busy) && { color: colors.textSub }]}>{left > 0 ? `다시 쓰기 · ${left}회 남음` : '다시 쓰기 모두 사용'}</Text>
            </Pressable>
          )}
        </View>
        <TextInput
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
        {!manual && <Text style={styles.helper}>아이가 한 말이 있으면 한 줄 더해 보세요.</Text>}
      </View>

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

      <DeleteRecordSheet visible={confirmDelete} rid={rid} message={DELETE_TEXT.withDiary} allowed={WITH_DIARY} onClose={() => setConfirmDelete(false)} onDeleted={() => router.replace('/')} />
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
  dateTitle: { fontFamily: fonts.bold, fontSize: 24, lineHeight: 32, color: colors.text },
  sub: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.textSub },

  retakeBack: { padding: 24, gap: 8 },
  sheetHeading: { fontFamily: fonts.bold, fontSize: 23, lineHeight: 33, color: colors.text },
  sheetTip: { fontFamily: fonts.regular, fontSize: 15, lineHeight: 21, color: colors.textSub },
  laterRow: { flexDirection: 'row' },
  later: { flex: 1, height: 44, alignItems: 'center', justifyContent: 'center' },
  laterText: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.textSub },
  deleteLink: { height: 44, alignItems: 'center', justifyContent: 'center' },
  deleteLinkText: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.tomatoText },

  labelRow: { height: 44, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  label: { fontFamily: fonts.bold, fontSize: 16, lineHeight: 23, color: colors.text },
  redraft: { height: 44, justifyContent: 'center' },
  redraftText: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.green800 },
  input: { minHeight: 132, borderRadius: 12, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.raised, paddingHorizontal: 14, paddingVertical: 13, fontFamily: fonts.regular, fontSize: 16, lineHeight: 23, color: colors.text, textAlignVertical: 'top' },
  inputFocused: { borderWidth: 1.5, borderColor: colors.green700 },
  helper: { fontFamily: fonts.regular, fontSize: 13, lineHeight: 19, color: colors.textSub },

  stepCard: { gap: 6, paddingHorizontal: 14, paddingVertical: 12, borderRadius: 12, borderWidth: 1, borderColor: colors.line },
  stepRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  stepTitle: { fontFamily: fonts.medium, fontSize: 14, lineHeight: 20, color: colors.textSub },
  stepValueRow: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  stepValue: { fontFamily: fonts.bold, fontSize: 15, lineHeight: 21, color: colors.text },
  reason: { fontFamily: fonts.regular, fontSize: 12, lineHeight: 16, color: colors.textSub },
  freeLabel: { fontFamily: fonts.bold, fontSize: 14, lineHeight: 20, color: colors.green800 },

  check: { fontFamily: fonts.bold, fontSize: 16, lineHeight: 23, color: colors.green700 },
  stepOption: { height: 46, borderRadius: 8, backgroundColor: colors.surface, paddingHorizontal: 10, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  stepOptionText: { fontFamily: fonts.medium, fontSize: 15, lineHeight: 21, color: colors.text },
});
