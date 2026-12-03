import { collection, onSnapshot, query, where } from 'firebase/firestore';
import { useEffect, useState } from 'react';
import { getFirebaseDb } from '@/services/firebase';
import type { RecordDoc } from '@/types/record';

type Open = { key: string; item: { id: string; data: RecordDoc } | null };

// 진행 중인 재배의 아직 저장하지 않은 기록(분석 중·다시 찍기·초안·실패) 중 가장 최근 것. 홈에서 S7로 돌아오는 길이다.
// status만 조건으로 걸어 복합 인덱스 없이 읽고, 재배는 앱에서 거른다.
export function useOpenRecord(uid: string | undefined, cid: string | undefined): { id: string; data: RecordDoc } | null {
  const [snap, setSnap] = useState<Open | null>(null);
  const key = uid && cid ? `${uid}/${cid}` : '';

  useEffect(() => {
    const db = key ? getFirebaseDb() : null;
    if (!uid || !cid || !db) return;
    return onSnapshot(
      query(collection(db, 'users', uid, 'records'), where('status', 'in', ['analyzing', 'needs_retake', 'draft', 'failed'])),
      (s) => {
        const items = s.docs.map((d) => ({ id: d.id, data: d.data() as RecordDoc })).filter((r) => r.data.cultivation_id === cid);
        items.sort((a, b) => b.data.created_at.toMillis() - a.data.created_at.toMillis());
        setSnap({ key, item: items[0] ?? null });
      },
      () => setSnap({ key, item: null }),
    );
  }, [uid, cid, key]);

  return snap?.key === key ? snap.item : null;
}
