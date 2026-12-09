import { doc, getDoc } from 'firebase/firestore';
import { useEffect, useState } from 'react';
import { getFirebaseDb } from '@/services/firebase';
import { coverPath } from '@/services/records';
import type { AlbumDoc } from '@/types/album';
import type { RecordDoc } from '@/types/record';

// pending: 대체 사진을 아직 찾는 중(기록을 읽는 중). 끝나기 전에는 사진이 없다고 단정할 수 없다.
type Edge = { first?: string; last?: string; pending?: boolean };

// 앨범에 표지·챕터 사진이 하나도 없을 때(클로즈업·아이 사진이 없어 서버가 비워 둔 경우)를 위한 대체:
// 앨범에 담긴 기록 중 가장 이른 기록과 가장 늦은 기록의 대표 사진 경로. enabled가 false면 읽지 않는다.
export function useAlbumEdgePhotos(uid: string | undefined, album: AlbumDoc | null, enabled: boolean): Edge {
  const [state, setState] = useState<{ key: string; edge: Edge } | null>(null);
  const key = uid && album && enabled ? `${uid}/${album.build_id}` : '';

  useEffect(() => {
    const db = key ? getFirebaseDb() : null;
    if (!uid || !album || !db) return;
    let alive = true;
    // 첫·마지막을 고르기 전에 목록을 자르지 않는다 (기록은 재배 한 번에 많아야 수십~백여 개다)
    const ids = album.chapters.flatMap((c) => c.record_ids);
    (async () => {
      const docs = await Promise.all(ids.map((id) => getDoc(doc(db, 'users', uid, 'records', id)).catch(() => null)));
      const records = docs.filter((d) => d?.exists()).map((d) => d!.data() as RecordDoc).filter((r) => r.status === 'saved' && !r.delete_pending);
      records.sort((a, b) => a.record_date.localeCompare(b.record_date) || a.created_at.toMillis() - b.created_at.toMillis());
      if (alive) setState({ key, edge: { first: records[0] && coverPath(records[0]), last: records[records.length - 1] && coverPath(records[records.length - 1]) } });
    })();
    return () => {
      alive = false;
    };
  }, [uid, album, key]);

  return state?.key === key ? { ...state.edge, pending: false } : { pending: !!key };
}
