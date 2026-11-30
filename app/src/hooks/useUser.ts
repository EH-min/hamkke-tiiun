import { doc, onSnapshot } from 'firebase/firestore';
import { useEffect, useState } from 'react';
import { getFirebaseDb } from '@/services/firebase';
import type { UserDoc } from '@/types/user';

type Snapshot = { uid: string; user: Partial<UserDoc> | null };

// users/{uid} 구독. 동의만 하고 끈 사용자는 child_name 등이 아직 없어서 Partial이다 (02-ux.md 첫 화면 표).
// 문서가 없거나 읽기에 실패하면 user는 null이다.
export function useUser(uid: string | undefined): { loading: boolean; user: Partial<UserDoc> | null } {
  const [snap, setSnap] = useState<Snapshot | null>(null);

  useEffect(() => {
    const db = uid ? getFirebaseDb() : null;
    if (!uid || !db) return;
    return onSnapshot(
      doc(db, 'users', uid),
      // 기본 값(serverTimestamps 'none')을 쓴다: 방금 쓴 consent_at은 서버가 받아 줄 때까지 null이라,
      // 저장이 거절되면 화면이 먼저 넘어가 버리지 않고 동의 화면에서 오류를 보여 줄 수 있다.
      (s) => setSnap({ uid, user: s.exists() ? (s.data() as Partial<UserDoc>) : null }),
      () => setSnap({ uid, user: null }),
    );
  }, [uid]);

  // uid가 바뀌었거나 아직 첫 응답이 없으면 로딩. Firebase 설정이 없으면 로그인이 안 되므로 여기까지 오지 않는다.
  const loading = !!uid && snap?.uid !== uid;
  return { loading, user: loading ? null : (snap?.user ?? null) };
}
