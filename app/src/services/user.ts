import { doc, serverTimestamp, setDoc } from 'firebase/firestore';
import { getFirebaseDb } from './firebase';

// S1-1 보호자 동의: users/{uid}를 처음 만들며 consent_at을 저장한다 (03-data-model.md, 보안 규칙의 create 허용 필드).
// 나머지 프로필 필드(child_name 등)는 S2에서 채운다. 이미 문서가 있으면 규칙상 consent_at은 수정할 수 없다.
export async function saveConsent(uid: string): Promise<void> {
  const db = getFirebaseDb();
  if (!db) throw new Error('firebase-not-configured');
  await setDoc(doc(db, 'users', uid), { consent_at: serverTimestamp(), created_at: serverTimestamp() });
}
