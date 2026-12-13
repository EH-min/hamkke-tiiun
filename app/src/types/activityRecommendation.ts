import type { Timestamp } from 'firebase/firestore';
import type { SituationCode } from '@/services/situation';

export type ActivityRecommendationType = 'observe' | 'imagine' | 'draw' | 'talk' | 'decorate';

// users/{uid}/cultivations/{cid}/activity_recommendations/{activityId}
export interface ActivityRecommendationDoc {
  status: 'suggested';
  source: 'gemini';
  cadence_slot: number; // 0부터 시작하는 추천 회차
  state_key?: string; // 만들 때의 지금 상태 '{display_step}.{situation|none}.{마지막 기록일|-}'. 이 값이 바뀌면 새 추천을 만든다 (05-agent.md)
  situation?: SituationCode; // 만들 때의 상황 코드. 해당 상황이 없으면 없음
  scheduled_date: string;
  activity_type: ActivityRecommendationType;
  title: string;
  description: string;
  child_question: string;
  created_at: Timestamp;
}
