import { doc, onSnapshot } from 'firebase/firestore';
import { useEffect, useState } from 'react';
import { careMock } from '@/services/careApi';
import type { WaterLog } from '@/services/careRecords';
import { getFirebaseDb, isFirebaseConfigured } from '@/services/firebase';
import type { CareLogDoc } from '@/types/care';

// 관리 기록 시트가 열려 있는 동안만 오늘 물 채움 기록 문서 하나를 구독한다 (02-ux.md S4 2026-12-15).
// 전체 care_logs는 읽지 않고, 쓰기는 care-actions API만 한다. 계정·재배·날짜가 바뀌면 이전 값을 버린다.
export function useWaterLog(uid: string, cid: string, today: string, open: boolean): WaterLog {
  const key = open && uid && cid ? [uid, cid, today].join('/') : '';
  const live = !careMock && isFirebaseConfigured;
  const [state, set] = useState<{ key: string; log: WaterLog }>({ key: '', log: { status: 'loading' } });
  useEffect(() => {
    const db = key && live ? getFirebaseDb() : null;
    if (!db) return;
    return onSnapshot(
      doc(db, 'users', uid, 'cultivations', cid, 'care_logs', 'water_refill-' + today),
      (snapshot) => set({ key, log: { status: 'ready', state: (snapshot.data() as CareLogDoc | undefined)?.state } }),
      () => set({ key, log: { status: 'failed' } }),
    );
  }, [key, live, uid, cid, today]);
  if (!live) return { status: careMock ? 'ready' : 'failed' }; // Mock은 문서가 없어 덮개로만 보인다
  return state.key === key ? state.log : { status: 'loading' };
}
