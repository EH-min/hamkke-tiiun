import { doc, getDocFromServer } from 'firebase/firestore';
import { useState } from 'react';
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

/** 삭제 확인 시트가 사용자에게 보여 준 것. 지우기 직전에 서버의 최신 기록이 이것과 같을 때만 지운다. */
export type DeleteTarget = {
  message: string;
  /** 이 문구가 맞는 기록 상태 */
  statuses: readonly RecordStatus[];
  /** 확인 시점의 분석 회차. 다른 기기에서 사진을 다시 올리면 회차가 바뀐다. */
  run: number;
  /** 확인한 기록의 record_instance_id. 같은 ID로 지우고 다시 만든 기록과 구분한다. 값이 없던 옛 기록은 빈 문자열이다. */
  instance: string;
  /** 문구가 일기도 지운다고 말하는지 */
  diary: boolean;
};

/**
 * 화면의 기록으로 확인 문구와 비교 기준을 만든다. 일기 글(초안·저장본)이 있으면 "사진과 일기"로 알린다.
 * 다시 쓰기에 실패한 기록처럼 분석 실패 상태여도 이전 초안이 남아 있을 수 있다. alwaysDiary는 일기를 쓰는 화면(초안·직접 쓰기)이다.
 */
export function deleteTarget(record: RecordDoc, statuses: readonly RecordStatus[], alwaysDiary = false): DeleteTarget {
  const diary = alwaysDiary || !!(record.draft_text || record.final_text);
  return { message: diary ? DELETE_TEXT.withDiary : DELETE_TEXT.photosOnly, statuses, run: record.analysis_run, instance: record.record_instance_id ?? '', diary };
}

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
  target,
  onClose,
  onDeleted,
}: {
  visible: boolean;
  rid: string;
  target: DeleteTarget;
  onClose: () => void;
  onDeleted: () => void;
}) {
  const { user } = useAuth();
  const del = useRun();
  // 시트를 여는 순간의 내용을 붙잡아 둔다. 열려 있는 동안 화면의 기록이 바뀌어도(다른 기기에서 사진을 다시 올려 분석 회차가 바뀌는 등)
  // 사용자가 본 문구와 비교 기준은 그대로여야, 본 것과 다른 기록을 지우지 않는다. 시트를 닫으면 비우고 다시 열 때 새로 잡는다.
  const [frozen, setFrozen] = useState<DeleteTarget | null>(null);
  if (visible && !frozen) setFrozen(target);
  if (!visible && frozen) setFrozen(null);
  const shown = frozen ?? target;
  // 사용자가 본 안내(예: "올린 사진이 지워져요")와 다른 기록을 지우지 않도록, 지우기 직전에 서버의 최신 기록을 확인한다.
  // 다음 중 하나라도 다르면 지우지 않고 다시 확인하게 한다: 상태가 안내에 맞지 않음(다른 기기에서 저장), 분석 회차가 바뀜(다른 기기에서 사진을 다시 올림),
  // 사진만 지운다고 안내했는데 일기 글이 생김. 사라진 기록은 이미 지워진 것이라 요청 없이 끝내고, 삭제를 마치지 못한 기록(delete_pending)은 그대로 다시 지운다.
  // 확인과 요청 사이의 짧은 틈은 서버가 삭제 시점에 같은 조건을 검사해서 막는다(DELETE /records/{rid}의 expected_status·expected_run·confirmed_diary).
  const confirm = () =>
    del.run(async () => {
      if (!user) throw new ApiError('UNAUTHENTICATED', 401, 'not signed in');
      const fresh = await readRecord(user.uid, rid);
      if (!fresh) return;
      if (!fresh.delete_pending) {
        const freshDiary = !!(fresh.draft_text || fresh.final_text);
        if (!shown.statuses.includes(fresh.status) || fresh.analysis_run !== shown.run || (fresh.record_instance_id ?? '') !== shown.instance || (!shown.diary && freshDiary)) throw new ApiError('RECORD_CHANGED', 409, 'record changed');
      }
      // 서버도 같은 조건을 삭제를 선점하는 트랜잭션 안에서 다시 비교한다(확인과 요청 사이의 변경까지 막는다).
      await deleteRecord(rid, { statuses: shown.statuses, run: shown.run, instance: shown.instance, diary: shown.diary });
    }, onDeleted);
  return (
    <BottomSheet visible={visible} onClose={() => !del.busy && onClose()} bottom={24}>
      <SheetTitle title="기록을 삭제할까요?" onClose={del.busy ? undefined : onClose} />
      <Text style={styles.sub}>{shown.message}</Text>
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
