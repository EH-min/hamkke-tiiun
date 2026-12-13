import { useState } from 'react';
import type { ManagementGuideMethod } from '@/types/cultivation';
import { MethodBody } from './ManagementGuide';
import { BottomSheet, SheetTitle } from './RecordParts';

// S4 홈 [{방법 이름} 보기] → 방법 바텀시트: 단계, 그림(있을 때), 출처 링크 (02-ux.md S4).
export function MethodSheet({ visible, title, method, onClose }: { visible: boolean; title: string; method: ManagementGuideMethod; onClose: () => void }) {
  const [imageFailed, setImageFailed] = useState(false);
  return (
    <BottomSheet visible={visible} onClose={onClose} bottom={24}>
      <SheetTitle title={title} onClose={onClose} />
      <MethodBody method={method} imageFailed={imageFailed} onImageError={() => setImageFailed(true)} />
    </BottomSheet>
  );
}
