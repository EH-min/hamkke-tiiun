import { collection, doc, onSnapshot, query, where } from 'firebase/firestore';
import { useEffect, useState } from 'react';
import { getFirebaseDb } from '@/services/firebase';
import type { AlbumDoc } from '@/types/album';
import type { CultivationDoc } from '@/types/cultivation';

type One = { key: string; data: CultivationDoc | null; failed?: boolean };
type Many = { uid: string; items: { id: string; data: CultivationDoc }[] };

// users/{uid}/cultivations/{cid} 구독. 문서가 없거나 읽기에 실패하면 cultivation은 null이다.
// 문서가 없는 것과 읽기 실패(failed)를 구분해야 할 때는 failed를 보고, 읽기 실패면 reload()로 다시 구독한다.
export function useCultivation(uid: string | undefined, cid: string | undefined): { loading: boolean; cultivation: CultivationDoc | null; failed: boolean; reload: () => void } {
  const [snap, setSnap] = useState<One | null>(null);
  const [run, setRun] = useState(0);
  const key = uid && cid ? `${uid}/${cid}` : '';

  useEffect(() => {
    const db = key ? getFirebaseDb() : null;
    if (!uid || !cid || !db) return;
    return onSnapshot(
      doc(db, 'users', uid, 'cultivations', cid),
      (s) => setSnap({ key, data: s.exists() ? (s.data() as CultivationDoc) : null }),
      () => setSnap({ key, data: null, failed: true }),
    );
  }, [uid, cid, key, run]);

  const loading = !!key && snap?.key !== key;
  const reload = () => {
    setSnap(null);
    setRun((n) => n + 1);
  };
  return { loading, cultivation: key && !loading ? (snap?.data ?? null) : null, failed: snap?.key === key && !!snap.failed, reload };
}

// 끝난 재배(수확한 done, 수확 없이 끝낸 ended) 목록, 최근에 끝낸 순. 진행 중 재배가 없을 때 홈에 [새 재배 시작]을 보일지 정하는 데 쓴다.
// enabled가 false면 구독하지 않는다. 읽기에 실패하면 빈 목록이다(S3로 보낸다).
export function usePastCultivations(uid: string | undefined, enabled: boolean): { loading: boolean; past: { id: string; data: CultivationDoc }[] } {
  const [snap, setSnap] = useState<Many | null>(null);

  useEffect(() => {
    const db = uid && enabled ? getFirebaseDb() : null;
    if (!uid || !db) return;
    const unsubscribe = onSnapshot(
      query(collection(db, 'users', uid, 'cultivations'), where('status', 'in', ['done', 'ended'])),
      (s) => {
        const items = s.docs.map((d) => ({ id: d.id, data: d.data() as CultivationDoc }));
        // 끝난 날(harvested_at 또는 ended_at)은 날짜만이라 같은 날이면 만든 시각(created_at) 내림차순으로 가린다.
        items.sort((a, b) => (b.data.harvested_at ?? b.data.ended_at ?? '').localeCompare(a.data.harvested_at ?? a.data.ended_at ?? '') || b.data.created_at.toMillis() - a.data.created_at.toMillis());
        setSnap({ uid, items });
      },
      () => setSnap({ uid, items: [] }),
    );
    return () => {
      unsubscribe();
      setSnap(null); // 다시 켜졌을 때 이전 결과를 현재 결과로 오해하지 않게 한다
    };
  }, [uid, enabled]);

  const loading = !!uid && enabled && snap?.uid !== uid;
  return { loading, past: enabled && snap && snap.uid === uid ? snap.items : [] };
}

// users/{uid}/albums/{cid} 구독 (문서 id = 재배 id). 앨범이 없거나 읽지 못하면 album은 null이다.
export function useAlbum(uid: string | undefined, cid: string | undefined): AlbumDoc | null {
  return useAlbumState(uid, cid).album;
}

// 앨범 문서를 불러오는 중(loading), 문서가 없는 것(album=null), 읽지 못한 것(failed)을 구분해야 할 때 쓴다.
// 구독은 오류 뒤 더 이벤트를 주지 않으므로 failed일 때는 reload()로 다시 구독한다.
export function useAlbumState(uid: string | undefined, cid: string | undefined): { loading: boolean; album: AlbumDoc | null; failed: boolean; reload: () => void } {
  const [snap, setSnap] = useState<{ key: string; data: AlbumDoc | null; failed?: boolean } | null>(null);
  const [attempt, setAttempt] = useState(0);
  const key = uid && cid ? `${uid}/${cid}` : '';

  useEffect(() => {
    const db = key ? getFirebaseDb() : null;
    if (!uid || !cid || !db) return;
    return onSnapshot(
      doc(db, 'users', uid, 'albums', cid),
      (s) => setSnap({ key, data: s.exists() ? (s.data() as AlbumDoc) : null }),
      () => setSnap({ key, data: null, failed: true }),
    );
  }, [uid, cid, key, attempt]);

  const loading = !!key && snap?.key !== key;
  const reload = () => {
    setSnap(null);
    setAttempt((n) => n + 1);
  };
  return { loading, album: snap?.key === key ? snap.data : null, failed: snap?.key === key && !!snap.failed, reload };
}
