// 앨범 사진 주소 조회 상태. 한 앨범을 보는 동안 본문·표지·비교·전체 화면 뷰어가 같은 상태를 쓴다.
// urls: 주소를 받은 경로, failed: 지금 쓸 수 없는 경로(주소 조회·이미지 열기 실패), missing: failed 중 다시 해도 같은 영구 실패.
export type AlbumUrlState = { urls: Record<string, string>; failed: Record<string, true>; missing: Record<string, true> };

// 삭제됐거나 권한·설정 문제라 다시 요청해도 결과가 같은 오류. 나머지(연결 끊김, 재시도 한도 초과, 알 수 없음 등)는 일시 오류로 본다.
const PERMANENT = new Set([
  'storage/object-not-found',
  'storage/unauthorized',
  'storage/invalid-url',
  'storage/invalid-argument',
  'storage/invalid-root-operation',
  'storage/bucket-not-found',
  'storage/project-not-found',
  'storage/no-default-bucket',
]);

export function permanentPhotoError(error: unknown): boolean {
  const code = (error as { code?: unknown } | null)?.code;
  return typeof code === 'string' && PERMANENT.has(code);
}

/**
 * 조회 중인 경로는 다시 보내지 않고, 실패한 경로는 retry()로 사용자가 다시 시도하기 전까지 보내지 않는다.
 * 영구 실패는 retry()도 건너뛴다. 상태는 동기로 바꿔서 같은 렌더 안의 연속 호출도 중복 요청하지 않는다.
 */
export function createAlbumUrlLoader(fetchUrl: (path: string) => Promise<string>, emit: (state: AlbumUrlState) => void) {
  let state: AlbumUrlState = { urls: {}, failed: {}, missing: {} };
  const pending = new Set<string>();
  let open = true;
  const set = (next: AlbumUrlState) => {
    state = next;
    if (open) emit(state);
  };
  const fail = (path: string, permanent: boolean) => {
    if (state.failed[path] && (!permanent || state.missing[path])) return;
    set({
      ...state,
      failed: { ...state.failed, [path]: true },
      missing: permanent ? { ...state.missing, [path]: true } : state.missing,
    });
  };
  const request = (paths: (string | undefined)[]) => {
    for (const path of paths) {
      if (!path || pending.has(path) || state.urls[path] || state.failed[path]) continue;
      pending.add(path);
      let call: Promise<string>;
      try {
        call = fetchUrl(path);
      } catch (error) {
        call = Promise.reject(error);
      }
      call.then(
        (url) => {
          pending.delete(path);
          set({ ...state, urls: { ...state.urls, [path]: url } });
        },
        (error) => {
          pending.delete(path);
          fail(path, permanentPhotoError(error));
        },
      );
    }
  };
  // 일시 실패만 풀어 준다. 실제 요청은 화면이 다음에 필요한 경로를 request()할 때 나간다.
  // 이미지 열기 실패였던 경로도 주소부터 다시 받는다.
  const retry = (paths?: string[]) => {
    const targets = (paths ?? Object.keys(state.failed)).filter((p) => state.failed[p] && !state.missing[p]);
    if (!targets.length) return;
    const failed = { ...state.failed };
    const urls = { ...state.urls };
    for (const p of targets) {
      delete failed[p];
      delete urls[p];
    }
    set({ ...state, failed, urls });
  };
  return {
    request,
    retry,
    broken: (path: string) => fail(path, false),
    getState: () => state,
    // 다시 붙을 때 떨어져 있던 사이 바뀐 값을 한 번 알린다(바뀐 게 없으면 같은 객체라 다시 그리지 않는다)
    attach: () => {
      open = true;
      emit(state);
    },
    detach: () => { open = false; },
  };
}
