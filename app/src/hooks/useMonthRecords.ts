import { collection, onSnapshot, orderBy, query, where } from 'firebase/firestore';
import { useEffect, useState } from 'react';
import { getFirebaseDb } from '@/services/firebase';
import { toDateString } from '@/services/kst';
import type { RecordDoc } from '@/types/record';

export type MonthRecord = { id: string; data: RecordDoc };
type Snap = { key: string; items: MonthRecord[] | 'failed' };

// S8 달력: 한 재배의 한 달치 기록(모든 상태). (cultivation_id, record_date) 복합 인덱스를 쓴다 (03-data-model.md 인덱스).
// 불러오는 중이면 null, 읽지 못하면 'failed'다. 같은 날은 올린 순서(created_at)다.
// 삭제가 끝나지 않은 기록(delete_pending)도 담는다. 목록에서 다시 열어 삭제를 이어 갈 수 있어야 한다 (04-api.md DELETE).
export function useMonthRecords(uid: string | undefined, cid: string | undefined, year: number, month: number): MonthRecord[] | 'failed' | null {
  const [snap, setSnap] = useState<Snap | null>(null);
  const key = uid && cid ? `${uid}/${cid}/${year}-${month}` : '';

  useEffect(() => {
    const db = key ? getFirebaseDb() : null;
    if (!uid || !cid || !db) return;
    const last = new Date(Date.UTC(year, month, 0)).getUTCDate();
    return onSnapshot(
      query(
        collection(db, 'users', uid, 'records'),
        where('cultivation_id', '==', cid),
        where('record_date', '>=', toDateString(year, month, 1)),
        where('record_date', '<=', toDateString(year, month, last)),
        orderBy('record_date'),
      ),
      (s) => {
        const items = s.docs
          .map((d) => ({ id: d.id, data: d.data() as RecordDoc }))
          .sort((a, b) => a.data.record_date.localeCompare(b.data.record_date) || a.data.created_at.toMillis() - b.data.created_at.toMillis());
        setSnap({ key, items });
      },
      (e) => {
        if (__DEV__) console.warn('month records query failed', e.code);
        setSnap({ key, items: 'failed' });
      },
    );
  }, [uid, cid, year, month, key]);

  return snap?.key === key ? snap.items : null;
}
