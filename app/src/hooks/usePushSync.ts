import { useEffect } from 'react';
import { getLastPushToken, getPushToken, queuePushUpdate, setLastPushToken } from '@/services/push';
import { syncPushToken } from '@/services/user';
import type { UserDoc } from '@/types/user';

// 알림이 켜져 있고(push_enabled) 권한이 이미 허용된 기기는 조용히 토큰을 맞춘다. 여기서는 권한을 묻지 않는다(마이의 스위치에서만 묻는다).
// 계정에는 토큰이 하나뿐이라 기기끼리 덮어쓰지 않도록 한다:
// - 저장된 토큰이 이 기기 것과 같으면 기록만 갱신한다.
// - 저장된 토큰이 없거나 이 기기가 마지막으로 저장한 토큰이면(토큰이 바뀐 경우) 새 토큰으로 저장한다.
// - 그 밖에는 다른 기기의 토큰이므로 건드리지 않는다. 이 기기로 옮기려면 마이에서 스위치를 다시 켠다.
export function usePushSync(uid: string | undefined, profile: Partial<UserDoc> | null) {
  const enabled = profile?.push_enabled === true;
  const stored = profile?.push_token;
  useEffect(() => {
    if (!uid || !enabled) return;
    let alive = true;
    (async () => {
      const r = await getPushToken({ ask: false });
      if (!alive || r.status !== 'ok') return;
      await queuePushUpdate(uid, async (isCurrent) => {
        if (!alive) return;
        if (r.token === stored) {
          await setLastPushToken(uid, r.token);
          return;
        }
        const last = await getLastPushToken(uid);
        if (!alive || !isCurrent() || (stored && stored !== last)) return;
        if (await syncPushToken(uid, r.token, stored, () => alive && isCurrent())) {
          await setLastPushToken(uid, r.token);
        }
      });
    })().catch(() => {});
    return () => {
      alive = false;
    };
  }, [uid, enabled, stored]);
}
