const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const ts = require('typescript');

function load(service, imports = {}) {
  const source = readFileSync(require.resolve('../src/services/' + service + '.ts'), 'utf8');
  const js = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const result = {};
  new Function('exports', 'require', js)(result, (key) => imports[key]);
  return result;
}

const { chapterPhotoList, chapterSelection, viewerIndex } = load('albumPhotos', {
  '@/services/records': load('records'),
  './photoPick': load('photoPick'),
});
const { horizontalTurn, turnTarget } = load('albumPager');
const chapter = { record_ids: ['a', 'b'], child_photo: 'child', plant_photo: 'plant' };
const paths = ['wide', 'other', 'plant', 'child'];
const record = (id, photos, props = {}) => ({
  id,
  data: { status: 'saved', record_date: '2026-12-01', created_at: { toMillis: () => 1 },
    photos: photos.map((path, index) => ({ path, index })), ...props },
});
const list = chapterPhotoList([record('a', paths)], chapter);
const urls = Object.fromEntries(paths.map((p) => [p, p.toUpperCase()]));
const select = (items, status = {}, ch = chapter) =>
  chapterSelection(ch, items, { urls, failed: {}, missing: {}, ...status });

test('아이 단독, 클로즈업 단독, 전체 사진 단독 모두 본문에 표시한다', () => {
  for (const path of ['child', 'plant', 'wide']) {
    const items = chapterPhotoList([record('a', [path])], chapter);
    assert.equal(select(items).selected.path, path);
  }
});

test('대표 필드 없는 기존 앨범도 입력 순서와 무관하게 날짜·시각·기록 ID·사진 순서를 따른다', () => {
  const ch = { record_ids: ['a', 'b'] };
  const first = record('a', ['wide', 'other']);
  first.data.photos.reverse();
  const second = record('b', ['plant', 'wide']);
  for (const records of [[first, second], [second, first]]) {
    const result = select(chapterPhotoList(records, ch), {}, ch);
    assert.deepEqual(result.list.map((p) => p.path), ['wide', 'other', 'plant']);
    assert.equal(result.selected.path, 'wide');
  }
  second.data.record_date = '2026-11-30';
  assert.equal(select(chapterPhotoList([first, second], ch), {}, ch).candidate, 'plant');
});

test('삭제 중·다른 챕터·미저장·사용 불가·안전 검사 사진은 대표라도 제외한다', () => {
  const r = record('a', paths);
  r.data.photos[2].usable = false;
  r.data.photos[3].reason = 'UNSAFE';
  const items = chapterPhotoList([r, record('b', ['child'], { delete_pending: true }),
    record('b', ['plant'], { status: 'draft' }), record('c', ['child'])], chapter);
  assert.deepEqual(items.map((p) => p.path), ['wide', 'other']);
  assert.equal(select(items).selected.path, 'wide');
  assert.deepEqual(select([]).selected, { wait: false });
  assert.equal(select([]).list.length, 0);
});

test('우선 후보 대기 중에는 뒤 후보가 먼저 로딩돼도 바꾸지 않는다', () => {
  assert.deepEqual(select(list, { urls: { wide: 'W', plant: 'P' } }).selected, { wait: true });
  assert.equal(select(list).selected.path, 'child');
});

test('URL·이미지·첫 대체 사진 실패를 차례로 반영하고 뷰어 순서와 시작 사진을 맞춘다', () => {
  const failed = { child: true };
  const next = select(list, { failed });
  assert.equal(next.selected.path, 'plant');
  assert.equal(next.list.findIndex((p) => p.path === next.selected.path), 2);
  failed.plant = true;
  assert.equal(select(list, { failed }).selected.path, 'wide');
  failed.wide = true;
  const last = select(list, { failed });
  assert.equal(last.selected.path, 'other');
  assert.equal(last.list.length, 4); // 일시 실패 사진도 뷰어에 남아 다시 불러올 수 있다
  failed.other = true;
  const retry = select(list, { failed, missing: { child: true } });
  assert.equal(retry.candidate, undefined);
  assert.equal(retry.list.length, 3);
  assert.equal(select(list, { failed, missing: failed }).list.length, 0);
});

test('사진 탭·세로 이동·시스템 가장자리에서는 가로 넘김을 시작하지 않는다', () => {
  for (const [dx, dy, x] of [[2, 1, 120], [15, 40, 180], [30, 26, 180], [50, 0, 8], [-80, 2, 355]]) {
    assert.equal(horizontalTurn(dx, dy, x, 360), false);
  }
  assert.equal(horizontalTurn(-36, 8, 160, 360), true);
});

test('짧은 이동은 복귀하며 빠른 이동도 한 장만 넘기고 표지와 비교 장을 벗어나지 않는다', () => {
  assert.equal(turnTarget(0, 2, -45, -0.1, 360), 0);
  assert.equal(turnTarget(0, 2, -45, -0.7, 360), 1);
  assert.equal(turnTarget(0, 2, -45, 0.7, 360), 0);
  for (let page = -1; page <= 2; page++) {
    assert.equal(turnTarget(page, 2, -460, -2, 360), Math.min(2, page + 1));
    assert.equal(turnTarget(page, 2, 460, 2, 360), Math.max(-1, page - 1));
  }
});

