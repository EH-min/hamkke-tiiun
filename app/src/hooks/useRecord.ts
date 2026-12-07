import { doc, onSnapshot } from 'firebase/firestore';
import { useEffect, useState } from 'react';
import { getFirebaseDb } from '@/services/firebase';
import type { RecordDoc } from '@/types/record';

// users/{uid}/records/{rid} 구독. 분석 결과(analyzing → draft 등)는 이 구독으로 받는다 (04-api.md).
// failed: 읽는 데 실패했다(권한·연결 오류). 기록이 없는 것(record가 null이고 failed가 false)과 구분한다.
export function useRecord(uid: string | undefined, rid: string | undefined): { loading: boolean; record: RecordDoc | null; failed: boolean } {
  const [snap, setSnap] = useState<{ key: string; data: RecordDoc | null; failed?: boolean } | null>(null);
  const key = uid && rid ? `${uid}/${rid}` : '';

  useEffect(() => {
    const db = key ? getFirebaseDb() : null;
    if (!uid || !rid || !db) return;
    return onSnapshot(
      doc(db, 'users', uid, 'records', rid),
      (s) => setSnap({ key, data: s.exists() ? (s.data() as RecordDoc) : null }),
      () => setSnap({ key, data: null, failed: true }),
    );
  }, [uid, rid, key]);

  const loading = !!key && snap?.key !== key;
  return { loading, record: key && !loading ? (snap?.data ?? null) : null, failed: !!key && !loading && !!snap?.failed };
}
