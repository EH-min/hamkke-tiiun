import { collection, onSnapshot, query, where } from 'firebase/firestore';
import { useEffect, useState } from 'react';
import { getFirebaseDb } from '@/services/firebase';
import type { RecordDoc } from '@/types/record';

type Item = { id: string; data: RecordDoc };
type Snap = { key: string; items: Item[] | 'failed' };
const MAX_RETRIES = 5;

// 한 재배의 저장된 기록 전부. S5 로드맵의 단계 달성일 사진을 고르는 데 쓴다.
// 같음 조건(cultivation_id, status)만 써서 복합 인덱스 없이 읽는다. 불러오는 중이거나 읽지 못하면 null이다(연결 문제 같은 읽기 실패는 5초 뒤 최대 5번 다시 구독한다).
export function useSavedRecords(uid: string | undefined, cid: string | undefined): Item[] | null {
  const { records } = useSavedRecordsState(uid, cid);
  return records;
}

// 불러오는 중(loading)과 읽지 못함(failed)을 구분해야 할 때 쓴다. 읽지 못했으면 reload()로 처음부터 다시 구독한다.
export function useSavedRecordsState(uid: string | undefined, cid: string | undefined): { records: Item[] | null; loading: boolean; failed: boolean; reload: () => void } {
  const [snap, setSnap] = useState<Snap | null>(null);
  const [attempt, setAttempt] = useState(0); // 자동 재시도 횟수
  const [runId, setRunId] = useState(0); // [다시 불러오기]를 누를 때마다 바뀌어 재구독을 확실히 일으킨다 (attempt가 이미 0이어도)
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
        setSnap({ key, items: 'failed' });
        if (e.code === 'permission-denied' || e.code === 'failed-precondition' || attempt >= MAX_RETRIES) return;
        retry = setTimeout(() => setAttempt((n) => n + 1), 5000);
      },
    );
    return () => {
      clearTimeout(retry);
      unsubscribe();
    };
  }, [uid, cid, key, attempt, runId]);

  const current = snap?.key === key ? snap.items : null;
  const reload = () => {
    setSnap(null);
    setAttempt(0);
    setRunId((r) => r + 1);
  };
  return { records: Array.isArray(current) ? current : null, loading: !!key && current === null, failed: current === 'failed', reload };
}
