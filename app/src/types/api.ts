import type { RoadmapStep } from './enums';
import type { Photo } from './record';

export interface CreateCultivationRequest {
  kit_id: string;
  planted_at: string;
}

export interface CreateCultivationResponse {
  cultivation_id: string;
}

export type UploadedPhoto = Pick<Photo, 'photo_id' | 'path'>;

export interface CreateRecordRequest {
  record_id: string;
  record_date?: string;
  photos: UploadedPhoto[];
}

export interface CreateRecordResponse {
  record_id: string;
}

export interface SaveRecordRequest {
  final_text: string;
  cover_index: number;
  step?: RoadmapStep;
}

// Shared by /free and /redraft.
export interface AnalysisRunRequest {
  expected_run: number;
}

export interface RetryRecordRequest extends AnalysisRunRequest {
  photos?: UploadedPhoto[];
}

export interface AnalyzeRecordTask {
  uid: string;
  record_id: string;
  mode: 'full' | 'free' | 'redraft';
  run: number;
}

export interface BuildAlbumTask {
  uid: string;
  cultivation_id: string;
  build_id: string;
}

// Used by /cultivations/{cid}/complete, /tasks/daily-push, and /tasks/cleanup.
export type EmptyRequest = Record<string, never>;

export interface ApiErrorDetail {
  code: string;
  message: string;
}

export interface ApiErrorResponse {
  error: ApiErrorDetail;
}
export interface KitRecommendationRequest {
  plant_type: 'leafy' | 'herb' | 'flower' | 'fruiting' | 'any';
  activity: 'taste' | 'smell' | 'photograph';
  support: 'simple' | 'flexible';
}

export interface KitRecommendationResponse {
  recommendations: { kit_id: string; reason: string }[];
}
