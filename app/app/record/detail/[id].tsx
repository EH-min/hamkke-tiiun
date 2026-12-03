import { useLocalSearchParams, useRouter } from 'expo-router';
import { useEffect, useState } from 'react';
import { ActivityIndicator, BackHandler, Image, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { AppBar } from '@/components/AppBar';
import { Button } from '@/components/Button';
import { BottomSheet, CareCard, CompareCard, SheetTitle } from '@/components/RecordParts';
import { colors, fonts } from '@/config/theme';
import { useAuth } from '@/hooks/useAuth';
import { useAlbum, useCultivation } from '@/hooks/useCultivation';
import { hasPendingCleanup } from '@/hooks/useOpenRecord';
import { usePhotoUrls } from '@/hooks/usePhotoUrls';
import { useRecord } from '@/hooks/useRecord';
import { useRun } from '@/hooks/useRun';
import { useUser } from '@/hooks/useUser';
import { deleteRecord, saveRecord } from '@/services/api';
import { STEP_ORDER, stepTitle } from '@/services/cultivation';
import { formatDateDay, formatMonthDay, formatTime } from '@/services/kst';
import type { Activity, RoadmapStep } from '@/types/enums';
import type { RecordDoc } from '@/types/record';

// S9 기록 상세 (02-ux.md): 저장된 기록을 읽고, ⋮에서 수정(같은 화면이 편집 모드로 바뀜)이나 삭제를 한다.
// TODO(docs): ⋮ 메뉴(수정·삭제)와 활동 태그 문구는 시안에 "#관찰"만 있어 나머지는 임시로 둔다.
const ACTIVITY: Record<Activity, string> = { plant: '심기', water_nutrient: '물·영양', thinning: '솎기', observe: '관찰', harvest_taste: '수확·맛보기', other: '기록' };

export default function RecordDetail() {
  const router = useRouter();
  const { id } = useLocalSearchParams<{ id: string }>();
  const { user } = useAuth();
  const { user: profile } = useUser(user?.uid);
  const { loading, record } = useRecord(user?.uid, id);
  const { cultivation } = useCultivation(user?.uid, record?.cultivation_id);
  const album = useAlbum(user?.uid, record?.cultivation_id);
  const [editing, setEditing] = useState(false);
  const [menu, setMenu] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const del = useRun();
  const who = profile?.call_name ?? '아이';

  // 삭제를 마치지 못한 기록은 상태와 상관없이 여기서 삭제만 다시 시도한다
  const pendingDelete = !!record?.delete_pending;
  // 저장 전 기록(분석 중·초안 등)이나 사진 정리가 남은 기록은 S7에서 이어 간다
  const unfinished = !!record && !pendingDelete && (record.status !== 'saved' || hasPendingCleanup(record));
  useEffect(() => {
    if (unfinished) router.replace({ pathname: '/record/[id]', params: { id } });
  }, [unfinished, id, router]);
  const leave = () => (router.canGoBack() ? router.back() : router.replace('/'));

  if (loading) return <Frame onBack={leave} body={<ActivityIndicator color={colors.text} style={{ marginTop: 40 }} />} />;
  if (!record) return <Frame onBack={leave} body={del.busy ? null : <Text style={styles.sub}>기록을 찾을 수 없어요.</Text>} />;
  if (unfinished) return null;

  if (pendingDelete) {
    return (
      <Frame
        onBack={leave}
        body={
          <>
            <Heading date={record.record_date} who={who} />
            <Text style={styles.sub}>이 기록은 삭제를 마치지 못했어요. 다시 삭제해 주세요.</Text>
          </>
        }
        footer={
          <>
            {!!del.error && <Text style={styles.error}>{del.error}</Text>}
            <Button label="기록 삭제" variant="danger" loading={del.busy} loadingLabel="삭제하는 중…" onPress={() => del.run(() => deleteRecord(id), () => leave())} />
          </>
        }
      />
    );
  }

  if (editing) {
    return (
      <Editor
        rid={id}
        record={record}
        who={who}
        stepName={(s) => stepTitle(cultivation ?? { schedule: [] }, s) ?? s}
        albumDone={album?.status === 'done'}
        onClose={() => setEditing(false)}
      />
    );
  }

  return (
    <>
      <Viewer record={record} who={who} stepName={record.step ? stepTitle(cultivation ?? { schedule: [] }, record.step) : undefined} onBack={leave} onMore={() => setMenu(true)} />

      <BottomSheet visible={menu} onClose={() => setMenu(false)}>
        <Pressable
          onPress={() => {
            setMenu(false);
            setEditing(true);
          }}
          accessibilityRole="button"
          style={styles.menuRow}
        >
          <Text style={styles.menuText}>수정</Text>
        </Pressable>
        <Pressable
          onPress={() => {
            setMenu(false);
            setConfirm(true);
          }}
          accessibilityRole="button"
          style={styles.menuRow}
        >
          <Text style={[styles.menuText, { color: colors.tomatoText }]}>삭제</Text>
        </Pressable>
      </BottomSheet>

      <BottomSheet visible={confirm} onClose={() => !del.busy && setConfirm(false)} bottom={24}>
        <SheetTitle title="기록을 삭제할까요?" onClose={del.busy ? undefined : () => setConfirm(false)} />
        <Text style={styles.sheetSub}>이 일기의 글과 사진이 함께 지워져요.</Text>
        {!!del.error && <Text style={styles.error}>{del.error}</Text>}
        <Button label="기록 삭제" variant="danger" loading={del.busy} loadingLabel="삭제하는 중…" onPress={() => del.run(() => deleteRecord(id), () => leave())} />
        <Button label="취소" variant="secondary" disabled={del.busy} onPress={() => setConfirm(false)} />
      </BottomSheet>
    </>
  );
}

function Frame({ title = '기록 상세', body, footer, onBack, onMore }: { title?: string; body: React.ReactNode; footer?: React.ReactNode; onBack: () => void; onMore?: () => void }) {
  return (
    <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
      <AppBar title={title} variant="detail" onBack={onBack} onRightPress={onMore} />
      <ScrollView contentContainerStyle={styles.body} keyboardShouldPersistTaps="handled">
        {body}
      </ScrollView>
      {footer && <View style={styles.footer}>{footer}</View>}
    </SafeAreaView>
  );
}

function Heading({ date, who }: { date: string; who: string }) {
  return (
    <View style={{ gap: 4 }}>
      <Text style={styles.date}>{formatDateDay(date)}</Text>
      <Text style={styles.title}>{`${who}의 관찰 일기`}</Text>
    </View>
  );
}

// 읽기 모드
function Viewer({ record, who, stepName, onBack, onMore }: { record: RecordDoc; who: string; stepName?: string; onBack: () => void; onMore: () => void }) {
  const usable = record.photos.filter((p) => p.usable !== false);
  const [picked, setPicked] = useState<number | null>(null);
  const shown = picked ?? record.cover_index ?? 0;
  const change = record.kind === 'free' ? undefined : record.change;
  const care = record.kind === 'free' ? undefined : record.care_note;
  const urls = usePhotoUrls([...usable.map((p) => p.path), ...(change ? [change.prev_photo_path] : [])]);
  const tags = (record.activities ?? []).map((a) => `#${ACTIVITY[a]}`).join(' ');
  const big = usable[shown];

  return (
    <Frame
      onBack={onBack}
      onMore={onMore}
      body={
        <>
          <Heading date={record.record_date} who={who} />
          <View style={styles.bigPhoto}>{big && urls[big.path] ? <Image source={{ uri: urls[big.path] }} style={StyleSheet.absoluteFill} accessibilityIgnoresInvertColors /> : null}</View>
          {usable.length > 1 && (
            <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }} style={{ flexGrow: 0 }}>
              {usable.map((p, i) => (
                <Pressable key={p.photo_id} onPress={() => setPicked(i)} accessibilityRole="button" accessibilityLabel={`사진 ${i + 1}`} accessibilityState={{ selected: i === shown }} style={[styles.thumb, i === shown && styles.thumbOn]}>
                  {urls[p.path] ? <Image source={{ uri: urls[p.path] }} style={StyleSheet.absoluteFill} accessibilityIgnoresInvertColors /> : null}
                </Pressable>
              ))}
            </ScrollView>
          )}
          {record.kind === 'free' ? (
            <View style={styles.chip}>
              <Text style={styles.chipText}>✿ 자유 기록</Text>
            </View>
          ) : (
            !!stepName && (
              <View style={styles.chip}>
                <Text style={styles.chipText}>{stepName}</Text>
              </View>
            )
          )}
          {change && urls[change.prev_photo_path] && (
            <CompareCard
              prevUrl={urls[change.prev_photo_path]}
              thisUrl={urls[record.photos[change.photo_index]?.path]}
              label={`지난번(${formatMonthDay(change.prev_record_date)})과 비교`}
              text={change.text ?? '지난번 모습과 나란히 봐요'}
            />
          )}
          {care && <CareCard text={care.text} />}
          <Text style={styles.diary}>{record.final_text}</Text>
          <View style={styles.metaRow}>
            <Text style={styles.tags}>{tags}</Text>
            {!!record.saved_at && <Text style={styles.savedAt}>{`${formatTime(record.saved_at.toMillis())}에 저장`}</Text>}
          </View>
        </>
      }
    />
  );
}

