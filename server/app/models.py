"""Shared Firestore documents and API payloads from docs/03 and docs/04."""

from datetime import date
from typing import Annotated, Literal, Self, TypeVar

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)
from pydantic.json_schema import SkipJsonSchema

RecordStatus = Literal["analyzing", "needs_retake", "draft", "saved", "failed"]
Progress = Literal["checking", "reading", "writing"]
RecordKind = Literal["roadmap", "free"]
GrowthStage = Literal["no_sprout", "sprout", "leaf_growth", "harvest_bloom"]
RoadmapStep = Literal["plant", "wait", "sprout", "leaf", "harvest"]
ManagementScheduleType = Literal["thinning", "support"]
Activity = Literal["plant", "water_nutrient", "thinning", "observe", "harvest_taste", "other"]
RetakeReason = Literal["BLURRY", "TOO_DARK", "TOO_BRIGHT", "UNSAFE", "IRRELEVANT"]
Subject = Literal["child", "plant", "both"]
ChildEmotion = Literal["joy", "surprise", "neutral", "unknown"]
PlantType = Literal["leafy", "herb", "flower", "fruiting"]
Tone = Literal["parent", "child"]
StageSource = Literal["ai", "parent", "date"]
ActivityRecommendationType = Literal["observe", "imagine", "draw", "talk", "decorate"]
ErrorCode = Literal["AI_BLOCKED", "AI_ERROR", "TIMEOUT", "INTERNAL", "CONSENT_REQUIRED"]
ChangeKind = Literal["sprouted", "more_leaves", "grew", "flowered", "similar"]
CareSign = Literal["brown_tips", "yellowing", "drooping", "white_spots"]
# 2026-12-14 개인화 재배 가이드 개편 (05-agent.md "재배 관리 그래프")
CareTaskType = Literal["weekly_care", "thinning", "extension_pole", "germination_check", "harvest_check", "observe"]
CareLogType = Literal["weekly_care", "thinning", "extension_pole", "water_refill"]
CareLogState = Literal["done", "snoozed", "canceled"]
CareTaskState = Literal["due", "overdue", "observe"]
CareQuestionType = Literal["confirm_thinning", "confirm_weekly_care", "extension_height"]
CareAnswer = Literal["yes", "no", "unsure"]
CareCheckType = Literal["germination_delay", "growth_stall", "care_sign"]
CarePlanSource = Literal["care_graph", "rules_fallback"]
CarePlanTrigger = Literal[
    "cultivation_created", "home", "care_action", "record_saved", "record_deleted", "daily_push",
]
CareAction = Literal["done", "snooze", "undo", "answer"]


def _validate_calendar_date(value: str) -> str:
    date.fromisoformat(value)
    return value


KstDate = Annotated[
    str,
    Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"),
    AfterValidator(_validate_calendar_date),
]
PhotoScore = Annotated[float, Field(ge=0, le=1)]
AnalysisRun = Annotated[int, Field(ge=1)]

