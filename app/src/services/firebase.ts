import AsyncStorage from '@react-native-async-storage/async-storage';
import { getApp, getApps, initializeApp, type FirebaseApp } from 'firebase/app';
import { getAuth, getReactNativePersistence, initializeAuth, type Auth } from 'firebase/auth';
import { getFirestore, initializeFirestore, type Firestore } from 'firebase/firestore';
import { getStorage, type FirebaseStorage } from 'firebase/storage';

// 06-app.md: Firebase JS SDK. Auth 세션은 AsyncStorage에 저장해 앱을 껐다 켜도 유지한다.
// 값은 app/.env.example의 EXPO_PUBLIC_* 이름 그대로 쓴다 (비밀 값 아님, 코드에 직접 넣지 않는다).
const config = {
  apiKey: process.env.EXPO_PUBLIC_FIREBASE_API_KEY,
  authDomain: process.env.EXPO_PUBLIC_FIREBASE_AUTH_DOMAIN,
  projectId: process.env.EXPO_PUBLIC_FIREBASE_PROJECT_ID,
  storageBucket: process.env.EXPO_PUBLIC_FIREBASE_STORAGE_BUCKET,
  appId: process.env.EXPO_PUBLIC_FIREBASE_APP_ID,
};

export const googleWebClientId = process.env.EXPO_PUBLIC_GOOGLE_WEB_CLIENT_ID ?? '';

/** 로그인에 꼭 필요한 값이 모두 채워졌는지. 비어 있으면 Firebase를 초기화하지 않는다. */
export const missingConfigKeys: string[] = [
  ['EXPO_PUBLIC_FIREBASE_API_KEY', config.apiKey],
  ['EXPO_PUBLIC_FIREBASE_AUTH_DOMAIN', config.authDomain],
  ['EXPO_PUBLIC_FIREBASE_PROJECT_ID', config.projectId],
  ['EXPO_PUBLIC_FIREBASE_APP_ID', config.appId],
  ['EXPO_PUBLIC_GOOGLE_WEB_CLIENT_ID', googleWebClientId],
]
  .filter(([, value]) => !value)
  .map(([name]) => name as string);

export const isFirebaseConfigured = missingConfigKeys.length === 0;

let cachedAuth: Auth | null = null;

function getFirebaseApp(): FirebaseApp {
  return getApps().length > 0 ? getApp() : initializeApp(config);
}

/** 설정이 없으면 null. 있으면 AsyncStorage 영속 Auth를 한 번만 만든다. */
export function getFirebaseAuth(): Auth | null {
  if (!isFirebaseConfigured) return null;
  if (cachedAuth) return cachedAuth;
  const app = getFirebaseApp();
  try {
    cachedAuth = initializeAuth(app, { persistence: getReactNativePersistence(AsyncStorage) });
  } catch {
    // 개발 중 빠른 새로고침으로 이미 초기화된 경우
    cachedAuth = getAuth(app);
  }
  return cachedAuth;
}

let cachedDb: Firestore | null = null;

/** 설정이 없으면 null. React Native에서는 연결 방식을 자동 감지(long polling)하도록 켠다. */
export function getFirebaseDb(): Firestore | null {
  if (!isFirebaseConfigured) return null;
  if (cachedDb) return cachedDb;
  const app = getFirebaseApp();
  try {
    cachedDb = initializeFirestore(app, { experimentalAutoDetectLongPolling: true });
  } catch {
    cachedDb = getFirestore(app);
  }
  return cachedDb;
}

/** 설정이 없으면 null. 사진 업로드(S6)에 쓴다. */
export function getFirebaseStorage(): FirebaseStorage | null {
  if (!isFirebaseConfigured) return null;
  const storage = getStorage(getFirebaseApp());
  // SDK 기본 재시도 시간은 10분이라 연결이 끊기면 업로드 화면에 오래 갇힌다. 재시도 대기 시간을 30초로 줄인다.
  // 이미 나간 요청이 멈춘 경우는 이 설정으로 끊기지 않아서 upload.ts가 전송 바이트가 늘지 않는 시도를 따로 끝낸다 (06-app.md 재시도는 앱이 한다).
  storage.maxUploadRetryTime = 30_000;
  storage.maxOperationRetryTime = 30_000;
  return storage;
}
