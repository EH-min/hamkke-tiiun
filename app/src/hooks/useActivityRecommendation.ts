import { useIsFocused } from 'expo-router';
import { useEffect, useRef, useState } from 'react';
import { ApiError, recommendActivity } from '@/services/api';
import { createHomeRead } from '@/services/homeRead';
import type { ActivityRecommendationResponse, FamilyActivity } from '@/types/api';

const recommendations = createHomeRead<ActivityRecommendationResponse>();

// 홈(S4)의 가족 활동 카드에 쓸 이번 회차 추천. 홈이 열릴 때, 한국 날짜가 바뀔 때, 일시 오류 뒤 홈으로 돌아올 때 서버에 묻는다(04-api.md).
// 서버는 회차(5일)와 지금 상태(단계·상황·마지막 기록일)마다 한 번만 만들어 저장한다. 같은 상태에서는 다시 불러도 문구가 바뀌지 않고,
// 기록을 저장해 상태가 바뀌면 stateKey가 달라져 같은 날이라도 다시 묻는다. stateKey가 비어 있으면(최근 기록을 불러오는 중) 묻지 않는다.
// 보여 줄 추천이 없거나(심은 날 전, 종료, 동의 없음) 불러오지 못하면 null이다. 이 카드는 홈의 나머지를 막지 않으니 오류는 조용히 숨긴다.

// 연결 문제나 서버 쪽 일시 오류라서 나중에 다시 물으면 될 수 있는 실패. 4xx(동의 없음·재배 없음·종료)는 다시 물어도 같아서 제외한다.
const isTransient = (e: unknown): boolean => !(e instanceof ApiError) || e.code === 'NETWORK' || e.code === 'TOKEN_ERROR' || e.status >= 500;

export function useActivityRecommendation(uid: string | undefined, cid: string | undefined, today: string, stateKey: string, request: typeof recommendActivity = recommendActivity): FamilyActivity | null {
  const key = uid && cid && stateKey ? `${uid}/${cid}/${today}/${stateKey}` : '';
  const [result, setResult] = useState<{ key: string; activity: FamilyActivity | null; final: boolean } | null>(null);
  const focused = useIsFocused();
  const previous = useRef('');
  const loading = useRef('');
  const generation = useRef<object | null>(null);
  // A → B → A에서 첫 A의 결과 및 진행 중인 요청을 재사용하지 않는다.
  if (result && result.key !== key) setResult(null);
  useEffect(() => {
    if (previous.current && previous.current !== key) recommendations.invalidate(previous.current);
    previous.current = key;
    generation.current = {};
    return () => {
      generation.current = null;
      loading.current = '';
    };
  }, [key]);

  const settled = result?.key === key && result.final;
  useEffect(() => {
    if (!focused || !uid || !cid || !key || settled || loading.current === key) return;
    const started = generation.current;
    loading.current = key;
    const done = (activity: FamilyActivity | null, final: boolean) => {
      if (generation.current !== started) return;
      loading.current = '';
      setResult({ key, activity, final });
    };
    recommendations.run(key, () => request(cid, uid)).then(
      (r) => done(r.status === 'suggested' ? r.activity : null, true),
      (e: unknown) => done(null, !isTransient(e)),
    );
  }, [uid, cid, key, request, focused, settled]);

  return result?.key === key ? result.activity : null;
}
