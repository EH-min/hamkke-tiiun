import { GoogleAuthProvider, signInWithCredential, signOut as firebaseSignOut } from 'firebase/auth';
import {
  GoogleSignin,
  isCancelledResponse,
  isErrorWithCode,
  isSuccessResponse,
  statusCodes,
} from '@react-native-google-signin/google-signin';
import { getFirebaseAuth, googleWebClientId, isFirebaseConfigured } from './firebase';

export type SignInResult =
  | { status: 'success' }
  | { status: 'cancelled' }
  | { status: 'error'; message: string };

let googleConfigured = false;

function configureGoogle() {
  if (googleConfigured) return;
  // webClientId = Firebase 콘솔의 "웹 클라이언트 ID". idToken을 받아 Firebase에 넘기려면 필요하다.
  GoogleSignin.configure({ webClientId: googleWebClientId });
  googleConfigured = true;
}

// 로그에는 오류 코드만 남긴다. 계정 이메일·토큰·이름은 남기지 않는다 (AGENTS.md 7).
function errorMessage(error: unknown): string {
  if (isErrorWithCode(error)) {
    switch (error.code) {
      case statusCodes.IN_PROGRESS:
        return '이미 로그인하는 중이에요. 잠시만 기다려 주세요.';
      case statusCodes.PLAY_SERVICES_NOT_AVAILABLE:
        return 'Google Play 서비스를 사용할 수 없어요. 폰의 Play 스토어와 업데이트를 확인해 주세요.';
      default:
        return `Google 로그인에 실패했어요. 다시 시도해 주세요. (${error.code})`;
    }
  }
  const code = (error as { code?: unknown } | null)?.code;
  if (typeof code === 'string' && code.startsWith('auth/')) {
    if (code === 'auth/network-request-failed') {
      return '인터넷 연결을 확인하고 다시 시도해 주세요.';
    }
    return `로그인 정보를 확인하지 못했어요. 다시 시도해 주세요. (${code})`;
  }
  return '로그인에 실패했어요. 다시 시도해 주세요.';
}

export async function signInWithGoogle(): Promise<SignInResult> {
  const auth = getFirebaseAuth();
  if (!isFirebaseConfigured || !auth) {
    return { status: 'error', message: 'Firebase 설정이 비어 있어요. app/.env를 확인해 주세요.' };
  }
  try {
    configureGoogle();
    await GoogleSignin.hasPlayServices({ showPlayServicesUpdateDialog: true });
    const response = await GoogleSignin.signIn();
    if (isCancelledResponse(response)) return { status: 'cancelled' };
    if (!isSuccessResponse(response) || !response.data.idToken) {
      return { status: 'error', message: 'Google에서 로그인 정보를 받지 못했어요. 다시 시도해 주세요.' };
    }
    await signInWithCredential(auth, GoogleAuthProvider.credential(response.data.idToken));
    return { status: 'success' };
  } catch (error) {
    if (isErrorWithCode(error) && error.code === statusCodes.SIGN_IN_CANCELLED) {
      return { status: 'cancelled' };
    }
    if (__DEV__) console.warn('[auth] sign-in failed', (error as { code?: unknown } | null)?.code);
    return { status: 'error', message: errorMessage(error) };
  }
}

export async function signOut(): Promise<void> {
  const auth = getFirebaseAuth();
  if (auth) await firebaseSignOut(auth);
  try {
    await GoogleSignin.signOut();
  } catch {
    // Google 쪽 정리가 실패해도 Firebase 로그아웃은 이미 끝났다.
  }
}
