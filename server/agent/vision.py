import io
import json
import logging
from pathlib import Path
from typing import Literal

import numpy as np
from google.cloud import vision
from PIL import Image, ImageOps
from pydantic import BaseModel, Field

from app.models import Activity, CareSign, ChangeKind, GrowthStage
from app.services import timing
from app.services.gemini import get_gemini_client, get_gemini_model
from google.genai import types


logger = logging.getLogger(__name__)


class PhotoObservation(BaseModel):
    index: int = Field(ge=0)
    relevant: bool
    subject: Literal["child", "plant", "both"]
    plant_closeup: bool
    description: str = Field(max_length=240)


class ChangeAnalysis(BaseModel):
    kind: ChangeKind
    text: str = Field(min_length=1, max_length=80)
    confidence: float = Field(ge=0, le=1)


class CareNoteAnalysis(BaseModel):
    sign: CareSign
    text: str = Field(min_length=1, max_length=120)
    confidence: float = Field(ge=0, le=1)


class PhotoAnalysis(BaseModel):
    relevant_any: bool
    growth_stage: GrowthStage
    stage_confidence: float = Field(ge=0, le=1)
    stage_reason: str = Field(min_length=1, max_length=80)  # 스키마는 넉넉하게 둔다. 화면용 길이(40자 이내)는 분석 뒤에 graph.py가 검사하고, 길면 이 이유만 생략한다
    change: ChangeAnalysis | None = None
    care_note: CareNoteAnalysis | None = None
    activities: list[Activity]
    photos: list[PhotoObservation]


class DiaryDraft(BaseModel):
    lines: list[str]


class SafetyBlockedError(Exception):
    pass


def _thresholds() -> dict:
    path = Path(__file__).resolve().parents[1] / "config" / "thresholds.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _is_blocked_reason(value: object) -> bool:
    upper = str(value).upper()
    return "SAFETY" in upper or "BLOCKLIST" in upper or "PROHIBITED_CONTENT" in upper


def _safety_blocked(exc: Exception) -> bool:
    return _is_blocked_reason(exc)


def _response_safety_blocked(response: object) -> bool:
    feedback = getattr(response, "prompt_feedback", None)
    reason = getattr(feedback, "block_reason", None)
    if reason is not None:
        normalized = str(reason).upper()
        if normalized not in {"", "0"} and not normalized.endswith("UNSPECIFIED"):
            return True
    candidates = getattr(response, "candidates", None) or []
    if candidates:
        finish_reason = getattr(candidates[0], "finish_reason", None)
        if finish_reason is not None and _is_blocked_reason(finish_reason):
            return True
    return False


def inspect_image(image_bytes: bytes) -> tuple[float, float]:
    image = ImageOps.exif_transpose(Image.open(io.BytesIO(image_bytes))).convert("L")
    image.thumbnail((320, 320))
    pixels = np.asarray(image, dtype=np.float32)
    laplacian = (
        -4 * pixels
        + np.roll(pixels, 1, axis=0)
        + np.roll(pixels, -1, axis=0)
        + np.roll(pixels, 1, axis=1)
        + np.roll(pixels, -1, axis=1)
    )
    variance = float(laplacian.var())
    sharpness = variance / (variance + 500.0)
    brightness = float(pixels.mean() / 255.0)
    return sharpness, brightness


def sanitize_image(image_bytes: bytes, path: str) -> bytes:
    image_format = "PNG" if path.lower().endswith(".png") else "JPEG"
    save_kwargs: dict[str, object] = {}
    with Image.open(io.BytesIO(image_bytes)) as source:
        image = ImageOps.exif_transpose(source)
        if image_format == "PNG" and image.mode.startswith("I"):
            if "transparency" in image.info:
                save_kwargs["transparency"] = image.info["transparency"]
        elif image_format == "PNG" and (image.mode == "P" or "transparency" in image.info):
            image = image.convert("RGBA")
        elif image_format == "JPEG" and image.mode not in {"RGB", "L"}:
            image = image.convert("RGB")
        # 픽셀 배열로 새 이미지를 만들어 EXIF·PNG 텍스트 청크·ICC 프로필 등 메타데이터를 남기지 않는다.
        clean = Image.fromarray(np.asarray(image))
    output = io.BytesIO()
    clean.save(output, format=image_format, **save_kwargs)
    return output.getvalue()


def assess_photo_quality(
    client: vision.ImageAnnotatorClient, image_bytes: bytes, thresholds: dict
) -> tuple[str | None, float, float]:
    with timing.span("image_inspect"):
        sharpness, brightness = inspect_image(image_bytes)
    if assess_safe_search(client, image_bytes):
        reason = "UNSAFE"
    elif brightness < thresholds["min_brightness"]:
        reason = "TOO_DARK"
    elif brightness > thresholds["max_brightness"]:
        reason = "TOO_BRIGHT"
    elif sharpness < thresholds["min_sharpness"]:
        reason = "BLURRY"
    else:
        reason = None
    return reason, sharpness, brightness


