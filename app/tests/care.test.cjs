// cd app && node --test tests/care.test.cjs
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync, readdirSync } = require('node:fs');
const { createRequire } = require('node:module');
const ts = require('typescript');
const { randomUUID } = require('node:crypto');

// Metro 없이 앱 코드를 실행한다. React Native 및 서버 경계만 대체한다.
function load(file, mocks = {}) {
  const path = require.resolve('../src/' + file + (file.startsWith('components/') ? '.tsx' : '.ts'));
  const js = ts.transpileModule(readFileSync(path, 'utf8'), {
    compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const result = {};
  new Function('exports', 'require', '__DEV__', js)(result, (id) => mocks[id] ?? createRequire(path)(id), false);
  return result;
}
const fixture = (name) => require('../src/mocks/care/' + name + '.json');
const { mockPlans, mockAction } = load('services/careMock');
const { activityKey, safeGuide } = load('services/careGuide');
const date = '2026-12-14';
const action = { action: 'done', entry_key: 'thinning' };
class ApiError extends Error {
  constructor(code, status) {
    super(code);
    this.code = code;
    this.status = status;
  }
}
const flush = () => new Promise((resolve) => setImmediate(resolve));

test('전체 Mock의 상태 키, 질문, 완료·미루기·복구·재전송', () => {
  const files = readdirSync(__dirname + '/../src/mocks/care');
  assert.equal(Object.keys(mockPlans).length, 12);
  for (const file of files) {
    const { plan, entry } = require('../src/mocks/care/' + file);
    if (entry) assert.ok(entry.entry_key);
    if (!plan) continue;
    assert.equal(plan.plan_date, date);
    assert.ok(plan.upcoming.length <= 2 && plan.status_lines.length <= 3);
    for (const row of plan.status_lines) if (row.can_undo || row.done_date) assert.ok(row.entry_key);
    if (plan.source === 'rules_fallback') assert.equal(plan.today.can_complete, false);
  }
  const a = mockPlans.user_a_thinning_due.plan,
    b = mockPlans.user_b_waiting.plan;
  assert.equal(a.days_grown, b.days_grown);
  assert.equal(a.today.task_type, 'thinning');
  assert.equal(b.today.task_type, 'observe');
  assert.equal(mockPlans.weekly_due.plan.today.state, 'due');
  assert.equal(mockPlans.weekly_overdue.plan.today.state, 'overdue');
  for (const [op, state] of Object.entries({ done: 'done', undo: 'canceled', snooze: 'snoozed' })) {
    const input = { ...action, action: op };
    assert.equal(mockAction(input, false).entry.state, state);
    assert.equal(mockAction(input, true).plan_error, 'CARE_PLAN_UNAVAILABLE');
  }
  for (const name of ['question_confirm_thinning', 'question_extension_height']) {
    const input = { action: 'answer', entry_key: mockPlans[name].plan.question.question_key, answer: 'yes' };
    assert.ok(!mockAction(input, false).plan.question);
    assert.equal(mockAction(input, true).entry.answer, 'yes');
  }
  assert.equal(fixture('action_replayed').replayed, true);
  assert.equal(fixture('action_replayed_after_undo').entry.state, 'canceled');
  assert.equal(mockAction({ ...action, entry_key: 'water_refill-' + date }, false).entry.log_type, 'water_refill');
});

test('가족 활동 13개 명세와 대체 가이드', () => {
  const cases = require('../../eval/care_scenarios.json').scenarios.filter((s) => s.expect.activity);
  assert.equal(cases.length, 13);
  for (const { id, input, expect: e } of cases) {
    const plan = { source: e.source ?? 'care_graph', today: e.today, situation: e.today.situation };
    const { activity_situation, care_basis } = e.activity;
    assert.equal(
      activityKey(input.current_step, undefined, plan, 'nutrient_day'),
      [input.current_step, activity_situation, '-', care_basis].join('.'),
      id,
    );
  }
  for (const code of ['leaf_growing', 'nutrient_day', 'thinning_check']) assert.equal(safeGuide(code), false);
  assert.equal(activityKey('leaf', date, undefined, 'leaf_growing'), 'leaf.leaf_growing.' + date + '.fallback');
});

test('NETWORK와 503 CARE_LOG_UNAVAILABLE만 1초·3초 후 동일 ID로 재시도', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const calls = [];
  let failure = new ApiError('NETWORK', 0);
  const request = async (method, path, body, uid) => {
    calls.push({ method, path, body, uid });
    throw failure;
  };
  const { careApi } = load('services/careApi', { expo: { uuid: { v4: randomUUID } }, './api': { ApiError, request } });
  const api = careApi('u', 'c');
  const send = () => api.act(action, new AbortController().signal);
  const done = assert.rejects(send(), /CARE_LOG_UNAVAILABLE/);
  await flush();
  failure = new ApiError('CARE_LOG_UNAVAILABLE', 503);
  for (const [ms, n] of [
    [999, 1],
    [1, 2],
    [2999, 2],
    [1, 3],
  ]) {
    t.mock.timers.tick(ms);
    await flush();
    assert.equal(calls.length, n);
  }
  await done;
  assert.deepEqual(calls[0], calls[2]);
  assert.ok(calls[0].body.request_id);
  for (const [code, { status }] of Object.entries(fixture('errors').care_actions)) {
    if (code === 'CARE_LOG_UNAVAILABLE') continue;
    failure = new ApiError(code, status);
    const n = calls.length;
    await assert.rejects(send(), new RegExp(code));
    assert.equal(calls.length, n + 1);
    assert.notEqual(calls[n].body.request_id, calls[0].body.request_id);
  }
});

test('구독·포커스·복귀, 중복 탭과 늦은 응답, plan_error 3초 재계산과 5초 되돌리기', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout', 'Date'], now: Date.parse(date + 'T11:00:00+09:00') });
  let view,
    snapshot,
    focus,
    resume,
    cleanup,
    removed = 0,
    plans = 0,
    writes = 0;
  const api = {
    plan: async () => {
      plans++;
      throw new ApiError('CARE_PLAN_UNAVAILABLE', 503);
    },
    act: async () => {
      writes++;
      return fixture('action_plan_error');
    },
  };
  const { useCarePlan } = load('hooks/useCarePlan', {
    react: {
      useState: (v) => [
        v,
        (x) => {
          view = x;
        },
      ],
      useRef: (current) => ({ current }),
      useCallback: (f) => f,
      useEffect: (f) => {
        cleanup = f();
      },
    },
    'expo-router': {
      useFocusEffect: (f) => {
        focus = f;
      },
    },
    'firebase/firestore': {
      doc: () => null,
      onSnapshot: (_, f) => {
        snapshot = (plan) => f({ data: () => plan && { ...plan, computed_at: { toDate: () => new Date(plan.computed_at) } } });
        return () => removed++;
      },
    },
    'react-native': {
      AppState: {
        addEventListener: (_, f) => {
          resume = f;
          return { remove: () => removed++ };
        },
      },
    },
    '@/services/api': { ApiError },
    '@/services/careApi': { careApi: () => api },
    '@/services/firebase': { getFirebaseDb: () => ({}) },
    '@/services/kst': { todayKst: () => date },
    './useUser': { useRefreshUser: () => async () => {} },
  });
  const care = useCarePlan('u', 'c', date);
  const a = mockPlans.user_a_thinning_due.plan;
  snapshot({ ...a, plan_date: '2026-12-13' });
  focus();
  await flush();
  assert.equal(plans, 1);
  assert.ok(view.ready && !view.plan);
  snapshot(a);
  focus();
  assert.equal(plans, 1);
  care.act(action);
  care.act(action);
  await flush();
  assert.equal(writes, 1);
  assert.equal(view.snack.undo, action.entry_key);
  snapshot({ ...a, computed_at: date + 'T10:00:00+09:00' });
  assert.equal(view.overlays[0].state, 'done');
  t.mock.timers.tick(2999);
  assert.equal(plans, 1);
  t.mock.timers.tick(1);
  await flush();
  assert.equal(plans, 2);
  t.mock.timers.tick(2000);
  assert.ok(!view.snack);
  resume('active');
  await flush();
  focus();
  await flush();
  assert.equal(plans, 4);
  snapshot({ ...fixture('action_done').plan, computed_at: date + 'T11:00:06+09:00' });
  snapshot(a);
  assert.equal(view.overlays.length, 0);
  assert.equal(view.plan.today.task_type, 'observe');
  cleanup();
  assert.equal(removed, 2);
  const previous = view;
  snapshot({ ...a, computed_at: date + 'T12:00:00+09:00' });
  assert.equal(view, previous);

  // 재배 없음·로그아웃은 구독과 API 호출을 시작하지 않는다.
  useCarePlan('u', '', date);
  useCarePlan('', 'c', date);
  assert.equal(plans, 4);
  const other = useCarePlan('other', 'c', date);
  snapshot(a);
  api.act = async () => {
    throw new ApiError('INVALID_ENTRY_KEY', 422);
  };
  other.act(action);
  await flush();
  assert.equal(plans, 5);
  assert.equal(view.pending, undefined);
  api.act = async () => {
    throw new ApiError('CULTIVATION_ENDED', 409);
  };
  other.act(action);
  await flush();
  assert.ok(view.ended && !view.plan && !view.pending);
  cleanup();
  assert.equal(removed, 4);
});