const { createAlbumUrlLoader, permanentPhotoError } = load('albumUrls');
const tick = () => new Promise((resolve) => setImmediate(resolve));
// 경로별로 응답을 손으로 정하는 가짜 주소 조회
function fakeStorage() {
  const calls = [];
  const waiting = new Map();
  const fetchUrl = (path) => {
    calls.push(path);
    return new Promise((resolve, reject) => waiting.set(path, { resolve, reject }));
  };
  const ok = (path) => waiting.get(path).resolve(`https://img/${path}`);
  const fail = (path, code) => waiting.get(path).reject(Object.assign(new Error(code ?? 'network'), code ? { code } : {}));
  return { calls, fetchUrl, ok, fail };
}
function urlLoader() {
  const storage = fakeStorage();
  const emitted = [];
  const loader = createAlbumUrlLoader(storage.fetchUrl, (s) => emitted.push(s));
  return { storage, loader, emitted, state: () => loader.getState() };
}

test('일시·영구 오류를 구분한다', () => {
  for (const code of ['storage/object-not-found', 'storage/unauthorized', 'storage/invalid-url', 'storage/no-default-bucket']) {
    assert.equal(permanentPhotoError({ code }), true, code);
  }
  for (const error of [{ code: 'storage/retry-limit-exceeded' }, { code: 'storage/unknown' }, { code: 'storage/unauthenticated' }, new Error('Network request failed'), null, undefined]) {
    assert.equal(permanentPhotoError(error), false);
  }
});

test('조회 중·실패한 경로는 다시 보내지 않고, 명시적 재시도 뒤에만 다시 조회해 성공을 반영한다', async () => {
  const { storage, loader, state } = urlLoader();
  loader.request(['a', 'a', undefined]);
  loader.request(['a']);
  assert.deepEqual(storage.calls, ['a']);
  storage.fail('a', 'storage/retry-limit-exceeded');
  await tick();
  assert.equal(state().failed.a, true);
  assert.equal(state().missing.a, undefined);
  for (let i = 0; i < 5; i++) loader.request(['a']); // 렌더마다 부르는 효과가 실패를 자동 재요청하지 않는다
  assert.deepEqual(storage.calls, ['a']);
  loader.retry(['a']);
  assert.equal(state().failed.a, undefined);
  loader.request(['a']);
  loader.request(['a']);
  assert.deepEqual(storage.calls, ['a', 'a']);
  storage.ok('a');
  await tick();
  assert.equal(state().urls.a, 'https://img/a');
  assert.equal(state().failed.a, undefined);
});

test('삭제·권한 오류는 재시도해도 다시 요청하지 않는다', async () => {
  const { storage, loader, state } = urlLoader();
  loader.request(['gone', 'deny']);
  storage.fail('gone', 'storage/object-not-found');
  storage.fail('deny', 'storage/unauthorized');
  await tick();
  loader.retry();
  loader.retry(['gone', 'deny']);
  loader.request(['gone', 'deny']);
  assert.deepEqual(storage.calls, ['gone', 'deny']);
  assert.deepEqual(Object.keys(state().missing).sort(), ['deny', 'gone']);
  assert.deepEqual(Object.keys(state().failed).sort(), ['deny', 'gone']);
});

test('이미지 열기 실패도 일시 실패로 두고 재시도 때 주소부터 다시 받는다. 조회 중인 경로는 재시도가 건드리지 않는다', async () => {
  const { storage, loader, state } = urlLoader();
  loader.request(['img', 'slow']);
  storage.ok('img');
  await tick();
  loader.broken('img');
  loader.broken('img');
  assert.equal(state().failed.img, true);
  loader.request(['img']);
  assert.deepEqual(storage.calls, ['img', 'slow']);
  loader.retry(); // slow는 아직 조회 중이라 중복 요청이 생기지 않아야 한다
  assert.equal(state().urls.img, undefined);
  loader.request(['img', 'slow']);
  assert.deepEqual(storage.calls, ['img', 'slow', 'img']);
  storage.ok('slow');
  storage.ok('img');
  await tick();
  assert.deepEqual(Object.keys(state().urls).sort(), ['img', 'slow']);
});

test('뷰어와 본문이 같은 상태를 쓰므로 뷰어에서 다시 불러온 사진이 본문 대표 후보가 된다', async () => {
  const { storage, loader, state } = urlLoader();
  const view = () => select(list, state());
  loader.request(['child', 'plant', 'wide', 'other']);
  for (const p of ['child', 'plant', 'wide', 'other']) storage.fail(p);
  await tick();
  assert.equal(view().stalled, true);
  assert.equal(view().selected.uri, undefined);
  loader.retry(view().list.map((p) => p.path)); // 본문 [사진 N장 보기] 또는 뷰어 [다시 불러오기]
  assert.equal(view().stalled, false);
  assert.deepEqual(view().selected, { wait: true }); // 아이 사진(우선순위 1)을 기다린다
  loader.request(['plant', 'wide']); // 뷰어가 보는 사진과 양옆을 조회
  loader.request([view().candidate]); // 본문 효과
  storage.ok('plant');
  storage.ok('wide');
  await tick();
  assert.deepEqual(view().selected, { wait: true }); // 아이 사진 응답 전에는 뒤 후보로 바꾸지 않는다
  storage.fail('child', 'storage/object-not-found');
  await tick();
  assert.equal(view().selected.path, 'plant'); // 우선순위대로 식물 클로즈업
  assert.equal(view().list.some((p) => p.path === 'child'), false);
});

