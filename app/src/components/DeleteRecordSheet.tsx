import { doc, getDocFromServer } from 'firebase/firestore';
import { StyleSheet, Text } from 'react-native';
import { colors, fonts } from '@/config/theme';
import { useAuth } from '@/hooks/useAuth';
import { useRun } from '@/hooks/useRun';
import { ApiError, deleteRecord } from '@/services/api';
import { getFirebaseDb } from '@/services/firebase';
import type { RecordStatus } from '@/types/enums';
import type { RecordDoc } from '@/types/record';
import { Button } from './Button';
import { BottomSheet, SheetTitle } from './RecordParts';

// S7 기록 삭제 확인 시트 (Figma "S7 기록 삭제 · 공통 확인 시트"). 초안·직접 쓰기·재촬영·분석 실패에서 같은 시트를 쓰고, 지워지는 것에 맞게 문구만 나눈다.
// 일기 글이 있는 기록(초안·직접 쓰기)은 사진과 일기가, 사진만 있는 기록(재촬영·분석 실패)은 올린 사진이 지워진다.
// 삭제는 DELETE /records/{rid}로 서버가 사진과 기록을 함께 지운다 (04-api.md). 되돌릴 수 없어서 늘 이 확인을 거친다.
export const DELETE_TEXT = {
  withDiary: '이 기록에 담은 사진과 일기가 지워져요.',
  photosOnly: '이 기록에 올린 사진이 지워져요.',
} as const;

// 서버에서 기록을 직접 읽는다(화면의 실시간 값이 늦을 수 있다). 없으면 null.
async function readRecord(uid: string, rid: string): Promise<RecordDoc | null> {
  const db = getFirebaseDb();
  if (!db) throw new ApiError('NOT_CONFIGURED', 0, 'firebase is not configured');
  const s = await getDocFromServer(doc(db, 'users', uid, 'records', rid));
  return s.exists() ? (s.data() as RecordDoc) : null;
}

export function DeleteRecordSheet({
  visible,
  rid,
  message,
  allowed,
  onClose,
  onDeleted,
}: {
  visible: boolean;
  rid: string;
  message: string;
  /** 이 시트의 안내 문구가 맞는 기록 상태. 지우기 직전에 서버에서 읽은 상태가 이 안에 없으면(다른 기기에서 저장하는 등) 지우지 않는다. */
  allowed: readonly RecordStatus[];
  onClose: () => void;
  onDeleted: () => void;
}) {
  const { user } = useAuth();
  const del = useRun();
  // 사용자가 본 안내(예: "올린 사진이 지워져요")와 다른 기록을 지우지 않도록, 지우기 직전에 서버의 최신 상태를 확인한다.
  // 사라진 기록은 이미 지워진 것이라 요청 없이 끝낸다. 삭제를 마치지 못한 기록(delete_pending)은 상태와 상관없이 다시 지운다.
  const confirm = () =>
    del.run(async () => {
      if (!user) throw new ApiError('UNAUTHENTICATED', 401, 'not signed in');
      const fresh = await readRecord(user.uid, rid);
      if (!fresh) return;
      if (!fresh.delete_pending && !allowed.includes(fresh.status)) throw new ApiError('RECORD_CHANGED', 409, 'record changed');
      await deleteRecord(rid);
    }, onDeleted);
  return (
    <BottomSheet visible={visible} onClose={() => !del.busy && onClose()} bottom={24}>
      <SheetTitle title="기록을 삭제할까요?" onClose={del.busy ? undefined : onClose} />
      <Text style={styles.sub}>{message}</Text>
      {!!del.error && <Text style={styles.error}>{del.error}</Text>}
      <Button label="기록 삭제" variant="danger" loading={del.busy} loadingLabel="삭제하는 중…" onPress={confirm} />
      <Button label="취소" variant="secondary" disabled={del.busy} onPress={onClose} />
    </BottomSheet>
  );
}

const styles = StyleSheet.create({
  sub: { fontFamily: fonts.regular, fontSize: 15, lineHeight: 21, color: colors.textSub },
  error: { fontFamily: fonts.regular, fontSize: 13, lineHeight: 19, color: colors.tomatoText },
});
