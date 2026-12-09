import type { Timestamp } from 'firebase/firestore';

export type ActivityRecommendationType = 'observe' | 'imagine' | 'draw' | 'talk' | 'decorate';

// users/{uid}/cultivations/{cid}/activity_recommendations/{activityId}
export interface ActivityRecommendationDoc {
  status: 'suggested';
  source: 'gemini';
  cadence_slot: number; // 0부터 시작하는 추천 회차
  scheduled_date: string;
  activity_type: ActivityRecommendationType;
  title: string;
  description: string;
  child_question: string;
  created_at: Timestamp;
}
