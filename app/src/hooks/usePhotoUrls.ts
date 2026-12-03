import { getDownloadURL, ref } from 'firebase/storage';
import { useEffect, useState } from 'react';
import { getFirebaseStorage } from '@/services/firebase';

// Storage 경로 → 보여줄 수 있는 주소. 읽기는 본인 파일만 허용된다 (storage.rules). 못 불러온 사진은 결과에 없다.
const cache = new Map<string, string>();

export function usePhotoUrls(paths: string[]): Record<string, string> {
  const [urls, setUrls] = useState<Record<string, string>>({});
  const key = paths.join('|');

  useEffect(() => {
    const storage = getFirebaseStorage();
    if (!storage || !key) return;
    let alive = true;
    for (const path of key.split('|')) {
      (async () => {
        if (!cache.has(path)) {
          try {
            cache.set(path, await getDownloadURL(ref(storage, path)));
          } catch {
            return;
          }
        }
        if (alive) setUrls((u) => ({ ...u, [path]: cache.get(path)! }));
      })();
    }
    return () => {
      alive = false;
    };
  }, [key]);

  return urls;
}
