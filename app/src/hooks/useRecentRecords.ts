import { collection, limit, onSnapshot, orderBy, query, where } from 'firebase/firestore';
import { useEffect, useState } from 'react';
import { getFirebaseDb } from '@/services/firebase';
import type { RecordDoc } from '@/types/record';

export type SavedRecord = { id: string; data: RecordDoc };
type Snap = { key: string; items: SavedRecord[] | 'failed' };

// 홈 "최근 기록": 진행 중인 재배의 저장된 기록을 날짜 내림차순 3개 (02-ux.md).
// 같은 날짜의 기록은 나중에 올린(created_at) 것이 먼저다.
// (cultivation_id ASC, status ASC, record_date DESC, created_at DESC) 복합 인덱스가 필요하다 (firebase/firestore.indexes.json).
// 불러오는 중이면 null, 읽지 못하면(인덱스 미배포·권한 오류 등) 'failed'다. 기록이 없는 것과 구분해서 쓴다.
export function useRecentRecords(uid: string | undefined, cid: string | undefined): SavedRecord[] | 'failed' | null {
  const [snap, setSnap] = useState<Snap | null>(null);
  const key = uid && cid ? `${uid}/${cid}` : '';

  useEffect(() => {
    const db = key ? getFirebaseDb() : null;
    if (!uid || !cid || !db) return;
    // 삭제 중인 기록은 서버의 가족 활동 기준에서도 빠진다. 필요한 경우에만 더 읽는다.
    let unsubscribe: () => void;
    function subscribe(count: number) {
      unsubscribe = onSnapshot(
        query(
          records,
          where('cultivation_id', '==', cid),
          where('status', '==', 'saved'),
          orderBy('record_date', 'desc'),
          orderBy('created_at', 'desc'),
          limit(count),
        ),
        (s) => {
          const items = s.docs.map((d) => ({ id: d.id, data: d.data() as RecordDoc })).filter((r) => !r.data.delete_pending);
          if (items.length < 3 && s.size === count) {
            unsubscribe();
            subscribe(count * 2);
            return;
          }
          setSnap({ key, items: items.slice(0, 3) });
        },
        (e) => {
          if (__DEV__) console.warn('recent records query failed', e.code);
          setSnap({ key, items: 'failed' });
        },
      );
    }
    const records = collection(db, 'users', uid, 'records');
    subscribe(3);
    return () => unsubscribe();
  }, [uid, cid, key]);

  return snap?.key === key ? snap.items : null;
}
