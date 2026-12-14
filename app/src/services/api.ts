import type { ActivityRecommendationResponse, CreateRecordRequest, CreateRecordResponse, KitRecommendationRequest, KitRecommendationResponse, SaveRecordRequest, UploadedPhoto } from '@/types/api';
import type { RecordStatus } from '@/types/enums';
import { getFirebaseAuth } from './firebase';

// 04-api.md: 모든 공개 API 요청에 `Authorization: Bearer <Firebase ID 토큰>`, 오류 본문은 { error: { code, message } }.
// 서버 주소는 app/.env의 EXPO_PUBLIC_API_BASE_URL. Cloud Run이 잠들어 있으면 첫 요청이 느려서 넉넉하게 기다린다.
const BASE_URL = (process.env.EXPO_PUBLIC_API_BASE_URL ?? '').replace(/\/+$/, '');
const TIMEOUT_MS = 30_000;
// 이 코드들은 연결 문제가 아니라 계정·세션이 무효라서 다시 로그인해야 한다 (Firebase Auth 오류 코드).
const CREDENTIAL_CODES = new Set([
  'auth/user-token-expired',
  'auth/user-disabled',
  'auth/user-not-found',
  'auth/invalid-user-token',
  'auth/requires-recent-login',
]);

export class ApiError extends Error {
  /** 서버가 준 코드(예: ACTIVE_EXISTS). 서버까지 못 갔으면 NETWORK, 주소가 없으면 NOT_CONFIGURED. */
  code: string;
  status: number;
  constructor(code: string, status: number, message: string) {
    super(message);
    this.code = code;
    this.status = status;
  }
}

// expectUid: 사용자가 확인한 계정과 요청을 보낼 계정이 같아야 할 때(되돌릴 수 없는 요청). 다르면 보내지 않는다.
export async function request<T>(method: 'POST' | 'PATCH' | 'DELETE', path: string, body?: unknown, expectUid?: string): Promise<T> {
  if (!BASE_URL) throw new ApiError('NOT_CONFIGURED', 0, 'EXPO_PUBLIC_API_BASE_URL is empty');
  const user = getFirebaseAuth()?.currentUser;
  if (!user) throw new ApiError('UNAUTHENTICATED', 401, 'not signed in');
  if (expectUid && user.uid !== expectUid) throw new ApiError('ACCOUNT_CHANGED', 0, 'signed-in account changed');
  // 토큰을 갱신해야 하는데 실패한 경우: 연결 문제는 NETWORK, 다시 로그인해야 하는 문제는 UNAUTHENTICATED로 나눈다.
  const token = await user.getIdToken().catch((e: unknown) => {
    const code = (e as { code?: unknown } | null)?.code;
    if (typeof code === 'string' && CREDENTIAL_CODES.has(code)) throw new ApiError('UNAUTHENTICATED', 401, code);
    if (code === 'auth/network-request-failed' || code === 'auth/timeout') throw new ApiError('NETWORK', 0, code);
    throw new ApiError('TOKEN_ERROR', 0, typeof code === 'string' ? code : 'unknown');
  });

  // 토큰 갱신 중 로그아웃·계정 전환이 일어나면 이전 세션의 요청을 보내지 않는다.
  if (expectUid && getFirebaseAuth()?.currentUser !== user) throw new ApiError('ACCOUNT_CHANGED', 0, 'signed-in account changed');
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const res = await fetch(`${BASE_URL}${path}`, {
      method,
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: controller.signal,
    });
    const json = (await res.json().catch(() => null)) as { error?: { code?: string; message?: string } } | null;
    if (!res.ok) throw new ApiError(json?.error?.code ?? 'REQUEST_ERROR', res.status, json?.error?.message ?? `HTTP ${res.status}`);
    return json as T;
  } catch (e) {
    if (e instanceof ApiError) throw e;
    throw new ApiError('NETWORK', 0, 'network request failed');
  } finally {
    clearTimeout(timer);
  }
}

/** S3 재배 시작. 진행 중인 재배가 있으면 409 ACTIVE_EXISTS, 등록되지 않은 키트면 422 INVALID_KIT. */
export function startCultivation(input: { kit_id: string; planted_at: string }): Promise<{ cultivation_id: string }> {
  return request('POST', '/cultivations', input);
}

/** S6 [올리기] 사진 업로드가 끝난 뒤. 같은 record_id로 다시 보내도 서버가 중복을 막는다 (04-api.md). */
export function createRecord(input: CreateRecordRequest): Promise<CreateRecordResponse> {
  return request('POST', '/records', input);
}

/** S7 [저장]. 대표 사진 인덱스는 usable != false 사진만 남긴 배열 기준이다. 저장할 수 없는 상태는 409 RECORD_NOT_SAVABLE. */
export function saveRecord(rid: string, input: SaveRecordRequest): Promise<unknown> {
  return request('PATCH', `/records/${rid}`, input);
}

