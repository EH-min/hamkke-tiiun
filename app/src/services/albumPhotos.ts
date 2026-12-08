import { showable } from '@/services/records';
import type { AlbumChapter } from '@/types/album';
import type { RecordDoc } from '@/types/record';

// 앨범 챕터의 사진 전체 열기(뷰어)에 넣을 사진 한 장
export type ViewerPhoto = { path: string; date?: string };

/**
 * 챕터에 묶인 기록(record_ids)의 사진을 날짜순으로 모두 모은다.
 * 삭제 중인 기록, 쓸 수 없는 사진(usable:false), 안전 검사에 걸린 사진은 뺀다. 같은 경로는 한 번만 넣는다.
 * 기록을 아직 못 읽었으면(records가 null) 대표 사진 하나만 돌려줘서, 이미 보이는 사진은 바로 열 수 있다.
 * 대표 사진이 기록 목록에 없으면(기록이 지워진 경우 등) 맨 앞에 넣는다.
 */
export function chapterPhotoList(records: { id: string; data: RecordDoc }[] | null, chapter: AlbumChapter, repPath: string | undefined): ViewerPhoto[] {
  const out: ViewerPhoto[] = [];
  const seen = new Set<string>();
  const add = (path: string, date?: string) => {
    if (seen.has(path)) return;
    seen.add(path);
    out.push({ path, date });
  };
  if (records) {
    const ids = new Set(chapter.record_ids);
    const mine = records
      .filter((r) => ids.has(r.id) && !r.data.delete_pending)
      .sort((a, b) => a.data.record_date.localeCompare(b.data.record_date) || a.data.created_at.toMillis() - b.data.created_at.toMillis());
    for (const r of mine) {
      for (const p of [...r.data.photos].sort((a, b) => a.index - b.index)) {
        if (p.usable !== false && showable(p)) add(p.path, r.data.record_date);
      }
    }
  }
  if (repPath && !seen.has(repPath)) out.unshift({ path: repPath });
  return out;
}
