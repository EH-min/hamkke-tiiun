import { getDownloadURL, ref } from 'firebase/storage';
import { useEffect, useState } from 'react';
import { getFirebaseStorage } from '@/services/firebase';

// Storage 경로 → 보여줄 수 있는 주소. 읽기는 본인 파일만 허용된다 (storage.rules). 못 불러온 사진은 결과에 없다.
// 앱 메모리에 오래 두지 않는다: 지워진 사진 주소가 남아 화면에 계속 보이지 않게 열 때마다 조회한다.

export function usePhotoUrls(paths: string[]): Record<string, string> {
  const [urls, setUrls] = useState<Record<string, string>>({});
  const key = paths.join('|');

  useEffect(() => {
    const storage = getFirebaseStorage();
    if (!storage || !key) return;
    let alive = true;
    for (const path of key.split('|')) {
      (async () => {
        try {
          const url = await getDownloadURL(ref(storage, path));
          if (alive) setUrls((u) => ({ ...u, [path]: url }));
        } catch {
          // 못 불러온 사진은 결과에 넣지 않는다
        }
      })();
    }
    return () => {
      alive = false;
    };
  }, [key]);

  return urls;
}
