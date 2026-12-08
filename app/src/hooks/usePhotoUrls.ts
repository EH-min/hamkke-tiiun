import { getDownloadURL, ref } from 'firebase/storage';
import { useEffect, useState } from 'react';
import { getFirebaseStorage } from '@/services/firebase';

// Storage 경로 → 보여줄 수 있는 주소. 읽기는 본인 파일만 허용된다 (storage.rules). 못 불러온 사진은 urls에 없다.
// 앱 메모리에 오래 두지 않는다: 지워진 사진 주소가 남아 화면에 계속 보이지 않게 열 때마다 조회한다.
// failed는 조회가 끝났는데 못 받은 경로다. 아직 결과가 없는 경로(불러오는 중)와 구분해야 할 때 쓴다.
export function usePhotoStatus(paths: string[]): { urls: Record<string, string>; failed: Record<string, true> } {
  const [urls, setUrls] = useState<Record<string, string>>({});
  const [failed, setFailed] = useState<Record<string, true>>({});
  const key = paths.join('|');

  useEffect(() => {
    const storage = getFirebaseStorage();
    if (!storage || !key) return;
    let alive = true;
    for (const path of key.split('|')) {
      (async () => {
        try {
          const url = await getDownloadURL(ref(storage, path));
          if (alive) {
            setUrls((u) => ({ ...u, [path]: url }));
            // 앞서 실패했던 경로라도 이번에 받았으면 실패 표시를 지운다 (다시 조회해 성공하면 사진이 다시 보인다)
            setFailed((f) => {
              if (!f[path]) return f;
              const next = { ...f };
              delete next[path];
              return next;
            });
          }
        } catch {
          if (alive) setFailed((f) => ({ ...f, [path]: true }));
        }
      })();
    }
    return () => {
      alive = false;
    };
  }, [key]);

  return { urls, failed };
}

export function usePhotoUrls(paths: string[]): Record<string, string> {
  return usePhotoStatus(paths).urls;
}
