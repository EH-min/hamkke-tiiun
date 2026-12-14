import { useFocusEffect } from 'expo-router';
import { doc, onSnapshot } from 'firebase/firestore';
import { useCallback, useEffect, useRef, useState } from 'react';
import { AppState } from 'react-native';
import { ApiError } from '@/services/api';
import { careApi, careMock, type ActionInput } from '@/services/careApi';
import { getFirebaseDb } from '@/services/firebase';
import { todayKst } from '@/services/kst';
import type { CareLogView, CarePlan, CarePlanDoc } from '@/types/care';
import { useRefreshUser } from './useUser';

type ViewState = {
  key: string;
  plan?: CarePlan;
  ready?: boolean;
  ended?: boolean;
  pending?: ActionInput;
  overlays: CareLogView[];
  snack?: { text: string; undo?: string };
};

export function watchPlan(uid: string, cid: string, receive: (plan?: CarePlan) => void) {
  const db = careMock ? null : getFirebaseDb();
  if (!db) {
    receive();
    return;
  }
  return onSnapshot(
    doc(db, 'users', uid, 'cultivations', cid, 'care_plans', 'current'),
    (snapshot) => {
      const data = snapshot.data() as CarePlanDoc | undefined;
      receive(data?.computed_at ? { ...data, computed_at: data.computed_at.toDate().toISOString() } : undefined);
    },
    () => receive(),
  );
}

export function useCarePlan(uid: string, cid: string, today: string, failPlan = false) {
  const key = [uid, cid, today, failPlan].join('/');
  const [state, set] = useState<ViewState>({ key, overlays: [] });
  if (state.key !== key) set({ key, overlays: [] });
  const refreshUser = useRefreshUser();
  const session = useRef<{ key: string; focus: () => void; act: (input: ActionInput) => void } | null>(null);
  useEffect(() => {
    if (!uid || !cid) return;
    const api = careApi(uid, cid, failPlan);
    const controller = new AbortController();
    const live = () => !controller.signal.aborted && !view.ended && (careMock || today === todayKst());
    let view: ViewState = { key, overlays: [] };
    function update(patch: Partial<ViewState>) {
      view = { ...view, ...patch };
      set(view);
    }
    let received = false,
      loading = false,
      revision = 0;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let dismiss: ReturnType<typeof setTimeout> | undefined;
    const fallback = setTimeout(() => {
      if (live()) {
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
      const time = Date.parse(plan.computed_at);
      if (plan.plan_date !== today || !Number.isFinite(time)) return;
      if (view.plan && (time < Date.parse(view.plan.computed_at) || (!action && time === Date.parse(view.plan.computed_at)))) return;
      if (view.overlays.length && time <= pressedAt && !careMock) return;
      clearTimeout(fallback);
      clearTimeout(retry);
      retry = undefined;
      update({ plan, ready: true, overlays: [] });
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
        const { plan } = await api.plan();
        if (live() && start === revision) accept(plan);
      } catch (e) {
        if (live() && start === revision) ended(e);
      } finally {
        loading = false;
        if (live()) update({ ready: true });
        if (queued) void refresh(true);
      }
    }
    function focus() {
      if (!view.plan || (view.overlays.length && !retry)) void refresh();
    }
    async function act(input: ActionInput) {
      if (!live() || view.pending || view.plan?.source !== 'care_graph') return;
      revision++;
      const at = Date.now();
      update({ pending: input, snack: undefined });
      try {
        const { plan, entry } = await api.act(input, controller.signal);
        if (!live()) return;
        if (plan) {
          accept(plan, true);
          queued = !!view.overlays.length;
        } else if (!view.plan || Date.parse(view.plan.computed_at) <= at || careMock) {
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
      if (s === 'active' && view.overlays.length) focus();
    });
    return () => {
      controller.abort();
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
      session.current?.focus();
    }, []),
  );
  const current: ViewState = state.key === key ? state : { key, overlays: [] };
  return {
    ...current,
    today,
    act: (input: ActionInput) => {
      if (session.current?.key === key) session.current.act(input);
    },
  };
}
export type CareView = ReturnType<typeof useCarePlan>;