test('사진이 원래 없거나 모두 영구 실패면 실패 안내 대신 글만 보여준다', () => {
  assert.equal(select([]).stalled, false);
  const all = Object.fromEntries(paths.map((p) => [p, true]));
  assert.equal(select(list, { failed: all, missing: all }).stalled, false);
  assert.equal(select(list, { failed: all, missing: { child: true } }).stalled, true);
  assert.equal(select(list).stalled, false);
});

test('앨범을 닫은 뒤 늦게 온 응답은 화면에 알리지 않고, 다시 열면 새 상태로 시작한다', async () => {
  const first = urlLoader();
  first.loader.request(['a']);
  first.loader.detach();
  first.storage.ok('a');
  await tick();
  assert.equal(first.emitted.length, 0);
  const reopened = urlLoader();
  assert.deepEqual(reopened.state(), { urls: {}, failed: {}, missing: {} });
  reopened.loader.request(['a']);
  assert.deepEqual(reopened.storage.calls, ['a']);
});

// 3장 기록: 아이 대표(child) · 틔운 미니 전체(wide) · 다른 일반 사진(other)
const three = chapterPhotoList([record('a', ['child', 'wide', 'other'])], chapter);
const order = (s) => s.list.map((p) => p.path);

test('3장 중 대표 사진 1장만 일시 실패하면 본문은 대체 사진, 뷰어는 3장을 유지한다', () => {
  const s = select(three, { failed: { child: true } });
  assert.equal(s.selected.path, 'wide');
  assert.deepEqual(order(s), ['child', 'wide', 'other']);
  assert.equal(s.stalled, false);
  assert.equal(s.list.findIndex((p) => p.path === s.selected.path), 1); // 본문 사진을 누르면 뷰어도 그 사진부터
});

test('3장 중 일반 사진 1장만 일시 실패하면 대표는 그대로, 뷰어는 3장을 유지한다', () => {
  const s = select(three, { failed: { other: true } });
  assert.equal(s.selected.path, 'child');
  assert.deepEqual(order(s), ['child', 'wide', 'other']);
});

test('영구 실패는 뷰어에서 빼고 일시 실패는 남긴다. 사진 장수도 같은 목록을 센다', () => {
  const s = select(three, { failed: { child: true, other: true }, missing: { other: true } });
  assert.equal(s.selected.path, 'wide');
  assert.deepEqual(order(s), ['child', 'wide']);
  const allGone = select(three, { failed: { child: true, wide: true, other: true }, missing: { wide: true } });
  assert.equal(allGone.stalled, true); // 볼 사진이 모두 실패 → 기존 [사진 N장 보기] 복구
  assert.deepEqual(order(allGone), ['child', 'other']);
});

test('뷰어에서 대표 사진을 다시 불러와 성공하면 본문 대표가 아이 사진으로 돌아온다', async () => {
  const { storage, loader, state } = urlLoader();
  const view = () => select(three, state());
  loader.request(['child', 'wide']);
  storage.fail('child');
  storage.ok('wide');
  await tick();
  assert.equal(view().selected.path, 'wide');
  for (let i = 0; i < 3; i++) loader.request(order(view())); // 뷰어를 넘겨도 실패 사진은 자동 재요청하지 않는다
  assert.deepEqual(storage.calls, ['child', 'wide', 'other']);
  loader.retry(['child']); // 뷰어의 [다시 불러오기]
  assert.deepEqual(order(view()), ['child', 'wide', 'other']); // 재시도 중에도 목록이 그대로라 보던 위치가 바뀌지 않는다
  loader.request(['child']);
  storage.ok('child');
  await tick();
  assert.equal(view().selected.path, 'child');
  assert.equal(view().selected.uri, 'https://img/child');
});

test('뷰어 위치는 경로로 유지하고, 보던 사진이 빠지면 처음으로 돌아가지 않는다', () => {
  const photos = three;
  assert.equal(viewerIndex(photos, 'other', 0), 2);
  const reordered = [photos[2], photos[0], photos[1]];
  assert.equal(viewerIndex(reordered, 'other', 2), 0); // 목록이 바뀌어도 같은 사진
  assert.equal(viewerIndex([photos[0], photos[2]], 'wide', 1), 1); // wide가 빠지면 그 자리(다음 사진)
  assert.equal(viewerIndex([photos[0]], 'other', 2), 0); // 마지막을 넘으면 마지막
  assert.equal(viewerIndex([], 'x', 3), 0);
});
