import { useFocusEffect } from 'expo-router';
import { doc, onSnapshot } from 'firebase/firestore';
import { useCallback, useEffect, useRef, useState } from 'react';
import { AppState } from 'react-native';
import { ApiError } from '@/services/api';
import { careApi, careMock, type ActionInput } from '@/services/careApi';
import { getFirebaseDb } from '@/services/firebase';
import { createHomeRead } from '@/services/homeRead';
import { todayKst } from '@/services/kst';
import type { CareLogView, CarePlan, CarePlanDoc, CarePlanResponse } from '@/types/care';
import { useRefreshUser } from './useUser';

const plans = createHomeRead<CarePlanResponse>();

type ViewState = {
  key: string;
  plan?: CarePlan;
  ready?: boolean;
  recommendationReady?: boolean;
  ended?: boolean;
  pending?: ActionInput;
  overlays: CareLogView[];
  snack?: { text: string; undo?: string };
};

// FastAPI datetime과 Firestore는 마이크로초까지 저장한다. Date만 비교하면 같은 밀리초의 순서를 잃는다.
function planMicros(iso: string): number {
  const match = typeof iso === 'string' && /^(.*T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})$/.exec(iso);
  if (!match) return NaN;
  return Date.parse(match[1] + match[3]) * 1000 + Number((match[2] ?? '').padEnd(6, '0').slice(0, 6));
}

function fromDocument(data?: CarePlanDoc): CarePlan | undefined {
  const stamp = data?.computed_at;
  if (!data || data.schema_version !== 1 || !stamp || !Number.isInteger(stamp.seconds) || !Number.isInteger(stamp.nanoseconds)) return;
  const seconds = new Date(stamp.seconds * 1000);
  if (!Number.isFinite(seconds.getTime()) || stamp.nanoseconds < 0 || stamp.nanoseconds >= 1e9) return;
  const micros = String(Math.floor(stamp.nanoseconds / 1000)).padStart(6, '0');
  return { ...data, computed_at: seconds.toISOString().replace('.000Z', '.' + micros + 'Z') };
}

// S7은 홈에서 이미 수신한 API 결과와 plan_error를 공유한다. 홈 없이 열린 기록만 직접 구독한다.
type QuestionListener = (question?: string) => void;
const homeQuestions = new Map<string, (listener: QuestionListener) => () => void>();

export function watchRecordQuestion(uid: string, cid: string, today: string, receive: QuestionListener) {
  const subscribe = homeQuestions.get([uid, cid, today].join('/'));
  if (subscribe) return subscribe(receive);
  return watchPlan(uid, cid, (plan) => receive(plan?.plan_date === today ? plan.today.child_question : undefined));
}

function watchPlan(uid: string, cid: string, receive: (plan?: CarePlan) => void) {
  const db = careMock ? null : getFirebaseDb();
  if (!db) {
    receive();
    return;
  }
  return onSnapshot(
    doc(db, 'users', uid, 'cultivations', cid, 'care_plans', 'current'),
    (snapshot) => receive(fromDocument(snapshot.data() as CarePlanDoc | undefined)),
    () => receive(),
  );
}

