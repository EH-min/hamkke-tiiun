"""Run labeled photo evaluations without writing to Firestore or Storage."""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
sys.path.insert(0, str(SERVER))

from google.cloud import vision  # noqa: E402

from agent.vision import (  # noqa: E402
    assess_safe_search,
    detect_emotion,
    draft_diary,
    inspect_image,
    quality_thresholds,
    sanitize_image,
    understand_photos,
)


LABEL_COLUMNS = {
    "file",
    "source",
    "split",
    "plant_type",
    "growth_stage",
    "activities",
    "usable",
    "reason",
    "relevant",
    "subject",
    "care_sign",
    "note",
}
CHANGE_COLUMNS = {"prev_file", "file", "kind", "source", "split", "note"}
STEP_FOR_STAGE = {
    "no_sprout": "싹 기다리기",
    "sprout": "새싹 만나기",
    "leaf_growth": "잎이 자라요",
    "harvest_bloom": "수확",
}


def _read_csv(path: Path, required: set[str]) -> list[dict[str, str]]:
    if not path.is_file():
        raise ValueError(f"Missing label file: {path}")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        columns = set(reader.fieldnames or [])
        missing = required - columns
        if missing:
            raise ValueError(f"{path.name} is missing columns: {', '.join(sorted(missing))}")
        return [dict(row) for row in reader]


def _image_path(images_dir: Path, filename: str) -> Path:
    candidate = (images_dir / filename).resolve()
    if not candidate.is_relative_to(images_dir.resolve()):
        raise ValueError("Image filenames must stay inside the image directory")
    if not candidate.is_file():
        raise ValueError(f"Evaluation image is missing: {filename}")
    return candidate


def _bool(value: str, *, field: str, filename: str) -> bool | None:
    normalized = (value or "").strip().lower()
    if not normalized:
        return None
    if normalized in {"true", "1", "yes"}:
        return True
    if normalized in {"false", "0", "no"}:
        return False
    raise ValueError(f"Invalid {field} value for {filename}")


def _activities(value: str) -> list[str] | None:
    value = value or ""
    if not value.strip():
        return None
    return sorted({item.strip() for item in value.replace("|", ",").split(",") if item.strip()})


def _cell(row: dict[str, str], column: str) -> str:
    return (row.get(column) or "").strip()


def _quality_reason(
    image_bytes: bytes,
    client: vision.ImageAnnotatorClient,
    thresholds: dict[str, Any],
) -> tuple[str | None, float, float]:
    sharpness, brightness = inspect_image(image_bytes)
    if assess_safe_search(client, image_bytes):
        reason = "UNSAFE"
    elif sharpness < thresholds["min_sharpness"]:
        reason = "BLURRY"
    elif brightness < thresholds["min_brightness"]:
        reason = "TOO_DARK"
    elif brightness > thresholds["max_brightness"]:
        reason = "TOO_BRIGHT"
    else:
        reason = None
    return reason, sharpness, brightness


def _accuracy(rows: list[tuple[Any, Any]]) -> dict[str, Any] | None:
    scored = [(actual, predicted) for actual, predicted in rows if actual is not None]
    if not scored:
        return None
    correct = sum(actual == predicted for actual, predicted in scored)
    return {"correct": correct, "total": len(scored), "accuracy": correct / len(scored)}


def _confusion(rows: list[tuple[str, str]]) -> dict[str, dict[str, int]]:
    matrix: dict[str, Counter[str]] = defaultdict(Counter)
    for actual, predicted in rows:
        matrix[actual][predicted] += 1
    return {actual: dict(predictions) for actual, predictions in sorted(matrix.items())}


