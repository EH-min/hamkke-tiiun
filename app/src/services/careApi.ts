import { uuid } from 'expo';
import type { CareActionRequest, CareActionResponse, CarePlanResponse } from '@/types/care';
import { ApiError, request } from './api';

export const careMock = __DEV__ && process.env.EXPO_PUBLIC_CARE_MOCK === 'true';
export type ActionInput = Omit<CareActionRequest, 'request_id'>;

function delay(ms: number, signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    const stop = () => {
      clearTimeout(timer);
      reject(new Error('cancelled'));
    };
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', stop);
      resolve();
    }, ms);
    signal.addEventListener('abort', stop);
    if (signal.aborted) stop();
  });
}

export function careApi(uid: string, cid: string, failPlan = false) {
  const path = '/cultivations/' + encodeURIComponent(cid);
  // eslint-disable-next-line @typescript-eslint/no-require-imports -- 개발 모드에서만 fixture를 읽는다.
  const fixtures = __DEV__ && careMock ? (require('./careMock') as typeof import('./careMock')) : null;
  let current = fixtures?.mockPlans[cid];
  return {
    async plan(): Promise<CarePlanResponse> {
      if (!fixtures) return request('POST', path + '/care-plan', {}, uid);
      if (!current) throw new ApiError('CARE_PLAN_UNAVAILABLE', 503, 'Mock');
      return current;
    },
    async act(input: ActionInput, signal: AbortSignal): Promise<CareActionResponse> {
      const body = { ...input, request_id: uuid.v4() };
      if (fixtures) {
        const response = fixtures.mockAction(body, failPlan);
        current = response.plan ? { plan: response.plan } : undefined;
        return response;
      }
      const waits = [1000, 3000];
      for (let i = 0; !signal.aborted; i++) {
        try {
          return await request<CareActionResponse>('POST', path + '/care-actions', body, uid);
        } catch (e) {
          if (i >= waits.length || !(e instanceof ApiError && (e.code === 'NETWORK' || (e.status === 503 && e.code === 'CARE_LOG_UNAVAILABLE'))))
            throw e;
          await delay(waits[i], signal);
        }
      }
      throw new Error('cancelled');
    },
  };
}