// 화면에 보이는 기록의 analysis_run을 expected_run으로 보낸다. 버튼을 두 번 눌러도 서버가 분석을 한 번만 새로 시작한다 (06-app.md).
export const retryRecord = (rid: string, expected_run: number, photos?: UploadedPhoto[]): Promise<unknown> => request('POST', `/records/${rid}/retry`, photos ? { expected_run, photos } : { expected_run });
export const freeRecord = (rid: string, expected_run: number): Promise<unknown> => request('POST', `/records/${rid}/free`, { expected_run });
export const redraftRecord = (rid: string, expected_run: number): Promise<unknown> => request('POST', `/records/${rid}/redraft`, { expected_run });

/** S10 [수확하고 앨범 만들기] / [다시 만들기]. 서버가 재배를 끝내고 앨범 만들기를 등록한다 (04-api.md). 앨범이 이미 만들어지는 중이면 아무것도 하지 않는다. */
export const completeCultivation = (cid: string): Promise<unknown> => request('POST', `/cultivations/${cid}/complete`, {});

/** 다음 키트 추천 안내의 현재 버전 (04-api.md). 다르면 서버가 409 KIT_RECOMMENDATION_NOTICE_CHANGED로 거절한다. */
export const KIT_RECOMMENDATION_NOTICE_VERSION = '1';

/** 다음 키트 추천. 안내를 확인하지 않았으면 403 KIT_RECOMMENDATION_ACK_REQUIRED, 하루 10회를 넘기면 429 KIT_RECOMMENDATION_LIMIT_REACHED (04-api.md). */
/** expectUid: 답변을 받은 계정. 요청을 보낼 때 로그인한 계정이 다르면 보내지 않는다(ACCOUNT_CHANGED). */
export const recommendKits = (input: KitRecommendationRequest, expectUid: string): Promise<KitRecommendationResponse> => request('POST', '/kit-recommendations', input, expectUid);

/** 다음 키트 추천 안내를 보호자가 확인했다고 서버에 알린다(204). 같은 버전을 다시 보내도 처음 확인 시각이 유지된다. */
export const acknowledgeKitRecommendation = (expectUid: string): Promise<unknown> => request('POST', '/kit-recommendations/acknowledgment', { notice_version: KIT_RECOMMENDATION_NOTICE_VERSION }, expectUid);

/**
 * S4 홈 가족 활동 추천 (04-api.md). 본문 없음. 회차마다 한 번만 만들어 저장하고, 같은 회차에 다시 부르면 저장된 같은 추천을 돌려준다.
 * 종료된 재배는 409 CULTIVATION_ENDED, 보호자 동의가 없으면 403 CONSENT_REQUIRED, 재배가 없으면 404 NOT_FOUND, 생성에 실패하면 502 ACTIVITY_RECOMMENDATION_FAILED.
 */
export const recommendActivity = (cid: string, expectUid: string): Promise<ActivityRecommendationResponse> => request('POST', `/cultivations/${encodeURIComponent(cid)}/activity-recommendations`, undefined, expectUid);

/** S4 [재배 끝내기]. 수확 없이 재배를 마친다(202, 본문 없음). 저장한 기록과 사진은 남고, 저장하지 않은 기록은 서버가 정리한다. 서버가 기능을 켜기 전에는 503 CULTIVATION_END_UNAVAILABLE (04-api.md). */
export const endCultivation = (cid: string): Promise<unknown> => request('POST', `/cultivations/${cid}/end`, {});

/** 사용자가 삭제를 확인한 시점의 기록 내용. 서버가 삭제를 선점하는 트랜잭션에서 현재 기록과 비교해 다르면 409 RECORD_CHANGED로 거절한다 (04-api.md). */
export type DeletePrecondition = { statuses: readonly RecordStatus[]; run: number; /** 확인한 기록의 record_instance_id. 값이 없던 옛 기록은 빈 문자열. */ instance: string; diary: boolean };

/** S9 [삭제]·S7 [기록 삭제]. 글과 사진이 함께 지워진다. 앨범이 만들어지는 중이면 서버가 그 작업을 무효로 한다 (04-api.md). */
export const deleteRecord = (rid: string, expect?: DeletePrecondition): Promise<unknown> => {
  const query = expect ? `?${[...expect.statuses.map((s) => `expected_status=${s}`), `expected_run=${expect.run}`, `expected_instance=${encodeURIComponent(expect.instance)}`, `confirmed_diary=${expect.diary}`].join('&')}` : '';
  return request('DELETE', `/records/${rid}${query}`);
};

/** S12 [계정과 데이터 삭제]. 요청 즉시 앱 접근이 막히고 서버가 정리한다(202, 본문 없음). 되돌릴 수 없다 (04-api.md). */
export const deleteAccount = (uid: string): Promise<unknown> => request('DELETE', '/me', undefined, uid);
