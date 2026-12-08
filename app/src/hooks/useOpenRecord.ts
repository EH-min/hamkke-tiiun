import { collection, onSnapshot, query, where } from 'firebase/firestore';
import { useEffect, useState } from 'react';
import { getFirebaseDb } from '@/services/firebase';
import type { RecordDoc } from '@/types/record';

export type OpenRecord = { id: string; data: RecordDoc };
type Open = { key: string; items: OpenRecord[] | null };

// 저장은 됐지만 제외한 사진 정리가 남은 기록(503 PHOTO_CLEANUP_FAILED 뒤)은 다시 열어 [저장]으로 정리를 이어 간다 (04-api.md).
export const hasPendingCleanup = (r: RecordDoc) => r.status === 'saved' && (r.photo_cleanup_pending?.length ?? 0) > 0;

// 진행 중인 재배의 아직 끝나지 않은 기록(분석 중·다시 찍기·초안·실패, 사진 정리가 남은 저장 기록), 최근 순. 홈에서 S7로 돌아오는 길이다.
// status만 조건으로 걸어 복합 인덱스 없이 읽고, 재배와 정리 대기는 앱에서 거른다.
// 불러오는 중이거나 읽지 못하면 null이다(기록이 없는 빈 목록과 구분한다).
export function useOpenRecord(uid: string | undefined, cid: string | undefined): OpenRecord[] | null {
  const [snap, setSnap] = useState<Open | null>(null);
  const key = uid && cid ? `${uid}/${cid}` : '';

  useEffect(() => {
    const db = key ? getFirebaseDb() : null;
    if (!uid || !cid || !db) return;
    return onSnapshot(
      query(collection(db, 'users', uid, 'records'), where('status', 'in', ['analyzing', 'needs_retake', 'draft', 'failed', 'saved'])),
      (s) => {
        const items = s.docs.map((d) => ({ id: d.id, data: d.data() as RecordDoc })).filter((r) => r.data.cultivation_id === cid && (r.data.status !== 'saved' || hasPendingCleanup(r.data)));
        items.sort((a, b) => b.data.created_at.toMillis() - a.data.created_at.toMillis());
        setSnap({ key, items });
      },
      () => setSnap({ key, items: null }),
    );
  }, [uid, cid, key]);

  return snap?.key === key ? snap.items : null;
}
