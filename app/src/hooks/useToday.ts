import { useEffect, useState } from 'react';
import { AppState } from 'react-native';
import { todayKst } from '@/services/kst';

// 오늘 날짜(KST). 화면을 켜 둔 채 자정이 지나거나 앱이 다시 앞으로 오면 바뀐다 (단계·N일째가 날짜로 정해지기 때문).
export function useToday(): string {
  const [today, setToday] = useState(todayKst);

  useEffect(() => {
    // 다음 KST 자정까지 남은 시간 (한국은 UTC+9 고정, kst.ts)
    const msToMidnight = 86_400_000 - ((Date.now() + 9 * 3_600_000) % 86_400_000);
    const timer = setTimeout(() => setToday(todayKst()), msToMidnight + 1000);
    const sub = AppState.addEventListener('change', (s) => s === 'active' && setToday(todayKst()));
    return () => {
      clearTimeout(timer);
      sub.remove();
    };
  }, [today]);

  return today;
}
