"""Shared Firestore documents and API payloads from docs/03 and docs/04."""

from datetime import date
from typing import Annotated, Literal, Self, TypeVar

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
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


class CultivationHelpRequest(_Model):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class CultivationHelpSource(_Model):
    title: str
    url: str


class CultivationHelpResponse(_Model):
    status: Literal["answered", "insufficient_evidence"]
    answer: str
    sources: list[CultivationHelpSource]


class EmptyRequest(_Model):
    """Body for complete, end, daily-push, and cleanup."""


class ApiErrorDetail(_Model):
    code: str
    message: str


class ApiErrorResponse(_Model):
    error: ApiErrorDetail
