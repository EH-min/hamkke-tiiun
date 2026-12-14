import type { ActivityRecommendationType } from './activityRecommendation';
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

// POST /kit-recommendations (04-api.md, server/app/models.py KitRecommendation*)
export type RecommendPlantType = 'leafy' | 'herb' | 'flower' | 'fruiting' | 'any';
export type RecommendActivity = 'taste' | 'smell' | 'photograph';
export type RecommendSupport = 'simple' | 'flexible';

export interface KitRecommendationRequest {
  plant_type: RecommendPlantType;
  activity: RecommendActivity;
  support: RecommendSupport;
}

export interface RecommendedKit {
  kit_id: string;
  reason: string;
}

export interface KitRecommendationResponse {
  recommendations: RecommendedKit[];
}

/** POST /kit-recommendations/acknowledgment 본문. 204로 답한다. */
export interface KitRecommendationAcknowledgment {
  notice_version: string;
}

/** POST /cultivations/{cid}/activity-recommendations 응답의 활동 (04-api.md). 서버가 회차별로 한 번만 만들어 저장한다. */
export interface FamilyActivity {
  activityId: string; // 'slot-0'처럼 회차마다 하나
  activityType: ActivityRecommendationType;
  title: string;
  description: string;
  childQuestion: string;
  scheduledDate: string; // 'YYYY-MM-DD' KST
}

/** 추천이면 suggested와 활동, 심은 날이 아직 오지 않았으면 not_due와 다음 추천일. */
export type ActivityRecommendationResponse = { status: 'suggested'; activity: FamilyActivity } | { status: 'not_due'; nextSuggestedDate: string };

// Used by /cultivations/{cid}/complete, /cultivations/{cid}/end, /tasks/daily-push, and /tasks/cleanup.
export type EmptyRequest = Record<string, never>;

export interface CultivationHelpRequest {
  question: string;
}

export interface CultivationHelpSource {
  title: string;
  url: string;
}

export interface CultivationHelpResponse {
  status: 'answered' | 'insufficient_evidence';
  answer: string;
  sources: CultivationHelpSource[];
}

export interface ApiErrorDetail {
  code: string;
  message: string;
}

export interface ApiErrorResponse {
  error: ApiErrorDetail;
}
