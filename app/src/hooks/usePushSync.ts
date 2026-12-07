import { useEffect } from 'react';
import { clearLastPushToken, getPushToken, queuePushUpdate, readLastPushToken, setLastPushToken } from '@/services/push';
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
    let timer: ReturnType<typeof setTimeout> | undefined;
    // 토큰을 못 받았거나 저장에 실패하면(연결 문제 등) 앱을 다시 열지 않아도 되게 몇 번 다시 시도한다.
    const run = async (attempt: number) => {
      let failed = false;
      try {
        const r = await getPushToken({ ask: false });
        if (!alive) return;
        if (r.status === 'error') failed = true;
        else if (r.status === 'ok') {
          await queuePushUpdate(uid, async (isCurrent) => {
            if (!alive) return;
            if (r.token === stored) {
              await setLastPushToken(uid, r.token);
              return;
            }
            const last = await readLastPushToken(uid); // 읽기 실패는 던져서 다시 시도한다(없는 것으로 보고 되돌리다 기록을 잃지 않게)
            if (!alive || !isCurrent() || (stored && stored !== last)) return;
            // 이 기기 기록을 먼저 남기고 서버에 쓴다(기록 없이 서버에 토큰이 남지 않게). 쓰지 못했으면 기록을 되돌린다.
            await setLastPushToken(uid, r.token);
            let saved = false;
            try {
              saved = await syncPushToken(uid, r.token, stored, () => alive && isCurrent());
            } finally {
              if (!saved) await (last ? setLastPushToken(uid, last) : clearLastPushToken(uid)).catch(() => {});
            }
          });
        }
      } catch {
        failed = true;
      }
      if (failed && alive && attempt < 3) timer = setTimeout(() => void run(attempt + 1), 10_000 * 2 ** attempt);
    };
    void run(0);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [uid, enabled, stored]);
}
