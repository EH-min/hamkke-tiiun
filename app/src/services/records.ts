import type { GrowthStage, RoadmapStep } from '@/types/enums';
import type { Photo, RecordDoc } from '@/types/record';

// 03-data-model.md: GrowthStage → RoadmapStep. 서버의 단계 달성일 계산(services/stages.py)과 같은 규칙이다.
const STAGE_TO_STEP: Record<GrowthStage, RoadmapStep> = { no_sprout: 'wait', sprout: 'sprout', leaf_growth: 'leaf', harvest_bloom: 'harvest' };

/** 기록의 로드맵 단계. step이 없는 기존 기록은 stage로 대신하고, 자유 기록은 단계가 없다. */
export const recordStep = (r: RecordDoc): RoadmapStep | undefined => (r.kind === 'free' ? undefined : (r.step ?? (r.stage ? STAGE_TO_STEP[r.stage] : undefined)));


/** 대표 사진 = usable 사진만 남긴 배열의 cover_index번째 (04-api.md). 없으면 undefined */
export const coverPath = (r: RecordDoc): string | undefined => r.photos.filter((p) => p.usable !== false)[r.cover_index ?? 0]?.path;

// 안전 검사에서 걸린 사진(UNSAFE)은 기록 상태와 상관없이 화면에 쓰지 않는다.
export const showable = (p: Photo) => p.reason !== 'UNSAFE';

/**
 * 목록·달력 썸네일에 쓸 사진 경로 (02-ux.md S8). 저장·초안은 대표 사진, 그 밖의 상태는 보여 줄 수 있는 첫 사진.
 * 재촬영 이유가 UNSAFE인 기록이나 보여 줄 수 있는 사진이 없는 기록은 undefined(회색 자리 표시)다.
 */
export function thumbPath(r: RecordDoc): string | undefined {
  if (r.delete_pending) return undefined; // 삭제 중인 기록의 사진은 숨긴다
  if (r.status === 'needs_retake' && r.retake_reason === 'UNSAFE') return undefined;
  const cover = r.status === 'saved' || r.status === 'draft' ? r.photos.filter((p) => p.usable !== false)[r.cover_index ?? 0] : undefined;
  return (cover && showable(cover) ? cover : r.photos.find(showable))?.path;
}