T = TypeVar("T")
# None represents an absent field in Python and is omitted from dumps.
Omittable = Annotated[T | SkipJsonSchema[None], Field(exclude_if=lambda value: value is None)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    @field_validator("*", mode="after")
    @classmethod
    def _reject_explicit_null(cls, value: object) -> object:
        if value is None:
            raise ValueError("Omit the field instead of passing null")
        return value


class KitRecommendationAcknowledgment(_Model):
    notice_version: str = Field(min_length=1, max_length=32)


class KitRecommendationRequest(_Model):
    plant_type: Literal["leafy", "herb", "flower", "fruiting", "any"]
    activity: Literal["taste", "smell", "photograph"]
    support: Literal["simple", "flexible"]


class RecommendedKit(_Model):
    kit_id: str
    reason: str = Field(min_length=1, max_length=160)


class KitRecommendationResponse(_Model):
    recommendations: list[RecommendedKit] = Field(min_length=1, max_length=3)


class UserDoc(_Model):
    child_name: str
    call_name: str
    child_age: int = Field(ge=1, le=13)
    tone: Tone
    push_enabled: bool
    push_token: Omittable[str] = None
    consent_at: AwareDatetime
    active_cultivation_id: Omittable[str] = None
    created_at: AwareDatetime


class GrowthScheduleItem(_Model):
    kind: Literal["growth"]
    step: RoadmapStep
    title: str
    guides: list[str]
    questions: list[str]


class ManagementGuideMethod(_Model):
    steps: list[str] = Field(min_length=1)
    image_url: Omittable[str] = None
    image_alt: Omittable[str] = None
    source_url: str


class ManagementScheduleItem(_Model):
    kind: Literal["management"]
    management_type: ManagementScheduleType
    title: str
    guides: list[str]
    questions: list[str]
    method: Omittable[ManagementGuideMethod] = None


CultivationScheduleItem = Annotated[
    GrowthScheduleItem | ManagementScheduleItem,
    Field(discriminator="kind"),
]


class CultivationDoc(_Model):
    kit_id: str
    crop_id: str
    plant_name: str
    plant_type: PlantType
    planted_at: KstDate
    status: Literal["active", "done", "ended"]
    current_step: RoadmapStep
    step_done_at: dict[RoadmapStep, KstDate]
    guide_index: int
    schedule: list[CultivationScheduleItem]
    harvested_at: Omittable[KstDate] = None
    ended_at: Omittable[KstDate] = None
    end_cleanup_pending: Omittable[bool] = None
    created_at: AwareDatetime


# 2026-12-13 개편: long_gap을 없애고 nutrient_day·leaf_growing·harvest_check를 더했다 (05-agent.md "지금 상태").
# 개편 전에 저장된 추천 문서에는 long_gap이 남아 있을 수 있어 읽을 때만 허용한다.
SituationCode = Literal[
    "waiting_early", "waiting", "waiting_long", "just_sprouted", "thinning_check",
    "nutrient_day", "leaf_growing", "harvest_check", "long_gap",
]


class ActivityRecommendationDoc(_Model):
    status: Literal["suggested"]
    source: Literal["gemini"]
    cadence_slot: int = Field(ge=0)
    scheduled_date: KstDate
    state_key: Omittable[str] = None  # 만들 때의 지금 상태. 바뀌면 새 추천을 만든다 (05-agent.md)
    situation: Omittable[SituationCode] = None
    activity_type: ActivityRecommendationType
    title: str = Field(min_length=2, max_length=60)
    description: str = Field(min_length=5, max_length=300)
    child_question: str = Field(min_length=2, max_length=120)
    created_at: AwareDatetime


class CareLogDoc(_Model):
    """users/{uid}/cultivations/{cid}/care_logs/{entry_key}. 할 일·질문 하나에 문서 하나."""

    entry_key: str = Field(pattern=r"^[A-Za-z0-9_-]{1,160}$")
    entry_type: Literal["task", "answer"]
    log_type: Omittable[CareLogType] = None
    state: Omittable[CareLogState] = None
    performed_date: Omittable[KstDate] = None
    snooze_until: Omittable[KstDate] = None
    previous_state: Omittable[Literal["done", "snoozed"]] = None
    question_type: Omittable[CareQuestionType] = None
    answer: Omittable[CareAnswer] = None
    answered_date: Omittable[KstDate] = None
    source: Literal["user", "photo_confirm"]
    record_id: Omittable[str] = None
    # 이 기록에 적용한 요청 id, 오래된 것부터 최대 20개. 늦게 온 재전송이 되돌리기를 덮어쓰지 않게 한다
    request_ids: list[str] = Field(min_length=1, max_length=20)
    created_at: AwareDatetime
    updated_at: AwareDatetime

    @model_validator(mode="after")
    def _check_entry_type(self) -> Self:
        if self.entry_type == "task":
            if self.log_type is None or self.state is None:
                raise ValueError("task entries need log_type and state")
            if self.question_type is not None or self.answer is not None:
                raise ValueError("task entries cannot carry an answer")
        elif self.question_type is None or self.answer is None or self.answered_date is None:
            raise ValueError("answer entries need question_type, answer, and answered_date")
        return self


class CareTask(_Model):
    task_key: str
    task_type: CareTaskType
    state: CareTaskState
    due_date: Omittable[KstDate] = None
    headline: str = Field(min_length=1, max_length=60)
    guide: str = Field(min_length=1, max_length=200)
    reason: Omittable[str] = None
    child_question: str
    method_title: Omittable[str] = None
    method: Omittable[ManagementGuideMethod] = None
    can_complete: bool
    push: Omittable[str] = None
    fact_ids: list[str]
    source_url: str


class CareUpcoming(_Model):
    task_key: str
    task_type: CareTaskType
    title: str
    due_date: Omittable[KstDate] = None
    when_text: Omittable[str] = None
    snoozed: Omittable[bool] = None


class CareStatusLine(_Model):
    log_type: CareLogType
    text: str
    done_date: Omittable[KstDate] = None
    entry_key: Omittable[str] = None
    can_undo: bool

    @model_validator(mode="after")
    def _check_entry_key(self) -> Self:
        if (self.done_date is not None or self.can_undo) and self.entry_key is None:
            raise ValueError("status lines with a log need entry_key")
        return self


class CareQuestionOption(_Model):
    answer: CareAnswer
    label: str


class CareQuestion(_Model):
    question_key: str
    question_type: CareQuestionType
    text: str
    options: list[CareQuestionOption] = Field(min_length=2, max_length=3)
    record_id: Omittable[str] = None


class CareCheckItem(_Model):
    text: str
    fact_id: str
    state: Literal["check", "done"]
    done_date: Omittable[KstDate] = None


class CareCheck(_Model):
    check_type: CareCheckType
    title: str
    reason: str
    items: list[CareCheckItem] = Field(min_length=1)
    source_url: str


class CarePlan(_Model):
    """care_plans/current 문서와 API 응답의 계획. 문서의 computed_at은 Timestamp로 저장한다."""

    schema_version: Literal[1]
    plan_date: KstDate
    source: CarePlanSource
    trigger: CarePlanTrigger
    input_hash: str
    step: RoadmapStep
    days_grown: int = Field(ge=0)
    situation: Omittable[SituationCode] = None
    today: CareTask
    upcoming: list[CareUpcoming] = Field(max_length=2)
    status_lines: list[CareStatusLine] = Field(max_length=3)
    question: Omittable[CareQuestion] = None
    check: Omittable[CareCheck] = None
    path: list[str]
    computed_at: AwareDatetime


CarePlanDoc = CarePlan


class UploadedPhoto(_Model):
    photo_id: str
    path: str


class Photo(UploadedPhoto):
    index: int
    generation: Omittable[str] = None
    usable: Omittable[bool] = None
    reason: Omittable[RetakeReason] = None
    relevant: Omittable[bool] = None
    subject: Omittable[Subject] = None
    child_emotion: Omittable[ChildEmotion] = None
    plant_closeup: Omittable[bool] = None
    sharpness: Omittable[PhotoScore] = None
    brightness: Omittable[PhotoScore] = None
    description: Omittable[str] = None


class RecordChange(_Model):
    prev_record_id: str
    prev_record_date: KstDate
    prev_photo_path: str
    photo_index: int = Field(ge=0, le=4)
    kind: Omittable[ChangeKind] = None
    text: Omittable[str] = None
    confidence: Omittable[PhotoScore] = None

    @model_validator(mode="after")
    def _validate_result_fields(self) -> Self:
        present = [self.kind is not None, self.text is not None, self.confidence is not None]
        if any(present) and not all(present):
            raise ValueError("kind, text and confidence must be set together")
        return self


class CareNote(_Model):
    sign: CareSign
    text: str = Field(min_length=1)
    confidence: PhotoScore


class RecordDoc(_Model):
    cultivation_id: str
    record_instance_id: Omittable[str] = None
    kind: RecordKind
    record_date: KstDate
    status: RecordStatus
    analysis_mode: Omittable[Literal["full", "free", "redraft"]] = None
    delete_pending: bool = False
    delete_claim: Omittable[str] = None
    progress: Omittable[Progress] = None
    photos: list[Photo] = Field(min_length=1, max_length=5)
    photo_cleanup_pending: Omittable[list[dict[str, str]]] = None
    photo_cleanup_claim: Omittable[str] = None
    photo_cleanup_claim_until: Omittable[AwareDatetime] = None
    delete_claim_until: Omittable[AwareDatetime] = None
    cover_index: Omittable[int] = None
    draft_text: Omittable[str] = None
    final_text: Omittable[str] = None
    stage: Omittable[GrowthStage] = None
    stage_confidence: Omittable[PhotoScore] = None
    stage_reason: Omittable[str] = None
    stage_source: Omittable[StageSource] = None
    step: Omittable[RoadmapStep] = None
    activities: Omittable[list[Activity]] = None
    mood: Omittable[str] = None
    retake_reason: Omittable[RetakeReason] = None
    retake_tip: Omittable[str] = None
    change: Omittable[RecordChange] = None
    care_note: Omittable[CareNote] = None
    redraft_count: int = Field(ge=0, le=3)
    analysis_run: AnalysisRun
    error: Omittable[ErrorCode] = None
    analysis: Omittable[dict[str, object]] = None
    created_at: AwareDatetime
    updated_at: AwareDatetime
    saved_at: Omittable[AwareDatetime] = None

    @model_validator(mode="after")
    def _validate_state_fields(self) -> Self:
        if self.progress is not None and self.status != "analyzing":
            raise ValueError("progress is only allowed when status is analyzing")
        if self.step is not None and self.kind == "free":
            raise ValueError("step is not allowed when kind is free")
        if self.change is not None and self.kind == "free":
            raise ValueError("change is not allowed when kind is free")
        if self.care_note is not None and self.kind == "free":
            raise ValueError("care_note is not allowed when kind is free")
        return self


class AlbumCover(_Model):
    first: str
    last: str


class AlbumChapter(_Model):
    step: RoadmapStep | Literal["extra"]
    record_ids: list[str]
    first_date: KstDate
    last_date: KstDate
    child_photo: Omittable[str] = None
    child_text: Omittable[str] = None
    plant_photo: Omittable[str] = None
    plant_text: Omittable[str] = None

    @model_validator(mode="after")
    def _validate_dates(self) -> Self:
        if self.first_date > self.last_date:
            raise ValueError("first_date must not be after last_date")
        return self


class AlbumDoc(_Model):
    status: Literal["building", "done", "failed"]
    build_id: str
    dispatch_status: Omittable[Literal["pending", "dispatched"]] = None
    dispatch_lease_until: Omittable[AwareDatetime] = None
    cover_child: Omittable[AlbumCover] = None
    cover_plant: Omittable[AlbumCover] = None
    plant_sequence: Omittable[list[str]] = None
    chapters: list[AlbumChapter]
    created_at: AwareDatetime
    done_at: Omittable[AwareDatetime] = None


class CreateCultivationRequest(_Model):
    kit_id: str
    planted_at: KstDate


class CreateCultivationResponse(_Model):
    cultivation_id: str


UploadBatch = Annotated[list[UploadedPhoto], Field(min_length=1, max_length=5)]


class CreateRecordRequest(_Model):
    record_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    record_date: Omittable[KstDate] = None
    photos: UploadBatch

class CreateRecordResponse(_Model):
    record_id: str


class SaveRecordRequest(_Model):
    final_text: str
    cover_index: int = Field(ge=0)
    step: Omittable[RoadmapStep] = None


class AnalysisRunRequest(_Model):
    expected_run: AnalysisRun


class RetryRecordRequest(AnalysisRunRequest):
    photos: Omittable[UploadBatch] = None


class AnalyzeRecordTask(_Model):
    uid: str
    record_id: str
    record_instance_id: str
    mode: Literal["full", "free", "redraft"]
    run: AnalysisRun


class BuildAlbumTask(_Model):
    uid: str
    cultivation_id: str
    build_id: str


class DeleteAccountTask(_Model):
    uid: str
    deletion_id: str


class CarePlanResponse(_Model):
    plan: CarePlan


class CareActionRequest(_Model):
    request_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    action: CareAction
    entry_key: str = Field(pattern=r"^[A-Za-z0-9_-]{1,160}$")
    performed_date: Omittable[KstDate] = None
    snooze_until: Omittable[KstDate] = None
    answer: Omittable[CareAnswer] = None

    @model_validator(mode="after")
    def _check_action_fields(self) -> Self:
        if self.performed_date is not None and self.action != "done":
            raise ValueError("performed_date is only for done")
        if self.snooze_until is not None and self.action != "snooze":
            raise ValueError("snooze_until is only for snooze")
        if (self.answer is not None) != (self.action == "answer"):
            raise ValueError("answer is required for answer and forbidden otherwise")
        return self


class CareLogView(_Model):
    entry_key: str
    entry_type: Literal["task", "answer"]
    log_type: Omittable[CareLogType] = None
    state: Omittable[CareLogState] = None
    performed_date: Omittable[KstDate] = None
    snooze_until: Omittable[KstDate] = None
    previous_state: Omittable[Literal["done", "snoozed"]] = None
    question_type: Omittable[CareQuestionType] = None
    answer: Omittable[CareAnswer] = None
    answered_date: Omittable[KstDate] = None
    source: Literal["user", "photo_confirm"]
    record_id: Omittable[str] = None


class CareActionResponse(_Model):
    entry: CareLogView
    changed: bool
    replayed: bool
    plan: Omittable[CarePlan] = None
    plan_error: Omittable[Literal["CARE_PLAN_UNAVAILABLE"]] = None


class EmptyRequest(_Model):
    """Body for complete, end, daily-push, and cleanup."""


class ApiErrorDetail(_Model):
    code: str
    message: str


class ApiErrorResponse(_Model):
    error: ApiErrorDetail
