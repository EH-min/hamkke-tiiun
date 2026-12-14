import type { Timestamp } from 'firebase/firestore';
import type { SituationCode } from '@/services/situation';
import type { ManagementGuideMethod } from './cultivation';
import type {
  CareAction,
  CareAnswer,
  CareCheckType,
  CareLogState,
  CareLogType,
  CarePlanSource,
  CarePlanTrigger,
  CareQuestionType,
  CareTaskState,
  CareTaskType,
  RoadmapStep,
} from './enums';

// 2026-12-14 개인화 재배 가이드 개편. 03-data-model.md · 04-api.md와 같은 필드다.
// 서버 server/app/models.py의 Care* 모델과 같이 고친다.

// users/{uid}/cultivations/{cid}/care_logs/{entry_key}
export interface CareLogDoc {
  entry_key: string;
  entry_type: 'task' | 'answer';
  log_type?: CareLogType;
  state?: CareLogState;
  performed_date?: string;
  snooze_until?: string;
  previous_state?: 'done' | 'snoozed';
  question_type?: CareQuestionType;
  answer?: CareAnswer;
  answered_date?: string;
  source: 'user' | 'photo_confirm';
  record_id?: string;
  last_request_id: string;
  created_at: Timestamp;
  updated_at: Timestamp;
}

export interface CareTask {
  task_key: string;
  task_type: CareTaskType;
  state: CareTaskState;
  due_date?: string;
  headline: string;
  guide: string;
  reason?: string;
  child_question: string;
  method_title?: string;
  method?: ManagementGuideMethod;
  can_complete: boolean;
  push?: string;
  fact_ids: string[];
  source_url: string;
}

export interface CareUpcoming {
  task_key: string;
  task_type: CareTaskType;
  title: string;
  due_date?: string;
  when_text?: string;
  snoozed?: boolean;
}

export interface CareStatusLine {
  log_type: CareLogType;
  text: string;
  done_date?: string;
  can_undo: boolean;
}

export interface CareQuestionOption {
  answer: CareAnswer;
  label: string;
}

export interface CareQuestion {
  question_key: string;
  question_type: CareQuestionType;
  text: string;
  options: CareQuestionOption[];
  record_id?: string;
}

export interface CareCheckItem {
  text: string;
  fact_id: string;
  state: 'check' | 'done';
  done_date?: string;
}

export interface CareCheck {
  check_type: CareCheckType;
  title: string;
  reason: string;
  items: CareCheckItem[];
  source_url: string;
}

interface CarePlanFields {
  schema_version: 1;
  plan_date: string;
  source: CarePlanSource;
  trigger: CarePlanTrigger;
  input_hash: string;
  step: RoadmapStep;
  days_grown: number;
  situation?: SituationCode;
  today: CareTask;
  upcoming: CareUpcoming[];
  status_lines: CareStatusLine[];
  question?: CareQuestion;
  check?: CareCheck;
  path: string[];
}

// users/{uid}/cultivations/{cid}/care_plans/current
export interface CarePlanDoc extends CarePlanFields {
  computed_at: Timestamp;
}

// API 응답의 계획: computed_at만 ISO 8601 문자열
export interface CarePlan extends CarePlanFields {
  computed_at: string;
}

// POST /cultivations/{cid}/care-plan
export interface CarePlanResponse {
  plan: CarePlan;
}

// POST /cultivations/{cid}/care-actions
export interface CareActionRequest {
  request_id: string;
  action: CareAction;
  entry_key: string;
  performed_date?: string;
  snooze_until?: string;
  answer?: CareAnswer;
}

export type CareLogView = Omit<CareLogDoc, 'last_request_id' | 'created_at' | 'updated_at'>;

export interface CareActionResponse {
  entry: CareLogView;
  changed: boolean;
  replayed: boolean;
  plan?: CarePlan;
  plan_error?: 'CARE_PLAN_UNAVAILABLE';
}
