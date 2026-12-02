import type { ImageSourcePropType } from 'react-native';
import type { CultivationDoc } from '@/types/cultivation';
import type { RoadmapStep } from '@/types/enums';
import { stepTitle } from './cultivation';
import { kitImage } from './kits';
import { formatMonthDay, todayKst } from './kst';

// TODO(docs): 서버 POST /records가 아직 없어 홈의 최근 기록·초안 도착은 더미다.
// 기록 API와 records 구독(users/{uid}/records)이 생기면 이 파일을 지우고 실제 데이터(일기 첫 줄)로 바꾼다.
// 화면 모양 확인용으로 단계에 맞춰 Figma 시안과 같은 개수를 만든다. 사진은 키트 사진을 쓴다.

/** true로 바꾸면 홈 맨 위에 "초안 도착" 줄을 보여 준다 (Figma "초안 도착" 확인용). */
export const DUMMY_DRAFT_ARRIVED = false;

export type HomeRecord = { id: string; title: string; subtitle: string; image: ImageSourcePropType | null };

export function dummyRecentRecords(c: CultivationDoc, step: RoadmapStep, who: string): HomeRecord[] {
  const image = kitImage(c.kit_id);
  const today = formatMonthDay(todayKst());
  const planted = formatMonthDay(c.planted_at);
  const row = (id: string, title: string, date: string, s: RoadmapStep, fallback: string) => ({
    id,
    title,
    subtitle: `${date} · ${stepTitle(c, s) ?? fallback}`,
    image,
  });
  if (step === 'plant' || step === 'wait') return [];
  if (step === 'sprout') {
    return [
      row('dummy-1', `${who}가 아주 작은 첫 잎을 찾았어요.`, today, 'sprout', '새싹 만나기'),
      row('dummy-2', `${who}가 틔운을 가까이 들여다봤어요.`, planted, 'wait', '싹 기다리기'),
    ];
  }
  return [
    row('dummy-1', `${who}와 상추 잎을 하나씩 세어 봤어요.`, today, 'leaf', '잎이 자라요'),
    row('dummy-2', `${who}가 잎마다 모양이 다른 걸 찾았어요.`, planted, 'leaf', '잎이 자라요'),
  ];
}
