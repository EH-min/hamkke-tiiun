import { pickPhoto } from './photoPick';
import { showable } from '@/services/records';
import type { AlbumChapter } from '@/types/album';
import type { RecordDoc } from '@/types/record';

// 앨범 챕터의 사진 전체 열기(뷰어)에 넣을 사진 한 장
export type ViewerPhoto = { path: string; date?: string };

/**
 * 챕터에 묶인 기록(record_ids)의 사진을 날짜순으로 모두 모은다.
 * 삭제 중인 기록, 쓸 수 없는 사진(usable:false), 안전 검사에 걸린 사진은 뺀다. 같은 경로는 한 번만 넣는다.
 */
export function chapterPhotoList(records: { id: string; data: RecordDoc }[], chapter: AlbumChapter): ViewerPhoto[] {
  const ids = new Set(chapter.record_ids);
  const mine = records
    .filter((r) => ids.has(r.id) && r.data.status === 'saved' && !r.data.delete_pending)
    .sort((a, b) => a.data.record_date.localeCompare(b.data.record_date)
      || a.data.created_at.toMillis() - b.data.created_at.toMillis() || a.id.localeCompare(b.id));
  const out: ViewerPhoto[] = [];
  const seen = new Set<string>();
  for (const r of mine) {
    for (const p of [...r.data.photos].sort((a, b) => a.index - b.index)) {
      if (!p.path || seen.has(p.path) || p.usable === false || !showable(p)) continue;
      seen.add(p.path);
      out.push({ path: p.path, date: r.data.record_date });
    }
  }
  return out;
}

// 본문 대표 후보와 뷰어 목록을 나눈다. 둘 다 위 필터(삭제 중·사용 불가·안전 검사)를 통과한 사진에서만 고른다.
// - 대표 후보: 지금 실패하지 않은 사진 중 아이 사진 → 식물 클로즈업 → 날짜순 첫 사진
// - 뷰어 목록(list): 영구 실패(삭제·권한)만 빼고 일시 실패는 남겨, 뷰어에서 그 사진을 다시 불러올 수 있게 한다.
//   본문 사진 장수 배지도 이 목록을 센다. 날짜순을 유지한다.
export function chapterSelection(chapter: AlbumChapter, photos: ViewerPhoto[], status: Parameters<typeof pickPhoto>[1] & { missing: Record<string, true> }) {
  const paths = photos.filter(({ path }) => !status.failed[path]).map(({ path }) => path);
  const preferred = [chapter.child_photo, chapter.plant_photo].find((p) => p && paths.includes(p));
  const candidate = preferred ?? paths[0];
  const list = photos.filter(({ path }) => !status.missing[path]);
  // stalled: 볼 사진은 있는데 모두 일시 실패한 상태(사진이 원래 없거나 모두 영구 실패면 false)
  return { list, candidate, selected: pickPhoto([candidate], status), stalled: !paths.length && list.length > 0 };
}

// 뷰어에서 보던 사진의 위치. 경로로 찾고, 보던 사진이 목록에서 빠졌으면(영구 실패·삭제) 처음으로 돌아가지 않고 그 자리(마지막을 넘으면 마지막)에 머문다.
export function viewerIndex(photos: ViewerPhoto[], path: string | undefined, lastIndex: number): number {
  const found = photos.findIndex((p) => p.path === path);
  if (found >= 0) return found;
  return Math.max(0, Math.min(lastIndex, photos.length - 1));
}
