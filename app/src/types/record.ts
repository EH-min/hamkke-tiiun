import type { Timestamp } from 'firebase/firestore';
import type {
  Activity,
  CareSign,
  ChangeKind,
  ChildEmotion,
  ErrorCode,
  GrowthStage,
  Progress,
  RecordKind,
  RecordStatus,
  RetakeReason,
  RoadmapStep,
  StageSource,
  Subject,
} from './enums';

// users/{uid}/records/{rid}
export interface RecordDoc {
  cultivation_id: string;
  record_instance_id?: string;
  kind: RecordKind;
  record_date: string;
  status: RecordStatus;
  analysis_mode?: 'full' | 'free' | 'redraft';
  delete_pending?: boolean;
  /** Internal token preventing concurrent deletion attempts. */
  delete_claim?: string;
  delete_claim_until?: Timestamp;
  progress?: Progress;
  photos: Photo[];
  /** Storage paths queued for cleanup after the record save transaction. */
  photo_cleanup_pending?: { path: string; generation: string }[];
  /** Internal token preventing photo replacement while pending paths are deleted. */
  photo_cleanup_claim?: string;
  photo_cleanup_claim_until?: Timestamp;
  cover_index?: number;
  draft_text?: string;
  final_text?: string;
  stage?: GrowthStage;
  stage_confidence?: number;
  stage_reason?: string;
  stage_source?: StageSource;
  step?: RoadmapStep;
  activities?: Activity[];
  mood?: string;
  retake_reason?: RetakeReason;
  retake_tip?: string;
  change?: RecordChange;
  care_note?: CareNote;
  redraft_count: number;
  analysis_run: number;
  error?: ErrorCode;
  analysis?: object;
  created_at: Timestamp;
  updated_at: Timestamp;
  saved_at?: Timestamp;
}

// 지난 기록과 비교. kind·text·confidence는 셋 다 있거나 셋 다 없다
export interface RecordChange {
  prev_record_id: string;
  prev_record_date: string;
  prev_photo_path: string;
  photo_index: number;
  kind?: ChangeKind;
  text?: string;
  confidence?: number;
}

// 관찰 메모. 보이는 모습만, 원인·처방 없음
export interface CareNote {
  sign: CareSign;
  text: string;
  confidence: number;
}

export interface Photo {
  index: number;
  generation?: string;
  photo_id: string;
  path: string;
  usable?: boolean;
  reason?: RetakeReason;
  relevant?: boolean;
  subject?: Subject;
  child_emotion?: ChildEmotion;
  plant_closeup?: boolean;
  sharpness?: number;
  brightness?: number;
  description?: string;
}
