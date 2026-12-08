import { useSyncExternalStore } from 'react';

// 계정 삭제를 요청하면 서버가 Auth 계정을 바로 지워서, 마이 화면이 닫히고 로그인 화면으로 돌아갈 수 있다.
// 그래도 "삭제 요청을 받았어요" 안내를 놓치지 않도록, 요청이 접수된 사실을 메모리에 두고 로그인 화면에서 보여 준다.
// 앱을 다시 켜면 사라지는 일회성 값이라 저장소에 쓰지 않는다.
export type AccountNotice = 'deletion-requested' | null;
let current: AccountNotice = null;
const listeners = new Set<() => void>();

export function setAccountNotice(notice: AccountNotice): void {
  current = notice;
  listeners.forEach((l) => l());
}

export function useAccountNotice(): AccountNotice {
  return useSyncExternalStore(
    (cb) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    () => current,
  );
}
