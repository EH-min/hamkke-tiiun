import { doc, serverTimestamp, setDoc, updateDoc } from 'firebase/firestore';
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

// 01-decisions.md "아이 나이": 정수 1~13
export const AGE_MIN = 1;
export const AGE_MAX = 13;

/** 숫자만 남긴 입력값을 나이로 바꾼다. 비었거나 범위 밖이면 null */
export function parseAge(text: string): UserDoc['child_age'] | null {
  if (!/^[0-9]{1,2}$/.test(text)) return null;
  const n = Number(text);
  return n >= AGE_MIN && n <= AGE_MAX ? n : null;
}

// S12 마이: 아이 프로필 수정. 호칭(call_name)도 이름에서 다시 만든다. 보안 규칙의 update 허용 필드 안에서만 쓴다.
// 바꾼 값만 쓴다. 다른 기기에서 그 사이 고친 다른 값을 이 화면에서 연 시점의 이전 값으로 덮지 않게 한다.
export async function updateChild(uid: string, input: { childName?: string; childAge?: UserDoc['child_age'] }): Promise<void> {
  const db = getFirebaseDb();
  if (!db) throw new Error('firebase-not-configured');
  const fields: Partial<Pick<UserDoc, 'child_name' | 'call_name' | 'child_age'>> = {};
  if (input.childName !== undefined) {
    const name = input.childName.trim();
    fields.child_name = name;
    fields.call_name = toCallName(name);
  }
  if (input.childAge !== undefined) fields.child_age = input.childAge;
  if (Object.keys(fields).length === 0) return;
  await updateDoc(doc(db, 'users', uid), fields);
}

// S12 마이: 일기 말투(다음에 만드는 초안부터 적용)와 가이드 알림 켜기·끄기
export async function updateSettings(uid: string, input: Partial<Pick<UserDoc, 'tone' | 'push_enabled'>>): Promise<void> {
  const db = getFirebaseDb();
  if (!db) throw new Error('firebase-not-configured');
  await updateDoc(doc(db, 'users', uid), input);
}
