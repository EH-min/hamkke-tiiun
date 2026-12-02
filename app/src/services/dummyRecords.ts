import type { ImageSourcePropType } from 'react-native';
import type { CultivationDoc } from '@/types/cultivation';
import type { RoadmapStep } from '@/types/enums';
import { kitImage } from './kits';
import { formatMonthDay, todayKst } from './kst';
import { stepTitle } from './cultivation';

// TODO(docs): 서버 POST /records가 아직 없어 홈의 최근 기록·초안 도착 배지는 더미다.
// 기록 API와 records 구독(users/{uid}/records)이 생기면 이 파일을 지우고 실제 데이터로 바꾼다.
// 화면 모양 확인용으로 단계에 맞춰 Figma 시안과 같은 개수를 만든다. 사진은 키트 사진을 쓴다.

/** true로 바꾸면 홈 맨 위에 "초안 도착" 카드를 보여 준다 (Figma 시안 "초안 도착" 확인용). */
export const DUMMY_DRAFT_ARRIVED = false;

export type HomeRecord = { id: string; title: string; subtitle: string; image: ImageSourcePropType | null };

export function dummyRecentRecords(c: CultivationDoc, step: RoadmapStep): HomeRecord[] {
  const image = kitImage(c.kit_id);
  const today = formatMonthDay(todayKst());
  const planted = formatMonthDay(c.planted_at);
  const plant = { id: 'dummy-plant', title: '씨앗을 심었어요', subtitle: `${planted} · ${stepTitle(c, 'plant') ?? '씨앗 심기'}`, image };
  if (step === 'plant' || step === 'wait') return [];
  if (step === 'sprout') {
    return [{ id: 'dummy-sprout', title: '처음 만난 작은 새싹', subtitle: `${today} · ${stepTitle(c, 'sprout') ?? '새싹 만나기'}`, image }, plant];
  }
  return [{ id: 'dummy-leaf', title: '잎을 세어 본 날', subtitle: `${today} · ${stepTitle(c, 'leaf') ?? '잎이 자라요'}`, image }];
}
