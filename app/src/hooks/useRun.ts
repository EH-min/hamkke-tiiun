import { useEffect, useRef, useState } from 'react';
import { ApiError } from '@/services/api';

// S7·S9 공통: 서버 요청 하나를 실행하고 진행 중·오류 상태를 돌려준다.
export function errorMessage(e: unknown): string {
  const code = e instanceof ApiError ? e.code : '';
  if (code === 'RECORD_NOT_SAVABLE') return '지금은 저장할 수 없는 기록이에요.';
  if (code === 'ALBUM_BUILDING') return '앨범을 만드는 중이에요. 잠시 뒤 다시 저장해 주세요.';
  // 서버가 삭제 접수 여부를 확정하지 못한 경우: 이미 접수됐을 수도 있다 (04-api.md DELETE /me)
  if (code === 'ACCOUNT_DELETION_STATE_UNKNOWN') return '삭제 요청이 접수됐는지 확인하지 못했어요. 인터넷 연결을 확인하고 다시 시도해 주세요.';
  if (code === 'ACCOUNT_CHANGED') return '로그인한 계정이 바뀌었어요. 계정을 확인한 뒤 다시 시도해 주세요.';
  if (code === 'CULTIVATION_END_UNAVAILABLE') return '지금은 재배를 끝낼 수 없어요. 잠시 뒤 다시 시도해 주세요.';
  if (code === 'CULTIVATION_NOT_FOUND') return '재배를 찾을 수 없어요. 앱을 다시 열어 확인해 주세요.';
  if (code === 'NETWORK') return '인터넷 연결을 확인하고 다시 시도해 주세요.';
  if (code === 'RECORD_CHANGED') return '그 사이 기록이 바뀌었어요. 화면을 다시 열어 확인해 주세요.';
  if (e instanceof ApiError && e.status === 409) return '이미 처리 중이에요. 잠시 뒤 다시 확인해 주세요.';
  return '요청을 보내지 못했어요. 다시 시도해 주세요.';
}

export function useRun() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const running = useRef(false); // 버튼을 아주 빠르게 두 번 눌러도 요청이 겹치지 않게 한다
  // 응답이 늦게 와서 그 사이 사용자가 이 화면을 나갔다면, 성공 뒤 이동(after)을 하지 않는다. 새로 연 화면을 덮어쓰지 않게 한다.
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  async function run(fn: () => Promise<unknown>, after?: () => void) {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    setError(null);
    try {
      await fn();
      if (mounted.current) after?.();
    } catch (e) {
      setError(errorMessage(e));
    }
    running.current = false;
    setBusy(false);
  }
  return { busy, error, run };
}