// 편집 모드: 일기 글, 대표 사진, 단계만 고친다 (사진 추가·삭제는 안 된다)
function Editor({ rid, record, who, stepName, albumDone, onClose }: { rid: string; record: RecordDoc; who: string; stepName: (s: RoadmapStep) => string; albumDone: boolean; onClose: () => void }) {
  const { busy, error, run } = useRun();
  const usable = record.photos.filter((p) => p.usable !== false);
  const free = record.kind === 'free';
  const [text, setText] = useState(record.final_text ?? '');
  const [focused, setFocused] = useState(false);
  const [cover, setCover] = useState(record.cover_index ?? 0);
  const [startStep] = useState(record.step); // 편집을 연 시점의 단계. record는 실시간으로 바뀌므로 비교 기준으로 쓰지 않는다
  const [step, setStep] = useState<RoadmapStep | undefined>(record.step);
  const [sheet, setSheet] = useState(false);
  const urls = usePhotoUrls(usable.map((p) => p.path));

  // 하드웨어 뒤로 가기는 화면을 나가지 않고 편집만 닫는다. 저장 요청이 끝나기 전에는 닫지 않는다(같은 기록에 요청이 겹치지 않게).
  const close = () => {
    if (!busy) onClose();
  };
  useEffect(() => {
    const sub = BackHandler.addEventListener('hardwareBackPress', () => {
      close();
      return true;
    });
    return () => sub.remove();
  });

  // 편집을 시작할 때의 단계와 다를 때만 step을 보낸다. 서버는 step이 오면 stage_source를 parent로 바꾸고, 다른 기기에서 바꾼 단계를 덮어쓰지 않게 한다.
  const save = () => run(() => saveRecord(rid, { final_text: text.trim(), cover_index: cover, ...(step && step !== startStep && !free ? { step } : {}) }), onClose);

  return (
    <>
      <Frame
        onBack={close}
        body={
          <>
            <Heading date={record.record_date} who={who} />
            <Text style={styles.label}>대표 사진</Text>
            <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }} style={{ flexGrow: 0 }}>
              {usable.map((p, i) => (
                <Pressable key={p.photo_id} onPress={() => setCover(i)} disabled={busy} accessibilityRole="button" accessibilityLabel={`사진 ${i + 1}을 대표로`} accessibilityState={{ selected: i === cover }} style={styles.thumb}>
                  {urls[p.path] ? <Image source={{ uri: urls[p.path] }} style={StyleSheet.absoluteFill} accessibilityIgnoresInvertColors /> : null}
                  {i === cover && (
                    <View style={styles.coverBadge}>
                      <Text style={styles.coverBadgeText}>대표</Text>
                    </View>
                  )}
                </Pressable>
              ))}
            </ScrollView>
            <Text style={styles.label}>일기 본문</Text>
            <TextInput
              value={text}
              onChangeText={setText}
              onFocus={() => setFocused(true)}
              onBlur={() => setFocused(false)}
              editable={!busy}
              multiline
              maxLength={1200}
              placeholder="사진 속 순간을 기억나는 대로 적어 보세요."
              placeholderTextColor={colors.textSub}
              accessibilityLabel="일기 본문"
              style={[styles.input, focused && styles.inputFocused]}
            />
            {free ? (
              <View style={{ gap: 8 }}>
                <Text style={styles.freeLabel}>✿ 자유 기록</Text>
                <Text style={styles.note}>자유 기록은 단계를 고르지 않아요.</Text>
              </View>
            ) : (
              <View style={styles.stepRow}>
                <Text style={styles.stepLabel}>성장 단계</Text>
                <Pressable onPress={() => setSheet(true)} disabled={busy} accessibilityRole="button" accessibilityLabel="성장 단계 고르기" style={styles.stepButton}>
                  <Text style={styles.stepButtonText}>{step ? stepName(step) : '단계 고르기'}</Text>
                  <Text style={styles.chevron}>⌄</Text>
                </Pressable>
              </View>
            )}
            {albumDone && <Text style={styles.note}>앨범에는 반영되지 않아요. 완성된 앨범은 수확한 날의 기록으로 만들었어요.</Text>}
          </>
        }
        footer={
          <>
            {!!error && <Text style={styles.error}>{error}</Text>}
            <Button label="저장" loading={busy} loadingLabel="저장 중…" disabled={text.trim().length === 0} onPress={save} />
          </>
        }
      />
      <BottomSheet visible={sheet} onClose={() => setSheet(false)}>
        <SheetTitle title="단계 고르기" onClose={() => setSheet(false)} />
        <View style={{ gap: 6 }}>
          {STEP_ORDER.map((s) => (
            <Pressable
              key={s}
              onPress={() => {
                setStep(s);
                setSheet(false);
              }}
              accessibilityRole="button"
              accessibilityState={{ selected: s === step }}
              style={styles.stepOption}
            >
              <Text style={styles.stepOptionText}>{stepName(s)}</Text>
              {s === step && <Text style={styles.check}>✓</Text>}
            </Pressable>
          ))}
        </View>
      </BottomSheet>
    </>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.raised },
  body: { paddingHorizontal: 24, paddingVertical: 12, gap: 12 },
  footer: { paddingHorizontal: 24, paddingVertical: 8, gap: 8 },
  error: { fontFamily: fonts.regular, fontSize: 13, lineHeight: 19, color: colors.tomatoText },
  sub: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.textSub },
  date: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.textSub },
  title: { fontFamily: fonts.bold, fontSize: 27, lineHeight: 34, color: colors.text },

  bigPhoto: { height: 190, borderRadius: 13, overflow: 'hidden', backgroundColor: colors.surface },
  thumb: { width: 67, height: 50, borderRadius: 9, overflow: 'hidden', backgroundColor: colors.surface },
  thumbOn: { borderWidth: 2, borderColor: colors.green700 },
  chip: { alignSelf: 'flex-start', height: 40, paddingHorizontal: 10, borderRadius: 8, backgroundColor: colors.surface, justifyContent: 'center' },
  chipText: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.green800 },
  diary: { fontFamily: fonts.regular, fontSize: 16, lineHeight: 23, color: colors.text },
  metaRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  tags: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.green800 },
  savedAt: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.textSub },

  label: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.text },
  coverBadge: { position: 'absolute', left: 3, bottom: 5, borderRadius: 5, backgroundColor: colors.text, paddingHorizontal: 5, paddingVertical: 2 },
  coverBadgeText: { fontFamily: fonts.bold, fontSize: 9, lineHeight: 13, color: colors.raised },
  input: { minHeight: 124, borderRadius: 11, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.raised, paddingHorizontal: 14, paddingVertical: 12, fontFamily: fonts.regular, fontSize: 16, lineHeight: 23, color: colors.text, textAlignVertical: 'top' },
  inputFocused: { borderWidth: 1.5, borderColor: colors.green700 },
  stepRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  stepLabel: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.textSub },
  stepButton: { height: 40, flexDirection: 'row', alignItems: 'center', gap: 5, paddingHorizontal: 10, borderRadius: 8, backgroundColor: colors.surface },
  stepButtonText: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.text },
  chevron: { fontFamily: fonts.medium, fontSize: 14, color: colors.textSub },
  freeLabel: { fontFamily: fonts.bold, fontSize: 14, lineHeight: 20, color: colors.textSub },
  note: { fontFamily: fonts.regular, fontSize: 12, lineHeight: 17, color: colors.textSub },
  stepOption: { height: 46, borderRadius: 8, backgroundColor: colors.surface, paddingHorizontal: 10, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  stepOptionText: { fontFamily: fonts.medium, fontSize: 15, lineHeight: 21, color: colors.text },
  check: { fontFamily: fonts.bold, fontSize: 16, lineHeight: 23, color: colors.green700 },

  menuRow: { height: 52, justifyContent: 'center' },
  menuText: { fontFamily: fonts.semibold, fontSize: 16, lineHeight: 22, color: colors.text },
  sheetSub: { fontFamily: fonts.regular, fontSize: 15, lineHeight: 21, color: colors.textSub },
});
