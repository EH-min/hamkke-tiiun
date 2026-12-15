import { doc, onSnapshot } from 'firebase/firestore';
import { useEffect, useState } from 'react';
import { careMock } from '@/services/careApi';
import type { WaterLog } from '@/services/careRecords';
import { getFirebaseDb, isFirebaseConfigured } from '@/services/firebase';
import type { CareLogDoc } from '@/types/care';

// 서버 스냅숏을 이만큼 기다려도 없으면(오프라인 등) 조회 실패로 본다
const WAIT_MS = 10_000;

// 관리 기록 시트가 열려 있는 동안만 오늘 물 채움 기록 문서 하나를 구독한다 (02-ux.md S4 2026-12-15).
// 전체 care_logs는 읽지 않고, 쓰기는 care-actions API만 한다. 계정·재배·날짜가 바뀌거나 시트를 닫으면 이전 값을 버린다.
// 기기 캐시 스냅숏은 최신 기록이 아닐 수 있어 쓰지 않는다. 두 번째 값은 [다시 불러오기].
export function useWaterLog(uid: string, cid: string, today: string, open: boolean): [WaterLog, () => void] {
  const [attempt, setAttempt] = useState(0);
  const key = open && uid && cid ? [uid, cid, today, attempt].join('/') : '';
  const live = !careMock && isFirebaseConfigured;
  const [state, set] = useState<{ key: string; log: WaterLog }>({ key: '', log: { status: 'loading' } });
  useEffect(() => {
    const db = key && live ? getFirebaseDb() : null;
    if (!db) return;
    let got = false;
    const fail = () => set({ key, log: { status: 'failed' } });
    const timer = setTimeout(() => !got && fail(), WAIT_MS);
    const stop = onSnapshot(
      doc(db, 'users', uid, 'cultivations', cid, 'care_logs', 'water_refill-' + today),
      { includeMetadataChanges: true },
      (snapshot) => {
        if (snapshot.metadata.fromCache) return;
        got = true;
        set({ key, log: { status: 'ready', state: (snapshot.data() as CareLogDoc | undefined)?.state } });
      },
      () => {
        got = true;
        fail();
      },
    );
    return () => {
      clearTimeout(timer);
      stop();
      set({ key: '', log: { status: 'loading' } });
    };
  }, [key, live, uid, cid, today]);
  const reload = () => setAttempt((n) => n + 1);
  if (!live) return [{ status: careMock ? 'ready' : 'failed' }, reload]; // Mock은 문서가 없어 덮개로만 보인다
  return [state.key === key ? state.log : { status: 'loading' }, reload];
}
