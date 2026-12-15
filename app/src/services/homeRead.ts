import { getFirebaseAuth } from './firebase';

// 한 번에 활성인 홈은 하나다. 다른 기준으로 넘어가면 이전 요청과 분리한다(A → B → A).
// 완료된 값은 보관하지 않는다. 같은 uid로 다시 로그인해도 인증 세션이 다르면 공유하지 않는다.
export function createHomeRead<T>() {
  type User = NonNullable<ReturnType<typeof getFirebaseAuth>>['currentUser'];
  let pending: { key: string; user: User; promise: Promise<T> } | undefined;
  return {
    invalidate(key: string) {
      if (pending?.key === key) pending = undefined;
    },
    run(key: string, read: () => Promise<T>): Promise<T> {
      const user = getFirebaseAuth()?.currentUser ?? null;
      if (pending?.key === key && pending.user === user) return pending.promise;
      const promise = read().finally(() => {
        if (pending?.promise === promise) pending = undefined;
      });
      pending = { key, user, promise };
      return promise;
    },
  };
}