def _summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    quality_rows = [row for row in rows if row["actual_usable"] is not None]
    usable_actual = [row for row in quality_rows if row["actual_usable"]]
    unusable_actual = [row for row in quality_rows if not row["actual_usable"]]
    care_healthy = [row for row in rows if row["actual_care_sign"] is None and row["predicted_usable"]]
    care_signals = [row for row in rows if row["actual_care_sign"] is not None and row["predicted_usable"]]
    reason_rows = [
        (row["actual_reason"], row["predicted_reason"])
        for row in rows
        if row["actual_reason"] is not None
    ]
    return {
        "count": len(rows),
        "growth_stage": _accuracy([
            (row["actual_growth_stage"], row["predicted_growth_stage"]) for row in rows
            if row["predicted_growth_stage"] is not None
        ]),
        "activity_exact_match": _accuracy([
            (row["actual_activities"], row["predicted_activities"])
            for row in rows
            if row["actual_activities"] is not None and row["predicted_activities"] is not None
        ]),
        "relevant": _accuracy([
            (row["actual_relevant"], row["predicted_relevant"])
            for row in rows
            if row["actual_relevant"] is not None and row["predicted_relevant"] is not None
        ]),
        "subject": _accuracy([
            (row["actual_subject"], row["predicted_subject"])
            for row in rows
            if row["actual_subject"] is not None and row["predicted_subject"] is not None
        ]),
        "quality_retake_false_positive_rate": (
            sum(not row["predicted_usable"] for row in usable_actual) / len(usable_actual)
            if usable_actual
            else None
        ),
        "quality_retake_miss_rate": (
            sum(row["predicted_usable"] for row in unusable_actual) / len(unusable_actual)
            if unusable_actual
            else None
        ),
        "reason_accuracy": _accuracy(reason_rows),
        "care_note_false_alarm_rate_on_healthy": (
            sum(row["predicted_care_sign"] is not None for row in care_healthy) / len(care_healthy)
            if care_healthy
            else None
        ),
        "care_note_detection_rate_on_labeled_signals": (
            sum(row["predicted_care_sign"] == row["actual_care_sign"] for row in care_signals)
            / len(care_signals)
            if care_signals
            else None
        ),
        "growth_stage_confusion": _confusion([
            (row["actual_growth_stage"], row["predicted_growth_stage"])
            for row in rows
            if row["actual_growth_stage"] is not None
        ]),
    }


def _analyze_image(
    row: dict[str, str],
    image_path: Path,
    client: vision.ImageAnnotatorClient,
    thresholds: dict[str, Any],
    include_drafts: bool,
) -> dict[str, Any]:
    started = time.perf_counter()
    image = sanitize_image(image_path.read_bytes(), image_path.name)
    reason, sharpness, brightness = _quality_reason(image, client, thresholds)
    result: dict[str, Any] = {
        "file": row["file"],
        "source": _cell(row, "source"),
        "plant_type": _cell(row, "plant_type"),
        "actual_growth_stage": _cell(row, "growth_stage") or None,
        "actual_activities": _activities(row["activities"]),
        "actual_usable": _bool(row["usable"], field="usable", filename=row["file"]),
        "actual_reason": _cell(row, "reason") or None,
        "actual_relevant": _bool(row["relevant"], field="relevant", filename=row["file"]),
        "actual_subject": _cell(row, "subject") or None,
        "actual_care_sign": _cell(row, "care_sign") or None,
        "note": _cell(row, "note") or None,
        "predicted_quality_reason": reason,
        "predicted_usable": reason is None,
        "sharpness": round(sharpness, 4),
        "brightness": round(brightness, 4),
        "predicted_growth_stage": None,
        "predicted_activities": None,
        "predicted_relevant": None,
        "predicted_subject": None,
        "predicted_reason": reason,
        "predicted_care_sign": None,
        "predicted_care_note_text": None,
        "draft_text": None,
    }
    if reason is None:
        photo = {"index": 0, "path": image_path.name}
        analysis = understand_photos(
            photos=[photo],
            plant_name="식물",
            image_bytes={0: image},
        )
        observation = next((item for item in analysis.photos if item.index == 0), None)
        relevant_any = bool(observation and observation.relevant)
        care_note = analysis.care_note
        care_note_eligible = (
            care_note is not None
            and care_note.confidence >= thresholds["CARE_NOTE_CONF_MIN"]
        )
        result.update({
            "predicted_growth_stage": analysis.growth_stage,
            "predicted_activities": sorted(set(analysis.activities)),
            "predicted_relevant": observation.relevant if observation else None,
            "predicted_subject": observation.subject if observation else None,
            "predicted_reason": None if relevant_any else "IRRELEVANT",
            "predicted_care_sign": care_note.sign if care_note_eligible else None,
            "predicted_care_note_text": care_note.text if care_note_eligible else None,
        })
        if include_drafts:
            emotion = None
            if observation and observation.subject in {"child", "both"}:
                try:
                    emotion = detect_emotion(client, image)
                except Exception:
                    emotion = None
            emotions = {emotion} if emotion else set()
            draft_analysis = analysis.model_dump(mode="json", exclude_none=True)
            draft_analysis["relevant_any"] = relevant_any
            draft_analysis["mood"] = ", ".join(
                item for item in ("joy", "surprise") if item in emotions
            )
            draft_analysis.pop("care_note", None)
            change = draft_analysis.get("change")
            if change and change.get("confidence", 0) < thresholds["CHANGE_CONF_MIN"]:
                draft_analysis.pop("change", None)
            step = STEP_FOR_STAGE.get(analysis.growth_stage, "재배")
            result["draft_text"] = draft_diary(
                analysis=draft_analysis,
                tone="parent",
                step=step,
                parent_context="",
                recent_diaries=[],
            )
    result["pipeline_seconds"] = round(time.perf_counter() - started, 3)
    return result


