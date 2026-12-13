import { useState } from 'react';
import type { ManagementGuideMethod } from '@/types/cultivation';
import { MethodBody } from './ManagementGuide';
import { BottomSheet, SheetTitle } from './RecordParts';

// S4 홈 [{방법 이름} 보기] → 방법 바텀시트: 단계, 그림(있을 때), 출처 링크 (02-ux.md S4).
export function MethodSheet({ visible, title, method, onClose }: { visible: boolean; title: string; method: ManagementGuideMethod; onClose: () => void }) {
  // 실패한 그림 주소를 기억한다. 홈은 시트를 닫아도 마운트해 두므로, 닫을 때 지우고(다시 열면 다시 불러온다)
  // 주소가 바뀌면 다른 그림으로 보고 다시 불러온다 (ManagementGuide가 펼칠 때 지우는 것과 같은 뜻)
  const [failedUrl, setFailedUrl] = useState<string | null>(null);
  const imageFailed = !!method.image_url && failedUrl === method.image_url;
  const close = () => {
    setFailedUrl(null);
    onClose();
  };
  return (
    <BottomSheet visible={visible} onClose={close} bottom={24}>
      <SheetTitle title={title} onClose={close} />
      <MethodBody method={method} imageFailed={imageFailed} onImageError={() => setFailedUrl(method.image_url ?? null)} />
    </BottomSheet>
  );
}