def assess_safe_search(client: vision.ImageAnnotatorClient, image_bytes: bytes) -> bool:
    with timing.span("vision_safe_search"):
        response = client.safe_search_detection(image=vision.Image(content=image_bytes))
    if response.error.message:
        raise RuntimeError(response.error.message)
    annotation = response.safe_search_annotation
    very_likely = vision.Likelihood.VERY_LIKELY
    return any(
        value == very_likely
        for value in (annotation.adult, annotation.violence, annotation.racy)
    )


def detect_emotion(client: vision.ImageAnnotatorClient, image_bytes: bytes) -> str | None:
    with timing.span("vision_face"):
        response = client.face_detection(image=vision.Image(content=image_bytes))
    if response.error.message:
        logger.warning("Cloud Vision face detection failed: %s", response.error.message)
        return None
    faces = response.face_annotations
    if not faces:
        return None
    likely = vision.Likelihood.LIKELY
    if any(face.joy_likelihood >= likely for face in faces):
        return "joy"
    if any(face.surprise_likelihood >= likely for face in faces):
        return "surprise"
    return "neutral"


def understand_photos(
    photos: list[dict],
    plant_name: str,
    image_bytes: dict[int, bytes],
    comparison_photo: dict | None = None,
    comparison_image_bytes: bytes | None = None,
) -> PhotoAnalysis:
    prompt_path = Path(__file__).resolve().parent / "prompts" / "understand.txt"
    prompt = prompt_path.read_text(encoding="utf-8").format(plant_name=plant_name)
    contents: list[object] = [prompt]
    for photo in photos:
        contents.extend([
            f"Current photo, index {photo['index']}:",
            types.Part.from_bytes(
                data=image_bytes[photo["index"]],
                mime_type="image/png" if photo["path"].lower().endswith(".png") else "image/jpeg",
            ),
        ])
    if comparison_photo is not None and comparison_image_bytes is not None:
        contents.extend([
            f"Previous saved record photo, date {comparison_photo['record_date']}; use it only to compare plant growth, not as a current photo:",
            types.Part.from_bytes(
                data=comparison_image_bytes,
                mime_type=(
                    "image/png"
                    if comparison_photo["path"].lower().endswith(".png")
                    else "image/jpeg"
                ),
            ),
        ])
    contents.append(
        "Return photo observations only for current photos, with their supplied indices. "
        "The previous record photo is not part of the current photos."
    )
    timing.annotate_lazy(lambda: {
        "image_count": sum(isinstance(part, types.Part) for part in contents),
        "image_bytes_total": sum(len(part.inline_data.data) for part in contents if isinstance(part, types.Part)),
    })
    try:
        response = get_gemini_client().models.generate_content(
            model=get_gemini_model(),
            contents=contents,
            config=types.GenerateContentConfig(
                temperature=0.1,
                response_mime_type="application/json",
                response_schema=PhotoAnalysis,
            ),
        )
        timing.record_usage(response)
    except Exception as exc:
        if _safety_blocked(exc):
            raise SafetyBlockedError("The image request was blocked by the model safety filter.") from exc
        raise
    if _response_safety_blocked(response):
        raise SafetyBlockedError("The image request was blocked by the model safety filter.")
    if response.parsed is not None:
        return response.parsed
    raise ValueError("Gemini returned no structured photo analysis.")


def draft_diary(
    analysis: dict,
    tone: str,
    step: str,
    parent_context: str,
    recent_diaries: list[str],
    retry_feedback: str = "",
    facts: dict[str, str] | None = None,
    prompt_path: Path | None = None,
    guide: dict | None = None,
) -> str:
    # prompt_path는 평가 스크립트가 개선 전 프롬프트와 비교할 때만 넘긴다
    prompt_path = prompt_path or Path(__file__).resolve().parent / "prompts" / "write_draft.txt"
    prompt = prompt_path.read_text(encoding="utf-8").format(
        tone="아이 시점" if tone == "child" else "보호자 시점",
        analysis=json.dumps(analysis, ensure_ascii=False),
        step=step,
        parent_context=parent_context or "없음",
        recent_diaries=json.dumps(recent_diaries, ensure_ascii=False),
        retry_feedback=retry_feedback or "없음",
        facts=json.dumps(facts or {}, ensure_ascii=False),
        # 장면별 작성 안내(graph.draft_guide). 개선 전 프롬프트에는 {guide} 칸이 없어 무시된다
        guide=json.dumps(guide or {}, ensure_ascii=False),
    )
    try:
        response = get_gemini_client().models.generate_content(
            model=get_gemini_model(),
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=0.3,
                response_mime_type="application/json",
                response_schema=DiaryDraft,
            ),
        )
        timing.record_usage(response)
    except Exception as exc:
        if _safety_blocked(exc):
            raise SafetyBlockedError("The diary request was blocked by the model safety filter.") from exc
        raise
    if _response_safety_blocked(response):
        raise SafetyBlockedError("The diary request was blocked by the model safety filter.")
    if response.parsed is not None:
        return "\n".join(response.parsed.lines)
    return ""


def quality_thresholds() -> dict:
    return _thresholds()