def _analyze_change_pairs(
    rows: list[dict[str, str]],
    images_dir: Path,
    client: vision.ImageAnnotatorClient,
    thresholds: dict[str, Any],
) -> list[dict[str, Any]]:
    results = []
    for row in rows:
        previous_path = _image_path(images_dir, row["prev_file"])
        current_path = _image_path(images_dir, row["file"])
        previous = sanitize_image(previous_path.read_bytes(), previous_path.name)
        current = sanitize_image(current_path.read_bytes(), current_path.name)
        reason, _, _ = _quality_reason(current, client, thresholds)
        if reason is None and assess_safe_search(client, previous):
            reason = "PREVIOUS_UNSAFE"
        predicted = None
        text = None
        confidence = None
        if reason is None:
            analysis = understand_photos(
                photos=[{"index": 0, "path": current_path.name}],
                plant_name="식물",
                image_bytes={0: current},
                comparison_photo={"record_date": "", "path": previous_path.name},
                comparison_image_bytes=previous,
            )
            if analysis.change:
                confidence = analysis.change.confidence
                if confidence >= thresholds["CHANGE_CONF_MIN"]:
                    predicted = analysis.change.kind
                    text = analysis.change.text
        results.append({
            "prev_file": row["prev_file"],
            "file": row["file"],
            "source": row["source"],
            "split": row["split"],
            "plant_type": row["plant_type"],
            "actual_kind": _cell(row, "kind") or None,
            "predicted_kind": predicted,
            "change_text": text,
            "confidence": confidence,
            "skipped_reason": reason,
            "note": row["note"],
        })
    return results


