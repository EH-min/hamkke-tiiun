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
const homeRead = load('services/homeRead', { './firebase': { getFirebaseAuth: () => null } });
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
  const { useCarePlan, watchRecordQuestion } = load('hooks/useCarePlan', {
    '@/services/homeRead': homeRead,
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
        f();
      },
    },
    'firebase/firestore': {
      doc: () => null,
      onSnapshot: (_, f) => {
        snapshot = (plan) =>
          f({
            data: () =>
              plan && { ...plan, computed_at: { seconds: Math.floor(Date.parse(plan.computed_at) / 1000), nanoseconds: plan.nanos ?? 0 } },
          });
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
  let question;
  const stop = watchRecordQuestion('u', 'c', date, (q) => {
    question = q;
  });
  assert.equal(question, a.today.child_question);
  focus();
  assert.equal(plans, 1);
  care.act(action);
  care.act(action);
  await flush();
  assert.equal(writes, 1);
  assert.equal(question, undefined);
  assert.equal(view.snack.undo, action.entry_key);
  snapshot({ ...a, computed_at: date + 'T10:00:00+09:00' });
  assert.equal(view.overlays[0].state, 'done');
  t.mock.timers.tick(2999);
  assert.equal(plans, 1);
  t.mock.timers.tick(1);
  await flush();
  assert.equal(plans, 2);
  assert.equal(writes, 1);
  const saved = { ...view, today: date };
  assert.equal(taskHeading(saved), '✓ 기록했어요');
  assert.equal(records.historySummary(saved).text, '오늘 솎아주기를 기록했어요');
  assert.equal(records.historyRows(saved).find((r) => r.type === 'thinning').undo, action.entry_key);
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
  assert.equal(writes, 1);
  const recovered = { ...view, today: date };
  assert.equal(taskHeading(recovered), view.plan.today.headline);
  assert.deepEqual(records.historySummary(recovered), records.historySummary(saved));
  assert.deepEqual(records.historyRows(recovered), records.historyRows(saved));
  assert.equal(view.plan.today.task_type, 'observe');
  assert.equal(question, view.plan.today.child_question);
  stop();
  // Firestore → ISO → FastAPI 응답. 같은 밀리초에 1μs 차이로 도착한 이전 계획도 무시한다.
  const sameSecond = date + 'T11:00:07+09:00';
  snapshot({ ...a, computed_at: sameSecond, nanos: 123456000 });
  assert.equal(view.plan.computed_at, date + 'T02:00:07.123456Z');
  api.act = async () => ({ ...fixture('action_done'), plan: { ...fixture('action_done').plan, computed_at: date + 'T11:00:07.123457+09:00' } });
  care.act(action);
  await flush();
  snapshot({ ...a, computed_at: sameSecond, nanos: 123456000 });
  assert.equal(view.plan.today.task_type, 'observe');
  snapshot({ ...a, computed_at: sameSecond, nanos: 123458000 });
  assert.equal(view.plan.today.task_type, 'thinning');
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
  snapshot(undefined);
  await flush();
  assert.equal(plans, 5);
  api.plan = async () => {
    plans++;
    return { plan: a };
  };
  resume('active');
  await flush();
  assert.equal(view.plan.today.task_key, a.today.task_key);
  snapshot(a);
  api.act = async () => {
    throw new ApiError('INVALID_ENTRY_KEY', 422);
  };
  other.act(action);
  await flush();
  assert.equal(plans, 7);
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
  const { statusLines } = load('services/careRecords', { './kst': load('services/kst') });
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

test('운영 모드 요청 경로·본문·ID 토큰과 토큰 갱신 중 계정 전환', async (t) => {
  const original = { ...process.env };
  t.after(() => {
    for (const k of ['EXPO_PUBLIC_API_BASE_URL', 'EXPO_PUBLIC_CARE_MOCK']) {
      if (original[k] === undefined) delete process.env[k];
      else process.env[k] = original[k];
    }
  });
  process.env.EXPO_PUBLIC_API_BASE_URL = 'https://integration.invalid/';
  process.env.EXPO_PUBLIC_CARE_MOCK = 'true';
  const user = { uid: 'u', getIdToken: async () => 'test-only' };
  const auth = { currentUser: user };
  const api = load('services/api', { './firebase': { getFirebaseAuth: () => auth } });
  const { careApi, careMock } = load('services/careApi', { expo: { uuid: { v4: randomUUID } }, './api': api });
  assert.equal(careMock, false);
  const requests = [];
  const fetch = t.mock.method(globalThis, 'fetch', async (url, init) => {
    assert.equal(init.method, 'POST');
    assert.equal(init.headers.Authorization, 'Bearer test-only');
    requests.push([url, init.body]);
    return Response.json(mockPlans.user_a_thinning_due);
  });
  const client = careApi('u', 'c');
  await client.plan();
  await client.act({ ...action, performed_date: undefined }, new AbortController().signal);
  await api.recommendActivity('c', 'u');
  const base = 'https://integration.invalid/cultivations/c/';
  assert.deepEqual(requests[0], [base + 'care-plan', '{}']);
  assert.equal(requests[1][0], base + 'care-actions');
  const body = JSON.parse(requests[1][1]);
  assert.deepEqual(body, { ...action, request_id: body.request_id });
  assert.match(body.request_id, /^[A-Za-z0-9_-]{8,64}$/);
  assert.deepEqual(requests[2], [base + 'activity-recommendations', undefined]);
  for (const [status, code] of [
    [401, 'INVALID_TOKEN'],
    [403, 'ACCOUNT_DELETION_PENDING'],
    [503, 'ACCOUNT_STATE_UNAVAILABLE'],
  ]) {
    fetch.mock.mockImplementation(async () => Response.json({ error: { code, message: 'test' } }, { status }));
    await assert.rejects(client.act(action, new AbortController().signal), { status, code });
  }
  const count = fetch.mock.callCount();
  const pending = client.plan();
  auth.currentUser = { uid: 'other' };
  await assert.rejects(pending, { code: 'ACCOUNT_CHANGED' });
  auth.currentUser = null;
  await assert.rejects(client.plan(), { code: 'UNAUTHENTICATED' });
  assert.equal(fetch.mock.callCount(), count);
});

function activityHarness(request) {
  let slots, focused, cursor;
  const react = {
    useState(initial) {
      const i = cursor++;
      slots[i] ??= initial;
      return [
        slots[i],
        (v) => {
          slots[i] = v;
        },
      ];
    },
    useRef(current) {
      const i = cursor++;
      return (slots[i] ??= { current });
    },
    useCallback: (f) => f,
    useEffect(fn, deps) {
      const i = cursor++,
        prev = slots[i];
      if (prev && deps.every((d, j) => Object.is(d, prev.deps[j]))) return;
      prev?.cleanup?.();
      slots[i] = { deps, cleanup: fn() };
    },
  };
  const { useActivityRecommendation } = load('hooks/useActivityRecommendation', {
    react,
    'expo-router': { useIsFocused: () => focused },
    '@/services/homeRead': homeRead,
    '@/services/api': { ApiError },
  });
  return function mount() {
    const instance = [];
    return {
      render(key, visible = true, uid = 'uid', cid = 'cid', day = date) {
        slots = instance;
        focused = visible;
        cursor = 0;
        return useActivityRecommendation(uid, cid, day, key, request);
      },
      unmount() {
        instance.forEach((slot) => slot?.cleanup?.());
      },
    };
  };
}

test('가족 활동의 늦은 응답은 plan_error와 되돌리기 뒤에 노출하지 않는다', async () => {
  const calls = [];
  const ask = () => new Promise((resolve) => calls.push((title) => resolve({ status: 'suggested', activity: { title } })));
  const { render } = activityHarness(ask)();
  const a = 'sprout.thinning_check.-.thinning',
    b = 'sprout.none.-.observe';
  render(a);
  render(a);
  assert.equal(calls.length, 1);
  render(b);
  render(a);
  calls[0]('old');
  calls[1]('other');
  await flush();
  assert.equal(render(a), null);
  calls[2]('current');
  await flush();
  assert.equal(render(a).title, 'current');
  assert.equal(render(''), null);
  assert.equal(render(b), null);
  assert.equal(calls.length, 4);
  calls[3]('observe');
  await flush();
  assert.equal(render(b).title, 'observe');
  assert.equal(calls.length, 4);
});

test('삭제 대기 중인 최근 기록을 건너뛰고 구버전 기록을 포함해 세 건만 노출', () => {
  let receive, cleanup, view;
  const counts = [],
    closed = [];
  const { useRecentRecords } = load('hooks/useRecentRecords', {
    react: {
      useState: () => [
        null,
        (v) => {
          view = v;
        },
      ],
      useEffect: (f) => {
        cleanup = f();
      },
    },
    '@/services/firebase': { getFirebaseDb: () => ({}) },
    'firebase/firestore': {
      collection: () => ({}),
      where: () => null,
      orderBy: () => null,
      limit: (n) => n,
      query: (...args) => args.at(-1),
      onSnapshot: (n, fn) => {
        counts.push(n);
        receive = fn;
        return () => closed.push(n);
      },
    },
  });
  useRecentRecords('u', 'c');
  const docs = Array.from({ length: 6 }, (_, i) => ({ id: String(i), data: () => (i < 2 ? { delete_pending: true } : { record_date: date }) }));
  receive({ size: 3, docs: docs.slice(0, 3) });
  assert.deepEqual(counts, [3, 6]);
  receive({ size: 6, docs });
  assert.deepEqual(
    view.items.map((item) => item.id),
    ['2', '3', '4'],
  );
  cleanup();
  assert.deepEqual(closed, counts);
});

test('복구 후 완료와 즉시 되돌리기는 회차 키를 유지하고 별도 요청 ID를 쓴다', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const calls = [];
  const request = async (_, path, body) => {
    calls.push(body);
    if (calls.length === 1) throw new ApiError('NETWORK', 0);
    return { entry: { entry_key: body.entry_key }, changed: true, replayed: false, plan_error: 'CARE_PLAN_UNAVAILABLE' };
  };
  const { careApi } = load('services/careApi', { expo: { uuid: { v4: randomUUID } }, './api': { ApiError, request } });
  const client = careApi('u', 'c');
  const { signal } = new AbortController();
  const pending = client.act({ action: 'done', entry_key: 'weekly_care-2026-12-04', performed_date: '2026-12-11' }, signal);
  await flush();
  t.mock.timers.tick(1000);
  const { entry } = await pending;
  await client.act({ action: 'undo', entry_key: entry.entry_key }, signal);
  t.mock.timers.tick(60000);
  assert.equal(calls.length, 3);
  assert.equal(calls[0].request_id, calls[1].request_id);
  assert.notEqual(calls[1].request_id, calls[2].request_id);
  assert.equal(calls[2].entry_key, 'weekly_care-2026-12-04');
});

test('활동 조회: 동시에 열린 홈·재마운트·가려진 홈의 저장 이벤트와 날짜 전환', async () => {
  const calls = [];
  const mount = activityHarness(() => new Promise((resolve, reject) => calls.push({ resolve, reject })));
  const old = mount(), active = mount();
  const a = 'wait.waiting.-.observe';
  const b = 'sprout.waiting.2026-12-14.observe';
  const respond = (n, title) => calls[n].resolve({ status: 'suggested', activity: { title } });
  old.render(a);
  active.render(a);
  active.unmount();
  const next = mount();
  next.render(a);
  assert.equal(calls.length, 1);
  respond(0, '첫 추천');
  await flush();
  assert.equal(next.render(a).title, '첫 추천');
  old.render(a, false);
  old.render('wait.waiting.2026-12-14.observe', false);
  old.render(b, false);
  next.render(b, false);
  assert.equal(calls.length, 1);
  next.render(b);
  next.render(b);
  assert.equal(calls.length, 2);
  respond(1, '새싹');
  await flush();
  assert.equal(next.render(b).title, '새싹');
  next.render(b, false);
  next.render(b);
  assert.equal(calls.length, 2);
  const tomorrow = () => next.render(b, true, 'uid', 'cid', '2026-12-15');
  assert.equal(tomorrow(), null);
  assert.equal(calls.length, 3);
  calls[2].reject(new ApiError('NETWORK', 0));
  await flush();
  assert.equal(tomorrow(), null);
  assert.equal(calls.length, 3);
  next.render(b, false, 'uid', 'cid', '2026-12-15');
  tomorrow();
  assert.equal(calls.length, 4);
  respond(3, '재시도');
  await flush();
  assert.equal(tomorrow().title, '재시도');
});

test('활동 조회: 로그아웃·계정·재배 전환 중 도착한 이전 응답과 완료된 A → B → A', async () => {
  const calls = [];
  const { render } = activityHarness(() => new Promise((resolve) => calls.push((title) => resolve({ status: 'suggested', activity: { title } }))))();
  render('A');
  render('', true, '', '');
  render('A', true, 'other');
  render('A', true, 'other', 'other-kit');
  render('A');
  assert.equal(calls.length, 4);
  calls[3]('현재');
  calls[2]('다른 재배');
  calls[1]('다른 사용자');
  calls[0]('로그아웃 전');
  await flush();
  assert.equal(render('A').title, '현재');
  render('B');
  assert.equal(render('A'), null);
  assert.equal(calls.length, 6);
  calls[4]('늦은 B');
  calls[5]('다시 A');
  await flush();
  assert.equal(render('A').title, '다시 A');
});

test('홈 조회: 세션 교체, 쓰기 이후 무효화, 이전 Promise 정리와 실패 후 재시도', async () => {
  const auth = { currentUser: { uid: 'u' } };
  const reads = load('services/homeRead', { './firebase': { getFirebaseAuth: () => auth } }).createHomeRead();
  const key = 'u/c/' + date;
  const calls = [];
  const run = () => reads.run(key, () => new Promise((resolve, reject) => calls.push({ resolve, reject })));
  const first = run();
  assert.equal(first, run());
  auth.currentUser = { uid: 'u' };
  const second = run();
  reads.invalidate(key);
  const third = run();
  calls[0].resolve(1);
  calls[1].resolve(2);
  await Promise.all([first, second]);
  assert.equal(run(), third);
  calls[2].reject(new Error('network'));
  await assert.rejects(third);
  const retry = run();
  calls[3].resolve(4);
  assert.equal(await retry, 4);
  const fresh = run();
  calls[4].resolve(5);
  assert.equal(await fresh, 5);
  assert.equal(calls.length, 5);
});

test('로컬 HTTP: 자정에 남은 두 홈, 포커스·앱 복귀, 저장 후 구독 갱신', async (t) => {
  const tomorrow = '2026-12-15';
  const counts = { plan: 0, activity: 0 };
  const server = require('node:http').createServer((req, res) => {
    const plan = req.url.endsWith('/care-plan');
    counts[plan ? 'plan' : 'activity']++;
    res.setHeader('Content-Type', 'application/json');
    res.end(JSON.stringify(plan ? { plan: { ...mockPlans.weekly_due.plan, plan_date: tomorrow } } : { status: 'suggested', activity: { title: '추천' } }));
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  t.after(() => server.close());
  const prev = process.env.EXPO_PUBLIC_API_BASE_URL;
  process.env.EXPO_PUBLIC_API_BASE_URL = 'http://127.0.0.1:' + server.address().port;
  const auth = { currentUser: { uid: 'uid', getIdToken: async () => 'local-only' } };
  const firebase = { getFirebaseAuth: () => auth, getFirebaseDb: () => null };
  const api = load('services/api', { './firebase': firebase });
  if (prev === undefined) delete process.env.EXPO_PUBLIC_API_BASE_URL;
  else process.env.EXPO_PUBLIC_API_BASE_URL = prev;
  const requests = [];
  const track = (promise) => {
    requests.push(promise);
    return promise;
  };
  const service = load('services/careApi', {
    expo: { uuid: { v4: randomUUID } },
    './api': { ...api, request: (...args) => track(api.request(...args)) },
  });

  let home;
  const { useCarePlan } = load('hooks/useCarePlan', {
    react: {
      useState: (initial) => [initial, () => {}],
      useRef: (current) => ({ current }),
      useCallback: (fn) => fn,
      useEffect: (fn) => { home.cleanup = fn(); },
    },
    'expo-router': { useFocusEffect: (fn) => { home.focus = fn; } },
    'react-native': { AppState: { addEventListener: (_, fn) => { home.resume = fn; return { remove() {} }; } } },
    'firebase/firestore': {},
    '@/services/api': api,
    '@/services/careApi': service,
    '@/services/homeRead': homeRead,
    '@/services/firebase': firebase,
    '@/services/kst': { todayKst: () => tomorrow },
    './useUser': { useRefreshUser: () => async () => {} },
  });
  const mount = activityHarness((...args) => track(api.recommendActivity(...args)));
  const hidden = mount(), visible = mount();
  for (home of [hidden, visible]) {
    useCarePlan('uid', 'cid', tomorrow);
    t.after(home.cleanup);
  }
  visible.focus();
  hidden.resume('active');
  visible.resume('active');
  await Promise.all(requests);
  const update = async (key) => {
    hidden.render(key, false, 'uid', 'cid', tomorrow);
    visible.render(key, true, 'uid', 'cid', tomorrow);
    await Promise.all(requests);
    await flush();
    visible.render(key, true, 'uid', 'cid', tomorrow);
  };
  await update('wait.nutrient_day.-.weekly_care-2026-12-15');
  const midnight = { ...counts };
  await update('sprout.nutrient_day.2026-12-14.weekly_care-2026-12-15');
  await update('sprout.nutrient_day.2026-12-14.weekly_care-2026-12-15');
  assert.deepEqual({ midnight, afterSave: counts }, { midnight: { plan: 1, activity: 1 }, afterSave: { plan: 1, activity: 2 } });
});

test('포커스된 홈의 서로 다른 관리 기준은 합치지 않고 같은 기준의 연속 구독만 건너뛴다', async () => {
  const replies = [];
  const { render } = activityHarness(() => new Promise((resolve) => replies.push((title) => resolve({ status: 'suggested', activity: { title } }))))();
  const first = 'wait.waiting.-.observe';
  const saved = 'wait.waiting.2026-12-14.observe';
  const latest = 'sprout.thinning_check.2026-12-14.thinning';
  for (const key of [first, saved, saved, latest, latest]) render(key);
  assert.equal(replies.length, 3);
  replies[2]('현재 관리');
  await flush();
  replies[0]('저장 전');
  replies[1]('단계 갱신 전');
  await flush();
  assert.equal(render(latest).title, '현재 관리');
  assert.equal(replies.length, 3);
});

for (const [label, delay, initial, retry] of [
  ['500ms', 500, 'empty'],
  ['3초 경계', 3000, 'empty'],
  ['5초 지연', 5000, 'empty'],
  ['Firestore 최초 응답 지연', 5000, 'late'],
  ['자정 직후 어제 캐시', 5000, 'yesterday'],
  ['일시 실패 후 복귀', 500, 'empty', true],
  ['조회 중 앱 복귀', 5000, 'resume'],
  ['오늘 캐시', 500, 'today'],
]) {
  test('계획과 추천 순서: ' + label, async (t) => {
    t.mock.timers.enable({ apis: ['setTimeout', 'Date'], now: Date.parse(date + 'T00:00:01+09:00') });
    const events = [];
    const plan = mockPlans.weekly_due.plan;
    const expected = activityKey('wait', undefined, plan, null);
    const fallback = activityKey('wait', undefined, undefined, 'waiting');
    let view, cleanup, snapshot, resume, key, failed = false;
    const home = activityHarness(async () => {
      events.push(key);
      return { status: 'not_due' };
    })();
    const api = {
      async plan() {
        events.push('plan');
        await new Promise((resolve) => setTimeout(resolve, delay));
        if (retry && !failed) {
          failed = true;
          events.push('503');
          throw new ApiError('CARE_PLAN_UNAVAILABLE', 503);
        }
        events.push('200');
        return { plan };
      },
    };
    const { useCarePlan } = load('hooks/useCarePlan', {
      react: {
        useRef: (current) => ({ current }),
        useCallback: (f) => f,
        useEffect: (f) => { cleanup = f(); },
        useState: (v) => [v, (next) => {
          view = next;
          key = view.ready && view.recommendationReady ? activityKey('wait', undefined, view.plan, 'waiting') : '';
          home.render(key);
        }],
      },
      'expo-router': { useFocusEffect: (f) => f() },
      'react-native': { AppState: { addEventListener: (_, f) => { resume = f; return { remove() {} }; } } },
      'firebase/firestore': {
        doc: () => null,
        onSnapshot: (_, f) => {
          snapshot = (day) => f({ data: () => day && { ...plan, plan_date: day, computed_at: { seconds: Date.now() / 1000, nanoseconds: 0 } } });
          return () => {};
        },
      },
      '@/services/api': { ApiError },
      '@/services/homeRead': homeRead,
      '@/services/careApi': { careApi: () => api },
      '@/services/firebase': { getFirebaseDb: () => ({}) },
      '@/services/kst': { todayKst: () => date },
      './useUser': { useRefreshUser: () => async () => {} },
    });
    useCarePlan('uid', 'cid', date);
    t.after(() => { cleanup(); home.unmount(); });
    if (initial !== 'late') snapshot(initial === 'today' ? date : initial === 'yesterday' ? '2026-12-13' : undefined);
    const advance = async (ms) => { t.mock.timers.tick(ms); await flush(); };
    await advance(Math.min(delay, 3000));
    if (delay > 3000) {
      assert.ok(view.ready);
      assert.ok(!view.recommendationReady);
      if (initial === 'late') snapshot();
      if (initial === 'resume') resume('active');
      await advance(initial === 'late' ? delay : delay - 3000);
    }
    if (retry) {
      resume('active');
      await advance(delay);
    }
    await advance(5000);
    assert.deepEqual(events, initial === 'today' ? [expected] : retry ? ['plan', '503', fallback, 'plan', '200', expected] : ['plan', '200', expected]);
  });
}

// 홈 관리 영역 B안 (02-ux.md S4 2026-12-15)
const records = load('services/careRecords', { './kst': load('services/kst') });
const view = (plan, overlays = []) => ({ plan, overlays, today: date });
const WATER = 'water_refill-' + date;

test('상태 줄이 이미 3개면 서버가 물 줄을 보내지 않아도 오늘 물 문서로 완료·취소를 보인다', () => {
  const plan = mockPlans.extension_pole_due.plan;
  assert.equal(plan.status_lines.length, 3); // 실제 서버도 최대 3개(care_graph._status_lines)
  assert.ok(!plan.status_lines.some((l) => l.log_type === 'water_refill'));
  const care = view(plan);
  assert.equal(records.waterState(care, { status: 'loading' }).status, 'loading');
  assert.equal(records.waterState(care, { status: 'failed' }).status, 'failed');
  assert.equal(records.waterState(care, { status: 'ready' }).status, 'none'); // 문서 없음 ≠ 실패
  const done = records.waterState(care, { status: 'ready', state: 'done' });
  assert.deepEqual([done.status, done.key], ['done', WATER]);
  assert.equal(records.waterState(care, { status: 'ready', state: 'canceled' }).status, 'none');
  // 방금 누른 결과(덮개)가 늦게 온 문서보다 먼저
  const canceled = { entry_key: WATER, entry_type: 'task', log_type: 'water_refill', state: 'canceled', source: 'user' };
  assert.equal(records.waterState(view(plan, [canceled]), { status: 'ready', state: 'done' }).status, 'none');
  // 시트 행에는 물 줄을 따로 만들지 않는다(물 보충 행 하나만)
  const rows = records.historyRows(care);
  assert.deepEqual(rows.map((r) => r.type), ['weekly_care', 'thinning', 'extension_pole']);
  // 물을 채운 직후(덮개)에도 3개 줄 중 하나가 밀려나지 않는다
  const water = { ...canceled, state: 'done' };
  assert.deepEqual(records.historyRows(view(plan, [water])).map((r) => r.type), ['weekly_care', 'thinning', 'extension_pole']);
  assert.equal(records.waterState(view(plan, [water]), { status: 'loading' }).status, 'done');
});

test('상태 줄에 오늘 물 줄이 있으면 문서 없이도 완료, 지난 물 줄은 마지막 기록', () => {
  const line = { log_type: 'water_refill', text: '물 보충 · 12월 14일', done_date: date, entry_key: WATER, can_undo: true };
  const plan = { ...mockPlans.user_b_waiting.plan, status_lines: [...mockPlans.user_b_waiting.plan.status_lines, line] };
  assert.equal(records.waterState(view(plan)).status, 'done'); // 홈 요약
  assert.ok(!records.historyRows(view(plan)).some((r) => r.type === 'water_refill'));
  const old = { ...line, done_date: '2026-12-12', entry_key: 'water_refill-2026-12-12', can_undo: false };
  const past = records.waterState(view({ ...plan, status_lines: [old] }), { status: 'ready' });
  assert.deepEqual([past.status, past.last], ['none', '2026-12-12']);
  assert.match(records.historySummary(view(plan)).text, /오늘 물 보충을 기록했어요/);
});

test('다음 관리 일정: when_text, 오늘, 지난 날짜는 지남', () => {
  assert.deepEqual(records.scheduleLabel({ task_key: 'thinning', when_text: '새싹이 나오면' }, date), { text: '새싹이 나오면', past: false });
  assert.deepEqual(records.scheduleLabel({ task_key: 'a', due_date: date }, date), { text: '오늘', past: false });
  assert.deepEqual(records.scheduleLabel({ task_key: 'a', due_date: '2026-12-11' }, date), { text: '12월 11일 지남', past: true });
  assert.deepEqual(records.scheduleLabel({ task_key: 'a', due_date: '2026-12-20' }, date), { text: '12월 20일', past: false });
});

test('관리 기록 시트: 미룬 관리는 upcoming task_key로 취소, 기록 없음은 미완료로 쓰지 않음', () => {
  const snoozed = records.historyRows(view(fixture('action_snooze').plan));
  const thinning = snoozed.find((r) => r.type === 'thinning');
  assert.deepEqual([thinning.undo, thinning.text], ['thinning', '12월 15일로 미뤘어요']);
  assert.match(records.historySummary(view(fixture('action_snooze').plan)).text, /솎아주기를 미뤘어요/);
  const due = records.historyRows(view(mockPlans.user_a_thinning_due.plan));
  assert.equal(due[1].text, '아직 기록이 없어요 · 오늘 할 차례예요');
  for (const name of Object.keys(mockPlans))
    for (const r of records.historyRows(view(mockPlans[name].plan))) assert.doesNotMatch(r.text, /미완료|설치 전|안 했/);
  const after = records.historyRows(view(mockPlans.user_a_after_done.plan));
  assert.deepEqual(after.map((r) => [r.text, r.undo]), [['12월 13일 완료', undefined], ['오늘 완료', 'thinning']]);
  assert.equal(records.historySummary(view(mockPlans.user_a_after_done.plan)).text, '오늘 솎아주기를 기록했어요');
  assert.equal(records.historySummary(view(mockPlans.harvest_check.plan)).text, '최근 물탱크 청소·영양제 · 12월 11일 완료');
});

test('오늘 물 문서 구독: 시트가 열렸을 때 그 문서 하나만, 캐시·지연은 최신으로 보지 않고, 닫거나 키가 바뀌면 이전 값을 버린다', () => {
  // 렌더마다 useState 칸을 순서대로 돌려주는 작은 훅 실행기
  const slots = [];
  let slot = 0;
  let effect;
  const render = (...args) => {
    slot = 0;
    return useWaterLog(...args);
  };
  const timers = [];
  const saved = [globalThis.setTimeout, globalThis.clearTimeout];
  globalThis.setTimeout = (f) => timers.push(f) - 1;
  globalThis.clearTimeout = (id) => (timers[id] = null);
  const paths = [];
  const unsub = [];
  const listeners = [];
  const { useWaterLog } = load('hooks/useWaterLog', {
    react: {
      useState: (v) => {
        const k = slot++;
        if (!(k in slots)) slots[k] = v;
        return [slots[k], (x) => (slots[k] = typeof x === 'function' ? x(slots[k]) : x)];
      },
      useEffect: (f) => (effect = f),
    },
    'firebase/firestore': {
      doc: (_db, ...path) => path.join('/'),
      onSnapshot: (path, options, next, fail) => {
        assert.deepEqual(options, { includeMetadataChanges: true });
        paths.push(path);
        listeners.push({ next, fail });
        return () => unsub.push(path);
      },
    },
    '@/services/careApi': { careMock: false },
    '@/services/firebase': { isFirebaseConfigured: true, getFirebaseDb: () => ({}) },
  });
  const snap = (state, fromCache = false) => ({ metadata: { fromCache }, data: () => (state ? { state } : undefined) });
  try {
    assert.deepEqual(render('u1', 'c1', date, false)[0], { status: 'loading' });
    assert.equal(effect(), undefined); // 닫혀 있으면 읽지 않는다
    render('u1', 'c1', date, true);
    let stop = effect();
    assert.deepEqual(paths, ['users/u1/cultivations/c1/care_logs/' + WATER]);
    listeners[0].next(snap(undefined, true)); // 오프라인 캐시의 "문서 없음"은 기록 없음이 아니다
    assert.deepEqual(render('u1', 'c1', date, true)[0], { status: 'loading' });
    listeners[0].next(snap('done'));
    assert.deepEqual(render('u1', 'c1', date, true)[0], { status: 'ready', state: 'done' });
    assert.deepEqual(render('u1', 'c1', '2026-12-15', true)[0], { status: 'loading' }); // 날짜가 바뀌면 이전 값 버림
    assert.deepEqual(render('u2', 'c1', date, true)[0], { status: 'loading' }); // 계정이 바뀌어도
    // 시트를 닫았다 다시 열면 지난 구독 값을 보이지 않고 새로 확인한다
    stop();
    assert.equal(unsub.length, 1);
    assert.deepEqual(render('u1', 'c1', date, true)[0], { status: 'loading' });
    stop = effect();
    assert.equal(paths.length, 2);
    // 서버 응답 없이 기다림이 끝나면 실패, [다시 불러오기]는 구독을 새로 연다
    timers.filter(Boolean).at(-1)();
    const [failed, reload] = render('u1', 'c1', date, true);
    assert.deepEqual(failed, { status: 'failed' });
    reload();
    assert.deepEqual(render('u1', 'c1', date, true)[0], { status: 'loading' });
    stop();
    effect();
    assert.equal(paths.length, 3);
    listeners[2].fail(new Error('permission-denied'));
    assert.deepEqual(render('u1', 'c1', date, true)[0], { status: 'failed' });
    listeners[2].next(snap(undefined)); // 나중에 서버가 답하면 기록 없음으로 회복
    assert.deepEqual(render('u1', 'c1', date, true)[0], { status: 'ready', state: undefined });
  } finally {
    [globalThis.setTimeout, globalThis.clearTimeout] = saved;
  }
});

test('물 보충 임시 줄은 서버 문구와 같고(완료 없음), 미루기 취소 뒤 plan_error면 미룬 상태·되돌리기가 남지 않는다', () => {
  const water = { entry_key: WATER, entry_type: 'task', log_type: 'water_refill', state: 'done', source: 'user' };
  const line = records.statusLines(view(mockPlans.user_a_thinning_due.plan, [water])).find((l) => l.log_type === 'water_refill');
  assert.equal(line.text, '물 보충 · 12월 14일');
  // 미루기 → 되돌리기 저장 후 새 계획 실패: 화면에는 지난(미룬) 계획 + 취소 덮개만 있다
  const plan = fixture('action_snooze').plan;
  const undone = { entry_key: 'thinning', entry_type: 'task', log_type: 'thinning', state: 'canceled', previous_state: 'snoozed', source: 'user' };
  const care = view(plan, [undone]);
  assert.ok(!records.upcomingItems(care).some((u) => u.snoozed));
  const thinning = records.historyRows(care).find((r) => r.type === 'thinning');
  assert.deepEqual([thinning.text, thinning.undo], ['되돌렸어요', undefined]);
  assert.equal(taskHeading(care), plan.today.headline);
  assert.doesNotMatch(records.historySummary(care).text, /미뤘어요/);
  // 미루기 저장 후 새 계획 실패(덮개 snoozed)는 지난 계획의 미룬 일을 지우지 않는다
  assert.equal(records.upcomingItems(view(plan, [{ ...undone, state: 'snoozed' }])).length, 2);
});

test('upcoming 둘째 자리의 미룬 일도 task_key로 되돌린다(서버가 2개 제한에서 미룬 일을 둘째에 남김)', () => {
  const base = mockPlans.user_a_thinning_due.plan;
  const upcoming = [
    { task_key: 'weekly_care-2026-12-18', task_type: 'weekly_care', title: '물탱크 청소·영양제', due_date: '2026-12-18' },
    { task_key: 'thinning', task_type: 'thinning', title: '솎아주기', due_date: '2026-12-20', snoozed: true },
  ];
  const care = view({ ...base, today: { ...base.today, task_type: 'observe', task_key: 'observe-' + date }, upcoming });
  assert.deepEqual(records.upcomingItems(care).map((u) => u.task_key), ['weekly_care-2026-12-18', 'thinning']);
  const row = records.historyRows(care).find((r) => r.type === 'thinning');
  assert.deepEqual([row.text, row.undo], ['12월 20일로 미뤘어요', 'thinning']);
  assert.match(records.historySummary(care).text, /솎아주기를 미뤘어요/);
});

test('한글 줄바꿈: 낱말 안에만 WORD JOINER를 넣고 보이는 글자는 그대로', () => {
  const out = records.keepWords('수확할 준비가 되었는지 확인해요');
  assert.equal(out.replaceAll('\u2060', ''), '수확할 준비가 되었는지 확인해요');
  assert.ok(out.includes('확\u2060인\u2060해\u2060요'));
  assert.doesNotMatch(out, /\u2060 | \u2060/); // 띄어쓰기에서는 넘길 수 있다
});

test('높이 질문 카드: 그림 선택 yes/no + 잘 모르겠어요, 수확 확인 날에는 숨김, 사진 확인 질문은 그대로', () => {
  const any = (v) => new Proxy({}, { get: () => v });
  const { CareQuestionCard } = load('components/CareQuestionCard', {
    'react-native': { Pressable: 'Pressable', Text: 'Text', View: 'View' },
    'react-native-svg': { SvgXml: 'SvgXml' },
    '@/config/theme': { colors: any('#000'), fonts: any('f') },
    './CareStatusList': { CareLink: 'CareLink' },
    '@/services/careRecords': records,
  });
  const sent = [];
  const card = (plan) => CareQuestionCard({ care: { plan, overlays: [], pending: undefined, act: (a) => sent.push(a) } });
  const walk = (n, out = []) => {
    if (n && typeof n === 'object') {
      out.push(n);
      for (const c of [n.props?.children].flat()) walk(c, out);
    }
    return out;
  };
  const height = mockPlans.question_extension_height.plan;
  assert.equal(height.question.question_type, 'extension_height');
  const nodes = walk(card(height));
  const text = JSON.stringify(nodes.map((n) => [n.props?.children, n.props?.label, n.props?.accessibilityLabel])).replaceAll('\u2060', '');
  for (const s of ['조명을 높여 줄 때가 됐을까요?', '닿았어요', '아직이에요', '잘 모르겠어요']) assert.ok(text.includes(s), s);
  assert.doesNotMatch(text, /노란|초록|빨간|파란|주황|9cm|설치/); // 스티커 색·높이 안내 반복 없음
  for (const n of nodes) if (n.props?.accessibilityLabel === '닿았어요' || n.props?.label === '잘 모르겠어요') n.props.onPress();
  assert.deepEqual(sent.map((a) => a.answer), ['yes', 'unsure']);
  assert.ok(sent.every((a) => a.action === 'answer' && a.entry_key === height.question.question_key));
  // 수확 확인과 겹치면 높이 질문을 묻지 않는다
  assert.equal(card({ ...height, today: { ...height.today, task_type: 'harvest_check' } }), null);
  // 사진 확인 질문(confirm_*)은 서버 문구·선택지를 그대로
  const confirm = mockPlans.question_confirm_thinning.plan;
  const ctext = JSON.stringify(walk(card(confirm)).map((n) => [n.props?.children, n.props?.label]));
  assert.ok(ctext.includes(confirm.question.text));
  for (const o of confirm.question.options) assert.ok(ctext.includes(o.label));
});

test('오늘 물 보충 줄이 있어도 문서 조회 실패 시 다시 불러오기만 허용하고 plan_error 결과는 유지한다', () => {
  const line = { log_type: 'water_refill', done_date: date, entry_key: WATER, can_undo: true, text: '물 보충 · 12월 14일' };
  const plan = { ...mockPlans.user_b_waiting.plan, status_lines: [line] };
  const failed = { status: 'failed' };
  assert.equal(records.waterState(view(plan), failed).status, 'failed');
  assert.equal(records.waterState(view(plan), { status: 'loading' }).status, 'loading'); // 재조회 중
  for (const [state, expected] of [['done', 'done'], ['canceled', 'none']]) {
    const entry = { entry_key: WATER, entry_type: 'task', log_type: 'water_refill', state, source: 'user' };
    assert.equal(records.waterState(view(plan, [entry]), failed).status, expected);
    assert.equal(records.waterState(view(plan), { status: 'ready', state }).status, expected);
  }
});

test('물 보충 시트의 실패 버튼은 재조회만 실행하고 응답 전에는 쓰기를 막는다', () => {
  let log = { status: 'failed' };
  const { CareStatusList } = load('components/CareStatusList', {
    react: { useState: () => [true, () => {}] },
    'react-native': { View: 'View', Text: 'Text', Pressable: 'Pressable', StyleSheet: { create: (s) => s } },
    'react-native-svg': { SvgXml: 'SvgXml' },
    '@/config/theme': { colors: {}, fonts: {} },
    '@/hooks/useWaterLog': { useWaterLog: () => [log, () => { log = { status: 'loading' }; }] },
    '@/services/careRecords': records,
    '@/services/kst': load('services/kst'),
    './Icon': { Chevron: 'Chevron', Icon: 'Icon' },
    './iconXml': { iconXml: {} },
    './RecordParts': { BottomSheet: 'Sheet', SheetTitle: 'Title' },
  });
  const line = { log_type: 'water_refill', done_date: date, entry_key: WATER, can_undo: true };
  const care = view({ ...mockPlans.user_b_waiting.plan, status_lines: [line] });
  const sheet = CareStatusList({ care }).props.children.at(-1);
  const button = () => sheet.type(sheet.props).props.children[1].props.children.at(-1).props.children[1].props;
  assert.equal(button().label, '다시 불러오기');
  button().onPress();
  assert.equal(button().disabled, true);
  log = { status: 'ready', state: 'done' };
  assert.equal(button().label, '되돌리기');
});

// plan_error가 발생한 동안 같은 계획과 저장 결과를 카드, 요약, 시트에 전달한다.
function taskHeading(care) {
  const { CareTaskCard } = load('components/CareTaskCard', {
    react: { useState: () => [false, () => {}] },
    'react-native': { View: 'View', Text: 'Text', Image: 'Image', Pressable: 'Pressable', StyleSheet: { create: (s) => s } },
    '@/config/theme': { colors: {}, fonts: {} },
    '@/services/careRecords': records,
    './MethodSheet': { MethodSheet: 'MethodSheet' },
    './CareStatusList': { CareStatusList: 'CareStatusList', CareLink: 'CareLink' },
    './Button': { Button: 'Button' },
    './Icon': { Chevron: 'Chevron' },
  });
  function heading(node) {
    if (node?.props?.accessibilityRole === 'header') return node.props.accessibilityLabel;
    return [node?.props?.children].flat().filter(Boolean).map(heading).find(Boolean);
  }
  return heading(CareTaskCard({ care: { ...care, ready: true } }));
}

test('plan_error 완료 취소: 시트와 홈에서 취소한 완료를 빼고 다른 기록은 유지한다', () => {
  const plan = mockPlans.user_a_after_done.plan;
  const entry = fixture('action_plan_error_undo').entry;
  const care = view(plan, [entry]);
  assert.equal(taskHeading(care), plan.today.headline);
  const row = records.historyRows(care).find((r) => r.type === 'thinning');
  assert.deepEqual([row.text, row.undo], ['되돌렸어요', undefined]);
  assert.equal(records.historySummary(care).text, '최근 물탱크 청소·영양제 · 12월 13일 완료');
  const only = view({ ...plan, status_lines: plan.status_lines.filter((l) => l.entry_key === entry.entry_key) }, [entry]);
  assert.doesNotMatch(records.historySummary(only).text, /완료|기록했어요/);
});

test('plan_error 미루기: 저장된 날짜와 키로 시트와 홈에 반영하고 다음 일정은 유지한다', () => {
  const plan = mockPlans.user_a_thinning_due.plan;
  const entry = fixture('action_plan_error_snooze').entry;
  const care = view(plan, [entry]);
  assert.equal(taskHeading(care), '내일 다시 알려 드릴게요');
  const row = records.historyRows(care).find((r) => r.type === 'thinning');
  assert.deepEqual([row.text, row.undo], ['12월 15일로 미뤘어요', entry.entry_key]);
  assert.equal(records.historySummary(care).text, '솎아주기를 미뤘어요');
  assert.deepEqual(records.upcomingItems(care), plan.upcoming);
  const weekly = { ...entry, log_type: 'weekly_care', entry_key: 'weekly_care-2026-12-07' };
  const due = view({ ...plan, status_lines: [] }, [weekly]);
  assert.equal(records.historyRows(due)[0].undo, weekly.entry_key);
});

test('plan_error 물 보충 취소: 이전 완료 줄과 늦은 문서가 있어도 오늘 물 기록을 표시하지 않는다', () => {
  const water = { entry_key: WATER, entry_type: 'task', log_type: 'water_refill', state: 'done', source: 'user' };
  const plan = mockPlans.user_a_thinning_due.plan;
  const done = view(plan, [water]);
  assert.equal(records.historySummary(done).text, '오늘 물 보충을 기록했어요');
  const care = view({ ...plan, status_lines: records.statusLines(done) }, [{ ...water, state: 'canceled', previous_state: 'done' }]);
  assert.equal(taskHeading(care), plan.today.headline);
  assert.equal(records.waterState(care, { status: 'ready', state: 'done' }).status, 'none');
  assert.equal(records.historySummary(care).text, '최근 물탱크 청소·영양제 · 12월 13일 완료');
});
