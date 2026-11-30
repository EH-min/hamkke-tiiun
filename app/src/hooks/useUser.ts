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
      // 방금 쓴 serverTimestamp가 서버 확정 전이어도 consent_at을 바로 읽도록 추정값을 쓴다.
      (s) => setSnap({ uid, user: s.exists() ? (s.data({ serverTimestamps: 'estimate' }) as Partial<UserDoc>) : null }),
      () => setSnap({ uid, user: null }),
    );
  }, [uid]);

  // uid가 바뀌었거나 아직 첫 응답이 없으면 로딩. Firebase 설정이 없으면 로그인이 안 되므로 여기까지 오지 않는다.
  const loading = !!uid && snap?.uid !== uid;
  return { loading, user: loading ? null : (snap?.user ?? null) };
}
