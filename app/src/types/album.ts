import type { Timestamp } from 'firebase/firestore';
import type { RoadmapStep } from './enums';

export interface AlbumCover {
  first: string;
  last: string;
}

export interface AlbumChapter {
  step: RoadmapStep | 'extra';
  record_ids: string[];
  first_date: string; // 'YYYY-MM-DD' KST
  last_date: string; // 'YYYY-MM-DD' KST
  child_photo?: string;
  child_text?: string;
  plant_photo?: string;
  plant_text?: string;
}

export interface AlbumDoc {
  status: 'building' | 'done' | 'failed';
  build_id: string;
  dispatch_status?: 'pending' | 'dispatched';
  dispatch_lease_until?: Timestamp;
  cover_child?: AlbumCover;
  cover_plant?: AlbumCover;
  plant_sequence?: string[];
  chapters: AlbumChapter[];
  created_at: Timestamp;
  done_at?: Timestamp;
}