export function useCarePlan(uid: string, cid: string, today: string, failPlan = false) {
  const key = [uid, cid, today, failPlan].join('/');
  const [state, set] = useState<ViewState>({ key, overlays: [] });
  if (state.key !== key) set({ key, overlays: [] });
  const focused = useRef(false);
  const refreshUser = useRefreshUser();
  const session = useRef<{ key: string; focus: () => void; act: (input: ActionInput) => void } | null>(null);
  useEffect(() => {
    if (!uid || !cid) return;
    const api = careApi(uid, cid, failPlan);
    const controller = new AbortController();
    const live = () => !controller.signal.aborted && !view.ended && (careMock || today === todayKst());
    let view: ViewState = { key, overlays: [] };
    const questionKey = [uid, cid, today].join('/');
    const listeners = new Set<QuestionListener>();
    const question = () => (view.overlays.length ? undefined : view.plan?.today.child_question);
    if (!careMock)
      homeQuestions.set(questionKey, (receive) => {
        listeners.add(receive);
        receive(question());
        return () => listeners.delete(receive);
      });
    function update(patch: Partial<ViewState>) {
      const previous = question();
      view = { ...view, ...patch };
      set(view);
      if (question() !== previous) listeners.forEach((receive) => receive(question()));
    }
    let received = false,
      loading = false,
      revision = 0;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let dismiss: ReturnType<typeof setTimeout> | undefined;
    const fallback = setTimeout(() => {
      if (live()) {
        // 3초가 지나면 관찰 안내만 연다. 조회 중 fallback 기준으로 추천을 생성하지 않는다.
        update({ ready: true });
        if (!received) {
          received = true;
          focus();
        }
      }
    }, 3000);
    function notify(text: string, undo?: string) {
      clearTimeout(dismiss);
      update({ snack: { text, undo } });
      dismiss = setTimeout(() => {
        if (live()) update({ snack: undefined });
      }, 5000);
    }
    function ended(e: unknown) {
      if (!(e instanceof ApiError && (e.code === 'CULTIVATION_ENDED' || e.code === 'CULTIVATION_NOT_FOUND'))) return false;
      update({ ended: true, plan: undefined, snack: undefined, pending: undefined });
      void refreshUser().catch(() => {});
      return true;
    }
    let pressedAt = 0;
    let queued = false;
    function accept(plan: CarePlan, action = false) {
      const time = planMicros(plan.computed_at);
      if (plan.plan_date !== today || plan.schema_version !== 1 || !Number.isFinite(time)) return;
      const previous = view.plan ? planMicros(view.plan.computed_at) : -Infinity;
      if (time < previous || (time === previous && !(action && careMock))) return;
      if (view.overlays.length && time <= pressedAt && !careMock) return;
      clearTimeout(fallback);
      clearTimeout(retry);
      retry = undefined;
      update({ plan, ready: true, recommendationReady: true, overlays: [] });
    }
    async function refresh(force = false) {
      if (!live()) return;
      if (loading || view.pending) {
        if (force) queued = true;
        return;
      }
      queued = false;
      loading = true;
      const start = revision;
      try {
        const { plan } = await (careMock ? api.plan() : plans.run(key, api.plan));
        if (live() && start === revision) accept(plan);
      } catch (e) {
        if (live() && start === revision) ended(e);
      } finally {
        loading = false;
        if (live()) update({ ready: true, recommendationReady: true });
        if (queued) void refresh(true);
      }
    }
    function focus() {
      // 기록에서 돌아올 때 이전 탭 스택도 살아 있다. 구독은 유지하되 자동 조회는 보이는 홈만 한다.
      if (!focused.current) return;
      if (!view.plan || (view.overlays.length && !retry)) void refresh();
    }
    async function act(input: ActionInput) {
      if (!live() || view.pending || view.plan?.source !== 'care_graph') return;
      revision++;
      plans.invalidate(key);
      const at = Date.now() * 1000;
      const before = view.plan;
      update({ pending: input, snack: undefined });
      try {
        const { plan, entry } = await api.act(input, controller.signal);
        if (!live()) return;
        if (plan) {
          accept(plan, true);
          queued = !!view.overlays.length;
        } else if (view.plan === before || planMicros(view.plan.computed_at) <= at || careMock) {
          queued = false;
          pressedAt = at;
          update({ overlays: [...view.overlays.filter((e) => e.entry_key !== entry.entry_key), entry] });
          clearTimeout(retry);
          retry = setTimeout(() => {
            retry = undefined;
            void refresh(true);
          }, 3000);
        }
        if (entry.entry_type === 'answer') notify('답을 저장했어요');
        else if (entry.state === 'done') notify('기록했어요', entry.entry_key);
        else notify(entry.state === 'snoozed' ? '내일 다시 알려 드릴게요' : '되돌렸어요');
      } catch (e) {
        if (!live() || ended(e)) return;
        update({ pending: undefined });
        if (e instanceof ApiError && e.code === 'INVALID_ENTRY_KEY') void refresh(true);
        notify('저장하지 못했어요. 잠시 뒤 다시 눌러 주세요');
      } finally {
        if (live()) update({ pending: undefined });
        if (queued) void refresh(true);
      }
    }
    session.current = {
      key,
      focus: () => {
        if (received) focus();
      },
      act,
    };
    const unsubscribe = watchPlan(uid, cid, (plan) => {
      if (!live()) return;
      if (plan) accept(plan);
      if (!received) {
        received = true;
        focus();
      }
    });
    const sub = AppState.addEventListener('change', (s) => {
      if (s === 'active' && received) focus();
    });
    return () => {
      controller.abort();
      if (!careMock) homeQuestions.delete(questionKey);
      listeners.clear();
      session.current = null;
      unsubscribe?.();
      sub.remove();
      clearTimeout(fallback);
      clearTimeout(retry);
      clearTimeout(dismiss);
    };
  }, [uid, cid, key, today, failPlan, refreshUser]);
  useFocusEffect(
    useCallback(() => {
      focused.current = true;
      session.current?.focus();
      return () => {
        focused.current = false;
      };
    }, []),
  );
  const current: ViewState = state.key === key ? state : { key, overlays: [] };
  return {
    ...current,
    uid,
    cid,
    today,
    act: (input: ActionInput) => {
      if (session.current?.key === key) session.current.act(input);
    },
  };
}
export type CareView = ReturnType<typeof useCarePlan>;
