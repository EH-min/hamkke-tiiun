import type { Timestamp } from 'firebase/firestore';
import type { ManagementScheduleType, PlantType, RoadmapStep } from './enums';

export interface GrowthScheduleItem {
  kind: 'growth';
  step: RoadmapStep;
  title: string;
  guides: string[];
  questions: string[];
}

export interface ManagementScheduleItem {
  kind: 'management';
  management_type: ManagementScheduleType;
  title: string;
  guides: string[];
  questions: string[];
}

export type CultivationScheduleItem = GrowthScheduleItem | ManagementScheduleItem;

// users/{uid}/cultivations/{cid}
export interface CultivationDoc {
  kit_id: string;
  crop_id: string;
  plant_name: string;
  plant_type: PlantType;
  planted_at: string;
  status: 'active' | 'done';
  current_step: RoadmapStep;
  step_done_at: Partial<Record<RoadmapStep, string>>;
  guide_index: number;
  schedule: CultivationScheduleItem[];
  harvested_at?: string;
  created_at: Timestamp;
}
