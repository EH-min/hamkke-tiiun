import type { Timestamp } from 'firebase/firestore';
import type { Tone } from './enums';

// users/{uid}
export interface UserDoc {
  child_name: string;
  call_name: string;
  child_age: number; // 정수 1~13 (01-decisions.md)
  tone: Tone;
  push_enabled: boolean;
  push_token?: string;
  consent_at: Timestamp;
  active_cultivation_id?: string;
  created_at: Timestamp;
}
