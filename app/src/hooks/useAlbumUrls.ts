import { getDownloadURL, ref } from 'firebase/storage';
import { useEffect, useState } from 'react';
import { createAlbumUrlLoader, type AlbumUrlState } from '@/services/albumUrls';
import { getFirebaseStorage } from '@/services/firebase';

const fetchUrl = (path: string) => {
  const storage = getFirebaseStorage();
  // 저장소 설정이 없으면 다시 해도 같으므로 영구 실패로 둔다
  if (!storage) return Promise.reject(Object.assign(new Error('storage unavailable'), { code: 'storage/no-default-bucket' }));
  return getDownloadURL(ref(storage, path));
};

// 한 앨범을 보는 동안만 결과를 보관한다. 본문과 전체 화면 뷰어가 같은 값을 써서 어느 쪽에서 다시 불러와도 양쪽에 반영된다.
// 일시 실패는 retry()로 사용자가 다시 시도할 때만, 삭제·권한 같은 영구 실패는 다시 요청하지 않는다.
export function useAlbumUrls() {
  const [state, setState] = useState<AlbumUrlState>({ urls: {}, failed: {}, missing: {} });
  const [loader] = useState(() => createAlbumUrlLoader(fetchUrl, setState));
  useEffect(() => {
    loader.attach();
    return loader.detach;
  }, [loader]);
  return { ...state, request: loader.request, retry: loader.retry, broken: loader.broken };
}
