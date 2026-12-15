import { CameraView, useCameraPermissions } from 'expo-camera';
import * as ImagePicker from 'expo-image-picker';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { useCallback, useEffect, useRef, useState } from 'react';
import { BackHandler, Image, Pressable, ScrollView, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { SvgXml } from 'react-native-svg';
import { Button } from '@/components/Button';
import { Icon } from '@/components/Icon';
import { colors, fonts } from '@/config/theme';
import { useAuth } from '@/hooks/useAuth';
import { useCultivation } from '@/hooks/useCultivation';
import { useUser } from '@/hooks/useUser';
import { displayStep } from '@/services/cultivation';
import { formatMonthDay, todayKst } from '@/services/kst';
import { cancelUpload, newRecordId, newUploadControl, postRecord, uploadPhotos, type LocalPhoto, type UploadControl } from '@/services/upload';
import { ApiError, createRecord, retryRecord } from '@/services/api';
import type { CreateRecordRequest, UploadedPhoto } from '@/types/api';
import type { RoadmapStep } from '@/types/enums';

// S6 촬영 (02-ux.md, 06-app.md): 촬영·갤러리로 1~5장 담기 → 담은 사진 확인 → 올리기 → POST /records.
// TODO(docs): 진행 중인 재배가 없을 때(수확 후 등)의 화면과 업로드 취소 버튼 모양은 시안에 없다. 안내 + [새 재배 시작]으로 두었고, 업로드 중에도 닫기를 눌러 멈출 수 있게 했다.
// TODO(docs): 카메라 권한을 거절했을 때 화면은 시안에 없다. 안내 + [카메라 허용]으로 두었고 갤러리는 그대로 쓸 수 있다.
const MAX = 5;
// 카메라를 열거나 앞뒤를 바꾼 뒤 이 시간 안에 준비 신호(onCameraReady)도 오류 신호(onMountError)도 오지 않으면 실패로 본다.
const CAMERA_READY_TIMEOUT_MS = 5000;
// 카메라 전환 아이콘. Figma 아이콘 파일(iconXml)에는 아직 없어서 같은 선 굵기로 직접 그렸다. 시안 아이콘을 받으면 iconXml로 옮긴다.
const FLIP_ICON =
  '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">' +
  '<path d="M9 5.5 10.2 4h3.6L15 5.5h2.5A2.5 2.5 0 0 1 20 8v7a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 15V8a2.5 2.5 0 0 1 2.5-2.5H9Z" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/>' +
  '<path d="M9.6 11.4a2.6 2.6 0 0 1 4.5-1.1M14.4 12.6a2.6 2.6 0 0 1-4.5 1.1" stroke="#fff" stroke-width="1.6" stroke-linecap="round"/>' +
  '<path d="M14.3 8.7v1.8h-1.8M9.7 15.3v-1.8h1.8" stroke="#fff" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>' +
  '</svg>';
type Step = 'camera' | 'confirm' | 'upload';
type Phase = 'uploading' | 'partial' | 'failed';
type Session = { rid: string; key: string; uploaded: Map<string, UploadedPhoto>; post?: CreateRecordRequest; uncertain?: boolean };

export default function CaptureScreen() {
  const router = useRouter();
  const { user } = useAuth();
  // rid·run은 [다시 찍기]로 열었을 때 기존 기록의 사진을 바꾸려고 넘어온다 (POST /records/{rid}/retry).
  const { date: dateParam, rid: retakeRid, run: retakeRun } = useLocalSearchParams<{ date?: string; rid?: string; run?: string }>();
  const retake = retakeRid && retakeRun ? { rid: retakeRid, run: Number(retakeRun) } : null;
  const { user: profile, loading: profileLoading } = useUser(user?.uid);
  const [today] = useState(() => todayKst()); // 화면을 연 날의 날짜. 자정이 지나도 표시한 날짜 그대로 요청에 보낸다
  const date = dateParam || today;
  const dateLabel = date === today ? `오늘 · ${formatMonthDay(date)}` : formatMonthDay(date);

  const [step, setStep] = useState<Step>('camera');
  const [photos, setPhotos] = useState<LocalPhoto[]>([]);
  const [phase, setPhase] = useState<Phase>('uploading');
  const [done, setDone] = useState(0);
  const [retrying, setRetrying] = useState(false);
  const [postFailed, setPostFailed] = useState(false);
  // 같은 사진 묶음의 업로드 상태. 업로드 결과(uploaded)와 등록 요청(post)이 이 세션에만 속해서, 취소된 이전 업로드가 늦게 끝나도 새 세션에 섞이지 않는다.
  // post는 등록(POST /records)을 처음 시도할 때 기록 ID·날짜·사진 목록을 고정한 것이다. 응답이 끊겨도 같은 요청으로만 다시 보낸다 (서버가 같은 ID는 새로 만들지 않는다, 04-api.md).
  const session = useRef<Session | null>(null);
  const control = useRef<UploadControl | null>(null);
  const [registering, setRegistering] = useState(false);
  // 등록 요청을 한 번 보낸 뒤(서버에 기록이 이미 만들어졌을 수 있다)에는 사진을 고칠 수 없다. 같은 요청으로 다시 시도하거나 화면을 닫는 것만 가능하다.
  const [pinned, setPinned] = useState(false);

  const hasCultivation = !!profile?.active_cultivation_id;
  const { cultivation } = useCultivation(user?.uid, profile?.active_cultivation_id ?? undefined);
  // 첫 사진 안내는 기록 날짜의 단계로 고른다 (02-ux.md S6). 재배를 불러오기 전에는 '그 밖' 문구다.
  const firstTip = firstPhotoTip(cultivation ? displayStep(cultivation, date) : null);
  const uploading = step === 'upload' && phase === 'uploading';
  // 사진을 올리는 중에 뒤로 가기·닫기를 누르면 전송을 멈추고 확인 화면으로 돌아간다. 등록 요청을 보내는 중에는 결과가 나올 때까지 막고,
  // 이미 등록을 시도한 뒤에는 확인 화면(사진 편집)으로 돌아가지 못하게 화면을 닫는다.
  const stop = useCallback(() => {
    if (registering) return;
    if (pinned) return router.back();
    if (control.current) cancelUpload(control.current);
    setStep('confirm');
  }, [registering, pinned, router]);
  useEffect(() => {
    const sub = BackHandler.addEventListener('hardwareBackPress', () => {
      if (registering) return true;
      if (uploading) stop();
      else if (step === 'upload') {
        if (pinned) return false; // 사진 편집으로 돌아가지 않고 화면을 나간다
        setStep('confirm');
      } else if (step === 'confirm') setStep('camera');
      else return false;
      return true;
    });
    return () => sub.remove();
  }, [step, uploading, registering, pinned, stop]);
  // 화면을 나가면 남은 업로드도 멈춘다
  useEffect(
    () => () => {
      if (control.current) cancelUpload(control.current);
    },
    [],
  );

  const add = (items: Omit<LocalPhoto, 'id'>[]) =>
    setPhotos((cur) => [...cur, ...items.slice(0, MAX - cur.length).map((p) => ({ ...p, id: `${Date.now()}-${Math.random()}` }))]);
  const remove = (id: string) => {
    const next = photos.filter((p) => p.id !== id);
    setPhotos(next);
    if (next.length === 0) setStep('camera');
  };

  // 등록 요청은 처음 만든 내용을 그대로 다시 보낸다 (사진을 더 올렸더라도 서버에 이미 기록이 있을 수 있어서 내용이 달라지면 안 된다).
  async function send(c: UploadControl, ses: Session) {
    ses.post ??= { record_id: ses.rid, record_date: date, photos: photos.filter((p) => ses.uploaded.has(p.id)).map((p) => ses.uploaded.get(p.id)!) };
    setPinned(true);
    setPhase('uploading');
    setRegistering(true);
    try {
      const post = ses.post;
      await postRecord(() => (retake ? retryRecord(retake.rid, retake.run, post.photos) : createRecord(post)), () => (ses.uncertain = true));
      if (!c.cancelled) router.replace({ pathname: '/record/[id]', params: { id: ses.rid } });
    } catch (e) {
      // 서버가 거절(4xx)한 요청은 기록이 만들어지지 않았으므로 고정을 풀어 사진을 고쳐서 다시 올릴 수 있게 한다.
      // 단, 앞선 시도 중 결과를 알 수 없었던 것(연결 끊김 등)이 한 번이라도 있었다면 서버에 기록이 이미 있을 수 있어서 고정을 유지한다.
      if (e instanceof ApiError && e.status >= 400 && e.status < 500 && !ses.uncertain) {
        ses.post = undefined;
        setPinned(false);
      }
      if (c.cancelled) return;
      setPostFailed(true);
      setPhase('failed');
    } finally {
      setRegistering(false);
    }
  }

  async function upload() {
    if (!user || !hasCultivation) return;
    // 사진 묶음이 그대로면 이어서(같은 record_id, 이미 올라간 사진은 건너뜀), 바뀌었으면 새 기록으로 시작한다.
    const key = photos.map((p) => p.id).join(',');
    if (session.current?.key !== key) session.current = { rid: retake?.rid ?? newRecordId(user.uid), key, uploaded: new Map() };
    const ses = session.current;
    const c = newUploadControl();
    control.current = c;
    setStep('upload');
    setPhase('uploading');
    setRetrying(ses.uploaded.size > 0 || !!ses.post);
    setPostFailed(false);
    setDone(ses.post ? ses.post.photos.length : ses.uploaded.size);
    // 이미 등록을 시도한 묶음이면 사진은 더 올리지 않고 같은 요청만 다시 보낸다.
    if (ses.post) return send(c, ses);
    const got = await uploadPhotos(user.uid, ses.rid, photos.filter((p) => !ses.uploaded.has(p.id)), () => !c.cancelled && setDone((d) => d + 1), c);
    if (c.cancelled || session.current !== ses) return; // 취소되었거나 사진 묶음이 바뀐 뒤에 끝난 결과는 버린다
    got.forEach((v, k) => ses.uploaded.set(k, v));
    if (ses.uploaded.size === 0) setPhase('failed');
    else if (ses.uploaded.size < photos.length) setPhase('partial');
    else await send(c, ses);
  }

  // 수확 후처럼 진행 중인 재배가 없으면 POST /records가 409로 거절되어 사진만 남는다. 촬영 전에 막는다.
  if (!profileLoading && !hasCultivation) {
    return (
      <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
        <Header title="사진 담기" left="close" onLeft={() => router.back()} />
        <View style={[styles.body, { gap: 12, paddingVertical: 14 }]}>
          <Text style={styles.headline}>진행 중인 재배가 없어요</Text>
          <Text style={styles.sub}>재배를 시작하면 사진을 기록할 수 있어요.</Text>
        </View>
        <View style={styles.footer}>
          <Button label="새 재배 시작" onPress={() => router.replace('/start')} />
          <Button label="닫기" variant="secondary" onPress={() => router.back()} />
        </View>
      </SafeAreaView>
    );
  }

  if (step === 'camera') {
    return <CameraStep photos={photos} dateLabel={dateLabel} firstTip={firstTip} onAdd={add} onClose={() => router.back()} onNext={() => setStep('confirm')} />;
  }

  if (step === 'confirm') {
    return (
      <ConfirmStep
        photos={photos}
        dateLabel={dateLabel}
        onBack={() => setStep('camera')}
        onRemove={remove}
        onMore={() => setStep('camera')}
        onUpload={() => upload()}
      />
    );
  }

  const total = photos.length;
  const title = {
    uploading: retrying ? '남은 사진을 올리고 있어요' : '사진을 올리고 있어요',
    partial: `${total}장 중 ${done}장만 올라갔어요`,
    failed: '사진을 올리지 못했어요',
  }[phase];
  const sub = {
    uploading: '',
    partial: `올라간 ${done}장으로 이어가거나, 나머지 ${total - done}장만 다시 올릴 수 있어요.`,
    failed: '인터넷 연결을 확인한 뒤 다시 시도해 주세요.',
  }[phase];

  return (
    <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
      <Header title="사진 업로드" left={registering ? 'close-off' : uploading || pinned ? 'close' : 'back'} onLeft={stop} />
      <View style={[styles.body, { gap: 18, paddingVertical: 14 }]}>
        <View style={styles.summary}>
          <View style={styles.chip}>
            <Icon name="calendar-line" size={18} />
            <Text style={styles.chipText}>{dateLabel}</Text>
          </View>
          <Text style={styles.meta}>선택한 사진 {total}장</Text>
        </View>
        <Text style={styles.headline}>{title}</Text>
        {!!sub && <Text style={styles.sub}>{sub}</Text>}
        {phase !== 'failed' && (
          <View style={styles.progress}>
            <View style={styles.progressRow}>
              <Text style={styles.progressLabel}>{retrying ? '전체 업로드' : '사진 업로드'}</Text>
              <Text style={styles.progressCount}>
                {done}/{total}장
              </Text>
            </View>
            <View style={styles.track}>
              <View style={[styles.fill, { width: `${(done / total) * 100}%` }]} />
            </View>
          </View>
        )}
        {phase === 'uploading' && <Text style={styles.note}>사진이 올라가면 AI가 일기 초안을 쓰기 시작해요.</Text>}
      </View>
      <View style={styles.footer}>
        {phase === 'uploading' && <Button label="" loading loadingLabel={`사진 올리는 중 ${done}/${total}`} />}
        {phase === 'partial' && (
          <>
            <Button label="이대로 진행" onPress={() => control.current && session.current && send(control.current, session.current)} />
            <Button label="다시 시도" variant="secondary" onPress={() => upload()} />
          </>
        )}
        {phase === 'failed' && <Button label="다시 시도" onPress={() => (postFailed ? control.current && session.current && send(control.current, session.current) : upload())} />}
      </View>
    </SafeAreaView>
  );
}

function Header({ title, left, onLeft }: { title: string; left: 'back' | 'close' | 'close-off'; onLeft: () => void }) {
  return (
    <View style={styles.header}>
      <Pressable
        onPress={onLeft}
        disabled={left === 'close-off'}
        accessibilityRole="button"
        accessibilityLabel={left === 'back' ? '뒤로 가기' : '닫기'}
        style={[styles.headerButton, left === 'close-off' && { opacity: 0.35 }]}
      >
        <Icon name={left === 'back' ? 'back' : 'close'} />
      </Pressable>
      <Text style={styles.headerTitle} accessibilityRole="header">
        {title}
      </Text>
      <View style={styles.headerButton} />
    </View>
  );
}

// S6 촬영 팁 (02-ux.md): 첫 사진은 식물이 잘 보이게(단계 판단·지난 사진 비교에 쓴다), 두 번째부터 아이와 함께
function firstPhotoTip(step: RoadmapStep | null): string {
  if (step === 'sprout') return '새싹과 키트 구멍이 잘 보이도록 찍어 주세요.';
  if (step === 'leaf' || step === 'harvest') return '잎의 모양과 크기가 잘 보이도록 찍어 주세요.';
  return '식물 전체가 선명하게 보이도록 찍어 주세요.';
}

function CameraStep({ photos, dateLabel, firstTip, onAdd, onClose, onNext }: { photos: LocalPhoto[]; dateLabel: string; firstTip: string; onAdd: (p: Omit<LocalPhoto, 'id'>[]) => void; onClose: () => void; onNext: () => void }) {
  const [permission, requestPermission] = useCameraPermissions();
  const camera = useRef<CameraView>(null);
  const [busy, setBusy] = useState(false);
  // TODO(docs): 전면(셀카) 카메라 전환은 docs/02-ux.md S6에 아직 없다. Figma 시안(S6 전면 카메라)은 우상단 버튼과 "전면 카메라" 표시였지만, 오른쪽 아래 버튼과 위쪽 안내로 바꾸기로 해서 시안과 문서를 함께 고쳐야 한다.
  // 전면(셀카) 카메라: 미리보기 오른쪽 아래 버튼으로 바꾼다(한 손으로 닿기 쉬운 셔터 근처). 안내 문구는 위쪽으로 올렸고, 어느 카메라인지는 화면으로 알 수 있어서 따로 표시하지 않는다.
  // 저장본은 좌우를 뒤집지 않는다(식물 이름표와 글씨가 거꾸로 찍히지 않게). CameraView의 mirror는 기본값(false)을 그대로 두고, 기기에서 저장본 방향을 확인한다.
  const [facing, setFacing] = useState<'back' | 'front'>('back');
  // 카메라가 촬영할 준비가 됐는지. 처음 열 때와 앞뒤를 바꾼 직후에는 준비가 끝날 때까지 셔터와 전환 버튼을 막는다(expo-camera는 onCameraReady 뒤에 takePictureAsync를 부르라고 한다).
  const [ready, setReady] = useState(false);
  // 카메라를 열지 못했을 때의 안내. 잠깐 보여 준 뒤 원래 안내로 돌아간다.
  const [notice, setNotice] = useState<string | null>(null);
  // 후면까지 열지 못한 상태. 이때만 준비가 안 됐어도 전환 버튼을 풀어 다시 바꿔 볼 수 있게 한다.
  const [failed, setFailed] = useState(false);
  const noticeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const readyTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  // 타이머가 실행될 때의 최신 앞뒤 값을 알기 위한 기록(렌더 때의 facing은 오래된 값일 수 있다)
  const facingRef = useRef<'back' | 'front'>('back');
  useEffect(
    () => () => {
      if (noticeTimer.current) clearTimeout(noticeTimer.current);
      if (readyTimer.current) clearTimeout(readyTimer.current);
    },
    [],
  );
  const showNotice = useCallback((text: string) => {
    if (noticeTimer.current) clearTimeout(noticeTimer.current);
    setNotice(text);
    noticeTimer.current = setTimeout(() => {
      noticeTimer.current = null;
      setNotice(null);
    }, 5000);
  }, []);
  // 카메라 상태 감시. delay 뒤에도 준비 신호(onCameraReady)가 오지 않으면 실패로 본다. 오류 신호(onMountError)는 delay 0으로 바로 같은 처리를 한다.
  // 전면 카메라를 열지 못하면 후면으로 되돌린다(전환 버튼은 준비될 때까지 잠겨 있어서, 되돌리지 않으면 앞뒤를 다시 바꿀 수 없다).
  // 후면까지 열지 못하면 셔터는 잠긴 채로 두고, 갤러리에서 고르도록 안내하며 전환 버튼은 풀어서 다시 바꿔 볼 수 있게 한다.
  // 콜백 없이 멈추는 경우도 이 감시가 잡는다.
  // 한계: onCameraReady에는 어느 카메라의 신호인지 정보가 없다. 전면이 늦게 열려 후면으로 돌아간 직후 전면의 늦은 신호가 오면, 후면이 준비되기 전에 셔터가 열리고 후면의 5초 감시도 함께 취소된다.
  // 그래서 후면이 끝내 준비되지 않으면 촬영이 계속 실패할 수 있고, 이 경우에는 자동 복구가 없다. 뷰를 새로 띄워 막으면(key) 에뮬레이터에서 미리보기가 검게 멈춰서 쓰지 않았다.
  // 실기기에서 이 경로가 확인되면 별도로 보완한다.
  const watchReady = useCallback(
    function watch(delay: number) {
      if (readyTimer.current) clearTimeout(readyTimer.current);
      readyTimer.current = setTimeout(() => {
        readyTimer.current = null;
        setReady(false);
        if (facingRef.current === 'front') {
          facingRef.current = 'back';
          setFacing('back');
          showNotice('전면 카메라를 열지 못해 후면 카메라로 바꿨어요.');
          watch(CAMERA_READY_TIMEOUT_MS);
        } else {
          setFailed(true);
          showNotice('카메라를 열지 못했어요. 갤러리에서 사진을 골라 주세요.');
        }
      }, delay);
    },
    [showNotice],
  );
  function onCameraReady() {
    if (readyTimer.current) {
      clearTimeout(readyTimer.current);
      readyTimer.current = null;
    }
    // 늦게라도 열렸으면 실패 안내를 거둔다
    if (failed) {
      setFailed(false);
      setNotice(null);
    }
    setReady(true);
  }
  // 카메라를 처음 열 때도 같은 감시를 건다
  const granted = !!permission?.granted;
  useEffect(() => {
    if (granted) watchReady(CAMERA_READY_TIMEOUT_MS);
  }, [granted, watchReady]);
  function flip() {
    const next = facingRef.current === 'back' ? 'front' : 'back';
    facingRef.current = next;
    setFailed(false);
    setReady(false);
    setFacing(next);
    watchReady(CAMERA_READY_TIMEOUT_MS);
  }
  const full = photos.length >= MAX;
  const tip = full ? `사진 ${MAX}장을 담았어요.` : photos.length === 0 ? firstTip : '아이와 함께 관찰하는 모습도 남겨 보세요.';

  async function shoot() {
    if (busy || full || !ready) return;
    setBusy(true);
    try {
      const pic = await camera.current?.takePictureAsync({ quality: 0.9 });
      if (pic) onAdd([{ uri: pic.uri, width: pic.width, height: pic.height }]);
    } catch {
      // 카메라가 준비되지 않았으면 다시 누르면 된다
    } finally {
      setBusy(false);
    }
  }

  async function pick() {
    if (full) return;
    const r = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'], allowsMultipleSelection: true, selectionLimit: MAX - photos.length });
    if (!r.canceled) onAdd(r.assets.map((a) => ({ uri: a.uri, width: a.width, height: a.height })));
  }

  const last = photos[photos.length - 1];
  return (
    <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
      <View style={styles.cameraBar}>
        <Pressable onPress={onClose} accessibilityRole="button" accessibilityLabel="닫기" style={styles.headerButton}>
          <Icon name="close" />
        </Pressable>
        <View style={styles.dateChip}>
          <Text style={styles.dateChipText}>{dateLabel}</Text>
        </View>
        <View style={styles.headerButton}>
          <Text style={styles.count} accessibilityLabel={`담은 사진 ${photos.length}장, 최대 ${MAX}장`}>
            {photos.length}/{MAX}
          </Text>
        </View>
      </View>

      <View style={styles.preview}>
        {permission?.granted ? (
          <CameraView ref={camera} style={StyleSheet.absoluteFill} facing={facing} onCameraReady={onCameraReady} onMountError={() => watchReady(0)} />
        ) : (
          <View style={styles.permission}>
            <Text style={styles.permissionText}>사진을 찍으려면 카메라 접근을 허용해 주세요.</Text>
            {permission?.canAskAgain !== false && <Button label="카메라 허용" onPress={requestPermission} />}
          </View>
        )}
        {permission?.granted && (
          <>
            <Pressable
              onPress={flip}
              disabled={busy || (!ready && !failed)}
              accessibilityRole="button"
              accessibilityLabel={facing === 'back' ? '전면 카메라로 바꾸기' : '후면 카메라로 바꾸기'}
              style={[styles.flip, (busy || (!ready && !failed)) && { opacity: 0.5 }]}
            >
              <SvgXml xml={FLIP_ICON} width={24} height={24} />
            </Pressable>
          </>
        )}
        <View style={styles.guideBox} pointerEvents="none">
          <View style={styles.guide}>
            {(['TopLeft', 'TopRight', 'BottomLeft', 'BottomRight'] as const).map((c) => (
              <View key={c} style={[styles.corner, styles[`corner${c}`]]} />
            ))}
          </View>
        </View>
        <View style={styles.tip} pointerEvents="none">
          <Text style={styles.tipText}>{notice ?? tip}</Text>
        </View>
      </View>

      <View style={styles.cameraBottom}>
        <View style={styles.controls}>
          <Pressable onPress={pick} disabled={full} accessibilityRole="button" accessibilityLabel="갤러리" style={[styles.side, full && { opacity: 0.4 }]}>
            <View style={styles.sideIcon}>
              <Icon name="capture-gallery" size={22} />
            </View>
            <Text style={styles.sideLabel}>갤러리</Text>
          </Pressable>
          <Pressable onPress={shoot} disabled={full || !permission?.granted || !ready} accessibilityRole="button" accessibilityLabel="사진 찍기" accessibilityState={{ disabled: full || !permission?.granted || !ready }} style={!full && !ready && { opacity: 0.5 }}>
            <Icon name={full ? 'capture-shutter-off' : 'capture-shutter'} size={74} />
          </Pressable>
          {last ? (
            <Pressable onPress={onNext} accessibilityRole="button" accessibilityLabel="담은 사진 보기" style={styles.side}>
              <Image source={{ uri: last.uri }} style={styles.sideIcon} accessibilityIgnoresInvertColors />
              <Text style={styles.sideLabel}>담은 사진</Text>
            </Pressable>
          ) : (
            <View style={styles.side} />
          )}
        </View>
        <Button label={photos.length ? `사진 ${photos.length}장 확인` : '사진 확인'} disabled={photos.length === 0} onPress={onNext} />
      </View>
    </SafeAreaView>
  );
}

function ConfirmStep({ photos, dateLabel, onBack, onRemove, onMore, onUpload }: { photos: LocalPhoto[]; dateLabel: string; onBack: () => void; onRemove: (id: string) => void; onMore: () => void; onUpload: () => void }) {
  const { width } = useWindowDimensions();
  const half = (width - 48 - 12) / 2;
  const one = photos.length === 1;
  return (
    <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
      <Header title="담은 사진" left="back" onLeft={onBack} />
      <ScrollView contentContainerStyle={[styles.body, { paddingVertical: 12, gap: 16 }]}>
        <View style={styles.summary}>
          <Text style={styles.confirmTitle}>{one ? '찍은 사진 확인' : `담은 사진 ${photos.length}장`}</Text>
          <Text style={styles.confirmDate}>{dateLabel}</Text>
        </View>
        <View style={styles.tiles}>
          {photos.map((p, i) => (
            <View key={p.id} style={[styles.tile, one ? { width: '100%', height: 238 } : { width: half, height: 124 }]}>
              <Image source={{ uri: p.uri }} style={StyleSheet.absoluteFill} accessibilityLabel={`사진 ${i + 1}`} />
              {/* 눌리는 영역은 44 그대로 두고, 보이는 단추는 작고 반투명하게 해서 사진을 덜 가린다 */}
              <Pressable onPress={() => onRemove(p.id)} accessibilityRole="button" accessibilityLabel={`사진 ${i + 1} 빼기`} style={styles.remove}>
                <View style={styles.removeDot}>
                  <View style={[styles.removeBar, { transform: [{ rotate: '45deg' }] }]} />
                  <View style={[styles.removeBar, { transform: [{ rotate: '-45deg' }] }]} />
                </View>
              </Pressable>
            </View>
          ))}
        </View>
        {photos.length < MAX && (
          <Pressable onPress={onMore} accessibilityRole="button" style={styles.more}>
            <Text style={styles.moreText}>사진 더 담기</Text>
          </Pressable>
        )}
      </ScrollView>
      <View style={styles.footer}>
        <Text style={styles.helper}>사진을 올리면 AI가 일기 초안을 써줘요.</Text>
        <Button label={`${photos.length}장 올리기`} onPress={onUpload} />
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.raised },
  header: { height: 64, flexDirection: 'row', alignItems: 'center', paddingHorizontal: 24 },
  headerButton: { width: 48, height: 48, borderRadius: 12, alignItems: 'center', justifyContent: 'center' },
  headerTitle: { flex: 1, textAlign: 'center', fontFamily: fonts.bold, fontSize: 20, lineHeight: 28, color: colors.text },
  body: { paddingHorizontal: 24, flexGrow: 1 },
  footer: { paddingHorizontal: 24, paddingVertical: 10, gap: 8 },
  helper: { textAlign: 'center', fontFamily: fonts.semibold, fontSize: 13, lineHeight: 19, color: colors.textSub },

  cameraBar: { height: 68, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 14 },
  dateChip: { backgroundColor: colors.surface, borderRadius: 16, paddingHorizontal: 12, paddingVertical: 6 },
  dateChipText: { fontFamily: fonts.semibold, fontSize: 15, lineHeight: 21, color: colors.text },
  count: { fontFamily: fonts.bold, fontSize: 16, lineHeight: 23, color: colors.text },
  preview: { flex: 1, marginHorizontal: 16, borderRadius: 20, backgroundColor: '#1c2720', overflow: 'hidden', justifyContent: 'flex-end', paddingBottom: 15 },
  permission: { ...StyleSheet.absoluteFill, alignItems: 'center', justifyContent: 'center', padding: 24, gap: 16 },
  permissionText: { textAlign: 'center', fontFamily: fonts.medium, fontSize: 14, lineHeight: 22, color: colors.raised },
  flip: { position: 'absolute', bottom: 12, right: 12, width: 48, height: 48, borderRadius: 24, backgroundColor: 'rgba(15,23,18,0.6)', alignItems: 'center', justifyContent: 'center' },
  guideBox: { ...StyleSheet.absoluteFill, alignItems: 'center', justifyContent: 'center' },
  guide: { width: 152, height: 152 },
  corner: { position: 'absolute', width: 24, height: 24, borderColor: '#bec7c2' },
  cornerTopLeft: { top: 0, left: 0, borderTopWidth: 1, borderLeftWidth: 1 },
  cornerTopRight: { top: 0, right: 0, borderTopWidth: 1, borderRightWidth: 1 },
  cornerBottomLeft: { bottom: 0, left: 0, borderBottomWidth: 1, borderLeftWidth: 1 },
  cornerBottomRight: { bottom: 0, right: 0, borderBottomWidth: 1, borderRightWidth: 1 },
  tip: { position: 'absolute', top: 12, left: 8, right: 8, borderRadius: 12, backgroundColor: 'rgba(15,23,18,0.84)', paddingHorizontal: 12, paddingVertical: 9, alignItems: 'center' },
  tipText: { textAlign: 'center', fontFamily: fonts.medium, fontSize: 14, lineHeight: 22, color: colors.raised },
  cameraBottom: { paddingHorizontal: 16, paddingBottom: 12 },
  controls: { height: 100, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 2 },
  side: { width: 92, height: 70, alignItems: 'center', justifyContent: 'center', gap: 4 },
  sideIcon: { width: 46, height: 44, borderRadius: 12, backgroundColor: colors.surface, alignItems: 'center', justifyContent: 'center', overflow: 'hidden' },
  sideLabel: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.text },

  summary: { flexWrap: 'wrap', rowGap: 6, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  confirmTitle: { fontFamily: fonts.bold, fontSize: 25, lineHeight: 31, color: colors.text },
  confirmDate: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.textSub },
  tiles: { flexDirection: 'row', flexWrap: 'wrap', gap: 12 },
  tile: { borderRadius: 12, backgroundColor: colors.surface, overflow: 'hidden', padding: 8, alignItems: 'flex-end' },
  // 타일의 안쪽 여백(padding 8)만큼만 당겨서 44×44 영역 전체가 사진 안쪽 오른쪽 위에 놓이게 한다. 더 당기면 부모 밖이라 눌리지 않는다.
  remove: { width: 44, height: 44, margin: -8, alignItems: 'center', justifyContent: 'center' },
  removeDot: { width: 26, height: 26, borderRadius: 13, backgroundColor: 'rgba(20, 31, 26, 0.5)', alignItems: 'center', justifyContent: 'center' },
  removeBar: { position: 'absolute', width: 12, height: 2, borderRadius: 1, backgroundColor: '#ffffff' },
  more: { height: 48, alignItems: 'center', justifyContent: 'center' },
  moreText: { fontFamily: fonts.semibold, fontSize: 15, lineHeight: 21, color: colors.green800 },

  chip: { flexDirection: 'row', alignItems: 'center', gap: 7, backgroundColor: colors.surface, borderRadius: 12, paddingHorizontal: 10, paddingVertical: 6 },
  chipText: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.text },
  meta: { fontFamily: fonts.medium, fontSize: 14, lineHeight: 20, color: colors.textSub },
  headline: { fontFamily: fonts.bold, fontSize: 27, lineHeight: 33, color: colors.text },
  sub: { marginTop: -2, fontFamily: fonts.regular, fontSize: 15, lineHeight: 21, color: colors.textSub },
  progress: { paddingVertical: 13, gap: 10 },
  progressRow: { flexDirection: 'row', justifyContent: 'space-between' },
  progressLabel: { fontFamily: fonts.semibold, fontSize: 15, lineHeight: 21, color: colors.text },
  progressCount: { fontFamily: fonts.bold, fontSize: 15, lineHeight: 21, color: colors.green800 },
  track: { height: 5, borderRadius: 2.5, backgroundColor: colors.line, overflow: 'hidden' },
  fill: { height: 5, borderRadius: 2.5, backgroundColor: colors.green700 },
  note: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.textSub },
});
