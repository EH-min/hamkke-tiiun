import AsyncStorage from '@react-native-async-storage/async-storage';
import Constants from 'expo-constants';
import * as Notifications from 'expo-notifications';
import { Platform } from 'react-native';
import { getFirebaseAuth } from './firebase';

// 06-app.md 푸시: expo-notifications로 Expo 푸시 토큰을 받아 users/{uid}.push_token에 저장한다. 서버는 Expo Push API로 보낸다 (04-api.md /tasks/daily-push).
// 앱이 켜져 있을 때도 배너와 알림음을 사용하고 배지는 쓰지 않는다.
// Android 상단 배너용 HIGH 채널. app.json의 defaultChannel 및 서버 /tasks/daily-push의 channelId와 맞춘다.
export const PUSH_CHANNEL = 'guide';

Notifications.setNotificationHandler({
  handleNotification: async () => ({ shouldShowBanner: true, shouldShowList: true, shouldPlaySound: true, shouldSetBadge: false }),
});

export type PushResult =
  | { status: 'ok'; token: string }
  | { status: 'denied' } // 사용자가 허용하지 않았다. 다시 물어볼 수 있다
  | { status: 'blocked' } // 더는 물어볼 수 없다. 기기 설정에서 켜야 한다
  | { status: 'error' }; // 토큰을 받지 못했다(연결, Firebase·EAS 설정 등)

/**
 * 알림 권한을 확인하고(ask면 필요할 때 물어보고) Expo 푸시 토큰을 받는다.
 * 안드로이드 13부터는 알림 채널이 있어야 권한 창이 뜨고 토큰도 받을 수 있어서 채널을 먼저 만든다.
 * 토큰 값은 로그에 남기지 않는다.
 */
export async function getPushToken({ ask }: { ask: boolean }): Promise<PushResult> {
  try {
    if (Platform.OS === 'android') {
      // 린트가 expo-notifications의 `export *` 안의 enum을 찾지 못한다(실제로는 있다). 내부 경로를 가져오지 않고 이 줄만 예외로 둔다.
      // eslint-disable-next-line import/namespace
      await Notifications.setNotificationChannelAsync(PUSH_CHANNEL, { name: '가이드 알림', importance: Notifications.AndroidImportance.HIGH });
    }
    let perm = await Notifications.getPermissionsAsync();
    if (!perm.granted && ask && perm.canAskAgain) perm = await Notifications.requestPermissionsAsync();
    if (!perm.granted) return perm.canAskAgain ? { status: 'denied' } : { status: 'blocked' };
    const projectId = Constants.expoConfig?.extra?.eas?.projectId ?? Constants.easConfig?.projectId;
    const token = await Notifications.getExpoPushTokenAsync(projectId ? { projectId } : undefined);
    return { status: 'ok', token: token.data };
  } catch (e) {
    if (__DEV__) console.warn('[push] token failed', (e as { code?: unknown } | null)?.code ?? 'unknown');
    return { status: 'error' };
  }
}

// 이 기기가 마지막으로 서버에 저장한 토큰. 계정에는 토큰이 하나뿐이라, 서버에 있는 토큰이 이 기록과 같을 때만 이 기기의 것으로 본다.
// 다른 기기의 토큰을 덮어쓰거나 지우지 않기 위해서다. 화면 표시와 자동 등록은 저장소를 못 읽으면 null(남의 것으로 취급)로 보고, 로그아웃은 못 읽으면 실패로 다룬다(readLastPushToken).
// TODO(docs): 한 계정을 여러 기기에서 쓰면 마지막으로 알림을 켠 기기 하나만 푸시를 받는다 (03-data-model.md의 push_token이 하나).
const lastKey = (uid: string) => `push:last:${uid}`;
export const getLastPushToken = (uid: string) => AsyncStorage.getItem(lastKey(uid)).catch(() => null);
/** 로그아웃용: 읽기 실패를 "기록 없음"(null)으로 바꾸지 않고 그대로 던진다 */
export const readLastPushToken = (uid: string) => AsyncStorage.getItem(lastKey(uid));
// 마이 화면이 이 기록으로 스위치를 그리므로, 자동 등록 등 어디서 바뀌어도 알 수 있게 저장이 끝난 뒤 알린다.
const lastListeners = new Set<(uid: string) => void>();
export function subscribeLastPushToken(listener: (uid: string) => void): () => void {
  lastListeners.add(listener);
  return () => void lastListeners.delete(listener);
}
const notifyLast = (uid: string) => lastListeners.forEach((l) => l(uid));
// 저장 실패는 던진다: 이 기록 없이 서버에 토큰이 남으면 로그아웃에서 지울 수 없다. 그래서 서버에 쓰기 전에 먼저 저장한다.
export const setLastPushToken = (uid: string, token: string) =>
  AsyncStorage.setItem(lastKey(uid), token).then(() => notifyLast(uid));
export const clearLastPushToken = (uid: string) =>
  AsyncStorage.removeItem(lastKey(uid)).catch(() => {}).then(() => notifyLast(uid));

const pendingPushUpdates = new Map<string, Promise<void>>();
const pausedPushUpdates = new Set<string>();

// 같은 계정에서 자동 갱신과 스위치 저장이 겹치면 순서대로 처리한다.
export async function queuePushUpdate(uid: string, update: (isCurrent: () => boolean) => Promise<void>): Promise<void> {
  const session = getFirebaseAuth()?.currentUser;
  const isCurrent = () => session?.uid === uid && getFirebaseAuth()?.currentUser === session && !pausedPushUpdates.has(uid);
  if (!isCurrent()) return;

  const previous = pendingPushUpdates.get(uid) ?? Promise.resolve();
  const pending = previous.catch(() => {}).then(() => {
    if (isCurrent()) return update(isCurrent);
  });
  pendingPushUpdates.set(uid, pending);
  try {
    await pending;
  } finally {
    if (pendingPushUpdates.get(uid) === pending) pendingPushUpdates.delete(uid);
  }
}

// 로그아웃이 시작되면 새 등록을 막고, 이미 진행 중인 쓰기를 기다린 뒤 토큰을 지운다.
export function pausePushUpdates(uid: string) {
  pausedPushUpdates.add(uid);
  return {
    pending: pendingPushUpdates.get(uid)?.catch(() => {}) ?? Promise.resolve(),
    resume: () => pausedPushUpdates.delete(uid),
  };
}