def _write_result_atomically(
    output: Path, result: dict[str, Any], *, overwrite: bool
) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{output.name}.", suffix=".tmp", dir=output.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(serialized)
            stream.flush()
            os.fsync(stream.fileno())
        if overwrite:
            os.replace(temporary, output)
        else:
            # A same-directory hard link publishes the completed file atomically
            # while refusing to replace a report created by another process.
            os.link(temporary, output)
            temporary.unlink()
    finally:
        if temporary.exists():
            temporary.unlink()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", required=True, choices=("dev", "test"))
    parser.add_argument("--labels", type=Path, default=ROOT / "eval" / "labels.csv")
    parser.add_argument("--change-labels", type=Path, default=ROOT / "eval" / "labels_change.csv")
    parser.add_argument("--images-dir", type=Path, default=ROOT / "eval" / "images")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--overwrite", action="store_true", help="Replace an existing result file")
    parser.add_argument("--include-drafts", action="store_true", help="Run the second Gemini call for manual draft review")
    args = parser.parse_args()

    output = (args.output if args.output.is_absolute() else ROOT / args.output).resolve()
    if output.exists() and not args.overwrite:
        parser.error(f"Output already exists; choose another path or pass --overwrite: {output}")

    all_rows = _read_csv(args.labels, LABEL_COLUMNS)
    rows = [row for row in all_rows if row["split"].strip() == args.split]
    if not rows:
        parser.error(f"No rows found for split={args.split}")

    client = vision.ImageAnnotatorClient()
    thresholds = quality_thresholds()
    predictions = []
    for row in rows:
        image_path = _image_path(args.images_dir, row["file"])
        predictions.append(_analyze_image(row, image_path, client, thresholds, args.include_drafts))

    change_predictions = []
    if args.change_labels.is_file():
        change_rows = [
            row for row in _read_csv(args.change_labels, CHANGE_COLUMNS)
            if row["split"].strip() == args.split
        ]
        labels_by_file = {
            row["file"]: row
            for row in all_rows
            if row["split"].strip() == args.split
        }
        for row in change_rows:
            current_label = labels_by_file.get(row["file"])
            if current_label is None:
                parser.error(
                    f"Current change-pair image has no image label in split={args.split}: {row['file']}"
                )
            row["plant_type"] = current_label["plant_type"]
        change_predictions = _analyze_change_pairs(change_rows, args.images_dir, client, thresholds)

    by_source: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_plant_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
    change_by_source: dict[str, list[dict[str, Any]]] = defaultdict(list)
    change_by_plant_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in predictions:
        by_source[row["source"]].append(row)
        by_plant_type[row["plant_type"]].append(row)
    for row in change_predictions:
        change_by_source[row["source"]].append(row)
        change_by_plant_type[row["plant_type"]].append(row)

    elapsed = [row["pipeline_seconds"] for row in predictions]
    ordered_elapsed = sorted(elapsed)
    p90_index = max(0, min(len(ordered_elapsed) - 1, int(0.9 * len(ordered_elapsed) + 0.999) - 1))
    eligible_changes = [row for row in change_predictions if row["skipped_reason"] is None]
    result = {
        "split": args.split,
        "model": {"name": os.getenv("GEMINI_MODEL", ""), "location": os.getenv("GEMINI_LOCATION", "")},
        "sample_count": len(predictions),
        "metrics": _summarize(predictions),
        "by_source": {key: _summarize(value) for key, value in sorted(by_source.items())},
        "by_plant_type": {key: _summarize(value) for key, value in sorted(by_plant_type.items())},
        "pipeline_seconds": {
            "p90": ordered_elapsed[p90_index],
            "mean": round(sum(elapsed) / len(elapsed), 3),
            "note": "Local model pipeline only; not the app upload-to-result release metric.",
        },
        "change_metrics": {
            "kind_accuracy": _accuracy([
                (row["actual_kind"], row["predicted_kind"])
                for row in eligible_changes
                if row["actual_kind"] is not None
            ]),
            "display_rate": (
                sum(row["predicted_kind"] is not None for row in eligible_changes) / len(eligible_changes)
                if eligible_changes
                else None
            ),
            "eligible_pairs": len(eligible_changes),
            "skipped_pairs": len(change_predictions) - len(eligible_changes),
        },
        "change_metrics_by_source": {
            source: {
                "kind_accuracy": _accuracy([
                    (row["actual_kind"], row["predicted_kind"])
                    for row in source_rows
                    if row["actual_kind"] is not None and row["skipped_reason"] is None
                ]),
                "display_rate": (
                    sum(row["predicted_kind"] is not None for row in source_rows if row["skipped_reason"] is None)
                    / sum(row["skipped_reason"] is None for row in source_rows)
                    if any(row["skipped_reason"] is None for row in source_rows)
                    else None
                ),
            }
            for source, source_rows in sorted(change_by_source.items())
        },
        "change_metrics_by_plant_type": {
            plant_type: {
                "kind_accuracy": _accuracy([
                    (row["actual_kind"], row["predicted_kind"])
                    for row in crop_rows
                    if row["actual_kind"] is not None and row["skipped_reason"] is None
                ]),
                "display_rate": (
                    sum(row["predicted_kind"] is not None for row in crop_rows if row["skipped_reason"] is None)
                    / sum(row["skipped_reason"] is None for row in crop_rows)
                    if any(row["skipped_reason"] is None for row in crop_rows)
                    else None
                ),
            }
            for plant_type, crop_rows in sorted(change_by_plant_type.items())
        },
        "change_predictions": change_predictions,
        "predictions": predictions,
        "manual_review": {
            "draft_factuality": "Review draft_text against the photo and note; the script does not infer factual-error labels.",
            "change_text_factuality": "Review change_text against each photo pair; kind accuracy is only a proxy.",
        },
    }
    try:
        _write_result_atomically(output, result, overwrite=args.overwrite)
    except FileExistsError:
        parser.error(f"Output already exists; pass --overwrite to replace it: {output}")
    print(f"Evaluated {len(predictions)} images ({args.split}); results saved to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
