import { collection, limit, onSnapshot, orderBy, query, where } from 'firebase/firestore';
import { useEffect, useState } from 'react';
import { getFirebaseDb } from '@/services/firebase';
import type { RecordDoc } from '@/types/record';

export type SavedRecord = { id: string; data: RecordDoc };
type Snap = { key: string; items: SavedRecord[] };

// 홈 "최근 기록": 진행 중인 재배의 저장된 기록을 날짜 내림차순 3개 (02-ux.md).
// (cultivation_id, status, record_date) 복합 인덱스가 필요하다 (03-data-model.md 인덱스, firebase/firestore.indexes.json).
// 불러오는 중이거나 읽지 못하면(인덱스 미배포 등) null/빈 목록이다. 불러오는 중에는 null이다.
export function useRecentRecords(uid: string | undefined, cid: string | undefined): SavedRecord[] | null {
  const [snap, setSnap] = useState<Snap | null>(null);
  const key = uid && cid ? `${uid}/${cid}` : '';

  useEffect(() => {
    const db = key ? getFirebaseDb() : null;
    if (!uid || !cid || !db) return;
    return onSnapshot(
      query(collection(db, 'users', uid, 'records'), where('cultivation_id', '==', cid), where('status', '==', 'saved'), orderBy('record_date', 'desc'), limit(3)),
      (s) => setSnap({ key, items: s.docs.map((d) => ({ id: d.id, data: d.data() as RecordDoc })) }),
      () => setSnap({ key, items: [] }),
    );
  }, [uid, cid, key]);

  return snap?.key === key ? snap.items : null;
}
