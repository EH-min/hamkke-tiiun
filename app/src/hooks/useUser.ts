import { doc, getDocFromServer, onSnapshot } from 'firebase/firestore';
import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { getFirebaseDb } from '@/services/firebase';
import type { UserDoc } from '@/types/user';

type Snapshot = { uid: string; user: Partial<UserDoc> | null };

// users/{uid} 구독. 동의만 하고 끈 사용자는 child_name 등이 아직 없어서 Partial이다 (02-ux.md 첫 화면 표).
// 문서가 없거나 읽기에 실패하면 user는 null이다.
export function useUser(uid: string | undefined): {
  loading: boolean;
  user: Partial<UserDoc> | null;
  /** 서버에서 사용자 문서를 직접 읽어 상태에 반영한다. 구독이 늦거나 멈췄을 때 수동으로 확인하는 용도. */
  refresh: () => Promise<void>;
} {
  const [snap, setSnap] = useState<Snapshot | null>(null);
  // 로그인 세션 번호. uid가 바뀔 때마다 올려서, 늦게 도착한 이전 세션의 읽기 결과를 버리는 데 쓴다.
  // uid만 비교하면 A → B → A로 돌아왔을 때 첫 A 세션의 오래된 응답이 새 세션 상태를 덮는다.
  const session = useRef(0);
  useEffect(() => {
    session.current += 1;
  }, [uid]);

  useEffect(() => {
    const db = uid ? getFirebaseDb() : null;
    if (!uid || !db) return;
    return onSnapshot(
      doc(db, 'users', uid),
      // 서버가 아직 받지 않은 내 쓰기(동의·프로필 저장 직후)는 이동 기준으로 쓰지 않는다.
      // 저장이 거절되면 화면이 먼저 넘어가 버리지 않고 그 화면에서 오류를 보여 줄 수 있다.
      // 서버가 받아 주면 메타데이터 변경 알림이 와서 그때 이동한다.
      { includeMetadataChanges: true },
      (s) => {
        if (s.metadata.hasPendingWrites) return;
        setSnap({ uid, user: s.exists() ? (s.data() as Partial<UserDoc>) : null });
      },
      () => setSnap({ uid, user: null }),
    );
  }, [uid]);

  // 읽어 온 문서를 구독 결과와 같은 상태에 넣어서, 구독이 갱신되지 않아도 화면이 따라가게 한다.
  // 서버 읽기에 실패하면(연결 안 됨 등) 예외를 던져 호출한 쪽이 다시 시도할 수 있게 한다.
  const refresh = useCallback(async () => {
    const db = uid ? getFirebaseDb() : null;
    if (!uid || !db) return;
    const started = session.current;
    const s = await getDocFromServer(doc(db, 'users', uid));
    if (session.current !== started) return; // 읽는 동안 로그아웃·계정 전환이 있었으면 이 결과는 버린다
    setSnap({ uid, user: s.exists() ? (s.data() as Partial<UserDoc>) : null });
  }, [uid]);

  // uid가 바뀌었거나 아직 첫 응답이 없으면 로딩. Firebase 설정이 없으면 로그인이 안 되므로 여기까지 오지 않는다.
  const loading = !!uid && snap?.uid !== uid;
  return { loading, user: loading ? null : (snap?.user ?? null), refresh };
}

// 루트 레이아웃이 가진 refresh를 화면(S3)에서 쓰기 위한 컨텍스트.
export const RefreshUserContext = createContext<() => Promise<void>>(async () => {});
export const useRefreshUser = () => useContext(RefreshUserContext);
