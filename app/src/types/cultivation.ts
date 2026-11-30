import type { Timestamp } from 'firebase/firestore';
import type { PlantType, RoadmapStep } from './enums';

// users/{uid}/cultivations/{cid}
export interface CultivationDoc {
  kit_id: string;
  plant_name: string;
  plant_type: PlantType;
  planted_at: string;
  status: 'active' | 'done';
  current_step: RoadmapStep;
  step_done_at: Partial<Record<RoadmapStep, string>>;
  guide_index: number;
  harvested_at?: string;
  created_at: Timestamp;
}