test('저장 후 계획 오류 4종과 상태 줄 키 보존', () => {
  const mocks = {
    'react-native': { StyleSheet: { create: (s) => s } },
    '@/config/theme': { colors: {}, fonts: {} },
    '@/services/kst': load('services/kst'),
  };
  const { statusLines } = load('components/CareStatusList', mocks);
  const plan = mockPlans.user_a_thinning_due.plan;
  for (const suffix of ['', '_undo', '_snooze', '_answer']) {
    const entry = fixture('action_plan_error' + suffix).entry;
    const rows = statusLines({ plan, today: date, overlays: [entry] });
    assert.equal(rows.length, 2);
    assert.deepEqual(rows[0], plan.status_lines[0]);
    if (!suffix) {
      assert.equal(rows[1].entry_key, 'thinning');
      assert.ok(rows[1].can_undo);
    } else if (suffix === '_undo') {
      assert.match(rows[1].text, /되돌렸어요/);
      assert.ok(!rows[1].can_undo);
    } else assert.deepEqual(rows, plan.status_lines);
  }
});

test('기록 질문은 오늘 계획 또는 기록 날짜의 안전한 질문', () => {
  const { pickRecordQuestion } = load('services/recordQuestion', {
    './careGuide': { safeGuide },
    '@/services/cultivation': { stepGuide: () => ({ question: '단계 질문' }) },
    '@/services/situation': { growthSituation: () => ({ code: 'nutrient_day', step: 'sprout' }), situationCopy: () => ({ question: '영양제' }) },
  });
  const args = { step: 'sprout', today: date, recordDate: date, childQuestion: '오늘 계획 질문', cultivation: {} };
  assert.equal(pickRecordQuestion(args), '오늘 계획 질문');
  assert.equal(pickRecordQuestion({ ...args, recordDate: '2026-12-13' }), '단계 질문');
  assert.equal(pickRecordQuestion({ ...args, childQuestion: undefined }), '단계 질문');
});
