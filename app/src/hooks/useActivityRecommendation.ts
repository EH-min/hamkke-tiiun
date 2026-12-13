import { useFocusEffect } from 'expo-router';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError, recommendActivity } from '@/services/api';
import type { FamilyActivity } from '@/types/api';

// 홈(S4)의 가족 활동 카드에 쓸 이번 회차 추천. 홈이 열릴 때, 한국 날짜가 바뀔 때, 일시 오류 뒤 홈으로 돌아올 때 서버에 묻는다(04-api.md).
// 서버는 회차(5일)와 지금 상태(단계·상황·마지막 기록일)마다 한 번만 만들어 저장한다. 같은 상태에서는 다시 불러도 문구가 바뀌지 않고,
// 기록을 저장해 상태가 바뀌면 stateKey가 달라져 같은 날이라도 다시 묻는다. stateKey가 비어 있으면(최근 기록을 불러오는 중) 묻지 않는다.
// 보여 줄 추천이 없거나(심은 날 전, 종료, 동의 없음) 불러오지 못하면 null이다. 이 카드는 홈의 나머지를 막지 않으니 오류는 조용히 숨긴다.

// 연결 문제나 서버 쪽 일시 오류라서 나중에 다시 물으면 될 수 있는 실패. 4xx(동의 없음·재배 없음·종료)는 다시 물어도 같아서 제외한다.
const isTransient = (e: unknown): boolean => !(e instanceof ApiError) || e.code === 'NETWORK' || e.code === 'TOKEN_ERROR' || e.status >= 500;

export function useActivityRecommendation(uid: string | undefined, cid: string | undefined, today: string, stateKey: string, request: typeof recommendActivity = recommendActivity): FamilyActivity | null {
  const key = uid && cid && stateKey ? `${uid}/${cid}/${today}/${stateKey}` : '';
  const [result, setResult] = useState<{ key: string; activity: FamilyActivity | null } | null>(null);
  const [visit, setVisit] = useState(0); // 홈이 화면에 다시 보일 때마다 늘어난다(처음 열릴 때는 제외)
  const firstFocus = useRef(true);
  const settled = useRef(''); // 더 물을 필요가 없는 답을 받은 key
  const loading = useRef(''); // 지금 요청 중인 key (같은 회차를 동시에 두 번 만들지 않게 한다)
  const current = useRef(key); // 늦게 온 응답이 지금의 key인지 가린다
  const mounted = useRef(true);

  useEffect(() => {
    current.current = key;
  }, [key]);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  useFocusEffect(
    useCallback(() => {
      // 처음 열릴 때의 포커스는 위 요청이 이미 맡고 있다. 다른 화면에 갔다가 돌아왔을 때만 다시 묻는다.
      if (firstFocus.current) firstFocus.current = false;
      else setVisit((v) => v + 1);
    }, []),
  );

  useEffect(() => {
    if (!uid || !cid || !key || settled.current === key || loading.current === key) return;
    loading.current = key;
    const done = (activity: FamilyActivity | null, final: boolean) => {
      if (loading.current === key) loading.current = '';
      // 화면이 없어졌거나 날짜·재배가 바뀐 뒤 늦게 온 응답은 버린다. settled도 갱신하지 않는다(settled는 key 하나만 기억해서, 전날 응답이 새 날짜의 완료 상태를 덮어쓰면 다음 홈 진입에서 불필요한 요청이 나간다).
      if (!mounted.current || current.current !== key) return;
      if (final) settled.current = key;
      setResult({ key, activity });
    };
    request(cid, uid).then(
      (r) => done(r.status === 'suggested' ? r.activity : null, true),
      (e: unknown) => done(null, !isTransient(e)),
    );
  }, [uid, cid, key, request, visit]);

  return result?.key === key ? result.activity : null;
}
