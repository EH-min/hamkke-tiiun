import { collection, onSnapshot, query, where } from 'firebase/firestore';
import { useEffect, useState } from 'react';
import { getFirebaseDb } from '@/services/firebase';
import type { RecordDoc } from '@/types/record';

type Snap = { key: string; items: { id: string; data: RecordDoc }[] };

// 한 재배의 저장된 기록 전부. S5 로드맵의 단계 달성일 사진을 고르는 데 쓴다.
// 같음 조건(cultivation_id, status)만 써서 복합 인덱스 없이 읽는다. 불러오는 중이거나 읽지 못하면 null이다.
export function useSavedRecords(uid: string | undefined, cid: string | undefined): { id: string; data: RecordDoc }[] | null {
  const [snap, setSnap] = useState<Snap | null>(null);
  const key = uid && cid ? `${uid}/${cid}` : '';

  useEffect(() => {
    const db = key ? getFirebaseDb() : null;
    if (!uid || !cid || !db) return;
    return onSnapshot(
      query(collection(db, 'users', uid, 'records'), where('cultivation_id', '==', cid), where('status', '==', 'saved')),
      (s) => setSnap({ key, items: s.docs.map((d) => ({ id: d.id, data: d.data() as RecordDoc })).filter((r) => !r.data.delete_pending) }),
      () => setSnap(null),
    );
  }, [uid, cid, key]);

  return snap?.key === key ? snap.items : null;
}
