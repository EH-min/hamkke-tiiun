import type { RecordDoc } from '@/types/record';

/** 대표 사진 = usable 사진만 남긴 배열의 cover_index번째 (04-api.md). 없으면 undefined */
export const coverPath = (r: RecordDoc): string | undefined => r.photos.filter((p) => p.usable !== false)[r.cover_index ?? 0]?.path;

/**
 * 목록·달력 썸네일에 쓸 사진 경로 (02-ux.md S8). 저장·초안은 대표 사진, 그 밖의 상태는 첫 사진.
 * 재촬영 이유가 UNSAFE면 사진을 쓰지 않는다.
 */
export function thumbPath(r: RecordDoc): string | undefined {
  if (r.status === 'needs_retake' && r.retake_reason === 'UNSAFE') return undefined;
  return r.status === 'saved' || r.status === 'draft' ? (coverPath(r) ?? r.photos[0]?.path) : r.photos[0]?.path;
}
