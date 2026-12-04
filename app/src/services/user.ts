import { deleteField, doc, runTransaction, serverTimestamp, setDoc, updateDoc } from 'firebase/firestore';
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

// S12 마이 가이드 알림과 푸시 토큰 (보안 규칙의 update 허용 필드 push_enabled, push_token 안에서만 쓴다)
async function updatePush(uid: string, fields: Record<string, unknown>): Promise<void> {
  const db = getFirebaseDb();
  if (!db) throw new Error('firebase-not-configured');
  await updateDoc(doc(db, 'users', uid), fields);
}
/** 알림을 켠다: 이 기기의 토큰을 저장하고 push_enabled를 켠다 */
export const enablePush = (uid: string, token: string) => updatePush(uid, { push_enabled: true, push_token: token });
/** 알림을 끈다: 서버 토큰이 이 기기 토큰과 같을 때만 push_enabled를 끄고 토큰을 지운다(그 사이 다른 기기가 옮겨 갔다면 그 기기의 알림을 끄지 않는다) */
export async function disablePush(uid: string, token: string): Promise<void> {
  const db = getFirebaseDb();
  if (!db) throw new Error('firebase-not-configured');
  const ref = doc(db, 'users', uid);
  await runTransaction(db, async (tx) => {
    const snap = await tx.get(ref);
    if (snap.data()?.push_token === token) tx.update(ref, { push_enabled: false, push_token: deleteField() });
  });
}
/** 토큰만 갱신한다(알림 설정은 그대로) */
export async function syncPushToken(
  uid: string, token: string, expectedToken: string | undefined, isCurrent: () => boolean,
): Promise<boolean> {
  const db = getFirebaseDb();
  if (!db) throw new Error('firebase-not-configured');
  const ref = doc(db, 'users', uid);
  return runTransaction(db, async (tx) => {
    const profile = (await tx.get(ref)).data();
    if (!isCurrent() || profile?.push_enabled !== true || profile.push_token !== expectedToken) return false;
    tx.update(ref, { push_token: token });
    return true;
  });
}
/** 이 기기에서 로그아웃할 때: 서버의 토큰이 이 기기 토큰과 같을 때만 지운다(그 사이 다른 기기나 새 토큰으로 바뀌었다면 건드리지 않는다). 서버에 닿아야 하므로 오프라인이면 실패한다 */
export async function forgetPushToken(uid: string, token: string, signal: AbortSignal): Promise<void> {
  const db = getFirebaseDb();
  if (!db) throw new Error('firebase-not-configured');
  const ref = doc(db, 'users', uid);
  await runTransaction(db, async (tx) => {
    const snap = await tx.get(ref);
    if (!signal.aborted && snap.data()?.push_token === token) tx.update(ref, { push_token: deleteField() });
  });
}
