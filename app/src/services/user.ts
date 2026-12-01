import { doc, getDocFromServer, serverTimestamp, setDoc, updateDoc } from 'firebase/firestore';
import type { UserDoc } from '@/types/user';
import { toCallName } from './callName';
import { getFirebaseDb } from './firebase';

// S1-1 보호자 동의: users/{uid}를 처음 만들며 consent_at을 저장한다 (03-data-model.md, 보안 규칙의 create 허용 필드).
// 나머지 프로필 필드(child_name 등)는 S2에서 채운다. 이미 문서가 있으면 규칙상 consent_at은 수정할 수 없다.
export async function saveConsent(uid: string): Promise<void> {
  const db = getFirebaseDb();
  if (!db) throw new Error('firebase-not-configured');
  await setDoc(doc(db, 'users', uid), { consent_at: serverTimestamp(), created_at: serverTimestamp() });
}

// S2 아이 프로필 (02-ux.md, 06-app.md): child_name과 call_name을 함께 저장한다.
// tone('parent')과 push_enabled(true)는 03-data-model.md의 기본값이고, 서버 모델(UserDoc)이 필수로 요구해서 여기서 채운다.
// 보안 규칙의 update 허용 필드(child_name, call_name, child_age, tone, push_enabled, push_token) 안에서만 쓴다.
export async function saveProfile(uid: string, input: { childName: string; childAge: UserDoc['child_age'] }): Promise<void> {
  const db = getFirebaseDb();
  if (!db) throw new Error('firebase-not-configured');
  const name = input.childName.trim();
  await updateDoc(doc(db, 'users', uid), {
    child_name: name,
    call_name: toCallName(name),
    child_age: input.childAge,
    tone: 'parent',
    push_enabled: true,
  });
}

// S3: 재배 생성(201) 뒤 users 문서 구독이 늦을 때, 서버에서 문서를 다시 읽어 구독을 갱신시킨다.
// 재배 생성 요청(POST /cultivations)은 다시 보내지 않는다.
export async function refreshUser(uid: string): Promise<void> {
  const db = getFirebaseDb();
  if (!db) throw new Error('firebase-not-configured');
  await getDocFromServer(doc(db, 'users', uid));
}
