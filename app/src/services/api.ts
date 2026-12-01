import { getFirebaseAuth } from './firebase';

// 04-api.md: 모든 공개 API 요청에 `Authorization: Bearer <Firebase ID 토큰>`, 오류 본문은 { error: { code, message } }.
// 서버 주소는 app/.env의 EXPO_PUBLIC_API_BASE_URL. Cloud Run이 잠들어 있으면 첫 요청이 느려서 넉넉하게 기다린다.
const BASE_URL = (process.env.EXPO_PUBLIC_API_BASE_URL ?? '').replace(/\/+$/, '');
const TIMEOUT_MS = 30_000;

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

async function request<T>(method: 'POST', path: string, body: unknown): Promise<T> {
  if (!BASE_URL) throw new ApiError('NOT_CONFIGURED', 0, 'EXPO_PUBLIC_API_BASE_URL is empty');
  const user = getFirebaseAuth()?.currentUser;
  if (!user) throw new ApiError('UNAUTHENTICATED', 401, 'not signed in');
  // 토큰이 만료돼 갱신해야 하는데 연결이 끊기면 여기서 실패한다. 서버 오류와 같은 형식(NETWORK)으로 바꿔 던진다.
  const token = await user.getIdToken().catch(() => {
    throw new ApiError('NETWORK', 0, 'could not get id token');
  });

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
