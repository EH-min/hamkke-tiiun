import { collection, onSnapshot, query, where } from 'firebase/firestore';
import { useEffect, useState } from 'react';
import { getFirebaseDb } from '@/services/firebase';
import type { RecordDoc } from '@/types/record';

type Snap = { key: string; items: { id: string; data: RecordDoc }[] };
const MAX_RETRIES = 5;

// 한 재배의 저장된 기록 전부. S5 로드맵의 단계 달성일 사진을 고르는 데 쓴다.
// 같음 조건(cultivation_id, status)만 써서 복합 인덱스 없이 읽는다. 불러오는 중이거나 읽지 못하면 null이다(연결 문제 같은 읽기 실패는 5초 뒤 최대 5번 다시 구독한다).
export function useSavedRecords(uid: string | undefined, cid: string | undefined): { id: string; data: RecordDoc }[] | null {
  const [snap, setSnap] = useState<Snap | null>(null);
  const [attempt, setAttempt] = useState(0);
  const key = uid && cid ? `${uid}/${cid}` : '';

  useEffect(() => {
    const db = key ? getFirebaseDb() : null;
    if (!uid || !cid || !db) return;
    let retry: ReturnType<typeof setTimeout> | undefined;
    const unsubscribe = onSnapshot(
      query(collection(db, 'users', uid, 'records'), where('cultivation_id', '==', cid), where('status', '==', 'saved')),
      (s) => setSnap({ key, items: s.docs.map((d) => ({ id: d.id, data: d.data() as RecordDoc })).filter((r) => !r.data.delete_pending) }),
      (e) => {
        // 구독은 오류 뒤 더 이벤트를 주지 않는다. 연결 문제처럼 나아질 수 있는 오류만 잠시 뒤 다시 구독한다.
        // 권한·인덱스 오류는 다시 해도 같아서 다시 구독하지 않고, 나머지도 MAX_RETRIES번까지만 한다.
        setSnap(null);
        if (e.code === 'permission-denied' || e.code === 'failed-precondition' || attempt >= MAX_RETRIES) return;
        retry = setTimeout(() => setAttempt((n) => n + 1), 5000);
      },
    );
    return () => {
      clearTimeout(retry);
      unsubscribe();
    };
  }, [uid, cid, key, attempt]);

  return snap?.key === key ? snap.items : null;
}
